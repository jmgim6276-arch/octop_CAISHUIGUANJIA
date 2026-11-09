"""Bind content distribution to the existing company account authority."""

from __future__ import annotations

from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from octop.infra.company_accounts.service import CompanyAccounts, digest
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User
from octop.infra.users.manager import UserManager

from .publisher import ContentPublisher


class ContentAuthority:
    def __init__(self, services: SharedServices, users: UserManager) -> None:
        self.accounts = CompanyAccounts(services, users)
        self.accounts.require_authority()
        secret = services.secret_repo.get_or_create(
            "company:content:ed25519:v1", lambda: Ed25519PrivateKey.generate().private_bytes_raw()
        )
        self.publisher = ContentPublisher(
            services.paths.root / "company-content-authority",
            Ed25519PrivateKey.from_private_bytes(secret),
        )

    def operator(self, actor: User) -> ContentPublisher:
        if not actor.is_admin or self.accounts.repo.member(actor.id) is not None:
            raise OctopError(ErrorCode.FORBIDDEN, "company content operator required")
        return self.publisher

    def customer(self, token: str) -> dict[str, Any]:
        identity = self.accounts.inspect(token)
        session = self.accounts.repo.session(digest(token))
        if session is None:
            raise OctopError(ErrorCode.COMPANY_SESSION_REVOKED, "company session missing")
        return {
            **identity,
            "device_id": session["device_id"],
            "device_name": session["device_name"],
        }
