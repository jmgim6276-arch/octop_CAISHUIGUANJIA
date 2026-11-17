from urllib.parse import parse_qs

import httpx
import pytest

from octop.infra.company_accounts.sms import SmsError, SmsSettings, normalize_phone, send_code


@pytest.mark.parametrize("phone", ["13800138000", "+86 138-0013-8000"])
def test_normalizes_mainland_phone_for_single_trial_identity(phone):
    assert normalize_phone(phone) == "13800138000"


@pytest.mark.parametrize(
    "phone", ["", "+1 1234567890", "13800138000,13900139000", "１２３４５６７８９０１"]
)
def test_rejects_non_mobile_or_multiple_numbers(phone):
    with pytest.raises(SmsError):
        normalize_phone(phone)


async def test_sms_posts_signed_body_without_secrets_in_url_or_settings_repr():
    settings = SmsSettings("fiction-id", "fiction-secret", "测试签名", "SMS_FICTION")
    seen = []

    def handle(request):
        seen.append(request)
        body = parse_qs(request.content.decode())
        assert body["Action"] == ["SendSms"]
        assert body["PhoneNumbers"] == ["13800138000"]
        assert body["TemplateParam"] == ['{"code":"012345"}']
        assert body["Signature"] and body["SignatureNonce"]
        assert not request.url.query
        assert "fiction-secret" not in request.content.decode()
        return httpx.Response(200, json={"Code": "OK"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        await send_code("13800138000", "012345", settings=settings, client=client)
    assert len(seen) == 1
    assert "fiction-secret" not in repr(settings)
    assert "fiction-id" not in repr(settings)


@pytest.mark.parametrize(
    "status,payload",
    [
        (403, {"Message": "fiction-secret"}),
        (200, {"Code": "ERROR", "Message": "13800138000 012345"}),
    ],
)
async def test_sms_error_is_sanitized_and_never_retried(status, payload):
    calls = []

    def handle(request):
        calls.append(request)
        return httpx.Response(status, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(SmsError) as error:
            await send_code(
                "13800138000",
                "012345",
                settings=SmsSettings("id", "fiction-secret", "QA", "SMS_QA"),
                client=client,
            )
    assert len(calls) == 1
    assert "012345" not in str(error.value)
    assert "13800138000" not in str(error.value)
    assert "fiction-secret" not in str(error.value)
