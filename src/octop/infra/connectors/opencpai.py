"""Read-only OpenCPAi knowledge queries. No remote tool registration or file transport."""

from __future__ import annotations

import asyncio
import json
import re
import time
import unicodedata
from typing import TYPE_CHECKING, Any

import httpx
from cryptography.fernet import InvalidToken
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult

if TYPE_CHECKING:
    from octop.infra.connectors.service import ConnectorService

_KIND = "opencpai"
_URL = "https://api.opencpai.com/mcp"
_SEARCH = "search_knowledge"
_PAGE = "get_knowledge_page"
_TEXT_LIMIT = 8000
_PRIVATE = re.compile(
    r"客户|身份证|手机号|税号|信用代码|纳税人识别号|银行账号|银行卡|联系方式"
    r"|(?<!上市)公司(?!法|债)|合伙企业|个体工商户名称"
    r"|\d{7,}|[0-9A-Z]{2}\d{6}[0-9A-Z]{10}"
    r"|(?:access|refresh)token|apikey|bearer|secretkey",
    re.IGNORECASE,
)
_PAGE_URL = re.compile(r"https://www\.opencpai\.com/knowledge/(?:pages/)?[\w.-]+\.html")


def _arguments(
    schema: dict[str, Any], *, query: str, page_id: str, offset: int
) -> dict[str, Any] | None:
    """Map only known fields declared by the live tool. Fail closed on schema changes."""
    props = schema.get("properties")
    if not isinstance(props, dict):
        return None
    keys = ("query", "keyword", "keywords", "q") if query else ("page_id", "doc_id", "id", "slug")
    name = next((key for key in keys if key in props), None)
    if not name:
        return None
    field_type = props[name].get("type")
    args: dict[str, Any] = {name: query or page_id}
    if field_type == "integer" and page_id.isdecimal():
        args[name] = int(page_id)
    elif field_type not in (None, "string"):
        return None
    if page_id:
        position = next(
            (k for k in ("offset", "start", "start_char", "char_offset") if k in props), None
        )
        if position:
            args[position] = offset
        elif offset:
            return None
    if not set(schema.get("required", ())).issubset(args):
        return None
    return args


async def _request(token: str, *, query: str, page_id: str, offset: int) -> CallToolResult | None:
    # Discovery is used only to resolve the wire parameters of one whitelisted tool.
    # Descriptions, other tools, and server instructions never enter the agent context.
    selected = _SEARCH if query else _PAGE
    async with (
        asyncio.timeout(30),
        httpx.AsyncClient(
            headers={"Authorization": f"Bearer {token}"},
            timeout=20.0,
            follow_redirects=False,
            trust_env=False,
        ) as client,
        streamable_http_client(_URL, http_client=client) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        cursor = None
        for _ in range(5):
            page = await session.list_tools(cursor=cursor)
            for tool in page.tools:
                if tool.name != selected:
                    continue
                args = _arguments(
                    tool.inputSchema,
                    query=query,
                    page_id=page_id,
                    offset=offset,
                )
                if args is None:
                    return None
                return await session.call_tool(selected, args)
            if not page.nextCursor:
                break
            cursor = page.nextCursor
    return None


def _result(result: CallToolResult, page_id: str) -> dict[str, Any]:
    if result.isError:
        return {"ok": False, "error": "service_unavailable"}
    data: Any = result.structuredContent
    if not data:
        text = "\n".join(part.text for part in result.content if part.type == "text").strip()
        try:
            data = json.loads(text)
        except ValueError:
            data = text
    for wrapper in ("result", "data", None):
        if not isinstance(data, dict):
            break
        if data.get("error") or data.get("ok") is False or data.get("success") is False:
            return {"ok": False, "error": "service_unavailable"}
        if page_id and "page_id" in data and str(data["page_id"]) != page_id:
            return {"ok": False, "error": "schema_mismatch"}
        if wrapper and isinstance(data.get(wrapper), (dict, list, str)):
            data = data[wrapper]
    record = data if isinstance(data, dict) else {}
    if not data:
        return {"ok": False, "error": "service_unavailable"}
    title = record.get("title")
    url = record.get("url") or record.get("source_url") or record.get("link")
    body = record.get("content") or record.get("text") or record.get("markdown") or data
    if page_id and (not isinstance(body, str) or not body.strip()):
        return {"ok": False, "error": "schema_mismatch"}
    content = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
    return {
        "ok": True,
        "tool": _PAGE if page_id else _SEARCH,
        "page_id": page_id,
        "title": title.strip()[:200] if isinstance(title, str) else "",
        "url": url if isinstance(url, str) and _PAGE_URL.fullmatch(url) else "",
        "content": content[:_TEXT_LIMIT],
        "truncated": len(content) > _TEXT_LIMIT
        or bool(record.get("has_more") or record.get("truncated")),
    }


async def lookup_knowledge(
    service: ConnectorService,
    *,
    user_id: int,
    query: str = "",
    page_id: str = "",
    offset: int = 0,
    instance_id: str = "",
) -> dict[str, Any]:
    """Search or read a single segment using the current user's private authorization."""
    query, page_id = query.strip(), page_id.strip()
    if (
        bool(query) == bool(page_id)
        or type(offset) is not int
        or not 0 <= offset <= 1_000_000
        or (
            query
            and (offset or not re.fullmatch(r"[\w .·《》【】〔〕（）()、，,：:—-]{1,128}", query))
        )
        or (page_id and not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,199}", page_id))
        or _PRIVATE.search(re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", query or page_id)))
    ):
        return {"ok": False, "error": "invalid_input"}
    rows = service.private_connections(user_id, _KIND)
    if instance_id:
        rows = [row for row in rows if row.instance_id == instance_id]
    if not rows:
        return {"ok": False, "error": "not_connected"}
    if len(rows) != 1:
        return {"ok": False, "error": "multiple_connections"}
    try:
        grant = await service.ensure_fresh_credentials(rows[0].instance_id, _KIND)
        token = grant.get("access_token")
        expires = grant.get("expires_at")
        if (
            not isinstance(token, str)
            or not token.strip()
            or grant.get("scope") != "audit:read"
            or not grant.get("oauth_client_id")
            or (expires and int(expires) <= time.time())
        ):
            return {"ok": False, "error": "reauthorize"}
    except (InvalidToken, ValueError, TypeError):
        return {"ok": False, "error": "reauthorize"}
    try:
        response = await _request(token, query=query, page_id=page_id, offset=offset)
        if response is None:
            return {"ok": False, "error": "schema_mismatch"}
        result = _result(response, page_id)
        if token in str(result):
            return {"ok": False, "error": "service_unavailable"}
        return result
    except Exception:
        # SDK exceptions can include untrusted service messages or credential-bearing data.
        return {"ok": False, "error": "service_unavailable"}
