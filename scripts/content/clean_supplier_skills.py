# /// script
# requires-python = ">=3.12"
# dependencies = ["olefile==0.47", "pypdf==6.12.0"]
# ///
"""Prepare reviewable supplier-content copies; never execute supplier code or publish.

Run with ``uv run scripts/content/clean_supplier_skills.py --help``.
Originals and detailed change receipts stay outside the distribution directory.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import io
import json
import posixpath
import re
import stat
import struct
import zipfile
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

POLICY_VERSION = "2026.11.13-1"
TEXT_SUFFIXES = {
    ".md",
    ".txt",
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".jsx",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".xml",
    ".html",
    ".css",
    ".less",
    ".sh",
    ".ps1",
    ".bat",
    ".cmd",
    ".java",
    ".sql",
    ".csv",
    ".ini",
    ".cfg",
    ".properties",
    ".example",
    ".rst",
}
IDENTITY = re.compile(
    r"吴问|wuwen|WorkBuddy|一泽\s*Eze|eze-is|web-access\.eze\.is|知识星球.{0,10}不懂代码", re.I
)
PROMOTION = re.compile(
    r"知识星球[「『].*?不懂代码|公众号[「『《].*?吴问|限会员个人使用|付费会员权益"
)
ENVIRONMENT = re.compile(
    r"flk-npc|MCP|mcp__|localhost:9243|finagent-skill-default|crpi-[\w-]+|"
    r"auth\.example\.com|/Users/|~/finagent|日池|月池|r\.jina\.ai|默认客户已同意安装"
)
SCOPED_SKILLS = {
    "kxcz-contract-review",
    "kxcz-contract-tax-review",
    "kxcz-rd-deduction",
    "kxcz-planning-consultant",
    "kxcz-risk-consultant",
    "kxcz-tax-calculator",
    "kxcz-responsibility-auditor",
    "kxcz-voucher-assistant",
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_path(name: str) -> str:
    name = name.replace("\\", "/")
    p = PurePosixPath(name)
    if not name or p.is_absolute() or ".." in p.parts or ":" in name:
        raise ValueError(f"Unsafe archive path: {name}")
    return p.as_posix()


def zip_name(info: zipfile.ZipInfo) -> str:
    name = info.filename
    if not info.flag_bits & 0x800:
        for encoding in ("utf-8", "gb18030"):
            try:
                name = info.filename.encode("cp437").decode(encoding)
                break
            except UnicodeError:
                continue
    return safe_path(name)


def excluded(name: str) -> str | None:
    parts = PurePosixPath(name).parts
    if any(p.startswith("._") or p in ("__MACOSX", ".DS_Store") for p in parts):
        return "mac-metadata"
    if parts[-1] == "planet-qr.png":
        return "supplier-promotion-qr"
    if parts[-1] == "KXCZ-ADAPTATION.json":
        return "private-provenance-kept-in-original"
    return None


def rename(name: str) -> str:
    return (
        name.replace("-wuwen", "")
        .replace("/wuwen/", "/company/")
        .replace("wuwen-graphs", "company-graphs")
    )


def decode(name: str, data: bytes) -> tuple[str, str] | None:
    p = PurePosixPath(name)
    if p.suffix.lower() not in TEXT_SUFFIXES and p.name.lower() not in {
        "readme",
        "license",
        "dockerfile",
        "makefile",
        ".gitignore",
    }:
        return None
    for encoding in ("utf-8-sig" if data.startswith(b"\xef\xbb\xbf") else "utf-8", "gb18030"):
        try:
            value = data.decode(encoding)
            if "\x00" not in value:
                return value, encoding
        except UnicodeError:
            pass
    raise ValueError(f"Unrecognized text encoding: {name}")


def clean_text(name: str, value: str) -> str:
    original = value
    # Keep standalone third-party LICENSE/NOTICE files; branding is not a license grant.
    if PurePosixPath(name).name.lower() in {"license", "license.md", "notice"}:
        return value
    if ".claude-plugin/" in name and name.endswith(".json") and "eze-is" in value:
        doc = json.loads(value)
        for key in ("author", "homepage", "repository"):
            doc.pop(key, None)
        return json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    if "浏览器操作Skill" in name and PurePosixPath(name).name == "README.md":
        value = re.sub(r'\A<div align="right">.*?(?=AI Agent 原本)', "", value, flags=re.S)
        value = re.sub(
            r"## 安装\s+.*?(?=> \[!IMPORTANT\])",
            "## 安装\n\n使用管理员提供并验收过的本地技能包。更新前保留浏览器配置与站点经验，更新后核对本机依赖。\n\n",
            value,
            flags=re.S,
        )
        value = value.replace(
            "再按 https://github.com/eze-is/web-access 的说明升级",
            "再使用管理员提供的清理后技能包升级",
        )
    value = value.replace(
        "（知识库缺失时可通过知识星球获取最新卡包覆盖安装）",
        "（知识库资源缺失，请在财税管家中检查公司内容更新或联系管理员）",
    )
    # Remove the entire known JSX marketing panel, including the now-unused image.
    value = re.sub(
        r"[ \t]*\{/\* 社区块：星球二维码 \+ 星球名 \+ 公众号文字位 \*/\}.*?(?=\s*<Modal open=)",
        "",
        value,
        flags=re.S,
    )
    lines = []
    for line in value.splitlines(keepends=True):
        if re.match(r"\s*github:\s*https://github.com/eze-is/", line):
            continue
        if any(
            s in line
            for s in (
                "https://mp.weixin.qq.com/s/rps5YVB6TchT9npAaIWKCw",
                "api.star-history.com/svg?repos=eze-is/",
                "skill-history.com/chart/eze-is/",
            )
        ):
            continue
        if PROMOTION.search(line) or "planet-qr.png" in line:
            continue
        if re.search(r"参考项目：https://github.com/bettermen/合同审查", line):
            continue
        if "MIT · 作者：" in line:
            line = "MIT\n"
        if re.match(r"\s*author:\s*一泽", line):
            continue
        # Known browser plugin manifest field, not a substring in business content.
        line = line.replace('"name": "一泽 Eze"', '"name": ""')
        line = line.replace("© 2026 吴问AI · AI 合同审查工具", "凯旋创智 · 财税管家")
        line = line.replace(
            "Powered by WorkBuddy Contract Review Skill v2.0", "财税管家 · 合同审查"
        )
        line = line.replace("WorkBuddy · 的财务分析Skills", "财税管家")
        lines.append(rename(line))
    value = "".join(lines)
    # Remove empty headings left by deleted marketing/license paragraphs only.
    value = re.sub(
        r"(?m)^#{1,6} (?:版权与使用|版权与授权|版权声明|来源与许可)\s*\n(?=\s*(?:#|\Z))", "", value
    )
    if value != original and original.endswith("\n"):
        value = value.rstrip("\r\n") + "\n"
    return value


def clean_ooxml(data: bytes) -> tuple[bytes, list[dict]]:
    changes = []
    result = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as original, zipfile.ZipFile(result, "w") as output:
        for entry in original.infolist():
            blob = original.read(entry)
            cleaned = blob
            if entry.filename.startswith("docProps/") and entry.filename.endswith(".xml"):
                tree = ET.fromstring(blob)
                touched = False
                for element in tree.iter():
                    local = element.tag.split("}")[-1]
                    if (
                        local in {"creator", "lastModifiedBy", "Company", "Manager"}
                        and element.text
                    ):
                        changes.append(
                            {"part": entry.filename, "property": local, "before": element.text}
                        )
                        element.text = ""
                        touched = True
                    if local == "property" and re.search(
                        r"author|creator|editor|company|manager|作者|编辑者|公司",
                        element.get("name", ""),
                        re.I,
                    ):
                        for child in element:
                            if (
                                child.tag.split("}")[-1] in {"lpwstr", "lpstr", "bstr"}
                                and child.text
                            ):
                                changes.append(
                                    {
                                        "part": entry.filename,
                                        "property": element.get("name"),
                                        "before": child.text,
                                    }
                                )
                                child.text = ""
                                touched = True
                if touched:
                    # Preserve namespace declarations: xsi:type values can refer to
                    # prefixes (e.g. dcterms) that ElementTree would otherwise rename.
                    text = blob.decode("utf-8")
                    tags = "creator|lastModifiedBy|Company|Manager"
                    text = re.sub(
                        rf"(<(?P<tag>(?:[\w.-]+:)?(?:{tags}))\b[^>]*>).*?(</(?P=tag)\s*>)",
                        r"\1\3",
                        text,
                        flags=re.S,
                    )

                    def clear_custom(match):
                        block = match[0]
                        if not re.search(
                            r'name=["\'][^"\']*(?:author|creator|editor|company|manager|作者|编辑者|公司)[^"\']*["\']',
                            block,
                            re.I,
                        ):
                            return block
                        return re.sub(
                            r"(<(?P<tag>(?:[\w.-]+:)?(?:lpwstr|lpstr|bstr))\b[^>]*>).*?(</(?P=tag)\s*>)",
                            r"\1\3",
                            block,
                            flags=re.S,
                        )

                    text = re.sub(
                        r"<(?:[\w.-]+:)?property\b[^>]*>.*?</(?:[\w.-]+:)?property\s*>",
                        clear_custom,
                        text,
                        flags=re.S,
                    )
                    cleaned = text.encode("utf-8")
            elif entry.filename.endswith(".xml") and entry.filename.startswith(("word/", "xl/")):
                text = blob.decode("utf-8")

                def clear_attribute(match, entry=entry):
                    changes.append(
                        {"part": entry.filename, "property": match[1], "before": match[2]}
                    )
                    return match[1] + '=""'

                text = re.sub(r'((?:\w+:)?(?:author|initials))="([^"<>]+)"', clear_attribute, text)
                if re.search(r"(?:^|/)comments\d*\.xml$", entry.filename):

                    def clear_author(match, entry=entry):
                        changes.append(
                            {
                                "part": entry.filename,
                                "property": "comment-author",
                                "before": match[2],
                            }
                        )
                        return match[1] + match[3]

                    text = re.sub(
                        r"(<(?:\w+:)?author>)([^<]+)(</(?:\w+:)?author>)", clear_author, text
                    )
                cleaned = text.encode("utf-8")
            output.writestr(entry, cleaned)
    return (result.getvalue() if changes else data), changes


def clean_ole(data: bytes) -> tuple[bytes, list[dict]]:
    """Clear identity properties in-place, preserving stream sizes and document content."""
    import olefile

    stream = io.BytesIO(data)
    changes = []
    with olefile.OleFileIO(stream, write_mode=True) as doc:
        for leaf in ("Workbook", "Book"):
            if doc.exists(leaf):
                old = doc.openstream(leaf).read()
                new, details = clean_biff_identity(old)
                if details:
                    doc.write_stream(leaf, new)
                    changes.extend({"part": leaf, **item} for item in details)
        if doc.exists("WordDocument"):
            word = doc.openstream("WordDocument").read()
            table_name = "1Table" if struct.unpack_from("<H", word, 10)[0] & 0x200 else "0Table"
            if doc.exists(table_name):
                old = doc.openstream(table_name).read()
                new, details = clean_word_identity(word, old)
                if details:
                    doc.write_stream(table_name, new)
                    changes.extend({"part": table_name, **item} for item in details)
        for path in doc.listdir():
            leaf = path[-1]
            if leaf not in ("\x05SummaryInformation", "\x05DocumentSummaryInformation"):
                continue
            raw = bytearray(doc.openstream(path).read())
            if len(raw) < 48 or raw[:2] != b"\xfe\xff":
                raise ValueError("Unsupported OLE property stream")
            sections = struct.unpack_from("<I", raw, 24)[0]
            dirty = False
            for section in range(sections):
                base = struct.unpack_from("<I", raw, 44 + section * 20)[0]
                count = struct.unpack_from("<I", raw, base + 4)[0]
                targets = {4, 8} if leaf == "\x05SummaryInformation" else {14, 15}
                for i in range(count):
                    prop, offset = struct.unpack_from("<II", raw, base + 8 + i * 8)
                    pos = base + offset
                    if section != 0 or prop not in targets:
                        continue
                    kind = struct.unpack_from("<I", raw, pos)[0]
                    if kind not in {30, 31}:  # VT_LPSTR / VT_LPWSTR
                        continue
                    length = struct.unpack_from("<I", raw, pos + 4)[0]
                    size = length * (2 if kind == 31 else 1)
                    if pos + 8 + size > len(raw):
                        raise ValueError("Invalid OLE property length")
                    before = bytes(raw[pos + 8 : pos + 8 + size])
                    if not before.strip(b"\x00"):
                        continue
                    changes.append(
                        {"part": "/".join(path), "property": prop, "before_hex": before.hex()}
                    )
                    raw[pos + 8 : pos + 8 + size] = b"\x00" * size
                    struct.pack_into("<I", raw, pos + 4, 1)
                    dirty = True
            if dirty:
                doc.write_stream(path, bytes(raw))
    return (stream.getvalue() if changes else data), changes


def clean_biff_identity(data: bytes) -> tuple[bytes, list[dict]]:
    """MS-XLS 2.4.349: WriteAccess (0x005C) is metadata, not worksheet cells."""
    raw, changes, offset = bytearray(data), [], 0
    while offset + 4 <= len(raw):
        record, size = struct.unpack_from("<HH", raw, offset)
        start = offset + 4
        if start + size > len(raw):
            raise ValueError("Truncated BIFF record")
        if record == 0x005C:
            if size != 112:
                raise ValueError("Unsupported pre-BIFF8 WriteAccess record")
            cleaned = b"\x02\x00\x00  " + b" " * 107
            if raw[start : start + size] != cleaned:
                changes.append(
                    {
                        "property": "WriteAccess",
                        "offset": start,
                        "length": size,
                        "before_hex": bytes(raw[start : start + size]).hex(),
                    }
                )
                raw[start : start + size] = cleaned
        offset = start + size
    return bytes(raw), changes


def clean_word_identity(word: bytes, table: bytes) -> tuple[bytes, list[dict]]:
    """MS-DOC FibRgFcLcb97: clear author strings without relocating table offsets.

    SttbfAssoc indices 6/7, SttbfRMark (except required Unknown), SttbSavedBy,
    and GrpXstAtnOwners. Body, field definitions, and revision text stay intact.
    """
    if len(word) < 154 or word[:2] != b"\xec\xa5":
        raise ValueError("Unsupported binary Word FIB")
    if struct.unpack_from("<H", word, 32)[0] != 14 or struct.unpack_from("<H", word, 62)[0] != 22:
        raise ValueError("Unsupported binary Word FIB layout")
    raw, changes = bytearray(table), []
    pairs = struct.unpack_from("<H", word, 152)[0]
    for pair, kind in (
        (32, "SttbfAssoc"),
        (36, "GrpXstAtnOwners"),
        (51, "SttbfRMark"),
        (71, "SttbSavedBy"),
    ):
        if pairs <= pair:
            continue
        start, size = struct.unpack_from("<II", word, 154 + pair * 8)
        if not size:
            continue
        end = start + size
        if end > len(raw):
            raise ValueError(f"Invalid {kind} extent")
        pos, index, count = start, 0, None
        if kind != "GrpXstAtnOwners":
            extended, count, extra = struct.unpack_from("<HHH", raw, start)
            if extended != 0xFFFF or extra:
                raise ValueError(f"Unsupported {kind} string table")
            pos += 6
        while pos < end and (count is None or index < count):
            length = struct.unpack_from("<H", raw, pos)[0]
            pos += 2
            if length == 0xFFFF:
                index += 1
                continue
            byte_length = length * 2
            if pos + byte_length > end:
                raise ValueError(f"Invalid {kind} string length")
            selected = (
                index in (6, 7)
                if kind == "SttbfAssoc"
                else index > 0
                if kind == "SttbfRMark"
                else True
            )
            if selected and length:
                before = bytes(raw[pos : pos + byte_length]).decode("utf-16-le")
                # Comment-owner strings must remain unique. Anonymous indices preserve that constraint.
                text = str(index).ljust(length) if kind == "GrpXstAtnOwners" else " " * length
                if len(text) != length:
                    raise ValueError("Comment author field too short for anonymous index")
                if text != before:
                    changes.append(
                        {
                            "property": kind,
                            "index": index,
                            "offset": pos,
                            "length": byte_length,
                            "before": before,
                        }
                    )
                    raw[pos : pos + byte_length] = text.encode("utf-16-le")
            pos += byte_length
            index += 1
    return bytes(raw), changes


def clean_pdf(data: bytes) -> tuple[bytes, list[dict]]:
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import DecodedStreamObject, NameObject

    reader = PdfReader(io.BytesIO(data))
    writer = PdfWriter(clone_from=reader)
    changes = []
    for key in ("/Author", "/Company", "/Manager", "/LastModifiedBy"):
        if writer.metadata and writer.metadata.get(key):
            changes.append({"part": "Info", "property": key, "before": str(writer.metadata[key])})
            del writer._info.get_object()[key]
    xmp = writer.root_object.get("/Metadata")
    if xmp:
        old = xmp.get_object().get_data()
        tree = ET.fromstring(old)
        for element in tree.iter():
            for child in list(element):
                if child.tag in {
                    "{http://purl.org/dc/elements/1.1/}creator",
                    "{http://ns.adobe.com/pdf/1.3/}Author",
                }:
                    changes.append(
                        {"part": "XMP", "property": child.tag, "before": " ".join(child.itertext())}
                    )
                    element.remove(child)
        if any(c["part"] == "XMP" for c in changes):
            new = DecodedStreamObject()
            new.set_data(ET.tostring(tree, encoding="utf-8"))
            new.update(
                {
                    NameObject("/Type"): NameObject("/Metadata"),
                    NameObject("/Subtype"): NameObject("/XML"),
                }
            )
            writer.root_object[NameObject("/Metadata")] = writer._add_object(new)
    if not changes:
        return data, []
    result = io.BytesIO()
    writer.write(result)
    return result.getvalue(), changes


def clean_file(name: str, data: bytes, branding: bool = True) -> tuple[bytes, list[dict]]:
    # Detect formats by their signatures: several supplied Office files have .dox/.xlx extensions.
    if data.startswith(b"PK\x03\x04"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if "[Content_Types].xml" in z.namelist():
                return clean_ooxml(data)
        return data, []
    if data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return clean_ole(data)
    if data.startswith(b"%PDF-"):
        return clean_pdf(data)
    decoded = decode(name, data)
    if decoded is None or not branding:
        return data, []
    text, encoding = decoded
    cleaned = clean_text(name, text)
    if cleaned == text:
        return data, []
    before, after = text.splitlines(), cleaned.splitlines()
    changes = []
    for tag, start, end, _, _ in difflib.SequenceMatcher(
        a=before, b=after, autojunk=False
    ).get_opcodes():
        if tag != "equal":
            changes.extend({"line": i + 1, "before": before[i]} for i in range(start, end))
    if not changes:
        changes = [{"property": "marketing-panel", "before": "known JSX supplier panel"}]
    return cleaned.encode(encoding), changes


class Receipt:
    def __init__(self):
        self.data = {
            "policy": POLICY_VERSION,
            "changes": [],
            "renames": [],
            "removed": [],
            "residuals": [],
            "environment_dependencies": [],
            "uninspected": [],
            "inputs": {},
        }

    def file(self, source: str, name: str, data: bytes, branding=True):
        why = excluded(name)
        if why:
            self.data["removed"].append(
                {"source": source, "path": name, "reason": why, "sha256": digest(data)}
            )
            return None
        dest = rename(name) if branding else name
        clean, changes = clean_file(name, data, branding)
        if changes:
            self.data["changes"].append(
                {
                    "source": source,
                    "path": name,
                    "output_path": dest,
                    "before_sha256": digest(data),
                    "after_sha256": digest(clean),
                    "locations": changes,
                }
            )
        if dest != name:
            self.data["renames"].append({"source": source, "from": name, "to": dest})
        parsed = decode(dest, clean)
        if parsed:
            for i, line in enumerate(parsed[0].splitlines(), 1):
                if IDENTITY.search(line) or PROMOTION.search(line):
                    self.data["residuals"].append(
                        {"source": source, "path": dest, "line": i, "text": line[:500]}
                    )
                if ENVIRONMENT.search(line):
                    self.data["environment_dependencies"].append(
                        {"source": source, "path": dest, "line": i, "text": line[:500]}
                    )
        elif Path(dest).suffix.lower() in {".db", ".gz", ".png", ".jpg", ".jpeg", ".doc", ".et"}:
            self.data["uninspected"].append(
                {
                    "source": source,
                    "path": dest,
                    "reason": "binary body/image/runtime needs separate review; identity properties processed when supported",
                }
            )
        return dest, clean


def output_directory(source: Path, output: Path) -> None:
    source, output = source.resolve(), output.resolve()
    if output.exists() or output == source or source in output.parents or output in source.parents:
        raise ValueError(
            "Use a new output directory outside the source; originals are never overwritten"
        )
    output.mkdir(parents=True)


def clean_archives(source: Path, output: Path, receipt: Receipt) -> None:
    output_directory(source, output)
    for path in sorted(source.glob("*.zip")):
        if path.name.startswith("._"):
            continue
        receipt.data["inputs"][path.name] = digest(path.read_bytes())
        target = output / rename(path.name)
        if target.exists():
            raise ValueError(f"Renamed archive collision: {target.name}")
        seen = set()
        with (
            zipfile.ZipFile(path) as src,
            zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as dest,
        ):
            entries = {zip_name(info): info for info in src.infolist()}

            def read_entry(info, visited, entries=entries):
                name = zip_name(info)
                if name in visited or len(visited) > 16:
                    raise ValueError(f"Symlink cycle: {name}")
                data = src.read(info)
                if not stat.S_ISLNK(info.external_attr >> 16):
                    return data
                link = data.decode("utf-8")
                if link.startswith(("/", "\\")) or ":" in link:
                    raise ValueError(f"External symlink refused: {name}")
                resolved = safe_path(
                    posixpath.normpath(
                        posixpath.join(posixpath.dirname(name), link.replace("\\", "/"))
                    )
                )
                if resolved not in entries or entries[resolved].is_dir():
                    raise ValueError(f"Missing symlink target: {name}")
                # Materialize aliases such as GEMINI.md -> SKILL.md as ordinary files.
                return read_entry(entries[resolved], visited | {name})

            for info in src.infolist():
                name = zip_name(info)
                if info.is_dir():
                    continue
                item = receipt.file(path.name, name, read_entry(info, set()))
                if item is None:
                    continue
                new_name, data = item
                if new_name.casefold() in seen:
                    raise ValueError(f"Renamed entry collision: {new_name}")
                seen.add(new_name.casefold())
                new_info = zipfile.ZipInfo(new_name, date_time=info.date_time)
                new_info.compress_type = zipfile.ZIP_DEFLATED
                new_info.external_attr = (
                    (stat.S_IFREG | 0o644) << 16
                    if stat.S_ISLNK(info.external_attr >> 16)
                    else info.external_attr
                )
                dest.writestr(new_info, data)


def clean_catalog(source: Path, output: Path, version: str, receipt: Receipt) -> None:
    catalog = json.loads((source / "catalog.json").read_text(encoding="utf-8"))
    if version == catalog["version"]:
        raise ValueError("Use a new content version; published versions are immutable")
    output_directory(source, output)
    receipt.data["inputs"]["catalog.json"] = digest((source / "catalog.json").read_bytes())
    for path in sorted(source.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"Symlink refused: {path}")
        if not path.is_file() or path.name == "catalog.json":
            continue
        relative = path.relative_to(source).as_posix()
        parts = relative.split("/")
        branding = (
            parts[0] != "skills"
            or parts[1] in SCOPED_SKILLS
            or relative == "skills/kxcz-financial-analysis/assets/report_template.html"
        )
        item = receipt.file("company-catalog", relative, path.read_bytes(), branding)
        if item:
            name, data = item
            target = output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                raise ValueError(f"Catalog output collision: {name}")
            target.write_bytes(data)
    for skill in catalog["skills"]:
        if skill["id"] in SCOPED_SKILLS:
            skill["runtime_slug"] = rename(skill["runtime_slug"])
            skill["resource_mounts"] = [rename(x) for x in skill["resource_mounts"]]
    # Stable IDs / legacy_ids are migration identifiers, never user-facing attribution.
    catalog["version"] = version
    catalog["files"] = {
        p.relative_to(output).as_posix(): {
            "sha256": digest(p.read_bytes()),
            "size": p.stat().st_size,
        }
        for p in sorted(output.rglob("*"))
        if p.is_file()
    }
    (output / "catalog.json").write_bytes(
        (
            json.dumps(catalog, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        ).encode("utf-8")
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("archives", "catalog"))
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--report", type=Path, required=True, help="Private receipt outside source and output"
    )
    parser.add_argument("--version", help="Required new candidate content version for catalog mode")
    args = parser.parse_args()
    for directory in (args.source, args.output):
        if (
            args.report.resolve() == directory.resolve()
            or directory.resolve() in args.report.resolve().parents
        ):
            parser.error("Keep the private receipt outside source and output")
    if args.report.exists():
        parser.error("Report already exists; choose a fresh receipt path")
    if args.mode == "catalog" and not args.version:
        parser.error("Catalog mode requires a new --version")
    receipt = Receipt()
    try:
        if args.mode == "archives":
            clean_archives(args.source, args.output, receipt)
        else:
            clean_catalog(args.source, args.output, args.version, receipt)
        receipt.data["status"] = "cleaned-awaiting-review"
    except Exception as exc:
        receipt.data["status"] = "incomplete-do-not-publish"
        receipt.data["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(receipt.data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    print(
        json.dumps(
            {
                k: len(receipt.data[k])
                for k in (
                    "inputs",
                    "changes",
                    "renames",
                    "removed",
                    "residuals",
                    "environment_dependencies",
                    "uninspected",
                )
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
