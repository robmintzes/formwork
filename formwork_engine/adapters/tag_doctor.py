"""Tag Doctor: find the tags that will print wrong, say why, and help to fix them."""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas
from formwork_engine.profile import Profile

MODULES = ("owners", "rules", "reader", "views", "writer")


def icon(profile: Profile, dark: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba

    def depth(x: float, y: float) -> float:
        """How far a point is inside a tag with a pointed end."""
        return min(23.0 - x, y - 4.5, 18.5 - y, (x - 2.0 - 1.05 * abs(y - 11.5)) / 1.45)
    # A tag with a line of text, and a pulse that runs out of it. Original artwork.
    canvas.fill(lambda x, y: 0.0 <= depth(x, y) < 1.9, ink)
    canvas.fill(lambda x, y: (x - 8.5) ** 2 + (y - 11.5) ** 2 < 2.2, ink)
    canvas.fill(lambda x, y: 12.0 <= x < 19.5 and 10.6 <= y < 12.4, ink)
    points = ((3.0, 25.0), (11.0, 25.0), (14.0, 21.0), (18.0, 29.5), (21.0, 25.0), (29.5, 25.0))

    def on_line(x: float, y: float) -> bool:
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            along = max(0.0, min(1.0, ((x - x0) * (x1 - x0) + (y - y0) * (y1 - y0)) / ((x1 - x0) ** 2 + (y1 - y0) ** 2)))
            if (x - x0 - along * (x1 - x0)) ** 2 + (y - y0 - along * (y1 - y0)) ** 2 < 1.05:
                return True
        return False
    canvas.fill(on_line, accent)
    return canvas.to_png()


TOOL = ToolPort(
    surface="tag-doctor",
    title="Tag Doctor",
    tooltip="Find the tags that will print wrong before a set goes out: question marks, blanks, tags that lost their element, room problems and typed cover-ups. "
            "Says why in a sentence, and helps to fix it. Grew out of Refresh Tags by Junho Lee.",
    panel="Annotation",
    bundle="TagDoctor",
    templates="tag_doctor",
    files=(
        ("script.py", "script.py"),
        *(("{ns}_doctor_" + name + ".py", name + ".py") for name in MODULES),
        ("tool.html", "tool.html"),
        ("tool.css", "tool.css"),
        ("tool.js", "tool.js"),
    ),
    icon=icon,
    live_gate="Tag Doctor needs a live Revit check of what tags print before and after their view is drawn, of tags that lost their element, and of what "
              "refreshing and reattaching do; offline checks use a stand-in for Revit.",
    bundle_lines=("context: doc-project",),
)


def render(profile: Profile) -> RenderResult:
    return render_tool(profile, TOOL)
