"""Real loopback WebSocket, PTY and installer; company verification/LLM are isolated."""

from __future__ import annotations

import asyncio
import json
import os
import socket
from contextlib import asynccontextmanager
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import uvicorn
from fastapi import FastAPI
from websockets.asyncio.client import connect

from octop.api.routers import terminal
from octop.infra.auth.tokens import sign_token
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.manager import UserManager
from tests.unit.test_company_content_client import cache_fixture, release  # noqa: F401
from tests.unit.test_company_content_install import (  # noqa: F401
    installed_agent,
    installer_fixture,
)
from tests.unit.test_company_content_release import source_fixture  # noqa: F401

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Real POSIX PTY required")


async def eventually(predicate):
    async with asyncio.timeout(10):
        while not predicate():
            await asyncio.sleep(0.02)


@asynccontextmanager
async def terminal_server(installer, monkeypatch):
    assert not terminal._sessions
    monkeypatch.setattr(terminal, "_sessions_lock", asyncio.Lock())
    # Real local JWT, permissions, ownership, socket and subprocess. Online entitlement
    # is covered separately by company HTTP integration; never contact a live account.
    monkeypatch.setattr(terminal, "ensure_company_access", AsyncMock())
    installer.services = replace(
        installer.services,
        config=replace(
            installer.services.config,
            company_auth_mode="client",
            company_auth_url="https://authority.invalid",
        ),
    )
    users = UserManager(installer.services)
    await users.boot()
    assert users.get_by_id(1) is not None
    secret = installer.services.secret_repo.get_or_create("jwt", lambda: os.urandom(32))
    token = sign_token(
        secret, sub=1, uname="customer", role="admin", company_session="isolated-pty-test"
    )
    app = FastAPI()
    app.state.octop_server = SimpleNamespace(
        services=installer.services,
        user_manager=users,
        app_runtime=SimpleNamespace(agent_registry=installer.manager),
    )
    app.include_router(terminal.router, prefix="/api")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(app, log_level="error", access_log=False, lifespan="off")
    )
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        await eventually(lambda: server.started or task.done())
        if task.done():
            await task
            pytest.fail("terminal test server stopped before accepting connections")
        agent = installed_agent(installer)
        yield f"ws://127.0.0.1:{port}/api/agents/{agent}/terminal/ws?token={token}", agent
    finally:
        for session in list(terminal._sessions.values()):
            await terminal._destroy_session(session, cancel_pump=True)
        server.should_exit = True
        await asyncio.wait_for(task, timeout=10)
        sock.close()
        assert not terminal._sessions
        assert installer.manager._content_editors == 0


async def session_message(ws):
    message = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
    assert message["type"] == "session", message
    return message


@pytest.mark.parametrize("finish", ["close_message", "shell_exit", "detach_timeout"])
async def test_real_persistent_terminal_excludes_updates_until_process_reaped(
    installer, source, cache, monkeypatch, finish
):
    key, cached = cache
    first = release(source, key, cached)
    await installer.apply(first, 1)
    second = release(source, key, cached, "1.0.1", b"updated company skill")
    async with terminal_server(installer, monkeypatch) as (url, agent):
        workspace = installer.manager.workspace_for_agent(agent)
        assert workspace is not None
        async with connect(url + "&session_id=persistent-test") as ws:
            await session_message(ws)
            session = terminal._sessions[(agent, "persistent-test")]
            pid = session.proc.pid
            assert session.proc.poll() is None
            assert os.isatty(session.master_fd)
            await ws.send(
                json.dumps(
                    {"type": "input", "data": "printf '%s' from-terminal > terminal-proof.txt\n"}
                )
            )
            async with asyncio.timeout(10):
                while await workspace.adownload_bytes("terminal-proof.txt") != b"from-terminal":
                    await asyncio.sleep(0.02)

        await eventually(lambda: not session.subscribers and session.detach_handle is not None)
        assert session.proc.poll() is None
        assert installer.manager._content_editors == 1
        with pytest.raises(OctopError) as denied:
            await installer.apply(second, 1, baseline_release=first)
        assert denied.value.code == ErrorCode.COMPANY_CONTENT_BUSY
        assert installer.packages.version() == "1.0.0"
        assert installer.state()["users"]["1"]["version"] == "1.0.0"

        async with connect(url + "&session_id=persistent-test") as ws:
            await session_message(ws)
            assert terminal._sessions[(agent, "persistent-test")] is session
            assert session.proc.pid == pid
            assert session.detach_handle is None
            assert installer.manager._content_editors == 1
            assert not installer.manager.try_begin_content_update()
            if finish == "close_message":
                await ws.send(json.dumps({"type": "close"}))
            elif finish == "shell_exit":
                await ws.send(json.dumps({"type": "input", "data": "exit\n"}))
            else:
                monkeypatch.setattr(terminal, "_DETACH_GRACE_SECONDS", 0.1)
            if finish != "detach_timeout":
                await eventually(lambda: installer.manager._content_editors == 0)

        await eventually(lambda: installer.manager._content_editors == 0)
        assert session.proc.poll() is not None
        assert (agent, "persistent-test") not in terminal._sessions
        assert session.release_content is None
        assert await workspace.adownload_bytes("terminal-proof.txt") == b"from-terminal"
        result = await installer.apply(second, 1, baseline_release=first)
        assert result["version"] == "1.0.1"
        assert installed_agent(installer) == agent
        assert (
            await workspace.adownload_bytes("skills/测试技能/SKILL.md")
            == (second.files["skills/test-skill/SKILL.md"])
        )
        assert await workspace.adownload_bytes("terminal-proof.txt") == b"from-terminal"

        assert installer.manager.try_begin_content_update()
        try:
            async with connect(url + "&session_id=during-update") as ws:
                error = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
                assert error["type"] == "error"
                await asyncio.wait_for(ws.wait_closed(), timeout=10)
                assert ws.close_code == 4029
            assert not terminal._sessions
            assert installer.manager._content_editors == 0
        finally:
            installer.manager.end_content_update()
