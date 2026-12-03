import secrets
from datetime import datetime, timedelta, timezone


def task(c, title="报价", **kw):
    r = c.post("/api/tasks", json={"title": title, **kw})
    assert r.status_code == 201
    return r.json()


def test_manual_chain(user):
    a = task(user, request_id="new")
    assert a["remaining_minutes"] is None and a["version"] == 1
    assert task(user, request_id="new")["id"] == a["id"]
    assert (
        user.post("/api/tasks", json={"request_id": "new", "title": "其他"}).status_code
        == 409
    )
    path = "/api/tasks/" + a["id"]
    assert user.patch(path, json={"title": "改名", "version": 1}).json()["version"] == 2
    assert user.patch(path, json={"title": "覆盖", "version": 1}).status_code == 409
    assert user.get(path).json()["title"] == "改名"
    assert user.get("/api/tasks").json()["items"]
    user.headers.pop("X-CSRF-Token")
    assert user.patch(path, json={"version": 2, "title": "no"}).status_code == 403


def test_schedule_progress(user):
    a = task(user, "方案")
    p = "/api/tasks/" + a["id"]
    s = {
        "start": "2030-11-25T09:00:00+08:00",
        "end": "2030-11-25T10:00:00+08:00",
        "kind": "reference",
        "version": 1,
    }
    assert user.post(p + "/slots", json=s).status_code == 200
    b = task(user, "会议")
    assert (
        user.post(
            "/api/tasks/" + b["id"] + "/slots", json={**s, "kind": "fixed"}
        ).status_code
        == 409
    )
    assert (
        user.patch(
            p,
            json={
                "version": 2,
                "status": "waiting",
                "follow_up_at": s["start"],
                "actual_minutes": 12,
                "note": "等待资料",
            },
        ).status_code
        == 200
    )
    events = user.get(
        "/api/schedule", params={"from": s["start"], "to": s["end"]}
    ).json()["items"]
    mine = [e for e in events if e["task_id"] == a["id"]]
    # Waiting holds the scheduled time instead of deleting it.
    assert [e["kind"] for e in mine] == ["reference", "follow_up"]
    assert all(e["held"] and e["task_status"] == "waiting" for e in mine)
    assert user.get(p + "/progress").json()["items"][0]["actual_minutes"] == 12


def test_deepseek_offline(user, monkeypatch):
    from app import ai

    monkeypatch.setattr(
        ai,
        "completion",
        lambda *args: {"action": "clarify", "question": "需要安排哪一项工作？"},
    )
    assert (
        user.post(
            "/api/chat/messages",
            json={"text": "帮我记录", "request_id": "missing-config"},
        ).status_code
        == 503
    )
    key = secrets.token_hex(16)
    r = user.put(
        "/api/settings/model",
        json={
            "base_url": "https://api.deepseek.com",
            "model": "deepseek-chat",
            "api_key": key,
        },
    )
    assert r.status_code == 200 and key not in r.text
    assert user.get("/api/settings/model").json()["configured"]
    assert (
        user.put(
            "/api/settings/model", json={"base_url": "https://localhost", "model": "m"}
        ).status_code
        == 422
    )


def test_worker_idempotent(user):
    from app.worker import scan

    due = datetime.now(timezone.utc) - timedelta(minutes=2)
    a = task(user, "已到交付时间", due_at=due.isoformat())
    scan()
    scan()
    items = [
        e
        for e in user.get("/api/notifications").json()["items"]
        if e["task_id"] == a["id"]
    ]
    assert len(items) == 1
    assert (
        user.post("/api/notifications/" + items[0]["id"] + "/read").status_code == 200
    )
    user.patch("/api/tasks/" + a["id"], json={"version": 1, "status": "done"})
    scan()
    assert not [
        e
        for e in user.get("/api/notifications").json()["items"]
        if e["task_id"] == a["id"]
    ]
