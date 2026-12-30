"""Local DOCX templates. A saved variable is a set of checked source spans."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

from octop.infra.content.catalog import ContentError, canonical_json
from octop.infra.content.storage import atomic_json, atomic_new_tree, content_lock
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.utils.ulid import new_ulid

from .draft import render_draft
from .index import Source
from .service import _ID, ContractService, Record, _error, _paragraphs, _validate

# Explicit placeholders are grouped by name. Unlabelled blanks are independent.
_SLOT = re.compile(
    r"\{\{[^{}\n]{0,100}\}\}|\$?\{[^{}\n]{0,100}\}|\[\[[^\[\]\n]{0,100}\]\]"
    r"|【[^【】\n]{0,100}】|\[[^\[\]\n]{0,100}\]|〔[^〔〕\n]{0,100}〕"
    r"|[_＿]{2,}|（[ \u3000]*）|\([ \u3000]*\)"
)
_LIMIT = 1000


def _kind(name: str) -> str:
    if re.search(r"金额|价格|价款|费用|单价|租金|总额|保证金", name):
        return "amount"
    if re.search(r"日期|时间|年月日|签署日", name):
        return "date"
    if re.search(r"数量|天数|份数|比例|税率", name):
        return "number"
    return "text"


def _detect(source: Source) -> list[Record]:
    variables: dict[str, Record] = {}
    slots: list[tuple[int, re.Match[str], str]] = []
    for i, p in enumerate(source.index.paragraphs):
        for hit in _SLOT.finditer(p.text):
            if len(slots) >= _LIMIT or len(hit[0]) > 500:
                raise _error("tplTooMany")
            slots.append((i, hit, hit[0].strip("$[]【】〔〕{}()（）_＿ \t\u3000")))
    # A guessed label must not merge a blank into a later explicit placeholder.
    reserved = {name for _, _, name in slots}
    for i, hit, name in slots:
        pending = not name or (hit[0].startswith(("【", "〔", "[")) and not hit[0].startswith("[["))
        if not name:
            prefix = source.index.paragraphs[i].text[max(0, hit.start() - 25) : hit.start()]
            label = re.search(r"(\w{1,18})[：:]\s*$", prefix)
            base = label[1] if label else "待填项"
            name = base
            n = 1
            while name in variables or name in reserved:
                n += 1
                name = f"{base} {n}"
        if name not in variables:
            variables[name] = {
                "name": name,
                "kind": _kind(name),
                "pending": pending,
                "required": False,
                "occurrences": [],
            }
        variables[name]["pending"] |= pending
        variables[name]["occurrences"].append(
            {"paragraph": i, "start": hit.start(), "end": hit.end(), "quote": hit[0]}
        )
    return list(variables.values())


def _check(source: Source, fields: list[Record]) -> None:
    names: set[str] = set()
    intervals: list[tuple[int, int]] = []
    for field in fields:
        name = field["name"].strip()
        if not name or name in names:
            raise _error("tplNameConflict")
        names.add(name)
        field["name"] = name
        for loc in field["occurrences"]:
            if len(intervals) >= _LIMIT:
                raise _error("tplTooMany")
            i, start, end = loc["paragraph"], loc["start"], loc["end"]
            if not 0 <= i < len(source.index.paragraphs):
                raise _error("tplBadSelection")
            p = source.index.paragraphs[i]
            if not 0 <= start < end <= len(p.text) or p.text[start:end] != loc["quote"]:
                raise _error("tplBadSelection")
            intervals.append((p.start + start, p.start + end))
    last = 0
    for start, end in sorted(intervals):
        if start < last:
            raise _error("tplOverlap")
        last = end


def _source(filename: str, data: bytes) -> Source:
    if not filename.lower().endswith(".docx"):
        raise _error("unsupported_type")
    return _validate(data)


def _summary(record: Record) -> Record:
    return {
        **{k: record[k] for k in ("id", "version", "title", "contract_type", "updated_at")},
        "n_variables": len(record["variables"]),
    }


def _detail(record: Record, source: Source) -> Record:
    return {**_summary(record), "variables": record["variables"], "paragraphs": _paragraphs(source)}


class TemplateService:
    def __init__(self, contracts: ContractService):
        self.uid = contracts.uid
        self.root = contracts.root.with_name("contract-templates")
        if self.root.resolve() != self.root:
            raise _error("not_found")

    def _path(self, key: str, name: str) -> Path:
        path = self.root / key / name
        if not _ID.fullmatch(key) or path.resolve() != path:
            raise _error("not_found")
        return path

    def _record(self, key: str, version: str | None = None) -> Record:
        try:
            record: Record = json.loads(self._path(key, "template.json").read_bytes())
        except (FileNotFoundError, ValueError) as exc:
            raise _error("not_found") from exc
        if record["owner"] != self.uid or record["id"] != key:
            raise _error("not_found")
        if version is not None and record["version"] != version:
            raise _error("stale_version", 409)
        return record

    def _read(self, record: Record) -> tuple[bytes, Source]:
        try:
            data = self._path(record["id"], "source.docx").read_bytes()
        except FileNotFoundError as exc:
            raise _error("not_found") from exc
        source = _validate(data)
        if source.index.version != record["digest"]:
            raise _error("stale_version", 409)
        return data, source

    def history(self) -> list[Record]:
        result = []
        for path in self.root.glob("*"):
            if not _ID.fullmatch(path.name):
                continue
            try:
                result.append(_summary(self._record(path.name)))
            except OctopError as exc:
                if exc.code != ErrorCode.NOT_FOUND:
                    raise
        return sorted(result, key=lambda row: (row["updated_at"], row["id"]), reverse=True)

    def preview(self, name: str, data: bytes) -> Record:
        source = _source(name, data)
        title = Path(name.replace("\\", "/")).stem.strip()[:200]
        return _detail(
            {
                "id": "",
                "version": source.index.version,
                "title": title,
                "contract_type": "",
                "variables": _detect(source),
                "updated_at": "",
            },
            source,
        )

    def detail(self, key: str) -> Record:
        record = self._record(key)
        _, source = self._read(record)
        return _detail(record, source)

    def draft(self, key: str, version: str, values: dict[str, str]) -> tuple[str, bytes]:
        record = self._record(key, version)
        data, source = self._read(record)
        _check(source, record["variables"])
        output = render_draft(data, source, record["variables"], values)
        self._record(key, version)
        title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", record["title"])[:150]
        return title + "-草稿.docx", output

    def save(
        self, body: Record, *, key: str | None = None, name: str = "", data: bytes = b""
    ) -> Record:
        if key is None:
            source = _source(name, data)
            if source.index.version != body["version"]:
                raise _error("stale_version", 409)
        else:
            _, source = self._read(self._record(key, body["version"]))
        if not body["title"].strip():
            raise _error("tplMissingTitle")
        _check(source, body["variables"])
        record = {
            "id": key or new_ulid(),
            "version": new_ulid(),
            "owner": self.uid,
            "digest": source.index.version,
            "updated_at": datetime.now(UTC).isoformat(),
            "title": body["title"].strip(),
            "contract_type": body["contract_type"].strip(),
            "variables": body["variables"],
        }
        if key is None:
            atomic_new_tree(
                self.root / record["id"],
                {"source.docx": data, "template.json": canonical_json(record)},
            )
        else:
            try:
                with content_lock(self.root):
                    self._record(key, body["version"])
                    atomic_json(self._path(key, "template.json"), record)
            except ContentError as exc:
                raise _error("stale_version", 409) from exc
        return _detail(record, source)

    def delete(self, key: str, version: str) -> None:
        try:
            with content_lock(self.root):
                self._record(key, version)
                self._path(key, "source.docx").unlink(missing_ok=True)
                self._path(key, "template.json").unlink()
                (self.root / key).rmdir()
        except ContentError as exc:
            raise _error("stale_version", 409) from exc
