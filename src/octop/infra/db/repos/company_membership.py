"""Company invitation persistence; tokens and phone numbers are stored only as digests."""

from __future__ import annotations

from typing import Any

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import insert_returning_id
from octop.infra.utils.ulid import new_ulid


class CompanyMembershipRepo:
    def request_activation(self, user_id: int, *, now: int) -> dict[str, Any]:
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            user = c.execute("SELECT disabled FROM users WHERE id=?" + lock, (user_id,)).fetchone()
            member = c.execute(
                "SELECT * FROM company_members WHERE user_id=?", (user_id,)
            ).fetchone()
            if not user or user["disabled"] or not member or not member["enabled"]:
                raise ValueError("membership_unavailable")
            account = c.execute(
                "SELECT * FROM company_accounts WHERE account_id=?" + lock, (member["account_id"],)
            ).fetchone()
            if not account or not account["enabled"]:
                raise ValueError("source_account_inactive")
            if account["expires_at"] > now:
                raise ValueError("activation_already_active")
            c.execute(
                "INSERT INTO company_activation_requests(account_id,requested_by,requested_at) VALUES (?,?,?) "
                "ON CONFLICT(account_id) DO UPDATE SET requested_by=excluded.requested_by,requested_at=excluded.requested_at,resolved_at=NULL "
                "WHERE company_activation_requests.resolved_at IS NOT NULL",
                (member["account_id"], user_id, now),
            )
            row = c.execute(
                "SELECT * FROM company_activation_requests WHERE account_id=?",
                (member["account_id"],),
            ).fetchone()
            return dict(row)

    def activation_request(self, account_id: str) -> dict[str, Any] | None:
        with self.db.connect() as c:
            row = c.execute(
                "SELECT r.requested_at,r.resolved_at,u.username AS requested_by_username "
                "FROM company_activation_requests r JOIN users u ON u.id=r.requested_by WHERE r.account_id=?",
                (account_id,),
            ).fetchone()
        return dict(row) if row else None

    def __init__(self, db: DatabasePool) -> None:
        self.db = db

    def resolve_origin(
        self, account_id: str, user_id: int, origin: str, evidence: str, *, now: int
    ) -> None:
        if origin not in {"personal", "company_created"}:
            raise ValueError("membership_origin_invalid")
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            if not c.execute("SELECT id FROM users WHERE id=?" + lock, (user_id,)).fetchone():
                raise ValueError("member_unavailable")
            member = c.execute(
                "SELECT kind FROM company_members WHERE user_id=? AND account_id=?",
                (user_id, account_id),
            ).fetchone()
            current = c.execute(
                "SELECT origin FROM company_user_origins WHERE user_id=?", (user_id,)
            ).fetchone()
            if not member or not current:
                raise ValueError("member_unavailable")
            if current["origin"] != "unknown":
                raise ValueError("membership_origin_already_verified")
            # Legacy member-only accounts have no proven independent entitlement.
            independent = account_id if origin == "personal" and member["kind"] == "owner" else None
            c.execute(
                "UPDATE company_user_origins SET origin=?,evidence=?,independent_account_id=?,recorded_at=? "
                "WHERE user_id=? AND origin='unknown'",
                (origin, evidence, independent, now, user_id),
            )

    def request_password_notice(
        self, account_id: str, actor_user_id: int, target_user_id: int, *, now: int
    ) -> None:
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            account = c.execute(
                "SELECT enabled,expires_at FROM company_accounts WHERE account_id=?" + lock,
                (account_id,),
            ).fetchone()
            if not account or not account["enabled"] or account["expires_at"] <= now:
                raise ValueError("account_inactive")
            members = {
                r["user_id"]: r
                for r in c.execute(
                    "SELECT m.*,u.disabled FROM company_members m JOIN users u ON u.id=m.user_id "
                    "WHERE m.account_id=? AND m.user_id IN (?,?)",
                    (account_id, actor_user_id, target_user_id),
                ).fetchall()
            }
            actor, target = members.get(actor_user_id), members.get(target_user_id)
            if (
                not actor
                or not actor["enabled"]
                or actor["disabled"]
                or not target
                or actor_user_id == target_user_id
                or target["kind"] == "owner"
                or (
                    actor["kind"] != "owner"
                    and (actor["member_role"] != "admin" or target["member_role"] != "member")
                )
            ):
                raise ValueError("password_notice_forbidden")
            c.execute(
                "INSERT INTO company_password_notices(user_id,requested_by,account_id,requested_at) VALUES (?,?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET requested_by=excluded.requested_by,account_id=excluded.account_id,"
                "requested_at=excluded.requested_at,completed_at=NULL",
                (target_user_id, actor_user_id, account_id, now),
            )

    def reset_verified_password(
        self, username: str, phone_hash: str, challenge_id: str, password_hash: str, *, now: int
    ) -> int:
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            user = c.execute(
                "SELECT id,disabled FROM users WHERE username=?" + lock, (username,)
            ).fetchone()
            if not user or user["disabled"]:
                raise ValueError("password_identity_unavailable")
            identity = c.execute(
                "SELECT o.verified_phone_hash,m.enabled,a.enabled AS account_enabled FROM company_user_origins o "
                "JOIN company_members m ON m.user_id=o.user_id JOIN company_accounts a ON a.account_id=m.account_id "
                "WHERE o.user_id=?",
                (user["id"],),
            ).fetchone()
            if (
                not identity
                or identity["verified_phone_hash"] != phone_hash
                or not identity["enabled"]
                or not identity["account_enabled"]
            ):
                raise ValueError("password_identity_unavailable")
            proof = c.execute(
                "UPDATE company_phone_codes SET consumed_at=? WHERE challenge_id=? AND phone_hash=? "
                "AND verified=1 AND consumed_at IS NULL AND expires_at>?",
                (now, challenge_id, phone_hash, now),
            )
            if not proof.rowcount:
                raise ValueError("phone_code_invalid")
            c.execute("UPDATE users SET password_hash=? WHERE id=?", (password_hash, user["id"]))
            c.execute(
                "UPDATE company_sessions SET revoked_at=? WHERE member_id IN "
                "(SELECT member_id FROM company_members WHERE user_id=?) AND revoked_at IS NULL",
                (now, user["id"]),
            )
            c.execute(
                "UPDATE company_password_notices SET completed_at=? WHERE user_id=? AND completed_at IS NULL",
                (now, user["id"]),
            )
            return int(user["id"])

    def report_activity(
        self,
        session_id: str,
        user_id: int,
        membership_version: int,
        active_tasks: int,
        *,
        now: int,
    ) -> None:
        if not 0 <= active_tasks <= 100000:
            raise ValueError("activity_invalid")
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            user = c.execute("SELECT disabled FROM users WHERE id=?" + lock, (user_id,)).fetchone()
            session = c.execute(
                "SELECT s.*,m.enabled AS member_enabled,o.membership_version FROM company_sessions s "
                "JOIN company_members m ON m.member_id=s.member_id "
                "JOIN company_user_origins o ON o.user_id=m.user_id "
                "WHERE s.session_id=? AND m.user_id=?",
                (session_id, user_id),
            ).fetchone()
            if (
                not user
                or user["disabled"]
                or not session
                or not session["member_enabled"]
                or session["revoked_at"] is not None
                or session["expires_at"] <= now
                or session["membership_protocol"] < 1
                or session["membership_version"] != membership_version
            ):
                raise ValueError("activity_session_stale")
            c.execute(
                "INSERT INTO company_device_activity(session_id,user_id,membership_version,active_tasks,reported_at) "
                "VALUES (?,?,?,?,?) ON CONFLICT(session_id) DO UPDATE SET "
                "membership_version=excluded.membership_version,active_tasks=excluded.active_tasks,reported_at=excluded.reported_at",
                (session_id, user_id, membership_version, active_tasks, now),
            )

    @staticmethod
    def _task_status(c: Any, user_id: int, now: int) -> dict[str, int]:
        rows = c.execute(
            "SELECT a.active_tasks,a.reported_at FROM company_sessions s "
            "JOIN company_members m ON m.member_id=s.member_id "
            "JOIN company_user_origins o ON o.user_id=m.user_id "
            "LEFT JOIN company_device_activity a ON a.session_id=s.session_id "
            "AND a.membership_version=o.membership_version "
            "WHERE m.user_id=? AND s.revoked_at IS NULL AND s.expires_at>?",
            (user_id, now),
        ).fetchall()
        online_tasks = sum(
            r["active_tasks"]
            for r in rows
            if r["reported_at"] is not None and r["reported_at"] > now - 90
        )
        unknown_devices = sum(
            1 for r in rows if r["reported_at"] is None or r["reported_at"] <= now - 90
        )
        return {"online_tasks": online_tasks, "unknown_devices": unknown_devices}

    def task_status(self, user_id: int, *, now: int) -> dict[str, int]:
        with self.db.connect() as c:
            return self._task_status(c, user_id, now)

    @classmethod
    def _require_quiescent(cls, c: Any, user_id: int, now: int, offline_confirmed: bool) -> None:
        status = cls._task_status(c, user_id, now)
        if status["online_tasks"]:
            raise ValueError("membership_waiting_for_tasks")
        if status["unknown_devices"] and not offline_confirmed:
            raise ValueError("membership_offline_confirmation_required")

    def invite(self, token_hash: str) -> dict[str, Any] | None:
        with self.db.connect() as c:
            row = c.execute(
                "SELECT * FROM company_membership_invites WHERE token_hash=?", (token_hash,)
            ).fetchone()
        return dict(row) if row else None

    def identity_state(self, user_id: int) -> dict[str, Any] | None:
        with self.db.connect() as c:
            row = c.execute(
                "SELECT m.user_id,m.account_id,m.kind,m.member_role,o.origin,o.membership_version,"
                "o.independent_account_id,o.verified_phone_hash IS NOT NULL AS phone_verified,n.requested_at AS password_reset_requested_at "
                "FROM company_members m JOIN company_user_origins o ON o.user_id=m.user_id "
                "LEFT JOIN company_password_notices n ON n.user_id=m.user_id AND n.account_id=m.account_id AND n.completed_at IS NULL "
                "WHERE m.user_id=?",
                (user_id,),
            ).fetchone()
        return dict(row) if row else None

    def ownership_requests(self, user_id: int, *, now: int) -> list[dict[str, Any]]:
        with self.db.connect() as c:
            rows = c.execute(
                "SELECT t.transfer_id,t.source_user_id,t.target_user_id,t.expires_at,"
                "s.username AS source_username,r.username AS target_username "
                "FROM company_ownership_transfers t JOIN users s ON s.id=t.source_user_id "
                "JOIN users r ON r.id=t.target_user_id JOIN company_members m ON m.account_id=t.account_id "
                "WHERE m.user_id=? AND (t.source_user_id=? OR t.target_user_id=?) "
                "AND t.state='pending' AND t.expires_at>? ORDER BY t.created_at",
                (user_id, user_id, user_id, now),
            ).fetchall()
        return [dict(row) for row in rows]

    def managed_members(self, account_id: str, *, now: int) -> list[dict[str, Any]]:
        with self.db.connect() as c:
            rows = c.execute(
                "SELECT m.user_id,m.member_id,u.username,u.display_name,m.kind,m.member_role,m.enabled,"
                "COALESCE(o.origin,'unknown') AS origin,s.last_seen,COALESCE(s.active_sessions,0) AS active_sessions "
                "FROM company_members m JOIN users u ON u.id=m.user_id "
                "LEFT JOIN company_user_origins o ON o.user_id=m.user_id "
                "LEFT JOIN (SELECT member_id,MAX(last_seen) AS last_seen,"
                "SUM(CASE WHEN revoked_at IS NULL AND expires_at>? THEN 1 ELSE 0 END) AS active_sessions "
                "FROM company_sessions GROUP BY member_id) s ON s.member_id=m.member_id "
                "WHERE m.account_id=? ORDER BY m.kind DESC,m.created_at,m.id",
                (now, account_id),
            ).fetchall()
        return [dict(row) for row in rows]

    def set_managed_member_enabled(
        self, account_id: str, actor_user_id: int, target_user_id: int, enabled: bool, *, now: int
    ) -> None:
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            account = c.execute(
                "SELECT enabled,expires_at FROM company_accounts WHERE account_id=?" + lock,
                (account_id,),
            ).fetchone()
            if not account or not account["enabled"] or account["expires_at"] <= now:
                raise ValueError("account_inactive")
            members = {
                row["user_id"]: row
                for row in c.execute(
                    "SELECT m.*,u.disabled FROM company_members m JOIN users u ON u.id=m.user_id "
                    "WHERE m.account_id=? AND m.user_id IN (?,?)",
                    (account_id, actor_user_id, target_user_id),
                ).fetchall()
            }
            actor, target = members.get(actor_user_id), members.get(target_user_id)
            if not actor or not actor["enabled"] or actor["disabled"]:
                raise ValueError("member_manager_required")
            if (
                not target
                or target_user_id == actor_user_id
                or target["kind"] == "owner"
                or (
                    actor["kind"] != "owner"
                    and (actor["member_role"] != "admin" or target["member_role"] != "member")
                )
            ):
                raise ValueError("member_management_forbidden")
            c.execute(
                "UPDATE company_members SET enabled=? WHERE user_id=?",
                (int(enabled), target_user_id),
            )
            if not enabled:
                c.execute(
                    "UPDATE company_sessions SET revoked_at=? WHERE member_id=? AND revoked_at IS NULL",
                    (now, target["member_id"]),
                )

    def register_invited(
        self,
        *,
        token_hash: str,
        username: str,
        password_hash: str,
        challenge_id: str,
        phone_hash: str,
        now: int,
    ) -> int:
        """Consume proof and invitation with identity creation; never create a trial or key."""
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            snapshot = c.execute(
                "SELECT account_id FROM company_membership_invites WHERE token_hash=?",
                (token_hash,),
            ).fetchone()
            if not snapshot:
                raise ValueError("invitation_unavailable")
            account = c.execute(
                "SELECT * FROM company_accounts WHERE account_id=?" + lock,
                (snapshot["account_id"],),
            ).fetchone()
            invite = c.execute(
                "SELECT * FROM company_membership_invites WHERE token_hash=?" + lock, (token_hash,)
            ).fetchone()
            if not invite or invite["state"] != "invited" or invite["expires_at"] <= now:
                raise ValueError("invitation_unavailable")
            if invite["phone_hash"] != phone_hash:
                raise ValueError("invitation_phone_mismatch")
            if (
                invite["identity_origin"] == "company_created"
                and invite["requested_username"] != username
            ):
                raise ValueError("invitation_username_mismatch")
            if (
                not account
                or not account["enabled"]
                or account["expires_at"] <= now
                or account["archived_at"]
            ):
                raise ValueError("target_account_inactive")
            if not c.execute(
                "SELECT 1 FROM company_model_keys k JOIN company_model_grants g "
                "ON g.account_id=k.account_id WHERE k.account_id=? AND k.enabled=1 "
                "AND k.lifecycle='bound' AND g.enabled=1 AND g.expires_at>? AND g.token_allowance>0 "
                "AND EXISTS(SELECT 1 FROM company_model_publication WHERE singleton=1)",
                (account["account_id"], now),
            ).fetchone():
                raise ValueError("target_model_unavailable")
            if c.execute(
                "SELECT 1 FROM company_user_origins WHERE verified_phone_hash=?", (phone_hash,)
            ).fetchone():
                raise ValueError("existing_account_requires_login")
            consumed = c.execute(
                "UPDATE company_phone_codes SET consumed_at=? WHERE challenge_id=? AND phone_hash=? "
                "AND verified=1 AND consumed_at IS NULL AND expires_at>?",
                (now, challenge_id, phone_hash, now),
            )
            if not consumed.rowcount:
                raise ValueError("phone_code_invalid")
            uid = insert_returning_id(
                c,
                "INSERT INTO users(username,password_hash,role,display_name,disabled,created_at) "
                "VALUES (?,?,'user',?,0,?)",
                (username, password_hash, username, now),
            )
            seat = c.execute(
                "SELECT COALESCE(MAX(seat),1)+1 AS seat FROM company_members WHERE account_id=?",
                (account["account_id"],),
            ).fetchone()["seat"]
            c.execute(
                "INSERT INTO company_members(member_id,account_id,user_id,kind,seat,created_at) "
                "VALUES (?,?,?,'member',?,?)",
                (new_ulid(), account["account_id"], uid, seat, now),
            )
            c.execute(
                "INSERT INTO company_user_origins(user_id,origin,evidence,verified_phone_hash,recorded_at) "
                "VALUES (?,?,?,?,?)",
                (
                    uid,
                    invite["identity_origin"],
                    "company_invitation_self_password"
                    if invite["identity_origin"] == "company_created"
                    else "invited_self_registration",
                    phone_hash,
                    now,
                ),
            )
            c.execute(
                "UPDATE company_membership_invites SET state='completed',accepted_user_id=?,"
                "accepted_at=?,completed_at=?,accepted_membership_version=0 WHERE invite_id=?",
                (uid, now, now, invite["invite_id"]),
            )
            return uid

    def bind_verified_phone(
        self, user_id: int, challenge_id: str, phone_hash: str, *, now: int
    ) -> None:
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            user = c.execute("SELECT disabled FROM users WHERE id=?" + lock, (user_id,)).fetchone()
            if not user or user["disabled"]:
                raise ValueError("membership_unavailable")
            origin = c.execute(
                "SELECT verified_phone_hash FROM company_user_origins WHERE user_id=?", (user_id,)
            ).fetchone()
            if not origin:
                raise ValueError("membership_origin_unknown")
            if origin["verified_phone_hash"] and origin["verified_phone_hash"] != phone_hash:
                raise ValueError("phone_change_requires_recovery")
            if c.execute(
                "SELECT 1 FROM company_user_origins WHERE verified_phone_hash=? AND user_id<>?",
                (phone_hash, user_id),
            ).fetchone():
                raise ValueError("phone_already_bound")
            consumed = c.execute(
                "UPDATE company_phone_codes SET consumed_at=? WHERE challenge_id=? AND phone_hash=? "
                "AND verified=1 AND consumed_at IS NULL AND expires_at>?",
                (now, challenge_id, phone_hash, now),
            )
            if not consumed.rowcount:
                raise ValueError("phone_code_invalid")
            c.execute(
                "UPDATE company_user_origins SET verified_phone_hash=? WHERE user_id=?",
                (phone_hash, user_id),
            )

    def set_member_role(
        self, account_id: str, actor_user_id: int, target_user_id: int, role: str, *, now: int
    ) -> None:
        if role not in ("member", "admin"):
            raise ValueError("member_role_invalid")
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            account = c.execute(
                "SELECT enabled,expires_at FROM company_accounts WHERE account_id=?" + lock,
                (account_id,),
            ).fetchone()
            if not account or not account["enabled"] or account["expires_at"] <= now:
                raise ValueError("account_inactive")
            actor = c.execute(
                "SELECT m.kind,m.enabled,u.disabled FROM company_members m JOIN users u ON u.id=m.user_id "
                "WHERE m.account_id=? AND m.user_id=?",
                (account_id, actor_user_id),
            ).fetchone()
            if not actor or actor["kind"] != "owner" or not actor["enabled"] or actor["disabled"]:
                raise ValueError("owner_required")
            result = c.execute(
                "UPDATE company_members SET member_role=? "
                "WHERE account_id=? AND user_id=? AND kind='member' AND user_id<>?",
                (role, account_id, target_user_id, actor_user_id),
            )
            if not result.rowcount:
                raise ValueError("member_unavailable")
            c.execute(
                "UPDATE company_sessions SET revoked_at=? WHERE member_id IN "
                "(SELECT member_id FROM company_members WHERE user_id=?) AND revoked_at IS NULL",
                (now, target_user_id),
            )

    def request_ownership(
        self,
        account_id: str,
        source_user_id: int,
        target_user_id: int,
        *,
        transfer_id: str,
        now: int,
    ) -> None:
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            account = c.execute(
                "SELECT enabled,expires_at FROM company_accounts WHERE account_id=?" + lock,
                (account_id,),
            ).fetchone()
            if not account or not account["enabled"] or account["expires_at"] <= now:
                raise ValueError("account_inactive")
            members = {
                r["user_id"]: r
                for r in c.execute(
                    "SELECT m.*,u.disabled FROM company_members m JOIN users u ON u.id=m.user_id "
                    "WHERE m.account_id=? AND m.user_id IN (?,?)",
                    (account_id, source_user_id, target_user_id),
                ).fetchall()
            }
            source, target = members.get(source_user_id), members.get(target_user_id)
            if (
                not source
                or source["kind"] != "owner"
                or not source["enabled"]
                or source["disabled"]
            ):
                raise ValueError("owner_required")
            if (
                not target
                or target["kind"] != "member"
                or not target["enabled"]
                or target["disabled"]
            ):
                raise ValueError("successor_unavailable")
            c.execute(
                "UPDATE company_ownership_transfers SET state='expired' "
                "WHERE account_id=? AND state='pending' AND expires_at<=?",
                (account_id, now),
            )
            if c.execute(
                "SELECT 1 FROM company_ownership_transfers WHERE account_id=? AND state='pending'",
                (account_id,),
            ).fetchone():
                raise ValueError("ownership_transfer_pending")
            c.execute(
                "INSERT INTO company_ownership_transfers(transfer_id,account_id,source_user_id,"
                "target_user_id,created_at,expires_at) VALUES (?,?,?,?,?,?)",
                (transfer_id, account_id, source_user_id, target_user_id, now, now + 86400),
            )

    def accept_ownership(self, transfer_id: str, target_user_id: int, *, now: int) -> None:
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            transfer = c.execute(
                "SELECT * FROM company_ownership_transfers WHERE transfer_id=?", (transfer_id,)
            ).fetchone()
            if not transfer or transfer["target_user_id"] != target_user_id:
                raise ValueError("ownership_transfer_unavailable")
            # Match membership changes' lock order: user(s), then account, then operation.
            for uid in sorted({transfer["source_user_id"], target_user_id}):
                user = c.execute("SELECT disabled FROM users WHERE id=?" + lock, (uid,)).fetchone()
                if not user or user["disabled"]:
                    raise ValueError("member_unavailable")
            account = c.execute(
                "SELECT * FROM company_accounts WHERE account_id=?" + lock,
                (transfer["account_id"],),
            ).fetchone()
            transfer = c.execute(
                "SELECT * FROM company_ownership_transfers WHERE transfer_id=?" + lock,
                (transfer_id,),
            ).fetchone()
            if transfer["state"] == "completed":
                return
            if transfer["state"] != "pending" or transfer["expires_at"] <= now:
                raise ValueError("ownership_transfer_unavailable")
            if not account or not account["enabled"] or account["expires_at"] <= now:
                raise ValueError("account_inactive")
            members = {
                r["user_id"]: r
                for r in c.execute(
                    "SELECT * FROM company_members WHERE account_id=? AND user_id IN (?,?)",
                    (transfer["account_id"], transfer["source_user_id"], target_user_id),
                ).fetchall()
            }
            source, target = members.get(transfer["source_user_id"]), members.get(target_user_id)
            if not source or source["kind"] != "owner" or not source["enabled"]:
                raise ValueError("owner_required")
            if not target or target["kind"] != "member" or not target["enabled"]:
                raise ValueError("successor_unavailable")
            seat = c.execute(
                "SELECT COALESCE(MAX(seat),1)+1 AS seat FROM company_members WHERE account_id=?",
                (transfer["account_id"],),
            ).fetchone()["seat"]
            c.execute(
                "UPDATE company_members SET kind='member',member_role='member',seat=? WHERE user_id=?",
                (seat, transfer["source_user_id"]),
            )
            c.execute(
                "UPDATE company_members SET kind='owner',member_role='member',seat=1 WHERE user_id=?",
                (target_user_id,),
            )
            for uid in (transfer["source_user_id"], target_user_id):
                c.execute(
                    "UPDATE company_user_origins SET membership_version=membership_version+1 WHERE user_id=?",
                    (uid,),
                )
                c.execute(
                    "UPDATE company_sessions SET revoked_at=? WHERE member_id IN "
                    "(SELECT member_id FROM company_members WHERE user_id=?) AND revoked_at IS NULL",
                    (now, uid),
                )
                c.execute(
                    "UPDATE company_membership_invites SET state='revoked' WHERE accepted_user_id=? AND state='accepted'",
                    (uid,),
                )
            c.execute(
                "UPDATE company_ownership_transfers SET state='completed',completed_at=? WHERE transfer_id=?",
                (now, transfer_id),
            )

    def create_invite(
        self,
        *,
        invite_id: str,
        token_hash: str,
        account_id: str,
        actor_user_id: int,
        phone_hash: str,
        now: int,
        requested_username: str | None = None,
    ) -> None:
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            account = c.execute(
                "SELECT enabled,expires_at,archived_at FROM company_accounts WHERE account_id=?"
                + lock,
                (account_id,),
            ).fetchone()
            if (
                not account
                or not account["enabled"]
                or account["expires_at"] <= now
                or account["archived_at"]
            ):
                raise ValueError("account_inactive")
            actor = c.execute(
                "SELECT m.kind,m.member_role,m.enabled,u.disabled FROM company_members m "
                "JOIN users u ON u.id=m.user_id WHERE m.account_id=? AND m.user_id=?",
                (account_id, actor_user_id),
            ).fetchone()
            if (
                not actor
                or not actor["enabled"]
                or actor["disabled"]
                or (actor["kind"] != "owner" and actor["member_role"] != "admin")
            ):
                raise ValueError("member_manager_required")
            if requested_username is not None:
                if (
                    not requested_username.strip()
                    or requested_username != requested_username.strip()
                    or len(requested_username) > 64
                ):
                    raise ValueError("username_invalid")
                if c.execute(
                    "SELECT 1 FROM users WHERE username=?", (requested_username,)
                ).fetchone():
                    raise ValueError("registration_identity_conflict")
                if c.execute(
                    "SELECT 1 FROM company_user_origins WHERE verified_phone_hash=?", (phone_hash,)
                ).fetchone():
                    raise ValueError("existing_account_requires_login")
            c.execute(
                "INSERT INTO company_membership_invites(invite_id,token_hash,account_id,"
                "actor_user_id,phone_hash,created_at,expires_at,identity_origin,requested_username) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    invite_id,
                    token_hash,
                    account_id,
                    actor_user_id,
                    phone_hash,
                    now,
                    now + 86400,
                    "company_created" if requested_username is not None else "personal",
                    requested_username,
                ),
            )

    def accept_invite(self, token_hash: str, user_id: int, *, now: int) -> dict[str, Any]:
        """Reserve once for a verified identity; viewing an invitation never calls this."""
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            # One user lock serializes different invitations for the same person on PostgreSQL.
            user = c.execute(
                "SELECT id,disabled FROM users WHERE id=?" + lock, (user_id,)
            ).fetchone()
            if not user or user["disabled"]:
                raise ValueError("invitation_identity_unavailable")
            row = c.execute(
                "SELECT * FROM company_membership_invites WHERE token_hash=?" + lock,
                (token_hash,),
            ).fetchone()
            if not row:
                raise ValueError("invitation_unavailable")
            if row["identity_origin"] == "company_created":
                raise ValueError("invitation_new_identity_required")
            if row["state"] in ("accepted", "completed") and row["accepted_user_id"] == user_id:
                return dict(row)
            if row["state"] != "invited" or row["expires_at"] <= now:
                raise ValueError("invitation_unavailable")
            origin = c.execute(
                "SELECT o.verified_phone_hash,o.membership_version,o.origin,m.account_id "
                "FROM company_user_origins o LEFT JOIN company_members m ON m.user_id=o.user_id "
                "WHERE o.user_id=?",
                (user_id,),
            ).fetchone()
            if not origin or origin["verified_phone_hash"] != row["phone_hash"]:
                raise ValueError("invitation_phone_mismatch")
            if origin["origin"] != "personal":
                raise ValueError("membership_origin_not_personal")
            if c.execute(
                "SELECT 1 FROM company_membership_invites WHERE accepted_user_id=? AND state='accepted'",
                (user_id,),
            ).fetchone():
                raise ValueError("membership_change_pending")
            c.execute(
                "UPDATE company_membership_invites SET state='accepted',accepted_user_id=?,"
                "accepted_at=?,accepted_source_id=?,accepted_membership_version=? WHERE invite_id=?",
                (
                    user_id,
                    now,
                    origin["account_id"],
                    origin["membership_version"],
                    row["invite_id"],
                ),
            )
            return {
                **dict(row),
                "state": "accepted",
                "accepted_user_id": user_id,
                "accepted_at": now,
                "accepted_source_id": origin["account_id"],
                "accepted_membership_version": origin["membership_version"],
            }

    def revoke_invite(self, invite_id: str, account_id: str) -> bool:
        with self.db.transaction() as c:
            result = c.execute(
                "UPDATE company_membership_invites SET state='revoked' "
                "WHERE invite_id=? AND account_id=? AND state IN ('invited','accepted')",
                (invite_id, account_id),
            )
            return bool(result.rowcount)

    def managed_invites(self, account_id: str, *, now: int) -> list[dict[str, Any]]:
        with self.db.connect() as c:
            rows = c.execute(
                "SELECT i.invite_id,i.created_at,i.expires_at,i.identity_origin,i.requested_username,"
                "CASE WHEN i.state='invited' AND i.expires_at<=? THEN 'expired' ELSE i.state END AS state,"
                "a.username AS inviter_username,u.username AS accepted_username "
                "FROM company_membership_invites i JOIN users a ON a.id=i.actor_user_id "
                "LEFT JOIN users u ON u.id=i.accepted_user_id WHERE i.account_id=? "
                "ORDER BY i.created_at DESC,i.invite_id DESC LIMIT 100",
                (now, account_id),
            ).fetchall()
        return [dict(row) for row in rows]

    def revoke_managed_invite(
        self, invite_id: str, account_id: str, actor_user_id: int, *, now: int
    ) -> None:
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            account = c.execute(
                "SELECT enabled,expires_at FROM company_accounts WHERE account_id=?" + lock,
                (account_id,),
            ).fetchone()
            actor = c.execute(
                "SELECT m.kind,m.member_role,m.enabled,u.disabled FROM company_members m "
                "JOIN users u ON u.id=m.user_id WHERE m.account_id=? AND m.user_id=?",
                (account_id, actor_user_id),
            ).fetchone()
            if not account or not account["enabled"] or account["expires_at"] <= now:
                raise ValueError("account_inactive")
            if (
                not actor
                or not actor["enabled"]
                or actor["disabled"]
                or (actor["kind"] != "owner" and actor["member_role"] != "admin")
            ):
                raise ValueError("member_manager_required")
            invite = c.execute(
                "SELECT state FROM company_membership_invites WHERE invite_id=? AND account_id=?"
                + lock,
                (invite_id, account_id),
            ).fetchone()
            if not invite or invite["state"] not in {"invited", "accepted", "revoked"}:
                raise ValueError("invitation_unavailable")
            c.execute(
                "UPDATE company_membership_invites SET state='revoked' WHERE invite_id=? AND account_id=?",
                (invite_id, account_id),
            )

    def pending_invitation(self, user_id: int) -> dict[str, Any] | None:
        with self.db.connect() as c:
            row = c.execute(
                "SELECT i.invite_id,i.accepted_at,i.account_id AS target_account_id,a.name AS customer_name "
                "FROM company_membership_invites i JOIN company_accounts a ON a.account_id=i.account_id "
                "WHERE i.accepted_user_id=? AND i.state='accepted'",
                (user_id,),
            ).fetchone()
            return dict(row) if row else None

    def cancel_accepted_invitation(self, user_id: int, invite_id: str, *, now: int) -> None:
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            user = c.execute(
                "SELECT id,disabled FROM users WHERE id=?" + lock, (user_id,)
            ).fetchone()
            if not user or user["disabled"]:
                raise ValueError("invitation_identity_unavailable")
            invite = c.execute(
                "SELECT state,accepted_user_id FROM company_membership_invites WHERE invite_id=?"
                + lock,
                (invite_id,),
            ).fetchone()
            if (
                not invite
                or invite["accepted_user_id"] != user_id
                or invite["state"] not in ("accepted", "revoked")
            ):
                raise ValueError("invitation_unavailable")
            if invite["state"] == "revoked":
                return
            c.execute(
                "UPDATE company_membership_invites SET state='revoked' WHERE invite_id=?",
                (invite_id,),
            )
            c.execute(
                "INSERT INTO audit_log(ts,actor,action,target) VALUES (?,?,?,?)",
                (now, str(user_id), "company.membership.invitation.cancel", invite_id),
            )

    def transfer(
        self,
        token_hash: str | None,
        user_id: int,
        *,
        now: int,
        archive_confirmed: bool,
        offline_confirmed: bool = False,
        invite_id: str | None = None,
    ) -> dict[str, Any]:
        """Commit an accepted transfer after the service has resolved active/offline tasks."""
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            user = c.execute(
                "SELECT id,disabled FROM users WHERE id=?" + lock, (user_id,)
            ).fetchone()
            if not user or user["disabled"]:
                raise ValueError("invitation_identity_unavailable")
            invite = c.execute(
                "SELECT * FROM company_membership_invites WHERE "
                + ("invite_id=?" if invite_id is not None else "token_hash=?"),
                (invite_id if invite_id is not None else token_hash,),
            ).fetchone()
            if not invite or invite["accepted_user_id"] != user_id:
                raise ValueError("invitation_unavailable")
            if invite["state"] == "completed":
                return dict(invite)
            if invite["state"] != "accepted":
                raise ValueError("invitation_unavailable")
            origin = c.execute(
                "SELECT * FROM company_user_origins WHERE user_id=?", (user_id,)
            ).fetchone()
            if not origin or origin["origin"] != "personal":
                raise ValueError("membership_origin_not_personal")
            member = c.execute(
                "SELECT * FROM company_members WHERE user_id=?", (user_id,)
            ).fetchone()
            if not member or not member["enabled"]:
                raise ValueError("membership_unavailable")
            if (
                member["account_id"] != invite["accepted_source_id"]
                or origin["membership_version"] != invite["accepted_membership_version"]
            ):
                raise ValueError("membership_changed_since_acceptance")
            source_id, target_id = member["account_id"], invite["account_id"]
            # Deterministic account locks also serialize opposite-direction transfers.
            accounts = {}
            for aid in sorted({source_id, target_id}):
                row = c.execute(
                    "SELECT * FROM company_accounts WHERE account_id=?" + lock, (aid,)
                ).fetchone()
                if not row:
                    raise ValueError("account_missing")
                accounts[aid] = row
            invite = c.execute(
                "SELECT * FROM company_membership_invites WHERE invite_id=?" + lock,
                (invite["invite_id"],),
            ).fetchone()
            if not invite or invite["state"] != "accepted" or invite["accepted_user_id"] != user_id:
                raise ValueError("invitation_unavailable")
            target = accounts[target_id]
            if not target["enabled"] or target["expires_at"] <= now or target["archived_at"]:
                raise ValueError("target_account_inactive")
            if not accounts[source_id]["enabled"]:
                raise ValueError("source_account_inactive")
            if not c.execute(
                "SELECT 1 FROM company_model_keys k JOIN company_model_grants g "
                "ON g.account_id=k.account_id WHERE k.account_id=? AND k.enabled=1 "
                "AND k.lifecycle='bound' AND g.enabled=1 AND g.expires_at>? "
                "AND g.token_allowance>0 AND EXISTS(SELECT 1 FROM company_model_publication WHERE singleton=1)",
                (target_id, now),
            ).fetchone():
                raise ValueError("target_model_unavailable")
            if source_id != target_id:
                self._require_quiescent(c, user_id, now, offline_confirmed)
                others = c.execute(
                    "SELECT 1 FROM company_members WHERE account_id=? AND user_id<>? LIMIT 1",
                    (source_id, user_id),
                ).fetchone()
                if member["kind"] == "owner" and others:
                    raise ValueError("ownership_transfer_required")
                if not others and not archive_confirmed:
                    raise ValueError("source_archive_confirmation_required")
                seat = c.execute(
                    "SELECT COALESCE(MAX(seat),1)+1 AS seat FROM company_members WHERE account_id=?",
                    (target_id,),
                ).fetchone()["seat"]
                c.execute(
                    "UPDATE company_members SET account_id=?,kind='member',member_role='member',seat=? WHERE user_id=?",
                    (target_id, seat, user_id),
                )
                c.execute(
                    "UPDATE company_user_origins SET membership_version=membership_version+1 WHERE user_id=?",
                    (user_id,),
                )
                c.execute(
                    "INSERT INTO company_membership_history(change_id,user_id,source_account_id,"
                    "target_account_id,reason,origin_snapshot,accepted_at,executed_at,membership_version,offline_confirmed) "
                    "VALUES (?,?,?,?,'invitation',?,?,?,?,?)",
                    (
                        invite["invite_id"],
                        user_id,
                        source_id,
                        target_id,
                        origin["origin"],
                        invite["accepted_at"],
                        now,
                        origin["membership_version"] + 1,
                        int(offline_confirmed),
                    ),
                )
                c.execute(
                    "UPDATE company_sessions SET revoked_at=? WHERE member_id=? AND revoked_at IS NULL",
                    (now, member["member_id"]),
                )
                if not others:
                    c.execute(
                        "UPDATE company_accounts SET enabled=0,archived_at=?,updated_at=? WHERE account_id=?",
                        (now, now, source_id),
                    )
                    c.execute(
                        "UPDATE company_model_keys SET lifecycle='pending_retirement',updated_at=? "
                        "WHERE account_id=? AND lifecycle='bound'",
                        (now, source_id),
                    )
            c.execute(
                "UPDATE company_membership_invites SET state='completed',completed_at=? WHERE invite_id=?",
                (now, invite["invite_id"]),
            )
            return {**dict(invite), "state": "completed", "completed_at": now}

    def exit_team(
        self,
        user_id: int,
        *,
        change_id: str,
        expected_version: int,
        new_account_id: str,
        now: int,
        offline_confirmed: bool = False,
    ) -> dict[str, Any]:
        """Restore independent identity without allocating a key or renewing an entitlement."""
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            user = c.execute(
                "SELECT id,username,disabled FROM users WHERE id=?" + lock, (user_id,)
            ).fetchone()
            if not user or user["disabled"]:
                raise ValueError("membership_unavailable")
            previous = c.execute(
                "SELECT * FROM company_membership_history WHERE change_id=?", (change_id,)
            ).fetchone()
            if previous:
                if previous["user_id"] != user_id or previous["reason"] != "exit":
                    raise ValueError("membership_change_conflict")
                return dict(previous)
            origin = c.execute(
                "SELECT * FROM company_user_origins WHERE user_id=?", (user_id,)
            ).fetchone()
            if not origin or origin["origin"] != "personal":
                raise ValueError("membership_origin_not_personal")
            if origin["membership_version"] != expected_version:
                raise ValueError("membership_changed_since_acceptance")
            member = c.execute(
                "SELECT * FROM company_members WHERE user_id=?", (user_id,)
            ).fetchone()
            if not member or not member["enabled"]:
                raise ValueError("membership_unavailable")
            source_id = member["account_id"]
            target_id = origin["independent_account_id"] or new_account_id
            if source_id == target_id:
                raise ValueError("already_independent")
            self._require_quiescent(c, user_id, now, offline_confirmed)
            if origin["independent_account_id"] is None:
                c.execute(
                    "INSERT INTO company_accounts(account_id,name,expires_at,created_at,updated_at) "
                    "VALUES (?,?,0,?,?)",
                    (target_id, user["username"], now, now),
                )
            accounts = {}
            for aid in sorted({source_id, target_id}):
                row = c.execute(
                    "SELECT * FROM company_accounts WHERE account_id=?" + lock, (aid,)
                ).fetchone()
                if not row:
                    raise ValueError("account_missing")
                accounts[aid] = row
            if not accounts[source_id]["enabled"]:
                raise ValueError("source_account_inactive")
            if not accounts[target_id]["enabled"] and not accounts[target_id]["archived_at"]:
                raise ValueError("independent_account_disabled")
            if c.execute(
                "SELECT 1 FROM company_members WHERE account_id=? LIMIT 1", (target_id,)
            ).fetchone():
                raise ValueError("independent_account_has_members")
            others = c.execute(
                "SELECT 1 FROM company_members WHERE account_id=? AND user_id<>? LIMIT 1",
                (source_id, user_id),
            ).fetchone()
            if member["kind"] == "owner" and others:
                raise ValueError("ownership_transfer_required")
            c.execute(
                "UPDATE company_accounts SET enabled=1,archived_at=NULL,updated_at=? WHERE account_id=?",
                (now, target_id),
            )
            # Existing allowance must be reconciled before company model restoration.
            c.execute(
                "UPDATE company_model_grants SET enabled=0,reconciliation_required=1,"
                "reconciliation_ceiling=token_allowance WHERE account_id=?",
                (target_id,),
            )
            c.execute(
                "UPDATE company_members SET account_id=?,kind='owner',member_role='member',seat=1 WHERE user_id=?",
                (target_id, user_id),
            )
            c.execute(
                "UPDATE company_user_origins SET independent_account_id=?,membership_version=membership_version+1 "
                "WHERE user_id=?",
                (target_id, user_id),
            )
            c.execute(
                "UPDATE company_sessions SET revoked_at=? WHERE member_id=? AND revoked_at IS NULL",
                (now, member["member_id"]),
            )
            c.execute(
                "UPDATE company_membership_invites SET state='revoked' WHERE accepted_user_id=? AND state='accepted'",
                (user_id,),
            )
            if not others:
                c.execute(
                    "UPDATE company_accounts SET enabled=0,archived_at=?,updated_at=? WHERE account_id=?",
                    (now, now, source_id),
                )
                c.execute(
                    "UPDATE company_model_keys SET lifecycle='pending_retirement',updated_at=? "
                    "WHERE account_id=? AND lifecycle='bound'",
                    (now, source_id),
                )
            c.execute(
                "INSERT INTO company_membership_history(change_id,user_id,source_account_id,"
                "target_account_id,reason,origin_snapshot,accepted_at,executed_at,membership_version,offline_confirmed) "
                "VALUES (?,?,?,?,'exit',?,?,?,?,?)",
                (
                    change_id,
                    user_id,
                    source_id,
                    target_id,
                    origin["origin"],
                    now,
                    now,
                    expected_version + 1,
                    int(offline_confirmed),
                ),
            )
            return dict(
                c.execute(
                    "SELECT * FROM company_membership_history WHERE change_id=?", (change_id,)
                ).fetchone()
            )
