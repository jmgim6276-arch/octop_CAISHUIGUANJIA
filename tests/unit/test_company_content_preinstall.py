"""Installer-prepared content is reused without copying or touching user data."""

from dataclasses import replace
from unittest.mock import Mock

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from octop.infra.content import preinstall
from octop.infra.content.catalog import canonical_json, inventory_files, parse_json
from octop.infra.content.client import ReleaseCache
from octop.infra.content.install import ContentInstaller
from octop.infra.content.runtime import bundle_capabilities, trusted_keys
from tests.unit.test_company_content_bundle import make_bundle
from tests.unit.test_company_content_install import installer_fixture  # noqa: F401
from tests.unit.test_company_content_release import source_fixture  # noqa: F401


async def test_public_content_reused_and_private_edits_preserved(
    tmp_path, source, installer, monkeypatch
):
    runtime = tmp_path / "installed"
    runtime.mkdir()
    (runtime / "launch.py").write_text("# synthetic runtime")
    (runtime / "VERSION.txt").write_text("1.0.2")
    key = Ed25519PrivateKey.generate()
    bundle = make_bundle(runtime, source, key)
    probe = Mock(return_value={"python"})
    monkeypatch.setattr(preinstall, "capabilities", probe)
    preinstall.prepare_public_content(runtime)
    probe.assert_called_once()
    fallback = Mock(side_effect=AssertionError("unchanged runtime must use installer probe"))
    assert bundle_capabilities(bundle, fallback) == {"python"}
    cache = ReleaseCache(
        installer.root / "cache",
        trusted_keys(bundle / "trust.json"),
        app_version="1.0.2",
        capabilities={"python"},
        public_root=runtime / "public-content" / "cache",
    )
    verified = cache.stage(
        (bundle / "content.zip").read_bytes(), (bundle / "release.json").read_bytes()
    )
    services = replace(
        installer.services,
        config=replace(installer.services.config, company_content_bundle_dir=str(bundle)),
    )
    installer = ContentInstaller(services, installer.manager)
    await installer.apply(verified, 1)
    assert installer.shared_source(verified).is_relative_to(runtime)
    assert not (installer.root / "resources").exists()
    assert not (installer.root / "cache/releases").exists()
    workspace = installer.manager.workspace_for_agent(installer.manager.list_rows()[0].agent_id)
    assert (
        await workspace.adownload_bytes("skills/测试技能/SKILL.md")
        == verified.files["skills/test-skill/SKILL.md"]
    )
    await workspace.aupload_bytes("skills/测试技能/SKILL.md", b"private edit")
    assert (
        verified.files["skills/test-skill/SKILL.md"]
        == (installer.shared_source(verified) / "skills/test-skill/SKILL.md").read_bytes()
    )
    previous = tmp_path / "previous-runtime"
    runtime.rename(previous)
    runtime.mkdir()
    (runtime / "launch.py").write_text("# new synthetic runtime")
    (runtime / "VERSION.txt").write_text("1.0.3")
    catalog = parse_json((source / "catalog.json").read_bytes())
    catalog["version"] = "2.0.0"
    (source / "skills/test-skill/SKILL.md").write_text(
        "---\nname: 测试技能\n---\nnew company skill", encoding="utf-8"
    )
    (source / "skills/test-skill/config.json").write_text('{"precision":3}')
    catalog["files"] = {p: f.model_dump() for p, f in inventory_files(source).items()}
    (source / "catalog.json").write_bytes(canonical_json(catalog))
    make_bundle(runtime, source, key)
    # An altered old view must not be copied into the replacement runtime.
    old_source = previous / "public-content/cache/releases/1.0.0/source"
    (old_source / "skills/test-skill/config.json").write_text("unverified alteration")
    preinstall.prepare_public_content(runtime, previous)
    assert await workspace.adownload_bytes("skills/测试技能/SKILL.md") == b"private edit"
    assert await workspace.adownload_bytes("skills/测试技能/config.json") == b'{"precision":2}'
    assert cache.load("1.0.0").catalog.version == "1.0.0"
    assert cache.load("2.0.0").catalog.version == "2.0.0"
    assert installer.packages.rows()[0].name == "税务包"
    skill_root = installer.packages.skills_dir(installer.packages.rows()[0].id)
    assert (skill_root / "测试技能/SKILL.md").read_bytes() == verified.files[
        "skills/test-skill/SKILL.md"
    ]
    (runtime / "VERSION.txt").write_text("1.0.4")
    fallback = Mock(return_value={"python", "changed"})
    assert bundle_capabilities(bundle, fallback) == {"python", "changed"}
    fallback.assert_called_once()


def test_migration_validation_uses_a_copy(tmp_path):
    import sqlite3

    original = tmp_path / "personal.db"
    with sqlite3.connect(original) as connection:
        connection.execute("create table personal_note (text text)")
        connection.execute("insert into personal_note values ('keep')")
    before = original.read_bytes()
    preinstall.validate_database_copy(original)
    assert original.read_bytes() == before


def test_install_probe_reports_failed_import_without_retry(tmp_path):
    import sys

    from octop.infra.content.runtime import _PYTHON_PROBE, _probe

    report = []
    assert not _probe(
        [sys.executable, "-I", "-c", _PYTHON_PROBE, "json", "missing_kxcz_probe_fixture", "sys"],
        tmp_path,
        10,
        report,
    )
    assert len(report) == 1
    assert report[0]["modules_started"] == ["json", "missing_kxcz_probe_fixture", "sys"]
    assert "ModuleNotFoundError" in report[0]["error"]


def test_preinstall_decodes_signed_payload_once_and_rejects_inconsistent_profile(
    tmp_path, source, monkeypatch
):
    from octop.infra.content import release
    from octop.infra.content.catalog import ContentError

    runtime = tmp_path / "runtime"
    runtime.mkdir()
    bundle = make_bundle(runtime, source, Ed25519PrivateKey.generate())
    monkeypatch.setattr(preinstall, "capabilities", lambda **kw: {"python"})
    read = Mock(wraps=release.inspect_archive)
    monkeypatch.setattr(release, "inspect_archive", read)
    preinstall.prepare_public_content(runtime)
    assert read.call_count == 1
    profile = bundle / "client.json"
    original = profile.read_bytes()
    profile.write_bytes(canonical_json({**parse_json(original), "content_version": "9.0.1"}))
    with pytest.raises(ContentError, match="bundled content version mismatch"):
        preinstall.prepare_public_content(runtime)
    assert read.call_count == 1
    profile.write_bytes(original)
    archive = bundle / "content.zip"
    archive.write_bytes(archive.read_bytes() + b"extra")
    with pytest.raises(ContentError, match="incomplete or corrupted"):
        preinstall.prepare_public_content(runtime)


def test_unchanged_profile_not_rewritten_but_bundle_still_checked(tmp_path, source, monkeypatch):
    from octop.infra.content import bundle as media
    from octop.infra.content.catalog import ContentError

    bundle = make_bundle(tmp_path, source, Ed25519PrivateKey.generate())
    home = tmp_path / "user"
    media.prepare_client_profile(bundle, home)
    write = Mock(side_effect=AssertionError("unchanged profiles must not be rewritten"))
    monkeypatch.setattr(media, "atomic_bytes", write)
    monkeypatch.setattr(media, "atomic_json", write)
    media.prepare_client_profile(bundle, home)
    (bundle / "content.zip").write_bytes(b"bad")
    with pytest.raises(ContentError):
        media.prepare_client_profile(bundle, home)
    write.assert_not_called()


def test_unchanged_signed_content_prepared_once_per_install(tmp_path, source, monkeypatch):
    import shutil

    from octop.infra.content.catalog import ContentError

    runtime = tmp_path / "runtime"
    runtime.mkdir()
    bundle = make_bundle(runtime, source, Ed25519PrivateKey.generate())
    monkeypatch.setattr(preinstall, "capabilities", lambda **kw: {"python"})
    previous = tmp_path / "old"
    saved = previous / "public-content" / "cache" / "releases" / "1.0.0"
    shutil.copytree(bundle, saved)
    original = ReleaseCache.stage
    staged = []

    def record(cache, payload, envelope, **kwargs):
        staged.append((payload, envelope))
        return original(cache, payload, envelope, **kwargs)

    monkeypatch.setattr(ReleaseCache, "stage", record)
    preinstall.prepare_public_content(runtime, previous)
    assert len(staged) == 1
    preinstall.prepare_public_content(runtime, previous)
    assert len(staged) == 2
    # A damaged previous archive with the same advertised version is not equivalent.
    (saved / "content.zip").write_bytes(staged[0][0] + b"invalid")
    with pytest.raises(ContentError):
        preinstall.prepare_public_content(runtime, previous)


@pytest.mark.parametrize("node_ok", [True, False])
def test_capability_checks_overlap_but_report_in_fixed_order(tmp_path, monkeypatch, node_ok):
    from threading import Barrier

    from octop.infra.content import runtime

    barrier = Barrier(2, timeout=5)
    monkeypatch.setenv("KXCZ_NODE_RUNTIME", str(tmp_path))
    monkeypatch.setattr(runtime.shutil, "which", lambda name: "node.exe")

    def probe(command, cwd, timeout, report):
        is_node = command[0] == "node.exe"
        assert timeout == 37
        barrier.wait()
        ok = node_ok or not is_node
        report.append(
            {"executable": "node" if is_node else "python", "outcome": "passed" if ok else "failed"}
        )
        return ok

    path = tmp_path / "diagnosis.json"
    monkeypatch.setattr(runtime, "_probe", probe)
    values = runtime.capabilities(probe_timeout=37, report_path=path)
    assert "company-skills-python" in values
    assert ("company-skills-node" in values) is node_ok
    assert [entry["executable"] for entry in parse_json(path.read_bytes())["probes"]] == [
        "python",
        "node",
    ]


def test_install_probe_timeout_is_bounded(tmp_path, monkeypatch):
    import subprocess

    from octop.infra.content.runtime import _probe

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("python", 1, output=b"KXCZ_CHECK pandas\n")

    monkeypatch.setattr(subprocess, "run", timeout)
    report = []
    assert not _probe(["python"], tmp_path, 1, report)
    assert [step["attempt"] for step in report] == [1, 2]
    assert report[-1]["modules_started"] == ["pandas"]
