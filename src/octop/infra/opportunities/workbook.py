"""An in-memory reader for the December 17 ledger and local diligence extensions."""

from __future__ import annotations

from datetime import date, datetime
from io import BytesIO
from zipfile import ZipFile

FIELDS = {
    "客户": "客户编号 企业全称 行业 地区 资料来源 资料日期 经营变化 资质名称 证照到期 关联动态 出海动态 已购服务 决策角色 下次跟进",
    "工商变更": "客户编号 企业全称 变更日期 变更事项 变更前 变更后 资料来源",
    "授权账表": "客户编号 期间 授权依据 授权到期 收入 上期收入 经营现金流 上期经营现金流 应收 一年以上应收 研发投入 辅助账 存货周转率 上期周转率 股东借款余额",
    "尽职调查": "客户编号 期间 授权依据 授权到期 核查事项 核查结果 资料依据 复核人 复查日",
    "专业预警": "客户编号 期间 授权依据 授权到期 指标编号 异常表现 依据 风险等级 复核人 复查日 复核结果 允许服务建议 建议类别",
    "产品库": "类别 产品 报价 交付条件 负责人",
    "日历": "事项 地区 行业 截止日 官方依据 已核验",
    "跟进": "商机编号 状态 负责人 下次跟进 备注 记录日期",
}
PRODUCTS = {
    "经营": "财务外包",
    "资质": "证照续期",
    "关联": "关联交易梳理",
    "跨境": "跨境财税咨询",
    "现金流": "业财诊断",
    "应收": "回款管理",
    "研发": "研发辅助账",
    "库存": "库存清查",
    "往来": "往来清理",
    "政策": "合规托管",
    "工商": "工商变更复核",
}
DILIGENCE = {
    "主体与资质": "核对营业执照、股权、关联方、有效期及客户授权范围。",
    "采购与付款": "抽查采购合同、验收、进项发票、付款记录及关联方往来。",
    "销售与收款": "核对订单、交付、收入确认、应收账龄和期后回款。",
    "生产与仓储": "核对存货盘点、出入库、成本结转和呆滞品。",
    "薪酬与人力": "核对人员清单、工资、个税及社保缴纳，隐去个人标识。",
    "投资与筹资": "核对股东出资、借款、担保、投资合同和资金用途。",
    "固定资产": "核对权属、盘点、折旧、减值和处置记录。",
    "资金管理": "核对银行对账、现金流、受限资金和大额异常交易。",
    "财务报告": "核对报表、总账、申报期间、勾稽关系和重大调整。",
}
STAGES = ("待核实", "已确认", "方案沟通", "报价", "暂停", "成交", "失单", "排除", "已办理")
REVIEWS = ("待复核", "处理中", "已解除", "正常解释", "确认额外需求")
CHECKS = ("待补资料", "待复核", "通过", "异常", "不适用")
RESTRICTED = {"授权账表", "尽职调查", "专业预警"}
MAX_SIZE = 5 * 1024 * 1024
MAX_ROWS = 10000
MAX_CLIENTS = 1000
type Row = dict[str, str]
type Tables = dict[str, list[Row]]


def template_bytes() -> bytes:
    """Write only fixed schema/instructions. No service data or last upload is reused."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    book = Workbook()
    book.remove(book.active)
    for name, header in FIELDS.items():
        ws = book.create_sheet(name)
        ws.append(header.split())
        ws.freeze_panes = "B2"
        for cell in ws[1]:
            cell.fill = PatternFill("solid", fgColor="13546B")
            cell.font = Font(color="FFFFFF", bold=True)
            ws.column_dimensions[cell.column_letter].width = (
                28 if cell.value in ("企业全称", "商机编号", "资料依据") else 19
            )
            if cell.value in ("客户编号", "期间", "商机编号"):
                ws.column_dimensions[cell.column_letter].number_format = "@"
    for kind, product in PRODUCTS.items():
        book["产品库"].append([kind, product, "", "确认服务边界和已有合同"])
    for name, col, choices in (
        ("授权账表", "L", ("有", "无", "未知")),
        ("尽职调查", "E", tuple(DILIGENCE)),
        ("尽职调查", "F", CHECKS),
        ("专业预警", "K", REVIEWS),
        ("专业预警", "L", ("是", "否")),
        ("专业预警", "M", tuple(PRODUCTS)),
        ("日历", "F", ("是", "否")),
        ("跟进", "B", STAGES),
    ):
        validation = DataValidation(
            type="list", formula1='"' + ",".join(choices) + '"', allow_blank=True
        )
        validation.showErrorMessage = True
        validation.error = "请从列表选择。"
        book[name].add_data_validation(validation)
        validation.add(f"{col}2:{col}{MAX_ROWS + 1}")
    help_sheet = book.create_sheet("填写说明")
    help_sheet.column_dimensions["A"].width = 26
    help_sheet.column_dimensions["B"].width = 106
    help_sheet.freeze_panes = "A2"
    for pair in (
        ("工作表", "只粘贴值，保留模板列名。日期按 YYYY-MM-DD，期间按 YYYY 或 YYYY-MM。"),
        (
            "客户（必填）",
            "按文本填写唯一编号和企业全称。填写资料来源和日期，已购服务、角色用顿号分开。",
        ),
        (
            "授权账表（可选）",
            "从代账系统导出后按模板映射。每户每期一行，金额同币种、同单位。经营现金流填净额，未知留空。",
        ),
        (
            "尽职调查 / 专业预警",
            "每户每期每项只填最新记录，填写授权依据、授权到期和证据。专业预警仅在复核及允许后才可建议服务。",
        ),
        (
            "跟进",
            "使用原台账编号，如 D01|研发|2026-11。同编号末行生效。复扫优先保留已在本机修改的跟进。",
        ),
        (
            "工商变更（可选）",
            "一行一项，编号和全称须匹配。填写变更日期、事项、变更前后摘要和来源。仅本机识别，不联网。",
        ),
        ("重新导入", "本次扫描替换该范围的台账事项，保留单户公开查询记录。请保留原表。"),
        ("尽调事项", "下列清单仅供核对。缺资料或有异常时进入专业复核，不直接推销。"),
        *DILIGENCE.items(),
    ):
        help_sheet.append(pair)
    dest = BytesIO()
    book.save(dest)
    return dest.getvalue()


class LedgerError(ValueError):
    """Only messages constructed here may include row references in API responses."""


def text(value: object) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    return "" if value is None else str(value).strip()


def _check_container(data: bytes) -> None:
    if not data or len(data) > MAX_SIZE:
        raise LedgerError("请上传不超过 5 MB 的 Excel 台账（.xlsx）。")
    with ZipFile(BytesIO(data)) as z:
        parts = z.infolist()
        if (
            len(parts) > 150
            or len(set(z.namelist())) != len(parts)
            or sum(p.file_size for p in parts) > 32 * 1024 * 1024
        ):
            raise LedgerError("台账过大或工作簿结构异常，请分批导入。")
        for part in parts:
            if part.filename.lower().endswith((".bin", ".vba")):
                raise LedgerError("请另存为不带宏和嵌入对象的 .xlsx 台账。")
            if part.filename.lower().endswith((".xml", ".rels")):
                xml = z.read(part).replace(b"\x00", b"").lower()
                if b"<!doctype" in xml or b"<!entity" in xml:
                    raise LedgerError("台账包含不支持的 XML 声明。")


def read_tables(data: bytes, authorized: bool, today: date, issues: list[str]) -> Tables:
    """Do not load restricted sheets without consent or project arbitrary cells into output."""
    from openpyxl import load_workbook

    tables: Tables = {key: [] for key in FIELDS}
    try:
        _check_container(data)
        book = load_workbook(BytesIO(data), read_only=True, keep_links=False)
        try:
            for name, header in FIELDS.items():
                if name not in book.sheetnames:
                    continue
                sheet = book[name]
                if name in RESTRICTED and not authorized:
                    if sheet.max_row is None or sheet.max_row > 1:
                        issues.append(f"{name}未确认授权，已跳过。")
                    continue
                fields = header.split()
                limit = MAX_CLIENTS if name == "客户" else MAX_ROWS
                if sheet.max_column and sheet.max_column > 64:
                    raise LedgerError(f"{name}列数过多，请使用模板。")
                # Ignore inaccurate dimension metadata without expanding entire sparse sheets.
                sheet.reset_dimensions()
                rows = sheet.iter_rows(max_col=len(fields) + 1)
                if [c.value for c in next(rows, ())] != [*fields, None]:
                    raise LedgerError(f"{name}表头不匹配，请下载模板后重新填写。")
                for index, cells in enumerate(rows, 2):
                    if index > limit + 1:
                        raise LedgerError(f"{name}最多支持 {limit} 行，请分批导入。")
                    if not any(c.value is not None for c in cells):
                        continue
                    if any(c.data_type in ("f", "e") for c in cells):
                        raise LedgerError(f"{name}第 {index} 行含公式或错误，请粘贴为值。")
                    if cells[-1].value is not None:
                        raise LedgerError(f"{name}第 {index} 行超出模板列数。")
                    row = dict(zip(fields, (text(c.value) for c in cells[:-1]), strict=True))
                    if name in RESTRICTED:
                        try:
                            valid = (
                                row["期间"]
                                and row["授权依据"]
                                and date.fromisoformat(row["授权到期"]) >= today
                            )
                        except ValueError:
                            valid = False
                        if not valid:
                            issues.append(
                                f"{name}第 {index} 行缺少授权、期间或授权已过期，已跳过。"
                            )
                            continue
                    if any(len(v) > 512 for v in row.values()):
                        raise LedgerError(f"{name}第 {index} 行单元格超过 512 字，请精简。")
                    tables[name].append(row)
        finally:
            book.close()
    except LedgerError:
        raise
    except Exception:
        # XML and spreadsheet parser exceptions may contain private cell values.
        raise LedgerError("无法读取台账，请使用未加密的 .xlsx 模板。") from None
    if not tables["客户"]:
        raise LedgerError("请在「客户」表填写客户编号和企业全称。")
    return tables
