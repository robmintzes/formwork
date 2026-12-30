"""3D by Selection's real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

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
from formwork_engine.adapters.selection_3d import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_3d, revit_selection
from tests.support.inplace_to_loadable import Guide, Window

made: dict[str, Profile] = {}
kept: list[tempfile.TemporaryDirectory] = []


@functools.lru_cache(maxsize=None)
def python_folder(name: str) -> str:
    """The generated Python of this profile's web kit and of the tool, in one folder for the whole process: Python keeps what it has compiled there."""
    kept.append(tempfile.TemporaryDirectory(prefix="formwork-selection-python-"))
    profile = made[name]
    library, folder = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/", TOOL.button_dir(profile) + "/"
    for file in web_host.render(profile).files + render_tool(profile, TOOL).files:
        for prefix in (library, folder):
            if file.path.startswith(prefix) and file.path.endswith(".py"):
                target = Path(kept[-1].name, file.path[len(prefix):].replace("script.py", "selection_script.py"))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(file.content)
    return kept[-1].name


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None, page=None):
    """The generated ``script.py`` as a module, with its own modules and the real bridge. ``page(window)`` is what the user does in the window. ``script.windows`` are those that were shown, and ``script.steps`` what
    the guide said."""
    technical = profile.config.technical
    package, ui, prefix = layout.web_host_package(technical), layout.ui_kit_package(technical), technical.namespace + "_select3d"
    windows, steps = [], []

    class Shown(Window):
        def show(self):
            windows.append(self)
            if page is not None:
                page(self)

    class Kept(Guide):
        def __init__(self, title, steps=1, uidoc=None):
            Guide.__init__(self, title, steps)

        def step(self, index, text, hint=None, **options):
            steps.append((text, hint))
    host, guide = types.ModuleType(package + ".host"), types.ModuleType(ui + ".selection_guide")
    host.WebToolWindow, host.WebView2HostError, guide.SelectionGuide = Shown, type("WebView2HostError", (Exception,), {}), Kept
    stubs = {**revit_selection.modules(doc, alerts), package + ".host": host, ui: types.ModuleType(ui), ui + ".selection_guide": guide}
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-selection-") as directory:
        made[technical.namespace] = profile
        python = python_folder(technical.namespace)
        for name in list(sys.modules):
            if name.split(".")[0] == package or name.startswith((prefix, "selection_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, python)
        try:
            script = importlib.import_module("selection_script")
            script.windows, script.steps, script.logged = windows, steps, []
            script.remembered.FOLDER = str(Path(directory, "remembered"))
            for module in (script, script.reader, script.writer, script.remembered, sys.modules[package + ".changes"]):
                module.log = lambda text, *args: script.logged.append(text.format(*args))
            yield script
        finally:
            sys.path.remove(python)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


class PreviewHost:
    """The tool behind the browser preview. It opens on a chair and a desk, and what is added after that is a wall in a link, and then a rug that has no height with a thing that has no shape. ``?room`` opens on a room,
    ``?single`` in a project whose 3D views are all in one place, ``?alone`` in one without links, ``?first`` in one without 3D views, ``?long`` has long names. Every second time that something is to be added, the user backs out. Revit doesn't
    take the name "refuse"."""

    def __init__(self, profile: Profile, query: str = ""):
        self.doc = doc = revit_selection.project()
        picked = [doc.lobby] if query == "room" else [doc.chair, doc.desk]
        if query == "alone":
            doc.link.source = None
        if query == "single":
            doc.sorted_by = []
            for view in doc.views():
                view.type_id = doc.types[0].Id
        if query == "first":
            for view in doc.views():
                del doc.elements[view.Id.Value]
        if query == "long":
            doc.source.Title = "Harbor Library - Base Building and Existing Conditions_R24_detached"
            picked, doc.chair._name = [doc.chair], "Lounge Chair, Upholstered, With Arms and Swivel Base - 34 x 32 x 30"
            for view in doc.views():
                view.texts = {key: "03-Coordination and Clash Detection for Consultants" for key in view.texts}
        doc.refuses = {"refuse": "The name can't be used."}
        doc.uidoc.Selection.selected = [revit_selection.Reference(each) for each in picked]
        doc.uidoc.Selection.picks = [[revit_selection.Reference(doc.link, doc.source.wall)], revit_selection.Canceled(), [revit_selection.Reference(doc.rug), revit_selection.Reference(doc.ghost)],
                                     revit_selection.Canceled()] * 20
        self._loaded = loaded(profile, doc)
        self.script = script = self._loaded.__enter__()
        picked = script.reader.Picked(doc)
        picked.add(script.selected(doc.uidoc))
        self.window = script.SelectionWindow(doc.uidoc, picked)
        self.bridge = importlib.import_module(layout.web_host_package(profile.config.technical) + ".bridge").Bridge(self.window)

    def step(self) -> list[dict]:
        return []           # nothing happens by itself while the window is open

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def message(self, text: str) -> list[dict]:
        return [json.loads(self.bridge.dispatch_json(text))]


def views(doc):
    return [each for each in doc.all() if type(each) is revit_3d.View3D and not each.IsTemplate]
