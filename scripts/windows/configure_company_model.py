"""Operator-only Aliyun model provisioning with hidden credential entry."""

from __future__ import annotations

import asyncio
import getpass
import json
import os
import sys
import tempfile
from pathlib import Path

from octop.infra.agents.providers.presets import load_provider_presets
from octop.infra.agents.providers.probe import (
    fetch_openai_compatible_models,
    make_probe_provider_row,
    probe_provider_row,
)


async def configure() -> None:
    if not sys.stdin.isatty():
        raise SystemExit("请在本机 PowerShell 或命令提示符中交互式运行，不要通过管道输入密钥。")
    print("配置阿里云百炼公司模型（普通按量付费 API，不使用个人 Token Plan 共享密钥）。")
    region = input("地域：1 北京 / 2 新加坡 [1]：").strip() or "1"
    if region not in {"1", "2"}:
        raise SystemExit("地域无效，未保存配置。")
    workspace = input("业务空间 ID（可选，回车使用仍受支持的原域名）：").strip()
    if workspace and not all(char.isalnum() or char == "-" for char in workspace):
        raise SystemExit("业务空间 ID 格式无效，未保存配置。")
    if workspace:
        domain = (
            f"{workspace}.{'cn-beijing' if region == '1' else 'ap-southeast-1'}.maas.aliyuncs.com"
        )
    else:
        domain = "dashscope.aliyuncs.com" if region == "1" else "dashscope-intl.aliyuncs.com"
    base_url = f"https://{domain}/compatible-mode/v1"
    api_key = getpass.getpass("API Key（输入隐藏，不会写入聊天或命令参数）：").strip()
    if not api_key:
        raise SystemExit("未输入密钥，未保存配置。")
    print("正在读取该地域返回的模型清单…")
    result = await fetch_openai_compatible_models(base_url=base_url, api_key=api_key, locale="zh")
    if not result.get("ok"):
        raise SystemExit("读取失败。请检查 API Key、地域和网络；未保存配置。")
    available = {model["id"] for model in result["models"]}
    preset = next(item for item in load_provider_presets() if item["id"] == "dashscope")
    choices = [model for model in preset["models"] if model["id"] in available]
    if not choices:
        raise SystemExit("该地域返回的模型未匹配常用清单。请检查地域或在应用中自行配置；未保存。")
    for index, model in enumerate(choices, 1):
        print(f"{index}. {model['name']} ({model['id']})")
    raw = input("选择向用户开放的模型序号（逗号分隔，回车选择以上全部）：").strip()
    try:
        indices = (
            sorted({int(value.strip()) - 1 for value in raw.split(",")})
            if raw
            else list(range(len(choices)))
        )
        if any(index < 0 or index >= len(choices) for index in indices):
            raise ValueError
    except ValueError:
        raise SystemExit("序号无效，未保存配置。") from None
    enabled = []
    for index in indices:
        model = choices[index]
        print(f"验证 {model['name']}（发送一条最小测试请求）…")
        row = make_probe_provider_row(
            name="company", kind="openai", api_key=api_key, base_url=base_url, model_id=model["id"]
        )
        probe = await probe_provider_row(row, locale="zh")
        if probe.get("ok"):
            enabled.append({key: model[key] for key in ("id", "name", "input") if key in model})
            print("可用。")
        else:
            print("当前不可用，未加入。可在百炼控制台检查模型开通状态及配额。")
    if not enabled:
        raise SystemExit("没有模型通过验证，原有配置保持不变。")
    destination = Path(os.environ["OCTOP_COMPANY_MODEL_FILE"])
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "name": "凯旋创智 · 阿里云百炼",
        "type": "openai",
        "base_url": base_url,
        "api_key": api_key,
        "models": enabled,
        "default_model": None,
    }
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=destination.parent, suffix=".tmp", delete=False
        ) as handle:
            temporary = Path(handle.name)
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    print(f"已启用 {len(enabled)} 个公司模型。返回模型页重试即可；用户无需填写 Key。")
    print("密钥仅保存在此开发实例的后端私有配置中。不要将此文件放入安装包或 Git。")
    print("已有账号的实例请重启开发服务，模型将加入现有列表；当前选用的模型不会被改动。")


if __name__ == "__main__":
    asyncio.run(configure())
