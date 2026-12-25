"""Check source-based arithmetic and preservation of the exact payment events."""

from __future__ import annotations

import pytest

from octop.infra.agents.threads.contract_summary import check_contract_summary

_QUESTION = (
    "这是虚构练习，只用以下数据，不联网。虚构合同第3条写明不含税价50000元，"
    "本题约定按6%测算，含税总价以计算结果为准。第5条却写含税总价52000元，"
    "签约付40%，验收付60%。请指出冲突条款、价税合计差额，按第3条重算两笔付款并给出第5条替换文字。"
    "请只在聊天里用简体中文完整回答，不生成文件。先说清正确含税总价与两笔付款金额，"
    "再逐项回答上述问题，列出必要的计算和依据。说明下一步。数字用阿拉伯数字，金额按元列示。"
)
_DRAFT = "含税总价53000元。第5条改为验收合格后支付，须先开票。"


def test_rebuild_payment_text_from_explicit_inputs() -> None:
    result = check_contract_summary(_QUESTION, _DRAFT)
    assert all(value in result.splitlines()[0] for value in ("53000元", "21200元", "31800元"))
    assert "税额" in result and "3000元" in result and "1000元" in result
    assert "第3条" in result and "第5条" in result
    assert "签约付40%" in result and "验收付60%" in result
    assert "合格后" not in result and "开票" not in result
    assert check_contract_summary(_QUESTION, result) == result


def test_other_articles_events_and_reversed_difference() -> None:
    result = check_contract_summary(
        "合同第12条不含税金额为800元，按3.5%计算。第15条写含税总价900元，"
        "交付时支付25%，竣工付75%。请按第12条重新计算付款并提供第15条替换文本。",
        _DRAFT,
    )
    assert "第12条" in result and "第15条" in result
    assert "原列金额高出72元" in result
    assert "交付时支付25%（207元）" in result and "竣工付75%（621元）" in result


def test_reordered_clauses_and_request_first() -> None:
    result = check_contract_summary(
        "请提供第8条的替换文字，根据第2条重算各笔付款。合同第8条约定含税金额180元，"
        "签订支付50%，交付时付50%。第2条载明不含税价格200元，按5%计算。",
        _DRAFT,
    )
    assert "第8条替换文字" in result and "原列金额少列30元" in result
    assert "签订支付50%（105元），交付时付50%（105元）" in result


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("付60%", "付65%"),
        ("验收付", "验收合格后付"),
        ("按第3条", "按第5条"),
        ("第5条替换", "第8条替换"),
        ("50000元", "50000.01元"),
        ("52000元", "53000元"),
        ("本题约定按", "不要按"),
        ("不生成文件", "生成一份文件"),
        ("说明下一步。", "请审查违约条件。"),
        ("第3条写明", "第3条及第6条写明"),
        ("签约付", "签约付20%，交货付"),
    ],
)
def test_incomplete_ambiguous_or_extra_requests_preserve_draft(before: str, after: str) -> None:
    assert check_contract_summary(_QUESTION.replace(before, after), _DRAFT) == _DRAFT
