"""Segment Slicer: split curves where cutting curves cross them, from a live preview.

Ported under ADR 0005; source recorded in the release record (R17). The page submits the pieces it showed. Model changes
run after the window closes, in the original pyRevit command context, never from a browser callback.
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas
from formwork_engine.profile import Profile

MODULES = ("curves", "cuts", "geometry", "review", "run")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba
    # A line in three pieces, with a slanted blade through each gap. Original artwork.
    for left, right in ((2.5, 8.0), (13.0, 19.0), (24.0, 29.5)):
        canvas.fill(lambda x, y, left=left, right=right: left <= x < right and 14.9 <= y < 17.1, ink)
    for middle in (10.5, 21.5):
        canvas.fill(lambda x, y, middle=middle: 6 <= y < 26 and abs(x - middle - (16 - y) * 0.25) < 1.2, accent)
    return canvas.to_png()


TOOL = ToolPort(
    surface="segment-slicer",
    title="Segment Slicer",
    tooltip="Split curves where cutting curves cross them, with a preview. Can delete what is inside or outside a closed boundary.",
    panel="Elements",
    bundle="SegmentSlicer",
    templates="segment_slicer",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_slice_" + name + ".py", name + ".py") for name in MODULES),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Segment Slicer needs a live Revit check of a slice, and of a boundary deletion, with one Undo for each; offline checks use a "
              "stand-in for Revit.",
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
