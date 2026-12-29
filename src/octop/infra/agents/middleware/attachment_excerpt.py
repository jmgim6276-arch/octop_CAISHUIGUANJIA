"""Project local attachment text into the current model request, never into history."""

from __future__ import annotations

import asyncio
import weakref
from collections.abc import Awaitable, Callable
from pathlib import PurePosixPath
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import HumanMessage
from octop_harness.config import HarnessAgentConfig
from octop_harness.middleware.runtime import runtime_config
from octop_harness.security.models import PiiStrategy

from octop.infra.agents.middleware.binary_read_guard import BinaryReadGuardMiddleware
from octop.infra.agents.workspace.document_access import DocumentAccess
from octop.infra.agents.workspace.file_policy import WorkspaceFilePolicy
from octop.infra.gateway.media.document_text import (
    DOCUMENT_SUFFIXES,
    extract_document_text,
    format_document_excerpt,
)
from octop.infra.gateway.media.inbound_store import display_name_from_stored
from octop.infra.gateway.process.message_keys import INBOUND_ATTACHMENTS_KEY

_MAX_FILES = 4
_PREVIEW_CHARS = 12_000


def _documents(message: HumanMessage) -> tuple[str, ...]:
    attachments = message.additional_kwargs.get(INBOUND_ATTACHMENTS_KEY)
    if not isinstance(attachments, list):
        return ()
    paths: list[str] = []
    for entry in attachments:
        if not isinstance(entry, dict) or entry.get("kind") != "file":
            continue
        path = entry.get("workspace_path")
        if (
            not isinstance(path, str)
            or not path.startswith("inbound/")
            or len(path) > 1024
            or any(char in path for char in ("\\", ":", "\x00"))
            or any(part in {"", ".", ".."} or part != part.strip() for part in path.split("/"))
            or PurePosixPath(path).suffix.lower() not in DOCUMENT_SUFFIXES
            or path in paths
        ):
            continue
        paths.append(path)
        if len(paths) > _MAX_FILES:
            break
    return tuple(paths)


class AttachmentExcerptMiddleware(AgentMiddleware[Any, Any]):
    def __init__(
        self, read: Callable[[str], Awaitable[bytes]], *, pii_strategy: PiiStrategy | None = None
    ) -> None:
        self._read = read
        self._pii_strategy = pii_strategy
        # Never reuse a filename or model-supplied message ID as a cache key.
        self._cache: dict[
            tuple[str, int, tuple[str, ...]], tuple[weakref.ReferenceType[HumanMessage], str]
        ] = {}

    async def _preview(self, paths: tuple[str, ...]) -> str:
        blocks = []
        selected = paths[:_MAX_FILES]
        for path in selected:
            name = display_name_from_stored(PurePosixPath(path).name)
            try:
                data = await self._read(path)
                text = await asyncio.to_thread(
                    extract_document_text,
                    data,
                    name,
                    limit=4 if path.lower().endswith(".pdf") else 80,
                    max_chars=_PREVIEW_CHARS // len(selected),
                )
            except PermissionError:
                text = "当前权限不允许直接读取此资料，请按原有审批流程处理。"
            except Exception:
                text = "附件暂时无法读取，请检查文件是否可用。"
            blocks.append(format_document_excerpt(name, text, pii_strategy=self._pii_strategy))
        if len(paths) > _MAX_FILES:
            blocks.append("附件预览数量已达上限，其他附件尚未读取。")
        blocks.append(
            "对截断或未预览的附件，优先按上传路径调用 read_file 分段核对。"
            "offset 为跳过的 PDF 页数或全文可见非空行数，从 0 起算。"
            "limit 每次最多 12 页或 200 行。权限不足时不得绕过。"
        )
        return "\n\n".join(blocks)

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        messages = list(request.messages)
        for index in range(len(messages) - 1, -1, -1):
            user = messages[index]
            if isinstance(user, HumanMessage):
                break
        else:
            return await handler(request)
        paths = _documents(user)
        if not paths:
            return await handler(request)
        cfg = runtime_config(request).get("configurable") or {}
        key = str(cfg.get("thread_id") or ""), id(user), paths
        cached = self._cache.get(key)
        if cached and cached[0]() is user:
            excerpt = cached[1]
        else:
            excerpt = await self._preview(paths)
            if len(self._cache) >= 4:
                self._cache.pop(next(iter(self._cache)))
            self._cache[key] = (weakref.ref(user, lambda _: self._cache.pop(key, None)), excerpt)
        content = user.content
        messages[index] = user.model_copy(
            update={
                "content": (
                    content + "\n\n" + excerpt
                    if isinstance(content, str)
                    else [*content, {"type": "text", "text": excerpt}]
                )
            }
        )
        return await handler(request.override(messages=messages))


def document_middleware(
    policy: WorkspaceFilePolicy, config: HarnessAgentConfig, *, local: bool
) -> list[AgentMiddleware[Any, Any]]:
    """Leave the ordinary read approval in front of the actual tool call."""
    if not local or "read_file" in (config.tools_disabled or ()):
        return [BinaryReadGuardMiddleware()]
    protect = config.pii_enabled and {"input", "tool_results"}.intersection(config.pii_surfaces)
    documents = DocumentAccess(policy, pii_strategy=config.pii_strategy if protect else None)
    chain: list[AgentMiddleware[Any, Any]] = [BinaryReadGuardMiddleware(documents)]
    if not (config.interrupt_on or {}).get("read_file"):
        chain.append(
            AttachmentExcerptMiddleware(documents.read, pii_strategy=documents.pii_strategy)
        )
    return chain
