import importlib
import json
import os
from datetime import datetime, timedelta, timezone

import pytest


@pytest.fixture
def diagnostics(monkeypatch, tmp_path):
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    monkeypatch.setenv("LOG_SERVICE", "tests")
    if "DATABASE_URL" not in os.environ:
        monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://unused@127.0.0.1/unused")
    obs = importlib.import_module("app.observability")
    obs.configure()
    return obs


def test_redaction_removes_credentials_and_business_content(diagnostics):
    obs = diagnostics
    obs.emit("test.event", owner="alice", trace_id="turn-a", api_key="private-key",
             apiKey="camel-private", access_token="access-private",
             password="private-password", body={"text":"private-message"}, reasoning="private-reasoning",
             detail="Bearer private-token sk-abcdefghijklmnop postgres://alice:private-pass@localhost/db")
    result = obs.read("alice", trace_id="turn-a")
    encoded = json.dumps(result)
    for value in ["private-key","private-password","private-message","private-reasoning","private-token","sk-abcdefghijklmnop","private-pass","camel-private","access-private"]:
        assert value not in encoded
    assert result["items"][0]["fields"]["body"] == "[redacted]"


def test_logs_filter_by_owner_trace_http_id_and_module(diagnostics):
    obs = diagnostics
    with obs.bind(owner="alice", trace_id="turn-a", http_request_id="http-a"):
        obs.emit("action.validation_failed", module="chat", level="ERROR", issues=[{"field":["patch","due_date"],"rule":"date_parsing"}])
    obs.emit("private.event", owner="bob", trace_id="turn-a", module="chat", level="ERROR")
    assert len(obs.read("alice", trace_id="http-a", level="ERROR", module="chat")["items"]) == 1
    assert obs.read("alice", trace_id="no-such-trace")["items"] == []
    assert len(obs.read("bob", trace_id="turn-a")["items"]) == 1


def test_exception_retains_code_location_without_exception_input(diagnostics):
    obs = diagnostics
    try:
        raise ValueError("private-business-value password=secret-value")
    except Exception as exc:
        obs.emit("test.failed", owner="alice", level="ERROR", exc=exc)
    record = obs.read("alice")["items"][0]
    assert record["fields"]["exception"]["type"].endswith("ValueError")
    assert record["fields"]["exception"]["frames"][-1]["line"] > 0
    assert "test_diagnostics.py" in record["fields"]["exception"]["frames"][-1]["file"]
    assert "secret-value" not in json.dumps(record)
    assert "private-business-value" not in json.dumps(record)


def test_retention_and_bad_lines_do_not_hide_valid_errors(diagnostics):
    obs = diagnostics
    now = datetime.now(timezone.utc)
    base = {"id":"past","level":"ERROR","module":"api","event":"test.failed","owner":"alice",
            "trace_id":"old-turn","http_request_id":None,"version":"test","fields":{}}
    directory = obs._directory
    path = directory / "tests-fixture-errors.jsonl"
    lines = [b"bad-json", json.dumps({**base,"timestamp":(now-timedelta(days=10)).isoformat()}).encode(),
             json.dumps({**base,"id":"expired","timestamp":(now-timedelta(days=31)).isoformat()}).encode()]
    path.write_bytes(b"\n".join(lines)+b"\n")
    result = obs.read("alice", trace_id="old-turn", since=now-timedelta(days=32))
    assert [v["id"] for v in result["items"]] == ["past"]


def test_unwritable_log_files_do_not_break_business(diagnostics, monkeypatch, tmp_path):
    obs = diagnostics
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "another"))
    monkeypatch.setattr(obs, "RotatingFileHandler", lambda *a, **k: (_ for _ in ()).throw(PermissionError()))
    assert obs.emit("test.event", owner="alice") is not None
    assert obs.read("alice")["storage_available"] is False


def test_diagnostics_endpoints_enforce_owner_and_reject_raw_payload(diagnostics, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.auth import who
    monkeypatch.setitem(app.dependency_overrides, who, lambda: "alice")
    diagnostics.emit("test.owner", owner="bob", trace_id="same-trace")
    client = TestClient(app)
    try:
        body = {"event":"client.error","module":"web","level":"ERROR","trace_id":"same-trace","code":"vue_error"}
        assert client.post("/api/diagnostics/client", json=body).status_code == 200
        result = client.get("/api/diagnostics/logs", params={"trace_id":"same-trace"})
        assert result.status_code == 200
        assert [v["event"] for v in result.json()["items"]] == ["client.error"]
        assert client.post("/api/diagnostics/client", json={**body,"password":"never-store"}).status_code == 422
        assert client.get("/api/diagnostics/logs", params={"limit":501}).status_code == 422
        assert "never-store" not in json.dumps(diagnostics.read("alice"))
    finally:
        client.close()
