"""Type Mark Sync: the mark of the finish material as the Type Mark of floor, ceiling, roof and Generic Model types.

Ported under ADR 0005; source recorded in the release record (R22). The window stays open after a run, for the next one.
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas
from formwork_engine.profile import Profile

MODULES = ("rules", "plan", "export", "reader", "writer")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba

    def tag(x: float, y: float) -> bool:
        return 13.0 <= x < 30.0 and 3.0 <= y < 13.0
    # A floor in section with its finish layer on top, and the tag that takes that layer's mark. Original artwork.
    canvas.fill(lambda x, y: tag(x, y) and min(x - 13.0, 30.0 - x, y - 3.0, 13.0 - y) < 1.8, ink)
    canvas.fill(lambda x, y: 16.5 <= x < 26.5 and 7.1 <= y < 8.9, accent)
    canvas.fill(lambda x, y: 20.6 <= x < 22.4 and 13.0 <= y < 17.0, ink)
    canvas.fill(lambda x, y: 2.0 <= x < 30.0 and 17.0 <= y < 21.0, accent)
    canvas.fill(lambda x, y: 2.0 <= x < 30.0 and 22.5 <= y < 29.0
                and (min(x - 2.0, 30.0 - x, y - 22.5, 29.0 - y) < 1.5 or (x + y) % 5.0 < 1.3), ink)
    return canvas.to_png()


TOOL = ToolPort(
    surface="type-mark-sync",
    title="Type Mark Sync",
    tooltip="Write the mark of the finish material into the Type Mark of floor, ceiling and roof types.",
    panel="Materials",
    bundle="TypeMarkSync",
    templates="type_mark_sync",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_typemark_" + name + ".py", name + ".py") for name in MODULES),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Type Mark Sync needs a live Revit check of marks and names on floor, ceiling, roof and Generic Model types, and of a "
              "workshared project; offline checks use a stand-in for Revit.",
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
