"""Copy Filters: put view filters, with their look, onto view templates.

This file describes the tool and is MIT, like the rest of the engine. The tool itself, in
``templates/copy_filters``, follows EF-Tools' tool of the same purpose and is GPL-3.0-only (ADR 0011).
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import Origin, ToolPort, render_tool
from formwork_engine.png import Canvas, triangle
from formwork_engine.profile import Profile

MODULES = ("inventory", "planner", "revit", "run", "runner", "section")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba

    # One funnel and its copy, a step down and to the right. Original artwork.
    for x, y, color in ((2.5, 4.0, ink), (15.5, 13.0, accent)):
        canvas.fill(triangle((x, y), (x + 14.0, y), (x + 7.0, y + 9.0)), color)
        canvas.fill(lambda px, py: x + 5.5 <= px <= x + 8.5 and y + 5.0 <= py <= y + 14.5, color, (x, y, x + 14.0, y + 15.0))
    return canvas.to_png()


TOOL = ToolPort(
    surface="copy-filters",
    title="Copy Filters",
    tooltip="Copy view filters, with their look, onto view templates. A template can also move just some of its views "
            "to a copy that gets them. Filters already on a template stay. After EF-Tools by Erik Frits.",
    panel="Graphics",
    bundle="CopyFilters",
    templates="copy_filters",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_filters_" + name + ".py", name + ".py") for name in MODULES),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("template-tree.js", "template-tree.js"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Copy Filters needs a live Revit check that it changes, copies and undoes view templates, and that Stop "
              "lands between them; offline checks use a stand-in for Revit.",
    origin=Origin(
        license_id="GPL-3.0-only",
        work="EF-Tools' ViewFilters: Copy to Another View",
        author="Erik Frits",
        url="https://github.com/ErikFrits/EF-Tools",
        revision="version 1.1, 2023-01-17",
        changes="Rewritten by Rob Mintzes, 2026-10-24: view templates only, with a preview, copies of a template for some of "
                "its views, and view types. Brought into Formwork on 2026-12-27.",
    ),
    bundle_lines=("context: doc-project",),
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
