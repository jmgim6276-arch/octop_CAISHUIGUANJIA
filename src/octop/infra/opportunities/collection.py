"""Authorized 0050 work, scoped to one archive and one closed calendar month."""

from __future__ import annotations

import hashlib
import re
import time
from datetime import date
from typing import Any

from cryptography.fernet import InvalidToken

from octop.infra.connectors.crypto import decrypt_credentials, encrypt_credentials
from octop.infra.customers.service import CustomerArchive
from octop.infra.db.services import SharedServices

from . import OpportunityService
from .qxy_collect import QxyCollect
from .registry import _code, identify, needs_manual_check, private_keys
from .workbook import LedgerError

_COUNTS = {
    "sales_invoices": "销项发票",
    "purchase_invoices": "进项发票",
    "tax_returns": "申报记录",
    "financial_reports": "财报记录",
}
_UNKNOWN = "未取得可用采集回执，请先核对企享云订单，勿自动重试。"


def _review(data: dict[str, Any]) -> dict[str, Any]:
    """Keep billing details, counterparties, identifiers and tax figures out of chat."""
    counts = {key: data.get(key) for key in _COUNTS}
    missing = [label for key, label in _COUNTS.items() if counts[key] is None]
    checks = []
    if missing:
        checks.append(
            "请核实" + "、".join(missing) + "的授权范围、所属期和申报频率，缺项不能按零处理。"
        )
    if counts["sales_invoices"] or counts["purchase_invoices"]:
        checks.append(
            "请主办会计按开票、红冲和跨期情况核对进销项与申报口径，确认是否需要票表核对服务。"
        )
    if counts["financial_reports"] and counts["tax_returns"]:
        checks.append("请核对财报与申报表的期间及调整项目，先确认现有服务合同是否覆盖差异复核。")
    return {
        **counts,
        "review": checks,
        "note": "仅列可核实的当月张数或记录数。季报与跨期记录需另核，数量不能证明少报或漏报。",
    }


def collect(
    services: SharedServices,
    service: OpportunityService,
    uid: int,
    cid: str,
    company: str,
    *,
    action: str,
    period: str,
    area_code: str,
    resubmit: bool,
) -> dict[str, Any]:
    start = action == "collect_start"
    if not cid or not company.strip():
        raise LedgerError("请先选定已授权的企业档案并核对该户全称。")
    if not re.fullmatch(
        r"[0-9]{4}-(0[1-9]|1[0-2])", period
    ) or not "2021-01" <= period < date.today().strftime("%Y-%m"):
        raise LedgerError("请选择 2021 年起已结束的单月，格式为 YYYY-MM。")
    if start and not re.fullmatch(r"[1-9][0-9](?:[0-9]{2})?", area_code):
        raise LedgerError("发起采集前请核实企享云的两位或四位地区编码，不要从税号推测。")
    if not start and (resubmit or area_code):
        raise LedgerError("查状态或结果无需重新指定地区或发起采集。")
    archive = CustomerArchive(services)

    def identity() -> str:
        customer = archive.require("customers", uid, cid)
        code = _code(str(customer.get("tax_id") or "").strip().upper())
        if not code or customer.get("kind") == "person" or customer["name"] != company.strip():
            raise LedgerError("请在所选企业档案中核对全称和 18 位信用代码，未读取采集结果。")
        return code

    code = identity()
    app, secret = private_keys(services, uid, "qxy-open")
    client = QxyCollect(app, secret)
    scope = {
        "product": "0050",
        "user": uid,
        "customer": cid,
        "company": company.strip(),
        "code": code,
        "period": period,
        "app": hashlib.sha256(app.encode()).hexdigest(),
    }

    def seal(**values: Any) -> str:
        return encrypt_credentials(services.secret_repo, {**scope, **values}).decode("ascii")

    def verify_scope() -> None:
        if identity() != code or private_keys(services, uid, "qxy-open") != (app, secret):
            raise LedgerError("客户档案或连接已变化，请核对企享云任务，勿重复提交。")

    current = service.collection_ticket(cid, period)
    receipt: dict[str, Any] = {}
    if current:
        try:
            receipt = decrypt_credentials(services.secret_repo, current.encode("ascii"))
        except (InvalidToken, ValueError):
            raise LedgerError(_UNKNOWN) from None
        if any(receipt.get(k) != value for k, value in scope.items()):
            raise LedgerError("原采集任务与当前档案或连接不一致，请先核对企享云订单。")
    report = {
        "source": "企享云 0050 · 企业数据采集",
        "period": period,
        "queried_on": date.today().isoformat(),
        "code_tail": code[-4:],
    }
    if start:
        if current:
            uncertain = not receipt.get("task") and time.time() - receipt["created"] >= 300
            if not resubmit or not (uncertain or receipt.get("failed")):
                raise LedgerError("本户该月已发起或回执待核。请先查状态或核对订单，未重复提交。")
        elif resubmit:
            raise LedgerError("未找到需要重新提交的原任务。")
        basic, _ = identify(client, company, code)
        if needs_manual_check(basic):
            raise LedgerError("请先核对企业当前登记状态，未发起采集。")
        verify_scope()
        pending = seal(created=int(time.time()), area=area_code)
        service.replace_ticket(cid, period, current, pending)
        try:
            issued = client.start(code, period, area_code)
            service.replace_ticket(cid, period, pending, seal(task=issued, area=area_code))
        except (OSError, ValueError, RuntimeError):
            # A timeout can mean the vendor already accepted a billable order.
            raise LedgerError(_UNKNOWN) from None
        return {**report, "status": "submitted", "note": "已发起，请稍后单独批准查询状态。"}

    if not current:
        raise LedgerError("未找到本户该月在本机发起的任务，不能从对话传入任务号。")
    task = receipt.get("task")
    if not isinstance(task, str) or not task:
        raise LedgerError(_UNKNOWN)
    if action == "collect_status":
        status = client.status(code, period, task)
        details = {}
    else:
        data = client.check(code, period, task)
        status = data["status"]
        details = _review(data) if status in ("complete", "partial") else {}
    verify_scope()
    if service.collection_ticket(cid, period) != current:
        raise LedgerError("采集任务已变更，已丢弃旧结果。")
    if (status == "failed") != bool(receipt.get("failed")):
        service.replace_ticket(
            cid, period, current, seal(task=task, area=receipt["area"], failed=status == "failed")
        )
    return {**report, "status": status, **details}
