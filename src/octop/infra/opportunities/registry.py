"""Approved, single-company public registration checks. Never send a workbook or archive."""

from __future__ import annotations

import re
import time
from datetime import date
from typing import TYPE_CHECKING, Any

from cryptography.fernet import InvalidToken

from octop.infra.connectors.crypto import decrypt_credentials
from octop.infra.db.repos.connectors import ConnectorRow
from octop.infra.db.services import SharedServices

from .rules import change_check
from .workbook import LedgerError

if TYPE_CHECKING:
    from .qcc_open import QccOpen
    from .qxy_open import QxyOpen

_CODE = re.compile(r"[0-9A-HJ-NPQRTUWXY]{18}")
_NAME = re.compile(r"[\u3400-\u9fffA-Za-z0-9()（）·&. -]{2,120}")
_RETRY = "登记数据格式异常，请核对服务商回执，不要重复下单。"

_PROVIDERS = {"qcc-open": "企查查", "qxy-open": "企享云"}


def sources(services: SharedServices, user_id: int) -> list[ConnectorRow]:
    user = services.user_repo.get(user_id)
    if not user or user.disabled or (user.role != "admin" and "connectors" not in user.permissions):
        raise LedgerError("当前账号没有连接器权限，请改用本机工商变更台账。")
    now = int(time.time())
    return [
        row
        for row in services.connector_repo.list_by_user(user_id)
        if row.kind in _PROVIDERS
        and row.user_id == user_id
        and not row.shared
        and row.status == "active"
        and row.has_credentials
        and (row.credential_expires_at is None or row.credential_expires_at > now)
    ]


def private_keys(services: SharedServices, user_id: int, provider: str) -> tuple[str, str]:
    selected = [r for r in sources(services, user_id) if r.kind == provider]
    if not selected:
        raise LedgerError(
            "请在「工具与资料 → 连接器」配置所选商事查询服务，或使用本机工商变更台账。无需在对话中输入密钥。"
        )
    if len(selected) > 1:
        raise LedgerError("同一商事查询服务有多个连接，请只保留一个启用的连接。")
    try:
        keys = decrypt_credentials(services.secret_repo, selected[0].credential_blob or b"")
    except (InvalidToken, ValueError):
        raise LedgerError("请在连接器中重新配置该服务的访问凭据。") from None
    app, secret = keys.get("app_key"), keys.get("secret_key")
    if (
        not isinstance(app, str)
        or not isinstance(secret, str)
        or not app.strip()
        or not secret.strip()
    ):
        raise LedgerError("商事查询凭据不完整，请在连接器中重新配置。")
    return app.strip(), secret.strip()


def connection(services: SharedServices, user_id: int, provider: str) -> QccOpen | QxyOpen:
    from .qcc_open import QccOpen

    app, secret = private_keys(services, user_id, provider)
    if provider == "qcc-open":
        return QccOpen(app, secret)
    from .qxy_open import QxyOpen

    return QxyOpen(app, secret)


def _keyword(value: str) -> str:
    value = value.strip()
    if _CODE.fullmatch(value.upper()):
        return value.upper()
    if (
        not _NAME.fullmatch(value)
        or not re.search(r"[\u3400-\u9fff]", value)
        or re.search(r"\d{7}", value)
    ):
        raise LedgerError("仅填写一个企业名称或统一社会信用代码，勿填写电话、网址或其他资料。")
    return value


def _name(value: Any) -> str:
    if not isinstance(value, str) or not _NAME.fullmatch(value):
        raise LedgerError(_RETRY)
    return value


def _code(value: Any) -> str:
    return value if isinstance(value, str) and _CODE.fullmatch(value) else ""


def _registration(row: dict[str, Any]) -> dict[str, str]:
    status = row.get("Status")
    start = row.get("StartDate")
    return {
        "name": _name(row.get("Name")),
        "code_tail": _code(row.get("CreditCode"))[-4:],
        "status": status
        if isinstance(status, str) and re.fullmatch(r"[\u3400-\u9fff（）()、，, ]{1,40}", status)
        else "",
        "founded": start[:10]
        if isinstance(start, str) and re.match(r"\d{4}-\d\d-\d\d", start)
        else "",
    }


def candidates(
    client: QccOpen | QxyOpen, company: str, *, provider: str = "qcc-open"
) -> dict[str, Any]:
    """Never turn a fuzzy hit (even a single hit) into a paid detailed search."""
    raw = client.search(_keyword(company))
    rows = raw.get("Result")
    if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
        raise LedgerError(_RETRY)
    return {
        "source": "企享云 0046 · 云抬头" if provider == "qxy-open" else "企查查 · 企业模糊搜索",
        "candidates": [_registration(r) for r in rows[:5]],
        "queried_on": date.today().isoformat(),
        "detail_requested": False,
    }


def _values(row: dict[str, Any], side: str) -> str:
    values = row.get(side + "List")
    if not values and isinstance(row.get(side + "InfoList"), list):
        values = [v.get("Content") if isinstance(v, dict) else None for v in row[side + "InfoList"]]
    if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
        return ""
    return "\n".join(sorted(v.strip() for v in values))


def identify(
    client: QccOpen | QxyOpen, company: str, expected_code: str = ""
) -> tuple[dict[str, str], str]:
    keyword = _keyword(company)
    row = client.profile(keyword).get("Result")
    if not isinstance(row, dict):
        raise LedgerError(_RETRY)
    basic = _registration(row)
    code = _code(row.get("CreditCode"))
    if (
        not code
        or keyword not in {basic["name"], code}
        or (expected_code and code != expected_code)
    ):
        raise LedgerError("登记名称或信用代码不一致或缺失，未查变更或尽调资料。请先确认唯一主体。")
    return basic, code


def needs_manual_check(basic: dict[str, str]) -> bool:
    return not basic["status"] or bool(re.search("注销|吊销|撤销|清算|迁出", basic["status"]))


def lookup(
    client: QccOpen | QxyOpen,
    company: str,
    limit: int,
    customer_id: str,
    *,
    provider: str = "qcc-open",
    expected_code: str = "",
) -> dict[str, Any]:
    if type(limit) is not int or not 1 <= limit <= 3:
        raise LedgerError("请指定 1 至 3 页的变更查询上限。")
    basic, code = identify(client, company, expected_code)
    name = basic["name"]
    today = date.today()
    report: dict[str, Any] = {
        "company": name,
        "code_tail": code[-4:],
        "registration_status": basic["status"],
        "founded": basic["founded"],
        "queried_on": today.isoformat(),
        "source": _PROVIDERS[provider] + " · 工商信息与变更记录",
        "pages": 0,
        "total": None,
        "complete": False,
        "skipped": 0,
        "items": [],
        "note": "",
    }
    if needs_manual_check(basic):
        report["note"] = "请先人工核对登记状态，未查询变更。"
        return report
    size = 0
    seen: set[str] = set()
    for index in range(1, limit + 1):
        try:
            page = client.changes(code, index)
        except LedgerError as exc:
            report["note"] = f"第 {index} 页未取得。{exc}"
            break
        rows, meta = page.get("Result"), page.get("Paging")
        if not isinstance(meta, dict) or not isinstance(rows, list):
            report["note"] = "变更分页缺失，无法判断覆盖范围。"
            break
        count, width = meta.get("TotalRecords"), meta.get("PageSize")
        if (
            type(count) is not int
            or count < 0
            or type(width) is not int
            or not 1 <= width <= 10
            or meta.get("PageIndex") != index
            or (index > 1 and (width != size or count != report["total"]))
            or len(rows) != min(width, count - (index - 1) * width)
        ):
            report["note"] = "变更记录的页码、总数或条数不一致，未纳入该页。"
            break
        size = width
        report.update(total=count, pages=index)
        for event in rows:
            if not isinstance(event, dict):
                report["skipped"] += 1
                continue
            subject = event.get("ProjectName") or event.get("ChangeSubject")
            changed = event.get("ChangeDate")
            check = change_check(
                {
                    "客户编号": "",
                    "企业全称": name,
                    "资料来源": _PROVIDERS[provider],
                    "变更日期": changed if isinstance(changed, str) else "",
                    "变更事项": subject if isinstance(subject, str) else "",
                    "变更前": _values(event, "Before"),
                    "变更后": _values(event, "After"),
                },
                customer_id,
                today,
            )
            if not check:
                report["skipped"] += 1
                continue
            if check["id"] in seen:
                report["note"] = "存在重复变更，已去重，无法确认覆盖全部记录。"
                continue
            seen.add(check["id"])
            check["_registry"] = provider
            check["source"] = _PROVIDERS[provider]
            check["_observed"] = today.isoformat()
            report["items"].append(check)
        if report["note"]:
            break
        if index * size >= count:
            report["complete"] = True
            break
    else:
        report["note"] = "达到本次批准的页数上限，结果仅覆盖已返回的页面。"
    report["items"].sort(key=lambda r: r["period"], reverse=True)
    return report
