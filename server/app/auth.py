import os, secrets, hmac, time, threading
from collections import defaultdict, deque
from urllib.parse import urlsplit
from typing import Literal
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Request, Response
from pydantic import Field, SecretStr
from . import contracts
from .db import engine, one, query, digest, Problem
from .planner import Input
from . import observability as obs

router = APIRouter(prefix="/api")
ph = PasswordHasher()
COOKIE = "youxu_session"
failures = defaultdict(deque)
guard = threading.Lock()


class Login(Input):
    username: str = Field(min_length=1, max_length=120)
    password: SecretStr = Field(max_length=2048)
    client: Literal["desktop", "web"] = "web"


def bootstrap():
    with engine.begin() as c:
        if not one(c, "SELECT username FROM accounts WHERE username='admin'"):
            pw = os.environ.get("ADMIN_PASSWORD")
            if not pw:
                raise RuntimeError("ADMIN_PASSWORD required for initial account")
            query(
                c,
                "INSERT INTO accounts(username,password_hash) VALUES ('admin',:h) ON CONFLICT DO NOTHING",
                h=ph.hash(pw),
            )


def token(r):
    h = r.headers.get("authorization", "")
    return h[7:] if h.startswith("Bearer ") else r.cookies.get(COOKIE, "")


def csrf(t):
    return digest("csrf:" + t)


def origin(r):
    source = r.headers.get("origin")
    allowed = set(os.getenv("ALLOWED_ORIGINS", "").split(","))
    if (
        source
        and source not in allowed
        and (source == "null" or urlsplit(source).netloc != r.headers.get("host"))
    ):
        raise Problem(403, "请求来源不匹配")


def who(r: Request):
    t = token(r)
    with engine.connect() as c:
        row = (
            one(
                c,
                "SELECT owner FROM sessions WHERE digest=:d AND expires>now()",
                d=digest(t),
            )
            if t
            else None
        )
    if not row:
        raise Problem(401, "请重新登录")
    r.state.owner = row["owner"]
    obs.set_owner(row["owner"])
    if r.method not in ("GET", "HEAD", "OPTIONS") and not r.headers.get(
        "authorization", ""
    ).startswith("Bearer "):
        origin(r)
        if not hmac.compare_digest(r.headers.get("X-CSRF-Token", ""), csrf(t)):
            raise Problem(403, "会话校验失败，请刷新")
    return row["owner"]


@router.post(
    "/session", response_model=contracts.SessionInfo, response_model_exclude_none=True
)
def login(data: Login, r: Request, response: Response):
    origin(r)
    addr = r.client.host if r.client else "local"
    now = time.monotonic()
    with guard:
        q = failures[addr]
        while q and q[0] < now - 60:
            q.popleft()
        if len(q) >= 12:
            raise Problem(429, "尝试次数过多，请稍后再试")
        q.append(now)
    with engine.begin() as c:
        row = one(
            c, "SELECT password_hash FROM accounts WHERE username=:u", u=data.username
        )
        try:
            if not row or not ph.verify(
                row["password_hash"], data.password.get_secret_value()
            ):
                raise Problem(401, "账号或密码不正确")
        except VerificationError:
            raise Problem(401, "账号或密码不正确") from None
        t = secrets.token_urlsafe(40)
        query(
            c,
            "INSERT INTO sessions VALUES(:d,:o,now()+ interval '30 days')",
            d=digest(t),
            o=data.username,
        )
    with guard:
        if now in q:
            q.remove(now)
    if data.client == "desktop":
        return {"username": data.username, "access_token": t}
    secure = r.url.scheme == "https" or os.getenv("COOKIE_SECURE", "").lower() == "true"
    response.set_cookie(
        COOKIE,
        t,
        httponly=True,
        secure=secure,
        samesite="strict",
        max_age=2592000,
        path="/api",
    )
    return {"username": data.username, "csrf_token": csrf(t)}


@router.get(
    "/session", response_model=contracts.SessionInfo, response_model_exclude_none=True
)
def session(r: Request):
    return {"username": who(r), "csrf_token": csrf(token(r))}


@router.delete(
    "/session", response_model=contracts.Ok, response_model_exclude_none=True
)
def logout(r: Request, response: Response):
    who(r)
    with engine.begin() as c:
        query(c, "DELETE FROM sessions WHERE digest=:d", d=digest(token(r)))
    response.delete_cookie(COOKIE, path="/api")
    return {"ok": True}
