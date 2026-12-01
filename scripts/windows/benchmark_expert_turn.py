"""Replay one stage 3 business benchmark from the repository revision being measured."""

import argparse
import asyncio
import hashlib
import json
import os
import secrets
import shutil
import tempfile
import time
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from octop.config import OctopConfig
from octop.infra.agents.manager import AgentCreateSpec, AgentManager
from octop.infra.company_accounts.client import CompanyClient
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import RepoBundle, SharedServices
from octop.infra.gateway.process.harness_request import build_harness_request
from octop.infra.users.manager import UserManager
from octop.infra.utils.paths import PathLayout


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="One billed expert run in a fresh isolated QA workspace."
    )
    parser.add_argument("--installed-profile", type=Path, required=True)
    parser.add_argument(
        "--catalog", type=Path, required=True, help="Verified installed release source directory"
    )
    parser.add_argument("--case", choices=("brief", "calc", "report", "invoice"), required=True)
    parser.add_argument("--model", choices=("flash", "plus"), required=True)
    parser.add_argument("--phase", choices=("baseline", "candidate", "refined"), required=True)
    parser.add_argument("--repeat", type=int, required=True)
    parser.add_argument(
        "--approved-ledger",
        type=Path,
        help="Only a deidentified UTF-8 CSV approved for model processing",
    )
    args = parser.parse_args()
    if args.case == "invoice" and not args.approved_ledger:
        parser.error("--approved-ledger is required for the invoice task")
    return args


async def main(args: argparse.Namespace) -> None:
    Path(".dev-state").mkdir(exist_ok=True)
    paths = PathLayout(args.installed_profile)
    if not paths.db.is_file():
        raise FileNotFoundError("Installed profile database unavailable")
    db = SqlitePool(paths.db)
    client = CompanyClient(
        SharedServices(
            paths,
            OctopConfig(company_auth_mode="client", company_auth_url="https://csgj.uf-tree.com"),
            RepoBundle.from_pool(db),
        )
    )

    case = args.case
    folder = Path(
        tempfile.mkdtemp(
            prefix="s3-"
            + args.phase
            + "-"
            + case
            + "-"
            + args.model
            + "-"
            + str(args.repeat)
            + "-",
            dir=".dev-state",
        )
    ).resolve()
    os.environ.update(OCTOP_HOME=str(folder / "home"), OCTOP_WORKSPACES_DIR=str(folder / "ws"))
    catalog = args.catalog
    experts = json.loads((catalog / "catalog.json").read_text(encoding="utf8"))["experts"]
    slug = {
        "brief": "kxcz-tax-consultant",
        "calc": "kxcz-tax-calculation",
        "report": "kxcz-financial-analysis",
        "invoice": "kxcz-financial-analysis",
    }[case]
    expert = next(x for x in experts if x["id"] == slug)
    prompt = {
        "invoice": "根据我上传的脱敏台账 inbound/ledger.csv 核对逐行价税合计，按期间汇总金额、税额及价税合计，列出差异行并引用原始行号。将核对结果保存为 outputs/发票核对.md。仅依据上传表的口径。",
        "brief": "为财务新人解释销项税额和应纳增值税的区别。举一个销项1300元、可抵扣进项500元的简单例子。假设没有其他调整。仅在聊天中回答。",
        "calc": "使用税费计算工作流核对这笔普通境内货物销售：2026年10月31日，一般纳税人，一般计税，含税价11300元，税率13%，没有免税、减征、差额或特殊政策。只测算本笔不含税销售额和销项税额。请保留核算文件。",
        "report": "为虚构公司做一份约800字的季度经营报告，保存为 outputs/经营复盘-ROUND.md。两期口径相同，单位万元，均为不含税金额。上季度收入1000、成本680、期间费用160、经营现金净流入90；本季度收入1200、成本864、期间费用180、经营现金净流入60。包含对照表、毛利率变动、现金流风险、三项有负责人角色和时限的建议。不要查询外部资料。",
    }[case]

    cfg = OctopConfig()
    layout = PathLayout(folder / "home")
    layout.ensure_root()
    qa = SqlitePool(layout.db)
    run_migrations(qa)
    repos = RepoBundle.from_pool(qa)
    svc = SharedServices(layout, cfg, repos)
    member = await UserManager(svc).create(
        username="demo", role="user", password="Q8" + secrets.token_urlsafe(25)
    )
    assert member.id == 1
    provider = client.services.provider_repo.get_by_name("kxcz-company")
    repos.provider_repo.create(
        name=provider.name,
        kind=provider.kind,
        api_key="company-session-required",
        base_url=provider.base_url,
        extra_json=provider.extra_json,
        models_json=provider.models_json,
    )
    model = "kxcz-company/" + {"flash": "qwen3.8-flash", "plus": "qwen3.7-plus"}[args.model]
    repos.settings_repo.set("active_model", model)
    # Reuse the signed-in account for credential delivery; task data stays in the QA profile.
    # Expert files, checkpoints, inputs and outputs belong to the empty benchmark profile.
    from functools import partial

    from octop.infra.agents import manager as manager_module
    from octop.infra.agents.providers.company_runtime import CompanyHarnessManager

    with patch.object(
        manager_module,
        "HarnessAgentManager",
        partial(CompanyHarnessManager, services=client.services),
    ):
        start = time.perf_counter()
        mgr = AgentManager(repos=repos, paths=layout, config=cfg)
        await mgr.boot()
        try:
            spec = AgentCreateSpec(
                name=expert["name"],
                user_id=1,
                default_model=model,
                system_prompt=(catalog / "experts" / slug / "AGENTS.md").read_text(encoding="utf8"),
                config={
                    "performance_tracing": True,
                    "backend": {"type": "local_shell", "virtual_mode": True},
                    "memory": {"memory_enabled": False},
                    "tax_calculation_workflow": {"enabled": case == "calc"},
                },
            )
            row = await mgr.create(spec, activate_runtime=False)
            ws = folder / "ws" / row.agent_id
            for a in expert["assets"]:
                dst = ws / a["target"]
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(catalog / a["source"], dst)
            installed = json.loads((catalog / "catalog.json").read_text(encoding="utf8"))
            selected = set(expert["skills"])
            for package in installed["packages"]:
                if package["id"] in expert["packages"]:
                    selected.update(package["skills"])
            manifests = {}
            for skill in installed["skills"]:
                if skill["id"] not in selected:
                    continue
                source = catalog / "skills" / skill["id"]
                for srcfile in source.rglob("*"):
                    if not srcfile.is_file():
                        continue
                    rel = srcfile.relative_to(source)
                    data = srcfile.read_bytes()
                    assert (
                        hashlib.sha256(data).hexdigest()
                        == installed["files"][srcfile.relative_to(catalog).as_posix()]["sha256"]
                    )
                    for mount in ["skills/" + skill["runtime_slug"], *skill["resource_mounts"]]:
                        dst = ws / mount / rel
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        dst.write_bytes(data)
                manifests[skill["runtime_slug"]] = hashlib.sha256(
                    (source / "SKILL.md").read_bytes()
                ).hexdigest()
            assert len(manifests) == len(selected) > 0
            marker = ws / ".kxcz/.bootstrapped"
            marker.parent.mkdir(exist_ok=True)
            marker.touch()
            await mgr.start(row.agent_id)
            from octop_harness.middleware.bootstrap import bootstrap_marker_exists

            assert bootstrap_marker_exists(mgr.workspace_for_agent(row.agent_id))
            runtime_ws = mgr.workspace_for_agent(row.agent_id)
            task_prompt = prompt
            if case == "invoice":
                from types import SimpleNamespace

                import httpx
                from fastapi import FastAPI

                from octop.api.deps import current_user, get_server
                from octop.api.routers.uploads import router

                api = FastAPI()
                api.include_router(router)
                server = SimpleNamespace(
                    services=svc, app_runtime=SimpleNamespace(agent_registry=mgr)
                )
                api.dependency_overrides[current_user] = lambda: SimpleNamespace(
                    id=member.id, is_admin=False
                )
                api.dependency_overrides[get_server] = lambda: server
                data = args.approved_ledger.read_bytes()
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=api), base_url="http://test"
                ) as http:
                    uploaded = await http.post(
                        "/agents/" + row.agent_id + "/upload",
                        files={"file": ("ledger.csv", data, "text/csv")},
                    )
                    uploaded.raise_for_status()
                attachment = uploaded.json()["workspace_path"]
                assert (await runtime_ws.adownload_bytes(attachment)) == data
                task_prompt = prompt.replace("inbound/ledger.csv", attachment)
            for mounted_slug, digest in manifests.items():
                payload = await runtime_ws.adownload_bytes("/skills/" + mounted_slug + "/SKILL.md")
                assert payload and hashlib.sha256(payload).hexdigest() == digest, mounted_slug
            setup = round((time.perf_counter() - start) * 1000)
            mode = "sample"
            request = build_harness_request(
                thread_id="thr_" + uuid4().hex,
                user_id=1,
                source="dashboard",
                agent_id=row.agent_id,
                text=task_prompt.replace("ROUND", mode),
                model=model,
            )
            begin = time.perf_counter()
            answer = ""
            first = None
            visible = None
            first_text = None
            stats = {}
            errors = []
            existing = set((ws / "outputs").rglob("*"))
            async with asyncio.timeout(420):
                async for chunk in mgr.stream(row.agent_id, request):
                    typ = chunk.get("type")
                    if (
                        visible is None
                        and typ
                        in (
                            "tool_call_chunk",
                            "reasoning",
                            "thinking",
                            "progress",
                            "token",
                            "delta",
                        )
                        and any(
                            chunk.get(k) for k in ("name", "content", "text", "delta", "message")
                        )
                    ):
                        visible = round((time.perf_counter() - begin) * 1000)
                    if typ == "performance":
                        stats = chunk["measurements"]
                    if typ in ("text", "token", "text_delta", "delta"):
                        val = chunk.get("text") or chunk.get("content") or chunk.get("delta") or ""
                        if isinstance(val, str):
                            answer += val
                            if val.strip() and first_text is None:
                                first_text = round((time.perf_counter() - begin) * 1000)
                    if typ == "error":
                        errors.append(str(chunk.get("code", "error")))
                    if first is None:
                        if case == "brief":
                            if "800" in answer:
                                first = round((time.perf_counter() - begin) * 1000)
                        elif any(
                            p.is_file() and p not in existing and p.stat().st_size
                            for p in (ws / "outputs").rglob("*")
                        ):
                            first = round((time.perf_counter() - begin) * 1000)
            report = {
                "skills": manifests,
                "first_stream_activity_ms": visible,
                "first_text_ms": first_text,
                "phase": args.phase,
                "model": model,
                "repeat": args.repeat,
                "case": case,
                "mode": mode,
                "setup_ms": setup,
                "first_file_or_answer_ms": first,
                "answer_chars": len(answer),
                "output_files": [
                    p.name for p in (ws / "outputs").rglob("*") if p.is_file() and p not in existing
                ],
                "errors": errors,
                "measurements": stats,
            }
            (folder / (mode + ".json")).write_text(
                json.dumps(report, ensure_ascii=False), encoding="utf8"
            )
            (folder / (mode + ".txt")).write_text(answer, encoding="utf8")
            print(case, mode, stats.get("status"), stats.get("total_ms"), len(answer), flush=True)
            if stats.get("status") != "completed":
                raise RuntimeError("model run did not complete")
        finally:
            await mgr.shutdown()


if __name__ == "__main__":
    try:
        asyncio.run(main(arguments()))
    except Exception as ex:
        print(type(ex).__name__, getattr(ex, "code", ""), getattr(ex, "status", ""), flush=True)
        import traceback

        for f in traceback.extract_tb(ex.__traceback__):
            print(f.name, f.lineno)
        raise SystemExit(1) from None
