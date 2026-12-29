"""Copy Filters' real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

from __future__ import annotations

import contextlib
import importlib
import json
from pathlib import Path
import sys
import tempfile
import types

from formwork_engine.adapters import layout, web_host
from formwork_engine.adapters.copy_filters import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_views


class Window:
    """What the tool uses of the web host's window. ``sent`` holds what the page would receive; ``queue``
    the dispatcher callbacks waiting for the window to be idle."""

    def __init__(self):
        self.sent, self.queue, self.closed, self._allow_close, self._disposed = [], [], False, False, False
        self.asked = 0          # Escapes that went to the page
        self.Dispatcher = types.SimpleNamespace(BeginInvoke=lambda priority, action: self.queue.append(action))

    def post_event(self, name, data=None):
        self.sent.append({"event": name, "data": json.loads(json.dumps(data))})

    def close_window(self):
        self._allow_close = True
        self.Close()
        return {"closed": True}

    def Close(self):
        args = types.SimpleNamespace(Cancel=False)
        self._on_window_closing(self, args)
        self.closed = self.closed or not args.Cancel

    def _on_window_closing(self, sender, args):
        args.Cancel = not self._allow_close      # a guarded page is asked, and takes the request

    def _on_preview_key_down(self, sender, args):
        self.asked += 1

    def show(self):
        pass


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None):
    """The generated ``script.py`` as a module, with its own modules and the real bridge."""
    technical = profile.config.technical
    package = layout.web_host_package(technical)
    host, threading, system = (types.ModuleType(name) for name in (package + ".host", "System.Windows.Threading", "System"))
    host.WebToolWindow, host.WebView2HostError = Window, type("WebView2HostError", (Exception,), {})
    threading.DispatcherPriority = types.SimpleNamespace(Background="Background")
    system.Action = lambda callback: callback
    generic = types.ModuleType("System.Collections.Generic")
    generic.List = revit_views.Generic(revit_views.NetList)
    stubs = {
        **revit_views.modules(doc, alerts), package + ".host": host, "System": system,
        "System.Windows": types.ModuleType("System.Windows"), "System.Windows.Threading": threading,
        "System.Windows.Input": revit_views.plain(Key=revit_views.plain(Escape="Escape")),
        "System.Collections": types.ModuleType("System.Collections"), "System.Collections.Generic": generic,
    }
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-copy-filters-") as directory:
        root = Path(directory)
        library = layout.web_host_dir(technical).rsplit("/", 1)[0] + "/"
        folder = TOOL.button_dir(profile) + "/"
        for file in web_host.render(profile).files + render_tool(profile, TOOL).files:
            for prefix in (library, folder):
                if file.path.startswith(prefix) and file.path.endswith(".py"):
                    target = root / file.path[len(prefix):].replace("script.py", "copy_filters_script.py")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(file.content)
        for name in list(sys.modules):
            if name.split(".")[0] == package or name.startswith((technical.namespace + "_filters", "copy_filters_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, directory)
        try:
            script = importlib.import_module("copy_filters_script")
            for module in (script, script.inventory, script.filters, script.runner):
                module.log = lambda *args: None
            yield script
        finally:
            sys.path.remove(directory)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


class PreviewHost:
    """The tool behind the browser preview: the page's own messages in, the tool's own replies out. Each ``step``
    is one idle moment of the window, so a run goes one template at a time and Stop can land between two."""

    def __init__(self, profile: Profile):
        self._loaded = loaded(profile, revit_views.project())
        script = self._loaded.__enter__()
        self.window = script.CopyFiltersWindow(script.revit.doc)
        package = layout.web_host_package(profile.config.technical)
        self.bridge = importlib.import_module(package + ".bridge").Bridge(self.window)

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def _take(self) -> list[dict]:
        sent, self.window.sent = self.window.sent, []
        return sent

    def message(self, text: str) -> list[dict]:
        reply = json.loads(self.bridge.dispatch_json(text))
        return self._take() + [reply]

    def step(self) -> list[dict]:
        if self.window.queue:
            self.window.queue.pop(0)()
        return self._take()
