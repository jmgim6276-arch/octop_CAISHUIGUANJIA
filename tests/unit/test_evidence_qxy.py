"""Only mock application credentials and the documented 0052 wire format."""

import json
from unittest.mock import patch

import pytest

from octop.infra.evidence.qxy import QxyError, QxyLegislation
from octop.infra.opportunities import qxy_open
from octop.infra.opportunities.workbook import LedgerError

_POLICY = {
    "id": "1204336209929963777",
    "title": "关于测试政策的通知",
    "summary": "第三条<b>废止</b>。",
    "documentNumber": "财税〔2017〕58号",
    "documentIssuingAgency": "财政部,国家税务总局",
    "publicationTime": "2017-07-11",
    "periodStartDate": "2017/07/11",
    "periodEndDate": "2099/12/31",
    "effective": "部分失效",
}
_DETAIL = {
    **_POLICY,
    "area": "全国适用",
    "tax": "增值税",
    "industry": "建筑业",
    "content": (
        '<p>第一条&nbsp;正文<a href="https://example.invalid">链接</a></p>'
        "<script>private</script><style>private</style><!--private-->"
        "<p>第二条<br>注释</p><table><tr><td>12</td><td>34</td></tr></table>"
    ),
    "attachmentInfo": "private",
}


def _reply(data, **flags):
    return json.dumps({"code": "0", "data": data, **flags}).encode()


@pytest.fixture
def wire(monkeypatch):
    monkeypatch.setattr(qxy_open, "_cached", None)
    with patch("http.client.HTTPSConnection", autospec=True) as https:
        connection = https.return_value
        connection.getresponse.return_value.status = 200
        responses = [
            _reply({"access_token": "fake-token", "expires_in": 900000}, success=True, code="2000")
        ]
        connection.getresponse.return_value.read.side_effect = lambda _: responses.pop(0)
        yield https, responses


def test_signed_search_and_detail_share_application_login(wire):
    https, responses = wire
    responses.extend([_reply({"list": [_POLICY], "total": "1"}), _reply(_DETAIL)])
    client = QxyLegislation("fake-app", "fake-secret")
    records = client.search(
        "营改增",
        area="北京市",
        tax="增值税",
        start_date="2017-01-01",
        end_date="2017-12-31",
        limit=3,
    )
    assert records == [
        {
            "source": "企享云法规库",
            "policy_id": _POLICY["id"],
            "title": _POLICY["title"],
            "document_number": _POLICY["documentNumber"],
            "agency": _POLICY["documentIssuingAgency"],
            "publication_date": "2017-07-11",
            "valid_from": "2017-07-11",
            "valid_until": "2099-12-31",
            "effective": "部分失效",
            "summary": "第三条废止。",
        }
    ]
    result = client.detail(policy_id=records[0]["policy_id"])
    assert result["content"] == "第一条 正文链接\n第二条\n注释\n12 | 34 |"
    assert result["tax"] == "增值税" and result["industry"] == "建筑业"
    assert "private" not in str(result) and "https:" not in str(result)
    assert all(c.args == ("api.qixiangyun.com",) for c in https.call_args_list)
    login, search, detail = https.return_value.request.call_args_list
    assert login.args == ("POST", "/v2/public/oauth2/login")
    assert search.args == ("POST", "/v2/legislation/listPage")
    assert detail.args == ("POST", "/v2/legislation/detail")
    body = json.loads(search.kwargs["body"])
    assert body["areas"] == ["北京市"] and body["taxes"] == ["增值税"]
    assert body["pageNo"] == 1 and body["pageSize"] == 3
    assert body["publicationTimeStart"] == "2017-01-01"
    assert body["publicationTimeEnd"] == "2017-12-31"
    assert body["appPolicyKeywordDTOs"] == [{"type": 2, "text": "营改增"}]
    assert json.loads(detail.kwargs["body"]) == {"id": _POLICY["id"]}
    for request in (search, detail):
        assert request.kwargs["headers"]["req_sign"].startswith("API-SV1:fake-app:")
        assert request.kwargs["headers"]["access_token"] == "fake-token"
        assert "fake-secret" not in str(request)


def test_document_number_and_bounded_text(wire):
    https, responses = wire
    responses.append(_reply({**_DETAIL, "content": "甲" * 8001}, code="2000", success=True))
    result = QxyLegislation("fake", "test").detail(document_number="财税〔2017〕58号")
    assert len(result["content"]) <= 8000 and result["content"].endswith("（已截断）")
    assert result["truncated"] == "true"
    assert json.loads(https.return_value.request.call_args.kwargs["body"]) == {
        "documentNumber": "财税〔2017〕58号"
    }


@pytest.mark.parametrize(
    "bad",
    [
        {"keyword": "客户名称"},
        {"keyword": "甲乙有限公司"},
        {"keyword": "个人所得税 13812345678"},
        {"keyword": "个人所得税 138 1234 5678"},
        {"keyword": "ABC123456789012345"},
        {"keyword": "增值税", "area": "深圳市\n手机号"},
        {"keyword": "增值税", "tax": "a@example.com"},
        {"keyword": "增值税", "limit": 11},
        {"keyword": "增值税", "limit": True},
        {"keyword": "增值税", "end_date": "2026-02-29"},
        {"keyword": "增值税", "start_date": "2026-06-01", "end_date": "2026-05-01"},
        {"policy_id": "13812345678"},
        {"policy_id": "91310000ABCDEFGH12"},
        {"policy_id": "1", "document_number": "财税〔2017〕58号"},
        {"document_number": "甲乙有限公司税号"},
        {},
    ],
)
def test_private_or_invalid_input_does_not_even_log_in(wire, bad):
    https, _ = wire
    client = QxyLegislation("fake", "test")
    with pytest.raises(QxyError):
        if "keyword" in bad:
            client.search(**bad)
        else:
            client.detail(**bad)
    https.assert_not_called()


@pytest.mark.parametrize(
    "wrong",
    [
        {"policy_id": "1354569356436642304"},
        {"document_number": "财税〔2017〕59号"},
    ],
)
def test_reject_unrelated_policy(wire, wrong):
    _, responses = wire
    responses.append(_reply(_DETAIL))
    with pytest.raises(QxyError, match="不一致"):
        QxyLegislation("fake", "test").detail(**wrong)


@pytest.mark.parametrize(
    "invalid",
    [
        _reply({"list": [], "total": "1"}),
        _reply({"list": [], "total": False}),
        _reply({"list": [], "total": "0"}, success=False),
        _reply({"list": [None], "total": "1"}),
        _reply({"list": [{**_POLICY, "id": 123}], "total": "1"}),
        _reply({"list": [{**_POLICY, "summary": {}}], "total": "1"}),
        _reply({"list": [{**_POLICY, "periodEndDate": "2021/12/33"}], "total": "1"}),
        _reply({"list": [{**_POLICY, "title": "API-SV1:fake-app:private"}], "total": "1"}),
        _reply({}, code="40101", message="private"),
        b"private",
        b"x" * 2097153,
    ],
    ids=[
        "inconsistent",
        "bool",
        "failed",
        "null",
        "id",
        "summary",
        "date",
        "echo",
        "denied",
        "json",
        "large",
    ],
)
def test_invalid_or_denied_results_fail_without_leaks_or_retry(wire, invalid):
    https, responses = wire
    responses.append(invalid)
    with pytest.raises(QxyError) as error:
        QxyLegislation("fake", "private").search("营改增")
    assert error.value.__context__ is None and "private" not in str(error.value)
    assert https.return_value.request.call_count == 2


def test_empty_search_and_business_api_keep_separate_success_contracts(wire):
    _, responses = wire
    responses.extend([_reply({"total": "0", "list": []}), _reply({"entityName": "示例"})])
    assert QxyLegislation("fake", "test").search("营改增") == []
    with pytest.raises(LedgerError):
        qxy_open.QxyOpen("fake", "test").profile("示例")
