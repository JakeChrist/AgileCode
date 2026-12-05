"""Ticket age and actual execution time are independent."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from agilecode.application.work_time import TicketWorkTime
from agilecode.core.application import Application
from conftest import ScriptClient
from test_git_recovery import setup_run


@pytest.mark.asyncio
async def test_ticket_timing_accumulates_only_active_intervals(repository, tmp_path):
    app = Application(repository, tmp_path / "global", execution=False)
    await app.open(initialize=True)
    try:
        ticket = await app.create_ticket("Measure work", "Measure active time.")
        other = await app.create_ticket("Other ticket", "Independent timer.")
        identity = ticket["id"]
        clock = app.work_time
        elapsed = 0
        epoch = datetime(2026, 1, 1, tzinfo=timezone.utc)
        clock.monotonic = lambda: elapsed
        clock.timestamp = lambda: (epoch + timedelta(seconds=elapsed)).isoformat()
        assert (await clock.summary(identity))["active_work_seconds"] == 0
        async with clock.track(identity, "execution"):
            first = clock.timestamp()
            elapsed += 10
            async with clock.track(identity, "background_jobs"):
                elapsed += 5
                await clock.suspend(identity, "execution", "question")
                elapsed += 5
            paused = await clock.summary(identity)
            assert paused["active_work_seconds"] == 20
            assert paused["current_session_start"] is None
            elapsed += 10000
            assert await clock.summary(identity) == paused
            await clock.resume(identity, "execution", "question")
            elapsed += 7
            async with clock.track(other["id"], "integration"):
                elapsed += 3
            assert (await clock.summary(other["id"]))["active_work_seconds"] == 3
            assert (await clock.summary(identity))["active_work_seconds"] == 30
            board = await app.board()
            assert next(row for row in board if row["id"] == identity)["work_time"]["active_work_seconds"] == 30
            pm = await app.project_queries.pm_ticket(identity)
            assert pm["ticket"]["work_time"]["active_work_seconds"] == 30
        elapsed += 20000
        assert (await clock.summary(identity))["active_work_seconds"] == 30
        async with clock.track(identity, "integration"):
            elapsed += 15
        finished = await clock.summary(identity)
        assert finished["first_started"] == first
        assert finished["active_work_seconds"] == 45
        assert finished["current_session_start"] is None
        assert len(await app.store.query("SELECT id FROM activity WHERE ticket_id=? AND kind='TicketWorkTime'", (identity,))) == 1
        # The persisted summary has no clock that can run while the host is down.
        elapsed += 500000
        reopened = TicketWorkTime(app.store, monotonic=clock.monotonic, timestamp=clock.timestamp)
        assert await reopened.summary(identity) == finished
    finally:
        await app.close()


@pytest.mark.asyncio
async def test_active_time_excludes_wait_and_survives_pause(repository, tmp_path):
    app, ticket, run = await setup_run(repository, tmp_path / "global", ScriptClient(question=True))
    identity = ticket["id"]
    try:
        async with asyncio.timeout(10):
            while True:
                timing = await app.work_time.summary(identity)
                if timing["recorded_since"] and timing["current_session_start"] is None:
                    wait = await app.store.one("SELECT * FROM waits WHERE ticket_id=? AND status='pending'", (identity,))
                    if wait:
                        break
                await asyncio.sleep(.01)
        await asyncio.sleep(.05)
        assert await app.work_time.summary(identity) == timing
        await app.pause_run(identity)
        paused = await app.work_time.summary(identity)
        assert paused["current_session_start"] is None
        await asyncio.sleep(.05)
        assert await app.work_time.summary(identity) == paused
        await app.answer(wait["id"], "Yes")
        assert await app.work_time.summary(identity) == paused
        await app.resume_run(identity)
        await asyncio.wait_for(app.wait_for_run(run["id"]), 10)
        finished = await app.work_time.summary(identity)
        assert finished["first_started"] == timing["first_started"]
        assert finished["active_work_seconds"] >= paused["active_work_seconds"]
        assert finished["current_session_start"] is None
    finally:
        await app.close()
