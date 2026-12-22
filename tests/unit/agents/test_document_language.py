"""Read-only checks on extensionless snapshots, including visible Office content."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from docx import Document
from openpyxl import Workbook
from pptx import Presentation

from octop.infra.agents.threads.document_language import document_issue, text_issue


@pytest.mark.parametrize(
    ("suffix", "sample"),
    [
        (".md", "# Executive Summary\n客户甲"),
        (".MD", "## 经营复盘（Financial Review）"),
        (".txt", "本季度\nThe total revenue increased by twenty percent."),
        (".csv", "Date,Customer,Amount\n2026-12-01,甲,300"),
        (".md", "| 业务 | Revenue | Expenses |\n|--|--|--|"),
    ],
)
def test_detects_titles_and_prose_without_returning_content(
    tmp_path: Path, suffix: str, sample: str
) -> None:
    path = tmp_path / "blob"
    original = sample.encode("utf-8-sig")
    path.write_bytes(original)
    issue = document_issue(path, suffix)
    assert text_issue(sample, suffix) == issue
    assert issue and all(not c.isascii() or c.isdigit() or c.isspace() for c in issue)
    assert path.read_bytes() == original


@pytest.mark.parametrize(
    ("suffix", "sample"),
    [
        (
            ".md",
            "客户名称为 North Wind Ltd.，账户 A88-X1。\n[凭据](https://example.org/financial-report)\n私人邮箱 user@example.org",
        ),
        (
            ".md",
            "## 财务摘要\n~~~\nA paragraph written entirely in English.\n~~~\n> This is a verbatim customer quote.",
        ),
        (".txt", "账户报告：ABC-001、USD，持有人 John Smith。"),
        (".txt", "test"),
        (".csv", "名称,备注\nAlice,This is the original source entry."),
        (".txt", '=IF(A1,"Total Amount","Revenue")'),
    ],
)
def test_preserves_codes_sources_and_customer_data(
    tmp_path: Path, suffix: str, sample: str
) -> None:
    path = tmp_path / "blob"
    path.write_bytes(sample.encode("gb18030"))
    assert document_issue(path, suffix) is None


def test_word_runs_headers_and_table(tmp_path: Path) -> None:
    path = tmp_path / "blob"
    for target in ("header", "body", "table"):
        doc = Document()
        paragraph = {
            "header": doc.sections[0].header.paragraphs[0],
            "body": doc.add_paragraph(),
            "table": doc.add_table(rows=1, cols=1).cell(0, 0).paragraphs[0],
        }[target]
        paragraph.add_run("Quarterly ")
        paragraph.add_run("Financial Report")
        doc.save(str(path))
        assert document_issue(path, ".docx")


def test_workbook_references_only_visible_cells_and_excludes_formulas(tmp_path: Path) -> None:
    path = tmp_path / "blob"
    book = Workbook()
    first = book.active
    first.title = "收款"
    first.append(["客户", "金额", '=IF(A2,"Total Amount","Revenue")'])
    first.append(["Acme Corp", 20])
    hidden = book.create_sheet("Profit and Loss")
    hidden.sheet_state = "hidden"
    hidden.append(["Executive Summary"])
    book.save(str(path))
    assert document_issue(path, ".xlsx") is None
    hidden.sheet_state = "visible"
    book.save(str(path))
    assert "表名" in (document_issue(path, ".xlsx") or "")
    hidden.title = "利润表"
    book.save(str(path))
    assert "工作表" in (document_issue(path, ".xlsx") or "")


def test_workbook_ignores_unreferenced_strings(tmp_path: Path) -> None:
    path = tmp_path / "blob"
    for index in (0, 1):
        with ZipFile(path, "w", compression=ZIP_DEFLATED) as z:
            z.writestr(
                "xl/workbook.xml",
                '<workbook><sheets><sheet name="账单" sheetId="1"/></sheets></workbook>',
            )
            z.writestr(
                "xl/sharedStrings.xml",
                "<sst><si><t>金额</t></si><si><t>Invoice Amount</t></si></sst>",
            )
            z.writestr(
                "xl/worksheets/sheet1.xml",
                f'<worksheet><sheetData><row><c t="s"><v>{index}</v></c></row></sheetData></worksheet>',
            )
        assert bool(document_issue(path, ".xlsx")) == bool(index)


def test_slides(tmp_path: Path) -> None:
    path = tmp_path / "blob"
    doc = Presentation()
    slide = doc.slides.add_slide(doc.slide_layouts[0])
    slide.shapes.title.text = "Cash Flow Analysis"
    doc.save(str(path))
    assert "幻灯片" in (document_issue(path, ".pptx") or "")


def test_unknown_invalid_oversized_or_unsafe_snapshots_are_skipped(tmp_path: Path) -> None:
    path = tmp_path / "blob"
    assert document_issue(path, ".txt") is None
    path.write_bytes(b"Financial Summary")
    assert document_issue(path, ".json") is None
    assert document_issue(path, ".xlsx") is None
    for data in (
        '<!DOCTYPE w [<!ENTITY t "Executive Summary">]><w><p><t>&t;</t></p></w>',
        "<w><p><t>Executive Summary</t></p></w>" + " " * (10 * 1024 * 1024),
        "<w><p>invalid",
    ):
        with ZipFile(path, "w", compression=ZIP_DEFLATED) as z:
            z.writestr("word/document.xml", data)
        assert document_issue(path, ".docx") is None
