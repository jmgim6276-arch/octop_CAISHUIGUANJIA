"""Opt-in fixed VAT workflow using the installed, hash-verified company engine."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from deepagents.middleware.filesystem import FilesystemPermission
from langchain_core.tools import StructuredTool
from langgraph.config import get_config
from octop_harness.backends.workspace import BackendWorkspace
from pydantic import BaseModel, ConfigDict, Field, field_validator

from octop.infra.agents.workspace.file_policy import WorkspaceFilePolicy

TOOL_NAME = "run_tax_calculation"
_REPORT_NAME = "增值税销项税额测算报告.md"
RESOURCE_DIR = "tools/wuwen/税费计算-wuwen/scripts"
APPROVED_RESOURCES = {
    "tax_calc.py": "63a0188b371cf8044d3f6f1f46c8d96bf4dd13abb0653defbf92fb72f34096a8",
    "rates.json": "f3fd9e1faab36e6a693daf79dff87f7f8a854978afe9fdf204970ebb2d933765",
}


class TaxCalculationInput(BaseModel):
    """Missing values are returned together; no taxpayer facts are defaulted."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    amount: Decimal | None = Field(default=None, ge=0, max_digits=20, decimal_places=2)
    taxpayer_type: str | None = Field(default=None, max_length=40)
    calculation_method: str | None = Field(default=None, max_length=40)
    period_date: date | None = None
    tax_included: bool | None = None
    category: Literal["goods", "services"] | None = None
    rate: Decimal | None = Field(default=None, ge=0, le=1, decimal_places=6)
    standard_domestic_scope: bool | None = Field(
        default=None,
        description="User confirmed an ordinary domestic sale without exemption, relief, differential taxation or another special scheme; do not infer this from silence.",
    )

    @field_validator("taxpayer_type", mode="before")
    @classmethod
    def normalize_general_taxpayer(cls, value: Any) -> Any:
        return "general" if value == "一般纳税人" else value

    @field_validator("calculation_method", mode="before")
    @classmethod
    def normalize_general_method(cls, value: Any) -> Any:
        return "general" if value in ("一般计税", "一般计税方法") else value

    @field_validator("amount", "rate", mode="before")
    @classmethod
    def reject_boolean_numbers(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("boolean is not a numeric amount")
        return value


def tax_workflow_enabled(config: dict[str, Any]) -> bool:
    section = config.get("tax_calculation_workflow")
    return isinstance(section, dict) and section.get("enabled") is True


def _calculate(resources: dict[str, bytes], payload: dict[str, Any]) -> dict[str, Any]:
    # Only these exact reviewed bytes may run. Never execute a user-provided path or command.
    with tempfile.TemporaryDirectory(prefix="kxcz-tax-") as folder:
        directory = Path(folder)
        for name, data in resources.items():
            (directory / name).write_bytes(data)
        env = {
            key: os.environ[key]
            for key in ("SystemRoot", "WINDIR", "PATH", "TEMP", "TMP")
            if key in os.environ
        }
        completed = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", str(directory / "tax_calc.py"), "vat-output"],
            input=json.dumps(payload),
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=10,
            cwd=directory,
            env=env,
            check=False,
        )
        if completed.returncode not in {0, 1} or len(completed.stdout) > 1_000_000:
            raise ValueError("engine failed")
        result = json.loads(completed.stdout)
        if not isinstance(result, dict):
            raise ValueError("engine returned invalid result")
        return result


def _chinese_report(data: TaxCalculationInput, calculation: dict[str, Any]) -> str:
    """Render the business document independently from the interface locale and engine records."""
    output = calculation["result"]
    net = Decimal(str(output["net_sales"]))
    tax = Decimal(str(output["output_tax"]))
    rate = (Decimal(str(output["rate"])) * 100).normalize()
    category = "货物" if data.category == "goods" else "服务"
    source = "含税" if data.tax_included else "不含税"
    lines = [
        "# 增值税销项税额测算报告",
        "",
        f"所属日期为 {data.period_date}，按一般纳税人境内销售{category}、一般计税方法测算。",
        f"输入金额为{source}金额，税率为 {rate:f}%。",
        "",
        "| 项目 | 金额（元） |",
        "| --- | ---: |",
        f"| 不含税销售额 | {net:,.2f} |",
        f"| 销项税额 | {tax:,.2f} |",
        f"| 价税合计 | {net + tax:,.2f} |",
        "",
        "## 测算依据",
        "",
    ]
    for ref in calculation["basis"]:
        label = f"{ref.get('doc_no', '')}{ref.get('article', '')}" if isinstance(ref, dict) else ""
        if not label or re.search("[a-zA-Z]", label):
            label = "随附规则中的依据需人工核对。"
        lines.append(f"- {label}")
    lines += [
        "",
        "## 校验与提示",
        "",
        "- 已校验计算程序和规则版本，输入税率与随附规则一致。",
        "- 仅按已确认的业务条件测算，未在线核验现行政策的适用性，不能直接作为申报结论。",
    ]
    for warning in calculation.get("warnings") or []:
        if not isinstance(warning, str) or re.search("[a-zA-Z]", warning):
            warning = "另有计算提示需要人工核对，请联系管理员。"
        lines.append(f"- {warning}")
    return "\n".join(lines) + "\n"


class TaxCalculationWorkflow:
    """Validate → read approved resources → calculate → save → reread, without LLM loops."""

    def __init__(
        self,
        workspace: BackendWorkspace,
        *,
        locale: str = "zh",
        permissions: list[FilesystemPermission] | None = None,
    ) -> None:
        self.workspace = workspace
        self.locale = locale
        self.allowed = WorkspaceFilePolicy(workspace, permissions).allowed

    async def run(self, data: TaxCalculationInput) -> dict[str, Any]:
        timing: dict[str, float] = {}
        checkpoint = time.perf_counter()

        def stamp(stage: str) -> None:
            nonlocal checkpoint
            now = time.perf_counter()
            timing[stage] = round((now - checkpoint) * 1000, 3)
            checkpoint = now

        missing = [
            name for name, value in data.model_dump().items() if value is None or value == ""
        ]
        if missing:
            return {"status": "needs_input", "missing_fields": missing, "artifacts": []}
        if (
            data.taxpayer_type != "general"
            or data.calculation_method != "general"
            or data.standard_domestic_scope is not True
        ):
            return {"status": "unsupported_scope", "artifacts": []}
        stamp("validate")
        resources: dict[str, bytes] = {}
        try:
            for name, digest in APPROVED_RESOURCES.items():
                if not self.allowed("read_file", f"{RESOURCE_DIR}/{name}"):
                    return {"status": "permission_denied", "artifacts": []}
                content = await self.workspace.adownload_bytes(f"{RESOURCE_DIR}/{name}")
                if content is None or hashlib.sha256(content).hexdigest() != digest:
                    return {"status": "resource_mismatch", "artifacts": []}
                resources[name] = content
            rates = json.loads(resources["rates.json"])
            expected_rate = Decimal(str(rates["vat"]["general_rates"][data.category]["value"]))
            if data.rate != expected_rate:
                return {"status": "unsupported_scope", "artifacts": []}
            stamp("resources")
            payload = data.model_dump(mode="json")
            calculation = await asyncio.to_thread(_calculate, resources, payload)
            stamp("calculate")
            if calculation.get("ok") is not True:
                return {"status": "invalid_input", "engine": calculation, "artifacts": []}
            output = calculation.get("result")
            if not isinstance(output, dict) or not calculation.get("basis"):
                raise ValueError("missing result or basis")
            if Decimal(str(output.get("rate"))) != data.rate:
                raise ValueError("rate mismatch")
            total = Decimal(str(output["net_sales"])) + Decimal(str(output["output_tax"]))
            if data.tax_included and abs(total - Decimal(str(data.amount))) > Decimal("0.01"):
                raise ValueError("amount mismatch")
            directory = f"outputs/tax-calculation/{uuid4().hex}"
            paths = [
                f"{directory}/{name}"
                for name in ("calculation.json", _REPORT_NAME, "verification.json")
            ]
            if not all(
                self.allowed("write_file", path) and self.allowed("read_file", path)
                for path in paths
            ):
                return {"status": "permission_denied", "artifacts": []}
            record = {
                **calculation,
                "input": payload,
                "verified": True,
                "verification_scope": "calculation_output",
                "legal_basis_verification": "local_resource_only",
                "resource_sha256": dict(APPROVED_RESOURCES),
            }
            report = _chinese_report(data, calculation)
            contents = [json.dumps(record, ensure_ascii=False, indent=2), report]
            await self.workspace.aupload_many(
                [
                    (path, text.encode("utf-8"))
                    for path, text in zip(paths[:2], contents, strict=True)
                ]
            )
            stamp("save")
            for path, saved_text in zip(paths[:2], contents, strict=True):
                if await self.workspace.aread_text(path) != saved_text:
                    raise OSError("saved content verification failed")
            stamp("verify")
            verification = json.dumps(
                {"verified": True, "files": paths[:2], "timing_ms": timing},
                ensure_ascii=False,
                indent=2,
            )
            await self.workspace.awrite_text(paths[2], verification, force=False)
            if await self.workspace.aread_text(paths[2]) != verification:
                raise OSError("receipt verification failed")
            return {
                "type": "tax_calculation_result",
                "status": "completed",
                "calculation": calculation,
                "artifacts": paths,
                "delivery_receipt": {
                    "verified_files": len(paths),
                    "summary": (
                        "All files were reread and matched. Use the requested figures, "
                        "applicable assumptions, warnings and local-only reference caveat. "
                        "Do not repeat the files or long paths unless requested."
                    ),
                },
                "timing_ms": timing,
                "legal_basis_verification": "local_resource_only",
            }
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            return {
                "status": "workflow_error",
                "error_type": type(exc).__name__,
                "artifacts": [],
                "timing_ms": timing,
            }


def build_tax_calculation_tool(
    workspace: BackendWorkspace, *, permissions: list[FilesystemPermission] | None = None
) -> StructuredTool:
    async def run_tax_calculation(**kwargs: Any) -> str:
        config = get_config().get("configurable") or {}
        if config.get("conversation_mode", "craft") != "craft":
            return json.dumps({"status": "write_not_allowed", "artifacts": []})
        result = await TaxCalculationWorkflow(
            workspace, locale=str(config.get("locale") or "zh"), permissions=permissions
        ).run(TaxCalculationInput.model_validate(kwargs))
        if result.get("status") == "completed":
            # All attachment channels consume artifacts. Keep machine records in the workspace.
            verified = result["artifacts"]
            result["artifacts"] = [path for path in verified if Path(path).name == _REPORT_NAME]
            result["delivery_receipt"] = {
                "verified_files": len(verified),
                "summary": (
                    "报告和内部记录均已保存并回读校验，已附中文测算报告。"
                    "仅用中文简述结果、假设、提示和依据的核验范围，不列内部字段、路径或工具名称。"
                ),
            }
        return json.dumps(result, ensure_ascii=False)

    return StructuredTool.from_function(
        coroutine=run_tax_calculation,
        name=TOOL_NAME,
        args_schema=TaxCalculationInput,
        description=(
            "Run the fixed workflow for standard domestic general VAT output tax (goods/services, no relief or special scheme). "
            "Pass only facts established by the user: amount, taxpayer_type='general', calculation_method='general', "
            "period_date, tax_included, category, rate and standard_domestic_scope. "
            "Set standard_domestic_scope=true only when ordinary domestic scope and absence of special schemes are established by the user. "
            "Leave unknown values empty; missing facts are returned together. "
            "One call validates approved resources, calculates with the existing engine, saves three files, verifies them and delivers download attachments. "
            "Use the verified delivery receipt and returned figures, warnings and legal basis; no shell/help/extra file reads needed. "
            "No separate send_file_to_user calls are needed after completion. "
            "Legal references are from local resources; current-policy applicability is not verified by this tool. "
            "For exemptions, special rates or other taxes use the existing full skill instead."
        ),
    )
