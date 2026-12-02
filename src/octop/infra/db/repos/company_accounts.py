"""Company software entitlements, membership seats and revocable device sessions."""

from __future__ import annotations

import hmac
from typing import Any

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import insert_returning_id, now_ts
from octop.infra.db.repos.company_key_history import record_key_binding
from octop.infra.utils.ulid import new_ulid


class CompanyAccountRepo:
    def __init__(self, db: DatabasePool) -> None:
        self.db = db

    def has_members(self) -> bool:
        with self.db.connect() as c:
            if self.db.dialect == "postgresql":
                exists = c.execute("SELECT to_regclass('company_members')").fetchone()[0]
            else:
                exists = c.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='company_members'"
                ).fetchone()
            if not exists:
                return False
            return c.execute("SELECT 1 FROM company_members LIMIT 1").fetchone() is not None

    def revoke_all_sessions(self) -> None:
        with self.db.transaction() as c:
            c.execute(
                "UPDATE company_sessions SET revoked_at=? WHERE revoked_at IS NULL", (now_ts(),)
            )

    def accounts(self) -> list[dict[str, Any]]:
        with self.db.connect() as c:
            rows = c.execute(
                "SELECT * FROM company_accounts ORDER BY created_at DESC,id DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def account(self, account_id: str) -> dict[str, Any] | None:
        with self.db.connect() as c:
            row = c.execute(
                "SELECT * FROM company_accounts WHERE account_id=?", (account_id,)
            ).fetchone()
        return dict(row) if row else None

    def member(self, user_id: int) -> dict[str, Any] | None:
        with self.db.connect() as c:
            row = c.execute("SELECT * FROM company_members WHERE user_id=?", (user_id,)).fetchone()
        return dict(row) if row else None

    def members(self, account_id: str) -> list[dict[str, Any]]:
        with self.db.connect() as c:
            rows = c.execute(
                "SELECT m.*,u.username,u.display_name,COALESCE(o.origin,'unknown') AS origin "
                "FROM company_members m JOIN users u ON u.id=m.user_id "
                "LEFT JOIN company_user_origins o ON o.user_id=m.user_id "
                "WHERE m.account_id=? ORDER BY m.kind DESC,m.created_at,m.id",
                (account_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def provision(
        self,
        *,
        account_id: str,
        name: str,
        contact: str,
        expires_at: int,
        username: str,
        password_hash: str,
        display_name: str,
        owner: bool,
        trial: bool = False,
        initial_grant: tuple[str, int] | None = None,
        phone_verification: tuple[str, str] | None = None,
        require_model_key: bool = False,
    ) -> str:
        member_id = new_ulid()
        now = now_ts()
        with self.db.transaction() as c:
            if owner:
                model_key = None
                if require_model_key:
                    publication = c.execute(
                        "SELECT version FROM company_model_publication WHERE singleton=1"
                    ).fetchone()
                    if not publication:
                        raise ValueError("model_registration_unavailable")
                    lock = " FOR UPDATE SKIP LOCKED" if self.db.dialect == "postgresql" else ""
                    model_key = c.execute(
                        "SELECT key_id FROM company_model_keys WHERE account_id IS NULL AND enabled=1 "
                        "AND lifecycle='available' ORDER BY id LIMIT 1" + lock
                    ).fetchone()
                    if model_key is None:
                        raise ValueError("model_registration_unavailable")
                if phone_verification is not None:
                    if self.db.dialect == "postgresql":
                        c.execute("LOCK TABLE company_phone_trials IN SHARE ROW EXCLUSIVE MODE")
                    challenge_id, phone_hash = phone_verification
                    if c.execute(
                        "SELECT 1 FROM company_phone_trials WHERE phone_hash=?", (phone_hash,)
                    ).fetchone():
                        raise ValueError("phone_trial_used")
                    consumed = c.execute(
                        "UPDATE company_phone_codes SET consumed_at=? WHERE challenge_id=? AND phone_hash=? "
                        "AND verified=1 AND consumed_at IS NULL AND expires_at>?",
                        (now, challenge_id, phone_hash, now),
                    )
                    if not consumed.rowcount:
                        raise ValueError("phone_code_invalid")
                    c.execute(
                        "INSERT INTO company_phone_trials(phone_hash,account_id,claimed_at) VALUES (?,?,?)",
                        (phone_hash, account_id, now),
                    )
                c.execute(
                    "INSERT INTO company_accounts(account_id,name,contact,expires_at,created_at,updated_at,trial_expires_at) VALUES (?,?,?,?,?,?,?)",
                    (
                        account_id,
                        name,
                        contact,
                        expires_at,
                        now,
                        now,
                        expires_at if trial else None,
                    ),
                )
                seat = 1
                if model_key is not None:
                    c.execute(
                        "UPDATE company_model_keys SET account_id=?,lifecycle='bound',updated_at=? WHERE key_id=?",
                        (account_id, now, model_key["key_id"]),
                    )
                if initial_grant is not None:
                    phase, allowance = initial_grant
                    c.execute(
                        "INSERT INTO company_model_grants(account_id,phase,token_allowance,starts_at,"
                        "expires_at,first_purchase_at) VALUES (?,?,?,?,?,?)",
                        (
                            account_id,
                            phase,
                            allowance,
                            now,
                            expires_at,
                            now if phase == "paid" else None,
                        ),
                    )
            else:
                suffix = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
                if not c.execute(
                    "SELECT account_id FROM company_accounts WHERE account_id=?" + suffix,
                    (account_id,),
                ).fetchone():
                    raise ValueError("account_missing")
                occupied = {
                    r["seat"]
                    for r in c.execute(
                        "SELECT seat FROM company_members WHERE account_id=?", (account_id,)
                    ).fetchall()
                }
                seat = max((n for n in occupied if n is not None), default=1) + 1
            uid = insert_returning_id(
                c,
                "INSERT INTO users(username,password_hash,role,display_name,disabled,created_at) VALUES (?,?, 'user',?,0,?)",
                (username, password_hash, display_name, now),
            )
            c.execute(
                "INSERT INTO company_members(member_id,account_id,user_id,kind,seat,created_at) VALUES (?,?,?,?,?,?)",
                (member_id, account_id, uid, "owner" if owner else "member", seat, now),
            )
            if owner and model_key is not None:
                record_key_binding(c, model_key["key_id"], account_id, now)
            c.execute(
                "INSERT INTO company_user_origins(user_id,origin,evidence,independent_account_id,"
                "verified_phone_hash,recorded_at) VALUES (?,?,?,?,?,?)",
                (
                    uid,
                    "personal" if trial else "company_created",
                    "self_registration" if trial else "operator_or_team_creation",
                    account_id if trial else None,
                    phone_verification[1] if phone_verification else None,
                    now,
                ),
            )
        return member_id

    def reserve_phone_code(
        self,
        *,
        challenge_id: str,
        phone_hash: str,
        source_hash: str,
        code_hash: str,
        now: int,
        expires_at: int,
    ) -> None:
        with self.db.transaction() as c:
            if self.db.dialect == "postgresql":
                c.execute("LOCK TABLE company_phone_codes IN SHARE ROW EXCLUSIVE MODE")
            c.execute("DELETE FROM company_phone_codes WHERE created_at<?", (now - 86400,))
            phone_rows = c.execute(
                "SELECT created_at FROM company_phone_codes WHERE phone_hash=?", (phone_hash,)
            ).fetchall()
            source_count = c.execute(
                "SELECT COUNT(*) FROM company_phone_codes WHERE source_hash=? AND created_at>?",
                (source_hash, now - 3600),
            ).fetchone()[0]
            if (
                len(phone_rows) >= 10
                or source_count >= 30
                or any(r["created_at"] > now - 60 for r in phone_rows)
            ):
                raise ValueError("phone_code_rate_limited")
            c.execute(
                "INSERT INTO company_phone_codes(challenge_id,phone_hash,source_hash,code_hash,created_at,expires_at) "
                "VALUES (?,?,?,?,?,?)",
                (challenge_id, phone_hash, source_hash, code_hash, now, expires_at),
            )

    def verify_phone_code(
        self, challenge_id: str, phone_hash: str, code_hash: str, now: int
    ) -> bool:
        with self.db.transaction() as c:
            suffix = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            row = c.execute(
                "SELECT * FROM company_phone_codes WHERE challenge_id=?" + suffix, (challenge_id,)
            ).fetchone()
            if (
                not row
                or row["phone_hash"] != phone_hash
                or row["consumed_at"] is not None
                or row["expires_at"] <= now
                or row["attempts"] >= 5
            ):
                return False
            valid = hmac.compare_digest(str(row["code_hash"]), code_hash)
            c.execute(
                "UPDATE company_phone_codes SET attempts=attempts+1,verified=? WHERE challenge_id=?",
                (int(valid), challenge_id),
            )
            return valid

    def cancel_phone_code(self, challenge_id: str) -> None:
        with self.db.transaction() as c:
            c.execute(
                "UPDATE company_phone_codes SET expires_at=0 WHERE challenge_id=?", (challenge_id,)
            )

    def update_account(
        self,
        account_id: str,
        *,
        name: str,
        contact: str,
        expires_at: int,
        enabled: bool,
        activate: bool = False,
        first_purchase_allowance: int | None = None,
    ) -> None:
        with self.db.transaction() as c:
            c.execute(
                "UPDATE company_accounts SET name=?,contact=?,expires_at=?,enabled=?,updated_at=?,"
                "activated_at=CASE WHEN ? THEN COALESCE(activated_at,?) ELSE activated_at END WHERE account_id=?",
                (name, contact, expires_at, int(enabled), now_ts(), activate, now_ts(), account_id),
            )
            if enabled and expires_at > now_ts():
                c.execute(
                    "UPDATE company_activation_requests SET resolved_at=? WHERE account_id=? AND resolved_at IS NULL",
                    (now_ts(), account_id),
                )
            if activate and first_purchase_allowance is not None:
                c.execute(
                    "INSERT INTO company_model_grants(account_id,phase,token_allowance,starts_at,"
                    "expires_at,first_purchase_at,enabled) VALUES (?,'paid',?,?,?,?,1) "
                    "ON CONFLICT(account_id) DO UPDATE SET phase='paid',"
                    "token_allowance=excluded.token_allowance,starts_at=excluded.starts_at,"
                    "expires_at=excluded.expires_at,first_purchase_at=excluded.first_purchase_at,enabled=1 "
                    "WHERE company_model_grants.first_purchase_at IS NULL",
                    (account_id, first_purchase_allowance, now_ts(), expires_at, now_ts()),
                )
            if not enabled:
                c.execute(
                    "UPDATE company_sessions SET revoked_at=? WHERE member_id IN (SELECT member_id FROM company_members WHERE account_id=?)",
                    (now_ts(), account_id),
                )

    def set_member_enabled(self, account_id: str, member_id: str, enabled: bool) -> None:
        with self.db.transaction() as c:
            suffix = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            c.execute(
                "SELECT account_id FROM company_accounts WHERE account_id=?" + suffix, (account_id,)
            ).fetchone()
            row = c.execute(
                "SELECT * FROM company_members WHERE member_id=? AND account_id=?",
                (member_id, account_id),
            ).fetchone()
            if not row:
                raise ValueError("member_missing")
            seat = row["seat"]
            if row["kind"] == "member":
                seat = None
                if enabled:
                    occupied = {
                        r["seat"]
                        for r in c.execute(
                            "SELECT seat FROM company_members WHERE account_id=? AND member_id<>?",
                            (account_id, member_id),
                        ).fetchall()
                    }
                    seat = max((n for n in occupied if n is not None), default=1) + 1
            c.execute(
                "UPDATE company_members SET enabled=?,seat=? WHERE member_id=?",
                (int(enabled), seat, member_id),
            )
            if not enabled:
                c.execute(
                    "UPDATE company_sessions SET revoked_at=? WHERE member_id=?",
                    (now_ts(), member_id),
                )

    def issue_session(
        self,
        member_id: str,
        device_id: str,
        device_name: str,
        token_hash: str,
        credential_hash: str,
        membership_protocol: int = 0,
    ) -> str:
        sid = new_ulid()
        now = now_ts()
        with self.db.transaction() as c:
            lock = " FOR UPDATE OF u" if self.db.dialect == "postgresql" else ""
            identity = c.execute(
                "SELECT u.id FROM users u JOIN company_members m ON m.user_id=u.id "
                "WHERE m.member_id=?" + lock,
                (member_id,),
            ).fetchone()
            origin = (
                c.execute(
                    "SELECT membership_version FROM company_user_origins WHERE user_id=?",
                    (identity["id"],),
                ).fetchone()
                if identity
                else None
            )
            if origin and origin["membership_version"] > 0 and membership_protocol < 1:
                raise ValueError("membership_client_upgrade_required")
            c.execute(
                "INSERT INTO company_sessions(session_id,token_hash,member_id,device_id,device_name,credential_hash,created_at,last_seen,expires_at,membership_protocol) VALUES (?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(member_id,device_id) DO UPDATE SET session_id=excluded.session_id,token_hash=excluded.token_hash,device_name=excluded.device_name,credential_hash=excluded.credential_hash,created_at=excluded.created_at,last_seen=excluded.last_seen,expires_at=excluded.expires_at,membership_protocol=excluded.membership_protocol,revoked_at=NULL",
                (
                    sid,
                    token_hash,
                    member_id,
                    device_id,
                    device_name,
                    credential_hash,
                    now,
                    now,
                    now + 30 * 86400,
                    membership_protocol,
                ),
            )
        return sid

    def session(self, token_hash: str) -> dict[str, Any] | None:
        with self.db.connect() as c:
            row = c.execute(
                "SELECT s.*,m.account_id,m.user_id,m.kind,m.member_role,m.enabled AS member_enabled,u.disabled,u.username,u.display_name,u.password_hash,COALESCE(o.membership_version,0) AS membership_version FROM company_sessions s JOIN company_members m ON m.member_id=s.member_id JOIN users u ON u.id=m.user_id LEFT JOIN company_user_origins o ON o.user_id=u.id WHERE s.token_hash=?",
                (token_hash,),
            ).fetchone()
        return dict(row) if row else None

    def touch(self, session_id: str) -> None:
        with self.db.transaction() as c:
            c.execute(
                "UPDATE company_sessions SET last_seen=? WHERE session_id=?", (now_ts(), session_id)
            )

    def session_by_id(self, session_id: str) -> dict[str, Any] | None:
        with self.db.connect() as c:
            row = c.execute(
                "SELECT token_hash,user_id FROM company_sessions s JOIN company_members m ON m.member_id=s.member_id WHERE session_id=?",
                (session_id,),
            ).fetchone()
        return self.session(row["token_hash"]) if row else None

    def sessions(self, account_id: str) -> list[dict[str, Any]]:
        with self.db.connect() as c:
            rows = c.execute(
                "SELECT s.session_id,s.member_id,s.device_name,s.created_at,s.last_seen,s.expires_at,s.revoked_at,u.username FROM company_sessions s JOIN company_members m ON m.member_id=s.member_id JOIN users u ON u.id=m.user_id WHERE m.account_id=? ORDER BY s.last_seen DESC",
                (account_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def revoke(self, account_id: str, session_id: str) -> bool:
        with self.db.transaction() as c:
            cur = c.execute(
                "UPDATE company_sessions SET revoked_at=? WHERE session_id=? AND member_id IN (SELECT member_id FROM company_members WHERE account_id=?)",
                (now_ts(), session_id, account_id),
            )
        return bool(cur.rowcount)
