"""An existing client can follow the additive expert release with its real installer."""

import json

import pytest
from scripts.windows.build_sales_content import EXPERT_IDS, SOURCE, build_draft, revise_growth

from octop.infra.content.catalog import ContentError, canonical_json
from octop.infra.content.release import build_release, inspect_archive
from octop.infra.content.storage import atomic_new_tree
from tests.unit.test_company_content_client import cache_fixture, release  # noqa: F401
from tests.unit.test_company_content_install import installer_fixture  # noqa: F401
from tests.unit.test_company_content_release import source_fixture  # noqa: F401


async def test_sales_expert_arrives_through_content_update(source, cache, installer, tmp_path):
    key, cached = cache
    previous = release(source, key, cached)
    await installer.apply(previous, 1)
    with pytest.raises(ContentError, match="exceed"):
        build_draft(previous, previous.catalog.version)
    catalog, files = inspect_archive(build_draft(previous, "2026.12.3"))
    assert catalog.experts[:-2] == previous.catalog.experts
    assert (
        catalog.skills == previous.catalog.skills and catalog.packages == previous.catalog.packages
    )
    assert all(files[p] == data for p, data in previous.files.items() if p != "catalog.json")
    assert [e.id for e in catalog.experts[-2:]] == list(EXPERT_IDS)
    dest = tmp_path / "sales"
    atomic_new_tree(dest, files)
    payload, signed = build_release(dest, key)
    cached.capabilities.add("company-content-v1")
    updated = cached.stage(payload, canonical_json(signed.model_dump()))
    with pytest.raises(ContentError, match="standard"):
        revise_growth(updated, "2026.12.4")
    with pytest.raises(ContentError, match="already exists"):
        build_draft(updated, "2026.12.4")
    await installer.apply(updated, 1, baseline_release=previous)
    ids = installer.state()["users"]["1"]["experts"]
    assert ids[EXPERT_IDS[0]]["agent_id"] != ids[EXPERT_IDS[1]]["agent_id"]
    for expert_id, label in zip(EXPERT_IDS, ["财税销冠", "财税军师"], strict=True):
        ws = installer.manager.workspace_for_agent(ids[expert_id]["agent_id"])
        assert (
            await ws.adownload_bytes("AGENTS.md") == (SOURCE / expert_id / "AGENTS.md").read_bytes()
        )
        manifest = json.loads(await ws.adownload_bytes(".kxcz/manifest.json"))
        assert manifest["label"]["zh"] == label
        assert len(manifest["quick_prompts"]) == 3


async def test_growth_revision_follows_standard_guide_and_preserves_other_assets(
    source, cache, installer, tmp_path
):
    key, cached = cache
    cached.capabilities.add("company-content-v1")
    _, files = inspect_archive(build_draft(release(source, key, cached), "1.0.1"))
    eid = "kxcz-growth-advisor"
    original = f"experts/{eid}/AGENTS.md"
    active = f"shared/standard/{eid}/AGENTS.md"
    suffix = b"\n\n## Standard curation\n"
    old = files[original].split("## 按事实分组".encode())[0].rstrip() + b"\n"
    files[original], files[active] = old, old + suffix
    catalog = json.loads(files["catalog.json"])
    advisor = next(e for e in catalog["experts"] if e["id"] == eid)
    next(a for a in advisor["assets"] if a["target"] == "AGENTS.md")["source"] = active
    files["catalog.json"] = canonical_json(catalog)
    atomic_new_tree(tmp_path / "curated", files)
    base = release(tmp_path / "curated", key, cached, "1.0.2")
    await installer.apply(base, 1)
    agent_id = installer.state()["users"]["1"]["experts"][eid]["agent_id"]
    ws = installer.manager.workspace_for_agent(agent_id)
    assert await ws.adownload_bytes("AGENTS.md") == old + suffix

    with pytest.raises(ContentError, match="exceed"):
        revise_growth(base, "1.0.2")
    _, updated = inspect_archive(revise_growth(base, "1.0.3"))
    assert {p for p in updated if updated[p] != base.files[p]} == {original, active, "catalog.json"}
    assert updated[active] == (SOURCE / eid / "AGENTS.md").read_bytes() + suffix
    assert "不平均分配" in updated[active].decode()
    atomic_new_tree(tmp_path / "patched", updated)
    candidate = release(tmp_path / "patched", key, cached, "1.0.3")
    await installer.apply(candidate, 1, baseline_release=base)
    assert await ws.adownload_bytes("AGENTS.md") == updated[active]
    with pytest.raises(ContentError, match="append-only"):
        revise_growth(candidate, "1.0.4")
