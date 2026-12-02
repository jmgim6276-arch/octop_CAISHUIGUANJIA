"""Company resource names must survive deep Windows installation directories."""

import sys

import pytest
from octop_harness.backends import resolve_backend
from octop_harness.backends.workspace import BackendWorkspace

from octop.infra.backend.resolver import default_agent_backend_spec
from octop.infra.backend.windows_paths import install_windows_long_paths


@pytest.mark.skipif(sys.platform != "win32", reason="Windows extended path regression")
async def test_long_chinese_resource_roundtrip(tmp_path):
    install_windows_long_paths()
    root = tmp_path / ("installation-" * 7)
    root.mkdir()
    workspace = BackendWorkspace(
        resolve_backend(default_agent_backend_spec(root), workspace_dir=root),
        root,
        system_files_path=".kxcz",
    )
    relative = (
        "skills/审计底稿/assets/templates/第三部分 进一步审计程序工作底稿/二、实质性程序工作底稿/"
    )
    relative += "(H1)函询底稿-通用（适用于相关科目底稿中无函证模板、根据项目情况需要补充执行函证程序的科目）.xlsx"
    assert len(str(root / ".kxcz" / relative)) > 300
    await workspace.aupload_bytes(relative, b"synthetic template")
    assert await workspace.adownload_bytes(relative) == b"synthetic template"
    matched = await workspace.aglob("**/*.xlsx", "skills")
    assert matched is not None and not matched.error
    assert any(row["path"].endswith(".xlsx") for row in matched.matches or [])
    await workspace.adelete(relative)
    assert await workspace.adownload_bytes(relative) is None
    await workspace.aupload_bytes(relative, b"directory deletion")
    await workspace.adelete("skills/审计底稿")
    assert await workspace.adownload_bytes(relative) is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows extended path regression")
async def test_long_path_adapter_preserves_workspace_containment(tmp_path):
    install_windows_long_paths()
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"keep")
    workspace = BackendWorkspace(
        resolve_backend(default_agent_backend_spec(root), workspace_dir=root),
        root,
        system_files_path=".kxcz",
    )
    for relative in ("../outside.txt", "documents/../../outside.txt"):
        with pytest.raises(PermissionError):
            await workspace.aupload_bytes(relative, b"must not escape")
        with pytest.raises(PermissionError):
            await workspace.adelete(relative)
    assert outside.read_bytes() == b"keep"
