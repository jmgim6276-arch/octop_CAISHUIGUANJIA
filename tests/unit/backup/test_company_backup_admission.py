"""Online backups keep a consistent, idle client until the disk worker exits."""

import asyncio
import threading
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from starlette.responses import JSONResponse
from tests.unit.test_company_content_install import installer_fixture  # noqa: F401

from octop.api.middleware.content_update import ContentUpdateMiddleware
from octop.api.routers import backup as routes
from octop.infra.backup import auto
from octop.infra.backup.store import BackupFileInfo
from octop.infra.errors import ErrorCode, OctopError


@pytest.fixture
def server(installer):
    return SimpleNamespace(
        paths=installer.services.paths,
        services=SimpleNamespace(
            config=replace(
                installer.services.config,
                company_auth_mode="client",
                company_auth_url="http://127.0.0.1:8190",
            ),
            db=installer.services.db,
            audit_repo=installer.services.audit_repo,
        ),
        app_runtime=SimpleNamespace(agent_registry=installer.manager),
    )


def entry():
    return BackupFileInfo("octop-backup-test.tar.gz", 12, "2026-11-09", "2026-11-09")


@pytest.mark.parametrize("path", ["/api/backup/create", "/api/backup/auto/run"])
async def test_backup_http_reserves_client_without_counting_itself_as_a_writer(
    server, monkeypatch, path
):
    manager = server.app_runtime.agent_registry
    calls = []

    def create(**kwargs):
        assert not manager.begin_content_edit()
        assert not manager.try_begin_content_update()
        calls.append(kwargs)
        return entry()

    monkeypatch.setattr(routes, "_create_and_store_manual_backup", create)
    monkeypatch.setattr(auto, "create_and_store_auto_backup", lambda **kw: (create(**kw), []))
    app = FastAPI()
    app.add_middleware(ContentUpdateMiddleware, server=server)

    @app.exception_handler(OctopError)
    async def error_handler(_, exc):
        return JSONResponse(exc.to_envelope(), status_code=exc.status)

    @app.post(path)
    async def perform():
        if path.endswith("/create"):
            return await routes.create_backup(body=None, _=None, server=server)
        return await routes.run_auto_backup_now(_=None, server=server)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        assert manager.begin_content_edit()
        try:
            assert (await client.post(path)).status_code == 409
            assert not calls
        finally:
            manager.end_content_edit()
        assert (await client.post(path)).status_code == 200
    assert len(calls) == 1
    assert manager.try_begin_content_update()
    manager.end_content_update()


async def test_backup_holds_new_invocations_and_releases_after_failure(server):
    manager = server.app_runtime.agent_registry
    invocation = None
    with pytest.raises(OSError, match="disk full"):
        async with auto.hold_backup_lock("create", server=server):
            invocation = asyncio.create_task(manager._begin_invocation("test-agent"))
            await asyncio.sleep(0)
            assert not invocation.done()
            assert not manager.begin_content_edit()
            raise OSError("disk full")
    await asyncio.wait_for(invocation, timeout=2)
    assert auto.backup_status_payload() == {"busy": False, "operation": None}
    assert manager.begin_content_edit()
    manager.end_content_edit()


async def test_cancelled_backup_keeps_reservation_until_worker_finishes(server, monkeypatch):
    manager = server.app_runtime.agent_registry
    started, finished = asyncio.Event(), asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()

    def create(**_):
        loop.call_soon_threadsafe(started.set)
        try:
            assert release.wait(5), "test did not release backup worker"
            return entry()
        finally:
            loop.call_soon_threadsafe(finished.set)

    monkeypatch.setattr(routes, "_create_and_store_manual_backup", create)
    task = asyncio.create_task(routes.create_backup(body=None, _=None, server=server))
    try:
        await asyncio.wait_for(started.wait(), timeout=2)
        for _ in range(2):
            task.cancel()
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            assert not task.done()
            assert manager._content_update_hold is not None
            assert auto.backup_status_payload() == {"busy": True, "operation": "create"}
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(finished.wait(), timeout=2)
    assert manager.try_begin_content_update()
    manager.end_content_update()


async def test_scheduled_backup_skips_busy_client(server, monkeypatch):
    from unittest.mock import MagicMock

    from octop.config import BackupConfig

    cron = MagicMock()
    auto.persist_backup_config(server.paths.config, BackupConfig(auto_enabled=True))
    auto.apply_auto_backup_schedule(cron, server=server)
    manager = server.app_runtime.agent_registry
    assert manager.begin_content_edit()
    try:
        await cron.schedule_system_job.call_args.kwargs["func"]()
    finally:
        manager.end_content_edit()
    assert not auto.BACKUP_LOCK.locked()


async def test_busy_client_error_leaves_backup_lock_idle(server):
    manager = server.app_runtime.agent_registry
    assert manager.try_begin_content_update()
    try:
        with pytest.raises(OctopError) as error:
            async with auto.hold_backup_lock("create", server=server):
                pytest.fail("backup started while an update was active")
        assert error.value.code == ErrorCode.COMPANY_CONTENT_BUSY
        assert not auto.BACKUP_LOCK.locked()
    finally:
        manager.end_content_update()
