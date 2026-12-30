"""Version-bound DOCX positions in the main story, including physical table cells."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

from lxml import etree

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
PART = "word/document.xml"
_LIMIT = 20 * 1024 * 1024
_SKIPPED = {W + name for name in ("del", "moveFrom", "drawing", "pict", "object", "txbxContent")}
_CONTAINERS = {W + name for name in ("body", "tbl", "tr", "tc")}
_SPECIAL = {W + "tab": "\t", W + "br": "\n", W + "cr": "\n", W + "noBreakHyphen": "\u2011"}


@dataclass(frozen=True)
class Anchor:
    version: str
    path: str
    start: int
    end: int
    quote: str
    before: str
    after: str


@dataclass(frozen=True)
class Paragraph:
    path: str
    start: int
    text: str


@dataclass(frozen=True)
class DocumentIndex:
    version: str
    text: str
    paragraphs: tuple[Paragraph, ...]

    def paragraph_at(self, start: int) -> int:
        return bisect_right(self.paragraphs, start, key=lambda p: p.start) - 1

    def anchor(self, start: int, end: int) -> Anchor:
        """Bind an exact, nonempty range. Offsets count Python characters, not UTF-16 units."""
        if not 0 <= start < end <= len(self.text):
            raise ValueError("invalid_range")
        paragraph = self.paragraphs[self.paragraph_at(start)]
        return Anchor(
            self.version,
            paragraph.path,
            start,
            end,
            self.text[start:end],
            self.text[max(0, start - 24) : start],
            self.text[end : end + 24],
        )


@dataclass(frozen=True)
class Run:
    node: etree._Element
    start: int
    text: str
    blocked: str | None

    @property
    def end(self) -> int:
        return self.start + len(self.text)


def _table_change(paragraph: etree._Element) -> str | None:
    # Row and cell revision marks are in sibling properties, not wrappers around the text.
    inserted = False
    for parent in paragraph.iterancestors():
        if parent.tag == W + "tr":
            props, add, remove = parent.find(W + "trPr"), "ins", "del"
        elif parent.tag == W + "tc":
            props, add, remove = parent.find(W + "tcPr"), "cellIns", "cellDel"
        else:
            continue
        if props is not None:
            if props.find(W + remove) is not None:
                return "deleted"
            inserted |= props.find(W + add) is not None
    return "inserted" if inserted else None


def paragraph_runs(paragraph: etree._Element, depth: int) -> tuple[list[Run], int]:
    """Read Word's final view. A complex field can continue across paragraph boundaries."""
    runs = []
    position = 0
    inserted = _table_change(paragraph) == "inserted"
    for node in paragraph.iter(W + "r"):
        ancestors = list(node.iterancestors())
        if any(a.tag in _SKIPPED for a in ancestors):
            continue
        parts: list[str] = []
        field = depth > 0
        for child in node:
            if child.tag == W + "fldChar":
                field = True
                kind = child.get(W + "fldCharType")
                if kind == "begin":
                    depth += 1
                elif kind == "end":
                    depth = max(0, depth - 1)
            elif child.tag == W + "t":
                parts.append(child.text or "")
            elif child.tag in _SPECIAL:
                parts.append(_SPECIAL[child.tag])
        text = "".join(parts)
        hidden = node.find(f"{W}rPr/{W}vanish")
        if not text or (hidden is not None and hidden.get(W + "val") not in {"0", "false", "off"}):
            continue
        blocked = None
        if field or any(a.tag == W + "fldSimple" for a in ancestors):
            blocked = "field"
        elif (
            inserted
            or any(a.tag in {W + "ins", W + "moveTo"} for a in ancestors)
            or node.find(f"{W}rPr/{W}rPrChange") is not None
        ):
            blocked = "existing_revision"
        elif (
            node.getparent() is not paragraph
            or any(a.tag not in _CONTAINERS for a in ancestors[1:-1])
            or any(c.tag not in {W + "t", W + "rPr"} for c in node)
        ):
            blocked = "unsupported_structure"
        runs.append(Run(node, position, text, blocked))
        position += len(text)
    return runs, depth


@dataclass
class Source:
    root: etree._Element
    index: DocumentIndex
    nodes: list[etree._Element]
    field_depths: list[int]


def read_source(data: bytes) -> Source:
    if len(data) > _LIMIT:
        raise ValueError("file_too_large")
    with ZipFile(BytesIO(data)) as package:
        entries = package.infolist()
        names = set(package.namelist())
        if PART not in names or "[Content_Types].xml" not in names or len(entries) != len(names):
            raise ValueError("invalid_package")
        if (
            sum(item.file_size for item in entries) > 10 * _LIMIT
            or package.getinfo(PART).file_size > 2 * _LIMIT
        ):
            raise ValueError("expanded_document_too_large")
        xml = package.read(PART)
    root = etree.fromstring(xml, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    tree = root.getroottree()
    body = root.find(W + "body")
    if root.tag != W + "document" or body is None or tree.docinfo.doctype:
        raise ValueError("invalid_document")

    nodes = []
    depths = []
    paragraphs = []
    offset = depth = 0
    for node in body.iter(W + "p"):
        if any(a.tag in _SKIPPED or a.tag == W + "p" for a in node.iterancestors()):
            continue
        if _table_change(node) == "deleted":
            continue
        depths.append(depth)
        runs, depth = paragraph_runs(node, depth)
        text = "".join(run.text for run in runs)
        nodes.append(node)
        paragraphs.append(Paragraph(tree.getpath(node), offset, text))
        offset += len(text) + 1
    index = DocumentIndex(
        sha256(data).hexdigest(), "\n".join(p.text for p in paragraphs), tuple(paragraphs)
    )
    return Source(root, index, nodes, depths)


def index_docx(data: bytes) -> DocumentIndex:
    """Index only the main document. Headers, footers and drawing text stay untouched."""
    return read_source(data).index
