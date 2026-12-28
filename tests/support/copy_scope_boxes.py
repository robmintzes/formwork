"""Copy Scope Boxes' real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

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
from formwork_engine.adapters.copy_scope_boxes import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_links
from tests.support.inplace_to_loadable import Window

made: dict[str, Profile] = {}


@functools.lru_cache(maxsize=None)
def python_files(name: str) -> tuple[tuple[str, bytes], ...]:
    """The generated Python of this profile's web kit and of the tool, by where it goes on the path."""
    profile = made[name]
    library = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(profile) + "/"
    return tuple((file.path[len(prefix):].replace("script.py", "boxes_script.py"), file.content)
                 for file in web_host.render(profile).files + render_tool(profile, TOOL).files
                 for prefix in (library, folder) if file.path.startswith(prefix) and file.path.endswith(".py"))


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None):
    """The generated ``script.py`` as a module, with its own modules and the real bridge. What the tool remembers goes to a
    folder of its own."""
    technical = profile.config.technical
    package = layout.web_host_package(technical)
    host = types.ModuleType(package + ".host")
    host.WebToolWindow, host.WebView2HostError = Window, type("WebView2HostError", (Exception,), {})
    stubs = {**revit_links.modules(doc, alerts), package + ".host": host}
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-boxes-") as directory:
        made[technical.namespace] = profile
        for path, content in python_files(technical.namespace):
            target = Path(directory, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        for name in list(sys.modules):
            if name.split(".")[0] == package or name.startswith((technical.namespace + "_boxes", "boxes_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, directory)
        try:
            script = importlib.import_module("boxes_script")
            script.remembered.FOLDER = str(Path(directory, "remembered"))
            for module in (script, script.reader, script.writer, script.remembered, sys.modules[package + ".changes"]):
                module.log = lambda *args: None
            yield script
        finally:
            sys.path.remove(directory)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


def campus():
    """A project with twelve links of twenty-five scope boxes each."""
    doc = revit_links.Document("Harbor Campus", ("Architecture", "Shared Levels and Grids", "Scope Boxes"))
    for building in range(1, 13):
        source = revit_links.Document(f"Building {building:02}")
        for level in range(1, 26):
            revit_links.ScopeBox(source, f"B{building:02} - Level {level}", (0, 0, level * 12), (120, 90, 12))
        revit_links.RevitLinkInstance(doc, source, revit_links.Place(building * 200, 0, 0), "1")
    return doc


class PreviewHost:
    """The tool behind the browser preview. It opens on a small workshared project with four links, one of them placed twice.
    ``?alone`` is a project without worksets, ``?nothing`` one without links, ``?campus`` one with three hundred scope boxes to
    choose from, and ``?refuses`` one in which Revit won't copy every one. Every third ``apply`` finds that somebody has renamed a
    scope box in a link meanwhile."""

    def __init__(self, profile: Profile, query: str = ""):
        self.doc = campus() if query == "campus" else revit_links.Document("Harbor Library") if query == "nothing" else revit_links.project(workshared=query != "alone")
        if query == "refuses":
            self.doc.refuses_copies = ("Level 2", "Podium")
        self.asked = 0
        self._loaded = loaded(profile, self.doc)
        script = self._loaded.__enter__()
        self.window = script.CopyScopeBoxesWindow(self.doc)
        self.bridge = importlib.import_module(layout.web_host_package(profile.config.technical) + ".bridge").Bridge(self.window)

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def message(self, text: str) -> list[dict]:
        if json.loads(text).get("method") == "apply":
            self.asked += 1
            rows = self.window.plan.rows if self.window.plan else []
            if self.asked % 3 == 0 and rows:
                link = self.doc.elements[rows[0]["link"]["id"]]
                link.source.elements[rows[0]["box"]["id"]]._name += " (old)"
        return [json.loads(self.bridge.dispatch_json(text))]

    def step(self) -> list[dict]:
        return []
