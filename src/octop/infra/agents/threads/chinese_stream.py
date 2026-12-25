"""Gate speculative assistant text before it reaches chat, teams, history or channels."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Any

from octop.infra.agents.threads.answer_lead import (
    review_generated_answer,
    review_question,
    sales_summary,
    saved_lead_pending,
)
from octop.infra.agents.threads.business_tables import check_sales_reply
from octop.infra.agents.threads.document_language import (
    localize_comparisons,
    prose_issue,
    visible_prose,
)
from octop.infra.agents.threads.manuscript import public_manuscripts

# Detect even a single letter: providers routinely split a word across many deltas.
# This is only a buffering decision; the full prose policy preserves literal data.
_SUSPECT = re.compile(
    r"[A-Za-zÀ-ÖØ-öø-ÿ\u0370-\u052f\u0590-\u06ff\u0900-\u097f\u3041-\u30ff\uac00-\ud7a3]"
)
_UNCONFIRMED = re.compile(r"[A-Za-z][a-z]{2,}(?:[ \t.,;:!?'-]+[A-Za-z]+)*[ \t.!?]*")
_UNAVAILABLE = "这段回复未能整理为中文，请重试。"


def _assistant_text(data: Any) -> str | None:
    """Read only the newest assistant message, never a tool payload or earlier history."""
    messages = data.get("messages") if isinstance(data, dict) else data
    messages = getattr(messages, "value", messages)  # LangGraph Overwrite
    if not messages:
        return None
    message = messages[-1] if isinstance(messages, (list, tuple)) else messages
    if isinstance(message, dict):
        if (message.get("role") or message.get("type")) not in {"ai", "assistant"}:
            return None
        payload = message.get("data", message)
        content = payload.get("content") if isinstance(payload, dict) else None
    else:
        if getattr(message, "type", None) != "ai":
            return None
        content = getattr(message, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part if isinstance(part, str) else str(part.get("text") or "")
            for part in content
            if isinstance(part, str)
            or (isinstance(part, dict) and part.get("type") in {"text", "output_text"})
        )
    return None


def _new_manuscript(data: Any) -> list[dict[str, str]]:
    """Only the current graph delta can publish a new card, never a snapshot."""
    messages = data.get("messages") if isinstance(data, dict) else data
    if not isinstance(messages, (list, tuple)) or len(messages) != 1:
        return []
    message = messages[0]
    if isinstance(message, dict):
        if (message.get("type") or message.get("role")) not in {"ai", "assistant"}:
            return []
        payload = message.get("data", message)
        return (
            public_manuscripts(payload.get("additional_kwargs"))
            if isinstance(payload, dict)
            else []
        )
    if getattr(message, "type", None) == "ai":
        return public_manuscripts(getattr(message, "additional_kwargs", None))
    return []


def _remaining(sent: str, final: str) -> str:
    """Never replay the Chinese lead-in when the model returns the whole reply again."""
    if final.startswith(sent):
        return final[len(sent) :]
    if sent.startswith(final):
        return ""
    punctuation = " \n\t，。；：！？、,.;:!?"
    lead = sent.strip(punctuation)
    if lead and final.lstrip().startswith(lead):
        tail = final.lstrip()[len(lead) :]
        return tail.lstrip(punctuation) if sent[-1] in punctuation else tail
    return ("\n" if sent and not sent.endswith("\n") else "") + final


async def chinese_reply_stream(
    chunks: AsyncIterator[Any], *, messages: object = None
) -> AsyncIterator[Any]:
    """Stream Chinese immediately; hold a suspected draft until the graph commits.

    The draft and a corrective model call can both emit tokens, including separate
    usage records, before the single authoritative model update. Never initiate a
    second inference here or replay any tool/approval. State belongs to this iterator.
    """
    visible: list[str] = []
    pending: list[str] = []
    first: dict[str, Any] | None = None
    probing = False
    summary = ""
    published: list[dict[str, str]] = []
    review = review_question(messages)

    def finish(final: str | None = None, *, notice: bool = True) -> dict[str, Any] | None:
        nonlocal first, probing
        probing = False
        event = first
        first = None
        sent = "".join(visible)
        visible.clear()
        if event is None:
            return None
        held = "".join(pending)
        text = final if final is not None else sent + held
        text = localize_comparisons(visible_prose(text))
        pending.clear()
        # A broken connection can cut off an English word before it forms a
        # detectable sentence. Never release that incomplete draft as a reply.
        if prose_issue(text) or (final is None and _UNCONFIRMED.fullmatch(held.strip())):
            if not notice:
                return None
            text = _UNAVAILABLE
        if review and final is None:
            if not notice:
                return None
            if text != _UNAVAILABLE:
                text = review_generated_answer(review, text)
        if summary and final is None:
            if not notice:
                return None
            text = check_sales_reply(text, summary)
        tail = _remaining(sent, text)
        return {**event, "content": tail} if tail else None

    async for chunk in chunks:
        if not isinstance(chunk, dict):
            yield chunk
            continue
        kind = chunk.get("type")
        if kind == "token":
            content = chunk.get("content")
            if isinstance(content, str) and content:
                if summary or review:
                    if first is None:
                        first = chunk
                    pending.append(content)
                    continue
                # A verified file card can replace this one lead in the committed
                # answer. Probe at most its first few characters, and release a
                # false match immediately (e.g. 文件已损坏).
                if not visible and (first is None or probing):
                    start = "".join(pending) + content
                    probing, receipt = saved_lead_pending(start)
                    if probing or receipt:
                        if first is None:
                            first = chunk
                        pending.append(content)
                        continue
                    if first is not None:
                        prefix = "".join(pending)
                        visible.append(prefix)
                        pending.clear()
                        yield {**first, "content": prefix}
                        first = None
                if first is not None or "<" in content or _SUSPECT.search(content):
                    if first is None:
                        first = chunk
                    pending.append(content)
                    continue
                visible.append(content)
        elif kind in ("state_update", "state_snapshot"):
            if first is not None or visible:
                final = _assistant_text(chunk.get("data"))
                if final is not None and (tail := finish(final)):
                    yield tail
            if kind == "state_update" and (new := _new_manuscript(chunk.get("data"))):
                published = new
                chunk = {**chunk, "kxcz_deliverables": published}
        elif kind in ("error", "hitl_required", "tool_call_chunk", "tool_result", "done"):
            # Never replace an error or an approval card with a second message.
            if tail := finish(notice=kind == "done"):
                yield tail
            if kind == "done" and published:
                chunk = {**chunk, "kxcz_deliverables": published}
            published = []
            if kind == "tool_result":
                results = chunk.get("messages")
                if not (
                    isinstance(results, list)
                    and len(results) == 1
                    and getattr(results[0], "name", "") == "check_order_capacity"
                    and getattr(results[0], "status", None) == "success"
                ):
                    review = ""
                summary = (
                    sales_summary(results[-1]) if isinstance(results, list) and results else ""
                )
        yield chunk

    if tail := finish():
        yield tail
