from io import BytesIO
from zipfile import ZipFile

import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from lxml import html

from octop.infra.agents.threads.expert_document import render_expert_document
from octop.infra.agents.threads.reading import READING_POLICY


def test_expert_document_same_body_native_word_and_reading_page() -> None:
    word, web = render_expert_document(
        "门店毛利分析",
        """# **门店毛利分析**

本期**毛利为 4 万元**，毛利率 33.33%。

## 收入和成本是否匹配？

| 分类 | 金额（元） | 备注 |
| --- | ---: | --- |
| 收入 | 120,000 | 销售额 |
| 成本 | 80,000 | 对应商品 |
| **毛利** | **40,000** | 需核对 |

### 复核顺序

3. 核对退货
   - 辨认订单
   - 核实退回时间
4. 核对入账

> 只对照同一期间的金额。
""",
    )
    doc = Document(BytesIO(word))
    page = html.fromstring(web.decode("utf-8"))
    assert page.xpath("//main/h1/text()") == ["门店毛利分析"]
    assert page.xpath("//main/h2/text()") == ["收入和成本是否匹配？"]
    assert page.xpath("//main/h3/text()") == ["复核顺序"]
    assert page.xpath("//p/strong/text()") == ["毛利为 4 万元"]
    assert page.xpath("//ol[@start='3']/li/ul/li/p/text()") == ["辨认订单", "核实退回时间"]
    assert page.xpath("//blockquote/p/text()") == ["只对照同一期间的金额。"]
    assert page.xpath("//meta[@http-equiv='Content-Security-Policy']/@content") == [READING_POLICY]
    assert page.xpath("//meta[@name='kxcz-reading']/@content") == ["1"]
    assert "@media screen" in page.xpath("//style/text()")[0]
    assert "@media print" in page.xpath("//style/text()")[0]
    assert doc.paragraphs[0].style.name == "Title"
    assert doc.paragraphs[1].runs[1].bold
    assert doc.paragraphs[2].style.name == "Heading 1"
    assert doc.paragraphs[3].style.name == "Heading 2"
    assert sum(p.style.name == "List Bullet" for p in doc.paragraphs) == 2
    assert doc.part.numbering_part.element.xpath("//w:startOverride/@w:val") == ["3"]
    assert [p.text for p in doc.paragraphs] == [
        e.text_content()
        for e in page.xpath("//main/*[self::h1 or self::h2 or self::h3] | //main//p")
    ]
    assert "凯旋创智" in doc.sections[0].header.paragraphs[0].text
    assert doc.sections[0].footer._element.xpath("//w:instrText/text()") == ["PAGE", "NUMPAGES"]
    assert len(doc.tables) == 1
    assert doc.tables[0].rows[0]._tr.xpath("./w:trPr/w:tblHeader")
    for row, source in zip(doc.tables[0].rows, page.xpath("//tr"), strict=True):
        assert [cell.text for cell in row.cells] == [cell.text_content() for cell in source]
        assert row.cells[1].paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.RIGHT


def test_cell_breaks_match_in_both_documents_without_enabling_html() -> None:
    doc, web = render_expert_document(
        "沟通话术",
        r"""正文里的 <br> 保持原样。

| 对象 | 话术 |
| --- | --- |
| 主管 | 第一句<br>第二句<BR />第三句<br/>第四句 |
| 示例 | `<br>`、\<br>、&lt;br&gt;、<br onclick="x"> |
""",
    )
    page = html.fromstring(web.decode())
    word = Document(BytesIO(doc))
    assert word.tables[0].cell(1, 1).text == "第一句\n第二句\n第三句\n第四句"
    assert word.tables[0].cell(2, 1).text == '<br>、<br>、<br>、<br onclick="x">'
    assert len(page.xpath("//td/br")) == 3
    assert not page.xpath("//*[@onclick] | //p/br")
    assert "正文里的 <br> 保持原样" in page.text_content()


def test_expert_document_never_fetch_or_run_untrusted_markup() -> None:
    title = '</title><script>alert("变更")</script>'
    text = """<img alt="金额" src="https://example.invalid/image.png" onerror="alert(1)">
[说明](https://example.invalid/path)
![图片](file:///sensitive.bin)
<iframe srcdoc="测试"></iframe>

~~旧价~~ *新价* `50`

```html
</pre><script>读取</script>
```"""
    word, web = render_expert_document(title, text)
    page = html.fromstring(web.decode())
    assert page.xpath("//h1/text()") == [title]
    assert not page.xpath("//script | //img | //iframe | //a | //link | //*[@src or @href]")
    assert page.xpath("//s/text()") == ["旧价"]
    assert page.xpath("//em/text()") == ["新价"]
    assert page.xpath("//code/text()") == ["50"]
    assert "</pre><script>读取</script>" in page.xpath("//pre")[0].text_content()
    with ZipFile(BytesIO(word)) as archive:
        for name in archive.namelist():
            assert "vbaProject" not in name
            if name.endswith(".rels"):
                assert b'TargetMode="External"' not in archive.read(name)
        body = archive.read("word/document.xml").decode()
        assert "&lt;script&gt;" in body and "https://example.invalid" in body
    doc = Document(BytesIO(word))
    assert any(r.font.strike for p in doc.paragraphs for r in p.runs if r.text == "旧价")


def test_bold_lead_immediately_followed_by_chinese_prose() -> None:
    source = "**本期先核对差异。**以下为明细。\n\n`**原样。**保留`"
    word, web = render_expert_document("收款简报", source)
    doc = Document(BytesIO(word))
    assert doc.paragraphs[1].text == "本期先核对差异。 以下为明细。"
    assert doc.paragraphs[1].runs[0].bold
    assert doc.paragraphs[2].text == "**原样。**保留"
    page = html.fromstring(web.decode("utf8"))
    assert page.xpath("//main/p/strong/text()") == ["本期先核对差异。"]
    assert page.xpath("//main/p/code/text()") == ["**原样。**保留"]


def test_short_closing_note_stays_with_last_list_item() -> None:
    word, _ = render_expert_document(
        "复核清单", "1. 比较日期\n2. 核对小计\n3. 标记缺件\n\n## 使用限制\n\n仅供复核。"
    )
    entries = Document(BytesIO(word)).paragraphs[1:4]
    assert [bool(p.paragraph_format.keep_with_next) for p in entries] == [False, True, True]


def test_preserve_plain_lines_and_escaped_table_values() -> None:
    word, web = render_expert_document(
        "年报", "本期较前期增长\n下期需核实\n\n甲|乙\n---|---\n分店\\|总部|0"
    )
    page = html.fromstring(web.decode())
    assert page.xpath("//p/br")
    assert page.xpath("//tbody/tr/td/text()") == ["分店|总部", "0"]
    doc = Document(BytesIO(word))
    assert doc.paragraphs[1].text == "本期较前期增长\n下期需核实"
    assert doc.tables[0].cell(1, 0).text == "分店|总部"


@pytest.mark.parametrize(
    ("title", "source"),
    [
        ("", "问题"),
        ("标题", " "),
        ("标题", "# 标题"),
        ("过长" * 121, "正文"),
        ("标题", "文" * 100_001),
        ("测试", "含\x00字符"),
        ("测试", "\ud800"),
        ("表格", "|甲|乙|\n|---|---|\n|1|2|多出的金额|"),
        ("表格", "|甲|乙|\n|---|---|\n" + "|1|2|\n" * 750),
        ("表格", "|甲" * 13 + "|\n" + "|---" * 13 + "|\n" + "|1" * 13 + "|"),
    ],
    ids=[
        "title",
        "body",
        "only-title",
        "long-title",
        "long-body",
        "null",
        "surrogate",
        "ragged",
        "tall",
        "wide",
    ],
)
def test_empty_invalid_or_unrepresentable_body_rejected(title: str, source: str) -> None:
    with pytest.raises(ValueError):
        render_expert_document(title, source)


@pytest.mark.parametrize("marker", ["-", "1."])
def test_word_keep_short_closing_pair_but_allow_long_lists_to_paginate(marker: str) -> None:
    body = "\n".join(f"{marker} 建议第 {i} 条" for i in range(5))
    word, web = render_expert_document("核对意见", "简述核验范围。\n\n---\n\n" + body)
    doc = Document(BytesIO(word))
    items = [p for p in doc.paragraphs if p.text.startswith("建议")]
    assert len(items) == 5
    assert [bool(p.paragraph_format.keep_with_next) for p in items] == [False] * 3 + [True, False]
    assert len(html.fromstring(web.decode()).xpath("//li")) == 5


def test_word_does_not_bind_large_closing_items() -> None:
    word, _ = render_expert_document("核对意见", "- 已核对\n- " + "多段长内容" * 50 + "\n- 待核对")
    doc = Document(BytesIO(word))
    assert not doc.paragraphs[-2].paragraph_format.keep_with_next


@pytest.mark.parametrize(
    ("tail", "bind"),
    [
        ("## 复核结论\n\n建议复核。", True),
        ("请复核。", True),
        ("", False),
        ("详细事项。" * 40, False),
        ("## 下节\n\n第一项。\n\n第二项。", False),
    ],
)
def test_table_keeps_only_final_rows_with_a_brief_conclusion(tail: str, bind: bool) -> None:
    rows = "\n".join(f"| 核对第{i}笔 | 已核对 |" for i in range(10))
    source = f"| 事项 | 进度 |\n|---|---|\n{rows}\n\n{tail}"
    word, _ = render_expert_document("复核清单", source)
    table = Document(BytesIO(word)).tables[0]
    for cell_index in (0, 1):
        keeps = [
            bool(row.cells[cell_index].paragraphs[0].paragraph_format.keep_with_next)
            for row in table.rows
        ]
        assert keeps == [True] + [False] * 8 + [bind] * 2


@pytest.mark.parametrize(("body_rows", "pad"), [(7, 85), (8, 45), (12, 45)])
def test_long_table_padding_preserves_text_and_size(body_rows: int, pad: int) -> None:
    rows = [f"|金额 {i}|{i * 100} 元|" for i in range(body_rows)]
    word, web = render_expert_document("收支明细", "|项目|金额|\n|---|---|\n" + "\n".join(rows))
    table = Document(BytesIO(word)).tables[0]
    assert len(table.rows) == body_rows + 1
    assert table._tbl.xpath("./w:tblPr/w:tblCellMar/w:top/@w:w") == [str(pad)]
    assert table._tbl.xpath("./w:tblPr/w:tblCellMar/w:bottom/@w:w") == [str(pad)]
    assert table.cell(1, 0).paragraphs[0].runs[0].font.size.pt == 10
    page = html.fromstring(web.decode())
    assert page.xpath("//tbody/tr/td/text()") == [
        cell.text for row in table.rows[1:] for cell in row.cells
    ]
