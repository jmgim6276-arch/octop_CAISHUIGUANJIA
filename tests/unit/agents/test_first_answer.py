"""The first usable answer must survive file creation and later tool rounds."""

from unittest.mock import Mock

from langchain_core.messages import HumanMessage, ToolMessage
from tests.unit.agents.test_chinese_reply_guard import answered, request_for

from octop.infra.agents.middleware.chinese_output import ChineseOutputMiddleware


def test_uploaded_material_keeps_original_evidence_and_receives_one_answer():
    original = HumanMessage("请给老板写一份分析，保留不含税口径。")
    data = ToolMessage("销售额未确认。不要按零计算。", name="read_file", tool_call_id="read")
    request = request_for().override(messages=[original, data])
    handler = Mock(return_value=answered("目前无法确认销售额。"))
    result = ChineseOutputMiddleware().wrap_model_call(request, handler)
    handler.assert_called_once()
    sent = handler.call_args.args[0]
    assert sent.messages == [original, data]
    assert "首句" in sent.system_message.text and "证据" in sent.system_message.text
    assert "原文" in sent.system_message.text and "授权" in sent.system_message.text
    assert "销售额未确认" not in sent.system_message.text
    assert result.result[0].text == "目前无法确认销售额。"


def test_translation_cannot_reverse_a_comparison_without_changing_the_amount():
    draft = "Please review the following comparison.\n甲高于乙700元，丙不低于丁。"
    for result in (
        "甲低于乙700元，丙不低于丁。",
        "甲高于乙700元，丙低于丁。",
        "乙高于甲700元，丙不低于丁。",
    ):
        handler = Mock(side_effect=[answered(draft), answered("请查看对比。\n" + result)])
        output = ChineseOutputMiddleware().wrap_model_call(request_for(), handler)
        assert "简体中文" in output.result[0].text
        assert handler.call_count == 2
    correct = "请查看对比。\n甲高于乙700元，丙不低于丁。"
    handler = Mock(side_effect=[answered(draft), answered(correct)])
    output = ChineseOutputMiddleware().wrap_model_call(request_for(), handler)
    assert output.result[0].text == correct


def test_business_answer_starts_with_result_only_for_a_real_file_receipt():
    from tests.unit.agents.test_answer_lead import receipt

    user = HumanMessage("请核对销售额并给出差额，生成核对表。")
    handler = Mock(return_value=answered("文件已保存。申报金额少了2000元。"))
    mw = ChineseOutputMiddleware()
    request = request_for().override(messages=[user, receipt()])
    assert mw.wrap_model_call(request, handler).result[0].text == "申报金额少了2000元。"
    handler.assert_called_once()
    no_file = request.override(messages=[user])
    assert mw.wrap_model_call(no_file, handler).result[0].text.startswith("文件已保存。")
