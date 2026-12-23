"""Run the pinned Windows components, never a program named by a request."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

VERSION = "2.0.0.1208"
_REVISION = "8ef6731e"
_MANIFEST = "f7528cd7fe28fb69cb2afc54f162a01f0dc1f3e2acd73da32526f9965825e5eb"
_SHELL = "c4437af33ab4b2473524c9071d8b3903d97dd38e6ea90f7b76e111680ce27b28"
Component = Literal["native", "calculator", "analysis"]
_FILES: dict[Component, str] = {
    "native": "caishui-ui-shell.exe",
    "calculator": "tax-advisor-cli.exe",
    "analysis": "tax-analysis.exe",
}
_slots = threading.BoundedSemaphore(2)
_launch = threading.Lock()
_window: subprocess.Popen[bytes] | None = None


class AdvisorUnavailable(Exception):
    """An incomplete installation or unavailable local runtime."""


def bundle() -> Path:
    repo = Path(__file__).resolve().parents[4]
    if (repo / "src/octop/infra/taxdesk/runtime.py").resolve() == Path(__file__).resolve():
        return repo / ".dev-state" / "tax-advisor"
    return Path(sys.executable).resolve().parent.parent / "tax-advisor"


@lru_cache(maxsize=32)
def _digest(path: Path, mtime: int, size: int) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _matches(path: Path, expected: str) -> bool:
    info = path.stat()
    return _digest(path, info.st_mtime_ns, info.st_size) == expected


def executable(component: Component) -> Path:
    if sys.platform != "win32":
        raise AdvisorUnavailable
    root = bundle()
    target = root / "program" / _FILES[component]
    try:
        if not _matches(root / "manifest.json", _MANIFEST):
            raise AdvisorUnavailable
        digest = _SHELL
        if component != "native":
            checksum = "cli.sha256" if component == "calculator" else "analysis.sha256"
            digest = (root / checksum).read_text(encoding="ascii").strip()
        if not _matches(target, digest):
            raise AdvisorUnavailable
    except (OSError, UnicodeError) as exc:
        raise AdvisorUnavailable from exc
    return target


def available(component: Component) -> bool:
    try:
        executable(component)
        return True
    except AdvisorUnavailable:
        return False


def _environment(folder: Path) -> dict[str, str]:
    # Do not inherit model credentials, developer parser paths or Qt plugin overrides.
    keys = {
        "systemroot",
        "windir",
        "userprofile",
        "username",
        "appdata",
        "localappdata",
        "homedrive",
        "homepath",
        "temp",
        "tmp",
        "programdata",
        "programfiles",
        "programfiles(x86)",
        "commonprogramfiles",
        "comspec",
        "computername",
        "public",
    }
    env = {key: value for key, value in os.environ.items() if key.lower() in keys}
    system = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"))
    env["PATH"] = os.pathsep.join(map(str, (folder, system / "System32", system)))
    return env


def open_window() -> None:
    global _window
    path = executable("native")
    with _launch:
        if _window is not None and _window.poll() is None:
            raise AdvisorUnavailable("already_open")
        try:
            _window = subprocess.Popen(
                [str(path)],
                cwd=path.parent,
                env=_environment(path.parent),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            raise AdvisorUnavailable from exc


def invoke(component: Literal["calculator", "analysis"], payload: dict[str, Any]) -> dict[str, Any]:
    path = executable(component)
    request = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode() + b"\n"
    if len(request) > 1_000_000:
        raise ValueError("input_too_large")
    if not _slots.acquire(timeout=5):
        raise AdvisorUnavailable("busy")
    try:
        completed = subprocess.run(
            [str(path)],
            input=request,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=path.parent,
            env=_environment(path.parent),
            timeout=90 if component == "analysis" else 45,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        result = json.loads(completed.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        raise AdvisorUnavailable from exc
    finally:
        _slots.release()
    if not isinstance(result, dict) or result.get("version") != _REVISION:
        raise AdvisorUnavailable
    if result.get("ok") is not True:
        raise ValueError(str(result.get("error") or "invalid_input")[:500])
    if completed.returncode:
        raise AdvisorUnavailable
    return result
