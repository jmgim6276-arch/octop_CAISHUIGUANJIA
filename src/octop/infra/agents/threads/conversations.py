"""Read-only conversation summaries. No checkpoint I/O or agent startup."""

from __future__ import annotations

from typing import Any

from octop.infra.db.pool import DatabasePool
from octop.infra.history.service import HistoryArchive

# Match assert_agent_access_row. Admin privileges grant access to experts,
# never to another person's conversations or customer archive.
CONVERSATION_SCOPE = "t.user_id=? AND (a.user_id=? OR a.is_shared=1 OR ?=1)"


def _json_field(db: DatabasePool, column: str, *path: str) -> str:
    """Only used with constant paths below. Do not return message bodies."""
    if db.dialect == "postgresql":
        return f"({column}::json #>> '{{{','.join(path)}}}')"
    selector = "".join(f"[{key}]" if key.isdigit() else f".{key}" for key in path)
    return f"CASE WHEN json_valid({column}) THEN json_extract({column}, '${selector}') END"


def conversation_rows(
    db: DatabasePool,
    *,
    user_id: int,
    is_admin: bool,
    agent: str | None = None,
) -> list[dict[str, Any]]:
    """One owner-scoped list across experts and teams; no per-expert requests."""
    error = _json_field(db, "m.message_json", "data", "additional_kwargs", "octop_stream_error")
    tool = _json_field(db, "m.message_json", "data", "tool_calls", "0", "name")
    chosen = _json_field(db, "h.message_json", "data", "additional_kwargs", "customer_id")
    thread = _json_field(db, "i.payload", "thread_id")
    name = _json_field(db, "c.payload", "name")
    params: list[Any] = [user_id, user_id, int(is_admin)]
    scope = CONVERSATION_SCOPE
    if agent:
        scope += " AND t.agent_id=?"
        params.append(agent)
    with db.connect() as conn:
        rows = conn.execute(
            f"""SELECT t.thread_id, t.agent_id, t.title, t.last_active, t.created_at,
                       t.channel_type, t.pinned, t.pending_plan_path, a.name AS agent_name,
                       a.kind AS source, m.role AS last_role, {error} AS stream_error, {tool} AS last_tool,
                       (SELECT {chosen} FROM thread_messages h WHERE h.thread_id=t.thread_id
                         AND h.role IN ('human','user') ORDER BY h.seq DESC LIMIT 1) AS chosen_customer
                FROM threads t JOIN agents a ON a.agent_id=t.agent_id
                LEFT JOIN thread_messages m ON m.thread_id=t.thread_id
                 AND m.seq=(SELECT MAX(tail.seq) FROM thread_messages tail WHERE tail.thread_id=t.thread_id)
                WHERE {scope}
                ORDER BY t.pinned DESC,t.last_active DESC,t.created_at DESC,t.thread_id DESC""",
            tuple(params),
        ).fetchall()
        if not rows:
            return []
        active_customers = {
            c["customer_id"]: c["customer_name"]
            for c in conn.execute(
                f"SELECT customer_id, {name} AS customer_name FROM customers c WHERE user_id=? AND deleted_at IS NULL",
                (user_id,),
            ).fetchall()
        }
        links = conn.execute(
            f"""SELECT DISTINCT {thread} AS thread_id, l.customer_id, l.deleted_at
                FROM customer_archive_items i
                JOIN customer_archive_links l ON l.archive_item_id=i.archive_item_id AND l.user_id=i.user_id
                WHERE i.user_id=? AND i.deleted_at IS NULL
                ORDER BY l.customer_id""",
            (user_id,),
        ).fetchall()
    customers: dict[str, dict[str, str]] = {}
    for link in links:
        if link["thread_id"]:
            labels = customers.setdefault(str(link["thread_id"]), {})
            cid = link["customer_id"]
            if cid in active_customers and link["deleted_at"] is None:
                labels[cid] = active_customers[cid] or ""
    result = []
    for row in rows:
        labels = customers.get(row["thread_id"], {})
        # Explicit archive edits (including removals) override the latest message's selection.
        cid = row["chosen_customer"]
        if row["thread_id"] not in customers and cid in active_customers:
            labels[cid] = active_customers[cid] or ""
        result.append(
            {**dict(row), "customer_ids": list(labels), "customer_names": list(labels.values())}
        )
    return result


def last_turn_states(
    archive: HistoryArchive | None, thread_ids: list[str]
) -> dict[tuple[str, str], str]:
    """Read the latest turn per visible thread in batches, including migrated histories."""
    result: dict[tuple[str, str], str] = {}
    if not archive or not archive.store.path.exists():
        return result
    with archive.store.db.connect() as conn:
        for pos in range(0, len(thread_ids), 400):
            ids = thread_ids[pos : pos + 400]
            placeholders = ",".join("?" for _ in ids)
            rows = conn.execute(
                f"""SELECT thread_id, agent_id, status FROM (
                    SELECT s.thread_id,s.agent_id,t.status,
                        ROW_NUMBER() OVER (PARTITION BY s.thread_id ORDER BY t.started_at DESC,t.id DESC) AS ranking
                    FROM segments s JOIN turns t ON t.segment_id=s.id
                    WHERE s.thread_id IN ({placeholders})
                ) WHERE ranking=1""",
                tuple(ids),
            ).fetchall()
            for row in rows:
                result[(row["agent_id"], row["thread_id"])] = row["status"]
    return result
