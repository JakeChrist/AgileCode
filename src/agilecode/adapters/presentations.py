"""Editable PowerPoint-compatible presentations and local Linux rendering."""
from __future__ import annotations

import asyncio
import os
import shutil
import signal
import tempfile
from io import BytesIO
from pathlib import Path
from typing import Annotated, Literal

from lxml import etree
from pydantic import Field
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.dml import MSO_COLOR_TYPE, MSO_FILL_TYPE
from pptx.enum.shapes import MSO_AUTO_SHAPE_TYPE, MSO_CONNECTOR, MSO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt
from pypdf import PdfReader

from agilecode.application.cancellation import cancellation_checkpoint
from agilecode.core.types import AgileCodeError, Conflict, DataModel

Color = Annotated[str, Field(pattern=r"^#?[0-9a-fA-F]{6}$")]
Paint = Color | Literal["none"]
Positive = Annotated[float, Field(gt=0)]
Index = Annotated[int, Field(ge=1)]

SHAPES = {
    "rectangle": MSO_AUTO_SHAPE_TYPE.RECTANGLE,
    "rounded_rectangle": MSO_AUTO_SHAPE_TYPE.ROUNDED_RECTANGLE,
    "ellipse": MSO_AUTO_SHAPE_TYPE.OVAL,
    "diamond": MSO_AUTO_SHAPE_TYPE.DIAMOND,
    "triangle": MSO_AUTO_SHAPE_TYPE.ISOSCELES_TRIANGLE,
    "chevron": MSO_AUTO_SHAPE_TYPE.CHEVRON,
    "right_arrow": MSO_AUTO_SHAPE_TYPE.RIGHT_ARROW,
}
CHARTS = {
    "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
    "bar": XL_CHART_TYPE.BAR_CLUSTERED,
    "line": XL_CHART_TYPE.LINE_MARKERS,
    "pie": XL_CHART_TYPE.PIE,
}
ALIGNMENTS = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER,
              "right": PP_ALIGN.RIGHT, "justify": PP_ALIGN.JUSTIFY}
ANCHORS = {"top": MSO_ANCHOR.TOP, "middle": MSO_ANCHOR.MIDDLE, "bottom": MSO_ANCHOR.BOTTOM}
DRAWING = "http://schemas.openxmlformats.org/drawingml/2006/main"
RELATIONSHIPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


class TextStyle(DataModel):
    font: str | None = None
    size: Positive = 18
    color: Color | None = None
    bold: bool = False
    italic: bool = False
    align: Literal["left", "center", "right", "justify"] = "left"
    valign: Literal["top", "middle", "bottom"] = "top"


class ChartSeries(DataModel):
    name: str
    values: list[float]
    color: Color | None = None


class SlideElement(DataModel):
    """Position in inches; font and line widths in points."""
    kind: Literal["text", "shape", "image", "line", "arrow", "table", "chart"]
    x: float
    y: float
    width: Positive | None = None
    height: Positive | None = None
    x2: float | None = None
    y2: float | None = None
    name: str | None = None
    shape: Literal["rectangle", "rounded_rectangle", "ellipse", "diamond",
                   "triangle", "chevron", "right_arrow"] = "rectangle"
    text: str = ""
    style: TextStyle = Field(default_factory=TextStyle)
    fill: Paint | None = None
    stroke: Paint | None = None
    stroke_width: Positive = 1.5
    image_path: str | None = None
    rows: list[list[str]] | None = None
    header_fill: Color | None = None
    header_color: Color | None = None
    chart: Literal["column", "bar", "line", "pie"] = "column"
    categories: list[str] | None = None
    series: list[ChartSeries] | None = None
    chart_title: str | None = None
    legend: bool | None = None


class DeckTheme(DataModel):
    heading_font: str | None = None
    body_font: str | None = None
    colors: dict[Literal["dk1", "dk2", "lt1", "lt2", "accent1", "accent2",
                         "accent3", "accent4", "accent5", "accent6", "hlink", "folHlink"], Color] = Field(default_factory=dict)


class DeckEdit(DataModel):
    action: Literal["resize", "theme", "add_slide", "edit_slide", "remove_slide",
                    "move_slide", "add_element", "replace_element", "remove_element"]
    slide: Index | None = Field(default=None, description="One-based slide number; for add_slide, optional insertion position.")
    to_index: Index | None = Field(default=None, description="Final one-based position for move_slide.")
    shape_id: Index | None = Field(default=None, description="Element ID returned by read_presentation.")
    width: Positive | None = None
    height: Positive | None = None
    layout: str = Field(default="Blank", description="Native slide layout name for add_slide.")
    background: Color | None = None
    notes: str | None = None
    theme: DeckTheme | None = None
    element: SlideElement | None = None


class WritePresentationArgs(DataModel):
    path: str = Field(min_length=1, description="Worktree-relative .pptx file.")
    create: bool = False
    template_path: str | None = Field(default=None, description="Optional existing .pptx to copy when creating a new deck.")
    edits: list[DeckEdit] = Field(default_factory=list, description="Apply in order; slide positions and shape IDs refer to the current deck.")


class ReadPresentationArgs(DataModel):
    path: str = Field(min_length=1)
    scope: Literal["workspace", "project", "global"] = "workspace"
    slide: Index | None = Field(default=None, description="Omit for deck and slide summaries; specify a slide for detailed elements and formatting.")


class RenderPresentationArgs(ReadPresentationArgs):
    include_image: bool = Field(default=False, description="With a slide number, attach a rendered image to the next model request. Only use with a vision-capable model.")


def _rgb(value):
    return RGBColor.from_string(value.lstrip("#"))


def _target(workspace, path, scope="workspace", *, write=False):
    target = workspace.resolve(path, scope, write=write)
    if target.suffix.lower() != ".pptx":
        raise AgileCodeError("Presentation tools require an editable .pptx file.")
    return target


def load_deck(data: bytes):
    try:
        return Presentation(BytesIO(data))
    except Exception as exc:
        raise AgileCodeError("Cannot open this .pptx presentation.") from exc


def _require(value, label):
    if value is None:
        raise AgileCodeError(f"{label} is required for this operation.")
    return value


def _slide(deck, number):
    number = _require(number, "slide")
    if number < 1 or number > len(deck.slides):
        count = len(deck.slides)
        available = f"Valid slide numbers are 1 through {count}." if count else "The deck has no slides; use add_slide first."
        raise AgileCodeError(f"Slide {number} does not exist. {available}")
    return deck.slides[number - 1]


def _shape(slide, shape_id):
    shape_id = _require(shape_id, "shape_id")
    for shape in slide.shapes:
        if shape.shape_id == shape_id:
            return shape
    available = ", ".join(str(shape.shape_id) for shape in slide.shapes) or "none"
    raise AgileCodeError(f"Element {shape_id} does not exist on this slide. Available element IDs: {available}. Use read_presentation to inspect the slide.")


def _paint(fill, color):
    if color == "none":
        fill.background()
    elif color is not None:
        fill.solid()
        fill.fore_color.rgb = _rgb(color)


def _line(line, spec):
    if spec["stroke"] == "none":
        line.fill.background()
    else:
        if spec["stroke"] is not None:
            line.color.rgb = _rgb(spec["stroke"])
        line.width = Pt(spec["stroke_width"])


def _text(frame, text, style):
    frame.text = text
    frame.word_wrap = True
    frame.vertical_anchor = ANCHORS[style["valign"]]
    for paragraph in frame.paragraphs:
        paragraph.alignment = ALIGNMENTS[style["align"]]
        font = paragraph.font
        font.name = style["font"]
        font.size = Pt(style["size"])
        font.bold = style["bold"]
        font.italic = style["italic"]
        if style["color"] is not None:
            font.color.rgb = _rgb(style["color"])


def _add_element(workspace, slide, spec):
    kind = spec["kind"]
    x, y = Inches(spec["x"]), Inches(spec["y"])
    shapes = slide.shapes
    if kind in {"line", "arrow"}:
        shape = shapes.add_connector(MSO_CONNECTOR.STRAIGHT, x, y,
                                     Inches(_require(spec["x2"], "x2")), Inches(_require(spec["y2"], "y2")))
        _line(shape.line, spec)
        if kind == "arrow":
            end = OxmlElement("a:tailEnd")
            end.set("type", "triangle")
            shape.line._get_or_add_ln().append(end)
    else:
        w = Inches(_require(spec["width"], "width"))
        h = Inches(_require(spec["height"], "height"))
        if kind in {"text", "shape"}:
            shape = (shapes.add_textbox(x, y, w, h) if kind == "text"
                     else shapes.add_shape(SHAPES[spec["shape"]], x, y, w, h))
            _paint(shape.fill, spec["fill"])
            if spec["stroke"] is not None:
                _line(shape.line, spec)
            _text(shape.text_frame, spec["text"], spec["style"])
        elif kind == "image":
            image = workspace.resolve(_require(spec["image_path"], "image_path"))
            if not image.is_file():
                raise AgileCodeError(f"Image file {spec['image_path']!r} does not exist; provide an existing image path.")
            shape = shapes.add_picture(str(image), x, y, w, h)
        elif kind == "table":
            rows = _require(spec["rows"], "rows")
            if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
                raise AgileCodeError("A table requires a nonempty rectangular array of cells.")
            shape = shapes.add_table(len(rows), len(rows[0]), x, y, w, h)
            for row_index, row in enumerate(rows):
                for column, text in enumerate(row):
                    cell = shape.table.cell(row_index, column)
                    style = dict(spec["style"])
                    color = spec["fill"]
                    if row_index == 0:
                        style["bold"] = True
                        if spec["header_color"]:
                            style["color"] = spec["header_color"]
                        if spec["header_fill"]:
                            color = spec["header_fill"]
                    _paint(cell.fill, color)
                    _text(cell.text_frame, text, style)
        elif kind == "chart":
            categories = _require(spec["categories"], "categories")
            series = _require(spec["series"], "series")
            if not categories or not series or any(len(item["values"]) != len(categories) for item in series):
                raise AgileCodeError("A chart requires categories and equally sized series.")
            if spec["chart"] == "pie" and len(series) != 1:
                raise AgileCodeError("A pie chart requires one series.")
            data = CategoryChartData()
            data.categories = categories
            for item in series:
                data.add_series(item["name"], item["values"])
            shape = shapes.add_chart(CHARTS[spec["chart"]], x, y, w, h, data)
            chart = shape.chart
            if spec["chart_title"]:
                chart.has_title = True
                chart.chart_title.text_frame.text = spec["chart_title"]
            chart.has_legend = spec["legend"] if spec["legend"] is not None else len(series) > 1 or spec["chart"] == "pie"
            if chart.has_legend:
                chart.legend.position = XL_LEGEND_POSITION.BOTTOM
            for item, actual in zip(series, chart.series):
                if item["color"]:
                    if spec["chart"] == "line":
                        actual.format.line.color.rgb = _rgb(item["color"])
                    else:
                        _paint(actual.format.fill, item["color"])
        else:
            raise AgileCodeError(f"Unknown slide element kind: {kind}")
    if spec["name"]:
        shape.name = spec["name"]
    return shape


def _remove_shape(slide, shape):
    # Remove only relationships no longer referenced by any shape in this slide.
    element = shape._element
    refs = {value for node in element.iter() for key, value in node.attrib.items()
            if key.startswith("{" + RELATIONSHIPS + "}")}
    parent = element.getparent()
    parent.remove(element)
    remaining = {value for node in slide._element.iter() for key, value in node.attrib.items()
                 if key.startswith("{" + RELATIONSHIPS + "}")}
    for rid in refs - remaining:
        slide.part.drop_rel(rid)


def _theme(deck, spec):
    """Modify the actual Office theme parts, not an AgileCode sidecar."""
    parts = {master.part.part_related_by(RT.THEME) for master in deck.slide_masters}
    ns = {"a": DRAWING}
    for part in parts:
        tree = etree.fromstring(part.blob)
        for key, value in spec["colors"].items():
            slot = tree.find(".//a:clrScheme/a:" + key, ns)
            if slot is not None:
                for child in list(slot):
                    slot.remove(child)
                etree.SubElement(slot, "{" + DRAWING + "}srgbClr", val=value.lstrip("#").upper())
        for key, slot in (("heading_font", "majorFont"), ("body_font", "minorFont")):
            if spec[key]:
                latin = tree.find(".//a:fontScheme/a:" + slot + "/a:latin", ns)
                if latin is not None:
                    latin.set("typeface", spec[key])
        part._blob = etree.tostring(tree, encoding="UTF-8", xml_declaration=True, standalone=True)


def _apply(workspace, deck, edit):
    action = edit["action"]
    if action == "resize":
        deck.slide_width = Inches(_require(edit["width"], "width"))
        deck.slide_height = Inches(_require(edit["height"], "height"))
        return {}
    if action == "theme":
        _theme(deck, _require(edit["theme"], "theme"))
        return {}
    if action == "add_slide":
        layout = next((item for master in deck.slide_masters for item in master.slide_layouts
                       if item.name.casefold() == edit["layout"].casefold()), None)
        if layout is None:
            layouts = ", ".join(dict.fromkeys(item.name for master in deck.slide_masters for item in master.slide_layouts))
            raise AgileCodeError(f"Unknown layout {edit['layout']!r}. Available layouts: {layouts}.")
        position = edit["slide"] or len(deck.slides) + 1
        if position > len(deck.slides) + 1:
            raise AgileCodeError(f"Cannot insert slide at {position}; valid insertion positions are 1 through {len(deck.slides) + 1}. Omit slide to append.")
        slide = deck.slides.add_slide(layout)
        ids = deck.slides._sldIdLst
        node = ids[-1]
        ids.remove(node)
        ids.insert(position - 1, node)
    else:
        slide = _slide(deck, edit["slide"])
        position = edit["slide"]
    if action in {"add_slide", "edit_slide"}:
        if edit["background"]:
            _paint(slide.background.fill, edit["background"])
        if edit["notes"] is not None:
            frame = slide.notes_slide.notes_text_frame
            if frame is None:
                raise AgileCodeError("This slide's notes master has no notes placeholder.")
            frame.text = edit["notes"]
        return {"slide": position, "slide_id": slide.slide_id}
    if action == "move_slide":
        destination = _require(edit["to_index"], "to_index")
        if destination > len(deck.slides):
            raise AgileCodeError(f"Cannot move slide to {destination}; valid destination positions are 1 through {len(deck.slides)}.")
        ids = deck.slides._sldIdLst
        node = ids[position - 1]
        ids.remove(node)
        ids.insert(destination - 1, node)
        return {"slide": destination}
    if action == "remove_slide":
        ids = deck.slides._sldIdLst
        node = ids[position - 1]
        rid = node.rId
        ids.remove(node)
        deck.part.drop_rel(rid)
        return {"removed_slide": position}
    if action == "remove_element":
        _remove_shape(slide, _shape(slide, edit["shape_id"]))
        return {"slide": position, "removed_shape_id": edit["shape_id"]}
    if action in {"add_element", "replace_element"}:
        old = _shape(slide, edit["shape_id"]) if action == "replace_element" else None
        shape = _add_element(workspace, slide, _require(edit["element"], "element"))
        if old is not None:
            old._element.addprevious(shape._element)
            _remove_shape(slide, old)
        return {"slide": position, "shape_id": shape.shape_id}
    raise AgileCodeError(f"Unknown presentation edit: {action}")


def write_presentation(workspace, *, path, create=False, template_path=None, edits=()):
    from agilecode.adapters.workspace import digest

    target = _target(workspace, path, write=True)
    expected_hash = None
    if create:
        if target.exists():
            raise Conflict(f"Presentation {path!r} already exists. Use add_slide or another editing tool instead of creating it again.")
        if template_path:
            template = _target(workspace, template_path)
            if not template.is_file():
                raise AgileCodeError(f"Template {template_path!r} does not exist; use an existing .pptx or omit template_path.")
            deck = load_deck(template.read_bytes())
        else:
            deck = Presentation()
        if not template_path:
            deck.slide_width = Inches(13.333333)
            deck.slide_height = Inches(7.5)
    else:
        if template_path is not None:
            raise AgileCodeError("template_path is only for creating a presentation.")
        if not target.is_file():
            raise AgileCodeError(f"Presentation {path!r} does not exist. Use create_presentation first or correct the path.")
        data = target.read_bytes()
        expected_hash = digest(data)
        deck = load_deck(data)
    results = []
    for edit in edits:
        cancellation_checkpoint()
        results.append(_apply(workspace, deck, edit))
    buffer = BytesIO()
    deck.save(buffer)
    cancellation_checkpoint()
    try:
        result = workspace._save(target, buffer.getvalue(), expected_hash, create=create)
    except Conflict as exc:
        if create:
            raise Conflict(f"Presentation {path!r} was created by another writer. No new deck was saved; inspect the existing file.") from exc
        raise Conflict(f"Presentation {path!r} changed or was removed while this edit was being prepared. No edit was saved; inspect the current file before retrying.") from exc
    return {**result, "slide_count": len(deck.slides), "edits": results}


def _color(color):
    if color.type == MSO_COLOR_TYPE.RGB:
        return "#" + str(color.rgb)
    if color.type == MSO_COLOR_TYPE.SCHEME:
        return {"theme": str(color.theme_color)}
    return None


def _fill(fill):
    if fill.type == MSO_FILL_TYPE.SOLID:
        return _color(fill.fore_color)
    return {"type": str(fill.type)} if fill.type is not None else None


def _font(font):
    return {"name": font.name, "size": font.size.pt if font.size is not None else None,
            "bold": font.bold, "italic": font.italic, "color": _color(font.color)}


def _text_info(frame):
    return {"text": frame.text, "vertical_anchor": str(frame.vertical_anchor),
            "paragraphs": [{"text": p.text, "alignment": str(p.alignment),
                            "font": _font(p.font),
                            "runs": [{"text": r.text, "font": _font(r.font)} for r in p.runs]}
                           for p in frame.paragraphs]}


def _element_info(shape):
    def inches(value):
        return value.inches if value is not None else None

    result = {"shape_id": shape.shape_id, "name": shape.name, "type": str(shape.shape_type),
              "x": inches(shape.left), "y": inches(shape.top),
              "width": inches(shape.width), "height": inches(shape.height),
              "rotation": shape.rotation}
    if shape.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE:
        result["auto_shape"] = str(shape.auto_shape_type)
    if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
        result["image"] = {"filename": shape.image.filename, "size": list(shape.image.size),
                           "content_type": shape.image.content_type}
    if shape.shape_type == MSO_SHAPE_TYPE.LINE:
        result["endpoints"] = {"x1": inches(shape.begin_x), "y1": inches(shape.begin_y),
                               "x2": inches(shape.end_x), "y2": inches(shape.end_y)}
        end = shape._element.find(".//{" + DRAWING + "}tailEnd")
        result["arrow_end"] = end.get("type") if end is not None else None
    if shape.has_text_frame:
        result.update(_text_info(shape.text_frame))
    if hasattr(shape, "fill"):
        result["fill"] = _fill(shape.fill)
    if hasattr(shape, "line"):
        result["stroke"] = _fill(shape.line.fill)
        result["stroke_width"] = shape.line.width.pt
    if shape.has_table:
        result["rows"] = [[cell.text for cell in row.cells] for row in shape.table.rows]
        result["cells"] = [[{"fill": _fill(cell.fill), **_text_info(cell.text_frame)}
                            for cell in row.cells] for row in shape.table.rows]
    if shape.has_chart:
        chart = shape.chart
        result["chart"] = {"type": str(chart.chart_type),
                           "title": chart.chart_title.text_frame.text if chart.has_title else None,
                           "legend": chart.has_legend,
                           "categories": [str(c.label) for c in chart.plots[0].categories]
                           if hasattr(chart.plots[0], "categories") else [],
                           "series": [{"name": s.name, "values": list(s.values)} for s in chart.series]}
    if hasattr(shape, "shapes"):
        result["children"] = [_element_info(item) for item in shape.shapes]
    return result


def _slide_text(shapes):
    parts = []
    for shape in shapes:
        if shape.has_text_frame and shape.text.strip():
            parts.append(shape.text)
        if shape.has_table:
            parts.extend(" | ".join(cell.text for cell in row.cells) for row in shape.table.rows)
        if shape.has_chart and shape.chart.has_title:
            parts.append(shape.chart.chart_title.text_frame.text)
        if hasattr(shape, "shapes"):
            parts.extend(_slide_text(shape.shapes))
    return parts


def slide_summary(slide, number):
    notes = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
    return {"number": number, "slide_id": slide.slide_id, "name": slide.name,
            "layout": slide.slide_layout.name, "text": "\n".join(_slide_text(slide.shapes)),
            "notes": notes.text if notes is not None else "", "element_count": len(slide.shapes)}


def _theme_info(deck):
    master = deck.slide_masters[0]
    part = master.part.part_related_by(RT.THEME)
    tree = etree.fromstring(part.blob)
    ns = {"a": DRAWING}
    colors = {}
    scheme = tree.find(".//a:clrScheme", ns)
    if scheme is not None:
        for slot in scheme:
            if len(slot):
                value = slot[0].get("lastClr") or slot[0].get("val")
                if value:
                    colors[etree.QName(slot).localname] = "#" + value
    fonts = {}
    for key, slot in (("heading_font", "majorFont"), ("body_font", "minorFont")):
        latin = tree.find(".//a:fontScheme/a:" + slot + "/a:latin", ns)
        fonts[key] = latin.get("typeface") if latin is not None else None
    return {**fonts, "colors": colors}


def inspect_presentation(data, slide=None):
    from agilecode.adapters.workspace import digest

    deck = load_deck(data)
    result = {"hash": digest(data), "slide_count": len(deck.slides),
              "width": deck.slide_width.inches, "height": deck.slide_height.inches,
              "theme": _theme_info(deck), "layouts": list(dict.fromkeys(layout.name for master in deck.slide_masters for layout in master.slide_layouts))}
    if slide is None:
        result["slides"] = [slide_summary(item, i) for i, item in enumerate(deck.slides, 1)]
    else:
        item = _slide(deck, slide)
        result["slide"] = {**slide_summary(item, slide), "background": _fill(item.background.fill),
                           "elements": [_element_info(shape) for shape in item.shapes]}
    return result


def read_presentation(workspace, path, scope="workspace", slide=None):
    source = _target(workspace, path, scope)
    if not source.is_file():
        raise AgileCodeError("Presentation does not exist.")
    return {"path": path, "scope": scope, **inspect_presentation(source.read_bytes(), slide)}


async def _run_renderer(*command):
    cancellation_checkpoint()
    process = await asyncio.create_subprocess_exec(
        *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    try:
        stdout, stderr = await process.communicate()
    except asyncio.CancelledError:
        # LibreOffice may have child processes; stop its isolated process group.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await process.wait()
        raise
    if process.returncode:
        raise AgileCodeError("Presentation rendering failed: " + (stderr or stdout).decode(errors="replace").strip())
    cancellation_checkpoint()


async def render_pdf(data: bytes):
    """Convert the exact deck bytes to PDF using a separate local Impress profile."""
    office = shutil.which("libreoffice") or shutil.which("soffice")
    if not office:
        raise AgileCodeError("Presentation rendering requires LibreOffice Impress. On Linux Mint: sudo apt install libreoffice-impress")
    deck = load_deck(data)
    if not len(deck.slides):
        raise AgileCodeError("Add at least one slide before rendering the presentation.")
    with tempfile.TemporaryDirectory(prefix="agilecode-presentation-") as directory:
        root = Path(directory)
        source = root / "presentation.pptx"
        source.write_bytes(data)
        profile = (root / "profile").as_uri()
        await _run_renderer(office, "-env:UserInstallation=" + profile, "--headless",
                            "--norestore", "--convert-to",
                            'pdf:impress_pdf_Export:{"ExportHiddenSlides":{"type":"boolean","value":"true"}}',
                            "--outdir", str(root), str(source))
        target = root / "presentation.pdf"
        if not target.is_file():
            raise AgileCodeError("LibreOffice did not produce a PDF. Verify LibreOffice Impress is installed.")
        pdf = target.read_bytes()
        if len(PdfReader(BytesIO(pdf)).pages) != len(deck.slides):
            raise AgileCodeError("Rendered PDF page count does not match the deck's slide count.")
        return pdf


async def render_slide(pdf: bytes, slide: int):
    if slide < 1 or slide > len(PdfReader(BytesIO(pdf)).pages):
        raise AgileCodeError(f"Slide {slide} does not exist.")
    converter = shutil.which("pdftoppm")
    if not converter:
        raise AgileCodeError("Slide image rendering requires Poppler. On Linux Mint: sudo apt install poppler-utils")
    with tempfile.TemporaryDirectory(prefix="agilecode-slide-") as directory:
        root = Path(directory)
        source = root / "presentation.pdf"
        source.write_bytes(pdf)
        await _run_renderer(converter, "-f", str(slide), "-l", str(slide), "-singlefile",
                            "-scale-to", "1280", "-png", str(source), str(root / "slide"))
        return (root / "slide.png").read_bytes()
