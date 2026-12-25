"""First-turn path handling before tool validation, never an authorization decision."""

from types import SimpleNamespace

import pytest
from langchain.agents.middleware import ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from octop.infra.agents.middleware.task_tool_selection import TaskToolSelectionMiddleware

TARGET = "outputs/工作说明.csv"


class Request(SimpleNamespace):
    def override(self, **kw):
        return Request(**{**vars(self), **kw})


def proposal(path, *, tool="write_file", explicit=True, allow=True):
    req = Request(
        messages=[
            HumanMessage(
                content="只用以下数据，不联网。"
                + (f"只生成一份文件，保存到 {TARGET}。" if explicit else "讨论工作说明。")
            )
        ],
        tools=[SimpleNamespace(name="read_file")]
        + ([SimpleNamespace(name="write_file")] if allow else []),
        system_message=SystemMessage("测试"),
    )
    a = AIMessage(
        "",
        tool_calls=[
            {"id": "call-1", "name": tool, "args": {"file_path": path, "content": "金额\\n2"}}
        ],
    )
    return req, ModelResponse(result=[a])


async def test_explicit_single_file_uses_the_requested_relative_path_before_approval():
    req, resp = proposal("/root/" + TARGET)

    def reply(selected):
        assert "write_file" in {t.name for t in selected.tools}
        return resp

    async def areply(selected):
        return reply(selected)

    mw = TaskToolSelectionMiddleware()
    for answer in (mw.wrap_model_call(req, reply), await mw.awrap_model_call(req, areply)):
        (call,) = answer.result[0].tool_calls
        assert call["args"] == {"file_path": TARGET, "content": "金额\\n2"}
        assert call["id"] == "call-1" and call["name"] == "write_file"
    assert resp.result[0].tool_calls[0]["args"]["file_path"] == "/root/" + TARGET


@pytest.mark.parametrize(
    "path,kwargs",
    [
        ("/root/outputs/其他.csv", {}),
        ("/root/outputs/../" + TARGET, {}),
        ("C:/other/" + TARGET, {}),
        ("/root/" + TARGET, {"tool": "read_file"}),
        ("/root/" + TARGET, {"allow": False}),
        ("/root/" + TARGET, {"explicit": False}),
    ],
)
def test_no_redirection_for_unrelated_or_ungranted_paths(path, kwargs):
    req, resp = proposal(path, **kwargs)
    assert TaskToolSelectionMiddleware().wrap_model_call(req, lambda _: resp) is resp
