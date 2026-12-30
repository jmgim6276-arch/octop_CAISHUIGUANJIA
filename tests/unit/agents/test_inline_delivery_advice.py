"""Offline delivery instructions sent to the model, scoped to the latest request."""

import pytest
from langchain.agents.middleware import ModelRequest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import HumanMessage, ToolMessage

from octop.infra.agents.middleware.task_tool_selection import select_task_tools


def advice(task, *results):
    request = ModelRequest(
        model=FakeListChatModel(responses=[]),
        messages=[HumanMessage("只用以下数据，不联网。" + task), *results],
        tools=[{"name": "write_file"}, {"name": "read_file"}],
    )
    return select_task_tools(request).system_message.text


def test_file_followup_answers_the_requested_summary_without_repeating_the_document():
    task = "分析产能。只生成一份文件，保存到 outputs/产能.md。聊天里简短说明结论。"
    written = ToolMessage(name="write_file", content="已写入", tool_call_id="w")
    note = advice(task, written)
    assert "写入成功后" in note and "简答" in note
    assert "不复述题目" in note and "文件正文" in note
    rejected = ToolMessage(name="write_file", content="已拒绝", tool_call_id="w", status="error")
    assert "被拒不得绕过" in advice(task, rejected)
    assert "写入成功后" not in advice("分析产能。只在聊天回答，不生成文件。")


@pytest.mark.parametrize(
    "question,checks",
    [
        ("自我声明地址与登记地址不同，如何补核？", ("地址", "待核实", "居民身份", "报告义务")),
        ("按编号去重，汇总可能重复的费用。", ("保留行", "已付", "多付", "付款凭证", "追回")),
        ("比较两组投入不同的项目净收益。", ("比较方向", "风险排序")),
        ("改写条款，重算价税和付款比例。", ("税额", "付款节点", "付款主体", "事后付款")),
        ("根据报价写回应与跟进问题。", ("客户原话", "跟进问题", "预计节省")),
    ],
)
def test_evidence_limits_apply_only_to_the_matching_topic(question, checks):
    delivery = "只在聊天回答，不生成文件。"
    note = advice(question + delivery)
    assert all(term in note for term in checks)
    unrelated = advice("核对两组数量。" + delivery)
    assert all(term not in unrelated for term in checks)
