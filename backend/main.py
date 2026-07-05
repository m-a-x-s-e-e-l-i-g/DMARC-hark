import os

from flask import Flask
from flask_cors import CORS

from app.api import api
from app.database import init_db
from app.ingest import ensure_ingest_worker_running


def _ingest_autostart_enabled():
    return os.environ.get("AUTO_START_INGEST", "1").strip().lower() in {"1", "true", "yes", "on"}


def _ingest_config_from_env():
    required = ("IMAP_HOST", "IMAP_USER", "IMAP_PASS")
    missing = [key for key in required if not os.environ.get(key)]
    if missing:
        return None, missing

    return {
        "IMAP_HOST": os.environ["IMAP_HOST"],
        "IMAP_PORT": os.environ.get("IMAP_PORT", "993"),
        "IMAP_USER": os.environ["IMAP_USER"],
        "IMAP_PASS": os.environ["IMAP_PASS"],
        "IMAP_FOLDER": os.environ.get("IMAP_FOLDER", "INBOX"),
    }, []


def create_app():
    app = Flask(__name__)

    configured_backend = os.environ.get("DB_BACKEND", "").strip().lower()
    if configured_backend and configured_backend != "clickhouse":
        raise RuntimeError("DB_BACKEND no longer supports runtime switching; use ClickHouse.")

    db_backend = "clickhouse"
    db_path = os.environ.get("DB_PATH", "dmarc.db")
    app.config["DB_BACKEND"] = db_backend
    app.config["DB_PATH"] = db_path

    CORS(app)

    conn = init_db(db_path, db_backend=db_backend)
    conn.close()

    app.register_blueprint(api)

    if _ingest_autostart_enabled():
        ingest_config, missing = _ingest_config_from_env()
        if missing:
            app.logger.warning(
                "Mailbox sync auto-start skipped. Missing env vars: %s",
                ", ".join(missing),
            )
        else:
            result = ensure_ingest_worker_running(ingest_config, db_path, db_backend=db_backend)
            if result.get("error"):
                app.logger.error("Mailbox sync auto-start failed: %s", result["error"])

    return app


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    create_app().run(host="0.0.0.0", port=port, debug=False)
