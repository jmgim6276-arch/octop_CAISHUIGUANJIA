"""Convert an untrusted registration change title into a fixed follow-up prompt."""

from dataclasses import dataclass
from unicodedata import normalize


@dataclass(frozen=True)
class ChangeSignal:
    category: str
    title: str
    check: str
    question: str
    owner: str


_SIGNALS = (
    (
        ("分公司", "分公司备案", "分支机构备案", "分支机构登记"),
        ChangeSignal(
            "分支机构",
            "核实分支机构的服务范围",
            "核对现有合同是否涵盖分支机构的核算和交接。",
            "这次分支机构调整后，签约和结算分别由哪边负责？",
            "客户经理",
        ),
    ),
    (
        (
            "名称",
            "公司名称",
            "名称变更(字号名称、集团名称等)",
            "名称变更(字号名称、集团名称等变更)",
        ),
        ChangeSignal(
            "企业名称",
            "核对开票资料和合同抬头",
            "先核对服务合同，再确认需要同步名称的资料。",
            "新名称从什么时候开始用于合同和开票，哪些往来单位还需要通知？",
            "客户经理",
        ),
    ),
    (
        (
            "住所",
            "地址",
            "经营场所",
            "住所地址",
            "企业住所",
            "住所(经营场所)",
            "地址变更(住所地址、经营场所、驻在地址等变更)",
        ),
        ChangeSignal(
            "注册地址",
            "核对登记地址和实际经营地点",
            "核实是否迁址，按服务合同确认资料更新分工。",
            "这次只调整了登记地址，还是办公或收件地点也有变化？",
            "客户经理",
        ),
    ),
    (
        ("经营范围变更(含业务范围变更)", "经营范围(业务范围)", "一般经营项目", "许可经营项目"),
        ChangeSignal(
            "经营范围",
            "核实业务和核算方式是否调整",
            "核对实际开展的业务及服务合同覆盖的核算范围。",
            "这次调整的业务已经开始签约或收付款了吗？",
            "主办会计",
        ),
    ),
    (
        (
            "股东(发起人)",
            "投资人",
            "投资人(股权)",
            "股权",
            "股东信息",
            "投资人变更(包括出资额、出资方式、出资日期、投资人名称等)",
        ),
        ChangeSignal(
            "股东",
            "核对股东登记和出资资料",
            "先确认具体调整事项，再核对合同内已提供的服务。",
            "这次登记涉及股东增减、出资安排，还是只更新了股东资料？",
            "业务顾问",
        ),
    ),
    (
        ("注册资金", "注册资本(金)", "注册资本、出资额", "注册资本变更(注册资金、资金数额等变更)"),
        ChangeSignal(
            "注册资本",
            "核对出资安排和账务资料",
            "对照合同确认工作范围，分别核对认缴安排和实际到账记录。",
            "这次调整涉及出资计划还是实际缴款，有需要我们核对的凭证吗？",
            "主办会计",
        ),
    ),
    (
        ("法人代表", "法定代表人姓名", "法定代表人信息"),
        ChangeSignal(
            "法定代表人",
            "确认签署权限和经办交接",
            "核实合同约定的对接人及授权资料是否需要更新。",
            "这次调整后，合同签署、资料交接和日常确认分别由谁负责？",
            "客户经理",
        ),
    ),
)


def classify_change(subject: str) -> ChangeSignal | None:
    """Match complete registry labels only, including known explanatory suffixes."""
    if len(subject) > 128:
        return None
    label = "".join(normalize("NFKC", subject).split()).removesuffix("变更")
    for aliases, signal in _SIGNALS:
        if label == signal.category or label in aliases:
            return signal
    return None
