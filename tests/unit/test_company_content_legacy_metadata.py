"""Legacy presentation metadata must not detach unchanged expert instructions."""

import json

from octop.infra.agents.manager import AgentCreateSpec
from octop.infra.content.catalog import canonical_json
from tests.unit.test_company_content_client import cache_fixture, release  # noqa: F401
from tests.unit.test_company_content_install import installer_fixture  # noqa: F401
from tests.unit.test_company_content_release import source_fixture  # noqa: F401


def expert_assets(source, instructions=b"company instructions"):
    directory = source / "experts/tax-expert"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "AGENTS.md").write_bytes(instructions)
    (directory / "manifest.json").write_bytes(canonical_json({"id": "tax-expert"}))
    path = source / "catalog.json"
    catalog = json.loads(path.read_bytes())
    catalog["experts"][0]["legacy_ids"] = ["old-tax-expert"]
    catalog["experts"][0]["assets"] = [
        {"source": "experts/tax-expert/AGENTS.md", "target": "AGENTS.md"},
        {"source": "experts/tax-expert/manifest.json", "target": ".kxcz/manifest.json"},
    ]
    path.write_bytes(canonical_json(catalog))


async def test_legacy_metadata_preserved_without_blocking_instruction_updates(
    installer, source, cache
):
    key, cached = cache
    expert_assets(source)
    first = release(source, key, cached)
    row = await installer.manager.create(
        AgentCreateSpec(user_id=1, name="Renamed personal display name"), activate_runtime=False
    )
    workspace = installer.manager.workspace_for_agent(row.agent_id)
    metadata = canonical_json({"id": "old-tax-expert", "icon_url": "personal-icon.png"})
    await workspace.aupload_bytes(".kxcz/manifest.json", metadata)
    await workspace.aupload_bytes("AGENTS.md", b"company instructions")
    await installer.apply(first, 1)
    assert installer.state()["users"]["1"]["experts"]["tax-expert"]["agent_id"] == row.agent_id
    expert_assets(source, b"updated company instructions")
    await installer.apply(release(source, key, cached, "1.0.1"), 1)
    assert await workspace.adownload_bytes("AGENTS.md") == b"updated company instructions"
    assert await workspace.adownload_bytes(".kxcz/manifest.json") == metadata
    assert installer.manager.get_row(row.agent_id).name == "Renamed personal display name"
    assert len(installer.manager.list_rows()) == 1


async def test_legacy_personal_instructions_remain_protected(installer, source, cache):
    key, cached = cache
    expert_assets(source)
    first = release(source, key, cached)
    await installer.apply(first, 1)
    aid = installer.state()["users"]["1"]["experts"]["tax-expert"]["agent_id"]
    workspace = installer.manager.workspace_for_agent(aid)
    await workspace.aupload_bytes("AGENTS.md", b"personal instructions")
    expert_assets(source, b"updated company instructions")
    await installer.apply(release(source, key, cached, "1.0.1"), 1)
    assert await workspace.adownload_bytes("AGENTS.md") == b"personal instructions"


async def test_prior_combined_baseline_keeps_both_personal_assets(installer, source, cache):
    key, cached = cache
    expert_assets(source)
    first = release(source, key, cached)
    await installer.apply(first, 1)
    aid = installer.state()["users"]["1"]["experts"]["tax-expert"]["agent_id"]
    content = installer.workspace_content(aid)
    state = content.state()
    # Reproduce the stored format from before metadata had an independent baseline.
    state["groups"]["expert"].update(state["groups"].pop("expert-metadata", {}))
    state["detached"] = ["expert"]
    (content.root / "state.json").write_bytes(canonical_json(state))
    workspace = installer.manager.workspace_for_agent(aid)
    metadata = canonical_json({"id": "tax-expert", "icon_url": "personal-icon.png"})
    await workspace.aupload_bytes(".kxcz/manifest.json", metadata)
    await workspace.aupload_bytes("AGENTS.md", b"personal instructions")
    expert_assets(source, b"updated company instructions")
    await installer.apply(release(source, key, cached, "1.0.1"), 1)
    assert await workspace.adownload_bytes("AGENTS.md") == b"personal instructions"
    assert await workspace.adownload_bytes(".kxcz/manifest.json") == metadata


async def test_prior_combined_baseline_continues_following_and_can_restore(
    installer, source, cache
):
    key, cached = cache
    expert_assets(source)
    first = release(source, key, cached)
    await installer.apply(first, 1)
    aid = installer.state()["users"]["1"]["experts"]["tax-expert"]["agent_id"]
    content = installer.workspace_content(aid)
    state = content.state()
    state["groups"]["expert"].update(state["groups"].pop("expert-metadata", {}))
    (content.root / "state.json").write_bytes(canonical_json(state))
    workspace = installer.manager.workspace_for_agent(aid)
    expert_assets(source, b"updated company instructions")
    metadata = canonical_json({"id": "tax-expert", "welcome_message": "New greeting"})
    (source / "experts/tax-expert/manifest.json").write_bytes(metadata)
    second = release(source, key, cached, "1.0.1")
    await installer.apply(second, 1)
    assert await workspace.adownload_bytes("AGENTS.md") == b"updated company instructions"
    assert await workspace.adownload_bytes(".kxcz/manifest.json") == metadata
    assert content.state()["detached"] == []
    await installer.apply(first, 1, baseline_release=second, restore_from="1.0.1")
    assert await workspace.adownload_bytes("AGENTS.md") == b"company instructions"
    assert await workspace.adownload_bytes(".kxcz/manifest.json") == canonical_json(
        {"id": "tax-expert"}
    )
