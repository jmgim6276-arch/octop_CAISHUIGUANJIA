"""Install a reviewed company skills bundle into the isolated Windows development app."""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import sqlite3
from pathlib import Path

import httpx
from octop_harness.backends import resolve_backend
from octop_harness.backends.workspace import BackendWorkspace

from octop.infra.auth.tokens import sign_token

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / ".dev-data/kxcz.db"


def authentication():
    with sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True) as connection:
        uid, name, role = connection.execute(
            "SELECT id,username,role FROM users WHERE role='admin' AND disabled=0 ORDER BY username LIMIT 1"
        ).fetchone()
        secret = bytes(connection.execute("SELECT v FROM secrets WHERE k='jwt'").fetchone()[0])
    return sign_token(secret, sub=uid, uname=name, role=role, ttl_seconds=3600)


def files(directory):
    return {
        file.relative_to(directory).as_posix(): file.read_bytes()
        for file in directory.rglob("*")
        if file.is_file() and "__pycache__" not in file.parts and file.suffix != ".pyc"
    }


async def apply(args):
    content = (ROOT / args.content).resolve()
    if not content.is_relative_to(ROOT / "company-content"):
        raise ValueError("Use a reviewed company-content directory")
    manifest = json.loads((content / "manifest.json").read_text("utf-8"))
    state = ROOT / ".dev-state/finance-skills-integration-20261106" / content.name
    state.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:8089/api",
        headers={"Authorization": "Bearer " + authentication()},
        timeout=180,
        trust_env=False,
    ) as client:

        async def call(method, url, **kwargs):
            response = await client.request(method, url, **kwargs)
            response.raise_for_status()
            return response.json() if response.content else None

        agent = await call("GET", f"/agents/{args.agent}")
        packages = await call("GET", "/skill-packages")
        package = next((p for p in packages if p["name"] == manifest["package_name"]), None)
        if not args.apply:
            print(
                json.dumps(
                    {
                        "agent": args.agent,
                        "package": manifest["package_name"],
                        "skills": [s["slug"] for s in manifest["skills"]],
                    },
                    ensure_ascii=False,
                )
            )
            return
        if package is None:
            package = await call(
                "POST",
                "/skill-packages",
                json={
                    "name": manifest["package_name"],
                    "description": manifest.get("description", "公司财务工作流与配套资源"),
                    "icon_name": "book-open",
                },
            )
        pid = package["id"]
        uploads, hashes = {}, {}
        for skill in manifest["skills"]:
            slug = skill["slug"]
            source = files(content / "skills" / slug)
            if "SKILL.md" not in source:
                raise ValueError(f"Missing SKILL.md: {slug}")
            payload = [
                {"path": name, "content_base64": base64.b64encode(data).decode()}
                for name, data in source.items()
            ]
            await call(
                "POST",
                f"/skill-packages/{pid}/skills",
                json={"name": slug, "files": payload, "overwrite": True},
            )
            uploads.update(
                {f"tools/{args.resource_dir}/{slug}/{name}": data for name, data in source.items()}
            )
            hashes[slug] = {name: hashlib.sha256(data).hexdigest() for name, data in source.items()}
        # Read only the local dev metadata; all mutations go through the app or workspace adapter.
        with sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True) as connection:
            config_json, package_ids = connection.execute(
                "SELECT config_json,skill_package_ids FROM agents WHERE agent_id=?", (args.agent,)
            ).fetchone()
        config = json.loads(config_json)
        linked = json.loads(package_ids or "[]")
        if pid not in linked:
            linked.append(pid)
        await call("PATCH", f"/agents/{args.agent}", json={"skill_package_ids": linked})
        location = Path(config["workspace_dir"])
        workspace = BackendWorkspace(
            resolve_backend(config["backend"], workspace_dir=location),
            location,
            system_files_path=config.get("system_files_path") or ".kxcz",
        )
        if args.profile:
            profile = (ROOT / "company-content/experts" / args.profile).resolve()
            if not profile.is_relative_to(ROOT / "company-content/experts"):
                raise ValueError("Invalid profile")
            for name in ("AGENTS.md", "资料清单.md", "manifest.json"):
                destination = ".kxcz/manifest.json" if name == "manifest.json" else name
                try:
                    previous = await workspace.adownload_bytes(destination)
                    backup = state / "backup" / destination
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    if not backup.exists():
                        backup.write_bytes(previous)
                except FileNotFoundError:
                    pass
                uploads[destination] = (profile / name).read_bytes()
        await asyncio.to_thread(workspace.upload_many, list(uploads.items()))
        await call("POST", f"/agents/{args.agent}/reload")
        available = await call("GET", f"/agents/{args.agent}/skills")
        expected = {s["slug"] for s in manifest["skills"]}
        assert expected <= {s["slug"] for s in available}, (
            "Some skills are not visible to the expert"
        )
        for name, data in uploads.items():
            assert await workspace.adownload_bytes(name) == data, name
        receipt = {
            "agent_id": args.agent,
            "agent_name": agent.get("name"),
            "package_id": pid,
            "package_ids": linked,
            "skills": hashes,
            "workspace_files_verified": len(uploads),
            "status": "installed_verified",
        }
        (state / "installed.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(
            json.dumps(
                {"package_id": pid, "skills": len(hashes), "verified_files": len(uploads)},
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--content", default="company-content/finance-skills")
    parser.add_argument("--agent", required=True)
    parser.add_argument(
        "--resource-dir", default="finance", choices=["finance", "commerce", "etax"]
    )
    parser.add_argument("--profile")
    parser.add_argument("--apply", action="store_true")
    asyncio.run(apply(parser.parse_args()))
