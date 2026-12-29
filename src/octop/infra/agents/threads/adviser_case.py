"""Evidence for a single advisory decision, independent of roles and business vocabulary."""

from __future__ import annotations

import json
import operator
import re
from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext
from typing import Any, Literal

from langchain_core.messages import AnyMessage, HumanMessage, ToolMessage
from pydantic import BaseModel, Field, ValidationError

from octop.infra.agents.threads.user_request import user_request_text

ROLES = {
    "kxcz-growth-advisor": "财税军师，负责经营决策，核算资源约束、收益、代价与改选条件",
    "kxcz-tax-consulting-proposal": "财税咨询方案专家，负责界定事实与待证假设，设计取证、交付和验收",
    "kxcz-sales-coach": "财税销冠，负责帮助沟通对象做知情决定，尊重决定权和停止条件",
}


def scoped_messages(messages: list[AnyMessage]) -> list[AnyMessage]:
    """Never join two customer segments, even when returning to an earlier customer."""
    customer: object = None
    start = len(messages)
    seen = False
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if isinstance(message, HumanMessage):
            current = message.additional_kwargs.get("customer_id") or None
            if seen and (
                customer != current or message.additional_kwargs.get("lc_source") == "summarization"
            ):
                # Do not orphan tool results from the discarded segment.
                return messages[start:]
            seen, customer, start = True, current, index
    return messages


def user_turns(messages: list[AnyMessage], request: object) -> list[str]:
    return [
        text
        for event in messages
        if isinstance(event, HumanMessage) and (text := user_request_text(event, request))
    ][-12:]


def receipts(messages: list[AnyMessage]) -> list[dict[str, str]]:
    """The verifier sees only currently supplied evidence, never hidden tool artifacts."""
    items: list[dict[str, str]] = []
    remaining = 12000
    for event in reversed(messages):
        if isinstance(event, HumanMessage):
            break
        if isinstance(event, ToolMessage) and event.name:
            text = event.text[: min(remaining, 4000)]
            remaining -= len(text)
            items.append({"tool": event.name, "status": event.status, "excerpt": text})
        if remaining <= 0 or len(items) >= 10:
            break
    return items[::-1]


class Source(BaseModel):
    turn: int = Field(ge=1, le=12)
    quote: str = Field(min_length=1, max_length=500)
    status: Literal["有效", "条件", "转述", "撤回"]


class Plan(BaseModel):
    kind: Literal["direct", "decision"]
    objective: str = Field(min_length=1, max_length=400)
    methods: list[str] = Field(default_factory=list, max_length=3)
    facts: list[Source] = Field(default_factory=list, max_length=24)
    checks: list[str] = Field(default_factory=list, max_length=8)
    calculations: list[tuple[str, str, str, str]] = Field(default_factory=list, max_length=20)


class Review(BaseModel):
    decision: Literal["pass", "revise"]
    issues: list[str] = Field(max_length=6)


def decode[T: BaseModel](model: type[T], text: str) -> T | None:
    text = text.strip()
    if text.startswith("\x60\x60\x60") and text.endswith("\x60\x60\x60"):
        text = text[3:-3].removeprefix("json").strip()
    try:
        if len(text) <= 12000:
            return model.model_validate_json(text, strict=False)
    except ValidationError:
        pass
    return None


# Scan whole numeric tokens before validating the supported subset. A malformed
# grouping, a sign or an exponent must never supply several unrelated operands.
_TOKEN = re.compile(r"(?:[+＋\-－−][ \t]*)?[.．]?\d+(?:[.,，．]\d+)*(?:[eE][+-]?\d+)?")
_NUMBER = re.compile(r"[+-]?(?:\d{1,16}|\d{1,3}(?:,\d{3}){1,5})(?:\.\d{1,10})?")
_PUNCTUATION = str.maketrans("＋－−．", "+--.", " \t")
_OPS = {"+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.truediv}


def _grounded_quote(text: str, quote: str) -> bool:
    """Accept an exact occurrence only when neither edge clips a numeric token."""
    start = text.find(quote)
    if start < 0 or not quote.strip():
        return False
    for token in _TOKEN.finditer(text):
        end = start + len(quote)
        if token.start() >= end:
            break
        if token.start() < start < token.end() or token.start() < end < token.end():
            start = text.find(quote, token.end())
            if start < 0:
                return False
    return True


def _operands(sources: list[Source]) -> dict[str, Decimal]:
    values: dict[str, Decimal] = {}
    for fact in sources:
        if fact.status != "有效":
            continue
        for token in _TOKEN.findall(fact.quote):
            literal = token.translate(_PUNCTUATION)
            if _NUMBER.fullmatch(literal):
                plain = literal.replace(",", "")
                if _NUMBER.fullmatch(plain):
                    values[token] = values[plain] = Decimal(plain)
    return values


@dataclass(frozen=True)
class Case:
    plan: Plan
    calculations: tuple[str, ...]
    rejected: int

    @classmethod
    def ground(cls, plan: Plan, turns: list[str], methods: dict[str, str]) -> Case:
        sources = [
            f
            for f in plan.facts
            if f.turn <= len(turns) and _grounded_quote(turns[f.turn - 1], f.quote)
        ]
        allowed = list(dict.fromkeys(name for name in plan.methods if name in methods))
        valid = plan.model_copy(update={"facts": sources, "methods": allowed, "calculations": []})
        # Only source numerals or prior receipts can be operands. No expression evaluator.
        values = _operands(sources)
        results: list[str] = []
        rejected = len(plan.facts) - len(sources)
        with localcontext() as ctx:
            ctx.prec = 28
            for index, (label, left, op, right) in enumerate(plan.calculations, 1):
                try:
                    value = _OPS[op](values[left], values[right])
                except (KeyError, DecimalException):
                    rejected += 1
                    continue
                if not value.is_finite() or abs(value.adjusted()) > 30:
                    rejected += 1
                    continue
                values[f"#{index}"] = value
                results.append(f"#{index} {label[:80]} {left} {op} {right} = {value:f}")
        return cls(valid, tuple(results), rejected)

    def evidence(self) -> dict[str, Any]:
        return {
            "task": self.plan.model_dump(exclude={"calculations", "methods"}),
            "arithmetic_only": self.calculations,
            "discarded": self.rejected,
        }


def data(**fields: object) -> str:
    return json.dumps(fields, ensure_ascii=False, separators=(",", ":"))
