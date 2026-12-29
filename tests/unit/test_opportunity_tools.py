"""Isolated opportunity expert calls, including resumed approvals and scope checks."""

import json
from io import BytesIO
from types import SimpleNamespace

import pytest
from deepagents.backends.local_shell import LocalShellBackend
from deepagents.middleware.filesystem import FilesystemPermission
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from octop_harness.backends.workspace import BackendWorkspace
from openpyxl import load_workbook

from octop.config import OctopConfig
from octop.infra.agents.workspace.file_policy import WorkspaceFilePolicy
from octop.infra.customers.service import CustomerArchive
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import RepoBundle, SharedServices
from octop.infra.opportunities import OpportunityService, template_bytes
from octop.infra.opportunities.tool import needs_approval, opportunity_tool
from octop.infra.utils.paths import PathLayout

SOURCE = "商机台账/样本.xlsx"
SCAN = {"action": "scan", "source_path": SOURCE, "confirmed": True}


@pytest.fixture
def local(tmp_path):
    paths = PathLayout(tmp_path / "home")
    db = SqlitePool(paths.db)
    run_migrations(db)
    services = SharedServices(paths, OctopConfig(), RepoBundle.from_pool(db))
    uid = services.user_repo.create(username="advisor", role="user")
    services.user_repo.create(username="other", role="user")
    services.agent_repo.create(agent_id="LEAD01", user_id=uid, name="商机管理")
    for key, user, channel in (
        ("chat", uid, "dashboard"),
        ("other", 2, "dashboard"),
        ("im", uid, "im"),
    ):
        services.thread_repo.insert(
            thread_id=key, agent_id="LEAD01", user_id=user, channel_type=channel, session_key=key
        )
    root = tmp_path / "workspace"
    root.mkdir()
    ws = BackendWorkspace(
        LocalShellBackend(root_dir=str(root), virtual_mode=True), root, system_files_path=".kxcz"
    )
    tool = opportunity_tool(services, "LEAD01", ws, WorkspaceFilePolicy(ws, None))
    try:
        yield services, ws, tool
    finally:
        db.close()


def workbook():
    book = load_workbook(BytesIO(template_bytes()))
    book["客户"].append(["A", "保密单位", "服务", "江苏", "秘密访谈", "2026-12-16", "秘密变化"])
    book["客户"].append(["B", "保密乙公司", "", "", "", "", "未核实的变化"])
    book["跟进"].append(["A|经营|", "已确认", "保密人员", "2099-01-01", "秘密备注"])
    book["专业预警"].append(["A", "2026", "授权", "2099-12-31", "内控", "内部资料", "底稿"])
    book["产品库"]["B2"] = "定制保密产品"
    return book


def save(book):
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def call(tool, args, cid="", **config):
    # Real ToolNode injects the checkpointed human message after a HITL resume.
    turn = HumanMessage(content="操作", additional_kwargs={"customer_id": cid} if cid else {})
    request = AIMessage(content="", tool_calls=[{"name": tool.name, "args": args, "id": "1"}])
    graph = StateGraph(MessagesState)
    graph.add_node("tools", ToolNode([tool]))
    graph.set_entry_point("tools")
    result = graph.compile().invoke(
        {"messages": [turn, request]},
        config={"configurable": {"thread_id": "chat", **config}},
    )
    return json.loads(result["messages"][-1].content)


def test_private_template_scan_follow_and_rescan(local):
    services, ws, tool = local
    assert "messages" not in tool.tool_call_schema.model_json_schema()["properties"]
    assert not needs_approval(SimpleNamespace(tool_call={"args": {}}))
    for action in ("scan", "follow", "template"):
        assert needs_approval(SimpleNamespace(tool_call={"args": {"action": action}}))
        assert "error" in call(tool, {"action": action})
    assert not ws.exists("商机台账")
    template = call(tool, {"action": "template", "confirmed": True}, user="1")
    assert ws.exists("商机台账")
    (path,) = template["artifacts"]
    assert path.startswith("outputs/") and "客户" in load_workbook(BytesIO(ws.download_bytes(path)))
    raw = save(workbook())
    ws.upload_bytes(SOURCE, raw)
    assert "error" in call(tool, SCAN, conversation_mode="ask")
    result = call(tool, SCAN)
    assert result["scope"] == "batch" and result["has_issues"]
    assert result["counts"] == {"sales": 1}
    assert "保密" not in json.dumps(result, ensure_ascii=False)
    assert "秘密" not in json.dumps(result, ensure_ascii=False)
    item = result["items"][0]
    modify = {"action": "follow", "item_id": item["id"], "status": "报价"}
    assert "error" in call(tool, modify)
    assert call(tool, {**modify, "confirmed": True})["status"] == "报价"
    again = call(tool, {**SCAN, "authorized": True})
    assert again["counts"] == {"review": 1, "sales": 1}
    review = next(r for r in again["items"] if r["kind"] == "review")
    assert "error" in call(tool, {**modify, "item_id": review["id"], "confirmed": True})
    saved = OpportunityService(services.paths.root, 1).list_items()
    lead = next(r for r in saved["items"] if r["kind"] == "sales")
    assert (lead["status"], lead["owner"], lead["note"], lead["next_date"]) == (
        "报价",
        "保密人员",
        "秘密备注",
        "2099-01-01",
    )
    assert ws.download_bytes(SOURCE) == raw


def test_external_lookup_is_approved_scoped_and_joined_to_followups(local, monkeypatch):
    from datetime import date

    from octop.infra.connectors.crypto import encrypt_credentials
    from octop.infra.opportunities.qcc_open import QccOpen

    services, ws, tool = local
    company = "虚构演示公司"
    cid = CustomerArchive(services).create_customer(1, {"name": company})["id"]
    request = {
        "action": "public_changes",
        "company": company,
        "provider": "qcc-open",
        "public_approved": True,
        "confirmed": True,
        "page_limit": 1,
    }
    assert needs_approval(SimpleNamespace(tool_call={"args": request}))
    assert "error" in call(tool, request, cid)
    repo = services.connector_repo
    credentials = {"app_key": "dummyKey", "secret_key": "dummySecret"}
    for uid in (2, 1):
        key = f"id{uid}"
        repo.create(
            instance_id=key,
            user_id=uid,
            kind="qcc-open",
            display_name="本机测试",
            mcp_server_name=key,
        )
        repo.upsert_credentials(
            instance_id=key, blob=encrypt_credentials(services.secret_repo, credentials)
        )
        if uid == 2:
            services.user_repo.set_permissions(1, ["connectors"])
            assert not call(tool, {"action": "public_sources"})["providers"]

    calls = []
    code = "91110105697678742F"

    def profile(self, value):
        calls.append(value)
        return {
            "Result": {"Name": company, "CreditCode": code, "Status": "存续", "Address": "原始地址"}
        }

    def changes(self, value, page):
        calls.append((value, page))
        return {
            "Paging": {"PageSize": 10, "PageIndex": 1, "TotalRecords": 1},
            "Result": [
                {
                    "ChangeDate": date.today().isoformat(),
                    "ProjectName": "住所变更",
                    "BeforeList": ["原始地址"],
                    "AfterList": ["新址含敏感字段"],
                }
            ],
        }

    monkeypatch.setattr(QccOpen, "profile", profile)
    monkeypatch.setattr(QccOpen, "changes", changes)
    assert call(tool, {"action": "public_sources"})["providers"] == ["qcc-open"]
    for invalid in (
        {"company": "另一家企业"},
        {"public_approved": False},
        {"page_limit": 0},
        {"confirmed": False},
        {"provider": "qxy-open"},
        {"company": code},
    ):
        assert "error" in call(tool, {**request, **invalid}, cid)
    assert "error" in call(tool, request, cid, conversation_mode="ask")
    assert not calls
    result = call(tool, request, cid)
    assert calls == [company, (code, 1)] and result["complete"] and result["saved"]
    assert "原始地址" not in str(result) and "dummy" not in str(result) and code not in str(result)
    (item,) = result["items"]
    assert item["category"] == "注册地址" and item["question"]
    assert "company" not in item and item["kind"] == "verification"
    view = call(tool, {}, cid)
    assert view["items"][0]["id"] == item["id"] and company not in str(view)
    assert not call(tool, request)["saved"] and not call(tool, {})["items"]
    services.user_repo.set_permissions(1, [])
    assert "error" in call(tool, request, cid)
    assert len(calls) == 4


def test_public_changes_uses_only_approved_qixiangyun_business_routes(local, monkeypatch):
    from datetime import date

    from octop.infra.connectors.crypto import encrypt_credentials
    from octop.infra.opportunities import qxy_open

    services, _, tool = local
    services.user_repo.set_permissions(1, ["connectors"])
    repo = services.connector_repo
    repo.create(
        instance_id="qy", user_id=1, kind="qxy-open", display_name="商事", mcp_server_name="qy"
    )
    repo.upsert_credentials(
        instance_id="qy",
        blob=encrypt_credentials(
            services.secret_repo, {"app_key": "public-test", "secret_key": "test-only"}
        ),
    )
    company = "示例服务有限公司"
    code = "91110105697678742F"
    calls = []

    def answer(endpoint, body, headers):
        calls.append((endpoint, json.loads(body)))
        if endpoint == "/v2/public/oauth2/login":
            data = {"access_token": "testtoken", "expires_in": 3600000}
        elif endpoint == "/v2/risk/hmd/qycx":
            data = {"all": [{"qyName": company, "nsrsbh": code, "phone": "隐私电话"}]}
        elif endpoint == "/v2/insight/info":
            data = {"entityName": company, "creditCode": code, "registerDate": "2015-04-01"}
        elif endpoint == "/v2/insight/alterInfo":
            data = {
                "page": {"pageSize": 10, "pageIndex": 1, "totalRecords": 1},
                "list": [
                    {
                        "changeDate": date.today().isoformat(),
                        "changeItem": "经营范围",
                        "beforeContent": "旧业务",
                        "afterContent": "含未验证的外部文字",
                    }
                ],
            }
        else:
            raise AssertionError(endpoint)
        return json.dumps({"success": True, "code": "2000", "data": data}).encode()

    monkeypatch.setattr(qxy_open, "_cached", None)
    monkeypatch.setattr(qxy_open, "_request", answer)
    req = {
        "action": "public_changes",
        "provider": "qxy-open",
        "company": company,
        "confirmed": True,
        "public_approved": True,
        "page_limit": 1,
    }
    result = call(tool, {**req, "action": "public_search", "company": "示例"})
    assert result["candidates"][0]["name"] == company and not result["detail_requested"]
    assert "0046" in result["source"] and code not in str(result) and "隐私电话" not in str(result)
    assert calls[1:] == [("/v2/risk/hmd/qycx", {"qyName": "示例", "showAll": True})]
    report = call(tool, req)
    assert report["complete"] and report["source"].startswith("企享云")
    assert report["items"][0]["category"] == "经营范围"
    assert report["registration_status"] == "未提供"
    assert calls[2:] == [
        ("/v2/insight/info", {"name": company}),
        ("/v2/insight/alterInfo", {"creditCode": code, "pageIndex": "1", "pageSize": "10"}),
    ]
    assert not any(s in str(report) for s in ("testtoken", "外部文字", "旧业务", "test-only"))
    services.thread_repo.update_composer("chat", hitl_policy=json.dumps({"mode": "allow_all"}))
    assert "逐次审批" in call(tool, req)["error"]
    assert len(calls) == 4


def test_existing_desk_snapshots_are_owner_and_customer_scoped(local):
    services, ws, tool = local
    archive = CustomerArchive(services)
    cid = archive.create_customer(1, {"name": "保密单位"})["id"]
    foreign = archive.create_customer(2, {"name": "保密单位"})["id"]
    book = workbook()
    book["客户"].delete_rows(3)
    service = OpportunityService(services.paths.root, 1)
    old = service.scan(save(book), customer_id=cid, customer_name="保密单位")
    assert call(tool, {}, cid)["items"][0]["id"] == old["items"][0]["id"]
    assert call(tool, {})["total"] == 0
    for kwargs in ({"user": "2"}, {"thread_id": "other"}, {"thread_id": "im"}, {"customer_id": ""}):
        assert "error" in call(tool, {}, cid, **kwargs)
    assert "error" in call(tool, {}, foreign)
    ws.upload_bytes(SOURCE, save(workbook()))
    assert "error" in call(tool, SCAN, cid)
    assert call(tool, {}, cid)["total"] == 1
    assert call(tool, {})["total"] == 0


def test_only_authorized_local_workbook_paths(local):
    services, ws, tool = local
    ws.upload_bytes(SOURCE, save(workbook()))
    for path in (
        "inbound/test.xlsx",
        "../样本.xlsx",
        "商机台账/../样本.xlsx",
        "商机台账/样本.xlsm",
        "商机台账/C:样本.xlsx",
        str(ws.workspace_dir / SOURCE),
    ):
        assert "error" in call(tool, {**SCAN, "source_path": path})
    deny = FilesystemPermission(operations=["read"], paths=["/**"], mode="deny")
    blocked = opportunity_tool(services, "LEAD01", ws, WorkspaceFilePolicy(ws, [deny]))
    assert "error" in call(blocked, SCAN)
    assert call(tool, {})["total"] == 0


def test_automatic_session_approval_cannot_write(local):
    services, ws, tool = local
    for policy in ({"mode": "allow_all"}, {"mode": "allow_tools", "tools": [tool.name]}):
        services.thread_repo.update_composer("chat", hitl_policy=json.dumps(policy))
        result = call(tool, {"action": "template", "confirmed": True})
        assert "逐次审批" in result["error"]
        assert not ws.exists("商机台账")
        assert call(tool, {})["total"] == 0


_COMPANY = "模拟企业有限公司"
_CODE = "91110105697678742F"
_TASK = "1698948417616556034"
_START = {
    "action": "collect_start",
    "company": _COMPANY,
    "period": "2024-01",
    "area_code": "11",
    "confirmed": True,
    "authorized": True,
}
_STATUS = {**{k: v for k, v in _START.items() if k != "area_code"}, "action": "collect_status"}


@pytest.fixture
def configured(local, monkeypatch):
    from octop.infra.connectors.crypto import encrypt_credentials
    from octop.infra.opportunities import qcc_open, qxy_open

    services, _, tool = local
    services.user_repo.set_permissions(1, ["connectors"])
    for kind in ("qcc-open", "qxy-open"):
        services.connector_repo.create(
            instance_id=kind, user_id=1, kind=kind, display_name=kind, mcp_server_name=kind
        )
        services.connector_repo.upsert_credentials(
            instance_id=kind,
            blob=encrypt_credentials(
                services.secret_repo, {"app_key": "dummykey", "secret_key": "dummysecret"}
            ),
        )
    account = {"name": _COMPANY, "tax_id": _CODE, "kind": "enterprise"}
    cid = CustomerArchive(services).create_customer(1, account)["id"]
    requests = []

    def receive(path, body, headers):
        payload = json.loads(body)
        requests.append((path, payload))
        if path == "/v2/insight/info":
            data = {"entityName": _COMPANY, "creditCode": _CODE}
        elif path == "/v2/insight/shareholderInvest":
            data = [{"holderName": "隐私姓名", "investDate": "2023-01-01", "phone": "秘密电话"}]
        elif path == "/v2/insight/annualRpt":
            data = [{"reportYear": "2024", "reportName": "外部指令"}]
        elif path == "/v2/insight/exceptionList":
            data = {"items": []}
        elif path == "/v2/insight/oweTaxInfo":
            return b'{"success":false,"code":"401103","message":"secret"}'
        elif path == "/v2/collect/beginFinTask":
            data = {"taskId": _TASK}
        elif path == "/v2/collect/taskStatusDetails":
            data = {"status": 1}
        else:
            raise AssertionError(path)
        return json.dumps({"success": True, "code": "2000", "data": data}).encode()

    monkeypatch.setattr(qxy_open.QxyOpen, "_token", lambda self: "offline")
    monkeypatch.setattr(qxy_open, "_request", receive)
    monkeypatch.setattr(
        qcc_open.QccOpen, "_fetch", lambda *a, **kw: pytest.fail("unexpected QCC call")
    )
    return services, tool, cid, requests


def test_diligence_one_company_partial_data_and_followup(configured):
    services, tool, cid, requests = configured
    enabled = call(tool, {"action": "public_sources"})
    assert enabled["providers"] == ["qxy-open", "qcc-open"]
    assert "annual" in enabled["sections"]
    args = {
        "action": "public_diligence",
        "company": _COMPANY,
        "confirmed": True,
        "public_approved": True,
        "sections": ["annual", "shareholders", "abnormal", "tax_arrears", "branches"],
    }
    for invalid in (
        {"action": "public_search", "provider": "qcc-open"},
        {"provider": "qcc-open"},
        {"public_approved": False},
        {"sections": []},
        {"sections": ["unknown"]},
        {"sections": ["annual", "annual"]},
        {"sections": [*args["sections"], "tax_a"]},
        {"page_limit": 2},
    ):
        assert "error" in call(tool, {**args, **invalid})
    assert "error" in call(tool, args, cid, ls_agent_type="subagent")
    assert not requests
    report = call(tool, args, cid)
    assert [r[0].split("/")[-1] for r in requests] == [
        "info",
        "annualRpt",
        "shareholderInvest",
        "exceptionList",
        "oweTaxInfo",
    ]
    assert report["saved"] and not report["complete"] and report["not_requested"] == ["branches"]
    assert report["sections"]["abnormal"]["total"] == 0
    assert (
        "error" in report["sections"]["tax_arrears"]
        and "total" not in report["sections"]["tax_arrears"]
    )
    assert not any(s in str(report) for s in ("隐私姓名", "秘密电话", "外部指令", "secret", _CODE))
    (item,) = report["items"]
    assert item["status"] == "待核实" and item["score"] == 0 and item["suggested_owner"]
    assert item["kind"] == "verification" and "股东" in item["source"]
    assert (
        call(
            tool,
            {"action": "follow", "confirmed": True, "item_id": item["id"], "status": "已确认"},
            cid,
        )["status"]
        == "已确认"
    )
    repeated = call(tool, {**args, "sections": ["shareholders"]}, cid)
    assert repeated["items"][0]["status"] == "已确认" and repeated["complete"]
    assert call(tool, {}, cid)["total"] == 1 and not call(tool, {})["items"]
    archive = CustomerArchive(services)
    archive.update_customer(1, cid, {"tax_id": "91310000717881185A"})
    requests.clear()
    assert "error" in call(tool, args, cid) and len(requests) == 1


def test_0050_approved_task_only_no_replay_or_foreign_receipt(configured, monkeypatch):
    from octop.infra.opportunities.qxy_collect import QxyCollect

    services, tool, cid, requests = configured
    for invalid in (
        {"confirmed": False},
        {"authorized": False},
        {"public_approved": True, "authorized": False},
        {"area_code": ""},
        {"area_code": "00"},
        {"period": "2099-01"},
        {"period": "2024-13"},
        {"provider": "qcc-open"},
        {"company": "其他企业"},
        {"resubmit": True},
    ):
        assert "error" in call(tool, {**_START, **invalid}, cid)
    assert "error" in call(tool, _START)
    assert "error" in call(tool, _STATUS, cid)
    assert not requests
    submitted = call(tool, _START, cid)
    assert submitted["status"] == "submitted" and _TASK not in str(submitted)
    assert requests[0][1] == {"name": _COMPANY}
    assert requests[1][1]["nsrsbh"] == _CODE and requests[1][1]["cjyfq"] == "202401"
    service = OpportunityService(services.paths.root, 1)
    ticket = service.collection_ticket(cid, "2024-01")
    assert ticket and _TASK not in ticket and _CODE not in ticket
    for retry in (False, True):
        assert "error" in call(tool, {**_START, "resubmit": retry}, cid)
    assert len(requests) == 2
    archive = CustomerArchive(services)
    other = archive.create_customer(1, {"name": _COMPANY, "tax_id": _CODE})["id"]
    service.replace_ticket(other, "2024-01", "", ticket)
    assert "error" in call(tool, _STATUS, other)
    assert "error" in call(tool, {**_STATUS, "period": "2024-02"}, cid)
    archive.update_customer(1, cid, {"tax_id": "91310000717881185A"})
    assert "error" in call(tool, _STATUS, cid)
    archive.update_customer(1, cid, {"tax_id": _CODE})
    assert len(requests) == 2
    assert call(tool, _STATUS, cid)["status"] == "pending"
    assert requests[-1][1] == {"nsrsbh": _CODE, "taskId": _TASK}
    result_args = {**_STATUS, "action": "collect_result"}
    assert call(tool, result_args, cid)["status"] == "pending" and len(requests) == 4
    monkeypatch.setattr(
        QxyCollect,
        "check",
        lambda *args: {
            "status": "partial",
            "tax_returns": None,
            "sales_invoices": 2,
            "purchase_invoices": 0,
            "financial_reports": 1,
            "private": "秘密",
        },
    )
    result = call(tool, result_args, cid)
    assert result["status"] == "partial" and result["tax_returns"] is None and result["review"]
    assert result["purchase_invoices"] == 0 and "缺项" in str(result["review"])
    assert not any(s in str(result) for s in ("秘密", _TASK, _CODE))
    assert not call(tool, {}, cid)["items"]
    book = workbook()
    book["客户"].delete_rows(3)
    book["客户"]["B2"] = _COMPANY
    service.scan(save(book), customer_id=cid, customer_name=_COMPANY)
    assert service.collection_ticket(cid, "2024-01") == ticket
    services.user_repo.set_permissions(1, [])
    assert "error" in call(tool, _STATUS, cid) and len(requests) == 4
    service.purge(cid)
    assert service.collection_ticket(cid, "2024-01") == ""


def test_uncertain_0050_submission_requires_manual_reconciliation(configured, monkeypatch):
    from octop.infra.opportunities import collection
    from octop.infra.opportunities.qxy_collect import QxyCollect
    from octop.infra.opportunities.workbook import LedgerError

    _, tool, cid, requests = configured
    original = QxyCollect.start

    def timeout(*args):
        raise LedgerError("敏感回执")

    monkeypatch.setattr(QxyCollect, "start", timeout)
    assert "订单" in call(tool, _START, cid)["error"]
    monkeypatch.setattr(QxyCollect, "start", original)
    assert "error" in call(tool, {**_START, "resubmit": True}, cid)
    monkeypatch.setattr(collection, "time", SimpleNamespace(time=lambda: 9_000_000_000))
    assert "error" in call(tool, _START, cid)
    assert len(requests) == 1
    assert call(tool, {**_START, "resubmit": True}, cid)["status"] == "submitted"
    assert len(requests) == 3


def test_external_opportunity_approval_bound_to_sections_and_month(monkeypatch):
    from octop.infra.agents.security import action_confirmation as approval

    policy = approval.ActionPolicy(SimpleNamespace())
    assert policy.reason("manage_opportunities", {"action": "public_sources"}) is None
    for action in (
        "public_search",
        "public_changes",
        "public_diligence",
        "collect_start",
        "collect_status",
        "collect_result",
    ):
        args = {"action": action, "company": _COMPANY, "source_path": "私有台账"}
        if action == "public_diligence":
            args["sections"] = ["shareholders"]
        elif action.startswith("collect"):
            args["period"] = "2024-01"
        operation = {"id": "once", "name": "manage_opportunities", "args": args}
        state = {"messages": [AIMessage(content="", tool_calls=[operation])]}
        state.update(approval.ActionPlanMiddleware(policy).after_model(state, None))
        (review,) = state["action_review"].values()
        assert review["requires_confirmation"] and "私有台账" not in str(review)
        assert "企享云" in review["description"] and _COMPANY in review["description"]
        if "sections" in args:
            assert "股东" in review["description"]
        monkeypatch.setattr(approval, "interrupt", lambda _: {"decisions": [{"type": "approve"}]})
        middleware = approval.ActionConfirmationMiddleware(policy)
        approved = middleware.after_model(state, None)
        assert not middleware._blocked(SimpleNamespace(state=approved, tool_call=operation))
        for replacement in (
            {"company": "另一户"},
            {"period": "2024-02"},
            {"sections": ["tax_arrears"]},
            {"provider": "qcc-open"},
            {"resubmit": True},
        ):
            changed = {**operation, "args": {**args, **replacement}}
            assert middleware._blocked(SimpleNamespace(state=approved, tool_call=changed))
