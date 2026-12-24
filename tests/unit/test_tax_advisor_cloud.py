"""Company authority, local desktop and per-user native grants. No live accounts."""

import io
import json
import secrets
import time
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from fastapi import FastAPI

from octop.api.deps import get_server, is_jwt_exempt_path
from octop.api.routers import tax_advisor
from octop.api.routers.company_accounts import router
from octop.infra.errors import OctopError
from octop.infra.taxdesk import cloud, embedded, runtime
from tests.unit import test_company_accounts, test_customer_archive_integration
from tests.unit.test_company_accounts import provision
from tests.unit.test_customer_archive_integration import app_for

authority = test_company_accounts.authority
archive = test_customer_archive_integration.archive


def issued():
    now = int(time.time())
    return {
        "access_token": secrets.token_urlsafe(48),
        "token_type": "Bearer",
        "token_expires_at": now + 240,
        "account_id": "48",
        "device_id": str(uuid4()),
        "info": {
            "account_id": 48,
            "status": "active",
            "can_start_work": True,
            "scope": ["account:read", "payroll-mail"],
            "username": "QA***",
            "devices": ["unwanted private data"],
        },
    }


@pytest.mark.asyncio
async def test_authority_signs_verified_member_and_device_only(authority, monkeypatch):
    svc, admin, server = authority
    await provision(svc, admin)
    login = await svc.login("fiction-owner", "FictionalSecure617!", "fiction-device", "device", 1)
    root = "/api/company-auth/tax-advisor"
    assert is_jwt_exempt_path(root)
    assert not is_jwt_exempt_path("/api/tax-desk/advisor/embedded/cloud")
    api = FastAPI()
    api.include_router(router, prefix="/api")
    api.dependency_overrides[get_server] = lambda: server
    key = secrets.token_bytes(32)
    monkeypatch.setattr(cloud, "_configuration", lambda: ("https://accounts.example", key))
    claims = []
    data = issued()

    def exchange(request):
        assert str(request.url) == "https://accounts.example/api/v2/sso/exchange"
        assert "authorization" not in request.headers
        body = json.loads(request.content)
        assert list(body) == ["assertion"]
        payload = jwt.decode(
            body["assertion"],
            key,
            algorithms=["HS256"],
            audience="shuicanmou",
            issuer="caishui-guanjia",
        )
        assert payload["exp"] - payload["iat"] <= 60
        assert payload["sub"] == login["account_id"] + ":" + login["member_id"]
        assert payload["until"] == min(login["expires_at"], login["session_expires_at"])
        assert login["username"] not in json.dumps(payload)
        claims.append(payload)
        return httpx.Response(200, json=data)

    real = httpx.AsyncClient
    async with real(transport=httpx.ASGITransport(api), base_url="http://test") as c:
        monkeypatch.setattr(
            cloud.httpx,
            "AsyncClient",
            lambda **kwargs: real(transport=httpx.MockTransport(exchange), **kwargs),
        )
        headers = {"authorization": "Bearer " + login["session_token"]}
        for _ in range(2):
            r = await c.post(
                root, json={"account_id": "another", "device_id": "injected"}, headers=headers
            )
            assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
            assert r.json()["cloud"]["access_token"] == data["access_token"]
            assert "devices" not in r.json()["cloud"]["info"]
            assert "device_secret" not in r.text and "assertion" not in r.text
        assert claims[0]["jti"] != claims[1]["jti"]
        assert claims[0]["installation_id"] == claims[1]["installation_id"]
        assert claims[0]["device_secret"] == claims[1]["device_secret"]
        data["info"]["scope"].append("admin")
        assert (await c.post(root, headers=headers)).json() == {"state": "unavailable"}
        svc.logout(login["session_token"])
        with pytest.raises(OctopError):
            await cloud.exchange(svc, login["session_token"])
        assert len(claims) == 3


@pytest.mark.asyncio
async def test_cloud_response_and_native_pipe_are_owner_scoped(archive, monkeypatch):
    grant = cloud.Grant.model_validate(
        {**issued(), "origin": "https://accounts.example", "expires_at": int(time.time()) + 240}
    )
    revoked = []
    monkeypatch.setattr(cloud.Grant, "revoke", lambda self: revoked.append(self.account_id))
    monkeypatch.setattr(embedded, "_HOST_KEY", "a" * 64)
    monkeypatch.setattr(embedded.Host, "current", lambda: embedded.Host(123, 456))
    lease = uuid4()
    process = SimpleNamespace(stdin=io.BytesIO(), poll=lambda: None)
    live = embedded._Surface(1, lease, 1, process)
    monkeypatch.setattr(embedded, "_surface", live)
    monkeypatch.setattr(tax_advisor, "client_for", lambda server: object())
    monkeypatch.setattr(tax_advisor, "company_session_reference", lambda server, token: "verified")

    async def connect(client, ref, uid):
        assert ref == "verified" and uid == 1
        return "connected", grant

    monkeypatch.setattr(cloud, "connect", connect)
    route = "/api/tax-desk/advisor/embedded/cloud"
    headers = {"X-KXCZ-Advisor-Host": "a" * 64}
    body = {"lease": str(lease)}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(archive)), base_url="http://test"
    ) as c:
        assert (await c.post(route, json=body)).status_code == 403
        assert (
            await c.post(route, json={**body, "account_id": 2}, headers=headers)
        ).status_code == 422
        assert (
            await c.post(route, json=body, headers={**headers, "x-test-user": "2"})
        ).status_code == 409
        r = await c.post(route, json=body, headers=headers)
        assert r.json() == {"state": "connected", "expires_at": grant.expires_at}
        assert grant.access_token not in r.text
        assert json.loads(process.stdin.getvalue())["cloud"]["access_token"] == grant.access_token
        assert not embedded.deliver(1, UUID(int=0), grant)
        assert revoked == ["48"]
        assert embedded.deliver(1, lease, None)
        assert revoked == ["48", "48"] and not live.grant
        with pytest.raises(runtime.AdvisorUnavailable):
            embedded.begin_connection(2, lease)


def test_only_child_receipts_can_create_archive_items(archive, monkeypatch):
    received = []

    def collect(svc, uid, event, customer):
        received.append((svc, uid, event, customer))
        return {"id": "item", "customer_id": customer}

    monkeypatch.setattr(embedded.archive, "ingest", collect)
    process = SimpleNamespace(
        stdout=io.BytesIO(b'REPORT invalid\n{"file":"not a receipt"}\nREPORT {"title":"abc"}\n')
    )
    live = embedded._Surface(1, uuid4(), 1, process)
    embedded._receive(live, archive, "saved")
    assert received == [(archive, 1, {"title": "abc"}, "saved")]
    assert live.archive_state == "saved" and live.last_report == "item"
