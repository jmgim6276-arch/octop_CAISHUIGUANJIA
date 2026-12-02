"""App compatibility boundary for the harness API-key detector."""

from __future__ import annotations

from typing import TYPE_CHECKING

from octop_harness.middleware.pii import detect_pii as _harness_detect_pii

if TYPE_CHECKING:
    from langchain.agents.middleware.pii import PIIMatch


def detect_pii(text: str) -> list[PIIMatch]:
    """Keep real keys protected without matching ``sk-`` inside ``risk-``."""
    return [
        match
        for match in _harness_detect_pii(text)
        if not (
            match["type"] in {"openai", "openai_project", "anthropic"}
            and match["start"] > 0
            and (text[match["start"] - 1].isascii())
            and (text[match["start"] - 1].isalnum() or text[match["start"] - 1] == "_")
        )
    ]


def install_detector() -> None:
    """Scope the compatibility fix to this application's Python process."""
    import octop_harness.agent as harness_agent

    harness_agent.detect_pii = detect_pii  # type: ignore[attr-defined]
