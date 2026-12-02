"""Company control files travel with their database and workspace backup."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import shutil
import tarfile
from collections.abc import AsyncIterator, Iterator
from contextlib import ExitStack, asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any

from octop.infra.content.catalog import ContentError, canonical_json, content_path
from octop.infra.content.runtime import trusted_keys
from octop.infra.content.storage import content_lock, store_path
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.utils.paths import PathLayout

STORES = ("company-content-authority", "company-content-client")
PREFIX = "company-content"
TRUST_NAME = "company-content-trust.json"


def present(paths: PathLayout) -> bool:
    return any((paths.root / name / "state.json").is_file() for name in STORES)


def incomplete() -> OctopError:
    return OctopError.localized(ErrorCode.COMPANY_CONTENT_BACKUP_INCOMPLETE)


@asynccontextmanager
async def quiescent_client(server: Any) -> AsyncIterator[None]:
    services = getattr(server, "services", None)
    config = getattr(services, "config", None)
    runtime = getattr(server, "app_runtime", None)
    if getattr(config, "company_auth_mode", "local") != "client" or runtime is None:
        yield
        return
    manager = runtime.agent_registry
    if not manager.try_begin_content_update():
        raise OctopError.localized(ErrorCode.COMPANY_CONTENT_BUSY)
    try:
        yield
    finally:
        manager.end_content_update()


@contextmanager
def snapshot(paths: PathLayout, *, workspaces: bool, packages: bool) -> Iterator[None]:
    with ExitStack() as stack:
        for name in STORES:
            if (paths.root / name).is_symlink() or (paths.root / name).is_junction():
                raise incomplete()
            root = store_path(paths.root / name)
            if root.is_dir():
                try:
                    stack.enter_context(content_lock(root))
                    if name == "company-content-client" and (root / "cache").is_dir():
                        stack.enter_context(content_lock(root / "cache"))
                except ContentError as exc:
                    raise OctopError.localized(ErrorCode.COMPANY_CONTENT_BUSY) from exc
                if name == "company-content-client":
                    if (root / "pending.json").exists():
                        raise incomplete()
                    if (root / "state.json").exists() and not (workspaces and packages):
                        raise incomplete()
        yield


def _lock_file(relative: Path) -> bool:
    parts = relative.parts
    return parts[-1] == ".write.lock" and (
        len(parts) == 1
        or parts == ("cache", ".write.lock")
        or (len(parts) == 3 and parts[0] == "workspaces")
    )


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _add_bytes(archive: tarfile.TarFile, name: str, data: bytes) -> None:
    member = tarfile.TarInfo(f"{PREFIX}/{name}")
    member.size = len(data)
    archive.addfile(member, io.BytesIO(data))


def pack(archive: tarfile.TarFile, paths: PathLayout) -> None:
    inventory = {}
    stores = []
    for name in STORES:
        if (paths.root / name).is_symlink() or (paths.root / name).is_junction():
            raise incomplete()
        root = store_path(paths.root / name)
        if not root.is_dir():
            continue
        stores.append(name)
        for path in (root, *sorted(root.rglob("*"))):
            if path.is_symlink() or path.is_junction():
                raise incomplete()
            if not path.is_file() or _lock_file(path.relative_to(root)):
                continue
            relative = f"{name}/{path.relative_to(root).as_posix()}"
            inventory[relative] = _digest(path)
            archive.add(path, arcname=f"{PREFIX}/{relative}")
    if paths.config.is_file():
        config = json.loads(paths.config.read_bytes())
        trust = config.get("company_content_trust_file")
        if trust:
            source = Path(trust)
            if not source.is_absolute():
                source = paths.root / source
            keys = trusted_keys(source)
            data = canonical_json(
                {
                    "format": 1,
                    "keys": {
                        name: base64.b64encode(key.public_bytes_raw()).decode()
                        for name, key in keys.items()
                    },
                }
            )
            inventory[TRUST_NAME] = hashlib.sha256(data).hexdigest()
            _add_bytes(archive, TRUST_NAME, data)
    _add_bytes(archive, "inventory.json", canonical_json({"stores": stores, "files": inventory}))


def validate(extracted: Path) -> list[str]:
    root = extracted / PREFIX
    try:
        if any(path.is_symlink() or path.is_junction() for path in (root, *root.rglob("*"))):
            raise incomplete()
        inventory = json.loads((root / "inventory.json").read_bytes())
        stores = inventory["stores"]
        files = inventory["files"]
        if not isinstance(stores, list) or not set(stores) <= set(STORES):
            raise incomplete()
        if any((root / name).is_file() for name in stores):
            raise incomplete()
        observed = {
            path.relative_to(root).as_posix()
            for path in root.rglob("*")
            if path.is_file() and path != root / "inventory.json"
        }
        if observed != files.keys():
            raise incomplete()
        for relative, digest in files.items():
            content_path(relative)
            if relative != TRUST_NAME and relative.split("/")[0] not in stores:
                raise incomplete()
            path = root / relative
            if path.is_symlink() or path.is_junction() or _digest(path) != digest:
                raise incomplete()
        if TRUST_NAME in files:
            trusted_keys(root / TRUST_NAME)
        return list(stores)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise incomplete() from exc


def validate_destination(paths: PathLayout) -> None:
    home = paths.root.resolve()
    for name in (*STORES, TRUST_NAME):
        target = home / name
        if target.is_symlink() or target.is_junction() or not target.resolve().is_relative_to(home):
            raise incomplete()


def restore(extracted: Path, paths: PathLayout, stores: list[str], *, config: bool) -> None:
    # Caller has required a stopped service and validated the complete archive before DB writes.
    validate_destination(paths)
    home = store_path(paths.root)
    for name in STORES:
        destination = home / name
        if destination.is_symlink() or destination.is_junction():
            raise incomplete()
        if not destination.resolve().is_relative_to(home.resolve()):
            raise incomplete()
        if destination.exists():
            shutil.rmtree(destination)
        if name in stores:
            source = extracted / PREFIX / name
            if source.exists():
                shutil.copytree(source, destination)
            else:
                destination.mkdir()
    trust = extracted / PREFIX / TRUST_NAME
    if config and trust.is_file():
        shutil.copy2(trust, home / TRUST_NAME)
        data = json.loads(paths.config.read_bytes())
        data["company_content_trust_file"] = TRUST_NAME
        paths.config.write_bytes(canonical_json(data))
