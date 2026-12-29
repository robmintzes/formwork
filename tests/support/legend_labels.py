"""Legend Labels' real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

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
from formwork_engine.adapters.legend_labels import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_labels
from tests.support.inplace_to_loadable import Window

made: dict[str, Profile] = {}


@functools.lru_cache(maxsize=None)
def python_files(name: str) -> tuple[tuple[str, bytes], ...]:
    """The generated Python of this profile's web kit and of the tool, by where it goes on the path."""
    profile = made[name]
    library = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(profile) + "/"
    return tuple((file.path[len(prefix):].replace("script.py", "labels_script.py"), file.content)
                 for file in web_host.render(profile).files + render_tool(profile, TOOL).files
                 for prefix in (library, folder) if file.path.startswith(prefix) and file.path.endswith(".py"))


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None):
    """The generated ``script.py`` as a module, with its own modules and the real bridge. ``uidoc`` is on it."""
    technical = profile.config.technical
    package = layout.web_host_package(technical)
    host = types.ModuleType(package + ".host")
    host.WebToolWindow, host.WebView2HostError = Window, type("WebView2HostError", (Exception,), {})
    stubs = {**revit_labels.modules(doc, alerts), package + ".host": host}
    stubs["pyrevit.revit"].uidoc = types.SimpleNamespace(Document=doc, RefreshActiveView=lambda: setattr(doc, "painted", doc.painted + 1))
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-labels-") as directory:
        made[technical.namespace] = profile
        for path, content in python_files(technical.namespace):
            target = Path(directory, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        for name in list(sys.modules):
            if name.split(".")[0] == package or name.startswith((technical.namespace + "_labels", "labels_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, directory)
        try:
            script = importlib.import_module("labels_script")
            script.uidoc = script.revit.uidoc
            yield script
        finally:
            sys.path.remove(directory)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


class PreviewHost:
    """The tool behind the browser preview. It opens on a legend that has no labels yet. ``?again`` has labels of an earlier run, and
    since then a value has changed, a label was moved by hand and another one edited, and a component is gone; ``?copied`` is a
    duplicate of a labeled legend; ``?held`` has a label in a group; ``?many`` has sixty components with thirty more parameters;
    ``?blank`` has only values that are empty; ``?refuses`` is a Revit that won't change two of the labels. Every third ``apply``
    finds that somebody has changed a type meanwhile."""

    def __init__(self, profile: Profile, query: str = ""):
        self.doc = doc = revit_labels.project()
        self.asked = 0
        if query == "many":
            for number in range(55):
                kind = revit_labels.FamilyType(doc, "Casework", f"CW-{number + 1}", [("Type Mark", f"CW-{number + 1}"), ("Width", (f"{number % 4 + 1}'-0\"",))]
                                               + [(f"Finish {each + 1}", f"PT-{number + each}" if (number + each) % 3 else "") for each in range(30)])
                left, bottom = 40 + number % 11 * 8, 20 - number // 11 * 12
                revit_labels.LegendComponent(doc, doc.legend, kind, (left, bottom, left + number % 4 + 1, bottom + 3))
        if query == "blank":
            for kind in [each for each in doc.all() if isinstance(each, revit_labels.FamilyType)]:
                kind.says = [(name, "") for name, _ in kind.says]
        self._loaded = loaded(profile, doc)
        script = self._loaded.__enter__()
        self.window = script.LegendLabelsWindow(doc, script.uidoc, doc.legend)
        if query in ("again", "copied", "held", "refuses"):
            state = dict(self.window.init_data()["state"], names=["Type Mark", "Fire Rating", "Description"])
            assert self.window.apply(self.window.preview(state)["revision"])["done"]["status"] == "success"
            notes = {note.lines()[0]: note for note in doc.all() if isinstance(note, revit_labels.TextNote) and note is not doc.note}
            view = doc.legend
            if query == "again":
                doc.parts[3].kind.say("Fire Rating", "60 min")
                notes["D3"].drag(1.5, -0.5)
                notes["D2"]._text += "\rSee A-601"
                doc.elements.pop(doc.parts[2].Id.Value)
            elif query == "copied":
                view = doc.ActiveView = revit_labels.duplicate(doc.legend, "Door types - Phase 2")
            else:
                doc.parts[3].kind.say("Fire Rating", "60 min")
                doc.parts[0].kind.say("Fire Rating", "120 min")
                if query == "held":
                    notes["D3"].GroupId = revit_labels.ElementId(7)
                else:
                    doc.stuck.update([notes["D2"].Id.Value, notes["D3"].Id.Value])
            self.window = script.LegendLabelsWindow(doc, script.uidoc, view)
        self.bridge = importlib.import_module(layout.web_host_package(profile.config.technical) + ".bridge").Bridge(self.window)

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def message(self, text: str) -> list[dict]:
        if json.loads(text).get("method") == "apply":
            self.asked += 1
            if self.asked % 3 == 0:
                self.doc.parts[1].kind.say("Type Mark", f"D1-{self.asked}")
                self.window.snapshot = None
        return [json.loads(self.bridge.dispatch_json(text))]

    def step(self) -> list[dict]:
        return []
