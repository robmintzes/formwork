"""Open a generated web tool in a plain browser, on its demo data, for design review.

Usage:
    python tools/preview_tool.py array-along-path                  # the BIMxBert profile
    python tools/preview_tool.py array-along-path --profile quillmoor --port 8123

Inside Revit a tool page loads from two virtual hosts that only the web host maps. This
serves the same generated files on 127.0.0.1 and rewrites those two host names, and
nothing else. A refresh shows an edit: the files are generated again whenever a template
or the profile has changed.

A page that can do nothing without its Python gets it: the tool's real scripts, over a
stand-in for Revit with a made-up project (see HOSTS). A refresh starts the project over.
"""

from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib
import json
import mimetypes
from pathlib import Path
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from formwork_engine.adapters import layout, ported_tools, web_host  # noqa: E402
from formwork_engine.adapters.tool_port import ToolPort, render_tool  # noqa: E402
from formwork_engine.diagnostics import Diagnostics  # noqa: E402
from formwork_engine.profile import Profile, load_profile  # noqa: E402

# Only tools with a page of their own can be previewed.
TOOLS: dict[str, ToolPort] = {tool.surface: tool for tool in ported_tools.TOOLS if "tool.html" in dict(tool.files)}
ASSETS_PREFIX = "_assets/"
# Tools whose preview runs their Python: module.PreviewHost(profile) with message(text) and step(). What follows a "?" in the
# address is a second argument, for a tool with more than one project to open: tool.html?plan.
HOSTS: dict[str, str] = {"copy-filters": "tests.support.copy_filters", "inplace-to-loadable": "tests.support.inplace_to_loadable",
                         "replace-element": "tests.support.replace_element",
                         "renumber-along-path": "tests.support.renumber_along_path", "spline-to-arcs": "tests.support.spline_to_arcs",
                         "segment-slicer": "tests.support.segment_slicer", "grid-bubbles": "tests.support.grid_bubbles",
                         "crop-adjust": "tests.support.crop_adjust", "copy-scope-boxes": "tests.support.copy_scope_boxes",
                         "3d-by-workset": "tests.support.views_3d_worksets", "3d-by-scope-box": "tests.support.views_3d_boxes",
                         "material-legend": "tests.support.material_legend", "legend-labels": "tests.support.legend_labels", "type-mark-sync": "tests.support.type_mark_sync",
                         "materials-batch": "tests.support.materials_batch", "auto-tag": "tests.support.auto_tag",
                         "tag-doctor": "tests.support.tag_doctor", "sheet-export": "tests.support.sheet_export", "3d-by-selection": "tests.support.selection_3d", "curve-boolean": "tests.support.curve_boolean", "custom-spot-elevation": "tests.support.spot_elevation", "add-finish-levels": "tests.support.level_tools", "add-slab-levels": "tests.support.level_tools", "level-pair": "tests.support.level_tools", "own-grids-levels": "tests.support.own_grids"}
# Stands where WebView2 stands, so the page and its bridge can't tell the difference. The steps are
# the window's idle moments: slow enough to watch a run, and to stop it.
HOST_SCRIPT = """(function () {
  var listeners = [], line = Promise.resolve();
  function send(path, body) {
    line = line.then(function () { return fetch(path, {method: "POST", body: body}); })
      .then(function (reply) { return reply.json(); })
      .then(function (messages) {
        messages.forEach(function (message) { listeners.forEach(function (fn) { fn({data: message}); }); });
      });
  }
  window.chrome = window.chrome || {};
  window.chrome.webview = {
    addEventListener: function (name, fn) { listeners.push(fn); },
    postMessage: function (text) { send("/_host", text); }
  };
  setInterval(function () { send("/_host/step", ""); }, 700);
})();
"""


def load(profile_name: str) -> Profile:
    diagnostics = Diagnostics()
    profile = load_profile(ROOT / "profiles" / profile_name, diagnostics)
    if profile is None or diagnostics.has_errors:
        raise SystemExit("error: profile {} does not load: {}".format(profile_name, diagnostics.items))
    return profile


def site(profile: Profile, tool: ToolPort) -> dict[str, bytes]:
    """URL path (no leading slash) to content: the tool's folder, then the shared assets."""
    folder = tool.button_dir(profile) + "/"
    assets = layout.web_host_dir(profile.config.technical) + "/assets/"
    tool_host, assets_host = layout.web_host_names(profile.config.technical)
    pages: dict[str, bytes] = {}
    for files, prefix, base in (
        (render_tool(profile, tool).files, folder, ""),
        (web_host.render(profile).files, assets, ASSETS_PREFIX),
    ):
        for file in files:
            if file.path.startswith(prefix):
                pages[base + file.path[len(prefix):]] = file.content
    page = pages["tool.html"].decode("utf-8")
    # In the policy a host is a source; in a link it is an address.
    head, policy, rest = page.partition('http-equiv="Content-Security-Policy"')
    line, newline, rest = rest.partition("\n")
    line = line.replace(" https://" + assets_host, " 'self'").replace(" https://" + tool_host, " 'self'")
    rest = rest.replace("https://" + assets_host + "/", "/" + ASSETS_PREFIX)
    pages["tool.html"] = (head + policy + line + newline + rest).encode("utf-8")
    return pages


def newest_change(profile_name: str) -> float:
    folders = (ROOT / "formwork_engine" / "templates", ROOT / "profiles" / profile_name)
    return max(path.stat().st_mtime for folder in folders for path in folder.rglob("*"))


def with_host(pages: dict[str, bytes]) -> dict[str, bytes]:
    """The pages, with the script that takes WebView2's place loaded before the kit's bridge."""
    page = pages["tool.html"].decode("utf-8").replace("connect-src 'none'", "connect-src 'self'", 1)
    bridge = '<script src="/' + ASSETS_PREFIX + 'bridge.js"'
    page = page.replace(bridge, '<script src="/_preview.js"></script>' + bridge, 1)
    return {**pages, "tool.html": page.encode("utf-8"), "_preview.js": HOST_SCRIPT.encode("utf-8")}


def handler(profile_name: str, tool: ToolPort) -> type[BaseHTTPRequestHandler]:
    made: dict[float, dict[str, bytes]] = {}
    hosts: list = []                # the running Python of the page last opened
    one_at_a_time = threading.Lock()

    def pages() -> dict[str, bytes]:
        changed = newest_change(profile_name)
        if changed not in made:
            made.clear()
            found = site(load(profile_name), tool)
            made[changed] = with_host(found) if tool.surface in HOSTS else found
        return made[changed]

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - the base class names it
            text = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8")
            with one_at_a_time:         # a reload swaps the host, so look inside
                if not hosts:
                    self.send_error(404)
                    return
                messages = hosts[0].step() if self.path.endswith("/step") else hosts[0].message(text)
            self.reply(json.dumps(messages).encode("utf-8"), "application/json")

        def do_GET(self) -> None:  # noqa: N802 - the base class names it
            path, _, query = self.path.partition("?")
            path = path.lstrip("/") or "tool.html"
            content = pages().get(path)
            if content is None:
                self.send_error(404)
                return
            if path == "tool.html" and tool.surface in HOSTS:
                with one_at_a_time:
                    while hosts:
                        hosts.pop().close()
                    hosts.append(importlib.import_module(HOSTS[tool.surface]).PreviewHost(load(profile_name), *filter(None, [query])))
            self.reply(content, mimetypes.guess_type(path)[0] or "application/octet-stream")

        def reply(self, content: bytes, kind: str) -> None:
            self.send_response(200)
            self.send_header("Content-Type", kind + ("; charset=utf-8" if kind.startswith("text/") else ""))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *args: object) -> None:
            pass

    return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("tool", choices=sorted(TOOLS))
    parser.add_argument("--profile", default="bimxbert")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    load(args.profile)  # fail before opening a port
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler(args.profile, TOOLS[args.tool]))
    print("http://127.0.0.1:{}/tool.html  (Ctrl+C to stop)".format(server.server_port), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
