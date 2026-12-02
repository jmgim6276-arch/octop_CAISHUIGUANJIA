# -*- coding: utf-8 -*-
"""
设计概算精度校核脚本（±10% 控制 / 投资最高限额复核）

用法：
  1) 概算 vs 可研批复估算（±10% 精度校核，默认）：
     python gaisuan_check.py 概算数据.xlsx --baseline 可研估算数据.xlsx -o 校核报告.xlsx
  2) 台账 vs 概算批复（投资最高限额复核，不得突破）：
     python gaisuan_check.py 限额台账.xlsx --baseline 概算批复数据.xlsx --limit-mode -o 限额复核报告.xlsx

输入文件格式（xlsx 或 csv，首个工作表）：
  必需列：项目名称、金额
  可选列：项目编码、费用类别、备注
  金额列可为"金额"、"概算金额"、"估算金额"、"批复金额"等含"金额/投资/费用"字样的列名。

输出 Excel 含两个工作表：
  结论页 —— 总额对比、偏差率、判定结论（供管理层阅读）
  分项对比 —— 逐项偏差、超限定位、匹配状态（供专业复核）
"""
import argparse
import csv
import os
import sys

try:
    from openpyxl import Workbook, load_workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
except ImportError:
    sys.exit("缺少 openpyxl，请先安装：pip install openpyxl")

MONEY_COLS = ("金额", "概算金额", "估算金额", "批复金额", "投资", "投资额", "费用", "累计发生额", "发生额")
NAME_KEYS = ("项目名称", "单项工程", "费用项目", "名称", "事项")

THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
RED_FILL = PatternFill("solid", fgColor="FFC7CE")
YELLOW_FILL = PatternFill("solid", fgColor="FFEB9C")
GREEN_FILL = PatternFill("solid", fgColor="C6EFCE")
HEAD_FILL = PatternFill("solid", fgColor="4472C4")
HEAD_FONT = Font(name="微软雅黑", bold=True, color="FFFFFF", size=11)
BODY_FONT = Font(name="微软雅黑", size=11)
MONEY_FMT = "#,##0.00"


def read_items(path):
    """读取输入文件，返回 [(名称, 金额), ...]；金额为 None 的行跳过。"""
    if not os.path.exists(path):
        sys.exit("文件不存在：%s" % path)
    rows = []
    if path.lower().endswith(".csv"):
        with open(path, "r", encoding="utf-8-sig") as f:
            rows = [r for r in csv.reader(f)]
    else:
        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb.worksheets[0]
        rows = [[("" if c is None else str(c)) for c in r] for r in ws.iter_rows(values_only=True)]
        wb.close()
    if not rows:
        sys.exit("文件为空：%s" % path)

    # 定位表头行（前 10 行内找名称列与金额列）
    header_idx, name_col, money_col = None, None, None
    for i, row in enumerate(rows[:10]):
        for j, cell in enumerate(row):
            cell = str(cell).strip()
            if name_col is None and any(cell.startswith(k) for k in NAME_KEYS):
                name_col = j
            if money_col is None and any(cell == k or cell.endswith(k) for k in MONEY_COLS):
                money_col = j
        if name_col is not None and money_col is not None:
            header_idx = i
            break
    if header_idx is None:
        sys.exit("未找到表头（需含『项目名称/名称』列与『金额』列）：%s" % path)

    items = []
    for row in rows[header_idx + 1:]:
        if not row or all(str(c).strip() == "" for c in row):
            continue
        name = str(row[name_col]).strip() if name_col < len(row) else ""
        raw = row[money_col] if money_col < len(row) else None
        try:
            amount = float(str(raw).replace(",", "").replace("，", "").strip())
        except (TypeError, ValueError):
            continue
        if not name or amount == 0:
            continue
        items.append((name, amount))
    if not items:
        sys.exit("未读取到有效数据行（项目名称 + 非零金额）：%s" % path)
    return items


def build_report(items, base_items, out_path, tolerance, limit_mode):
    total = sum(a for _, a in items)
    base_map = {n: a for n, a in base_items}
    base_total = sum(a for _, a in base_items)

    detail = []
    matched_base = set()
    for name, amount in items:
        if name in base_map:
            matched_base.add(name)
            base_amt = base_map[name]
            dev = amount - base_amt
            dev_rate = dev / base_amt if base_amt else 0.0
            if limit_mode:
                verdict = "突破限额" if dev > 0 else "未突破"
            else:
                if abs(dev_rate) > tolerance:
                    verdict = "超限" + ("（偏高）" if dev_rate > 0 else "（偏低，查漏项）")
                else:
                    verdict = "合格"
            detail.append([name, amount, base_amt, dev, dev_rate, verdict, "已匹配"])
        else:
            detail.append([name, amount, None, None, None, "无对比基准（新增项）", "未匹配"])
    for name, amount in base_map.items():
        if name not in matched_base:
            detail.append([name, None, amount, None, None, "概算未包含（漏项核查）", "未匹配"])

    if limit_mode:
        total_dev = total - base_total
        total_rate = total_dev / base_total if base_total else 0.0
        total_verdict = "未突破最高限额" if total <= base_total else "已突破最高限额（停止实施，先报批）"
        remaining = base_total - total
        remain_pct = remaining / base_total if base_total else 0.0
    else:
        total_dev = total - base_total
        total_rate = total_dev / base_total if base_total else 0.0
        if abs(total_rate) > tolerance:
            total_verdict = "超出±%.0f%%红线，不得报批" % (tolerance * 100) + ("（超概）" if total_rate > 0 else "（疑似漏项，逐项排查）")
        else:
            total_verdict = "总偏差在±%.0f%%以内，通过校核" % (tolerance * 100)
        remaining, remain_pct = None, None

    # 分项超限项数
    n_over = sum(1 for d in detail if d[5].startswith("超限") or d[5].startswith("突破"))
    n_unmatched = sum(1 for d in detail if d[6] == "未匹配")

    wb = Workbook()

    # ---------- 结论页 ----------
    ws = wb.active
    ws.title = "结论页"
    ws.sheet_view.showGridLines = False
    title = "投资最高限额复核报告（概算批复基准）" if limit_mode else "设计概算精度校核报告（±%.0f%%控制）" % (tolerance * 100)
    ws["B2"] = title
    ws["B2"].font = Font(name="微软雅黑", bold=True, size=16, color="1F3864")
    rows_con = [
        ("对比口径", "限额台账累计发生额 vs 概算批复" if limit_mode else "设计概算 vs 可研批复估算"),
        ("本方金额合计（元）", total),
        ("基准金额合计（元）", base_total),
        ("差额（元）", total_dev),
        ("偏差率", total_rate),
    ]
    if limit_mode:
        rows_con += [("剩余限额空间（元）", remaining), ("剩余限额占比", remain_pct)]
    rows_con += [
        ("校核结论", total_verdict),
        ("分项超限项数", n_over),
        ("未匹配项数（新增/漏项，须逐项说明）", n_unmatched),
        ("备注", "判定规则：概算误差须在±%.0f%%以内" % (tolerance * 100) if not limit_mode
         else "判定规则：累计发生额不得突破批复概算上限"),
    ]
    r = 4
    for label, val in rows_con:
        ws.cell(row=r, column=2, value=label).font = Font(name="微软雅黑", bold=True, size=11)
        c = ws.cell(row=r, column=3, value=val)
        c.font = BODY_FONT
        if isinstance(val, float) and label.endswith("（元）"):
            c.number_format = MONEY_FMT
        if label == "偏差率" or label == "剩余限额占比":
            c.number_format = "0.00%"
        if label == "校核结论":
            c.font = Font(name="微软雅黑", bold=True, size=11,
                          color="C00000" if ("超" in str(val) or "突破" in str(val)) else "006100")
        r += 1
    ws.column_dimensions["B"].width = 34
    ws.column_dimensions["C"].width = 60

    # ---------- 分项对比 ----------
    ws2 = wb.create_sheet("分项对比")
    headers = ["项目名称", "本方金额（元）", "基准金额（元）", "偏差额（元）", "偏差率", "判定", "匹配状态"]
    for j, h in enumerate(headers, 1):
        c = ws2.cell(row=1, column=j, value=h)
        c.font = HEAD_FONT
        c.fill = HEAD_FILL
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = BORDER
    for i, d in enumerate(detail, 2):
        for j, v in enumerate(d, 1):
            c = ws2.cell(row=i, column=j, value=v)
            c.font = BODY_FONT
            c.border = BORDER
            if j in (2, 3, 4) and isinstance(v, (int, float)):
                c.number_format = MONEY_FMT
            if j == 5 and isinstance(v, float):
                c.number_format = "0.00%"
        verdict = str(d[5])
        fill = None
        if verdict.startswith("超限") or verdict.startswith("突破"):
            fill = RED_FILL
        elif verdict.startswith("无对比基准") or verdict.startswith("概算未包含"):
            fill = YELLOW_FILL
        elif verdict in ("合格", "未突破"):
            fill = GREEN_FILL
        if fill:
            ws2.cell(row=i, column=6).fill = fill
    # 合计行
    total_row = len(detail) + 3
    ws2.cell(row=total_row, column=1, value="合计").font = Font(name="微软雅黑", bold=True, size=11)
    for col, val in ((2, total), (3, base_total), (4, total_dev), (5, total_rate), (6, total_verdict)):
        c = ws2.cell(row=total_row, column=col, value=val)
        c.font = Font(name="微软雅黑", bold=True, size=11)
        c.border = BORDER
        if col in (2, 3, 4):
            c.number_format = MONEY_FMT
        if col == 5:
            c.number_format = "0.00%"
    widths = [30, 18, 18, 16, 12, 26, 14]
    for j, w in enumerate(widths, 1):
        ws2.column_dimensions[get_column_letter(j)].width = w
    ws2.freeze_panes = "A2"

    wb.save(out_path)
    return total, base_total, total_rate, total_verdict, n_over, n_unmatched


def main():
    ap = argparse.ArgumentParser(description="设计概算精度校核 / 投资最高限额复核")
    ap.add_argument("input", help="概算数据（或限额台账）xlsx/csv")
    ap.add_argument("--baseline", required=True, help="可研批复估算（或概算批复）xlsx/csv")
    ap.add_argument("-o", "--output", default="校核报告.xlsx", help="输出报告路径")
    ap.add_argument("--tolerance", type=float, default=0.10, help="容差，默认 0.10 即 ±10%%")
    ap.add_argument("--limit-mode", action="store_true", help="限额复核模式：判定口径改为『累计发生额不得突破基准上限』")
    args = ap.parse_args()

    items = read_items(args.input)
    base_items = read_items(args.baseline)
    result = build_report(items, base_items, args.output, args.tolerance, args.limit_mode)
    total, base_total, rate, verdict, n_over, n_unmatched = result
    print("本方合计：%.2f 元" % total)
    print("基准合计：%.2f 元" % base_total)
    print("偏差率：%.2f%%" % (rate * 100))
    print("结论：%s" % verdict)
    print("分项超限项数：%d；未匹配项数：%d" % (n_over, n_unmatched))
    print("报告已生成：%s" % os.path.abspath(args.output))


if __name__ == "__main__":
    main()
