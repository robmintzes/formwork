"""Renumber Along Path: number viewports or elements in the order of a drawn path.

This file describes the tool and is MIT, like the rest of the engine. The tool itself, in
``templates/renumber_along_path``, is adapted from pyChilizer and is GPL-3.0-only (ADR 0011).
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import Origin, ToolPort, render_tool
from formwork_engine.png import Canvas, triangle
from formwork_engine.profile import Profile

MODULES = ("categories", "layout", "paths", "plan", "revit", "rooms", "write")
# The strokes of a 1, a 2 and a 3 on a 4 x 7 grid, as (left, top, right, bottom).
DIGITS = (
    ((1.5, 0, 3, 7), (0, 1, 1.5, 2.5), (0, 5.5, 4.5, 7)),
    ((0, 0, 4.5, 1.5), (3, 0, 4.5, 4), (0, 2.75, 4.5, 4.25), (0, 3, 1.5, 7), (0, 5.5, 4.5, 7)),
    ((0, 0, 4.5, 1.5), (3, 0, 4.5, 7), (0.5, 2.75, 4.5, 4.25), (0, 5.5, 4.5, 7)),
)


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba

    # 1, 2, 3, in the direction of the arrow under them. Original artwork.
    def bar(left: float, top: float, right: float, bottom: float):
        return lambda x, y: left <= x < right and top <= y < bottom
    for place, strokes in enumerate(DIGITS):
        x, y = 3.0 + 9.5 * place, 5.0
        for left, top, right, bottom in strokes:
            canvas.fill(bar(x + left * 1.5, y + top * 1.5, x + right * 1.5, y + bottom * 1.5), ink)
    canvas.fill(bar(3, 22.5, 24, 25), accent)
    canvas.fill(triangle((22.5, 18.5), (29.5, 23.75), (22.5, 29)), accent)
    return canvas.to_png()


TOOL = ToolPort(
    surface="renumber-along-path",
    title="Renumber Along Path",
    tooltip="Number a sheet's viewports, or elements in a view, in the order of a line you drew through them. You see every "
            "change before it is made. After pyChilizer's tools by Deyan Nenov.",
    panel="Annotation",
    bundle="RenumberAlongPath",
    templates="renumber_along_path",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_renumber_" + name + ".py", name + ".py") for name in MODULES),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("layout-diagram.js", "layout-diagram.js"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Renumber Along Path needs a live Revit check on a sheet and in a view, with one Undo for each; offline checks use a "
              "stand-in for Revit.",
    origin=Origin(
        license_id="GPL-3.0-only",
        work="pyChilizer's Renumber by Spline and Renumber Viewports",
        author="Deyan Nenov",
        url="https://github.com/ArchilizerLtd/pyChilizer",
        revision="as published before 2026-07-17",
        changes="Rewritten by Rob Mintzes, July to October 2026: one tool with a preview, polylines, numbers that swap safely, "
                "door numbers from rooms, and viewport layout. Brought into Formwork on 2026-12-28.",
    ),
    bundle_lines=("context: doc-project",),
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
