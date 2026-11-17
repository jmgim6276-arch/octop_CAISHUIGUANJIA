"""Public health exposes only the desktop profile selector for company clients."""

from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from octop.api.deps import get_server
from octop.api.routers.health import router


@pytest.mark.parametrize("mode", ["client", "local", "authority"])
async def test_health_profile_selector_is_client_only(monkeypatch, mode):
    monkeypatch.setenv("OCTOP_DESKTOP_PROFILE_ID", "a" * 64)
    server = SimpleNamespace(
        database_bound=True,
        user_manager=None,
        app_runtime=None,
        _started_at=123,
        services=SimpleNamespace(
            config=SimpleNamespace(company_auth_mode=mode, company_auth_url="https://example.test")
        ),
    )
    app = FastAPI()
    app.include_router(router, prefix="/api/health")
    app.dependency_overrides[get_server] = lambda: server
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        response = await client.get("/api/health")
        assert response.status_code == 200
        if mode == "client":
            assert response.json()["desktop_profile_id"] == "a" * 64
        else:
            assert "desktop_profile_id" not in response.json()
        monkeypatch.delenv("OCTOP_DESKTOP_PROFILE_ID")
        assert "desktop_profile_id" not in (await client.get("/api/health")).json()
