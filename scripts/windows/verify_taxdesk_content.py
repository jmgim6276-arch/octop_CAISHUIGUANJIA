"""Exercise a real offline publish, client update and first install with synthetic users."""

import argparse
import asyncio
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock


def verify(candidate: Path, baseline: Path, trust: Path) -> None:
    if not __debug__:
        raise RuntimeError("Enable Python assertions for acceptance")
    qa = Path(tempfile.mkdtemp(prefix="qa-", dir=candidate.resolve().parents[1]))
    os.environ["OCTOP_WORKSPACES_DIR"] = str(qa / "workspaces")
    os.environ["OCTOP_HOME"] = str(qa / "home")
    print("Isolated QA", qa, flush=True)

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from octop import __version__
    from octop.config import OctopConfig
    from octop.infra.agents.manager import AgentManager
    from octop.infra.content.catalog import OPPORTUNITY_PUBLIC, ContentError, sha256
    from octop.infra.content.client import ReleaseCache
    from octop.infra.content.install import ContentInstaller
    from octop.infra.content.publisher import ContentPublisher
    from octop.infra.content.release import key_id, verify_release
    from octop.infra.content.runtime import trusted_keys
    from octop.infra.content.workspace_update import expert_groups
    from octop.infra.db.migrate import run_migrations
    from octop.infra.db.pool import SqlitePool
    from octop.infra.db.repos.thread_messages import ThreadMessageInput
    from octop.infra.db.services import build_shared_services
    from octop.infra.utils.paths import PathLayout

    runtime = {"company-content-v1", "company-skills-python", "company-skills-node"}
    previous_runtime = runtime | {"taxdesk-v1", "opportunity-expert-v1"}
    required = previous_runtime | {OPPORTUNITY_PUBLIC}
    old = verify_release(
        (baseline / "content.zip").read_bytes(),
        (baseline / "release.json").read_bytes(),
        trusted_keys(trust),
        app_version=__version__,
        capabilities=required,
    )
    new = candidate.read_bytes()
    ephemeral = Ed25519PrivateKey.generate()
    keys = {key_id(ephemeral.public_key()): ephemeral.public_key()}
    publisher = ContentPublisher(qa / "authority", ephemeral)
    draft = publisher.import_draft(new)
    release = publisher.publish_test(draft["id"], draft["revision"], notes="isolated QA")
    folder = qa / "authority/releases" / release["version"]
    payload = (folder / "content.zip").read_bytes()
    descriptor = (folder / "release.json").read_bytes()
    try:
        verify_release(payload, descriptor, keys, app_version="1.0.5", capabilities=required)
    except ContentError as exc:
        assert str(exc) == "application upgrade required"
    else:
        raise AssertionError("Content must require a 1.0.6 client")
    for unsupported in (runtime, runtime | {"taxdesk-v1"}, previous_runtime):
        try:
            verify_release(
                payload, descriptor, keys, app_version=__version__, capabilities=unsupported
            )
        except ContentError as exc:
            missing = ", ".join(sorted(required - unsupported))
            assert str(exc) == f"missing runtime capabilities: {missing}"
        else:
            raise AssertionError("Old runtime accepted a tax desk release")
    cache = ReleaseCache(qa / "cache", keys, app_version=__version__, capabilities=required)
    verified = cache.stage(payload, descriptor)
    catalog = verified.catalog
    contract = "kxcz-contract-tax-review"
    opportunity = "kxcz-opportunity"
    salary = {"kxcz-tax-consultant", "kxcz-financial-analysis", "kxcz-solo-company"}
    roles = {e.id for e in catalog.experts}
    assert len(roles) == 12 and len(catalog.packages) == 23 and len(catalog.skills) == 70
    assert not any(p.id == "kxcz-construction" for p in catalog.packages)
    assert salary | {contract, opportunity} <= roles
    attached = {e.id: expert_groups(verified, e.id) for e in catalog.experts}
    pyramid = "kxcz-pyramid-principle"
    assert sum(k.startswith("skill:") for k in attached[contract]) == 6
    assert sum(k.startswith("skill:kxcz-lead-") for k in attached[opportunity]) == 8
    assert sum(k.startswith("skill:") for k in attached[opportunity]) == 9
    for eid, groups in attached.items():
        instructions = groups["expert"]["AGENTS.md"].decode()
        assert "金字塔原理" in instructions and f"skill:{pyramid}" in groups, eid
        assert ("plan_annual_salary" in instructions) == (eid in salary)
        assert ("manage_opportunities" in instructions) == (eid == opportunity)
        assert "财税工作台 → 商机管理" not in instructions
        assert "单项业务主题和跟进状态" in instructions
        if eid == opportunity:
            assert not any(path.startswith("tools/") for group in groups.values() for path in group)
    print("Archive, compatibility and bindings checked", flush=True)

    paths = PathLayout(qa / "home")
    paths.ensure_root()
    db = SqlitePool(paths.db)
    run_migrations(db)
    services = build_shared_services(db=db, paths=paths, config=OctopConfig())
    admin = services.user_repo.create(username="qa", role="admin")
    manager = AgentManager(repos=services.repos, paths=paths)
    manager.start = AsyncMock()
    manager.reload = AsyncMock()
    installer = ContentInstaller(services, manager)

    def ids(user_id: int) -> dict[str, str]:
        experts = installer.state()["users"][str(user_id)]["experts"]
        return {k: v["agent_id"] for k, v in experts.items()}

    async def main():
        await installer.apply(old, admin)
        previous = ids(admin)
        aid = previous[contract]
        ws = manager.workspace_for_agent(aid)
        private = {"USER.md": b"private instructions", "inbound/evidence.txt": b"sample evidence"}
        for path, data in private.items():
            await ws.aupload_bytes(path, data)
        services.thread_repo.insert(
            thread_id=contract,
            agent_id=aid,
            user_id=admin,
            channel_type="web",
            session_key=contract,
        )
        services.thread_repo.append_artifacts(contract, ["inbound/evidence.txt"], agent_id=aid)
        services.thread_message_repo.append_legacy_interval(
            contract, [ThreadMessageInput("sample", "user", '{"content":"old chat"}', 1)]
        )
        print("Installed baseline", old.catalog.version, len(previous), flush=True)
        await installer.apply(verified, admin, baseline_release=old)
        print("Upgraded owner", len(ids(admin)), flush=True)
        member = services.user_repo.create(username="new-user", role="user")
        await installer.apply(verified, member, baseline_release=verified)
        upgraded, fresh = ids(admin), ids(member)
        assert upgraded.keys() == roles | previous.keys() and fresh.keys() == roles
        assert all(
            upgraded[k] == v and manager.get_row(v).user_id == admin for k, v in previous.items()
        )
        assert not (set(upgraded.values()) & set(fresh.values()))
        assert len(services.agent_repo.list_by_user(member, include_disabled=True)) == len(roles)
        row = services.thread_repo.get(contract)
        assert row.agent_id == aid and row.user_id == admin
        assert "inbound/evidence.txt" in str(row.artifacts)
        assert "old chat" in services.thread_message_repo.range_rows(contract, 0, 1)[0].message_json
        for path, data in private.items():
            assert await ws.adownload_bytes(path) == data
        for expert in catalog.experts:
            eid = expert.id
            for uid, bindings in ((admin, upgraded), (member, fresh)):
                agent = bindings[eid]
                assert manager.get_row(agent).user_id == uid
                workspace = manager.workspace_for_agent(agent)
                assert (
                    await workspace.adownload_bytes("AGENTS.md")
                    == attached[eid]["expert"]["AGENTS.md"]
                ), eid
                metadata = json.loads(await workspace.adownload_bytes(".kxcz/manifest.json"))
                assert metadata["id"] == eid
                assert metadata["label"]["zh"] == expert.name
                if uid == member:
                    assert await workspace.adownload_bytes("inbound/evidence.txt") is None
                    installed = manager.get_row(agent)
                    assert (
                        installed.kind == "expert" and not installed.is_shared and installed.enabled
                    )
                    assert manager.resolved_backend_spec(agent)["type"] in {
                        "filesystem",
                        "local_shell",
                    }
                    tools = manager._build_harness_config(installed).tools
                    assert any(t.name == "plan_annual_salary" for t in tools) == (eid in salary)
                    assert any(t.name == "manage_opportunities" for t in tools) == (
                        eid == opportunity
                    )
                if eid == opportunity:
                    assert await workspace.adownload_bytes("tools/radar.py") is None
                    assert await workspace.adownload_bytes("tools/watch.py") is None
                for skill in catalog.skills:
                    key = "skill:" + skill.id
                    if (
                        uid == admin
                        and key not in attached[eid]
                        and eid not in {contract, opportunity}
                        and skill.id
                        not in {
                            "kxcz-practice-decisions",
                            "kxcz-sales-conversation",
                            "kxcz-consulting-engagement",
                        }
                    ):
                        continue
                    path = f"skills/{skill.runtime_slug}/SKILL.md"
                    actual = await workspace.adownload_bytes(path)
                    assert actual == attached[eid].get(key, {}).get(path), (eid, skill.id)
                    if (
                        skill.id
                        in {
                            pyramid,
                            "kxcz-practice-decisions",
                            "kxcz-sales-conversation",
                            "kxcz-consulting-engagement",
                        }
                        and key in attached[eid]
                    ):
                        for relative, expected in attached[eid][key].items():
                            assert await workspace.adownload_bytes(relative) == expected, (
                                eid,
                                relative,
                            )
        report = {
            "version": catalog.version,
            "sha256": sha256(new),
            "baseline": old.catalog.version,
            "legacy_runtime_rejected": True,
            "prior": len(previous),
            "upgraded": len(upgraded),
            "fresh": len(fresh),
            "retained_only": sorted(previous.keys() - roles),
            "skills": len(catalog.skills),
            "packages": len(catalog.packages),
            "contract_skills": 6,
            "opportunity_skills": 9,
            "opportunity_business_skills": 8,
            "pyramid_experts": sorted(roles),
            "salary": sorted(salary),
            "prior_ids_files_chat_preserved": True,
            "separate_users": True,
        }
        result = json.dumps(report, indent=2, ensure_ascii=False)
        (qa / "acceptance.json").write_text(result + "\n", encoding="utf-8")
        print(result, flush=True)

    try:
        asyncio.run(main())
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path, help="unsigned content.zip")
    parser.add_argument("baseline", type=Path, help="signed prior release directory")
    parser.add_argument("trust", type=Path, help="public trust.json for the prior release")
    args = parser.parse_args()
    verify(args.candidate, args.baseline, args.trust)
