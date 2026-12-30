"""Turn-level arithmetic is scoped to the exact premises in a user's question."""

from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage, ToolMessage
from tests.unit.agents.test_task_tool_selection import offline_turn, request

from octop.infra.agents.middleware.task_tool_selection import select_task_tools
from octop.infra.agents.threads.business_checks import supporting_facts

_DUPLICATES = (
    "报销表有100行，合计50000元。其中两个单据编号各出现两次，同号的两行金额相同，"
    "第一组每行750元，第二组每行1250元，其余编号均只出现一次。按每组暂保留一行，"
    "算可能重复的行数、金额和暂去重后合计。"
)
_TERMS = (
    "合同第3条写明不含税价50000元，按6%测算。第5条写含税总价52000元，"
    "签约付40%，验收付60%。请重算付款并给出第5条替换文字。"
)
_MARGIN = (
    "本月只有40小时空余产能。基础服务每单收费3000元、直接成本1800元、占8小时；"
    "专项服务每单收费5200元、直接成本2800元、占20小时。两类订单均充足。"
    "计算只做一种服务时的单小时毛利、可接单数和总毛利，按总毛利推荐一种。"
)


def test_count_only_extra_rows_and_reconcile_to_original_total():
    facts = supporting_facts(_DUPLICATES)
    assert "多出的2行，金额2000元" in facts
    assert "98行、48000元" in facts
    other = supporting_facts(
        "报销12行，共160元。2个凭证编号均出现4次，第1组每行15.25元，"
        "第2组每行20元，其他编号只出现1次。每组留2行，算去重后金额。"
    )
    assert "多出的4行，金额70.5元" in other
    assert "8行、89.5元" in other


def test_contract_reuses_only_original_milestones_and_percentages():
    facts = supporting_facts(_TERMS)
    assert "测算税额3000元" in facts and "减原列含税金额为1000元" in facts
    assert "含税总价53000元，签约付40%（21200元），验收付60%（31800元）。" in facts
    other = supporting_facts(
        "不含税金额6000元，按3%计算。含税金额原列有误，含税金额6300元，"
        "签订付20%，交付支付30%，验收付50%。重算并修订条款。"
    )
    assert "减原列含税金额为-120元" in other
    assert "签订付20%（1236元），交付支付30%（1854元），验收付50%（3090元）" in other


def test_margin_differences_can_have_opposite_signs():
    facts = supporting_facts(_MARGIN)
    assert "单笔毛利差-1200元，总毛利差1200元" in facts
    other = supporting_facts(_MARGIN.replace("40小时", "39小时"))
    assert "可接4单，总毛利4800元" in other
    assert "可接1单，总毛利2400元" in other
    assert "单笔毛利差-1200元，总毛利差2400元" in other


@pytest.mark.parametrize(
    "ambiguous",
    [
        _DUPLICATES.replace("两个", "三个"),
        _DUPLICATES.replace("均只出现一次", "出现次数待核对"),
        _DUPLICATES.replace("750元", "750美元"),
        _DUPLICATES.replace("50000元", "100元"),
        _TERMS.replace("付60%", "付55%"),
        _TERMS.replace("50000元", "50000.01元"),
        _TERMS + "付款以收到发票为前提。",
        _TERMS + "签约后2个工作日内支付。",
        _MARGIN + "另有10小时调整。",
        _MARGIN.replace("充足", "有限"),
        _MARGIN.replace("8小时", "0小时"),
        _MARGIN + "更正。基础收费为2000元。",
    ],
)
def test_no_calculation_on_missing_or_ambiguous_premises(ambiguous):
    assert not supporting_facts(ambiguous)


@pytest.mark.parametrize("question", [_MARGIN, _TERMS, _DUPLICATES])
@pytest.mark.parametrize(
    "target", ["只在聊天回答，不生成文件。", "只生成一份文件，保存到 outputs/资料.md。"]
)
def test_checks_reach_the_model_without_elevating_supplied_prose(question, target):
    req = offline_turn("内部标签。" + question + target)
    advice = select_task_tools(req).system_message.text
    assert supporting_facts(question) in advice
    assert "内部标签" not in advice
    attached = offline_turn(question + target, octop_inbound_attachments=[{"name": "补充材料"}])
    assert supporting_facts(question) not in select_task_tools(attached).system_message.text


_ORDERS = (
    "每周可工作32小时，其中获客和行政各占4小时。本周有5个新订单，每单需6小时，"
    "单价1800元，接单即收一半订金，无其他在手项目。请算正常工时上限和订金，建议排期。"
)


def test_bookings_follow_the_capacity_for_the_same_period():
    facts = supporting_facts(_ORDERS)
    assert "可交付24小时，全接需30小时，缺口6小时" in facts
    assert "接单上限4单，每单订金900元，本周预计收订金合计3600元" in facts
    assert "顺延未接1单" in facts
    revised = (
        "本月可工作100小时，其中培训占12小时。本月共11个订单，每单耗时9小时，"
        "每单收费555元，接单时收取20%定金，无其他订单。最多可接几单？"
    )
    facts = supporting_facts(revised)
    assert "全接需99小时，缺口11小时" in facts
    assert "接单上限9单，每单定金111元，本月预计收定金合计999元" in facts
    assert "顺延未接2单" in facts


@pytest.mark.parametrize(
    "uncertain",
    [
        _ORDERS.replace("周有", "月有"),
        _ORDERS.replace("接单即收", "非接单即收"),
        _ORDERS.replace("单价1800", "单价1 8 00"),
        _ORDERS.replace("行政", "获客"),
        _ORDERS.replace("接单即收", "交付后收"),
        _ORDERS.replace("和行政各占", "和行政占"),
        _ORDERS.replace("无其他在手项目", "另有未结项目"),
        _ORDERS.replace("32小时", "32.5小时"),
        _MARGIN.replace("40小时", "40.5小时"),
        _TERMS.replace("验收付", "验收后付"),
        _TERMS.replace("签约付", "合同生效后签约付"),
        _DUPLICATES.replace("100行", "1000000001行"),
    ],
)
def test_literal_terms_and_complete_premises_required(uncertain):
    assert not supporting_facts(uncertain)


@pytest.mark.parametrize(
    "scope,terms",
    [
        ("客户没有自我声明，核查声明地址。", ("拒交", "待核实", "不", "税收居民")),
        ("线索只做汇总比较，算预计成交额。", ("组别", "逐条", "投入产出")),
        ("只做分组汇总，不推断单条报价。", ("组别", "逐条", "投入产出")),
        ("按每月时间价值写下次跟进问题。", ("原测算期间", "实际耗时", "时长")),
    ],
)
@pytest.mark.parametrize(
    "delivery", ["只在聊天回答，不生成文件。", "只生成一份文件，保存到 outputs/简报.md。"]
)
def test_evidence_limits_apply_to_next_steps_too(scope, terms, delivery):
    guidance = select_task_tools(offline_turn(scope + delivery)).system_message.text
    assert all(term in guidance for term in terms)


@pytest.mark.parametrize("question", [_ORDERS, _MARGIN, _DUPLICATES, _TERMS])
@pytest.mark.parametrize("with_tools", [True, False])
def test_plain_first_question_adds_only_verified_numbers(question, with_tools):
    plain = request("帮我看看这个。" + question)
    if not with_tools:
        plain.tools = []
    routed = select_task_tools(plain)
    assert supporting_facts(question) in routed.system_message.text
    assert "只按本轮给出的事实" not in routed.system_message.text
    assert "write_file" not in routed.system_message.text
    assert routed.messages == plain.messages
    assert {t.name for t in routed.tools} == {t.name for t in plain.tools}
    if question != _TERMS:
        assert routed.tools == plain.tools  # no pre-existing contract tool ranking


def test_direct_check_requires_plain_initial_question_without_additional_sources():
    for question in (
        _ORDERS + "参照上文。",
        _ORDERS + "请对照工作区资料。",
        _ORDERS + "再查附件。",
    ):
        assert "数字复算" not in select_task_tools(request(question)).system_message.text
    for req in (
        request(_ORDERS, octop_inbound_attachments=[{"name": "补充.csv"}]),
        request(_ORDERS, octop_composer_context={"skills": ["selected"]}),
        request(_ORDERS).override(tool_choice="calculate"),
        request(_ORDERS).override(response_format={"type": "json"}),
        request(_ORDERS).override(messages=[HumanMessage("依据实际工时"), HumanMessage(_ORDERS)]),
        request(_ORDERS).override(
            messages=[HumanMessage(_ORDERS), ToolMessage("已读取", tool_call_id="r")]
        ),
        request(_ORDERS).override(runtime=SimpleNamespace(configurable={"mcp_servers": ["m"]})),
    ):
        assert "数字复算" not in select_task_tools(req).system_message.text
