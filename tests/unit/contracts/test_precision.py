"""Check tracked changes against the actual DOCX, independently of the text index."""

import xml.etree.ElementTree as ET
from base64 import b64decode
from io import BytesIO
from zipfile import ZipFile

from docx import Document
from docx.document import Document as WordDocument
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from octop.infra.contracts import Revision, index_docx, revise_docx

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
PIXEL = b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _save(document: WordDocument) -> bytes:
    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()


def _xml(data: bytes) -> ET.Element:
    with ZipFile(BytesIO(data)) as package:
        return ET.fromstring(package.read("word/document.xml"))


def _text(element: ET.Element, tag: str = "t") -> str:
    return "".join(node.text or "" for node in element.iter(W + tag))


def test_only_the_eighth_paragraph_gets_a_revision() -> None:
    doc = Document()
    repeated = "全部税费由乙方承担。"
    for number in range(1, 9):
        doc.add_paragraph(repeated if number in {6, 8} else f"第{number}条")
    source = _save(doc)
    index = index_docx(source)
    sixth, eighth = index.paragraphs[5], index.paragraphs[7]
    assert sixth.text == eighth.text == repeated
    assert sixth.path != eighth.path
    target = index.anchor(eighth.start, eighth.start + len(repeated))
    new = "各方分别承担相应税费。"

    result = revise_docx(source, [Revision(target, new)])

    assert result.docx is not None
    assert result.outcomes[0].applied
    before = _xml(source).findall(f"./{W}body/{W}p")
    after = _xml(result.docx).findall(f"./{W}body/{W}p")
    assert len(after) == 8
    assert [ET.tostring(p) for p in before[:7]] == [ET.tostring(p) for p in after[:7]]
    assert _text(after[7]) == new
    assert _text(after[7], "delText") == repeated
    assert len(after[7].findall(W + "del")) == len(after[7].findall(W + "ins")) == 1


def test_table_target_across_styled_runs_keeps_other_cells_and_picture() -> None:
    doc = Document()
    table = doc.add_table(rows=3, cols=2)
    table.cell(0, 0).merge(table.cell(0, 1)).text = "付款安排"
    for row in (1, 2):
        table.cell(row, 0).text = f"批次 {row}"
        p = table.cell(row, 1).paragraphs[0]
        first = p.add_run("收货后1")
        first.bold = True
        first.font.name = "Arial"
        p.add_run("0日内付款。").font.name = "Calibri"
    table.cell(2, 1).paragraphs[0].add_run().add_picture(BytesIO(PIXEL))
    source = _save(doc)
    index = index_docx(source)
    assert index.text.count("收货后10日内付款。") == 2
    start = index.text.rindex("10日")

    result = revise_docx(source, [Revision(index.anchor(start, start + 3), "15日")])

    assert result.docx is not None
    assert result.outcomes[0].applied
    before, after = _xml(source), _xml(result.docx)
    old_rows, rows = list(before.iter(W + "tr")), list(after.iter(W + "tr"))
    assert len(rows) == 3
    assert [ET.tostring(r) for r in rows[:2]] == [ET.tostring(r) for r in old_rows[:2]]
    cells = rows[2].findall(W + "tc")
    assert ET.tostring(cells[0]) == ET.tostring(old_rows[2].findall(W + "tc")[0])
    assert _text(cells[1]) == "收货后15日内付款。"
    assert _text(cells[1], "delText") == "10日"
    assert "".join(_text(ins) for ins in cells[1].iter(W + "ins")) == "15日"
    unchanged = cells[1].findall(f"./{W}p/{W}r")
    left, right = [r for r in unchanged if _text(r)]
    assert (_text(left), _text(right)) == ("收货后", "内付款。")
    assert left.find(f"./{W}rPr/{W}b") is not None
    assert [r.find(f"./{W}rPr/{W}rFonts").get(W + "ascii") for r in (left, right)] == [
        "Arial",
        "Calibri",
    ]
    assert ET.tostring(next(before.iter(W + "drawing"))) == ET.tostring(
        next(after.iter(W + "drawing"))
    )
    with ZipFile(BytesIO(result.docx)) as package:
        assert package.read("word/media/image1.png") == PIXEL


def test_skip_protected_and_cross_paragraph_ranges_but_apply_independent_edit() -> None:
    doc = Document()
    doc.add_paragraph()._p.append(
        parse_xml(
            f'<w:ins {nsdecls("w")} w:id="1" w:author="Reviewer">'
            "<w:r><w:t>原修订</w:t></w:r></w:ins>"
        )
    )
    doc.add_paragraph()._p.extend(
        parse_xml(
            f"<w:p {nsdecls('w')}>"
            '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            "<w:r><w:instrText> DATE </w:instrText></w:r>"
            '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
            "<w:r><w:t>日期结果</w:t></w:r>"
            '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
        )
    )
    doc.add_paragraph("跨段")
    doc.add_paragraph("内容")
    doc.add_paragraph("货到付款")
    source = _save(doc)
    index = index_docx(source)
    edits = []
    for quote in ("原修订", "日期结果", "跨段\n内容", "货到付款"):
        start = index.text.index(quote)
        edits.append(Revision(index.anchor(start, start + len(quote)), "验收后付款"))

    result = revise_docx(source, edits)

    assert [outcome.applied for outcome in result.outcomes] == [False, False, False, True]
    assert all(outcome.reason for outcome in result.outcomes[:3])
    assert result.docx is not None
    before = list(_xml(source).iter(W + "p"))
    after = list(_xml(result.docx).iter(W + "p"))
    assert [ET.tostring(p) for p in after[:-1]] == [ET.tostring(p) for p in before[:-1]]
    assert _text(after[-1]) == "验收后付款"
    assert _text(after[-1], "delText") == "货到付款"
