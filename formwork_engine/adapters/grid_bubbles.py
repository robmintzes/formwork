"""Grid Bubbles: show, hide and line up grid heads in many views, from a live preview.

Ported under ADR 0005; source recorded in the release record (R18). The window stays open after a change, for the next one.
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas, circle, ring
from formwork_engine.profile import Profile

MODULES = ("plan", "reader", "rules", "writer")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba
    # Three grid lines on one line of heads: two bubbles, and an end without one. Original artwork.
    for x, top in ((7.0, 13.0), (16.0, 13.0), (25.0, 9.0)):
        canvas.fill(lambda px, py, x=x, top=top: x - 0.9 <= px < x + 0.9 and top <= py < 29.5, ink)
    for x in (7.0, 16.0):
        canvas.fill(ring(circle(x, 8.0, 5.0), circle(x, 8.0, 3.0)), accent)
    canvas.fill(lambda px, py: 22.0 <= px < 28.0 and 8.0 <= py < 9.8, accent)
    return canvas.to_png()


TOOL = ToolPort(
    surface="grid-bubbles",
    title="Grid Bubbles",
    tooltip="Show or hide grid bubbles in many views at once and line up the grid heads, with a live preview.",
    panel="Annotation",
    bundle="GridBubbles",
    templates="grid_bubbles",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_bubbles_" + name + ".py", name + ".py") for name in MODULES),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("grid-drawing.css", "grid-drawing.css"),
        ("grid-drawing.js", "grid-drawing.js"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Grid Bubbles needs a live Revit check of bubbles and of heads moved in several views, with one Undo for each; offline checks use a "
              "stand-in for Revit.",
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
