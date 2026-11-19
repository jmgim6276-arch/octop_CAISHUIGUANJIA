from __future__ import annotations

import asyncio

import pytest

from octop.infra.company_accounts.activity import CompanyTaskActivity
from octop.infra.errors import ErrorCode, OctopError


async def test_nested_tasks_share_count_and_report_zero_after_failure():
    tracker = CompanyTaskActivity()
    reports = []

    async def report(count):
        reports.append(count)

    with pytest.raises(RuntimeError):
        async with tracker.track("authority", 1, report):
            async with tracker.track("authority", 1, report):
                raise RuntimeError("failed task")
    assert reports == [1, 2, 1, 0]
    await tracker.report_current("authority", 1, report)
    assert reports[-1] == 0


async def test_rejected_admission_never_runs_or_increments_count():
    tracker = CompanyTaskActivity()
    reports = []

    async def reject(count):
        raise OctopError(ErrorCode.COMPANY_SESSION_REVOKED, "revoked")

    async def report(count):
        reports.append(count)

    with pytest.raises(OctopError):
        async with tracker.track("authority", 1, reject):
            pytest.fail("rejected task executed")
    async with tracker.track("authority", 1, report):
        pass
    assert reports == [1, 0]


async def test_cancelled_task_cleans_up_and_heartbeat_failure_does_not_replay():
    tracker = CompanyTaskActivity(interval=0.01)
    started = asyncio.Event()
    heartbeat_attempt = asyncio.Event()
    reports = []
    executions = []

    async def report(count):
        reports.append(count)
        if len(reports) > 1 and count:
            heartbeat_attempt.set()
            raise OctopError(ErrorCode.COMPANY_AUTH_UNAVAILABLE, "offline")

    async def run():
        async with tracker.track("authority", 1, report):
            executions.append("once")
            started.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(run())
    await asyncio.wait_for(started.wait(), 1)
    await asyncio.wait_for(heartbeat_attempt.wait(), 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert executions == ["once"]
    assert reports[-1] == 0
    previous = len(reports)
    await asyncio.sleep(0.03)
    assert len(reports) == previous
