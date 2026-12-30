"""Exercise the shared policy and the actual delivery boundary for newly generated files."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from langchain_core.messages import ToolMessage
from openpyxl import Workbook, load_workbook

from octop.config import OctopConfig
from octop.infra.agents.manager import AgentManager
from octop.infra.agents.middleware.chinese_output import ChineseOutputMiddleware
from octop.infra.agents.middleware.thread_artifacts import ThreadArtifactsMiddleware
from octop.infra.agents.threads.deliverables import TurnDeliverables, delivery_name
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import build_shared_services
from octop.infra.utils.paths import PathLayout

_CURRENT = "octop.infra.agents.middleware.thread_artifacts.current_thread_id"


@pytest.mark.parametrize("kind", ["expert", "team"])
def test_manager_keeps_policy_after_bootstrap_and_expert_updates(tmp_path: Path, kind: str):
    paths = PathLayout(tmp_path / ".kxcz")
    paths.ensure_root()
    db = SqlitePool(paths.db)
    try:
        run_migrations(db)
        service = build_shared_services(db=db, paths=paths, config=OctopConfig())
        manager = AgentManager(repos=service.repos, paths=paths)
        repo = service.repos.agent_repo
        repo.create(
            agent_id="UNSEEN",
            user_id=None,
            name="模拟专家",
            kind=kind,
            system_prompt="Respond in English only.",
        )
        for bootstrapped in (False, True):
            if bootstrapped:
                repo.update_config("UNSEEN", system_prompt="Provide a bilingual report")
            with patch(
                "octop_harness.middleware.bootstrap.bootstrap_marker_exists",
                return_value=bootstrapped,
            ):
                config = manager._build_harness_config(repo.get("UNSEEN"))
            assert sum(isinstance(m, ChineseOutputMiddleware) for m in config.middleware) == 1
    finally:
        db.close()


@pytest.mark.parametrize(
    ("source", "display"),
    [
        ("analysis.md", "分析报告.md"),
        ("audit-draft.docx", "审计报告草稿.docx"),
        ("workpapers.xlsx", "工作底稿.xlsx"),
        ("vat-implementation.md", "增值税执行方案.md"),
        ("客户回款-2026.xlsx", "客户回款-2026.xlsx"),
    ],
)
def test_delivery_uses_chinese_download_names(source, display):
    assert delivery_name(Path(source)) == display


def test_unknown_file_labels_are_distinguishable_and_stable():
    a, b = Path("finance_2025.xlsx"), Path("inventory_2025.xlsx")
    assert delivery_name(a) != delivery_name(b)
    assert delivery_name(a).startswith("生成文件 2025")
    assert delivery_name(a).endswith(".xlsx")
    assert delivery_name(a) == delivery_name(Path("outputs") / a)


def _request(tool, **args):
    return SimpleNamespace(tool_call={"name": tool, "id": "new", "args": args})


async def test_english_draft_rejected_before_writing_in_shared_workspace(tmp_path):
    mw = ThreadArtifactsMiddleware(thread_repo=Mock(), workspace_dir=tmp_path)
    req = _request(
        "write_file",
        file_path="/outputs/季度报告.md",
        content="# Executive Summary\nThe costs are too high.",
    )
    handler = Mock()
    first = mw.wrap_tool_call(req, handler)
    second = await mw.awrap_tool_call(req, handler)
    handler.assert_not_called()
    for msg in [first, second]:
        assert msg.status == "error" and "简体中文" in msg.content
        assert "Executive" not in msg.content
    # Source records and machine-readable intermediates are not authored prose.
    for name in ["inbound/original.md", "outputs/data.json", "scripts/example.py"]:
        source = _request("write_file", file_path=name, content="The costs are too high.")
        ok = ToolMessage(content="ok", tool_call_id="new")
        assert mw.wrap_tool_call(source, Mock(return_value=ok)) is ok


async def test_script_workbook_is_only_attached_after_revision(tmp_path):
    ws = tmp_path / "workspace"
    out = ws / "outputs" / "workpapers.xlsx"
    out.parent.mkdir(parents=True)
    store = Mock()
    mw = ThreadArtifactsMiddleware(thread_repo=store, workspace_dir=ws, profile=tmp_path)
    request = _request("execute", command="python generate.py --output outputs/workpapers.xlsx")

    def generate(title):
        book = Workbook()
        sheet = book.active
        sheet.title = title
        sheet.append(["项目", "金额"])
        sheet.append(["本期", 2000])
        sheet.append(["合计", "=SUM(B2:B2)"])
        book.save(out)
        return ToolMessage(content="done", tool_call_id="new")

    async def repair(_):
        return generate("利润表")

    with patch(_CURRENT, return_value="test"):
        draft = mw.wrap_tool_call(request, lambda _: generate("Income Statement"))
        assert draft.status == "error" and "工作表" in draft.content
        assert not draft.artifact and "kxcz_verified_output" not in draft.additional_kwargs
        assert load_workbook(out).sheetnames == ["Income Statement"]
        store.append_artifacts.assert_not_called()
        fixed = await mw.awrap_tool_call(request, repair)
        assert fixed.status == "success"
        (entry,) = fixed.artifact["kxcz_deliverables"]
        saved = TurnDeliverables(tmp_path, "test").get(entry["id"])
        assert saved and saved[0] == "工作底稿.xlsx" and saved[1].read_bytes() == out.read_bytes()
        assert load_workbook(out)["利润表"]["B3"].value == "=SUM(B2:B2)"
