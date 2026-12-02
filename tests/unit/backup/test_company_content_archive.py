"""A restored company snapshot can publish and update using the same trusted identity."""

import base64
import io
import json
import tarfile
from pathlib import Path

import pytest
from tests.unit.test_company_content_client import cache_fixture, release  # noqa: F401
from tests.unit.test_company_content_install import installer_fixture  # noqa: F401
from tests.unit.test_company_content_release import source_fixture  # noqa: F401

from octop.config import DatabaseConfig, OctopConfig
from octop.infra.backup.system_archive import create_system_backup, restore_system_backup
from octop.infra.content.authority import ContentAuthority
from octop.infra.content.catalog import canonical_json, inventory_files
from octop.infra.content.client import ReleaseCache
from octop.infra.content.install import ContentInstaller
from octop.infra.content.release import build_release, key_id, verify_release
from octop.infra.content.runtime import trusted_keys
from octop.infra.content.storage import content_lock, store_path
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import build_shared_services
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.manager import UserManager
from octop.infra.utils.paths import PathLayout


def backup(services, target, **options):
    return create_system_backup(
        paths=services.paths,
        pool=services.db,
        agent_rows=services.agent_repo.list_all(include_disabled=True),
        db_config=DatabaseConfig(),
        dest=target,
        **options,
    )


def restore(services, archive, **options):
    return restore_system_backup(
        archive, paths=services.paths, pool=services.db, db_config=DatabaseConfig(), **options
    )


@pytest.fixture
def authority(tmp_path):
    paths = PathLayout(tmp_path / "authority")
    db = SqlitePool(paths.db)
    run_migrations(db)
    config = OctopConfig(company_auth_mode="authority")
    paths.config.write_bytes(canonical_json({"company_auth_mode": "authority"}))
    services = build_shared_services(db=db, paths=paths, config=config)
    yield services
    db.close()


def publish_first(services, source):
    publisher = ContentAuthority(services, UserManager(services)).publisher
    payload, _ = build_release(source, publisher.signing_key)
    draft = publisher.import_draft(payload)
    publisher.publish_test(draft["id"], draft["revision"], notes="First version")
    publisher.transition("1.0.0", "promote")
    return publisher, draft


def test_authority_restore_keeps_signing_identity_and_can_publish(authority, source, tmp_path):
    publisher, draft = publish_first(authority, source)
    original = publisher.download("1.0.0")
    public = publisher.signing_key.public_key()
    archive = tmp_path / "authority.tar.gz"
    backup(authority, archive)
    publisher.transition("1.0.0", "withdraw")
    restore(authority, archive, offline=True)
    recovered = ContentAuthority(authority, UserManager(authority)).publisher
    assert recovered.download("1.0.0") == original
    assert key_id(recovered.signing_key.public_key()) == key_id(public)
    _, catalog, _ = recovered.draft(draft["id"])
    metadata = catalog.model_dump()
    metadata["version"] = "1.0.1"
    updated = recovered.edit_draft(draft["id"], draft["revision"], metadata=metadata)
    recovered.publish_test(updated["id"], updated["revision"], notes="After restore")
    recovered.transition("1.0.1", "promote")
    payload, envelope = recovered.download("1.0.1")
    verified = verify_release(
        payload, envelope, {key_id(public): public}, app_version="1.0.2", capabilities={"python"}
    )
    assert verified.catalog.version == "1.0.1"


def test_restore_cleans_temporary_tree_with_deep_chinese_resources(
    authority, source, tmp_path, monkeypatch
):
    from octop.infra.backup import system_archive

    publisher, _ = publish_first(authority, source)
    relative = (
        Path("drafts/recovery")
        / ("审计工作底稿" * 10)
        / ("实质性程序" * 12)
        / ("资产明细表" * 12 + ".txt")
    )
    resource = store_path(publisher.root / relative)
    resource.parent.mkdir(parents=True)
    resource.write_bytes(b"required worksheet")
    archive = tmp_path / "deep-resources.tar.gz"
    backup(authority, archive)
    resource.write_bytes(b"changed")
    temporary_roots = []
    original = system_archive.tempfile.TemporaryDirectory

    def tracked_temporary_directory(*args, **kwargs):
        directory = original(*args, **kwargs)
        temporary_roots.append(store_path(Path(directory.name)))
        return directory

    monkeypatch.setattr(system_archive.tempfile, "TemporaryDirectory", tracked_temporary_directory)
    restore(authority, archive, offline=True)
    assert resource.read_bytes() == b"required worksheet"
    assert temporary_roots and all(not root.exists() for root in temporary_roots)


async def test_client_restore_keeps_baselines_trust_and_personal_changes(
    installer, source, cache, tmp_path
):
    key, cache_template = cache
    resource = source / "skills/test-skill/build/runtime.txt"
    resource.parent.mkdir()
    resource.write_bytes(b"required runtime resource")
    metadata = json.loads((source / "catalog.json").read_bytes())
    metadata["files"] = {
        path: entry.model_dump() for path, entry in inventory_files(source).items()
    }
    (source / "catalog.json").write_bytes(canonical_json(metadata))
    cached = ReleaseCache(
        installer.root / "cache",
        cache_template.trusted_keys,
        app_version="1.0.2",
        capabilities={"python"},
    )
    first = release(source, key, cached)
    await installer.apply(first, 1)
    agent_id = installer.state()["users"]["1"]["experts"]["tax-expert"]["agent_id"]
    workspace = installer.manager.workspace_for_agent(agent_id)
    await workspace.aupload_bytes("skills/测试技能/SKILL.md", b"my personal skill")
    await workspace.aupload_bytes("inbound/private.txt", b"private document")
    public = key.public_key()
    original_trust = tmp_path / "external-trust.json"
    original_trust.write_bytes(
        canonical_json(
            {
                "format": 1,
                "keys": {key_id(public): base64.b64encode(public.public_bytes_raw()).decode()},
            }
        )
    )
    installer.services.paths.config.write_bytes(
        canonical_json(
            {"company_auth_mode": "client", "company_content_trust_file": str(original_trust)}
        )
    )
    archive = tmp_path / "client.tar.gz"
    backup(installer.services, archive)
    await installer.apply(release(source, key, cached, "1.0.1", b"new"), 1, baseline_release=first)
    await workspace.aupload_bytes("inbound/private.txt", b"changed after snapshot")
    await workspace.adelete("skills/测试技能/build/runtime.txt")
    restore(installer.services, archive, offline=True)
    recovered = ContentInstaller(installer.services, installer.manager)
    assert recovered.packages.version() == "1.0.0"
    assert recovered.state()["users"]["1"]["version"] == "1.0.0"
    assert (
        await workspace.adownload_bytes("skills/测试技能/build/runtime.txt")
        == b"required runtime resource"
    )
    assert cached.load("1.0.0").catalog.version == "1.0.0"
    config = json.loads(installer.services.paths.config.read_bytes())
    assert not Path(config["company_content_trust_file"]).is_absolute()
    assert set(
        trusted_keys(installer.services.paths.root / config["company_content_trust_file"])
    ) == {key_id(public)}
    result = await recovered.apply(
        release(source, key, cached, "1.0.2", b"next"), 1, baseline_release=first
    )
    assert result["personal_copies"] == 1
    assert await workspace.adownload_bytes("skills/测试技能/SKILL.md") == b"my personal skill"
    assert await workspace.adownload_bytes("inbound/private.txt") == b"private document"


@pytest.mark.parametrize("omitted", ["include_workspaces", "include_skill_packages"])
async def test_partial_company_backup_is_rejected(installer, source, cache, tmp_path, omitted):
    key, cached = cache
    await installer.apply(release(source, key, cached), 1)
    target = tmp_path / "backup.tar.gz"
    with pytest.raises(OctopError) as error:
        backup(installer.services, target, **{omitted: False})
    assert error.value.code == ErrorCode.COMPANY_CONTENT_BACKUP_INCOMPLETE
    assert not target.exists()


def test_live_restore_rejected_before_database_changes(authority, source, tmp_path):
    publish_first(authority, source)
    archive = tmp_path / "backup.tar.gz"
    backup(authority, archive)
    sentinel = authority.user_repo.create(username="keep-me", role="admin")
    with pytest.raises(OctopError) as error:
        restore(authority, archive)
    assert error.value.code == ErrorCode.COMPANY_CONTENT_RESTORE_OFFLINE
    assert authority.user_repo.get(sentinel).username == "keep-me"


def test_corrupt_content_restore_rejected_before_database_changes(authority, source, tmp_path):
    publish_first(authority, source)
    archive = tmp_path / "backup.tar.gz"
    backup(authority, archive)
    altered = tmp_path / "altered.tar.gz"
    with tarfile.open(archive, "r:gz") as original, tarfile.open(altered, "w:gz") as changed:
        for member in original.getmembers():
            data = original.extractfile(member).read() if member.isfile() else None
            if member.name == "company-content/company-content-authority/state.json":
                data = b"{}"
                member.size = len(data)
            changed.addfile(member, io.BytesIO(data) if data is not None else None)
    sentinel = authority.user_repo.create(username="keep-me", role="admin")
    with pytest.raises(OctopError) as error:
        restore(authority, altered, offline=True)
    assert error.value.code == ErrorCode.COMPANY_CONTENT_BACKUP_INCOMPLETE
    assert authority.user_repo.get(sentinel).username == "keep-me"


def test_publishing_and_backup_cannot_overlap(authority, source, tmp_path):
    publisher, _ = publish_first(authority, source)
    target = tmp_path / "busy.tar.gz"
    with content_lock(publisher.root), pytest.raises(OctopError) as error:
        backup(authority, target)
    assert error.value.code == ErrorCode.COMPANY_CONTENT_BUSY
    assert not target.exists()


async def test_unreadable_company_workspace_does_not_produce_partial_backup(
    installer, source, cache, tmp_path, monkeypatch
):
    from octop.infra.backup import system_archive

    key, cached = cache
    await installer.apply(release(source, key, cached), 1)
    add_dir = system_archive._add_dir

    def fail_workspace(archive, root, name, **kwargs):
        if name.startswith("workspaces/"):
            raise OSError("unreadable workspace")
        return add_dir(archive, root, name, **kwargs)

    monkeypatch.setattr(system_archive, "_add_dir", fail_workspace)
    target = tmp_path / "partial.tar.gz"
    with pytest.raises(OctopError) as error:
        backup(installer.services, target)
    assert error.value.code == ErrorCode.COMPANY_CONTENT_BACKUP_INCOMPLETE
    assert not target.exists()
