from datetime import date, datetime, timedelta, timezone, time
from zoneinfo import ZoneInfo
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, Field
from . import contracts, observability as obs
from .db import *
from .auth import who
from .planner import Input, Preferences, free, allocate

router = APIRouter(prefix="/api")
Owner = Annotated[str, Depends(who)]
Status = Literal["todo", "doing", "paused", "waiting", "done"]
Minutes = Annotated[int, Field(ge=0, le=525600)]


class TaskFields(Input):
    description: str = Field("", max_length=8000)
    due_at: AwareDatetime | None = None
    due_date: date | None = None
    remaining_minutes: Minutes | None = None
    estimated_minutes: Minutes | None = None
    estimate_group: str | None = Field(None, max_length=120)
    follow_up_at: AwareDatetime | None = None
    constraint_note: str | None = Field(None, max_length=2000)
    immovable: bool = False


class CreateTask(TaskFields):
    title: str = Field(min_length=1, max_length=300)
    request_id: str | None = Field(None, min_length=1, max_length=128)


class EditTask(TaskFields):
    title: str | None = Field(None, min_length=1, max_length=300)
    status: Status | None = None
    version: int = Field(ge=1)
    note: str = Field("", max_length=2000)
    actual_minutes: Minutes | None = None


class Slot(Input):
    start: AwareDatetime
    end: AwareDatetime
    kind: Literal["reference", "fixed"] = "reference"
    version: int = Field(ge=1)


class TaskOut(TaskFields):
    id: str
    title: str
    status: Status
    version: int
    created_at: AwareDatetime
    updated_at: AwareDatetime
    expected_end: AwareDatetime | None


class TaskList(Input):
    items: list[TaskOut]


def taskrow(c, o, tid, version=None):
    t = one(c, "SELECT * FROM tasks WHERE owner=:o AND id=:id", o=o, id=tid)
    if not t:
        raise Problem(404, "未找到事项")
    t.pop("owner")
    if version is not None and version != t["version"]:
        raise Problem(409, "事项已更新，请重新读取")
    return t


def prefs(c, o):
    return Preferences(
        **one(c, "SELECT prefs FROM accounts WHERE username=:o", o=o)["prefs"]
    )


def now():
    return datetime.now(timezone.utc)


def refresh_risks(c, o):
    at = now()
    p = prefs(c, o)
    tz = ZoneInfo(p.timezone)
    active = rows(
        c,
        "SELECT r.id,r.task_id FROM reminders r JOIN tasks t ON t.id=r.task_id WHERE owner=:o AND kind='risk' AND active",
        o=o,
    )
    old = {r["task_id"]: r["id"] for r in active}
    needed = set()
    for t in rows(
        c,
        "SELECT * FROM tasks WHERE owner=:o AND status IN ('doing','todo') AND (due_date IS NOT NULL OR due_at IS NOT NULL) AND coalesce(remaining_minutes,estimated_minutes)>0",
        o=o,
    ):
        deadline = t["due_at"] or datetime.combine(
            t["due_date"] + timedelta(days=1), datetime.min.time(), tz
        )
        if deadline > at + timedelta(days=365):
            continue
        busy = rows(
            c,
            "SELECT start_at,end_at FROM slots s JOIN tasks t ON t.id=s.task_id WHERE owner=:o AND t.id<>:id AND t.status IN ('todo','doing') AND end_at>:a AND start_at<:b",
            o=o,
            id=t["id"],
            a=at,
            b=deadline,
        )
        minutes = (
            t["remaining_minutes"]
            if t["remaining_minutes"] is not None
            else t["estimated_minutes"]
        )
        _, missing = allocate(
            at,
            deadline,
            minutes,
            [(v["start_at"], v["end_at"]) for v in busy],
            p,
            permits(c, t["id"]),
        )
        if missing:
            needed.add(t["id"])
            if t["id"] not in old:
                query(
                    c,
                    "INSERT INTO reminders(id,task_id,kind,at,revision) VALUES(:id,:tid,'risk',:a,:v)",
                    id=uid(),
                    tid=t["id"],
                    a=at,
                    v=t["version"],
                )
    for tid in old.keys() - needed:
        query(c, "UPDATE reminders SET active=false WHERE id=:id", id=old[tid])


def end_of_day(c, o, day):
    """When a date-only deadline arrives: the end of the last working window on that date."""
    p = prefs(c, o)
    return datetime.combine(day, max(time.fromisoformat(b) for _, b in p.windows), ZoneInfo(p.timezone))


def rebuild(c, t):
    tid = t["id"]
    at = now()
    o = one(c, "SELECT owner FROM tasks WHERE id=:id", id=tid)["owner"]
    rev = t["version"]
    status = t["status"]
    nodes = []
    if status != "done":
        if t["due_at"]:
            nodes.append(("due", t["due_at"]))
        elif t["due_date"]:
            nodes.append(("due", end_of_day(c, o, t["due_date"])))
        if status == "waiting" and t["follow_up_at"]:
            nodes.append(("follow_up", t["follow_up_at"]))
        if status not in ("waiting", "paused"):
            slots = rows(
                c, "SELECT * FROM slots WHERE task_id=:id ORDER BY end_at", id=tid
            )
            future = [s for s in slots if s["start_at"] >= at]
            for s in future:
                nodes.append(
                    (s["kind"] if s["kind"] == "fixed" else "start", s["start_at"])
                )
            # "Expected to be finished" needs a basis: a known amount of work that the
            # scheduled time already covers. A first block with unknown duration is not one.
            minutes = (
                t["remaining_minutes"]
                if t["remaining_minutes"] is not None
                else t["estimated_minutes"]
            )
            scheduled = sum(
                (s["end_at"] - s["start_at"] for s in future), timedelta()
            )
            if minutes and scheduled >= timedelta(minutes=minutes):
                nodes.append(("progress", future[-1]["end_at"]))
    refresh_risks(c, o)
    # Keep unchanged reminder identities and their receipts; invalidate only changed nodes.
    old = rows(
        c,
        "SELECT * FROM reminders WHERE task_id=:id AND active AND kind<>'risk' ORDER BY step",
        id=tid,
    )
    keep = set()
    for kind, stamp in nodes:
        match = next(
            (
                r
                for r in old
                if r["kind"] == kind and r["step"] == 0 and r["at"] == stamp
            ),
            None,
        )
        if match:
            keep.add(match["id"])
            keep.update(
                r["id"]
                for r in old
                if r["kind"] == kind
                and r["revision"] == match["revision"]
                and r["step"] > 0
            )
        else:
            query(
                c,
                "INSERT INTO reminders(id,task_id,kind,at,revision) VALUES(:rid,:id,:k,:a,:v)",
                rid=uid(),
                id=tid,
                k=kind,
                a=stamp,
                v=rev,
            )
    for r in old:
        if r["id"] not in keep:
            query(c, "UPDATE reminders SET active=false WHERE id=:id", id=r["id"])


def create(c, o, data):
    params = data.model_dump(exclude={"request_id"})
    tid = uid()
    cols = ",".join(params)
    bindings = ",".join(":" + k for k in params)
    query(
        c,
        f"INSERT INTO tasks(id,owner,{cols}) VALUES(:id,:o,{bindings})",
        id=tid,
        o=o,
        **params,
    )
    t = taskrow(c, o, tid)
    rebuild(c, t)
    return t


def update(c, o, tid, data):
    t = taskrow(c, o, tid, data.version)
    params = data.model_dump(
        exclude_unset=True, exclude={"version", "actual_minutes", "note"}
    )
    obs.emit("task.change_prepared", module="database", owner=o, task_id=tid,
             version_before=t["version"], version_after=t["version"]+1,
             changed_fields=list(params), transaction="pending")
    status = params.get("status", t["status"])
    if status is None or ("title" in params and not params["title"]):
        raise Problem(422, "标题与状态不能为空")
    if "status" in params or "remaining_minutes" in params:
        if (
            status == "doing"
            and (n := params.get("remaining_minutes", t["remaining_minutes"]))
            is not None
        ):
            params["expected_end"] = now() + timedelta(minutes=n)
        elif status != "doing":
            params["expected_end"] = None
    # Paused, waiting or finished work keeps its scheduled time: it is held (not occupying
    # the calendar) while the task is inactive, and becomes effective again on resume.
    if status != "waiting" and t["status"] == "waiting":
        params["follow_up_at"] = None
    setters = "".join(f"{k}=:{k}," for k in params)
    query(
        c,
        f"UPDATE tasks SET {setters}version=version+1,updated_at=now() WHERE id=:id",
        id=tid,
        **params,
    )
    if (
        "status" in params
        or data.note
        or data.actual_minutes is not None
        or "remaining_minutes" in params
    ):
        query(
            c,
            "INSERT INTO progress(id,task_id,status,note,actual_minutes) VALUES(:pid,:id,:s,:n,:a)",
            pid=uid(),
            id=tid,
            s=status,
            n=data.note,
            a=data.actual_minutes,
        )
    t = taskrow(c, o, tid)
    rebuild(c, t)
    return t


def permits(c, tid):
    return [
        (p["start_at"], p["end_at"])
        for p in rows(
            c, "SELECT start_at,end_at FROM permits WHERE task_id=:id", id=tid
        )
    ]


def addslot(c, o, t, start, end, kind, replace=None):
    """Save one time span for a task. replace moves an existing slot in place and keeps its id."""
    if start >= end or end - start > timedelta(days=31):
        raise Problem(422, "时段范围无效")
    tz = ZoneInfo(prefs(c, o).timezone)
    hit = one(
        c,
        "SELECT x.title,s.start_at,s.end_at FROM slots s JOIN tasks x ON x.id=s.task_id WHERE x.owner=:o AND x.status IN ('todo','doing') AND s.start_at<:e AND s.end_at>:a AND s.id<>COALESCE(:r,'') LIMIT 1",
        o=o,
        e=end,
        a=start,
        r=replace["id"] if replace else None,
    )
    if hit:
        raise Problem(
            409,
            f"「{hit['title']}」已占用 {hit['start_at'].astimezone(tz):%m-%d %H:%M}–{hit['end_at'].astimezone(tz):%H:%M} 这段时间",
            "schedule_conflict",
        )
    if replace:
        return one(c, "UPDATE slots SET start_at=:a,end_at=:b WHERE id=:id RETURNING id",
                   a=start, b=end, id=replace["id"])["id"]
    sid = uid()
    query(c, "INSERT INTO slots VALUES(:id,:t,:a,:b,:k)", id=sid, t=t["id"], a=start, b=end, k=kind)
    return sid


def touch(c, o, tid):
    query(c, "UPDATE tasks SET version=version+1,updated_at=now() WHERE id=:id", id=tid)
    t = taskrow(c, o, tid)
    rebuild(c, t)
    return t


@router.post("/tasks", status_code=201, response_model=TaskOut)
def new_task(data: CreateTask, o: Owner):
    with engine.begin() as c:
        lock(c, o)
        payload = ["task", data.model_dump()]
        return replay(c, o, data.request_id, payload) or record(
            c, o, data.request_id, payload, create(c, o, data)
        )


@router.get("/tasks", response_model=TaskList)
def tasks(o: Owner):
    with engine.connect() as c:
        return {
            "items": rows(
                c,
                "SELECT t.id,t.title,t.description,t.status,t.due_at,t.due_date,t.estimated_minutes,t.remaining_minutes,t.estimate_group,t.follow_up_at,t.constraint_note,t.immovable,t.version,t.expected_end,t.created_at,t.updated_at FROM tasks t WHERE owner=:o ORDER BY created_at DESC,id",
                o=o,
            )
        }


@router.get("/tasks/{tid}", response_model=TaskOut)
def detail(tid: str, o: Owner):
    with engine.connect() as c:
        return taskrow(c, o, tid)


@router.patch("/tasks/{tid}", response_model=TaskOut)
def patch(tid: str, data: EditTask, o: Owner):
    with engine.begin() as c:
        lock(c, o)
        return update(c, o, tid, data)


@router.delete("/tasks/{tid}", response_model=contracts.Ok)
def remove(tid: str, version: int, o: Owner):
    with engine.begin() as c:
        lock(c, o)
        taskrow(c, o, tid, version)
        query(c, "DELETE FROM tasks WHERE id=:id", id=tid)
        refresh_risks(c, o)
        return {"ok": True}


@router.post("/tasks/{tid}/slots", response_model=TaskOut)
def slot(tid: str, data: Slot, o: Owner):
    with engine.begin() as c:
        lock(c, o)
        t = taskrow(c, o, tid, data.version)
        addslot(c, o, t, data.start, data.end, data.kind)
        return touch(c, o, tid)


def owned_slot(c, o, tid, sid, version):
    t = taskrow(c, o, tid, version)
    s = one(c, "SELECT * FROM slots WHERE id=:s AND task_id=:t", s=sid, t=tid)
    if not s:
        raise Problem(404, "未找到该时段")
    return t, s


@router.patch("/tasks/{tid}/slots/{sid}", response_model=TaskOut)
def change_slot(tid: str, sid: str, data: Slot, o: Owner):
    with engine.begin() as c:
        lock(c, o)
        t, s = owned_slot(c, o, tid, sid, data.version)
        query(c, "DELETE FROM slots WHERE id=:id", id=sid)
        addslot(
            c,
            o,
            t,
            data.start,
            data.end,
            data.kind if "kind" in data.model_fields_set else s["kind"],
        )
        return touch(c, o, tid)


@router.delete("/tasks/{tid}/slots/{sid}", response_model=TaskOut)
def remove_slot(tid: str, sid: str, version: int, o: Owner):
    with engine.begin() as c:
        lock(c, o)
        owned_slot(c, o, tid, sid, version)
        query(c, "DELETE FROM slots WHERE id=:id", id=sid)
        return touch(c, o, tid)


@router.get("/tasks/{tid}/progress", response_model=contracts.ProgressResponse)
def progress(tid: str, o: Owner):
    with engine.connect() as c:
        taskrow(c, o, tid)
        return {
            "items": rows(
                c,
                "SELECT id,status,note,actual_minutes,created_at FROM progress WHERE task_id=:id ORDER BY created_at DESC",
                id=tid,
            )
        }


@router.get("/settings/preferences", response_model=Preferences)
def preferences(o: Owner):
    with engine.connect() as c:
        return prefs(c, o)


@router.put("/settings/preferences", response_model=Preferences)
def put_prefs(data: Preferences, o: Owner):
    with engine.begin() as c:
        lock(c, o)
        query(
            c,
            "UPDATE accounts SET prefs=CAST(:v AS jsonb) WHERE username=:o",
            o=o,
            v=js(data.model_dump()),
        )
        refresh_risks(c, o)
        return data


@router.get("/schedule", response_model=contracts.CalendarResponse)
def calendar(
    o: Owner, start: Annotated[AwareDatetime, Query(alias="from")], to: AwareDatetime
):
    if start >= to or to - start > timedelta(days=730):
        raise Problem(422, "日历范围无效")
    with engine.connect() as c:
        tz = ZoneInfo(prefs(c, o).timezone)
        # A paused or waiting task keeps its scheduled time on the calendar as held (not occupying it);
        # finished work keeps its record but only its commitments stay visible.
        events = rows(
            c,
            """SELECT s.id,t.id AS task_id,t.title,s.kind,start_at AS start,end_at AS end,
                      t.status IN ('paused','waiting') AS held,t.status AS task_status
               FROM slots s JOIN tasks t ON t.id=s.task_id
               WHERE t.owner=:o AND start_at<:b AND end_at>:a
                 AND NOT (t.status='done' AND s.kind='reference' AND s.start_at>=now())""",
            o=o,
            b=to,
            a=start,
        )
        for t in rows(
            c,
            "SELECT id,title,status,due_at,due_date,follow_up_at FROM tasks WHERE owner=:o AND status<>'done'",
            o=o,
        ):
            for k, v in [
                ("due", t["due_at"] or t["due_date"]),
                ("follow_up", t["follow_up_at"] if t["status"] == "waiting" else None),
            ]:
                if v and (
                    (start <= v < to)
                    if isinstance(v, datetime)
                    else (
                        start.astimezone(tz).date() <= v
                        and datetime.combine(v, datetime.min.time(), tz) < to
                    )
                ):
                    events.append(
                        dict(
                            id=t["id"] + k,
                            task_id=t["id"],
                            title=t["title"],
                            kind=k,
                            start=v,
                            end=None,
                            held=t["status"] in ("paused", "waiting"),
                            task_status=t["status"],
                        )
                    )
        return {"items": events}
