"""Beijing Model Studio limits for exact model aliases (not name prefixes)."""

from __future__ import annotations

import re
from collections.abc import Iterable

from pydantic import BaseModel, Field


class ModelLimits(BaseModel):
    context_window: int = Field(gt=0)
    max_input_tokens: int = Field(gt=0)
    max_output_tokens: int = Field(gt=0)


_MILLION = ModelLimits(
    context_window=1_000_000, max_input_tokens=991_808, max_output_tokens=131_072
)
_MILLION_64K = ModelLimits(
    context_window=1_000_000, max_input_tokens=991_808, max_output_tokens=65_536
)
# Ordering is independent from token metadata. A newly validated catalog item
# can be routed without assigning it the limits of a similarly named model.
_PRESETS = (
    "qwen4-max",
    "qwen3.8-max",
    "qwen3.7-max",
    "qwen3-max",
    "qwen3.7-plus",
    "qwen3.6-plus",
    "qwen3.5-plus",
    "qwen3.8-flash",
    "qwen3.7-flash",
    "qwen3.6-flash",
    "qwen3.5-flash",
)
_RANK = {name: index for index, name in enumerate(_PRESETS)}
_TIER = re.compile(r"^qwen(?:\d+(?:\.\d+)*)?-(max|plus)(?:-|$)", re.I)


def company_tier(model: str) -> int:
    match = _TIER.match(model)
    if not match:
        return 2
    return 0 if match[1].lower() == "max" else 1


def company_priority(model: str, default_model: str) -> tuple[int, bool, int]:
    """Prefer the operator's default within its tier, then known versions, then catalog order."""
    return company_tier(model), model != default_model, _RANK.get(model.lower(), len(_RANK))


SPECIFICATIONS = {
    "qwen4-max": _MILLION,
    "qwen3.7-max": _MILLION,
    "qwen3.8-flash": _MILLION,
    "qwen3.7-flash": _MILLION,
    "qwen3.6-flash": _MILLION_64K,
    "qwen3.5-flash": _MILLION_64K,
    "qwen3.7-plus": _MILLION,
    "qwen3.6-plus": _MILLION_64K,
    "qwen3.5-plus": _MILLION_64K,
    "qwen3.8-max": _MILLION,
    "qwen3-max": ModelLimits(
        context_window=262_144, max_input_tokens=258_048, max_output_tokens=65_536
    ),
    "kimi-k2.5": ModelLimits(
        context_window=262_144, max_input_tokens=229_376, max_output_tokens=16_384
    ),
}


def catalog_limits(ids: Iterable[str]) -> dict[str, dict[str, int]]:
    return {key: SPECIFICATIONS[key].model_dump() for key in ids if key in SPECIFICATIONS}
