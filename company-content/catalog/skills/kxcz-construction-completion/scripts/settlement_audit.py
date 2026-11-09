# -*- coding: utf-8 -*-
"""
结算审核对比表生成器（建设单位/造价咨询审核）
用法:
    python settlement_audit.py --input assets/sample_audit.json --output 结算审核对比表.xlsx
    python settlement_audit.py --output 空白模板.xlsx   (生成空白模板)

JSON 输入格式参见 assets/sample_audit.json。
计算逻辑:
    核减额 = 报审金额 - 审定金额
    核减率 = 核减额 / 报审金额合计 × 100%
    核减率 > 15% 或 < 2% 触发预警(复核审核口径/深度)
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
SUM_FILL = PatternFill("solid", fgColor="E2EFDA")


def money(v):
    return round(float(v or 0), 2)


def head_row(ws, headers, row=1):
    for c, h in enumerate(headers, 1):
        cell = ws.cell(row, c, h)
        cell.font = Font(bold=True)
        cell.fill = HEAD_FILL
        cell.border = THIN
        cell.alignment = Alignment(wrap_text=True, horizontal="center")


def build(d):
    wb = Workbook()
    p = d.get("project", {})

    # ============ Sheet1: 审核概况 ============
    ws = wb.active
    ws.title = "审核概况"
    rows = [
        ("工程名称", p.get("name", "")),
        ("合同编号", p.get("contract_no", "")),
        ("施工单位(报审单位)", p.get("contractor", "")),
        ("建设单位(发包人)", p.get("employer", "")),
        ("审核单位", p.get("auditor", "")),
        ("合同价款(元)", p.get("contract_price", "")),
        ("送审结算金额(元)", p.get("submitted_total", "")),
        ("报审日期", p.get("submit_date", "")),
        ("审核起止日期", p.get("audit_period", "")),
        ("审核方法", p.get("method", "")),
        ("审核人 / 复核人", p.get("editor", "")),
        ("编制日期", p.get("date", "")),
    ]
    ws.cell(1, 1, "竣工结算审核对比表（建设单位/造价咨询）").font = Font(bold=True, size=16)
    for i, (k, v) in enumerate(rows, start=3):
        ws.cell(i, 1, k).font = Font(bold=True)
        ws.cell(i, 2, v)
        ws.cell(i, 1).border = THIN
        ws.cell(i, 2).border = THIN
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 42

    # ============ Sheet2: 审核对比明细 ============
    ws2 = wb.create_sheet("审核对比明细")
    head_row(ws2, ["序号", "审核类别", "项目名称/清单编码", "报审金额(元)",
                   "审定金额(元)", "核减额(元)", "核减原因分类", "核减依据说明"])
    detail = d.get("details", [])
    if not detail:
        print("提示: JSON 中无 details（审核明细）数据，生成为空表。")
    r = 2
    rep_total = aud_total = 0.0
    for i, it in enumerate(detail, 1):
        rep = money(it.get("reported", 0))
        aud = money(it.get("audited", 0))
        cut = round(rep - aud, 2)
        rep_total += rep
        aud_total += aud
        vals = [i, it.get("category", ""), it.get("name", ""), rep, aud, cut,
                it.get("reason_type", ""), it.get("basis", "")]
        for c, v in enumerate(vals, 1):
            cell = ws2.cell(r, c, v)
            cell.border = THIN
            if c in (4, 5, 6):
                cell.number_format = "#,##0.00"
        if cut > 0:
            ws2.cell(r, 6).fill = WARN_FILL
        r += 1
    cut_total = round(rep_total - aud_total, 2)
    rate = round(cut_total / rep_total * 100, 2) if rep_total else 0.0
    ws2.cell(r, 3, "合计").font = Font(bold=True)
    ws2.cell(r, 3).fill = SUM_FILL
    for c, v in zip((4, 5, 6), (round(rep_total, 2), round(aud_total, 2), cut_total)):
        cell = ws2.cell(r, c, v)
        cell.font = Font(bold=True)
        cell.fill = SUM_FILL
        cell.number_format = "#,##0.00"
        cell.border = THIN
    for col, w in zip("ABCDEFGH", [6, 14, 32, 14, 14, 14, 16, 36]):
        ws2.column_dimensions[col].width = w

    # ============ Sheet3: 核减分析与预警 ============
    ws3 = wb.create_sheet("核减分析与预警")
    ws3.cell(1, 1, "核减汇总与预警").font = Font(bold=True, size=14)
    warn_msg = ""
    if rep_total:
        if rate > 15:
            warn_msg = "核减率超过15%%: %.2f%%, 请复核审核口径是否存在错杀(如漏计应计调差)" % rate
            print("警告: " + warn_msg)
        elif rate < 2:
            warn_msg = "核减率低于2%%: %.2f%%, 请复核审核深度是否不足" % rate
            print("提示: " + warn_msg)
        else:
            warn_msg = "核减率 %.2f%%, 处于正常区间(2%%~15%%)" % rate
    rows3 = [
        ("报审金额合计(元)", round(rep_total, 2)),
        ("审定金额合计(元)", round(aud_total, 2)),
        ("核减额合计(元)", cut_total),
        ("核减率", "%.2f%%" % rate if rep_total else "-"),
        ("预警提示", warn_msg or "无报审数据"),
    ]
    r = 3
    for k, v in rows3:
        ws3.cell(r, 1, k).font = Font(bold=True)
        ws3.cell(r, 1).border = THIN
        cell = ws3.cell(r, 2, v)
        cell.border = THIN
        if isinstance(v, (int, float)):
            cell.number_format = "#,##0.00"
        r += 1

    # 核减原因分类汇总
    r += 1
    ws3.cell(r, 1, "核减原因分类统计").font = Font(bold=True)
    r += 1
    head_row(ws3, ["核减原因分类", "涉及项数", "核减额小计(元)"], row=r)
    cat_stat = {}
    for it in detail:
        cat = it.get("reason_type", "未分类")
        rep = money(it.get("reported", 0))
        aud = money(it.get("audited", 0))
        st = cat_stat.setdefault(cat, [0, 0.0])
        st[0] += 1
        st[1] += (rep - aud)
    r += 1
    for cat, (cnt, amt) in cat_stat.items():
        ws3.cell(r, 1, cat).border = THIN
        ws3.cell(r, 2, cnt).border = THIN
        cell = ws3.cell(r, 3, round(amt, 2))
        cell.border = THIN
        cell.number_format = "#,##0.00"
        r += 1
    ws3.column_dimensions["A"].width = 26
    ws3.column_dimensions["B"].width = 16
    ws3.column_dimensions["C"].width = 20

    # ============ Sheet4: 扣减项核对表 ============
    ws4 = wb.create_sheet("扣减项核对")
    head_row(ws4, ["序号", "扣减项目", "应扣金额(元)", "已扣金额(元)",
                   "差额(元)", "核对结论"])
    deductions = d.get("deductions", [])
    r = 2
    ded_gap = 0.0
    for i, dd in enumerate(deductions, 1):
        should = money(dd.get("should", 0))
        done = money(dd.get("done", 0))
        gap = round(should - done, 2)
        ded_gap += gap
        vals = [i, dd.get("name", ""), should, done, gap, dd.get("conclusion", "")]
        for c, v in enumerate(vals, 1):
            cell = ws4.cell(r, c, v)
            cell.border = THIN
            if c in (3, 4, 5):
                cell.number_format = "#,##0.00"
        if abs(gap) > 0.01:
            ws4.cell(r, 5).fill = WARN_FILL
        r += 1
    if abs(ded_gap) > 0.01:
        print("警告: 扣减项存在差额 %.2f 元, 请核查是否漏扣!" % ded_gap)
    ws4.cell(r, 2, "合计").font = Font(bold=True)
    ws4.cell(r, 2).fill = SUM_FILL
    for col, w in zip("ABCDEF", [6, 28, 16, 16, 14, 20]):
        ws4.column_dimensions[col].width = w

    return wb


def main():
    ap = argparse.ArgumentParser(description="结算审核对比表生成器(建设单位/造价咨询)")
    ap.add_argument("--input", help="输入JSON文件路径")
    ap.add_argument("--output", required=True, help="输出xlsx文件路径")
    args = ap.parse_args()

    if args.input:
        try:
            with open(args.input, "r", encoding="utf-8") as f:
                d = json.load(f)
        except Exception as e:
            sys.exit("读取输入文件失败: %s" % e)
    else:
        d = {"project": {}, "details": [], "deductions": []}
        print("未提供 --input, 生成空白模板。")

    wb = build(d)
    wb.save(args.output)
    print("已生成: %s" % args.output)


if __name__ == "__main__":
    main()
