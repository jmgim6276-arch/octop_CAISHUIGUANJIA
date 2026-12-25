"""Build and verify immutable releases without extracting untrusted archive paths."""

from __future__ import annotations

import base64
import io
import stat
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import Field

from .catalog import (
    MAX_CONTENT_BYTES,
    MAX_CONTENT_FILES,
    ContentCatalog,
    ContentError,
    Digest,
    StrictModel,
    Version,
    canonical_json,
    content_path,
    parse_json,
    sha256,
    validate_skill_document,
    validate_source,
)

MAX_MANIFEST_BYTES = 8 * 1024 * 1024
MAX_ARCHIVE_BYTES = MAX_CONTENT_BYTES + MAX_MANIFEST_BYTES + 16 * 1024 * 1024
_SIGNING_CONTEXT = b"KXCZ-CONTENT-RELEASE-v1\x00"


class ReleaseDescriptor(StrictModel):
    format: Literal[1] = 1
    version: Version
    sha256: Digest
    size: int = Field(gt=0, le=MAX_ARCHIVE_BYTES)
    catalog_sha256: Digest


class SignedRelease(StrictModel):
    key_id: Digest
    release: ReleaseDescriptor
    signature: str = Field(min_length=88, max_length=88)


@dataclass(frozen=True)
class VerifiedRelease:
    catalog: ContentCatalog
    descriptor: ReleaseDescriptor
    files: dict[str, bytes]


def key_id(key: Ed25519PublicKey) -> str:
    return sha256(key.public_bytes_raw())


def version_tuple(value: str) -> tuple[int, ...]:
    """Validate before comparing: lexical ordering misorders 1.10 and 1.9."""
    from pydantic import TypeAdapter

    try:
        validated = TypeAdapter(Version).validate_python(value)
    except ValueError as exc:
        raise ContentError("invalid application/content version") from exc
    return tuple(int(part) for part in validated.split("."))


def build_release(source: Path, signing_key: Ed25519PrivateKey) -> tuple[bytes, SignedRelease]:
    """Freeze a validated source. Signing keys never enter the archive."""
    catalog = validate_source(source)
    manifest = canonical_json(catalog.model_dump())
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in ["catalog.json", *sorted(catalog.files)]:
            data = manifest if name == "catalog.json" else (source / name).read_bytes()
            if name != "catalog.json":
                expected = catalog.files[name]
                if len(data) != expected.size or sha256(data) != expected.sha256:
                    raise ContentError("source changed during release build")
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data, compresslevel=9)
    payload = output.getvalue()
    descriptor = ReleaseDescriptor(
        version=catalog.version,
        sha256=sha256(payload),
        size=len(payload),
        catalog_sha256=sha256(manifest),
    )
    signature = signing_key.sign(_SIGNING_CONTEXT + canonical_json(descriptor.model_dump()))
    return payload, SignedRelease(
        key_id=key_id(signing_key.public_key()),
        release=descriptor,
        signature=base64.b64encode(signature).decode("ascii"),
    )


def verify_descriptor(envelope: bytes, trusted_keys: dict[str, Ed25519PublicKey]) -> SignedRelease:
    """Authenticate release identity and expected size before downloading its archive."""
    if len(envelope) > 16_384:
        raise ContentError("release exceeds size limit")
    try:
        signed = SignedRelease.model_validate(parse_json(envelope))
        public_key = trusted_keys.get(signed.key_id)
        if public_key is None or key_id(public_key) != signed.key_id:
            raise ContentError("release signed by an untrusted key")
        public_key.verify(
            base64.b64decode(signed.signature, validate=True),
            _SIGNING_CONTEXT + canonical_json(signed.release.model_dump()),
        )
    except (ValueError, InvalidSignature) as exc:
        raise ContentError("release signature verification failed") from exc
    return signed


def _verify_signed_archive(
    payload: bytes,
    envelope: bytes,
    trusted_keys: dict[str, Ed25519PublicKey],
    *,
    app_version: str,
) -> VerifiedRelease:
    """Authenticate the descriptor and payload before decoding any archive members."""
    if len(payload) > MAX_ARCHIVE_BYTES:
        raise ContentError("release exceeds size limit")
    signed = verify_descriptor(envelope, trusted_keys)
    descriptor = signed.release
    if len(payload) != descriptor.size or sha256(payload) != descriptor.sha256:
        raise ContentError("release download is incomplete or corrupted")
    catalog, files = inspect_archive(payload)
    if sha256(files["catalog.json"]) != descriptor.catalog_sha256:
        raise ContentError("manifest digest mismatch")
    if catalog.version != descriptor.version:
        raise ContentError("release version mismatch")
    if version_tuple(app_version) < version_tuple(catalog.min_app_version):
        raise ContentError("application upgrade required")
    return VerifiedRelease(catalog=catalog, descriptor=descriptor, files=files)


def verify_bundle_catalog(
    payload: bytes,
    envelope: bytes,
    trusted_keys: dict[str, Ed25519PublicKey],
    *,
    app_version: str,
) -> ContentCatalog:
    """Check distribution media once. Only runtime verification can return installable files."""
    return _verify_signed_archive(payload, envelope, trusted_keys, app_version=app_version).catalog


def verify_release(
    payload: bytes,
    envelope: bytes,
    trusted_keys: dict[str, Ed25519PublicKey],
    *,
    app_version: str,
    capabilities: set[str],
) -> VerifiedRelease:
    """Verify trust, bytes, paths, dependencies and compatibility before any disk write."""
    verified = _verify_signed_archive(payload, envelope, trusted_keys, app_version=app_version)
    required = {c for e in verified.catalog.experts for c in e.required_capabilities}
    if not required <= capabilities:
        raise ContentError(
            "missing runtime capabilities: " + ", ".join(sorted(required - capabilities))
        )
    return verified


def inspect_archive(payload: bytes) -> tuple[ContentCatalog, dict[str, bytes]]:
    """Validate a publisher's unsigned upload. This does NOT establish client trust."""
    if len(payload) > MAX_ARCHIVE_BYTES:
        raise ContentError("archive exceeds size limit")
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_CONTENT_FILES + 1:
                raise ContentError("too many archive entries")
            names: set[str] = set()
            total = 0
            for info in infos:
                content_path(info.filename)
                mode = info.external_attr >> 16
                if (
                    info.is_dir()
                    or info.flag_bits & 1
                    or stat.S_IFMT(mode) not in {0, stat.S_IFREG}
                    or info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
                ):
                    raise ContentError("unsupported archive member")
                if info.filename.casefold() in names:
                    raise ContentError("duplicate archive entry")
                names.add(info.filename.casefold())
                total += info.file_size
                if total > MAX_CONTENT_BYTES + MAX_MANIFEST_BYTES:
                    raise ContentError("expanded archive exceeds size limit")
            info = archive.getinfo("catalog.json")
            if info.file_size > MAX_MANIFEST_BYTES:
                raise ContentError("manifest exceeds size limit")
            manifest = archive.read(info)
            catalog = ContentCatalog.model_validate(parse_json(manifest))
            if {i.filename for i in infos} != {"catalog.json", *catalog.files}:
                raise ContentError("archive contents differ from manifest")
            files: dict[str, bytes] = {"catalog.json": manifest}
            for name, expected in catalog.files.items():
                info = archive.getinfo(name)
                if info.file_size != expected.size:
                    raise ContentError(f"file size mismatch: {name}")
                data = archive.read(info)
                if len(data) != expected.size or sha256(data) != expected.sha256:
                    raise ContentError(f"file digest mismatch: {name}")
                files[name] = data
            for skill in catalog.skills:
                validate_skill_document(files[f"skills/{skill.id}/SKILL.md"], skill.id)
    except (ValueError, KeyError, zipfile.BadZipFile, NotImplementedError, RuntimeError) as exc:
        raise ContentError(f"invalid content archive: {exc}") from exc
    return catalog, files
