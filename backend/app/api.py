import os
import ipaddress
import json
from urllib.request import urlopen, Request
from urllib.error import URLError, HTTPError

from flask import Blueprint, current_app, jsonify, request

from app.database import (
    create_ingest_event,
    create_ingest_run,
    get_db,
    get_all_domains,
    get_domain_failures,
    get_ingest_events,
    get_ingest_runs,
    get_domain_sources,
    get_domain_summary,
    get_failure_trend,
    get_latest_ingest_run,
    get_running_ingest_run,
    reset_database,
    update_ingest_run,
)
from app.ingest import is_ingest_running, request_ingest_stop, start_ingest_job

api = Blueprint("api", __name__)


def api_route(path, **options):
    def decorator(func):
        api.route(path, **options)(func)
        api.route(f"/api{path}", **options)(func)
        return func

    return decorator


def _db():
    db_path = current_app.config["DB_PATH"]
    return get_db(db_path)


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


def _get_cached_geo(conn, source_ip):
    if not source_ip:
        return None

    row = conn.execute(
        """
        SELECT country_code, country_name, latitude, longitude, provider
        FROM ip_geo_cache
        WHERE ip_address = ?
        """,
        (source_ip,),
    ).fetchone()
    return dict(row) if row else None


def _save_cached_geo(conn, source_ip, geo):
    if not source_ip or geo is None:
        return

    conn.execute(
        """
        INSERT INTO ip_geo_cache (ip_address, country_code, country_name, latitude, longitude, provider, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(ip_address) DO UPDATE SET
            country_code = excluded.country_code,
            country_name = excluded.country_name,
            latitude = excluded.latitude,
            longitude = excluded.longitude,
            provider = excluded.provider,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            source_ip,
            geo.get("country_code"),
            geo.get("country_name"),
            geo.get("latitude"),
            geo.get("longitude"),
            geo.get("provider"),
        ),
    )
    conn.commit()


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
        if candidate.is_private or candidate.is_loopback or candidate.is_link_local or candidate.is_multicast:
            return {
                "country_code": "LAN",
                "country_name": "Private network",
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

        latest_report = conn.execute(
            """
            SELECT org_name, email, report_id, date_begin, date_end
            FROM reports
            WHERE policy_domain = ?
            ORDER BY date_end DESC, id DESC
            LIMIT 1
            """,
            (domain,),
        ).fetchone()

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
            "latest_report": dict(latest_report) if latest_report else None,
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
                row["country_code"] = None
                row["country_name"] = "Unknown"
                row["latitude"] = None
                row["longitude"] = None
                row["geo_provider"] = "disabled"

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

        if not start_ingest_job(config, db_path, run_id):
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
