"""Level Pair, Add Finish Levels and Add Slab Levels: the two levels of a floor, named as the firm names them. One tool with three buttons."""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas, triangle
from formwork_engine.profile import Profile

PAIR, FINISH, SLAB = "pair", "finish", "slab"


def _icon(profile: Profile, dark: bool, mode: str) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba
    # Two levels with their heads. The one that the button makes is in color. Original artwork.
    for y, color in ((10.0, ink if mode == SLAB else accent), (22.0, ink if mode == FINISH else accent)):
        canvas.fill(lambda x, at, y=y: 2.5 <= x < 21.0 and y - 0.9 <= at < y + 0.9, color)
        canvas.fill(triangle((20.5, y - 7.0), (29.5, y - 7.0), (25.0, y)), color)
    return canvas.to_png()


MODULES = ("names", "plan", "reader", "writer", "window")
SHARED = tuple(("{ns}_levels_" + name + ".py", name + ".py") for name in MODULES) + tuple((name, name) for name in ("tool.html", "tool.css", "tool.js"))


def _port(mode: str, surface: str, title: str, bundle: str, tooltip: str) -> ToolPort:
    return ToolPort(
        surface=surface,
        title=title,
        tooltip=tooltip,
        panel="Levels",
        bundle=bundle,
        templates="level_tools",
        files=(("script.py", mode + ".py"), *SHARED),
        icon=lambda profile, dark: _icon(profile, dark, mode),
        live_gate=title + " needs a live Revit check of the copies' extents, of levels from a linked model, of a dimension that follows the global parameter, and of a workshared project; offline checks use a stand-in for Revit.",
        bundle_lines=("context: doc-project",),
        documents=(mode + "-spec.md", mode + "-doc.md"),
    )


LEVEL_PAIR = _port(PAIR, "level-pair", "Level Pair", "LevelPair", "Make a new finish level and the slab level below it, with the extents of a level that is there, also one in a linked model. Names and heads are your firm's, or the project's.")
ADD_FINISH = _port(FINISH, "add-finish-levels", "Add Finish Levels", "AddFinishLevels", "Select slab levels. Each gets the name and the head of a slab level, and a finish level above it. Levels that are there never move.")
ADD_SLAB = _port(SLAB, "add-slab-levels", "Add Slab Levels", "AddSlabLevels", "Select finish levels. Each gets the name and the head of a finish level, and a slab level below it. Levels that are there never move.")


def render_pair(profile: Profile) -> RenderResult:
    return render_tool(profile, LEVEL_PAIR)


def render_finish(profile: Profile) -> RenderResult:
    return render_tool(profile, ADD_FINISH)


def render_slab(profile: Profile) -> RenderResult:
    return render_tool(profile, ADD_SLAB)
