"""Tools under a license of their own: they carry it, credit it, and keep it to themselves."""

from __future__ import annotations

from pathlib import Path
import re
import unittest

from formwork_engine.adapters import common, render_all
from formwork_engine.adapters.ported_tools import TOOLS
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.config import SURFACE_REQUIRES, SURFACES
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.profile import load_profile

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "formwork_engine/templates"
LICENSED = [tool for tool in TOOLS if tool.origin]
GPL_MARKS = (b"SPDX-License-Identifier: GPL", b"GNU GENERAL PUBLIC LICENSE")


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
            sources = [path for path in (TEMPLATES / tool.templates).rglob("*") if path.is_file()]
            self.assertIn("LICENSE.md", [path.name for path in sources])
            for path in sources:
                with self.subTest(tool=tool.surface, template=path.name):
                    self.assertIn(mark, path.read_text(encoding="utf-8")[:400])
            for name in ("bimxbert", "quillmoor"):
                with self.subTest(tool=tool.surface, profile=name):
                    loaded = profile(name)
                    folder = tool.button_dir(loaded) + "/"
                    files = {f.path[len(folder):]: f.content for f in render_tool(loaded, tool).files if f.path.startswith(folder)}
                    self.assertIn(b"GNU GENERAL PUBLIC LICENSE", files["LICENSE.txt"])
                    self.assertGreater(len(files["LICENSE.txt"]), 30000)  # the whole text, not a pointer to it
                    notice = files["NOTICE.txt"].decode("utf-8")
                    for part in (tool.origin.work, tool.origin.author, tool.origin.url, tool.origin.revision, tool.origin.changes, tool.origin.license_id):
                        self.assertIn(part, notice)
                    for file, content in files.items():
                        if file.endswith((".py", ".js", ".css", ".html", ".xaml")):
                            self.assertIn(mark, content.decode("utf-8")[:400], file)

    def test_the_author_is_credited_where_people_look(self):
        for tool in LICENSED:
            with self.subTest(tool=tool.surface):
                first = tool.origin.author.split(" and ")[0]
                self.assertIn(first, tool.tooltip)
                self.assertIn(first, (TEMPLATES / tool.templates / (tool.documents[1] + ".tmpl")).read_text(encoding="utf-8"))

    def test_nothing_under_mit_is_built_from_a_licensed_tool(self):
        # The line that keeps the rest of Formwork MIT: no other source file carries a licensed tool's
        # mark or imports its modules. Adapters describe tools and hold none of their code.
        folders = [TEMPLATES / tool.templates for tool in LICENSED]
        modules = []
        for tool in LICENSED:
            for target, _ in tool.files:
                if target.endswith(".py") and target != "script.py":
                    # Without the prefix a module could not be told apart from anyone else's here.
                    self.assertRegex(target, r"^\{ns\}_\w+\.py$", tool.surface)
                    modules.append(target[len("{ns}"):-len(".py")])
        imports = re.compile(r"^\s*(?:import|from)\s+\S*(?:" + "|".join(map(re.escape, modules)) + r")\b", re.M) if modules else None
        checked = 0
        for package in ("formwork_engine", "formwork_cli", "formwork_wizard", "tools", "validators", "servers", "extensions"):
            for path in (ROOT / package).rglob("*"):
                if not path.is_file() or path.suffix not in {".py", ".tmpl", ".js", ".css", ".html", ".xaml", ".cs", ".md", ".ts"}:
                    continue
                if any(folder in path.parents for folder in folders):
                    continue
                checked += 1
                content = path.read_bytes()
                for mark in GPL_MARKS:
                    self.assertNotIn(mark, content, path)
                if imports:
                    self.assertIsNone(imports.search(content.decode("utf-8", "replace")), path)
        self.assertGreater(checked, 100)

    def test_a_workspace_holds_licensed_files_only_where_they_belong(self):
        for name in ("bimxbert", "quillmoor"):
            loaded = profile(name)
            allowed = []
            for tool in LICENSED:
                if tool.surface in loaded.config.surfaces:
                    allowed += [tool.button_dir(loaded) + "/", "docs/toolbar/tools/{}.md".format(tool.surface), "docs/toolbar/spec.d/{}.md".format(tool.surface)]
            marked = [f.path for f in render_all(loaded).files if any(mark in f.content for mark in GPL_MARKS)]
            with self.subTest(profile=name):
                self.assertEqual([path for path in marked if not path.startswith(tuple(allowed) or ("//",))], [])
                self.assertEqual(bool(marked), bool(allowed))
        self.assertFalse(allowed)  # the second profile turns none on, so it stays all MIT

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
        self.assertEqual(re.findall(r"^  \['([a-z0-9-]+)',", listed[:listed.index("];")], re.M), list(SURFACES))


if __name__ == "__main__":
    unittest.main()
