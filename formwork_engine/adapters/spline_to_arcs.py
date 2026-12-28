"""Spline to Arcs: replace a spline with arcs that follow it, from a live preview.

Ported under ADR 0005; source recorded in the release record (R16). The page submits the fit it showed. Model changes run
after the window closes, in the original pyRevit command context, never from a browser callback.
"""

from __future__ import annotations

import math

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas, circle
from formwork_engine.profile import Profile

MODULES = ("annotate", "build", "dimensions", "fitter", "lines", "preferences", "profile", "run", "walls")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba
    # Two arcs that meet where the curve turns, with a tick at each end and at the joint. Original artwork.
    for step in range(0, 181, 2):
        turn = math.radians(step)
        for x, y in ((9.75 - 6.25 * math.cos(turn), 16 - 9 * math.sin(turn)), (22.25 - 6.25 * math.cos(turn), 16 + 9 * math.sin(turn))):
            canvas.fill(circle(x, y, 1.1), ink, (x - 2, y - 2, x + 2, y + 2))
    for x in (3.5, 16.0, 28.5):
        canvas.fill(lambda px, py, x=x: x - 1.1 <= px < x + 1.1 and 11.5 <= py < 20.5, accent)
    return canvas.to_png()


TOOL = ToolPort(
    surface="spline-to-arcs",
    title="Spline to Arcs",
    tooltip="Replace a spline with arcs that follow it closely, with a live preview. Can build walls on the arcs and dimension them.",
    panel="Elements",
    bundle="SplineToArcs",
    templates="spline_to_arcs",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_arcs_" + name + ".py", name + ".py") for name in MODULES),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("fit-preview.css", "fit-preview.css"),
        ("fit-preview.js", "fit-preview.js"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Spline to Arcs needs a live Revit check of a conversion, of walls and of dimensions, with one Undo for each; offline checks use a "
              "stand-in for Revit.",
    bundle_lines=(),
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
