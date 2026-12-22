"""Use only tools granted to the current expert and current turn."""

from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from octop.infra.agents.middleware.task_tool_selection import (
    TaskToolSelectionMiddleware,
    select_task_tools,
)


class Request(SimpleNamespace):
    def override(self, **kwargs):
        return Request(**{**self.__dict__, **kwargs})


def request(text, **kwargs):
    return Request(
        messages=[HumanMessage(content=[{"type": "text", "text": text}], additional_kwargs=kwargs)],
        system_message=SystemMessage(content="original"),
        tools=[
            SimpleNamespace(name=name)
            for name in (
                "web_fetch",
                "search_knowledge",
                "read_file",
                "reconcile_invoice_ledger",
                "ask_user_question",
            )
        ],
    )


@pytest.mark.parametrize(
    ("text", "first"),
    [
        ("请根据我提供的发票整理台账", "reconcile_invoice_ledger"),
        ("请核对我提供的合同和发票", "read_file"),
        ("请查阅我有权使用的制度资料，说明报销需要哪些凭证", "search_knowledge"),
        ("请根据我提供的两期经营数据，整理一份经营月报", "read_file"),
    ],
)
def test_route_current_turn(text, first):
    req = request(text)
    routed = select_task_tools(req)
    assert routed.tools[0].name == first
    assert "web_fetch" not in {tool.name for tool in routed.tools}
    assert req.tools[0].name == "web_fetch"
    assert req.system_message.content == "original"
    assert "original" in routed.system_message.text


def test_no_access_no_tool_and_no_cross_turn_choice():
    req = request("报销制度")
    req.tools = [req.tools[2]]
    routed = select_task_tools(req)
    assert list(routed.tools) == req.tools
    assert "上传制度文件" in routed.system_message.text
    req.messages.append(HumanMessage(content="hello"))
    assert select_task_tools(req) is req


@pytest.mark.asyncio
async def test_explicit_scope_and_completed_work():
    req = request("发票", octop_composer_context={"connectors": ["selected"]})
    req.messages.append(
        ToolMessage(name="reconcile_invoice_ledger", tool_call_id="ok", content="ok")
    )

    async def handler(message):
        return message

    result = await TaskToolSelectionMiddleware().awrap_model_call(req, handler)
    assert result.tools[0].name == "read_file"
    assert {t.name for t in result.tools} == {t.name for t in req.tools}


def test_explicit_offline_overrides_keyword_and_explanations_are_not_actions():
    offline = select_task_tools(
        request("请不联网核对合同", octop_composer_context={"skills": ["contract"]})
    )
    assert "web_fetch" not in {tool.name for tool in offline.tools}
    info = request("发票是什么？")
    assert select_task_tools(info) is info
