"""Gate speculative assistant text before it reaches chat, teams, history or channels."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from octop.infra.agents.middleware.adviser import Turn

from langchain_core.messages import HumanMessage

from octop.infra.agents.threads.advisory_copy import checked_copy, copy_request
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
from octop.infra.agents.threads.user_request import plain_text_task, user_request_text

# Detect even a single letter: providers routinely split a word across many deltas.
# This is only a buffering decision; the full prose policy preserves literal data.
_SUSPECT = re.compile(
    r"[A-Za-zÀ-ÖØ-öø-ÿ\u0370-\u052f\u0590-\u06ff\u0900-\u097f\u3041-\u30ff\uac00-\ud7a3]"
)
_UNCONFIRMED = re.compile(r"[A-Za-z][a-z]{2,}(?:[ \t.,;:!?'-]+[A-Za-z]+)*[ \t.!?]*")
_UNAVAILABLE = "这段回复未能整理为中文，请重试。"
_MISSING_FINAL = "未收到最终答复，请重试。"


def _await_copy(messages: object) -> bool:
    """The gateway sends a bare user dict without the graph's customer history.

    Use the current text only to decide whether to wait; never rewrite a reply
    from this incomplete context. The model update has the full turn and tools.
    """
    last = messages[-1] if isinstance(messages, (list, tuple)) and messages else messages
    if isinstance(last, dict):
        if last.get("role") != "user" or not isinstance(last.get("content"), str):
            return False
        for meta in (last, last.get("additional_kwargs", {}), last.get("metadata", {})):
            if (
                not isinstance(meta, dict)
                or meta.get("octop_inbound_attachments")
                or meta.get("attachments")
                or meta.get("octop_composer_context")
                or meta.get("lc_source") == "summarization"
            ):
                return False
        last = HumanMessage(last["content"])
        if copy_request([last]):
            return True
    if not isinstance(last, HumanMessage):
        return False
    q = user_request_text(last)
    return plain_text_task(last, q) and bool(
        re.search(r"(?:最后一[问步]|收口|收尾).{0,12}(?:一句|压缩)", q)
        or ("不能带走" in q and "验收" in q and re.search("进场|现场核", q))
        or (
            re.search(r"(?:两|2)张.{0,10}表", q)
            and re.search(r"[\d一二两三四五六七八九十百千]\s*[万元]", q)
        )
    )


def _checked_capacity(results: Any) -> bool:
    """A tool update may include parallel results or an Overwrite of prior turns."""
    if not isinstance(results, list):
        return False
    for message in reversed(results):
        if isinstance(message, dict):
            role = message.get("role") or message.get("type")
            name, status = message.get("name"), message.get("status")
        else:
            role = getattr(message, "type", None)
            name, status = getattr(message, "name", None), getattr(message, "status", None)
        if role in ("human", "user"):
            break
        if role == "tool" and name == "check_order_capacity" and status == "success":
            return True
    return False


def _assistant_text(data: Any, *, final_only: bool = False) -> str | None:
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
        if not isinstance(payload, dict) or (final_only and payload.get("tool_calls")):
            return None
        content = payload.get("content")
    else:
        if getattr(message, "type", None) != "ai":
            return None
        if final_only and getattr(message, "tool_calls", None):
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
    chunks: AsyncIterator[Any], *, messages: object = None, adviser: Turn | None = None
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
    # A mixed history ending in a gateway dict must never select the previous user.
    raw_user = isinstance(messages, (list, tuple)) and messages and isinstance(messages[-1], dict)
    draft_request = "" if raw_user else copy_request(messages)
    retry_needed = _await_copy(messages)
    await_commit = retry_needed
    committed = False

    def finish(final: str | None = None, *, notice: bool = True) -> dict[str, Any] | None:
        nonlocal first, probing, retry_needed
        probing = False
        event = first
        first = None
        sent = "".join(visible)
        visible.clear()
        if await_commit and final is None:
            if notice and retry_needed and not committed and not published:
                retry_needed = False
                return {"type": "token", "node": "model", "content": _MISSING_FINAL}
            return None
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
        if draft_request and final is None:
            if not notice:
                return None
            text = checked_copy(draft_request, text)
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
        if adviser is not None and adviser.active:
            # Planning, drafts, reviews and repairs share one model node. Publish
            # only the authoritative graph update, never a speculative delta.
            await_commit = True
            if kind in ("reasoning", "thinking", "reasoning_token"):
                continue
        if kind == "token":
            content = chunk.get("content")
            if isinstance(content, str) and content:
                if await_commit:
                    if adviser is not None and adviser.active:
                        retry_needed = True
                    # An interrupted turn must not fall back to a speculative draft.
                    if first is None:
                        first = chunk
                    continue
                if summary or review or draft_request:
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
            if await_commit:
                if (
                    not committed
                    and kind == "state_update"
                    and chunk.get("node", "model") == "model"
                ):
                    final = _assistant_text(chunk.get("data"), final_only=True)
                    if final:
                        first = first or {"type": "token", "node": "model"}
                        if tail := finish(final):
                            yield tail
                            committed = True
            elif first is not None or visible:
                final = _assistant_text(chunk.get("data"))
                if final is not None and (tail := finish(final)):
                    yield tail
            if kind == "state_update" and (new := _new_manuscript(chunk.get("data"))):
                published = new
                chunk = {**chunk, "kxcz_deliverables": published}
        elif kind in (
            "error",
            "hitl_required",
            "approval_required",
            "interrupt",
            "tool_call_chunk",
            "tool_result",
            "done",
        ):
            # Never replace an error or an approval card with a second message.
            if kind in ("error", "hitl_required", "approval_required", "interrupt"):
                retry_needed = False
            if tail := finish(notice=kind == "done"):
                yield tail
            if kind == "done":
                retry_needed = False
            if kind == "done" and published:
                chunk = {**chunk, "kxcz_deliverables": published}
            published = []
            if kind == "tool_result":
                results = chunk.get("messages")
                await_commit = await_commit or _checked_capacity(results)
                review = ""
                summary = (
                    sales_summary(results[-1]) if isinstance(results, list) and results else ""
                )
        yield chunk

    if tail := finish():
        yield tail
