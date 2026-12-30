"""Produce an all-or-nothing DOCX fill without accepting earlier Word revisions."""

from __future__ import annotations

import re

from lxml import etree

from .index import Source, W, read_source
from .revisions import Revision, _save, revise_docx
from .service import Record, _error

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff]")


def _changes(source: Source, fields: list[Record], values: dict[str, str]) -> list[Revision]:
    if values.keys() - {f["name"] for f in fields}:
        raise _error("tplDraftUnknown")
    if any(f["pending"] for f in fields):
        raise _error("tplDraftPending")
    edits = []
    for field in fields:
        value = values.get(field["name"], "")
        if len(value) > 4000 or _CONTROL.search(value):
            raise _error("tplDraftInvalid")
        if not value.strip():
            if field["required"]:
                raise _error("tplDraftRequired")
            continue
        for loc in field["occurrences"]:
            offset = source.index.paragraphs[loc["paragraph"]].start
            anchor = source.index.anchor(offset + loc["start"], offset + loc["end"])
            if anchor.quote != loc["quote"]:
                raise _error("tplDraftVerify")
            if value != anchor.quote:
                edits.append(Revision(anchor, value))
    return edits


def _history(source: Source) -> list[bytes]:
    return [
        etree.tostring(node, with_tail=False) for node in source.root.iter(W + "ins", W + "del")
    ]


def render_draft(
    data: bytes, source: Source, fields: list[Record], values: dict[str, str]
) -> bytes:
    """The template's source spans have already passed the library's bounds/overlap check."""
    edits = _changes(source, fields, values)
    if not edits:
        return data
    try:
        result = revise_docx(data, edits)
        if result.docx is None or any(not o.applied for o in result.outcomes):
            raise _error("tplDraftUnsafe")
        changed = read_source(result.docx)
        # revise_docx assigns fresh Word IDs that never occur in the original.
        # Never flatten edits by author, timestamp, or relative document order.
        old_ids = {node.get(W + "id") for node in source.root.iter(W + "ins", W + "del")}
        added = [
            node
            for node in changed.root.iter(W + "ins", W + "del")
            if node.get(W + "id") not in old_ids
        ]
        if len(added) != 2 * len(edits):
            raise _error("tplDraftVerify")
        for node in added:
            parent = node.getparent()
            if parent is None or parent.tag != W + "p":
                raise _error("tplDraftVerify")
            if node.tag == W + "ins":
                for child in list(node):
                    node.addprevious(child)
            parent.remove(node)
        draft = _save(data, changed.root)
        checked = read_source(draft)
    except ValueError as exc:
        if str(exc) in {"file_too_large", "expanded_document_too_large"}:
            raise _error("file_too_large") from exc
        raise _error("tplDraftVerify") from exc
    if checked.index.text != changed.index.text or _history(checked) != _history(source):
        raise _error("tplDraftVerify")
    return draft
