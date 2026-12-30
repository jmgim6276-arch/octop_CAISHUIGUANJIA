"""Shared company bytes, private writes and normal shell execution use real IO."""

import asyncio
import os
import threading
from pathlib import Path

import pytest
from octop_harness.backends import resolve_backend

from octop.infra.backend.windows_paths import install_windows_long_paths
from octop.infra.content.catalog import ContentError, sha256
from octop.infra.content.shared_workspace import shared_workspace
from tests.unit.test_company_content_client import cache_fixture, release  # noqa: F401
from tests.unit.test_company_content_install import installer_fixture  # noqa: F401
from tests.unit.test_company_content_release import source_fixture  # noqa: F401


@pytest.fixture
def view(tmp_path):
    install_windows_long_paths()
    source = tmp_path / "public"
    source.mkdir()
    (source / "instructions.md").write_text("company instructions", encoding="utf-8")
    (source / "run.py").write_text("print('shared-script-ok')", encoding="utf-8")
    root = tmp_path / "private"
    root.mkdir()
    workspace = shared_workspace(
        resolve_backend({"type": "local_shell", "root_dir": str(root), "virtual_mode": True}),
        root,
        tmp_path / "control",
        ".kxcz",
    )
    files = {
        ".kxcz/skills/example/SKILL.md": {
            "path": "instructions.md",
            "sha256": sha256((source / "instructions.md").read_bytes()),
        },
        ".kxcz/skills/example/run.py": {
            "path": "run.py",
            "sha256": sha256((source / "run.py").read_bytes()),
        },
    }
    workspace.resources.prepare(source, files)
    return workspace, source


async def test_reads_and_listing_do_not_copy_public_files(view):
    workspace, source = view
    assert await workspace.aread_text("skills/example/SKILL.md") == "company instructions"
    listing = await workspace.als("skills")
    assert listing is not None and not listing.error
    assert any(row["path"].endswith("example") for row in listing.entries or [])
    assert not (workspace.workspace_dir / ".kxcz/skills/example/SKILL.md").exists()
    assert source.joinpath("instructions.md").read_text("utf-8") == "company instructions"


@pytest.mark.skipif(os.name != "nt", reason="Windows extended paths")
async def test_deep_skill_materializes_on_first_read_and_keeps_private_edits(view):
    from octop.infra.skills.skill_transfer import read_workspace_skill_files

    workspace, source = view
    name = "年度审计底稿资料复核/" * 22 + "集团审计项目合伙人的资历问卷.xlsx"
    logical = f"skills/example/{name}"
    key = workspace.system_rel(logical)
    assert len(str(workspace.workspace_dir / key)) >= 260
    (source / "template.xlsx").write_bytes(b"original")
    files = workspace.resources.data()["files"]
    files[key] = {"path": "template.xlsx", "sha256": sha256(b"original")}
    workspace.resources.prepare(source, files)

    assert await workspace.adownload_bytes(logical) == b"original"
    reply = await workspace.backend.aread("/.kxcz/skills/example/SKILL.md")
    assert not reply.error
    await workspace.aupload_bytes(logical, b"private")
    assert await workspace.adownload_bytes(logical) == b"private"
    assert dict(await read_workspace_skill_files(workspace, "example"))[name] == b"private"
    await workspace.adelete("skills/example")
    assert await workspace.adownload_bytes(logical) is None
    assert (source / "template.xlsx").read_bytes() == b"original"


def test_skill_materialization_rejects_links_outside_workspace(view, tmp_path):
    workspace, _ = view
    outside = tmp_path / "unrelated"
    outside.mkdir()
    link = workspace.workspace_dir / ".kxcz/skills/example"
    link.parent.mkdir(parents=True)
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(outside), str(link))
    else:
        link.symlink_to(outside, target_is_directory=True)

    with pytest.raises(PermissionError, match="escaped its workspace"):
        workspace.resources.materialize(".kxcz/skills/example")
    with pytest.raises(ContentError):
        workspace.resources.materialize(".kxcz/skills/../example")
    assert list(outside.iterdir()) == []


async def test_absent_legacy_skills_do_not_warn_in_model_prompt(view, monkeypatch):
    from deepagents.backends.protocol import LsResult
    from deepagents.middleware.skills import SkillsMiddleware

    workspace, source = view
    manifest = b"---\nname: example\ndescription: A test skill\n---\nInstructions"
    (source / "instructions.md").write_bytes(manifest)
    files = workspace.resources.data()["files"]
    files[".kxcz/skills/example/SKILL.md"]["sha256"] = sha256(manifest)
    workspace.resources.prepare(source, files)
    backend = workspace.backend
    middleware = SkillsMiddleware(backend=backend, sources=workspace.skill_paths()[-2:])
    state = await middleware.abefore_agent({}, None, {})
    assert state["skills_load_errors"] == []
    assert [s["path"] for s in state["skills_metadata"]] == ["/.kxcz/skills/example/SKILL.md"]
    assert not (workspace.workspace_dir / "skills").exists()
    assert (await backend.als("/other")).error

    legacy = workspace.workspace_dir / "skills" / "personal"
    legacy.mkdir(parents=True)
    (legacy / "SKILL.md").write_bytes(manifest.replace(b"example", b"personal"))
    state = await middleware.abefore_agent({}, None, {})
    assert {s["name"] for s in state["skills_metadata"]} == {"example", "personal"}
    monkeypatch.setattr(backend.inner, "ls", lambda _: LsResult(error="permission denied"))
    assert (await backend.als("/skills")).error == "permission denied"


async def test_each_shared_read_uses_only_the_bytes_it_verified(view, monkeypatch):
    workspace, source = view
    original = source / "instructions.md"
    path = "skills/example/SKILL.md"
    key = workspace.system_rel(path)
    stamp = original.stat()
    raw_read = Path.read_bytes
    reads = []

    def observe(file):
        if file.name == original.name:
            reads.append(file)
        return raw_read(file)

    monkeypatch.setattr(Path, "read_bytes", observe)
    assert await workspace.adownload_bytes(path) == b"company instructions"
    assert len(reads) == 1
    assert workspace.backend.download_files([key])[0].content == b"company instructions"
    assert len(reads) == 2
    # Equal length and file timestamps must never bypass digest verification.
    original.write_bytes(b"altered instructions")
    os.utime(original, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    for action in (
        lambda: workspace.download_bytes(path),
        lambda: workspace.backend.download_files([key]),
        lambda: workspace.resources.materialize(key),
    ):
        with pytest.raises(ContentError, match="shared company resource changed"):
            action()
    assert not (workspace.workspace_dir / key).exists()
    original.write_bytes(b"company instructions")
    workspace.resources.materialize(key)
    assert len(reads) == 6
    assert (workspace.workspace_dir / key).read_bytes() == b"company instructions"


def test_missing_local_files_skip_duplicate_probes_but_keep_both_private_roots(
    tmp_path, monkeypatch
):
    from octop_harness.backends.workspace import BackendWorkspace

    root = tmp_path / "workspace"
    root.mkdir()
    workspace = shared_workspace(
        resolve_backend({"type": "filesystem", "root_dir": str(root), "virtual_mode": True}),
        root,
        tmp_path / "control",
        ".kxcz",
    )
    path = "skills/example/old.md"
    if len(str(root / workspace.system_rel(path)).encode()) >= 248:
        pytest.skip("Test requires a short local mount")
    key = workspace.system_rel(path)
    workspace.resources.prepare(tmp_path, {key: {"path": "sample", "sha256": sha256(b"test")}})
    workspace.resources.hide(key)
    fallback = BackendWorkspace.download_bytes
    calls = []

    def track(self, name):
        calls.append(name)
        return fallback(self, name)

    monkeypatch.setattr(BackendWorkspace, "download_bytes", track)
    assert workspace.download_bytes(path) is None
    assert workspace.download_bytes("tools/example/missing.py") is None
    assert calls == []

    for name, value in [(path, b"legacy"), (key, b"personal")]:
        target = root / name
        target.parent.mkdir(parents=True)
        target.write_bytes(value)
        assert workspace.download_bytes(path) == value
    assert calls == [path, path]


def test_different_backend_root_preserves_mounted_read_fallback(tmp_path):
    root = tmp_path / "workspace"
    mount = tmp_path / "mount"
    root.mkdir()
    (mount / "tools").mkdir(parents=True)
    (mount / "tools/demo.txt").write_bytes(b"mounted")
    workspace = shared_workspace(
        resolve_backend({"type": "filesystem", "root_dir": str(mount), "virtual_mode": True}),
        root,
        tmp_path / "control",
        ".kxcz",
    )
    assert workspace.download_bytes("tools/demo.txt") == b"mounted"


async def test_retired_shared_path_with_late_private_edit_rejects_commit(retiring):
    workspace, store, new, paths = retiring
    await store.apply(workspace, new, "tax-expert", defer_commit=True)
    await workspace.aupload_bytes(paths[0], b"new private edit")
    with pytest.raises(ContentError, match="prepared content changed before activation"):
        await store.commit(workspace)
    assert await workspace.adownload_bytes(paths[0]) == b"new private edit"
    assert (store.root / "pending.json").exists()


async def test_personal_edit_and_delete_never_change_shared_source(view):
    workspace, source = view
    await workspace.aupload_bytes("skills/example/SKILL.md", b"personal instructions")
    assert await workspace.aread_text("skills/example/SKILL.md") == "personal instructions"
    await workspace.adelete("skills/example")
    assert await workspace.adownload_bytes("skills/example/SKILL.md") is None
    assert not await workspace.aexists("skills/example/SKILL.md")
    assert source.joinpath("instructions.md").read_text("utf-8") == "company instructions"


async def test_existing_shell_can_execute_a_referenced_skill(view):
    workspace, source = view
    result = await workspace.backend.aexecute("python .kxcz/skills/example/run.py")
    assert "shared-script-ok" in result.output
    assert source.joinpath("run.py").read_text("utf-8") == "print('shared-script-ok')"


async def test_batch_hides_only_exact_unmodified_shared_files(view, monkeypatch):
    from octop.infra.content import shared_workspace as shared

    workspace, source = view
    paths = ["skills/example/SKILL.md", "skills/example/run.py", "skills/example"]
    await workspace.aupload_bytes(paths[1], b"private edit")
    writes = []
    write = shared.atomic_json

    def record(path, contents):
        writes.append(path)
        write(path, contents)

    monkeypatch.setattr(shared, "atomic_json", record)
    retiring = {p: workspace.system_rel(p) for p in paths}
    assert workspace.resources.hide_shared_files(retiring) == {paths[0]}
    assert not workspace.resources.hide_shared_files(retiring)
    assert await workspace.adownload_bytes(paths[0]) is None
    assert await workspace.adownload_bytes(paths[1]) == b"private edit"
    assert source.joinpath("instructions.md").read_bytes() == b"company instructions"
    assert len(writes) == 1


async def test_retired_shared_resources_recover_from_interrupted_batch(view, tmp_path):
    from octop.infra.content.storage import atomic_json
    from octop.infra.content.workspace_update import WorkspaceContent

    workspace, source = view
    store = WorkspaceContent(tmp_path / "control")
    inputs = ["skills/example/SKILL.md", "skills/example/run.py"]
    entries = []
    for path in inputs:
        data = await workspace.adownload_bytes(path)
        digest = sha256(data)
        backup = store.root / "backups" / "batch" / digest
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(data)
        entries.append({"path": path, "before": digest, "after": None})
    atomic_json(store.root / "pending.json", {"id": "batch", "entries": entries})
    retiring = {p: workspace.system_rel(p) for p in inputs}
    assert workspace.resources.hide_shared_files(retiring) == set(inputs)
    for path in inputs:
        assert await workspace.adownload_bytes(path) is None
    await store.recover(workspace)
    assert not (store.root / "pending.json").exists()
    assert await workspace.adownload_bytes(inputs[0]) == (source / "instructions.md").read_bytes()
    assert await workspace.adownload_bytes(inputs[1]) == (source / "run.py").read_bytes()


@pytest.fixture
async def retiring(view, tmp_path, source, cache, request):
    from octop.infra.content.workspace_update import WorkspaceContent

    workspace, _ = view
    key, cached = cache
    count, mixed = getattr(request, "param", (24, False))
    names = [f"old-{i:02}.md" for i in range(count)]
    skill = source / "skills/test-skill"
    for name in names:
        (skill / name).write_bytes(name.encode())
    old = release(source, key, cached)
    store = WorkspaceContent(tmp_path / "control")
    await store.apply(
        workspace,
        old,
        "tax-expert",
        shared_source=cached.release_root(old.catalog.version) / "source",
    )
    for name in names:
        (skill / name).unlink()
    if mixed:
        (skill / "replacement.md").write_bytes(b"replacement")
    new = release(source, key, cached, "1.0.1")
    return workspace, store, new, [f"skills/测试技能/{name}" for name in names]


@pytest.mark.parametrize("retiring", [(1, False), (2, False), (8, False), (2, True)], indirect=True)
@pytest.mark.parametrize("private", [b"personal edit", b"old-00.md"])
async def test_late_copy_survives_small_and_mixed_shared_retirements(
    retiring, private, monkeypatch
):
    workspace, store, new, paths = retiring
    original = workspace.adownload_bytes
    before = store.state()
    visits = 0

    async def edit_after_check(path):
        nonlocal visits
        data = await original(path)
        if path == paths[0]:
            visits += 1
            if visits == 2:
                # The batch still sees the verified original, even for a different edit.
                await workspace.aupload_bytes(path, private)
        return data

    monkeypatch.setattr(workspace, "adownload_bytes", edit_after_check)
    with pytest.raises(ContentError, match="workspace changed|newer personal edits"):
        await store.apply(workspace, new, "tax-expert")
    assert visits >= 2
    assert (workspace.workspace_dir / workspace.system_rel(paths[0])).read_bytes() == private
    assert not workspace.resources.data()["deleted"]
    assert store.state() == before


@pytest.mark.parametrize("retiring", [(1, False), (2, True)], indirect=True)
async def test_small_shared_retirement_preserves_existing_private_file(retiring):
    workspace, store, new, paths = retiring
    await workspace.aupload_bytes(paths[0], b"existing personal edit")
    result = await store.apply(workspace, new, "tax-expert")
    assert "skill:test-skill" in result["personal_copies"]
    assert await workspace.adownload_bytes(paths[0]) == b"existing personal edit"


@pytest.mark.parametrize("retiring", [(1, False), (2, True)], indirect=True)
async def test_small_shared_retirement_masks_only_the_requested_files(retiring):
    workspace, store, new, paths = retiring
    await store.apply(workspace, new, "tax-expert")
    for path in paths:
        assert await workspace.adownload_bytes(path) is None
    if len(paths) == 2:
        assert await workspace.adownload_bytes("skills/测试技能/replacement.md") == b"replacement"


async def test_contiguous_shared_retirements_publish_once_and_recover_every_path(
    retiring, monkeypatch
):
    from octop.infra.content import shared_workspace as shared

    workspace, store, new, paths = retiring
    writes = []
    write = shared.atomic_json

    def observe(path, value):
        writes.append(path)
        write(path, value)

    monkeypatch.setattr(shared, "atomic_json", observe)
    await store.apply(workspace, new, "tax-expert", defer_commit=True)
    assert writes == [workspace.resources.path]
    for path in paths:
        assert await workspace.adownload_bytes(path) is None
    await store.recover(workspace)
    for path in paths:
        assert await workspace.adownload_bytes(path) == Path(path).name.encode()


async def test_late_private_copy_in_prior_batch_aborts_shared_retirement(retiring, monkeypatch):
    workspace, store, new, paths = retiring
    read = workspace.adownload_bytes
    visits = 0

    async def add_private_copy(path):
        nonlocal visits
        data = await read(path)
        if path == paths[8]:
            visits += 1
            if visits == 2:
                # Same bytes as the old source. A digest check alone cannot see this copy.
                await workspace.aupload_bytes(paths[0], b"old-00.md")
        return data

    monkeypatch.setattr(workspace, "adownload_bytes", add_private_copy)
    with pytest.raises(ContentError, match="workspace changed while updating"):
        await store.apply(workspace, new, "tax-expert", defer_commit=True)
    assert (workspace.workspace_dir / workspace.system_rel(paths[0])).read_bytes() == b"old-00.md"
    assert not workspace.resources.data()["deleted"]
    assert not (store.root / "pending.json").exists()


async def test_cancelled_shared_retirement_drains_write_then_recovers(retiring, monkeypatch):
    workspace, store, new, paths = retiring
    resources = workspace.resources
    before = store.state()
    original = resources.retire_shared_files
    started, resume = threading.Event(), threading.Event()

    def pause(keys, snapshot):
        started.set()
        assert resume.wait(10)
        original(keys, snapshot)

    monkeypatch.setattr(resources, "retire_shared_files", pause)
    operation = asyncio.create_task(store.apply(workspace, new, "tax-expert"))
    try:
        assert await asyncio.to_thread(started.wait, 10)
        operation.cancel()
        await asyncio.sleep(0)
        assert not operation.done()
    finally:
        resume.set()
        await asyncio.gather(operation, return_exceptions=True)
    assert operation.cancelled()
    assert store.state() == before
    assert not (store.root / "pending.json").exists()
    for path in paths:
        assert await workspace.adownload_bytes(path) == Path(path).name.encode()


def test_shared_retirement_rechecks_mapping_even_with_unchanged_timestamp(view):
    from octop.infra.content.storage import atomic_json

    workspace, _ = view
    resources = workspace.resources
    keys = [workspace.system_rel("skills/example/run.py")]
    snapshot = resources.retirement_snapshot(keys)
    assert snapshot is not None
    stamp = resources.path.stat()
    atomic_json(resources.path, {**snapshot, "deleted": [keys[0]]})
    os.utime(resources.path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    with pytest.raises(ContentError, match="workspace changed while updating"):
        resources.retire_shared_files(keys, snapshot)


async def test_initial_expert_skills_are_references_and_survive_updates(installer, source, cache):
    key, cached = cache
    first = release(source, key, cached)
    await installer.apply(first, 1)
    row = installer.manager.list_rows()[0]
    workspace = installer.manager.workspace_for_agent(row.agent_id)
    assert (
        await workspace.adownload_bytes("skills/测试技能/SKILL.md")
        == first.files["skills/test-skill/SKILL.md"]
    )
    assert not (workspace.workspace_dir / ".kxcz/skills/测试技能/SKILL.md").exists()
    await workspace.aupload_bytes("skills/测试技能/SKILL.md", b"personal")
    await installer.apply(release(source, key, cached, "1.0.1", b"new"), 1)
    assert await workspace.adownload_bytes("skills/测试技能/SKILL.md") == b"personal"
