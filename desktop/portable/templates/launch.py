"""Green portable entry: wire packages/ onto sys.path then run ``octop``.

Using plain ``PYTHONPATH=packages`` skips ``.pth`` processing (pywin32 etc.).
``site.addsitedir`` loads those hooks. On Windows we also expose
``pywin32_system32`` DLLs so ``import pywintypes`` works.
"""

from __future__ import annotations

import contextlib
import os
import runpy
import site
import sys
from pathlib import Path


def _bootstrap() -> Path:
    root = Path(__file__).resolve().parent
    # The bundled interpreter is launched by absolute path, so its bin dir is
    # rarely on PATH. Prepend it so inherited envs (agent shells, subprocesses)
    # resolve ``python3`` to the same interpreter Octop runs with.
    interpreter_dir = os.path.dirname(sys.executable)
    if interpreter_dir:
        _path = os.environ.get("PATH", "")
        if interpreter_dir not in _path.split(os.pathsep):
            os.environ["PATH"] = (
                f"{interpreter_dir}{os.pathsep}{_path}" if _path else interpreter_dir
            )
    packages = root / "packages"
    if not packages.is_dir():
        sys.stderr.write(f"launch.py: packages/ missing next to {root}\n")
        raise SystemExit(1)

    # Process .pth files (required for pywin32 layout).
    site.addsitedir(str(packages))

    company_node = root / "company-node"
    node_bin = root / "node"
    if company_node.is_dir() and node_bin.is_dir():
        os.environ["KXCZ_NODE_RUNTIME"] = str(company_node)
        os.environ["PATH"] = str(node_bin) + os.pathsep + os.environ.get("PATH", "")

    if sys.platform == "win32":
        dll_dir = packages / "pywin32_system32"
        if dll_dir.is_dir():
            dll_s = str(dll_dir)
            path = os.environ.get("PATH", "")
            if dll_s.lower() not in path.lower():
                os.environ["PATH"] = dll_s + os.pathsep + path
            # Python 3.8+: prefer explicit DLL search path.
            add_dll = getattr(os, "add_dll_directory", None)
            if add_dll is not None:
                with contextlib.suppress(OSError):
                    add_dll(dll_s)
    return root


def main() -> None:
    root = _bootstrap()
    if len(sys.argv) in {2, 3} and sys.argv[1] == "prepare-company-content":
        from octop.infra.content.preinstall import prepare_public_content

        prepare_public_content(root, Path(sys.argv[2]) if len(sys.argv) == 3 else None)
        return
    if len(sys.argv) == 3 and sys.argv[1] == "validate-installation":
        from octop.infra.content.preinstall import validate_database_copy

        validate_database_copy(Path(sys.argv[2]) if sys.argv[2] else None)
        return
    bundle = root / "company-content"
    if len(sys.argv) > 1 and sys.argv[1] == "run" and bundle.is_dir():
        from octop.infra.content.bundle import prepare_client_profile
        from octop.infra.utils.paths import PathLayout

        prepare_client_profile(bundle, PathLayout.from_env().root)
    # ``python launch.py …`` → same as ``python -m octop …``
    sys.argv = [sys.argv[0], *sys.argv[1:]]
    runpy.run_module("octop", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
