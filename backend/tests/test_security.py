import httpx

from app.core.logging import redact
from app.core.security import host_allowed

from .conftest import TOKEN


async def test_health_is_public(client: httpx.AsyncClient):
    r = await client.get("/api/health", headers={"Authorization": ""})
    assert r.status_code == 200 and r.json()["status"] == "ok"


async def test_api_requires_token(client: httpx.AsyncClient):
    r = await client.get("/api/status", headers={"Authorization": ""})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


async def test_wrong_token_rejected(client: httpx.AsyncClient):
    r = await client.get("/api/memories", headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401
    r = await client.get("/api/memories", headers={"Authorization": TOKEN})  # missing "Bearer "
    assert r.status_code == 401


async def test_foreign_host_rejected(client: httpx.AsyncClient):
    # DNS-rebinding style request: evil.com resolving to 127.0.0.1
    r = await client.get("/api/health", headers={"Host": "evil.example.com"})
    assert r.status_code == 403


async def test_security_headers(client: httpx.AsyncClient):
    r = await client.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"


def test_host_allowed():
    assert host_allowed("127.0.0.1:8765")
    assert host_allowed("localhost")
    assert host_allowed("[::1]:8765")
    assert not host_allowed("127.0.0.1.evil.com")
    assert not host_allowed(None)


def test_redaction():
    assert "abc123secret" not in redact("Authorization: Bearer abc123secretvalue")
    assert "gsk_" not in redact("key gsk_ABCDEFGHIJKLMNOP")
    assert "hunter2" not in redact('{"api_key": "hunter2xx"}')
    assert "xZeOr" not in redact('"WebSocket /api/ws?ticket=xZeOrXWQA0pxKBuhNo85J4F" [accepted]')
    assert redact("hello world") == "hello world"


async def test_status_never_exposes_api_key(settings):
    from pydantic import SecretStr

    from app.main import build_services, create_app

    secret = "gsk_THIS_IS_A_TEST_SECRET_123456"
    settings.openai_api_key = SecretStr(secret)
    settings.openai_base_url = "http://127.0.0.1:1/v1"  # unreachable: no real call
    settings.ensure_dirs()
    svc = build_services(settings)
    await svc.db.init()
    app = create_app(settings, svc)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1", headers={"Authorization": f"Bearer {TOKEN}"}
    ) as c:
        for path in ("/api/providers", "/api/status", "/api/openapi.json"):
            r = await c.get(path)
            assert r.status_code == 200
            assert secret not in r.text
    assert secret not in repr(settings)
    await svc.providers.aclose()
    await svc.db.close()
