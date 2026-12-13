"""Explicit role tool sets. Construction does not drive conversations."""
from __future__ import annotations
from agilecode.adapters.workspace import Workspace
from agilecode.runtime import tools as toolset
from agilecode.runtime.tools import Tool, ToolManager, ListFilesTool, ReadFileTool, CodeSearchTool, LoadSkillTool, CreateTicketTool
from agilecode.runtime.presentation_tools import presentation_write_tools, ReadPresentationTool, RenderPresentationTool
from agilecode.runtime.pm_tools import PM_SESSION_ID
from agilecode.runtime.pm_tools import EmptyArgs, TicketArgs, MergeConflictsArgs, ResolveMergeConflictsArgs, StepAttemptArgs, StepConversationArgs, TicketFileArgs, TicketFileListArgs, TicketNoteArgs, TicketFeedbackArgs, CancelTicketArgs, ArchiveTicketArgs, StartTicketArgs, ListTicketsArgs, EpicArgs, CreateEpicArgs, UpdateEpicArgs, CreateTicketArgs, EditTicketArgs, MoveTicketArgs, DependencyArgs, AnswerTicketArgs, PMStateArgs, BeginCheckpointReviewArgs, GitArgs, CallbackTool, ProjectGitCommandTool


def pm_tool_settings(pm):
    # PM authority is deliberately independent of ticket-member tool ACLs.
    return pm.app.config.settings.model_copy(update={"tool_rules": {}, "autonomy": "full"})


def pm_currently_exposed(pm, name):
    if name in {"answer_ticket_question", "list_pending_ticket_questions"}:
        return pm.settings.answer_ticket_questions
    if name == "archive_ticket":
        return pm.settings.allow_archive
    if name == "delete_ticket":
        return pm.settings.allow_delete
    return True



def project_manager_tools(pm):
    scope = Workspace(pm.app.root, pm.app.root, pm.app.global_root,
                      read_limit=pm.app.config.settings.file_read_page_bytes)
    tools: list[Tool] = [
        ListFilesTool(scope),
        ReadFileTool(scope),
        ReadPresentationTool(scope),
        CodeSearchTool(scope, pm.app.git, lambda: pm.app.config.settings),
        ProjectGitCommandTool(pm.app.git),
        toolset.WriteFileTool(scope, pm.app.git.admin_lock, store=pm.app.store),
        toolset.EditFileTool(scope, pm.app.git.admin_lock, store=pm.app.store),
        toolset.MovePathTool(scope, pm.app.git.admin_lock, store=pm.app.store),
        toolset.DeletePathTool(scope, pm.app.git.admin_lock, store=pm.app.store),
        LoadSkillTool(pm.app.skills, pm._effective_skills()),
        CallbackTool("list_tickets", "List project tickets and their current board state.", ListTicketsArgs, pm._list_tickets),
        CallbackTool("get_ticket", "Read a ticket's description, notes, dependencies, execution status and results.", TicketArgs, pm._get_ticket),
        CallbackTool("get_merge_conflicts", "Read the actual Git integration error and unresolved paths. Provide a path to read its base, ours, and theirs versions.", MergeConflictsArgs, pm._get_merge_conflicts),
        CallbackTool("resolve_merge_conflicts", "Resolve and stage one conflicting path in the isolated merge worktree: choose ours, theirs, delete, or supply complete resolved text. Does not edit the original checkout. Use retry_integration when all paths are resolved.", ResolveMergeConflictsArgs, pm._resolve_merge_conflicts),
        CallbackTool("retry_integration", "Retry Git integration of the retained committed ticket, without repeating its team procedure. Returns the actual Git error if blocked; successful integration marks the ticket Done.", TicketArgs, pm._retry_integration),
        CallbackTool("get_step_output", "Read the full structured output of a specified ticket step attempt, including rejected attempts. Use get_ticket to discover attempt IDs.", StepAttemptArgs, pm._get_step_output),
        CallbackTool("get_step_conversation", "Read paginated messages, tool calls, tool results, and available in-flight text from a ticket step. Defaults to the latest attempt; specify an attempt ID for history.", StepConversationArgs, pm._get_step_conversation),
        CallbackTool("list_ticket_files", "List files in a ticket's active worktree without changing them.", TicketFileListArgs, pm._list_ticket_files),
        CallbackTool("read_ticket_file", "Read a file in a ticket's active worktree without changing it. Supports line-range reads.", TicketFileArgs, pm._read_ticket_file),
        CallbackTool("submit_ticket_feedback", "Send feedback or a correction directly to a ticket's current step conversation. Use for actionable guidance or to correct a misunderstanding; does not edit the ticket description or start a new run. Feedback is identified as coming from the Project Manager. By default it is queued; set interrupt=true if an immediate correction is necessary. Returns the delivery acknowledgement or an error if no active execution/step exists.", TicketFeedbackArgs, pm._submit_ticket_feedback),
        CallbackTool("add_ticket_note", "Append a permanent note to a ticket to document a decision, reason, or important context.", TicketNoteArgs, pm._add_ticket_note),
        CallbackTool("create_epic", "Organize one bounded engineering outcome with its own completion criteria. Connect related tactical tickets to strategic objectives and adjust epic boundaries as evidence develops. Epics do not execute.", CreateEpicArgs, pm._create_epic),
        CallbackTool("get_epic", "Inspect an epic's purpose, completion criteria and associated ticket progress.", EpicArgs, pm._get_epic),
        CallbackTool("list_epics", "List epics with their status and ticket progress.", EmptyArgs, pm._list_epics),
        CallbackTool("update_epic", "Edit an epic's purpose, completion criteria or status after evaluating progress.", UpdateEpicArgs, pm._update_epic),
        CallbackTool("delete_epic", "Delete only an epic grouping and detach its tickets. All tickets, their keys, work, history, dependencies, branches and worktrees are preserved. The deleted epic ID remains reserved and cannot be reused.", EpicArgs, pm._delete_epic),
        CallbackTool("list_teams", "List configured teams and processes available for ticket assignment.", EmptyArgs, pm._list_teams),
        CallbackTool("list_providers", "List global Provider Pool entries and the current default provider.", EmptyArgs, pm._list_providers),
        CallbackTool("create_ticket", "Create one small, discrete, self-contained ticket in Backlog for a coherent outcome that can be independently completed, verified, and integrated once genuine dependencies are satisfied. Split separately deliverable changes into distinct tickets while keeping necessary cross-file changes together. Tickets may involve focused evidence, requirements, architecture, decisions, code, or verification. The description must explicitly specify repository-file deliverables, their expected content, and objective completion criteria. Analysis results must be persisted as repository documents before the ticket's final commit; conversation output alone is insufficient. Explicitly choose and provide team_ref and process_id for the actual task after considering the available teams and procedures; use list_teams to inspect options when needed. Do not rely on project defaults. Translate strategic activities into actionable tickets as their scope and prerequisites become understood. Relate each ticket to its strategic objective through its description or epic. epic_id optionally generates an EpicID-NN key; PM-created tickets use automatic integration.", CreateTicketArgs, pm._create_ticket),
        CallbackTool("edit_ticket", "Edit ticket fields, including description, team_ref and process_id outside In Progress. Changing those execution inputs requires a fresh run. Set epic_id to an empty string to detach an unstarted ticket from an epic.", EditTicketArgs, pm._edit_ticket),
        CallbackTool("move_ticket", "Move or reorder a ticket on the board, including explicitly overriding its status to Done when platform bookkeeping is wrong. Normal successful integration automatically marks tickets Done. Use retry_integration for actual Git failures. A board override does not perform a merge.", MoveTicketArgs, pm._move_ticket),
        CallbackTool("add_dependency", "Make one ticket depend on another.", DependencyArgs, pm._add_dependency),
        CallbackTool("remove_dependency", "Remove an existing ticket dependency.", DependencyArgs, pm._remove_dependency),
        CallbackTool("start_ticket", "Start a Ready ticket, optionally assigning a Provider Pool entry first, subject to the PM concurrency limit. Replacing a stopped or revised run deletes previous execution history and resources, preserving the ticket itself. Use resume_ticket to continue unchanged retained work instead.", StartTicketArgs, pm._start_ticket),
        CallbackTool("pause_ticket", "Pause one ticket execution. This does not pause the Project Manager.", TicketArgs, pm._pause_ticket),
        CallbackTool("resume_ticket", "Explicitly resume the selected paused or cancelled ticket execution from its retained progress, subject to the PM concurrency limit.", TicketArgs, pm._resume_ticket),
        CallbackTool("cancel_ticket", "Move a ticket to the Cancelled board state, cancelling but retaining its run and recording the reason as a ticket note. This does not stop the Project Manager.", CancelTicketArgs, pm._cancel_ticket),
        CallbackTool("begin_checkpoint_review", "Begin a configured formal engineering checkpoint after its presentation ticket is Done. Pause ticket execution, retain the PM conversation for an interactive slide briefing and stakeholder Go/No-Go.", BeginCheckpointReviewArgs, pm._begin_checkpoint_review),
        CallbackTool("update_project_manager_state", "Record durable goals and the evolving strategic plan for the entire project. Translate strategic activities into tactical tickets and revise the plan using engineering evidence and ticket results.", PMStateArgs, pm._update_state),
    ]
    allowed = [tool.name for tool in tools]
    if pm.settings.answer_ticket_questions:
        tools += [
            CallbackTool("list_pending_ticket_questions", "List unresolved questions/approvals from ticket executions.", EmptyArgs, pm._pending_questions),
            CallbackTool("answer_ticket_question", "Answer a pending ticket question/approval on behalf of the project manager.", AnswerTicketArgs, pm._answer_ticket),
        ]
        allowed += ["list_pending_ticket_questions", "answer_ticket_question"]
    if pm.settings.allow_archive:
        tools.append(CallbackTool("archive_ticket", "Archive or unarchive a ticket. Set archived to false to unarchive.", ArchiveTicketArgs, pm._archive_ticket))
        allowed.append("archive_ticket")
    if pm.settings.allow_delete:
        tools.append(CallbackTool("delete_ticket", "Permanently delete an eligible ticket and its owned resources.", TicketArgs, pm._delete_ticket))
        allowed.append("delete_ticket")
    manager = ToolManager(
        tools,
        allowed,
        store=pm.app.store,
        events=pm.app.events,
        settings=lambda: pm_tool_settings(pm),
        session_id=PM_SESSION_ID,
    )

    manager.current_exposure = lambda name: pm_currently_exposed(pm, name)
    return manager



def ticket_tools(processor, step, ctx, runtime, *, wait, gate, commit):
    member = ctx.team.member(step.team_member_id)
    tool_objects = [
        toolset.GetTicketTool(ctx.ticket),
        toolset.ListFilesTool(runtime.workspace),
        toolset.ReadFileTool(runtime.workspace),
        ReadPresentationTool(runtime.workspace),
        RenderPresentationTool(runtime.workspace, processor.store, ctx.ticket["id"]),
        *presentation_write_tools(runtime.workspace, runtime.write_lock, store=processor.store),
        toolset.CodeSearchTool(runtime.workspace, processor.git, processor.settings),
        toolset.WriteFileTool(runtime.workspace, runtime.write_lock, store=processor.store),
        toolset.EditFileTool(runtime.workspace, runtime.write_lock, store=processor.store),
        toolset.MovePathTool(runtime.workspace, runtime.write_lock, store=processor.store),
        toolset.DeletePathTool(runtime.workspace, runtime.write_lock, store=processor.store),
        toolset.RunCommandTool(runtime.shell, processor.settings, ctx.attempt["id"], runtime.write_lock),
        toolset.ReadJobOutputTool(processor.store, ctx.ticket["id"]),
        toolset.StopJobTool(runtime.shell),
        toolset.ReadArtifactTool(processor.store, ctx.ticket["id"]),
        toolset.GitCommandTool(
            runtime.shell,
            processor.settings,
            ctx.attempt["id"],
            runtime.write_lock,
        ),
        toolset.LoadSkillTool(processor.skills, member.skills),
        toolset.CreateTicketTool(processor.create_ticket),
        toolset.UpdateProgressTool(processor.store, ctx.ticket["id"], ctx.attempt["id"]),
        toolset.RecordCheckTool(ctx, processor.git, runtime.workspace, processor.store),
        toolset.AskUserTool(wait),
        toolset.FinishStepTool(gate, pass_only=step.kind == "implement"),
        toolset.FinalCommitTool(commit, runtime.write_lock),
    ]
    tool_objects.extend(
        toolset.MCPTool(runtime.mcp, alias, remote)
        for alias, remote in runtime.mcp.tools.items()
    )
    if runtime.mcp.connections:
        tool_objects.append(toolset.MCPReadResourceTool(runtime.mcp))
    # Reading the original ticket is available to every ticket step, including
    # steps from previously saved team/process snapshots.
    allowed_tools = list(dict.fromkeys([*member.allowed_tools, "get_ticket"]))
    manager = toolset.ToolManager(
        tool_objects,
        allowed_tools,
        store=processor.store,
        events=processor.events,
        settings=processor.settings,
        session_id=ctx.attempt["session_id"],
        ticket_id=ctx.ticket["id"],
        run_id=ctx.run["id"],
        attempt_id=ctx.attempt["id"],
        wait=wait,
        shell=runtime.shell,
        check=runtime.control.check,
    )
    return manager


def discussion_tools(app, discussion_id, session):
    scope = Workspace(app.root, app.root, app.global_root, read_limit=app.config.settings.file_read_page_bytes)
    return ToolManager([ReadFileTool(scope), ReadPresentationTool(scope), ListFilesTool(scope),
        CodeSearchTool(scope, app.git, lambda: app.config.settings), LoadSkillTool(app.skills, ["*"]),
        CreateTicketTool(app.create_ticket, discussion_id)],
        ["read_file", "read_presentation", "list_files", "code_search", "load_skill", "create_ticket"],
        store=app.store, events=app.events, settings=lambda: app.config.settings, session_id=session)
