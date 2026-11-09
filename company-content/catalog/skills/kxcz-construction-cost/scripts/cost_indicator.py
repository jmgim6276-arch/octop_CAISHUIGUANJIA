#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""造价指标计算与合理性预警（cost_indicator.py）

用法:
    python cost_indicator.py --total 36000000 --area 25000 --rebar 1250 --concrete 9800 \
        --type 框架剪力墙住宅 [--basement-area 5000] [-o 指标分析.xlsx]

指标含义(分母均为建筑面积, 地下室是否计入按当地口径, 用 --area 传入口径统一后的面积):
    单方造价 = 含税总造价 / 建筑面积 (元/㎡)
    含钢量   = 钢筋总量(t)×1000 / 建筑面积 (kg/㎡)
    砼含量   = 混凝土总量(m³) / 建筑面积 (m³/㎡)

内置经验区间(与 references/zhibiao-ku.md 一致), 超出区间即给出偏高/偏低预警与排查建议。
可选 -o 输出 Excel 指标分析表。
"""
import argparse
import sys

try:
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Border, Side
except ImportError:
    openpyxl = None  # 允许无 openpyxl 时仅命令行输出

RANGES = {
    "砖混住宅": {"steel": (20, 35), "conc": (0.20, 0.30), "cost": (1200, 1800)},
    "框架多层": {"steel": (35, 55), "conc": (0.30, 0.40), "cost": (1500, 2200)},
    "框架剪力墙住宅": {"steel": (45, 70), "conc": (0.35, 0.45), "cost": (1700, 2500)},
    "剪力墙高层住宅": {"steel": (50, 80), "conc": (0.38, 0.50), "cost": (1700, 2500)},
    "框架核心筒": {"steel": (80, 130), "conc": (0.45, 0.60), "cost": (2200, 3800)},
    "地下室": {"steel": (110, 160), "conc": (0.80, 1.00), "cost": (2600, 3800)},
    "钢结构厂房": {"steel": (25, 45), "conc": (0.05, 0.15), "cost": (900, 1400)},
}
DEFAULT = {"steel": None, "conc": None, "cost": None}


def judge(value, rng):
    if rng is None or value is None:
        return ("—", "无对应区间，仅列示数值")
    lo, hi = rng
    if value < lo:
        pct = (lo - value) / lo
        return ("偏低", f"低于区间下限 {pct:.1%}，检查是否漏项、口径不一致或设计优化")
    if value > hi:
        pct = (value - hi) / hi
        return ("偏高", f"超出区间上限 {pct:.1%}，排查结构取值、工程量计算、定额套用或指标时效")
    return ("正常", f"处于经验区间 [{lo}, {hi}]")


def main():
    ap = argparse.ArgumentParser(description="造价指标计算与合理性预警")
    ap.add_argument("--total", type=float, required=True, help="含税总造价(元)")
    ap.add_argument("--area", type=float, required=True, help="建筑面积(㎡)")
    ap.add_argument("--rebar", type=float, default=None, help="钢筋总量(t)")
    ap.add_argument("--concrete", type=float, default=None, help="混凝土总量(m³)")
    ap.add_argument("--type", dest="btype", default="框架剪力墙住宅",
                    help=f"结构类型: {'/'.join(RANGES)}")
    ap.add_argument("-o", "--output", help="可选输出 xlsx 路径")
    args = ap.parse_args()
    if args.area <= 0:
        sys.exit("建筑面积必须大于 0")
    rng = RANGES.get(args.btype, DEFAULT)

    unit_cost = args.total / args.area
    rebar_idx = args.rebar * 1000 / args.area if args.rebar else None
    conc_idx = args.concrete / args.area if args.concrete else None

    rows = [
        ("单方造价(元/㎡)", unit_cost, "cost"),
        ("含钢量(kg/㎡)", rebar_idx, "steel"),
        ("砼含量(m³/㎡)", conc_idx, "conc"),
    ]
    print(f"工程类型: {args.btype}  建筑面积: {args.area:,.0f}㎡  "
          f"含税总造价: {args.total:,.2f}元")
    results = []
    for name, val, key in rows:
        if val is None:
            print(f"  {name}: 未输入，跳过")
            results.append((name, None, "—", "未输入"))
            continue
        status, msg = judge(val, rng.get(key))
        print(f"  {name}: {val:,.2f}  [{status}] {msg}")
        results.append((name, val, status, msg))

    if args.output and openpyxl:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "指标分析"
        thin = Border(left=Side(style="thin"), right=Side(style="thin"),
                      top=Side(style="thin"), bottom=Side(style="thin"))
        head = PatternFill("solid", fgColor="DDEBF7")
        ws.append(["指标", "数值", "判定", "说明"])
        for c in ws[1]:
            c.font, c.fill, c.border = Font(bold=True), head, thin
        warn = PatternFill("solid", fgColor="FCE4D6")
        for name, val, status, msg in results:
            ws.append([name, val if val is not None else "—", status, msg])
            for c in ws[ws.max_row]:
                c.border = thin
            if status in ("偏高", "偏低"):
                ws.cell(ws.max_row, 3).fill = warn
                ws.cell(ws.max_row, 3).font = Font(bold=True, color="C00000")
        ws.append([])
        ws.append(["工程类型", args.btype, "建筑面积(㎡)", args.area])
        ws.append(["含税总造价(元)", args.total, "依据", "references/zhibiao-ku.md"])
        for i, w in enumerate([18, 16, 10, 60], 1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
        wb.save(args.output)
        print(f"已输出: {args.output}")


if __name__ == "__main__":
    main()
