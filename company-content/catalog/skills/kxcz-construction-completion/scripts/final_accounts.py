# -*- coding: utf-8 -*-
"""
竣工财务决算报表生成器（建设单位编制）
用法:
    python final_accounts.py --input assets/sample_final_accounts.json --output 竣工财务决算报表.xlsx
    python final_accounts.py --output 空白模板.xlsx   (生成空白模板)

JSON 输入格式参见 assets/sample_final_accounts.json。
计算逻辑(财建〔2016〕503号体系):
    建设成本 = 建安投资 + 设备投资 + 待摊投资 + 其他投资
    待摊投资共同部分按(建安+需安装设备)比例分摊计入交付使用资产
    尾工工程投资 ≤ 总概算5%, 超限预警
    02表: 资金来源合计 = 资金占用合计 (平衡校验)
    03表合计 = 02表交付使用资产; 04表分类合计 = 03表对应类别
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


def num(ws, r, c, v, bold=False, fill=None):
    cell = ws.cell(r, c, v)
    cell.border = THIN
    cell.number_format = "#,##0.00"
    if bold:
        cell.font = Font(bold=True)
    if fill:
        cell.fill = fill
    return cell


def build(d):
    wb = Workbook()
    p = d.get("project", {})

    # ============ Sheet0: 项目概况与决算封面 ============
    ws = wb.active
    ws.title = "决算封面"
    rows = [
        ("项目名称", p.get("name", "")),
        ("建设单位(编制单位)", p.get("employer", "")),
        ("建设地址", p.get("location", "")),
        ("建设性质", p.get("nature", "新建")),
        ("开工日期 / 竣工日期", "%s / %s" % (p.get("start_date", ""), p.get("finish_date", ""))),
        ("初步设计及概算批复文号", p.get("approval_no", "")),
        ("概算总投资(元)", p.get("budget_total", "")),
        ("尾工工程投资额(元)", p.get("tail_work", "")),
        ("编制人 / 总会计师 / 法定代表人", p.get("editor", "")),
        ("编制日期", p.get("date", "")),
    ]
    ws.cell(1, 1, "基本建设项目竣工财务决算报表（建设单位编制）").font = Font(bold=True, size=16)
    for i, (k, v) in enumerate(rows, start=3):
        ws.cell(i, 1, k).font = Font(bold=True)
        ws.cell(i, 2, v)
        ws.cell(i, 1).border = THIN
        ws.cell(i, 2).border = THIN
    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 44

    # ============ 数据准备: 成本归集与分摊计算 ============
    cost = d.get("costs", {})
    # 各单项工程/资产的直接成本(建安+需安装设备)
    assets_in = d.get("assets", [])
    jian_an = money(cost.get("jian_an", 0))
    equipment = money(cost.get("equipment", 0))
    defer = money(cost.get("deferred", 0))        # 待摊投资
    other_inv = money(cost.get("other_inv", 0))   # 其他投资
    writeoff = money(cost.get("writeoff", 0))     # 待核销基建支出
    transfer = money(cost.get("transfer_out", 0)) # 转出投资

    # 待摊投资: 能直接归属的与共同受益的分开
    defer_direct = money(cost.get("deferred_direct", 0))
    defer_common = round(defer - defer_direct, 2)
    direct_detail = cost.get("deferred_direct_detail", [])  # [{asset, amount}]

    total_construction = round(jian_an + equipment + defer + other_inv, 2)

    # 分摊计算: 共同部分按(建安+需安装设备)比例
    alloc_result = []
    base_sum = sum(money(a.get("jian_an", 0)) + money(a.get("equip_install", 0))
                   for a in assets_in)
    if base_sum > 0 and defer_common > 0:
        alloc_rate = defer_common / base_sum
    else:
        alloc_rate = 0.0
    for a in assets_in:
        ja = money(a.get("jian_an", 0))
        eq = money(a.get("equip_install", 0))
        other_eq = money(a.get("equip_no_install", 0))
        oth = money(a.get("other", 0))
        direct = money(a.get("deferred_direct", 0))
        common_share = round((ja + eq) * alloc_rate, 2)
        total_val = round(ja + eq + other_eq + oth + direct + common_share, 2)
        alloc_result.append({
            "name": a.get("name", ""), "jian_an": ja, "equip_install": eq,
            "equip_no_install": other_eq, "other": oth, "direct_deferred": direct,
            "common_share": common_share, "total": total_val,
        })

    # ============ Sheet1: 建竣决01表 基本建设项目概况表 ============
    ws1 = wb.create_sheet("01表-项目概况表")
    ws1.cell(1, 1, "基本建设项目概况表（建竣决01表）").font = Font(bold=True, size=14)
    r = 3
    head_row(ws1, ["项目", "概算数(元)", "实际数(元)", "差异(元)", "说明"],
             row=r)
    r += 1
    budget = d.get("budget", {})
    pairs = [
        ("建筑安装工程投资", budget.get("jian_an"), jian_an),
        ("设备投资", budget.get("equipment"), equipment),
        ("待摊投资", budget.get("deferred"), defer),
        ("其他投资", budget.get("other_inv"), other_inv),
    ]
    b_total = money(budget.get("jian_an", 0)) + money(budget.get("equipment", 0)) \
        + money(budget.get("deferred", 0)) + money(budget.get("other_inv", 0))
    for name, bv, av in pairs:
        bvv = money(bv)
        diff = round(av - bvv, 2)
        ws1.cell(r, 1, name).border = THIN
        num(ws1, r, 2, bvv)
        num(ws1, r, 3, av)
        num(ws1, r, 4, diff, fill=WARN_FILL if diff > 0 else None)
        note = "超概算" if diff > 0 else ("结余" if diff < 0 else "")
        ws1.cell(r, 5, note).border = THIN
        r += 1
    ws1.cell(r, 1, "建设成本合计").font = Font(bold=True)
    ws1.cell(r, 1).fill = SUM_FILL
    num(ws1, r, 2, b_total, bold=True, fill=SUM_FILL)
    num(ws1, r, 3, total_construction, bold=True, fill=SUM_FILL)
    num(ws1, r, 4, round(total_construction - b_total, 2), bold=True, fill=SUM_FILL)
    ws1.cell(r, 5, "").border = THIN
    r += 2

    # 尾工工程校验 (≤ 总概算5%)
    budget_total = money(p.get("budget_total", b_total))
    tail_work = money(p.get("tail_work", 0))
    ws1.cell(r, 1, "尾工工程投资").font = Font(bold=True)
    num(ws1, r, 3, tail_work)
    tail_limit = round(budget_total * 0.05, 2)
    tail_note = "占概算 %.2f%%" % (tail_work / budget_total * 100) if budget_total else "-"
    if budget_total and tail_work > tail_limit:
        tail_note += " — 超过总概算5%%上限(%.2f元), 不具备编报条件!" % tail_limit
        print("警告: 尾工工程 %.2f 元超过总概算5%%上限 %.2f 元, 决算将被退回!" % (tail_work, tail_limit))
        ws1.cell(r, 5, tail_note).fill = WARN_FILL
    else:
        ws1.cell(r, 5, tail_note)
    ws1.cell(r, 5).border = THIN
    r += 1
    ws1.cell(r, 1, "待核销基建支出").border = THIN
    num(ws1, r, 3, writeoff)
    ws1.cell(r, 5, "报经批准后核销, 不计入交付使用资产").border = THIN
    r += 1
    ws1.cell(r, 1, "转出投资").border = THIN
    num(ws1, r, 3, transfer)
    ws1.cell(r, 5, "产权不归属本单位的配套投资").border = THIN
    for col, w in zip("ABCDE", [26, 18, 18, 18, 40]):
        ws1.column_dimensions[col].width = w

    # ============ Sheet2: 建竣决02表 竣工财务决算表 ============
    ws2 = wb.create_sheet("02表-竣工财务决算表")
    ws2.cell(1, 1, "基本建设项目竣工财务决算表（建竣决02表）").font = Font(bold=True, size=14)
    r = 3
    head_row(ws2, ["资金来源", "金额(元)", "资金占用", "金额(元)"], row=r)
    r += 1
    src = d.get("sources", [])
    # 资金占用: 交付使用资产 + 待核销 + 转出 + 尾工(在建) + 结余资金 + 应收
    assets_total = round(sum(x["total"] for x in alloc_result), 2)
    occupy = [
        ("交付使用资产", assets_total),
        ("待核销基建支出", writeoff),
        ("转出投资", transfer),
        ("在建工程(尾工)", tail_work),
    ]
    occupy += [(o.get("name", ""), money(o.get("amount", 0))) for o in d.get("occupies", [])]
    occupy_total = round(sum(v for _, v in occupy), 2)
    src_total = round(sum(money(s.get("amount", 0)) for s in src), 2)

    max_len = max(len(src), len(occupy))
    for i in range(max_len):
        if i < len(src):
            s = src[i]
            ws2.cell(r, 1, s.get("name", "")).border = THIN
            num(ws2, r, 2, money(s.get("amount", 0)))
        if i < len(occupy):
            o = occupy[i]
            ws2.cell(r, 3, o[0]).border = THIN
            num(ws2, r, 4, o[1])
        r += 1
    ws2.cell(r, 1, "资金来源合计").font = Font(bold=True)
    ws2.cell(r, 1).fill = SUM_FILL
    num(ws2, r, 2, src_total, bold=True, fill=SUM_FILL)
    ws2.cell(r, 3, "资金占用合计").font = Font(bold=True)
    ws2.cell(r, 3).fill = SUM_FILL
    num(ws2, r, 4, occupy_total, bold=True, fill=SUM_FILL)
    r += 2
    ws2.cell(r, 1, "平衡校验(来源-占用)").font = Font(bold=True)
    gap = round(src_total - occupy_total, 2)
    cell = num(ws2, r, 2, gap, bold=True)
    if abs(gap) > 0.01:
        cell.fill = WARN_FILL
        print("警告: 02表不平衡! 资金来源合计 %.2f ≠ 资金占用合计 %.2f, 差额 %.2f"
              % (src_total, occupy_total, gap))
    else:
        cell.fill = SUM_FILL
        print("校验通过: 02表资金来源 = 资金占用 (%.2f)" % src_total)
    for col, w in zip("ABCD", [30, 18, 30, 18]):
        ws2.column_dimensions[col].width = w

    # ============ Sheet3: 建竣决03表 交付使用资产总表 ============
    ws3 = wb.create_sheet("03表-交付使用资产总表")
    ws3.cell(1, 1, "基本建设项目交付使用资产总表（建竣决03表）").font = Font(bold=True, size=14)
    r = 3
    head_row(ws3, ["资产类别", "价值(元)", "与02表勾稽", "与04表勾稽"], row=r)
    r += 1
    cat_map = d.get("asset_categories", {})
    grand = 0.0
    for cat, amt in cat_map.items():
        v = money(amt)
        grand += v
        ws3.cell(r, 1, cat).border = THIN
        num(ws3, r, 2, v)
        ws3.cell(r, 3, "见02表交付使用资产").border = THIN
        ws3.cell(r, 4, "见04表分类合计").border = THIN
        r += 1
    ws3.cell(r, 1, "交付使用资产合计").font = Font(bold=True)
    ws3.cell(r, 1).fill = SUM_FILL
    num(ws3, r, 2, round(grand, 2), bold=True, fill=SUM_FILL)
    r += 2
    ws3.cell(r, 1, "勾稽校验: 03表合计 vs 02表交付使用资产").font = Font(bold=True)
    cell = num(ws3, r, 2, round(grand - assets_total, 2), bold=True)
    if abs(grand - assets_total) > 0.01:
        cell.fill = WARN_FILL
        print("警告: 03表合计 %.2f 与02表交付使用资产 %.2f 不一致, 差额 %.2f"
              % (grand, assets_total, grand - assets_total))
    else:
        cell.fill = SUM_FILL
        print("校验通过: 03表合计 = 02表交付使用资产 (%.2f)" % grand)
    for col, w in zip("ABCD", [26, 18, 24, 24]):
        ws3.column_dimensions[col].width = w

    # ============ Sheet4: 建竣决04表 交付使用资产明细表 ============
    ws4 = wb.create_sheet("04表-交付使用资产明细表")
    ws4.cell(1, 1, "基本建设项目交付使用资产明细表（建竣决04表）").font = Font(bold=True, size=14)
    r = 3
    head_row(ws4, ["序号", "资产名称", "规格型号", "单位", "数量",
                   "建安投资", "设备投资", "其他投资", "直接待摊", "分摊待摊",
                   "资产价值(元)", "移交使用单位"], row=r)
    r += 1
    detail4 = d.get("asset_details", alloc_result)
    sum_by_cat = {}
    d4_total = 0.0
    for i, a in enumerate(detail4, 1):
        if "total" in a:  # 来自分摊计算结果
            name = a.get("name", "")
            ja, eq, oth = a["jian_an"], a["equip_install"] + a["equip_no_install"], a["other"]
            dd, cs, tv = a["direct_deferred"], a["common_share"], a["total"]
        else:             # 用户提供的明细
            name = a.get("name", "")
            ja = money(a.get("jian_an", 0))
            eq = money(a.get("equipment", 0))
            oth = money(a.get("other", 0))
            dd = money(a.get("direct_deferred", 0))
            cs = money(a.get("common_share", 0))
            tv = money(a.get("value", round(ja + eq + oth + dd + cs, 2)))
        d4_total += tv
        cat = a.get("category", "")
        if cat:
            sum_by_cat[cat] = round(sum_by_cat.get(cat, 0) + tv, 2)
        vals = [i, name, a.get("spec", ""), a.get("unit", ""), a.get("qty", ""),
                ja, eq, oth, dd, cs, tv, a.get("to_unit", "")]
        for c, v in enumerate(vals, 1):
            cell = ws4.cell(r, c, v)
            cell.border = THIN
            if c in (6, 7, 8, 9, 10, 11):
                cell.number_format = "#,##0.00"
        r += 1
    ws4.cell(r, 2, "合计").font = Font(bold=True)
    ws4.cell(r, 2).fill = SUM_FILL
    num(ws4, r, 11, round(d4_total, 2), bold=True, fill=SUM_FILL)
    r += 2
    if sum_by_cat:
        ws4.cell(r, 2, "分类合计(与03表勾稽)").font = Font(bold=True)
        r += 1
        for cat, v in sum_by_cat.items():
            ws4.cell(r, 2, cat).border = THIN
            num(ws4, r, 11, v)
            r += 1
    for col, w in zip("ABCDEFGHIJKL", [6, 26, 16, 8, 8, 13, 13, 13, 13, 13, 16, 18]):
        ws4.column_dimensions[col].width = w

    # ============ Sheet5: 待摊投资分摊计算表 ============
    ws5 = wb.create_sheet("待摊投资分摊计算")
    ws5.cell(1, 1, "待摊投资分摊计算表").font = Font(bold=True, size=14)
    r = 3
    rows5 = [
        ("待摊投资总额", defer, ""),
        ("其中: 直接归属部分", defer_direct, "能确定受益对象的直接计入"),
        ("其中: 共同受益部分", defer_common, "按(建安+需安装设备)比例分摊"),
        ("分摊基数合计(建安+需安装设备)", base_sum, "各单项工程合计"),
        ("分摊率", "%.4f%%" % (alloc_rate * 100) if base_sum else "-",
         "共同受益部分 ÷ 分摊基数合计"),
    ]
    for k, v, note in rows5:
        ws5.cell(r, 1, k).font = Font(bold=True)
        ws5.cell(r, 1).border = THIN
        cell = ws5.cell(r, 2, v)
        cell.border = THIN
        if isinstance(v, (int, float)):
            cell.number_format = "#,##0.00"
        ws5.cell(r, 3, note).border = THIN
        r += 1
    r += 1
    head_row(ws5, ["受益资产/单项工程", "建安投资", "需安装设备投资",
                   "直接待摊", "分摊待摊(共同)", "合计分摊待摊"], row=r)
    r += 1
    for a in alloc_result:
        ws5.cell(r, 1, a["name"]).border = THIN
        num(ws5, r, 2, a["jian_an"])
        num(ws5, r, 3, a["equip_install"])
        num(ws5, r, 4, a["direct_deferred"])
        num(ws5, r, 5, a["common_share"])
        num(ws5, r, 6, round(a["direct_deferred"] + a["common_share"], 2), bold=True)
        r += 1
    if direct_detail:
        r += 1
        ws5.cell(r, 1, "直接归属明细:").font = Font(bold=True)
        r += 1
        for x in direct_detail:
            ws5.cell(r, 1, x.get("asset", "")).border = THIN
            num(ws5, r, 6, money(x.get("amount", 0)))
            ws5.cell(r, 2, x.get("item", "")).border = THIN
            r += 1
    for col, w in zip("ABCDEF", [30, 16, 18, 14, 18, 18]):
        ws5.column_dimensions[col].width = w

    return wb


def main():
    ap = argparse.ArgumentParser(description="竣工财务决算报表生成器(建设单位编制)")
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
        d = {"project": {}, "costs": {}, "budget": {}, "sources": [],
             "occupies": [], "assets": [], "asset_categories": {},
             "asset_details": []}
        print("未提供 --input, 生成空白模板。")

    wb = build(d)
    wb.save(args.output)
    print("已生成: %s" % args.output)


if __name__ == "__main__":
    main()
