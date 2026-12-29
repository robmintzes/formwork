"""Replace Element's real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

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
            for module in (script, script.reader, script.writer, sys.modules[package + ".changes"]):
                module.log = lambda text, *args: script.logged.append(text.format(*args))
            yield script
        finally:
            sys.path.remove(directory)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)
