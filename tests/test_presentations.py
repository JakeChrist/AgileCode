"""Native deck authoring, editing, rendering and optional vision input."""
import asyncio
import base64
import json
import shutil
from io import BytesIO

import pytest
from PIL import Image
from pptx import Presentation
from pypdf import PdfReader

from agilecode.adapters.presentations import (
    ReadPresentationArgs, RenderPresentationArgs, WritePresentationArgs,
    render_pdf, render_slide,
)
from agilecode.adapters.store import encode
from agilecode.adapters.workspace import Workspace
from agilecode.core.application import Application
from agilecode.core.defaults import standard_team, requirements_engineering_team, systems_architecture_team
from agilecode.core.types import Conflict, NATIVE_TOOL_NAMES
from agilecode.runtime.presentation_tools import (
    ReadPresentationTool, RenderPresentationTool, WritePresentationTool,
    attach_rendered_slides,
)
from conftest import ScriptClient
from test_tool_system import call, manager, request


def workspace(tmp_path):
    root = tmp_path / "worktree"
    root.mkdir()
    return Workspace(root, root, tmp_path / "global")


def edit_args(path="review.pptx", **kwargs):
    return WritePresentationArgs.model_validate({"path": path, **kwargs}).model_dump(mode="json")


def slide_element(kind, **kwargs):
    return {"kind": kind, "x": 1, "y": 1, "width": 4, "height": 1, **kwargs}


def test_presentation_tools_are_available_to_builtin_ticket_teams():
    names = {"write_presentation", "read_presentation", "render_presentation"}
    assert names <= set(NATIVE_TOOL_NAMES)
    for team in (standard_team(), requirements_engineering_team(), systems_architecture_team()):
        assert any(names <= set(member.allowed_tools) for member in team.members)
        for member in team.members:
            if "write_presentation" in member.allowed_tools:
                assert "write_file" in member.allowed_tools


@pytest.mark.asyncio
async def test_native_presentation_roundtrip_and_edit(tmp_path):
    work = workspace(tmp_path)
    Image.new("RGB", (100, 60), "#5D91B3").save(work.root / "diagram.png")
    writer = WritePresentationTool(work, asyncio.Lock())
    reader = ReadPresentationTool(work)
    assert writer.schema()["function"]["name"] == "write_presentation"
    assert "expected_hash" not in writer.schema()["function"]["parameters"]["properties"]
    result = await writer.execute(edit_args(create=True, edits=[
        {"action": "resize", "width": 13.333333, "height": 7.5},
        {"action": "theme", "theme": {"heading_font": "Liberation Sans", "colors": {"accent1": "#205E89"}}},
        {"action": "add_slide", "background": "#FFFFFF", "notes": "Explain the selected architecture."},
        {"action": "add_element", "slide": 1, "element": slide_element("text", text="System architecture",
            style={"size": 28, "bold": True, "color": "#18354B"})},
        {"action": "add_element", "slide": 1, "element": slide_element("shape", x=1, y=2,
            shape="rounded_rectangle", fill="#DBEEF8", stroke="#205E89", text="Subsystem A")},
        {"action": "add_element", "slide": 1, "element": {"kind": "arrow", "x": 5, "y": 2.5,
            "x2": 6, "y2": 2.5, "stroke": "#205E89"}},
        {"action": "add_element", "slide": 1, "element": slide_element("image", x=6, y=2, width=2,
            image_path="diagram.png")},
        {"action": "add_slide", "notes": "Discuss measured results."},
        {"action": "add_element", "slide": 2, "element": slide_element("table", height=2,
            rows=[["Metric", "Value"], ["Accuracy", "98%"]], header_fill="#18354B", header_color="#FFFFFF")},
        {"action": "add_element", "slide": 2, "element": slide_element("chart", x=6, height=4,
            chart="column", chart_title="Measured results", categories=["A", "B"],
            series=[{"name": "Score", "values": [4, 7], "color": "#205E89"}])},
        {"action": "add_slide", "notes": "Conclude."},
    ]), "create")
    assert result["slide_count"] == 3
    deck = Presentation(work.root / "review.pptx")
    assert len(deck.slides) == 3
    assert deck.slides[0].shapes[0].text == "System architecture"
    assert deck.slides[1].shapes[0].has_table
    assert deck.slides[1].shapes[1].has_chart

    overview = await reader.execute(ReadPresentationArgs(path="review.pptx").model_dump(), "read")
    assert overview["hash"] == result["hash"]
    assert overview["theme"]["colors"]["accent1"] == "#205E89"
    assert overview["theme"]["heading_font"] == "Liberation Sans"
    assert overview["slides"][0]["notes"] == "Explain the selected architecture."
    first = (await reader.execute(ReadPresentationArgs(path="review.pptx", slide=1).model_dump(), "slide-one"))["slide"]
    second = (await reader.execute(ReadPresentationArgs(path="review.pptx", slide=2).model_dump(), "slide-two"))["slide"]
    assert first["elements"][0]["paragraphs"][0]["font"]["size"] == 28
    assert first["elements"][1]["fill"] == "#DBEEF8"
    assert first["elements"][2]["arrow_end"] == "triangle"
    assert first["elements"][3]["image"]["size"] == [100, 60]
    assert second["elements"][0]["rows"][1] == ["Accuracy", "98%"]
    assert second["elements"][1]["chart"]["series"][0]["values"] == [4, 7]

    updated = await writer.execute(edit_args(edits=[
        {"action": "replace_element", "slide": 1, "shape_id": first["elements"][0]["shape_id"],
            "element": slide_element("text", text="Revised architecture")},
        {"action": "remove_element", "slide": 1, "shape_id": first["elements"][3]["shape_id"]},
        {"action": "edit_slide", "slide": 1, "notes": "Revised notes."},
        {"action": "move_slide", "slide": 2, "to_index": 1},
        {"action": "remove_slide", "slide": 3},
    ]), "edit")
    assert updated["slide_count"] == 2
    final = Presentation(work.root / "review.pptx")
    assert final.slides[0].shapes[0].has_table
    assert final.slides[1].shapes[0].text == "Revised architecture"
    assert final.slides[1].notes_slide.notes_text_frame.text == "Revised notes."
    assert len(final.slides[1].shapes) == 3
    # A subsequent edit needs neither a new read nor a hash from the previous write.
    latest = await writer.execute(edit_args(edits=[
        {"action": "remove_slide", "slide": 1},
    ]), "edit-again")
    assert latest["slide_count"] == 1
    assert latest["before_hash"] == updated["hash"]
    assert Presentation(work.root / "review.pptx").slides[0].shapes[0].text == "Revised architecture"
    with pytest.raises(Conflict):
        await writer.execute(edit_args(create=True), "create-existing")
    assert (await reader.execute(ReadPresentationArgs(path="review.pptx").model_dump(), "read-again"))["hash"] == latest["hash"]


@pytest.mark.asyncio
async def test_presentation_write_detects_external_change(tmp_path, monkeypatch):
    work = workspace(tmp_path)
    writer = WritePresentationTool(work, asyncio.Lock())
    await writer.execute(edit_args(create=True, edits=[{"action": "add_slide"}]), "create")
    target = work.root / "review.pptx"
    external = Presentation(target)
    external.slides.add_slide(external.slide_layouts[0])
    replacement = BytesIO()
    external.save(replacement)
    external_bytes = replacement.getvalue()
    original_save = work._save

    def concurrent_save(path, data, expected_hash, *, create=False):
        # Simulate an external writer after the edit has loaded the deck.
        path.write_bytes(external_bytes)
        return original_save(path, data, expected_hash, create=create)

    monkeypatch.setattr(work, "_save", concurrent_save)
    with pytest.raises(Conflict):
        await writer.execute(edit_args(edits=[{"action": "remove_slide", "slide": 1}]), "conflict")
    assert target.read_bytes() == external_bytes


@pytest.mark.asyncio
@pytest.mark.skipif(not (shutil.which("libreoffice") or shutil.which("soffice")), reason="LibreOffice is not installed")
async def test_render_real_deck_with_isolated_profiles(tmp_path):
    work = workspace(tmp_path)
    writer = WritePresentationTool(work, asyncio.Lock())
    for name, title in [("a.pptx", "Architecture"), ("b.pptx", "Verification")]:
        await writer.execute(edit_args(name, create=True, edits=[
            {"action": "add_slide", "background": "#FFFFFF"},
            {"action": "add_element", "slide": 1, "element": slide_element("text", text=title)},
            {"action": "add_slide", "notes": "Notes must not replace the slide."},
        ]), name)
    a, b = await asyncio.gather(render_pdf((work.root / "a.pptx").read_bytes()),
                                render_pdf((work.root / "b.pptx").read_bytes()))
    for pdf, title in [(a, "Architecture"), (b, "Verification")]:
        pages = PdfReader(BytesIO(pdf)).pages
        assert len(pages) == 2
        assert title in pages[0].extract_text()
    if shutil.which("pdftoppm"):
        image = Image.open(BytesIO(await render_slide(a, 1)))
        assert image.format == "PNG"
        assert max(image.size) == 1280


@pytest.mark.asyncio
@pytest.mark.skipif(not (shutil.which("libreoffice") or shutil.which("soffice")) or not shutil.which("pdftoppm"),
                    reason="LibreOffice and Poppler are required")
async def test_render_tool_attaches_real_image_only_when_requested(repository, tmp_path):
    app = Application(repository, tmp_path / "global", client=ScriptClient())
    await app.open(initialize=True)
    try:
        ticket = await app.create_ticket("Review", "Prepare a presentation.")
        work = Workspace(repository, repository, tmp_path / "global")
        writer = WritePresentationTool(work, asyncio.Lock(), store=app.store)
        await writer.execute(edit_args(create=True, edits=[
            {"action": "add_slide"},
            {"action": "add_element", "slide": 1, "element": slide_element("text", text="Review")},
        ]), "presentation-write")
        renderer = RenderPresentationTool(work, app.store, ticket["id"])
        await request(app.store)
        tools = manager(app.store, [renderer])
        result = await tools.execute(call("render_presentation", {"path": "review.pptx", "slide": 1, "include_image": True}),
                                     "request-1")
        assert result.payload["status"] == "ok", result.payload
        history = [{"role": "tool", "tool_call_id": "call-1", "content": encode(result.payload)}]
        messages = await attach_rendered_slides(app.store, "session", history)
        assert len(messages) == 2
        image_url = messages[-1]["content"][-1]["image_url"]["url"]
        assert image_url.startswith("data:image/png;base64,")
        assert Image.open(BytesIO(base64.b64decode(image_url.split(",", 1)[1]))).format == "PNG"
        assert await attach_rendered_slides(app.store, "other-session", history) == history
        assert await attach_rendered_slides(app.store, "session", history + [{"role": "assistant", "content": "Reviewed."}]) == history + [{"role": "assistant", "content": "Reviewed."}]
        await request(app.store, "request-2")
        plain = await tools.execute(call("render_presentation", {"path": "review.pptx"}, "call-2"), "request-2")
        assert plain.payload["status"] == "ok", plain.payload
        plain_history = [{"role": "tool", "tool_call_id": "call-2", "content": encode(plain.payload)}]
        assert plain.payload["data"]["format"] == "pdf"
        assert await attach_rendered_slides(app.store, "session", plain_history) == plain_history
    finally:
        await app.close()
