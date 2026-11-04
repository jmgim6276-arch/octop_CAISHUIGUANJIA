"""Development profile isolation must preserve the real redirected Downloads root."""

from __future__ import annotations

import os
import runpy
from pathlib import Path

import pytest

from octop.infra.utils import workspace_location


def test_isolated_profile_preserves_real_downloads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = Path(__file__).resolve().parents[2] / "scripts/windows/dev.py"
    scope = runpy.run_path(str(script), run_name="dev_environment_test")
    environment = scope["environment"]
    monkeypatch.setitem(environment.__globals__, "ROOT", tmp_path)
    monkeypatch.setitem(environment.__globals__, "STATE", tmp_path / ".dev-state")
    real_profile = str(tmp_path / "real-profile")
    redirected_downloads = tmp_path / "redirected-downloads"
    monkeypatch.setenv("USERPROFILE", real_profile)

    def real_downloads() -> Path:
        assert os.environ["USERPROFILE"] == real_profile
        return redirected_downloads

    monkeypatch.setattr(workspace_location, "user_downloads_directory", real_downloads)
    child = environment()

    assert Path(child["OCTOP_WORKSPACES_DIR"]) == redirected_downloads / ".kxcz"
    assert Path(child["USERPROFILE"]) == tmp_path / ".dev-home"
    assert Path(child["OCTOP_HOME"]) == tmp_path / ".dev-data"
    assert os.environ["USERPROFILE"] == real_profile


def test_python3_alias_uses_isolated_interpreter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = Path(__file__).resolve().parents[2] / "scripts/windows/dev.py"
    scope = runpy.run_path(str(script), run_name="dev_python_alias_test")
    environment = scope["environment"]
    interpreter = tmp_path / "venv with spaces/python.exe"
    interpreter.parent.mkdir()
    interpreter.write_bytes(b"test interpreter")
    monkeypatch.setitem(environment.__globals__, "ROOT", tmp_path)
    monkeypatch.setitem(environment.__globals__, "STATE", tmp_path / ".dev-state")
    monkeypatch.setitem(environment.__globals__, "PYTHON", interpreter)
    monkeypatch.setattr(
        workspace_location, "user_downloads_directory", lambda: tmp_path / "Downloads"
    )
    parent_path = os.environ["PATH"]

    child = environment()

    alias = tmp_path / ".tools/bin/python3.cmd"
    assert alias.read_text(encoding="utf-8") == (
        f'@echo off\nchcp 65001 >nul\n"{interpreter}" %*\n'
    )
    assert (
        child["PATH"].split(os.pathsep).index(str(alias.parent))
        < len(child["PATH"].split(os.pathsep)) - 1
    )
    assert os.environ["PATH"] == parent_path
