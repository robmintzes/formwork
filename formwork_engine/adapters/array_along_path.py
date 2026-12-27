"""Array Along Path: copies along lines or walls, from a live preview.

Ported under ADR 0005; source recorded in the release record (R07, R10). The page submits
a plan. Model changes run after the window closes, in the original pyRevit command
context, never from a browser callback.
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas, circle, ring, rounded_rect
from formwork_engine.profile import Profile


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba
    # A curved distribution track with three station blocks. Original artwork.
    for x in range(5, 28):
        y = 24 - ((x - 5) / 22.0) ** 2 * 16
        canvas.fill(circle(x, y, 0.8), ink, (x - 1, y - 1, x + 1, y + 1))
    for x, y in ((6, 22), (16, 18), (26, 7)):
        canvas.fill(ring(rounded_rect(x - 3, y - 3, x + 3, y + 3, 0),
                         rounded_rect(x - 1.5, y - 1.5, x + 1.5, y + 1.5, 0)), accent)
    return canvas.to_png()


TOOL = ToolPort(
    surface="array-along-path",
    title="Array Along Path",
    tooltip="Place copies of a family or group along lines or walls, with a live preview.",
    panel="Elements",
    bundle="ArrayAlongPath",
    templates="array_along_path",
    files=(
        ("script.py", "script.py"),
        ("{ns}_array_core.py", "core.py"),
        ("{ns}_array_plan.py", "plan.py"),
        ("{ns}_array_revit.py", "revit.py"),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("placement.js", "placement.js"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Array Along Path needs a live Revit placement and Undo check on lines and on walls; offline checks cover the preview, the placement math and the transaction logic only.",
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
