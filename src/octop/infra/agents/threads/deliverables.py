"""Private, thread-scoped snapshots of files actually produced by a tool call."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import stat
from collections.abc import Callable
from pathlib import Path, PurePosixPath, PureWindowsPath
from tempfile import NamedTemporaryFile

DOCUMENT_TYPES = frozenset(
    {".csv", ".xlsx", ".docx", ".pptx", ".pdf", ".md", ".txt", ".json", ".png", ".jpg", ".jpeg"}
)


def _key(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:32]


def output_path(workspace: Path, raw: str) -> Path | None:
    """Accept only document outputs beneath the local workspace, without links."""
    value = raw.replace("\\", "/")
    host_path = Path(value)
    if host_path.is_absolute() and host_path.is_relative_to(workspace):
        value = host_path.relative_to(workspace).as_posix()
    rel = PurePosixPath(value.removeprefix("/"))
    if not rel.parts or rel.parts[0] not in {"outputs", "outbound", "generated"}:
        return None
    if rel.suffix.lower() not in DOCUMENT_TYPES:
        return None
    current = workspace
    for part in rel.parts:
        if (
            part.startswith(".")
            or part.endswith((" ", "."))
            or re.search(r'[<>:"|?*\x00-\x1f]', part)
            or PureWindowsPath(part).is_reserved()
        ):
            return None
        current = current / part
        if current.is_symlink() or current.is_junction():
            return None
    if current.exists() and (not current.is_file() or current.stat().st_nlink != 1):
        return None
    return current


def declared_script_outputs(command: str) -> tuple[str, bool] | None:
    """Read literal Python script CLI declarations; never interpret shell syntax."""
    if any(token in command for token in (";", "|", "&", "$", "`", ">", "<", "\n")):
        return None
    try:
        argv = [arg.strip("\"'") for arg in shlex.split(command, posix=False)]
    except ValueError:
        return None
    if len(argv) < 4 or Path(argv[0]).stem.lower() not in {"python", "python3", "py"}:
        return None
    if not argv[1].lower().endswith(".py"):
        return None
    for index, arg in enumerate(argv[:-1]):
        if arg in {"--output", "--output-dir"}:
            target = argv[index + 1].replace("\\", "/").rstrip("/")
            if target.startswith("outputs/") and len(PurePosixPath(target).parts) >= 2:
                return target, arg == "--output-dir"
    return None


def _document_stamp(path: Path) -> str:
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def output_stamps(
    workspace: Path, target: str, directory: bool, can_read: Callable[[str], bool] = lambda _: True
) -> dict[str, str]:
    if not directory:
        path = output_path(workspace, target)
        return (
            {target: _document_stamp(path)} if path and path.is_file() and can_read(target) else {}
        )
    probe = output_path(workspace, target + "/probe.txt")
    if probe is None or not probe.parent.is_dir():
        return {}
    found: dict[str, str] = {}
    for parent, folders, names in os.walk(probe.parent, followlinks=False):
        folders[:] = [
            name
            for name in folders
            if not name.startswith(".")
            and not (Path(parent) / name).is_junction()
            and not (Path(parent) / name).is_symlink()
        ]
        for name in names:
            rel = (Path(parent) / name).relative_to(workspace).as_posix()
            path = output_path(workspace, rel)
            if path is not None and path.is_file() and can_read(rel):
                found[rel] = _document_stamp(path)
    return found


def declared_manifest(
    workspace: Path, folder: str, files: dict[str, str], previous: dict[str, str]
) -> set[str] | None:
    """The installed business_delivery scripts emit result.json in their declared directory."""
    name = folder + "/result.json"
    if name not in files or files[name] == previous.get(name):
        return None
    path = output_path(workspace, name)
    if path is None or path.stat().st_size > 1024 * 1024:
        return None
    try:
        result = json.loads(path.read_bytes())
    except (ValueError, UnicodeError):
        return None
    if not isinstance(result, dict) or result.get("status") != "completed":
        return None
    fields = result.get("artifacts", result.get("evidence_files"))
    if not isinstance(fields, list):
        return None
    return {
        name,
        folder + "/analysis.md",
        *(v for v in fields if isinstance(v, str) and v in files),
    }


def _atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(data)
        except BaseException:
            file.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class TurnDeliverables:
    def __init__(self, profile: Path, thread_id: str) -> None:
        self.directory = profile / "chat-deliverables" / _key(thread_id)

    def capture(
        self, workspace: Path, raw: str, call_id: str, *, created: bool
    ) -> dict[str, str] | None:
        path = output_path(workspace, raw)
        if not call_id or path is None or not path.is_file():
            return None
        objects = self.directory / "objects"
        objects.mkdir(parents=True, exist_ok=True)
        with path.open("rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                return None
            with NamedTemporaryFile(dir=objects, delete=False) as out:
                temporary = Path(out.name)
                checksum = hashlib.sha256()
                try:
                    while chunk := source.read(1024 * 1024):
                        checksum.update(chunk)
                        out.write(chunk)
                    if (
                        out.tell() != info.st_size
                        or info.st_mtime_ns != os.fstat(source.fileno()).st_mtime_ns
                        or output_path(workspace, raw) != path
                        or not os.path.samestat(path.stat(), info)
                    ):
                        return None
                    digest = checksum.hexdigest()
                    out.close()
                    blob = objects / digest
                    if not blob.exists():
                        temporary.replace(blob)
                finally:
                    out.close()
                    temporary.unlink(missing_ok=True)
        relative = path.relative_to(workspace).as_posix()
        entry = {
            "id": _key(call_id) + _key(relative),
            "call_id": call_id,
            "path": relative,
            "name": path.name,
            "kind": "created" if created else "updated",
            "digest": digest,
        }
        _atomic(
            self.directory / "entries" / _key(call_id) / (entry["id"][32:] + ".json"),
            json.dumps(entry).encode(),
        )
        return {key: entry[key] for key in ("id", "name", "path", "kind", "digest")}

    def get(self, item: str) -> tuple[str, Path] | None:
        if not re.fullmatch(r"[0-9a-f]{64}", item):
            return None
        manifest = self.directory / "entries" / item[:32] / (item[32:] + ".json")
        if not manifest.is_file():
            return None
        entry = json.loads(manifest.read_bytes())
        if not re.fullmatch(r"[0-9a-f]{64}", entry["digest"]):
            return None
        blob = self.directory / "objects" / entry["digest"]
        return (entry["name"], blob) if blob.is_file() else None
