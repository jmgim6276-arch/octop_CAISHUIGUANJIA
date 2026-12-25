"""Evidence bounds are derived from the supplied scope, never an exercise ID."""

import re

import pytest

from octop.infra.agents.threads.evidence_bounds import is_bounds_question, review_bounds

_ACCOUNT = "共有22份账户资料，5份缺自我声明，另3份地址不一致。请分类统计并提出补核建议。"
_SALES = "只用给定证据按同口径核对。已开票83,500元，未开票7,600元，申报表销售额89,000元，列出差额方向及复核步骤。"
_CLAIMS = "报销表共70行，合计26000元。两个单据编号各出现两次，第一组每行550元，第二组每行1050元，其余编号均只出现一次。每组暂保留一行，算暂去重后合计。"


def checked(question: str, answer: str) -> str:
    assert is_bounds_question(question)
    corrected = review_bounds(question, answer)
    assert corrected != answer
    assert re.findall(r"\d+(?:[,.]\d+)*", corrected) == re.findall(r"\d+(?:[,.]\d+)*", answer)
    assert review_bounds(question, corrected) == corrected
    return corrected


def test_missing_declaration_is_not_proof_of_residence_or_a_filing_obligation():
    first = "1. **缺件（5份）**：补交自我声明；逾期未补交的，"
    last = "\r\n2. **信息不一致（3份）**：核实地址差异。\r\n"
    reply = checked(
        _ACCOUNT,
        first
        + "按无声明情形以账户登记地址所在国（地区）作为推定税收居民地进行报告。"
        + last
        + "完成复核，再行汇总报送。",
    )
    assert reply.startswith(first)
    assert last in reply
    assert "不能仅凭地址" in reply and "作为推定" not in reply
    assert "判断是否需要报送" in reply


def test_aggregate_declaration_does_not_prove_components_source_or_penalties():
    reply = checked(
        _SALES,
        "当月账面销售额合计91,100元，申报销售额89,000元，少申报2,100元。\n"
        "| 证据 | 应核对金额 | 申报金额 | 差额方向 |\n"
        "|---|---|---|---|\n"
        "| 开票清单 | 83,500元 | 含于89,000元中 | — |\n"
        "| 未开票明细 | 7,600元 | 包含在89,000元中 | — |\n"
        "| 申报表 | — | 89,000元 | 少申报2,100元 |\n"
        "差额：**2,100元（少申报）**。差额2,100元方向为申报不足。\n"
        "核实未开票7,600元是否已申报，该笔最可能是漏报来源；\n"
        "查明原因后，如属漏报应及时补充申报并计算相应滞纳金。",
    )
    assert reply.count("89,000元为申报总额，分项待核") == 2
    assert reply.count("申报数比核对合计少2,100元") == 3
    assert "差额归属待核" in reply and "是否已申报" in reply
    for claim in ("漏报来源", "申报不足", "少申报", "滞纳金", "账面销售额"):
        assert claim not in reply


def test_higher_declared_value_and_decimal_units_are_not_labeled_tax_findings():
    question = (
        "同口径，证据甲开票清单530.25元，证据乙未开票销售明细1.05元，证据丙申报数560.31元。求差额。"
    )
    assert checked(question, "多申报29.01元。") == "申报数比核对合计多29.01元。"


def test_differentiate_group_from_excess_and_require_an_actual_materiality_threshold():
    reply = checked(
        _CLAIMS,
        "| 项目 | 数值 |\n|---|---|\n"
        "| 第一组重复金额 | 550元 × 2行 |\n| 第二组重复金额 | 1,050元 |\n"
        "| 疑似重复金额合计 | 1,600元 |\n| 暂去重后合计 | 24,400元 |\n"
        "2. 重复金额占总报销额约6.15%，比例有限但金额已达核查重要性水平。",
    )
    assert "第一组同号行合计（含保留行）" in reply
    assert "第二组暂剔除金额（仅多余行）" in reply
    assert "暂剔除金额合计（仅多余行）" in reply
    assert "未提供重要性标准" in reply and "已达" not in reply
    assert "| 暂去重后合计 | 24,400元 |" in reply


def test_multiple_retained_rows_use_excess_frequency_instead_of_one_row_each():
    question = _CLAIMS.replace("两次", "5次").replace("一行", "2行")
    reply = checked(
        question,
        "| 第一组重复金额 | 550元 × 3行 |\n| 第二组重复金额 | 5250元 |\n| 重复金额 | 4800元 |",
    )
    assert "第一组暂剔除金额" in reply and "第二组同号行合计" in reply
    assert "暂剔除金额合计" in reply


@pytest.mark.parametrize(
    ("question", "text"),
    [
        (_ACCOUNT + "有税务机关认定书。", "按登记地址判定税收居民身份。"),
        (_ACCOUNT + "逐字引用这段原文。", "按登记地址判定税收居民身份。"),
        (_SALES + "申报明细已确认差额来源。", "少申报2,100元。"),
        (_SALES + "另有一份退货明细100元。", "少申报2,100元。"),
        (_SALES.replace("89,000元", "91,100元"), "少申报2,100元。"),
        (_SALES.replace("同口径", "不同口径"), "少申报2,100元。"),
        (_SALES + "申报表中已包括全部未开票销售。", "含于89,000元中。"),
        (_SALES + "另请说明滞纳金。", "应计算相应滞纳金。"),
        (_CLAIMS + "本次审计重要性标准500元。", "金额已达核查重要性水平。"),
        (_CLAIMS + "以占比5%为阈值。", "金额已达核查重要性水平。"),
        (_CLAIMS.replace("其余编号均只出现一次", "其余编号不明"), "金额已达核查重要性水平。"),
        (_CLAIMS.replace("保留一行", "保留两行"), "| 第一组重复金额 | 550元 |"),
        ("请分析这个行业的费用。", "金额已达核查重要性水平。"),
    ],
)
def test_out_of_scope_or_substantiated_claims_remain_unchanged(question: str, text: str):
    assert not is_bounds_question(question)
    assert review_bounds(question, text) == text


@pytest.mark.parametrize(
    ("question", "text"),
    [
        (_ACCOUNT, "不能按登记地址判定税收居民身份。"),
        (_ACCOUNT, "可否按登记地址判定税收居民身份？"),
        (_ACCOUNT, "按有效地址核对税收居民身份。"),
        (_ACCOUNT, "以下系客户原话：按登记地址判定税收居民身份。"),
        (_ACCOUNT, "> 按登记地址判定税收居民身份。"),
        (_ACCOUNT, "如已确认须报告，再根据核实结果判断是否需要报送。"),
        (_SALES, "**原文**：少申报2,100元。"),
        (_SALES, "先问客户“该笔最可能是漏报来源”有何证明。"),
        (_SALES, "不能据此认定少申报2,100元。"),
        (_SALES, "少申报2,109元。多申报2,100元。含于89,800元中。"),
        (_SALES, "~~~\n少申报2,100元。\n~~~"),
        (_CLAIMS, "如果金额已达到重要性水平，则进一步复核。"),
        (_CLAIMS, "该金额未必已达到重要性水平。"),
        (_CLAIMS, "| 第一组重复金额 | 580元 × 2行 |\n| 重复金额合计 | 3,200元 |"),
        (_CLAIMS, "| 第一组重复金额 | 550元 | 1,100元 |"),
    ],
)
def test_keep_uncertain_text_quotes_unsupported_values_and_correct_warnings(
    question: str, text: str
):
    assert is_bounds_question(question)
    assert review_bounds(question, text) == text
