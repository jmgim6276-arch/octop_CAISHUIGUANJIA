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

from octop.infra.customers.service import CustomerArchive
from octop.infra.taxdesk import archive, runtime
from octop.infra.taxdesk.cloud import Grant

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
    customer_id: str = Field(default="", max_length=80)

    @model_validator(mode="after")
    def validate_bounds(self) -> Frame:
        if self.customer_id and self.op != "mount":
            raise ValueError("customer_locked")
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


def _start(
    host: Host, uid: int, name: str, svc: CustomerArchive | None, customer: str
) -> subprocess.Popen[bytes]:
    path = runtime.executable("native")
    directory = ""
    if svc is not None:
        try:
            directory = str(archive.archive_dir(svc, uid, customer))
            archive.recover(svc, uid)
        except (OSError, ValueError) as exc:
            raise runtime.AdvisorUnavailable("archive_unavailable") from exc
    proc = subprocess.Popen(
        [str(path)],
        cwd=path.parent,
        env=runtime._environment(path.parent),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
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
                "archive_dir": directory,
                "customer_id": customer,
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
    grant: Grant | None = None
    connecting: bool = False
    last_report: str = ""
    archive_state: str = ""
    cloud_error: str = ""
    host_action: str = ""
    hidden: bool = False


_HOST_ACTIONS = {
    b"HOST_ACTION " + value.encode("ascii"): value
    for value in ("account", "updates", "refresh", "logout")
}


def _receive(surface: _Surface, svc: CustomerArchive, customer: str) -> None:
    """Read events from this child only. Its archive owner can never change."""
    output = surface.process.stdout
    assert output is not None
    try:
        while line := output.readline(16448):
            if not line.endswith(b"\n"):
                # Discard the entire oversized event, including any command-like suffix.
                while line and not line.endswith(b"\n"):
                    line = output.readline(16448)
                continue
            action = _HOST_ACTIONS.get(line.removesuffix(b"\n").removesuffix(b"\r"))
            if action:
                with _lock:
                    if _surface is surface and not surface.hidden and not surface.host_action:
                        surface.host_action = action
                continue
            if line.startswith(b"CLOUD_ERROR "):
                surface.cloud_error = "unavailable"
                continue
            if line.startswith(b"REPORT_ERROR "):
                surface.archive_state = "local"
                continue
            if not line.startswith(b"REPORT ") or not line.endswith(b"\n"):
                continue
            try:
                event = json.loads(line[7:])
                if not isinstance(event, dict):
                    continue
                report = archive.ingest(svc, surface.owner, event, customer)
                if report:
                    surface.last_report = report["id"]
                    surface.archive_state = "saved" if report["customer_id"] else "pending"
            except Exception:
                # The durable receipt is retried at the next mount, even after a crash.
                surface.archive_state = "retry"
    except (OSError, ValueError):
        pass
    finally:
        with _lock:
            old, surface.grant = surface.grant, None
        if old:
            old.revoke()


_lock = threading.Lock()
_surface: _Surface | None = None


def update(
    host: Host, uid: int, name: str, frame: Frame, svc: CustomerArchive | None = None
) -> dict[str, str] | None:
    global _surface
    with _lock:
        try:
            surface = _surface
            if surface and (surface.lease, surface.owner) == (frame.lease, uid):
                if frame.sequence <= surface.sequence:
                    return None
            elif frame.op != "mount":
                if frame.op == "close":
                    return None
                raise runtime.AdvisorUnavailable("expired_surface")
            if frame.op == "mount":
                if frame.customer_id:
                    if svc is None:
                        raise ValueError("invalid_customer")
                    svc.require("customers", uid, frame.customer_id)
                _surface = None
                if surface:
                    _finish(surface.process)
                surface = _surface = _Surface(
                    uid, frame.lease, 0, _start(host, uid, name, svc, frame.customer_id)
                )
                if svc is not None:
                    threading.Thread(
                        target=_receive, args=(surface, svc, frame.customer_id), daemon=True
                    ).start()
            if surface is None:
                raise runtime.AdvisorUnavailable
            if frame.op == "close":
                _surface = None
                _finish(surface.process)
                return None
            op = "place" if frame.op == "mount" else frame.op
            _send(surface.process, {"op": op, "bounds": frame.bounds})
            surface.sequence = frame.sequence
            if op in ("place", "hide"):
                surface.hidden = op == "hide"
            action, surface.host_action = surface.host_action, ""
            return {
                **({"host_action": action} if action and not surface.hidden else {}),
                "report": surface.last_report,
                "archive": surface.archive_state,
                "cloud_error": surface.cloud_error,
            }
        except (OSError, subprocess.SubprocessError) as exc:
            raise runtime.AdvisorUnavailable("embedding_failed") from exc


def begin_connection(uid: int, lease: UUID) -> bool:
    with _lock:
        if not _surface or (_surface.owner, _surface.lease) != (uid, lease):
            raise runtime.AdvisorUnavailable("expired_surface")
        if _surface.connecting:
            return False
        _surface.connecting = True
        return True


def deliver(uid: int, lease: UUID, grant: Grant | None) -> bool:
    """Re-check ownership after the remote call, including close and account switches."""
    delivered = False
    old = None
    with _lock:
        surface = _surface
        if surface and (surface.owner, surface.lease) == (uid, lease):
            surface.connecting = False
            old, surface.grant = surface.grant, None
            surface.cloud_error = ""
            try:
                _send(
                    surface.process,
                    {
                        "op": "cloud",
                        "cloud": grant.native_payload() if grant else {},
                    },
                )
                surface.grant = grant
                delivered = True
            except (OSError, runtime.AdvisorUnavailable):
                pass
    if grant and not delivered:
        grant.revoke()
    if old and (not grant or old.access_token != grant.access_token):
        old.revoke()
    return delivered


def logout(uid: int) -> None:
    global _surface
    with _lock:
        if _surface and _surface.owner == uid:
            previous, _surface = _surface, None
            _finish(previous.process)
