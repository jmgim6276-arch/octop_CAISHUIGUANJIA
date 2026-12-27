"""Check the tax desk roster against the real harness without invoking a model."""

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from scripts.windows.build_taxdesk_content import CONTENT, OPPORTUNITY, PROPOSAL, SALARY, build

from octop.config import OctopConfig
from octop.infra.agents.manager import AgentManager
from octop.infra.agents.middleware.expert_guides import guide_paths
from octop.infra.content.release import inspect_archive
from octop.infra.content.workspace_update import expert_groups
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import build_shared_services
from octop.infra.taxdesk.annual import EXPERTS
from octop.infra.taxdesk.tools import TaxAdvisorApproval
from octop.infra.utils.paths import PathLayout


@pytest.fixture(scope="module")
def taxdesk_content():
    payload, inventory = build("2026.12.22")
    catalog, files = inspect_archive(payload)
    assert inventory["unsigned"]
    assert inventory["min_app_version"] == catalog.min_app_version == "1.0.6"
    assert inventory["version"] == catalog.version
    assert inventory["skills"] == 70 and inventory["packages"] == 23
    assert "opportunity-expert-v1" in inventory["required_capabilities"]
    assert "opportunity-public-v1" in inventory["required_capabilities"]
    return catalog, files


@pytest.mark.parametrize(
    ("role", "topic", "expected"),
    [
        ("tax-consultant", "请整理本年度的税审底稿", "kxcz-tax-audit-papers"),
        ("financial-analysis", "请整理经营分析报告", "kxcz-financial-analysis"),
        ("accounting-standards", "核对适用的会计准则", "kxcz-accounting-standards"),
        ("contract-tax-review", "合同涉税审查", "合同涉税审核"),
        ("tax-planning", "税务筹划方案比较", "tax-planning-consultant"),
        ("crs", "核对账户尽职调查材料", "kxcz-crs"),
        ("solo-company", "制定一人公司经营计划", "kxcz-solo-company"),
        ("tax-consulting-proposal", "用金字塔原理整理提案", "kxcz-pyramid-principle"),
        ("growth-advisor", "用金字塔原理做提炼", "kxcz-pyramid-principle"),
        ("sales-coach", "用金字塔原理做提炼", "kxcz-pyramid-principle"),
        ("tax-consulting-proposal", "根据访谈纪要准备入企尽调", "kxcz-consulting-engagement"),
        ("growth-advisor", "要不要接这笔老客户的试单？", "kxcz-practice-decisions"),
        ("sales-coach", "客户嫌贵，怎么回微信？", "kxcz-sales-conversation"),
        ("tax-risk", "税费计算", "税费计算"),
        ("tax-risk", "税务风险自查", None),  # Multiple versions with the same topic.
        ("tax-consultant", "税务咨询和税审底稿", None),
        ("tax-consultant", "检查一下这个文件", None),
        ("opportunity", "账户尽职调查", None),
        ("opportunity", "用金字塔原理整理", "kxcz-pyramid-principle"),
    ],
)
@pytest.mark.parametrize("root", ["skills", ".kxcz/skills"])
def test_taxdesk_guide_uses_one_visible_runtime_path(taxdesk_content, role, topic, expected, root):
    catalog, files = taxdesk_content
    expert = next(e for e in catalog.experts if e.id == f"kxcz-{role}")
    assets = {a.target: a.source for a in expert.assets}
    spec = files[assets["AGENTS.md"]].decode()
    packages = {p.id: p.skills for p in catalog.packages}
    ids = set(expert.skills).union(*(packages[p] for p in expert.packages))
    visible = [
        {"path": f"/{root}/{s.runtime_slug}/SKILL.md"} for s in catalog.skills if s.id in ids
    ]
    if expected is None:
        assert not guide_paths(spec, topic, visible)
        return
    path = f"/{root}/{expected}/SKILL.md"
    hint = path.removeprefix("/") if root == "skills" else path
    common = [] if role in {"growth-advisor", "sales-coach", "opportunity"} else ["COMMON.md"]
    assert ("COMMON.md" in assets) == bool(common)
    assert guide_paths(spec, topic, visible, manifest_id=expert.id) == [*common, hint]
    assert not guide_paths(spec, topic, [s for s in visible if s["path"] != path])
    assert not guide_paths(spec + "用户自定义说明", topic, visible)


def test_advisory_methods_ship_only_to_their_own_experts(taxdesk_content):
    catalog, files = taxdesk_content
    release = SimpleNamespace(catalog=catalog, files=files)
    installed = {e.id: expert_groups(release, e.id) for e in catalog.experts}
    packages = {p.id: p.skills for p in catalog.packages}
    owners = {
        "kxcz-growth-advisor": ("kxcz-practice-growth", "kxcz-practice-decisions"),
        "kxcz-sales-coach": ("kxcz-sales-playbook", "kxcz-sales-conversation"),
        PROPOSAL: ("kxcz-advisory-delivery", "kxcz-consulting-engagement"),
    }
    for eid, (pid, sid) in owners.items():
        groups = installed[eid]
        assert packages[pid] == [sid]
        assert [e.id for e in catalog.experts if pid in e.packages] == [eid]
        assert [key for key, g in installed.items() if f"skill:{sid}" in g] == [eid]
        assert "skill:kxcz-pyramid-principle" in groups
        expert = groups["expert"]
        assert f"专属方法：`{sid}`。" in expert["AGENTS.md"].decode()
        prefix = f"skills/{sid}/"
        skill = groups[f"skill:{sid}"]
        refs = set(re.findall(r"references/[\w-]+\.md", skill[prefix + "SKILL.md"].decode()))
        assert refs
        assert set(skill) == {prefix + path for path in refs | {"SKILL.md"}}
        for path in refs:
            content = skill[prefix + path].decode()
            assert content.strip()
            assert not any(name in content for name in ("财豆霞", "胡梦霞", "mmai.vip"))

        manifest = json.loads(files[f"experts/{eid}/manifest.json"])
        welcome = manifest["welcome_message"]
        assert welcome != manifest["description"] and "？" in welcome["zh"]
        if eid == PROPOSAL:
            assert "skill:kxcz-office-automation" in groups
            assert "COMMON.md" in expert and "资料清单.md" in expert
            assert len([p for p in expert if p.startswith("tools/templates/")]) == 3
            titles = {p["title"]["zh"] for p in manifest["quick_prompts"]}
            assert {"梳理访谈纪要", "准备入企尽调", "起草服务建议书", "安排整改交付"} <= titles
        else:
            assert set(expert) == {"AGENTS.md"}
            source = json.loads((CONTENT / "experts" / eid / "manifest.json").read_bytes())
            assert welcome == source["welcome_message"]
            assert manifest["quick_prompts"] == source["quick_prompts"]


def test_roster_excludes_old_scripts_and_restricts_contract_review(taxdesk_content):
    catalog, files = taxdesk_content
    packages = {p.id: p.skills for p in catalog.packages}
    roles = {expert.id: expert for expert in catalog.experts}
    assert len(roles) == 12
    assert all("taxdesk-v1" in expert.required_capabilities for expert in roles.values())
    assert "kxcz-construction" not in packages
    assert not any(s.id == "kxcz-construction-cost" for s in catalog.skills)
    contract = roles["kxcz-contract-tax-review"]
    assert set(contract.skills).union(*(packages[p] for p in contract.packages)) == {
        "kxcz-contract-review",
        "kxcz-contract-tax-review",
        "kxcz-risk-consultant",
        "kxcz-planning-consultant",
        "kxcz-tax-calculator",
        "kxcz-pyramid-principle",
    }
    for key, data in files.items():
        if key.endswith(("manifest.json", "SKILL.md", "AGENTS.md")):
            visible = data.decode().lower()
            assert not any(name in visible for name in ("wuwen", "吴问", "财豆霞")), key
            assert "财税工作台 → 商机管理" not in visible and "商机管理页" not in visible, key


def test_opportunity_lookup_refreshes_same_version_capability_cache(tmp_path, monkeypatch):
    from octop.infra.content import runtime

    (tmp_path / "launch.py").write_bytes(b"")
    (tmp_path / "VERSION.txt").write_bytes(b"1.0.6")
    bundle = tmp_path / "company-content"
    feature = "opportunity-public-v1"
    with monkeypatch.context() as previous:
        previous.setattr(
            runtime, "_BUILTIN_CAPABILITIES", runtime._BUILTIN_CAPABILITIES - {feature}
        )
        runtime.save_capabilities(tmp_path, {"opportunity-expert-v1"})
    monkeypatch.setattr(runtime, "_probe", lambda *args: True)
    monkeypatch.delenv("KXCZ_NODE_RUNTIME", raising=False)
    available = runtime.bundle_capabilities(bundle, runtime.capabilities)
    assert {"opportunity-expert-v1", feature} <= available
    runtime.save_capabilities(tmp_path, available)
    assert runtime.bundle_capabilities(bundle, lambda: set()) == available


def test_opportunities_stay_with_one_expert_and_eight_skills(taxdesk_content):
    catalog, files = taxdesk_content
    leads = next(p.skills for p in catalog.packages if p.id == OPPORTUNITY)
    assert len(leads) == 8
    assert set(leads) == {
        f"kxcz-lead-{topic}"
        for topic in (
            "batch",
            "calendar",
            "finance",
            "follow",
            "global",
            "license",
            "related",
            "scan",
        )
    }
    for sid in leads:
        path = f"skills/{sid}/SKILL.md"
        assert [key for key in files if key.startswith(f"skills/{sid}/")] == [path]
        body = files[path].decode()
        assert "单项业务主题和跟进状态" in body and "商机管理专家" in body
    owner = next(expert for expert in catalog.experts if expert.id == OPPORTUNITY)
    assert owner.id == "kxcz-opportunity" and owner.name == "商机管理专家"
    assert owner.packages == [OPPORTUNITY] and owner.skills == ["kxcz-pyramid-principle"]
    assert all(not asset.target.startswith("tools/") for asset in owner.assets)
    for expert in catalog.experts:
        assert ("opportunity-expert-v1" in expert.required_capabilities) == (expert == owner)
        assert ("opportunity-public-v1" in expert.required_capabilities) == (expert == owner)
        assert (OPPORTUNITY in expert.packages) == (expert == owner)
        assert not set(leads).intersection(expert.skills)
        if expert != owner:
            other = next(a.source for a in expert.assets if a.target == "AGENTS.md")
            assert "manage_opportunities" not in files[other].decode()
    assets = {a.target: files[a.source] for a in owner.assets}
    manifest = json.loads(assets[".kxcz/manifest.json"])
    assert manifest["welcome_message"] == manifest["description"]
    for phrase in ("企业尽调", "商机分析", "已授权", "离线"):
        assert phrase in manifest["description"]["zh"]
    prompts = manifest["quick_prompts"]
    assert [item["title"]["zh"] for item in prompts] == [
        "企业尽调与商机分析",
        "核对单月财税资料",
        "领取台账模板与离线筛选",
        "查看跟进清单",
    ]
    guide = assets["AGENTS.md"].decode()
    for action in (
        "template",
        "scan",
        "list",
        "follow",
        "public_sources",
        "public_search",
        "public_changes",
        "public_diligence",
        "collect_start",
        "collect_status",
        "collect_result",
    ):
        assert f'action="{action}"' in guide
    assert "商机台账/台账.xlsx" in guide and "inbound/" not in guide
    assert "不要在对话中上传或粘贴" in guide
    assert "复扫会替换" in guide and "审批卡" in guide
    assert "confirmed=true" in guide and "authorized=true" in guide
    assert "public_approved=true" in guide and "page_limit" in guide
    assert "qxy-open" in guide and "qcc-open" in guide
    assert "supplement_confirmed=true" in guide and "不能自动改用企查查" in guide
    assert "sections" in guide and "1 至 5 个" in guide and "第一页" in guide
    assert "area_code" in guide and "不得从税号推测" in guide
    assert "一个已结束月份" in guide and "不传任务号" in guide
    assert "resubmit=true" in guide and "对账" in guide and "最多三次业务请求" in guide
    assert "旧客户端" in guide and "本机核对" in guide


def test_harness_registers_private_tools_only_for_their_designated_experts(
    taxdesk_content, tmp_path: Path, monkeypatch
):
    catalog, files = taxdesk_content
    monkeypatch.setenv("OCTOP_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("OCTOP_WORKSPACES_DIR", str(tmp_path / "workspaces"))
    paths = PathLayout(tmp_path / "home")
    paths.ensure_root()
    db = SqlitePool(paths.db)
    try:
        run_migrations(db)
        services = build_shared_services(db=db, paths=paths, config=OctopConfig())
        uid = services.user_repo.create(username="local-test", role="user")
        manager = AgentManager(repos=services.repos, paths=paths)
        assert (
            EXPERTS
            == SALARY
            == {"kxcz-financial-analysis", "kxcz-tax-consultant", "kxcz-solo-company"}
        )
        hit = set()
        for index, expert in enumerate(catalog.experts):
            aid = f"TAX{index:03}"
            assets = {a.target: files[a.source] for a in expert.assets}
            guidance = assets["AGENTS.md"].decode()
            assert "商机管理专家" in guidance
            manifest = assets[".kxcz/manifest.json"]
            assert json.loads(manifest)["id"] == expert.id
            root = tmp_path / "workspaces" / aid
            (root / ".kxcz").mkdir(parents=True)
            (root / ".kxcz/manifest.json").write_bytes(manifest)
            services.agent_repo.create(
                agent_id=aid,
                user_id=uid,
                name=expert.name,
                config_json=json.dumps(
                    {
                        "workspace_dir": str(root),
                        "backend": {
                            "type": "local_shell",
                            "root_dir": str(root),
                            "virtual_mode": True,
                        },
                        "system_files_path": ".kxcz",
                    }
                ),
            )
            row = manager.get_row(aid)
            assert row.kind == "expert" and not row.is_shared
            config = manager._build_harness_config(row)
            from octop.infra.agents.middleware.manuscript import ManuscriptMiddleware

            assert sum(isinstance(m, ManuscriptMiddleware) for m in config.middleware or []) == 1
            capacity = [t for t in config.tools if t.name == "check_order_capacity"]
            assert len(capacity) == int(expert.id == "kxcz-growth-advisor")
            assert bool(capacity) == ("check_order_capacity" in guidance)
            advisor = {tool.name for tool in config.tools if tool.name.startswith("tax_advisor_")}
            assert bool(advisor) == ("tax_advisor_calculate" in guidance)
            guards = [
                item for item in (config.middleware or []) if isinstance(item, TaxAdvisorApproval)
            ]
            assert len(guards) == int(bool(advisor))
            if advisor:
                assert advisor == {
                    "tax_advisor_scenarios",
                    "tax_advisor_calculate",
                    "tax_advisor_review",
                }
                for operation in ("tax_advisor_calculate", "tax_advisor_review"):
                    assert operation not in (config.interrupt_on or {})
                    assert set(guards[0].interrupt_on[operation]["allowed_decisions"]) == {
                        "approve",
                        "reject",
                    }
            leads = [tool for tool in config.tools if tool.name == "manage_opportunities"]
            assert len(leads) == int(expert.id == OPPORTUNITY)
            assert bool(leads) == ("manage_opportunities" in guidance)
            if leads:
                approval = config.interrupt_on["manage_opportunities"]
                assert set(approval["allowed_decisions"]) == {"approve", "reject"}
                for action in ("template", "scan", "follow"):
                    request = SimpleNamespace(
                        tool_call={"name": "manage_opportunities", "args": {"action": action}},
                        state={"action_review": {}},
                    )
                    assert approval["when"](request), action
                # Online requests already require the precise main-graph review.
                # Only nested graphs need the stock fallback interrupt as well.
                from octop.infra.agents.security.action_confirmation import (
                    ActionConfirmationMiddleware,
                )

                guard = next(
                    item
                    for item in config.middleware
                    if isinstance(item, ActionConfirmationMiddleware)
                )
                for action in (
                    "public_search",
                    "public_changes",
                    "public_diligence",
                    "collect_start",
                    "collect_status",
                    "collect_result",
                ):
                    operation = {"name": "manage_opportunities", "args": {"action": action}}
                    request = SimpleNamespace(tool_call=operation, state={"action_review": {}})
                    assert guard.policy.reason(operation["name"], operation["args"])
                    assert not approval["when"](request)
                    request.state = {}
                    assert approval["when"](request)
                readonly = SimpleNamespace(
                    tool_call={"name": "manage_opportunities", "args": {}},
                    state={"action_review": {}},
                )
                assert not approval["when"](readonly)
                assert "error" in leads[0].invoke({"action": "template"})
            tools = [tool for tool in config.tools if tool.name == "plan_annual_salary"]
            assert bool(tools) == (expert.id in SALARY)
            assert bool(tools) == (b"plan_annual_salary" in assets["AGENTS.md"])
            if tools:
                hit.add(expert.id)
                assert len(tools) == 1
                assert "税参谋 → 年薪规划" in guidance
                assert "全年一次性奖金单独计税" in guidance and "confirmed=true" in guidance
                plan = {
                    "year": 2026,
                    "gross": 300000,
                    "months": 12,
                    "social": 1000,
                    "fund": 500,
                    "special": 2000,
                    "confirmed": True,
                }
                assert "error" in tools[0].invoke({**plan, "confirmed": False})
                assert tools[0].invoke(plan)["result"]["net"] == 265440
        assert hit == EXPERTS
    finally:
        db.close()


def test_finance_expert_ships_chinese_workbook_renderer(taxdesk_content):
    catalog, files = taxdesk_content
    assert "kxcz-financial-analysis" in {e.id for e in catalog.experts}
    renderer = files["skills/kxcz-mercury-bookkeeping/scripts/lib/excel-books.js"].decode()
    for name in ("利润表", "资产负债表", "现金流量表", "交易明细"):
        assert f'addWorksheet("{name}")' in renderer
    assert 's.name === "Revenue"' in renderer
    assert 'header: "金额", key: "amount"' in renderer
