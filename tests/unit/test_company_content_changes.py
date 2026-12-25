"""The public diff follows company sources, independent of display names and versions."""

import json

import pytest
from pydantic import ValidationError

from octop.infra.content.catalog import ContentCatalog, ContentFile, sha256
from octop.infra.content.changes import catalog_changes
from octop.infra.content.packages import package_id


def digest(data: bytes) -> ContentFile:
    return ContentFile(sha256=sha256(data), size=len(data))


@pytest.fixture
def baseline():
    return ContentCatalog.model_validate(
        {
            "version": "1.0.0",
            "min_app_version": "1.0.0",
            "skills": [
                {"id": "tax", "name": "税务", "runtime_slug": "税务技能"},
                {"id": "tax-plus", "name": "税务", "runtime_slug": "税务分析"},
            ],
            "packages": [
                {"id": "tax", "name": "税务", "skills": ["tax-plus"]},
                {"id": "audit", "name": "审计", "skills": ["tax", "tax-plus"]},
            ],
            "experts": [
                {"id": "tax", "name": "税务", "packages": ["tax"]},
                {"id": "direct", "name": "直接", "skills": ["tax"]},
                {"id": "both", "name": "两者", "packages": ["audit"], "skills": ["tax"]},
                {"id": "kxcz-general-assistant", "name": "通用"},
            ],
            "files": {
                "skills/tax/SKILL.md": digest(b"1"),
                "skills/tax-plus/SKILL.md": digest(b"2"),
                "skills/tax/private/tool.py": digest(b"3"),
            },
        }
    )


def compare(baseline, candidate):
    validated = ContentCatalog.model_validate(candidate.model_dump())
    return {(c.kind, c.id): c.reasons for c in catalog_changes(baseline, validated)}


def test_first_install_and_removals_keep_kind_and_correct_projection(baseline):
    added = catalog_changes(None, baseline)
    assert len(added) == 8
    assert all(c.change == "added" and not c.reasons for c in added)
    assert [(c.kind, c.ui_id, c.package_ids) for c in added if c.id == "tax"] == [
        ("skill", "税务技能", ["audit"]),
        ("package", package_id("tax"), []),
        ("expert", "tax", []),
    ]
    assert added[1].package_ids == ["audit", "tax"]
    empty = ContentCatalog(
        version="2.0.0", min_app_version="1.0.0", skills=[], packages=[], experts=[], files={}
    )
    removed = catalog_changes(baseline, empty)
    assert removed == [c.model_copy(update={"change": "removed"}) for c in added]


@pytest.mark.parametrize("operation", ["add", "remove", "edit", "move"])
def test_skill_files_propagate_only_to_consumers_once(baseline, operation):
    candidate = baseline.model_copy(deep=True)
    path = "skills/tax/private/tool.py"
    if operation == "add":
        candidate.files["skills/tax/new.txt"] = digest(b"3")
    elif operation == "remove":
        del candidate.files[path]
    elif operation == "edit":
        candidate.files[path] = digest(b"4")
    else:
        candidate.files["skills/tax/moved.py"] = candidate.files.pop(path)
    assert compare(baseline, candidate) == {
        ("skill", "tax"): ["files"],
        ("package", "audit"): ["dependencies"],
        ("expert", "both"): ["dependencies"],
        ("expert", "direct"): ["dependencies"],
        ("expert", "kxcz-general-assistant"): ["dependencies"],
    }


def test_metadata_uses_old_slug_for_matching_and_does_not_expose_private_fields(baseline):
    candidate = baseline.model_copy(deep=True)
    skill = candidate.skills[0]
    skill.name = "新名称"
    skill.runtime_slug = "新技能"
    skill.description = "sensitive material"
    skill.resource_mounts = ["tools/private"]
    candidate.files["skills/tax/private/tool.py"] = digest(b"4")
    changes = catalog_changes(baseline, candidate)
    first = changes[0]
    assert (first.id, first.name, first.ui_id) == ("tax", "新名称", "税务技能")
    assert first.change == "updated"
    assert first.reasons == ["metadata", "files"]
    response = json.dumps([c.model_dump() for c in changes], ensure_ascii=False)
    for private in ["sensitive material", "新技能", "private", "tool.py", sha256(b"4")]:
        assert private not in response


def test_member_change_does_not_relabel_the_skill_or_unrelated_experts(baseline):
    candidate = baseline.model_copy(deep=True)
    candidate.packages[0].skills.append("tax")
    assert compare(baseline, candidate) == {
        ("package", "tax"): ["members"],
        ("expert", "tax"): ["dependencies"],
    }


def test_expert_asset_hash_and_target_changes_follow_each_mount(baseline):
    doc = baseline.model_dump()
    doc["files"]["shared/guide.md"] = digest(b"1")
    for expert in doc["experts"][:2]:
        expert["assets"] = [{"source": "shared/guide.md", "target": "TOOLS.md"}]
    previous = ContentCatalog.model_validate(doc)
    candidate = previous.model_copy(deep=True)
    candidate.files["shared/guide.md"] = digest(b"2")
    assert compare(previous, candidate) == {
        ("expert", "direct"): ["files"],
        ("expert", "tax"): ["files"],
    }
    candidate = previous.model_copy(deep=True)
    candidate.experts[0].assets[0].target = "COMMON.md"
    assert compare(previous, candidate) == {("expert", "tax"): ["files"]}


def test_version_bump_and_dependency_order_alone_have_no_item_changes(baseline):
    candidate = baseline.model_copy(deep=True)
    candidate.version = "2.0.0"
    candidate.skills.reverse()
    candidate.packages[-1].skills.reverse()
    candidate.packages.reverse()
    candidate.experts.reverse()
    assert compare(baseline, candidate) == {}


@pytest.mark.parametrize("label", ["   ", "a\nb", "a\u202eb", "a\x1fb"])
def test_public_labels_reject_controls_and_empty_names(baseline, label):
    baseline.skills[0].name = label
    with pytest.raises(ValidationError, match="invalid content item label"):
        catalog_changes(None, baseline)


def test_public_ui_ids_are_bounded(baseline):
    baseline.skills[0].runtime_slug = "x" * 256
    with pytest.raises(ValidationError, match="ui_id"):
        catalog_changes(None, baseline)
