"""Exercise operator workflows through the publisher's public interface."""

import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from octop.infra.content.catalog import ContentError, canonical_json, validate_source
from octop.infra.content.publisher import ContentPublisher
from octop.infra.content.release import build_release, key_id, verify_release
from octop.infra.content.storage import content_lock
from tests.unit.test_company_content_release import source_fixture  # noqa: F401


@pytest.fixture
def publisher(tmp_path):
    return ContentPublisher(tmp_path / "publisher", Ed25519PrivateKey.generate())


def draft(publisher, source):
    payload, _ = build_release(source, publisher.signing_key)
    return publisher.import_draft(payload)


def test_metadata_edit_preserves_comment_with_fence(publisher, source):
    row = draft(publisher, source)
    row = publisher.edit_draft(
        row["id"],
        row["revision"],
        replacements={
            "skills/test-skill/SKILL.md": b"<!-- --- provenance -->\n---\nname: test\n---\nbody"
        },
    )
    _, catalog, _ = publisher.draft(row["id"])
    metadata = catalog.model_dump()
    metadata["skills"][0]["name"] = "New name"
    publisher.edit_draft(row["id"], row["revision"], metadata=metadata)
    text = publisher.text_file(row["id"], "skills/test-skill/SKILL.md")["text"]
    assert text.startswith("<!-- --- provenance -->\n---\n")
    assert "name: New name" in text


def test_test_then_promote_withdraw_restore_preserves_signed_bytes(publisher, source):
    row = draft(publisher, source)
    preview = publisher.preview(row["id"])
    assert preview["skills"] == preview["experts"] == preview["packages"] == 1
    assert publisher.latest()["release"] is None
    publisher.publish_test(row["id"], row["revision"], notes="测试")
    assert publisher.latest()["release"] is None
    with pytest.raises(ContentError):
        publisher.download("1.0.0")
    baseline = publisher.download("1.0.0", test_access=True)
    publisher.transition("1.0.0", "promote")
    assert publisher.latest()["release"]["status"] == "stable"
    assert publisher.download("1.0.0") == baseline
    publisher.transition("1.0.0", "withdraw")
    assert publisher.latest()["release"] is None
    with pytest.raises(ContentError):
        publisher.download("1.0.0", test_access=True)
    publisher.transition("1.0.0", "restore")
    publisher.transition("1.0.0", "promote")
    assert publisher.download("1.0.0") == baseline
    payload, signature = baseline
    public = publisher.signing_key.public_key()
    assert (
        verify_release(
            payload,
            signature,
            {key_id(public): public},
            app_version="1.0.2",
            capabilities={"python"},
        ).catalog.version
        == "1.0.0"
    )


def test_edit_uses_revision_conflicts_and_keeps_released_version(publisher, source):
    row = draft(publisher, source)
    publisher.publish_test(row["id"], row["revision"], notes="first")
    publisher.transition("1.0.0", "promote")
    before = publisher.download("1.0.0")
    metadata = validate_source(source).model_dump()
    metadata["version"] = "1.0.1"
    updated = publisher.edit_draft(
        row["id"],
        row["revision"],
        metadata=metadata,
        replacements={"skills/test-skill/SKILL.md": b"---\nname: test\n---\nupdated skill"},
    )
    with pytest.raises(ContentError, match="changed"):
        publisher.edit_draft(row["id"], row["revision"], metadata=metadata)
    preview = publisher.preview(row["id"])
    assert preview["changed"] == ["skills/test-skill/SKILL.md"]
    publisher.publish_test(updated["id"], updated["revision"], notes="second")
    assert publisher.download("1.0.0") == before
    assert publisher.latest()["release"]["version"] == "1.0.0"


def test_cannot_republish_version_or_publish_damaged_draft(publisher, source):
    row = draft(publisher, source)
    publisher.publish_test(row["id"], row["revision"], notes="first")
    with pytest.raises(ContentError, match="immutable"):
        publisher.publish_test(row["id"], row["revision"], notes="overwrite")
    _, _, location = publisher.draft(row["id"])
    (location / "skills/test-skill/SKILL.md").write_text("changed after import", encoding="utf-8")
    with pytest.raises(ContentError, match="differs"):
        publisher.publish_test(row["id"], row["revision"], notes="broken")


def test_bad_draft_save_and_concurrent_writer_leave_current_source(publisher, source):
    row = draft(publisher, source)
    with pytest.raises(ContentError):
        publisher.edit_draft(row["id"], row["revision"], replacements={"../escape": b"x"})
    assert publisher.draft(row["id"])[0] == row
    with content_lock(publisher.root), pytest.raises(ContentError, match="busy"):
        publisher.edit_draft(row["id"], row["revision"])
    assert publisher.draft(row["id"])[0] == row


def test_receipt_contains_only_validated_identity_and_bounded_status(publisher, source):
    row = draft(publisher, source)
    publisher.publish_test(row["id"], row["revision"], notes="first")
    identity = {
        "account_id": "account",
        "member_id": "member",
        "session_id": "session",
        "business_file": "not allowed",
    }
    publisher.record_receipt(identity, version="1.0.0", status="installed")
    receipts = publisher.overview()["receipts"]
    assert len(receipts) == 1
    assert "business_file" not in receipts[0]
    with pytest.raises(ContentError):
        publisher.record_receipt(
            identity, version="1.0.0", status="failed", error_code="a business transcript"
        )
    assert len(publisher.overview()["receipts"]) == 1


def test_unsigned_operator_upload_still_validates_all_resources(publisher, source):
    document = json.loads((source / "catalog.json").read_bytes())
    document["experts"][0]["packages"] = ["missing"]
    (source / "catalog.json").write_bytes(canonical_json(document))
    with pytest.raises(ContentError):
        draft(publisher, source)


def test_deep_store_paths_roundtrip_on_windows_and_linux(tmp_path, source):
    root = tmp_path / ("deep-" * 15) / ("nested-" * 10) / ("content-" * 10)
    publisher = ContentPublisher(root, Ed25519PrivateKey.generate())
    row = draft(publisher, source)
    publisher.publish_test(row["id"], row["revision"], notes="long path regression")
    publisher.transition("1.0.0", "promote")
    assert publisher.download("1.0.0")[0]


def test_editor_metadata_and_runtime_skill_stay_in_agreement(publisher, source):
    row = draft(publisher, source)
    metadata = validate_source(source).model_dump()
    metadata["skills"][0]["name"] = "新的名称"
    row = publisher.edit_draft(row["id"], row["revision"], metadata=metadata)
    assert "新的名称" in publisher.text_file(row["id"], "skills/test-skill/SKILL.md")["text"]
    publisher.edit_draft(
        row["id"],
        row["revision"],
        replacements={
            "skills/test-skill/SKILL.md": "---\nname: 源码编辑\ndescription: 更新说明\n---\n保留正文".encode()
        },
    )
    skill = publisher.draft(row["id"])[1].skills[0]
    assert (skill.name, skill.description) == ("源码编辑", "更新说明")


def test_expert_edit_changes_manifest_and_rejects_stale_revision(publisher, source):
    manifest = source / "experts/tax-expert/manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{"label":{"zh":"旧名称"},"custom":"preserved"}', encoding="utf-8")
    metadata = json.loads((source / "catalog.json").read_bytes())
    metadata["experts"][0]["assets"] = [
        {"source": "experts/tax-expert/manifest.json", "target": ".kxcz/manifest.json"}
    ]
    from octop.infra.content.catalog import inventory_files

    metadata["files"] = {p: f.model_dump() for p, f in inventory_files(source).items()}
    (source / "catalog.json").write_bytes(canonical_json(metadata))
    row = draft(publisher, source)
    fields = {
        "name": "新专家",
        "description": "新说明",
        "icon_name": "globe-white",
        "packages": ["tax"],
        "skills": [],
    }
    publisher.edit_expert(row["id"], row["revision"], "tax-expert", fields)
    updated = publisher.text_file(row["id"], "experts/tax-expert/manifest.json")
    manifest_data = json.loads(updated["text"])
    assert manifest_data["label"]["zh"] == "新专家" and manifest_data["custom"] == "preserved"
    with pytest.raises(ContentError, match="changed"):
        publisher.edit_expert(row["id"], row["revision"], "tax-expert", fields)


def test_receipt_follows_device_across_session_refresh(publisher, source):
    row = draft(publisher, source)
    publisher.publish_test(row["id"], row["revision"], notes="QA")
    identity = {
        "account_id": "a",
        "member_id": "m",
        "session_id": "first",
        "device_id": "device",
        "device_name": "QA",
    }
    publisher.record_receipt(identity, version="1.0.0", status="downloaded")
    publisher.record_receipt(
        {**identity, "session_id": "second"}, version="1.0.0", status="installed"
    )
    receipts = publisher.overview()["receipts"]
    assert len(receipts) == 1 and receipts[0]["session_id"] == "second"
