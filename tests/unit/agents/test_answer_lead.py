"""A file receipt must never replace or distort the user's actual answer."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from octop.infra.agents.threads.answer_lead import business_reply_text
from octop.infra.agents.threads.chinese_stream import chinese_reply_stream


def receipt():
    return ToolMessage(
        "已写入。",
        name="write_file",
        tool_call_id="write",
        artifact={
            "kxcz_deliverables": [
                {
                    "id": "a" * 64,
                    "digest": "b" * 64,
                    "path": "outputs/销售复核.csv",
                    "name": "销售复核.csv",
                    "kind": "created",
                    "producer": "accounting",
                }
            ]
        },
    )


def test_verified_file_leaves_the_business_result_first():
    messages = [HumanMessage("核对销售额，生成核对表并简述差额。"), receipt()]
    reply = AIMessage("文件已保存。\n\n**当月申报少 2,000 元。**")

    assert business_reply_text(messages, reply) == "**当月申报少 2,000 元。**"
    assert reply.content == "文件已保存。\n\n**当月申报少 2,000 元。**"


@pytest.mark.parametrize("body", ["应收款尚未形成现金流入。", "疑似重复，尚未调取原始凭证核实。"])
def test_business_uncertainty_is_part_of_the_answer(body):
    messages = [HumanMessage("生成核对表并简述结论。"), receipt()]
    assert business_reply_text(messages, AIMessage("文件已保存。" + body)) == body


@pytest.mark.parametrize(
    "question",
    [
        "帮我确认文件保存成功了吗？",
        "告诉我文件保存在哪儿，以及核对结果。",
        "导出后给出完整路径并说明差额。",
        "按原文输出这段答复。",
        "按指定格式总结结果。",
        "请以文件已保存。开头。",
        "只要保存状态。",
        "请勿保存文件，只核对差额。",
        "Give the file path and summarize the result.",
    ],
)
def test_explicit_output_requirements_are_preserved(question):
    reply = AIMessage("文件已保存。核对结果为 10 元。")
    assert business_reply_text([HumanMessage(question), receipt()], reply) == reply.text


@pytest.mark.parametrize(
    "lead",
    [
        "文件已保存至 `outputs/销售复核.csv`。",
        "文件已保存至 销售复核.csv。",
        "已保存至 outputs/销售复核.csv。",
        "已保存到 `销售复核.csv`。",
        "文件已保存到 `outputs/销售复核.csv`。",
    ],
)
def test_only_a_matching_receipt_can_replace_the_file_location(lead):
    body = "**差额为 −2,000 元。**\n\n详见 `outputs/销售复核.csv`。"
    question = HumanMessage("核对金额，保存到 outputs/销售复核.csv。")
    assert business_reply_text([question, receipt()], AIMessage(lead + body)) == body
    other = AIMessage(lead.replace("销售复核", "另一份表") + body)
    assert business_reply_text([question, receipt()], other) == other.text


@pytest.mark.parametrize(
    "history",
    [
        [],
        [receipt(), HumanMessage("请核对金额。")],
        [receipt(), receipt().model_copy(update={"status": "error"})],
        [receipt().model_copy(update={"artifact": {"kxcz_deliverables": [{"path": "报告"}]}})],
        [ToolMessage("文件已保存。", tool_call_id="fake")],
        [receipt().model_copy(update={"name": "search_knowledge"})],
    ],
)
def test_no_reliance_on_prior_turns_failures_or_unverified_results(history):
    question = HumanMessage("生成销售额核对表。")
    reply = AIMessage("文件已保存。差额为 2,000 元。")
    assert business_reply_text([question, *history], reply) == reply.text


@pytest.mark.parametrize(
    "text",
    [
        "文件已保存。",
        "文件已保存。  \n",
        "文件已保存。请查收。",
        "文件已保存。附件上传失败，未交付。",
        "文件已保存。但尚未核实内容。",
        "文件已保存。\n\n```\n原始数据\n```",
        "原文为：文件已保存。差额为 2,000 元。",
        "文件已保存。\n> 客户原文：请核对下列数据。",
    ],
)
def test_non_answers_and_uncertain_delivery_are_not_shortened(text):
    request = [HumanMessage("请生成核对表。"), receipt()]
    assert business_reply_text(request, AIMessage(text)) == text


def test_tools_and_machine_data_are_untouched():
    messages = [HumanMessage("继续执行核对。"), receipt()]
    reply = AIMessage(
        "文件已保存。差额为 2,000 元。",
        tool_calls=[{"name": "read_file", "args": {"path": "outputs/销售复核.csv"}, "id": "r"}],
    )
    assert business_reply_text(messages, reply) == reply.text
    assert reply.tool_calls[0]["args"] == {"path": "outputs/销售复核.csv"}


@pytest.mark.parametrize(
    "lead",
    [
        "文件已保存。",
        "已保存至 outputs/销售复核.csv。",
        "文件已保存至 `outputs/销售复核.csv`。",
        "文件已保存到 `outputs/销售复核.csv`。",
    ],
)
@pytest.mark.parametrize("whole", [True, False])
async def test_provisional_confirmation_never_precedes_or_repeats_the_final_answer(lead, whole):
    answer = "申报少 2,000 元。"
    draft = lead + answer
    update = {"type": "state_update", "data": {"messages": [AIMessage(answer)]}}
    usage = {"type": "usage", "usage": {"total_tokens": 19}}

    async def events():
        for part in [draft] if whole else draft:
            yield {"type": "token", "content": part}
        yield usage
        yield update
        yield {"type": "state_snapshot", "data": update["data"]}

    items = [item async for item in chinese_reply_stream(events())]
    assert items[0] is usage
    assert [item["content"] for item in items if item["type"] == "token"] == [answer]


async def test_partial_prefix_releases_on_first_mismatch_without_waiting_for_state():
    async def events():
        yield {"type": "token", "content": "文"}
        yield {"type": "token", "content": "件已损坏"}
        raise RuntimeError("interrupted")

    stream = chinese_reply_stream(events())
    text = (await anext(stream))["content"]
    while len(text) < len("文件已损坏"):
        text += (await anext(stream))["content"]
    assert text == "文件已损坏"
    with pytest.raises(RuntimeError, match="interrupted"):
        await anext(stream)


@pytest.mark.parametrize("stop", ["done", "error", "hitl_required", "tool_call_chunk"])
async def test_interrupted_confirmation_keeps_text_and_control_event_once(stop):
    end = {"type": stop}

    async def events():
        for part in ["文件已", "保存。", "请核对。"]:
            yield {"type": "token", "content": part}
        yield end

    items = [item async for item in chinese_reply_stream(events())]
    assert items[-1] is end
    assert "".join(item["content"] for item in items[:-1]) == "文件已保存。请核对。"
