"""Atomic content metadata and cross-process publication locks on Windows and Linux."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from itertools import batched
from pathlib import Path
from typing import Any

from .catalog import ContentError, canonical_json, content_path

_WINDOWS_RETRY_DELAYS = (0.05, 0.1, 0.2, 0.4, 0.8, 0.8, None)

# The Windows launcher creates this fixed, single ASCII component only after
# reproducing Win32 234 on the installation volume and successfully retrying
# under it. Never shorten it or move the verified files out after staging.
_COMPATIBLE_CONTENT_DIR = (
    "windows-utf8-compatible-storage-v1-for-signed-company-expert-instructions-"
    "skill-packages-document-templates-and-reference-materials"
)


def public_content_root(runtime: Path) -> Path:
    """Resolve both installer layouts without following a configurable redirect."""
    public = runtime / "public-content"
    base = store_path(runtime) / "public-content"
    compatible = base / _COMPATIBLE_CONTENT_DIR
    for directory in (base, compatible):
        try:
            directory.lstat()
        except FileNotFoundError:
            return public
        if directory.is_symlink() or directory.is_junction() or not directory.is_dir():
            raise ContentError("invalid public content storage directory")
    return compatible


def store_path(root: Path) -> Path:
    """Content trees can exceed Win32 MAX_PATH even under an ordinary user profile."""
    absolute = str(root.resolve())
    if sys.platform != "win32" or absolute.startswith("\\\\?\\"):
        return Path(absolute)
    if absolute.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + absolute[2:])
    return Path("\\\\?\\" + absolute)


def installed_version_path(saved: Path, *, package: bool = False) -> Path:
    """Reopen a missing public version after an in-place installer layout switch.

    Only the running embedded interpreter identifies the installation. Do not
    infer a new root from user state, a backup, or the latest release.
    """
    interpreter = Path(sys.executable).parent
    if interpreter.name != "runtime" or "public-content" not in saved.parts or saved.exists():
        return saved
    runtime = interpreter.parent
    version = saved.name if package else saved.parent.name
    suffix = (
        Path("packages/.company-content/versions") / version
        if package
        else Path("cache/releases") / version / "source"
    )
    # Older shared.json paths can have either Win32 spelling.
    public = runtime / "public-content"
    extended = store_path(runtime) / "public-content"
    if not any(
        saved in (base / suffix, base / _COMPATIBLE_CONTENT_DIR / suffix)
        for base in (public, extended)
    ):
        return saved

    from .release import version_tuple

    version_tuple(version)
    current = public_content_root(extended.parent)
    for part in suffix.parts:
        current /= part
        if current.is_symlink() or current.is_junction():
            raise ContentError("invalid public content version directory")
        if not current.is_dir():
            return saved
    return current


@contextmanager
def content_lock(root: Path) -> Iterator[None]:
    """One writer per content store; fail promptly so API callers can retry."""
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".write.lock").open("a+b") as handle:
        if handle.seek(0, os.SEEK_END) == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ContentError("content store is busy; retry shortly") from exc
        try:
            yield
        finally:
            handle.seek(0)
            if sys.platform == "win32":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def atomic_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        # A short-lived Windows reader (e.g. a scanner) can deny replacement of
        # shared.json. Keep the old file intact and retry the same flushed bytes.
        for delay in _WINDOWS_RETRY_DELAYS:
            try:
                os.replace(temporary, path)
                break
            except PermissionError as exc:
                if sys.platform != "win32" or exc.winerror not in {5, 32, 33} or delay is None:
                    raise
                time.sleep(delay)
    finally:
        temporary.unlink(missing_ok=True)


def atomic_json(path: Path, data: Any) -> None:
    atomic_bytes(path, canonical_json(data))


def _entries(root: Path, files: dict[str, bytes]) -> Iterator[tuple[Path, bytes]]:
    parents = {root}
    for relative, data in files.items():
        path = root / content_path(relative)
        if path.parent not in parents:
            path.parent.mkdir(parents=True, exist_ok=True)
            parents.add(path.parent)
        yield path, data


def _write_entry(entry: tuple[Path, bytes]) -> None:
    path, data = entry
    with path.open("xb") as stream:
        stream.write(data)


def write_new_tree(root: Path, files: dict[str, bytes]) -> None:
    """Only materialize already validated files into a fresh private directory."""
    root.mkdir(parents=True, exist_ok=False)
    entries = _entries(root, files)
    if sys.platform != "win32" or len(files) < 128:
        for entry in entries:
            _write_entry(entry)
        return
    # Overlap two independent file writes. Keep directory creation serial,
    # bound pending futures and join both writers before publishing the tree.
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="content-write") as pool:
        for batch in batched(entries, 64):
            for _ in pool.map(_write_entry, batch):
                pass


def atomic_new_tree(root: Path, files: dict[str, bytes]) -> None:
    """Publish a complete tree by same-filesystem rename; partial staging stays invisible."""
    parent = root.parent.resolve()
    parent.mkdir(parents=True, exist_ok=True)
    destination = parent / root.name
    if sys.platform == "win32":
        # mkdtemp uses a protected 0700 ACL. An elevated install's OWNER RIGHTS
        # then means Administrators; the moved tree stays unreadable to normal
        # users. Inherit this store's ACL, without granting any additional access.
        temporary_parent = parent / f".staging-{uuid.uuid4().hex}"
        temporary_parent.mkdir()
    else:
        temporary_parent = Path(tempfile.mkdtemp(prefix=".staging-", dir=parent))
    temporary = temporary_parent / "content"
    if not temporary.resolve().is_relative_to(parent) or destination.parent != parent:
        raise ContentError("content staging escaped its store")
    write_new_tree(temporary, files)
    # Windows indexers/virus scanners can briefly hold a newly written child
    # without FILE_SHARE_DELETE. Keep the complete staged tree and retry only
    # that platform's access/sharing errors, never replace an existing version.
    for delay in _WINDOWS_RETRY_DELAYS:
        if destination.exists():
            raise ContentError("immutable content directory already exists")
        try:
            temporary.rename(destination)
            break
        except PermissionError as exc:
            if sys.platform != "win32" or exc.winerror not in {5, 32, 33} or delay is None:
                raise
            time.sleep(delay)
    temporary_parent.rmdir()
