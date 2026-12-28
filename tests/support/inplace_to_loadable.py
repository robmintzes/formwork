"""InPlace to Loadable's real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

from __future__ import annotations

import contextlib
import functools
import importlib
import json
import os
from pathlib import Path
import sys
import tempfile
import types
from unittest import mock

from formwork_engine.adapters import layout, web_host
from formwork_engine.adapters.inplace_to_loadable import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_families

TEMPLATES = ("Casework", "Casework wall based", "Door", "Entourage", "Furniture", "Generic Model", "Generic Model face based",
             "Lighting Fixture", "Mechanical Equipment", "Planting", "Plumbing Fixture", "Profile", "Site", "Specialty Equipment")


class Window:
    """What the tool uses of the web host's window."""

    def __init__(self):
        self.closed, self.hidden = False, 0

    @contextlib.contextmanager
    def step_aside(self):
        self.hidden += 1
        yield

    def close_window(self):
        self.closed = True
        return {"closed": True}

    def show(self):
        pass


class Guide:
    """The pick guide. Entering it is all a test needs to know about."""

    def __init__(self, title, steps=1, uidoc=None):
        self.steps = []

    def __enter__(self):
        return self

    def __exit__(self, *error):
        return False

    def step(self, index, text, **options):
        self.steps.append(text)


def template_folders(root: Path) -> Path:
    """Revit's template folders, made up: English-Imperial is the configured one."""
    base = root / "Autodesk/RVT 2026/Family Templates"
    for folder, names in (("English-Imperial", TEMPLATES), ("English", ["Metric " + name for name in TEMPLATES]), ("German", ["Allgemeines Modell"])):
        (base / folder).mkdir(parents=True)
        for name in names:
            (base / folder / (name + ".rft")).write_bytes(b"template")
    return base / "English-Imperial"


@functools.lru_cache(maxsize=None)
def python_files(name: str) -> tuple[tuple[str, bytes], ...]:
    """The generated Python of this profile's web kit and of the tool, by where it goes on the path."""
    profile = made[name]
    library = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(profile) + "/"
    return tuple((file.path[len(prefix):].replace("script.py", "inplace_script.py"), file.content)
                 for file in web_host.render(profile).files + render_tool(profile, TOOL).files
                 for prefix in (library, folder) if file.path.startswith(prefix) and file.path.endswith(".py"))


made: dict[str, Profile] = {}


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None):
    """The generated ``script.py`` as a module, with its own modules and the real bridge.

    ``script.workspace`` is a temporary folder with Revit's template folders in it, which the project's
    application is set to."""
    technical = profile.config.technical
    package, ui_package = layout.web_host_package(technical), layout.ui_kit_package(technical)
    host, guide, ui = (types.ModuleType(name) for name in (package + ".host", ui_package + ".selection_guide", ui_package))
    host.WebToolWindow, host.WebView2HostError = Window, type("WebView2HostError", (Exception,), {})
    guide.SelectionGuide = Guide
    ui.__path__ = []
    stubs = {**revit_families.modules(doc, alerts), package + ".host": host, ui_package: ui, ui_package + ".selection_guide": guide}
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-inplace-") as directory:
        root = Path(directory)
        code = root / "code"
        made[technical.namespace] = profile
        for path, content in python_files(technical.namespace):
            target = code / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        doc.Application.FamilyTemplatePath = str(template_folders(root))
        for name in list(sys.modules):
            if name.split(".")[0] in (package, ui_package) or name.startswith((technical.namespace + "_inplace", "inplace_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, str(code))
        try:
            with mock.patch.dict(os.environ, {"PROGRAMDATA": str(root)}):
                script = importlib.import_module("inplace_script")
                script.workspace = root
                for module in (script, script.run):
                    module.log = lambda *args: None
                yield script
        finally:
            sys.path.remove(str(code))
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


def selection(picks=(), selected=()):
    """A UIDocument with these elements selected, whose picks are ``picks`` in turn: elements, or errors to raise."""
    waiting = list(picks)

    def pick_object(kind, allowed, prompt):
        found = waiting.pop(0)
        if isinstance(found, Exception):
            raise found
        assert allowed.AllowElement(found), "Revit would not let the user pick this"
        return revit_families.plain(ElementId=found.Id)
    return types.SimpleNamespace(Selection=types.SimpleNamespace(
        GetElementIds=lambda: [element.Id for element in selected], PickObject=pick_object))


class PreviewHost:
    """The tool behind the browser preview. **Pick another** goes through the project's in-place families in turn,
    and the file dialogs answer at once: a template and a folder that are there."""

    def __init__(self, profile: Profile):
        doc = revit_families.project()
        self._loaded = loaded(profile, doc)
        script = self._loaded.__enter__()
        project = script.workspace / "Harbor Library"
        project.mkdir()
        doc.PathName = str(project / "Harbor Library.rvt")
        (project / "24017_Lobby Bench.rfa").write_bytes(b"an earlier family")
        desk, *others = revit_families.in_place_families(doc)
        self.window = script.InPlaceToLoadableWindow(doc, selection(picks=(others + [desk]) * 50), desk)
        script.forms.pick_file = lambda **options: str(script.workspace / "Autodesk/RVT 2026/Family Templates/German/Allgemeines Modell.rft")
        script.forms.pick_folder = lambda **options: str(script.workspace)
        package = layout.web_host_package(profile.config.technical)
        self.bridge = importlib.import_module(package + ".bridge").Bridge(self.window)

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def message(self, text: str) -> list[dict]:
        return [json.loads(self.bridge.dispatch_json(text))]

    def step(self) -> list[dict]:
        return []
