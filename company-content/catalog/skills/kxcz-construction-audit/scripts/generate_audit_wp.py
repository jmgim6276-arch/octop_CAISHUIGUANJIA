# -*- coding: utf-8 -*-
"""生成标准化工程造价结算审计底稿 Excel。

用法:
    python generate_audit_wp.py [输出路径.xlsx]

不传参数时输出到当前目录: 结算审计底稿.xlsx
包含工作表: 封面、审核汇总表、分部分项量价对比表、签证变更审核表、核减明细表、资料缺失清单
"""
import sys
import os

try:
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    from openpyxl.utils import get_column_letter
except ImportError:
    print("缺少 openpyxl，请先安装: pip install openpyxl")
    sys.exit(1)

THIN = Side(style="thin")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
TITLE_FONT = Font(name="微软雅黑", size=16, bold=True)
HEAD_FONT = Font(name="微软雅黑", size=11, bold=True, color="FFFFFF")
HEAD_FILL = PatternFill("solid", fgColor="1F4E79")
SUB_FILL = PatternFill("solid", fgColor="D9E2F3")
SUB_FONT = Font(name="微软雅黑", size=11, bold=True)
BODY_FONT = Font(name="微软雅黑", size=10)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)
AMT = "#,##0.00"


def style_header(ws, row, ncols):
    for c in range(1, ncols + 1):
        cell = ws.cell(row=row, column=c)
        cell.font = HEAD_FONT
        cell.fill = HEAD_FILL
        cell.alignment = CENTER
        cell.border = BORDER


def write_rows(ws, start_row, ncols, nrows):
    for r in range(start_row, start_row + nrows):
        for c in range(1, ncols + 1):
            cell = ws.cell(row=r, column=c)
            cell.border = BORDER
            if cell.font is None or cell.font.name != "微软雅黑":
                cell.font = BODY_FONT
            cell.alignment = LEFT if c in (2,) else CENTER


def build_cover(wb):
    ws = wb.active
    ws.title = "封面"
    ws.sheet_view.showGridLines = False
    for col, w in zip("ABCDEFG", [4, 18, 28, 18, 18, 18, 4]):
        ws.column_dimensions[col].width = w
    ws.merge_cells("B2:F3")
    ws["B2"] = "建设工程结算审计底稿"
    ws["B2"].font = TITLE_FONT
    ws["B2"].alignment = CENTER
    items = [
        ("项目名称", ""), ("工程地点", ""),
        ("建设单位", ""), ("施工单位", ""),
        ("审计单位", ""), ("审计人员", ""),
        ("委托/任务编号", ""), ("审计基准日", ""),
        ("合同金额（元）", ""), ("报审结算金额（元）", ""),
        ("审定金额（元）", ""), ("核减总额（元）", ""),
        ("核减率（%）", ""), ("编制日期", ""),
    ]
    r = 5
    for label, val in items:
        ws.cell(row=r, column=2, value=label).font = SUB_FONT
        ws.cell(row=r, column=2).fill = SUB_FILL
        ws.cell(row=r, column=2).border = BORDER
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=6)
        c = ws.cell(row=r, column=3, value=val)
        c.border = BORDER
        c.font = BODY_FONT
        c.alignment = LEFT
        for col in range(4, 7):
            ws.cell(row=r, column=col).border = BORDER
        ws.row_dimensions[r].height = 24
        r += 1
    r += 1
    ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=6)
    ws.cell(row=r, column=2, value="审计依据（合同/定额/规范/图纸/签证编号）:").font = SUB_FONT
    for i in range(3):
        rr = r + 1 + i
        ws.merge_cells(start_row=rr, start_column=2, end_row=rr, end_column=6)
        for col in range(2, 7):
            ws.cell(row=rr, column=col).border = BORDER
        ws.row_dimensions[rr].height = 22
    return ws


def build_summary(wb):
    ws = wb.create_sheet("审核汇总表")
    ws.sheet_view.showGridLines = False
    widths = [6, 30, 16, 16, 16, 12, 40]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.merge_cells("A1:G1")
    ws["A1"] = "结算审核汇总表"
    ws["A1"].font = TITLE_FONT
    ws["A1"].alignment = CENTER
    headers = ["序号", "费用项目", "报审金额（元）", "审定金额（元）", "核减金额（元）", "核减率", "核减依据/说明"]
    for c, h in enumerate(headers, 1):
        ws.cell(row=2, column=c, value=h)
    style_header(ws, 2, 7)
    items = [
        "一、分部分项工程费", "二、措施项目费", "三、其他项目费",
        "四、规费", "五、税金", "六、签证与变更", "七、索赔",
    ]
    for i, name in enumerate(items, 1):
        r = 2 + i
        ws.cell(row=r, column=1, value=i)
        ws.cell(row=r, column=2, value=name)
        for col in (3, 4, 5, 6):
            ws.cell(row=r, column=col).number_format = AMT
        write_rows(ws, r, 7, 1)
        ws.row_dimensions[r].height = 22
    total_row = 3 + len(items)  # 合计行（第10行）
    ws.cell(row=total_row, column=2, value="结算造价合计")
    ws.cell(row=total_row, column=3, value=f"=SUM(C3:C{total_row-1})")
    ws.cell(row=total_row, column=4, value=f"=SUM(D3:D{total_row-1})")
    ws.cell(row=total_row, column=5, value=f"=C{total_row}-D{total_row}")
    ws.cell(row=total_row, column=6, value=f"=IF(C{total_row}=0,0,E{total_row}/C{total_row})")
    for col in range(1, 8):
        ws.cell(row=total_row, column=col).fill = SUB_FILL
        ws.cell(row=total_row, column=col).font = SUB_FONT
        ws.cell(row=total_row, column=col).border = BORDER
    for col in (3, 4, 5):
        ws.cell(row=total_row, column=col).number_format = AMT
    ws.cell(row=total_row, column=6).number_format = "0.00%"
    note_r = total_row + 2
    ws.merge_cells(start_row=note_r, start_column=1, end_row=note_r, end_column=7)
    ws.cell(row=note_r, column=1, value="注：核减率 = 核减金额 ÷ 报审金额；四类核减明细见「核减明细表」。").font = Font(name="微软雅黑", size=9, italic=True)
    return ws


def build_compare(wb):
    ws = wb.create_sheet("分部分项量价对比表")
    widths = [6, 26, 14, 12, 12, 13, 12, 12, 13, 13, 14, 32]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.merge_cells("A1:L1")
    ws["A1"] = "分部分项工程量清单量价对比表（报审 vs 审定）"
    ws["A1"].font = TITLE_FONT
    ws["A1"].alignment = CENTER
    headers = [
        "序号", "清单编码/项目名称", "项目特征", "单位",
        "报审工程量", "报审单价", "报审合价",
        "审定工程量", "审定单价", "审定合价", "核减额", "核减依据（定额号/图纸/签证）",
    ]
    for c, h in enumerate(headers, 1):
        ws.cell(row=2, column=c, value=h)
    style_header(ws, 2, 12)
    n = 60
    for i in range(n):
        r = 3 + i
        ws.cell(row=r, column=1, value=i + 1)
        ws.cell(row=r, column=7, value=f'=IF(AND(E{r}="",F{r}=""),"",E{r}*F{r})')
        ws.cell(row=r, column=10, value=f'=IF(AND(H{r}="",I{r}=""),"",H{r}*I{r})')
        ws.cell(row=r, column=11, value=f'=IF(OR(G{r}="",J{r}=""),"",G{r}-J{r})')
        for col in (5, 6, 7, 8, 9, 10, 11):
            ws.cell(row=r, column=col).number_format = AMT
        write_rows(ws, r, 12, 1)
    total_r = 3 + n
    ws.cell(row=total_r, column=2, value="合计").font = SUB_FONT
    ws.cell(row=total_r, column=7, value=f"=SUM(G3:G{total_r-1})")
    ws.cell(row=total_r, column=10, value=f"=SUM(J3:J{total_r-1})")
    ws.cell(row=total_r, column=11, value=f"=SUM(K3:K{total_r-1})")
    for col in (7, 10, 11):
        ws.cell(row=total_r, column=col).number_format = AMT
    for col in range(1, 13):
        ws.cell(row=total_r, column=col).fill = SUB_FILL
        ws.cell(row=total_r, column=col).border = BORDER
        ws.cell(row=total_r, column=col).font = SUB_FONT
    return ws


def build_visa(wb):
    ws = wb.create_sheet("签证变更审核表")
    widths = [6, 16, 28, 14, 14, 14, 14, 12, 34]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.merge_cells("A1:I1")
    ws["A1"] = "签证/变更/索赔审核表"
    ws["A1"].font = TITLE_FONT
    ws["A1"].alignment = CENTER
    headers = [
        "序号", "签证/变更编号", "事项内容", "报审金额（元）", "审定金额（元）",
        "核减金额（元）", "是否重复计取", "四要件审查", "核减依据/分歧说明",
    ]
    for c, h in enumerate(headers, 1):
        ws.cell(row=2, column=c, value=h)
    style_header(ws, 2, 9)
    n = 40
    for i in range(n):
        r = 3 + i
        ws.cell(row=r, column=1, value=i + 1)
        ws.cell(row=r, column=6, value=f'=IF(OR(D{r}="",E{r}=""),"",D{r}-E{r})')
        for col in (4, 5, 6):
            ws.cell(row=r, column=col).number_format = AMT
        write_rows(ws, r, 9, 1)
    total_r = 3 + n
    ws.cell(row=total_r, column=3, value="合计").font = SUB_FONT
    for col, letter in ((4, "D"), (5, "E"), (6, "F")):
        ws.cell(row=total_r, column=col, value=f"=SUM({letter}3:{letter}{total_r-1})")
        ws.cell(row=total_r, column=col).number_format = AMT
    for col in range(1, 10):
        ws.cell(row=total_r, column=col).fill = SUB_FILL
        ws.cell(row=total_r, column=col).border = BORDER
        ws.cell(row=total_r, column=col).font = SUB_FONT
    note_r = total_r + 2
    ws.merge_cells(start_row=note_r, start_column=1, end_row=note_r, end_column=9)
    ws.cell(row=note_r, column=1, value="注：四要件审查 = 真实性 / 时间性 / 完整性 / 唯一性，任一不满足需说明并评估核减。").font = Font(name="微软雅黑", size=9, italic=True)
    return ws


def build_reduction(wb):
    ws = wb.create_sheet("核减明细表")
    widths = [6, 10, 26, 16, 16, 16, 34, 22]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.merge_cells("A1:H1")
    ws["A1"] = "核减明细表（四类归集）"
    ws["A1"].font = TITLE_FONT
    ws["A1"].alignment = CENTER
    headers = ["序号", "核减类别", "核减事项", "报审金额（元）", "审定金额（元）", "核减额（元）", "核减依据", "争议状态（已确认/待谈判）"]
    for c, h in enumerate(headers, 1):
        ws.cell(row=2, column=c, value=h)
    style_header(ws, 2, 8)
    from openpyxl.worksheet.datavalidation import DataValidation
    dv_type = DataValidation(type="list", formula1='"量差,价差,费差,签证"', allow_blank=True)
    dv_type.error = "请选择: 量差 / 价差 / 费差 / 签证"
    ws.add_data_validation(dv_type)
    n = 50
    for i in range(n):
        r = 3 + i
        ws.cell(row=r, column=1, value=i + 1)
        dv_type.add(ws.cell(row=r, column=2))
        ws.cell(row=r, column=6, value=f'=IF(OR(D{r}="",E{r}=""),"",D{r}-E{r})')
        for col in (4, 5, 6):
            ws.cell(row=r, column=col).number_format = AMT
        write_rows(ws, r, 8, 1)
    total_r = 3 + n
    ws.cell(row=total_r, column=3, value="合计").font = SUB_FONT
    for col, letter in ((4, "D"), (5, "E"), (6, "F")):
        ws.cell(row=total_r, column=col, value=f"=SUM({letter}3:{letter}{total_r-1})")
        ws.cell(row=total_r, column=col).number_format = AMT
    for col in range(1, 9):
        ws.cell(row=total_r, column=col).fill = SUB_FILL
        ws.cell(row=total_r, column=col).border = BORDER
        ws.cell(row=total_r, column=col).font = SUB_FONT
    return ws


def build_missing(wb):
    ws = wb.create_sheet("资料缺失清单")
    widths = [6, 30, 46, 20, 20]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.merge_cells("A1:E1")
    ws["A1"] = "审计资料缺失清单"
    ws["A1"].font = TITLE_FONT
    ws["A1"].alignment = CENTER
    headers = ["序号", "资料名称", "缺失对审计的影响", "要求补齐时间", "跟进状态"]
    for c, h in enumerate(headers, 1):
        ws.cell(row=2, column=c, value=h)
    style_header(ws, 2, 5)
    presets = [
        "施工合同及补充协议", "招标文件与投标文件（含已标价清单）",
        "施工图纸及图纸会审记录", "设计变更文件", "结算书及工程量计算书",
        "签证单（全部）", "监理月报/隐蔽验收记录", "材料价格签认单/询价记录",
        "甲供材料清单", "开竣工报告/形象进度证明",
    ]
    for i, name in enumerate(presets, 1):
        r = 2 + i
        ws.cell(row=r, column=1, value=i)
        ws.cell(row=r, column=2, value=name)
        write_rows(ws, r, 5, 1)
        ws.row_dimensions[r].height = 20
    return ws


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "结算审计底稿.xlsx"
    wb = Workbook()
    build_cover(wb)
    build_summary(wb)
    build_compare(wb)
    build_visa(wb)
    build_reduction(wb)
    build_missing(wb)
    wb.save(out)
    print(f"已生成结算审计底稿: {os.path.abspath(out)}")
    print("工作表: 封面 / 审核汇总表 / 分部分项量价对比表 / 签证变更审核表 / 核减明细表 / 资料缺失清单")


if __name__ == "__main__":
    main()
