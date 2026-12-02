"""Convert copied OLE workpapers; retain originals and never modify source templates."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


def convert_legacy_templates(output_directory):
    workspace = Path.cwd().resolve()
    output = Path(output_directory).resolve()
    if not output.is_relative_to(workspace):
        raise ValueError("底稿输出路径必须在当前工作区内")
    files = sorted(p for p in output.rglob("*") if p.suffix.lower() in {".dox", ".xlx"})
    report = {"legacy_total": len(files), "converted": [], "pending": []}
    engine = os.environ.get("KXCZ_SOFFICE") or shutil.which("soffice")
    if not files:
        return report
    if not engine or not Path(engine).is_file():
        report["pending"] = [p.relative_to(output).as_posix() for p in files]
        report["limitation"] = "未配置LibreOffice，旧格式仍需转换；未验证自动填充"
        return report
    console = Path(engine).with_suffix(".com")
    if os.name == "nt" and console.is_file():
        engine = str(console)
    destination_id = hashlib.sha256(str(output).encode()).hexdigest()[:12]
    backups = workspace / ".kxcz" / "legacy-originals" / destination_id
    # Short profile/input paths avoid Windows' legacy path limit.
    with tempfile.TemporaryDirectory(prefix="kxcz-legacy-") as scratch:
        temp = Path(scratch)
        mapped = {}
        for index, original in enumerate(files):
            extension = ".doc" if original.suffix.lower() == ".dox" else ".xls"
            short = temp / f"input-{index}{extension}"
            shutil.copyfile(original, short)
            mapped[short] = original
        converted = temp / "converted"
        converted.mkdir()
        for extension, target_extension in ((".doc", "docx"), (".xls", "xlsx")):
            group = [str(p) for p in mapped if p.suffix == extension]
            if not group:
                continue
            result = subprocess.run([engine, "--headless", "--norestore", f"-env:UserInstallation={(temp/'profile').as_uri()}", "--convert-to", target_extension, "--outdir", str(converted), *group], capture_output=True, text=True, timeout=180, check=False, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            if result.returncode:
                report["pending"].extend(mapped[Path(p)].relative_to(output).as_posix() for p in group)
                continue
            for name in group:
                short = Path(name)
                original = mapped[short]
                rendered = converted / (short.stem + "." + target_extension)
                if not rendered.is_file():
                    report["pending"].append(original.relative_to(output).as_posix())
                    continue
                if target_extension == "xlsx":
                    from openpyxl import load_workbook
                    book = load_workbook(rendered, read_only=True)
                    book.close()
                else:
                    from docx import Document
                    Document(rendered)
                target = original.with_suffix("." + target_extension)
                if target.exists():
                    raise FileExistsError(f"转换目标已存在，保留原文件：{target}")
                backup = backups / original.relative_to(output)
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(original, backup)
                shutil.copyfile(rendered, target)
                if not original.resolve().is_relative_to(output):
                    raise ValueError("原文件路径越界，未移除")
                original.unlink()
                report["converted"].append({"original": original.relative_to(output).as_posix(), "file": target.relative_to(output).as_posix(), "backup": backup.relative_to(workspace).as_posix()})
    (output / "legacy-conversion.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report
