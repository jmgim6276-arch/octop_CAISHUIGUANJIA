"""tests/unit/test_paths.py"""

from __future__ import annotations

from pathlib import Path

from octop.infra.utils.paths import PathLayout


def test_root_paths(tmp_path: Path):
    p = PathLayout(tmp_path / ".kxcz")
    assert p.root == tmp_path / ".kxcz"
    assert p.db == tmp_path / ".kxcz" / "kxcz.db"
    assert p.logs_dir == tmp_path / ".kxcz" / "logs"
    assert p.log == tmp_path / ".kxcz" / "logs" / "kxcz.log"
    assert p.config == tmp_path / ".kxcz" / "config.json"


def test_log_dir_creation(tmp_path: Path):
    p = PathLayout(tmp_path / ".kxcz")
    assert not (tmp_path / ".kxcz" / "logs").exists()
    assert p.ensure_log() == tmp_path / ".kxcz" / "logs" / "kxcz.log"
    assert (tmp_path / ".kxcz" / "logs").is_dir()
    assert p.log == tmp_path / ".kxcz" / "logs" / "kxcz.log"


def test_user_dir_uses_username(tmp_path: Path):
    p = PathLayout(tmp_path / ".kxcz")
    assert p.user_dir("alice") == tmp_path / ".kxcz" / "users" / "alice"


def test_agent_workspace(tmp_path: Path):
    p = PathLayout(tmp_path / ".kxcz")
    ws = p.agent_workspace("agent01")
    assert ws == tmp_path / ".kxcz" / "agents" / "agent01"


def test_ensure_root_creates_dir(tmp_path: Path):
    p = PathLayout(tmp_path / ".kxcz")
    p.ensure_root()
    assert (tmp_path / ".kxcz").is_dir()


def test_ensure_agent_workspace(tmp_path: Path):
    p = PathLayout(tmp_path / ".kxcz")
    # New global path
    out = p.ensure_agent_workspace("a1")
    assert out.is_dir()
    assert out == tmp_path / ".kxcz" / "agents" / "a1"


def test_backups_dir(tmp_path: Path) -> None:
    p = PathLayout(tmp_path / ".kxcz")
    assert p.backups_dir == tmp_path / ".kxcz" / "backups"
    assert p.ensure_backups_dir().is_dir()


def test_knowledge_dir(tmp_path: Path) -> None:
    p = PathLayout(tmp_path / ".kxcz")
    assert p.knowledge_dir == tmp_path / ".kxcz" / "knowledge"


def test_path_layout_from_env_defaults_to_dot_octop(monkeypatch) -> None:
    monkeypatch.delenv("OCTOP_HOME", raising=False)
    assert PathLayout.from_env().root == Path.home() / ".kxcz"


def test_path_layout_from_env_honors_octop_home(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("OCTOP_HOME", str(tmp_path))
    assert PathLayout.from_env().root == tmp_path
