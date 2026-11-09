"""Customer acceptance scenarios through HTTP, history adapters and backup restore."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from octop.api.deps import current_user, get_server
from octop.api.routers.customers import router
from octop.config import DatabaseConfig, OctopConfig
from octop.infra.backup.system_archive import create_system_backup, restore_system_backup
from octop.infra.customers.history import capture_thread, preview_history
from octop.infra.customers.service import CustomerArchive, payload
from octop.infra.customers.worker import CustomerWorker
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import RepoBundle, SharedServices
from octop.infra.errors import OctopError
from octop.infra.utils.paths import PathLayout


@pytest.fixture
def archive(tmp_path):
    paths = PathLayout(tmp_path / "source")
    db = SqlitePool(paths.db)
    run_migrations(db)
    services = SharedServices(paths, OctopConfig(), RepoBundle.from_pool(db))
    services.user_repo.create(username="test-advisor", role="user")
    services.user_repo.create(username="other-admin", role="admin")
    yield CustomerArchive(services)
    db.close()


def app_for(archive):
    app = FastAPI()
    app.include_router(router, prefix="/api")

    def user(request: Request):
        return SimpleNamespace(id=int(request.headers.get("x-test-user", "1")))

    app.dependency_overrides[current_user] = user
    app.dependency_overrides[get_server] = lambda: SimpleNamespace(services=archive.services)

    @app.exception_handler(OctopError)
    async def error(_request, exc):
        return JSONResponse({"code": str(exc.code)}, status_code=exc.status)

    return app


async def test_http_isolation_assignment_recycle_and_invalid_excerpt(archive):
    app = app_for(archive)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        a = (await client.post("/api/customers", json={"name": "虚构甲公司"})).json()
        b = (await client.post("/api/customers", json={"name": "虚构乙公司"})).json()
        item = archive.capture_upload(
            1, "gone", "inbound/a.txt", "共同资料.txt", "text/plain", b"shared-original"
        )
        base = f"/api/customer-archive/items/{item['id']}"
        assert (
            await client.patch(
                base + "/associations",
                json={"associations": [{"customer_id": a["id"]}, {"customer_id": b["id"]}]},
            )
        ).status_code == 200
        assert (await client.get(base + "/content")).content == b"shared-original"
        assert (await client.get(base)).json()["shared"] is True
        for path in [
            f"/api/customers/{a['id']}",
            f"/api/customers/{a['id']}/context",
            base,
            base + "/content",
        ]:
            assert (await client.get(path, headers={"x-test-user": "2"})).status_code == 404
        assert (await client.get("/api/customers", headers={"x-test-user": "2"})).json() == []
        links = (await client.get(f"/api/customers/{a['id']}/items")).json()[0]["associations"]
        assert (
            await client.delete(f"/api/customer-archive/links/{links[0]['id']}")
        ).status_code == 200
        assert (await client.get(f"/api/customers/{b['id']}/items")).json()
        assert (
            await client.post(f"/api/customer-archive/links/{links[0]['id']}/restore")
        ).status_code == 200
        message = archive.snapshot(
            1, source_key="mixed", data={"kind": "message", "text": "甲补合同。乙补报表。"}
        )
        bad = await client.patch(
            f"/api/customer-archive/items/{message['id']}/associations",
            json={"associations": [{"customer_id": a["id"], "excerpt": "虚构原文"}]},
        )
        assert bad.status_code == 422
        assert (
            await client.post(
                f"/api/customers/{a['id']}/followups",
                json={"title": "补资料", "due_date": "2026-02-31"},
            )
        ).status_code == 422


def make_history(archive, tmp_path):
    svc = archive.services
    svc.agent_repo.create(agent_id="test-expert", user_id=1, name="虚构测试专家")
    svc.thread_repo.insert(
        thread_id="test-thread",
        agent_id="test-expert",
        user_id=1,
        channel_type="dashboard",
        session_key="test-thread",
    )
    files = {"inbound/old.txt": b"old attachment", "outbound/report.txt": b"delivered report"}

    async def download(path):
        return files.get(path)

    workspace = SimpleNamespace(workspace_dir=tmp_path, adownload_bytes=download)
    wires = [
        {
            "id": "m1",
            "status": "complete",
            "value": {
                "type": "human",
                "data": {
                    "id": "human-1",
                    "content": [
                        {"type": "text", "text": "虚构甲公司是我的服务客户"},
                        {"type": "file", "workspace_path": "inbound/old.txt"},
                    ],
                },
            },
        },
        {
            "id": "m2",
            "status": "partial",
            "value": {
                "type": "ai",
                "data": {
                    "id": "ai-1",
                    "content": "已生成[报告](outbound/report.txt)，本次输出中断。",
                },
            },
        },
    ]

    async def page(*_args, **_kwargs):
        return {"messages": [row["value"] for row in wires], "has_more": False, "next_cursor": None}

    history = SimpleNamespace(
        store=SimpleNamespace(documents=lambda *_: wires, segments=lambda *_: [{"id": 1}]),
        page=page,
    )
    registry = SimpleNamespace(workspace_for_agent=lambda _: workspace)
    return SimpleNamespace(
        services=svc, app_runtime=SimpleNamespace(history_archive=history, agent_registry=registry)
    ), files


async def test_history_lc_wire_and_files_survive_actual_source_deletion(archive, tmp_path):
    server, files = make_history(archive, tmp_path)
    assert await capture_thread(server, 1, "test-thread") == 2
    first = archive.items(1)
    assert len(first) == 4
    assert any(r.get("source_status") == "partial" for r in first)
    await capture_thread(server, 1, "test-thread")
    assert len(archive.items(1)) == 4
    archive.services.agent_repo.delete("test-expert")
    files.clear()
    assert archive.services.thread_repo.get("test-thread") is None
    assert all(not r["source_available"] for r in archive.items(1))
    assert sorted(
        archive.blob_path(1, r["id"])[0].read_bytes() for r in first if r.get("blob")
    ) == [b"delivered report", b"old attachment"]


async def test_history_import_progress_pause_and_missing_source(archive, tmp_path):
    server, files = make_history(archive, tmp_path)
    files.clear()
    worker = CustomerWorker(server)
    job = archive.schedule(
        1,
        "import-test",
        "history",
        {"thread_ids": ["test-thread"], "done": [], "failures": []},
        delay=0,
    )
    archive.repo.update("jobs", 1, job["id"], payload(job), state="paused")
    await worker.import_history(job)
    assert archive.items(1) == []
    archive.repo.update("jobs", 1, job["id"], payload(job), state="pending")
    await worker.process(job)
    final = archive.require("jobs", 1, job["id"])
    assert final["done"] == ["test-thread"]
    assert {f["error"] for f in final["failures"]} == {"file_unavailable"}
    assert len([r for r in archive.items(1) if r.get("kind") == "unavailable"]) == 2


def test_backup_without_chats_keeps_independent_archive(archive, tmp_path):
    customer = archive.create_customer(1, {"name": "虚构备份客户", "notes": "人工备注"})
    item = archive.capture_upload(
        1, "old-expert", "inbound/a.txt", "原件.txt", "text/plain", b"customer backup"
    )
    archive.associate(1, item["id"], [{"customer_id": customer["id"]}])
    archive.followup(1, customer["id"], {"title": "待确认", "suggested": True})
    dest = tmp_path / "system.tar.gz"
    create_system_backup(
        paths=archive.services.paths,
        agent_rows=[],
        pool=archive.services.db,
        db_config=DatabaseConfig(),
        dest=dest,
        include_chats=False,
    )
    paths = PathLayout(tmp_path / "fresh-install")
    db = SqlitePool(paths.db)
    run_migrations(db)
    restore_system_backup(dest, paths=paths, pool=db, db_config=DatabaseConfig())
    restored = CustomerArchive(SharedServices(paths, OctopConfig(), RepoBundle.from_pool(db)))
    assert restored.require("customers", 1, customer["id"])["notes"] == "人工备注"
    assert restored.blob_path(1, item["id"])[0].read_bytes() == b"customer backup"
    assert restored.items(1, cid=customer["id"])
    db.close()


def test_shared_original_purged_only_after_last_reference_expires(archive):
    a = archive.create_customer(1, {"name": "虚构甲"})
    b = archive.create_customer(1, {"name": "虚构乙"})
    item = archive.capture_upload(1, "old", "a.txt", "a.txt", "text/plain", b"preserve")
    archive.associate(1, item["id"], [{"customer_id": a["id"]}, {"customer_id": b["id"]}])
    expired = int(time.time()) - 31 * 86400
    archive.repo.update("customers", 1, a["id"], payload(a), deleted_at=expired)
    archive.purge_expired()
    assert archive.blob_path(1, item["id"])[0].exists()
    archive.repo.update("customers", 1, b["id"], payload(b), deleted_at=expired)
    archive.purge_expired()
    assert not (archive.services.paths.customers_dir / item["blob"]).exists()
    assert archive.trash(1) == []
    assert archive.require("customers", 1, a["id"], trash=True)["retired_names"]


async def test_slow_background_model_does_not_hold_event_loop(archive, monkeypatch):
    archive.snapshot(1, source_key="slow", data={"kind": "message", "text": "虚构客户咨询"})
    worker = CustomerWorker(SimpleNamespace(services=archive.services))
    entered = asyncio.Event()
    release = asyncio.Event()

    async def slow(*_):
        entered.set()
        await release.wait()
        return '{"items":[]}'

    monkeypatch.setattr(worker, "call_model", slow)
    task = asyncio.create_task(worker.process(archive.repo.list_records("jobs", 1)[0]))
    await asyncio.wait_for(entered.wait(), 2)
    # Concurrent HTTP data needed by normal chat stays available while the provider blocks.
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(archive)), base_url="http://test"
    ) as client:
        assert (await asyncio.wait_for(client.get("/api/customers"), 1)).status_code == 200
    release.set()
    await task


async def test_file_adapter_rejects_materialized_escape(archive, tmp_path):
    workspace = SimpleNamespace(
        workspace_dir=tmp_path / "workspace",
        materialize_local=lambda *_a, **_k: tmp_path / "outside.txt",
    )
    with pytest.raises(ValueError, match="archive_path_not_allowed"):
        await archive.capture_file(1, "expert", "thread", workspace, "report.txt")


def test_background_usage_can_exist_without_expert(archive):
    archive.services.usage_repo.record(
        agent_id=None, user_id=1, input_tokens=10, output_tokens=5, source="customer_archive"
    )
    assert archive.services.usage_repo.total_tokens_for_user(1) == 15


async def test_cross_expert_classification_summary_and_manual_priority(archive, monkeypatch):
    import json

    target = archive.create_customer(1, {"name": "虚构青禾公司", "notes": "人工备注应保留"})
    other = archive.create_customer(1, {"name": "虚构乙公司"})
    first = archive.snapshot(
        1,
        source_key="expert-1:msg",
        data={
            "kind": "message",
            "agent_id": "one",
            "text": "虚构青禾公司是我服务的客户，需要补合同。供应商丙只提供采购。",
        },
    )
    second = archive.snapshot(
        1,
        source_key="expert-2:msg",
        data={
            "kind": "message",
            "agent_id": "two",
            "text": "虚构青禾公司是我服务的客户，需要补报表。",
        },
    )
    worker = CustomerWorker(SimpleNamespace(services=archive.services))

    async def classify(_uid, messages):
        rows = json.loads(messages[-1]["content"])["sources"]
        return json.dumps(
            {
                "items": [
                    {
                        "item_id": r["item_id"],
                        "customers": [
                            {
                                "customer_id": target["id"],
                                "name": target["name"],
                                "service_client": True,
                                "evidence": "虚构青禾公司是我服务的客户",
                                "excerpt": r["text"].split("供应商")[0],
                            }
                        ],
                    }
                    for r in rows
                ]
            }
        )

    monkeypatch.setattr(worker, "call_model", classify)
    await worker.analyze(1)
    assert len(archive.items(1, cid=target["id"])) == 2
    assert len(archive.list_customers(1)) == 2

    async def summarize(_uid, _messages):
        return '{"summary":"需补合同和报表（虚构）","suggestions":["补齐合同"]}'

    monkeypatch.setattr(worker, "call_model", summarize)
    await worker.summarize(1, target["id"])
    await worker.summarize(1, target["id"])
    assert archive.require("customers", 1, target["id"])["notes"] == "人工备注应保留"
    assert len(archive.repo.list_records("followups", 1)) == 1
    assert archive.repo.list_records("followups", 1)[0]["status"] == "suggested"
    archive.associate(1, first["id"], [{"customer_id": other["id"], "excerpt": first["text"]}])
    archive.associate(
        1, first["id"], [{"customer_id": target["id"], "excerpt": first["text"]}], manual=False
    )
    assert archive.items(1, cid=other["id"])[0]["id"] == first["id"]
    assert archive.items(1, cid=target["id"])[0]["id"] == second["id"]


async def test_scoped_search_tool_has_no_customer_switch_argument(archive, monkeypatch):
    from octop.infra.customers import middleware

    a = archive.create_customer(1, {"name": "虚构甲"})
    b = archive.create_customer(1, {"name": "虚构乙"})
    row = archive.snapshot(
        1, source_key="b-secret", data={"kind": "message", "text": "乙的独立资料"}
    )
    archive.associate(1, row["id"], [{"customer_id": b["id"], "excerpt": row["text"]}])
    monkeypatch.setattr(middleware, "current_customer", lambda: (1, a["id"], "thread"))
    tool = middleware.customer_search_tool(archive.services)
    assert "customer_id" not in tool.args
    assert "乙的独立资料" not in tool.invoke({"query": "", "customer_id": b["id"]})


async def test_preview_counts_metadata_attachments_without_importing(archive, tmp_path):
    server, _files = make_history(archive, tmp_path)
    server.app_runtime.history_archive = None
    from langchain_core.messages import HumanMessage

    from octop.infra.history.projection import message_input

    item = message_input(
        HumanMessage(
            content="资料",
            id="user-1",
            additional_kwargs={"octop_inbound_attachments": [{"workspace_path": "inbound/a.txt"}]},
        )
    )
    archive.services.thread_message_repo.append_legacy_interval("test-thread", [item])
    archive.services.thread_message_repo.mark_projection("test-thread", "ready")
    preview = await preview_history(server, 1)
    assert preview[0]["attachment_count"] == 1
    assert archive.items(1) == []


@pytest.mark.parametrize(
    ("source", "excerpt", "others", "expected"),
    [
        (
            "甲是客户，需要补合同。乙是客户，需要补明细。",
            "甲是客户",
            ["乙"],
            "甲是客户，需要补合同。",
        ),
        ("甲和乙共同沟通。", "甲", ["乙"], "甲"),
        ("甲需补合同。", "不存在", [], "不存在"),
    ],
)
def test_excerpt_keeps_business_need_without_crossing_client_boundary(
    source, excerpt, others, expected
):
    from octop.infra.customers.worker import complete_excerpt

    assert complete_excerpt(source, excerpt, others) == expected


async def test_history_import_is_explicit_for_old_messages(archive, tmp_path):
    server, _ = make_history(archive, tmp_path)
    archive.set_settings(1, {"enabled_at": int(time.time()) + 5})
    assert await capture_thread(server, 1, "test-thread") == 0
    assert await capture_thread(server, 1, "test-thread", historical=True) == 2


@pytest.mark.parametrize("sent", [True, False])
async def test_manual_assignment_keeps_file_parsing_without_ai_reassignment(
    archive, monkeypatch, sent
):
    c = archive.create_customer(1, {"name": "虚构客户"})
    row = archive.capture_upload(
        1, "agent", "inbound/a.txt", "a.txt", "text/plain", b"client business facts"
    )
    archive.repo.update("items", 1, row["id"], {**payload(row), "sent": sent})
    archive.associate(1, row["id"], [{"customer_id": c["id"]}])
    worker = CustomerWorker(SimpleNamespace(services=archive.services))

    async def no_classification(*_):
        raise AssertionError("manual ownership must not be reclassified")

    monkeypatch.setattr(worker, "call_model", no_classification)
    await worker.analyze(1)
    current = archive.require("items", 1, row["id"])
    assert current["status"] == "ready"
    assert "business facts" in current["text"]
    assert archive.items(1, cid=c["id"])


async def test_removal_while_summary_is_running_cannot_restore_stale_facts(archive, monkeypatch):
    c = archive.create_customer(1, {"name": "虚构客户"})
    row = archive.snapshot(1, source_key="stale", data={"kind": "message", "text": "old facts"})
    archive.associate(1, row["id"], [{"customer_id": c["id"], "excerpt": "old facts"}])
    worker = CustomerWorker(SimpleNamespace(services=archive.services))
    entered = asyncio.Event()
    release = asyncio.Event()

    async def slow(*_):
        entered.set()
        await release.wait()
        return '{"summary":"old facts","suggestions":[]}'

    monkeypatch.setattr(worker, "call_model", slow)
    task = asyncio.create_task(worker.summarize(1, c["id"]))
    await entered.wait()
    archive.associate(1, row["id"], [])
    release.set()
    await task
    assert archive.require("customers", 1, c["id"])["summary"] == ""
