"""Public Qixiangyun business registry queries. No electronic tax bureau login."""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import re
import threading
import time
from contextlib import closing
from datetime import date
from typing import Any

from .workbook import LedgerError

_MAX_BYTES = 2 * 1024 * 1024
_BAD_RESPONSE = "企享云返回格式异常，无法核实本次结果。"
_DENIED = "企享云拒绝访问，请核对应用凭据和接口权限。"
_BUSY = "企享云请求过于频繁，请稍后再试。"
_LOGIN = "/v2/public/oauth2/login"
_SEARCH = "/v2/risk/hmd/qycx"
_CHANGES = "/v2/insight/alterInfo"
_CODE = re.compile(r"[0-9A-HJ-NPQRTUWXY]{18}")
_LOGIN_LOCK = threading.Lock()
_cached: tuple[bytes, str, float] | None = None


def _md5(value: bytes) -> str:
    # The provider requires lowercase MD5 hex for login and its API-SV1 headers.
    return hashlib.md5(value).hexdigest()


class QxyOpen:
    def __init__(self, app_key: str, secret: str) -> None:
        self._app_key = app_key
        self._secret = secret

    def search(self, keyword: str) -> dict[str, Any]:
        """0046 candidates only. The caller must separately verify the selected entity."""
        from .registry import _keyword

        if not isinstance(keyword, str):
            raise LedgerError("请填写企业简称。")
        data = self._query(
            _SEARCH, {"qyName": _keyword(keyword), "showAll": True}, allow_empty=True
        )
        if data is None:
            return {"Status": "200", "Result": []}
        if not isinstance(data, dict):
            raise LedgerError(_BAD_RESPONSE)
        rows = data.get("all", [data])
        if not isinstance(rows, list) or (not rows and data.get("qyName")):
            raise LedgerError(_BAD_RESPONSE)
        result = []
        for row in rows[:5]:
            if not isinstance(row, dict) or not isinstance(row.get("qyName"), str):
                raise LedgerError(_BAD_RESPONSE)
            name = _keyword(row["qyName"])
            code, start = row.get("nsrsbh"), row.get("startDate")
            if _CODE.fullmatch(name) or any(
                v is not None and not isinstance(v, str) for v in (code, start)
            ):
                raise LedgerError(_BAD_RESPONSE)
            try:
                founded = date.fromisoformat(start).isoformat() if start else ""
            except ValueError:
                raise LedgerError(_BAD_RESPONSE) from None
            result.append(
                {
                    "Name": name,
                    "CreditCode": code if code and _CODE.fullmatch(code) else "",
                    "StartDate": founded,
                    "Status": "未提供",
                }
            )
        return {"Status": "200", "Result": result}

    def profile(self, keyword: str) -> dict[str, Any]:
        field = "creditNo" if _CODE.fullmatch(keyword) else "name"
        data = self._post("/v2/insight/info", {field: keyword})
        if not isinstance(data.get("entityName"), str) or not data["entityName"].strip():
            raise LedgerError(_BAD_RESPONSE)
        status = "未提供"
        if data.get("cancelDate") or data.get("cancelReason"):
            status = "注销"
        elif data.get("revokeDate") or data.get("revokeReason"):
            status = "吊销"
        return {
            "Status": "200",
            "Result": {
                "Name": data["entityName"],
                "CreditCode": data.get("creditCode"),
                "StartDate": data.get("registerDate"),
                "Status": status,
            },
        }

    def changes(self, code: str, page: int) -> dict[str, Any]:
        if not _CODE.fullmatch(code):
            raise LedgerError("未取得完整信用代码，未查询变更。")
        data = self._post(_CHANGES, {"creditCode": code, "pageIndex": str(page), "pageSize": "10"})
        meta, rows = data.get("page"), data.get("list")
        if not isinstance(meta, dict) or not isinstance(rows, list):
            raise LedgerError(_BAD_RESPONSE)
        if any(type(meta.get(k)) is not int for k in ("totalRecords", "pageIndex", "pageSize")):
            raise LedgerError(_BAD_RESPONSE)
        records = []
        for row in rows:
            if not isinstance(row, dict):
                raise LedgerError(_BAD_RESPONSE)
            keys = ("changeItem", "changeType", "changeDate", "beforeContent", "afterContent")
            if any(row.get(k) is not None and not isinstance(row[k], str) for k in keys):
                raise LedgerError(_BAD_RESPONSE)
            before, after = row.get("beforeContent"), row.get("afterContent")
            records.append(
                {
                    "ProjectName": row.get("changeItem"),
                    "ChangeSubject": row.get("changeType"),
                    "ChangeDate": row.get("changeDate"),
                    "BeforeList": [before] if before else [],
                    "AfterList": [after] if after else [],
                }
            )
        return {
            "Status": "200",
            "Paging": {
                "TotalRecords": meta.get("totalRecords"),
                "PageIndex": meta.get("pageIndex"),
                "PageSize": meta.get("pageSize"),
            },
            "Result": records,
        }

    def _token(self) -> str:
        global _cached
        # One in-memory entry across tool calls. Never reuse it after a key rotation.
        key = hashlib.sha256(json.dumps([self._app_key, self._secret]).encode()).digest()
        with _LOGIN_LOCK:
            now = time.monotonic()
            if _cached is not None and _cached[0] == key and now < _cached[2]:
                return _cached[1]
            token, ttl = self._login()
            _cached = (key, token, now + ttl)
            return token

    def _login(self) -> tuple[str, float]:
        data = self._post(
            _LOGIN,
            {
                "grant_type": "client_credentials",
                "client_appkey": self._app_key,
                "client_secret": _md5(self._secret.encode()),
            },
        )
        token = data.get("access_token")
        if (
            not isinstance(token, str)
            or not re.fullmatch(r"[!-~]+", token)
            or data.get("error_msg")
        ):
            raise LedgerError("企享云认证失败，请核对应用凭据和产品权限。")
        # Qixiangyun reports expires_in in milliseconds. Refresh early and cap reuse.
        ttl = data.get("expires_in")
        if type(ttl) is not int or ttl <= 0 or data.get("result") is False:
            raise LedgerError("企享云认证未成功，请核对应用凭据。")
        return token, min(ttl, 3600000) / 1000 * 0.9

    def _post(self, endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
        data = self._query(endpoint, params)
        if not isinstance(data, dict):
            raise LedgerError(_BAD_RESPONSE)
        return data

    def _query(
        self, endpoint: str, params: dict[str, Any], *, allow_empty: bool = False
    ) -> dict[str, Any] | list[Any] | None:
        """Accept arrays on list queries. Only documented no-results can yield None."""
        body = json.dumps(params, ensure_ascii=False, separators=(",", ":")).encode()
        headers = {"Content-Type": "application/json;charset=UTF-8"}
        if endpoint != _LOGIN:
            token = self._token()
            stamp = str(int(time.time() * 1000))
            signed = f"POST_{_md5(body)}_{stamp}_{token}_{self._secret}".encode()
            signature = base64.b64encode(_md5(signed).encode()).decode()
            headers.update(
                access_token=token, req_date=stamp, req_sign=f"API-SV1:{self._app_key}:{signature}"
            )
        raw = _request(endpoint, body, headers)
        if len(raw) > _MAX_BYTES:
            raise LedgerError("企享云返回数据过大，请核对原始记录。")
        try:
            payload = json.loads(raw)
        except (ValueError, RecursionError):
            payload = None
        if not isinstance(payload, dict):
            raise LedgerError(_BAD_RESPONSE)
        code = payload.get("code")
        # Product 0052 documents a separate success envelope without a success flag.
        policy_ok = (
            endpoint in ("/v2/legislation/listPage", "/v2/legislation/detail")
            and code == "0"
            and payload.get("success", True) is True
        )
        tax_ok = (
            endpoint == "/v2/collect/tax/getTaxInfo"
            and code == "2000"
            and "msg" in payload
            and payload["msg"] is None
            and payload.get("success", True) is True
        )
        # The published administrative penalty example uses code "7" with success=true.
        penalty_ok = endpoint == "/v2/insight/administrationPenalty" and code == "7"
        if not (policy_ok or tax_ok) and (
            payload.get("success") is not True or (code != "2000" and not penalty_ok)
        ):
            if (
                code == "100001"
                and payload.get("success") is False
                and "data" in payload
                and payload["data"] is None
                and payload.get("message") == "查询无结果"
            ):
                if endpoint == _CHANGES and params["pageIndex"] == "1":
                    return {"page": {"pageIndex": 1, "pageSize": 10, "totalRecords": 0}, "list": []}
                if endpoint == "/v2/insight/info":
                    raise LedgerError("企享云未查到该主体，请核对全称或信用代码。")
                if allow_empty:
                    return None
            if (
                endpoint == _SEARCH
                and code in ("NO_RESULT", "QY_NORESULT")
                and payload.get("success") is False
                and payload.get("data") is None
            ):
                return None
            if code == "400429":
                raise LedgerError(_BUSY)
            if code in ("40100", "40101"):
                _invalidate(headers)
                raise LedgerError(_DENIED)
            if code in ("401103", "505019", "product_binding_check", "505069"):
                raise LedgerError(_DENIED)
            raise LedgerError("企享云查询未成功，请核对服务权限和剩余额度。")
        data = payload.get("data")
        if not isinstance(data, (dict, list)):
            raise LedgerError(_BAD_RESPONSE)
        return data


def _invalidate(headers: dict[str, str]) -> None:
    global _cached
    if "access_token" in headers:
        with _LOGIN_LOCK:
            if _cached and _cached[1] == headers["access_token"]:
                _cached = None


def _request(endpoint: str, body: bytes, headers: dict[str, str]) -> bytes:
    try:
        with closing(http.client.HTTPSConnection("api.qixiangyun.com", timeout=8)) as conn:
            conn.set_debuglevel(0)
            conn.request("POST", endpoint, body=body, headers=headers)
            response = conn.getresponse()
            if response.status == 200:
                return response.read(_MAX_BYTES + 1)
            if response.status == 401:
                _invalidate(headers)
            if response.status in (401, 403):
                error = _DENIED
            elif response.status == 429:
                error = _BUSY
            else:
                error = "企享云服务响应异常，请核对本次调用记录。"
    except TimeoutError:
        error = "企享云请求超时，请先核对本次调用记录。"
    except (OSError, http.client.HTTPException, ValueError):
        error = "企享云连接失败，请核对网络与本次调用记录。"
    raise LedgerError(error)
