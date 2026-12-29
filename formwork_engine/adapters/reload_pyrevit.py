"""Reload: start a new pyRevit session, so changed tools appear without restarting Revit.

This file describes the tool and is MIT, like the rest of the engine. The tool itself, in
``templates/reload_pyrevit``, is adapted from pyRevit and is GPL-3.0-only (ADR 0011).
"""

from __future__ import annotations

import math

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import Origin, ToolPort, render_tool
from formwork_engine.png import Canvas, triangle
from formwork_engine.profile import Profile


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba

    # An open ring with an arrowhead at its end. Original artwork.
    def arc(x: float, y: float) -> bool:
        angle = math.degrees(math.atan2(y - 16, x - 16)) % 360
        return 8.5 <= math.hypot(x - 16, y - 16) <= 11.5 and not 285 < angle < 345

    canvas.fill(arc, ink)
    canvas.fill(triangle((18.0, 1.5), (18.0, 10.5), (24.5, 6.0)), accent)
    return canvas.to_png()


TOOL = ToolPort(
    surface="reload-pyrevit",
    title="Reload",
    tooltip="Reload pyRevit so new or changed tools appear in this session. Restart Revit instead after panels are "
            "renamed or moved. Adapted from pyRevit's Reload by Ehsan Iran-Nejad.",
    panel="Support",
    bundle="Reload",
    templates="reload_pyrevit",
    files=(("script.py", "script.py"),),
    icon=icon,
    live_gate="Reload needs a live Revit check that a changed tool appears after it runs.",
    origin=Origin(
        license_id="GPL-3.0-only",
        work="pyRevit's Reload",
        author="Ehsan Iran-Nejad and the pyRevit contributors",
        url="https://github.com/pyrevitlabs/pyRevit",
        revision="aed6d68d1da71390d7e189dfa80a758109f8a944",
        changes="2026-12-27, author and wording only.",
    ),
    bundle_lines=("context: zero-doc", "engine:", "  clean: true"),
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
