"""Technical communication uses ordinary ticket processes, not engineering reviews."""
import asyncio
import json
from io import BytesIO
from pathlib import Path

import pytest
from pptx import Presentation
from pypdf import PdfWriter

from agilecode.core.application import Application
from agilecode.core.defaults import technical_communications_team
from agilecode.core.types import Settings, NATIVE_TOOL_NAMES, PRESENTATION_WRITE_TOOL_NAMES
from conftest import ScriptClient


TEAM_REF = "builtin:technical-communications"
PROCESSES = {
    "prepare-technical-presentation": [
        "technical-communications-lead", "technical-writer", "technical-illustrator",
        "technical-writer", "technical-editor",
    ],
    "prepare-technical-documentation": [
        "technical-communications-lead", "technical-writer", "technical-writer",
        "technical-illustrator", "technical-editor",
    ],
    "prepare-user-documentation": [
        "technical-communications-lead", "technical-writer", "technical-writer",
        "technical-illustrator", "technical-editor",
    ],
    "prepare-technical-illustrations": [
        "technical-communications-lead", "technical-illustrator",
        "technical-illustrator", "technical-editor",
    ],
}


def test_technical_communications_team_roles_processes_and_tools():
    team = technical_communications_team()
    assert {member.id for member in team.members} == {
        "technical-communications-lead", "technical-writer",
        "technical-illustrator", "technical-editor",
    }
    assert {process.id for process in team.processes} == set(PROCESSES)
    for process in team.processes:
        assert [step.team_member_id for step in process.steps] == PROCESSES[process.id]
        assert all(step.kind == "analysis" for step in process.steps)
        assert process.steps[-1].correction_target in {
            step.id for step in process.steps[:-1]
        }
    for member in team.members:
        assert set(member.allowed_tools) <= set(NATIVE_TOOL_NAMES)
        assert {"get_ticket", "read_file", "finish_step"} <= set(member.allowed_tools)
        assert "Do not perform independent engineering assessment" in member.system_prompt
    for role in ("technical-writer", "technical-illustrator", "technical-editor"):
        assert {"read_presentation", "render_presentation", *PRESENTATION_WRITE_TOOL_NAMES} <= set(
            team.member(role).allowed_tools
        )
    editor = team.member("technical-editor").system_prompt
    assert "Review and edit only the assigned communication deliverable" in editor
    assert "the merits of the design itself are not for you to assess" in editor


class PresentationClient(ScriptClient):
    """Exercise real presentation tool calls and ordinary process handoffs."""
    def action(self, messages):
        system = messages[0]["content"]
        results = {}
        for index, message in enumerate(messages):
            if message.get("role") != "tool":
                continue
            assistant = next(m for m in reversed(messages[:index]) if m.get("tool_calls"))
            call = next(c for c in assistant["tool_calls"] if c["id"] == message["tool_call_id"])
            result = json.loads(message["content"])
            assert result["status"] == "ok", result
            results[call["function"]["name"]] = result["data"]

        if "CURRENT STEP: Produce Slide Deck and Speaker Notes (analysis)" in system:
            if "create_presentation" not in results:
                return "create_presentation", {"path": "review.pptx"}
            if "add_slide" not in results:
                return "add_slide", {"path": "review.pptx", "notes": "Explain the existing system."}
            if "add_text" not in results:
                return "add_text", {
                    "path": "review.pptx", "slide": 1, "x": 1, "y": 1, "width": 8, "height": 1,
                    "text": "System overview",
                }
            if "read_presentation" not in results:
                return "read_presentation", {"path": "review.pptx"}
            if "render_presentation" not in results:
                return "render_presentation", {"path": "review.pptx"}
        elif "CURRENT STEP: Review and Edit Presentation (analysis)" in system:
            if "read_presentation" not in results:
                return "read_presentation", {"path": "review.pptx"}
            assert results["read_presentation"]["slide_count"] == 1
            if "render_presentation" not in results:
                return "render_presentation", {"path": "review.pptx"}
        elif "CURRENT STEP: Commit Work (commit)" in system:
            if "final_commit" not in results:
                return "final_commit", {"message": "Add technical briefing"}
        return "finish_step", {
            "status": "PASS", "summary": "Completed assigned communication step",
            "output": "The requested communication material is review.pptx.",
        }


@pytest.mark.asyncio
async def test_presentation_ticket_uses_communications_process(repository, tmp_path, monkeypatch):
    async def fake_render(data):
        deck = Presentation(BytesIO(data))
        pdf = PdfWriter()
        for _ in deck.slides:
            pdf.add_blank_page(width=960, height=540)
        buffer = BytesIO()
        pdf.write(buffer)
        return buffer.getvalue()

    # This tests delegation and the actual authoring/inspection tools without
    # requiring the external Linux renderer; its own integration tests cover it.
    monkeypatch.setattr("agilecode.runtime.presentation_tools.render_pdf", fake_render)
    app = Application(repository, tmp_path / "global", client=PresentationClient())
    await app.open(initialize=True)
    try:
        await app.config.save(Settings(autonomy="full"))
        teams = await app.project_manager._list_teams({}, "catalog")
        entry = next(item for item in teams if item["ref"] == TEAM_REF)
        assert {process["id"] for process in entry["team"]["processes"]} == set(PROCESSES)

        ticket = await app.create_ticket(
            "Prepare technical presentation",
            "Prepare review.pptx with a system overview and speaker notes.",
            team_ref=TEAM_REF, process_id="prepare-technical-presentation",
        )
        await app.move_ticket(ticket["id"], "Ready")
        run = await app.start_ticket(ticket["id"])
        finished = await asyncio.wait_for(app.wait_for_run(run["id"]), 30)
        assert finished["state"] == "completed", finished
        assert finished["final_oid"]
        deck = Presentation(Path(run["workspace"]) / "review.pptx")
        assert deck.slides[0].shapes[0].text == "System overview"
        assert deck.slides[0].notes_slide.notes_text_frame.text == "Explain the existing system."
        candidate = await app.prepare_integration(ticket["id"])
        assert candidate["state"] == "awaiting_review"
        await app.approve_integration(candidate["id"], candidate["candidate_oid"], candidate["target_oid"])
        assert (await app.find_ticket(ticket["id"]))["state"] == "Done"
        assert (repository / "review.pptx").is_file()
        assert not (repository / "review.pdf").exists()
    finally:
        await app.close()
