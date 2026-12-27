"""Qixiangyun 0050. One already-authorized taxpayer and month per local task.

Only the caller's approved task store supplies task IDs. No login to the tax
bureau, document downloads, callbacks or retries. See Apifox project 2393904,
APIs 148769453, 199749234, 119267313, 119239827 and custom codes in doc-4223483.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from .qxy_open import _CODE, QxyOpen
from .workbook import LedgerError

_BAD = "企享云采集回执无法核实，请核对原任务，勿重复发起。"
_MISMATCH = "企享云回执与授权企业、任务或期间不符，已停止读取。"
_REPORTS = ("BDA0610600", "BDA0611224", "BDA0611159", "BDA0611038", "CWBBSB")
_TAX = {"TAX_ZZS": "ZZS_", "TAX_SDS": "SDS_Y_"}
_FINANCE = {"FIN_RPT": "CWBB_"}


def _month(code: str, period: str) -> str:
    if (
        not isinstance(code, str)
        or not _CODE.fullmatch(code)
        or not isinstance(period, str)
        or not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", period)
        or not "2021-01" <= period < date.today().strftime("%Y-%m")
    ):
        raise LedgerError("请核对授权企业的完整信用代码和已结束的单月所属期。")
    return period.replace("-", "")


def _task(value: object) -> str:
    if type(value) is int:
        value = str(value)
    if not isinstance(value, str) or not re.fullmatch("[1-9][0-9]{0,19}", value):
        raise LedgerError(_BAD)
    return value


@dataclass(frozen=True, repr=False)
class _Scope:
    code: str
    month: str
    task: str

    def verify(self, node: dict[str, Any]) -> None:
        # Status/invoice examples do not echo all identifiers. Every query sends
        # both identifiers from the binding. Reject any contradictory echo.
        if (
            node.get("nsrsbh", self.code) != self.code
            or _task(node.get("taskId", self.task)) != self.task
            or node.get("cjyfq", self.month) != self.month
            or node.get("cjyfz", self.month) != self.month
        ):
            raise LedgerError(_MISMATCH)


def _flag(value: object, expected: int) -> bool:
    # The schema uses decimal strings and its examples also use JSON integers.
    return (type(value) is int and value == expected) or value == str(expected)


def _success(detail: object) -> bool:
    if not isinstance(detail, dict):
        return _flag(detail, 3)
    return (
        _flag(detail.get("status"), 3)
        and detail.get("loginCode", "2000") == "2000"
        and detail.get("code", "2000") == "2000"
        and _flag(detail.get("hasLoginErr", "0"), 0)
    )


def _state(data: dict[str, Any], group: str | None = None) -> str:
    # A finished main task can still contain failed groups or an expired login.
    state = data.get("status")
    if type(state) is not int or state not in (-1, 0, 1, 2, 3):
        raise LedgerError(_BAD)
    if state != 3:
        return "pending" if state == 1 else "failed"
    details = data.get("statusDetails")
    if details is None and group is None:
        return "complete"  # optional for the status-only endpoint
    if not isinstance(details, dict):
        return "partial"
    code = details.get("mainStatusCode", "2000")
    if code not in ("2000", "5000"):
        return "failed"
    if code != "2000" or not _flag(details.get("main"), 3):
        return "partial"
    for key in (group,) if group else ("sb", "fp"):
        entry = details.get(key)
        if entry is None and group is None and key not in details:
            continue
        if not isinstance(entry, dict) or not _success(entry):
            return "partial"
        parts = entry.get("groupStatusDetail")
        if parts is not None and (
            not isinstance(parts, dict)
            or not parts
            or (key == "fp" and "XGJFP" not in parts)
            or not all(_success(item) for item in parts.values())
        ):
            return "partial"
    return "complete"


def _reports(rows: object, scope: _Scope, period: str, types: dict[str, str]) -> int | None:
    # Count parsed monthly records, never attachments, values or filing obligations.
    if not isinstance(rows, list) or not rows or len(rows) > 100:
        return None
    last_day = calendar.monthrange(int(period[:4]), int(period[5:]))[1]
    verified = True
    for row in rows:
        if not isinstance(row, dict):
            verified = False
            continue
        scope.verify(row)
        if row.get("nsrsbh") != scope.code:
            raise LedgerError(_MISMATCH)
        task = row.get("taskType")
        tables = row.get("resultData")
        if (
            row.get("ssqq") != f"{period}-01"
            or row.get("ssqz") != f"{period}-{last_day}"
            or row.get("resultType") != "0"
            or not isinstance(task, str)
            or task not in types
            or not isinstance(tables, list)
            or not 1 <= len(tables) <= 128
            or not all(
                isinstance(table, dict)
                and isinstance(table.get("tableType"), str)
                and table["tableType"].startswith(types[task])
                and any(isinstance(v, (dict, list)) and v for v in table.values())
                for table in tables
            )
        ):
            verified = False
    return len(rows) if verified else None


def _invoices(fp: dict[str, Any], scope: _Scope) -> tuple[int | None, int | None]:
    file = fp.get("jxxFileDownLoad")
    if not isinstance(file, dict):
        return None, None
    scope.verify(file)
    counts = file.get("monthCount")
    if (
        file.get("isFileAvailable") is not True
        or file.get("cxrqq") != scope.month
        or file.get("cxrqz") != scope.month
        or not isinstance(counts, dict)
        or set(counts) != {"total", scope.month + "_jx", scope.month + "_xx"}
        or not all(type(n) is int and 0 <= n <= 2**53 - 1 for n in counts.values())
    ):
        return None, None
    sales, purchases = counts[scope.month + "_xx"], counts[scope.month + "_jx"]
    if sales + purchases != counts["total"]:
        return None, None
    return sales, purchases


class QxyCollect(QxyOpen):
    def start(self, code: str, period: str, area_code: str) -> str:
        month = _month(code, period)
        if not isinstance(area_code, str) or not re.fullmatch("[1-9][0-9](?:[0-9]{2})?", area_code):
            raise LedgerError("请核对已授权企业的两位或四位地区编码。")
        data = self._post(
            "/v2/collect/beginFinTask",
            {
                "nsrsbh": code,
                "areaCode": area_code,
                "cjyfq": month,
                "cjyfz": month,
                "bbcjrqlx": "0",
                "ywqqmxModel": "0",
                "ywqqmx": {"fp": ["XGJFP"], "sb": list(_REPORTS)},
            },
        )
        task = _task(data.get("taskId"))
        _Scope(code, month, task).verify(data)
        if data.get("areaCode", area_code) != area_code:
            raise LedgerError(_MISMATCH)
        if "status" in data and _state(data) not in ("pending", "complete"):
            raise LedgerError(_BAD)
        return task

    def status(self, code: str, period: str, task_id: str) -> str:
        scope = _Scope(code, _month(code, period), _task(task_id))
        data = self._post("/v2/collect/taskStatusDetails", {"taskId": scope.task, "nsrsbh": code})
        scope.verify(data)
        return _state(data)

    def _read(self, scope: _Scope, group: str) -> dict[str, Any]:
        if group == "sb":
            path = "/v2/collect/tax/getTaxInfo"
            task: str | int = scope.task
        else:
            path = "/v2/collect/invoice/getCollectTaskPageData"
            task = int(scope.task)  # only the invoice endpoint requires an integer
        data = self._post(path, {"taskId": task, "nsrsbh": scope.code})
        scope.verify(data)
        if _state(data, group) != "complete":
            return {}
        result = data.get("result")
        if not isinstance(result, dict):
            return {}
        scope.verify(result)
        section = result.get(group)
        if not isinstance(section, dict):
            return {}
        scope.verify(section)
        return section

    def check(self, code: str, period: str, task_id: str) -> dict[str, Any]:
        state = self.status(code, period, task_id)
        tax = finance = sales = purchases = None
        if state == "complete":
            scope = _Scope(code, _month(code, period), _task(task_id))
            sb = self._read(scope, "sb")
            tax = _reports(sb.get("taxRptList"), scope, period, _TAX)
            finance = _reports(sb.get("finRptList"), scope, period, _FINANCE)
            # The invoice group normally omits nsrsbh. Require same-task taxpayer
            # evidence from a verified report before relying on monthly totals.
            if tax is not None or finance is not None:
                sales, purchases = _invoices(self._read(scope, "fp"), scope)
            if None in (tax, finance, sales, purchases):
                state = "partial"
        return {
            "status": state,
            "sales_invoices": sales,
            "purchase_invoices": purchases,
            "tax_returns": tax,
            "financial_reports": finance,
        }
