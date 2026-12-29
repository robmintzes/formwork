"""Legend Labels: the values of a type next to each legend component, as text, kept up to date in place.

This file describes the tool and is MIT, like the rest of the engine. The tool itself, in ``templates/legend_labels``, is adapted
from pyChilizer and is GPL-3.0-only (ADR 0011).
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import Origin, ToolPort, render_tool
from formwork_engine.png import Canvas
from formwork_engine.profile import Profile

MODULES = ("rules", "owners", "plan", "stamps", "reader", "writer")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba

    def bar(left: float, top: float, right: float, bottom: float):
        return lambda x, y: left <= x < right and top <= y < bottom
    # Two doors as a legend shows them, each with the lines of its label under it. Original artwork.
    for left in (3.0, 18.0):
        canvas.fill(lambda x, y, left=left: left <= x < left + 11.0 and 3.0 <= y < 19.0 and min(x - left, left + 11.0 - x, y - 3.0) < 1.7, ink)
        canvas.fill(bar(left + 7.0, 10.5, left + 8.5, 12.5), ink)
        canvas.fill(bar(left, 22.0, left + 11.0, 24.0), accent)
        canvas.fill(bar(left, 26.5, left + 7.0, 28.5), accent)
    return canvas.to_png()


TOOL = ToolPort(
    surface="legend-labels",
    title="Legend Labels",
    tooltip="Write the values of a type next to each legend component, or bring them up to date. Revit can't put tags in a legend. "
            "After Junho Lee's Tag Legend, which came from pyChilizer by Daria Ivanciucova.",
    panel="Annotation",
    bundle="LegendLabels",
    templates="legend_labels",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_labels_" + name + ".py", name + ".py") for name in MODULES),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Legend Labels needs a live Revit check of all six places, of a second run after a component and a label were moved, and of a "
              "duplicated legend; offline checks use a stand-in for Revit.",
    origin=Origin(
        license_id="GPL-3.0-only",
        work="pyChilizer's Tag Legend",
        author="Daria Ivanciucova",
        url="https://github.com/ArchilizerLtd/pyChilizer",
        revision="as published before 2026-08-07",
        changes="Brought into a firm's toolbar by Junho Lee. Rewritten by Rob Mintzes, September to December 2026: one window with a preview, "
                "an order for the lines, a text style for each, and labels that are updated instead of written twice. Brought into Formwork on "
                "2026-12-29.",
    ),
    bundle_lines=("context: doc-project",),
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
