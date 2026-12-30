"""Owner isolation, native report receipts and customer association safety."""

from __future__ import annotations

import io
import json
import os
import zipfile
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import pytest

from octop.infra.errors import OctopError
from octop.infra.taxdesk import archive as native
from octop.infra.taxdesk.advisor import advisor_reports
from tests.unit.test_customer_archive_integration import app_for, archive  # noqa: F401

HTML = b"<!DOCTYPE html><html><body>PRIVATE REPORT</body></html>"
CODE = "91310115MA1K12345X"
OTHER = "91310115MA1K12345Y"


def export(svc, *, uid=1, data=HTML, suffix=".html", **fields):
    eid = uuid4().hex
    event = {
        "event_id": eid,
        "kind": "financial",
        "title": "年度财税体检",
        "period": "2025",
        "company": "甲企业",
        "credit_code": "",
        "file": eid + suffix,
        "customer_id": "",
        **fields,
    }
    folder = native.archive_dir(svc, uid, event["customer_id"])
    (folder / event["file"]).write_bytes(data)
    (folder / (eid + ".json")).write_text(json.dumps(event), encoding="utf-8")
    return event


@pytest.fixture
def svc(archive):  # noqa: F811
    return archive


async def test_alias_match_and_download_are_owner_scoped_and_private(svc):
    name = "甲企业有限公司"
    cid = svc.create_customer(1, {"name": name, "aliases": ["甲企业"]})["id"]
    svc.create_customer(2, {"name": name, "aliases": ["甲企业"]})
    receipt = export(svc, title="../财税体检\r\nX-Spoof: 1")
    report = native.ingest(svc, 1, receipt)
    item_id = report["id"]
    assert report["customer_id"] == cid and report["name"] == name
    assert report["native_kind"] == "financial" and report["filename"].endswith(".html")
    assert native.pending_reports(svc, 1) == []
    assert advisor_reports(svc, 1, cid) == [report]
    assert advisor_reports(svc, 2, "") == []
    assert not svc.repo.list_records("jobs", 1)
    assert svc.context(1, cid)["sources"] == []
    assert not svc.items(1, cid=cid)
    assert not list(native.archive_dir(svc, 1).iterdir())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(svc)), base_url="http://test"
    ) as client:
        item = f"/api/customer-archive/items/{item_id}"
        customer = f"/api/customers/{cid}/items"
        other = {"x-test-user": "2"}
        for url in (customer, item, item + "/content"):
            assert (await client.get(url, headers=other)).status_code == 404
        assert (await client.get(customer)).json()[0]["id"] == item_id
        assert (await client.get(item)).json()["filename"] == report["filename"]
        assert (await client.get("/api/customer-archive/inbox")).json() == []
        response = await client.get(item + "/content")
        assert response.content == HTML
        assert response.headers["content-type"] == "application/octet-stream"
        assert response.headers["content-disposition"].startswith("attachment;")
        assert response.headers["content-security-policy"] == "sandbox"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert "x-spoof" not in response.headers
        assert (await client.get("/api/tax-desk/advisor/reports")).json()[0]["id"] == item_id
        svc.change_trash(1, "customers", cid, False)
        assert (await client.get(item + "/content")).status_code == 404
        assert native.pending_reports(svc, 1) == []
        svc.change_trash(1, "customers", cid, True)
        assert (await client.get(item + "/content")).content == HTML
        svc.change_trash(1, "items", item_id, False)
        assert (await client.get(item + "/content")).status_code == 404
        assert not advisor_reports(svc, 1, cid)
        assert native.ingest(svc, 1, receipt) == {}
        assert native.ingest(svc, 1, export(svc)) == {}


async def test_same_name_inbox_confirm_and_refuse_wrong_customer(svc):
    a = svc.create_customer(1, {"name": "甲企业", "tax_id": CODE})["id"]
    b = svc.create_customer(1, {"name": "甲企业", "tax_id": OTHER})["id"]
    stranger = svc.create_customer(1, {"name": "丙企业"})["id"]
    other = svc.create_customer(2, {"name": "甲企业"})["id"]
    event = export(svc)
    pending = native.ingest(svc, 1, event)
    assert pending["pending_reason"] == "ambiguous"
    assert native.pending_reports(svc, 1) == [pending]
    assert not native.pending_reports(svc, 2)
    assert not advisor_reports(svc, 1, "")
    assert native.ingest(svc, 1, export(svc, credit_code=CODE.lower()))["customer_id"] == a
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app_for(svc)), base_url="http://test"
    ) as client:
        inbox = "/api/customer-archive/inbox"
        pending_url = "/api/tax-desk/advisor/pending"
        assert (await client.get(pending_url)).json() == [pending]
        assert (await client.get(pending_url, headers={"x-test-user": "2"})).json() == []
        assert (await client.get(inbox)).json()[0]["id"] == pending["id"]
        endpoint = f"/api/customer-archive/items/{pending['id']}/associations"

        async def link(*ids):
            body = {"associations": [{"customer_id": cid} for cid in ids]}
            return (await client.patch(endpoint, json=body)).status_code

        assert await link(a, b) == 422
        assert await link(other) == 404
        assert await link(stranger) == 422
        assert await link(b) == 200
        assert (await client.get(inbox)).json() == []
        assert (await client.get(pending_url)).json() == []
    assert not native.pending_reports(svc, 1)
    assert advisor_reports(svc, 1, b)[0]["id"] == pending["id"]
    assert native.ingest(svc, 1, event)["customer_id"] == b
    assert native.ingest(svc, 1, export(svc))["customer_id"] == b


def test_explicit_grant_and_subject_conflicts_never_move_reports(svc):
    cid = svc.create_customer(1, {"name": "甲企业", "tax_id": CODE})["id"]
    other = svc.create_customer(2, {"name": "甲企业"})["id"]
    event = export(svc, customer_id=cid, company="", kind="smart-tax")
    with pytest.raises(ValueError, match="grant"):
        native.ingest(svc, 1, event, other)
    assert not svc.repo.list_records("items", 1)
    assert native.ingest(svc, 1, event, cid)["customer_id"] == cid
    wrong = export(svc, customer_id=cid, credit_code=OTHER)
    conflict = native.ingest(svc, 1, wrong, cid)
    assert conflict["pending_reason"] == "conflict"
    with pytest.raises(ValueError, match="customer_mismatch"):
        svc.associate(1, conflict["id"], [{"customer_id": cid}])
    assert native.ingest(svc, 1, export(svc, company="", credit_code=CODE))["customer_id"] == cid
    assert native.ingest(svc, 1, export(svc, company="甲"))["pending_reason"] == "unmatched"
    no_name = native.ingest(svc, 1, export(svc, company="", kind="smart-tax"))
    assert no_name["pending_reason"] == "no_subject"
    svc.associate(1, no_name["id"], [{"customer_id": cid}])
    unknown = export(svc, customer_id=other)
    assert native.ingest(svc, 1, unknown, other)["pending_reason"] == "customer_missing"
    assert not advisor_reports(svc, 2, "")


def test_recovery_concurrency_replay_and_archive_integrity(svc):
    cid = svc.create_customer(1, {"name": "甲企业"})["id"]
    copies = [export(svc) for _ in range(4)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        received = list(pool.map(lambda ev: native.ingest(svc, 1, ev), copies + copies[:1]))
    assert len({r["id"] for r in received}) == 1
    assert len(svc.repo.list_records("links", 1)) == 1
    assert len(advisor_reports(svc, 1, cid)) == 1
    export(svc, data=b"col1,col2\none,two", suffix=".csv", kind="smart-tax")
    export(svc, uid=2)
    directory = native.archive_dir(svc, 1)
    bad = directory / ("f" * 32 + ".json")
    bad.write_text(json.dumps(copies[0]), encoding="utf-8")
    assert native.recover(svc, 1) == 1
    assert native.recover(svc, 1) == 0
    assert bad.is_file()
    assert not svc.repo.list_records("items", 2)
    assert native.recover(svc, 2) == 1
    assert native.pending_reports(svc, 2)[0]["pending_reason"] == "unmatched"
    path, row = svc.blob_path(1, received[0]["id"])
    path.write_bytes(b"modified")
    with pytest.raises(OctopError):
        native.download(svc, 1, row)


def test_recovery_keeps_selection_rejects_tampering_and_retains_failed_writes(svc, monkeypatch):
    cid = svc.create_customer(1, {"name": "甲企业"})["id"]
    second = svc.create_customer(1, {"name": "另一企业"})["id"]
    assert native.recover(svc, 1) == 0
    assert not (svc.services.paths.customers_dir / "1").exists()
    event = export(svc, company="", customer_id=cid, kind="smart-tax")
    folder = native.archive_dir(svc, 1, cid)
    sidecar = folder / (event["event_id"] + ".json")
    sidecar.write_text(json.dumps({**event, "customer_id": second}), encoding="utf-8")
    assert native.recover(svc, 1) == 0
    assert not svc.repo.list_records("items", 1)
    sidecar.write_text(json.dumps(event), encoding="utf-8")

    def fail(*args, **kwargs):
        raise OSError("disk full")

    for target, name in ((native.os, "fsync"), (svc.repo, "save_native_report")):
        with monkeypatch.context() as context:
            context.setattr(target, name, fail)
            assert native.recover(svc, 1) == 0
        assert not svc.repo.list_records("items", 1)
        assert sidecar.is_file() and (folder / event["file"]).read_bytes() == HTML
        assert not list(folder.parent.glob("*.tmp"))
    assert native.recover(svc, 1) == 1
    assert not sidecar.exists()
    assert len(advisor_reports(svc, 1, cid)) == 1
    assert not advisor_reports(svc, 1, second)
    (folder / event["file"]).write_bytes(b"<html>changed</html>")
    with pytest.raises(ValueError, match="report_event_conflict"):
        native.ingest(svc, 1, event, cid)
    assert len(advisor_reports(svc, 1, cid)) == 1


def test_unsafe_files_oversize_and_untrusted_metadata_are_never_imported(svc, monkeypatch):
    event = export(svc)
    for filename in ("../private.csv", r"C:\private.csv", "bad.html", event["event_id"] + ".exe"):
        with pytest.raises(ValueError):
            native.ingest(svc, 1, {**event, "file": filename})
    with pytest.raises(ValueError):
        native.ingest(svc, 1, {**event, "user_id": 2})
    with pytest.raises(ValueError, match="invalid_office_report"):
        native.ingest(svc, 1, export(svc, suffix=".xlsx"))
    with pytest.raises(ValueError, match="invalid_text_report"):
        native.ingest(svc, 1, export(svc, data=b"MZ\x00\x00"))
    source = native.archive_dir(svc, 1) / event["file"]
    source.unlink()
    secret = source.parent.parent / "private.txt"
    secret.write_bytes(HTML)
    os.link(secret, source)
    with pytest.raises(ValueError, match="unsafe_report_file"):
        native.ingest(svc, 1, event)
    source.unlink()
    source.write_bytes(HTML)
    monkeypatch.setattr(native, "_MAX_BYTES", 8)
    with pytest.raises(ValueError, match="file_too_large"):
        native.ingest(svc, 1, event)
    assert not svc.repo.list_records("items", 1)
    assert secret.read_bytes() == HTML


@pytest.mark.parametrize(
    ("suffix", "part"),
    [
        (".docx", "word/document.xml"),
        (".xlsx", "xl/workbook.xml"),
        (".pptx", "ppt/presentation.xml"),
    ],
)
def test_office_exports_are_preserved_byte_for_byte(svc, suffix, part):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as doc:
        doc.writestr("[Content_Types].xml", "<Types />")
        doc.writestr(part, "<document />")
    receipt = export(svc, suffix=suffix, data=buf.getvalue(), kind="integrated")
    item = native.ingest(svc, 1, receipt)
    row = svc.require("items", 1, item["id"])
    assert item["native_kind"] == "integrated" and item["kind"] == "financial"
    assert native.download(svc, 1, row) == buf.getvalue()
