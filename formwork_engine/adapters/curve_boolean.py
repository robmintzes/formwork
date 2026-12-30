"""Curve Boolean: lines, filled regions or masking regions from the areas that curves enclose.

Ported under ADR 0005; source recorded in the release record (R33).
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas
from formwork_engine.profile import Profile

MODULES = ("regions", "offsets", "plan", "curves", "writer")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba

    def far(x: float, y: float, left: float, top: float) -> float:
        return ((x - left) ** 2 + (y - top) ** 2) ** 0.5
    # Two circles, and the region that they share. Original artwork.
    canvas.fill(lambda x, y: far(x, y, 11.5, 16.0) < 9.0 and far(x, y, 20.5, 16.0) < 9.0, accent)
    for left in (11.5, 20.5):
        canvas.fill(lambda x, y, left=left: 8.2 < far(x, y, left, 16.0) < 10.2, ink)
    return canvas.to_png()


TOOL = ToolPort(
    surface="curve-boolean",
    title="Curve Boolean",
    tooltip="Make lines, filled regions or masking regions from the areas that lines, arcs and ellipses enclose. Select curves, click the button, then choose the areas. Works in projects and in families.",
    panel="Elements",
    bundle="CurveBoolean",
    templates="curve_boolean",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_boolean_" + name + ".py", name + ".py") for name in MODULES),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Curve Boolean needs a live Revit check of regions with holes, of offsets, and of regions in families; offline checks use a stand-in for Revit.",
    bundle_lines=("context:", "  any:", "    - doc-project", "    - doc-family"),
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
