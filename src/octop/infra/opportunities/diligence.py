"""One approved company, one page per selected 0068 section, no provider fallback."""

from __future__ import annotations

from datetime import date
from typing import Any

from .change_signals import ChangeSignal
from .qxy_insight import SECTIONS, inspect_section
from .qxy_open import QxyOpen
from .registry import identify, needs_manual_check
from .rules import Item, scoped_id
from .workbook import LedgerError

# A public record prompts a conversation. It cannot establish a need, liability or sale.
_SIGNALS = (
    (
        {"shareholders", "pledges", "freezes"},
        ChangeSignal(
            "出资与股权",
            "核对出资与股权资料",
            "对照章程、出资凭据和股权限制解除记录。",
            "最近有出资、股权转让或融资安排需要一起核对吗？",
            "业务顾问",
        ),
    ),
    (
        {"branches", "investments", "executives"},
        ChangeSignal(
            "关联经营",
            "确认关联企业和分支的服务范围",
            "区分登记关系和实际控制，核对独立核算、往来与服务合同。",
            "哪些主体已经有实际业务，核算和结算分别由谁负责？",
            "主办会计",
        ),
    ),
    (
        {"abnormal", "serious", "penalties"},
        ChangeSignal(
            "经营公示",
            "复核公示事项的处理进展",
            "先查原公示、移出或修复记录，不据历史记录认定当前异常。",
            "这些事项是否已处理，有可核对的最新公示吗？",
            "业务顾问",
        ),
    ),
    (
        {"tax_illegal", "tax_abnormal", "tax_arrears"},
        ChangeSignal(
            "涉税公示",
            "核对税务公示与办理回执",
            "由专业人员核对税种、所属期、补缴或解除记录，勿据此直接认定欠税。",
            "相关期间是否已有处理回执，需要协助核对吗？",
            "税务顾问",
        ),
    ),
    (
        {"judgments", "cases", "hearings", "dishonest", "execution", "restricted"},
        ChangeSignal(
            "司法公示",
            "核实案件角色及履行情况",
            "核对原文、主体角色与后续进展，再评估应收款或履约影响。",
            "这些案件中哪些仍影响合同履行或回款？",
            "业务顾问",
        ),
    ),
    (
        {"licenses", "certificates", "bids"},
        ChangeSignal(
            "资质与项目",
            "核对资质期限及项目进度",
            "区分投标、成交和实际履约，核对证照有效期与项目台账。",
            "近期有哪些续证、签约或项目结算计划？",
            "客户经理",
        ),
    ),
    (
        {"patents", "patent_status", "trademarks", "copyrights"},
        ChangeSignal(
            "知识产权",
            "核对研发和权属资料",
            "核实权属、项目立项及费用归集，不凭登记记录判定优惠资格。",
            "哪些成果来自本企业研发，相关项目是否已建立辅助账？",
            "主办会计",
        ),
    ),
)
_BY_SECTION = {key: signal for keys, signal in _SIGNALS for key in keys}


def _check(cid: str, name: str, key: str, total: int, observed: str) -> Item | None:
    signal = _BY_SECTION.get(key)
    if not signal or total == 0:
        return None
    token = scoped_id("qxy-0068", f"{name}\x00{key}")
    return {
        "id": scoped_id(cid, token),
        "customer_id": cid,
        "company": name,
        "kind": "verification",
        "category": signal.category,
        "title": signal.title,
        "period": observed,
        "reason": f"{observed} 查询，{SECTIONS[key]}返回计数为 {total}，须核对覆盖范围、原件与当前状态。",
        "suggested_owner": signal.owner,
        "action": signal.check,
        "question": signal.question,
        "owner": signal.owner,
        "status": "待核实",
        "score": 0,
        "next_date": "",
        "note": "",
        "source": f"企享云 0068 · {SECTIONS[key]}",
        "_registry": "qxy-open",
        "_observed": observed,
        "_base": 0,
        "_expires": "",
        "_review": "",
        "_signal": token,
    }


def diligence(
    client: QxyOpen, company: str, sections: list[str], customer_id: str, expected_code: str
) -> dict[str, Any]:
    if (
        not 1 <= len(sections) <= 5
        or len(set(sections)) != len(sections)
        or any(key not in SECTIONS for key in sections)
    ):
        raise LedgerError("从 public_sources 返回的尽调项目中选择 1 至 5 个不同项目。")
    basic, code = identify(client, company, expected_code)
    observed = date.today().isoformat()
    report: dict[str, Any] = {
        "source": "企享云 0068 · 企业尽调",
        "company": basic["name"],
        "registration_status": basic["status"],
        "founded": basic["founded"],
        "code_tail": code[-4:],
        "queried_on": observed,
        "sections": {},
        "items": [],
        "complete": False,
        "note": "仅核对所选项目的首屏记录。无记录不代表无风险。登记状态未提供时须另核。",
    }
    if needs_manual_check(basic):
        report["note"] = "登记状态需人工核实，未查询分项。"
        return report
    for index, key in enumerate(sections):
        try:
            result = inspect_section(client, code, key)
        except LedgerError as exc:
            report["sections"][key] = {"title": SECTIONS[key], "complete": False, "error": str(exc)}
            report["not_requested"] = sections[index + 1 :]
            report["note"] = "查询中断，未取得的项目不可当作零记录。请核对调用记录和权限。"
            return report
        report["sections"][key] = {"title": SECTIONS[key], **result}
        check = _check(customer_id, basic["name"], key, result["total"], observed)
        if check:
            report["items"].append(check)
    report["complete"] = all(section["complete"] for section in report["sections"].values())
    return report
