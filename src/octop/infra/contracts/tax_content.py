"""Read static tax cues from the account's active, signed company release only."""

from __future__ import annotations

import ast
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING

from octop import __version__
from octop.infra.content.bundle import read_bounded
from octop.infra.content.catalog import parse_json, sha256
from octop.infra.content.client import ReleaseCache
from octop.infra.content.packages import OfficialPackages
from octop.infra.content.release import MAX_ARCHIVE_BYTES, verify_release
from octop.infra.content.runtime import bundle_capabilities, trusted_keys
from octop.infra.content.storage import content_lock, store_path
from octop.infra.errors import OctopError

if TYPE_CHECKING:
    from octop.infra.db.services import SharedServices

_SKILL = "kxcz-contract-tax-review"
_SCRIPT = f"skills/{_SKILL}/scripts/tax_prescan.py"
_GROUP = f"skill:{_SKILL}"


def _authorized(services: SharedServices, uid: int) -> bool:
    """Reuse a fresh check made by company authentication. Never refresh over the network."""
    accounts = services.company_client
    if accounts is None:
        return False
    ref = services.settings_repo.get(f"company:active:{uid}")
    if not ref or ref in accounts.failures:
        return False
    cached = accounts.checked.get(ref)
    if not cached or time.monotonic() - cached[0] >= 60:
        return False
    user = services.user_repo.get(uid)
    identity = cached[1]
    return (
        user is not None
        and not user.disabled
        and identity.access == "full"
        and min(identity.expires_at, identity.session_expires_at) > time.time()
        and accounts.binding(ref, uid)["member_id"] == identity.member_id
    )


def _installed_script(services: SharedServices, uid: int, root: Path) -> bytes | None:
    if (root / "pending.json").exists():
        return None
    version = OfficialPackages(services.paths.skill_packages_dir).version()
    if not version:
        return None
    state = parse_json(read_bounded(root / "state.json", 8 << 20))
    user = state["users"][str(uid)]
    binding = user["experts"][_SKILL]
    if (
        user["version"] != version
        or binding["installed"] is not True
        or binding.get("personal_copy")
    ):
        return None
    agent = services.agent_repo.get(binding["agent_id"])
    if not agent or agent.user_id != uid or not agent.enabled or agent.kind != "expert":
        return None
    # The installer owns this baseline outside the editable expert workspace.
    if not re.fullmatch(r"[A-Za-z0-9_-]+", agent.agent_id):
        return None
    baseline = root / "workspaces" / agent.agent_id
    installed = parse_json(read_bounded(baseline / "state.json", 8 << 20))
    if (
        (baseline / "pending.json").exists()
        or installed["version"] != version
        or installed["expert_id"] != _SKILL
        or _GROUP in installed["detached"]
    ):
        return None
    skill_files = installed["groups"][_GROUP]

    config = services.config
    bundle = (
        services.paths.root / config.company_content_bundle_dir
        if config.company_content_bundle_dir
        else None
    )
    # Use the installer's cache precedence and pinned trust file. Do not call
    # cache.load(), which may repair the cache, or spawn capability probes here.
    cache = ReleaseCache(
        root / "cache",
        trusted_keys(services.paths.root / config.company_content_trust_file),
        app_version=__version__,
        capabilities=bundle_capabilities(bundle, set) if bundle else set(),
        public_root=bundle.parent / "public-content" / "cache" if bundle else None,
    )
    folder = cache.release_root(version)
    release = verify_release(
        read_bounded(folder / "content.zip", MAX_ARCHIVE_BYTES),
        read_bounded(folder / "release.json", 16_384),
        cache.trusted_keys,
        app_version=cache.app_version,
        capabilities=cache.capabilities,
    )
    if release.catalog.version != version:
        return None
    expert = next(e for e in release.catalog.experts if e.id == _SKILL)
    if _SKILL not in expert.skills and not any(
        p.id in expert.packages and _SKILL in p.skills for p in release.catalog.packages
    ):
        return None
    # Installations use the signed runtime slug while the archive uses the stable ID.
    skill = next(s for s in release.catalog.skills if s.id == _SKILL)
    digest = skill_files[f"skills/{skill.runtime_slug}/scripts/tax_prescan.py"]
    script = release.files[_SCRIPT]
    return script if sha256(script) == digest else None


def _static_rules(script: bytes) -> dict[str, list[str]]:
    if len(script) > 256 * 1024:
        return {}
    names = {"H15_PATTERNS", "WEAK_PATTERNS"}
    result: dict[str, list[str]] = {}
    seen: set[str] = set()
    for node in ast.parse(script.decode("utf-8-sig")).body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Name) or target.id not in names:
            continue
        if target.id in seen or not isinstance(node.value, ast.Dict):
            return {}
        seen.add(target.id)
        group = ast.literal_eval(node.value)
        if not group or len(group) != len(node.value.keys):
            return {}
        for key, patterns in group.items():
            if (
                not isinstance(key, str)
                or not key.strip()
                or not isinstance(patterns, list)
                or not patterns
                or not all(isinstance(p, str) and p for p in patterns)
            ):
                return {}
            if target.id == "WEAK_PATTERNS":
                key = "WEAK-" + key
            elif not key.startswith("H15-"):
                return {}
            re.compile("|".join(patterns))
            result[key] = patterns
    return result if seen == names else {}


def load_tax_rules(services: SharedServices, uid: int) -> dict[str, list[str]]:
    """Return optional H15-* and WEAK-* rules, or no rules if trust is uncertain."""
    if (
        services.config.company_auth_mode != "client"
        or not services.config.company_content_trust_file
    ):
        return {}
    try:
        if not _authorized(services, uid):
            return {}
        root = store_path(services.paths.root / "company-content-client")
        if not root.is_dir():
            return {}
        with content_lock(root):
            script = _installed_script(services, uid, root)
            if not script or not _authorized(services, uid):
                return {}
            return _static_rules(script)
    except (
        OctopError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        StopIteration,
        SyntaxError,
        RecursionError,
        OverflowError,
        re.error,
    ):
        return {}
