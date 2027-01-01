# SPDX-License-Identifier: MIT
"""What a firm's levels are called: the firm's file, the generated module, and a project's own record."""

from __future__ import annotations

import copy
import importlib
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest import mock

from formwork_engine.adapters import layout, web_host
from formwork_engine.config import LEVEL_STANDARDS, validate_config
from formwork_engine.diagnostics import Diagnostics
from tests.support import revit_storage
from tests.test_tool_ports import profile

REPO = Path(__file__).resolve().parents[1]
FIRM = {name: json.loads((REPO / "profiles" / name / "firm.json").read_text(encoding="utf-8")) for name in ("bimxbert", "quillmoor")}
BAD_NAMES = ("Finish", "{floor}", "{floor} -", "_{floor}.", "{floor} {floor} FFL", "{floor} FFL: new", "{floor} [FFL]", "{Floor} FFL", "{floor} FFL?", " {floor} FFL", "", 5, "{floor} " + "x" * 80, "{floor}\nFFL")
GOOD_NAMES = ("{floor} FFL", "FFL {floor}", "{floor}_finish", "Fertigfußboden {floor}", "{floor} 完成面", "{floor} TOS (HOST WALLS & DOORS)", "{floor}F")


class FirmFileTests(unittest.TestCase):
    def config(self, levels=None, **more):
        firm = copy.deepcopy(FIRM["bimxbert"])
        if levels is not None or more:
            firm["revit_standards"] = {**({"levels": levels} if levels is not None else {}), **more}
        self.diags = Diagnostics()
        return validate_config(firm, "firm.json", self.diags)

    def errors(self) -> list[tuple[str, str]]:
        return [(each.code, each.location) for each in self.diags.items if each.severity == "error"]

    def test_a_firm_that_doesnt_answer_gets_formworks_own(self) -> None:
        for levels in (None, {}, {"workset": "Shared Levels and Grids"}):
            self.assertEqual(self.config(levels).revit_standards.levels, LEVEL_STANDARDS)
        self.assertEqual(self.config({"slab_name": "{floor} SSL"}).revit_standards.levels, {**LEVEL_STANDARDS, "slab_name": "{floor} SSL"})

    def test_names_that_revit_and_the_tools_can_use(self) -> None:
        for name in GOOD_NAMES:
            self.assertEqual(self.config({"finish_name": name}).revit_standards.levels["finish_name"], name)
        for name in BAD_NAMES:
            with self.subTest(name):
                self.assertIsNone(self.config({"finish_name": name}))
                self.assertEqual({location for _, location in self.errors()}, {"firm.json#/revit_standards/levels/finish_name"})
        for key in ("finish_head", "slab_head", "distance_parameter", "workset"):
            self.assertIsNone(self.config({key: "a|b"}))
            self.assertEqual(self.config({key: "Höhe & more (new)"}).revit_standards.levels[key], "Höhe & more (new)")

    def test_two_levels_with_one_name(self) -> None:
        self.assertIsNone(self.config({"finish_name": "{floor} tos"}))
        self.assertEqual(self.errors(), [("config.level-names-alike", "firm.json#/revit_standards/levels/slab_name")])

    def test_a_field_that_nobody_knows(self) -> None:
        self.assertIsNone(self.config({"finish_nam": "{floor} FFL"}))
        self.assertIn("finish_name", self.diags.items[0].hint)
        self.assertIsNone(self.config(grids={}))
        self.assertIsNotNone(self.config({"x-note": 1}))

    def test_the_published_schema_says_the_same(self) -> None:
        schema = json.loads((REPO / "schemas" / "firm-config.v1.schema.json").read_text(encoding="utf-8"))
        fields = schema["properties"]["revit_standards"]["properties"]["levels"]["properties"]
        self.assertEqual({key: each["default"] for key, each in fields.items()}, LEVEL_STANDARDS)
        name, plain = [re.compile(schema["$defs"][key]["pattern"]) for key in ("level_name", "revit_name")]
        self.assertTrue(all(name.search(each) for each in GOOD_NAMES))
        self.assertEqual([each for each in BAD_NAMES if isinstance(each, str) and len(each) < 80 and name.search(each)], [" {floor} FFL", "{floor}\nFFL"], "but for spaces around and new lines, as in all texts there")
        self.assertTrue(plain.search("Finish Floor Offset") and not plain.search("a|b"))

    def test_the_wizard_shows_the_same(self) -> None:
        app = (REPO / "formwork_wizard" / "static" / "app.js").read_text(encoding="utf-8")
        shown = re.findall(r"^  \['(\w+)', '[^']*', '([^']*)', '[^']*'\],$", app.split("const LEVEL_FIELDS = [")[1].split("];")[0], re.MULTILINE)
        self.assertEqual(dict(shown), LEVEL_STANDARDS)

    def test_the_example_firm_has_its_own(self) -> None:
        self.assertEqual(profile("quillmoor").config.revit_standards.levels["finish_name"], "{floor} Finish")
        self.assertFalse(set(profile("quillmoor").config.revit_standards.levels.values()) & set(LEVEL_STANDARDS.values()))


class Generated(unittest.TestCase):
    """The generated module of a firm, on a stand-in for Revit."""
    FIRM = "bimxbert"

    def setUp(self) -> None:
        source = profile(self.FIRM)
        self.package = layout.web_host_package(source.config.technical)
        directory = tempfile.TemporaryDirectory(prefix="formwork-standards-")
        self.addCleanup(directory.cleanup)
        library = layout.web_host_dir(source.config.technical).rsplit("/", 1)[0] + "/"
        for file in web_host.render(source).files:
            if file.path.startswith(library) and file.path.endswith(("changes.py", "standards.py", "log.py", "__init__.py")):
                target = Path(directory.name, file.path[len(library):])
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(file.content)
        before = dict(sys.modules)
        self.addCleanup(lambda: (sys.modules.clear(), sys.modules.update(before)))
        for name in list(sys.modules):
            if name.split(".")[0] in (self.package, "Autodesk", "pyrevit", "System"):
                del sys.modules[name]
        sys.modules.update(revit_storage.modules())
        sys.path.insert(0, directory.name)
        self.addCleanup(sys.path.remove, directory.name)
        self.standards = importlib.import_module(self.package + ".standards")
        self.standards.log = lambda *_: None
        self.refused = importlib.import_module(self.package + ".changes").Refused
        self.doc, self.warnings = revit_storage.Document(), []


class ProjectTests(Generated):
    def keep(self, doc=None, replaces=False, **values):
        return self.standards.write(doc or self.doc, {**self.standards.FIRM, **values}, self.warnings, replaces)

    def raw(self, text, doc=None):
        """A record as another version of this tool, or nobody, would write it."""
        doc = doc or self.doc
        doc.stored.clear()
        self.keep(doc)
        next(iter(doc.stored[-1].entities.values())).values["text"] = text

    def test_a_project_without_a_record_follows_the_firm(self) -> None:
        found = self.standards.read(self.doc)
        self.assertEqual((found.values, found.own, found.trouble, found["workset"]), (LEVEL_STANDARDS, set(), "", "Shared Levels and Grids"))
        self.assertEqual((self.doc.stored, revit_storage.Schema.registered), ([], {}), "reading leaves nothing in a project")
        self.doc.stored.append(revit_storage.DataStorage(self.doc))
        self.assertEqual((self.standards.read(self.doc).own, self.standards.read(self.doc).trouble), (set(), ""), "a record of another add-in is none")
        self.assertEqual((self.keep(workset="Ours").own, self.standards.read(self.doc)["workset"], len(self.doc.stored)), ({"workset"}, "Ours", 2))

    def test_a_project_keeps_what_differs(self) -> None:
        made = self.keep(slab_name=" {floor} SSL ", workset="Équipe: no" [:6])
        self.assertEqual((made["slab_name"], made["workset"], made["finish_name"], made.own), ("{floor} SSL", "Équipe", "{floor} FFL", {"slab_name", "workset"}))
        self.assertEqual(self.doc.steps, ["Names for this project"])
        self.standards.FIRM["finish_name"] = "{floor} Finish"
        self.assertEqual(self.standards.read(self.doc)["finish_name"], "{floor} Finish", "the firm changes the rest for this project, too")

    def test_it_is_changed_and_not_added_to(self) -> None:
        self.keep(slab_name="{floor} SSL")
        self.assertEqual(self.keep(finish_name="{floor} F").own, {"finish_name"}, "and what is the firm's again isn't kept")
        self.assertEqual((len(self.doc.stored), self.keep().own), (1, set()))

    def test_what_cant_be_an_answer_is_refused(self) -> None:
        for name in BAD_NAMES:
            if name != " {floor} FFL":
                with self.subTest(name), self.assertRaises(self.refused):
                    self.keep(finish_name=name)
        for values, why in (({"finish_name": "{floor} tos"}, "Both levels of a floor would get the same name."), ({"workset": " "}, "This can't be empty."), ({"workset": "a:b|"}, "Revit doesn't allow this in a name: : |"),
                            ({"finish_name": "Finish"}, "This needs {floor} once, where the name of the floor goes."), ({"slab_head": "x" * 81}, "This is longer than 80 characters.")):
            with self.assertRaises(self.refused) as reason:
                self.keep(**values)
            self.assertEqual(str(reason.exception), why)
        self.assertEqual(self.doc.stored, [])
        for name in GOOD_NAMES:
            self.assertEqual(self.standards.problem("finish_name", name), "")

    def test_a_record_that_cant_be_used(self) -> None:
        for text in ("", "{", "[]", "{}", '{"version": 1}', '{"version": "1", "changed": 5}', '{"version": 1, "changed": 5, "levels": []}', '{"version": 1, "levels": {"workset": "Ours"}}'):
            self.raw(text)
            found = self.standards.read(self.doc)
            self.assertEqual((found.values, found.own, found.trouble), (LEVEL_STANDARDS, set(), "This project has names of its own, but they can't be read. The ones of BIMxBert are used."))
        self.raw('{"version": 1, "changed": 5, "levels": {"slab_name": "{floor}", "workset": "Ours", "odd": "x", "slab_head": 7}}')
        found = self.standards.read(self.doc)
        self.assertEqual((found.own, found.trouble), ({"workset"}, "2 of this project's own names can't be used, so they are the one of BIMxBert."), "each that can be used is")
        self.raw('{"version": 1, "changed": 5, "levels": {"slab_name": "{floor}"}}')
        self.assertEqual(self.standards.read(self.doc).trouble, "1 of this project's own names can't be used, so it is the one of BIMxBert.")
        self.raw('{"version": 1, "changed": 5, "levels": {"slab_name": "{floor} ffl"}}')
        self.assertRegex(self.standards.read(self.doc).trouble, "don't go together")

    def test_what_cant_be_read_is_only_replaced_on_purpose(self) -> None:
        self.raw("?")
        with self.assertRaisesRegex(self.refused, "can't be read. Save them anew"):
            self.keep(workset="Mine")
        self.assertEqual(next(iter(self.doc.stored[0].entities.values())).values["text"], "?")
        self.assertEqual((self.keep(replaces=True, workset="Mine").own, len(self.doc.stored)), ({"workset"}, 1))

    def test_a_schema_that_isnt_ours(self) -> None:
        """Another add-in can have taken the id for something else."""
        self.keep(workset="Ours")
        revit_storage.Schema.registered[self.standards.SCHEMA].fields = ["other"]
        self.assertRegex(self.standards.read(self.doc).trouble, "can't be read")

    def test_a_record_of_a_newer_version_is_left_alone(self) -> None:
        text = '{"version": 2, "changed": 5, "levels": {"workset": "Ours"}}'
        self.raw(text)
        self.assertRegex(self.standards.read(self.doc).trouble, "a newer version of this toolbar has saved")
        with self.assertRaisesRegex(self.refused, "so this one can't change them"):
            self.keep(workset="Mine")
        self.assertEqual(next(iter(self.doc.stored[0].entities.values())).values["text"], text)
        for text in ('{"version": 2, "names": {}}', '{"version": 3, "changed": "2030-01-01", "levels": "all"}'):
            self.raw(text)
            self.assertRegex(self.standards.read(self.doc).trouble, "a newer version", "whatever else is in it")
            with self.assertRaisesRegex(self.refused, "so this one can't change them"):
                self.keep(workset="Mine", replaces=True)

    def test_what_a_project_has_said_stays(self) -> None:
        """The toolbar of another firm can write, too. What it takes for granted can be an answer of this project."""
        self.keep(finish_name="{floor} Finish")
        ours = dict(self.standards.FIRM)
        self.standards.FIRM.update(finish_name="{floor} Finish", slab_name="{floor} Slab")
        found = self.standards.read(self.doc)
        self.standards.write(self.doc, dict(found.values, distance_parameter="Topping"), self.warnings)
        self.standards.FIRM.update(ours)
        found = self.standards.read(self.doc)
        self.assertEqual((found["finish_name"], found["distance_parameter"], found["slab_name"]), ("{floor} Finish", "Topping", "{floor} TOS"))

    def test_two_records_after_synchronizing(self) -> None:
        self.keep(workset="First")
        second = revit_storage.Document()
        with mock.patch.object(self.standards.time, "time", lambda: 9999999999):
            self.keep(second, workset="Second")
        second.stored[0].UniqueId = "another"
        self.doc.stored.insert(0, second.stored[0])
        self.assertEqual(self.standards.read(self.doc)["workset"], "Second", "the one that was written last")
        self.assertEqual((self.keep(workset="Third")["workset"], self.standards.read(self.doc)["workset"]), ("Third", "Third"), "also when the clock of this computer is behind")

    def test_somebody_else_has_it(self) -> None:
        self.doc.IsWorkshared = True
        self.keep(workset="Ours")
        self.doc.held = {self.doc.stored[0].Id: "jdoe"}
        with self.assertRaisesRegex(self.refused, "^jdoe is changing the names for this project"):
            self.keep(workset="Mine")
        self.doc.held, self.doc.newer = {}, {self.doc.stored[0].Id}
        with self.assertRaisesRegex(self.refused, "Reload Latest"):
            self.keep(workset="Mine")
        self.doc.newer = set()
        self.assertEqual((self.standards.read(self.doc)["workset"], self.keep(workset="Mine")["workset"]), ("Ours", "Mine"))

    def test_a_detached_project(self) -> None:
        self.doc.IsWorkshared = True
        self.keep(workset="Ours")
        self.doc.IsDetached = True
        self.assertEqual(self.keep(workset="Mine")["workset"], "Mine", "there is no central model to ask")

    def test_nothing_is_kept_when_revit_doesnt(self) -> None:
        self.doc.refuses = True
        with self.assertRaises(self.refused):
            self.keep(workset="Mine")
        self.assertEqual((self.doc.stored, self.doc.steps), ([], []))
        self.doc.refuses = False
        real = self.standards.json.dumps
        with mock.patch.object(self.standards.json, "dumps", lambda what, **more: real(dict(what, levels={}), **more)), self.assertRaisesRegex(self.refused, "did not keep"):
            self.keep(workset="Mine")
        self.assertEqual((self.doc.stored, self.doc.steps), ([], []), "it is read again before the step is closed")


class OtherFirmTests(Generated):
    FIRM = "quillmoor"

    def test_a_firm_that_has_answered(self) -> None:
        self.assertEqual(self.standards.read(self.doc).values, FIRM["quillmoor"]["revit_standards"]["levels"])
        made = self.standards.write(self.doc, {**self.standards.FIRM, "finish_name": "{floor} FFL"}, self.warnings)
        self.assertEqual((made["finish_name"], made["slab_name"], made.own), ("{floor} FFL", "{floor} Slab", {"finish_name"}))
        next(iter(self.doc.stored[0].entities.values())).values["text"] = "?"
        self.assertRegex(self.standards.read(self.doc).trouble, "The ones of Quillmoor are used")

    def test_letters_that_arent_ascii(self) -> None:
        source = profile("quillmoor")
        with mock.patch.dict(source.config.revit_standards.levels, {"finish_name": "{floor} \"Fu\u00dfboden\" \u5b8c"}):
            found = web_host._package_module(source, "standards.py")
        self.assertTrue(found.isascii())
        values = {}
        exec(found.split("FIRM = ")[1].split("\n}\n")[0].join(("FIRM = ", "\n}\n")), values)
        self.assertEqual(values["FIRM"]["finish_name"], "{floor} \"Fu\u00dfboden\" \u5b8c")


if __name__ == "__main__":
    unittest.main()
