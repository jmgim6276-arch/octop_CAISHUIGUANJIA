"""Publish the accepted final expert answer without an extra model call or file tool."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from octop.infra.agents.middleware.thread_artifacts import current_thread_id
from octop.infra.agents.threads.deliverables import TurnDeliverables
from octop.infra.agents.threads.manuscript import manuscript_title
from octop.infra.agents.threads.user_request import user_request_text

if TYPE_CHECKING:
    from octop.infra.evidence.journal import CitationJournal

logger = logging.getLogger(__name__)


class ManuscriptMiddleware(AgentMiddleware[Any, Any]):
    """Outer to ChineseOutputMiddleware, so intermediate translations cannot become files."""

    def __init__(
        self,
        profile: Path,
        agent_id: str,
        *,
        journal: CitationJournal | None = None,
        owner_id: int | None = None,
    ) -> None:
        super().__init__()
        self._profile = profile
        self._agent_id = agent_id
        self._journal = journal
        self._owner_id = owner_id

    def _finish(
        self, request: ModelRequest[Any], response: ModelResponse[Any], thread: str
    ) -> ModelResponse[Any]:
        if (
            not thread
            or "~" in thread
            or request.response_format is not None
            or response.structured_response is not None
            or len(response.result) != 1
            or not isinstance(response.result[0], AIMessage)
        ):
            return response
        reply = response.result[0]
        review_state = reply.additional_kwargs.get("adviser_review")
        if isinstance(review_state, dict) and review_state.get("status") in (
            "incomplete",
            "blocked",
            "unverified",
        ):
            # A diagnostic is never the requested document.
            return response
        if (
            reply.tool_calls
            or reply.invalid_tool_calls
            or reply.response_metadata.get("finish_reason")
            in {"length", "content_filter", "max_tokens", "tool_calls"}
        ):
            return response
        question = customer = ""
        for message in reversed(request.messages):
            if isinstance(message, HumanMessage):
                question = user_request_text(message, request)
                customer = str(message.additional_kwargs.get("customer_id") or "")
                break
            if isinstance(message, ToolMessage):
                # Keep the actual tool receipt (including any explicit format) authoritative.
                if isinstance(message.artifact, dict) and message.artifact.get("kxcz_deliverables"):
                    return response
                if (
                    message.name in {"send_file_to_user", "send_file"}
                    and message.status == "success"
                ):
                    return response
        if not question or not (title := manuscript_title(question, reply.text)):
            return response

        def review(text: str) -> str:
            if self._journal is None or self._owner_id is None:
                return ""
            return self._journal.report((self._owner_id, thread, customer), text)

        try:
            entry = TurnDeliverables(self._profile, thread).manuscript(
                title, reply.text, uuid4().hex, citation_review=review
            )
        except Exception:
            # Do not lose the answer, replay a tool, or announce an unavailable file.
            logger.warning("Unable to create the private expert document", exc_info=True)
            return response
        public = {k: entry[k] for k in ("id", "path", "name", "kind")}
        extra = {
            **reply.additional_kwargs,
            "kxcz_deliverables": [{**public, "producer": self._agent_id}],
        }
        return replace(response, result=[reply.model_copy(update={"additional_kwargs": extra})])

    def wrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], ModelResponse[Any]]
    ) -> ModelResponse[Any]:
        return self._finish(request, handler(request), current_thread_id())

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        response = await handler(request)
        return await asyncio.to_thread(self._finish, request, response, current_thread_id())
