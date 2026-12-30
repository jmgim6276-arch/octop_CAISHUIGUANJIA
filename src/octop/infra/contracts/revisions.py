"""Apply only verified spans to a new DOCX, leaving the input package untouched."""

from __future__ import annotations

import re
from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from zipfile import ZipFile

from lxml import etree

from .index import PART, Anchor, Run, Source, W, paragraph_runs, read_source

_INVALID = re.compile(r"[\x00-\x1f\ud800-\udfff\ufffe\uffff]")


@dataclass(frozen=True)
class Revision:
    anchor: Anchor
    replacement: str


@dataclass(frozen=True)
class Outcome:
    reason: str | None

    @property
    def applied(self) -> bool:
        return self.reason is None


@dataclass(frozen=True)
class RevisionResult:
    docx: bytes | None
    outcomes: tuple[Outcome, ...]


def _check(source: Source, edit: Revision) -> str | None:
    index = source.index
    a = edit.anchor
    if a.version != index.version:
        return "stale_version"
    if not 0 <= a.start < a.end <= len(index.text) or index.anchor(a.start, a.end) != a:
        return "anchor_mismatch"
    p = index.paragraphs[index.paragraph_at(a.start)]
    if a.end > p.start + len(p.text):
        return "cross_paragraph"
    if a.quote == edit.replacement:
        return "unchanged"
    if _INVALID.search(edit.replacement):
        return "invalid_replacement"
    return None


def _piece(run: Run, text: str, *, deleted: bool = False) -> etree._Element:
    """Clone just the run properties. Only plain text runs reach this point."""
    node = etree.Element(W + "r", attrib=run.node.attrib)
    props = run.node.find(W + "rPr")
    if props is not None:
        node.append(deepcopy(props))
    value = etree.SubElement(node, W + ("delText" if deleted else "t"))
    value.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    value.text = text
    return node


def _change(kind: str, number: int, date: str) -> etree._Element:
    return etree.Element(
        W + kind,
        attrib={
            W + "id": str(number),
            W + "author": "财税管家",
            W + "date": date,
        },
    )


def _split_replacement(fragments: list[str], new: str) -> list[str] | None:
    """Keep style boundaries. A length change must be attributable to one run."""
    old = "".join(fragments)
    delta = len(new) - len(old)
    if not delta:
        offset = 0
        result = []
        for text in fragments:
            result.append(new[offset : offset + len(text)])
            offset += len(text)
        return result
    offset = 0
    for i, text in enumerate(fragments):
        end = offset + len(text)
        if end + delta >= offset and new.startswith(old[:offset]) and new.endswith(old[end:]):
            return [*fragments[:i], new[offset : end + delta], *fragments[i + 1 :]]
        offset = end
    return None


def _apply(source: Source, edit: Revision, number: int, date: str) -> str | None:
    a = edit.anchor
    i = source.index.paragraph_at(a.start)
    node = source.nodes[i]
    base = source.index.paragraphs[i].start
    start, end = a.start - base, a.end - base
    # Edits proceed right-to-left. Re-read split runs for earlier edits in the same paragraph.
    runs, _ = paragraph_runs(node, source.field_depths[i])
    touched = [r for r in runs if r.start < end and r.end > start]
    if not touched:
        return "anchor_mismatch"
    for run in touched:
        if run.blocked:
            return run.blocked
    # Do not swallow intervening bookmarks, revisions, images, or other invisible content.
    for left, right in zip(touched, touched[1:], strict=False):
        if left.node.getnext() is not right.node:
            return "unsupported_structure"
    first, last = touched[0], touched[-1]
    deleted = _change("del", number, date)
    fragments = [r.text[max(0, start - r.start) : end - r.start] for r in touched]
    if "".join(fragments) != a.quote:
        return "anchor_mismatch"
    for run, text in zip(touched, fragments, strict=True):
        deleted.append(_piece(run, text, deleted=True))

    replacement = []
    if start > first.start:
        replacement.append(_piece(first, first.text[: start - first.start]))
    replacement.append(deleted)
    if edit.replacement:
        inserted = _change("ins", number + 1, date)
        parts = _split_replacement(fragments, edit.replacement)
        if parts is None:
            # Multiple identically formatted runs are often just Word's editing history.
            styles = {
                etree.tostring(props) if (props := r.node.find(W + "rPr")) is not None else b""
                for r in touched
            }
            if len(styles) > 1:
                return "ambiguous_format"
            parts = [edit.replacement]
        for run, part in zip(touched, parts, strict=False):
            if part:
                inserted.append(_piece(run, part))
        replacement.append(inserted)
    if end < last.end:
        replacement.append(_piece(last, last.text[end - last.start :]))
    pos = node.index(first.node)
    node[pos : pos + len(touched)] = replacement
    return None


def _save(data: bytes, root: etree._Element) -> bytes:
    output = BytesIO()
    xml = etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)
    with ZipFile(BytesIO(data)) as original, ZipFile(output, "w") as updated:
        updated.comment = original.comment
        for info in original.infolist():
            updated.writestr(info, xml if info.filename == PART else original.read(info))
    return output.getvalue()


def _verify(output: bytes, expected: str, marks: dict[str, tuple[str, str]]) -> bool:
    """Check the serialized final view and both halves of each tracked edit."""
    saved = read_source(output)
    if saved.index.text != expected:
        return False
    for node in saved.root.iter(W + "ins", W + "del"):
        key = node.get(W + "id")
        if key not in marks:
            continue
        kind, text = marks.pop(key)
        tag = W + ("t" if kind == "ins" else "delText")
        if node.tag != W + kind or "".join(el.text or "" for el in node.iter(tag)) != text:
            return False
    return not marks


def revise_docx(data: bytes, revisions: Sequence[Revision]) -> RevisionResult:
    """Return outcomes in request order. Conflicting edits are all held for manual review."""
    source = read_source(data)
    reasons = [_check(source, edit) for edit in revisions]
    order = sorted(
        (i for i, reason in enumerate(reasons) if reason is None),
        key=lambda i: revisions[i].anchor.start,
    )
    # Keep the furthest-reaching interval so a long edit cannot hide nested conflicts.
    furthest = -1
    for i in order:
        a = revisions[i].anchor
        if furthest >= 0 and a.start < revisions[furthest].anchor.end:
            reasons[i] = reasons[furthest] = "overlap"
        if furthest < 0 or a.end > revisions[furthest].anchor.end:
            furthest = i

    used_ids = {el.get(W + "id") for el in source.root.iter() if W + "id" in el.attrib}
    number = 1
    date = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    marks: dict[str, tuple[str, str]] = {}
    expected = source.index.text
    for i in reversed(order):
        if reasons[i]:
            continue
        edit = revisions[i]
        while str(number) in used_ids or str(number + 1) in used_ids:
            number += 1
        reasons[i] = _apply(source, edit, number, date)
        if reasons[i] is None:
            a = edit.anchor
            expected = expected[: a.start] + edit.replacement + expected[a.end :]
            marks[str(number)] = ("del", a.quote)
            if edit.replacement:
                marks[str(number + 1)] = ("ins", edit.replacement)
            number += 2

    output = None
    if marks:
        output = _save(data, source.root)
        if not _verify(output, expected, marks):
            reasons = [reason or "verification_failed" for reason in reasons]
            output = None
    return RevisionResult(output, tuple(Outcome(reason) for reason in reasons))
