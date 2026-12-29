"""BIM Help: write to the people who look after Revit, open their support page, or suggest a tool."""

from __future__ import annotations

import math

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas, triangle
from formwork_engine.profile import Profile


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba

    # A speech bubble with a question mark in it. Original artwork.
    def bubble(x: float, y: float) -> bool:
        return 11.2 <= math.hypot(x - 16.0, y - 14.5) <= 13.0

    def hook(x: float, y: float) -> bool:
        return 3.2 <= math.hypot(x - 16.0, y - 11.5) <= 5.6 and not (x < 16.0 and y > 11.5)
    canvas.fill(bubble, ink)
    canvas.fill(triangle((6.0, 21.0), (13.0, 26.0), (5.0, 30.0)), ink)
    canvas.fill(hook, accent)
    canvas.fill(lambda x, y: 14.8 <= x <= 17.2 and 14.7 <= y <= 18.6, accent)
    canvas.fill(lambda x, y: math.hypot(x - 16.0, y - 21.6) <= 1.6, accent)
    return canvas.to_png()


TOOL = ToolPort(
    surface="bim-help",
    title="BIM Help",
    tooltip="Get help with Revit: start a mail with the names of the project and the view in it, open the support page, or suggest a tool. "
            "After BIM Help by Junho Lee.",
    panel="Support",
    bundle="BIMHelp",
    templates="bim_help",
    files=(("script.py", "script.py"),),
    icon=icon,
    live_gate="BIM Help needs a live Revit check that the mail opens as a draft with the right names in it, and that the pages open.",
    bundle_lines=("context: zero-doc",),
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
