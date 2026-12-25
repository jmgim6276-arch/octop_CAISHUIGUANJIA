"""Short-lived source handles; model-supplied prose can never become a source."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from threading import Lock
from time import monotonic
from uuid import uuid4

from .review import review_citation

Scope = tuple[int, str, str]  # owner, thread, selected customer
_MAX_AGE = 15 * 60
_MAX_SOURCES = 24
_CITATION = re.compile(
    r"《[^《》\n]{2,90}》|第[〇零一二三四五六七八九十百千0-9]{1,12}条"
    r"|(?:公告|财税|税总|税务总局令|国税[发函])\s*[〔【\[]?\d{1,4}.{0,12}?号"
)


@dataclass
class _Document:
    scope: Scope
    data: dict[str, str]
    created: float = field(default_factory=monotonic)
    checks: list[dict[str, str]] = field(default_factory=list)


class CitationJournal:
    """Owned by one private expert runtime, never serialized into a prompt or workspace."""

    def __init__(self) -> None:
        self._docs: dict[str, _Document] = {}
        self._lock = Lock()

    def _expire(self) -> None:
        cutoff = monotonic() - _MAX_AGE
        for token in [k for k, doc in self._docs.items() if doc.created < cutoff]:
            del self._docs[token]

    def remember(self, scope: Scope, data: dict[str, str]) -> str:
        token = uuid4().hex
        with self._lock:
            self._expire()
            if len(self._docs) >= _MAX_SOURCES:
                del self._docs[next(iter(self._docs))]
            self._docs[token] = _Document(scope, data.copy())
        return token

    def review(
        self, scope: Scope, token: str, reference: str, article: str, quote: str, as_of: str
    ) -> dict[str, str]:
        with self._lock:
            self._expire()
            doc = self._docs.get(token)
            if doc is None or doc.scope != scope:
                return {
                    "error": "未找到本次对话的原文或已超过 15 分钟。请重新读取，不能标为已核对。"
                }
            evidence = doc.data
            check = review_citation(
                evidence=evidence, reference=reference, article=article, quote=quote, as_of=as_of
            )
            receipt = {
                "action": "review",
                "source": evidence["source"],
                "title": evidence.get("title", ""),
                "reference": reference,
                "article": article,
                "quote": quote,
                "as_of": as_of,
                **check,
            }
            doc.checks = [*doc.checks[-9:], receipt.copy()]
            return receipt

    def report(self, scope: Scope, text: str) -> str:
        """Match checks only to literal quotations. Never clear a whole report by title."""
        if not _CITATION.search(text):
            return ""
        with self._lock:
            self._expire()
            checks = [c for d in self._docs.values() if d.scope == scope for c in d.checks]
        found: list[str] = []
        indexed: dict[str, list[dict[str, str]]] = {}
        for check in checks:
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", check["as_of"]):
                indexed.setdefault(check["as_of"], []).append(check)
        # Keep the unit of attribution local. A date or quote elsewhere in the file
        # cannot validate a different citation. No network access during delivery.
        for line in text.splitlines():
            # One dated quotation per line keeps a nearby reference or a
            # different reporting period from inheriting an earlier result.
            line = line.strip().removeprefix("- ")
            if len(line) > 1300 or line[:10] not in indexed:
                continue
            for c in indexed[line[:10]]:
                ref, article, quote = c["reference"], c["article"], c["quote"]
                if not (ref and article and quote):
                    continue
                title = ref if ref.startswith("《") else f"《{ref}》"
                if line not in {
                    f"{c['as_of']} {identifier}{article}“{quote}”" for identifier in (title, ref)
                }:
                    continue
                row = f"{line}（{c['source']}）{c['status']}"
                if row not in found:
                    found.append(row)
                if len(found) == 5:
                    break
            if len(found) == 5:
                break
        if found:
            return (
                "引用复核仅对应下列引文，不代表整份文件已核实。其余依据及适用性须人工复核。\n"
                + "\n".join(found)
            )
        return (
            "检测到文件名称、文号或条款，未匹配到本次已复核的直接引文。请核对原文、效力及业务期间。"
        )
