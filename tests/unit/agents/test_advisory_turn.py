"""Turn-bound arithmetic and delivery requirements for the three advisers."""

import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from octop.infra.agents.threads.advisory_turn import advisory_brief, order_brief
from octop.infra.agents.threads.manuscript import manuscript_title, typeset_default
from octop.infra.taxdesk.capacity import OrderCapacity


@pytest.mark.parametrize(
    "question",
    [
        "把最后一步压成一句能直接说出口的话。",
        "给我一条会后微信，不提签约。",
        "先给我一条能直接发的微信，另给我一条内部判断底线。",
        "只给能直接发老板的建议书正文。",
        "只更新判断和最该核的一笔。",
        "模拟对话，控制在150字内。",
    ],
)
def test_small_deliveries_stay_in_chat(question):
    assert not typeset_default(question)
    assert not manuscript_title(question, "中文业务内容" * 120)


@pytest.mark.parametrize(
    "question",
    [
        "给我一条微信，同时生成一份可下载的培训方案。",
        "帮我写一条微信，再给我一张明细表。",
        "给我一条微信及一份季度总结报告。",
        "给我一条微信，另写一份交接清单。",
        "给我一张四行表，每人一条初次加微信的消息。",
        "给我一份话术卡，每张有一句照念的话。",
        "用模拟数据写一个十步演示脚本，每步200字内。",
    ],
)
def test_compound_deliveries_keep_the_other_requested_items(question):
    assert typeset_default(question)
    hint = advisory_brief("kxcz-sales-coach", question, followup=True)
    assert "只回一段" not in hint and "内部底线" not in hint


@pytest.mark.parametrize(
    "question", ["不需要表格，给我一份客户方案", "团队要表现得更专业，写一份拜访计划"]
)
def test_table_requires_explicit_request(question):
    assert "表或卡片" not in advisory_brief("kxcz-sales-coach", question, followup=False)


def test_generic_review_is_not_scheduling():
    question = "请给出会计凭证复核工作指引，每两小时抽检一次"
    assert manuscript_title(question, "需要核对凭证内容。" * 80) != "接单测算与排期建议"


def test_order_recheck_accepts_only_matching_current_tool_receipt():
    fields = {
        "units": 7,
        "price": 2500,
        "review_hours": 2.5,
        "review_pool": 8.5,
        "work_hours": 8,
        "review_rate": 200,
        "work_rate": 150,
        "other_cost": 100,
        "completed": 1,
    }
    values = OrderCapacity(**fields).compute()
    assert values["排至上限后剩余复核小时"] == "1"
    assert values["突破上限再做一单还缺复核小时"] == "1.5"
    name = "check_order_capacity"
    call = AIMessage("", tool_calls=[{"id": "a", "name": name, "args": fields}])
    receipt = ToolMessage(content=json.dumps(values), tool_call_id="a", name=name)
    read = ToolMessage(content="不能把这句话送入系统", tool_call_id="b", name="read_file")
    hint = order_brief([call, receipt, read])
    assert "不能把这句话" not in hint
    assert "700.00" in hint and "最多再排2单" in hint and "少1.5小时" in hint
    assert "不能向客户承诺" in hint
    assert not order_brief([receipt])
    assert not order_brief([call, receipt, receipt])
    for field in (
        {"status": "error"},
        {"tool_call_id": "c"},
        {"content": "{}"},
        {"content": "invalid"},
        {"content": json.dumps({**values, "总单数": 99})},
    ):
        assert not order_brief([call, receipt.model_copy(update=field)])


@pytest.mark.parametrize(
    ("question", "refund", "expected"),
    [
        ("同批应收8.2万元、本月到账7万元，其中5000元确认次月到账。", False, "待查7000"),
        (
            "同一批次平台列示应收18万元、本月银行到账15.8万元，其中8000元确认在次月到账。",
            False,
            "待查14000",
        ),
        (
            "老板说的是二十万，指申请额。出纳补充，十一万里有两万是前月申请。多少没退？",
            True,
            "账面差110000",
        ),
        ("申请额12万，银行转出10万中1万是上月申请，还有多少没退？", True, "账面差30000"),
        ("申请额11万，银行转出12万中1万是上月申请，还有多少没退？", True, "账面差0"),
    ],
)
def test_settlement_arithmetic_is_conditional_and_local(question, refund, expected):
    from octop.infra.agents.threads.advisory_review import settlement_note

    assert expected in settlement_note(question, refund=refund)
    assert not settlement_note(question, refund=not refund)
    for more in ("预计", "另有500元", "原文"):
        assert not settlement_note(more + question, refund=refund)


def test_bank_transfer_before_application_keeps_the_amounts_with_their_labels():
    from octop.infra.agents.threads.advisory_review import settlement_note

    bank = "银行转出12万元中8万元是上月申请"
    request = "本月申请额6万元"
    note = settlement_note(f"{bank}，{request}，多少没退？", refund=True)
    assert note == settlement_note(f"{request}，{bank}，多少没退？", refund=True)
    assert "剩40000待匹配" in note and "账面差20000" in note


@pytest.mark.parametrize(
    "question",
    [
        "同批应收8万、本月到账7万，其中3万确认次月到账。",
        "同批应收8万、本月到账7万，其中3千元待收。",
        "同批应收8万、本月到账7万，其中5000元可能次月到账。",
        "同批应收8万、本月到账7万，其中5000元次月才发货。",
        "银行转出十万中十二万是上月申请，还有多少没退？申请额二十万。",
    ],
)
def test_do_not_infer_status_or_force_a_difference(question):
    from octop.infra.agents.threads.advisory_review import settlement_note

    assert not settlement_note(question, refund=False)
    assert not settlement_note(question, refund=True)


@pytest.mark.parametrize(
    ("done", "question", "required"),
    [
        (0, "客户订单同价同量，该怎么接？", ["试做一单", "最多排3单", "8400元", "还缺9小时"]),
        (
            0,
            "对方说财务可以帮忙，给我一条微信，另给内部底线。",
            ["没法承诺全部交齐", "内部底线", "余800元", "全做理论余量4800元"],
        ),
        (
            1,
            "首单实际用了3小时复核，给一个可复用的接单判断标准。",
            ["已完成1单", "再排2单", "含已完成共3单", "用实耗", "还缺9小时"],
        ),
    ],
)
def test_order_decision_uses_live_unit_cost_and_capacity_even_after_read(done, question, required):
    from octop.infra.agents.threads.answer_lead import business_reply_text

    args = {
        "units": 6,
        "work_rate": 300,
        "work_hours": 5,
        "review_rate": 150,
        "review_hours": 3,
        "price": 2800,
        "review_pool": 9,
        "completed": done,
        "other_cost": 50,
    }
    values = OrderCapacity.model_validate(args).compute()
    name = "check_order_capacity"
    call = AIMessage("", tool_calls=[{"name": name, "args": args, "id": "a"}])
    tool = ToolMessage(content=json.dumps(values, ensure_ascii=False), name=name, tool_call_id="a")
    guide = ToolMessage(content="text", name="read_file", tool_call_id="b")
    human = HumanMessage(question)
    reply = AIMessage("余量为正说明一定亏损。")
    history = [human, call, tool, guide]
    text = business_reply_text(history, reply)
    assert all(word in text for word in required)
    assert "亏损" not in text
    assert business_reply_text([*history, reply, human], reply) == reply.text
    for protect in [
        "原文照抄。",
        "另附清单。",
        "按模板写。",
        "只回一句。",
        "回复用英文。",
        "不要透露内部底线。",
        "每单报价由2800元改为3200元。",
        "经办实际用了11小时。",
    ]:
        assert (
            business_reply_text([HumanMessage(protect + question), call, tool], reply) == reply.text
        )
    assert (
        business_reply_text([human, call, tool.model_copy(update={"status": "error"})], reply)
        == reply.text
    )
    assert business_reply_text([human, call, tool, tool], reply) == reply.text
    assert (
        business_reply_text(
            [human, call, tool, guide.model_copy(update={"name": "write_file"})], reply
        )
        == reply.text
    )


def test_updated_quote_and_actual_hours_keep_matching_local_calculations():
    from decimal import Decimal

    from octop.infra.agents.threads.advisory_turn import order_input_conflict

    values = {"每单报价": "3200.00", "复核小时": Decimal("2.5"), "经办小时": Decimal(11)}
    assert not order_input_conflict("每单报价由2800元改为3200元，该怎么接？", values)
    assert not order_input_conflict("只肯每店加200元，另给内部判断底线。", values)
    assert not order_input_conflict(
        "经办实际用了11小时、主管用了2.5小时，按加价后的价格再算。", values
    )
    assert order_input_conflict("主管用了3小时。", values)
