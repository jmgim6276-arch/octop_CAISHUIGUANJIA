"""Read-only QCC Open API calls. Pagination and entity checks belong to the caller."""

from __future__ import annotations

import hashlib
import http.client
import json
import time
from contextlib import closing
from typing import Any
from urllib.parse import urlencode

from .workbook import LedgerError

_MAX_BYTES = 2 * 1024 * 1024


class QccOpen:
    def __init__(self, app_key: str, secret: str) -> None:
        self._app_key = app_key
        self._secret = secret

    def search(self, keyword: str) -> dict[str, Any]:
        return self._fetch("/FuzzySearch/GetList", searchKey=keyword, pageIndex="1")

    def profile(self, keyword: str) -> dict[str, Any]:
        return self._fetch("/ECIV4/GetBasicDetailsByName", keyword=keyword)

    def changes(self, code: str, page: int) -> dict[str, Any]:
        return self._fetch("/ECIChange/GetList", searchKey=code, pageIndex=str(page), pageSize="10")

    def _fetch(self, endpoint: str, **params: str) -> dict[str, Any]:
        stamp = str(int(time.time()))
        # Provider-required request signature. The secret never goes on the wire.
        token = hashlib.md5((self._app_key + stamp + self._secret).encode()).hexdigest().upper()
        headers = {"Timespan": stamp, "Token": token}
        path = endpoint + "?" + urlencode({"key": self._app_key, **params})
        try:
            with closing(http.client.HTTPSConnection("api.qichacha.com", timeout=8)) as conn:
                conn.set_debuglevel(0)
                conn.request("GET", path, headers=headers)
                response = conn.getresponse()
                if response.status == 200:
                    return _decode(response.read(_MAX_BYTES + 1))
                if response.status in (401, 403):
                    error = "企查查拒绝访问，请核对凭据与接口权限。"
                elif response.status == 429:
                    error = "企查查请求过于频繁，请稍后再试。"
                else:
                    error = "企查查服务响应异常，请稍后再查。"
        except TimeoutError:
            error = "企查查请求超时，请先核对本次调用记录。"
        except (OSError, http.client.HTTPException):
            error = "企查查连接失败，请核对网络与本次调用记录。"
        # Raise outside the handler: even chained exceptions may carry the signed request.
        raise LedgerError(error)


def _decode(raw: bytes) -> dict[str, Any]:
    if len(raw) > _MAX_BYTES:
        raise LedgerError("企查查返回数据过大，请核对原始记录。")
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError):
        payload = None
    if not isinstance(payload, dict) or "Status" not in payload:
        raise LedgerError("企查查返回格式异常，无法核实本次结果。")
    if str(payload["Status"]) != "200":
        raise LedgerError("企查查查询未成功，请核对服务权限和剩余额度。")
    return payload
