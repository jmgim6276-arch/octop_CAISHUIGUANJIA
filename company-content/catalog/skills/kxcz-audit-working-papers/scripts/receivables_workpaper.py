"""Build a receivables confirmation workpaper from supplied evidence only."""

import argparse
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font


def build(data):
    book = Workbook()
    sheet = book.active
    sheet.title = "应收函证底稿"
    sheet.append(["工作草稿 · 未执行程序不得填为完成"])
    sheet.append(["客户", "账面余额", "已收回函金额", "账面减回函差额", "未回函余额", "实际证据", "待执行程序"])
    for row in data["receivables"]:
        balance = float(row["balance"])
        confirmed = row.get("confirmed")
        if balance < 0 or (confirmed is not None and not isinstance(confirmed, (int, float))):
            raise ValueError("余额及已收回函金额需为有效数字；未回函使用null")
        number = sheet.max_row + 1
        sheet.append([str(row["customer"]), balance, confirmed,
                      f"=B{number}-C{number}" if confirmed is not None else None,
                      0 if confirmed is not None else balance,
                      row.get("evidence") or "待提供",
                      "核对差异及支持凭证" if confirmed is not None else "跟进回函或取得替代程序证据"])
        for cell in (sheet.cell(number, 1), sheet.cell(number, 6), sheet.cell(number, 7)):
            cell.data_type = "s"
    end = sheet.max_row
    sheet.append(["合计", f"=SUM(B3:B{end})", f"=SUM(C3:C{end})", f"=SUM(D3:D{end})", f"=SUM(E3:E{end})"])
    sheet.append(["未回函不等于坏账；差额尚待核实。复核人及签字：待实际复核后填写。"])
    for row in sheet:
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if cell.row == 2:
                cell.font = Font(bold=True)
    for name, width in {"A": 30, "B": 18, "C": 20, "D": 22, "E": 20, "F": 42, "G": 44}.items():
        sheet.column_dimensions[name].width = width
    sheet.freeze_panes = "B3"
    return book


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    data = json.loads(Path(args.input).read_text("utf-8"))
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    build(data).save(output)
    print(json.dumps({"file": output.as_posix(), "status": "draft", "recalculation_required": True}, ensure_ascii=False))
