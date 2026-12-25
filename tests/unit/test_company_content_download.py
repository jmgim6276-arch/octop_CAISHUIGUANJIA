"""A client authenticates metadata before downloading bytes and never forwards credentials."""

from types import SimpleNamespace

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from octop.infra.content.catalog import ContentError, canonical_json
from octop.infra.content.client import ReleaseCache
from octop.infra.content.download import ContentDownload
from octop.infra.content.release import build_release, key_id
from octop.infra.errors import ErrorCode, OctopError
from tests.unit.test_company_content_release import source_fixture  # noqa: F401


@pytest.fixture
def downloader(tmp_path, source):
    key = Ed25519PrivateKey.generate()
    payload, signed = build_release(source, key)
    metadata = {
        "release": {
            "version": "1.0.0",
            "status": "stable",
            "notes": "QA",
            "signature": signed.model_dump(),
        }
    }
    requests = []

    def handle(request):
        requests.append(request)
        assert request.headers["authorization"] == "Bearer device-secret"
        if request.url.path.endswith("latest"):
            return httpx.Response(200, json=metadata)
        if request.url.path.endswith("download"):
            return httpx.Response(200, content=payload)
        return httpx.Response(204)

    def binding(session, user_id):
        assert (session, user_id) == ("local-binding", 7)
        return {"remote_token": "device-secret"}

    accounts = SimpleNamespace(
        url="https://company.invalid", transport=httpx.MockTransport(handle), binding=binding
    )
    cache = ReleaseCache(
        tmp_path / "cache",
        {key_id(key.public_key()): key.public_key()},
        app_version="1.0.2",
        capabilities={"python"},
    )
    return ContentDownload(accounts, cache), metadata, requests, payload


async def test_download_and_receipt_use_account_binding(downloader):
    download, _, requests, _ = downloader
    result = await download.download(7, "local-binding", "1.0.0")
    assert result.catalog.version == "1.0.0"
    assert download.cache.load("1.0.0").catalog == result.catalog
    await download.receipt(7, "local-binding", version="1.0.0", status="downloaded")
    assert len(requests) == 3
    assert all(r.headers.get_list("X-KXCZ-App-Version") == ["1.0.2"] for r in requests)
    assert b"device-secret" not in canonical_json(result.catalog.model_dump())


async def test_client_upgrade_is_not_reported_as_unavailable_storage(downloader):
    download, *_ = downloader
    download.accounts.transport = httpx.MockTransport(lambda _: httpx.Response(426))
    with pytest.raises(OctopError) as exc:
        await download.check(7, "local-binding")
    assert exc.value.code == ErrorCode.COMPANY_CLIENT_UPGRADE_REQUIRED


async def test_untrusted_metadata_is_rejected_before_archive_request(downloader):
    download, metadata, requests, _ = downloader
    metadata["release"]["signature"]["key_id"] = "untrusted"
    with pytest.raises(ContentError):
        await download.download(7, "local-binding", "1.0.0")
    assert len(requests) == 1


async def test_changed_head_requires_customer_to_check_again(downloader):
    download, _, requests, _ = downloader
    with pytest.raises(ContentError, match="check again"):
        await download.download(7, "local-binding", "1.0.1")
    assert len(requests) == 1


@pytest.mark.parametrize("status", [301, 302, 307, 401, 403, 500])
async def test_failure_and_redirect_never_follow_credentials(downloader, status):
    download, _, _, _ = downloader
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(status, headers={"location": "https://other.invalid/steal"})

    download.accounts.transport = httpx.MockTransport(handle)
    with pytest.raises(OctopError) as error:
        await download.check(7, "local-binding")
    assert error.value.code == (
        ErrorCode.COMPANY_SESSION_REVOKED
        if status in {401, 403}
        else ErrorCode.COMPANY_AUTH_UNAVAILABLE
    )
    assert len(requests) == 1


@pytest.mark.parametrize(
    "headers", [{}, {"content-length": "99999999"}, {"content-length": "invalid"}]
)
async def test_bounded_response_with_or_without_content_length(downloader, headers):
    download, _, _, _ = downloader
    download.accounts.transport = httpx.MockTransport(
        lambda _: httpx.Response(200, headers=headers, content=b"x" * 70000)
    )
    with pytest.raises(ContentError, match="size"):
        await download.check(7, "local-binding")
