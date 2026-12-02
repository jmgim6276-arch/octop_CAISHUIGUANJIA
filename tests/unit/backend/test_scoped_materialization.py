"""Scoped local backends must never materialize unrelated host files."""

import os
from pathlib import Path

import pytest
from octop_harness.backends import resolve_backend
from octop_harness.backends.workspace import BackendWorkspace

from octop.infra.backend.scoped_paths import install_scoped_materialization


@pytest.mark.parametrize("wrapped", [False, True])
async def test_scoped_reads_keep_virtual_paths_without_host_failback(tmp_path: Path, wrapped: bool):
    install_scoped_materialization()
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "inside.txt").write_text("inside", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("private", encoding="utf-8")
    backend = resolve_backend(
        {"type": "filesystem", "root_dir": str(root), "virtual_mode": True},
        workspace_dir=root,
        system_files_path=".kxcz" if wrapped else "",
    )
    workspace = BackendWorkspace(backend, root)
    assert await workspace.aread_text("inside.txt") == "inside"
    assert await workspace.aread_text("/inside.txt") == "inside"
    for path in [str(outside), outside.as_uri().removeprefix("file://")]:
        try:
            content = await workspace.adownload_bytes(path)
        except PermissionError:
            continue
        assert content is None
        assert not workspace.exists(path)


@pytest.mark.skipif(os.name != "posix", reason="POSIX host root and symlinks")
def test_scoped_materialization_rejects_symlink_but_preserves_host_root(tmp_path: Path):
    install_scoped_materialization()
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("private", encoding="utf-8")
    (root / "linked.txt").symlink_to(outside)
    scoped = BackendWorkspace(
        resolve_backend({"type": "filesystem", "root_dir": str(root), "virtual_mode": True}),
        root,
    )
    with pytest.raises(PermissionError):
        scoped.materialize_local("linked.txt")
    host = BackendWorkspace(
        resolve_backend({"type": "filesystem", "root_dir": "/", "virtual_mode": True}), root
    )
    assert host.read_text(str(outside)) == "private"
