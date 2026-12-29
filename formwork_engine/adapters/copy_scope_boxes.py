"""Copy Scope Boxes: copy scope boxes from linked models into the project, with names that are checked first.

Ported under ADR 0005; source recorded in the release record (R20). The window stays open after a run, for the next one.
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas
from formwork_engine.profile import Profile

MODULES = ("plan", "reader", "writer")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba

    def box(left: float, top: float, size: float, dashed: bool):
        def inside(x: float, y: float) -> bool:
            if not (left <= x < left + size and top <= y < top + size):
                return False
            edge = min(x - left, left + size - x, y - top, top + size - y) < 1.8
            return edge and (not dashed or (int(x - left) + int(y - top)) % 5 < 3)
        return inside
    # A dashed box in a link, and its copy in the project. Original artwork.
    canvas.fill(box(3.0, 3.0, 17.0, True), ink)
    canvas.fill(box(12.0, 12.0, 17.0, False), accent)
    return canvas.to_png()


TOOL = ToolPort(
    surface="copy-scope-boxes",
    title="Copy Scope Boxes",
    tooltip="Copy scope boxes from linked models into the project, in the same place, with names that are checked first.",
    panel="Views",
    bundle="CopyScopeBoxes",
    templates="copy_scope_boxes",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_boxes_" + name + ".py", name + ".py") for name in MODULES),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Copy Scope Boxes needs a live Revit check of copies from a moved and a turned link, and of their workset; offline checks use a "
              "stand-in for Revit.",
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
