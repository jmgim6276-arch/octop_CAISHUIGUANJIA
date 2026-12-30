"""Boundary checks for newly generated metric tables and contract drafts."""

import pytest

from octop.infra.agents.middleware.thread_artifacts import _draft_issue
from octop.infra.agents.threads.business_tables import TableMismatch, review_table

QUESTION = "本月确认收入200000元，营业成本150000元。说明毛利率、经营利润和净现金流的差异。"
TABLE = "指标,金额或比率,依据\n毛利率,25%,（200000-150000）÷200000\n经营利润,45000,扣除费用\n净现金流,40000,实际收支"


@pytest.mark.parametrize("row", ["", "毛利额,40000,收入减成本\n"])
def test_amount_behind_margin_must_be_clear_in_profit_bridge(row):
    with pytest.raises(TableMismatch, match="毛利"):
        review_table(TABLE + "\n" + row, ".csv", QUESTION)


@pytest.mark.parametrize("row", ["毛利额,50000,收入减成本", "营业毛利,50000,200000-150000"])
def test_allows_a_correct_profit_bridge(row):
    review_table(TABLE + "\n" + row, ".csv", QUESTION)


@pytest.mark.parametrize(
    "suffix",
    ["只列给定指标", "上月收入1000元", "另有营业成本500元", "无需毛利额", "金额按万元列示"],
)
def test_ambiguous_or_restricted_source_is_not_interpreted(suffix):
    review_table(TABLE, ".csv", QUESTION + suffix)


def test_keep_contract_payment_trigger_in_the_draft():
    prompt = "合同写明签约付30%，验收付70%。给出修订条款。"
    postponed = "在验收合格后支付剩余70%的款项。"
    assert _draft_issue(prompt, postponed)
    assert _draft_issue(prompt, "签约时支付30%，验收时支付剩余70%。") is None
    assert _draft_issue(prompt.replace("验收付", "验收合格后付"), postponed) is None
    assert _draft_issue(prompt + "另拟付款节点。", postponed) is None
    assert _draft_issue(prompt, "不得另加验收合格后支付的限制条件。") is None
