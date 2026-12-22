"""Shared company bytes, private writes and normal shell execution use real IO."""

import pytest
from octop_harness.backends import resolve_backend

from octop.infra.backend.windows_paths import install_windows_long_paths
from octop.infra.content.catalog import sha256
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
