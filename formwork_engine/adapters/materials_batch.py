"""Materials Batch: keep the materials of a project in step with an Excel file.

Ported under ADR 0005; source recorded in the release record (R23). ``standards.csv`` is the firm's to fill: by ``firm/overrides``,
like any other generated file.
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas
from formwork_engine.profile import Profile

MODULES = ("source", "graphics", "review", "library", "excel", "run", "opened", "importing", "control", "reader", "writer")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba

    def swatch(x: float, y: float, top: float) -> bool:
        return 3.0 <= x < 11.0 and top <= y < top + 7.0
    # A list with a swatch at the head of each row: solid, hatched and empty. Original artwork.
    for top in (3.0, 12.5, 22.0):
        canvas.fill(lambda x, y, top=top: swatch(x, y, top) and min(x - 3.0, 11.0 - x, y - top, top + 7.0 - y) < 1.5, ink)
        canvas.fill(lambda x, y, top=top: 14.0 <= x < (29.0 if top != 12.5 else 25.0) and top + 2.6 <= y < top + 4.4, ink)
    canvas.fill(lambda x, y: swatch(x, y, 3.0), accent)
    canvas.fill(lambda x, y: swatch(x, y, 12.5) and (x + y) % 4.0 < 1.5, accent)
    return canvas.to_png()


TOOL = ToolPort(
    surface="materials-batch",
    title="Materials Batch",
    tooltip="Create and update the project's materials from an Excel file: names, marks, patterns and colors.",
    panel="Materials",
    bundle="MaterialsBatch",
    templates="materials_batch",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_materials_" + name + ".py", name + ".py") for name in MODULES),
        ("standards.csv", "standards.csv"),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("fill-pattern.js", "../material_legend/fill-pattern.js"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Materials Batch needs a live Revit check of new, changed, renamed and deleted materials, of a workshared project, and of a "
              "library that Excel has open; offline checks use a stand-in for Revit.",
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
