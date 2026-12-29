"""The customer ZIP may only contain approved components for the embedded application."""

import base64
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from scripts.windows import build_tax_advisor as advisor

SHELL = "program/caishui-ui-shell.exe"
LIB = "program/Qt5Core.dll"


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    source = tmp_path / "installed"
    program = source / "versions" / advisor.RELEASE / "program"
    program.mkdir(parents=True)
    (program / "caishui-ui-shell.exe").write_bytes(b"MZ-app")
    (program / "Qt5Core.dll").write_bytes(b"base")
    (program / "profile.db").write_bytes(b"private")
    (source / "state.json").write_bytes(b"private")
    payload = {
        "release_id": advisor.RELEASE,
        "version": "2.0.0.1220",
        "channel": "stable",
        "platform": "windows-x64",
        "source_commit": advisor.REVISION,
        "files": [
            {"path": SHELL, "size": 6, "sha256": hashlib.sha256(b"MZ-app").hexdigest()},
            {"path": LIB, "size": 4, "sha256": hashlib.sha256(b"base").hexdigest()},
            {
                "path": "program/invoice-turnover-template.xlsx",
                "size": 4,
                "sha256": hashlib.sha256(b"test").hexdigest(),
            },
            {"path": "samples/test.txt", "size": 0, "sha256": hashlib.sha256(b"").hexdigest()},
        ],
    }
    (program / "invoice-turnover-template.xlsx").write_bytes(b"test")
    cli = tmp_path / "tax-advisor-cli.exe"
    analysis = tmp_path / "tax-analysis.exe"
    header = b"MZ" + bytes(58) + (64).to_bytes(4, "little") + b"PE\0\0\x4c\x01"
    cli.write_bytes(header + advisor.REVISION[:8].encode("utf-16le"))
    analysis.write_bytes(header + advisor.REVISION[:8].encode("ascii"))
    embedded = tmp_path / "tax-embedded.exe"
    embedded.write_bytes(header + "2.0.0.1220".encode("utf-16le"))
    overlay = program.parent
    x64 = header[:-2] + b"\x64\x86"
    monkeypatch.setattr(advisor, "FONT_HASH", hashlib.sha256(x64).hexdigest())
    for name in advisor.REQUIRED:
        asset = program / name
        asset.parent.mkdir(parents=True, exist_ok=True)
        data = b"new\n" if name in advisor.ASSETS else x64
        asset.write_bytes(data)
        payload["files"].append(
            {
                "path": "program/" + name,
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    encoded = base64.b64encode(json.dumps(payload).encode()).decode()
    manifest = json.dumps({"payload": encoded}).encode()
    monkeypatch.setattr(advisor, "MANIFEST_SHA256", hashlib.sha256(manifest).hexdigest())
    (source / advisor.MANIFEST).parent.mkdir()
    (source / advisor.MANIFEST).write_bytes(manifest)
    advisor.seal_overlay(overlay, source)
    return source, cli, analysis, embedded, overlay, tmp_path / "tax-advisor"


def test_only_pinned_files_and_helpers_are_staged(bundle):
    source, cli, analysis, embedded, overlay, output = bundle
    advisor.stage(*bundle)
    assert {p.relative_to(output).as_posix() for p in output.rglob("*") if p.is_file()} == {
        LIB,
        "program/invoice-turnover-template.xlsx",
        *("program/" + filename for filename in advisor.REQUIRED),
        "manifest.json",
        "revision.txt",
        "embedded.sha256",
        "program/tax-embedded.exe",
        "program/tax-advisor-cli.exe",
        "program/tax-analysis.exe",
        "cli.sha256",
        "analysis.sha256",
    }
    assert (output / "manifest.json").read_bytes() == (source / advisor.MANIFEST).read_bytes()
    assert (output / "revision.txt").read_text().strip() == advisor.REVISION
    assert (output / "program/report-center-batch.py").read_bytes() == b"new\n"
    assert (output / "program/pension-data/initial.json").read_bytes() == b"new\n"
    for helper, checksum in [
        (cli, "cli.sha256"),
        (analysis, "analysis.sha256"),
        (embedded, "embedded.sha256"),
    ]:
        assert (output / "program" / helper.name).read_bytes() == helper.read_bytes()
        assert (output / checksum).read_text().strip() == hashlib.sha256(
            helper.read_bytes()
        ).hexdigest()
    with pytest.raises(ValueError, match="new tax advisor output"):
        advisor.stage(*bundle)


@pytest.mark.parametrize(
    "problem",
    [
        "manifest",
        "runtime",
        "cli",
        "analysis",
        "installation",
        "wrong_arch",
        "old_app",
        "overlay",
        "revision",
        "worker_arch",
    ],
)
def test_tampering_or_missing_helpers_cannot_leave_a_partial_bundle(bundle, problem):
    source, cli, analysis, embedded, overlay, output = bundle
    if problem == "manifest":
        (source / advisor.MANIFEST).write_bytes(b"{}")
    elif problem == "runtime":
        (source / "versions" / advisor.RELEASE / LIB).write_bytes(b"fake")
    elif problem == "installation":
        output = source / "unexpected"
    elif problem == "wrong_arch":
        cli.write_bytes(cli.read_bytes().replace(b"\x4c\x01", b"\x64\x86"))
    elif problem == "old_app":
        embedded.write_bytes(analysis.read_bytes())
    elif problem == "overlay":
        (overlay / "program/pension-data/initial.json").write_bytes(b"old\n")
    elif problem == "revision":
        receipt = overlay / "files.json"
        receipt.write_text(receipt.read_text().replace(advisor.REVISION, "old"))
    elif problem == "worker_arch":
        (overlay / "program/runtime/native64/word-export-worker.exe").write_bytes(cli.read_bytes())
    else:
        (cli if problem == "cli" else analysis).unlink()
    with pytest.raises(ValueError):
        advisor.stage(source, cli, analysis, embedded, overlay, output)
    assert not output.exists()


def _archive(path: Path, files: dict[str, bytes]):
    with ZipFile(path, "w") as package:
        for name, data in files.items():
            package.writestr(advisor.PREFIX + name, data)


def test_reused_customer_archive_is_checked_against_approved_inputs(bundle, tmp_path):
    _, cli, analysis, embedded, overlay, output = bundle
    advisor.stage(*bundle)
    files = {
        f.relative_to(output).as_posix(): f.read_bytes() for f in output.rglob("*") if f.is_file()
    }
    archive = tmp_path / "customer.zip"
    _archive(archive, files)
    advisor.verify_archive(archive, cli, analysis, embedded, overlay)
    with pytest.raises(ValueError):
        advisor.verify_archive(archive, None, None, None, None, optional=True)
    for change in (
        {**files, "program/profile.db": b"private"},
        {**files, SHELL: b"MZ-bad"},
        {**files, "program/tax-embedded.exe": b"MZ-bad"},
        {**files, "program/runtime/native64/word-export-worker.exe": b"MZ-bad"},
        {**files, "program/tax-advisor-cli.exe": b"MZ-bad"},
        {k: v for k, v in files.items() if k != "analysis.sha256"},
        {},
    ):
        _archive(archive, change)
        with pytest.raises(ValueError):
            advisor.verify_archive(archive, cli, analysis, embedded, overlay)
    advisor.verify_archive(archive, None, None, None, None, optional=True)


def test_no_local_inventory_can_override_a_signed_worker(bundle):
    source, cli, analysis, embedded, overlay, output = bundle
    receipt = overlay / "files.json"
    changed = json.loads(receipt.read_text())
    path = "report-center-batch.py"
    (overlay / "program" / path).write_bytes(b"changed")
    changed["files"][path] = [7, hashlib.sha256(b"changed").hexdigest()]
    receipt.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="unapproved worker"):
        advisor.stage(*bundle)
    assert not output.exists()
