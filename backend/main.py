import os

from flask import Flask
from flask_cors import CORS

from app.api import api
from app.database import init_db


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

    return app


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    create_app().run(host="0.0.0.0", port=port, debug=False)
