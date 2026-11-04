import json
from pathlib import Path

from tests.support.auth import auth_header, bootstrap_admin, seed_openai_provider


async def test_new_expert_creates_branded_workspace_and_legacy_path_is_unchanged(
    app_client, monkeypatch, tmp_path: Path
) -> None:
    client, server, home = app_client
    await bootstrap_admin(client, home)
    headers = await auth_header(client)
    await seed_openai_provider(client, headers)
    base = tmp_path / "Downloads" / ".kxcz"
    monkeypatch.setenv("OCTOP_WORKSPACES_DIR", str(base))
    existing = {row.agent_id: row.config_json for row in server.services.agent_repo.list_all()}
    response = await client.post(
        "/api/agents",
        headers=headers,
        json={
            "name": "自动目录验证",
            "config": {
                "backend": {"type": "local_shell", "virtual_mode": True},
                "memory": {"memory_enabled": False},
            },
        },
    )
    assert response.status_code == 201, response.text
    agent_id = response.json()["agent_id"]
    row = server.services.agent_repo.get(agent_id)
    config = json.loads(row.config_json)
    expected = base / agent_id
    assert config["workspace_dir"] == str(expected)
    assert config["backend"]["root_dir"] == str(expected)
    assert config["system_files_path"] == ".kxcz"
    assert expected.is_dir()
    assert (expected / ".kxcz").is_dir()
    assert not (expected / ".octop").exists()
    skill = await client.post(
        f"/api/agents/{agent_id}/skills",
        headers=headers,
        json={
            "name": "workspace-check",
            "content": "---\nname: workspace-check\ndescription: Check storage\n---\n# Check",
        },
    )
    assert skill.status_code == 201, skill.text
    assert (expected / ".kxcz/skills/workspace-check/SKILL.md").is_file()

    package = await client.post(
        "/api/skill-packages", headers=headers, json={"name": "自动工作区技能包"}
    )
    assert package.status_code == 200, package.text
    templated = await client.post(
        "/api/agents/from-expert/general-assistant",
        headers=headers,
        json={
            "name": "自动目录挂载验证",
            "backend": {"type": "local_shell", "virtual_mode": True},
            "skill_package_ids": [package.json()["id"]],
            "memory": {"memory_enabled": False},
        },
    )
    assert templated.status_code == 201, templated.text
    for old_id, old_config in existing.items():
        assert server.services.agent_repo.get(old_id).config_json == old_config
    # Cover first-run/bootstrap metadata as well as manually created experts.
    for root in (home, base, Path.home()):
        assert not [p for p in root.rglob("*") if p.name.startswith(".octop")]
