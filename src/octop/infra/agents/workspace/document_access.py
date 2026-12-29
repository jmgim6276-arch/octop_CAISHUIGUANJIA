"""Read only local, user-selected documents under an expert's inbound directory."""

from __future__ import annotations

import asyncio
import os
import stat
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage
from octop_harness.security.models import PiiStrategy

from octop.infra.agents.workspace.file_policy import WorkspaceFilePolicy
from octop.infra.gateway.media.document_text import (
    DOCUMENT_SUFFIXES,
    MAX_DOCUMENT_BYTES,
    extract_document_text,
    format_document_excerpt,
)
from octop.infra.gateway.media.inbound_store import (
    display_name_from_stored,
    resolve_inbound_attachment_path,
)
from octop.infra.gateway.process.message_keys import INBOUND_ATTACHMENTS_KEY


class DocumentAccess:
    def __init__(
        self, policy: WorkspaceFilePolicy, *, pii_strategy: PiiStrategy | None = None
    ) -> None:
        self._policy = policy
        self.pii_strategy = pii_strategy
        self._workspace = policy.workspace

    def _load(self, key: str) -> bytes:
        # Do not use a model-provided absolute path as a host filename. Resolve
        # only stored attachment keys, including in non-virtual workspaces.
        parts = key.split("/")
        if (
            len(parts) < 2
            or parts[0] != "inbound"
            or any(part in {"", ".", ".."} or part != part.strip(" .") for part in parts)
            or any(c in key for c in ("\\", ":", "\0"))
            or Path(key).suffix.lower() not in DOCUMENT_SUFFIXES
        ):
            raise PermissionError
        target = self._workspace.workspace_dir
        for part in parts:
            target = target / part
            if target.is_symlink() or target.is_junction():
                raise PermissionError
        if (
            not target.is_file()
            or target.resolve(strict=True) != target
            or target != Path(self._workspace.resolve_path(key))
            or not self._policy.allowed("read_file", key)
            or not self._policy.allowed(
                "read_file", resolve_inbound_attachment_path(self._workspace, key)
            )
        ):
            raise PermissionError
        with target.open("rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise PermissionError
            return source.read(MAX_DOCUMENT_BYTES + 1)

    async def read(self, key: str) -> bytes:
        return await asyncio.to_thread(self._load, key)

    async def excerpt(self, path: str, args: dict[str, Any], messages: list[Any]) -> str:
        latest = next((m for m in reversed(messages) if isinstance(m, HumanMessage)), None)
        entries = latest.additional_kwargs.get(INBOUND_ATTACHMENTS_KEY) if latest else None
        if not isinstance(entries, list):
            raise PermissionError
        for entry in entries:
            if not isinstance(entry, dict) or entry.get("kind") != "file":
                continue
            key = entry.get("workspace_path")
            if not isinstance(key, str) or not key.startswith("inbound/"):
                continue
            requested = path.replace("\\", "/")
            if requested not in {
                key,
                "/" + key,
                resolve_inbound_attachment_path(self._workspace, key),
            }:
                continue
            data = await self.read(key)
            name = display_name_from_stored(Path(key).name)
            text = await asyncio.to_thread(
                extract_document_text,
                data,
                name,
                start=int(args.get("offset", 0)) + 1,
                limit=int(args.get("limit", 200)),
            )
            return format_document_excerpt(name, text, pii_strategy=self.pii_strategy)
        raise PermissionError
