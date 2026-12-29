"""Replace Element's real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

from __future__ import annotations

import contextlib
import functools
import importlib
import json
from pathlib import Path
import sys
import tempfile
import time
import types

from formwork_engine.adapters import layout, web_host
from formwork_engine.adapters.replace_element import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_replace
from tests.support.inplace_to_loadable import Guide, Window

made: dict[str, Profile] = {}
# A gray square, where Revit would draw the family.
PICTURE = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAoAAAAKCAAAAACoWZBhAAAAEElEQVR4nGNoQAIMI5cHAPlvMgFrGqyIAAAAAElFTkSuQmCC")


@functools.lru_cache(maxsize=None)
def python_files(name: str) -> tuple[tuple[str, bytes], ...]:
    """The generated Python of this profile's web kit and of the tool, by where it goes on the path."""
    profile = made[name]
    library = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(profile) + "/"
    return tuple((file.path[len(prefix):].replace("script.py", "replace_script.py"), file.content)
                 for file in web_host.render(profile).files + render_tool(profile, TOOL).files
                 for prefix in (library, folder) if file.path.startswith(prefix) and file.path.endswith(".py"))


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None, selected=(), picks=None):
    """The generated ``script.py`` as a module, with its own modules and the real bridge. ``selected`` are the elements that are selected when it starts, and ``picks`` those that the
    user picks, or None for Escape. ``script.selection`` is what is selected in the end, and ``script.logged`` what it has logged."""
    technical = profile.config.technical
    package, kit = layout.web_host_package(technical), layout.ui_kit_package(technical)
    host, ui, guide = types.ModuleType(package + ".host"), types.ModuleType(kit), types.ModuleType(kit + ".selection_guide")
    host.WebToolWindow, host.WebView2HostError, guide.SelectionGuide = Window, type("WebView2HostError", (Exception,), {}), Guide
    stubs = {**revit_replace.modules(doc, alerts), package + ".host": host, kit: ui, kit + ".selection_guide": guide}
    cancel = stubs["Autodesk.Revit.Exceptions"].OperationCanceledException
    picked = {"ids": [element.Id for element in selected]}

    def pick(kind, allowed, prompt):
        if picks is None:
            raise cancel()
        return [types.SimpleNamespace(ElementId=element.Id) for element in picks if allowed.AllowElement(element)]
    selection = types.SimpleNamespace(GetElementIds=lambda: picked["ids"], SetElementIds=lambda ids: picked.update(ids=list(ids)), PickObjects=pick)
    stubs["pyrevit.revit"].uidoc = types.SimpleNamespace(Document=doc, Selection=selection, RefreshActiveView=lambda: None)
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-replace-") as directory:
        made[technical.namespace] = profile
        for path, content in python_files(technical.namespace):
            target = Path(directory, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        for name in list(sys.modules):
            if name.split(".")[0] in (package, kit) or name.startswith((technical.namespace + "_replace", "replace_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, directory)
        try:
            script = importlib.import_module("replace_script")
            script.logged, script.uidoc = [], script.revit.uidoc
            script.selection = lambda: [doc.GetElement(key) for key in picked["ids"]]
            for module in (script, script.writer, sys.modules[package + ".changes"]):
                module.log = lambda text, *args: script.logged.append(text.format(*args))
            yield script
        finally:
            sys.path.remove(directory)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


def furnish(doc) -> list:
    """Many more types to choose from, and sixty more elements of twelve of them."""
    names = ("Accent Table", "Armoire", "Banquette", "Bar Stool", "Bench", "Bookcase", "Bunk Bed", "Chaise", "Credenza", "Daybed", "Dining Table", "Dresser", "Lounge Chair", "Nightstand",
             "Ottoman", "Side Table", "Sofa", "Sofa Table with a drop leaf and drawers on both sides", "Stacking Chair", "Vanity")
    kinds = []
    for place, category in enumerate(("Furniture", "Casework", "Specialty Equipment", "Plumbing Fixtures", "Generic Models")):
        for name in names[place:]:
            family = revit_replace.Family(doc, f"{name} {category.split()[0]}", doc.kind_of(category), asks=[revit_replace.Asked("Finish")] if place % 2 == 0 else [])
            kinds += [revit_replace.FamilySymbol(doc, family, f"Type {number + 1}", f"{category[:3].upper()}-{place * 30 + number + 10}" if number else "") for number in range(4)]
    picked = [revit_replace.FamilyInstance(doc, kinds[number % 12 * 5], (number * 5, 40, 0), doc.levels[0], number / 10, Mark=str(100 + number), Finish="Oak") for number in range(60)]
    for number, element in enumerate(picked):
        if number % 4 == 0:
            revit_replace.IndependentTag(doc, doc.tag_kinds["Mark" if number % 8 else "Type Mark, any"], doc.views[0].Id, [element], revit_replace.XYZ(number * 5, 45, 0))
        if number % 9 == 0:
            revit_replace.Dimension(doc, [element])
        element.is_pinned = number % 13 == 0
        element.GroupId = revit_replace.ElementId(9) if number % 17 == 1 else revit_replace.NONE
    return picked


class PreviewHost:
    """The tool behind the browser preview. It opens on three chairs of one type, of which one is pinned, one mirrored and dimensioned, and two have tags, and on a door in a wall.
    ``?one`` has one chair, and ``?hangs`` one that hangs head down, with pipes, a dimension and other families on it; ``?many`` sixty elements of twelve types, some in a group, with four hundred types to choose from; ``?left`` elements that can't be replaced; ``?refuses``
    a Revit that refuses every other one; ``?fails`` one that refuses all; ``?loses`` one that doesn't keep the Mark. A type that is chosen for the first time takes a moment to be
    tried out. Every fourth ``apply`` finds that somebody has dimensioned one meanwhile."""

    def __init__(self, profile: Profile, query: str = ""):
        self.doc = doc = revit_replace.project()
        self.asked, self.tried = 0, set()
        picked = doc.chairs[:1] if query in ("one", "hangs") else furnish(doc) if query == "many" else doc.chairs + [doc.door]
        if query == "left":
            doc.chairs[0].GroupId, doc.chairs[1].AssemblyInstanceId = revit_replace.ElementId(9), revit_replace.ElementId(9)
        if query == "hangs":
            chair, connector = doc.chairs[0], types.SimpleNamespace(IsConnected=True, MEPSystem=None)
            chair.over, chair.MEPModel = True, types.SimpleNamespace(ConnectorManager=types.SimpleNamespace(Connectors=[connector]))
            chair.parts = [revit_replace.FamilyInstance(doc, doc.kinds["Oak"], (10, 10, 14), doc.levels[1]) for _ in range(2)]
            revit_replace.Dimension(doc, [chair, doc.table, doc.door.Host])
        if query == "loses":
            doc.refuses_values = ("Mark",)
        self._loaded = loaded(profile, doc)
        self.script = script = self._loaded.__enter__()
        script.ReplaceElementWindow.thumbnail = script.expose(lambda window, type="": "" if doc.GetElement(type).Id.Value % 3 == 0 else PICTURE)
        if query in ("refuses", "fails"):
            real = script.writer._delete

            def delete(document, key, listed, kept):
                if query == "fails" or key.Value % 2:
                    raise script.writer.Refused("The element can't be deleted.")
                real(document, key, listed, kept)
            script.writer._delete = delete
        self.window = script.ReplaceElementWindow(script.uidoc, picked)
        self.bridge = importlib.import_module(layout.web_host_package(profile.config.technical) + ".bridge").Bridge(self.window)

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def message(self, text: str) -> list[dict]:
        asked = json.loads(text)
        if asked.get("method") == "preview":
            kind = ((asked.get("kwargs") or {}).get("state") or {}).get("type")
            if kind and kind not in self.tried:
                self.tried.add(kind)
                time.sleep(0.8)
        if asked.get("method") == "apply":
            self.asked += 1
            if self.asked % 4 == 0 and self.window.plan:
                revit_replace.Dimension(self.doc, [self.doc.GetElement(self.window.plan["rows"][0]["id"])])
        return [json.loads(self.bridge.dispatch_json(text))]

    def step(self) -> list[dict]:
        return []
