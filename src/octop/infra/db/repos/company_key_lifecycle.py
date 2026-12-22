"""Key retirement evidence and credential issuance bookkeeping without secrets."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from octop.infra.db.pool import DatabasePool


def key_fingerprint(key: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()


class CompanyKeyLifecycleRepo:
    def __init__(self, db: DatabasePool) -> None:
        self.db = db

    def history(self, key_id: str) -> list[dict[str, Any]]:
        with self.db.connect() as c:
            rows = c.execute(
                "SELECT b.*,(SELECT SUM(e.input_tokens+e.output_tokens) FROM company_usage_tickets t "
                "JOIN company_usage_events e ON t.request_id=e.request_id WHERE t.binding_id=b.binding_id) AS reported_tokens "
                "FROM company_key_bindings b WHERE key_id=? ORDER BY bound_at,binding_id",
                (key_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def record_reuse_validation(
        self,
        *,
        check_id: str,
        key: dict[str, Any],
        catalog_version: str,
        operator: str,
        now: int,
    ) -> None:
        with self.db.transaction() as c:
            if self.db.dialect == "postgresql":
                c.execute("LOCK TABLE company_model_keys IN SHARE ROW EXCLUSIVE MODE")
                c.execute("LOCK TABLE company_model_publication IN SHARE ROW EXCLUSIVE MODE")
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            current = c.execute(
                "SELECT * FROM company_model_keys WHERE key_id=?" + lock, (key["key_id"],)
            ).fetchone()
            publication = c.execute(
                "SELECT version FROM company_model_publication WHERE singleton=1"
            ).fetchone()
            if (
                not current
                or dict(current) != key
                or current["lifecycle"] != "retired"
                or current["account_id"] is not None
            ):
                raise ValueError("reuse_key_changed")
            if not publication or publication["version"] != catalog_version:
                raise ValueError("reuse_catalog_changed")
            c.execute(
                "INSERT INTO company_key_reuse_checks(check_id,key_id,catalog_version,key_fingerprint,"
                "validated_at,expires_at,validated_by) VALUES (?,?,?,?,?,?,?)",
                (
                    check_id,
                    key["key_id"],
                    catalog_version,
                    key_fingerprint(key),
                    now,
                    now + 900,
                    operator,
                ),
            )

    def reuse(
        self,
        key_id: str,
        *,
        check_id: str,
        operator: str,
        usage_baseline: int,
        measured_at: int,
        all_credentials_expired: bool,
        note: str,
        now: int,
    ) -> None:
        if (
            not all_credentials_expired
            or not note.strip()
            or not operator.strip()
            or usage_baseline < 0
        ):
            raise ValueError("reuse_evidence_required")
        with self.db.transaction() as c:
            if self.db.dialect == "postgresql":
                c.execute("LOCK TABLE company_model_keys IN SHARE ROW EXCLUSIVE MODE")
                c.execute("LOCK TABLE company_model_publication IN SHARE ROW EXCLUSIVE MODE")
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            key = c.execute(
                "SELECT * FROM company_model_keys WHERE key_id=?" + lock, (key_id,)
            ).fetchone()
            check = c.execute(
                "SELECT * FROM company_key_reuse_checks WHERE check_id=?" + lock, (check_id,)
            ).fetchone()
            if not key or key["lifecycle"] != "retired" or key["account_id"] is not None:
                raise ValueError("reuse_retired_key_required")
            if (
                not check
                or check["key_id"] != key_id
                or check["consumed_at"] is not None
                or check["expires_at"] <= now
                or check["key_fingerprint"] != key_fingerprint(dict(key))
            ):
                raise ValueError("reuse_validation_required")
            publication = c.execute(
                "SELECT version FROM company_model_publication WHERE singleton=1" + lock
            ).fetchone()
            if not publication or publication["version"] != check["catalog_version"]:
                raise ValueError("reuse_catalog_changed")
            if measured_at < check["validated_at"] or measured_at > now:
                raise ValueError("reuse_measure_after_validation")
            if c.execute(
                "SELECT 1 FROM company_key_credential_requests WHERE key_id=? AND outcome='pending' LIMIT 1",
                (key_id,),
            ).fetchone():
                raise ValueError("credential_request_pending")
            latest = c.execute(
                "SELECT MAX(expires_at) AS expiry FROM company_key_credential_requests WHERE key_id=?",
                (key_id,),
            ).fetchone()["expiry"]
            if latest is not None and measured_at < latest + 60:
                raise ValueError("credential_safety_window_open")
            usage = c.execute(
                "SELECT MAX(final_usage) AS usage FROM company_key_bindings WHERE key_id=?",
                (key_id,),
            ).fetchone()["usage"]
            if usage is None or usage_baseline < usage:
                raise ValueError("reuse_usage_baseline_invalid")
            c.execute(
                "UPDATE company_model_keys SET lifecycle='available',enabled=1,next_usage_baseline=?,updated_at=? WHERE key_id=?",
                (usage_baseline, now, key_id),
            )
            c.execute(
                "UPDATE company_key_reuse_checks SET consumed_at=?,reused_by=?,usage_baseline=?,measured_at=?,note=? WHERE check_id=?",
                (now, operator, usage_baseline, measured_at, note, check_id),
            )

    def begin_issuance(self, key_id: str, account_id: str, request_id: str, *, now: int) -> None:
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            key = c.execute(
                "SELECT account_id,enabled,lifecycle FROM company_model_keys WHERE key_id=?" + lock,
                (key_id,),
            ).fetchone()
            if (
                not key
                or key["account_id"] != account_id
                or not key["enabled"]
                or key["lifecycle"] != "bound"
            ):
                raise ValueError("key_not_issuable")
            c.execute(
                "INSERT INTO company_key_credential_requests(request_id,key_id,started_at) VALUES (?,?,?)",
                (request_id, key_id, now),
            )

    def finish_issuance(self, request_id: str, expires_at: int | None, *, now: int) -> None:
        with self.db.transaction() as c:
            c.execute(
                "UPDATE company_key_credential_requests SET completed_at=?,expires_at=?,outcome=? "
                "WHERE request_id=? AND outcome='pending'",
                (now, expires_at, "issued" if expires_at is not None else "unknown", request_id),
            )

    def pending_issuance(self, key_id: str) -> list[dict[str, Any]]:
        with self.db.connect() as c:
            return [
                dict(row)
                for row in c.execute(
                    "SELECT request_id,started_at FROM company_key_credential_requests "
                    "WHERE key_id=? AND outcome='pending' ORDER BY started_at,request_id",
                    (key_id,),
                ).fetchall()
            ]

    def reconcile_interrupted_issuance(
        self,
        key_id: str,
        *,
        request_ids: list[str],
        latest_possible_expiry: int,
        workers_stopped: bool,
        upstream_stopped: bool,
        operator: str,
        note: str,
        now: int,
    ) -> None:
        """Manual recovery only after issuing workers and upstream key are stopped.

        The operator supplies an evidenced upper bound, never an inferred zero TTL.
        Exact pending IDs fence stale forms and unknown requests remain labelled unknown.
        """
        if (
            not workers_stopped
            or not upstream_stopped
            or not operator.strip()
            or not 20 <= len(note.strip()) <= 2000
        ):
            raise ValueError("issuance_reconciliation_evidence_required")
        if latest_possible_expiry < 0 or latest_possible_expiry + 60 > now:
            raise ValueError("credential_safety_window_open")
        if not request_ids or len(set(request_ids)) != len(request_ids):
            raise ValueError("pending_requests_changed")
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            key = c.execute(
                "SELECT lifecycle FROM company_model_keys WHERE key_id=?" + lock, (key_id,)
            ).fetchone()
            if not key or key["lifecycle"] not in ("pending_retirement", "quarantined"):
                raise ValueError("key_not_retiring")
            rows = c.execute(
                "SELECT request_id,started_at FROM company_key_credential_requests "
                "WHERE key_id=? AND outcome='pending'" + lock,
                (key_id,),
            ).fetchall()
            if {row["request_id"] for row in rows} != set(request_ids):
                raise ValueError("pending_requests_changed")
            if any(row["started_at"] > latest_possible_expiry for row in rows):
                raise ValueError("expiry_before_issuance")
            import json

            c.execute(
                "INSERT INTO audit_log(ts,actor,action,target,payload) VALUES (?,?,?,?,?)",
                (
                    now,
                    operator,
                    "company.model.issuance.reconcile",
                    key_id,
                    json.dumps(
                        {
                            "request_ids": sorted(request_ids),
                            "latest_possible_expiry": latest_possible_expiry,
                            "workers_stopped": True,
                            "upstream_stopped": True,
                            "note": note.strip(),
                        }
                    ),
                ),
            )
            c.execute(
                "UPDATE company_key_credential_requests SET outcome='unknown',expires_at=?,completed_at=? "
                "WHERE key_id=? AND outcome='pending'",
                (latest_possible_expiry, now, key_id),
            )

    def retire(
        self,
        key_id: str,
        *,
        operator: str,
        final_usage: int,
        cutoff_at: int,
        upstream_stopped: bool,
        requests_reconciled: bool,
        note: str,
        now: int,
    ) -> None:
        if (
            not upstream_stopped
            or not requests_reconciled
            or not note.strip()
            or not operator.strip()
        ):
            raise ValueError("retirement_evidence_required")
        if final_usage < 0 or cutoff_at > now or cutoff_at < 0:
            raise ValueError("retirement_usage_invalid")
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            snapshot = c.execute(
                "SELECT account_id FROM company_model_keys WHERE key_id=?", (key_id,)
            ).fetchone()
            if not snapshot or snapshot["account_id"] is None:
                raise ValueError("bound_key_required")
            aid = snapshot["account_id"]
            c.execute(
                "SELECT account_id FROM company_accounts WHERE account_id=?" + lock, (aid,)
            ).fetchone()
            key = c.execute(
                "SELECT * FROM company_model_keys WHERE key_id=?" + lock, (key_id,)
            ).fetchone()
            if key["account_id"] != aid or key["lifecycle"] not in (
                "pending_retirement",
                "quarantined",
            ):
                raise ValueError("key_not_retiring")
            members = c.execute(
                "SELECT user_id,kind FROM company_members WHERE account_id=?", (aid,)
            ).fetchall()
            if members:
                # Returning personal owners must be able to retire their old key before
                # an operator reconciles remaining allowance. Never retire a live team's key.
                returned_owner = (
                    len(members) == 1
                    and members[0]["kind"] == "owner"
                    and key["lifecycle"] == "pending_retirement"
                    and c.execute(
                        "SELECT 1 FROM company_user_origins o "
                        "JOIN company_membership_history h ON h.user_id=o.user_id "
                        "AND h.membership_version=o.membership_version "
                        "JOIN company_model_grants g ON g.account_id=o.independent_account_id "
                        "WHERE o.user_id=? AND o.origin='personal' "
                        "AND o.independent_account_id=? AND h.target_account_id=? "
                        "AND h.reason='exit' AND g.enabled=0",
                        (members[0]["user_id"], aid, aid),
                    ).fetchone()
                )
                if not returned_owner:
                    raise ValueError("customer_still_has_members")
            if c.execute(
                "SELECT 1 FROM company_key_credential_requests WHERE key_id=? AND outcome='pending' LIMIT 1",
                (key_id,),
            ).fetchone():
                raise ValueError("credential_request_pending")
            latest = c.execute(
                "SELECT MAX(expires_at) AS expires_at FROM company_key_credential_requests WHERE key_id=?",
                (key_id,),
            ).fetchone()["expires_at"]
            # Keep a fixed safety margin after every known issued credential, even if upstream stopped.
            if latest is not None and cutoff_at < latest + 60:
                raise ValueError("credential_safety_window_open")
            binding = c.execute(
                "SELECT * FROM company_key_bindings WHERE key_id=? AND closed_at IS NULL", (key_id,)
            ).fetchone()
            if not binding or binding["account_id"] != aid:
                raise ValueError("binding_history_missing")
            if binding["bound_at"] is not None and cutoff_at < binding["bound_at"]:
                raise ValueError("retirement_cutoff_before_binding")
            if binding["usage_baseline"] is not None and final_usage < binding["usage_baseline"]:
                raise ValueError("retirement_usage_invalid")
            c.execute(
                "UPDATE company_key_bindings SET final_usage=?,closed_at=?,closed_by=?,closure_note=? "
                "WHERE binding_id=?",
                (final_usage, cutoff_at, operator, note, binding["binding_id"]),
            )
            c.execute(
                "UPDATE company_model_keys SET lifecycle='retired',enabled=0,account_id=NULL,"
                "next_usage_baseline=NULL,updated_at=? WHERE key_id=?",
                (now, key_id),
            )
