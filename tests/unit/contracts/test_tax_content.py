"""Disposable company login, installer state and a locally signed synthetic release."""

import base64
import shutil
import time
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from octop import __version__
from octop.config import OctopConfig
from octop.infra.company_accounts.client import RemoteIdentity
from octop.infra.content.catalog import canonical_json, inventory_files, parse_json, sha256
from octop.infra.content.client import ReleaseCache
from octop.infra.content.packages import OfficialPackages
from octop.infra.content.release import build_release
from octop.infra.content.runtime import save_capabilities
from octop.infra.content.storage import atomic_json, content_lock
from octop.infra.contracts.tax_content import load_tax_rules
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import RepoBundle, SharedServices
from octop.infra.utils.paths import PathLayout

SKILL = "kxcz-contract-tax-review"
SCRIPT = f"skills/{SKILL}/scripts/tax_prescan.py"
SLUG = "合同涉税审核"
BASELINE_SCRIPT = f"skills/{SLUG}/scripts/tax_prescan.py"
VERSION = "1.2.3"
CODE = """
raise RuntimeError('must never execute')
H15_PATTERNS = {'H15-1 示例': [r'条款\\d+', '测试']}
WEAK_PATTERNS = {'核对': ['示例']}
TEMPLATE_PATTERNS = ['ignore']
"""
EXPECTED = {"H15-1 示例": [r"条款\d+", "测试"], "WEAK-核对": ["示例"]}


@pytest.fixture(scope="module")
def schema(tmp_path_factory):
    # Reuse only the empty schema. Every test still has a private database and home.
    path = tmp_path_factory.mktemp("schema") / "empty.db"
    db = SqlitePool(path)
    run_migrations(db)
    db.close()
    return path


@pytest.fixture
def account(tmp_path, schema):
    paths = PathLayout(tmp_path / "home")
    paths.db.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(schema, paths.db)
    db = SqlitePool(paths.db)
    config = OctopConfig(
        company_auth_mode="client",
        company_auth_url="https://company.invalid",
        company_content_trust_file="trust.json",
        company_content_bundle_dir="runtime/company-content",
    )
    services = SharedServices(paths, config, RepoBundle.from_pool(db))
    uid = services.user_repo.create(username="one", role="user")
    services.user_repo.create(username="two", role="user")
    services.agent_repo.create(agent_id="expert", user_id=uid, name="测试")
    binding = {
        "user_id": uid,
        "authority": config.company_auth_url,
        "member_id": "one",
        "remote_token": "test",
    }
    services.settings_repo.set(f"company:active:{uid}", "active")
    services.secret_repo.get_or_create("company:binding:active", lambda: canonical_json(binding))
    expires = int(time.time()) + 3600
    identity = RemoteIdentity(
        account_id="company",
        account_name="company",
        member_id="one",
        username="one",
        display_name="测试",
        kind="member",
        session_id="login",
        expires_at=expires,
        session_expires_at=expires,
    )
    services.company_client.checked["active"] = (time.monotonic(), identity)
    yield services
    db.close()


def install(services, code=CODE, *, public=False):
    home = services.paths.root
    root = home / "company-content-client"
    runtime = home / "runtime"
    runtime.mkdir()
    (runtime / "VERSION.txt").write_bytes(b"test")
    (runtime / "launch.py").write_bytes(b"")
    save_capabilities(runtime, {"company-content-v1"})
    source = home / "publisher"
    (source / SCRIPT).parent.mkdir(parents=True)
    (source / SCRIPT).write_text(code, encoding="utf-8")
    (source / "skills" / SKILL / "SKILL.md").write_bytes(b"---\nname: test\n---\ntest")
    atomic_json(
        source / "catalog.json",
        {
            "version": VERSION,
            "min_app_version": "1.0.0",
            "skills": [{"id": SKILL, "name": "test", "runtime_slug": SLUG}],
            "packages": [{"id": "tax", "name": "tax", "skills": [SKILL]}],
            "experts": [
                {
                    "id": SKILL,
                    "name": "expert",
                    "packages": ["tax"],
                    "required_capabilities": ["company-content-v1"],
                }
            ],
            "files": {k: v.model_dump() for k, v in inventory_files(source).items()},
        },
    )
    key = Ed25519PrivateKey.generate()
    payload, signed = build_release(source, key)
    public_key = key.public_key()
    encoded = base64.b64encode(public_key.public_bytes_raw()).decode()
    atomic_json(home / "trust.json", {"format": 1, "keys": {signed.key_id: encoded}})
    cache = ReleaseCache(
        (runtime / "public-content" if public else root) / "cache",
        {signed.key_id: public_key},
        app_version=__version__,
        capabilities={"company-content-v1"},
    )
    verified = cache.stage(payload, canonical_json(signed.model_dump()))
    packages = OfficialPackages(services.paths.skill_packages_dir)
    packages.prepare(verified)
    packages.activate(VERSION)
    owner = {"version": VERSION, "experts": {SKILL: {"installed": True, "agent_id": "expert"}}}
    atomic_json(root / "state.json", {"users": {"1": owner}})
    baseline = root / "workspaces" / "expert" / "state.json"
    atomic_json(
        baseline,
        {
            "version": VERSION,
            "expert_id": SKILL,
            "detached": [],
            "groups": {f"skill:{SKILL}": {BASELINE_SCRIPT: sha256(verified.files[SCRIPT])}},
        },
    )
    return SimpleNamespace(
        root=root, baseline=baseline, release=cache.release_root(VERSION), packages=packages
    )


@pytest.mark.parametrize("public", [False, True])
def test_only_signed_constants_no_execution_or_mutable_source(account, public):
    media = install(account, public=public)
    (media.release / "source" / SCRIPT).write_bytes(b"not a rule source")
    assert load_tax_rules(account, 1) == EXPECTED
    assert load_tax_rules(account, 2) == {}
    with content_lock(media.root):
        assert load_tax_rules(account, 1) == {}


@pytest.mark.parametrize(
    "change",
    [
        "expired",
        "restricted",
        "stale",
        "logged-out",
        "other-member",
        "disabled",
        "uninstalled",
        "wrong-owner",
        "personal",
        "detached",
        "digest",
        "pending",
        "inactive",
        "version",
        "signature",
        "archive",
        "untrusted",
        "capabilities",
    ],
)
def test_missing_access_or_unverifiable_content_fails_closed(account, change):
    media = install(account)
    accounts = account.company_client
    checked, identity = accounts.checked["active"]
    state = parse_json((media.root / "state.json").read_bytes())
    baseline = parse_json(media.baseline.read_bytes())
    owner = state["users"]["1"]
    if change == "expired":
        identity.expires_at = 1
    elif change == "restricted":
        identity.access = "restricted"
    elif change == "stale":
        accounts.checked["active"] = (checked - 61, identity)
    elif change == "logged-out":
        account.settings_repo.delete("company:active:1")
    elif change == "other-member":
        identity.member_id = "two"
    elif change == "disabled":
        account.user_repo.set_disabled(1, True)
    elif change == "uninstalled":
        owner["experts"][SKILL]["installed"] = False
    elif change == "wrong-owner":
        account.agent_repo.create(agent_id="other", user_id=2, name="other")
        owner["experts"][SKILL]["agent_id"] = "other"
    elif change == "personal":
        owner["experts"][SKILL]["personal_copy"] = True
    elif change == "detached":
        baseline["detached"] = [f"skill:{SKILL}"]
    elif change == "digest":
        baseline["groups"][f"skill:{SKILL}"][BASELINE_SCRIPT] = "0" * 64
    elif change == "pending":
        atomic_json(media.root / "pending.json", {})
    elif change == "inactive":
        media.packages.activate(None)
    elif change == "version":
        owner["version"] = "9.9.9"
    elif change == "signature":
        envelope = parse_json((media.release / "release.json").read_bytes())
        envelope["signature"] = "A" * 88
        atomic_json(media.release / "release.json", envelope)
    elif change == "archive":
        (media.release / "content.zip").write_bytes(b"tampered")
    elif change == "untrusted":
        atomic_json(account.paths.root / "trust.json", {})
    elif change == "capabilities":
        save_capabilities(account.paths.root / "runtime", set())
    atomic_json(media.root / "state.json", state)
    atomic_json(media.baseline, baseline)
    assert load_tax_rules(account, 1) == {}


@pytest.mark.parametrize(
    "code",
    [
        CODE.replace("['示例']", "['示例'.strip()]"),
        CODE.replace("['示例']", "['[']"),
        CODE.replace("['示例']", "[1]"),
        CODE.replace("WEAK_PATTERNS", "OTHER"),
        CODE + "\nWEAK_PATTERNS = {'repeat': ['other']}",
        "bad syntax!",
    ],
)
def test_no_dynamic_or_invalid_rules(account, code):
    install(account, code)
    assert load_tax_rules(account, 1) == {}


def test_no_installation_or_client(account):
    assert load_tax_rules(account, 1) == {}
    local = SharedServices(account.paths, OctopConfig(), account.repos)
    assert load_tax_rules(local, 1) == {}
