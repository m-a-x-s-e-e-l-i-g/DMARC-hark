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
    has_running_ingest_run,
    update_ingest_run,
)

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
        spf_pass = data["spf_pass"] or 0
        dkim_pass = data["dkim_pass"] or 0

        return jsonify({
            "domain": domain,
            "total_count": total,
            "pass_count": pass_count,
            "fail_count": fail_count,
            "pass_rate": round(pass_count / total * 100, 2) if total else 0,
            "spf_pass": spf_pass,
            "dkim_pass": dkim_pass,
            "spf_pass_rate": round(spf_pass / total * 100, 2) if total else 0,
            "dkim_pass_rate": round(dkim_pass / total * 100, 2) if total else 0,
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
    from app.ingest import ingest_emails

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
        if has_running_ingest_run(conn):
            return jsonify({"error": "An ingest run is already in progress"}), 409

        run_id = create_ingest_run(conn, {
            "status": "running",
            "imap_folder": config["IMAP_FOLDER"],
        })

        try:
            stats = ingest_emails(config, db_path)
            run_status = "completed_with_errors" if stats.get("errors") else "completed"
            update_ingest_run(conn, run_id, {
                "status": run_status,
                "fetched": stats.get("fetched", 0),
                "imported": stats.get("imported", 0),
                "skipped": stats.get("skipped", 0),
                "errors": stats.get("errors", 0),
                "error_message": None,
            })
        except Exception as exc:
            update_ingest_run(conn, run_id, {
                "status": "failed",
                "fetched": 0,
                "imported": 0,
                "skipped": 0,
                "errors": 1,
                "error_message": str(exc),
            })
            raise

        latest_run = get_latest_ingest_run(conn)
        return jsonify({
            **stats,
            "run": latest_run,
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
                if run["status"] in {"completed", "completed_with_errors", "failed"}
            ),
            None,
        )

        return jsonify({
            "running": any(run["status"] == "running" for run in runs),
            "last_run": last_run,
            "last_completed_run": last_completed_run,
            "runs": runs,
        })
    finally:
        conn.close()
