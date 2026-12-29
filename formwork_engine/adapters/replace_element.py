"""Replace Element: put another family type in the place of elements, also one of another category."""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas, triangle
from formwork_engine.profile import Profile

MODULES = ("rules", "reader", "writer")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba

    # A square goes out and a round one comes in, along an arrow each. Original artwork.
    canvas.fill(lambda x, y: 3.0 <= x < 14.0 and 3.0 <= y < 14.0 and min(x - 3.0, 14.0 - x, y - 3.0, 14.0 - y) < 1.7, ink)
    canvas.fill(lambda x, y: (x - 23.0) ** 2 + (y - 23.0) ** 2 <= 36.0, accent)
    canvas.fill(lambda x, y: 18.0 <= x < 23.9 and 7.6 <= y < 9.4 or 22.1 <= x < 23.9 and 7.6 <= y < 11.0, ink)
    canvas.fill(triangle((19.5, 10.5), (26.5, 10.5), (23.0, 15.0)), ink)
    canvas.fill(lambda x, y: 8.1 <= x < 14.0 and 22.6 <= y < 24.4 or 8.1 <= x < 9.9 and 21.0 <= y < 24.4, ink)
    canvas.fill(triangle((5.5, 21.5), (12.5, 21.5), (9.0, 17.0)), ink)
    return canvas.to_png()


TOOL = ToolPort(
    surface="replace-element",
    title="Replace Element",
    tooltip="Put another family type in the place of the elements you pick, also one of another category. Place, rotation, values and tags come along "
            "where they can. After Replace Element by Junho Lee.",
    panel="Elements",
    bundle="ReplaceElement",
    templates="replace_element",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_replace_" + name + ".py", name + ".py") for name in MODULES),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Replace Element needs a live Revit check of heights, turned and mirrored elements, and of what tags do when they are moved to another "
              "element; offline checks use a stand-in for Revit.",
    bundle_lines=("context: doc-project",),
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
