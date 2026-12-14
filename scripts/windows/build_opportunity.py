"""Append an opportunity advisor to the audited eight-advisor draft."""

import argparse
import json
import zipfile
from pathlib import Path
from octop.infra.content.catalog import canonical_json, sha256
from octop.infra.content.release import inspect_archive

BASE = "79a1d94e5a29ac2d537d1dd9608cc1ef9386529095e8991599e65f8a071e8268"


def build(base, output):
    data = base.read_bytes()
    if sha256(data) != BASE:
        raise ValueError("Expected reviewed 2026.12.5 standard draft")
    _, files = inspect_archive(data)
    catalog = json.loads(files["catalog.json"])
    catalog["version"] = "2026.12.14"
    eid = "kxcz-opportunity"
    root = Path(__file__).resolve().parents[2] / "company-content/experts" / eid
    manifest = json.loads((root / "manifest.json").read_bytes())

    def add(path, data):
        if path in files:
            raise ValueError(path)
        files[path] = data
        catalog["files"][path] = {"sha256": sha256(data), "size": len(data)}

    assets = []
    for name in ["manifest.json", "AGENTS.md", "tools/radar.py", "tools/watch.py"]:
        path = f"experts/{eid}/{name}"
        add(path, (root / name).read_bytes())
        assets.append(
            dict(source=path, target=".kxcz/manifest.json" if name == "manifest.json" else name)
        )
    skills = []
    for f in sorted(root.glob("skills/*/SKILL.md")):
        slug = f.parent.name
        skills.append(slug)
        add(f"skills/{slug}/SKILL.md", f.read_bytes())
        catalog["skills"].append(
            dict(
                id=slug,
                runtime_slug=slug,
                name=f.read_text(encoding="utf8").split("# ")[1].splitlines()[0],
            )
        )
    if len(skills) != 8:
        raise ValueError("Need eight skills")
    catalog["packages"].append(dict(id=eid, name="财税商机", skills=skills))
    catalog["experts"].append(
        dict(
            id=eid,
            name=manifest["label"]["zh"],
            description=manifest["description"]["zh"],
            color=manifest["color"],
            icon_name="globe",
            skills=skills,
            packages=[eid],
            assets=assets,
            required_capabilities=["company-content-v1", "company-skills-python"],
        )
    )
    files["catalog.json"] = canonical_json(catalog)
    with zipfile.ZipFile(output, "x") as z:
        for key, v in sorted(files.items()):
            z.writestr(zipfile.ZipInfo(key), v, compress_type=zipfile.ZIP_DEFLATED)
    check, _ = inspect_archive(output.read_bytes())
    print(check.version, len(check.experts), len(check.skills), sha256(output.read_bytes()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("base", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    build(args.base, args.output)
