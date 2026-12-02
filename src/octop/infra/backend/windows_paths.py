"""Windows long-path compatibility for Deep Agents' local file IO.

The logical paths retain their ordinary spelling for containment and shell commands.
Only filesystem syscalls use the extended prefix. Limit the adapter to this backend
module; no process-global pathlib, os or system policy changes.
"""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path
from typing import Any


def _extended(path: Any) -> Any:
    text = os.fspath(path)
    if not isinstance(text, str) or not os.path.isabs(text) or text.startswith("\\\\?\\"):
        return path
    normalized = os.path.normpath(text)
    return (
        "\\\\?\\UNC\\" + normalized[2:] if normalized.startswith("\\\\") else "\\\\?\\" + normalized
    )


def _logical(path: Path) -> str:
    text = str(path)
    if text.startswith("\\\\?\\UNC\\"):
        return "\\\\" + text[8:]
    return text[4:] if text.startswith("\\\\?\\") else text


class _WindowsContentPath(Path):
    """Preserve path algebra while using long-path-aware filesystem operations."""

    def resolve(self, strict: bool = False) -> _WindowsContentPath:
        return type(self)(_logical(Path(_extended(self.absolute())).resolve(strict=strict)))

    def stat(self, *, follow_symlinks: bool = True) -> os.stat_result:
        return Path(_extended(self)).stat(follow_symlinks=follow_symlinks)

    def open(self, *args: Any, **kwargs: Any) -> Any:
        return Path(_extended(self)).open(*args, **kwargs)

    def mkdir(self, mode: int = 0o777, parents: bool = False, exist_ok: bool = False) -> None:
        Path(_extended(self)).mkdir(mode=mode, parents=parents, exist_ok=exist_ok)

    def unlink(self, missing_ok: bool = False) -> None:
        Path(_extended(self)).unlink(missing_ok=missing_ok)

    def rmdir(self) -> None:
        Path(_extended(self)).rmdir()

    def iterdir(self) -> Any:
        with os.scandir(_extended(self)) as entries:
            for entry in entries:
                yield self / entry.name

    def _scandir(self) -> Any:
        return os.scandir(_extended(self))


class _FilesystemOS:
    def __init__(self, original: Any) -> None:
        self.original = original

    def __getattr__(self, name: str) -> Any:
        return getattr(self.original, name)

    def open(self, path: Any, flags: int, mode: int = 0o777, **kwargs: Any) -> int:
        text = os.fspath(path)
        if (
            isinstance(text, str)
            and len(text) >= 248
            and os.path.isabs(text)
            and not text.startswith("\\\\?\\")
            and kwargs.get("dir_fd") is None
        ):
            path = _extended(text)
        return int(self.original.open(path, flags, mode, **kwargs))


def install_windows_long_paths() -> None:
    if sys.platform != "win32":
        return
    filesystem: Any = importlib.import_module("deepagents.backends.filesystem")
    original_os = filesystem.os
    if not isinstance(original_os, _FilesystemOS):
        filesystem.os = _FilesystemOS(original_os)
        filesystem.Path = _WindowsContentPath
    from octop_harness.backends.workspace import BackendWorkspace

    workspace_class: Any = BackendWorkspace
    if not getattr(workspace_class, "_kxcz_long_paths", False):
        original = workspace_class._disk_path_for_mutation

        def mutation_path(self: Any, path: str) -> Path:
            # Original helper performs backend dispatch and containment checks first.
            return Path(_extended(original(self, path)))

        workspace_class._disk_path_for_mutation = mutation_path
        workspace_class._kxcz_long_paths = True
