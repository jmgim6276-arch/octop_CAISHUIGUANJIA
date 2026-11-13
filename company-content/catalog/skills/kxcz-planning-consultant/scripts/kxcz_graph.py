"""Materialize the bundled read-only graph into this workspace's cache."""
from pathlib import Path
import gzip
import hashlib
import os
import tempfile

def graph_path(original):
    original = Path(original)
    if original.is_file():
        return original
    archive = original.with_suffix(original.suffix + ".gz")
    expected = archive.with_suffix(archive.suffix + ".sha256").read_text("ascii").strip()
    cache = Path.cwd() / ".kxcz" / "cache" / "company-graphs"
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / (expected + ".db")
    if target.is_file():
        with target.open("rb") as current:
            if hashlib.file_digest(current, "sha256").hexdigest() == expected:
                return target
    handle, temporary = tempfile.mkstemp(prefix="graph-", suffix=".tmp", dir=cache)
    try:
        digest = hashlib.sha256()
        with os.fdopen(handle, "wb") as output, gzip.open(archive, "rb") as source:
            while chunk := source.read(1024 * 1024):
                output.write(chunk)
                digest.update(chunk)
        if digest.hexdigest() != expected:
            raise ValueError("Bundled graph checksum mismatch")
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return target
