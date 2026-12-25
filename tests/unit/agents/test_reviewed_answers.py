"""Regression coverage for locally reviewed answers and file checks."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from octop.infra.agents.middleware.thread_artifacts import _draft_issue
from octop.infra.agents.threads.answer_lead import business_reply_text, review_question
from octop.infra.agents.threads.business_tables import TableMismatch, review_table
from octop.infra.agents.threads.chinese_stream import chinese_reply_stream

QUESTION = "每周可工作28小时，其中行政占3小时。本周有7个订单，每单需5小时，单价640元，接单即收25%订金，无其他在手项目。请算正常工时上限和订金，建议排期。"


async def test_committed_order_calculation_replaces_conflicting_stream_once():
    messages = [HumanMessage(QUESTION)]
    bad = "本周接5单，另两单可先收订金。"
    checked = business_reply_text(messages, AIMessage(bad))
    assert "最多接5单" in checked and "800元" in checked and "缺10小时" in checked
    assert "可先收" not in checked

    async def source():
        yield {"type": "reasoning", "content": "working"}
        for x in bad:
            yield {"type": "token", "content": x}
        yield {"type": "state_update", "data": {"messages": [AIMessage(checked)]}}

    items = [item async for item in chinese_reply_stream(source(), messages=messages)]
    assert [x["content"] for x in items if x["type"] == "token"] == [checked]
    assert not review_question([HumanMessage("引用原文：" + QUESTION)])
    assert not review_question(
        [HumanMessage(QUESTION, additional_kwargs={"octop_inbound_attachments": [{}]})]
    )
    assert not review_question([HumanMessage("按前面的信息"), HumanMessage(QUESTION)])
    assert not review_question([HumanMessage("本月收入怎么样？")])


@pytest.mark.parametrize("separator,suffix", [(",", ".csv"), ("\t", ".tsv")])
def test_requested_rectangular_table_rejects_shifted_data(separator, suffix):
    q = "各行列数相同，不用汇总"
    table = "资料编号,申报金额,核验步骤\n甲,查原单\n乙,100,核对".replace(",", separator)
    with pytest.raises(TableMismatch, match="表头3列，第2条记录有2列"):
        review_table(table, suffix, q)
    assert review_table(table, suffix, "逐字照抄，列数相同") == ""
    fixed = '资料编号,申报金额,核验步骤\n甲,,"查原单,再复核"\n乙,100,核对'
    assert review_table(fixed, ".csv", q) == ""
    with pytest.raises(TableMismatch, match="引号"):
        review_table('项目,金额\n甲,"100', ".csv", q)


def test_do_not_invent_capacity_cost_or_omit_customer_condition():
    assert _draft_issue(QUESTION, "加班成本不划算。")
    assert not _draft_issue(QUESTION, "先接5单，其他订单顺延。")
    q = "只做汇总分析，不联系客户，给出预计成交额和一个待核实条件。"
    assert _draft_issue(q, "建议确认报价口径。")
    assert not _draft_issue(q, "仅内部核实客户预算是否已落实。")
