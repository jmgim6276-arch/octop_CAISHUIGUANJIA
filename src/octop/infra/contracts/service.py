"""Private local reviews. Original packages are immutable, decisions are versioned."""

from __future__ import annotations

import json
import re
import time
import zlib
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Any
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from lxml import etree

from octop.infra.content.catalog import ContentError, canonical_json
from octop.infra.content.storage import atomic_json, atomic_new_tree, content_lock
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.utils.ulid import new_ulid

from .index import PART, Source, W, read_source
from .reports import html_report
from .revisions import Revision, revise_docx
from .rule_library import RuleLibrary
from .scan import scan
from .tax_content import load_tax_rules

MAX_BYTES = 20 * 1024 * 1024
_ID = re.compile("[0-9A-HJKMNP-TV-Z]{26}")
_MAIN_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
Record = dict[str, Any]


def _error(reason: str, status: int = 422) -> OctopError:
    if reason == "not_found":
        return OctopError(ErrorCode.NOT_FOUND, "not found", details={"reason": reason})
    if reason == "file_too_large":
        return OctopError(
            ErrorCode.ATTACHMENT_TOO_LARGE, reason, details={"reason": reason, "max_mb": 20}
        )
    return OctopError(ErrorCode.CONTRACT_INVALID, reason, status=status, details={"reason": reason})


def _xml(package: ZipFile, name: str) -> etree._Element:
    if package.getinfo(name).file_size > MAX_BYTES:
        raise _error("file_too_large")
    root = etree.fromstring(
        package.read(name), parser=etree.XMLParser(resolve_entities=False, no_network=True)
    )
    if root.getroottree().docinfo.doctype:
        raise _error("invalid_docx")
    return root


def _validate(data: bytes) -> Source:
    if len(data) > MAX_BYTES:
        raise _error("file_too_large")
    if data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        raise _error("protected_document")
    try:
        with ZipFile(BytesIO(data)) as package:
            entries = package.infolist()
            if any(item.flag_bits & 1 for item in entries):
                raise _error("protected_document")
            if any(item.compress_type not in (ZIP_STORED, ZIP_DEFLATED) for item in entries):
                raise _error("invalid_docx")
            # read_source enforces compressed and expanded size limits before reading the body.
            source = read_source(data)
            types = _xml(package, "[Content_Types].xml")
            if (
                not any(
                    node.get("PartName") == "/" + PART and node.get("ContentType") == _MAIN_TYPE
                    for node in types.findall("{*}Override")
                )
                or "word/vbaProject.bin" in package.namelist()
            ):
                raise _error("unsupported_type")
            links = _xml(package, "_rels/.rels")
            if not any(
                node.get("Target", "").lstrip("/") == PART
                and node.get("Type", "").endswith("/officeDocument")
                and node.get("TargetMode", "Internal") == "Internal"
                for node in links.findall("{*}Relationship")
            ):
                raise _error("invalid_docx")
            if "word/settings.xml" in package.namelist():
                protection = _xml(package, "word/settings.xml").find(W + "documentProtection")
                if protection is not None and protection.get(W + "enforcement") not in {
                    "0",
                    "false",
                    "off",
                }:
                    raise _error("protected_document")
            if package.testzip() is not None:
                raise _error("invalid_docx")
    except ValueError as exc:
        if str(exc) == "expanded_document_too_large":
            raise _error("file_too_large") from exc
        raise _error("invalid_docx") from exc
    except (BadZipFile, KeyError, EOFError, RuntimeError, etree.XMLSyntaxError, zlib.error) as exc:
        raise _error("invalid_docx") from exc
    if not source.index.text.strip():
        raise _error("empty_document")
    return source


def _paragraphs(source: Source) -> list[Record]:
    cells = {}
    for t, table in enumerate(source.root.iter(W + "tbl")):
        for r, row in enumerate(table.findall(W + "tr")):
            col = 0
            for cell in row.findall(W + "tc"):
                prop = cell.find(f"{W}tcPr/{W}gridSpan")
                raw = prop.get(W + "val", "") if prop is not None else ""
                span = max(1, int(raw)) if re.fullmatch("[0-9]{1,3}", raw) else 1
                cells[cell] = {"table": t, "row": r, "col": col, "span": span}
                col += span

    result: list[Record] = []
    for p, node in zip(source.index.paragraphs, source.nodes, strict=True):
        item: Record = {"path": p.path, "text": p.text}
        if node.getparent() in cells:
            item["grid"] = cells[node.getparent()]
        result.append(item)
    return result


def _revise(data: bytes, source: Source, findings: list[Record]) -> bytes | None:
    selected = [item for item in findings if item["status"] == "accepted"]
    if not selected:
        return None
    edits = []
    for item in selected:
        p = source.index.paragraphs[item["paragraph"]]
        anchor = source.index.anchor(p.start + item["start"], p.start + item["end"])
        if anchor.quote != item["quote"]:
            raise _error("stale_version", 409)
        edits.append(Revision(anchor, item["replacement"]))
    try:
        result = revise_docx(data, edits)
    except ValueError as exc:
        if str(exc) in {"file_too_large", "expanded_document_too_large"}:
            raise _error("file_too_large") from exc
        raise _error("invalid_docx") from exc
    for item, outcome in zip(selected, result.outcomes, strict=True):
        item["issue"] = outcome.reason
    return result.docx


class ContractService:
    """A user-scoped store separate from material picked up by archive automation."""

    def __init__(self, services: SharedServices, uid: int):
        self.uid = uid
        self.services = services
        self.customers = services.customer_repo
        self.root: Path = services.paths.customers_dir.resolve() / str(uid) / "contracts"
        if self.root.resolve() != self.root:
            raise _error("not_found")

    def _customer(self, customer_id: str) -> str:
        if not customer_id:
            return ""
        row = self.customers.get("customers", self.uid, customer_id)
        if row is None or row.get("deleted_at"):
            raise _error("not_found")
        return str(row["name"])

    def _record(self, key: str, version: str | None = None) -> Record:
        path = self.root / key / "record.json"
        if not _ID.fullmatch(key) or path.resolve() != path:
            raise _error("not_found")
        try:
            record: Record = json.loads(path.read_bytes())
        except (FileNotFoundError, ValueError) as exc:
            raise _error("not_found") from exc
        if record["id"] != key or record["owner"] != self.uid:
            raise _error("not_found")
        record["customer_name"] = self._customer(record["customer_id"])
        if version is not None and version != record["version"]:
            raise _error("stale_version", 409)
        return record

    def _original(self, record: Record) -> bytes:
        path = self.root / str(record["id"]) / "source.docx"
        if path.resolve() != path:
            raise _error("not_found")
        try:
            data = path.read_bytes()
        except FileNotFoundError as exc:
            raise _error("not_found") from exc
        if sha256(data).hexdigest() != record["digest"]:
            raise _error("stale_version", 409)
        return data

    @staticmethod
    def _summary(record: Record) -> Record:
        findings = record["findings"]
        return {
            **{
                k: record[k]
                for k in (
                    "id",
                    "filename",
                    "stance",
                    "mode",
                    "customer_id",
                    "customer_name",
                    "created_at",
                )
            },
            "updated_at": record.get("updated_at", record["created_at"]),
            "revision": record.get("revision", 1),
            "tax_rules": record.get("tax_rules", False),
            "scanned": record.get("scanned", True),
            "scan_ms": record.get("scan_ms"),
            "top_level": min(
                (
                    f["level"]
                    for f in findings
                    if f["source"] != "manual" and f["status"] == "pending"
                ),
                default=None,
            ),
            "count": len(findings),
            "accepted": sum(item["status"] == "accepted" for item in findings),
            "manual": sum(
                item["status"] == "accepted" and item.get("issue") is not None for item in findings
            ),
            "ignored": sum(item["status"] == "ignored" for item in findings),
        }

    def _detail(self, record: Record, source: Source) -> Record:
        return {
            **self._summary(record),
            "version": record["version"],
            "findings": record["findings"],
            "paragraphs": _paragraphs(source),
        }

    def history(self) -> list[Record]:
        if not self.root.exists():
            return []
        summaries = []
        for path in self.root.iterdir():
            if not _ID.fullmatch(path.name):
                continue
            try:
                summaries.append(self._summary(self._record(path.name)))
            except OctopError as exc:
                if exc.code != ErrorCode.NOT_FOUND:
                    raise
        return sorted(summaries, key=lambda row: (row["updated_at"], row["id"]), reverse=True)

    def create(
        self,
        filename: str,
        data: bytes,
        stance: str,
        mode: str,
        customer_id: str,
        *,
        stage_only: bool = False,
    ) -> Record:
        filename = Path(filename.replace("\\", "/")).name.strip()
        if (
            not filename.lower().endswith(".docx")
            or len(filename) > 255
            or re.search(r"[\x00-\x1f]", filename)
        ):
            raise _error("unsupported_type")
        customer_name = self._customer(customer_id)
        source = _validate(data)
        now = datetime.now(UTC).isoformat()
        record: Record = {
            "id": new_ulid(),
            "version": new_ulid(),
            "revision": 1,
            "scanned": False,
            "owner": self.uid,
            "digest": source.index.version,
            "filename": filename,
            "stance": stance,
            "mode": mode,
            "customer_id": customer_id,
            "customer_name": customer_name,
            "created_at": now,
            "updated_at": now,
            "findings": [],
        }
        if not stage_only:
            self._scan(record, source, stance, mode)
        atomic_new_tree(
            self.root / record["id"], {"source.docx": data, "record.json": canonical_json(record)}
        )
        return self._detail(record, source)

    def _scan(self, record: Record, source: Source, stance: str, mode: str) -> None:
        started = time.perf_counter()
        tax_rules = load_tax_rules(self.services, self.uid) if mode != "general" else {}
        try:
            findings = scan(source.index, mode, stance, tax_rules=tax_rules)
            RuleLibrary(self).apply(source.index, mode, stance, findings)
        except ValueError as exc:
            raise _error(
                "too_many_findings" if str(exc) == "too_many_findings" else "invalid_change"
            ) from exc
        for item in findings:
            item.update(status="pending", replacement=item["suggestion"], issue=None)
        record.update(
            stance=stance,
            mode=mode,
            tax_rules=bool(tax_rules),
            findings=findings,
            scanned=True,
            scan_ms=max(1, round((time.perf_counter() - started) * 1000)),
        )

    def scan_uploaded(self, key: str, version: str, stance: str, mode: str) -> Record:
        record = self._record(key, version)
        if record.get("scanned", True):
            raise _error("stale_version", 409)
        source = read_source(self._original(record))
        self._scan(record, source, stance, mode)
        return self._commit(record, source)

    def manual(self, key: str, version: str, edit: Record) -> Record:
        record = self._record(key, version)
        if not record.get("scanned", True):
            raise _error("invalid_change")
        data = self._original(record)
        source = read_source(data)
        p, a, b = edit["paragraph"], edit["start"], edit["end"]
        if p >= len(source.index.paragraphs):
            raise _error("invalid_change")
        text = source.index.paragraphs[p].text
        if not 0 <= a < b <= len(text) or text[a:b] != edit["quote"]:
            raise _error("stale_version", 409)
        if not edit["replacement"].strip() or text[a:b] == edit["replacement"]:
            raise _error("invalid_change")
        findings = record["findings"]
        if len(findings) >= 500:
            raise _error("too_many_findings")
        if any(f["paragraph"] == p and a < f["end"] and f["start"] < b for f in findings):
            raise _error("manual_overlap", 409)
        findings.append(
            {
                **edit,
                "id": new_ulid(),
                "source": "manual",
                "level": "C",
                "title": "手工修订",
                "reason": "由审查人选中原文并编辑。",
                "suggestion": edit["replacement"],
                "issue": None,
                "status": "accepted",
            }
        )
        findings.sort(key=lambda f: (f["paragraph"], f["start"]))
        _revise(data, source, findings)
        return self._commit(record, source)

    def report(self, key: str, version: str, *, internal: bool) -> bytes:
        record = self._record(key, version)
        if not record.get("scanned", True):
            raise _error("invalid_change")
        data = self._original(record)
        result = _revise(data, read_source(data), record["findings"])
        if not internal and not result:
            raise _error("no_revisions")
        return html_report(record, internal=internal)

    def detail(self, key: str) -> Record:
        record = self._record(key)
        return self._detail(record, read_source(self._original(record)))

    def decide(self, key: str, version: str, changes: list[Record]) -> Record:
        record = self._record(key, version)
        available = {item["id"]: item for item in record["findings"]}
        for change in changes:
            item = available.pop(change["id"], None)
            if item is None or (
                change["status"] == "accepted" and not change["replacement"].strip()
            ):
                raise _error("invalid_change")
            item.update(status=change["status"], replacement=change["replacement"], issue=None)
        data = self._original(record)
        source = read_source(data)
        _revise(data, source, record["findings"])
        return self._commit(record, source)

    def _commit(self, record: Record, source: Source) -> Record:
        key, version = record["id"], record["version"]
        # Keep the cross-process lock only for the final compare-and-swap.
        try:
            with content_lock(self.root):
                self._record(key, version)
                record["version"] = new_ulid()
                record["revision"] = record.get("revision", 1) + 1
                record["updated_at"] = datetime.now(UTC).isoformat()
                atomic_json(self.root / key / "record.json", record)
        except ContentError as exc:
            raise _error("stale_version", 409) from exc
        return self._detail(record, source)

    def original(self, key: str) -> tuple[str, bytes]:
        record = self._record(key)
        return record["filename"], self._original(record)

    def revised(self, key: str, version: str) -> tuple[str, bytes]:
        record = self._record(key, version)
        data = self._original(record)
        output = _revise(data, read_source(data), record["findings"])
        if output is None:
            raise _error("no_revisions")
        return record["filename"][:-5] + "-修订版.docx", output

    def delete(self, key: str) -> None:
        try:
            with content_lock(self.root):
                self._record(key)
                folder = self.root / key
                (folder / "source.docx").unlink(missing_ok=True)
                (folder / "record.json").unlink()
                folder.rmdir()
        except ContentError as exc:
            raise _error("stale_version", 409) from exc
