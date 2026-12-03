"""Durable chat processing, independent of the lifetime of an SSE connection."""

import asyncio
import json
import re
from concurrent.futures import ThreadPoolExecutor
from time import monotonic

import httpx
from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from . import ai, contracts, observability as obs
from .db import engine, query, one, rows, lock, replay, record, digest, js, uid, Problem
from .tasks import Owner

router = APIRouter(prefix="/api/chat")
workers = ThreadPoolExecutor(max_workers=4, thread_name_prefix="youxu-chat")


def get_run(c, o, rid):
    r = one(c, "SELECT * FROM chat_runs WHERE owner=:o AND request_id=:r", o=o, r=rid)
    if not r:
        raise Problem(404, "未找到本轮对话")
    return r


def event(c, run, typ, data):
    seq = one(c, """UPDATE chat_runs SET sequence=sequence+1,updated_at=clock_timestamp()
        WHERE owner=:o AND request_id=:r AND attempt=:a RETURNING sequence""",
        o=run["owner"], r=run["request_id"], a=run["attempt"])
    if not seq:
        raise Problem(409, "本轮对话已开始新的重试")
    payload = contracts.ChatEvent(type=typ, request_id=run["request_id"],
        sequence=seq["sequence"], attempt=run["attempt"], data=data).model_dump()
    query(c, "INSERT INTO chat_events VALUES(:o,:r,:s,CAST(:e AS jsonb))",
          o=run["owner"], r=run["request_id"], s=seq["sequence"], e=js(payload))
    return payload


def fail(c, run, problem):
    detail = {"code": problem.code, "message": problem.message, "status": problem.status,
              "request_id": run["request_id"], "retryable": True}
    query(c, """UPDATE chat_runs SET status='failed',stage='failed',error=CAST(:e AS jsonb)
        WHERE owner=:o AND request_id=:r""", o=run["owner"], r=run["request_id"], e=js(detail))
    query(c, "UPDATE messages SET text=:t WHERE id=:i AND owner=:o",
          t=problem.message, i=run["assistant_message_id"], o=run["owner"])
    event(c, run, "error", detail)
    event(c, run, "done", {"status": "failed"})


def expire(c, o):
    # A stopped server must not leave a turn permanently blocking future messages.
    for run in rows(c, """SELECT * FROM chat_runs WHERE owner=:o AND status='running'
            AND updated_at<clock_timestamp()-interval '240 seconds' FOR UPDATE""", o=o):
        fail(c, run, Problem(503, "本轮处理已中断，可重试；请以当前任务记录为准", "chat_interrupted"))


def accept(o, data):
    if re.search(r"(?i)\bsk-[A-Za-z0-9_-]{12,}|\bbearer\s+[A-Za-z0-9._~-]{15,}|-----BEGIN [A-Z ]*PRIVATE KEY-----", data.text):
        raise Problem(422, "不要在对话中提供密钥，请在模型设置中配置凭据")
    payload = ["chat", data.text] + ([data.about.model_dump()] if data.about else [])
    with engine.begin() as c:
        lock(c, o)
        expire(c, o)
        existing = one(c, "SELECT * FROM chat_runs WHERE owner=:o AND request_id=:r", o=o, r=data.request_id)
        if existing and existing["fingerprint"] != digest(js(payload)):
            raise Problem(409, "请求标识已用于其他输入")
        if existing and existing["status"] != "failed":
            return existing, False
        if one(c, "SELECT 1 FROM chat_runs WHERE owner=:o AND status='running'", o=o):
            raise Problem(409, "上一条消息仍在处理中，请等待完成后再发送", "chat_busy")
        if existing:
            query(c, """UPDATE chat_runs SET status='running',stage='accepted',attempt=attempt+1,
                reasoning='',error=NULL,result=NULL,started_at=clock_timestamp(),updated_at=clock_timestamp()
                WHERE owner=:o AND request_id=:r""", o=o, r=data.request_id)
            query(c, "UPDATE messages SET text='' WHERE id=:i", i=existing["assistant_message_id"])
        else:
            user_id, assistant_id = uid(), uid()
            for mid, role, text in [(user_id, "user", data.text), (assistant_id, "assistant", "")]:
                query(c, "INSERT INTO messages(id,owner,role,text) VALUES(:i,:o,:role,:t)",
                      i=mid, o=o, role=role, t=text)
            query(c, """INSERT INTO chat_runs(owner,request_id,fingerprint,user_message_id,assistant_message_id,status)
                VALUES(:o,:r,:f,:u,:a,'running')""", o=o, r=data.request_id,
                f=digest(js(payload)), u=user_id, a=assistant_id)
        run = get_run(c, o, data.request_id)
        event(c, run, "accepted", {"user_message_id": run["user_message_id"],
              "assistant_message_id": run["assistant_message_id"], "text": data.text})
        # A receipt from the older JSON endpoint is also authoritative.
        previous = replay(c, o, data.request_id, payload)
        if previous:
            succeed(c, run, previous, payload, receipt_exists=True)
            return get_run(c, o, data.request_id), False
        return run, True


def publish(run, typ, data):
    with engine.begin() as c:
        current = get_run(c, run["owner"], run["request_id"])
        if current["status"] != "running" or current["attempt"] != run["attempt"]:
            raise Problem(409, "本轮对话已结束或正在重试")
        if typ == "status":
            query(c, "UPDATE chat_runs SET stage=:s WHERE owner=:o AND request_id=:r",
                  s=data["stage"], o=run["owner"], r=run["request_id"])
        elif typ == "reasoning_delta":
            query(c, "UPDATE chat_runs SET reasoning=reasoning || :t WHERE owner=:o AND request_id=:r",
                  t=data["text"], o=run["owner"], r=run["request_id"])
        event(c, run, typ, data)
    if typ == "status":
        obs.emit("chat.stage", module="chat", stage=data["stage"])


def _completion_stream(cfg, key, messages, deadline, budget=8192):
    """Only reasoning leaves this adapter incrementally; action JSON stays buffered."""
    content = ""
    finish = None
    with httpx.Client(timeout=httpx.Timeout(35, connect=10), follow_redirects=False, trust_env=False) as http:
        with http.stream("POST", cfg["base_url"] + "/chat/completions",
                headers={"Authorization": "Bearer " + key},
                json={"model": cfg["model"], "messages": messages, "stream": True,
                      "thinking": {"type": "enabled"}, "response_format": {"type": "json_object"},
                      "max_tokens": budget}) as response:
            response.raise_for_status()
            obs.emit("model.connected", module="model", provider_request_id=response.headers.get("x-request-id"),
                     status=response.status_code)
            first = True
            for line in response.iter_lines():
                if monotonic() > deadline:
                    raise Problem(504, "模型处理超时，原安排未变", "model_timeout")
                if not line.startswith("data:"):
                    continue
                value = line[5:].strip()
                if value == "[DONE]":
                    break
                try:
                    packet = json.loads(value)
                    if packet.get("error"):
                        raise Problem(502, "模型流式回复异常，原安排未变", "model_stream")
                    if not packet.get("choices"):
                        if isinstance(packet.get("usage"), dict):
                            obs.emit("model.usage", module="model", usage=packet["usage"])
                        continue  # Usage-only chunks do not contain model output.
                    choice = packet["choices"][0]
                    if first:
                        obs.emit("model.first_chunk", module="model")
                        first = False
                    delta = choice.get("delta") or {}
                    if text := delta.get("reasoning_content"):
                        if not isinstance(text, str):
                            raise ValueError
                        yield "reasoning", text
                    if text := delta.get("content"):
                        if not isinstance(text, str):
                            raise ValueError
                        content += text
                    finish = choice.get("finish_reason") or finish
                except (ValueError, KeyError, TypeError, IndexError):
                    raise Problem(502, "模型流式数据格式无效，原安排未变", "model_structure") from None
                if len(content) > 200000:
                    raise Problem(502, "模型回复过长，原安排未变", "model_structure")
    if finish != "stop":
        obs.emit("model.incomplete", module="model", level="WARNING", finish_reason=finish)
        raise Problem(502, "模型回复未完整结束，原安排未变", "model_structure")
    try:
        yield "action", json.loads(content)
    except ValueError:
        raise Problem(502, "模型回复不是有效 JSON，原安排未变", "model_structure") from None


def completion_stream(cfg, key, messages, deadline, budget=8192):
    started = monotonic()
    with obs.bind(model_call_id=uid(), model=cfg["model"]):
        obs.emit("model.started", module="model", streaming=True, max_tokens=budget)
        try:
            yield from _completion_stream(cfg, key, messages, deadline, budget)
        except Exception as exc:
            obs.emit("model.failed", module="model", level="ERROR", exc=exc,
                     code=getattr(exc, "code", "model_transport"), duration_ms=round((monotonic()-started)*1000))
            raise
        else:
            obs.emit("model.completed", module="model", duration_ms=round((monotonic()-started)*1000))


def succeed(c, run, result, payload, receipt_exists=False):
    query(c, "UPDATE messages SET text=:t WHERE id=:i AND owner=:o",
          t=result["text"], i=run["assistant_message_id"], o=run["owner"])
    query(c, """UPDATE chat_runs SET status='succeeded',stage='succeeded',result=CAST(:v AS jsonb)
        WHERE owner=:o AND request_id=:r""", o=run["owner"], r=run["request_id"], v=js(result))
    if not receipt_exists:
        record(c, run["owner"], run["request_id"], payload, result)
    event(c, run, "result", result)
    event(c, run, "done", {"status": "succeeded"})


def _process(run, text, about=None):
    o, rid = run["owner"], run["request_id"]
    try:
        with engine.connect() as c:
            cfg = ai.config(c, o)
            key = ai.credential(o, cfg)

        def reread():
            publish(run, "status", {"stage": "context", "text": "正在读取任务和对话上下文"})
            with engine.connect() as c:
                return ai.facts(c, o, text, about)

        def ask(messages, call, deadline):
            buffer, flushed, raw = "", monotonic(), None
            try:
                for typ, value in completion_stream(cfg, key, messages, deadline, 8192 * call):
                    if typ == "reasoning":
                        buffer += value
                        if len(buffer) >= 1200 or monotonic() - flushed > 0.2:
                            publish(run, "reasoning_delta", {"text": buffer})
                            buffer, flushed = "", monotonic()
                    else:
                        raw = value
            finally:
                if buffer:
                    publish(run, "reasoning_delta", {"text": buffer})
            return ai.validated(raw)

        def stage(name, label):
            publish(run, "status", {"stage": name, "text": label})

        def commit(action, ctx):
            publish(run, "status", {"stage": "executing", "text": "正在保存处理结果"})
            with engine.begin() as c:
                lock(c, o)
                current = get_run(c, o, rid)
                if current["status"] != "running" or current["attempt"] != run["attempt"]:
                    return None
                payload = ["chat", text] + ([about.model_dump()] if about else [])
                previous = replay(c, o, rid, payload)
                result = previous or ai.execute(c, o, action, text, ctx)
                if not previous:
                    ai.answered(c, o, about)
                succeed(c, run, result, payload, receipt_exists=bool(previous))
                return result

        _, result = ai.turn(text, ask=ask, commit=commit, reread=reread, stage=stage)
        if result is not None:
            obs.emit("chat.succeeded", module="chat", action=result["action"], transaction="committed")
    except Exception as exc:
        if isinstance(exc, Problem):
            problem = exc
        elif isinstance(exc, httpx.HTTPStatusError):
            problem = Problem(502, "模型服务未通过认证" if exc.response.status_code in (401, 403) else "模型服务暂不可用，请检查模型或配额", "model_unavailable")
        elif isinstance(exc, httpx.HTTPError):
            problem = Problem(502, "模型连接中断或超时，原安排未变", "model_unavailable")
        else:
            problem = Problem(503, "本轮处理失败，请重试或检查服务状态", "chat_failure")
        obs.emit("chat.failed", module="chat", level="ERROR", exc=exc,
                 code=problem.code, transaction="rolled_back")
        # Failed work rolls back first; retaining the conversation is a separate transaction.
        try:
            with engine.begin() as c:
                lock(c, o)
                current = get_run(c, o, rid)
                if current["status"] == "running" and current["attempt"] == run["attempt"]:
                    fail(c, run, problem)
        except SQLAlchemyError as storage_exc:
            obs.emit("chat.failure_save_failed", module="database", level="ERROR", exc=storage_exc)
            # The recovery endpoint expires this lease once the database is available again.


def process(run, text, about=None):
    with obs.bind(owner=run["owner"], trace_id=run["request_id"],
                  http_request_id=run.get("_http_request_id"), attempt=run["attempt"]):
        obs.emit("chat.started", module="chat")
        _process(run, text, about)


def snapshot(o, rid):
    with engine.begin() as c:
        lock(c, o)
        expire(c, o)
        return get_run(c, o, rid)


def events_after(o, rid, after):
    with engine.connect() as c:
        run = get_run(c, o, rid)
        events = rows(c, """SELECT event FROM chat_events WHERE owner=:o AND request_id=:r
            AND sequence>:s AND (event->>'attempt')::integer=:a ORDER BY sequence LIMIT 100""",
            o=o, r=rid, s=after, a=run["attempt"])
        return run, [e["event"] for e in events]


def stream(o, rid, after=0):
    async def replay_events():
        cursor = after
        heartbeat = monotonic()
        while True:
            run, events = await asyncio.to_thread(events_after, o, rid, cursor)
            for entry in events:
                cursor = entry["sequence"]
                yield f"id: {cursor}\nevent: {entry['type']}\ndata: {js(entry)}\n\n"
            if run["status"] != "running" and cursor >= run["sequence"]:
                return
            if monotonic() - heartbeat >= 10:
                await asyncio.to_thread(snapshot, o, rid)
                yield ": heartbeat\n\n"
                heartbeat = monotonic()
            await asyncio.sleep(0.15)
    async def deliver():
        try:
            async for frame in replay_events():
                yield frame
        except asyncio.CancelledError:
            obs.emit("chat.delivery_closed", module="chat", owner=o, trace_id=rid)
            raise
        except Exception as exc:
            obs.emit("chat.delivery_failed", module="chat", level="ERROR", owner=o, trace_id=rid, exc=exc)
            raise
    return StreamingResponse(deliver(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


@router.post("/messages/stream", responses={200: {"model": contracts.ChatEvent,
    "description": "SSE events; success is emitted only after the task transaction commits.",
    "content": {"text/event-stream": {"schema": {"$ref": "#/components/schemas/ChatEvent"}}}}})
def send(data: ai.Chat, o: Owner):
    run, launch = accept(o, data)
    run["_http_request_id"] = obs.current().get("http_request_id")
    obs.emit("chat.accepted" if launch else "chat.replayed", module="chat", owner=o,
             trace_id=data.request_id, attempt=run.get("attempt", 1))
    if launch:
        try:
            workers.submit(process, run, data.text, data.about)
        except RuntimeError:
            with engine.begin() as c:
                fail(c, run, Problem(503, "服务正在退出，请稍后重试", "chat_interrupted"))
    return stream(o, data.request_id)


@router.get("/runs/{rid}", response_model=contracts.ChatRun)
def status(rid: str, o: Owner):
    return snapshot(o, rid)


@router.get("/runs/{rid}/events")
def resume(rid: str, o: Owner, after: int = Query(0, ge=0)):
    run = snapshot(o, rid)
    if after > run["sequence"]:
        raise Problem(422, "事件序号超出本轮范围")
    return stream(o, rid, after)
