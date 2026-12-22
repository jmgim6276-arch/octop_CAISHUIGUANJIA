"""Offline sanity check for one expert topic in a company content source directory."""

from __future__ import annotations

import argparse
from pathlib import Path

from octop.infra.agents.middleware.expert_guides import guide_middleware, guide_paths
from octop.infra.content.catalog import ContentError, parse_json, validate_source


def check_guides(root: Path, expert_id: str, topic: str, expected: str) -> list[str]:
    """Exercise the runtime hint against the release's own mounts, without calling a model."""
    catalog = validate_source(root)
    expert = next((e for e in catalog.experts if e.id == expert_id), None)
    if not expert:
        raise ContentError("找不到指定专家")
    assets = {a.target: root / a.source for a in expert.assets}
    if not {"AGENTS.md", ".kxcz/manifest.json"} <= assets.keys():
        raise ContentError("缺少专家说明或清单")
    manifest = parse_json(assets[".kxcz/manifest.json"].read_bytes())
    middleware = guide_middleware(expert_id, None)
    if not middleware or not isinstance(manifest, dict) or manifest.get("id") != expert_id:
        raise ContentError("专家标识不一致或不支持")
    selected = set(expert.skills)
    for package in catalog.packages:
        if package.id in expert.packages:
            selected.update(package.skills)
    skills = [s for s in catalog.skills if s.id in selected]
    visible = [{"path": f"/skills/{s.runtime_slug}/SKILL.md"} for s in skills]
    available = {item["path"].lstrip("/") for item in visible} | set(assets)
    available.update(f"{mount}/SKILL.md" for s in skills for mount in s.resource_mounts)
    paths: list[str] = guide_paths(assets["AGENTS.md"].read_text(encoding="utf-8"), topic, visible)
    if not paths:
        raise ContentError("未命中唯一可用的指南，保留普通流程")
    if paths[-1] != expected or not set(paths) <= available:
        raise ContentError("指南与预期不符或相应资源未挂载")
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--expert", required=True)
    parser.add_argument("--topic", required=True)
    parser.add_argument("--expect", required=True, help="Expected workspace-relative SKILL.md path")
    args = parser.parse_args()
    try:
        paths = check_guides(args.source, args.expert, args.topic, args.expect)
    except (ContentError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print("指南匹配通过", args.expert, *paths, sep="  ")


if __name__ == "__main__":
    main()
