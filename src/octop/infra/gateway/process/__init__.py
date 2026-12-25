"""Gateway message processing — GlobalProcessor and harness turn helpers."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .agent_resolve import harness_workspace_for_agent, media_backend_for_agent
    from .harness_request import (
        build_content,
        build_content_from_message,
        build_harness_request,
        content_from_parts,
    )


def __getattr__(name: str) -> object:
    # Recording an interrupted turn only needs message_keys. Keep model SDKs
    # off that path until a caller actually prepares a harness request.
    if name in {"harness_workspace_for_agent", "media_backend_for_agent"}:
        from . import agent_resolve

        return getattr(agent_resolve, name)
    if name in {
        "build_content",
        "build_content_from_message",
        "build_harness_request",
        "content_from_parts",
    }:
        from . import harness_request

        return getattr(harness_request, name)
    if name == "GlobalProcessor":
        from octop.infra.gateway.process.processor import GlobalProcessor

        return GlobalProcessor
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "GlobalProcessor",
    "build_content",
    "build_content_from_message",
    "build_harness_request",
    "content_from_parts",
    "harness_workspace_for_agent",
    "media_backend_for_agent",
]
