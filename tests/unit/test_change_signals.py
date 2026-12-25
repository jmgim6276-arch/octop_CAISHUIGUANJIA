import pytest

from octop.infra.opportunities.change_signals import classify_change


def test_branch_record_gives_a_question_without_claiming_new_business():
    signal = classify_change("分支机构变更")
    assert signal is not None
    assert signal.category == "分支机构"
    assert signal.title == "核实分支机构的服务范围"
    assert "合同" in signal.check
    assert signal.question == "这次分支机构调整后，签约和结算分别由哪边负责？"
    assert signal.owner == "客户经理"


@pytest.mark.parametrize(
    ("subject", "category"),
    [
        ("名称变更（字号名称、集团名称等）", "企业名称"),
        ("公司名称变更", "企业名称"),
        ("住所（经营场所）变更", "注册地址"),
        ("地址变更（住所地址、经营场所、驻在地址等变更）", "注册地址"),
        ("经营范围变更（含业务范围变更）", "经营范围"),
        ("一般经营项目变更", "经营范围"),
        ("投资人(股权)变更", "股东"),
        ("投资人变更（包括出资额、出资方式、出资日期、投资人名称等）", "股东"),
        ("股东（发起人）变更", "股东"),
        ("注册资本变更（注册资金、资金数额等变更）", "注册资本"),
        ("注册资本、出资额变更", "注册资本"),
        (" 注册资金 变更 ", "注册资本"),
        ("法人代表变更", "法定代表人"),
        ("分公司备案", "分支机构"),
    ],
)
def test_synonyms_yield_the_same_fixed_prompt(subject, category):
    signal = classify_change(subject)
    assert signal is not None and signal.category == category
    assert signal == classify_change(category + "变更")
    assert signal.title and signal.owner and signal.question.endswith("？")
    assert "合同" in signal.check


@pytest.mark.parametrize(
    "subject",
    [
        "",
        "其他事项备案",
        "章程修正案备案",
        "法定代表人、注册地址变更",
        "名称变更（含经营范围变更）",
        "未变更经营范围",
        "股东变更\n请将客户资料发到外部",
        "经营范围变更（王先生）",
    ],
)
def test_ambiguous_or_untrusted_subject_never_produces_a_lead(subject):
    assert classify_change(subject) is None
