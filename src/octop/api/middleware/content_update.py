"""Keep HTTP writes out of a content activation and account for in-flight mutations."""

from typing import Any

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from octop.infra.errors import ErrorCode, OctopError


class ContentUpdateMiddleware:
    def __init__(self, app: ASGIApp, server: Any) -> None:
        self.app = app
        self.server = server

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        runtime = getattr(self.server, "app_runtime", None)
        services = getattr(self.server, "services", None)
        config = getattr(services, "config", None)
        path = scope.get("path", "")
        guarded = (
            scope["type"] == "http"
            and getattr(config, "company_auth_mode", "local") == "client"
            and scope.get("method") not in {"GET", "HEAD", "OPTIONS"}
            and path.startswith("/api/")
            and not path.startswith("/api/content-updates")
            # These operations reserve the whole idle client through the backup service.
            and path
            not in {"/api/backup/create", "/api/backup/auto/run", "/api/program-updates/apply"}
            # Bundled login guards account creation, then reserves the whole host to seed.
            and not (
                path == "/api/auth/login" and getattr(config, "company_content_bundle_dir", "")
            )
        )
        if not guarded or runtime is None:
            await self.app(scope, receive, send)
            return
        manager = runtime.agent_registry
        if not manager.begin_content_edit():
            error = OctopError(ErrorCode.COMPANY_CONTENT_BUSY, "content update in progress")
            await JSONResponse(error.to_envelope(), status_code=error.status)(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        finally:
            manager.end_content_edit()
