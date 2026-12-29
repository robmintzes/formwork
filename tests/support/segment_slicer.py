"""Segment Slicer's real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

from __future__ import annotations

import contextlib
import functools
import importlib
import json
import math
from pathlib import Path
import sys
import tempfile
import types

from formwork_engine.adapters import layout, web_host
from formwork_engine.adapters.segment_slicer import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_curves
from tests.support.inplace_to_loadable import Guide, Window
from tests.support.revit_curves import Arc, DetailCurve, Dimension, Ellipse, Line, ModelCurve, SketchPlane, SymbolicCurve, XYZ

made: dict[str, Profile] = {}


@functools.lru_cache(maxsize=None)
def python_files(name: str) -> tuple[tuple[str, bytes], ...]:
    """The generated Python of this profile's web kit and of the tool, by where it goes on the path."""
    profile = made[name]
    library = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(profile) + "/"
    return tuple((file.path[len(prefix):].replace("script.py", "slicer_script.py"), file.content)
                 for file in web_host.render(profile).files + render_tool(profile, TOOL).files
                 for prefix in (library, folder) if file.path.startswith(prefix) and file.path.endswith(".py"))


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None, overlaps: bool = True):
    """The generated ``script.py`` as a module, with its own modules and the real bridge. ``overlaps`` is False for a Revit
    before 2026, which tells where curves meet in another way."""
    technical = profile.config.technical
    package, ui_package = layout.web_host_package(technical), layout.ui_kit_package(technical)
    host, guide, ui = (types.ModuleType(name) for name in (package + ".host", ui_package + ".selection_guide", ui_package))
    host.WebToolWindow, host.WebView2HostError = Window, type("WebView2HostError", (Exception,), {})
    guide.SelectionGuide, ui.__path__ = Guide, []
    stubs = {**revit_curves.modules(doc, alerts, overlaps=overlaps), package + ".host": host, ui_package: ui, ui_package + ".selection_guide": guide}
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-slicer-") as directory:
        made[technical.namespace] = profile
        for path, content in python_files(technical.namespace):
            target = Path(directory, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        for name in list(sys.modules):
            if name.split(".")[0] in (package, ui_package) or name.startswith((technical.namespace + "_slice", "slicer_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, directory)
        try:
            script = importlib.import_module("slicer_script")
            for module in (script, script.runner, sys.modules[package + ".line_elements"]):
                module.log = lambda *args: None
            yield script
        finally:
            sys.path.remove(directory)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


class Drawing:
    """A project, or a family, to draw lines in."""

    def __init__(self, kind: str = "detail"):
        self.doc = revit_curves.Document(family=kind == "symbolic")
        self.kind = kind
        self.view = self.doc.ActiveView = revit_curves.ViewPlan(self.doc, "Level 1")
        self.plane = None if kind == "detail" else SketchPlane(self.doc)

    def draw(self, curve, plane=None):
        if self.kind == "detail":
            return DetailCurve(self.doc, curve, view=self.view)
        return (SymbolicCurve if self.kind == "symbolic" else ModelCurve)(self.doc, curve, plane=plane or self.plane)

    def line(self, *ends):
        return self.draw(Line(XYZ(*ends[:2]), XYZ(*ends[2:])))

    def arc(self, x, y, radius, start=0.0, end=360.0):
        return self.draw(Arc(XYZ(x, y), radius, math.radians(start), math.radians(end), XYZ(1), XYZ(0, 1)))

    def ellipse(self, x, y, across, up, start=0.0, end=360.0):
        return self.draw(Ellipse(XYZ(x, y), across, up, math.radians(start), math.radians(end), XYZ(1), XYZ(0, 1)))

    def box(self, left, bottom, right, top):
        corners = [(left, bottom), (right, bottom), (right, top), (left, top)]
        return [self.line(*(a + b)) for a, b in zip(corners, corners[1:] + corners[:1])]


def picker(picks: list, canceled: type):
    """What ``Selection.PickObjects`` does: the user picks these in turn, and then presses Escape."""
    def pick(kind, allowed, prompt):
        if not picks:
            raise canceled()
        found = picks.pop(0)
        if isinstance(found, Exception):
            raise found
        assert all(allowed.AllowElement(element) for element in found), "Revit would not let the user pick one of these"
        return [types.SimpleNamespace(ElementId=element.Id) for element in found]
    return pick


class PreviewHost:
    """The tool behind the browser preview. It opens on lines, arcs, a circle and an ellipse, one of them pinned and one
    dimensioned, and four lines around the middle that cut them. ``?open`` has only three of the four, ``?grid`` eighteen
    lines and two that cut them, ``?apart`` lines that nothing crosses, ``?dense`` three hundred lines, and ``?family``
    symbolic lines. "Pick again" picks other curves the first time, and is canceled after that."""

    def __init__(self, profile: Profile, query: str = ""):
        drawing = Drawing("symbolic" if query == "family" else "detail")
        targets, cutters = self.dense(drawing) if query == "dense" else self.grid(drawing) if query in ("grid", "apart") else self.mixed(drawing)
        if query == "apart":
            cutters = [drawing.line(30, -2, 30, 20)]
        if query == "open":
            cutters = cutters[:3]
        self._loaded = loaded(profile, drawing.doc)
        script = self._loaded.__enter__()
        again = [[drawing.line(2, -6, 2, 18), drawing.line(12, -6, 12, 18)], [drawing.line(-4, 2, 18, 2)]]
        uidoc = types.SimpleNamespace(Selection=types.SimpleNamespace(PickObjects=picker(again, script.OperationCanceledException)))
        self.window = script.SegmentSlicerWindow(drawing.doc, uidoc, (targets, cutters))
        package = layout.web_host_package(profile.config.technical)
        self.bridge = importlib.import_module(package + ".bridge").Bridge(self.window)

    @staticmethod
    def mixed(drawing: Drawing):
        targets = [drawing.line(-6, 2, 22, 2), drawing.line(-6, 5, 22, 5), drawing.line(-6, 8, 22, 8), drawing.line(3, 3, 9, 4),
                   drawing.arc(0, 10, 6, 180, 420), drawing.arc(16, 0, 3), drawing.ellipse(8, 12, 7, 2)]
        targets[1].Pinned, targets[2].attached = True, [Dimension(drawing.doc)]
        drawing.line(22, 2, 26, 6), drawing.line(26, 6, 30, 6), drawing.line(-6, 2, -9, 5)
        return targets, drawing.box(0, 0, 16, 12)

    @staticmethod
    def grid(drawing: Drawing):
        return [drawing.line(0, row, 12, row) for row in range(18)], [drawing.line(4, -1, 4, 18), drawing.line(8, -1, 8, 18)]

    @staticmethod
    def dense(drawing: Drawing):
        return [drawing.line(0, row / 8, 60, row / 8 + 6) for row in range(300)], drawing.box(10, 8, 48, 34)

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def message(self, text: str) -> list[dict]:
        return [json.loads(self.bridge.dispatch_json(text))]

    def step(self) -> list[dict]:
        return []
