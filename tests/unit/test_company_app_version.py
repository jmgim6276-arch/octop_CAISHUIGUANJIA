"""The installed app reports its own version even before a session exists."""

from types import SimpleNamespace

import httpx
import pytest

from octop import __version__
from octop.infra.company_accounts.client import CompanyClient
from octop.infra.errors import ErrorCode, OctopError


@pytest.mark.parametrize(
    ("action", "authenticated"),
    [
        ("registration", False),
        ("phone-code", False),
        ("register", False),
        ("login", False),
        ("inspect", True),
        ("members/list", True),
        ("model-credentials", True),
        ("model-usage", True),
        ("logout", True),
    ],
)
async def test_company_requests_report_the_installed_version(action, authenticated):
    def handle(request):
        assert request.url == f"https://authority.invalid/api/company-auth/{action}"
        assert request.headers.get_list("X-KXCZ-App-Version") == [__version__]
        assert request.headers.get("Authorization") == ("Bearer device" if authenticated else None)
        return httpx.Response(200, json={})

    cfg = SimpleNamespace(company_auth_url="https://authority.invalid")
    client = CompanyClient(
        SimpleNamespace(config=cfg, db=None), transport=httpx.MockTransport(handle)
    )
    assert (
        await client.request(
            action,
            method="GET" if action == "registration" else "POST",
            token="device" if authenticated else "",
        )
        == {}
    )


async def test_upgrade_required_does_not_look_like_a_password_error():
    def handle(request):
        return httpx.Response(426, json={"error": {"code": "COMPANY_CLIENT_UPGRADE_REQUIRED"}})

    cfg = SimpleNamespace(company_auth_url="https://authority.invalid")
    client = CompanyClient(
        SimpleNamespace(config=cfg, db=None), transport=httpx.MockTransport(handle)
    )
    with pytest.raises(OctopError) as exc:
        await client.request("login", body={})
    assert exc.value.code == ErrorCode.COMPANY_CLIENT_UPGRADE_REQUIRED
    assert exc.value.status == 426
