"""
B/C/D/A/O 区工作底稿生成模块
- B 初步业务活动
- C 风险评估
- D 内控测试
- A 业务完成阶段
- O 档案信息
"""
import os
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from docx import Document
from docx.shared import Pt, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils import *


# ==================== B 区: 初步业务活动 ====================

def generate_b_section(output_dir, project_info, data=None):
    """生成B区全部底稿"""
    ensure_dir(output_dir)
    results = []

    # B3 业务承接评价表
    b3_path = os.path.join(output_dir, "B3 业务承接评价表.xlsx")
    wb = Workbook()
    ws = wb.active
    ws.title = "业务承接评价表"
    set_column_widths(ws, {"A": 8, "B": 50, "C": 15, "D": 15, "E": 15, "F": 20, "G": 18})
    next_row = add_xlsx_header(ws, "业务承接评价表", project_info, "B3")

    items = [
        ("1", "被审核单位基本情况"),
        ("2", "建设项目基本情况"),
        ("3", "被审核单位管理层的诚信度"),
        ("4", "被审核单位的内部控制情况"),
        ("5", "项目复杂性及风险程度"),
        ("6", "项目审计所需人员及时间"),
        ("7", "事务所的胜任能力评估"),
        ("8", "独立性评估结果"),
        ("9", "业务承接结论"),
    ]
    header_row = next_row
    set_cell(ws, f"A{header_row}", "序号", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws, f"B{header_row}", "评价内容", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    ws.merge_cells(f"B{header_row}:D{header_row}")
    set_cell(ws, f"E{header_row}", "评价结果", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws, f"F{header_row}", "备注", font=header_font, fill=header_fill, align=center_align, border=thin_border)

    for i, (seq, content) in enumerate(items):
        r = header_row + 1 + i
        set_cell(ws, f"A{r}", seq, font=normal_font, align=center_align, border=thin_border)
        set_cell(ws, f"B{r}", content, font=normal_font, align=left_align, border=thin_border)
        ws.merge_cells(f"B{r}:D{r}")
        for col in "BCD":
            ws[f"{col}{r}"].border = thin_border
        set_cell(ws, f"E{r}", "", font=normal_font, align=left_align, border=thin_border)
        set_cell(ws, f"F{r}", "", font=normal_font, align=left_align, border=thin_border)

    setup_print_area(ws)
    save_workbook(wb, b3_path)
    results.append(b3_path)

    # B5 业务风险分类判断底稿
    b5_path = os.path.join(output_dir, "B5 业务风险分类判断底稿.xlsx")
    wb5 = Workbook()
    ws5 = wb5.active
    ws5.title = "业务风险判断"
    set_column_widths(ws5, {"A": 8, "B": 40, "C": 20, "D": 20, "E": 15, "F": 20, "G": 18})
    next_row5 = add_xlsx_header(ws5, "业务风险分类判断底稿", project_info, "B5")

    risk_items = [
        ("1", "项目类型风险", "是否为高风险项目类型（如政府投资大型项目）"),
        ("2", "规模风险", "项目概算金额是否超过重大性水平"),
        ("3", "复杂程度风险", "项目是否涉及复杂的工程结构或多方参与"),
        ("4", "内控风险", "被审核单位内部控制制度是否健全有效"),
        ("5", "人员风险", "关键管理人员是否有诚信问题"),
        ("6", "时间风险", "审核时间是否充足"),
        ("7", "独立性风险", "是否存在影响独立性的因素"),
    ]
    header_row5 = next_row5
    set_cell(ws5, f"A{header_row5}", "序号", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws5, f"B{header_row5}", "风险因素", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    ws5.merge_cells(f"B{header_row5}:D{header_row5}")
    set_cell(ws5, f"E{header_row5}", "风险等级", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws5, f"F{header_row5}", "应对措施", font=header_font, fill=header_fill, align=center_align, border=thin_border)

    for i, (seq, factor, desc) in enumerate(risk_items):
        r = header_row5 + 1 + i
        set_cell(ws5, f"A{r}", seq, font=normal_font, align=center_align, border=thin_border)
        set_cell(ws5, f"B{r}", factor, font=normal_font, align=left_align, border=thin_border)
        ws5.merge_cells(f"B{r}:D{r}")
        for col in "BCD":
            ws5[f"{col}{r}"].border = thin_border
        set_cell(ws5, f"E{r}", "", font=normal_font, align=center_align, border=thin_border)
        set_cell(ws5, f"F{r}", "", font=normal_font, align=left_align, border=thin_border)

    setup_print_area(ws5)
    save_workbook(wb5, b5_path)
    results.append(b5_path)

    # B10 业务约定书 (Word)
    b10_path = os.path.join(output_dir, "B10 业务约定书.docx")
    doc = create_docx_document(project_info, project_info.get("firm_name", "会计师事务所"))
    doc.add_heading("竣工决算审核业务约定书", level=1)
    doc.add_paragraph(f"甲方（委托方）：{project_info.get('unit_name', '')}")
    doc.add_paragraph(f"乙方（受托方）：{project_info.get('firm_name', '会计师事务所')}")
    doc.add_paragraph("")
    doc.add_paragraph("兹由甲方委托乙方对以下建设项目进行竣工财务决算审核，经双方协商，达成以下协议：")
    doc.add_paragraph("")
    doc.add_heading("一、审核范围", level=2)
    doc.add_paragraph(f"建设项目名称：{project_info.get('project_name', '')}")
    doc.add_paragraph(f"财务报表截止日/期间：{project_info.get('report_date', '')}")
    doc.add_paragraph("审核范围包括：项目批复情况、概算执行情况、建设资金来源与使用情况、建筑安装工程结算、竣工财务决算报表编制、资产交付使用情况、尾工情况及建设项目合规定性等。")
    doc.add_heading("二、审核依据", level=2)
    doc.add_paragraph("1. 《中国注册会计师审计准则》")
    doc.add_paragraph("2. 《基本建设财务规则》（财政部令第81号）")
    doc.add_paragraph("3. 《基本建设项目竣工财务决算管理暂行办法》（财建[2016]503号）")
    doc.add_paragraph("4. 相关会计制度及国家其他有关规定")
    doc.add_heading("三、双方责任", level=2)
    doc.add_paragraph("（一）甲方责任：")
    doc.add_paragraph("1. 及时提供审核所需的全部财务及会计记录、工程决算资料、合同及其他有关资料。")
    doc.add_paragraph("2. 对所提供资料的真实性、完整性、合法性负责。")
    doc.add_paragraph("3. 对乙方在审核过程中需要了解的情况予以充分配合。")
    doc.add_paragraph("（二）乙方责任：")
    doc.add_paragraph("1. 按照审计准则和有关规定实施审核工作，出具审核报告。")
    doc.add_paragraph("2. 对在执行业务过程中获知的甲方商业秘密予以保密。")
    doc.add_heading("四、审核费用", level=2)
    doc.add_paragraph("本次审核费用为人民币______元（含税），甲方应在审核报告出具后______日内支付。")
    doc.add_heading("五、其他约定", level=2)
    doc.add_paragraph("1. 本约定书自双方签字盖章之日起生效。")
    doc.add_paragraph("2. 本约定书一式两份，双方各执一份，具有同等法律效力。")
    doc.add_paragraph("")
    doc.add_paragraph("甲方（盖章）：                          乙方（盖章）：")
    doc.add_paragraph("")
    doc.add_paragraph("法定代表人/授权代表：                  法定代表人/授权代表：")
    doc.add_paragraph("")
    doc.add_paragraph("日期：    年    月    日               日期：    年    月    日")
    save_document(doc, b10_path)
    results.append(b10_path)

    # B11 资料清单 (Word)
    b11_path = os.path.join(output_dir, "B11 竣工决算审核需提供的资料清单.docx")
    doc11 = create_docx_document(project_info)
    doc11.add_heading("竣工决算审核需提供的资料清单", level=1)
    add_docx_header_table(doc11, "B11", project_info)
    doc11.add_paragraph("")

    materials = [
        ("一、项目立项及审批资料", [
            "1. 项目建议书及批文",
            "2. 可行性研究报告及批文",
            "3. 初步设计（概算）及批文",
            "4. 固定资产投资计划",
            "5. 其他与工程相关的批复文件",
        ]),
        ("二、建设管理资料", [
            "1. 建设单位组织结构图及职责制度",
            "2. 招标投标文件及评标报告",
            "3. 建设工程合同（施工、设计、监理、采购等）",
            "4. 建设工程规划许可证、施工许可证",
            "5. 竣工验收报告",
        ]),
        ("三、财务资料", [
            "1. 基建会计账簿（总账、明细账）",
            "2. 会计凭证",
            "3. 银行对账单及余额调节表",
            "4. 概算执行情况表",
            "5. 建设资金来源及到位情况明细",
            "6. 工程结算资料及造价审核报告",
            "7. 竣工财务决算报表",
            "8. 资产交付使用清单",
        ]),
        ("四、其他资料", [
            "1. 土地使用权证",
            "2. 环境影响评估报告书",
            "3. 水土保护方案审核文件",
            "4. 项目变更设计文件",
            "5. 尾工工程资料",
        ]),
    ]
    for section_title, items in materials:
        doc11.add_heading(section_title, level=2)
        for item in items:
            doc11.add_paragraph(item, style="List Bullet")
    save_document(doc11, b11_path)
    results.append(b11_path)

    return results


# ==================== C 区: 风险评估 ====================

def generate_c_section(output_dir, project_info, data=None):
    """生成C区全部底稿"""
    ensure_dir(output_dir)
    results = []

    # C1 被审核单位基本情况调查表
    c1_path = os.path.join(output_dir, "C1 被审核单位基本情况调查表.xlsx")
    wb = Workbook()
    ws = wb.active
    ws.title = "C1单位基本情况表"
    set_column_widths(ws, {"A": 8, "B": 50, "C": 15, "D": 15, "E": 15, "F": 20, "G": 18})
    next_row = add_xlsx_header(ws, "被审核单位基本情况调查表", project_info, "C1")

    header_row = next_row
    set_cell(ws, f"A{header_row}", "调查内容", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    ws.merge_cells(f"A{header_row}:D{header_row}")
    set_cell(ws, f"E{header_row}", "调查的结果及索引", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    ws.merge_cells(f"E{header_row}:G{header_row}")

    items = [
        "1、被审核单位概况",
        "1.1 被审核单位类型",
        "1.2 成立日期",
        "1.3 组织结构",
        "1.4 所有制性质",
        "1.5 治理结构",
        "2、业主（管理层）的诚信度",
        "2.1 业主（管理层）是否作出过重大的错误陈述",
        "2.2 以往审核中向业主（管理层）获取信息是否存在困难",
        "2.3 从前任注册会计师、供应商、客户、律师、监管部门等获取的信息",
        "2.4 业主（管理层）是否充分了解其对竣工决算报告真实性、完整性应当承担的责任",
        "3、审核范围的限制",
        "3.1 业主（管理层）是否对审核范围施加限制",
        "3.2 审核工作是否存在时间压力",
        "3.3 注册会计师是否可以实施替代程序以克服上述范围限制",
        "4、内部控制",
        "4.1 是否存在导致业主（管理层）歪曲竣工决算报告的情形",
        "4.2 业主（管理层）的控制意识",
        "4.2.1 业主（管理层）是否执行重要的控制职能",
        "4.2.2 业主（管理层）是否制定措施以防止未经授权接触与毁损资产、记录",
        "4.2.3 管理层对内部控制的态度",
        "4.3 信息系统与财务报告",
        "4.3.1 信息系统是否有效支持财务报告",
        "4.3.2 财务人员配置是否充足",
        "5、其他需关注事项",
    ]
    current_row = header_row + 1
    for item in items:
        set_cell(ws, f"A{current_row}", item, font=normal_font, align=left_align, border=thin_border)
        ws.merge_cells(f"A{current_row}:D{current_row}")
        for col in "BCD":
            ws[f"{col}{current_row}"].border = thin_border
        set_cell(ws, f"E{current_row}", "", font=normal_font, align=left_align, border=thin_border)
        ws.merge_cells(f"E{current_row}:G{current_row}")
        for col in "FG":
            ws[f"{col}{current_row}"].border = thin_border
        current_row += 1

    setup_print_area(ws)
    save_workbook(wb, c1_path)
    results.append(c1_path)

    # C2 建设项目基本情况调查表
    c2_path = os.path.join(output_dir, "C2 建设项目基本情况调查表.xlsx")
    wb2 = Workbook()
    ws2 = wb2.active
    ws2.title = "C2项目基本情况表"
    set_column_widths(ws2, {"A": 8, "B": 50, "C": 15, "D": 15, "E": 15, "F": 20, "G": 18})
    next_row2 = add_xlsx_header(ws2, "建设项目基本情况调查表", project_info, "C2")

    header_row2 = next_row2
    set_cell(ws2, f"A{header_row2}", "调查内容", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    ws2.merge_cells(f"A{header_row2}:D{header_row2}")
    set_cell(ws2, f"E{header_row2}", "调查的结果及索引", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    ws2.merge_cells(f"E{header_row2}:G{header_row2}")

    project_items = [
        "1、项目概况",
        "1.1 项目名称",
        "1.2 项目位置",
        "1.3 建设主要内容及结构",
        "1.4 项目建设规模",
        "2、项目审批情况",
        "2.1 项目建议书批文（部门、文号、日期）",
        "2.2 可行性研究报告批文（部门、文号、日期、投资额）",
        "2.3 初步设计概算批文（部门、文号、日期、概算金额）",
        "2.4 固定资产投资计划",
        "3、参建单位情况",
        "3.1 建设单位",
        "3.2 设计单位",
        "3.3 施工单位",
        "3.4 监理单位",
        "3.5 设备供应单位",
        "4、投资及建设周期",
        "4.1 批准概算总投资",
        "4.2 实际完成投资",
        "4.3 开工时间",
        "4.4 竣工时间",
        "4.5 竣工验收情况",
        "5、其他需要说明的情况",
    ]
    current_row2 = header_row2 + 1
    for item in project_items:
        set_cell(ws2, f"A{current_row2}", item, font=normal_font, align=left_align, border=thin_border)
        ws2.merge_cells(f"A{current_row2}:D{current_row2}")
        for col in "BCD":
            ws2[f"{col}{current_row2}"].border = thin_border
        set_cell(ws2, f"E{current_row2}", "", font=normal_font, align=left_align, border=thin_border)
        ws2.merge_cells(f"E{current_row2}:G{current_row2}")
        for col in "FG":
            ws2[f"{col}{current_row2}"].border = thin_border
        current_row2 += 1

    setup_print_area(ws2)
    save_workbook(wb2, c2_path)
    results.append(c2_path)

    # C3 审核风险初步评价
    c3_path = os.path.join(output_dir, "C3 审核风险初步评价.xlsx")
    wb3 = Workbook()
    ws3 = wb3.active
    ws3.title = "审核风险评价"
    set_column_widths(ws3, {"A": 8, "B": 40, "C": 20, "D": 15, "E": 15, "F": 20, "G": 18})
    next_row3 = add_xlsx_header(ws3, "审核风险初步评价", project_info, "C3")

    header_row3 = next_row3
    set_cell(ws3, f"A{header_row3}", "序号", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"B{header_row3}", "风险类别", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    ws3.merge_cells(f"B{header_row3}:D{header_row3}")
    set_cell(ws3, f"E{header_row3}", "风险评估", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws3, f"F{header_row3}", "应对措施", font=header_font, fill=header_fill, align=center_align, border=thin_border)

    risks = [
        ("1", "重大错报风险-资金来源", "高/中/低"),
        ("2", "重大错报风险-资金使用", "高/中/低"),
        ("3", "重大错报风险-工程结算", "高/中/低"),
        ("4", "重大错报风险-资产交付", "高/中/低"),
        ("5", "检查风险", "高/中/低"),
        ("6", "重要性水平确定", ""),
    ]
    for i, (seq, category, level) in enumerate(risks):
        r = header_row3 + 1 + i
        set_cell(ws3, f"A{r}", seq, font=normal_font, align=center_align, border=thin_border)
        set_cell(ws3, f"B{r}", category, font=normal_font, align=left_align, border=thin_border)
        ws3.merge_cells(f"B{r}:D{r}")
        for col in "BCD":
            ws3[f"{col}{r}"].border = thin_border
        set_cell(ws3, f"E{r}", level, font=normal_font, align=center_align, border=thin_border)
        set_cell(ws3, f"F{r}", "", font=normal_font, align=left_align, border=thin_border)

    setup_print_area(ws3)
    save_workbook(wb3, c3_path)
    results.append(c3_path)

    # C4 审核方案 (Word)
    c4_path = os.path.join(output_dir, "C4 审核方案.docx")
    doc = create_docx_document(project_info)
    doc.add_heading(f"{project_info.get('project_name', '')}工程决算审核方案", level=1)
    doc.add_paragraph("")
    doc.add_paragraph("根据国家有关法律法规、《中国注册会计师审计准则》及相关制度规定，结合工程项目实际和审前调查结果，编制本次审核工作方案。")
    doc.add_heading("一、基本情况", level=2)
    doc.add_heading("（一）工程基本情况", level=3)
    doc.add_paragraph("简要说明项目建设的背景、意义及建设管理单位情况。")
    doc.add_paragraph("介绍项目的位置、建设主要内容及结构等基本情况。")
    doc.add_paragraph("介绍项目的开工时间、竣工时间，及竣工验收情况。")
    doc.add_heading("（二）项目计划审批情况", level=3)
    doc.add_paragraph("说明项目建设的可行性研究、初步设计概算的审批情况。")
    doc.add_heading("（三）项目参建单位情况", level=3)
    doc.add_paragraph("介绍项目建设的主要施工单位及施工内容、设备供应单位及供应内容、监理单位名称、设计单位名称。")
    doc.add_heading("二、审核依据", level=2)
    doc.add_paragraph("（一）国家法律")
    doc.add_paragraph("（二）国家法规、条例")
    doc.add_paragraph("（三）被审核单位有关资料")
    doc.add_heading("三、审核目标", level=2)
    doc.add_paragraph("以工程建设项目为审核对象，项目建设程序为主要脉络，将项目竣工财务决算报表为审核的内容并将其锁定在项目建设过程中涉及到的工程经济活动方面，通过竣工决算审核，正确核定工程建设成本，反映竣工的建设成果，核实项目竣工决算的真实性、合法性、有效性。")
    doc.add_heading("四、审核内容和范围", level=2)
    doc.add_paragraph("（一）时间范围：从项目立项开始至财务报表截止日的与工程竣工决算相关的所有工程经济活动。")
    doc.add_paragraph("（二）内容范围：")
    doc.add_paragraph("1. 工程概况及基本建设程序的执行情况。", style="List Bullet")
    doc.add_paragraph("2. 工程建设项目内部控制情况。", style="List Bullet")
    doc.add_paragraph("3. 建设资金的来源、支出及结余或超支情况。", style="List Bullet")
    doc.add_paragraph("4. 项目建设成本和财务核算情况。", style="List Bullet")
    doc.add_paragraph("5. 项目投资及概（预）算执行情况。", style="List Bullet")
    doc.add_paragraph("6. 交付使用资产情况。", style="List Bullet")
    doc.add_paragraph("7. 尾工情况及建设项目合规定性审核。", style="List Bullet")
    doc.add_heading("五、审核程序", level=2)
    doc.add_paragraph("1. 初步业务活动阶段：业务承接、独立性评估、业务约定书签订。", style="List Bullet")
    doc.add_paragraph("2. 风险评估阶段：了解被审核单位及项目情况，识别和评估重大错报风险。", style="List Bullet")
    doc.add_paragraph("3. 内控测试阶段：了解和测试建设项目内部控制制度执行情况。", style="List Bullet")
    doc.add_paragraph("4. 实质性程序阶段：对项目批复、概算执行、资金来源使用、工程结算、决算报表、资产交付等进行实质性审核。", style="List Bullet")
    doc.add_paragraph("5. 完成阶段：编制审核总结、试算平衡、出具审核报告。", style="List Bullet")
    doc.add_heading("六、审核时间安排及人员分工", level=2)
    doc.add_paragraph("审核时间：自20XX年X月X日至20XX年X月X日。")
    doc.add_paragraph("项目组成员及分工由项目负责人根据实际情况安排。")
    save_document(doc, c4_path)
    results.append(c4_path)

    return results


# ==================== D 区: 内控测试 ====================

def generate_d_section(output_dir, project_info, data=None):
    """生成D区内控测试底稿"""
    ensure_dir(output_dir)
    d_path = os.path.join(output_dir, "D 建设项目内部控制及项目管理情况审核.xlsx")

    wb = Workbook()
    ws = wb.active
    ws.title = "内控审核程序表"
    set_column_widths(ws, {"A": 8, "B": 75, "C": 15, "D": 15, "E": 15, "F": 20, "G": 18})
    next_row = add_xlsx_header(ws, "建设项目内部控制及项目管理情况审核程序表", project_info, "D")

    procedures = [
        {"序号": "1", "审核程序": "获取下列必要的内部控制制度及相关资料，编制文件检查记录："},
        {"序号": "  1)", "审核程序": "建设单位组织结构图"},
        {"序号": "  2)", "审核程序": "各部门职责分工与各岗位职责制度"},
        {"序号": "  3)", "审核程序": "工程项目授权制度和审核批准制度"},
        {"序号": "  4)", "审核程序": "工程项目业务流程图"},
        {"序号": "  5)", "审核程序": "项目决策控制与概预算控制方面的制度"},
        {"序号": "  6)", "审核程序": "工程项目实施中的各项管理制度：招标投标制度、合同管理制度、质量控制制度、进度控制制度、财务管理制度、资金管理制度、成本控制制度、物资采购制度、信息管理制度等"},
        {"序号": "  7)", "审核程序": "竣工决算报告编制办法及竣工决算资产清理制度"},
        {"序号": "2", "审核程序": "实施以下程序，检查内部控制制度是否得以实行："},
        {"序号": "  1)", "审核程序": "根据组织结构图及各部门职责分工与各岗位职责制度与实际情况核对，评价项目的机构设置和人员配备是否科学合理"},
        {"序号": "  2)", "审核程序": "根据工程项目业务流程图、授权制度和审核批准制度要求抽查实际业务流程控制情况"},
        {"序号": "  3)", "审核程序": "获取工程项目管理情况方面资料，评价项目管理情况，主要关注三大控制情况：质量控制、进度控制、投资控制"},
        {"序号": "  4)", "审核程序": "如有需要，需延伸审核其他参建单位的内部控制：施工单位、监理单位、设计单位"},
        {"序号": "  5)", "审核程序": "需要追加的审核程序及主要内容如下："},
    ]
    next_row = add_program_table(ws, procedures, next_row, project_info, "D")
    add_audit_notes(ws, next_row + 1)

    # Sheet2: 内控制度调查表
    ws2 = wb.create_sheet("内控制度调查表")
    set_column_widths(ws2, {"A": 8, "B": 50, "C": 15, "D": 15, "E": 15, "F": 20, "G": 18})
    next_row2 = add_xlsx_header(ws2, "建设项目管理制度调查表", project_info, "D-1")

    header_row2 = next_row2
    set_cell(ws2, f"A{header_row2}", "序号", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws2, f"B{header_row2}", "制度名称", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    ws2.merge_cells(f"B{header_row2}:D{header_row2}")
    set_cell(ws2, f"E{header_row2}", "是否建立", font=header_font, fill=header_fill, align=center_align, border=thin_border)
    set_cell(ws2, f"F{header_row2}", "执行情况", font=header_font, fill=header_fill, align=center_align, border=thin_border)

    systems = [
        "招标投标管理制度",
        "合同管理制度",
        "质量控制制度",
        "进度控制制度",
        "财务管理制度",
        "资金管理制度",
        "成本控制制度",
        "物资采购制度",
        "信息管理制度",
        "档案管理制度",
        "安全管理制度",
        "授权审批制度",
    ]
    current_row = header_row2 + 1
    for i, sys_name in enumerate(systems):
        set_cell(ws2, f"A{current_row}", i + 1, font=normal_font, align=center_align, border=thin_border)
        set_cell(ws2, f"B{current_row}", sys_name, font=normal_font, align=left_align, border=thin_border)
        ws2.merge_cells(f"B{current_row}:D{current_row}")
        for col in "BCD":
            ws2[f"{col}{current_row}"].border = thin_border
        set_cell(ws2, f"E{current_row}", "", font=normal_font, align=center_align, border=thin_border)
        set_cell(ws2, f"F{current_row}", "", font=normal_font, align=left_align, border=thin_border)
        current_row += 1

    setup_print_area(ws)
    setup_print_area(ws2)
    save_workbook(wb, d_path)
    return [d_path]


# ==================== A 区: 业务完成阶段 ====================

def generate_a_section(output_dir, project_info, data=None):
    """生成A区业务完成阶段底稿"""
    ensure_dir(output_dir)
    results = []

    # A3 试算平衡表
    a3_path = os.path.join(output_dir, "A3 试算平衡表.xlsx")
    wb = Workbook()
    ws = wb.active
    ws.title = "试算平衡表"
    set_column_widths(ws, {"A": 8, "B": 35, "C": 18, "D": 15, "E": 18, "F": 18, "G": 18})
    next_row = add_xlsx_header(ws, "试算平衡表", project_info, "A3")

    header_row = next_row
    headers = ["序号", "项目", "账面金额", "调整金额", "调整后金额", "审定金额"]
    for col_idx, header in enumerate(headers):
        col_letter = get_column_letter(col_idx + 1)
        set_cell(ws, f"{col_letter}{header_row}", header, font=header_font, fill=header_fill, align=center_align, border=thin_border)

    # 资金来源
    current_row = header_row + 1
    set_cell(ws, f"A{current_row}", "", font=bold_font, align=center_align, border=thin_border)
    set_cell(ws, f"B{current_row}", "一、资金来源", font=bold_font, align=left_align, border=thin_border)
    ws.merge_cells(f"B{current_row}:F{current_row}")
    for col in "CDEF":
        ws[f"{col}{current_row}"].border = thin_border

    source_items = ["项目拨款", "项目资本", "项目资本公积", "上级拨入投资借款", "上级拨入资金", "项目借款", "其他借款"]
    current_row += 1
    source_start = current_row
    for i, item in enumerate(source_items):
        set_cell(ws, f"A{current_row}", i + 1, font=normal_font, align=center_align, border=thin_border)
        set_cell(ws, f"B{current_row}", item, font=normal_font, align=left_align, border=thin_border)
        set_cell(ws, f"C{current_row}", 0, font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws, f"D{current_row}", 0, font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws, f"E{current_row}", f"=C{current_row}+D{current_row}", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws, f"F{current_row}", f"=E{current_row}", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        current_row += 1

    # 资金来源小计
    set_cell(ws, f"A{current_row}", "", font=bold_font, align=center_align, border=thin_border)
    set_cell(ws, f"B{current_row}", "资金来源合计", font=bold_font, align=left_align, border=thin_border)
    set_cell(ws, f"C{current_row}", sum_cells('C', source_start, current_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws, f"D{current_row}", sum_cells('D', source_start, current_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws, f"E{current_row}", sum_cells('E', source_start, current_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws, f"F{current_row}", sum_cells('F', source_start, current_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    source_total_row = current_row
    current_row += 2

    # 资金占用
    set_cell(ws, f"A{current_row}", "", font=bold_font, align=center_align, border=thin_border)
    set_cell(ws, f"B{current_row}", "二、资金占用", font=bold_font, align=left_align, border=thin_border)
    ws.merge_cells(f"B{current_row}:F{current_row}")
    for col in "CDEF":
        ws[f"{col}{current_row}"].border = thin_border

    usage_items = ["建安投资", "设备投资", "待摊投资", "其他投资", "货币资金", "预付及应收款", "交付使用资产"]
    current_row += 1
    usage_start = current_row
    for i, item in enumerate(usage_items):
        set_cell(ws, f"A{current_row}", i + 1, font=normal_font, align=center_align, border=thin_border)
        set_cell(ws, f"B{current_row}", item, font=normal_font, align=left_align, border=thin_border)
        set_cell(ws, f"C{current_row}", 0, font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws, f"D{current_row}", 0, font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws, f"E{current_row}", f"=C{current_row}+D{current_row}", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        set_cell(ws, f"F{current_row}", f"=E{current_row}", font=normal_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
        current_row += 1

    # 资金占用小计
    set_cell(ws, f"A{current_row}", "", font=bold_font, align=center_align, border=thin_border)
    set_cell(ws, f"B{current_row}", "资金占用合计", font=bold_font, align=left_align, border=thin_border)
    set_cell(ws, f"C{current_row}", sum_cells('C', usage_start, current_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws, f"D{current_row}", sum_cells('D', usage_start, current_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws, f"E{current_row}", sum_cells('E', usage_start, current_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws, f"F{current_row}", sum_cells('F', usage_start, current_row-1), font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    usage_total_row = current_row
    current_row += 2

    # 平衡检查
    set_cell(ws, f"A{current_row}", "", font=bold_font, align=center_align, border=thin_border)
    set_cell(ws, f"B{current_row}", "三、平衡检查（资金来源合计-资金占用合计）", font=bold_font, align=left_align, border=thin_border)
    ws.merge_cells(f"B{current_row}:D{current_row}")
    set_cell(ws, f"E{current_row}", f"=E{source_total_row}-E{usage_total_row}", font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)
    set_cell(ws, f"F{current_row}", f"=F{source_total_row}-F{usage_total_row}", font=bold_font, align=right_align, border=thin_border, number_format=AMOUNT_FORMAT)

    setup_print_area(ws)
    save_workbook(wb, a3_path)
    results.append(a3_path)

    # A7 审核总结 (Excel with structured outline)
    a7_path = os.path.join(output_dir, "A7 审核总结.xlsx")
    wb7 = Workbook()
    ws7 = wb7.active
    ws7.title = "审核总结"
    set_column_widths(ws7, {"A": 8, "B": 60, "C": 15, "D": 15, "E": 15, "F": 20, "G": 18})
    next_row7 = add_xlsx_header(ws7, "审核工作总结", project_info, "A7")

    sections = [
        ("1、审核概况", [
            "(1) 客户基本情况及建设项目所采用会计核算办法的说明",
            "(2) 审核方案在实施过程中产生重大偏差的原因",
            "(3) 简述重要调整事项及客户认可情况",
            "(4) 简述应调整而未调整事项对审核结论的影响，并叙述未调整原因",
            "(5) 对审核工作实施情况的总体评价",
        ]),
        ("2、审核中发现的主要问题及情况", [
            "(1) 会计核算方面",
            "(2) 资金管理方面",
            "(3) 实物资产管理方面",
            "(4) 竣工决算方面",
            "(5) 其他",
        ]),
        ("3、重要事项的上报与审批情况", [
            "(1) 对审核结论有重大影响的事项概述",
            "(2) 项目经理不能自行解决的原因",
        ]),
    ]

    current_row = next_row7 + 1
    for section_title, items in sections:
        set_cell(ws7, f"A{current_row}", "", font=bold_font, align=center_align, border=thin_border)
        set_cell(ws7, f"B{current_row}", section_title, font=bold_font, align=left_align, border=thin_border)
        ws7.merge_cells(f"B{current_row}:G{current_row}")
        for col in "CDEFG":
            ws7[f"{col}{current_row}"].border = thin_border
        current_row += 1
        for item in items:
            set_cell(ws7, f"A{current_row}", "", font=normal_font, align=center_align, border=thin_border)
            set_cell(ws7, f"B{current_row}", item, font=normal_font, align=left_align, border=thin_border)
            ws7.merge_cells(f"B{current_row}:G{current_row}")
            for col in "CDEFG":
                ws7[f"{col}{current_row}"].border = thin_border
            current_row += 1
        current_row += 1  # 空行

    setup_print_area(ws7)
    save_workbook(wb7, a7_path)
    results.append(a7_path)

    # A6 管理层声明书 (Word)
    a6_path = os.path.join(output_dir, "A6 管理层声明书.docx")
    doc = create_docx_document(project_info)
    doc.add_heading("管理层声明书", level=1)
    doc.add_paragraph(f"索引号：A6", style="Normal")
    doc.add_paragraph(f"致{project_info.get('firm_name', '会计师事务所')}：")
    doc.add_paragraph("")
    doc.add_paragraph(f"贵所受委托，对{project_info.get('project_name', '')}工程项目截止{project_info.get('report_date', '')}的工程竣工财务决算进行审核，并出具审核报告。为了表示对贵所审核工作的理解、支持和充分合作，兹就有关情况声明如下：")
    declarations = [
        "1、本单位依照《企业会计准则》、《基本建设财务规则》、《基本建设项目竣工财务决算管理暂行办法》(财建[2016]503号)及相关会计制度的规定编制基建财务决算报表及说明，公允地反映本工程的资金来源与运用情况。本单位对基建财务决算报表及说明的真实性、完整性负责。",
        "2、本单位业已提供所有的财务及会计记录、工程决算资料、合同以及其它有关的资料。",
        "3、本单位所有交易事项皆已入账，所提供的会计报表没有重大错误和漏报。",
        "4、本单位确信：(1)没有任何重大未预计的负债。(2)没有任何重大未预计或未披露的可能诉讼赔偿、背书、承兑、保证等或有损失。(3)没有任何违反国家法律、法规而需要调整或披露的事项。(4)在内部控制制度中发挥重要作用，或对会计报表有重大影响的管理人员或其他员工，没有舞弊行为。(5)没有接到主管机关通知调整或改进会计报表的事情。",
        "5、本单位应收款项、应付款项等债权债务完全属实。",
        "6、本单位与本项工程有关的实物资产完全属实，其呆滞、陈旧、毁损均已处理。",
        "7、本单位对拥有的全部资产享有充分的所有权，以资产提供担保的情况已全部披露。",
        "8、本单位严格遵守了合同规定的条款，不存在因履行合同而对基建财务决算报表产生重大影响的事情。",
        "9、就审核报告日至会计报表公布日之间影响会计报表或竣工决算说明书的期后事项，本单位承诺在报表公布日之前及时告知。",
        "10、我们承诺，若因我们提供不实书面资料或口头证言，并因此导致你们或贵所被监管部门处罚，或造成其他赔偿损失，本公司将承担全部的处罚或赔偿。",
    ]
    for d in declarations:
        doc.add_paragraph(d)
    doc.add_paragraph("")
    doc.add_paragraph(f"{project_info.get('unit_name', '')}（盖章）")
    doc.add_paragraph(f"法定代表人/负责人（签字）：")
    doc.add_paragraph(f"日期：    年    月    日")
    save_document(doc, a6_path)
    results.append(a6_path)

    return results


# ==================== O 区: 档案信息 ====================

def generate_o_section(output_dir, project_info, data=None):
    """生成O区档案信息底稿"""
    ensure_dir(output_dir)
    results = []

    # 01 封面
    cover_path = os.path.join(output_dir, "01 封面.docx")
    doc = create_docx_document(project_info)
    for _ in range(3):
        doc.add_paragraph("")
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(project_info.get("firm_name", "会计师事务所"))
    run.font.size = Pt(16)
    run.bold = True
    p2 = doc.add_paragraph()
    p2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run2 = p2.add_run("审核工作底稿")
    run2.font.size = Pt(20)
    run2.bold = True
    doc.add_paragraph("")
    doc.add_paragraph(f"被审核单位名称：{project_info.get('unit_name', '')}")
    doc.add_paragraph(f"建设项目名称：{project_info.get('project_name', '')}")
    doc.add_paragraph(f"财务报表截止日/期间：{project_info.get('report_date', '')}")
    doc.add_paragraph("")
    doc.add_paragraph(f"签字注册会计师：{project_info.get('preparer', '')}　　　　　编制日期：{project_info.get('preparer_date', '')}")
    doc.add_paragraph(f"签字合伙人：{project_info.get('partner', '')}　　　　　核准日期：{project_info.get('reviewer_date', '')}")
    save_document(doc, cover_path)
    results.append(cover_path)

    # 05 项目基本信息
    info_path = os.path.join(output_dir, "05 项目基本信息.xlsx")
    wb = Workbook()
    ws = wb.active
    ws.title = "项目基本信息"
    set_column_widths(ws, {"A": 25, "B": 50, "C": 15, "D": 15, "E": 15, "F": 15, "G": 15})
    set_cell(ws, "A1", "项目基本信息", font=title_font, align=center_align)
    ws.merge_cells("A1:G1")

    info_items = [
        ("被审核单位名称", project_info.get("unit_name", "")),
        ("建设项目名称", project_info.get("project_name", "")),
        ("财务报表截止日/期间", project_info.get("report_date", "")),
        ("编制人", project_info.get("preparer", "")),
        ("编制日期", project_info.get("preparer_date", "")),
        ("复核人", project_info.get("reviewer", "")),
        ("复核日期", project_info.get("reviewer_date", "")),
        ("会计师事务所", project_info.get("firm_name", "")),
        ("签字合伙人", project_info.get("partner", "")),
    ]
    current_row = 3
    for label, value in info_items:
        set_cell(ws, f"A{current_row}", label, font=bold_font, align=left_align, border=thin_border)
        set_cell(ws, f"B{current_row}", value, font=normal_font, align=left_align, border=thin_border)
        ws.merge_cells(f"B{current_row}:G{current_row}")
        current_row += 1

    setup_print_area(ws)
    save_workbook(wb, info_path)
    results.append(info_path)

    return results
