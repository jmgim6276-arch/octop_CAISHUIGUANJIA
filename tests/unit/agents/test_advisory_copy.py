"""Keep draft delivery and fee authority separate from sales copy."""

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from octop.infra.agents.threads.advisory_copy import checked_copy, copy_request
from octop.infra.agents.threads.advisory_turn import advisory_brief
from octop.infra.agents.threads.answer_lead import business_reply_text
from octop.infra.agents.threads.chinese_stream import chinese_reply_stream

Q = "客户不想付费，写一张内部报告的话术卡。"
TABLE = "| 功能 | 照说 | 验证 |\n|---|---|---|\n| 内部报告 | 不发给客户也不另收费，只看少了几次返工 | 当场用模拟件核对 |"
DRAFT = TABLE + "\n\n一张卡只谈一个动作。"


def test_no_unauthorized_offer_in_a_sales_card():
    text = business_reply_text([HumanMessage(Q)], AIMessage(DRAFT))
    assert "费用按双方约定" in text
    assert "不另收费" not in text
    assert text.endswith("核对 |")
    assert checked_copy(Q, text) == text
    for extra in ["按原文照抄。", "请翻译成英文。", "按已批准的不另收费条款。"]:
        assert "不另收费" in business_reply_text([HumanMessage(extra + Q)], AIMessage(DRAFT))
    assert checked_copy(Q, TABLE + "\n资料不能带走。").endswith("资料不能带走。")
    assert not copy_request(
        [HumanMessage(Q), ToolMessage("ok", name="write_file", tool_call_id="f")]
    )
    assert not copy_request([HumanMessage(Q), AIMessage("ok"), HumanMessage("再见")])
    assert (
        checked_copy("先出内部讨论稿。", "本稿在对话内交付，未生成文件；只供核对。") == "只供核对。"
    )


def test_private_judgment_is_not_an_additional_deliverable():
    hint = advisory_brief("kxcz-growth-advisor", "给我一条微信，不要透露内部底线。", followup=True)
    assert "只交外发内容" in hint
    assert "两段" not in hint


@pytest.mark.parametrize("with_update", [True, False])
async def test_stream_never_publishes_the_free_offer(with_update):
    messages = [HumanMessage(Q)]
    accepted = business_reply_text(messages, AIMessage(DRAFT))

    async def events():
        yield {
            "type": "tool_result",
            "messages": [ToolMessage("ok", tool_call_id="1", name="read_file")],
        }
        yield {"type": "token", "content": DRAFT}
        if with_update:
            yield {
                "type": "state_update",
                "node": "model",
                "data": {"messages": [AIMessage(accepted)]},
            }
        yield {"type": "done"}

    frames = [v async for v in chinese_reply_stream(events(), messages=messages)]
    assert "".join(v["content"] for v in frames if v["type"] == "token") == accepted


@pytest.mark.parametrize(
    "offer", ["转出去前得先取得客户同意。", "客户同意后再转发。", "这份可以发给客户。"]
)
async def test_rehearsal_respects_internal_use_across_turns(offer):
    messages = [
        HumanMessage("只作内部参考的风险报告怎么用？"),
        HumanMessage("请再分角色。"),
        HumanMessage("老板说把报告发给我的客户，模拟对话。"),
    ]
    lead = "主管您来复核。\n销售："
    close = "\n约十分钟，用虚构样本。"
    raw = lead + offer + close
    accepted = business_reply_text(messages, AIMessage(raw))
    assert accepted.startswith(lead + "内部报告不能发给客户")
    assert accepted.endswith(close) and offer not in accepted
    assert checked_copy(copy_request(messages), accepted) == accepted

    async def events():
        yield {"type": "token", "content": raw}
        yield {"type": "done"}

    frames = [e async for e in chinese_reply_stream(events(), messages=messages)]
    assert "".join(e["content"] for e in frames if e["type"] == "token") == accepted


def test_rehearsal_preserves_other_documents_and_explicit_refusals():
    prior = HumanMessage("仅供内部看的报告。")
    q = "模拟老板提出把报告发给客户的对话。"
    for text in (
        "内部报告不能发给客户，即使客户同意也不转发。",
        "客户版可以发给客户。",
        "老板：能发给客户吗？",
    ):
        assert checked_copy(copy_request([prior, HumanMessage(q)]), text) == text
    for extra in ("原样照抄。", "换一家。", "新客户。", "客户版。"):
        assert not copy_request([prior, HumanMessage(extra + q)])
    assert not copy_request([prior, HumanMessage("把报告发给客户。")])
    for other in (HumanMessage("换个客户。"), HumanMessage("另看一份报告。")):
        text = "可以发给客户。"
        assert checked_copy(copy_request([prior, other, HumanMessage(q)]), text) == text


_REFUND = "负责人称上月退款四十万，客服申请约十八万，出纳说银行转出十四万且包含前期款。怎么核实？"
_MIXED = "| 事项 | 差异 |\n|---|---|\n| 退款 | 40万与另两数相差22万，构成未证 |"


@pytest.mark.parametrize("with_update", [True, False])
async def test_one_gap_cannot_reconcile_both_applications_and_bank_transfers(with_update):
    messages = [HumanMessage(_REFUND)]
    tool = ToolMessage("已读取", name="read_file", tool_call_id="x")
    paired = "负责人和申请额相差约22万，口径待查。"
    draft = _MIXED + "\n\n" + paired
    answer = business_reply_text([*messages, tool], AIMessage(draft))
    assert "三方金额口径不同" in answer and "另两数" not in answer
    assert answer.endswith(paired) and answer.count("|") == draft.count("|")
    assert checked_copy(_REFUND, answer) == answer

    async def events():
        yield {"type": "tool_result", "messages": [tool]}
        for part in (draft[:24], draft[24:]):
            yield {"type": "token", "content": part}
        if with_update:
            yield {
                "type": "state_update",
                "node": "model",
                "data": {"messages": [AIMessage(answer)]},
            }
        yield {"type": "done"}

    frames = [v async for v in chinese_reply_stream(events(), messages=messages)]
    assert "".join(v["content"] for v in frames if v["type"] == "token") == answer


def test_refund_checks_preserve_sources_and_distinct_pairwise_comparisons():
    for q in ("按原文照抄。" + _REFUND, _REFUND.replace("前期款", "本期款"), "比较三份预算。"):
        assert business_reply_text([HumanMessage(q)], AIMessage(_MIXED)) == _MIXED
    for statement in (
        "不能说40万与另两数相差22万。",
        "40万与另外两笔金额分别相差22万和26万。",
        "原话是“40万与另两数相差22万”。",
    ):
        assert checked_copy(_REFUND, statement) == statement


_BATCH = "同批平台应收8万元，本月银行到账6万元，5000元确认在次月到账，给我一份测算表。"


def test_mixed_table_units_and_refund_deductions_are_not_summed():
    table = """| 项目 | 算法 | 备注 |
| --- | --- | --- |
| 3 退款额 | 需核对 | 核对期间 |
| 4 商品成本 | 需核对 | 核对批次 |
| 5 已确认收入 | 核对是否已扣退款 | 暂空 |
| 6 经营毛利 | 第5行减第3至4行 | 暂空 |
| 实际税负率 | 待填 | 未知 |
| 税负变化合计 | 上述各行相加 | 待填 |"""
    result = business_reply_text([HumanMessage(_BATCH)], AIMessage(table))
    assert "第5行减第3至4行" not in result and "退款不重复扣" in result
    assert "税费金额" in result and "上述各行相加" not in result
    assert checked_copy(_BATCH, result) == result
    assert business_reply_text([HumanMessage("按原文照抄。" + _BATCH)], AIMessage(table)) == table
    assert business_reply_text([HumanMessage("核对库存差额。")], AIMessage(table)) == table


def test_rephrase_of_collection_check_cannot_promise_profit():
    prompt = "最后一问压成一句话。"
    msg = [HumanMessage(_BATCH), AIMessage("先看入账。"), HumanMessage(prompt)]
    unsafe = AIMessage("老板，下次来直接告诉您这场是赚是赔。")
    assert "逐笔核对" in business_reply_text(msg, unsafe)
    safe = AIMessage("不能直接判断盈亏，先核现金。")
    assert business_reply_text(msg, safe) == safe.text
    assert business_reply_text([HumanMessage(prompt)], unsafe) == unsafe.text
    other = HumanMessage(prompt, additional_kwargs={"customer_id": "another"})
    assert business_reply_text([*msg[:-1], other], unsafe) == unsafe.text


def test_sales_followup_does_not_invent_a_named_buyer():
    q = HumanMessage("给我一条会后微信。")
    draft = AIMessage("赵总，感谢今天一起试用。")
    assert (
        business_reply_text([HumanMessage("明天拜访老板。"), q], draft)
        == "您好，感谢今天一起试用。"
    )
    assert business_reply_text([HumanMessage("明天拜访赵总。"), q], draft) == draft.text
    assert business_reply_text([HumanMessage("按原文照抄一条会后微信。")], draft) == draft.text
    assert business_reply_text([q], AIMessage("您好，慢走。")) == "您好，慢走。"


def test_fallback_cannot_be_decided_later_than_promised_delivery():
    q = "先写一个内部讨论稿。"
    draft = (
        "第 4 个工作日前签证单到齐。第七个工作日交清单。若签证单到第八个工作日仍未齐，交付降级。"
    )
    assert "若签证单未按前述期限到齐" in checked_copy(q, draft)
    for good in (
        draft.replace("第八", "第四"),
        draft.replace("签证单到齐", "流水到齐"),
        draft.replace("第七", "第九"),
    ):
        assert checked_copy(q, good) == good


def test_recognized_income_is_not_the_bank_settlement_basis():
    table = """| 明细 | 计算 |
| --- | --- |
| 2 已确认收入 | 留空 |
| 7 银行到账 | 留空 |
| 8 已赚未收 | 第2行减第7行 |"""
    result = checked_copy(_BATCH, table)
    assert "待核销款项" in result and "代扣" in result and "第2行减第7行" not in result
    for keep in (table.replace("确认收入", "对账应收"), table.replace("第2行", "第9行")):
        assert checked_copy(_BATCH, keep) == keep


def test_possible_materials_and_informal_price_are_not_confirmed_terms():
    prompt = "能提供合同和发票，底价还未核，先写内部讨论稿。"
    draft = "| 已提供的合同和发票即可启动 |\n范围缩减，费用按第二档结算。"
    result = checked_copy(prompt, draft)
    assert "收到并核对合同和发票后可启动" in result and "双方确认" in result
    assert "已提供" not in result and "按第二档结算" not in result
    assert checked_copy(prompt, result) == result
    assert checked_copy(prompt + "合同已提交，已签约。", draft) == draft


@pytest.mark.parametrize(("requested", "paid"), [("五十二万", "十九万"), ("28万元", "16.9万元")])
def test_interview_cannot_set_a_cap_from_a_pending_application_or_one_bank(requested, paid):
    prompt = (
        f"初访退款，客服说系统申请约{requested}，几笔未过。出纳说银行上月转出{paid}，含前月的。"
    )
    text = f"有几笔未批，应退金额少于{requested}；款里有前期的，本批实付低于{paid}。"
    result = business_reply_text([HumanMessage(prompt)], AIMessage(text))
    assert "核实每笔申请" in result and "各渠道出款和收讫" in result
    assert checked_copy(prompt, result) == result
    for keep in (
        f"不能说应退金额少于{requested}。",
        f"本期银行实付低于{paid}。",
        f"不能认定：本批实付低于{paid}。",
        f"出纳说“本批实付低于{paid}”。",
        "本批实付不到6万。",
        "应退金额低于2万元。",
    ):
        assert checked_copy(prompt, keep) == keep
    for extra in ("按原文照抄。", "已核实全渠道付款。", "合同约定最高限额。"):
        assert business_reply_text([HumanMessage(prompt + extra)], AIMessage(text)) == text


def test_accepting_the_scope_does_not_authorize_fees():
    draft = "范围缩减，费用按第一档结算。"
    for q in (
        "范围已确认，费用未批，写内部讨论稿。",
        "工程合同已签，咨询费未批。先写内部比选稿。",
        "底价随口提过，范围已确认，写内部讨论稿。",
        "双方约定先看合同，费用待批，写内部讨论稿。",
    ):
        output = checked_copy(q, draft)
        assert "双方确认" in output and "第一档结算" not in output
        assert checked_copy(q, output) == output
    for q in (
        "本次咨询协议已签，双方约定缩小范围按第一档结算，写内部讨论稿。",
        "原报价未批，后经双方约定缩小范围按第一档结算。写内部讨论稿。",
        "费用未批，变更计价条款已生效，拟内部讨论稿。",
        "报价未批，现咨询费已确认，先出内部比选稿。",
    ):
        assert checked_copy(q, draft) == draft
    q = "费用未批，照抄以下内部讨论稿原文。"
    assert not copy_request([HumanMessage(q)])


def test_online_shop_coaching_separates_cash_timing_and_margin():
    question = "带新人拜访电商老板，准备利润问题和对应凭证。"
    messages = [HumanMessage(question)]
    reply = """| 老板会怎么问 | 核对材料 | 提醒 |
| --- | --- | --- |
| 这单赚了多少？ | 订单和运费，收入按结算单口径。 | 跨期回款会影响当期利润 |
| 客户何时付款？ | 银行流水 | 对批次 |"""
    result = checked_copy(copy_request(messages), reply)
    assert "出库成本" in result and "另核履约" in result and "按结算单口径" not in result
    assert result.count("出库成本") == 1 and checked_copy(question, result) == result
    assert checked_copy("只看银行流水", reply) == reply
    assert checked_copy(question, reply.replace("订单", "采购成本")).count("出库成本") == 0
    assert not copy_request([HumanMessage("原样引用：" + question)])


def test_sales_openings_complete_only_an_unambiguous_single_missing_role():
    prompt = "向代账老板、主管、经办、合伙人，各写微信和当面演示开场，给四行表。"
    table = """| 对象 | 微信开场 | 演示开场 |
| --- | --- | --- |
| 老板 | 您好 | 看一个例子 |
| 主管 | 您好 | 再看一个例子 |
| 一线经办 | 您好，上次被客户催了两遍的那张单，缺的是啥？ | 先看一个例子 |"""
    revised = checked_copy(copy_request([HumanMessage(prompt)]), table)
    history = [
        HumanMessage("新人总等主管，怎么演示？"),
        AIMessage("先对一笔业务。"),
        HumanMessage(prompt),
    ]
    assert checked_copy(copy_request(history), table) == revised
    assert revised.count("| 合伙人 |") == 1 and "催了两遍" not in revised
    assert checked_copy(prompt, revised) == revised
    for q in (
        prompt.replace("四行", "三行"),
        prompt.replace("合伙人", "经理"),
        prompt + "去掉主管",
    ):
        assert checked_copy(q, table) == table
    for other in (table.replace("主管", "老板"), table.replace("演示开场", "邮件")):
        assert checked_copy(prompt, other) == other


def test_meeting_deadline_is_not_a_promised_delivery_date():
    prompt = "股东会需要核对结果。能提供合同，交期未定，写内部讨论稿。"
    draft = "能在股东会前同时回答两项问题。排期依据未核。"
    checked = checked_copy(prompt, draft)
    assert "能在股东会前" not in checked and "核实" in checked
    assert checked_copy(prompt + "双方已确认工期。", draft) == draft
