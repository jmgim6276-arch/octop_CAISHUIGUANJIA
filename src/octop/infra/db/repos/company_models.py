"""Company model key allocation, one-time grants and immutable catalog releases."""

from __future__ import annotations

from typing import Any

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import now_ts


class CompanyModelRepo:
    def __init__(self, db: DatabasePool) -> None:
        self.db = db

    def add_key(
        self,
        *,
        key_id: str,
        workspace: str,
        region: str,
        description: str,
        encrypted_key: str,
        expected_catalog: str | None = None,
    ) -> None:
        with self.db.transaction() as c:
            self._check_catalog(c, expected_catalog)
            c.execute(
                "INSERT INTO company_model_keys(key_id,workspace,region,description,encrypted_key,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (key_id, workspace, region, description, encrypted_key, now_ts(), now_ts()),
            )

    def keys(self) -> list[dict[str, Any]]:
        """Public operator metadata deliberately excludes encrypted key material."""
        with self.db.connect() as c:
            rows = c.execute(
                "SELECT key_id,workspace,region,description,enabled,account_id,created_at,updated_at "
                "FROM company_model_keys ORDER BY id"
            ).fetchall()
        return [dict(row) for row in rows]

    def bound_key(self, account_id: str) -> dict[str, Any] | None:
        with self.db.connect() as c:
            row = c.execute(
                "SELECT * FROM company_model_keys WHERE account_id=?",
                (account_id,),
            ).fetchone()
        return dict(row) if row else None

    def validation_keys(self) -> list[dict[str, Any]]:
        """Private snapshot for validating all enabled customer key permissions."""
        with self.db.connect() as c:
            rows = c.execute(
                "SELECT key_id,workspace,region,encrypted_key FROM company_model_keys "
                "WHERE enabled=1 ORDER BY key_id"
            ).fetchall()
        return [dict(row) for row in rows]

    def catalogs(self) -> list[dict[str, Any]]:
        with self.db.connect() as c:
            rows = c.execute(
                "SELECT version,payload_json,validated_at,created_at FROM company_model_catalogs ORDER BY id DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def allocate(self, account_id: str) -> str:
        """Serialize per customer and lock a free key; never replace a bound key."""
        with self.db.transaction() as c:
            suffix = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            if not c.execute(
                "SELECT account_id FROM company_accounts WHERE account_id=?" + suffix,
                (account_id,),
            ).fetchone():
                raise ValueError("account_missing")
            bound = c.execute(
                "SELECT key_id FROM company_model_keys WHERE account_id=?",
                (account_id,),
            ).fetchone()
            if bound:
                return str(bound["key_id"])
            suffix = " FOR UPDATE SKIP LOCKED" if self.db.dialect == "postgresql" else ""
            key = c.execute(
                "SELECT key_id FROM company_model_keys WHERE account_id IS NULL AND enabled=1 "
                "ORDER BY id LIMIT 1" + suffix
            ).fetchone()
            if not key:
                raise ValueError("key_pool_empty")
            c.execute(
                "UPDATE company_model_keys SET account_id=?,updated_at=? WHERE key_id=?",
                (account_id, now_ts(), key["key_id"]),
            )
            return str(key["key_id"])

    def key(self, key_id: str) -> dict[str, Any] | None:
        """Private key material for operator validation, never an API response."""
        with self.db.connect() as c:
            row = c.execute("SELECT * FROM company_model_keys WHERE key_id=?", (key_id,)).fetchone()
        return dict(row) if row else None

    def _check_catalog(self, c: Any, expected: str | None) -> None:
        """Serialize key admission with publication; empty string means no release yet."""
        if expected is None:
            return
        if self.db.dialect == "postgresql":
            c.execute("LOCK TABLE company_model_keys IN SHARE ROW EXCLUSIVE MODE")
            c.execute("LOCK TABLE company_model_publication IN SHARE ROW EXCLUSIVE MODE")
        row = c.execute(
            "SELECT version FROM company_model_publication WHERE singleton=1"
        ).fetchone()
        if (str(row["version"]) if row else "") != expected:
            raise ValueError("catalog_changed_during_validation")

    def set_key_enabled(
        self, key_id: str, enabled: bool, *, expected_catalog: str | None = None
    ) -> None:
        with self.db.transaction() as c:
            self._check_catalog(c, expected_catalog)
            result = c.execute(
                "UPDATE company_model_keys SET enabled=?,updated_at=? WHERE key_id=?",
                (int(enabled), now_ts(), key_id),
            )
            if not result.rowcount:
                raise ValueError("key_missing")

    def grant(self, account_id: str) -> dict[str, Any] | None:
        with self.db.connect() as c:
            row = c.execute(
                "SELECT * FROM company_model_grants WHERE account_id=?",
                (account_id,),
            ).fetchone()
        return dict(row) if row else None

    def open_grant(
        self,
        account_id: str,
        *,
        phase: str,
        token_allowance: int,
        starts_at: int,
        expires_at: int,
    ) -> None:
        """Trial is insert-only; first purchase replaces trial once; renewal is a no-op."""
        with self.db.transaction() as c:
            suffix = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            if not c.execute(
                "SELECT account_id FROM company_accounts WHERE account_id=?" + suffix,
                (account_id,),
            ).fetchone():
                raise ValueError("account_missing")
            existing = c.execute(
                "SELECT * FROM company_model_grants WHERE account_id=?",
                (account_id,),
            ).fetchone()
            if existing:
                if phase == "paid" and existing["first_purchase_at"] is None:
                    c.execute(
                        "UPDATE company_model_grants SET phase='paid',token_allowance=?,starts_at=?,"
                        "expires_at=?,first_purchase_at=?,enabled=1 WHERE account_id=?",
                        (token_allowance, starts_at, expires_at, starts_at, account_id),
                    )
                return
            c.execute(
                "INSERT INTO company_model_grants(account_id,phase,token_allowance,starts_at,expires_at,first_purchase_at) "
                "VALUES (?,?,?,?,?,?)",
                (
                    account_id,
                    phase,
                    token_allowance,
                    starts_at,
                    expires_at,
                    starts_at if phase == "paid" else None,
                ),
            )

    def update_grant(self, account_id: str, *, enabled: bool, token_allowance: int) -> None:
        """Manual operator state; not a claim of live cross-device usage accounting."""
        with self.db.transaction() as c:
            result = c.execute(
                "UPDATE company_model_grants SET enabled=?,token_allowance=? WHERE account_id=?",
                (int(enabled), token_allowance, account_id),
            )
            if not result.rowcount:
                raise ValueError("grant_missing")

    def publish(
        self,
        version: str,
        payload_json: str,
        *,
        validated_at: int,
        expected_keys: list[dict[str, Any]] | None = None,
    ) -> None:
        with self.db.transaction() as c:
            if expected_keys is not None:
                if self.db.dialect == "postgresql":
                    c.execute("LOCK TABLE company_model_keys IN SHARE ROW EXCLUSIVE MODE")
                rows = c.execute(
                    "SELECT key_id,workspace,region,encrypted_key FROM company_model_keys "
                    "WHERE enabled=1 ORDER BY key_id"
                ).fetchall()
                if [dict(row) for row in rows] != expected_keys:
                    raise ValueError("keys_changed_during_validation")
            c.execute(
                "INSERT INTO company_model_catalogs(version,payload_json,validated_at,created_at) VALUES (?,?,?,?)",
                (version, payload_json, validated_at, now_ts()),
            )
            c.execute(
                "INSERT INTO company_model_publication(singleton,version,updated_at) VALUES (1,?,?) "
                "ON CONFLICT(singleton) DO UPDATE SET version=excluded.version,updated_at=excluded.updated_at",
                (version, now_ts()),
            )

    def activate_catalog(
        self, version: str, *, expected_keys: list[dict[str, Any]] | None = None
    ) -> None:
        """Rollback to a previously validated immutable release, never edit its payload."""
        with self.db.transaction() as c:
            if expected_keys is not None:
                if self.db.dialect == "postgresql":
                    c.execute("LOCK TABLE company_model_keys IN SHARE ROW EXCLUSIVE MODE")
                rows = c.execute(
                    "SELECT key_id,workspace,region,encrypted_key FROM company_model_keys "
                    "WHERE enabled=1 ORDER BY key_id"
                ).fetchall()
                if [dict(row) for row in rows] != expected_keys:
                    raise ValueError("keys_changed_during_validation")
            if not c.execute(
                "SELECT version FROM company_model_catalogs WHERE version=?",
                (version,),
            ).fetchone():
                raise ValueError("catalog_missing")
            c.execute(
                "INSERT INTO company_model_publication(singleton,version,updated_at) VALUES (1,?,?) "
                "ON CONFLICT(singleton) DO UPDATE SET version=excluded.version,updated_at=excluded.updated_at",
                (version, now_ts()),
            )

    def catalog(self) -> dict[str, Any] | None:
        with self.db.connect() as c:
            row = c.execute(
                "SELECT c.* FROM company_model_catalogs c JOIN company_model_publication p ON c.version=p.version "
                "WHERE p.singleton=1"
            ).fetchone()
        return dict(row) if row else None
