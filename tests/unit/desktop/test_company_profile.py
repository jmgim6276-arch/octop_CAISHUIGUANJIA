"""The native company identity must follow the ZIP that customers receive."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

_PATH = Path(__file__).resolve().parents[3] / "desktop/portable/desktop_profile.py"
_SPEC = importlib.util.spec_from_file_location("desktop_profile", _PATH)
assert _SPEC and _SPEC.loader
profile = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(profile)


def archive(tmp_path, url="https://csgj.uf-tree.com/", **changes):
    target = tmp_path / "customer.zip"
    value = {"format": 1, "company_auth_url": url, "content_version": "2026.11.11", **changes}
    with ZipFile(target, "w") as package:
        for name in ["client.json", "trust.json", "content.zip", "release.json"]:
            package.writestr(
                "KXCZ-windows-amd64/company-content/" + name,
                json.dumps(value) if name == "client.json" else "fixture",
            )
    return target


def test_native_company_address_comes_from_embedded_zip(tmp_path):
    assert (
        profile.company_authority(archive(tmp_path), "windows-amd64") == "https://csgj.uf-tree.com"
    )


def test_generic_zip_stays_local_but_cannot_satisfy_company_request(tmp_path):
    path = tmp_path / "local.zip"
    with ZipFile(path, "w") as package:
        package.writestr("KXCZ-windows-amd64/VERSION.txt", "octop_version=1.0.2")
    assert profile.company_authority(path, "windows-amd64") == ""
    with pytest.raises(ValueError, match="four public"):
        profile.company_authority(path, "windows-amd64", required=True)


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:8190", "http://[::1]:8190", "https://example.com/api"]
)
def test_loopback_qa_and_https_prefix_are_supported(tmp_path, url):
    assert profile.company_authority(archive(tmp_path, url), "windows-amd64") == url


@pytest.mark.parametrize(
    "url",
    [
        "http://public.example",
        "https://user:secret@example.com",
        "https://example.com?x=1",
        "https://example.com/#fragment",
        'https://example.com/";echo x',
        "https://example.com/$(echo-x)",
        "https://example.com/`echo-x`",
        "https://example.com/%PATH%",
        "https://example.com/\n-Xmain.companyAccountURL=other",
        "https://example.com:99999",
        "",
    ],
)
def test_unsafe_native_linker_inputs_are_rejected(tmp_path, url):
    with pytest.raises(ValueError):
        profile.company_authority(archive(tmp_path, url), "windows-amd64")


@pytest.mark.parametrize(
    "changes", [{"format": True}, {"format": 2}, {"content_version": ""}, {"extra": 1}]
)
def test_malformed_profiles_are_rejected(tmp_path, changes):
    with pytest.raises(ValueError, match="profile"):
        profile.company_authority(archive(tmp_path, **changes), "windows-amd64")


def test_duplicate_profile_cannot_choose_a_different_native_identity(tmp_path):
    path = archive(tmp_path)
    with pytest.warns(UserWarning, match="Duplicate name"), ZipFile(path, "a") as package:
        package.writestr("KXCZ-windows-amd64/company-content/client.json", "{}")
    with pytest.raises(ValueError, match="four public"):
        profile.company_authority(path, "windows-amd64")


def test_large_profile_is_rejected_before_decompression(tmp_path):
    path = archive(tmp_path, content_version="x" * 16_384)
    with pytest.raises(ValueError, match="size limit"):
        profile.company_authority(path, "windows-amd64")


def test_wrong_platform_does_not_silently_build_a_generic_shell(tmp_path):
    with pytest.raises(ValueError, match="platform"):
        profile.company_authority(archive(tmp_path), "windows-arm64")


def test_incomplete_company_folder_does_not_become_a_generic_shell(tmp_path):
    path = tmp_path / "incomplete.zip"
    with ZipFile(path, "w") as package:
        package.writestr("KXCZ-windows-amd64/company-content/", "")
    with pytest.raises(ValueError, match="four public"):
        profile.company_authority(path, "windows-amd64")


def test_build_cli_emits_only_the_native_address(tmp_path):
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            str(_PATH),
            "--archive",
            str(archive(tmp_path)),
            "--platform",
            "windows-amd64",
            "--require-company",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "https://csgj.uf-tree.com"
    assert result.stderr == ""


@pytest.mark.parametrize("scenario", ["ok", "old", "missing", "bilingual", "no-dashboard"])
def test_new_customer_profile_requires_matching_service_and_ui(tmp_path, scenario):
    url = "https://csgj.uf-tree.com/v2"
    if scenario == "old":
        url = url.removesuffix("/v2")
    generation = "" if scenario == "missing" else "v2"
    path = archive(tmp_path, url)
    if scenario != "no-dashboard":
        with ZipFile(path, "a") as package:
            prefix = "KXCZ-windows-amd64/packages/octop/dashboard/"
            package.writestr(prefix + "index.html", '<html lang="zh-CN"></html>')
            package.writestr(prefix + "assets/zh.abc.js", "fixture")
            if scenario == "bilingual":
                package.writestr(prefix + "assets/en.abc.js", "fixture")
    if scenario == "ok":
        profile.check_generation(path, "windows-amd64", url, generation)
    else:
        with pytest.raises(ValueError, match="clean registration"):
            profile.check_generation(path, "windows-amd64", url, generation)
