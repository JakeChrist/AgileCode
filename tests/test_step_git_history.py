"""Ordinary ticket commits and correction resets."""
from pathlib import Path

import pytest

from agilecode.adapters.git import GitRepository


@pytest.mark.asyncio
async def test_step_commits_are_preserved_without_squashing(repository, tmp_path):
    git = GitRepository(repository)
    work = tmp_path / "ticket"
    branch = "ticket-history"
    await git.add_worktree(work, branch, await git.head(repository))
    base = await git.head(work)

    (work / "requirements.md").write_text("REQ-1: Expected behavior\n")
    requirements = await git.commit_step(work, branch, "Define Requirements", attempt_id="req")
    (work / "architecture.md").write_text("Initial architecture\n")
    old_architecture = await git.commit_step(work, branch, "Define Technical Changes", attempt_id="arch1")
    (work / "plan.md").write_text("Initial plan\n")
    await git.commit_step(work, branch, "Plan Implementation", attempt_id="plan1")

    await git.reset_to_commit(work, branch, requirements)
    assert await git.head(work) == requirements
    assert not (work / "architecture.md").exists()
    assert not (work / "plan.md").exists()

    (work / "architecture.md").write_text("Corrected architecture\n")
    corrected = await git.commit_step(work, branch, "Define Technical Changes", attempt_id="arch2")
    assert corrected != old_architecture
    (work / "plan.md").write_text("Corrected plan\n")
    planned = await git.commit_step(work, branch, "Plan Implementation", attempt_id="plan2")
    final = await git.final_commit(
        work, branch, planned, await git.head_tree(work),
        "Commit Work", attempt_id="final",
    )
    history = (await git.run("rev-list", "--reverse", f"{base}..{final}")).text.splitlines()
    assert history == [requirements, corrected, planned, final]
    assert (await git.run("merge-base", "--is-ancestor", old_architecture, final,
                          check=False)).code != 0


@pytest.mark.asyncio
async def test_git_reset_handles_file_directory_transition(repository, tmp_path):
    git = GitRepository(repository)
    work = tmp_path / "ticket"
    branch = "ticket-history"
    await git.add_worktree(work, branch, await git.head(repository))
    (work / "engine").write_text("old file\n")
    baseline = await git.commit_step(work, branch, "Old architecture")

    (work / "engine").unlink()
    (work / "engine").mkdir()
    (work / "engine" / "main.py").write_text("print('new')\n")
    await git.commit_step(work, branch, "New architecture")

    await git.reset_to_commit(work, branch, baseline)
    assert (work / "engine").is_file()
    assert (work / "engine").read_text() == "old file\n"


@pytest.mark.asyncio
async def test_reset_rejects_original_checkout_and_preserves_project_state(repository):
    from agilecode.core.types import Conflict

    git = GitRepository(repository)
    branch = await git.branch(repository)
    base = await git.head(repository)
    state = repository / ".agilecode"
    state.mkdir()
    (state / "agilecode.db").write_bytes(b"project data")
    (repository / "app.py").write_text("keep local changes")
    with pytest.raises(Conflict, match="original project checkout"):
        await git.reset_to_commit(repository, branch, base)
    assert (state / "agilecode.db").read_bytes() == b"project data"
    assert (repository / "app.py").read_text() == "keep local changes"


@pytest.mark.asyncio
async def test_reset_restores_only_committed_files_in_ticket_worktree(repository, tmp_path):
    from conftest import git as run_git

    git = GitRepository(repository)
    base = await git.head(repository)
    work = tmp_path / "ticket"
    branch = "ticket-clean-reset"
    await git.add_worktree(work, branch, base)
    (repository / "local.txt").write_text("keep main checkout")
    (work / "app.py").write_text("rejected tracked edit")
    (work / "staged.txt").write_text("rejected staged addition")
    run_git(work, "add", "staged.txt")
    leftovers = (
        "ordinary.txt", "build/result.bin", ".venv/pyvenv.cfg",
        "__pycache__/app.pyc", ".agilecode/step-outputs/old.txt",
        ".env", "arbitrary-ignored/data",
    )
    (repository / ".git" / "info" / "exclude").write_text("arbitrary-ignored/\n")
    for name in leftovers:
        path = work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("discard")
    nested = work / "nested-repository"
    nested.mkdir()
    run_git(nested, "init")
    (nested / "data").write_text("discard")

    assert await git.reset_to_commit(work, branch, base) == base
    assert (work / "app.py").read_bytes() == (repository / "app.py").read_bytes()
    assert not (work / "staged.txt").exists()
    assert all(not (work / name).exists() for name in leftovers)
    assert not nested.exists()
    assert not await git.dirty(work)
    assert not run_git(work, "clean", "-nffdx")
    assert await git.branch(work) == branch
    assert await git.head(repository) == base
    assert (repository / "local.txt").read_text() == "keep main checkout"


@pytest.mark.asyncio
async def test_reset_to_previous_step_after_diverging_corrections(repository, tmp_path):
    git = GitRepository(repository)
    work = tmp_path / "ticket"
    branch = "ticket-history"
    await git.add_worktree(work, branch, await git.head(repository))

    (work / "requirements.md").write_text("Requirements\n")
    requirements = await git.commit_step(work, branch, "Requirements", attempt_id="req")
    (work / "implementation.md").write_text("First version\n")
    first_implementation = await git.commit_step(work, branch, "Implement", attempt_id="impl1")
    (work / "review.md").write_text("First review\n")
    await git.commit_step(work, branch, "Review", attempt_id="review1")

    # A correction discards the first implementation from the active history.
    await git.reset_to_commit(work, branch, requirements)
    (work / "implementation.md").write_text("Revised version\n")
    await git.commit_step(work, branch, "Implement", attempt_id="impl2")
    (work / "review.md").write_text("Revised review\n")
    await git.commit_step(work, branch, "Review", attempt_id="review2")
    assert (await git.run("merge-base", "--is-ancestor", first_implementation, "HEAD",
                          cwd=work, check=False)).code != 0

    # Deleting the old review must restore the previous implementation commit,
    # even though that commit is not an ancestor of the current branch.
    (work / "uncommitted.txt").write_text("Current step work\n")
    assert await git.reset_to_commit(work, branch, first_implementation) == first_implementation
    assert await git.head(work) == first_implementation
    assert (await git.run("rev-parse", branch)).text == first_implementation
    assert (work / "implementation.md").read_text() == "First version\n"
    assert not (work / "review.md").exists()
    assert not (work / "uncommitted.txt").exists()
    assert not await git.dirty(work)


@pytest.mark.asyncio
async def test_delete_review_attempt_after_correction_restores_previous_step(repository, tmp_path):
    import asyncio
    import json

    from agilecode.core.application import Application
    from conftest import ScriptClient

    class HoldFinalCommit(ScriptClient):
        def __init__(self):
            super().__init__(review_correction=True)
            self.commit_started = asyncio.Event()
            self.allow_commit = asyncio.Event()

        async def stream(self, profile, messages, tools, on_delta):
            if "CURRENT STEP: Commit Work (commit)" in messages[0]["content"]:
                self.commit_started.set()
                await self.allow_commit.wait()
            return await super().stream(profile, messages, tools, on_delta)

    client = HoldFinalCommit()
    app = Application(repository, tmp_path / "global", client=client)
    await app.open(initialize=True)
    try:
        ticket = await app.create_ticket("Rewind after correction", "Make answer return two.")
        await app.move_ticket(ticket["id"], "Ready")
        run = await app.start_ticket(ticket["id"])
        await asyncio.wait_for(client.commit_started.wait(), 30)
        await app.pause_run(ticket["id"])

        attempts = await app.store.query(
            "SELECT * FROM attempts WHERE run_id=? AND phase='development' ORDER BY rowid",
            (run["id"],),
        )
        rejected_review = next(
            row for row in attempts if row["step_id"] == "review" and row["result"]
            and json.loads(row["result"])["status"] == "CHANGES_REQUIRED"
        )
        saved = json.loads(rejected_review["context"])
        previous_commit = saved["start_oid"]
        worktree = Path(run["workspace"])
        assert (await app.git.run("merge-base", "--is-ancestor", previous_commit, "HEAD",
                                  cwd=worktree, check=False)).code != 0

        result = await app.delete_attempt(ticket["id"], rejected_review["id"])
        assert result["deleted"] > 1
        assert await app.git.head(worktree) == previous_commit
        assert (await app.git.run("rev-parse", run["branch"])).text == previous_commit
        assert not await app.git.dirty(worktree)
        restored = await app.selected_run(ticket["id"])
        assert restored["state"] == "paused"
        assert json.loads(restored["outputs"]) == saved["output_attempts"]
        assert not await app.store.one(
            "SELECT id FROM attempts WHERE id=?", (rejected_review["id"],)
        )

        # Execution can advance again from the restored preceding step.
        client.allow_commit.set()
        await app.resume_run(ticket["id"])
        completed = await asyncio.wait_for(app.wait_for_run(run["id"]), 30)
        assert completed["state"] == "completed"
        assert (await app.git.run("merge-base", "--is-ancestor", previous_commit, "HEAD",
                                  cwd=worktree, check=False)).code == 0
    finally:
        client.allow_commit.set()
        await app.close()
