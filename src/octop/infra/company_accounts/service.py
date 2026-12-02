"""Company-side account and entitlement rules. Never receives model keys or business files."""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import sqlite3
import time
from typing import Any

from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User
from octop.infra.users.manager import UserManager
from octop.infra.users.password import hash_password, validate_password_policy
from octop.infra.utils.ulid import new_ulid


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class CompanyAccounts:
    def __init__(self, services: SharedServices, users: UserManager) -> None:
        self.services = services
        self.users = users
        self.repo = services.company_account_repo

    def require_authority(self) -> None:
        if self.services.config.company_auth_mode != "authority":
            raise OctopError(ErrorCode.NOT_FOUND, "company authority disabled")

    def require_operator(self, actor: User) -> None:
        """The company web console belongs to the operator, not customer seats."""
        self.require_authority()
        if not actor.is_admin:
            raise OctopError(ErrorCode.COMPANY_OPERATOR_REQUIRED, "company operator required")

    def authorize(
        self, actor: User, account_id: str | None = None, *, admin_only: bool = False
    ) -> None:
        self.require_authority()
        if actor.is_admin:
            return
        member = self.repo.member(actor.id)
        if (
            admin_only
            or not member
            or not member["enabled"]
            or member["kind"] != "owner"
            or (account_id and member["account_id"] != account_id)
        ):
            raise OctopError(ErrorCode.FORBIDDEN, "company owner required")
        self.active_account(member["account_id"])

    def active_account(self, account_id: str, *, allow_expired: bool = False) -> dict[str, Any]:
        row = self.repo.account(account_id)
        if not row:
            raise OctopError(ErrorCode.NOT_FOUND, "company account not found")
        if not row["enabled"] or (not allow_expired and row["expires_at"] <= time.time()):
            raise OctopError(ErrorCode.COMPANY_LICENSE_INACTIVE, "software entitlement inactive")
        return row

    def device_owner(self, token: str) -> tuple[User, dict[str, Any]]:
        """Resolve the customer's owner from a live device session, never a supplied account ID."""
        identity = self.inspect(token)
        row = self.repo.session(digest(token))
        actor = self.users.get_by_id(row["user_id"]) if row else None
        if actor is None or identity["kind"] != "owner":
            raise OctopError(ErrorCode.FORBIDDEN, "company owner required")
        self.authorize(actor, identity["account_id"])
        return actor, self.active_account(identity["account_id"])

    def device_members(self, token: str) -> dict[str, Any]:
        actor, account = self.device_owner(token)
        return next(
            a for a in self.list_accounts(actor) if a["account_id"] == account["account_id"]
        )

    async def device_add_member(
        self, token: str, *, username: str, password: str, display_name: str = ""
    ) -> dict[str, Any]:
        self.device_owner(token)
        raise OctopError(
            ErrorCode.COMPANY_CLIENT_UPGRADE_REQUIRED,
            "use member invitation and self password setup",
        )

    def device_set_member(self, token: str, member_id: str, enabled: bool) -> None:
        actor, account = self.device_owner(token)
        self.set_member_enabled(actor, account["account_id"], member_id, enabled)

    async def device_reset_member(self, token: str, member_id: str, new_password: str) -> None:
        actor, account = self.device_owner(token)
        await self.reset_password(actor, account["account_id"], member_id, new_password)

    def list_accounts(self, actor: User) -> list[dict[str, Any]]:
        self.require_authority()
        if actor.is_admin:
            rows = self.repo.accounts()
        else:
            member = self.repo.member(actor.id)
            account = (
                self.repo.account(member["account_id"]) if member and member["enabled"] else None
            )
            rows = [account] if account else []
        work_items = (
            self.services.repos.company_model_repo.restoration_work_items()
            if actor.is_admin
            else {}
        )
        result = []
        for row in rows:
            if row:
                members = self.repo.members(row["account_id"])
                result.append(
                    {
                        **row,
                        "model_restoration_task": work_items.get(row["account_id"]),
                        "members": members,
                        "activation_request": self.services.repos.company_membership_repo.activation_request(
                            row["account_id"]
                        ),
                        "license_type": "trial"
                        if row["trial_expires_at"] and not row["activated_at"]
                        else "licensed",
                        "seat_count": sum(
                            m["kind"] == "owner" or bool(m["enabled"]) for m in members
                        ),
                        "active": bool(row["enabled"] and row["expires_at"] > time.time()),
                    }
                )
        return result

    async def register(
        self,
        *,
        username: str,
        password: str,
        contact: str = "",
        phone_verification: tuple[str, str] | None = None,
        require_model_key: bool = False,
    ) -> dict[str, Any]:
        """Create an ordinary owner with a server-clock, non-renewable 24-hour trial."""
        self.require_authority()
        if not username.strip() or username != username.strip():
            raise OctopError(ErrorCode.COMPANY_ACCOUNT_INVALID, "invalid username")
        validate_password_policy(password)
        encoded = await asyncio.to_thread(hash_password, password)
        aid = new_ulid()
        expires_at = int(time.time()) + 86400
        try:
            self.repo.provision(
                account_id=aid,
                name=username,
                contact=contact.strip(),
                expires_at=expires_at,
                username=username,
                password_hash=encoded,
                display_name=username,
                owner=True,
                trial=True,
                initial_grant=("trial", 1000000),
                phone_verification=phone_verification,
                require_model_key=require_model_key,
            )
        except ValueError as exc:
            if str(exc) == "model_registration_unavailable":
                raise OctopError(
                    ErrorCode.COMPANY_REGISTRATION_UNAVAILABLE, "company model capacity unavailable"
                ) from None
            code = (
                ErrorCode.COMPANY_PHONE_TRIAL_USED
                if str(exc) == "phone_trial_used"
                else ErrorCode.COMPANY_PHONE_CODE_INVALID
            )
            raise OctopError(code, "phone trial registration rejected") from None
        except Exception as exc:
            if isinstance(exc, sqlite3.IntegrityError) or getattr(exc, "sqlstate", None) == "23505":
                raise OctopError(ErrorCode.USERNAME_TAKEN, "username already in use") from exc
            raise
        await self.users.boot()
        self.services.audit_repo.write(
            actor=username, action="company.account.register", target=aid
        )
        return {"username": username, "expires_at": expires_at}

    async def provision(
        self,
        actor: User,
        *,
        name: str,
        contact: str,
        expires_at: int,
        username: str,
        password: str,
        display_name: str = "",
        account_id: str | None = None,
    ) -> dict[str, Any]:
        self.authorize(actor, account_id, admin_only=account_id is None)
        if account_id:
            self.active_account(account_id)
        if (
            not name.strip()
            or not username.strip()
            or username != username.strip()
            or expires_at <= time.time()
        ):
            raise OctopError(
                ErrorCode.COMPANY_ACCOUNT_INVALID, "name, username and future expiry required"
            )
        validate_password_policy(password)
        encoded = await asyncio.to_thread(hash_password, password)
        aid = account_id or new_ulid()
        try:
            self.repo.provision(
                account_id=aid,
                name=name.strip(),
                contact=contact,
                expires_at=expires_at,
                username=username,
                password_hash=encoded,
                display_name=display_name or username,
                owner=account_id is None,
                initial_grant=("paid", 5000000) if account_id is None else None,
            )
        except ValueError as exc:
            raise OctopError(ErrorCode.COMPANY_ACCOUNT_INVALID, "invalid account") from exc
        except Exception as exc:
            if isinstance(exc, sqlite3.IntegrityError) or getattr(exc, "sqlstate", None) == "23505":
                raise OctopError(ErrorCode.USERNAME_TAKEN, "username already in use") from exc
            raise
        await self.users.boot()
        self.services.audit_repo.write(
            actor=actor.username,
            action="company.member.create" if account_id else "company.account.create",
            target=aid,
        )
        return next(r for r in self.list_accounts(actor) if r["account_id"] == aid)

    def update(
        self,
        actor: User,
        account_id: str,
        *,
        name: str | None = None,
        contact: str | None = None,
        expires_at: int,
        enabled: bool,
        activate: bool = False,
    ) -> None:
        self.authorize(actor, account_id, admin_only=True)
        account = self.repo.account(account_id)
        if not account:
            raise OctopError(ErrorCode.NOT_FOUND, "company account not found")
        account_name = account["name"] if name is None else name.strip()
        if not account_name or expires_at <= 0:
            raise OctopError(ErrorCode.COMPANY_ACCOUNT_INVALID, "invalid account settings")
        self.repo.update_account(
            account_id,
            name=account_name,
            contact=account["contact"] if contact is None else contact,
            expires_at=expires_at,
            enabled=enabled,
            activate=activate,
            first_purchase_allowance=5000000 if activate else None,
        )
        self.services.audit_repo.write(
            actor=actor.username, action="company.account.update", target=account_id
        )

    def set_member_enabled(
        self, actor: User, account_id: str, member_id: str, enabled: bool
    ) -> None:
        self.authorize(actor, account_id)
        target = next(
            (m for m in self.repo.members(account_id) if m["member_id"] == member_id), None
        )
        if not target:
            raise OctopError(ErrorCode.NOT_FOUND, "member not found")
        if target["kind"] == "owner" and not actor.is_admin:
            raise OctopError(ErrorCode.FORBIDDEN, "operator manages owner status")
        try:
            self.repo.set_member_enabled(account_id, member_id, enabled)
        except ValueError as exc:
            raise OctopError(ErrorCode.NOT_FOUND, "member not found") from exc
        self.services.audit_repo.write(
            actor=actor.username,
            action="company.member.enable" if enabled else "company.member.disable",
            target=member_id,
        )

    def sessions(self, actor: User, account_id: str) -> list[dict[str, Any]]:
        self.authorize(actor, account_id)
        return self.repo.sessions(account_id)

    def revoke(self, actor: User, account_id: str, session_id: str) -> None:
        self.authorize(actor, account_id)
        if not self.repo.revoke(account_id, session_id):
            raise OctopError(ErrorCode.NOT_FOUND, "session not found")
        self.services.audit_repo.write(
            actor=actor.username, action="company.session.revoke", target=session_id
        )

    async def login(
        self,
        username: str,
        password: str,
        device_id: str,
        device_name: str,
        membership_protocol: int = 0,
    ) -> dict[str, Any]:
        self.require_authority()
        user = await self.users.authenticate(username, password)
        if not user:
            raise OctopError(ErrorCode.AUTH_FAILED, "invalid credentials")
        return self.issue_member_session(user, device_id, device_name, membership_protocol)

    def issue_member_session(
        self, user: User, device_id: str, device_name: str, membership_protocol: int = 0
    ) -> dict[str, Any]:
        self.require_authority()
        member = self.repo.member(user.id)
        if not member or not member["enabled"]:
            raise OctopError(ErrorCode.COMPANY_LICENSE_INACTIVE, "membership inactive")
        self.active_account(member["account_id"], allow_expired=membership_protocol >= 1)
        row = self.services.user_repo.get(user.id)
        assert row is not None
        token = secrets.token_urlsafe(48)
        try:
            self.repo.issue_session(
                member["member_id"],
                device_id,
                device_name,
                digest(token),
                digest(row.password_hash or ""),
                membership_protocol,
            )
        except ValueError as exc:
            if str(exc) == "membership_client_upgrade_required":
                raise OctopError(
                    ErrorCode.COMPANY_CLIENT_UPGRADE_REQUIRED, "membership client upgrade required"
                ) from None
            raise
        self.services.audit_repo.write(
            actor=user.username, action="company.session.login", target=member["member_id"]
        )
        return {
            "session_token": token,
            **self.inspect(token, allow_restricted=membership_protocol >= 1),
        }

    def inspect(self, token: str, *, allow_restricted: bool = False) -> dict[str, Any]:
        self.require_authority()
        row = self.repo.session(digest(token))
        return self._inspect_row(row, allow_restricted=allow_restricted)

    def inspect_portal(self, session_id: str, user_id: int) -> dict[str, Any]:
        self.require_authority()
        row = self.repo.session_by_id(session_id)
        if row is None or row["user_id"] != user_id:
            raise OctopError(ErrorCode.COMPANY_SESSION_REVOKED, "company session inactive")
        return self._inspect_row(row)

    def _inspect_row(
        self, row: dict[str, Any] | None, *, allow_restricted: bool = False
    ) -> dict[str, Any]:
        if (
            not row
            or row["revoked_at"]
            or row["expires_at"] <= time.time()
            or row["disabled"]
            or not row["member_enabled"]
            or digest(row["password_hash"] or "") != row["credential_hash"]
        ):
            raise OctopError(ErrorCode.COMPANY_SESSION_REVOKED, "company session inactive")
        account = self.active_account(
            row["account_id"],
            allow_expired=allow_restricted and row["membership_protocol"] >= 1,
        )
        if row["membership_version"] > 0 and row["membership_protocol"] < 1:
            raise OctopError(
                ErrorCode.COMPANY_CLIENT_UPGRADE_REQUIRED, "membership client upgrade required"
            )
        self.repo.touch(row["session_id"])
        return {
            "access": "full" if account["expires_at"] > time.time() else "restricted",
            "account_id": row["account_id"],
            "account_name": account["name"],
            "member_id": row["member_id"],
            "kind": row["kind"],
            "member_role": row["member_role"],
            "username": row["username"],
            "display_name": row["display_name"] or row["username"],
            "expires_at": account["expires_at"],
            "session_expires_at": row["expires_at"],
            "session_id": row["session_id"],
            "membership_version": row["membership_version"],
        }

    def logout(self, token: str) -> None:
        self.require_authority()
        row = self.repo.session(digest(token))
        if row:
            self.repo.revoke(row["account_id"], row["session_id"])

    def logout_portal(self, session_id: str, user_id: int) -> None:
        row = self.repo.session_by_id(session_id)
        if row and row["user_id"] == user_id:
            self.repo.revoke(row["account_id"], session_id)

    async def change_password(self, token: str, old: str, new: str) -> None:
        identity = self.inspect(token)
        await self.users.change_password(identity["username"], old, new)

    async def reset_password(
        self, actor: User, account_id: str, member_id: str, password: str, *, evidence: str = ""
    ) -> None:
        self.authorize(actor, account_id)
        if not actor.is_admin:
            raise OctopError(
                ErrorCode.FORBIDDEN, "members must reset their own password with phone verification"
            )
        target = next(
            (m for m in self.repo.members(account_id) if m["member_id"] == member_id), None
        )
        if not target:
            raise OctopError(ErrorCode.NOT_FOUND, "member not found")
        note = evidence.strip()
        if not 20 <= len(note) <= 2000:
            raise OctopError(
                ErrorCode.COMPANY_MEMBERSHIP_INVALID,
                "identity verification evidence required",
                details={"reason": "identity_verification_evidence_required"},
            )
        await self.users.reset_password(target["username"], password)
        self.services.audit_repo.write(
            actor=actor.username,
            action="company.password.reset",
            target=member_id,
            payload=json.dumps({"account_id": account_id, "evidence": note}, ensure_ascii=False),
        )
