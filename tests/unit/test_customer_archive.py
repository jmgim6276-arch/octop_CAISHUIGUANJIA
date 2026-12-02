"""Independent retention, customer isolation and recoverable archive changes."""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from octop.config import OctopConfig
from octop.infra.customers.service import CustomerArchive, safe_business_path
from octop.infra.customers.worker import CustomerWorker
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import RepoBundle, SharedServices
from octop.infra.errors import OctopError
from octop.infra.utils.paths import PathLayout


@pytest.fixture
def archive(tmp_path: Path):
    db = SqlitePool(tmp_path / "kxcz.db")
    run_migrations(db)
    svc = SharedServices(PathLayout(tmp_path), OctopConfig(), RepoBundle.from_pool(db))
    svc.user_repo.create(username="alice", role="user")
    svc.user_repo.create(username="bob", role="admin")
    yield CustomerArchive(svc)
    db.close()


def test_private_archive_survives_source_and_rejects_other_user(archive):
    row = archive.capture_upload(
        1, "gone-agent", "inbound/a.txt", "资料.txt", "text/plain", b"independent"
    )
    path, _ = archive.blob_path(1, row["id"])
    assert path.read_bytes() == b"independent"
    assert archive.items(1, inbox=True)[0]["sent"] is False
    with pytest.raises(OctopError):
        archive.blob_path(2, row["id"])


def test_shared_material_removing_one_association_keeps_other(archive):
    a = archive.create_customer(1, {"name": "甲公司"})
    b = archive.create_customer(1, {"name": "乙公司"})
    item = archive.capture_upload(1, "a", "inbound/x.txt", "合同.txt", "text/plain", b"contract")
    archive.associate(1, item["id"], [{"customer_id": a["id"]}, {"customer_id": b["id"]}])
    link = archive.items(1, cid=a["id"])[0]["associations"][0]
    archive.change_trash(1, "links", link["id"], False)
    assert archive.items(1, cid=a["id"]) == []
    assert archive.items(1, cid=b["id"])[0]["shared"] is False
    assert archive.blob_path(1, item["id"])[0].read_bytes() == b"contract"
    archive.change_trash(1, "links", link["id"], True)
    assert archive.items(1, cid=a["id"])


def test_mixed_message_returns_customer_excerpt_only(archive):
    a = archive.create_customer(1, {"name": "甲"})
    b = archive.create_customer(1, {"name": "乙"})
    item = archive.snapshot(
        1, source_key="message:1", data={"kind": "message", "text": "甲需补合同。乙需要报表。"}
    )
    archive.associate(
        1,
        item["id"],
        [
            {"customer_id": a["id"], "excerpt": "甲需补合同。"},
            {"customer_id": b["id"], "excerpt": "乙需要报表。"},
        ],
    )
    assert archive.context(1, a["id"])["sources"][0]["text"] == "甲需补合同。"
    with pytest.raises(ValueError, match="excerpt"):
        archive.associate(1, item["id"], [{"customer_id": a["id"], "excerpt": "invented"}])
    with pytest.raises(OctopError):
        archive.associate(2, item["id"], [{"customer_id": a["id"]}])


def test_versions_and_tombstones_prevent_replay(archive):
    first = archive.capture_upload(1, "a", "inbound/report.txt", "报告.txt", "text/plain", b"first")
    second = archive.capture_upload(
        1, "a", "inbound/report.txt", "报告.txt", "text/plain", b"second"
    )
    assert first["id"] != second["id"]
    archive.change_trash(1, "items", first["id"], False)
    repeat = archive.capture_upload(
        1, "a", "inbound/report.txt", "报告.txt", "text/plain", b"first"
    )
    assert repeat["id"] == first["id"] and repeat["deleted_at"]
    archive.repo.update(
        "items", 1, first["id"], {"blob": first["blob"]}, deleted_at=int(time.time()) - 31 * 86400
    )
    archive.purge_expired()
    assert archive.repo.get("items", 1, first["id"])["purged"]
    assert not (archive.services.paths.customers_dir / first["blob"]).exists()


def test_manual_notes_and_suggestions_are_separate(archive):
    c = archive.create_customer(1, {"name": "客户", "notes": "人工判断"})
    f = archive.followup(1, c["id"], {"title": "补合同", "suggested": True})
    assert f["status"] == "suggested" and not f["due_date"]
    archive.update_followup(1, f["id"], {"status": "pending", "due_date": "2026-12-01"})
    assert archive.require("customers", 1, c["id"])["notes"] == "人工判断"
    archive.update_followup(1, f["id"], {"status": "completed"})
    archive.update_followup(1, f["id"], {"status": "pending"})


def test_merge_moves_evidence_and_preserves_notes(archive):
    a = archive.create_customer(1, {"name": "甲", "notes": "甲备注"})
    b = archive.create_customer(1, {"name": "甲公司", "notes": "乙备注"})
    item = archive.snapshot(1, source_key="merge:1", data={"kind": "message", "text": "原始记录"})
    archive.associate(1, item["id"], [{"customer_id": a["id"], "excerpt": "原始记录"}])
    merged = archive.merge(1, a["id"], b["id"])
    assert archive.items(1, cid=b["id"])
    assert "甲备注" in merged["notes"] and "乙备注" in merged["notes"]
    assert archive.require("customers", 1, a["id"], trash=True)["deleted_at"]


@pytest.mark.parametrize(
    "path",
    [
        "../secret.txt",
        "/etc/passwd",
        "C:/secret.txt",
        ".kxcz/auth/key.txt",
        "tools/SKILL.md",
        "x/.env",
        "AGENTS.md",
    ],
)
def test_system_paths_are_not_business_deliverables(path):
    with pytest.raises(ValueError):
        safe_business_path(path)


async def test_no_model_retains_original_and_retry_ledger(archive):
    item = archive.snapshot(
        1, source_key="unconfigured", data={"kind": "message", "text": "我服务的甲公司需要咨询"}
    )
    worker = CustomerWorker(SimpleNamespace(services=archive.services))
    job = archive.repo.list_records("jobs", 1)[0]
    await worker.process(job)
    assert archive.require("items", 1, item["id"])["text"]
    assert archive.repo.get("jobs", 1, job["id"])["error"] == "model_not_configured"
    archive.repo.update("jobs", 1, job["id"], {"kind": "analyze"}, state="processing")
    archive.repo.resume()
    assert archive.repo.get("jobs", 1, job["id"])["state"] == "pending"


async def test_ai_cannot_auto_create_unquoted_or_supplier_customer(archive, monkeypatch):
    item = archive.snapshot(
        1,
        source_key="classification",
        data={"kind": "message", "text": "甲公司是我的服务客户。采购供应商丙公司。"},
    )
    worker = CustomerWorker(SimpleNamespace(services=archive.services))

    async def fake_call(uid, messages):
        return (
            '{"items":[{"item_id":"'
            + item["id"]
            + '","customers":[{"name":"丙公司","service_client":false,"evidence":"供应商丙公司","excerpt":"供应商丙公司"},{"name":"虚构客户","service_client":true,"evidence":"不存在的原文","excerpt":"虚构客户"}]}]}'
        )

    monkeypatch.setattr(worker, "call_model", fake_call)
    await worker.analyze(1)
    assert archive.list_customers(1) == []
    assert archive.require("items", 1, item["id"])["status"] == "needs_confirmation"
