"""Opt-in check with the real configured model, in a throwaway schema. Never writes the task database.

    docker compose ... run --rm -T --no-deps -v <server/app>:/srv/app:ro -v <this file>:/srv/probe.py:ro \
        -v <an empty host dir>:/out -e REHEARSE_REPORT=/out/report.txt api python /srv/probe.py
"""
import base64
import json
import os
import secrets
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

TZ = timezone(timedelta(hours=8))
KEYS = {"test": ["测试与修改"], "parts": ["片段生成", "片段"], "clips": ["整部视频剪辑", "视频剪辑", "剪辑"], "report": ["周报整理"]}
problems = []


def out(line=""):
    print(line, flush=True)
    if os.environ.get("REHEARSE_REPORT"):
        with open(os.environ["REHEARSE_REPORT"], "a", encoding="utf-8") as report:
            report.write(line + "\n")


def real_model():
    url = make_url(os.environ["DATABASE_URL"])
    engine = create_engine(url.set(drivername="postgresql+psycopg"))
    with engine.connect() as c:
        stored = c.execute(text("SELECT model_config FROM accounts WHERE username='admin'")).scalar()
    engine.dispose()
    if not stored or not stored.get("encrypted"):
        sys.exit("the task database has no model configured for admin")
    data = base64.urlsafe_b64decode(stored["encrypted"])
    key = AESGCM(base64.urlsafe_b64decode(os.environ["MODEL_ENCRYPTION_KEY"])).decrypt(data[:12], data[12:], b"admin")
    return {"base_url": stored["base_url"], "model": stored["model"], "api_key": key.decode()}, url


def scratch(url):
    admin = url.set(database="youxu_test")
    schema = "rehearse_" + uuid.uuid4().hex[:12]
    engine = create_engine(admin)
    with engine.begin() as c:
        c.execute(text("CREATE SCHEMA " + schema))
    engine.dispose()
    os.environ["DATABASE_URL"] = admin.update_query_dict({"options": "-csearch_path=" + schema}).render_as_string(hide_password=False)
    os.environ.update(ADMIN_PASSWORD=secrets.token_urlsafe(),
                      MODEL_ENCRYPTION_KEY=base64.urlsafe_b64encode(os.urandom(32)).decode())
    return engine, schema


def coming(start, weekday):
    day = start
    while day.weekday() != weekday or day == start:
        day += timedelta(days=1)
    return day


def local(iso):
    return datetime.fromisoformat(iso).astimezone(TZ)


def fmt(moment):
    return moment.strftime("%m-%d %H:%M")


def run(model):
    from fastapi.testclient import TestClient
    from app.main import app

    today = datetime.now(TZ).date()
    if today.weekday() > 4 or (today.weekday() == 4 and datetime.now(TZ).hour >= 15):
        out("这个场景需要“本周五”还没到下午：周末或周五 15 点之后不适用，今天不跑。")
        sys.exit(2)
    # The Friday of the current week (today, when it is Friday) and the Monday of next week.
    fri = today + timedelta(days=(4 - today.weekday()) % 7)
    sat, sun = fri + timedelta(days=1), fri + timedelta(days=2)
    mon = today + timedelta(days=7 - today.weekday())
    window = {"from": (datetime.now(TZ) - timedelta(days=1)).isoformat(),
              "to": (datetime.now(TZ) + timedelta(days=14)).isoformat()}
    out(f"now {fmt(datetime.now(TZ))}; fri {fri} sat {sat} sun {sun} mon {mon}; model {model['model']}")

    with TestClient(app) as client:
        login = client.post("/api/session", json={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})
        assert login.status_code == 200
        client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        saved = client.put("/api/settings/model", json=model)
        assert saved.status_code == 200, saved.text[:200]

        def say(text, about=None):
            started = time.monotonic()
            r = client.post("/api/chat/messages/stream", json={"text": text, "request_id": uuid.uuid4().hex, **({"about": about} if about else {})})
            assert r.status_code == 200, r.text[:300]
            events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
            result = next((e["data"] for e in events if e["type"] == "result"), None)
            failed = next((e["data"] for e in events if e["type"] == "error"), None)
            calls = sum(1 for e in events if e["type"] == "status" and e["data"].get("stage") == "validating")
            out(f"\n> {text}")
            out(f"{events[-1]['data']['status']} / {result and result['action']} / model calls {calls} / {time.monotonic() - started:.0f}s")
            out(("  ERROR " + json.dumps(failed, ensure_ascii=False)) if failed
                else "  " + (result or {}).get("text", "").replace("\n", "\n  ")[:700])
            return SimpleNamespace(ok=events[-1]["data"]["status"] == "succeeded", action=result and result["action"],
                                   text=(result or {}).get("text", ""), calls=calls)

        def tasks():
            return client.get("/api/tasks").json()["items"]

        def task_named(key):
            # The model words the titles its own way; prefer a title that is clearly this one and not another.
            items = tasks()
            others = [w for k, words in KEYS.items() if k != key for w in words]
            for word in KEYS[key]:
                hit = next((t for t in items if word in t["title"] and not any(o in t["title"] for o in others)), None)
                if hit:
                    return hit
            return next((t for t in items if any(w in t["title"] for w in KEYS[key])), None)

        def slots(key):
            t = task_named(key)
            return [e for e in client.get("/api/schedule", params=window).json()["items"]
                    if t and e["task_id"] == t["id"] and e["end"]] if t else []

        def shown(key):
            return sorted((fmt(local(s["start"])), fmt(local(s["end"])), s["kind"]) for s in slots(key))

        def counts():
            return len(tasks()), sum(len(slots(k)) for k in KEYS)

        def check(label, ok, detail=""):
            problems.extend([] if ok else [label])
            out(f"  [{'ok' if ok else 'FAIL'}] {label} {detail}")

        def due(key):
            t = task_named(key)
            return t and (t["due_date"] or t["due_at"])

        def clear_slots(key):
            for _ in range(5):
                t, existing = task_named(key), slots(key)
                if not existing:
                    return
                assert client.delete(f"/api/tasks/{t['id']}/slots/{existing[0]['id']}", params={"version": t["version"]}).status_code == 200

        def place(key, start, end):
            t = task_named(key)
            r = client.post(f"/api/tasks/{t['id']}/slots", json={"version": t["version"], "start": start.isoformat(), "end": end.isoformat()})
            assert r.status_code == 200, r.text

        def at(day, hour, minute=0):
            return datetime.combine(day, datetime.min.time(), TZ) + timedelta(hours=hour, minutes=minute)

        # 1. The first sentence from the screenshot.
        first = say("周五下班前完成有序的测试与修改。")
        check("1 记录并安排了开工", first.ok and len(slots("test")) >= 1, f"due {due('test')} {shown('test')}")

        # 2. The sentence that ended with the internal error: two tasks, the weekend explicitly allowed.
        before = counts()
        second = say("下周一之前完成长安夜巡所有的片段生成，这周末前完成整部视频剪辑，周六和周日上午可以安排")
        check("2 两项任务都记下来，对话没有报错", second.ok and counts()[0] == before[0] + 2, f"{before} -> {counts()}")
        for key in ("parts", "clips"):
            check(f"2 {KEYS[key]} 有已保存的开工时段", len(slots(key)) >= 1, f"due {due(key)} {shown(key)}")

        # 3. Put the calendar into the state the screenshot was about, then correct it in two turns.
        for key in ("clips", "parts", "test"):
            clear_slots(key)
        for key in ("clips", "parts"):
            client.patch(f"/api/tasks/{task_named(key)['id']}", json={"version": task_named(key)["version"], "due_date": str(sun)})
        place("clips", at(fri, 15, 30), at(fri, 17))
        place("parts", at(fri, 10), at(fri, 11))
        prefs = client.get("/api/settings/preferences").json()
        before = counts()
        out(f"\n  seeded: clip {shown('clips')} due {sun}; parts {shown('parts')} due {sun}")

        third = say("整部视频剪辑完成不要放在周五了，改成下周一之前吧")
        check("3 第一句纠正：对话正常结束", third.ok, third.action)
        check("3 期限不晚于下周一（含当天）", due("clips") in (str(sun), str(mon)), f"due {due('clips')}")
        if third.action == "schedule":
            check("3 周五的时段已挪走，新时段都在现在之后",
                  local(slots("clips")[0]["start"]).date() != fri and all(local(s["start"]) > datetime.now(TZ) for s in slots("clips")),
                  shown("clips"))

        fourth = say("周六下午和周日上午都可以")
        weekend = [s for s in slots("clips") if (local(s["start"]).date() == sat and local(s["start"]).hour >= 12)
                   or (local(s["start"]).date() == sun and local(s["start"]).hour < 12)]
        check("4 第二句纠正：对话正常结束", fourth.ok, fourth.action)
        # Off the day the person ruled out, and no later than the deadline they accepted ("X 之前" includes X).
        clip_ok = slots("clips") and all(local(s["start"]).date() != fri and local(s["start"]).date() <= mon for s in slots("clips"))
        check("4 剪辑已离开周五，且不晚于你接受的期限", clip_ok, shown("clips"))
        # The first sentence allowed the weekend for both tasks; Friday morning is where it was seeded.
        part_days = [local(s["start"]).date() for s in slots("parts")]
        check("4 片段生成只在原来的周五上午或你允许的周末窗口里",
              part_days and all(d in {sat, sun} or d == fri and local(s["start"]).hour == 10
                                for d, s in zip(part_days, slots("parts"))), shown("parts"))
        check("4 长期作息没被改", client.get("/api/settings/preferences").json() == prefs)
        check("4 没有多出任务", counts()[0] == before[0], f"{before} -> {counts()}")

        before = counts()  # steps 3 and 4 legitimately change the calendar; "asking changes nothing" is measured from here
        fifth = say("当前可以进行哪些任务开始？")
        check("5 只问不做：给了回答", fifth.ok and fifth.action in ("answer", "clarify"), fifth.action)
        check("5 任务和日历都没变", counts() == before, f"{before} -> {counts()}")

        sixth = say("整部视频剪辑先暂停，等素材齐了再说")
        state = task_named("clips")
        check("6 进展按你的意思记录",
              sixth.ok and (sixth.action != "report_progress" or state["status"] in ("paused", "waiting")),
              f"{sixth.action} -> {state['status']}")
        out(f"  note: after pausing, the clip has these slots: {shown('clips')}")
        kept = [e for e in client.get("/api/schedule", params=window).json()["items"] if e["task_id"] == state["id"] and e["end"]]
        check("6 暂停后时段保留并挂起", sixth.action == "report_progress" and kept and all(e["held"] for e in kept))
        temp = client.post("/api/tasks", json={"title": "临时工作"}).json()
        taken = client.post(f"/api/tasks/{temp['id']}/slots",
                            json={"version": temp["version"], "start": kept[0]["start"], "end": kept[0]["end"]}) if kept else None
        check("6 挂起的时间可以排进别的工作", taken is not None and taken.status_code == 200, taken and taken.text[:120])
        resumed = say("整部视频剪辑继续")
        back = [e for e in client.get("/api/schedule", params=window).json()["items"] if e["task_id"] == state["id"] and e["end"]]
        check("6 恢复后时段回来，并说明与哪项安排重叠",
              resumed.ok and resumed.action == "report_progress" and back and not back[0]["held"]
              and "时间重叠" in resumed.text and "临时工作" in resumed.text, resumed.text[:200])

        client.post("/api/tasks", json={"title": "周报整理", "due_date": str(fri)})
        seventh = say("周报整理不要放周五了，改成下周一之前吧")
        check("7 反过来只有交付日在周五：改的是期限",
              seventh.ok and due("report") == str(mon) and not slots("report"),
              f"{seventh.action} due {due('report')} slots {shown('report')}")

        # 8. Answering a reminder from its card: the reply says only "done", the reminder supplies the task.
        from app.db import engine, query, uid, one
        target = task_named("test")
        rid, nid = uid(), uid()
        with engine.begin() as c:
            query(c, "INSERT INTO reminders(id,task_id,kind,at,revision) VALUES(:r,:t,'progress',now(),1)", r=rid, t=target["id"])
            query(c, "INSERT INTO notices(id,reminder_id,text) VALUES(:n,:r,:x)", n=nid, r=rid, x="有序的测试与修改：这一段安排结束了，做到哪了？")
        eighth = say("做完了", {"notice_id": nid, "task_id": target["id"], "kind": "progress"})
        with engine.connect() as c:
            was_read = one(c, "SELECT read_at FROM notices WHERE id=:n", n=nid)["read_at"] is not None
        check("8 回复提醒：一句“做完了”记到了那项任务上，提醒已关闭",
              eighth.ok and task_named("test")["status"] == "done" and was_read, f"{eighth.action} -> {task_named('test')['status']}")
        other = task_named("parts")
        rid2, nid2 = uid(), uid()
        with engine.begin() as c:
            query(c, "INSERT INTO reminders(id,task_id,kind,at,revision) VALUES(:r,:t,'start',now(),1)", r=rid2, t=other["id"])
            query(c, "INSERT INTO notices(id,reminder_id,text) VALUES(:n,:r,:x)", n=nid2, r=rid2, x="长安夜巡片段生成：安排的开始时间到了。")
        ninth = say("还没开始，估计还要两个小时", {"notice_id": nid2, "task_id": other["id"], "kind": "start"})
        after = task_named("parts")
        check("8 回复提醒：没做完不会被当成完成", ninth.ok and after["status"] != "done", f"{ninth.action} -> {after['status']} remaining {after['remaining_minutes']}")

        # 9. The words do not match the task name: ask, or finish it; never just rewrite the description.
        client.patch(f"/api/tasks/{after['id']}", json={"version": after["version"], "status": "doing"})
        clip_before = (task_named("clips")["status"], due("clips"), shown("clips"))
        tenth = say("长安夜巡的所有镜头素材已完成，还没有进行剪辑")
        if tenth.action == "clarify":
            check("9 用词对不上时先问一句，而不是只改说明", "片段" in tenth.text or "镜头" in tenth.text, tenth.text[:200])
            tenth = say("对，就是片段生成这一项，算完成了")
        finished = task_named("parts")
        # Work already started today stays on the calendar; only what was still ahead is withdrawn.
        still_ahead = [s for s in slots("parts") if local(s["start"]) > datetime.now(TZ)]
        check("9 标记为完成，之后的安排不再生效，剪辑不受影响",
              tenth.action == "report_progress" and finished["status"] == "done" and not still_ahead
              and (task_named("clips")["status"], due("clips"), shown("clips")) == clip_before,
              f"{tenth.action} -> {finished['status']} | {tenth.text[:220]}")


if __name__ == "__main__":
    model, url = real_model()
    engine, schema = scratch(url)
    os.chdir("/srv")
    try:
        command.upgrade(Config("alembic.ini"), "head")
        run(model)
    finally:
        with engine.begin() as c:
            c.execute(text("DROP SCHEMA IF EXISTS " + schema + " CASCADE"))
        engine.dispose()
    out("\nRESULT " + ("all checks passed" if not problems else "FAILED: " + "; ".join(problems)))
    sys.exit(1 if problems else 0)
