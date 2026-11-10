"""Bound registration work by trusted source address before password hashing."""

import time
from typing import Any

from octop.infra.auth.captcha import current_env, ensure_captcha, load_effective, public_config
from octop.infra.company_accounts.service import CompanyAccounts
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.manager import UserManager


def registration_config(services: SharedServices) -> dict[str, Any]:
    effective = load_effective(services.settings_repo, services.secret_repo, current_env())
    return {"trial_hours": 24, "captcha": public_config(effective)}


async def register_trial(
    services: SharedServices,
    users: UserManager,
    *,
    source: str,
    username: str,
    password: str,
    contact: str = "",
    captcha_token: str | None = None,
) -> dict[str, Any]:
    svc = CompanyAccounts(services, users)
    svc.require_authority()
    services.company_registration_throttle.take(source)
    effective = load_effective(services.settings_repo, services.secret_repo, current_env())
    await ensure_captcha(effective, captcha_token, source)
    return await svc.register(username=username, password=password, contact=contact)


class RegistrationThrottle:
    def __init__(self) -> None:
        self.attempts: dict[str, list[float]] = {}

    def take(self, source: str) -> None:
        now = time.monotonic()
        self.attempts = {
            key: [stamp for stamp in stamps if stamp > now - 600]
            for key, stamps in self.attempts.items()
            if stamps[-1] > now - 600
        }
        stamps = self.attempts.get(source, [])
        if len(stamps) >= 10 or (source not in self.attempts and len(self.attempts) >= 4096):
            raise OctopError(
                ErrorCode.COMPANY_REGISTRATION_LIMIT,
                "registration rate exceeded",
                details={"minutes": 10, "retry_after_seconds": 600},
            )
        self.attempts[source] = [*stamps, now]
