"""Presentation tool bindings, using normal workspace writes and ticket artifacts."""
from __future__ import annotations

import base64
from pathlib import Path

from agilecode.adapters.presentations import (
    ReadPresentationArgs, RenderPresentationArgs, WritePresentationArgs,
    inspect_presentation, read_presentation, render_pdf, render_slide,
)
from agilecode.adapters.store import decode
from agilecode.adapters.workspace import digest
from agilecode.application.cancellation import owned_to_thread
from agilecode.application.services.artifacts import ArtifactService
from agilecode.core.types import AgileCodeError
from agilecode.runtime.tools import Tool, WorkspaceWriteTool


class WritePresentationTool(WorkspaceWriteTool):
    name = "write_presentation"
    description = (
        "Create or edit a real editable .pptx in this ticket worktree. "
        "Use create=true for a new deck or supply the expected_hash from read_presentation "
        "or the previous write. Apply ordered edits: resize in inches, set Office theme, "
        "add/edit/remove/reorder slides, add/replace/remove elements by shape_id. "
        "Elements include positioned text, native shapes, images, lines/arrows, tables and charts. "
        "Slide numbers are one-based; notes and background are editable. "
        "Inspect with read_presentation and verify the rendered appearance with render_presentation."
    )
    arguments = WritePresentationArgs

    async def execute(self, args, execution_id):
        return await self.operations.execute(self.name, args, execution_id)


class ReadPresentationTool(Tool):
    name = "read_presentation"
    description = (
        "Inspect an editable .pptx. Omit slide for dimensions, layouts and slide text/notes summaries; "
        "specify a one-based slide number for its element IDs, geometry, formatting, tables, and charts. "
        "Returns the exact file hash for subsequent edits."
    )
    arguments = ReadPresentationArgs

    def __init__(self, workspace):
        self.workspace = workspace

    async def execute(self, args, execution_id):
        return await owned_to_thread(read_presentation, self.workspace, **args)


class RenderPresentationTool(Tool):
    name = "render_presentation"
    description = (
        "Render an actual .pptx using local LibreOffice Impress. Without slide, create a PDF artifact "
        "of the complete deck; with a one-based slide number, create a PNG artifact of that slide. "
        "Set include_image=true with a slide number ONLY when the configured model accepts images; "
        "the actual PNG will be attached to the next model request. Text-only models should use "
        "read_presentation for structured inspection. Rendering never modifies the deck."
    )
    arguments = RenderPresentationArgs

    def __init__(self, workspace, store, ticket_id):
        self.workspace, self.store, self.ticket_id = workspace, store, ticket_id

    async def execute(self, args, execution_id):
        path = self.workspace.resolve(args["path"], args["scope"])
        if path.suffix.lower() != ".pptx" or not path.is_file():
            raise AgileCodeError("Select an existing .pptx presentation.")
        slide = args["slide"]
        if args["include_image"] and slide is None:
            raise AgileCodeError("Specify a slide number when requesting an image input.")
        data = await owned_to_thread(path.read_bytes)
        info = await owned_to_thread(inspect_presentation, data, slide)
        pdf = await render_pdf(data)
        if slide is None:
            content, suffix, name = pdf, ".pdf", "Rendered presentation PDF"
        else:
            content, suffix, name = await render_slide(pdf, slide), ".png", "Rendered presentation slide"
        artifact = await ArtifactService(self.store).create(
            self.ticket_id, name, suffix=suffix, content=content)
        return {
            "path": args["path"], "hash": info["hash"], "slide": slide,
            "slide_count": info["slide_count"], "artifact_id": artifact["id"],
            "artifact_path": artifact["path"], "format": suffix[1:],
            "include_image": args["include_image"],
        }


async def attach_rendered_slides(store, session_id, messages):
    """Attach only explicitly requested images from the last completed tool exchange.

    Tool transcripts retain normal compact JSON. The next actual API request gets
    an image content part, not base64 text presented as if the model could see it.
    A later response does not carry the image again unless requested anew.
    """
    images = []
    for message in reversed(messages):
        if message.get("role") != "tool":
            break
        try:
            payload = decode(message.get("content"), {})
        except (TypeError, ValueError):
            continue
        if not isinstance(payload, dict) or payload.get("status") != "ok":
            continue
        tool = await store.one("SELECT * FROM tools WHERE id=? AND session_id=? AND name='render_presentation'",
                               (payload.get("_execution_id"), session_id))
        if not tool or tool["call_id"] != message.get("tool_call_id") or not tool["result"]:
            continue
        recorded = decode(tool["result"])
        if payload != recorded:
            preview = payload.get("preview")
            if not (payload.get("partial") is True and isinstance(preview, str)
                    and tool["result"].startswith(preview)):
                continue
        data = recorded.get("data")
        if not isinstance(data, dict) or not data.get("include_image") or data.get("format") != "png":
            continue
        artifact = await store.one("SELECT * FROM artifacts WHERE id=? AND complete=1", (data["artifact_id"],))
        if not artifact or artifact["name"] != "Rendered presentation slide":
            continue
        content = await owned_to_thread(Path(artifact["path"]).read_bytes)
        if digest(content) != artifact["hash"]:
            raise AgileCodeError("Rendered slide artifact changed; render it again.")
        images.append([
            {"type": "text", "text": f"Rendered slide {data['slide']} of {data['path']}:"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(content).decode("ascii")}},
        ])
    if not images:
        return messages
    return [*messages, {"role": "user", "content": [
        {"type": "text", "text": "Visual output from the requested presentation rendering tool:"},
        *(part for group in reversed(images) for part in group),
    ]}]
