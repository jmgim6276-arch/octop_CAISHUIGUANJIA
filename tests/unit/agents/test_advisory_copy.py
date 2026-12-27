"""Keep draft delivery and fee authority separate from sales copy."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from octop.infra.agents.threads.advisory_copy import checked_copy, copy_request
from octop.infra.agents.threads.advisory_turn import advisory_brief
from octop.infra.agents.threads.answer_lead import business_reply_text
from octop.infra.agents.threads.chinese_stream import chinese_reply_stream

Q = "客户不想付费，写一张内部报告的话术卡。"
TABLE = "| 功能 | 照说 | 验证 |\n|---|---|---|\n| 内部报告 | 不发给客户也不另收费，只看少了几次返工 | 当场用模拟件核对 |"
DRAFT = TABLE + "\n\n一张卡只谈一个动作。"


def test_no_unauthorized_offer_in_a_sales_card():
    text = business_reply_text([HumanMessage(Q)], AIMessage(DRAFT))
    assert "费用按双方约定" in text
    assert "不另收费" not in text
    assert text.endswith("核对 |")
    assert checked_copy(Q, text) == text
    for extra in ["按原文照抄。", "请翻译成英文。", "按已批准的不另收费条款。"]:
        assert "不另收费" in business_reply_text([HumanMessage(extra + Q)], AIMessage(DRAFT))
    assert checked_copy(Q, TABLE + "\n资料不能带走。").endswith("资料不能带走。")
    assert not copy_request(
        [HumanMessage(Q), ToolMessage("ok", name="write_file", tool_call_id="f")]
    )
    assert not copy_request([HumanMessage(Q), AIMessage("ok"), HumanMessage("再见")])
    assert (
        checked_copy("先出内部讨论稿。", "本稿在对话内交付，未生成文件；只供核对。") == "只供核对。"
    )


def test_private_judgment_is_not_an_additional_deliverable():
    hint = advisory_brief("kxcz-growth-advisor", "给我一条微信，不要透露内部底线。", followup=True)
    assert "只交外发内容" in hint
    assert "两段" not in hint


@pytest.mark.parametrize("with_update", [True, False])
async def test_stream_never_publishes_the_free_offer(with_update):
    messages = [HumanMessage(Q)]
    accepted = business_reply_text(messages, AIMessage(DRAFT))

    async def events():
        yield {
            "type": "tool_result",
            "messages": [ToolMessage("ok", tool_call_id="1", name="read_file")],
        }
        yield {"type": "token", "content": DRAFT}
        if with_update:
            yield {
                "type": "state_update",
                "node": "model",
                "data": {"messages": [AIMessage(accepted)]},
            }
        yield {"type": "done"}

    frames = [v async for v in chinese_reply_stream(events(), messages=messages)]
    assert "".join(v["content"] for v in frames if v["type"] == "token") == accepted
