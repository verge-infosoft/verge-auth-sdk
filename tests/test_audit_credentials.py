"""An audit record carries the application's own credentials, and a refusal never disturbs the visitor's request."""
import time

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.testclient import TestClient

from verge_auth_sdk import add_central_auth, middleware as sdk

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def client(monkeypatch):
    for name, value in {"AUTH_BASE_URL": "https://iam.example.test", "SERVICE_FRONTEND_URL": "https://app.example.test",
                        "SERVICE_NAME": "demo-service", "VERGE_CLIENT_ID": "id-1", "VERGE_CLIENT_SECRET": "secret-1",
                        "VERGE_SERVICE_SECRET": "service-1"}.items():
        monkeypatch.setenv(name, value)
    sent = []

    class Client:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def post(self, url, json=None, headers=None):
            sent.append((url, json, headers))
            return httpx.Response(test.answer, request=httpx.Request("POST", url))

    monkeypatch.setattr(sdk.httpx, "AsyncClient", Client)
    monkeypatch.setattr(sdk, "ENABLE_AUDIT_LOGGING", True)
    monkeypatch.setattr(sdk, "JWT_PUBLIC_KEY", KEY.public_key())
    monkeypatch.setattr(sdk, "REGISTERED_ROUTES", [{"path": "/api/items", "method": "GET"}])
    app = FastAPI()

    @app.get("/api/items")
    def items():
        return ["one"]

    add_central_auth(app)
    app.router.on_startup.clear()
    test = TestClient(app, follow_redirects=False)
    test.answer, test.sent = 200, sent
    now = int(time.time())
    test.headers["Authorization"] = "Bearer " + jwt.encode(
        {"user_id": 7, "organization_id": 3, "scope": "platform", "email": "asha@example.com", "aud": "demo-service",
         "iat": now, "exp": now + 600, "permissions": ["demo-service:/api/items:get"]}, KEY, algorithm="RS256")
    return test


def test_the_record_carries_all_three_credentials(client):
    assert client.get("/api/items").json() == ["one"]
    (url, body, headers), = client.sent
    assert url == "https://iam.example.test/audit/ingest" and body["service_name"] == "demo-service"
    assert headers == {"X-Client-Id": "id-1", "X-Client-Secret": "secret-1", "X-Verge-Service-Secret": "service-1"}
    assert "secret-1" not in str(body)


def test_a_refused_record_is_noted_and_the_request_goes_on(client, capsys):
    client.answer = 401
    assert client.get("/api/items").status_code == 200
    noted = capsys.readouterr().out
    assert "Audit record refused: HTTP 401" in noted and "secret-1" not in noted
