# -*- coding: utf-8 -*-
"""
签证变更台账生成器
用法:
    python change_order_ledger.py --input assets/sample_changes.json --output 签证变更台账.xlsx
    python change_order_ledger.py --output 空白台账.xlsx   (生成空白模板)

台账字段: 编号/类型/日期/事由部位/签认状态/报审金额/审定金额/核减额/计入进度款/结算处理
自动汇总: 报审合计、审定合计、核减合计、核减率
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

HEADERS = ["序号", "编号", "类型", "发生日期", "签认日期", "事由与部位",
           "签认状态", "报审金额(元)", "审定金额(元)", "核减额(元)", "计入进度款期数/金额", "结算处理"]


def build(d):
    wb = Workbook()
    ws = wb.active
    ws.title = "签证变更台账"
    info = d.get("project", {})
    ws.cell(1, 1, f"签证变更台账 —— {info.get('name', '')}").font = Font(bold=True, size=14)
    ws.cell(2, 1, f"合同编号: {info.get('contract_no', '')}    编制日期: {info.get('date', '')}    编制人: {info.get('editor', '')}")

    for c, h in enumerate(HEADERS, 1):
        cell = ws.cell(4, c, h)
        cell.font = Font(bold=True)
        cell.fill = HEAD_FILL
        cell.border = THIN
        cell.alignment = Alignment(wrap_text=True, horizontal="center")

    records = d.get("records", [])
    r = 5
    for i, rec in enumerate(records, 1):
        reported = float(rec.get("reported", 0) or 0)
        audited = float(rec.get("audited", 0) or 0)
        vals = [i, rec.get("no", ""), rec.get("type", ""), rec.get("occurred", ""),
                rec.get("signed", ""), rec.get("desc", ""), rec.get("status", ""),
                reported, audited, round(reported - audited, 2),
                rec.get("payment_note", ""), rec.get("settlement", "")]
        for c, v in enumerate(vals, 1):
            cell = ws.cell(r, c, v)
            cell.border = THIN
            if c in (8, 9, 10):
                cell.number_format = "#,##0.00"
        r += 1

    tr = r
    ws.cell(tr, 6, "合计").font = Font(bold=True)
    for col, letter in ((8, "H"), (9, "I"), (10, "J")):
        cell = ws.cell(tr, col, f"=SUM({letter}5:{letter}{r-1})")
        cell.font = Font(bold=True)
        cell.number_format = "#,##0.00"
    ws.cell(tr, 12, f'=IF(H{tr}=0,"",TEXT(J{tr}/H{tr},"0.0%")&" 核减率")')
    for c in range(1, 13):
        ws.cell(tr, c).border = THIN
        ws.cell(tr, c).fill = TOTAL_FILL

    widths = [5, 14, 8, 11, 11, 36, 12, 13, 13, 12, 20, 12]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[ws.cell(4, i).column_letter].width = w

    # 备注sheet
    ws2 = wb.create_sheet("填表说明")
    notes = [
        "1. 类型填写: 变更 / 签证 / 洽商 / 不予计价(须书面说明理由)。",
        "2. 签认状态: 监理已签 / 发包人已签 / 双方已签 / 待补签(注明补签时限与佐证材料)。",
        "3. 计入进度款: 填写期数与金额, 与进度款审核表逐期对应, 防止结算重复或遗漏。",
        "4. 结算处理: 进入结算 / 单独支付 / 核减 / 争议中。",
        "5. 同一事项只计一次: 台账按'事由+部位'查重, 签证与变更禁止重复申报。",
        "6. 工程量偏差超合同幅度(如±15%)的清单项, 按合同约定调整综合单价。",
    ]
    for i, n in enumerate(notes, 1):
        ws2.cell(i, 1, n)
    ws2.column_dimensions["A"].width = 90
    return wb


def main():
    ap = argparse.ArgumentParser(description="签证变更台账生成器")
    ap.add_argument("--input", help="JSON数据文件(缺省生成空白模板)")
    ap.add_argument("--output", required=True, help="输出Excel路径")
    args = ap.parse_args()

    if args.input:
        with open(args.input, "r", encoding="utf-8") as f:
            data = json.load(f)
        records = data.get("records", [])
        for i, rec in enumerate(records):
            for k in ("no", "type", "reported", "audited"):
                if k not in rec:
                    sys.exit(f"records[{i}] 缺少必需字段 '{k}'，请参照 assets/sample_changes.json")
    else:
        data = {"project": {}, "records": []}
    wb = build(data)
    wb.save(args.output)
    print(f"已生成: {args.output}")


if __name__ == "__main__":
    main()
