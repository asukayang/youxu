import base64, os, secrets, uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from alembic.config import Config
from alembic import command


@pytest.fixture(scope="session")
def api():
    raw = os.getenv("TEST_DATABASE_URL")
    if not raw:
        pytest.skip("set TEST_DATABASE_URL to isolated local *_test PostgreSQL")
    url = make_url(raw).set(drivername="postgresql+psycopg")
    assert url.host in ("localhost", "127.0.0.1") and url.database.endswith("_test")
    engine = create_engine(url)
    schema = "test_" + uuid.uuid4().hex
    with engine.begin() as c:
        c.execute(text("CREATE SCHEMA " + schema))
    os.environ.update(
        DATABASE_URL=url.update_query_dict(
            {"options": "-csearch_path=" + schema}
        ).render_as_string(hide_password=False),
        ADMIN_PASSWORD=secrets.token_urlsafe(),
        MODEL_ENCRYPTION_KEY=base64.urlsafe_b64encode(os.urandom(32)).decode(),
    )
    try:
        assert Path("alembic.ini").exists(), "migration entry missing"
        command.upgrade(Config("alembic.ini"), "head")
        from app.main import app

        with TestClient(app) as client:
            yield client
    finally:
        with engine.begin() as c:
            c.execute(text("DROP SCHEMA " + schema + " CASCADE"))
        engine.dispose()


@pytest.fixture
def user(api):
    api.cookies.clear()
    api.headers.pop("X-CSRF-Token", None)
    r = api.post(
        "/api/session",
        json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]},
    )
    assert r.status_code == 200
    api.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return api


@pytest.fixture
def empty_account(api):
    """The suite shares one account; a module can start each test from a clean calendar."""
    from app.db import engine, query

    with engine.begin() as c:
        for table, scope in [
            ("chat_runs", ""),
            ("chat_events", ""),
            ("messages", " WHERE owner='admin'"),
            ("receipts", " WHERE owner='admin'"),
            ("reminders", ""),
            ("progress", ""),
            ("permits", ""),
            ("slots", ""),
            ("tasks", " WHERE owner='admin'"),
            ("candidates", " WHERE owner='admin'"),
        ]:
            query(c, "DELETE FROM " + table + scope)
