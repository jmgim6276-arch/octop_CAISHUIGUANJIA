from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from langchain.agents.middleware import ModelRequest
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_openai import ChatOpenAI

from octop.infra.agents.middleware.financial_report import (
    FinancialReportMiddleware,
    offline_report_path,
    report_tools,
)
from octop.infra.agents.middleware.reasoning import CONFIG_KEY


def test_offline_report_keeps_calculation_and_only_accepts_current_receipt() -> None:
    prompt = HumanMessage(content="做一份经营报告，保存为 outputs/报告.md。无需联网。")
    receipt = ToolMessage(
        content="saved",
        tool_call_id="c",
        additional_kwargs={"kxcz_verified_output": "outputs/报告.md"},
    )
    request = MagicMock()
    request.system_message = None
    request.tools = [
        SimpleNamespace(name=name)
        for name in ("write_todos", "execute", "read_file", "edit_file", "browser_use")
    ]
    request.messages = [receipt, prompt]
    report_tools(request)
    first = request.override.call_args.kwargs
    assert [t.name for t in first["tools"]] == ["execute", "read_file", "edit_file"]
    assert "system_message" not in first
    request.messages = [prompt, receipt]
    report_tools(request)
    assert "校验快照" in str(request.override.call_args.kwargs["system_message"].content)
    request.messages.append(HumanMessage(content="请核对附件并联网补充时效依据。"))
    assert report_tools(request) is request


@pytest.mark.parametrize("restriction", ["禁止联网", "请勿联网", "仅依据给定数据", "无需联网"])
def test_offline_report_recognizes_an_explicit_single_destination(restriction):
    assert (
        offline_report_path(f"请完成经营复盘，保存为outputs/季度/简报.md。{restriction}。")
        == "outputs/季度/简报.md"
    )
    assert (
        offline_report_path(f"做报告。{restriction}。写入 `/outputs/分析.md`") == "outputs/分析.md"
    )


@pytest.mark.parametrize(
    "suffix",
    [
        "还要输入第二份 outputs/第二份.md。",
        "请先查找工作区文件。",
        "需读取附件。",
        "先列出目录。",
        "请用 glob 查找所有 *.csv。",
        "请先用 ls。",
        "先列出所有文件。",
        "要调用task核查。",
        "用子专家分工。",
        "并行核查不同工作表。",
        "保存后回读全文。",
        "重新打开文件核实。",
    ],
)
def test_offline_marker_does_not_displace_required_tools(suffix):
    assert offline_report_path("做经营报告。禁止联网。保存为 outputs/财务.md。" + suffix) is None


@pytest.mark.parametrize(
    "next_tool",
    [
        ToolMessage(content="error", tool_call_id="b", status="error"),
        ToolMessage(
            content="ok",
            tool_call_id="b",
            additional_kwargs={"kxcz_verified_output": "outputs/其他.md"},
        ),
    ],
)
def test_receipt_is_for_last_successful_save_and_preserves_source(next_tool):
    prompt = HumanMessage(content="禁止联网，写一份经营复盘，保存为 outputs/季度.md。")
    saved = ToolMessage(
        content="ok",
        tool_call_id="a",
        additional_kwargs={"kxcz_verified_output": "outputs/季度.md"},
    )
    request = MagicMock()
    source = SystemMessage(content="expert", id="system", additional_kwargs={"example": True})
    request.system_message = source
    request.messages = [prompt, saved]
    request.tools = [
        SimpleNamespace(name=n)
        for n in ("ls", "read_file", "edit_file", "ask_user_question", "write_file")
    ]
    report_tools(request)
    args = request.override.call_args.kwargs
    assert "校验快照" in args["system_message"].text
    assert args["system_message"].id == "system"
    assert args["system_message"].additional_kwargs == source.additional_kwargs
    assert source.content == "expert"
    assert [t.name for t in args["tools"]] == [
        "read_file",
        "edit_file",
        "ask_user_question",
        "write_file",
    ]
    request.messages.append(next_tool)
    report_tools(request)
    assert "校验快照" not in request.override.call_args.kwargs["system_message"].text


def test_new_expert_reuses_verified_output_without_changing_tool_access():
    question = HumanMessage(
        "本月开支40万元，按给定数据写约400字的月度报告。禁止联网，写入 outputs/月度.md。"
    )
    receipt = ToolMessage(
        content="ok",
        tool_call_id="this",
        name="write_file",
        additional_kwargs={"kxcz_verified_output": "outputs/月度.md", "kxcz_verified_chars": 405},
    )
    model = ChatOpenAI(model="qwen3.8-flash", api_key="test")
    cfg = {"model": "kxcz-company/qwen3.8-flash"}
    req = ModelRequest(
        model=model,
        messages=[question, receipt],
        system_message=SystemMessage("scope"),
        runtime=SimpleNamespace(configurable=cfg),
        tools=[SimpleNamespace(name=n) for n in ("task", "ls", "read_file", "edit_file")],
    )
    mw = FinancialReportMiddleware(restrict_tools=False)
    result = mw.prepare(req)
    assert result.tools == req.tools
    assert "405个" in result.system_message.text and "正文一致" in result.system_message.text
    assert result.model.extra_body == {"enable_thinking": True, "thinking_budget": 768}
    assert not model.extra_body
    units = HumanMessage(
        "单位为万元，收入220、成本130。请写约500字的季度经营复盘，"
        "保存为 outputs/本季.md，仅依据给定数据。"
    )
    assert mw.prepare(req.override(messages=[units])).model.extra_body["thinking_budget"] == 768
    for override in ({"conversation_mode": "plan"}, {"model": "mine/qwen3.8-flash"}):
        other = req.override(runtime=SimpleNamespace(configurable={**cfg, **override}))
        assert mw.prepare(other) is other
    for override in (
        {CONFIG_KEY: {"extra_body": {"enable_thinking": True}}},
        {"model": "kxcz-company/qwen3.7-plus"},
    ):
        manual = req.override(runtime=SimpleNamespace(configurable={**cfg, **override}))
        assert mw.prepare(manual).model is model
    for text in ("逐项按法规审核。", "用于审计。", "要详细复核。", "需要最新政策。"):
        full = req.override(messages=[HumanMessage(question.text + text)])
        assert mw.prepare(full).model is model
    for messages in (
        [receipt, question],
        [question, receipt, ToolMessage(content="failed", tool_call_id="later", status="error")],
    ):
        assert "405个" not in mw.prepare(req.override(messages=messages)).system_message.text
