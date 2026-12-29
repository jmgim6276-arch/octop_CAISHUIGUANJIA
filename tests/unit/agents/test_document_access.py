"""Customer documents stay local and selected pages are available as plain text."""

from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import HumanMessage, ToolMessage
from octop_harness.backends.workspace import BackendWorkspace
from openpyxl import Workbook

from octop.infra.agents.middleware.binary_read_guard import BinaryReadGuardMiddleware
from octop.infra.agents.workspace.document_access import DocumentAccess
from octop.infra.agents.workspace.file_policy import WorkspaceFilePolicy


async def _never(_: Any) -> Any:
    raise AssertionError("must not let the provider see raw binary content")


def _request(path: str, selected: str) -> Any:
    item = {"kind": "file", "workspace_path": selected, "filename": Path(selected).name}
    message = HumanMessage("分析账表", additional_kwargs={"octop_inbound_attachments": [item]})
    return SimpleNamespace(
        tool_call={
            "name": "read_file",
            "id": "next",
            "args": {"file_path": path, "offset": 1, "limit": 1},
        },
        state={"messages": [message]},
    )


async def test_read_selected_sheet_by_visible_row_without_shell(tmp_path: Path) -> None:
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["项目", "金额"])
    sheet.append(["营业收入", 12345])
    sheet.append(["净利润", 2030])
    buf = BytesIO()
    book.save(buf)
    (tmp_path / "inbound").mkdir()
    key = "inbound/123_报表.xlsx"
    (tmp_path / key).write_bytes(buf.getvalue())
    access = DocumentAccess(WorkspaceFilePolicy(BackendWorkspace(None, tmp_path), None))
    guard = BinaryReadGuardMiddleware(access)
    msg = await guard.awrap_tool_call(_request("/" + key, key), _never)
    assert isinstance(msg, ToolMessage) and msg.status == "success"
    assert isinstance(msg.content, str)
    assert "营业收入" in msg.content and "12345" in msg.content and "净利润" not in msg.content
    assert "base64" not in msg.content
    other = await guard.awrap_tool_call(_request("/" + key, "inbound/other.xlsx"), _never)
    assert isinstance(other, ToolMessage) and other.status == "error"
    assert "12345" not in other.content


@pytest.mark.parametrize(
    "path",
    [
        "../outside.pdf",
        "/inbound/private.pdf",
        "inbound/../x.pdf",
        "inbound/a:other.pdf",
        "inbound/sub\\x.pdf",
        "inbound/other.py",
    ],
)
async def test_no_path_escape_or_arbitrary_files(tmp_path: Path, path: str) -> None:
    access = DocumentAccess(WorkspaceFilePolicy(BackendWorkspace(None, tmp_path), None))
    with pytest.raises(PermissionError):
        await access.read(path)


async def test_explicit_file_restriction_has_priority(tmp_path: Path) -> None:
    from deepagents.middleware.filesystem import FilesystemPermission

    key = "inbound/report.pdf"
    (tmp_path / "inbound").mkdir()
    (tmp_path / key).write_bytes(b"private")
    rule = FilesystemPermission(operations=["read"], paths=["/inbound/**"], mode="deny")
    access = DocumentAccess(WorkspaceFilePolicy(BackendWorkspace(None, tmp_path), [rule]))
    with pytest.raises(PermissionError):
        await access.read(key)


async def test_shared_file_cannot_be_previewed(tmp_path: Path) -> None:
    key = "inbound/report.pdf"
    (tmp_path / "inbound").mkdir()
    private = tmp_path / "private.pdf"
    private.write_bytes(b"private")
    (tmp_path / key).hardlink_to(private)
    access = DocumentAccess(WorkspaceFilePolicy(BackendWorkspace(None, tmp_path), None))
    with pytest.raises(PermissionError):
        await access.read(key)


async def test_read_approval_is_required_before_any_content_is_sent(tmp_path: Path):
    from deepagents.backends import FilesystemBackend
    from deepagents.middleware.filesystem import FilesystemMiddleware
    from langchain.agents import create_agent
    from langchain.agents.middleware import HumanInTheLoopMiddleware
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import Command
    from octop_harness.config import HarnessAgentConfig

    from octop.infra.agents.middleware.attachment_excerpt import document_middleware

    ws = BackendWorkspace(FilesystemBackend(root_dir=tmp_path, virtual_mode=True), tmp_path)
    key = "inbound/123_往来.xlsx"
    (tmp_path / "inbound").mkdir()
    wb = Workbook()
    wb.active.append(["余额", 73842, "13800001111"])
    wb.save(tmp_path / key)
    interrupt = {"read_file": {"allowed_decisions": ["approve", "reject"]}}
    cfg = HarnessAgentConfig(
        workspace_dir=tmp_path, interrupt_on=interrupt, pii_enabled=True, pii_strategy="mask"
    )
    seen = []

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, *args, **kwargs):
            return self

        def _generate(self, messages, *args, **kwargs):
            seen.append([m.content for m in messages])
            return super()._generate(messages, *args, **kwargs)

    graph = create_agent(
        model=Model(
            responses=[
                AIMessage(
                    "",
                    tool_calls=[{"name": "read_file", "args": {"file_path": "/" + key}, "id": "t"}],
                ),
                AIMessage("完成"),
            ]
        ),
        checkpointer=InMemorySaver(),
        middleware=[
            FilesystemMiddleware(backend=ws.backend),
            *document_middleware(WorkspaceFilePolicy(ws, None), cfg, local=True),
            HumanInTheLoopMiddleware(interrupt_on=interrupt),
        ],
    )
    config = {"configurable": {"thread_id": "explicit"}}
    result = await graph.ainvoke({"messages": _request(key, key).state["messages"]}, config)
    assert result.get("__interrupt__") and "73842" not in str(seen)
    await graph.ainvoke(Command(resume={"decisions": [{"type": "approve"}]}), config)
    assert "73842" in str(seen[-1]) and "13800001111" not in str(seen)


async def test_customer_upload_to_report_without_approval_then_protect_overwrite(tmp_path: Path):
    from deepagents.backends import FilesystemBackend
    from deepagents.middleware.filesystem import FilesystemMiddleware
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import Command
    from octop_gateway.models import FileContent
    from octop_harness.middleware.conversation_mode import ConversationModeMiddleware

    from octop.infra.agents.middleware.attachment_excerpt import AttachmentExcerptMiddleware
    from octop.infra.agents.security.action_confirmation import (
        ActionConfirmationMiddleware,
        ActionPlanMiddleware,
        ActionPolicy,
    )
    from octop.infra.gateway.media.attachment_hints import inbound_attachments_from_parts
    from octop.infra.gateway.media.inbound_store import write_inbound

    workspace = BackendWorkspace(FilesystemBackend(root_dir=tmp_path, virtual_mode=True), tmp_path)
    access = DocumentAccess(WorkspaceFilePolicy(workspace, None))
    book = Workbook()
    book.active.append(["资产", "金额"])
    for i in range(1, 100):
        book.active.append([f"科目{i}", i * 2])
    book.active.append(["应收账款", 49271])
    raw = BytesIO()
    book.save(raw)
    stored = await write_inbound(
        workspace,
        raw.getvalue(),
        filename="期末余额表.xlsx",
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    files = inbound_attachments_from_parts(
        [FileContent(local_path=stored.path, filename="期末余额表.xlsx")]
    )
    user = HumanMessage(
        "请核对期末应收账款并生成一份风险报告",
        additional_kwargs={"octop_inbound_attachments": files},
    )
    policy = ActionPolicy(workspace)
    reads = []

    class Recorder(FakeMessagesListChatModel):
        def bind_tools(self, *args, **kwargs):
            return self

        def _generate(self, messages, *args, **kwargs):
            reads.append([m.content for m in messages])
            return super()._generate(messages, *args, **kwargs)

    def call(name, key, **args):
        return AIMessage("", tool_calls=[{"name": name, "args": args, "id": key}])

    target = "outputs/风险报告.md"
    model = Recorder(
        responses=[
            call("read_file", "more", file_path="/" + stored.path, offset=100, limit=10),
            call("write_file", "save", file_path="/" + target, content="应收账款 49271"),
            AIMessage("报告已生成"),
            call("write_file", "replace", file_path="/" + target, content="不应覆盖"),
            AIMessage("保留原件"),
        ]
    )
    graph = create_agent(
        model=model,
        checkpointer=InMemorySaver(),
        middleware=[
            FilesystemMiddleware(backend=workspace.backend),
            ConversationModeMiddleware(),
            ActionConfirmationMiddleware(policy),
            ActionPlanMiddleware(policy),
            BinaryReadGuardMiddleware(access),
            AttachmentExcerptMiddleware(access.read),
        ],
    )
    config = {"configurable": {"thread_id": "customer-test", "conversation_mode": "craft"}}
    result = await graph.ainvoke({"messages": [user]}, config)
    assert not result.get("__interrupt__")
    assert "科目1" in str(reads[0]) and "49271" not in str(reads[0])
    assert "49271" in str(reads[1])
    assert (tmp_path / target).read_text(encoding="utf-8") == "应收账款 49271"
    result = await graph.ainvoke({"messages": [HumanMessage("再保存一份")]}, config)
    assert result["__interrupt__"][0].value["action_requests"][0]["requires_confirmation"]
    await graph.ainvoke(Command(resume={"decisions": [{"type": "reject"}]}), config)
    assert (tmp_path / target).read_text(encoding="utf-8") == "应收账款 49271"
