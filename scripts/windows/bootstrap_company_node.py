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
        [npm, "ci", "--prefix", str(destination), "--no-audit", "--no-fund"],
        check=True,
        timeout=300,
    )


if __name__ == "__main__":
    main()
