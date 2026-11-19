"""Company member invitations and owner-consented role changes."""

from __future__ import annotations

import asyncio
import json
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any

from octop.infra.company_accounts.access import RESTRICTED_MEMBERSHIP_ACTIONS
from octop.infra.company_accounts.phone_verification import PhoneVerification
from octop.infra.company_accounts.service import CompanyAccounts, digest
from octop.infra.content.program_releases import ProgramPublisher
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User
from octop.infra.users.password import hash_password, validate_password_policy
from octop.infra.utils.ulid import new_ulid


def membership_error(exc: ValueError) -> OctopError:
    return OctopError(
        ErrorCode.COMPANY_MEMBERSHIP_INVALID,
        "membership change rejected",
        details={"reason": str(exc)},
    )


class CompanyMembership:
    def request_activation(self, actor: User) -> dict[str, Any]:
        self.member(actor)
        try:
            return self.repo.request_activation(actor.id, now=int(time.time()))
        except ValueError as exc:
            raise membership_error(exc) from None

    def __init__(self, accounts: CompanyAccounts) -> None:
        self.accounts = accounts
        self.repo = accounts.services.repos.company_membership_repo

    def resolve_origin(
        self, actor: User, account_id: str, member_id: str, origin: str, evidence: str
    ) -> None:
        self.accounts.require_operator(actor)
        note = evidence.strip()
        if len(note) < 20 or len(note) > 2000:
            raise membership_error(ValueError("identity_verification_evidence_required"))
        member = next(
            (m for m in self.accounts.repo.members(account_id) if m["member_id"] == member_id), None
        )
        if member is None:
            raise OctopError(ErrorCode.NOT_FOUND, "member not found")
        now = int(time.time())
        recorded = json.dumps(
            {"type": "operator_verified", "actor": actor.username, "note": note, "at": now},
            ensure_ascii=False,
        )
        try:
            self.repo.resolve_origin(account_id, member["user_id"], origin, recorded, now=now)
        except ValueError as exc:
            raise membership_error(exc) from None
        self.accounts.services.audit_repo.write(
            actor=actor.username,
            action="company.identity.origin.verify",
            target=member_id,
            payload=json.dumps({"origin": origin, "evidence": note}, ensure_ascii=False),
        )

    def member(self, actor: User) -> dict[str, Any]:
        self.accounts.require_authority()
        user = self.accounts.services.user_repo.get(actor.id)
        member = self.accounts.repo.member(actor.id)
        if not user or user.disabled or not member or not member["enabled"]:
            raise OctopError(ErrorCode.FORBIDDEN, "active company member required")
        return member

    def device_actor(self, token: str, *, action: str = "") -> User:
        self.accounts.inspect(token, allow_restricted=action in RESTRICTED_MEMBERSHIP_ACTIONS)
        session = self.accounts.repo.session(digest(token))
        if not session or session["membership_protocol"] < 1:
            raise OctopError(
                ErrorCode.COMPANY_CLIENT_UPGRADE_REQUIRED, "membership client upgrade required"
            )
        actor = self.accounts.users.get_by_id(session["user_id"])
        if actor is None:
            raise OctopError(ErrorCode.COMPANY_SESSION_REVOKED, "company session inactive")
        return actor

    def state(self, actor: User) -> dict[str, Any]:
        self.member(actor)
        state = self.repo.identity_state(actor.id)
        if state is None:
            raise membership_error(ValueError("membership_origin_unknown"))
        return {
            **state,
            "pending_invitation": self.repo.pending_invitation(actor.id),
            "activation_request": self.repo.activation_request(state["account_id"]),
            **self.repo.task_status(actor.id, now=int(time.time())),
            "ownership_requests": self.repo.ownership_requests(actor.id, now=int(time.time())),
        }

    def members(self, actor: User) -> list[dict[str, Any]]:
        member = self.member(actor)
        if member["kind"] != "owner" and member["member_role"] != "admin":
            raise OctopError(ErrorCode.FORBIDDEN, "member manager required")
        return self.repo.managed_members(member["account_id"], now=int(time.time()))

    def set_enabled(self, actor: User, target_user_id: int, enabled: bool) -> None:
        member = self.member(actor)
        try:
            self.repo.set_managed_member_enabled(
                member["account_id"], actor.id, target_user_id, enabled, now=int(time.time())
            )
        except ValueError as exc:
            raise membership_error(exc) from None
        self.accounts.services.audit_repo.write(
            actor=actor.username,
            action="company.member.enable" if enabled else "company.member.disable",
            target=str(target_user_id),
        )

    def invitations(self, actor: User) -> list[dict[str, Any]]:
        member = self.member(actor)
        self.accounts.active_account(member["account_id"])
        if member["kind"] != "owner" and member["member_role"] != "admin":
            raise OctopError(ErrorCode.FORBIDDEN, "member manager required")
        return self.repo.managed_invites(member["account_id"], now=int(time.time()))

    def revoke_invitation(self, actor: User, invite_id: str) -> None:
        member = self.member(actor)
        try:
            self.repo.revoke_managed_invite(
                invite_id, member["account_id"], actor.id, now=int(time.time())
            )
        except ValueError as exc:
            raise membership_error(exc) from None
        self.accounts.services.audit_repo.write(
            actor=actor.username, action="company.invitation.revoke", target=invite_id
        )

    def request_password_notice(self, actor: User, target_user_id: int) -> None:
        member = self.member(actor)
        try:
            self.repo.request_password_notice(
                member["account_id"], actor.id, target_user_id, now=int(time.time())
            )
        except ValueError as exc:
            raise membership_error(exc) from None
        self.accounts.services.audit_repo.write(
            actor=actor.username, action="company.password.notice", target=str(target_user_id)
        )

    async def reset_password(
        self,
        *,
        username: str,
        phone: str,
        challenge_id: str,
        sms_code: str,
        new_password: str,
        source: str,
    ) -> None:
        self.accounts.require_authority()
        self.accounts.services.company_registration_throttle.take(source)
        validate_password_policy(new_password)
        proof = PhoneVerification(self.accounts.services).verify(phone, challenge_id, sms_code)
        encoded = await asyncio.to_thread(hash_password, new_password)
        try:
            uid = self.repo.reset_verified_password(
                username, proof[1], proof[0], encoded, now=int(time.time())
            )
        except ValueError:
            raise OctopError(
                ErrorCode.COMPANY_PHONE_CODE_INVALID, "password identity verification failed"
            ) from None
        await self.accounts.users.boot()
        self.accounts.services.audit_repo.write(
            actor=username, action="company.password.verified_reset", target=str(uid)
        )

    def _active_invitation(self, token: str) -> tuple[dict[str, Any], dict[str, Any]]:
        self.accounts.require_authority()
        invite = self.repo.invite(digest(token))
        now = int(time.time())
        if (
            not invite
            or invite["state"] not in {"invited", "accepted"}
            or (invite["state"] == "invited" and invite["expires_at"] <= now)
        ):
            raise membership_error(ValueError("invitation_unavailable"))
        account = self.accounts.active_account(invite["account_id"])
        return invite, account

    def invitation_installer(
        self, token: str, platform: str, publisher: ProgramPublisher
    ) -> tuple[Path, str]:
        """A valid invitation permits the same release as its target customer.

        Downloading neither consumes the invitation nor creates an identity.
        The recipient still proves their phone and consumes the one-use invite
        in the installed client; no installer or URL contains the invitation.
        """
        _, account = self._active_invitation(token)
        release = publisher.latest(platform, account["account_id"])
        if release is None:
            raise OctopError(ErrorCode.NOT_FOUND, "installer unavailable")
        path = publisher.download(release["build"], account["account_id"])
        self._active_invitation(token)
        return path, f"KXCZ-{platform}-{release['version']}.exe"

    def preview(self, token: str) -> dict[str, Any]:
        invite, account = self._active_invitation(token)
        owner = next(
            (m for m in self.accounts.repo.members(account["account_id"]) if m["kind"] == "owner"),
            None,
        )
        return {
            "state": invite["state"],
            "customer_name": account["name"],
            "owner_username": owner["username"] if owner else None,
            "software_expires_at": account["expires_at"],
            "invitation_expires_at": invite["expires_at"],
            "identity_origin": invite["identity_origin"],
            "requested_username": invite["requested_username"],
        }

    async def register_invited(
        self,
        *,
        token: str,
        username: str,
        password: str,
        phone: str,
        challenge_id: str,
        sms_code: str,
        source: str,
    ) -> dict[str, Any]:
        self.accounts.require_authority()
        self.accounts.services.company_registration_throttle.take(source)
        if not username.strip() or username != username.strip() or len(username) > 64:
            raise membership_error(ValueError("username_invalid"))
        validate_password_policy(password)
        proof = PhoneVerification(self.accounts.services).verify(phone, challenge_id, sms_code)
        encoded = await asyncio.to_thread(hash_password, password)
        try:
            uid = self.repo.register_invited(
                token_hash=digest(token),
                username=username,
                password_hash=encoded,
                challenge_id=proof[0],
                phone_hash=proof[1],
                now=int(time.time()),
            )
        except ValueError as exc:
            raise membership_error(exc) from None
        except Exception as exc:
            if isinstance(exc, sqlite3.IntegrityError) or getattr(exc, "sqlstate", None) == "23505":
                raise membership_error(ValueError("registration_identity_conflict")) from None
            raise
        await self.accounts.users.boot()
        self.accounts.services.audit_repo.write(
            actor=username,
            action="company.invitation.register",
            target=str(uid),
        )
        return {"username": username, "user_id": uid}

    def create_invitation(
        self, actor: User, phone: str, *, requested_username: str | None = None
    ) -> dict[str, Any]:
        member = self.member(actor)
        token = secrets.token_urlsafe(32)
        invite_id = new_ulid()
        now = int(time.time())
        phone_hash = PhoneVerification(self.accounts.services).phone_hash(phone)
        try:
            self.repo.create_invite(
                invite_id=invite_id,
                token_hash=digest(token),
                account_id=member["account_id"],
                actor_user_id=actor.id,
                phone_hash=phone_hash,
                requested_username=requested_username,
                now=now,
            )
        except ValueError as exc:
            raise membership_error(exc) from None
        self.accounts.services.audit_repo.write(
            actor=actor.username,
            action="company.invitation.create",
            target=invite_id,
        )
        # The one-time token is returned once to the authenticated inviter, never logged.
        return {"invite_id": invite_id, "token": token, "expires_at": now + 86400}

    def bind_phone(self, actor: User, phone: str, challenge_id: str, sms_code: str) -> None:
        self.member(actor)
        proof = PhoneVerification(self.accounts.services).verify(phone, challenge_id, sms_code)
        try:
            self.repo.bind_verified_phone(actor.id, *proof, now=int(time.time()))
        except ValueError as exc:
            raise membership_error(exc) from None
        except Exception as exc:
            if isinstance(exc, sqlite3.IntegrityError) or getattr(exc, "sqlstate", None) == "23505":
                raise membership_error(ValueError("phone_already_bound")) from None
            raise
        self.accounts.services.audit_repo.write(
            actor=actor.username,
            action="company.member.phone.verify",
            target=str(actor.id),
        )

    def accept_invitation(self, actor: User, token: str) -> dict[str, Any]:
        self.member(actor)
        try:
            invite = self.repo.accept_invite(digest(token), actor.id, now=int(time.time()))
        except ValueError as exc:
            raise membership_error(exc) from None
        return {
            "invite_id": invite["invite_id"],
            "state": invite["state"],
            "target_account_id": invite["account_id"],
        }

    def cancel_invitation(self, actor: User, invite_id: str) -> None:
        self.member(actor)
        try:
            self.repo.cancel_accepted_invitation(actor.id, invite_id, now=int(time.time()))
        except ValueError as exc:
            raise membership_error(exc) from None

    def transfer(
        self,
        actor: User,
        token: str = "",
        *,
        archive_confirmed: bool,
        offline_confirmed: bool = False,
        invite_id: str | None = None,
    ) -> dict[str, Any]:
        self.member(actor)
        now = int(time.time())
        try:
            result = self.repo.transfer(
                digest(token) if invite_id is None else None,
                actor.id,
                invite_id=invite_id,
                now=now,
                archive_confirmed=archive_confirmed,
                offline_confirmed=offline_confirmed,
            )
        except ValueError as exc:
            return self._waiting_or_raise(actor.id, exc, now)
        self.accounts.services.audit_repo.write(
            actor=actor.username,
            action="company.membership.transfer",
            target=result["invite_id"],
        )
        return {"state": "completed", "account_id": result["account_id"]}

    def exit_team(
        self, actor: User, *, change_id: str, expected_version: int, offline_confirmed: bool = False
    ) -> dict[str, Any]:
        self.member(actor)
        now = int(time.time())
        try:
            result = self.repo.exit_team(
                actor.id,
                change_id=change_id,
                expected_version=expected_version,
                new_account_id=new_ulid(),
                now=now,
                offline_confirmed=offline_confirmed,
            )
        except ValueError as exc:
            return self._waiting_or_raise(actor.id, exc, now)
        self.accounts.services.audit_repo.write(
            actor=actor.username,
            action="company.membership.exit",
            target=change_id,
        )
        return {"state": "completed", "account_id": result["target_account_id"]}

    def _waiting_or_raise(self, user_id: int, exc: ValueError, now: int) -> dict[str, Any]:
        states = {
            "membership_waiting_for_tasks": "waiting_for_tasks",
            "membership_offline_confirmation_required": "offline_confirmation_required",
        }
        state = states.get(str(exc))
        if not state:
            raise membership_error(exc) from None
        return {"state": state, **self.repo.task_status(user_id, now=now)}

    def report_activity(self, token: str, active_tasks: int, membership_version: int) -> None:
        # An expired entitlement must not hide work that was already running.
        identity = self.accounts.inspect(token, allow_restricted=True)
        session = self.accounts.repo.session(digest(token))
        assert session is not None
        try:
            self.repo.report_activity(
                identity["session_id"],
                session["user_id"],
                membership_version,
                active_tasks,
                now=int(time.time()),
            )
        except ValueError as exc:
            raise membership_error(exc) from None

    def set_role(self, actor: User, target_user_id: int, role: str) -> None:
        member = self.member(actor)
        try:
            self.repo.set_member_role(
                member["account_id"],
                actor.id,
                target_user_id,
                role,
                now=int(time.time()),
            )
        except ValueError as exc:
            raise membership_error(exc) from None
        self.accounts.services.audit_repo.write(
            actor=actor.username,
            action="company.member.role",
            target=str(target_user_id),
        )

    def request_ownership(self, actor: User, target_user_id: int) -> dict[str, Any]:
        member = self.member(actor)
        transfer_id = new_ulid()
        now = int(time.time())
        try:
            self.repo.request_ownership(
                member["account_id"],
                actor.id,
                target_user_id,
                transfer_id=transfer_id,
                now=now,
            )
        except ValueError as exc:
            raise membership_error(exc) from None
        self.accounts.services.audit_repo.write(
            actor=actor.username,
            action="company.ownership.request",
            target=transfer_id,
        )
        return {"transfer_id": transfer_id, "expires_at": now + 86400}

    def accept_ownership(self, actor: User, transfer_id: str) -> None:
        self.member(actor)
        try:
            self.repo.accept_ownership(transfer_id, actor.id, now=int(time.time()))
        except ValueError as exc:
            raise membership_error(exc) from None
        self.accounts.services.audit_repo.write(
            actor=actor.username,
            action="company.ownership.accept",
            target=transfer_id,
        )
