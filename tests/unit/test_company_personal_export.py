from __future__ import annotations

import asyncio
import json
import sqlite3
import tempfile
import threading
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from octop.config import OctopConfig
from octop.infra.company_accounts.export_history import PersonalHistoryReader
from octop.infra.company_accounts.personal_export import (
    PreparedPersonalExport,
    export_personal_records,
)
from octop.infra.db.repos.personal_export import PersonalExportRepo
from octop.infra.errors import OctopError
from octop.infra.utils.paths import PathLayout
from tests.unit.test_company_membership import membership  # noqa: F401


async def test_cancelled_download_waits_for_copy_and_removes_unreported_file(tmp_path, monkeypatch):
    temporary = tempfile.TemporaryDirectory(dir=tmp_path)
    source = Path(temporary.name) / "records.zip"
    source.write_bytes(b"fictional archive")
    prepared = PreparedPersonalExport(source, temporary)
    destination = tmp_path / "download.zip"
    started = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()

    def slow_save():
        loop.call_soon_threadsafe(started.set)
        assert release.wait(5)
        destination.write_bytes(source.read_bytes())
        return destination

    monkeypatch.setattr(prepared, "save_download", slow_save)

    async def download():
        try:
            return await prepared.save_download_safely()
        finally:
            prepared.cleanup()

    task = asyncio.create_task(download())
    try:
        await asyncio.wait_for(started.wait(), 3)
        for _ in range(2):
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done()
            assert source.exists()
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert not source.exists()
    assert not destination.exists()


def prepare(scenario):
    repo, repos, ids = scenario
    for name in ("source", "target"):
        repos.agent_repo.create(
            agent_id=name,
            user_id=ids[name],
            name=name,
            config_json='{"api_key":"never-export-provider-secret"}',
        )
        repos.thread_repo.insert(
            thread_id=name,
            agent_id="source",
            user_id=ids[name],
            channel_type="web",
            session_key=name,
        )
    return PersonalExportRepo(repo.db), ids


def test_desktop_export_copy_keeps_download_after_temp_cleanup(tmp_path, monkeypatch):
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    monkeypatch.setattr(
        "octop.infra.company_accounts.personal_export.downloads_dir", lambda: downloads
    )
    temporary = tempfile.TemporaryDirectory(dir=tmp_path)
    source = Path(temporary.name) / "records.zip"
    source.write_bytes(b"test-records")
    prepared = PreparedPersonalExport(source, temporary)
    first = prepared.save_download()
    second = prepared.save_download()
    prepared.cleanup()
    assert first != second
    assert first.parent == downloads
    assert first.read_bytes() == second.read_bytes() == b"test-records"
    assert not source.exists()


async def test_export_uses_thread_owner_even_when_both_users_chat_with_same_agent(
    membership,  # noqa: F811
    tmp_path,
):
    repo, ids = prepare(membership)
    with repo.db.transaction() as c:
        c.execute(
            "UPDATE threads SET artifacts=? WHERE thread_id='source'",
            (json.dumps([{"path": "outbound/本人报告.pdf", "agent_id": "source"}]),),
        )
        c.execute(
            "UPDATE threads SET artifacts=? WHERE thread_id='target'",
            (json.dumps(["outbound/other-user-private.pdf"]),),
        )
    read = AsyncMock(return_value=[{"role": "user", "content": "my-private-chat"}])
    path = await export_personal_records(repo, ids["source"], read, output_dir=tmp_path / "exports")
    read.assert_awaited_once_with("source", "source")
    with zipfile.ZipFile(path) as archive:
        combined = b"".join(archive.read(name) for name in archive.namelist()).decode()
        assert "never-export-provider-secret" not in combined
        assert "password_hash" not in combined
        assert "target" not in combined
        assert "my-private-chat" in combined
        assert "本人报告.pdf" in combined
        assert "other-user-private.pdf" not in combined
        assert json.loads(archive.read("manifest.json"))["attachment_reference_count"] == 1
        assert json.loads(archive.read("conversations/000001.json"))["artifacts"] == [
            {"path": "outbound/本人报告.pdf", "agent_id": "source"}
        ]
        assert json.loads(archive.read("manifest.json"))["workspace_files_included"] is False
        assert json.loads(archive.read("profile.json"))["id"] == ids["source"]


async def test_export_aborts_and_removes_partial_archive_on_history_failure(membership, tmp_path):  # noqa: F811
    repo, ids = prepare(membership)
    folder = tmp_path / "exports"
    with pytest.raises(RuntimeError, match="unavailable"):
        await export_personal_records(
            repo,
            ids["source"],
            AsyncMock(side_effect=RuntimeError("unavailable")),
            output_dir=folder,
        )
    assert list(folder.iterdir()) == []


async def test_personal_history_reads_stopped_expert_from_configured_store(membership, tmp_path):  # noqa: F811
    from unittest.mock import Mock

    from langchain_core.messages import HumanMessage
    from langgraph.checkpoint.base import empty_checkpoint
    from octop_memory.storage.backends.sqlite_checkpoint import CompactSqliteSaver

    repo, ids = prepare(membership)
    _, repos, _ = membership
    path = tmp_path / "configured-memory.sqlite"
    with repo.db.transaction() as c:
        c.execute(
            "UPDATE agents SET last_state='stopped',config_json=? WHERE agent_id='source'",
            (json.dumps({"memory": {"backend": {"type": "sqlite", "db_path": str(path)}}}),),
        )
    with sqlite3.connect(path) as conn:
        saver = CompactSqliteSaver(conn)
        checkpoint = empty_checkpoint()
        checkpoint["channel_values"] = {
            "messages": [HumanMessage(content="stopped expert history")]
        }
        saver.put(
            {"configurable": {"thread_id": "source", "checkpoint_ns": ""}},
            checkpoint,
            {"source": "input", "step": 0, "parents": {}},
            {},
        )
    services = SimpleNamespace(
        db=repo.db, agent_repo=repos.agent_repo, paths=PathLayout(tmp_path), config=OctopConfig()
    )
    archive = SimpleNamespace(
        store=SimpleNamespace(segments=Mock(return_value=[])),
        messages=SimpleNamespace(projection_status=Mock(return_value="pending")),
    )
    reader = PersonalHistoryReader(services, archive, ids["source"])
    messages = await reader.read("source", "source")
    assert messages[0]["data"]["content"] == "stopped expert history"
    membership_repo, _, _ = membership
    original_config = repos.agent_repo.get("source").config_json
    membership_repo.accept_invite("digest", ids["source"], now=1001)
    membership_repo.transfer(
        "digest", ids["source"], now=1002, archive_confirmed=True, offline_confirmed=True
    )
    assert await reader.read("source", "source") == messages
    assert repos.agent_repo.get("source").config_json == original_config
    membership_repo.exit_team(
        ids["source"],
        change_id="export-exit",
        expected_version=1,
        new_account_id="unused",
        now=1003,
        offline_confirmed=True,
    )
    assert await reader.read("source", "source") == messages
    assert repos.agent_repo.get("source").config_json == original_config
    with pytest.raises(OctopError):
        await reader.read("source", "target")


async def test_export_rechecks_identity_and_thread_ownership_after_await(membership, tmp_path):  # noqa: F811
    repo, ids = prepare(membership)

    async def changed(_agent, _thread):
        with repo.db.transaction() as c:
            c.execute("UPDATE threads SET user_id=? WHERE thread_id='source'", (ids["target"],))
        return [{"content": "must-not-be-returned"}]

    with pytest.raises(OctopError):
        await export_personal_records(repo, ids["source"], changed, output_dir=tmp_path / "exports")
    assert list((tmp_path / "exports").iterdir()) == []
    with repo.db.transaction() as c:
        c.execute("UPDATE users SET disabled=1 WHERE id=?", (ids["source"],))
    assert repo.inventory(ids["source"]) is None
