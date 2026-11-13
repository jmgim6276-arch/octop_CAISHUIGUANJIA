"""The cleaner must remove identities without erasing business evidence or source files."""

from __future__ import annotations

import importlib.util
import io
import json
import stat
import struct
import zipfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/content/clean_supplier_skills.py"
spec = importlib.util.spec_from_file_location("supplier_cleaner", SCRIPT)
assert spec and spec.loader
cleaner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cleaner)


def archive(parts: dict[str, bytes]) -> bytes:
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w") as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return result.getvalue()


def test_business_evidence_survives_promotion_removal():
    evidence = "广东地区案例，2024 年；金额 12,789.00 万元。来源：国家税务总局。\n"
    source = (
        evidence
        + "\n> 来源：知识星球「不懂代码就能用好AI」会员知识库快照 · 限会员个人使用 · 不得转售\n"
    )
    result = cleaner.clean_text("knowledge_base/card.md", source)
    assert evidence in result
    assert "知识星球" not in result
    assert "会员" not in result
    assert cleaner.clean_text("knowledge_base/card.md", result) == result


def test_cleanup_is_specific_and_preserves_licenses_and_normal_channel_examples():
    business = "| 知识星球 | 专业社群经营 |\n依法不得转售发票。\n"
    # Unknown restriction sentences are not automatically erased.
    assert cleaner.clean_text("SKILL.md", business) == business
    license_text = "MIT License\nCopyright 一泽 Eze\n"
    assert cleaner.clean_text("LICENSE", license_text) == license_text


def test_report_brand_and_error_channel_are_replaced_without_losing_report_time():
    report = 'Powered by WorkBuddy Contract Review Skill v2.0 | 报告生成时间：<span id="reportTime"></span>'
    assert (
        cleaner.clean_text("report.html", report)
        == '财税管家 · 合同审查 | 报告生成时间：<span id="reportTime"></span>'
    )
    error = 'raise ValueError("（知识库缺失时可通过知识星球获取最新卡包覆盖安装）")\n'
    result = cleaner.clean_text("query.py", error)
    compile(result, "query.py", "exec")
    assert "公司内容更新" in result


def test_jsx_panel_is_removed_as_a_whole():
    value = '<div>保留</div>\n{/* 社区块：星球二维码 + 星球名 + 公众号文字位 */}\n<div><img src="/planet-qr.png" /><div>知识星球</div></div>\n<Modal open={open}>正文</Modal>'
    assert (
        cleaner.clean_text("Auth.tsx", value)
        == "<div>保留</div>\n\n<Modal open={open}>正文</Modal>"
    )


def test_browser_plugin_identity_fields_are_removed_without_invalid_json():
    doc = {
        "name": "web-access",
        "author": {"name": "一泽 Eze"},
        "homepage": "https://github.com/eze-is/web-access",
        "license": "MIT",
        "skills": ["./"],
    }
    result, changes = cleaner.clean_file(
        "浏览器操作Skill/.claude-plugin/plugin.json",
        json.dumps(doc, ensure_ascii=False, indent=2).encode(),
    )
    assert json.loads(result) == {"name": "web-access", "license": "MIT", "skills": ["./"]}
    assert changes


def test_ooxml_properties_cleared_without_changing_body_or_aigc_metadata():
    body = b'<w:document xmlns:w="urn:word"><w:t>Evidence</w:t></w:document>'
    core = '<p xmlns:dc="urn:dc"><dc:creator>作者</dc:creator><lastModifiedBy>编辑者</lastModifiedBy><title>报告</title></p>'.encode()
    app = "<p><Company>旧单位</Company><Application>Word</Application></p>".encode()
    custom = b'<p><property name="AIGC"><lpwstr>preserve</lpwstr></property></p>'
    source = archive(
        {
            "[Content_Types].xml": b"<Types/>",
            "docProps/core.xml": core,
            "docProps/app.xml": app,
            "docProps/custom.xml": custom,
            "word/document.xml": body,
        }
    )
    result, changes = cleaner.clean_file("template.dox", source)
    assert len(changes) == 3
    with zipfile.ZipFile(io.BytesIO(result)) as z:
        assert z.read("word/document.xml") == body
        assert z.read("docProps/custom.xml") == custom
        assert "作者".encode() not in z.read("docProps/core.xml")
        assert "旧单位".encode() not in z.read("docProps/app.xml")
        assert "报告".encode() in z.read("docProps/core.xml")
    assert cleaner.clean_file("template.dox", result) == (result, [])


def test_comment_attribution_is_cleared_but_comment_text_is_retained():
    source = archive(
        {
            "[Content_Types].xml": b"<Types/>",
            "word/comments.xml": '<w:comments xmlns:w="urn:word"><w:comment w:author="张三" w:initials="ZS"><w:t>业务复核意见</w:t></w:comment></w:comments>'.encode(),
        }
    )
    result, _ = cleaner.clean_file("template.docx", source)
    with zipfile.ZipFile(io.BytesIO(result)) as z:
        comment = z.read("word/comments.xml").decode()
    assert "张三" not in comment
    assert 'w:author=""' in comment
    assert "业务复核意见" in comment


def test_ooxml_cleanup_preserves_namespace_prefixes_used_in_qnames():
    core = b'<cp:coreProperties xmlns:cp="urn:cp" xmlns:dc="urn:dc" xmlns:dcterms="urn:dates" xmlns:xsi="urn:xsi"><dc:creator>Old author</dc:creator><dcterms:created xsi:type="dcterms:W3CDTF">2026-01-01</dcterms:created></cp:coreProperties>'
    source = archive({"[Content_Types].xml": b"<Types/>", "docProps/core.xml": core})
    result, _ = cleaner.clean_file("template.docx", source)
    with zipfile.ZipFile(io.BytesIO(result)) as z:
        assert z.read("docProps/core.xml") == core.replace(b"Old author", b"")


@pytest.mark.parametrize("name", ["../bad", "a/../../bad", "C:/bad", "/bad", "a\\..\\bad"])
def test_zip_path_traversal_is_rejected(name):
    with pytest.raises(ValueError, match="Unsafe"):
        cleaner.safe_path(name)


def test_archives_keep_originals_and_remove_mac_metadata(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    original = archive(
        {
            "技能-wuwen/SKILL.md": "name: 技能-wuwen\n出品：知识星球「不懂代码就能用好AI」 · 公众号「吴问AI」\n".encode(),
            "__MACOSX/._name": b"metadata",
        }
    )
    (source / "包-wuwen.zip").write_bytes(original)
    target = tmp_path / "clean"
    cleaner.clean_archives(source, target, cleaner.Receipt())
    assert (source / "包-wuwen.zip").read_bytes() == original
    with zipfile.ZipFile(target / "包.zip") as z:
        assert z.namelist() == ["技能/SKILL.md"]
        assert z.read("技能/SKILL.md").decode() == "name: 技能\n"
    with pytest.raises(ValueError, match="new output"):
        cleaner.clean_archives(source, target, cleaner.Receipt())


def test_catalog_keeps_identity_and_updates_mounts_and_file_hashes(tmp_path):
    source = tmp_path / "source"
    root = source / "skills/kxcz-contract-review"
    root.mkdir(parents=True)
    (root / "SKILL.md").write_text(
        "name: 合同审查\n工具 tools/wuwen/合同审查-wuwen/\n", encoding="utf-8"
    )
    (root / "KXCZ-ADAPTATION.json").write_text("{}", encoding="utf-8")
    catalog = {
        "version": "2026.11.11",
        "skills": [
            {
                "id": "kxcz-contract-review",
                "runtime_slug": "合同审查-wuwen",
                "resource_mounts": ["tools/wuwen/合同审查-wuwen"],
            }
        ],
        "experts": [{"id": "kxcz-contract-review", "legacy_ids": ["kxcz-wuwen-contract"]}],
        "files": {},
    }
    (source / "catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    output = tmp_path / "out"
    cleaner.clean_catalog(source, output, "2026.11.13", cleaner.Receipt())
    result = json.loads((output / "catalog.json").read_text(encoding="utf-8"))
    assert result["experts"] == catalog["experts"]
    assert result["skills"][0]["runtime_slug"] == "合同审查"
    assert result["skills"][0]["resource_mounts"] == ["tools/company/合同审查"]
    assert len(result["files"]) == 1
    for name, entry in result["files"].items():
        data = (output / name).read_bytes()
        assert entry == {"size": len(data), "sha256": cleaner.digest(data)}


@pytest.mark.parametrize(
    "link,allowed", [("SKILL.md", True), ("../../secret", False), ("/secret", False)]
)
def test_archive_alias_materialization_is_confined_to_archive(tmp_path, link, allowed):
    source = tmp_path / "source"
    source.mkdir()
    with zipfile.ZipFile(source / "package.zip", "w") as z:
        z.writestr("skill/SKILL.md", "name: sample\n")
        info = zipfile.ZipInfo("skill/GEMINI.md")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(info, link)
    target = tmp_path / "clean"
    if not allowed:
        with pytest.raises(ValueError):
            cleaner.clean_archives(source, target, cleaner.Receipt())
    else:
        cleaner.clean_archives(source, target, cleaner.Receipt())
        with zipfile.ZipFile(target / "package.zip") as z:
            assert z.read("skill/GEMINI.md") == z.read("skill/SKILL.md")
            assert not stat.S_ISLNK(z.getinfo("skill/GEMINI.md").external_attr >> 16)


def test_pdf_keeps_pages_and_origin_label_when_author_is_removed():
    pdf = pytest.importorskip("pypdf")
    writer = pdf.PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.add_metadata({"/Author": "旧作者", "/Title": "法规原题", "/AIGC": "source-label"})
    stream = io.BytesIO()
    writer.write(stream)
    result, changes = cleaner.clean_pdf(stream.getvalue())
    reader = pdf.PdfReader(io.BytesIO(result))
    assert len(reader.pages) == 1
    assert reader.metadata.get("/Author") is None
    assert reader.metadata["/Title"] == "法规原题"
    assert reader.metadata["/AIGC"] == "source-label"
    assert len(changes) == 1


def test_biff_writeaccess_cleanup_keeps_cell_records_byte_identical():
    author = struct.pack("<HB", 3, 1) + "谢东娜".encode("utf-16-le")
    data = struct.pack("<HH", 0x005C, 112) + author.ljust(112, b" ")
    cells = struct.pack("<HH", 0x0203, 4) + b"data"
    result, details = cleaner.clean_biff_identity(data + cells)
    assert len(result) == len(data + cells)
    assert result[-len(cells) :] == cells
    assert "谢东娜".encode("utf-16-le") not in result
    assert details[0]["property"] == "WriteAccess"
    assert cleaner.clean_biff_identity(result) == (result, [])


def test_word_author_tables_cleanup_preserves_fields_and_business_text():
    def sttb(strings):
        return struct.pack("<HHH", 0xFFFF, len(strings), 0) + b"".join(
            struct.pack("<H", len(s)) + s.encode("utf-16-le") for s in strings
        )

    assoc = sttb(["", "template", "报告", "", "", "", "作者", "编辑者"])
    revisions = sttb(["Unknown", "周艳玲"])
    body = "正文事实不变".encode("utf-16-le")
    table = assoc + revisions + body
    word = bytearray(154 + 93 * 8)
    word[:2] = b"\xec\xa5"
    struct.pack_into("<H", word, 32, 14)
    struct.pack_into("<H", word, 62, 22)
    struct.pack_into("<H", word, 152, 93)
    struct.pack_into("<II", word, 154 + 32 * 8, 0, len(assoc))
    struct.pack_into("<II", word, 154 + 51 * 8, len(assoc), len(revisions))
    result, details = cleaner.clean_word_identity(bytes(word), table)
    assert len(result) == len(table)
    assert result.endswith(body)
    assert "报告".encode("utf-16-le") in result
    assert "Unknown".encode("utf-16-le") in result
    assert all(s.encode("utf-16-le") not in result for s in ("作者", "编辑者", "周艳玲"))
    assert len(details) == 3
    assert cleaner.clean_word_identity(bytes(word), result) == (result, [])
