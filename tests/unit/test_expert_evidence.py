"""The private expert path from a read-only lookup to the captured report."""

from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from octop.infra.agents.security import action_confirmation as approvals
from octop.infra.agents.threads.deliverables import TurnDeliverables
from octop.infra.evidence import tool
from octop.infra.evidence.journal import CitationJournal

SOURCE = {
    "source": "企享云法规库",
    "title": "示例政策",
    "document_number": "财税〔2025〕1号",
    "content": "第一条 本文仅用于测试。\n第二条 凭证应当留存备查。",
    "effective": "全文有效",
    "valid_from": "2025-01-01",
    "valid_until": "2025-12-31",
}
CITE = {
    "reference": "示例政策",
    "article": "第二条",
    "quote": "凭证应当留存备查。",
    "as_of": "2025-02-01",
}
LINE = "2025-02-01 《示例政策》第二条“凭证应当留存备查。”"
SCOPE = (7, "thread", "customer")


@pytest.fixture
def pilot(monkeypatch):
    agent = Obj(kind="expert", is_shared=False, user_id=7)
    user = Obj(disabled=False, role="member", permissions=["connectors"])
    thread = Obj(
        channel_type="dashboard",
        agent_id="agent",
        user_id=7,
        conversation_mode="craft",
        hitl_policy=None,
    )
    rows = [
        Obj(kind="qxy-open", user_id=7, status="active", shared=False, has_credentials=True),
        Obj(kind="opencpai", user_id=7, status="active", shared=True, has_credentials=True),
        Obj(kind="opencpai", user_id=8, status="active", shared=False, has_credentials=True),
    ]
    services = Obj(
        agent_repo=Obj(get=lambda _: agent),
        thread_repo=Obj(get=lambda _: thread),
        user_repo=Obj(get=lambda _: user),
        connector_repo=Obj(list_by_user=lambda _: rows),
    )
    journal = CitationJournal()
    invoke_tool = tool.evidence_tool(services, Mock(), "agent", journal)
    client = Mock()
    client.search.return_value = [{"policy_id": "123", "title": "示例政策"}]
    client.detail.side_effect = lambda **kw: SOURCE.copy()
    keys = Mock(return_value=("private-key", "private-secret"))
    mcp = AsyncMock(
        return_value={
            "ok": True,
            "title": "示例政策",
            "page_id": "p1",
            "content": SOURCE["content"],
        }
    )
    monkeypatch.setattr(tool, "private_keys", keys)
    monkeypatch.setattr(tool, "QxyLegislation", Mock(return_value=client))
    monkeypatch.setattr(tool, "lookup_knowledge", mcp)
    config = {"user": 7, "thread_id": "thread"}
    messages = [HumanMessage(content="查政策", additional_kwargs={"customer_id": "customer"})]

    async def call(action, **params):
        return await invoke_tool.ainvoke(
            {"action": action, "messages": messages, **params}, config={"configurable": config}
        )

    return Obj(
        call=call,
        agent=agent,
        user=user,
        thread=thread,
        journal=journal,
        keys=keys,
        client=client,
        mcp=mcp,
        config=config,
        messages=messages,
        structured=invoke_tool,
    )


@pytest.mark.asyncio
async def test_source_search_read_review_and_capture(pilot, tmp_path: Path):
    p = pilot
    assert "messages" not in p.structured.tool_call_schema.model_fields
    assert (await p.call("sources"))["providers"] == ["qxy-open"]
    p.keys.assert_not_called()
    approved = {"provider": "qxy-open", "confirmed": True}
    results = await p.call("search", keyword="示例", **approved)
    assert "evidence_id" not in results
    assert "error" in await p.call("review", evidence_id="123", **CITE)
    detail = await p.call("read", document_id=results["results"][0]["policy_id"], **approved)
    key = detail["evidence_id"]
    assert "private-" not in str(detail)
    receipt = await p.call("review", evidence_id=key, **CITE)
    assert receipt["text_status"] == "匹配" and receipt["status"] == "已核对"
    assert p.keys.call_count == 2
    store = TurnDeliverables(tmp_path / "profile", "thread")
    ws = tmp_path / "workspace"
    original = ws / "outputs/报告.md"
    original.parent.mkdir(parents=True)
    original.write_text(LINE, encoding="utf8")
    item = store.capture(
        ws,
        "outputs/报告.md",
        "call",
        created=True,
        citation_review=lambda text: p.journal.report(SCOPE, text),
    )
    assert item and "已核对" in item["citation_review"]
    assert original.read_text(encoding="utf8") == LINE
    original.write_text("别的版本", encoding="utf8")
    snapshot = store.reading(item["id"])
    assert (
        snapshot
        and "企享云法规库" in snapshot[1].decode()
        and "别的版本" not in snapshot[1].decode()
    )
    assert p.journal.report(SCOPE, "无依据的普通正文") == ""
    for modified in ("第二条", "示例政策", "留存备查", "2025-02-01"):
        assert "已核对" not in p.journal.report(SCOPE, LINE.replace(modified, "其他"))
    assert "已核对" not in p.journal.report(SCOPE, LINE.replace("《示例", "《其他示例"))
    p.mcp.assert_not_called()


@pytest.mark.asyncio
async def test_knowledge_query_cannot_verify_effective_date(pilot):
    opts = {"provider": "opencpai", "confirmed": True}
    search = await pilot.call("search", keyword="会计准则", **opts)
    assert "evidence_id" not in search
    page = await pilot.call("read", document_id="p1", **opts)
    assert pilot.mcp.await_args.kwargs == {"user_id": 7, "query": "", "page_id": "p1", "offset": 0}
    receipt = await pilot.call("review", evidence_id=page["evidence_id"], **CITE)
    assert receipt["status"] == "待复核" and receipt["text_status"] == "匹配"
    pilot.mcp.return_value = {"ok": False, "error": "reauthorize", "detail": "private-token"}
    error = await pilot.call("read", document_id="p1", **opts)
    assert "重新授权" in error["error"] and "private-token" not in str(error)
    pilot.keys.assert_not_called()


@pytest.mark.parametrize(
    ("obj", "key", "val"),
    [
        ("user", "disabled", True),
        ("user", "permissions", []),
        ("agent", "is_shared", True),
        ("agent", "kind", "assistant"),
        ("agent", "user_id", 8),
        ("thread", "agent_id", "another"),
        ("thread", "user_id", 9),
        ("thread", "conversation_mode", "chat"),
        ("thread", "channel_type", "im"),
        ("thread", "hitl_policy", '{"mode":"allow_all"}'),
        ("config", "ls_agent_type", "subagent"),
        ("config", "user", 3),
        ("config", "customer_id", "other"),
    ],
)
@pytest.mark.asyncio
async def test_no_lookup_outside_authorized_context(pilot, obj, key, val):
    if obj == "config":
        pilot.config[key] = val
    else:
        setattr(getattr(pilot, obj), key, val)
    for provider in ("opencpai", "qxy-open"):
        assert "error" in await pilot.call(
            "search", keyword="法规", provider=provider, confirmed=True
        )
    pilot.keys.assert_not_called()
    pilot.mcp.assert_not_called()


@pytest.mark.asyncio
async def test_invalid_requests_and_missing_confirmation(pilot):
    for params in (
        {"keyword": "法规", "confirmed": False},
        {"document_id": "123", "keyword": "法规"},
        {"keyword": "法规", "offset": 1},
        {},
    ):
        assert "error" in await pilot.call(
            "search", provider="qxy-open", **{"confirmed": True, **params}
        )
    pilot.messages.clear()
    assert "error" in await pilot.call(
        "read", provider="opencpai", document_id="p1", confirmed=True
    )
    pilot.keys.assert_not_called()
    pilot.mcp.assert_not_called()


def test_external_calls_require_approval_of_the_exact_query(monkeypatch):
    policy = approvals.ActionPolicy(Mock())
    for action in ("review", "sources", "search", "read", "unknown"):
        assert bool(policy.reason(tool.TOOL_NAME, {"action": action})) == (
            action not in {"review", "sources"}
        )
    args = {
        "action": "search",
        "provider": "opencpai",
        "keyword": "收入准则",
        "confirmed": True,
        "quote": "私有内容",
    }
    call = {"id": "one", "name": tool.TOOL_NAME, "args": args}
    state = {"messages": [AIMessage(content="", tool_calls=[call])]}
    state.update(approvals.ActionPlanMiddleware(policy).after_model(state, None))
    confirm = approvals.ActionConfirmationMiddleware(policy)
    request = Obj(state={}, tool_call=call)
    assert confirm._blocked(request)
    prompt = Mock(return_value={"decisions": [{"type": "approve"}]})
    monkeypatch.setattr(approvals, "interrupt", prompt)
    request.state = confirm.after_model(state, None)
    summary = prompt.call_args.args[0]["action_requests"][0]
    assert summary["requires_confirmation"] and summary["args"]["keyword"] == "收入准则"
    assert "私有内容" not in str(summary)
    assert not confirm._blocked(request)
    request.tool_call = {**call, "args": {**args, "keyword": "其他"}}
    assert confirm._blocked(request)
    prompt.return_value = {"decisions": [{"type": "reject"}]}
    refused = confirm.after_model(state, None)
    assert refused["messages"][0].status == "error" and not refused["action_review"]


def test_journal_expiry(monkeypatch):
    journal = CitationJournal()
    token = journal.remember(SCOPE, SOURCE)
    for scope in ((8, "thread", "customer"), (7, "other", "customer"), (7, "thread", "other")):
        assert "error" in journal.review(scope, token, **CITE)
    assert journal.review(SCOPE, token, **CITE)["status"] == "已核对"
    assert "已核对" not in journal.report((7, "thread", ""), LINE)
    monkeypatch.setattr("octop.infra.evidence.journal.monotonic", lambda: float("inf"))
    assert "error" in journal.review(SCOPE, token, **CITE)
    assert "已核对" not in journal.report(SCOPE, LINE)


@pytest.mark.parametrize("suffix", [".docx", ".html"])
def test_report_check_reaches_expert_without_exposing_web_content(tmp_path, monkeypatch, suffix):
    from langchain_core.messages import ToolMessage

    from octop.infra.agents.middleware import thread_artifacts as artifacts

    journal = CitationJournal()
    token = journal.remember(SCOPE, SOURCE)
    journal.review(SCOPE, token, **CITE)
    monkeypatch.setattr(artifacts, "current_thread_id", lambda: "thread")
    ws = tmp_path / "ws"
    rel = "outputs/复核" + suffix
    path = ws / rel
    path.parent.mkdir(parents=True)
    if suffix == ".html":
        path.write_text(f"<p>{LINE}</p><script>alert(1)</script>", encoding="utf-8")
    else:
        from docx import Document

        doc = Document()
        doc.add_paragraph(LINE)
        doc.save(path)
    before = path.read_bytes()
    middleware = artifacts.ThreadArtifactsMiddleware(
        thread_repo=Mock(),
        workspace_dir=ws,
        owner_id=7,
        agent_id="agent",
        profile=tmp_path / "profile",
        citation_journal=journal,
    )
    request = Obj(
        tool_call={"name": "write_file", "id": "call", "args": {"file_path": rel}},
        state={
            "messages": [
                HumanMessage(content="生成报告", additional_kwargs={"customer_id": "customer"})
            ]
        },
    )
    result = ToolMessage(content="已写入", tool_call_id="call")
    middleware._capture_write(request, result, (rel, False, {}))
    assert "已核对" in result.content and "alert" not in result.content
    assert path.read_bytes() == before
    if suffix == ".html":
        assert not result.artifact
    else:
        item = result.artifact["kxcz_deliverables"][0]
        snapshot = TurnDeliverables(tmp_path / "profile", "thread").reading(item["id"])
        assert snapshot and "已核对" in snapshot[1].decode()
