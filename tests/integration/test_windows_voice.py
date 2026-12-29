"""Authenticated desktop voice input stays in the local Windows recognizer."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from octop.infra.voice import windows_stt
from octop.infra.voice.adapters import STTResult
from tests.support.auth import create_user


async def test_only_voice_managers_receive_voice_credentials(
    env: tuple[httpx.AsyncClient, Any, dict[str, str]],
) -> None:
    client, _, admin = env
    member = await create_user(client, admin, username="voice-member")
    created = await client.post(
        "/api/admin/voice/providers",
        headers=admin,
        json={
            "name": "office-stt",
            "kind": "tencent",
            "capability": "stt",
            "base_url": "https://voice.invalid",
            "api_key": "fixture-key",
            "extra_json": '{"secret_key": "fixture-secret"}',
            "note": "fixture-note",
        },
    )
    assert created.status_code == 201
    response = await client.get("/api/voice/providers", headers=member)
    assert response.status_code == 200
    row = next(item for item in response.json() if item["name"] == "office-stt")
    assert row["api_key"] is row["note"] is row["base_url"] is None
    assert row["extra"] == {}
    assert "fixture" not in response.text
    admin_response = await client.get("/api/voice/providers", headers=admin)
    admin_row = next(item for item in admin_response.json() if item["name"] == "office-stt")
    assert admin_row["api_key"] == "fixture-key"
    assert admin_row["extra"]["secret_key"] == "fixture-secret"


async def test_default_voice_in_other_clients_does_not_invoke_windows_or_a_cloud(
    env: tuple[httpx.AsyncClient, Any, dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _srv, auth = env
    monkeypatch.setattr(windows_stt, "transcribe", lambda *_: pytest.fail("unexpected dictation"))
    active = await client.get("/api/voice/active", headers=auth)
    assert active.status_code == 200
    assert active.json()["stt"] == "browser"
    assert not active.json().get("stt_windows")
    response = await client.post(
        "/api/voice/stt",
        headers=auth,
        files={"audio": ("voice.wav", b"audio", "audio/wav")},
        data={"provider": "browser"},
    )
    assert response.status_code == 422


async def test_desktop_voice_requires_auth_and_stays_local_after_settings_change(
    env: tuple[httpx.AsyncClient, Any, dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, server, auth = env
    calls = []

    async def recognize(audio: bytes, language: str) -> STTResult:
        calls.append((audio, language))
        return STTResult("查询发票", 0.35)

    monkeypatch.setattr(windows_stt, "enabled", lambda *args: True)
    monkeypatch.setattr(windows_stt, "transcribe", recognize)
    active = await client.get("/api/voice/active", headers=auth)
    assert active.json()["stt_windows"] is True
    data = {"provider": "browser", "language": "zh-CN"}
    files = {"audio": ("voice.wav", b"sample", "audio/wav")}
    url = "/api/voice/stt"
    assert (await client.post(url, files=files, data=data)).status_code == 401
    assert not calls
    response = await client.post(url, headers=auth, files=files, data=data)
    assert response.status_code == 200
    assert response.json() == {"text": "查询发票", "confidence": 0.35}
    server.services.settings_repo.set("active_stt_provider", "test-cloud")
    active = await client.get("/api/voice/active", headers=auth)
    assert not active.json().get("stt_windows")
    response = await client.post(url, headers=auth, files=files, data=data)
    assert response.status_code == 422
    assert calls == [(b"sample", "zh-CN")]
