"""Create the portable ZIP when a system zip executable is unavailable."""

from __future__ import annotations

import argparse
import importlib.util
import io
import os
import zipfile
from pathlib import Path
from typing import NoReturn


def _filesystem_path(path: Path) -> Path:
    absolute = os.path.abspath(path)
    if os.name == "nt" and not absolute.startswith("\\\\?\\"):
        absolute = (
            "\\\\?\\UNC\\" + absolute[2:] if absolute.startswith("\\\\") else "\\\\?\\" + absolute
        )
    return Path(absolute)


def _walk_error(error: OSError) -> NoReturn:
    raise error


def write_feishu(archive: zipfile.ZipFile, packages: str, files: dict[str, bytes]) -> None:
    """Store the pure-Python SDK as a single site.addsitedir dependency.

    Only the import tree moves. Keep distribution metadata and licences in
    packages/. A new SDK shipping native code or data needs a packaging review.
    """
    if "lark_oapi/__init__.py" not in files:
        raise ValueError("Feishu SDK missing from customer package")
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as sdk:
        for name in sorted(files):
            if "/__pycache__/" in name and name.endswith(".pyc"):
                source = importlib.util.source_from_cache(name)
                if Path(source).as_posix() in files:
                    continue
            if not name.startswith("lark_oapi/") or not name.endswith(".py"):
                raise ValueError(f"Unexpected Feishu SDK file: {name}")
            sdk.writestr(name, files[name])
    archive.writestr(packages + "/kxcz-feishu.zip", data.getvalue(), zipfile.ZIP_STORED)
    archive.writestr(packages + "/kxcz-feishu.pth", b"kxcz-feishu.zip\n")


MODEL_SDKS = ("openai", "anthropic")
_MODEL_ARCHIVE = "kxcz-models.zip"


def write_model_sdks(archive: zipfile.ZipFile, packages: str, files: dict[str, bytes]) -> None:
    """Keep the two Python client libraries importable as one site dependency.

    Keep dist-info, notices and native libraries outside. Reject changes to
    the resource layout rather than silently breaking an SDK at startup.
    """
    for package in MODEL_SDKS:
        if f"{package}/__init__.py" not in files:
            raise ValueError(f"Missing model SDK: {package}")
    data = io.BytesIO()
    # Only the outer installer compresses these files. Importing individual
    # modules then requires neither inflating nor creating per-module caches.
    with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_STORED) as sdk:
        # zipimport requires explicit directory records for namespace
        # subpackages such as anthropic._decoders.
        directories: set[str] = set()
        for name, body in sorted(files.items()):
            if "/__pycache__/" in name and name.endswith(".pyc"):
                source = importlib.util.source_from_cache(name)
                if Path(source).as_posix() in files:
                    continue
            path = Path(name)
            if (
                path.parts[0] not in MODEL_SDKS
                or ".." in path.parts
                or "\\" in name
                or not (name.endswith((".py", ".md")) or path.name in {"py.typed", ".keep"})
            ):
                raise ValueError(f"Unexpected model SDK file: {name}")
            for parent in path.parents:
                folder = parent.as_posix()
                if folder != "." and folder not in directories:
                    sdk.writestr(f"{folder}/", b"")
                    directories.add(folder)
            sdk.writestr(name, body)
    archive.writestr(f"{packages}/{_MODEL_ARCHIVE}", data.getvalue(), zipfile.ZIP_DEFLATED)
    archive.writestr(f"{packages}/kxcz-models.pth", f"{_MODEL_ARCHIVE}\n".encode("ascii"))


def create_archive(
    output: Path, tree: Path, *, bundle_feishu: bool = False, bundle_models: bool = False
) -> None:
    root = _filesystem_path(tree)
    destination = _filesystem_path(output)
    if not root.is_dir():
        raise FileNotFoundError(root)
    if destination.is_relative_to(root):
        raise ValueError("portable archive output must be outside its input tree")
    modules: dict[str, bytes] = {}
    models: dict[str, bytes] = {}
    packages = root / "packages"
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        # shutil.make_archive uses ordinary Windows paths and can silently omit
        # files whose full name reaches MAX_PATH. Extend syscall paths only;
        # archive members must retain normal relative names on every platform.
        for directory, _, names in os.walk(root, onerror=_walk_error):
            folder = Path(directory)
            if bundle_models and any(folder.is_relative_to(packages / sdk) for sdk in MODEL_SDKS):
                for name in names:
                    path = folder / name
                    models[path.relative_to(packages).as_posix()] = path.read_bytes()
                continue
            if bundle_feishu and folder.is_relative_to(packages / "lark_oapi"):
                for name in names:
                    path = folder / name
                    modules[path.relative_to(packages).as_posix()] = path.read_bytes()
                continue
            archive.write(folder, folder.relative_to(root.parent).as_posix())
            for name in names:
                path = folder / name
                if (
                    bundle_feishu
                    and folder == packages
                    and name in {"kxcz-feishu.pth", "kxcz-feishu.zip"}
                ):
                    raise ValueError(f"Reserved SDK file already exists: {name}")
                if (
                    bundle_models
                    and folder == packages
                    and name in {"kxcz-models.pth", _MODEL_ARCHIVE}
                ):
                    raise ValueError(f"Reserved SDK file already exists: {name}")
                archive.write(path, path.relative_to(root.parent).as_posix())
        if bundle_models:
            write_model_sdks(archive, f"{root.name}/packages", models)
        if bundle_feishu:
            write_feishu(archive, f"{root.name}/packages", modules)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("tree", type=Path)
    parser.add_argument("--bundle-feishu", action="store_true")
    parser.add_argument("--bundle-models", action="store_true")
    args = parser.parse_args()
    create_archive(
        args.output, args.tree, bundle_feishu=args.bundle_feishu, bundle_models=args.bundle_models
    )
