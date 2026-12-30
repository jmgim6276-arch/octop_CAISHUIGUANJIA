"""FastAPI Depends, JWT helpers, and auth routing."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, cast

from fastapi import Depends, Header, Query, Request

from octop.infra.agents.client_startup import for_server as client_startup
from octop.infra.auth.tokens import InvalidToken as InvalidToken
from octop.infra.auth.tokens import TokenExpired as TokenExpired
from octop.infra.auth.tokens import decode_token as decode_token
from octop.infra.auth.tokens import sign_token as sign_token
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.permissions import PERMISSIONS, user_has_permission

if TYPE_CHECKING:
    from octop.infra.server import OctopServer
    from octop.infra.users.identity import User
else:
    from octop.infra.users.identity import User


# Sliding renew: when remaining life is below this fraction of configured TTL,
# middleware issues a fresh access token via ACCESS_TOKEN_RESPONSE_HEADER.
ACCESS_TOKEN_RESPONSE_HEADER = "X-Octop-Access-Token"
_SLIDING_RENEW_REMAINING_FRACTION = 1 / 3


# Paths that bypass JWT middleware (setup wizard, health, login).
_JWT_EXEMPT_PREFIXES = (
    "/api/setup/",
    "/api/health/",
    "/api/i18n/",
    "/api/connectors/oauth/callback",
    "/api/internal/mcp/",
    # Short-lived download links: the unguessable token is the credential.
    "/api/downloads/link/",
)
_JWT_EXEMPT_EXACT = (
    "/api/health",
    "/api/auth/login",
    "/api/auth/register",
    "/api/auth/phone-code",
    "/api/auth/registration",
    "/api/company-auth/register",
    "/api/company-auth/invitation/preview",
    "/api/company-auth/invitation/installer",
    "/api/company-auth/invitation/register",
    "/api/company-auth/phone-code",
    "/api/company-auth/registration",
    "/api/company-auth/login",
    "/api/company-auth/inspect",
    "/api/company-auth/activity",
    "/api/company-auth/membership",
    "/api/company-auth/password-reset",
    "/api/auth/company-password-reset",
    "/api/auth/company-invitation/preview",
    "/api/auth/company-invitation/register",
    "/api/company-auth/logout",
    "/api/company-auth/password",
    "/api/company-auth/models",
    "/api/company-auth/model-credentials",
    "/api/company-auth/model-usage",
    "/api/company-auth/tax-advisor",
    "/api/company-auth/members/list",
    "/api/company-auth/members/create",
    "/api/company-auth/members/update",
    "/api/company-auth/members/password",
    # Content distribution uses revocable company device sessions, not local JWTs.
    "/api/company-content/latest",
    "/api/company-content/changes",
    "/api/company-content/releases",
    "/api/company-content/release",
    "/api/company-content/download",
    "/api/company-content/receipt",
    "/api/company-program/latest",
    "/api/company-program/release",
    "/api/company-program/download",
    "/api/company-program/receipt",
    "/api/auth/captcha",
    "/api/auth/oidc/status",
    "/api/auth/oidc/start",
    "/api/auth/oidc/callback",
    "/api/auth/oidc/exchange",
    "/api/auth/oauth/status",
    "/api/auth/oauth/start",
    "/api/auth/oauth/callback",
    "/api/auth/oauth/exchange",
    "/api/auth/ldap/status",
    "/api/auth/invite/validate",
    "/api/auth/invite/redeem",
    "/api/docs",
    "/api/openapi.json",
)


def is_jwt_exempt_path(path: str) -> bool:
    return path in _JWT_EXEMPT_EXACT or any(path.startswith(p) for p in _JWT_EXEMPT_PREFIXES)


def is_jwt_exempt_request(request: Request) -> bool:
    return is_jwt_exempt_path(request.url.path)


def get_server(request: Request) -> OctopServer:
    server: OctopServer = request.app.state.octop_server
    if not getattr(server, "_started", False):
        raise OctopError(ErrorCode.INTERNAL_ERROR, "server not started")
    return server


def require_database(server: OctopServer) -> None:
    """Raise when the control-plane DB has not been bound yet (deferred setup)."""
    if not server.database_bound:
        raise OctopError(
            ErrorCode.SETUP_REQUIRED,
            "control-plane database not configured yet",
            status=503,
        )


def extract_raw_token(
    *,
    authorization: str | None = None,
    access_token: str | None = None,
) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    if access_token:
        return access_token
    return None


def _decode(server: OctopServer, token: str) -> dict[str, Any]:
    assert server.services is not None
    secret = server.services.secret_repo.get("jwt")
    if secret is None:
        raise OctopError(ErrorCode.INTERNAL_ERROR, "jwt secret missing")
    try:
        return decode_token(secret, token)
    except TokenExpired as exc:
        raise OctopError(ErrorCode.TOKEN_EXPIRED, "token expired") from exc
    except InvalidToken as exc:
        raise OctopError(ErrorCode.AUTH_FAILED, "invalid token") from exc


def resolve_user_from_token(server: OctopServer, token: str) -> User:
    payload = _decode(server, token)
    assert server.services is not None
    if getattr(
        server.services.config, "company_auth_mode", "local"
    ) == "client" and not payload.get("company_session"):
        raise OctopError(ErrorCode.COMPANY_SESSION_REVOKED, "company login required")
    assert server.user_manager is not None
    user = server.user_manager.get_by_id(int(payload["sub"]))
    if user is None:
        raise OctopError(ErrorCode.USER_DISABLED, "user not active")
    if getattr(server.services.config, "company_auth_mode", "local") == "authority":
        from octop.infra.company_accounts.service import CompanyAccounts

        CompanyAccounts(server.services, server.user_manager).require_operator(user)
    return user


async def ensure_company_access(
    server: Any, user: User, token: str, *, force: bool = False, allow_restricted: bool = False
) -> None:
    from octop.infra.company_accounts.client import client_for

    client = client_for(server)
    if client is not None:
        claims = _decode(server, token)
        identity = await client.verify(
            str(claims.get("company_session") or ""),
            user.id,
            force=force,
            allow_restricted=allow_restricted,
        )
        # The request may hold a User cached before another runtime refreshed roles.
        user.role = "user"
        user.permissions = client.local_permissions(identity)
        if getattr(identity, "access", None) == "full" and (startup := client_startup(server)):
            startup.activate(user.id)


def allows_restricted_company_session(request: Request) -> bool:
    # Membership actions enforce their own narrower allowlist in the domain service.
    return (request.method, request.url.path) in {
        ("GET", "/api/auth/me"),
        ("GET", "/api/company-members/personal-export"),
        ("POST", "/api/company-members/personal-export/local"),
        ("POST", "/api/company-members/membership"),
    }


def company_session_reference(server: Any, token: str) -> str:
    return str(_decode(server, token).get("company_session") or "")


def maybe_sliding_renew_token(server: OctopServer, token: str, user: User) -> str | None:
    """Return a fresh access token when ``token`` is past the sliding renew threshold.

    Threshold is one-third of ``access_token_ttl_seconds`` remaining. Active clients
    that pick up ``ACCESS_TOKEN_RESPONSE_HEADER`` stay signed in without re-login.
    """
    assert server.services is not None
    payload = _decode(server, token)
    ttl = int(server.services.config.access_token_ttl_seconds)
    remaining = int(payload["exp"]) - int(time.time())
    threshold = max(1, int(ttl * _SLIDING_RENEW_REMAINING_FRACTION))
    if remaining >= threshold:
        return None
    secret = server.services.secret_repo.get("jwt")
    if secret is None:
        raise OctopError(ErrorCode.INTERNAL_ERROR, "jwt secret missing")
    return sign_token(
        secret,
        sub=user.id,
        uname=user.username,
        role=user.role,
        ttl_seconds=ttl,
        company_session=payload.get("company_session"),
    )


def authenticate_request(request: Request, server: OctopServer) -> User:
    raw = extract_raw_token(
        authorization=request.headers.get("authorization"),
        access_token=request.query_params.get("access_token"),
    )
    if not raw:
        raise OctopError(ErrorCode.AUTH_FAILED, "missing credentials")
    return resolve_user_from_token(server, raw)


async def current_user(
    request: Request,
    server: OctopServer = Depends(get_server),
    authorization: str | None = Header(None),
    access_token: str | None = Query(None),
) -> User:
    cached = getattr(request.state, "octop_user", None)
    if cached is not None:
        user = cast("User", cached)
    else:
        raw = extract_raw_token(authorization=authorization, access_token=access_token)
        if not raw:
            raise OctopError(ErrorCode.AUTH_FAILED, "missing credentials")
        user = resolve_user_from_token(server, raw)
        await ensure_company_access(
            server,
            user,
            raw,
            force=request.url.path == "/api/auth/me",
            allow_restricted=allows_restricted_company_session(request),
        )
    agent_id = getattr(request, "path_params", {}).get("agent_id")
    if agent_id and (startup := client_startup(server)):
        await startup.ready(agent_id, owner=user.id)
    return user


def require_permission(key: str) -> Callable[..., Awaitable[User]]:
    """Dependency factory: require the module permission ``key``.

    ``admin`` is bypassed inside ``user_has_permission``. Unknown keys fail
    fast at construction so typos cannot silently grant access.
    """
    if key not in PERMISSIONS:
        raise RuntimeError(f"unknown permission key: {key}")

    async def _dep(user: User = Depends(current_user)) -> User:
        if not user_has_permission(user, key):
            raise OctopError(
                ErrorCode.FORBIDDEN,
                "permission required",
                details={"permission": key},
            )
        return user

    return _dep


def require_admin() -> Callable[..., Awaitable[User]]:
    """Dependency factory: require the admin role (no module key)."""

    async def _dep(user: User = Depends(current_user)) -> User:
        if not user.is_admin:
            raise OctopError(ErrorCode.FORBIDDEN, "admin required")
        return user

    return _dep
