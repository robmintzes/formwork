"""The level tools' real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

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
from formwork_engine.adapters.level_tools import LEVEL_PAIR
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_levels
from tests.support.inplace_to_loadable import Guide, Window

made: dict[str, Profile] = {}
kept: list[tempfile.TemporaryDirectory] = []


@functools.lru_cache(maxsize=None)
def python_folder(name: str) -> str:
    """The generated Python of this profile's web kit and of the tools, in one folder for the whole process: Python keeps what it has compiled there."""
    kept.append(tempfile.TemporaryDirectory(prefix="formwork-levels-python-"))
    profile = made[name]
    library, folder = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/", LEVEL_PAIR.button_dir(profile) + "/"
    for file in web_host.render(profile).files + render_tool(profile, LEVEL_PAIR).files:
        for prefix in (library, folder):
            if file.path.startswith(prefix) and file.path.endswith(".py"):
                target = Path(kept[-1].name, file.path[len(prefix):].replace("script.py", "levels_script.py"))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(file.content)
    return kept[-1].name


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None, page=None):
    """The generated window module, with its own modules and the real bridge. ``page(window)`` is what the user does in the window."""
    technical = profile.config.technical
    package, ui, prefix = layout.web_host_package(technical), layout.ui_kit_package(technical), technical.namespace + "_levels"
    windows = []

    class Shown(Window):
        def show(self):
            windows.append(self)
            if page is not None:
                page(self)

        @contextlib.contextmanager
        def step_aside(self):
            self.is_aside = True
            try:
                yield
            finally:
                self.is_aside = False

        def close_window(self):
            self.closed = True
            return {"closed": True}
    host, guide = types.ModuleType(package + ".host"), types.ModuleType(ui + ".selection_guide")
    host.WebToolWindow, host.WebView2HostError, guide.SelectionGuide = Shown, type("WebView2HostError", (Exception,), {}), Guide
    stubs = {**revit_levels.modules(doc, alerts if alerts is not None else []), package + ".host": host, ui: types.ModuleType(ui), ui + ".selection_guide": guide}
    before = dict(sys.modules)
    made[technical.namespace] = profile
    python = python_folder(technical.namespace)
    for name in list(sys.modules):
        if name.split(".")[0] in (package, "Autodesk", "pyrevit", "System", "clr") or name.startswith((prefix, "levels_script")):
            del sys.modules[name]
    sys.modules.update(stubs)
    sys.path.insert(0, python)
    try:
        window = importlib.import_module(prefix + "_window")
        window.windows, window.logged, window.uidoc = windows, [], stubs["pyrevit.revit"].uidoc
        for module in (window, window.reader, window.writer, window.standards, sys.modules[package + ".changes"]):
            module.log = lambda text, *args: window.logged.append(text.format(*args))
        yield window
    finally:
        sys.path.remove(python)
        for name in set(sys.modules) - set(before):
            del sys.modules[name]
        sys.modules.update(before)


class PreviewHost:
    """The tools behind the browser preview. It opens Add Finish Levels on four slab levels, of which one is paired already and one is in a linked model. ``?slab`` opens Add Slab Levels, ``?pair`` Level Pair. ``?none`` is a project without a
    global parameter for the distance, ``?others`` one that has two others, ``?own`` one with names of its own, ``?held`` one in which somebody has a level, ``?skip`` has levels that nothing can be done for, ``?many`` sixty floors, and
    ``?trouble`` one in which Revit refuses a floor. Several go together: ``?pair&none``."""

    def __init__(self, profile: Profile, query: str = ""):
        asked = set(query.split("&"))
        self.doc = doc = revit_levels.tower(workshared="held" in asked)
        names = ["Level 1", "Level 2", "Level 3 TOS"]
        if "many" in asked:
            for number in range(4, 60):
                revit_levels.Level(doc, f"Level {number}", 26.0 + 12 * (number - 3) + 40, doc.heads["Circle Head"])
                names.append(f"Level {number}")
        if asked & {"none", "others"}:
            del doc.elements[doc.offset.Id]
        if "others" in asked:
            revit_levels.GlobalParameter(doc, "Topping", "Length", 0.25)
            revit_levels.GlobalParameter(doc, "Raised Floor", "Length", 0.5)
        if "skip" in asked:
            names = ["Level 2", "Level 3 FFL", "Penthouse"]
            revit_levels.Level(doc, "Terrace", 60.0 + 1 / 3, doc.heads["Circle Head"])
            revit_levels.Level(doc, "TOS", -10.0, doc.heads["TOS Head"])
            names.append("TOS")
        if "held" in asked:
            doc.held[doc.level("Level 2").Id] = "jdoe"
        self._loaded = loaded(profile, doc)
        self.module = module = self._loaded.__enter__()
        if "own" in asked:
            module.standards.write(doc, dict(module.standards.FIRM, finish_name="{floor} FIN", slab_name="{floor} SSL"), [])
        if "trouble" in asked:
            doc.refuses_name = "Level 2 FFL"
        mode = module.PAIR if "pair" in asked else module.SLAB if "slab" in asked else module.FINISH
        if mode == module.SLAB:
            names = ["Level 3 FFL", "Penthouse"]
        references = [revit_levels.reference(doc.level(name)) for name in (names[1:2] if mode == module.PAIR else names)]
        if mode == module.FINISH and not asked & {"many", "skip"}:
            references.append(revit_levels.reference(doc.arch, doc.arch.source.level("LEVEL 10")))
        module.uidoc.Selection.answers = [revit_levels.XYZ(3, 5, 37.25)] * 9
        self.window = module.LevelsWindow(module.uidoc, mode, module.reader.picked_of(doc, references))
        self.bridge = importlib.import_module(layout.web_host_package(profile.config.technical) + ".bridge").Bridge(self.window)

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def message(self, text: str) -> list[dict]:
        return [json.loads(self.bridge.dispatch_json(text))]

    def step(self) -> list[dict]:
        return []
