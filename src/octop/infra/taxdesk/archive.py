"""Import successful native exports from a private, owner-scoped handoff directory."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import stat
import tempfile
import threading
import unicodedata
import zipfile
from contextlib import suppress
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from octop.infra.customers.service import CustomerArchive
from octop.infra.errors import ErrorCode, OctopError

from . import runtime
from .advisor import REPORT_KIND

_MAX_BYTES = 64 * 1024 * 1024
_MAX_METADATA = 16 * 1024
_OFFICE = {
    ".xlsx": "xl/workbook.xml",
    ".docx": "word/document.xml",
    ".pptx": "ppt/presentation.xml",
}
_LOCK = threading.Lock()
_LOG = logging.getLogger(__name__)


class Export(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    event_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    kind: Literal["financial", "invoice", "smart-tax", "integrated"]
    title: str = Field(min_length=1, max_length=512)
    company: str = Field(max_length=300)
    credit_code: str = Field(max_length=100)
    file: str = Field(max_length=64)
    customer_id: str = Field(max_length=128)
    period: str = Field(default="", max_length=128)

    @model_validator(mode="after")
    def validate_file(self) -> Export:
        if self.file not in {self.event_id + ext for ext in (*_OFFICE, ".html", ".csv")}:
            raise ValueError("invalid_export_name")
        if not self.title.strip() or any(
            "\x00" in field for field in (self.title, self.company, self.credit_code, self.period)
        ):
            raise ValueError("invalid_report_details")
        return self


def _name(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().casefold()


def _code(value: str) -> str:
    return "".join(_name(value).split()).upper()


def _match(
    customers: list[dict[str, Any]],
    company: str,
    credit_code: str,
    selected: str,
    *,
    manual: bool = False,
) -> tuple[str, str]:
    """Require consistent identity evidence. Never use substring or fuzzy matching."""
    name, code = _name(company), _code(credit_code)
    if name in {"未知企业", "企业名称未识别", "未识别", "未知", "无", "-", "--"}:
        name = ""
    records = {r["id"]: r for r in customers}
    if selected and selected not in records:
        return "", "customer_missing"
    named = {
        cid
        for cid, row in records.items()
        if name and name in {_name(n) for n in [row["name"], *row.get("aliases", [])] if n}
    }
    codes = {cid: _code(row.get("tax_id", "")) for cid, row in records.items()}
    # Short, partially masked or placeholder IDs cannot by themselves identify a taxpayer.
    reliable = (
        len(code) in {15, 17, 18, 20}
        and len(set(code)) > 1
        and code.isascii()
        and code.isalnum()
        and any(ch.isdigit() for ch in code)
    )
    coded = {cid for cid, value in codes.items() if reliable and value == code}
    if named and coded and not named & coded:
        return "", "conflict"
    candidates = named & coded if named and coded else named or coded
    if selected:
        if (
            (name and selected not in named)
            or (coded and selected not in coded)
            or (code and codes[selected] and codes[selected] != code)
        ):
            return "", "conflict"
        if not manual and len(candidates) > 1:
            return "", "ambiguous"
        return selected, ""
    if not candidates:
        return "", "unmatched" if name or code else "no_subject"
    if len(candidates) != 1:
        return "", "ambiguous"
    cid = next(iter(candidates))
    if (name and cid not in named) or (code and codes[cid] and codes[cid] != code):
        return "", "conflict"
    return cid, ""


def confirm(
    svc: CustomerArchive, uid: int, item_id: str, customer_id: str, *, merging: bool = False
) -> None:
    def check(report: dict[str, Any], customers: list[dict[str, Any]]) -> None:
        cid, _ = _match(
            customers,
            "" if merging else report["company"],
            report["credit_code"],
            customer_id,
            manual=True,
        )
        if not cid:
            raise ValueError("customer_mismatch")

    svc.repo.confirm_native_report(uid, item_id, customer_id, check)


def _scope(customer_id: str) -> str:
    # Bind the handoff directory to the original desktop selection, independently
    # of the customer ID echoed back in an asynchronous/recovered receipt.
    suffix = hashlib.sha256(customer_id.encode()).hexdigest()[:32] if customer_id else ""
    return "native-incoming" + ("-" + suffix if suffix else "")


def _private_directory(
    svc: CustomerArchive, uid: int, *, stage: str = "", create: bool = False
) -> Path:
    if type(uid) is not int or uid <= 0:
        raise ValueError("invalid_owner")
    root = svc.services.paths.customers_dir
    if create:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    base = root.resolve(strict=True)
    parts = (str(uid), stage) if stage else (str(uid),)
    for part in parts:
        base = base / part
        if create:
            base.mkdir(mode=0o700, exist_ok=True)
        meta = base.lstat()
        if not stat.S_ISDIR(meta.st_mode) or _reparse(meta) or base.resolve(strict=True) != base:
            raise ValueError("unsafe_report_directory")
    return base


def archive_dir(svc: CustomerArchive, uid: int, customer_id: str = "") -> Path:
    return _private_directory(svc, uid, stage=_scope(customer_id), create=True)


def _reparse(meta: os.stat_result) -> bool:
    return bool(getattr(meta, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _read(path: Path, limit: int) -> bytes:
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or _reparse(before) or before.st_nlink != 1:
        raise ValueError("unsafe_report_file")
    if before.st_size > limit:
        raise ValueError("file_too_large")
    # Validate the opened descriptor as well as the directory entry. Never serve a
    # link target or open the path a second time after checking its digest.
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(before, opened) or opened.st_nlink != 1 or path.resolve() != path:
            raise ValueError("unsafe_report_file")
        data = stream.read(before.st_size + 1)
    if not data or len(data) != before.st_size:
        raise ValueError("incomplete_report")
    return data


def _verify_content(data: bytes, suffix: str) -> None:
    if suffix in _OFFICE:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as doc:
                names = set(doc.namelist())
                if (
                    "[Content_Types].xml" not in names
                    or _OFFICE[suffix] not in names
                    or any(name.lower().endswith("vbaproject.bin") for name in names)
                ):
                    raise ValueError("invalid_office_report")
        except zipfile.BadZipFile as exc:
            raise ValueError("invalid_office_report") from exc
    elif b"\x00" in data or data.startswith((b"MZ", b"PK\x03\x04")):
        raise ValueError("invalid_text_report")


def _store(directory: Path, name: str, data: bytes) -> None:
    dest = directory / name
    if dest.exists():
        if _read(dest, _MAX_BYTES) != data:
            raise ValueError("report_digest_mismatch")
        return
    tmp: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, suffix=".tmp", delete=False) as handle:
            tmp = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, dest)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def download(svc: CustomerArchive, uid: int, row: dict[str, Any]) -> bytes:
    """Deliver only the immutable bytes associated with this owner's archive record."""
    try:
        digest = row["sha256"]
        suffix = Path(row["filename"]).suffix
        if (
            row["user_id"] != uid
            or not row.get("native_report")
            or row.get("deleted_at")
            or not _result(svc, uid, row["id"])
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or suffix not in (*_OFFICE, ".html", ".csv")
            or row["blob"] != f"{uid}/{digest}{suffix}"
        ):
            raise ValueError("invalid_report")
        data = _read(_private_directory(svc, uid) / (digest + suffix), _MAX_BYTES)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("report_digest_mismatch")
        return data
    except (OSError, ValueError, KeyError) as exc:
        raise OctopError(ErrorCode.NOT_FOUND, "archive content unavailable", status=404) from exc


def _entry(row: dict[str, Any], cid: str = "", name: str = "") -> dict[str, Any]:
    return {
        **row["advisor"],
        "id": row["id"],
        "created_at": row["created_at"],
        "customer_id": cid,
        "name": name,
    }


def pending_reports(svc: CustomerArchive, uid: int) -> list[dict[str, Any]]:
    linked = {r["archive_item_id"] for r in svc.repo.list_records("links", uid)}
    return [
        _entry(r)
        for r in svc.repo.list_records("items", uid)
        if r.get("native_report") and r["id"] not in linked
    ]


def _result(svc: CustomerArchive, uid: int, item_id: str) -> dict[str, Any]:
    row = svc.repo.get("items", uid, item_id)
    if not row or not row.get("native_report") or row.get("deleted_at"):
        return {}
    for link in svc.repo.list_records("links", uid):
        if link["archive_item_id"] == item_id:
            customer = svc.repo.get("customers", uid, link["customer_id"])
            if not customer or customer.get("deleted_at"):
                return {}
            return _entry(row, customer["id"], customer["name"])
    return _entry(row)


def ingest(
    svc: CustomerArchive, uid: int, event: dict[str, Any], customer_id: str = ""
) -> dict[str, Any]:
    """Process one private native event. The customer grant comes from the owning process."""
    report = Export.model_validate(event)
    if report.customer_id != customer_id:
        raise ValueError("report_customer_grant_mismatch")
    with _LOCK:
        directory = _private_directory(svc, uid, stage=_scope(customer_id))
        source = directory / report.file
        sidecar = directory / (report.event_id + ".json")
        item_id = hashlib.sha256(f"native:{uid}:{report.event_id}".encode()).hexdigest()[:32]
        try:
            data = _read(source, _MAX_BYTES)
        except FileNotFoundError:
            if not svc.repo.get("items", uid, item_id):
                raise
            return _result(svc, uid, item_id)
        suffix = source.suffix
        _verify_content(data, suffix)
        digest = hashlib.sha256(data).hexdigest()
        identity = [
            digest,
            suffix,
            report.kind,
            _name(report.company),
            _code(report.credit_code),
            report.period,
            customer_id,
        ]
        key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        previous = svc.repo.get("items", uid, item_id)
        if previous and previous["source_key"] != "native-report:" + key:
            raise ValueError("report_event_conflict")
        _store(directory.parent, digest + suffix, data)
        title = re.sub(r'[\x00-\x1f<>:"/\\|?*\u202a-\u202e\u2066-\u2069]', "_", report.title)
        title = title.strip(" .")[:96] or "报告"
        filename = "税参谋-" + title.removesuffix(suffix) + suffix
        summary = "\n".join(filter(None, (title, report.company, report.period)))
        saved_id = svc.repo.save_native_report(
            uid,
            item_id,
            "native-report:" + key,
            {
                "kind": REPORT_KIND,
                "native_report": True,
                "local_only": True,
                "excluded": True,
                "manual_assignment": True,
                "status": "ready",
                "filename": filename,
                "blob": f"{uid}/{digest}{suffix}",
                "sha256": digest,
                "size": len(data),
                "text": "",
                "advisor": {
                    "title": report.title,
                    "period": report.period,
                    "kind": "financial" if report.kind == "integrated" else report.kind,
                    "native_kind": report.kind,
                    "company": report.company,
                    "credit_code": report.credit_code,
                    "summary": summary,
                    "reportText": summary,
                    "version": runtime.VERSION,
                    "filename": filename,
                },
            },
            lambda customers: _match(customers, report.company, report.credit_code, customer_id),
        )
        # An interrupted import leaves its descriptor in place until the data and
        # association have committed. The content key makes crash replay idempotent.
        with suppress(OSError):
            sidecar.unlink(missing_ok=True)
            source.unlink(missing_ok=True)
        return _result(svc, uid, saved_id)


def recover(svc: CustomerArchive, uid: int) -> int:
    """Retry durable receipts after restart without discarding failed or partial exports."""
    count = 0
    try:
        owner = _private_directory(svc, uid)
    except FileNotFoundError:
        return 0
    for stage in owner.glob("native-incoming*"):
        if not re.fullmatch(r"native-incoming(?:-[0-9a-f]{32})?", stage.name):
            continue
        directory = _private_directory(svc, uid, stage=stage.name)
        for path in directory.glob("*.json"):
            if not re.fullmatch(r"[0-9a-f]{32}\.json", path.name):
                continue
            try:
                event = Export.model_validate_json(_read(path, _MAX_METADATA))
                if event.event_id != path.stem or _scope(event.customer_id) != stage.name:
                    raise ValueError("invalid_receipt")
                ingest(svc, uid, event.model_dump(), event.customer_id)
                count += 1
            except (OSError, ValueError, RuntimeError):
                _LOG.warning("Native report recovery deferred")
    return count
