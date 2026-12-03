"""A compact fixture for the offline operator's catalog projection."""

import json

from scripts.windows.build_sales_content import SOURCE, curate


def test_projection_preserves_original_bytes_and_proposal_templates():
    plan = json.loads((SOURCE / "standard-consulting.json").read_bytes())
    retained = [spec["id"] for spec in plan]
    extra = "kxcz-tax-consulting-proposal"
    files = {}
    experts = []
    for identifier in [*retained, extra, "kxcz-general-assistant"]:
        assets = []
        for filename, target, data in [
            ("AGENTS.md", "AGENTS.md", identifier.encode()),
            ("manifest.json", ".kxcz/manifest.json", b'{"label":{"zh":"old","en":"English"}}'),
        ]:
            path = f"experts/{identifier}/{filename}"
            files[path] = data
            assets.append({"target": target, "source": path})
        if identifier == extra:
            path = f"experts/{identifier}/proposal.md"
            files[path] = b"template"
            assets.append({"target": "tools/templates/proposal.md", "source": path})
        experts.append(
            {
                "id": identifier,
                "name": identifier,
                "skills": ["existing"],
                "packages": ["original"],
                "assets": assets,
            }
        )
    before = dict(files)
    catalog = {"experts": experts, "files": dict.fromkeys(files, {})}
    curate(catalog, files)
    assert len(retained) == len(set(retained)) == 8
    assert [e["id"] for e in catalog["experts"]] == retained
    for source, data in before.items():
        assert files.get(source, files.get("shared/legacy/" + source)) == data
    for expert, spec in zip(catalog["experts"], plan, strict=True):
        assert expert["skills"] == ["existing", "kxcz-pyramid-principle"]
        assert expert["packages"] == ["original", *spec["packages"]]
        assets = {a["target"]: files[a["source"]] for a in expert["assets"]}
        assert json.loads(assets[".kxcz/manifest.json"])["label"] == {
            "en": "English",
            "zh": spec["name"],
        }
        if expert["id"] == "kxcz-tax-consultant":
            assert assets["tools/templates/proposal.md"] == b"template"
            assert assets["tools/proposal/guide.md"] == extra.encode()
