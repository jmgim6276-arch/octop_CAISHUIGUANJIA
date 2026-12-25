"""Offline 0050 contract tests. Only invented, single-month receipts are used."""

import json
from datetime import date
from unittest.mock import patch

import pytest

from octop.infra.opportunities import qxy_open
from octop.infra.opportunities.qxy_collect import QxyCollect
from octop.infra.opportunities.workbook import LedgerError

_CODE = "91310000ABCDEFGH12"
_OTHER = "91310000ABCDEFGH13"
_PERIOD = "2024-02"
_TASK = "1701169470436978689"
_ARGS = (_CODE, _PERIOD, _TASK)
_STATUS = "/v2/collect/taskStatusDetails"
_TAX = "/v2/collect/tax/getTaxInfo"
_INVOICE = "/v2/collect/invoice/getCollectTaskPageData"
_LOGIN = {"access_token": "test-token", "expires_in": 3600000}
_PRIVATE = "private-fixture-must-not-escape"


def _ok(data):
    return json.dumps({"success": True, "code": "2000", "data": data}).encode()


@pytest.fixture(autouse=True)
def wire(monkeypatch):
    monkeypatch.setattr(qxy_open, "_cached", None)
    with patch.object(qxy_open, "_request", autospec=True) as request:
        yield request


@pytest.fixture
def client():
    return QxyCollect("collect-app", "fake-secret")


@pytest.fixture
def tax():
    def report(task, table):
        return {
            "taskType": task,
            "nsrsbh": _CODE,
            "resultType": "0",
            "ssqq": "2024-02-01",
            "ssqz": "2024-02-29",
            "taxRq": "2024-03-12",
            "pdfFileUrl": _PRIVATE,
            "resultData": [{"tableType": table, "data": {"raw": _PRIVATE}}],
        }

    return {
        "status": 3,
        "statusDetails": {
            "main": 3,
            "sb": {"status": 3, "groupStatusDetail": {"TAX_ZZS": 3, "FIN_RPT": 3}},
        },
        "result": {
            "sb": {
                "taxRptList": [report("TAX_ZZS", "ZZS_YBNSR_ZB"), report("TAX_SDS", "SDS_Y_YJNS")],
                "finRptList": [report("FIN_RPT", "CWBB_XQY_QYZZ_LRB")],
            }
        },
    }


@pytest.fixture
def invoices():
    return {
        "status": 3,
        "statusDetails": {
            "main": 3,
            "fp": {
                "status": 3,
                "loginCode": "2000",
                "groupStatusDetail": {"XGJFP": {"code": "2000", "hasLoginErr": "0", "status": 3}},
            },
        },
        "result": {
            "fp": {
                "jxxFileDownLoad": {
                    "isFileAvailable": True,
                    "downloadLink": "https://example.invalid/" + _PRIVATE,
                    "cxrqq": "202402",
                    "cxrqz": "202402",
                    "monthCount": {"total": 7, "202402_jx": 0, "202402_xx": 7},
                },
                "ygxFileDownLoad": {"monthCount": {"total": 39}},
            }
        },
    }


def test_create_sends_only_authorized_custom_groups_and_one_month(client, wire):
    wire.side_effect = [_ok(_LOGIN), _ok({"taskId": _TASK})]
    assert client.start(_CODE, _PERIOD, "3101") == _TASK
    login, begin = wire.call_args_list
    assert login.args[0] == "/v2/public/oauth2/login"
    assert begin.args[0] == "/v2/collect/beginFinTask"
    assert begin.args[2]["req_sign"].startswith("API-SV1:collect-app:")
    assert json.loads(begin.args[1]) == {
        "nsrsbh": _CODE,
        "areaCode": "3101",
        "cjyfq": "202402",
        "cjyfz": "202402",
        "bbcjrqlx": "0",
        "ywqqmxModel": "0",
        "ywqqmx": {
            "fp": ["XGJFP"],
            "sb": ["BDA0610600", "BDA0611224", "BDA0611159", "BDA0611038", "CWBBSB"],
        },
    }


@pytest.mark.parametrize(
    "args",
    [
        ("企业简称", _PERIOD, "31"),
        (_CODE, "2020-01", "31"),
        (_CODE, "2024-02-01", "31"),
        (_CODE, "2024-13", "31"),
        (_CODE, "2099-12", "31"),
        (_CODE, date.today().strftime("%Y-%m"), "31"),
        (_CODE, _PERIOD, "310"),
        (_CODE, _PERIOD, "31\n"),
        (_CODE, _PERIOD, "江苏"),
    ],
)
def test_invalid_scope_never_connects(client, wire, args):
    with pytest.raises(LedgerError):
        client.start(*args)
    wire.assert_not_called()


@pytest.mark.parametrize("task", [None, True, 1.5, -1, "0", "01", "9" * 21, _PRIVATE, "123\n"])
def test_reject_unbound_or_malformed_task(client, wire, task):
    with pytest.raises(LedgerError):
        client.check(_CODE, _PERIOD, task)
    wire.assert_not_called()
    wire.side_effect = [_ok(_LOGIN), _ok({"taskId": task})]
    with pytest.raises(LedgerError) as exc:
        client.start(_CODE, _PERIOD, "31")
    assert _PRIVATE not in str(exc.value)
    assert wire.call_count == 2


@pytest.mark.parametrize(
    "override",
    [{"nsrsbh": _OTHER}, {"cjyfq": "202401"}, {"cjyfz": "202403"}, {"areaCode": "32"}],
)
def test_reject_inconsistent_creation_echo(client, wire, override):
    wire.side_effect = [_ok(_LOGIN), _ok({"taskId": _TASK, **override})]
    with pytest.raises(LedgerError, match="不符"):
        client.start(_CODE, _PERIOD, "31")


def test_status_only_never_reads_payload(client, wire):
    wire.side_effect = [
        _ok(_LOGIN),
        _ok(
            {
                "status": 3,
                "statusDetails": {
                    "main": "3",
                    "mainStatusCode": "2000",
                    "sb": {"status": "3", "loginCode": "2000"},
                    "fp": {"status": "3", "loginCode": "2000"},
                },
                "result": _PRIVATE,
            }
        ),
    ]
    assert client.status(*_ARGS) == "complete"
    _, request = wire.call_args_list
    assert request.args[0] == _STATUS
    assert json.loads(request.args[1]) == {"taskId": _TASK, "nsrsbh": _CODE}


@pytest.mark.parametrize(
    ("data", "state"),
    [
        ({"status": 1}, "pending"),
        ({"status": -1}, "failed"),
        ({"status": 0}, "failed"),
        ({"status": 2}, "failed"),
        ({"status": 3, "statusDetails": {"main": 2, "mainStatusCode": "8000"}}, "failed"),
        ({"status": 3, "statusDetails": {"main": 2, "mainStatusCode": "5000"}}, "partial"),
        ({"status": 3, "statusDetails": {"main": 3, "sb": {"status": 2}}}, "partial"),
        (
            {"status": 3, "statusDetails": {"main": 3, "fp": {"status": 3, "loginCode": "8000"}}},
            "partial",
        ),
    ],
)
def test_no_result_calls_before_success(client, wire, data, state):
    wire.side_effect = [_ok(_LOGIN), _ok(data)]
    assert client.check(*_ARGS) == {
        "status": state,
        "sales_invoices": None,
        "purchase_invoices": None,
        "tax_returns": None,
        "financial_reports": None,
    }
    assert wire.call_count == 2


@pytest.mark.parametrize(
    "override",
    [{"status": True}, {"status": 4}, {"taskId": "123"}, {"nsrsbh": _OTHER}, {"cjyfq": "202401"}],
)
def test_malformed_or_cross_task_status_aborts(client, wire, override):
    wire.side_effect = [_ok(_LOGIN), _ok({"status": 3, **override})]
    with pytest.raises(LedgerError):
        client.check(*_ARGS)
    assert wire.call_count == 2


def test_real_tax_envelope_verified_zero_and_minimal_result(client, wire, tax, invoices):
    wire.side_effect = [
        _ok(_LOGIN),
        _ok({"status": 3, "taskId": _TASK, "nsrsbh": _CODE}),
        json.dumps({"code": "2000", "msg": None, "data": tax}).encode(),
        _ok(invoices),
    ]
    assert client.check(*_ARGS) == {
        "status": "complete",
        "sales_invoices": 7,
        "purchase_invoices": 0,
        "tax_returns": 2,
        "financial_reports": 1,
    }
    assert [(x.args[0], json.loads(x.args[1])) for x in wire.call_args_list[1:]] == [
        (_STATUS, {"nsrsbh": _CODE, "taskId": _TASK}),
        (_TAX, {"nsrsbh": _CODE, "taskId": _TASK}),
        (_INVOICE, {"nsrsbh": _CODE, "taskId": int(_TASK)}),
    ]


@pytest.mark.parametrize("override", [{"code": "5000"}, {"msg": _PRIVATE}, {"success": False}])
def test_failed_tax_envelope_never_discloses_provider_text(client, wire, tax, override):
    response = {"code": "2000", "msg": None, "data": tax, **override}
    wire.side_effect = [_ok(_LOGIN), _ok({"status": 3}), json.dumps(response).encode()]
    with pytest.raises(LedgerError) as exc:
        client.check(*_ARGS)
    assert _PRIVATE not in str(exc.value)
    assert wire.call_count == 3


@pytest.mark.parametrize("field,value", [("nsrsbh", _OTHER), ("nsrsbh", None), ("taskId", 11)])
def test_cross_company_record_aborts_before_fetching_invoices(client, wire, tax, field, value):
    tax["result"]["sb"]["finRptList"][0][field] = value
    wire.side_effect = [_ok(_LOGIN), _ok({"status": 3}), _ok(tax)]
    with pytest.raises(LedgerError, match="不符"):
        client.check(*_ARGS)
    assert wire.call_count == 3


@pytest.mark.parametrize("mutate", ["empty", "missing", "partial", "failed_group", "too_many"])
def test_unconfirmed_taxpayer_never_uses_untagged_invoice_counts(client, wire, tax, mutate):
    group = tax["result"]["sb"]
    if mutate == "empty":
        group.update(taxRptList=[], finRptList=[])
    elif mutate == "partial":
        tax["status"] = 1
    elif mutate == "failed_group":
        tax["statusDetails"]["sb"]["groupStatusDetail"]["FIN_RPT"] = 2
    elif mutate == "too_many":
        group.update(taxRptList=group["taxRptList"] * 51, finRptList=[])
    else:
        group.clear()
    wire.side_effect = [_ok(_LOGIN), _ok({"status": 3}), _ok(tax)]
    result = client.check(*_ARGS)
    assert result.pop("status") == "partial"
    assert set(result.values()) == {None}
    assert wire.call_count == 3


@pytest.mark.parametrize(
    "changes",
    [
        {"ssqq": "2024-01-01"},
        {"ssqz": "2024-02-28"},
        {"resultType": "1"},
        {"taskType": "TAX_XFS"},
        {"resultData": []},
        {"resultData": [{"tableType": "SDS_Y_YJNS"}]},
        {"resultData": [{"tableType": "SDS_N_NSSBB"}]},
    ],
)
def test_unconfirmed_tax_counts_not_zero(client, wire, tax, invoices, changes):
    tax["result"]["sb"]["taxRptList"][1].update(changes)
    wire.side_effect = [_ok(_LOGIN), _ok({"status": 3}), _ok(tax), _ok(invoices)]
    result = client.check(*_ARGS)
    assert result["status"] == "partial"
    assert result["tax_returns"] is None
    assert result["financial_reports"] == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"cxrqq": "202401"},
        {"cxrqz": "202403"},
        {"isFileAvailable": False},
        {"monthCount": {}},
        {"monthCount": {"total": 7, "202402_xx": 7}},
        {"monthCount": {"total": 7, "202402_jx": False, "202402_xx": 7}},
        {"monthCount": {"total": 9, "202402_jx": 1, "202402_xx": 7}},
        {"monthCount": {"total": 7, "202402_jx": -1, "202402_xx": 8}},
        {"monthCount": {"total": 7, "202401_jx": 0, "202402_jx": 0, "202402_xx": 7}},
    ],
)
def test_incomplete_invoice_month_cannot_imply_zero(client, wire, tax, invoices, changes):
    invoices["result"]["fp"]["jxxFileDownLoad"].update(changes)
    wire.side_effect = [_ok(_LOGIN), _ok({"status": 3}), _ok(tax), _ok(invoices)]
    result = client.check(*_ARGS)
    assert result["status"] == "partial"
    assert result["sales_invoices"] is result["purchase_invoices"] is None


def test_invoice_echo_verified_before_summary(client, wire, tax, invoices):
    invoices["result"]["fp"]["jxxFileDownLoad"]["nsrsbh"] = _OTHER
    wire.side_effect = [_ok(_LOGIN), _ok({"status": 3}), _ok(tax), _ok(invoices)]
    with pytest.raises(LedgerError, match="不符"):
        client.check(*_ARGS)


def test_failed_invoice_subgroup_disallows_successful_looking_counts(client, wire, tax, invoices):
    invoices["statusDetails"]["fp"]["groupStatusDetail"]["XGJFP"]["hasLoginErr"] = "1"
    wire.side_effect = [_ok(_LOGIN), _ok({"status": 3}), _ok(tax), _ok(invoices)]
    result = client.check(*_ARGS)
    assert result["status"] == "partial"
    assert result["sales_invoices"] is result["purchase_invoices"] is None


def test_checked_invoice_group_does_not_confirm_incoming_and_outgoing(client, wire, tax, invoices):
    invoices["statusDetails"]["fp"]["groupStatusDetail"] = {"YGXFP": 3}
    wire.side_effect = [_ok(_LOGIN), _ok({"status": 3}), _ok(tax), _ok(invoices)]
    result = client.check(*_ARGS)
    assert result["status"] == "partial"
    assert result["sales_invoices"] is result["purchase_invoices"] is None


def test_failed_creation_cannot_be_saved_as_a_real_task(client, wire):
    wire.side_effect = [_ok(_LOGIN), _ok({"taskId": _TASK, "status": -1})]
    with pytest.raises(LedgerError, match="回执"):
        client.start(_CODE, _PERIOD, "31")
