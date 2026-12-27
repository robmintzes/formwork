"""Pattern Studio: draw, check and create Revit fill patterns.

This file describes the tool and is MIT, like the rest of the engine. The tool itself, in
``templates/pattern_studio``, contains pyRevit's pattern engine and is GPL-3.0-only (ADR 0011).
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import Origin, ToolPort, render_tool
from formwork_engine.png import Canvas
from formwork_engine.profile import Profile

# In load order. They share one global scope, as the source's do.
PAGE_SCRIPTS = (
    "tool-motion", "state", "units", "geometry", "transform", "decompile", "analyze", "render", "dims", "preview",
    "tools", "commands", "dimension", "underlay", "pattern-types", "generators", "pattern-file", "open-pattern",
    "import-source", "command-catalog", "shell", "main",
)
MODULES = ("engine", "guide_view", "library", "pattern_file", "plan", "revit", "source_import", "storage")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba

    def bar(x0: float, y0: float, x1: float, y1: float, color: tuple[int, int, int, int]) -> None:
        canvas.fill(lambda x, y: x0 <= x <= x1 and y0 <= y <= y1, color, (x0, y0, x1, y1))

    # Three courses of running bond with one brick picked out: a repeat, and its cell. Original artwork.
    for y in (5, 12, 19, 26):
        bar(4, y, 28, y + 1.5, ink)
    for row, joints in enumerate(((4, 15, 26.5), (9.5, 20.5), (4, 15, 26.5))):
        for x in joints:
            bar(x, 5 + 7 * row, x + 1.5, 13 + 7 * row, ink)
    bar(11, 13.5, 20.5, 19, accent)
    return canvas.to_png()


TOOL = ToolPort(
    surface="pattern-studio",
    title="Pattern Studio",
    tooltip="Draw or import linework, check how it repeats, and create a Revit fill pattern from it. "
            "Uses the pattern engine from pyRevit's Make Pattern by Ehsan Iran-Nejad.",
    panel="Materials",
    bundle="PatternStudio",
    templates="pattern_studio",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_pattern_" + name + ".py", name + ".py") for name in MODULES),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        *(("js/" + name + ".js", "js/" + name + ".js") for name in PAGE_SCRIPTS),
    ),
    icon=icon,
    live_gate="Pattern Studio needs a live Revit check that it creates, updates and undoes model and drafting patterns; "
              "offline checks cover the page, the values it sends and the transaction logic only.",
    origin=Origin(
        license_id="GPL-3.0-only",
        work="pyRevit's Make Pattern (the pattern engine)",
        author="Ehsan Iran-Nejad and the pyRevit contributors",
        url="https://github.com/pyrevitlabs/pyRevit",
        revision="the copy in Rob Mintzes's Pattern Studio, 2026-12-15",
        changes="2026-12-27. The engine reports the lines it turns or leaves out, keeps a pattern's orientation and raises "
                "when Revit refuses. The rest of the tool is Rob Mintzes's own work, given under the same license.",
    ),
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
