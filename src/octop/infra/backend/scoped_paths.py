"""Keep harness local materialization inside an explicitly scoped backend.

Harness 1.0.4 retries virtual absolute keys as host paths. That fallback is
appropriate for host-rooted workspaces, but must not escape a narrower mount.
Patch only this compatibility seam; do not change virtual key interpretation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


def _scoped_root(workspace: Any) -> Path | None:
    backend = workspace.backend
    if getattr(backend, "virtual_mode", False) is not True or getattr(backend, "sandbox_fs", False):
        return None
    mount = getattr(backend, "root_dir", None) or getattr(backend, "cwd", None)
    if mount is None:
        return None
    root = Path(mount).expanduser().resolve()
    return None if root == Path(root.anchor) else root


def install_scoped_materialization() -> None:
    from octop_harness.backends.workspace import BackendWorkspace

    workspace_class: Any = BackendWorkspace
    if getattr(workspace_class, "_kxcz_scoped_materialization", False):
        return
    original_candidates = workspace_class._iter_materialize_candidates
    original_materialize = workspace_class.materialize_local

    def candidates(self: Any, path: str, *, map_system_paths: bool = True) -> list[Path]:
        paths = original_candidates(self, path, map_system_paths=map_system_paths)
        root = _scoped_root(self)
        if root is None:
            return list(paths)
        return [candidate for candidate in paths if candidate.resolve().is_relative_to(root)]

    def materialize(self: Any, path: str, *, map_system_paths: bool = True) -> Path | None:
        result = original_materialize(self, path, map_system_paths=map_system_paths)
        root = _scoped_root(self)
        if result is not None and root is not None and not result.resolve().is_relative_to(root):
            raise PermissionError("materialized file is outside the backend root")
        return result  # type: ignore[no-any-return]

    workspace_class._iter_materialize_candidates = candidates
    workspace_class.materialize_local = materialize
    workspace_class._kxcz_scoped_materialization = True
