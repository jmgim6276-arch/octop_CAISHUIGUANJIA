"""Append-only client-reported company usage. No cloud billing claims or chat content."""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from octop.infra.db.pool import DatabasePool


class Call(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    event_id: str = Field(pattern="^[a-f0-9]{32}$")
    model: str = Field(max_length=160, pattern=r"^[a-zA-Z0-9_.:/-]+$")
    expert: str = Field(max_length=64, pattern=r"^[A-Za-z0-9_-]*$")
    started: int = Field(ge=0, le=10**11)
    input_tokens: int = Field(ge=0, le=10**7)
    output_tokens: int = Field(ge=0, le=10**7)


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    events: list[Call] = Field(max_length=100)
    final_count: int | None = Field(default=None, ge=0, le=100000)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class CompanyUsageRepo:
    def __init__(self, db: DatabasePool) -> None:
        self.db = db

    def issue(
        self,
        request_id: str,
        identity: dict[str, Any],
        grant: dict[str, Any],
        models: list[str],
        *,
        now: int,
    ) -> str:
        """An expiring upload-only receipt stays tied to this issuance even after transfer."""
        receipt = secrets.token_urlsafe(32)
        with self.db.transaction() as c:
            row = c.execute(
                "SELECT b.binding_id,r.expires_at,u.username FROM company_key_credential_requests r "
                "JOIN company_model_keys k ON k.key_id=r.key_id AND k.enabled=1 AND k.lifecycle='bound' "
                "JOIN company_key_bindings b ON b.key_id=k.key_id AND b.account_id=k.account_id AND b.closed_at IS NULL "
                "JOIN company_members m ON m.account_id=b.account_id JOIN users u ON m.user_id=u.id "
                "JOIN company_model_grants g ON g.account_id=m.account_id AND g.enabled=1 "
                "WHERE r.request_id=? AND r.outcome='issued' AND r.expires_at>? AND m.account_id=? "
                "AND m.member_id=? AND m.enabled=1 AND g.starts_at=? AND g.phase=?",
                (
                    request_id,
                    now,
                    identity["account_id"],
                    identity["member_id"],
                    grant["starts_at"],
                    grant["phase"],
                ),
            ).fetchone()
            if not row:
                raise ValueError("stale_membership")
            c.execute(
                "INSERT INTO company_usage_tickets(request_id,proof_hash,binding_id,member_id,username,phase,"
                "grant_start,issued_at,expires_at,models_json) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    request_id,
                    digest(receipt),
                    row["binding_id"],
                    identity["member_id"],
                    row["username"],
                    grant["phase"],
                    grant["starts_at"],
                    now,
                    row["expires_at"],
                    json.dumps(models),
                ),
            )
        return receipt

    def accept(self, receipt: str, report: Report, *, now: int) -> None:
        with self.db.transaction() as c:
            lock = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
            ticket = c.execute(
                "SELECT * FROM company_usage_tickets WHERE proof_hash=?" + lock, (digest(receipt),)
            ).fetchone()
            if not ticket or now > ticket["expires_at"] + 30 * 86400:
                raise ValueError("invalid_receipt")
            req = ticket["request_id"]
            closed = ticket["sealed_at"] is not None
            models = json.loads(ticket["models_json"])
            for item in report.events:
                if (
                    item.model not in models
                    or not ticket["issued_at"] - 60 <= item.started <= ticket["expires_at"]
                    or item.started > now + 60
                    or not item.input_tokens + item.output_tokens
                ):
                    raise ValueError("invalid_usage")
                existing = c.execute(
                    "SELECT event_id,model,expert,started,input_tokens,output_tokens FROM company_usage_events WHERE request_id=? AND event_id=?",
                    (req, item.event_id),
                ).fetchone()
                if existing:
                    if dict(existing) != item.model_dump():
                        raise ValueError("conflicting_usage")
                    continue
                if closed:
                    raise ValueError("already_final")
                c.execute(
                    "INSERT INTO company_usage_events(request_id,event_id,model,expert,started,input_tokens,output_tokens) VALUES (?,?,?,?,?,?,?)",
                    (
                        req,
                        item.event_id,
                        item.model,
                        item.expert,
                        item.started,
                        item.input_tokens,
                        item.output_tokens,
                    ),
                )
            count = c.execute(
                "SELECT COUNT(*) AS n FROM company_usage_events WHERE request_id=?", (req,)
            ).fetchone()["n"]
            if count > 100000 or (
                report.final_count is not None
                and (now < ticket["expires_at"] or report.final_count != count)
            ):
                raise ValueError("not_complete")
            if not closed:
                c.execute(
                    "UPDATE company_usage_tickets SET synced_at=?,sealed_at=? WHERE request_id=?",
                    (now, now if report.final_count is not None else None, req),
                )

    def summary(self, account_id: str) -> dict[str, Any]:
        scope = (
            " FROM company_usage_tickets t JOIN company_key_bindings b ON b.binding_id=t.binding_id "
            "JOIN company_model_grants g ON g.account_id=b.account_id AND g.phase=t.phase AND g.starts_at=t.grant_start "
        )
        with self.db.connect() as c:
            state = c.execute(
                "SELECT COUNT(*) AS issued,COUNT(*)-COUNT(t.sealed_at) AS pending,MAX(t.synced_at) AS synced_at,"
                "COUNT(CASE WHEN t.sealed_at IS NULL AND t.expires_at<? THEN 1 END) AS overdue"
                + scope
                + "WHERE b.account_id=?",
                (int(time.time()) - 600, account_id),
            ).fetchone()
            details = [
                dict(row)
                for row in c.execute(
                    "SELECT t.member_id,t.username,b.key_id,e.model,e.expert,COUNT(*) AS calls,"
                    "SUM(e.input_tokens) AS input_tokens,SUM(e.output_tokens) AS output_tokens,MAX(e.started) AS last_call"
                    + scope
                    + "JOIN company_usage_events e ON t.request_id=e.request_id WHERE b.account_id=? "
                    "GROUP BY t.member_id,t.username,b.key_id,e.model,e.expert ORDER BY MAX(e.started) DESC",
                    (account_id,),
                ).fetchall()
            ]
            legacy = c.execute(
                "SELECT COUNT(*) AS n FROM company_key_bindings b JOIN company_model_grants g ON g.account_id=b.account_id "
                "JOIN company_key_credential_requests r ON r.key_id=b.key_id AND r.started_at>=g.starts_at "
                "AND (b.bound_at IS NULL OR r.started_at>=b.bound_at) AND (b.closed_at IS NULL OR r.started_at<=b.closed_at) "
                "LEFT JOIN company_usage_tickets t ON t.request_id=r.request_id "
                "WHERE b.account_id=? AND t.request_id IS NULL",
                (account_id,),
            ).fetchone()["n"]
        return {
            **dict(state),
            "untracked": legacy,
            "details": details,
            "tokens": sum(int(x["input_tokens"]) + int(x["output_tokens"]) for x in details),
        }
