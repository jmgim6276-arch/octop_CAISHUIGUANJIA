"""Record workspace file paths onto ``threads.artifacts`` after successful tool calls."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import threading
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.config import get_config
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command

from octop.infra.agents.threads.artifact import (
    extract_artifact_paths,
    is_artifact_tool_name,
)
from octop.infra.agents.threads.business_tables import TableMismatch, review_table
from octop.infra.agents.threads.deliverables import (
    REVIEW_TYPES,
    DocumentLanguageError,
    TurnDeliverables,
    declared_manifest,
    declared_script_outputs,
    delivery_name,
    output_stamps,
)
from octop.infra.agents.threads.document_language import text_issue
from octop.infra.agents.threads.manuscript import typeset_default
from octop.infra.agents.threads.user_request import inline_output, user_request_text
from octop.infra.evidence.journal import CitationJournal
from octop.infra.gateway.media.tool_media import _map_content_blocks, tool_name_base

logger = logging.getLogger(__name__)

_MAX_VERIFIED_TEXT_BYTES = 256 * 1024


def _verified_text_chars(entry: dict[str, str], content: Any) -> int | None:
    """Count non-whitespace only when the captured bytes match the proposed text."""
    if (
        Path(entry["path"]).suffix.lower() not in {".md", ".txt"}
        or not isinstance(content, str)
        or not 0 < len(content) <= _MAX_VERIFIED_TEXT_BYTES
    ):
        return None
    try:
        data = content.encode("utf-8")
    except UnicodeEncodeError:
        return None
    if len(data) > _MAX_VERIFIED_TEXT_BYTES:
        return None
    # Compare the existing snapshot digest in memory. Do not strip, add a
    # trailing newline, or treat standalone CR as a newline conversion.
    digest = entry["digest"]
    if hashlib.sha256(data).hexdigest() != digest:
        lf = data.replace(b"\r\n", b"\n")
        if b"\r" in lf or b"\n" not in lf:
            return None
        crlf = lf.replace(b"\n", b"\r\n")
        if not any(
            candidate != data
            and len(candidate) <= _MAX_VERIFIED_TEXT_BYTES
            and hashlib.sha256(candidate).hexdigest() == digest
            for candidate in (lf, crlf)
        ):
            return None
    return sum(not c.isspace() for c in content) or None


class ArtifactThreadStore(Protocol):
    def append_artifacts(
        self,
        thread_id: str,
        paths: Sequence[str],
        *,
        agent_id: str = "",
    ) -> None: ...


def peer_room_thread_id(thread_id: str) -> str:
    """Caller room id for a peer thread (``room~callee``), else ``\"\"``."""
    tid = (thread_id or "").strip()
    if "~" not in tid:
        return ""
    room = tid.rsplit("~", 1)[0].strip()
    return room if room and room != tid else ""


def current_thread_id() -> str:
    try:
        configurable = dict(get_config().get("configurable") or {})
    except RuntimeError:
        return ""
    raw = configurable.get("thread_id")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return ""


def _generated_path(raw: Any, workspace: Path) -> str | None:
    """Normalize proposed workspace paths without opening files or following links."""
    if not isinstance(raw, str) or not raw:
        return None
    path = Path(raw.replace("\\", "/"))
    if path.is_absolute() and path.is_relative_to(workspace):
        path = path.relative_to(workspace)
    relative = path.as_posix().removeprefix("/").removeprefix("workspace/")
    if ".." in relative.split("/") or not relative.startswith(
        ("outputs/", "outbound/", "generated/")
    ):
        return None
    return relative


def _question(request: ToolCallRequest) -> str:
    state = getattr(request, "state", None) or {}
    for message in reversed(state.get("messages") or []):
        if isinstance(message, HumanMessage):
            return user_request_text(message)
    return ""


def _draft_issue(question: str, draft: str) -> str | None:
    """Check newly drafted terms, never edit a customer's original or infer missing facts."""
    if re.search(r"原样|照抄|模板|举例|示例|假设新增", question):
        return None
    text = draft.replace(r"\_", "_")
    # Reject only an explicit, unconditional instruction within one sentence.
    comparison = re.search(
        r"(?:比较|对比|分别).{0,10}(?:方案|情景|情形|情况|场景)|(?:方案|情景|情形|情况|场景).{0,8}(?:比较|对比)",
        question,
    )
    on_acceptance = re.search(
        r"(?<!非)(?<!不是)接单(?:即|就|时)收[^，。；\n]{0,12}[订定]金", question
    )
    no_contact = re.search(
        r"(?:不(?:要|得|可|允许)?|禁止|勿)(?:主动|直接)?(?:联系|联络|致电|触达)客户(?!经理)",
        question,
    )
    if (
        on_acceptance
        and "正常工时" in question
        and not re.search("成本|外包|加班", question)
        and re.search("成本不划算|无额外成本|不影响客户体验|已覆盖.{0,8}现金流", text)
    ):
        return "未提供额外成本、客户体验或现金支出数据。请只依据已给工时、金额和收款条件说明排期。"
    if (
        no_contact
        and "汇总" in question
        and "成交" in question
        and re.search("待核实条件|待核实的条件", question)
        and not re.search("预算|需求|决策时间|决策周期|决策日期", text)
        and not re.search(r"只核对报价|不涉及预算|不要建议", question)
    ):
        return "请补充会影响预计成交的具体条件，例如预算是否落实。仅提示核实报价口径不足。只用获准的内部汇总资料，不安排外联。"
    if (no_contact or on_acceptance) and not comparison:
        for sentence in re.split(r"[。；！\n]", re.sub(r"[*\x60_ \t]", "", text)):
            if re.search(
                r"[?？]|若|如|假设|除非|一旦|同意后|授权后|获批后|不得|禁止|不要|勿|无需|避免|不应|不可|不能|不建议",
                sentence,
            ):
                continue
            if no_contact and re.search(
                r"(?:^\d*[.)）]?|[，,：:、-])(?:请|建议|应|需|先|立即|马上|直接|主动|尽快|逐一|逐条|分别){0,3}"
                r"(?:(?:联系|联络|致电|触达)(?:\w{1,4}组)?客户(?:[，,]|$|核实|确认|询问|了解)"
                r"|(?:与|向|跟)客户(?:沟通|确认|核实|询问))",
                sentence,
            ):
                return "用户要求不联系客户。请限于内部资料核对，缺失的信息列为待核实。"
            if (
                on_acceptance
                and re.search(
                    r"未接的?订单|未接单|(?:下[周期月季]|明天)(?:再|才)?接(?:单|下|[，,:：]|$)",
                    sentence,
                )
                and not re.search(r"已接|已签|另[一笔]|其他订单", sentence)
                and re.search(
                    r"(?:本[周期月季]|当期|今天|现在)(?:应|需|可|要)?(?:先|提前)收取?(?:该单|此单|这单)?的?[订定]金",
                    sentence,
                )
            ):
                return "约定接单时收款，顺延未接的订单不得本期提前收取。请核对收款合计和下一步。"
    if (
        "合同" in question
        and re.search(r"替换|改写|修订", question)
        and re.search(r"(?:签约|签订|验收).{0,8}(?:付|支付)", question)
        and not re.search(
            r"账期|期限|宽限|天内|日内|(?:变更|增加|调整|另拟).{0,6}(?:付款|节点)", question
        )
        and re.search(
            r"(?:签约|签订|验收).{0,6}后\s*[\d_＿一二三四五六七八九十]+(?:\s*个)?\s*(?:工作|自然)?[日天]内.{0,14}(?:付|支付)",
            text,
        )
    ):
        return (
            "替换条款新增了未约定的账期。请保持原付款节点，不要增填天数或留空。价税测算应列明税额。"
        )
    if (
        "合同" in question
        and re.search("替换|改写|修订", question)
        and re.search(r"验收(?:时)?(?:付|支付)", question)
        and not re.search(
            "验收合格|通过验收|验收通过|另拟|调整|变更|宽限|期限|账期|天内|日内", question
        )
        and any(
            re.search(r"验收(?:合格|通过)后(?:应|须|需)?(?:付|支付)", line)
            and not re.search("不|未|避免|禁止|若|如|原文|风险|删除|建议", line)
            for line in re.split(r"[，。；！\n]", text)
        )
    ):
        return "付款条件新增了验收合格后的限定。请保留原文约定的付款节点，不另设前提。"
    if "报价" in question and re.search(r"回应|话术|草稿", question):
        if "税" not in question and re.search(
            r"(?:报价|定价|价格|月付|口径)[^。\n]{0,18}(?:不?含税)(?:[。！\n]|$)", text
        ):
            return "报价未给税费口径。请移除自行添加的含税或不含税断言。"
        if (
            re.search(r"预计.{0,12}(?:省|减少|少占用)", question)
            and not re.search(
                r"客户(?:已)?(?:确认|认可|说|估计)[^，。]{0,10}(?:省|减少|少占用)", question
            )
            and re.search(
                r"(?:按您说的|您(?:已)?(?:认可|确认)|客户(?:已)?认可)[^，。\n]{0,12}(?:省|减少|少占用)",
                text,
            )
        ):
            return "预计节约时间不能写成客户已确认。请将估计和客户认可的成本分别表述。"
    return None


def _check_new_text(request: ToolCallRequest, workspace: Path) -> ToolMessage | None:
    """Catch English drafts before writing, even for remote or shared experts."""
    call = request.tool_call
    name = tool_name_base(call.get("name", ""))
    if name not in {"write_file", "edit_file"}:
        return None
    args = call.get("args") or {}
    path = _generated_path(args.get("file_path") or args.get("path"), workspace)
    content = args.get("content" if name == "write_file" else "new_string")
    if name == "write_file" and isinstance(content, str):
        state = getattr(request, "state", None) or {}
        latest = next(
            (m for m in reversed(state.get("messages") or []) if isinstance(m, HumanMessage)), None
        )
        if latest:
            question = user_request_text(latest)
            target = inline_output(latest, question)
            if target.startswith("outputs/"):
                problem = (
                    f"路径不符。仅使用用户指定的相对路径 {target} ，不要添加临时目录或根目录。"
                    if target != path
                    else _draft_issue(question, content)
                    if target.lower().endswith((".md", ".txt"))
                    else None
                )
                if problem:
                    return ToolMessage(
                        name=call["name"],
                        tool_call_id=call["id"],
                        status="error",
                        content=f"尚未写入文件。{problem}只修正本次生成内容，不改原件或重复执行业务。",
                    )
    if not path or not isinstance(content, str):
        return None
    # A replacement in a customer row is not necessarily a column header.
    # Check the full table snapshot after the edit instead.
    if name == "edit_file" and Path(path).suffix.lower() in {".csv", ".tsv"}:
        return None
    issue = text_issue(content, Path(path).suffix)
    if not issue:
        if name == "write_file" and Path(path).suffix.lower() in {".csv", ".tsv"}:
            try:
                review_table(content, Path(path).suffix, _question(request))
            except TableMismatch as exc:
                return ToolMessage(
                    name=call["name"],
                    tool_call_id=call["id"],
                    status="error",
                    content=f"尚未写入文件。{exc}只修正生成表，不改原件或重复执行业务。",
                )
        return None
    return ToolMessage(
        name=call["name"],
        tool_call_id=call["id"],
        status="error",
        content=(
            f"尚未写入文件。{issue}含未转成中文的说明。请用简体中文改写面向用户的内容后再保存。"
            "保留原始凭据、数据及公式，不得更改客户原件。"
        ),
    )


class ThreadArtifactsMiddleware(AgentMiddleware[Any, Any]):
    """Append successful file-producing tool paths onto the current thread row.

    Peer threads (``room~member``) also mirror the same paths onto the room
    thread, stamped with the producer ``agent_id`` so the team file dock can
    open them via the member workspace.
    """

    def __init__(
        self,
        *,
        thread_repo: ArtifactThreadStore,
        workspace_dir: Path,
        agent_id: str = "",
        profile: Path | None = None,
        owner_id: int | None = None,
        typeset: bool = False,
        can_read: Callable[[str], bool] = lambda _: True,
        citation_journal: CitationJournal | None = None,
    ) -> None:
        self._typeset = typeset
        self._journal = citation_journal
        self._owner_id = owner_id
        self._can_read = can_read
        self._profile = profile
        self._output_lock = threading.Lock()
        super().__init__()
        self._threads = thread_repo
        self._workspace_dir = workspace_dir.expanduser()
        self._agent_id = (agent_id or "").strip()

    def _check_delivery(self, request: ToolCallRequest) -> ToolMessage | None:
        if blocked := _check_new_text(request, self._workspace_dir):
            return blocked
        call = request.tool_call
        if self._profile is None or tool_name_base(call.get("name", "")) not in {
            "send_file",
            "send_file_to_user",
        }:
            return None
        args = call.get("args") or {}
        raw = _generated_path(args.get("file_path") or args.get("path"), self._workspace_dir)
        if not raw or Path(raw).suffix.lower() not in REVIEW_TYPES:
            return None
        thread = current_thread_id()
        if not thread or not self._can_read(raw):
            return None
        if (
            self._typeset
            and Path(raw).suffix.lower() in {".md", ".txt"}
            and typeset_default(_question(request))
        ):
            # Do not send a second raw attachment after the approved Word/HTML
            # version has already been delivered in THIS turn. Never assume a
            # receipt from an earlier turn covers a new request to send a file.
            for message in reversed((getattr(request, "state", None) or {}).get("messages") or []):
                if isinstance(message, HumanMessage):
                    break
                if (
                    isinstance(message, ToolMessage)
                    and message.additional_kwargs.get("kxcz_typeset_source") == raw
                    and message.status == "success"
                ):
                    return ToolMessage(
                        name=call["name"],
                        tool_call_id=call["id"],
                        content="本轮已生成可阅读和编辑的文件卡片，未重复附加源文本。请直接回答。",
                    )
        try:
            # A separate attachment call can otherwise re-send a rejected
            # draft. Inspect only a private, readable generated file. Never
            # publish a new version or retry the underlying business action.
            TurnDeliverables(self._profile, thread).capture(
                self._workspace_dir,
                raw,
                call.get("id") or "attachment-review",
                created=False,
                review_only=True,
            )
        except TableMismatch as exc:
            return ToolMessage(
                name=call["name"],
                tool_call_id=call["id"],
                status="error",
                content=f"附件尚未发送。{exc}请先修正生成表，勿重复执行业务。",
            )
        except DocumentLanguageError as exc:
            return ToolMessage(
                name=call["name"],
                tool_call_id=call["id"],
                status="error",
                content=(
                    f"附件尚未发送。{exc}含未转成中文的说明。"
                    "请只修正生成文件的中文表述，保留原始数据和公式。不要重复执行业务操作。"
                ),
            )
        except (OSError, ValueError):
            # Let the existing file tool handle inaccessible paths and permissions.
            logger.debug("Attachment unavailable for language review", exc_info=True)
        return None

    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        request = self._rewrite_plan_path(request)
        if blocked := self._check_delivery(request):
            return blocked
        scope = self._write_scope(request)
        with self._output_lock if scope else nullcontext():
            before = self._before_write(scope)
            result = handler(request)
            self._capture_write(request, result, before)
        self._record(request, result)
        return result

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        request = self._rewrite_plan_path(request)
        if blocked := self._check_delivery(request):
            return blocked
        scope = self._write_scope(request)
        if scope:
            # Poll only on contention. Cancellation while waiting cannot orphan the lock.
            while not self._output_lock.acquire(blocking=False):
                await asyncio.sleep(0.025)
        try:
            before = self._before_write(scope)
            result = await handler(request)
            if scope and self._typeset:
                await asyncio.to_thread(self._capture_write, request, result, before)
            else:
                self._capture_write(request, result, before)
        finally:
            if scope:
                self._output_lock.release()
        self._record(request, result)
        return result

    def _write_scope(self, request: ToolCallRequest) -> tuple[str, bool] | None:
        if self._profile is None:
            return None
        tool = request.tool_call.get("name")
        args = request.tool_call.get("args") or {}
        directory = False
        if tool == "reconcile_invoice_ledger":
            raw = args.get("output_path")
        elif tool in {"write_file", "edit_file"}:
            raw = args.get("file_path") or args.get("path")
        elif tool in {"execute", "execute_shell_command"}:
            declared = declared_script_outputs(str(args.get("command") or ""))
            if declared is None:
                return None
            raw, directory = declared
        else:
            return None
        return (raw, directory) if isinstance(raw, str) else None

    def _before_write(
        self, scope: tuple[str, bool] | None
    ) -> tuple[str, bool, dict[str, str]] | None:
        if scope is None:
            return None
        raw, directory = scope
        try:
            return (
                raw,
                directory,
                output_stamps(self._workspace_dir, raw, directory, self._can_read),
            )
        except (OSError, ValueError):
            logger.debug("Output unavailable before tool execution", exc_info=True)
            return None

    def _capture_write(
        self,
        request: ToolCallRequest,
        result: ToolMessage | Command[Any],
        before: tuple[str, bool, dict[str, str]] | None,
    ) -> None:
        if self._profile is None or not isinstance(result, ToolMessage) or result.status == "error":
            return
        thread = current_thread_id()
        call = request.tool_call.get("id")
        if not thread or not call:
            return
        parent = peer_room_thread_id(thread)
        if parent and self._owner_id is not None and thread == parent + "~" + self._agent_id:
            lookup = getattr(self._threads, "get", None)
            room = lookup(parent) if callable(lookup) else None
            if room is not None and room.user_id == self._owner_id:
                thread = parent
        store = TurnDeliverables(self._profile, thread)
        # Some providers reuse tool_call_id across turns. Stamp this particular result.
        receipt = uuid4().hex
        entries: list[dict[str, str]] = []
        issues: list[str] = []

        def review_citations(text: str) -> str:
            if self._journal is None or self._owner_id is None:
                return ""
            state = getattr(request, "state", None) or {}
            for msg in reversed(state.get("messages") or []):
                if isinstance(msg, HumanMessage):
                    customer = str(msg.additional_kwargs.get("customer_id") or "")
                    return self._journal.report((self._owner_id, thread, customer), text)
            return ""

        def capture(relative: str, *, created: bool) -> dict[str, str] | None:
            try:
                entry = store.capture(
                    self._workspace_dir,
                    relative,
                    receipt,
                    created=created,
                    question=_question(request),
                    typeset=self._typeset and typeset_default(_question(request)),
                    citation_review=review_citations if self._journal else None,
                )
                if (
                    entry
                    and (note := entry.pop("citation_review", ""))
                    and isinstance(result, ToolMessage)
                    and isinstance(result.content, str)
                ):
                    result.content += f"\n{note}"
                if (
                    entry
                    and (summary := entry.get("table_summary", ""))
                    and request.tool_call["name"] in {"write_file", "edit_file"}
                    and isinstance(result, ToolMessage)
                    and isinstance(result.content, str)
                ):
                    result.content += f"\n仅按表内数字复算，{summary}。对照原始依据后用于主答，冲突时先修正，不能直接采用。"
                return entry or None
            except TableMismatch as exc:
                issues.append(f"{delivery_name(Path(relative))}中{exc}")
                return None
            except DocumentLanguageError as exc:
                issues.append(f"{delivery_name(Path(relative))}的{exc}含未转成中文的说明")
                return None

        try:
            tool = request.tool_call["name"]
            if tool == "reconcile_invoice_ledger":
                payload = json.loads(result.content) if isinstance(result.content, str) else None
                if not isinstance(payload, dict) or payload.get("status") != "completed":
                    return
            if (
                tool in {"execute", "execute_shell_command"}
                and isinstance(result.content, str)
                and re.search(r"\[Command failed with exit code -?\d+\]\s*$", result.content)
            ):
                return
            if before is not None:
                raw, directory, previous = before
                current = output_stamps(self._workspace_dir, raw, directory, self._can_read)
                manifest = (
                    declared_manifest(self._workspace_dir, raw, current, previous)
                    if directory
                    else None
                )
                for relative, stamp in current.items():
                    if stamp != previous.get(relative) and (
                        manifest is None or relative in manifest
                    ):
                        saved = capture(relative, created=relative not in previous)
                        if saved:
                            entries.append(saved)
                        if (
                            saved
                            and Path(relative).suffix.lower() in {".md", ".txt"}
                            and saved["path"].lower().endswith(".docx")
                            and tool in {"write_file", "edit_file"}
                        ):
                            result.additional_kwargs["kxcz_typeset_source"] = relative.lstrip("/")
                        if saved and tool in {"write_file", "edit_file"}:
                            result.additional_kwargs["kxcz_verified_output"] = relative.lstrip("/")
                            if tool == "write_file":
                                content = (request.tool_call.get("args") or {}).get("content")
                                if count := _verified_text_chars(saved, content):
                                    result.additional_kwargs["kxcz_verified_chars"] = count
            elif request.tool_call["name"] == "run_tax_calculation":
                payload = json.loads(result.content) if isinstance(result.content, str) else None
                if isinstance(payload, dict) and payload.get("status") == "completed":
                    for raw in payload.get("artifacts", []):
                        if (
                            isinstance(raw, str)
                            and raw.startswith("outputs/tax-calculation/")
                            and self._can_read(raw)
                        ):
                            saved = capture(raw, created=True)
                            if saved:
                                entries.append(saved)
            if issues:
                result.status = "error"
                result.content = (
                    "文件已写入工作区，相关附件暂未交付。"
                    + "、".join(issues[:5])
                    + "。请依据原始凭据只修正生成文件的问题并核验后交付，保留原始数据及引用。"
                    "不要重复执行原业务操作或修改客户原件。无法修正时用中文说明，不能声称已交付。"
                )
            if entries and (result.artifact is None or isinstance(result.artifact, dict)):
                result.artifact = {
                    **(result.artifact or {}),
                    "kxcz_deliverables": [{**e, "producer": self._agent_id} for e in entries],
                }
        except (OSError, ValueError):
            logger.warning("Could not snapshot task deliverable", exc_info=True)

    def _rewrite_plan_path(self, request: ToolCallRequest) -> ToolCallRequest:
        from octop.infra.agents.conversation_mode import workspace_plan_path

        tool_call = request.tool_call
        name = str(tool_call.get("name") or "").rsplit("/", 1)[-1]
        if name not in {"write_file", "edit_file"}:
            return request
        raw_args = tool_call.get("args")
        if not isinstance(raw_args, dict):
            return request
        path = raw_args.get("file_path") or raw_args.get("path")
        if not isinstance(path, str) or not path.strip():
            return request
        rewritten = workspace_plan_path(path.strip(), self._workspace_dir)
        if rewritten == path:
            return request
        key = "file_path" if "file_path" in raw_args else "path"
        tool_call["args"] = {**raw_args, key: rewritten}
        return request

    def _record(
        self,
        request: ToolCallRequest,
        result: ToolMessage | Command[Any],
    ) -> None:
        if isinstance(result, Command):
            return
        if not isinstance(result, ToolMessage):
            return
        if getattr(result, "status", None) == "error":
            return
        tool_call = request.tool_call
        name = str(tool_call.get("name") or "")
        if result.additional_kwargs.get("kxcz_typeset_source"):
            return
        if not is_artifact_tool_name(name):
            return
        if tool_name_base(name) in {"send_file", "send_file_to_user"}:
            # Direct file blocks bypass the turn snapshot's display name.
            # Only project generated labels, never paths, URLs or source files.
            result.content = _map_content_blocks(result.content, self._attachment_label)
        thread_id = current_thread_id()
        if not thread_id:
            return
        raw_args = tool_call.get("args")
        paths = extract_artifact_paths(
            tool_name=name,
            args=raw_args if isinstance(raw_args, (str, Mapping)) else None,
            result=result.content,
            workspace_dir=self._workspace_dir,
        )
        if not paths:
            return
        self._append(thread_id, paths)
        room = peer_room_thread_id(thread_id)
        if room:
            self._append(room, paths)
        self._maybe_record_pending_plan(thread_id, paths)

    def _attachment_label(self, block: Any) -> Any:
        if not isinstance(block, dict) or block.get("type") != "file":
            return block
        raw = _generated_path(block.get("path"), self._workspace_dir)
        if not raw:
            return block
        path = Path(raw)
        if path.suffix.lower() not in REVIEW_TYPES | {".pdf"}:
            return block
        if block.get("filename") and block["filename"] != path.name:
            return block
        return {**block, "filename": delivery_name(path)}

    def _append(self, thread_id: str, paths: Sequence[str]) -> None:
        try:
            self._threads.append_artifacts(
                thread_id,
                paths,
                agent_id=self._agent_id,
            )
        except Exception:
            logger.warning(
                "Failed to append thread artifacts for %s",
                thread_id,
                exc_info=True,
            )

    def _maybe_record_pending_plan(self, thread_id: str, paths: Sequence[str]) -> None:
        from octop.infra.agents.conversation_mode import (  # noqa: PLC0415
            parse_conversation_mode,
            plan_relpath_from_artifact,
        )

        try:
            configurable = dict(get_config().get("configurable") or {})
        except RuntimeError:
            return
        mode = parse_conversation_mode(configurable.get("conversation_mode"))
        if mode != "plan":
            return
        rel = ""
        for path in paths:
            rel = plan_relpath_from_artifact(path)
            if rel:
                break
        if not rel:
            return
        setter = getattr(self._threads, "update_composer", None)
        if setter is None:
            return
        try:
            setter(thread_id, pending_plan_path=rel)
        except Exception:
            logger.warning(
                "Failed to record pending plan for %s",
                thread_id,
                exc_info=True,
            )


__all__ = [
    "ArtifactThreadStore",
    "ThreadArtifactsMiddleware",
    "current_thread_id",
    "peer_room_thread_id",
]
