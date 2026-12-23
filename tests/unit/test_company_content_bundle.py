"""Public installer inputs and first-login seeding use the normal signed update path."""

import asyncio
import base64
import json
import zipfile
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from octop.api.middleware.content_update import ContentUpdateMiddleware
from octop.api.routers.company_content import router as content_router
from octop.api.routers.i18n import router as i18n_router
from octop.config import load_config
from octop.infra.content.authority import ContentAuthority
from octop.infra.content.bundle import BUNDLE_FILES, build_bundle, prepare_client_profile
from octop.infra.content.catalog import ContentError, canonical_json, inventory_files
from octop.infra.content.release import build_release, key_id
from octop.infra.content.service import updates_for
from octop.infra.db.services import SharedServices
from octop.infra.users.manager import UserManager
from tests.unit.test_company_accounts import app_for, authority, provision  # noqa: F401
from tests.unit.test_company_content_install import installer_fixture  # noqa: F401
from tests.unit.test_company_content_release import source_fixture  # noqa: F401


def public_file(path, key):
    path.write_bytes(
        canonical_json(
            {
                "format": 1,
                "keys": {
                    key_id(key.public_key()): base64.b64encode(
                        key.public_key().public_bytes_raw()
                    ).decode()
                },
                "irrelevant_private_note": "must not travel to customers",
            }
        )
    )
    return path


def make_bundle(root, source, key):
    payload, signed = build_release(source, key)
    output = root / "company-content"
    build_bundle(
        output,
        payload=payload,
        envelope=canonical_json(signed.model_dump()),
        trust_file=public_file(root / "original-trust.json", key),
        authority_url="http://127.0.0.1:8094",
    )
    return output


def test_bundle_contains_only_public_files_and_keeps_customer_configuration(tmp_path, source):
    key = Ed25519PrivateKey.generate()
    bundle = make_bundle(tmp_path, source, key)
    assert {file.name for file in bundle.iterdir()} == BUNDLE_FILES
    assert set(json.loads((bundle / "trust.json").read_bytes())) == {"format", "keys"}
    home = tmp_path / "fresh-customer"
    prepare_client_profile(bundle, home)
    config = load_config(home / "config.json")
    assert config.company_auth_mode == "client"
    assert config.company_content_bundle_dir
    data = json.loads((home / "config.json").read_bytes())
    data["port"] = 8199
    data["default_timezone"] = "UTC"
    (home / "config.json").write_bytes(canonical_json(data))
    prepare_client_profile(bundle, home)
    assert load_config(home / "config.json").port == 8199
    assert load_config(home / "config.json").default_timezone == "UTC"
    assert not (home / "kxcz.db").exists()


def test_bundle_does_not_convert_an_existing_local_installation(tmp_path, source):
    bundle = make_bundle(tmp_path, source, Ed25519PrivateKey.generate())
    home = tmp_path / "existing"
    load_config(home / "config.json")
    before = (home / "config.json").read_bytes()
    with pytest.raises(ContentError, match="existing configuration kept"):
        prepare_client_profile(bundle, home)
    assert (home / "config.json").read_bytes() == before


def test_native_first_run_accepts_its_own_verified_runtime(tmp_path, source):
    home = tmp_path / "customer-client"
    runtime = home / "portable"
    runtime.mkdir(parents=True)
    bundle = make_bundle(runtime, source, Ed25519PrivateKey.generate())
    settings = home / "desktop-settings.json"
    settings.write_text('{"Locale":"zh"}', encoding="utf-8")
    (home / "desktop-port").write_text("8198", encoding="utf-8")
    prepare_client_profile(bundle, home)
    config = load_config(home / "config.json")
    assert config.company_auth_mode == "client"
    assert config.company_auth_url == "http://127.0.0.1:8094"
    assert settings.read_text("utf-8") == '{"Locale":"zh"}'
    assert (home / "desktop-port").read_text("utf-8") == "8198"
    assert (bundle / "content.zip").is_file()


@pytest.mark.parametrize("existing", ["kxcz.db", "business.json", "desktop-settings.json"])
def test_native_first_run_still_preserves_unrecognized_customer_data(tmp_path, source, existing):
    home = tmp_path / "customer-client"
    runtime = home / "portable"
    runtime.mkdir(parents=True)
    bundle = make_bundle(runtime, source, Ed25519PrivateKey.generate())
    path = home / existing
    if existing == "desktop-settings.json":
        path.mkdir()  # A directory with this name is not native shell metadata.
    else:
        path.write_bytes(b"preserve")
    with pytest.raises(ContentError, match="fresh or configured"):
        prepare_client_profile(bundle, home)
    assert not (home / "config.json").exists()
    assert path.is_dir() or path.read_bytes() == b"preserve"


def test_external_bundle_cannot_claim_an_existing_portable_directory(tmp_path, source):
    bundle = make_bundle(tmp_path, source, Ed25519PrivateKey.generate())
    home = tmp_path / "unrelated-home"
    (home / "portable").mkdir(parents=True)
    with pytest.raises(ContentError, match="fresh or configured"):
        prepare_client_profile(bundle, home)
    assert not (home / "config.json").exists()
    assert not (home / "company-content-trust.json").exists()


def test_installed_public_runtime_accepts_only_shell_metadata_in_fresh_profile(tmp_path, source):
    bundle = make_bundle(tmp_path, source, Ed25519PrivateKey.generate())
    home = tmp_path / "new-windows-user"
    home.mkdir()
    (home / "desktop-settings.json").write_text('{"locale":"zh"}', encoding="utf-8")
    prepare_client_profile(bundle, home)
    assert load_config(home / "config.json").company_auth_mode == "client"
    assert not (home / "kxcz.db").exists()


def test_profile_validates_signed_archive_once_per_launch(tmp_path, source):
    bundle = make_bundle(tmp_path, source, Ed25519PrivateKey.generate())
    home = tmp_path / "fresh"
    for _ in range(2):
        with patch.object(zipfile, "ZipFile", wraps=zipfile.ZipFile) as opened:
            prepare_client_profile(bundle, home)
            opened.assert_called_once()

    before = (home / "config.json").read_bytes()
    path = bundle / "content.zip"
    original = path.read_bytes()
    path.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
    with patch.object(zipfile, "ZipFile", wraps=zipfile.ZipFile) as opened:
        with pytest.raises(ContentError, match="corrupted"):
            prepare_client_profile(bundle, home)
        opened.assert_not_called()
    assert (home / "config.json").read_bytes() == before


def test_profile_rejects_invalid_signature_before_decompression(tmp_path, source):
    bundle = make_bundle(tmp_path, source, Ed25519PrivateKey.generate())
    home = tmp_path / "fresh"
    path = bundle / "release.json"
    signed = json.loads(path.read_bytes())
    signed["signature"] = base64.b64encode(bytes(64)).decode()
    path.write_bytes(canonical_json(signed))
    with patch.object(zipfile, "ZipFile", wraps=zipfile.ZipFile) as opened:
        with pytest.raises(ContentError, match="signature"):
            prepare_client_profile(bundle, home)
        opened.assert_not_called()
    assert not home.exists()


def test_bundle_rejects_corruption_before_creating_customer_home(tmp_path, source):
    bundle = make_bundle(tmp_path, source, Ed25519PrivateKey.generate())
    (bundle / "content.zip").write_bytes(b"corrupted archive")
    home = tmp_path / "fresh"
    with pytest.raises(ContentError):
        prepare_client_profile(bundle, home)
    assert not home.exists()


def test_replacement_bundle_cannot_silently_rotate_customer_trust(tmp_path, source):
    first = make_bundle(tmp_path, source, Ed25519PrivateKey.generate())
    home = tmp_path / "customer"
    prepare_client_profile(first, home)
    before = (home / "company-content-trust.json").read_bytes()
    replacement = tmp_path / "replacement"
    replacement.mkdir()
    second = make_bundle(replacement, source, Ed25519PrivateKey.generate())
    with pytest.raises(ContentError, match="trust identity changed"):
        prepare_client_profile(second, home)
    assert (home / "company-content-trust.json").read_bytes() == before


def publish(publisher, source, version):
    metadata = json.loads((source / "catalog.json").read_bytes())
    metadata["version"] = version
    metadata["files"] = {name: item.model_dump() for name, item in inventory_files(source).items()}
    (source / "catalog.json").write_bytes(canonical_json(metadata))
    payload, _ = build_release(source, publisher.signing_key)
    draft = publisher.import_draft(payload)
    publisher.publish_test(draft["id"], draft["revision"], notes="Fictional bootstrap test")
    publisher.transition(version, "promote")


@pytest.fixture
async def bundled_client(authority, installer, source, tmp_path, monkeypatch):  # noqa: F811
    from octop.infra.content import service
    from octop.infra.content.download import ContentDownload

    accounts, admin, server = authority
    account = await provision(accounts, admin)
    await provision(accounts, admin, "fiction-member", account["account_id"])
    publisher = ContentAuthority(server.services, server.user_manager).publisher
    publish(publisher, source, "1.0.0")
    bundle = make_bundle(tmp_path, source, publisher.signing_key)
    company_app = app_for(server)
    company_app.include_router(content_router, prefix="/api")
    services = SharedServices(
        installer.services.paths,
        replace(
            installer.services.config,
            company_auth_mode="client",
            company_auth_url="http://127.0.0.1:8094",
            company_content_trust_file=str(bundle / "trust.json"),
            company_content_bundle_dir=str(bundle),
        ),
        installer.services.repos,
    )
    services.secret_repo.get_or_create("jwt", lambda: b"b" * 32)
    users = UserManager(services)
    await users.boot()
    services.company_client.transport = httpx.ASGITransport(company_app)
    local = SimpleNamespace(
        services=services,
        user_manager=users,
        _started=True,
        database_bound=True,
        app_runtime=SimpleNamespace(agent_registry=installer.manager, content_updates=None),
    )
    monkeypatch.setattr(service, "capabilities", lambda: {"python"})
    paths = []
    request = ContentDownload._request

    async def observed(self, uid, session, path, **kwargs):
        paths.append(path)
        return await request(self, uid, session, path, **kwargs)

    monkeypatch.setattr(ContentDownload, "_request", observed)
    app = app_for(local)
    app.include_router(i18n_router, prefix="/api")
    app.add_middleware(ContentUpdateMiddleware, server=local)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://client"
    ) as http:
        yield http, local, publisher, bundle, paths


async def login(http, username="fiction-owner"):
    return await http.post(
        "/api/auth/login", json={"username": username, "password": "FictionalSecure617!"}
    )


@pytest.fixture
async def fresh_bundled_client(bundled_client):
    _, server, _, _, _ = bundled_client
    assert server.app_runtime.agent_registry.list_rows() == []
    # The shared installer fixture starts with a local admin; new customer media
    # has no local identities until its first successful company login.
    for row in server.services.user_repo.list():
        server.services.user_repo.delete(row.id)
    server.user_manager = UserManager(server.services)
    await server.user_manager.boot()
    return bundled_client


@pytest.mark.parametrize("locale", ["zh", "en"])
async def test_fresh_company_client_can_hydrate_login_labels(fresh_bundled_client, locale):
    http, server, _, _, _ = fresh_bundled_client
    assert server.user_manager.count() == 0
    for path in ("/api/i18n/tools", "/api/i18n/skills"):
        response = await http.get(path, headers={"Accept-Language": locale})
        assert response.status_code == 200, response.text
        assert response.json()["locale"] == locale
        assert response.json()["labels"]
    # Only these public login-page labels are opened. Other APIs remain locked.
    protected = await http.get("/api/probe")
    assert protected.status_code == 503
    assert protected.json() == {"setup_required": True}
    response = await login(http)
    assert response.status_code == 200, response.text
    assert len(server.app_runtime.agent_registry.list_agents(response.json()["user"]["id"])) == 1


@pytest.mark.parametrize("mode", ["local", "authority"])
async def test_empty_nonclient_installation_keeps_label_lockdown(fresh_bundled_client, mode):
    http, server, _, _, _ = fresh_bundled_client
    assert server.user_manager.count() == 0
    server.services = replace(
        server.services, config=replace(server.services.config, company_auth_mode=mode)
    )
    for path in ("/api/i18n/tools", "/api/i18n/skills"):
        response = await http.get(path)
        assert response.status_code == 503
        assert response.json() == {"setup_required": True}


async def test_first_login_installs_and_members_join_without_automatic_upgrade(
    bundled_client, source
):
    http, server, publisher, _, requests = bundled_client
    first = await login(http)
    assert first.status_code == 200, first.text
    user_id = first.json()["user"]["id"]
    updates = updates_for(server)
    registry = server.app_runtime.agent_registry
    rows = registry.list_agents(user_id)
    assert len(rows) == 1 and rows[0].name == "税务专家"
    assert updates.installer.packages.version() == "1.0.0"
    assert not any(path.startswith("download?") for path in requests)
    workspace = registry.workspace_for_agent(rows[0].agent_id)
    await workspace.aupload_bytes("skills/测试技能/SKILL.md", b"my personal version")
    publish(publisher, source, "1.0.1")
    assert (await login(http)).status_code == 200
    member = await login(http, "fiction-member")
    assert member.status_code == 200, member.text
    member_id = member.json()["user"]["id"]
    assert len(registry.list_agents(member_id)) == 1
    assert updates.installer.state()["users"][str(member_id)]["version"] == "1.0.0"
    assert updates.installer.packages.version() == "1.0.0"
    assert await workspace.adownload_bytes("skills/测试技能/SKILL.md") == b"my personal version"
    assert not any(path.startswith("download?") for path in requests)


@pytest.mark.parametrize("other_member_installed", [False, True])
async def test_older_account_catalog_explains_mismatch_and_revokes_login(
    bundled_client, monkeypatch, other_member_installed
):
    from octop.infra.content.download import ContentDownload

    http, server, _, _, _ = bundled_client
    accounts = server.services.company_client
    registry = server.app_runtime.agent_registry
    if other_member_installed:
        assert (await login(http, "fiction-member")).status_code == 200
    prior = list(registry.list_rows())
    active = set(accounts.checked)

    async def older_release(self, uid, session):
        return {"version": "0.9.0"}

    monkeypatch.setattr(ContentDownload, "check", older_release)
    response = await login(http)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "COMPANY_CONTENT_ACCOUNT_MISMATCH"
    assert "access_token" not in response.json()
    assert list(registry.list_rows()) == prior
    assert set(accounts.checked) == active


async def test_old_installer_fetches_current_published_release(bundled_client, source):
    http, server, publisher, _, requests = bundled_client
    publish(publisher, source, "1.0.1")
    checkpoint = updates_for(server).installer.root / "cache" / "checkpoint.json"
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    checkpoint.write_text('{"highest_version":"1.0.1"}', encoding="utf-8")
    response = await login(http)
    assert response.status_code == 200, response.text
    assert updates_for(server).installer.packages.version() == "1.0.1"
    assert requests.count("download?version=1.0.1") == 1


async def test_withdrawn_bundle_does_not_create_experts(bundled_client):
    http, server, publisher, _, _ = bundled_client
    publisher.transition("1.0.0", "withdraw")
    response = await login(http)
    assert response.status_code == 400, response.text
    assert "access_token" not in response.json()
    assert server.app_runtime.agent_registry.list_rows() == []
    assert updates_for(server).installer.packages.version() is None


async def test_corrupt_bundle_does_not_create_experts(bundled_client):
    http, server, _, bundle, _ = bundled_client
    (bundle / "content.zip").write_bytes(b"tampered")
    response = await login(http)
    assert response.status_code == 400, response.text
    assert server.app_runtime.agent_registry.list_rows() == []


async def test_concurrent_first_logins_get_separate_experts(bundled_client):
    http, server, _, _, _ = bundled_client
    results = await asyncio.gather(login(http), login(http, "fiction-member"))
    assert [result.status_code for result in results] == [200, 200]
    owners = [result.json()["user"]["id"] for result in results]
    rows = server.app_runtime.agent_registry.list_rows()
    assert len(rows) == 2 and {row.user_id for row in rows} == set(owners)


async def test_bundled_login_cannot_create_users_during_content_update(bundled_client):
    http, server, _, _, _ = bundled_client
    manager = server.app_runtime.agent_registry
    count = len(server.services.user_repo.list())
    assert manager.try_begin_content_update()
    try:
        response = await login(http)
        assert response.status_code == 409, response.text
        assert len(server.services.user_repo.list()) == count
    finally:
        manager.end_content_update()
    assert (await login(http)).status_code == 200
