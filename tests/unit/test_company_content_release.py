"""Release contracts: a valid company source travels intact, bad input never installs."""

import base64
import io
import json
import stat
import zipfile

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from octop.infra.content.catalog import (
    ContentCatalog,
    ContentError,
    canonical_json,
    content_path,
    inventory_files,
    parse_json,
    sha256,
    validate_source,
)
from octop.infra.content.release import build_release, key_id, verify_release


@pytest.fixture(name="source")
def source_fixture(tmp_path):
    root = tmp_path / "source"
    skill = root / "skills" / "test-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: 测试技能\n---\n技能正文", encoding="utf-8")
    (skill / "config.json").write_text('{"precision":2}', encoding="utf-8")
    catalog = {
        "format": 1,
        "version": "1.0.0",
        "min_app_version": "1.0.2",
        "skills": [{"id": "test-skill", "name": "测试技能", "runtime_slug": "测试技能"}],
        "packages": [{"id": "tax", "name": "税务包", "skills": ["test-skill"]}],
        "experts": [
            {
                "id": "tax-expert",
                "name": "税务专家",
                "packages": ["tax"],
                "required_capabilities": ["python"],
            }
        ],
        "files": {p: f.model_dump() for p, f in inventory_files(root).items()},
    }
    (root / "catalog.json").write_bytes(canonical_json(catalog))
    return root


def verify(payload, envelope, key, **kwargs):
    options = {"app_version": "1.0.2", "capabilities": {"python"}, **kwargs}
    return verify_release(
        payload, envelope, {key_id(key.public_key()): key.public_key()}, **options
    )


def test_reproducible_signed_release_keeps_chinese_and_resources(source):
    key = Ed25519PrivateKey.generate()
    payload, signed = build_release(source, key)
    assert build_release(source, key) == (payload, signed)
    verified = verify(payload, canonical_json(signed.model_dump()), key)
    assert verified.catalog.skills[0].name == "测试技能"
    assert (
        verified.files["skills/test-skill/SKILL.md"]
        == (source / "skills/test-skill/SKILL.md").read_bytes()
    )
    assert verified.files["skills/test-skill/config.json"] == b'{"precision":2}'


@pytest.mark.parametrize(
    "path",
    [
        "../bad",
        "/bad",
        "C:/bad",
        "a\\b",
        "a//b",
        "a/./b",
        "a/CON.txt",
        "a/file.",
        "a/name ",
        "a/name:stream",
    ],
)
def test_portable_paths_reject_traversal_and_windows_aliases(path):
    with pytest.raises(ContentError):
        content_path(path)


@pytest.mark.parametrize("change", ["missing", "extra", "modified", "private"])
def test_source_inventory_detects_changes_and_private_files(source, change):
    target = source / "skills/test-skill/SKILL.md"
    if change == "missing":
        target.unlink()
    elif change == "modified":
        target.write_text("changed", encoding="utf-8")
    else:
        (target.parent / (".env" if change == "private" else "extra.txt")).write_text(
            "x", encoding="utf-8"
        )
    with pytest.raises(ContentError):
        validate_source(source)


@pytest.mark.parametrize("mutation", ["signature", "key", "download", "descriptor"])
def test_corruption_and_wrong_trust_rejected(source, mutation):
    key = Ed25519PrivateKey.generate()
    payload, signed = build_release(source, key)
    envelope = signed.model_dump()
    if mutation == "signature":
        envelope["signature"] = base64.b64encode(bytes(64)).decode()
    elif mutation == "key":
        key = Ed25519PrivateKey.generate()
    elif mutation == "download":
        payload = payload[:-1]
    else:
        envelope["release"]["version"] = "2.0.0"
    with pytest.raises(ContentError):
        verify(payload, canonical_json(envelope), key)


@pytest.mark.parametrize("options", [{"app_version": "1.0.1"}, {"capabilities": set()}])
def test_incompatible_clients_refuse_before_install(source, options):
    key = Ed25519PrivateKey.generate()
    payload, signed = build_release(source, key)
    with pytest.raises(ContentError):
        verify(payload, canonical_json(signed.model_dump()), key, **options)


@pytest.mark.parametrize(
    "mutation",
    ["dependency", "case", "file_directory", "asset", "resource", "alias_self", "alias_shared"],
)
def test_catalog_rejects_inconsistent_graph(source, mutation):
    doc = json.loads((source / "catalog.json").read_text(encoding="utf-8"))
    if mutation == "dependency":
        doc["experts"][0]["packages"] = ["missing"]
    elif mutation == "case":
        doc["files"]["skills/test-skill/skill.md"] = doc["files"]["skills/test-skill/SKILL.md"]
    elif mutation == "file_directory":
        doc["files"]["skills/test-skill/SKILL.md/child"] = doc["files"][
            "skills/test-skill/SKILL.md"
        ]
    elif mutation == "asset":
        doc["experts"][0]["assets"] = [
            {"source": "skills/test-skill/SKILL.md", "target": "inbound/user.txt"}
        ]
    elif mutation == "alias_self":
        doc["experts"][0]["legacy_ids"] = ["tax-expert"]
    elif mutation == "alias_shared":
        doc["experts"][0]["legacy_ids"] = ["old-tax"]
        doc["experts"].append({"id": "another-expert", "name": "Other", "legacy_ids": ["old-tax"]})
    else:
        doc["skills"][0]["resource_mounts"] = ["tools/finance", "tools/finance/child"]
    with pytest.raises(ValueError):
        ContentCatalog.model_validate(doc)


@pytest.mark.parametrize("member", ["../escape", "skills/test-skill/skill.md", "link"])
def test_even_signed_unsafe_archives_rejected(source, member):
    key = Ed25519PrivateKey.generate()
    payload, signed = build_release(source, key)
    output = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(payload)) as original, zipfile.ZipFile(output, "w") as changed:
        for info in original.infolist():
            changed.writestr(info, original.read(info))
        info = zipfile.ZipInfo(member)
        if member == "link":
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
        changed.writestr(info, b"bad")
    payload = output.getvalue()
    envelope = signed.model_dump()
    envelope["release"].update(size=len(payload), sha256=sha256(payload))
    envelope["signature"] = base64.b64encode(
        key.sign(b"KXCZ-CONTENT-RELEASE-v1\x00" + canonical_json(envelope["release"]))
    ).decode()
    with pytest.raises(ContentError):
        verify(payload, canonical_json(envelope), key)


def test_duplicate_json_keys_rejected():
    with pytest.raises(ContentError):
        parse_json(b'{"version":"1.0.0","version":"9.0.0"}')
