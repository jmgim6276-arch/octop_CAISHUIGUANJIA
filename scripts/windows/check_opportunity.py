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
