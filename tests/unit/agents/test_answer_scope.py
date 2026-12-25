"""Constrain generated advice without rewriting the user's evidence."""

import pytest

from octop.infra.agents.threads.answer_scope import check_answer_scope

_ACCOUNT = "账户缺自我声明、地址冲突，如何补核？"
_GROUPS = "线索成交额只做汇总分析，不建台账、不联系客户。"
_QUOTE = "预计每月少占用客户3小时，按时间价值写两句回应草稿。"


@pytest.mark.parametrize(
    "bad",
    [
        "按已掌握信息（开户证件地址、通讯地址等）进行合理判断",
        "按两项地址分别评估税收居民身份可能性",
        "依据开户资料和现有信息合理推断居民身份并记录推断依据",
        "按登记地址与声明地址中较严格的一方判定税收居民地",
    ],
)
def test_identity_missing_evidence(bad):
    output = check_answer_scope(_ACCOUNT, f"需核查8份。\n- 如拒交，{bad}，并登记复核。")
    assert "暂不判定" in output and bad not in output
    assert output.startswith("需核查8份。\n- 如拒交，") and output.endswith("，并登记复核。")


def test_only_review_group_forecast():
    data = "优先跟进乙组，合计56000元。\n乙组成交率45%高于甲组，"
    out = check_answer_scope(
        _GROUPS,
        data
        + "意味着乙组每条线索的回报均更高。\n1. 对乙组5条线索逐一核实预算，确认后再推进方案沟通。",
    )
    assert out.startswith(data)
    assert "逐一" not in out and "方案沟通" not in out and "均更高" not in out
    assert "乙组这批5条线索的内部汇总核对预算" in out


def test_draft_cannot_claim_the_client_confirmed_an_estimate():
    text = '月差价200元。\n"您也提到每月能少占4小时，等于账上没亏。"'
    assert check_answer_scope(_QUOTE.replace("3", "4"), text).startswith(
        '月差价200元。\n"按新方案估算'
    )
    assert "账上没亏" not in check_answer_scope(_QUOTE.replace("3", "4"), text)
    assert check_answer_scope(_QUOTE, "您也提到每月能少占4小时。") == "您也提到每月能少占4小时。"


@pytest.mark.parametrize(
    "question,text",
    [
        (_ACCOUNT, "可以按两项地址分别评估税收居民身份可能性吗？"),
        (_ACCOUNT, '客户回复："缺声明，按两项地址分别评估税收居民身份可能性。"'),
        (_ACCOUNT, "不能按两项地址分别评估税收居民身份可能性。"),
        (_ACCOUNT, "原文：按两项地址分别评估税收居民身份可能性。"),
        (_ACCOUNT, "> 按两项地址分别评估税收居民身份可能性。"),
        (_ACCOUNT, "按登记地址判断税收居民身份是否可行？"),
        (_GROUPS, "不要对甲组4条线索逐一核实。"),
        ("比较线索成交额，联系客户。", "对甲组4条线索逐一核实预算。"),
        (_GROUPS + "照抄客户原文。", "对甲组4条线索逐一核实预算。"),
        (_GROUPS, "无法推定每条线索的回报均更高。"),
        (_QUOTE, "不等于账上没亏。"),
        (_QUOTE + "客户原话为……", "您也提到每月能少占3小时。"),
    ],
)
def test_keep_unrelated_quoted_and_negative_claims(question, text):
    assert check_answer_scope(question, text) == text
