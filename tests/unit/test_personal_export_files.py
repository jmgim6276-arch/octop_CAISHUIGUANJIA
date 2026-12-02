import asyncio
import hashlib
import json
import os
import threading
import zipfile
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from octop.infra.company_accounts.export_files import (
    private_business_archive_files,
    private_local_workspace_files,
)
from octop.infra.company_accounts.personal_export import export_personal_records
from octop.infra.db.repos.customers import CustomerRepo
from octop.infra.db.repos.personal_export import PersonalExportRepo
from octop.infra.errors import OctopError
from octop.infra.utils.paths import PathLayout
from tests.unit.test_company_membership import membership  # noqa: F401


async def test_business_archive_export_includes_only_owned_records_and_verified_bytes(
    membership,  # noqa: F811
    tmp_path,
):
    repo, _, ids = membership
    paths = PathLayout(tmp_path / "business-home")
    services = SimpleNamespace(db=repo.db, paths=paths)
    customers = CustomerRepo(repo.db)
    for name in ("source", "target"):
        uid = ids[name]
        content = f"{name}-business-file".encode()
        digest = hashlib.sha256(content).hexdigest()
        blob = f"{uid}/{digest}.pdf"
        file = paths.customers_dir / blob
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)
        customers.create("customers", uid, {"name": f"{name}-business-customer"})
        customers.create(
            "items",
            uid,
            {"blob": blob, "sha256": digest, "filename": "业务资料.pdf"},
            source_key=f"qa-upload:{name}",
        )
    uid = ids["source"]
    entries = private_business_archive_files(services, uid)
    assert len(entries) == 1
    path = await export_personal_records(
        PersonalExportRepo(repo.db),
        uid,
        AsyncMock(),
        output_dir=tmp_path / "exports",
        business_files=entries,
    )
    with zipfile.ZipFile(path) as archive:
        records = archive.read("business-records.json").decode()
        assert "source-business-customer" in records
        assert "target-business-customer" not in records
        assert archive.read(entries[0]["archive_path"]) == b"source-business-file"
        assert len(json.loads(archive.read("manifest.json"))["business_files"]) == 1
    entries[0]["source"].write_bytes(b"tampered")
    failed = tmp_path / "failed"
    with pytest.raises(ValueError, match="checksum"):
        await export_personal_records(
            PersonalExportRepo(repo.db),
            uid,
            AsyncMock(),
            output_dir=failed,
            business_files=entries,
        )
    assert list(failed.iterdir()) == []
    other = customers.list_records("items", ids["target"])[0]
    mine = customers.list_records("items", uid)[0]
    customers.update("items", uid, mine["id"], {"blob": other["blob"], "sha256": other["sha256"]})
    with pytest.raises(OctopError, match="outside owner root"):
        private_business_archive_files(services, uid)


async def test_file_copy_does_not_block_loop_and_cancellation_waits_before_cleanup(
    membership,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    repo, _, ids = membership
    started = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()
    main_thread = threading.get_ident()
    finished = []

    def slow_copy(archive, entry, export_repo, user_id):
        assert threading.get_ident() != main_thread
        loop.call_soon_threadsafe(started.set)
        assert release.wait(5), "test did not release the file worker"
        archive.writestr("workspaces/qa.txt", "complete file")
        finished.append(True)

    monkeypatch.setattr(
        "octop.infra.company_accounts.export_files.write_private_workspace_file", slow_copy
    )
    folder = tmp_path / "exports"
    task = asyncio.create_task(
        export_personal_records(
            PersonalExportRepo(repo.db),
            ids["source"],
            AsyncMock(),
            output_dir=folder,
            workspace_files=[{"agent_id": "qa", "archive_path": "workspaces/qa.txt"}],
        )
    )
    try:
        await asyncio.wait_for(started.wait(), 3)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
        assert len(list(folder.iterdir())) == 1
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert finished == [True]
    assert list(folder.iterdir()) == []


def test_private_workspace_inventory_omits_auth_system_and_other_member_files(membership, tmp_path):  # noqa: F811
    repo, repos, ids = membership
    root = tmp_path / "personal-work"
    root.mkdir()
    (root / "report.txt").write_text("personal business file")
    (root / ".env").write_text("secret")
    (root / ".kxcz").mkdir()
    (root / ".kxcz" / "memory.sqlite").write_text("other chat storage")
    repos.agent_repo.create(
        agent_id="mine",
        user_id=ids["source"],
        name="mine",
        config_json=json.dumps({"workspace_dir": str(root)}),
    )
    repos.agent_repo.create(
        agent_id="other",
        user_id=ids["target"],
        name="other",
        config_json=json.dumps({"workspace_dir": str(tmp_path / "other")}),
    )
    services = SimpleNamespace(
        db=repo.db, agent_repo=repos.agent_repo, paths=PathLayout(tmp_path / "home")
    )
    files, unavailable = private_local_workspace_files(services, ids["source"])
    assert [f["source"].name for f in files] == ["report.txt"]
    assert unavailable == []
    repos.thread_repo.insert(
        thread_id="other-used-mine",
        agent_id="mine",
        user_id=ids["target"],
        channel_type="dashboard",
        session_key="other",
    )
    files, unavailable = private_local_workspace_files(services, ids["source"])
    assert files == []
    assert unavailable[0]["reason"] == "shared_workspace_requires_file_provenance"


def test_workspace_overlap_with_another_owner_prevents_bulk_export(membership, tmp_path):  # noqa: F811
    repo, repos, ids = membership
    root = tmp_path / "work"
    (root / "other").mkdir(parents=True)
    (root / "other" / "private.txt").write_text("not mine")
    for name, path in (("source", root), ("target", root / "other")):
        repos.agent_repo.create(
            agent_id=name,
            user_id=ids[name],
            name=name,
            config_json=json.dumps({"workspace_dir": str(path)}),
        )
    services = SimpleNamespace(
        db=repo.db, agent_repo=repos.agent_repo, paths=PathLayout(tmp_path / "home")
    )
    files, unavailable = private_local_workspace_files(services, ids["source"])
    assert files == []
    assert unavailable[0]["reason"] == "workspace_overlaps_another_owner"


async def test_zip_includes_personal_files_and_mapping_but_rejects_new_shared_access(
    membership,  # noqa: F811
    tmp_path,
):
    repo, repos, ids = membership
    root = tmp_path / "private"
    root.mkdir()
    (root / "财税报告.txt").write_text("personal report", encoding="utf-8")
    repos.agent_repo.create(
        agent_id="mine",
        user_id=ids["source"],
        name="mine",
        config_json=json.dumps({"workspace_dir": str(root)}),
    )
    services = SimpleNamespace(
        db=repo.db, agent_repo=repos.agent_repo, paths=PathLayout(tmp_path / "home")
    )
    files, unavailable = private_local_workspace_files(services, ids["source"])
    path = await export_personal_records(
        PersonalExportRepo(repo.db),
        ids["source"],
        AsyncMock(),
        output_dir=tmp_path / "exports",
        workspace_files=files,
        unavailable_workspaces=unavailable,
    )
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["workspace_file_count"] == 1
        assert manifest["workspace_files"][0]["agent_id"] == "mine"
        assert archive.read(manifest["workspace_files"][0]["path"]).decode() == "personal report"
    path.unlink()
    with repo.db.transaction() as c:
        c.execute("UPDATE agents SET is_shared=1 WHERE agent_id='mine'")
    with pytest.raises(OctopError):
        await export_personal_records(
            PersonalExportRepo(repo.db),
            ids["source"],
            AsyncMock(),
            output_dir=tmp_path / "exports",
            workspace_files=files,
        )
    assert list((tmp_path / "exports").iterdir()) == []


async def test_hardlinked_file_is_not_exported_as_private(membership, tmp_path):  # noqa: F811
    repo, repos, ids = membership
    root = tmp_path / "private"
    root.mkdir()
    other = tmp_path / "another-owner.txt"
    other.write_text("do not export")
    os.link(other, root / "linked.txt")
    repos.agent_repo.create(
        agent_id="mine",
        user_id=ids["source"],
        name="mine",
        config_json=json.dumps({"workspace_dir": str(root)}),
    )
    services = SimpleNamespace(
        db=repo.db, agent_repo=repos.agent_repo, paths=PathLayout(tmp_path / "home")
    )
    files, _ = private_local_workspace_files(services, ids["source"])
    with pytest.raises(OctopError):
        await export_personal_records(
            PersonalExportRepo(repo.db),
            ids["source"],
            AsyncMock(),
            output_dir=tmp_path / "exports",
            workspace_files=files,
        )
    assert list((tmp_path / "exports").iterdir()) == []
