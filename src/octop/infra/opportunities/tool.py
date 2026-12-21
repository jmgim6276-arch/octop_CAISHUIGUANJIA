"""Private opportunity snapshots for the local opportunity expert only."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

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

from . import OpportunityService, template_bytes
from .workbook import MAX_SIZE, PRODUCTS, STAGES, LedgerError

_INBOX = "商机台账"
_PAGE = 20


def needs_approval(request: Any) -> bool:
    """Require a real approval before a write, even with global approvals off."""
    args = request.tool_call.get("args") or {}
    return bool(args.get("action", "list") != "list")


def _template(ws: BackendWorkspace, policy: WorkspaceFilePolicy) -> dict[str, Any]:
    path = f"outputs/商机台账模板-{uuid4().hex[:12]}.xlsx"
    for target in (_INBOX, path):
        if (
            not policy.allowed("write_file", target)
            or Path(ws.resolve_path(target)) != ws.workspace_dir / target
        ):
            raise PermissionError
    if not policy.allowed("read_file", path) or ws.exists(path):
        raise PermissionError
    if not ws.exists(_INBOX):
        ws.mkdir(_INBOX)
    data = template_bytes()
    ws.upload_bytes(path, data)
    if ws.download_bytes(path) != data:
        raise OSError
    return {"artifacts": [path], "directory": _INBOX}


def _source(ws: BackendWorkspace, policy: WorkspaceFilePolicy, path: str) -> bytes:
    # Chat attachments are automatically sent to the customer archive for analysis.
    # Accept only an explicit, direct child of the owner's private ledger folder.
    if not re.fullmatch(r"商机台账/[\w（）() -]{1,100}\.[xX][lL][sS][xX]", path):
        raise LedgerError("请在专家工作区的商机台账目录放入 .xlsx 文件，勿通过对话附件上传。")
    local = Path(ws.resolve_path(path))
    if (
        local != ws.workspace_dir / path
        or not policy.allowed("read_file", path)
        or not local.is_file()
        or local.stat().st_nlink != 1
    ):
        raise PermissionError
    if local.stat().st_size > MAX_SIZE:
        raise LedgerError("请将台账分批，每份不超过 5 MB。")
    data = ws.download_bytes(path)
    if not data:
        raise OSError
    return data


def _summary(snapshot: dict[str, Any], cid: str, offset: int) -> dict[str, Any]:
    # Free-form fields (even issue text and custom product names) can identify clients.
    items = snapshot["items"]
    page = []
    for item in items[offset : offset + _PAGE]:
        row = {key: item[key] for key in ("id", "kind", "status", "score", "next_date")}
        if item["title"] in PRODUCTS.values():
            row["title"] = item["title"]
        page.append(row)
    return {
        "scope": "customer" if cid else "batch",
        "scanned": snapshot["scanned"],
        "total": len(items),
        "counts": dict(Counter(item["kind"] for item in items)),
        "has_issues": bool(snapshot["issues"]),
        "items": page,
        "next_offset": offset + _PAGE if offset + _PAGE < len(items) else None,
    }


def opportunity_tool(
    services: SharedServices, agent_id: str, ws: BackendWorkspace, policy: WorkspaceFilePolicy
) -> StructuredTool:
    def manage_opportunities(
        config: RunnableConfig,
        action: Literal["template", "list", "scan", "follow"] = "list",
        confirmed: StrictBool = False,
        source_path: str = "",
        authorized: StrictBool = False,
        item_id: str = "",
        status: str = "",
        next_date: str | None = None,
        offset: int = 0,
        messages: Annotated[list[Any] | None, InjectedState("messages")] = None,
    ) -> dict[str, Any]:
        """查看、导入和跟进当前客户或本人批量商机。默认 list，每页 20 项。
        template 在工作区生成空白模板。scan 仅接受商机台账/台账.xlsx 等相对路径，勿发聊天附件。
        先说明复扫将替换当前范围的清单，仅保留仍匹配的有效跟进。本次另获授权才传 authorized=true。
        follow 按 item_id 更新 status，暂停需未来的 next_date。专业复核须线下更新原表后复扫。
        除 list 外，须经用户确认才传 confirmed=true。不要用其他工具读取或发送原表。
        """
        cfg = config.get("configurable") or {}
        thread = services.thread_repo.get(str(cfg.get("thread_id") or ""))
        agent = services.agent_repo.get(agent_id)
        # On HITL resume only the thread ID survives in config. The gateway also
        # stamps the selected customer on the human message before checkpointing.
        turn = next((m for m in reversed(messages or []) if isinstance(m, HumanMessage)), None)
        if (
            not thread
            or not agent
            or agent.is_shared
            or agent.user_id != thread.user_id
            or thread.agent_id != agent_id
            or thread.channel_type != "dashboard"
            or not turn
            or str(cfg.get("user", thread.user_id)) != str(thread.user_id)
        ):
            return {"error": "请在本人的商机管理专家对话中操作。"}
        uid = thread.user_id
        cid = str(turn.additional_kwargs.get("customer_id") or "")
        if str(cfg.get("customer_id", cid) or "") != cid:
            return {"error": "客户范围已变化，请重新选择后再试。"}
        if action != "list" and (
            not confirmed
            or cfg.get("conversation_mode", thread.conversation_mode or "craft") != "craft"
        ):
            return {
                "error": "请在执行模式下确认操作。复扫将替换当前范围清单，仅保留仍匹配的有效跟进。"
            }
        # The gateway can auto-resume an approval if a user set a sticky bypass.
        if action != "list" and parse_hitl_session_policy(thread.hitl_policy).allows(
            "manage_opportunities"
        ):
            return {"error": "商机写入需要逐次审批，请关闭本会话的自动批准后重试。"}
        service = OpportunityService(services.paths.customers_dir.parent, uid)
        try:
            name = CustomerArchive(services).require("customers", uid, cid)["name"] if cid else ""
            if action == "template":
                return _template(ws, policy)
            if action == "scan":
                snapshot = service.scan(
                    _source(ws, policy, source_path),
                    authorized=authorized,
                    customer_id=cid,
                    customer_name=name,
                )
            else:
                snapshot = service.list_items(cid)
            if action == "follow":
                item = next((r for r in snapshot["items"] if r["id"] == item_id), None)
                if not item:
                    return {"error": "当前范围没有该事项，请刷新清单。"}
                if item["kind"] == "review" or status not in STAGES:
                    return {"error": "请核对跟进状态。专业复核须由负责人在原表确认并授权复扫。"}
                updated = service.follow(
                    item_id,
                    status,
                    item["note"],
                    item["next_date"] if next_date is None else next_date,
                    customer_id=cid,
                )
                changed = next(r for r in updated["items"] if r["id"] == item_id)
                return {
                    "id": item_id,
                    "status": changed["status"],
                    "next_date": changed["next_date"],
                }
            return _summary(snapshot, cid, max(0, offset))
        except LedgerError as exc:
            return {"error": str(exc)}
        except OctopError:
            return {"error": "请重新选择本人有权访问的客户。"}
        except (OSError, ValueError, KeyError, RuntimeError):
            return {"error": "无法完成本机操作，请检查工作区文件、访问权限及事项是否有效。"}

    return StructuredTool.from_function(func=manage_opportunities)
