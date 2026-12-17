"""Bailian audit logs only. No prompt, response, credential or raw log persistence."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Anchor(BaseModel):
    """An operator-attested cumulative reading just before the first covered second."""

    model_config = ConfigDict(extra="forbid", strict=True)
    since: int = Field(gt=0)
    tokens: int = Field(ge=0)
    managed_only: bool


class LogSource(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    project: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")
    logstore: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{1,61}[a-z0-9]$")
    workspace: str = Field(pattern=r"^[a-zA-Z0-9-]{1,63}$")
    retention_days: int = Field(ge=3)
    keys: dict[str, Anchor] = Field(min_length=1)


@dataclass(frozen=True)
class Usage:
    snapshot: str
    customer_total: int
    total: int
    probes: int
    last_customer_ms: int
    last_start_ms: int


def _number(value: Any) -> int:
    if not re.fullmatch("[0-9]+", str(value)):
        raise ValueError("missing_audit_number")
    return int(value)


def _nested(row: dict[str, Any], parent: str, field: str) -> Any:
    if f"{parent}.{field}" in row:
        return row[f"{parent}.{field}"]
    obj = row.get(parent) or {}
    if isinstance(obj, str):
        obj = json.loads(obj)
    return obj.get(field)


class AuditReader:
    def __init__(self, source: LogSource, client: Any) -> None:
        self.source = source
        self.client = client

    def read(self, key_id: str, now: int, marker: str = "", *, until: int | None = None) -> Usage:
        anchor = self.source.keys[key_id]
        if not anchor.managed_only or not re.fullmatch("[A-Za-z0-9_-]{1,100}", key_id):
            raise ValueError("unmanaged_key")
        if not 0 < now - anchor.since < self.source.retention_days * 86400 - 3600:
            raise ValueError("audit_coverage_expired")
        rows: dict[str, tuple[int, int, int, bool]] = {}
        ranges = [(anchor.since, until or now)]
        # Half-open time ranges avoid unstable offsets while SLS is ingesting logs.
        while ranges:
            start, end = ranges.pop()
            response = self.client.get_log(
                self.source.project,
                self.source.logstore,
                start,
                end,
                query=f'apikey_id: "{key_id}" AND workspace_id: "{self.source.workspace}"',
                size=100,
            )
            if not response.is_completed():
                raise ValueError("audit_partial_query")
            logs = response.get_logs()
            if len(logs) >= 100 or response.get_count() > len(logs):
                if end - start <= 1:
                    raise ValueError("audit_truncated")
                mid = (start + end) // 2
                ranges.extend([(mid, end), (start, mid)])
                continue
            for log in logs:
                row = log.get_contents()
                if str(row["apikey_id"]) != key_id or row["workspace_id"] != self.source.workspace:
                    raise ValueError("audit_identity_mismatch")
                rid = row["request_id"]
                if not isinstance(rid, str) or not rid.strip():
                    raise ValueError("audit_id_missing")
                tokens = _number(_nested(row, "usage", "total_tokens"))
                began = _number(row["start_unix_timestamp"])
                ended = began + _number(row["duration"])
                # SLS partitions by the event second, not necessarily the request start.
                if not start <= log.get_time() < end or began <= 0 or ended > now * 1000:
                    raise ValueError("audit_time_mismatch")
                check = bool(marker) and _nested(row, "extras", "custom_data") == marker
                if check and (_number(row["status_code"]) != 200 or tokens == 0):
                    raise ValueError("audit_probe_failed")
                entry = (began, ended, tokens, check)
                if rows.setdefault(rid, entry) != entry:
                    raise ValueError("audit_duplicate_conflict")
        total = anchor.tokens + sum(item[2] for item in rows.values())
        probes = [item[2] for item in rows.values() if item[3]]
        last = max((item[1] for item in rows.values() if not item[3]), default=0)
        fingerprint = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
        started = max((item[0] for item in rows.values() if not item[3]), default=0)
        return Usage(fingerprint, total - sum(probes), total, len(probes), last, started)
