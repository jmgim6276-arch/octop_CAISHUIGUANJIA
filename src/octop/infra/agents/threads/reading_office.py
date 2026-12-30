"""Bounded text views of the exact Office or PDF bytes selected for delivery."""

from __future__ import annotations

import re
import zlib
from collections.abc import Iterator
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, localcontext
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from octop.infra.agents.threads.document_language import _runs, _xml

_SECTION = tuple[str, list[list[str]]]
_ON = {"1", "true", "on"}
_LIMIT = 100_000


def _parts(
    book: ZipFile, folder: str, main: str, tag: str, stem: str
) -> Iterator[tuple[str, ET.Element]]:
    """Read parts in document order, never following external relationships."""
    rels = _xml(book, f"{folder}/_rels/{main}.xml.rels")
    targets = {
        r.get("Id"): r.get("Target", "")
        for r in rels
        if r.get("TargetMode", "Internal") == "Internal"
    }
    seen = set()
    for i, node in enumerate(_xml(book, f"{folder}/{main}.xml").iterfind(f".//{{*}}{tag}"), 1):
        if node.get("state", "visible") != "visible":
            continue
        ref = next((v for k, v in node.attrib.items() if k.endswith("}id")), None)
        part = targets.get(ref, "").removeprefix(f"/{folder}/")
        if not re.fullmatch(stem + r"\d{1,6}\.xml", part) or part in seen:
            continue
        seen.add(part)
        yield node.get("name", f"第 {i} 页"), _xml(book, f"{folder}/{part}")


def _number(raw: str, fmt: str, epoch: datetime) -> str:
    from openpyxl.utils.datetime import from_excel

    if not raw or len(raw) > 80:
        return raw
    if fmt.lower() in {
        "yyyy-mm-dd",
        "yyyy/m/d",
        "yyyy/mm/dd",
        "mm-dd-yy",
        "m/d/yy",
        "yyyy-mm-dd h:mm:ss",
        "yyyy-mm-dd hh:mm:ss",
        "m/d/yy h:mm",
        "hh:mm:ss",
        "h:mm:ss",
        "h:mm",
    }:
        value = from_excel(float(raw), epoch)
        if isinstance(value, datetime):
            return (
                value.isoformat(sep=" ")
                if value.hour or value.minute or value.second or "h" in fmt.lower()
                else value.date().isoformat()
            )
        return str(value)
    if fmt in {"", "General", "@"}:
        return raw
    # Never infer scale or units from a fragment of an Excel format.
    spec = re.fullmatch(r"([¥￥$]?)(#,##0|0)(?:\.(0*)(#*))?(%?)", fmt)
    if not spec or len(fmt) > 32:
        return raw + "（原始值，格式见原件）"
    n = Decimal(raw)
    if not n.is_finite() or abs(n.adjusted()) > 100:
        return raw
    optional = len(spec[4] or "")
    places = len(spec[3] or "") + optional
    with localcontext() as ctx:
        ctx.rounding = ROUND_HALF_UP
        number = format(
            n, ("," if "," in spec[2] else "") + f".{places}" + (spec[5] or "f")
        ).removesuffix("%")
    for _ in range(optional):
        number = number.removesuffix("0")
    return spec[1] + number.removesuffix(".") + spec[5]


def _sheets(book: ZipFile) -> Iterator[tuple[str, Iterator[list[str]]]]:
    from openpyxl.styles.numbers import BUILTIN_FORMATS
    from openpyxl.utils.cell import column_index_from_string
    from openpyxl.utils.datetime import MAC_EPOCH, WINDOWS_EPOCH

    shared = (
        [_runs(s) for s in _xml(book, "xl/sharedStrings.xml")]
        if "xl/sharedStrings.xml" in book.namelist()
        else []
    )
    formats = []
    if "xl/styles.xml" in book.namelist():
        styles = _xml(book, "xl/styles.xml")
        codes = dict(BUILTIN_FORMATS)
        codes.update(
            {
                int(x.attrib["numFmtId"]): x.attrib["formatCode"][:256]
                for x in styles.iterfind("{*}numFmts/{*}numFmt")
            }
        )
        formats = [
            codes.get(int(x.get("numFmtId", "0")), "") for x in styles.iterfind("{*}cellXfs/{*}xf")
        ]
    props = _xml(book, "xl/workbook.xml").find("{*}workbookPr")
    epoch = MAC_EPOCH if props is not None and props.get("date1904") in _ON else WINDOWS_EPOCH

    def cell_text(cell: ET.Element) -> str:
        style = int(cell.get("s", "0"))
        fmt = formats[style] if 0 <= style < len(formats) else ""
        if fmt.strip() == ";;;":
            return ""
        raw = cell.findtext("{*}v") or ""
        if cell.find("{*}f") is not None and not raw:
            return "公式未缓存结果，请用原件重算"
        kind = cell.get("t", "n")
        if kind == "inlineStr":
            return _runs(cell)
        if kind == "s":
            idx = int(raw)
            if idx < 0:
                raise ValueError
            return shared[idx]
        if kind == "b":
            return "是" if raw == "1" else "否"
        return _number(raw, fmt, epoch) if kind == "n" else raw

    def rows(root: ET.Element) -> Iterator[list[str]]:
        hidden: set[int] = set()
        for col in root.iterfind("{*}cols/{*}col"):
            if col.get("hidden") in _ON or col.get("width") == "0":
                hidden.update(
                    range(max(1, int(col.attrib["min"])), min(64, int(col.attrib["max"])) + 1)
                )
        truncated = False
        for row in root.iterfind("{*}sheetData/{*}row"):
            if row.get("hidden") in _ON or row.get("ht") == "0":
                continue
            values: list[str] = []
            pos = 0
            for cell in row.iterfind("{*}c"):
                ref = cell.get("r", "").rstrip("0123456789")
                pos = column_index_from_string(ref) if ref else pos + 1
                if pos <= len(values):
                    raise ValueError("单元格顺序无效")
                if pos > 64:
                    truncated = True
                    break
                if pos not in hidden:
                    values.extend([""] * (pos - 1 - len(values)))
                    values.append(cell_text(cell))
                else:
                    values.extend([""] * (pos - len(values)))
            if any(values):
                yield [v for i, v in enumerate(values, 1) if i not in hidden]
        if truncated:
            yield ["仅预览前 64 列，请查看原件"]

    for title, root in _parts(book, "xl", "workbook", "sheet", "worksheets/sheet"):
        yield title, rows(root)


def _collect(groups: Iterator[tuple[str, Iterator[list[str]]]]) -> list[_SECTION]:
    result: list[_SECTION] = []
    left = _LIMIT
    remaining = 1000
    for title, rows in groups:
        if len(result) >= 32:
            break
        items: list[list[str]] = []
        result.append((title[:128], items))
        for row in rows:
            if not any(row):
                continue
            size = sum(map(len, row)) + len(row)
            if remaining == 0 or len(row) > 64:
                break
            if size > left:
                if len(row) == 1 and left > 8:
                    items.append([row[0][: left - 1] + "…"])
                break
            left -= size
            remaining -= 1
            items.append(row)
        else:
            continue
        break
    else:
        return result
    return [*result, ("阅读提示", [["仅预览部分内容，完整信息请查看原件。"]])]


def _visible_runs(node: ET.Element) -> Iterator[ET.Element]:
    for child in node:
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "r":
            yield child
        elif tag not in {"del", "moveFrom", "pPr", "instrText", "delText"}:
            yield from _visible_runs(child)


def _paragraph(node: ET.Element) -> str:
    # Fields, revisions and hidden runs must not leak into a readable copy.
    runs = []
    for run in _visible_runs(node):
        if run.find("{*}rPr/{*}vanish") is not None or run.find("{*}rPr/{*}webHidden") is not None:
            continue
        for item in run:
            tag = item.tag.rsplit("}", 1)[-1]
            if tag == "t":
                runs.append(item.text or "")
            elif tag in {"tab", "br", "cr"}:
                runs.append(" ")
    return "".join(runs).strip()


def _blocks(node: ET.Element) -> Iterator[list[str]]:
    for child in node:
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            yield [_paragraph(child)]
        elif tag == "tbl":
            for row in child.iterfind("{*}tr"):
                yield [
                    " ".join(_paragraph(p) for p in cell.iterfind(".//{*}p"))
                    for cell in row.iterfind("{*}tc")
                ]
        elif tag in {"body", "sdt", "sdtContent", "graphic", "graphicData", "txBody"}:
            yield from _blocks(child)
        elif tag in {"sp", "graphicFrame", "grpSp"}:
            props = child.find("*/{*}cNvPr")
            if props is None or props.get("hidden") not in _ON:
                yield from _blocks(child)


def _word(book: ZipFile) -> Iterator[list[str]]:
    root = _xml(book, "word/document.xml")
    if "word/styles.xml" in book.namelist():
        styles = _xml(book, "word/styles.xml")
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        hidden = {
            s.get(ns + "styleId")
            for s in styles.iterfind("{*}style")
            if s.find(".//{*}vanish") is not None or s.find(".//{*}webHidden") is not None
        }
        hidden.discard(None)
        if hidden:
            for node in root.iter():
                if node.tag in {ns + "p", ns + "r"}:
                    key = node.tag[-1]
                    ref = node.find(ns + key + "Pr/" + ns + key + "Style")
                    if ref is not None and ref.get(ns + "val") in hidden:
                        node.clear()
    return _blocks(root)


def _slides(book: ZipFile) -> Iterator[tuple[str, Iterator[list[str]]]]:
    for title, root in _parts(book, "ppt", "presentation", "sldId", "slides/slide"):
        tree = root.find("{*}cSld/{*}spTree")
        if tree is not None and root.get("show") not in {"0", "false"}:
            yield title, _blocks(tree)


def _pdf(data: bytes) -> Iterator[tuple[str, Iterator[list[str]]]]:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    if not data.startswith(b"%PDF-") or len(data) > 4 * 1024 * 1024:
        raise ValueError
    try:
        doc = PdfReader(BytesIO(data), strict=True)
        if doc.is_encrypted:
            raise ValueError
        for i, page in enumerate(doc.pages, 1):
            if i > 32:
                yield "", iter([])
                return
            text = page.extract_text()
            if len(text) > _LIMIT:
                yield f"第 {i} 页", iter([[text[: _LIMIT + 1]]])
                return
            yield (
                f"第 {i} 页",
                ([line.strip()] for line in text.splitlines())
                if text.strip()
                else iter([["本页未提取到文字，请查看原件。"]]),
            )
    except PyPdfError as exc:
        raise ValueError("无法提取 PDF 原文。") from exc


def office_sections(data: bytes, suffix: str) -> list[_SECTION]:
    """Extract plain text only. Unsupported or malformed inputs fall back to the original."""
    if not data or len(data) > 8 * 1024 * 1024:
        raise ValueError
    try:
        if suffix == ".pdf":
            return _collect(_pdf(data))
        with ZipFile(BytesIO(data)) as book:
            parts = book.infolist()
            if (
                len(parts) > 512
                or len(set(book.namelist())) != len(parts)
                or sum(p.file_size for p in parts) > 16 * 1024 * 1024
            ):
                raise ValueError
            if suffix == ".xlsx":
                return _collect(_sheets(book))
            if suffix == ".docx":
                return _collect(iter([("正文", _word(book))]))
            if suffix == ".pptx":
                return _collect(_slides(book))
    except (
        OSError,
        RuntimeError,
        LookupError,
        ArithmeticError,
        ET.ParseError,
        BadZipFile,
        EOFError,
        zlib.error,
    ) as exc:
        raise ValueError("无法安全提取阅读版。") from exc
    raise ValueError("不支持的预览格式。")
