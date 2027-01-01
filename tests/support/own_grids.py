"""Show Own Grids & Levels Only: its real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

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
from formwork_engine.adapters.own_grids import for_firm
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_datums
from tests.support.inplace_to_loadable import Window

made: dict[str, Profile] = {}
kept: list[tempfile.TemporaryDirectory] = []


@functools.lru_cache(maxsize=None)
def python_folder(name: str) -> str:
    """The generated Python of this profile's web kit and of the tool, in one folder for the whole process: Python keeps what it has compiled there."""
    kept.append(tempfile.TemporaryDirectory(prefix="formwork-owngrids-python-"))
    profile = made[name]
    tool = for_firm(profile)
    library, folder = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/", tool.button_dir(profile) + "/"
    for file in web_host.render(profile).files + render_tool(profile, tool).files:
        for prefix in (library, folder):
            if file.path.startswith(prefix) and file.path.endswith(".py"):
                target = Path(kept[-1].name, file.path[len(prefix):].replace("script.py", "owngrids_script.py"))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(file.content)
    return kept[-1].name


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None):
    """The generated ``script.py`` as a module, with its own modules and the real bridge."""
    technical = profile.config.technical
    package, prefix = layout.web_host_package(technical), technical.namespace + "_owngrids"
    windows = []

    class Shown(Window):
        def show(self):
            windows.append(self)
    host = types.ModuleType(package + ".host")
    host.WebToolWindow, host.WebView2HostError = Shown, type("WebView2HostError", (Exception,), {})
    stubs = {**revit_datums.modules(doc, alerts if alerts is not None else []), package + ".host": host}
    before = dict(sys.modules)
    made[technical.namespace] = profile
    python = python_folder(technical.namespace)
    for name in list(sys.modules):
        if name.split(".")[0] in (package, "Autodesk", "pyrevit", "System", "clr") or name.startswith((prefix, "owngrids_script")):
            del sys.modules[name]
    sys.modules.update(stubs)
    sys.path.insert(0, python)
    try:
        script = importlib.import_module("owngrids_script")
        script.windows, script.logged = windows, []
        for module in (script, script.reader, script.writer, script.standards, sys.modules[package + ".changes"]):
            module.log = lambda text, *args: script.logged.append(text.format(*args))
        yield script
    finally:
        sys.path.remove(python)
        for name in set(sys.modules) - set(before):
            del sys.modules[name]
        sys.modules.update(before)


class PreviewHost:
    """The tool behind the browser preview: five grids and two levels of ours, one grid on another workset, one consultant's model with a workset of the same name and one without, and four view templates. ``?own`` has a workset of
    our own already, ``?there`` the view filter, which two view templates have, ``?alone`` no linked models, ``?held`` a view template that somebody has, ``?many`` eighty view templates, ``?none`` none at all, and ``?missing`` no
    workset with the name from the standards. Several go together: ``?own&there``."""

    def __init__(self, profile: Profile, query: str = ""):
        asked = set(query.split("&"))
        self.doc = doc = revit_datums.tower()
        self._loaded = loaded(profile, doc)
        self.script = script = self._loaded.__enter__()
        if "own" in asked:
            doc.worksets[3] = revit_datums.Workset(3, script.own_workset())
            for each in list(doc.elements.values()):
                if isinstance(each, (revit_datums.Grid, revit_datums.Level)):
                    each.workset = 3
        if "missing" in asked:
            doc.worksets[2].Name = "Grids"
        if "alone" in asked:
            doc.elements = {key: each for key, each in doc.elements.items() if not isinstance(each, revit_datums.RevitLinkInstance)}
        if "none" in asked:
            doc.elements = {key: each for key, each in doc.elements.items() if not getattr(each, "IsTemplate", False)}
        if "many" in asked:
            for number in range(80):
                revit_datums.Template(doc, "{} {:02}".format(("Finish Plan", "Ceiling Plan", "Interior Elevation", "Section", "Detail")[number % 5], number), ("FloorPlan", "CeilingPlan", "Elevation", "Section", "Detail")[number % 5],
                                      controls=number % 9 != 4)
        if "held" in asked:
            doc.held[doc.templates["Elevation"].Id] = "jdoe"
        if "there" in asked:
            doc.changing += 1
            rule = revit_datums.Filter.Create(doc, script.filter_name(True, True), [revit_datums.ElementId(revit_datums.GRIDS)], 2)
            for name in ("Finish Plan", "Ceiling Plan"):
                doc.templates[name].filters = {rule.Id: False}
            doc.changing -= 1
        self.window = script.OwnGridsWindow(doc)
        self.bridge = importlib.import_module(layout.web_host_package(profile.config.technical) + ".bridge").Bridge(self.window)

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def message(self, text: str) -> list[dict]:
        return [json.loads(self.bridge.dispatch_json(text))]

    def step(self) -> list[dict]:
        return []
