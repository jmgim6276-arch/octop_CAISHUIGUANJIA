"""User-scoped dialog persistence through the production auth and contract routes."""

from tests.unit.contracts import test_workbench
from tests.unit.contracts.test_workbench import API, _auth

from octop.infra.content.storage import content_lock

client = test_workbench.client
services = test_workbench.services

DIALOGS = API + "/dialogs"
TURN = {
    "text": "审查采购合同",
    "reply": "needFile",
    "customer_id": "",
    "stance": "中立",
    "mode": "all",
}


async def test_conversation_order_turns_and_deletion_are_independent(client):
    assert (await client.get(DIALOGS)).json() == []
    first = (await client.post(DIALOGS, json=TURN)).json()
    assert first["title"] == TURN["text"] and first["record_id"] == ""
    assert "owner" not in first
    second = (await client.post(DIALOGS, json={**TURN, "text": "", "file": "合同.docx"})).json()
    assert second["title"] == "合同.docx"
    assert (await client.get(API)).json() == []
    assert (await client.get(DIALOGS)).json() == [second, first]
    url = DIALOGS + "/" + first["id"]
    turn = {"text": "改按乙方立场", "reply": "confirm", "file": "乙方.docx"}
    updated = (
        await client.post(url + "/turns", json={**TURN, **turn, "stance": "乙方", "mode": "tax"})
    ).json()
    assert updated["stance"] == "乙方" and updated["mode"] == "tax"
    assert updated["turns"] == [{"text": TURN["text"], "reply": TURN["reply"]}, turn]
    assert (await client.get(DIALOGS)).json() == [updated, second]
    record = (await client.post(API + "/sample")).json()
    ref = {"record_id": record["id"]}
    linked = (await client.put(url + "/record", json=ref)).json()
    assert linked["record_id"] == record["id"]
    assert (await client.get(DIALOGS)).json() == [linked, second]
    assert (await client.delete(url)).json() == {"ok": True}
    assert (await client.get(API + "/" + record["id"])).json() == record
    assert (await client.get(DIALOGS)).json() == [second]
    assert (await client.put(DIALOGS + "/" + second["id"] + "/record", json=ref)).status_code == 200
    assert (await client.delete(API + "/" + record["id"])).status_code == 200
    [remaining] = (await client.get(DIALOGS)).json()
    assert remaining["record_id"] == "" and remaining["turns"] == second["turns"]


async def test_dialog_customer_and_account_cannot_be_switched(client, services):
    other = _auth(services, 2)
    customer = (await client.post("/api/customers", json={"name": "虚构甲公司"})).json()["id"]
    body = {**TURN, "customer_id": customer}
    dialog = (await client.post(DIALOGS, json=body)).json()
    url = DIALOGS + "/" + dialog["id"]
    assert (await client.post(DIALOGS, json=body, headers=other)).status_code == 404
    assert (await client.get(DIALOGS, headers=other)).json() == []
    assert (await client.post(url + "/turns", json=body, headers=other)).status_code == 404
    assert (await client.delete(url, headers=other)).status_code == 404
    assert (await client.post(url + "/turns", json=TURN)).status_code == 422
    own = (await client.post(API + "/sample", data={"customer_id": customer})).json()
    unassigned = (await client.post(API + "/sample")).json()
    foreign = (await client.post(API + "/sample", headers=other)).json()
    for key in [unassigned["id"], foreign["id"], ".."]:
        assert (await client.put(url + "/record", json={"record_id": key})).status_code == 404
    ref = {"record_id": own["id"]}
    assert (await client.put(url + "/record", json=ref, headers=other)).status_code == 404
    assert (await client.put(url + "/record", json=ref)).status_code == 200
    assert (await client.delete("/api/customers/" + customer)).status_code == 200
    assert (await client.get(DIALOGS)).json() == []
    assert (await client.post(url + "/turns", json=body)).status_code == 404


async def test_unassigned_can_gain_own_customer_once_by_turn_or_link(client, services):
    own = (await client.post("/api/customers", json={"name": "虚构甲"})).json()["id"]
    foreign = (
        await client.post("/api/customers", json={"name": "虚构乙"}, headers=_auth(services, 2))
    ).json()["id"]
    a, b, c = [
        DIALOGS + "/" + (await client.post(DIALOGS, json=TURN)).json()["id"] for _ in range(3)
    ]
    records = [
        (await client.post(API + "/sample", data={"customer_id": cid})).json()["id"]
        for cid in (own, own, "")
    ]
    selected = {**TURN, "customer_id": own}
    assert (
        await client.post(a + "/turns", json={**TURN, "customer_id": foreign})
    ).status_code == 404
    assert (await client.post(a + "/turns", json=selected)).json()["customer_id"] == own
    assert (await client.post(a + "/turns", json=TURN)).status_code == 422
    ref = {"record_id": records[0]}
    linked = (await client.put(b + "/record", json=ref)).json()
    assert linked["customer_id"] == own and linked["record_id"] == records[0]
    assert (await client.put(b + "/record", json=ref)).json() == linked
    assert (await client.put(b + "/record", json={"record_id": records[1]})).status_code == 422
    assert (await client.post(b + "/turns", json=TURN)).status_code == 422
    assert (await client.put(c + "/record", json={"record_id": records[2]})).status_code == 200
    assert (await client.post(c + "/turns", json=selected)).status_code == 422
    assert linked in (await client.get(DIALOGS)).json()


async def test_invalid_turns_and_busy_writer_do_not_overwrite_history(client, services):
    for patch in (
        {"text": " "},
        {"text": "字" * 5001},
        {"reply": "arbitrary"},
        {"stance": "丙方"},
        {"mode": "bad"},
        {"file": "../private.docx"},
        {"record_id": "unauthorized"},
    ):
        assert (await client.post(DIALOGS, json={**TURN, **patch})).status_code == 422
    assert (await client.get(DIALOGS)).json() == []
    dialog = (await client.post(DIALOGS, json={**TURN, "text": "字" * 5000})).json()
    assert len(dialog["turns"][0]["text"]) == 5000
    with content_lock(services.paths.customers_dir / "1" / "contract-dialogs"):
        url = DIALOGS + "/" + dialog["id"] + "/turns"
        assert (await client.post(url, json=TURN)).status_code == 409
    assert (await client.get(DIALOGS)).json() == [dialog]


async def test_saved_draft_turn_refers_to_template_by_id_only(client):
    template_id = "01J4N5THNK2F7Q831HDT956RMB"
    payload = {**TURN, "text": "按范本起草", "reply": "otherTask", "template_id": template_id}
    dialog = (await client.post(DIALOGS, json=payload)).json()
    assert dialog["turns"] == [
        {"text": payload["text"], "reply": "otherTask", "template_id": template_id}
    ]
    assert (await client.get(DIALOGS)).json() == [dialog]
    assert (
        await client.post(DIALOGS, json={**payload, "template_id": "../outside"})
    ).status_code == 422
