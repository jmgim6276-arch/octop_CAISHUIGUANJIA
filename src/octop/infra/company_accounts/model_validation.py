"""Bounded synthetic streaming/tool round-trip checks; never executes customer tools."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx


async def _stream(
    client: httpx.AsyncClient, url: str, token: str, body: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    message: dict[str, Any] = {"role": "assistant", "content": ""}
    calls: dict[int, dict[str, Any]] = {}
    finish = ""
    done = False
    size = 0
    async with (
        asyncio.timeout(120),
        client.stream(
            "POST",
            url,
            headers={"Authorization": "Bearer " + token},
            json={**body, "stream": True, "stream_options": {"include_usage": True}},
            timeout=120,
            follow_redirects=False,
        ) as response,
    ):
        if response.status_code != 200 or "text/event-stream" not in response.headers.get(
            "content-type", ""
        ):
            raise ValueError("stream unavailable")
        async for line in response.aiter_lines():
            size += len(line)
            if size > 2_000_000:
                raise ValueError("stream exceeds validation limit")
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                done = True
                break
            payload = json.loads(data)
            if payload.get("error"):
                raise ValueError("stream rejected")
            for choice in payload.get("choices", []):
                if choice.get("index", 0) != 0:
                    raise ValueError("unexpected choice")
                finish = choice.get("finish_reason") or finish
                delta = choice.get("delta", {})
                for field in ("content", "reasoning_content"):
                    if delta.get(field):
                        message[field] = message.get(field, "") + delta[field]
                for part in delta.get("tool_calls") or []:
                    index = part["index"]
                    if not isinstance(index, int) or isinstance(index, bool) or index != 0:
                        raise ValueError("unexpected tool index")
                    call = calls.setdefault(
                        index,
                        {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                    )
                    if part.get("id"):
                        call["id"] = part["id"]
                    for field in ("name", "arguments"):
                        call["function"][field] += part.get("function", {}).get(field) or ""
    if not done:
        raise ValueError("incomplete stream")
    if calls:
        message["tool_calls"] = [calls[i] for i in sorted(calls)]
    return message, finish


async def validate_tool_roundtrip(
    client: httpx.AsyncClient, *, url: str, token: str, model: str
) -> None:
    tool = {
        "type": "function",
        "function": {
            "name": "echo_probe",
            "description": "Echo the synthetic value.",
            "parameters": {
                "type": "object",
                "properties": {"value": {"type": "integer"}},
                "required": ["value"],
                "additionalProperties": False,
            },
        },
    }
    messages: list[dict[str, Any]] = [
        {
            "role": "user",
            "content": "Call echo_probe with value 7. After receiving the result reply OK only.",
        }
    ]
    body = {"model": model, "messages": messages, "tools": [tool], "max_tokens": 4096}
    message, finish = await _stream(client, url, token, body)
    calls = message.get("tool_calls") or []
    if finish != "tool_calls" or len(calls) != 1:
        raise ValueError("model did not call validation tool")
    call = calls[0]
    if (
        not isinstance(call.get("id"), str)
        or not call["id"]
        or call["function"]["name"] != "echo_probe"
        or json.loads(call["function"]["arguments"]) != {"value": 7}
    ):
        raise ValueError("invalid validation tool call")
    messages.extend([message, {"role": "tool", "tool_call_id": call["id"], "content": "7"}])
    result, finish = await _stream(client, url, token, body)
    if finish != "stop" or not result.get("content") or result.get("tool_calls"):
        raise ValueError("model did not consume validation tool result")
