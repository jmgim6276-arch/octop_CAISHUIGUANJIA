"""Use only tools granted to the current expert and current turn."""

from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from octop.infra.agents.middleware.task_tool_selection import (
    TaskToolSelectionMiddleware,
    select_task_tools,
)


class Request(SimpleNamespace):
    def override(self, **kwargs):
        return Request(**{**self.__dict__, **kwargs})


def request(text, **kwargs):
    return Request(
        messages=[HumanMessage(content=[{"type": "text", "text": text}], additional_kwargs=kwargs)],
        system_message=SystemMessage(content="original"),
        tools=[
            SimpleNamespace(name=name)
            for name in (
                "web_fetch",
                "search_knowledge",
                "read_file",
                "reconcile_invoice_ledger",
                "ask_user_question",
            )
        ],
    )


@pytest.mark.parametrize(
    ("text", "first"),
    [
        ("请根据我提供的发票整理台账", "reconcile_invoice_ledger"),
        ("请核对我提供的合同和发票", "read_file"),
        ("请查阅我有权使用的制度资料，说明报销需要哪些凭证", "search_knowledge"),
        ("请根据我提供的两期经营数据，整理一份经营月报", "read_file"),
    ],
)
def test_route_current_turn(text, first):
    req = request(text)
    routed = select_task_tools(req)
    assert routed.tools[0].name == first
    assert "web_fetch" not in {tool.name for tool in routed.tools}
    assert req.tools[0].name == "web_fetch"
    assert req.system_message.content == "original"
    assert "original" in routed.system_message.text


def test_no_access_no_tool_and_no_cross_turn_choice():
    req = request("报销制度")
    req.tools = [req.tools[2]]
    routed = select_task_tools(req)
    assert list(routed.tools) == req.tools
    assert "上传制度文件" in routed.system_message.text
    req.messages.append(HumanMessage(content="hello"))
    assert select_task_tools(req) is req


@pytest.mark.asyncio
async def test_explicit_scope_and_completed_work():
    req = request("发票", octop_composer_context={"connectors": ["selected"]})
    req.messages.append(
        ToolMessage(name="reconcile_invoice_ledger", tool_call_id="ok", content="ok")
    )

    async def handler(message):
        return message

    result = await TaskToolSelectionMiddleware().awrap_model_call(req, handler)
    assert result.tools[0].name == "read_file"
    assert {t.name for t in result.tools} == {t.name for t in req.tools}


def test_explicit_offline_overrides_keyword_and_explanations_are_not_actions():
    offline = select_task_tools(
        request("请不联网核对合同", octop_composer_context={"skills": ["contract"]})
    )
    assert "web_fetch" not in {tool.name for tool in offline.tools}
    info = request("发票是什么？")
    assert select_task_tools(info) is info


def offline_turn(instruction, **metadata):
    req = request("只用以下数据，不联网。" + instruction, **metadata)
    req.tools += [SimpleNamespace(name=t) for t in ("execute", "write_file", "task", "send_file")]
    return req


def test_inline_table_uses_only_granted_document_tools():
    req = offline_turn("汇总分阶段交付与验收，只生成一份文件，保存到 outputs/项目清单.csv。")
    result = select_task_tools(req)
    assert {t.name for t in result.tools} == {"read_file", "write_file", "ask_user_question"}
    assert "相对路径" in result.system_message.text
    assert "验收标准" in result.system_message.text
    assert "execute" in {t.name for t in req.tools}
    req.tools = [t for t in req.tools if t.name != "write_file"]
    assert "write_file" not in {t.name for t in select_task_tools(req).tools}


def test_missing_writer_still_respects_offline_request():
    req = request("只用以下数据，不联网。复核合同，只生成一份文件，保存到 outputs/合同.md。")
    assert "web_fetch" not in {t.name for t in select_task_tools(req).tools}


def test_inline_answer_uses_current_question_and_preserves_the_original():
    req = offline_turn("比对重复记录，先说清差额。只在聊天回答，不生成文件。")
    original = req.messages[0].text
    result = select_task_tools(req)
    assert {t.name for t in result.tools} == {"read_file", "ask_user_question"}
    assert "保留行" in result.system_message.text and "首句" in result.system_message.text
    assert result.messages[0].text == original
    req.messages.append(HumanMessage("请用脚本整理工作簿。"))
    assert select_task_tools(req) is req


@pytest.mark.parametrize(
    "instruction,metadata",
    [
        ("用脚本汇总，保存到 outputs/清单.csv。", {}),
        (
            "整理，保存到 outputs/清单.csv。",
            {"octop_inbound_attachments": [{"filename": "明细.csv"}]},
        ),
        ("整理，保存到 outputs/清单.csv。", {"octop_composer_context": {"skills": ["custom"]}}),
        ("生成工作簿，保存到 outputs/清单.xlsx。", {}),
        ("整理，保存到 outputs/清单.csv。并导出柱状图。", {}),
        ("请不要保存到 outputs/清单.csv。", {}),
        ("保存到 outputs/清单.csv.bak。", {}),
        ("保存到 outputs/清单.csv/备份。", {}),
        ("保存到 outputs/清单.csv 和台账.md。", {}),
        ("保存到 outputs/清单.csv，另发给同事。", {}),
        ("例如保存到 outputs/清单.csv。仅说明方法。", {}),
        ("只生成一份文件，保存到 outputs/核对.csv。并添加日历提醒。", {}),
        ("只生成一份文件，不要保存到 outputs/核对.csv。", {}),
        ("只生成一份文件，保存到 outputs/核对.csv.bak。", {}),
    ],
)
def test_never_narrow_an_explicit_workflow(instruction, metadata):
    req = offline_turn(instruction, **metadata)
    result = select_task_tools(req)
    assert "execute" in {t.name for t in result.tools}
    assert "相对路径" not in result.system_message.text


def test_negative_path_in_chat_must_not_trigger_a_write_instruction():
    req = offline_turn("不要保存到 outputs/清单.csv，只在聊天回答，不生成文件。")
    result = select_task_tools(req)
    assert "write_file" not in {t.name for t in result.tools}
    assert "write_file" not in result.system_message.text


def test_preserve_selected_tool_and_nontext_inputs():
    req = offline_turn("只生成一份文件，请保存到 outputs/核对.csv。")
    req.tool_choice = "execute"
    assert select_task_tools(req) is req
    req.tool_choice = None
    req.messages[0].content.append({"type": "image_url", "image_url": {"url": "test.png"}})
    assert select_task_tools(req) is req


@pytest.mark.parametrize(
    "config",
    [
        {"conversation_mode": "ask"},
        {"conversation_mode": "plan"},
        {"skills": ["some"]},
        {"mcp_servers": ["m"]},
    ],
)
def test_runtime_workflow_choices_are_preserved(config):
    req = offline_turn("只生成一份文件，保存到 outputs/项目清单.csv。")
    req.runtime = SimpleNamespace(configurable=config)
    assert select_task_tools(req) is req


def test_only_treat_confirmed_terms_as_a_customer_statement():
    result = select_task_tools(
        offline_turn("按客户认可的成本估算时间价值，只生成一份文件，保存到 outputs/沟通.md。")
    )
    assert "预计节省" in result.system_message.text and "含税" in result.system_message.text


@pytest.mark.parametrize(
    "text,expected",
    [
        ("预计本周接单，估算订金", "顺延"),
        ("比较线索预计成交额", "预算"),
        ("给合同付款条款替换文字", "付款节点"),
        ("汇总完整率与缺件", "分母"),
        ("复核申报差额", "栏次"),
        ("说明利润与现金流差异", "原因"),
        ("核算首年净收益差额", "比较方向"),
        ("写两句报价回应草稿", "时间价值"),
    ],
)
def test_context_specific_checks_are_included_once(text, expected):
    req = offline_turn(text + "。只在聊天回答，不生成文件。")
    sent = select_task_tools(req)
    assert expected in sent.system_message.text
    assert "只用以下数据" not in sent.system_message.text


@pytest.mark.parametrize(
    "delivery",
    ["只在聊天回答，不生成文件。", "只生成一份文件，保存到 outputs/产能对比.csv。"],
)
def test_capacity_and_margin_do_not_imply_deposits_or_delays(delivery):
    req = offline_turn(
        "本月有40小时，基础服务每单占8小时，专项服务每单占20小时。"
        "分别计算单小时毛利、可接单数和总毛利，按总毛利推荐一种。" + delivery
    )
    advice = select_task_tools(req).system_message.text
    assert "比较方向" in advice
    assert all(term not in advice for term in ("订金", "定金", "收款", "顺延"))


@pytest.mark.parametrize("term", ["订金", "定金"])
def test_deposit_follows_agreed_terms_not_an_assumed_order_date(term):
    req = offline_turn(
        f"双方约定交付后收取{term}。甲单已交付并收款，乙单顺延。"
        "请列出下一步。只在聊天回答，不生成文件。"
    )
    advice = select_task_tools(req).system_message.text
    assert "按约定" in advice
    assert "不得提前收" in advice and "重复收" in advice
    assert "下期接单时" not in advice


def test_fixed_amount_is_not_a_deposit():
    req = offline_turn("每单按固定金额报价，按工时排期。只在聊天回答，不生成文件。")
    advice = select_task_tools(req).system_message.text
    assert "工时" in advice
    assert "收款" not in advice and "顺延" not in advice


def test_deposit_limit_still_uses_agreed_terms():
    req = offline_turn("定金额度为每单200元，确认时收取。只在聊天回答，不生成文件。")
    assert "按约定" in select_task_tools(req).system_message.text


@pytest.mark.parametrize(
    "delivery", ["只在聊天回答，不生成文件。", "只生成一份文件，保存到 outputs/安排.md。"]
)
def test_acceptance_trigger_distinguishes_order_from_delivery(delivery):
    req = offline_turn("接单即收一半订金，请按可用工时建议如何排期。" + delivery)
    advice = select_task_tools(req).system_message.text
    assert "顺延未接" in advice and "已接" in advice and "交付" in advice


@pytest.mark.parametrize(
    "delivery", ["只在聊天回答，不生成文件。", "只生成一份文件，保存到 outputs/评估.txt。"]
)
def test_internal_only_review_limits_next_steps(delivery):
    req = offline_turn(
        "比较两组预计成交额，只做汇总分析，不联系客户。给出一个待核实条件。" + delivery
    )
    advice = select_task_tools(req).system_message.text
    assert "内部" in advice and "不联系客户" in advice and "逐条" in advice
