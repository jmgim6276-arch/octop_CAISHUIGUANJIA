"""Offline coverage for the private OpenCPAi client. Never call a live resource."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock
from urllib.parse import parse_qs, urlsplit

import pytest
from mcp.types import CallToolResult, TextContent, Tool

from octop.infra.connectors import opencpai
from octop.infra.connectors.oauth import mcp, registry

URL = "https://api.opencpai.com/mcp"
TOKEN = "private-bearer"
SCOPE = "audit:read"


async def test_registration_and_authorization_never_request_write(monkeypatch):
    metadata = {
        "authorization_endpoint": "https://api.opencpai.com/authorize",
        "registration_endpoint": "https://api.opencpai.com/register",
        "token_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": ["audit:read", "audit:write"],
    }
    monkeypatch.setattr(registry, "fetch_authorization_metadata", AsyncMock(return_value=metadata))
    monkeypatch.setattr(
        mcp, "_ensure_mcp_oauth_url", AsyncMock(return_value=metadata["registration_endpoint"])
    )
    post = AsyncMock(return_value=Mock(json=lambda: {"client_id": "public"}))
    monkeypatch.setattr(mcp, "safe_request", post)
    callback = "http://127.0.0.1:8088/api/connectors/oauth/callback"
    url, _, ctx = await registry.start_oauth(
        kind="opencpai", redirect_uri=callback, state="s", settings_repo=None
    )
    args = parse_qs(urlsplit(url).query)
    assert args["scope"] == [SCOPE]
    assert args["resource"] == [URL]
    assert args["code_challenge_method"] == ["S256"]
    assert ctx["client_id"] == "public"
    assert post.await_args.kwargs["json"]["scope"] == SCOPE
    metadata["scopes_supported"] = ["audit:write"]
    with pytest.raises(ValueError):
        await registry.start_oauth(
            kind="opencpai", redirect_uri=callback, state="s", settings_repo=None
        )
    post.assert_awaited_once()


async def test_reject_scope_escalation_on_exchange_and_refresh(monkeypatch):
    data = {"client_id": "public", "metadata": {}, "flow": "mcp"}
    monkeypatch.setattr(registry, "load_oauth_ctx", lambda *a: data)
    monkeypatch.setattr(registry, "fetch_authorization_metadata", AsyncMock(return_value={}))
    tokens = mcp._normalize_tokens({"access_token": TOKEN, "scope": "audit:read audit:write"})
    monkeypatch.setattr(registry, "exchange_authorization_code", AsyncMock(return_value=tokens))
    monkeypatch.setattr(registry, "refresh_access_token", AsyncMock(return_value=tokens))
    with pytest.raises(ValueError, match="scope"):
        await registry.exchange_oauth_code(
            kind="opencpai",
            code="code",
            redirect_uri="uri",
            code_verifier="verifier",
            settings_repo=None,
            state_id="s",
        )
    with pytest.raises(ValueError, match="scope"):
        await registry.refresh_oauth_credentials(
            kind="opencpai",
            creds={"refresh_token": "refresh", "oauth_client_id": "public"},
            settings_repo=None,
        )


@pytest.fixture
def service():
    return SimpleNamespace(
        private_connections=Mock(return_value=[SimpleNamespace(instance_id="mine")]),
        ensure_fresh_credentials=AsyncMock(
            return_value={"access_token": TOKEN, "scope": SCOPE, "oauth_client_id": "public"}
        ),
    )


@pytest.fixture
def session(monkeypatch):
    transport = MagicMock()
    transport.return_value.__aenter__.return_value = (None, None, None)
    monkeypatch.setattr(opencpai, "streamable_http_client", transport)
    current = AsyncMock()
    manager = MagicMock()
    manager.return_value.__aenter__.return_value = current
    monkeypatch.setattr(opencpai, "ClientSession", manager)
    current.list_tools.return_value = SimpleNamespace(
        tools=[
            Tool(name="start_audit", inputSchema={}),
            Tool(name="create_upload_session", inputSchema={}),
            Tool(
                name="search_knowledge",
                inputSchema={"properties": {"query": {"type": "string"}}, "required": ["query"]},
            ),
            Tool(
                name="get_knowledge_page",
                inputSchema={
                    "properties": {"page_id": {"type": "string"}, "offset": {"type": "integer"}},
                    "required": ["page_id"],
                },
            ),
        ],
        nextCursor=None,
    )
    return current, transport


async def test_only_two_read_tools_and_no_redirects(service, session):
    current, transport = session
    current.call_tool.return_value = CallToolResult(
        content=[TextContent(type="text", text='[{"page_id":"abc","title":"测试"}]')]
    )
    result = await opencpai.lookup_knowledge(service, user_id=9, query="审计准则第1101号")
    assert result["ok"] and "abc" in result["content"]
    current.call_tool.assert_awaited_once_with("search_knowledge", {"query": "审计准则第1101号"})
    assert transport.call_args.args == (URL,)
    client = transport.call_args.kwargs["http_client"]
    assert not client.follow_redirects
    assert client.headers["Authorization"] == "Bearer " + TOKEN
    current.call_tool.reset_mock()
    url = "https://www.opencpai.com/knowledge/pages/abc.html"
    current.call_tool.return_value = CallToolResult(
        content=[], structuredContent={"title": "标题", "url": url, "content": "文" * 9000}
    )
    detail = await opencpai.lookup_knowledge(service, user_id=9, page_id="abc", offset=50)
    current.call_tool.assert_awaited_once_with(
        "get_knowledge_page", {"page_id": "abc", "offset": 50}
    )
    assert detail["url"] == url and detail["title"] == "标题"
    assert detail["truncated"] and len(detail["content"]) == 8000
    assert TOKEN not in str(detail)


async def test_fail_closed_on_unknown_schema_or_service_error(service, session):
    current, _ = session
    current.list_tools.return_value.tools[2].inputSchema["required"].append("file")
    failed = await opencpai.lookup_knowledge(service, user_id=9, query="准则")
    assert failed["error"] == "schema_mismatch"
    current.call_tool.assert_not_called()
    current.call_tool.side_effect = RuntimeError(TOKEN)
    result = await opencpai.lookup_knowledge(service, user_id=9, page_id="abc")
    assert result == {"ok": False, "error": "service_unavailable"}


async def test_ambiguous_wrong_or_excessive_grants_do_not_call_mcp(service, session):
    _, transport = session
    service.private_connections.return_value.append(SimpleNamespace(instance_id="other"))
    result = await opencpai.lookup_knowledge(service, user_id=9, query="准则")
    assert result["error"] == "multiple_connections"
    result = await opencpai.lookup_knowledge(
        service, user_id=9, query="准则", instance_id="missing"
    )
    assert result["error"] == "not_connected"
    service.ensure_fresh_credentials.return_value["scope"] = "audit:read audit:write"
    result = await opencpai.lookup_knowledge(service, user_id=9, query="准则", instance_id="mine")
    assert result["error"] == "reauthorize"
    transport.assert_not_called()


@pytest.mark.parametrize(
    "inputs",
    [
        {"query": "a", "page_id": "1"},
        {"query": "file://a"},
        {"query": "a\nb"},
        {"page_id": "../../file"},
        {"page_id": "abc", "offset": -1},
        {"query": "a", "offset": 1},
        {"query": "甲乙有限责任公司 销售收入"},
        {"query": "某某股份有限公司"},
        {"query": "身 份 证"},
        {"query": "营业收入 138 1111-2222"},
        {"query": "９１３２０５０１ＡＢＣＤＥＦＧＨＪＫ"},
        {"page_id": "91320501ABCDEFGHJK"},
        {"page_id": "document-138-1111-2222"},
        {"page_id": "甲公司"},
    ],
)
async def test_invalid_input_before_authorization(service, inputs):
    result = await opencpai.lookup_knowledge(service, user_id=9, **inputs)
    assert result["error"] == "invalid_input"
    service.ensure_fresh_credentials.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        {"page_id": "other", "content": "错误文档"},
        {"result": {"page_id": "other", "content": "错误文档"}},
        {"data": {"page_id": "other", "content": "错误文档"}},
        {"page_id": "abc", "title": "只有标题"},
        {"page_id": "abc", "text": TOKEN},
    ],
)
async def test_never_cite_mismatched_missing_or_sensitive_page(service, session, payload):
    current, _ = session
    current.call_tool.return_value = CallToolResult(content=[], structuredContent=payload)
    result = await opencpai.lookup_knowledge(service, user_id=9, page_id="abc")
    assert not result["ok"] and "content" not in result
