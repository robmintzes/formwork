"""3D by Selection: a new 3D view with a section box around what is selected, also in linked models.

Ported under ADR 0005; source recorded in the release record (R32). It is MIT and has nothing of ``views_3d``, which makes 3D views for worksets and scope boxes and is under the GPL (ADR 0011).
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas
from formwork_engine.profile import Profile

MODULES = ("rules", "reader", "writer")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba
    corners = [(16.0, 2.5), (28.0, 9.0), (28.0, 22.5), (16.0, 29.5), (4.0, 22.5), (4.0, 9.0)]

    def near(a: tuple[float, float], b: tuple[float, float], width: float):
        def inside(x: float, y: float) -> bool:
            along = ((x - a[0]) * (b[0] - a[0]) + (y - a[1]) * (b[1] - a[1])) / ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2)
            along = min(1.0, max(0.0, along))
            return (x - a[0] - along * (b[0] - a[0])) ** 2 + (y - a[1] - along * (b[1] - a[1])) ** 2 < width ** 2
        return inside
    # A box in 3D, and in it what was selected. Original artwork.
    for start, end in zip(corners, corners[1:] + corners[:1]):
        canvas.fill(near(start, end, 1.1), ink)
    canvas.fill(lambda x, y: abs(x - 16.0) / 7.0 + abs(y - 12.5) / 3.9 < 1, accent)
    canvas.fill(lambda x, y: 9.0 < x < 15.3 and 13.6 + (x - 9.0) * 0.557 - 0.6 < y - 0.9 < 19.8 + (x - 9.0) * 0.557, accent)
    canvas.fill(lambda x, y: 16.7 < x < 23.0 and 13.6 + (23.0 - x) * 0.557 - 0.6 < y - 0.9 < 19.8 + (23.0 - x) * 0.557, accent)
    return canvas.to_png()


TOOL = ToolPort(
    surface="3d-by-selection",
    title="3D by Selection",
    tooltip="Make a 3D view with a section box around what you select, also in linked models, and open it. Choose its folder in the Project Browser and how far the box reaches beyond the selection.",
    panel="Views",
    bundle="ThreeDBySelection",
    templates="selection_3d",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_select3d_" + name + ".py", name + ".py") for name in MODULES),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="3D by Selection needs a live Revit check of selections in links, of rooms, and of the folder in the Project Browser that a new view gets; offline checks use a stand-in for Revit.",
    bundle_lines=("context: doc-project",),
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
