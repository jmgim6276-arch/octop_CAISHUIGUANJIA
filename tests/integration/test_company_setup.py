from __future__ import annotations

import json
from pathlib import Path

from tests.support.app import octop_client, write_octop_config
from tests.support.auth import wizard_token


async def test_default_setup_needs_no_password_or_database_choice(tmp_octop_home: Path) -> None:
    async with octop_client(tmp_octop_home, bind_database=False) as (client, server):
        status = (await client.get("/api/setup/status")).json()
        assert status["wizard_password_required"] is False
        token = await wizard_token(client, tmp_octop_home)
        bound = await client.post("/api/setup/database", json={"driver": "sqlite"})
        assert bound.status_code == 200
        assert server.database_bound
        created = await client.post(
            "/api/setup/initial-admin",
            json={"username": "admin", "password": "TestPass12"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert created.status_code == 201
        assert (await client.post("/api/setup/begin")).status_code == 410


async def test_company_models_stay_on_server_and_finish_can_retry(tmp_octop_home: Path) -> None:
    config_file = tmp_octop_home / "company-private.json"
    secret = "fake-integration-key-not-for-the-browser"
    config_file.write_text(
        json.dumps(
            {
                "name": "company",
                "base_url": "https://example.test/v1",
                "api_key": secret,
                "models": [
                    {"id": "model-a", "name": "Model A"},
                    {"id": "model-b", "name": "Model B"},
                ],
            }
        ),
        encoding="utf-8",
    )
    write_octop_config(tmp_octop_home, company_model_file=str(config_file))
    async with octop_client(tmp_octop_home) as (client, server):
        # Operator-provisioned choices are also available before/without rerunning setup.
        assert server.services.provider_repo.get_by_name("company") is not None
        assert (await client.get("/api/setup/company-models")).status_code == 401
        token = await wizard_token(client, tmp_octop_home)
        headers = {"Authorization": f"Bearer {token}"}
        response = await client.get("/api/setup/company-models", headers=headers)
        assert response.status_code == 200
        assert response.json()["default_model"] is None
        assert secret not in response.text
        assert "example.test" not in response.text
        admin = await client.post(
            "/api/setup/initial-admin",
            headers=headers,
            json={"username": "admin", "password": "TestPass12"},
        )
        admin_headers = {"Authorization": f"Bearer {admin.json()['access_token']}"}
        invalid = await client.post(
            "/api/setup/finish", headers=admin_headers, json={"company_model_id": "not-approved"}
        )
        assert invalid.status_code == 400
        ambiguous = await client.post(
            "/api/setup/finish",
            headers=admin_headers,
            json={
                "company_model_id": "model-a",
                "provider_draft": {"name": "custom", "type": "openai"},
            },
        )
        assert ambiguous.status_code == 400
        for _ in range(2):
            finished = await client.post(
                "/api/setup/finish", headers=admin_headers, json={"company_model_id": "model-b"}
            )
            assert finished.status_code == 200, finished.text
            assert secret not in finished.text
        provider = server.services.provider_repo.get_by_name("company")
        assert provider is not None
        assert provider.api_key == secret
        assert [model["id"] for model in json.loads(provider.models_json)] == ["model-b", "model-a"]
        assert len(server.services.provider_repo.list_all()) == 1


async def test_model_sync_requires_setup_authorization(patched_app_client, monkeypatch) -> None:
    from octop.api.routers import setup

    client, _, home = patched_app_client
    response = await client.post(
        "/api/setup/fetch-models",
        json={
            "api_key": "fake-test-key",
            "base_url": "https://example.test/v1",
        },
    )
    assert response.status_code == 401

    async def fetch_models(**kwargs):
        assert kwargs["api_key"] == "fake-test-key"
        return {"ok": True, "models": [{"id": "new-model", "name": "New model"}]}

    monkeypatch.setattr(setup, "fetch_openai_compatible_models", fetch_models)
    token = await wizard_token(client, home)
    allowed = await client.post(
        "/api/setup/fetch-models",
        json={"api_key": "fake-test-key", "base_url": "https://example.test/v1"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert allowed.status_code == 200
    assert allowed.json()["models"][0]["id"] == "new-model"
    assert "fake-test-key" not in allowed.text
