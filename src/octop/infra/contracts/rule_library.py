"""Read-only local examples and account-private literal checks for the contract desk."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from octop.infra.content.catalog import ContentError
from octop.infra.content.storage import atomic_json, content_lock
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.utils.ulid import new_ulid

from .index import DocumentIndex, Paragraph
from .scan import _RULES, scan

if TYPE_CHECKING:
    from .service import ContractService

Record = dict[str, Any]
Level = Literal["A", "B", "C"]
Phrase = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[^\x00-\x1f]+$")]
# Short, human-readable examples, not the match expressions. This list contains only
# the local checks. Never include licensed content or a customer's previous findings.
_EXAMPLES = {
    "payment": {
        "payment": "及时支付货款",
        "advance": "全额预付",
        "blanks": "金额：____元",
    },
    "delivery": {
        "acceptance": "及时验收",
        "deemed": "未提出异议视为验收合格",
    },
    "notice": {"reply": "及时答复"},
    "termination": {"termination": "甲方有权随时解除合同"},
    "liability": {
        "exemption": "概不负责",
        "penalty": "按日收取违约金",
    },
    "dispute": {"dispute": "仲裁或者诉讼"},
    "other": {"appendix": "详见附件一"},
    "invoice": {
        "recipient": "支付至第三方账户",
        "invoice_party": "由第三方开具发票",
        "invoice": "开具发票",
        "overseas": "向境外公司支付",
    },
    "tax": {
        "levy": "全部税费由乙方承担",
        "price_tax": "价税未分离",
        "prices": "备案合同仅供",
        "related": "关联企业协商定价",
    },
}


class RuleCard(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    group: Literal[
        "payment",
        "delivery",
        "liability",
        "governance",
        "ip",
        "compliance",
        "equity",
        "termination",
        "notice",
        "dispute",
        "confidentiality",
        "other",
        "invoice",
        "tax",
    ]
    code: str = Field(default="", max_length=40, pattern=r"^[A-Za-z0-9_-]*$")
    title: Phrase
    triggers: list[Phrase] = Field(default_factory=list, max_length=8)
    reason: str = Field(default="", max_length=1000)
    level: Level = "B"
    level_b: Level | None = None
    scope: str = Field(default="", max_length=120, pattern=r"^[^\x00-\x1f]*$")
    clause: str = Field(default="", max_length=8000)
    reference: str = Field(default="", max_length=1000)
    suggestion: str = Field(default="", max_length=1000, pattern=r"^[^\x00-\x1f]*$")
    enabled: bool = True

    @model_validator(mode="after")
    def check_content(self) -> RuleCard:
        if not self.triggers and not self.clause:
            raise ValueError("missing_clause")
        if self.triggers and not self.reason:
            raise ValueError("missing_reason")
        return self

    @property
    def source(self) -> str:
        return "tax" if self.group in {"invoice", "tax"} else "general"


class _Item(RuleCard):
    id: str = Field(pattern=r"^[0-9A-HJKMNP-TV-Z]{26}$")
    version: str

    def public(self) -> Record:
        return {**self.model_dump(), "builtin": False, "source": self.source}


_LIMIT = 300


class _Store(BaseModel):
    owner: int
    items: list[_Item] = Field(default_factory=list, max_length=_LIMIT)


def _invalid(reason: str, status: int = 422) -> OctopError:
    return OctopError(ErrorCode.CONTRACT_INVALID, reason, status=status, details={"reason": reason})


def _builtins() -> list[Record]:
    result = []
    for group, examples in _EXAMPLES.items():
        for key, example in examples.items():
            rule = _RULES[key]
            result.append(
                {
                    "id": key,
                    "code": "",
                    "builtin": True,
                    "enabled": True,
                    "group": group,
                    "source": rule.source,
                    "title": rule.title,
                    "triggers": [example],
                    "level": rule.level,
                    "level_b": None,
                    "reason": rule.reason,
                    "suggestion": rule.suggestion,
                    "scope": "",
                    "clause": "",
                    "reference": "",
                    "version": "",
                }
            )
    return result


def _append_matches(
    items: list[_Item], index: DocumentIndex, mode: str, stance: str, findings: list[Record]
) -> None:
    # Previously detected ranges have priority. Prefer the longest literal at a
    # given position. Newer entries win ties, never generating two edits for one span.
    phrases: dict[str, _Item] = {}
    for rule in items:
        if rule.enabled and mode in ("all", rule.source) and rule.scope in index.text:
            for text in rule.triggers:
                phrases.setdefault(text, rule)
    if not phrases:
        return
    pattern = re.compile("|".join(re.escape(s) for s in sorted(phrases, key=len, reverse=True)))
    occupied: dict[int, list[tuple[int, int]]] = {}
    for item in findings:
        occupied.setdefault(item["paragraph"], []).append((item["start"], item["end"]))
    for number, paragraph in enumerate(index.paragraphs):
        text = paragraph.text
        offset = 0
        for start, end in [*sorted(occupied.get(number, [])), (len(text), len(text))]:
            for hit in pattern.finditer(text, offset, start):
                if len(findings) >= 500:
                    raise ValueError("too_many_findings")
                rule = phrases[hit.group()]
                level = rule.level
                if rule.level_b and stance != "甲方":
                    level = rule.level_b if stance == "乙方" else min(level, rule.level_b)
                findings.append(
                    {
                        "id": f"personal-{rule.id}-{number}-{hit.start()}",
                        "source": rule.source,
                        "level": level,
                        "title": rule.title,
                        "reason": rule.reason,
                        "quote": hit.group(),
                        "suggestion": rule.suggestion,
                        "paragraph": number,
                        "start": hit.start(),
                        "end": hit.end(),
                    }
                )
            offset = max(offset, end)
    findings.sort(key=lambda f: (f["paragraph"], f["start"]))


class RuleLibrary:
    """One small atomic catalog per account. No path is derived from an API parameter."""

    def __init__(self, contracts: ContractService):
        self.uid = contracts.uid
        self.path = contracts.root.with_name("contract-rules") / "library.json"
        if self.path.resolve() != self.path:
            raise OctopError(ErrorCode.NOT_FOUND, "not found")

    def _read(self) -> _Store:
        try:
            store = _Store.model_validate_json(self.path.read_bytes())
        except FileNotFoundError:
            return _Store(owner=self.uid)
        except ValidationError as exc:
            raise _invalid("rulesUnreadable", 409) from exc
        if store.owner != self.uid:
            raise OctopError(ErrorCode.NOT_FOUND, "not found")
        return store

    def list_rules(self) -> list[Record]:
        return [item.public() for item in self._read().items] + _builtins()

    def change(self, card: RuleCard | None, key: str = "", version: str = "") -> list[Record]:
        if key in _RULES:
            raise OctopError(ErrorCode.FORBIDDEN, "read only")
        try:
            with content_lock(self.path.parent):
                store = self._read()
                if key:
                    old = next((r for r in store.items if r.id == key), None)
                    if old is None:
                        raise OctopError(ErrorCode.NOT_FOUND, "not found")
                    if old.version != version:
                        raise _invalid("stale_version", 409)
                    store.items.remove(old)
                if card:
                    if len(store.items) >= _LIMIT:
                        raise _invalid("rulesFull")
                    item = _Item(**card.model_dump(), id=key or new_ulid(), version=new_ulid())
                    store.items.insert(0, item)
                atomic_json(self.path, store.model_dump())
        except ContentError as exc:
            raise _invalid("stale_version", 409) from exc
        return [item.public() for item in store.items] + _builtins()

    def import_templates(self, cards: list[RuleCard]) -> int:
        """Seed only explicitly supplied private clause text. Never enable triggers here."""
        try:
            with content_lock(self.path.parent):
                store = self._read()
                codes = {item.code for item in store.items if item.code}
                known = {(item.title, item.clause) for item in store.items}
                before = len(store.items)
                for card in cards:
                    pair = (card.title, card.clause)
                    if card.code in codes or pair in known:
                        continue
                    if len(store.items) >= _LIMIT:
                        raise _invalid("rulesFull")
                    store.items.append(
                        _Item(
                            id=new_ulid(),
                            version=new_ulid(),
                            code=card.code,
                            group=card.group,
                            title=card.title,
                            clause=card.clause,
                        )
                    )
                    known.add(pair)
                    if card.code:
                        codes.add(card.code)
                if len(store.items) > before:
                    atomic_json(self.path, store.model_dump())
                return len(store.items) - before
        except ContentError as exc:
            raise _invalid("stale_version", 409) from exc

    def apply(self, index: DocumentIndex, mode: str, stance: str, findings: list[Record]) -> None:
        _append_matches(self._read().items, index, mode, stance, findings)

    def test(self, text: str, key: str = "", draft: RuleCard | None = None) -> list[Record]:
        """Preview unsaved text without persisting it or invoking any licensed checks."""
        if not text.strip():
            raise _invalid("invalid_change")
        paragraphs = []
        offset = 0
        for line in text.split("\n"):
            paragraphs.append(Paragraph("", offset, line))
            offset += len(line) + 1
        index = DocumentIndex("", text, tuple(paragraphs))
        try:
            if draft:
                preview = _Item(**draft.model_dump(), id=new_ulid(), version="")
                preview.enabled = True
                hits: list[Record] = []
                _append_matches([preview], index, "all", "中立", hits)
                return hits
            if key and key not in _RULES:
                raise OctopError(ErrorCode.NOT_FOUND, "not found")
            hits = scan(index, "all", "中立")
            if key:
                return [hit for hit in hits if hit["id"].startswith(key + "-")]
            self.apply(index, "all", "中立", hits)
            return hits
        except ValueError as exc:
            raise _invalid("too_many_findings") from exc
