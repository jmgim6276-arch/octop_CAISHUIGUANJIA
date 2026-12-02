# -*- coding: utf-8 -*-
"""
进度款支付审核表生成器
用法:
    python progress_payment_audit.py --input assets/sample_progress.json --output 进度款审核表.xlsx
    python progress_payment_audit.py --output 空白模板.xlsx   (生成空白模板)

JSON 输入格式参见 assets/sample_progress.json。
计算逻辑:
    本期产值 = 分部分项 + 措施 + 已确认签证变更 + 其他
    本期应付 = 本期产值 × 支付比例 - 预付款扣回 - 甲供材扣款 - 质保金预留 - 其他扣款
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
WARN_FILL = PatternFill("solid", fgColor="FCE4D6")


def money(v):
    return round(float(v or 0), 2)


def build(d):
    wb = Workbook()

    # ============ Sheet1: 封面/工程信息 ============
    ws = wb.active
    ws.title = "工程信息"
    info = d.get("project", {})
    rows = [
        ("工程名称", info.get("name", "")),
        ("合同编号", info.get("contract_no", "")),
        ("计价方式", info.get("pricing_type", "")),
        ("合同价款(元)", info.get("contract_price", "")),
        ("其中: 暂列金额(元)", info.get("provisional_sum", "")),
        ("本期期数", info.get("period", "")),
        ("计量周期", info.get("period_range", "")),
        ("进度款支付比例", info.get("pay_ratio", "")),
        ("质保金比例", info.get("retention_ratio", "")),
        ("编制人 / 审核人", info.get("editor", "")),
        ("编制日期", info.get("date", "")),
    ]
    ws.cell(1, 1, "工程进度款支付审核表").font = Font(bold=True, size=16)
    for i, (k, v) in enumerate(rows, start=3):
        ws.cell(i, 1, k).font = Font(bold=True)
        ws.cell(i, 2, v)
        ws.cell(i, 1).border = THIN
        ws.cell(i, 2).border = THIN
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 40

    # ============ Sheet2: 本期已完工程量与产值 ============
    ws2 = wb.create_sheet("本期完成产值")
    headers = ["序号", "清单编码", "项目名称", "单位", "合同综合单价(元)",
               "上期累计完成量", "本期完成量", "本期核定量", "核减量", "本期产值(元)", "核定量依据"]
    for c, h in enumerate(headers, 1):
        cell = ws2.cell(1, c, h)
        cell.font = Font(bold=True)
        cell.fill = HEAD_FILL
        cell.border = THIN
        cell.alignment = Alignment(wrap_text=True, horizontal="center")
    items = d.get("items", [])
    r = 2
    for i, it in enumerate(items, 1):
        prior = money(it.get("prior_qty", 0))
        reported = money(it.get("reported_qty", 0))
        audited = money(it.get("audited_qty", it.get("reported_qty", 0)))
        price = money(it.get("unit_price", 0))
        vals = [i, it.get("code", ""), it.get("name", ""), it.get("unit", ""),
                price, prior, reported, audited, round(reported - audited, 2),
                round(audited * price, 2), it.get("basis", "")]
        for c, v in enumerate(vals, 1):
            cell = ws2.cell(r, c, v)
            cell.border = THIN
            if c in (5, 10):
                cell.number_format = "#,##0.00"
        r += 1
    total_row = r
    ws2.cell(total_row, 3, "本期分部分项工程费合计").font = Font(bold=True)
    ws2.cell(total_row, 10, f"=SUM(J2:J{r-1})").font = Font(bold=True)
    ws2.cell(total_row, 10).number_format = "#,##0.00"
    for c in range(1, 12):
        ws2.cell(total_row, c).border = THIN
        ws2.cell(total_row, c).fill = WARN_FILL
    widths = [6, 14, 30, 8, 14, 14, 12, 12, 10, 14, 24]
    for i, w in enumerate(widths, 1):
        ws2.column_dimensions[chr(64 + i)].width = w

    # ============ Sheet3: 其他费用与扣减 ============
    ws3 = wb.create_sheet("费用与扣减计算")
    other = d.get("other_fees", {})
    deduct = d.get("deductions", {})
    p = d.get("project", {})
    data = [
        ("一、本期完成产值", "", ""),
        ("分部分项工程费", total_value(items), "见[本期完成产值]表合计"),
        ("措施项目费", money(other.get("measure_fee", 0)), other.get("measure_basis", "按支付分解表/合同比例")),
        ("已确认签证变更价款", money(other.get("change_fee", 0)), other.get("change_basis", "已签认部分")),
        ("计日工等其他项目费", money(other.get("daywork_fee", 0)), ""),
        ("本期完成产值 小计", "=B2+B3+B4+B5", ""),
        ("二、扣减项", "", ""),
        ("预付款扣回", money(deduct.get("advance_deduct", 0)), deduct.get("advance_basis", "起扣点/扣回比例见合同")),
        ("甲供材料扣款", money(deduct.get("owner_material", 0)), deduct.get("material_basis", "本期领用×甲供单价")),
        ("质保金预留", "=ROUND(B6*" + str(money(p.get("retention_ratio", 0))) + ",2)", "比例≤3%(建质[2017]138号)"),
        ("其他扣款", money(deduct.get("other_deduct", 0)), deduct.get("other_basis", "")),
        ("扣减项 小计", "=SUM(B8:B11)", ""),
        ("三、本期应付进度款", "", ""),
        ("支付比例", money(p.get("pay_ratio", 0)), "合同约定"),
        ("本期应付金额", "=ROUND(B6*B14-B12,2)", "产值×支付比例-扣减项"),
        ("四、累计核对", "", ""),
        ("截止上期累计已付", money(d.get("prior_paid", 0)), ""),
        ("累计已付+本期应付", "=B15+B17", ""),
        ("合同价款×支付比例上限", "=ROUND(" + str(money(p.get("contract_price", 0))) + "*B14,2)", "超付预警线"),
        ("超付预警判断", '=IF(B19<=0,"未提供有效合同价款，无法判断",IF(B18>B19,"预警:累计支付超上限,须停止支付","正常"))', ""),
    ]
    for i, (k, v, note) in enumerate(data, 1):
        cell = ws3.cell(i, 1, k)
        cell.border = THIN
        if k.startswith(("一、", "二、", "三、", "四、")):
            cell.font = Font(bold=True)
            cell.fill = HEAD_FILL
        ws3.cell(i, 2, v).border = THIN
        if isinstance(v, (int, float)) or (isinstance(v, str) and v.startswith("=")):
            ws3.cell(i, 2).number_format = "#,##0.00"
        ws3.cell(i, 3, note).border = THIN
    ws3.column_dimensions["A"].width = 26
    ws3.column_dimensions["B"].width = 18
    ws3.column_dimensions["C"].width = 34

    # ============ Sheet4: 审核意见 ============
    ws4 = wb.create_sheet("审核意见")
    ws4.cell(1, 1, "审核意见与核减说明").font = Font(bold=True, size=13)
    for i, op in enumerate(d.get("audit_notes", []), start=3):
        ws4.cell(i, 1, f"{i-2}. {op}")
    ws4.column_dimensions["A"].width = 100
    return wb


def total_value(items):
    s = 0.0
    for it in items:
        audited = money(it.get("audited_qty", it.get("reported_qty", 0)))
        s += audited * money(it.get("unit_price", 0))
    return round(s, 2)


def main():
    ap = argparse.ArgumentParser(description="进度款支付审核表生成器")
    ap.add_argument("--input", help="JSON数据文件(缺省生成空白模板)")
    ap.add_argument("--output", required=True, help="输出Excel路径")
    args = ap.parse_args()

    if args.input:
        with open(args.input, "r", encoding="utf-8") as f:
            data = json.load(f)
        missing = [k for k in ("project", "items") if k not in data]
        if missing:
            sys.exit(f"输入JSON缺少必需字段: {missing}，请参照 assets/sample_progress.json")
        if "pay_ratio" not in data.get("project", {}):
            sys.exit("project.pay_ratio(支付比例)为必填项，请补充后重试")
    else:
        data = {"project": {}, "items": [], "other_fees": {}, "deductions": {},
                "audit_notes": ["(示例)核减说明请逐条列示"]}
    wb = build(data)
    from pathlib import Path
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    wb.save(args.output)
    print(f"已生成: {args.output}")


if __name__ == "__main__":
    main()
