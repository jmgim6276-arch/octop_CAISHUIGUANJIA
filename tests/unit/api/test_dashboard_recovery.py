"""Real stream ownership and approval recovery, with no network or model."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from octop.api.routers.chat import routes
from octop.api.routers.chat.models import HitlResumeBody
from octop.api.routers.chat.resume_stream import resuming, start_resume, stop_resume
from octop.infra.gateway.hitl.coordinator import HitlChannelCoordinator, HitlStreamContext
from octop.infra.gateway.hitl.recovery import recover_dashboard_turn

CTX = HitlStreamContext("thread", "agent", 7, "session", "dashboard")
ACTION = {"name": "edit_file", "description": "review", "requires_confirmation": True}
PAYLOAD = {
    "action_requests": [ACTION],
    "review_configs": [{"action_name": "edit_file", "allowed_decisions": ["approve", "reject"]}],
}


@pytest.mark.asyncio
async def test_lost_sse_reader_does_not_abort_or_block_the_graph():
    store = object()
    done = asyncio.Event()

    async def frames():
        for i in range(140):
            yield str(i)
        done.set()

    stream = start_resume(store, 7, "agent", "thread", "pending", frames())
    assert await anext(stream) == "0"
    assert resuming(store, 7, "agent", "thread")
    assert not stop_resume(store, 8, "agent", "thread", "pending")
    await stream.aclose()
    await asyncio.wait_for(done.wait(), 2)
    await asyncio.sleep(0)
    assert not resuming(store, 7, "agent", "thread")


@pytest.mark.asyncio
async def test_explicit_stop_and_account_scope():
    store = object()

    async def frames():
        yield "one"
        await asyncio.Event().wait()

    stream = start_resume(store, 7, "agent", "thread", "pending", frames())
    assert await anext(stream) == "one"
    assert not stop_resume(store, 7, "other", "thread", "pending")
    assert stop_resume(store, 7, "agent", "thread", "pending")
    assert [f async for f in stream] == []


@pytest.mark.asyncio
async def test_recover_only_active_checkpoint_and_issue_fresh_id():
    coordinator = HitlChannelCoordinator()
    state = SimpleNamespace(interrupts=[SimpleNamespace(value=PAYLOAD)])
    graph = SimpleNamespace(aget_state=AsyncMock(return_value=state))
    registry = SimpleNamespace(get_agent=lambda aid: SimpleNamespace(graph=graph))
    archive = MagicMock()
    archive.interrupted_turn.return_value = ("old", "paused")
    for data in [archive, None]:
        assert not await recover_dashboard_turn(
            data, registry, coordinator, CTX, messages=[], is_busy=lambda: False
        )
    record = coordinator.store.resolve_pending_for_thread("thread", agent_id="agent", user_id=7)
    assert record and record.action_requests[0]["requires_confirmation"]
    assert (
        coordinator.store.resolve_pending_for_thread("thread", agent_id="agent", user_id=8) is None
    )
    assert len(coordinator.store.pending_thread_ids(agent_id="agent", user_id=7)) == 1
    coordinator.store.mark_resolved(record.pending_id, "approved")
    archive.interrupted_turn.return_value = ("old", "interrupted")
    assert await recover_dashboard_turn(
        archive, registry, coordinator, CTX, messages=[], is_busy=lambda: False
    )
    assert not coordinator.store.pending_thread_ids(agent_id="agent", user_id=7)
    archive.interrupted_turn.return_value = ("old", "paused")
    assert not await recover_dashboard_turn(
        archive, registry, coordinator, CTX, messages=[], is_busy=lambda: True
    )
    assert not coordinator.store.pending_thread_ids(agent_id="agent", user_id=7)


@pytest.mark.asyncio
async def test_claim_is_single_use_and_bound_to_current_account(monkeypatch):
    monkeypatch.setattr(routes, "assert_agent_access", lambda *_: None)
    monkeypatch.setattr(routes, "resolve_request_locale", lambda *_: "zh")
    coordinator = HitlChannelCoordinator()
    record = coordinator.register_from_request(PAYLOAD, ctx=CTX)
    calls = []

    async def run(**values):
        calls.append(values["decisions"])
        yield {"type": "token", "content": "continued"}

    processor = SimpleNamespace(hitl_coordinator=coordinator, iter_hitl_resume_chunks=run)
    server = SimpleNamespace(
        app_runtime=SimpleNamespace(gateway=SimpleNamespace(processor=processor))
    )

    async def submit(uid=7, **extra):
        params = {
            "thread_id": "thread",
            "decisions": [{"type": "approve"}],
            "pending_id": record.pending_id,
            **extra,
        }
        return await routes.resume_hitl(
            "agent", HitlResumeBody(**params), MagicMock(), SimpleNamespace(id=uid), server
        )

    async def output(response):
        return "".join([frame async for frame in response.body_iterator])

    assert "error" in await output(await submit(uid=9))
    with pytest.raises(routes.HTTPException):
        await submit(pending_id=None)
    with pytest.raises(routes.HTTPException):
        await submit(hitl_policy={"mode": "allow_all"})
    with pytest.raises(routes.HTTPException):
        await submit(decisions=[{"type": "edit", "edited_action": {"name": "edit_file"}}])
    first = await submit()
    second = await submit()
    assert "error" in await output(second)
    assert "continued" in await output(first)
    assert len(calls) == 1
    assert "error" in await output(await submit(pending_id=None))
