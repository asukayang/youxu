import argparse, time, logging
from datetime import timedelta
from fastapi import APIRouter
from sqlalchemy.exc import SQLAlchemyError
from . import contracts, observability as obs
from .db import *
from .tasks import Owner, prefs, now, refresh_risks

TEXT = {
    "progress": "预计完成时间到了，现在进展如何？",
    "follow_up": "到约好的跟进时间了，资料或回复到了吗？",
    "due": "已到交付节点，请核对交付情况。",
    "start": "参考开始时间到了，准备开始吗？",
    "fixed": "已到固定约定的开始时间。",
    "risk": "按剩余工作量和可用时间，交付有风险。要不要调整安排？",
}
router = APIRouter(prefix="/api")


def scan():
    count = 0
    delivered = []
    with engine.begin() as c:
        for account in rows(
            c,
            "SELECT username FROM accounts a WHERE EXISTS (SELECT 1 FROM tasks t WHERE t.owner=a.username AND status IN ('doing','todo') AND (due_at IS NOT NULL OR due_date IS NOT NULL)) ORDER BY username FOR UPDATE SKIP LOCKED",
        ):
            refresh_risks(c, account["username"])
        for r in rows(
            c,
            "SELECT r.*,t.owner,t.title,t.status FROM reminders r JOIN tasks t ON t.id=r.task_id WHERE r.active AND NOT r.processed AND r.at<=now() ORDER BY r.at LIMIT 128 FOR UPDATE OF r SKIP LOCKED",
        ):
            if (
                r["status"] == "done"
                or (
                    r["status"] in ("paused", "waiting")
                    and r["kind"] not in ("follow_up", "due")
                )
                or (r["kind"] == "follow_up" and r["status"] != "waiting")
            ):
                query(c, "UPDATE reminders SET active=false WHERE id=:id", id=r["id"])
                continue
            query(
                c,
                "INSERT INTO notices(id,reminder_id,text) VALUES(:id,:rid,:txt) ON CONFLICT(reminder_id) DO NOTHING",
                id=uid(),
                rid=r["id"],
                txt=r["title"] + "：" + TEXT[r["kind"]],
            )
            query(c, "UPDATE reminders SET processed=true WHERE id=:id", id=r["id"])
            count += 1
            delivered.append({"owner":r["owner"],"task_id":r["task_id"],"reminder_id":r["id"],"kind":r["kind"]})
            p = prefs(c, r["owner"])
            if (
                r["kind"] == "progress"
                and p.repeat_minutes
                and r["step"] < p.repeat_limit
            ):
                query(
                    c,
                    "INSERT INTO reminders(id,task_id,kind,at,revision,step) VALUES(:id,:t,:k,:a,:v,:s)",
                    id=uid(),
                    t=r["task_id"],
                    k=r["kind"],
                    a=now() + timedelta(minutes=p.repeat_minutes),
                    v=r["revision"],
                    s=r["step"] + 1,
                )
    for entry in delivered:
        obs.emit("reminder.created", module="worker", **entry)
    return count


@router.get("/notifications", response_model=contracts.Inbox)
def inbox(o: Owner, after: str | None = None):
    with engine.begin() as c:
        since = (
            one(
                c,
                "SELECT n.created_at,n.id FROM notices n JOIN reminders r ON r.id=n.reminder_id JOIN tasks t ON t.id=r.task_id WHERE t.owner=:o AND n.id=:a",
                o=o,
                a=after,
            )
            if after
            else None
        )
        sql = "SELECT n.id,r.task_id,r.kind,n.text,n.created_at,n.read_at,n.received_at FROM notices n JOIN reminders r ON r.id=n.reminder_id JOIN tasks t ON t.id=r.task_id WHERE t.owner=:o AND r.active"
        notices = rows(
            c,
            sql
            + (" AND (n.created_at,n.id)>(:s,:id)" if since else "")
            + " ORDER BY n.created_at,n.id LIMIT 250",
            o=o,
            s=since and since["created_at"],
            id=after,
        )
        return {"items": notices}


@router.post("/notifications/{nid}/received")
def received(nid: str, o: Owner):
    with engine.begin() as c:
        hit = one(
            c,
            "UPDATE notices n SET received_at=COALESCE(n.received_at,now()) FROM reminders r JOIN tasks t ON t.id=r.task_id WHERE n.reminder_id=r.id AND n.id=:id AND t.owner=:o RETURNING n.received_at",
            id=nid,
            o=o,
        )
        if not hit:
            raise Problem(404, "未找到提醒")
        return hit


@router.post("/notifications/{nid}/read", response_model=contracts.ReadReceipt)
def read_notification(nid: str, o: Owner):
    with engine.begin() as c:
        hit = one(
            c,
            "UPDATE notices n SET read_at=COALESCE(n.read_at,now()),received_at=COALESCE(n.received_at,now()) FROM reminders r JOIN tasks t ON t.id=r.task_id WHERE n.reminder_id=r.id AND n.id=:id AND t.owner=:o RETURNING n.read_at",
            id=nid,
            o=o,
        )
        if not hit:
            raise Problem(404, "未找到提醒")
        return hit


if __name__ == "__main__":
    os.environ.setdefault("LOG_SERVICE", "worker")
    obs.configure()
    obs.emit("service.started", module="worker")
    p = argparse.ArgumentParser()
    p.add_argument("--once", action="store_true")
    args = p.parse_args()
    while True:
        try:
            scan()
        except Exception as exc:
            obs.emit("worker.failed", module="worker", level="ERROR", exc=exc)
            if args.once:
                raise SystemExit(1)
        if args.once:
            break
        time.sleep(15)
