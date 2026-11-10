"""Company software entitlements, membership seats and revocable device sessions."""

from __future__ import annotations

from typing import Any

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import insert_returning_id, now_ts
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
                "SELECT m.*,u.username,u.display_name FROM company_members m JOIN users u ON u.id=m.user_id "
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
    ) -> str:
        member_id = new_ulid()
        now = now_ts()
        with self.db.transaction() as c:
            if owner:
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
                seat = next((n for n in range(2, 5) if n not in occupied), 0)
                if not seat:
                    raise ValueError("seat_limit")
            uid = insert_returning_id(
                c,
                "INSERT INTO users(username,password_hash,role,display_name,disabled,created_at) VALUES (?,?, 'user',?,0,?)",
                (username, password_hash, display_name, now),
            )
            c.execute(
                "INSERT INTO company_members(member_id,account_id,user_id,kind,seat,created_at) VALUES (?,?,?,?,?,?)",
                (member_id, account_id, uid, "owner" if owner else "member", seat, now),
            )
        return member_id

    def update_account(
        self,
        account_id: str,
        *,
        name: str,
        contact: str,
        expires_at: int,
        enabled: bool,
        activate: bool = False,
    ) -> None:
        with self.db.transaction() as c:
            c.execute(
                "UPDATE company_accounts SET name=?,contact=?,expires_at=?,enabled=?,updated_at=?,"
                "activated_at=CASE WHEN ? THEN ? ELSE activated_at END WHERE account_id=?",
                (name, contact, expires_at, int(enabled), now_ts(), activate, now_ts(), account_id),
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
                    seat = next((n for n in range(2, 5) if n not in occupied), 0)
                    if not seat:
                        raise ValueError("seat_limit")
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
    ) -> str:
        sid = new_ulid()
        now = now_ts()
        with self.db.transaction() as c:
            c.execute(
                "INSERT INTO company_sessions(session_id,token_hash,member_id,device_id,device_name,credential_hash,created_at,last_seen,expires_at) VALUES (?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(member_id,device_id) DO UPDATE SET session_id=excluded.session_id,token_hash=excluded.token_hash,device_name=excluded.device_name,credential_hash=excluded.credential_hash,created_at=excluded.created_at,last_seen=excluded.last_seen,expires_at=excluded.expires_at,revoked_at=NULL",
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
                ),
            )
        return sid

    def session(self, token_hash: str) -> dict[str, Any] | None:
        with self.db.connect() as c:
            row = c.execute(
                "SELECT s.*,m.account_id,m.user_id,m.kind,m.enabled AS member_enabled,u.disabled,u.username,u.display_name,u.password_hash FROM company_sessions s JOIN company_members m ON m.member_id=s.member_id JOIN users u ON u.id=m.user_id WHERE s.token_hash=?",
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
