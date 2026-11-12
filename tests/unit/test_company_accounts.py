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
from octop.api.routers.providers import admin_router as provider_admin_router
from octop.api.routers.setup import router as setup_router
from octop.config import OctopConfig
from octop.infra.auth.tokens import sign_token
from octop.infra.backup.snapshot import remap_ownership_to_user
from octop.infra.company_accounts.service import CompanyAccounts
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import RepoBundle, SharedServices
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.manager import UserManager
from octop.infra.users.permissions import user_has_permission
from octop.infra.utils.paths import PathLayout


@pytest.fixture
async def authority(tmp_path):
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
                "/api/auth/register", json={"username": f"invalid-{n}", "password": "abcdefgh"}
            )
            assert r.status_code == 400
        r = await c.post(
            "/api/auth/register", json={"username": "blocked", "password": "FictionalSecure617!"}
        )
        assert r.status_code == 429
        assert r.json()["error"]["code"] == "COMPANY_REGISTRATION_LIMIT"
    server.services = SharedServices(svc.services.paths, OctopConfig(), svc.services.repos)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(server)), base_url="http://qa"
    ) as c:
        assert (
            await c.post(
                "/api/auth/register", json={"username": "local", "password": "FictionalSecure617!"}
            )
        ).status_code == 404


async def test_blank_client_registers_remotely_checks_captcha_and_then_logs_in(
    authority, tmp_path, monkeypatch
):
    svc, admin, server = authority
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
            r = await c.post("/api/auth/register", json=draft)
            assert r.status_code == 400 and r.json()["error"]["code"] == "CAPTCHA_REQUIRED"
            assert not svc.list_accounts(admin) and users.count() == 0
            r = await c.post(
                "/api/auth/register", json={**draft, "captcha_token": "qa-only-valid-token"}
            )
            assert r.status_code == 201
            assert users.count() == 0  # registration alone neither logs in nor seeds private data
            duplicate = await c.post(
                "/api/auth/register", json={**draft, "captcha_token": "qa-only-valid-token"}
            )
            assert (
                duplicate.status_code == 409
                and duplicate.json()["error"]["code"] == "USERNAME_TAKEN"
            )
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


async def test_four_seats_are_atomic_and_disabled_member_releases_only_own_seat(authority):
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
    assert sum(isinstance(r, dict) for r in result) == 1
    assert [r.code for r in result if isinstance(r, OctopError)] == [ErrorCode.COMPANY_SEAT_LIMIT]
    assert len(svc.repo.members(aid)) == 4
    assert len(svc.services.user_repo.list()) == 5  # no orphan on failed fifth seat
    member = next(m for m in svc.repo.members(aid) if m["kind"] == "member")
    svc.set_member_enabled(admin, aid, member["member_id"], False)
    await provision(svc, admin, "replacement", aid)
    with pytest.raises(OctopError, match="four seats"):
        svc.set_member_enabled(admin, aid, member["member_id"], True)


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
