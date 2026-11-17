"""Liveness probe (no auth)."""

from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, Depends

from octop.api.deps import get_server

router = APIRouter()


@router.get("", summary="Health check")
async def health(server: Any = Depends(get_server)) -> dict[str, Any]:
    """Liveness probe: database reachability, user count, and loaded agents. No auth required."""
    bound = server.database_bound
    users = server.user_manager.count() if server.user_manager is not None else 0
    agents = (
        len(server.app_runtime.agent_registry.list_rows()) if server.app_runtime is not None else 0
    )
    result: dict[str, Any] = {
        "ok": True,
        "started_at": server._started_at,
        "db": bound,
        "users_loaded": users,
        "agents_running": agents,
    }
    config = server.services.config if server.services else None
    mode = getattr(config, "company_auth_mode", "local")
    if mode != "local":
        result["company_auth_mode"] = mode
        if mode == "client":
            result["company_auth_url"] = str(getattr(config, "company_auth_url", "")).rstrip("/")
    if mode == "client" and (profile_id := os.environ.get("OCTOP_DESKTOP_PROFILE_ID")):
        result["desktop_profile_id"] = profile_id
    return result
