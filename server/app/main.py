from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import SQLAlchemyError
from time import monotonic
from . import auth, tasks, worker, ai, chat_stream, diagnostics, observability as obs
from .db import engine, query, uid, Problem


@asynccontextmanager
async def lifespan(app):
    obs.configure()
    auth.bootstrap()
    obs.emit("service.started", version=obs.VERSION)
    yield


app = FastAPI(title="有序 API", version=obs.VERSION, lifespan=lifespan)
for module in (auth, tasks, worker, ai, chat_stream, diagnostics):
    app.include_router(module.router)


@app.middleware("http")
async def identify(r: Request, call_next):
    r.state.id = uid()
    stamp = monotonic()
    trace = r.headers.get("X-Trace-ID", "")
    if not trace or len(trace)>128 or not all(c.isascii() and (c.isalnum() or c in "-_") for c in trace):
        trace = r.state.id
    r.state.trace_id = trace
    with obs.bind(trace_id=trace, http_request_id=r.state.id):
        try:
            response = await call_next(r)
        except Exception as exc:
            obs.emit("http.unhandled" if getattr(r.state, "owner", None) else "service.failed", level="ERROR", exc=exc,
                     path=getattr(r.scope.get("route"), "path", "unknown_route"),
                     owner=getattr(r.state, "owner", None), duration_ms=round((monotonic()-stamp)*1000))
            response = await problem(r, Problem(500, "服务处理异常，请通过错误编号查看日志", "internal_error"))
        if not r.url.path.startswith("/api/diagnostics/"):
            obs.emit("http.completed", level="ERROR" if response.status_code>=500 else "WARNING" if response.status_code>=400 else "INFO",
                     owner=getattr(r.state, "owner", None), path=r.url.path, method=r.method,
                     status=response.status_code, duration_ms=round((monotonic()-stamp)*1000))
    response.headers["X-Request-ID"] = r.state.id
    response.headers["X-Trace-ID"] = trace
    if "Cache-Control" not in response.headers:
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(Problem)
async def problem(r, e):
    obs.emit("request.rejected", level="ERROR" if e.status>=500 else "WARNING", code=e.code,
             status=e.status, path=r.url.path, owner=getattr(r.state, "owner", None))
    return JSONResponse(
        {"code": e.code, "message": e.message, "request_id": r.state.id, "trace_id": getattr(r.state, "trace_id", r.state.id)},
        status_code=e.status,
    )


@app.exception_handler(RequestValidationError)
async def invalid(r, e):
    obs.emit("request.validation_failed", level="WARNING", owner=getattr(r.state, "owner", None),
             issues=[{"field":list(issue["loc"]),"rule":issue["type"]} for issue in e.errors()])
    return await problem(r, Problem(422, "输入字段无效，请检查类型、时间或必填项"))


@app.exception_handler(SQLAlchemyError)
async def database_error(r, e):
    obs.emit("database.failed", module="database", level="ERROR", exc=e, owner=getattr(r.state, "owner", None))
    return await problem(r, Problem(503, "数据库暂时不可用，请稍后重试"))


@app.get("/api/health/live")
def live():
    return {"ok": True}


@app.get("/api/health/ready")
def ready():
    with engine.connect() as c:
        query(c, "SELECT 1 FROM accounts LIMIT 1")
        return {"ok": True}
