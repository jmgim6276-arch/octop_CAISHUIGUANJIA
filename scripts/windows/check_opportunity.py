"""Exercise the actual workbook with portable Python and no external requests."""

import runpy
import tempfile
from datetime import date
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook

root = Path(__file__).resolve().parents[2]
radar = runpy.run_path(str(root / "company-content/experts/kxcz-opportunity/tools/radar.py"))
run = radar["run"]
with tempfile.TemporaryDirectory() as folder:
    base = Path(folder)
    template = base / "台账.xlsx"
    run(None, template)
    wb = load_workbook(template)
    for i in range(500):
        wb["客户"].append(
            [
                str(i).zfill(18),
                f"演示客户{i}",
                "科技",
                "北京",
                "访谈",
                "2026-12-12",
                "新增门店" if i % 2 else "",
                "经营许可",
                "2026-12-19" if i % 5 == 0 else "",
            ]
        )
    wb["授权账表"].append(
        [
            "000000000000000000",
            "2026-11",
            "演示同意",
            "2026-12-31",
            200,
            100,
            -2,
            -1,
            90,
            10,
            50,
            "无",
        ]
    )
    wb["授权账表"].append(["000000000000000001", "2026-11", "", "2026-12-31", 200, 100, -2, -1])
    wb["跟进"].append(["000000000000000001|经营|", "成交", "甲"])
    wb["日历"].append(["模拟政策", "全国", "全部", "2026-12-21", "模拟", "是"])
    wb.save(template)
    today = date(2026, 12, 14)
    run(template, base / "a.xlsx", today=today)
    assert load_workbook(base / "a.xlsx")["商机池"].max_row == 851
    with (
        patch.dict("os.environ", {"KXCZ_TYC_TOKEN": "fiction"}),
        patch.dict(
            run.__globals__,
            fetch=lambda *a: (
                b'{"error_code":0,"result":{"items":[{"changeItem":"test","changeTime":"2026-12-11"}]}}'
            ),
        ),
    ):
        run(template, base / "b.xlsx", 1, True, today)
    result = load_workbook(base / "b.xlsx")
    assert result["商机池"].max_row == 855 and result["提醒"].max_row == 601
    assert any(r[3] == "成交" and r[2] == 0 for r in result["商机池"].values)
    assert "授权账表" not in result.sheetnames
    print("PASS 500 clients, deadlines, closed sales, authorization, simulated 822")
    # A ledger from the previous release has no professional review sheet.
    del wb["专业预警"]
    wb.save(base / "legacy.xlsx")
    run(base / "legacy.xlsx", base / "legacy-result.xlsx", today=today)
    assert load_workbook(base / "legacy-result.xlsx")["商机池"].max_row == 851

    book = load_workbook(template)
    for name in ("客户", "授权账表", "跟进", "日历"):
        book[name].delete_rows(2, book[name].max_row)
    for cid in ("A", "B", "C", "D", "E", "F"):
        book["客户"].append([cid, "企业" + cid, "", "", "访谈", today])
    for i in (3, 4):
        book["客户"][f"H{i}"] = "模拟许可"
        book["客户"][f"I{i}"] = date(2027, 2, 10)
    book["客户"]["L3"] = "证照续期"
    book["跟进"].append(["C|资质|2027-02-10", "暂停", "乙", "2026-12-15"])
    for month in ("10", "11"):
        book["授权账表"].append(["A", "2026-" + month, "演示", today, 200, 100, -2, -1, 90, 10])
    book["授权账表"].append(["D", "2026-11", "演示", today, "未知", 100, -2, -1])
    for cid, result, allowed, person in (
        ("A", "待复核", "是", ""),
        ("B", "确认额外需求", "否", "顾问"),
        ("C", "确认额外需求", "是", "顾问"),
        ("D", "正常解释", "是", "顾问"),
        ("E", "确认额外需求", "是", ""),
        ("F", "确认额外需求", "是", "顾问"),
    ):
        until = "2026-12-13" if cid == "F" else today
        book["专业预警"].append(
            [
                cid,
                "2026-11",
                "授权",
                until,
                "仅顾问指标",
                "私有异常",
                "内部底稿",
                "高",
                person,
                today,
                result,
                allowed,
                "研发",
            ]
        )
    src = base / "review.xlsx"
    book.save(src)
    run(src, base / "review-result.xlsx", authorized=True, today=today)
    report = load_workbook(base / "review-result.xlsx")
    assert report["专业复核"].max_row == 5
    assert report["履约"].max_row == 2
    assert report["今日行动"].max_row == 3
    assert report["核查"].max_row == 4
    assert any(row[6] == 4 for row in report["今日行动"].values)
    assert report["提醒"].max_row == 1
    for name in ("商机池", "今日行动", "提醒"):
        rows = str(list(report[name].values))
        assert all(secret not in rows for secret in ("仅顾问指标", "私有异常", "内部底稿"))
    suggested = [r for r in report["商机池"].values if "顾问复核" in str(r[7])]
    assert len(suggested) == 1 and suggested[0][1] == "企业C"
    book["跟进"].append([suggested[0][0], "失单", "乙"])
    book["跟进"].append(["B|资质|2027-02-10", "已办理", "甲"])
    book.save(src)
    run(src, base / "next.xlsx", authorized=True, today=today)
    next_report = load_workbook(base / "next.xlsx")
    assert next_report["履约"].max_row == 1 and next_report["今日行动"].max_row == 2
    assert next_report["专业复核"].max_row == 5
    run(src, base / "later.xlsx", authorized=True, today=date(2026, 12, 15))
    later = load_workbook(base / "later.xlsx")
    assert later["专业复核"].max_row == 1 and later["提醒"]["C2"].value == "90天内"
    run(src, base / "restricted.xlsx", today=today)
    restricted = load_workbook(base / "restricted.xlsx")
    assert restricted["专业复核"].max_row == restricted["今日行动"].max_row == 1
    print("PASS legacy ledger, merged actions, private review, coverage, dates and follow-up")
