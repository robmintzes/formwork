"""Material Legend: a finish legend with a swatch for each material, kept up to date in place.

Ported under ADR 0005; source recorded in the release record (R21). The window stays open after a run, for the next one.
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas
from formwork_engine.profile import Profile

MODULES = ("rules", "plan", "stamps", "reader", "writer")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba

    def frame(top: float):
        return lambda x, y: 3.0 <= x < 15.0 and top <= y < top + 7.0 and min(x - 3.0, 15.0 - x, y - top, top + 7.0 - y) < 1.5

    def label(top: float, right: float):
        return lambda x, y: 18.5 <= x < right and top + 2.6 <= y < top + 4.4
    # Three swatches with their labels: a solid one, one with lines, and an empty one. Original artwork.
    canvas.fill(lambda x, y: 3.0 <= x < 15.0 and 3.0 <= y < 10.0, accent)
    canvas.fill(lambda x, y: 3.0 <= x < 15.0 and 12.5 <= y < 19.5 and (x + y) % 4.0 < 1.3, accent)
    for top, right in ((3.0, 29.0), (12.5, 26.0), (22.0, 28.0)):
        canvas.fill(frame(top), ink)
        canvas.fill(label(top, right), ink)
    return canvas.to_png()


TOOL = ToolPort(
    surface="material-legend",
    title="Material Legend",
    tooltip="Draw a finish legend with a swatch and a label for each material, or bring one up to date.",
    panel="Materials",
    bundle="MaterialLegend",
    templates="material_legend",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_legend_" + name + ".py", name + ".py") for name in MODULES),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("fill-pattern.js", "fill-pattern.js"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Material Legend needs a live Revit check of a new legend, an update after one was dragged, and its swatches; offline "
              "checks use a stand-in for Revit.",
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
