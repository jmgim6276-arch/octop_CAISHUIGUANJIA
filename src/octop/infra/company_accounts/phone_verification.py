"""Server-side phone verification and one-time trial identity proofs."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from typing import Any

import httpx

from octop.infra.company_accounts.sms import SmsError, SmsSettings, normalize_phone, send_code
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError


class PhoneVerification:
    def __init__(self, services: SharedServices) -> None:
        self.services = services
        self.repo = services.company_account_repo

    def _digest(self, purpose: str, value: str) -> str:
        key = self.services.secret_repo.get_or_create(
            "company:phone-proof", lambda: secrets.token_bytes(32)
        )
        return hmac.new(key, f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()

    @staticmethod
    def _phone(value: str) -> str:
        try:
            return normalize_phone(value)
        except SmsError:
            raise OctopError(
                ErrorCode.COMPANY_PHONE_INVALID, "phone verification rejected"
            ) from None

    def phone_hash(self, phone: str) -> str:
        """Use the same server-salted identity for invitations and verified accounts."""
        return self._digest("phone", self._phone(phone))

    async def issue(self, phone: str, source: str, *, client: httpx.AsyncClient) -> dict[str, Any]:
        phone = self._phone(phone)
        try:
            settings = SmsSettings.from_env()
        except SmsError:
            raise OctopError(
                ErrorCode.COMPANY_SMS_UNAVAILABLE, "phone verification rejected"
            ) from None
        challenge_id = secrets.token_urlsafe(32)
        code = f"{secrets.randbelow(1000000):06d}"
        now = int(time.time())
        try:
            self.repo.reserve_phone_code(
                challenge_id=challenge_id,
                phone_hash=self._digest("phone", phone),
                source_hash=self._digest("source", source),
                code_hash=self._digest("code", challenge_id + ":" + code),
                now=now,
                expires_at=now + 300,
            )
        except ValueError:
            raise OctopError(ErrorCode.COMPANY_SMS_LIMIT, "phone verification rejected") from None
        try:
            await send_code(phone, code, settings=settings, client=client)
        except SmsError:
            self.repo.cancel_phone_code(challenge_id)
            raise OctopError(
                ErrorCode.COMPANY_SMS_UNAVAILABLE, "phone verification rejected"
            ) from None
        return {"challenge_id": challenge_id, "expires_in": 300, "retry_after": 60}

    def verify(self, phone: str, challenge_id: str, code: str) -> tuple[str, str]:
        phone_hash = self._digest("phone", self._phone(phone))
        if not re.fullmatch(r"[0-9]{6}", code) or not self.repo.verify_phone_code(
            challenge_id,
            phone_hash,
            self._digest("code", challenge_id + ":" + code),
            int(time.time()),
        ):
            raise OctopError(ErrorCode.COMPANY_PHONE_CODE_INVALID, "phone verification rejected")
        return challenge_id, phone_hash
