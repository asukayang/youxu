import secrets
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from test_backend import task


def test_account_isolation_and_concurrent_write(user):
    from app.db import engine, query
    from app.auth import ph

    a = task(user, "私有事项")
    path = "/api/tasks/" + a["id"]
    pwd = secrets.token_urlsafe()
    with engine.begin() as c:
        query(
            c,
            "INSERT INTO accounts(username,password_hash) VALUES (:u,:h)",
            u="peer",
            h=ph.hash(pwd),
        )
    with TestClient(user.app) as other:
        tok = other.post(
            "/api/session", json=dict(username="peer", password=pwd, client="desktop")
        ).json()["access_token"]
        other.headers["Authorization"] = "Bearer " + tok
        assert other.get(path).status_code == 404 and other.get(
            "/api/tasks"
        ).json() == {"items": []}
        assert other.patch(path, json={"version": 1, "title": "x"}).status_code == 404
    with ThreadPoolExecutor(2) as pool:
        statuses = list(
            pool.map(
                lambda title: (
                    user.patch(path, json={"version": 1, "title": title}).status_code
                ),
                ["A", "B"],
            )
        )
    assert sorted(statuses) == [200, 409]
