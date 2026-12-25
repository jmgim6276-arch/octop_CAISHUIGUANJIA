"""Public changes remain checks until a professional verifies scope."""

from datetime import date
from io import BytesIO
from unittest.mock import Mock

import pytest
from openpyxl import load_workbook

from octop.infra.opportunities import OpportunityService, template_bytes
from octop.infra.opportunities.workbook import LedgerError

NAME = "演示甲有限责任公司"
TODAY = date.today().isoformat()


def ledger(*events):
    book = load_workbook(BytesIO(template_bytes()))
    book["客户"].append(["A", NAME])
    for row in events:
        book["工商变更"].append(["A", NAME, *row])
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def test_local_change_evidence_is_not_an_automatic_sale(tmp_path):
    service = OpportunityService(tmp_path, 1)
    entry = [TODAY, "注册资本变更", "50万元", "100万元", "登记回执"]
    state = service.scan(ledger(entry, entry), customer_id="a", customer_name=NAME)
    (item,) = state["items"]
    assert item["kind"] == "verification" and item["score"] == 0
    assert item["period"] == TODAY and item["category"] == "注册资本"
    assert item["question"] and item["owner"] and item["action"]
    assert item["status"] == "待核实" and "100万元" not in str(state)
    service.follow(item["id"], "排除", customer_id="a")
    again = service.scan(ledger(entry), customer_id="a", customer_name=NAME)
    assert again["items"][0]["status"] == "排除"


CODE = "91110105697678742F"


def provider():
    client = Mock()
    client.profile.return_value = {
        "Status": "200",
        "Result": {
            "Name": NAME,
            "CreditCode": CODE,
            "Status": "存续",
            "StartDate": "2017-01-02",
            "OperName": "不传法定代表人姓名",
            "Address": "不传详细地址",
            "Scope": "不传自由文本",
        },
    }
    return client


def page(number, event, *, total=2, day=TODAY):
    return {
        "Status": "200",
        "Paging": {"PageIndex": number, "PageSize": 1, "TotalRecords": total},
        "Result": [
            {
                "ProjectName": event,
                "ChangeDate": day,
                "BeforeList": ["原始敏感值"],
                "AfterList": ["新敏感值"],
                "ChangeSubject": event,
            }
        ],
    }


def test_search_only_returns_candidates_and_does_not_trigger_details():
    from octop.infra.opportunities.registry import candidates

    client = provider()
    profile = client.profile.return_value["Result"]
    client.search.return_value = {
        "Status": "200",
        "Result": [
            profile,
            {**profile, "Name": "演示乙有限公司", "CreditCode": "91310000717881185A"},
        ],
    }
    result = candidates(client, "演示")
    assert [r["name"] for r in result["candidates"]] == [NAME, "演示乙有限公司"]
    assert result["candidates"][0]["code_tail"] == CODE[-4:]
    assert CODE not in str(result) and "不传" not in str(result)
    client.profile.assert_not_called()
    client.changes.assert_not_called()


def test_exact_lookup_binds_subject_pages_and_limits_evidence(tmp_path):
    from octop.infra.opportunities.registry import lookup

    client = provider()
    client.changes.side_effect = [page(1, "注册地址变更"), page(2, "经营范围变更")]
    report = lookup(client, NAME, 2, "A")
    assert report["complete"] and report["total"] == 2 and report["pages"] == 2
    assert {r["category"] for r in report["items"]} == {"注册地址", "经营范围"}
    assert "不传" not in str(report) and "敏感值" not in str(report)
    assert report["company"] == NAME and report["code_tail"] == CODE[-4:]
    assert [call.args for call in client.changes.call_args_list] == [(CODE, 1), (CODE, 2)]
    client.profile.return_value["Result"]["Name"] = "演示另一户"
    with pytest.raises(LedgerError, match="一致"):
        lookup(client, NAME, 1, "A")
    assert client.changes.call_count == 2


def test_limits_missing_data_and_non_actionable_events():
    from octop.infra.opportunities.registry import lookup

    client = provider()
    client.changes.return_value = page(1, "股东变更")
    report = lookup(client, CODE, 1, "")
    assert not report["complete"] and report["total"] == 2 and "上限" in report["note"]
    assert len(report["items"]) == 1 and client.changes.call_count == 1
    client.changes.side_effect = [page(1, "地址变更"), LedgerError("超时")]
    partial = lookup(client, NAME, 2, "")
    assert not partial["complete"] and partial["pages"] == 1 and "超时" in partial["note"]
    client.changes.side_effect = [page(1, "地址变更"), page(2, "地址变更")]
    duplicate = lookup(client, NAME, 2, "")
    assert not duplicate["complete"] and len(duplicate["items"]) == 1
    client.changes.side_effect = [page(1, "未识别的记录"), page(2, "股东变更", day="2999-01-01")]
    unknown = lookup(client, NAME, 2, "")
    assert unknown["complete"] and unknown["skipped"] == 2 and not unknown["items"]
    client.changes.side_effect = [
        {"Result": [], "Paging": {"PageIndex": 1, "TotalRecords": 0, "PageSize": 10}}
    ]
    empty = lookup(client, NAME, 1, "")
    assert empty["total"] == 0 and empty["complete"] and empty["skipped"] == 0
    client.changes.side_effect = [{"Result": []}]
    assert not lookup(client, NAME, 1, "")["complete"]
    with pytest.raises(LedgerError):
        lookup(client, NAME, 4, "")
    with pytest.raises(LedgerError):
        lookup(client, "https://example.org/客户", 1, "")


def test_live_and_manual_checks_share_identity_without_replacing_workbook(tmp_path):
    from octop.infra.opportunities.registry import lookup

    client = provider()
    client.changes.return_value = page(1, "股东变更", total=1)
    checks = lookup(client, NAME, 1, "A")["items"]
    service = OpportunityService(tmp_path, 1)
    local = [TODAY, "注册地址变更", "地址一", "地址二", "工商登记"]
    service.scan(ledger(local), customer_id="A", customer_name=NAME)
    first = service.add_checks("A", NAME, checks)
    assert first[0]["status"] == "待核实"
    service.follow(first[0]["id"], "排除", customer_id="A")
    assert service.add_checks("A", NAME, checks)[0]["status"] == "排除"
    assert len(service.list_items("A")["items"]) == 2
    service.scan(
        ledger([TODAY, "股东变更", "原始敏感值", "新敏感值", "工商"]),
        customer_id="A",
        customer_name=NAME,
    )
    (item,) = service.list_items("A")["items"]
    assert item["status"] == "排除"
    service.scan(ledger(), customer_id="A", customer_name=NAME)
    assert service.list_items("A")["items"][0]["id"] == item["id"]
    assert not service.list_items()["items"]
    assert not OpportunityService(tmp_path, 2).list_items("A")["items"]
    service.merge("A", "B", "不是示例甲的客户")
    assert not service.list_items("B")["items"]
    with pytest.raises(LedgerError):
        service.add_checks("B", "未匹配的名称", checks)
