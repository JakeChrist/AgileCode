"""A replacement run is a clean attempt, while cancellation retains resumable work."""
import asyncio
from pathlib import Path

import pytest

from agilecode.adapters.store import decode, encode
from agilecode.application.services.artifacts import ArtifactService
from agilecode.core.application import Application
from agilecode.core.types import Settings, now
from conftest import ScriptClient
from test_ticket_operation_boundaries import BlockingClient


@pytest.mark.asyncio
@pytest.mark.parametrize("reassign", [False, True])
async def test_pm_cancel_and_start_replaces_execution_not_ticket(repository, tmp_path, reassign):
    client = BlockingClient()
    app = Application(repository, tmp_path / "global", client=client)
    await app.open(initialize=True)
    try:
        await app.create_epic("Briefing", "Prepare briefing")
        ticket = await app.create_ticket(
            "Prepare slides", "Prepare the briefing.", epic_id="Briefing",
        )
        consumer = await app.create_ticket("Use slides", "Review the briefing.")
        await app.add_dependency(consumer["id"], ticket["id"])
        await app.add_ticket_note(ticket["id"], "Keep this decision.")
        await app.move_ticket(ticket["id"], "Ready")
        old = await app.start_ticket(ticket["id"], request_id="old-start")
        await asyncio.wait_for(client.started.wait(), 5)
        attempt = await app.store.one("SELECT * FROM attempts WHERE run_id=?", (old["id"],))
        session = attempt["session_id"]
        worktree = Path(old["workspace"])
        (worktree / "abandoned.txt").write_text("Old work must not enter the replacement.")
        artifact = await ArtifactService(app.store).create(
            ticket["id"], "Old rendered material", suffix=".txt", content=b"abandoned",
        )
        checkpoint = await app.checkpoints.record(old, "Old checkpoint", old["base_oid"])
        await app.store.insert("operations", {
            "id": "old-run-receipt", "owner_id": old["id"], "kind": "test-receipt",
            "data": encode({"run_id": old["id"]}), "status": "completed",
            "created": now(), "updated": now(),
        })
        pm = app.project_manager
        await pm._cancel_ticket({"ticket": ticket["key"], "reason": "Start afresh"}, "pm-cancel")
        assert (await app.find_ticket(ticket["id"]))["state"] == "Cancelled"
        assert (await app.store.get("runs", old["id"]))["state"] == "cancelled"
        old_timing = await app.work_time.summary(ticket["id"])
        assert old_timing["active_work_seconds"] >= 0
        assert old_timing["current_session_start"] is None
        assert worktree.exists()
        assert Path(artifact["path"]).exists()
        assert await app.store.one("SELECT id FROM attempts WHERE id=?", (attempt["id"],))

        team_ref, process_id = ticket["team_ref"], ticket["process_id"]
        if reassign:
            team_ref, process_id = "builtin:technical-communications", "prepare-technical-presentation"
            await pm._edit_ticket({
                "ticket": ticket["key"], "team_ref": team_ref, "process_id": process_id,
            }, "pm-reassign")

        await pm._move_ticket({"ticket": ticket["key"], "state": "Ready"}, "pm-ready")
        fresh = await pm._start_ticket({"ticket": ticket["key"]}, "pm-fresh-start")
        assert fresh["id"] != old["id"]
        assert fresh["step_index"] == 0
        assert fresh["base_oid"] == await app.git.head()
        snapshot = decode(fresh["snapshot"])
        assert snapshot["ticket"]["description"] == ticket["description"]
        assert snapshot["ticket"]["team_ref"] == team_ref
        assert snapshot["process_id"] == process_id
        assert not (Path(fresh["workspace"]) / "abandoned.txt").exists()
        assert not worktree.exists()
        assert (await app.git.run("rev-parse", "--verify", f"refs/heads/{old['branch']}", check=False)).code
        assert not Path(artifact["path"]).exists()
        for table, field, identity in [
            ("runs", "id", old["id"]),
            ("attempts", "run_id", old["id"]),
            ("messages", "session_id", session),
            ("requests", "session_id", session),
            ("tools", "session_id", session),
            ("checkpoints", "id", checkpoint["id"]),
            ("artifacts", "id", artifact["id"]),
            ("operations", "id", "old-run-receipt"),
            ("operations", "id", "old-start"),
        ]:
            assert not await app.store.one(f"SELECT 1 FROM {table} WHERE {field}=?", (identity,))
        assert len(await app.store.query("SELECT id FROM runs WHERE ticket_id=?", (ticket["id"],))) == 1
        current = await app.find_ticket(ticket["id"])
        assert current["key"] == ticket["key"]
        assert current["epic_id"] == "Briefing"
        assert current["selected_run_id"] == fresh["id"]
        new_timing = await app.work_time.summary(ticket["id"])
        assert new_timing["first_started"] == old_timing["first_started"]
        assert new_timing["recorded_since"] == old_timing["recorded_since"]
        assert new_timing["active_work_seconds"] >= old_timing["active_work_seconds"]
        assert await app.store.one(
            "SELECT 1 FROM dependencies WHERE ticket_id=? AND depends_on=?",
            (consumer["id"], ticket["id"]),
        )
        notes = (await app.ticket_detail(ticket["id"]))["notes"]
        assert any(note["text"] == "Keep this decision." for note in notes)
        assert any(note["text"] == "Cancelled ticket: Start afresh" for note in notes)
        assert (await app.store.get("operations", "pm-fresh-start"))["status"] == "completed"
    finally:
        await app.close()


@pytest.mark.asyncio
async def test_explicit_resume_of_cancelled_unchanged_run_keeps_work(repository, tmp_path):
    client = BlockingClient()
    app = Application(repository, tmp_path / "global", client=client)
    await app.open(initialize=True)
    try:
        ticket = await app.create_ticket("Retain work", "Continue the same attempt.")
        await app.move_ticket(ticket["id"], "In Progress")
        await asyncio.wait_for(client.started.wait(), 5)
        old = await app.selected_run(ticket["id"])
        await app.move_ticket(ticket["id"], "Cancelled")
        assert (await app.selected_run(ticket["id"]))["state"] == "cancelled"
        retained = Path(old["workspace"]) / "retained.txt"
        retained.write_text("Keep this work.")
        moved = await app.move_ticket(ticket["id"], "In Progress")
        assert moved["movement"]["execution"] == "cancelled"
        assert (await app.selected_run(ticket["id"]))["id"] == old["id"]
        await app.resume_run(ticket["id"])
        assert (await app.selected_run(ticket["id"]))["id"] == old["id"]
        assert retained.read_text() == "Keep this work."
        assert len(await app.store.query("SELECT id FROM runs WHERE ticket_id=?", (ticket["id"],))) == 1
    finally:
        await app.close()


@pytest.mark.asyncio
async def test_replacing_integrated_run_preserves_committed_project_history(repository, tmp_path):
    app = Application(repository, tmp_path / "global", client=ScriptClient())
    await app.open(initialize=True)
    try:
        await app.config.save(Settings(autonomy="full"))
        ticket = await app.create_ticket("Change answer", "Implement the requested change.")
        await app.move_ticket(ticket["id"], "Ready")
        old = await app.start_ticket(ticket["id"])
        completed = await asyncio.wait_for(app.wait_for_run(old["id"]), 30)
        assert completed["final_oid"]
        pending = app.integration_tasks.get(ticket["id"])
        if pending:
            await asyncio.wait_for(pending, 30)
        candidate = await app.prepare_integration(ticket["id"])
        await app.approve_integration(candidate["id"], candidate["candidate_oid"], candidate["target_oid"])
        target = await app.git.head()
        assert (await app.find_ticket(ticket["id"]))["state"] == "Done"

        await app.move_ticket(ticket["id"], "Ready")
        fresh = await app.start_ticket(ticket["id"])
        assert fresh["id"] != old["id"]
        assert fresh["base_oid"] == target
        assert await app.git.head() == target
        assert (await app.git.run("merge-base", "--is-ancestor", completed["final_oid"], target, check=False)).code == 0
        assert not await app.store.one("SELECT 1 FROM runs WHERE id=?", (old["id"],))
        assert not await app.store.one("SELECT 1 FROM integrations WHERE run_id=?", (old["id"],))
    finally:
        await app.close()
