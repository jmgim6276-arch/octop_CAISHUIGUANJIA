"""Bundled desktop expert startup, without real models, user files or remote sessions."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from tests.unit.test_company_content_client import cache_fixture, release  # noqa: F401
from tests.unit.test_company_content_install import installer_fixture  # noqa: F401
from tests.unit.test_company_content_release import source_fixture  # noqa: F401

from octop.api import deps
from octop.infra.agents.manager import AgentManager
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.proactive.service import ProactiveCareService


@pytest.fixture
def client(installer):
    manager = installer.manager
    manager._config = replace(
        manager.octop_config,
        company_auth_mode="client",
        company_content_bundle_dir="company-content",
        company_auth_url="http://127.0.0.1:8099",
    )
    manager._repos.user_repo.create(username="other", role="user")
    return manager


def _populate(manager: AgentManager, owners: dict[str, int]) -> None:
    users: dict[str, dict] = {}
    for aid, uid in owners.items():
        manager._repos.agent_repo.create(user_id=uid, agent_id=aid, name=aid)
        manager._repos.agent_repo.set_state(aid, "running")
        users.setdefault(
            str(uid), {"version": "1.2.3", "default_skills_seeded": True, "experts": {}}
        )["experts"][aid] = {"agent_id": aid, "installed": True}
    path = manager.paths.root / "company-content-client" / "state.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"users": users}), encoding="utf-8")


async def test_client_boot_keeps_shared_background_legacy_and_team_members(client, monkeypatch):
    _populate(client, {"mine": 1, "shared": 1, "channel": 1, "cron": 1, "stopped": 1, "member": 2})
    repo = client._repos.agent_repo
    repo.create(user_id=2, agent_id="team", name="team", kind="team")
    repo.create(user_id=1, agent_id="personal", name="personal")
    repo.set_shared("shared", True)
    repo.set_state("stopped", "stopped")
    client._repos.channel_repo.create(
        channel_id="demo", user_id=1, agent_id="channel", kind="test", name="test", config_json="{}"
    )
    client._repos.cron_repo.create(
        cron_id="job",
        user_id=1,
        agent_id="cron",
        trigger="0 9 * * *",
        prompt="hello",
        session_key="session",
    )
    booted = []

    async def one(row, *, init_workspace=True):
        booted.append((row.agent_id, init_workspace))
        repo.set_state(row.agent_id, "running")

    monkeypatch.setattr(client, "_start_agent", one)
    await client.boot()
    try:
        assert {aid for aid, _ in booted} == {
            "shared",
            "channel",
            "cron",
            "member",
            "team",
            "personal",
        }
        assert repo.get("mine").last_state == "starting"
        assert repo.get("stopped").last_state == "stopped"
        client.client_startup.activate(1)
        await asyncio.wait_for(client.client_startup.ready("mine", owner=1), 3)
        assert booted[-1] == ("mine", True)
        assert repo.get("mine").last_state == "running"
    finally:
        await client.shutdown()


def test_bad_metadata_or_non_client_keeps_existing_startup(client):
    _populate(client, {"a": 1})
    rows = client.list_rows()
    client._config = replace(client._config, company_auth_mode="local")
    client.client_startup.plan(rows)
    assert not client.client_startup.pending("a")
    client._config = replace(client._config, company_auth_mode="client")
    path = client.paths.root / "company-content-client" / "state.json"
    path.write_bytes(b"invalid")
    client.client_startup.plan(rows)
    assert not client.client_startup.pending("a")


async def test_selected_agent_preempts_only_own_queue_and_survives_cancel(client, monkeypatch):
    ids = {"a": 1, "b": 1, "c": 1, "d": 2}
    _populate(client, ids)
    startup = client.client_startup
    startup.plan(client.list_rows())
    repo = client._repos.agent_repo
    for aid in ids:
        repo.set_state(aid, "starting")
    entered = asyncio.Event()
    release_first = asyncio.Event()
    calls = []

    async def start(row, *, init_workspace):
        calls.append(row.agent_id)
        if row.agent_id == "a":
            entered.set()
            await release_first.wait()
        repo.set_state(row.agent_id, "running")

    monkeypatch.setattr(client, "_boot_one", start)
    startup.activate(1)
    await asyncio.wait_for(entered.wait(), 2)
    startup.activate(1)
    await startup.ready("d", owner=1)
    cancelled = asyncio.create_task(startup.ready("c", owner=1))
    await asyncio.sleep(0)
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    others = [asyncio.create_task(startup.ready("c", owner=1)) for _ in range(3)]
    await asyncio.sleep(0)
    release_first.set()
    await asyncio.wait_for(asyncio.gather(*others), 2)
    await asyncio.wait_for(startup.ready("b", owner=1), 2)
    assert calls == ["a", "c", "b"]
    assert startup.pending("d")
    await startup.shutdown()


async def test_deferred_warmup_respects_update_stop_disable_delete_and_exit(client, monkeypatch):
    ids = {"a": 1, "b": 1, "c": 1, "d": 2}
    _populate(client, ids)
    startup = client.client_startup
    startup.plan(client.list_rows())
    repo = client._repos.agent_repo
    for aid in ids:
        repo.set_state(aid, "starting")
    boot = AsyncMock()
    monkeypatch.setattr(client, "_boot_one", boot)
    assert client.try_begin_content_update()
    startup.activate(1)
    await asyncio.sleep(0)
    repo.set_state("a", "stopped")
    repo.delete("b")
    repo.set_enabled("c", False)
    client.end_content_update()
    await asyncio.wait_for(startup.ready("c", owner=1), 2)
    await asyncio.sleep(0)
    assert client.try_begin_content_update()
    startup.activate(2)
    await asyncio.sleep(0)
    await asyncio.wait_for(startup.shutdown(), 2)
    client.end_content_update()
    boot.assert_not_awaited()


async def test_automatic_push_starts_only_its_own_target(client, monkeypatch):
    _populate(client, {"a": 1, "b": 1})
    startup = client.client_startup
    startup.plan(client.list_rows())
    repo = client._repos.agent_repo
    for aid in ["a", "b"]:
        repo.set_state(aid, "starting")
    boot = AsyncMock()
    monkeypatch.setattr(client, "_boot_one", boot)
    monkeypatch.setattr(client, "get_agent", Mock(return_value=SimpleNamespace(memory=None)))
    allowed = False

    @asynccontextmanager
    async def authorize(uid):
        assert uid == 1
        if not allowed:
            raise OctopError(ErrorCode.COMPANY_SESSION_REVOKED, "expired")
        assert not client.try_begin_content_update()
        yield

    accounts = SimpleNamespace(track_task=authorize)
    monkeypatch.setattr(SharedServices, "company_client", property(lambda _: accounts))
    care = ProactiveCareService(agent_manager=client, gateway=Mock(), care_push_repo=Mock())
    await care.run("b", "sample")
    assert client.try_begin_content_update()
    allowed = True
    await care.run("b", "sample")
    client.end_content_update()
    boot.assert_not_awaited()
    client.get_agent.assert_not_called()
    await care.run("b", "sample")
    assert not client._active_invocations
    boot.assert_awaited_once_with(repo.get("b"), init_workspace=True)
    assert startup.pending("a")
    await startup.shutdown()


async def test_only_verified_full_access_warms_existing_user(client, monkeypatch):
    _populate(client, {"a": 1, "b": 2})
    client.client_startup.plan(client.list_rows())
    for aid in ("a", "b"):
        client._repos.agent_repo.set_state(aid, "starting")
    user = SimpleNamespace(id=1)
    identity = SimpleNamespace(access="restricted")
    accounts = SimpleNamespace(
        verify=AsyncMock(return_value=identity), local_permissions=lambda _: []
    )
    runtime = SimpleNamespace(agent_registry=client)
    server = SimpleNamespace(app_runtime=runtime)
    monkeypatch.setattr("octop.infra.company_accounts.client.client_for", lambda _: accounts)
    monkeypatch.setattr(deps, "_decode", lambda *_: {"company_session": "example"})
    boot = AsyncMock()
    monkeypatch.setattr(client, "_boot_one", boot)
    await deps.ensure_company_access(server, user, "sample", allow_restricted=True)
    await asyncio.sleep(0)
    boot.assert_not_awaited()
    accounts.verify.side_effect = OctopError(ErrorCode.COMPANY_SESSION_REVOKED, "expired")
    with pytest.raises(OctopError):
        await deps.ensure_company_access(server, user, "sample")
    boot.assert_not_awaited()
    accounts.verify.side_effect = None
    identity.access = "full"
    await deps.ensure_company_access(server, user, "sample")
    req = SimpleNamespace(state=SimpleNamespace(octop_user=user), path_params={"agent_id": "a"})
    assert await deps.current_user(req, server) is user
    boot.assert_awaited_once_with(client.get_row("a"), init_workspace=True)
    assert client.client_startup.pending("b")
    await client.client_startup.shutdown()


async def test_only_committed_first_login_skips_duplicate_workspace_seed(
    installer, source, cache, monkeypatch
):
    manager = installer.manager
    key, cached = cache
    package = release(source, key, cached)
    await installer.apply(package, 1, first_login=True)
    agent_id = installer.state()["users"]["1"]["experts"]["tax-expert"]["agent_id"]
    manager.start.assert_not_awaited()
    assert not (installer.root / "pending.json").exists()
    assert manager.get_row(agent_id).last_state == "starting"
    assert manager.client_startup.pending(agent_id)
    boot = AsyncMock()
    monkeypatch.setattr(manager, "_boot_one", boot)
    manager.client_startup.activate(1)
    await manager.client_startup.ready(agent_id, owner=1)
    boot.assert_awaited_once_with(manager.get_row(agent_id), init_workspace=False)
    await manager.client_startup.shutdown()


async def test_second_account_can_join_during_first_account_warmup(
    installer, client, source, cache, monkeypatch
):
    key, cached = cache
    package = release(source, key, cached)
    await installer.apply(package, 1, first_login=True)
    entered = asyncio.Event()
    release_first = asyncio.Event()

    async def start(row, *, init_workspace):
        entered.set()
        await release_first.wait()
        client._repos.agent_repo.set_state(row.agent_id, "running")

    monkeypatch.setattr(client, "_boot_one", start)
    client.client_startup.activate(1)
    await asyncio.wait_for(entered.wait(), 2)
    joining = asyncio.create_task(
        installer.apply(package, 2, baseline_release=package, first_login=True)
    )
    try:
        await asyncio.sleep(0)
        release_first.set()
        await joining
        assert set(installer.state()["users"]) == {"1", "2"}
        assert client.client_startup.pending(
            installer.state()["users"]["2"]["experts"]["tax-expert"]["agent_id"]
        )
        client.reload.assert_not_awaited()
    finally:
        release_first.set()
        await client.client_startup.shutdown()


async def test_cancel_after_journal_removal_keeps_warmup_on_next_login(
    installer, client, source, cache, monkeypatch
):
    key, cached = cache
    package = release(source, key, cached)
    to_thread = asyncio.to_thread

    async def cancel_after_unlink(func, *args, **kwargs):
        result = await to_thread(func, *args, **kwargs)
        if (
            getattr(func, "__self__", None) == installer.root / "pending.json"
            and getattr(func, "__name__", None) == "unlink"
        ):
            raise asyncio.CancelledError
        return result

    monkeypatch.setattr(asyncio, "to_thread", cancel_after_unlink)
    with pytest.raises(asyncio.CancelledError):
        await installer.apply(package, 1, first_login=True)
    aid = installer.state()["users"]["1"]["experts"]["tax-expert"]["agent_id"]
    assert not (installer.root / "pending.json").exists()
    assert client._content_update_hold is None
    boot = AsyncMock()
    monkeypatch.setattr(client, "_boot_one", boot)
    client.client_startup.activate(1)
    await asyncio.wait_for(client.client_startup.ready(aid, owner=1), 2)
    boot.assert_awaited_once_with(client.get_row(aid), init_workspace=False)
    await client.client_startup.shutdown()


async def test_incomplete_update_refuses_queued_and_future_requests(
    installer, client, source, cache, monkeypatch
):
    key, cached = cache
    package = release(source, key, cached)
    await installer.apply(package, 1, first_login=True)
    aid = installer.state()["users"]["1"]["experts"]["tax-expert"]["agent_id"]
    boot = AsyncMock()
    monkeypatch.setattr(client, "_boot_one", boot)
    monkeypatch.setattr(installer.packages, "activate", Mock(side_effect=OSError("interrupted")))
    next_package = release(source, key, cached, "1.0.1")
    change = asyncio.create_task(installer.apply(next_package, 1))
    await asyncio.sleep(0)
    assert client._content_update_hold is not None
    client.client_startup.activate(1)
    queued = asyncio.create_task(client.client_startup.ready(aid, owner=1))
    with pytest.raises(OSError, match="interrupted"):
        await change
    for waiter in [queued, client.client_startup.ready(aid, owner=1)]:
        with pytest.raises(OctopError) as info:
            await asyncio.wait_for(waiter, 2)
        assert info.value.code == ErrorCode.COMPANY_CONTENT_BUSY
    assert not client.begin_content_edit()
    boot.assert_not_awaited()
    await client.client_startup.shutdown()


async def test_reload_does_not_skip_delayed_workspace_repair(client, monkeypatch):
    _populate(client, {"a": 1})
    startup = client.client_startup
    startup.plan(client.list_rows())
    client._repos.agent_repo.set_state("a", "starting")
    harness = SimpleNamespace(shared_factory=object(), arebuild_agent=AsyncMock())
    monkeypatch.setattr(client, "_harness_manager", harness)
    await client._reload_agent("a")
    harness.arebuild_agent.assert_not_awaited()
    boot = AsyncMock()
    monkeypatch.setattr(client, "_boot_one", boot)
    startup.activate(1)
    await asyncio.wait_for(startup.ready("a", owner=1), 2)
    boot.assert_awaited_once_with(client.get_row("a"), init_workspace=True)
    await startup.shutdown()


@pytest.mark.parametrize("error", [RuntimeError, asyncio.CancelledError])
async def test_foreground_pauses_background_until_failure_or_cancel(client, monkeypatch, error):
    _populate(client, {"a": 1, "b": 1})
    startup = client.client_startup
    startup.plan(client.list_rows())
    for aid in ("a", "b"):
        client._repos.agent_repo.set_state(aid, "starting")
    restored = asyncio.Event()
    calls = []

    async def start(row, **kwargs):
        calls.append(row.agent_id)
        if row.agent_id == "a":
            restored.set()

    monkeypatch.setattr(client, "_boot_one", start)
    client._config = replace(client._config, company_auth_mode="local")
    with pytest.raises(error):
        async with client._track_invocation("b"):
            startup.activate(1)
            await asyncio.wait_for(startup.ready("b", owner=1), 2)
            await asyncio.sleep(0)
            assert calls == ["b"]
            raise error
    await asyncio.wait_for(restored.wait(), 2)
    assert calls == ["b", "a"]
    await startup.shutdown()


async def test_first_queued_message_yields_to_selected_agent_and_then_active_call(
    client, monkeypatch
):
    _populate(client, {"a": 1, "b": 1, "c": 2})
    startup = client.client_startup
    startup.plan(client.list_rows())
    for aid in ("a", "b", "c"):
        client._repos.agent_repo.set_state(aid, "starting")
    idle = asyncio.Event()
    calls = []

    async def start(row, **kwargs):
        calls.append(row.agent_id)
        if row.agent_id == "a":
            idle.set()

    monkeypatch.setattr(client, "_boot_one", start)
    startup.activate(1)
    startup.queued(2, "other", "elsewhere")
    assert startup._deadline is None
    startup.queued(1, "selected", "thread")
    deadline = startup._deadline
    assert deadline is not None
    startup.queued(1, "changed", "new-thread")
    startup.dispatched("selected", cancelled_thread="wrong-thread")
    startup.dispatched("other")
    assert startup._deadline is deadline
    await asyncio.wait_for(startup.ready("b", owner=1), 2)
    assert calls == ["b"]
    await client._begin_invocation("selected")
    assert deadline.cancelled()
    await asyncio.sleep(0)
    assert calls == ["b"]
    startup.queued(1, "next", "reply")
    assert startup._deadline is None
    client._end_invocation("selected")
    await asyncio.wait_for(idle.wait(), 2)
    assert calls == ["b", "a"]
    await startup.shutdown()


@pytest.mark.parametrize("outcome", ["cancel", "dropped", "shutdown"])
async def test_queued_message_resumes_on_matching_cancel_or_deadline(client, monkeypatch, outcome):
    _populate(client, {"a": 1})
    startup = client.client_startup
    startup.plan(client.list_rows())
    client._repos.agent_repo.set_state("a", "starting")
    restored = asyncio.Event()

    async def start(*args, **kwargs):
        restored.set()

    monkeypatch.setattr(client, "_boot_one", start)
    if outcome == "dropped":
        monkeypatch.setattr("octop.infra.agents.client_startup._DISPATCH_GRACE_SECONDS", 0.05)
    startup.activate(1)
    startup.queued(1, "live", "thread")
    handle = startup._deadline
    for i in range(10):
        startup.queued(1, "next", str(i))
        assert startup._deadline is handle
    await asyncio.sleep(0)
    assert not restored.is_set()
    if outcome == "shutdown":
        await startup.shutdown()
        assert not restored.is_set()
    else:
        if outcome == "cancel":
            startup.dispatched("live", cancelled_thread="thread")
        await asyncio.wait_for(restored.wait(), 2)
        await startup.shutdown()
    assert handle.cancelled()


async def test_only_authorized_nonempty_submitted_turn_can_delay_warmup(client, monkeypatch):
    from fastapi import WebSocketDisconnect
    from starlette.websockets import WebSocketState

    from octop.api.routers.chat import ws

    gateway = Mock()
    server = SimpleNamespace(app_runtime=SimpleNamespace(agent_registry=client, gateway=gateway))
    socket = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(octop_server=server)),
        application_state=WebSocketState.CONNECTED,
        accept=AsyncMock(),
        close=AsyncMock(),
        send_text=AsyncMock(),
    )
    monkeypatch.setattr(ws, "resolve_user_from_token", lambda *_: SimpleNamespace(id=1))
    verify = AsyncMock()
    monkeypatch.setattr(ws, "ensure_company_access", verify)
    access = Mock()
    monkeypatch.setattr(ws, "assert_agent_access", access)
    monkeypatch.setattr(ws, "CustomerProgress", lambda _: lambda frame: frame)
    monkeypatch.setattr(ws, "_thread_hitl_paused", lambda *_: False)
    steer = AsyncMock(return_value=False)
    monkeypatch.setattr(ws, "_maybe_admit_steer", steer)
    prepared = SimpleNamespace(thread_id="thread")
    monkeypatch.setattr(ws, "prepare_dashboard_turn", AsyncMock(return_value=prepared))
    monkeypatch.setattr(ws, "build_dashboard_inbound", Mock())
    queued = Mock()
    monkeypatch.setattr(client.client_startup, "queued", queued)

    async def send(text="sample"):
        frames = [json.dumps({"type": "user_turn", "text": text}), WebSocketDisconnect()]
        socket.receive_text = AsyncMock(side_effect=frames)
        await ws.dashboard_chat_ws(socket, "selected", token="demo")

    verify.side_effect = OctopError(ErrorCode.COMPANY_SESSION_REVOKED, "expired")
    await send()
    verify.side_effect = None
    access.side_effect = OctopError(ErrorCode.FORBIDDEN, "wrong owner")
    await send()
    access.side_effect = None
    await send("")
    steer.return_value = True
    await send()
    gateway.channel_manager.enqueue.assert_not_called()
    steer.return_value = False
    gateway.channel_manager.enqueue.side_effect = RuntimeError("stopped")
    await send()
    queued.assert_not_called()
    gateway.channel_manager.enqueue.side_effect = None
    await send()
    queued.assert_called_once_with(1, "selected", "thread")
