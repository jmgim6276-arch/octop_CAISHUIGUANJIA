"""The workbench and history tabs share one access-controlled task catalogue."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from octop.api.routers.chat.conversations import list_conversations
from octop.api.routers.chat.resume_stream import start_resume
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.gateway.hitl.store import HitlPendingStore
from octop.infra.history.store import HistoryStore


@pytest.fixture
def server(tmp_path: Path) -> Iterator[NS]:
    db = SqlitePool(tmp_path / "state.db")
    run_migrations(db)
    with db.transaction() as conn:
        conn.executemany(
            "INSERT INTO users (id,username,password_hash,role,created_at) VALUES (?,?,'unused','user',0)",
            [(51, "a"), (52, "b")],
        )
        conn.executemany(
            "INSERT INTO agents (agent_id,user_id,name,kind,is_shared,created_at,updated_at) VALUES (?,?,?,?,?,0,0)",
            [
                ("own", 51, "My Expert", "expert", 0),
                ("shared", 52, "Team", "team", 1),
                ("private", 52, "Private", "expert", 0),
            ],
        )
        conn.executemany(
            "INSERT INTO threads (thread_id,user_id,agent_id,title,pinned,last_active,channel_type,session_key,created_at) "
            "VALUES (?,?,?,?,?,?,'dashboard','key',1)",
            [
                ("review", 51, "own", "Check invoices", 0, 10),
                ("done", 51, "shared", "Team work", 1, 5),
                ("stopped", 51, "own", "Stopped", 0, 9),
                ("other", 52, "shared", "Other owner's thread", 0, 11),
                ("forbidden", 51, "private", "No access", 0, 12),
                ("empty", 51, "own", None, 0, 0),
            ],
        )
        conn.executemany(
            "INSERT INTO thread_messages (thread_id,seq,role,message_json,created_at) VALUES (?,1,'ai',?,0)",
            [
                (
                    tid,
                    json.dumps({"data": {"content": "sensitive body", "additional_kwargs": extra}}),
                )
                for tid, extra in [
                    ("review", {}),
                    ("done", {}),
                    ("stopped", {"octop_stream_error": True}),
                ]
            ],
        )
        conn.execute("""INSERT INTO customers (customer_id,user_id,payload,created_at,updated_at)
            VALUES ('acct',51,'{"name":"Acme"}',0,0), ('other',52,'{"name":"Else"}',0,0)""")
        conn.execute("""INSERT INTO customer_archive_items (archive_item_id,user_id,source_key,payload,created_at,updated_at)
            VALUES ('item',51,'key','{"thread_id":"review"}',0,0)""")
        conn.execute("""INSERT INTO customer_archive_links (archive_link_id,user_id,customer_id,archive_item_id,payload,created_at,updated_at)
            VALUES ('ok',51,'acct','item','{}',0,0),('bad',51,'other','item','{}',0,0)""")
    store = HitlPendingStore()
    gateway = NS(
        ws_hub=NS(is_turn_active=lambda tid: False), processor=NS(hitl_coordinator=NS(store=store))
    )
    try:
        yield NS(services=NS(db=db), app_runtime=NS(gateway=gateway))
    finally:
        db.close()


async def page(
    server: NS, *, admin: bool = False, limit: int = 20, offset: int = 0, **query: Any
) -> dict[str, Any]:
    return await list_conversations(
        server=server, user=NS(id=51, is_admin=admin), limit=limit, offset=offset, **query
    )


@pytest.mark.asyncio
async def test_scope_search_and_counts(server: NS) -> None:
    result = await page(server)
    assert [item["thread_id"] for item in result["rows"]] == ["done", "review", "stopped"]
    assert result["counts"] == {"all": 3, "pending": 0, "running": 0, "completed": 2}
    assert "sensitive body" not in str(result)
    assert (await page(server, admin=True))["total"] == 4
    assert (await page(server, agent="private"))["rows"] == []
    assert (await page(server, customer="other"))["total"] == 0
    assert (await page(server, q="aCMe", customer="acct"))["rows"][0]["customer_names"] == ["Acme"]
    assert (await page(server, source="team"))["total"] == 1
    filtered = await page(server, status="completed", limit=1, offset=1)
    assert filtered["total"] == 2
    assert filtered["rows"][0]["thread_id"] == "review"


@pytest.mark.asyncio
async def test_approval_then_detached_resume_then_completion(server: NS) -> None:
    gateway = server.app_runtime.gateway
    store = gateway.processor.hitl_coordinator.store
    pending = store.register(
        thread_id="review",
        agent_id="own",
        user_id=51,
        session_key="key",
        channel_type="dashboard",
        action_requests=[{"name": "write_file", "args": {}}],
        review_configs=None,
    )
    gateway.ws_hub.is_turn_active = lambda tid: tid == "review"
    assert (await page(server, status="pending"))["total"] == 1
    assert (await page(server, status="running"))["total"] == 0
    gateway.ws_hub.is_turn_active = lambda tid: False
    pending.status = "approved"
    done = asyncio.Event()

    async def frames() -> AsyncIterator[str]:
        await done.wait()
        yield "done"

    stream = start_resume(store, 51, "own", "review", pending.pending_id, frames())
    try:
        assert (await page(server, status="running"))["rows"][0]["thread_id"] == "review"
    finally:
        done.set()
        assert [frame async for frame in stream] == ["done"]
    assert (await page(server, status="completed"))["total"] == 2


@pytest.mark.asyncio
async def test_latest_archive_turn_wins_over_legacy_projection(server: NS, tmp_path: Path) -> None:
    archive = HistoryStore(tmp_path / "history.db", identity="test")
    try:
        server.app_runtime.history_archive = NS(store=archive)
        with archive.db.transaction() as conn:
            conn.execute(
                "INSERT INTO segments (thread_id,agent_id,format,legacy_start,trajectory_start) VALUES ('done','shared','v2',0,0)"
            )
            conn.execute(
                "INSERT INTO turns (id,segment_id,status,started_at) VALUES ('a',1,'complete',1),('b',1,'interrupted',2)"
            )
        assert (await page(server, agent="shared"))["rows"][0]["status"] == "interrupted"
        with archive.db.transaction() as conn:
            conn.execute(
                "INSERT INTO turns (id,segment_id,status,started_at) VALUES ('c',1,'paused',3)"
            )
        assert (await page(server, status="pending"))["rows"][0]["thread_id"] == "done"
    finally:
        archive.close()


@pytest.mark.asyncio
async def test_explicit_customer_selection_respects_archive_removal(server: NS) -> None:
    with server.services.db.transaction() as conn:
        for tid in ("review", "stopped"):
            conn.execute(
                "INSERT INTO thread_messages(thread_id,seq,role,message_json,created_at) VALUES (?,2,'human',?,0)",
                (tid, json.dumps({"data": {"additional_kwargs": {"customer_id": "acct"}}})),
            )
        conn.execute("UPDATE customer_archive_links SET deleted_at=10 WHERE archive_link_id='ok'")
    filtered = await page(server, customer="acct")
    assert [row["thread_id"] for row in filtered["rows"]] == ["stopped"]
