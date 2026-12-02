"""Apply versioned company skill overlays to the isolated development service.

Uses the package API and BackendWorkspace; keeps pre-change ZIPs and SHA-256 receipts.
Run with --apply after local regression checks. Never targets the installed service.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import sqlite3
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import httpx
from octop_harness.backends import resolve_backend
from octop_harness.backends.workspace import BackendWorkspace

from octop.infra.auth.tokens import sign_token

ROOT = Path(__file__).resolve().parents[2]
API = "http://127.0.0.1:8089/api"
AGENTS = ("40XF2D", "A5WCQ9", "BRY0CP", "0DMQE4", "BWRECW", "XHND5T", "6MW1XF")
STATE = ROOT / ".dev-state/skill-repairs-20261104"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def files_in(directory: Path) -> dict[str, bytes]:
    return {
        path.relative_to(directory).as_posix(): path.read_bytes()
        for path in directory.rglob("*")
        if path.is_file()
        and "__pycache__" not in path.parts
        and "node_modules" not in path.parts
        and path.suffix != ".pyc"
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username", default="wang")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--skill", action="append", help="Apply only this skill; repeat to select several"
    )
    parser.add_argument(
        "--state-dir", type=Path, default=STATE, help="Receipt/backup folder under .dev-state"
    )
    args = parser.parse_args()
    cases = json.loads(
        (ROOT / "company-content/acceptance/all-skills-20261104/cases.json").read_text("utf-8")
    )["cases"]
    packages = {item["slug"]: item["package"] for item in cases}
    selected = set(args.skill or [])
    if selected - packages.keys():
        raise ValueError(f"Unknown skills: {sorted(selected - packages.keys())}")
    state = args.state_dir.resolve()
    if not state.is_relative_to((ROOT / ".dev-state").resolve()):
        raise ValueError("Receipt/backup folder must stay under this checkout's .dev-state")
    backups = state / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    receipt_file = state / ("applied.json" if args.apply else "planned.json")
    receipt: dict = (
        json.loads(receipt_file.read_text("utf-8"))
        if args.apply and receipt_file.exists()
        else {"packages": [], "workspaces": [], "published_templates": []}
    )
    with sqlite3.connect((ROOT / ".dev-data/kxcz.db").as_uri() + "?mode=ro", uri=True) as conn:
        uid, role = conn.execute(
            "SELECT id,role FROM users WHERE username=? AND disabled=0", (args.username,)
        ).fetchone()
        if role != "admin":
            raise ValueError("Use a development administrator account")
        secret = bytes(conn.execute("SELECT v FROM secrets WHERE k='jwt'").fetchone()[0])
        token = sign_token(secret, sub=uid, uname=args.username, role=role, ttl_seconds=3600)
        configs = {
            aid: json.loads(
                conn.execute("SELECT config_json FROM agents WHERE agent_id=?", (aid,)).fetchone()[
                    0
                ]
            )
            for aid in AGENTS
        }
        if selected:
            selected_packages = {packages[slug] for slug in selected}
            bound = {
                aid: set(json.loads(raw or "[]"))
                for aid, raw in conn.execute("SELECT agent_id,skill_package_ids FROM agents")
            }
            configs = {aid: cfg for aid, cfg in configs.items() if bound[aid] & selected_packages}
    async with httpx.AsyncClient(
        base_url=API, headers={"Authorization": f"Bearer {token}"}, timeout=180, trust_env=False
    ) as client:
        for overlay in sorted((ROOT / "company-content/skill-overrides").iterdir()):
            if not overlay.is_dir():
                continue
            slug = overlay.name
            if selected and slug not in selected:
                continue
            package = packages[slug]
            source = ROOT / ".dev-data/skill-packages" / package / "skills" / slug
            original = files_in(source)
            additions = files_in(overlay)
            changed = {name: data for name, data in additions.items() if original.get(name) != data}
            if not changed:
                continue
            merged = {**original, **changed}
            record = {
                "slug": slug,
                "package": package,
                "changed": [
                    {
                        "path": name,
                        "before": digest(original[name]) if name in original else None,
                        "after": digest(data),
                    }
                    for name, data in changed.items()
                ],
            }
            if args.apply:
                backup = backups / f"{slug}.zip"
                if not backup.exists():
                    with ZipFile(backup, "w", ZIP_DEFLATED) as archive:
                        for name, data in original.items():
                            archive.writestr(name, data)
                response = await client.put(
                    f"/skill-packages/{package}/skills/{slug}",
                    json={
                        "files": [
                            {"path": name, "content_base64": base64.b64encode(data).decode("ascii")}
                            for name, data in merged.items()
                        ]
                    },
                )
                response.raise_for_status()
                written = files_in(source)
                if written != merged:
                    raise RuntimeError(f"Package verification failed: {slug}")
                record["verified"] = True
            receipt["packages"] = [r for r in receipt["packages"] if r["slug"] != slug]
            receipt["packages"].append(record)
            print(
                f"{'Applied' if args.apply else 'Prepared'} {slug}: {len(changed)} files",
                flush=True,
            )
            receipt_file.write_text(
                json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        if args.apply:
            for aid, config in ({} if selected else configs).items():
                location = Path(config["workspace_dir"])
                workspace = BackendWorkspace(
                    resolve_backend(config["backend"], workspace_dir=location),
                    location,
                    system_files_path=".kxcz",
                )
                sources = {
                    relative: ROOT / "company-content/experts/shared" / relative
                    for relative in ("COMMON.md",)
                }
                sources.update(
                    {
                        "tools/" + path.name: path
                        for path in (ROOT / "company-content/experts/shared/tools").glob("*.py")
                    }
                )
                if aid == "A5WCQ9":
                    sources["tools/build_risk_response.py"] = (
                        ROOT / "company-content/experts/kxcz-tax-risk/tools/build_risk_response.py"
                    )
                for relative, target in sources.items():
                    data = target.read_bytes()
                    previous = await workspace.adownload_bytes(relative)
                    backup = backups / aid / relative
                    if previous is not None and not backup.exists():
                        backup.parent.mkdir(parents=True, exist_ok=True)
                        backup.write_bytes(previous)
                    await workspace.aupload_bytes(relative, data)
                    assert await workspace.adownload_bytes(relative) == data
                    receipt["workspaces"] = [
                        r
                        for r in receipt["workspaces"]
                        if (r["agent"], r["file"]) != (aid, relative)
                    ]
                    receipt["workspaces"].append(
                        {"agent": aid, "file": relative, "sha256": digest(data)}
                    )
            response = await client.get("/experts/published")
            response.raise_for_status()
            for expert in response.json():
                if expert.get("source_agent_id") not in configs:
                    continue
                eid = expert.get("expert_id") or expert["id"]
                refreshed = await client.post(f"/experts/published/{eid}/refresh", json={})
                refreshed.raise_for_status()
                if eid not in receipt["published_templates"]:
                    receipt["published_templates"].append(eid)
    receipt_file.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"Verified {len(receipt['packages'])} skills, {len(receipt['workspaces'])} shared files and {len(receipt['published_templates'])} templates"
    )


if __name__ == "__main__":
    asyncio.run(main())
