"""Sheet Export's real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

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
from formwork_engine.adapters.sheet_export import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import inplace_to_loadable, revit_export

made: dict[str, Profile] = {}
kept: list[tempfile.TemporaryDirectory] = []
CHOICES = {"sheets": [], "set": "", "formats": ["pdf"], "folder": "", "template": "{Sheet Number} - {Sheet Name}", "pdf_setup": "", "dwg_setup": "", "one_dwg": True, "raster_all": False, "raster": [],
           "combine": False, "combined_name": "Tower Combined", "only_combined": False, "open_folder": False, "by_format": True, "typed": {}}


@functools.lru_cache(maxsize=None)
def python_folder(name: str) -> str:
    """The generated Python of this profile's web kit and of the tool, in one folder for the whole process: Python keeps what it has compiled there."""
    kept.append(tempfile.TemporaryDirectory(prefix="formwork-export-python-"))
    profile = made[name]
    library = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(profile) + "/"
    for file in web_host.render(profile).files + render_tool(profile, TOOL).files:
        for prefix in (library, folder):
            if file.path.startswith(prefix) and file.path.endswith((".py", ".json")):
                target = Path(kept[-1].name, file.path[len(prefix):].replace("script.py", "export_script.py"))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(file.content)
    return kept[-1].name


class Window(inplace_to_loadable.Window):
    """The web host's window, with the steps that wait for an idle moment, and what the page heard."""

    def __init__(self):
        inplace_to_loadable.Window.__init__(self)
        self.waiting, self.heard, self._disposed, self._allow_close, self.deaf = [], [], False, False, False
        self.Dispatcher = types.SimpleNamespace(BeginInvoke=lambda priority, work: self.waiting.append(work))

    def post_event(self, name, data=None):
        if self.deaf:
            raise RuntimeError("The browser has gone.")
        json.dumps(data)                # all of it has to get to the page
        self.heard.append((name, data))

    def _on_window_closing(self, sender, args):
        self.closed = not args.Cancel

    def idle(self, steps=None):
        """Let the window do what waits, all of it or some steps."""
        while self.waiting and steps != 0:
            self.waiting.pop(0)()
            steps = steps - 1 if steps is not None else None


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None, held=()):
    """The generated ``script.py`` as a module, with its own modules and the real bridge. ``script.folder`` is a place for files. What the tool remembers goes to a folder of its own, what it logs to
    ``script.logged``, and what it opens to ``script.opened``."""
    technical = profile.config.technical
    package, prefix = layout.web_host_package(technical), technical.namespace + "_export"
    host = types.ModuleType(package + ".host")
    host.WebToolWindow, host.WebView2HostError = Window, type("WebView2HostError", (Exception,), {})
    stubs = {**revit_export.modules(doc, alerts, held), package + ".host": host}
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-export-") as directory:
        made[technical.namespace] = profile
        python = python_folder(technical.namespace)
        for name in list(sys.modules):
            if name.split(".")[0] == package or name.startswith((prefix, "export_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, python)
        try:
            script = importlib.import_module("export_script")
            script.logged, script.opened, script.stubs = [], [], stubs
            for name, module in list(sys.modules.items()):
                if (name.split(".")[0] == package or name.startswith((prefix, "export_script"))) and callable(getattr(module, "log", None)):
                    module.log = lambda text, *args: script.logged.append(text.format(*args))
            script.remembered.FOLDER = str(Path(directory, "remembered"))
            script.records.FOLDER, script.records.JOURNALS = str(Path(directory, "records")), str(Path(directory, "journals", "{}"))
            script.files.WAITS = ()
            script.folder = Path(directory, "out")
            script.folder.mkdir()
            script.os = types.SimpleNamespace(**{**{key: getattr(script.os, key) for key in ("path", "listdir")}, "startfile": script.opened.append})
            yield script
        finally:
            sys.path.remove(python)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


def settings_of(script):
    return script.names.settings_in(Path(script.HERE, "settings.json").read_text(encoding="utf-8"))


def many(doc, number):
    """A large set."""
    for each in range(number):
        level = each // 10 + 2
        views = [revit_export.View(doc, f"Level {level} - Part {each % 10 + 1}")]
        revit_export.ViewSheet(doc, f"A-{level}{each % 10 + 1:02}", f"Finish Plan - Level {level}, Part {each % 10 + 1}", views, Current_Revision=str(each % 4), Drawn_By="RM")
    sheets = [each for each in doc.elements.values() if type(each) is revit_export.ViewSheet and not each.IsPlaceholder]
    revit_export.ViewSheetSet(doc, "Construction Documents", sheets)


class PreviewHost:
    """The tool behind the browser preview: nine sheets, two setups of each kind and a set. Files really go to a temporary folder, small ones. ``?many`` has two hundred sheets. ``?froze`` is after Revit froze
    at a sheet. ``?fails`` has a sheet that fails, one that only works as raster, and DWGs that all fail; ``?locked`` a file that is open elsewhere; ``?empty`` no sheets at all; ``?plain`` no setups and no
    set; ``?before`` files from an earlier export. A PDF takes a second or two, and A-201 much longer."""

    def __init__(self, profile: Profile, query: str = ""):
        self.doc = doc = revit_export.tower()
        if query == "many":
            many(doc, 190)
        if query == "empty":
            doc.elements = {}
            doc.ActiveView = None
        if query == "plain":
            doc.setups = {"pdf": {}, "dwg": {}}
            doc.elements = {key: each for key, each in doc.elements.items() if each not in doc.sets}

        def refuse(words):
            def trouble(document, options):
                raise revit_export.Refusal(words)
            return trouble
        if query == "fails":
            doc.trouble = {("A-101", "pdf"): refuse("The printer driver reported an error."),
                           ("A-102", "pdf"): lambda document, options: options.AlwaysUseRaster or refuse("InternalException: an unexpected internal error has occurred.")(document, options),
                           **{(number, "dwg"): refuse("Exporting is not allowed in the current application mode.") for number in doc.sheets}}
        self._loaded = loaded(profile, doc)
        self.script = script = self._loaded.__enter__()
        doc.PathName = str(script.folder / "Tower.rvt")
        Path(doc.PathName).write_text("project")
        if query == "locked":
            (script.folder / "A-101 - Finish Plan - Level 1.pdf").write_bytes(b"%PDF-1.4 old")
            script.stubs["System.IO"].held.add(str(script.folder / "A-101 - Finish Plan - Level 1.pdf"))
        if query == "before":           # in the folder itself for one format, and in the folder of each format for both
            for name in ("A-101 - Finish Plan - Level 1.pdf", "A-201 - Lobby Elevations.pdf", "Tower Combined.pdf", "A-201 - Lobby Elevations.dwg", "A-201 - Lobby Elevations.pcp",
                         "A-201 - Lobby Elevations-Lobby 3D.dwg"):
                for folder in (script.folder, script.folder / ("PDF" if name.endswith(".pdf") else "DWG")):
                    folder.mkdir(exist_ok=True)
                    (folder / name).write_bytes(b"from before")
        if query == "froze":
            gone = script.records.Records((99, "1"), script.key_of(doc))
            gone.begin(sheet="{}".format(doc.sheets["A-201"].Id.Value), number="A-201", name="Lobby Elevations", format="pdf", how="vector", path="", index=5, of=9, title="Tower", year="2026", reports="", looked=True,
                       views=["Lobby - East", "Lobby 3D"], cad=[{"name": "Base Building.dwg", "view": "Lobby - East", "linked": True}])
        self.window = script.SheetExportWindow(doc, settings_of(script))
        self.bridge = importlib.import_module(layout.web_host_package(profile.config.technical) + ".bridge").Bridge(self.window)
        self.at = 0.0

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def _events(self) -> list[dict]:
        heard, self.window.heard = self.window.heard, []
        return [{"event": name, "data": data} for name, data in heard]

    def message(self, text: str) -> list[dict]:
        return [json.loads(self.bridge.dispatch_json(text))] + self._events()

    def step(self) -> list[dict]:
        slow = self.window.run is not None and self.window.run.now is not None and self.window.run.now["number"] == "A-201"
        if self.window.waiting:
            time.sleep(2.0 if slow else 0.2)
            self.window.idle(1)
        return self._events()
