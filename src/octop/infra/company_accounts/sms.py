"""Aliyun SMS transport. Codes and provider secrets never enter URLs or errors.

API: https://help.aliyun.com/zh/sms/developer-reference/api-dysmsapi-2017-05-25-sendsms
RPC signing: https://help.aliyun.com/zh/actiontrail/developer-reference/request-signatures
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import quote

import httpx


class SmsError(Exception):
    """Sanitized transport/configuration failure; never includes provider payloads."""


def normalize_phone(value: str) -> str:
    phone = value.strip().replace(" ", "").replace("-", "")
    if phone.startswith("+86"):
        phone = phone[3:]
    if not re.fullmatch(r"1[3-9][0-9]{9}", phone):
        raise SmsError("invalid mainland mobile number")
    return phone


@dataclass(frozen=True)
class SmsSettings:
    access_key_id: str = field(repr=False)
    access_key_secret: str = field(repr=False)
    sign_name: str
    template_code: str

    @classmethod
    def from_env(cls) -> SmsSettings:
        fields = [
            os.environ.get("KXCZ_SMS_" + name, "").strip()
            for name in (
                "ACCESS_KEY_ID",
                "ACCESS_KEY_SECRET",
                "SIGN_NAME",
                "TEMPLATE_CODE",
            )
        ]
        if not all(fields):
            raise SmsError("SMS service is not configured")
        return cls(*fields)


def signed_parameters(parameters: dict[str, str], secret: str) -> dict[str, str]:
    canonical = "&".join(
        f"{quote(key, safe='~')}={quote(value, safe='~')}"
        for key, value in sorted(parameters.items())
    )
    payload = "POST&%2F&" + quote(canonical, safe="~")
    signature = base64.b64encode(
        hmac.new((secret + "&").encode(), payload.encode(), hashlib.sha1).digest()
    ).decode()
    return {**parameters, "Signature": signature}


async def send_code(
    phone: str, code: str, *, settings: SmsSettings, client: httpx.AsyncClient
) -> None:
    phone = normalize_phone(phone)
    if not re.fullmatch(r"[0-9]{6}", code):
        raise SmsError("invalid verification code format")
    parameters = signed_parameters(
        {
            "Action": "SendSms",
            "Version": "2017-05-25",
            "Format": "JSON",
            "RegionId": "cn-hangzhou",
            "AccessKeyId": settings.access_key_id,
            "SignatureMethod": "HMAC-SHA1",
            "SignatureVersion": "1.0",
            "SignatureNonce": uuid.uuid4().hex,
            "Timestamp": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "PhoneNumbers": phone,
            "SignName": settings.sign_name,
            "TemplateCode": settings.template_code,
            "TemplateParam": json.dumps({"code": code}, separators=(",", ":")),
        },
        settings.access_key_secret,
    )
    try:
        # SMS SendSms is not idempotent. Do not retry ambiguous responses.
        response = await client.post(
            "https://dysmsapi.aliyuncs.com/",
            data=parameters,
            timeout=15,
            follow_redirects=False,
        )
        if response.status_code != 200 or response.json().get("Code") != "OK":
            raise SmsError("SMS delivery was not confirmed")
    except (httpx.HTTPError, ValueError, AttributeError):
        raise SmsError("SMS delivery was not confirmed") from None
