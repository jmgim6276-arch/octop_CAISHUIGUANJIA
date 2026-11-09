"""Pinned distribution keys and actual installed skill runtime capabilities."""

import base64
import os
import shutil
import subprocess
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .catalog import ContentError, parse_json
from .release import key_id


def trusted_keys(path: Path) -> dict[str, Ed25519PublicKey]:
    document = parse_json(path.read_bytes())
    if not isinstance(document, dict) or document.get("format") != 1:
        raise ContentError("invalid content trust file")
    keys = document.get("keys")
    if not isinstance(keys, dict) or not keys or len(keys) > 16:
        raise ContentError("invalid content trust keys")
    result = {}
    for identifier, encoded in keys.items():
        try:
            key = Ed25519PublicKey.from_public_bytes(base64.b64decode(encoded, validate=True))
        except (ValueError, TypeError) as exc:
            raise ContentError("invalid content public key") from exc
        if identifier != key_id(key):
            raise ContentError("content key identity mismatch")
        result[identifier] = key
    return result


def _available(command: list[str], *, cwd: Path | None = None) -> bool:
    try:
        return (
            subprocess.run(
                command,
                cwd=cwd,
                capture_output=True,
                timeout=30,
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            ).returncode
            == 0
        )
    except (OSError, subprocess.TimeoutExpired):
        return False


def capabilities() -> set[str]:
    result = {"company-content-v1"}
    if _available(
        [
            sys.executable,
            "-I",
            "-c",
            "import pandas,akshare,pdfplumber,fitz,json_repair,PyPDF2,bs4,markdownify,kuzu,jieba",
        ]
    ):
        result.add("company-skills-python")
    node = shutil.which("node")
    root = os.environ.get("KXCZ_NODE_RUNTIME")
    if (
        node
        and root
        and Path(root).is_dir()
        and _available(
            [
                node,
                "-e",
                "const D=require('better-sqlite3');const db=new D(':memory:');"
                "if(db.prepare('select 1 as n').get().n!==1)process.exit(1);"
                "db.close();require('exceljs');require('playwright-core');",
            ],
            cwd=Path(root),
        )
    ):
        result.add("company-skills-node")
    return result
