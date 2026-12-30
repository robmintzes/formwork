"""Curve Boolean's real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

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
from formwork_engine.adapters.curve_boolean import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_regions
from tests.support.inplace_to_loadable import Guide, Window

made: dict[str, Profile] = {}
kept: list[tempfile.TemporaryDirectory] = []


@functools.lru_cache(maxsize=None)
def python_folder(name: str) -> str:
    """The generated Python of this profile's web kit and of the tool, in one folder for the whole process: Python keeps what it has compiled there."""
    kept.append(tempfile.TemporaryDirectory(prefix="formwork-boolean-python-"))
    profile = made[name]
    library, folder = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/", TOOL.button_dir(profile) + "/"
    for file in web_host.render(profile).files + render_tool(profile, TOOL).files:
        for prefix in (library, folder):
            if file.path.startswith(prefix) and file.path.endswith(".py"):
                target = Path(kept[-1].name, file.path[len(prefix):].replace("script.py", "boolean_script.py"))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(file.content)
    return kept[-1].name


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None, page=None):
    """The generated ``script.py`` as a module, with its own modules and the real bridge. ``page(window)`` is what the user does in the window."""
    technical = profile.config.technical
    package, ui, prefix = layout.web_host_package(technical), layout.ui_kit_package(technical), technical.namespace + "_boolean"
    windows = []

    class Shown(Window):
        def show(self):
            windows.append(self)
            if page is not None:
                page(self)
    host, guide = types.ModuleType(package + ".host"), types.ModuleType(ui + ".selection_guide")
    host.WebToolWindow, host.WebView2HostError, guide.SelectionGuide = Shown, type("WebView2HostError", (Exception,), {}), Guide
    stubs = {**revit_regions.modules(doc, alerts), package + ".host": host, ui: types.ModuleType(ui), ui + ".selection_guide": guide}
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-boolean-") as directory:
        made[technical.namespace] = profile
        python = python_folder(technical.namespace)
        for name in list(sys.modules):
            if name.split(".")[0] == package or name.startswith((prefix, "boolean_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, python)
        try:
            script = importlib.import_module("boolean_script")
            script.windows, script.logged = windows, []
            script.remembered.FOLDER = str(Path(directory, "remembered"))
            for module in (script, script.curves, script.writer, script.remembered, sys.modules[package + ".changes"], sys.modules[package + ".line_elements"]):
                module.log = lambda text, *args: script.logged.append(text.format(*args))
            yield script
        finally:
            sys.path.remove(python)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


def flower(doc):
    """Twelve circles around a middle, which make many regions."""
    return revit_regions.draw(doc, *[revit_regions.circle(10 * math.cos(step * math.pi / 6), 10 * math.sin(step * math.pi / 6), 6.5) for step in range(12)])


class PreviewHost:
    """The tool behind the browser preview. It opens on a square, a circle that crosses it, and a small square inside. ``?flower`` has twelve circles, ``?round`` ellipses, ``?old`` is a family in Revit 2022, where only
    lines can be made, ``?plain`` a project without filled region types, and ``?changes`` one in which the curves change right before the first press. Every second time that other curves are picked, nothing can be
    made of them. Revit doesn't make regions with holes in ``?refuses``."""

    def __init__(self, profile: Profile, query: str = ""):
        self.doc = doc = revit_regions.project(family=query == "old", year="2022" if query == "old" else "2026")
        picked = doc.all_lines
        if query == "flower":
            picked = flower(doc)
        if query == "round":
            picked = revit_regions.draw(doc, revit_regions.ellipse(0, 0, 12, 6), revit_regions.ellipse(6, 0, 4, 9), revit_regions.Line(revit_regions.XYZ(-14, 2), revit_regions.XYZ(14, 2)))
        if query == "plain":
            for fill in doc.fills:
                del doc.elements[fill.Id.Value]
        doc.refuses_regions = "The loops intersect." if query == "refuses" else ""
        doc.uidoc.Selection.picks = [doc.square, doc.square[:3], revit_regions.Canceled()] * 20
        self.query, self._loaded = query, loaded(profile, doc)
        self.script = self._loaded.__enter__()
        self.window = self.script.CurveBooleanWindow(doc.uidoc, picked)
        self.bridge = importlib.import_module(layout.web_host_package(profile.config.technical) + ".bridge").Bridge(self.window)

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def step(self) -> list[dict]:
        return []

    def message(self, text: str) -> list[dict]:
        if self.query == "changes" and '"execute"' in text:
            self.query, self.window.changed = "", True
            self.doc.inner[0].GeometryCurve = revit_regions.Line(revit_regions.XYZ(2, 1), revit_regions.XYZ(4, 1))
            for line, (start, end) in zip(self.doc.inner[1:], (((4, 1), (4, 4)), ((4, 4), (2, 4)), ((2, 4), (2, 1)))):
                line.GeometryCurve = revit_regions.Line(revit_regions.XYZ(*start), revit_regions.XYZ(*end))
        return [json.loads(self.bridge.dispatch_json(text))]
