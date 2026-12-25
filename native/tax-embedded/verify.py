"""Exercise the installed Qt bundle under an off-screen Windows parent. No real account required."""

import ctypes
import os
import secrets
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from uuid import uuid4

from octop.infra.customers.service import CustomerArchive
from octop.infra.taxdesk import embedded, runtime


def check_cloud_messages(host, uid, archive):
    # The bound port is deliberately not listening. No service is contacted.
    with socket.socket() as loopback, ThreadPoolExecutor(max_workers=1) as reader:
        loopback.bind(("127.0.0.1", 0))
        proc = embedded._start(host, uid, "Demo", archive, "")
        try:
            assert proc.stdout
            embedded._send(proc, {"op": "cloud", "cloud": {"invalid": True}})
            assert reader.submit(proc.stdout.readline).result(10) == b"CLOUD_ERROR rejected\n"
            cloud = {
                "origin": f"http://127.0.0.1:{loopback.getsockname()[1]}",
                "access_token": secrets.token_urlsafe(48),
                "expires_at": int(time.time()) + 4,
                "account_id": "128",
                "device_id": str(uuid4()),
                "info": {
                    "username": "123****4567",
                    "status": "active",
                    "account_id": "128",
                    "can_start_work": True,
                    "scope": ["account:read", "payroll-mail"],
                },
            }
            embedded._send(proc, {"op": "cloud", "cloud": cloud})
            assert reader.submit(proc.stdout.readline).result(10) == b"CLOUD_ERROR expired\n"
            assert proc.poll() is None
        finally:
            embedded._finish(proc)


def main() -> None:
    if sys.platform != "win32":
        raise SystemExit("Requires a Windows desktop with the embedded components staged.")
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.GetParent.restype = wintypes.HWND
    user32.FindWindowExW.restype = wintypes.HWND
    handle = user32.CreateWindowExW(
        0x08000080,
        "STATIC",
        "Tax Advisor QA",
        0x80000000,
        -12000,
        -12000,
        1350,
        860,
        None,
        None,
        None,
        None,
    )
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    user32.ShowWindow(handle, 4)
    host = embedded.Host(os.getpid(), handle)
    lease = uuid4()
    uid = 9223372036854775806
    sandbox = TemporaryDirectory(prefix="tax-embedded-qa-")
    services = SimpleNamespace(
        paths=SimpleNamespace(customers_dir=Path(sandbox.name)), customer_repo=None
    )
    archive = CustomerArchive(services)

    def frame(seq, operation, bounds=None):
        request = embedded.Frame(lease=lease, sequence=seq, op=operation, bounds=bounds)
        embedded.update(host, uid, "Demo", request, svc=archive)
        until = time.monotonic() + 0.6
        while time.monotonic() < until:
            msg = wintypes.MSG()
            if user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.DispatchMessageW(ctypes.byref(msg))
            else:
                time.sleep(0.01)

    def geometry(child):
        assert child and user32.GetParent(child) == handle and user32.IsWindowVisible(child)
        rect = wintypes.RECT()
        assert user32.GetWindowRect(child, ctypes.byref(rect))
        return rect.right - rect.left, rect.bottom - rect.top

    try:
        frame(1, "mount", (0.2, 0.05, 1, 1))
        assert (Path(sandbox.name) / str(uid) / "native-incoming").is_dir()
        child = user32.FindWindowExW(handle, 0, None, None)
        assert geometry(child) == (1080, 817)
        # A revoked cloud session must not close local work or display a login dialog.
        assert embedded.deliver(uid, lease, None)
        frame(2, "hide")
        assert not user32.IsWindowVisible(child)
        frame(3, "place", (0.1, 0.1, 1, 1))
        assert geometry(child) == (1215, 774)
        frame(4, "close")
        assert not user32.IsWindow(child)
        check_cloud_messages(host, uid, archive)
        print(
            runtime.VERSION,
            "verified private archive, parent, visibility, cloud reset/rejection/expiry, resize and closure",
        )
    finally:
        try:
            frame(5, "close")
        finally:
            user32.DestroyWindow(handle)
            sandbox.cleanup()


if __name__ == "__main__":
    main()
