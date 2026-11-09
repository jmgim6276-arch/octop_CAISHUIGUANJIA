#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""综合单价分析表生成（unit_price_analysis.py）

用法:
    python unit_price_analysis.py --input 人材机明细.xlsx -o 综合单价分析表.xlsx
    python unit_price_analysis.py --input 明细.csv -o 分析表.xlsx [--mgmt-base renji]

输入表列(顺序不限):
    清单编码, 项目名称, 单位, 人工费, 材料费, 机械费, 管理费率, 利润率, 风险费率
    (费率可填百分数如 8 或小数 0.08; 缺省 管理费率按人材机合计计取)

费率基数可选:
    --mgmt-base rencai   管理费/利润基数 = 人+材+机 合计(默认)
    --mgmt-base renji    管理费/利润基数 = 人工费+机械费(部分地区规定)

输出: 每个清单项一张"综合单价分析表"(规范格式): 人材机明细费用 + 管理费 + 利润 + 风险 = 综合单价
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

REQUIRED = ["编码", "名称", "人工费", "材料费", "机械费"]
KEYWORDS = {
    "编码": ["清单编码", "项目编码", "编码"],
    "名称": ["项目名称", "清单名称", "名称"],
    "单位": ["计量单位", "单位"],
    "人工费": ["人工费"],
    "材料费": ["材料费"],
    "机械费": ["机械费", "机具费"],
    "管理费率": ["管理费率"],
    "利润率": ["利润率"],
    "风险费率": ["风险费率"],
}


def norm_rate(v, default=0.0):
    if v is None or str(v).strip() == "":
        return default
    x = float(str(v).replace(",", "").replace("%", ""))
    return x / 100 if x > 1 else x


def load(path: Path):
    if path.suffix.lower() == ".csv":
        with open(path, "r", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
    else:
        wb = openpyxl.load_workbook(path, data_only=True)
        ws = wb.active
        rows = [[x for x in r] for r in ws.iter_rows(values_only=True)]
        wb.close()
    if not rows:
        sys.exit("输入表为空")
    headers = [str(x) if x is not None else "" for x in rows[0]]
    colidx = {}
    for i, h in enumerate(headers):
        for key, kws in KEYWORDS.items():
            if any(k in h for k in kws) and key not in colidx:
                colidx[key] = i
    for need in REQUIRED:
        if need not in colidx:
            sys.exit(f"缺少必需列: {need}（表头: {headers}）")

    def g(r, key):
        i = colidx.get(key)
        return r[i] if i is not None and i < len(r) else None

    items = []
    for r in rows[1:]:
        if not any(x is not None and str(x).strip() for x in r):
            continue
        rg = float(str(g(r, "人工费") or 0).replace(",", "") or 0)
        cl = float(str(g(r, "材料费") or 0).replace(",", "") or 0)
        jx = float(str(g(r, "机械费") or 0).replace(",", "") or 0)
        items.append({
            "编码": str(g(r, "编码") or ""), "名称": str(g(r, "名称") or ""),
            "单位": str(g(r, "单位") or "单位"), "人工费": rg, "材料费": cl,
            "机械费": jx,
            "管理费率": norm_rate(g(r, "管理费率"), 0.08),
            "利润率": norm_rate(g(r, "利润率"), 0.05),
            "风险费率": norm_rate(g(r, "风险费率"), 0.0),
        })
    return items


def build(items, mgmt_base):
    thin = Border(left=Side(style="thin"), right=Side(style="thin"),
                  top=Side(style="thin"), bottom=Side(style="thin"))
    head_fill = PatternFill("solid", fgColor="DDEBF7")
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    summary = wb.create_sheet("综合单价汇总")
    summary.append(["序号", "清单编码", "项目名称", "单位", "人工费", "材料费",
                    "机械费", "管理费", "利润", "风险费用", "综合单价"])
    for c in summary[1]:
        c.font, c.fill, c.border = Font(bold=True), head_fill, thin
    for i, it in enumerate(items, 1):
        rj = it["人工费"]
        rcj = it["人工费"] + it["材料费"] + it["机械费"]
        base = rcj if mgmt_base == "rencai" else rj + it["机械费"]
        mgmt = round(base * it["管理费率"], 2)
        profit = round(base * it["利润率"], 2)
        risk = round(rcj * it["风险费率"], 2)
        total = round(rj + it["材料费"] + it["机械费"] + mgmt + profit + risk, 2)
        summary.append([i, it["编码"], it["名称"], it["单位"], rj,
                        it["材料费"], it["机械费"], mgmt, profit, risk, total])
        for c in summary[summary.max_row]:
            c.border = thin
        for col in range(5, 12):
            summary.cell(summary.max_row, col).number_format = "#,##0.00"
        # 明细表
        ws = wb.create_sheet(f"单价分析_{i}"[:31])
        ws.merge_cells("A1:F1")
        ws["A1"] = f"综合单价分析表  {it['编码']}  {it['名称']}"
        ws["A1"].font = Font(bold=True, size=12)
        rows = [
            ("清单编码", it["编码"], "计量单位", it["单位"]),
            ("项目名称", it["名称"], "费率基数", "人材机合计" if mgmt_base == "rencai" else "人工费+机械费"),
            (None, None, None, None),
        ]
        for r in rows:
            ws.append(list(r))
        ws.append(["费用构成", "金额(元)", "费率", "计算式"])
        for c in ws[ws.max_row]:
            c.font, c.fill, c.border = Font(bold=True), head_fill, thin
        comp = [
            ("人工费", rj, "", "据实"),
            ("材料费", it["材料费"], "", "据实"),
            ("施工机具使用费", it["机械费"], "", "据实"),
            ("企业管理费", mgmt, f"{it['管理费率']:.2%}", f"费率基数×{it['管理费率']:.2%}"),
            ("利润", profit, f"{it['利润率']:.2%}", f"费率基数×{it['利润率']:.2%}"),
            ("风险费用", risk, f"{it['风险费率']:.2%}", f"人材机×{it['风险费率']:.2%}"),
            ("综合单价", total, "", "以上合计"),
        ]
        for r in comp:
            ws.append(list(r))
            ws.cell(ws.max_row, 2).number_format = "#,##0.00"
            for c in ws[ws.max_row]:
                c.border = thin
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
        for i2, w in enumerate([16, 14, 10, 26], 1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(i2)].width = w
    for i, w in enumerate([5, 14, 30, 8, 11, 11, 11, 11, 10, 11, 13], 1):
        summary.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
    return wb


def main():
    ap = argparse.ArgumentParser(description="综合单价分析表生成")
    ap.add_argument("--input", required=True, help="人材机明细 xlsx/csv")
    ap.add_argument("-o", "--output", required=True, help="输出 xlsx")
    ap.add_argument("--mgmt-base", choices=["rencai", "renji"], default="rencai",
                    help="管理费/利润费率基数: rencai=人材机合计(默认), renji=人工费+机械费")
    args = ap.parse_args()
    src = Path(args.input)
    if not src.exists():
        sys.exit(f"输入文件不存在: {src}")
    items = load(src)
    if not items:
        sys.exit("无有效数据行")
    wb = build(items, args.mgmt_base)
    wb.save(args.output)
    print(f"已输出: {args.output}，共 {len(items)} 个清单项综合单价分析表")


if __name__ == "__main__":
    main()
