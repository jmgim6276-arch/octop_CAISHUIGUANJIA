"""Customer media must contain only the exact 税参谋 runtime and its two helpers."""

import base64
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from scripts.windows import build_tax_advisor as advisor

SHELL = "program/caishui-ui-shell.exe"


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    source = tmp_path / "installed"
    program = source / "versions" / advisor.RELEASE / "program"
    program.mkdir(parents=True)
    (program / "caishui-ui-shell.exe").write_bytes(b"MZ-app")
    (program / "profile.db").write_bytes(b"private")
    (source / "state.json").write_bytes(b"private")
    payload = {
        "release_id": advisor.RELEASE,
        "version": "2.0.0.1208",
        "platform": "windows-x64",
        "source_commit": "8ef6731ec02398dae3fda15bdb3791197ed91491",
        "files": [
            {"path": SHELL, "size": 6, "sha256": hashlib.sha256(b"MZ-app").hexdigest()},
            {"path": "samples/test.txt", "size": 0, "sha256": hashlib.sha256(b"").hexdigest()},
        ],
    }
    encoded = base64.b64encode(json.dumps(payload).encode()).decode()
    manifest = json.dumps({"payload": encoded}).encode()
    monkeypatch.setattr(advisor, "MANIFEST_SHA256", hashlib.sha256(manifest).hexdigest())
    (source / advisor.MANIFEST).parent.mkdir()
    (source / advisor.MANIFEST).write_bytes(manifest)
    cli = tmp_path / "tax-advisor-cli.exe"
    analysis = tmp_path / "tax-analysis.exe"
    header = b"MZ" + bytes(58) + (64).to_bytes(4, "little") + b"PE\0\0\x4c\x01"
    cli.write_bytes(header + b"-cli")
    analysis.write_bytes(header + b"-analysis")
    return source, cli, analysis, tmp_path / "tax-advisor"


def test_only_pinned_files_and_helpers_are_staged(bundle):
    source, cli, analysis, output = bundle
    advisor.stage(*bundle)
    assert {p.relative_to(output).as_posix() for p in output.rglob("*") if p.is_file()} == {
        SHELL,
        "manifest.json",
        "program/tax-advisor-cli.exe",
        "program/tax-analysis.exe",
        "cli.sha256",
        "analysis.sha256",
    }
    assert (output / "manifest.json").read_bytes() == (source / advisor.MANIFEST).read_bytes()
    for helper, checksum in [(cli, "cli.sha256"), (analysis, "analysis.sha256")]:
        assert (output / "program" / helper.name).read_bytes() == helper.read_bytes()
        assert (output / checksum).read_text().strip() == hashlib.sha256(
            helper.read_bytes()
        ).hexdigest()
    with pytest.raises(ValueError, match="new tax advisor output"):
        advisor.stage(*bundle)


@pytest.mark.parametrize(
    "problem", ["manifest", "runtime", "cli", "analysis", "installation", "wrong_arch"]
)
def test_tampering_or_missing_helpers_cannot_leave_a_partial_bundle(bundle, problem):
    source, cli, analysis, output = bundle
    if problem == "manifest":
        (source / advisor.MANIFEST).write_bytes(b"{}")
    elif problem == "runtime":
        (source / "versions" / advisor.RELEASE / SHELL).write_bytes(b"MZ-bad")
    elif problem == "installation":
        output = source / "unexpected"
    elif problem == "wrong_arch":
        cli.write_bytes(cli.read_bytes().replace(b"\x4c\x01", b"\x64\x86"))
    else:
        (cli if problem == "cli" else analysis).unlink()
    with pytest.raises(ValueError):
        advisor.stage(source, cli, analysis, output)
    assert not output.exists()


def _archive(path: Path, files: dict[str, bytes]):
    with ZipFile(path, "w") as package:
        for name, data in files.items():
            package.writestr(advisor.PREFIX + name, data)


def test_reused_customer_archive_is_checked_against_approved_inputs(bundle, tmp_path):
    _, cli, analysis, output = bundle
    advisor.stage(*bundle)
    files = {
        f.relative_to(output).as_posix(): f.read_bytes() for f in output.rglob("*") if f.is_file()
    }
    archive = tmp_path / "customer.zip"
    _archive(archive, files)
    advisor.verify_archive(archive, cli, analysis)
    with pytest.raises(ValueError):
        advisor.verify_archive(archive, None, None, optional=True)
    for change in (
        {**files, "program/profile.db": b"private"},
        {**files, SHELL: b"MZ-bad"},
        {**files, "program/tax-advisor-cli.exe": b"MZ-bad"},
        {k: v for k, v in files.items() if k != "analysis.sha256"},
        {},
    ):
        _archive(archive, change)
        with pytest.raises(ValueError):
            advisor.verify_archive(archive, cli, analysis)
    advisor.verify_archive(archive, None, None, optional=True)
