from pathlib import Path

import pytest

from octop.infra.agents.workspace.dir import seed_workspace_dir_on_create
from octop.infra.utils import workspace_location as location
from octop.infra.utils.paths import PathLayout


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
