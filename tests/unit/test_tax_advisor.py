"""Tax Advisor integration without private files, installed applications or model calls."""

from __future__ import annotations

import io
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.runtime import Runtime

from octop.infra.taxdesk import embedded, runtime
from octop.infra.taxdesk.advisor import Analysis
from octop.infra.taxdesk.tools import TaxAdvisorApproval, analysis_tool, calculation_tools
from tests.unit.test_customer_archive_integration import app_for, archive  # noqa: F401

ROOT = "/api/tax-desk/advisor"
DIVIDEND = {"scenarioId": "dividend", "unit": "元", "confirmed": True, "values": {"gross": 10000}}


def fake_engine(component, body):
    if body["op"] == "calculate":
        assert component == "calculator"
        assert body["values"] == {"gross": 10000}
        return {
            "ok": True,
            "version": "ba24bf33",
            "title": "个人股东分红",
            "rows": [{"label": "税后分红", "value": 8000, "percent": False}],
            "notes": [],
            "basis": "样例",
            "detailText": "",
            "reportText": "",
            "conclusion": "",
            "batchRows": [],
            "recordNames": [],
        }
    assert component == "analysis" and body["op"] == "invoice"
    assert body["first"] == ""
    source = Path(body["second"])
    assert source.name == "second.xlsx" and source.read_bytes() == b"invoice"
    return {
        "ok": True,
        "company": "虚构企业",
        "purchase": {"lines": 0},
        "sales": {
            "count": 1,
            "lines": 1,
            "amount": 1000.0,
            "tax": 60,
            "total": 1060,
            "negative": 0,
            "void": 0,
            "risk": 0,
            "exceptions": 0,
            "products": {"私有商品": 1000},
            "counterparties": {"私有买家": 1000},
        },
        "findings": [],
        "recommendations": [],
    }


async def test_tax_advisor_calculation_and_report_permissions(archive, monkeypatch):  # noqa: F811
    monkeypatch.setattr(runtime, "invoke", fake_engine)
    cid = archive.create_customer(1, {"name": "企业甲"})["id"]
    api = app_for(archive)
    spec = api.openapi()["paths"]
    assert all(
        spec[ROOT + path][method]["summary"]
        for path, method in (
            ("/calculate", "post"),
            ("/analyze", "post"),
            ("/reports", "get"),
            ("/embedded", "post"),
        )
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(api), base_url="http://test") as c:
        url = ROOT + "/calculate"
        for invalid in (
            {"confirmed": False},
            {"confirmed": "true"},
            {"title": "伪造"},
            {"unit": "万"},
            {"values": {"gross": True}},
            {"values": {"gross": "0"}},
        ):
            assert (await c.post(url, json={**DIVIDEND, **invalid})).status_code == 422
        direct = (await c.post(url, json=DIVIDEND)).json()
        assert "8,000.00" in direct["reportText"]
        assert calculation_tools()[1].invoke(DIVIDEND)["rows"] == direct["rows"]
        assert (await c.get(ROOT + "/reports")).json() == []
        params = {"customer_id": cid}
        other = {"x-test-user": "2"}
        assert (await c.post(url, json=DIVIDEND, params=params, headers=other)).status_code == 404
        saved = (await c.post(url, json=DIVIDEND, params=params)).json()
        history = (await c.get(ROOT + "/reports", params=params)).json()
        assert history[0]["id"] == saved["report_id"]
        assert (await c.get(ROOT + "/reports", headers=other)).json() == []
        assert (await c.get(ROOT + "/reports", params=params, headers=other)).status_code == 404
        assert (await c.get("/api/tax-desk/reports")).json() == []
        record = archive.repo.list_records("items", 1)[0]
        assert record["excluded"] and record["local_only"] and not record["text"]


async def test_invoice_authorization_subject_and_temporary_inputs(archive, monkeypatch):  # noqa: F811
    seen = []

    def inspect(component, body):
        seen.append(Path(body["second"]))
        return fake_engine(component, body)

    monkeypatch.setattr(runtime, "invoke", inspect)
    first = archive.create_customer(1, {"name": "企业甲"})["id"]
    second = archive.create_customer(1, {"name": "虚构企业"})["id"]
    data = {"module": "invoice", "industry": "other", "customer_id": first}
    files = {"second": ("客户名称.xlsx", b"invoice")}
    url = ROOT + "/analyze"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(archive)), base_url="http://test"
    ) as c:
        assert (await c.post(url, data=data, files=files)).status_code == 422
        assert not seen
        data["confirmed"] = "true"
        assert (
            await c.post(url, data=data, files={"second": ("bad.exe", b"x")})
        ).status_code == 422
        assert not seen
        assert (await c.post(url, data=data, files=files)).status_code == 422
        assert (await c.get(ROOT + "/reports")).json() == []
        data["customer_id"] = second
        response = await c.post(url, data=data, files=files)
        assert response.status_code == 200, response.text
        result = response.json()
        assert "私有买家" in result["reportText"] and "1,060.00" in result["summary"]
        assert "私有" not in result["summary"] and "虚构企业" not in result["summary"]
        assert len(seen) == 2 and all(not path.parent.exists() for path in seen)
        assert not (await c.get(ROOT + "/reports", params={"customer_id": first})).json()


async def test_embedded_desktop_only(archive, monkeypatch):  # noqa: F811
    calls = []
    monkeypatch.setenv("KXCZ_ADVISOR_HOST_PID", "125")
    monkeypatch.setenv("KXCZ_ADVISOR_HOST_HWND", "302")
    monkeypatch.setattr(embedded, "_HOST_KEY", "b" * 64)
    monkeypatch.setattr(embedded, "update", lambda *args: calls.append(args))
    frame = {
        "lease": "ddd5311a-6573-4bff-be83-d06a5b49a03a",
        "sequence": 1,
        "op": "mount",
        "bounds": [0.1, 0.05, 1, 1],
    }
    headers = {"X-KXCZ-Advisor-Host": "b" * 64}
    url = ROOT + "/embedded"
    for ip, code in (("192.0.2.10", 403), ("127.0.0.1", 200)):
        transport = httpx.ASGITransport(app_for(archive), client=(ip, 123))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            assert (await c.post(ROOT + "/open")).status_code == 404
            assert (await c.post(url, json=frame, headers=headers)).status_code == code
            assert (await c.post(url, json=frame)).status_code == 403
            assert (
                await c.post(url, json=frame, headers={**headers, "Sec-Fetch-Site": "cross-site"})
            ).status_code == 403
            for extra in (
                {"bounds": [0.2, 0.05, 1, 2]},
                {"host": 123},
                {"profile": 2},
                {"modules": ["smart-tax"]},
            ):
                assert (
                    await c.post(url, json={**frame, **extra}, headers=headers)
                ).status_code == (403 if code == 403 else 422)
    assert len(calls) == 1 and calls[0][0] == embedded.Host(125, 302) and calls[0][1] == 1


def test_surface_is_scoped_and_delayed_frames_do_not_revive_a_closed_view(monkeypatch):
    host = embedded.Host(123, 456)
    frame = embedded.Frame(
        lease="d223225b-7c2f-4db0-b899-0e13b467964e",
        sequence=1,
        op="mount",
        bounds=(0.2, 0.1, 1, 1),
    )
    sent = []
    stopped = []
    process = object()
    monkeypatch.setattr(embedded, "_surface", None)
    monkeypatch.setattr(embedded, "_start", lambda *args: process)
    monkeypatch.setattr(embedded, "_send", lambda _, msg: sent.append(msg["op"]))
    monkeypatch.setattr(embedded, "_finish", stopped.append)

    def step(op, seq, uid=1):
        embedded.update(host, uid, "user", frame.model_copy(update={"op": op, "sequence": seq}))

    step("mount", 1)
    step("hide", 3)
    step("place", 2)
    with pytest.raises(runtime.AdvisorUnavailable):
        step("place", 4, 2)
    step("close", 5, 2)
    assert not stopped
    step("close", 6)
    with pytest.raises(runtime.AdvisorUnavailable):
        step("place", 7)
    assert sent == ["place", "hide"] and stopped == [process]


def test_cleanup_after_native_error(monkeypatch):
    files = []

    def fail(component, payload):
        files.append(Path(payload["first"]))
        raise runtime.AdvisorUnavailable

    monkeypatch.setattr(runtime, "invoke", fail)
    with pytest.raises(runtime.AdvisorUnavailable):
        Analysis(module="financial", industry="other", confirmed=True).run(
            ("../../source.xlsx", io.BytesIO(b"x")), None
        )
    assert files[0].name == "first.xlsx" and not files[0].parent.exists()


def test_expert_requires_private_context_and_explicit_confirmation():
    thread = SimpleNamespace(
        user_id=1,
        channel_type="dashboard",
        agent_id="mine",
        conversation_mode="craft",
        hitl_policy=None,
    )
    agent = SimpleNamespace(is_shared=False, user_id=1)
    services = SimpleNamespace(
        thread_repo={"chat": thread}, agent_repo={"mine": agent}, customer_repo=None
    )
    tool = analysis_tool(services, "mine", None, None)
    args = {"action": "list", "messages": [HumanMessage(content="查询报告")]}
    config = {"configurable": {"thread_id": "chat"}}
    assert "error" in tool.invoke(args, config)
    assert "选择客户" in tool.invoke({**args, "confirmed": True}, config)["error"]
    thread.user_id = 2
    assert "本人" in tool.invoke({**args, "confirmed": True}, config)["error"]
    assert "messages" not in tool.tool_call_schema.model_json_schema()["properties"]


def test_advisor_approval_cannot_be_replaced_by_model_confirmation(monkeypatch):
    requests = []

    def reject(request):
        requests.extend(request["action_requests"])
        return {"decisions": [{"type": "reject"} for _ in request["action_requests"]]}

    monkeypatch.setattr("langchain.agents.middleware.human_in_the_loop.interrupt", reject)
    actions = ["list", "report", "financial", "invoice"]
    message = AIMessage(
        content="",
        tool_calls=[
            {"name": "tax_advisor_calculate", "id": "dividend", "args": DIVIDEND},
            *[
                {
                    "name": "tax_advisor_review",
                    "id": action,
                    "args": {"action": action, "confirmed": True},
                }
                for action in [*actions, "options"]
            ],
        ],
    )
    result = TaxAdvisorApproval().after_model({"messages": [message]}, Runtime())
    assert [item["name"] for item in requests] == ["tax_advisor_calculate"] + [
        "tax_advisor_review"
    ] * len(actions)
    rejected = result["messages"][1:]
    assert [msg.tool_call_id for msg in rejected] == ["dividend", *actions]
    assert all(msg.status == "error" for msg in rejected)
