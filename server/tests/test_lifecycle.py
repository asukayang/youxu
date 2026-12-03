import secrets, uuid
from datetime import datetime, timedelta, timezone
from test_backend import task


def test_followup_repeat_progress_feedback_resets_old_prompt(user):
    from app.worker import scan
    from app.db import engine, query

    t = task(user, "进度询问", remaining_minutes=10)
    p = "/api/tasks/" + t["id"]
    # The question is asked only once the estimate is covered by scheduled time.
    assert (
        user.post(
            p + "/slots",
            json={"version": 1, "start": "2030-11-26T09:00:00+08:00", "end": "2030-11-26T09:10:00+08:00"},
        ).status_code
        == 200
    )
    prefs = user.get("/api/settings/preferences").json()
    user.put(
        "/api/settings/preferences",
        json={**prefs, "repeat_minutes": 5, "repeat_limit": 1},
    )
    r = user.patch(p, json={"version": 2, "status": "doing"}).json()
    assert r["expected_end"]
    with engine.begin() as c:
        query(
            c,
            "UPDATE reminders SET at=now()-interval '1 second' WHERE kind='progress' AND task_id=:id",
            id=t["id"],
        )
    scan()
    scan()
    with engine.begin() as c:
        query(
            c,
            "UPDATE reminders SET at=now()-interval '1 second' WHERE step=1 AND task_id=:id",
            id=t["id"],
        )
    scan()
    scan()
    seen = [
        n
        for n in user.get("/api/notifications").json()["items"]
        if n["task_id"] == t["id"]
    ]
    assert len(seen) == 2
    assert (
        user.patch(p, json={"version": r["version"], "status": "paused", "note": "打断了"}).json()[
            "expected_end"
        ]
        is None
    )
    scan()
    assert not [
        n
        for n in user.get("/api/notifications").json()["items"]
        if n["task_id"] == t["id"]
    ]


def test_manual_move_rolls_back_on_conflict(user):
    a = task(user, "日程修正")
    p = "/api/tasks/" + a["id"]
    x = "2030-11-26T09:00:00+08:00"
    y = "2030-11-26T10:00:00+08:00"
    z = "2030-11-26T11:00:00+08:00"
    user.post(p + "/slots", json={"version": 1, "start": x, "end": y})
    q = "/api/tasks/" + task(user, "固定会")["id"]
    user.post(q + "/slots", json={"version": 1, "kind": "fixed", "start": y, "end": z})

    def slot():
        return next(
            i
            for i in user.get("/api/schedule", params={"from": x, "to": z}).json()[
                "items"
            ]
            if i["task_id"] == a["id"]
        )

    s = slot()
    r = user.patch(p + "/slots/" + s["id"], json={"version": 2, "start": y, "end": z})
    assert r.status_code == 409 and slot()["id"] == s["id"]
    r = user.delete(p + "/slots/" + s["id"], params={"version": 2})
    assert r.status_code == 200


def test_secret_in_chat_is_not_forwarded(user, monkeypatch):
    from app import ai

    monkeypatch.setattr(
        ai,
        "completion",
        lambda *args: (_ for _ in ()).throw(RuntimeError("unexpected network request")),
    )
    r = user.post(
        "/api/chat/messages",
        json={
            "text": "我的 API key 是 sk-" + secrets.token_hex(16),
            "request_id": uuid.uuid4().hex,
        },
    )
    assert r.status_code == 422
