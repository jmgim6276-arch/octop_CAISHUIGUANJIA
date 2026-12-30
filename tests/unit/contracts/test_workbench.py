"""Exercise the local contract APIs with disposable users, customers and DOCX files."""

import json
from base64 import b64decode
from io import BytesIO
from secrets import token_bytes
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

import httpx
import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from fastapi import FastAPI

from octop.api.app import _install_exception_handlers
from octop.api.middleware.jwt_auth import install as install_jwt_auth
from octop.api.routers.contracts import router
from octop.api.routers.customers import router as customers_router
from octop.config import DatabaseConfig, OctopConfig
from octop.infra.auth.tokens import sign_token
from octop.infra.backup.system_archive import create_system_backup, restore_system_backup
from octop.infra.contracts import index_docx
from octop.infra.contracts.service import MAX_BYTES, ContractService
from octop.infra.customers.service import CustomerArchive
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import RepoBundle, SharedServices
from octop.infra.users.manager import UserManager
from octop.infra.utils.paths import PathLayout

API = "/api/contracts"
TERM = "全部税费由乙方承担"


@pytest.fixture
def services(tmp_path):
    paths = PathLayout(tmp_path / "home")
    db = SqlitePool(paths.db)
    run_migrations(db)
    svc = SharedServices(paths, OctopConfig(), RepoBundle.from_pool(db))
    svc.user_repo.create(username="one", role="user")
    svc.user_repo.create(username="two", role="admin")
    yield svc
    db.close()


def _auth(services, uid):
    row = services.user_repo.get(uid)
    secret = services.secret_repo.get_or_create("jwt", lambda: token_bytes(32))
    token = sign_token(secret, sub=uid, uname=row.username, role=row.role)
    return {"Authorization": "Bearer " + token}


@pytest.fixture
async def client(services):
    users = UserManager(services)
    await users.boot()
    app = FastAPI()
    app.state.octop_server = SimpleNamespace(services=services, user_manager=users, _started=True)
    _install_exception_handlers(app)
    install_jwt_auth(app, app.state.octop_server)
    app.include_router(router, prefix=API)
    app.include_router(customers_router, prefix="/api")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test", headers=_auth(services, 1)
    ) as http:
        yield http


def _save(doc):
    stream = BytesIO()
    doc.save(stream)
    return stream.getvalue()


def _change(item, text, status="accepted"):
    return {"id": item["id"], "status": status, "replacement": text}


def _error(response, status, reason):
    assert response.status_code == status
    assert response.json()["error"]["details"]["reason"] == reason


async def test_sample_persistent_decisions_and_stale_exports(client):
    detail = (await client.post(API + "/sample", data={"stance": "乙方", "mode": "tax"})).json()
    assert detail["customer_id"] == detail["customer_name"] == ""
    assert detail["stance"] == "乙方"
    assert {x["source"] for x in detail["findings"]} == {"tax"}
    first, last = [item for item in detail["findings"] if TERM in item["quote"]]
    assert first["paragraph"] < last["paragraph"]
    assert all(x["replacement"] == x["suggestion"] for x in detail["findings"])
    assert any("grid" in p for p in detail["paragraphs"])
    url = API + "/" + detail["id"]
    old = {"version": detail["version"]}
    _error(await client.get(url + "/revised", params=old), 422, "no_revisions")
    original = (await client.get(url + "/original")).content
    text = "双方分别负担各自税费"
    changes = [_change(first, "", "ignored"), _change(last, text)]
    body = {**old, "changes": changes}
    updated = (await client.put(url + "/decisions", json=body)).json()
    assert updated["version"] != old["version"]
    persisted = await client.get(url)
    assert "no-store" in persisted.headers["cache-control"]
    assert persisted.json() == updated
    assert updated["paragraphs"] == detail["paragraphs"]
    [summary] = (await client.get(API)).json()
    assert summary["accepted"] == summary["ignored"] == 1
    assert "findings" not in summary and "paragraphs" not in summary
    _error(await client.get(url + "/revised", params=old), 409, "stale_version")
    _error(await client.put(url + "/decisions", json=body), 409, "stale_version")

    new = {"version": updated["version"]}
    result = await client.get(url + "/revised", params=new)
    assert result.status_code == 200 and "no-store" in result.headers["cache-control"]
    before, after = index_docx(original), index_docx(result.content)
    assert before.paragraphs[first["paragraph"]] == after.paragraphs[first["paragraph"]]
    assert text in after.paragraphs[last["paragraph"]].text
    assert (await client.get(url + "/original")).content == original
    undone = (
        await client.put(
            url + "/decisions", json={**new, "changes": [_change(last, text, "pending")]}
        )
    ).json()
    assert undone["accepted"] == 0
    _error(
        await client.get(url + "/revised", params={"version": undone["version"]}),
        422,
        "no_revisions",
    )


async def test_partial_revision_keeps_existing_marks_and_table_span(client):
    doc = Document()
    doc.add_paragraph()._p.append(
        parse_xml(
            f'<w:ins {nsdecls("w")} w:id="5" w:author="Test"><w:r><w:t>{TERM}</w:t></w:r></w:ins>'
        )
    )
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).merge(table.cell(0, 1)).text = TERM
    data = _save(doc)
    detail = (await client.post(API, files={"file": ("发票条款.DOCX", data)})).json()
    protected, editable = detail["findings"]
    assert detail["paragraphs"][editable["paragraph"]]["grid"] == {
        "table": 0,
        "row": 0,
        "col": 0,
        "span": 2,
    }
    url = API + "/" + detail["id"]
    content = {
        "version": detail["version"],
        "changes": [_change(protected, "不应写入"), _change(editable, "应写入")],
    }
    updated = (await client.put(url + "/decisions", json=content)).json()
    assert [x["issue"] for x in updated["findings"]] == ["existing_revision", None]
    assert updated["manual"] == 1 and updated["accepted"] == 2
    assert (await client.get(API)).json()[0]["manual"] == 1
    assert (await client.get(url)).json() == updated
    export = await client.get(url + "/revised", params={"version": updated["version"]})
    assert index_docx(export.content).text == TERM + "\n应写入"
    assert (await client.get(url + "/original")).content == data
    blocked = (
        await client.put(
            url + "/decisions",
            json={"version": updated["version"], "changes": [_change(editable, "", "ignored")]},
        )
    ).json()
    assert [x["issue"] for x in blocked["findings"]] == ["existing_revision", None]
    _error(
        await client.get(url + "/revised", params={"version": blocked["version"]}),
        422,
        "no_revisions",
    )
    assert (await client.delete(url)).json() == {"ok": True}
    assert (await client.get(API)).json() == []
    assert (await client.get(url + "/original")).status_code == 404


async def test_legacy_reviews_sort_by_last_save_and_increment_once_per_batch(client, services):
    first = (await client.post(API + "/sample")).json()
    assert first["created_at"] == first["updated_at"] and first["revision"] == 1
    path = services.paths.customers_dir / "1" / "contracts" / first["id"] / "record.json"
    legacy = json.loads(path.read_bytes())
    for key in ("updated_at", "revision"):
        del legacy[key]
    path.write_text(json.dumps(legacy), encoding="utf-8")
    url = API + "/" + first["id"]
    assert (await client.get(url)).json() == first
    second = (await client.post(API + "/sample")).json()
    newest, oldest = (await client.get(API)).json()
    assert newest["id"] == second["id"] and oldest["id"] == first["id"]
    assert oldest["revision"] == 1 and oldest["updated_at"] == first["created_at"]
    changes = [_change(x, "", "ignored") for x in first["findings"][:2]]
    update = (
        await client.put(url + "/decisions", json={"version": first["version"], "changes": changes})
    ).json()
    assert update["revision"] == 2 and update["manual"] == 0
    assert update["created_at"] == first["created_at"]
    assert update["updated_at"] > second["created_at"]
    newest, oldest = (await client.get(API)).json()
    assert newest["id"] == first["id"] and oldest["id"] == second["id"]
    assert newest["revision"] == 2 and newest["updated_at"] == update["updated_at"]
    assert (await client.get(url)).json() == update


async def test_account_and_customer_boundaries(client, services):
    other = _auth(services, 2)
    assert (await client.get(API, headers={"Authorization": ""})).status_code == 401
    customer = (await client.post("/api/customers", json={"name": "示例公司"})).json()
    assert (await client.get("/api/customers", headers=other)).json() == []
    form = {"customer_id": customer["id"]}
    detail = (await client.post(API + "/sample", data=form)).json()
    assert detail["customer_name"] == customer["name"]
    assert not services.customer_repo.list_records("items", 1)
    url = API + "/" + detail["id"]
    _error(await client.post(API + "/sample", data=form, headers=other), 404, "not_found")
    assert (await client.get(API, headers=other)).json() == []
    for suffix in ("", "/original", "/revised?version=x"):
        _error(await client.get(url + suffix, headers=other), 404, "not_found")
    body = {"version": detail["version"], "changes": [_change(detail["findings"][0], "试改")]}
    _error(await client.put(url + "/decisions", json=body, headers=other), 404, "not_found")
    _error(await client.delete(url, headers=other), 404, "not_found")
    assert (await client.get(url)).json() == detail
    assert (await client.delete("/api/customers/" + customer["id"])).status_code == 200
    assert (await client.get(API)).json() == []
    _error(await client.get(url + "/original"), 404, "not_found")
    restore = "/api/customer-archive/customers/" + customer["id"] + "/restore"
    assert (await client.post(restore)).status_code == 200
    assert (await client.get(url)).json() == detail


async def test_same_file_distinct_accounts_and_customers_survive_backup(client, services, tmp_path):
    archive = CustomerArchive(services)
    a, b = [archive.create_customer(1, {"name": name})["id"] for name in ("虚构甲", "虚构乙")]
    doc = Document()
    doc.add_paragraph(TERM)
    data = _save(doc)
    rows = []
    for customer_id, headers in ((a, {}), (b, {}), ("", {}), ("", _auth(services, 2))):
        reply = await client.post(
            API,
            files={"file": ("合同.docx", data)},
            data={"customer_id": customer_id},
            headers=headers,
        )
        rows.append(reply.json())
    assert len({row["id"] for row in rows}) == 4
    first = rows[0]
    body = {"version": first["version"], "changes": [_change(first["findings"][0], "人工修改")]}
    updated = (await client.put(API + "/" + first["id"] + "/decisions", json=body)).json()
    dest = tmp_path / "review.tar.gz"
    create_system_backup(
        paths=services.paths,
        agent_rows=[],
        pool=services.db,
        db_config=DatabaseConfig(),
        dest=dest,
        include_chats=False,
    )
    paths = PathLayout(tmp_path / "other-home")
    db = SqlitePool(paths.db)
    try:
        run_migrations(db)
        restore_system_backup(dest, paths=paths, pool=db, db_config=DatabaseConfig())
        restored = SharedServices(paths, OctopConfig(), RepoBundle.from_pool(db))
        alice, bob = ContractService(restored, 1), ContractService(restored, 2)
        assert alice.detail(first["id"]) == updated
        assert alice.original(first["id"])[1] == data
        assert {r["customer_id"]: r["accepted"] for r in alice.history()} == {a: 1, b: 0, "": 0}
        assert [r["id"] for r in bob.history()] == [rows[-1]["id"]]
        assert bob.detail(rows[-1]["id"]) == rows[-1]
    finally:
        db.close()


async def test_reject_invalid_or_duplicate_decisions_and_modified_files(client, services):
    detail = (await client.post(API + "/sample")).json()
    url = API + "/" + detail["id"]
    change = _change(detail["findings"][0], "手工调整")
    for bad in ([change, change], [{**change, "id": "unknown"}], [{**change, "replacement": " "}]):
        body = {"version": detail["version"], "changes": bad}
        _error(await client.put(url + "/decisions", json=body), 422, "invalid_change")
    assert (await client.get(url)).json() == detail
    source = services.paths.customers_dir / "1" / "contracts" / detail["id"] / "source.docx"
    source.write_bytes(b"modified")
    _error(await client.get(url + "/original"), 409, "stale_version")
    assert (await client.delete(url)).status_code == 200
    assert not source.parent.exists()


async def test_installed_cues_are_used_only_on_new_tax_scans(client, monkeypatch):
    calls = []

    def installed(services, uid):
        calls.append(uid)
        return {"WEAK-示例": ["测试词条"]}

    monkeypatch.setattr("octop.infra.contracts.service.load_tax_rules", installed)
    doc = Document()
    doc.add_paragraph("测试词条")
    upload = {"file": ("示例.docx", _save(doc))}
    general = (await client.post(API, files=upload, data={"mode": "general"})).json()
    tax = (await client.post(API, files=upload, data={"mode": "tax"})).json()
    assert not general["tax_rules"] and general["count"] == 0
    assert tax["tax_rules"] and tax["count"] == 1
    assert (await client.get(API + "/" + tax["id"])).json() == tax
    assert calls == [1]


async def test_upload_rejections_leave_no_reviews(client):
    doc = Document()
    empty = _save(doc)
    pixel = b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    image_only = Document()
    image_only.add_picture(BytesIO(pixel))
    doc.add_paragraph((TERM + "。") * 501)
    many = _save(doc)
    doc.settings.element.append(
        parse_xml(f'<w:documentProtection {nsdecls("w")} w:enforcement="1"/>')
    )
    protected = _save(doc)
    damaged = BytesIO()
    with ZipFile(BytesIO(empty)) as package, ZipFile(damaged, "w") as out:
        for name in package.namelist():
            if name != "_rels/.rels":
                out.writestr(name, package.read(name))
    oversized = BytesIO()
    with ZipFile(oversized, "w", ZIP_DEFLATED) as package:
        package.writestr("[Content_Types].xml", b"")
        package.writestr("word/document.xml", b"x" * (MAX_BYTES * 2 + 1))
    for name, data, reason in (
        ("test.pdf", empty, "unsupported_type"),
        ("test.png", pixel, "unsupported_type"),
        ("scan.docx", _save(image_only), "empty_document"),
        ("test.docx", b"bad", "invalid_docx"),
        ("test.docx", damaged.getvalue(), "invalid_docx"),
        ("test.docx", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "protected_document"),
        ("test.docx", empty, "empty_document"),
        ("test.docx", protected, "protected_document"),
        ("test.docx", many, "too_many_findings"),
        ("test.docx", oversized.getvalue(), "file_too_large"),
        ("test.docx", b"x" * (MAX_BYTES + 1), "file_too_large"),
    ):
        response = await client.post(API, files={"file": (name, data)})
        _error(response, 413 if reason == "file_too_large" else 422, reason)
    assert (await client.get(API)).json() == []


def _manual(row, paragraph, quote, replacement, *, start=0):
    return {
        "version": row["version"],
        "paragraph": paragraph,
        "start": start,
        "end": start + len(quote),
        "quote": quote,
        "replacement": replacement,
    }


async def test_staged_document_scans_in_place_once_for_its_owner(client, services, monkeypatch):
    calls = []

    def load_rules(_services, uid):
        calls.append(uid)
        return {}

    monkeypatch.setattr("octop.infra.contracts.service.load_tax_rules", load_rules)
    customer = CustomerArchive(services).create_customer(1, {"name": "虚构委托人"})
    doc = Document()
    doc.add_paragraph(TERM)
    original = _save(doc)
    staged = (
        await client.post(
            API,
            data={"stage_only": "true", "customer_id": customer["id"]},
            files={"file": ("待审合同.docx", original)},
        )
    ).json()
    assert not calls and not staged["scanned"] and staged["findings"] == []
    assert staged["scan_ms"] is None and staged["top_level"] is None
    assert staged["paragraphs"][0]["text"] == TERM
    assert not (await client.get(API)).json()[0]["scanned"]
    url = API + "/" + staged["id"]
    assert (await client.get(url)).json() == staged
    _error(
        await client.post(url + "/manual", json=_manual(staged, 0, TERM, "改写")),
        422,
        "invalid_change",
    )
    for path in ("/report", "/counterparty"):
        _error(
            await client.get(url + path, params={"version": staged["version"]}),
            422,
            "invalid_change",
        )
    options = {"version": staged["version"], "stance": "乙方", "mode": "tax"}
    _error(
        await client.post(url + "/scan", json=options, headers=_auth(services, 2)), 404, "not_found"
    )
    assert calls == []
    scanned = (await client.post(url + "/scan", json=options)).json()
    assert scanned["id"] == staged["id"] and scanned["customer_id"] == customer["id"]
    assert scanned["scanned"] and scanned["scan_ms"] >= 1
    assert scanned["version"] != staged["version"] and scanned["revision"] == 2
    assert scanned["top_level"] == "A" and scanned["findings"][0]["quote"] == TERM
    assert scanned["mode"] == "tax" and scanned["stance"] == "乙方"
    for version in (staged["version"], scanned["version"]):
        _error(
            await client.post(url + "/scan", json={**options, "version": version}),
            409,
            "stale_version",
        )
    assert calls == [1]
    [summary] = (await client.get(API)).json()
    assert summary["id"] == staged["id"] and summary["scanned"]
    assert (await client.get(url)).json() == scanned
    assert (await client.get(url + "/original")).content == original


async def test_manual_edits_use_codepoints_and_refuse_stale_or_overlapping_selection(
    client, services
):
    doc = Document()
    text = "📋南京，南京，" + TERM
    doc.add_paragraph(text)
    original = _save(doc)
    row = (await client.post(API, files={"file": ("同文.docx", original)})).json()
    url = API + "/" + row["id"]
    target = _manual(row, 0, "南京", "苏州", start=text.rindex("南京"))
    _error(
        await client.post(url + "/manual", json=target, headers=_auth(services, 2)),
        404,
        "not_found",
    )
    for bad in ({"paragraph": 1}, {"replacement": "南京"}, {"replacement": " "}):
        _error(await client.post(url + "/manual", json={**target, **bad}), 422, "invalid_change")
    _error(
        await client.post(url + "/manual", json={**target, "quote": "杭州"}), 409, "stale_version"
    )
    overlap = _manual(row, 0, "税费", "税款", start=text.index("税费"))
    _error(await client.post(url + "/manual", json=overlap), 409, "manual_overlap")
    assert (await client.get(url)).json() == row
    updated = (await client.post(url + "/manual", json=target)).json()
    manual = updated["findings"][0]
    assert manual["source"] == "manual" and manual["status"] == "accepted" and not manual["issue"]
    assert manual["start"] == 4 and updated["top_level"] == row["top_level"]
    assert updated["accepted"] == 1 and updated["revision"] == row["revision"] + 1
    _error(await client.post(url + "/manual", json=target), 409, "stale_version")
    again = _manual(updated, 0, "京，", "京市，", start=5)
    _error(await client.post(url + "/manual", json=again), 409, "manual_overlap")
    result = await client.get(url + "/revised", params={"version": updated["version"]})
    assert index_docx(result.content).text == "📋南京，苏州，" + TERM
    assert (await client.get(url)).json() == updated
    assert (await client.get(url + "/original")).content == original


async def test_report_escapes_input_and_discussion_only_shares_verified_changes(client, services):
    doc = Document()
    label, replacement = "<地点> & 原址", "<b>新址</b> & 交付"
    doc.add_paragraph(label)
    doc.add_paragraph(TERM)
    doc.add_paragraph("货款支付至第三方账户。")
    doc.add_paragraph()._p.append(
        parse_xml(
            f'<w:ins {nsdecls("w")} w:id="1" w:author="Test"><w:r><w:t>原有修订</w:t></w:r></w:ins>'
        )
    )
    original = _save(doc)
    row = (await client.post(API, files={"file": ("仅内部<甲>&.docx", original)})).json()
    url = API + "/" + row["id"]
    pending, ignored = row["findings"]
    decisions = {"version": row["version"], "changes": [_change(ignored, "", "ignored")]}
    before = (await client.put(url + "/decisions", json=decisions)).json()
    blocked = (
        await client.post(url + "/manual", json=_manual(before, 3, "原有修订", "未写入文字"))
    ).json()
    stale = {"version": blocked["version"]}
    _error(await client.get(url + "/counterparty", params=stale), 422, "no_revisions")
    latest = (
        await client.post(url + "/manual", json=_manual(blocked, 0, label, replacement))
    ).json()
    params = {"version": latest["version"]}
    reports = {}
    for path in ("/report", "/counterparty"):
        _error(
            await client.get(url + path, params=params, headers=_auth(services, 2)),
            404,
            "not_found",
        )
        _error(await client.get(url + path, params=stale), 409, "stale_version")
        result = await client.get(url + path, params=params)
        assert result.status_code == 200 and result.headers["content-type"].startswith("text/html")
        assert "no-store" in result.headers["cache-control"]
        assert "default-src 'none'" in result.headers["content-security-policy"]
        assert "sandbox" in result.headers["content-security-policy"]
        assert "&lt;地点&gt; &amp; 原址" in result.text and label not in result.text
        assert (
            "&lt;b&gt;新址&lt;/b&gt; &amp; 交付" in result.text and replacement not in result.text
        )
        reports[path] = result.text
    internal, external = reports["/report"], reports["/counterparty"]
    assert "仅内部&lt;甲&gt;&amp;.docx" in internal and row["filename"] not in internal
    for private in (
        "仅内部",
        "我方立场",
        "待处理",
        "已忽略",
        "原有修订",
        "未写入文字",
        "existing_revision",
        pending["quote"],
        ignored["quote"],
        pending["title"],
        pending["reason"],
        pending["suggestion"],
    ):
        assert private in internal and private not in external
    assert external.count("<section>") == 1
    assert (await client.get(url)).json() == latest
    assert (await client.get(url + "/original")).content == original
