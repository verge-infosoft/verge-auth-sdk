"""Coming back from sign-in with a one-time code: an old, expired cookie must not stop the code being used."""
import os
import time

os.environ.update({"AUTH_BASE_URL": "https://iam.example.test", "SERVICE_FRONTEND_URL": "https://app.example.test",
                   "SERVICE_NAME": "demo-service", "CLIENT_ID": "id", "CLIENT_SECRET": "secret"})

import httpx
import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from verge_auth_sdk import add_central_auth, middleware as sdk


def cookie(age_seconds):
    now = int(time.time())
    return jwt.encode({"user_id": 1, "exp": now - age_seconds + 900, "iat": now - age_seconds}, "k", algorithm="HS256")


@pytest.fixture
def client(monkeypatch):
    calls = []

    class Client:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def post(self, url, json=None, headers=None):
            calls.append(url)
            return httpx.Response(200, json={"access_token": "fresh-token"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(sdk.httpx, "AsyncClient", Client)
    monkeypatch.setattr(sdk, "SERVICE_FRONTEND_URL", "https://app.example.test", raising=False)
    app = FastAPI()
    add_central_auth(app)
    app.router.on_startup.clear()
    test = TestClient(app, follow_redirects=False)
    test.exchanges = calls
    return test


def land(client, old_cookie=None):
    if old_cookie:
        client.cookies.set("verge_access", old_cookie)
    return client.get("/api/?code=abc123")


def test_an_expired_cookie_does_not_skip_the_exchange(client):
    answer = land(client, cookie(age_seconds=3600))
    assert answer.status_code == 302 and answer.headers["location"].startswith("https://app.example.test")
    assert len(client.exchanges) == 1
    assert "verge_access=fresh-token" in answer.headers["set-cookie"]


def test_an_unreadable_cookie_does_not_skip_the_exchange(client):
    land(client, "not-a-token")
    assert len(client.exchanges) == 1


def test_a_valid_cookie_still_just_drops_the_code(client):
    answer = land(client, cookie(age_seconds=10))
    assert answer.status_code == 302 and client.exchanges == []
    assert "set-cookie" not in answer.headers


def test_no_cookie_exchanges_the_code(client):
    land(client)
    assert len(client.exchanges) == 1
