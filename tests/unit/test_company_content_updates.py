"""Client admission, entitlement recheck and receipt retry regressions."""

import asyncio
import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import FastAPI

from octop.api.middleware.content_update import ContentUpdateMiddleware
from octop.infra.content.catalog import ContentError, canonical_json
from octop.infra.content.release import key_id
from octop.infra.content.runtime import trusted_keys
from octop.infra.content.service import ContentUpdates
from octop.infra.errors import ErrorCode, OctopError
from tests.unit.test_company_content_client import cache_fixture, release  # noqa: F401
from tests.unit.test_company_content_install import installer_fixture  # noqa: F401
from tests.unit.test_company_content_release import source_fixture  # noqa: F401


async def test_restricted_login_skips_content_install_and_releases_edit_lock(
    installer, monkeypatch
):
    user = SimpleNamespace(id=1)
    accounts = SimpleNamespace(
        login=AsyncMock(return_value=(user, "restricted-session")),
        profile=Mock(return_value={"access": "restricted"}),
    )
    updates = ContentUpdates(installer.services, installer.manager)
    updates.services = SimpleNamespace(company_client=accounts)
    monkeypatch.setattr(
        updates.installer, "state", Mock(side_effect=AssertionError("content read"))
    )
    download = AsyncMock(side_effect=AssertionError("content download"))
    monkeypatch.setattr(updates, "download_service", download)
    assert await updates.login("fiction-owner", "FictionalSecure617!") == (
        user,
        "restricted-session",
    )
    assert installer.manager._content_editors == 0
    download.assert_not_awaited()
    assert installer.manager.list_rows() == []


async def test_http_mutation_and_update_are_mutually_exclusive(installer):
    entered, finish = asyncio.Event(), asyncio.Event()
    manager = installer.manager
    server = SimpleNamespace(
        services=SimpleNamespace(config=SimpleNamespace(company_auth_mode="client")),
        app_runtime=SimpleNamespace(agent_registry=manager),
    )
    app = FastAPI()
    app.add_middleware(ContentUpdateMiddleware, server=server)

    @app.post("/api/agents/edit")
    async def edit():
        entered.set()
        await finish.wait()
        return {"saved": True}

    @app.get("/api/status")
    async def status():
        return {"ok": True}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        request = asyncio.create_task(client.post("/api/agents/edit"))
        await entered.wait()
        assert not manager.try_begin_content_update()
        finish.set()
        assert (await request).status_code == 200
        assert manager.try_begin_content_update()
        assert (await client.post("/api/agents/edit")).status_code == 409
        assert (await client.get("/api/status")).status_code == 200
        manager.end_content_update()
        assert (await client.post("/api/agents/edit")).status_code == 200
        assert manager._content_editors == 0


async def test_installed_receipt_retries_without_reinstall(installer, source, cache, monkeypatch):
    key, cached = cache
    verified = release(source, key, cached)
    download = SimpleNamespace(
        download=AsyncMock(return_value=verified),
        check=AsyncMock(return_value={"version": "1.0.0"}),
        accounts=SimpleNamespace(verify=AsyncMock()),
        receipt=AsyncMock(side_effect=OctopError(ErrorCode.COMPANY_AUTH_UNAVAILABLE, "offline")),
    )
    updates = ContentUpdates(installer.services, installer.manager)
    monkeypatch.setattr(updates, "download_service", AsyncMock(return_value=download))
    result = await updates.install(1, "opaque-reference", "1.0.0")
    assert result["receipt_pending"] and result["version"] == "1.0.0"
    download.accounts.verify.assert_awaited_once_with("opaque-reference", 1, force=True)
    download.receipt.side_effect = None
    status = await updates.check(1, "opaque-reference")
    assert status["installed_version"] == "1.0.0" and not status["receipt_pending"]
    assert download.download.await_count == 1
    assert len(installer.manager.list_rows()) == 1
    assert download.receipt.call_args.kwargs == {
        "version": "1.0.0",
        "status": "installed",
        "error_code": "",
    }


async def test_revoked_during_download_does_not_install(installer, source, cache, monkeypatch):
    key, cached = cache
    download = SimpleNamespace(
        download=AsyncMock(return_value=release(source, key, cached)),
        accounts=SimpleNamespace(
            verify=AsyncMock(side_effect=OctopError(ErrorCode.COMPANY_SESSION_REVOKED, "revoked"))
        ),
    )
    updates = ContentUpdates(installer.services, installer.manager)
    monkeypatch.setattr(updates, "download_service", AsyncMock(return_value=download))
    with pytest.raises(OctopError):
        await updates.install(1, "opaque-reference", "1.0.0")
    assert installer.manager.list_rows() == []
    assert installer.state() == {"users": {}}


async def test_each_owner_reports_shared_update_under_their_own_session(
    installer, source, cache, monkeypatch
):
    key, cached = cache
    member = installer.services.user_repo.create(username="member", role="user")
    first = release(source, key, cached)
    await installer.apply(first, 1)
    await installer.apply(first, member, baseline_release=first)
    second = release(source, key, cached, "1.0.1", b"shared update")
    download = SimpleNamespace(
        download=AsyncMock(return_value=second),
        check=AsyncMock(return_value={"version": "1.0.1"}),
        cache=cached,
        accounts=SimpleNamespace(verify=AsyncMock()),
        receipt=AsyncMock(),
    )
    updates = ContentUpdates(installer.services, installer.manager)
    monkeypatch.setattr(updates, "download_service", AsyncMock(return_value=download))
    await updates.install(1, "owner-session", "1.0.1")
    download.receipt.assert_awaited_once_with(
        1, "owner-session", version="1.0.1", status="installed", error_code=""
    )
    receipt = installer.root / "receipts" / f"{member}.json"
    assert receipt.exists()
    status = await updates.check(member, "member-session")
    assert status["installed_version"] == "1.0.1" and not status["receipt_pending"]
    assert not receipt.exists()
    assert download.receipt.call_args.args == (member, "member-session")


def test_trusted_keys_are_provisioned_and_identity_checked(tmp_path, cache):
    key, _ = cache
    public = key.public_key()
    path = tmp_path / "trust.json"
    encoded = base64.b64encode(public.public_bytes_raw()).decode()
    path.write_bytes(canonical_json({"format": 1, "keys": {key_id(public): encoded}}))
    assert set(trusted_keys(path)) == {key_id(public)}
    path.write_bytes(canonical_json({"format": 1, "keys": {"wrong-key": encoded}}))
    with pytest.raises(ContentError):
        trusted_keys(path)
