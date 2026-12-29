"""Auto Tag: put tags on what has none, in one plan or in many.

Ported under ADR 0005; source recorded in the release record (R24). The part that finds the views of a sheet was written anew, because the
source took it from a tool of somebody else.
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas
from formwork_engine.profile import Profile

MODULES = ("categories", "placement", "rules", "tally", "drawing", "control", "reader", "family", "writer")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba

    def depth(x: float, y: float) -> float:
        """How far a point is inside a tag with a pointed end."""
        return min(29.0 - x, y - 8.5, 23.5 - y, (x - 2.5 + 0.0 - 1.05 * abs(y - 16.0)) / 1.45)
    # A tag with a hole and two lines of text. Original artwork.
    canvas.fill(lambda x, y: 0.0 <= depth(x, y) < 2.0, ink)
    canvas.fill(lambda x, y: (x - 9.5) ** 2 + (y - 16.0) ** 2 < 2.6, ink)
    canvas.fill(lambda x, y: 14.0 <= x < 25.5 and 12.4 <= y < 14.4 or 14.0 <= x < 22.0 and 17.6 <= y < 19.6, accent)
    return canvas.to_png()


TOOL = ToolPort(
    surface="auto-tag",
    title="Auto Tag",
    tooltip="Tag what has no tag yet, in one plan or in every plan on the sheets, with a tag type and a place for each category.",
    panel="Annotation",
    bundle="AutoTag",
    templates="auto_tag",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_tags_" + name + ".py", name + ".py") for name in MODULES),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Auto Tag needs a live Revit check of tags with and without a leader, of rooms, linked models, dependent views and a turned plan; "
              "offline checks use a stand-in for Revit.",
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
