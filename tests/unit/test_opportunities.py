"""Offline customer opportunity workflow, without model calls or real ledger data."""

from __future__ import annotations

import json
import time
from datetime import date
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import load_workbook

from octop.config import OctopConfig
from octop.infra import opportunities
from octop.infra.customers.service import CustomerArchive
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import RepoBundle, SharedServices
from octop.infra.errors import OctopError
from octop.infra.opportunities import OpportunityService, template_bytes
from octop.infra.utils.paths import PathLayout


@pytest.fixture
def today(monkeypatch):
    clock = [date(2026, 12, 17)]
    monkeypatch.setattr(opportunities, "_today", lambda: clock[0])
    return clock


@pytest.fixture
def book():
    b = load_workbook(BytesIO(template_bytes()))
    b["客户"].append(["A", "示范企业", "服务", "江苏", "访谈", "2026-12-16"])
    return b


def save(book):
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def test_authorization_before_evaluation_and_expiry_after_import(tmp_path, today, book):
    service = OpportunityService(tmp_path, 1)
    book["授权账表"].append(
        [
            "A",
            "2026-11",
            "凭证甲",
            "2026-12-17",
            945673,
            20000,
            -1,
            -2,
            750000,
            11000,
            5,
            "无",
            1,
            2,
            8,
        ]
    )
    book["授权账表"].append(["A", "2026-10", "凭证乙", "2026-12-16", "过期的无效金额", 200, -1, -2])
    book["授权账表"].append(["A", "2026-09", "", "2026-12-25", "", "", "", "", "", "", 777, "无"])
    raw = save(book)
    skipped = service.scan(raw)
    assert not skipped["items"] and "未确认授权" in skipped["issues"][0]
    scanned = service.scan(raw, authorized=True)
    assert {item["title"] for item in scanned["items"]} == {
        "业财诊断",
        "回款管理",
        "研发辅助账",
        "库存清查",
        "往来清理",
    }
    assert len(scanned["issues"]) == 2 and all("授权" in s for s in scanned["issues"])
    assert not any(tmp_path.rglob("*.xlsx"))
    payload = next(tmp_path.rglob("batch.json")).read_text(encoding="utf-8")
    for marker in ("凭证甲", "凭证乙", "过期的无效金额", "945673", "750000"):
        assert marker not in payload and marker not in json.dumps(scanned, ensure_ascii=False)
    today[0] = date(2026, 12, 18)
    assert not service.list_items()["items"]
    with pytest.raises(KeyError):
        service.follow(scanned["items"][0]["id"], "成交")


def test_diligence_and_review_gate(tmp_path, today, book):
    service = OpportunityService(tmp_path, 1)
    base = ["A", "2026-11", "访谈授权", "2026-12-31"]
    book["尽职调查"].append([*base, "采购与付款", "通过", "底稿", "乙"])
    book["尽职调查"].append([*base, "销售与收款", "异常", "销售底稿"])
    book["尽职调查"].append([*base, "资金管理", "通过"])
    for code, reviewer, allow in (("C1", "甲", "是"), ("C2", "甲", "否"), ("C3", "", "是")):
        book["专业预警"].append(
            [
                *base,
                code,
                "不应外传的明细",
                "内部证据",
                "高",
                reviewer,
                "2026-12-24",
                "确认额外需求",
                allow,
                "研发",
            ]
        )
    scanned = service.scan(save(book), authorized=True)
    reviews = [x for x in scanned["items"] if x["kind"] == "review"]
    assert len(scanned["checklist"]) == 9
    assert len(reviews) == 5
    assert len(scanned["items"]) == 6
    assert "不应外传" not in json.dumps(scanned, ensure_ascii=False)
    assert "内部证据" not in next(tmp_path.rglob("batch.json")).read_text(encoding="utf-8")
    assert len([r for r in reviews if r["status"] == "待复核"]) == 3
    diligence = next(r for r in reviews if r["title"].startswith("尽调"))
    with pytest.raises(ValueError):
        service.follow(diligence["id"], "报价")
    with pytest.raises(ValueError):
        service.follow(diligence["id"], "处理中")
    for r in reviews:
        if r["status"] == "确认额外需求":
            service.follow(r["id"], "正常解释", owner="甲")
    assert all(x["kind"] == "review" for x in service.list_items()["items"])


def test_legacy_ledger_follows_archive_scope_and_rescan(tmp_path, today, book):
    service = OpportunityService(tmp_path, 1)
    book.remove(book["尽职调查"])
    book.remove(book["专业预警"])
    book["客户"]["G2"] = "设立分部"
    book["客户"]["H2"] = "示范许可"
    book["客户"]["I2"] = "2026-12-22"
    book["客户"]["L2"] = "证照续期"
    book["跟进"].append(["A|经营|", "方案沟通", "王", "2026-12-19"])
    book["跟进"].append(["A|经营|", "已确认", "赵", "2026-12-23"])
    book["日历"].append(["政策一", "全国", "全部", "2026-12-22", "核实", "否"])
    book["日历"].append(["政策二", "江苏", "服务", "2026-12-20", "核实", "是"])
    args = {"customer_id": "client-1", "customer_name": "示范企业"}
    data = save(book)
    scanned = service.scan(data, **args)
    (svc,) = [r for r in scanned["items"] if r["kind"] == "service"]
    assert svc["title"] == "证照续期" and not svc["score"]
    assert len(scanned["items"]) == 3
    row = next(r for r in scanned["items"] if r["title"] == "财务外包")
    assert row["status"] == "已确认" and row["owner"] == "赵"
    assert not service.list_items()["items"]
    assert not OpportunityService(tmp_path, 2).list_items("client-1")["items"]
    with pytest.raises(KeyError):
        service.follow(row["id"], "成交", customer_id="client-2")
    with pytest.raises(KeyError):
        OpportunityService(tmp_path, 2).follow(row["id"], "成交", customer_id="client-1")
    with pytest.raises(ValueError):
        service.scan(data, customer_id="client-1", customer_name="其他企业")
    with pytest.raises(ValueError):
        service.follow(row["id"], "暂停", customer_id="client-1")
    service.follow(row["id"], "暂停", "下周再看", "2026-12-21", "黄", customer_id="client-1")
    again = OpportunityService(tmp_path, 1).scan(data, **args)
    tracked = next(r for r in again["items"] if r["id"] == row["id"])
    assert tracked["status"] == "暂停" and tracked["owner"] == "黄" and not tracked["score"]
    today[0] = date(2026, 12, 21)
    resumed = next(r for r in service.list_items("client-1")["items"] if r["id"] == row["id"])
    assert resumed["status"] == "待核实" and resumed["score"] > 0 and resumed["note"] == "下周再看"
    book["客户"].append(["B", "其他企业"])
    with pytest.raises(ValueError):
        service.scan(save(book), **args)
    assert service.list_items("client-1")["scanned"] == 1


def test_bad_input_never_overwrites_good_scan(tmp_path: Path, today, book):
    service = OpportunityService(tmp_path, 1)
    book["客户"]["G2"] = "增加业务"
    baseline = service.scan(save(book))
    book["授权账表"].append(["A", "2026-12", "合法授权", "2027-01-01", "=1+1"])
    with pytest.raises(ValueError, match="公式"):
        service.scan(save(book), authorized=True)
    book["授权账表"]["E2"] = 1
    book["授权账表"].append(["A", "2026-12", "合法授权", "2027-01-01", 5])
    with pytest.raises(ValueError, match="保留一行"):
        service.scan(save(book), authorized=True)
    for invalid in (b"not a workbook", b"", b"x" * (5 * 1024 * 1024 + 1)):
        with pytest.raises(ValueError):
            service.scan(invalid)
    assert service.list_items() == baseline


def test_merge_records_preserve_reviews_and_scoped_followups(tmp_path, today, book):
    service = OpportunityService(tmp_path, 1)
    book["客户"]["G2"] = "经营范围增加"
    book["专业预警"].append(
        [
            "A",
            "2026-11",
            "授权记录",
            "2026-12-31",
            "指标1",
            "资料",
            "依据",
            "高",
            "待分配",
            "2026-12-24",
            "确认额外需求",
            "是",
            "研发",
        ]
    )
    data = save(book)
    args = {"authorized": True, "customer_name": "示范企业"}
    before = service.scan(data, **args, customer_id="source")
    assert len(before["items"]) == 2
    review = next(i for i in before["items"] if i["kind"] == "review")
    assert review["status"] == "待复核"
    with pytest.raises(ValueError):
        service.follow(review["id"], "确认额外需求", owner="未分配", customer_id="source")
    changed = service.follow(review["id"], "确认额外需求", owner="顾问", customer_id="source")
    generated = next(i for i in changed["items"] if i["title"] == "研发辅助账")
    service.follow(generated["id"], "报价", note="保留事项", customer_id="source")
    dest = service.scan(data, **args, customer_id="target")
    other = next(i for i in dest["items"] if i["kind"] == "sales")
    service.follow(other["id"], "排除", note="目标优先", customer_id="target")
    service.merge("source", "target", "示范企业")
    assert not service.list_items("source")["items"]
    combined = service.list_items("target")["items"]
    assert len(combined) == 3 and all(i["customer_id"] == "target" for i in combined)
    assert {i["note"] for i in combined} == {"保留事项", "目标优先", ""}
    service.merge("source", "target", "示范企业")
    book["客户"]["A2"] = book["专业预警"]["A2"] = "B"
    again = service.scan(save(book), **args, customer_id="target")
    assert again["items"] == combined
    book["专业预警"]["L2"] = "否"
    revoked = service.scan(save(book), **args, customer_id="target")
    assert len(revoked["items"]) == 2
    assert next(i for i in revoked["items"] if i["kind"] == "review")["status"] == "待复核"


def test_distinct_company_merge_never_transfers_authorization_and_purge_is_scoped(
    tmp_path, today, book
):
    service = OpportunityService(tmp_path, 1)
    book["客户"]["G2"] = "设立分部"
    book["授权账表"].append(["A", "2026-11", "授权", "2026-12-30", 101, 70, -1, -2])
    data = save(book)
    batch = service.scan(data)
    other = OpportunityService(tmp_path, 2)
    args = {"authorized": True, "customer_name": "示范企业", "customer_id": "old"}
    other.scan(data, **args)
    before = service.scan(data, **args)
    assert len(before["items"]) == 2
    signal = next(r for r in before["items"] if not r["period"])
    service.follow(signal["id"], "已确认", note="原记录", customer_id="old")
    service.merge("old", "new", "目标企业")
    merged = service.list_items("new")
    assert len(merged["items"]) == 1 and "未迁入" in merged["issues"][0]
    assert merged["items"][0]["company"] == "示范企业"
    assert merged["items"][0]["note"] == "原记录"
    book["客户"]["B2"] = "目标企业"
    book["授权账表"]["C2"] = "新授权"
    again = service.scan(save(book), authorized=True, customer_name="目标企业", customer_id="new")
    assert len(again["items"]) == 2
    assert next(i for i in again["items"] if not i["period"])["note"] == "原记录"
    with pytest.raises(ValueError):
        service.purge("")
    service.purge("new")
    service.purge("new")
    assert not service.list_items("new")["items"]
    assert service.list_items() == batch
    assert len(other.list_items("old")["items"]) == 2


def test_archive_merge_trash_restore_and_retention(tmp_path, today, book):
    db = SqlitePool(tmp_path / "test.db")
    try:
        run_migrations(db)
        svc = SharedServices(PathLayout(tmp_path), OctopConfig(), RepoBundle.from_pool(db))
        svc.user_repo.create(username="alice", role="user")
        archive = CustomerArchive(svc)
        service = OpportunityService(svc.paths.customers_dir.parent, 1)
        src = archive.create_customer(1, {"name": "示范企业"})["id"]
        dst = archive.create_customer(1, {"name": "新企业"})["id"]
        book["客户"]["G2"] = "经营变化"
        book["授权账表"].append(["A", "2026-11", "授权", "2026-12-30", 101, 70, -1, -2])
        service.scan(save(book), authorized=True, customer_id=src, customer_name="示范企业")
        archive.merge(1, src, dst)
        with pytest.raises(OctopError):
            archive.require("customers", 1, src)
        assert len(service.list_items(dst)["items"]) == 1
        archive.change_trash(1, "customers", src, True)
        assert service.list_items(src)["items"][0]["title"] == "业财诊断"
        archive.change_trash(1, "customers", src, False)
        archive.purge_expired()
        assert service.list_items(src)["items"]
        archive.repo.update("customers", 1, src, {}, deleted_at=int(time.time()) - 31 * 86400)
        archive.purge_expired()
        assert not service.list_items(src)["items"]
        assert len(service.list_items(dst)["items"]) == 1
    finally:
        db.close()
