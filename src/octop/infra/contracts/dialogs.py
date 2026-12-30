"""Account-private contract conversations. A document link never owns the document."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from octop.infra.content.catalog import ContentError
from octop.infra.content.storage import atomic_json, content_lock
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.utils.ulid import new_ulid

from .service import _ID, ContractService, Record, _error


class DialogService:
    def __init__(self, contracts: ContractService):
        self.contracts = contracts
        self.root = contracts.root.with_name("contract-dialogs")
        if self.root.resolve() != self.root:
            raise _error("not_found")

    @contextmanager
    def _write(self) -> Iterator[None]:
        try:
            with content_lock(self.root):
                yield
        except ContentError as exc:
            raise _error("stale_version", 409) from exc

    def _path(self, key: str) -> Path:
        path = self.root / f"{key}.json"
        if not _ID.fullmatch(key) or path.resolve() != path:
            raise _error("not_found")
        return path

    def _read(self, key: str) -> Record:
        try:
            dialog: Record = json.loads(self._path(key).read_bytes())
        except (FileNotFoundError, ValueError) as exc:
            raise _error("not_found") from exc
        if dialog.pop("owner") != self.contracts.uid or dialog["id"] != key:
            raise _error("not_found")
        self.contracts._customer(dialog["customer_id"])
        if dialog["record_id"]:
            try:
                record = self.contracts._record(dialog["record_id"])
                if record["customer_id"] != dialog["customer_id"]:
                    raise _error("not_found")
            except OctopError as exc:
                if exc.code != ErrorCode.NOT_FOUND:
                    raise
                dialog["record_id"] = ""
        return dialog

    def _save(self, dialog: Record) -> Record:
        dialog["updated_at"] = datetime.now(UTC).isoformat()
        atomic_json(self._path(dialog["id"]), {**dialog, "owner": self.contracts.uid})
        return dialog

    def history(self) -> list[Record]:
        result = []
        for path in self.root.glob("*.json"):
            try:
                result.append(self._read(path.stem))
            except OctopError as exc:
                if exc.code != ErrorCode.NOT_FOUND:
                    raise
        return sorted(result, key=lambda d: (d["updated_at"], d["id"]), reverse=True)

    def add_turn(self, turn: Record, key: str | None = None) -> Record:
        text = turn["text"].strip()
        file = (turn.get("file") or "").strip()
        if not text and not file:
            raise _error("invalid_change")
        with self._write():
            if key is None:
                self.contracts._customer(turn["customer_id"])
                dialog: Record = {
                    "id": new_ulid(),
                    "title": " ".join((text or file).split())[:48],
                    "customer_id": turn["customer_id"],
                    "record_id": "",
                    "turns": [],
                }
            else:
                dialog = self._read(key)
                if dialog["customer_id"] != turn["customer_id"]:
                    if dialog["customer_id"] or dialog["record_id"]:
                        raise _error("invalid_change")
                    self.contracts._customer(turn["customer_id"])
                    dialog["customer_id"] = turn["customer_id"]
            dialog["stance"] = turn["stance"]
            dialog["mode"] = turn["mode"]
            message = {"text": text, "reply": turn["reply"]}
            if turn.get("template_id") and turn["reply"] == "otherTask" and not file:
                message["template_id"] = turn["template_id"]
            if file:
                message["file"] = file
            dialog["turns"].append(message)
            return self._save(dialog)

    def bind(self, key: str, record_id: str) -> Record:
        with self._write(), content_lock(self.contracts.root):
            dialog = self._read(key)
            if dialog["record_id"]:
                if dialog["record_id"] != record_id:
                    raise _error("invalid_change")
                return dialog
            record = self.contracts._record(record_id)
            if dialog["customer_id"] and dialog["customer_id"] != record["customer_id"]:
                raise _error("not_found")
            dialog["customer_id"] = record["customer_id"]
            dialog["record_id"] = record_id
            return self._save(dialog)

    def delete(self, key: str) -> None:
        with self._write():
            self._read(key)
            self._path(key).unlink()
