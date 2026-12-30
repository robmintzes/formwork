"""Align Scope Box and Align Section Box: turn a box in plan until it is in line with something in the model or in a link. One tool with two buttons."""

from __future__ import annotations

import math

from formwork_engine.adapters import RenderResult
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.png import Canvas
from formwork_engine.profile import Profile


def _icon(profile: Profile, dark: bool, dashed: bool) -> bytes:
    canvas = Canvas(32, 32)
    ink = profile.tokens.color("color.surface.default" if dark else "color.text.primary").rgba
    accent = profile.tokens.color("color.accent.soft" if dark else "color.accent.default").rgba
    cos, sin = math.cos(math.radians(-20)), math.sin(math.radians(-20))

    def inside(x: float, y: float) -> tuple[float, float]:
        """A place, as the turned box sees it from its middle."""
        return (x - 17.0) * cos + (y - 19.0) * sin, -(x - 17.0) * sin + (y - 19.0) * cos

    def on_box(x: float, y: float) -> bool:
        across, along = inside(x, y)
        on_edge = max(abs(across) - 10.0, abs(along) - 6.5)
        return -1.8 < on_edge <= 0 and (not dashed or (across + along + 40.0) % 5.0 < 3.2)
    # A box that has turned until it is in line with a wall above it. The scope box is dashed, as Revit draws it. Original artwork.
    canvas.fill(on_box, ink)
    canvas.fill(lambda x, y: abs(inside(x, y)[0]) < 12.5 and -12.6 < inside(x, y)[1] < -9.4, accent)
    return canvas.to_png()


SHARED = tuple(("{ns}_align_" + name + ".py", name + ".py") for name in ("angles", "reference"))
SCOPE_BOX = ToolPort(
    surface="align-scope-box",
    title="Align Scope Box",
    tooltip="Turn a scope box in plan until it is in line with a wall, a grid, a line, an edge or a face, also one in a linked model. It turns about its center, by the smallest angle.",
    panel="Views",
    bundle="AlignScopeBox",
    templates="align_boxes",
    files=(("script.py", "scope.py"), *SHARED),
    icon=lambda profile, dark: _icon(profile, dark, True),
    live_gate="Align Scope Box needs a live Revit check of clicks on lines, edges and faces, of families and of a link that is turned; offline checks use a stand-in for Revit.",
    bundle_lines=("context: doc-project",),
    documents=("scope-spec.md", "scope-doc.md"),
)
SECTION_BOX = ToolPort(
    surface="align-section-box",
    title="Align Section Box",
    tooltip="Turn the section box of a 3D view in plan until it is in line with a wall, a grid, a line, an edge or a face, also one in a linked model. It turns about its center and keeps its size.",
    panel="Views",
    bundle="AlignSectionBox",
    templates="align_boxes",
    files=(("script.py", "section.py"), *SHARED),
    icon=lambda profile, dark: _icon(profile, dark, False),
    live_gate="Align Section Box needs a live Revit check of clicks on lines, edges and faces, and of a view whose section box follows a scope box; offline checks use a stand-in for Revit.",
    bundle_lines=("context: doc-project",),
    documents=("section-spec.md", "section-doc.md"),
)


def render_scope_box(profile: Profile) -> RenderResult:
    return render_tool(profile, SCOPE_BOX)


def render_section_box(profile: Profile) -> RenderResult:
    return render_tool(profile, SECTION_BOX)
