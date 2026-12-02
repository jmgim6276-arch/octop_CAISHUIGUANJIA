"""Signed installer publication, entitlement checks and background downloads."""

import base64
import io
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from starlette.responses import JSONResponse

from octop.api.deps import current_user
from octop.api.middleware.content_update import ContentUpdateMiddleware
from octop.api.routers import program_updates as client_routes
from octop.api.routers.company_program import router
from octop.infra.content.catalog import ContentError
from octop.infra.content.program_releases import ProgramPublisher, verify_program
from octop.infra.content.program_updates import ProgramUpdates
from octop.infra.content.release import key_id
from octop.infra.errors import ErrorCode, OctopError
from tests.unit.test_company_content_api import system  # noqa: F401


def test_program_signature_is_bound_to_payload_and_distribution_context(tmp_path):
    key = Ed25519PrivateKey.generate()
    store = ProgramPublisher(tmp_path, key)
    release = store.stage(
        io.BytesIO(b"MZ" + b"synthetic installer" * 20), "9.0.0", "windows-amd64", "QA"
    )
    keys = {key_id(key.public_key()): key.public_key()}
    assert verify_program(release["signature"], keys).version == "9.0.0"
    tampered = {**release["signature"], "payload": base64.b64encode(b"{}").decode()}
    with pytest.raises(ContentError):
        verify_program(tampered, keys)
    assert store.latest("windows-amd64", "customer") is None
    store.transition(release["build"], "test", ["pilot"])
    assert store.latest("windows-amd64", "customer") is None
    assert store.latest("windows-amd64", "pilot")["build"] == release["build"]
    store.transition(release["build"], "promote", [])
    with pytest.raises(ContentError, match="withdraw"):
        store.transition(release["build"], "test", ["pilot"])
    assert store.latest("windows-amd64", "customer")["status"] == "stable"
    assert store.download(release["build"], "customer").read_bytes().startswith(b"MZ")
    store.transition(release["build"], "withdraw", [])
    with pytest.raises(ContentError):
        store.download(release["build"], "customer")


@pytest.fixture
async def program_system(system):  # noqa: F811
    *_, app = system
    app.include_router(router, prefix="/api")
    return system


@pytest.mark.parametrize("partial", ["none", "short", "complete", "corrupt"])
async def test_operator_publish_and_licensed_background_download(
    program_system, tmp_path, monkeypatch, partial
):
    client, content, accounts, actor, account, token, operator_token, app = program_system
    headers = {"Authorization": "Bearer " + operator_token}
    payload = b"MZ" + b"synthetic installer, never executed" * 1024
    response = await client.post(
        "/api/company-program/admin",
        headers=headers,
        data={"version": "9.0.0", "platform": "windows-amd64", "notes": "QA"},
        files={"file": ("qa.exe", payload, "application/octet-stream")},
    )
    assert response.status_code == 200, response.text
    release = response.json()
    build = release["build"]
    assert (await client.get("/api/company-program/download?build=" + build)).status_code == 401
    public = {"Authorization": "Bearer " + token}
    assert (
        await client.get("/api/company-program/download?build=" + build, headers=public)
    ).status_code == 400
    response = await client.post(
        "/api/company-program/admin/" + build + "/promote", headers=headers, json={}
    )
    assert response.status_code == 204, response.text
    assert (
        await client.get("/api/company-program/download?build=" + build, headers=public)
    ).content == payload

    key = content.publisher.signing_key.public_key()
    trust = tmp_path / "trust.json"
    trust.write_text(
        json.dumps(
            {"format": 1, "keys": {key_id(key): base64.b64encode(key.public_bytes_raw()).decode()}}
        )
    )
    bridge = SimpleNamespace(
        url="http://test",
        transport=httpx.ASGITransport(app),
        verify=AsyncMock(),
        binding=lambda session, uid: {"remote_token": token},
    )
    edits = [0]

    def begin_edit():
        edits[0] += 1
        return True

    def end_edit():
        edits[0] -= 1

    manager = SimpleNamespace(
        try_begin_content_update=lambda: edits[0] == 0,
        end_content_update=lambda: None,
        begin_content_edit=begin_edit,
        end_content_edit=end_edit,
    )
    services = SimpleNamespace(
        paths=SimpleNamespace(root=tmp_path / "client"),
        company_client=bridge,
        config=SimpleNamespace(company_content_trust_file=str(trust), company_auth_mode="client"),
    )
    updates = ProgramUpdates(services, manager)
    monkeypatch.setenv("OCTOP_DESKTOP_EXECUTABLE", "synthetic-desktop.exe")
    if partial != "none":
        updates.root.mkdir(parents=True)
        (updates.root / (build + ".partial")).write_bytes(
            payload[:100]
            if partial == "short"
            else payload
            if partial == "complete"
            else b"bad" * len(payload)
        )
    monkeypatch.setattr(
        "octop.infra.content.program_updates.native_platform", lambda: "windows-amd64"
    )
    first = await updates.check(1, "local-reference")
    assert first["phase"] == "downloading"
    await updates.task
    assert updates.status()["phase"] == "ready"
    assert (updates.root / (build + ".exe")).read_bytes() == payload
    (updates.root / "result.json").write_text(json.dumps({"build": build, "status": "installed"}))
    await updates.report_result(1, "local-reference")
    assert not (updates.root / "result.json").exists()
    overview = (await client.get("/api/company-program/admin", headers=headers)).json()
    assert overview["receipts"][0]["status"] == "installed"
    manager.try_begin_content_update = lambda: False
    with pytest.raises(OctopError) as busy:
        await updates.apply(1, "local-reference")
    assert busy.value.code == ErrorCode.COMPANY_CONTENT_BUSY
    assert not (updates.root / "apply.json").exists()
    manager.try_begin_content_update = lambda: edits[0] == 0
    local = FastAPI()
    local.include_router(client_routes.router, prefix="/api")
    local.add_middleware(
        ContentUpdateMiddleware,
        server=SimpleNamespace(
            services=services, app_runtime=SimpleNamespace(agent_registry=manager)
        ),
    )

    @local.exception_handler(OctopError)
    async def error_handler(_, exc):
        return JSONResponse(exc.to_envelope(), status_code=exc.status)

    member = SimpleNamespace(id=1, is_admin=False, permissions=[])
    local.dependency_overrides[current_user] = lambda: member
    local.dependency_overrides[client_routes.updates] = lambda: updates
    local.dependency_overrides[client_routes.session] = lambda: "local-reference"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(local), base_url="http://client"
    ) as local_client:
        assert (await local_client.post("/api/program-updates/apply")).status_code == 403
        assert not (updates.root / "apply.json").exists()
        member.permissions = ["update"]
        response = await local_client.post("/api/program-updates/apply")
        assert response.status_code == 202, response.text
    assert edits[0] == 0
    assert (updates.root / "apply.json").is_file()
    assert updates.status()["phase"] == "applying"
    (updates.root / "apply.json").unlink()  # Simulate a rejected native launch.
    assert updates.status()["phase"] == "failed"
    updates.progress = {"phase": "idle", "downloaded": 0, "size": 0}
    await client.post("/api/company-program/admin/" + build + "/withdraw", headers=headers, json={})
    with pytest.raises(httpx.HTTPStatusError):
        await updates.apply(1, "local-reference")
    await updates.close()


async def test_customers_cannot_publish_installers(program_system):
    client, _, _, _, _, token, _, _ = program_system
    response = await client.post(
        "/api/company-program/admin",
        headers={"Authorization": "Bearer " + token},
        data={"version": "9.0.0", "platform": "windows-amd64"},
        files={"file": ("qa.exe", b"MZ-QA")},
    )
    assert response.status_code in {401, 403}
