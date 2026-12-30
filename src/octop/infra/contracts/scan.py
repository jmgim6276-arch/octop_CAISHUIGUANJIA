"""Local, position-preserving Chinese contract checks and a synthetic DOCX for the workbench.

These original, deterministic checks run without the expert packages or a model. Suggested
phrases are Chinese contract content, kept in the language of the source clause. A blank
suggestion means the parties must supply facts rather than accept a guessed value.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from io import BytesIO
from typing import Any

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

from .index import DocumentIndex


@dataclass(frozen=True)
class _Rule:
    source: str
    level: str
    pattern: str
    title: str
    reason: str
    suggestion: str = ""


# Match only the words a reviewer can replace. A short bounded gap must not swallow
# another sentence, a paragraph separator, or the adjacent cell of a table.
_RULES = {
    "levy": _Rule(
        "tax",
        "B",
        r"(?:全部|所有|一切|各项)(?:相关)?税费(?:均|一律)?由(?:甲方|乙方|买方|卖方|供方|需方)(?:负责)?(?:承担|负担)",
        "税费集中由一方承担",
        "请分清各方应缴的税费与约定代付的费用。若双方同意各自承担，可采用下列改文。",
        "税费由双方按各自应缴项目分别承担，代付事项另行书面确认",
    ),
    "recipient": _Rule(
        "tax",
        "A",
        r"(?:支付至|支付给|汇至|汇入|转入|付款至|(?<!支)付至|(?<!支)付给)(?:[甲乙]方指定的?)?"
        r"(?:第三方|丙方|个人银行账户|个人账户)(?:收款账户|账户)?"
        r"|向(?:[甲乙]方指定的?)?(?:第三方|丙方)(?:支付|汇款|付款)"
        r"|(?:委托|指定|由)(?:第三方|丙方)(?:代为)?(?:收取|收款|代收|付款|支付|代付)",
        "核对第三方收付款",
        "核对签约方、实际收付款方和开票方。请补充指定账户、书面授权和付款后如何确认债务结清的约定。",
    ),
    "invoice_party": _Rule(
        "tax",
        "A",
        r"(?:由(?:第三方|丙方|其他公司)(?:代为)?开具发票|发票(?:抬头为|开具给|开给)(?:第三方|丙方))",
        "确认发票主体",
        "请核对实际交易双方与发票抬头、开票主体，确认是否有对应的业务合同及结算依据。",
    ),
    "invoice": _Rule(
        "tax",
        "B",
        r"(?:开具|提供|开出)(?:相应|合法有效的?|等额|全额|正规|有效的?)?发票(?=[，。；、\s]|$)",
        "核对发票类型与开具时间",
        "该处只提到发票。请核对其他条款是否写明票种、开票内容、开票期限和更正流程。",
        "按双方书面确认的票种、开票内容及期限提供与实际交易相符的发票",
    ),
    "price_tax": _Rule(
        "tax",
        "B",
        r"(?:不含税(?:价款|价格|价)?|税费另计|税后净额|税后价|含税包干|包税价|价税未分离)"
        r"|(?:税率|发票类型|开票时间)(?:待定|另行约定|未约定|另议)",
        "确认价税口径",
        "请核对报价、合同、发票使用的价格口径，补充价税明细、实际付款总额和税率变化时的结算方式。",
    ),
    "prices": _Rule(
        "tax",
        "A",
        r"(?:备案价(?:格)?|备案合同)(?:仅供|仅用于|与实际)|(?:实际成交价|实际结算价)(?:格)?(?:另行|以补充协议)",
        "比对备案与实际结算价格",
        "核对备案文件、补充协议、发票和付款凭据的价格及差额原因。",
    ),
    "related": _Rule(
        "tax",
        "B",
        r"(?:关联方|关联企业|关联公司|同一集团|集团内部)[^，。；\n]{0,18}(?:优惠价|协商定价|低价|无偿|减免)",
        "查验关联定价依据",
        "请核对交易背景、定价方法与可比报价，并留存内部审批材料。",
    ),
    "overseas": _Rule(
        "tax",
        "B",
        r"(?:向境外(?:公司|企业|机构|个人)?(?:支付|汇付|汇款)|(?:支付至|付至|汇往|汇入)境外(?:账户)?)",
        "核对跨境付款条件",
        "请确认收款方所在地、服务发生地、结算币种和扣缴安排，核对所需证明材料。",
    ),
    "acceptance": _Rule(
        "general",
        "B",
        r"(?:及时|尽快|适时|择期)(?:组织|完成|进行|办理)?验收",
        "明确验收期限",
        "请核对验收起算日、具体期限和异议方式。采用改文前需确认双方书面约定中已有具体期限和标准。",
        "按双方书面约定的期限和标准完成验收，并书面反馈验收结果",
    ),
    "reply": _Rule(
        "general",
        "C",
        r"(?:及时|尽快|适时)(?:予以|作出|给予)?(?:书面)?(?:答复|回复)",
        "明确答复期限",
        "核对收到通知后的回复期限、方式和送达凭证。具体期限需双方确认。",
        "按双方约定的期限作出书面答复",
    ),
    "payment": _Rule(
        "general",
        "B",
        r"(?:及时|尽快|适时|择期)(?:付款|支付(?:货款|价款|服务费|款项|尾款)|结清(?:尾款|货款))",
        "付款时间不够具体",
        "请确定付款条件、起算日和工作日数，核对该期限是否与验收、开票安排一致。",
    ),
    "deemed": _Rule(
        "general",
        "A",
        r"(?:逾期|到期|期满)?未(?:提出(?:书面)?异议|回复|答复|反馈)[，,]?(?:则|即|均)?视为验收(?:合格|通过)",
        "未回复可能被视为验收通过",
        "请确认实际检验所需时间以及隐蔽瑕疵的处理方式。若需明确签认，可以改用书面验收记录。",
    ),
    "exemption": _Rule(
        "general",
        "A",
        r"(?:概不负责|不承担任何(?:赔偿|违约|法律)?责任|免除(?:甲方|乙方)的?一切责任)",
        "复核免责范围",
        "请核对免责事由、适用范围及例外，明确双方各自负责的事项与损失承担方式。",
    ),
    "termination": _Rule(
        "general",
        "A",
        r"[甲乙]方(?:有权|可以|可)(?:随时|无条件|单方)(?:单方|提前)?解除(?:本)?(?:合同|协议)",
        "核对单方解除条件",
        "请核对解除事由、提前通知时间及已交付部分的结算办法。",
    ),
    "penalty": _Rule(
        "general",
        "B",
        r"(?:每逾期(?:一|1)日|每日按|按日)[^，。；\n]{0,30}违约金"
        r"|违约金(?:按日|每日)[^，。；\n]{0,18}[%％‰]",
        "核对按日计收的违约金",
        "请核对计算基数、起止日期和累计上限，检查是否还约定了其他赔偿。",
    ),
    "advance": _Rule(
        "general",
        "B",
        r"(?:全额预付|预付(?:全部|全额)|预付(?:款(?:比例)?(?:为)?|合同总价的?|合同价款的?)?[ \u3000]{0,8}(?:[5-9]\d|100)[ \u3000]{0,8}[%％])",
        "核实预付款安排",
        "请核对预付对应的履约进度，补充交付凭证、未交货时的退款安排及担保条件。",
    ),
    "blanks": _Rule(
        "general",
        "A",
        r"(?:人民币|金额[：:]?|单价[：:]?|合同总价[：:]?)[ \u3000]{0,8}[_＿]{2,60}[ \u3000]{0,8}元",
        "金额尚未填写",
        "请按已确认的报价填写金额，并核对大小写和币种。",
    ),
    "dispute": _Rule(
        "general",
        "B",
        r"(?:仲裁|诉讼)(?:或|或者|或由|或向)(?:人民法院|法院|仲裁机构)?(?:提起|申请)?(?:诉讼|仲裁)",
        "核对争议处理途径",
        "请核实当事人选择的争议处理方式和受理机构，明确不同情形适用哪种途径。",
    ),
    "appendix": _Rule(
        "general",
        "C",
        r"(?:详见|具体见|以)(?:本合同|本协议)?的?附件[一二三四五六七八九十\d]{0,8}",
        "核对引用的附件",
        "请比对附件编号、名称和版本，确认附件已随本合同提供。",
    ),
}


_ALTERNATIVES = {
    "levy": (
        "双方分别承担各自应缴税费，未经书面同意，任何一方不得要求对方另行代付",
        "双方分别承担各自应缴税费，如需代付，可另行协商",
    ),
    "invoice": (
        "按约定期限开具与实际交易相符的发票，票面信息有误的，应在收到通知后按约定及时更正",
        "按双方确认的开票信息提供与实际交易相符的发票",
    ),
    "acceptance": (
        "在约定期限内按双方确认的标准完成验收，对不符合项逐条书面说明",
        "按双方确认的安排进行验收并反馈结果",
    ),
    "reply": (
        "在约定期限内逐项书面答复并保留送达凭证",
        "按双方商定的时间予以答复",
    ),
}


def _matcher(mode: str) -> re.Pattern[str]:
    return re.compile(
        "|".join(
            f"(?P<{key}>{rule.pattern})"
            for key, rule in _RULES.items()
            if mode == "all" or rule.source == mode
        )
    )


def _supplement_tax(
    index: DocumentIndex, findings: list[dict[str, Any]], rules: dict[str, list[str]]
) -> None:
    """Use verified cues in-place. Never interpret a hit as a legal conclusion."""
    # Prefer a precise local edit when a broader cue covers the same phrase.
    occupied: dict[int, list[tuple[int, int]]] = {}
    for item in findings:
        occupied.setdefault(item["paragraph"], []).append((item["start"], item["end"]))
    patterns = []
    for key, expressions in rules.items():
        # A cue cannot cross a sentence or consume arbitrary amounts of a long paragraph.
        alternatives = [expr.replace(".*", r"[^。；\n]{0,80}") for expr in expressions]
        if alternatives:
            patterns.append((key, re.compile("|".join(alternatives))))
    for i, paragraph in enumerate(index.paragraphs):
        spans = occupied.get(i, [])
        for number, (key, pattern) in enumerate(patterns):
            for hit in pattern.finditer(paragraph.text):
                a, b = hit.span()
                if b <= a or any(a < end and start < b for start, end in spans):
                    continue
                if len(findings) >= 500:
                    raise ValueError("too_many_findings")
                spans.append((a, b))
                findings.append(
                    {
                        "id": f"official-{number}-{i}-{a}",
                        "source": "tax",
                        "level": "B" if key.startswith("WEAK-") else "A",
                        "title": "涉税线索待核实",
                        "reason": f"涉税规则提示「{key.removeprefix('WEAK-')}」。请结合上下文、交易凭据和实际履行情况核对，不据此认定违规。",
                        "quote": hit.group(),
                        "suggestion": "",
                        "paragraph": i,
                        "start": a,
                        "end": b,
                    }
                )
    findings.sort(key=lambda f: (f["paragraph"], f["start"]))


def scan(
    index: DocumentIndex, mode: str, stance: str, *, tax_rules: dict[str, list[str]] | None = None
) -> list[dict[str, Any]]:
    """Return non-overlapping matches in original order, never deduplicated by quoted text."""
    if mode not in {"all", "general", "tax"} or stance not in {"甲方", "乙方", "中立"}:
        raise ValueError("invalid_scan_options")
    matcher = _matcher(mode)
    findings: list[dict[str, Any]] = []
    for i, paragraph in enumerate(index.paragraphs):
        for hit in matcher.finditer(paragraph.text):
            if paragraph.text.endswith(
                ("不", "禁止", "不得", "严禁", "不可", "不应", "无需", "未能"), 0, hit.start()
            ):
                continue
            if len(findings) >= 500:
                raise ValueError("too_many_findings")
            key = hit.lastgroup
            assert key is not None
            rule = _RULES[key]
            quote = hit.group()
            reason = rule.reason
            level = rule.level
            if key == "levy" and stance in quote:
                level = "A"
                reason = f"按{stance}立场，先核算本方承担的税费范围与总成本。" + reason
            elif key == "termination" and stance != "中立":
                if quote.startswith(stance):
                    level = "B"
                    reason = f"由{stance}行使解除权时应留存通知凭证。" + reason
                else:
                    reason = f"请确认{stance}能否获得合理的交接时间。" + reason
            findings.append(
                {
                    "id": f"{key}-{i}-{hit.start()}",
                    "source": rule.source,
                    "level": level,
                    "title": rule.title,
                    "reason": reason,
                    "quote": quote,
                    "suggestion": rule.suggestion,
                    **(
                        {
                            "suggestions": {
                                "strong": _ALTERNATIVES[key][0],
                                "balanced": rule.suggestion,
                                "soft": _ALTERNATIVES[key][1],
                            }
                        }
                        if key in _ALTERNATIVES
                        else {}
                    ),
                    "paragraph": i,
                    "start": hit.start(),
                    "end": hit.end(),
                }
            )
    if tax_rules and mode != "general":
        _supplement_tax(index, findings, tax_rules)
    return findings


def sample_docx() -> bytes:
    """A one-page, fictitious purchase with repeated terms and an editable table."""
    doc = Document()
    doc.core_properties.title = "设备采购合同（虚构样本）"
    doc.core_properties.author = "财税管家"
    section = doc.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.left_margin = section.right_margin = Mm(23)
    section.top_margin = section.bottom_margin = Mm(21)
    for name, size, color, family in (
        ("Normal", 11, "293747", "宋体"),
        ("Title", 19, "152B44", "微软雅黑"),
        ("Heading 1", 12, "164B82", "微软雅黑"),
    ):
        style = doc.styles[name]
        style.font.name = "Arial"
        style.font.size = Pt(size)
        style.font.bold = name != "Normal"
        style.font.color.rgb = RGBColor.from_string(color)
        fonts = style.element.get_or_add_rPr().rFonts
        for attr in list(fonts.attrib):
            if attr.lower().endswith("theme"):
                del fonts.attrib[attr]
        fonts.set(qn("w:eastAsia"), family)
        fmt = style.paragraph_format
        fmt.line_spacing = 1.25
        fmt.space_before = Pt(5 if name == "Heading 1" else 0)
        fmt.space_after = Pt(5)

    doc.add_heading("设备采购合同", level=0)
    doc.add_paragraph("甲方（采购）　青禾制造厂（虚构）　　　　乙方（供货）　云帆设备厂（虚构）")
    doc.add_heading("一、采购标的", level=1)
    doc.add_paragraph(
        "甲方向乙方采购两台检测设备，分两批交付。设备总价为人民币 80,000 元，安装服务费为人民币 2,000 元。"
    )
    doc.add_heading("二、设备价款", level=1)
    doc.add_paragraph("全部税费由乙方承担。")
    doc.add_heading("三、安装服务费", level=1)
    doc.add_paragraph("全部税费由乙方承担。")
    doc.add_heading("四、结算安排", level=1)
    table = doc.add_table(rows=3, cols=3)
    table.style = "Table Grid"
    for i, values in enumerate(
        (
            ("交货批次", "交货地点", "付款安排"),
            ("第一批", "甲方一号仓库", "验收后十个工作日内付款"),
            ("第二批", "甲方二号仓库", "验收后尽快付款"),
        )
    ):
        for j, value in enumerate(values):
            cell = table.cell(i, j)
            paragraph = cell.paragraphs[0]
            paragraph.paragraph_format.space_before = Pt(4)
            paragraph.paragraph_format.space_after = Pt(4)
            paragraph.add_run(value).bold = i == 0
            if i == 0:
                shading = OxmlElement("w:shd")
                shading.set(qn("w:fill"), "E8F0F7")
                cell._tc.get_or_add_tcPr().append(shading)
    doc.add_paragraph("货款支付至乙方指定的第三方账户，乙方负责开具发票。")
    doc.add_heading("五、验收与异议", level=1)
    doc.add_paragraph("甲方收到设备后应及时验收。乙方收到书面异议后应及时答复。")
    doc.add_heading("六、解除与交接", level=1)
    doc.add_paragraph("甲方可随时解除本合同，乙方负责取回尚未验收的设备。")
    doc.add_paragraph("甲方（盖章）　　　　　　　　　　　乙方（盖章）")
    section.footer.paragraphs[0].add_run("财税管家　/　虚构样本，仅供本地操作演示").font.size = Pt(
        9
    )
    stream = BytesIO()
    doc.save(stream)
    return stream.getvalue()
