"""Lock down all non-/setup endpoints while no users exist.

Returns ``503 {"setup_required": true}`` so the SPA can hard-redirect
to ``/setup``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

_OPEN_PREFIXES = (
    "/api/setup/",
    "/api/health/",
)


def install(app: Any, server: Any) -> None:
    @app.middleware("http")  # type: ignore[untyped-decorator]
    async def _lockdown(
        request: Request,
        call_next: Callable[[Request], Awaitable[Any]],
    ) -> Any:
        path = request.url.path
        if not path.startswith("/api/"):
            return await call_next(request)
        cfg = server.services.config if server.services else getattr(server, "config", None)
        if (
            cfg
            and getattr(cfg, "company_auth_mode", "local") == "client"
            and path
            in {
                "/api/auth/login",
                "/api/auth/register",
                "/api/auth/phone-code",
                "/api/auth/registration",
                "/api/auth/company-invitation/preview",
                "/api/auth/company-invitation/register",
                "/api/auth/company-password-reset",
                "/api/auth/captcha",
                "/api/auth/oauth/status",
                "/api/auth/ldap/status",
                "/api/auth/oidc/status",
                # Login hydrates public labels before a company identity exists.
                "/api/i18n/tools",
                "/api/i18n/skills",
            }
        ):
            return await call_next(request)
        open_exact = ["/api/health"]
        if cfg and cfg.enable_api_docs:
            open_exact.extend(("/api/docs", "/api/openapi.json"))
        if path in open_exact or any(path.startswith(p) for p in _OPEN_PREFIXES):
            return await call_next(request)
        if server.user_manager is None or server.user_manager.count() == 0:
            return JSONResponse(
                status_code=503,
                content={"setup_required": True},
            )
        return await call_next(request)
