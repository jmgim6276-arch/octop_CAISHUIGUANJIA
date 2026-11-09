#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""施工图预算校核与偏差分析（yusuan_check.py）

用途: 施工图预算 ±5% 误差控制的三算对比与双算互校自动化。

模式一(明细对比): 两个预算/概算明细表逐项对比, 输出偏差贡献分解与超差预警
    python yusuan_check.py --base 概算.xlsx --compare 施工图预算.xlsx [--tolerance 0.05] [-o 校核报告.xlsx]

模式二(总价快判): 只有两个总价时快速判定偏差是否超限
    python yusuan_check.py --base-total 36200000 --compare-total 37900000 [--tolerance 0.05]

模式三(单文件核对): 只有一个文件时, 输出分部分项汇总供人工三算对比
    python yusuan_check.py --compare 施工图预算.xlsx [-o 校核报告.xlsx]

明细表列(顺序不限, 名称包含关键词即可, 与 boq_summary.py 同规范):
    必需: 项目编码/项目名称/单位/工程量/综合单价
    可选: 费用类别(分部分项/措施/其他)、项目特征

输出:
    命令行: 总量偏差率与是否超 ±tolerance 判定、偏差贡献前5项
    Excel(启用 -o): 「汇总结论」+「对比明细」+「超差清单」三张表
"""
import argparse
import csv
import sys
from pathlib import Path

try:
    import openpyxl
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
except ImportError:
    openpyxl = None

COL_MAP = {
    "编码": ["编码", "项目编码", "清单编码", "定额编号"],
    "名称": ["名称", "项目名称", "清单名称"],
    "单位": ["单位", "计量单位"],
    "工程量": ["工程量", "数量"],
    "单价": ["综合单价", "单价"],
    "类别": ["费用类别", "类别"],
    "特征": ["特征", "项目特征"],
}

RED = "FFFFE4E4"   # 偏高(超上限)浅红
GREEN = "FFE4F2E4"  # 偏低(超下限)浅绿
YELLOW = "FFFFF4CC"  # 提示


def match_col(header):
    for key, names in COL_MAP.items():
        for n in names:
            if n and n in str(header):
                return key
    return None


def load_rows(path: Path):
    rows, headers = [], None
    if path.suffix.lower() == ".csv":
        with open(path, "r", encoding="utf-8-sig") as f:
            reader = csv.reader(f)
            headers = next(reader)
            for r in reader:
                if any(str(x).strip() for x in r):
                    rows.append(r)
    else:
        if openpyxl is None:
            sys.exit("缺少 openpyxl, 请先安装: pip install openpyxl")
        wb = openpyxl.load_workbook(path, data_only=True)
        ws = wb.active
        for i, r in enumerate(ws.iter_rows(values_only=True)):
            if i == 0:
                headers = list(r)
                continue
            if any(str(x).strip() for x in r if x is not None):
                rows.append(["" if x is None else x for x in r])
    if not headers:
        sys.exit(f"文件 {path} 为空")
    keys = [match_col(h) for h in headers]
    items = []
    for r in rows:
        d = {}
        for k, v in zip(keys, r):
            if k and k not in d:
                d[k] = v
        if not d.get("编码") and not d.get("名称"):
            continue
        try:
            qty = float(str(d.get("工程量", 0)).replace(",", "") or 0)
            price = float(str(d.get("单价", 0)).replace(",", "") or 0)
        except (TypeError, ValueError):
            qty, price = 0.0, 0.0
        if qty == 0 and price == 0:
            continue  # 跳过空行/合计行
        items.append({
            "编码": str(d.get("编码", "")).strip(),
            "名称": str(d.get("名称", "")).strip(),
            "单位": str(d.get("单位", "")).strip(),
            "工程量": qty,
            "单价": price,
            "合价": round(qty * price, 2),
            "类别": str(d.get("类别", "分部分项")).strip() or "分部分项",
        })
    if not items:
        sys.exit(f"文件 {path} 中未识别到有效数据行(需含工程量与综合单价列)")
    return items


def item_key(it):
    return it["编码"] or it["名称"]


def compare_items(base_items, cmp_items, tol):
    base_map = {item_key(i): i for i in base_items}
    cmp_map = {item_key(i): i for i in cmp_items}
    base_total = sum(i["合价"] for i in base_items)
    cmp_total = sum(i["合价"] for i in cmp_items)
    rows = []
    only_base, only_cmp = [], []
    for k, b in base_map.items():
        c = cmp_map.get(k)
        if c is None:
            only_base.append(b)
            continue
        diff = c["合价"] - b["合价"]
        rate = diff / b["合价"] if b["合价"] else 0.0
        contrib = diff / base_total if base_total else 0.0
        qty_diff = c["工程量"] - b["工程量"]
        qty_rate = qty_diff / b["工程量"] if b["工程量"] else 0.0
        price_diff = c["单价"] - b["单价"]
        rows.append({
            "编码": b["编码"], "名称": b["名称"], "类别": b["类别"], "单位": b["单位"],
            "基准量": b["工程量"], "对比量": c["工程量"], "量偏差率": qty_rate,
            "基准价": b["单价"], "对比价": c["单价"],
            "基准合价": b["合价"], "对比合价": c["合价"],
            "偏差额": diff, "偏差率": rate, "偏差贡献": contrib,
            "主因": diagnose(qty_diff, qty_rate, price_diff, rate),
            "状态": status_of(rate, contrib, tol),
        })
    for k, c in cmp_map.items():
        if k not in base_map:
            only_cmp.append(c)
    total_diff = cmp_total - base_total
    total_rate = total_diff / base_total if base_total else 0.0
    return rows, only_base, only_cmp, base_total, cmp_total, total_diff, total_rate


def diagnose(qty_diff, qty_rate, price_diff, rate):
    if abs(qty_rate) >= 0.02 and abs(price_diff) < 1e-9:
        return "量差"
    if abs(qty_rate) < 1e-9 and price_diff:
        return "价差"
    if abs(qty_rate) >= 0.02 and price_diff:
        return "量价混合"
    return "—"


def status_of(rate, contrib, tol):
    if abs(rate) <= 0.005 and abs(contrib) < 0.002:
        return "一致"
    if abs(rate) > max(tol, 0.10) or abs(contrib) > tol / 2:
        return "超差预警"
    if abs(rate) > 0.02 or abs(contrib) > 0.01:
        return "关注"
    return "一致"


def build_report(path, rows, only_base, only_cmp, base_total, cmp_total,
                 total_diff, total_rate, tol, base_name, cmp_name):
    wb = openpyxl.Workbook()
    thin = Side(style="thin", color="BBBBBB")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    money = "#,##0.00"
    pct = "0.00%"

    # 表1 汇总结论
    ws = wb.active
    ws.title = "汇总结论"
    ws.append(["施工图预算校核报告（±{:.0%} 误差控制）".format(tol)])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([])
    ws.append(["基准文件", base_name])
    ws.append(["对比文件", cmp_name])
    ws.append(["项目", "基准（元）", "对比（元）", "偏差额（元）", "偏差率", "判定"])
    r = ws.max_row
    verdict = "✅ 合格（≤±{:.0%}）".format(tol) if abs(total_rate) <= tol else "❌ 超差（>±{:.0%}）".format(tol)
    ws.append(["总量", base_total, cmp_total, total_diff, total_rate, verdict])
    for c in range(2, 6):
        ws.cell(row=r + 1, column=c).border = border
    ws.cell(row=r + 1, column=2).number_format = money
    ws.cell(row=r + 1, column=3).number_format = money
    ws.cell(row=r + 1, column=4).number_format = money
    ws.cell(row=r + 1, column=5).number_format = pct
    if abs(total_rate) > tol:
        ws.cell(row=r + 1, column=6).fill = PatternFill("solid", fgColor=RED)
    else:
        ws.cell(row=r + 1, column=6).fill = PatternFill("solid", fgColor=GREEN)
    ws.append([])
    ws.append(["分项容差判定（误差预算: 量差±2% 价差±1.5% 费差±0.5% 漏项±1%）"])
    ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
    qty_lead = [x for x in rows if x["主因"] in ("量差", "量价混合")]
    price_lead = [x for x in rows if x["主因"] in ("价差", "量价混合")]
    qty_sum = sum(abs(x["偏差额"]) for x in qty_lead)
    price_sum = sum(abs(x["偏差额"]) for x in price_lead)
    missed_sum = sum(c["合价"] for c in only_cmp)
    extra_sum = sum(b["合价"] for b in only_base)
    for label, val, lim in [
        ("量差主导项合计（绝对值）", qty_sum, 0.02 * base_total),
        ("价差主导项合计（绝对值）", price_sum, 0.015 * base_total),
        ("对比文件新增项合计（疑漏项）", missed_sum, 0.01 * base_total),
        ("仅基准文件有项合计（疑重项/核减）", extra_sum, 0.01 * base_total),
    ]:
        ws.append([label, val, "容差参考 ≤{:.0f}元".format(lim),
                   "超容差" if val > lim else "正常"])
        ws.cell(row=ws.max_row, column=2).number_format = money
    ws.append([])
    ws.append(["处置建议"])
    ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
    tips = []
    if abs(total_rate) > tol:
        tips.append("总量超差：按偏差贡献降序排查前5项（见对比明细），量差主导回双算互校，价差主导核信息价期数。")
    if only_cmp:
        tips.append("对比文件存在{}个新增项（基准无）：逐项确认是漏项补计还是口径差异。".format(len(only_cmp)))
    if only_base:
        tips.append("基准文件有{}个项在对比文件缺失：确认是重项核减还是漏项。".format(len(only_base)))
    if not tips:
        tips.append("各项偏差均在容差内，可出具预算书（建议再跑指标校验 cost_indicator.py）。")
    for t in tips:
        ws.append([t])
    for w, col in zip([38, 16, 16, 16, 12, 22], "ABCDEF"):
        ws.column_dimensions[col].width = w

    # 表2 对比明细(按偏差贡献降序)
    ws2 = wb.create_sheet("对比明细")
    headers = ["项目编码", "项目名称", "费用类别", "单位", "基准工程量", "对比工程量",
               "量偏差率", "基准单价", "对比单价", "基准合价", "对比合价",
               "偏差额", "偏差率", "偏差贡献", "偏差主因", "状态"]
    ws2.append(headers)
    for c in range(1, len(headers) + 1):
        ws2.cell(row=1, column=c).font = Font(bold=True)
        ws2.cell(row=1, column=c).fill = PatternFill("solid", fgColor="DDEBF7")
        ws2.cell(row=1, column=c).border = border
    for x in sorted(rows, key=lambda i: -abs(i["偏差贡献"])):
        ws2.append([x["编码"], x["名称"], x["类别"], x["单位"], x["基准量"], x["对比量"],
                    x["量偏差率"], x["基准价"], x["对比价"], x["基准合价"], x["对比合价"],
                    x["偏差额"], x["偏差率"], x["偏差贡献"], x["主因"], x["状态"]])
        r = ws2.max_row
        for col, fmt in [(5, "0.00"), (6, "0.00"), (7, pct), (8, money), (9, money),
                         (10, money), (11, money), (12, money), (13, pct), (14, "0.000%")]:
            ws2.cell(row=r, column=col).number_format = fmt
        for col in range(1, len(headers) + 1):
            ws2.cell(row=r, column=col).border = border
        if x["状态"] == "超差预警":
            fill = RED if x["偏差额"] > 0 else GREEN
            for col in range(1, len(headers) + 1):
                ws2.cell(row=r, column=col).fill = PatternFill("solid", fgColor=fill)
        elif x["状态"] == "关注":
            for col in range(1, len(headers) + 1):
                ws2.cell(row=r, column=col).fill = PatternFill("solid", fgColor=YELLOW)
    for col, w in zip("ABCDEFGHIJKLMNOP", [14, 30, 10, 8, 11, 11, 10, 11, 11, 13, 13, 13, 10, 10, 10, 11]):
        ws2.column_dimensions[col].width = w
    ws2.freeze_panes = "A2"

    # 表3 超差清单
    ws3 = wb.create_sheet("超差清单")
    ws3.append(["序号", "项目编码", "项目名称", "偏差额", "偏差率", "偏差贡献", "主因", "建议排查方向"])
    for c in range(1, 9):
        ws3.cell(row=1, column=c).font = Font(bold=True)
        ws3.cell(row=1, column=c).fill = PatternFill("solid", fgColor="FCE4D6")
    advice = {
        "量差": "回双算互校，重点查搭接锚固、扣洞规则、放坡系数",
        "价差": "核对信息价期数、暂估价取值，重大材料重新询价",
        "量价混合": "量价分别复核，先量后价",
        "—": "核对计算式与费率",
    }
    n = 0
    for x in sorted(rows, key=lambda i: -abs(i["偏差贡献"])):
        if x["状态"] == "超差预警":
            n += 1
            ws3.append([n, x["编码"], x["名称"], x["偏差额"], x["偏差率"], x["偏差贡献"],
                        x["主因"], advice.get(x["主因"], "核对计算式")])
            ws3.cell(row=ws3.max_row, column=4).number_format = money
            ws3.cell(row=ws3.max_row, column=5).number_format = pct
            ws3.cell(row=ws3.max_row, column=6).number_format = "0.000%"
    for x in only_cmp:
        n += 1
        ws3.append([n, x["编码"], x["名称"], x["合价"], "基准无此项", x["合价"] / base_total if base_total else 0,
                    "漏项/新增", "确认是编制漏项补计还是口径差异，补入依据留痕"])
        ws3.cell(row=ws3.max_row, column=4).number_format = money
        ws3.cell(row=ws3.max_row, column=6).number_format = "0.000%"
    for x in only_base:
        n += 1
        ws3.append([n, x["编码"], x["名称"], -x["合价"], "对比文件缺失", -x["合价"] / base_total if base_total else 0,
                    "重项/核减", "确认是重项核减还是对比文件漏列"])
        ws3.cell(row=ws3.max_row, column=4).number_format = money
        ws3.cell(row=ws3.max_row, column=6).number_format = "0.000%"
    if n == 0:
        ws3.append(["—", "无超差项", "—", "—", "—", "—", "—", "—"])
    for col, w in zip("ABCDEFGH", [6, 14, 30, 14, 12, 10, 10, 44]):
        ws3.column_dimensions[col].width = w
    wb.save(path)


def main():
    ap = argparse.ArgumentParser(description="施工图预算校核与偏差分析（±5%误差控制）")
    ap.add_argument("--base", help="基准明细文件(xlsx/csv): 概算/初算版/上报版")
    ap.add_argument("--compare", help="对比明细文件(xlsx/csv): 施工图预算/复算版")
    ap.add_argument("--base-total", type=float, help="模式二: 基准总价(元)")
    ap.add_argument("--compare-total", type=float, help="模式二: 对比总价(元)")
    ap.add_argument("--tolerance", type=float, default=0.05, help="总量容差, 默认0.05即±5%%")
    ap.add_argument("-o", "--output", help="可选输出xlsx校核报告")
    args = ap.parse_args()
    tol = args.tolerance

    # 模式二: 总价快判
    if args.base_total is not None and args.compare_total is not None:
        diff = args.compare_total - args.base_total
        rate = diff / args.base_total if args.base_total else 0
        print("=" * 56)
        print("总价快判（容差 ±{:.0%}）".format(tol))
        print("  基准总价: {:>18,.2f} 元".format(args.base_total))
        print("  对比总价: {:>18,.2f} 元".format(args.compare_total))
        print("  偏差额:   {:>18,.2f} 元".format(diff))
        print("  偏差率:   {:>18.2%}".format(rate))
        if abs(rate) <= tol:
            print("  判定: ✅ 合格, 偏差在 ±{:.0%} 以内".format(tol))
        else:
            print("  判定: ❌ 超差, 超出 ±{:.0%}, 需按量差/价差/费差/漏项四查分解".format(tol))
        print("=" * 56)
        return

    # 模式三: 单文件汇总
    if args.compare and not args.base:
        items = load_rows(Path(args.compare))
        total = sum(i["合价"] for i in items)
        by_cat = {}
        for i in items:
            by_cat[i["类别"]] = by_cat.get(i["类别"], 0) + i["合价"]
        print("单文件分项汇总: {}".format(args.compare))
        for cat, v in sorted(by_cat.items(), key=lambda x: -x[1]):
            print("  {:<6} {:>18,.2f} 元  ({:.1%})".format(cat, v, v / total if total else 0))
        print("  合计    {:>18,.2f} 元".format(total))
        print("提示: 提供 --base 明细文件可执行逐项三算对比。")
        return

    if not (args.base and args.compare):
        ap.error("需提供 --base 与 --compare 明细文件, 或 --base-total 与 --compare-total 总价")

    base_items = load_rows(Path(args.base))
    cmp_items = load_rows(Path(args.compare))
    res = compare_items(base_items, cmp_items, tol)
    rows, only_base, only_cmp, base_total, cmp_total, total_diff, total_rate = res

    print("=" * 64)
    print("施工图预算校核（容差 ±{:.0%}）".format(tol))
    print("  基准[{}]: {:>16,.2f} 元（{}项）".format(Path(args.base).name, base_total, len(base_items)))
    print("  对比[{}]: {:>16,.2f} 元（{}项）".format(Path(args.compare).name, cmp_total, len(cmp_items)))
    print("  偏差额: {:>24,.2f} 元".format(total_diff))
    print("  偏差率: {:>24.2%}".format(total_rate))
    if abs(total_rate) <= tol:
        print("  判定: ✅ 合格（总量偏差 ≤±{:.0%}）".format(tol))
    else:
        print("  判定: ❌ 超差（总量偏差 >±{:.0%}），按偏差贡献降序排查".format(tol))
    print("-" * 64)
    print("  偏差贡献前5项:")
    for x in sorted(rows, key=lambda i: -abs(i["偏差贡献"]))[:5]:
        print("    {:<28} 偏差{:>14,.0f}元  贡献{:+.2%}  {}".format(
            x["名称"][:28], x["偏差额"], x["偏差贡献"], x["主因"]))
    if only_cmp:
        print("  对比文件新增 {} 项（疑基准漏项）, 合计 {:,.2f} 元".format(
            len(only_cmp), sum(c["合价"] for c in only_cmp)))
    if only_base:
        print("  仅基准有 {} 项（疑重项/对比漏列）, 合计 {:,.2f} 元".format(
            len(only_base), sum(b["合价"] for b in only_base)))
    print("=" * 64)

    if args.output:
        if openpyxl is None:
            sys.exit("缺少 openpyxl, 请先安装: pip install openpyxl")
        build_report(args.output, rows, only_base, only_cmp, base_total,
                     cmp_total, total_diff, total_rate, tol,
                     Path(args.base).name, Path(args.compare).name)
        print("已生成校核报告: {}".format(args.output))


if __name__ == "__main__":
    main()
