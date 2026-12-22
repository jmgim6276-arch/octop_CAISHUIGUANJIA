"""Customer acceptance scenarios through HTTP, history adapters and backup restore."""

from __future__ import annotations

import asyncio
import time
from datetime import date, timedelta
from io import BytesIO
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from openpyxl import load_workbook

from octop.api.deps import current_user, get_server
from octop.api.routers.customers import router
from octop.api.routers.taxdesk import router as taxdesk_router
from octop.config import DatabaseConfig, OctopConfig
from octop.infra.backup.system_archive import create_system_backup, restore_system_backup
from octop.infra.customers.history import capture_thread, preview_history
from octop.infra.customers.service import CustomerArchive, payload
from octop.infra.customers.worker import CustomerWorker
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import RepoBundle, SharedServices
from octop.infra.errors import OctopError
from octop.infra.taxdesk.annual import annual_tool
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
    app.include_router(taxdesk_router, prefix="/api/tax-desk")

    def user(request: Request):
        return SimpleNamespace(id=int(request.headers.get("x-test-user", "1")))

    app.dependency_overrides[current_user] = user
    app.dependency_overrides[get_server] = lambda: SimpleNamespace(services=archive.services)

    @app.exception_handler(OctopError)
    async def error(_request, exc):
        return JSONResponse({"code": str(exc.code)}, status_code=exc.status)

    return app


@pytest.fixture
def annual_input():
    return {
        "year": 2026,
        "gross": 300000,
        "months": 12,
        "social": 1000,
        "fund": 500,
        "special": 2000,
        "confirmed": True,
    }


async def test_taxdesk_confirmed_annual_estimate_and_expert_use_the_same_engine(
    archive, annual_input
):
    tool = annual_tool()
    assert tool.name == "plan_annual_salary"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(archive)), base_url="http://test"
    ) as client:
        cid = archive.create_customer(1, {"name": "虚构甲公司"})["id"]
        url = "/api/tax-desk/annual"
        reports = "/api/tax-desk/reports"
        unconfirmed = {**annual_input, "confirmed": False}
        assert "error" in tool.invoke(unconfirmed)
        for invalid in (
            unconfirmed,
            {**annual_input, "confirmed": "true"},
            {**annual_input, "months": 13},
            {**annual_input, "social": 1.001},
            {k: v for k, v in annual_input.items() if k != "confirmed"},
        ):
            assert (await client.post(url, json=invalid)).status_code == 422
            save = await client.post(reports, json={"customer_id": cid, "plan": invalid})
            assert save.status_code == 422
        estimate = await client.post(url, json=annual_input)
        assert estimate.status_code == 200
        result = estimate.json()
        assert result["tax"] == 16560 and result["net"] == 265440
        assert tool.invoke(annual_input) == {"year": 2026, "result": result}
        # A calculation (including a tool call) must never save a report by itself.
        assert (await client.get(reports)).json() == []
        assert archive.repo.list_records("items", 1) == []


async def test_taxdesk_report_is_private_recomputed_and_excluded_from_model(
    archive, annual_input, monkeypatch
):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(archive)), base_url="http://test"
    ) as client:
        name = "虚构甲公司"
        cid = archive.create_customer(1, {"name": name})["id"]
        other = archive.create_customer(2, {"name": name})["id"]
        reports = "/api/tax-desk/reports"
        admin = {"x-test-user": "2"}
        body = {"customer_id": cid, "plan": annual_input}
        for request in (
            {**body, "result": {"tax": 0}},
            {**body, "plan": {**annual_input, "tax": 0}},
            {**body, "user_id": 2},
        ):
            assert (await client.post(reports, json=request)).status_code == 422
        assert (await client.post(reports, json=body, headers=admin)).status_code == 404
        assert (await client.post(reports, json={**body, "customer_id": other})).status_code == 404
        # Direct save without a preview forces a fresh calculation on the server.
        saved = await client.post(reports, json=body)
        assert saved.status_code == 201
        item_id = saved.json()["id"]
        history = (await client.get(reports, params={"customer_id": cid})).json()
        assert len(history) == 1
        row = history[0]
        assert row["id"] == item_id and row["name"] == name and row["customer_id"] == cid
        assert row["inputs"] == annual_input
        assert row["result"]["tax"] == 16560 and row["result"]["savings"] == 6120
        assert (await client.get(reports, headers=admin)).json() == []
        assert (
            await client.get(reports, params={"customer_id": cid}, headers=admin)
        ).status_code == 404
        assert (await client.get(reports, params={"customer_id": other})).status_code == 404
        assert (await client.get(f"/api/customers/{cid}/items")).json() == []
        assert (await client.get("/api/customer-archive/inbox")).json() == []
        assert (await client.get(f"/api/customers/{cid}/context")).json()["sources"] == []
        assert archive.repo.list_records("jobs", 1) == []
        worker = CustomerWorker(SimpleNamespace(services=archive.services))

        async def no_model(*_):
            pytest.fail("Private salary plans must not be classified")

        monkeypatch.setattr(worker, "call_model", no_model)
        await worker.analyze(1)
        detail = f"/api/customer-archive/items/{item_id}"
        assert (await client.get(detail, headers=admin)).status_code == 404
        assert (await client.get(detail)).status_code == 404


async def test_taxdesk_report_follows_customer_merge_recycle_and_restore(archive, annual_input):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(archive)), base_url="http://test"
    ) as client:
        source = archive.create_customer(1, {"name": "虚构甲公司旧名"})["id"]
        target = archive.create_customer(1, {"name": "虚构甲公司"})["id"]
        reports = "/api/tax-desk/reports"
        saved = await client.post(reports, json={"customer_id": source, "plan": annual_input})
        assert saved.status_code == 201
        assert (await client.get(reports, params={"customer_id": target})).json() == []
        merged = await client.post(f"/api/customers/{source}/merge", json={"target_id": target})
        assert merged.status_code == 200
        history = (await client.get(reports)).json()
        assert len(history) == 1 and history[0]["id"] == saved.json()["id"]
        assert history[0]["customer_id"] == target and history[0]["name"] == "虚构甲公司"
        assert (await client.get(f"/api/customers/{target}/items")).json() == []
        assert (await client.delete(f"/api/customers/{target}")).status_code == 200
        assert (await client.get(reports)).json() == []
        assert (await client.get(reports, params={"customer_id": target})).status_code == 404
        restore = f"/api/customer-archive/customers/{target}/restore"
        assert (await client.post(restore, headers={"x-test-user": "2"})).status_code == 404
        assert (await client.post(restore)).status_code == 200
        assert (await client.get(reports)).json() == history


async def test_taxdesk_opportunity_template_authorized_import_and_followup(archive):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(archive)), base_url="http://test"
    ) as client:
        name = "虚构甲公司"
        cid = archive.create_customer(1, {"name": name})["id"]
        wrong = archive.create_customer(1, {"name": "虚构乙公司"})["id"]
        admin = {"x-test-user": "2"}
        url = "/api/tax-desk/opportunities"
        template = await client.get(url + "/template")
        assert template.status_code == 200
        assert "opportunities.xlsx" in template.headers["content-disposition"]
        book = load_workbook(BytesIO(template.content))
        assert {"客户", "授权账表", "尽职调查", "专业预警", "产品库", "日历", "跟进"} <= set(
            book.sheetnames
        )
        today = date.today()
        next_date = (today + timedelta(days=2)).isoformat()
        book["客户"].append(["A", name, "服务", "江苏", "访谈", today.isoformat()])
        book["授权账表"].append(
            ["A", "2026-01", "仅用于测试的授权", next_date, 945673, 20000, -1, -2]
        )
        buf = BytesIO()
        book.save(buf)
        book.close()
        files = {"file": ("虚构客户.xlsx", buf.getvalue(), template.headers["content-type"])}
        params = {"customer_id": cid}
        allowed = {**params, "authorized": "true"}
        denied = await client.post(url, params=params, files=files)
        assert denied.status_code == 200 and denied.json()["items"] == []
        assert "未确认授权" in denied.json()["issues"][0]
        mismatch = await client.post(url, params={**allowed, "customer_id": wrong}, files=files)
        assert mismatch.status_code == 422
        assert (
            await client.post(url, params=allowed, files=files, headers=admin)
        ).status_code == 404
        scan = await client.post(url, params=allowed, files=files)
        assert scan.status_code == 200 and scan.json()["scanned"] == 1
        assert "945673" not in scan.text and "仅用于测试的授权" not in scan.text
        [item] = scan.json()["items"]
        assert item["company"] == name and item["title"] == "业财诊断"
        assert (await client.get(url, params=params, headers=admin)).status_code == 404
        assert (await client.get(url)).json()["items"] == []
        assert (await client.get(url, params={"customer_id": wrong})).json()["items"] == []
        follow = f"{url}/{item['id']}"
        update = {"status": "已确认", "owner": "顾问甲", "next_date": next_date, "note": "复核账期"}
        assert (
            await client.patch(follow, params=params, headers=admin, json=update)
        ).status_code == 404
        assert (await client.patch(follow, json=update)).status_code == 404
        assert (await client.patch(follow, params=params, json=update)).status_code == 200
        [updated] = (await client.get(url, params=params)).json()["items"]
        assert all(updated[k] == v for k, v in update.items())
        assert archive.repo.list_records("items", 1) == []
        assert archive.repo.list_records("jobs", 1) == []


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
