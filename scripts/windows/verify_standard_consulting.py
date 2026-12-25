"""Offline acceptance using the installed 1.0.5 portable Python and a candidate ZIP."""

import asyncio
import hashlib
import json
import os
import runpy
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock


def verify():
    portable = Path(sys.executable).resolve().parents[1]
    runpy.run_path(str(portable / "launch.py"), run_name="_probe")["_bootstrap"]()
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from octop import __version__
    from octop.config import OctopConfig
    from octop.infra.agents.manager import AgentManager
    from octop.infra.content.client import ReleaseCache
    from octop.infra.content.install import ContentInstaller
    from octop.infra.content.publisher import ContentPublisher
    from octop.infra.content.release import inspect_archive, key_id
    from octop.infra.db.migrate import run_migrations
    from octop.infra.db.pool import SqlitePool
    from octop.infra.db.services import build_shared_services
    from octop.infra.utils.paths import PathLayout

    assert __version__ == "1.0.5"
    qa = Path(tempfile.mkdtemp(prefix="consulting-qa-", dir=Path(sys.argv[1]).resolve().parent))
    os.environ["OCTOP_WORKSPACES_DIR"] = str(qa / "workspaces")
    os.environ["OCTOP_HOME"] = str(qa / "home")
    old = (portable / "company-content/content.zip").read_bytes()
    new = Path(sys.argv[1]).read_bytes()
    a, aa = inspect_archive(old)
    b, bb = inspect_archive(new)
    extended = any(e.id == "kxcz-opportunity" for e in b.experts)
    key = Ed25519PrivateKey.generate()
    pub = ContentPublisher(qa / "authority", key)
    row = pub.import_draft(new)
    rel = pub.publish_test(row["id"], row["revision"], notes="isolated QA")
    ver = rel["version"]
    release = qa / "authority/releases" / ver
    cache = ReleaseCache(
        qa / "cache",
        {key_id(key.public_key()): key.public_key()},
        app_version=__version__,
        capabilities={c for e in a.experts for c in e.required_capabilities},
    )
    verified = cache.stage(
        (release / "content.zip").read_bytes(), (release / "release.json").read_bytes()
    )
    paths = PathLayout(qa / "home")
    paths.ensure_root()
    db = SqlitePool(paths.db)
    run_migrations(db)
    services = build_shared_services(db=db, paths=paths, config=OctopConfig())
    services.user_repo.create(username="qa", role="admin")
    manager = AgentManager(repos=services.repos, paths=paths)
    manager.start = AsyncMock()
    manager.reload = AsyncMock()
    installer = ContentInstaller(services, manager)

    async def main():
        from octop.infra.content.release import verify_release
        from octop.infra.content.runtime import trusted_keys

        original = verify_release(
            old,
            (portable / "company-content/release.json").read_bytes(),
            trusted_keys(portable / "company-content/trust.json"),
            app_version=__version__,
            capabilities=cache.capabilities,
        )
        await installer.apply(original, 1)
        prior = installer.state()["users"]["1"]["experts"]
        assert (
            len(prior) == 18
            and len(b.experts) == 8 + extended
            and a.skills == b.skills[: len(a.skills)]
            and len(b.skills) == len(a.skills) + 8 * extended
            and a.packages == b.packages[: len(a.packages)]
            and len(b.packages) == len(a.packages) + extended
        )
        for path, data in aa.items():
            if path != "catalog.json":
                assert bb.get(path, bb.get("shared/legacy/" + path)) == data, path
        extra = "kxcz-tax-consulting-proposal"
        contract = "kxcz-contract-tax-review"
        assert len(next(e for e in a.experts if e.id == contract).skills) == 66
        assert set(next(e for e in a.experts if e.id == contract).skills) <= set(
            next(e for e in b.experts if e.id == contract).skills
        )
        from octop.infra.db.repos.thread_messages import ThreadMessageInput

        contents = {"USER.md": b"private directions", "inbound/evidence.txt": b"private evidence"}
        for eid in (contract, extra):
            aid = prior[eid]["agent_id"]
            ws = manager.workspace_for_agent(aid)
            for path, data in contents.items():
                await ws.aupload_bytes(path, data)
            services.thread_repo.insert(
                thread_id=eid, agent_id=aid, user_id=1, channel_type="web", session_key=eid
            )
            services.thread_repo.append_artifacts(eid, ["inbound/evidence.txt"], agent_id=aid)
            services.thread_message_repo.append_legacy_interval(
                eid, [ThreadMessageInput("sample", "user", '{"content":"old chat"}', 1)]
            )
        ids1 = {k: v["agent_id"] for k, v in prior.items()}
        await installer.apply(verified, 1, baseline_release=original)
        member_id = services.user_repo.create(username="new-consultant", role="user")
        await installer.apply(verified, member_id, baseline_release=verified)
        users = installer.state()["users"]
        oldids = {k: v["agent_id"] for k, v in users["1"]["experts"].items()}
        fresh = {k: v["agent_id"] for k, v in users[str(member_id)]["experts"].items()}
        assert all(oldids[k] == v and manager.get_row(v).user_id == 1 for k, v in ids1.items())
        assert (
            len(oldids) == 20 + extended
            and len(fresh) == 8 + extended
            and not (set(oldids.values()) & set(fresh.values()))
        )
        assert (
            len(services.agent_repo.list_by_user(member_id, include_disabled=True)) == 8 + extended
        )
        for eid in (extra, contract):
            ws = manager.workspace_for_agent(ids1[eid])
            for path, data in contents.items():
                assert await ws.adownload_bytes(path) == data
            row = services.thread_repo.get(eid)
            assert row.agent_id == ids1[eid] and row.user_id == 1
            assert "inbound/evidence.txt" in str(row.artifacts)
            assert "old chat" in services.thread_message_repo.range_rows(eid, 0, 1)[0].message_json
            assert await ws.adownload_bytes("AGENTS.md")
            if eid == extra:
                for asset in next(e for e in a.experts if e.id == extra).assets:
                    assert await ws.adownload_bytes(asset.target) == aa[asset.source]
            if eid == contract:
                for skill in a.skills:
                    assert await ws.adownload_bytes(f"skills/{skill.runtime_slug}/SKILL.md")
        for expert in b.experts:
            for owner, bindings in ((1, oldids), (member_id, fresh)):
                aid = bindings[expert.id]
                assert manager.get_row(aid).user_id == owner
                ws = manager.workspace_for_agent(aid)
                assert (
                    json.loads(await ws.adownload_bytes(".kxcz/manifest.json"))["label"]["zh"]
                    == expert.name
                )
                assert await ws.adownload_bytes("AGENTS.md")
                if owner == member_id:
                    assert await ws.adownload_bytes("inbound/evidence.txt") is None
                if expert.id == "kxcz-opportunity":
                    assert await ws.adownload_bytes("tools/radar.py")
                    for slug in expert.skills:
                        assert await ws.adownload_bytes(f"skills/{slug}/SKILL.md")
                if expert.id == "kxcz-tax-consultant":
                    for asset in expert.assets:
                        if asset.target.startswith("tools/"):
                            assert await ws.adownload_bytes(asset.target) == bb[asset.source]
        print(
            json.dumps(
                {
                    "version": b.version,
                    "old": len(oldids),
                    "new": len(fresh),
                    "names": [e.name for e in b.experts],
                    "prior_files": len(a.files),
                    "sha256": hashlib.sha256(new).hexdigest(),
                },
                ensure_ascii=False,
            )
        )

    asyncio.run(main())
    db.close()


if __name__ == "__main__":
    verify()
