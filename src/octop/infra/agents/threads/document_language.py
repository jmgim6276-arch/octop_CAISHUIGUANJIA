"""Best-effort checks of user-facing labels and prose. Never edit or echo customer data."""

from __future__ import annotations

import csv
import io
import re
import zlib
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

_TEXT = {".txt", ".md", ".csv"}
_MIB = 1024 * 1024
_LABEL = re.compile(
    r"\b(?:amount|analysis|appendix|assets|audit|balance|budget|checklist|conclusions?|costs?|credit|currency|"
    r"customers?|date|debit|description|expenses?|findings?|forecast|income|invoice|liabilities|"
    r"introduction|loss|name|notes?|overview|payments?|price|profit|quantity|recommendations?|reports?|results?|"
    r"revenue|review|risks?|sales|status|summary|tax|total|transactions?)\b|\b(?:action plan|cash flow|due diligence|next steps)\b",
    re.I,
)
_PROSE = re.compile(
    r"\b(?:the|this|these|our|your|we|you|are|was|were|is|should|must|will|has|have|for|from|to|with|and|of)\b",
    re.I,
)
_LITERAL = re.compile(
    r"(?:https?://|www\.)\S+|(?<![\w.+-])[\w.+-]+@[\w.-]+"
    r"|(?<![a-z0-9_./-])[a-z0-9_./-]+\.[a-z]{2,}\b"
    r"|(?<![a-z0-9_-])[a-z0-9]+(?:[-_][a-z0-9]+)+|`[^`]*`",
    re.I,
)


def _english(text: str, *, header: bool = False) -> bool:
    text = text[:4096].strip()
    if text.startswith("=") or not re.search(r"[A-Za-z]{2}", text):
        return False
    text = _LITERAL.sub(" ", text)
    if re.search(r"\b(?:Ltd|LLC|Inc|Corp|GmbH)\b", text, re.I):
        return False
    words = re.findall(r"[a-zA-Z]{2,}", text)
    if _LABEL.search(text) and (len(words) >= 2 or header):
        return True
    return len(words) >= 4 and bool(_PROSE.search(text))


def text_issue(text: str, suffix: str) -> str | None:
    """Inspect authored text and column headers, not customer rows or code blocks."""
    suffix = suffix.lower()
    if suffix not in _TEXT or len(text) > 2 * _MIB or "\x00" in text:
        return None
    if suffix == ".csv":
        try:
            for row in csv.reader(io.StringIO(text)):
                if any(field.strip() for field in row):
                    return "表格首行表头" if any(_english(c, header=True) for c in row) else None
        except csv.Error:
            return None
        return None
    fence = ""
    for n, line in enumerate(io.StringIO(text), 1):
        line = line.strip()
        if suffix == ".md":
            if line.startswith(("```", "~~~")):
                if not fence:
                    fence = line[:3]
                elif line.startswith(fence):
                    fence = ""
                continue
            if fence or line.startswith(">"):
                continue
        if _english(line, header=line.startswith(("#", "|"))):
            return f"正文第{n}行"
    return None


def _xml(book: ZipFile, name: str) -> ET.Element:
    part = book.getinfo(name)
    if part.file_size > 4 * _MIB or part.compress_type not in {ZIP_STORED, ZIP_DEFLATED}:
        raise ValueError
    raw = book.read(part)
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw or b"\0" in raw:
        raise ValueError
    return ET.fromstring(raw.decode("utf-8-sig"))


def _runs(element: ET.Element) -> str:
    return "".join(t.text or "" for t in element.iterfind(".//{*}t"))


def _workbook_issue(book: ZipFile) -> str | None:
    shared = []
    if "xl/sharedStrings.xml" in book.namelist():
        shared = [_runs(si) for si in _xml(book, "xl/sharedStrings.xml").iterfind("{*}si")]
    rels = "xl/_rels/workbook.xml.rels"
    targets = {}
    if rels in book.namelist():
        targets = {rel.get("Id"): rel.get("Target", "") for rel in _xml(book, rels)}
    seen: set[str] = set()
    for index, sheet in enumerate(_xml(book, "xl/workbook.xml").iterfind(".//{*}sheet"), 1):
        if sheet.get("state", "visible") != "visible":
            continue
        if _english(sheet.get("name", ""), header=True):
            return f"第{index}张工作表名称"
        ref = next((v for k, v in sheet.attrib.items() if k.endswith("}id")), None)
        name = targets.get(ref, f"worksheets/sheet{index}.xml")
        if not re.fullmatch(r"(?:/xl/)?worksheets/sheet\d+\.xml", name):
            continue
        key = name.lstrip("/") if name.startswith("/") else "xl/" + name
        if key in seen:
            return None
        seen.add(key)
        root = _xml(book, key)
        for n, row in enumerate(root.iterfind(".//{*}row"), 1):
            if n > 5:
                break
            if row.get("hidden") in {"1", "true"}:
                continue
            for col, cell in enumerate(row.iterfind("{*}c"), 1):
                if col > 256:
                    break
                if cell.find("{*}f") is not None:
                    continue
                value = cell.findtext("{*}v", "") or ""
                if cell.get("t") == "s":
                    pos = int(value)
                    value = shared[pos] if 0 <= pos < len(shared) else ""
                elif cell.get("t") == "inlineStr":
                    value = _runs(cell)
                elif cell.get("t") != "str":
                    continue
                if _english(value, header=n == 1):
                    return f"第{index}张工作表第{n}行"
    return None


def _office_issue(book: ZipFile, suffix: str) -> str | None:
    parts = book.infolist()
    if (
        len(parts) > 512
        or len({p.filename for p in parts}) != len(parts)
        or sum(p.file_size for p in parts) > 16 * _MIB
    ):
        return None
    if suffix == ".xlsx":
        return _workbook_issue(book)
    for part in parts:
        name = part.filename
        if suffix == ".docx" and re.fullmatch(r"word/(?:document|header\d+|footer\d+)\.xml", name):
            section = "页眉" if "header" in name else "页脚" if "footer" in name else "正文"
        elif suffix == ".pptx" and (
            match := re.fullmatch(r"ppt/slides/slide([0-9]{1,4})\.xml", name)
        ):
            section = f"幻灯片第{match[1]}页"
        else:
            continue
        root = _xml(book, name)
        if root.get("show") in {"0", "false"}:
            continue
        for n, p in enumerate(root.iterfind(".//{*}p"), 1):
            if p.find(".//{*}vanish") is None and _english(_runs(p), header=True):
                return f"{section}第{n}段"
    return None


def document_issue(path: Path, suffix: str) -> str | None:
    """Read one authorized extensionless snapshot. Unsupported or invalid files are skipped."""
    suffix = suffix.lower()
    try:
        if suffix in _TEXT:
            with path.open("rb") as stream:
                data = stream.read(2 * _MIB + 1)
            if len(data) > 2 * _MIB:
                return None
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = data.decode("gb18030")
            return text_issue(text, suffix)
        if suffix in {".docx", ".xlsx", ".pptx"} and path.stat().st_size <= 8 * _MIB:
            with ZipFile(path) as book:
                return _office_issue(book, suffix)
    except (OSError, ValueError, LookupError, RuntimeError, BadZipFile, ET.ParseError, zlib.error):
        return None
    return None
