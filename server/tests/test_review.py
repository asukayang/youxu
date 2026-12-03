from datetime import datetime
from test_backend import task


def test_explicit_completed_time_survives_null_start(user):
    from app.ai import facts
    from app.db import engine

    a = task(user, "核查图纸", estimate_group="同类图纸")
    path = "/api/tasks/" + a["id"]
    user.patch(path, json={"version": 1, "status": "doing"})
    user.patch(path, json={"version": 2, "status": "done", "actual_minutes": 37})
    with engine.connect() as c:
        refs = facts(c, "admin", "核查图纸")["history_reference"]
    ref = next(x for x in refs if x["estimate_group"] == "同类图纸")
    assert ref["min_minutes"] == ref["max_minutes"] == 37


def test_facts_state_the_local_date_and_weekday(user, monkeypatch):
    from app import ai
    from app.ai import facts
    from app.db import engine

    monkeypatch.setattr(ai, 'now', lambda: datetime.fromisoformat('2035-01-08T00:05:00+00:00'))
    with engine.connect() as c:
        shown = facts(c, 'admin', '')
    clock, days = shown['now_local'], shown['days']
    assert clock == {'date': '2035-01-08', 'weekday': '周一', 'time': '08:05', 'timezone': 'Asia/Shanghai'}
    # The model looks dates up instead of doing weekday arithmetic: yesterday to three weeks out.
    assert len(days) == 22 and days[0] == {'date': '2035-01-07', 'weekday': '周日'}
    assert days[1] == {'date': '2035-01-08', 'weekday': '周一'} and days[12] == {'date': '2035-01-19', 'weekday': '周五'}
    assert days[-1] == {'date': '2035-01-28', 'weekday': '周日'}


def test_existing_date_deadline_risk_recomputed_when_meeting_added(user, monkeypatch):
    from app import tasks, worker

    clock = datetime.fromisoformat("2033-06-06T15:30:00+08:00")
    monkeypatch.setattr(tasks, "now", lambda: clock)
    a = task(user, "交付日期级", due_date="2033-06-06", remaining_minutes=60)
    b = task(user, "临时会议")
    from app.db import engine, rows

    def risk():
        with engine.connect() as c:
            return rows(
                c,
                "SELECT id FROM reminders WHERE task_id=:id AND kind='risk' AND active",
                id=a["id"],
            )

    assert not risk()
    r = user.post(
        "/api/tasks/" + b["id"] + "/slots",
        json={
            "kind": "fixed",
            "version": 1,
            "start": clock.isoformat(),
            "end": "2033-06-06T16:45:00+08:00",
        },
    )
    assert r.status_code == 200 and len(risk()) == 1
    assert (
        user.delete("/api/tasks/" + b["id"], params={"version": 2}).status_code == 200
    )
    assert not risk()
    clock = datetime.fromisoformat("2033-06-06T16:45:00+08:00")
    worker.scan()
    assert len(risk()) == 1
