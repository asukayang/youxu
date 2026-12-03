"""Offline protocol and action regression tests; never connect to a database."""

import importlib
import json
import os
from datetime import datetime, timezone
from time import monotonic
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError


@pytest.fixture
def stream_module(monkeypatch):
    if "DATABASE_URL" not in os.environ:
        monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://unused@127.0.0.1/unused")
    return importlib.import_module("app.chat_stream")


def response_for(chunks):
    body = ": keep-alive\n\n" + "".join("data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n" for chunk in chunks) + "data: [DONE]\n\n"
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body.encode())


def test_upstream_reasons_before_action_and_ignores_usage(stream_module, monkeypatch):
    seen = []
    def handle(request):
        seen.append(json.loads(request.content))
        return response_for([
            {"choices": [{"delta": {"reasoning_content": "核对已有任务"}}]},
            {"choices": [{"delta": {"content": '{"action":"clarify",'}}]},
            {"choices": [{"delta": {"content": '"question":"哪个任务？"'}, "finish_reason": None}]},
            {"choices": [{"delta": {"content": "}"}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"total_tokens": 30}},
        ])
    client = httpx.Client
    monkeypatch.setattr(stream_module.httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(handle), **kw))
    output = stream_module.completion_stream({"base_url": "https://api.deepseek.com", "model": "test"}, "not-a-key", [], monotonic()+10)
    assert next(output) == ("reasoning", "核对已有任务")
    assert next(output) == ("action", {"action": "clarify", "question": "哪个任务？"})
    assert list(output) == [] and seen[0]["stream"] is True


@pytest.mark.parametrize("finish", [None, "length", "content_filter"])
def test_even_valid_json_is_not_executed_if_stream_incomplete(stream_module, monkeypatch, finish):
    client = httpx.Client
    monkeypatch.setattr(stream_module.httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(
        lambda r: response_for([{"choices": [{"delta": {"content": '{"action":"reject"}'}, "finish_reason": finish}]}])), **kw))
    with pytest.raises(stream_module.Problem, match="未完整结束"):
        list(stream_module.completion_stream({"base_url":"https://api.deepseek.com","model":"test"}, "not-a-key", [], monotonic()+10))


def test_deadline_update_needs_no_duration_and_clears_old_clock(stream_module, monkeypatch):
    ai = stream_module.ai
    saved = []
    def update(c, owner, tid, edit):
        saved.append(edit.model_dump(exclude_unset=True))
        return {"title": "视频剪辑", "due_at": None, "due_date": edit.due_date}
    monkeypatch.setattr(ai, "update", update)
    monkeypatch.setattr(ai, "query", lambda *args, **kwargs: None)
    # This offline case isolates the semantics of the patch. Canonical receipt reads
    # are exercised against PostgreSQL in test_turn_context.py.
    monkeypatch.setattr(ai.tc, "task_nodes", lambda *args: [])
    action = ai.Action.validate_python({"action":"update_task", "task_id":"video", "patch":{"due_date":"2026-11-29"}, "interpretation":"下周一开始前，即周日结束前。"})
    result = ai.execute(None, "admin", action, "剪辑放到下周一之前完成", {"tasks":[{"id":"video","version":3}]})
    assert saved[0]["version"] == 3 and saved[0]["due_at"] is None
    assert "remaining_minutes" not in saved[0]
    assert "2026-11-29" in result["text"] and result["action"] == "update_task"
    assert saved[0]["constraint_note"] == "剪辑放到下周一之前完成"


@pytest.mark.parametrize("patch", [{}, {"due_date":"2026-11-29","due_at":"2026-11-30T17:00:00+08:00"}, {"title":None}, {"status":"done"}])
def test_update_patch_rejects_empty_conflicting_and_unauthorized_fields(stream_module, patch):
    with pytest.raises(ValidationError):
        stream_module.ai.Action.validate_python({"action":"update_task", "task_id":"video", "patch":patch})


def test_update_rejects_unknown_task_before_writing(stream_module, monkeypatch):
    write = []
    monkeypatch.setattr(stream_module.ai, "update", lambda *args: write.append(args))
    action = stream_module.ai.Action.validate_python({"action":"update_task", "task_id":"not-owned", "patch":{"due_date":"2026-11-29"}})
    with pytest.raises(stream_module.Problem):
        stream_module.ai.execute(None, "admin", action, "延期", {"tasks":[]})
    assert write == []


def test_http_endpoint_delivers_sse_without_json_coercion_or_proxy_buffering(stream_module, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.auth import who
    monkeypatch.setitem(app.dependency_overrides, who, lambda: "admin")
    monkeypatch.setattr(stream_module, "accept", lambda owner, data: ({"request_id":data.request_id}, False))
    entries = [
        {"type":"result", "request_id":"http-turn", "attempt":1, "sequence":1,
         "data":{"action":"clarify","text":"已核对","candidate":None}},
        {"type":"done", "request_id":"http-turn", "attempt":1, "sequence":2, "data":{"status":"succeeded"}},
    ]
    monkeypatch.setattr(stream_module, "events_after", lambda *args: ({"status":"succeeded","sequence":2}, entries))
    # No lifespan context: this transport-only check must never bootstrap a database.
    client = TestClient(app)
    try:
        response = client.post("/api/chat/messages/stream", json={"text":"查询", "request_id":"http-turn"})
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["x-accel-buffering"] == "no"
        assert "no-transform" in response.headers["cache-control"]
        decoded = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        assert decoded == entries
    finally:
        client.close()
