"""Explicit customer restores retain personal work and revalidate the published version."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from octop.api.middleware.content_update import ContentUpdateMiddleware
from octop.api.routers.content_updates import router as updates_router
from octop.infra.agents.manager import AgentCreateSpec
from octop.infra.content.catalog import ContentError, canonical_json
from octop.infra.content.download import ContentDownload
from octop.infra.content.install import ContentInstaller
from octop.infra.content.packages import package_id
from octop.infra.content.release import build_release
from octop.infra.content.service import ContentUpdates, updates_for
from octop.infra.errors import ErrorCode, OctopError
from tests.unit import test_company_accounts as account_tests
from tests.unit import test_company_content_api as content_api
from tests.unit import test_company_content_bundle as bundle_tests
from tests.unit.test_company_content_client import cache_fixture, release  # noqa: F401
from tests.unit.test_company_content_install import installed_agent, installer_fixture  # noqa: F401
from tests.unit.test_company_content_release import source_fixture  # noqa: F401

system = content_api.system
authority = account_tests.authority
bundled_client = bundle_tests.bundled_client


def add_expert(source):
    path = source / "catalog.json"
    doc = json.loads(path.read_bytes())
    doc["experts"].append({"id": "new-expert", "name": "New expert", "packages": ["tax"]})
    path.write_bytes(canonical_json(doc))


@pytest.mark.parametrize("target_kind", ["retained", "managed", "personal"])
async def test_restore_preserves_skills_from_manually_attached_newer_packages(
    installer, source, cache, target_kind
):
    key, cached = cache
    first = release(source, key, cached)
    await installer.apply(first, 1)
    add_expert(source)
    extra = source / "skills/new-skill/SKILL.md"
    extra.parent.mkdir(parents=True)
    payload = b"---\nname: newer-skill\n---\nextra attached skill"
    extra.write_bytes(payload)
    path = source / "catalog.json"
    metadata = json.loads(path.read_bytes())
    metadata["skills"].append(
        {"id": "new-skill", "name": "New skill", "runtime_slug": "newer-skill"}
    )
    metadata["packages"].append(
        {"id": "new-package", "name": "New package", "skills": ["new-skill"]}
    )
    path.write_bytes(canonical_json(metadata))
    second = release(source, key, cached, "1.0.1", b"newer company content")
    await installer.apply(second, 1, baseline_release=first)
    if target_kind == "retained":
        identifier = installer.state()["users"]["1"]["experts"]["new-expert"]["agent_id"]
    elif target_kind == "managed":
        identifier = installed_agent(installer)
    else:
        row = await installer.manager.create(
            AgentCreateSpec(user_id=1, name="Personal"), activate_runtime=False
        )
        identifier = row.agent_id
    attached = json.dumps([package_id("new-package")])
    installer.services.agent_repo.update_config(identifier, skill_package_ids=attached)
    workspace = installer.manager.workspace_for_agent(identifier)
    assert await workspace.adownload_bytes("skills/newer-skill/SKILL.md") is None
    await installer.apply(first, 1, baseline_release=second, restore_from="1.0.1")
    assert await workspace.adownload_bytes("skills/newer-skill/SKILL.md") == payload
    assert "skill:new-skill" in installer.workspace_content(identifier).state()["detached"]
    assert installer.manager.get_row(identifier).skill_package_ids == attached
    extra.write_bytes(b"---\nname: newer-skill\n---\nchanged later")
    third = release(source, key, cached, "1.0.2")
    await installer.apply(third, 1, baseline_release=first)
    assert await workspace.adownload_bytes("skills/newer-skill/SKILL.md") == payload


@pytest.mark.parametrize("managed", [False, True])
async def test_restore_keeps_a_removed_package_even_when_skill_exists_elsewhere(
    installer, source, cache, managed
):
    key, cached = cache
    first = release(source, key, cached)
    await installer.apply(first, 1)
    path = source / "catalog.json"
    metadata = json.loads(path.read_bytes())
    metadata["packages"].append(
        {"id": "new-package", "name": "New arrangement", "skills": ["test-skill"]}
    )
    path.write_bytes(canonical_json(metadata))
    second = release(source, key, cached, "1.0.1", b"new skill text")
    await installer.apply(second, 1)
    if managed:
        identifier = installed_agent(installer)
    else:
        row = await installer.manager.create(
            AgentCreateSpec(user_id=1, name="Personal"), activate_runtime=False
        )
        identifier = row.agent_id
    installer.services.agent_repo.update_config(
        identifier, skill_package_ids=json.dumps([package_id("new-package")])
    )
    workspace = installer.manager.workspace_for_agent(identifier)
    await installer.apply(first, 1, baseline_release=second, restore_from="1.0.1")
    # A normal expert already gets this skill from its old template. An independent
    # workspace must retain the disappearing package's bytes as a personal copy.
    expected = first if managed else second
    assert (
        await workspace.adownload_bytes("skills/测试技能/SKILL.md")
        == expected.files["skills/test-skill/SKILL.md"]
    )
    assert (
        "skill:test-skill" in installer.workspace_content(identifier).state()["detached"]
    ) is not managed


async def test_restore_all_members_keeps_newer_experts_and_personal_edits(installer, source, cache):
    key, cached = cache
    first = release(source, key, cached)
    member = installer.services.user_repo.create(username="member", role="user")
    await installer.apply(first, 1)
    await installer.apply(first, member)
    add_expert(source)
    second = release(source, key, cached, "1.0.1", b"newer official skill")
    await installer.apply(second, 1, baseline_release=first)
    before = installer.state()
    first_ws = installer.manager.workspace_for_agent(installed_agent(installer))
    await first_ws.aupload_bytes("inbound/customer.txt", b"business files")
    await first_ws.aupload_bytes("USER.md", b"personal prompt")
    await first_ws.aupload_bytes("skills/测试技能/SKILL.md", b"personal skill")
    result = await installer.apply(first, 1, baseline_release=second, restore_from="1.0.1")
    assert result["version"] == "1.0.0" and result["retained_experts"] == 1
    assert installer.packages.version() == "1.0.0"
    assert len(installer.manager.list_rows()) == 4
    for owner in (1, member):
        state = installer.state()["users"][str(owner)]
        assert state["version"] == "1.0.0"
        old = before["users"][str(owner)]["experts"]
        assert state["experts"]["new-expert"]["personal_copy"] is True
        assert {key: row["agent_id"] for key, row in state["experts"].items()} == {
            key: row["agent_id"] for key, row in old.items()
        }
        newer_ws = installer.manager.workspace_for_agent(old["new-expert"]["agent_id"])
        assert (
            await newer_ws.adownload_bytes("skills/测试技能/SKILL.md")
            == second.files["skills/test-skill/SKILL.md"]
        )
        receipt = json.loads((installer.root / "receipts" / f"{owner}.json").read_bytes())
        assert receipt["status"] == "restored" and receipt["version"] == "1.0.0"
    assert await first_ws.adownload_bytes("skills/测试技能/SKILL.md") == b"personal skill"
    assert await first_ws.adownload_bytes("inbound/customer.txt") == b"business files"
    assert await first_ws.adownload_bytes("USER.md") == b"personal prompt"
    peer_id = before["users"][str(member)]["experts"]["tax-expert"]["agent_id"]
    peer = installer.manager.workspace_for_agent(peer_id)
    assert (
        await peer.adownload_bytes("skills/测试技能/SKILL.md")
        == first.files["skills/test-skill/SKILL.md"]
    )
    # A later publication cannot silently reclaim the retained personal expert.
    third = release(source, key, cached, "1.0.2", b"next company version")
    await installer.apply(third, member, baseline_release=first)
    retained_id = before["users"]["1"]["experts"]["new-expert"]["agent_id"]
    retained = installer.manager.workspace_for_agent(retained_id)
    assert (
        await retained.adownload_bytes("skills/测试技能/SKILL.md")
        == second.files["skills/test-skill/SKILL.md"]
    )


async def test_restore_requires_exact_current_version_and_does_not_relax_install(
    installer, source, cache
):
    key, cached = cache
    first = release(source, key, cached)
    second = release(source, key, cached, "1.0.1", b"new")
    await installer.apply(second, 1)
    before = installer.state()
    with pytest.raises(ContentError, match="automatic"):
        await installer.apply(first, 1)
    with pytest.raises(ContentError, match="changed"):
        await installer.apply(first, 1, restore_from="1.0.2")
    with pytest.raises(ContentError, match="older"):
        await installer.apply(second, 1, restore_from="1.0.1")
    assert installer.state() == before and installer.packages.version() == "1.0.1"
    assert not (installer.root / "pending.json").exists()


async def test_failed_restore_does_not_detach_newer_expert(installer, source, cache, monkeypatch):
    key, cached = cache
    first = release(source, key, cached)
    await installer.apply(first, 1)
    add_expert(source)
    second = release(source, key, cached, "1.0.1", b"new")
    await installer.apply(second, 1)
    before = installer.state()
    agent_id = installed_agent(installer)
    ws = installer.manager.workspace_for_agent(agent_id)
    upload = ws.aupload_bytes
    resolve = installer.manager.workspace_for_agent
    failed = False

    async def interrupted(path, data):
        nonlocal failed
        await upload(path, data)
        if not failed:
            failed = True
            raise OSError("interrupted restore")

    monkeypatch.setattr(ws, "aupload_bytes", interrupted)
    monkeypatch.setattr(
        installer.manager,
        "workspace_for_agent",
        lambda identifier: ws if identifier == agent_id else resolve(identifier),
    )
    with pytest.raises(OSError, match="interrupted"):
        await installer.apply(first, 1, baseline_release=second, restore_from="1.0.1")
    assert installer.state() == before
    assert installer.packages.version() == "1.0.1"
    assert (
        await ws.adownload_bytes("skills/测试技能/SKILL.md")
        == second.files["skills/test-skill/SKILL.md"]
    )


async def test_committed_restore_keeps_its_receipt_after_restart(
    installer, source, cache, monkeypatch
):
    key, cached = cache
    first = release(source, key, cached)
    second = release(source, key, cached, "1.0.1", b"new")
    await installer.apply(second, 1)
    activate = installer.packages.activate
    monkeypatch.setattr(
        installer.packages,
        "activate",
        lambda _: (_ for _ in ()).throw(OSError("activation interrupted")),
    )
    with pytest.raises(OSError, match="activation interrupted"):
        await installer.apply(first, 1, baseline_release=second, restore_from="1.0.1")
    assert not installer.manager.begin_content_edit()
    monkeypatch.setattr(installer.packages, "activate", activate)
    recovered = ContentInstaller(installer.services, installer.manager)
    await recovered.recover_before_boot()
    assert recovered.packages.version() == "1.0.0"
    assert recovered.state()["users"]["1"]["version"] == "1.0.0"
    assert json.loads((recovered.root / "receipts/1.json").read_bytes())["status"] == "restored"
    assert not (recovered.root / "pending.json").exists()


@pytest.fixture
def restore_download(source, cache):
    key, cached = cache
    release(source, key, cached)
    root = cached.root / "releases/1.0.0"
    payload = (root / "content.zip").read_bytes()
    metadata = {
        "version": "1.0.0",
        "status": "stable",
        "notes": "Original version",
        "signature": json.loads((root / "release.json").read_bytes()),
    }
    release(source, key, cached, "1.0.1", b"new")
    requests = []

    def handle(request):
        requests.append(request)
        assert request.headers["authorization"] == "Bearer device-secret"
        if request.url.path.endswith("latest"):
            return httpx.Response(200, json={"release": metadata})
        if request.url.path.endswith("releases"):
            return httpx.Response(200, json={"releases": [metadata], "next_before": None})
        if request.url.path.endswith("release"):
            return httpx.Response(200, json=metadata)
        return httpx.Response(200, content=payload)

    accounts = SimpleNamespace(
        url="https://company.invalid",
        transport=httpx.MockTransport(handle),
        binding=lambda session, user_id: {"remote_token": "device-secret"},
    )
    return ContentDownload(accounts, cached), metadata, requests, handle


async def test_explicit_download_rechecks_target_and_preserves_high_watermark(restore_download):
    download, _, requests, _ = restore_download
    result = await download.restore(1, "binding", "1.0.0")
    assert result.catalog.version == "1.0.0"
    assert [request.url.path.rsplit("/", 1)[-1] for request in requests] == [
        "release",
        "download",
        "release",
    ]
    assert json.loads((download.cache.root / "checkpoint.json").read_bytes()) == {
        "highest_version": "1.0.1"
    }
    with pytest.raises(ContentError, match="automatic"):
        await download.download(1, "binding", "1.0.0")
    history = await download.history(1, "binding", "1.0.1")
    assert history["releases"][0]["version"] == "1.0.0"


@pytest.mark.parametrize("mutation", ["withdrawn", "test", "signature"])
async def test_unavailable_or_untrusted_restore_is_rejected_before_bytes(
    restore_download, mutation
):
    download, metadata, requests, _ = restore_download
    if mutation == "signature":
        metadata["signature"]["key_id"] = "not-trusted"
    else:
        metadata["status"] = mutation
    with pytest.raises(ContentError):
        await download.restore(1, "binding", "1.0.0")
    assert len(requests) == 1


async def test_withdrawal_during_download_does_not_use_cached_release(restore_download):
    download, _, _, original = restore_download
    count = 0

    def handle(request):
        nonlocal count
        count += 1
        if count == 3:
            return httpx.Response(400)
        return original(request)

    download.accounts.transport = httpx.MockTransport(handle)
    with pytest.raises(ContentError, match="refresh"):
        await download.restore(1, "binding", "1.0.0")
    assert count == 3


async def test_history_and_metadata_use_real_company_authorization(system, source):
    client, content, accounts, actor, account, token, operator_token, app = system
    publisher = content.publisher
    for version, status in [
        ("1.0.0", "stable"),
        ("1.0.1", "test"),
        ("1.0.2", "stable"),
        ("1.0.3", "withdrawn"),
    ]:
        path = source / "catalog.json"
        doc = json.loads(path.read_bytes())
        doc["version"] = version
        path.write_bytes(canonical_json(doc))
        data, _ = build_release(source, publisher.signing_key)
        draft = publisher.import_draft(data)
        publisher.publish_test(draft["id"], draft["revision"], notes="QA")
        if status == "stable":
            publisher.transition(version, "promote")
        elif status == "withdrawn":
            publisher.transition(version, "withdraw")
    headers = {"Authorization": "Bearer " + token}
    history = await client.get("/api/company-content/releases?before=1.0.4", headers=headers)
    assert history.status_code == 200, history.text
    assert history.headers["cache-control"] == "no-store"
    assert [row["version"] for row in history.json()["releases"]] == ["1.0.2", "1.0.0"]
    page = publisher.stable_releases("1.0.4", limit=1)
    assert page["next_before"] == "1.0.2"
    assert (
        publisher.stable_releases(page["next_before"], limit=1)["releases"][0]["version"] == "1.0.0"
    )
    for version, status in [("1.0.0", 200), ("1.0.1", 400), ("1.0.3", 400), ("0.0.1", 400)]:
        response = await client.get(
            "/api/company-content/release", params={"version": version}, headers=headers
        )
        assert response.status_code == status, response.text
    for credential in ("", "wrong", operator_token):
        for path in (
            "/api/company-content/releases?before=1.0.4",
            "/api/company-content/release?version=1.0.0",
        ):
            response = await client.get(path, headers={"Authorization": "Bearer " + credential})
            assert response.status_code in {401, 403}
    accounts.update(actor, account["account_id"], name="QA", contact="", expires_at=1, enabled=True)
    assert (
        await client.get("/api/company-content/releases?before=1.0.4", headers=headers)
    ).status_code == 403
    assert (
        await client.get("/api/company-content/release?version=1.0.0", headers=headers)
    ).status_code == 403
    operation = app.openapi()["paths"]["/api/company-content/releases"]["get"]
    assert (
        operation["summary"]
        and operation["responses"]["200"]["content"]["application/json"]["schema"]
    )


async def test_restore_rechecks_entitlement_and_rejects_stale_confirmation(
    installer, source, cache, monkeypatch
):
    key, cached = cache
    first = release(source, key, cached)
    second = release(source, key, cached, "1.0.1", b"new")
    await installer.apply(second, 1)
    download = SimpleNamespace(
        restore=AsyncMock(return_value=first),
        cache=cached,
        accounts=SimpleNamespace(
            verify=AsyncMock(side_effect=OctopError(ErrorCode.COMPANY_SESSION_REVOKED, "revoked"))
        ),
        receipt=AsyncMock(),
    )
    updates = ContentUpdates(installer.services, installer.manager)
    monkeypatch.setattr(updates, "download_service", AsyncMock(return_value=download))
    with pytest.raises(ContentError, match="changed"):
        await updates.restore(1, "session", "1.0.0", "1.0.2")
    download.restore.assert_not_awaited()
    with pytest.raises(OctopError):
        await updates.restore(1, "session", "1.0.0", "1.0.1")
    assert installer.packages.version() == "1.0.1"
    download.accounts.verify.assert_awaited_once_with("session", 1, force=True)
    download.accounts.verify.side_effect = None
    result = await updates.restore(1, "session", "1.0.0", "1.0.1")
    assert result["version"] == "1.0.0" and not result["receipt_pending"]
    download.receipt.assert_awaited_once_with(
        1, "session", version="1.0.0", status="restored", error_code=""
    )


async def test_http_restore_crosses_real_account_download_and_workspace_boundaries(
    bundled_client, source
):
    _, server, publisher, _, requests = bundled_client
    app = account_tests.app_for(server)
    app.include_router(updates_router, prefix="/api")
    app.add_middleware(ContentUpdateMiddleware, server=server)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://client"
    ) as http:
        first = await bundle_tests.login(http)
        member = await bundle_tests.login(http, "fiction-member")
        assert first.status_code == member.status_code == 200
        owner_id, member_id = first.json()["user"]["id"], member.json()["user"]["id"]
        headers = {"Authorization": "Bearer " + first.json()["access_token"]}
        member_headers = {"Authorization": "Bearer " + member.json()["access_token"]}
        add_expert(source)
        (source / "skills/test-skill/SKILL.md").write_text(
            "---\nname: 测试技能\n---\nnew company skill", encoding="utf-8"
        )
        bundle_tests.publish(publisher, source, "1.0.1")
        installed = await http.post(
            "/api/content-updates/install", json={"version": "1.0.1"}, headers=headers
        )
        assert installed.status_code == 200, installed.text
        history = await http.get("/api/content-updates/history", headers=headers)
        assert history.status_code == 200, history.text
        assert history.json()["installed_version"] == "1.0.1"
        assert [row["version"] for row in history.json()["releases"]] == ["1.0.0"]
        # No client can invoke this route with a missing device-bound local JWT.
        body = {"version": "1.0.0", "expected_current_version": "1.0.1"}
        assert (await http.post("/api/content-updates/restore", json=body)).status_code == 401
        restored = await http.post("/api/content-updates/restore", json=body, headers=headers)
        assert restored.status_code == 200, restored.text
        assert restored.json()["retained_experts"] == 1
        updates = updates_for(server)
        for identifier in (owner_id, member_id):
            assert updates.installer.state()["users"][str(identifier)]["version"] == "1.0.0"
        pending = updates.installer.root / "receipts" / f"{member_id}.json"
        assert pending.exists()
        assert (await http.get("/api/content-updates", headers=member_headers)).status_code == 200
        assert not pending.exists()
        receipts = publisher.overview()["receipts"]
        assert len(receipts) == 2
        assert all(row["version"] == "1.0.0" and row["status"] == "restored" for row in receipts)
        assert requests.count("release?version=1.0.0") == 2
        # Replaying an old confirmation cannot repeat the restore or change current state.
        assert (
            await http.post("/api/content-updates/restore", json=body, headers=headers)
        ).status_code == 400
        assert updates.installer.packages.version() == "1.0.0"
        # Withdrawal remains authoritative even though this client has cached the old bytes.
        assert (
            await http.post(
                "/api/content-updates/install", json={"version": "1.0.1"}, headers=headers
            )
        ).status_code == 200
        publisher.transition("1.0.0", "withdraw")
        unavailable = await http.post("/api/content-updates/restore", json=body, headers=headers)
        assert unavailable.status_code == 400, unavailable.text
        assert updates.installer.packages.version() == "1.0.1"
        schema = app.openapi()["paths"]["/api/content-updates/restore"]["post"]
        assert (
            schema["summary"]
            and schema["responses"]["200"]["content"]["application/json"]["schema"]
        )
