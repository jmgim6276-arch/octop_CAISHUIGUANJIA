"""Advisory calculations must follow evidence, not a particular case's figures."""

import pytest

from octop.infra.agents.threads.advisory_review import is_advisory_question, review_advisory

CAPACITY = (
    "有4家，单价1300元，经办需4小时，每小时100元，主管复核1.5小时，每小时200元，"
    "取数费60元，主管剩余4小时。工作量和单价一致。"
    "请算能排几家、余量、少排的店对应多少报价、还缺几小时，给建议。"
)
SALES = (
    "客户现在每月付900元，我方报价1100元。预计每月节省4小时，客户确认每小时价值80元。"
    "请分析时间价值与净价值，拟写两句回应草稿和下次跟进问题。结论先行。"
)
PHASES = (
    "共24份资料，第一阶段8份，其余归第二阶段。每日核对4份，依次进行。"
    "固定服务费3000元，第一阶段验收后收40%，第二阶段验收后收60%。"
    "列出工期、交付物、验收标准、收款和合计。"
)
EQUAL = PHASES.replace("8份", "12份").replace("40%", "50%").replace("60%", "50%")


def test_capacity_does_not_treat_postponement_as_a_loss_or_commit_to_delivery():
    draft = "只能放弃其余2家，锁定1080元净利润。"
    result = review_advisory(CAPACITY, draft)
    assert is_advisory_question(CAPACITY)
    assert result.startswith("按现有主管复核工时，最多排2家")
    assert all(v in result for v in ("760元", "540元", "1080元", "2600元", "还缺2小时"))
    assert "确认" in result and "价差" in result
    assert not any(v in result for v in ("净利润", "锁定", "放弃", "下月"))
    assert result == review_advisory(CAPACITY, result)


def test_sales_uses_breakeven_not_forecast_and_leads_with_estimated_net():
    draft = "实际节省不足4小时即转负。"
    result = review_advisory(SALES, draft)
    assert is_advisory_question(SALES)
    assert result.startswith("新方案每月预计净价值为120元")
    assert all(v in result for v in ("320元", "200元", "2.5小时"))
    response, followup = result.split("**回应草稿**")[1].split("**下次跟进**")
    assert response.count("。") == 2 and followup.count("？") == 1
    assert "客户确认节省" not in result and "不足4小时" not in result
    assert result == review_advisory(SALES, result)


def test_sales_delayed_lead_handles_negative_value_and_fractional_break_even():
    question = SALES.replace("80元", "30元").replace("两句", "2句")
    result = review_advisory(question, "## 计算结果\n先列数字。")
    assert result.startswith("新方案每月预计净价值为-80元")
    assert "约为6.67小时" in result


@pytest.mark.parametrize(
    ("question", "draft", "relation", "expected"),
    [
        (EQUAL, "第二阶段单位收益低于第一阶段。", "相同", ("12份", "3天", "1500元")),
        (PHASES, "两阶段单份成本一样。", "第一阶段较高", ("8份", "16份", "1200元", "1800元")),
        (PHASES.replace("8份", "16份"), "两阶段每份服务费一致。", "第二阶段较高", ("4天", "2天")),
    ],
)
def test_fee_per_unit_is_neither_cost_nor_an_invitation_to_change_payment(
    question, draft, relation, expected
):
    result = review_advisory(question, draft)
    assert is_advisory_question(question)
    assert "两阶段每份对应的服务费" + relation in result
    assert all(v in result for v in (*expected, "6天", "3000元", "验收后收款", "交付物"))
    assert "成本" not in result and "调整" not in result
    assert review_advisory(question, result) == result


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        (CAPACITY, "少排并不代表损失，不能保证下月交付。"),
        (SALES, "实际节省不足2.5小时即转负。可先观察连续几次的实际耗时。"),
        (PHASES, "第一阶段每份服务费高于第二阶段，仍按约定验收。"),
        (PHASES, "原文包含错误，单位成本未知。"),
        (EQUAL, "两阶段单位服务费一致。"),
        (SALES, "~~~\n实际节省不足4小时即转负。"),
        (CAPACITY, ""),
    ],
)
def test_verified_or_protected_answer_unchanged(question, answer):
    assert review_advisory(question, answer) == answer


@pytest.mark.parametrize(
    "question",
    [
        "请逐字保留。" + CAPACITY,
        "只修标点。" + PHASES,
        "以下是原稿，请排版。" + SALES,
        CAPACITY + "另有700元共用开支。",
        CAPACITY.replace("单价一致", "单价不同"),
        CAPACITY.replace("1.5小时", "0小时"),
        CAPACITY.replace("有4家", "有4.5家"),
        CAPACITY.replace("取数费60元", "取数费另议"),
        SALES.replace("客户确认", "我们估计"),
        SALES.replace("1100元", "1100美元"),
        SALES.replace("80元", "0元"),
        SALES + "字数不超过60字。",
        PHASES.replace("60%", "55%"),
        PHASES.replace("4份，依次", "5份，依次"),
        PHASES.replace("依次", "并行"),
        PHASES + "期间另等客户确认。",
        "两阶段的单位成本是多少？",
    ],
)
def test_skip_incomplete_conflicting_or_alternative_requests(question):
    draft = "计算结果\n只能放弃，实际节省不足4小时即转负，单位成本相同。"
    assert not is_advisory_question(question)
    assert review_advisory(question, draft) == draft


def test_no_other_payment_records_is_not_a_denial_of_the_transfer():
    from octop.infra.agents.threads.advisory_review import refund_update, settlement_note

    base = "申请额二十万，出纳补充，十八万中有三万是前月申请，"
    end = "。能说多少没退？只更新判断和最该核的一笔。"
    for missing in ("没给别的付款渠道记录", "未提供其他支付渠道明细", "没有出示其他出款渠道凭证"):
        q = base + missing + end
        assert "150000待匹配" in settlement_note(q, refund=True)
        assert "50000元只待解释" in refund_update(q)
        for negative in (
            "并未实际付款",
            "没有转出",
            "未完成支付",
            "尚未实际打款",
            "出纳未给客户付款",
        ):
            denied = base + missing + "，" + negative + end
            assert not settlement_note(denied, refund=True)
            assert not refund_update(denied)
