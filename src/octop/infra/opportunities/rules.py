"""Local opportunity rules. No LLM, network, uploaded file or customer archive access."""

from __future__ import annotations

import hashlib
import math
import re
from datetime import date
from typing import Any

from .change_signals import classify_change
from .workbook import CHECKS, DILIGENCE, PRODUCTS, REVIEWS, STAGES, LedgerError, Row, Tables

CLOSED = frozenset(("成交", "失单", "排除", "已办理", "已解除", "正常解释"))
CONFIRMED = frozenset(("已确认", "方案沟通", "报价"))
MAX_ITEMS = 5000
type Item = dict[str, Any]


def date_field(value: str) -> str:
    if not value:
        return ""
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise LedgerError("日期填写有误，请使用 YYYY-MM-DD 格式。") from None


def priority(item: Item, today: date) -> None:
    if item["status"] == "暂停" and item["next_date"] <= today.isoformat():
        item["status"] = "待核实"
    active = item["status"] not in CLOSED | {"暂停", "待补资料"}
    item["score"] = (
        item["_base"] + (30 if item["status"] in CONFIRMED else 15)
        if item["kind"] == "sales" and active
        else 0
    )


def _account_signals(row: Row) -> list[tuple[str, str, str]]:
    # Keep the facts needed for a follow-up only. The figures never leave this function.
    values: dict[str, float] = {}
    for field in (
        "收入",
        "上期收入",
        "经营现金流",
        "上期经营现金流",
        "应收",
        "一年以上应收",
        "研发投入",
        "存货周转率",
        "上期周转率",
        "股东借款余额",
    ):
        if raw := row[field]:
            if not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", raw):
                raise ValueError
            amount = float(raw.replace(",", ""))
            if not math.isfinite(amount):
                raise ValueError
            values[field] = amount
    signals = []
    if (
        {"收入", "上期收入", "经营现金流", "上期经营现金流"} <= values.keys()
        and values["收入"] > values["上期收入"]
        and max(values["经营现金流"], values["上期经营现金流"]) < 0
    ):
        signals.append(
            ("现金流", "收入增长但两期经营现金流为负", "核实季节性垫款、回款周期和到期债务。")
        )
    if (
        {"收入", "应收", "一年以上应收"} <= values.keys()
        and values["收入"] > 0
        and values["应收"] > values["收入"] * 0.3
        and values["一年以上应收"] > 0
    ):
        signals.append(
            (
                "应收",
                "应收超过本期收入的 30%，且存在一年以上应收",
                "阈值仅作筛选，核实行业账期和期后回款。",
            )
        )
    if values.get("研发投入", 0) > 0 and row["辅助账"] == "无":
        signals.append(("研发", "有研发投入且未建立辅助账", "核实项目立项、工时和费用归集记录。"))
    if {"存货周转率", "上期周转率"} <= values.keys() and 0 <= values["存货周转率"] < values[
        "上期周转率"
    ] * 0.7:
        signals.append(("库存", "存货周转率下降超过 30%", "核实季节性备货、积压库存与盘点记录。"))
    if values.get("股东借款余额", 0) > 0:
        signals.append(("往来", "存在股东借款余额", "核实资金用途、期限和还款安排。"))
    return signals


def _key(*parts: str) -> str:
    return hashlib.sha256("\x00".join(parts).encode()).hexdigest()[:32]


def scoped_id(customer_id: str, signal: str) -> str:
    return _key(customer_id, signal)


def reviewer(value: str) -> str:
    return "" if value.strip() in {"待分配", "未分配", "待确认", "无"} else value.strip()


def _period(value: str) -> bool:
    return bool(re.fullmatch(r"\d{4}(?:-(?:0[1-9]|1[0-2]))?", value))


def change_check(row: Row, customer_id: str, today: date) -> Item | None:
    """Project one sourced event to a check. Never store supplier text as an instruction."""
    signal = classify_change(row["变更事项"])
    try:
        changed = date.fromisoformat(row["变更日期"])
    except ValueError:
        return None
    before, after = row["变更前"], row["变更后"]
    if (
        not signal
        or not row["资料来源"]
        or changed > today
        or not before
        or not after
        or before == after
    ):
        return None
    company = row["企业全称"]
    token = _key(
        "registration",
        "" if customer_id else row["客户编号"],
        company,
        changed.isoformat(),
        signal.category,
        before,
        after,
    )
    return {
        "id": scoped_id(customer_id, token),
        "customer_id": customer_id,
        "company": company,
        "kind": "verification",
        "category": signal.category,
        "title": signal.title,
        "period": changed.isoformat(),
        "reason": f"{changed.isoformat()} 有{signal.category}变更记录。",
        "action": signal.check,
        "question": signal.question,
        "owner": signal.owner,
        "status": "待核实",
        "score": 0,
        "next_date": "",
        "note": "",
        "_base": 0,
        "_expires": "",
        "_review": "",
        "_signal": token,
    }


class Scanner:
    """A single import. All source rows are discarded before returning to the caller."""

    def __init__(self, tables: Tables, customer_id: str, today: date, issues: list[str]):
        self.tables = tables
        self.customer_id = customer_id
        self.today = today
        self.issues = issues
        self.items: dict[str, Item] = {}
        self.products = {r["类别"]: r for r in tables["产品库"]}
        if len(self.products) != len(tables["产品库"]):
            raise LedgerError("产品库类别重复，请每类只保留一行。")
        self.followup = {r["商机编号"]: r for r in tables["跟进"]}
        self.checked: set[tuple[str, str, str, str]] = set()

    def _put(self, item: Item, client: Row, *parts: str) -> str:
        # A bound workbook has one customer. Its local row code can change on re-export.
        # Keep protected signals tied to their original legal name even after a merge.
        code = "" if self.customer_id else client["客户编号"]
        company = client["企业全称"] if not self.customer_id or item["_expires"] else ""
        item["_signal"] = _key(code, company, item["kind"], *parts)
        token = item["id"] = scoped_id(self.customer_id, item["_signal"])
        if token in self.items:
            raise LedgerError("请先合并同一客户、期间和事项的重复记录。")
        if len(self.items) >= MAX_ITEMS:
            raise LedgerError("本批事项超过 5000 条，请分批扫描。")
        priority(item, self.today)
        self.items[token] = item
        return token

    def _lead(
        self,
        client: Row,
        category: str,
        reason: str,
        action: str,
        *,
        key: str = "",
        deadline: str = "",
        source: Row | None = None,
        review_id: str = "",
    ) -> None:
        company, cid = client["企业全称"], client["客户编号"]
        product = self.products.get(category, {})
        label = product.get("产品") or PRODUCTS[category]
        purchased = {s.strip() for s in re.split("[、,，;；]", client["已购服务"])}
        kind = "service" if purchased.intersection((label, category)) else "sales"
        entry = self.followup.get(f"{cid}|{category}|{key}", {})
        status = entry.get("状态") or "待核实"
        if status not in STAGES or (status == "暂停" and not entry.get("下次跟进")):
            raise LedgerError("跟进状态无效，暂停时请填写恢复日期。")
        due = date_field(entry.get("下次跟进") or client["下次跟进"] or deadline)
        urgent = 0
        if deadline:
            urgent = 25 if (date.fromisoformat(deadline) - self.today).days <= 7 else 15
        base = (
            urgent
            + (20 if source else 10)
            + (15 if product.get("产品") else 0)
            + (10 if "决策者" in client["决策角色"].split("、") else 0)
        )
        self._put(
            {
                "customer_id": self.customer_id,
                "company": company,
                "kind": kind,
                "title": label,
                "reason": reason,
                "action": ("已购服务，请按合同核实履约。" if kind == "service" else "") + action,
                "status": status,
                "owner": entry.get("负责人") or product.get("负责人") or "待分配",
                "next_date": due,
                "note": entry.get("备注", ""),
                "period": source["期间"] if source else "",
                "_base": base,
                "_expires": source["授权到期"] if source else "",
                "_review": review_id,
            },
            client,
            category,
            key or reason,
            self.items[review_id]["_signal"] if review_id else "",
        )

    def _public(self, client: Row) -> None:
        for field, kind, ask in (
            ("经营变化", "经营", "确认业务变化是否带来新的核算工作。"),
            ("关联动态", "关联", "核实关联交易及独立核算需求。"),
            ("出海动态", "跨境", "核实实际交易主体和收款方式。"),
        ):
            if client[field] and client["资料来源"]:
                self._lead(client, kind, client[field], ask)
        if not client["资料来源"] and any(
            client[k] for k in ("经营变化", "关联动态", "出海动态", "证照到期")
        ):
            self.issues.append(f"{client['企业全称']}缺少资料来源，已跳过相关线索。")
        expiry = date_field(client["证照到期"])
        if expiry and client["资料来源"] and (date.fromisoformat(expiry) - self.today).days <= 90:
            self._lead(
                client,
                "资质",
                f"{client['资质名称'] or '资质'}到期日 {expiry}",
                "核对续期进度及新证取得情况。",
                key=expiry,
                deadline=expiry,
            )
        for event in self.tables["日历"]:
            if (
                event["已核验"] != "是"
                or not event["官方依据"]
                or not event["事项"]
                or not event["地区"]
                or event["地区"] not in ("全国", client["地区"])
                or not event["行业"]
                or event["行业"] not in ("全部", client["行业"])
            ):
                continue
            end = date_field(event["截止日"])
            if end and 0 <= (date.fromisoformat(end) - self.today).days <= 30:
                self._lead(
                    client,
                    "政策",
                    f"{event['事项']}，截止 {end}",
                    "按已核验的政策原文确认适用条件。",
                    key=event["事项"] + end,
                    deadline=end,
                )

    def _review(self, client: Row, source: Row, diligence: bool) -> None:
        period = source["期间"]
        person = reviewer(source["复核人"])
        if diligence:
            subject = source["核查事项"]
            result = source["核查结果"] or "待补资料"
            if subject not in DILIGENCE or result not in CHECKS:
                self.issues.append("尽职调查的核查事项或结果无效，请使用模板选项。")
                return
            if result in ("通过", "不适用") and person and source["资料依据"]:
                return
            if result in ("通过", "不适用"):
                self.issues.append("尽调结论缺少复核人或依据，列入待复核。")
                result = "待复核"
            title, reason, action = "尽调 · " + subject, result, DILIGENCE[subject]
            stage = "待复核"
        else:
            subject = source["指标编号"]
            if not subject or "|" in subject or not source["异常表现"] or not source["依据"]:
                self.issues.append("预警缺少有效指标编号、表现或依据，已跳过。")
                return
            stage = source["复核结果"] or "待复核"
            if stage not in REVIEWS or (stage != "待复核" and not person):
                self.issues.append("专业预警缺少复核人或结果不明，列入待复核。")
                stage = "待复核"
            if stage in ("已解除", "正常解释"):
                return
            title, reason, action = (
                "专业复核",
                "有待核实的专业预警",
                "请对照本机原始预警表复查指标和依据。",
            )
        key = ("尽调|" if diligence else "复核|") + hashlib.sha256(
            (subject + "|" + period).encode()
        ).hexdigest()[:16]
        review_id = self._put(
            {
                "customer_id": self.customer_id,
                "company": client["企业全称"],
                "kind": "review",
                "title": title,
                "reason": reason,
                "action": action,
                "period": period,
                "owner": person or "待分配",
                "status": stage,
                "next_date": date_field(source["复查日"]),
                "note": "",
                "_expires": source["授权到期"],
                "_base": 0,
            },
            client,
            key,
            reason,
            source.get("允许服务建议", ""),
            source.get("建议类别", ""),
        )
        # The service only exposes an allowed suggestion after human confirmation.
        if not diligence and source["允许服务建议"] == "是":
            category = source["建议类别"]
            if category not in PRODUCTS or not self.products.get(category, {}).get("产品"):
                self.issues.append("顾问建议缺少有效产品类别，未生成线索。")
                return
            self._lead(
                client,
                category,
                "顾问已确认额外需求",
                "核实客户意向、交付期限与合同范围。",
                key=key,
                source=source,
                review_id=review_id,
            )

    def run(self, customer_name: str) -> list[Item]:
        clients = {r["客户编号"]: r for r in self.tables["客户"]}
        if not all(
            code and "|" not in code and r["企业全称"] for code, r in clients.items()
        ) or len(clients) != len(self.tables["客户"]):
            raise LedgerError("客户编号不可重复或含竖线，编号和企业全称必填。")
        if self.customer_id and (
            len(clients) != 1 or self.tables["客户"][0]["企业全称"] != customer_name.strip()
        ):
            raise LedgerError("所选客户与台账不一致。请仅导入该客户且确保企业全称与档案相同。")
        for client in clients.values():
            self._public(client)
        for row in self.tables.get("工商变更", []):
            bound = clients.get(row["客户编号"])
            if not bound or row["企业全称"] != bound["企业全称"]:
                raise LedgerError("工商变更的客户编号和企业全称须与客户表一致。")
            check = change_check(row, self.customer_id, self.today)
            if check is None:
                self.issues.append("已跳过无法判断的工商变更，请核对日期、事项、前后内容和来源。")
                continue
            self.items[check["id"]] = check
            if len(self.items) > MAX_ITEMS:
                raise LedgerError("本批事项超过 5000 条，请分批扫描。")
        for name, field in (("授权账表", ""), ("尽职调查", "核查事项"), ("专业预警", "指标编号")):
            for row in self.tables[name]:
                code, period = row["客户编号"], row["期间"]
                if code not in clients:
                    self.issues.append(f"{name}未匹配到客户，已跳过。")
                    continue
                if not _period(period):
                    self.issues.append(f"{name}期间应为 YYYY 或 YYYY-MM，已跳过。")
                    continue
                key = (name, code, period, row.get(field, ""))
                if key in self.checked:
                    raise LedgerError(f"{name}同一客户、期间和事项只能保留一行。")
                self.checked.add(key)
                if name != "授权账表":
                    self._review(clients[code], row, name == "尽职调查")
                    continue
                try:
                    signals = _account_signals(row)
                except ValueError:
                    self.issues.append("授权账表金额格式有误，已跳过对应期间。")
                    continue
                for category, reason, action in signals:
                    self._lead(clients[code], category, reason, action, key=period, source=row)
        return list(self.items.values())
