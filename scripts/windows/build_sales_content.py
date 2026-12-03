"""Build the unsigned operator upload from a trusted existing company release."""

import argparse
import io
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


def build_draft(base: VerifiedRelease, version: str) -> bytes:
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
    catalog["version"] = version
    files["catalog.json"] = canonical_json(catalog)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
    draft = buffer.getvalue()
    inspect_archive(draft)
    return draft


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path, help="current content.zip and release.json directory")
    parser.add_argument("trust_file", type=Path, help="independently trusted client public keys")
    parser.add_argument("version")
    parser.add_argument("output", type=Path, help="new local directory")
    args = parser.parse_args()
    base = verify_release(
        read_bounded(args.bundle / "content.zip", MAX_ARCHIVE_BYTES),
        read_bounded(args.bundle / "release.json", 65_536),
        trusted_keys(args.trust_file),
        app_version="1.0.5",
        capabilities=CAPABILITIES,
    )
    draft = build_draft(base, args.version)
    atomic_new_tree(args.output, {"content.zip": draft})


if __name__ == "__main__":
    main()
