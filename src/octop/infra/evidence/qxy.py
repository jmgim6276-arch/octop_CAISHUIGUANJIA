"""Bounded, read-only policy lookups in Qixiangyun product 0052."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from octop.infra.knowledge.parse import _html_text
from octop.infra.opportunities.qxy_open import QxyOpen
from octop.infra.opportunities.workbook import LedgerError

_BAD_RESULT = "企享云法规库返回格式异常，无法核实政策。"
_BAD_QUERY = "仅可查询公开政策关键词、文号或政策编号，请勿提供客户资料。"
_ID = re.compile(r"[1-9][0-9]{0,23}")
_DOC = re.compile(r"[\u3400-\u9fff ()（）〔〕【】\[\]0-9、·-]{2,95}号")
_PRIVATE = re.compile(r"[A-Za-z0-9]{7}|(?:集团|有限|股份)公司|有限责任公司|客户|身份证|手机号|税号")
_TRUNCATED = "…（已截断）"
_INVISIBLE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]"
)


class QxyError(ValueError):
    """A safe failure message without provider payloads or credentials."""


def _term(value: str, pattern: str) -> str:
    if not isinstance(value, str):
        raise QxyError(_BAD_QUERY)
    value = value.strip()
    if not re.fullmatch(pattern, value) or _PRIVATE.search(re.sub(r"[ -]", "", value)):
        raise QxyError(_BAD_QUERY)
    return value


def _date(value: object, *, query: bool = False) -> str:
    if value is None and not query:
        return ""
    if isinstance(value, str):
        if value == "":
            return ""
        if not query:
            value = value.replace("/", "-")
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            try:
                return date.fromisoformat(value).isoformat()
            except ValueError:
                pass
    raise QxyError("请按 YYYY-MM-DD 填写发文日期。" if query else _BAD_RESULT)


def _text(value: object, *, limit: int = 200, excerpt: bool = False) -> str:
    if value is None:
        return ""
    if not isinstance(value, str) or re.search(r"[\ud800-\udfff]", value):
        raise QxyError(_BAD_RESULT)
    try:
        # Preserve cell boundaries, especially for rates and thresholds in tables.
        visible = _html_text(re.sub(r"(?i)</t[dh]\s*>", " | ", value))
    except (AssertionError, ValueError, RecursionError):
        visible = None
    if visible is None:
        raise QxyError(_BAD_RESULT)
    text = _INVISIBLE.sub("", visible).strip()
    if re.search(r"(?i)API-SV1:|access_token|req_sign", text):
        raise QxyError(_BAD_RESULT)
    if len(text) <= limit:
        return text
    if not excerpt:
        raise QxyError(_BAD_RESULT)
    return text[: limit - len(_TRUNCATED)] + _TRUNCATED


def _policy(row: object) -> dict[str, str]:
    if not isinstance(row, dict):
        raise QxyError(_BAD_RESULT)
    key = row.get("id")
    title = _text(row.get("title"), limit=400)
    if not isinstance(key, str) or not _ID.fullmatch(key) or not title:
        raise QxyError(_BAD_RESULT)
    return {
        "source": "企享云法规库",
        "policy_id": key,
        "title": title,
        "document_number": _text(row.get("documentNumber")),
        "agency": _text(row.get("documentIssuingAgency"), limit=400),
        "publication_date": _date(row.get("publicationTime")),
        "valid_from": _date(row.get("periodStartDate")),
        "valid_until": _date(row.get("periodEndDate")),
        "effective": _text(row.get("effective"), limit=40),
        "summary": _text(row.get("summary"), limit=400, excerpt=True),
    }


class QxyLegislation:
    """Use the existing signed application login, never an enterprise tax account."""

    def __init__(self, app_key: str, secret: str) -> None:
        if not app_key.strip() or not secret.strip():
            raise QxyError("请先在连接器配置企享云应用凭据。")
        self._client = QxyOpen(app_key.strip(), secret.strip())

    def _query(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            return self._client._post(path, params)
        except LedgerError as exc:
            # The shared client only emits local messages, never upstream error text.
            message = str(exc)
        except (ValueError, OSError, OverflowError):
            message = "企享云法规库请求失败，请核对凭据和服务状态。"
        raise QxyError(message)

    def search(
        self,
        keyword: str,
        *,
        area: str = "",
        tax: str = "",
        start_date: str = "",
        end_date: str = "",
        limit: int = 5,
    ) -> list[dict[str, str]]:
        keyword = _term(keyword, r"[\u3400-\u9fffA-Za-z0-9 ()（）〔〕《》、%％·-]{2,64}")
        if (
            not re.search(r"[\u3400-\u9fff]", keyword)
            or type(limit) is not int
            or not 1 <= limit <= 10
        ):
            raise QxyError(_BAD_QUERY)
        area = _term(area, r"[\u3400-\u9fff]{0,24}")
        tax = _term(tax, r"[\u3400-\u9fff（）()]{0,32}")
        start, end = _date(start_date, query=True), _date(end_date, query=True)
        if start and end and start > end:
            raise QxyError("发文开始日期不能晚于结束日期。")
        data = self._query(
            "/v2/legislation/listPage",
            {
                "pageNo": 1,
                "pageSize": limit,
                "appPolicyKeywordDTOs": [{"type": 2, "text": keyword}],
                "areas": [area] if area else [],
                "taxes": [tax] if tax else [],
                "categories": [],
                "industries": [],
                "effectives": [],
                "agencies": [],
                "sortPropertyDTO": {"sortType": "desc", "property": "publicationTime"},
                "publicationTimeStart": start,
                "publicationTimeEnd": end,
            },
        )
        rows, total = data.get("list"), data.get("total")
        if not isinstance(rows, list) or not isinstance(total, (str, int)):
            raise QxyError(_BAD_RESULT)
        if not re.fullmatch(r"[0-9]{1,12}", str(total)) or len(rows) != min(int(total), limit):
            raise QxyError(_BAD_RESULT)
        return [_policy(row) for row in rows]

    def detail(self, *, policy_id: str = "", document_number: str = "") -> dict[str, str]:
        if not isinstance(policy_id, str) or not isinstance(document_number, str):
            raise QxyError(_BAD_QUERY)
        policy_id, document_number = policy_id.strip(), document_number.strip()
        if bool(policy_id) == bool(document_number):
            raise QxyError("请提供一个政策编号或一个完整文号。")
        if policy_id:
            if not _ID.fullmatch(policy_id) or re.fullmatch(r"1[3-9][0-9]{9}|[0-9]{18}", policy_id):
                raise QxyError(_BAD_QUERY)
            params = {"id": policy_id}
        else:
            if (
                not _DOC.fullmatch(document_number)
                or not re.search("[0-9]", document_number)
                or _PRIVATE.search(document_number)
            ):
                raise QxyError(_BAD_QUERY)
            params = {"documentNumber": document_number}
        data = self._query("/v2/legislation/detail", params)
        result = _policy(data)
        if (policy_id and result["policy_id"] != policy_id) or (
            document_number and result["document_number"] != document_number
        ):
            raise QxyError("企享云返回的政策与请求不一致，无法作为引用依据。")
        content = _text(data.get("content"), limit=8000, excerpt=True)
        if not content:
            raise QxyError(_BAD_RESULT)
        if content.endswith(_TRUNCATED) or result["summary"].endswith(_TRUNCATED):
            result["truncated"] = "true"
        result.update(
            content=content,
            area=_text(data.get("area")),
            tax=_text(data.get("tax")),
            industry=_text(data.get("industry")),
        )
        return result
