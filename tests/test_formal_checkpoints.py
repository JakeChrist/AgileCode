"""User-enabled, PM-managed engineering checkpoints do not impose phase gates."""
import asyncio
from io import BytesIO
from urllib.parse import unquote, urlparse

from pptx import Presentation
from pptx.util import Inches
from pypdf import PdfReader, PdfWriter

import pytest

from agilecode.core.application import Application
from agilecode.core.types import AgileCodeError
from test_project_manager import ProjectManagerClient
from test_ticket_pause import PausableClient
from test_git_recovery import setup_run


@pytest.mark.asyncio
async def test_pm_checkpoint_review_and_user_decisions(repository, tmp_path, monkeypatch):
    app = Application(repository, tmp_path / "global", client=ProjectManagerClient())
    await app.open(initialize=True)
    try:
        pm = app.project_manager
        assert not pm.settings.formal_checkpoints_enabled
        assert "FORMAL SYSTEMS ENGINEERING CHECKPOINTS ARE ENABLED" not in pm._system_prompt()

        await pm.save_settings({
            "formal_checkpoints_enabled": True,
            "formal_checkpoints": ["PDR", "CDR"],
        })
        assert pm.settings.formal_checkpoints == ["PDR", "CDR"]
        assert "- [ ] PDR" in pm._system_prompt()
        assert "- [ ] CDR" in pm._system_prompt()
        assert "- [ ] SRR" not in pm._system_prompt()
        assert "team_ref='builtin:technical-communications'" in pm._system_prompt()
        assert "process_id='prepare-technical-presentation'" in pm._system_prompt()

        ticket = await pm._create_ticket({
            "title": "Prepare PDR slides",
            "description": "Prepare technical review slides at pdr.pptx.",
            "team_ref": "builtin:technical-communications",
            "process_id": "prepare-technical-presentation",
        }, "prepare-pdr-slides")
        assert ticket["team_ref"] == "builtin:technical-communications"
        assert ticket["process_id"] == "prepare-technical-presentation"
        presentation = repository / "pdr.pptx"
        deck = Presentation()
        for title in ("Preliminary design", "Tradeoffs"):
            slide = deck.slides.add_slide(deck.slide_layouts[6])
            slide.shapes.add_textbox(Inches(1), Inches(1), Inches(7), Inches(1)).text = title
            slide.notes_slide.notes_text_frame.text = "Discuss " + title
        deck.save(presentation)

        # The renderer itself is covered by the real LibreOffice integration tests.
        # Keep the PM workflow test runnable on a machine without optional system packages.
        renders = []
        async def render(data):
            assert data == presentation.read_bytes()
            renders.append(data)
            writer = PdfWriter()
            for _ in deck.slides:
                writer.add_blank_page(width=960, height=540)
            buffer = BytesIO()
            writer.write(buffer)
            return buffer.getvalue()
        monkeypatch.setattr("agilecode.core.project_manager.render_pdf", render)
        with pytest.raises(AgileCodeError, match="Done"):
            await pm._begin_checkpoint_review({
                "checkpoint": "PDR", "ticket": ticket["key"], "presentation_path": "pdr.pptx",
            }, "early-review")

        # Stand in for the ordinary completed-and-integrated presentation ticket.
        await app.store.execute("UPDATE tickets SET state='Done' WHERE id=?", (ticket["id"],))
        await pm.resume()
        assert pm.state["status"] == "running"
        result = await pm._begin_checkpoint_review({
            "checkpoint": "PDR", "ticket": ticket["key"], "presentation_path": "pdr.pptx",
        }, "pdr-review")
        assert result["review"]["checkpoint"] == "PDR"
        assert pm.state["active_checkpoint"]["ticket"] == ticket["key"]
        assert pm.state["status"] == "running"
        assert result["opening_slide"]["text"] == "Preliminary design"
        assert result["opening_slide"]["notes"] == "Discuss Preliminary design"
        view = await pm.checkpoint_presentation()
        assert view["slides"][1]["text"] == "Tradeoffs"
        assert view["slides"][1]["notes"] == "Discuss Tradeoffs"
        assert len(PdfReader(unquote(urlparse(view["pdf_url"]).path)).pages) == 2
        assert len(renders) == 1
        assert not (repository / "pdr.pdf").exists()

        await pm.checkpoint_decision("no_go")
        assert pm.state["active_checkpoint"] is None
        assert not pm.state["completed_checkpoints"]
        assert pm.state["checkpoint_reviews"][-1]["decision"] == "no_go"

        await pm._begin_checkpoint_review({
            "checkpoint": "PDR", "ticket": ticket["key"], "presentation_path": "pdr.pptx",
        }, "pdr-re-review")
        await pm.checkpoint_decision("go")
        assert pm.state["completed_checkpoints"] == ["PDR"]
        assert "- [x] PDR" in pm._system_prompt()
        assert "- [ ] CDR" in pm._system_prompt()
        assert [review["decision"] for review in pm.state["checkpoint_reviews"]] == ["no_go", "go"]
    finally:
        await app.close()


@pytest.mark.asyncio
async def test_checkpoint_pause_keeps_pm_running_and_stops_ticket(repository, tmp_path):
    client = PausableClient()
    app, ticket, run = await setup_run(repository, tmp_path / "global", client)
    try:
        await app.project_manager.resume()  # Restricted mode; no independent PM model request.
        await asyncio.wait_for(client.started.wait(), 3)
        result = await app.execution_ops.pause_tickets()
        assert result["errors"] == []
        assert result["paused_tickets"] >= 1
        assert (await app.store.get("runs", run["id"]))["state"] == "paused"
        assert app.project_manager.state["status"] == "running"
    finally:
        await app.close()
