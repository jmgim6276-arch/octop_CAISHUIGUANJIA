from types import SimpleNamespace
from unittest.mock import MagicMock

from langchain_core.messages import HumanMessage, ToolMessage

from octop.infra.agents.middleware.financial_report import report_tools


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
