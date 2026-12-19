"""Program-controlled process sequence and fresh, durable agent sessions."""
from __future__ import annotations

import asyncio
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from .types import (AgileCodeError, Conflict, NeedsReview, GenerationStopped, StepResult, ResultStatus, Step, StepContext,
                    Team, Process, ModelProfile, ProviderConfig, Settings, Events, Event, now, uid)
from .context import PromptBuilder
from agilecode.runtime.conversation import ConversationConfig, ConversationEngine
from agilecode.runtime import conversation_records
from agilecode.runtime import tools as toolset
from agilecode.runtime.tool_factories import ticket_tools
from agilecode.adapters.store import ProjectStore, encode, decode
from agilecode.adapters.git import GitRepository
from agilecode.adapters.workspace import Workspace, digest
from agilecode.adapters.shell import ShellService
from agilecode.adapters.skills import SkillRegistry
from agilecode.adapters.mcp import McpService
from agilecode.adapters.model import OpenAICompatibleClient, ContextWindowChanged
from agilecode.adapters.checkpoints import CheckpointService


@dataclass
class RunControl:
    permit: asyncio.Event = field(default_factory=asyncio.Event)
    cancelled: bool = False
    def __post_init__(self):
        self.permit.set()
    async def check(self):
        if self.cancelled:
            raise asyncio.CancelledError
        await self.permit.wait()
        if self.cancelled:
            raise asyncio.CancelledError


@dataclass
class Runtime:
    run_id: str
    workspace: Workspace
    shell: ShellService
    mcp: McpService
    control: RunControl = field(default_factory=RunControl)
    write_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    environment: dict = field(default_factory=dict)
    prepared_shell_generation: int = 0


class AgentRunner:
    """Ticket-specific prompt, events and completion policy for the shared engine."""
    def __init__(self, store: ProjectStore, client: OpenAICompatibleClient, events: Events):
        self.store, self.client, self.events = store, client, events
        self.engine = ConversationEngine(store, client)
        self.context_manager = self.engine.context
        self.active_generations = self.engine.active_generations
        self.stop_requested = self.engine.stop_requested

    async def stop_run(self, run_id: str) -> str | None:
        return self.engine.interrupt_tag(run_id, reason="stop")

    def _config(self, context, manager, profile, control, prompt, initial_history=()):
        session = context.attempt["session_id"]
        def emit(kind, data):
            events = {"started": "ModelGenerationStarted", "finished": "ModelGenerationFinished", "changed": "ConversationChanged",
                      "turn_started": "ConversationTurnStarted", "turn_finished": "ConversationTurnFinished",
                      "turn_invalidated": "ConversationTurnInvalidated",
                      "technical_failure": "ExecutionTechnicalFailure",
                      "technical_recovered": "ExecutionTechnicalRecovered"}
            if kind == "delta":
                name = {"text": "ModelTextDelta", "reasoning": "ModelReasoningDelta", "tool_delta": "ModelToolDelta"}[data["kind"]]
            else:
                name = events[kind]
            self.events.emit(Event(name, context.ticket["id"], context.run["id"], context.attempt["id"], session,
                                   {k: v for k, v in data.items() if k != "task"}))
        async def initialize():
            if not await self.store.messages(session):
                await self.store.message(session, {"role": "system", "content": str(prompt)})
                for body in initial_history:
                    await self.store.message(session, body)
                source = context.ticket.get("source_discussion_context")
                if (context.process.steps[0].id == context.attempt["step_id"]
                        and source and source.get("transcript")):
                    await self.store.message(session, {"role": "user", "content":
                        "SOURCE PROJECT DISCUSSION — " + source.get("title", "Discussion") +
                        "\nThis is read-only background that preceded ticket creation; the ticket and current process remain authoritative.\n\n" + source["transcript"]})
                await self.store.message(session, {"role": "user", "content": "Perform the assigned step. Use finish_step alone when its actual completion conditions are met."})
        async def view(messages):
            # Promote pre-receipt legacy feedback without losing it. Newly accepted
            # receipts are already included by the engine, so never append twice.
            pending = await self.store.query("SELECT * FROM activity WHERE ticket_id=? AND kind='PendingFeedback' ORDER BY id", (context.ticket["id"],))
            for row in pending:
                data = decode(row["data"])
                if data.get("run_id") == context.run["id"] and data.get("receipt_id") and data.get("session_id") != session:
                    routed = await conversation_records.accept_input(self.store, session, "USER FEEDBACK: " + data["text"], data.get("input_id") or str(row["id"]))
                    await self.store.update("operations", data["receipt_id"], status="transferred",
                        result=encode({"status": "routed", "session_id": session, "receipt_id": routed["id"]}), updated=now())
                    data.update(session_id=session, receipt_id=routed["id"])
                    await self.store.execute("UPDATE activity SET data=? WHERE id=?", (encode(data), row["id"]))
            def deliver(c):
                for row in c.execute("SELECT * FROM activity WHERE ticket_id=? AND kind='PendingFeedback' ORDER BY id", (context.ticket["id"],)).fetchall():
                    data = decode(row["data"])
                    if data.get("run_id") != context.run["id"]:
                        continue
                    if not data.get("receipt_id"):
                        conversation_records.append_message_in(c, session, {"role": "user", "content": "USER FEEDBACK: " + data["text"]})
                    c.execute("UPDATE activity SET kind='FeedbackDelivered' WHERE id=?", (row["id"],))
            await self.store.transaction(deliver)
            messages = [dict(r["body"]) for r in await self.store.messages(session) if r["body"].get("role") != "error"]
            feedback = await self.store.query("SELECT data FROM activity WHERE ticket_id=? AND kind='FeedbackDelivered' ORDER BY id", (context.ticket["id"],))
            pinned = [
                data["text"] for row in feedback for data in [decode(row["data"], {})]
                if data.get("run_id") == context.run["id"] and data.get("session_id") == session
            ]
            if pinned and messages and messages[0]["role"] == "system":
                messages[0]["content"] += "\n\nUSER FEEDBACK (preserved within this step):\n" + "\n".join(pinned)
            return messages
        async def restored():
            if context.phase == "development":
                run = await self.store.get("runs", context.run["id"])
                if run["state"] == "running" and (run["error"] or "").startswith("Provider temporarily unavailable;"):
                    await self.store.update("runs", run["id"], error=None, updated=now())
                    self.events.emit(Event("RunChanged", context.ticket["id"], run["id"], data={"message": "Provider connection restored."}))
        return ConversationConfig(session, profile=profile if callable(profile) else lambda: profile,
            profile_per_request=callable(profile), tools=lambda: manager,
            initialize=initialize, request_view=view, check=control.check, emit=emit,
            after_generation=restored, tag=context.run["id"], mixed_control_names=frozenset({"finish_step", "ask_user"}),
            continuation="Your step is not complete until finish_step returns an accepted structured result. Use native tool calling, or ask_user for missing intent.")

    async def run(self, context: StepContext, manager: toolset.ToolManager, profile: ModelProfile,
                  control: RunControl, prompt: str, initial_history=(), *, prepare=None) -> StepResult:
        initial_history = initial_history or getattr(prompt, "history", ())
        config = self._config(context, manager, profile, control, prompt, initial_history)
        if prepare is not None:
            async def prepared_config():
                manager, profile, prompt, history = await prepare()
                return self._config(context, manager, profile, control, prompt, history)
            config.prepare = prepared_config
        outcome = await self.engine.run_turn(config, trigger=context.attempt["id"])
        if outcome["status"] == "finished":
            return StepResult.model_validate(outcome["step_result"])
        if outcome["status"] == "stopped":
            raise GenerationStopped("Model generation stopped by user.")
        if outcome["status"] == "blocked":
            raise NeedsReview(outcome["content"])
        raise NeedsReview(f"The step did not return an accepted finish_step result (status: {outcome['status']}).")


class ProcessRunner:
    def __init__(self, store: ProjectStore, git: GitRepository, client: OpenAICompatibleClient,
                 skills: SkillRegistry, checkpoints: CheckpointService, events: Events,
                 settings: Callable[[], Settings], provider: Callable[[str | None], ProviderConfig],
                 wait: Callable[..., Awaitable[str]], before_boundary: Callable[[Runtime], Awaitable[None]],
                 create_ticket: Callable[..., Awaitable[dict]]):
        self.store, self.git, self.client = store, git, client
        self.skills, self.checkpoints, self.events, self.settings = skills, checkpoints, events, settings
        self.provider = provider
        self.wait, self.before_boundary, self.create_ticket = wait, before_boundary, create_ticket
        self.agent = AgentRunner(store, client, events)
        self.prompt_builder = PromptBuilder()

    async def outputs(self, run: dict) -> dict[str, StepResult]:
        output = {}
        for step_id, attempt_id in decode(run["outputs"], {}).items():
            attempt = await self.store.get("attempts", attempt_id)
            if attempt["result"]:
                output[step_id] = StepResult.model_validate_json(attempt["result"])
        return output

    async def _ticket_provider(self, ticket_id: str) -> ProviderConfig:
        # Only the current ticket selection overrides the live default. Old run
        # snapshots and attempt profiles are historical, never routing inputs.
        ticket = await self.store.one("SELECT provider_id FROM tickets WHERE id=?", (ticket_id,))
        return self.provider(ticket["provider_id"])

    async def new_attempt(self, run: dict, team: Team, process: Process, step: Step,
                          phase="development", extra=None, workspace: Path | None = None,
                          ) -> tuple[dict, StepContext, ModelProfile]:
        member = team.member(step.team_member_id)
        snapshot = decode(run["snapshot"])
        ticket = snapshot["ticket"]
        provider = await self._ticket_provider(ticket["id"])
        # Provider resolution belongs to the registered shared conversation,
        # not the process boundary before a session exists.
        profile = provider.profile
        latest = await self.store.one("SELECT COALESCE(MAX(number),0)+1 n FROM attempts WHERE run_id=? AND step_id=? AND phase=?", (run["id"], step.id, phase))
        workspace = workspace or Path(run["workspace"])
        fingerprint = await self.git.head_tree(workspace)
        start_oid = await self.git.head(workspace)
        attempt = {"id": uid(), "run_id": run["id"], "step_id": step.id, "number": latest["n"], "session_id": uid(),
            "member": member.model_dump_json(), "model": profile.model_dump_json(), "status": "running", "result": None,
            "fingerprint": fingerprint, "phase": phase, "context": "{}", "created": now()}
        outputs = await self.outputs(run)
        if phase == "development" and step.kind == "implement":
            # Old implementation results are not approved inputs to a clean reattempt.
            outputs.pop(step.id, None)
        previous = next(reversed(outputs.values())).output if outputs else None
        ctx = StepContext(ticket, run, attempt, team, process, workspace, outputs, previous, run.get("correction"),
                          self.execute_step, phase=phase, extra=extra or {})
        saved = {"ticket": ticket, "outputs": {k:v.model_dump(mode="json") for k,v in outputs.items()},
                 "output_attempts": {key: value for key, value in decode(run["outputs"], {}).items() if key in outputs},
                 "corrections": run["corrections"],
                 "previous_output": previous, "correction_report": run.get("correction"), "extra": extra or {},
                 "workspace": str(workspace), "requested_provider": provider.id,
                 "requested_profile": provider.id, "start_tree": fingerprint, "start_oid": start_oid, "base_oid": run["base_oid"],
                 "step": step.model_dump(mode="json")}
        attempt["context"] = encode(saved)
        await self.store.insert("attempts", attempt)
        self.events.emit(Event("StepAttemptStarted", run["ticket_id"], run["id"], attempt["id"], attempt["session_id"],
                               {"step": step.name, "number": latest["n"], "model": profile.model, "phase": phase}))
        return attempt, ctx, profile

    async def _gate(self, ctx: StepContext, step: Step, runtime: Runtime, result: StepResult):
        if step.kind == "implement" and result.status != ResultStatus.PASS:
            raise AgileCodeError(
                "Implementation does not return FAIL or CHANGES_REQUIRED. Continue coding and "
                "correct ordinary implementation errors in the same attempt. Request essential "
                "clarification using ask_user; technical interruptions are handled by the engine."
            )
        if result.status != ResultStatus.PASS:
            return
        if step.kind == "commit":
            current_tree = await self.git.snapshot_tree(ctx.workspace)
            run = await self.store.get("runs", ctx.run["id"])
            if (not run["final_oid"] or await self.git.head(ctx.workspace) != run["final_oid"]
                    or current_tree != run["final_tree"]):
                raise AgileCodeError(
                    "The commit step can pass only after final_commit reports the verified final ticket commit."
                )

    async def _commit(self, ctx: StepContext, message: str) -> dict:
        run = await self.store.get("runs", ctx.run["id"])
        if run["final_oid"]:
            if await self.git.head(ctx.workspace) == run["final_oid"] and await self.git.snapshot_tree(ctx.workspace) == run["final_tree"]:
                return {"commit": run["final_oid"], "files": await self.git.changed_files(run["base_oid"], run["final_oid"]), "message": "Previously committed; verified without a duplicate commit."}
            raise Conflict("Recorded final commit does not match current ticket HEAD.")
        current = await self.git.head_tree(ctx.workspace)
        status = await self.git.source_status(ctx.workspace)
        if status:
            raise Conflict(
                "Commit Work requires the prior steps' committed files. "
                "The ticket worktree is not clean; no final commit was created.\n"
                f"Git status (porcelain):\n{status}\n"
                "Inspect the listed files. Use git_command with git clean -nd to preview removal "
                "and git clean -fd with explicit paths to remove unwanted untracked files. "
                "Do not discard deliverables or make a separate commit to bypass this check. "
                "Retry final_commit when the worktree is clean."
            )
        outputs = decode(run["outputs"], {})
        assigned = decode(ctx.attempt["context"])["step"]
        if ctx.phase != "development" or assigned["kind"] != "commit":
            raise AgileCodeError("Only the assigned final commit stage may commit ticket deliverables.")
        commit_index = next(i for i, step in enumerate(ctx.process.steps) if step.id == assigned["id"])
        if commit_index != len(ctx.process.steps) - 1:
            raise AgileCodeError("The commit stage must be the final configured process step.")
        predecessors = ctx.process.steps[:commit_index]
        for step in predecessors:
            prior_id = outputs.get(step.id)
            prior = await self.store.get("attempts", prior_id) if prior_id else None
            if (not prior or prior["run_id"] != run["id"] or prior["step_id"] != step.id
                    or prior["status"] != "completed" or not prior["result"]
                    or decode(prior["result"])["status"] != "PASS"):
                raise AgileCodeError(f"No current passed result for configured step {step.name}.")
        if not predecessors:
            raise AgileCodeError("A commit requires completed work from a preceding process step.")
        operation_id = f"final-commit:{run['id']}"
        op = await self.store.one("SELECT * FROM operations WHERE id=?", (operation_id,))
        if not op:
            await self.store.insert("operations", {"id": operation_id, "kind": "final_commit", "owner_id": run["id"],
                "data": encode({"base_oid": run["base_oid"], "expected_head": decode(ctx.attempt["context"])["start_oid"],
                                "expected_tree": current, "branch": run["branch"], "message": message}),
                "status": "prepared", "created": now(), "updated": now()})
        oid = await self.git.final_commit(
            ctx.workspace, run["branch"], decode(ctx.attempt["context"])["start_oid"],
            current, message,
            attempt_id=ctx.attempt["id"],
        )
        def persist(c):
            c.execute("UPDATE runs SET final_oid=?,final_tree=?,updated=? WHERE id=?", (oid, current, now(), run["id"]))
            c.execute("UPDATE operations SET status='completed',result=?,updated=? WHERE id=?", (encode({"oid": oid}), now(), operation_id))
        await self.store.transaction(persist)
        return {"commit": oid, "tree": current, "branch": run["branch"], "message": message, "files": await self.git.changed_files(run["base_oid"], oid)}

    @staticmethod
    def _write_process_output(workspace: Path, filename: str, contents: str) -> str:
        """Make a verbatim, source-status-excluded, read-only-to-agents copy of a stored step result."""
        private = workspace / ".agilecode"
        directory = private / "step-outputs"
        if private.is_symlink() or directory.is_symlink():
            raise Conflict("Process output directory must not be a symlink.")
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / filename
        data = contents.encode("utf-8")
        if target.is_symlink():
            raise Conflict("Process output file must not be a symlink.")
        if target.exists():
            if target.read_bytes() != data:
                raise Conflict("Process output copy differs from the recorded step result.")
            return str(target.relative_to(workspace))
        temporary = directory / (filename + "." + uid() + ".tmp")
        try:
            with temporary.open("xb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return str(target.relative_to(workspace))

    def _prepare_process_outputs(self, ctx: StepContext) -> None:
        """Expose existing recorded step results as exact files, not summarized messages."""
        saved = decode(ctx.attempt["context"], {})
        attempts = saved.get("output_attempts", {})
        paths = {}
        for step_id, output in ctx.outputs.items():
            attempt_id = attempts.get(step_id)
            if attempt_id:
                paths[step_id] = self._write_process_output(
                    ctx.workspace, f"{step_id}-{attempt_id}.txt", output.output,
                )
        if paths:
            ctx.extra["_step_output_files"] = paths
        if ctx.correction_report:
            ctx.extra["_correction_file"] = self._write_process_output(
                ctx.workspace, f"correction-{ctx.attempt['id']}.txt",
                ctx.correction_report,
            )

    async def _cleanup_process_outputs(self, run: dict) -> None:
        """Remove only the copies created for this run; preserve unrelated ignored files."""
        private = Path(run["workspace"]) / ".agilecode"
        directory = private / "step-outputs"
        if private.is_symlink() or directory.is_symlink():
            raise Conflict("Process output cleanup found a symlink.")
        if not directory.is_dir():
            return
        # A manually rewound attempt may have been deleted from the database.
        # The engine-generated filename format also covers its orphaned copies.
        created_file = re.compile(r"(?:[A-Za-z0-9_-]{1,80}-[0-9a-f]{32}|correction-[0-9a-f]{32})\.txt")
        for path in directory.iterdir():
            if path.is_symlink():
                raise Conflict("Process output cleanup found a symlink.")
            if path.is_file() and created_file.fullmatch(path.name):
                path.unlink()
        for path in (directory, private):
            try:
                path.rmdir()
            except OSError:
                # Unknown files are user-owned and must not be discarded.
                pass

    async def execute_step(self, step: Step, ctx: StepContext) -> StepResult:
        runtime: Runtime = ctx.extra.pop("_runtime")
        saved = decode(ctx.attempt["context"])

        async def current_profile():
            provider = await self._ticket_provider(ctx.ticket["id"])
            profile = await self.client.resolve(provider.profile)
            # Record the latest selection for display. Each request keeps its
            # own model/profile, even when a step spans multiple providers.
            model = profile.model_dump_json()
            if model != ctx.attempt["model"] or saved.get("requested_provider") != provider.id:
                saved.update(requested_provider=provider.id, requested_profile=provider.id)
                context = encode(saved)
                await self.store.update("attempts", ctx.attempt["id"], model=model, context=context)
                ctx.attempt.update(model=model, context=context)
            return profile

        async def prepare():
            await runtime.mcp.discover()
            async def wait(tool_id, kind, prompt, binding):
                return await self.wait(ctx, runtime, tool_id, kind, prompt, binding)
            async def gate(result):
                async with runtime.write_lock:
                    await self._gate(ctx, step, runtime, result)
            async def commit(message):
                return await self._commit(ctx, message)
            member = ctx.team.member(step.team_member_id)
            self._prepare_process_outputs(ctx)
            manager = ticket_tools(self, step, ctx, runtime, wait=wait, gate=gate, commit=commit)
            skills = member.skills
            catalog = await asyncio.to_thread(self.skills.catalog, skills)
            prompt = self.prompt_builder.build(step, ctx, catalog)
            initial_history = getattr(prompt, "history", ())
            prompt += "\n\nWORKTREE ENVIRONMENT:\n" + encode(runtime.environment)
            if runtime.mcp.errors:
                prompt += "\n\nMCP DISCOVERY ERRORS (native tools remain available):\n" + encode(runtime.mcp.errors)
            if self.settings().verification_commands and step.kind == "verify":
                prompt += "\n\nREQUIRED VERIFICATION COMMANDS (run each using run_command):\n" + "\n".join(self.settings().verification_commands)
            return manager, current_profile, prompt, initial_history
        return await self.agent.run(ctx, None, None, runtime.control, "", prepare=prepare)

    async def run(self, runtime: Runtime) -> None:
        while True:
            await self.before_boundary(runtime)
            run = await self.store.get("runs", runtime.run_id)
            snapshot = decode(run["snapshot"])
            team = Team.model_validate(snapshot["team"])
            process = team.process(snapshot["process_id"])
            if run["step_index"] >= len(process.steps):
                if run["final_oid"]:
                    await self._cleanup_process_outputs(run)
                if not run["final_oid"]:
                    raise NeedsReview("The process has no final committed deliverable. Resume with a commit stage; retained outputs are unchanged.")
                if (await self.git.head(runtime.workspace.root) != run["final_oid"]
                        or await self.git.snapshot_tree(runtime.workspace.root) != run["final_tree"]):
                    raise Conflict("Completed work no longer matches the final committed deliverable.")
                def complete_run(c):
                    c.execute("UPDATE runs SET state='completed',updated=?,error=NULL WHERE id=?", (now(), run["id"]))
                    return conversation_records.settle_terminal_feedback_in(c, run["id"], run["ticket_id"])
                later_feedback = await self.store.transaction(complete_run)
                if later_feedback:
                    self.events.emit(Event("FeedbackQueued", run["ticket_id"], run["id"],
                        data={"status": "needs_followup", "feedback": later_feedback}))
                self.events.emit(Event("ExecutionCompleted", run["ticket_id"], run["id"]))
                return
            step = process.steps[run["step_index"]]
            await self.git.verify_worktree(runtime.workspace.root, run["branch"])
            attempt = await self.store.one("SELECT * FROM attempts WHERE run_id=? AND step_id=? AND phase='development' AND status IN ('running','waiting','interrupted','paused') ORDER BY number DESC LIMIT 1", (run["id"], step.id))
            if attempt:
                saved = decode(attempt["context"])
                ctx = StepContext(snapshot["ticket"], run, attempt, team, process, runtime.workspace.root,
                    {k: StepResult.model_validate(v) for k,v in saved["outputs"].items()}, saved["previous_output"], saved["correction_report"],
                    self.execute_step, extra=saved.get("extra", {}))
                await self.store.update("attempts", attempt["id"], status="running")
            else:
                attempt, ctx, _ = await self.new_attempt(run, team, process, step)
            ctx.extra["_runtime"] = runtime
            result = await self.execute_step(step, ctx)
            if step.kind == "commit" and result.status == ResultStatus.PASS:
                committed = await self.store.get("runs", run["id"])
                if committed["final_oid"]:
                    files = await self.git.changed_files(committed["base_oid"], committed["final_oid"])
                    result = result.model_copy(update={"output": result.output + "\n\nCommitted files:\n" + "\n".join(files)})
            async with runtime.write_lock:
                await self._gate(ctx, step, runtime, result)
                saved_context = decode(attempt["context"])
                current_outputs = decode(run["outputs"], {})
                next_index = run["step_index"] + 1
                corrections, correction, state = run["corrections"], None, "running"
                if result.status == ResultStatus.PASS:
                    if step.kind == "commit":
                        oid = await self.git.head(runtime.workspace.root)
                    else:
                        oid = await self.git.commit_step(
                            runtime.workspace.root, run["branch"],
                            f"{step.name} (step {run['step_index'] + 1})",
                            attempt_id=attempt["id"],
                        )
                    saved_context["commit_oid"] = oid
                    current_outputs[step.id] = attempt["id"]
                    await self.checkpoints.record(
                        run, f"After {step.name} (attempt {attempt['number']})", oid,
                        step_index=next_index, outputs=current_outputs,
                    )
                elif result.status in {ResultStatus.FAIL, ResultStatus.CHANGES_REQUIRED} and step.correction_target:
                    next_index = next(i for i, item in enumerate(process.steps)
                                      if item.id == step.correction_target)
                    target_attempt_id = current_outputs.get(step.correction_target)
                    if target_attempt_id is None:
                        raise Conflict("The correction target has no completed attempt.")
                    target_attempt = await self.store.get("attempts", target_attempt_id)
                    target_oid = decode(target_attempt["context"]).get("start_oid")
                    if not target_oid:
                        raise Conflict("The correction target has no recorded starting commit.")
                    # Discard the shell before removing its worktree environment.
                    await runtime.shell.close()
                    await self.git.reset_to_commit(runtime.workspace.root, run["branch"], target_oid)
                    await self.checkpoints.prune(run)
                    for item in process.steps[next_index:]:
                        current_outputs.pop(item.id, None)
                    corrections += 1
                    correction = f"{step.name}: {result.summary}\n{result.output}"
                    if self.settings().max_corrections is not None and corrections > self.settings().max_corrections:
                        state = "paused"
                else:
                    next_index = run["step_index"]
                    state = "paused"
                    correction = result.output
                fingerprint = await self.git.head_tree(runtime.workspace.root)
                def complete(c):
                    c.execute(
                        "UPDATE attempts SET status='completed',result=?,fingerprint=?,context=?,finished=? WHERE id=?",
                        (result.model_dump_json(), fingerprint, encode(saved_context), now(), attempt["id"]),
                    )
                    c.execute(
                        "UPDATE runs SET outputs=?,step_index=?,state=?,corrections=?,correction=?,error=?,updated=? WHERE id=?",
                        (encode(current_outputs), next_index, state, corrections, correction,
                         "Paused for review of the step result/correction budget." if state == "paused" else None,
                         now(), run["id"]),
                    )
                await self.store.transaction(complete)
            # The database is authoritative. Keep verbatim copies only until
            # commit; the final stage needs no output copy of its own.
            if step.kind != "commit":
                self._write_process_output(
                    runtime.workspace.root, f"{step.id}-{attempt['id']}.txt", result.output,
                )
            self.events.emit(Event("StepAttemptCompleted", run["ticket_id"], run["id"], attempt["id"], attempt["session_id"],
                                   {"step": step.name, "result": result.model_dump(mode="json"), "next_index": next_index}))
            if state == "paused":
                return
