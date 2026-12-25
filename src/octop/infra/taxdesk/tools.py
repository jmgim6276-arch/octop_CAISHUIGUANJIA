"""Private Tax Advisor tools. Never enumerate customers or send source files to the model."""

from __future__ import annotations

import re
from io import BytesIO
from pathlib import Path
from typing import Annotated, Any, Literal

from langchain.agents.middleware import HumanInTheLoopMiddleware
from langchain.agents.middleware.human_in_the_loop import InterruptOnConfig
from langchain.tools import InjectedState
from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool
from octop_harness.backends.workspace import BackendWorkspace
from pydantic import StrictBool

from octop.infra.agents.security.hitl_session import parse_hitl_session_policy
from octop.infra.agents.workspace.file_policy import WorkspaceFilePolicy
from octop.infra.customers.service import CustomerArchive
from octop.infra.db.services import SharedServices
from octop.infra.errors import OctopError
from octop.infra.taxdesk import runtime
from octop.infra.taxdesk.advisor import (
    MAX_FILE,
    Analysis,
    Calculation,
    advisor_reports,
    check_customer,
)
from octop.infra.taxdesk.annual import reports

EXPERT_IDS = frozenset(
    {
        "kxcz-tax-calculation",
        "kxcz-tax-consultant",
        "kxcz-tax-risk",
        "kxcz-tax-planning",
        "kxcz-financial-analysis",
        "kxcz-solo-company",
        "kxcz-accounting-standards",
        "kxcz-contract-tax-review",
        "kxcz-tax-consulting-proposal",
    }
)


def calculation_tools() -> list[StructuredTool]:
    def tax_advisor_scenarios(scenario_id: str = "") -> dict[str, Any]:
        """查询税参谋场景。留空列目录，填 scenario_id 查字段、单位、表格和可选项。"""
        try:
            entries = runtime.invoke("calculator", {"op": "catalog"})["scenarios"]
        except runtime.AdvisorUnavailable:
            return {"error": "本机未安装完整税参谋计算组件。"}
        if scenario_id:
            return next((s for s in entries if s["id"] == scenario_id), {"error": "未找到场景。"})
        return {"scenarios": [{k: s[k] for k in ("id", "title", "category")} for s in entries]}

    def calculate(**kwargs: Any) -> dict[str, Any]:
        try:
            result = Calculation(**kwargs).run()
        except (ValueError, runtime.AdvisorUnavailable):
            return {"error": "请检查用户确认、场景字段、单位及本机组件。"}
        # No record names, HTML or full reports in automatic model context.
        return {
            k: result[k] for k in ("version", "title", "rows", "notes", "conclusion", "batchRows")
        } | {
            "detail": (result["detailText"] or result["reportText"])[:6000]
            if not result["rows"] and not result["recordNames"]
            else ""
        }

    return [
        StructuredTool.from_function(tax_advisor_scenarios),
        StructuredTool.from_function(
            name="tax_advisor_calculate",
            func=calculate,
            args_schema=Calculation,
            description=(
                "按税参谋原版场景计算，不归档。先查 tax_advisor_scenarios，逐项核对参数、元或万元、"
                "日期 YYYYMMDD 和百分比数值，不推测缺失参数。请用户确认后才传 confirmed=true。"
                "不要传人员、股东真实姓名。"
            ),
        ),
    ]


def _input(
    ws: BackendWorkspace, policy: WorkspaceFilePolicy, name: str
) -> tuple[str, BytesIO] | None:
    if not name:
        return None
    if not re.fullmatch(r"税参谋/[\w（）() -]{1,120}\.(?:xlsx?|pdf)", name, re.IGNORECASE):
        raise PermissionError
    path = Path(ws.resolve_path(name))
    if (
        not policy.allowed("read_file", name)
        or path != ws.workspace_dir / name
        or not path.is_file()
        or path.stat().st_nlink != 1
        or path.stat().st_size > MAX_FILE
    ):
        raise PermissionError
    data = ws.download_bytes(name)
    if not data:
        raise ValueError
    return name, BytesIO(data)


def analysis_tool(
    services: SharedServices, agent_id: str, ws: BackendWorkspace, policy: WorkspaceFilePolicy
) -> StructuredTool:
    def tax_advisor_review(
        config: RunnableConfig,
        action: Literal["options", "financial", "invoice", "list", "report"],
        first: str = "",
        second: str = "",
        industry: str = "",
        taxpayerType: str = "",
        enterpriseSize: str = "",
        region: str = "",
        report_id: str = "",
        confirmed: StrictBool = False,
        messages: Annotated[list[Any] | None, InjectedState("messages")] = None,
    ) -> dict[str, Any]:
        """税参谋财税体检、发票分析和报告中心。options 查询参数代码。
        先确认资料、行业、纳税人类型、规模、地区和分享汇总指标的授权，才传 confirmed=true。
        financial 或 invoice 只读当前专家工作区「税参谋/文件名」下指定的报表或进销项文件。
        财报可有第二份，发票 first 进项、second 销项。不要读取或上传原表。只返回汇总，不归档。
        list 只列当前对话已选客户的报告编号，report 按 report_id 读取同一客户的单份摘要。
        """
        if action == "options":
            try:
                return runtime.invoke("analysis", {"op": "options"})
            except runtime.AdvisorUnavailable:
                return {"error": "本机税参谋分析组件未就绪。"}
        cfg = config.get("configurable") or {}
        thread = services.thread_repo.get(str(cfg.get("thread_id") or ""))
        agent = services.agent_repo.get(agent_id)
        turn = next((m for m in reversed(messages or []) if isinstance(m, HumanMessage)), None)
        if (
            not confirmed
            or not agent
            or agent.is_shared
            or not thread
            or not turn
            or thread.agent_id != agent_id
            or thread.user_id != agent.user_id
            or thread.channel_type != "dashboard"
            or str(cfg.get("user", thread.user_id)) != str(thread.user_id)
            or cfg.get("conversation_mode", thread.conversation_mode or "craft") != "craft"
            or parse_hitl_session_policy(thread.hitl_policy).allows("tax_advisor_review")
        ):
            return {"error": "请在本人专家对话的执行模式下逐次确认，关闭自动批准。"}
        cid = str(turn.additional_kwargs.get("customer_id") or "")
        if str(cfg.get("customer_id", cid) or "") != cid:
            return {"error": "客户已变化，请重新选择。"}
        uid = thread.user_id
        archive = CustomerArchive(services)
        try:
            if action == "list" or action == "report":
                if not cid:
                    return {"error": "请先在对话中选择客户。"}
                history = advisor_reports(archive, uid, cid)
                for row in reports(archive, uid, cid):
                    history.append(
                        {
                            "id": row["id"],
                            "created_at": row["created_at"],
                            "kind": "annual",
                            "summary": row["result"],
                        }
                    )
                if action == "list":
                    return {
                        "reports": [
                            {k: row[k] for k in ("id", "kind", "created_at")} for row in history
                        ]
                    }
                return next(
                    ({"summary": row["summary"]} for row in history if row["id"] == report_id),
                    {"error": "当前客户没有此报告。"},
                )
            params = Analysis(
                module=action,
                industry=industry,
                taxpayerType=taxpayerType,
                enterpriseSize=enterpriseSize,
                region=region,
                confirmed=confirmed,
            )
            customer = archive.require("customers", uid, cid) if cid else None
            data = params.run(_input(ws, policy, first), _input(ws, policy, second))
            if customer:
                check_customer(customer, data["company"])
            return {"summary": data["summary"]}
        except (OctopError, OSError, ValueError, runtime.AdvisorUnavailable):
            return {"error": "请检查本机组件、读取权限、文件、客户及分析参数。"}

    return StructuredTool.from_function(tax_advisor_review)


def requires_approval(request: Any) -> bool:
    return (request.tool_call.get("args") or {}).get("action") != "options"


class TaxAdvisorApproval(HumanInTheLoopMiddleware):
    """Always ask before using customer data, including during expert onboarding."""

    def __init__(self, *, approve_options: bool = False) -> None:
        review: InterruptOnConfig = {"allowed_decisions": ["approve", "reject"]}
        if not approve_options:
            review["when"] = requires_approval
        super().__init__(
            interrupt_on={
                "tax_advisor_calculate": {"allowed_decisions": ["approve", "reject"]},
                "tax_advisor_review": review,
            }
        )
