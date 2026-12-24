"""Keep a resumed graph alive when the browser drops its SSE connection."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

# Use the actual store identity so separate app instances cannot cancel one another.
_Key = tuple[int, int, str, str, str]
_running: dict[_Key, asyncio.Task[None]] = {}


def resuming(store: Any, user_id: int, agent_id: str, thread_id: str) -> bool:
    return any(key[:4] == (id(store), user_id, agent_id, thread_id) for key in _running)


def stop_resume(store: Any, user_id: int, agent_id: str, thread_id: str, pending_id: str) -> bool:
    task = _running.get((id(store), user_id, agent_id, thread_id, pending_id))
    return task.cancel() if task is not None else False


def start_resume(
    store: Any,
    user_id: int,
    agent_id: str,
    thread_id: str,
    pending_id: str,
    source: AsyncIterator[str],
) -> AsyncIterator[str]:
    """One owner of graph execution, one optional consumer, bounded backpressure."""
    key = (id(store), user_id, agent_id, thread_id, pending_id)
    frames: asyncio.Queue[str | None] = asyncio.Queue(maxsize=64)
    detached = False

    async def produce() -> None:
        async for frame in source:
            if detached:
                continue
            if not frames.full():
                frames.put_nowait(frame)
                continue
            # A transport can disappear before it ever starts consuming the
            # response. Never park business work indefinitely on a dead reader.
            try:
                await asyncio.wait_for(frames.put(frame), timeout=15)
            except TimeoutError:
                continue

    def done(task: asyncio.Task[None]) -> None:
        _running.pop(key, None)
        if not task.cancelled():
            task.exception()  # observe errors even with a disconnected reader
        if not frames.full() and not detached:
            frames.put_nowait(None)

    async def consume() -> AsyncIterator[str]:
        nonlocal detached
        try:
            while not task.done() or not frames.empty():
                frame = await frames.get()
                if frame is None:
                    break
                yield frame
            if not task.cancelled():
                task.result()
        finally:
            detached = True
            # Unblock a producer that was waiting for a slow browser.
            while not frames.empty():
                frames.get_nowait()

    task = asyncio.create_task(produce())
    _running[key] = task
    task.add_done_callback(done)
    return consume()
