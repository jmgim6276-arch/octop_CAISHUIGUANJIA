"""Actual registry/workspace coordination, without making any model requests."""

import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from octop.config import OctopConfig
from octop.infra.agents.manager import AgentCreateSpec, AgentManager
from octop.infra.content.catalog import ContentError, canonical_json
from octop.infra.content.install import ContentInstaller
from octop.infra.content.workspace_update import expert_groups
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
    assert json.loads((recovered.root / "receipts/1.json").read_bytes())["version"] == "1.0.0"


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


async def test_legacy_template_id_adopts_renamed_expert_without_duplicate(installer, source, cache):
    key, cached = cache
    first = release(source, key, cached)
    row = await installer.manager.create(
        AgentCreateSpec(user_id=1, name="My renamed expert"), activate_runtime=False
    )
    workspace = installer.manager.workspace_for_agent(row.agent_id)
    await workspace.aupload_bytes(".kxcz/manifest.json", b'{"id":"tax-expert"}')
    await workspace.aupload_bytes("USER.md", b"personal instructions")
    for group in expert_groups(first, "tax-expert").values():
        for path, data in group.items():
            await workspace.aupload_bytes(path, data)
    await installer.apply(first, 1)
    assert installed_agent(installer) == row.agent_id
    assert len(installer.manager.list_rows()) == 1
    assert installer.manager.get_row(row.agent_id).name == "My renamed expert"
    assert installer.manager.get_row(row.agent_id).last_state == "stopped"
    assert await workspace.adownload_bytes("USER.md") == b"personal instructions"
    installer.manager.start.assert_not_awaited()
    second = release(source, key, cached, "1.0.1", b"official update")
    await installer.apply(second, 1, baseline_release=first)
    assert (
        await workspace.adownload_bytes("skills/测试技能/SKILL.md")
        == second.files["skills/test-skill/SKILL.md"]
    )


async def test_independent_package_copy_follows_release_and_keeps_customer_edits(
    installer, source, cache
):
    key, cached = cache
    first = release(source, key, cached)
    await installer.apply(first, 1)
    row = await installer.manager.create(
        AgentCreateSpec(user_id=1, name="Personal workspace"), activate_runtime=False
    )
    workspace = installer.manager.workspace_for_agent(row.agent_id)
    for group in expert_groups(first, "tax-expert").values():
        for path, data in group.items():
            await workspace.aupload_bytes(path, data)
    await workspace.aupload_bytes("inbound/customer.txt", b"private business data")
    second = release(source, key, cached, "1.0.1", b"official update")
    result = await installer.apply(second, 1, baseline_release=first)
    assert result["experts"] == 1 and result["personal_copies"] == 0
    assert (
        await workspace.adownload_bytes("skills/测试技能/SKILL.md")
        == second.files["skills/test-skill/SKILL.md"]
    )
    await workspace.aupload_bytes("skills/测试技能/SKILL.md", b"personal changes")
    third = release(source, key, cached, "1.0.2", b"another official update")
    result = await installer.apply(third, 1, baseline_release=second)
    assert result["personal_copies"] == 1
    assert await workspace.adownload_bytes("skills/测试技能/SKILL.md") == b"personal changes"
    assert await workspace.adownload_bytes("inbound/customer.txt") == b"private business data"
    assert len(installer.manager.list_rows()) == 2


async def test_deleted_independent_skill_stays_deleted(installer, source, cache):
    key, cached = cache
    first = release(source, key, cached)
    row = await installer.manager.create(
        AgentCreateSpec(user_id=1, name="Personal workspace"), activate_runtime=False
    )
    workspace = installer.manager.workspace_for_agent(row.agent_id)
    for group in expert_groups(first, "tax-expert").values():
        for path, data in group.items():
            await workspace.aupload_bytes(path, data)
    await installer.apply(first, 1)
    await workspace.adelete("skills/测试技能/SKILL.md")
    result = await installer.apply(
        release(source, key, cached, "1.0.1", b"update"), 1, baseline_release=first
    )
    assert result["personal_copies"] == 1
    assert await workspace.adownload_bytes("skills/测试技能/SKILL.md") is None


async def test_signed_legacy_alias_reuses_existing_expert(installer, source, cache):
    key, cached = cache
    path = source / "catalog.json"
    catalog = json.loads(path.read_bytes())
    catalog["experts"][0]["legacy_ids"] = ["old-company-tax"]
    path.write_bytes(canonical_json(catalog))
    row = await installer.manager.create(
        AgentCreateSpec(user_id=1, name="Renamed legacy"), activate_runtime=False
    )
    workspace = installer.manager.workspace_for_agent(row.agent_id)
    await workspace.aupload_bytes(".kxcz/manifest.json", b'{"id":"old-company-tax"}')
    await workspace.aupload_bytes("AGENTS.md", b"personal instructions")
    await installer.apply(release(source, key, cached), 1)
    assert installed_agent(installer) == row.agent_id
    assert len(installer.manager.list_rows()) == 1
    assert await workspace.adownload_bytes("AGENTS.md") == b"personal instructions"


async def test_shared_package_update_is_consistent_across_owners(installer, source, cache):
    key, cached = cache
    second_user = installer.services.user_repo.create(username="member", role="user")
    third_user = installer.services.user_repo.create(username="copies-only", role="user")
    first = release(source, key, cached)
    await installer.apply(first, 1)
    await installer.apply(first, second_user, baseline_release=first)
    second_id = installer.state()["users"][str(second_user)]["experts"]["tax-expert"]["agent_id"]
    second_ws = installer.manager.workspace_for_agent(second_id)
    await second_ws.aupload_bytes("skills/测试技能/SKILL.md", b"member's own skill")
    await second_ws.aupload_bytes("inbound/private.txt", b"member's private data")
    independent = await installer.manager.create(
        AgentCreateSpec(user_id=third_user, name="Independent"), activate_runtime=False
    )
    independent_ws = installer.manager.workspace_for_agent(independent.agent_id)
    for group in expert_groups(first, "tax-expert").values():
        for path, data in group.items():
            await independent_ws.aupload_bytes(path, data)
    # The next release also adds a template for users who already installed the collection.
    path = source / "catalog.json"
    catalog = json.loads(path.read_bytes())
    catalog["experts"].append({"id": "new-expert", "name": "New expert", "packages": ["tax"]})
    path.write_bytes(canonical_json(catalog))
    second = release(source, key, cached, "1.0.1", b"company revision")
    result = await installer.apply(second, 1, baseline_release=first)
    assert result == {"version": "1.0.1", "experts": 2, "personal_copies": 0}
    state = installer.state()["users"]
    assert set(state) == {"1", str(second_user)}
    for owner_id in (1, second_user):
        assert state[str(owner_id)]["version"] == "1.0.1"
        new_id = state[str(owner_id)]["experts"]["new-expert"]["agent_id"]
        assert installer.manager.get_row(new_id).user_id == owner_id
    assert installer.packages.version() == "1.0.1"
    assert await second_ws.adownload_bytes("skills/测试技能/SKILL.md") == b"member's own skill"
    assert await second_ws.adownload_bytes("inbound/private.txt") == b"member's private data"
    assert (
        await independent_ws.adownload_bytes("skills/测试技能/SKILL.md")
        == second.files["skills/test-skill/SKILL.md"]
    )
    assert len(installer.manager.list_agents(third_user)) == 1


async def test_second_owner_failure_rolls_back_every_owner(installer, source, cache, monkeypatch):
    key, cached = cache
    second_user = installer.services.user_repo.create(username="member", role="user")
    first = release(source, key, cached)
    await installer.apply(first, 1)
    await installer.apply(first, second_user, baseline_release=first)
    before = installer.state()
    second_id = before["users"][str(second_user)]["experts"]["tax-expert"]["agent_id"]
    second_ws = installer.manager.workspace_for_agent(second_id)
    original_write = second_ws.aupload_bytes
    original_workspace = installer.manager.workspace_for_agent
    calls = 0

    async def fail_once(path, data):
        nonlocal calls
        await original_write(path, data)
        calls += 1
        if calls == 1:
            raise OSError("second owner's disk failed")

    monkeypatch.setattr(second_ws, "aupload_bytes", fail_once)
    monkeypatch.setattr(
        installer.manager,
        "workspace_for_agent",
        lambda aid: second_ws if aid == second_id else original_workspace(aid),
    )
    with pytest.raises(OSError, match="disk failed"):
        await installer.apply(
            release(source, key, cached, "1.0.1", b"new version"), 1, baseline_release=first
        )
    assert installer.state() == before
    assert installer.packages.version() == "1.0.0"
    for state in before["users"].values():
        aid = state["experts"]["tax-expert"]["agent_id"]
        workspace = installer.manager.workspace_for_agent(aid)
        assert (
            await workspace.adownload_bytes("skills/测试技能/SKILL.md")
            == first.files["skills/test-skill/SKILL.md"]
        )
    assert not (installer.root / "pending.json").exists()
    assert installer.manager.try_begin_content_update()
    installer.manager.end_content_update()


async def test_same_release_join_only_prepares_and_starts_new_member(
    installer, source, cache, monkeypatch
):
    key, cached = cache
    verified = release(source, key, cached)
    await installer.apply(verified, 1)
    member = installer.services.user_repo.create(username="member", role="user")
    old = installer.state()["users"]["1"]
    prior = installer.root / "receipts/1.json"
    prior.unlink()  # Already acknowledged by the original user.
    plan = AsyncMock(wraps=installer._plan_user)
    monkeypatch.setattr(installer, "_plan_user", plan)
    installer.manager.start.reset_mock()
    installer.manager.reload.reset_mock()
    await installer.apply(verified, member, baseline_release=verified)
    owners = installer.state()["users"]
    assert owners["1"] == old
    assert [call.args[1] for call in plan.await_args_list] == [member]
    assert not prior.exists() and (installer.root / f"receipts/{member}.json").exists()
    new_agent = owners[str(member)]["experts"]["tax-expert"]["agent_id"]
    installer.manager.start.assert_awaited_once_with(new_agent)
    installer.manager.reload.assert_not_awaited()


@pytest.mark.parametrize(
    "reason",
    [
        "legacy",
        "unseeded",
        "missing_binding",
        "changed_identity",
        "missing_projection",
        "denied_probe",
        "moved_pointer",
        "no_baseline",
        "existing_member",
        "disabled_member_expert",
    ],
)
async def test_join_requires_an_unchanged_projection_and_initialized_owners(
    installer, source, cache, monkeypatch, reason
):
    key, cached = cache
    verified = release(source, key, cached)
    await installer.apply(verified, 1)
    member = installer.services.user_repo.create(username="member", role="user")
    state = installer.state()
    if reason == "legacy":
        del state["release_identity"]
    elif reason == "unseeded":
        state["users"]["1"]["default_skills_seeded"] = False
    elif reason == "missing_binding":
        state["users"]["1"]["experts"].clear()
    elif reason == "changed_identity":
        state["release_identity"] = "0" * 64
    elif reason == "missing_projection":
        folder = installer.packages.version_root(verified.catalog.version)
        folder.rename(folder.with_name("old-projection"))
    elif reason == "denied_probe":
        package_index = installer.packages.version_root(verified.catalog.version) / "packages.json"
        path_type = type(package_index)
        is_file = path_type.is_file
        probed = False

        def deny_first_probe(path):
            nonlocal probed
            if path == package_index and not probed:
                probed = True
                raise PermissionError("public directory denied")
            return is_file(path)

        monkeypatch.setattr(path_type, "is_file", deny_first_probe)
    elif reason == "moved_pointer":
        projection = installer.packages.version_root(verified.catalog.version)
        installer.packages.public_versions = projection.parent
        old_root = installer.root / "old-public"
        (old_root / verified.catalog.version).mkdir(parents=True)
        pointer = installer.packages.root / "active.json"
        pointer.write_bytes(
            canonical_json({"version": verified.catalog.version, "public_versions": str(old_root)})
        )
    elif reason in {"existing_member", "disabled_member_expert"}:
        existing = await installer.manager.create(
            AgentCreateSpec(user_id=member, name="Existing"), activate_runtime=False
        )
        if reason == "disabled_member_expert":
            installer.services.agent_repo.set_enabled(existing.agent_id, False)
    (installer.root / "state.json").write_bytes(canonical_json(state))
    plan = AsyncMock(wraps=installer._plan_user)
    monkeypatch.setattr(installer, "_plan_user", plan)
    if reason == "missing_binding":
        # The global planner refuses to reassign an orphaned managed workspace.
        with pytest.raises(ContentError, match="already follows a different expert"):
            await installer.apply(verified, member, baseline_release=verified)
        assert plan.await_args_list[0].args[1] == 1
        assert not (installer.root / f"receipts/{member}.json").exists()
        return
    await installer.apply(
        verified, member, baseline_release=None if reason == "no_baseline" else verified
    )
    assert [call.args[1] for call in plan.await_args_list] == [1, member]
    assert installer.state()["users"]["1"]["default_skills_seeded"] is True


async def test_join_still_rejects_corrupted_packages(installer, source, cache):
    key, cached = cache
    verified = release(source, key, cached)
    await installer.apply(verified, 1)
    member = installer.services.user_repo.create(username="member", role="user")
    before = installer.state()
    (installer.packages.version_root(verified.catalog.version) / "packages.json").write_bytes(b"[]")
    with pytest.raises(ContentError, match="projection changed"):
        await installer.apply(verified, member, baseline_release=verified)
    assert installer.state() == before
    assert not (installer.root / "pending.json").exists()


async def test_join_commit_recovery_keeps_previous_receipt_and_workspace(
    installer, source, cache, monkeypatch
):
    key, cached = cache
    verified = release(source, key, cached)
    await installer.apply(verified, 1)
    first = installed_agent(installer)
    member = installer.services.user_repo.create(username="member", role="user")
    prior = installer.root / "receipts/1.json"
    prior.unlink()
    with monkeypatch.context() as mp:

        def fail_activation(_):
            raise OSError("interrupted activation")

        mp.setattr(installer.packages, "activate", fail_activation)
        with pytest.raises(OSError, match="activation"):
            await installer.apply(verified, member, baseline_release=verified)
    journal = json.loads((installer.root / "pending.json").read_bytes())
    assert journal["joining_user_id"] == member
    assert all(e["user_id"] == member for e in journal["entries"])
    recovered = ContentInstaller(installer.services, installer.manager)
    await recovered.recover_before_boot()
    assert installed_agent(recovered) == first
    assert not prior.exists()
    assert (installer.root / f"receipts/{member}.json").exists()
    assert not (installer.root / "pending.json").exists()
