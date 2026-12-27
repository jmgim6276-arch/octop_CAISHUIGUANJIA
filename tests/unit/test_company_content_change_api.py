"""Real publisher → authenticated desktop → signed item preview and installation."""

from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from octop.api.routers.content_updates import router
from octop.api.routers.skills import router as skills_router
from octop.infra.content.catalog import ContentError, canonical_json, parse_json
from octop.infra.content.changes import ContentChanges, SignedChanges
from octop.infra.content.packages import package_id
from octop.infra.content.release import build_release
from octop.infra.content.service import ContentUpdates, updates_for
from tests.unit import test_company_content_api as api_tests
from tests.unit import test_company_content_bundle as bundle_tests
from tests.unit import test_company_content_download as download_tests
from tests.unit.test_company_accounts import app_for, authority  # noqa: F401
from tests.unit.test_company_content_bundle import login, publish
from tests.unit.test_company_content_client import cache_fixture  # noqa: F401
from tests.unit.test_company_content_install import installer_fixture  # noqa: F401
from tests.unit.test_company_content_release import source_fixture  # noqa: F401

system = api_tests.system
bundled_client = bundle_tests.bundled_client
downloader = download_tests.downloader


@pytest.fixture
async def desktop(bundled_client):
    _, server, publisher, _, requests = bundled_client
    app = app_for(server)
    app.include_router(router, prefix="/api")
    app.include_router(skills_router, prefix="/api")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://client"
    ) as http:
        yield http, app, server, publisher, requests


async def test_client_compares_installed_version_across_skipped_releases(desktop, source):
    http, app, server, publisher, requests = desktop
    response = await login(http)
    assert response.status_code == 200
    headers = {"Authorization": "Bearer " + response.json()["access_token"]}
    uid = response.json()["user"]["id"]
    registry = server.app_runtime.agent_registry
    agent_id = registry.list_agents(uid)[0].agent_id
    skills_url = f"/api/agents/{agent_id}/skills"
    rows = await http.get(skills_url, headers=headers)
    assert rows.status_code == 200, rows.text
    skill = next(row for row in rows.json() if row["slug"] == "测试技能")
    assert skill["company_source"] == {"id": "test-skill", "version": "1.0.0"}
    # An unchanged intermediate release must not mask an earlier change.
    (source / "skills/test-skill/config.json").write_bytes(b'{"precision":3}')
    publish(publisher, source, "1.0.1")
    publish(publisher, source, "1.0.2")
    url = "/api/content-updates/changes?version=1.0.2"
    assert (await http.get(url)).status_code == 401
    requests.clear()
    result = await http.get(url, headers=headers)
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "no-store"
    assert requests == ["changes?version=1.0.2&from_version=1.0.0"]
    summary = result.json()
    assert (summary["from_version"], summary["to_version"]) == ("1.0.0", "1.0.2")
    assert [(i["kind"], i["ui_id"], i["reasons"]) for i in summary["items"]] == [
        ("skill", "测试技能", ["files"]),
        ("package", package_id("tax"), ["dependencies"]),
        ("expert", "tax-expert", ["dependencies"]),
    ]
    assert summary["items"][0]["package_ids"] == ["tax"]
    assert all(i["change"] == "updated" for i in summary["items"])
    assert not any(s in result.text for s in ("precision", "config.json", "SKILL.md", "signature"))
    assert updates_for(server).installer.packages.version() == "1.0.0"
    assert (await http.get(url.replace("1.0.2", "1.0.1"), headers=headers)).status_code == 400
    installed = await http.post(
        "/api/content-updates/install", json={"version": "1.0.2"}, headers=headers
    )
    assert installed.status_code == 200, installed.text
    assert (await http.get(url, headers=headers)).status_code == 400
    restored = await http.post(
        "/api/content-updates/restore",
        json={"version": "1.0.1", "expected_current_version": "1.0.2"},
        headers=headers,
    )
    assert restored.status_code == 200, restored.text
    assert (await http.get(url, headers=headers)).json() == {
        "from_version": "1.0.1",
        "to_version": "1.0.2",
        "items": [],
    }
    assert app.openapi()["paths"]["/api/content-updates/changes"]["get"]["summary"]


async def test_workspace_badges_ignore_personal_or_detached_skills(installer, source, cache):
    from tests.unit.test_company_content_client import release
    from tests.unit.test_company_content_install import installed_agent

    updates = ContentUpdates(installer.services, installer.manager)
    key, cached = cache
    first = release(source, key, cached)
    await installer.apply(first, 1)
    agent = installed_agent(installer)
    rows = [{"slug": "测试技能", "kind": kind} for kind in ("builtin", "workspace", "package")]
    before = await updates.with_skill_sources(agent, rows)
    assert ["company_source" in row for row in before] == [False, True, False]
    workspace = installer.manager.workspace_for_agent(agent)
    await workspace.aupload_bytes("skills/测试技能/SKILL.md", b"personal")
    await installer.apply(release(source, key, cached, "1.0.1", b"new"), 1, baseline_release=first)
    assert await updates.with_skill_sources(agent, rows) == rows
    assert await workspace.adownload_bytes("skills/测试技能/SKILL.md") == b"personal"


async def test_draft_preview_matches_customer_items_and_requires_device_identity(system, source):
    http, content, accounts, _, _, token, admin, app = system
    pub = content.publisher
    draft = pub.import_draft(build_release(source, pub.signing_key)[0])
    operator = {"Authorization": "Bearer " + admin}
    customer = {"Authorization": "Bearer " + token}
    preview = await http.get(f"/api/content-admin/drafts/{draft['id']}/preview", headers=operator)
    assert preview.status_code == 200, preview.text
    items = preview.json()["items"]
    assert len(items) == 3 and all(i["change"] == "added" for i in items)
    pub.publish_test(draft["id"], draft["revision"], notes="test")
    url = "/api/company-content/changes?version=1.0.0"
    assert (await http.get(url, headers=customer)).status_code == 400
    pub.transition("1.0.0", "promote")
    for headers in ({}, operator):
        assert (await http.get(url, headers=headers)).status_code in {401, 403}
    result = await http.get(url, headers=customer)
    assert result.headers["cache-control"] == "no-store"
    assert result.json()["changes"] == {"from_version": None, "to_version": "1.0.0", "items": items}
    assert (await http.get(url + "&from_version=0.9.0", headers=customer)).status_code == 400
    assert (await http.get(url + "&from_version=bad", headers=customer)).status_code == 422
    assert app.openapi()["paths"]["/api/company-content/changes"]["get"]["summary"]
    accounts.logout(token)
    assert (await http.get(url, headers=customer)).status_code == 401


async def test_unavailable_baseline_and_tampered_catalog_cannot_supply_labels(system, source):
    _, content, _, _, account, *_ = system
    pub, customer = content.publisher, account["account_id"]
    for version in ("1.0.0", "1.0.1", "1.0.2"):
        publish(pub, source, version)
    pub.transition("1.0.1", "withdraw")
    with pytest.raises(ContentError, match="unavailable"):
        pub.customer_changes(customer, "1.0.1", "1.0.2")
    path = pub.root / "releases/1.0.0/source/catalog.json"
    raw = parse_json(path.read_bytes())
    raw["packages"][0]["name"] = "untrusted"
    path.write_bytes(canonical_json(raw))
    with pytest.raises(ContentError, match="identity"):
        pub.customer_changes(customer, "1.0.0", "1.0.2")


async def test_client_rejects_mismatched_or_modified_comparisons(downloader, monkeypatch):
    download, *_ = downloader
    key = Ed25519PrivateKey.generate()
    signed = SignedChanges.sign(
        ContentChanges(from_version="1.0.0", to_version="1.0.2", items=[]), key
    )
    request = AsyncMock(return_value=canonical_json(signed.model_dump()))
    monkeypatch.setattr(download, "_request", request)
    with pytest.raises(ContentError, match="untrusted"):
        await download.changes(7, "local-binding", "1.0.0", "1.0.2")
    download.cache.trusted_keys[signed.key_id] = key.public_key()
    with pytest.raises(ContentError, match="versions changed"):
        await download.changes(7, "local-binding", "1.0.1", "1.0.2")
    signed.changes.from_version = "1.0.1"
    request.return_value = canonical_json(signed.model_dump())
    with pytest.raises(ContentError, match="signature"):
        await download.changes(7, "local-binding", "1.0.1", "1.0.2")


async def test_stale_comparison_discarded_after_concurrent_install(installer, monkeypatch):
    updates = ContentUpdates(installer.services, installer.manager)
    state = Mock(side_effect=[{"users": {"1": {"version": v}}} for v in ("1.0.0", "1.0.1")])
    monkeypatch.setattr(updates.installer, "state", state)
    monkeypatch.setattr(updates, "download_service", AsyncMock())
    with pytest.raises(ContentError, match="installed version changed"):
        await updates.changes(1, "binding", "1.0.2")


async def test_signed_roster_archives_only_retired_bindings_and_keeps_access(desktop, source):
    from octop.api.routers.agents import router as agents_router

    http, app, server, publisher, requests = desktop
    app.include_router(agents_router, prefix="/api/agents")
    metadata = source / "catalog.json"
    original = parse_json(metadata.read_bytes())
    old = ["kxcz-audit", "kxcz-cross-border-tax"]
    common = [f"current-{n}" for n in range(6)]
    new = [f"added-{n}" for n in range(6)]

    def issue(ids, version):
        template = original["experts"][0]
        records = [dict(template, id=k, name=k) for k in ids]
        metadata.write_bytes(canonical_json(dict(original, experts=records)))
        publish(publisher, source, version)

    issue(old + common, "1.0.1")
    login_result = (await login(http)).json()
    headers = {"Authorization": "Bearer " + login_result["access_token"]}
    uid = login_result["user"]["id"]
    installer = updates_for(server).installer
    registry = installer.manager

    async def listing(query=""):
        result = await http.get("/api/agents" + query, headers=headers)
        assert result.status_code == 200, result.text
        return {item["name"]: item for item in result.json()}

    previous = await listing()
    assert set(previous) == set(old + common)
    aid = previous[old[0]]["agent_id"]
    workspace = registry.workspace_for_agent(aid)
    await workspace.aupload_bytes("inbound/retain.txt", b"preserved")
    issue(common + new, "1.0.2")
    assert await listing() == previous  # server head alone is not the local roster
    result = await http.post(
        "/api/content-updates/install", json={"version": "1.0.2"}, headers=headers
    )
    assert result.status_code == 200, result.text
    bindings = installer.state()
    requests.clear()
    assert set(await listing()) == set(common + new)
    history = await listing("?include_archived=true")
    assert len(history) == 14
    assert {k for k, v in history.items() if v.get("company_archived")} == set(old)
    assert history[old[0]]["agent_id"] == aid and registry.get_row(aid).enabled
    assert (await http.get(f"/api/agents/{aid}", headers=headers)).status_code == 200
    assert await workspace.adownload_bytes("inbound/retain.txt") == b"preserved"
    assert installer.state() == bindings and requests == []

    # A personal expert using the same template must not become archived.
    server.services.agent_repo.create(
        agent_id="PRIVATE", user_id=uid, name="personal", template_name=old[0]
    )
    assert set(await listing()) == {*common, *new, "personal"}
    assert (await http.get("/api/agents?include_archived=true")).status_code == 401
    # Missing or damaged evidence must not silently hide user work.
    manifest = installer.root / "cache/releases/1.0.2/source/catalog.json"
    signed = manifest.read_bytes()
    manifest.write_bytes(canonical_json(dict(original, experts=[])))
    assert len(await listing()) == 15
    manifest.write_bytes(signed)
    # A restore both reactivates the original IDs and retains newer personal copies.
    restored = await http.post(
        "/api/content-updates/restore",
        json={"version": "1.0.1", "expected_current_version": "1.0.2"},
        headers=headers,
    )
    assert restored.status_code == 200, restored.text
    after = await listing()
    assert len(after) == 15 and after[old[0]]["agent_id"] == aid
    assert installer.state()["users"][str(uid)]["experts"][new[0]]["personal_copy"]
