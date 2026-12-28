"""Grid Bubbles' real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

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
from formwork_engine.adapters.grid_bubbles import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_curves, revit_grids
from tests.support.inplace_to_loadable import Window

made: dict[str, Profile] = {}


@functools.lru_cache(maxsize=None)
def python_files(name: str) -> tuple[tuple[str, bytes], ...]:
    """The generated Python of this profile's web kit and of the tool, by where it goes on the path."""
    profile = made[name]
    library = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(profile) + "/"
    return tuple((file.path[len(prefix):].replace("script.py", "bubbles_script.py"), file.content)
                 for file in web_host.render(profile).files + render_tool(profile, TOOL).files
                 for prefix in (library, folder) if file.path.startswith(prefix) and file.path.endswith(".py"))


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None):
    """The generated ``script.py`` as a module, with its own modules and the real bridge."""
    technical = profile.config.technical
    package = layout.web_host_package(technical)
    host = types.ModuleType(package + ".host")
    host.WebToolWindow, host.WebView2HostError = Window, type("WebView2HostError", (Exception,), {})
    stubs = {**revit_grids.modules(doc, alerts), package + ".host": host}
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-bubbles-") as directory:
        made[technical.namespace] = profile
        for path, content in python_files(technical.namespace):
            target = Path(directory, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        for name in list(sys.modules):
            if name.split(".")[0] == package or name.startswith((technical.namespace + "_bubbles", "bubbles_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, directory)
        try:
            script = importlib.import_module("bubbles_script")
            for module in (script, script.reader, script.writer, sys.modules[package + ".changes"]):
                module.log = lambda *args: None
            yield script
        finally:
            sys.path.remove(directory)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


def tower():
    """A project the size of a real one: sixty grids, one wing of eight, in thirty plans."""
    doc = revit_curves.Document("Harbor Tower")
    views = [revit_grids.View(doc, f"Level {level:02}", scale=96, crop=(-20, -20, 420, 260)) for level in range(1, 31)]
    for index in range(30):
        revit_grids.Grid(doc, str(index + 1), (index * 13, -10, index * 13, 250 - index % 3), bubbles=(False, True))
    for index in range(22):
        revit_grids.Grid(doc, chr(65 + index), (-10 + index % 2, index * 11, 400, index * 11), bubbles=(True, False))
    cos, sin = math.cos(math.radians(62)), math.sin(math.radians(62))
    for index in range(8):
        x = 410 + index * 14
        revit_grids.Grid(doc, f"X{index + 1}", (x, 0, x + (90 + index % 2) * cos, (90 + index % 2) * sin), bubbles=(False, True))
    doc.ActiveView = views[0]
    return doc


class PreviewHost:
    """The tool behind the browser preview. It opens on a small project's Level 1, which is on a sheet with Level 2.
    ``?turned`` opens on a plan that is turned by 30 degrees, ``?section`` on a section, ``?sheet`` on the sheet itself,
    ``?tower`` on a large project, and ``?refuses`` on one in which Revit won't move some grids or change some bubbles.
    Every third ``apply`` finds that somebody has moved a grid meanwhile."""

    def __init__(self, profile: Profile, query: str = ""):
        self.doc = tower() if query == "tower" else revit_grids.project()
        views = {element.Name: element for element in self.doc.all() if isinstance(element, revit_grids.View)}
        opens = {"turned": "Wing - Enlarged", "section": "Section 1", "sheet": "Floor plans"}.get(query)
        if opens:
            self.doc.ActiveView = views[opens]
        self.grids = [element for element in self.doc.all() if isinstance(element, revit_grids.Grid)]
        if query == "refuses":
            everywhere = tuple(view.Id.Value for view in views.values())
            self.grids[2].refuses = self.grids[7].refuses = self.grids[0].refuses_bubbles = everywhere
        self.asked = 0
        self._loaded = loaded(profile, self.doc)
        script = self._loaded.__enter__()
        self.window = script.GridBubblesWindow(self.doc)
        self.bridge = importlib.import_module(layout.web_host_package(profile.config.technical) + ".bridge").Bridge(self.window)

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def message(self, text: str) -> list[dict]:
        if json.loads(text).get("method") == "apply":
            self.asked += 1
            if self.asked % 3 == 0:
                grid, view = self.grids[1], self.doc.ActiveView
                grid.set_line(view, 20, -8, 20, 30 + self.asked)
        return [json.loads(self.bridge.dispatch_json(text))]

    def step(self) -> list[dict]:
        return []
