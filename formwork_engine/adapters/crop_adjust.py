"""Bulk Crop Adjust: expand, shrink or resize the crops of many views, from a live preview.

Ported under ADR 0005; source recorded in the release record (R19). The window stays open after a change, for the next one.
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas
from formwork_engine.profile import Profile

MODULES = ("plan", "reader", "writer")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba

    def frame(low: float, high: float, width: float):
        return lambda x, y: low <= x < high and low <= y < high and not (low + width <= x < high - width and low + width <= y < high - width)

    def corner(x: float, y: float) -> bool:
        across, down = min(x, 32 - x), min(y, 32 - y)
        return 3.0 <= across < 10.5 and 3.0 <= down < 10.5 and (across < 5.0 or down < 5.0)
    # A crop, and the four corners it grows to. Original artwork.
    canvas.fill(frame(9.0, 23.0, 1.8), ink)
    canvas.fill(corner, accent)
    return canvas.to_png()


TOOL = ToolPort(
    surface="crop-adjust",
    title="Bulk Crop Adjust",
    tooltip="Expand, shrink or resize the crops of many views at once, by a distance on the sheet or in the model, with a live preview.",
    panel="Views",
    bundle="CropAdjust",
    templates="crop_adjust",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_crop_" + name + ".py", name + ".py") for name in MODULES),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("crop-drawing.css", "crop-drawing.css"),
        ("crop-drawing.js", "crop-drawing.js"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Bulk Crop Adjust needs a live Revit check of crops changed in several kinds of views, with one Undo for each; offline checks use a "
              "stand-in for Revit.",
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
