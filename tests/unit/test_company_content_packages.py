"""Official skill packages reuse verified content without becoming mutable personal packages."""

from types import SimpleNamespace

import pytest

from octop.infra.content.catalog import ContentError
from octop.infra.content.packages import OfficialPackages, package_id
from octop.infra.errors import OctopError
from octop.infra.skills.skill_package_store import SkillPackageStore
from tests.unit.test_company_content_client import cache_fixture, release  # noqa: F401
from tests.unit.test_company_content_release import source_fixture  # noqa: F401


def test_package_activation_preserves_old_runtime_directory(tmp_path, source, cache):
    key, cached = cache
    official = OfficialPackages(tmp_path / "packages")
    first = release(source, key, cached)
    official.prepare(first)
    assert official.rows() == []
    official.activate("1.0.0")
    old_path = official.skills_dir(package_id("tax"))
    before = (old_path / "测试技能/SKILL.md").read_bytes()
    second = release(source, key, cached, "1.0.1", b"updated")
    official.prepare(second)
    assert official.skills_dir(package_id("tax")) == old_path
    official.activate("1.0.1")
    assert official.skills_dir(package_id("tax")) != old_path
    assert (old_path / "测试技能/SKILL.md").read_bytes() == before
    official.activate("1.0.0")
    assert official.skills_dir(package_id("tax")) == old_path


def test_official_packages_are_read_only_even_for_local_admin(tmp_path, source, cache):
    key, cached = cache
    personal = SimpleNamespace(id="PERSONAL")
    repo = SimpleNamespace(list_all=lambda: [personal], get=lambda _: personal)
    store = SkillPackageStore(repo=repo, root=tmp_path / "packages")
    store.official.prepare(release(source, key, cached))
    store.official.activate("1.0.0")
    row = store.get(package_id("tax"))
    admin = SimpleNamespace(is_admin=True, id=1)
    assert row.name == "税务包"
    assert len(store.list_rows()) == 2
    assert store.get("PERSONAL") == personal
    assert store.can_copy(row, admin)
    assert not store.can_mutate(row, admin)
    assert store.list_skill_summaries(row.id)[0]["name"] == "测试技能"
    for operation in [
        lambda: store.assert_can_mutate(row, admin),
        lambda: store.delete_package(row.id),
        lambda: store.delete_skill(row.id, "测试技能"),
        lambda: store.write_skill(row.id, "测试技能", []),
    ]:
        with pytest.raises(OctopError):
            operation()
    assert store.list_skill_summaries(row.id)


def test_damaged_prepared_version_is_rejected(tmp_path, source, cache):
    key, cached = cache
    official = OfficialPackages(tmp_path / "packages")
    verified = release(source, key, cached)
    official.prepare(verified)
    official.activate("1.0.0")
    (official.skills_dir(package_id("tax")) / "测试技能/SKILL.md").write_bytes(b"tampered")
    with pytest.raises(ContentError):
        official.prepare(verified)


def test_unlisted_file_in_prepared_projection_is_rejected(tmp_path, source, cache):
    key, cached = cache
    official = OfficialPackages(tmp_path / "packages")
    verified = release(source, key, cached)
    official.prepare(verified)
    official.activate("1.0.0")
    (official.skills_dir(package_id("tax")) / "extra.py").write_bytes(b"unexpected")
    with pytest.raises(ContentError, match="inventory"):
        official.prepare(verified)
