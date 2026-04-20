import os
import sys
import tempfile


sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from main import create_app


def create_test_client():
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    previous_db_path = os.environ.get("DB_PATH")
    os.environ["DB_PATH"] = db_path

    app = create_app()
    app.config["TESTING"] = True

    client = app.test_client()
    return client, db_path, previous_db_path


def restore_db_path(previous_db_path):
    if previous_db_path is None:
        os.environ.pop("DB_PATH", None)
    else:
        os.environ["DB_PATH"] = previous_db_path


def cleanup_db_path(db_path):
    try:
        os.remove(db_path)
    except FileNotFoundError:
        pass


def test_domains_route_available_with_and_without_api_prefix():
    client, db_path, previous_db_path = create_test_client()
    try:
        direct = client.get("/domains")
        prefixed = client.get("/api/domains")

        assert direct.status_code == 200
        assert prefixed.status_code == 200
        assert direct.get_json() == prefixed.get_json()
    finally:
        client = None
        cleanup_db_path(db_path)
        restore_db_path(previous_db_path)


def test_ingest_status_route_available_with_and_without_api_prefix():
    client, db_path, previous_db_path = create_test_client()
    try:
        direct = client.get("/ingest/status")
        prefixed = client.get("/api/ingest/status")

        assert direct.status_code == 200
        assert prefixed.status_code == 200
        assert direct.get_json() == prefixed.get_json()
    finally:
        client = None
        cleanup_db_path(db_path)
        restore_db_path(previous_db_path)


if __name__ == "__main__":
    tests = [
        test_domains_route_available_with_and_without_api_prefix,
        test_ingest_status_route_available_with_and_without_api_prefix,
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