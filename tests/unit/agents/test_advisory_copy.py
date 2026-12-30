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


def test_interview_account_is_not_an_audited_statement():
    q = "退款初访文字节选，售后说系统申请十八万元，出纳称银行转出中有前月的。"
    draft = "| 人员 | 证据来源 |\n|---|---|\n| 财务 | 银行流水 |\n| 售后 | 系统申请记录 |"
    adjusted = checked_copy(q, draft)
    assert adjusted.count("口述，待核") == 2
    assert checked_copy(q, adjusted) == adjusted
    for keep in ("已提供原件。", "已核对原件。"):
        assert checked_copy(q + keep, draft) == draft
    assert checked_copy(q, draft.replace("证据来源", "下一步要看")) == draft.replace(
        "证据来源", "下一步要看"
    )


_REVISION = "出纳补充，八万里有两万是前月申请，申请额为九万元，未提供其他渠道记录。能说多少没退？仅更新判断和查哪一笔。"


@pytest.mark.parametrize(
    "denial", ["款项都没支付", "至今没有实际转出", "尚未办理付款", "并无实际打款"]
)
def test_postposed_denial_is_not_a_payment(denial):
    from octop.infra.agents.threads.advisory_review import refund_update, settlement_note

    q = _REVISION.replace("出纳补充，", "出纳说").replace("，未提供", f"，{denial}，未提供")
    assert not refund_update(q)
    assert not settlement_note(q, refund=True)
    original = "不能据申请额认定实付。"
    assert business_reply_text([HumanMessage(q)], AIMessage(original)) == original


def test_refund_revision_keeps_cross_period_money_unmatched():
    raw = "申请额待查，不能报未退。"
    updated = business_reply_text([HumanMessage(_REVISION)], AIMessage(raw))
    assert "若所述80000元均已实际转出" in updated
    assert "60000元待逐笔匹配" in updated and "30000元只待解释" in updated
    assert "收款人到账凭据" in updated and "其他渠道" in updated
    assert checked_copy(_REVISION, updated) == updated
    for q in (
        _REVISION.replace("八万", "一万"),
        _REVISION + "另有现金一万。",
        _REVISION + "按原文照抄。",
        _REVISION.replace("未提供", "已提供"),
        _REVISION + "不要核其他渠道。",
    ):
        assert business_reply_text([HumanMessage(q)], AIMessage(raw)) == raw


def test_site_followup_requires_the_same_subject_and_history():
    first = HumanMessage("讨论退款能否延长账期。")
    prompt = "安排进场验收，原件不能带走。"
    raw = "| 顾问 | 按退款申请核审批、银行回单与核销 |\n\n给老板的两句话\n\n今天看了样本。账期还不能定。"
    thread = [first, HumanMessage(_REVISION), HumanMessage(prompt)]
    final = business_reply_text(thread, AIMessage(raw))
    assert "收款人到账凭据" in final and "多少钱没退" in final
    assert business_reply_text(thread, AIMessage(final)) == final
    for other in (
        HumanMessage(prompt, additional_kwargs={"customer_id": "b"}),
        HumanMessage("换客户。" + prompt),
    ):
        assert business_reply_text([*thread[:-1], other], AIMessage(raw)) == raw


def test_checkout_tables_accept_new_amounts_and_new_question_numbers():
    q = "只看第2问和第7问。同批平台应收9万元，本月到账7万元，5000元确认次月到账。两张测算表。"
    raw = "**第2问 利润**\n| 经营结果 | 收入净额再减退货 |\n\n**第7问 税负**\n| 原申报 | 备注 |"
    final = checked_copy(q, raw)
    assert "75000" in final and "15000" in final and "退货退款只冲减一次" in final
    assert "原申报 | 复核测算 | 变化" in final and "基数缺失或为零留空" in final
    assert final.count("\n| --- |") == 2 and "第2问" in final and "第7问" in final
    assert checked_copy(q, final) == final
    assert checked_copy(q.replace("第2问和第7问", "第7问和第2问"), raw).startswith("**第7问")
    for keep in (
        q + "已含次月款。",
        q + "另加明细。",
        q.replace("同批", "跨批"),
        q.replace("7万元", "10万元"),
        q.replace("两张", "一张"),
        q.replace("9万元", "9美元"),
    ):
        assert checked_copy(keep, raw) == raw


def test_short_closing_does_not_restart_a_settlement():
    for duration in ("30分钟", "半小时"):
        q = f"只剩{duration}，最后一问压成一句话"
        draft = "林老板，您先挑一家店，再挑一个月，下次再核。"
        messages = [HumanMessage(_BATCH), HumanMessage(q)]
        assert "逐笔核对" in business_reply_text(messages, AIMessage(draft))
        assert business_reply_text([HumanMessage(q)], AIMessage(draft)) == draft


def test_profit_witnesses_are_not_a_cash_timing_assumption():
    question = "电商首访，利润问题用哪些证据回答？"
    text = "| 问题 | 证据 |\n|---|---|\n| 跨期到账会影响当期利润吗？ | 合同 |"
    result = checked_copy(question, text)
    assert "跨期到账会影响当期利润吗" in result and "出库成本" in result and "工资" in result
    assert checked_copy(question, result) == result


def test_project_cutoff_does_not_end_at_suspension_or_reset_fees():
    q = "能提供合同，报价待批，写内部讨论稿，核对停工项目的回款。"
    draft = "核实截至停工日的收款。缺资料建议缩小范围。"
    final = checked_copy(q, draft)
    assert "含停工后" in final and "不自动改价" in final
    assert checked_copy(q, final) == final
    assert checked_copy(q + "已签约，核对截止日为停工日。", draft) == draft
    client = "写停工项目回款建议书正文。"
    assert "含停工后" in business_reply_text([HumanMessage(client)], AIMessage(draft))
    assert "费用" not in checked_copy(client, draft)


def test_pitch_card_addresses_unwillingness_to_pay_without_a_free_offer():
    q = "客户不肯为咨询付费，写内部报告话术卡。"
    raw = "| 功能 | 话术 | 演示 |\n|---|---|---|\n| 内部报告 | 客户掏钱是另一回事。 | 编一笔疑点核对。 |"
    output = checked_copy(q, raw)
    assert "不愿" in output and "内部报告" in output and "不收费" not in output
    assert checked_copy(q, output) == output
    assert checked_copy(q + "不提收费。", raw) == raw


def test_script_breaks_are_visible_text_not_html():
    q = HumanMessage("给我算税工具的五步面谈稿。")
    raw = "| 步骤 | 我说 |\n|---|---|\n| 第一步 | 请出题。<br />我来演。 |"
    assert "请出题。 我来演。" in business_reply_text([q], AIMessage(raw))
    assert business_reply_text([HumanMessage("按原文照抄。" + q.text)], AIMessage(raw)) == raw
    raw2 = "谢谢！下周请主管准备一套题。"
    msg = "只同意下周主管复看，给一条会后微信。"
    assert "准备" not in business_reply_text([HumanMessage(msg)], AIMessage(raw2))
    assert business_reply_text([HumanMessage(msg + "客户会准备模拟题。")], AIMessage(raw2)) == raw2


@pytest.mark.parametrize(
    "label",
    ["登记未支付", "计划付款", "记录尚未转出", "登记待付", "登记应付", "支付失败", "说已经退汇"],
)
def test_unpaid_is_never_treated_as_cash_paid(label):
    from octop.infra.agents.threads.advisory_review import refund_update, settlement_note

    q = f"申请额十万，出纳{label}七万里有三万是前月申请，未提供其他渠道记录。能说多少没退？仅更新判断和查哪一笔。"
    assert not refund_update(q)
    assert not settlement_note(q, refund=True)
    raw = "申请还待核，无法报未退。"
    assert business_reply_text([HumanMessage(q)], AIMessage(raw)) == raw


@pytest.mark.parametrize(
    "cutoff",
    [
        "双方已约定只算到停工为止",
        "仅对到停工，后续另核",
        "按合同以停工当天为界",
        "以停工当日为准",
        "截止到停工那天",
        "停工前的收款",
        "按已签合同约定",
        "停工时为限",
    ],
)
def test_explicit_cutoff_keeps_the_agreement(cutoff):
    q = f"{cutoff}，写停工项目回款建议书正文。"
    draft = "截至停工日的收款，以双方合同为依据。"
    assert business_reply_text([HumanMessage(q)], AIMessage(draft)) == draft


@pytest.mark.parametrize(
    "extra",
    [
        "写明责任人和日期",
        "保留现有签章栏",
        "要有经办人和凭证号",
        "另加备注",
        "须标注回单号",
        "另列一个字段",
    ],
)
def test_custom_requirements_survive_both_worksheets(extra):
    q = "同批平台应收9万元，本月到账7万元，5000元确认次月到账。做利润和税负两张测算表。"
    raw = "| 经营结果 | 商品成本 | 税负 | 原申报 | 复核 | " + extra + " |"
    assert checked_copy(q + extra, raw) == raw
    refund = "申请额九万，银行转出八万中有两万是前月申请，未提供其他渠道记录。能说多少没退？仅更新判断和查哪一笔。"
    raw_update = "申请额待核，不能报未退。" + extra
    assert checked_copy(refund + extra, raw_update) == raw_update


def test_restricted_advice_is_not_always_about_collecting_money():
    other = advisory_brief(
        "kxcz-tax-consulting-proposal", "只给老板薪酬咨询建议书正文。", followup=False
    )
    assert "逐笔回款表" not in other and "逐笔列合同依据" not in other


def test_site_evidence_needs_actual_approval_and_receipt():
    history = [
        HumanMessage("上月退款，涉及账期。"),
        HumanMessage(_REVISION),
        HumanMessage("进场验收，记录不能带走。"),
    ]
    raw = "| 顾问 | 查申请台账和流水与回单 |\n\n账期不能确定。"
    answer = business_reply_text(history, AIMessage(raw))
    assert "审批" in answer and "收款人到账凭据" in answer
    assert business_reply_text(history, AIMessage(answer)) == answer


def test_roleplay_preserves_the_demo_and_review_chain():
    messages = [
        HumanMessage("风险报告只供内部使用。"),
        HumanMessage("主管问标错谁负责，老板要把报告转发给客户，模拟对话，150字内。"),
    ]
    raw = "我对主管说：先记下来。\n我对老板说：这份内部报告不能外发。\n咱们编一笔采购再试。"
    final = business_reply_text(messages, AIMessage(raw))
    assert "退回更正" in final and "主管按原流程复核" in final
    assert "采购" in final and "不能外发" in final and len(final) <= 150
    assert business_reply_text(messages, AIMessage(final)) == final


def test_collection_scope_does_not_infer_an_extra_engagement():
    q = "仅同意三处停工项目的回款梳理，提供建议书正文。"
    draft = "您将提供项目合同与收款记录，我们收到后核查。交付回款对照表及一份签证影响清单。任选一笔回查一致即视为通过。"
    fixed = checked_copy(q, draft)
    assert "签证影响清单" not in fixed and "逐项核实" in fixed and "您将提供" not in fixed
    assert checked_copy(q, fixed) == fixed
    for keep in (q + "另附签证影响清单。", q + "已约定抽查验收。", q.replace("仅同意", "拟议")):
        assert checked_copy(keep, draft) == draft


def test_role_count_and_unconfirmed_capacity_in_internal_proposal():
    q = "为项目核查写内部比选稿。"
    draft = "按三个岗位分头核对。排期待核，七个工作日内无法完成跟踪。\n| 岗位 | 责任 |\n|---|---|\n| 财务 | 复核 |"
    result = checked_copy(q, draft)
    assert "三个岗位" not in result and "能否完成跟踪" in result
    assert checked_copy(q + "岗位已明确，已确认排期。", draft) == draft
