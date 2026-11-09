#!/usr/bin/env python3
"""
生成股权转让技能配套的模板文件：
- case-report-template.docx：案例报告Word模板
- tax-calculation-template.xlsx：税负测算Excel模板
"""
import os
from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side

ASSETS_DIR = os.path.dirname(os.path.abspath(__file__))


def create_docx_template():
    doc = Document()

    # 标题
    title = doc.add_heading("股权转让案例报告", level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.runs[0]
    run.font.size = Pt(22)
    run.font.bold = True
    run.font.color.rgb = RGBColor(0, 0, 128)

    # 副标题
    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = subtitle.add_run("（模板）")
    run.font.size = Pt(14)
    run.font.color.rgb = RGBColor(128, 128, 128)

    doc.add_paragraph()

    info = doc.add_paragraph()
    info.add_run("案例名称：").bold = True
    info.add_run("【请填写】")

    info = doc.add_paragraph()
    info.add_run("编制单位：").bold = True
    info.add_run("【请填写】")

    info = doc.add_paragraph()
    info.add_run("编制日期：").bold = True
    info.add_run("【请填写】")

    doc.add_page_break()

    # 目录提示
    doc.add_heading("目录", level=1)
    toc_items = [
        "一、案例背景",
        "二、交易结构",
        "三、涉税分析",
        "四、风险点识别",
        "五、合规建议",
        "六、稽查应对预案",
        "七、拓展思考",
        "附件：税负测算表",
    ]
    for item in toc_items:
        doc.add_paragraph(item, style="List Number")

    doc.add_page_break()

    sections = [
        ("一、案例背景", [
            "1.1 标的企业基本情况",
            "1.2 转让方与受让方基本情况",
            "1.3 交易背景与商业目的",
            "1.4 交易方案要点",
        ]),
        ("二、交易结构", [
            "2.1 转让前股权结构",
            "2.2 转让后股权结构",
            "2.3 交易流程",
            "2.4 资金流向",
        ]),
        ("三、涉税分析", [
            "3.1 适用税种及税率",
            "3.2 应纳税所得额计算",
            "3.3 税款计算表",
            "3.4 申报时点与纳税地点",
            "3.5 代扣代缴义务分析",
        ]),
        ("四、风险点识别", [
            "4.1 风险点清单",
            "4.2 金税四期相关指标",
            "4.3 价格明显偏低评估",
            "4.4 特殊安排风险（对赌/代持/关联交易等）",
        ]),
        ("五、合规建议", [
            "5.1 定价策略建议",
            "5.2 资料准备清单",
            "5.3 申报流程优化",
            "5.4 内部控制建议",
        ]),
        ("六、稽查应对预案", [
            "6.1 税务机关可能关注点",
            "6.2 自查报告框架",
            "6.3 证据材料清单",
            "6.4 沟通策略与法律依据",
        ]),
        ("七、拓展思考", [
            "7.1 不同交易方案对比",
            "7.2 同类案例处理口径",
            "7.3 政策变化趋势",
        ]),
    ]

    for heading, subsections in sections:
        doc.add_heading(heading, level=1)
        for sub in subsections:
            doc.add_heading(sub, level=2)
            doc.add_paragraph("【请在此处填写内容】")

    doc.add_heading("附件：税负测算表", level=1)
    doc.add_paragraph("详见配套Excel模板《tax-calculation-template.xlsx》。")

    path = os.path.join(ASSETS_DIR, "case-report-template.docx")
    doc.save(path)
    print(f"Created: {path}")


def create_xlsx_template():
    wb = Workbook()

    # 通用样式
    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(color="FFFFFF", bold=True)
    subheader_fill = PatternFill("solid", fgColor="D9E1F2")
    thin_border = Border(
        left=Side(style="thin"),
        right=Side(style="thin"),
        top=Side(style="thin"),
        bottom=Side(style="thin"),
    )

    def style_header(row):
        for cell in row:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = thin_border

    def style_cell(cell):
        cell.border = thin_border
        cell.alignment = Alignment(horizontal="left", vertical="center")

    # Sheet 1: 交易基本信息
    ws = wb.active
    ws.title = "交易基本信息"
    fields = [
        ("项目名称", "请填写"),
        ("转让方性质", "自然人/法人/合伙企业"),
        ("受让方性质", "自然人/法人/合伙企业"),
        ("是否关联方", "是/否"),
        ("标的企业类型", "有限责任公司/股份有限公司"),
        ("标的企业行业", "科技/制造/贸易/房地产等"),
        ("注册资本（万元）", 0),
        ("实收资本（万元）", 0),
        ("转让比例（%）", 0),
        ("转让价格（万元）", 0),
        ("股权原值（万元）", 0),
        ("被投资企业净资产（万元）", 0),
        ("未分配利润（万元）", 0),
        ("盈余公积（万元）", 0),
        ("主要资产构成", "货币/房产/土地/知识产权/股权"),
        ("支付方式", "一次性/分期"),
        ("特殊安排", "对赌/代持/分红/增资/无"),
        ("核心诉求", "税负测算/风险诊断/方案对比/稽查应对"),
    ]
    ws.append(["项目", "内容"])
    style_header(ws[1])
    for label, value in fields:
        ws.append([label, value])
        for cell in ws[ws.max_row]:
            style_cell(cell)
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 35

    # Sheet 2: 个人所得税测算
    ws = wb.create_sheet("个人所得税测算")
    headers = ["项目", "金额（万元）", "说明"]
    ws.append(headers)
    style_header(ws[1])
    items = [
        ("股权转让收入", "=交易基本信息!B11", "合同约定的转让价格"),
        ("股权原值", "=交易基本信息!B12", "取得股权的成本"),
        ("合理费用", 0, "印花税、评估费等"),
        ("应纳税所得额", "=B2-B3-B4", ""),
        ("适用税率", "20%", "财产转让所得"),
        ("个人所得税", "=B5*0.2", ""),
    ]
    for item in items:
        ws.append(item)
        for cell in ws[ws.max_row]:
            style_cell(cell)
    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 18
    ws.column_dimensions["C"].width = 40

    # Sheet 3: 企业所得税测算
    ws = wb.create_sheet("企业所得税测算")
    ws.append(headers)
    style_header(ws[1])
    items = [
        ("股权转让收入", "=交易基本信息!B11", ""),
        ("股权计税基础", "=交易基本信息!B12", ""),
        ("相关税费", 0, "印花税等"),
        ("股权转让所得", "=B2-B3-B4", ""),
        ("适用税率", "25%", "按企业类型填写"),
        ("企业所得税", "=B5*B6", ""),
    ]
    for item in items:
        ws.append(item)
        for cell in ws[ws.max_row]:
            style_cell(cell)
    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 18
    ws.column_dimensions["C"].width = 40

    # Sheet 4: 印花税测算
    ws = wb.create_sheet("印花税测算")
    ws.append(headers)
    style_header(ws[1])
    items = [
        ("股权转让价款", "=交易基本信息!B11", ""),
        ("税率", "0.05%", "产权转移书据"),
        ("转让方印花税", "=B2*B3", ""),
        ("受让方印花税", "=B2*B3", ""),
        ("印花税合计", "=B4+B5", ""),
    ]
    for item in items:
        ws.append(item)
        for cell in ws[ws.max_row]:
            style_cell(cell)
    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 18
    ws.column_dimensions["C"].width = 40

    # Sheet 5: 方案对比
    ws = wb.create_sheet("方案对比")
    ws.append(["项目", "方案一：直接转让", "方案二：先分红后转让", "方案三：增资后再转让", "备注"])
    style_header(ws[1])
    rows = [
        ["股权转让收入", 0, 0, 0, "按方案填写"],
        ["股息红利", 0, 0, 0, "居民企业之间免税"],
        ["股权转让所得", 0, 0, 0, ""],
        ["企业所得税", 0, 0, 0, ""],
        ["个人所得税", 0, 0, 0, ""],
        ["印花税", 0, 0, 0, ""],
        ["税负合计", "=SUM(B4:B6)", "=SUM(C4:C6)", "=SUM(D4:D6)", ""],
    ]
    for row in rows:
        ws.append(row)
        for cell in ws[ws.max_row]:
            style_cell(cell)
    for col in ["A", "B", "C", "D", "E"]:
        ws.column_dimensions[col].width = 22

    # Sheet 6: 风险提示清单
    ws = wb.create_sheet("风险提示清单")
    ws.append(["序号", "风险事项", "是/否", "风险等级", "应对措施", "备注"])
    style_header(ws[1])
    risks = [
        [1, "转让价格是否低于股权对应净资产份额？", "", "", "", ""],
        [2, "是否存在平价/1元/0元转让？", "", "", "", ""],
        [3, "转让方与受让方是否存在关联关系？", "", "", "", ""],
        [4, "是否已履行代扣代缴义务？", "", "", "", ""],
        [5, "是否签订阴阳合同或补充协议？", "", "", "", ""],
        [6, "被投资企业是否涉及土地、房产、知识产权等高价值资产？", "", "", "", ""],
        [7, "是否存在对赌协议、分期付款等特殊安排？", "", "", "", ""],
        [8, "股权是否为代持或还原？", "", "", "", ""],
        [9, "是否涉及境外非居民企业转让？", "", "", "", ""],
        [10, "印花税是否已按规定申报？", "", "", "", ""],
    ]
    for row in risks:
        ws.append(row)
        for cell in ws[ws.max_row]:
            style_cell(cell)
    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 45
    ws.column_dimensions["C"].width = 10
    ws.column_dimensions["D"].width = 12
    ws.column_dimensions["E"].width = 30
    ws.column_dimensions["F"].width = 20

    path = os.path.join(ASSETS_DIR, "tax-calculation-template.xlsx")
    wb.save(path)
    print(f"Created: {path}")


if __name__ == "__main__":
    create_docx_template()
    create_xlsx_template()
