"""Private workspace overlays over an immutable, verified company resource tree.

Only newly created local workspaces opt in. No links are created, and all writes
continue into the private workspace. Shell execution materializes the resources
it needs because ordinary OS processes cannot read a virtual overlay.
"""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from typing import Any, cast

from deepagents.backends.protocol import BackendProtocol
from octop_harness.backends.local_shell import HarnessLocalShellBackend
from octop_harness.backends.workspace import BackendWorkspace

from .catalog import ContentError, content_path, parse_json, sha256
from .storage import atomic_json, installed_version_path, store_path


class SharedResources:
    def __init__(self, root: Path, workspace: Path) -> None:
        self.path = store_path(root / "shared.json")
        self.workspace = workspace.resolve()
        # Keep logical workspace names unchanged. Check containment and perform
        # private overlay I/O under the same Windows long-path-aware root.
        self._private_root = store_path(self.workspace)
        self._stamp: int | None = None
        self._data: dict[str, Any] = {}
        self._lock = threading.RLock()

    def data(self) -> dict[str, Any]:
        stamp = self.path.stat().st_mtime_ns if self.path.exists() else None
        if stamp != self._stamp:
            self._data = parse_json(self.path.read_bytes()) if stamp else {}
            self._stamp = stamp
        return self._data

    def relative(self, key: str) -> str:
        raw = str(key).replace("\\", "/")
        root = self.workspace.as_posix().rstrip("/")
        if raw.lower().startswith(root.lower() + "/"):
            raw = raw[len(root) + 1 :]
        return content_path(raw.lstrip("/"))

    def source(self, key: str) -> Path | None:
        verified = self.verified_source(key)
        return verified[0] if verified is not None else None

    def verified_source(self, key: str) -> tuple[Path, bytes] | None:
        """Return exactly the bytes checked on this access. Never cache verified content."""
        try:
            relative = self.relative(key)
        except ContentError:
            return None
        state = self.data()
        entry = state.get("files", {}).get(relative)
        if not entry or relative in state.get("deleted", []):
            return None
        private = self.private_path(relative)
        if private.exists():
            return None
        root = store_path(installed_version_path(Path(state["source"])))
        path = root / content_path(entry["path"])
        if path.is_symlink() or path.is_junction() or not path.resolve().is_relative_to(root):
            raise ContentError("shared resource escaped its verified source")
        data = path.read_bytes()
        if sha256(data) != entry["sha256"]:
            raise ContentError("shared company resource changed")
        return path, data

    def private_path(self, key: str) -> Path:
        path = self._private_root / self.relative(key)
        if not path.resolve().is_relative_to(self._private_root):
            raise PermissionError("company resource overlay escaped its workspace")
        return path

    def prepare(self, source: Path, files: dict[str, dict[str, str]]) -> None:
        with self._lock:
            atomic_json(self.path, {"source": str(source), "files": files, "deleted": []})
            self._stamp = None

    def hide(self, key: str) -> None:
        with self._lock:
            relative = self.relative(key)
            state = self.data()
            deleted = set(state.get("deleted", []))
            count = len(deleted)
            deleted.update(
                path
                for path in state.get("files", {})
                if path == relative or path.startswith(relative.rstrip("/") + "/")
            )
            if len(deleted) == count:
                return
            atomic_json(self.path, {**state, "deleted": sorted(deleted)})
            self._stamp = None

    def hide_shared_files(self, files: dict[str, str]) -> set[str]:
        """Mask exact public files in one write. Leave private paths to the backend."""
        with self._lock:
            state = self.data()
            deleted = set(state.get("deleted", []))
            hidden = {
                logical: key
                for logical, key in files.items()
                if key in state.get("files", {})
                and key not in deleted
                and not self.private_path(key).exists()
            }
            if hidden:
                deleted.update(hidden.values())
                atomic_json(self.path, {**state, "deleted": sorted(deleted)})
                self._stamp = None
            return set(hidden)

    def retirement_snapshot(self, keys: list[str]) -> dict[str, Any] | None:
        """Only coalesce masks when every path belongs exclusively to the public overlay."""
        with self._lock:
            state = self.data()
            files = state.get("files", {})
            deleted = set(state.get("deleted", []))
            if any(
                key not in files or key in deleted or self.private_path(key).exists()
                for key in keys
            ):
                return None
            return state

    def retire_shared_files(self, keys: list[str], snapshot: dict[str, Any]) -> None:
        """Publish one mask or fail closed. Never fall back to deleting a private copy."""
        with self._lock:
            # The preflight may span several read batches. Check the persisted mapping
            # independently of the metadata cache, then check every private path again.
            if (
                parse_json(self.path.read_bytes()) != snapshot
                or self.retirement_snapshot(keys) != snapshot
            ):
                raise ContentError("workspace changed while updating")
            deleted = set(snapshot.get("deleted", []))
            deleted.update(keys)
            atomic_json(self.path, {**snapshot, "deleted": sorted(deleted)})
            self._stamp = None

    def materialize(self, key: str | None = None) -> None:
        """Copy only the requested subtree; private edits always take precedence."""
        with self._lock:
            prefix = self.relative(key) if key and key != "/" else ""
            for relative in self.data().get("files", {}):
                if (
                    prefix
                    and relative != prefix
                    and not relative.startswith(prefix.rstrip("/") + "/")
                ):
                    continue
                verified = self.verified_source(relative)
                if verified is not None:
                    target = self.private_path(relative)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    # Exclusive create protects an external edit that raced preparation.
                    try:
                        with target.open("xb") as output:
                            output.write(verified[1])
                    except FileExistsError:
                        pass


class SharedBackend(BackendProtocol):
    """Backend adapter: reads fall through, mutations never touch the source."""

    def __init__(self, inner: Any, resources: SharedResources) -> None:
        self.inner = inner
        self.resources = resources

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def read(self, file_path: str, offset: int = 0, limit: int = 2000) -> Any:
        source = self.resources.source(file_path)
        if source is None:
            return self.inner.read(file_path, offset=offset, limit=limit)
        from octop_harness.backends import resolve_backend

        # Reading a skill's instructions prepares its own scripts for subsequent
        # execution. Listing skills does not use this path and stays copy-free.
        if file_path.endswith("/SKILL.md"):
            self.resources.materialize(file_path.rsplit("/", 1)[0])
        backend = resolve_backend(
            {"type": "filesystem", "root_dir": str(source.parent), "virtual_mode": True}
        )
        return backend.read("/" + source.name, offset=offset, limit=limit)

    async def aread(self, file_path: str, offset: int = 0, limit: int = 2000) -> Any:
        return await asyncio.to_thread(self.read, file_path, offset, limit)

    def download_files(self, paths: list[str]) -> Any:
        from deepagents.backends.protocol import FileDownloadResponse

        result = []
        for path in paths:
            verified = self.resources.verified_source(path)
            if verified is None:
                result.extend(self.inner.download_files([path]))
            else:
                result.append(FileDownloadResponse(path=path, content=verified[1]))
        return result

    async def adownload_files(self, paths: list[str]) -> Any:
        return await asyncio.to_thread(self.download_files, paths)

    def write(self, file_path: str, content: str) -> Any:
        return self.inner.write(file_path, content)

    async def awrite(self, file_path: str, content: str) -> Any:
        return await self.inner.awrite(file_path, content)

    def upload_files(self, files: list[tuple[str, bytes]]) -> Any:
        return self.inner.upload_files(files)

    async def aupload_files(self, files: list[tuple[str, bytes]]) -> Any:
        return await self.inner.aupload_files(files)

    def ls(self, path: str) -> Any:
        from deepagents.backends.protocol import LsResult

        result = self.inner.ls(path)
        # Native directories end in '/', shared keys do not. Once materialized,
        # the same directory must not be traversed twice during a skill export.
        rows = {row["path"].rstrip("/"): row for row in (result.entries or [])}
        try:
            prefix = self.resources.relative(path).rstrip("/") + "/"
        except ContentError:
            prefix = ""
        state = self.resources.data()
        for relative in state.get("files", {}):
            if relative in state.get("deleted", []) or not relative.startswith(prefix):
                continue
            suffix = relative[len(prefix) :]
            name, _, child = suffix.partition("/")
            key = "/" + prefix + name
            rows.setdefault(key, {"path": key, "is_dir": bool(child), "size": 0})
        # The harness probes the optional legacy root before the canonical one.
        # An absent legacy directory must not add a warning to the model prompt.
        if (
            not rows
            and path == "/skills"
            and result.error == "Path '/skills': path_not_found"
            and any(key.startswith(".kxcz/skills/") for key in state.get("files", {}))
        ):
            return LsResult(entries=[])
        return LsResult(entries=list(rows.values()), error=None if rows else result.error)

    async def als(self, path: str) -> Any:
        return await asyncio.to_thread(self.ls, path)

    def edit(
        self, file_path: str, old_string: str, new_string: str, replace_all: bool = False
    ) -> Any:
        self.resources.materialize(file_path)
        return self.inner.edit(file_path, old_string, new_string, replace_all)

    async def aedit(
        self, file_path: str, old_string: str, new_string: str, replace_all: bool = False
    ) -> Any:
        return await asyncio.to_thread(self.edit, file_path, old_string, new_string, replace_all)

    def delete_path(self, path: str) -> None:
        from octop_harness.backends.utils import delete_local_path

        private = self.resources.private_path(path)
        if private.exists():
            delete_local_path(private)
        self.resources.hide(path)

    async def adelete_path(self, path: str) -> None:
        await asyncio.to_thread(self.delete_path, path)

    def move_path(self, source: str, destination: str) -> None:
        from octop_harness.backends.utils import move_local_path

        target = self.resources.private_path(destination)
        if target.exists() or self.resources.source(destination) is not None:
            raise FileExistsError(destination)
        self.resources.materialize(source)
        private = self.resources.private_path(source)
        move_local_path(private, target)
        self.resources.hide(source)

    async def amove_path(self, source: str, destination: str) -> None:
        await asyncio.to_thread(self.move_path, source, destination)

    def glob(self, pattern: str, path: str | None = None) -> Any:
        self.resources.materialize(path)
        return self.inner.glob(pattern, path)

    async def aglob(self, pattern: str, path: str | None = None) -> Any:
        return await asyncio.to_thread(self.glob, pattern, path)

    def grep(
        self,
        pattern: str,
        path: str | None = None,
        glob: str | None = None,
        *,
        max_count: int | None = None,
        context_lines: int = 0,
    ) -> Any:
        self.resources.materialize(path)
        return self.inner.grep(
            pattern, path, glob, max_count=max_count, context_lines=context_lines
        )

    async def agrep(
        self,
        pattern: str,
        path: str | None = None,
        glob: str | None = None,
        *,
        max_count: int | None = None,
        context_lines: int = 0,
    ) -> Any:
        return await asyncio.to_thread(
            self.grep, pattern, path, glob, max_count=max_count, context_lines=context_lines
        )

    def delete(self, file_path: str) -> Any:
        from deepagents.backends.protocol import DeleteResult

        self.delete_path(file_path)
        return DeleteResult(path=file_path)

    def execute(self, command: str, *, timeout: int | None = None) -> Any:
        # Preserve existing scripts using cwd-relative paths and resource mounts.
        # This is paid only by experts actually executing shell commands.
        self.resources.materialize()
        return self.inner.execute(command, timeout=timeout)

    async def aexecute(self, command: str, *, timeout: int | None = None) -> Any:
        await asyncio.to_thread(self.resources.materialize)
        return await self.inner.aexecute(command, timeout=timeout)


class SharedShellBackend(SharedBackend, HarnessLocalShellBackend):
    """Retain harness shell detection and its dynamic workspace dotenv reader."""

    def set_workspace_dotenv_reader(self, reader: Any) -> None:
        self.inner.set_workspace_dotenv_reader(reader)


def shared_backend(inner: Any, resources: SharedResources) -> SharedBackend:
    adapter = SharedShellBackend if isinstance(inner, HarnessLocalShellBackend) else SharedBackend
    return adapter(inner, resources)


class SharedWorkspace(BackendWorkspace):
    @property
    def resources(self) -> SharedResources:
        return cast(SharedBackend, self.backend).resources

    def _absent_local_content(self, fragments: list[str]) -> bool:
        """Avoid repeat mount probes only when all local read candidates are absent."""
        from deepagents.backends.filesystem import FilesystemBackend

        inner = cast(SharedBackend, self.backend).inner
        root = self.resources.workspace
        if (
            type(inner) not in (FilesystemBackend, HarnessLocalShellBackend)
            or inner.virtual_mode is not True
            or inner.cwd != root
            or self.workspace_dir != root
        ):
            return False

        # The built-in virtual mount is the workspace itself. Probe both prefixed
        # and legacy paths on every call; a personal copy can appear at any time.
        # Leave aliases, long Windows paths and uncertain errors to the harness.
        state = self.resources.data()
        for key in fragments:
            if key in state.get("files", {}) and key not in state.get("deleted", []):
                return False
            try:
                path = root / content_path(key)
                if len(str(path).encode()) >= 248 or str(path.resolve()) != str(path):
                    return False
            except (OSError, RuntimeError, ValueError):
                return False
            try:
                path.stat()
            except FileNotFoundError:
                continue
            except OSError:
                return False
            return False
        return self.resources.data() is state

    def download_bytes(self, path: str) -> bytes | None:
        # Match the harness's first choice exactly. Leave private files and legacy
        # fallback order to the harness instead of reopening a verified public path.
        fragments = self._read_fragments(path)
        verified = self.resources.verified_source(fragments[0])
        if verified is not None:
            return verified[1]
        if str(path).startswith(("skills/", "tools/")) and self._absent_local_content(fragments):
            return None
        return super().download_bytes(path)

    def exists(self, path: str) -> bool:
        key = self.system_rel(path).strip("/")
        state = self.resources.data()
        files = state.get("files", {})
        deleted = set(state.get("deleted", []))
        if any(
            (p == key or p.startswith(key.rstrip("/") + "/")) and p not in deleted for p in files
        ):
            return True
        return super().exists(path)

    def materialize_local(self, path: str, *, map_system_paths: bool = True) -> Path | None:
        key = self.system_rel(path) if map_system_paths else path
        source = self.resources.source(key)
        return (
            source
            if source is not None
            else super().materialize_local(path, map_system_paths=map_system_paths)
        )


def shared_workspace(
    backend: Any, workspace: Path, state: Path, system_files_path: str
) -> SharedWorkspace:
    return SharedWorkspace(
        shared_backend(backend, SharedResources(state, workspace)),
        workspace,
        system_files_path=system_files_path,
    )
