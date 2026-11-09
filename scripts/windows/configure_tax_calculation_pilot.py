"""Preview/enable the fixed-tax pilot on an existing isolated development expert."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import sqlite3
from pathlib import Path

import httpx
from octop_harness.backends import resolve_backend
from octop_harness.backends.workspace import BackendWorkspace

from octop.infra.agents.tax_calculation import APPROVED_RESOURCES, RESOURCE_DIR
from octop.infra.auth.tokens import sign_token

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / ".dev-data/kxcz.db"
STATE = ROOT / ".dev-state/tax-calculation-pilot"


async def configure(args: argparse.Namespace) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", args.agent):
        raise ValueError("Invalid expert ID")
    with sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True) as con:
        user = con.execute(
            "SELECT id,username,role FROM users WHERE role='admin' AND disabled=0 ORDER BY id LIMIT 1"
        ).fetchone()
        if user is None:
            raise ValueError("No development administrator")
        secret = bytes(con.execute("SELECT v FROM secrets WHERE k='jwt'").fetchone()[0])
    token = sign_token(secret, sub=user[0], uname=user[1], role=user[2], ttl_seconds=300)
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:8089/api",
        headers={"Authorization": "Bearer " + token},
        trust_env=False,
        timeout=180,
    ) as client:
        response = await client.get(f"/agents/{args.agent}")
        response.raise_for_status()
        agent = response.json()
        raw = agent.get("config")
        config = raw if isinstance(raw, dict) else json.loads(agent.get("config_json") or "{}")
        location = Path(config["workspace_dir"])
        workspace = BackendWorkspace(
            resolve_backend(config["backend"], workspace_dir=location),
            location,
            system_files_path=config.get("system_files_path") or ".kxcz",
        )
        verified = {}
        for name, digest in APPROVED_RESOURCES.items():
            data = await workspace.adownload_bytes(f"{RESOURCE_DIR}/{name}")
            verified[name] = data is not None and hashlib.sha256(data).hexdigest() == digest
        summary = {
            "agent_id": args.agent,
            "resources_verified": verified,
            "apply": args.apply,
            "disable": args.disable,
            "trace_only": args.trace_only,
        }
        if not args.apply:
            print(json.dumps(summary, ensure_ascii=False))
            return
        STATE.mkdir(parents=True, exist_ok=True)
        backup = STATE / f"{args.agent}-flags-before.json"
        keys = ("tax_calculation_workflow", "performance_tracing")
        if args.disable:
            before = json.loads(backup.read_text("utf-8"))
            for key in keys:
                config.pop(key, None)
                if key in before:
                    config[key] = before[key]
        else:
            if not all(verified.values()):
                raise ValueError("Installed calculation resources differ from the reviewed version")
            if not backup.exists():
                backup.write_text(
                    json.dumps(
                        {key: config[key] for key in keys if key in config},
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
            config["tax_calculation_workflow"] = {"enabled": not args.trace_only}
            config["performance_tracing"] = True
        response = await client.patch(f"/agents/{args.agent}", json={"config": config})
        response.raise_for_status()
        summary["updated"] = True
        (STATE / f"{args.agent}-configuration-receipt.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--trace-only",
        action="store_true",
        help="Measure the original workflow without enabling the fixed tool",
    )
    parser.add_argument(
        "--disable", action="store_true", help="Restore the saved pilot flags; requires --apply"
    )
    asyncio.run(configure(parser.parse_args()))
