"""Focused presentation command arguments and translation to the existing deck editor."""
from __future__ import annotations

from typing import Literal

from pydantic import Field, ValidationError, field_validator, model_validator

from agilecode.adapters.presentations import (
    ChartSeries, Color, DeckTheme, Index, Paint, Positive, TextStyle, WritePresentationArgs,
)
from agilecode.core.types import DataModel


class PresentationPathArgs(DataModel):
    path: str = Field(min_length=1, description="Worktree-relative .pptx file.")


class CreatePresentationArgs(PresentationPathArgs):
    template_path: str | None = Field(default=None, description="Optional existing .pptx to copy.")


class ResizePresentationArgs(PresentationPathArgs):
    width: Positive = Field(description="Slide width in inches.")
    height: Positive = Field(description="Slide height in inches.")


class PresentationThemeArgs(PresentationPathArgs, DeckTheme):
    pass


class PresentationSlideArgs(PresentationPathArgs):
    slide: Index = Field(description="One-based slide number.")


class AddSlideArgs(PresentationPathArgs):
    slide: Index | None = Field(default=None, description="Insertion position, one-based; omit to append.")
    layout: str = Field(default="Blank", description="Native slide layout name.")
    background: Color | None = None
    notes: str | None = None


class EditSlideArgs(PresentationSlideArgs):
    background: Color | None = None
    notes: str | None = None


class MoveSlideArgs(PresentationSlideArgs):
    to_index: Index = Field(description="Final one-based slide position.")


class RemoveElementArgs(PresentationSlideArgs):
    shape_id: Index = Field(description="Element ID from read_presentation.")


class PositionArgs(PresentationSlideArgs):
    x: float = Field(description="Horizontal position in inches.")
    y: float = Field(description="Vertical position in inches.")
    replace_shape_id: Index | None = Field(default=None, description="Only to replace an existing element; ID from read_presentation.")
    name: str | None = None


class BoxArgs(PositionArgs):
    width: Positive = Field(description="Width in inches.")
    height: Positive = Field(description="Height in inches.")


class StyledBoxArgs(BoxArgs):
    style: TextStyle = Field(default_factory=TextStyle, description="Optional font, color, size in points and alignment.")
    fill: Paint | None = None
    stroke: Paint | None = None
    stroke_width: Positive = 1.5


class AddTextArgs(StyledBoxArgs):
    text: str


class AddShapeArgs(StyledBoxArgs):
    shape: Literal["rectangle", "rounded_rectangle", "ellipse", "diamond", "triangle", "chevron", "right_arrow"] = "rectangle"
    text: str = ""


class AddImageArgs(BoxArgs):
    image_path: str = Field(min_length=1, description="Worktree-relative image file.")


class AddLineArgs(PositionArgs):
    x2: float = Field(description="End x position in inches.")
    y2: float = Field(description="End y position in inches.")
    arrow: bool = Field(default=False, description="Draw an arrowhead at the end.")
    stroke: Paint | None = None
    stroke_width: Positive = 1.5


class AddTableArgs(BoxArgs):
    rows: list[list[str]] = Field(description="Nonempty rectangular array of text cells, including the header row.")
    style: TextStyle = Field(default_factory=TextStyle)
    fill: Paint | None = None
    header_fill: Color | None = None
    header_color: Color | None = None

    @field_validator("rows")
    @classmethod
    def rectangular_rows(cls, rows):
        if not rows or not rows[0]:
            raise ValueError("provide at least one row containing at least one cell")
        columns = len(rows[0])
        for number, row in enumerate(rows, 1):
            if len(row) != columns:
                raise ValueError(f"row {number} contains {len(row)} cells; expected {columns} cells")
        return rows


class AddChartArgs(BoxArgs):
    categories: list[str] = Field(min_length=1, description="Category labels.")
    series: list[ChartSeries] = Field(min_length=1, description="Each series needs name and one numeric value per category.")
    chart: Literal["column", "bar", "line", "pie"] = "column"
    chart_title: str | None = None
    legend: bool | None = None

    @model_validator(mode="after")
    def matching_series(self):
        for number, series in enumerate(self.series, 1):
            if len(series.values) != len(self.categories):
                raise ValueError(f"series {number} ({series.name!r}) has {len(series.values)} values; expected {len(self.categories)} for the categories")
        if self.chart == "pie" and len(self.series) != 1:
            raise ValueError(f"pie charts need exactly one series; received {len(self.series)}")
        return self


PRESENTATION_COMMANDS = {
    "create_presentation": (CreatePresentationArgs, "Create a new editable .pptx, empty unless copied from a template. Does not overwrite an existing file."),
    "resize_presentation": (ResizePresentationArgs, "Set slide dimensions for an existing presentation."),
    "set_presentation_theme": (PresentationThemeArgs, "Set the Office theme fonts and colors for an existing presentation."),
    "add_slide": (AddSlideArgs, "Append or insert one slide in an existing presentation. Defaults to a blank slide."),
    "edit_slide": (EditSlideArgs, "Change a slide's background or speaker notes."),
    "move_slide": (MoveSlideArgs, "Move a slide to a new one-based position."),
    "remove_slide": (PresentationSlideArgs, "Remove one slide by its current number."),
    "add_text": (AddTextArgs, "Add one editable text box to a slide."),
    "add_shape": (AddShapeArgs, "Add one editable geometric shape, optionally with text."),
    "add_image": (AddImageArgs, "Embed one local image in a slide."),
    "add_line": (AddLineArgs, "Draw one line or arrow between two points on a slide."),
    "add_table": (AddTableArgs, "Add one editable table using rows of text cells."),
    "add_chart": (AddChartArgs, "Add one editable chart using categories and data series."),
    "remove_element": (RemoveElementArgs, "Remove one slide element by its ID from read_presentation."),
}


def presentation_command_args(name, args):
    """Convert one command into the internal ordered-edit format."""
    model, _ = PRESENTATION_COMMANDS[name]
    data = model.model_validate(args).model_dump(mode="json")
    path = data.pop("path")
    if name == "create_presentation":
        command = {"path": path, "create": True, **data}
    elif name == "resize_presentation":
        command = {"path": path, "edits": [{"action": "resize", **data}]}
    elif name == "set_presentation_theme":
        command = {"path": path, "edits": [{"action": "theme", "theme": data}]}
    elif name in {"add_slide", "edit_slide", "move_slide", "remove_slide", "remove_element"}:
        command = {"path": path, "edits": [{"action": name, **data}]}
    else:
        slide = data.pop("slide")
        replace = data.pop("replace_shape_id")
        kind = name.removeprefix("add_")
        if kind == "line" and data.pop("arrow"):
            kind = "arrow"
        edit = {"action": "add_element", "slide": slide, "element": {"kind": kind, **data}}
        if replace is not None:
            edit.update(action="replace_element", shape_id=replace)
        command = {"path": path, "edits": [edit]}
    return WritePresentationArgs.model_validate(command).model_dump(mode="json")


def command_validation_message(name, model, exc):
    if isinstance(exc, ValidationError):
        details = []
        for error in exc.errors(include_url=False, include_input=False, include_context=False):
            location = ".".join(str(part) for part in error["loc"]) or "arguments"
            details.append(f"{location}: {error['msg']}")
        reason = "; ".join(details)
    else:
        reason = str(exc)
    required = ", ".join(key for key, field in model.model_fields.items() if field.is_required())
    allowed = ", ".join(model.model_fields)
    return (f"{name}: {reason}. Required arguments: {required}. "
            f"Accepted arguments: {allowed}. No changes were made. Correct the indicated arguments before retrying.")
