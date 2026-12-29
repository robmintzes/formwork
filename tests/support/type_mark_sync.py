"""Type Mark Sync's real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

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
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.adapters.type_mark_sync import TOOL
from formwork_engine.profile import Profile
from tests.support import revit_marks
from tests.support.inplace_to_loadable import Guide, Window

made: dict[str, Profile] = {}


@functools.lru_cache(maxsize=None)
def python_files(name: str) -> tuple[tuple[str, bytes], ...]:
    """The generated Python of this profile's web kit and of the tool, by where it goes on the path."""
    profile = made[name]
    library = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(profile) + "/"
    return tuple((file.path[len(prefix):].replace("script.py", "typemark_script.py"), file.content)
                 for file in web_host.render(profile).files + render_tool(profile, TOOL).files
                 for prefix in (library, folder) if file.path.startswith(prefix) and file.path.endswith(".py"))


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None, more: dict | None = None):
    """The generated ``script.py`` as a module, with its own modules and the real bridge. What the tool remembers goes to a folder
    of its own."""
    technical = profile.config.technical
    package, ui_package = layout.web_host_package(technical), layout.ui_kit_package(technical)
    host, guide, ui = (types.ModuleType(name) for name in (package + ".host", ui_package + ".selection_guide", ui_package))
    host.WebToolWindow, host.WebView2HostError = Window, type("WebView2HostError", (Exception,), {})
    guide.SelectionGuide, ui.__path__ = Guide, []
    stubs = {**revit_marks.modules(doc, alerts), package + ".host": host, ui_package: ui, ui_package + ".selection_guide": guide, **(more or {})}
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-typemark-") as directory:
        made[technical.namespace] = profile
        for path, content in python_files(technical.namespace):
            target = Path(directory, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        for name in list(sys.modules):
            if name.split(".")[0] in (package, ui_package) or name.startswith((technical.namespace + "_typemark", "typemark_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, directory)
        try:
            script = importlib.import_module("typemark_script")
            for module in (script, script.reader, script.writer, sys.modules[package + ".changes"]):
                module.log = lambda *args: None
            script.remembered.FOLDER = str(Path(directory, "remembered"))
            yield script
        finally:
            sys.path.remove(directory)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


def ui(doc, selected=()):
    """The UIDocument."""
    return types.SimpleNamespace(Document=doc, Selection=revit_marks.Selection(selected))


def tower():
    """A project with four hundred floor types."""
    doc = revit_marks.project()
    for number in range(1, 393):
        oak = revit_marks.Material(doc, f"Finish {number}", f"FN-{number:03}", (number % 255, 140, 200 - number % 200))
        kind = revit_marks.FloorType(doc, f"FN-{number - number % 7 // 6:03} Floor {number}", [("Finish1", 0.75, oak)], "" if number % 3 else f"FN-{number:03}")
        doc.ActiveView.shows.append(revit_marks.Placed(doc, kind))
    return doc


class PreviewHost:
    """The tool behind the browser preview. It opens on a small project from a plan. ``?selected`` opens with a floor and a Generic Model
    selected, ``?sheet`` from a sheet, ``?shared`` is a workshared project in which somebody has one of the types, ``?tower`` has four
    hundred types, ``?none`` none at all, ``?refuses`` is a Revit that takes no new mark, and ``?central`` one whose central model does
    not answer. Every third ``apply`` finds that somebody has renamed a type or changed a material's mark meanwhile. Every other export
    is canceled."""

    def __init__(self, profile: Profile, query: str = ""):
        self.doc = doc = tower() if query == "tower" else revit_marks.project(workshared=query in ("shared", "central"))
        if query == "none":
            for each in [each for each in doc.all() if isinstance(each, (revit_marks.Kind, revit_marks.Placed))]:
                doc.elements.pop(each.Id.Value)
            doc.ActiveView.shows = []
        if query == "sheet":
            doc.ActiveView = doc.sheet
        if query == "shared":
            doc.others[revit_marks.named(doc, "CPT-03 Carpet tile").Id.Value] = "ana.reyes"
        if query == "refuses":
            doc.refuses_marks = "The parameter is locked by another add-in."
        if query == "central":
            doc.central = RuntimeError("The central model could not be reached.")
        self.asked = self.saved = 0
        self._loaded = loaded(profile, doc)
        script = self._loaded.__enter__()
        script.forms.save_file = self._save
        self.window = script.TypeMarkSyncWindow(doc, ui(doc, [doc.first[2], doc.first[-1]] if query == "selected" else ()))
        self.bridge = importlib.import_module(layout.web_host_package(profile.config.technical) + ".bridge").Bridge(self.window)

    def _save(self, **asked):
        self.saved += 1
        return str(Path(tempfile.gettempdir(), "formwork-preview.xlsx")) if self.saved % 2 else None

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def message(self, text: str) -> list[dict]:
        if json.loads(text).get("method") == "apply":
            self.asked += 1
            if self.asked % 3 == 0 and self.window.plan and self.window.plan.changes:
                kind = self.doc.elements[next(iter(self.window.plan.changes.values()))["type_id"]]
                kind._name += " (old)"
        return [json.loads(self.bridge.dispatch_json(text))]

    def step(self) -> list[dict]:
        return []
