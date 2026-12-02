"""Company model key allocation, one-time grants and immutable catalog releases."""

from __future__ import annotations

import json
from typing import Any

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import now_ts
from octop.infra.db.repos.company_key_history import record_key_binding

_KEY_FROM = (
    " FROM company_model_keys k "
    "LEFT JOIN company_accounts a ON a.account_id=k.account_id "
    "LEFT JOIN company_members m ON m.account_id=a.account_id AND m.kind='owner' "
    "LEFT JOIN users u ON u.id=m.user_id "
)
_KEY_SELECT = (
    "SELECT k.key_id,k.workspace,k.region,k.description,k.enabled,k.account_id,"
    "k.created_at,k.updated_at,k.lifecycle,a.name AS customer_name,u.username AS owner_username,"
    "CASE WHEN k.account_id IS NULL THEN 'unassigned' "
    "WHEN a.account_id IS NULL THEN 'unresolved' ELSE 'bound' END AS ownership_status"
)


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
            rows = c.execute(_KEY_SELECT + _KEY_FROM + "ORDER BY k.id").fetchall()
        return [dict(row) for row in rows]

    def key_page(
        self,
        *,
        search: str = "",
        verified_phone_hash: str | None = None,
        masked_phone: str | None = None,
        lifecycle: str | None = None,
        account_id: str | None = None,
        offset: int = 0,
        limit: int = 25,
    ) -> dict[str, Any]:
        if offset < 0 or not 1 <= limit <= 100 or len(search) > 200:
            raise ValueError("key_page_invalid")
        clauses, parameters = [], []
        if lifecycle is not None:
            if lifecycle not in {
                "available",
                "bound",
                "pending_retirement",
                "quarantined",
                "retired",
            }:
                raise ValueError("key_lifecycle_invalid")
            clauses.append("k.lifecycle=?")
            parameters.append(lifecycle)
        if account_id is not None:
            clauses.append("k.account_id=?")
            parameters.append(account_id)
        matches: dict[str, list[dict[str, str | None]]] = {}
        if search.strip():
            literal = (
                search.strip().lower().replace("!", "!!").replace("%", "!%").replace("_", "!_")
            )
            columns = (
                "k.key_id",
                "k.account_id",
                "k.description",
                "k.workspace",
                "a.name",
                "u.username",
            )
            clauses.append(
                "(" + " OR ".join(f"LOWER({column}) LIKE ? ESCAPE '!'" for column in columns) + ")"
            )
            parameters.extend(["%" + literal + "%"] * len(columns))
        with self.db.connect() as c:
            if search.strip():
                members = c.execute(
                    "SELECT m.account_id,u.username,o.verified_phone_hash FROM company_members m "
                    "JOIN users u ON u.id=m.user_id "
                    "LEFT JOIN company_user_origins o ON o.user_id=m.user_id "
                    "WHERE LOWER(u.username)=? OR o.verified_phone_hash=?",
                    (search.strip().lower(), verified_phone_hash),
                ).fetchall()
                for member in members:
                    username = member["username"]
                    if len(username) == 11 and username.isdigit():
                        username = username[:3] + "****" + username[-4:]
                    matches.setdefault(member["account_id"], []).append(
                        {
                            "username": username,
                            "masked_phone": masked_phone
                            if verified_phone_hash
                            and member["verified_phone_hash"] == verified_phone_hash
                            else None,
                        }
                    )
                if matches:
                    ids = ",".join("?" for _ in matches)
                    clauses[-1] = (
                        f"({clauses[-1]} OR (k.lifecycle='bound' AND k.account_id IN ({ids})))"
                    )
                    parameters.extend(matches)
            where = " WHERE " + " AND ".join(clauses) if clauses else ""
            total = c.execute(
                "SELECT COUNT(*) AS total" + _KEY_FROM + where, parameters
            ).fetchone()["total"]
            rows = c.execute(
                _KEY_SELECT + _KEY_FROM + where + " ORDER BY k.id LIMIT ? OFFSET ?",
                [*parameters, limit, offset],
            ).fetchall()
        return {
            "keys": [
                dict(
                    row,
                    matched_members=matches.get(row["account_id"], [])
                    if row["lifecycle"] == "bound"
                    else [],
                )
                for row in rows
            ],
            "total": total,
            "offset": offset,
            "limit": limit,
        }

    @staticmethod
    def _remark_snapshot(c: Any, key_id: str) -> dict[str, Any]:
        row = c.execute(
            "SELECT k.account_id,a.name,u.username,b.binding_id FROM company_model_keys k "
            "JOIN company_accounts a ON a.account_id=k.account_id "
            "JOIN company_members m ON m.account_id=a.account_id AND m.kind='owner' "
            "JOIN users u ON u.id=m.user_id "
            "JOIN company_key_bindings b ON b.key_id=k.key_id AND b.account_id=k.account_id AND b.closed_at IS NULL "
            "WHERE k.key_id=?",
            (key_id,),
        ).fetchone()
        if not row:
            raise ValueError("key_ownership_unresolved")
        return {
            "account_id": row["account_id"],
            "binding_id": row["binding_id"],
            "customer_name": row["name"],
            "owner_username": row["username"],
        }

    def remark_status(self, key_id: str) -> dict[str, Any]:
        with self.db.connect() as c:
            snapshot = self._remark_snapshot(c, key_id)
            audit = c.execute(
                "SELECT ts,actor,payload FROM audit_log WHERE action='company.model.remark.confirm' "
                "AND target=? ORDER BY id DESC LIMIT 1",
                (key_id,),
            ).fetchone()
        confirmed = False
        if audit:
            try:
                confirmed = json.loads(audit["payload"]) == snapshot
            except (ValueError, TypeError):
                confirmed = False
        return {
            **snapshot,
            "suggested_remark": " / ".join(
                (snapshot["customer_name"], snapshot["owner_username"], snapshot["account_id"])
            ),
            "confirmed": confirmed,
            "confirmed_at": audit["ts"] if confirmed else None,
            "confirmed_by": audit["actor"] if confirmed else None,
        }

    def confirm_remark(self, key_id: str, *, snapshot: dict[str, str], operator: str) -> None:
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            c.execute(
                "SELECT account_id FROM company_accounts WHERE account_id=?" + lock,
                (snapshot["account_id"],),
            ).fetchone()
            c.execute(
                "SELECT key_id FROM company_model_keys WHERE key_id=?" + lock, (key_id,)
            ).fetchone()
            current = self._remark_snapshot(c, key_id)
            if snapshot != current:
                raise ValueError("key_remark_changed")
            c.execute(
                "INSERT INTO audit_log(ts,actor,action,target,payload) VALUES (?,?,?,?,?)",
                (
                    now_ts(),
                    operator,
                    "company.model.remark.confirm",
                    key_id,
                    json.dumps(current, ensure_ascii=False),
                ),
            )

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
                "WHERE enabled=1 AND lifecycle IN ('available','bound') ORDER BY key_id"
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
                "AND lifecycle='available' "
                "ORDER BY id LIMIT 1" + suffix
            ).fetchone()
            if not key:
                raise ValueError("key_pool_empty")
            c.execute(
                "UPDATE company_model_keys SET account_id=?,lifecycle='bound',updated_at=? WHERE key_id=?",
                (account_id, now_ts(), key["key_id"]),
            )
            record_key_binding(c, key["key_id"], account_id, now_ts())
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

    def restoration_work_items(self) -> dict[str, str]:
        """Derived operator queue: no second allowance or key is granted by listing it."""
        with self.db.connect() as c:
            rows = c.execute(
                "SELECT a.account_id,k.key_id,k.lifecycle,g.reconciliation_required,g.enabled AS grant_enabled "
                "FROM company_accounts a JOIN company_members m ON m.account_id=a.account_id AND m.kind='owner' "
                "JOIN company_user_origins o ON o.user_id=m.user_id AND o.independent_account_id=a.account_id "
                "JOIN company_membership_history h ON h.user_id=o.user_id AND h.membership_version=o.membership_version "
                "AND h.target_account_id=a.account_id AND h.reason='exit' "
                "LEFT JOIN company_model_keys k ON k.account_id=a.account_id "
                "LEFT JOIN company_model_grants g ON g.account_id=a.account_id "
                "WHERE a.enabled=1 AND a.archived_at IS NULL AND m.enabled=1"
            ).fetchall()
        items = {}
        for row in rows:
            if row["key_id"] and row["lifecycle"] != "bound":
                items[row["account_id"]] = "retire_old_key"
            elif not row["key_id"]:
                items[row["account_id"]] = "allocate_key"
            elif row["reconciliation_required"]:
                items[row["account_id"]] = "review_allowance"
            elif row["grant_enabled"] is None:
                items[row["account_id"]] = "activate_allowance"
        return items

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

    def update_grant(
        self,
        account_id: str,
        *,
        enabled: bool,
        token_allowance: int,
        reconciliation_note: str = "",
    ) -> None:
        """Manual operator state; not a claim of live cross-device usage accounting."""
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            c.execute(
                "SELECT account_id FROM company_accounts WHERE account_id=?" + lock, (account_id,)
            ).fetchone()
            grant = c.execute(
                "SELECT * FROM company_model_grants WHERE account_id=?", (account_id,)
            ).fetchone()
            if not grant:
                raise ValueError("grant_missing")
            if grant["reconciliation_required"]:
                ceiling = grant["reconciliation_ceiling"]
                if ceiling is None or not 0 <= token_allowance <= ceiling:
                    raise ValueError("remaining_allowance_exceeds_original")
                if enabled:
                    if not 20 <= len(reconciliation_note.strip()) <= 2000:
                        raise ValueError("allowance_reconciliation_evidence_required")
                    if grant["expires_at"] <= now_ts():
                        raise ValueError("original_allowance_expired")
                    if not c.execute(
                        "SELECT 1 FROM company_model_keys WHERE account_id=? AND lifecycle='bound' AND enabled=1",
                        (account_id,),
                    ).fetchone():
                        raise ValueError("replacement_key_required")
                    c.execute(
                        "UPDATE company_model_grants SET reconciliation_required=0 WHERE account_id=?",
                        (account_id,),
                    )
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
                    "WHERE enabled=1 AND lifecycle IN ('available','bound') ORDER BY key_id"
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
                    "WHERE enabled=1 AND lifecycle IN ('available','bound') ORDER BY key_id"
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
