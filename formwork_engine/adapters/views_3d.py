"""3D by Workset and 3D by Scope Box: a 3D view for each workset or scope box that is checked.

This file describes the tools and is MIT, like the rest of the engine. The tools themselves are one, in ``templates/views_3d``, with
two buttons. It follows EF-Tools and is GPL-3.0-only (ADR 0011).
"""

from __future__ import annotations

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import Origin, ToolPort, render_tool
from formwork_engine.png import Canvas
from formwork_engine.profile import Profile

MODULES = ("rules", "reader", "writer")
FILES = (
    ("script.py", "script.py"),
    *(("{ns}_views3d_" + name + ".py", name + ".py") for name in MODULES),
    ("tool.html", "tool.html"),
    ("tool.css", "tool.css"),
    ("tool.js", "tool.js"),
)
ORIGIN = Origin(
    license_id="GPL-3.0-only",
    work="EF-Tools' tool that makes a 3D view for each workset",
    author="Erik Frits",
    url="https://github.com/ErikFrits/EF-Tools",
    revision="2021-12-08",
    changes="Junho Lee brought it into a firm's toolbar, and made the same for scope boxes on 2024-10-24. Rewritten by Rob Mintzes, September 2026: "
            "a list to choose from, with the names before anything is made. Brought into Formwork on 2026-12-29, where the view type and the folder in "
            "the Project Browser are the user's to choose.",
)


def _colors(profile: Profile, dark: bool):
    return (profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba,
            profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba)


def workset_icon(profile: Profile, dark: bool) -> bytes:
    canvas, (ink, accent) = Canvas(32, 32), _colors(profile, dark)

    def plate(middle: float, larger: float = 0.0):
        return lambda x, y: abs(x - 16.0) / (13.0 + 2 * larger) + abs(y - middle) / (6.0 + larger) <= 1.0
    # Three plates on top of each other, one of them picked out. Original artwork.
    for middle, color in ((9.0, ink), (16.0, accent), (23.0, ink)):
        shown, above = plate(middle), plate(middle - 7.0, 1.6)
        canvas.fill(lambda x, y, shown=shown, above=above, top=middle == 9.0: shown(x, y) and (top or not above(x, y)), color)
    return canvas.to_png()


def scope_box_icon(profile: Profile, dark: bool) -> bytes:
    canvas, (ink, accent) = Canvas(32, 32), _colors(profile, dark)

    def cube(size: float):
        return lambda x, y: abs(x - 16.0) <= size * 0.866 and abs(x - 16.0) * 0.5 + abs(y - 16.0) * 0.866 <= size * 0.866
    outer, inner, solid = cube(14.5), cube(12.6), cube(8.0)
    canvas.fill(lambda x, y: outer(x, y) and not inner(x, y), ink)
    # The lines between the three faces of the cube in the box stay open. Original artwork.
    canvas.fill(lambda x, y: solid(x, y) and abs(y - 16.0 + abs(x - 16.0) * 0.577) > 0.8 and not (y > 16.0 and abs(x - 16.0) < 0.7), accent)
    return canvas.to_png()


WORKSET = ToolPort(
    surface="3d-by-workset",
    title="3D by Workset",
    tooltip="Make a 3D view for each workset you check. Each one shows only its own workset. "
            "After EF-Tools by Erik Frits, and Junho Lee.",
    panel="Views",
    bundle="ThreeDByWorkset",
    templates="views_3d",
    files=FILES,
    icon=workset_icon,
    live_gate="3D by Workset needs a live Revit check in a workshared project: what each view shows, with a closed workset too, a view type with a "
              "view template, and the folder in the Project Browser; offline checks use a stand-in for Revit.",
    origin=ORIGIN,
    bundle_lines=("context: doc-project",),
    documents=("workset-spec.md", "workset-doc.md"),
)
SCOPE_BOX = ToolPort(
    surface="3d-by-scope-box",
    title="3D by Scope Box",
    tooltip="Make a 3D view for each scope box you check, with a section box in the same place. "
            "After Create Coordination Views by Junho Lee; one tool with 3D by Workset, after EF-Tools by Erik Frits.",
    panel="Views",
    bundle="ThreeDByScopeBox",
    templates="views_3d",
    files=FILES,
    icon=scope_box_icon,
    live_gate="3D by Scope Box needs a live Revit check that each section box is where its scope box is, with one that is turned too, and of the folder "
              "in the Project Browser; offline checks use a stand-in for Revit.",
    origin=ORIGIN,
    bundle_lines=("context: doc-project",),
    documents=("box-spec.md", "box-doc.md"),
)


def render_workset(profile: Profile) -> RenderResult:
    return render_tool(profile, WORKSET)


def render_scope_box(profile: Profile) -> RenderResult:
    return render_tool(profile, SCOPE_BOX)
