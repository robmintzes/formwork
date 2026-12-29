"""InPlace to Loadable: turn an in-place family into a loadable one, in the same place.

This file describes the tool and is MIT, like the rest of the engine. The tool itself, in
``templates/inplace_to_loadable``, is adapted from pyChilizer and is GPL-3.0-only (ADR 0011).
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import Origin, ToolPort, render_tool
from formwork_engine.png import Canvas, rounded_rect
from formwork_engine.profile import Profile

MODULES = ("choices", "convert", "source")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba
    # Four corner marks, for the place, around the solid piece that now fills it. Original artwork.
    outer, inner = rounded_rect(3, 3, 29, 29, 0), rounded_rect(5.5, 5.5, 26.5, 26.5, 0)
    canvas.fill(lambda x, y: outer(x, y) and not inner(x, y) and abs(x - 16) > 6 and abs(y - 16) > 6, ink)
    canvas.fill(rounded_rect(10, 10, 22, 22, 0), accent)
    return canvas.to_png()


TOOL = ToolPort(
    surface="inplace-to-loadable",
    title="InPlace to Loadable",
    tooltip="Turn an in-place family into a loadable family, saved as a file and placed where the original is. You see "
            "what will be copied first. After pyChilizer's tool by Daria Ivanciucova.",
    panel="Elements",
    bundle="InPlaceToLoadable",
    templates="inplace_to_loadable",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_inplace_" + name + ".py", name + ".py") for name in MODULES),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="InPlace to Loadable needs a live Revit check that the new family matches the original in shape and place, "
              "and that one Undo brings the original back; offline checks use a stand-in for Revit.",
    origin=Origin(
        license_id="GPL-3.0-only",
        work="pyChilizer's InPlace to Loadable",
        author="Daria Ivanciucova",
        url="https://github.com/ArchilizerLtd/pyChilizer",
        revision="as published before 2025-11-19",
        changes="Reworked by Rob Mintzes, 2025 and 2026: a window with the template, the name and the folder, and the "
                "original kept unless asked otherwise. Brought into Formwork on 2026-12-27 with a preview of what is "
                "copied, checks that the new family matches, and nothing overwritten without asking.",
    ),
    bundle_lines=("context: doc-project",),
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
