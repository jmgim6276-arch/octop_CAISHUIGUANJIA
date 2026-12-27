"""Distribution uses real company entitlement checks and the production JWT middleware."""

import json
import time
from types import SimpleNamespace

import httpx
import pytest

from octop.api.routers.company_content import router
from octop.config import OctopConfig
from octop.infra.auth.tokens import sign_token
from octop.infra.company_accounts.service import CompanyAccounts
from octop.infra.content.authority import ContentAuthority
from octop.infra.content.catalog import ContentError, canonical_json
from octop.infra.content.client import ReleaseCache
from octop.infra.content.download import ContentDownload
from octop.infra.content.release import build_release, key_id
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import RepoBundle, SharedServices
from octop.infra.users.manager import UserManager
from octop.infra.utils.paths import PathLayout
from tests.unit.test_company_accounts import app_for
from tests.unit.test_company_content_release import source_fixture  # noqa: F401


@pytest.fixture
async def system(tmp_path):
    paths = PathLayout(tmp_path / "authority")
    db = SqlitePool(paths.db)
    run_migrations(db)
    services = SharedServices(
        paths, OctopConfig(company_auth_mode="authority"), RepoBundle.from_pool(db)
    )
    secret = services.secret_repo.get_or_create("jwt", lambda: b"x" * 32)
    users = UserManager(services)
    operator = await users.create(username="operator", password="FictionalSecure617!", role="admin")
    server = SimpleNamespace(
        services=services, user_manager=users, _started=True, database_bound=True
    )
    app = app_for(server)
    app.include_router(router, prefix="/api")
    auth = CompanyAccounts(services, users)
    account = await auth.provision(
        operator,
        name="Fictional Customer",
        contact="QA",
        expires_at=int(time.time()) + 86400,
        username="customer",
        password="FictionalSecure617!",
    )
    login = await auth.login(
        "customer", "FictionalSecure617!", "fictional-device-0001", "QA device"
    )
    operator_token = sign_token(
        secret, sub=operator.id, uname=operator.username, role="admin", ttl_seconds=3600
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield (
            client,
            ContentAuthority(services, users),
            auth,
            operator,
            account,
            login["session_token"],
            operator_token,
            app,
        )
    db.close()


async def test_company_content_full_operator_and_customer_flow(system, source):
    client, content, accounts, actor, account, customer_token, operator_token, _ = system
    operator_headers = {"Authorization": "Bearer " + operator_token}
    customer_headers = {"Authorization": "Bearer " + customer_token}
    payload, _ = build_release(source, content.publisher.signing_key)
    response = await client.post(
        "/api/content-admin/drafts", content=payload, headers=operator_headers
    )
    assert response.status_code == 201, response.text
    draft = response.json()
    response = await client.post(
        f"/api/content-admin/drafts/{draft['id']}/publish",
        json={"revision": draft["revision"], "notes": "QA release"},
        headers=operator_headers,
    )
    assert response.status_code == 200, response.text
    assert (await client.get("/api/company-content/latest", headers=customer_headers)).json()[
        "release"
    ] is None
    assert (
        await client.post("/api/content-admin/releases/1.0.0/promote", headers=operator_headers)
    ).status_code == 204
    response = await client.get("/api/company-content/latest", headers=customer_headers)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["release"]["signature"]["release"]["version"] == "1.0.0"
    response = await client.get(
        "/api/company-content/download?version=1.0.0", headers=customer_headers
    )
    assert response.status_code == 200 and response.content == payload
    response = await client.post(
        "/api/company-content/receipt",
        json={"version": "1.0.0", "status": "installed"},
        headers=customer_headers,
    )
    assert response.status_code == 204, response.text
    assert (await client.get("/api/content-admin", headers=operator_headers)).json()["receipts"][0][
        "account_id"
    ] == account["account_id"]
    accounts.update(actor, account["account_id"], name="QA", contact="", expires_at=1, enabled=True)
    assert (
        await client.get("/api/company-content/download?version=1.0.0", headers=customer_headers)
    ).status_code == 403


async def test_missing_revoked_or_wrong_token_cannot_download_or_publish(system, source):
    client, content, accounts, _, _, customer_token, operator_token, _ = system
    payload, _ = build_release(source, content.publisher.signing_key)
    draft = content.publisher.import_draft(payload)
    content.publisher.publish_test(draft["id"], draft["revision"], notes="QA")
    content.publisher.transition("1.0.0", "promote")
    for token in ("", "invalid", operator_token):
        response = await client.get(
            "/api/company-content/download?version=1.0.0",
            headers={"Authorization": "Bearer " + token},
        )
        assert response.status_code in {401, 403}
    assert (
        await client.get(
            "/api/content-admin", headers={"Authorization": "Bearer " + customer_token}
        )
    ).status_code == 401
    accounts.logout(customer_token)
    assert (
        await client.get(
            "/api/company-content/download?version=1.0.0",
            headers={"Authorization": "Bearer " + customer_token},
        )
    ).status_code == 401


async def test_unknown_telemetry_is_rejected_and_openapi_has_typed_upload(system):
    client, _, _, _, _, customer_token, _, app = system
    response = await client.post(
        "/api/company-content/receipt",
        headers={"Authorization": "Bearer " + customer_token},
        json={"version": "1.0.0", "status": "installed", "business_file": "not allowed"},
    )
    assert response.status_code == 422
    schema = app.openapi()
    upload = schema["paths"]["/api/content-admin/drafts"]["post"]
    assert upload["requestBody"]["content"]["application/zip"]["schema"]["format"] == "binary"
    assert "application/json" in upload["responses"]["201"]["content"]


async def test_customer_pilot_is_scoped_for_legacy_clients(system, source):
    client, content, accounts, actor, account, token, admin, _ = system
    op = {"Authorization": "Bearer " + admin}
    customer = {"Authorization": "Bearer " + token}
    await accounts.provision(
        actor,
        name="other",
        contact="",
        expires_at=int(time.time()) + 86400,
        username="other",
        password="FictionalSecure617!",
    )
    login = await accounts.login("other", "FictionalSecure617!", "fictional-device-0002", "other")
    other = {"Authorization": "Bearer " + login["session_token"]}
    pub = content.publisher
    for version in ("1.0.0", "1.0.1"):
        path = source / "catalog.json"
        doc = json.loads(path.read_bytes())
        doc["version"] = version
        path.write_text(json.dumps(doc), encoding="utf8")
        payload, _ = build_release(source, pub.signing_key)
        draft = pub.import_draft(payload)
        pub.publish_test(draft["id"], draft["revision"], notes="fixture")
        if version == "1.0.0":
            pub.transition(version, "promote")
    url = "/api/content-admin/releases/1.0.1/pilot"
    body = {"account_ids": [account["account_id"]], "sequence": pub.overview()["sequence"]}
    assert (await client.put(url, json=body, headers=customer)).status_code != 204
    assert (await client.put(url, json=body, headers=op)).status_code == 204
    assert (await client.put(url, json=body, headers=op)).status_code != 204
    for headers, version in (
        (customer, "1.0.1"),
        (other, "1.0.0"),
        ({**other, "X-KXCZ-App-Version": "1.0.6"}, "1.0.0"),
    ):
        latest = (await client.get("/api/company-content/latest", headers=headers)).json()[
            "release"
        ]
        assert (latest["version"], latest["status"]) == (version, "stable")
        for route in ("release", "download", "changes"):
            result = await client.get(
                "/api/company-content/" + route + "?version=1.0.1", headers=headers
            )
            assert (result.status_code == 200) == (version == "1.0.1")
    assert pub.latest()["release"]["version"] == "1.0.0"
    pub.transition("1.0.1", "withdraw")
    assert pub.customer_latest(account["account_id"])["release"]["version"] == "1.0.0"
    pub.transition("1.0.1", "restore")
    assert pub.customer_latest(account["account_id"])["release"]["version"] == "1.0.0"
    pub.transition("1.0.1", "promote")
    assert pub.latest()["release"]["version"] == "1.0.1"


async def test_compatible_head_for_two_app_versions_on_one_account(system, source, tmp_path):
    client, content, accounts, _, account, token, _, app = system
    publisher = content.publisher
    public = publisher.signing_key.public_key()
    headers = {"Authorization": "Bearer " + token}
    latest = "/api/company-content/latest"
    changes = "/api/company-content/changes?version="
    path = source / "catalog.json"

    def publish(version, minimum, *, stable=True):
        doc = json.loads(path.read_bytes())
        doc.update(version=version, min_app_version=minimum)
        path.write_bytes(canonical_json(doc))
        payload, _ = build_release(source, publisher.signing_key)
        draft = publisher.import_draft(payload)
        publisher.publish_test(draft["id"], draft["revision"], notes="fixture")
        if stable:
            publisher.transition(version, "promote")

    def desktop(app_version):
        cache = ReleaseCache(
            tmp_path / app_version,
            {key_id(public): public},
            app_version=app_version,
            capabilities={"python"},
        )
        return ContentDownload(
            SimpleNamespace(
                url="http://test",
                transport=httpx.ASGITransport(app=app),
                binding=lambda *_: {"remote_token": token},
            ),
            cache,
        )

    publish("1.0.8", "1.0.4")
    publish("1.0.9", "1.0.5")
    publish("1.0.10", "1.0.6", stable=False)
    publisher.set_pilot("1.0.10", [account["account_id"]], publisher.overview()["sequence"])
    old, new = desktop("1.0.5"), desktop("1.0.6")
    for phase in ("pilot", "stable"):
        if phase == "stable":
            publisher.transition("1.0.10", "promote")
        # An unmodified 1.0.5 binary sends no header. Both requests must select
        # exactly the same signed head, including during the 1.0.6 pilot.
        legacy = (await client.get(latest, headers=headers)).json()["release"]
        assert legacy["signature"] == publisher.stable_release("1.0.9")["signature"]
        assert (await client.get(changes + "1.0.9", headers=headers)).status_code == 200
        assert (await client.get(changes + "1.0.10", headers=headers)).status_code == 400
        for device, expected in ((new, "1.0.10"), (old, "1.0.9")):
            assert (await device.check(1, "local"))["version"] == expected
            assert (await device.changes(1, "local", "1.0.8", expected)).to_version == expected
            assert (await device.download(1, "local", expected)).catalog.version == expected

    # A lower app hint must never bypass this device's anti-rollback checkpoint.
    new.cache.app_version = "1.0.5"
    with pytest.raises(ContentError, match="downgrade"):
        await new.download(1, "local", "1.0.9")
    publisher.transition("1.0.9", "withdraw")
    assert (await old.check(1, "local"))["version"] == "1.0.8"
    publisher.transition("1.0.8", "withdraw")
    assert await old.check(1, "local") is None
    assert publisher.latest()["release"]["version"] == "1.0.10"
    invalid = {**headers, "X-KXCZ-App-Version": "1.invalid"}
    assert (await client.get(latest, headers=invalid)).status_code == 422

    # Minima are signed catalog data. A changed manifest must fail closed.
    manifest = publisher.root / "releases/1.0.10/source/catalog.json"
    doc = json.loads(manifest.read_bytes())
    doc["min_app_version"] = "1.0.5"
    manifest.write_bytes(canonical_json(doc))
    assert (await client.get(latest, headers=headers)).status_code == 400
    accounts.logout(token)
    assert (await client.get(latest, headers=headers)).status_code == 401


async def test_public_opportunity_content_requires_device_support_on_same_version(
    system, source, tmp_path
):
    client, content, _, _, account, token, _, app = system
    pub = content.publisher
    pubkey = pub.signing_key.public_key()
    feature = "opportunity-public-v1"
    headers = {"Authorization": "Bearer " + token, "X-KXCZ-App-Version": "1.0.6"}
    path = source / "catalog.json"

    def publish(version, requires_lookup):
        spec = json.loads(path.read_bytes())
        spec.update(version=version, min_app_version="1.0.6")
        if requires_lookup:
            spec["experts"][0]["required_capabilities"].append(feature)
        path.write_bytes(canonical_json(spec))
        payload, _ = build_release(source, pub.signing_key)
        draft = pub.import_draft(payload)
        pub.publish_test(draft["id"], draft["revision"], notes="offline fixture")

    def desktop(*, supports_lookup):
        cache = ReleaseCache(
            tmp_path / ("new" if supports_lookup else "old"),
            {key_id(pubkey): pubkey},
            app_version="1.0.6",
            capabilities={"python", feature} if supports_lookup else {"python"},
        )
        return ContentDownload(
            SimpleNamespace(
                url="http://test",
                transport=httpx.ASGITransport(app=app),
                binding=lambda *_: {"remote_token": token},
            ),
            cache,
        )

    publish("1.0.1", False)
    pub.transition("1.0.1", "promote")
    old, new = desktop(supports_lookup=False), desktop(supports_lookup=True)
    assert (await new.download(1, "local", "1.0.1")).catalog.version == "1.0.1"
    publish("1.0.2", True)
    assert (await new.check(1, "local"))["version"] == "1.0.1"
    pub.set_pilot("1.0.2", [account["account_id"]], pub.overview()["sequence"])
    for phase in ("pilot", "stable"):
        if phase == "stable":
            pub.transition("1.0.2", "promote")
        assert (await old.check(1, "local"))["version"] == "1.0.1"
        assert (await new.check(1, "local"))["version"] == "1.0.2"
        assert (await new.changes(1, "local", "1.0.1", "1.0.2")).to_version == "1.0.2"
        assert (await new.download(1, "local", "1.0.2")).catalog.version == "1.0.2"
        assert (await old.download(1, "local", "1.0.1")).catalog.version == "1.0.1"
        for endpoint in ("changes", "release", "download"):
            res = await client.get(
                "/api/company-content/" + endpoint + "?version=1.0.2", headers=headers
            )
            assert res.status_code == 400
        assert [
            item["version"] for item in (await old.history(1, "local", "1.0.3"))["releases"]
        ] == ["1.0.1"]
    assert (await new.history(1, "local", "1.0.3"))["releases"][0]["version"] == "1.0.2"
    unsupported = {**headers, "X-KXCZ-Content-Features": "opportunity-public-v10"}
    assert (await client.get("/api/company-content/latest", headers=unsupported)).json()["release"][
        "version"
    ] == "1.0.1"
    assert (
        await client.get(
            "/api/company-content/latest", headers={"X-KXCZ-Content-Features": feature}
        )
    ).status_code == 401
    pub.transition("1.0.1", "withdraw")
    assert await old.check(1, "local") is None
    assert (await new.check(1, "local"))["version"] == "1.0.2"
