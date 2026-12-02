"""Bound registration work by trusted source address before password hashing."""

import time
from typing import Any

import httpx

from octop.infra.auth.captcha import current_env, ensure_captcha, load_effective, public_config
from octop.infra.company_accounts.phone_verification import PhoneVerification
from octop.infra.company_accounts.service import CompanyAccounts
from octop.infra.company_accounts.sms import SmsError, SmsSettings
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.manager import UserManager


def registration_config(services: SharedServices) -> dict[str, Any]:
    effective = load_effective(services.settings_repo, services.secret_repo, current_env())
    try:
        SmsSettings.from_env()
        sms_available = True
    except SmsError:
        sms_available = False
    return {
        "trial_hours": 24,
        "captcha": public_config(effective),
        "phone_required": True,
        "sms_available": sms_available,
    }


async def issue_phone_code(
    services: SharedServices,
    users: UserManager,
    *,
    source: str,
    phone: str,
    captcha_token: str | None = None,
) -> dict[str, Any]:
    CompanyAccounts(services, users).require_authority()
    effective = load_effective(services.settings_repo, services.secret_repo, current_env())
    await ensure_captcha(effective, captcha_token, source)
    async with httpx.AsyncClient(timeout=15, follow_redirects=False, trust_env=False) as client:
        return await PhoneVerification(services).issue(phone, source, client=client)


async def register_trial(
    services: SharedServices,
    users: UserManager,
    *,
    source: str,
    username: str,
    password: str,
    phone: str,
    challenge_id: str,
    sms_code: str,
    contact: str = "",
) -> dict[str, Any]:
    svc = CompanyAccounts(services, users)
    svc.require_authority()
    services.company_registration_throttle.take(source)
    proof = PhoneVerification(services).verify(phone, challenge_id, sms_code)
    return await svc.register(
        username=username,
        password=password,
        contact=contact,
        phone_verification=proof,
        require_model_key=True,
    )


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
