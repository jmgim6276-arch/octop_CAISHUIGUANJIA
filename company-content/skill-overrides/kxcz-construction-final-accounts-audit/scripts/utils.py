"""
基本建设工程竣工财务决算审核工作底稿生成 - 公共工具模块
提供Excel/Word模板通用函数
"""
import os
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side, numbers
from openpyxl.utils import get_column_letter
from docx import Document
from docx.shared import Pt, Cm, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement


# ==================== 样式常量 ====================

FONT_NAME = "宋体"
FONT_SIZE = 11
FONT_SIZE_SMALL = 10
FONT_SIZE_TITLE = 16

# 边框
thin_border = Border(
    left=Side(style="thin", color="000000"),
    right=Side(style="thin", color="000000"),
    top=Side(style="thin", color="000000"),
    bottom=Side(style="thin", color="000000"),
)

# 表头填充色
header_fill = PatternFill("solid", start_color="D9E1F2")
header_font = Font(name=FONT_NAME, size=FONT_SIZE_SMALL, bold=True)
title_font = Font(name=FONT_NAME, size=FONT_SIZE_TITLE, bold=True)
normal_font = Font(name=FONT_NAME, size=FONT_SIZE_SMALL)
bold_font = Font(name=FONT_NAME, size=FONT_SIZE_SMALL, bold=True)

# 对齐方式
center_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
left_align = Alignment(horizontal="left", vertical="center", wrap_text=True)
right_align = Alignment(horizontal="right", vertical="center", wrap_text=True)

# 数字格式
AMOUNT_FORMAT = '#,##0.00;[Red](#,##0.00);"-"'
PERCENT_FORMAT = '0.00%'
DATE_FORMAT = 'yyyy-mm-dd'


def get_output_dir(project_name, output_base="outputs"):
    """生成输出目录路径"""
    import datetime
    date_str = datetime.datetime.now().strftime("%Y%m%d")
    safe_name = project_name.replace("/", "_").replace("\\", "_").replace(" ", "_") if project_name else "未命名项目"
    dir_name = f"竣工财务决算审核底稿_{safe_name}_{date_str}"
    output_path = os.path.join(output_base, dir_name)
    return output_path


def ensure_dir(path):
    """确保目录存在"""
    os.makedirs(path, exist_ok=True)
    return path


def set_cell(ws, coord, value, font=None, fill=None, align=None, border=None, number_format=None):
    """设置单元格值和样式"""
    cell = ws[coord]
    cell.value = value
    if font:
        cell.font = font
    if fill:
        cell.fill = fill
    if align:
        cell.alignment = align
    if border:
        cell.border = border
    if number_format:
        cell.number_format = number_format
    return cell


def merge_and_set(ws, cell_range, value, font=None, fill=None, align=None, border=None):
    """合并单元格并设置值"""
    ws.merge_cells(cell_range)
    first_cell = cell_range.split(":")[0]
    return set_cell(ws, first_cell, value, font, fill, align, border)


def set_column_widths(ws, widths_dict):
    """批量设置列宽"""
    for col_letter, width in widths_dict.items():
        ws.column_dimensions[col_letter].width = width


def apply_border_range(ws, cell_range, border=thin_border):
    """给一个区域的所有单元格设置边框"""
    for row in ws[cell_range]:
        for cell in row:
            cell.border = border


def add_xlsx_header(ws, title, project_info, index_code, start_row=1):
    """
    为Excel工作表添加标准表头
    返回下一个可用的行号

    标准表头格式：
    Row 1: [标题]
    Row 2: 被审核单位： | (空) | (空) | 索引号： | [index_code]
    Row 3: 建设项目名称： | (空) | 编制人： | (空) | 日期： | (空)
    Row 4: 财务报表截止日/期间： | (空) | 复核人： | (空) | 日期： | (空)
    """
    ws.merge_cells(f"A{start_row}:G{start_row}")
    set_cell(ws, f"A{start_row}", title, font=title_font, align=center_align)

    r = start_row + 1
    set_cell(ws, f"A{r}", "被审核单位：", font=normal_font, align=left_align)
    set_cell(ws, f"B{r}", project_info.get("unit_name", ""), font=normal_font, align=left_align)
    ws.merge_cells(f"B{r}:C{r}")
    set_cell(ws, f"E{r}", "索引号：", font=normal_font, align=left_align)
    set_cell(ws, f"F{r}", index_code, font=bold_font, align=center_align)

    r = start_row + 2
    set_cell(ws, f"A{r}", "建设项目名称：", font=normal_font, align=left_align)
    set_cell(ws, f"B{r}", project_info.get("project_name", ""), font=normal_font, align=left_align)
    ws.merge_cells(f"B{r}:C{r}")
    set_cell(ws, f"D{r}", "编制人：", font=normal_font, align=left_align)
    set_cell(ws, f"E{r}", project_info.get("preparer", ""), font=normal_font, align=left_align)
    set_cell(ws, f"F{r}", "日期：", font=normal_font, align=left_align)
    set_cell(ws, f"G{r}", project_info.get("preparer_date", ""), font=normal_font, align=left_align)

    r = start_row + 3
    set_cell(ws, f"A{r}", "财务报表截止日/期间：", font=normal_font, align=left_align)
    ws.merge_cells(f"A{r}:B{r}")
    set_cell(ws, f"C{r}", project_info.get("report_date", ""), font=normal_font, align=left_align)
    set_cell(ws, f"D{r}", "复核人：", font=normal_font, align=left_align)
    set_cell(ws, f"E{r}", project_info.get("reviewer", ""), font=normal_font, align=left_align)
    set_cell(ws, f"F{r}", "日期：", font=normal_font, align=left_align)
    set_cell(ws, f"G{r}", project_info.get("reviewer_date", ""), font=normal_font, align=left_align)

    return start_row + 5  # 下一空行


def add_program_table(ws, procedures, start_row, project_info=None, index_code=""):
    """
    添加审核程序表
    procedures: list of dict, 每个 dict 包含 {序号, 审核程序, 执行情况说明, 底稿索引号}
    """
    header_row = start_row
    set_cell(ws, f"A{header_row}", "序号", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws, f"B{header_row}", "审核程序", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    ws.merge_cells(f"B{header_row}:D{header_row}")
    set_cell(ws, f"E{header_row}", "执行情况说明", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws, f"F{header_row}", "审核工作底稿索引号", font=header_font, fill=header_fill, align=center_align, border=thin_border)

    # 合并表头单元格的边框
    for col in ["A", "E", "F"]:
        ws[f"{col}{header_row}"].border = thin_border

    current_row = header_row + 1
    for proc in procedures:
        seq = proc.get("序号", "")
        desc = proc.get("审核程序", "")
        exec_note = proc.get("执行情况说明", "")
        ref = proc.get("底稿索引号", "")

        set_cell(ws, f"A{current_row}", seq, font=normal_font, align=center_align, border=thin_border)
        set_cell(ws, f"B{current_row}", desc, font=normal_font, align=left_align, border=thin_border)
        ws.merge_cells(f"B{current_row}:D{current_row}")
        set_cell(ws, f"E{current_row}", exec_note, font=normal_font, align=left_align, border=thin_border)
        set_cell(ws, f"F{current_row}", ref, font=normal_font, align=center_align, border=thin_border)

        # 合并单元格后也需要边框
        for col in "BCD":
            ws[f"{col}{current_row}"].border = thin_border

        current_row += 1

    return current_row


def add_verification_table(ws, headers, data_rows, start_row, index_code="",
                            summary_row=True, formula_map=None):
    """
    添加审定表
    headers: list of str 表头
    data_rows: list of list 数据行
    formula_map: dict {行偏移量: {列号: 公式字符串}} 用于设置公式
    """
    # 表头
    for col_idx, header in enumerate(headers):
        col_letter = get_column_letter(col_idx + 1)
        cell = set_cell(ws, f"{col_letter}{start_row}", header,
                        font=header_font, fill=header_fill,
                        align=center_align, border=thin_border)

    current_row = start_row + 1
    for row_idx, row_data in enumerate(data_rows):
        for col_idx, val in enumerate(row_data):
            col_letter = get_column_letter(col_idx + 1)
            is_amount = isinstance(val, (int, float))
            align = right_align if is_amount else (center_align if col_idx == 0 else left_align)
            fmt = AMOUNT_FORMAT if is_amount else None
            set_cell(ws, f"{col_letter}{current_row}", val,
                     font=normal_font, align=align, border=thin_border, number_format=fmt)
        current_row += 1

    # 合计行
    if summary_row and data_rows:
        set_cell(ws, f"A{current_row}", "合计", font=bold_font, align=center_align, border=thin_border)
        for col_idx in range(1, len(headers)):
            col_letter = get_column_letter(col_idx + 1)
            start = start_row + 1
            end = current_row - 1
            formula = f"=SUM({col_letter}{start}:{col_letter}{end})"
            # 只对数值列设SUM公式
            col_header = headers[col_idx] if col_idx < len(headers) else ""
            if any(kw in col_header for kw in ["金额", "数", "额", "差", "调整", "审定"]):
                set_cell(ws, f"{col_letter}{current_row}", formula,
                         font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
            else:
                set_cell(ws, f"{col_letter}{current_row}", "",
                         font=normal_font, align=center_align, border=thin_border)
        current_row += 1

    # 添加公式（审定数等）
    if formula_map:
        for row_offset, col_formulas in formula_map.items():
            target_row = start_row + 1 + row_offset
            for col_idx, formula in col_formulas.items():
                col_letter = get_column_letter(col_idx + 1)
                set_cell(ws, f"{col_letter}{target_row}", formula,
                         font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)

    return current_row


def add_audit_notes(ws, start_row, notes=None):
    """添加审核说明和审核结论"""
    set_cell(ws, f"A{start_row}", "审核说明：", font=bold_font, align=left_align)
    ws.merge_cells(f"A{start_row}:G{start_row}")
    current_row = start_row + 1
    if notes:
        for note in notes:
            set_cell(ws, f"A{current_row}", note, font=normal_font, align=left_align)
            ws.merge_cells(f"A{current_row}:G{current_row}")
            current_row += 1
    current_row += 1
    set_cell(ws, f"A{current_row}", "审核结论：", font=bold_font, align=left_align)
    ws.merge_cells(f"A{current_row}:G{current_row}")
    current_row += 2
    return current_row


def create_check_table(ws, headers, check_items, start_row, index_code=""):
    """
    添加检查情况表
    headers: list of str
    check_items: list of dict {日期, 凭证号, 业务内容, 借方科目, 贷方科目, 金额, 核对1-6, 备注}
    """
    # 表头
    for col_idx, header in enumerate(headers):
        col_letter = get_column_letter(col_idx + 1)
        set_cell(ws, f"{col_letter}{start_row}", header,
                 font=header_font, fill=header_fill, align=center_align, border=thin_border)

    current_row = start_row + 1
    for item in check_items:
        for col_idx, header in enumerate(headers):
            col_letter = get_column_letter(col_idx + 1)
            val = item.get(header, "")
            is_amount = "金额" in header
            align = right_align if is_amount else (center_align if col_idx == 0 else left_align)
            fmt = AMOUNT_FORMAT if is_amount else None
            set_cell(ws, f"{col_letter}{current_row}", val,
                     font=normal_font, align=align, border=thin_border, number_format=fmt)
        current_row += 1

    # 合计行
    set_cell(ws, f"A{current_row}", "合 计", font=bold_font, align=center_align, border=thin_border)
    # 找到金额列
    amount_col = None
    for col_idx, header in enumerate(headers):
        if "金额" in header:
            amount_col = get_column_letter(col_idx + 1)
            break
    if amount_col:
        formula = f"=SUM({amount_col}{start_row+1}:{amount_col}{current_row-1})"
        set_cell(ws, f"{amount_col}{current_row}", formula,
                 font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    current_row += 2

    return current_row


def setup_print_area(ws, last_col="G"):
    """设置打印区域和页面设置"""
    ws.page_setup.orientation = ws.ORIENTATION_PORTRAIT
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins.left = 0.5
    ws.page_margins.right = 0.5
    ws.page_margins.top = 0.7
    ws.page_margins.bottom = 0.7


# ==================== Word 工具函数 ====================

def create_docx_document(project_info=None, firm_name="会计师事务所"):
    """创建Word文档并设置基础样式"""
    doc = Document()

    # 设置默认字体
    style = doc.styles["Normal"]
    font = style.font
    font.name = FONT_NAME
    font.size = Pt(FONT_SIZE)
    style.element.rPr.rFonts.set(qn("w:eastAsia"), FONT_NAME)

    # 设置页边距
    for section in doc.sections:
        section.top_margin = Cm(2.54)
        section.bottom_margin = Cm(2.54)
        section.left_margin = Cm(3.18)
        section.right_margin = Cm(3.18)

    return doc


def add_docx_header_table(doc, index_code, project_info=None):
    """添加Word文档的标准表头"""
    table = doc.add_table(rows=4, cols=4)
    table.style = "Table Grid"

    # 第一行：被审核单位 + 索引号
    table.cell(0, 0).text = "被审核单位："
    table.cell(0, 1).text = project_info.get("unit_name", "") if project_info else ""
    table.cell(0, 2).text = "索引号："
    table.cell(0, 3).text = index_code

    # 第二行：建设项目名称 + 编制人
    table.cell(1, 0).text = "建设项目名称："
    table.cell(1, 1).text = project_info.get("project_name", "") if project_info else ""
    table.cell(2, 0).text = "编制人："
    table.cell(2, 1).text = project_info.get("preparer", "") if project_info else ""
    table.cell(2, 2).text = "日期："
    table.cell(2, 3).text = project_info.get("preparer_date", "") if project_info else ""

    # 第三行：截止日 + 复核人
    table.cell(3, 0).text = "财务报表截止日/期间："
    table.cell(3, 1).text = project_info.get("report_date", "") if project_info else ""
    table.cell(3, 2).text = "复核人："
    table.cell(3, 3).text = project_info.get("reviewer", "") if project_info else ""

    return table


def add_docx_program_table(doc, procedures):
    """添加审核程序表到Word文档"""
    table = doc.add_table(rows=1, cols=4)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER

    # 表头
    headers = ["序号", "审核程序", "执行情况说明", "审核工作底稿索引号"]
    for i, header in enumerate(headers):
        cell = table.rows[0].cells[i]
        cell.text = header
        for paragraph in cell.paragraphs:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER

    # 数据行
    for proc in procedures:
        row = table.add_row()
        row.cells[0].text = str(proc.get("序号", ""))
        row.cells[1].text = str(proc.get("审核程序", ""))
        row.cells[2].text = str(proc.get("执行情况说明", ""))
        row.cells[3].text = str(proc.get("底稿索引号", ""))

    return table


def save_workbook(wb, file_path):
    """保存Excel工作簿"""
    ensure_dir(os.path.dirname(file_path))
    wb.save(file_path)
    return file_path


def save_document(doc, file_path):
    """保存Word文档"""
    ensure_dir(os.path.dirname(file_path))
    doc.save(file_path)
    return file_path


def sum_cells(column, start, end):
    """Empty source ranges stay unknown instead of referring to the total itself."""
    return f"=SUM({column}{start}:{column}{end})" if end >= start else None
