from datetime import datetime, timedelta, timezone
from test_backend import task


def test_worker_fetch_is_not_device_delivery(user):
    from app.worker import scan

    t = task(
        user,
        "送达测试",
        due_at=(datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),
    )
    scan()

    def notification():
        return next(
            n
            for n in user.get("/api/notifications").json()["items"]
            if n["task_id"] == t["id"]
        )

    n = notification()
    assert n["received_at"] is None and n["read_at"] is None
    assert user.post("/api/notifications/" + n["id"] + "/received").status_code == 200
    assert notification()["received_at"] and notification()["read_at"] is None
