"""Verify the execution-mode file workflow without running a shell or a provider."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from deepagents.backends import FilesystemBackend
from deepagents.middleware.filesystem import FilesystemMiddleware, FilesystemPermission
from langchain.agents import create_agent
from langchain.agents.middleware import HumanInTheLoopMiddleware, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from octop_harness.backends.local_shell import HarnessLocalShellBackend
from octop_harness.backends.workspace import BackendWorkspace
from octop_harness.middleware.conversation_mode import ConversationModeMiddleware
from octop_harness.middleware.filesystem_guard import FilesystemGuardMiddleware
from octop_harness.security.models import SecurityPolicy

from octop.infra.agents.middleware.task_tool_selection import TaskToolSelectionMiddleware
from octop.infra.agents.security.action_confirmation import (
    ActionConfirmationMiddleware,
    ActionPlanMiddleware,
    ActionPolicy,
)


class _Model(FakeMessagesListChatModel):
    def bind_tools(self, *_: Any, **__: Any) -> "_Model":
        return self


class _NoShell(HarnessLocalShellBackend):
    def execute(self, *args, **kwargs):
        pytest.fail("unexpected shell invocation")

    async def aexecute(self, *args, **kwargs):
        pytest.fail("unexpected shell invocation")


@pytest.mark.asyncio
async def test_craft_lists_workspace_twice_without_shell_or_confirmation(tmp_path: Path) -> None:
    workspace = tmp_path / "expert"
    (workspace / "inbound").mkdir(parents=True)
    (workspace / "inbound" / "test.csv").write_text("1,2")
    (workspace / "restricted").mkdir()
    (workspace / "restricted" / "secret.csv").write_text("3,4")
    backend = _NoShell(root_dir=tmp_path, workspace_dir=workspace, virtual_mode=True)
    ws = BackendWorkspace(backend, workspace)
    deny = FilesystemPermission(operations=["read"], paths=["/expert/restricted/**"], mode="deny")

    def listing(i: int, cmd: str) -> AIMessage:
        call = {"name": "execute", "args": {"command": cmd}, "id": f"call{i}"}
        return AIMessage("", tool_calls=[call])

    policy = ActionPolicy(ws)
    graph = create_agent(
        model=_Model(
            responses=[
                listing(1, "ls -la"),
                listing(2, "ls ./inbound"),
                listing(3, "dir /b restricted"),
                AIMessage("done"),
            ]
        ),
        middleware=[
            FilesystemMiddleware(backend=backend),
            FilesystemGuardMiddleware(
                [deny], root_dir=tmp_path, workspace_dir=workspace, workspace=ws
            ),
            TaskToolSelectionMiddleware(
                workspace=ws, security=SecurityPolicy.defaults(), disabled_tools=frozenset
            ),
            ActionConfirmationMiddleware(policy),
            ActionPlanMiddleware(policy),
            ConversationModeMiddleware(),
            HumanInTheLoopMiddleware(interrupt_on=policy.merge_interrupts(None)),
        ],
        checkpointer=InMemorySaver(),
    )
    result = await graph.ainvoke(
        {"messages": [("user", "请分析这些账表")]},
        {"configurable": {"thread_id": "test", "conversation_mode": "craft"}},
    )
    assert not result.get("__interrupt__")
    messages = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert [m.name for m in messages] == ["ls", "ls", "ls"]
    assert "inbound" in messages[0].content and "test.csv" in messages[1].content
    assert messages[2].status == "error" and "secret.csv" not in messages[2].content
    assert result["messages"][-1].content == "done"


def _listing(
    tmp_path: Path, command: str, *, mode="craft", policy=None, disabled=(), history=(), choice=None
):
    ws = BackendWorkspace(FilesystemBackend(root_dir=tmp_path), tmp_path)
    middleware = TaskToolSelectionMiddleware(
        workspace=ws, security=policy or SecurityPolicy.defaults(), disabled_tools=lambda: disabled
    )
    request = SimpleNamespace(
        tools=[SimpleNamespace(name="execute"), SimpleNamespace(name="ls")],
        messages=[HumanMessage("请分析这些账表"), *history],
        runtime=SimpleNamespace(configurable={"conversation_mode": mode}),
        tool_choice=choice,
    )
    call = {"name": "execute", "id": "id", "args": {"command": command}}
    answer = ModelResponse(result=[AIMessage("", tool_calls=[call])])
    return middleware.wrap_model_call(request, lambda _: answer).result[0].tool_calls[0]


@pytest.mark.parametrize(
    "command,expected",
    [
        ("ls -lah ./inbound/", "/inbound"),
        ("ls ./", "/"),
        ("ls .kxcz/skills", "/.kxcz/skills"),
        ('ls -la "财务 资料"', "/财务 资料"),
        (r"dir /b .\inbound", "/inbound"),
        (r"Get-ChildItem -Name .\账表", "/账表"),
    ],
)
def test_windows_and_posix_listing_is_a_native_tool(tmp_path, command, expected):
    call = _listing(tmp_path, command)
    assert call["name"] == "ls" and call["args"] == {"path": expected}
    assert call["id"] == "id"


@pytest.mark.parametrize(
    "command",
    [
        "ls; echo ok",
        "ls -l | head",
        "ls -l > report.csv",
        "ls -la && dir",
        "ls -la\nwhoami",
        "ls -la $(pwd)",
        "ls -la ../outside",
        "ls -la /etc",
        "dir /b %TEMP%",
        "dir /b & dir",
        "Get-ChildItem -Recurse",
        r"dir \\server\share",
        r"ls C:\Users",
        "ls -la >NUL",
        "python -c 'print(1)'",
    ],
)
def test_ambiguous_or_effectful_commands_keep_mandatory_review(tmp_path, command):
    call = _listing(tmp_path, command)
    assert call["name"] == "execute" and call["args"] == {"command": command}
    assert ActionPolicy(None).reason(call["name"], call["args"])


@pytest.mark.parametrize(
    "options",
    [
        {"mode": "ask"},
        {"mode": "plan"},
        {"disabled": ("ls",)},
        {"disabled": ("execute",)},
        {"choice": {"type": "tool", "name": "execute"}},
        {"policy": SecurityPolicy.from_dict({"hitl": {"enabled": True}})},
        {"policy": SecurityPolicy.from_dict({"tool_guard": {"mode": "require_approval"}})},
    ],
)
def test_listing_respects_explicit_restrictions(tmp_path, options):
    assert _listing(tmp_path, "ls -la", **options)["name"] == "execute"


@pytest.mark.parametrize("name", ["execute", "ls", None])
def test_do_not_switch_tools_after_a_denied_request(tmp_path, name):
    rejected = ToolMessage(
        "User declined this action.", name=name, tool_call_id="old", status="error"
    )
    call = _listing(tmp_path, "ls -la", history=[rejected])
    assert call["name"] == "execute"
    assert ActionPolicy(None).reason(call["name"], call["args"])
    new_turn = [rejected, HumanMessage("重新查看资料")]
    assert _listing(tmp_path, "ls -la", history=new_turn)["name"] == "ls"


@pytest.mark.parametrize("command", ["ls", "dir"])
def test_unavailable_native_listing_does_not_grant_shell_access(tmp_path, command):
    assert _listing(tmp_path, command)["name"] == "ls"
    call = _listing(tmp_path, command, disabled=["ls"])
    assert call["name"] == "execute"
    assert ActionPolicy(None).reason(call["name"], call["args"])
    rule = ActionPolicy(None).merge_interrupts(None)["execute"]
    assert rule["when"](SimpleNamespace(state={}, tool_call=call))


@pytest.mark.asyncio
async def test_new_report_is_created_once_and_overwrite_waits_for_review(tmp_path: Path) -> None:
    backend = FilesystemBackend(root_dir=tmp_path)
    policy = ActionPolicy(BackendWorkspace(backend, tmp_path))

    def report(i: int, content: str) -> AIMessage:
        args = {"file_path": "outputs/经营分析.md", "content": content}
        return AIMessage("", tool_calls=[{"id": str(i), "name": "write_file", "args": args}])

    graph = create_agent(
        model=_Model(responses=[report(1, "已核对"), report(2, "覆盖"), AIMessage("done")]),
        middleware=[
            FilesystemMiddleware(backend=backend),
            ActionConfirmationMiddleware(policy),
            ActionPlanMiddleware(policy),
            ConversationModeMiddleware(),
            HumanInTheLoopMiddleware(interrupt_on=policy.merge_interrupts(None)),
        ],
        checkpointer=InMemorySaver(),
    )
    config = {"configurable": {"thread_id": "test", "conversation_mode": "craft"}}
    result = await graph.ainvoke({"messages": [("user", "生成经营分析报告")]}, config)
    target = tmp_path / "outputs" / "经营分析.md"
    assert target.read_text(encoding="utf-8") == "已核对"
    assert result["__interrupt__"][0].value["action_requests"][0]["requires_confirmation"]
    await graph.ainvoke(Command(resume={"decisions": [{"type": "reject"}]}), config)
    assert target.read_text(encoding="utf-8") == "已核对"
