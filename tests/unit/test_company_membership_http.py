from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from octop.config import OctopConfig
from octop.infra.auth.tokens import sign_token
from octop.infra.company_accounts.membership import CompanyMembership
from octop.infra.company_accounts.models import CompanyModels
from octop.infra.company_accounts.phone_verification import PhoneVerification
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import RepoBundle, SharedServices
from octop.infra.errors import OctopError
from octop.infra.users.manager import UserManager
from octop.infra.utils.paths import PathLayout
from tests.unit.test_company_accounts import (  # noqa: F401
    app_for,
    authority,
    provision,
    ready_registration,
)


async def test_expired_member_requests_activation_without_granting_entitlement(authority):  # noqa: F811
    svc, operator, server = authority
    account = await provision(svc, operator)
    owner = svc.users.get("fiction-owner")
    with svc.services.db.transaction() as c:
        c.execute(
            "UPDATE company_accounts SET expires_at=1 WHERE account_id=?", (account["account_id"],)
        )
    login = await svc.login(
        "fiction-owner", "FictionalSecure617!", "activation-device-123", "QA", membership_protocol=1
    )
    headers = {"Authorization": f"Bearer {login['session_token']}"}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_for(server)), base_url="http://test"
    ) as client:
        first = await client.post(
            "/api/company-auth/membership", headers=headers, json={"action": "request-activation"}
        )
        assert first.status_code == 200, first.text
        second = await client.post(
            "/api/company-auth/membership", headers=headers, json={"action": "request-activation"}
        )
        assert second.json() == first.json()
        invalid = await client.post(
            "/api/company-auth/membership",
            headers=headers,
            json={"action": "request-activation", "account_id": "another"},
        )
        assert invalid.status_code == 422
    pending = svc.list_accounts(operator)[0]["activation_request"]
    assert pending["requested_by_username"] == owner.username
    assert pending["resolved_at"] is None
    assert svc.repo.account(account["account_id"])["expires_at"] == 1
    svc.repo.update_account(
        account["account_id"], name=account["name"], contact="", expires_at=2000000000, enabled=True
    )
    assert svc.list_accounts(operator)[0]["activation_request"]["resolved_at"] is not None
    with pytest.raises(OctopError):
        CompanyMembership(svc).request_activation(owner)


async def test_operator_verifies_legacy_origin_once_with_evidence(authority):  # noqa: F811
    svc, operator, server = authority
    account = await provision(svc, operator)
    owner = svc.users.get("fiction-owner")
    member = svc.repo.member(owner.id)
    # Reproduce an imported pre-provenance row, not a newly operator-created identity.
    with svc.services.db.transaction() as c:
        c.execute(
            "UPDATE company_user_origins SET origin='unknown',evidence='legacy_requires_evidence' WHERE user_id=?",
            (owner.id,),
        )
    membership = CompanyMembership(svc)
    note = "QA verified registration ledger and identity record for this customer."
    with pytest.raises(OctopError):
        membership.resolve_origin(
            owner, account["account_id"], member["member_id"], "personal", note
        )
    header = {
        "Authorization": "Bearer "
        + sign_token(b"a" * 32, sub=operator.id, uname=operator.username, role=operator.role)
    }
    path = f"/api/company-accounts/{account['account_id']}/members/{member['member_id']}/origin"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(server)), base_url="http://authority"
    ) as http:
        assert (
            await http.post(
                path, headers=header, json={"origin": "personal", "evidence": "no proof"}
            )
        ).status_code == 422
        verified = await http.post(
            path, headers=header, json={"origin": "personal", "evidence": note}
        )
        assert verified.status_code == 204, verified.text
        changed = await http.post(
            path, headers=header, json={"origin": "company_created", "evidence": note}
        )
        assert changed.status_code == 409
    with svc.services.db.connect() as c:
        row = dict(
            c.execute("SELECT * FROM company_user_origins WHERE user_id=?", (owner.id,)).fetchone()
        )
        assert row["origin"] == "personal"
        assert row["independent_account_id"] == account["account_id"]
        assert operator.username in row["evidence"] and note in row["evidence"]
        assert row["verified_phone_hash"] is None
    assert svc.repo.account(account["account_id"])["expires_at"] == account["expires_at"]


async def test_invitation_download_is_universal_and_does_not_consume_invite(authority, tmp_path):  # noqa: F811
    from octop.api.routers.company_program import publisher

    svc, operator, server = authority
    account = await provision(svc, operator)
    membership = CompanyMembership(svc)
    owner = svc.users.get("fiction-owner")
    invite = membership.create_invitation(owner, "13800000008")
    installer = tmp_path / "universal.exe"
    installer.write_bytes(b"fictional universal installer")
    store = Mock()
    store.latest.return_value = {"build": "build", "version": "1.0.5"}
    store.download.return_value = installer
    app = app_for(server)
    app.dependency_overrides[publisher] = lambda: store
    before_members = svc.repo.members(account["account_id"])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as http:
        body = {"token": invite["token"], "platform": "windows-amd64"}
        response = await http.post("/api/company-auth/invitation/installer", data=body)
        assert response.status_code == 200, response.text
        assert response.content == installer.read_bytes()
        assert response.headers["cache-control"] == "no-store"
        assert invite["token"] not in str(response.headers)
        store.latest.assert_called_once_with("windows-amd64", account["account_id"])
        store.download.assert_called_once_with("build", account["account_id"])
        assert membership.preview(invite["token"])["state"] == "invited"
        assert svc.repo.members(account["account_id"]) == before_members
        store.latest.return_value = None
        unavailable = await http.post("/api/company-auth/invitation/installer", data=body)
        assert unavailable.status_code == 404
        assert store.download.call_count == 1
        membership.revoke_invitation(owner, invite["invite_id"])
        rejected = await http.post("/api/company-auth/invitation/installer", data=body)
        assert rejected.status_code != 200
        assert store.download.call_count == 1
        browser_error = await http.post(
            "/api/company-auth/invitation/installer",
            data=body,
            headers={"Accept": "text/html", "Accept-Language": "en"},
        )
        assert browser_error.status_code == rejected.status_code
        assert "text/html" in browser_error.headers["content-type"]
        assert "Installer download unavailable" in browser_error.text
        assert invite["token"] not in browser_error.text
        assert "fiction-owner" not in browser_error.text
        assert browser_error.headers["cache-control"] == "no-store"


async def test_unsigned_client_invitation_preview_and_activation(authority, tmp_path):  # noqa: F811
    svc, operator, server = authority
    ready_registration(svc)
    account = await provision(svc, operator)
    CompanyModels(svc).prepare_account(account["account_id"])
    membership = CompanyMembership(svc)
    invite = membership.create_invitation(
        svc.users.get("fiction-owner"), "13800000008", requested_username="invited-client"
    )
    paths = PathLayout(tmp_path / "invited-client")
    db = SqlitePool(paths.db)
    run_migrations(db)
    services = SharedServices(
        paths,
        OctopConfig(company_auth_mode="client", company_auth_url="http://127.0.0.1:8094"),
        RepoBundle.from_pool(db),
    )
    services.secret_repo.get_or_create("jwt", lambda: b"b" * 32)
    services.company_client.transport = httpx.ASGITransport(app_for(server))
    local = SimpleNamespace(
        services=services,
        user_manager=UserManager(services),
        _started=True,
        database_bound=True,
        app_runtime=None,
    )
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app_for(local)), base_url="http://client"
        ) as http:
            preview = await http.post(
                "/api/auth/company-invitation/preview", json={"token": invite["token"]}
            )
            assert preview.status_code == 200, preview.text
            assert preview.headers["cache-control"] == "no-store"
            assert preview.json()["requested_username"] == "invited-client"
            assert invite["token"] not in preview.text
            assert svc.users.get("invited-client") is None
            code = await http.post("/api/auth/phone-code", json={"phone": "13800000008"})
            assert code.status_code == 200, code.text
            body = {
                "token": invite["token"],
                "username": "invited-client",
                "password": "ChosenByRecipient617!",
                "phone": "13800000008",
                "challenge_id": code.json()["challenge_id"],
                "sms_code": "123456",
            }
            registered = await http.post("/api/auth/company-invitation/register", json=body)
            assert registered.status_code == 201, registered.text
            assert registered.headers["cache-control"] == "no-store"
            assert (
                body["password"] not in registered.text and invite["token"] not in registered.text
            )
            user = svc.users.get("invited-client")
            assert svc.repo.member(user.id)["account_id"] == account["account_id"]
            assert len(svc.repo.accounts()) == 1
            assert (
                svc.services.repos.company_membership_repo.identity_state(user.id)["origin"]
                == "company_created"
            )
            replay = await http.post("/api/auth/company-invitation/register", json=body)
            assert replay.status_code >= 400
            # Exemptions are exact and do not expose other unsigned-in membership actions.
            denied = await http.post("/api/company-members/membership", json={"action": "state"})
            assert denied.status_code == 503 and denied.json() == {"setup_required": True}
    finally:
        db.close()


async def test_invitation_history_and_revocation_are_customer_scoped(authority):  # noqa: F811
    svc, operator, server = authority
    account = await provision(svc, operator)
    await provision(svc, operator, "ordinary", account["account_id"])
    await provision(svc, operator, "other-owner")
    sessions = {
        name: await svc.login(name, "FictionalSecure617!", "device-" + name + "-1234", "QA", 1)
        for name in ("fiction-owner", "ordinary", "other-owner")
    }
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(server)), base_url="http://authority"
    ) as http:

        async def action(name, body):
            return await http.post(
                "/api/company-auth/membership",
                json=body,
                headers={"Authorization": "Bearer " + sessions[name]["session_token"]},
            )

        invite = await action("fiction-owner", {"action": "invite", "phone": "13800000006"})
        assert invite.status_code == 200
        invitation = invite.json()
        history = await action("fiction-owner", {"action": "invitations"})
        assert history.status_code == 200
        assert set(history.json()["invitations"][0]) == {
            "invite_id",
            "created_at",
            "expires_at",
            "identity_origin",
            "requested_username",
            "state",
            "inviter_username",
            "accepted_username",
        }
        assert invitation["token"] not in history.text and "13800000006" not in history.text
        assert (await action("ordinary", {"action": "invitations"})).status_code == 403
        assert (await action("other-owner", {"action": "invitations"})).json()["invitations"] == []
        revoke = {"action": "revoke-invitation", "invite_id": invitation["invite_id"]}
        assert (await action("other-owner", revoke)).status_code == 409
        assert (await action("ordinary", revoke)).status_code == 409
        assert (await action("fiction-owner", revoke)).json()["state"] == "revoked"
        assert (await action("fiction-owner", revoke)).json()["state"] == "revoked"
        preview = await http.post(
            "/api/company-auth/invitation/preview", json={"token": invitation["token"]}
        )
        assert preview.status_code == 409
        replaced = await action("fiction-owner", {"action": "invite", "phone": "13800000006"})
        assert replaced.status_code == 200
        assert replaced.json()["token"] != invitation["token"]
        assert (
            len((await action("fiction-owner", {"action": "invitations"})).json()["invitations"])
            == 2
        )


@pytest.mark.parametrize("expired", [False, True])
async def test_device_invitation_transfer_and_exit_preserve_personal_expiry(authority, expired):  # noqa: F811
    svc, admin, server = authority
    ready_registration(svc)
    target = await provision(svc, admin)
    CompanyModels(svc).prepare_account(target["account_id"])
    await svc.register(username="personal-qa", password="FictionalSecure617!")
    personal = svc.users.get("personal-qa")
    source_id = svc.repo.member(personal.id)["account_id"]
    original = svc.repo.account(source_id)
    if expired:
        svc.update(admin, source_id, name=original["name"], contact="", expires_at=1, enabled=True)
        original = svc.repo.account(source_id)
    phone = "13800000009"
    phone_hash = PhoneVerification(svc.services).phone_hash(phone)
    with svc.services.db.transaction() as c:
        c.execute(
            "UPDATE company_user_origins SET verified_phone_hash=? WHERE user_id=?",
            (phone_hash, personal.id),
        )
    owner_session = await svc.login(
        "fiction-owner", "FictionalSecure617!", "owner-device-1234", "QA", 1
    )
    member_session = await svc.login(
        "personal-qa", "FictionalSecure617!", "personal-device-1234", "QA", 1
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(server)), base_url="http://authority"
    ) as http:

        async def action(session, body):
            return await http.post(
                "/api/company-auth/membership",
                json=body,
                headers={"Authorization": "Bearer " + session["session_token"]},
            )

        invite = await action(owner_session, {"action": "invite", "phone": phone})
        assert invite.status_code == 200, invite.text
        assert invite.headers["cache-control"] == "no-store"
        token = invite.json()["token"]
        accepted = await action(member_session, {"action": "accept", "token": token})
        assert accepted.json()["state"] == "accepted"
        resumed = await http.post("/api/company-auth/invitation/preview", json={"token": token})
        assert resumed.status_code == 200 and resumed.json()["state"] == "accepted"
        assert (await action(member_session, {"action": "accept", "token": token})).json()[
            "state"
        ] == "accepted"
        if expired:
            assert member_session["access"] == "restricted"
            assert (await action(member_session, {"action": "members"})).status_code == 403

            # Tasks that began before expiry must still be visible and delay migration.
            async def activity(count):
                return await http.post(
                    "/api/company-auth/activity",
                    headers={"Authorization": "Bearer " + member_session["session_token"]},
                    json={"active_tasks": count, "membership_version": 0},
                )

            assert (await activity(1)).status_code == 204
            waiting = await action(
                member_session,
                {
                    "action": "transfer",
                    "token": token,
                    "archive_confirmed": True,
                    "offline_confirmed": True,
                },
            )
            assert waiting.json()["state"] == "waiting_for_tasks"
            assert (await activity(0)).status_code == 204
        unknown = await action(
            member_session,
            {
                "action": "resume-invitation",
                "invite_id": accepted.json()["invite_id"],
                "archive_confirmed": True,
            },
        )
        assert unknown.json()["state"] == (
            "completed" if expired else "offline_confirmation_required"
        )
        if expired:
            # The successful transaction has already revoked the source session.
            assert unknown.json()["account_id"] == target["account_id"]
        moved = await action(
            member_session,
            {
                "action": "transfer",
                "token": token,
                "archive_confirmed": True,
                "offline_confirmed": True,
            },
        )
        if expired:
            assert moved.status_code == 401
        else:
            assert moved.status_code == 200, moved.text
            assert moved.json()["account_id"] == target["account_id"]
        assert (await action(member_session, {"action": "state"})).status_code == 401
        joined = await svc.login(
            "personal-qa", "FictionalSecure617!", "personal-device-1234", "QA", 1
        )
        state = (await action(joined, {"action": "state"})).json()
        assert state["origin"] == "personal" and state["kind"] == "member"
        assert "phone_hash" not in state and "verified_phone_hash" not in state
        assert (await action(joined, {"action": "invite", "phone": phone})).status_code == 409
        exit_response = await action(
            joined,
            {
                "action": "exit",
                "change_id": "qa-exit-change-1234",
                "expected_version": state["membership_version"],
                "offline_confirmed": True,
            },
        )
        assert exit_response.status_code == 200, exit_response.text
        assert exit_response.json()["account_id"] == source_id
        restored = svc.repo.account(source_id)
        assert restored["expires_at"] == original["expires_at"]
        assert restored["trial_expires_at"] == original["trial_expires_at"]
        assert svc.services.company_model_repo.bound_key(source_id) is None
        assert svc.services.company_model_repo.grant(source_id)["enabled"] == 0
        restored_session = await svc.login(
            "personal-qa", "FictionalSecure617!", "personal-device-1234", "QA", 1
        )
        assert restored_session["access"] == ("restricted" if expired else "full")


async def test_member_admin_boundary_and_recipient_consented_ownership(authority):  # noqa: F811
    svc, operator, server = authority
    account = await provision(svc, operator)
    aid = account["account_id"]
    await provision(svc, operator, "manager-qa", aid)
    await provision(svc, operator, "ordinary-qa", aid)
    manager = svc.users.get("manager-qa")
    ordinary = svc.users.get("ordinary-qa")
    owner = svc.users.get("fiction-owner")

    async def login(username):
        return await svc.login(username, "FictionalSecure617!", "device-qa-" + username, "QA", 1)

    owner_session = await login(owner.username)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(server)), base_url="http://authority"
    ) as http:

        async def action(session, body):
            return await http.post(
                "/api/company-auth/membership",
                json=body,
                headers={"Authorization": "Bearer " + session["session_token"]},
            )

        assert (
            await action(owner_session, {"action": "role", "user_id": manager.id, "role": "admin"})
        ).status_code == 200
        manager_session = await login(manager.username)
        ordinary_session = await login(ordinary.username)
        members = await action(manager_session, {"action": "members"})
        assert members.status_code == 200
        assert len(members.json()["members"]) == 3
        assert set(members.json()["members"][0]) == {
            "user_id",
            "member_id",
            "username",
            "display_name",
            "kind",
            "member_role",
            "enabled",
            "origin",
            "last_seen",
            "active_sessions",
        }
        assert (await action(ordinary_session, {"action": "members"})).status_code == 403
        assert (
            await action(
                manager_session, {"action": "enable", "user_id": ordinary.id, "enabled": False}
            )
        ).status_code == 200
        assert (
            await action(
                manager_session, {"action": "enable", "user_id": owner.id, "enabled": False}
            )
        ).status_code == 409
        assert (
            await action(
                manager_session, {"action": "enable", "user_id": manager.id, "enabled": False}
            )
        ).status_code == 409
        assert (
            await action(
                manager_session, {"action": "role", "user_id": ordinary.id, "role": "admin"}
            )
        ).status_code == 409
        assert (
            await action(manager_session, {"action": "ownership-request", "user_id": ordinary.id})
        ).status_code == 409
        handoff = await action(
            owner_session, {"action": "ownership-request", "user_id": manager.id}
        )
        assert handoff.status_code == 200, handoff.text
        assert svc.repo.member(owner.id)["kind"] == "owner"
        pending = (await action(manager_session, {"action": "state"})).json()["ownership_requests"]
        assert len(pending) == 1 and pending[0]["target_user_id"] == manager.id
        accepted = await action(
            manager_session,
            {"action": "ownership-accept", "transfer_id": handoff.json()["transfer_id"]},
        )
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["reauthenticate"] is True
        assert svc.repo.member(manager.id)["kind"] == "owner"
        assert svc.repo.member(owner.id)["kind"] == "member"
        assert (await action(owner_session, {"action": "state"})).status_code == 401
        assert svc.repo.account(aid)["expires_at"] == account["expires_at"]


async def test_password_notice_does_not_set_password_and_phone_reset_revokes_sessions(authority):  # noqa: F811
    svc, operator, server = authority
    account = await provision(svc, operator)
    await provision(svc, operator, "reset-member", account["account_id"])
    member = svc.users.get("reset-member")
    phone = "13800000008"
    phone_hash = PhoneVerification(svc.services).phone_hash(phone)
    with svc.services.db.transaction() as c:
        c.execute(
            "UPDATE company_user_origins SET verified_phone_hash=? WHERE user_id=?",
            (phone_hash, member.id),
        )
    owner = await svc.login("fiction-owner", "FictionalSecure617!", "owner-reset-device", "QA", 1)
    old = await svc.login("reset-member", "FictionalSecure617!", "member-reset-device", "QA", 1)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(server)), base_url="http://authority"
    ) as http:
        notice = await http.post(
            "/api/company-auth/membership",
            json={"action": "password-notice", "user_id": member.id},
            headers={"Authorization": "Bearer " + owner["session_token"]},
        )
        assert notice.status_code == 200, notice.text
        assert await svc.users.authenticate("reset-member", "FictionalSecure617!") is not None
        state = await http.post(
            "/api/company-auth/membership",
            json={"action": "state"},
            headers={"Authorization": "Bearer " + old["session_token"]},
        )
        assert state.json()["password_reset_requested_at"] is not None
        code = await http.post("/api/company-auth/phone-code", json={"phone": phone})
        assert code.status_code == 200, code.text
        body = {
            "username": "fiction-owner",
            "phone": phone,
            "challenge_id": code.json()["challenge_id"],
            "sms_code": "123456",
            "new_password": "VerifiedMember927!",
        }
        wrong_identity = await http.post("/api/company-auth/password-reset", json=body)
        assert wrong_identity.status_code == 400
        body["username"] = "reset-member"
        reset = await http.post("/api/company-auth/password-reset", json=body)
        assert reset.status_code == 204, reset.text
        assert reset.headers["cache-control"] == "no-store"
        assert await svc.users.authenticate("reset-member", "FictionalSecure617!") is None
        assert await svc.users.authenticate("reset-member", "VerifiedMember927!") is not None
        with pytest.raises(OctopError):
            svc.inspect(old["session_token"])
        replay = await http.post("/api/company-auth/password-reset", json=body)
        assert replay.status_code == 400
        assert (
            svc.services.repos.company_membership_repo.identity_state(member.id)[
                "password_reset_requested_at"
            ]
            is None
        )
        assert svc.repo.account(account["account_id"])["expires_at"] == account["expires_at"]


async def test_company_created_invitation_requires_assigned_name_and_member_self_password(
    authority,  # noqa: F811
):
    svc, operator, server = authority
    ready_registration(svc)
    account = await provision(svc, operator)
    CompanyModels(svc).prepare_account(account["account_id"])
    session = await svc.login("fiction-owner", "FictionalSecure617!", "creator-device-123", "QA", 1)
    phone = "13800000007"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(server)), base_url="http://authority"
    ) as http:
        invite = await http.post(
            "/api/company-auth/membership",
            headers={"Authorization": "Bearer " + session["session_token"]},
            json={"action": "create-member", "username": "managed-new", "phone": phone},
        )
        assert invite.status_code == 200, invite.text
        token = invite.json()["token"]
        preview = await http.post("/api/company-auth/invitation/preview", json={"token": token})
        assert preview.json()["identity_origin"] == "company_created"
        assert preview.json()["requested_username"] == "managed-new"
        assert svc.users.get("managed-new") is None
        code = await http.post("/api/company-auth/phone-code", json={"phone": phone})
        body = {
            "token": token,
            "username": "different-name",
            "password": "ChosenByMember527!",
            "phone": phone,
            "challenge_id": code.json()["challenge_id"],
            "sms_code": "123456",
        }
        assert (
            await http.post("/api/company-auth/invitation/register", json=body)
        ).status_code == 409
        body["username"] = "managed-new"
        registered = await http.post("/api/company-auth/invitation/register", json=body)
        assert registered.status_code == 201, registered.text
        user = svc.users.get("managed-new")
        state = svc.services.repos.company_membership_repo.identity_state(user.id)
        assert state["origin"] == "company_created" and state["account_id"] == account["account_id"]
        assert len(svc.repo.accounts()) == 1
        member_session = await svc.login(
            "managed-new", "ChosenByMember527!", "managed-device-123", "QA", 1
        )
        rejected = await http.post(
            "/api/company-auth/membership",
            headers={"Authorization": "Bearer " + member_session["session_token"]},
            json={
                "action": "exit",
                "change_id": "not-personal-exit-123",
                "expected_version": 0,
                "offline_confirmed": True,
            },
        )
        assert rejected.status_code == 409
        with svc.services.db.connect() as c:
            assert c.execute("SELECT COUNT(*) FROM company_model_grants").fetchone()[0] == 1
            assert c.execute("SELECT COUNT(*) FROM company_phone_trials").fetchone()[0] == 0
