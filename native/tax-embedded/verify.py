"""Exercise the installed Qt bundle under an off-screen Windows parent. No real account required."""

import ctypes
import os
import sys
import time
from ctypes import wintypes
from uuid import uuid4

from octop.infra.taxdesk import embedded, runtime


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

    def frame(seq, operation, bounds=None):
        request = embedded.Frame(lease=lease, sequence=seq, op=operation, bounds=bounds)
        embedded.update(host, 9223372036854775806, "Demo", request)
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
        child = user32.FindWindowExW(handle, 0, None, None)
        assert geometry(child) == (1080, 817)
        frame(2, "hide")
        assert not user32.IsWindowVisible(child)
        frame(3, "place", (0.1, 0.1, 1, 1))
        assert geometry(child) == (1215, 774)
        frame(4, "close")
        assert not user32.IsWindow(child)
        print(runtime.VERSION, "verified parent, visibility, resize and closure")
    finally:
        try:
            frame(5, "close")
        finally:
            user32.DestroyWindow(handle)


if __name__ == "__main__":
    main()
