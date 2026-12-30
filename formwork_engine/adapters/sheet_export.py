"""Sheet Export: sheets as PDF, as DWG or as both, with every file name checked before anything is written.

``settings.json`` is the firm's to fill: by ``firm/overrides``, like any other generated file.
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas, triangle
from formwork_engine.profile import Profile

MODULES = ("names", "combine", "files", "records", "run", "reader", "writer")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba

    def edge(x: float, y: float, left: float, top: float, right: float, bottom: float) -> bool:
        return left <= x < right and top <= y < bottom and min(x - left, right - x, y - top, bottom - y) < 1.7
    # A sheet with its title block, a second one behind it, and an arrow that leaves. Original artwork.
    canvas.fill(lambda x, y: edge(x, y, 3.0, 8.0, 24.0, 24.0), ink)
    canvas.fill(lambda x, y: 18.0 <= x < 19.7 and 9.7 <= y < 22.3, ink)
    canvas.fill(lambda x, y: 7.0 <= x < 28.0 and 3.5 <= y < 5.2 or 26.3 <= x < 28.0 and 3.5 <= y < 15.0, ink)
    canvas.fill(lambda x, y: 9.6 <= x < 11.6 and 13.0 <= y < 25.0, accent)
    canvas.fill(triangle((5.6, 24.4), (15.6, 24.4), (10.6, 30.4)), accent)
    return canvas.to_png()


TOOL = ToolPort(
    surface="sheet-export",
    title="Sheet Export",
    tooltip="Export sheets to PDF, DWG or both. Shows every file name before anything is written, makes one combined PDF if you like, and goes on when a sheet fails.",
    panel="Output",
    bundle="SheetExport",
    templates="sheet_export",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_export_" + name + ".py", name + ".py") for name in MODULES),
        ("settings.json", "settings.json"),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Sheet Export needs a live Revit check of vector and raster PDFs, of DWGs with and without files for their views, of a combined set, of a Stop, and of a saved setup of each "
              "kind; offline checks use a stand-in for Revit, and combine real PDFs of Revit.",
    bundle_lines=("context: doc-project",),
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
