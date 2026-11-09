#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_boq_workbook.py —— GB50500-2013 招标工程量清单 / 招标控制价 计价表格 Excel 生成器

功能：
  1. 生成符合 GB50500-2013 计价表格体系的 Excel 工作簿：
     封面、总说明、单位工程汇总表(表-04)、分部分项工程和措施项目计价表(表-08)、
     综合单价分析表(表-09)、总价措施项目清单与计价表(表-11)、
     其他项目清单与计价汇总表(表-12)、规费税金项目计价表(表-13)
  2. 从 JSON 数据文件自动填充清单项，自动计算金额并完成五费汇总与勾稽校验。

用法：
  python build_boq_workbook.py --output 招标控制价.xlsx                     # 空白模板
  python build_boq_workbook.py --input assets/sample_input.json --output 招标控制价.xlsx
  python build_boq_workbook.py --input data.json --output 清单.xlsx --mode 清单   # 不含价格列

JSON 输入格式见 assets/sample_input.json。

依赖：openpyxl >= 3.0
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
TITLE_FONT = Font(name=FONT, size=18, bold=True)
SUB_FONT = Font(name=FONT, size=14, bold=True)
HEAD_FONT = Font(name=FONT, size=10, bold=True)
BODY_FONT = Font(name=FONT, size=10)
NUM_FMT = "#,##0.00"
WARNINGS = []


# ---------------------------------------------------------------- 基础工具
def set_cell(ws, row, col, value, font=None, align=None, fmt=None, fill=None, border=True):
    c = ws.cell(row=row, column=col, value=value)
    c.font = font or BODY_FONT
    c.alignment = align or CENTER
    if fmt:
        c.number_format = fmt
    if fill:
        c.fill = fill
    if border:
        c.border = BORDER
    return c


def sheet_title(ws, title, ncols, subtitle=None):
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
    set_cell(ws, 1, 1, title, font=SUB_FONT, border=False)
    ws.row_dimensions[1].height = 28
    if subtitle:
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncols)
        set_cell(ws, 2, 1, subtitle, font=Font(name=FONT, size=9), border=False)
        ws.row_dimensions[2].height = 16
        return 3
    return 2


def validate_code(code, name):
    code = str(code).strip()
    if not (code.isdigit() and len(code) == 12):
        WARNINGS.append(f"清单项[{name}]编码 '{code}' 非12位数字，请核对项目编码规则（前9位全国统一+后3位自编）")
    return code


def r2(x):
    return round(float(x) + 1e-9, 2)


# ---------------------------------------------------------------- 数据模型
class BOQData:
    """解析并计算 JSON 数据，产出各表数据。"""

    def __init__(self, data):
        self.info = data.get("工程信息", {})
        self.mode = data.get("模式", "控制价")
        self.notes = data.get("总说明", None)
        self.items = data.get("分部分项清单", [])
        self.unit_measures = data.get("单价措施清单", [])
        self.total_measures = data.get("总价措施", [])
        self.others = data.get("其他项目", [])
        self.fees = data.get("规费税金", [])
        self._compute()

    def _compute(self):
        for it in self.items:
            validate_code(it.get("编码", ""), it.get("名称", ""))
            if self.mode == "控制价":
                it["_合价"] = r2(float(it["工程量"]) * float(it["综合单价"]))
        for it in self.unit_measures:
            validate_code(it.get("编码", ""), it.get("名称", ""))
            if self.mode == "控制价":
                it["_合价"] = r2(float(it["工程量"]) * float(it["综合单价"]))

        self.fenbufenxiang = r2(sum(it.get("_合价", 0) for it in self.items))
        self.danjiacoshi = r2(sum(it.get("_合价", 0) for it in self.unit_measures))
        base_fb = self.fenbufenxiang + self.danjiacoshi  # 措施费基数（示意）

        if self.mode == "清单":
            # 招标工程量清单不含任何价格：仅列项，不计算金额
            for it in self.total_measures:
                it["_金额"] = None
            for o in self.others:
                o["_金额"] = None
            for it in self.fees:
                it["_金额"] = None
            self.total_measure_amount = None
            self.other_amount = None
            self.guifei = None
            self.shuijin = None
            self.coshi = None
            self.grand_total = None
            return

        # 总价措施：金额 或 费率×基数金额 / 基数类型
        self.total_measure_amount = 0.0
        for it in self.total_measures:
            amt = self._calc_amount(it, {"分部分项+单价措施": base_fb}, "总价措施")
            it["_金额"] = r2(amt)
            self.total_measure_amount += it["_金额"]
        self.total_measure_amount = r2(self.total_measure_amount)

        self.other_amount = r2(sum(float(o.get("金额", 0)) for o in self.others))

        # 规费（先算，供税金基数使用）
        self.guifei = 0.0
        for it in self.fees:
            if "税" in it.get("名称", ""):
                it["_is_tax"] = True
                continue
            amt = self._calc_amount(it, {"分部分项+单价措施": base_fb}, "规费")
            it["_金额"] = r2(amt)
            self.guifei += it["_金额"]
        self.guifei = r2(self.guifei)

        # 税金：基数默认=税前造价（分部分项+措施+其他+规费）
        pre_tax = r2(self.fenbufenxiang + self.danjiacoshi + self.total_measure_amount
                     + self.other_amount + self.guifei)
        self.shuijin = 0.0
        for it in self.fees:
            if not it.get("_is_tax"):
                continue
            amt = self._calc_amount(it, {"税前造价": pre_tax}, "税金")
            it["_金额"] = r2(amt)
            self.shuijin += it["_金额"]
        self.shuijin = r2(self.shuijin)

        self.coshi = r2(self.danjiacoshi + self.total_measure_amount)
        self.grand_total = r2(self.fenbufenxiang + self.coshi + self.other_amount
                              + self.guifei + self.shuijin)

    @staticmethod
    def _calc_amount(it, auto_bases, kind):
        """金额 > 费率×基数。基数优先级：基数金额(显式数字) > 基数类型(自动) > 第一个自动基数。"""
        if it.get("金额") is not None:
            return float(it["金额"])
        rate = float(it.get("费率(%)", 0)) / 100.0
        if it.get("基数金额") is not None:
            return float(it["基数金额"]) * rate
        btype = it.get("基数类型", "")
        if btype in auto_bases:
            return auto_bases[btype] * rate
        if auto_bases:
            first = next(iter(auto_bases.values()))
            return first * rate
        raise ValueError(f"{kind}项[{it.get('名称')}]缺少金额或费率/基数，无法计算")


# ---------------------------------------------------------------- 各表生成
def build_cover(wb, d):
    ws = wb.create_sheet("封面")
    ws.sheet_view.showGridLines = False
    for col, w in zip("ABCDEFG", (12, 14, 16, 18, 16, 14, 12)):
        ws.column_dimensions[col].width = w
    info = d.info
    kind = "招标控制价" if d.mode == "控制价" else "招标工程量清单"
    ws.merge_cells("B3:F3")
    set_cell(ws, 3, 2, info.get("工程名称", "（工程名称）"), font=Font(name=FONT, size=14), border=False)
    ws.merge_cells("B6:F7")
    set_cell(ws, 6, 2, kind, font=TITLE_FONT, border=False)
    ws.row_dimensions[6].height = 40
    labels = [
        ("招标人：", info.get("招标人", "")),
        ("设计人：", info.get("设计人", "")),
        ("造价咨询人：", info.get("造价咨询人", "")),
        ("编制人：", info.get("编制人", "")),
        ("复核人：", info.get("复核人", "")),
        ("编制日期：", info.get("编制日期", "")),
    ]
    r = 10
    for lab, val in labels:
        if val or lab in ("招标人：", "编制日期："):
            set_cell(ws, r, 3, lab + str(val), font=Font(name=FONT, size=12), align=LEFT, border=False)
            ws.row_dimensions[r].height = 22
            r += 1
    ws.merge_cells(f"B{r+1}:F{r+1}")
    set_cell(ws, r + 1, 2, "（扉页签字盖章：编制人签字盖造价人员执业章，造价咨询人盖公章）",
             font=Font(name=FONT, size=9, color="808080"), align=LEFT, border=False)


def build_notes(wb, d):
    ws = wb.create_sheet("总说明")
    ws.column_dimensions["A"].width = 4
    ws.column_dimensions["B"].width = 100
    sheet_title(ws, "总说明（表-01）", 2)
    default = [
        "一、工程概况：建设地点、工程规模、结构类型、计划工期、施工现场实际情况、自然地理条件、环境保护要求等。",
        "二、工程招标和分包范围。",
        "三、工程量清单/招标控制价编制依据：图纸编号及版次、GB50500-2013及配套计算规范、计价定额及文号、信息价期数。",
        "四、工程质量、材料、施工等的特殊要求。",
        "五、其他需要说明的问题：风险内容及范围、暂估价项目说明等。",
    ]
    lines = d.notes if d.notes else default
    r = 3
    for i, line in enumerate(lines, 1):
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
        set_cell(ws, r, 1, line, align=LEFT, border=False)
        ws.row_dimensions[r].height = max(18, 16 * (len(line) // 48 + 1))
        r += 1


def build_summary(wb, d):
    ws = wb.create_sheet("汇总表(表-04)")
    headers = ["序号", "汇总内容", "金额(元)", "其中：暂估价(元)"]
    widths = [6, 34, 16, 18]
    r = sheet_title(ws, "单位工程招标控制价/投标报价汇总表（表-04）", 4,
                    f"工程名称：{d.info.get('工程名称','')}    单位工程名称：{d.info.get('单位工程','')}")
    for i, (h, w) in enumerate(zip(headers, widths), 1):
        set_cell(ws, r, i, h, font=HEAD_FONT, fill=HEADER_FILL)
        ws.column_dimensions[chr(64 + i)].width = w
    ws.row_dimensions[r].height = 20
    rows = [
        ("一", "分部分项工程费", d.fenbufenxiang, ""),
        ("二", "措施项目费", d.coshi, ""),
        ("", "  其中：单价措施项目费", d.danjiacoshi, ""),
        ("", "        总价措施项目费", d.total_measure_amount, ""),
        ("三", "其他项目费", d.other_amount, ""),
        ("四", "规费", d.guifei, ""),
        ("五", "税金", d.shuijin, ""),
    ]
    r += 1
    for seq, name, amt, _ in rows:
        set_cell(ws, r, 1, seq)
        set_cell(ws, r, 2, name, align=LEFT)
        set_cell(ws, r, 3, amt if d.mode == "控制价" else "", fmt=NUM_FMT, align=RIGHT)
        set_cell(ws, r, 4, _)
        r += 1
    set_cell(ws, r, 1, "合计", font=HEAD_FONT, fill=HEADER_FILL)
    set_cell(ws, r, 2, "", fill=HEADER_FILL)
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
    set_cell(ws, r, 3, d.grand_total if d.mode == "控制价" else "", font=HEAD_FONT, fmt=NUM_FMT,
             align=RIGHT, fill=HEADER_FILL)
    set_cell(ws, r, 4, "", fill=HEADER_FILL)
    # 勾稽校验
    if d.mode == "控制价":
        check = r2(d.fenbufenxiang + d.coshi + d.other_amount + d.guifei + d.shuijin)
        if abs(check - d.grand_total) > 0.01:
            WARNINGS.append(f"汇总表勾稽不平：分项之和 {check} ≠ 合计 {d.grand_total}")
    return r


def build_boq_sheet(wb, d):
    ws = wb.create_sheet("分部分项计价表(表-08)")
    has_price = d.mode == "控制价"
    headers = ["序号", "项目编码", "项目名称", "项目特征描述", "计量单位", "工程量"]
    if has_price:
        headers += ["金额(元)综合单价", "金额(元)合价"]
    widths = [5, 13, 14, 40, 8, 10, 14, 16]
    ncols = len(headers)
    r = sheet_title(ws, "分部分项工程和措施项目计价表（表-08）", ncols,
                    f"工程名称：{d.info.get('工程名称','')}    标段：{d.info.get('标段','')}")
    for i, h in enumerate(headers, 1):
        set_cell(ws, r, i, h, font=HEAD_FONT, fill=HEADER_FILL)
        ws.column_dimensions[chr(64 + i)].width = widths[i - 1]
    ws.row_dimensions[r].height = 28
    start = r + 1

    def write_items(items, seq_start):
        rr = seq_start
        for i, it in enumerate(items, 1):
            set_cell(ws, rr, 1, i)
            set_cell(ws, rr, 2, str(it.get("编码", "")))
            set_cell(ws, rr, 3, it.get("名称", ""), align=LEFT)
            set_cell(ws, rr, 4, it.get("项目特征", ""), align=LEFT)
            set_cell(ws, rr, 5, it.get("单位", ""))
            set_cell(ws, rr, 6, float(it.get("工程量", 0)), fmt="#,##0.000")
            if has_price:
                set_cell(ws, rr, 7, float(it.get("综合单价", 0)), fmt=NUM_FMT, align=RIGHT)
                set_cell(ws, rr, 8, it.get("_合价", 0), fmt=NUM_FMT, align=RIGHT)
            ws.row_dimensions[rr].height = max(18, 14 * (len(str(it.get("项目特征", ""))) // 26 + 1))
            rr += 1
        return rr

    r = write_items(d.items, start)
    if d.unit_measures:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncols)
        set_cell(ws, r, 1, "措施项目（一）单价措施项目", font=HEAD_FONT, fill=HEADER_FILL)
        r += 1
        r = write_items(d.unit_measures, r)
    # 本页小计 / 合计
    for label, val in (("本页小计", None), ("合计", d.fenbufenxiang + d.danjiacoshi)):
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
        set_cell(ws, r, 1, label + "：", font=HEAD_FONT, align=RIGHT)
        if has_price:
            set_cell(ws, r, 7, "")
            set_cell(ws, r, 8, r2(val) if val is not None else "", font=HEAD_FONT, fmt=NUM_FMT, align=RIGHT)
        else:
            ws.merge_cells(start_row=r, start_column=7, end_row=r, end_column=8)
            set_cell(ws, r, 7, "")
        r += 1
    set_cell(ws, r + 1, 2, "注：本表" + ("含单价措施项目。" if d.unit_measures else "仅分部分项工程。")
             + "分部分项合计：" + f"{d.fenbufenxiang:,.2f}" + ("元；单价措施合计：" + f"{d.danjiacoshi:,.2f}元" if d.unit_measures else ""),
             align=LEFT, border=False)
    return r


def build_unit_price_analysis(wb, d):
    items = [it for it in d.items + d.unit_measures if it.get("综合单价分析")]
    if not items:
        return
    ws = wb.create_sheet("综合单价分析表(表-09)")
    headers = ["定额\n编号", "定额项目名称", "定额\n单位", "数量", "人工费", "材料费",
               "机械费", "管理费\n和利润", "小计", "风险费"]
    widths = [9, 26, 7, 8, 11, 11, 11, 11, 12, 8]
    ncols = len(headers)
    r = sheet_title(ws, "综合单价分析表（表-09）", ncols,
                    f"工程名称：{d.info.get('工程名称','')}")
    for it in items:
        # 清单项标题行
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncols)
        set_cell(ws, r, 1,
                 f"清单编码：{it.get('编码','')}    项目名称：{it.get('名称','')}    "
                 f"计量单位：{it.get('单位','')}    综合单价：{float(it.get('综合单价',0)):,.2f} 元",
                 font=HEAD_FONT, fill=HEADER_FILL, align=LEFT)
        r += 1
        for i, h in enumerate(headers, 1):
            set_cell(ws, r, i, h, font=HEAD_FONT, fill=HEADER_FILL)
            ws.column_dimensions[chr(64 + i)].width = widths[i - 1]
        ws.row_dimensions[r].height = 26
        r += 1
        subtotal = 0.0
        for sub in it["综合单价分析"]:
            vals = [sub.get("定额编号", ""), sub.get("名称", ""), sub.get("单位", ""),
                    float(sub.get("数量", 0)),
                    float(sub.get("人工费", 0)), float(sub.get("材料费", 0)),
                    float(sub.get("机械费", 0)), float(sub.get("管理费和利润", 0)),
                    float(sub.get("小计", 0)), float(sub.get("风险费", 0))]
            row_sum = r2(vals[4] + vals[5] + vals[6] + vals[7] + vals[9])
            if abs(row_sum - vals[8]) > 0.01:
                WARNINGS.append(f"[{it.get('名称')}]子目[{sub.get('名称')}]小计与分项和不等（{vals[8]} vs {row_sum}），已按分项和修正")
                vals[8] = row_sum
            subtotal += vals[8]
            for i, v in enumerate(vals, 1):
                set_cell(ws, r, i, v, fmt=(NUM_FMT if i >= 4 else None),
                         align=(LEFT if i == 2 else (RIGHT if i >= 4 else CENTER)))
            r += 1
        set_cell(ws, r, 1, "综合单价", font=HEAD_FONT, fill=HEADER_FILL)
        for c in range(2, 9):
            set_cell(ws, r, c, "", fill=HEADER_FILL)
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=8)
        set_cell(ws, r, 9, r2(subtotal), font=HEAD_FONT, fmt=NUM_FMT, align=RIGHT, fill=HEADER_FILL)
        set_cell(ws, r, 10, "", fill=HEADER_FILL)
        declared = float(it.get("综合单价", 0))
        if abs(r2(subtotal) - declared) > 0.05:
            WARNINGS.append(f"[{it.get('名称')}]综合单价分析合计 {subtotal:,.2f} 与表-08综合单价 {declared:,.2f} 不一致")
        r += 3


def build_total_measures(wb, d):
    ws = wb.create_sheet("总价措施计价表(表-11)")
    headers = ["序号", "项目名称", "计算基础", "费率(%)", "金额(元)"]
    widths = [6, 30, 34, 10, 16]
    r = sheet_title(ws, "总价措施项目清单与计价表（表-11）", 5,
                    f"工程名称：{d.info.get('工程名称','')}")
    for i, (h, w) in enumerate(zip(headers, widths), 1):
        set_cell(ws, r, i, h, font=HEAD_FONT, fill=HEADER_FILL)
        ws.column_dimensions[chr(64 + i)].width = w
    r += 1
    for i, it in enumerate(d.total_measures, 1):
        set_cell(ws, r, 1, i)
        set_cell(ws, r, 2, it.get("名称", ""), align=LEFT)
        set_cell(ws, r, 3, it.get("计算基础", ""), align=LEFT)
        set_cell(ws, r, 4, it.get("费率(%)", ""), fmt="0.00")
        set_cell(ws, r, 5, it.get("_金额", ""), fmt=NUM_FMT, align=RIGHT)
        r += 1
    set_cell(ws, r, 1, "合计", font=HEAD_FONT, fill=HEADER_FILL)
    for c in range(2, 5):
        set_cell(ws, r, c, "", fill=HEADER_FILL)
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
    set_cell(ws, r, 5, d.total_measure_amount if d.mode == "控制价" else "",
             font=HEAD_FONT, fmt=NUM_FMT, align=RIGHT, fill=HEADER_FILL)
    set_cell(ws, r + 2, 2, "注：安全文明施工费按规定计取，不得作为竞争性费用。", align=LEFT, border=False)


def build_others(wb, d):
    ws = wb.create_sheet("其他项目计价表(表-12)")
    headers = ["序号", "项目名称", "金额(元)"]
    widths = [6, 40, 18]
    r = sheet_title(ws, "其他项目清单与计价汇总表（表-12）", 3,
                    f"工程名称：{d.info.get('工程名称','')}")
    for i, (h, w) in enumerate(zip(headers, widths), 1):
        set_cell(ws, r, i, h, font=HEAD_FONT, fill=HEADER_FILL)
        ws.column_dimensions[chr(64 + i)].width = w
    r += 1
    for i, o in enumerate(d.others, 1):
        set_cell(ws, r, 1, i)
        set_cell(ws, r, 2, o.get("名称", ""), align=LEFT)
        set_cell(ws, r, 3, float(o.get("金额", 0)) if d.mode == "控制价" else "", fmt=NUM_FMT, align=RIGHT)
        r += 1
    set_cell(ws, r, 1, "合计", font=HEAD_FONT, fill=HEADER_FILL)
    set_cell(ws, r, 2, "", fill=HEADER_FILL)
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
    set_cell(ws, r, 3, d.other_amount if d.mode == "控制价" else "", font=HEAD_FONT, fmt=NUM_FMT, align=RIGHT, fill=HEADER_FILL)
    set_cell(ws, r + 2, 2, "注：暂列金额一般按分部分项工程费的10%~15%由招标人确定；"
                           "材料暂估价进入综合单价；计日工、总承包服务费按招标文件列明。", align=LEFT, border=False)


def build_fees(wb, d):
    ws = wb.create_sheet("规费税金计价表(表-13)")
    headers = ["序号", "项目名称", "计算基础", "计算基数(元)", "费率(%)", "金额(元)"]
    widths = [6, 22, 30, 16, 10, 16]
    r = sheet_title(ws, "规费、税金项目计价表（表-13）", 6,
                    f"工程名称：{d.info.get('工程名称','')}")
    for i, (h, w) in enumerate(zip(headers, widths), 1):
        set_cell(ws, r, i, h, font=HEAD_FONT, fill=HEADER_FILL)
        ws.column_dimensions[chr(64 + i)].width = w
    r += 1
    total = 0.0
    for i, it in enumerate(d.fees, 1):
        amt = it.get("_金额", "")
        set_cell(ws, r, 1, i)
        set_cell(ws, r, 2, it.get("名称", ""), align=LEFT)
        set_cell(ws, r, 3, it.get("计算基础", ""), align=LEFT)
        base = it.get("基数金额")
        if base is None and it.get("费率(%)") is not None and isinstance(amt, (int, float)):
            base = r2(amt / (float(it["费率(%)"]) / 100.0)) if float(it.get("费率(%)", 0)) else ""
        set_cell(ws, r, 4, base if base is not None else "", fmt=NUM_FMT, align=RIGHT)
        set_cell(ws, r, 5, it.get("费率(%)", ""), fmt="0.00")
        set_cell(ws, r, 6, amt, fmt=NUM_FMT, align=RIGHT)
        total += amt if isinstance(amt, (int, float)) else 0
        r += 1
    set_cell(ws, r, 1, "合计", font=HEAD_FONT, fill=HEADER_FILL)
    for c in range(2, 6):
        set_cell(ws, r, c, "", fill=HEADER_FILL)
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=5)
    set_cell(ws, r, 6, r2(total) if d.mode == "控制价" else "", font=HEAD_FONT, fmt=NUM_FMT,
             align=RIGHT, fill=HEADER_FILL)
    set_cell(ws, r + 2, 2, "注：规费（社保+住房公积金）与税金均不得作为竞争性费用；"
                           "增值税一般计税9%（营改增后，人材机采用除税价）。", align=LEFT, border=False)


# ---------------------------------------------------------------- 主流程
def build(data, output):
    d = BOQData(data)
    wb = Workbook()
    wb.remove(wb.active)
    build_cover(wb, d)
    build_notes(wb, d)
    build_summary(wb, d)
    build_boq_sheet(wb, d)
    if d.mode == "控制价":
        build_unit_price_analysis(wb, d)
    build_total_measures(wb, d)
    build_others(wb, d)
    build_fees(wb, d)
    wb.save(output)
    return d


def blank_data():
    return {
        "工程信息": {"工程名称": "", "招标人": "", "造价咨询人": "", "编制日期": ""},
        "模式": "控制价",
        "分部分项清单": [
            {"编码": "010101004001", "名称": "挖基坑土方", "项目特征": "（描述土壤类别、挖土深度、弃土运距）",
             "单位": "m³", "工程量": 0, "综合单价": 0},
        ],
        "单价措施清单": [
            {"编码": "011702001001", "名称": "综合脚手架", "项目特征": "（描述搭设方式、高度）",
             "单位": "m²", "工程量": 0, "综合单价": 0},
        ],
        "总价措施": [{"名称": "安全文明施工费", "计算基础": "（按省文件规定基数）", "费率(%)": 0}],
        "其他项目": [{"名称": "暂列金额", "金额": 0}, {"名称": "计日工", "金额": 0},
                     {"名称": "总承包服务费", "金额": 0}],
        "规费税金": [{"名称": "社会保险费", "计算基础": "（按省文件规定基数）", "费率(%)": 0},
                     {"名称": "住房公积金", "计算基础": "（按省文件规定基数）", "费率(%)": 0},
                     {"名称": "增值税", "计算基础": "税前造价", "费率(%)": 9}],
    }


def main():
    ap = argparse.ArgumentParser(description="GB50500-2013 招标清单/控制价计价表格Excel生成器")
    ap.add_argument("--input", help="JSON数据文件（省略则生成空白模板）")
    ap.add_argument("--output", required=True, help="输出Excel路径")
    ap.add_argument("--mode", choices=["控制价", "清单"], default=None,
                    help="成果类型：控制价（含价）或清单（不含价）；默认取JSON中的模式")
    args = ap.parse_args()

    if args.input:
        if not os.path.exists(args.input):
            sys.stderr.write(f"错误：输入文件不存在 {args.input}\n")
            sys.exit(1)
        with open(args.input, "r", encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = blank_data()
    if args.mode:
        data["模式"] = args.mode

    d = build(data, args.output)
    print(f"已生成：{os.path.abspath(args.output)}")
    print(f"模式：{d.mode}")
    if d.mode == "控制价":
        print(f"分部分项工程费：{d.fenbufenxiang:,.2f} 元")
        print(f"措施项目费    ：{d.coshi:,.2f} 元（单价措施 {d.danjiacoshi:,.2f} + 总价措施 {d.total_measure_amount:,.2f}）")
        print(f"其他项目费    ：{d.other_amount:,.2f} 元")
        print(f"规费          ：{d.guifei:,.2f} 元")
        print(f"税金          ：{d.shuijin:,.2f} 元")
        print(f"合计          ：{d.grand_total:,.2f} 元")
    else:
        print("招标工程量清单不含价格：分部分项/措施/其他/规费税金仅列项。")
    if WARNINGS:
        print("\n【校验警告】")
        for w in WARNINGS:
            print("  ⚠ " + w)
    else:
        print("勾稽校验：通过（表-02/03/04 与分项之和平衡）")


if __name__ == "__main__":
    main()
