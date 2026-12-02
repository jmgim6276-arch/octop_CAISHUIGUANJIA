#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
unit_price_calc.py —— 清单综合单价组价计算器（GB50500-2013）

组价模型（每计量单位清单项）：
  子目人工费 = 定额含量 × 人工单价
  子目材料费 = 定额含量 × 材料单价
  子目机械费 = 定额含量 × 机械单价
  管理费     = 管理费率 × 计费基数（人工费+机械费 或 人工费，按当地规定选择）
  利润       = 利润率   × 计费基数
  子目小计   = 人工费+材料费+机械费+管理费+利润
  清单项综合单价 = Σ 子目小计（按清单计量单位折算） + 风险费
  合价 = 工程量 × 综合单价

输入 JSON 格式示例：
{
  "清单项": [
    {
      "编码": "010515001001", "名称": "现浇构件钢筋", "单位": "t", "工程量": 120.5,
      "风险费": 20.0,
      "子目": [
        {"定额编号": "A4-102", "名称": "现浇构件钢筋制安 HRB400 综合规格", "单位": "t",
         "定额含量": 1.02, "人工单价": 950.0, "材料单价": 3800.0, "机械单价": 60.0}
      ]
    }
  ],
  "费率": {"管理费率(%)": 20.0, "利润率(%)": 15.0, "计费基数": "人工费+机械费"}
}

用法：
  python unit_price_calc.py --input 组价数据.json --output 综合单价分析.xlsx
  python unit_price_calc.py --input 组价数据.json            # 仅控制台输出
"""
import argparse
import json
import os
import sys

try:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
except ImportError:
    sys.stderr.write("错误：缺少 openpyxl，请先安装：pip install openpyxl\n")
    sys.exit(1)

FONT = "宋体"
THIN = Side(style="thin")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)
RIGHT = Alignment(horizontal="right", vertical="center")
HEADER_FILL = PatternFill("solid", fgColor="DDEBF7")
HEAD_FONT = Font(name=FONT, size=10, bold=True)
BODY_FONT = Font(name=FONT, size=10)
NUM_FMT = "#,##0.00"


def calc_item(item, rates):
    mg_rate = float(rates.get("管理费率(%)", 0)) / 100.0
    pr_rate = float(rates.get("利润率(%)", 0)) / 100.0
    base_kind = rates.get("计费基数", "人工费+机械费")
    rows = []
    for sub in item.get("子目", []):
        qty = float(sub.get("定额含量", 0))
        labor = round(qty * float(sub.get("人工单价", 0)), 2)
        material = round(qty * float(sub.get("材料单价", 0)), 2)
        machine = round(qty * float(sub.get("机械单价", 0)), 2)
        base = labor + machine if base_kind == "人工费+机械费" else labor
        mgmt = round(mg_rate * base, 2)
        profit = round(pr_rate * base, 2)
        subtotal = round(labor + material + machine + mgmt + profit, 2)
        rows.append({
            "定额编号": sub.get("定额编号", ""), "名称": sub.get("名称", ""),
            "单位": sub.get("单位", ""), "数量": qty,
            "人工费": labor, "材料费": material, "机械费": machine,
            "管理费": mgmt, "利润": profit, "小计": subtotal,
        })
    risk = float(item.get("风险费", 0))
    unit_price = round(sum(r["小计"] for r in rows) + risk, 2)
    total = round(float(item.get("工程量", 0)) * unit_price, 2)
    return rows, unit_price, total


def write_excel(items, rates, results, output):
    wb = Workbook()
    ws = wb.active
    ws.title = "综合单价分析表(表-09)"
    headers = ["定额编号", "定额项目名称", "定额单位", "数量", "人工费", "材料费",
               "机械费", "管理费", "利润", "小计"]
    widths = [10, 32, 8, 8, 11, 11, 10, 10, 10, 12]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[chr(64 + i)].width = w
    r = 1
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=10)
    c = ws.cell(row=r, column=1, value="综合单价分析表（表-09）")
    c.font = Font(name=FONT, size=14, bold=True)
    c.alignment = CENTER
    r = 3
    for item, res in zip(items, results):
        rows, unit_price, total = res
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=10)
        c = ws.cell(row=r, column=1,
                    value=f"清单编码：{item.get('编码','')}   名称：{item.get('名称','')}   "
                          f"单位：{item.get('单位','')}   工程量：{float(item.get('工程量',0)):,.3f}")
        c.font = HEAD_FONT
        c.alignment = LEFT
        r += 1
        for i, h in enumerate(headers, 1):
            cc = ws.cell(row=r, column=i, value=h)
            cc.font = HEAD_FONT
            cc.alignment = CENTER
            cc.border = BORDER
            cc.fill = HEADER_FILL
        r += 1
        for row in rows:
            vals = [row["定额编号"], row["名称"], row["单位"], row["数量"], row["人工费"],
                    row["材料费"], row["机械费"], row["管理费"], row["利润"], row["小计"]]
            for i, v in enumerate(vals, 1):
                cc = ws.cell(row=r, column=i, value=v)
                cc.font = BODY_FONT
                cc.border = BORDER
                cc.alignment = LEFT if i == 2 else (RIGHT if i >= 4 else CENTER)
                if i >= 4:
                    cc.number_format = NUM_FMT
            r += 1
        if float(item.get("风险费", 0)):
            ws.cell(row=r, column=2, value="风险费用（约定幅度内价差）").font = BODY_FONT
            cc = ws.cell(row=r, column=10, value=float(item.get("风险费", 0)))
            cc.number_format = NUM_FMT
            cc.alignment = RIGHT
            r += 1
        for col in range(1, 11):
            cc = ws.cell(row=r, column=col)
            cc.border = BORDER
            cc.fill = HEADER_FILL
            cc.font = HEAD_FONT
        ws.cell(row=r, column=1, value="综合单价")
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=9)
        cc = ws.cell(row=r, column=10, value=unit_price)
        cc.number_format = NUM_FMT
        cc.alignment = RIGHT
        r += 1
        ws.cell(row=r, column=2, value=f"合价 = 工程量 × 综合单价 = {total:,.2f} 元").font = BODY_FONT
        r += 3
    wb.save(output)


def main():
    ap = argparse.ArgumentParser(description="清单综合单价组价计算器")
    ap.add_argument("--input", required=True, help="组价数据JSON文件")
    ap.add_argument("--output", help="输出Excel（省略则仅控制台输出）")
    args = ap.parse_args()

    if not os.path.exists(args.input):
        sys.stderr.write(f"错误：输入文件不存在 {args.input}\n")
        sys.exit(1)
    with open(args.input, "r", encoding="utf-8") as f:
        data = json.load(f)

    items = data.get("清单项", [])
    rates = data.get("费率", {})
    results = []
    print(f"管理费率 {rates.get('管理费率(%)', 0)}%｜利润率 {rates.get('利润率(%)', 0)}%｜"
          f"计费基数：{rates.get('计费基数', '人工费+机械费')}")
    print("-" * 88)
    for item in items:
        rows, unit_price, total = calc_item(item, rates)
        results.append((rows, unit_price, total))
        print(f"{item.get('编码')} {item.get('名称')}")
        for row in rows:
            print(f"  {row['定额编号']} {row['名称']}: "
                  f"人工{row['人工费']:,.2f} 材料{row['材料费']:,.2f} 机械{row['机械费']:,.2f} "
                  f"管理{row['管理费']:,.2f} 利润{row['利润']:,.2f} 小计{row['小计']:,.2f}")
        print(f"  → 综合单价 {unit_price:,.2f} 元/{item.get('单位')}｜合价 {total:,.2f} 元")
    print("-" * 88)
    print(f"清单项合计：{sum(res[2] for res in results):,.2f} 元")

    if args.output:
        write_excel(items, rates, results, args.output)
        print(f"已输出：{os.path.abspath(args.output)}")


if __name__ == "__main__":
    main()
