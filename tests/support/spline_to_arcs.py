"""Spline to Arcs' real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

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
from formwork_engine.adapters.spline_to_arcs import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_curves
from tests.support.inplace_to_loadable import Guide, Window

made: dict[str, Profile] = {}


@functools.lru_cache(maxsize=None)
def python_files(name: str) -> tuple[tuple[str, bytes], ...]:
    """The generated Python of this profile's web kit and of the tool, by where it goes on the path."""
    profile = made[name]
    library = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(profile) + "/"
    return tuple((file.path[len(prefix):].replace("script.py", "spline_script.py"), file.content)
                 for file in web_host.render(profile).files + render_tool(profile, TOOL).files
                 for prefix in (library, folder) if file.path.startswith(prefix) and file.path.endswith(".py"))


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None, dimensions: bool = True):
    """The generated ``script.py`` as a module, with its own modules and the real bridge. Its settings file is in a
    temporary folder. ``dimensions`` is False for a Revit that has no radius and arc length dimensions yet."""
    technical = profile.config.technical
    package, ui_package = layout.web_host_package(technical), layout.ui_kit_package(technical)
    host, guide, ui = (types.ModuleType(name) for name in (package + ".host", ui_package + ".selection_guide", ui_package))
    host.WebToolWindow, host.WebView2HostError = Window, type("WebView2HostError", (Exception,), {})
    guide.SelectionGuide, ui.__path__ = Guide, []
    stubs = {**revit_curves.modules(doc, alerts, dimensions), package + ".host": host, ui_package: ui, ui_package + ".selection_guide": guide}
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-spline-") as directory:
        made[technical.namespace] = profile
        for path, content in python_files(technical.namespace):
            target = Path(directory, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        for name in list(sys.modules):
            if name.split(".")[0] in (package, ui_package) or name.startswith((technical.namespace + "_arcs", "spline_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, directory)
        try:
            script = importlib.import_module("spline_script")
            keep = script.preferences
            file = str(Path(directory, "settings", "spline-to-arcs.json"))
            keep.read_preferences.__defaults__ = keep.write_preferences.__defaults__ = (file,)
            for module in (script, script.annotate, script.build, script.runner, sys.modules[package + ".line_elements"]):
                module.log = lambda *args: None
            yield script
        finally:
            sys.path.remove(directory)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


class PreviewHost:
    """The tool behind the browser preview. It opens on a detail spline in a plan; ``?model`` is a model spline in a metric
    project, ``?family`` a symbolic one in a family, and ``?old`` a Revit without radius and arc length dimensions."""

    def __init__(self, profile: Profile, query: str = ""):
        doc, source = revit_curves.family() if query == "family" else revit_curves.project(
            "model" if query == "model" else "detail", "millimeters" if query == "model" else "feetFractionalInches")
        source.attached = [revit_curves.Dimension(doc), revit_curves.Dimension(doc)]
        self._loaded = loaded(profile, doc, dimensions=query != "old")
        script = self._loaded.__enter__()
        self.window = script.SplineToArcsWindow(doc, source)
        package = layout.web_host_package(profile.config.technical)
        self.bridge = importlib.import_module(package + ".bridge").Bridge(self.window)

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def message(self, text: str) -> list[dict]:
        return [json.loads(self.bridge.dispatch_json(text))]

    def step(self) -> list[dict]:
        return []
