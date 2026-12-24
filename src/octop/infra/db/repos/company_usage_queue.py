"""Device-local retry queue for company calls only. No messages, files or upstream tokens."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos.company_usage import digest


@dataclass(frozen=True)
class Delivery:
    ticket_id: str
    receipt: str = field(repr=False)
    events: list[dict[str, Any]]
    final_count: int | None


class UsageQueue:
    def __init__(self, db: DatabasePool, authority: str) -> None:
        self.db = db
        self.authority = authority

    def register(self, receipt: str, expires: int) -> None:
        with self.db.transaction() as c:
            c.execute(
                "INSERT INTO company_usage_queue(ticket_id,authority,receipt,expires_at) VALUES (?,?,?,?)",
                (digest(receipt), self.authority, receipt, expires),
            )

    def start(self, receipt: str, model: str, expert: str, now: int) -> str:
        event = uuid.uuid4().hex
        with self.db.transaction() as c:
            result = c.execute(
                "INSERT INTO company_usage_outbox(event_id,ticket_id,model,expert,started) "
                "SELECT ?,ticket_id,?,?,? FROM company_usage_queue WHERE ticket_id=? AND authority=? AND expires_at>?",
                (
                    event,
                    model,
                    expert if re.fullmatch("[a-zA-Z0-9_-]{1,64}", expert) else "",
                    now,
                    digest(receipt),
                    self.authority,
                    now,
                ),
            )
            if result.rowcount != 1:
                raise ValueError("missing_or_expired_usage_receipt")
        return event

    def finish(self, event: str, usage: dict[str, Any]) -> None:
        if not usage["total_tokens"]:
            return
        with self.db.transaction() as c:
            c.execute(
                "UPDATE company_usage_outbox SET input_tokens=?,output_tokens=? WHERE event_id=? AND input_tokens IS NULL",
                (usage["input_tokens"], usage["output_tokens"], event),
            )

    def discard_rejected(self, event: str) -> None:
        """Remove only this local pre-dispatch placeholder, never a metered event."""
        with self.db.transaction() as c:
            c.execute(
                "DELETE FROM company_usage_outbox WHERE event_id=? AND input_tokens IS NULL "
                "AND output_tokens IS NULL AND ticket_id IN "
                "(SELECT ticket_id FROM company_usage_queue WHERE authority=?)",
                (event, self.authority),
            )

    def pending_count(self) -> int:
        with self.db.connect() as c:
            return int(
                c.execute(
                    "SELECT COUNT(*) AS n FROM company_usage_queue WHERE authority=?",
                    (self.authority,),
                ).fetchone()["n"]
            )

    def take(self, now: int) -> Delivery | None:
        with self.db.transaction() as c:
            # Expired upload capabilities can no longer be used. The corresponding
            # authority tickets remain open and still prevent automated release.
            c.execute("DELETE FROM company_usage_queue WHERE expires_at<?", (now - 30 * 86400,))
            lock = " FOR UPDATE SKIP LOCKED" if self.db.dialect == "postgresql" else ""
            row = c.execute(
                "SELECT * FROM company_usage_queue q WHERE q.authority=? AND q.retry_after<=? AND q.expires_at>=? AND "
                "(EXISTS(SELECT 1 FROM company_usage_outbox e WHERE e.ticket_id=q.ticket_id AND e.input_tokens IS NOT NULL) "
                "OR (q.expires_at<=? AND NOT EXISTS(SELECT 1 FROM company_usage_outbox e WHERE e.ticket_id=q.ticket_id))) "
                "ORDER BY q.retry_after,q.expires_at LIMIT 1" + lock,
                (self.authority, now, now - 30 * 86400, now - 60),
            ).fetchone()
            if not row:
                return None
            ticket = row["ticket_id"]
            c.execute(
                "UPDATE company_usage_queue SET retry_after=? WHERE ticket_id=?", (now + 30, ticket)
            )
            events = [
                dict(x)
                for x in c.execute(
                    "SELECT event_id,model,expert,started,input_tokens,output_tokens FROM company_usage_outbox "
                    "WHERE ticket_id=? AND input_tokens IS NOT NULL ORDER BY started,event_id LIMIT 100",
                    (ticket,),
                ).fetchall()
            ]
            return Delivery(ticket, row["receipt"], events, None if events else row["acknowledged"])

    def ack(self, batch: Delivery) -> None:
        with self.db.transaction() as c:
            if batch.final_count is not None:
                c.execute("DELETE FROM company_usage_queue WHERE ticket_id=?", (batch.ticket_id,))
                return
            count = 0
            for event in batch.events:
                count += c.execute(
                    "DELETE FROM company_usage_outbox WHERE ticket_id=? AND event_id=?",
                    (batch.ticket_id, event["event_id"]),
                ).rowcount
            c.execute(
                "UPDATE company_usage_queue SET acknowledged=acknowledged+?,retry_after=0 WHERE ticket_id=?",
                (count, batch.ticket_id),
            )
