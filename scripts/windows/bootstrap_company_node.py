"""Install company skill Node dependencies into this checkout's isolated runtime."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    npm = shutil.which("npm.cmd")
    if npm is None:
        raise RuntimeError("Node.js and npm.cmd are required for the company skill runtime")
    destination = ROOT / ".tools/company-node"
    destination.mkdir(parents=True, exist_ok=True)
    for name in ("package.json", "package-lock.json"):
        shutil.copyfile(ROOT / "company-content/node-runtime" / name, destination / name)
    subprocess.run(
        # The pinned better-sqlite3 13 bundle includes platform prebuilds.
        # Avoid npm's implicit node-gyp rebuild on Windows machines without MSVC.
        [npm, "ci", "--prefix", str(destination), "--ignore-scripts", "--no-audit", "--no-fund"],
        check=True,
        timeout=300,
    )
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("Node.js is required to verify company skill dependencies")
    subprocess.run(
        [
            node,
            "-e",
            "const D=require('better-sqlite3');const db=new D(':memory:');if(db.prepare('select 1 as n').get().n!==1)process.exit(1);db.close();require('exceljs');require('playwright-core');console.log('Company Node dependencies verified');",
        ],
        cwd=destination,
        check=True,
        timeout=30,
    )


if __name__ == "__main__":
    main()
