import asyncio
import json
from pathlib import Path
import pytest
from agilecode.core.application import Application
from agilecode.core.types import Settings
from conftest import ScriptClient, git


@pytest.mark.asyncio
@pytest.mark.parametrize("ignore_runtime", [True, False])
async def test_twelve_steps_final_commit_merge_cleanup(repository, tmp_path, ignore_runtime):
    if not ignore_runtime:
        ignore = repository / ".gitignore"
        ignore.write_text(ignore.read_text().replace(".agilecode/\n", ""))
        git(repository, "add", ".gitignore")
        git(repository, "commit", "-m", "No runtime ignore rule")
    app=Application(repository,tmp_path/"global",client=ScriptClient())
    await app.open(initialize=True)
    try:
        await app.config.save(Settings(autonomy="full",verification_commands=["python -m unittest discover -s tests -q"]))
        ticket=await app.create_ticket("Answer two","Update answer and the regression test.")
        await app.move_ticket(ticket["id"],"Ready")
        run=await app.start_ticket(ticket["id"])
        finished=await asyncio.wait_for(app.wait_for_run(run["id"]),30)
        assert finished["state"]=="completed",finished
        attempts=await app.store.query("SELECT * FROM attempts WHERE run_id=? AND phase='development' ORDER BY created",(run["id"],))
        assert [a["step_id"] for a in attempts]==[
            "understand","requirements","review_requirements",
            "architecture","review_architecture","plan","review_plan",
            "implement","verify_design","verify","review","commit",
        ]
        assert len({a["session_id"] for a in attempts})==12
        commits = git(repository,"rev-list","--reverse",f"{run['base_oid']}..{finished['final_oid']}").splitlines()
        assert len(commits) == len(attempts)
        assert commits == [json.loads(item["context"])["commit_oid"] for item in attempts]
        assert (repository/"app.py").read_text().endswith("return 1\n")
        candidate=await app.prepare_integration(ticket["id"])
        assert candidate["state"]=="awaiting_review",candidate
        integrated=await app.approve_integration(candidate["id"],candidate["candidate_oid"],candidate["target_oid"])
        assert integrated["state"]=="integrated"
        assert (await app.find_ticket(ticket["id"]))["state"]=="Done"
        assert (repository/"app.py").read_text().endswith("return 2\n")
        assert not Path(run["workspace"]).exists(),json.loads(integrated["report"])
        assert git(repository,"rev-parse",run["branch"])==finished["final_oid"]
        assert not git(repository,"for-each-ref","--format=%(refname)","refs/agilecode/checkpoints")
    finally: await app.close()


@pytest.mark.asyncio
async def test_question_same_session_and_correction_attempt(repository,tmp_path):
    app=Application(repository,tmp_path/"global",client=ScriptClient(question=True,review_correction=True))
    await app.open(initialize=True)
    try:
        await app.config.save(Settings(autonomy="full"))
        ticket=await app.create_ticket("Answer","Return two")
        await app.move_ticket(ticket["id"],"Ready")
        run=await app.start_ticket(ticket["id"])
        for _ in range(200):
            waits=await app.store.query("SELECT * FROM waits WHERE status='pending'")
            if waits: break
            await asyncio.sleep(.01)
        assert waits
        original=waits[0]["session_id"]
        await app.answer(waits[0]["id"],"Yes, return 2.")
        result=await asyncio.wait_for(app.wait_for_run(run["id"]),30)
        assert result["state"]=="completed",result
        attempts=await app.store.query("SELECT * FROM attempts WHERE run_id=? ORDER BY created",(run["id"],))
        assert [a["session_id"] for a in attempts if a["step_id"]=="understand"]==[original]
        assert len([a for a in attempts if a["step_id"]=="implement"])==2
        assert len([a for a in attempts if a["step_id"]=="verify_design"])==2
        assert len([a for a in attempts if a["step_id"]=="verify"])==2
        assert len([a for a in attempts if a["step_id"]=="review"])==2
        history = git(repository,"rev-list",f"{run['base_oid']}..{result['final_oid']}").splitlines()
        old_implementation = next(a for a in attempts if a["step_id"]=="implement")
        assert json.loads(old_implementation["context"])["commit_oid"] not in history
        assert len(history) == 12
    finally: await app.close()


@pytest.mark.asyncio
async def test_configured_correction_limit_allows_that_many_correction_attempts(repository,tmp_path):
    app=Application(repository,tmp_path/"global",client=ScriptClient(review_correction=True))
    await app.open(initialize=True)
    try:
        await app.config.save(Settings(autonomy="full",max_corrections=1))
        ticket=await app.create_ticket("Answer","Return two")
        await app.move_ticket(ticket["id"],"Ready")
        run=await app.start_ticket(ticket["id"])
        result=await asyncio.wait_for(app.wait_for_run(run["id"]),30)
        assert result["state"]=="completed",result
        attempts=await app.store.query(
            "SELECT * FROM attempts WHERE run_id=? AND phase='development' ORDER BY created",
            (run["id"],)
        )
        assert len([a for a in attempts if a["step_id"]=="implement"])==2
        assert len([a for a in attempts if a["step_id"]=="review"])==2
    finally:
        await app.close()


@pytest.mark.asyncio
async def test_correction_recreates_required_environment_after_clean_reset(repository, tmp_path, monkeypatch):
    import sys

    from agilecode.adapters.environment import WorktreeEnvironment

    class CheckCorrectionClient(ScriptClient):
        def __init__(self):
            super().__init__(review_correction=True)
            self.worktree_ready = asyncio.Event()
            self.worktree = None
            self.checked_retry = False

        async def stream(self, profile, messages, tools, on_delta):
            await self.worktree_ready.wait()
            system = messages[0]["content"]
            if "(review)" in system and not self.review_failed:
                (self.worktree / ".venv" / "rejected-marker").write_text("discard")
                build = self.worktree / "build"
                build.mkdir(exist_ok=True)
                (build / "rejected-marker").write_text("discard")
            if "(implement)" in system and self.review_failed:
                assert not (self.worktree / "build").exists()
                assert not (self.worktree / ".venv" / "rejected-marker").exists()
                assert (self.worktree / ".venv" / "bin" / "python").exists()
                self.checked_retry = True
            return await super().stream(profile, messages, tools, on_delta)

    client = CheckCorrectionClient()
    app = Application(repository, tmp_path / "global", client=client)
    prepared = []
    original_prepare = WorktreeEnvironment.prepare

    async def count_prepare(environment):
        result = await original_prepare(environment)
        prepared.append(result)
        return result

    monkeypatch.setattr(WorktreeEnvironment, "prepare", count_prepare)
    await app.open(initialize=True)
    try:
        await app.config.save(Settings(autonomy="full", python_environment="venv",
                                       python_interpreter=sys._base_executable))
        ticket = await app.create_ticket("Clean correction", "Return two")
        await app.move_ticket(ticket["id"], "Ready")
        run = await app.start_ticket(ticket["id"])
        client.worktree = Path(run["workspace"])
        client.worktree_ready.set()
        result = await asyncio.wait_for(app.wait_for_run(run["id"]), 60)
        assert result["state"] == "completed", result
        assert client.checked_retry
        assert len(prepared) == 2
        assert all(item["managed"] and item["status"] == "ready" for item in prepared)
    finally:
        client.worktree_ready.set()
        await app.close()


@pytest.mark.asyncio
async def test_git_committer_can_clean_and_retry_final_commit(repository, tmp_path):
    class CleanupClient(ScriptClient):
        def __init__(self):
            super().__init__()
            self.worktree_ready = asyncio.Event()
            self.worktree = None
            self.created_debris = False
            self.saw_blocking_path = False

        async def stream(self, profile, messages, tools, on_delta):
            await self.worktree_ready.wait()
            if "(commit)" in messages[0]["content"] and not self.created_debris:
                build = self.worktree / "build"
                build.mkdir(exist_ok=True)
                (build / "leftover.tmp").write_text("discard")
                self.created_debris = True
            return await super().stream(profile, messages, tools, on_delta)

        def action(self, messages):
            if "(commit)" not in messages[0]["content"]:
                return super().action(messages)
            results = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
            if not results:
                return "final_commit", {"message": "Complete reviewed work"}
            last = results[-1]
            if last["status"] == "error":
                assert last["error"]["code"] == "stale_state", last
                assert "build/leftover.tmp" in last["error"]["message"], last
                self.saw_blocking_path = True
                return "git_command", {"command": "git clean -nd -- build/"}
            assert last["status"] == "ok", last
            if len(results) == 2:
                assert last["data"]["exit_code"] == 0, last
                assert "build/" in last["data"]["output"], last
                return "git_command", {"command": "git clean -fd -- build/"}
            if len(results) == 3:
                assert last["data"]["exit_code"] == 0, last
                assert not (self.worktree / "build").exists()
                return "final_commit", {"message": "Complete reviewed work"}
            assert len(results) == 4 and last["data"]["commit"]
            return "finish_step", {"status": "PASS", "summary": "Committed", "output": "Cleaned unwanted untracked files and committed reviewed work."}

    client = CleanupClient()
    app = Application(repository, tmp_path / "global", client=client)
    await app.open(initialize=True)
    try:
        await app.config.save(Settings(autonomy="full"))
        ticket = await app.create_ticket("Commit cleanup", "Return two")
        await app.move_ticket(ticket["id"], "Ready")
        run = await app.start_ticket(ticket["id"])
        client.worktree = Path(run["workspace"])
        (repository / "build").mkdir()
        (repository / "build" / "leftover.tmp").write_text("keep main checkout")
        client.worktree_ready.set()
        result = await asyncio.wait_for(app.wait_for_run(run["id"]), 30)
        assert result["state"] == "completed", result
        assert client.saw_blocking_path
        assert not (client.worktree / "build").exists()
        assert (repository / "build" / "leftover.tmp").read_text() == "keep main checkout"
        assert not await app.git.dirty(client.worktree)
    finally:
        client.worktree_ready.set()
        await app.close()
