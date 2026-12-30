"""Private clause-library API, isolated previews, and DOCX integrations."""

from types import SimpleNamespace

import httpx
import pytest
from docx import Document
from fastapi import FastAPI
from tests.unit.contracts import test_workbench
from tests.unit.contracts.test_workbench import API, _auth, _save

from octop.api.app import _install_exception_handlers
from octop.api.middleware.jwt_auth import install as install_jwt_auth
from octop.api.routers.contract_rules import router
from octop.api.routers.contracts import router as contracts_router
from octop.infra.contracts.rule_library import RuleCard, RuleLibrary
from octop.infra.contracts.scan import _RULES
from octop.infra.contracts.service import ContractService
from octop.infra.users.manager import UserManager

services = test_workbench.services
BASE = API + "/rules"
CARD = {
    "group": "delivery",
    "title": "安装条件",
    "triggers": ["到场.*", "到场.*安装"],
    "reason": "确认安装环境",
    "scope": "采购",
    "level": "C",
    "level_b": "A",
}


@pytest.fixture
async def client(services):
    users = UserManager(services)
    await users.boot()
    app = FastAPI()
    app.state.octop_server = SimpleNamespace(services=services, user_manager=users, _started=True)
    _install_exception_handlers(app)
    install_jwt_auth(app, app.state.octop_server)
    app.include_router(router, prefix=BASE)
    app.include_router(contracts_router, prefix=API)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test", headers=_auth(services, 1)
    ) as http:
        yield http


async def test_builtin_examples_are_runnable_and_read_only(client):
    response = await client.get(BASE)
    entries = response.json()
    assert "no-store" in response.headers["cache-control"]
    assert {r["id"] for r in entries} == set(_RULES)
    for item in entries:
        assert item["builtin"] and "pattern" not in item
        data = {"key": item["id"], "text": item["triggers"][0]}
        [hit] = (await client.post(BASE + "/test", json=data)).json()
        assert hit["title"] == item["title"] and hit["source"] == item["source"]
    assert (await client.put(BASE + "/levy", json=CARD)).status_code == 403
    assert (await client.delete(BASE + "/levy")).status_code == 403
    assert (await client.get(API)).json() == []


async def test_private_edit_toggle_version_and_deletion(client, services):
    other = _auth(services, 2)
    result = await client.post(BASE, json=CARD)
    assert result.status_code == 201
    row = result.json()[0]
    assert row["triggers"] == CARD["triggers"] and not row["builtin"]
    assert all(item["builtin"] for item in (await client.get(BASE, headers=other)).json())
    link = BASE + "/" + row["id"]
    version = {"version": row["version"]}
    assert (await client.delete(link, params=version, headers=other)).status_code == 404
    assert (await client.put(link, params=version, headers=other, json=CARD)).status_code == 404
    edit = {**CARD, "title": "改名", "enabled": False}
    edited = (await client.put(link, params=version, json=edit)).json()[0]
    assert edited["title"] == "改名" and edited["enabled"] is False
    assert (await client.delete(link, params=version)).status_code == 409
    request = {"text": "采购到场.*安装"}
    assert (await client.post(BASE + "/test", json=request)).json() == []
    enabled = await client.put(link, params={"version": edited["version"]}, json=CARD)
    [hit] = (await client.post(BASE + "/test", json=request)).json()
    assert hit["quote"] == "到场.*安装"
    deleted = await client.delete(link, params={"version": enabled.json()[0]["version"]})
    assert all(row["builtin"] for row in deleted.json())


async def test_literal_only_scope_preview_and_invalid_cards(client):
    for extra in (
        {"title": " "},
        {"triggers": [" "]},
        {"triggers": ["x"] * 9},
        {"triggers": []},
        {"triggers": ["a\nb"]},
        {"builtin": True},
        {"reason": ""},
        {"suggestion": "a\tb"},
    ):
        assert (await client.post(BASE, json={**CARD, **extra})).status_code == 422
    for text in ("到场.*", "采购到场立即安装"):
        data = {"text": text, "draft": CARD}
        assert (await client.post(BASE + "/test", json=data)).json() == []
    data = {"text": "采购\n📋到场.*安装，到场.*", "draft": CARD}
    hits = (await client.post(BASE + "/test", json=data)).json()
    assert [(h["paragraph"], h["start"], h["quote"]) for h in hits] == [
        (1, 1, "到场.*安装"),
        (1, 8, "到场.*"),
    ]
    assert (await client.post(BASE + "/test", json={"text": "采购到场.*"})).json() == []
    assert (await client.get(API)).json() == []
    data = {"text": "采购" + "到场.*" * 501, "draft": CARD}
    assert (await client.post(BASE + "/test", json=data)).status_code == 422


async def test_private_template_import_ignores_checks_and_preserves_edits(services):
    library = RuleLibrary(ContractService(services, 1))
    template = RuleCard(**CARD, code="TEST-001", clause="范本" * 2100, suggestion="不应套用")
    assert library.import_templates([template, template]) == 1
    saved = library.list_rules()[0]
    assert saved["clause"] == template.clause and saved["code"] == template.code
    assert saved["triggers"] == [] and not saved["suggestion"] and not saved["reason"]
    assert library.test("采购到场.*安装") == []
    edited = RuleCard(group="ip", title="私人条款", clause="新内容", code=template.code)
    library.change(edited, saved["id"], saved["version"])
    assert library.import_templates([template]) == 0
    assert library.list_rules()[0]["clause"] == edited.clause
    assert all(r["builtin"] for r in RuleLibrary(ContractService(services, 2)).list_rules())


async def test_scan_respects_priority_roles_modes_and_owner(client, services):
    doc = Document()
    doc.add_paragraph("采购")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "及时答复，📋到场.*安装"
    body = {"file": ("采购.docx", _save(doc))}
    await client.post(BASE, json={**CARD, "triggers": ["答复", "到场.*安装"]})

    async def upload(mode, stance, uid):
        response = await client.post(
            API, files=body, data={"mode": mode, "stance": stance}, headers=_auth(services, uid)
        )
        return response.json()["findings"]

    builtin, private = await upload("all", "乙方", 1)
    assert builtin["quote"] == "及时答复"
    assert private["level"] == "A" and private["start"] == 6 and private["paragraph"] == 1
    assert (await upload("general", "甲方", 1))[1]["level"] == "C"
    assert await upload("tax", "甲方", 1) == []
    assert await upload("all", "乙方", 2) == [builtin]
