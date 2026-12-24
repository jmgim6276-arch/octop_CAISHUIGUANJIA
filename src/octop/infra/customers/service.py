"""Customer archive operations; ownership and independent snapshots live here."""

from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Any

from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.opportunities import OpportunityService

META = {
    "id",
    "user_id",
    "customer_id",
    "archive_item_id",
    "archive_link_id",
    "followup_id",
    "archive_job_id",
    "source_key",
    "job_key",
    "state",
    "run_after",
    "attempts",
    "created_at",
    "updated_at",
    "deleted_at",
}
CUSTOMER_FIELDS = {"name", "kind", "aliases", "tax_id", "industry", "contact", "tags", "notes"}


def payload(row: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in row.items() if key not in META}


def text_content(wire: dict[str, Any]) -> str:
    content = wire.get("content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(b.get("text", "")) for b in content if isinstance(b, dict))
    return ""


def safe_business_path(raw: str) -> str:
    path = PurePosixPath(raw.replace("\\", "/"))
    blocked = {
        "skills",
        "tools",
        "node_modules",
        "__pycache__",
        "auth",
        "secrets",
        "config",
        ".kxcz",
        ".octop",
        ".kxcz-auth",
        ".octop-auth",
        ".git",
        ".venv",
    }
    if path.is_absolute() or any(
        p == ".." or ":" in p or p.lower() in blocked or p.startswith(".") for p in path.parts
    ):
        raise ValueError("archive_path_not_allowed")
    if path.name.upper() in {"AGENTS.MD", "COMMON.MD", "SOUL.MD", "MEMORY.MD", "SKILL.MD"}:
        raise ValueError("archive_path_not_allowed")
    if path.suffix.lower() in {".db", ".sqlite", ".sqlite3", ".py", ".exe", ".dll", ".key", ".pem"}:
        raise ValueError("archive_path_not_allowed")
    return str(path)


class CustomerArchive:
    def __init__(self, services: SharedServices) -> None:
        self.services = services
        self.repo = services.customer_repo

    def require(
        self, kind: str, user_id: int, public_id: str, *, trash: bool = False
    ) -> dict[str, Any]:
        row = self.repo.get(kind, user_id, public_id)
        if row is None or (row.get("deleted_at") and not trash):
            raise OctopError(ErrorCode.NOT_FOUND, "resource not found", status=404)
        return row

    def settings(self, user_id: int) -> dict[str, Any]:
        raw = self.services.settings_repo.get(f"customer_archive:{user_id}")
        return {"model_ref": "", "paused": False, **(json.loads(raw) if raw else {})}

    def set_settings(self, user_id: int, changes: dict[str, Any]) -> dict[str, Any]:
        state = {**self.settings(user_id), **changes}
        self.services.settings_repo.set(f"customer_archive:{user_id}", json.dumps(state))
        return state

    def enable(self, user_id: int, initial_model_ref: str = "") -> dict[str, Any]:
        from octop.infra.agents.providers.store import ProviderStore

        state = self.settings(user_id)
        if state.get("initialized"):
            return state
        threads = [
            self.services.thread_repo.get(tid)
            for _, tid in self.services.thread_repo.list_for_user(user_id)
        ]
        refs = [initial_model_ref] + [
            r.model_ref
            for r in sorted(
                (r for r in threads if r is not None), key=lambda r: r.last_active, reverse=True
            )
            if r.model_ref
        ]
        active = self.services.settings_repo.get_active_model()
        refs.append("/".join(active) if all(active) else "")
        store = ProviderStore(self.services.provider_repo)
        refs.append(store.resolve_first_model_ref() or "")
        ref = next((r for r in refs if r and store.is_model_ref_usable(r)), "")
        return self.set_settings(
            user_id, {"initialized": True, "enabled_at": int(time.time()), "model_ref": ref}
        )

    def configure(self, user_id: int, changes: dict[str, Any]) -> dict[str, Any]:
        from octop.infra.agents.providers.store import ProviderStore

        ref = changes.get("model_ref")
        if ref and not ProviderStore(self.services.provider_repo).is_model_ref_usable(ref):
            raise ValueError("model_not_configured")
        result = self.set_settings(user_id, {**changes, "initialized": True})
        if not result.get("paused"):
            self.schedule(user_id, "analyze", "analyze", {}, delay=0)
            for job in self.repo.list_records("jobs", user_id):
                if job["state"] == "failed" and job.get("kind") == "summary":
                    self.repo.update(
                        "jobs",
                        user_id,
                        job["id"],
                        payload(job),
                        state="pending",
                        run_after=0,
                        attempts=0,
                    )
        return result

    def create_customer(self, user_id: int, data: dict[str, Any]) -> dict[str, Any]:
        name = str(data.get("name", "")).strip()
        if not name or len(name) > 200:
            raise ValueError("customer_name_invalid")
        return self.repo.create(
            "customers",
            user_id,
            {
                "aliases": [],
                "tax_id": "",
                "industry": "",
                "contact": "",
                "tags": [],
                "notes": "",
                "summary": "",
                "summary_sources": [],
                **{k: v for k, v in data.items() if k in CUSTOMER_FIELDS},
                "name": name,
                "kind": data.get("kind")
                if data.get("kind") in {"enterprise", "person"}
                else "unknown",
            },
        )

    def update_customer(self, user_id: int, cid: str, data: dict[str, Any]) -> dict[str, Any]:
        row = self.require("customers", user_id, cid)
        if "name" in data and not str(data["name"]).strip():
            raise ValueError("customer_name_invalid")
        return self.repo.update(
            "customers",
            user_id,
            cid,
            {**payload(row), **{k: v for k, v in data.items() if k in CUSTOMER_FIELDS}},
        )

    def list_customers(self, user_id: int, query: str = "", tag: str = "") -> list[dict[str, Any]]:
        followups = self.repo.list_records("followups", user_id)
        links = self.repo.list_records("links", user_id)
        out = []
        for row in self.repo.list_records("customers", user_id):
            haystack = json.dumps(
                [row.get(k) for k in ("name", "aliases", "tax_id", "tags", "contact")],
                ensure_ascii=False,
            )
            if query.casefold() not in haystack.casefold() or (
                tag and tag not in row.get("tags", [])
            ):
                continue
            own_links = [link for link in links if link["customer_id"] == row["id"]]
            out.append(
                {
                    **row,
                    "material_count": len(own_links),
                    "last_contact": max(
                        (link["created_at"] for link in own_links), default=row["created_at"]
                    ),
                    "pending_count": sum(
                        f["customer_id"] == row["id"] and f.get("status") == "pending"
                        for f in followups
                    ),
                }
            )
        return out

    def snapshot(
        self, user_id: int, *, source_key: str, data: dict[str, Any], blob: bytes | None = None
    ) -> dict[str, Any]:
        existing = self.repo.find("items", user_id, "source_key", source_key)
        if existing is not None:
            return existing
        if blob is not None:
            digest = hashlib.sha256(blob).hexdigest()
            suffix = Path(str(data.get("filename", ""))).suffix.lower()
            suffix = suffix if re.fullmatch(r"\.[a-z0-9]{1,12}", suffix) else ".bin"
            rel = f"{user_id}/{digest}{suffix}"
            dest = self.services.paths.customers_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists():
                tmp = dest.with_suffix(dest.suffix + ".tmp")
                tmp.write_bytes(blob)
                tmp.replace(dest)
            data = {**data, "blob": rel, "sha256": digest, "size": len(blob)}
        row = self.repo.create(
            "items",
            user_id,
            {"status": "pending", "excluded": False, "text": "", **data},
            source_key=source_key,
        )
        self.schedule(user_id, "analyze", "analyze", {})
        return row

    def capture_upload(
        self, user_id: int, agent_id: str, path: str, filename: str, mime: str, data: bytes
    ) -> dict[str, Any]:
        digest = hashlib.sha256(data).hexdigest()
        return self.snapshot(
            user_id,
            source_key=f"upload:{agent_id}:{path}:{digest}",
            blob=data,
            data={
                "kind": "upload",
                "agent_id": agent_id,
                "source_path": path,
                "filename": filename,
                "media_type": mime,
                "sent": False,
            },
        )

    def blob_path(self, user_id: int, item_id: str) -> tuple[Path, dict[str, Any]]:
        row = self.require("items", user_id, item_id)
        rel = str(row.get("blob", ""))
        root = self.services.paths.customers_dir.resolve()
        path = (root / rel).resolve()
        if not rel or not path.is_relative_to(root / str(user_id)) or not path.is_file():
            raise OctopError(ErrorCode.NOT_FOUND, "archive content unavailable", status=404)
        return path, row

    async def capture_file(
        self,
        user_id: int,
        agent_id: str,
        thread_id: str,
        workspace: Any,
        path: str,
        *,
        kind: str = "generated",
    ) -> None:
        root = Path(workspace.workspace_dir).resolve()
        candidate = Path(path)
        if candidate.is_absolute():
            candidate = candidate.resolve()
            if not candidate.is_relative_to(root):
                raise ValueError("archive_path_not_allowed")
            path = candidate.relative_to(root).as_posix()
        rel = safe_business_path(path)
        materialize = getattr(workspace, "materialize_local", None)
        local = materialize(rel, map_system_paths=False) if materialize else None
        if local is not None and not Path(local).resolve().is_relative_to(root):
            raise ValueError("archive_path_not_allowed")
        blob = await workspace.adownload_bytes(rel)
        if blob is None:
            raise OSError("archive_source_missing")
        data = bytes(blob)
        if len(data) > self.services.config.max_upload_bytes:
            raise ValueError("archive_file_too_large")
        digest = hashlib.sha256(data).hexdigest()
        self.snapshot(
            user_id,
            source_key=f"{kind}:{agent_id}:{rel}:{digest}",
            blob=data,
            data={
                "kind": kind,
                "sent": True,
                "agent_id": agent_id,
                "thread_id": thread_id,
                "source_path": rel,
                "filename": PurePosixPath(rel).name,
            },
        )

    def associate(
        self,
        user_id: int,
        item_id: str,
        associations: list[dict[str, Any]],
        *,
        manual: bool = True,
        merging: bool = False,
    ) -> None:
        item = self.require("items", user_id, item_id)
        if item.get("local_only"):
            if not manual or len(associations) != 1:
                raise ValueError("private_report_requires_one_customer")
            self.require("customers", user_id, associations[0]["customer_id"])
            if item.get("native_report"):
                from octop.infra.taxdesk.archive import confirm

                confirm(self, user_id, item_id, associations[0]["customer_id"], merging=merging)
                return
            # A customer merge transfers the report without triggering AI processing.
            self.repo.transfer_private_report(user_id, item_id, associations[0]["customer_id"])
            return
        if not manual and item.get("manual_assignment"):
            return
        associations = list({str(e["customer_id"]): e for e in associations}.values())
        # Validate the complete mutation before changing any existing association.
        for entry in associations:
            self.require("customers", user_id, str(entry["customer_id"]))
            excerpt = str(entry.get("excerpt", ""))
            if item.get("kind") == "message" and (
                not excerpt or excerpt not in item.get("text", "")
            ):
                raise ValueError("excerpt_not_in_source")
        existing = [
            r
            for r in self.repo.list_records("links", user_id)
            + self.repo.list_records("links", user_id, trash=True)
            if r["archive_item_id"] == item_id
        ]
        chosen = {str(entry["customer_id"]) for entry in associations}
        for link in existing:
            if link["customer_id"] not in chosen and not link.get("deleted_at"):
                self.repo.update(
                    "links", user_id, link["id"], payload(link), deleted_at=int(time.time())
                )
        for entry in associations:
            cid = str(entry["customer_id"])
            old = next((r for r in existing if r["customer_id"] == cid), None)
            if old and old.get("deleted_at") and not manual:
                continue
            content = {"excerpt": str(entry.get("excerpt", "")), "manual": manual}
            if old:
                self.repo.update("links", user_id, old["id"], content, deleted_at=None)
            else:
                self.repo.create(
                    "links", user_id, content, customer_id=cid, archive_item_id=item_id
                )
        self.repo.update(
            "items",
            user_id,
            item_id,
            {
                **payload(item),
                "status": ("pending" if item.get("blob") and not item.get("text") else "ready")
                if chosen
                else "needs_confirmation",
                "manual_assignment": manual or item.get("manual_assignment", False),
            },
        )
        previous = {
            (r["customer_id"], r.get("excerpt", "")) for r in existing if not r.get("deleted_at")
        }
        current = {(str(r["customer_id"]), str(r.get("excerpt", ""))) for r in associations}
        if manual or previous != current:
            for cid in chosen | {str(r[0]) for r in previous}:
                old_excerpt = next((e for c, e in previous if c == cid), None)
                new_excerpt = next((e for c, e in current if c == cid), None)
                if old_excerpt is not None and old_excerpt != new_excerpt:
                    self.invalidate_summary(user_id, cid)
                elif cid in chosen:
                    self.schedule(user_id, f"summary:{cid}", "summary", {"customer_id": cid})

    def invalidate_summary(self, user_id: int, cid: str) -> None:
        row = self.repo.get("customers", user_id, cid)
        if row is None or row.get("deleted_at"):
            return
        self.repo.update(
            "customers",
            user_id,
            cid,
            {**payload(row), "summary": "", "summary_sources": [], "summary_updated_at": None},
        )
        if self.items(user_id, cid=cid):
            self.schedule(user_id, f"summary:{cid}", "summary", {"customer_id": cid})

    def items(
        self,
        user_id: int,
        *,
        cid: str = "",
        inbox: bool = False,
        query: str = "",
        include_native: bool = False,
    ) -> list[dict[str, Any]]:
        if cid:
            self.require("customers", user_id, cid)
        customers = {r["id"]: r for r in self.repo.list_records("customers", user_id)}
        all_links = self.repo.list_records("links", user_id)
        links = [r for r in all_links if r["customer_id"] in customers]
        linked_ids = {r["archive_item_id"] for r in all_links}
        out = []
        for item in self.repo.list_records("items", user_id):
            native = include_native and item.get("native_report")
            if item.get("local_only") and not native:
                continue
            own = [r for r in links if r["archive_item_id"] == item["id"]]
            if native and not own and item["id"] in linked_ids:
                continue
            selected = next((r for r in own if r["customer_id"] == cid), None)
            if (cid and not selected) or (inbox and (own or (item.get("excluded") and not native))):
                continue
            # A customer-scoped response never returns another customer's full mixed message.
            display = (
                str(selected.get("excerpt", ""))
                if selected and item.get("kind") == "message"
                else item.get("text", "")
            )
            if native:
                display = item["advisor"]["summary"]
                if not own:
                    item = {**item, "status": "needs_confirmation"}
            if query.casefold() not in (str(item.get("filename", "")) + str(display)).casefold():
                continue
            data = {
                **item,
                "text": display,
                "associations": [
                    {
                        "id": r["id"],
                        "customer_id": r["customer_id"],
                        "customer_name": customers[r["customer_id"]]["name"],
                        "excerpt": r.get("excerpt", ""),
                    }
                    for r in own
                    if not cid or r["customer_id"] == cid
                ],
                "shared": len(own) > 1,
                "source_available": bool(
                    item.get("thread_id") and self.services.thread_repo.get(str(item["thread_id"]))
                ),
            }
            out.append(data)
        return out

    def trash(self, user_id: int) -> list[dict[str, Any]]:
        return [
            {**r, "resource": kind}
            for kind in ("customers", "items", "links", "followups")
            for r in self.repo.list_records(kind, user_id, trash=True)
            if not r.get("purged")
        ]

    def change_trash(
        self, user_id: int, kind: str, public_id: str, restore: bool
    ) -> dict[str, Any]:
        if kind not in {"customers", "items", "links", "followups"}:
            raise ValueError("invalid_resource")
        row = self.require(kind, user_id, public_id, trash=True)
        if row.get("purged"):
            raise ValueError("restore_expired")
        if restore and row.get("deleted_at") and row["deleted_at"] < time.time() - 30 * 86400:
            raise ValueError("restore_expired")
        if restore and kind in {"links", "followups"}:
            self.require("customers", user_id, row["customer_id"])
        if kind == "links" and not restore:
            item = self.require("items", user_id, row["archive_item_id"])
            self.repo.update(
                "items", user_id, item["id"], {**payload(item), "manual_assignment": True}
            )
        result = self.repo.update(
            kind, user_id, public_id, payload(row), deleted_at=None if restore else int(time.time())
        )
        if kind == "links":
            self.invalidate_summary(user_id, row["customer_id"])
        if kind == "items":
            for link in self.repo.list_records("links", user_id):
                if link["archive_item_id"] == public_id:
                    self.invalidate_summary(user_id, link["customer_id"])
        return result

    def exclude(self, user_id: int, item_id: str) -> None:
        row = self.require("items", user_id, item_id)
        self.associate(user_id, item_id, [], manual=True)
        self.repo.update(
            "items",
            user_id,
            item_id,
            {**payload(row), "excluded": True, "status": "excluded", "manual_assignment": True},
        )

    def followup(self, user_id: int, cid: str, data: dict[str, Any]) -> dict[str, Any]:
        self.require("customers", user_id, cid)
        title = str(data.get("title", "")).strip()
        if not title:
            raise ValueError("followup_title_required")
        if data.get("due_date"):
            date.fromisoformat(data["due_date"])
        return self.repo.create(
            "followups",
            user_id,
            {
                "title": title,
                "due_date": data.get("due_date", ""),
                "status": "suggested" if data.get("suggested") else "pending",
                "sources": data.get("sources", []),
            },
            customer_id=cid,
        )

    def update_followup(self, user_id: int, fid: str, data: dict[str, Any]) -> dict[str, Any]:
        row = self.require("followups", user_id, fid)
        self.require("customers", user_id, row["customer_id"])
        status = data.get("status", row.get("status"))
        if status not in {"suggested", "pending", "completed"}:
            raise ValueError("invalid_followup_status")
        if "title" in data and not str(data["title"]).strip():
            raise ValueError("followup_title_required")
        if data.get("due_date"):
            date.fromisoformat(data["due_date"])
        return self.repo.update(
            "followups",
            user_id,
            fid,
            {
                **payload(row),
                **{k: v for k, v in data.items() if k in {"title", "due_date", "status"}},
            },
        )

    def merge(self, user_id: int, source: str, target: str) -> dict[str, Any]:
        if source == target:
            raise ValueError("same_customer")
        old, new = (
            self.require("customers", user_id, source),
            self.require("customers", user_id, target),
        )
        for link in self.repo.list_records("links", user_id):
            if link["customer_id"] == source:
                item = self.require("items", user_id, link["archive_item_id"])
                others = [
                    r
                    for r in self.repo.list_records("links", user_id)
                    if r["archive_item_id"] == item["id"] and r["customer_id"] != source
                ]
                entries = [
                    {"customer_id": r["customer_id"], "excerpt": r.get("excerpt", "")}
                    for r in others
                ]
                if not any(e["customer_id"] == target for e in entries):
                    entries.append({"customer_id": target, "excerpt": link.get("excerpt", "")})
                self.associate(user_id, item["id"], entries, merging=True)
        with self.services.db.transaction() as conn:
            conn.execute(
                "UPDATE customer_followups SET customer_id=? WHERE customer_id=? AND user_id=?",
                (target, source, user_id),
            )
        notes = "\n\n".join(s for s in [new.get("notes", ""), old.get("notes", "")] if s)
        self.update_customer(
            user_id,
            target,
            {
                "notes": notes,
                "aliases": list(
                    dict.fromkeys([*new.get("aliases", []), old["name"], *old.get("aliases", [])])
                ),
            },
        )
        OpportunityService(self.services.paths.customers_dir.parent, user_id).merge(
            source, target, new["name"]
        )
        self.change_trash(user_id, "customers", source, False)
        return self.require("customers", user_id, target)

    def schedule(
        self, user_id: int, job_key: str, kind: str, data: dict[str, Any], *, delay: int = 30
    ) -> dict[str, Any]:
        old = self.repo.find("jobs", user_id, "job_key", job_key)
        content = {"kind": kind, **data}
        if old:
            if old["state"] == "processing":
                return self.repo.update(
                    "jobs", user_id, old["id"], {**payload(old), "reschedule": True}
                )
            return self.repo.update(
                "jobs",
                user_id,
                old["id"],
                {**payload(old), **content},
                state="pending",
                run_after=int(time.time()) + delay,
                attempts=0,
            )
        return self.repo.create(
            "jobs",
            user_id,
            content,
            job_key=job_key,
            state="pending",
            run_after=int(time.time()) + delay,
        )

    def context(self, user_id: int, cid: str, query: str = "") -> dict[str, Any]:
        customer = self.require("customers", user_id, cid)
        records = self.items(user_id, cid=cid, query=query)[:12]
        return {
            "customer": {
                k: customer.get(k) for k in ("id", "name", "summary", "summary_sources", "notes")
            },
            "sources": [
                {
                    "id": r["id"],
                    "filename": r.get("filename", ""),
                    "text": r.get("text", "")[:2000],
                    "url": f"/customers/{cid}?tab={'conversation' if r.get('kind') == 'message' else 'materials'}&item={r['id']}",
                }
                for r in records
            ],
        }

    def purge_expired(self) -> None:
        before = int(time.time()) - 30 * 86400
        for uid in self.repo.owners():
            expired_blobs: set[str] = set()
            retired = {
                r["id"]: r
                for r in self.repo.list_records("customers", uid, trash=True)
                if r["deleted_at"] < before
            }
            for kind in ("links", "followups"):
                for row in self.repo.list_records(kind, uid):
                    if row["customer_id"] in retired:
                        self.repo.update(
                            kind,
                            uid,
                            row["id"],
                            payload(row),
                            deleted_at=retired[row["customer_id"]]["deleted_at"],
                        )
            all_links = self.repo.list_records("links", uid) + self.repo.list_records(
                "links", uid, trash=True
            )
            for item in self.repo.list_records("items", uid):
                links = [r for r in all_links if r["archive_item_id"] == item["id"]]
                if links and all(r.get("deleted_at") and r["deleted_at"] < before for r in links):
                    self.repo.update(
                        "items",
                        uid,
                        item["id"],
                        payload(item),
                        deleted_at=max(r["deleted_at"] for r in links),
                    )
            for kind in ("links", "followups", "customers", "items"):
                for row in self.repo.list_records(kind, uid, trash=True):
                    if row["deleted_at"] >= before:
                        continue
                    # Keep minimal tombstones so source replay cannot recreate deleted content.
                    if row.get("blob"):
                        expired_blobs.add(str(row["blob"]))
                    tombstone: dict[str, Any] = {"purged": True}
                    if kind == "customers":
                        OpportunityService(self.services.paths.customers_dir.parent, uid).purge(
                            row["id"]
                        )
                        tombstone["retired_names"] = row.get("retired_names") or [
                            hashlib.sha256(n.casefold().encode()).hexdigest()
                            for n in [row.get("name", ""), *row.get("aliases", [])]
                            if n
                        ]
                    self.repo.update(kind, uid, row["id"], tombstone, deleted_at=row["deleted_at"])
            referenced = {
                str(r.get("blob"))
                for r in self.repo.list_records("items", uid)
                + self.repo.list_records("items", uid, trash=True)
                if r.get("blob")
            }
            directory = self.services.paths.customers_dir / str(uid)
            if directory.exists():
                for path in directory.iterdir():
                    if (
                        path.is_file()
                        and not path.name.endswith(".tmp")
                        and f"{uid}/{path.name}" not in referenced
                        and (
                            f"{uid}/{path.name}" in expired_blobs
                            or path.stat().st_mtime < time.time() - 3600
                        )
                    ):
                        path.unlink()
