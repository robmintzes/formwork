"""Open a generated web tool in a plain browser, on its demo data, for design review.

Usage:
    python tools/preview_tool.py array-along-path                  # the BIMxBert profile
    python tools/preview_tool.py array-along-path --profile quillmoor --port 8123

Inside Revit a tool page loads from two virtual hosts that only the web host maps. This
serves the same generated files on 127.0.0.1 and rewrites those two host names, and
nothing else. A refresh shows an edit: the files are generated again whenever a template
or the profile has changed.
"""

from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import mimetypes
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from formwork_engine.adapters import layout, ported_tools, web_host  # noqa: E402
from formwork_engine.adapters.tool_port import ToolPort, render_tool  # noqa: E402
from formwork_engine.diagnostics import Diagnostics  # noqa: E402
from formwork_engine.profile import Profile, load_profile  # noqa: E402

# Only tools with a page of their own can be previewed.
TOOLS: dict[str, ToolPort] = {tool.surface: tool for tool in ported_tools.TOOLS if "tool.html" in dict(tool.files)}
ASSETS_PREFIX = "_assets/"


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


def handler(profile_name: str, tool: ToolPort) -> type[BaseHTTPRequestHandler]:
    made: dict[float, dict[str, bytes]] = {}

    def pages() -> dict[str, bytes]:
        changed = newest_change(profile_name)
        if changed not in made:
            made.clear()
            made[changed] = site(load(profile_name), tool)
        return made[changed]

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - the base class names it
            path = self.path.split("?", 1)[0].lstrip("/") or "tool.html"
            content = pages().get(path)
            if content is None:
                self.send_error(404)
                return
            kind = mimetypes.guess_type(path)[0] or "application/octet-stream"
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
