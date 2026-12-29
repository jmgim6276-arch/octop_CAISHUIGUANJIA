"""Verify request contracts without making live or billable calls."""

import json
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest

from octop.infra.opportunities.qcc_open import QccOpen
from octop.infra.opportunities.workbook import LedgerError


@pytest.fixture
def wire():
    with patch("http.client.HTTPSConnection", autospec=True) as https:
        connection = https.return_value
        connection.getresponse.return_value.status = 200
        yield https


def test_signed_public_queries(wire):
    api = QccOpen("fake-app", "fake-secret")
    keyword = "示例 & 研发"
    code = "91310000EXAMPLE123"
    requests = [
        (api.search, (keyword,), "/FuzzySearch/GetList", {"searchKey": keyword, "pageIndex": "1"}),
        (api.profile, (code,), "/ECIV4/GetBasicDetailsByName", {"keyword": code}),
        (
            api.changes,
            (code, 2),
            "/ECIChange/GetList",
            {"searchKey": code, "pageIndex": "2", "pageSize": "10"},
        ),
    ]
    for method, args, endpoint, query in requests:
        connection = wire.return_value
        payload = {"Status": "200", "Result": [{"Name": keyword}], "Paging": {"PageIndex": 1}}
        connection.getresponse.return_value.read.return_value = json.dumps(payload).encode()
        with patch("time.time", return_value=1700000000.25):
            assert method(*args) == payload
        wire.assert_called_once()
        assert wire.call_args.args == ("api.qichacha.com",)
        assert 0 < wire.call_args.kwargs["timeout"] <= 15
        connection.set_debuglevel.assert_called_once_with(0)
        connection.request.assert_called_once()
        verb, url = connection.request.call_args.args
        assert verb == "GET"
        assert urlsplit(url).path == endpoint
        assert parse_qs(urlsplit(url).query) == {
            k: [v] for k, v in {"key": "fake-app", **query}.items()
        }
        headers = connection.request.call_args.kwargs["headers"]
        assert headers["Timespan"] == "1700000000"
        assert headers["Token"] == "2AB0DEC07147261677A019411A11FF95"
        assert "fake-secret" not in str(connection.request.call_args)
        connection.close.assert_called_once()
        wire.reset_mock()


@pytest.mark.parametrize(
    ("status", "data", "part"),
    [
        (302, b"fake-app", "响应"),
        (429, b"fake-secret", "频繁"),
        (403, b"fake-app", "权限"),
        (500, b"fake-app", "响应"),
        (200, b'{"Status": "501", "Message": "fake-app"}', "查询"),
        (200, b'{"Status": "201", "Message": "fake-app"}', "查询"),
        (200, b'{"Status": "200", "Result": "fake-app"}' + b" " * 2097152, "过大"),
        (200, b'{"secret": "fake-secret"}', "格式"),
        (200, b"[]", "格式"),
        (200, b"fake-secret", "格式"),
    ],
    ids=[
        "redirect",
        "limit",
        "denied",
        "outage",
        "error",
        "unknown",
        "large",
        "missing",
        "array",
        "text",
    ],
)
def test_unusable_response_is_not_an_empty_result(wire, caplog, status, data, part):
    connection = wire.return_value
    response = connection.getresponse.return_value
    response.status = status
    response.read.return_value = data
    with pytest.raises(LedgerError, match=part) as exc:
        QccOpen("fake-app", "fake-secret").profile("示例")
    assert "fake-" not in str(exc.value) + caplog.text
    connection.request.assert_called_once()
    connection.close.assert_called_once()
    if status == 200:
        response.read.assert_called_once_with(2 * 1024 * 1024 + 1)


def test_failed_request_does_not_retry_or_expose_request_details(wire, caplog):
    connection = wire.return_value
    connection.request.side_effect = TimeoutError("https://api.qichacha.com/?key=fake-app")
    with pytest.raises(LedgerError, match="超时") as exc:
        QccOpen("fake-app", "fake-secret").changes("示例", 1)
    assert "fake-" not in str(exc.value) + caplog.text
    assert exc.value.__context__ is None
    connection.request.assert_called_once()
    connection.close.assert_called_once()
