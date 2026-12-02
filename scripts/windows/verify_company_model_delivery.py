"""Interactive, operator-only live acceptance probe. Credentials stay in memory.

Run with the development Python. Does not read existing model configuration,
write secrets, change Aliyun resources, or touch application/customer data.
"""

from __future__ import annotations

import asyncio
import getpass
import json
import logging
import sys
import time
import warnings
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import httpx  # noqa: E402

from octop.infra.company_accounts.model_tokens import (  # noqa: E402
    TokenIssueError,
    issue_temporary_credential,
    workspace_origin,
)

MODELS = ("qwen3.8-flash", "qwen3.7-plus")


def safe_identifier(value: object) -> str | None:
    if not isinstance(value, str) or not value or len(value) > 160:
        return None
    if not all(char.isascii() and (char.isalnum() or char in "-_.") for char in value):
        return None
    if value.startswith(("sk-", "st-")):
        return None
    return value


def usage_summary(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        return {}
    return {
        key: value[key]
        for key in ("prompt_tokens", "completion_tokens", "total_tokens")
        if type(value.get(key)) is int and value[key] >= 0
    }


async def request_sample(
    client: httpx.AsyncClient,
    origin: str,
    token: str,
    model: str,
    messages: list[dict[str, Any]],
    *,
    stream: bool = False,
    tools: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": stream,
        "max_tokens": 4096,
        "enable_thinking": True,
    }
    if stream:
        body["stream_options"] = {"include_usage": True}
    if tools:
        body["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": "echo_probe",
                    "description": "Echo the synthetic probe value.",
                    "parameters": {
                        "type": "object",
                        "properties": {"value": {"type": "integer"}},
                        "required": ["value"],
                        "additionalProperties": False,
                    },
                },
            }
        ]
    started = time.monotonic()
    record: dict[str, Any] = {"model": model, "stream": stream, "tools": tools}
    message: dict[str, Any] = {"role": "assistant", "content": ""}
    async with client.stream(
        "POST",
        f"{origin}/compatible-mode/v1/chat/completions",
        headers={"Authorization": f"Bearer {token}"},
        json=body,
        follow_redirects=False,
    ) as response:
        record["http_status"] = response.status_code
        record["request_id"] = safe_identifier(response.headers.get("x-request-id"))
        if response.status_code != 200:
            record["ok"] = False
            return record, message
        if not stream:
            payload = json.loads(await response.aread())
            record["response_id"] = safe_identifier(payload.get("id"))
            record["usage"] = usage_summary(payload.get("usage"))
            message = payload["choices"][0]["message"]
            record["ok"] = bool(message.get("content"))
        else:
            calls: dict[int, dict[str, Any]] = {}
            done = False
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if raw == "[DONE]":
                    done = True
                    break
                payload = json.loads(raw)
                record["response_id"] = safe_identifier(payload.get("id"))
                if payload.get("usage"):
                    record["usage"] = usage_summary(payload["usage"])
                for choice in payload.get("choices", []):
                    delta = choice.get("delta", {})
                    message["content"] += delta.get("content") or ""
                    if delta.get("reasoning_content"):
                        message["reasoning_content"] = (
                            message.get("reasoning_content", "") + delta["reasoning_content"]
                        )
                    for part in delta.get("tool_calls") or []:
                        call = calls.setdefault(
                            part["index"],
                            {
                                "id": "",
                                "type": "function",
                                "function": {"name": "", "arguments": ""},
                            },
                        )
                        if part.get("id"):
                            call["id"] = part["id"]
                        for field in ("name", "arguments"):
                            call["function"][field] += part.get("function", {}).get(field) or ""
            if calls:
                message["tool_calls"] = [calls[index] for index in sorted(calls)]
            record["ok"] = done and bool(message["content"] or calls)
            record["stream_complete"] = done
        record["elapsed_seconds"] = round(time.monotonic() - started, 3)
    return record, message


async def verify(
    workspace: str,
    mother_key: str,
    mother_id: str,
    *,
    report: dict[str, Any] | None = None,
    expiry_only: bool = False,
) -> dict[str, Any]:
    origin = workspace_origin(workspace)
    if report is None:
        report = {}
    report.update(
        {
            "started_at": int(time.time()),
            "workspace": workspace,
            "mother_key_id": mother_id,
            "real_calls": [],
            "cloud_attribution": "pending_operator_check",
            "production_ready": False,
            "api_probe_passed": False,
            "usage_present": False,
        }
    )
    async with httpx.AsyncClient(timeout=180, trust_env=False, follow_redirects=False) as client:
        report["scope"] = "expiry_only" if expiry_only else "full"
        report["credentials"] = []
        for model in () if expiry_only else MODELS:
            report["stage"] = f"{model}:credential"
            print(f"正在验证 {model}：普通响应、流式工具调用及回传。", flush=True)
            credential = await issue_temporary_credential(
                client,
                workspace=workspace,
                mother_key=mother_key,
                entitlement_expires_at=time.time() + 900,
                ttl_seconds=600,
            )
            report["credentials"].append(
                {
                    "case": model,
                    "requested_ttl_seconds": 600,
                    "returned_expires_at": credential.expires_at,
                    "remaining_seconds": round(credential.expires_at - time.time(), 3),
                }
            )
            record, _ = await request_sample(
                client,
                origin,
                credential.token,
                model,
                [{"role": "user", "content": "Reply with OK only. This is a connectivity test."}],
            )
            record["case"] = "normal"
            report["real_calls"].append(record)
            print(
                f"普通响应：{'通过' if record['ok'] else '未通过'}（HTTP {record['http_status']}）。",
                flush=True,
            )
            if not record["ok"]:
                continue
            messages: list[dict[str, Any]] = [
                {
                    "role": "user",
                    "content": "Call echo_probe exactly once with value 7. After its result, reply with OK only.",
                }
            ]
            record, message = await request_sample(
                client,
                origin,
                credential.token,
                model,
                messages,
                stream=True,
                tools=True,
            )
            calls = message.get("tool_calls", [])
            valid = len(calls) == 1 and calls[0]["function"]["name"] == "echo_probe"
            if valid:
                try:
                    valid = json.loads(calls[0]["function"]["arguments"]) == {"value": 7}
                except ValueError:
                    valid = False
            record["ok"] = record["ok"] and valid
            record["case"] = "stream_tool_call"
            report["real_calls"].append(record)
            if not record["ok"]:
                continue
            messages.extend(
                [
                    message,
                    {"role": "tool", "tool_call_id": calls[0]["id"], "content": '{"value":7}'},
                ]
            )
            record, _ = await request_sample(
                client,
                origin,
                credential.token,
                model,
                messages,
                stream=True,
            )
            record["case"] = "tool_result"
            report["real_calls"].append(record)
        # Check one short-lived token both before and after expiration. A 403 alone
        # does not prove expiry (it may mean lack of model permission).
        print("验证短期凭证过期；明确请求 60 秒，按返回到期时间等待约一分钟。", flush=True)
        report["stage"] = "expiry_credential"
        short = await issue_temporary_credential(
            client,
            workspace=workspace,
            mother_key=mother_key,
            entitlement_expires_at=time.time() + 120,
            ttl_seconds=60,
        )
        report["credentials"].append(
            {
                "case": "expiry",
                "requested_ttl_seconds": 60,
                "returned_expires_at": short.expires_at,
                "remaining_seconds": round(short.expires_at - time.time(), 3),
            }
        )
        messages = [{"role": "user", "content": "Reply OK only."}]
        before, _ = await request_sample(client, origin, short.token, MODELS[0], messages)
        before["case"] = "expiry_before"
        report["real_calls"].append(before)
        await asyncio.sleep(max(0, short.expires_at - time.time() + 2))
        after, _ = await request_sample(client, origin, short.token, MODELS[0], messages)
        after["case"] = "expiry_after"
        after["ok"] = before["ok"] and after["http_status"] == 401
        report["real_calls"].append(after)
    records = report["real_calls"]
    report["stage"] = "completed"
    report["api_probe_passed"] = len(records) == (2 if expiry_only else 8) and all(
        row["ok"] for row in records
    )
    report["usage_present"] = all(
        "total_tokens" in row.get("usage", {}) for row in records if row["http_status"] == 200
    )
    return report


def _run() -> int:
    if not sys.stdin.isatty():
        print("请在本机终端交互式运行；不接受管道或命令参数中的密钥。")
        return 2
    expiry_only = "--expiry-only" in sys.argv[1:]
    if expiry_only:
        print("普通百炼北京：仅补测凭证过期，最多 2 次小型请求，会产生少量按量费用。")
    else:
        print("普通百炼北京 API 验证。将发送最多 8 次小型测试请求，会产生少量按量费用。")
    print("密钥仅在本进程内存使用；不读取或更改现有程序配置。")
    report: dict[str, Any] = {
        "api_probe_passed": False,
        "usage_present": False,
        "production_ready": False,
        "real_calls": [],
    }
    try:
        workspace = input("业务空间 ID：").strip()
        mother_id = input("API Key ID（用于去阿里云核对用量，不是 sk- 密钥）：").strip()
        if not safe_identifier(mother_id):
            print("Key ID 无效，未发送请求。")
            return 2
        workspace_origin(workspace)
        mother_key = getpass.getpass("普通百炼 API Key（隐藏输入）：").strip()
        asyncio.run(
            verify(workspace, mother_key, mother_id, report=report, expiry_only=expiry_only)
        )
    except TokenIssueError as exc:
        print(f"短期凭证验证未完成：{exc}。未保存密钥或改动配置。")
        report["error"] = {"type": "TokenIssueError", "reason": str(exc), "timing": exc.timing}
        report["api_probe_passed"] = False
        if exc.timing:
            print("脱敏时间诊断：" + json.dumps(exc.timing, ensure_ascii=False))
    except (Exception, KeyboardInterrupt) as exc:
        # Upstream exceptions may contain requests/headers. Never print their text.
        print(f"验证未完成（{type(exc).__name__}）；未改动程序配置，未保存密钥。")
        report["error"] = {"type": type(exc).__name__}
        report["api_probe_passed"] = False
    destination = ROOT / ".dev-state/company-model-delivery"
    destination.mkdir(parents=True, exist_ok=True)
    report_path = destination / f"probe-{time.time_ns()}.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成脱敏报告：{report_path}")
    print("已保留完成的测试记录；真实调用的用量归属仍需在阿里云核对。")
    print("此报告不代表完整应用、停用恢复、并发或客户安装验收通过。")
    return 0 if report["api_probe_passed"] and report["usage_present"] else 1


def main() -> int:
    previous_disable = logging.root.manager.disable
    try:
        logging.disable(logging.CRITICAL)
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            return _run()
    finally:
        logging.disable(previous_disable)


if __name__ == "__main__":
    raise SystemExit(main())
