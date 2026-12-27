"""Pinned distribution keys and actual installed skill runtime capabilities."""

import base64
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .catalog import OPPORTUNITY_PUBLIC, ContentError, parse_json
from .release import key_id
from .storage import atomic_json

_BUILTIN_CAPABILITIES = frozenset(
    {"company-content-v1", "taxdesk-v1", "opportunity-expert-v1", OPPORTUNITY_PUBLIC}
)


def runtime_fingerprint(runtime: Path) -> str:
    python = Path(sys.executable)
    info = python.stat()
    # A same-version client can gain built-in tools without changing launch.py or Python.
    parts = [
        str(python.resolve()),
        str(info.st_size),
        str(info.st_mtime_ns),
        *sorted(_BUILTIN_CAPABILITIES),
    ]
    for name in ("VERSION.txt", "launch.py"):
        path = runtime / name
        if not path.is_file():
            return ""
        parts.append(hashlib.sha256(path.read_bytes()).hexdigest())
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def bundle_capabilities(bundle: Path, probe: Callable[[], set[str]]) -> set[str]:
    """Reuse actual installer probes only for that same immutable runtime build."""
    marker = bundle.parent / "public-content" / "capabilities.json"
    if marker.is_file():
        data = parse_json(marker.read_bytes())
        fingerprint = runtime_fingerprint(bundle.parent)
        values = data.get("capabilities")
        if (
            fingerprint
            and data.get("runtime") == fingerprint
            and isinstance(values, list)
            and all(isinstance(value, str) for value in values)
        ):
            return set(values)
    return probe()


def save_capabilities(runtime: Path, values: set[str]) -> None:
    atomic_json(
        runtime / "public-content" / "capabilities.json",
        {
            "runtime": runtime_fingerprint(runtime),
            "capabilities": sorted(values),
        },
    )


def trusted_keys(path: Path) -> dict[str, Ed25519PublicKey]:
    return parse_trusted_keys(path.read_bytes())


def parse_trusted_keys(data: bytes) -> dict[str, Ed25519PublicKey]:
    document = parse_json(data)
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


_PYTHON_MODULES = "pandas akshare pdfplumber fitz json_repair PyPDF2 bs4 markdownify kuzu jieba"
_PYTHON_PROBE = """
import importlib, sys
failed = False
for name in sys.argv[1:]:
    print("KXCZ_CHECK " + name, flush=True)
    try:
        importlib.import_module(name)
    except Exception as exc:
        failed = True
        print("KXCZ_ERROR " + name + ": " + type(exc).__name__ + ": " + str(exc), flush=True)
        if getattr(exc, "winerror", None) in (32, 33):
            print("KXCZ_TRANSIENT", flush=True)
raise SystemExit(int(failed))
"""
_NODE_PROBE = """
for (const name of ['better-sqlite3','exceljs','playwright-core']) {
  console.log('KXCZ_CHECK ' + name);
  try {
    const lib = require(name);
    if (name === 'better-sqlite3') {
      const db = new lib(':memory:');
      if (db.prepare('select 1 as n').get().n !== 1) throw Error('SQLite check failed');
      db.close();
    }
  } catch (error) {
    console.log('KXCZ_ERROR ' + name + ': ' + String(error).split('\\n')[0]);
    if (error.code === 'EBUSY') console.log('KXCZ_TRANSIENT');
    process.exitCode = 1;
  }
}
"""


def _probe(
    command: list[str], cwd: Path | None, timeout: int, report: list[dict[str, Any]]
) -> bool:
    for attempt in (1, 2):
        start = time.monotonic()
        output = b""
        stderr = b""
        transient = False
        try:
            child = subprocess.run(
                command,
                cwd=cwd,
                capture_output=True,
                timeout=timeout,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            output = child.stdout
            stderr = child.stderr
            outcome = "passed" if child.returncode == 0 else f"exit {child.returncode}"
        except subprocess.TimeoutExpired as exc:
            output = exc.stdout or b""
            stderr = exc.stderr or b""
            transient = True
            outcome = f"timeout after {timeout}s"
        except OSError as exc:
            transient = getattr(exc, "winerror", None) in {32, 33}
            outcome = f"{type(exc).__name__}: {exc.strerror} ({exc.errno})"
        lines = output.decode("utf-8", errors="replace").splitlines()
        transient = transient or "KXCZ_TRANSIENT" in lines
        errors = [line[11:][:512] for line in lines if line.startswith("KXCZ_ERROR ")]
        report.append(
            {
                "executable": Path(command[0]).name,
                "attempt": attempt,
                "elapsed_ms": round((time.monotonic() - start) * 1000),
                "outcome": outcome,
                "modules_started": [line[11:] for line in lines if line.startswith("KXCZ_CHECK ")],
                "error": "\n".join(errors)
                or (stderr.decode("utf-8", "replace")[-1024:] if outcome != "passed" else ""),
            }
        )
        if outcome == "passed":
            return True
        if not transient:
            break
    return False


def capabilities(*, probe_timeout: int = 30, report_path: Path | None = None) -> set[str]:
    report: list[dict[str, Any]] = []
    result = set(_BUILTIN_CAPABILITIES)
    python = [sys.executable, "-I", "-X", "utf8", "-c", _PYTHON_PROBE, *_PYTHON_MODULES.split()]
    node = shutil.which("node")
    root = os.environ.get("KXCZ_NODE_RUNTIME")
    if node and root and Path(root).is_dir():
        # Separate subprocesses; join both before using any capability. Keep
        # the report in the same order even if the shorter Node check wins.
        node_report: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="node-check") as pool:
            future = pool.submit(
                _probe, [node, "-e", _NODE_PROBE], Path(root), probe_timeout, node_report
            )
            python_ok = _probe(python, None, probe_timeout, report)
            node_ok = future.result()
        report.extend(node_report)
        if node_ok:
            result.add("company-skills-node")
    else:
        python_ok = _probe(python, None, probe_timeout, report)
        report.append({"executable": "node", "outcome": "runtime not found"})
    if python_ok:
        result.add("company-skills-python")
    if report_path is not None:
        atomic_json(report_path, {"format": 1, "probes": report, "capabilities": sorted(result)})
    if any(entry["outcome"] != "passed" for entry in report):
        logging.getLogger(__name__).warning("Company runtime diagnostics: %s", json.dumps(report))
    return result
