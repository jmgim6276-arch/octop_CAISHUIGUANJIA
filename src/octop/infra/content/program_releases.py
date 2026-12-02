"""Signed installer distribution, separate from expert/content versions."""

from __future__ import annotations

import base64
import hashlib
import os
import tempfile
import time
from pathlib import Path
from typing import Any, BinaryIO, Literal, cast

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, ConfigDict, Field

from .catalog import ContentError, canonical_json, parse_json
from .release import key_id
from .storage import atomic_json, content_lock, store_path

MAX_INSTALLER_BYTES = 2 * 1024**3
PROGRAM_CONTEXT = b"KXCZ-PROGRAM-RELEASE-v1\x00"


class ProgramManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal[1] = 1
    version: str = Field(min_length=1, max_length=80)
    platform: Literal["windows-amd64", "windows-arm64"]
    build: str = Field(pattern=r"^[a-f0-9]{64}$")
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    size: int = Field(gt=1, le=MAX_INSTALLER_BYTES)
    serial: int = Field(gt=0)
    notes: str = Field(max_length=8000)


class ProgramSignature(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    payload: str = Field(max_length=32_000)
    signature: str = Field(min_length=88, max_length=88)


def verify_program(envelope: Any, keys: dict[str, Ed25519PublicKey]) -> ProgramManifest:
    signed = ProgramSignature.model_validate(envelope)
    try:
        payload = base64.b64decode(signed.payload, validate=True)
        keys[signed.key_id].verify(
            base64.b64decode(signed.signature, validate=True), PROGRAM_CONTEXT + payload
        )
        manifest = ProgramManifest.model_validate_json(payload)
        Version(manifest.version)
        if manifest.build != manifest.sha256:
            raise ContentError("program build identity mismatch")
        return manifest
    except (InvalidSignature, KeyError, ValueError, InvalidVersion) as exc:
        raise ContentError("invalid company program signature") from exc


class ProgramPublisher:
    def __init__(self, root: Path, signing_key: Ed25519PrivateKey) -> None:
        self.root = store_path(root)
        self.key = signing_key

    def state(self) -> dict[str, Any]:
        path = self.root / "state.json"
        return parse_json(path.read_bytes()) if path.is_file() else {"serial": 0, "releases": {}}

    def overview(self) -> list[dict[str, Any]]:
        return list(reversed(list(self.state()["releases"].values())))

    def receipts(self) -> list[dict[str, Any]]:
        return [parse_json(path.read_bytes()) for path in (self.root / "receipts").glob("*.json")]

    def receipt(self, identity: dict[str, Any], build: str, status: str) -> None:
        owner = hashlib.sha256(
            canonical_json([identity["account_id"], identity["member_id"], identity["device_id"]])
        ).hexdigest()
        with content_lock(self.root):
            if build not in self.state()["releases"]:
                raise ContentError("program release does not exist")
            atomic_json(
                self.root / "receipts" / (owner + ".json"),
                {
                    "account_id": identity["account_id"],
                    "member_id": identity["member_id"],
                    "build": build,
                    "status": status,
                    "updated_at": int(time.time()),
                },
            )

    def stage(self, stream: BinaryIO, version: str, platform: str, notes: str) -> dict[str, Any]:
        try:
            Version(version)
        except InvalidVersion as exc:
            raise ContentError("invalid program version") from exc
        self.root.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=".upload-", dir=self.root)
        path = Path(temporary)
        digest = hashlib.sha256()
        size = 0
        try:
            with os.fdopen(descriptor, "wb") as output:
                while data := stream.read(1024 * 1024):
                    size += len(data)
                    if size > MAX_INSTALLER_BYTES:
                        raise ContentError("installer exceeds size limit")
                    digest.update(data)
                    output.write(data)
            with path.open("rb") as content:
                if content.read(2) != b"MZ":
                    raise ContentError("Windows installer required")
            build = digest.hexdigest()
            with content_lock(self.root):
                state = self.state()
                if build in state["releases"]:
                    previous = state["releases"][build]
                    old = verify_program(
                        previous["signature"],
                        {key_id(self.key.public_key()): self.key.public_key()},
                    )
                    if (old.version, old.platform, old.notes) != (version, platform, notes):
                        raise ContentError("an immutable installer release already exists")
                    return cast(dict[str, Any], previous)
                if any(
                    r["platform"] == platform and Version(r["version"]) == Version(version)
                    for r in state["releases"].values()
                ):
                    raise ContentError("use a new program version for a different installer")
                manifest = ProgramManifest(
                    version=version,
                    platform=cast(Literal["windows-amd64", "windows-arm64"], platform),
                    build=build,
                    sha256=build,
                    size=size,
                    serial=state["serial"] + 1,
                    notes=notes,
                )
                payload = canonical_json(manifest.model_dump())
                signed = ProgramSignature(
                    key_id=key_id(self.key.public_key()),
                    payload=base64.b64encode(payload).decode(),
                    signature=base64.b64encode(self.key.sign(PROGRAM_CONTEXT + payload)).decode(),
                )
                release = {
                    "build": build,
                    "version": version,
                    "platform": platform,
                    "notes": notes,
                    "status": "test",
                    "test_accounts": [],
                    "serial": manifest.serial,
                    "signature": signed.model_dump(),
                }
                os.replace(path, self.root / (build + ".exe"))
                state["serial"] = manifest.serial
                state["releases"][build] = release
                atomic_json(self.root / "state.json", state)
                return release
        finally:
            path.unlink(missing_ok=True)

    def transition(self, build: str, action: str, accounts: list[str]) -> None:
        with content_lock(self.root):
            state = self.state()
            release = state["releases"].get(build)
            if release is None:
                raise ContentError("program release does not exist")
            if action == "test" and release["status"] == "stable":
                raise ContentError("withdraw a stable release before changing its audience")
            release["status"] = {"promote": "stable", "withdraw": "withdrawn", "test": "test"}[
                action
            ]
            release["test_accounts"] = sorted(set(accounts))
            atomic_json(self.root / "state.json", state)

    def available(self, release: dict[str, Any], account_id: str) -> bool:
        return release["status"] == "stable" or (
            release["status"] == "test" and account_id in release["test_accounts"]
        )

    def latest(self, platform: str, account_id: str) -> dict[str, Any] | None:
        candidates = [
            r
            for r in self.overview()
            if r["platform"] == platform and self.available(r, account_id)
        ]
        return max(candidates, key=lambda r: Version(r["version"])) if candidates else None

    def download(self, build: str, account_id: str) -> Path:
        release = self.state()["releases"].get(build)
        if not release or not self.available(release, account_id):
            raise ContentError("program release is unavailable")
        return self.root / (str(release["build"]) + ".exe")
