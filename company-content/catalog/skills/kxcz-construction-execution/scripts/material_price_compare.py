# -*- coding: utf-8 -*-
"""
材料询比价对比表生成器
用法:
    python material_price_compare.py --input assets/sample_material.json --output 材料比价表.xlsx
    python material_price_compare.py --output 空白比价表.xlsx   (生成空白模板)

自动完成: 含税口径换算提示、三家比价横向对比、平均价/次低价计算、
          与信息价对照、异常低价标记、认定结论。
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
TOTAL_FILL = PatternFill("solid", fgColor="FCE4D6")
LOW_WARN = PatternFill("solid", fgColor="FFF2CC")


def build(d):
    wb = Workbook()
    info = d.get("project", {})
    ws = wb.active
    ws.title = "材料询比价对比表"
    ws.cell(1, 1, f"材料询比价对比表 —— {info.get('name', '')}").font = Font(bold=True, size=14)
    ws.cell(2, 1, f"询价日期: {info.get('date', '')}    编制人: {info.get('editor', '')}"
                  f"    口径: 含税到场价(含运杂费、装卸费)")

    heads = ["序号", "材料名称", "规格型号", "品牌/厂家", "使用部位", "申报数量",
             "供应商1(元)", "供应商2(元)", "供应商3(元)", "平均价(元)", "次低价(元)",
             "当期信息价(元)", "承包人申报价(元)", "异常提示", "认定价格(元)", "认定依据"]
    for c, h in enumerate(heads, 1):
        cell = ws.cell(4, c, h)
        cell.font = Font(bold=True)
        cell.fill = HEAD_FILL
        cell.border = THIN
        cell.alignment = Alignment(wrap_text=True, horizontal="center")

    materials = d.get("materials", [])
    r = 5
    for i, m in enumerate(materials, 1):
        quotes = [float(m.get(f"q{k}", 0) or 0) for k in (1, 2, 3)]
        valid = [q for q in quotes if q > 0]
        avg = round(sum(valid) / len(valid), 2) if valid else ""
        second_low = sorted(valid)[1] if len(valid) >= 2 else (valid[0] if valid else "")
        declared = float(m.get("declared", 0) or 0)
        warn = ""
        if valid:
            low = min(valid)
            if len(valid) >= 2 and low < sorted(valid)[1] * 0.85:
                warn = "异常低价,须核验规格/运费/真实性"
            elif declared > max(valid) * 1.1:
                warn = "申报价高于最高报价,建议核减"
        vals = [i, m.get("name", ""), m.get("spec", ""), m.get("brand", ""),
                m.get("location", ""), m.get("qty", ""), quotes[0], quotes[1], quotes[2],
                avg, second_low, m.get("info_price", ""), declared, warn,
                m.get("final_price", ""), m.get("basis", "")]
        for c, v in enumerate(vals, 1):
            cell = ws.cell(r, c, v)
            cell.border = THIN
            if c in (7, 8, 9, 10, 11, 12, 13, 15):
                if isinstance(v, (int, float)) and v:
                    cell.number_format = "#,##0.00"
        if warn:
            ws.cell(r, 14).fill = LOW_WARN
        r += 1

    tr = r
    ws.cell(tr, 2, "合计").font = Font(bold=True)
    for col in (15,):
        ws.cell(tr, col, f"=SUM({ws.cell(4, col).column_letter}5:"
                         f"{ws.cell(4, col).column_letter}{r-1})").number_format = "#,##0.00"
    for c in range(1, 17):
        ws.cell(tr, c).fill = TOTAL_FILL
        ws.cell(tr, c).border = THIN

    widths = [5, 22, 20, 16, 14, 10, 12, 12, 12, 12, 12, 13, 14, 24, 13, 20]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[ws.cell(4, i).column_letter].width = w

    # ============ Sheet2: 认价结论 ============
    ws2 = wb.create_sheet("认质认价结论")
    heads2 = ["材料名称", "规格型号", "认定价格(元)", "税率", "价格有效期",
              "使用部位", "对应签证/变更编号", "备注"]
    for c, h in enumerate(heads2, 1):
        cell = ws2.cell(1, c, h)
        cell.font = Font(bold=True)
        cell.fill = HEAD_FILL
        cell.border = THIN
    r2 = 2
    for m in materials:
        vals = [m.get("name", ""), m.get("spec", ""), m.get("final_price", ""),
                m.get("tax_rate", ""), m.get("valid_until", ""), m.get("location", ""),
                m.get("ref_no", ""), m.get("note", "")]
        for c, v in enumerate(vals, 1):
            ws2.cell(r2, c, v).border = THIN
        r2 += 1
    ws2.cell(r2 + 1, 1, "签认: 施工单位 ________  监理单位 ________  造价咨询单位 ________  发包人 ________")
    for col, w in zip("ABCDEFGH", [22, 20, 14, 8, 14, 14, 18, 24]):
        ws2.column_dimensions[col].width = w

    # ============ Sheet3: 比价纪律说明 ============
    ws3 = wb.create_sheet("比价纪律说明")
    notes = [
        "1. 同一材料不少于3家有效报价, 规格/型号/品牌档次/技术参数必须一致方可比价。",
        "2. 报价统一为含税到场价(含运杂费、装卸费、包装费), 注明税率与有效期(一般≥30天)。",
        "3. 异常低价必须核验: 是否同规格、是否漏运费、是否短期钓鱼报价、供应商是否关联串报。",
        "4. 有信息价且合同约定优先用信息价的, 以信息价为准, 询价仅作参考。",
        "5. 认定价格仅在约定有效期与对应部位范围内有效, 不得扩大适用。",
        "6. 暂估价与认定价的差额按变更程序调整, 并联动调整规费税金(GB50500-2013 第9.8条)。",
        "7. 价差调整须按合同调差条款执行: 范围、风险幅度、基数扣甲供材、期数与施工时段对应。",
    ]
    for i, n in enumerate(notes, 1):
        ws3.cell(i, 1, n)
    ws3.column_dimensions["A"].width = 95
    return wb


def main():
    ap = argparse.ArgumentParser(description="材料询比价对比表生成器")
    ap.add_argument("--input", help="JSON数据文件(缺省生成空白模板)")
    ap.add_argument("--output", required=True, help="输出Excel路径")
    args = ap.parse_args()

    if args.input:
        with open(args.input, "r", encoding="utf-8") as f:
            data = json.load(f)
        for i, m in enumerate(data.get("materials", [])):
            quotes = [m.get(f"q{k}") for k in (1, 2, 3)]
            if not any(quotes):
                sys.exit(f"materials[{i}] 缺少 q1/q2/q3 报价数据，请参照 assets/sample_material.json")
    else:
        data = {"project": {}, "materials": []}
    wb = build(data)
    wb.save(args.output)
    print(f"已生成: {args.output}")


if __name__ == "__main__":
    main()
