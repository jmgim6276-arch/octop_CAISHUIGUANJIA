# -*- coding: utf-8 -*-
"""
竣工结算书生成器（施工单位编制报审）
用法:
    python settlement_report.py --input assets/sample_settlement.json --output 竣工结算书.xlsx
    python settlement_report.py --output 空白模板.xlsx   (生成空白模板)

JSON 输入格式参见 assets/sample_settlement.json。
计算逻辑:
    结算总额 = 分部分项(含变更调整) + 措施 + 其他项目(计日工+总包服务费+暂列实际发生) + 规费 + 税金
    应收尾款 = 结算总额 - 累计已付款 - 甲供材抵扣 - 预付款未冲抵 - 其他扣款 - 质保金(≤3%)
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

    # ============ Sheet1: 封面/工程信息 ============
    ws = wb.active
    ws.title = "工程信息"
    rows = [
        ("工程名称", p.get("name", "")),
        ("合同编号", p.get("contract_no", "")),
        ("施工单位(编制单位)", p.get("contractor", "")),
        ("建设单位(发包人)", p.get("employer", "")),
        ("计价方式", p.get("pricing_type", "")),
        ("合同价款(元)", p.get("contract_price", "")),
        ("竣工验收合格日期", p.get("acceptance_date", "")),
        ("结算报审日期", p.get("submit_date", "")),
        ("计税方式", p.get("tax_type", "增值税一般计税9%")),
        ("质保金比例(上限3%)", p.get("retention_ratio", "")),
        ("缺陷责任期(最长2年)", p.get("defect_period", "")),
        ("是否实行施工过程结算", p.get("process_settlement", "")),
        ("编制人 / 审核人", p.get("editor", "")),
        ("编制日期", p.get("date", "")),
    ]
    ws.cell(1, 1, "竣工结算书（施工单位报审）").font = Font(bold=True, size=16)
    for i, (k, v) in enumerate(rows, start=3):
        ws.cell(i, 1, k).font = Font(bold=True)
        ws.cell(i, 2, v)
        ws.cell(i, 1).border = THIN
        ws.cell(i, 2).border = THIN
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 42

    # ============ Sheet2: 分部分项工程结算计价表 ============
    ws2 = wb.create_sheet("分部分项结算计价表")
    head_row(ws2, ["序号", "清单编码", "项目名称", "单位", "合同综合单价(元)",
                   "合同工程量", "结算审定工程量", "工程量增减", "合价(元)",
                   "计价依据/备注"])
    items = d.get("items", [])
    if not items:
        print("提示: JSON 中无 items（分部分项）数据，生成为空表。")
    r = 2
    sub_total = 0.0
    for i, it in enumerate(items, 1):
        price = money(it.get("unit_price", 0))
        cq = money(it.get("contract_qty", 0))
        fq = money(it.get("final_qty", 0))
        amt = round(fq * price, 2)
        sub_total += amt
        vals = [i, it.get("code", ""), it.get("name", ""), it.get("unit", ""),
                price, cq, fq, round(fq - cq, 2), amt, it.get("basis", "")]
        for c, v in enumerate(vals, 1):
            cell = ws2.cell(r, c, v)
            cell.border = THIN
        r += 1
    cell = ws2.cell(r, 3, "分部分项工程费合计")
    cell.font = Font(bold=True)
    cell.fill = SUM_FILL
    ws2.cell(r, 9, round(sub_total, 2)).font = Font(bold=True)
    ws2.cell(r, 9).fill = SUM_FILL
    for c in range(1, 11):
        ws2.cell(r, c).border = THIN
    for col, w in zip("ABCDEFGHIJ", [6, 14, 30, 8, 14, 12, 12, 12, 14, 26]):
        ws2.column_dimensions[col].width = w

    # ============ Sheet3: 措施项目结算计价表 ============
    ws3 = wb.create_sheet("措施项目结算计价表")
    head_row(ws3, ["序号", "项目名称", "计价方式(单价/总价措施)", "计算基础/说明",
                   "金额(元)", "备注"])
    measures = d.get("measures", [])
    m_total = 0.0
    r = 2
    for i, m in enumerate(measures, 1):
        amt = money(m.get("amount", 0))
        m_total += amt
        vals = [i, m.get("name", ""), m.get("type", ""), m.get("basis", ""),
                amt, m.get("note", "")]
        for c, v in enumerate(vals, 1):
            ws3.cell(r, c, v).border = THIN
        r += 1
    ws3.cell(r, 2, "措施项目费合计").font = Font(bold=True)
    ws3.cell(r, 2).fill = SUM_FILL
    ws3.cell(r, 5, round(m_total, 2)).font = Font(bold=True)
    ws3.cell(r, 5).fill = SUM_FILL
    for col, w in zip("ABCDEF", [6, 30, 20, 30, 14, 24]):
        ws3.column_dimensions[col].width = w

    # ============ Sheet4: 其他项目结算计价表 ============
    ws4 = wb.create_sheet("其他项目结算计价表")
    head_row(ws4, ["序号", "项目名称", "计算说明", "金额(元)", "依据/备注"])
    others_raw = d.get("others", [])
    # 计日工与总承包服务费从用户输入取值
    others = []
    for o in others_raw:
        others.append(o)
    # 暂列金额校验: 只能计入实际发生并经确认的部分, 余额归发包人
    prov = d.get("provisional_sum", {})
    if prov:
        original = money(prov.get("original", 0))
        actual = money(prov.get("actual", 0))
        if actual > original:
            print("警告: 暂列金额实际发生额(%s)大于原值(%s), 请核实!"
                  % (actual, original))
        others.append({
            "name": "暂列金额(实际发生并经确认部分)",
            "basis": "原暂列金额 %s 元, 余额 %s 元归发包人, 不计入结算"
                     % (original, round(original - actual, 2)),
            "amount": actual,
            "note": "",
        })
    o_total = 0.0
    r = 2
    for i, o in enumerate(others, 1):
        amt = money(o.get("amount", 0))
        o_total += amt
        vals = [i, o.get("name", ""), o.get("note", ""), amt, o.get("basis", "")]
        for c, v in enumerate(vals, 1):
            ws4.cell(r, c, v).border = THIN
        r += 1
    ws4.cell(r, 2, "其他项目费合计").font = Font(bold=True)
    ws4.cell(r, 2).fill = SUM_FILL
    ws4.cell(r, 4, round(o_total, 2)).font = Font(bold=True)
    ws4.cell(r, 4).fill = SUM_FILL
    for col, w in zip("ABCDE", [6, 34, 34, 14, 40]):
        ws4.column_dimensions[col].width = w

    # ============ Sheet5: 变更签证计价明细表 ============
    ws5 = wb.create_sheet("变更签证计价明细")
    head_row(ws5, ["序号", "签证/变更编号", "日期", "事项名称", "监理/发包人签认情况",
                   "报审金额(元)", "计价说明"])
    changes = d.get("changes", [])
    c_total = 0.0
    r = 2
    for i, ch in enumerate(changes, 1):
        amt = money(ch.get("amount", 0))
        c_total += amt
        vals = [i, ch.get("no", ""), ch.get("date", ""), ch.get("name", ""),
                ch.get("signed", ""), amt, ch.get("note", "")]
        for c, v in enumerate(vals, 1):
            ws5.cell(r, c, v).border = THIN
        r += 1
    ws5.cell(r, 4, "变更签证合计(已计入分部分项/其他, 此表为对照明细)").font = Font(bold=True)
    ws5.cell(r, 4).fill = WARN_FILL
    ws5.cell(r, 6, round(c_total, 2)).font = Font(bold=True)
    ws5.cell(r, 6).fill = WARN_FILL
    for col, w in zip("ABCDEFG", [6, 16, 12, 30, 22, 14, 30]):
        ws5.column_dimensions[col].width = w

    # ============ Sheet6: 价格调整(调差)计算表 ============
    ws6 = wb.create_sheet("价格调整计算表")
    head_row(ws6, ["序号", "调差项目", "调差方法", "基准价格", "现行价格",
                   "风险幅度", "调差基数", "调差金额(元)", "依据(信息价期数/文件)"])
    adj = d.get("price_adjustments", [])
    a_total = 0.0
    r = 2
    for i, a in enumerate(adj, 1):
        amt = money(a.get("amount", 0))
        a_total += amt
        vals = [i, a.get("name", ""), a.get("method", ""), a.get("base_price", ""),
                a.get("current_price", ""), a.get("risk_range", ""),
                a.get("base_amount", ""), amt, a.get("basis", "")]
        for c, v in enumerate(vals, 1):
            ws6.cell(r, c, v).border = THIN
        r += 1
    ws6.cell(r, 2, "价格调整合计").font = Font(bold=True)
    ws6.cell(r, 2).fill = SUM_FILL
    ws6.cell(r, 8, round(a_total, 2)).font = Font(bold=True)
    ws6.cell(r, 8).fill = SUM_FILL
    for col, w in zip("ABCDEFGHI", [6, 22, 18, 12, 12, 10, 14, 14, 30]):
        ws6.column_dimensions[col].width = w

    # ============ Sheet7: 甲供材料抵扣表 ============
    ws7 = wb.create_sheet("甲供材料抵扣表")
    head_row(ws7, ["序号", "材料名称", "规格型号", "单位", "甲供单价(元)",
                   "实际领用量", "超领/损耗超标量", "抵扣金额(元)", "备注"])
    supplies = d.get("owner_supplies", [])
    s_total = 0.0
    r = 2
    for i, s in enumerate(supplies, 1):
        price = money(s.get("unit_price", 0))
        qty = money(s.get("qty", 0))
        over = money(s.get("over_qty", 0))
        amt = round((qty + over) * price, 2)
        s_total += amt
        vals = [i, s.get("name", ""), s.get("spec", ""), s.get("unit", ""),
                price, qty, over, amt, s.get("note", "")]
        for c, v in enumerate(vals, 1):
            ws7.cell(r, c, v).border = THIN
        r += 1
    ws7.cell(r, 2, "甲供材料抵扣合计(全额抵扣)").font = Font(bold=True)
    ws7.cell(r, 2).fill = WARN_FILL
    ws7.cell(r, 8, round(s_total, 2)).font = Font(bold=True)
    ws7.cell(r, 8).fill = WARN_FILL
    for col, w in zip("ABCDEFGHI", [6, 22, 16, 8, 12, 12, 14, 14, 24]):
        ws7.column_dimensions[col].width = w

    # ============ Sheet8: 结算汇总与尾款计算 ============
    ws8 = wb.create_sheet("结算汇总与尾款")
    rates = d.get("rates", {})
    fee_rate = float(rates.get("fee_rate", 0) or 0)     # 规费费率(小数)
    tax_rate = float(rates.get("tax_rate", 0.09) or 0)  # 税金税率(小数)
    ret_ratio = float(rates.get("retention_ratio", 0.03) or 0)
    subtotal = round(sub_total + m_total + o_total, 2) + a_total
    # 调差若已含于分部分项则在JSON中说明, 此处独立列示求和
    fee = round(subtotal * fee_rate, 2)
    tax = round((subtotal + fee) * tax_rate, 2)
    total = round(subtotal + fee + tax, 2)

    pay = d.get("payments", {})
    paid = money(pay.get("paid_total", 0))
    prepay_left = money(pay.get("prepay_remaining", 0))
    other_ded = money(pay.get("other_deductions", 0))
    retention = round(total * ret_ratio, 2)
    if ret_ratio > 0.03:
        print("警告: 质保金比例 %.1f%% 超过3%%上限(建质〔2017〕138号), 已按上限提示!"
              % (ret_ratio * 100))
        retention = round(total * 0.03, 2)
    net_due = round(total - paid - s_total - prepay_left - other_ded - retention, 2)

    rows8 = [
        ("一、分部分项工程费(含变更调整)", sub_total, ""),
        ("二、措施项目费", m_total, ""),
        ("三、其他项目费", o_total, "暂列金额仅计实际发生部分"),
        ("四、价格调整", a_total, "超出风险幅度部分"),
        ("小计(税前部分)", round(subtotal, 2), ""),
        ("五、规费", fee, "费率 %.2f%%" % (fee_rate * 100)),
        ("六、税金", tax, "税率 %.2f%%" % (tax_rate * 100)),
        ("竣工结算总额", total, ""),
        ("减: 累计已付款(含预付款)", paid, ""),
        ("减: 甲供材料抵扣", s_total, "全额抵扣"),
        ("减: 预付款未冲抵部分", prepay_left, ""),
        ("减: 其他扣款(水电/违约金等)", other_ded, ""),
        ("减: 质量保证金", retention, "比例 %.1f%%, 缺陷责任期满返还" % (ret_ratio * 100)),
        ("本次应收结算尾款", net_due, ""),
    ]
    ws8.cell(1, 1, "竣工结算汇总与尾款计算表").font = Font(bold=True, size=14)
    r = 3
    for name, val, note in rows8:
        ws8.cell(r, 1, name).border = THIN
        cell = ws8.cell(r, 2, val)
        cell.border = THIN
        cell.number_format = "#,##0.00"
        ws8.cell(r, 3, note).border = THIN
        if name in ("竣工结算总额", "本次应收结算尾款", "小计(税前部分)"):
            ws8.cell(r, 1).font = Font(bold=True)
            cell.font = Font(bold=True)
            cell.fill = SUM_FILL
            ws8.cell(r, 3).fill = SUM_FILL
        r += 1
    ws8.column_dimensions["A"].width = 34
    ws8.column_dimensions["B"].width = 18
    ws8.column_dimensions["C"].width = 36
    return wb


def main():
    ap = argparse.ArgumentParser(description="竣工结算书生成器(施工单位报审)")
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
        d = {"project": {}, "items": [], "measures": [], "others": [],
             "provisional_sum": {}, "changes": [], "price_adjustments": [],
             "owner_supplies": [], "rates": {}, "payments": {}}
        print("未提供 --input, 生成空白模板。")

    wb = build(d)
    wb.save(args.output)
    print("已生成: %s" % args.output)


if __name__ == "__main__":
    main()
