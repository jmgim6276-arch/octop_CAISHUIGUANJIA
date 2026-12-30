"""Use synthetic files only. These tests never send files or contact public services."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.messages import ToolMessage

from octop.infra.agents.middleware import thread_artifacts as artifacts
from octop.infra.agents.threads.deliverables import (
    DOCUMENT_TYPES,
    TurnDeliverables,
    delivery_name,
    output_path,
)

_HTML = "<article><h1>Quarterly Financial Report</h1><p>The company should reduce expenses.</p></article>"
_ZH = "<article><h1>季度财务报告</h1><p>建议控制费用。</p></article>"


def _request(tool, **args):
    return SimpleNamespace(tool_call={"name": tool, "id": "call", "args": args})


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    ws = tmp_path / "workspace"
    (ws / "outputs").mkdir(parents=True)
    monkeypatch.setattr(artifacts, "current_thread_id", lambda: "test")
    return ws


@pytest.mark.parametrize(
    ("stem", "label"),
    [
        ("cash_flow", "现金流量表"),
        ("quarterly-report-2026-03", "季度报告-2026-03"),
        ("trade-reconciliation", "外贸对账表"),
        ("tax-workpapers", "税务工作底稿"),
        ("response", "风险应对台账"),
        ("depreciation", "折旧测算表"),
        ("investment", "投资评价表"),
        ("quote", "报价单"),
        ("ERP对账-INV-123", "ERP对账-INV-123"),
        ("2026年Q1税费汇总", "2026年Q1税费汇总"),
    ],
)
def test_generated_titles_preserve_extensions(stem, label):
    assert delivery_name(Path("outputs") / (stem + ".XLSX")) == label + ".XLSX"


def test_existing_manifest_keeps_original_data_and_validates_name(workspace, tmp_path):
    source = workspace / "outputs" / "cash-flow.md"
    source.write_text("现金流量表", encoding="utf8")
    store = TurnDeliverables(tmp_path, "test")
    entry = store.capture(workspace, "outputs/cash-flow.md", "run", created=True)
    assert entry
    manifest = next(store.directory.glob("entries/*/*.json"))
    data = json.loads(manifest.read_bytes())
    data["name"] = "cash-flow.md"
    manifest.write_text(json.dumps(data), encoding="utf8")
    original = manifest.read_bytes()
    name, blob = store.get(entry["id"])
    assert name == store.versions()[0]["name"] == "现金流量表.md"
    assert blob.read_bytes() == source.read_bytes()
    assert manifest.read_bytes() == original
    assert store.versions()[0]["path"] == "outputs/cash-flow.md"
    data["name"] = "../cash-flow.md"
    manifest.write_text(json.dumps(data), encoding="utf8")
    assert store.get(entry["id"]) is None and store.versions() == []


@pytest.mark.parametrize("ext", [".html", ".HTM", ".xhtml"])
async def test_shared_web_drafts_checked_before_write_and_edit(workspace, ext):
    mw = artifacts.ThreadArtifactsMiddleware(thread_repo=Mock(), workspace_dir=workspace)
    handler = Mock()
    async_handler = AsyncMock()
    draft = _request(
        "write_file", file_path=str(workspace / "outputs" / ("报告" + ext)), content=_HTML
    )
    edit = _request("workspace/edit_file", path="/workspace/outputs/报告" + ext, new_string=_HTML)
    for msg in (mw.wrap_tool_call(draft, handler), await mw.awrap_tool_call(edit, async_handler)):
        assert msg.status == "error"
        assert "含未转成中文的说明" in msg.content and "Quarterly" not in msg.content
    handler.assert_not_called()
    async_handler.assert_not_awaited()


def test_script_web_report_inspected_without_enabling_active_content(workspace, tmp_path):
    repo = Mock()
    mw = artifacts.ThreadArtifactsMiddleware(
        thread_repo=repo, workspace_dir=workspace, profile=tmp_path
    )
    store = TurnDeliverables(tmp_path, "test")
    req = _request("execute", command="python create.py --output outputs/report.html")
    relative = "outputs/report.html"
    report = workspace / relative

    def create(content):
        report.write_text(content, encoding="utf8")
        return ToolMessage(content="done", tool_call_id="call")

    make = Mock(side_effect=lambda _: create(_HTML))
    bad = mw.wrap_tool_call(req, make)
    assert make.call_count == 1
    assert bad.status == "error" and "含未转成中文的说明" in bad.content
    assert "report.html" not in bad.content
    assert not bad.artifact and report.read_text(encoding="utf8") == _HTML
    good = mw.wrap_tool_call(req, lambda _: create(_ZH))
    assert good.status == "success" and not good.artifact
    assert not DOCUMENT_TYPES.intersection({".html", ".htm", ".xhtml", ".tsv", ".markdown"})
    assert output_path(workspace, relative) is None
    assert store.versions() == [] and not list((store.directory / "objects").glob("*"))


@pytest.mark.parametrize("tool", ["send_file_to_user", "workspace/send_file"])
@pytest.mark.parametrize(
    "filename, content", [("报告.html", _HTML), ("报告.md", "# Financial Report")]
)
async def test_send_reviews_only_private_generated_file_once(
    workspace, tmp_path, tool, filename, content
):
    repo = Mock()
    mw = artifacts.ThreadArtifactsMiddleware(
        thread_repo=repo, workspace_dir=workspace, profile=tmp_path
    )
    store = TurnDeliverables(tmp_path, "test")
    file = workspace / "outputs" / filename
    file.write_text(content, encoding="utf8")
    request = _request(tool, file_path="/outputs/" + filename)
    handler = AsyncMock(return_value=ToolMessage(content="ok", tool_call_id="call"))
    blocked = await mw.awrap_tool_call(request, handler)
    handler.assert_not_awaited()
    repo.append_artifacts.assert_not_called()
    assert blocked.status == "error" and "附件尚未发送" in blocked.content
    assert file.read_text(encoding="utf8") == content
    file.write_text("季度财务报告", encoding="utf8")
    result = await mw.awrap_tool_call(request, handler)
    assert result.status == "success"
    handler.assert_awaited_once_with(request)
    assert store.versions() == [] and not list((store.directory / "objects").glob("*"))


@pytest.mark.parametrize(
    ("path", "private", "readable"),
    [
        ("inbound/report.md", True, True),
        ("outputs/../inbound/report.md", True, True),
        ("outputs/report.md", False, True),
        ("outputs/report.md", True, False),
        ("outputs/result.json", True, True),
    ],
)
def test_attachment_review_never_reads_unowned_or_machine_files(
    workspace, tmp_path, monkeypatch, path, private, readable
):
    check = Mock(side_effect=AssertionError("must not access file"))
    monkeypatch.setattr(TurnDeliverables, "capture", check)
    mw = artifacts.ThreadArtifactsMiddleware(
        thread_repo=Mock(),
        workspace_dir=workspace,
        profile=tmp_path if private else None,
        can_read=lambda _: readable,
    )
    # The file tool retains responsibility for its own authorization.
    handler = Mock(
        return_value=ToolMessage(content="unavailable", status="error", tool_call_id="call")
    )
    request = _request("send_file_to_user", file_path=path)
    assert mw.wrap_tool_call(request, handler) is handler.return_value
    handler.assert_called_once_with(request)
    check.assert_not_called()


@pytest.mark.parametrize("encoded", [False, True])
def test_direct_attachment_changes_only_the_generated_label(workspace, encoded):
    mw = artifacts.ThreadArtifactsMiddleware(thread_repo=Mock(), workspace_dir=workspace)
    source = {"type": "url", "url": "file:///simulated/outputs/quote.xlsx"}
    block = {
        "type": "file",
        "path": "outputs/quote.xlsx",
        "filename": "quote.xlsx",
        "source": source,
    }
    for path, display in [
        ("outputs/quote.xlsx", "报价单.xlsx"),
        ("inbound/quote.xlsx", "quote.xlsx"),
        ("outputs/result.json", "result.json"),
    ]:
        original = {**block, "path": path, "filename": Path(path).name}
        content = json.dumps(original) if encoded else [original]
        handler = Mock(return_value=ToolMessage(content=content, tool_call_id="call"))
        request = _request("send_file_to_user", file_path=path)
        result = mw.wrap_tool_call(request, handler)
        observed = json.loads(result.content) if encoded else result.content[0]
        assert observed == {**original, "filename": display}
        assert original["filename"] == Path(path).name
        assert request.tool_call["args"] == {"file_path": path}
        handler.assert_called_once_with(request)
