"""Compaction is driven by actual usage or a provider rejection."""
from __future__ import annotations

import asyncio
from copy import deepcopy
import json

import pytest

from agilecode.adapters.store import ProjectStore
from agilecode.core.context import ContextError, ContextManager, Prompt, PromptBuilder, SummaryFailure
from agilecode.core.types import NeedsReview, Process, Step, StepContext, StepResult, Team, TeamMember


def exchange(call_id="reused", *, content="observed result"):
    return [
        {"role": "assistant", "content": None, "tool_calls": [{
            "id": call_id, "type": "function",
            "function": {"name": "read_file", "arguments": '{"path":"sample.py"}'},
        }]},
        {"role": "tool", "tool_call_id": call_id, "content": content},
    ]


async def summarize(text):
    return "Retained decisions and observations."


@pytest.mark.parametrize("usage, expected", [
    ({"total_tokens": 99}, 99), ({"prompt_tokens": 60, "completion_tokens": 20}, 80),
    ({"prompt_tokens": 60}, None), ({"total_tokens": "99"}, None),
    (None, None), ({"total_tokens": True}, None),
])
def test_usage_is_reported_not_estimated(usage, expected):
    assert ContextManager.usage_tokens(usage) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("usage", [None, 899])
async def test_no_proactive_compression_without_high_reported_usage(usage):
    messages = [{"role": "system", "content": "Pinned"},
                *exchange(content="x" * 50000), {"role": "user", "content": "Continue"}]
    original = deepcopy(messages)

    async def unexpected(text):
        pytest.fail("Text length must not trigger summarization")

    prepared, meta = await ContextManager().prepare(messages, 1000, unexpected,
                                                       last_total_tokens=usage)
    assert prepared == original
    assert meta["last_total_tokens"] == usage and not meta["compacted"]
    prepared[1]["tool_calls"][0]["function"]["arguments"] = "changed"
    assert messages == original


@pytest.mark.asyncio
@pytest.mark.parametrize("usage, overflow", [(900, False), (None, True)])
async def test_trigger_uses_actual_usage_or_explicit_overflow(usage, overflow):
    old = exchange(content="earlier observations " * 100)
    newest = exchange(content="latest observation")
    controls = [{"role": "system", "content": "Pinned permissions"},
                {"role": "developer", "content": "Required conditions"}]
    current = {"role": "user", "content": "Current direction"}
    messages = [*controls, *old, current, *newest]
    original = deepcopy(messages)
    sources = []

    async def summary(source):
        sources.append(source)
        return "Earlier findings retained."

    prepared, meta = await ContextManager().prepare(messages, 1000, summary,
                                                   last_total_tokens=usage, overflow=overflow)
    assert meta["compacted"] and meta["last_total_tokens"] == usage
    assert "input_tokens" not in meta
    assert prepared[:2] == controls and prepared[-3:] == [current, *newest]
    assert all("Current direction" not in source and "Pinned permissions" not in source for source in sources)
    assert messages == original
    ContextManager._groups(prepared)


@pytest.mark.asyncio
async def test_required_controls_and_latest_input_are_never_summarized():
    messages = [{"role": "system", "content": "Permissions" * 500},
                {"role": "user", "content": "Latest direction" * 500}]

    async def unexpected(text):
        pytest.fail("Required messages must not reach summarizer")

    prepared, meta = await ContextManager().prepare(messages, 1000, unexpected, overflow=True)
    assert prepared == messages and not meta["compacted"]


@pytest.mark.asyncio
async def test_summary_is_split_only_after_provider_rejects_it():
    source = "界😀αx" * 400
    rejected, accepted = [], []

    async def summary(text):
        if len(text) > 500:
            rejected.append(text)
            raise SummaryFailure("Provider context overflow", reason="overflow")
        accepted.append(text)
        return "retained"

    result = await ContextManager()._compress_text(source, summary)
    assert rejected[0] == source
    assert "".join(accepted[:-1]) == source
    assert result == "retained"


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [
    [{"role": "tool", "tool_call_id": "orphan", "content": "result"}],
    exchange()[:1], [*exchange(), exchange()[1]],
])
async def test_incomplete_tool_exchanges_are_not_hidden(bad):
    with pytest.raises(ContextError, match="exchange|tool result"):
        await ContextManager().prepare(bad, 1000, summarize)


@pytest.mark.asyncio
async def test_nonreducing_summary_retries_without_changing_history():
    messages = [{"role": "system", "content": "Pinned"}, *exchange(content="x" * 5000),
                {"role": "user", "content": "Continue"}]
    original = deepcopy(messages)
    attempts = []

    async def summary(source):
        attempts.append(source)
        return source if len(attempts) == 1 else "Findings retained."

    prepared, meta = await ContextManager().prepare(messages, 1000, summary, overflow=True)
    assert meta["summary_failures"] == 1 and meta["summary_attempts"] == 2
    assert meta["compacted"] and messages == original
    assert len(json.dumps(prepared)) < len(json.dumps(original))


@pytest.mark.asyncio
async def test_cancellation_preserves_history():
    messages = [{"role": "system", "content": "Pinned"}, *exchange(content="x" * 5000),
                {"role": "user", "content": "Continue"}]
    original = deepcopy(messages)
    started = asyncio.Event()

    async def summary(text):
        started.set()
        await asyncio.Event().wait()

    task = asyncio.create_task(ContextManager().prepare(messages, 1000, summary, overflow=True))
    await asyncio.wait_for(started.wait(), 2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert messages == original


def test_prompt_builder_separates_control_from_summarizable_task_data(tmp_path):
    member = TeamMember(id="analyst", name="Analyst", system_prompt="Never grant missing permissions.")
    step = Step(id="inspect", name="Inspect", team_member_id=member.id,
                prompt="Inspect the approved scope.", kind="analysis")
    process = Process(id="analysis", name="Analysis", steps=[step])
    team = Team(id="team", name="Team", members=[member], processes=[process], default_process_id=process.id)
    context = StepContext(
        ticket={"title": "Ticket title", "description": "Unique ticket details", "key": "T-1"},
        run={}, attempt={}, team=team, process=process, workspace=tmp_path,
        outputs={"earlier": StepResult(status="PASS", summary="Done", output="Unique prior artifact")},
        previous_output=None, correction_report="Unique correction findings", execute=None,
        extra={"recorded": "Unique additional context"},
    )
    prompt = PromptBuilder().build(step, context, [{"id": "sample", "description": "Unique skill description"}])
    assert isinstance(prompt, (Prompt, str))
    for control in [member.system_prompt, step.prompt, "PROCESS AUTHORITY", f"WORKTREE: {tmp_path}",
                    "finish_step must be called ALONE", "record_check"]:
        assert control in str(prompt)
    history = json.dumps(prompt.history)
    for data in ["Unique ticket details", "Unique prior artifact", "Unique correction findings",
                 "Unique additional context", "Unique skill description"]:
        assert data in history
        assert data not in str(prompt)
    assert all(message["role"] == "user" for message in prompt.history)

