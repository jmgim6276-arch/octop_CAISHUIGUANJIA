"""The actual package-copy API and the updater use compatible workspace content."""

import json

from octop.infra.content.catalog import canonical_json
from octop.infra.content.install import ContentInstaller
from octop.infra.content.packages import package_id
from tests.unit.test_company_content_client import cache_fixture, release  # noqa: F401
from tests.unit.test_company_content_release import source_fixture  # noqa: F401


async def test_http_copied_company_skill_updates_and_keeps_personal_changes(
    env_with_agent, source, cache
):
    client, server, auth, agent_id = env_with_agent
    manager = server.app_runtime.agent_registry
    user_id = manager.get_row(agent_id).user_id
    installer = ContentInstaller(server.services, manager)
    key, cached = cache
    manifest = source / "catalog.json"
    catalog = json.loads(manifest.read_bytes())
    # Exercise an independently copied skill without creating expert runtimes.
    catalog["experts"] = []
    catalog["skills"][0]["resource_mounts"] = ["tools/test-skill"]
    manifest.write_bytes(canonical_json(catalog))
    first = release(source, key, cached)
    await installer.apply(first, user_id)

    response = await client.post(
        f"/api/agents/{agent_id}/skill-packages/{package_id('tax')}/copy",
        headers=auth,
        json={"skill_slugs": ["测试技能"]},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"copied": ["测试技能"]}
    workspace = manager.workspace_for_agent(agent_id)
    skill_path = "skills/测试技能/SKILL.md"
    assert await workspace.adownload_bytes(skill_path) == first.files["skills/test-skill/SKILL.md"]
    await workspace.aupload_bytes("USER.md", b"Personal instructions")
    await workspace.aupload_bytes("inbound/customer.txt", b"Private customer document")

    second = release(source, key, cached, "1.0.1", b"Company revision")
    result = await installer.apply(second, user_id, baseline_release=first)
    assert result["personal_copies"] == 0
    assert await workspace.adownload_bytes(skill_path) == second.files["skills/test-skill/SKILL.md"]
    assert (
        await workspace.adownload_bytes("tools/test-skill/config.json")
        == second.files["skills/test-skill/config.json"]
    )

    personal = "---\nname: 测试技能\n---\nMy personal changes"
    edited = await client.put(
        f"/api/agents/{agent_id}/skills/测试技能", headers=auth, json={"content": personal}
    )
    assert edited.status_code == 200, edited.text
    saved = await workspace.adownload_bytes(skill_path)
    third = release(source, key, cached, "1.0.2", b"Another company revision")
    result = await installer.apply(third, user_id, baseline_release=second)
    assert result["personal_copies"] == 1
    assert await workspace.adownload_bytes(skill_path) == saved
    assert await workspace.adownload_bytes("USER.md") == b"Personal instructions"
    assert await workspace.adownload_bytes("inbound/customer.txt") == b"Private customer document"
    assert len(manager.list_agents(user_id)) == 2
