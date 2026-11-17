"""Aliyun temporary credential primitive; callers must authorize the customer first.

No permanent credential persistence, customer transport, or automatic model retry
belongs here. This primitive is not yet wired into the customer application.
"""

from __future__ import annotations

import math
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime

import httpx


class TokenIssueError(Exception):
    """Sanitized internal failure. Never attach upstream bodies or credentials."""

    def __init__(self, message: str, *, timing: dict[str, float] | None = None) -> None:
        super().__init__(message)
        self.timing = timing or {}


@dataclass(frozen=True)
class TemporaryCredential:
    token: str = field(repr=False)
    expires_at: int


def workspace_origin(workspace: str, region: str = "cn-beijing") -> str:
    """Construct an allowlisted host rather than accepting a credential sink URL."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,62}", workspace):
        raise ValueError("invalid workspace")
    if region not in {"cn-beijing", "ap-southeast-1", "us-east-1", "cn-hongkong"}:
        raise ValueError("unsupported region")
    return f"https://{workspace}.{region}.maas.aliyuncs.com"


async def issue_temporary_credential(
    client: httpx.AsyncClient,
    *,
    workspace: str,
    mother_key: str,
    entitlement_expires_at: float,
    region: str = "cn-beijing",
    ttl_seconds: int = 300,
    clock: Callable[[], float] = time.time,
) -> TemporaryCredential:
    """Limit TTL to the entitlement with a five-second network/clock margin.

    Authorization and membership checks must happen at each issuance. An already
    issued token cannot be revoked here, and in-flight requests may outlive it.
    A bad/late upstream response is discarded, never extended or retried.
    """
    origin = workspace_origin(workspace, region)
    now = clock()
    if (
        isinstance(ttl_seconds, bool)
        or not isinstance(ttl_seconds, int)
        or not 1 <= ttl_seconds <= 1800
        or not math.isfinite(entitlement_expires_at)
        or not math.isfinite(now)
        or not mother_key.strip()
    ):
        raise TokenIssueError("invalid issuance configuration")
    ttl = min(ttl_seconds, math.floor(entitlement_expires_at - now - 5))
    if ttl < 1:
        raise TokenIssueError("entitlement expires too soon")
    try:
        response = await client.post(
            f"{origin}/api/v1/tokens",
            params={"expire_in_seconds": ttl},
            headers={"Authorization": f"Bearer {mother_key}"},
            follow_redirects=False,
            timeout=20,
        )
    except httpx.HTTPError:
        raise TokenIssueError("temporary credential service unavailable") from None
    if response.status_code != 200:
        raise TokenIssueError(f"temporary credential service HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError:
        raise TokenIssueError("invalid temporary credential response") from None
    if not isinstance(payload, dict):
        raise TokenIssueError("invalid temporary credential response")
    token = payload.get("token")
    expires_at = payload.get("expires_at")
    if (
        not isinstance(token, str)
        or not token.startswith("st-")
        or len(token) <= 3
        or any(char.isspace() for char in token)
        or isinstance(expires_at, bool)
        or not isinstance(expires_at, int)
    ):
        raise TokenIssueError("invalid temporary credential response")
    received_at = clock()
    reason = None
    if expires_at <= received_at:
        reason = "credential already expired at receipt"
    elif expires_at > entitlement_expires_at:
        reason = "credential outlives entitlement"
    elif expires_at > received_at + ttl + 5:
        reason = "credential exceeds requested TTL tolerance"
    if reason:
        timing = {
            "requested_ttl_seconds": float(ttl),
            "local_request_at": now,
            "local_received_at": received_at,
            "returned_expires_at": float(expires_at),
            "entitlement_expires_at": entitlement_expires_at,
            "remaining_seconds_at_receipt": expires_at - received_at,
        }
        try:
            server_date = parsedate_to_datetime(response.headers.get("date", ""))
            if server_date.tzinfo is not None:
                timing["server_date_at"] = server_date.timestamp()
                timing["server_minus_local_seconds"] = server_date.timestamp() - received_at
        except (ValueError, TypeError, OverflowError):
            pass
        raise TokenIssueError(reason, timing=timing)
    return TemporaryCredential(token=token, expires_at=expires_at)
