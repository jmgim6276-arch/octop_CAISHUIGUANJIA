"""Customer media installs company skills before any model is configured."""

import json
from types import SimpleNamespace

import pytest

from octop.api.routers.skills import list_skills
from octop.infra.content.catalog import canonical_json, inventory_files
from octop.infra.content.packages import package_id
from octop.infra.content.service import updates_for
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User
from tests.unit.test_company_accounts import authority, provision  # noqa: F401
from tests.unit.test_company_content_bundle import (  # noqa: F401
    bundled_client,
    fresh_bundled_client,
    login,
)
from tests.unit.test_company_content_client import cache_fixture, release  # noqa: F401
from tests.unit.test_company_content_install import installer_fixture  # noqa: F401
from tests.unit.test_company_content_release import source_fixture as base_source


@pytest.fixture(name="source")
def builtin_source(tmp_path):
    source = base_source.__wrapped__(tmp_path)
    extra = source / "skills/extra-skill"
    extra.mkdir()
    (extra / "SKILL.md").write_text("---\nname: Extra\n---\nExtra skill", encoding="utf-8")
    (extra / "resource.txt").write_bytes(b"included resource")
    catalog = json.loads((source / "catalog.json").read_bytes())
    catalog["skills"].append({"id": "extra-skill", "name": "Extra", "runtime_slug": "extra-skill"})
    catalog["packages"].append({"id": "extra", "name": "Extra package", "skills": ["extra-skill"]})
    catalog["experts"].insert(0, {"id": "kxcz-general-assistant", "name": "通用助手", "skills": []})
    catalog["files"] = {p: f.model_dump() for p, f in inventory_files(source).items()}
    (source / "catalog.json").write_bytes(canonical_json(catalog))
    return source


async def test_first_login_installs_all_skills_but_keeps_specialist_selection(fresh_bundled_client):  # noqa: F811
    http, server, _, _, requests = fresh_bundled_client
    response = await login(http)
    assert response.status_code == 200, response.text
    uid = response.json()["user"]["id"]
    installer = updates_for(server).installer
    bindings = installer.state()["users"][str(uid)]["experts"]
    general = installer.manager.workspace_for_agent(bindings["kxcz-general-assistant"]["agent_id"])
    specialist = installer.manager.workspace_for_agent(bindings["tax-expert"]["agent_id"])
    assert await general.adownload_bytes("skills/测试技能/SKILL.md")
    assert await general.adownload_bytes("skills/extra-skill/resource.txt") == b"included resource"
    assert await specialist.adownload_bytes("skills/测试技能/SKILL.md")
    assert await specialist.adownload_bytes("skills/extra-skill/SKILL.md") is None
    assert not any(path.startswith("download?") for path in requests)


async def test_existing_client_receives_missing_default_skills_once(fresh_bundled_client):  # noqa: F811
    http, server, _, _, requests = fresh_bundled_client
    response = await login(http)
    uid = response.json()["user"]["id"]
    installer = updates_for(server).installer
    state = installer.state()
    owner = state["users"][str(uid)]
    aid = owner["experts"]["kxcz-general-assistant"]["agent_id"]
    workspace = installer.manager.workspace_for_agent(aid)
    # Reproduce a previous client's durable state: this skill was never installed.
    content = installer.workspace_content(aid)
    old = content.state()
    old["groups"].pop("skill:extra-skill", None)
    for path in ("SKILL.md", "resource.txt"):
        if await workspace.adownload_bytes(f"skills/extra-skill/{path}") is not None:
            await workspace.adelete(f"skills/extra-skill/{path}")
    (content.root / "state.json").write_bytes(canonical_json(old))
    owner.pop("default_skills_seeded", None)
    (installer.root / "state.json").write_bytes(canonical_json(state))
    await workspace.aupload_bytes("USER.md", b"personal prompt")
    assert (await login(http)).status_code == 200
    assert (
        await workspace.adownload_bytes("skills/extra-skill/resource.txt") == b"included resource"
    )
    assert await workspace.adownload_bytes("USER.md") == b"personal prompt"
    # Deliberate removal after migration is not undone on subsequent logins.
    await workspace.adelete("skills/extra-skill/SKILL.md")
    assert (await login(http)).status_code == 200
    assert await workspace.adownload_bytes("skills/extra-skill/SKILL.md") is None
    assert len(installer.manager.list_agents(uid)) == 2
    assert not any(path.startswith("download?") for path in requests)


@pytest.mark.parametrize("state", ["stopped", "failed"])
async def test_installed_skills_visible_without_model(installer, source, cache, state):
    key, cached = cache
    await installer.apply(release(source, key, cached), 1)
    aid = installer.state()["users"]["1"]["experts"]["kxcz-general-assistant"]["agent_id"]
    installer.services.agent_repo.set_state(aid, state)
    cfg = installer.manager.get_config(aid)
    cfg["skills_disabled"] = ["extra-skill"]
    installer.manager.persist_harness_config(aid, cfg)
    with pytest.raises(OctopError) as failure:
        installer.manager.get_agent(aid)
    assert failure.value.code in {ErrorCode.AGENT_FAILED, ErrorCode.AGENT_NOT_RUNNING}
    user = User(id=1, username="customer", role="admin", display_name=None)
    server = SimpleNamespace(app_runtime=SimpleNamespace(agent_registry=installer.manager))
    request = SimpleNamespace(headers={"Accept-Language": "zh"})
    rows = await list_skills(aid, request, as_user=None, user=user, server=server)
    by_slug = {row["slug"]: row for row in rows}
    assert {"测试技能", "extra-skill"} <= by_slug.keys()
    assert by_slug["extra-skill"]["enabled"] is False
    assert by_slug["测试技能"]["enabled"] is True
    foreign = User(id=2, username="other", role="user", display_name=None)
    with pytest.raises(OctopError) as forbidden:
        await list_skills(aid, request, as_user=None, user=foreign, server=server)
    assert forbidden.value.code == ErrorCode.FORBIDDEN
    # A removed workspace copy exposes its mounted package, matching live catalogs.
    cfg["skill_package_ids"] = [package_id("extra")]
    installer.manager.persist_harness_config(aid, cfg)
    workspace = installer.manager.workspace_for_agent(aid)
    await workspace.aupload_bytes("skills/extra-skill/SKILL.md", b"---\nremoved: true\n---\n")
    rows = await list_skills(aid, request, as_user=None, user=user, server=server)
    extra = next(row for row in rows if row["slug"] == "extra-skill")
    assert extra["kind"] == "package" and extra["enabled"] is False


async def test_default_skill_update_keeps_personal_edits_and_removal(installer, source, cache):
    key, cached = cache
    first = release(source, key, cached)
    await installer.apply(first, 1)
    aid = installer.state()["users"]["1"]["experts"]["kxcz-general-assistant"]["agent_id"]
    workspace = installer.manager.workspace_for_agent(aid)
    await workspace.aupload_bytes("skills/extra-skill/resource.txt", b"personal resource")
    await workspace.adelete("skills/测试技能/SKILL.md")
    cfg = installer.manager.get_config(aid)
    cfg["skills_disabled"] = ["extra-skill"]
    installer.manager.persist_harness_config(aid, cfg)
    await installer.apply(release(source, key, cached, "1.0.1", b"new"), 1, baseline_release=first)
    assert (
        await workspace.adownload_bytes("skills/extra-skill/resource.txt") == b"personal resource"
    )
    assert await workspace.adownload_bytes("skills/测试技能/SKILL.md") is None
    assert installer.manager.get_config(aid)["skills_disabled"] == ["extra-skill"]
