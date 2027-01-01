"""Show only our own grids and levels: view templates hide those of the consultants. The button has the firm's short name in it."""

from __future__ import annotations

from dataclasses import replace
import math

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas
from formwork_engine.profile import Profile

MODULES = ("reader", "writer")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba

    def grid(at: float, color: tuple[int, int, int, int], faint: bool) -> None:
        canvas.fill(lambda x, y: 3.9 < math.hypot(x - at, y - 7.5) < 5.6 and (not faint or (math.degrees(math.atan2(y - 7.5, x - at)) + 360) % 45 < 24), color)
        canvas.fill(lambda x, y: at - 0.9 <= x < at + 0.9 and 13.0 <= y < 30.0 and (not faint or (y - 13.0) % 4.6 < 2.3), color)
    # Two grid lines with their bubbles: ours, and one that fades. Original artwork.
    grid(9.0, accent, False)
    grid(23.0, ink, True)
    return canvas.to_png()


TOOL = ToolPort(
    surface="own-grids-levels",
    title="Show Own Grids & Levels Only",
    tooltip="Hide the grids and levels of linked models in the view templates that you choose, and show only your own. Yours are those on one workset.",
    panel="Levels",
    bundle="OwnGridsLevels",
    templates="own_grids",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_owngrids_" + name + ".py", name + ".py") for name in MODULES),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Show Own Grids & Levels Only needs a live Revit check of what the filter hides in linked models with and without a workset of the same name; offline checks use a stand-in for Revit.",
    bundle_lines=("context: doc-project",),
)


def for_firm(profile: Profile) -> ToolPort:
    """The same with the firm's name on the button, such as Show BIMxBert Grids & Levels Only."""
    return replace(TOOL, title="Show {} Grids & Levels Only".format(profile.config.identity.short_name))


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, for_firm(profile))
