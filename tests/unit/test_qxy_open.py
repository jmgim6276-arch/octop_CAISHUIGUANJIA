"""Public registration API examples only. Neither network access nor tax login is needed."""

import json
import time
from unittest.mock import patch

import pytest

from octop.infra.opportunities.qxy_open import QxyOpen
from octop.infra.opportunities.workbook import LedgerError

_NAME = "示例有限公司"
_CODE = "91310000ABCDEFGH12"
_LOGIN = {"access_token": "test-token", "expires_in": 1296000000}


def _ok(data):
    return json.dumps({"success": True, "code": "2000", "data": data}).encode()


@pytest.fixture
def wire():
    with patch("http.client.HTTPSConnection", autospec=True) as https:
        conn = https.return_value
        conn.getresponse.return_value.status = 200
        yield https


def test_signed_profile_does_not_assume_a_masked_company_is_active(wire):
    conn = wire.return_value
    conn.getresponse.return_value.read.side_effect = [
        _ok(_LOGIN),
        _ok({"entityName": _NAME, "creditCode": "9111********90", "registerDate": "2020-05-01"}),
    ]
    with patch("time.time", return_value=1700000000.25):
        result = QxyOpen("fake-app", "fake-secret").profile(_NAME)
    assert result == {
        "Status": "200",
        "Result": {
            "Name": _NAME,
            "CreditCode": "9111********90",
            "Status": "未提供",
            "StartDate": "2020-05-01",
        },
    }
    assert all(
        c.args == ("api.qixiangyun.com",) and c.kwargs["timeout"] == 8 for c in wire.call_args_list
    )
    login, profile = conn.request.call_args_list
    assert login.args == ("POST", "/v2/public/oauth2/login")
    assert json.loads(login.kwargs["body"]) == {
        "grant_type": "client_credentials",
        "client_appkey": "fake-app",
        "client_secret": "645a7b7fb529174747d98a430e8d7fce",
    }
    assert profile.args == ("POST", "/v2/insight/info")
    assert json.loads(profile.kwargs["body"]) == {"name": _NAME}
    headers = profile.kwargs["headers"]
    assert headers["req_date"] == "1700000000250"
    assert headers["access_token"] == "test-token"
    assert headers["req_sign"] == "API-SV1:fake-app:YTU5YTc2OWE4ZjY3MGYwOTFlMTljNDFlOWY2MDU3N2U="
    assert "fake-secret" not in str(conn.request.call_args_list)
    assert conn.close.call_count == 2


def test_changes_send_verified_code_and_normalize_before_and_after(wire):
    conn = wire.return_value
    conn.getresponse.return_value.read.side_effect = [
        _ok(_LOGIN),
        _ok({"entityName": _NAME, "creditCode": _CODE, "revokeDate": "2021-03-01"}),
        _ok(
            {
                "page": {"totalRecords": 11, "pageIndex": 2, "pageSize": 10},
                "list": [
                    {
                        "changeDate": "2021-01-10",
                        "changeItem": "注册资本",
                        "changeType": "注册资金变更",
                        "beforeContent": "100万元",
                        "afterContent": "200万元",
                    }
                ],
            }
        ),
    ]
    client = QxyOpen("fake2", "secret")
    assert client.profile(_CODE)["Result"]["Status"] == "吊销"
    result = QxyOpen("fake2", "secret").changes(_CODE, 2)
    assert result == {
        "Status": "200",
        "Paging": {"TotalRecords": 11, "PageIndex": 2, "PageSize": 10},
        "Result": [
            {
                "ProjectName": "注册资本",
                "ChangeSubject": "注册资金变更",
                "ChangeDate": "2021-01-10",
                "BeforeList": ["100万元"],
                "AfterList": ["200万元"],
            }
        ],
    }
    _, profile, changes = conn.request.call_args_list
    assert json.loads(profile.kwargs["body"]) == {"creditNo": _CODE}
    assert changes.args == ("POST", "/v2/insight/alterInfo")
    assert json.loads(changes.kwargs["body"]) == {
        "creditCode": _CODE,
        "pageIndex": "2",
        "pageSize": "10",
    }


def test_no_records_only_for_explicit_empty_first_page(wire):
    read = wire.return_value.getresponse.return_value.read
    empty = '{"code":"100001","success":false,"data":null,"message":"查询无结果"}'.encode()
    read.side_effect = [
        _ok(_LOGIN),
        empty,
        empty,
        empty,
        _ok({}),
        _ok({"list": [], "page": {"pageIndex": True}}),
    ]
    client = QxyOpen("empty", "secret")
    with pytest.raises(LedgerError, match="主体"):
        client.profile(_NAME)
    assert client.changes(_CODE, 1) == {
        "Status": "200",
        "Paging": {"PageIndex": 1, "PageSize": 10, "TotalRecords": 0},
        "Result": [],
    }
    for page in (2, 1, 1):
        with pytest.raises(LedgerError):
            client.changes(_CODE, page)


def test_cache_expires_and_rotated_credentials_do_not_share_login(wire):
    reply = _ok({"entityName": _NAME, "cancelDate": "2020-01-01"})
    login = _ok({"access_token": "fake-token", "expires_in": 5000})
    conn = wire.return_value
    conn.getresponse.return_value.read.side_effect = [
        login,
        reply,
        reply,
        login,
        reply,
        login,
        reply,
    ]
    with patch("octop.infra.opportunities.qxy_open.time", wraps=time) as clock:
        clock.monotonic.side_effect = [1, 2, 7, 8]
        for secret in ("a", "a", "a", "b"):
            result = QxyOpen("rotate", secret).profile(_NAME)
            assert result["Result"]["Status"] == "注销"
    assert [c.args[1].split("/")[-1] for c in conn.request.call_args_list] == [
        "login",
        "info",
        "info",
        "login",
        "info",
        "login",
        "info",
    ]


@pytest.mark.parametrize(
    ("status", "data", "prompt"),
    [
        (302, b"private", "响应"),
        (403, b"private", "权限"),
        (429, b"private", "频繁"),
        (200, b"x" * 2097153, "过大"),
        (200, b"private", "格式"),
        (200, b"[]", "格式"),
        (200, _ok({"error_msg": "private"}), "认证"),
        (200, b'{"code":"400429","success":false,"message":"private"}', "频繁"),
        (200, b'{"code":"401103","success":false,"message":"private"}', "权限"),
        (200, TimeoutError("private"), "超时"),
    ],
    ids=[
        "redirect",
        "http-denied",
        "http-rate",
        "large",
        "text",
        "array",
        "login",
        "rate",
        "app-denied",
        "timeout",
    ],
)
def test_failures_are_safe_and_never_redirect_or_retry(wire, status, data, prompt):
    conn = wire.return_value
    conn.getresponse.return_value.status = status
    conn.getresponse.return_value.read.side_effect = [data]
    with pytest.raises(LedgerError, match=prompt) as caught:
        QxyOpen("failed", "private").profile(_NAME)
    assert "private" not in str(caught.value) and caught.value.__context__ is None
    conn.request.assert_called_once()
    conn.close.assert_called_once()


def test_permission_denial_does_not_trigger_new_login_or_automatic_retry(wire):
    conn = wire.return_value
    denied = b'{"code":"401103","success":false,"message":"private"}'
    expired = b'{"code":"40101","success":false}'
    conn.getresponse.return_value.read.side_effect = [
        _ok(_LOGIN),
        denied,
        expired,
        _ok(_LOGIN),
        _ok({"entityName": _NAME}),
    ]
    client = QxyOpen("denial", "secret")
    with pytest.raises(LedgerError, match="信用代码"):
        client.changes("9111********90", 1)
    conn.request.assert_not_called()
    for count in (2, 3):
        with pytest.raises(LedgerError, match="权限"):
            client.profile(_NAME)
        assert conn.request.call_count == count
        assert conn.request.call_args.args == ("POST", "/v2/insight/info")
    assert client.profile(_NAME)["Result"]["Name"] == _NAME
    assert conn.request.call_count == 5
