"""Build the unsigned operator upload from a trusted existing company release."""

import argparse
import io
import json
import zipfile
from pathlib import Path

from octop.infra.content.bundle import read_bounded
from octop.infra.content.catalog import ContentError, canonical_json, parse_json, sha256
from octop.infra.content.release import (
    MAX_ARCHIVE_BYTES,
    VerifiedRelease,
    inspect_archive,
    verify_release,
    version_tuple,
)
from octop.infra.content.runtime import trusted_keys
from octop.infra.content.storage import atomic_new_tree

EXPERT_IDS = ("kxcz-sales-coach", "kxcz-growth-advisor")
SOURCE = Path(__file__).resolve().parents[2] / "company-content/experts"
CAPABILITIES = {"company-content-v1", "company-skills-node", "company-skills-python"}


def build_draft(base: VerifiedRelease, version: str, *, standard: bool = False) -> bytes:
    if version_tuple(version) <= version_tuple(base.catalog.version):
        raise ContentError("new content version must exceed the base version")
    catalog = parse_json(base.files["catalog.json"])
    files = dict(base.files)
    for expert_id in EXPERT_IDS:
        if any(expert["id"] == expert_id for expert in catalog["experts"]):
            raise ContentError(f"expert already exists: {expert_id}")
        manifest = parse_json((SOURCE / expert_id / "manifest.json").read_bytes())
        if manifest["id"] != expert_id:
            raise ContentError("expert manifest ID mismatch")
        assets = []
        for filename, target in (
            ("AGENTS.md", "AGENTS.md"),
            ("manifest.json", ".kxcz/manifest.json"),
        ):
            path = f"experts/{expert_id}/{filename}"
            if path in files:
                raise ContentError("expert asset already exists")
            data = (SOURCE / expert_id / filename).read_bytes()
            files[path] = data
            catalog["files"][path] = {"size": len(data), "sha256": sha256(data)}
            assets.append({"source": path, "target": target})
        catalog["experts"].append(
            {
                "id": expert_id,
                "name": manifest["label"]["zh"],
                "description": manifest["description"]["zh"],
                "icon_name": manifest["icon_name"],
                "color": manifest["color"],
                "assets": assets,
                "required_capabilities": ["company-content-v1"],
                "skills": [],
                "packages": [],
            }
        )
    if standard:
        curate(catalog, files)
    return _archive(catalog, files, version)


def revise_growth(base: VerifiedRelease, version: str) -> bytes:
    """Append the growth guide without dropping standard curation or later additions."""
    if version_tuple(version) <= version_tuple(base.catalog.version):
        raise ContentError("new content version must exceed the base version")
    eid = "kxcz-growth-advisor"
    original = f"experts/{eid}/AGENTS.md"
    active = f"shared/standard/{eid}/AGENTS.md"
    bindings = [
        (expert.id, asset.source, asset.target)
        for expert in base.catalog.experts
        for asset in expert.assets
        if asset.source in (original, active)
    ]
    if bindings != [(eid, active, "AGENTS.md")]:
        raise ContentError("expected the standard growth advisor")
    files = dict(base.files)
    catalog = parse_json(files["catalog.json"])
    old = files.get(original, b"")
    new = (SOURCE / eid / "AGENTS.md").read_bytes()
    if not old or not new.startswith(old) or new == old or not files[active].startswith(old):
        raise ContentError("expected an append-only growth guide update")
    files[active] = new + files[active][len(old) :]
    files[original] = new
    for path in (original, active):
        catalog["files"][path] = {"size": len(files[path]), "sha256": sha256(files[path])}
    return _archive(catalog, files, version)


def _archive(catalog: dict, files: dict[str, bytes], version: str) -> bytes:
    catalog["version"] = version
    files["catalog.json"] = canonical_json(catalog)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
    draft = buffer.getvalue()
    inspect_archive(draft)
    return draft


def curate(catalog: dict, files: dict[str, bytes]) -> None:
    """Select templates, preserving the complete original inventory for existing owners."""
    by_id = {item["id"]: item for item in catalog["experts"]}
    proposal = by_id["kxcz-tax-consulting-proposal"]
    plan = json.loads((SOURCE / "standard-consulting.json").read_bytes())
    catalog["experts"] = []
    for spec in plan:
        expert = by_id[spec["id"]]
        expert["name"] = spec["name"]
        expert["skills"] = list(dict.fromkeys([*expert["skills"], "kxcz-pyramid-principle"]))
        expert["packages"] = list(dict.fromkeys([*expert["packages"], *spec["packages"]]))
        assets = expert["assets"]
        if expert["id"] == "kxcz-tax-consultant":
            expert["skills"] = list(dict.fromkeys(expert["skills"] + proposal["skills"]))
            for asset in proposal["assets"]:
                target = asset["target"]
                if target == ".kxcz/manifest.json":
                    continue
                existing = next((a for a in assets if a["target"] == target), None)
                if existing and existing["source"] == asset["source"]:
                    continue
                if target == "AGENTS.md":
                    target = "tools/proposal/guide.md"
                elif target == "资料清单.md":
                    target = "tools/proposal/资料清单.md"
                elif existing:
                    raise ContentError(f"proposal resource collision: {target}")
                assets.append({"target": target, "source": asset["source"]})
        for asset in assets:
            target = asset["target"]
            if target not in {"AGENTS.md", ".kxcz/manifest.json"}:
                continue
            data = files[asset["source"]]
            if target == "AGENTS.md":
                data += (
                    "\n\n## "
                    + spec["name"]
                    + "\n"
                    + spec["guide"]
                    + " 需要组织书面结论时按需使用金字塔原理。\n"
                ).encode()
            else:
                manifest = parse_json(data)
                for lang in ("zh", "en"):
                    if (
                        lang == "zh"
                        or manifest["label"].get(lang) == expert.get("name")
                        or any(ord(c) > 127 for c in manifest["label"].get(lang, ""))
                    ):
                        manifest["label"][lang] = spec["name"]
                data = canonical_json(manifest)
            path = f"shared/standard/{expert['id']}/{target.split('/')[-1]}"
            asset["source"] = path
            files[path] = data
            catalog["files"][path] = {"size": len(data), "sha256": sha256(data)}
        catalog["experts"].append(expert)

    # 1.0.5 rejects files under experts/<absent-id>. Retain their exact bytes
    # under shared/ and remap references without registering extra templates.
    kept = {item["id"] for item in catalog["experts"]}
    for source in list(catalog["files"]):
        parts = source.split("/")
        if parts[0] != "experts" or parts[1] in kept:
            continue
        target = "shared/legacy/" + source
        if target in files:
            raise ContentError(f"legacy archive collision: {source}")
        catalog["files"][target] = catalog["files"].pop(source)
        files[target] = files.pop(source)
        for item in catalog["experts"]:
            for asset in item["assets"]:
                if asset["source"] == source:
                    asset["source"] = target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path, help="current content.zip and release.json directory")
    parser.add_argument("trust_file", type=Path, help="independently trusted client public keys")
    parser.add_argument("version")
    parser.add_argument("output", type=Path, help="new local directory")
    parser.add_argument(
        "--revise-growth", action="store_true", help="patch the standard growth guide only"
    )
    args = parser.parse_args()
    base = verify_release(
        read_bounded(args.bundle / "content.zip", MAX_ARCHIVE_BYTES),
        read_bounded(args.bundle / "release.json", 65_536),
        trusted_keys(args.trust_file),
        app_version="1.0.5",
        capabilities=CAPABILITIES,
    )
    draft = (
        revise_growth(base, args.version)
        if args.revise_growth
        else build_draft(base, args.version, standard=True)
    )
    atomic_new_tree(args.output, {"content.zip": draft})


if __name__ == "__main__":
    main()
