"""Best-effort checks of user-facing labels and prose. Never edit or echo customer data."""

from __future__ import annotations

import csv
import io
import re
import zlib
from collections.abc import Iterator
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from octop.infra.utils.llm_text import strip_thinking

_HTML = {".html", ".htm", ".xhtml"}
_TEXT = _HTML | {".txt", ".md", ".markdown", ".csv", ".tsv"}
_MIB = 1024 * 1024
_LABEL = re.compile(
    r"\b(?:amount|analysis|appendix|assets|audit|balance|budget|checklist|conclusions?|costs?|credit|currency|"
    r"customers?|date|debit|description|expenses?|findings?|forecast|income|invoice|liabilities|"
    r"introduction|loss|name|notes?|overview|payments?|price|profit|quantity|recommendations?|reports?|results?|"
    r"actions?|approach|benefits?|breakdown|clients?|comments?|completed|contact|dashboard|details?|download|executive|"
    r"guidance|highlights?|impact|important|insights?|instructions?|objectives?|pending|performance|priorities|progress|proposal|revenue|review|risks?|sales|status|summary|tax|total|transactions?)\b|\b(?:action plan|cash flow|due diligence|next steps)\b",
    re.I | re.ASCII,
)
_PROSE = re.compile(
    r"\b(?:the|this|these|that|your|our|we|you|are|was|were|is|should|must|will|has|have|"
    r"for|from|to|with|and|of|as|been|can|cannot|could|do|not|if|please|check|ensure|"
    r"provide|here|let|need|based|hello|thank|prepare|prepared|generated|attached|created|"
    r"ready|successfully|recommended|verify|fix|submit|adjust|upload|update|improve)\b",
    re.I | re.ASCII,
)
_LITERAL = re.compile(
    r"(?:https?://|www\.)[^\s<>\u3400-\u9fff，。！？]+|\x60[^\x60\n]*\x60"
    r"|(?<![a-z0-9_.+-])[\w.+-]{1,128}@[\w.-]{1,255}"
    r"|(?<![a-z0-9_.-])[a-z0-9_./-]{1,256}\.[a-z]{2,12}\b"
    r"|(?<![a-z0-9_-])[a-z0-9]+(?:[-_][a-z0-9]+)+"
    r"|\b(?-i:(?:[A-Z][A-Za-z.&'-]*[ ,]+){1,8})(?:Ltd|LLC|Inc|Corp|GmbH|PLC|LLP)\b",
    re.I | re.ASCII,
)
_SOURCE_COLUMN = re.compile(
    r"原(?:始|文|件)|来稿|引文|客户(?:名(?:称)?|原话|意见|备注)?$|^备注$|公司名称|姓名|"
    r"户名|单位名称|地址|人名|产品名称|型号|标识|编号|单号|备注原文|证据原文"
)
_LATIN_RUN = re.compile(r"[a-zA-ZÀ-ÖØ-öø-ÿ]+(?:[\s,;:'’/&().!?*-]+[a-zA-ZÀ-ÖØ-öø-ÿ]+)*")
_WORD = re.compile(r"[a-zA-ZÀ-ÖØ-öø-ÿ]+")
_NON_LATIN = re.compile(r"[\u0370-\u052f\u0590-\u06ff\u0900-\u097f\uac00-\ud7a3]+")
_KANA = re.compile(r"[\u3041-\u3096\u30a1-\u30fa]")
SOURCE_LABEL = (
    r"(?:(?:[-*+]|\d{1,4}[.)、]|#{1,6})\s+)?(?:\*\*|__)?"
    r"(?:客户(?:原文|原话|提供)|用户(?:原文|原话)|引文|原文|原始(?:数据|凭据|记录|输入|文本))"
    r"(?:\*\*|__)?\s*[:：]"
)
_SOURCE_LINE = re.compile(SOURCE_LABEL)
_CODE_LINE = re.compile(
    r"^(?:[a-z_][a-z_0-9.]*\s*(?:=|\()|(?:def|class|import|from\s+\S+\s+import|const|var|let|function)\s+[\w.]+[ =(;:]|(?:SELECT|INSERT|UPDATE|CREATE)\s+\S.*\s+(?:FROM|INTO|SET|TABLE)\s)",
    re.ASCII,
)
_GAP = r"[ \t\u00a0\u3000]"
_VALUE = (
    r"(?>[+−-]?(?:[0-9]{1,18}(?:,[0-9]{3}){0,6}(?:\.[0-9]{1,12})?|\.[0-9]{1,12})"
    rf"(?:{_GAP}*(?:[%％]|(?:万亿|[千万亿])元?|元)(?:[/／](?:条|月|单|笔|人|年|天|件|次|小时))?)?)"
)
# Consume literals before looking for a connector. Refuse embedded identifiers
# such as A50VS20 and 50VS20, and leave both numbers and their spacing untouched.
_COMPARISON = re.compile(
    _LITERAL.pattern
    # A dot before a digit can be a decimal point. Never consume it as punctuation.
    + rf"|(?<![0-9],)(?<![a-z0-9_./+-])({_VALUE}{_GAP}*)(?<![0-9])vs(?:\.(?![0-9]))?"
    + rf"(?={_GAP}*(?:[\u3400-\u9fff]{{1,12}}{_GAP}*)?{_VALUE}(?![a-z0-9_%％/+-]|\.[a-z0-9]))",
    re.I | re.ASCII,
)


def _comparison_line(line: str) -> str:
    if "vs" not in line.lower():
        return line
    text = line.strip()
    if text.startswith(("=", "{")) or _SOURCE_LINE.match(text) or _CODE_LINE.match(text, 0, 256):
        return line
    return _COMPARISON.sub(lambda m: m[0] if m[1] is None else m[1] + "对比", line)


def _foreign_run(fragment: str, *, header: bool) -> bool:
    words = _WORD.findall(fragment)
    if not words or max(map(len, words)) < 2:
        return False
    if _LABEL.search(fragment) and (header or len(words) >= 2):
        return True
    if len(words) >= 2 and _PROSE.search(fragment):
        return True
    meaningful = [w for w in words if len(w) > 1 and not w.isupper()]
    return (len(meaningful) >= 3 and any(w.islower() for w in meaningful)) or len(meaningful) >= 5


def _foreign(text: str, *, header: bool = False) -> bool:
    text = text.strip()
    if (
        not text
        or text.startswith("=")
        or _SOURCE_LINE.match(text)
        or _CODE_LINE.match(text, 0, 256)
    ):
        return False
    if _comparison_line(text) != text:
        return True
    for offset in range(0, len(text), 4096):
        sample = _LITERAL.sub(" ", text[offset : offset + 4352])
        if any(_foreign_run(m[0], header=header) for m in _LATIN_RUN.finditer(sample)):
            return True
        if len(_KANA.findall(sample)) >= 5:
            return True
        words = _NON_LATIN.findall(sample)
        if len(words) >= 2 and sum(map(len, words)) >= 10:
            return True
    return False


class _VisibleHTML(HTMLParser):
    """Read visible prose and interface labels without loading linked resources."""

    _skip = {"script", "style", "code", "pre", "kbd", "samp", "template", "noscript"}
    _void = {
        "br",
        "hr",
        "img",
        "input",
        "meta",
        "link",
        "source",
        "area",
        "base",
        "col",
        "wbr",
        "embed",
        "track",
        "param",
    }
    _blocks = {
        "html",
        "title",
        "body",
        "div",
        "p",
        "li",
        "dt",
        "dd",
        "tr",
        "td",
        "th",
        "caption",
        "figcaption",
        "section",
        "article",
        "button",
        "label",
        "header",
        "footer",
        "aside",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "br",
        "hr",
        "text",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.hidden = ""
        self.depth = 0
        self.buffer: list[str] = []
        self.issue: str | None = None

    def flush(self) -> None:
        if self.buffer and not self.issue and _foreign("".join(self.buffer), header=True):
            self.issue = f"网页正文第{self.getpos()[0]}行"
        self.buffer.clear()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.hidden:
            if tag == self.hidden:
                self.depth += 1
            return
        if tag in self._blocks:
            self.flush()
        values = dict(attrs)
        style = re.sub(r"\s+", "", values.get("style") or "").lower()
        if (
            tag in self._skip
            or "hidden" in values
            or values.get("aria-hidden") == "true"
            or "display:none" in style
            or "visibility:hidden" in style
        ):
            if tag not in self._void:
                self.hidden, self.depth = tag, 1
            return
        if not self.issue and any(
            _foreign(values.get(key) or "", header=True)
            for key in ("alt", "placeholder", "title", "aria-label")
        ):
            self.issue = f"网页说明第{self.getpos()[0]}行"

    def handle_endtag(self, tag: str) -> None:
        if self.hidden:
            if tag == self.hidden:
                self.depth -= 1
                if not self.depth:
                    self.hidden = ""
        elif tag in self._blocks:
            self.flush()

    def handle_data(self, data: str) -> None:
        if not self.hidden and not self.issue:
            self.buffer.append(data)


def _table_issue(text: str, delimiter: str) -> str | None:
    source: set[int] = set()
    first = True
    try:
        for row in csv.reader(io.StringIO(text), delimiter=delimiter):
            if not any(cell.strip() for cell in row):
                continue
            if first:
                if any(_foreign(cell, header=True) for cell in row):
                    return "表格首行表头"
                source = {i for i, cell in enumerate(row) if _SOURCE_COLUMN.search(cell.strip())}
                first = False
                continue
            for i, value in enumerate(row):
                if i not in source and _foreign(value):
                    return "表格正文"
    except csv.Error:
        return None
    return None


def _prose_lines(text: str) -> Iterator[tuple[str, bool]]:
    fence = ""
    for raw in io.StringIO(text):
        line = raw.strip()
        if line.startswith(("~~~", "```")):
            if not fence:
                fence = line[:3]
            elif line.startswith(fence):
                fence = ""
            yield raw, False
        else:
            yield raw, not fence and not line.startswith(">")


_PLAN_LEAD = re.compile(
    r"\A\s*(?:the user (?:is asking|wants|asked)|let me (?:check|look|see|read|analyze)|"
    r"i (?:should|need to|will) (?:check|look|see|read|analyze)|from (?:the )?memory,? i)\b",
    re.I,
)
_ANSWER_LINE = re.compile(r"(?m)^[ \t#>*0-9.、（(）)【-]*[\u3400-\u9fff]")


def visible_prose(text: str) -> str:
    """Discard private prefixes before translation, without modifying quoted data."""
    if re.search(r"</?think(?:ing)?>", text, re.I):
        text = strip_thinking(text)
    if re.match(r"\s*<(?:analysis|reasoning)>", text, re.I):
        text = re.sub(
            r"\A\s*<(analysis|reasoning)>[\s\S]*?(?:</\1>|\Z)", "", text, flags=re.I
        ).lstrip()
    if _PLAN_LEAD.match(text):
        start = _ANSWER_LINE.search(text)
        return text[start.start() :] if start else ""
    return text


def localize_comparisons(text: str) -> str:
    """Normalize an authored reply locally, without translating customer files or quotes."""
    if "vs" not in text.lower():
        return text
    return "".join(_comparison_line(line) if prose else line for line, prose in _prose_lines(text))


def prose_issue(text: str) -> str | None:
    """Check authored Markdown and chat paragraphs. Return only a location, never content."""
    for n, (line, prose) in enumerate(_prose_lines(text), 1):
        if not prose:
            continue
        line = line.strip()
        # A short chat status is prose. A raw cell can instead be a source-system value.
        if re.fullmatch(
            r"(?:hello|ready|done|confirmed|finished|processing|thanks|welcome|completed|approved|rejected|failed|success|pending|generating|loading|sorry|yes|no)[.?!…]*",
            line.rsplit("：", 1)[-1].strip(),
            re.I,
        ):
            return f"正文第{n}行"
        if _foreign(line, header=line.startswith(("#", "|", "**"))):
            return f"正文第{n}行"
    return None


def text_issue(text: str, suffix: str) -> str | None:
    """Inspect an output document, excluding code, source columns and literal values."""
    suffix = suffix.lower()
    if suffix not in _TEXT or len(text) > 2 * _MIB or "\x00" in text:
        return None
    if suffix in {".csv", ".tsv"}:
        return _table_issue(text, "," if suffix == ".csv" else "\t")
    if suffix in _HTML:
        parser = _VisibleHTML()
        try:
            parser.feed(text)
            parser.close()
            parser.flush()
        except (AssertionError, ValueError):
            return parser.issue
        return parser.issue
    return prose_issue(text)


def _xml(book: ZipFile, name: str) -> ET.Element:
    part = book.getinfo(name)
    if part.file_size > 4 * _MIB or part.compress_type not in {ZIP_STORED, ZIP_DEFLATED}:
        raise ValueError
    raw = book.read(part)
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw or b"\0" in raw:
        raise ValueError
    # Bound traversal of attacker-controlled nesting and node counts as well as ZIP bytes.
    parser = ET.iterparse(io.StringIO(raw.decode("utf-8-sig")), events=("start", "end"))
    depth = 0
    root: ET.Element | None = None
    for count, (event, node) in enumerate(parser, 1):
        if root is None:
            root = node
        depth += 1 if event == "start" else -1
        if depth > 128 or count > 500_000:
            raise ValueError
    if root is None:
        raise ValueError
    return root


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
    checked: set[tuple[int, bool]] = set()
    for index, sheet in enumerate(_xml(book, "xl/workbook.xml").iterfind(".//{*}sheet"), 1):
        if sheet.get("state", "visible") != "visible":
            continue
        if _foreign(sheet.get("name", ""), header=True):
            return f"第{index}张工作表名称"
        ref = next((v for k, v in sheet.attrib.items() if k.endswith("}id")), None)
        name = targets.get(ref, f"worksheets/sheet{index}.xml")
        if not re.fullmatch(r"(?:/xl/)?worksheets/sheet\d+\.xml", name):
            continue
        key = name.lstrip("/") if name.startswith("/") else "xl/" + name
        if key in seen:
            continue
        seen.add(key)
        root = _xml(book, key)
        source: set[str] = set()
        first = True
        for n, row in enumerate(root.iterfind(".//{*}row"), 1):
            if row.get("hidden") in {"1", "true"}:
                continue
            for col, cell in enumerate(row.iterfind("{*}c"), 1):
                if cell.find("{*}f") is not None:
                    continue
                value = cell.findtext("{*}v", "") or ""
                column = cell.get("r", "").rstrip("0123456789") or str(col)
                if not first and column in source:
                    continue
                if cell.get("t") == "s":
                    pos = int(value)
                    if not 0 <= pos < len(shared):
                        continue
                    value = shared[pos]
                    if first and _SOURCE_COLUMN.search(value[:256].strip()):
                        source.add(column)
                    # Repeated references must not multiply the scan cost of a long string.
                    if (pos, first) in checked:
                        continue
                    checked.add((pos, first))
                elif cell.get("t") == "inlineStr":
                    value = _runs(cell)
                elif cell.get("t") != "str":
                    continue
                if first and cell.get("t") != "s" and _SOURCE_COLUMN.search(value.strip()):
                    source.add(column)
                if _foreign(value, header=first):
                    return f"第{index}张工作表第{n}行"
            first = False
    return None


def _office_issue(book: ZipFile, suffix: str) -> str | None:
    parts = book.infolist()
    if (
        len(parts) > 512
        or len({p.filename for p in parts}) != len(parts)
        or sum(p.file_size for p in parts) > 16 * _MIB
    ):
        return None
    if suffix == ".xlsx" and (issue := _workbook_issue(book)):
        return issue
    for part in parts:
        name = part.filename
        if suffix == ".docx" and re.fullmatch(
            r"word/(?:document|header\d+|footer\d+|footnotes|endnotes)\.xml", name
        ):
            section = "页眉" if "header" in name else "页脚" if "footer" in name else "正文"
        elif suffix == ".pptx" and (
            match := re.fullmatch(r"ppt/slides/slide([0-9]{1,4})\.xml", name)
        ):
            section = f"幻灯片第{match[1]}页"
        elif suffix == ".pptx" and re.fullmatch(r"ppt/notesSlides/notesSlide\d+\.xml", name):
            section = "演讲者备注"
        elif re.fullmatch(r"(?:word|ppt|xl)/charts/chart\d+\.xml", name):
            section = "图表"
        elif re.fullmatch(
            r"(?:word|ppt|xl)/(?:comments/|threadedComments/)?(?:comments?|threadedComment)\d*\.xml",
            name,
        ):
            section = "批注"
        elif suffix == ".xlsx" and re.fullmatch(r"xl/drawings/drawing\d+\.xml", name):
            section = "文本框"
        else:
            continue
        root = _xml(book, name)
        if section == "图表":
            # Read series/title labels, never the underlying cached customer categories.
            for tx in root.iterfind(".//{*}tx"):
                if any(_foreign(v.text or "", header=True) for v in tx.iterfind(".//{*}v")):
                    return section
        if section == "批注":
            for entry in root.iterfind(".//{*}text"):
                if _foreign("".join(entry.itertext()), header=True):
                    return section
        if root.get("show") in {"0", "false"}:
            continue
        for n, p in enumerate(root.iterfind(".//{*}p"), 1):
            if p.find(".//{*}vanish") is None and _foreign(_runs(p), header=True):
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
    except (
        OSError,
        ValueError,
        LookupError,
        RuntimeError,
        BadZipFile,
        ET.ParseError,
        zlib.error,
        EOFError,
    ):
        return None
    return None
