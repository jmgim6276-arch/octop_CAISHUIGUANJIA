import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.base import empty_checkpoint
from octop_memory.storage.backends.sqlite_checkpoint import CompactSqliteSaver

from octop.infra.history.reader import export_messages
from octop.infra.history.stored_checkpoint import sqlite_checkpoint_snapshot


@pytest.mark.parametrize("compact", [False, True])
def test_reads_existing_checkpoint_without_writes_or_expert_start(tmp_path, compact):
    path = tmp_path / "memory.sqlite"
    with sqlite3.connect(path) as conn:
        saver = CompactSqliteSaver(conn, compact=compact)
        checkpoint = empty_checkpoint()
        checkpoint["channel_values"] = {
            "messages": [HumanMessage(content="private conversation")],
            "skills_metadata": "x" * 1000,
        }
        saved = saver.put(
            {"configurable": {"thread_id": "mine", "checkpoint_ns": ""}},
            checkpoint,
            {"source": "input", "step": 0, "parents": {}},
            {},
        )
    before = path.read_bytes()
    messages, config = sqlite_checkpoint_snapshot(path, "mine")
    assert messages[0]["data"]["content"] == "private conversation"
    assert config["configurable"]["checkpoint_id"] == saved["configurable"]["checkpoint_id"]
    assert path.read_bytes() == before
    with pytest.raises(ValueError, match="different conversation"):
        sqlite_checkpoint_snapshot(path, "other", {"checkpoint_config": saved})
    with pytest.raises(ValueError, match="unavailable"):
        sqlite_checkpoint_snapshot(path, "missing")
    assert path.read_bytes() == before


def test_missing_store_is_not_created(tmp_path):
    path = tmp_path / "missing.sqlite"
    with pytest.raises(sqlite3.OperationalError):
        sqlite_checkpoint_snapshot(path, "mine")
    assert not path.exists()


async def test_legacy_export_pages_through_storage_reader_without_loading_expert():
    archive = SimpleNamespace(
        store=SimpleNamespace(segments=Mock(return_value=[])),
        messages=SimpleNamespace(projection_status=Mock(return_value="pending")),
    )
    registry = SimpleNamespace(get_agent=Mock(side_effect=AssertionError("must not load expert")))
    messages = [{"role": "user", "content": str(index)} for index in range(1001)]
    config = {"configurable": {"thread_id": "mine", "checkpoint_ns": "", "checkpoint_id": "pinned"}}
    reader = AsyncMock(return_value=(messages, config))
    result = await export_messages(archive, registry, "expert", "mine", checkpoint_reader=reader)
    assert result == messages
    assert reader.await_count == 2
    assert reader.await_args_list[1].args == ("expert", "mine", {"checkpoint_config": config})
    registry.get_agent.assert_not_called()
