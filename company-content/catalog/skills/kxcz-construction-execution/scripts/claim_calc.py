# -*- coding: utf-8 -*-
"""
索赔计算书生成器
用法:
    python claim_calc.py --input assets/sample_claim.json --output 索赔计算书.xlsx
    python claim_calc.py --output 空白计算书.xlsx   (生成空白模板)

内容: 索赔事件与责任分析 / 工期索赔计算 / 费用索赔逐项计算 / 审核对比(申报vs审定)
费用口径内置于计算表备注列: 窝工按窝工费标准、机械按停滞费、利润仅限可计情形。
"""
import argparse
import json
import sys

try:
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
except ImportError:
    sys.exit("缺少 openpyxl，请先安装: pip install openpyxl")

THIN = Border(*[Side(style="thin")] * 4)
HEAD_FILL = PatternFill("solid", fgColor="D9E1F2")
TOTAL_FILL = PatternFill("solid", fgColor="FCE4D6")


def build(d):
    wb = Workbook()
    info = d.get("project", {})

    # ============ Sheet1: 事件与责任分析 ============
    ws = wb.active
    ws.title = "事件与责任分析"
    ws.cell(1, 1, f"索赔计算书 —— {info.get('name', '')}").font = Font(bold=True, size=14)
    ws.cell(2, 1, f"索赔编号: {info.get('claim_no', '')}    索赔方: {info.get('claimant', '')}"
                  f"    编制日期: {info.get('date', '')}")
    heads = ["序号", "索赔事件", "发生/持续时间", "责任分析", "合同条款依据", "时效核对"]
    for c, h in enumerate(heads, 1):
        cell = ws.cell(4, c, h)
        cell.font = Font(bold=True)
        cell.fill = HEAD_FILL
        cell.border = THIN
    for i, ev in enumerate(d.get("events", []), 1):
        vals = [i, ev.get("event", ""), ev.get("time", ""), ev.get("liability", ""),
                ev.get("clause", ""), ev.get("timeliness", "")]
        for c, v in enumerate(vals, 1):
            ws.cell(4 + i, c, v).border = THIN
    for col, w in zip("ABCDEF", [5, 34, 22, 34, 18, 22]):
        ws.column_dimensions[col].width = w

    # ============ Sheet2: 工期索赔 ============
    ws2 = wb.create_sheet("工期索赔计算")
    for c, h in enumerate(["序号", "延误事件", "延误天数(天)", "是否影响关键线路",
                           "共同延误切割说明", "可顺延天数(天)"], 1):
        cell = ws2.cell(1, c, h)
        cell.font = Font(bold=True)
        cell.fill = HEAD_FILL
        cell.border = THIN
    r = 2
    for i, dr in enumerate(d.get("delays", []), 1):
        vals = [i, dr.get("event", ""), dr.get("delay_days", ""), dr.get("critical", ""),
                dr.get("sharing", ""), dr.get("granted_days", "")]
        for c, v in enumerate(vals, 1):
            ws2.cell(r, c, v).border = THIN
        r += 1
    ws2.cell(r, 6, f"=SUM(F2:F{r-1})").font = Font(bold=True)
    ws2.cell(r, 2, "合计可顺延工期(天)").font = Font(bold=True)
    for c in range(1, 7):
        ws2.cell(r, c).fill = TOTAL_FILL
        ws2.cell(r, c).border = THIN
    note = d.get("delay_note", "注: 仅影响关键线路的延误方可顺延; 共同延误按初始延误原则切割责任。")
    ws2.cell(r + 2, 1, note)
    for col, w in zip("ABCDEF", [5, 30, 14, 18, 34, 16]):
        ws2.column_dimensions[col].width = w

    # ============ Sheet3: 费用索赔计算 ============
    ws3 = wb.create_sheet("费用索赔计算")
    heads3 = ["序号", "费用项目", "计算式", "数量/天数", "单价(元)", "小计(元)", "计算口径与审核要点"]
    for c, h in enumerate(heads3, 1):
        cell = ws3.cell(1, c, h)
        cell.font = Font(bold=True)
        cell.fill = HEAD_FILL
        cell.border = THIN
    r = 2
    for i, cost in enumerate(d.get("costs", []), 1):
        qty = float(cost.get("qty", 0) or 0)
        price = float(cost.get("price", 0) or 0)
        vals = [i, cost.get("item", ""), cost.get("formula", ""), qty, price,
                round(qty * price, 2), cost.get("note", "")]
        for c, v in enumerate(vals, 1):
            cell = ws3.cell(r, c, v)
            cell.border = THIN
            if c in (4, 5, 6):
                cell.number_format = "#,##0.00"
        r += 1
    ws3.cell(r, 2, "费用索赔合计(元)").font = Font(bold=True)
    ws3.cell(r, 6, f"=SUM(F2:F{r-1})").font = Font(bold=True)
    ws3.cell(r, 6).number_format = "#,##0.00"
    for c in range(1, 8):
        ws3.cell(r, c).fill = TOTAL_FILL
        ws3.cell(r, c).border = THIN
    for col, w in zip("ABCDEFG", [5, 20, 30, 12, 12, 14, 44]):
        ws3.column_dimensions[col].width = w

    # ============ Sheet4: 审核对比 ============
    ws4 = wb.create_sheet("审核对比表")
    for c, h in enumerate(["费用项目", "申报金额(元)", "审定金额(元)", "核减额(元)", "核减理由"], 1):
        cell = ws4.cell(1, c, h)
        cell.font = Font(bold=True)
        cell.fill = HEAD_FILL
        cell.border = THIN
    r = 2
    for cmp_ in d.get("comparison", []):
        claimed = float(cmp_.get("claimed", 0) or 0)
        audited = float(cmp_.get("audited", 0) or 0)
        vals = [cmp_.get("item", ""), claimed, audited, round(claimed - audited, 2), cmp_.get("reason", "")]
        for c, v in enumerate(vals, 1):
            cell = ws4.cell(r, c, v)
            cell.border = THIN
            if c in (2, 3, 4):
                cell.number_format = "#,##0.00"
        r += 1
    ws4.cell(r, 1, "合计").font = Font(bold=True)
    for col, letter in ((2, "B"), (3, "C"), (4, "D")):
        cell = ws4.cell(r, col, f"=SUM({letter}2:{letter}{r-1})")
        cell.font = Font(bold=True)
        cell.number_format = "#,##0.00"
    for c in range(1, 6):
        ws4.cell(r, c).fill = TOTAL_FILL
        ws4.cell(r, c).border = THIN
    for col, w in zip("ABCDE", [20, 16, 16, 14, 40]):
        ws4.column_dimensions[col].width = w
    return wb


def main():
    ap = argparse.ArgumentParser(description="索赔计算书生成器")
    ap.add_argument("--input", help="JSON数据文件(缺省生成空白模板)")
    ap.add_argument("--output", required=True, help="输出Excel路径")
    args = ap.parse_args()

    if args.input:
        with open(args.input, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not any(data.get(k) for k in ("events", "delays", "costs")):
            sys.exit("输入JSON缺少 events/delays/costs 数据，请参照 assets/sample_claim.json")
    else:
        data = {"project": {}}
    wb = build(data)
    wb.save(args.output)
    print(f"已生成: {args.output}")


if __name__ == "__main__":
    main()
