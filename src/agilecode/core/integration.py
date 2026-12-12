"""Ordinary Git integration with isolated conflict resolution.

Git decides whether a merge succeeds. The PM resolves actual conflicts; team
procedures are never repeated. The original checkout is not a scratch area.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import TYPE_CHECKING

from .types import AgileCodeError, Conflict, Event, now, uid
from agilecode.adapters.store import encode, decode
from agilecode.application.coordination import settle
from agilecode.application.cancellation import cancellation_checkpoint, current_cancellation
from agilecode.application.policy import policy_lock, permits_automatic_integration

if TYPE_CHECKING:
    from agilecode.application.execution import ExecutionOperations


class MergeCoordinator:
    def __init__(self, app: ExecutionOperations):
        self.app = app
        self.apply_lock = asyncio.Lock()
        self.prepare_locks: dict[str, asyncio.Lock] = {}
        self.runtimes = {}
        self._finishing_tasks: set[asyncio.Task] = set()

    async def _target(self, branch: str) -> str:
        return (await self.app.git.run("rev-parse", "--verify", f"refs/heads/{branch}")).text

    async def pause_ticket(self, ticket_id: str) -> bool:
        """Stop outstanding integration work for a ticket moved off In Progress."""
        task = self.app.integration_tasks.get(ticket_id)
        if not task or task.done():
            return False
        # Never interrupt a Git apply halfway through. Once apply finishes,
        # let its cleanup settle before allowing the manual board move.
        async with self.apply_lock:
            if task.done():
                return False
            if task not in self._finishing_tasks:
                task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return True

    async def pause_all(self) -> list[str]:
        """Stop preparations after any active target application finishes."""
        interrupted = []
        cancelled = []
        finishing = []
        async with self.apply_lock:
            for ticket_id, task in tuple(self.app.integration_tasks.items()):
                if task.done():
                    continue
                if task in self._finishing_tasks:
                    finishing.append(task)
                    continue
                task.cancel()
                interrupted.append(ticket_id)
                cancelled.append(task)
            if cancelled:
                await asyncio.gather(*cancelled, return_exceptions=True)
        # Successful applications must finish their existing cleanup. Cancelling
        # them would misreport an already integrated candidate as interrupted.
        if finishing:
            await asyncio.gather(*finishing, return_exceptions=True)
        return interrupted

    async def prepare(self, ticket_id: str, *, rebuild=False, resume=False) -> dict:
        owner = 'integration:' + uid()
        result = None
        async with self.app.coordinator.activity(ticket_id,owner,'integration',
                check=lambda:self.app.require_eligible(ticket_id,'integration')):
            result = await self._prepare(ticket_id,rebuild=rebuild,resume=resume,_owner=owner)
        return result

    async def _conflicts(self, work):
        result = await self.app.git.run("ls-files", "-u", "-z", cwd=work)
        conflicts = {}
        for entry in result.stdout.split(b"\0"):
            if entry:
                meta, path = entry.split(b"\t", 1)
                mode, oid, stage = meta.decode().split()
                name = path.decode("utf-8", errors="surrogateescape")
                conflicts.setdefault(name, {})[stage] = {"mode": mode, "oid": oid}
        return conflicts

    async def _merge(self, record, oid, report):
        work = Path(record["workspace"])
        if not await self._is_worktree(work):
            raise AgileCodeError("Merge worktree is missing or invalid: " + str(work))
        result = await self.app.git.run("merge", "--no-edit", "--no-autostash", "--no-overwrite-ignore", oid, cwd=work, check=False)
        if result.code:
            report["conflicts"] = await self._conflicts(work)
            output = (result.stdout + b"\n" + result.stderr).decode(errors="replace").strip()
            prefix = "Merge conflict" if report["conflicts"] else "Git merge failed"
            raise Conflict(f"{prefix}: {output}")
        report["conflicts"] = {}

    async def _ready(self, record, report):
        app = self.app
        work = Path(record["workspace"])
        candidate = await app.git.head(work)
        tree = await app.git.head_tree(work)
        ref = f"refs/agilecode/integrations/{record['id']}"
        previous = await app.git.run("rev-parse", "--verify", ref, check=False)
        if previous.code or previous.text != candidate:
            await app.git.publish_ref(ref, candidate, None if previous.code else previous.text)
        report["validation"] = "Git merge completed; no additional team procedure."
        await app.store.update("integrations", record["id"], candidate_oid=candidate, tree=tree,
                               state="awaiting_review", report=encode(report), error=None, updated=now())
        await app.store.update("runs", record["run_id"], error=None, updated=now())
        return await app.store.get("integrations", record["id"])

    async def _is_worktree(self, work):
        if not work.is_dir():
            return False
        top = await self.app.git.run("rev-parse", "--show-toplevel", cwd=work, check=False)
        return top.code == 0 and Path(top.text).resolve() == work.resolve()

    async def _pending_merge(self, work):
        return await self._is_worktree(work) and (await self.app.git.run(
            "rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=work, check=False)).code == 0

    async def _prepare(self, ticket_id: str, *, rebuild=False, resume=False, _owner=None) -> dict:
        app = self.app
        ticket = await app.find_ticket(ticket_id)
        async with self.prepare_locks.setdefault(ticket["id"], asyncio.Lock()):
            run = await app.selected_run(ticket["id"])
            if not run or run["state"] not in {"completed", "integrated"} or not run["final_oid"]:
                raise AgileCodeError("Finish the ticket's procedure and commit before integration.")
            old = await app.store.one("SELECT * FROM integrations WHERE run_id=? ORDER BY created DESC LIMIT 1", (run["id"],))
            target_oid = await self._target(run["base_branch"])
            auto = permits_automatic_integration(ticket, app.config.settings)
            existing = bool(old and await self._is_worktree(Path(old["workspace"])))
            pending = bool(existing and await self._pending_merge(Path(old["workspace"])))
            if old and (existing or old["candidate_oid"]):
                record = old
                report = decode(record["report"], {})
            else:
                identity = uid()
                work = app.storage / "integration" / identity
                record = {"id": identity, "ticket_id": ticket["id"], "run_id": run["id"],
                          "target_branch": run["base_branch"], "target_oid": target_oid,
                          "ticket_oid": run["final_oid"], "workspace": str(work), "state": "preparing",
                          "auto": int(auto), "report": "{}", "created": now(), "updated": now()}
                await app.store.insert("integrations", record)
                report = {"target_oid": target_oid, "ticket_oid": run["final_oid"],
                          "validation_attempts": [], "conflicts": []}
            identity = record["id"]
            work = Path(record["workspace"])
            try:
                # A merge performed outside AgileCode is still a merge.
                if (await app.git.run("merge-base", "--is-ancestor", run["final_oid"], target_oid, check=False)).code == 0:
                    await app.store.update("integrations", identity, candidate_oid=target_oid,
                                           target_oid=target_oid, tree=(await app.git.run("rev-parse", target_oid + "^{tree}")).text,
                                           report=encode(report), updated=now())
                    record = await app.store.get("integrations", identity)
                    await self._mark_integrated(record, "integrate:" + identity)
                    return await app.store.get("integrations", identity)
                if pending:
                    report["conflicts"] = await self._conflicts(work)
                    await app.store.update("integrations", identity, report=encode(report), updated=now())
                    if report["conflicts"]:
                        raise Conflict(record.get("error") or "Merge conflict: " + ", ".join(report["conflicts"]))
                    await app.git.run("commit", "-m", f"Integrate {ticket['key']}: {ticket['title']}", cwd=work)
                    record = await self._ready(record, report)
                elif existing and (await app.git.run("merge-base", "--is-ancestor",
                        run["final_oid"], await app.git.head(work), check=False)).code == 0:
                    # A committed conflict resolution is reusable after interruption.
                    record = await self._ready(record, report)
                elif not record.get("candidate_oid"):
                    cancellation_checkpoint()
                    if not existing:
                        await settle(app.git.add_worktree(work, None, target_oid))
                    report["strategy"] = ("fast_forward" if (await app.git.run(
                        "merge-base", "--is-ancestor", target_oid, run["final_oid"], check=False)).code == 0 else "merge")
                    try:
                        await self._merge(record, run["final_oid"], report)
                    finally:
                        await app.store.update("integrations", identity, report=encode(report), updated=now())
                    record = await self._ready(record, report)
                else:
                    await app.store.update("integrations", identity, state="awaiting_review", auto=int(auto), updated=now())
                    record = await app.store.get("integrations", identity)
                await app.store.update("integrations", identity, auto=int(auto), updated=now())
                record = await app.store.get("integrations", identity)
                app.events.emit(Event("IntegrationReady", ticket["id"], run["id"],
                    data={"integration_id":identity,"candidate_oid":record["candidate_oid"],"target_oid":record["target_oid"],"auto":bool(auto)}))
                if auto:
                    return await self.apply(identity, record["candidate_oid"], record["target_oid"], automatic=True, _owner=_owner)
                return record
            except asyncio.CancelledError:
                await self._record_preparation_failure(identity, report, "Integration interrupted; retained work is available for retry.")
                raise
            except Exception as exc:
                # Application may have refreshed the candidate against a newer target.
                current = await app.store.get("integrations", identity)
                if current["report"] != "{}":
                    report = decode(current["report"], {})
                return await self._blocked(current, report, str(exc))

    async def _blocked(self, record, report, error):
        current = await self._record_preparation_failure(record["id"], report, error)
        if current["state"] != "integrated":
            await self.app.store.update("runs", record["run_id"], error=error, updated=now())
            self.app.events.emit(Event("IntegrationBlocked", record["ticket_id"], record["run_id"],
                data={"integration_id":record["id"],"error":error,"conflicts":list(report.get("conflicts", {}))}))
        return current

    async def _conflict_record(self, ticket_id):
        ticket = await self.app.find_ticket(ticket_id)
        run = await self.app.selected_run(ticket["id"])
        if not run:
            raise AgileCodeError("Ticket has no execution.")
        record = await self.app.store.one(
            "SELECT * FROM integrations WHERE run_id=? ORDER BY created DESC LIMIT 1", (run["id"],))
        if not record:
            raise AgileCodeError(run.get("error") or "Ticket has no integration attempt. Use retry_integration.")
        return ticket, record

    async def get_merge_conflicts(self, ticket_id, path=None):
        ticket, record = await self._conflict_record(ticket_id)
        work = Path(record["workspace"])
        conflicts = await self._conflicts(work) if await self._pending_merge(work) else {}
        result = {"ticket":ticket["key"],"error":record.get("error"),"conflicts":list(conflicts)}
        if path is not None:
            if path not in conflicts:
                raise AgileCodeError("Path is not an unresolved merge conflict: " + path)
            if not self.app.git.eligible(path, tracked=True):
                raise AgileCodeError("Protected project path cannot be read or resolved by the PM: " + path)
            versions = {}
            for stage, entry in conflicts[path].items():
                side = {"1":"base","2":"ours","3":"theirs"}[stage]
                if entry["mode"] == "160000":
                    versions[side] = {"submodule":entry["oid"]}
                    continue
                data = (await self.app.git.run("cat-file", "blob", entry["oid"])).stdout
                try:
                    content = data.decode("utf-8")
                    if "\0" in content:
                        raise UnicodeError("binary")
                    versions[side] = {"content":content}
                except UnicodeError:
                    versions[side] = {"binary":True,"bytes":len(data)}
            result["path"] = path
            result["versions"] = versions
            result["note"] = "ours and theirs are Git index stages for this merge; inspect the contents before choosing."
        return result

    async def resolve_merge_conflicts(self, ticket_id, path, resolution, content=None):
        app = self.app
        ticket = await app.find_ticket(ticket_id)
        task = app.integration_tasks.get(ticket["id"])
        if task and not task.done():
            await asyncio.shield(task)
        owner = "integration:" + uid()
        async with app.coordinator.activity(ticket["id"], owner, "integration",
                check=lambda:app.require_eligible(ticket["id"], "integration")):
            async with self.prepare_locks.setdefault(ticket["id"], asyncio.Lock()):
                _, record = await self._conflict_record(ticket["id"])
                work = Path(record["workspace"])
                if not await self._pending_merge(work):
                    raise AgileCodeError("No pending merge. Use retry_integration.")
                conflicts = await self._conflicts(work)
                if path not in conflicts:
                    raise AgileCodeError("Path is not an unresolved merge conflict: " + path)
                if not app.git.eligible(path, tracked=True):
                    raise AgileCodeError("Protected project path cannot be resolved by the PM: " + path)
                file = work / path
                if not file.parent.resolve().is_relative_to(work.resolve()):
                    raise AgileCodeError("Conflict path points outside the merge worktree: " + path)
                args = ("--literal-pathspecs",)
                stage = {"ours":"2","theirs":"3"}.get(resolution)
                if resolution == "delete" or (stage and stage not in conflicts[path]):
                    await app.git.run(*args, "rm", "-f", "--", path, cwd=work)
                elif stage:
                    await app.git.run(*args, "checkout", "--" + resolution, "--", path, cwd=work)
                    await app.git.run(*args, "add", "--", path, cwd=work)
                elif resolution == "content":
                    if content is None:
                        raise AgileCodeError("Provide the resolved file content.")
                    if file.is_symlink() or (file.exists() and not file.is_file()):
                        raise AgileCodeError("Use ours, theirs, or delete for a non-regular file.")
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_text(content, encoding="utf-8")
                    await app.git.run(*args, "add", "--", path, cwd=work)
                else:
                    raise AgileCodeError("Resolution must be ours, theirs, delete, or content.")
                remaining = await self._conflicts(work)
                report = decode(record["report"], {})
                report["conflicts"] = remaining
                await app.store.update("integrations", record["id"], report=encode(report), updated=now())
                return {"ticket":ticket["key"],"resolved":path,"remaining":list(remaining),
                        "next":"Resolve remaining paths." if remaining else "Use retry_integration to commit the resolution and integrate."}

    async def _record_preparation_failure(self, identity, report, error):
        # Application owns the Git outcome. An interrupted prepare waiter cannot
        # turn integrated history or an uncertain target effect into a fresh
        # blocked candidate that recovery would no longer inspect.
        def record(c):
            current = c.execute('SELECT * FROM integrations WHERE id=?', (identity,)).fetchone()
            if current['state'] != 'integrated':
                state = current['state'] if current['state'] in {'applying', 'uncertain'} else 'blocked'
                c.execute("UPDATE integrations SET state=?,report=?,error=?,updated=? WHERE id=?",
                          (state, encode(report), error, now(), identity))
        await self.app.store.transaction(record)
        return await self.app.store.get('integrations', identity)

    async def apply(self, identity: str, expected_candidate: str, expected_target: str, *, automatic=False, _owner=None) -> dict:
        app = self.app
        record = await app.store.get('integrations',identity)
        if record['state'] == 'integrated':
            return record
        owner = _owner or 'integration:' + identity
        if _owner:
            return await self._apply_owned(identity,expected_candidate,expected_target,automatic=automatic,owner=owner)
        async with app.coordinator.activity(record['ticket_id'],owner,'integration',
                check=lambda:app.require_eligible(record['ticket_id'],'integration')):
            try:
                return await self._apply_owned(identity,expected_candidate,expected_target,automatic=automatic,owner=owner)
            except Exception as exc:
                current = await app.store.get("integrations", identity)
                return await self._blocked(current, decode(current["report"], {}), str(exc))

    async def _apply_owned(self, identity, expected_candidate, expected_target, *, automatic=False, owner):
        app = self.app
        record = await app.store.get('integrations',identity)
        # Admission and pause/move exclusion are one brief boundary. Once target
        # application is admitted, its actual Git and cleanup must settle.
        async with app.coordinator.lock:
            cancellation_checkpoint()
            reservation = app.coordinator.reservations.get(record['ticket_id'])
            if reservation and reservation.owner != owner:
                raise Conflict('Ticket control changed before target application was admitted.')
            facts = await app.require_eligible(record['ticket_id'],'integration')
            if facts['selected_run_id'] != record['run_id']:
                raise Conflict('Integration belongs to historical work, not the selected execution.')
            for activity in app.coordinator.activities.get(record['ticket_id'],[]):
                if activity.owner == owner:
                    activity.cancellable = False
        return await settle(self._apply_effect(identity,expected_candidate,expected_target,automatic=automatic),
                            preserve_result=current_cancellation() is not None)

    async def _apply_effect(self, identity, expected_candidate, expected_target, *, automatic=False):
        app = self.app
        async with self.apply_lock:
            cancellation_checkpoint()
            record = await app.store.get("integrations", identity)
            if record["state"] == "integrated": return record
            ticket = await app.find_ticket(record["ticket_id"])
            if automatic and not permits_automatic_integration(ticket, app.config.settings):
                return record
            if await app.git.branch() != record["target_branch"]:
                raise Conflict("The original checkout is on another branch. Check out " + record["target_branch"] + " before retrying.")
            target = await self._target(record["target_branch"])
            if (await app.git.run("merge-base", "--is-ancestor", record["ticket_oid"], target, check=False)).code == 0:
                await app.store.update("integrations", identity, candidate_oid=target, target_oid=target, updated=now())
                record = await app.store.get("integrations", identity)
                await self._mark_integrated(record, "integrate:" + identity)
                return await app.store.get("integrations", identity)
            expected_candidate = record["candidate_oid"]
            expected_target = target
            if not expected_candidate:
                raise Conflict("No committed merge candidate. Use retry_integration after resolving the Git error.")
            work = Path(record["workspace"])
            if await self._pending_merge(work):
                raise Conflict(record.get("error") or "A merge is in progress; resolve conflicts and use retry_integration.")
            if (await app.git.run("merge-base", "--is-ancestor", target, expected_candidate, check=False)).code != 0:
                # Merge the latest target into the committed candidate, preserving
                # PM resolutions. Git decides whether the merge succeeds.
                if not work.exists():
                    await settle(app.git.add_worktree(work, None, expected_candidate))
                report = decode(record["report"], {})
                report["target_oid"] = target
                report["strategy"] = "merge"
                try:
                    await self._merge(record, target, report)
                finally:
                    await app.store.update("integrations", identity, report=encode(report), updated=now())
                record = await self._ready(record, report)
                expected_candidate = record["candidate_oid"]
            await app.store.update("integrations", identity, target_oid=target, updated=now())
            record = await app.store.get("integrations", identity)
            operation_id = "integrate:" + identity
            async with policy_lock(app.store):
                # Recheck after awaited Git validation, ordered with both config
                # publication and ticket permission edits. Dispatch happens under
                # this short gate; Git itself settles after releasing the gate.
                ticket = await app.find_ticket(record['ticket_id'])
                if automatic and not permits_automatic_integration(ticket, app.config.settings):
                    return record
                cancellation_checkpoint()
                op = await app.store.one("SELECT * FROM operations WHERE id=?", (operation_id,))
                data = encode({"target":expected_target,"candidate":expected_candidate})
                if not op:
                    await app.store.insert("operations", {"id":operation_id,"kind":"integration_apply","owner_id":identity,
                        "data":data,"status":"prepared","created":now(),"updated":now()})
                else:
                    await app.store.update("operations", operation_id, data=data, status="prepared", result=None, updated=now())
                cancellation_checkpoint()
                await app.store.update("integrations", identity, state="applying", updated=now())
                # This is the final gate. After dispatch only settle and record
                # this Git effect; never abandon a partially applied target.
                try:
                    cancellation_checkpoint()
                except asyncio.CancelledError:
                    await app.store.update("integrations", identity, state="awaiting_review", updated=now())
                    await app.store.update("operations", operation_id, status="cancelled",
                        result=encode({"effect":"not_applied"}), updated=now())
                    raise
                apply_task = asyncio.create_task(app.git.run("merge", "--ff-only", "--no-autostash", "--no-overwrite-ignore", expected_candidate, check=False))
            try:
                merged = await settle(apply_task)
                if merged.code:
                    output = (merged.stdout + b"\n" + merged.stderr).decode(errors="replace").strip()
                    await app.store.update("integrations", identity, state="blocked", error=output, updated=now())
                    await app.store.update("operations", operation_id, status="failed", result=encode({"error":output}), updated=now())
                    return await self._blocked(record, decode(record["report"], {}), "Git merge failed: " + output)
                await self._mark_integrated(record, operation_id)
                task = asyncio.current_task()
                self._finishing_tasks.add(task)
                task.add_done_callback(self._finishing_tasks.discard)
            except BaseException:
                await app.store.update("integrations", identity, state="uncertain", error="Git application interrupted; retry or recover from Git history.", updated=now())
                raise
        # Optional destructive cleanup can wait after a correction. The target
        # and durable receipt above are the minimal consistency obligation.
        token = current_cancellation()
        if token is None or not token.cancelled:
            try:
                await self.cleanup(identity, _owned=True)
            except Exception as exc:
                await app.store.activity("CleanupFailed", {"error":str(exc)}, record["ticket_id"])
        return await app.store.get("integrations", identity)

    async def _mark_integrated(self, record, operation_id):
        # Integration and Done are one outcome, not separate approval steps.
        def finish(c):
            timestamp = now()
            c.execute("UPDATE integrations SET state='integrated',error=NULL,updated=? WHERE id=?", (timestamp,record["id"]))
            c.execute("UPDATE runs SET state='integrated',error=NULL,updated=? WHERE id=?", (timestamp,record["run_id"]))
            c.execute("UPDATE tickets SET state='Done',revision=revision+1,board_transition_id=?,updated=? "
                      "WHERE id=? AND selected_run_id=? AND state<>'Done'",
                      ('integration-complete:'+record['id'],timestamp,record['ticket_id'],record['run_id']))
            c.execute("UPDATE operations SET status='completed',result=?,updated=? WHERE id=?", (encode({"candidate":record["candidate_oid"]}),timestamp,operation_id))
        await self.app.store.transaction(finish)
        self.app.events.emit(Event("TicketIntegrated",record["ticket_id"],record["run_id"],data={"candidate":record["candidate_oid"]}))
        self.app.events.emit(Event("TicketChanged",record["ticket_id"],record["run_id"],data={"redundant_pm_notice":True}))

    async def _complete_board(self, record):
        # Older versions deferred the board movement. Finish only existing
        # pending continuations; new integrations already update Done atomically.
        origin = decode(record["report"], {}).get("completion_origin") or {}
        def finish(c):
            c.execute("UPDATE tickets SET state='Done',revision=revision+1,board_transition_id=?,updated=? "
                      "WHERE id=? AND selected_run_id=? AND state='In Progress' AND board_transition_id=?",
                      ('integration-complete:'+record['id'],now(),record['ticket_id'],record['run_id'],origin.get('transition_id','')))
            c.execute("UPDATE operations SET status='completed',updated=? WHERE id=?",
                      (now(),'integration-board:'+record['id']))
        await self.app.store.transaction(finish)

    async def cleanup(self, identity: str, *, _owned=False) -> dict:
        if _owned:
            return await self._cleanup(identity)
        record = await self.app.store.get('integrations',identity)
        owner = 'cleanup:' + identity
        async with self.app.coordinator.activity(record['ticket_id'],owner,'cleanup',cancellable=False):
            return await settle(self._cleanup(identity))

    async def _cleanup(self, identity: str) -> dict:
        app = self.app
        record = await app.store.get("integrations",identity)
        if record["state"] != "integrated": raise AgileCodeError("Cleanup is only available after successful integration.")
        run = await app.store.get("runs",record["run_id"])
        problems = []
        def proceeding():
            token = current_cancellation()
            if token and token.cancelled:
                warning = "Remaining cleanup deferred after interruption; retained owned resources."
                if warning not in problems:
                    problems.append(warning)
                return False
            return True
        runtime = app.runtimes.get(run["id"])
        if runtime:
            await settle(runtime.shell.close()); await settle(runtime.mcp.close())
        settings = app.config.settings
        if proceeding() and settings.remove_worktree_after_merge and Path(run["workspace"]).exists():
            try: await app.git.remove_worktree(Path(run["workspace"]),run["final_oid"])
            except Exception as exc: problems.append("Ticket worktree retained: "+str(exc))
        if proceeding() and settings.remove_checkpoints_after_merge:
            try: await app.checkpoints.cleanup(run["ticket_id"])
            except Exception as exc: problems.append("Checkpoint cleanup: "+str(exc))
        if proceeding() and settings.delete_branch_after_merge:
            try:
                actual = await app.git.run("rev-parse","--verify",f"refs/heads/{run['branch']}",check=False)
                if actual.code == 0:
                    if actual.text != run["final_oid"]: raise Conflict("Ticket branch moved after the reviewed commit.")
                    if proceeding():
                        await app.git.run("branch","-d",run["branch"])
            except Exception as exc: problems.append("Branch retained: "+str(exc))
        if proceeding() and Path(record["workspace"]).exists():
            try: await app.git.remove_worktree(Path(record["workspace"]),record["candidate_oid"])
            except Exception as exc: problems.append("Integration worktree retained: "+str(exc))
        # Candidate commit is now reachable from target; keep DB lineage, remove private ref.
        ref = f"refs/agilecode/integrations/{identity}"
        ref_oid = await app.git.run("rev-parse","--verify",ref,check=False)
        if proceeding() and ref_oid.code == 0 and ref_oid.text == record["candidate_oid"]:
            await app.git.run("update-ref","-d",ref,record["candidate_oid"])
        report = decode(record["report"],{})
        report["cleanup"] = {"completed_at":now(),"problems":problems,"branch_retained":not settings.delete_branch_after_merge}
        await app.store.update("integrations",identity,report=encode(report),updated=now())
        app.events.emit(Event("CleanupFinished",run["ticket_id"],run["id"],data=report["cleanup"]))
        return report["cleanup"]

    async def recover(self):
        app = self.app
        for record in await app.store.query("SELECT * FROM integrations WHERE state IN ('applying','uncertain')"):
            if record['ticket_id'] in app.coordinator.blocked_tickets:
                continue
            target = await self._target(record["target_branch"])
            if record["candidate_oid"] and (await app.git.run("merge-base", "--is-ancestor", record["candidate_oid"], target, check=False)).code == 0:
                await self._mark_integrated(record,"integrate:"+record["id"])
            else:
                await app.store.update("integrations",record["id"],state="blocked",error="Interrupted apply did not leave the recorded target OID. Inspect Git and rebuild deliberately.")
        for record in await app.store.query("SELECT * FROM integrations WHERE state='preparing'"):
            if record['ticket_id'] not in app.coordinator.blocked_tickets:
                await app.store.update('integrations', record['id'], state='blocked',
                    error='Engine stopped while preparing candidate. Candidate files and attempts retained; rebuild deliberately.')
        for op in await app.store.query("SELECT * FROM operations WHERE kind='integration_completion' AND status='pending'"):
            record = await app.store.get('integrations',op['owner_id'])
            if record['state'] == 'integrated' and record['ticket_id'] not in app.coordinator.blocked_tickets:
                await self._complete_board(record)

    async def close(self):
        for runtime in self.runtimes.values():
            await settle(runtime.shell.close()); await settle(runtime.mcp.close())
        self.runtimes.clear()
