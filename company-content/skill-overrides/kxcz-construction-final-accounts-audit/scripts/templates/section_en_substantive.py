"""
E-N 实质性程序工作底稿生成模块
覆盖 E项目批复 F概算执行 G资金来源 H资金使用 I资金结存 J建安结算 K决算报表 L资产交付 M尾工 N合规
"""
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from utils import *


def generate_e_project_approval(wb_path, project_info, data=None):
    """E 项目批复情况审核"""
    wb = Workbook()
    ws = wb.active
    ws.title = "项目批复程序表"
    set_column_widths(ws, {"A": 8, "B": 60, "C": 15, "D": 15, "E": 15, "F": 20, "G": 18})

    next_row = add_xlsx_header(ws, "项目批复情况审核程序表", project_info, "E")

    procedures = [
        {"序号": "1", "审核程序": "收集以下资料，并取得相关批文的复印件："},
        {"序号": "  1)", "审核程序": "建设项目项目建议书及批文"},
        {"序号": "  2)", "审核程序": "可行性研究报告及批文"},
        {"序号": "  3)", "审核程序": "初步设计（概算）及批文"},
        {"序号": "  4)", "审核程序": "国家发展和改革委员会下达的固定资产投资计划"},
        {"序号": "  5)", "审核程序": "建设项目选址意见书"},
        {"序号": "  6)", "审核程序": "环境影响评估报告书审核文件"},
        {"序号": "  7)", "审核程序": "水土保护方案审核文件"},
        {"序号": "  8)", "审核程序": "建设用地规划许可证"},
        {"序号": "  9)", "审核程序": "建设工程开（施）工许可证"},
        {"序号": "  10)", "审核程序": "建设用地征收、征用、划拨手续审批文件或土地使用权证"},
        {"序号": "  11)", "审核程序": "其他与工程相关的批复情况"},
        {"序号": "  12)", "审核程序": "在此基础上，提请客户填写基建程序执行情况调查表"},
        {"序号": "2", "审核程序": "检查上述资料，编制项目基建程序检查记录，分析判断建设项目程序上是否存在不合规事项。"},
        {"序号": "3", "审核程序": "需要追加的审核程序及主要内容如下："},
    ]

    next_row = add_program_table(ws, procedures, next_row, project_info, "E")
    add_audit_notes(ws, next_row + 1)

    # 第二个Sheet：基建程序检查记录
    ws2 = wb.create_sheet("基建程序检查记录")
    set_column_widths(ws2, {"A": 8, "B": 40, "C": 25, "D": 25, "E": 15, "F": 15, "G": 15})
    next_row2 = add_xlsx_header(ws2, "项目基建程序检查记录", project_info, "E-1")

    headers2 = ["序号", "基建程序事项", "应取得的文件/批文名称", "文件编号", "批准部门", "批准日期", "是否齐全"]
    for col_idx, header in enumerate(headers2):
        col_letter = get_column_letter(col_idx + 1)
        set_cell(ws2, f"{col_letter}{next_row2}", header, font=header_font, fill=header_fill, align=center_align, border=thin_border)

    # 填充批复数据
    approval_items = []
    if data and "approvals" in data:
        approval_items = data["approvals"]
    else:
        approval_items = [
            {"事项": "项目建议书", "文件": "项目建议书批文", "编号": "", "部门": "", "日期": "", "齐全": ""},
            {"事项": "可行性研究报告", "文件": "可研报告批文", "编号": "", "部门": "", "日期": "", "齐全": ""},
            {"事项": "初步设计概算", "文件": "初步设计概算批文", "编号": "", "部门": "", "日期": "", "齐全": ""},
            {"事项": "固定资产投资计划", "文件": "投资计划文件", "编号": "", "部门": "", "日期": "", "齐全": ""},
            {"事项": "选址意见书", "文件": "建设项目选址意见书", "编号": "", "部门": "", "日期": "", "齐全": ""},
            {"事项": "环评报告", "文件": "环境影响评估报告书", "编号": "", "部门": "", "日期": "", "齐全": ""},
            {"事项": "水保方案", "文件": "水土保护方案", "编号": "", "部门": "", "日期": "", "齐全": ""},
            {"事项": "用地规划", "文件": "建设用地规划许可证", "编号": "", "部门": "", "日期": "", "齐全": ""},
            {"事项": "施工许可", "文件": "建设工程施工许可证", "编号": "", "部门": "", "日期": "", "齐全": ""},
            {"事项": "用地手续", "文件": "土地使用权证", "编号": "", "部门": "", "日期": "", "齐全": ""},
        ]

    current_row = next_row2 + 1
    for i, item in enumerate(approval_items):
        set_cell(ws2, f"A{current_row}", i + 1, font=normal_font, align=center_align, border=thin_border)
        set_cell(ws2, f"B{current_row}", item.get("事项", ""), font=normal_font, align=left_align, border=thin_border)
        set_cell(ws2, f"C{current_row}", item.get("文件", ""), font=normal_font, align=left_align, border=thin_border)
        set_cell(ws2, f"D{current_row}", item.get("编号", ""), font=normal_font, align=center_align, border=thin_border)
        set_cell(ws2, f"E{current_row}", item.get("部门", ""), font=normal_font, align=center_align, border=thin_border)
        set_cell(ws2, f"F{current_row}", item.get("日期", ""), font=normal_font, align=center_align, border=thin_border)
        set_cell(ws2, f"G{current_row}", item.get("齐全", ""), font=normal_font, align=center_align, border=thin_border)
        current_row += 1

    setup_print_area(ws)
    setup_print_area(ws2)
    return save_workbook(wb, wb_path)


def generate_f_budget_execution(wb_path, project_info, data=None):
    """F 概算执行情况审核"""
    wb = Workbook()
    ws = wb.active
    ws.title = "概算执行程序表"
    set_column_widths(ws, {"A": 8, "B": 70, "C": 15, "D": 15, "E": 15, "F": 20, "G": 18})

    next_row = add_xlsx_header(ws, "概算执行情况审核程序表", project_info, "F")

    procedures = [
        {"序号": "1", "审核程序": "获取或编制概算执行情况比较表"},
        {"序号": "2", "审核程序": "获取建设单位对实际投资比概算超支或节约30%以上项目的差异说明；核实建设项目超概算的金额，分析原因，并审查有无概算外项目和提高建设标准、扩大建设规模的情况；审查弥补资金缺口的来源，有无挤占、挪用其他基建资金和专项资金的情况。"},
        {"序号": "3", "审核程序": "获取概算外项目增加项目和概算甩项项目的相关批文；核实概算调整的真实性和合法性，包括概算调整的原因、各项调整系数、设计变更和估算增加费用等。"},
        {"序号": "4", "审核程序": "获取其他概算变更文件资料。"},
        {"序号": "5", "审核程序": "需要追加的审核程序及主要内容如下："},
    ]
    next_row = add_program_table(ws, procedures, next_row, project_info, "F")
    add_audit_notes(ws, next_row + 1)

    # Sheet2: 概算执行情况比较表
    ws2 = wb.create_sheet("概算执行比较表")
    set_column_widths(ws2, {"A": 8, "B": 30, "C": 18, "D": 18, "E": 18, "F": 12, "G": 30})
    next_row2 = add_xlsx_header(ws2, "概算执行情况比较表", project_info, "F-1")

    headers2 = ["序号", "概算分项名称", "概算金额", "实际投资", "差异金额", "差异率", "差异原因说明"]
    for col_idx, header in enumerate(headers2):
        col_letter = get_column_letter(col_idx + 1)
        set_cell(ws2, f"{col_letter}{next_row2}", header, font=header_font, fill=header_fill, align=center_align, border=thin_border)

    budget_items = data.get("budget_items", []) if data else []
    if not budget_items:
        budget_items = [
            {"category": "建筑工程", "budget": 0, "actual": 0},
            {"category": "安装工程", "budget": 0, "actual": 0},
            {"category": "设备购置", "budget": 0, "actual": 0},
            {"category": "其他费用", "budget": 0, "actual": 0},
        ]

    current_row = next_row2 + 1
    data_start = current_row
    for i, item in enumerate(budget_items):
        budget = item.get("budget", 0)
        actual = item.get("actual", 0)
        row = i + 1
        set_cell(ws2, f"A{current_row}", row, font=normal_font, align=center_align, border=thin_border)
        set_cell(ws2, f"B{current_row}", item.get("category", ""), font=normal_font, align=left_align, border=thin_border)
        set_cell(ws2, f"C{current_row}", budget, font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws2, f"D{current_row}", actual, font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws2, f"E{current_row}", f"=D{current_row}-C{current_row}", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws2, f"F{current_row}", f"=IF(C{current_row}=0,0,E{current_row}/C{current_row})", font=normal_font, align=right_align, border=thin_border, number_format=PERCENT_FORMAT)
        set_cell(ws2, f"G{current_row}", item.get("variance_reason", ""), font=normal_font, align=left_align, border=thin_border)
        current_row += 1

    # 合计行
    set_cell(ws2, f"A{current_row}", "合计", font=bold_font, align=center_align, border=thin_border)
    set_cell(ws2, f"B{current_row}", "", font=normal_font, border=thin_border)
    set_cell(ws2, f"C{current_row}", sum_cells('C', data_start, current_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws2, f"D{current_row}", sum_cells('D', data_start, current_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws2, f"E{current_row}", sum_cells('E', data_start, current_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws2, f"F{current_row}", f"=IF(C{current_row}=0,0,E{current_row}/C{current_row})", font=bold_font, align=right_align, border=thin_border, number_format=PERCENT_FORMAT)
    set_cell(ws2, f"G{current_row}", "", font=normal_font, border=thin_border)

    setup_print_area(ws)
    setup_print_area(ws2)
    return save_workbook(wb, wb_path)


def generate_g_fund_source(wb_path, project_info, data=None):
    """G 建设资金来源情况审核（最复杂模块，含24个子表）"""
    wb = Workbook()

    # Sheet1: 目录
    ws_dir = wb.active
    ws_dir.title = "目录"
    set_column_widths(ws_dir, {"A": 8, "B": 35, "C": 15, "D": 12, "E": 12, "F": 12})
    next_row = add_xlsx_header(ws_dir, "建设资金来源情况审核目录表", project_info, "G")

    dir_items = [
        ("1", "项目拨款审核程序表", "G1"),
        ("2", "项目拨款审定表", "G1-1"),
        ("3", "项目拨款来源及到位情况明细表", "G1-2"),
        ("4", "项目资本审核程序表", "G2"),
        ("5", "项目资本审定表", "G2-1"),
        ("6", "项目资本检查情况表", "G2-2"),
        ("7", "项目资本公积审核程序表", "G3"),
        ("8", "项目资本公积审定表", "G3-1"),
        ("9", "项目资本公积检查情况表", "G3-2"),
        ("10", "上级拨入投资借款审核程序表", "G4"),
        ("11", "上级拨入投资借款审定表", "G4-1"),
        ("12", "上级拨入资金程序表", "G5"),
        ("13", "上级拨入资金审定表", "G5-1"),
        ("14", "上级拨入资金检查情况表", "G5-2"),
        ("15", "项目借款审核程序表", "G6"),
        ("16", "项目借款审定表", "G6-1"),
        ("17", "建设项目借款到位及偿还情况汇总表", "G6-2"),
        ("18", "项目借款检查情况表", "G6-3"),
        ("19", "项目借款资本化利息明细表", "G6-4"),
        ("20", "专门借款资本化测算表", "G6-4-1"),
        ("21", "一般借款资本化测算表", "G6-4-2"),
        ("22", "其他借款审核程序表", "G7"),
        ("23", "其他借款审定表", "G7-1"),
        ("24", "建设项目其他借款到位及偿还情况汇总表", "G7-2"),
    ]

    # 目录表头
    dir_header_row = next_row
    set_cell(ws_dir, f"A{dir_header_row}", "序号", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws_dir, f"B{dir_header_row}", "底稿目录", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    ws_dir.merge_cells(f"B{dir_header_row}:C{dir_header_row}")
    set_cell(ws_dir, f"D{dir_header_row}", "索引号", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws_dir, f"E{dir_header_row}", "具备", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws_dir, f"F{dir_header_row}", "不适用", font=header_font, fill=header_fill, align=center_align, border=thin_border)

    for i, (seq, name, idx) in enumerate(dir_items):
        r = dir_header_row + 1 + i
        set_cell(ws_dir, f"A{r}", seq, font=normal_font, align=center_align, border=thin_border)
        set_cell(ws_dir, f"B{r}", name, font=normal_font, align=left_align, border=thin_border)
        ws_dir.merge_cells(f"B{r}:C{r}")
        set_cell(ws_dir, f"D{r}", idx, font=normal_font, align=center_align, border=thin_border)
        set_cell(ws_dir, f"E{r}", "", font=normal_font, align=center_align, border=thin_border)
        set_cell(ws_dir, f"F{r}", "", font=normal_font, align=center_align, border=thin_border)

    # 生成关键子表
    _gen_g1_appropriation(ws=wb, project_info=project_info, data=data)
    _gen_g2_capital(ws=wb, project_info=project_info, data=data)
    _gen_g6_loans(ws=wb, project_info=project_info, data=data)

    setup_print_area(ws_dir)
    return save_workbook(wb, wb_path)


def _gen_g1_appropriation(ws, project_info, data):
    """G1 项目拨款"""
    g_data = data.get("appropriations", []) if data else []

    # Sheet: 项目拨款程序表
    ws1 = ws.create_sheet("G1项目拨款程序表")
    set_column_widths(ws1, {"A": 8, "B": 65, "C": 15, "D": 15, "E": 15, "F": 20, "G": 18})
    next_row = add_xlsx_header(ws1, "项目拨款审核程序表", project_info, "G1")
    procedures = [
        {"序号": "1", "审核程序": "取得或编制项目拨款明细表，检查是否与总账、明细账、报表相符，如存在不符，检查原因并调整。"},
        {"序号": "2", "审核程序": "查阅项目评估报告等立项文件，了解对项目资金来源要求，对照项目拨款的总账和明细账记录，检查各级政府拨款、项目自筹资金和劳务集资是否按规定及时、足额到位。"},
        {"序号": "3", "审核程序": "取得项目拨款明细账，针对记账凭证和所附原始凭证，执行以下审核步骤：\n(1) 审阅明细账、记账凭证的摘要栏和金额栏，检查是否有异常的项目\n(2) 核对记录凭证与所附原始凭证，检查所附原始凭证是否齐全\n(3) 对各级政府拨款，应审查资金拨入时银行进账单，与银行存款日记账和对账单对照\n(4) 对劳务集资，应审核入账依据是否真实、充分\n(5) 对自筹资金投入，应审核其投入时所附的原始依据"},
        {"序号": "4", "审核程序": "对明细账中出现借方的项目，应检查其记账凭证和原始凭证，查明对项目拨款的冲转是否合规。"},
        {"序号": "5", "审核程序": "检查项目拨款是否在财务报表及财务报表说明中进行了恰当的分类和充分的揭示。"},
        {"序号": "6", "审核程序": "对于项目拨款，逐笔检查相关凭证，填列资金来源及到位情况汇总表。"},
    ]
    next_row = add_program_table(ws1, procedures, next_row, project_info, "G1")
    add_audit_notes(ws1, next_row + 1)

    # Sheet: 项目拨款审定表
    ws2 = ws.create_sheet("G1-1项目拨款审定表")
    set_column_widths(ws2, {"A": 15, "B": 20, "C": 18, "D": 18, "E": 12, "F": 18, "G": 18, "H": 20})
    next_row2 = add_xlsx_header(ws2, "项目拨款审定表", project_info, "G1-1")

    # 审定表表头
    header_row = next_row2
    set_cell(ws2, f"A{header_row}", "资金性质", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws2, f"B{header_row}", "拨款单位", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws2, f"C{header_row}", "批复金额", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws2, f"D{header_row}", "账面金额", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws2, f"E{header_row}", "调整数", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws2, f"F{header_row}", "审定数（实际到位金额）", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws2, f"G{header_row}", "批复金额与实际到位数的差异", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws2, f"H{header_row}", "差异原因", font=header_font, fill=header_fill, align=center_align, border=thin_border)

    # 数据行
    data_start = header_row + 1
    for i, item in enumerate(g_data if g_data else [{}]):
        r = data_start + i
        set_cell(ws2, f"A{r}", item.get("fund_type", ""), font=normal_font, align=left_align, border=thin_border)
        set_cell(ws2, f"B{r}", item.get("approval_unit", ""), font=normal_font, align=left_align, border=thin_border)
        set_cell(ws2, f"C{r}", item.get("approved_amount", 0), font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws2, f"D{r}", item.get("book_amount", 0), font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws2, f"E{r}", item.get("adjustment", 0), font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws2, f"F{r}", f"=D{r}+E{r}", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws2, f"G{r}", f"=C{r}-F{r}", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws2, f"H{r}", item.get("variance_reason", ""), font=normal_font, align=left_align, border=thin_border)

    # 合计行
    total_row = data_start + max(len(g_data), 1)
    set_cell(ws2, f"A{total_row}", "合计", font=bold_font, align=center_align, border=thin_border)
    set_cell(ws2, f"B{total_row}", "", font=normal_font, border=thin_border)
    set_cell(ws2, f"C{total_row}", sum_cells('C', data_start, total_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws2, f"D{total_row}", sum_cells('D', data_start, total_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws2, f"E{total_row}", sum_cells('E', data_start, total_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws2, f"F{total_row}", sum_cells('F', data_start, total_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws2, f"G{total_row}", sum_cells('G', data_start, total_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws2, f"H{total_row}", "", font=normal_font, border=thin_border)

    add_audit_notes(ws2, total_row + 2)
    setup_print_area(ws1)
    setup_print_area(ws2)

    # Sheet: 项目拨款来源及到位情况明细表
    ws3 = ws.create_sheet("G1-2拨款到位明细表")
    set_column_widths(ws3, {"A": 18, "B": 18, "C": 22, "D": 12, "E": 12, "F": 18, "G": 22, "H": 8, "I": 8, "J": 8, "K": 8, "L": 8, "M": 8, "N": 6, "O": 8, "P": 8})
    next_row3 = add_xlsx_header(ws3, "项目拨款来源及到位情况明细表", project_info, "G1-2")

    header_row3 = next_row3
    set_cell(ws3, f"A{header_row3}", "资金来源", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"B{header_row3}", "拨款单位", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"C{header_row3}", "拨款单位开户行及账号", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"D{header_row3}", "收款日期", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"E{header_row3}", "凭证号", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"F{header_row3}", "金额（元）", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"G{header_row3}", "收款单位开户行及账号", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    for col_idx, label in enumerate(["1", "2", "3", "4", "5", "6", "..."]):
        col_letter = get_column_letter(8 + col_idx)
        set_cell(ws3, f"{col_letter}{header_row3}", label, font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"O{header_row3}", "附件", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"P{header_row3}", "索引号", font=header_font, fill=header_fill, align=center_align, border=thin_border)

    # 数据行
    current_row = header_row3 + 1
    for item in g_data:
        set_cell(ws3, f"A{current_row}", item.get("fund_type", ""), font=normal_font, align=left_align, border=thin_border)
        set_cell(ws3, f"B{current_row}", item.get("approval_unit", ""), font=normal_font, align=left_align, border=thin_border)
        set_cell(ws3, f"C{current_row}", item.get("bank_account", ""), font=normal_font, align=left_align, border=thin_border)
        set_cell(ws3, f"D{current_row}", item.get("arrival_date", ""), font=normal_font, align=center_align, border=thin_border)
        set_cell(ws3, f"E{current_row}", item.get("voucher_no", ""), font=normal_font, align=center_align, border=thin_border)
        set_cell(ws3, f"F{current_row}", item.get("book_amount", 0), font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws3, f"G{current_row}", "", font=normal_font, align=left_align, border=thin_border)
        for col_idx in range(7):
            col_letter = get_column_letter(8 + col_idx)
            set_cell(ws3, f"{col_letter}{current_row}", "", font=normal_font, align=center_align, border=thin_border)
        current_row += 1

    # 小计行
    if g_data:
        set_cell(ws3, f"A{current_row}", "小计", font=bold_font, align=center_align, border=thin_border)
        set_cell(ws3, f"F{current_row}", sum_cells('F', header_row3+1, current_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        current_row += 1

    # 总计行
    set_cell(ws3, f"A{current_row}", "总计", font=bold_font, align=center_align, border=thin_border)
    set_cell(ws3, f"F{current_row}", f"=F{current_row-1}" if g_data else None, font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    current_row += 2

    set_cell(ws3, f"A{current_row}", "检查内容说明：", font=normal_font, align=left_align)
    ws3.merge_cells(f"A{current_row}:G{current_row}")
    current_row += 1
    notes = [
        "1、原始凭证内容完整",
        "2、记账凭证与原始凭证内容金额相符",
        "3、账务处理正确",
        "4、记录于恰当的会计期间",
        "5、有授权审批",
        "6、账证的内容、金额相符",
    ]
    for note in notes:
        set_cell(ws3, f"A{current_row}", note, font=normal_font, align=left_align)
        ws3.merge_cells(f"A{current_row}:G{current_row}")
        current_row += 1

    setup_print_area(ws3)


def _gen_g2_capital(ws, project_info, data):
    """G2 项目资本"""
    c_data = data.get("capitals", []) if data else []

    ws1 = ws.create_sheet("G2项目资本审定表")
    set_column_widths(ws1, {"A": 20, "B": 18, "C": 15, "D": 12, "E": 18, "F": 18, "G": 18, "H": 20})
    next_row = add_xlsx_header(ws1, "项目资本审定表", project_info, "G2-1")

    header_row = next_row
    headers = ["投资单位名称", "金额", "审核调整", "审核工作底稿索引号", "审定数", "合同或协议规定金额", "实际投入与合同规定金额的差额", "差异原因"]
    for col_idx, header in enumerate(headers):
        col_letter = get_column_letter(col_idx + 1)
        set_cell(ws1, f"{col_letter}{header_row}", header, font=header_font, fill=header_fill, align=center_align, border=thin_border)

    data_start = header_row + 1
    for i, item in enumerate(c_data if c_data else [{}]):
        r = data_start + i
        set_cell(ws1, f"A{r}", item.get("investor", ""), font=normal_font, align=left_align, border=thin_border)
        set_cell(ws1, f"B{r}", item.get("amount", 0), font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws1, f"C{r}", item.get("adjustment", 0), font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws1, f"D{r}", "", font=normal_font, align=center_align, border=thin_border)
        set_cell(ws1, f"E{r}", f"=B{r}+C{r}", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws1, f"F{r}", item.get("contract_amount", 0), font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws1, f"G{r}", f"=E{r}-F{r}", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws1, f"H{r}", item.get("variance_reason", ""), font=normal_font, align=left_align, border=thin_border)

    total_row = data_start + max(len(c_data), 1)
    set_cell(ws1, f"A{total_row}", "合计", font=bold_font, align=center_align, border=thin_border)
    set_cell(ws1, f"B{total_row}", sum_cells('B', data_start, total_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws1, f"C{total_row}", sum_cells('C', data_start, total_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws1, f"D{total_row}", "", font=normal_font, border=thin_border)
    set_cell(ws1, f"E{total_row}", sum_cells('E', data_start, total_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws1, f"F{total_row}", sum_cells('F', data_start, total_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws1, f"G{total_row}", sum_cells('G', data_start, total_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws1, f"H{total_row}", "", font=normal_font, border=thin_border)

    add_audit_notes(ws1, total_row + 2)
    setup_print_area(ws1)


def _gen_g6_loans(ws, project_info, data):
    """G6 项目借款（含利息资本化）"""
    l_data = data.get("loans", []) if data else []

    ws1 = ws.create_sheet("G6-1项目借款审定表")
    set_column_widths(ws1, {"A": 20, "B": 22, "C": 12, "D": 15, "E": 8, "F": 15, "G": 12, "H": 15, "I": 15, "J": 15, "K": 15, "L": 15})
    next_row = add_xlsx_header(ws1, "项目借款审定表", project_info, "G6-1")

    header_row = next_row
    headers = ["合同编号", "贷款银行", "借款类型", "借款本金", "利率", "实际到位金额", "已偿还金额", "利息支出", "资本化利息", "费用化利息", "资本化起始日", "资本化停止日"]
    for col_idx, header in enumerate(headers):
        col_letter = get_column_letter(col_idx + 1)
        set_cell(ws1, f"{col_letter}{header_row}", header, font=header_font, fill=header_fill, align=center_align, border=thin_border)

    data_start = header_row + 1
    for i, item in enumerate(l_data if l_data else [{}]):
        r = data_start + i
        set_cell(ws1, f"A{r}", item.get("contract_no", ""), font=normal_font, align=center_align, border=thin_border)
        set_cell(ws1, f"B{r}", item.get("lender", ""), font=normal_font, align=left_align, border=thin_border)
        set_cell(ws1, f"C{r}", item.get("loan_type", ""), font=normal_font, align=center_align, border=thin_border)
        set_cell(ws1, f"D{r}", item.get("principal", 0), font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws1, f"E{r}", item.get("interest_rate", 0), font=normal_font, align=right_align, border=thin_border, number_format=PERCENT_FORMAT)
        set_cell(ws1, f"F{r}", item.get("arrived_amount", 0), font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws1, f"G{r}", item.get("repaid_amount", 0), font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws1, f"H{r}", item.get("interest_expense", 0), font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws1, f"I{r}", item.get("capitalized_interest", 0), font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws1, f"J{r}", f"=H{r}-I{r}", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws1, f"K{r}", item.get("capitalization_start", ""), font=normal_font, align=center_align, border=thin_border)
        set_cell(ws1, f"L{r}", item.get("capitalization_stop", ""), font=normal_font, align=center_align, border=thin_border)

    total_row = data_start + max(len(l_data), 1)
    set_cell(ws1, f"A{total_row}", "合计", font=bold_font, align=center_align, border=thin_border)
    for col_letter in ["D", "F", "G", "H", "I", "J"]:
        set_cell(ws1, f"{col_letter}{total_row}", sum_cells(col_letter, data_start, total_row-1),
                 font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)

    add_audit_notes(ws1, total_row + 2)
    setup_print_area(ws1)


def generate_h_fund_usage(wb_path, project_info, data=None):
    """H 建设资金使用情况审核"""
    wb = Workbook()
    ws = wb.active
    ws.title = "资金使用程序表"
    set_column_widths(ws, {"A": 8, "B": 70, "C": 15, "D": 15, "E": 15, "F": 20, "G": 18})

    next_row = add_xlsx_header(ws, "建设资金使用情况审核程序表", project_info, "H")

    procedures = [
        {"序号": "1", "审核程序": "取得或编制建设资金使用明细表，检查是否与总账、明细账、报表相符，如存在不符，检查原因并调整。"},
        {"序号": "2", "审核程序": "对建安投资支出，获取工程结算审核报告，核对账面金额与审核报告金额是否一致。"},
        {"序号": "3", "审核程序": "对设备投资支出，检查设备采购合同、发票、验收单等原始凭证，验证设备入账金额的正确性。"},
        {"序号": "4", "审核程序": "对待摊投资支出，检查各项待摊费用的发生凭证，验证分摊方法和分摊比例的合理性。"},
        {"序号": "5", "审核程序": "对其他投资支出，检查各项其他投资的发生依据和凭证。"},
        {"序号": "6", "审核程序": "检查资金使用是否在财务报表及财务报表说明中进行了恰当的分类和充分的揭示。"},
        {"序号": "7", "审核程序": "需要追加的审核程序及主要内容如下："},
    ]
    next_row = add_program_table(ws, procedures, next_row, project_info, "H")
    add_audit_notes(ws, next_row + 1)

    # Sheet2: 资金使用审定表
    ws2 = wb.create_sheet("资金使用审定表")
    set_column_widths(ws2, {"A": 12, "B": 30, "C": 20, "D": 18, "E": 12, "F": 18, "G": 25})
    next_row2 = add_xlsx_header(ws2, "建设资金使用审定表", project_info, "H-1")

    headers2 = ["投资类别", "项目/内容", "账面金额", "审核调整", "审定数", "差异原因"]
    for col_idx, header in enumerate(headers2):
        col_letter = get_column_letter(col_idx + 1)
        set_cell(ws2, f"{col_letter}{next_row2}", header, font=header_font, fill=header_fill, align=center_align, border=thin_border)

    expenditure_data = data.get("expenditures", {}) if data else {}
    current_row = next_row2 + 1
    categories = [
        ("建安投资", expenditure_data.get("building_investment", [])),
        ("设备投资", expenditure_data.get("equipment_investment", [])),
        ("待摊投资", expenditure_data.get("deferred_investment", [])),
        ("其他投资", expenditure_data.get("other_investment", [])),
    ]

    for cat_name, items in categories:
        for item in items:
            set_cell(ws2, f"A{current_row}", cat_name, font=normal_font, align=center_align, border=thin_border)
            if cat_name == "建安投资":
                set_cell(ws2, f"B{current_row}", item.get("contract_name", ""), font=normal_font, align=left_align, border=thin_border)
            elif cat_name == "设备投资":
                set_cell(ws2, f"B{current_row}", item.get("equipment_name", ""), font=normal_font, align=left_align, border=thin_border)
            else:
                set_cell(ws2, f"B{current_row}", item.get("category", ""), font=normal_font, align=left_align, border=thin_border)
            set_cell(ws2, f"C{current_row}", item.get("book_amount", 0), font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
            set_cell(ws2, f"D{current_row}", item.get("adjusted_amount", 0) - item.get("book_amount", 0) if "adjusted_amount" in item else 0, font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
            set_cell(ws2, f"E{current_row}", f"=C{current_row}+D{current_row}", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
            set_cell(ws2, f"F{current_row}", "", font=normal_font, align=left_align, border=thin_border)
            current_row += 1

    # 合计行
    set_cell(ws2, f"A{current_row}", "合计", font=bold_font, align=center_align, border=thin_border)
    set_cell(ws2, f"B{current_row}", "", font=normal_font, border=thin_border)
    set_cell(ws2, f"C{current_row}", sum_cells('C', next_row2+1, current_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws2, f"D{current_row}", sum_cells('D', next_row2+1, current_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws2, f"E{current_row}", sum_cells('E', next_row2+1, current_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws2, f"F{current_row}", "", font=normal_font, border=thin_border)

    setup_print_area(ws)
    setup_print_area(ws2)
    return save_workbook(wb, wb_path)


def generate_j_settlement(wb_path, project_info, data=None):
    """J 建筑安装工程结算审核"""
    wb = Workbook()

    # Sheet1: 程序表
    ws1 = wb.active
    ws1.title = "建安结算程序表"
    set_column_widths(ws1, {"A": 8, "B": 70, "C": 15, "D": 15, "E": 15, "F": 20, "G": 18})
    next_row = add_xlsx_header(ws1, "建筑安装工程结算审核程序表", project_info, "J")

    procedures = [
        {"序号": "1", "审核程序": "获取工程造价审核报告及造价咨询单位资质证书，了解造价咨询单位信用情况，形式审核咨询报告的合法性及真实性。"},
        {"序号": "2", "审核程序": "检查会计记录是否按照审核结果调整账目，编制会计检查记录。"},
        {"序号": "3", "审核程序": "核对相关工程成本科目余额是否与审核结果一致，编制工程项目会计记录金额与造价审核报告核对表，根据项目具体情况进行抽查或者全面核对。对不一致部分要查明原因，进行调整。"},
        {"序号": "4", "审核程序": "如果没有工程结算审核报告或不能采信工程结算审核报告结果，则应当提请被审核单位重新聘请经我方认可的造价咨询单位对工程结算情况进行审核，并出具审核报告。"},
    ]
    next_row = add_program_table(ws1, procedures, next_row, project_info, "J")
    add_audit_notes(ws1, next_row + 1)

    # Sheet2: 核对表
    ws2 = wb.create_sheet("J1会计与造价核对表")
    set_column_widths(ws2, {"A": 15, "B": 30, "C": 20, "D": 18, "E": 18, "F": 15, "G": 25, "H": 15})
    next_row2 = add_xlsx_header(ws2, "工程项目会计记录金额与造价审核报告核对表", project_info, "J1")

    headers2 = ["合同编号", "合同名称", "施工单位", "财务账面结算金额", "造价审定金额", "差额", "备注", "报告编号"]
    for col_idx, header in enumerate(headers2):
        col_letter = get_column_letter(col_idx + 1)
        set_cell(ws2, f"{col_letter}{next_row2}", header, font=header_font, fill=header_fill, align=center_align, border=thin_border)

    s_data = data.get("settlements", []) if data else []
    current_row = next_row2 + 1
    data_start = current_row
    for item in s_data if s_data else [{}]:
        set_cell(ws2, f"A{current_row}", item.get("contract_no", ""), font=normal_font, align=center_align, border=thin_border)
        set_cell(ws2, f"B{current_row}", item.get("contract_name", ""), font=normal_font, align=left_align, border=thin_border)
        set_cell(ws2, f"C{current_row}", item.get("contractor", ""), font=normal_font, align=left_align, border=thin_border)
        set_cell(ws2, f"D{current_row}", item.get("book_amount", 0), font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws2, f"E{current_row}", item.get("verified_amount", 0), font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws2, f"F{current_row}", f"=D{current_row}-E{current_row}", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws2, f"G{current_row}", item.get("remark", ""), font=normal_font, align=left_align, border=thin_border)
        set_cell(ws2, f"H{current_row}", item.get("report_no", ""), font=normal_font, align=center_align, border=thin_border)
        current_row += 1

    # 合计行
    total_row = current_row
    set_cell(ws2, f"A{total_row}", "合计", font=bold_font, align=center_align, border=thin_border)
    for col_letter in ["D", "E", "F"]:
        set_cell(ws2, f"{col_letter}{total_row}", sum_cells(col_letter, data_start, total_row-1),
                 font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)

    setup_print_area(ws1)
    setup_print_area(ws2)
    return save_workbook(wb, wb_path)


def generate_l_asset_delivery(wb_path, project_info, data=None):
    """L 资产交付使用情况审核（含10个子表）"""
    wb = Workbook()

    # Sheet1: 目录
    ws_dir = wb.active
    ws_dir.title = "目录"
    set_column_widths(ws_dir, {"A": 8, "B": 35, "C": 15, "D": 12, "E": 12, "F": 12})
    next_row = add_xlsx_header(ws_dir, "资产交付使用情况审核目录表", project_info, "L")

    dir_items = [
        ("1", "交付使用资产程序表", "L0"),
        ("2", "移交资产总表", "L1"),
        ("3", "房屋、建筑物明细表", "L1-2"),
        ("4", "需要安装设备明细表", "L1-3"),
        ("5", "不需要安装设备明细表", "L1-4"),
        ("6", "无形资产明细表", "L1-5"),
        ("7", "长期待摊费用（递延资产）明细表", "L1-6"),
        ("8", "交付使用数量检查表", "L1-7"),
        ("9", "土地（海域）使用权现场踏勘记录", "L1-8"),
    ]

    dir_header = next_row
    set_cell(ws_dir, f"A{dir_header}", "序号", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws_dir, f"B{dir_header}", "底稿目录", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    ws_dir.merge_cells(f"B{dir_header}:C{dir_header}")
    set_cell(ws_dir, f"D{dir_header}", "索引号", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws_dir, f"E{dir_header}", "具备", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws_dir, f"F{dir_header}", "不适用", font=header_font, fill=header_fill, align=center_align, border=thin_border)

    for i, (seq, name, idx) in enumerate(dir_items):
        r = dir_header + 1 + i
        set_cell(ws_dir, f"A{r}", seq, font=normal_font, align=center_align, border=thin_border)
        set_cell(ws_dir, f"B{r}", name, font=normal_font, align=left_align, border=thin_border)
        ws_dir.merge_cells(f"B{r}:C{r}")
        set_cell(ws_dir, f"D{r}", idx, font=normal_font, align=center_align, border=thin_border)
        set_cell(ws_dir, f"E{r}", "", font=normal_font, align=center_align, border=thin_border)
        set_cell(ws_dir, f"F{r}", "", font=normal_font, align=center_align, border=thin_border)

    # Sheet2: 交付使用资产程序表
    ws2 = wb.create_sheet("L0交付使用程序表")
    set_column_widths(ws2, {"A": 8, "B": 70, "C": 15, "D": 15, "E": 15, "F": 20, "G": 18})
    next_row2 = add_xlsx_header(ws2, "交付使用资产程序表", project_info, "L0")

    procedures = [
        {"序号": "1", "审核程序": "取得或编制交付使用资产明细表，检查是否与总账、明细账、报表相符，如存在不符，检查原因并调整。"},
        {"序号": "2", "审核程序": "对照交付使用资产明细账，取得当年新增项目办理资产交付使用的所有资料，包括：竣工报告、监理报告、验收报告、资产交接清单等，检查交付使用资产是否符合交付条件，交付手续是否完备。"},
        {"序号": "3", "审核程序": "取得资产交接清单，检查：(1) 是否与原在建工程所反映资产构成相符；(2) 各项资产入账金额是否与相应在建工程决算数相符；(3) 是否与在建工程总账、明细账相符"},
        {"序号": "4", "审核程序": "取得工程决算资料，对照建安投资、设备投资、待摊费用和其他投资明细账，检查交付使用资产成本计算的正确性。"},
        {"序号": "5", "审核程序": "如果实行投资借款体制，检查是否在年初建新账时，冲转用投资借款形成的交付使用资产。"},
        {"序号": "6", "审核程序": "检查交付使用资产在财务报表及财务报表说明中进行了恰当的分类和充分的揭示。"},
    ]
    next_row2 = add_program_table(ws2, procedures, next_row2, project_info, "L0")
    add_audit_notes(ws2, next_row2 + 1)

    # Sheet3: 移交资产总表
    ws3 = wb.create_sheet("L1移交资产总表")
    set_column_widths(ws3, {"A": 6, "B": 20, "C": 15, "D": 15, "E": 15, "F": 12, "G": 12, "H": 12, "I": 18, "J": 15})
    next_row3 = add_xlsx_header(ws3, "移交资产总表", project_info, "L1")

    header_row = next_row3
    set_cell(ws3, f"A{header_row}", "栏目 行次", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"B{header_row}", "资产名称", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"C{header_row}", "建筑工程", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"D{header_row}", "设备购置", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"E{header_row}", "设备基座价值", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"F{header_row}", "安装工程", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"G{header_row}", "摊入费用", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"H{header_row}", "直接形成的资产", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"I{header_row}", "可以抵扣的增值税进项税", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"J{header_row}", "移交资产合计", font=header_font, fill=header_fill, align=center_align, border=thin_border)

    # 数据行
    delivered = data.get("delivered_assets", {}) if data else {}
    current_row = header_row + 1

    # 固定资产行
    set_cell(ws3, f"A{current_row}", "一", font=bold_font, align=center_align, border=thin_border)
    set_cell(ws3, f"B{current_row}", "固定资产", font=bold_font, align=left_align, border=thin_border)
    fixed_start = current_row + 1
    fixed_end = fixed_start + 2  # 3 sub-rows

    # 1 房屋建筑物
    current_row += 1
    set_cell(ws3, f"A{current_row}", "1", font=normal_font, align=center_align, border=thin_border)
    set_cell(ws3, f"B{current_row}", "房屋、建筑物", font=normal_font, align=left_align, border=thin_border)
    for col in "CDEFGHIJ":
        set_cell(ws3, f"{col}{current_row}", "", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws3, f"J{current_row}", f"=SUM(C{current_row}:H{current_row})", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    building_row = current_row

    # 3 需安装设备
    current_row += 1
    set_cell(ws3, f"A{current_row}", "3", font=normal_font, align=center_align, border=thin_border)
    set_cell(ws3, f"B{current_row}", "需安装的机械设备", font=normal_font, align=left_align, border=thin_border)
    for col in "CDEFGHIJ":
        set_cell(ws3, f"{col}{current_row}", "", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws3, f"J{current_row}", f"=SUM(C{current_row}:H{current_row})", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    installed_row = current_row

    # 4 不需安装设备
    current_row += 1
    set_cell(ws3, f"A{current_row}", "4", font=normal_font, align=center_align, border=thin_border)
    set_cell(ws3, f"B{current_row}", "不需要安装的机械设备", font=normal_font, align=left_align, border=thin_border)
    for col in "CDEFGHIJ":
        set_cell(ws3, f"{col}{current_row}", "", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws3, f"J{current_row}", f"=SUM(C{current_row}:H{current_row})", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)

    # 固定资产合计
    current_row = fixed_start + 3
    set_cell(ws3, f"A{current_row}", "二", font=bold_font, align=center_align, border=thin_border)
    set_cell(ws3, f"B{current_row}", "流动资产", font=bold_font, align=left_align, border=thin_border)
    for col in "CDEFGHIJ":
        set_cell(ws3, f"{col}{current_row}", "", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)

    # 1 工器具
    current_row += 1
    set_cell(ws3, f"A{current_row}", "1", font=normal_font, align=center_align, border=thin_border)
    set_cell(ws3, f"B{current_row}", "工器具", font=normal_font, align=left_align, border=thin_border)
    for col in "CDEFGHIJ":
        set_cell(ws3, f"{col}{current_row}", "", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws3, f"J{current_row}", f"=SUM(C{current_row}:H{current_row})", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)

    # 三 无形资产
    current_row += 1
    set_cell(ws3, f"A{current_row}", "三", font=bold_font, align=center_align, border=thin_border)
    set_cell(ws3, f"B{current_row}", "无形资产", font=normal_font, align=left_align, border=thin_border)
    for col in "CDEFGHIJ":
        set_cell(ws3, f"{col}{current_row}", "", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws3, f"J{current_row}", f"=SUM(C{current_row}:H{current_row})", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)

    # 四 长期待摊费用
    current_row += 1
    set_cell(ws3, f"A{current_row}", "四", font=bold_font, align=center_align, border=thin_border)
    set_cell(ws3, f"B{current_row}", "长期待摊费用", font=normal_font, align=left_align, border=thin_border)
    for col in "CDEFGHIJ":
        set_cell(ws3, f"{col}{current_row}", "", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws3, f"J{current_row}", f"=SUM(C{current_row}:H{current_row})", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)

    # 五 可以抵扣的增值税进项税
    current_row += 1
    set_cell(ws3, f"A{current_row}", "五", font=bold_font, align=center_align, border=thin_border)
    set_cell(ws3, f"B{current_row}", "可以抵扣的增值税进项税", font=normal_font, align=left_align, border=thin_border)
    for col in "CDEFGHIJ":
        set_cell(ws3, f"{col}{current_row}", "", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws3, f"J{current_row}", f"=SUM(C{current_row}:H{current_row})", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)

    # 总计行
    current_row += 1
    total_row = current_row
    set_cell(ws3, f"A{total_row}", "总计", font=bold_font, align=center_align, border=thin_border)
    set_cell(ws3, f"B{total_row}", "", font=normal_font, border=thin_border)
    data_start = header_row + 1
    for col in "CDEFGHIJ":
        set_cell(ws3, f"{col}{total_row}", sum_cells(col, data_start, total_row-1),
                 font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)

    setup_print_area(ws_dir)
    setup_print_area(ws2)
    setup_print_area(ws3)
    return save_workbook(wb, wb_path)
