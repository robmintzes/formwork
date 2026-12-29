"""Renumber Along Path's real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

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
from formwork_engine.adapters.renumber_along_path import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_numbers
from tests.support.inplace_to_loadable import Guide, Window

made: dict[str, Profile] = {}


@functools.lru_cache(maxsize=None)
def python_files(name: str) -> tuple[tuple[str, bytes], ...]:
    """The generated Python of this profile's web kit and of the tool, by where it goes on the path."""
    profile = made[name]
    library = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(profile) + "/"
    return tuple((file.path[len(prefix):].replace("script.py", "renumber_script.py"), file.content)
                 for file in web_host.render(profile).files + render_tool(profile, TOOL).files
                 for prefix in (library, folder) if file.path.startswith(prefix) and file.path.endswith(".py"))


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None, answers: list | None = None):
    """The generated ``script.py`` as a module, with its own modules and the real bridge. ``answers`` are what the
    user chooses in the kit's chooser dialog, in turn; ``script.asked`` has the questions."""
    technical = profile.config.technical
    package, ui_package = layout.web_host_package(technical), layout.ui_kit_package(technical)
    host, guide, chooser, ui = (types.ModuleType(name) for name in (
        package + ".host", ui_package + ".selection_guide", ui_package + ".chooser_dialog", ui_package))
    host.WebToolWindow, host.WebView2HostError = Window, type("WebView2HostError", (Exception,), {})
    guide.SelectionGuide, ui.__path__ = Guide, []
    asked: list = []

    def ask(options, title, heading, **more):
        asked.append((heading, options))
        return answers.pop(0) if answers else None
    chooser.ChooserDialog = types.SimpleNamespace(ask=ask)
    stubs = {**revit_numbers.modules(doc, alerts), package + ".host": host, ui_package: ui,
             ui_package + ".selection_guide": guide, ui_package + ".chooser_dialog": chooser}
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-renumber-") as directory:
        made[technical.namespace] = profile
        for path, content in python_files(technical.namespace):
            target = Path(directory, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        for name in list(sys.modules):
            if name.split(".")[0] in (package, ui_package) or name.startswith((technical.namespace + "_renumber", "renumber_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, directory)
        try:
            script = importlib.import_module("renumber_script")
            script.asked = asked
            for module in (script, script.reader, script.writer):
                module.log = lambda *args: None
            yield script
        finally:
            sys.path.remove(directory)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


def user(doc, picks=(), points=(), selected=()):
    """A UIDocument whose user picks these lists of elements in turn, and these points. An exception is raised instead."""
    waiting, places = list(picks), list(points)

    def pick_objects(kind, allowed, prompt):
        found = waiting.pop(0)
        if isinstance(found, Exception):
            raise found
        for element in found:
            assert allowed.AllowElement(element), "Revit would not let the user pick " + element.Name
        return [revit_numbers.plain(ElementId=element.Id) for element in found]

    def pick_point(prompt):
        found = places.pop(0)
        if isinstance(found, Exception):
            raise found
        return found
    return types.SimpleNamespace(ActiveView=doc.ActiveView, Selection=types.SimpleNamespace(
        GetElementIds=lambda: [element.Id for element in selected], PickObjects=pick_objects, PickPoint=pick_point))


class PreviewHost:
    """The tool behind the browser preview. It opens on the sheet; a page opened with ``?plan`` numbers the plan's
    rooms, and ``?doors`` its doors. The point picks answer at once, with an area and a corner that are there."""

    def __init__(self, profile: Profile, query: str = ""):
        numbers = revit_numbers
        if query in ("plan", "doors"):
            doc, _ = numbers.plan_project()
            curves = numbers.of(doc, numbers.CurveElement)
            targets = numbers.of(doc, numbers.Room)[1:] if query == "plan" else numbers.of(doc, numbers.Door)
            picks = [curves, targets]
        else:
            doc, _ = numbers.sheet_project()
            curves = numbers.of(doc, numbers.CurveElement)
            picks = [curves[3:] if query == "spline" else curves[:3]]
        self._loaded = loaded(profile, doc)
        script = self._loaded.__enter__()
        place = numbers.XYZ
        uidoc = user(doc, picks, points=[place(0.5 / 12, 1 / 12), place(30 / 12, 22 / 12), place(0, 0)] * 50)
        self.window = script.RenumberWindow(script.start(doc, uidoc), uidoc)
        package = layout.web_host_package(profile.config.technical)
        self.bridge = importlib.import_module(package + ".bridge").Bridge(self.window)

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def message(self, text: str) -> list[dict]:
        return [json.loads(self.bridge.dispatch_json(text))]

    def step(self) -> list[dict]:
        return []
