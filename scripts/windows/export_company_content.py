"""One-time, read-only migration of reviewed development content into a new catalog.

Never exports whole workspaces or model configuration. The source instance is not mutated.
Later edits belong in the catalog/publisher, rather than repeating this migration silently.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
from pathlib import Path

import httpx
from octop_harness.backends import resolve_backend
from octop_harness.backends.workspace import BackendWorkspace

from octop.infra.auth.tokens import sign_token
from octop.infra.content.catalog import (
    ContentCatalog,
    ContentError,
    canonical_json,
    distributable_path,
    inventory_files,
    sha256,
    validate_source,
)
from octop.infra.skills.skill_packages import read_skill_directory

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / ".dev-data/kxcz.db"
PACKAGES = {
    "SXAYFS": "kxcz-common",
    "75E4AN": "kxcz-external-tools",
    "S2Y9TK": "kxcz-audit",
    "YVRPFM": "kxcz-construction",
    "21ZRG8": "kxcz-commerce",
    "W5VTP3": "kxcz-jiangsu-etax",
    "56567R": "kxcz-tax-consulting",
    "130BWC": "kxcz-tax-control",
    "52E577": "kxcz-accounting",
    "AHQ5ZA": "kxcz-daily-finance",
    "213Z8X": "kxcz-financial-analysis",
    "8BPRPS": "kxcz-cross-border",
    "T6X13N": "kxcz-contract-review",
    "H0ZDWC": "kxcz-contract-tax",
    "88FC74": "kxcz-rd-deduction",
    "K2B72F": "kxcz-tax-planning",
    "SQK2KP": "kxcz-risk-self-check",
    "PQF620": "kxcz-tax-calculation",
    "B3M40S": "kxcz-responsibility-audit",
    "DMV43Z": "kxcz-voucher",
}
SLUGS = {
    "合同审查-wuwen": "kxcz-contract-review",
    "合同涉税审核-wuwen": "kxcz-contract-tax-review",
    "研发加计扣除-wuwen": "kxcz-rd-deduction",
    "记账凭证-wuwen": "kxcz-voucher-assistant",
    "税费计算-wuwen": "kxcz-tax-calculator",
    "经济责任审计-wuwen": "kxcz-responsibility-auditor",
    "税务风险自查-wuwen": "kxcz-risk-consultant",
    "tax-planning-consultant": "kxcz-planning-consultant",
}
EXPERTS = {
    "A8GJ4V": "kxcz-general-assistant",
    "2MC5TS": "kxcz-pyramid-assistant",
    "40XF2D": "kxcz-tax-consultant",
    "A5WCQ9": "kxcz-tax-risk",
    "BRY0CP": "kxcz-financial-analysis",
    "0DMQE4": "kxcz-accounting",
    "BWRECW": "kxcz-audit",
    "XHND5T": "kxcz-construction-cost",
    "6MW1XF": "kxcz-cross-border-tax",
    "YJGGD3": "kxcz-rd-deduction",
    "8KC2B6": "kxcz-voucher",
    "N0B503": "kxcz-tax-calculation",
    "N0SYJ4": "kxcz-responsibility-audit",
    "6J8BJP": "kxcz-contract-review",
    "584WX7": "kxcz-contract-tax-review",
    "255T88": "kxcz-risk-self-check",
    "B9FWZT": "kxcz-tax-planning",
}
PROMPTS = ("AGENTS.md", "SOUL.md", "IDENTITY.md", "TOOLS.md", "COMMON.md", "资料清单.md")
HELPERS = (
    "business_delivery.py",
    "official_reference.py",
    "recalculate_workbook.py",
    "build_risk_response.py",
)
MANIFEST_KEYS = {
    "label",
    "description",
    "welcome_message",
    "prompt_files",
    "quick_prompts",
    "task_examples",
}


def read_config():
    with sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True) as connection:
        uid, name, role = connection.execute(
            "SELECT id,username,role FROM users WHERE role='admin' AND disabled=0 ORDER BY username LIMIT 1"
        ).fetchone()
        secret = bytes(connection.execute("SELECT v FROM secrets WHERE k='jwt'").fetchone()[0])
        configs = {
            aid: json.loads(cfg)
            for aid, cfg in connection.execute("SELECT agent_id,config_json FROM agents")
        }
    return sign_token(secret, sub=uid, uname=name, role=role, ttl_seconds=3600), configs


def save(root, path, data):
    destination = root / distributable_path(path)
    if destination.exists() and destination.read_bytes() != data:
        raise ContentError(f"conflicting shared content: {path}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)


async def export(target, version):
    if target.exists():
        raise ContentError("export target already exists; review it instead of overwriting")
    token, configs = await asyncio.to_thread(read_config)
    report = {
        "source": "isolated-development-instance",
        "packages": {},
        "experts": {},
        "excluded": [],
    }
    catalog = {
        "format": 1,
        "version": version,
        "min_app_version": "1.0.2",
        "skills": [],
        "packages": [],
        "experts": [],
        "files": {},
    }
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:8089/api",
        headers={"Authorization": "Bearer " + token},
        timeout=90,
        trust_env=False,
    ) as client:

        async def get(path):
            response = await client.get(path)
            response.raise_for_status()
            return response.json()

        packages = await get("/skill-packages")
        agents = await get("/agents")
        if {p["id"] for p in packages} != set(PACKAGES) or {a["agent_id"] for a in agents} != set(
            EXPERTS
        ):
            raise ContentError("development inventory changed; review explicit migration mapping")
        target.mkdir(parents=True)
        seen = set()
        for package in packages:
            pid = package["id"]
            skills = await get(f"/skill-packages/{pid}/skills")
            ids = []
            for skill in skills:
                slug = skill["slug"]
                sid = SLUGS.get(slug, slug)
                if sid in seen:
                    raise ContentError(f"duplicate skill: {sid}")
                seen.add(sid)
                ids.append(sid)
                files = await asyncio.to_thread(
                    read_skill_directory, ROOT / ".dev-data/skill-packages" / pid / "skills" / slug
                )
                for path, data in files:
                    if path.endswith("/"):
                        continue
                    if "__pycache__" in Path(path).parts or path.endswith((".pyc", ".pyo")):
                        report["excluded"].append(f"{sid}/{path}")
                        continue
                    await asyncio.to_thread(save, target, f"skills/{sid}/{path}", data)
                family = (
                    "wuwen"
                    if slug in SLUGS
                    else {"AHQ5ZA": "finance", "21ZRG8": "commerce", "W5VTP3": "etax"}.get(pid)
                )
                catalog["skills"].append(
                    {
                        "id": sid,
                        "runtime_slug": slug,
                        "name": skill.get("name") or slug,
                        "description": skill.get("description") or "",
                        "resource_mounts": [f"tools/{family}/{slug}"] if family else [],
                    }
                )
            catalog["packages"].append(
                {
                    "id": PACKAGES[pid],
                    "name": package["name"],
                    "description": package.get("description") or "",
                    "skills": ids,
                }
            )
            report["packages"][pid] = PACKAGES[pid]
        for agent in agents:
            aid = agent["agent_id"]
            eid = EXPERTS[aid]
            cfg = configs[aid]
            location = Path(cfg["workspace_dir"])
            workspace = BackendWorkspace(
                resolve_backend(cfg["backend"], workspace_dir=location),
                location,
                system_files_path=cfg.get("system_files_path") or ".kxcz",
            )
            assets = []
            for path in PROMPTS:
                data = await workspace.adownload_bytes(path)
                if data is None:
                    continue
                # Identical company files have one canonical copy even across experts.
                source = (
                    f"shared/prompts/{sha256(data)[:16]}/{path}"
                    if path == "COMMON.md"
                    else f"experts/{eid}/{path}"
                )
                await asyncio.to_thread(save, target, source, data)
                assets.append({"source": source, "target": path})
            for helper in HELPERS:
                data = await workspace.adownload_bytes(f"tools/{helper}")
                if data is None:
                    continue
                source = f"shared/tools/{sha256(data)[:16]}/{helper}"
                await asyncio.to_thread(save, target, source, data)
                assets.append({"source": source, "target": f"tools/{helper}"})
            raw = await workspace.adownload_bytes(".kxcz/manifest.json")
            manifest = json.loads(raw) if raw else {}
            legacy_id = manifest.get("id")
            installed_skills = [
                skill["id"]
                for skill in catalog["skills"]
                if await workspace.adownload_bytes(f"skills/{skill['runtime_slug']}/SKILL.md")
                is not None
            ]
            manifest = {k: v for k, v in manifest.items() if k in MANIFEST_KEYS}
            manifest.update(
                id=eid,
                icon_name=agent.get("icon_name") or "globe",
                color=agent.get("color") or "#1677ff",
            )
            manifest["label"] = {"zh": agent["name"].strip(), "en": agent["name"].strip()}
            source = f"experts/{eid}/manifest.json"
            await asyncio.to_thread(save, target, source, canonical_json(manifest))
            assets.append({"source": source, "target": ".kxcz/manifest.json"})
            catalog["experts"].append(
                {
                    "id": eid,
                    "legacy_ids": [legacy_id]
                    if isinstance(legacy_id, str)
                    and legacy_id.startswith("kxcz-")
                    and legacy_id != eid
                    else [],
                    "name": agent["name"].strip(),
                    "description": agent.get("description") or "",
                    "icon_name": manifest["icon_name"],
                    "color": manifest["color"],
                    "packages": [PACKAGES[p] for p in agent.get("skill_package_ids") or []],
                    "skills": sorted(
                        set(installed_skills)
                        | ({"kxcz-pyramid-principle"} if aid in {"A8GJ4V", "2MC5TS"} else set())
                    ),
                    "assets": assets,
                    "required_capabilities": [
                        "company-content-v1",
                        "company-skills-python",
                        "company-skills-node",
                    ],
                }
            )
            report["experts"][aid] = eid
        catalog["files"] = {
            p: f.model_dump() for p, f in (await asyncio.to_thread(inventory_files, target)).items()
        }
        validated = ContentCatalog.model_validate(catalog)
        (target / "catalog.json").write_bytes(canonical_json(validated.model_dump()))
        await asyncio.to_thread(validate_source, target)
    report.update(
        packages_count=len(catalog["packages"]),
        skills_count=len(catalog["skills"]),
        experts_count=len(catalog["experts"]),
        files_count=len(catalog["files"]),
        bytes=sum(f["size"] for f in catalog["files"].values()),
    )
    receipt = ROOT / ".dev-state/content-platform-20261109/export.json"
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_bytes(canonical_json(report))
    print(
        json.dumps(
            {k: v for k, v in report.items() if k.endswith("count") or k == "bytes"},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--version", default="2026.11.9")
    args = parser.parse_args()
    asyncio.run(export(args.target.resolve(), args.version))
