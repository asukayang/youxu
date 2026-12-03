import os, uuid, hashlib, json
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from fastapi.encoders import jsonable_encoder

url = make_url(os.environ["DATABASE_URL"])
if url.get_backend_name() != "postgresql":
    raise RuntimeError("PostgreSQL required")
engine = create_engine(
    url.set(drivername="postgresql+psycopg"), pool_pre_ping=True, hide_parameters=True
)


def uid():
    return uuid.uuid4().hex


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def js(v):
    return json.dumps(jsonable_encoder(v), ensure_ascii=False, sort_keys=True)


def query(c, sql, **params):
    return c.execute(text(sql), params)


def rows(c, sql, **params):
    return [dict(r) for r in query(c, sql, **params).mappings()]


def one(c, sql, **params):
    r = query(c, sql, **params).mappings().first()
    return dict(r) if r else None


class Problem(Exception):
    def __init__(self, status, message, code=None):
        self.status = status
        self.message = message
        self.code = code or {
            400: "bad_request",
            401: "unauthorized",
            403: "forbidden",
            404: "not_found",
            409: "conflict",
            422: "invalid_input",
            429: "rate_limited",
            502: "model_failure",
            503: "unavailable",
        }.get(status, "failure")


def lock(c, owner):
    query(c, "SELECT username FROM accounts WHERE username=:o FOR UPDATE", o=owner)


def replay(c, o, rid, payload):
    if rid:
        found = one(
            c, "SELECT * FROM receipts WHERE owner=:o AND request_id=:r", o=o, r=rid
        )
        if found:
            if found["fingerprint"] != digest(js(payload)):
                raise Problem(409, "请求标识已用于其他输入")
            return found["result"]


def record(c, o, rid, payload, result):
    if rid:
        query(
            c,
            "INSERT INTO receipts VALUES (:o,:r,:f,CAST(:v AS jsonb))",
            o=o,
            r=rid,
            f=digest(js(payload)),
            v=js(result),
        )
    return result
