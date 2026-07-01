import os
import sys


sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.database import create_ingest_event, create_ingest_run, get_db, insert_record, insert_report, reset_database
from main import create_app


def create_test_client():
    previous_db_path = os.environ.get("DB_PATH")
    previous_db_backend = os.environ.get("DB_BACKEND")
    os.environ["DB_BACKEND"] = "clickhouse"

    app = create_app()
    app.config["TESTING"] = True
    app.config["DB_BACKEND"] = "clickhouse"

    conn = get_db(
        app.config["DB_PATH"],
        db_backend=app.config["DB_BACKEND"],
    )
    try:
        reset_database(conn)
    finally:
        conn.close()

    client = app.test_client()
    return client, previous_db_path, previous_db_backend


def restore_db_env(previous_db_path, previous_db_backend):
    if previous_db_path is None:
        os.environ.pop("DB_PATH", None)
    else:
        os.environ["DB_PATH"] = previous_db_path

    if previous_db_backend is None:
        os.environ.pop("DB_BACKEND", None)
    else:
        os.environ["DB_BACKEND"] = previous_db_backend

def seed_domain(client, domain="example.com"):
    conn = get_db(
        client.application.config["DB_PATH"],
        db_backend=client.application.config["DB_BACKEND"],
    )
    try:
        report_id = insert_report(conn, {
            "policy_domain": domain,
            "org_name": "Example Receiver",
            "email": "reports@example.net",
            "report_id": "report-1",
            "date_begin": 1700000000,
            "date_end": 1700086399,
            "policy_adkim": "r",
            "policy_aspf": "r",
            "policy_p": "quarantine",
            "policy_sp": "reject",
            "policy_pct": 100,
            "raw_xml": None,
        })

        insert_record(conn, {
            "report_id": report_id,
            "source_ip": "203.0.113.1",
            "count": 5,
            "disposition": "none",
            "dkim_result": "fail",
            "dkim_alignment": "fail",
            "spf_result": "pass",
            "spf_alignment": "pass",
            "dkim_domain": "mailer.example.net",
            "dkim_selector": "selector1",
            "spf_domain": "example.com",
            "header_from": domain,
            "envelope_from": "bounce.example.net",
            "envelope_to": "alerts@example.net",
            "override_reason_type": "",
            "override_reason_comment": "",
        })
        insert_record(conn, {
            "report_id": report_id,
            "source_ip": "198.51.100.42",
            "count": 3,
            "disposition": "quarantine",
            "dkim_result": "fail",
            "dkim_alignment": "fail",
            "spf_result": "fail",
            "spf_alignment": "fail",
            "dkim_domain": "mail.example.net",
            "dkim_selector": "selector2",
            "spf_domain": "mail.example.net",
            "header_from": domain,
            "envelope_from": "mail.example.net",
            "envelope_to": "alerts@example.net",
            "override_reason_type": "forwarded",
            "override_reason_comment": "Seen through a forwarding service",
        })
    finally:
        conn.close()


def test_domains_route_available_with_and_without_api_prefix():
    client, previous_db_path, previous_db_backend = create_test_client()
    try:
        direct = client.get("/domains")
        prefixed = client.get("/api/domains")

        assert direct.status_code == 200
        assert prefixed.status_code == 200
        assert direct.get_json() == prefixed.get_json()
    finally:
        client = None
        restore_db_env(previous_db_path, previous_db_backend)


def test_overview_route_available_with_and_without_api_prefix():
    client, previous_db_path, previous_db_backend = create_test_client()
    try:
        direct = client.get("/overview")
        prefixed = client.get("/api/overview")

        assert direct.status_code == 200
        assert prefixed.status_code == 200
        assert direct.get_json() == prefixed.get_json()
    finally:
        client = None
        restore_db_env(previous_db_path, previous_db_backend)


def test_ingest_status_route_available_with_and_without_api_prefix():
    client, previous_db_path, previous_db_backend = create_test_client()
    try:
        direct = client.get("/ingest/status")
        prefixed = client.get("/api/ingest/status")

        assert direct.status_code == 200
        assert prefixed.status_code == 200
        assert direct.get_json() == prefixed.get_json()
    finally:
        client = None
        restore_db_env(previous_db_path, previous_db_backend)


def test_ingest_logs_route_available_with_and_without_api_prefix():
    client, previous_db_path, previous_db_backend = create_test_client()
    try:
        direct = client.get("/ingest/logs")
        prefixed = client.get("/api/ingest/logs")

        assert direct.status_code == 200
        assert prefixed.status_code == 200
        assert direct.get_json() == prefixed.get_json()
    finally:
        client = None
        restore_db_env(previous_db_path, previous_db_backend)


def test_domain_summary_uses_dmarc_alignment_not_both_checks():
    client, previous_db_path, previous_db_backend = create_test_client()
    try:
        seed_domain(client)

        response = client.get("/api/domain/example.com/summary")

        assert response.status_code == 200
        payload = response.get_json()
        assert payload["total_count"] == 8
        assert payload["pass_count"] == 5
        assert payload["fail_count"] == 3
        assert payload["pass_rate"] == 62.5
        assert payload["fail_rate"] == 37.5
        assert payload["spf_aligned_rate"] == 62.5
        assert payload["dkim_aligned_rate"] == 0
        assert payload["spf_auth_pass_rate"] == 62.5
        assert payload["protected_rate"] == 37.5
        assert payload["failing_source_count"] == 1
        assert payload["policy"]["policy_p"] == "quarantine"
        assert payload["policy"]["policy_sp"] == "reject"
    finally:
        client = None
        restore_db_env(previous_db_path, previous_db_backend)


def test_overview_returns_domain_health_snapshot():
    client, previous_db_path, previous_db_backend = create_test_client()
    try:
        seed_domain(client)

        response = client.get("/api/overview")

        assert response.status_code == 200
        payload = response.get_json()

        totals = payload["totals"]
        assert totals["domain_count"] == 1
        assert totals["report_count"] == 1
        assert totals["total_count"] == 8
        assert totals["pass_count"] == 5
        assert totals["fail_count"] == 3
        assert totals["pass_rate"] == 62.5
        assert totals["fail_rate"] == 37.5
        assert totals["protected_count"] == 3
        assert totals["protected_rate"] == 37.5
        assert totals["failing_source_count"] == 1
        assert totals["critical_domains"] == 1
        assert totals["watch_domains"] == 0
        assert totals["healthy_domains"] == 0
        assert totals["no_data_domains"] == 0

        domain_overview = payload["domains"][0]
        assert domain_overview["domain"] == "example.com"
        assert domain_overview["status"] == "critical"
        assert domain_overview["report_count"] == 1
        assert domain_overview["total_count"] == 8
        assert domain_overview["pass_rate"] == 62.5
        assert domain_overview["fail_rate"] == 37.5
        assert domain_overview["failing_source_count"] == 1
        assert domain_overview["policy"]["policy_p"] == "quarantine"
        assert domain_overview["latest_report"]["report_id"] == "report-1"
    finally:
        client = None
        restore_db_env(previous_db_path, previous_db_backend)


def test_stop_ingest_returns_conflict_when_nothing_is_running():
    client, previous_db_path, previous_db_backend = create_test_client()
    try:
        response = client.post("/api/ingest/stop")

        assert response.status_code == 409
        assert "No ingest run" in response.get_json()["error"]
    finally:
        client = None
        restore_db_env(previous_db_path, previous_db_backend)


def test_database_reset_clears_reports_and_runs():
    client, previous_db_path, previous_db_backend = create_test_client()
    try:
        seed_domain(client)

        response = client.post("/api/database/reset")

        assert response.status_code == 200
        payload = response.get_json()
        assert payload["reset"] is True

        domains_response = client.get("/api/domains")
        ingest_status_response = client.get("/api/ingest/status")

        assert domains_response.get_json() == []
        assert ingest_status_response.get_json()["runs"] == []
    finally:
        client = None
        restore_db_env(previous_db_path, previous_db_backend)


def test_stop_ingest_reconciles_stale_running_row():
    client, previous_db_path, previous_db_backend = create_test_client()
    try:
        conn = get_db(
            client.application.config["DB_PATH"],
            db_backend=client.application.config["DB_BACKEND"],
        )
        try:
            create_ingest_run(conn, {
                "status": "running",
                "imap_folder": "INBOX",
            })
        finally:
            conn.close()

        response = client.post("/api/ingest/stop")

        assert response.status_code == 200
        payload = response.get_json()
        assert payload["message"].startswith("Mailbox sync was already finishing")

        status_response = client.get("/api/ingest/status")
        runs = status_response.get_json()["runs"]
        assert runs[0]["status"] == "cancelled"
    finally:
        client = None
        restore_db_env(previous_db_path, previous_db_backend)


def test_ingest_status_reconciles_stale_running_row():
    client, previous_db_path, previous_db_backend = create_test_client()
    try:
        conn = get_db(
            client.application.config["DB_PATH"],
            db_backend=client.application.config["DB_BACKEND"],
        )
        try:
            create_ingest_run(conn, {
                "status": "running",
                "imap_folder": "INBOX",
            })
        finally:
            conn.close()

        response = client.get("/api/ingest/status")

        assert response.status_code == 200
        payload = response.get_json()
        assert payload["running"] is False
        assert payload["runs"][0]["status"] == "cancelled"
        assert "stale run marked as cancelled" in (payload["runs"][0]["error_message"] or "")
    finally:
        client = None
        restore_db_env(previous_db_path, previous_db_backend)


def test_ingest_logs_reconciles_stale_running_row():
    client, previous_db_path, previous_db_backend = create_test_client()
    try:
        conn = get_db(
            client.application.config["DB_PATH"],
            db_backend=client.application.config["DB_BACKEND"],
        )
        try:
            run_id = create_ingest_run(conn, {
                "status": "running",
                "imap_folder": "INBOX",
            })
        finally:
            conn.close()

        response = client.get("/api/ingest/logs")

        assert response.status_code == 200
        payload = response.get_json()
        assert payload["running"] is False
        assert payload["run_id"] == run_id
        assert len(payload["events"]) == 1
        assert "stale running ingest state" in payload["events"][0]["message"]

        status_response = client.get("/api/ingest/status")
        assert status_response.get_json()["runs"][0]["status"] == "cancelled"
    finally:
        client = None
        restore_db_env(previous_db_path, previous_db_backend)


def test_ingest_logs_returns_events_for_latest_run():
    client, previous_db_path, previous_db_backend = create_test_client()
    try:
        conn = get_db(
            client.application.config["DB_PATH"],
            db_backend=client.application.config["DB_BACKEND"],
        )
        try:
            run_id = create_ingest_run(conn, {
                "status": "completed",
                "imap_folder": "INBOX",
            })
            create_ingest_event(conn, {
                "run_id": run_id,
                "level": "info",
                "stage": "scheduler",
                "message": "Queued mailbox sync run.",
            })
            create_ingest_event(conn, {
                "run_id": run_id,
                "level": "info",
                "stage": "imap",
                "message": "Connected to mailbox.",
            })
        finally:
            conn.close()

        response = client.get("/api/ingest/logs")

        assert response.status_code == 200
        payload = response.get_json()
        assert payload["run_id"] == run_id
        assert len(payload["events"]) == 2
        assert payload["events"][0]["stage"] == "scheduler"
        assert payload["events"][1]["stage"] == "imap"
    finally:
        client = None
        restore_db_env(previous_db_path, previous_db_backend)


if __name__ == "__main__":
    tests = [
        test_domains_route_available_with_and_without_api_prefix,
        test_overview_route_available_with_and_without_api_prefix,
        test_ingest_status_route_available_with_and_without_api_prefix,
        test_ingest_logs_route_available_with_and_without_api_prefix,
        test_domain_summary_uses_dmarc_alignment_not_both_checks,
        test_overview_returns_domain_health_snapshot,
        test_stop_ingest_returns_conflict_when_nothing_is_running,
        test_stop_ingest_reconciles_stale_running_row,
        test_ingest_status_reconciles_stale_running_row,
        test_ingest_logs_reconciles_stale_running_row,
        test_ingest_logs_returns_events_for_latest_run,
        test_database_reset_clears_reports_and_runs,
    ]

    passed = 0
    failed = 0
    for test in tests:
        try:
            test()
            print(f"  PASS  {test.__name__}")
            passed += 1
        except Exception as exc:
            print(f"  FAIL  {test.__name__}: {exc}")
            failed += 1

    print(f"\n{passed} passed, {failed} failed")
    sys.exit(0 if failed == 0 else 1)