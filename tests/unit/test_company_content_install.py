"""Actual registry/workspace coordination, without making any model requests."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from octop.config import OctopConfig
from octop.infra.agents.manager import AgentManager
from octop.infra.content.install import ContentInstaller
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import build_shared_services
from octop.infra.errors import OctopError
from octop.infra.utils.paths import PathLayout
from tests.unit.test_company_content_client import cache_fixture, release  # noqa: F401
from tests.unit.test_company_content_release import source_fixture  # noqa: F401


@pytest.fixture(name="installer")
def installer_fixture(tmp_path, monkeypatch):
    monkeypatch.setenv("OCTOP_WORKSPACES_DIR", str(tmp_path / "workspaces"))
    paths = PathLayout(tmp_path / ".kxcz")
    paths.ensure_root()
    db = SqlitePool(paths.db)
    run_migrations(db)
    services = build_shared_services(db=db, paths=paths, config=OctopConfig())
    services.user_repo.create(username="customer", role="admin")
    manager = AgentManager(repos=services.repos, paths=paths)
    # Creation, SQLite, workspace IO and transactions are real; LLM bootstrap isn't needed.
    monkeypatch.setattr(manager, "start", AsyncMock())
    monkeypatch.setattr(manager, "reload", AsyncMock())
    yield ContentInstaller(services, manager)
    db.close()


def installed_agent(installer):
    return installer.state()["users"]["1"]["experts"]["tax-expert"]["agent_id"]


async def test_install_starts_new_expert_and_preserves_personal_changes(installer, source, cache):
    key, cached = cache
    result = await installer.apply(release(source, key, cached), 1)
    agent_id = installed_agent(installer)
    assert result == {"version": "1.0.0", "experts": 1, "personal_copies": 0}
    assert installer.manager.get_row(agent_id).enabled
    installer.manager.start.assert_awaited_once_with(agent_id)
    ws = installer.manager.workspace_for_agent(agent_id)
    await ws.aupload_bytes("skills/测试技能/SKILL.md", b"personal skill")
    await ws.aupload_bytes("inbound/business.txt", b"customer data")
    await ws.aupload_bytes("USER.md", b"personal prompt")
    result = await installer.apply(release(source, key, cached, "1.0.1", b"new"), 1)
    assert result["personal_copies"] == 1
    assert len(installer.manager.list_rows()) == 1
    assert await ws.adownload_bytes("skills/测试技能/SKILL.md") == b"personal skill"
    assert await ws.adownload_bytes("inbound/business.txt") == b"customer data"
    assert await ws.adownload_bytes("USER.md") == b"personal prompt"
    assert installer.packages.version() == "1.0.1"
    assert not (installer.root / "pending.json").exists()


async def test_prepare_failure_rolls_back_existing_expert(installer, source, cache, monkeypatch):
    key, cached = cache
    first = release(source, key, cached)
    await installer.apply(first, 1)
    before = installer.state()
    ws = installer.manager.workspace_for_agent(installed_agent(installer))
    original = ws.aupload_bytes
    failures = 0

    async def fail_once(path, data):
        nonlocal failures
        await original(path, data)
        failures += 1
        if failures == 1:
            raise OSError("interrupted write")

    monkeypatch.setattr(ws, "aupload_bytes", fail_once)
    monkeypatch.setattr(installer.manager, "workspace_for_agent", lambda _: ws)
    with pytest.raises(OSError, match="interrupted"):
        await installer.apply(release(source, key, cached, "1.0.1", b"new"), 1)
    assert installer.state() == before
    assert installer.packages.version() == "1.0.0"
    assert (
        await ws.adownload_bytes("skills/测试技能/SKILL.md")
        == first.files["skills/test-skill/SKILL.md"]
    )
    assert installer.manager.try_begin_content_update()
    installer.manager.end_content_update()


async def test_committed_interruption_recovers_before_boot(installer, source, cache, monkeypatch):
    key, cached = cache
    original = installer.packages.activate
    monkeypatch.setattr(
        installer.packages,
        "activate",
        lambda _: (_ for _ in ()).throw(OSError("interrupted activation")),
    )
    with pytest.raises(OSError, match="activation"):
        await installer.apply(release(source, key, cached), 1)
    assert (installer.root / "pending.json").exists()
    assert not installer.manager.begin_content_edit()
    # A fresh coordinator finishes the durable commit before any runtime can boot.
    monkeypatch.setattr(installer.packages, "activate", original)
    recovered = ContentInstaller(installer.services, installer.manager)
    await recovered.recover_before_boot()
    agent_id = installed_agent(recovered)
    assert recovered.manager.get_row(agent_id).last_state == "starting"
    assert recovered.manager.get_row(agent_id).enabled
    assert recovered.packages.version() == "1.0.0"
    assert not (recovered.root / "pending.json").exists()


async def test_busy_host_is_unchanged_and_new_tasks_wait(installer, source, cache):
    manager = installer.manager
    key, cached = cache
    verified = release(source, key, cached)
    await manager._begin_invocation("existing")
    with pytest.raises(OctopError, match="idle"):
        await installer.apply(verified, 1)
    manager._end_invocation("existing")
    assert installer.state() == {"users": {}}
    assert manager.try_begin_content_update()
    task = asyncio.create_task(manager._begin_invocation("existing"))
    await asyncio.sleep(0)
    assert not task.done()
    assert not manager.begin_content_edit()
    manager.end_content_update()
    await task
    manager._end_invocation("existing")
    assert manager.begin_content_edit()
    assert not manager.try_begin_content_update()
    manager.end_content_edit()


async def test_removed_expert_is_not_recreated(installer, source, cache):
    key, cached = cache
    await installer.apply(release(source, key, cached), 1)
    installer.services.agent_repo.delete(installed_agent(installer))
    result = await installer.apply(release(source, key, cached, "1.0.1", b"new"), 1)
    assert result["experts"] == 0
    assert installer.manager.list_rows() == []
