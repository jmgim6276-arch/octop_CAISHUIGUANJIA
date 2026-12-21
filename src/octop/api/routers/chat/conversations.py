"""Task list for the signed-in user's workbench and history pages."""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query

from octop.api.deps import current_user, get_server
from octop.api.routers.chat.resume_stream import resuming
from octop.infra.agents.threads.conversations import conversation_rows, last_turn_states

router = APIRouter()


def _status(row: dict[str, Any], archived: str | None, *, pending: bool, running: bool) -> str:
    # A paused graph may still own a live websocket until the approval is submitted.
    if pending:
        return "pending"
    if running:
        return "running"
    if row["pending_plan_path"]:
        return "pending"
    if archived:
        # The history endpoint rehydrates paused approval cards from the graph on open.
        if archived == "paused":
            return "pending"
        return "completed" if archived == "complete" else "interrupted"
    if row["last_role"] is None:
        return "idle"
    if row["stream_error"] or row["last_tool"] or row["last_role"] not in ("ai", "assistant"):
        return "interrupted"
    return "completed"


@router.get("/conversations", summary="List my conversations across accessible experts")
async def list_conversations(
    status: Literal["pending", "running", "completed"] | None = None,
    source: Literal["expert", "team", "cloud"] | None = None,
    agent: str | None = None,
    customer: str | None = None,
    q: str = "",
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    runtime = server.app_runtime
    gateway = runtime.gateway
    store = gateway.processor.hitl_coordinator.store
    rows = await asyncio.to_thread(
        conversation_rows, server.services.db, user_id=user.id, is_admin=user.is_admin, agent=agent
    )
    query = q.strip().casefold()
    selected = [
        row
        for row in rows
        if (not source or source == row["source"])
        and (not customer or customer in row["customer_ids"])
        and (
            not query
            or any(
                query in (v or "").casefold()
                for v in (row["title"], row["agent_name"], *row["customer_names"])
            )
        )
    ]
    turns = await asyncio.to_thread(
        last_turn_states,
        getattr(runtime, "history_archive", None),
        [row["thread_id"] for row in selected],
    )
    pending: dict[str, frozenset[str]] = {}
    counts = {"all": 0, "pending": 0, "running": 0, "completed": 0}
    visible: list[dict[str, Any]] = []
    for row in selected:
        aid, tid = row["agent_id"], row["thread_id"]
        if aid not in pending:
            pending[aid] = store.pending_thread_ids(agent_id=aid, user_id=user.id)
        state = _status(
            row,
            turns.get((aid, tid)),
            pending=tid in pending[aid],
            running=gateway.ws_hub.is_turn_active(tid) or resuming(store, user.id, aid, tid),
        )
        if state == "idle" and not (row["last_active"] or row["title"]):
            continue
        counts["all"] += 1
        if state in counts:
            counts[state] += 1
        if (
            (status and status != state)
            or counts[status or "all"] <= offset
            or len(visible) >= limit
        ):
            continue
        visible.append(
            {
                "thread_id": tid,
                "agent_id": aid,
                "agent_name": row["agent_name"],
                "title": row["title"],
                "source": row["source"],
                "channel_type": row["channel_type"],
                "last_active": row["last_active"] or row["created_at"],
                "pinned": bool(row["pinned"]),
                "customer_ids": row["customer_ids"],
                "customer_names": row["customer_names"],
                "status": state,
            }
        )
    return {"rows": visible, "counts": counts, "total": counts[status or "all"]}
