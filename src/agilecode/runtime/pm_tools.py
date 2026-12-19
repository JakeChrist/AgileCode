"""Project-manager tool schemas and thin model-facing bindings."""
from __future__ import annotations
from typing import Literal
from pydantic import Field, create_model
from agilecode.core.types import DataModel
from agilecode.runtime.tools import Tool
from agilecode.adapters.shell import PersistentShell
from agilecode.application.services.git_commands import run_git_command

PM_SESSION_ID = "project-manager"


class EmptyArgs(DataModel):
    pass


class TicketArgs(DataModel):
    ticket: str = Field(min_length=1)


class MergeConflictsArgs(TicketArgs):
    path: str | None = Field(default=None, description="Omit to list conflicts; provide a conflicting path to inspect its Git index versions.")


class ResolveMergeConflictsArgs(TicketArgs):
    path: str = Field(min_length=1)
    resolution: Literal["ours", "theirs", "delete", "content"]
    content: str | None = Field(default=None, description="Complete resolved text; required only for resolution=content.")


class StepAttemptArgs(TicketArgs):
    attempt: str = Field(min_length=1)


class StepConversationArgs(TicketArgs):
    attempt: str | None = None
    before: int | None = Field(default=None, ge=0)
    after: int | None = Field(default=None, ge=0)
    limit: int | None = Field(default=None, ge=1)


class TicketFileArgs(TicketArgs):
    path: str = Field(min_length=1)
    start_line: int = Field(default=1, ge=1)
    end_line: int | None = Field(default=None, ge=1)


class TicketFileListArgs(TicketArgs):
    recursive: bool = True


class TicketNoteArgs(TicketArgs):
    text: str = Field(min_length=1, max_length=20000)


class TicketFeedbackArgs(TicketArgs):
    text: str = Field(min_length=1, description="Feedback for the active ticket step agent.")
    interrupt: bool = Field(default=False, description="Interrupt the current generation to deliver urgent feedback; otherwise use the existing queued feedback behavior.")


class CancelTicketArgs(TicketArgs):
    reason: str = Field(
        min_length=1, max_length=20000,
        description="Reason for cancelling the ticket. This is saved as a ticket note.",
    )


class ArchiveTicketArgs(TicketArgs):
    archived: bool = True


class StartTicketArgs(TicketArgs):
    provider_id: str | None = Field(default=None, description=(
        "Omit unless the user explicitly requested a provider for this ticket. "
        "Never copy the current default into the ticket."))


class ListTicketsArgs(DataModel):
    query: str = ""
    include_archived: bool = False


class EpicArgs(DataModel):
    epic_id: str = Field(min_length=1)


class CreateEpicArgs(EpicArgs):
    title: str = Field(min_length=1)
    description: str = Field(default="")
    completion_criteria: str = Field(default="")


class UpdateEpicArgs(EpicArgs):
    title: str | None = Field(default=None, min_length=1)
    description: str | None = Field(default=None)
    completion_criteria: str | None = Field(default=None)
    status: Literal["Active", "Completed", "Archived"] | None = None


class CreateTicketArgs(DataModel):
    title: str = Field(
        min_length=1,
        description="Short, actionable title identifying one discrete, self-contained unit of work.",
    )
    description: str = Field(
        default="",
        description=(
            "Describe one small, discrete, self-contained task with a coherent outcome, known context, "
            "and constraints in readable Markdown. Before creating it, ask whether the work contains "
            "smaller, independently meaningful tasks and whether a competent developer or relevant "
            "specialist familiar with the project would need more than one working day to complete "
            "and verify it. Aim for an afternoon's work. If either answer is yes, decompose and "
            "reassess the proposed subtasks. An entire feature or subsystem is not one small ticket "
            "just because it has one named deliverable. Do not split a cohesive change by individual "
            "code lines, files, or process steps. Keep genuine prerequisites as dependencies. "
            "Explicitly specify the deliverables and objective completion criteria in this description: "
            "identify the repository files or locations to create or update, their expected content, and "
            "how completion will be verified. Analysis, requirements, design, decisions, and verification "
            "results must be persisted as repository documents before the ticket's final commit; "
            "conversation output alone is insufficient. Do not prescribe unestablished future decisions "
            "or invent production-code changes for an analysis task."
        ),
    )
    team_ref: str = Field(
        min_length=1,
        description="Required: explicitly select the appropriate team after considering the available teams and procedures.",
    )
    process_id: str = Field(
        min_length=1,
        description="Required: explicitly select the appropriate process belonging to the chosen team.",
    )
    parent_id: str | None = None
    provider_id: str | None = Field(default=None, description=(
        "Omit unless the user explicitly requested a provider for this ticket. "
        "Never copy the current default into the ticket."))
    epic_id: str | None = None
    priority: int = 0


class BeginCheckpointReviewArgs(DataModel):
    checkpoint: Literal["SRR", "PDR", "CDR", "TRR", "SAR"]
    ticket: str = Field(min_length=1, description="Completed presentation preparation ticket key.")
    presentation_path: str = Field(
        min_length=1, description="Repository-relative editable .pptx slide deck path."
    )


class EditTicketArgs(DataModel):
    ticket: str = Field(min_length=1)
    title: str | None = Field(default=None, min_length=1)
    description: str | None = Field(default=None)
    team_ref: str | None = None
    process_id: str | None = None
    provider_id: str | None = Field(default=None, description=(
        "Omit unless the user explicitly requested a provider for this ticket. "
        "Never copy the current default into the ticket."))
    epic_id: str | None = None
    priority: int | None = None
    merge_auto: bool | None = None


class MoveTicketArgs(DataModel):
    ticket: str = Field(min_length=1)
    state: Literal["Backlog", "Ready", "In Progress", "Done", "Cancelled"]
    position: float | None = None


class DependencyArgs(DataModel):
    ticket: str = Field(min_length=1)
    depends_on: str = Field(min_length=1)


class AnswerTicketArgs(DataModel):
    wait_id: str = Field(min_length=1)
    answer: str = Field(min_length=1)


class PMStateArgs(DataModel):
    goals: list[str] | None = Field(
        default=None, description="Durable project objectives, distinct from the current work plan.",
    )
    plan: list[str] | None = Field(
        default=None,
        description=(
            "The evolving strategic plan for the entire project: objectives, intended "
            "capabilities, required engineering activities, major deliverables, milestones, "
            "risks, dependencies, and completion criteria. Translate planned activities "
            "into tactical tickets and revise the strategic plan using their results."
        ),
    )
    current_activity: str | None = Field(default=None)


class GitArgs(DataModel):
    command: str = Field(min_length=1)
    ticket: str | None = Field(default=None, description="Optional ticket key; omit to operate in the original checkout.")


class CallbackTool(Tool):
    def __init__(self, name: str, description: str, arguments: type[DataModel], callback):
        self.name = name
        self.description = description
        self.arguments = arguments
        self.callback = callback
        self.uncertain_on_interrupt = not name.startswith(("list_", "get_", "read_"))

    async def execute(self, args, execution_id):
        return await self.callback(args, execution_id)


class ProjectGitCommandTool(Tool):
    uncertain_on_interrupt = True
    name = "git_command"
    description = "Run local Git commands in the original checkout or selected ticket worktree, including staging, committing, merging, restoring and cleaning files. Remote operations and remote-tracking references are blocked. Never touch .agilecode; use explicit source paths for staging and cleanup."
    arguments = GitArgs

    def __init__(self, git, pm=None):
        self.git, self.pm = git, pm

    async def execute(self, args, execution_id):
        if self.pm is None:
            return await run_git_command(args["command"], git=self.git)
        workspace, lock = await self.pm._writable_scope(args.get("ticket"))
        async with lock:
            return await run_git_command(args["command"], git=self.git, cwd=workspace.root)


class ProjectWorkspaceTool(Tool):
    """Reuse the normal file tools with an optional ticket workspace."""
    requires_approval = True
    uncertain_on_interrupt = True

    def __init__(self, pm, tool_type):
        self.pm, self.tool_type = pm, tool_type
        self.name = tool_type.name
        self.description = tool_type.description + " Supply ticket to operate in that ticket's worktree."
        self.arguments = create_model(
            "Project" + tool_type.arguments.__name__, __base__=tool_type.arguments,
            ticket=(str | None, Field(default=None, description="Ticket key; omit for the original checkout.")),
        )

    async def execute(self, args, execution_id):
        values = dict(args)
        workspace, lock = await self.pm._writable_scope(values.pop("ticket", None))
        tool = self.tool_type(workspace, lock, store=self.pm.app.store)
        return await tool.execute(values, execution_id)


class ProjectCommandTool(Tool):
    name = "run_command"
    description = "Execute a foreground Bash command in the original checkout or a selected ticket worktree. Each call uses a fresh shell. Never touch .agilecode."
    arguments = GitArgs
    requires_approval = True
    uncertain_on_interrupt = True

    def __init__(self, pm):
        self.pm = pm

    async def execute(self, args, execution_id):
        workspace, lock = await self.pm._writable_scope(args.get("ticket"))
        settings = self.pm.app.config.settings
        shell = PersistentShell(workspace, preview_bytes=settings.command_preview_bytes)
        async with lock:
            try:
                result = await shell.execute(args["command"], timeout=settings.shell_command_timeout_seconds)
                return {"status": "completed", "exit_code": result.exit_code, "cwd": result.cwd,
                        "output": result.output, "partial": result.truncated}
            finally:
                await shell.close()


