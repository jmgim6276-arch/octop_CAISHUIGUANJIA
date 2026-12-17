"""Authority-only automatic release. Never emulate manual upstream shutdown evidence."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from typing import Any

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos.company_key_lifecycle import key_fingerprint


@dataclass(frozen=True)
class Candidate:
    key: dict[str, Any] = field(repr=False)
    binding: str
    archived: int
    catalog: str
    last_allowed_start: int
    state: str | None = None

    @property
    def checkpoint(self) -> str:
        return "company:key-recycle:" + self.binding


def _candidate(c: Any, key_id: str, now: int) -> Candidate | None:
    key = c.execute(
        "SELECT * FROM company_model_keys WHERE key_id=? AND enabled=1 "
        "AND lifecycle='pending_retirement' AND account_id IS NOT NULL",
        (key_id,),
    ).fetchone()
    if not key:
        return None
    row = c.execute(
        "SELECT a.archived_at,b.binding_id,p.payload_json FROM company_accounts a "
        "JOIN company_key_bindings b ON b.account_id=a.account_id AND b.closed_at IS NULL "
        "JOIN company_model_publication v ON v.singleton=1 "
        "JOIN company_model_catalogs p ON v.version=p.version "
        "WHERE a.account_id=? AND b.key_id=? AND a.enabled=0 AND a.archived_at<=? "
        "AND (b.bound_at IS NULL OR b.bound_at<=a.archived_at) "
        "AND EXISTS (SELECT 1 FROM company_membership_history h WHERE h.source_account_id=a.account_id "
        "AND h.executed_at=a.archived_at AND h.reason IN ('invitation','exit')) "
        "AND NOT EXISTS (SELECT 1 FROM company_members m WHERE m.account_id=a.account_id)",
        (key["account_id"], key_id, now - 1800),
    ).fetchone()
    if not row:
        return None
    credentials = c.execute(
        "SELECT MAX(expires_at) AS latest, MAX(CASE WHEN outcome='pending' OR expires_at IS NULL "
        "THEN 1 ELSE 0 END) AS unresolved FROM company_key_credential_requests WHERE key_id=?",
        (key_id,),
    ).fetchone()
    latest = max(row["archived_at"], credentials["latest"] or 0)
    if credentials["unresolved"] or latest + 60 > now:
        raise ValueError("unsettled_credential")
    pending = Candidate(
        dict(key), row["binding_id"], row["archived_at"], row["payload_json"], latest + 60
    )
    state = c.execute("SELECT value FROM settings WHERE key=?", (pending.checkpoint,)).fetchone()
    return replace(pending, state=state["value"]) if state else pending


class RecycleRepo:
    """The opt-in timer runs against the authority's SQLite DB, never a desktop DB."""

    def __init__(self, db: DatabasePool) -> None:
        if db.dialect != "sqlite":
            raise ValueError("requires_sqlite_authority")
        self.db = db

    def candidate(self, key_id: str, now: int) -> Candidate | None:
        with self.db.connect() as c:
            return _candidate(c, key_id, now)

    def save(self, job: Candidate, data: dict[str, Any], now: int) -> Candidate:
        # Claim before making any paid calls. Compare state as well as key and catalog.
        with self.db.transaction() as c:
            if _candidate(c, job.key["key_id"], now) != job:
                raise ValueError("recycle_conflict")
            state = json.dumps(data, sort_keys=True)
            c.execute(
                "INSERT INTO settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (job.checkpoint, state),
            )
            return replace(job, state=state)

    def release(
        self, job: Candidate, *, now: int, final: int, baseline: int, evidence: dict[str, Any]
    ) -> None:
        key_id = job.key["key_id"]
        with self.db.transaction() as c:
            if job.state is None or _candidate(c, key_id, now) != job:
                raise ValueError("recycle_conflict")
            state = json.loads(job.state)
            if (
                state["key"] != key_fingerprint(job.key)
                or not 660 <= now - state["validated"] <= 900
                or not 300 <= now - state["observed"] <= 900
                or state["snapshot"] != evidence["snapshot"]
                or not 0 <= final < baseline
            ):
                raise ValueError("recycle_evidence_invalid")
            minimum = c.execute(
                "SELECT MAX(COALESCE(final_usage,usage_baseline,0)) AS floor FROM company_key_bindings WHERE key_id=?",
                (key_id,),
            ).fetchone()["floor"]
            if minimum is None or final < minimum:
                raise ValueError("usage_regression")
            c.execute(
                "UPDATE company_key_bindings SET closed_at=?,final_usage=?,closed_by=?,closure_note=? "
                "WHERE binding_id=? AND closed_at IS NULL",
                (
                    now,
                    final,
                    "system:sls",
                    "空户隔离完成，百炼审计用量与模型验证已核对。验证用量单列。",
                    job.binding,
                ),
            )
            c.execute(
                "UPDATE company_model_keys SET lifecycle='available',account_id=NULL,next_usage_baseline=?,updated_at=? WHERE key_id=?",
                (baseline, now, key_id),
            )
            c.execute("DELETE FROM settings WHERE key=?", (job.checkpoint,))
            c.execute(
                "INSERT INTO audit_log(ts,actor,action,target,payload) VALUES (?,?,?,?,?)",
                (
                    now,
                    "system:sls",
                    "company.model.key.auto_recycle",
                    key_id,
                    json.dumps(
                        {
                            **evidence,
                            "binding": job.binding,
                            "account": job.key["account_id"],
                            "final_usage": final,
                            "next_usage_baseline": baseline,
                            "validated": state["validated"],
                        }
                    ),
                ),
            )
