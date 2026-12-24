"""Owner-scoped persistence for customer archives and their durable work ledger."""

from __future__ import annotations

import json
from typing import Any

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import DbRow, now_ts
from octop.infra.utils.ulid import new_ulid

TABLES = {
    "customers": ("customers", "customer_id"),
    "items": ("customer_archive_items", "archive_item_id"),
    "links": ("customer_archive_links", "archive_link_id"),
    "followups": ("customer_followups", "followup_id"),
    "jobs": ("customer_archive_jobs", "archive_job_id"),
}


def unpack(row: DbRow, public_key: str) -> dict[str, Any]:
    payload: dict[str, Any] = json.loads(row["payload"])
    return {
        **payload,
        **{key: row[key] for key in dict(row) if key not in {"payload", "id"}},
        "id": str(row[public_key]),
    }


class CustomerRepo:
    def __init__(self, db: DatabasePool) -> None:
        self.db = db

    def list_records(self, kind: str, user_id: int, *, trash: bool = False) -> list[dict[str, Any]]:
        table, key = TABLES[kind]
        predicate = "IS NOT NULL" if trash else "IS NULL"
        with self.db.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM {table} WHERE user_id=? AND deleted_at {predicate} "
                "ORDER BY updated_at DESC,id DESC",
                (user_id,),
            ).fetchall()
        return [unpack(row, key) for row in rows]

    def get(self, kind: str, user_id: int, public_id: str) -> dict[str, Any] | None:
        table, key = TABLES[kind]
        with self.db.connect() as conn:
            row = conn.execute(
                f"SELECT * FROM {table} WHERE {key}=? AND user_id=?", (public_id, user_id)
            ).fetchone()
        return unpack(row, key) if row is not None else None

    def find(self, kind: str, user_id: int, column: str, value: str) -> dict[str, Any] | None:
        allowed = {"items": "source_key", "jobs": "job_key"}
        if allowed.get(kind) != column:
            raise ValueError("unsupported lookup")
        table, key = TABLES[kind]
        with self.db.connect() as conn:
            row = conn.execute(
                f"SELECT * FROM {table} WHERE user_id=? AND {column}=?", (user_id, value)
            ).fetchone()
        return unpack(row, key) if row is not None else None

    def create(
        self, kind: str, user_id: int, payload: dict[str, Any], **columns: Any
    ) -> dict[str, Any]:
        table, key = TABLES[kind]
        public_id, ts = new_ulid(), now_ts()
        allowed = {
            "customers": set(),
            "items": {"source_key"},
            "links": {"customer_id", "archive_item_id"},
            "followups": {"customer_id"},
            "jobs": {"job_key", "state", "run_after", "attempts"},
        }
        if set(columns) - allowed[kind]:
            raise ValueError("unsupported columns")
        data = {
            key: public_id,
            "user_id": user_id,
            "payload": json.dumps(payload, ensure_ascii=False),
            "created_at": ts,
            "updated_at": ts,
            **columns,
        }
        with self.db.transaction() as conn:
            conn.execute(
                f"INSERT INTO {table} ({','.join(data)}) VALUES ({','.join('?' for _ in data)})",
                tuple(data.values()),
            )
        result = self.get(kind, user_id, public_id)
        assert result is not None
        return result

    def transfer_private_report(self, user_id: int, item_id: str, customer_id: str) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE customer_archive_links SET customer_id=?,updated_at=? "
                "WHERE user_id=? AND archive_item_id=? AND deleted_at IS NULL",
                (customer_id, now_ts(), user_id, item_id),
            )

    def save_private_report(
        self, user_id: int, customer_id: str, data: dict[str, Any]
    ) -> dict[str, Any]:
        """Save an immutable local report and its customer link in one transaction."""
        item_id, link_id, ts = new_ulid(), new_ulid(), now_ts()
        with self.db.transaction() as conn:
            if not conn.execute(
                "SELECT 1 FROM customers WHERE user_id=? AND customer_id=? AND deleted_at IS NULL",
                (user_id, customer_id),
            ).fetchone():
                raise ValueError("unknown_customer")
            conn.execute(
                "INSERT INTO customer_archive_items "
                "(archive_item_id,user_id,source_key,payload,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                (
                    item_id,
                    user_id,
                    f"local-report:{item_id}",
                    json.dumps(data, ensure_ascii=False),
                    ts,
                    ts,
                ),
            )
            conn.execute(
                "INSERT INTO customer_archive_links "
                "(archive_link_id,user_id,customer_id,archive_item_id,payload,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                (link_id, user_id, customer_id, item_id, '{"manual":true,"excerpt":""}', ts, ts),
            )
        return {"id": item_id, "created_at": ts, "customer_id": customer_id}

    def update(
        self, kind: str, user_id: int, public_id: str, payload: dict[str, Any], **columns: Any
    ) -> dict[str, Any]:
        table, key = TABLES[kind]
        if set(columns) - {"deleted_at", "state", "run_after", "attempts"}:
            raise ValueError("unsupported update")
        data = {
            "payload": json.dumps(payload, ensure_ascii=False),
            "updated_at": now_ts(),
            **columns,
        }
        with self.db.transaction() as conn:
            conn.execute(
                f"UPDATE {table} SET {','.join(f'{k}=?' for k in data)} WHERE {key}=? AND user_id=?",
                (*data.values(), public_id, user_id),
            )
        result = self.get(kind, user_id, public_id)
        assert result is not None
        return result

    def due(self, ts: int) -> list[dict[str, Any]]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM customer_archive_jobs WHERE state='pending' AND run_after<=? "
                "AND deleted_at IS NULL ORDER BY run_after,id LIMIT 1",
                (ts,),
            ).fetchall()
        return [unpack(row, "archive_job_id") for row in rows]

    def resume(self) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE customer_archive_jobs SET state='pending' WHERE state='processing'"
            )

    def claim(self, job_id: str) -> bool:
        with self.db.transaction() as conn:
            result = conn.execute(
                "UPDATE customer_archive_jobs SET state='processing',attempts=attempts+1 "
                "WHERE archive_job_id=? AND state='pending'",
                (job_id,),
            )
            return bool(result.rowcount)

    def owners(self) -> list[int]:
        with self.db.connect() as conn:
            return [int(row[0]) for row in conn.execute("SELECT id FROM users").fetchall()]
