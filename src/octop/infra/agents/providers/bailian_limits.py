"""Beijing Model Studio limits for exact model aliases (not name prefixes)."""

from __future__ import annotations

from collections.abc import Iterable

from pydantic import BaseModel, Field


class ModelLimits(BaseModel):
    context_window: int = Field(gt=0)
    max_input_tokens: int = Field(gt=0)
    max_output_tokens: int = Field(gt=0)


_MILLION = ModelLimits(
    context_window=1_000_000, max_input_tokens=991_808, max_output_tokens=131_072
)
SPECIFICATIONS = {
    "qwen3.8-flash": _MILLION,
    "qwen3.7-plus": _MILLION,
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
