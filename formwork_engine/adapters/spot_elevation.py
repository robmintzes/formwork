"""Custom Spot Elevation: a spot elevation with a label that fits what was clicked, such as T.O. COUNTER.

Ported under ADR 0005; source recorded in the release record (R34). The firm's labels are in ``labels.json``, which a workspace replaces.
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas
from formwork_engine.profile import Profile

MODULES = ("words", "reader", "symbols", "writer")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba

    def far(x: float, y: float) -> float:
        return ((x - 10.5) ** 2 + (y - 18.0) ** 2) ** 0.5
    # The target of a spot elevation, its line, and a label on it. Original artwork.
    canvas.fill(lambda x, y: 5.6 < far(x, y) < 7.6, ink)
    canvas.fill(lambda x, y: far(x, y) <= 5.7 and (x < 10.5) == (y < 18.0), ink)
    canvas.fill(lambda x, y: 17.0 < y < 19.0 and 17.0 < x < 30.0, ink)
    canvas.fill(lambda x, y: 8.0 < y < 14.0 and 17.5 < x < 29.5, accent)
    return canvas.to_png()


TOOL = ToolPort(
    surface="custom-spot-elevation",
    title="Custom Spot Elevation",
    tooltip="Place a spot elevation with a label that fits what you click, such as T.O. COUNTER. In an elevation or a section, click the button, then a face or an edge, then where the label goes.",
    panel="Annotation",
    bundle="CustomSpotElevation",
    templates="spot_elevation",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_spot_" + name + ".py", name + ".py") for name in MODULES),
        ("labels.json", "labels.json"),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Custom Spot Elevation needs a live Revit check of clicks on families, of where the label lands, and of a label that is added to a symbol; offline checks use a stand-in for Revit.",
    bundle_lines=("context: doc-project",),
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
