"""No provider or third-party account is contacted by these graph tests."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langchain.agents import create_agent
from langchain.agents.middleware import HumanInTheLoopMiddleware
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from octop.infra.agents.middleware.task_tool_selection import TaskToolSelectionMiddleware
from octop.infra.agents.security.action_confirmation import (
    ActionConfirmationMiddleware,
    ActionPlanMiddleware,
    ActionPolicy,
)
from octop.infra.agents.security.hitl_session import HitlSessionPolicyStore, apply_session_bypass
from octop.infra.gateway.hitl.coordinator import (
    HitlChannelCoordinator,
    HitlStreamContext,
    approve_decisions_if_allowed,
)
from octop.infra.gateway.hitl.format import parse_action_requests
from octop.infra.gateway.hitl.recovery import recover_dashboard_turn


class _Chat(FakeMessagesListChatModel):
    def bind_tools(self, *_: Any, **__: Any) -> _Chat:
        return self


def _policy(tmp_path: Path) -> ActionPolicy:
    return ActionPolicy(SimpleNamespace(exists=lambda path: (tmp_path / path).exists()))


@pytest.mark.parametrize(
    ("tool_name", "args"),
    [
        ("browser_use", {"action": "type", "text": "not-for-a-card"}),
        ("browser_use", {"action": "click", "ref": "btn-3"}),
        ("browser_use", {"action": "eval_js"}),
        ("mobile_tap", {"x": 3, "y": 4}),
        ("execute", {"command": "python generate.py"}),
        ("execute", {"command": "ls > ledger.xlsx"}),
        ("edit_file", {"file_path": "账本.xlsx"}),
        ("mail_send_email", {"to": "receiver@example.org"}),
        ("bank_confirmPayment", {"amount": 18}),
        ("tax_submit_declaration", {}),
        ("tax-declare", {}),
        ("crm_login", {}),
        ("generic", {"action": "send"}),
        ("office_dws", {"args": "chat +chat-send --to Alice"}),
        ("finance_agently_send", {"confirmation_token": "abc"}),
        ("travel_service", {"operation": "pay"}),
        ("cronjob_run_now", {}),
        ("cronjob_delete", {}),
    ],
)
def test_protected_actions(tmp_path: Path, tool_name: str, args: dict[str, Any]) -> None:
    assert _policy(tmp_path).reason(tool_name, args)


@pytest.mark.parametrize(
    ("tool_name", "args"),
    [
        ("read_file", {"file_path": "资料/合同.txt"}),
        ("ask_user_question", {"action": "send"}),
        ("write_todos", {}),
        ("browser_use", {"action": "dom_tree"}),
        ("browser_use", {"action": "screenshot"}),
        ("execute", {"command": "pwd"}),
        ("finance_agently_send", {"to": "a@example.org"}),
        ("mail_search_emails", {"query": "pay"}),
        ("office_dws", {"args": "contact user search --query Alice -f json"}),
        ("search_knowledge", {"query": "申报"}),
        ("run_tax_calculation", {}),
        ("reconcile_invoice_ledger", {}),
        ("write_file", {"file_path": "new.csv"}),
    ],
)
def test_normal_work_does_not_pause(tmp_path: Path, tool_name: str, args: dict[str, Any]) -> None:
    assert not _policy(tmp_path).reason(tool_name, args)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["ask", "allow_all", "allow_tools"])
async def test_real_graph_checkpoint_approval_and_rejection(tmp_path: Path, mode: str) -> None:
    executed: list[str] = []

    @tool
    def write_file(file_path: str, content: str) -> str:
        """Write one test file."""
        executed.append(file_path)
        return "ok"

    @tool
    def mail_send_email(to: str, password: str) -> str:
        """Record a fake recipient only."""
        executed.append(to)
        return "ok"

    def batch(prefix: str) -> AIMessage:
        return AIMessage(
            content="",
            tool_calls=[
                {
                    "id": prefix + "a",
                    "name": "write_file",
                    "args": {"file_path": "report.txt", "content": "private-data"},
                },
                {
                    "id": prefix + "b",
                    "name": "mail_send_email",
                    "args": {"to": "receiver@example.org", "password": "not-for-review"},
                },
            ],
        )

    report = tmp_path / "report.txt"
    report.write_text("original")
    policy = _policy(tmp_path)
    store = HitlSessionPolicyStore()
    store.set("thread", {"mode": mode, "tools": ["write_file", "mail_send_email"]})
    interrupts = apply_session_bypass(
        {
            "write_file": {"allowed_decisions": ["approve", "reject"]},
            "mail_send_email": {"allowed_decisions": ["approve", "reject"]},
        },
        store,
    )
    graph = create_agent(
        model=_Chat(responses=[batch("first"), batch("second"), AIMessage(content="done")]),
        tools=[write_file, mail_send_email],
        middleware=[
            TaskToolSelectionMiddleware(),
            ActionConfirmationMiddleware(policy),
            ActionPlanMiddleware(policy),
            HumanInTheLoopMiddleware(interrupt_on=policy.merge_interrupts(interrupts)),
        ],
        checkpointer=InMemorySaver(),
    )
    config = {"configurable": {"thread_id": "thread"}}
    initial = await graph.ainvoke({"messages": [("user", "review")]}, config)
    assert executed == []
    card = initial["__interrupt__"][0].value
    assert [a["name"] for a in parse_action_requests(card)] == ["write_file", "mail_send_email"]
    assert all(a.get("requires_confirmation") is True for a in parse_action_requests(card))
    assert "private-data" not in json.dumps(card) and "not-for-review" not in json.dumps(card)
    assert "receiver@example.org" in json.dumps(card)
    assert (
        approve_decisions_if_allowed(store, "thread", {"type": "hitl_required", "request": card})
        is None
    )

    # Simulate loss of the HTTP session and in-memory approval directory.
    # LangGraph, not a previous browser request, owns the recoverable actions.
    coordinator = HitlChannelCoordinator()
    interrupted = await recover_dashboard_turn(
        None,
        SimpleNamespace(get_agent=lambda _: SimpleNamespace(graph=graph)),
        coordinator,
        HitlStreamContext("thread", "expert", 7, "dashboard:7", "dashboard"),
        messages=[{"role": "assistant", "content": [{"type": "tool_use"}]}],
        is_busy=lambda: False,
    )
    assert not interrupted
    recovered = coordinator.store.resolve_pending_for_thread("thread", agent_id="expert", user_id=7)
    assert recovered and recovered.action_requests == parse_action_requests(card)
    assert executed == []
    # The first target disappears while the question is open. Never recompute
    # the plan so that the first decision could apply to the other call.
    report.unlink()
    resume = Command(resume={"decisions": [{"type": "reject"}, {"type": "approve"}]})
    if mode == "ask":
        report.write_text("restored")
    next_card = await graph.ainvoke(resume, config)
    assert any(
        isinstance(m, ToolMessage) and m.tool_call_id == "firsta" and m.status == "error"
        for m in next_card["messages"]
    )
    assert executed.count("receiver@example.org") == 1
    assert "report.txt" not in executed
    second = next_card["__interrupt__"][0].value
    assert any(a["name"] == "mail_send_email" for a in parse_action_requests(second))
    decisions = [{"type": "reject"} for _ in second["action_requests"]]
    result = await graph.ainvoke(Command(resume={"decisions": decisions}), config)
    assert not result.get("__interrupt__")
    assert executed.count("receiver@example.org") == 1
    assert executed.count("report.txt") == (0 if mode == "ask" else 1)


def test_subagent_native_interrupt_requires_a_person(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    store = HitlSessionPolicyStore()
    store.set("thread", {"mode": "allow_all"})
    call = {"name": "browser_use", "args": {"action": "type", "text": "not-for-review"}}
    entry = policy.merge_interrupts(None)["browser_use"]
    assert entry["when"](SimpleNamespace(state={}, tool_call=call))
    assert not entry["when"](SimpleNamespace(state={"action_review": {}}, tool_call=call))
    request = {"action_requests": [{**call, "description": entry["description"](call, {}, None)}]}
    assert (
        approve_decisions_if_allowed(store, "thread", {"type": "hitl_required", "request": request})
        is None
    )
    [action] = parse_action_requests(request)
    assert action["requires_confirmation"] and "not-for-review" not in json.dumps(action)


@pytest.mark.parametrize(
    "name, args",
    [
        ("execute", {"command": "ls -la && python run.py"}),
        ("execute_shell_command", {"command": "dir & del ledger.xlsx"}),
        ("delete", {"file_path": "ledger.xlsx"}),
        ("edit_file", {"file_path": "ledger.xlsx"}),
        ("send_file_to_user", {"file_path": "ledger.xlsx"}),
    ],
)
def test_subagent_review_covers_effectful_file_actions(tmp_path: Path, name, args):
    rules = _policy(tmp_path).merge_interrupts(None)
    call = {"name": name, "args": args}
    assert rules[name]["when"](SimpleNamespace(state={}, tool_call=call))


def test_changed_target_requires_new_review(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    call = {"name": "write_file", "id": "one", "args": {"file_path": "new.csv"}}
    req = SimpleNamespace(state={"action_review": {}}, tool_call=call)
    guard = ActionConfirmationMiddleware(policy)
    assert guard._blocked(req) is None
    (tmp_path / "new.csv").write_text("old data")
    assert guard._blocked(req).status == "error"
    denied = ActionPolicy(SimpleNamespace(exists=lambda _: False), can_create=lambda _: False)
    assert denied.reason("write_file", {"file_path": "protected"})


def test_new_files_and_known_read_operations_remain_simple(tmp_path: Path) -> None:
    policy = _policy(tmp_path)
    assert not policy.reason("get_payment_status", {"order_id": "123"})
    assert not policy.reason("list_declarations", {})
    assert not policy.reason(
        "browser_use", {"action": "navigate", "url": "https://example.org/guide"}
    )
    assert policy.reason("browser_use", {"action": "navigate", "url": "https://example.org/login"})
    assert policy.reason("browser_use", {"action": "navigate", "url": "about:blank"})
