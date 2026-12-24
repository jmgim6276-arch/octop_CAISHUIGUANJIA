"""Two isolated workspaces exercise upgrade, personal copies, failure recovery and restore."""

import asyncio
import json
import sys
import threading

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from octop_harness.backends import resolve_backend
from octop_harness.backends.workspace import BackendWorkspace

from octop.infra.backend.resolver import default_agent_backend_spec
from octop.infra.content.catalog import ContentError, canonical_json, inventory_files
from octop.infra.content.client import ReleaseCache
from octop.infra.content.release import build_release, key_id
from octop.infra.content.workspace_update import WorkspaceContent, expert_groups
from tests.unit.test_company_content_release import source_fixture  # noqa: F401


def workspace(root):
    root.mkdir(parents=True)
    return BackendWorkspace(
        resolve_backend(default_agent_backend_spec(root), workspace_dir=root),
        root,
        system_files_path=".kxcz",
    )


def release(source, key, cache, version="1.0.0", text=None):
    doc = json.loads((source / "catalog.json").read_bytes())
    doc["version"] = version
    if text is not None:
        text = b"---\nname: test\n---\n" + text
        (source / "skills/test-skill/SKILL.md").write_bytes(text)
    doc["files"] = {p: f.model_dump() for p, f in inventory_files(source).items()}
    (source / "catalog.json").write_bytes(canonical_json(doc))
    payload, envelope = build_release(source, key)
    return cache.stage(payload, canonical_json(envelope.model_dump()))


@pytest.fixture(name="cache")
def cache_fixture(tmp_path):
    key = Ed25519PrivateKey.generate()
    cache = ReleaseCache(
        tmp_path / "cache",
        {key_id(key.public_key()): key.public_key()},
        app_version="1.0.2",
        capabilities={"python"},
    )
    return key, cache


async def test_two_instances_share_official_version_but_keep_personal_copies(
    tmp_path, source, cache
):
    key, cached = cache
    first = release(source, key, cached)
    a, b = workspace(tmp_path / "a"), workspace(tmp_path / "b")
    updates_a, updates_b = (
        WorkspaceContent(tmp_path / "state-a"),
        WorkspaceContent(tmp_path / "state-b"),
    )
    for updater, ws in [(updates_a, a), (updates_b, b)]:
        await ws.aupload_bytes("inbound/customer.txt", b"customer business data")
        await ws.aupload_bytes("USER.md", b"personal instructions")
        await updater.apply(ws, first, "tax-expert")
    skill = "skills/测试技能/SKILL.md"
    await b.aupload_bytes(skill, b"my own skill")
    second = release(source, key, cached, "1.0.1", b"official improved skill")
    assert (await updates_a.apply(a, second, "tax-expert"))["personal_copies"] == []
    assert (await updates_b.apply(b, second, "tax-expert"))["personal_copies"] == [
        "skill:test-skill"
    ]
    assert await a.adownload_bytes(skill) == b"---\nname: test\n---\nofficial improved skill"
    assert await b.adownload_bytes(skill) == b"my own skill"
    for ws in (a, b):
        assert await ws.adownload_bytes("inbound/customer.txt") == b"customer business data"
        assert await ws.adownload_bytes("USER.md") == b"personal instructions"
    # A fresh installation of v2 is byte-identical to an upgraded unmodified installation.
    fresh = workspace(tmp_path / "fresh")
    await WorkspaceContent(tmp_path / "state-fresh").apply(fresh, second, "tax-expert")
    for files in expert_groups(second, "tax-expert").values():
        for path in files:
            assert await fresh.adownload_bytes(path) == await a.adownload_bytes(path)


async def test_supplier_slug_and_mount_cleanup_preserves_personal_copy(tmp_path, source, cache):
    key, cached = cache
    doc = json.loads((source / "catalog.json").read_bytes())
    doc["skills"][0]["runtime_slug"] = "测试技能-wuwen"
    doc["skills"][0]["resource_mounts"] = ["tools/wuwen/测试技能-wuwen"]
    (source / "catalog.json").write_bytes(canonical_json(doc))
    first = release(source, key, cached)
    a, b = workspace(tmp_path / "official"), workspace(tmp_path / "personal")
    ua, ub = WorkspaceContent(tmp_path / "sa"), WorkspaceContent(tmp_path / "sb")
    for updater, ws in ((ua, a), (ub, b)):
        await updater.apply(ws, first, "tax-expert")
        await ws.aupload_bytes("inbound/customer.txt", b"business evidence")
    old = "skills/测试技能-wuwen/SKILL.md"
    await b.aupload_bytes(old, b"user customized skill")
    doc["skills"][0]["runtime_slug"] = "测试技能"
    doc["skills"][0]["resource_mounts"] = ["tools/company/测试技能"]
    (source / "catalog.json").write_bytes(canonical_json(doc))
    second = release(source, key, cached, "1.0.1", b"clean official skill")
    assert (await ua.apply(a, second, "tax-expert"))["personal_copies"] == []
    assert (await ub.apply(b, second, "tax-expert"))["personal_copies"] == ["skill:test-skill"]
    assert await a.adownload_bytes(old) is None
    assert await a.adownload_bytes("tools/wuwen/测试技能-wuwen/SKILL.md") is None
    for path in ("skills/测试技能/SKILL.md", "tools/company/测试技能/SKILL.md"):
        assert await a.adownload_bytes(path) == b"---\nname: test\n---\nclean official skill"
    assert await b.adownload_bytes(old) == b"user customized skill"
    for ws in (a, b):
        assert await ws.adownload_bytes("inbound/customer.txt") == b"business evidence"


async def test_failed_write_restores_previous_release(tmp_path, source, cache, monkeypatch):
    key, cached = cache
    first = release(source, key, cached)
    ws = workspace(tmp_path / "ws")
    updater = WorkspaceContent(tmp_path / "state")
    await updater.apply(ws, first, "tax-expert")
    baseline = updater.state()
    second = release(source, key, cached, "1.0.1", b"next")
    original = ws.aupload_bytes
    fail_once = True

    async def fail_after_write(path, data):
        nonlocal fail_once
        await original(path, data)
        if fail_once:
            fail_once = False
            raise OSError("simulated storage interruption")

    monkeypatch.setattr(ws, "aupload_bytes", fail_after_write)
    with pytest.raises(OSError, match="interruption"):
        await updater.apply(ws, second, "tax-expert")
    assert updater.state() == baseline
    for files in expert_groups(first, "tax-expert").values():
        for path, data in files.items():
            assert await ws.adownload_bytes(path) == data
    assert not (updater.root / "pending.json").exists()


async def test_large_install_reads_files_with_bounded_concurrency(
    tmp_path, source, cache, monkeypatch
):
    key, cached = cache
    current = release(source, key, cached)
    ws = workspace(tmp_path / "ws")
    updater = WorkspaceContent(tmp_path / "state")
    original = ws.adownload_bytes
    active = peak = 0

    async def slow_read(path):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(0.01)
            return await original(path)
        finally:
            active -= 1

    monkeypatch.setattr(ws, "adownload_bytes", slow_read)
    await updater.apply(ws, current, "tax-expert")
    assert 1 < peak <= 16
    assert active == 0


async def test_cancelled_update_waits_for_inflight_write_before_rollback(
    tmp_path, source, cache, monkeypatch
):
    key, cached = cache
    first = release(source, key, cached)
    ws = workspace(tmp_path / "ws")
    updater = WorkspaceContent(tmp_path / "state")
    await updater.apply(ws, first, "tax-expert")
    baseline = updater.state()
    second = release(source, key, cached, "1.0.1", b"next")
    started, resume, finished = threading.Event(), threading.Event(), threading.Event()
    original = ws.aupload_bytes

    def delayed_write(path, data):
        started.set()
        assert resume.wait(5)
        try:
            ws.upload_bytes(path, data)
        finally:
            finished.set()

    async def remote_write(path, data):
        if data.endswith(b"next"):
            await asyncio.to_thread(delayed_write, path, data)
        else:
            await original(path, data)

    monkeypatch.setattr(ws, "aupload_bytes", remote_write)
    operation = asyncio.create_task(updater.apply(ws, second, "tax-expert"))
    try:
        assert await asyncio.to_thread(started.wait, 2)
        operation.cancel()
        await asyncio.sleep(0.05)
        operation.cancel()
        await asyncio.sleep(0.05)
        assert not operation.done(), "rollback must wait for the storage write to finish"
    finally:
        resume.set()
        await asyncio.gather(operation, return_exceptions=True)
        assert await asyncio.to_thread(finished.wait, 2)
    assert operation.cancelled()
    assert updater.state() == baseline
    for files in expert_groups(first, "tax-expert").values():
        for path, data in files.items():
            assert await ws.adownload_bytes(path) == data
    assert not (updater.root / "pending.json").exists()


async def test_explicit_restore_is_required_and_works(tmp_path, source, cache):
    key, cached = cache
    first = release(source, key, cached)
    second = release(source, key, cached, "1.0.1", b"next")
    ws = workspace(tmp_path / "ws")
    updater = WorkspaceContent(tmp_path / "state")
    await updater.apply(ws, second, "tax-expert")
    with pytest.raises(ContentError, match="restore"):
        await updater.apply(ws, first, "tax-expert")
    await updater.apply(ws, cached.load("1.0.0"), "tax-expert", allow_downgrade=True)
    assert updater.state()["version"] == "1.0.0"
    payload, envelope = build_release(source, key)
    assert cached.stage(payload, canonical_json(envelope.model_dump())).catalog.version == "1.0.1"
    older_root = cached.root / "releases/1.0.0"
    with pytest.raises(ContentError, match="downgrade"):
        cached.stage(
            (older_root / "content.zip").read_bytes(), (older_root / "release.json").read_bytes()
        )


async def test_existing_personal_skill_is_not_adopted_or_overwritten(tmp_path, source, cache):
    key, cached = cache
    first = release(source, key, cached)
    ws = workspace(tmp_path / "ws")
    await ws.aupload_bytes("skills/测试技能/SKILL.md", b"my original skill")
    updater = WorkspaceContent(tmp_path / "state")
    result = await updater.apply(ws, first, "tax-expert")
    assert result["personal_copies"] == ["skill:test-skill"]
    assert await ws.adownload_bytes("skills/测试技能/config.json") is None
    assert await ws.adownload_bytes("skills/测试技能/SKILL.md") == b"my original skill"


async def test_prepared_update_rolls_back_before_commit_decision(tmp_path, source, cache):
    key, cached = cache
    old = release(source, key, cached)
    ws = workspace(tmp_path / "ws")
    updater = WorkspaceContent(tmp_path / "state")
    await updater.apply(ws, old, "tax-expert")
    new = release(source, key, cached, "1.0.1", b"new")
    await updater.apply(ws, new, "tax-expert", defer_commit=True)
    assert updater.state()["version"] == "1.0.0"
    assert (updater.root / "pending.json").exists()
    await WorkspaceContent(updater.root).recover(ws)
    assert (
        await ws.adownload_bytes("skills/测试技能/SKILL.md")
        == old.files["skills/test-skill/SKILL.md"]
    )


async def test_identical_backups_are_written_once_per_transaction_and_recover_each_path(
    tmp_path, source, cache, monkeypatch
):
    from octop.infra.content import workspace_update

    key, cached = cache
    skill = source / "skills/test-skill"
    names = ("config.json", "another.json")
    for name in names:
        (skill / name).write_bytes(b'{"old":1}')
    ws = workspace(tmp_path / "ws")
    updater = WorkspaceContent(tmp_path / "state")
    await updater.apply(ws, release(source, key, cached), "tax-expert")
    for name in names:
        (skill / name).write_bytes(b'{"new":1}')
    new = release(source, key, cached, "1.0.1")
    writes = []
    write = workspace_update.atomic_bytes

    def observe(path, data):
        writes.append(path)
        write(path, data)

    monkeypatch.setattr(workspace_update, "atomic_bytes", observe)
    for attempt in (1, 2):
        await updater.apply(ws, new, "tax-expert", defer_commit=True)
        assert len(writes) == len(set(writes)) == attempt
        for name in names:
            assert await ws.adownload_bytes(f"skills/测试技能/{name}") == b'{"new":1}'
        await WorkspaceContent(updater.root).recover(ws)
        for name in names:
            assert await ws.adownload_bytes(f"skills/测试技能/{name}") == b'{"old":1}'


async def test_prepared_update_commits_idempotently_after_decision(tmp_path, source, cache):
    key, cached = cache
    ws = workspace(tmp_path / "ws")
    updater = WorkspaceContent(tmp_path / "state")
    new = release(source, key, cached)
    await updater.apply(ws, new, "tax-expert", defer_commit=True)
    await WorkspaceContent(updater.root).commit(ws)
    await WorkspaceContent(updater.root).commit(ws)
    assert updater.state()["version"] == "1.0.0"
    assert not (updater.root / "pending.json").exists()


def test_unreadable_legacy_source_rebuilt_from_verified_archive(cache, source, monkeypatch):
    from octop.infra.content import client

    key, store = cache
    verified = release(source, key, store)
    root = store.release_root(verified.catalog.version)
    payload = (root / "content.zip").read_bytes()
    envelope = (root / "release.json").read_bytes()
    validate = client.validate_source
    denied = True

    def legacy_acl(path):
        nonlocal denied
        if denied:
            denied = False
            raise PermissionError("legacy cache")
        return validate(path)

    monkeypatch.setattr(client, "validate_source", legacy_acl)
    assert store.stage(payload, envelope).catalog == verified.catalog
    assert validate(root / "source") == verified.catalog
    assert store.release_root(verified.catalog.version) != root
    assert validate(store.release_root(verified.catalog.version) / "source") == verified.catalog


@pytest.mark.skipif(sys.platform != "win32", reason="Windows ACL")
def test_denied_source_acl_rebuilds_user_cache_in_chinese_path(source, tmp_path):
    import csv
    import subprocess

    sid = next(
        csv.reader(
            subprocess.check_output(
                ["whoami", "/user", "/fo", "csv", "/nh"], encoding="utf8", errors="replace"
            ).splitlines()
        )
    )[-1]
    key = Ed25519PrivateKey.generate()
    store = ReleaseCache(
        tmp_path / "用户数据" / "cache",
        {key_id(key.public_key()): key.public_key()},
        app_version="1.0.2",
        capabilities={"python"},
    )
    verified = release(source, key, store)
    original = store.release_root(verified.catalog.version)
    payload = (original / "content.zip").read_bytes()
    envelope = (original / "release.json").read_bytes()
    private = tmp_path / "业务资料.txt"
    private.write_text("个人业务", encoding="utf8")
    target = original / "source"
    # Some Windows runners can still list denied directories. Deny access to
    # their files as well and require a real failure on the cache's read path.
    subprocess.run(["icacls", target, "/deny", f"*{sid}:(OI)(CI)(RA,RD)"], check=True)
    try:
        with pytest.raises(PermissionError):
            list(target.iterdir())
            (target / "catalog.json").read_bytes()
        store.stage(payload, envelope)
        assert store.release_root(verified.catalog.version) != original
        assert store.load(verified.catalog.version).catalog == verified.catalog
        assert private.read_text(encoding="utf8") == "个人业务"
    finally:
        subprocess.run(["icacls", target, "/remove:d", f"*{sid}"], check=True)
