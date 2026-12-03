"""Authenticated diagnostic search and a bounded client event intake."""

from collections import defaultdict, deque
from datetime import datetime
import threading
from time import monotonic
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import Field, AwareDatetime

from . import contracts, observability as obs
from .auth import who
from .db import Problem
from .planner import Input

router = APIRouter(prefix="/api/diagnostics")
Owner = Annotated[str, Depends(who)]
_rate = defaultdict(deque)
_guard = threading.Lock()


class ClientEvent(Input):
    event: Literal["client.error", "http.failed", "chat.submitted", "chat.stream_open",
                   "chat.first_event", "chat.stream_closed", "chat.disconnected", "chat.recovered", "native.failed"]
    module: Literal["web", "desktop"] = "web"
    level: Literal["INFO", "WARNING", "ERROR"] = "INFO"
    trace_id: str | None = Field(None, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$")
    path: str | None = Field(None, max_length=250)
    code: str | None = Field(None, max_length=120)
    stage: str | None = Field(None, max_length=80)
    status: int | None = None
    duration_ms: int | None = Field(None, ge=0)
    frames: list[str] = Field(default_factory=list, max_length=15)


@router.get("/logs", response_model=contracts.DiagnosticList)
def logs(o: Owner, trace_id: str | None = Query(None, max_length=128),
         level: Literal["INFO", "WARNING", "ERROR"] | None = None,
         module: Literal["api", "chat", "model", "database", "worker", "web", "desktop"] | None = None,
         since: AwareDatetime | None = None, limit: int = Query(100, ge=1, le=500),
         order: Literal["asc", "desc"] = "desc"):
    return obs.read(o, trace_id=trace_id, level=level, module=module, since=since, limit=limit, order=order)


@router.post("/client", response_model=contracts.Ok)
def client(data: ClientEvent, o: Owner):
    stamp = monotonic()
    with _guard:
        recent = _rate[o]
        while recent and recent[0] < stamp-60:
            recent.popleft()
        if len(recent) >= 120:
            raise Problem(429, "调试事件过于频繁，请稍后再试")
        recent.append(stamp)
    fields = data.model_dump(exclude_none=True, exclude={"event", "module", "level"})
    fields["frames"] = [line[:350] for line in fields.get("frames", [])]
    obs.emit(data.event, module=data.module, level=data.level, owner=o, **fields)
    return {"ok": True}
