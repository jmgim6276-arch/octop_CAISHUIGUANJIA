"""Offline regression checks for the advisor's private change tracking."""

import json
import runpy
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook, load_workbook

tools = Path(__file__).resolve().parents[2] / "company-content/experts/kxcz-opportunity/tools"
watch = runpy.run_path(str(tools / "watch.py"))


def report(risk="受限详情", stage="待核实", alert="15天内"):
    book = Workbook()
    sales = book.active
    sales.title = "商机池"
    sales.append(
        [
            "商机编号",
            "企业",
            "分数",
            "状态",
            "触发原因",
            "商机",
            "解决方案",
            "依据",
            "负责人",
            "下次跟进",
            "角色",
            "备注",
        ]
    )
    sales.append(
        [
            "A",
            "甲",
            0 if stage == "成交" else 40,
            stage,
            "事件",
            "核实",
            "联系",
            "来源",
            "待分配",
            "",
            "",
            "",
        ]
    )
    alerts = book.create_sheet("提醒")
    alerts.append(["编号", "原因", "状态"])
    alerts.append(["A", "事件", alert])
    for name, client, title in [("专业复核", "保密客户", risk), ("履约", "乙", "续期")]:
        page = book.create_sheet(name)
        page.append(["事项编号", "企业", "事项", "负责人", "到期日", "状态"])
        page.append(["B" + client, client, title, "王", "2027-01-10", "待处理"])
    return book


def diff(book, previous, today=date(2027, 1, 1)):
    entries, count = watch["changes"](book, previous, today)
    rows = list(book["本次变化"].values)[1:]
    assert len(rows) == count
    return {"version": 2, "entries": entries}, rows


book = report()
book["商机池"]["I2"] = None
legacy = json.dumps(list(book["商机池"].values)[1][1:11], ensure_ascii=False) + "15天内"
book["商机池"]["I2"] = "待分配"
state, rows = diff(book, {"entries": {"A": legacy}})
assert [r[-1] for r in rows] == ["专业复核", "履约"]
assert "保密客户" not in str(rows) and "受限详情" not in str(rows)
assert all(len(k) == len(v) == 64 for k, v in state["entries"].items())
assert not diff(report(), state)[1]
_, rows = diff(report(risk="复核变化"), state)
assert [(r[1], r[-1]) for r in rows] == [("更新", "专业复核")]
_, rows = diff(report(alert="7天内"), state)
assert [(r[1], r[-1]) for r in rows] == [("更新", "商机池")]
state, rows = diff(report(), state, date(2027, 1, 10))
assert len(rows) == 2 and all("到期" in r[4] for r in rows)
assert not diff(report(stage="成交"), state, date(2027, 1, 11))[1]

with TemporaryDirectory() as tmp:
    base = Path(tmp)
    source = base / "私有台账.xlsx"
    out = base / "监控"
    runpy.run_path(str(tools / "radar.py"))["run"](None, source)
    ledger = load_workbook(source)
    ledger["客户"].append(["模拟编号", "模拟公司"])
    ledger["授权账表"].append(["模拟编号", "2026-10", "演示授权", "2099-01-01", 110, 100, -2, -1])
    ledger["专业预警"].append(
        ["模拟编号", "2026-10", "演示授权", "2099-01-01", "R1", "受限详情", "证据", "高"]
    )
    ledger.save(source)
    ledger.close()
    for allowed, changes in [(True, 2), (False, 0), (True, 0)]:
        watch["scan"](source, out, 0, False, allowed)
        result = load_workbook(max(out.glob("*.xlsx")))
        assert result["本次变化"].max_row == changes + 1
        if not allowed:
            assert result["商机池"].max_row == 1
            assert result["专业复核"].max_row == 1
        assert "受限详情" not in str(list(result["本次变化"].values))
        result.close()
        raw = (out / "index.json").read_text(encoding="utf8")
        assert "模拟" not in raw and len(json.loads(raw)["entries"]) == 2
    try:
        watch["scan"](base / "不同台账.xlsx", out, 0, False, False)
    except ValueError as error:
        assert "独立输出目录" in str(error)
    else:
        raise AssertionError("监控目录应拒绝其他台账")

print("PASS migration, due dates, deduplication, protected details, skipped scans, isolation")
