"""Restore a pending card from a stopped dashboard graph, never from client data."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from octop.infra.gateway.hitl.coordinator import HitlChannelCoordinator, HitlStreamContext
from octop.infra.gateway.hitl.format import normalize_hitl_request, parse_action_requests
from octop.infra.history.service import HistoryArchive


async def recover_dashboard_turn(
    archive: HistoryArchive | None,
    registry: Any,
    coordinator: HitlChannelCoordinator,
    ctx: HitlStreamContext,
    *,
    messages: list[dict[str, Any]],
    is_busy: Callable[[], bool],
) -> bool:
    """True means offer manual continuation. A live checkpoint gets a fresh card instead."""
    if ctx.channel_type != "dashboard":
        return False
    turn = (
        await asyncio.to_thread(archive.interrupted_turn, ctx.agent_id, ctx.thread_id)
        if archive
        else None
    )
    if turn and turn[1] not in ("paused", "active"):
        return True
    if not turn:
        # Legacy history has no status column. Avoid loading a whole graph
        # for a completed answer. A tool request or a missing reply can be pending.
        last = messages[-1] if messages else {}
        blocks = last.get("content") or []
        if last.get("role") == "assistant" and not any(
            isinstance(block, dict) and block.get("type") == "tool_use" for block in blocks
        ):
            return False
    # Only inspect the authenticated owner's live graph. History text and
    # serialized tool calls aren't proof that an action is still interruptible.
    try:
        graph = registry.get_agent(ctx.agent_id).graph
        state = await graph.aget_state({"configurable": {"thread_id": ctx.thread_id}})
    except Exception:
        logging.getLogger(__name__).debug("Graph unavailable for interrupted turn", exc_info=True)
        return bool(turn and turn[1] != "paused")
    interrupts = getattr(state, "interrupts", ()) or ()
    if not interrupts:
        return bool(
            (turn and turn[1] == "active") or (not turn and getattr(state, "next", ()) and messages)
        )
    if len(interrupts) != 1:
        return False
    payload = normalize_hitl_request(interrupts[0].value)
    actions = parse_action_requests(payload)
    if not actions:
        return False
    # Re-opening the application must never confer permission for older requests.
    for action in actions:
        if action["name"] != "ask_user_question":
            action["requires_confirmation"] = True
    if (
        turn
        and archive
        and await asyncio.to_thread(archive.interrupted_turn, ctx.agent_id, ctx.thread_id) != turn
    ):
        return False
    existing = coordinator.store.resolve_pending_for_thread(
        ctx.thread_id, agent_id=ctx.agent_id, user_id=ctx.user_id
    )
    if not existing and not is_busy():
        coordinator.register_from_request({**payload, "action_requests": actions}, ctx=ctx)
    return False
