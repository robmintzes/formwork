"""Material Legend's real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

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
from formwork_engine.adapters.material_legend import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_legends
from tests.support.inplace_to_loadable import Guide, Window

made: dict[str, Profile] = {}


@functools.lru_cache(maxsize=None)
def python_files(name: str) -> tuple[tuple[str, bytes], ...]:
    """The generated Python of this profile's web kit and of the tool, by where it goes on the path."""
    profile = made[name]
    library = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(profile) + "/"
    return tuple((file.path[len(prefix):].replace("script.py", "legend_script.py"), file.content)
                 for file in web_host.render(profile).files + render_tool(profile, TOOL).files
                 for prefix in (library, folder) if file.path.startswith(prefix) and file.path.endswith(".py"))


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None):
    """The generated ``script.py`` as a module, with its own modules and the real bridge."""
    technical = profile.config.technical
    package, ui_package = layout.web_host_package(technical), layout.ui_kit_package(technical)
    host, guide, ui = (types.ModuleType(name) for name in (package + ".host", ui_package + ".selection_guide", ui_package))
    host.WebToolWindow, host.WebView2HostError = Window, type("WebView2HostError", (Exception,), {})
    guide.SelectionGuide, ui.__path__ = Guide, []
    stubs = {**revit_legends.modules(doc, alerts), package + ".host": host, ui_package: ui, ui_package + ".selection_guide": guide}
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-legend-") as directory:
        made[technical.namespace] = profile
        for path, content in python_files(technical.namespace):
            target = Path(directory, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        for name in list(sys.modules):
            if name.split(".")[0] in (package, ui_package) or name.startswith((technical.namespace + "_legend", "legend_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, directory)
        try:
            script = importlib.import_module("legend_script")
            for module in (script, script.reader, script.writer, sys.modules[package + ".changes"]):
                module.log = lambda *args: None
            yield script
        finally:
            sys.path.remove(directory)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


class Ui:
    """The UIDocument. Its user clicks ``points`` in turn, and then presses Escape."""

    def __init__(self, doc, canceled: type, points=()):
        self.doc, self.canceled, self.points, self.opened, self.painted = doc, canceled, list(points), [], 0
        self.Selection = types.SimpleNamespace(PickPoint=self._pick)

    @property
    def ActiveView(self):
        return self.doc.ActiveView

    @ActiveView.setter
    def ActiveView(self, view):
        assert not self.doc.IsModifiable and not view.IsTemplate, "Revit would not open it"
        self.doc.ActiveView = view
        self.opened.append(view.Name)

    def RefreshActiveView(self):
        self.painted += 1

    def _pick(self, prompt):
        if not self.points:
            raise self.canceled()
        found = self.points.pop(0)
        if isinstance(found, Exception):
            raise found
        return revit_legends.XYZ(*found)


class PreviewHost:
    """The tool behind the browser preview. It opens from a plan, on a project without a finish legend. ``?drawn`` has one with six
    rows in "Finish notes", in which a material has changed since, and opens from it; ``?sheet`` opens from a sheet, ``?metric`` is a
    project in millimeters, ``?many`` has two hundred materials, ``?none`` no materials at all, and ``?refuses`` a Revit that
    draws the swatches in the wrong place. The first "Place legend" clicks a point, every other one is canceled. Every third
    ``apply`` finds that somebody has renamed the chosen view or changed a material meanwhile."""

    def __init__(self, profile: Profile, query: str = ""):
        self.doc = doc = revit_legends.project(metric=query == "metric")
        if query == "many":
            solid = revit_legends.named(doc, "<Solid fill>")
            for number in range(190):
                revit_legends.Material(doc, f"PT-{number + 10}_Paint {number + 10}", bg=(solid, (number, 255 - number, 160)), mark=f"PT-{number + 10}",
                                       description=f"Paint {number + 10}")
        if query == "none":
            for material in [each for each in doc.all() if isinstance(each, revit_legends.Material)]:
                doc.elements.pop(material.Id.Value)
        if query == "sheet":
            doc.ActiveView = doc.sheet
        self.asked = 0
        self._loaded = loaded(profile, doc)
        script = self._loaded.__enter__()
        self.ui = Ui(doc, script.OperationCanceledException, [(2.0, 5.0, 0.0)])
        self.window = script.MaterialLegendWindow(doc, self.ui)
        if query == "drawn":
            self._draw()
            self.window = script.MaterialLegendWindow(doc, self.ui)
        if query == "refuses":
            doc.swatches_shift = revit_legends.XYZ(0.5, 0, 0)
        self.bridge = importlib.import_module(layout.web_host_package(profile.config.technical) + ".bridge").Bridge(self.window)

    def _draw(self):
        """A legend that the tool itself has drawn, and what has changed since."""
        view = self.doc.ActiveView = revit_legends.named(self.doc, "Finish notes")
        state = self.window.init_data()["state"]
        rows = [{"material_id": each["id"], "label": each["first_label"]} for each in self.window.init_data()["materials"] if each["in_use"]][:6]
        self.window.placed[view.Id.Value] = [2.0, 5.0, 0.0]
        model = self.window.preview(dict(state, rows=rows, target=view.Id.Value, anchor=[2.0, 5.0, 0.0]))
        assert self.window.apply(model["revision"])["done"]["status"] == "success"
        revit_legends.named(self.doc, "WD-1_White Oak").look((None, (0, 0, 0)), (revit_legends.named(self.doc, "<Solid fill>"), (120, 78, 48)))

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def message(self, text: str) -> list[dict]:
        if json.loads(text).get("method") == "apply":
            self.asked += 1
            if self.asked % 3 == 0:
                paint = revit_legends.named(self.doc, "PT-1_White")
                paint.look((None, (0, 0, 0)), (revit_legends.named(self.doc, "<Solid fill>"), (255 - self.asked, 200, 180)))
        return [json.loads(self.bridge.dispatch_json(text))]

    def step(self) -> list[dict]:
        return []
