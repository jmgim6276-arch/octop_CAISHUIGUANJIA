"""Typeset one approved expert response as a Word original and a static reading copy."""

from __future__ import annotations

import re
from html import escape
from io import BytesIO
from typing import Any

from docx import Document
from docx.document import Document as WordDocument
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from markdown_it import MarkdownIt
from markdown_it.rules_block.table import escapedSplit
from markdown_it.rules_inline import StateInline
from markdown_it.tree import SyntaxTreeNode as Node

from octop.infra.agents.threads.reading import READING_POLICY

_INK = "282628"
_RED = "AB302A"
_MUTED = "635E5D"
_NUMBER = re.compile(r"^[¥￥$€]?[-+−(（]?\d[\d,.]*(?:%|％|元|万元|万|户|人|笔|天|小时)?[）)]?$")
_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#f6f5f2;color:#282628;font:16px/1.85 "Microsoft YaHei","PingFang SC",
sans-serif;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
main{max-width:910px;margin:30px auto;padding:42px 66px 64px;background:white;border-top:3px solid #ab302a}
header{font-weight:700;font-size:15px;margin-bottom:28px}
header span{color:#ab302a;margin-right:16px}
h1,h2,h3,h4,h5,h6{line-height:1.5;margin:1.45em 0 .55em;text-wrap:pretty}
h1{font-size:clamp(25px,3.8vw,36px);margin:0 0 20px;letter-spacing:-.02em}
h2{font-size:22px;border-top:1px solid #e8e3df;padding-top:20px}
h3{font-size:19px}h4,h5,h6{font-size:17px}
p{margin:.6em 0}.lead{font-size:18px;color:#ab302a;font-weight:600}
li::marker,strong{color:#ab302a;font-weight:bold}
ul,ol{padding-left:1.65em}li{margin:.45em 0}li p{margin:.2em 0}li ul,li ol{margin:.35em 0}
blockquote{background:#fcf3f0;padding:10px 21px;margin:1em 0;border-left:3px solid #ab302a}
hr{margin:24px 0;border:0;border-top:1px solid #e8e3df}
pre,code{font: .95em/1.7 Consolas,"Microsoft YaHei",monospace;white-space:pre-wrap;background:#f6f5f2}
pre{padding:14px}code{padding:2px 4px}
.scroll{overflow-x:auto;margin:18px 0 24px}
table{border-collapse:collapse;width:100%;font-size:15px;text-align:left;line-height:1.65}
td,th{min-width:6em;padding:11px 13px;border-bottom:1px solid #e8e3df;vertical-align:top}
th{color:white;background:#403b3a}th strong{color:inherit}tbody tr:nth-child(even){background:#f7f5f3}
.num{text-align:right;white-space:nowrap}
@media screen and (max-width:700px){
 main{margin:0;padding:24px 18px 40px}body{font-size:15px}.lead{font-size:16px}
 h2{font-size:19px}h3{font-size:17px}td,th{font-size:14px;padding:9px}
 blockquote{padding:7px 14px}
}
@media print{
 @page{size:A4;margin:18mm}body,main{background:white;margin:0;padding:0;border:0;font-size:11pt}
 main{line-height:1.65}header{margin-bottom:12pt}h1{font-size:21pt;margin:0 0 9pt}
 p{margin:5pt 0;orphans:2;widows:2}.lead,h2{font-size:13pt}h2{padding-top:9pt;margin:13pt 0 6pt}
 h3,h4,h5,h6{font-size:12pt}.scroll{margin:8pt 0}
 p:has(+.scroll),h2+p:has(>strong:first-child){break-after:avoid}table:not(:has(tr:nth-child(7))){break-inside:avoid}

 h1,h2,h3,h4,h5,h6,header{break-after:avoid}tr,blockquote{break-inside:avoid}
 .scroll{overflow:visible}table{table-layout:fixed}
 th,td,.num{min-width:0;white-space:normal;padding:4pt;font-size:9pt;color:#282628;background:white;border:1px solid #ddd}
}
"""


_CELL_BREAK = re.compile(r"<br[ \t]*/?>", re.IGNORECASE)


def _cell_break(state: StateInline, silent: bool) -> bool:
    # Only a bare line break in a table cell. Markdown escapes, code spans,
    # and entity references still go through the regular inline rules.
    if state.src[state.pos] != "<" or not state.env.get("in_cell"):
        return False
    match = _CELL_BREAK.match(state.src, state.pos, state.posMax)
    if not match:
        return False
    if not silent:
        state.push("hardbreak", "br", 0)
    state.pos = match.end()
    return True


def _parse(title: str, text: str) -> list[Node]:
    if not title.strip() or not text.strip() or _INVALID.search(title) or _INVALID.search(text):
        raise ValueError("Invalid expert document text")
    if len(title) > 240 or len(text) > 100_000 or text.count("\n") > 5000:
        raise ValueError("Expert document too large")
    # Keep URLs and images as literal text. Neither format should load a resource,
    # create an external relationship, or interpret untrusted markup as HTML.
    parser = MarkdownIt("commonmark", {"html": False, "maxNesting": 40})
    parser.enable(["table", "strikethrough"]).disable(["link", "image", "autolink", "reference"])
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    tokens = parser.parse(text)
    parser.inline.ruler.before("escape", "cell_break", _cell_break)
    # CommonMark leaves both markers literal when a bold sentence ends in
    # punctuation directly before Chinese prose. Do not rewrite code or quotes.
    for idx, token in enumerate(tokens):
        if token.type != "inline":
            continue
        in_cell = idx > 0 and tokens[idx - 1].type in {"td_open", "th_open"}
        spaced = token.content
        if token.content.startswith("**"):
            spaced = re.sub(
                r"^(\*\*[^*\x60\n]{1,300}[。！？；：]\*\*)(?=[一-鿿])",
                r"\1 ",
                token.content,
            )
        if spaced != token.content or (in_cell and _CELL_BREAK.search(spaced)):
            token.children = parser.parseInline(spaced, {"in_cell": in_cell})[0].children
    tree = Node(tokens)
    cells = 0
    for count, node in enumerate(tree.walk(include_self=False)):
        if count >= 18000 or node.level >= 36:
            raise ValueError("Expert document too complex")
        if node.type == "tr":
            cells += len(node.children)
            if len(node.children) > 12 or cells > 1500:
                raise ValueError("Expert document table too large")
            # Markdown-it discards surplus values on ragged rows. Never silently
            # lose a field (for example a trailing amount) in an expert report.
            if node.map and node[0].type == "td":
                raw = re.sub(r"^(?:>\s*)+", "", lines[node.map[0]].strip())
                values = escapedSplit(raw)
                if len(values) - (values[0] == "") - (values[-1] == "") > len(node.children):
                    raise ValueError("Extra table fields")
    blocks = tree.children
    if blocks and blocks[0].type in {"heading", "paragraph"}:
        first = _plain(blocks[0])
        if "".join(first.split()) == "".join(title.split()):
            blocks = blocks[1:]
    if not blocks or not any(_plain(block).strip() for block in blocks):
        raise ValueError("Empty expert document body")
    return blocks


def _plain(node: Node) -> str:
    return "".join(n.content for n in node.walk() if not n.children)


def _element(tag: str, **attrs: str) -> Any:
    element = OxmlElement("w:" + tag)
    for key, value in attrs.items():
        element.set(qn("w:" + key), value)
    return element


def _run(p: Paragraph, text: str, size: float, color: str, bold: bool = False) -> Run:
    run = p.add_run(text)
    run.font.name = "Microsoft YaHei"
    run._r.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "微软雅黑")
    run.font.size = Pt(size)
    run.font.color.rgb = RGBColor.from_string(color)
    run.bold = bold
    run.italic = False
    return run


def _document(title: str) -> WordDocument:
    doc = Document()
    doc.core_properties.author = "凯旋创智"
    doc.core_properties.title = title
    doc.core_properties.comments = ""
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)
    sec.top_margin, sec.bottom_margin = Mm(23), Mm(22)
    sec.left_margin = sec.right_margin = Mm(20)
    sec.header_distance = sec.footer_distance = Mm(11)
    header = sec.header.paragraphs[0]
    _run(header, "凯旋创智", 10, _RED, True)
    _run(header, "    财税管家", 10, _INK, True)
    footer = sec.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    for field in ("PAGE", "NUMPAGES"):
        run = _run(footer, "", 9, _MUTED)
        run._r.append(_element("fldChar", fldCharType="begin"))
        instr = _element("instrText")
        instr.text = field
        run._r.append(instr)
        run._r.append(_element("fldChar", fldCharType="end"))
        if field == "PAGE":
            _run(footer, " / ", 9, _MUTED)
    for border in doc.styles["Title"].element.xpath("./w:pPr/w:pBdr"):
        border.getparent().remove(border)
    p = doc.add_paragraph(style="Title")
    p.paragraph_format.keep_with_next = True
    p.paragraph_format.space_after = Pt(10)
    p.paragraph_format.line_spacing = Pt(31)
    _run(p, title, 21, _INK, True)
    return doc


def _inline(
    node: Node, p: Paragraph, size: float, color: str, bold: bool, marks: tuple[str, ...] = ()
) -> str:
    parts = []
    for child in node.children:
        kind = child.type
        if kind in {"strong", "em", "s"}:
            body = _inline(child, p, size, color, bold, (*marks, kind))
            parts.append(f"<{kind}>{body}</{kind}>")
        elif kind in {"softbreak", "hardbreak"}:
            p.add_run().add_break()
            parts.append("<br>")
        elif kind in {"text", "code_inline"}:
            if not child.content:
                continue
            emphasis = "strong" in marks
            accent = _RED if emphasis and color != "FFFFFF" else color
            run = _run(p, child.content, size, accent, bold or emphasis)
            run.italic = "em" in marks
            run.font.strike = "s" in marks
            payload = escape(child.content)
            if kind == "code_inline":
                run.font.name = "Consolas"
                payload = f"<code>{payload}</code>"
            parts.append(payload)
        else:
            raise ValueError("Unsupported expert document inline")
    return "".join(parts)


def _table(doc: WordDocument, node: Node, *, short_tail: bool) -> str:
    rows = [row for section in node.children for row in section.children]
    table = doc.add_table(rows=len(rows), cols=len(rows[0].children))
    table.autofit = False
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    # Keep enough space for Chinese text in mixed short-label and amount columns.
    dense = len(rows[0].children) >= 6
    # Tighten only the padding on many-row tables. Keep type and line heights intact.
    vertical = "45" if len(rows) >= 9 else "85"
    margins = _element("tblCellMar")
    for side in ("top", "bottom", "left", "right"):
        margins.append(
            _element(
                side,
                w=vertical if side in {"top", "bottom"} else ("95" if dense else "125"),
                type="dxa",
            )
        )
    table._tbl.tblPr.append(margins)
    values = [[_plain(cell) for cell in row.children] for row in rows]
    weights = []
    numeric = []
    for column in zip(*values, strict=True):
        active = [v for v in column[1:] if v.strip() and v.strip() not in {"—", "-"}]
        is_number = bool(active) and all(_NUMBER.fullmatch(v.replace(" ", "")) for v in active)
        numeric.append(is_number)
        width = max(len(text) for text in column)
        weights.append(max(4 if dense else 6, min(width, 18 if is_number else 30)) ** 0.65)
    # Proportional columns with a floor to keep narrow labels usable.
    widths = [Mm(170 * (0.45 / len(weights) + 0.55 * w / sum(weights))) for w in weights]
    for col, width in zip(table.columns, widths, strict=True):
        col.width = width
    result = ['<div class="scroll" tabindex="0" role="region" aria-label="数据表"><table><thead>']
    for i, (tr, row) in enumerate(zip(rows, table.rows, strict=True)):
        fmt = row._tr.get_or_add_trPr()
        if i == 0:
            fmt.append(_element("tblHeader"))
        if max(map(len, values[i])) <= 120:
            fmt.append(_element("cantSplit"))
        tag = "th" if i == 0 else "td"
        bg = "403B3A" if i == 0 else ("F5F3F1" if i % 2 == 0 else "FBFAF9")
        result.append("<tr>")
        for j, (src, cell) in enumerate(zip(tr.children, row.cells, strict=True)):
            cell.width = widths[j]
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            cell._tc.get_or_add_tcPr().append(_element("shd", fill=bg))
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = Pt(16)
            # Bind only the last two compact rows to a short closing note.
            p.paragraph_format.keep_with_next = i == 0 or (
                max(map(len, values[i])) < 60
                and (
                    i + 1 < len(rows) <= 6 or (short_tail and len(rows) > 6 and i >= len(rows) - 2)
                )
            )
            align = ""
            if numeric[j]:
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                align = ' class="num"'
            data = _inline(
                src[0], p, 10 if len(weights) <= 6 else 9, "FFFFFF" if not i else _INK, not i
            )
            result.append(f"<{tag}{align}>{data}</{tag}>")
        result.append("</tr>")
        if not i:
            result.append("</thead><tbody>")
    result.append("</tbody></table></div>")
    return "".join(result)


def _numbering(doc: WordDocument, start: int) -> int:
    # Restart each independent ordered list, including a nested one.
    root = doc.part.numbering_part.element
    ref = doc.styles["List Number"].element.xpath("./w:pPr/w:numPr/w:numId")[0].val
    abstract = root.num_having_numId(ref).abstractNumId.val
    entry = root.add_num(abstract)
    entry.add_lvlOverride(ilvl=0).add_startOverride(start)
    return int(entry.numId)


def _blocks(
    doc: WordDocument,
    nodes: list[Node],
    *,
    depth: int = 0,
    marker: int | None = None,
    quote: bool = False,
    top: bool = False,
    keep_next: bool = False,
) -> str:
    parts = []
    for index, node in enumerate(nodes):
        kind = node.type
        short_tail = (
            top
            and len(nodes) - index in {2, 3}
            and nodes[-1].type == "paragraph"
            and (index == len(nodes) - 2 or nodes[-2].type == "heading")
            and len(_plain(nodes[-1])) <= 120
        )
        if kind in {"bullet_list", "ordered_list"}:
            ordered = kind == "ordered_list"
            start = int(node.attrs.get("start", 1))
            num = _numbering(doc, start) if ordered else 0
            parts.append(f'<ol start="{start}">' if ordered else "<ul>")
            # Keep a short closing pair together without chaining a whole list across pages.
            items = node.children
            for position, item in enumerate(items):
                pair = position == len(items) - 2 and all(
                    len(entry.children) == 1
                    and entry.children[0].type == "paragraph"
                    and len(_plain(entry)) <= 100
                    for entry in items[-2:]
                )
                closes = (
                    short_tail
                    and position == len(items) - 1
                    and len(item.children) == 1
                    and item.children[0].type == "paragraph"
                    and len(_plain(item)) <= 120
                )
                inner = _blocks(
                    doc,
                    item.children,
                    depth=depth + 1,
                    marker=num,
                    quote=quote,
                    keep_next=pair or closes,
                )
                parts.append(f"<li>{inner}</li>")
            parts.append("</ol>" if ordered else "</ul>")
        elif kind == "blockquote":
            inner = _blocks(doc, node.children, depth=depth, quote=True)
            parts.append(f"<blockquote>{inner}</blockquote>")
        elif kind == "table":
            parts.append(_table(doc, node, short_tail=short_tail))
        elif kind == "hr":
            p = doc.add_paragraph()
            p.paragraph_format.keep_with_next = True
            p.paragraph_format.line_spacing = Pt(5)
            p.paragraph_format.space_after = Pt(4)
            borders = _element("pBdr")
            borders.append(_element("bottom", val="single", sz="5", space="1", color="DED8D4"))
            p._p.get_or_add_pPr().append(borders)
            parts.append("<hr>")
        elif kind in {"fence", "code_block"}:
            p = doc.add_paragraph()
            p._p.get_or_add_pPr().append(_element("shd", fill="F6F5F2"))
            _run(p, node.content, 10, _INK).font.name = "Consolas"
            parts.append(f"<pre>{escape(node.content)}</pre>")
        elif kind in {"paragraph", "heading"}:
            level = max(1, int(node.tag[1]) - 1) if kind == "heading" else 0
            if (
                top
                and kind == "paragraph"
                and index
                and re.fullmatch(
                    r"\*\*(?:[一二三四五六七八九十]+、)?[^*。！？：:\r\n]{2,18}\*\*",
                    node[0].content.strip(),
                )
            ):
                # Real replies often mark a section label with bold only.
                level = 1
            style = f"Heading {level}" if level else "Normal"
            tag = f"h{level + 1}" if level else "p"
            lead = top and index == 0 and not level and len(_plain(node)) <= 150
            p = doc.add_paragraph(style=style)
            fmt = p.paragraph_format
            fmt.widow_control = True
            if keep_next:
                fmt.keep_with_next = True
            fmt.line_spacing = Pt(23 if level else 20 if lead else 19)
            fmt.space_before = Pt(12 if level else 2)
            fmt.space_after = Pt(5 if depth or level else 7)
            if not level and top:
                text = _plain(node)
                # A short introduction belongs with the table it describes.
                if len(text) < 120 and index + 1 < len(nodes) and nodes[index + 1].type == "table":
                    fmt.keep_with_next = True
                # Keep short, bold prompts aligned with their wrapped answers.
                label, sep, rest = text.partition("　")
                if (
                    sep
                    and 1 <= len(label) <= 5
                    and rest
                    and not lead
                    and node[0].content.startswith("**" + label + "**　")
                    and "\n" not in node[0].content
                ):
                    indent = Pt((len(label) + 1) * 11.5)
                    fmt.left_indent = indent
                    fmt.first_line_indent = Pt(-(len(label) + 1) * 11.5)
                    if text.endswith(("？", "?")):
                        fmt.keep_with_next = True
            if depth:
                fmt.left_indent = Mm(8 * depth)
            if marker is not None and index == 0:
                if not marker:
                    p.style = "List Bullet"
                else:
                    props = p._p.get_or_add_pPr().get_or_add_numPr()
                    props.get_or_add_ilvl().val = 0
                    props.get_or_add_numId().val = marker
                fmt.first_line_indent = Mm(-7)
            if quote:
                fmt.left_indent = Mm(8 * depth + 5)
                p._p.get_or_add_pPr().append(_element("shd", fill="FCF3F0"))
            size = 14 if level == 1 else 12.5 if level or lead else 11.5
            body = _inline(node[0], p, size, _RED if lead else _INK, bool(level or lead))
            attr = ' class="lead"' if lead else ""
            parts.append(f"<{tag}{attr}>{body}</{tag}>")
        else:
            raise ValueError("Unsupported expert document block")
    return "".join(parts)


def render_expert_document(title: str, text: str) -> tuple[bytes, bytes]:
    """Return DOCX and offline HTML from one approved text. No external I/O."""
    title = title.strip()
    blocks = _parse(title, text)
    doc = _document(title)
    body = _blocks(doc, blocks, top=True)
    result = BytesIO()
    doc.save(result)
    heading = escape(title)
    html = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="kxcz-reading" content="1">
<meta http-equiv="Content-Security-Policy" content="{READING_POLICY}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{heading} · 财税管家</title>
<style>{_STYLE}</style></head><body><main>
<header><span>凯旋创智</span>财税管家</header>
<h1>{heading}</h1>{body}
</main></body></html>"""
    return result.getvalue(), html.encode()
