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
from pydantic import StrictBool, StrictInt

from octop.infra.agents.security.hitl_session import parse_hitl_session_policy
from octop.infra.agents.workspace.file_policy import WorkspaceFilePolicy
from octop.infra.customers.service import CustomerArchive
from octop.infra.db.services import SharedServices
from octop.infra.errors import OctopError

from . import OpportunityService, template_bytes
from .change_signals import classify_change
from .registry import _code, candidates, connection, lookup, sources
from .workbook import MAX_SIZE, PRODUCTS, STAGES, LedgerError

_INBOX = "商机台账"
_PAGE = 20
_READ_ONLY = {"list", "public_sources"}
_QUERIES = {"public_search", "public_changes", "public_diligence"}
_COLLECTION = {"collect_start", "collect_status", "collect_result"}


def needs_approval(request: Any) -> bool:
    """Require a real approval before a write, even with global approvals off."""
    args = request.tool_call.get("args") or {}
    return bool(args.get("action", "list") not in _READ_ONLY)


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


def _safe_row(item: dict[str, Any]) -> dict[str, Any]:
    row = {key: item[key] for key in ("id", "kind", "status", "score", "next_date")}
    if item["title"] in PRODUCTS.values():
        row["title"] = item["title"]
    if item["kind"] == "verification" and item.get("source", "").startswith("企享云 0068 · "):
        row.update(
            {
                k: item[k]
                for k in (
                    "title",
                    "category",
                    "period",
                    "action",
                    "question",
                    "source",
                    "reason",
                    "suggested_owner",
                )
            }
        )
        return row
    if item["kind"] == "verification" and (signal := classify_change(item["category"])):
        row.update(
            title=signal.title,
            category=signal.category,
            period=item["period"],
            action=signal.check,
            question=signal.question,
            suggested_owner=signal.owner,
            source=item.get("source", "本机工商变更台账"),
        )
    return row


def _summary(snapshot: dict[str, Any], cid: str, offset: int) -> dict[str, Any]:
    # Free-form fields (even issue text and custom product names) can identify clients.
    items = snapshot["items"]
    page = [_safe_row(item) for item in items[offset : offset + _PAGE]]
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
        action: Literal[
            "template",
            "list",
            "scan",
            "follow",
            "public_sources",
            "public_search",
            "public_changes",
            "public_diligence",
            "collect_start",
            "collect_status",
            "collect_result",
        ] = "list",
        confirmed: StrictBool = False,
        source_path: str = "",
        authorized: StrictBool = False,
        item_id: str = "",
        status: str = "",
        next_date: str | None = None,
        offset: int = 0,
        company: str = "",
        provider: Literal["qcc-open", "qxy-open"] = "qxy-open",
        page_limit: StrictInt = 1,
        public_approved: StrictBool = False,
        sections: list[str] | None = None,
        supplement_confirmed: StrictBool = False,
        period: str = "",
        area_code: str = "",
        resubmit: StrictBool = False,
        messages: Annotated[list[Any] | None, InjectedState("messages")] = None,
    ) -> dict[str, Any]:
        """查看、导入和跟进当前客户或本人批量商机。默认 list，每页 20 项。
        template 在工作区生成空白模板。scan 仅接受商机台账/台账.xlsx 等相对路径，勿发聊天附件。
        台账复扫替换本范围台账项，保留绑定客户的联网核实项。另获授权才传 authorized=true。
        follow 按 item_id 更新 status，暂停需未来的 next_date。专业复核须线下更新原表后复扫。
        商机分析与企业尽调共用本工具。public_sources 本机查看连接器与可选 sections。
        public_search 未绑定时用企享云 0046 查最多 5 个候选。先等用户选定，不能自动查详情。
        public_changes 用 company 全称或信用代码查一家，绑定时只接受档案全称，并将核实项加入该户。
        public_diligence 企享云 0068 核验一家，按 sections 选 1 至 5 项各一页，结果仅供核实。
        公开查询先确认企业、服务商和费用上限，获批传 public_approved=true，查变更另限 page_limit 1 至 3。
        默认 qxy-open。仅确定企享云无此能力、用户另行批准时，补查简称或变更用 qcc-open 与
        supplement_confirmed=true。失败、无数据、未开通时禁止自动重试或换服务商。
        企享云 0050 仅限已订购、已完成税局登录且有该月授权的绑定企业。每次传 company 档案全称、
        period 已结束月份 YYYY-MM 和 authorized=true。collect_start 另传核准的 area_code 两位或四位，
        发起进销发票、申报和财报采集。仅用户核单确认失败或无订单后才可用 resubmit=true 重新审批。
        collect_status 仅查进度，collect_result 查完成情况并取当月统计。勿传任务号、密码或验证码。
        除 list 和 public_sources 外均须 confirmed=true 及逐次审批。勿发送原表或索取密钥。
        """
        cfg = config.get("configurable") or {}
        thread = services.thread_repo.get(str(cfg.get("thread_id") or ""))
        agent = services.agent_repo.get(agent_id)
        # On HITL resume only the thread ID survives in config. The gateway also
        # stamps the selected customer on the human message before checkpointing.
        turn = next((m for m in reversed(messages or []) if isinstance(m, HumanMessage)), None)
        if (
            not thread
            or cfg.get("ls_agent_type") == "subagent"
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
        if action not in _READ_ONLY and (
            not confirmed
            or cfg.get("conversation_mode", thread.conversation_mode or "craft") != "craft"
        ):
            return {"error": "请在执行模式下确认本次操作。"}
        # The gateway can auto-resume an approval if a user set a sticky bypass.
        if action not in _READ_ONLY and parse_hitl_session_policy(thread.hitl_policy).allows(
            "manage_opportunities"
        ):
            return {"error": "外部查询和商机写入需要逐次审批，请关闭本会话的自动批准后重试。"}
        service = OpportunityService(services.paths.customers_dir.parent, uid)
        try:
            archive = CustomerArchive(services)
            customer = archive.require("customers", uid, cid) if cid else {}
            name = customer.get("name", "")
            expected_code = _code(str(customer.get("tax_id") or "").strip().upper())
            if action == "public_sources":
                from .qxy_insight import SECTIONS

                enabled = {s.kind for s in sources(services, uid)}
                return {
                    "providers": [p for p in ("qxy-open", "qcc-open") if p in enabled],
                    "sections": SECTIONS,
                    "note": "仅列本人已配连接和企享云 0068 可选项目，未核实产品权益。企查查仅供明确缺口补查。",
                }
            if action in _COLLECTION:
                from .collection import collect

                if not authorized or provider != "qxy-open" or sections:
                    raise LedgerError(
                        "仅支持企享云 0050，请先确认企业已订购、已授权并已完成税局登录。"
                    )
                return collect(
                    services,
                    service,
                    uid,
                    cid,
                    company,
                    action=action,
                    period=period,
                    area_code=area_code,
                    resubmit=resubmit,
                )
            if action in _QUERIES:
                if not public_approved:
                    raise LedgerError(
                        "请先确认本次查询企业、服务商与费用上限。台账授权不可代替外查授权。"
                    )
                if cid and (action == "public_search" or company.strip() != name.strip()):
                    raise LedgerError(
                        "绑定客户只可用该户全称查询。若需查找候选，请先取消客户选择。"
                    )
                if provider == "qcc-open":
                    if action == "public_diligence":
                        raise LedgerError("分项尽调仅支持企享云 0068。")
                    if not supplement_confirmed and any(
                        s.kind == "qxy-open" for s in sources(services, uid)
                    ):
                        raise LedgerError("请先核实企享云的能力缺口，另行批准企查查补查。")
                client = connection(services, uid, provider)
                if action == "public_search":
                    return candidates(client, company, provider=provider)
                if action == "public_diligence":
                    from .diligence import diligence
                    from .qxy_open import QxyOpen

                    if not isinstance(client, QxyOpen) or page_limit != 1:
                        raise LedgerError("分项尽调限企享云 0068，每项一页。")
                    report = diligence(client, company, sections or [], cid, expected_code)
                else:
                    report = lookup(
                        client,
                        company,
                        page_limit,
                        cid,
                        provider=provider,
                        expected_code=expected_code,
                    )
                checks = report.pop("items")
                saved = False
                if cid:
                    fresh = archive.require("customers", uid, cid)
                    if fresh["name"] != name or fresh.get("tax_id") != customer.get("tax_id"):
                        raise LedgerError("客户范围已变化，结果未保存。请先核对查询记录。")
                if cid and checks:
                    checks = service.add_checks(cid, name, checks)
                    saved = True
                return {**report, "saved": saved, "items": [_safe_row(item) for item in checks]}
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
