"""An existing client can follow the additive expert release with its real installer."""

import json

import pytest
from scripts.windows.build_sales_content import EXPERT_ID, SOURCE, build_draft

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
    assert catalog.experts[:-1] == previous.catalog.experts
    assert (
        catalog.skills == previous.catalog.skills and catalog.packages == previous.catalog.packages
    )
    assert all(files[p] == data for p, data in previous.files.items() if p != "catalog.json")
    dest = tmp_path / "sales"
    atomic_new_tree(dest, files)
    payload, signed = build_release(dest, key)
    cached.capabilities.add("company-content-v1")
    updated = cached.stage(payload, canonical_json(signed.model_dump()))
    with pytest.raises(ContentError, match="already exists"):
        build_draft(updated, "2026.12.4")
    await installer.apply(updated, 1, baseline_release=previous)
    ids = installer.state()["users"]["1"]["experts"]
    ws = installer.manager.workspace_for_agent(ids[EXPERT_ID]["agent_id"])
    assert await ws.adownload_bytes("AGENTS.md") == (SOURCE / "AGENTS.md").read_bytes()
    manifest = json.loads(await ws.adownload_bytes(".kxcz/manifest.json"))
    assert manifest["label"]["zh"] == "财税拓客成交专家"
    assert len(manifest["quick_prompts"]) == 3
