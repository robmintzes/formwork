"""Tools under a license of their own: they carry it, credit it, and keep it to themselves."""

from __future__ import annotations

from pathlib import Path
import re
import unittest

from formwork_engine.adapters import common, web_host
from formwork_engine.adapters.ported_tools import TOOLS
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.config import SURFACE_REQUIRES, SURFACES
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.profile import load_profile

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "formwork_engine/templates"
LICENSED = [tool for tool in TOOLS if tool.origin]


def profile(name="bimxbert"):
    diags = Diagnostics()
    loaded = load_profile(ROOT / "profiles" / name, diags)
    assert loaded is not None and not diags.has_errors
    return loaded


def notices(loaded):
    return next(f.content.decode("utf-8") for f in common.render(loaded).files if f.path == "THIRD_PARTY_NOTICES.md")


class ToolLicenseTests(unittest.TestCase):
    def test_the_license_reaches_every_file_and_the_generated_folder(self):
        self.assertTrue(LICENSED)
        for tool in LICENSED:
            mark = "SPDX-License-Identifier: " + tool.origin.license_id
            for path in (TEMPLATES / tool.templates).iterdir():
                with self.subTest(tool=tool.surface, template=path.name):
                    text = path.read_text(encoding="utf-8")
                    self.assertIn(tool.origin.license_id if path.name == "LICENSE.md" else mark, text[:400])
            for name in ("bimxbert", "quillmoor"):
                with self.subTest(tool=tool.surface, profile=name):
                    loaded = profile(name)
                    folder = tool.button_dir(loaded) + "/"
                    files = {f.path[len(folder):]: f.content for f in render_tool(loaded, tool).files if f.path.startswith(folder)}
                    self.assertIn(b"GNU GENERAL PUBLIC LICENSE", files["LICENSE.txt"])
                    self.assertGreater(len(files["LICENSE.txt"]), 30000)  # the whole text, not a pointer to it
                    notice = files["NOTICE.txt"].decode("utf-8")
                    for part in (tool.origin.author, tool.origin.url, tool.origin.revision, tool.origin.changes, tool.origin.license_id):
                        self.assertIn(part, notice)
                    for file, content in files.items():
                        if file.endswith((".py", ".js", ".css", ".html", ".xaml")):
                            self.assertIn(mark, content.decode("utf-8")[:400], file)

    def test_the_author_is_credited_where_people_look(self):
        for tool in LICENSED:
            with self.subTest(tool=tool.surface):
                first = tool.origin.author.split(" and ")[0]
                self.assertIn(first, tool.tooltip)
                self.assertIn(first, (TEMPLATES / tool.templates / "doc.md.tmpl").read_text(encoding="utf-8"))

    def test_nothing_under_mit_is_built_from_a_licensed_tool(self):
        # The line that keeps the rest of Formwork MIT: no other template, and no part of the kit, uses one.
        for tool in LICENSED:
            own = TEMPLATES / tool.templates
            modules = [target.replace("{ns}", "").rsplit(".", 1)[0] for target, _ in tool.files if target.startswith("{ns}")]
            for path in TEMPLATES.rglob("*"):
                if path.is_dir() or own in path.parents or any(TEMPLATES / other.templates in path.parents for other in LICENSED):
                    continue
                try:
                    text = path.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    continue
                self.assertNotIn("SPDX-License-Identifier: GPL", text, path)
                for module in modules:
                    self.assertNotRegex(text, r"(import|from) .*" + re.escape(module), path)
        for file in web_host.render(profile()).files:
            self.assertNotIn(b"SPDX-License-Identifier: GPL", file.content)

    def test_notices_name_only_the_tools_a_firm_turned_on(self):
        with_tools, without = notices(profile("bimxbert")), notices(profile("quillmoor"))
        for tool in LICENSED:
            if tool.surface in profile("bimxbert").config.surfaces:
                self.assertIn("| {} | {} |".format(tool.title, tool.origin.license_id), with_tools)
            self.assertNotIn(tool.surface, profile("quillmoor").config.surfaces)  # the other profile stays all MIT
        self.assertIn("Every generated tool is under the foundation's license.", without)
        self.assertNotIn("GPL", without)

    def test_every_port_is_a_registered_surface(self):
        for tool in TOOLS:
            self.assertIn(tool.surface, SURFACES)
            self.assertIn("pyrevit-sample", SURFACE_REQUIRES[tool.surface])
            self.assertIn("live Revit", tool.live_gate)

    def test_the_wizard_offers_every_surface(self):
        wizard = (ROOT / "formwork_wizard/static/app.js").read_text(encoding="utf-8")
        listed = wizard[wizard.index("const SURFACES = ["):]
        self.assertEqual(re.findall(r"^  \['([a-z-]+)',", listed[:listed.index("];")], re.M), list(SURFACES))


if __name__ == "__main__":
    unittest.main()
