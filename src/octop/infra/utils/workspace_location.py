"""Host location for newly created, automatically managed expert workspaces."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

SYSTEM_FILES_DIRNAME = ".kxcz"


def user_downloads_directory() -> Path:
    """Honor Windows' Downloads known folder, including redirected locations."""
    if os.name == "nt":
        import ctypes
        import uuid

        folder_id = (ctypes.c_ubyte * 16).from_buffer_copy(
            uuid.UUID("374de290-123f-4565-9164-39c4925e467b").bytes_le
        )
        value = ctypes.c_wchar_p()
        windows_apis = getattr(ctypes, "windll", None)
        if windows_apis is None:
            raise OSError("Windows ctypes API loader is unavailable")
        shell = windows_apis.shell32
        ole = windows_apis.ole32
        ole.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        ole.CoInitializeEx.restype = ctypes.c_long
        initialized = ole.CoInitializeEx(None, 2)
        if initialized not in (0, 1, -2147417850):  # RPC_E_CHANGED_MODE: already initialized.
            raise OSError(initialized, "Cannot initialize Windows known folders")
        shell.SHGetKnownFolderPath.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_wchar_p),
        ]
        shell.SHGetKnownFolderPath.restype = ctypes.c_long
        try:
            # A fresh profile may have no Downloads directory yet. Resolve its
            # configured location and leave creation to the workspace policy.
            kf_flag_dont_verify = 0x00004000
            result = shell.SHGetKnownFolderPath(
                ctypes.byref(folder_id), kf_flag_dont_verify, None, ctypes.byref(value)
            )
            if result != 0 or not value.value:
                raise OSError(result, "Cannot resolve the Windows Downloads folder")
            return Path(value.value)
        finally:
            ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
            ole.CoTaskMemFree.restype = None
            ole.CoTaskMemFree(value)
            if initialized in (0, 1):
                ole.CoUninitialize()
    return Path.home() / "Downloads"


def managed_workspaces_directory() -> Path:
    """The override also keeps tests and hosted deployments away from host Downloads."""
    override = os.environ.get("OCTOP_WORKSPACES_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    base = user_downloads_directory() / SYSTEM_FILES_DIRNAME
    if os.environ.get("OCTOP_COMPANY_PROFILE") == "v2":
        base = base / "customer-client-v2"
    return base.resolve()


def prepare_managed_workspace(config: dict[str, Any], *, agent_id: str) -> None:
    """Choose a per-expert directory only when no explicit local path was supplied.

    This performs no writes; policy checks run before the existing create-time mkdir.
    Remote backends and explicitly assigned workspace/root paths keep their layout.
    """
    if str(config.get("workspace_dir") or "").strip():
        return
    backend = config.get("backend")
    if backend is not None:
        if not isinstance(backend, dict):
            return
        if backend.get("type") not in {"local_shell", "filesystem"}:
            return
        if str(backend.get("root_dir") or "").strip():
            return
    workspace = managed_workspaces_directory() / agent_id
    config["workspace_dir"] = str(workspace)
    config["backend"] = {
        **(backend or {"type": "local_shell"}),
        "root_dir": str(workspace),
        "virtual_mode": True,
    }
