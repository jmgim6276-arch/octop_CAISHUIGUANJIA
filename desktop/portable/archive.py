"""Create the portable ZIP when a system zip executable is unavailable."""

from __future__ import annotations

import argparse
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


def create_archive(output: Path, tree: Path) -> None:
    root = _filesystem_path(tree)
    destination = _filesystem_path(output)
    if not root.is_dir():
        raise FileNotFoundError(root)
    if destination.is_relative_to(root):
        raise ValueError("portable archive output must be outside its input tree")
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        # shutil.make_archive uses ordinary Windows paths and can silently omit
        # files whose full name reaches MAX_PATH. Extend syscall paths only;
        # archive members must retain normal relative names on every platform.
        for directory, _, names in os.walk(root, onerror=_walk_error):
            folder = Path(directory)
            archive.write(folder, folder.relative_to(root.parent).as_posix())
            for name in names:
                path = folder / name
                archive.write(path, path.relative_to(root.parent).as_posix())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("tree", type=Path)
    args = parser.parse_args()
    create_archive(args.output, args.tree)
