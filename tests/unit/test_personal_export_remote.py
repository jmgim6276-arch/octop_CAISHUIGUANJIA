import json
import zipfile
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from deepagents.backends.protocol import FileDownloadResponse, LsResult
from octop_harness.backends.cloud_storage_base import CloudStorageBackend
from octop_harness.backends.workspace import remote_workspace_virtual_root

from octop.infra.company_accounts.export_remote import private_cloud_workspace_files
from octop.infra.company_accounts.personal_export import export_personal_records
from octop.infra.db.repos.personal_export import PersonalExportRepo
from octop.infra.errors import OctopError
from octop.infra.utils.paths import PathLayout
from tests.unit.test_company_membership import membership  # noqa: F401


@pytest.mark.parametrize("escape", [False, True])
async def test_private_cloud_export_reads_scoped_bytes_and_rejects_foreign_listing(
    membership,  # noqa: F811
    tmp_path,
    escape,
):
    repo, repos, ids = membership
    repos.agent_repo.create(agent_id="cloud", user_id=ids["source"], name="Cloud")
    paths = PathLayout(tmp_path / "home")
    services = SimpleNamespace(db=repo.db, agent_repo=repos.agent_repo, paths=paths)
    workspace_dir = tmp_path / "cloud"
    root = remote_workspace_virtual_root(workspace_dir)
    backend = MagicMock(spec=CloudStorageBackend)
    backend.ls.return_value = LsResult(
        entries=[
            {
                "path": ("/other-owner/secret.pdf" if escape else root + "/report.pdf"),
                "is_dir": False,
            },
            {"path": root + "/.env", "is_dir": False},
            {"path": root + "/.kxcz", "is_dir": True},
        ]
    )
    backend.download_files.return_value = [
        FileDownloadResponse(
            path=root + "/report.pdf",
            content=b"real remote report",
            error=None,
        )
    ]
    workspace = SimpleNamespace(
        backend=backend, workspace_dir=workspace_dir, system_files_path=".kxcz"
    )
    issue = [{"agent_id": "cloud", "reason": "remote_workspace_requires_backend_export"}]
    if escape:
        with pytest.raises(OctopError, match="escaped workspace"):
            private_cloud_workspace_files(services, ids["source"], lambda _: workspace, issue)
        backend.download_files.assert_not_called()
        return
    entries, remaining = private_cloud_workspace_files(
        services, ids["source"], lambda _: workspace, issue
    )
    assert not remaining and len(entries) == 1
    result = await export_personal_records(
        PersonalExportRepo(repo.db),
        ids["source"],
        AsyncMock(),
        output_dir=tmp_path / "exports",
        workspace_files=entries,
    )
    with zipfile.ZipFile(result) as archive:
        assert archive.read(entries[0]["archive_path"]) == b"real remote report"
    backend.ls.assert_called_once_with(root)
    backend.download_files.assert_called_once_with([root + "/report.pdf"])
    with repo.db.transaction() as connection:
        connection.execute("UPDATE agents SET is_shared=1 WHERE agent_id='cloud'")
    with pytest.raises(OctopError, match="ownership changed"):
        await export_personal_records(
            PersonalExportRepo(repo.db),
            ids["source"],
            AsyncMock(),
            output_dir=tmp_path / "revoked",
            workspace_files=entries,
        )
    assert list((tmp_path / "revoked").iterdir()) == []


def test_cloud_root_collision_never_lists_other_members_storage(membership, tmp_path):  # noqa: F811
    repo, repos, ids = membership
    for name in ("source", "target"):
        repos.agent_repo.create(
            agent_id=name,
            user_id=ids[name],
            name=name,
            config_json=json.dumps({"workspace_dir": str(tmp_path / name / "same-folder")}),
        )
    backend = MagicMock(spec=CloudStorageBackend)
    workspace = SimpleNamespace(backend=backend, workspace_dir=tmp_path / "source" / "same-folder")
    services = SimpleNamespace(
        db=repo.db, agent_repo=repos.agent_repo, paths=PathLayout(tmp_path / "home")
    )
    files, remaining = private_cloud_workspace_files(
        services,
        ids["source"],
        lambda _: workspace,
        [{"agent_id": "source", "reason": "remote_workspace_requires_backend_export"}],
    )
    assert files == []
    assert remaining[0]["reason"] == "remote_workspace_overlaps_another_owner"
    backend.ls.assert_not_called()
