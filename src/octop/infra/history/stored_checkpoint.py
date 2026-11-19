"""Read existing checkpoints without booting an expert or changing storage."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from langchain_core.runnables import RunnableConfig
from octop_memory.storage.backends.sqlite_checkpoint import CompactSqliteSaver

from octop.infra.history.projection import _role, message_inputs


def _checkpoint_config(thread_id: str, anchor: dict[str, Any] | None) -> RunnableConfig:
    raw_config = anchor.get("checkpoint_config") if anchor else None
    config: RunnableConfig = {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}
    if raw_config is not None:
        configurable = raw_config.get("configurable", {})
        if (
            configurable.get("thread_id") != thread_id
            or configurable.get("checkpoint_ns", "") != ""
        ):
            raise ValueError("checkpoint anchor belongs to a different conversation")
        checkpoint_id = configurable.get("checkpoint_id")
        if not isinstance(checkpoint_id, str) or not checkpoint_id:
            raise ValueError("checkpoint anchor requires a pinned checkpoint")
        config["configurable"]["checkpoint_id"] = checkpoint_id
    return config


def _decode_checkpoint(checkpoint: Any) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    if checkpoint is None:
        raise ValueError("stored conversation checkpoint is unavailable")
    raw = checkpoint.checkpoint.get("channel_values", {}).get("messages", [])
    if not isinstance(raw, list):
        raise ValueError("invalid stored messages")
    items = message_inputs(raw)
    if len(items) != len([item for item in raw if _role(item) != "system"]):
        raise ValueError("stored conversation could not be decoded")
    return [json.loads(item.message_json) for item in items], dict(checkpoint.config)


def sqlite_checkpoint_snapshot(
    path: Path, thread_id: str, anchor: dict[str, Any] | None = None
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    config = _checkpoint_config(thread_id, anchor)
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        saver = CompactSqliteSaver(conn=conn)
        # Existing DB only: setup writes DDL and must never run during export.
        saver.is_setup = True
        checkpoint = saver.get_tuple(config)
        return _decode_checkpoint(checkpoint)


def postgres_checkpoint_snapshot(
    dsn: str, thread_id: str, anchor: dict[str, Any] | None = None
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg import connect
    from psycopg.rows import dict_row

    config = _checkpoint_config(thread_id, anchor)
    with connect(dsn, row_factory=dict_row, connect_timeout=10) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET LOCAL search_path TO octop_memory, public")
        conn.execute("SET LOCAL statement_timeout = '30s'")
        # Never call setup: an absent checkpoint schema is an explicit failure.
        return _decode_checkpoint(PostgresSaver(conn).get_tuple(config))
