"""Workspace-local views of shared skill packages for scoped local backends."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from octop.infra.skills.skill_packages import read_skill_directory, validate_skill_slug
from octop.infra.utils.workspace_location import SYSTEM_FILES_DIRNAME


def _check_target(path: Path, workspace: Path) -> None:
    if not path.resolve().is_relative_to(workspace):
        raise PermissionError("skill package cache must remain inside the workspace")
    current = path
    while current != workspace:
        if current.is_symlink():
            raise PermissionError("skill package cache cannot contain symlinks")
        current = current.parent


def project_skill_package(source: Path, *, workspace: Path, package_id: str) -> Path:
    """Refresh only an app-owned cache; shared originals remain outside the backend.

    The runtime reads the resulting local root through its normal scoped backend.
    Rebuilding or hot-refreshing a package propagates changed and removed files.
    """
    package_id = validate_skill_slug(package_id)
    workspace = workspace.resolve()
    target = workspace / SYSTEM_FILES_DIRNAME / "skill-packages" / package_id / "skills"
    _check_target(target, workspace)
    files: dict[str, bytes] = {}
    if source.is_symlink():
        raise PermissionError("shared skill package root cannot be a symlink")
    if source.is_dir():
        for skill in source.iterdir():
            if skill.is_symlink():
                raise PermissionError("shared skills cannot be symlinks")
            if not skill.is_dir() or not (skill / "SKILL.md").is_file():
                continue
            slug = validate_skill_slug(skill.name)
            for relative, content in read_skill_directory(skill):
                if not relative.endswith("/"):
                    files[f"{slug}/{relative}"] = content
    target.mkdir(parents=True, exist_ok=True)
    for relative, content in files.items():
        destination = target / relative
        _check_target(destination, workspace)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.is_file() and destination.read_bytes() == content:
            continue
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as staging:
            temporary = Path(staging.name)
            staging.write(content)
        try:
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
    for existing in target.rglob("*"):
        _check_target(existing, workspace)
        if existing.is_file() and existing.relative_to(target).as_posix() not in files:
            existing.unlink()
    return target
