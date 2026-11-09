#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""工程量清单合价计算与造价汇总（boq_summary.py）

用法:
    python boq_summary.py 清单数据.xlsx -o 汇总结果.xlsx [--taxrate 0.09]
    python boq_summary.py 清单数据.csv -o 汇总结果.xlsx

输入表列（顺序不限，名称需包含关键词）:
    必需: 项目编码/项目名称/单位/工程量/综合单价
    可选: 费用类别(取值: 分部分项/措施/其他，缺省按分部分项)、定额编号、项目特征

功能:
    1. 逐行计算 合价 = 工程量 × 综合单价
    2. 按费用类别汇总: 分部分项 + 措施 + 其他 = 税前造价(不含规费)
    3. 规费按人工费口径 3%（可 --guifei 覆盖，基数默认税前造价）
    4. 税金 = (税前造价 + 规费) × 税率，默认 9%（建筑服务一般计税），--taxrate 0.03 为简易计税
    5. 输出 xlsx: 「计算明细」表(含合价列) + 「造价汇总」表 + 「编制说明」表
"""
import argparse
import csv
import sys
from pathlib import Path

try:
    import openpyxl
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
except ImportError:
    sys.exit("缺少 openpyxl，请先安装: pip install openpyxl")

COL_MAP = {
    "编码": ["编码", "项目编码", "清单编码"],
    "名称": ["名称", "项目名称", "清单名称"],
    "特征": ["特征", "项目特征"],
    "单位": ["单位", "计量单位"],
    "工程量": ["工程量", "数量"],
    "单价": ["综合单价", "单价"],
    "类别": ["费用类别", "类别"],
    "定额": ["定额编号", "定额"],
}

CAT_ORDER = ["分部分项", "措施", "其他"]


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
        wb = openpyxl.load_workbook(path, data_only=True)
        ws = wb.active
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i == 0:
                headers = [str(x) if x is not None else "" for x in row]
                continue
            if any(x is not None and str(x).strip() for x in row):
                rows.append([x for x in row])
        wb.close()
    idx = {h: i for i, h in enumerate(headers or [])}
    colidx = {}
    for i, h in enumerate(headers or []):
        key = match_col(h)
        if key and key not in colidx:
            colidx[key] = i
    for need in ("编码", "名称", "单位", "工程量", "单价"):
        if need not in colidx:
            sys.exit(f"输入表缺少必需列: {need}（表头: {headers}）")
    items = []
    for r in rows:
        def g(key):
            i = colidx.get(key)
            return r[i] if i is not None and i < len(r) else None
        try:
            qty = float(str(g("工程量") or 0).replace(",", ""))
            price = float(str(g("单价") or 0).replace(",", ""))
        except ValueError:
            sys.exit(f"工程量/单价存在非数字: {r}")
        cat = str(g("类别") or "分部分项").strip()
        for c in CAT_ORDER:
            if c in cat:
                cat = c
                break
        else:
            cat = "分部分项"
        items.append({
            "编码": str(g("编码") or ""), "名称": str(g("名称") or ""),
            "特征": str(g("特征") or ""), "单位": str(g("单位") or ""),
            "工程量": qty, "单价": price, "类别": cat,
            "定额": str(g("定额") or ""), "合价": round(qty * price, 2),
        })
    return items


def write_output(items, out: Path, taxrate, guifei_rate):
    wb = openpyxl.Workbook()
    thin = Border(*[Side(style="thin")] * 4)
    head_fill = PatternFill("solid", fgColor="DDEBF7")
    head_font = Font(bold=True)

    # 计算明细
    ws = wb.active
    ws.title = "计算明细"
    cols = ["序号", "费用类别", "项目编码", "项目名称", "项目特征", "定额编号",
            "计量单位", "工程量", "综合单价", "合价"]
    ws.append(cols)
    for c in ws[1]:
        c.font, c.fill, c.border = head_font, head_fill, thin
    for i, it in enumerate(items, 1):
        ws.append([i, it["类别"], it["编码"], it["名称"], it["特征"], it["定额"],
                   it["单位"], it["工程量"], it["单价"], it["合价"]])
        for c in ws[ws.max_row]:
            c.border = thin
        ws.cell(ws.max_row, 10).number_format = "#,##0.00"
    widths = [5, 9, 14, 30, 28, 12, 9, 11, 11, 14]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w

    # 造价汇总
    sums = {c: sum(it["合价"] for it in items if it["类别"] == c) for c in CAT_ORDER}
    pretax = sum(sums.values())
    guifei = round(pretax * guifei_rate, 2)
    tax = round((pretax + guifei) * taxrate, 2)
    total = round(pretax + guifei + tax, 2)
    ws2 = wb.create_sheet("造价汇总")
    ws2.append(["序号", "费用项目", "金额(元)", "说明"])
    data = [
        (1, "分部分项工程费", sums["分部分项"], "Σ工程量×综合单价"),
        (2, "措施项目费", sums["措施"], "含安全文明施工费(不可竞争)"),
        (3, "其他项目费", sums["其他"], "暂列金额/暂估价/计日工/总包服务费"),
        (4, "规费", guifei, f"税前造价×{guifei_rate:.2%}(按当地规定核实)"),
        (5, "税金", tax, f"(1+2+3+4)×{taxrate:.2%}"),
        (6, "含税总造价", total, "1+2+3+4+5"),
    ]
    for row in data:
        ws2.append(list(row))
        ws2.cell(ws2.max_row, 3).number_format = "#,##0.00"
    for c in ws2[1]:
        c.font, c.fill, c.border = head_font, head_fill, thin
    for r in ws2.iter_rows(min_row=2):
        for c in r:
            c.border = thin
    for c in ws2[ws2.max_row]:
        c.font = Font(bold=True)
    for i, w in enumerate([5, 22, 18, 40], 1):
        ws2.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w

    # 编制说明
    ws3 = wb.create_sheet("编制说明")
    notes = [
        "一、本表由 boq_summary.py 自动生成，合价=工程量×综合单价，逐行计算。",
        f"二、税率采用 {taxrate:.0%}（建筑服务一般计税为9%，简易计税3%，按合同纳税身份核实）。",
        f"三、规费按 {guifei_rate:.2%} 估算，实际须按工程所在地费用定额规定的费率与基数执行。",
        "四、安全文明施工费、规费、税金为不可竞争费用，不得低于规定标准。",
        "五、地区费率、取费基数、定额版本须结合工程所在地计价规定核实后使用。",
        "六、每笔金额应可追溯至清单行号或签证单号，作为结算对账底稿。",
    ]
    for n in notes:
        ws3.append([n])
    ws3.column_dimensions["A"].width = 100
    wb.save(out)
    print(f"已输出: {out}")
    print(f"分部分项: {sums['分部分项']:,.2f}  措施: {sums['措施']:,.2f}  "
          f"其他: {sums['其他']:,.2f}\n规费: {guifei:,.2f}  税金: {tax:,.2f}  "
          f"含税总造价: {total:,.2f}")


def main():
    ap = argparse.ArgumentParser(description="工程量清单合价计算与造价汇总")
    ap.add_argument("input", help="输入清单 xlsx/csv")
    ap.add_argument("-o", "--output", required=True, help="输出 xlsx 路径")
    ap.add_argument("--taxrate", type=float, default=0.09, help="税率, 默认0.09")
    ap.add_argument("--guifei", type=float, default=0.03,
                    help="规费费率, 默认0.03, 基数为税前造价(不含规费)")
    args = ap.parse_args()
    src = Path(args.input)
    if not src.exists():
        sys.exit(f"输入文件不存在: {src}")
    items = load_rows(src)
    if not items:
        sys.exit("输入表中无有效数据行")
    write_output(items, Path(args.output), args.taxrate, args.guifei)


if __name__ == "__main__":
    main()
