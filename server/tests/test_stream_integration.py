"""Requires the isolated *_test PostgreSQL database, never the user's task database."""

import json
import uuid

import pytest
from test_backend import task


def events(response):
    assert response.status_code == 200, response.text
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def configured(user, monkeypatch):
    from app import ai
    monkeypatch.setattr(ai, "completion", lambda *a: {"action":"clarify","question":"测试"})
    assert user.put("/api/settings/model", json={"api_key":"offline-test-only","model":"test"}).status_code == 200


def test_stream_updates_existing_deadline_and_replays_without_duplicates(user, monkeypatch):
    from app import chat_stream
    configured(user, monkeypatch)
    t = task(user, "视频剪辑", due_at="2026-11-27T17:00:00+08:00")
    calls = []
    def model(*args):
        calls.append(True)
        yield "reasoning", "定位原任务，修改交付期限。"
        yield "action", {"action":"update_task", "task_id":t["id"], "patch":{"due_date":"2026-11-29"}}
    monkeypatch.setattr(chat_stream, "completion_stream", model)
    body = {"text":"视频剪辑改到下周一之前完成", "request_id":uuid.uuid4().hex}
    out = events(user.post("/api/chat/messages/stream", json=body))
    assert out[0]["type"] == "accepted" and out[-1]["type"] == "done"
    assert [e["type"] for e in out].index("reasoning_delta") < [e["type"] for e in out].index("result")
    current = user.get("/api/tasks/" + t["id"]).json()
    assert current["due_date"] == "2026-11-29" and current["due_at"] is None
    assert current["remaining_minutes"] is None and current["version"] == 2
    assert events(user.post("/api/chat/messages/stream", json=body)) == out
    assert calls == [True]
    history = [m for m in user.get("/api/chat/messages").json()["items"] if m["request_id"] == body["request_id"]]
    assert len(history) == 2 and history[1]["status"] == "succeeded"
    assert history[1]["reasoning"] == "定位原任务，修改交付期限。"
    resumed = events(user.get(f'/api/chat/runs/{body["request_id"]}/events', params={"after":out[-3]["sequence"]}))
    assert resumed == out[-2:]


def test_failed_turn_survives_and_retry_reuses_original_message_pair(user, monkeypatch):
    from app import chat_stream
    configured(user, monkeypatch)
    body = {"text":"记录视频剪辑", "request_id":uuid.uuid4().hex}
    def unavailable(*args):
        raise chat_stream.Problem(502, "模型服务暂不可用", "model_unavailable")
    monkeypatch.setattr(chat_stream, "completion_stream", unavailable)
    failed = events(user.post("/api/chat/messages/stream", json=body))
    assert failed[-1]["data"]["status"] == "failed"
    assert failed[-2]["data"]["code"] == "model_unavailable"
    monkeypatch.setattr(chat_stream, "completion_stream", lambda *a: iter([("action", {"action":"record_task","task":{"title":"重试后的视频剪辑"}})]))
    success = events(user.post("/api/chat/messages/stream", json=body))
    assert all(e["attempt"] == 2 for e in success)
    assert success[-1]["data"]["status"] == "succeeded"
    items = user.get("/api/chat/messages").json()["items"]
    assert len([m for m in items if m["request_id"] == body["request_id"]]) == 2
    assert len([t for t in user.get("/api/tasks").json()["items"] if t["title"] == "重试后的视频剪辑"]) == 1


@pytest.mark.parametrize('conflict_again', [False, True])
def test_kickoff_conflict_reselects_once_and_records_task_once(user, monkeypatch, conflict_again):
    from app import chat_stream
    configured(user, monkeypatch)
    title = f'流式开工冲突重选-{conflict_again}'
    calls = []
    def model(cfg, key, messages, deadline, budget):
        calls.append(messages)
        plan = ({'kickoff_mode': 'schedule', 'kickoff': [{'task_index': 0,
                 'start': '2020-01-01T09:00:00+08:00', 'end': '2020-01-01T09:17:00+08:00', 'reason': '拟开工'}]}
                if len(calls) == 1 or conflict_again else {'kickoff_mode': 'no_capacity', 'unscheduled_reason': '没有合适空档'})
        yield 'action', {'action': 'record_task', 'task': {'title': title}, **plan}
    monkeypatch.setattr(chat_stream, 'completion_stream', model)
    body = {'text': '记下并安排开工', 'request_id': uuid.uuid4().hex}
    out = events(user.post('/api/chat/messages/stream', json=body))
    assert out[-1]['data']['status'] == 'succeeded', out[-2:]
    created = [t for t in user.get('/api/tasks').json()['items'] if t['title'] == title]
    if conflict_again:  # nothing the model chose could be saved: a plain question, no task, no error
        assert out[-2]['data']['action'] == 'clarify' and '已经过去' in out[-2]['data']['text']
        assert not created and len(calls) == 3
    else:
        assert out[-2]['data']['action'] == 'record_task' and len(created) == 1 and len(calls) == 2
    assert events(user.post('/api/chat/messages/stream', json=body)) == out
    assert len(calls) == (3 if conflict_again else 2)


def test_inflight_replay_does_not_launch_twice_and_owner_isolation(user, monkeypatch):
    from app import ai, chat_stream
    from app.db import engine
    rid = uuid.uuid4().hex
    data = ai.Chat(text="暂存一条消息", request_id=rid)
    run, launch = chat_stream.accept("admin", data)
    assert launch is True
    assert chat_stream.accept("admin", data)[1] is False
    with pytest.raises(chat_stream.Problem) as e:
        chat_stream.accept("admin", ai.Chat(text="不同内容", request_id=rid))
    assert e.value.status == 409
    with pytest.raises(chat_stream.Problem) as e:
        chat_stream.snapshot("not-owner", rid)
    assert e.value.status == 404
    with engine.begin() as c:
        chat_stream.fail(c, run, chat_stream.Problem(503, "测试中止"))


def test_change_made_elsewhere_is_seen_before_acting(user, monkeypatch):
    from app import chat_stream, tasks
    from app.db import engine
    configured(user, monkeypatch)
    t = task(user, "并发编辑剪辑", due_date="2026-11-27")
    calls = []
    def model(*args):
        calls.append(args[2])
        if len(calls) == 1:  # the person edits the deadline in the calendar while the model is thinking
            with engine.begin() as c:
                tasks.update(c, "admin", t["id"], tasks.EditTask(version=1, due_date="2026-12-02"))
            yield "action", {"action":"update_task","task_id":t["id"],"patch":{"due_date":"2026-11-29"}}
        else:
            assert '"due_date": "2026-12-02"' in calls[-1][-1]["content"]
            yield "action", {"action":"clarify","question":"这项任务的期限刚改成了 12-02，还要改成 11-29 吗？"}
    monkeypatch.setattr(chat_stream, "completion_stream", model)
    out = events(user.post("/api/chat/messages/stream", json={"text":"剪辑延期", "request_id":uuid.uuid4().hex}))
    assert out[-1]["data"]["status"] == "succeeded" and out[-2]["data"]["action"] == "clarify"
    assert len(calls) == 2
    assert user.get("/api/tasks/"+t["id"]).json()["due_date"] == "2026-12-02"
