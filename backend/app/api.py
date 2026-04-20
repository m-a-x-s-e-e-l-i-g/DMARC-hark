import os

from flask import Blueprint, current_app, jsonify

from app.database import (
    create_ingest_run,
    get_db,
    get_all_domains,
    get_domain_failures,
    get_ingest_runs,
    get_domain_sources,
    get_domain_summary,
    get_failure_trend,
    get_latest_ingest_run,
    get_running_ingest_run,
    has_running_ingest_run,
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
        })
    finally:
        conn.close()


@api_route("/domain/<domain>/sources", methods=["GET"])
def domain_sources(domain):
    conn = _db()
    try:
        return jsonify(get_domain_sources(conn, domain))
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
        if has_running_ingest_run(conn) or is_ingest_running():
            return jsonify({"error": "An ingest run is already in progress"}), 409

        run_id = create_ingest_run(conn, {
            "status": "running",
            "imap_folder": config["IMAP_FOLDER"],
        })

        if not start_ingest_job(config, db_path, run_id):
            update_ingest_run(conn, run_id, {
                "status": "failed",
                "fetched": 0,
                "imported": 0,
                "skipped": 0,
                "errors": 1,
                "error_message": "Unable to start background mailbox sync",
            })
            return jsonify({"error": "Unable to start background mailbox sync"}), 500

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
        if has_running_ingest_run(conn) or is_ingest_running():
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
            "running": is_ingest_running() or any(run["status"] == "running" for run in runs),
            "last_run": last_run,
            "last_completed_run": last_completed_run,
            "runs": runs,
        })
    finally:
        conn.close()
