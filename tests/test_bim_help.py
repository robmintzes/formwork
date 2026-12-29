# SPDX-License-Identifier: MIT
"""BIM Help: what a firm can set, what the button offers and opens, and what it says when Windows can't."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
import re
import shutil
import tempfile
import types
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from formwork_engine import config
from formwork_engine.adapters import layout
from formwork_engine.adapters.bim_help import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.profile import load_profile
from tests.test_tool_ports import profile

ROOT = Path(__file__).resolve().parents[1]
MAIL, FORM = "bim.help@quillmoor.example", "https://support.quillmoor.example/ideas"
GOOD = ("a@b.co", "bim.help@quillmoor.example", "BIM-help+revit@mail.firm.com", "o_k@x-y.io")
BAD = ("bim.help", "@firm.com", "a@firm", "a b@firm.com", "a@firm.com?cc=b@firm.com", "a@firm.com,b@firm.com", "a@b@firm.com", "mailto:a@firm.com", "a@firm.com\r\nBcc: b", "a&b@firm.com", "\"a\"@firm.com",
       "a@firm.", "a%0a@firm.com", "a#b@firm.com", "a@firm.com#x", "a\\b@firm.com", "a/b@firm.com", "a@fi/rm.com", "a@firm..com", "ü@firm.com")


class SettingsTests(unittest.TestCase):
    def load(self, **links):
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder, "firm")
            shutil.copytree(ROOT / "profiles/quillmoor", copy)
            path = copy / "firm.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            for name in ("help_email", "suggestions"):
                data["identity"]["links"].pop(name)
            data["identity"]["links"].update(links)
            path.write_text(json.dumps(data), encoding="utf-8")
            found = Diagnostics()
            return load_profile(copy, found), [item.location.split("#")[-1] for item in found.items if item.severity == "error"]

    def test_both_are_optional(self):
        loaded, errors = self.load()
        self.assertEqual((errors, loaded.config.identity.help_email, loaded.config.identity.suggestions_url), ([], None, None))
        loaded, errors = self.load(help_email=MAIL, suggestions=FORM)
        self.assertEqual((errors, loaded.config.identity.help_email, loaded.config.identity.suggestions_url), ([], MAIL, FORM))

    def test_what_is_no_address(self):
        for address in GOOD:
            self.assertEqual(self.load(help_email=address)[1], [], address)
        for address in BAD:
            self.assertEqual(self.load(help_email=address)[1], ["/identity/links/help_email"], address)
        self.assertEqual(self.load(suggestions="http://firm.com")[1], ["/identity/links/suggestions"])

    def test_the_schema_says_the_same(self):
        links = json.loads((ROOT / "schemas/firm-config.v1.schema.json").read_text(encoding="utf-8"))["properties"]
        pattern = links["identity"]["properties"]["links"]["properties"]["help_email"]["pattern"]
        self.assertEqual(pattern, config.EMAIL.pattern)
        self.assertEqual([bool(re.search(pattern, address)) for address in GOOD + BAD], [True] * len(GOOD) + [False] * len(BAD))


class ButtonCase(unittest.TestCase):
    def script(self, doc=None, opens=True, choice=None, email=MAIL, suggestions=FORM):
        """The generated script, with what it opened, what it asked and what it said."""
        loaded = profile("quillmoor")
        identity = dataclasses.replace(loaded.config.identity, help_email=email, suggestions_url=suggestions)
        loaded = dataclasses.replace(loaded, config=dataclasses.replace(loaded.config, identity=identity))
        files = {file.path.rsplit("/", 1)[-1]: file.content for file in render_tool(loaded, TOOL).files}
        self.opened, self.asked, self.said = [], [], []
        dialogs = types.ModuleType("chooser_dialog")

        def ask(options, title, heading, **more):
            self.asked.append([key for key, _, _ in options])
            return choice
        dialogs.ChooserDialog = types.SimpleNamespace(ask=ask)
        package, pyrevit = layout.ui_kit_package(loaded.config.technical), types.ModuleType("pyrevit")
        pyrevit.forms = types.SimpleNamespace(alert=lambda text, title: self.said.append(text))
        pyrevit.revit = types.SimpleNamespace(doc=doc)
        self.logged = []
        pyrevit.script = types.SimpleNamespace(get_logger=lambda: types.SimpleNamespace(debug=self.logged.append))
        stubs = {package: types.ModuleType(package), package + ".chooser_dialog": dialogs, "pyrevit": pyrevit}
        made = types.ModuleType("bim_help_script")
        with mock.patch.dict("sys.modules", stubs):
            exec(compile(files["script.py"], "script.py", "exec"), made.__dict__)

        def browser(address):
            self.opened.append(address)
            if opens is None:
                raise OSError("No application is associated with it.")
            return opens
        made.webbrowser = types.SimpleNamespace(open=browser)
        return made

    def press(self, **how):
        self.script(**how).main()

    def project(self, title="Harbor & Library", view="Level 1 - Möbel?"):
        return types.SimpleNamespace(Title=title, ActiveView=types.SimpleNamespace(Name=view) if view else None)


class ButtonTests(ButtonCase):
    def test_the_mail_has_the_names_in_it(self):
        self.press(doc=self.project(), choice="email")
        parts = urlsplit(self.opened[0])
        self.assertEqual((self.asked, parts.scheme, parts.path), ([["email", "support", "suggest"]], "mailto", MAIL))
        self.assertEqual(parse_qs(parts.query), {"subject": ["BIM Help"], "body": ["\r\n\r\nProject: Harbor & Library\r\nView: Level 1 - Möbel?"]})
        self.assertTrue(self.opened[0].isascii())
        self.assertEqual(self.said, [])

    def test_without_a_project_or_a_view(self):
        self.press(choice="email")
        self.assertEqual(parse_qs(urlsplit(self.opened[0]).query)["body"], ["\r\n"[:0] + "\r\n"])
        self.press(doc=self.project(view=None), choice="email")
        self.assertIn("Library", self.opened[0])
        self.assertNotIn("View", self.opened[0])

    def test_names_that_cannot_be_read_or_are_very_long(self):
        class Broken:
            Title = "Tower"

            @property
            def ActiveView(self):
                raise RuntimeError("Not now.")
        self.press(doc=Broken(), choice="email")
        self.assertEqual((parse_qs(urlsplit(self.opened[0]).query)["body"], len(self.logged)), (["\r\n\r\nProject: Tower"], 1))
        self.press(doc=self.project("名" * 400, "層" * 101), choice="email")
        self.assertEqual(parse_qs(urlsplit(self.opened[0]).query)["body"], ["\r\n\r\nProject: " + "名" * 100 + "...\r\nView: " + "層" * 100 + "..."])
        self.assertLess(len(self.opened[0]), 2000)

    def test_the_pages(self):
        for choice, address in (("support", "https://support.quillmoor.example/design-technology"), ("suggest", FORM), (None, None)):
            self.press(doc=self.project(), choice=choice)
            self.assertEqual((self.opened, self.said), ([address] if address else [], []))

    def test_only_what_the_firm_has(self):
        for how, keys in ((dict(email=None), ["support", "suggest"]), (dict(suggestions=None), ["email", "support"])):
            self.press(choice=None, **how)
            self.assertEqual((self.asked, self.opened), ([keys], []))
        self.press(email=None, suggestions=None)
        self.assertEqual((self.asked, self.opened), ([], ["https://support.quillmoor.example/design-technology"]), "one is nothing to choose from")

    def test_when_opening_it_fails(self):
        self.press(choice="support", opens=None)
        self.assertEqual((self.said, len(self.logged)), (["Windows could not open your browser. Go to https://support.quillmoor.example/design-technology."], 1))

    def test_when_windows_cannot_open_it(self):
        self.press(choice="email", opens=False)
        self.assertEqual(self.said, [f"Windows could not open a mail. Go to {MAIL}."])
        self.press(choice="suggest", opens=False)
        self.assertEqual(self.said, [f"Windows could not open your browser. Go to {FORM}."])


if __name__ == "__main__":
    unittest.main()
