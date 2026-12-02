"""Let bundled Python child processes import the same relocatable packages as the app."""

from __future__ import annotations

import importlib.machinery
import os
import site
import sys
from pathlib import Path

_dll_handle = None

for _parent in list(Path(__file__).resolve().parents)[:5]:
    _packages = _parent / "packages"
    if not (_parent / "launch.py").is_file() or not _packages.is_dir():
        continue
    site.addsitedir(str(_packages))
    if sys.platform == "win32":

        class _BundledLongPathFinder:
            """Retry missing bundled modules with long paths, after normal importers.

            Keep ordinary module paths unchanged: some native loaders construct
            paths containing '..', which Windows extended paths do not normalize.
            """

            def __init__(self, root):
                self.root = root

            def find_spec(self, fullname, path=None, target=None):
                extended = []
                for candidate in path if path is not None else sys.path:
                    normal = os.path.abspath(candidate)
                    if normal.startswith("\\\\?\\") or not Path(normal).is_relative_to(self.root):
                        continue
                    extended.append(
                        "\\\\?\\UNC\\" + normal[2:]
                        if normal.startswith("\\\\")
                        else "\\\\?\\" + normal
                    )
                if not extended:
                    return None
                return importlib.machinery.PathFinder.find_spec(fullname, extended, target)

        sys.meta_path.append(_BundledLongPathFinder(_packages))
        _dll_dir = _packages / "pywin32_system32"
        if _dll_dir.is_dir():
            _dll_handle = os.add_dll_directory(str(_dll_dir))
    break
