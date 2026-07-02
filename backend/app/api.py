import os
import ipaddress
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.request import urlopen, Request
from urllib.error import URLError, HTTPError

from flask import Blueprint, Response, current_app, jsonify, request, stream_with_context

from app.database import (
    create_ingest_event,
    create_ingest_run,
    get_db,
    get_all_domains,
    get_overview_rows,
    get_domain_failures,
    get_ip_geo_cache,
    get_ingest_events,
    get_ingest_runs,
    get_domain_sources,
    get_domain_summary,
    get_failure_trend,
    get_latest_ingest_run,
    get_latest_report_metadata,
    get_running_ingest_run,
    reset_database,
    upsert_ip_geo_cache,
    update_ingest_run,
)
from app.ingest import is_ingest_running, request_ingest_stop, start_ingest_job

api = Blueprint("api", __name__)


def _geo_lookup_workers():
    raw = os.environ.get("IP_GEOLOOKUP_WORKERS", "2")
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return 2


def _allow_database_reset():
    return os.environ.get("ALLOW_DB_RESET", "0").strip().lower() in {"1", "true", "yes", "on"}


_GEO_LOOKUP_EXECUTOR = ThreadPoolExecutor(max_workers=_geo_lookup_workers())
_GEO_LOOKUP_PENDING = set()
_GEO_LOOKUP_PENDING_LOCK = threading.Lock()


def api_route(path, **options):
    def decorator(func):
        api.route(path, **options)(func)
        api.route(f"/api{path}", **options)(func)
        return func

    return decorator


def _db():
    db_path = current_app.config["DB_PATH"]
    return get_db(db_path, db_backend="clickhouse")


def _classify_domain_health(total_count, fail_rate, fail_count, failing_source_count, protected_rate):
    if total_count <= 0:
        return "no_data"

    if fail_rate >= 30 or fail_count >= 100:
        return "critical"

    if fail_rate >= 10 or fail_count >= 20 or failing_source_count >= 3:
        return "watch"

    if fail_count > 0 and protected_rate < fail_rate:
        return "watch"

    return "healthy"


def _reconcile_stale_running_run(conn, live_worker=None):
    """Cancel a dangling running row when no ingest worker thread is alive."""
    if live_worker is None:
        live_worker = is_ingest_running()

    running_run = get_running_ingest_run(conn)
    if not running_run or live_worker:
        return running_run

    update_ingest_run(conn, running_run["id"], {
        "status": "cancelled",
        "fetched": running_run.get("fetched", 0),
        "imported": running_run.get("imported", 0),
        "skipped": running_run.get("skipped", 0),
        "errors": running_run.get("errors", 0),
        "error_message": "Mailbox sync worker was not running; stale run marked as cancelled",
    })
    create_ingest_event(conn, {
        "run_id": running_run["id"],
        "level": "warning",
        "stage": "scheduler",
        "message": "Detected stale running ingest state with no active worker. Run marked as cancelled.",
    })
    return None


def _sse_encode(event_name, payload):
    return f"event: {event_name}\ndata: {json.dumps(payload, separators=(',', ':'))}\n\n"


def _load_known_source_networks():
    raw = os.environ.get("KNOWN_MAIL_SOURCE_IPS", "")
    if not raw:
        raw = os.environ.get("MAILCAMPAIGNS_SOURCE_IPS", "")

    networks = []
    for token in raw.replace(";", ",").split(","):
        value = token.strip()
        if not value:
            continue
        try:
            networks.append(ipaddress.ip_network(value, strict=False))
        except ValueError:
            continue
    return networks


def _is_known_source_ip(source_ip, known_networks):
    if not source_ip:
        return False

    try:
        candidate = ipaddress.ip_address(source_ip)
    except ValueError:
        return False

    return any(candidate in network for network in known_networks)


def _should_geo_lookup():
    return os.environ.get("ENABLE_IP_GEOLOOKUP", "1").lower() not in {"0", "false", "no"}


def _should_geo_lookup_live():
    return os.environ.get("ENABLE_IP_GEOLOOKUP_LIVE", "0").lower() in {"1", "true", "yes", "on"}


def _get_cached_geo(conn, source_ip):
    return get_ip_geo_cache(conn, source_ip)


def _save_cached_geo(conn, source_ip, geo):
    upsert_ip_geo_cache(conn, source_ip, geo)


def _set_unknown_geo(row, provider="none"):
    row["country_code"] = None
    row["country_name"] = "Unknown"
    row["latitude"] = None
    row["longitude"] = None
    row["geo_provider"] = provider


def _schedule_geo_lookup(source_ip, db_path, db_backend):
    if not source_ip or not db_path:
        return

    with _GEO_LOOKUP_PENDING_LOCK:
        if source_ip in _GEO_LOOKUP_PENDING:
            return
        _GEO_LOOKUP_PENDING.add(source_ip)

    def run_lookup():
        worker_conn = None
        try:
            worker_conn = get_db(db_path, db_backend=db_backend)
            cached = _get_cached_geo(worker_conn, source_ip)
            if cached:
                return
            geo = _lookup_ip_geolocation(source_ip)
            _save_cached_geo(worker_conn, source_ip, geo)
        except Exception:
            # Geolocation is optional and should not impact request paths.
            pass
        finally:
            if worker_conn is not None:
                worker_conn.close()
            with _GEO_LOOKUP_PENDING_LOCK:
                _GEO_LOOKUP_PENDING.discard(source_ip)

    _GEO_LOOKUP_EXECUTOR.submit(run_lookup)


def _lookup_ip_geolocation(source_ip):
    if not source_ip:
        return {
            "country_code": None,
            "country_name": "Unknown",
            "latitude": None,
            "longitude": None,
            "provider": "none",
        }

    try:
        candidate = ipaddress.ip_address(source_ip)
        if not candidate.is_global:
            return {
                "country_code": "LAN",
                "country_name": "Private or reserved network",
                "latitude": None,
                "longitude": None,
                "provider": "local",
            }
    except ValueError:
        return {
            "country_code": None,
            "country_name": "Unknown",
            "latitude": None,
            "longitude": None,
            "provider": "none",
        }

    url = f"https://ipapi.co/{source_ip}/json/"
    request = Request(url, headers={"User-Agent": "DMARC-hark/1.0"})
    try:
        with urlopen(request, timeout=2.0) as response:
            payload = json.loads(response.read().decode("utf-8", errors="replace"))
            latitude = payload.get("latitude")
            longitude = payload.get("longitude")
            return {
                "country_code": payload.get("country_code") or None,
                "country_name": payload.get("country_name") or "Unknown",
                "latitude": float(latitude) if latitude not in (None, "") else None,
                "longitude": float(longitude) if longitude not in (None, "") else None,
                "provider": "ipapi.co",
            }
    except (URLError, HTTPError, TimeoutError, ValueError, json.JSONDecodeError):
        return {
            "country_code": None,
            "country_name": "Unknown",
            "latitude": None,
            "longitude": None,
            "provider": "none",
        }


def _enrich_source_with_geo(conn, row):
    source_ip = row.get("source_ip")
    cached = _get_cached_geo(conn, source_ip)
    if cached:
        row["country_code"] = cached.get("country_code")
        row["country_name"] = cached.get("country_name") or "Unknown"
        row["latitude"] = cached.get("latitude")
        row["longitude"] = cached.get("longitude")
        row["geo_provider"] = cached.get("provider")
        return

    db_path = current_app.config.get("DB_PATH")

    if not _should_geo_lookup_live():
        _set_unknown_geo(row, provider="queued")
        _schedule_geo_lookup(source_ip, db_path, "clickhouse")
        return

    geo = _lookup_ip_geolocation(source_ip)
    row["country_code"] = geo.get("country_code")
    row["country_name"] = geo.get("country_name") or "Unknown"
    row["latitude"] = geo.get("latitude")
    row["longitude"] = geo.get("longitude")
    row["geo_provider"] = geo.get("provider")
    _save_cached_geo(conn, source_ip, geo)


@api_route("/domains", methods=["GET"])
def domains():
    conn = _db()
    try:
        return jsonify(get_all_domains(conn))
    finally:
        conn.close()


@api_route("/overview", methods=["GET"])
def overview():
    conn = _db()
    try:
        overview_rows = get_overview_rows(conn)
        domains = []
        totals = {
            "domain_count": 0,
            "report_count": 0,
            "total_count": 0,
            "pass_count": 0,
            "fail_count": 0,
            "protected_count": 0,
            "failing_source_count": 0,
            "healthy_domains": 0,
            "watch_domains": 0,
            "critical_domains": 0,
            "no_data_domains": 0,
        }

        for row in overview_rows:
            domain = row.get("domain")
            if not domain:
                continue

            total_count = row.get("total_count") or 0
            pass_count = row.get("pass_count") or 0
            fail_count = row.get("fail_count") or 0
            reject_count = row.get("reject_count") or 0
            quarantine_count = row.get("quarantine_count") or 0
            protected_count = reject_count + quarantine_count
            failing_source_count = row.get("failing_source_count") or 0
            report_count = row.get("report_count") or 0

            pass_rate = round((pass_count / total_count) * 100, 2) if total_count else 0
            fail_rate = round((fail_count / total_count) * 100, 2) if total_count else 0
            protected_rate = round((protected_count / total_count) * 100, 2) if total_count else 0

            policy = {
                "policy_p": row.get("policy_p"),
                "policy_sp": row.get("policy_sp"),
                "policy_pct": row.get("policy_pct"),
                "policy_adkim": row.get("policy_adkim"),
                "policy_aspf": row.get("policy_aspf"),
            }
            latest_report = {
                "org_name": row.get("latest_org_name"),
                "email": row.get("latest_email"),
                "report_id": row.get("latest_report_id"),
                "date_begin": row.get("latest_date_begin"),
                "date_end": row.get("latest_date_end"),
            }

            status = _classify_domain_health(
                total_count=total_count,
                fail_rate=fail_rate,
                fail_count=fail_count,
                failing_source_count=failing_source_count,
                protected_rate=protected_rate,
            )

            domain_data = {
                "domain": domain,
                "report_count": report_count,
                "total_count": total_count,
                "pass_count": pass_count,
                "fail_count": fail_count,
                "pass_rate": pass_rate,
                "fail_rate": fail_rate,
                "protected_count": protected_count,
                "protected_rate": protected_rate,
                "failing_source_count": failing_source_count,
                "status": status,
                "policy": policy,
                "latest_report": latest_report,
            }
            domains.append(domain_data)

            totals["report_count"] += report_count
            totals["total_count"] += total_count
            totals["pass_count"] += pass_count
            totals["fail_count"] += fail_count
            totals["protected_count"] += protected_count
            totals["failing_source_count"] += failing_source_count

            if status == "critical":
                totals["critical_domains"] += 1
            elif status == "watch":
                totals["watch_domains"] += 1
            elif status == "healthy":
                totals["healthy_domains"] += 1
            else:
                totals["no_data_domains"] += 1

        totals["domain_count"] = len(domains)
        total_messages = totals["total_count"]
        totals["pass_rate"] = round((totals["pass_count"] / total_messages) * 100, 2) if total_messages else 0
        totals["fail_rate"] = round((totals["fail_count"] / total_messages) * 100, 2) if total_messages else 0
        totals["protected_rate"] = round((totals["protected_count"] / total_messages) * 100, 2) if total_messages else 0

        status_priority = {
            "critical": 0,
            "watch": 1,
            "healthy": 2,
            "no_data": 3,
        }
        domains.sort(
            key=lambda row: (
                status_priority.get(row.get("status"), 99),
                -(row.get("fail_rate") or 0),
                -(row.get("fail_count") or 0),
                -(row.get("total_count") or 0),
                row.get("domain") or "",
            )
        )

        return jsonify({
            "totals": totals,
            "domains": domains,
        })
    finally:
        conn.close()


@api_route("/domain/<domain>/summary", methods=["GET"])
def domain_summary(domain):
    conn = _db()
    try:
        data = get_domain_summary(conn, domain)
        if not data or data.get("total_count") is None:
            return jsonify({"error": "Domain not found"}), 404

        total = data["total_count"] or 0
        pass_count = data["pass_count"] or 0
        fail_count = data["fail_count"] or 0
        spf_aligned = data["spf_aligned_count"] or 0
        dkim_aligned = data["dkim_aligned_count"] or 0
        spf_auth_pass = data["spf_auth_pass_count"] or 0
        dkim_auth_pass = data["dkim_auth_pass_count"] or 0
        reject_count = data["reject_count"] or 0
        quarantine_count = data["quarantine_count"] or 0
        none_count = data["none_count"] or 0
        protected_count = reject_count + quarantine_count

        latest_report = get_latest_report_metadata(conn, domain)

        return jsonify({
            "domain": domain,
            "total_count": total,
            "pass_count": pass_count,
            "fail_count": fail_count,
            "pass_rate": round(pass_count / total * 100, 2) if total else 0,
            "fail_rate": round(fail_count / total * 100, 2) if total else 0,
            "spf_aligned_count": spf_aligned,
            "dkim_aligned_count": dkim_aligned,
            "spf_aligned_rate": round(spf_aligned / total * 100, 2) if total else 0,
            "dkim_aligned_rate": round(dkim_aligned / total * 100, 2) if total else 0,
            "spf_auth_pass_count": spf_auth_pass,
            "dkim_auth_pass_count": dkim_auth_pass,
            "spf_auth_pass_rate": round(spf_auth_pass / total * 100, 2) if total else 0,
            "dkim_auth_pass_rate": round(dkim_auth_pass / total * 100, 2) if total else 0,
            "reject_count": reject_count,
            "quarantine_count": quarantine_count,
            "none_count": none_count,
            "protected_count": protected_count,
            "protected_rate": round(protected_count / total * 100, 2) if total else 0,
            "failing_source_count": data.get("failing_source_count") or 0,
            "policy": data.get("policy") or {},
            "report_count": data["report_count"] or 0,
            "latest_report": latest_report,
        })
    finally:
        conn.close()


@api_route("/domain/<domain>/sources", methods=["GET"])
def domain_sources(domain):
    conn = _db()
    try:
        known_networks = _load_known_source_networks()
        rows = get_domain_sources(conn, domain)
        include_geo = _should_geo_lookup()
        for row in rows:
            is_known = _is_known_source_ip(row.get("source_ip"), known_networks)
            row["is_known_source"] = is_known
            row["source_trust"] = "first_party" if is_known else "unknown"
            if include_geo:
                _enrich_source_with_geo(conn, row)
            else:
                _set_unknown_geo(row, provider="disabled")

        return jsonify(rows)
    finally:
        conn.close()


@api_route("/domain/<domain>/failures", methods=["GET"])
def domain_failures(domain):
    conn = _db()
    try:
        return jsonify(get_domain_failures(conn, domain))
    finally:
        conn.close()


@api_route("/domain/<domain>/trend", methods=["GET"])
def domain_trend(domain):
    conn = _db()
    try:
        return jsonify(get_failure_trend(conn, domain))
    finally:
        conn.close()


@api_route("/ingest", methods=["POST"])
def ingest():
    required = ("IMAP_HOST", "IMAP_USER", "IMAP_PASS")
    missing = [k for k in required if not os.environ.get(k)]
    if missing:
        return jsonify({"error": f"Missing env vars: {', '.join(missing)}"}), 400

    config = {
        "IMAP_HOST": os.environ["IMAP_HOST"],
        "IMAP_PORT": os.environ.get("IMAP_PORT", "993"),
        "IMAP_USER": os.environ["IMAP_USER"],
        "IMAP_PASS": os.environ["IMAP_PASS"],
        "IMAP_FOLDER": os.environ.get("IMAP_FOLDER", "INBOX"),
    }
    db_path = current_app.config["DB_PATH"]
    conn = _db()

    try:
        live_worker = is_ingest_running()
        running_run = _reconcile_stale_running_run(conn, live_worker=live_worker)

        if running_run or live_worker:
            return jsonify({"error": "An ingest run is already in progress"}), 409

        run_id = create_ingest_run(conn, {
            "status": "running",
            "imap_folder": config["IMAP_FOLDER"],
        })

        create_ingest_event(conn, {
            "run_id": run_id,
            "level": "info",
            "stage": "scheduler",
            "message": f"Queued mailbox sync run #{run_id} for folder '{config['IMAP_FOLDER']}'.",
        })

        if not start_ingest_job(config, db_path, run_id, db_backend="clickhouse"):
            create_ingest_event(conn, {
                "run_id": run_id,
                "level": "error",
                "stage": "scheduler",
                "message": "Unable to start background mailbox sync worker.",
            })
            update_ingest_run(conn, run_id, {
                "status": "failed",
                "fetched": 0,
                "imported": 0,
                "skipped": 0,
                "errors": 1,
                "error_message": "Unable to start background mailbox sync",
            })
            return jsonify({"error": "Unable to start background mailbox sync"}), 500

        create_ingest_event(conn, {
            "run_id": run_id,
            "level": "info",
            "stage": "scheduler",
            "message": "Background mailbox sync worker launched.",
        })

        latest_run = get_latest_ingest_run(conn)
        return jsonify({
            "run": latest_run,
            "started": True,
            "message": "Mailbox sync started",
        }), 202
    finally:
        conn.close()


@api_route("/ingest/stop", methods=["POST"])
def ingest_stop():
    conn = _db()
    try:
        running_run = get_running_ingest_run(conn)
        live_worker = is_ingest_running()

        if not (running_run or live_worker):
            return jsonify({"error": "No ingest run is currently active"}), 409

        if request_ingest_stop():
            if running_run:
                create_ingest_event(conn, {
                    "run_id": running_run["id"],
                    "level": "warning",
                    "stage": "scheduler",
                    "message": "Stop requested by user. Worker will stop after current step.",
                })
            return jsonify({
                "stopping": True,
                "message": "Mailbox sync stop requested",
            })

        if running_run:
            update_ingest_run(conn, running_run["id"], {
                "status": "cancelled",
                "fetched": running_run.get("fetched", 0),
                "imported": running_run.get("imported", 0),
                "skipped": running_run.get("skipped", 0),
                "errors": running_run.get("errors", 0),
                "error_message": "Mailbox sync stop requested after worker had already finished",
            })
            create_ingest_event(conn, {
                "run_id": running_run["id"],
                "level": "warning",
                "stage": "scheduler",
                "message": "Worker had already stopped; run marked as cancelled.",
            })
            return jsonify({
                "stopping": False,
                "message": "Mailbox sync was already finishing, and has been marked as stopped",
            })

        return jsonify({"error": "Unable to stop ingest right now"}), 409
    finally:
        conn.close()


@api_route("/database/reset", methods=["POST"])
def database_reset():
    if not _allow_database_reset():
        return jsonify({
            "error": "Database reset is disabled in production mode",
        }), 403

    conn = _db()
    try:
        live_worker = is_ingest_running()
        running_run = _reconcile_stale_running_run(conn, live_worker=live_worker)

        if running_run or live_worker:
            return jsonify({"error": "Stop mailbox sync before emptying the database"}), 409

        reset_database(conn)
        return jsonify({
            "reset": True,
            "message": "Database emptied",
        })
    finally:
        conn.close()


@api_route("/ingest/status", methods=["GET"])
def ingest_status():
    conn = _db()
    try:
        live_worker = is_ingest_running()
        _reconcile_stale_running_run(conn, live_worker=live_worker)

        runs = get_ingest_runs(conn)
        last_run = runs[0] if runs else None
        last_completed_run = next(
            (
                run for run in runs
                if run["status"] in {"completed", "completed_with_errors", "failed", "cancelled"}
            ),
            None,
        )

        return jsonify({
            "running": live_worker or any(run["status"] == "running" for run in runs),
            "last_run": last_run,
            "last_completed_run": last_completed_run,
            "runs": runs,
        })
    finally:
        conn.close()


@api_route("/ingest/stream", methods=["GET"])
def ingest_stream():
    requested_run_id = request.args.get("run_id", type=int)
    since_id = request.args.get("since_id", default=0, type=int)

    def stream_events():
        conn = _db()
        active_run_id = requested_run_id
        last_event_id = max(0, int(since_id or 0))

        try:
            while True:
                live_worker = is_ingest_running()
                running_run = _reconcile_stale_running_run(conn, live_worker=live_worker)
                latest_run = get_latest_ingest_run(conn)

                next_run_id = active_run_id
                if next_run_id is None:
                    if running_run:
                        next_run_id = running_run.get("id")
                    elif latest_run:
                        next_run_id = latest_run.get("id")

                if next_run_id != active_run_id:
                    active_run_id = next_run_id
                    last_event_id = 0
                    yield _sse_encode("run", {"run_id": active_run_id})

                if active_run_id is not None:
                    events = get_ingest_events(conn, run_id=active_run_id, since_id=last_event_id, limit=250)
                    for event in events:
                        event_id = event.get("id")
                        if isinstance(event_id, int):
                            last_event_id = max(last_event_id, event_id)
                        yield _sse_encode("ingest_event", event)

                # Keep the connection alive for proxies and browser EventSource clients.
                yield ": ping\n\n"
                time.sleep(0.75)
        except GeneratorExit:
            return
        finally:
            conn.close()

    response = Response(stream_with_context(stream_events()), mimetype="text/event-stream")
    response.headers["Cache-Control"] = "no-cache"
    response.headers["Connection"] = "keep-alive"
    response.headers["X-Accel-Buffering"] = "no"
    return response


@api_route("/ingest/logs", methods=["GET"])
def ingest_logs():
    conn = _db()
    try:
        requested_run_id = request.args.get("run_id", type=int)
        since_id = request.args.get("since_id", type=int)
        limit = request.args.get("limit", default=250, type=int)

        live_worker = is_ingest_running()
        running_run = _reconcile_stale_running_run(conn, live_worker=live_worker)
        latest_run = get_latest_ingest_run(conn)

        target_run_id = requested_run_id
        if target_run_id is None:
            if running_run:
                target_run_id = running_run["id"]
            elif latest_run:
                target_run_id = latest_run["id"]

        events = []
        if target_run_id is not None:
            events = get_ingest_events(conn, run_id=target_run_id, since_id=since_id, limit=limit)

        return jsonify({
            "run_id": target_run_id,
            "last_event_id": events[-1]["id"] if events else since_id,
            "running": live_worker or bool(running_run),
            "events": events,
            "last_run": latest_run,
        })
    finally:
        conn.close()
