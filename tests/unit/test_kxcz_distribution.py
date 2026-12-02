from pathlib import Path

from octop.config import DatabaseConfig
from octop.infra.agents.experts.avatar import AVATAR_DIR
from octop.infra.agents.experts.catalog import WORKSPACE_MANIFEST_PATH
from octop.infra.agents.teams.service import TEAM_MANIFEST_WORKSPACE
from octop.infra.agents.workspace.dir import (
    DEFAULT_SYSTEM_FILES_PATH,
    agent_auth_dir,
    harness_workspace_path,
    resolve_workspace_host_path,
    skills_discovery_roots,
)
from octop.infra.utils.paths import PathLayout


def test_fresh_install_uses_company_paths(monkeypatch) -> None:
    monkeypatch.delenv("OCTOP_HOME", raising=False)
    paths = PathLayout.from_env()
    assert paths.root == Path.home() / ".kxcz"
    assert paths.db.name == "kxcz.db"
    assert paths.log.name == "kxcz.log"
    assert DatabaseConfig().sqlite_path == "kxcz.db"
    assert DEFAULT_SYSTEM_FILES_PATH == ".kxcz"
    assert AVATAR_DIR == ".kxcz"
    assert WORKSPACE_MANIFEST_PATH == ".kxcz/manifest.json"
    assert TEAM_MANIFEST_WORKSPACE == ".kxcz/manifest.json"


def test_customer_distribution_paths_do_not_use_old_directory() -> None:
    root = Path(__file__).resolve().parents[2]
    for relative in (
        "scripts/install.ps1",
        "scripts/install.bat",
        "scripts/install.sh",
        "desktop/src/settings.go",
        "dashboard/src/pages/Login/ForgotPasswordModal.tsx",
        "dashboard/src/locales/zh.json",
        "dashboard/src/locales/en.json",
    ):
        text = (root / relative).read_text(encoding="utf-8")
        assert ".octop" not in text, relative
    assert 'APP_NAME: "KXCZ"' in (root / "desktop/src/Taskfile.yml").read_text()


def test_existing_paths_remain_readable(tmp_path: Path) -> None:
    cfg = {"backend": {"type": "local_shell", "root_dir": str(tmp_path)}}
    old = "/.octop/workspaces/OLD"
    assert resolve_workspace_host_path(old, cfg) == tmp_path / ".octop/workspaces/OLD"
    assert harness_workspace_path("/.kxcz/workspaces/NEW", cfg) == (
        tmp_path / ".kxcz/workspaces/NEW"
    )
    assert tmp_path / ".octop/skills" in skills_discovery_roots(tmp_path)
    tokens = tmp_path / ".octop-auth"
    tokens.mkdir()
    (tokens / "token").write_text("test-token")
    assert agent_auth_dir(tmp_path, {}) == tokens
    (tmp_path / "octop.db").touch()
    assert PathLayout(tmp_path).db == tmp_path / "octop.db"


async def test_old_expert_manifest_is_readable() -> None:
    from octop.infra.agents.experts.catalog import read_workspace_manifest_text

    class OldWorkspace:
        async def aread_text(self, path):
            return '{"name":"previous"}' if path == ".octop/manifest.json" else None

    assert await read_workspace_manifest_text(OldWorkspace()) == '{"name":"previous"}'


def test_browser_state_uses_new_names(tmp_path: Path, monkeypatch) -> None:
    from octop_browser import profile as browser_profile

    from octop.infra.utils.browser_media import configure_browser_profiles_dir

    # Restore library singleton/constant changes after this test.
    for name in (
        "_TARGET_STATE_FILE",
        "_PROFILE_PORTS_FILE",
        "_LEGACY_TARGET_STATE_FILE",
        "_LEGACY_PROFILE_PORTS_FILE",
    ):
        monkeypatch.setattr(browser_profile, name, getattr(browser_profile, name))
    monkeypatch.setattr(browser_profile._settings, "profiles_dir", tmp_path)
    configure_browser_profiles_dir(tmp_path)
    manager = browser_profile.ProfileManager(base_dir=tmp_path)
    profile = manager.get_or_create("user-1")
    profile.save_target("test-target")
    assert (tmp_path / ".kxcz-browser-profiles.json").is_file()
    assert (profile.data_dir / ".kxcz-browser-target.json").is_file()
    assert profile.load_target() == "test-target"
    assert not [p for p in tmp_path.rglob("*") if p.name.startswith(".octop")]
