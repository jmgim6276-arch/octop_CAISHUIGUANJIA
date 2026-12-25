"""Account-private opportunity snapshots. Do not attach source workbooks to chat."""

from __future__ import annotations

import hashlib
import time
from datetime import date
from pathlib import Path
from typing import Any

from octop.infra.content.storage import atomic_json, content_lock
from octop.infra.utils.json_file import read_json_object

from .rules import CLOSED, MAX_ITEMS, Item, Scanner, date_field, priority, reviewer, scoped_id
from .workbook import DILIGENCE, REVIEWS, STAGES, LedgerError, read_tables, template_bytes

__all__ = ["OpportunityService", "template_bytes"]


def _today() -> date:
    return date.today()


class OpportunityService:
    """Synchronous local service. The caller verifies each selected customer's ownership."""

    def __init__(self, root: Path, user_id: int):
        if type(user_id) is not int or user_id <= 0:
            raise ValueError("请先登录。")
        self._root = root / "customers" / str(user_id) / "opportunities"

    def _path(self, customer_id: str) -> Path:
        scope = hashlib.sha256(customer_id.encode()).hexdigest() if customer_id else "batch"
        return self._root / (scope + ".json")

    def _load(self, customer_id: str) -> dict[str, Any]:
        path = self._path(customer_id)
        try:
            state = read_json_object(path)
        except ValueError:
            raise LedgerError("本机商机清单受损，请从备份恢复。") from None
        if state is None:
            return {"items": [], "issues": [], "scanned": 0}
        if state.get("customer_id") != customer_id or not isinstance(state.get("items"), list):
            raise LedgerError("本机商机清单与档案不一致，请检查备份。")
        return state

    def _present(self, state: dict[str, Any], today: date) -> dict[str, Any]:
        items: list[Item] = state["items"]
        eligible = [
            r for r in items if not r["_expires"] or date.fromisoformat(r["_expires"]) >= today
        ]
        reviews = {r["id"]: r["status"] for r in eligible if r["kind"] == "review"}
        visible = []
        for item in eligible:
            if item.get("_review") and reviews.get(item["_review"]) != "确认额外需求":
                continue
            priority(item, today)
            visible.append({k: v for k, v in item.items() if not k.startswith("_")})
        visible.sort(
            key=lambda i: (
                i["status"] in CLOSED | {"暂停"},
                i["next_date"] or "9999-12-31",
                -i["score"],
                i["id"],
            )
        )
        issues = state["issues"][:100]
        if len(state["issues"]) > 100:
            issues.append(f"另有 {len(state['issues']) - 100} 条提示，请分批核查。")
        if len(eligible) != len(items):
            issues.append("部分事项的授权已到期，已隐藏。请更新授权后重新扫描。")
        return {
            "items": visible,
            "issues": issues,
            "scanned": state["scanned"],
            "checklist": [{"title": k, "detail": v} for k, v in DILIGENCE.items()],
        }

    def list_items(self, customer_id: str = "") -> dict[str, Any]:
        return self._present(self._load(customer_id), _today())

    def collection_ticket(self, customer_id: str, period: str) -> str:
        """Opaque 0050 receipt. Never transfer a source customer's tasks on merge."""
        if not customer_id:
            raise LedgerError("请选择企业客户。")
        ticket = self._load(customer_id).get("_collections", {}).get(period, "")
        if not isinstance(ticket, str):
            raise LedgerError("采集凭据受损，请先核对企享云任务记录。")
        return ticket

    def replace_ticket(self, customer_id: str, period: str, current: str, replacement: str) -> None:
        # Claim the slot before submission, without holding a file lock during network I/O.
        if not customer_id or not replacement:
            raise LedgerError("缺少客户或采集凭据。")
        with content_lock(self._root):
            state = self._load(customer_id)
            slots = state.setdefault("_collections", {})
            if slots.get(period, "") != current:
                raise LedgerError("该月采集记录已变化，请核对企享云任务，勿重复提交。")
            slots[period] = replacement
            state["customer_id"] = customer_id
            atomic_json(self._path(customer_id), state)

    def purge(self, customer_id: str) -> None:
        """Remove just one bound snapshot at the end of its archive retention period."""
        if not customer_id:
            raise LedgerError("请指定要清理的客户档案。")
        path = self._path(customer_id)
        if path.is_file():
            with content_lock(self._root):
                path.unlink(missing_ok=True)

    def merge(self, source: str, target: str, target_name: str) -> None:
        """Called by the archive after checking both active records belong to this user."""
        if not source or not target or source == target or not target_name.strip():
            raise LedgerError("请选择两个不同的有效客户档案。")
        path = self._path(source)
        if not path.is_file():
            return
        today = _today().isoformat()
        with content_lock(self._root):
            if not path.is_file():
                return
            old = self._load(source)
            dest = self._load(target)
            items = {i["id"]: i for i in dest["items"]}
            issues = [*dest["issues"], *old["issues"]]
            ids = {i["id"]: scoped_id(target, i["_signal"]) for i in old["items"]}
            retained = []
            for item in old["items"]:
                if (item["_expires"] or item["kind"] == "verification") and (
                    item["company"] != target_name.strip()
                    or (item["_expires"] and item["_expires"] < today)
                ):
                    retained.append(item)
                    continue
                item["customer_id"] = target
                item["id"] = ids[item["id"]]
                if item.get("_review"):
                    item["_review"] = ids[item["_review"]]
                other = items.get(item["id"])
                # Keep the destination's active authorization and any local follow-up.
                if other and (not other["_expires"] or other["_expires"] >= today):
                    if item.get("_edited") and not other.get("_edited"):
                        _inherit_followup(item, other)
                    continue
                items[item["id"]] = item
            if retained:
                issues.insert(
                    0, "原档案中企业全称不符或授权过期的事项未迁入，请核对授权并重新扫描。"
                )
            # Publish first. A retry after an interrupted unlink is idempotent.
            dest.update(
                customer_id=target,
                scanned=1,
                items=list(items.values()),
                issues=list(dict.fromkeys(issues)),
            )
            atomic_json(self._path(target), dest)
            if retained:
                # Recoverable with the source customer until archive retention ends.
                old["items"] = retained
                atomic_json(path, old)
            else:
                path.unlink()

    def add_checks(self, customer_id: str, company: str, checks: list[Item]) -> list[Item]:
        """Upsert only the events observed, keeping all prior follow-ups and unqueried pages."""
        if (
            not customer_id
            or not company
            or any(
                r["customer_id"] != customer_id
                or r["company"] != company
                or r["kind"] != "verification"
                or not r.get("_registry")
                for r in checks
            )
        ):
            raise LedgerError("工商记录与所选客户不符，未保存。")
        with content_lock(self._root):
            state = self._load(customer_id)
            items = {r["id"]: r for r in state["items"]}
            now = int(time.time())
            for check in checks:
                current = dict(check, updated_at=now)
                previous = items.get(current["id"])
                if previous and previous.get("_edited"):
                    _inherit_followup(previous, current)
                items[current["id"]] = current
            if len(items) > MAX_ITEMS:
                raise LedgerError("商机清单超过 5000 条，未新增工商记录。")
            state.update(customer_id=customer_id, scanned=1, items=list(items.values()))
            visible = {r["id"]: r for r in self._present(state, _today())["items"]}
            atomic_json(self._path(customer_id), state)
            return [visible[r["id"]] for r in checks]

    def scan(
        self,
        data: bytes,
        *,
        authorized: bool = False,
        customer_id: str = "",
        customer_name: str = "",
    ) -> dict[str, Any]:
        """Replace one scope after validation, preserving explicit local follow-ups only."""
        issues: list[str] = []
        today = _today()
        tables = read_tables(data, authorized, today, issues)
        items = Scanner(tables, customer_id, today, issues).run(customer_name)
        with content_lock(self._root):
            snapshot = self._load(customer_id)
            old = {i["id"]: i for i in snapshot["items"]}
            now = int(time.time())
            for item in items:
                previous = old.get(item["id"])
                item["updated_at"] = now
                if previous and previous.get("_registry"):
                    item.update(
                        _registry=previous["_registry"],
                        _observed=previous["_observed"],
                        source=previous["source"],
                    )
                if not previous or not previous.get("_edited"):
                    continue
                if previous["_expires"] and date.fromisoformat(previous["_expires"]) < today:
                    continue
                _inherit_followup(previous, item)
            present = {r["id"] for r in items}
            items.extend(
                r
                for key, r in old.items()
                if key not in present
                and r.get("_registry")
                and r["company"] == customer_name.strip()
            )
            if len(items) > MAX_ITEMS:
                raise LedgerError("合并工商记录后超过 5000 条，请分批扫描。")
            state = {
                "customer_id": customer_id,
                "items": items,
                "issues": issues,
                "scanned": len(tables["客户"]),
            }
            if "_collections" in snapshot:
                state["_collections"] = snapshot["_collections"]
            result = self._present(state, today)
            atomic_json(self._path(customer_id), state)
            return result

    def follow(
        self,
        item_id: str,
        status: str,
        note: str = "",
        next_date: str = "",
        owner: str = "",
        *,
        customer_id: str = "",
    ) -> dict[str, Any]:
        today = _today()
        date_value = date_field(next_date)
        if len(note) > 512 or len(owner) > 128:
            raise LedgerError("备注限 512 字，负责人限 128 字。")
        if status == "暂停" and (not date_value or date_value <= today.isoformat()):
            raise LedgerError("暂停时请填写今天之后的恢复日期。")
        with content_lock(self._root):
            state = self._load(customer_id)
            visible = self._present(state, today)["items"]
            if not any(r["id"] == item_id for r in visible):
                raise KeyError("未找到可跟进的事项。")
            item = next(i for i in state["items"] if i["id"] == item_id)
            review = item["kind"] == "review"
            if status not in (REVIEWS if review else STAGES):
                raise LedgerError("请为当前事项选择有效状态。")
            person = owner.strip() or item["owner"]
            if review and status != "待复核" and not reviewer(person):
                raise LedgerError("请填写专业复核负责人。")
            item.setdefault("_original", item["status"])
            item.update(
                status=status,
                note=note.strip(),
                next_date=date_value,
                owner=person,
                updated_at=int(time.time()),
                _edited=True,
            )
            result = self._present(state, today)
            atomic_json(self._path(customer_id), state)
            return result


def _inherit_followup(previous: Item, current: Item) -> None:
    # An externally revised review must supersede a previous local decision.
    if current["kind"] == "review" and previous.get("_original") != current["status"]:
        return
    for key in ("owner", "next_date", "note", "updated_at", "_edited", "status", "_original"):
        if key in previous:
            current[key] = previous[key]
