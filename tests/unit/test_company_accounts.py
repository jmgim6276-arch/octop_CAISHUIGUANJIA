"""Software subscription seats, cross-customer boundaries and online-only clients."""

import asyncio
import time
from types import SimpleNamespace

import httpx
import pytest
from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse

from octop.api.deps import current_user, get_server, resolve_user_from_token
from octop.api.middleware.jwt_auth import install as jwt_gate
from octop.api.middleware.setup_lockdown import install as setup_gate
from octop.api.routers.auth import router as auth_router
from octop.api.routers.company_accounts import router
from octop.api.routers.company_models import router as company_models_router
from octop.api.routers.providers import admin_router as provider_admin_router
from octop.api.routers.setup import router as setup_router
from octop.config import OctopConfig
from octop.infra.auth.tokens import sign_token
from octop.infra.backup.snapshot import remap_ownership_to_user
from octop.infra.company_accounts.models import CompanyCatalog, CompanyModels
from octop.infra.company_accounts.service import CompanyAccounts
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import RepoBundle, SharedServices
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.manager import UserManager
from octop.infra.users.permissions import user_has_permission
from octop.infra.utils.paths import PathLayout
from tests.support.company_model_probe import completion


@pytest.fixture
async def authority(tmp_path, monkeypatch):
    from octop.infra.company_accounts import phone_verification

    for name in ("ACCESS_KEY_ID", "ACCESS_KEY_SECRET", "SIGN_NAME", "TEMPLATE_CODE"):
        monkeypatch.setenv("KXCZ_SMS_" + name, "QA-fiction")

    async def send_mock(phone, code, **kwargs):
        pass

    monkeypatch.setattr(phone_verification, "send_code", send_mock)
    monkeypatch.setattr(phone_verification.secrets, "randbelow", lambda _: 123456)
    paths = PathLayout(tmp_path / "authority")
    db = SqlitePool(paths.db)
    run_migrations(db)
    services = SharedServices(
        paths, OctopConfig(company_auth_mode="authority"), RepoBundle.from_pool(db)
    )
    services.secret_repo.get_or_create("jwt", lambda: b"a" * 32)
    users = UserManager(services)
    admin = await users.create(username="operator", password="FictionalSecure617!", role="admin")
    server = SimpleNamespace(
        services=services,
        user_manager=users,
        _started=True,
        _started_at=time.time(),
        database_bound=True,
    )
    yield CompanyAccounts(services, users), admin, server
    db.close()


async def provision(svc, actor, username="fiction-owner", account_id=None):
    return await svc.provision(
        actor,
        name="Fictional Customer",
        contact="QA only",
        expires_at=int(time.time()) + 86400,
        username=username,
        password="FictionalSecure617!",
        account_id=account_id,
    )


def ready_registration(svc):
    repo = svc.services.company_model_repo
    if repo.catalog():
        return
    catalog = CompanyCatalog(
        version="qa-registration", default_model="qa", models=[{"id": "qa", "name": "QA"}]
    )
    for n in range(3):
        repo.add_key(
            key_id=f"qa-registration-{n}",
            workspace="ws-fiction",
            region="cn-beijing",
            description="QA fixture only",
            encrypted_key="QA-unused-ciphertext",
        )
    repo.publish(catalog.version, catalog.model_dump_json(), validated_at=int(time.time()))


def phone_draft(svc, phone="13800138000", *, ready=True):
    import secrets

    from octop.infra.company_accounts.phone_verification import PhoneVerification

    if ready:
        ready_registration(svc)
    proof = PhoneVerification(svc.services)
    challenge = secrets.token_urlsafe(32)
    now = int(time.time())
    svc.repo.reserve_phone_code(
        challenge_id=challenge,
        phone_hash=proof._digest("phone", phone),
        source_hash=proof._digest("source", "qa"),
        code_hash=proof._digest("code", challenge + ":123456"),
        now=now,
        expires_at=now + 300,
    )
    return {"phone": phone, "challenge_id": challenge, "sms_code": "123456"}


async def test_public_registration_has_fixed_trial_and_only_operator_can_activate(authority):
    svc, admin, server = authority
    app = app_for(server)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://qa") as c:
        before = int(time.time())
        response = await c.post(
            "/api/auth/register",
            json={
                "username": "trial-owner",
                "password": "FictionalSecure617!",
                "contact": "QA only",
                **phone_draft(svc),
            },
        )
        assert response.status_code == 201, response.text
        result = response.json()
        assert before + 86400 <= result["expires_at"] <= int(time.time()) + 86400
        duplicate = await c.post(
            "/api/auth/register",
            json={
                "username": "trial-owner",
                "password": "FictionalSecure617!",
                **phone_draft(svc, "13900139000"),
            },
        )
        assert duplicate.status_code == 409
        injected = await c.post(
            "/api/auth/register",
            json={
                "username": "injected",
                "password": "FictionalSecure617!",
                "expires_at": 9999999999,
            },
        )
        assert injected.status_code == 422
    a = next(x for x in svc.list_accounts(admin) if x["name"] == "trial-owner")
    assert a["license_type"] == "trial"
    owner = svc.users.get_by_id(a["members"][0]["user_id"])
    assert owner.role == "user"
    identity = await svc.login("trial-owner", "FictionalSecure617!", "trial-device-12345", "QA")
    assert svc.inspect(identity["session_token"])["expires_at"] == result["expires_at"]
    args = {
        "name": a["name"],
        "contact": a["contact"],
        "expires_at": a["expires_at"],
        "enabled": True,
    }
    with pytest.raises(OctopError) as error:
        svc.update(owner, a["account_id"], **args, activate=True)
    assert error.value.code == ErrorCode.FORBIDDEN
    svc.update(admin, a["account_id"], **args)
    assert svc.list_accounts(admin)[0]["license_type"] == "trial"
    svc.update(
        admin, a["account_id"], **{**args, "expires_at": before + 365 * 86400}, activate=True
    )
    assert svc.list_accounts(admin)[0]["license_type"] == "licensed"
    assert svc.inspect(identity["session_token"])["expires_at"] == before + 365 * 86400


async def test_trial_expiry_survives_restart_and_can_be_activated_later(authority, monkeypatch):
    svc, admin, server = authority
    result = await svc.register(username="expiry-trial", password="FictionalSecure617!", contact="")
    account = svc.list_accounts(admin)[0]
    session = await svc.login("expiry-trial", "FictionalSecure617!", "trial-device-12345", "QA")
    with monkeypatch.context() as m:
        m.setattr("octop.infra.company_accounts.service.time.time", lambda: result["expires_at"])
        restarted = CompanyAccounts(svc.services, svc.users)
        with pytest.raises(OctopError) as error:
            restarted.inspect(session["session_token"])
        assert error.value.code == ErrorCode.COMPANY_LICENSE_INACTIVE
        restarted.update(
            admin,
            account["account_id"],
            name=account["name"],
            contact="",
            enabled=True,
            expires_at=result["expires_at"] + 86400,
            activate=True,
        )
        assert (
            restarted.inspect(session["session_token"])["expires_at"]
            == result["expires_at"] + 86400
        )


async def test_operator_activates_registered_username_without_customer_details(authority):
    svc, admin, server = authority
    await svc.register(username="self-registered", password="FictionalSecure617!")
    account = svc.list_accounts(admin)[0]
    owner = svc.users.get_by_id(account["members"][0]["user_id"])
    expires_at = int(time.time()) + 365 * 86400
    payload = {"expires_at": expires_at, "enabled": True, "activate": True}
    headers = {
        "Authorization": "Bearer "
        + sign_token(b"a" * 32, sub=admin.id, uname=admin.username, role=admin.role)
    }
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(server)), base_url="http://qa"
    ) as client:
        response = await client.patch(
            f"/api/company-accounts/{account['account_id']}", json=payload, headers=headers
        )
        assert response.status_code == 204, response.text
        updated = svc.list_accounts(admin)[0]
        assert updated["name"] == "self-registered"
        assert updated["contact"] == ""
        assert updated["license_type"] == "licensed"
        assert updated["expires_at"] == expires_at
        assert updated["members"] == account["members"]
        assert len(svc.users.list()) == 2
        login = await client.post(
            "/api/auth/login",
            json={
                "username": owner.username,
                "password": "FictionalSecure617!",
                "device_id": "qa-approval-device-12345",
                "device_name": "QA approval",
            },
        )
        assert login.status_code == 403, login.text
        assert login.json()["error"]["code"] == "COMPANY_OPERATOR_REQUIRED"
        headers["Authorization"] = "Bearer " + sign_token(
            b"a" * 32, sub=owner.id, uname=owner.username, role=owner.role
        )
        denied = await client.patch(
            f"/api/company-accounts/{account['account_id']}", json=payload, headers=headers
        )
        assert denied.status_code == 403


async def test_entitlement_only_update_preserves_existing_customer_metadata(authority):
    svc, admin, server = authority
    account = await provision(svc, admin)
    svc.update(admin, account["account_id"], expires_at=account["expires_at"], enabled=False)
    updated = svc.list_accounts(admin)[0]
    assert updated["name"] == account["name"]
    assert updated["contact"] == account["contact"]
    assert not updated["active"]


async def test_public_registration_is_rate_limited_and_local_mode_stays_closed(authority):
    svc, admin, server = authority
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(server)), base_url="http://qa"
    ) as c:
        # Invalid passwords still consume the source's budget before expensive hashing.
        for n in range(10):
            r = await c.post(
                "/api/auth/register",
                json={
                    "username": f"invalid-{n}",
                    "password": "abcdefgh",
                    "phone": "13800138000",
                    "challenge_id": "missing",
                    "sms_code": "000000",
                },
            )
            assert r.status_code == 400
        r = await c.post(
            "/api/auth/register",
            json={
                "username": "blocked",
                "password": "FictionalSecure617!",
                "phone": "13800138000",
                "challenge_id": "missing",
                "sms_code": "000000",
            },
        )
        assert r.status_code == 429
        assert r.json()["error"]["code"] == "COMPANY_REGISTRATION_LIMIT"
    server.services = SharedServices(svc.services.paths, OctopConfig(), svc.services.repos)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(server)), base_url="http://qa"
    ) as c:
        assert (
            await c.post(
                "/api/auth/register",
                json={
                    "username": "local",
                    "password": "FictionalSecure617!",
                    "phone": "13800138000",
                    "challenge_id": "missing",
                    "sms_code": "000000",
                },
            )
        ).status_code == 404


async def test_blank_client_registers_remotely_checks_captcha_and_then_logs_in(
    authority, tmp_path, monkeypatch
):
    svc, admin, server = authority
    ready_registration(svc)
    from octop.infra.company_accounts import registration

    async def captcha(effective, token, source):
        if token != "qa-only-valid-token":
            raise OctopError(ErrorCode.CAPTCHA_REQUIRED, "captcha missing")

    monkeypatch.setattr(registration, "ensure_captcha", captcha)
    paths = PathLayout(tmp_path / "blank-client")
    db = SqlitePool(paths.db)
    run_migrations(db)
    services = SharedServices(
        paths,
        OctopConfig(company_auth_mode="client", company_auth_url="http://127.0.0.1:8094"),
        RepoBundle.from_pool(db),
    )
    services.secret_repo.get_or_create("jwt", lambda: b"b" * 32)
    services.company_client.transport = httpx.ASGITransport(app_for(server))
    users = UserManager(services)
    local = SimpleNamespace(
        services=services, user_manager=users, _started=True, database_bound=True, app_runtime=None
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app_for(local)), base_url="http://client"
        ) as c:
            cfg = await c.get("/api/auth/registration")
            assert cfg.status_code == 200 and cfg.json()["trial_hours"] == 24
            draft = {"username": "client-trial", "password": "FictionalSecure617!"}
            r = await c.post("/api/auth/phone-code", json={"phone": "13800138000"})
            assert r.status_code == 400 and r.json()["error"]["code"] == "CAPTCHA_REQUIRED"
            assert not svc.list_accounts(admin) and users.count() == 0
            sent = await c.post(
                "/api/auth/phone-code",
                json={"phone": "13800138000", "captcha_token": "qa-only-valid-token"},
            )
            assert sent.status_code == 200, sent.text
            verified = {
                **draft,
                "phone": "13800138000",
                "challenge_id": sent.json()["challenge_id"],
                "sms_code": "123456",
            }
            r = await c.post("/api/auth/register", json=verified)
            assert r.status_code == 201, r.text
            assert users.count() == 1  # verified registration bootstraps this client session
            assert r.json()["login"]["access_token"]
            registration_headers = {"Authorization": "Bearer " + r.json()["login"]["access_token"]}
            assert (await c.get("/api/auth/me", headers=registration_headers)).status_code == 200
            duplicate = await c.post("/api/auth/register", json=verified)
            assert duplicate.status_code == 400
            assert duplicate.json()["error"]["code"] == "COMPANY_PHONE_CODE_INVALID"
            # Registration remains successful if the subsequent local preparation fails.
            import octop.api.routers.auth as auth_routes

            async def fail_preparation(*args):
                raise OctopError(ErrorCode.COMPANY_CONTENT_STORAGE, "QA unavailable")

            with monkeypatch.context() as patch:
                patch.setattr(auth_routes, "_company_login", fail_preparation)
                later = await c.post(
                    "/api/auth/phone-code",
                    json={"phone": "13900139000", "captcha_token": "qa-only-valid-token"},
                )
                retry = await c.post(
                    "/api/auth/register",
                    json={
                        **draft,
                        "username": "retry-preparation",
                        "phone": "13900139000",
                        "sms_code": "123456",
                        "challenge_id": later.json()["challenge_id"],
                    },
                )
                assert retry.status_code == 201, retry.text
                assert retry.json()["login"] is None
                assert retry.json()["login_error"] == "COMPANY_CONTENT_STORAGE"
            assert any(a["name"] == "retry-preparation" for a in svc.list_accounts(admin))
            logged_in = await c.post("/api/auth/login", json=draft)
            assert logged_in.status_code == 200, logged_in.text
            headers = {"Authorization": "Bearer " + logged_in.json()["access_token"]}
            assert (await c.get("/api/auth/me", headers=headers)).status_code == 200
    finally:
        db.close()


async def test_v23_upgrade_preserves_existing_paid_entitlement_and_session(authority):
    svc, admin, server = authority
    account = await provision(svc, admin)
    session = await svc.login("fiction-owner", "FictionalSecure617!", "trial-device-12345", "QA")
    with svc.services.db.connect() as c:
        c.execute("ALTER TABLE company_accounts DROP COLUMN trial_expires_at")
        c.execute("ALTER TABLE company_accounts DROP COLUMN activated_at")
        c.execute("UPDATE _schema_version SET version=23")
    run_migrations(svc.services.db)
    run_migrations(svc.services.db)
    restored = svc.list_accounts(admin)[0]
    assert restored["account_id"] == account["account_id"]
    assert restored["expires_at"] == account["expires_at"]
    assert restored["license_type"] == "licensed"
    assert svc.inspect(session["session_token"])["expires_at"] == account["expires_at"]


def app_for(server):
    app = FastAPI()
    app.state.octop_server = server
    app.include_router(router, prefix="/api")
    app.include_router(company_models_router, prefix="/api")
    app.include_router(auth_router, prefix="/api/auth")
    app.include_router(setup_router, prefix="/api")
    app.dependency_overrides[get_server] = lambda: server

    @app.exception_handler(OctopError)
    async def err(request, exc):
        return JSONResponse(exc.to_envelope(), status_code=exc.status)

    @app.get("/api/probe")
    async def probe(user=Depends(current_user)):  # noqa: B008
        return {"user": user.id}

    jwt_gate(app, server)
    setup_gate(app, server)
    return app


async def test_members_can_exceed_four_and_reenable_without_seat_collision(authority):
    svc, admin, server = authority
    account = await provision(svc, admin)
    aid = account["account_id"]
    for n in range(2):
        await provision(svc, admin, f"member-{n}", aid)
    result = await asyncio.gather(
        provision(svc, admin, "contender-a", aid),
        provision(svc, admin, "contender-b", aid),
        return_exceptions=True,
    )
    assert all(isinstance(r, dict) for r in result)
    assert len(svc.repo.members(aid)) == 5
    assert len(svc.services.user_repo.list()) == 6
    member = next(m for m in svc.repo.members(aid) if m["kind"] == "member")
    svc.set_member_enabled(admin, aid, member["member_id"], False)
    await provision(svc, admin, "replacement", aid)
    svc.set_member_enabled(admin, aid, member["member_id"], True)
    members = svc.repo.members(aid)
    assert len(members) == 6
    assert len({m["seat"] for m in members}) == 6
    assert all(m["enabled"] for m in members)


async def test_company_models_encrypt_mother_key_and_issue_only_temporary_token(authority):
    svc, admin, server = authority
    account = await provision(svc, admin)
    models = CompanyModels(svc)
    models.add_key(
        admin,
        key_id="fiction-key",
        workspace="ws-fiction",
        region="cn-beijing",
        description="Fictional customer",
        api_key="sk-fiction-private",
    )
    models.prepare_account(account["account_id"])
    bound = models.repo.bound_key(account["account_id"])
    assert "sk-fiction-private" not in bound["encrypted_key"]
    assert "encrypted_key" not in models.keys(admin)[0]
    models.repo.publish(
        "v1",
        '{"version":"v1","default_model":"fiction-model","models":[{"id":"fiction-model","name":"Fiction"}]}',
        validated_at=int(time.time()),
    )
    login = await svc.login(
        username="fiction-owner",
        password="FictionalSecure617!",
        device_id="fiction-device-12345",
        device_name="QA",
    )

    def handle(request):
        assert request.headers["Authorization"] == "Bearer sk-fiction-private"
        return httpx.Response(
            200, json={"token": "st-fiction-temporary", "expires_at": int(time.time()) + 60}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        result = await models.credentials(login["session_token"], client=client)
    assert result["api_key"] == "st-fiction-temporary"
    assert "sk-fiction-private" not in repr(result)
    assert result["usage_scope"] == "local_device"
    assert result["catalog"]["default_model"] == "fiction-model"
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: pytest.fail("disabled key contacted upstream"))
    ) as client:
        await models.set_key_enabled(admin, "fiction-key", False, client=client)
        with pytest.raises(OctopError) as exc:
            await models.credentials(login["session_token"], client=client)
    assert exc.value.code == ErrorCode.COMPANY_MODEL_UNAVAILABLE


async def test_company_model_operator_boundary(authority):
    svc, admin, server = authority
    account = await provision(svc, admin)
    owner = svc.users.get_by_id(account["members"][0]["user_id"])
    with pytest.raises(OctopError) as exc:
        CompanyModels(svc).keys(owner)
    assert exc.value.code == ErrorCode.COMPANY_OPERATOR_REQUIRED


async def test_grant_clock_is_fixed_at_registration_and_purchase_before_first_model_use(authority):
    svc, admin, server = authority
    await svc.register(username="grant-clock", password="FictionalSecure617!")
    account = next(a for a in svc.list_accounts(admin) if a["name"] == "grant-clock")
    account_id = account["account_id"]
    models = CompanyModels(svc)
    trial = models.repo.grant(account_id)
    assert trial["phase"] == "trial"
    assert trial["token_allowance"] == 1000000
    assert trial["expires_at"] == account["trial_expires_at"]
    assert models.repo.bound_key(account_id) is None
    first_expiry = int(time.time()) + 86400 * 365
    svc.update(admin, account_id, expires_at=first_expiry, enabled=True, activate=True)
    paid = models.repo.grant(account_id)
    activated_at = svc.repo.account(account_id)["activated_at"]
    assert paid["phase"] == "paid"
    assert paid["token_allowance"] == 5000000
    assert paid["expires_at"] == first_expiry
    models.repo.update_grant(account_id, enabled=False, token_allowance=1)
    paid_after_manual_change = models.repo.grant(account_id)
    svc.update(
        admin, account_id, expires_at=first_expiry + 86400 * 365, enabled=True, activate=True
    )
    assert svc.repo.account(account_id)["activated_at"] == activated_at
    assert models.repo.grant(account_id) == paid_after_manual_change
    models.add_key(
        admin,
        key_id="grant-clock-key",
        workspace="ws-fiction",
        region="cn-beijing",
        description="QA",
        api_key="sk-fiction",
    )
    models.prepare_account(account_id)
    assert models.repo.grant(account_id) == paid_after_manual_change


async def test_operator_created_paid_account_gets_one_grant_and_members_do_not_get_more(authority):
    svc, admin, server = authority
    account = await provision(svc, admin)
    repo = svc.services.company_model_repo
    first = repo.grant(account["account_id"])
    assert first["phase"] == "paid"
    assert first["expires_at"] == account["expires_at"]
    assert first["token_allowance"] == 5000000
    await provision(svc, admin, "another-member", account["account_id"])
    assert repo.grant(account["account_id"]) == first


async def test_duplicate_registration_rolls_back_grant_and_account_together(authority):
    svc, admin, server = authority
    await svc.register(username="one-trial", password="FictionalSecure617!")
    with pytest.raises(OctopError):
        await svc.register(username="one-trial", password="FictionalSecure617!")
    with svc.services.db.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM company_accounts").fetchone()[0] == 1
        assert c.execute("SELECT COUNT(*) FROM company_model_grants").fetchone()[0] == 1


async def test_key_reenable_requires_access_to_current_catalog(authority):
    svc, admin, server = authority
    models = CompanyModels(svc)
    models.add_key(
        admin,
        key_id="disabled-key",
        workspace="ws-fiction",
        region="cn-beijing",
        description="QA",
        api_key="sk-fiction",
    )
    models.repo.set_key_enabled("disabled-key", False)
    catalog = CompanyCatalog(
        version="new", default_model="new-model", models=[{"id": "new-model", "name": "New"}]
    )
    models.repo.publish("new", catalog.model_dump_json(), validated_at=1)
    allowed = False
    checked = []

    def handle(request):
        if request.url.path.endswith("/tokens"):
            return httpx.Response(
                200, json={"token": "st-fiction", "expires_at": int(time.time()) + 300}
            )
        checked.append(request)
        if not allowed:
            return httpx.Response(403, json={"error": "access denied"})
        return completion(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(OctopError) as failed:
            await models.set_key_enabled(admin, "disabled-key", True, client=client)
        assert failed.value.code == ErrorCode.COMPANY_MODEL_UNAVAILABLE
        assert models.repo.key("disabled-key")["enabled"] == 0
        allowed = True
        await models.set_key_enabled(admin, "disabled-key", True, client=client)
        assert models.repo.key("disabled-key")["enabled"] == 1
        with pytest.raises(OctopError) as missing:
            await models.set_key_enabled(admin, "unknown", True, client=client)
        assert missing.value.code == ErrorCode.NOT_FOUND
    assert len(checked) == 4
    assert all(b'"model":"new-model"' in request.content for request in checked)


async def test_model_catalog_publication_checks_each_key_and_keeps_previous_on_failure(authority):
    svc, admin, server = authority
    models = CompanyModels(svc)
    for key in ("first", "second"):
        models.add_key(
            admin,
            key_id=key,
            workspace="ws-fiction",
            region="cn-beijing",
            description="QA",
            api_key="sk-" + key,
        )
    previous = CompanyCatalog(
        version="v1", default_model="old", models=[{"id": "old", "name": "Old"}]
    )
    models.repo.publish("v1", previous.model_dump_json(), validated_at=1)
    candidate = CompanyCatalog(
        version="v2", default_model="new", models=[{"id": "new", "name": "New"}]
    )
    checked = []

    def reject_second(request):
        auth = request.headers["Authorization"]
        if request.url.path.endswith("/tokens"):
            return httpx.Response(
                200,
                json={
                    "token": "st-" + auth.removeprefix("Bearer sk-"),
                    "expires_at": int(time.time()) + 300,
                },
            )
        checked.append(auth)
        if auth == "Bearer st-second":
            return httpx.Response(403, json={"error": "sk-private-should-not-leak"})
        return completion(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(reject_second)) as client:
        with pytest.raises(OctopError) as captured:
            await models.publish_catalog(admin, candidate, client=client)
    assert checked == ["Bearer st-first"] * 3 + ["Bearer st-second"]
    assert "sk-private" not in str(captured.value)
    assert models.catalog().version == "v1"


async def test_company_model_configuration_api_uses_device_session_and_no_secrets(authority):
    svc, admin, server = authority
    account = await provision(svc, admin)
    models = CompanyModels(svc)
    models.add_key(
        admin,
        key_id="fake",
        workspace="ws-fiction",
        region="cn-beijing",
        description="QA",
        api_key="sk-private-model",
    )
    catalog = CompanyCatalog(
        version="v1", default_model="one", models=[{"id": "one", "name": "One"}]
    )
    models.repo.publish("v1", catalog.model_dump_json(), validated_at=1)
    login = await svc.login("fiction-owner", "FictionalSecure617!", "device-model-12345", "QA")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(server)), base_url="http://qa"
    ) as client:
        assert (await client.post("/api/company-auth/models")).status_code == 401
        response = await client.post(
            "/api/company-auth/models",
            headers={"Authorization": "Bearer " + login["session_token"]},
        )
        assert response.status_code == 200, response.text
        assert response.headers["Cache-Control"] == "no-store"
        assert response.json()["catalog"]["version"] == "v1"
        assert "api_key" not in response.json()
        assert "sk-private" not in response.text
        assert models.repo.bound_key(account["account_id"])["key_id"] == "fake"
        assert (
            await client.get(
                "/api/company-models", headers={"Authorization": "Bearer " + login["session_token"]}
            )
        ).status_code == 401
        svc.logout(login["session_token"])
        assert (
            await client.post(
                "/api/company-auth/models",
                headers={"Authorization": "Bearer " + login["session_token"]},
            )
        ).status_code == 401


async def test_owner_cannot_manage_other_company_or_change_license(authority):
    svc, admin, server = authority
    a = await provision(svc, admin)
    b = await provision(svc, admin, "other-owner")
    owner = svc.users.get_by_id(a["members"][0]["user_id"])
    assert [x["account_id"] for x in svc.list_accounts(owner)] == [a["account_id"]]
    for action in (
        lambda: svc.sessions(owner, b["account_id"]),
        lambda: svc.update(
            owner,
            a["account_id"],
            name="changed",
            contact="",
            expires_at=int(time.time()) + 9999,
            enabled=True,
        ),
    ):
        with pytest.raises(OctopError) as err:
            action()
        assert err.value.code == ErrorCode.FORBIDDEN
    await provision(svc, owner, "owned-member", a["account_id"])
    member = svc.users.get_by_id(svc.services.user_repo.get_by_username("owned-member").id)
    with pytest.raises(OctopError):
        await provision(svc, member, "bad-member", a["account_id"])


async def test_license_expiry_disable_password_reset_and_device_revocation(authority):
    svc, admin, server = authority
    a = await provision(svc, admin)
    result = await svc.login(
        "fiction-owner", "FictionalSecure617!", "fictional-device-123", "QA device"
    )
    token = result["session_token"]
    aid = a["account_id"]
    assert svc.inspect(token)["account_id"] == aid
    svc.update(admin, aid, name=a["name"], contact="", expires_at=1, enabled=True)
    with pytest.raises(OctopError) as err:
        svc.inspect(token)
    assert err.value.code == ErrorCode.COMPANY_LICENSE_INACTIVE
    svc.update(
        admin, aid, name=a["name"], contact="", expires_at=int(time.time()) + 9000, enabled=True
    )
    assert svc.inspect(token)
    svc.revoke(admin, aid, result["session_id"])
    with pytest.raises(OctopError):
        svc.inspect(token)
    again = await svc.login(
        "fiction-owner", "FictionalSecure617!", "fictional-device-123", "QA device"
    )
    await svc.users.reset_password("fiction-owner", "NewFictional842!")
    with pytest.raises(OctopError):
        svc.inspect(again["session_token"])
    new = await svc.login("fiction-owner", "NewFictional842!", "fictional-device-123", "QA device")
    svc.update(
        admin, aid, name=a["name"], contact="", expires_at=int(time.time()) + 9000, enabled=False
    )
    with pytest.raises(OctopError):
        svc.inspect(new["session_token"])


@pytest.mark.parametrize("member", [False, True])
async def test_client_fresh_login_boot_online_check_and_rejects_local_bypass(
    authority, tmp_path, member
):
    svc, admin, server = authority
    a = await provision(svc, admin)
    username = "fiction-member" if member else "fiction-owner"
    if member:
        await provision(svc, admin, username, a["account_id"])
    paths = PathLayout(tmp_path / "client")
    db = SqlitePool(paths.db)
    run_migrations(db)
    services = SharedServices(
        paths,
        OctopConfig(company_auth_mode="client", company_auth_url="http://127.0.0.1:8094"),
        RepoBundle.from_pool(db),
    )
    services.secret_repo.get_or_create("jwt", lambda: b"b" * 32)
    users = UserManager(services)
    remote = services.company_client
    remote.transport = httpx.ASGITransport(app_for(server))
    local = SimpleNamespace(
        services=services,
        user_manager=users,
        _started=True,
        database_bound=True,
        app_runtime=None,
    )
    app = app_for(local)
    app.include_router(provider_admin_router, prefix="/api/admin/providers")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://client"
    ) as http:
        status = await http.get("/api/setup/status")
        assert not status.json()["setup_required"]
        response = await http.post(
            "/api/auth/login", json={"username": username, "password": "FictionalSecure617!"}
        )
        assert response.status_code == 200, response.text
        token = response.json()["access_token"]
        assert "session_token" not in response.text
        assert (
            await http.get("/api/auth/me", headers={"Authorization": "Bearer " + token})
        ).status_code == 200
        uid = response.json()["user"]["id"]
        local_user = users.get_by_id(uid)
        assert local_user is not None
        assert user_has_permission(local_user, "providers")
        assert user_has_permission(local_user, "ollama_models")
        assert user_has_permission(local_user, "onnx_models")
        if member:
            assert not local_user.is_admin
            assert not user_has_permission(local_user, "users")
        configured = await http.post(
            "/api/admin/providers",
            headers={"Authorization": "Bearer " + token},
            json={
                "name": "fictional-byok",
                "kind": "openai",
                "base_url": "https://fictional.invalid/v1",
                "api_key": "fictional-test-key",
            },
        )
        assert configured.status_code == 201, configured.text
        bypass = sign_token(b"b" * 32, sub=uid, uname="local", role="admin")
        with pytest.raises(OctopError):
            resolve_user_from_token(local, bypass)
        # A restarted client has no online proof, even with its DB and local JWT intact.
        remote.checked.clear()

        async def offline(request):
            raise httpx.ConnectError("offline")

        remote.transport = httpx.MockTransport(offline)
        unavailable = await http.get("/api/auth/me", headers={"Authorization": "Bearer " + token})
        assert unavailable.status_code == 503
        remote.transport = httpx.ASGITransport(app_for(server))
        svc.update(
            admin,
            a["account_id"],
            name=a["name"],
            contact="",
            expires_at=int(time.time()) + 9999,
            enabled=False,
        )
        denied = await http.get("/api/auth/me", headers={"Authorization": "Bearer " + token})
        assert denied.status_code in {401, 403}
    db.close()


def test_client_url_is_pinned_and_https_except_loopback():
    with pytest.raises(ValueError):
        OctopConfig(company_auth_mode="client", company_auth_url="http://company.example")
    with pytest.raises(ValueError):
        OctopConfig(
            company_auth_mode="client", company_auth_url="https://u:password@company.example"
        )
    assert OctopConfig(company_auth_mode="local").company_auth_mode == "local"


async def test_web_console_is_operator_only_but_client_sessions_still_work(authority):
    svc, admin, server = authority
    account = await provision(svc, admin)
    await provision(svc, admin, "fiction-member", account["account_id"])
    unrelated = await svc.users.create(
        username="unrelated-user", password="FictionalSecure617!", role="user"
    )
    session = await svc.login(
        "fiction-owner", "FictionalSecure617!", "fictional-client-device", "QA client"
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(server)), base_url="http://authority"
    ) as http:
        for username in ("fiction-owner", "fiction-member", unrelated.username):
            denied = await http.post(
                "/api/auth/login",
                json={
                    "username": username,
                    "password": "FictionalSecure617!",
                    "device_id": "fictional-portal-device",
                },
            )
            assert denied.status_code == 403, denied.text
            assert denied.json()["error"]["code"] == "COMPANY_OPERATOR_REQUIRED"
            assert "access_token" not in denied.json()
            # Old portal tokens and misleading JWT role claims grant no web access.
            user = svc.services.user_repo.get_by_username(username)
            token = sign_token(
                b"a" * 32,
                sub=user.id,
                uname=username,
                role="admin",
                company_session=session["session_id"],
            )
            headers = {"Authorization": "Bearer " + token}
            for path in ("/api/auth/me", "/api/company-accounts", "/api/probe"):
                blocked = await http.get(path, headers=headers)
                assert blocked.status_code == 403, blocked.text
                assert blocked.json()["error"]["code"] == "COMPANY_OPERATOR_REQUIRED"
        login = await http.post(
            "/api/auth/login",
            json={"username": admin.username, "password": "FictionalSecure617!"},
        )
        assert login.status_code == 200, login.text
        headers = {"Authorization": "Bearer " + login.json()["access_token"]}
        assert (await http.get("/api/auth/me", headers=headers)).json()["role"] == "admin"
        assert (await http.get("/api/company-accounts", headers=headers)).status_code == 200
        client_headers = {"Authorization": "Bearer " + session["session_token"]}
        assert (
            await http.post("/api/company-auth/inspect", headers=client_headers)
        ).status_code == 200
        svc.revoke(admin, account["account_id"], session["session_id"])
        assert (
            await http.post("/api/company-auth/inspect", headers=client_headers)
        ).status_code == 401


async def test_device_rotation_and_password_reset_scope(authority):
    svc, admin, server = authority
    a = await provision(svc, admin)
    b = await provision(svc, admin, "other-owner")
    owner = svc.users.get_by_id(a["members"][0]["user_id"])
    first = await svc.login("fiction-owner", "FictionalSecure617!", "same-device-123456", "QA")
    second = await svc.login("fiction-owner", "FictionalSecure617!", "same-device-123456", "QA")
    assert second["expires_at"] == a["expires_at"]
    assert second["session_expires_at"] > a["expires_at"]
    with pytest.raises(OctopError):
        svc.inspect(first["session_token"])
    with pytest.raises(OctopError) as err:
        await svc.reset_password(
            owner, b["account_id"], b["members"][0]["member_id"], "Changed842!"
        )
    assert err.value.code == ErrorCode.FORBIDDEN
    await svc.reset_password(admin, a["account_id"], a["members"][0]["member_id"], "Changed842!")
    with pytest.raises(OctopError):
        svc.inspect(second["session_token"])
    with pytest.raises(ValueError, match="full-user restore"):
        remap_ownership_to_user(svc.services.db, admin.id)


async def test_authority_production_factory_exposes_no_business_endpoints(authority):
    from octop.api.app import build_app

    svc, admin, server = authority
    server.app_runtime = None
    app = build_app(server)
    paths = set(app.openapi()["paths"])
    assert "/api/company-accounts" in paths
    assert "/api/setup/status" in paths
    assert "/api/settings/timezone" in paths
    assert "/api/auth/login" in paths
    for prefix in ("/api/providers", "/api/uploads", "/api/customers", "/api/agents", "/api/chat"):
        assert not any(path.startswith(prefix) for path in paths)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://authority"
    ) as http:
        health = await http.get("/api/health")
        assert health.json()["company_auth_mode"] == "authority"
        assert "company_auth_url" not in health.json()


async def test_authority_backup_preserves_members_but_never_revives_device_sessions(
    authority, tmp_path
):
    from octop.config import DatabaseConfig
    from octop.infra.backup.system_archive import create_system_backup, restore_system_backup

    svc, admin, server = authority
    a = await provision(svc, admin)
    login = await svc.login("fiction-owner", "FictionalSecure617!", "backup-device-1234", "QA")
    archive = tmp_path / "authority.tar.gz"
    create_system_backup(
        paths=svc.services.paths,
        agent_rows=[],
        pool=svc.services.db,
        db_config=DatabaseConfig(),
        dest=archive,
        include_config=False,
    )
    svc.revoke(admin, a["account_id"], login["session_id"])
    with pytest.raises(OctopError, match="full-user restore"):
        restore_system_backup(
            paths=svc.services.paths,
            pool=svc.services.db,
            db_config=DatabaseConfig(),
            source=archive,
            restore_config=False,
            preserve_users=True,
        )
    # Preflight refusal left the current revoked session untouched.
    with pytest.raises(OctopError):
        svc.inspect(login["session_token"])
    restore_system_backup(
        paths=svc.services.paths,
        pool=svc.services.db,
        db_config=DatabaseConfig(),
        source=archive,
        restore_config=False,
        preserve_users=False,
    )
    assert len(svc.repo.members(a["account_id"])) == 1
    with pytest.raises(OctopError):
        svc.inspect(login["session_token"])


async def test_phone_claim_rolls_back_on_username_collision_then_is_single_use(authority):
    from octop.infra.company_accounts.registration import register_trial

    svc, admin, _ = authority
    await provision(svc, admin, username="taken-name")
    draft = phone_draft(svc)
    with pytest.raises(OctopError) as error:
        await register_trial(
            svc.services,
            svc.users,
            source="qa",
            username="taken-name",
            password="FictionalSecure617!",
            **draft,
        )
    assert error.value.code == ErrorCode.USERNAME_TAKEN
    # The failed transaction must restore both the code and the phone's trial claim.
    await register_trial(
        svc.services,
        svc.users,
        source="qa",
        username="corrected-name",
        password="FictionalSecure617!",
        **draft,
    )
    with pytest.raises(OctopError) as error:
        await register_trial(
            svc.services,
            svc.users,
            source="qa",
            username="replay-name",
            password="FictionalSecure617!",
            **draft,
        )
    assert error.value.code == ErrorCode.COMPANY_PHONE_CODE_INVALID
    with svc.services.db.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM company_phone_trials").fetchone()[0] == 1
        assert (
            c.execute("SELECT COUNT(*) FROM company_model_grants WHERE phase='trial'").fetchone()[0]
            == 1
        )


async def test_new_code_cannot_regrant_trial_to_claimed_phone(authority):
    from octop.infra.company_accounts.registration import register_trial

    svc, _, _ = authority
    draft = phone_draft(svc)
    await register_trial(
        svc.services,
        svc.users,
        source="qa",
        username="first-phone-owner",
        password="FictionalSecure617!",
        **draft,
    )
    with svc.services.db.transaction() as c:
        c.execute("UPDATE company_phone_codes SET created_at=created_at-61")
    newer = phone_draft(svc)
    with pytest.raises(OctopError) as error:
        await register_trial(
            svc.services,
            svc.users,
            source="qa",
            username="second-phone-owner",
            password="FictionalSecure617!",
            **newer,
        )
    assert error.value.code == ErrorCode.COMPANY_PHONE_TRIAL_USED


async def test_phone_code_attempt_limit_expiry_and_phone_binding(authority):
    from octop.infra.company_accounts.phone_verification import PhoneVerification

    svc, _, _ = authority
    draft = phone_draft(svc)
    verification = PhoneVerification(svc.services)
    with pytest.raises(OctopError):
        verification.verify("13900139000", draft["challenge_id"], "123456")
    for _ in range(5):
        with pytest.raises(OctopError):
            verification.verify(draft["phone"], draft["challenge_id"], "654321")
    with pytest.raises(OctopError):
        verification.verify(draft["phone"], draft["challenge_id"], "123456")
    other = phone_draft(svc, "13900139000")
    with svc.services.db.transaction() as c:
        c.execute(
            "UPDATE company_phone_codes SET expires_at=0 WHERE challenge_id=?",
            (other["challenge_id"],),
        )
    with pytest.raises(OctopError):
        verification.verify(other["phone"], other["challenge_id"], "123456")


async def test_sms_failure_keeps_rate_limit_without_usable_code(authority, monkeypatch):
    from octop.infra.company_accounts import phone_verification
    from octop.infra.company_accounts.sms import SmsError

    svc, _, server = authority

    async def fail(*args, **kwargs):
        raise SmsError("fictional provider error")

    monkeypatch.setattr(phone_verification, "send_code", fail)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(server)), base_url="http://qa"
    ) as client:
        response = await client.post("/api/auth/phone-code", json={"phone": "13800138000"})
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "COMPANY_SMS_UNAVAILABLE"
        again = await client.post("/api/auth/phone-code", json={"phone": "13800138000"})
        assert again.status_code == 429
    with svc.services.db.connect() as c:
        row = dict(c.execute("SELECT * FROM company_phone_codes").fetchone())
    assert row["expires_at"] == 0
    assert "13800138000" not in str(row) and "123456" not in str(row)


async def test_concurrent_phone_registrations_create_only_one_grant(authority):
    from octop.infra.company_accounts.registration import register_trial

    svc, _, _ = authority
    draft = phone_draft(svc)
    results = await asyncio.gather(
        *[
            register_trial(
                svc.services,
                svc.users,
                source="qa",
                username=f"parallel-{n}",
                password="FictionalSecure617!",
                **draft,
            )
            for n in range(2)
        ],
        return_exceptions=True,
    )
    assert sum(isinstance(result, dict) for result in results) == 1
    assert sum(isinstance(result, OctopError) for result in results) == 1
    with svc.services.db.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM company_phone_trials").fetchone()[0] == 1
        assert c.execute("SELECT COUNT(*) FROM company_model_grants").fetchone()[0] == 1


async def test_customer_owner_manages_cloud_members_from_client(authority, tmp_path):
    svc, admin, server = authority
    account = await provision(svc, admin)
    outsider = await provision(svc, admin, username="unrelated-owner")
    paths = PathLayout(tmp_path / "member-client")
    db = SqlitePool(paths.db)
    run_migrations(db)
    services = SharedServices(
        paths,
        OctopConfig(company_auth_mode="client", company_auth_url="http://127.0.0.1:8094"),
        RepoBundle.from_pool(db),
    )
    services.secret_repo.get_or_create("jwt", lambda: b"q" * 32)
    services.company_client.transport = httpx.ASGITransport(app_for(server))
    users = UserManager(services)
    local = SimpleNamespace(
        services=services, user_manager=users, _started=True, database_bound=True, app_runtime=None
    )
    from octop.api.routers.users import router as users_router

    client_app = app_for(local)
    client_app.include_router(users_router, prefix="/api/users")
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(client_app), base_url="http://client"
        ) as client:
            login = await client.post(
                "/api/auth/login",
                json={"username": "fiction-owner", "password": "FictionalSecure617!"},
            )
            assert login.status_code == 200, login.text
            headers = {"Authorization": "Bearer " + login.json()["access_token"]}
            local_create = await client.post(
                "/api/users",
                headers=headers,
                json={"username": "orphan-local", "password": "FictionalSecure617!"},
            )
            assert local_create.status_code == 403
            listed = await client.get("/api/company-members", headers=headers)
            assert listed.status_code == 200, listed.text
            assert listed.json()["account_id"] == account["account_id"]
            # Owner plus four members exceeds the obsolete four-person ceiling.
            for n in range(4):
                created = await client.post(
                    "/api/company-members",
                    headers=headers,
                    json={
                        "username": f"cloud-member-{n}",
                        "password": "FictionalSecure617!",
                        "display_name": "QA",
                    },
                )
                assert created.status_code == 200, created.text
            assert len(created.json()["members"]) == 5
            assert (
                users.count() == 1
            )  # creating cloud identities does not create local business users
            member = next(m for m in created.json()["members"] if m["username"] == "cloud-member-0")
            remote = await svc.login(
                "cloud-member-0",
                "FictionalSecure617!",
                "another-computer-12345",
                "QA second computer",
            )
            assert remote["account_id"] == account["account_id"]
            assert remote["expires_at"] == account["expires_at"]
            # No extra grant or key is created for any member.
            with svc.services.db.connect() as c:
                assert (
                    c.execute(
                        "SELECT COUNT(*) FROM company_model_grants WHERE account_id=?",
                        (account["account_id"],),
                    ).fetchone()[0]
                    == 1
                )
            attempted = await client.patch(
                "/api/company-members",
                headers=headers,
                json={"member_id": outsider["members"][0]["member_id"], "enabled": False},
            )
            assert attempted.status_code == 404
            injected = await client.post(
                "/api/company-members",
                headers=headers,
                json={
                    "username": "injected",
                    "password": "FictionalSecure617!",
                    "account_id": outsider["account_id"],
                },
            )
            assert injected.status_code == 422
            disabled = await client.patch(
                "/api/company-members",
                headers=headers,
                json={"member_id": member["member_id"], "enabled": False},
            )
            assert disabled.status_code == 204
            with pytest.raises(OctopError):
                svc.inspect(remote["session_token"])
            await client.patch(
                "/api/company-members",
                headers=headers,
                json={"member_id": member["member_id"], "enabled": True},
            )
            reset = await client.post(
                "/api/company-members/password",
                headers=headers,
                json={"member_id": member["member_id"], "new_password": "ReplacementSecure618!"},
            )
            assert reset.status_code == 204
            with pytest.raises(OctopError):
                await svc.login(
                    "cloud-member-0", "FictionalSecure617!", "another-computer-12345", "QA"
                )
            member_login = await client.post(
                "/api/auth/login",
                json={"username": "cloud-member-0", "password": "ReplacementSecure618!"},
            )
            assert member_login.status_code == 200
            denied = await client.get(
                "/api/company-members",
                headers={"Authorization": "Bearer " + member_login.json()["access_token"]},
            )
            assert denied.status_code == 403
    finally:
        db.close()


async def test_registration_waits_for_model_capacity_without_consuming_phone_or_trial(authority):
    from octop.infra.company_accounts.registration import register_trial

    svc, admin, _ = authority
    draft = phone_draft(svc, ready=False)

    async def register():
        return await register_trial(
            svc.services,
            svc.users,
            source="qa",
            username="capacity-owner",
            password="FictionalSecure617!",
            **draft,
        )

    with pytest.raises(OctopError) as error:
        await register()
    assert error.value.code == ErrorCode.COMPANY_REGISTRATION_UNAVAILABLE
    assert not svc.list_accounts(admin)
    with svc.services.db.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM company_phone_trials").fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM company_model_grants").fetchone()[0] == 0
        assert c.execute("SELECT consumed_at FROM company_phone_codes").fetchone()[0] is None
    ready_registration(svc)
    # A published catalog without any enabled free key is still not enough.
    with svc.services.db.transaction() as c:
        c.execute("UPDATE company_model_keys SET enabled=0")
    with pytest.raises(OctopError) as error:
        await register()
    assert error.value.code == ErrorCode.COMPANY_REGISTRATION_UNAVAILABLE
    with svc.services.db.transaction() as c:
        c.execute("UPDATE company_model_keys SET enabled=1 WHERE key_id='qa-registration-0'")
    before = int(time.time())
    result = await register()
    account = svc.list_accounts(admin)[0]
    assert before + 86400 <= result["expires_at"] <= int(time.time()) + 86400
    assert (
        svc.services.company_model_repo.bound_key(account["account_id"])["key_id"]
        == "qa-registration-0"
    )


async def test_two_registrations_cannot_claim_the_last_key(authority):
    from octop.infra.company_accounts.registration import register_trial

    svc, admin, _ = authority
    drafts = [phone_draft(svc), phone_draft(svc, "13900139000")]
    with svc.services.db.transaction() as c:
        c.execute("UPDATE company_model_keys SET enabled=0 WHERE key_id!='qa-registration-0'")
    results = await asyncio.gather(
        *[
            register_trial(
                svc.services,
                svc.users,
                source="qa",
                username=f"last-key-{n}",
                password="FictionalSecure617!",
                **draft,
            )
            for n, draft in enumerate(drafts)
        ],
        return_exceptions=True,
    )
    assert sum(isinstance(r, dict) for r in results) == 1
    rejected = next(r for r in results if isinstance(r, OctopError))
    assert rejected.code == ErrorCode.COMPANY_REGISTRATION_UNAVAILABLE
    assert len(svc.list_accounts(admin)) == 1
    with svc.services.db.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM company_phone_trials").fetchone()[0] == 1
        assert c.execute("SELECT COUNT(*) FROM company_model_grants").fetchone()[0] == 1
