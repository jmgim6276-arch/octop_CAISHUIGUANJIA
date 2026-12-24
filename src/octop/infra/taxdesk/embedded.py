"""One supervised Qt surface per desktop. No passwords, bearer tokens or HWNDs from the page."""

from __future__ import annotations

import contextlib
import hmac
import json
import os
import subprocess
import threading
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from octop.infra.taxdesk import runtime

_HOST_KEY = os.environ.pop("KXCZ_ADVISOR_HOST_KEY", "")

# These local workflows are distributed with the commercial desktop. They do
# not grant any access to the standalone account, mail and online services.
_LOCAL_MODULES = (
    "smart-tax",
    "financial-statements",
    "purchase-sales-invoices",
    "tax-library",
    "contract-library",
)


class Frame(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    lease: UUID
    sequence: int = Field(gt=0, le=2**53 - 1, strict=True)
    op: Literal["mount", "place", "close", "heartbeat", "hide"]
    bounds: tuple[float, float, float, float] | None = None

    @model_validator(mode="after")
    def validate_bounds(self) -> Frame:
        if self.op in ("mount", "place"):
            if self.bounds is None:
                raise ValueError("missing_bounds")
            left, top, right, bottom = self.bounds
            if not (0 <= left < right <= 1 and 0 < top < bottom <= 1):
                raise ValueError("invalid_bounds")
        return self


@dataclass(frozen=True)
class Host:
    pid: int
    handle: int

    @classmethod
    def current(cls) -> Host | None:
        if len(_HOST_KEY) != 64:
            return None
        try:
            pid = int(os.environ["KXCZ_ADVISOR_HOST_PID"])
            handle = int(os.environ["KXCZ_ADVISOR_HOST_HWND"])
        except (ValueError, KeyError):
            return None
        if 0 < pid < 2**31 and 0 < handle < 2**64:
            return cls(pid, handle)
        return None

    @staticmethod
    def matches(key: str) -> bool:
        expected = _HOST_KEY
        return len(expected) == 64 and key.isascii() and hmac.compare_digest(expected, key)


def _send(proc: subprocess.Popen[bytes], payload: dict[str, Any]) -> None:
    if not proc.stdin or proc.poll() is not None:
        raise runtime.AdvisorUnavailable
    proc.stdin.write(json.dumps(payload, ensure_ascii=False).encode() + b"\n")
    proc.stdin.flush()


def _finish(proc: subprocess.Popen[bytes]) -> None:
    # Closing the anonymous pipe also revokes the grant if the backend exits.
    if proc.stdin:
        with contextlib.suppress(OSError):
            proc.stdin.close()
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)
    if proc.stdout:
        proc.stdout.close()


def _start(host: Host, uid: int, name: str) -> subprocess.Popen[bytes]:
    path = runtime.executable("native")
    proc = subprocess.Popen(
        [str(path)],
        cwd=path.parent,
        env=runtime._environment(path.parent),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        _send(
            proc,
            {
                "pid": host.pid,
                "host": str(host.handle),
                "profile": str(uid),
                "name": name[:128],
                "modules": _LOCAL_MODULES,
            },
        )
        ready = threading.Event()
        receipt: list[bytes] = []

        def read_ready() -> None:
            try:
                if proc.stdout:
                    receipt.append(proc.stdout.readline(80).strip())
            finally:
                ready.set()

        threading.Thread(target=read_ready, daemon=True).start()
        if not ready.wait(30) or receipt != [f"READY {runtime.VERSION}".encode()]:
            raise runtime.AdvisorUnavailable("embedding_failed")
        return proc
    except Exception:
        _finish(proc)
        raise


@dataclass
class _Surface:
    owner: int
    lease: UUID
    sequence: int
    process: subprocess.Popen[bytes]


_lock = threading.Lock()
_surface: _Surface | None = None


def update(host: Host, uid: int, name: str, frame: Frame) -> None:
    global _surface
    with _lock:
        try:
            surface = _surface
            if surface and (surface.lease, surface.owner) == (frame.lease, uid):
                if frame.sequence <= surface.sequence:
                    return
            elif frame.op != "mount":
                if frame.op == "close":
                    return
                raise runtime.AdvisorUnavailable("expired_surface")
            if frame.op == "mount":
                _surface = None
                if surface:
                    _finish(surface.process)
                surface = _surface = _Surface(uid, frame.lease, 0, _start(host, uid, name))
            if surface is None:
                raise runtime.AdvisorUnavailable
            if frame.op == "close":
                _surface = None
                _finish(surface.process)
                return
            op = "place" if frame.op == "mount" else frame.op
            _send(surface.process, {"op": op, "bounds": frame.bounds})
            surface.sequence = frame.sequence
        except (OSError, subprocess.SubprocessError) as exc:
            raise runtime.AdvisorUnavailable("embedding_failed") from exc
