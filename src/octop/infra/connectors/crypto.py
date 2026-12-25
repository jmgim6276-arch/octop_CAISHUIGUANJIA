"""Fernet encryption for connector credentials."""

from __future__ import annotations

import json
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from octop.infra.db.repos.secrets import SecretRepo

_FERNET_KEY = "connector_fernet"


def _get_fernet(repo: SecretRepo) -> Fernet:
    raw = repo.get_or_create(_FERNET_KEY, Fernet.generate_key)
    return Fernet(raw)


def encrypt_credentials(repo: SecretRepo, payload: dict[str, Any]) -> bytes:
    f = _get_fernet(repo)
    return f.encrypt(json.dumps(payload, ensure_ascii=False).encode("utf-8"))


def decrypt_credentials(repo: SecretRepo, blob: bytes) -> dict[str, Any]:
    f = _get_fernet(repo)
    data = json.loads(f.decrypt(blob).decode("utf-8"))
    return data if isinstance(data, dict) else {}


def seal_oauth_grant(
    repo: SecretRepo, *, kind: str, user_id: int, tokens: dict[str, Any]
) -> dict[str, str]:
    """Keep private OAuth tokens out of plaintext pending settings and the browser."""
    data = {"kind": kind, "user_id": user_id, "tokens": tokens}
    return {"oauth_grant": encrypt_credentials(repo, data).decode("ascii")}


def open_oauth_grant(
    repo: SecretRepo, *, kind: str, user_id: int, credentials: dict[str, Any]
) -> dict[str, Any]:
    """Only accept a server-issued, owner-bound grant within the popup wait window."""
    try:
        key = credentials.get("oauth_grant")
        if isinstance(key, str) and set(credentials) == {"oauth_grant"}:
            payload = json.loads(_get_fernet(repo).decrypt(key.encode(), ttl=300))
            if payload.get("kind") == kind and payload.get("user_id") == user_id:
                tokens = payload.get("tokens")
                if isinstance(tokens, dict):
                    return tokens
    except InvalidToken:
        pass
    raise ValueError("A fresh browser authorization is required")
