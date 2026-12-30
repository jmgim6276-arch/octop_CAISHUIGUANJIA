"""Read-only checks on extensionless snapshots, including visible Office content."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from docx import Document
from openpyxl import Workbook
from pptx import Presentation

from octop.infra.agents.threads.document_language import document_issue, prose_issue, text_issue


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


@pytest.mark.parametrize(
    "sample",
    [
        "已完成。Please review the attached file.",
        "Hello world!",
        "过程：Reconcile outstanding amounts promptly.",
        "本月的建议是Verify all receipts，再核对凭证。",
        "核对完成\nVoici les informations demandées.",
        "Die Unterlagen sind vollständig.",
        "次の手順を確認してください。",
        "Проверьте следующие документы.",
        "请查看以下信息。\n보고서를 확인해 주세요.",
        "中文" * 2500 + " Please try again later.",
        "# Overview",
        "确认完成。\n~~~python\nprint('hello world')\n~~~\nThe task was completed.",
    ],
)
def test_prose_issue_is_localised_and_does_not_echo(sample: str) -> None:
    result = prose_issue(sample)
    assert result and result.startswith("正文第")
    assert result == text_issue(sample, ".md")
    assert not any(c.isascii() and c.isalpha() for c in result)


@pytest.mark.parametrize(
    "sample",
    [
        "账户 John Smith，发票编号 INV-823，币种 USD 1,230.00。",
        "支付对象 North Wind Ltd.，客户 Alice Brown，使用 Microsoft Word 及 PDF 格式。",
        "文件 order-review-final.xlsx 的路径已发至 review@example.org。",
        "原文：Foreign language text from a source document.",
        "已确认凭证 https://example.org/Review/AnnualSummary 及 `order_status`。",
        "明细如下。\n```python\nprint('review the attached file')\n```",
        "客户名称 Tesla Inc.，联系人 Jane Q. Brown。",
        'print("Please complete your work today")',
        "已确认 CNY、VAT 和 API 接口状态。",
        "生成结果：OpenAI GPT-4o，系统 Windows 11。",
    ],
)
def test_chat_preserves_sources_and_literals(sample: str) -> None:
    assert prose_issue(sample) is None


@pytest.mark.parametrize(
    ("suffix", "content"),
    [
        (".html", "<h1>中文标题</h1><p>Please <em>review</em> this document.</p>"),
        (".HTM", "<span>Execu</span><b>tive</b>&nbsp;Summary"),
        (".xhtml", '<img src="diagram.png" alt="Quarterly performance"/>'),
        (".html", "<title>Final Report</title><p>正文。</p>"),
        (".html", '<button aria-label="Download Report">下载</button>'),
        (".html", "<table><tr><th>Revenue</th></tr></table>"),
        (".csv", '项目,处理建议\n发票,"Please verify both records."'),
        (".tsv", "客户原话\t结论\n保留\tReconcile outstanding payments now."),
        (".csv", '原始凭据,核对结果\n"Acme Ltd.",Here are your outstanding items.'),
    ],
)
def test_detects_visible_content_in_generated_assets(
    tmp_path: Path, suffix: str, content: str
) -> None:
    path = tmp_path / "blob"
    original = content.encode()
    path.write_bytes(original)
    issue = document_issue(path, suffix)
    assert issue and issue == text_issue(content, suffix)
    assert path.read_bytes() == original


def test_ignored_html_and_source_columns() -> None:
    hidden = "Please review the attached report"
    html = (
        f'<!-- {hidden} --><style>body{{color:red}}</style><script>alert("{hidden}")</script>'
        f"<div hidden><div>{hidden}</div></div><pre>{hidden}</pre><code>{hidden}</code>"
        f'<div aria-hidden="true">{hidden}</div><span style="display: none">{hidden}</span>'
        f"<template>{hidden}</template><h1>已核对</h1><p>金额 12.00 USD。</p>"
    )
    assert text_issue(html, ".html") is None
    assert text_issue(html + f"<p>{hidden}</p>", ".html")
    assert (
        text_issue(
            "公司名称,客户原话,金额,核对结果\nNorth Wind LLC,Please check the documents,400,已核对",
            ".csv",
        )
        is None
    )
    assert text_issue('项目,公式\n总计,"=IF(A1,""Revenue"",""Total"")"', ".csv") is None


def test_workbook_checks_authored_late_rows_and_preserves_source(tmp_path: Path) -> None:
    path = tmp_path / "blob"
    book = Workbook()
    ws = book.active
    ws.title = "核对"
    ws.append(["原文", "处理建议"])
    ws.append(["Please review the attached report", "无"])
    ws["B22"] = "Verify the customer records."
    ws.row_dimensions[22].hidden = True
    book.save(str(path))
    assert document_issue(path, ".xlsx") is None
    ws.row_dimensions[22].hidden = False
    book.save(str(path))
    assert document_issue(path, ".xlsx")


@pytest.mark.parametrize(
    ("suffix", "part", "data"),
    [
        (
            ".docx",
            "word/comments.xml",
            "<comments><comment><p><r><t>Please check again.</t></r></p></comment></comments>",
        ),
        (
            ".docx",
            "word/charts/chart1.xml",
            "<chart><title><p><r><t>Net income</t></r></p></title></chart>",
        ),
        (
            ".pptx",
            "ppt/comments/comment1.xml",
            "<cmLst><cm><text>Revise the current draft.</text></cm></cmLst>",
        ),
        (
            ".pptx",
            "ppt/notesSlides/notesSlide1.xml",
            "<notes><p><t>Verify all supporting documents.</t></p></notes>",
        ),
        (
            ".xlsx",
            "xl/comments/comment1.xml",
            "<comments><comment><text><r><t>Account</t></r><r><t> balance</t></r></text></comment></comments>",
        ),
        (
            ".xlsx",
            "xl/threadedComments/threadedComment1.xml",
            "<comments><threadedComment><text>Please check again.</text></threadedComment></comments>",
        ),
        (
            ".xlsx",
            "xl/charts/chart2.xml",
            "<chart><ser><tx><strRef><strCache><pt><v>Yearly sales</v></pt></strCache></strRef></tx></ser></chart>",
        ),
    ],
)
def test_office_notes_charts_and_comments(
    tmp_path: Path, suffix: str, part: str, data: str
) -> None:
    path = tmp_path / "blob"
    with ZipFile(path, "w") as z:
        if suffix == ".xlsx":
            z.writestr("xl/workbook.xml", "<workbook/>")
        z.writestr(part, data)
    initial = path.read_bytes()
    assert document_issue(path, suffix)
    assert path.read_bytes() == initial


def test_chart_does_not_inspect_cached_source_categories(tmp_path: Path) -> None:
    path = tmp_path / "blob"
    with ZipFile(path, "w") as z:
        z.writestr(
            "ppt/charts/chart1.xml",
            "<chart><ser><cat><strCache><pt><v>Company Research and Development</v></pt></strCache></cat></ser></chart>",
        )
    assert document_issue(path, ".pptx") is None


def test_skip_deep_xml_without_walking_it(tmp_path: Path) -> None:
    path = tmp_path / "blob"
    xml = "<body>" + "<p>" * 144 + "<t>Please read this summary.</t>" + "</p>" * 144 + "</body>"
    with ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)
    assert document_issue(path, ".docx") is None


def test_names_do_not_hide_other_foreign_text() -> None:
    assert prose_issue("Please contact North Wind Ltd.")
    assert prose_issue("客户为 North Wind Ltd.，The company has outstanding invoices.")
    assert prose_issue("建议确认 A008-LR 和 USD 20.15。") is None


@pytest.mark.parametrize("text", ["Done.", "Ready!", "Hello", "Generating…", "处理结果：Completed"])
def test_short_english_status_is_an_authored_reply(text: str) -> None:
    assert prose_issue(text)
