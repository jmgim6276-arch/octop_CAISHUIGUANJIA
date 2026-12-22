"""Isolated opportunity expert calls, including resumed approvals and scope checks."""

import json
from io import BytesIO
from types import SimpleNamespace

import pytest
from deepagents.backends.local_shell import LocalShellBackend
from deepagents.middleware.filesystem import FilesystemPermission
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from octop_harness.backends.workspace import BackendWorkspace
from openpyxl import load_workbook

from octop.config import OctopConfig
from octop.infra.agents.workspace.file_policy import WorkspaceFilePolicy
from octop.infra.customers.service import CustomerArchive
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import RepoBundle, SharedServices
from octop.infra.opportunities import OpportunityService, template_bytes
from octop.infra.opportunities.tool import needs_approval, opportunity_tool
from octop.infra.utils.paths import PathLayout

SOURCE = "商机台账/样本.xlsx"
SCAN = {"action": "scan", "source_path": SOURCE, "confirmed": True}


@pytest.fixture
def local(tmp_path):
    paths = PathLayout(tmp_path / "home")
    db = SqlitePool(paths.db)
    run_migrations(db)
    services = SharedServices(paths, OctopConfig(), RepoBundle.from_pool(db))
    uid = services.user_repo.create(username="advisor", role="user")
    services.user_repo.create(username="other", role="user")
    services.agent_repo.create(agent_id="LEAD01", user_id=uid, name="商机管理")
    for key, user, channel in (
        ("chat", uid, "dashboard"),
        ("other", 2, "dashboard"),
        ("im", uid, "im"),
    ):
        services.thread_repo.insert(
            thread_id=key, agent_id="LEAD01", user_id=user, channel_type=channel, session_key=key
        )
    root = tmp_path / "workspace"
    root.mkdir()
    ws = BackendWorkspace(
        LocalShellBackend(root_dir=str(root), virtual_mode=True), root, system_files_path=".kxcz"
    )
    tool = opportunity_tool(services, "LEAD01", ws, WorkspaceFilePolicy(ws, None))
    try:
        yield services, ws, tool
    finally:
        db.close()


def workbook():
    book = load_workbook(BytesIO(template_bytes()))
    book["客户"].append(["A", "保密单位", "服务", "江苏", "秘密访谈", "2026-12-16", "秘密变化"])
    book["客户"].append(["B", "保密乙公司", "", "", "", "", "未核实的变化"])
    book["跟进"].append(["A|经营|", "已确认", "保密人员", "2099-01-01", "秘密备注"])
    book["专业预警"].append(["A", "2026", "授权", "2099-12-31", "内控", "内部资料", "底稿"])
    book["产品库"]["B2"] = "定制保密产品"
    return book


def save(book):
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def call(tool, args, cid="", **config):
    # Real ToolNode injects the checkpointed human message after a HITL resume.
    turn = HumanMessage(content="操作", additional_kwargs={"customer_id": cid} if cid else {})
    request = AIMessage(content="", tool_calls=[{"name": tool.name, "args": args, "id": "1"}])
    graph = StateGraph(MessagesState)
    graph.add_node("tools", ToolNode([tool]))
    graph.set_entry_point("tools")
    result = graph.compile().invoke(
        {"messages": [turn, request]},
        config={"configurable": {"thread_id": "chat", **config}},
    )
    return json.loads(result["messages"][-1].content)


def test_private_template_scan_follow_and_rescan(local):
    services, ws, tool = local
    assert "messages" not in tool.tool_call_schema.model_json_schema()["properties"]
    assert not needs_approval(SimpleNamespace(tool_call={"args": {}}))
    for action in ("scan", "follow", "template"):
        assert needs_approval(SimpleNamespace(tool_call={"args": {"action": action}}))
        assert "error" in call(tool, {"action": action})
    assert not ws.exists("商机台账")
    template = call(tool, {"action": "template", "confirmed": True}, user="1")
    assert ws.exists("商机台账")
    (path,) = template["artifacts"]
    assert path.startswith("outputs/") and "客户" in load_workbook(BytesIO(ws.download_bytes(path)))
    raw = save(workbook())
    ws.upload_bytes(SOURCE, raw)
    assert "error" in call(tool, SCAN, conversation_mode="ask")
    result = call(tool, SCAN)
    assert result["scope"] == "batch" and result["has_issues"]
    assert result["counts"] == {"sales": 1}
    assert "保密" not in json.dumps(result, ensure_ascii=False)
    assert "秘密" not in json.dumps(result, ensure_ascii=False)
    item = result["items"][0]
    modify = {"action": "follow", "item_id": item["id"], "status": "报价"}
    assert "error" in call(tool, modify)
    assert call(tool, {**modify, "confirmed": True})["status"] == "报价"
    again = call(tool, {**SCAN, "authorized": True})
    assert again["counts"] == {"review": 1, "sales": 1}
    review = next(r for r in again["items"] if r["kind"] == "review")
    assert "error" in call(tool, {**modify, "item_id": review["id"], "confirmed": True})
    saved = OpportunityService(services.paths.root, 1).list_items()
    lead = next(r for r in saved["items"] if r["kind"] == "sales")
    assert (lead["status"], lead["owner"], lead["note"], lead["next_date"]) == (
        "报价",
        "保密人员",
        "秘密备注",
        "2099-01-01",
    )
    assert ws.download_bytes(SOURCE) == raw


def test_existing_desk_snapshots_are_owner_and_customer_scoped(local):
    services, ws, tool = local
    archive = CustomerArchive(services)
    cid = archive.create_customer(1, {"name": "保密单位"})["id"]
    foreign = archive.create_customer(2, {"name": "保密单位"})["id"]
    book = workbook()
    book["客户"].delete_rows(3)
    service = OpportunityService(services.paths.root, 1)
    old = service.scan(save(book), customer_id=cid, customer_name="保密单位")
    assert call(tool, {}, cid)["items"][0]["id"] == old["items"][0]["id"]
    assert call(tool, {})["total"] == 0
    for kwargs in ({"user": "2"}, {"thread_id": "other"}, {"thread_id": "im"}, {"customer_id": ""}):
        assert "error" in call(tool, {}, cid, **kwargs)
    assert "error" in call(tool, {}, foreign)
    ws.upload_bytes(SOURCE, save(workbook()))
    assert "error" in call(tool, SCAN, cid)
    assert call(tool, {}, cid)["total"] == 1
    assert call(tool, {})["total"] == 0


def test_only_authorized_local_workbook_paths(local):
    services, ws, tool = local
    ws.upload_bytes(SOURCE, save(workbook()))
    for path in (
        "inbound/test.xlsx",
        "../样本.xlsx",
        "商机台账/../样本.xlsx",
        "商机台账/样本.xlsm",
        "商机台账/C:样本.xlsx",
        str(ws.workspace_dir / SOURCE),
    ):
        assert "error" in call(tool, {**SCAN, "source_path": path})
    deny = FilesystemPermission(operations=["read"], paths=["/**"], mode="deny")
    blocked = opportunity_tool(services, "LEAD01", ws, WorkspaceFilePolicy(ws, [deny]))
    assert "error" in call(blocked, SCAN)
    assert call(tool, {})["total"] == 0


def test_automatic_session_approval_cannot_write(local):
    services, ws, tool = local
    for policy in ({"mode": "allow_all"}, {"mode": "allow_tools", "tools": [tool.name]}):
        services.thread_repo.update_composer("chat", hitl_policy=json.dumps(policy))
        result = call(tool, {"action": "template", "confirmed": True})
        assert "逐次审批" in result["error"]
        assert not ws.exists("商机台账")
        assert call(tool, {})["total"] == 0
