"""0046 and 0068 documented variants, with the HTTP boundary replaced throughout."""

import json
from datetime import date, timedelta
from unittest.mock import patch

import pytest

from octop.infra.opportunities.qxy_insight import SECTIONS, inspect_section
from octop.infra.opportunities.qxy_open import QxyOpen
from octop.infra.opportunities.registry import candidates
from octop.infra.opportunities.workbook import LedgerError

_CODE = "91310000ABCDEFGH12"
_OTHER = "91310000ABCDEFGH99"
_DATE = "2025-03-01"
_PRIVATE = "拒绝输出的原始内容"
_PAGE = {"pageIndex": 1, "pageSize": 10, "totalRecords": 1}
_EMPTY = {"code": "100001", "success": False, "message": "查询无结果", "data": None}


def _ok(data: object, code: str = "2000") -> bytes:
    return json.dumps({"success": True, "code": code, "data": data}).encode()


@pytest.fixture
def api():
    with (
        patch.object(QxyOpen, "_token", return_value="test-token"),
        patch("octop.infra.opportunities.qxy_open._request") as wire,
    ):
        yield QxyOpen("test-key", "test-secret"), wire


def test_fuzzy_lookup_is_limited_and_never_orders_another_product(api):
    client, wire = api
    rows = [
        {"qyName": f"样例{i}有限公司", "nsrsbh": _CODE, "startDate": _DATE, "operName": _PRIVATE}
        for i in range(7)
    ]
    wire.return_value = _ok({**rows[0], "all": rows})
    report = candidates(client, "样例", provider="qxy-open")
    wire.assert_called_once()
    path, body, headers = wire.call_args.args
    assert path == "/v2/risk/hmd/qycx"
    assert json.loads(body) == {"qyName": "样例", "showAll": True}
    assert headers["req_sign"].startswith("API-SV1:test-key:")
    assert report["detail_requested"] is False
    assert _PRIVATE not in str(report) and _CODE not in str(report)
    assert len(report["candidates"]) == 5
    assert report["candidates"][0] == {
        "name": "样例0有限公司",
        "founded": _DATE,
        "code_tail": "GH12",
        "status": "未提供",
    }


def test_single_and_explicit_empty_search(api):
    client, wire = api
    wire.side_effect = [
        _ok({"qyName": "样例公司", "nsrsbh": "9131***", "operName": _PRIVATE}),
        _ok({"all": []}),
        json.dumps({"code": "NO_RESULT", "success": False, "data": None}).encode(),
        json.dumps({"code": "QY_NORESULT", "success": False, "data": None}).encode(),
    ]
    assert client.search("样例") == {
        "Status": "200",
        "Result": [{"Name": "样例公司", "CreditCode": "", "StartDate": "", "Status": "未提供"}],
    }
    for _ in range(3):
        assert client.search("样例") == {"Status": "200", "Result": []}


@pytest.mark.parametrize(
    "reply",
    [None, {}, [], {"all": {}}, {"all": [None]}, {"qyName": "样例公司", "startDate": "2025-02-30"}],
)
def test_invalid_fuzzy_reply_is_not_an_empty_list(api, reply):
    client, wire = api
    wire.return_value = _ok(reply)
    with pytest.raises(LedgerError):
        client.search("样例")


# Route, list container, one field from the provider schema. Keep these independent
# of the implementation so a typo cannot silently bill the wrong API.
_EXAMPLES: dict[str, tuple[str, str, dict[str, object]]] = {
    "annual": ("annualRpt", "", {"reportYear": "2024", "creditCode": _CODE}),
    "shareholders": ("shareholderInvest", "", {"investAmount": "30.5", "creditNo": _OTHER}),
    "executives": ("orgManagerAssociateEnt", "", {"shipList": [{"associateEnt": _PRIVATE}]}),
    "managers": ("keyPersonnelInfo", "items", {"perName": _PRIVATE, "isHistory": "0"}),
    "branches": ("branchInfo", "", {"branchCreditNo": _OTHER}),
    "investments": (
        "investmentAbroad",
        "investmentDetails",
        {"creditNo": _OTHER, "cancelDate": _DATE},
    ),
    "pledges": ("equityPledgeInfo", "items", {"stkPawnRegdate": _DATE}),
    "tax_a": ("taxpayerLevelA", "", {"levelAOfYear": "2024"}),
    "abnormal": ("exceptionList", "abnormalOperation", {"enrolNmLstDt": _DATE}),
    "serious": ("seriousIllegalBlackInfo", "items", {"illegalTime": _DATE}),
    "tax_illegal": ("taxBigIllegal", "items", {"illegalType": _PRIVATE}),
    "tax_abnormal": ("taxUnNormalInfo", "items", {"judgeDate": _DATE}),
    "tax_arrears": ("oweTaxInfo", "items", {"oweTaxesNotice": _DATE + "T00:00:00"}),
    "judgments": ("judgmentDoc", "items", {"judgmentDate": _DATE, "oriVerdictContent": _PRIVATE}),
    "cases": ("caseInfo", "items", {"startTime": _DATE}),
    "hearings": ("courtAnnouncementInfo", "items", {"courtTime": _DATE}),
    "freezes": ("judicialEquityFreeze", "list", {"freezeEndTime": _DATE}),
    "dishonest": ("dishonestyInfo", "items", {"noticeDate": _DATE}),
    "execution": ("executeInfo", "items", {"caseDate": _DATE}),
    "restricted": ("limitHighConsumerInfo", "", {"publishDate": _DATE}),
    "penalties": ("administrationPenalty", "items", {"punishDate": _DATE}),
    "licenses": ("administrativeLicense", "items", {"licenseEndDate": _DATE}),
    "certificates": ("certificateInfo", "items", {"endDate": _DATE}),
    "bids": ("bidInfo", "list", {"publishTime": _DATE + " 00:00:00"}),
    "patents": ("patentInfo", "items", {"authorizeDate": _DATE}),
    "patent_status": ("patentLawStatus", "items", {"legalStatus": _PRIVATE}),
    "trademarks": ("trademarkInfo", "items", {"applyYear": "2025"}),
    "copyrights": ("softwareCopyright", "items", {"publishDate": _DATE}),
    "websites": ("websiteInfo", "items", {"approveDate": _DATE}),
}
_PAGED = {
    "judgments",
    "cases",
    "hearings",
    "freezes",
    "certificates",
    "bids",
    "patents",
    "patent_status",
    "trademarks",
    "copyrights",
    "websites",
}


@pytest.mark.parametrize("section", _EXAMPLES)
def test_each_section_uses_only_its_documented_route_and_typed_facts(api, section):
    client, wire = api
    assert set(SECTIONS) == set(_EXAMPLES)
    route, container, row = _EXAMPLES[section]
    rows = [{**row, "address": _PRIVATE, "operName": _PRIVATE, "caseNo": _PRIVATE}]
    data: object
    if container == "list":
        data = {"list": rows, "page": _PAGE}
    elif container == "items":
        data = {"items": rows, "total": "1"}
    else:
        data = {container: rows} if container else rows
    wire.return_value = _ok(data, "7" if section == "penalties" else "2000")
    result = inspect_section(client, _CODE, section)
    wire.assert_called_once()
    path, body, _ = wire.call_args.args
    assert path == f"/v2/insight/{route}"
    use_code = section in {"annual", "managers", "pledges", "hearings", "freezes", "bids"}
    params = {"creditCode" if use_code else "creditNo": _CODE}
    if section in _PAGED:
        params.update(pageIndex="1", pageSize="10")
    if section == "bids":
        today = date.today()
        params.update(
            pubStartDate=(today - timedelta(days=29)).isoformat(), pubEndDate=today.isoformat()
        )
    assert json.loads(body) == params
    assert result["complete"] is True and result["total"] == 1 and len(result["facts"]) == 1
    assert _PRIVATE not in str(result) and _OTHER not in str(result) and _CODE not in str(result)


def test_chinese_labels_and_amount_units_are_preserved_without_untrusted_text(api):
    client, wire = api
    wire.side_effect = [
        _ok(
            [
                {
                    "holderName": _PRIVATE,
                    "creditNo": _OTHER,
                    "investAmount": "3.2",
                    "realInvestAmount": "0.00",
                    "investDate": _DATE,
                    "historyFlag": "1",
                }
            ]
        ),
        _ok(
            {
                "items": [
                    {
                        "creditCode": _CODE,
                        "oweTaxType": "增值税",
                        "oweTaxAmount": "403.00",
                        "oweTaxUnit": "元",
                        "oweTaxesNotice": _DATE + "T00:00:00",
                        "corporateIDNumber": _PRIVATE,
                    },
                    {
                        "oweTaxAmount": "100",
                        "oweTaxUnit": _PRIVATE,
                        "oweTaxType": _PRIVATE,
                        "oweTaxesNotice": _DATE,
                    },
                ],
                "total": "2",
            }
        ),
        _ok({"creditNo": _CODE, "items": [{"enterDate": _DATE, "dropDate": "2025-03-05"}]}),
    ]
    assert inspect_section(client, _CODE, "shareholders")["facts"] == [
        {
            "序号": 1,
            "认缴额（万元）": "3.2",
            "实缴额（万元）": "0.00",
            "认缴日期": _DATE,
            "历史记录": "是",
        }
    ]
    assert inspect_section(client, _CODE, "tax_arrears")["facts"] == [
        {"序号": 1, "税种": "增值税", "欠税合计（元）": "403.00", "公告日期": _DATE},
        {"序号": 2, "公告日期": _DATE},
    ]
    assert inspect_section(client, _CODE, "abnormal")["facts"] == [
        {"序号": 1, "列入日期": _DATE, "移除日期": "2025-03-05"}
    ]


def test_patent_history_exposes_only_latest_notice_and_never_assumes_validity(api):
    client, wire = api
    history = [
        {"notice_date": _DATE, "law_state": "授权", "law_info": _PRIVATE},
        {"notice_date": "2024-01-01", "law_state": "公开"},
    ]
    wire.side_effect = [
        _ok({"total": "1", "items": [{"legalStatus": json.dumps(history)}]}),
        _ok({"investmentDetails": [{"investmentRatio": "0.0947368939", "companyName": _PRIVATE}]}),
    ]
    assert inspect_section(client, _CODE, "patent_status")["facts"] == [
        {"序号": 1, "最近公告日期": _DATE, "公告事项": "授权"}
    ]
    assert inspect_section(client, _CODE, "investments")["facts"] == [
        {"序号": 1, "投资比例（原值）": "0.0947368939"}
    ]


def test_no_result_is_distinct_from_unknown_total_and_partial_records(api):
    client, wire = api
    wire.side_effect = [
        json.dumps(_EMPTY).encode(),
        _ok({"items": [], "total": "0"}),
        _ok({"items": [{"startDate": _DATE}]}),
        _ok({"items": [{"startDate": _DATE}], "total": 51}),
        _ok([{"reportYear": "2024"}] * 11),
    ]
    for _ in range(2):
        assert inspect_section(client, _CODE, "certificates") == {
            "total": 0,
            "complete": True,
            "facts": [],
        }
    page = inspect_section(client, _CODE, "certificates")
    assert page["count_scope"] == "page" and page["total"] == 1 and not page["complete"]
    partial = inspect_section(client, _CODE, "certificates")
    assert partial["total"] == 51 and not partial["complete"] and "count_scope" not in partial
    capped = inspect_section(client, _CODE, "annual")
    assert capped["total"] == 11 and not capped["complete"] and len(capped["facts"]) == 10
    assert wire.call_count == 5


@pytest.mark.parametrize("code, section", [("123", "branches"), (_CODE, "../info"), (_CODE, [])])
def test_invalid_input_never_reaches_provider(api, code, section):
    client, wire = api
    with pytest.raises(LedgerError):
        inspect_section(client, code, section)
    wire.assert_not_called()


@pytest.mark.parametrize(
    "section, data",
    [
        ("annual", [{"reportYear": "2024", "creditCode": _OTHER}]),
        ("tax_arrears", {"items": [{"creditCode": _OTHER, "oweTaxesNotice": _DATE}]}),
        ("abnormal", {"creditCode": _OTHER, "abnormalOperation": []}),
        ("serious", {}),
        ("tax_abnormal", None),
        ("tax_a", [{"levelAOfYear": "2025\n" + _PRIVATE}]),
        ("shareholders", [{"investAmount": "13800138000"}]),
        ("executives", [{"shipList": "oops"}]),
        ("cases", {"items": [None]}),
        ("cases", {"items": [{"bad": _PRIVATE}]}),
        ("cases", {"items": [{"startTime": []}]}),
        ("cases", {"items": [{"startTime": _DATE}] * 11}),
        ("cases", {"items": [], "total": "1"}),
        ("cases", {"items": [], "total": False}),
        ("cases", {"items": [], "total": "-1"}),
        ("cases", {"items": [{"startTime": _DATE}], "total": 0}),
        ("freezes", {"list": [], "page": {**_PAGE, "pageIndex": 2, "totalRecords": 0}}),
        ("freezes", {"list": [], "page": {**_PAGE, "pageIndex": True, "totalRecords": 0}}),
        ("freezes", {"list": [], "page": {**_PAGE, "pageSize": 15, "totalRecords": 0}}),
    ],
)
def test_malformed_or_cross_company_records_fail_closed(api, section, data):
    client, wire = api
    wire.return_value = _ok(data)
    with pytest.raises(LedgerError) as exc:
        inspect_section(client, _CODE, section)
    assert _PRIVATE not in str(exc.value) and _OTHER not in str(exc.value)
    wire.assert_called_once()


@pytest.mark.parametrize(
    "payload",
    [
        {**_EMPTY, "message": "余额不足" + _PRIVATE},
        {**_EMPTY, "success": True},
        {**_EMPTY, "data": {}},
        {"msg": None, "code": "2000", "data": {"items": []}},
        {"code": "0", "data": {"items": []}},
        {"code": "7", "success": True, "data": {"items": []}},
        {"code": "NO_RESULT", "success": False, "data": None},
    ],
)
def test_empty_and_product_success_exceptions_are_scoped(api, payload):
    client, wire = api
    wire.return_value = json.dumps(payload).encode()
    with pytest.raises(LedgerError) as exc:
        inspect_section(client, _CODE, "tax_illegal")
    assert _PRIVATE not in str(exc.value)
    wire.assert_called_once()
