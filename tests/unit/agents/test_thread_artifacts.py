"""Thread workspace artifact extraction and middleware persistence."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.types import Command

from octop.infra.agents.middleware.thread_artifacts import (
    ThreadArtifactsMiddleware,
    _check_new_text,
    peer_room_thread_id,
)
from octop.infra.agents.threads.artifact import (
    artifact_path_allowed,
    artifacts_for_response,
    extract_artifact_paths,
    is_artifact_tool_name,
    normalize_artifact_path,
)
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.agents import AgentRepo
from octop.infra.db.repos.threads import ThreadRepo
from octop.infra.db.repos.users import UserRepo
from octop.infra.utils.thread_artifact import ThreadArtifact


@pytest.mark.parametrize(
    "source,draft,issue",
    [
        ("合同签约付款，给出替换条款。", "甲方签约后 7 个工作日内付款。", "账期"),
        ("合同验收付款，给出替换条款。", "验收后___日内支付。", "账期"),
        ("合同验收付款，给出替换条款。", r"项目验收合格后 \_\_ 个工作日内支付。", "账期"),
        ("合同约定签订后2日内付款，给出替换条款。", "签订后2日内付款。", None),
        ("合同价款调整，拟新增账期，给出替换条款。", "建议验收后10日内支付。", None),
        ("客户认可时薪，按预计节省的时间写报价回应。", "定价口径为含税。", "税费"),
        ("客户认可时薪，按预计节省的时间写报价回应。", "按您说的每月省4小时计算。", "预计"),
        ("客户说每月能省4小时，请写报价回应。", "按您说的每月省4小时计算。", None),
        ("报价回应，预计每月减少2小时。", "预计节省2小时，含税与否待确认。", None),
    ],
)
def test_self_contained_drafts_preserve_terms(tmp_path, source, draft, issue):
    req = _request("write_file", {"file_path": "outputs/说明.md", "content": draft})
    req.state = {
        "messages": [
            HumanMessage(
                "只用以下数据，不联网。" + source + "只生成一份文件，保存到 outputs/说明.md。"
            )
        ]
    }
    result = _check_new_text(req, tmp_path)
    if issue:
        assert result and result.status == "error" and issue in result.text
    else:
        assert result is None


def test_misdirected_write_is_rejected_before_tool_execution(tmp_path):
    request = _request(
        "write_file",
        {"file_path": "/tmp/user/root/outputs/指标.csv", "content": "名称,数值\n利润,30\n"},
    )
    request.state = {
        "messages": [
            HumanMessage("只用以下数据，不联网。只生成一份文件，保存到 outputs/指标.csv。")
        ]
    }
    result = _check_new_text(request, tmp_path)
    assert result and result.status == "error" and "outputs/指标.csv" in result.text
    assert request.tool_call["args"]["file_path"].startswith("/tmp/")
    request.tool_call["args"]["file_path"] = "outputs/指标.csv"
    assert _check_new_text(request, tmp_path) is None


def _ws(tmp_path: Path) -> Path:
    return tmp_path / ".kxcz" / "agents" / "ABC123"


class _FakeThreads:
    def __init__(self) -> None:
        self.calls: list[tuple[str, list[str], str]] = []

    def append_artifacts(
        self,
        thread_id: str,
        paths: list[str] | tuple[str, ...],
        *,
        agent_id: str = "",
    ) -> None:
        self.calls.append((thread_id, list(paths), agent_id))


def _request(name: str, args: dict[str, Any] | None = None) -> MagicMock:
    req = MagicMock()
    req.tool_call = {"name": name, "args": args or {}, "id": "tc1"}
    return req


@pytest.mark.parametrize(
    ("tool", "suffix", "requested", "written", "status", "chars"),
    [
        ("write_file", ".md", "# 毛利率\n **28%**。\t", "# 毛利率\n **28%**。\t", "success", 12),
        ("write_file", ".TXT", "甲\n乙　丙", "甲\r\n乙　丙", "success", 3),
        ("write_file", ".txt", "a\r\nb", "a\nb", "success", 2),
        ("write_file", ".txt", "a\rb", "a\nb", "success", None),
        ("write_file", ".md", "x", "x\n", "success", None),
        ("write_file", ".md", "a b", "ab", "success", None),
        ("write_file", ".md", "A", "B", "success", None),
        ("write_file", ".md", "a", "a", "error", None),
        ("write_file", ".md", None, "a", "success", None),
        ("write_file", ".md", " \t\n", " \t\n", "success", None),
        ("write_file", ".csv", "a", "a", "success", None),
        ("edit_file", ".md", "a", "a", "success", None),
        pytest.param(
            "write_file", ".md", "汉" * 90000, "汉" * 90000, "success", None, id="utf8-over-budget"
        ),
    ],
)
def test_verified_character_count_uses_snapshot(
    tmp_path: Path, tool, suffix, requested, written, status, chars
):
    ws = _ws(tmp_path)
    path = f"outputs/报告{suffix}"
    (ws / "outputs").mkdir(parents=True)
    mw = ThreadArtifactsMiddleware(thread_repo=_FakeThreads(), workspace_dir=ws, profile=tmp_path)
    req = _request(tool, {"file_path": path, "content": requested})

    def save(_):
        (ws / path).write_bytes(written.encode("utf-8"))
        return ToolMessage(content="done", tool_call_id="tc1", status=status)

    with patch(
        "octop.infra.agents.middleware.thread_artifacts.current_thread_id", return_value="one"
    ):
        saved = mw.wrap_tool_call(req, save)
    assert isinstance(saved, ToolMessage)
    assert saved.additional_kwargs.get("kxcz_verified_chars") == chars
    if status == "success":
        assert saved.additional_kwargs["kxcz_verified_output"] == path
        assert saved.artifact["kxcz_deliverables"][0]["path"] == path
    else:
        assert "kxcz_verified_output" not in saved.additional_kwargs
    if chars is None:
        assert "kxcz_verified_chars" not in saved.additional_kwargs
    else:
        assert type(saved.additional_kwargs["kxcz_verified_chars"]) is int
        assert saved.additional_kwargs == {
            "kxcz_verified_output": path,
            "kxcz_verified_chars": chars,
        }


def test_is_artifact_tool_name() -> None:
    assert is_artifact_tool_name("write_file")
    assert is_artifact_tool_name("ns/edit_file")
    assert is_artifact_tool_name("desktop_screenshot")
    assert is_artifact_tool_name("mobile_screenshot")
    assert is_artifact_tool_name("send_file_to_user")
    assert not is_artifact_tool_name("browser_screenshot")
    assert not is_artifact_tool_name("read_file")
    assert not is_artifact_tool_name("ls")


def test_peer_room_thread_id() -> None:
    assert peer_room_thread_id("room~member") == "room"
    assert peer_room_thread_id("room") == ""
    assert peer_room_thread_id("") == ""


def test_normalize_artifact_path_absolute_passthrough_relative_joins_workspace(
    tmp_path: Path,
) -> None:
    ws = _ws(tmp_path)
    abs_path = str((ws / "docs" / "note.md").as_posix())
    assert normalize_artifact_path(abs_path, ws) == abs_path
    # Absolute-looking paths are stored as-is (no rewrite).
    assert (
        normalize_artifact_path("/.kxcz/agents/main/skills/env-reader/SKILL.md", ws)
        == "/.kxcz/agents/main/skills/env-reader/SKILL.md"
    )
    assert normalize_artifact_path("outbound/screenshots/harness.png", ws) == str(
        (ws / "outbound/screenshots/harness.png").as_posix()
    )
    assert normalize_artifact_path("_builtin_skills/foo/SKILL.md", ws) == ""


def test_artifact_path_allowed_rejects_builtin_and_extensionless() -> None:
    assert artifact_path_allowed("docs/note.md")
    assert artifact_path_allowed("outbound/screenshots/a.png")
    assert not artifact_path_allowed("_builtin_skills/foo/SKILL.md")
    assert not artifact_path_allowed("notes")
    assert not artifact_path_allowed("")


def test_artifacts_for_response_upgrades_legacy_relative_paths(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    abs_path = str((ws / "docs" / "a.md").as_posix())
    out = artifacts_for_response(
        ["docs/a.md", abs_path, "/.kxcz/agents/main/skills/x.md"],
        ws,
        default_agent_id="host",
    )
    # Relative upgrades to workspace abs; identical abs dedupes; other abs kept.
    assert out == [
        ThreadArtifact(path=str((ws / "docs/a.md").as_posix()), agent_id="host"),
        ThreadArtifact(path="/.kxcz/agents/main/skills/x.md", agent_id="host"),
    ]


def test_artifacts_for_response_keeps_producer_path_without_host_join(
    tmp_path: Path,
) -> None:
    ws = _ws(tmp_path)
    out = artifacts_for_response(
        [ThreadArtifact(path="outbound/a.md", agent_id="member-a")],
        ws,
        default_agent_id="host",
    )
    assert out == [ThreadArtifact(path="outbound/a.md", agent_id="member-a")]


def test_thread_artifacts_payload_has_legacy_and_refs(tmp_path: Path) -> None:
    from octop.infra.agents.threads.artifact import thread_artifacts_payload

    ws = _ws(tmp_path)
    payload = thread_artifacts_payload(
        [
            ThreadArtifact(path="outbound/a.md", agent_id="member-a"),
            "docs/b.md",
        ],
        ws,
        default_agent_id="host",
    )
    assert payload["artifacts"] == [
        "outbound/a.md",
        str((ws / "docs/b.md").as_posix()),
    ]
    assert payload["artifact_refs"] == [
        {"path": "outbound/a.md", "agent_id": "member-a"},
        {"path": str((ws / "docs/b.md").as_posix()), "agent_id": "host"},
    ]


def test_extract_from_write_file_args(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    paths = extract_artifact_paths(
        tool_name="write_file",
        args={"path": "generated/report.pptx"},
        workspace_dir=ws,
    )
    assert paths == [str((ws / "generated/report.pptx").as_posix())]
    assert extract_artifact_paths(tool_name="read_file", args={"path": "a.md"}) == []


def test_extract_prefers_args_over_result_text(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    paths = extract_artifact_paths(
        tool_name="write_file",
        args={"path": "generated/report.pptx"},
        result="Also mentioned outbound/screenshots/harness.png in the log",
        workspace_dir=ws,
    )
    assert paths == [str((ws / "generated/report.pptx").as_posix())]


def test_extract_screenshot_from_tool_result_text(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    abs_path = "/Users/me/.kxcz/agents/A1/outbound/screenshots/harness.png"
    paths = extract_artifact_paths(
        tool_name="desktop_screenshot",
        args={},
        result=f"Screenshot saved to {abs_path}",
        workspace_dir=ws,
    )
    assert paths == [abs_path]


def test_middleware_rewrites_plan_write_onto_workspace() -> None:
    # POSIX-style so the container-root rewrite branch is exercised on Windows too.
    ws = Path("/data/.kxcz/agents/ABC123")
    mw = ThreadArtifactsMiddleware(thread_repo=_FakeThreads(), workspace_dir=ws)
    seen: list[str] = []

    def handler(req: Any) -> ToolMessage:
        seen.append(str(req.tool_call["args"]["file_path"]))
        return ToolMessage(content="ok", tool_call_id="tc1")

    with patch(
        "octop.infra.agents.middleware.thread_artifacts.current_thread_id",
        return_value="thr_1",
    ):
        mw.wrap_tool_call(_request("write_file", {"file_path": "plans/foo.md"}), handler)
    assert seen == [f"{ws.as_posix()}/plans/foo.md"]


def test_middleware_records_successful_write(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    store = _FakeThreads()
    mw = ThreadArtifactsMiddleware(thread_repo=store, workspace_dir=ws, agent_id="member-a")
    request = _request("write_file", {"path": "docs/note.md"})
    result = ToolMessage(content="ok", tool_call_id="tc1")
    with patch(
        "octop.infra.agents.middleware.thread_artifacts.current_thread_id",
        return_value="thr_1",
    ):
        out = mw.wrap_tool_call(request, lambda _req: result)
    assert out is result
    assert store.calls == [
        ("thr_1", [str((ws / "docs/note.md").as_posix())], "member-a"),
    ]


def test_middleware_mirrors_peer_artifacts_to_room(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    store = _FakeThreads()
    mw = ThreadArtifactsMiddleware(thread_repo=store, workspace_dir=ws, agent_id="member-a")
    request = _request("write_file", {"path": "docs/note.md"})
    with patch(
        "octop.infra.agents.middleware.thread_artifacts.current_thread_id",
        return_value="room~member-a",
    ):
        mw.wrap_tool_call(
            request,
            lambda _req: ToolMessage(content="ok", tool_call_id="tc1"),
        )
    path = str((ws / "docs/note.md").as_posix())
    assert store.calls == [
        ("room~member-a", [path], "member-a"),
        ("room", [path], "member-a"),
    ]


def test_middleware_records_absolute_write_as_is(tmp_path: Path) -> None:
    ws = _ws(tmp_path)
    store = _FakeThreads()
    mw = ThreadArtifactsMiddleware(thread_repo=store, workspace_dir=ws)
    abs_path = "/.kxcz/agents/main/skills/env-reader/SKILL.md"
    request = _request("write_file", {"path": abs_path})
    with patch(
        "octop.infra.agents.middleware.thread_artifacts.current_thread_id",
        return_value="thr_1",
    ):
        mw.wrap_tool_call(
            request,
            lambda _req: ToolMessage(content="ok", tool_call_id="tc1"),
        )
    assert store.calls == [("thr_1", [abs_path], "")]


def test_middleware_skips_error_and_command(tmp_path: Path) -> None:
    store = _FakeThreads()
    mw = ThreadArtifactsMiddleware(thread_repo=store, workspace_dir=_ws(tmp_path))
    request = _request("write_file", {"path": "docs/note.md"})
    error = ToolMessage(content="fail", tool_call_id="tc1", status="error")
    with patch(
        "octop.infra.agents.middleware.thread_artifacts.current_thread_id",
        return_value="thr_1",
    ):
        mw.wrap_tool_call(request, lambda _req: error)
        mw.wrap_tool_call(request, lambda _req: Command())
    assert store.calls == []


def test_middleware_skips_without_thread_id(tmp_path: Path) -> None:
    store = _FakeThreads()
    mw = ThreadArtifactsMiddleware(thread_repo=store, workspace_dir=_ws(tmp_path))
    request = _request("write_file", {"path": "docs/note.md"})
    with patch(
        "octop.infra.agents.middleware.thread_artifacts.current_thread_id",
        return_value="",
    ):
        mw.wrap_tool_call(
            request,
            lambda _req: ToolMessage(content="ok", tool_call_id="tc1"),
        )
    assert store.calls == []


def test_append_artifacts_merges_unique(tmp_path: Path) -> None:
    db = SqlitePool(tmp_path / "kxcz.db")
    run_migrations(db)
    UserRepo(db).create(username="u", password_hash="h", role="user")
    AgentRepo(db).create(agent_id="a1", user_id=1, name="Agent 1")
    repo = ThreadRepo(db)
    repo.insert(
        thread_id="thr_1",
        agent_id="a1",
        user_id=1,
        channel_type="dashboard",
        session_key="sk",
    )
    repo.append_artifacts("thr_1", ["docs/a.md", "docs/a.md"])
    repo.append_artifacts("thr_1", ["docs/b.md"])
    row = repo.get("thr_1")
    assert row is not None
    assert row.artifacts == (
        ThreadArtifact(path="docs/a.md"),
        ThreadArtifact(path="docs/b.md"),
    )


def test_append_artifacts_dedupes_by_agent_and_path(tmp_path: Path) -> None:
    db = SqlitePool(tmp_path / "kxcz.db")
    run_migrations(db)
    UserRepo(db).create(username="u", password_hash="h", role="user")
    AgentRepo(db).create(agent_id="host", user_id=1, name="Host")
    repo = ThreadRepo(db)
    repo.insert(
        thread_id="room",
        agent_id="host",
        user_id=1,
        channel_type="dashboard",
        session_key="sk",
    )
    repo.append_artifacts("room", ["outbound/a.md"], agent_id="member-a")
    repo.append_artifacts("room", ["outbound/a.md"], agent_id="member-b")
    repo.append_artifacts("room", ["outbound/a.md"], agent_id="member-a")
    row = repo.get("room")
    assert row is not None
    assert row.artifacts == (
        ThreadArtifact(path="outbound/a.md", agent_id="member-a"),
        ThreadArtifact(path="outbound/a.md", agent_id="member-b"),
    )


def test_script_manifest_binds_only_new_and_changed_outputs(tmp_path: Path) -> None:
    from octop.infra.agents.threads.deliverables import TurnDeliverables

    ws = tmp_path / "ws"
    folder = ws / "outputs" / "本轮"
    folder.mkdir(parents=True)
    (folder / "old.csv").write_text("old")
    mw = ThreadArtifactsMiddleware(thread_repo=_FakeThreads(), workspace_dir=ws, profile=tmp_path)
    req = _request("execute", {"command": 'python scripts/report.py --output-dir "outputs/本轮"'})

    def run(_: Any) -> ToolMessage:
        (folder / "report.csv").write_text("done")
        (folder / "temp.csv").write_text("not a deliverable")
        (folder / "result.json").write_text(
            '{"status":"completed","artifacts":["outputs/本轮/report.csv"]}', encoding="utf8"
        )
        return ToolMessage(content="ok", tool_call_id="tc1")

    with patch(
        "octop.infra.agents.middleware.thread_artifacts.current_thread_id", return_value="one"
    ):
        saved = mw.wrap_tool_call(req, run)
    assert isinstance(saved, ToolMessage)
    assert [item["name"] for item in saved.artifact["kxcz_deliverables"]] == ["报告.csv"]
    assert saved.artifact["kxcz_deliverables"][0]["path"] == "outputs/本轮/report.csv"
    assert (folder / "result.json").is_file()
    from octop.api.routers.chat.serialize import _serialize_history_message

    projected = _serialize_history_message(saved)
    assert projected and projected["content"][0]["artifact"] == saved.artifact
    store = TurnDeliverables(tmp_path, "one")
    assert all(store.get(x["id"]) for x in saved.artifact["kxcz_deliverables"])


@pytest.mark.parametrize(
    "source,draft,issue",
    [
        ("接单即收一半订金，安排本周工时。", "未接的订单顺延到下周，本周先收该单订金。", "接单"),
        ("接单时收取定金。", "余单下月再接，本月提前收取定金。", "接单"),
        ("接单即收订金。", "订单已接，仅延期到下周交付，本周收取订金。", None),
        ("接单即收订金，余单已接只延期交付。", "下周交付，本周先收订金。", None),
        ("接单即收订金。", "未接订单顺延至下周，本周不得先收订金。", None),
        ("接单即收订金。", "若客户确认本周接单，下周再交付，本周先收订金。", None),
        ("接单即收订金。", "未接订单下周再接，本周先收已接订单的订金。", None),
        ("接单即收订金。比较两种方案。", "方案甲：未接订单顺延，本周先收订金。", None),
        ("预约时收取定金。", "余单下周再接，本周先收定金。", None),
        ("仅做汇总，不联系客户。", "下一步：立即联系客户核实预算。", "内部"),
        ("比较两组线索，不要联系客户。", "按报价排序，逐一与客户沟通。", "内部"),
        ("禁止联系客户。", "请致电客户确认需求。", "内部"),
        ("不联系客户。", "暂不联系客户，仅在内部核查预算。", None),
        ("不联系客户。", "请勿立即联系客户。", None),
        ("不联系客户。", "若另获授权，可联系客户确认需求。", None),
        ("不联系客户。", "内部确认客户预算，列为待核实。", None),
        ("不联系客户。", "请联系客户经理核实内部台账。", None),
        ("比较不同外联方案，不联系客户。", "方案甲：立即联系客户。", None),
        ("请排出沟通顺序。", "立即联系客户确认预算。", None),
        ("不联系客户。", "1. 立即联系甲组客户核实预算。", "内部"),
        ("不联系客户经理。", "立即联系客户确认预算。", None),
        ("不联系客户。", "立即联系客户确认需求吗？", None),
        ("接单即收订金。", "余单顺延至下周接单，本周先收订金。", "接单"),
        ("接单即收订金。", "未接订单顺延，本周先收订金是否合适？", None),
        ("并非接单即收订金，预约时收。", "余单下周再接，本周先收订金。", None),
        ("接单即收订金。", "下周再接洽尾款，本周先收订金。", None),
    ],
)
def test_scope_conflicts_before_writing(tmp_path, source, draft, issue):
    middleware = ThreadArtifactsMiddleware(thread_repo=_FakeThreads(), workspace_dir=_ws(tmp_path))
    request = _request("write_file", {"file_path": "outputs/说明.md", "content": draft})
    question = "只用以下数据，不联网。" + source + "只生成一份文件，保存到 outputs/说明.md。"
    request.state = {"messages": [HumanMessage(question)]}
    save = MagicMock(return_value=ToolMessage(content="已写入", tool_call_id="tc1"))
    result = middleware.wrap_tool_call(request, save)
    if issue:
        save.assert_not_called()
        assert result.status == "error" and issue in result.text
    else:
        save.assert_called_once()
        assert result.status == "success"
