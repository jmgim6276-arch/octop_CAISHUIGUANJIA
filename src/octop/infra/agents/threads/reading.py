"""A portable, network-free reading copy of an immutable business output."""

from __future__ import annotations

import base64
import csv
import io
import logging
import re
from collections.abc import Callable
from html import escape
from itertools import groupby
from pathlib import Path

from octop.infra.agents.threads.reading_office import office_sections

READING_POLICY = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'"


_STYLE = """
*{box-sizing:border-box}
:root{color-scheme:light;--ink:#173144;--accent:#08695e;--muted:#516779;--line:#cedddf}
body{margin:0;color:var(--ink);background:#edf2f3;font:16px/1.85 "Microsoft YaHei","PingFang SC",sans-serif;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
main{max-width:1056px;min-height:100vh;margin:auto;padding:clamp(24px,5vw,68px);background:white}
header{margin-bottom:32px;padding-bottom:20px;border-bottom:1px solid var(--line)}
h1,h2,h3,h4{line-height:1.44;text-wrap:balance}
h1{font-size:clamp(26px,4vw,36px);letter-spacing:-.02em;margin:0}
h2{color:var(--accent);font-size:22px;margin:1.8em 0 .6em}
h3{font-size:18px;margin:1.65em 0 .55em}
header p,footer{font-size:14px;color:var(--muted);line-height:1.65}
header p{margin:.6em 0 0}
footer{margin-top:44px;padding-top:17px;border-top:1px solid var(--line)}
p,li{max-width:42em}p{margin:.8em 0}
ul,ol{padding-left:1.6em}li{margin:.42em 0}li::marker,strong{color:var(--accent)}
blockquote{margin:1.25em 0;padding:12px 22px;background:#edf7f5}
hr{border:0;border-top:1px solid var(--line);margin:2em 0}
pre,code{font: .95em/1.75 Consolas,"Microsoft YaHei",monospace;white-space:pre-wrap;overflow-wrap:anywhere}
pre{padding:20px;background:#f4f7f8}
.scroll{overflow-x:auto;margin:1em 0 1.8em;scrollbar-color:#8aa8aa #ecf2f2}
.scroll:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
table{width:100%;border-collapse:collapse;text-align:left;line-height:1.65;font-size:15px}
td,th{min-width:6em;max-width:32em;padding:12px 16px;border-bottom:1px solid var(--line);vertical-align:top;white-space:pre-wrap;word-break:normal}
th{font-weight:600;color:#fff;background:#204958;text-align:left}
tbody tr:nth-child(even){background:#f2f7f7}
tbody tr:hover{background:#e7f5ef}
td.num{white-space:nowrap;text-align:right}
img{max-width:100%;height:auto}
::selection{background:#b6e5dc;color:#16333a}
@media(max-width:600px){main{padding:24px 18px}body{font-size:15px}header{margin-bottom:22px}td,th{font-size:14px;padding:10px}h2{font-size:19px}pre{padding:12px}}
@media screen and (max-width:680px){
 .records,.records tbody,.records tr{display:block}
 .records thead{position:absolute;clip-path:inset(100%);width:1px;height:1px;overflow:hidden}
 .records td,.records td.num{display:grid;grid-template-columns:7.5em 1fr;gap:10px;max-width:none;min-width:0;padding:8px 10px;white-space:pre-wrap;text-align:left}
 .records td:before{content:attr(data-field);color:var(--muted)}
 .records td:first-child,.records td:first-child:before{color:white;background:#204958;font-weight:600}
 .records tr+tr{margin-top:20px}
}
@media print{@page{margin:14mm}body,main{background:white;color:#111;font-size:11pt;min-height:0;padding:0}h1,h2,h3{break-after:avoid}tr,img{break-inside:avoid}.scroll{overflow:visible}th,td,td.num{min-width:0;max-width:none;white-space:normal;color:#111;background:white;padding:4pt;font-size:9pt;border:1px solid #bbb}table{table-layout:fixed}}
"""
_MAX_BYTES = 8 * 1024 * 1024
_TRUNCATED = "此处只显示部分内容，完整数据请查看原件。"


def _table(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    headings = rows[0]
    stack = (
        4 <= len(headings) <= 24
        and len(set(headings)) == len(headings)
        and all(0 < len(label.strip()) <= 32 and len(label) <= 32 for label in headings)
        and all(len(row) == len(headings) for row in rows[1:])
        and len(rows) > 1
    )
    parts = [
        '<div class="scroll" tabindex="0" role="region" aria-label="数据表">',
        '<table class="records">' if stack else "<table>",
    ]
    for index, row in enumerate(rows):
        tag = "td" if index else "th"
        if not index:
            parts.append("<thead>")
        elif index == 1:
            parts.append("<tbody>")
        parts.append("<tr>")
        for col, value in enumerate(row):
            label = f' data-field="{escape(headings[col])}"' if stack and index else ""
            align = (
                ' class="num"' if index and re.fullmatch(r"[-+￥¥−]?\d[\d,.]*[%元]?", value) else ""
            )
            parts.append(f"<{tag}{label}{align}>{escape(value)}</{tag}>")
        parts.append("</tr>")
        if not index:
            parts.append("</thead>")
    if len(rows) > 1:
        parts.append("</tbody>")
    return "".join(parts) + "</table></div>"


def _sheet(text: str) -> str:
    rows: list[list[str]] = []
    left = 20000
    for row in csv.reader(io.StringIO(text, newline="")):
        if not row:
            continue
        left -= len(row)
        if len(rows) >= 1001 or left < 0:
            return "<p>" + _TRUNCATED + "</p>" + _table(rows)
        rows.append(row)
    return _table(rows)


def _office(data: bytes, suffix: str) -> str:
    parts = []
    for title, rows in office_sections(data, suffix):
        if title:
            parts.append(f"<h2>{escape(title)}</h2>")
        for tabular, group in groupby(rows, key=lambda r: suffix == ".xlsx" or len(r) > 1):
            if tabular:
                parts.append(_table(list(group)))
            else:
                parts.extend(f"<p>{escape(row[0])}</p>" for row in group if row)
    if not parts:
        return ""
    note = (
        "公式显示文件保存时的结果。特殊格式可能显示原始数值，请对照原件核实单位和计算。"
        if suffix == ".xlsx"
        else "本页提取文字和表格，图片及完整排版请查看原件。"
    )
    if suffix == ".pdf":
        note = "本页仅提取 PDF 文字层，可能包含不可见文字或错列。请在原件中核对数字与版面，勿直接转发此页。"
    return f"<p>{note}</p>" + "".join(parts)


def _image(data: bytes) -> str:
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data), formats=["JPEG", "PNG"]) as image:
        if image.width * image.height > 20_000_000:
            raise ValueError("image dimensions exceed preview budget")
        image.thumbnail((1920, 1920))
        preview = ImageOps.exif_transpose(image).convert("RGBA")
        preview.info.clear()
        buffer = io.BytesIO()
        preview.save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f'<img alt="原件图片预览" src="data:image/png;base64,{encoded}">'


def _content(name: str, source: Path) -> str:
    with source.open("rb") as stream:
        data = stream.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        return "<p>文件较大，请下载原件查看完整内容。</p>"
    suffix = Path(name).suffix.lower()
    if suffix in {".xlsx", ".docx", ".pptx", ".pdf"}:
        return _office(data, suffix)
    if suffix in {".png", ".jpg", ".jpeg"}:
        return _image(data)
    if suffix not in {".md", ".csv", ".json", ".txt"}:
        raise ValueError("unsupported format")
    text = data.decode("utf-8-sig")
    if suffix == ".csv":
        return _sheet(text)
    if len(text) > 100_000:
        return "<p>" + _TRUNCATED + "</p><pre>" + escape(text[:100_000]) + "</pre>"
    if suffix == ".md":
        # Markdown only. Keep destinations inert and never fetch embedded content.
        from markdown_it import MarkdownIt

        md = MarkdownIt("commonmark", {"html": False, "maxNesting": 20})
        md.enable("table").disable(["link", "image", "autolink"])
        result: str = md.render(text)
        return result.replace(
            "<table>", '<div class="scroll" tabindex="0" role="region" aria-label="数据表"><table>'
        ).replace("</table>", "</table></div>")
    return "<pre>" + escape(text) + "</pre>" if text.strip() else ""


def render_reading(
    name: str, source: Path, citation_review: Callable[[str], str] | None = None
) -> bytes:
    title = escape(Path(name).stem)
    try:
        body = _content(name, source)
    except Exception as exc:
        # Optional extractors can reject corrupt, encrypted or unsupported files.
        # Do not log source data or block the already verified original.
        logging.getLogger(__name__).info("Reading extraction unavailable (%s)", type(exc).__name__)
        body = ""
    if not body.strip():
        body = "<p>未能提取可读内容，请下载原件查看。</p>"
    if citation_review and Path(name).suffix.lower() in {".docx", ".md", ".txt", ".pdf", ".pptx"}:
        from octop.infra.knowledge.parse import _html_text

        if note := citation_review(_html_text(body[:500_000])):
            body = "<blockquote>" + escape(note).replace("\n", "<br>") + "</blockquote>" + body
    if body.startswith("<h1>"):
        body = body.replace("<h1>", "<h2>").replace("</h1>", "</h2>")
        body = body.removeprefix(f"<h2>{title}</h2>")
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="kxcz-reading" content="1">
<meta http-equiv="Content-Security-Policy" content="{READING_POLICY}">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title} · 财税管家</title>
<style>{_STYLE}</style></head><body><main>
<header><h1>{title}</h1><p>财税管家　/　{escape(Path(name).suffix[1:].upper())} 阅读版</p></header>
{body}
<footer>原件　{escape(name)}　·　此页对应生成时保存的版本。</footer>
</main></body></html>""".encode()
