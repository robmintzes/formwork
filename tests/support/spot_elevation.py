"""Custom Spot Elevation's real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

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
from formwork_engine.adapters.spot_elevation import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_spots
from tests.support.inplace_to_loadable import Guide, Window

made: dict[str, Profile] = {}
kept: list[tempfile.TemporaryDirectory] = []


@functools.lru_cache(maxsize=None)
def python_folder(name: str) -> str:
    """The generated Python of this profile's web kit and of the tool, in one folder for the whole process: Python keeps what it has compiled there."""
    kept.append(tempfile.TemporaryDirectory(prefix="formwork-spot-python-"))
    profile = made[name]
    library, folder = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/", TOOL.button_dir(profile) + "/"
    for file in web_host.render(profile).files + render_tool(profile, TOOL).files:
        for prefix in (library, folder):
            if file.path.startswith(prefix) and file.path.endswith((".py", ".json")):
                target = Path(kept[-1].name, file.path[len(prefix):].replace("script.py", "spot_script.py"))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(file.content)
    return kept[-1].name


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None, page=None):
    """The generated ``script.py`` as a module, with its own modules and the real bridge. ``page(window)`` is what the user does in the window."""
    technical = profile.config.technical
    package, ui, prefix = layout.web_host_package(technical), layout.ui_kit_package(technical), technical.namespace + "_spot"
    windows = []

    class Shown(Window):
        def show(self):
            windows.append(self)
            if page is not None:
                page(self)
    host, guide = types.ModuleType(package + ".host"), types.ModuleType(ui + ".selection_guide")
    host.WebToolWindow, host.WebView2HostError, guide.SelectionGuide = Shown, type("WebView2HostError", (Exception,), {}), Guide
    stubs = {**revit_spots.modules(doc, alerts), package + ".host": host, ui: types.ModuleType(ui), ui + ".selection_guide": guide}
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-spot-") as directory:
        made[technical.namespace] = profile
        python = python_folder(technical.namespace)
        for name in list(sys.modules):
            if name.split(".")[0] == package or name.startswith((prefix, "spot_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, python)
        try:
            script = importlib.import_module("spot_script")
            script.windows, script.logged = windows, []
            script.remembered.FOLDER = str(Path(directory, "remembered"))
            for module in (script, script.reader, script.symbols, script.writer, script.remembered, sys.modules[package + ".changes"]):
                module.log = lambda text, *args: script.logged.append(text.format(*args))
            yield script
        finally:
            sys.path.remove(python)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


def vocabulary_of(script):
    return script.words.vocabulary_in(Path(script.HERE, "labels.json").read_text(encoding="utf-8"))


class PreviewHost:
    """The tool behind the browser preview. It opens on a counter, for which COUNTER and CABINET are suggested. ``?ceiling`` opens on a ceiling, ``?unknown`` on something that no label is suggested for, ``?plain`` in a project whose only type has
    no symbol, ``?long`` with a symbol that has two hundred labels, ``?locked`` with a symbol that can't get a new label, and ``?unread`` with a symbol that Revit doesn't open."""

    def __init__(self, profile: Profile, query: str = ""):
        self.doc = doc = revit_spots.project()
        clicked, head = revit_spots.click(doc.counter, "counter:SURFACE", 5, 3), revit_spots.XYZ(9, 0, 6)
        if query == "ceiling":
            clicked = revit_spots.click(doc.ceiling, "ceiling:SURFACE", 5, 9)
        if query == "unknown":
            doc.counter.kind.FamilyName, doc.counter.kind._name = "Thing", "One"
        if query == "plain":
            for kind in doc.kinds[:3]:
                del doc.elements[kind.Id.Value]
            doc.usual = doc.kinds[3]
        if query == "long":
            doc.symbol.symbols += [revit_spots.Symbol(doc, doc.symbol, f"T.O. LABEL NUMBER {number}").Id for number in range(1, 201)]
            doc.symbol.texts.update((f"T.O. LABEL NUMBER {number}",) * 2 for number in range(1, 201))
            doc.counter.kind.FamilyName = "Reception Desk With Counter, Transaction Shelf and Undercounter Storage - Left Hand"
        doc.symbol.has_switches = query != "locked"
        doc.symbol.IsEditable = query != "unread"
        self._loaded = loaded(profile, doc)
        self.script = script = self._loaded.__enter__()
        self.window = script.SpotWindow(doc, doc.view, vocabulary_of(script), clicked, head)
        self.bridge = importlib.import_module(layout.web_host_package(profile.config.technical) + ".bridge").Bridge(self.window)

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def message(self, text: str) -> list[dict]:
        return [json.loads(self.bridge.dispatch_json(text))]

    def step(self) -> list[dict]:
        """Nothing is on its way by itself; the browser preview asks."""
        return []
