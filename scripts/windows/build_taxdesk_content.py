"""Build the tax desk's unsigned operator upload from reviewed commercial sources."""

import argparse
import io
import re
import zipfile
from pathlib import Path

from octop.infra.content.catalog import (
    OPPORTUNITY_PUBLIC,
    ContentError,
    canonical_json,
    inventory_files,
    parse_json,
    sha256,
    validate_source,
)
from octop.infra.content.release import inspect_archive, version_tuple
from octop.infra.content.storage import atomic_new_tree
from octop.infra.utils.frontmatter import parse_frontmatter

CONTENT = Path(__file__).resolve().parents[2] / "company-content"
DESK = CONTENT / "taxdesk"
SALARY = {"kxcz-tax-consultant", "kxcz-financial-analysis", "kxcz-solo-company"}
COACHES = {"kxcz-sales-coach", "kxcz-growth-advisor"}
PROPOSAL = "kxcz-tax-consulting-proposal"
OPPORTUNITY = "kxcz-opportunity"
ACCOUNTING = "kxcz-accounting-standards"
PYRAMID = "kxcz-pyramid-principle"
ADVISORY = {
    "kxcz-practice-growth": ("财税机构增长", "kxcz-practice-decisions", "经营决策与试单"),
    "kxcz-advisory-delivery": ("咨询项目交付", "kxcz-consulting-engagement", "访谈诊断与咨询交付"),
    "kxcz-sales-playbook": ("财税销售陪练", "kxcz-sales-conversation", "客户沟通与成交演练"),
}


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


def direct_skills(role: dict, pyramid_packages: set[str]) -> list[str]:
    """Grant the shared method once, without granting the rest of an office package."""
    if not pyramid_packages.isdisjoint(role["packages"]):
        return [sid for sid in role["skills"] if sid != PYRAMID]
    return list(dict.fromkeys([*role["skills"], PYRAMID]))


def build(version: str) -> tuple[bytes, dict]:
    source = CONTENT / "catalog"
    catalog = validate_source(source)
    if version_tuple(version) <= version_tuple(catalog.version):
        raise ContentError("content version must exceed the base catalog")
    spec = catalog.model_dump()
    spec.update(version=version, min_app_version="1.0.6", files={}, experts=[])
    files: dict[str, bytes] = {}

    def add(path: str, data: bytes) -> None:
        if path in files and files[path] != data:
            raise ContentError(f"asset collision: {path}")
        files[path] = data
        spec["files"][path] = {"size": len(data), "sha256": sha256(data)}

    def base_file(path: str) -> bytes:
        data = (source / path).read_bytes()
        if sha256(data) != catalog.files[path].sha256:
            raise ContentError(f"base catalog changed during build: {path}")
        return data

    # Select the package explicitly. The separate final accounts audit skill remains.
    packages = [p for p in spec["packages"] if p["id"] != "kxcz-construction"]
    spec["packages"] = packages
    retained = {sid for p in packages for sid in p["skills"]}
    pyramid_packages = {p["id"] for p in packages if PYRAMID in p["skills"]}
    if not pyramid_packages:
        raise ContentError("missing shared pyramid skill")
    spec["skills"] = [s for s in spec["skills"] if s["id"] in retained]
    for path in catalog.files:
        parts = path.split("/")
        if parts[0] != "skills" or parts[1] not in retained:
            continue
        # Do not ship a person's biography or instructions to imitate them.
        if parts[1] == ACCOUNTING and (
            parts[2] == "SKILL.md"
            or path.startswith(
                (
                    f"skills/{ACCOUNTING}/references/research/",
                    f"skills/{ACCOUNTING}/references/extraction-",
                )
            )
        ):
            continue
        if path == "skills/kxcz-mercury-bookkeeping/scripts/lib/excel-books.js":
            # The signed 1.0.5 input stays immutable. Use the reviewed localized renderer.
            add(path, (CONTENT / "skill-overrides" / path.removeprefix("skills/")).read_bytes())
            continue
        add(path, base_file(path))
    accounting = next(s for s in spec["skills"] if s["id"] == ACCOUNTING)
    accounting["description"] = "按报告主体、期间与交易实质核对确认、计量、分录和披露。"
    add(f"skills/{ACCOUNTING}/SKILL.md", (DESK / "accounting-standards.md").read_bytes())

    privacy = text(DESK / "opportunities.md")
    opportunity = {"id": OPPORTUNITY, "name": "财税商机", "skills": []}
    for record in parse_json((DESK / "opportunity-skills.json").read_bytes()):
        sid, name, guide = record["id"], record["name"], record["guide"]
        description = f"在商机管理专家中，根据本机筛选的摘要或用户确认的业务主题提供{name}建议。"
        opportunity["skills"].append(sid)
        spec["skills"].append(
            {"id": sid, "name": name, "description": description, "runtime_slug": sid}
        )
        body = f"---\nname: {sid}\ndescription: {description}\n---\n\n# {name}\n\n{guide}\n\n{privacy}\n"
        add(f"skills/{sid}/SKILL.md", body.encode())
    packages.append(opportunity)

    # Only ship the guide and its named, single-level Markdown references.
    methods = DESK / "advisory-skills"
    inventory = inventory_files(methods)
    for pid, (package_name, sid, name) in ADVISORY.items():
        guide_path = f"{sid}/SKILL.md"
        if guide_path not in inventory:
            raise ContentError(f"missing advisory skill: {sid}")
        document = (methods / guide_path).read_bytes()
        meta, body = parse_frontmatter(document.decode("utf-8-sig"))
        if meta.get("name") != sid or not str(meta.get("description") or "").strip():
            raise ContentError(f"invalid advisory skill metadata: {sid}")
        references = {f"{sid}/{p}" for p in re.findall(r"references/[\w-]+\.md", body)}
        available = {
            p for p in inventory if p.startswith(f"{sid}/references/") and p.endswith(".md")
        }
        if not references or references != available:
            raise ContentError(
                f"check advisory references for {sid}: {sorted(references ^ available)}"
            )
        packages.append({"id": pid, "name": package_name, "skills": [sid]})
        spec["skills"].append(
            {"id": sid, "name": name, "description": meta["description"], "runtime_slug": sid}
        )
        add(f"skills/{guide_path}", document)
        for path in sorted(references):
            add(f"skills/{path}", (methods / path).read_bytes())

    originals = {item.id: item for item in catalog.experts}
    shared = {
        a.target: a.source
        for a in originals["kxcz-tax-consultant"].assets
        if a.target == "COMMON.md" or a.target.startswith("tools/")
    }

    def build_expert(role: dict) -> None:
        eid = role["id"]
        directory = CONTENT / "experts" / eid
        original = originals.get(eid)
        assets = []
        capabilities = ["company-content-v1", "taxdesk-v1"]
        label, description = role["label"], role["description"]
        guide = [
            f"# {label['zh']}",
            role["guide"],
            "每轮答复和成稿都先用金字塔原理提炼。保留本专业的判断和口吻，按用户指定的形式直接交付。",
            privacy,
        ]
        manifest = {}
        if eid in COACHES:
            manifest = parse_json((directory / "manifest.json").read_bytes())
            guide.append(text(directory / "AGENTS.md"))
        if eid in SALARY:
            guide.append(text(DESK / "salary.md"))
        if eid not in COACHES | {OPPORTUNITY, "kxcz-crs"}:
            guide.append(text(DESK / "advisor.md"))
        if eid == OPPORTUNITY:
            capabilities.extend(["opportunity-expert-v1", OPPORTUNITY_PUBLIC])
            guide.append(text(DESK / "opportunity-tool.md"))
        for pid in role["packages"]:
            if pid in ADVISORY:
                sid = ADVISORY[pid][1]
                guide.append(
                    "先确定用户本轮要交给谁、做什么决定、用什么形式。任务匹配时先读专属技能，再按需读对应案例。"
                    "案例只供参考，不能套用姓名、地点、金额、经历或承诺。换客户时清除上个客户的事实。"
                    "用金字塔原理提炼，先交付答案，再给影响决定的理由和可执行的下一步。"
                    "只要成稿就只交成稿，内部复核与客户正文分开。不要向客户展示内部路径或标识。"
                )
                guide.append(f"专属方法：`{sid}`。")

        def mount(name: str, target: str, data: bytes) -> None:
            add(name, data)
            assets.append({"source": name, "target": target})

        if eid not in COACHES | {OPPORTUNITY}:
            capabilities += ["company-skills-python", "company-skills-node"]
            guide.append(
                "先读 COMMON.md，按任务选择已挂载的技能和资料。仅向用户说明业务名称，不展示内部目录与来源标识。"
            )
            for target, path in shared.items():
                mount(path, target, base_file(path))
            if original:
                for asset in original.assets:
                    if asset.target == "资料清单.md" or (
                        asset.target.startswith("tools/") and asset.target not in shared
                    ):
                        mount(asset.source, asset.target, base_file(asset.source))
            else:
                materials = (
                    (directory / "资料清单.md").read_bytes()
                    if eid == PROPOSAL
                    else (f"# {label['zh']}资料清单\n\n{role['guide']}\n").encode()
                )
                mount(f"experts/{eid}/资料清单.md", "资料清单.md", materials)
        if eid == PROPOSAL:
            for title in ("服务建议书", "专项咨询底稿", "合规整改方案"):
                name = f"{title}.md"
                mount(
                    f"experts/{eid}/{name}",
                    f"tools/templates/{name}",
                    (directory / name).read_bytes(),
                )

        icon = (
            "globe-white"
            if eid in {"kxcz-contract-tax-review", "kxcz-tax-risk", "kxcz-tax-planning"}
            else "globe"
        )
        manifest.update(
            id=eid,
            label=label,
            description=description,
            color=manifest.get("color", "#1768A5"),
            icon_name=manifest.get("icon_name", icon),
            prompt_files=["AGENTS.md"],
            welcome_message=role.get(
                "welcome_message", manifest.get("welcome_message", description)
            ),
        )
        if role.get("prompts"):
            manifest["quick_prompts"] = [
                dict(item, description=item["prompt"], icon_name="clipboard-list", color="#e8f4ff")
                for item in role["prompts"]
            ]
        mount(f"experts/{eid}/manifest.json", ".kxcz/manifest.json", canonical_json(manifest))
        mount(f"experts/{eid}/AGENTS.md", "AGENTS.md", ("\n\n".join(guide) + "\n").encode())
        spec["experts"].append(
            {
                "id": eid,
                "legacy_ids": original.legacy_ids if original else [],
                "name": label["zh"],
                "description": description["zh"],
                "icon_name": manifest["icon_name"],
                "color": manifest["color"],
                "skills": direct_skills(role, pyramid_packages),
                "packages": role["packages"],
                "assets": assets,
                "required_capabilities": capabilities,
            }
        )

    for role in parse_json((DESK / "roster.json").read_bytes()):
        build_expert(role)
    files["catalog.json"] = canonical_json(spec)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for path, data in sorted(files.items()):
            info = zipfile.ZipInfo(path)
            info.create_system = 3
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    payload = output.getvalue()
    checked, _ = inspect_archive(payload)
    report = {
        "version": checked.version,
        "sha256": sha256(payload),
        "unsigned": True,
        "min_app_version": checked.min_app_version,
        "required_capabilities": sorted(
            {c for e in checked.experts for c in e.required_capabilities}
        ),
        "skills": len(checked.skills),
        "packages": len(checked.packages),
        "files": len(checked.files),
        "experts": [
            {"id": e.id, "name": e.name, "packages": e.packages, "skills": e.skills}
            for e in checked.experts
        ],
    }
    return payload, report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("output", type=Path, help="New directory for content.zip and inventory")
    args = parser.parse_args()
    archive, report = build(args.version)
    atomic_new_tree(
        args.output.resolve(), {"content.zip": archive, "inventory.json": canonical_json(report)}
    )
    print(
        report["version"],
        len(report["experts"]),
        report["skills"],
        report["packages"],
        report["sha256"],
    )
