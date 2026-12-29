"""3D by Workset's and 3D by Scope Box's real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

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
from formwork_engine.adapters.tool_port import ToolPort, render_tool
from formwork_engine.adapters.views_3d import SCOPE_BOX, WORKSET  # noqa: F401 - tests take them from here
from formwork_engine.profile import Profile
from tests.support import revit_3d
from tests.support.inplace_to_loadable import Window as PlainWindow

made: dict[tuple[str, str], tuple[Profile, ToolPort]] = {}


class Window(PlainWindow):
    """``queue`` is what the window does when it has nothing else to do, and ``events`` is what the page was told. ``deaf`` is a page that is gone."""
    _disposed, deaf = False, False

    def __init__(self):
        super().__init__()
        self.queue, self.events = [], []
        self.Dispatcher = types.SimpleNamespace(BeginInvoke=lambda priority, callback: self.queue.append(callback))

    def post_event(self, event, data):
        if self.deaf:
            raise RuntimeError("The page is gone.")
        self.events.append((event, json.loads(json.dumps(data))))


@functools.lru_cache(maxsize=None)
def python_files(name: str, surface: str) -> tuple[tuple[str, bytes], ...]:
    """The generated Python of this profile's web kit and of the tool, by where it goes on the path."""
    profile, tool = made[name, surface]
    library = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/"
    folder = tool.button_dir(profile) + "/"
    return tuple((file.path[len(prefix):].replace("script.py", "views3d_script.py"), file.content)
                 for file in web_host.render(profile).files + render_tool(profile, tool).files
                 for prefix in (library, folder) if file.path.startswith(prefix) and file.path.endswith(".py"))


@contextlib.contextmanager
def loaded(profile: Profile, tool: ToolPort, doc, alerts: list | None = None):
    """The generated ``script.py`` as a module, with its own modules and the real bridge. What the tool remembers goes to a folder of its own, and
    what it logs to ``script.logged``."""
    technical = profile.config.technical
    package = layout.web_host_package(technical)
    host, threading = types.ModuleType(package + ".host"), types.ModuleType("System.Windows.Threading")
    host.WebToolWindow, host.WebView2HostError = Window, type("WebView2HostError", (Exception,), {})
    threading.DispatcherPriority = types.SimpleNamespace(Background="Background")
    stubs = {**revit_3d.modules(doc, alerts), package + ".host": host, "System.Windows": types.ModuleType("System.Windows"), "System.Windows.Threading": threading}
    stubs["System"].Action = lambda callback: callback
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-views3d-") as directory:
        made[technical.namespace, tool.surface] = profile, tool
        for path, content in python_files(technical.namespace, tool.surface):
            target = Path(directory, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        for name in list(sys.modules):
            if name.split(".")[0] == package or name.startswith((technical.namespace + "_views3d", "views3d_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, directory)
        try:
            script = importlib.import_module("views3d_script")
            script.remembered.FOLDER, script.logged = str(Path(directory, "remembered")), []
            for module in (script, script.reader, script.writer, script.remembered, sys.modules[package + ".changes"]):
                module.log = lambda text, *args: script.logged.append(text.format(*args))
            yield script
        finally:
            sys.path.remove(directory)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


class PreviewHost:
    """The tool behind the browser preview. It opens on a workshared project with six scope boxes, whose Project Browser is sorted by two texts of its views.
    ``?many`` has two hundred worksets and scope boxes, some with a long name; ``?plain`` is a Project Browser that isn't sorted by texts, and only one view type;
    ``?done`` has a view for each already; ``?refuses`` is a Revit that won't make every one; ``?fails`` one that makes none. Every fourth ``apply``
    finds that somebody has renamed one meanwhile."""
    tool = WORKSET

    def __init__(self, profile: Profile, query: str = ""):
        self.doc = doc = revit_3d.project()
        self.asked, self.query = 0, query
        if query == "many":
            doc.worksets += [revit_3d.revit_links.Workset(100 + number, f"{number // 10 + 1:02} - " + ("Architecture " * (6 if number % 9 == 0 else 1)) + str(number % 10 + 1), number % 7 != 0)
                             for number in range(195)]
            for number in range(194):
                revit_3d.ScopeBox(doc, f"Building {number // 10 + 1} - Level {number % 10 + 1}" + " - including the roof terrace and the bridge" * (number % 9 == 0), (number * 50, 0, 6))
        if query == "plain":
            doc.sorted_by = [revit_3d.VIEW_TYPE]
            for kind in doc.types[1:]:
                doc.elements.pop(kind.Id.Value)
        names = [each.Name for each in doc.worksets] if self.tool is WORKSET else [each.Name for each in doc.all() if isinstance(each, revit_3d.ScopeBox)]
        prefix = "3D WORKSET - " if self.tool is WORKSET else "3D SCOPE BOX - "
        if query == "done":
            for name in names:
                revit_3d.View3D(doc, prefix + name, doc.types[1], {"View Category": "03-Coordination", "View SubCategory": "03-Coordination 3D"})
        if query in ("refuses", "fails"):
            doc.refuses = {prefix + name: "The view can't be made" for name in (names if query == "fails" else names[1::3])}
        self._loaded = loaded(profile, self.tool, doc)
        script = self._loaded.__enter__()
        self.window = script.Views3DWindow(doc)
        self.bridge = importlib.import_module(layout.web_host_package(profile.config.technical) + ".bridge").Bridge(self.window)

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def _take(self) -> list[dict]:
        events, self.window.events = self.window.events, []
        return [{"event": event, "data": data} for event, data in events]

    def message(self, text: str) -> list[dict]:
        if json.loads(text).get("method") == "apply":
            self.asked += 1
            if self.asked % 4 == 0 and self.window.plan and self.window.plan["make"]:
                first = self.window.plan["make"][0]["id"]
                for each in [each for each in self.doc.worksets if each.UniqueId == first]:
                    each.Name += " (old)"
                if self.doc.GetElement(first) is not None:
                    self.doc.GetElement(first)._name += " (old)"
        return [json.loads(self.bridge.dispatch_json(text))] + self._take()

    def step(self) -> list[dict]:
        if self.window.queue:
            self.window.queue.pop(0)()
        return self._take()
