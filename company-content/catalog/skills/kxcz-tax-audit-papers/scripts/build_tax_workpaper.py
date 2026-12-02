"""Build a profit-to-tax workpaper from user-confirmed adjustments and a stated rate."""

import argparse
import json
import math
import sys
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment


def build(data):
    names = ("book_profit", "permanent_increase", "temporary_decrease", "allowed_losses", "assumed_rate")
    values = {name: data[name] for name in names}
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in values.values()) or not 0 <= values["assumed_rate"] <= 1:
        raise ValueError("需提供有效调整金额及0至1之间的明确假设税率")
    book = Workbook()
    sheet = book.active
    sheet.title = "所得税测算"
    for row in [["项目", "金额／比例", "来源与限制"], ["账面利润", values["book_profit"], "用户输入"], ["永久性调增", values["permanent_increase"], "用户已确认调整"], ["暂时性调减", values["temporary_decrease"], "用户已确认调整；未据此自动作递延税分录"], ["亏损前所得", "=B2+B3-B4", "仅按给定口径"], ["允许弥补亏损", values["allowed_losses"], "用户已确认假设；实际资格待证据核对"], ["假设应税所得", "=MAX(0,B5-B6)", "无其他调整的给定假设"], ["假设税率", values["assumed_rate"], "用户指定，不称已核实法规"], ["假设税额", "=B7*B8", "不是申报或鉴证结论"]]:
        sheet.append(row)
    sheet["B8"].number_format = "0.00%"
    sheet.column_dimensions["A"].width = 28
    sheet.column_dimensions["B"].width = 24
    sheet.column_dimensions["C"].width = 70
    for row in sheet:
        for cell in row:
            cell.alignment = Alignment(wrap_text=True)
        sheet.row_dimensions[row[0].row].height = 40
    return book


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    data = json.loads(Path(args.input).read_text("utf-8"))
    output = Path(args.output_dir).resolve()
    if not output.is_relative_to(Path.cwd().resolve()):
        raise ValueError("成果目录必须位于当前工作区")
    output.mkdir(parents=True, exist_ok=True)
    path = output / "tax-workpapers.xlsx"
    build(data).save(path)
    sys.path.insert(0, str(Path.cwd() / "tools"))
    from recalculate_workbook import recalculate
    recalculate(path.relative_to(Path.cwd()).as_posix())
    sheet = load_workbook(path, data_only=True).active
    result = {"taxable_income": sheet["B7"].value, "assumed_tax": sheet["B9"].value, "assumed_rate": data["assumed_rate"], "source": "用户给定假设", "legal_applicability_verified": False, "recalculated": True}
    (output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "analysis.md").write_text(f"# 所得税工作测算\n\n账面利润经给定调整及亏损扣除后，假设应税所得{result['taxable_income']}元、假设税额{result['assumed_tax']}元。\n\n本次只核对用户给定假设下的算术，未核实调整依据、亏损资格或实际适用税率；不是企业真实申报或鉴证结论。\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
