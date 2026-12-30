"""Exercise template validation, ownership and immutable storage with synthetic DOCX."""

import json
from io import BytesIO
from zipfile import ZipFile

import httpx
import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from fastapi import FastAPI
from lxml import etree
from tests.unit.contracts import test_workbench as workbench

from octop.api.app import _install_exception_handlers
from octop.api.routers.contract_templates import router
from octop.api.routers.contracts import router as contracts_router
from octop.infra.contracts.index import PART, W, read_source

services = workbench.services
API = "/api/contracts/templates"


@pytest.fixture
async def http(services):
    from types import SimpleNamespace

    from octop.api.middleware.jwt_auth import install
    from octop.infra.users.manager import UserManager

    users = UserManager(services)
    await users.boot()
    app = FastAPI()
    app.state.octop_server = SimpleNamespace(services=services, user_manager=users, _started=True)
    _install_exception_handlers(app)
    install(app, app.state.octop_server)
    app.include_router(router, prefix=API)
    app.include_router(contracts_router, prefix="/api/contracts")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app),
        base_url="http://test",
        headers=workbench._auth(services, 1),
    ) as client:
        yield client


def _file():
    doc = Document()
    p = doc.add_paragraph("📋甲方：{{甲")
    p.add_run("方名称}}，乙方：____，签订地点：南京")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "{{甲方名称}} 支付【金额】"
    return {"file": ("采购合同.docx", workbench._save(doc))}


def _body(data):
    return {key: data[key] for key in ("variables", "version", "title", "contract_type")}


async def test_preview_edit_reopen_and_account_boundaries(http, services):
    files = _file()
    original = files["file"][1]
    preview = (await http.post(API + "/preview", files=files)).json()
    assert not preview["id"] and preview["title"] == "采购合同"
    assert (await http.get(API)).json() == []
    buyer, seller, payment = preview["variables"]
    assert buyer["name"] == "甲方名称" and len(buyer["occurrences"]) == 2
    assert seller["pending"] and payment["pending"] and payment["kind"] == "amount"
    assert preview["paragraphs"][1]["grid"]["col"] == 0
    buyer.update(name="采购方", required=True)
    seller["pending"] = False
    preview["variables"].pop()
    pos = preview["paragraphs"][0]["text"].index("南京")
    preview["variables"].append(
        {
            "name": "签约地",
            "kind": "text",
            "pending": False,
            "required": False,
            "occurrences": [{"paragraph": 0, "start": pos, "end": pos + 2, "quote": "南京"}],
        }
    )
    body = _body(preview)
    result = await http.post(
        API, files=files, data={"metadata": json.dumps(body, ensure_ascii=False)}
    )
    saved = result.json()
    url = API + "/" + saved["id"]
    assert saved["variables"] == body["variables"] and (await http.get(url)).json() == saved
    assert (await http.get(API)).json()[0]["n_variables"] == 3
    assert (await http.get("/api/contracts")).json() == []
    body = {**_body(saved), "title": "设备采购", "contract_type": "采购"}
    other = workbench._auth(services, 2)
    assert (await http.get(API, headers=other)).json() == []
    assert (await http.get(url, headers=other)).status_code == 404
    assert (await http.put(url, json=body, headers=other)).status_code == 404
    assert (
        await http.delete(url, params={"version": saved["version"]}, headers=other)
    ).status_code == 404
    edited = (await http.put(url, json=body)).json()
    assert edited["title"] == "设备采购" and edited["version"] != saved["version"]
    source = services.paths.customers_dir / "1" / "contract-templates" / saved["id"] / "source.docx"
    assert source.read_bytes() == original
    assert (await http.put(url, json=body)).status_code == 409
    assert (await http.delete(url, params={"version": saved["version"]})).status_code == 409
    assert (await http.delete(url, params={"version": edited["version"]})).status_code == 200
    assert not source.exists() and (await http.get(API)).json() == []


async def test_guessed_blanks_never_merge_with_later_named_fields(http):
    doc = Document()
    doc.add_paragraph("金额：___ 金额：___ 合计为{{金额}}。")
    data = (
        await http.post(API + "/preview", files={"file": ("例.docx", workbench._save(doc))})
    ).json()
    fields = data["variables"]
    assert [v["name"] for v in fields] == ["金额 2", "金额 3", "金额"]
    assert [v["pending"] for v in fields] == [True, True, False]


async def test_invalid_selections_are_not_saved(http):
    files = _file()
    body = _body((await http.post(API + "/preview", files=files)).json())
    buyer = body["variables"][0]

    async def reject(reason):
        result = await http.post(API, files=files, data={"metadata": json.dumps(body)})
        workbench._error(result, 422, reason)

    body["variables"].append({**buyer})
    await reject("tplNameConflict")
    body["variables"][-1]["name"] = "重复区间"
    await reject("tplOverlap")
    body["variables"].pop()
    buyer["occurrences"][0]["quote"] = "伪造"
    await reject("tplBadSelection")
    assert (await http.get(API)).json() == []
    bad = await http.post(API + "/preview", files={"file": ("bad.docx", b"no")})
    workbench._error(bad, 422, "invalid_docx")


async def _store(http, doc, prepare=None):
    original = workbench._save(doc)
    files = {"file": ("采购模板.docx", original)}
    fields = _body((await http.post(API + "/preview", files=files)).json())
    if prepare:
        prepare(fields["variables"])
    result = await http.post(API, files=files, data={"metadata": json.dumps(fields)})
    assert result.status_code == 200
    return original, result.json()


async def test_draft_plain_run_fill_preserves_word_history_styles_and_other_parts(http, services):
    doc = Document()
    p = doc.add_paragraph()
    p.add_run("📋甲方：{{甲").bold = True
    p.add_run("方}}").bold = True
    p.add_run("。{{甲方}}，日期：{{日期}}。").italic = True
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).merge(table.cell(0, 1)).paragraphs[0].add_run(
        "收件方：{{甲方}}"
    ).underline = True
    doc.add_paragraph("保留字样：{{甲方}}")
    doc.sections[0].header.paragraphs[0].text = "页眉：{{甲方}}"
    old = doc.add_paragraph()
    old._p.append(
        parse_xml(
            f'<w:del {nsdecls("w")} w:id="1" w:author="财税管家">'
            "<w:r><w:delText>旧地址</w:delText></w:r></w:del>"
        )
    )
    old._p.append(
        parse_xml(
            f'<w:ins {nsdecls("w")} w:id="2" w:author="财税管家">'
            "<w:r><w:t>新地址</w:t></w:r></w:ins>"
        )
    )

    def prepare(fields):
        buyer, date = fields
        assert date["name"] == "日期"
        buyer.update(name="公司", required=True)
        buyer["occurrences"].pop()  # Identical unmarked text is not an assignment target.

    original, saved = await _store(http, doc, prepare)
    url = API + "/" + saved["id"]
    name = "青禾 <设备> & 合作社"
    body = {"version": saved["version"], "values": {"公司": name, "日期": "  "}}
    result = await http.post(url + "/draft", json=body)
    assert result.status_code == 200 and "no-store" in result.headers["cache-control"]
    assert result.headers["content-type"].endswith("wordprocessingml.document")
    assert result.headers["content-disposition"].startswith("attachment;")
    draft = Document(BytesIO(result.content))
    assert draft.paragraphs[0].text == f"📋甲方：{name}。{name}，日期：" + "{{日期}}。"
    assert [r.bold for r in draft.paragraphs[0].runs if r.text == name] == [True, None]
    assert [r.italic for r in draft.paragraphs[0].runs if r.text == name] == [None, True]
    cell = draft.tables[0].cell(0, 1)
    assert cell.text == "收件方：" + name and cell.paragraphs[0].runs[-1].underline
    assert draft.paragraphs[1].text == "保留字样：{{甲方}}"
    assert draft.sections[0].header.paragraphs[0].text == "页眉：{{甲方}}"
    before, after = read_source(original), read_source(result.content)
    assert etree.tostring(before.nodes[-1]) == etree.tostring(after.nodes[-1])
    assert len(list(after.root.iter(W + "ins", W + "del"))) == 2
    with ZipFile(BytesIO(original)) as src, ZipFile(BytesIO(result.content)) as out:
        assert src.namelist() == out.namelist()
        assert all(src.read(item) == out.read(item) for item in src.namelist() if item != PART)
    assert (await http.get(url)).json() == saved
    folder = services.paths.customers_dir / "1" / "contract-templates" / saved["id"]
    assert (folder / "source.docx").read_bytes() == original
    assert {p.name for p in folder.iterdir()} == {"source.docx", "template.json"}


async def test_draft_validates_account_version_and_field_values(http, services):
    doc = Document()
    doc.add_paragraph("甲方：{{公司}}，金额：【金额】")

    def required(fields):
        fields[0]["required"] = True

    _, saved = await _store(http, doc, required)
    url = API + "/" + saved["id"]
    body = {"version": saved["version"], "values": {"公司": "示例"}}
    workbench._error(
        await http.post(url + "/draft", json=body, headers=workbench._auth(services, 2)),
        404,
        "not_found",
    )
    workbench._error(await http.post(url + "/draft", json=body), 422, "tplDraftPending")
    fields = _body(saved)
    fields["variables"][1]["pending"] = False
    latest = (await http.put(url, json=fields)).json()
    workbench._error(await http.post(url + "/draft", json=body), 409, "stale_version")
    body["version"] = latest["version"]
    for values, reason in [
        ({}, "tplDraftRequired"),
        ({"公司": "   "}, "tplDraftRequired"),
        ({"公司": "示例", "无关": "x"}, "tplDraftUnknown"),
        ({"公司": "a" * 4001}, "tplDraftInvalid"),
        ({"公司": "示例\n名称"}, "tplDraftInvalid"),
        ({"公司": "示例", "金额": "\x00"}, "tplDraftInvalid"),
    ]:
        workbench._error(
            await http.post(url + "/draft", json={**body, "values": values}), 422, reason
        )
    ok = await http.post(url + "/draft", json=body)
    assert read_source(ok.content).index.text == "甲方：示例，金额：【金额】"
    source = services.paths.customers_dir / "1" / "contract-templates" / saved["id"] / "source.docx"
    doc.add_paragraph("变更")
    source.write_bytes(workbench._save(doc))
    workbench._error(await http.post(url + "/draft", json=body), 409, "stale_version")


@pytest.mark.parametrize("unsafe", ["revision", "field", "mixed_styles"])
async def test_one_unsafe_occurrence_blocks_entire_draft(http, unsafe):
    doc = Document()
    doc.add_paragraph("可写：{{公司}}")
    p = doc.add_paragraph("不可写：")
    if unsafe == "revision":
        p._p.append(
            parse_xml(
                f'<w:ins {nsdecls("w")} w:id="4" w:author="甲">'
                "<w:r><w:t>{{公司}}</w:t></w:r></w:ins>"
            )
        )
    elif unsafe == "field":
        p._p.append(
            parse_xml(
                f'<w:fldSimple {nsdecls("w")} w:instr=" MERGEFIELD company ">'
                "<w:r><w:t>{{公司}}</w:t></w:r></w:fldSimple>"
            )
        )
    else:
        p.add_run("{{公").bold = True
        p.add_run("司}}").italic = True
    _, saved = await _store(http, doc)
    assert len(saved["variables"][0]["occurrences"]) == 2
    url = API + "/" + saved["id"]
    response = await http.post(
        url + "/draft", json={"version": saved["version"], "values": {"公司": "新公司"}}
    )
    workbench._error(response, 422, "tplDraftUnsafe")
    assert "content-disposition" not in response.headers
    assert (await http.get(url)).json() == saved
