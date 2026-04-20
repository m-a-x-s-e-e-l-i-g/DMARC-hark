import os

from dotenv import load_dotenv
from flask import Flask
from flask_cors import CORS

from app.api import api
from app.database import init_db

load_dotenv()


def create_app():
    app = Flask(__name__)

    db_path = os.environ.get("DB_PATH", "dmarc.db")
    app.config["DB_PATH"] = db_path

    CORS(app)

    conn = init_db(db_path)
    conn.close()

    app.register_blueprint(api)

    return app


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    create_app().run(host="0.0.0.0", port=port, debug=False)
