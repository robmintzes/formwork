"""Bulk Crop Adjust's real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

from __future__ import annotations

import contextlib
import functools
import importlib
import json
from pathlib import Path
import sys
import tempfile
import types

from formwork_engine.adapters import layout, web_host
from formwork_engine.adapters.crop_adjust import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_crops
from tests.support.inplace_to_loadable import Window

made: dict[str, Profile] = {}


@functools.lru_cache(maxsize=None)
def python_files(name: str) -> tuple[tuple[str, bytes], ...]:
    """The generated Python of this profile's web kit and of the tool, by where it goes on the path."""
    profile = made[name]
    library = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(profile) + "/"
    return tuple((file.path[len(prefix):].replace("script.py", "crop_script.py"), file.content)
                 for file in web_host.render(profile).files + render_tool(profile, TOOL).files
                 for prefix in (library, folder) if file.path.startswith(prefix) and file.path.endswith(".py"))


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None):
    """The generated ``script.py`` as a module, with its own modules and the real bridge. What the tool remembers goes to a
    folder of its own."""
    technical = profile.config.technical
    package = layout.web_host_package(technical)
    host = types.ModuleType(package + ".host")
    host.WebToolWindow, host.WebView2HostError = Window, type("WebView2HostError", (Exception,), {})
    stubs = {**revit_crops.modules(doc, alerts), package + ".host": host}
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-crops-") as directory:
        made[technical.namespace] = profile
        for path, content in python_files(technical.namespace):
            target = Path(directory, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        for name in list(sys.modules):
            if name.split(".")[0] == package or name.startswith((technical.namespace + "_crop", "crop_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, directory)
        try:
            script = importlib.import_module("crop_script")
            script.remembered.FOLDER = str(Path(directory, "remembered"))
            for module in (script, script.reader, script.writer, script.remembered, sys.modules[package + ".changes"]):
                module.log = lambda *args: None
            yield script
        finally:
            sys.path.remove(directory)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


def uidoc(doc, *selected):
    """The user's side of a project, with these elements selected."""
    return types.SimpleNamespace(Document=doc, Selection=types.SimpleNamespace(GetElementIds=lambda: [element.Id for element in selected]),
                                 RefreshActiveView=lambda: doc.events.append("repaint"))


def tower():
    """A project the size of a real one: 150 plans and elevations at five scales on thirty sheets, with some crops that can't change."""
    doc = revit_crops.Document("Harbor Tower")
    boxes = [revit_crops.ScopeBox(doc, name) for name in ("Podium", "Tower")]
    for level in range(1, 31):
        sheet = revit_crops.ViewSheet(doc, f"A-{200 + level}", f"Level {level:02}")
        for index, (kind, name) in enumerate((("FloorPlan", "Floor"), ("CeilingPlan", "Ceiling"), ("FloorPlan", "Finishes"), ("Elevation", "Elevation"), ("Detail", "Detail"))):
            view = revit_crops.View(doc, f"Level {level:02} - {name}", kind, box=(-10, -10, 190 / (index + 1), 120 / (index + 1)), scale=(96, 48, 64, 24, 4)[index],
                                    up=revit_crops.XYZ(0, 0, 1) if kind == "Elevation" else None, offsets=(1 / 12,) * 4)
            view.CropBoxActive = level % 9 != 0
            if index == 1 and level % 3 == 0:
                view.scope_box = boxes[level % 2].Id
            revit_crops.Viewport(doc, sheet, view)
        revit_crops.Level(doc, f"Level {level:02}", (level - 1) * 12.0)
    for index in range(40):
        revit_crops.Grid(doc, str(index + 1), (index * 13, -20), (index * 13, 140))
        revit_crops.Grid(doc, f"X{index + 1}", (-20, index * 9), (540, index * 9))
    doc.ActiveView = next(element for element in doc.all() if isinstance(element, revit_crops.ViewSheet))
    return doc


class PreviewHost:
    """The tool behind the browser preview. It opens on a small project's Level 1, which is on a sheet with Level 2 and a legend.
    ``?sheets`` has both sheets selected, ``?shaped`` opens on a crop that isn't a rectangle, ``?section`` on a section,
    ``?nothing`` on a view without a crop, ``?metric`` on a metric project, ``?tower`` on a sheet of a large project, and
    ``?refuses`` on two views of which Revit won't change one. Every third ``apply`` finds that somebody has changed a crop
    meanwhile."""

    def __init__(self, profile: Profile, query: str = ""):
        self.doc = tower() if query == "tower" else revit_crops.project(metric=query == "metric")
        self.views = {element.Name: element for element in self.doc.all() if isinstance(element, revit_crops.View)}
        opens = {"shaped": "Wing - Enlarged", "section": "Section 1", "nothing": "Site"}.get(query)
        if opens:
            self.doc.ActiveView = self.views[opens]
        selected = {"sheets": ("Floor plans", "Details"), "refuses": ("Level 1", "Section 1"), "metric": ("Floor plans",)}.get(query, ())
        if query == "refuses":
            self.views["Section 1"].refuses = "The view is locked."
        self.asked = 0
        self._loaded = loaded(profile, self.doc)
        script = self._loaded.__enter__()
        self.window = script.CropAdjustWindow(self.doc, uidoc(self.doc, *[self.views[name] for name in selected]))
        self.bridge = importlib.import_module(layout.web_host_package(profile.config.technical) + ".bridge").Bridge(self.window)

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def message(self, text: str) -> list[dict]:
        if json.loads(text).get("method") == "apply":
            self.asked += 1
            changing = self.window.plan.changing() if self.window.plan else []
            if self.asked % 3 == 0 and changing:
                view = self.views[changing[0]["name"]]
                left, bottom, right, top = view.box
                view.box = (left, bottom, right + 2, top)
        return [json.loads(self.bridge.dispatch_json(text))]

    def step(self) -> list[dict]:
        return []
