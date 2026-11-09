"""Stable source adaptation across v2 archives and legacy checkpoints."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from typing import Any
from urllib.parse import unquote

from octop.infra.customers.service import CustomerArchive, payload, text_content
from octop.infra.history.legacy import checkpoint_wires
from octop.infra.history.reader import export_messages


def normalize_wire(wire: dict[str, Any]) -> dict[str, Any]:
    data = wire.get("data")
    if isinstance(data, dict):
        return {
            **data,
            "role": {"human": "user", "ai": "assistant"}.get(
                str(wire.get("type")), wire.get("type")
            ),
        }
    return wire


async def capture_thread(
    server: Any,
    user_id: int,
    thread_id: str,
    *,
    failures: list[dict[str, str]] | None = None,
    historical: bool = False,
) -> int:
    services = server.services
    archive = CustomerArchive(services)
    thread = services.thread_repo.get(thread_id)
    if thread is None or thread.user_id != user_id or thread.channel_type != "dashboard":
        if historical:
            raise FileNotFoundError("history_unavailable")
        return 0
    rt = server.app_runtime
    if rt is None:
        return 0
    sources: list[tuple[str, dict[str, Any], str]] = []
    history = rt.history_archive
    if history is not None:
        docs = await asyncio.to_thread(history.store.documents, thread_id, "message")
        for doc in docs:
            wire = doc["value"]
            if not isinstance(wire, dict):
                continue
            wire = normalize_wire(wire)
            if wire.get("role") != "user" and doc["status"] == "active":
                continue
            sources.append((doc["id"], wire, doc["status"]))
    if not sources or historical:
        if history is not None:
            wires = await export_messages(history, rt.agent_registry, thread.agent_id, thread_id)
        else:
            wires = await legacy_messages(services, rt, thread.agent_id, thread_id)
        known = {json.dumps(w, ensure_ascii=False, sort_keys=True) for _, w, _ in sources}
        occurrences: dict[str, int] = {}
        for wire in wires:
            if isinstance(wire, dict):
                wire = normalize_wire(wire)
                if json.dumps(wire, ensure_ascii=False, sort_keys=True) in known:
                    continue
                signature = hashlib.sha256(
                    json.dumps(wire, sort_keys=True, ensure_ascii=False).encode()
                ).hexdigest()
                occurrences[signature] = occurrences.get(signature, 0) + 1
                sources.append(
                    (
                        str(wire.get("id") or f"legacy:{signature}:{occurrences[signature]}"),
                        wire,
                        "legacy",
                    )
                )
    count = 0
    workspace = None
    for source_id, wire, status in sources:
        timestamp = wire.get("additional_kwargs", {}).get("checkpoint_ts")
        enabled = archive.settings(user_id).get("enabled_at", 0)
        if not historical and enabled:
            if timestamp is not None and float(timestamp) / 1000 < enabled:
                continue
            if timestamp is None and thread.created_at < enabled:
                continue
        role, text = wire.get("role"), text_content(wire)
        if role not in {"user", "assistant"} or (not text.strip() and not attachment_paths(wire)):
            continue
        digest = hashlib.sha256(text.encode()).hexdigest()
        key = f"message:{thread_id}:{source_id}:{digest}"
        archive.snapshot(
            user_id,
            source_key=key,
            data={
                "kind": "message",
                "text": text,
                "filename": thread.title or thread_id,
                "agent_id": thread.agent_id,
                "thread_id": thread_id,
                "message_id": str(wire.get("id") or source_id),
                "role": role,
                "source_status": status,
                "source_time": thread.last_active,
                "selected_customer_id": wire.get("additional_kwargs", {}).get("customer_id"),
            },
        )
        count += 1
        paths = (
            attachment_paths(wire)
            if role == "user"
            else re.findall(r"\]\((?:sandbox:)?([^\s)]+)\)", text)
        )
        # Submitted attachment hints use workspace-relative paths in message blocks/metadata.
        raw = json.dumps(wire, ensure_ascii=False)
        for item in archive.repo.list_records("items", user_id):
            if (
                item.get("kind") == "upload"
                and item.get("agent_id") == thread.agent_id
                and not item.get("sent")
                and str(item.get("source_path") or "__no_source__") in raw
            ):
                archive.repo.update(
                    "items",
                    user_id,
                    item["id"],
                    {
                        **payload(item),
                        "sent": True,
                        "thread_id": thread_id,
                        "message_id": source_id,
                        "selected_customer_id": wire.get("additional_kwargs", {}).get(
                            "customer_id"
                        ),
                        "status": "pending",
                    },
                )
        for path in paths:
            if path.startswith(("http:", "https:", "#")):
                continue
            try:
                if workspace is None:
                    workspace = await asyncio.to_thread(
                        rt.agent_registry.workspace_for_agent, thread.agent_id
                    )
                await archive.capture_file(
                    user_id,
                    thread.agent_id,
                    thread_id,
                    workspace,
                    unquote(path),
                    kind="upload" if role == "user" else "generated",
                )
            except Exception:
                if failures is not None:
                    failures.append(
                        {"thread_id": thread_id, "path": path, "error": "file_unavailable"}
                    )
                archive.snapshot(
                    user_id,
                    source_key=f"missing:{thread_id}:{path}",
                    data={
                        "kind": "unavailable",
                        "thread_id": thread_id,
                        "agent_id": thread.agent_id,
                        "filename": path,
                        "status": "needs_confirmation",
                        "error": "source_missing",
                    },
                )
        await asyncio.sleep(0)
    return count


async def preview_history(server: Any, user_id: int) -> list[dict[str, Any]]:
    result = []
    services = server.services
    for agent_id, thread_id in services.thread_repo.list_for_user(user_id):
        row = services.thread_repo.get(thread_id)
        if row is None or row.channel_type != "dashboard":
            continue
        agent = services.agent_repo.get(agent_id)
        count = None
        state = "unavailable"
        try:
            rt = server.app_runtime
            if rt.history_archive is not None:
                wires = await export_messages(
                    rt.history_archive, rt.agent_registry, agent_id, thread_id
                )
            else:
                wires = await legacy_messages(services, rt, agent_id, thread_id)
            count = len({path for wire in wires for path in attachment_paths(wire)})
            state = "counted"
        except Exception:
            pass
        result.append(
            {
                "thread_id": thread_id,
                "agent_id": agent_id,
                "agent_name": agent.name if agent else agent_id,
                "title": row.title or thread_id,
                "created_at": row.created_at,
                "last_active": row.last_active,
                "attachment_count": count,
                "attachment_count_state": state,
                "selected": False,
            }
        )
    return result


async def legacy_messages(services: Any, runtime: Any, agent_id: str, thread_id: str) -> list[Any]:
    repo = services.thread_message_repo
    if repo.projection_status(thread_id) == "ready":
        rows = await asyncio.to_thread(repo.range_rows, thread_id, 0, repo.head(thread_id))
        return [json.loads(r.message_json) for r in rows]
    return await checkpoint_wires(runtime.agent_registry.get_agent(agent_id), thread_id)


def attachment_paths(wire: dict[str, Any]) -> list[str]:
    """Read explicit user attachment metadata; never scan a workspace."""
    found: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            path = value.get("workspace_path")
            if isinstance(path, str) and path:
                found.append(path)
            for child in value.values():
                if isinstance(child, (dict, list)):
                    walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(wire)
    extra = wire.get("additional_kwargs") or (wire.get("data") or {}).get("additional_kwargs") or {}
    for entry in extra.get("octop_inbound_attachments", []):
        if isinstance(entry, dict):
            path = entry.get("path") or entry.get("workspace_path")
            if isinstance(path, str) and path:
                found.append(path)
    return list(dict.fromkeys(found))
