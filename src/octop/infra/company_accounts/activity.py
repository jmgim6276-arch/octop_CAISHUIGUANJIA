"""One process-wide task count per local company identity, shared by runtime clients."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from octop.infra.errors import OctopError

Reporter = Callable[[int], Awaitable[None]]


@dataclass
class _Activity:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    count: int = 0
    heartbeat: asyncio.Task[None] | None = None


class CompanyTaskActivity:
    def __init__(self, *, interval: float = 20) -> None:
        self.interval = interval
        self._users: dict[tuple[str, int], _Activity] = {}

    async def _heartbeat(self, state: _Activity, report: Reporter) -> None:
        while True:
            await asyncio.sleep(self.interval)
            async with state.lock:
                if not state.count:
                    return
                # Loss of contact makes this device unknown at the authority.
                # Existing work may finish; never replay or cancel it here.
                with contextlib.suppress(OctopError):
                    await report(state.count)

    async def report_current(self, authority: str, user_id: int, report: Reporter) -> None:
        state = self._users.setdefault((authority, user_id), _Activity())
        async with state.lock:
            await report(state.count)

    @asynccontextmanager
    async def track(self, authority: str, user_id: int, report: Reporter) -> AsyncIterator[None]:
        state = self._users.setdefault((authority, user_id), _Activity())
        async with state.lock:
            # Admission must succeed before execution; failed starts do not count.
            await report(state.count + 1)
            state.count += 1
            if state.heartbeat is None or state.heartbeat.done():
                state.heartbeat = asyncio.create_task(self._heartbeat(state, report))
        try:
            yield
        finally:
            heartbeat = None
            async with state.lock:
                state.count -= 1
                if state.count == 0:
                    heartbeat, state.heartbeat = state.heartbeat, None
                    if heartbeat:
                        heartbeat.cancel()
                with contextlib.suppress(OctopError):
                    await report(state.count)
            if heartbeat:
                with contextlib.suppress(asyncio.CancelledError):
                    await heartbeat
