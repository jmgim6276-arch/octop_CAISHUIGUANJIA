"""No model calls for numeric comparison labels in Chinese deliverables."""

from unittest.mock import Mock

import pytest
from openpyxl import Workbook

from octop.infra.agents.middleware.chinese_output import ChineseOutputMiddleware
from octop.infra.agents.threads.chinese_stream import chinese_reply_stream
from octop.infra.agents.threads.document_language import (
    document_issue,
    localize_comparisons,
    prose_issue,
    text_issue,
)


@pytest.mark.parametrize("shape", ["whole", "fragmented"])
@pytest.mark.parametrize(
    "draft",
    [
        "成交率更高（50% vs 20%）",
        "专项服务单笔利润更高（2400 元 vs 1200 元）",
        "毛利率（+50.20％ VS. −20.03％），金额 2,400.00 元 vs. 1,200.10 元。",
    ],
)
async def test_numeric_comparisons_stream_and_commit_once(shape, draft):
    from tests.unit.agents.test_chinese_integration import _run

    expected = draft.replace("VS.", "对比").replace("vs.", "对比").replace("vs", "对比")
    assert await _run(shape, "新建专家", draft) == expected


async def test_comparison_across_uncommitted_stream_chunks():
    async def raw():
        for part in ["毛利率50%", " v", "S", ".", " 20%"]:
            yield {"type": "token", "content": part}
        yield {"type": "done"}

    chunks = [e["content"] async for e in chinese_reply_stream(raw()) if e["type"] == "token"]
    assert "".join(chunks) == "毛利率50% 对比 20%"


def test_sync_keeps_raw_input_and_tool_payload():
    from tests.unit.agents.test_chinese_reply_guard import answered, request_for

    text = "成交率50% vs 20%，金额 50 VS 30。"
    tools = [{"name": "write_file", "args": {"content": text}, "id": "x"}]
    result = answered(text, tool_calls=tools)
    request = request_for()
    request.messages[-1].content = text
    handler = Mock(return_value=result)
    out = ChineseOutputMiddleware().wrap_model_call(request, handler)
    handler.assert_called_once()
    assert out.result[0].text == "成交率50% 对比 20%，金额 50 对比 30。"
    assert out.result[0].tool_calls == result.result[0].tool_calls
    assert request.messages[-1].content == result.result[0].text == text


@pytest.mark.parametrize(
    "text",
    [
        "订单号 A50VS20、XY-VS-20、50VS20、INV-50% vs 20%、50% vs 20%ABC、VS 公司。",
        "原始数据：50% vs 20%\r\n客户原话：2400 元 VS 1200 元\n原始输入：50% vs 20%",
        "订单号 INV-2,400.00 vs 1200、50% vs 2,400.00ABC。",
        "> 50% vs 20%\n```py\nprint('50% vs 20%')\n```\n`50% vs 20%`",
        'label = "50% vs 20%"\n=IF(A1,"50% vs 20%","")\n{"label":"50% vs 20%"}',
        "网址 https://example.org/50%vs20% 和 `单号 50% vs 20%`。",
    ],
)
def test_literal_comparisons_are_unchanged(text):
    assert localize_comparisons(text) == text
    assert prose_issue(text) is None


@pytest.mark.parametrize(
    ("suffix", "text"),
    [
        (".md", "对比：50%vs.20%"),
        (".csv", "原始数据,分析\n50% vs 20%,2400 元 VS 1200 元"),
        (".html", "<p>成交率更高（50% <b>vs</b> 20%）</p>"),
    ],
)
def test_new_documents_block_untranslated_comparisons_without_modifying_bytes(
    tmp_path, suffix, text
):
    out = tmp_path / "blob"
    out.write_bytes(text.encode())
    assert document_issue(out, suffix)
    assert out.read_bytes() == text.encode()
    assert text_issue(text.replace("vs", "对比").replace("VS", "对比"), suffix) is None


def test_source_columns_and_formulas_stay_unmodified(tmp_path):
    assert text_issue("原始数据,分析\n50% vs 20%,成交率更高", ".csv") is None
    assert text_issue("<code>50% vs 20%</code>", ".html") is None
    book = Workbook()
    book.active.append(["原始记录", "对比", "公式"])
    book.active.append(["50% vs 20%", "50% 对比 20%", '=IF(A1,"50% vs 20%","")'])
    path = tmp_path / "blob"
    book.save(path)
    assert document_issue(path, ".xlsx") is None
    book.active["B2"] = "50% vs 20%"
    book.save(path)
    assert document_issue(path, ".xlsx")


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("20%vs.05%", "20%对比.05%"),
        ("10% vs .5%", "10% 对比 .5%"),
        ("−.3％ VS. +.10％", "−.3％ 对比 +.10％"),
        ("50万 vs 70万", "50万 对比 70万"),
        ("甲组13000元/条 vs 乙组5000元/条", "甲组13000元/条 对比 乙组5000元/条"),
        ("月费 230 元/月 VS 90 元/月", "月费 230 元/月 对比 90 元/月"),
        ("甲组50% vs 乙组20%", "甲组50% 对比 乙组20%"),
        ("1.8亿元 VS 5千元", "1.8亿元 对比 5千元"),
        ("2万亿 vs. 1万亿", "2万亿 对比 1万亿"),
        ("20%vs. 05%", "20%对比 05%"),
    ],
)
def test_localization_keeps_decimals_units_and_signs(before, after):
    assert localize_comparisons(before) == after
    assert prose_issue(before)
    assert prose_issue(after) is None
    assert localize_comparisons(after) == after


@pytest.mark.parametrize(
    "literal",
    [
        "**客户原文：** 12% vs 45%",
        "- **客户原话**：.3% vs 65%",
        "2. __原始文本__：50万 vs 70万",
        "### **客户提供**：20%vs.05%",
    ],
)
def test_markdown_source_labels_preserve_comparison(literal):
    assert localize_comparisons(literal) == literal
    assert prose_issue(literal) is None
