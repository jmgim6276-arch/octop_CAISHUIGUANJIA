"""Read exactly the snapshot supplied for the customer's HTML companion."""

from datetime import date
from io import BytesIO

from openpyxl import Workbook
from openpyxl.comments import Comment

from octop.infra.agents.threads.reading_office import office_sections


def test_visible_values_keep_cell_positions_formats_and_missing_calculation():
    book = Workbook()
    sheet = book.active
    sheet.title = "利润"
    sheet.append(["成本", "隐藏", "毛利率", "截止日期", "合计"])
    sheet.append([1234.5, "机密", 0.25, date(2024, 5, 6), "=A2+5"])
    sheet["A2"].number_format = "#,##0.00"
    sheet["C2"].number_format = "0.00%"
    sheet["A2"].comment = Comment("批注", "王")
    sheet.column_dimensions["B"].hidden = True
    sheet.append(["隐去的行"])
    sheet.row_dimensions[3].hidden = True
    book.create_sheet("内部").sheet_state = "veryHidden"
    buf = BytesIO()
    book.save(buf)
    result = office_sections(buf.getvalue(), ".xlsx")
    assert len(result) == 1
    title, rows = result[0]
    assert title == "利润" and rows[0] == ["成本", "毛利率", "截止日期", "合计"]
    assert rows[1][:3] == ["1,234.50", "25.00%", "2024-05-06"]
    assert "公式" in rows[1][-1] and "未" in rows[1][-1]
    assert all(
        secret not in str(result) for secret in ("机密", "批注", "隐藏", "隐去", "内部", "A2+5")
    )


def test_docx_preserves_paragraph_table_order_and_omits_hidden_text():
    from docx import Document

    doc = Document()
    para = doc.add_paragraph("开头")
    para.add_run("隐藏").font.hidden = True
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "差额"
    table.cell(0, 1).text = "100"
    doc.add_paragraph("说明")
    buf = BytesIO()
    doc.save(buf)
    sections = office_sections(buf.getvalue(), ".docx")
    assert sections[0][1] == [["开头"], ["差额", "100"], ["说明"]]


def test_pptx_skips_hidden_slides_and_notes():
    from pptx import Presentation

    slides = Presentation()
    for title in ["一", "二", "三"]:
        slide = slides.slides.add_slide(slides.slide_layouts[0])
        slide.shapes.title.text = title
        slide.notes_slide.notes_text_frame.text = "内部"
        if title == "二":
            slide._element.set("show", "0")
    buf = BytesIO()
    slides.save(buf)
    sections = office_sections(buf.getvalue(), ".pptx")
    assert [s[1] for s in sections] == [[["一"]], [["三"]]]


def test_pdf_reads_page_text_without_annotations():
    from pypdf import PdfWriter
    from pypdf.annotations import Text
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    doc = PdfWriter()
    page = doc.add_blank_page(width=120, height=120)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf (balance) Tj ET")
    page[NameObject("/Contents")] = stream
    doc.add_annotation(0, Text(rect=(0, 0, 32, 32), text="hidden"))
    buf = BytesIO()
    doc.write(buf)
    sections = office_sections(buf.getvalue(), ".pdf")
    assert sections[0][1] == [["balance"]]


def test_safe_formats_and_wide_rows_omit_hidden_values():
    book = Workbook()
    sheet = book.active
    sheet.append(
        [1234.56, "不得显示", 0.1255, 0.1, 1234.56, 1234.56, 1234.56, True, "=1+1", "隐藏字符串"]
    )
    for i, code in enumerate(
        [
            "#,##0.##",
            "General",
            "0.0#%",
            "0.0#%",
            "0.00E+00",
            '0.0"万元"',
            "#,##0,",
            ";;;",
            ";;;",
            ";;;",
        ],
        1,
    ):
        sheet.cell(1, i).number_format = code
    sheet.column_dimensions["B"].hidden = True
    sheet.cell(1, 65, "第65列")
    buf = BytesIO()
    book.save(buf)
    sections = office_sections(buf.getvalue(), ".xlsx")
    row = sections[0][1][0]
    assert row[:3] == ["1,234.56", "12.55%", "10.0%"]
    assert all(v.startswith("1234.56") for v in row[3:6])
    assert row[6:9] == ["", "", ""]
    assert "原件" in str(sections) and "第65列" not in str(sections)


def test_word_revisions_do_not_republish_removed_runs():
    from zipfile import ZipFile

    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        z.writestr(
            "word/document.xml",
            "<document><body><p><del><r><t>已删除</t></r></del><moveFrom><r><t>已移动</t></r></moveFrom><r><t>可见</t></r></p></body></document>",
        )
    assert office_sections(buf.getvalue(), ".docx")[0][1] == [["可见"]]


def test_truncation_and_xml_boundaries():
    from zipfile import ZipFile

    import pytest

    def archive(body):
        buf = BytesIO()
        with ZipFile(buf, "w") as z:
            z.writestr("word/document.xml", body)
        return buf.getvalue()

    prefix = "<document><body>"
    section = "<p><r><t>甲</t></r></p>"
    result = office_sections(archive(prefix + section * 3000 + "</body></document>"), ".docx")
    assert 0 < len(result[0][1]) < 3000 and "原件" in str(result[-1])
    with pytest.raises(ValueError):
        office_sections(archive("<!DOCTYPE document><document />"), ".docx")
    with pytest.raises(ValueError):
        office_sections(b"invalid", ".xlsx")
