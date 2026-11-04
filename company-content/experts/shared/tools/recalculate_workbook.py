"""Recalculate a workspace workbook with a local LibreOffice installation."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def formula_count(path: Path) -> int:
    with ZipFile(path) as archive:
        if archive.testzip() is not None:
            raise ValueError("Workbook ZIP validation failed")
        return sum(
            len(ET.fromstring(archive.read(name)).findall(".//s:f", NS))
            for name in archive.namelist()
            if name.startswith("xl/worksheets/") and name.endswith(".xml")
        )


def validate_results(path: Path) -> None:
    """Reject calculation errors and unpopulated formula results before replacement."""
    problems = []
    with ZipFile(path) as archive:
        for name in archive.namelist():
            if not (name.startswith("xl/worksheets/") and name.endswith(".xml")):
                continue
            for cell in ET.fromstring(archive.read(name)).findall(".//s:c", NS):
                formula = cell.find("s:f", NS)
                value = cell.find("s:v", NS)
                if cell.get("t") == "e":
                    problems.append(f"{name}:{cell.get('r')}={cell.findtext('s:v', namespaces=NS)}")
                elif (
                    formula is not None
                    and cell.get("t") != "str"
                    and (value is None or value.text is None)
                ):
                    problems.append(f"{name}:{cell.get('r')} has no cached formula result")
    if problems:
        raise ValueError(
            "Workbook result validation failed; original retained: " + "; ".join(problems[:12])
        )


def recalculate(relative: str, *, workspace: Path | None = None) -> dict[str, object]:
    root = (workspace or Path.cwd()).resolve()
    target = (root / relative).resolve()
    if not target.is_relative_to(root) or target.suffix.lower() != ".xlsx":
        raise ValueError("Choose an .xlsx file inside the current workspace")
    if not target.is_file():
        raise FileNotFoundError("Workbook does not exist in this workspace")
    engine = (
        os.environ.get("KXCZ_SOFFICE") or shutil.which("soffice.exe") or shutil.which("soffice")
    )
    if not engine or not Path(engine).is_file():
        raise RuntimeError("No local recalculation engine is configured (KXCZ_SOFFICE)")
    console_engine = Path(engine).with_suffix(".com")
    if os.name == "nt" and console_engine.is_file():
        engine = str(console_engine)
    before = formula_count(target)
    scratch = root / ".kxcz" / "delivery-tmp"
    if not scratch.resolve().is_relative_to(root):
        raise ValueError("Temporary delivery directory must remain inside the workspace")
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        dir=scratch, prefix="recalculate-", ignore_cleanup_errors=True
    ) as temporary:
        directory = Path(temporary).resolve()
        if not directory.is_relative_to(root):
            raise ValueError("Temporary delivery directory escaped the workspace")
        output = directory / "output"
        output.mkdir()
        # LibreOffice adds long registry paths below its profile. A deeply nested
        # workspace can exceed Windows path limits even for a short input name.
        profile_root = Path(tempfile.gettempdir()).resolve()
        with tempfile.TemporaryDirectory(
            prefix="kxcz-lo-", ignore_cleanup_errors=True
        ) as user_profile:
            profile = Path(user_profile).resolve()
            if not profile.is_relative_to(profile_root):
                raise ValueError("Renderer profile must remain inside the user temp directory")
            result = subprocess.run(
                [
                    engine,
                    "--headless",
                    "--norestore",
                    f"-env:UserInstallation={profile.as_uri()}",
                    "--convert-to",
                    "xlsx",
                    "--outdir",
                    str(output),
                    str(target),
                ],
                capture_output=True,
                text=True,
                timeout=120,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                check=False,
            )
        rendered = output / target.name
        if result.returncode != 0 or not rendered.is_file():
            detail = (result.stderr or result.stdout).strip()[-400:]
            raise RuntimeError(
                f"Workbook recalculation failed (exit {result.returncode}): {detail}"
            )
        after = formula_count(rendered)
        if after != before:
            raise ValueError("Formula count changed during recalculation; original retained")
        validate_results(rendered)
        backup_root = root / ".kxcz" / "delivery-backups"
        if not backup_root.resolve().is_relative_to(root):
            raise ValueError("Backup directory must remain inside the workspace")
        backup_root.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()[:16]
        backup = backup_root / f"{target.stem}-{digest}.xlsx"
        if not backup.resolve().is_relative_to(root):
            raise ValueError("Backup file must remain inside the workspace")
        if not backup.exists():
            shutil.copyfile(target, backup)
        os.replace(rendered, target)
    return {
        "file": target.relative_to(root).as_posix(),
        "formulas_retained": after,
        "recalculated": True,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbook", help="Workspace-relative .xlsx path")
    arguments = parser.parse_args()
    try:
        print(json.dumps(recalculate(arguments.workbook), ensure_ascii=False))
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({"recalculated": False, "error": str(exc)}, ensure_ascii=False))
        raise SystemExit(1) from None
