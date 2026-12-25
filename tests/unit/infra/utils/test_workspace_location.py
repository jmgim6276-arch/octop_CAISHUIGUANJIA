import sys
from pathlib import Path

import pytest

from octop.infra.agents.workspace.dir import seed_workspace_dir_on_create
from octop.infra.utils import workspace_location as location
from octop.infra.utils.paths import PathLayout


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Downloads folder")
def test_missing_windows_downloads_is_resolved_without_creating_it(tmp_path, monkeypatch):
    import ctypes
    from types import SimpleNamespace
    from unittest.mock import Mock

    downloads = tmp_path / "redirected" / "Downloads"
    buffer = ctypes.create_unicode_buffer(str(downloads))

    def resolve(folder, flags, token, output):
        if not flags & 0x4000:
            return -2147024894
        ctypes.cast(output, ctypes.POINTER(ctypes.c_wchar_p))[0] = ctypes.cast(
            buffer, ctypes.c_wchar_p
        )
        return 0

    ole = SimpleNamespace(
        CoInitializeEx=Mock(return_value=0), CoUninitialize=Mock(), CoTaskMemFree=Mock()
    )
    shell = SimpleNamespace(SHGetKnownFolderPath=Mock(side_effect=resolve))
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(shell32=shell, ole32=ole))
    assert location.user_downloads_directory() == downloads
    assert not downloads.exists()
    ole.CoTaskMemFree.assert_called_once()
    ole.CoUninitialize.assert_called_once()


def test_default_uses_real_downloads_even_with_isolated_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OCTOP_WORKSPACES_DIR")
    redirected = tmp_path / "redirected-downloads"
    monkeypatch.setattr(location, "user_downloads_directory", lambda: redirected)
    assert location.managed_workspaces_directory() == redirected / ".kxcz"


@pytest.mark.parametrize("kind", ["local_shell", "filesystem"])
def test_automatic_workspaces_are_created_separately(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    base = tmp_path / "Downloads" / ".kxcz"
    monkeypatch.setenv("OCTOP_WORKSPACES_DIR", str(base))
    for agent_id in ("FIRST", "SECOND"):
        config = {"backend": {"type": kind, "virtual_mode": True}}
        location.prepare_managed_workspace(config, agent_id=agent_id)
        if agent_id == "FIRST":
            assert not base.exists()
        host = seed_workspace_dir_on_create(
            config, paths=PathLayout(tmp_path / "app-data"), agent_id=agent_id
        )
        assert host == base / agent_id
        assert config["workspace_dir"] == str(host)
        assert config["backend"]["root_dir"] == str(host)
        (host / "user-file.txt").write_text(agent_id)
    assert (base / "FIRST/user-file.txt").read_text() == "FIRST"
    assert (base / "SECOND/user-file.txt").read_text() == "SECOND"


@pytest.mark.parametrize(
    "config",
    [
        {"workspace_dir": "existing-workspace"},
        {"backend": {"type": "local_shell", "root_dir": "existing-project"}},
        {"backend": {"type": "named", "name": "company-cloud"}},
        {"backend": {"type": "composite", "default": {"type": "filesystem"}}},
    ],
)
def test_explicit_and_remote_paths_are_preserved(config: dict) -> None:
    import copy

    before = copy.deepcopy(config)
    location.prepare_managed_workspace(config, agent_id="NEW")
    assert config == before


def test_fresh_company_registration_uses_a_separate_downloads_folder(tmp_path, monkeypatch):
    monkeypatch.delenv("OCTOP_WORKSPACES_DIR", raising=False)
    monkeypatch.setattr(location, "user_downloads_directory", lambda: tmp_path)
    monkeypatch.setenv("OCTOP_COMPANY_PROFILE", "v2")
    legacy = tmp_path / ".kxcz"
    legacy.mkdir()
    (legacy / "original.txt").write_text("old")
    assert location.managed_workspaces_directory() == (legacy / "customer-client-v2").resolve()
    assert (legacy / "original.txt").read_text() == "old"
    monkeypatch.delenv("OCTOP_COMPANY_PROFILE")
    assert location.managed_workspaces_directory() == legacy.resolve()
