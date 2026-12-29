"""Materials Batch without its page: what it reads, what the window may do, and what a run leaves in the project and in the library.

The tool's real Python over a stand-in for Revit and one for Excel (tests/support/revit_materials.py and workbooks.py). It is no evidence
about either of them.
"""

from __future__ import annotations

from pathlib import Path
import re
import sys
import time
import unittest
from unittest import mock

from tests.support import materials_batch as support, revit_materials as revit, workbooks
from tests.test_tool_ports import PROFILES, profile

NONE = revit.NONE


class ToolCase(unittest.TestCase):
    """``open()`` opens the tool on the small project and its library. ``self.call`` does what the page does, and keeps the state."""

    def tool(self, doc=None, standards=None):
        self.doc = doc or revit.project()
        loaded = support.loaded(profile(PROFILES[0]), self.doc, standards=standards)
        self.script = loaded.__enter__()
        self.addCleanup(loaded.__exit__, None, None, None)
        self.folder = self.script.folder
        self.doc.PathName = str(self.folder / "Harbor Library.rvt")
        self.window = self.script.MaterialsBatchWindow(self.doc)
        self.module = {name: sys.modules[self.script.excel.__name__.replace("excel", name)] for name in ("source", "library", "run", "review", "control")}

    def open(self, rows=None, doc=None, standards=None, path=None, **more):
        self.tool(doc, standards)
        self.path = support.save_library(self.folder / (path or "Finishes.xlsx"), rows, **more)
        self.pick(self.path)
        return self.call("choose_library")

    def pick(self, *paths):
        waiting = [str(path) if path else None for path in paths]
        self.script.forms.pick_file = lambda **asked: waiting.pop(0)

    def call(self, name, *args, **more):
        self.state = getattr(self.window, name)(*args, **more)
        return self.state

    def forget(self):
        """Take every edit back, without reading anything again."""
        self.state = self.window.control.change(lambda now: (now.forget_edits(), now.lay_over())[:0])

    def refused(self, name, *args, **more):
        with self.assertRaises(ValueError) as caught:
            getattr(self.window, name)(*args, **more)
        return str(caught.exception)

    def apply(self):
        self.call("apply", self.state["revision"])
        return self.state["done"]

    def row(self, key, state=None):
        return next(row for row in (state or self.state)["rows"] if row["key"] == key)

    def statuses(self):
        return {row["key"]: row["status"] for row in self.state["rows"]}

    def material(self, name):
        return next((each for each in self.doc.all() if isinstance(each, revit.Material) and each._name == name), None)

    def names(self):
        return sorted(each._name for each in self.doc.all() if isinstance(each, revit.Material))

    def in_library(self, path=None):
        """{Mark or Name: its row} as the file has it."""
        grid = workbooks.sheets_of(self.module["source"], path or self.path)["Materials"]
        return {line[0] or line[1]: line + [""] * (16 - len(line)) for line in grid[1:]}

    def beside(self):
        """The files there, without what is random in the name of a working file."""
        return sorted(re.sub("-[0-9a-f]{8}[.]", ".", path.name) for path in self.folder.iterdir())

    def working_file(self, what):
        return next(path for path in self.folder.iterdir() if f".materialsbatch-{what}-" in path.name)

    def project_changes(self):
        """The user comes back to the window after something has changed in the project."""
        self.window.control.project_is_old = True
        return self.call("look_again")

    def problem(self, key):
        return self.row(key)["problems"][0]["text"]

    def leftovers(self):
        return [row["is"] for row in self.state["rows"] if row["leftover"]]

    def steps(self):
        """What the Undo list has."""
        return [event for event in self.doc.events if event.startswith("one step")]

    def rewrite(self, key, column, value):
        """Somebody changes a cell in Excel."""
        sheets = workbooks.sheets_of(self.module["source"], self.path)
        next(line for line in sheets["Materials"] if line[0] == key)[column] = value
        workbooks.save(self.path, [(name, lines, "veryHidden") if name.startswith("_") else (name, lines) for name, lines in sheets.items()])


ONE = [support.ROWS[0], ["WD-02", "Walnut, oiled", "", "Any", *support.look("Wood grain [Model]", "0,0,0", shading="96,66,48")]]
TWO = [*ONE, ["CP-01", "Carpet tile", "", "", *support.look(cut="Concrete", cut_color="60,60,60", shading="88,96,110")]]


class FirstRunTests(ToolCase):
    def test_a_run_changes_the_project_and_the_library_together(self):
        self.open()
        self.assertEqual(self.statuses(), {
            "WD-01": "up_to_date", "WD-02": "update", "CP-01": "update", "ST-01": "update", "TL-01": "create", "GL-01": "attention", "MT-01": "attention",
            "name:sealant, clear": "create", "model:" + self.doc.made[4].UniqueId: "keep", "model:" + self.doc.made[5].UniqueId: "keep"})
        self.assertEqual((self.state["primary"], self.state["does"]), ({"label": "Apply to 5 materials", "enabled": True}, ["2 new", "3 changed"]))
        done = self.apply()
        self.assertEqual((done["status"], done["summary"], done["held"], done["skipped"]), ("success", "5 materials changed in the project. Finishes.xlsx is saved", 2, []))
        self.assertEqual(self.names(), sorted(["Default", "Glass", "_CP-01_Carpet tile", "_PT-07_Paint, sage", "_PT-08_Paint, rust", "_ST-01_Limestone, honed",
                                               "_Sealant, clear", "_TL-01_Porcelain tile", "_WD-01_Oak, white", "_WD-02_Walnut, oiled"]))
        tile, walnut = self.material("_TL-01_Porcelain tile"), self.material("_WD-02_Walnut, oiled")
        self.assertEqual(tile.values, {"ALL_MODEL_MARK": "TL-01", "ALL_MODEL_INSTANCE_COMMENTS": "12 x 24, stacked"})
        self.assertEqual(self.doc.GetElement(tile.SurfaceForegroundPatternId)._name, "Tile 12x24")
        self.assertEqual((tile.Color.numbers, tile.SurfaceForegroundPatternColor.numbers), ((196, 200, 202), (150, 150, 150)))
        self.assertIs(walnut, self.doc.made[1], "the same material, with another name")
        self.assertEqual(walnut.Color.numbers, (96, 66, 48))
        self.assertEqual(self.material("_ST-01_Limestone, honed").values["ALL_MODEL_MARK"], "ST-01", "somebody had cleared it")
        self.assertEqual(self.steps(), ["one step: Materials Batch"])
        self.assertEqual([status for key, status in self.statuses().items() if not key.startswith(("GL", "MT", "model"))], ["up_to_date"] * 6)
        self.assertEqual((self.state["primary"]["enabled"], self.beside()), (False, ["Finishes.xlsx"]))
        self.assertEqual(self.in_library()["TL-01"][3], "", "the user's own columns stay")
        self.assertIn("Suppliers", workbooks.sheets_of(self.module["source"], self.path))

    def test_nothing_else_in_the_project_changes(self):
        self.open(ONE)
        before = {each._name: dict(each.__dict__) for each in self.doc.made}
        self.apply()
        for each in self.doc.made:
            if each is not self.doc.made[1]:
                self.assertEqual(each.__dict__, before[each._name])

    def test_blank_cells_leave_the_project_alone_and_none_clears(self):
        self.open([support.ROWS[0], ["WD-02", "Walnut", "", "", "Custom"] + [""] * 11, ["CP-01", "Carpet tile", "", "", *support.look(cut="None", render="Yes", transparency="35")]])
        self.assertEqual(self.statuses()["WD-02"], "up_to_date")
        self.apply()
        carpet = self.doc.made[2]
        self.assertEqual((carpet.CutForegroundPatternId, carpet.UseRenderAppearanceForShading, carpet.Transparency), (NONE, True, 35))
        self.assertEqual(carpet.Color.numbers, (88, 96, 110), "Revit takes it from the render appearance")
        self.assertEqual(self.statuses()["CP-01"], "up_to_date")

    def test_lines_in_comments_and_names_that_differ_in_capitals(self):
        self.open([support.ROWS[0], ["CP-01", "Carpet tile", "First\nSecond", ""], ["TL-01", "Porcelain tile", "", ""]])
        self.doc.made[2].values = dict(self.doc.made[2].values, ALL_MODEL_INSTANCE_COMMENTS="First\r\nSecond")
        revit.Material(self.doc, "_TL-01_PORCELAIN TILE")
        self.call("reload")
        self.assertEqual((self.statuses()["CP-01"], self.statuses()["TL-01"]), ("up_to_date", "attention"), "Revit would refuse it")

    def test_a_mark_that_is_taken_out_and_comments_that_are_not_there(self):
        self.open([support.ROWS[0], ["WD-01", "Oak, white", "", ""], ["CP-01", "Carpet tile", "", "", *support.look(shading="1,2,3", render="Yes", cut="Sand")]])
        self.call("edit_mark", "WD-01", "")
        self.assertEqual(self.apply()["status"], "success")
        self.assertEqual((self.doc.made[0]._name, self.doc.made[0].values), ("_Oak, white", {"ALL_MODEL_MARK": "", "ALL_MODEL_INSTANCE_COMMENTS": "Rift cut"}))
        self.assertEqual(self.doc.made[2].Color.numbers, (88, 96, 110), "Revit takes the color from the render appearance")
        hidden = {line[0]: line[1] for line in workbooks.sheets_of(self.module["source"], self.path)["_MaterialsBatch"] if len(line) > 1}
        self.assertEqual((hidden["previous_namings"], hidden["mode"]), ("[]", "custom"))

    def test_a_pattern_that_the_material_has_already_stays_as_it_is(self):
        """"Wood grain" is there as a model and as a drafting pattern. The list says that only the name changes."""
        self.open([support.ROWS[0], ["WD-02", "Walnut, oiled", "", "", *support.look("Wood grain")]])
        drafting = next(each for each in self.doc.all() if each._name == "Wood grain" and each.target == "Drafting")
        self.doc.made[1]._SurfaceForegroundPatternId = drafting.Id
        self.call("reload")
        self.assertEqual([each["what"] for each in self.row("WD-02")["changes"]], ["Name"])
        self.apply()
        self.assertEqual(self.doc.made[1].SurfaceForegroundPatternId, drafting.Id)

    def test_a_damaged_pattern_does_not_stop_the_rest(self):
        doc = revit.project()
        revit.named(doc, "Concrete").breaks = True
        self.open(TWO, doc=doc)
        self.assertEqual((self.statuses()["WD-02"], self.statuses()["CP-01"]), ("update", "attention"))
        self.assertIn("'Concrete' is not in this project", self.row("CP-01")["problems"][0]["text"])
        self.assertEqual(self.apply()["status"], "success")

    def test_a_pattern_that_is_there_twice_goes_by_its_kind(self):
        for text, kind in (("Wood grain", "Model"), ("Wood grain [Drafting]", "Drafting"), ("wood grain [model]", "Model")):
            with self.subTest(text=text):
                self.open([support.ROWS[0], ["TL-09", "New", "", "", *support.look(surface=text, cut="Wood grain")]])
                self.apply()
                made = self.material("_TL-09_New")
                self.assertEqual(self.doc.GetElement(made.SurfaceForegroundPatternId).target, kind)
                self.assertEqual(self.doc.GetElement(made.CutForegroundPatternId).target, "Drafting", "the cut takes no other")


class RefusalTests(ToolCase):
    def test_a_material_that_revit_refuses_costs_the_others_nothing(self):
        self.open(TWO)
        self.doc.made[1].locked = True
        self.call("edit_mark", "WD-02", "WD-09")
        done = self.apply()
        self.assertEqual((done["status"], [each["name"] for each in done["applied"]], [each["name"] for each in done["skipped"]]),
                         ("partial", ["_CP-01_Carpet tile"], ["_WD-09_Walnut, oiled"]))
        self.assertIn("Mark", done["skipped"][0]["reason"])
        self.assertEqual(self.doc.made[1]._name, "_WD-02_Walnut", "nothing of it was kept")
        # The library would find nothing by the new Mark, so it has the old one, and the edit is still here.
        self.assertIn("WD-02", self.in_library())
        self.assertEqual((self.row("WD-02")["mark"], self.row("WD-02")["was_mark"], self.state["edits"]), ("WD-09", "WD-02", ["WD-02"]))
        self.assertTrue(self.row("WD-02")["skipped"])
        self.doc.made[1].locked = False
        self.assertEqual(self.apply()["status"], "success")
        self.assertEqual((self.doc.made[1]._name, self.doc.made[1].values["ALL_MODEL_MARK"]), ("_WD-09_Walnut, oiled", "WD-09"))
        self.assertIn("WD-09", self.in_library())
        self.assertEqual((self.state["edits"], self.beside()), ([], ["Finishes.xlsx"]))

    def test_nothing_is_written_when_revit_takes_all_of_it_back(self):
        self.open()
        before, names = Path(self.path).read_bytes(), self.names()
        self.doc.failures = [("Materials Batch", ("Error", "The materials can't be changed."))]
        done = self.apply()
        self.assertEqual((done["status"], done["applied"], self.names()), ("failed", [], names))
        self.assertIn("The materials can't be changed.", done["message"])
        self.assertEqual((Path(self.path).read_bytes(), self.beside()), (before, ["Finishes.xlsx"]))
        self.assertTrue(self.state["primary"]["enabled"], "it can be tried again")

    def test_a_color_that_revit_does_not_keep_is_no_success(self):
        self.open(ONE)
        self.doc.made[1].keeps_color = True
        done = self.apply()
        self.assertEqual((done["status"], done["applied"]), ("failed", []))
        self.assertIn("Shading color", done["skipped"][0]["reason"])
        self.assertEqual((self.doc.made[1]._name, self.steps()), ("_WD-02_Walnut", []), "and there is nothing to undo")

    def test_a_run_that_revit_does_not_confirm_to_have_taken_back(self):
        self.open(TWO)
        self.doc.made[1].keeps_color = True
        part = sys.modules["pyrevit"].DB.SubTransaction
        part.RollBack, original = lambda change: "Error", part.RollBack
        self.addCleanup(setattr, part, "RollBack", original)
        before = Path(self.path).read_bytes()
        done = self.apply()
        self.assertEqual((done["status"], done["summary"], done["applied"]), ("unsure", "The change may be partly there", []))
        self.assertIn("Look at the project", done["message"])
        self.assertEqual((Path(self.path).read_bytes(), self.beside()), (before, ["Finishes.xlsx"]))

    def test_another_add_in_that_changes_a_material_is_reported(self):
        self.open(TWO)

        def meddle(material):
            if material._name == "_WD-02_Walnut, oiled":
                material._name = "WALNUT"
        self.doc.meddles = meddle
        done = self.apply()
        self.assertEqual((done["status"], len(done["applied"]), done["skipped"], len(self.steps())), ("partial", 2, [], 1), "both were changed")
        self.assertIn("Its name is WALNUT now. Something else in Revit changed it", done["warnings"][0])

    def test_another_add_in_and_a_new_mark(self):
        for meddle, mark in ((lambda material: material.__dict__.update(_Transparency=70), "WD-20"),                                  # the Mark is there
                             (lambda material: material.values.update(ALL_MODEL_MARK="WD-02"), "WD-02")):                             # it gave the old one back
            with self.subTest(mark=mark):
                self.open(TWO)
                self.call("edit_mark", "WD-02", "WD-20")
                self.doc.meddles = lambda material: meddle(material) if material is self.doc.made[1] else None
                done = self.apply()
                self.assertEqual((done["status"], len(done["warnings"]), done["summary"]), ("partial", 1, "2 materials changed in the project. Finishes.xlsx is saved"))
                self.assertIn(mark, self.in_library(), "the library goes with what is in the project")
                self.assertEqual(self.row(mark)["is"], self.doc.made[1]._name)

    def test_another_add_in_and_the_letters_of_a_mark(self):
        for made, there in (("wd-20", "WD-20"), ("XX-99", "WD-02")):
            with self.subTest(made=made):
                self.open(TWO)
                self.call("edit_mark", "WD-02", "WD-20")
                self.doc.meddles = lambda material: (material.values.update(ALL_MODEL_MARK=made), material.__dict__.update(_Transparency=70)) if material is self.doc.made[1] else None
                self.apply()
                self.assertIn(there, self.in_library())
                self.assertEqual(self.row(there)["is"], self.doc.made[1]._name, "either way it is the same material")
                self.assertNotIn(self.doc.made[1]._name, [row["is"] for row in self.state["rows"] if row["leftover"]])

    def test_another_add_in_and_the_new_name_of_a_row_without_a_mark(self):
        self.open([*TWO, ["", "Sealant", "", ""]])
        sealant = revit.Material(self.doc, "_Sealant")
        self.call("reload")
        self.call("edit_name", "name:sealant", "Grout")
        self.doc.meddles = lambda material: material.__dict__.update(_name="_Sealant") if material is sealant else None
        self.assertEqual(self.apply()["status"], "partial")
        self.assertEqual(("Sealant" in self.in_library(), self.row("name:sealant")["is"]), (True, "_Sealant"), "it would be found by nothing else")

    def test_the_run_does_what_was_on_screen_or_nothing(self):
        def rename():
            self.doc.made[1]._name = "_WD-02_Black walnut"

        def recolor():
            self.doc.made[1]._Transparency = 40

        def delete():
            del self.doc.elements[self.doc.made[1].Id.Value]

        def take_the_name():
            revit.Material(self.doc, "_WD-02_Walnut, oiled")
        for change, said in ((rename, "Something else"), (recolor, "Something else"), (delete, "\"New\""), (take_the_name, "Can't apply")):
            with self.subTest(change=change.__name__):
                self.open(ONE)
                change()
                before = Path(self.path).read_bytes()
                self.assertIsNone(self.apply())
                self.assertEqual([each["name"] for each in self.state["changed"]], ["WD-02 Walnut, oiled"])
                self.assertIn(said, self.state["changed"][0]["what"])
                self.assertEqual((Path(self.path).read_bytes(), self.steps()), (before, []))
                if change is not take_the_name:
                    self.assertEqual(self.apply()["status"], "success", "now that it was on screen")

    def test_what_could_not_be_applied_and_can_now_is_a_surprise(self):
        self.open([*TWO, ["PT-07", "Paint, sage", "", "", *support.look("Zinc seams")]])
        self.call("set_naming", {"include_mark": False, "prefix": "_PT-07_"})
        self.call("edit_mark", "PT-07", "pt-07")
        self.assertEqual(self.statuses()["PT-07"], "attention")
        self.doc.made[4]._SurfaceForegroundPatternId = revit.FillPatternElement(self.doc, "Zinc seams").Id
        self.assertIsNone(self.apply())
        self.assertIn("PT-07", " ".join(each["name"].upper() for each in self.state["changed"]))

    def test_a_material_that_is_another_one_by_now(self):
        self.open(TWO)
        self.doc.made[1].UniqueId = "another one with the same number"
        self.assertIsNone(self.apply())
        self.assertEqual([each["name"] for each in self.state["changed"]], ["WD-02 Walnut, oiled"])
        run = self.window.outside.run

        def once_more(*args):
            self.doc.made[1].UniqueId = "and another one"
            return run(*args)
        self.window.outside.run = once_more
        done = self.apply()
        self.assertEqual((done["skipped"][0]["reason"], self.doc.made[1]._name), ("The material is no longer in the project.", "_WD-02_Walnut"))

    def test_a_run_needs_something_to_do(self):
        self.open(TWO)
        self.apply()
        self.assertFalse(self.state["primary"]["enabled"])
        self.assertIn("nothing to apply", self.refused("apply", self.state["revision"]))
        self.assertEqual(self.script.excel.writes, 1)

    def test_only_the_last_state_can_run(self):
        self.open()
        old = self.state["revision"]
        self.call("set_naming", {"prefix": "x"})
        self.assertIn("The list has changed", self.refused("apply", old))
        self.assertEqual(self.steps(), [])

    def test_revit_has_to_be_at_this_project_and_free(self):
        self.open()
        self.doc.IsReadOnly = True
        self.assertIn("busy", self.refused("apply", self.state["revision"]))
        self.doc.IsReadOnly = False
        self.script.revit.doc = revit.Document("Another")
        self.assertIn("Another project", self.refused("apply", self.state["revision"]))
        self.assertIn("Another project", self.refused("edit_name", "WD-01", "Oak"))
        self.script.revit.doc = self.doc
        for name in ("import_target", "import_save"):
            self.assertIn("no import", self.refused(name))


class LeftoverTests(ToolCase):
    def setUp(self):
        self.open()
        self.sage, self.rust = ["model:" + each.UniqueId for each in self.doc.made[4:6]]

    def test_retire_and_delete(self):
        self.assertEqual([self.row(key)["can_delete"] for key in (self.sage, self.rust)], [True, False])
        self.call("choose_action", [self.sage, self.rust], "delete")
        self.assertEqual([self.row(key)["status"] for key in (self.sage, self.rust)], ["delete", "keep"])
        self.assertEqual(len(self.state["notices"]), 1)
        self.call("choose_action", [self.rust], "retire")
        self.assertEqual(self.state["does"], ["2 new", "3 changed", "1 retired", "1 deleted"])
        done = self.apply()
        self.assertEqual(done["status"], "success")
        self.assertIn({"name": "_PT-08_Paint, rust", "what": "Now called ZZ_PT-08_Paint, rust_DEPRECATED."}, done["applied"])
        self.assertIsNone(self.material("_PT-07_Paint, sage"))
        self.assertIs(self.material("ZZ_PT-08_Paint, rust_DEPRECATED"), self.doc.made[5])
        self.assertNotIn(self.rust, self.statuses())
        self.assertEqual(len(self.steps()), 1)

    def test_one_that_something_uses_by_now_is_not_deleted(self):
        self.call("choose_action", [self.sage], "delete")
        revit.Layers(self.doc, "A wall", [self.doc.made[4]])
        self.assertIsNone(self.apply())
        self.assertIn("Delete", self.state["changed"][0]["what"])
        self.assertEqual(self.row(self.sage)["status"], "keep")

    def test_nothing_else_goes_with_a_material(self):
        self.call("choose_action", [self.sage], "delete")
        self.doc.takes_along = [self.doc.floor]
        done = self.apply()
        self.assertEqual((done["status"], len(done["applied"])), ("partial", 5), "the library's rows stay")
        self.assertIn("1 other element", done["skipped"][0]["reason"])
        self.assertIsNotNone(self.material("_PT-07_Paint, sage"))
        self.assertEqual((self.row(self.sage)["status"], bool(self.row(self.sage)["skipped"])), ("keep", True), "the next run doesn't try that by itself")

    def test_leftovers_that_revit_takes_back_cost_the_library_nothing(self):
        self.call("choose_action", [self.sage], "retire")
        self.doc.at_commit = lambda name: setattr(self.doc, "failures", [("Materials Batch", ("Error", "No renaming today."))])        # from the second one on
        done = self.apply()
        self.assertEqual((done["status"], len(done["applied"]), len(self.steps())), ("partial", 5, 1))
        self.assertEqual(done["skipped"], [{"name": "_PT-07_Paint, sage", "reason": "Revit took the change back: No renaming today."}])
        self.assertEqual(self.in_library()["WD-02"][1], "Walnut, oiled")

    def test_one_that_the_run_itself_brings_into_use(self):
        self.call("choose_action", [self.sage], "delete")
        self.doc.at_commit = lambda name: revit.Layers(self.doc, "A wall", [self.doc.made[4]])
        done = self.apply()
        self.assertEqual(done["skipped"], [{"name": "_PT-07_Paint, sage", "reason": "Something in the project uses it now. It was not deleted."}])
        self.assertIsNotNone(self.material("_PT-07_Paint, sage"))

    def test_two_that_would_get_the_same_name(self):
        revit.Material(self.doc, "__PT-07_Paint, sage", "PT-07")
        self.call("reload")
        both = [row["key"] for row in self.state["rows"] if row["leftover"] and row["mark"] == "PT-07"]
        self.call("choose_action", both, "retire")
        done = self.apply()
        self.assertEqual((len(both), len(done["skipped"])), (2, 1))
        self.assertIn("already has a material named", done["skipped"][0]["reason"])

    def test_a_reason_for_all_takes_the_place_of_the_others(self):
        twin = revit.Material(self.doc, "__PT-07_Paint, sage", "PT-07")
        self.call("reload")
        self.call("choose_action", [self.sage, "model:" + twin.UniqueId], "retire")
        self.doc.at_commit = lambda name: setattr(self.doc, "failures", [("Materials Batch", ("Error", "Not today."))])
        self.assertEqual([each["reason"] for each in self.apply()["skipped"]], ["Revit took the change back: Not today."] * 2)

    def test_retiring_does_not_wait_for_what_is_unused(self):
        self.call("choose_action", [self.sage], "delete")
        self.call("choose_action", [self.rust], "retire")
        self.doc.at_commit = lambda name: setattr(self.doc, "unused_breaks", revit.Refusal("Not now."))
        done = self.apply()
        self.assertIsNotNone(self.material("ZZ_PT-08_Paint, rust_DEPRECATED"))
        self.assertEqual(done["skipped"], [{"name": "_PT-07_Paint, sage", "reason": "Not now."}])

    def test_a_retired_material_that_something_renames(self):
        self.call("choose_action", [self.sage], "retire")
        self.doc.meddles = lambda material: material.__dict__.update(_name="SAGE") if material._name.startswith("ZZ_") else None
        done = self.apply()
        self.assertEqual(done["status"], "partial")
        self.assertIn("Its name is SAGE now", done["warnings"][0])

    def test_a_choice_does_not_outlive_what_it_was_made_for(self):
        self.call("choose_action", [self.sage], "delete")
        self.doc.made[4]._name, self.doc.made[4].values = "_PT-99_Fresh", dict(self.doc.made[4].values, ALL_MODEL_MARK="PT-99")
        self.window.control.project_is_old = True
        self.call("look_again")
        self.assertEqual(self.row(self.sage)["status"], "keep")
        self.assertIn("_PT-07_Paint, sage is called _PT-99_Fresh now", self.state["notices"][0])
        self.apply()
        self.assertIsNotNone(self.material("_PT-99_Fresh"))

    def test_the_mark_of_a_retired_material(self):
        self.call("choose_action", [self.sage], "retire")
        self.doc.meddles = lambda material: material.values.update(ALL_MODEL_MARK="WD-02") if material._name.startswith("ZZ_") else None
        done = self.apply()
        self.assertEqual(done["status"], "partial")
        self.assertIn("Its Mark is WD-02 now", done["warnings"][0])

    def test_a_choice_is_for_one_material_and_as_it_was(self):
        self.call("choose_action", [self.sage], "delete")
        self.doc.made[4].UniqueId = "another one with the same number"
        self.assertIsNone(self.apply())
        self.assertEqual([row["status"] for row in self.state["rows"] if row["leftover"]], ["keep", "keep"])
        self.call("choose_action", ["model:another one with the same number"], "delete")

        def changed_by_an_add_in(name):
            self.doc.made[4].values["ALL_MODEL_MARK"] = "PT-99"
        self.doc.at_commit = changed_by_an_add_in
        self.assertIn("another name or Mark by now", self.apply()["skipped"][0]["reason"])
        self.assertIsNotNone(self.material("_PT-07_Paint, sage"))

    def test_a_project_that_revit_calls_broken_is_not_written_to(self):
        self.call("choose_action", [self.sage], "delete")
        broken = sys.modules["Autodesk.Revit.Exceptions"].RegenerationFailedException
        self.doc.Delete = lambda key: (_ for _ in ()).throw(broken("Regeneration failed."))
        before = Path(self.path).read_bytes()
        done = self.apply()
        self.assertEqual((done["status"], done["applied"], self.steps(), Path(self.path).read_bytes()), ("failed", [], [], before))

    def test_a_material_of_the_library_is_never_a_leftover(self):
        """A placeholder's name, and no Mark: a numbered tile replaces it, and a row of the library is it."""
        self.open([support.ROWS[0], ["", "TL-XX_Tile", "", ""], ["TL-01", "Porcelain", "", ""]])
        revit.Material(self.doc, "_TL-XX_Tile")
        self.call("reload")
        self.assertEqual(self.statuses()["name:tl-xx_tile"], "up_to_date")
        self.assertNotIn("_TL-XX_Tile", [row["is"] for row in self.state["rows"] if row["leftover"]])

    def test_a_name_that_is_taken(self):
        revit.Material(self.doc, "ZZ_PT-07_Paint, sage_DEPRECATED")
        self.call("reload")
        self.call("choose_action", [self.sage], "retire")
        self.assertEqual(self.row(self.sage)["status"], "attention")
        self.assertIn("already", self.row(self.sage)["problems"][0]["text"])

    def test_a_revit_that_cannot_say_what_is_unused(self):
        self.open(doc=revit.project(old=True))
        self.assertFalse(self.state["can_delete"])
        self.assertEqual(self.state["library"]["warnings"], [])
        self.doc = None
        self.tool()
        self.doc.unused_breaks = revit.Refusal("Not now.")
        self.pick(support.save_library(self.folder / "Finishes.xlsx"))
        self.assertFalse(self.call("choose_library")["can_delete"])
        self.assertEqual(len(self.state["library"]["warnings"]), 1)


class EditTests(ToolCase):
    def test_a_mark_moves_along_with_its_material(self):
        self.open(TWO)
        for text, said in (("cp-01", "Row 3"), ("", None)):
            with self.subTest(text=text):
                if said:
                    self.assertIn(said, self.refused("edit_mark", "WD-02", text))
        self.call("edit_mark", "WD-02", " WD-20 ")
        self.assertEqual((self.row("WD-02")["becomes"], self.row("WD-02")["is"], self.row("WD-02")["was_mark"]), ("_WD-20_Walnut, oiled", "_WD-02_Walnut", "WD-02"))
        self.assertIn("Row 2", self.refused("edit_mark", "CP-01", "WD-02"), "the library still has it there")
        done = self.apply()
        self.assertIn("give WD-20 the old Mark or Name back in the library", done["undo_note"])
        self.assertEqual(self.doc.made[1].values["ALL_MODEL_MARK"], "WD-20")
        self.assertEqual((sorted(self.in_library()), self.statuses()["WD-20"]), (["CP-01", "WD-20"], "up_to_date"))
        self.assertNotIn("WD-02", [row["mark"] for row in self.state["rows"]])

    def test_two_materials_with_one_mark(self):
        self.open(TWO)
        revit.Material(self.doc, "WD-02 copied by hand", "WD-02")
        self.call("reload")
        other = next(row for row in self.state["rows"] if row["is"] == "WD-02 copied by hand")
        self.assertEqual((self.statuses()["WD-02"], other["leftover"], other["note"]), ("attention", True, "Shares Mark WD-02."), "neither is called as the library says")
        self.doc.made[1]._name = "_WD-02_Walnut, oiled"
        self.call("reload")
        other = next(row for row in self.state["rows"] if row["is"] == "WD-02 copied by hand")
        self.assertEqual((self.row("WD-02")["is"], other["leftover"], other["note"]), ("_WD-02_Walnut, oiled", True, "Also has Mark WD-02."))

    def test_an_edited_mark_never_goes_to_another_material(self):
        """The row's material has no Mark in Revit, and is found by its name. Another one has the name that the new Mark would give."""
        self.open([*TWO, support.ROWS[4]])
        self.call("edit_mark", "ST-01", "")
        self.assertEqual((self.row("ST-01")["is"], self.statuses()["ST-01"]), ("_ST-01_Limestone, honed", "update"))
        self.assertNotIn("_ST-01_Limestone, honed", [row["is"] for row in self.state["rows"] if row["leftover"]])
        other = revit.Material(self.doc, "_ST-09_Limestone, honed")
        self.call("reload")
        self.call("edit_mark", "ST-01", "ST-09")
        self.assertEqual((self.row("ST-01")["is"], self.statuses()["ST-01"]), ("_ST-01_Limestone, honed", "attention"))
        self.apply()
        self.assertEqual(other.values["ALL_MODEL_MARK"], "")

    def test_an_edited_row_stays_its_material_when_the_project_changes(self):
        self.open(TWO)
        walnut = self.doc.made[1]
        self.call("edit_mark", "WD-02", "WD-20")
        walnut.values = dict(walnut.values, ALL_MODEL_MARK="WD-03")
        self.project_changes()
        self.assertEqual((self.row("WD-02")["is"], self.statuses()["WD-02"]), ("_WD-02_Walnut", "update"), "no other material is meant")
        maple = revit.Material(self.doc, "_WD-02_Maple", "WD-02")
        for _ in range(2):              # it isn't forgotten the next time
            self.project_changes()
            self.assertEqual((self.row("WD-02")["is"], self.statuses()["WD-02"]), ("_WD-02_Walnut", "attention"))
            self.assertIn("it is _WD-02_Maple now. Take the edit back, or press Read again.", self.problem("WD-02"))
            self.assertFalse({"_WD-02_Walnut", "_WD-02_Maple"}.intersection(self.leftovers()))
        self.assertEqual([each["name"] for each in self.apply()["applied"]], ["_CP-01_Carpet tile"])
        self.assertEqual((walnut._name, walnut.values["ALL_MODEL_MARK"], maple._name, maple.values["ALL_MODEL_MARK"]), ("_WD-02_Walnut", "WD-03", "_WD-02_Maple", "WD-02"))
        self.assertEqual((self.state["edits"], self.statuses()["WD-02"], "WD-02" in self.in_library()), (["WD-02"], "attention", True))
        self.call("edit_mark", "WD-02", "WD-02")
        self.assertEqual((self.row("WD-02")["is"], self.statuses()["WD-02"], self.state["edits"]), ("_WD-02_Maple", "update", []), "without the edit, the library decides")
        self.assertIn("_WD-02_Walnut", self.leftovers())

    def test_an_edited_row_whose_material_is_gone(self):
        self.open(TWO)
        self.call("edit_look", ["WD-02"], "surface_fg", {"color": "1,2,3"})
        del self.doc.elements[self.doc.made[1].Id.Value]
        self.project_changes()
        self.assertEqual(self.statuses()["WD-02"], "attention")
        self.assertIn("is no longer in the project. Take the edit back", self.problem("WD-02"))
        self.assertEqual(len(self.apply()["applied"]), 1)
        self.assertNotIn("_WD-02_Walnut, oiled", self.names())
        self.assertEqual(self.call("take_back_look", ["WD-02"])["rows"][0]["status"], "create")

    def test_the_material_of_an_edited_row_that_another_row_finds(self):
        self.open([*TWO, ["TL-09", "Tile", "", ""]])
        self.call("edit_mark", "WD-02", "WD-20")
        self.doc.made[1].values = dict(self.doc.made[1].values, ALL_MODEL_MARK="TL-09")
        self.project_changes()
        self.assertEqual([self.statuses()[key] for key in ("WD-02", "TL-09")], ["attention"] * 2)
        self.assertIn("row 4 finds that", self.problem("WD-02"))
        self.assertIn("row 2 was edited for it", self.problem("TL-09"))
        self.call("reload")
        self.assertEqual((self.row("TL-09")["is"], self.statuses()["WD-02"]), ("_WD-02_Walnut", "create"))

    def test_a_row_that_was_edited_before_it_had_a_material(self):
        self.open([*TWO, ["TL-09", "Tile", "", ""]])
        self.call("edit_name", "TL-09", "Quarry tile")
        tile = revit.Material(self.doc, "_TL-09_Tile", "TL-09")
        self.project_changes()
        self.assertEqual((self.row("TL-09")["is"], self.statuses()["TL-09"]), ("_TL-09_Tile", "update"), "nothing is made twice")
        tile.values = dict(tile.values, ALL_MODEL_MARK="TL-08")
        another = revit.Material(self.doc, "_TL-09_Another", "TL-09")
        self.project_changes()
        self.assertEqual((self.row("TL-09")["is"], self.statuses()["TL-09"]), ("_TL-09_Tile", "attention"), "from then on, it is that one")
        del self.doc.elements[another.Id.Value]
        self.project_changes()
        self.apply()
        self.assertEqual(tile._name, "_TL-09_Quarry tile")

    def test_a_mark_in_other_letters_is_the_same(self):
        self.open([support.ROWS[0], ["WD-02", "Walnut, oiled", "", ""]])
        self.doc.made[1].values = dict(self.doc.made[1].values, ALL_MODEL_MARK="wd-02")
        self.call("reload")
        self.assertEqual([each["what"] for each in self.row("WD-02")["changes"]], ["Name"])
        self.apply()
        self.assertEqual(self.doc.made[1].values["ALL_MODEL_MARK"], "wd-02", "nobody was told that it changes")

    def test_a_mark_changed_in_excel_is_another_material(self):
        self.open(TWO)
        self.rewrite("WD-02", 0, "WD-20")
        self.call("reload")
        self.assertEqual(self.statuses()["WD-20"], "create")
        self.assertIn("WD-02", [row["mark"] for row in self.state["rows"] if row["leftover"]])

    def test_a_name_and_a_row_that_has_nothing_else(self):
        self.open([support.ROWS[0], ["", "Sealant", "", ""], ["CP-01", "Carpet tile", "", ""]])
        self.assertIn("a Mark or a Name", self.refused("edit_name", "name:sealant", " "))
        self.assertEqual(self.apply()["status"], "success")
        made = self.material("_Sealant")
        self.call("edit_name", "name:sealant", "Sealant, clear")
        self.call("edit_name", "CP-01", "")
        self.assertEqual(self.row("CP-01")["becomes"], "_CP-01")
        self.assertEqual(self.apply()["status"], "success")
        self.assertIs(self.material("_Sealant, clear"), made)
        self.assertEqual((self.in_library()["Sealant, clear"][:2], self.in_library()["CP-01"][1]), (["", "Sealant, clear"], ""))
        self.assertEqual(self.statuses()["name:sealant, clear"], "up_to_date")

    def test_what_cannot_be_applied_waits_with_its_edits(self):
        self.open([*TWO, support.ROWS[6], ["", "Sealant", "", "", *support.look("Zinc seams")]])
        revit.Material(self.doc, "_Sealant")
        self.call("reload")
        before = self.in_library()
        self.call("edit_mark", "GL-01", "GL-02")
        self.call("edit_look", ["GL-01"], "surface_fg", {"color": "1,2,3"})
        self.call("edit_name", "name:sealant", "Sealant, clear")
        self.assertEqual([self.statuses()[key] for key in ("GL-01", "name:sealant")], ["attention"] * 2)
        self.assertEqual(self.apply()["status"], "success")
        self.assertEqual((self.state["edits"], [self.in_library()[key] for key in ("GL-01", "Sealant")]), (["GL-01", "name:sealant"], [before["GL-01"], before["Sealant"]]))
        self.assertEqual((self.state["primary"]["label"], self.state["primary"]["enabled"]), ("Apply", False), "there is nothing that a run would write")

    def test_a_row_never_loses_both_its_mark_and_its_name(self):
        self.open([*TWO, ["", "Grout", "", "", *support.look("Zinc seams")]])
        self.call("edit_mark", "name:grout", "GR-01")
        self.call("edit_name", "name:grout", "")
        self.assertEqual(self.apply()["status"], "success")
        self.assertIn("Grout", self.in_library())
        self.assertEqual((self.state["edits"], self.row("name:grout")["mark"]), (["name:grout"], "GR-01"))

    def test_a_material_that_was_found_by_its_name_keeps_it_when_revit_refuses(self):
        self.open([*TWO, support.ROWS[4]])
        stone = self.doc.made[3]
        stone.locked = True
        self.call("edit_name", "ST-01", "Stone")
        self.apply()
        self.assertEqual((self.in_library()["ST-01"][1], self.row("ST-01")["is"], self.statuses()["ST-01"]), ("Limestone, honed", "_ST-01_Limestone, honed", "update"))

    def test_a_formula_is_the_users(self):
        self.open(TWO)
        row = self.window.control.open.library["rows"][0]
        row["formulas"] = ["Name"]
        self.assertIn("The Name in row 2 is a formula", self.refused("edit_name", "WD-02", "Oak"))
        self.call("edit_mark", "WD-02", "WD-20")

    def test_an_undo_after_a_new_name(self):
        self.open([support.ROWS[0], ["", "Sealant", "", ""], ["CP-01", "Carpet", "", ""]])
        self.apply()
        self.call("edit_name", "CP-01", "Carpet, gray")
        self.assertEqual(self.apply()["undo_note"], "", "it has a Mark to be found by")
        self.call("edit_name", "name:sealant", "Grout")
        self.assertIn("give Grout the old Mark or Name back", self.apply()["undo_note"])
        self.call("set_naming", {"prefix": "M-"})
        self.assertEqual(self.apply()["undo_note"], "", "the library knows how it was called before")

    def test_an_undo_after_a_first_mark_and_another_name(self):
        for name, told in (("Clear", True), ("Sealant", False)):
            with self.subTest(name=name):
                self.open([support.ROWS[0], ["", "Sealant", "", ""]])
                sealant = revit.Material(self.doc, "_Sealant")
                self.call("reload")
                self.call("edit_mark", "name:sealant", "SE-01")
                self.call("edit_name", "name:sealant", name)
                note = self.apply()["undo_note"]
                self.assertEqual("give SE-01 the old Mark or Name back" in note, told, note)
                sealant._name, sealant.values = "_Sealant", dict(sealant.values, ALL_MODEL_MARK="")        # what an Undo does
                self.call("reload")
                self.assertEqual(self.statuses()["SE-01"], "create" if told else "update")

    def test_names_that_somebody_changed_in_the_library(self):
        self.open(TWO)
        self.apply()
        self.call("set_naming", {"separator": "-"})
        self.call("reload")
        self.assertEqual(self.state["naming"]["separator"], "-", "chosen here, and not written yet")
        sheets = workbooks.sheets_of(self.module["source"], self.path)
        next(line for line in sheets["_MaterialsBatch"] if line[0] == "prefix")[1] = "NEW_"
        workbooks.save(self.path, [(name, lines, "veryHidden") if name.startswith("_") else (name, lines) for name, lines in sheets.items()])
        self.call("reload")
        self.assertEqual(self.state["naming"]["prefix"], "NEW_")

    def test_the_name_of_a_row_without_a_mark_waits_for_its_material(self):
        self.open([support.ROWS[0], ["", "Sealant", "", "", *support.look(shading="9,9,9")], ["", "Grout", "", "", *support.look("Tile 12x24")]])
        sealant = revit.Material(self.doc, "_Sealant")
        self.call("reload")
        sealant.keeps_color = True
        self.call("edit_name", "name:sealant", "Sealant, clear")
        self.call("edit_name", "name:grout", "Grout, gray")
        create, revit.Material.Create = revit.Material.Create, staticmethod(lambda doc, name: (_ for _ in ()).throw(revit.BadArgument("Not this one.")))
        self.addCleanup(setattr, revit.Material, "Create", staticmethod(create))
        self.assertEqual(len(self.apply()["skipped"]), 2)
        self.assertEqual(sorted(self.in_library()), ["Grout", "Sealant"], "what Revit doesn't take isn't written")
        self.assertEqual((self.state["edits"], self.row("name:sealant")["is"]), (["name:grout", "name:sealant"], "_Sealant"))

    def test_marks_that_are_promised_or_that_a_row_needs(self):
        self.open([*TWO, ["PT-07", "", "", ""]])
        self.call("edit_mark", "WD-02", "WD-20")
        self.assertIn("Row 2", self.refused("edit_mark", "CP-01", "wd-20"))
        self.assertIn("a Mark or a Name", self.refused("edit_mark", "PT-07", ""))

    def test_a_library_without_names(self):
        self.open([["Mark", *support.COLUMNS], ["TL-09", *support.look("Sand")]])
        self.assertFalse(self.state["library"]["has_names"])
        self.assertIn("no Name column", self.refused("edit_name", "TL-09", "Tile"))
        self.assertEqual(self.row("TL-09")["becomes"], "_TL-09")

    def test_reload_takes_the_edits_away(self):
        self.open(TWO)
        self.call("edit_name", "WD-02", "Walnut, waxed")
        self.call("set_naming", {"prefix": "x"})
        self.call("reload")
        self.assertEqual((self.state["edits"], self.row("WD-02")["name"], self.state["naming"]["prefix"]), ([], "Walnut, oiled", "x"))

    def test_an_edit_that_says_what_the_library_says_is_none(self):
        self.open(TWO)
        for name, args in (("edit_name", ("WD-02", "Walnut, oiled ")), ("edit_mark", ("WD-02", "WD-02")), ("edit_look", (["CP-01"], "cut_fg", {"pattern": "concrete", "color": "60, 60, 60"}))):
            with self.subTest(name=name):
                self.assertEqual(self.call(name, *args)["edits"], [])

    def test_an_edit_that_only_the_library_needs(self):
        self.open([support.ROWS[0], ["CP-01", "Carpet", "", ""]])
        self.doc.made[2]._name = "_CP-01_Carpet tile, gray"
        self.call("reload")
        self.call("edit_name", "CP-01", "Carpet tile, gray")
        self.assertEqual((self.state["does"], self.state["primary"]), ([], {"label": "Save 1 edit to the library", "enabled": True}))
        done = self.apply()
        self.assertEqual((done["status"], done["summary"], self.steps()), ("success", "Finishes.xlsx is saved", []))
        self.assertNotIn("Last applied", self.state["library"]["situation"], "nothing was")
        self.assertEqual(self.in_library()["CP-01"][1], "Carpet tile, gray")

    def test_graphics_of_several_materials(self):
        self.open(TWO)
        self.call("edit_look", ["WD-02", "CP-01"], "surface_fg", {"pattern": "Tile 12x24", "color": "10,20,30"})
        self.call("edit_look", ["WD-02"], "shading", {"render": True, "transparency": "15"})
        self.assertEqual(self.row("CP-01")["layers"]["surface_fg"], {"pattern": "Tile 12x24", "color": "10,20,30"})
        self.assertEqual(self.row("CP-01")["layers"]["cut_fg"]["pattern"], "Concrete", "the rest stays")
        for layer, changes in (("cut_fg", {"pattern": "Tile 12x24"}), ("surface_bg", {"pattern": "Brick, running"}), ("cut_bg", {"pattern": "Nothing like it"}), ("surface_fg", {"color": "300,1,1"}),
                               ("surface_fg", {"pattern": " "}), ("shading", {"transparency": 101}), ("shading", {"transparency": "a lot"})):
            with self.subTest(layer=layer, changes=changes):
                self.assertTrue(self.refused("edit_look", ["CP-01"], layer, changes).endswith("."))
        self.apply()
        walnut = self.doc.made[1]
        self.assertEqual((walnut.SurfaceForegroundPatternColor.numbers, walnut.Transparency, walnut.UseRenderAppearanceForShading), ((10, 20, 30), 15, True))
        self.assertEqual((self.in_library()["CP-01"][4:7], self.state["edits"]), (["Custom", "Tile 12x24", "10,20,30"], []))

    def test_edits_outlive_a_change_in_the_project_and_go_when_the_library_has_them(self):
        self.open(TWO)
        self.call("edit_name", "WD-02", "Walnut, waxed")
        self.doc.made[2]._Transparency = 5
        self.window.control.project_is_old = True
        self.call("look_again")
        self.assertEqual((self.state["edits"], self.row("CP-01")["changes"][-1]["from"]), (["WD-02"], "5"))
        self.assertIsNotNone(self.state["patterns"], "they are read again, too")
        self.assertIsNone(self.call("look_again")["patterns"])
        self.forget()
        self.assertEqual((self.state["edits"], self.row("WD-02")["name"]), ([], "Walnut, oiled"))

    def test_names_of_materials(self):
        self.open(TWO)
        for naming, name in (({"prefix": "", "separator": " - "}, "WD-02 - Walnut, oiled"), ({"item_name_case": "upper"}, "WD-02 - WALNUT, OILED"),
                             ({"include_mark": False}, "WALNUT, OILED"), ({"item_name_case": "sideways"}, "WALNUT, OILED")):
            self.assertEqual(self.call("set_naming", naming)["example"], name)
        self.call("set_naming", {"prefix": "", "separator": " - ", "include_mark": True, "item_name_case": "title"})
        self.apply()
        self.assertEqual(self.doc.made[1]._name, "WD-02 - Walnut, Oiled")
        self.pick(self.path)
        self.call("choose_library")
        self.assertEqual((self.state["naming"]["separator"], self.state["example"]), (" - ", "WD-02 - Walnut, Oiled"), "the library remembers it")

    def test_a_prefix_that_makes_every_name_look_retired(self):
        self.open(TWO)
        for prefix in ("ZZ_", " ZZ_x"):
            self.assertIn("called like a retired one", self.refused("set_naming", {"prefix": prefix}))
        self.assertEqual(self.call("look_again")["naming"]["prefix"], "_")
        self.assertEqual(self.call("set_naming", {"prefix": "ZZ-"})["naming"]["prefix"], "ZZ-")
        self.open(TWO, prefix="ZZ_")
        self.assertEqual({self.statuses()[key] for key in ("WD-02", "CP-01")}, {"attention"}, "a library can say so, too")
        self.assertIn("looks like the name of a retired material", self.problem("WD-02"))

    def test_a_material_that_a_run_left_out_is_found_after_the_naming_changed(self):
        self.open([*TWO, ["WD-04", "Oak", "", ""]], doc=revit.project(workshared=True))
        oak = revit.Material(self.doc, "_Oak")
        self.doc.others[oak.Id.Value] = "ana.reyes"
        self.call("reload")
        self.call("set_naming", {"prefix": "M-"})
        self.assertEqual((self.row("WD-04")["is"], self.apply()["status"]), ("_Oak", "partial"))
        for _ in range(2):
            self.assertEqual((self.row("WD-04")["is"], self.row("WD-04")["becomes"], self.statuses()["WD-04"]), ("_Oak", "M-WD-04_Oak", "update"))
            self.call("reload")
        self.doc.others.clear()
        self.assertEqual(self.apply()["status"], "success")
        self.assertEqual((oak._name, len([name for name in self.names() if name.endswith("Oak")])), ("M-WD-04_Oak", 1))

    def test_a_row_without_a_mark_is_found_after_the_naming_changed(self):
        self.open([support.ROWS[0], ["", "Sealant", "", ""]])
        self.apply()
        made = self.material("_Sealant")
        self.call("set_naming", {"prefix": "M-"})
        self.assertEqual((self.row("name:sealant")["is"], self.row("name:sealant")["becomes"]), ("_Sealant", "M-Sealant"))
        self.apply()
        self.assertIs(self.material("M-Sealant"), made)


class GraphicsTests(ToolCase):
    def test_leave_them_as_they_are(self):
        self.open(TWO)
        self.call("edit_look", ["CP-01"], "cut_fg", {"color": "1,2,3"})
        self.call("set_mode", "no_graphics")
        self.assertEqual((self.statuses()["CP-01"], self.row("CP-01")["layers"]["cut_fg"]["pattern"]), ("up_to_date", "Sand [Drafting]"))
        before = self.in_library()["CP-01"]
        self.apply()
        self.assertEqual((self.doc.made[1]._name, self.doc.made[1].Color.numbers), ("_WD-02_Walnut, oiled", (110, 78, 55)))
        self.assertEqual((self.in_library()["CP-01"], self.state["edits"]), (before, ["CP-01"]), "the edit waits")
        self.assertFalse(self.state["primary"]["enabled"], "and isn't what a run would write")

    def test_a_firm_without_standards(self):
        self.open(mode="rg_standard")
        self.assertEqual((self.state["mode"], self.state["standards"]["there"]), ("custom", False))
        self.assertIn("has not set up", self.state["standards"]["why"])
        self.assertEqual(self.refused("set_mode", "standard"), self.state["standards"]["why"])
        self.assertEqual([each["text"] for key in ("WD-02", "ST-01") for each in self.row(key)["problems"]], [], "nobody has to hear that of every material")

    def test_standards_that_cannot_be_read(self):
        self.open(standards="Something,else\n1,2\n")
        self.assertFalse(self.state["standards"]["there"])
        self.assertIn("can't be read", self.state["standards"]["why"])

    def test_the_standard_replaces_custom_graphics_when_the_user_says_so(self):
        self.open(standards=support.STANDARDS)
        self.call("set_mode", "standard")
        self.assertEqual(([each["mark"] for each in self.state["confirm"]], self.state["mode"]), (["WD-01", "WD-02", "CP-01", "TL-01"], "custom"))
        self.call("set_mode", "standard", confirmed=True)
        self.assertEqual((self.state["mode"], self.row("WD-02")["layers"]["cut_fg"]["pattern"]), ("standard", "Diagonal up [Drafting]"))
        self.assertIn("The standard replaces them when you apply", self.row("WD-02")["note"])
        self.assertIn("stay there", self.row("MT-01")["note"])
        self.apply()
        self.assertEqual(self.doc.GetElement(self.doc.made[1].CutForegroundPatternId)._name, "Diagonal up")
        self.assertEqual((self.in_library()["WD-02"][4], self.in_library()["MT-01"][4:6]), ("Standard", ["Custom", "Zinc seams"]), "the standard has nothing for zinc")

    def test_the_standard_follows_the_mark(self):
        self.open([support.ROWS[0], ["WD-02", "Walnut", "", "", *support.PLAIN]], standards=support.STANDARDS)
        self.assertEqual(self.row("WD-02")["layers"]["surface_fg"]["pattern"], "Wood grain [Model]")
        self.call("edit_mark", "WD-02", "TL-20")
        self.assertEqual(self.row("WD-02")["layers"]["surface_fg"]["pattern"], "Tile 12x24 [Model]")

    def test_a_mark_that_revit_refuses_does_not_bring_its_standard(self):
        self.open([*TWO, ["PT-07", "Paint, sage", "", "", *support.look("Sand", "1,2,3")]], standards=support.STANDARDS)
        self.call("set_mode", "standard", confirmed=True)
        before = self.in_library()["PT-07"]
        self.call("edit_mark", "PT-07", "TL-07")
        self.assertIn("which replaces them when you apply", self.state["notices"][0])
        self.doc.made[4].locked = True
        self.assertEqual(self.apply()["status"], "partial")
        self.assertEqual(self.in_library()["PT-07"], before)

    def test_graphics_that_revit_refuses_are_not_written(self):
        self.open(TWO, standards=support.STANDARDS)
        self.call("edit_look", ["WD-02"], "surface_fg", {"color": "1,2,3"})
        self.call("set_mode", "standard", confirmed=True)
        before = self.in_library()
        self.doc.made[1].keeps_color = True
        self.assertEqual(self.apply()["status"], "partial")
        self.assertEqual((self.in_library()["WD-02"], self.in_library()["CP-01"][4]), (before["WD-02"], "Standard"))
        self.assertEqual(self.state["edits"], ["WD-02"], "and the edit waits")

    def test_what_somebody_chose_in_the_library(self):
        self.open([support.ROWS[0], ["WD-02", "Walnut", "", "", *support.PLAIN]], standards=support.STANDARDS, mode="standard")
        self.call("set_mode", "custom")
        self.assertEqual(self.call("reload")["mode"], "custom", "chosen here, and not written yet")
        sheets = workbooks.sheets_of(self.module["source"], self.path)
        next(line for line in sheets["_MaterialsBatch"] if line[0] == "mode")[1] = "no_graphics"
        workbooks.save(self.path, [(name, lines, "veryHidden") if name.startswith("_") else (name, lines) for name, lines in sheets.items()])
        self.assertEqual(self.call("reload")["mode"], "no_graphics")

    def test_the_standard_never_replaces_what_somebody_changed_in_excel(self):
        self.open([support.ROWS[0], ["WD-02", "Walnut", "", "", *support.PLAIN]], standards=support.STANDARDS, mode="standard")
        self.apply()
        self.assertEqual((self.state["mode"], self.in_library()["WD-02"][5]), ("standard", "Wood grain [Model]"))
        self.rewrite("WD-02", 5, "Sand")
        self.call("reload")
        self.assertEqual((self.state["mode"], self.row("WD-02")["note"]), ("custom", "Its graphics were changed in Excel."))

    def test_edits_that_the_standard_replaces_are_gone(self):
        self.open(TWO, standards=support.STANDARDS)
        self.call("edit_look", ["WD-02"], "surface_fg", {"color": "1,2,3"})
        self.call("set_mode", "standard", confirmed=True)
        self.apply()
        self.assertEqual(self.state["edits"], [])

    def test_back_to_the_standard(self):
        self.open(standards=support.STANDARDS)
        self.call("to_standard", ["WD-02", "MT-01"])
        self.assertEqual(([each["mark"] for each in self.state["confirm"]], self.state["edits"]), (["WD-02"], []), "the standard has nothing for zinc")
        self.call("to_standard", ["WD-02", "MT-01"], confirmed=True)
        self.assertEqual((self.row("WD-02")["graphics"], self.state["edits"], len(self.state["notices"])), ("standard", ["WD-02"], 1))
        self.apply()
        self.assertEqual((self.in_library()["WD-02"][4], self.state["edits"]), ("Standard", []))

    def test_graphics_are_taken_back(self):
        self.open(standards=support.STANDARDS)
        before = self.row("WD-02")["layers"], self.row("CP-01")["layers"]
        self.call("to_standard", ["WD-02"], confirmed=True)
        self.call("edit_look", ["CP-01", "WD-01"], "surface_fg", {"color": "1,2,3"})
        self.call("edit_name", "WD-02", "Walnut, natural")
        self.assertEqual([self.row(key)["look_edited"] for key in ("WD-02", "CP-01", "WD-01")], [True, True, True])
        self.call("take_back_look", ["WD-02", "CP-01", "TL-01"])
        self.assertEqual((self.row("WD-02")["layers"], self.row("CP-01")["layers"]), before)
        self.assertEqual((self.state["edits"], self.row("WD-02")["name"]), (["WD-01", "WD-02"], "Walnut, natural"), "the others' graphics and the Name stay")

    def test_only_custom_can_be_edited(self):
        self.open(standards=support.STANDARDS)
        self.call("set_mode", "standard", confirmed=True)
        for name, args in (("edit_look", (["WD-01"], "surface_fg", {"color": "1,2,3"})), ("to_standard", (["WD-01"],))):
            self.assertIn("Custom", self.refused(name, *args))


class LibraryTests(ToolCase):
    def test_a_library_that_changes_during_the_run_is_not_replaced(self):
        self.open(TWO)
        self.call("edit_mark", "WD-02", "WD-20")
        self.doc.at_commit = lambda name: self.rewrite("CP-01", 1, "Carpet, new")
        done = self.apply()
        self.assertEqual((done["status"], len(done["applied"])), ("library", 2))
        self.assertIn("The project has changed.", done["message"])
        self.assertEqual(self.beside(), ["Finishes.conflict.xlsx", "Finishes.xlsx"])
        self.assertIn("Open both in Excel", self.state["blocked"])
        self.assertFalse(self.state["primary"]["enabled"])
        self.assertIn("WD-20", self.in_library(self.folder / "Finishes.conflict.xlsx"))
        self.assertEqual((self.in_library()["CP-01"][1], "WD-20" in self.in_library()), ("Carpet, new", False), "what somebody saved is there")
        self.assertIsNone(self.apply(), "it doesn't run over that")
        # The user does what the window says.
        self.doc.at_commit = None
        self.rewrite("WD-02", 0, "WD-20")
        (self.folder / "Finishes.conflict.xlsx").unlink()
        self.forget()
        self.call("reload")
        self.assertEqual((self.state["blocked"], self.statuses()["WD-20"], self.statuses()["CP-01"]), ("", "up_to_date", "update"))

    def test_a_save_in_the_last_moment_is_not_lost(self):
        self.open(TWO)
        replace, tried = self.script.files.File.Replace, []

        def somebody_is_faster(new, old, backup):
            if not tried:
                tried.append(old)
                self.rewrite("CP-01", 1, "Carpet, new")
                raise OSError(32, "The process cannot access the file.")
            replace(new, old, backup)
        self.script.files.File.Replace = staticmethod(somebody_is_faster)
        done = self.apply()
        self.assertEqual((done["status"], self.in_library()["CP-01"][1]), ("library", "Carpet, new"))
        self.assertIn("at the same time", done["message"])
        self.assertEqual(self.beside(), ["Finishes.conflict.xlsx", "Finishes.xlsx"])
        self.assertEqual(self.in_library(self.folder / "Finishes.conflict.xlsx")["WD-02"][1], "Walnut, oiled")

    def test_a_library_that_cannot_be_replaced(self):
        self.open(TWO)
        self.script.files.File.Replace = staticmethod(lambda new, old, backup: (_ for _ in ()).throw(IOError("The network is gone.")))
        done = self.apply()
        self.assertEqual((done["status"], self.beside()), ("library", ["Finishes.pending.xlsx", "Finishes.xlsx"]))
        self.assertIn("The network is gone", done["message"])
        for words in ("Keep both files and compare them", "somebody can have saved Finishes.xlsx since"):
            self.assertIn(words, self.state["blocked"])
        self.assertNotIn("newer", self.state["blocked"], "nobody knows that")

    def test_only_what_a_run_left_is_there(self):
        self.open(TWO)
        for name in ("Finishes.materialsbatch-old-0a1b2c3d.xlsx", "Finishes.materialsbatch-new.xlsx"):
            (self.folder / name).write_bytes(Path(self.path).read_bytes())
        self.call("look_again")
        self.assertIn("Keep both, and compare them in Excel.", self.state["blocked"])
        Path(self.path).unlink()
        self.assertIn("Finishes.xlsx is not there, only what was left", self.call("look_again")["blocked"])
        self.assertIn("Finishes.materialsbatch-new.xlsx and Finishes.materialsbatch-old-0a1b2c3d.xlsx", self.state["blocked"])
        self.window = self.script.MaterialsBatchWindow(self.doc)
        self.assertIn("Give the version that has your materials the name Finishes.xlsx", self.call("init_data")["error"])

    def test_the_only_new_version_is_never_deleted(self):
        self.open(TWO)
        broken = staticmethod(lambda *args: (_ for _ in ()).throw(IOError("The network is gone.")))
        self.script.files.File.Replace = self.script.files.File.Move = broken
        done = self.apply()
        self.assertEqual((done["status"], self.beside()), ("library", ["Finishes.materialsbatch-new.xlsx", "Finishes.xlsx"]))
        self.assertIn(self.working_file("new").name, done["message"])
        self.assertEqual(self.in_library(self.working_file("new"))["WD-02"][1], "Walnut, oiled")

    def test_the_only_new_version_is_never_deleted_after_a_second_try(self):
        self.open(TWO)
        self.doc.made[1].locked = True
        for key in ("WD-02", "CP-01"):
            self.call("edit_mark", key, key[:-1] + "9")
        self.script.excel.fails = {2: RuntimeError("Excel does not answer.")}
        broken = staticmethod(lambda *args: (_ for _ in ()).throw(IOError("The network is gone.")))
        self.script.files.File.Replace = self.script.files.File.Move = broken
        self.assertEqual(self.apply()["status"], "library")
        self.assertEqual(self.beside(), ["Finishes.materialsbatch-new.xlsx", "Finishes.xlsx"])
        self.assertEqual(sorted(self.in_library(self.working_file("new"))), ["CP-09", "WD-02"], "without what Revit refused")
        self.assertIn(self.working_file("new").name, self.state["blocked"])

    def test_a_file_that_a_run_did_not_make_is_left_alone(self):
        """Somebody puts a file where the new version is about to be written, and another one in the place of the finished version."""
        self.open(TWO)
        write, theirs = self.script.excel.write_version, []

        def somebody_is_faster(loaded, plan, metadata, origin, temp, session):
            theirs.append(Path(temp))
            Path(temp).write_text("somebody's own", encoding="utf-8")
            write(loaded, plan, metadata, origin, temp, session)
        self.script.excel.write_version = somebody_is_faster
        self.assertEqual((self.apply()["status"], self.steps(), theirs[0].read_text(encoding="utf-8")), ("failed", [], "somebody's own"))
        theirs[0].unlink()
        self.script.excel.write_version = write
        self.call("look_again", thorough=True)
        before = Path(self.path).read_bytes()

        def replace_the_new_version(name):
            theirs.append(self.working_file("new"))
            theirs[1].write_bytes(before)
        self.doc.at_commit = replace_the_new_version
        self.assertEqual((self.apply()["status"], self.in_library()["WD-02"][1], self.doc.made[1]._name), ("success", "Walnut, oiled", "_WD-02_Walnut, oiled"))
        self.assertEqual((theirs[1].read_bytes(), theirs[1].name in self.state["blocked"]), (before, True))
        self.assertEqual(self.in_library()["CP-01"][5:7], ["", ""])

    def test_every_run_has_names_of_its_own(self):
        self.open(TWO)
        for what in ("new", "origin", "second", "old"):
            self.assertFalse((self.folder / f"Finishes.materialsbatch-{what}.xlsx").exists())
        write, names = self.script.excel.write_version, []
        self.script.excel.write_version = lambda loaded, plan, metadata, origin, temp, session: (names.extend([origin, temp]), write(loaded, plan, metadata, origin, temp, session))
        self.apply()
        self.call("edit_name", "WD-02", "Walnut")
        self.apply()
        self.assertEqual((len(set(names)), self.beside()), (4, ["Finishes.xlsx"]))

    def test_a_conflict_that_somebody_resolved_in_another_way(self):
        """In Excel, the material got its new Mark, and another one its old Mark. The project has a material with the old Mark, too."""
        self.open(TWO)
        walnut = self.doc.made[1]
        self.call("edit_mark", "WD-02", "WD-20")
        self.doc.at_commit = lambda name: self.rewrite("CP-01", 3, "Somebody")
        self.assertEqual(self.apply()["status"], "library")
        self.doc.at_commit = None
        other = revit.Material(self.doc, "_WD-02_Old oak", "WD-02")
        self.rewrite("WD-02", 0, "WD-20")
        sheets = workbooks.sheets_of(self.module["source"], self.path)
        sheets["Materials"].append(["WD-02", "Oak", "", ""])
        workbooks.save(self.path, [(name, lines, "veryHidden") if name.startswith("_") else (name, lines) for name, lines in sheets.items()])
        (self.folder / "Finishes.conflict.xlsx").unlink()
        self.call("reload")
        self.assertEqual([self.statuses()[key] for key in ("WD-02", "WD-20")], ["attention"] * 2)
        self.assertIn("applied to the material _WD-20_Walnut, oiled, but by its Mark or Name in the library it is _WD-02_Old oak now", self.problem("WD-02"))
        self.assertIn("row 4 was applied to it", self.problem("WD-20"))
        self.assertFalse({"_WD-20_Walnut, oiled", "_WD-02_Old oak"}.intersection(self.leftovers()))
        self.project_changes()
        self.assertEqual([self.statuses()[key] for key in ("WD-02", "WD-20")], ["attention"] * 2, "still")
        self.call("reload")             # as the window says, when the library is right
        self.assertEqual([self.row(key)["is"] for key in ("WD-02", "WD-20")], ["_WD-02_Old oak", "_WD-20_Walnut, oiled"])
        self.assertEqual(self.apply()["status"], "success")
        self.assertEqual((walnut._name, other._name), ("_WD-20_Walnut, oiled", "_WD-02_Oak"))

    def test_what_a_run_applied_stays_sure_while_the_library_is_the_same(self):
        self.open(TWO)
        self.call("edit_mark", "WD-02", "WD-20")
        self.script.excel.fails = {2: RuntimeError("No."), 3: RuntimeError("No.")}
        self.doc.made[2].locked = True
        self.call("edit_mark", "CP-01", "CP-20")
        self.assertEqual(self.apply()["status"], "library")
        revit.Material(self.doc, "_WD-02_Maple", "WD-02")
        self.project_changes()
        self.assertEqual((self.row("WD-02")["is"], self.statuses()["WD-02"]), ("_WD-20_Walnut, oiled", "up_to_date"))
        self.assertIn("_WD-02_Maple", self.leftovers())

    def test_what_revit_took_is_written_the_next_time_even_when_it_refuses_the_rest_again(self):
        self.open(TWO)
        self.doc.made[1].locked = True
        self.call("edit_mark", "WD-02", "WD-20")
        self.call("edit_mark", "CP-01", "CP-20")
        broken = RuntimeError("Excel does not answer.")
        self.script.excel.fails = {2: broken, 3: broken}
        done = self.apply()
        self.assertEqual((done["status"], done["warnings"]), ("library", ["Only the project has this yet: CP-01 Carpet tile is CP-20 Carpet tile now."]))
        self.assertEqual(self.beside(), ["Finishes.xlsx"], "nothing that Revit refused waits there")
        self.script.excel.fails = {self.script.excel.writes + number: broken for number in (2, 3)}
        self.assertEqual(self.apply()["warnings"], done["warnings"], "it is told each time")
        done = self.apply()
        self.assertEqual((done["status"], done["applied"], done["summary"]), ("partial", [], "Nothing in the project was changed. Finishes.xlsx is saved"))
        self.assertEqual((sorted(self.in_library()), self.state["edits"], self.row("CP-20")["is"]), (["CP-20", "WD-02"], ["WD-02"], "_CP-20_Carpet tile"))
        before = Path(self.path).read_bytes()
        self.assertEqual((self.apply()["status"], Path(self.path).read_bytes()), ("failed", before), "nothing is left to write")

    def test_what_revit_took_is_told_until_the_library_has_it(self):
        """Excel failed after Revit had taken a Mark, and the next run leaves that row out."""
        only = "Only the project has this yet: CP-01 Carpet tile is CP-20 Carpet tile now."

        def locks():
            self.doc.others[self.doc.made[2].Id.Value] = "ana.reyes"
            self.call("edit_look", ["CP-01"], "shading", {"color": "1,2,3"})

        def frees():
            self.doc.others.clear()
        for hold, release in ((locks, frees), (lambda: self.call("edit_name", "CP-01", "Carpet {tile}"), lambda: self.call("edit_name", "CP-01", "Carpet tile"))):
            self.open(TWO, doc=revit.project(workshared=True))
            self.doc.made[1].locked = True
            self.call("edit_mark", "WD-02", "WD-20")
            self.call("edit_mark", "CP-01", "CP-20")
            self.script.excel.fails = {number: RuntimeError("No.") for number in (2, 3)}
            self.assertEqual((self.apply()["status"], self.state["done"]["warnings"]), ("library", [only]))
            self.doc.made[1].locked = False
            hold()
            done = self.apply()
            self.assertEqual((len(done["applied"]), done["warnings"], sorted(self.in_library())), (1, [only], ["CP-01", "WD-20"]), "another row is in the library, and this one isn't")
            self.call("edit_name", "WD-20", "Walnut")
            self.assertEqual(self.apply()["warnings"], [only], "it is told each time")
            release()
            self.call("edit_name", "WD-20", "Walnut, dark")
            done = self.apply()
            self.assertEqual((done["warnings"], sorted(self.in_library())), ([], ["CP-20", "WD-20"]))
            self.call("edit_name", "WD-20", "Walnut")
            self.assertEqual(self.apply()["warnings"], [])

    def owes(self):
        """Revit has CP-20, and the library still says CP-01."""
        self.open(TWO)
        self.call("edit_mark", "CP-01", "CP-20")
        self.doc.made[1].locked = True
        self.call("edit_mark", "WD-02", "WD-20")
        self.script.excel.fails = {number: RuntimeError("No.") for number in (2, 3)}
        self.assertEqual(self.apply()["status"], "library")

    def test_a_row_that_cannot_be_applied_is_no_reason_to_write_the_library(self):
        self.owes()
        self.call("edit_name", "CP-01", "Carpet {tile}")
        before = Path(self.path).read_bytes()
        done = self.apply()
        self.assertEqual((done["status"], done["applied"], Path(self.path).read_bytes()), ("failed", [], before), "Revit refuses the other one again")
        self.assertEqual(done["warnings"], ["Only the project has this yet: CP-01 Carpet tile is CP-20 Carpet tile now."])

    def test_a_row_that_somebody_deletes_in_excel_is_no_longer_owed(self):
        self.owes()
        sheets = workbooks.sheets_of(self.module["source"], self.path)
        sheets["Materials"] = [line for line in sheets["Materials"] if line[0] != "CP-01"]
        workbooks.save(self.path, [(name, lines, "veryHidden") if name.startswith("_") else (name, lines) for name, lines in sheets.items()])
        self.call("reload")
        self.call("edit_mark", "WD-02", "WD-20")
        done = self.apply()
        self.assertEqual((done["status"], done["warnings"], sorted(self.in_library())), ("failed", [], ["WD-02"]))

    def test_what_another_add_in_took_back_is_not_in_the_project(self):
        self.open(TWO)
        self.call("edit_mark", "WD-02", "WD-20")
        self.call("edit_mark", "CP-01", "CP-20")
        self.doc.meddles = lambda material: material.values.update(ALL_MODEL_MARK="WD-02") if material.values["ALL_MODEL_MARK"] == "WD-20" else None
        self.script.excel.fails = {number: RuntimeError("No.") for number in (2, 3)}
        done = self.apply()
        self.assertEqual((done["status"], [each for each in done["warnings"] if each.startswith("Only")]), ("library", ["Only the project has this yet: CP-01 Carpet tile is CP-20 Carpet tile now."]))

    def test_the_folder_of_the_library_is_listed_once(self):
        """It can be large, and on a slow network, and the window looks at it each time it gets the focus."""
        self.open(TWO)
        for number in range(3):
            (self.folder / f"Finishes.pending.{number + 2}.xlsx").write_text("", encoding="utf-8")
        found = self.module["library"]
        real, asked = found.os.listdir, []
        with mock.patch.object(found.os, "listdir", lambda folder: asked.append(folder) or real(folder)):
            said = self.module["run"].leftover_text(self.path)
        self.assertEqual((len(asked), said.count("Finishes.pending.")), (1, 3))

    def test_what_revit_took_is_written_when_the_central_model_does_not_answer(self):
        self.open(TWO, doc=revit.project(workshared=True))
        self.doc.made[1].locked = True
        self.call("edit_mark", "WD-02", "WD-20")
        self.call("edit_name", "CP-01", "Carpet, gray")
        self.script.excel.fails = {number: RuntimeError("No.") for number in (2, 3)}
        self.assertEqual(self.apply()["status"], "library")
        self.doc.central = revit.Refusal("The central model could not be reached.")
        done = self.apply()
        self.assertEqual((done["status"], self.in_library()["CP-01"][1], "WD-02" in self.in_library()), ("partial", "Carpet, gray", True))
        self.assertIn("Try again in a minute", done["skipped"][0]["reason"])
        self.assertEqual(self.apply()["status"], "failed", "nothing is left to write")

    def test_two_libraries_have_no_file_in_common(self):
        self.open(TWO)
        others = [self.folder / name for name in ("Finishes.second.materialsbatch-new.xlsx", "Finishes.origin.materialsbatch-new.xlsx")]
        for other in others:
            other.write_text("another library's", encoding="utf-8")
        self.doc.made[1].locked = True
        self.call("edit_mark", "WD-02", "WD-09")
        self.assertEqual(self.apply()["status"], "partial")
        self.assertEqual([other.read_text(encoding="utf-8") for other in others], ["another library's"] * 2)

    def test_what_revit_skips_is_written_from_what_was_read_whatever_somebody_saves(self):
        self.open(TWO)
        self.doc.made[1].locked = True
        for key in ("WD-02", "CP-01"):
            self.call("edit_mark", key, key[:-1] + "9")

        def turn_the_rows_around(name):
            sheets = workbooks.sheets_of(self.module["source"], self.path)
            sheets["Materials"][1:] = sheets["Materials"][:0:-1]
            workbooks.save(self.path, [(name, lines, "veryHidden") if name.startswith("_") else (name, lines) for name, lines in sheets.items()])
        self.doc.at_commit = turn_the_rows_around
        self.assertEqual(self.apply()["status"], "library")
        made = self.in_library(self.folder / "Finishes.conflict.xlsx")
        self.assertEqual({key: row[1] for key, row in made.items()}, {"WD-02": "Walnut, oiled", "CP-09": "Carpet tile"})

    def test_one_run_at_a_time(self):
        self.open(TWO)
        lock = self.path + ".materialsbatch-lock"
        self.script.held.add(lock)
        done = self.apply()
        self.assertEqual((done["status"], self.steps()), ("failed", []))
        self.assertIn("Someone is writing into Finishes.xlsx", done["message"])
        self.script.held.clear()
        Path(lock).touch()              # a computer that lost its power left it
        self.assertEqual((self.apply()["status"], self.beside()), ("success", ["Finishes.xlsx"]))

    def test_files_of_another_run_that_come_up_meanwhile(self):
        self.open(TWO)
        project = self.window.outside.project

        def another_run_crashes():
            (self.folder / "Finishes.materialsbatch-tmp.xlsx").write_text("the only new version", encoding="utf-8")
            return project()
        self.window.outside.project = another_run_crashes
        done = self.apply()
        self.assertEqual((done["status"], self.steps()), ("failed", []))
        self.assertIn("what was left when applying was cut off", done["message"])
        self.assertEqual((self.folder / "Finishes.materialsbatch-tmp.xlsx").read_text(encoding="utf-8"), "the only new version")

    def test_a_library_that_is_open_in_excel(self):
        self.open(TWO)
        self.script.held.add(self.path)
        self.call("look_again")
        self.assertIn("Close Finishes.xlsx in Excel", self.state["blocked"])
        self.assertEqual((self.state["again"], self.state["primary"]["enabled"]), (True, False))
        self.assertIsNone(self.apply())
        self.assertEqual(self.steps(), [])
        self.script.held.clear()
        self.assertEqual(self.call("look_again", thorough=True)["blocked"], "")
        self.assertEqual(self.apply()["status"], "success")

    def test_a_library_that_somebody_changed(self):
        self.open(TWO)
        self.rewrite("CP-01", 1, "Carpet, new")
        self.assertIn("changed since", self.call("look_again")["blocked"])
        self.assertFalse(self.state["again"], "only Read again helps")
        self.call("reload")
        self.assertEqual((self.state["blocked"], self.row("CP-01")["name"]), ("", "Carpet, new"))

    def test_edits_that_cannot_be_taken_out_again(self):
        self.open(TWO)
        self.doc.made[1].locked = True
        self.call("edit_mark", "WD-02", "WD-20")
        broken = RuntimeError("Excel does not answer.")
        self.script.excel.fails = {2: broken}
        self.assertEqual((self.apply()["status"], "WD-02" in self.in_library()), ("partial", True), "it is tried again")
        self.rewrite("CP-01", 9, "Sand")
        self.call("reload")
        self.call("edit_mark", "WD-02", "WD-20")
        self.call("edit_mark", "CP-01", "CP-20")
        self.script.excel.fails = {number: broken for number in range(self.script.excel.writes + 2, self.script.excel.writes + 4)}
        before = self.in_library()
        done = self.apply()
        self.assertEqual((done["status"], self.in_library(), self.beside()), ("library", before, ["Finishes.xlsx"]), "nothing that Revit refused is written")
        self.assertIn("apply them again before you close", done["message"])
        # The rows are still their materials, as long as the window is open, and the page asks before it closes.
        self.assertEqual((self.row("CP-01")["is"], self.statuses()["CP-01"], self.row("WD-02")["is"]), ("_CP-20_Carpet tile", "up_to_date", "_WD-02_Walnut"))
        self.assertEqual(self.state["edits"], ["CP-01", "WD-02"])
        self.assertFalse({"_CP-20_Carpet tile", "_WD-02_Walnut"}.intersection(row["is"] for row in self.state["rows"] if row["leftover"]))
        self.forget()
        self.assertEqual((self.state["edits"], self.row("CP-01")["changes"][0]), (["CP-01"], {"what": "Name", "from": "_CP-20_Carpet tile", "to": "_CP-01_Carpet tile"}))
        self.pick(self.path)
        self.assertIn("doesn't have what is in the project yet", self.refused("choose_library"))
        self.call("edit_mark", "WD-02", "WD-20")
        self.call("edit_mark", "CP-01", "CP-20")
        self.doc.made[1].locked = False
        self.assertEqual(self.apply()["status"], "success")
        self.assertEqual((self.doc.made[1].values["ALL_MODEL_MARK"], sorted(self.in_library()), self.state["edits"]), ("WD-20", ["CP-20", "WD-20"], []))

    def test_one_material_for_one_row(self):
        """A run has changed the project but not the library, and somebody gives another row the Mark that the material has given up."""
        self.open(TWO)
        self.doc.made[2].keeps_color = self.doc.made[2].locked = True
        self.call("edit_mark", "WD-02", "WD-20")
        self.call("edit_mark", "CP-01", "CP-20")
        self.script.excel.fails = {2: RuntimeError("No."), 3: RuntimeError("No.")}
        self.assertEqual(self.apply()["status"], "library")
        self.assertEqual(self.row("WD-02")["is"], "_WD-20_Walnut, oiled")
        self.doc.made[1].values = dict(self.doc.made[1].values, ALL_MODEL_MARK="CP-01")
        self.doc.made[2].values = dict(self.doc.made[2].values, ALL_MODEL_MARK="")
        self.window.control.project_is_old = True
        self.call("look_again")
        self.assertEqual((self.row("WD-02")["is"], self.statuses()["CP-01"]), ("_WD-20_Walnut, oiled", "attention"))
        self.assertIn("belongs to row 2", self.row("CP-01")["problems"][0]["text"])

    def test_a_formula_that_goes_by_what_is_written(self):
        self.open(TWO)
        self.call("edit_name", "WD-02", "Walnut")
        write = self.script.excel.write_version

        def and_works_it_out_again(loaded, plan, metadata, origin, temp, session):
            write(loaded, dict(plan, cells=dict(plan["cells"], **{})), metadata, origin, temp, session)
            sheets = workbooks.sheets_of(self.module["source"], temp)
            sheets["Materials"][2][0] = "CP-77"
            workbooks.save(temp, [(name, lines, "veryHidden") if name.startswith("_") else (name, lines) for name, lines in sheets.items()])
        self.script.excel.write_version = and_works_it_out_again
        done = self.apply()
        self.assertEqual((done["status"], self.steps(), self.beside()), ("failed", [], ["Finishes.xlsx"]), "found before Revit changes anything")
        self.assertIn("row 3 another Mark or Name", done["message"])

    def test_formulas_that_go_by_what_is_written(self):
        """A row that becomes a material, one that is none anymore, and other Comments, patterns or modes: the review goes by all of it."""
        def new_row(grid):
            grid.append(["PT-07", "Paint, sage"])

        def no_row(grid):
            grid[2][:2] = ["", ""]

        def comments(grid):
            grid[2][2] = "By a formula"

        def color(grid):
            grid[2][13] = "1,1,1"

        def marker(grid):
            grid[1][4] = "Standard"
        for change, said in ((new_row, "row 4 a Mark or a Name"), (no_row, "row 3 no Mark and no Name"), (comments, "row 3 other Comments"), (color, "row 3 other patterns or colors"),
                             (marker, "row 2 other patterns or colors")):
            with self.subTest(change=change.__name__):
                self.open(TWO)
                self.call("choose_action", ["model:" + self.doc.made[4].UniqueId], "delete")
                write, wanted = self.script.excel.write_version, [1]

                def and_works_it_out_again(loaded, plan, metadata, origin, temp, session):
                    write(loaded, plan, metadata, origin, temp, session)
                    if self.script.excel.writes in wanted:
                        sheets = workbooks.sheets_of(self.module["source"], temp)
                        change(sheets["Materials"])
                        workbooks.save(temp, [(name, lines, "veryHidden") if name.startswith("_") else (name, lines) for name, lines in sheets.items()])
                self.script.excel.write_version = and_works_it_out_again
                done = self.apply()
                self.assertEqual((done["status"], self.steps(), self.beside()), ("failed", [], ["Finishes.xlsx"]))
                self.assertIn(said, done["message"])
                self.assertIn("press Read again", done["message"])
                self.assertIsNotNone(self.material("_PT-07_Paint, sage"))
                # The corrected version after the commit is no different.
                wanted[:] = [3, 4]
                self.doc.made[1].locked = True
                self.call("edit_mark", "WD-02", "WD-20")
                before = self.in_library()
                self.assertEqual((self.apply()["status"], self.in_library(), self.beside()), ("library", before, ["Finishes.xlsx"]))

    def test_an_add_in_that_gives_a_material_a_retired_name(self):
        self.open(TWO)
        self.call("edit_mark", "WD-02", "WD-20")
        self.doc.meddles = lambda material: material.__dict__.update(_name="ZZ_Something_DEPRECATED") if material is self.doc.made[1] else None
        self.assertEqual(self.apply()["status"], "partial")
        self.assertIn("WD-02", self.in_library(), "with the new Mark, the row would not find it: the tool takes it for a retired one")
        self.assertEqual(self.row("WD-02")["is"], "ZZ_Something_DEPRECATED")

    def test_the_copy_is_looked_at_before_each_write(self):
        self.open(TWO)
        self.doc.made[1].locked = True
        self.call("edit_mark", "WD-02", "WD-20")
        library = self.path

        def write_into_the_copy(name):
            self.path = str(self.working_file("origin"))
            self.rewrite("CP-01", 3, "Somebody else")
            self.path = library
        self.doc.at_commit = write_into_the_copy
        before = self.in_library()
        self.assertEqual((self.apply()["status"], self.in_library()), ("library", before))

    def test_edits_wait_while_the_library_cannot_be_written(self):
        self.open(TWO, standards=support.STANDARDS)
        self.call("edit_look", ["WD-02"], "surface_fg", {"color": "1,2,3"})
        self.call("set_mode", "standard", confirmed=True)
        self.script.files.File.Replace = staticmethod(lambda *args: (_ for _ in ()).throw(IOError("The network is gone.")))
        self.assertEqual(self.apply()["status"], "library")
        self.assertIn("WD-02", self.window.control.open.edited())

    def test_names_that_only_the_project_has(self):
        """Every material got another name, and Excel failed. Without a Mark, a row would not find its material the next time."""
        self.open([support.ROWS[0], ["", "Sealant", "", ""], ["CP-01", "Carpet tile", "", "", *support.look(shading="9,9,9")]])
        self.apply()
        self.doc.made[2].keeps_color = True
        self.call("edit_look", ["CP-01"], "shading", {"color": "8,8,8"})
        self.call("set_naming", {"prefix": "M-"})
        self.script.excel.fails = {number: RuntimeError("No.") for number in range(self.script.excel.writes + 2, self.script.excel.writes + 4)}
        self.assertEqual(self.apply()["status"], "library")
        self.assertEqual((self.row("name:sealant")["is"], self.state["edits"]), ("M-Sealant", ["CP-01", "name:sealant"]))
        self.forget()
        self.call("edit_look", ["CP-01"], "shading", {"color": "9,9,9"})
        self.doc.made[2]._name = "M-CP-01_Carpet tile"
        self.window.control.project_is_old = True
        self.call("look_again")
        self.assertEqual((self.state["does"], self.state["primary"]), ([], {"label": "Save 1 edit to the library", "enabled": True}), "only the library has to learn of it")
        self.assertEqual(self.apply()["status"], "success")
        self.assertEqual((self.state["naming"]["prefix"], self.state["edits"]), ("M-", []))
        self.window.control.open = None
        self.pick(self.path)
        self.assertEqual(self.call("choose_library")["edits"], [])
        self.assertEqual(self.statuses()["name:sealant"], "up_to_date")

    def test_a_library_that_changes_before_revit_has_begun(self):
        self.open(TWO)
        project = self.window.outside.project

        def read_while_somebody_writes():
            self.window.outside.project = project
            self.rewrite("CP-01", 1, "Carpet, new")
            return project()
        self.window.outside.project = read_while_somebody_writes
        done = self.apply()
        self.assertEqual((done["status"], self.steps(), self.beside(), self.script.excel.writes), ("failed", [], ["Finishes.xlsx"], 0))
        self.assertIn("changed since", done["message"])

    def test_a_hidden_excel_that_could_not_close_a_file_is_not_used_again(self):
        self.open(TWO)
        self.apply()
        first = self.window.control.session
        first.poisoned = "The file did not close."
        self.call("edit_name", "WD-02", "Walnut")
        self.apply()
        self.assertIsNot(self.window.control.session, first)

    def test_nothing_new_is_written_when_revit_took_nothing(self):
        self.open(ONE)
        self.doc.made[1].locked = True
        self.call("edit_mark", "WD-02", "WD-20")
        before = Path(self.path).read_bytes()
        done = self.apply()
        self.assertEqual((done["status"], done["applied"], len(done["skipped"]), Path(self.path).read_bytes(), self.beside()), ("failed", [], 1, before, ["Finishes.xlsx"]))
        self.assertEqual(self.script.excel.writes, 1)
        self.assertEqual((self.state["edits"], self.row("WD-02")["is"]), (["WD-02"], "_WD-02_Walnut"))

    def test_excel_that_does_not_start(self):
        self.open(TWO)
        self.script.excel.fails = {1: self.script.excel.ExcelUnavailable()}
        done = self.apply()
        self.assertEqual((done["status"], self.steps(), self.beside()), ("failed", [], ["Finishes.xlsx"]))
        self.assertIn("needs Excel", done["message"])

    def test_the_hidden_excel_is_the_users_when_a_file_of_theirs_opens_in_it(self):
        self.open(TWO)
        self.apply()
        session = self.window.control.session
        session.others = ["C:/Work/Budget.xlsx"]
        self.call("look_again")
        self.assertFalse(session.visible, "it isn't asked when the window only gets the focus")
        self.call("look_again", thorough=True)
        self.assertTrue(session.visible)
        self.assertIn("Budget.xlsx", self.state["notices"][0])
        self.assertIsNone(self.window.control.session)
        self.call("edit_name", "WD-02", "Walnut")
        self.apply()
        session = self.window.control.session
        session.others = ["C:/Work/Budget.xlsx"]
        self.call("edit_name", "WD-02", "Walnut, oiled")
        self.apply()
        self.assertEqual((session.visible, self.window.control.session is session), (True, False), "nor is it used for the next run")

    def test_excel_ends_with_the_window_and_before_the_user_opens_the_library(self):
        self.open(TWO)
        self.apply()
        first, started = self.window.control.session, []
        self.script.os.startfile = started.append
        self.call("open_in_excel")
        self.assertEqual((first.closed, started), (True, [self.path]))
        self.call("edit_name", "WD-02", "Walnut")
        self.apply()
        second = self.window.control.session
        self.window.control.close()
        self.assertTrue(second.closed)
        self.assertIsNot(first, second)


class OwnershipTests(ToolCase):
    """What is the user's in the workbook stays so."""

    def refuses(self, *said):
        before = Path(self.path).read_bytes()
        for words in said:
            self.assertIn(words, self.state["blocked"])
        self.assertFalse(self.state["primary"]["enabled"])
        self.assertIsNone(self.apply())
        self.assertEqual((Path(self.path).read_bytes(), self.steps(), self.script.excel.writes), (before, [], 0))

    def test_a_second_column_with_a_header_of_the_tools(self):
        for place, header in ((5, "Transparency"), (6, "Graphics"), (16, "Cut BG Color"), (16, "Graphics")):
            with self.subTest(place=place, header=header):
                self.open([[*line[:place], header if number == 0 else "35", *line[place:]] for number, line in enumerate(TWO)])
                self.refuses("more than one column called", header)

    def test_a_column_of_that_name_before_the_tools_is_the_users(self):
        self.open([[*line[:3], "Transparency" if number == 0 else "35", *line[4:]] for number, line in enumerate(TWO)])
        self.assertEqual((self.state["blocked"], self.apply()["status"], self.in_library()["CP-01"][3]), ("", "success", "35"))

    def test_a_block_that_the_users_own_columns_hide(self):
        self.open([[*line, *(["Graphics", "Transparency"] if number == 0 else ["mine", "35"])] for number, line in enumerate(TWO)], path="Finishes.xlsx")
        self.assertIn("more than one column called Graphics", self.state["importing"]["findings"][-1]["text"])
        self.assertFalse(self.state["importing"]["can_save"])

    def test_a_name_that_the_workbook_uses_for_something_else(self):
        for refers_to, own in (("Suppliers!$A$1", False), ("'_MaterialsBatchLists'!$D$1:$D$2", True), ("_MaterialsBatchLists!$D$1:$D$2", True), ("[Old.xlsx]_MaterialsBatchLists!$D$1", False),
                               ("#REF!$D$1", False)):
            with self.subTest(refers_to=refers_to):
                self.tool()
                self.path = support.save_library(self.folder / "Finishes.xlsx", TWO)
                workbooks.give_names(self.path, {"mb_yesno": refers_to, "Costs": "Suppliers!$B$1"})
                self.pick(self.path)
                self.call("choose_library")
                if own:
                    self.assertEqual(self.state["blocked"], "")
                else:
                    self.refuses("uses the name mb_yesno")


class RememberTests(ToolCase):
    def test_the_library_opens_by_itself_the_next_time(self):
        self.open(TWO)
        self.window = self.script.MaterialsBatchWindow(self.doc)
        self.assertEqual((self.call("init_data")["opening"], self.state["library"]), ("Finishes.xlsx", None))
        self.assertTrue(self.call("open_remembered")["library"]["by_itself"])
        self.assertIsNotNone(self.state["patterns"])
        self.assertIsNotNone(self.call("init_data")["patterns"], "a page that starts over has nothing")
        Path(self.path).unlink()
        self.window = self.script.MaterialsBatchWindow(self.doc)
        self.assertIn("no longer there", self.call("init_data")["error"])

    def test_a_copy_for_a_test_does_not_get_the_projects_library(self):
        self.open(TWO)
        for change in ({"IsDetached": True}, {"PathName": ""}):
            with self.subTest(change=change):
                doc = revit.project()
                doc.PathName = self.doc.PathName
                doc.__dict__.update(change)
                self.script.revit.doc = doc
                self.window = self.script.MaterialsBatchWindow(doc)
                self.assertEqual((self.call("init_data")["opening"], self.state["error"]), ("", ""))
                self.pick(self.path)
                self.call("choose_library")
        self.assertEqual(len(self.window.outside.remembered()["libraries"]), 1, "and what is opened in it is not the project's")
        self.window = self.script.MaterialsBatchWindow(self.doc)
        other = support.save_library(self.folder / "Other.xlsx", TWO)
        self.pick(other)
        self.script.revit.doc = self.doc
        self.call("choose_library")
        self.assertEqual([each[1] for each in self.window.outside.remembered()["libraries"]], [other])

    def test_a_remembered_library_that_cannot_be_read(self):
        self.open(TWO)
        for _ in range(100):            # a virus scanner can hold a new file for a moment
            try:
                Path(self.path).write_text("not an Excel file", encoding="utf-8")
                break
            except OSError:
                time.sleep(0.1)
        self.window = self.script.MaterialsBatchWindow(self.doc)
        self.call("init_data")
        self.assertIn("Finishes.xlsx can't be opened", self.call("open_remembered")["error"])

    def test_how_the_user_likes_the_list(self):
        self.open(TWO)
        self.window.remember({"sort": ["name", 1]})
        self.assertEqual((self.call("init_data")["view"], self.window.outside.remembered()["libraries"][0][1]), ({"sort": ["name", 1]}, self.path))


class ImportTests(ToolCase):
    def setUp(self):
        self.tool()
        self.save_as = lambda path: setattr(self.script.forms, "save_file", lambda **asked: str(path) if path else None)

    def write(self, name, text):
        (self.folder / name).write_text(text, encoding="utf-8")
        self.pick(self.folder / name)
        return self.folder / name

    def kinds(self):
        return [each["kind"] for each in self.state["importing"]["findings"]]

    def test_a_csv_becomes_a_library_beside_it(self):
        source = self.write("Finish list.csv", "Mark,Name\nTL-02,Quarry tile\nWD-01,\n,Sealant\n")
        before = source.read_bytes()
        self.call("choose_library")
        importing = self.state["importing"]
        self.assertEqual((self.kinds(), importing["can_save"], importing["target"]["name"]), (["ok", "ok", "note", "look", "look"], True, "Finish list.xlsx"))
        self.assertIn("row 3", importing["findings"][-1]["text"])
        (self.folder / "Finish list.xlsx").write_text("somebody else's", encoding="utf-8")
        self.call("import_save")
        self.assertEqual((self.state["importing"]["saved"][0], source.read_bytes()), ("Finish list (2).xlsx is saved in {}.".format(self.folder), before))
        self.assertEqual((self.state["library"]["name"], len([row for row in self.state["rows"] if not row["leftover"]])), ("Finish list (2).xlsx", 3))
        self.assertIsNone(self.call("import_close")["importing"])
        self.path = self.state["library"]["path"]
        self.pick(self.path)
        self.assertIsNone(self.call("choose_library")["importing"], "it is a library from now on")
        self.assertEqual(self.apply()["status"], "success")
        self.assertEqual(self.in_library()["TL-02"][:4], ["TL-02", "Quarry tile", "Standard", ""])

    def test_what_stops_an_import(self):
        for text, said in (("Mark,Name\nA-1,x\nA-1,y\n", "More than one row"), ("Room,Name\n1,x\n", "no column for the Mark"), ("Mark,Name\n", "no materials"), ("", "no materials")):
            with self.subTest(said=said):
                self.write("List.csv", text)
                self.call("choose_library")
                self.assertEqual((self.kinds()[-1], self.state["importing"]["can_save"]), ("stop", False))
                self.assertIn(said, self.state["importing"]["findings"][-1]["text"])
                self.assertIsNone(self.call("import_save")["importing"]["saved"])
                self.assertEqual(self.beside(), ["List.csv"])

    def test_files_of_an_earlier_run_stop_an_import(self):
        self.plain()
        (self.folder / "Finishes.pending.xlsx").write_text("newer", encoding="utf-8")
        self.call("choose_library")
        self.assertEqual(self.kinds()[-1], "stop")
        self.assertIn("Finishes.pending.xlsx", self.state["importing"]["findings"][-1]["text"])

    def test_a_file_that_changes_while_it_gets_its_columns(self):
        path = self.plain()
        self.call("choose_library")

        def somebody_writes():
            self.script.excel.between = None
            workbooks.save(path, [("Finishes", [["Mark", "Name"], ["TL-77", "Somebody's own"]])])
        self.script.excel.between = somebody_writes
        self.assertIn("changed since", self.call("import_save")["importing"]["failure"])
        self.assertEqual((self.in_library_of(path), self.beside(), self.state["library"]), (["Mark", "TL-77"], ["Finishes.xlsx"], None))

    def plain(self, rows=(["Finishes"], [], ["Mark", "Name", "Supplier"], ["TL-02", "Quarry tile", "Any"])):
        path = workbooks.save(self.folder / "Finishes.xlsx", [("Finishes", list(rows)), ("Notes", [["Call them"]])])
        self.pick(path)
        return Path(path)

    def test_an_excel_file_gets_the_columns_and_keeps_the_rest(self):
        path = self.plain()
        importing = self.call("choose_library")["importing"]
        self.assertEqual((importing["kind"], importing["target"]["in_place"], importing["can_save"]), ("workbook", True, True))
        self.call("import_save")
        sheets = workbooks.sheets_of(self.module["source"], path)
        self.assertEqual((sheets["Finishes"][0], sheets["Finishes"][2][:4], sheets["Finishes"][3][:3], sheets["Notes"]),
                         (["Finishes"], ["Mark", "Name", "Supplier", "Graphics"], ["TL-02", "Quarry tile", "Any"], [["Call them"]]))
        self.assertEqual((self.beside(), self.state["library"]["name"], self.steps()), (["Finishes.xlsx"], "Finishes.xlsx", []))
        self.assertNotIn("Last applied", self.state["library"]["situation"])

    def test_a_copy_leaves_the_file_alone_and_can_be_finished_later(self):
        path = self.plain()
        before = path.read_bytes()
        self.call("choose_library")
        self.save_as(self.folder / "Finishes")
        self.assertIn("is the file that you are importing", self.refused("import_target"))
        self.save_as(self.folder / "Harbor 1.0 library")
        self.assertEqual(self.call("import_target")["importing"]["target"]["name"], "Harbor 1.0 library.xlsx")
        self.script.excel.fails = {1: RuntimeError("Excel does not answer.")}
        importing = self.call("import_save")["importing"]
        self.assertIn("Excel does not answer.", importing["failure"])
        self.assertEqual((importing["saved"], importing["can_save"], self.state["library"], path.read_bytes()), (None, True, None, before))
        self.call("import_save")
        self.assertEqual((self.state["library"]["name"], path.read_bytes()), ("Harbor 1.0 library.xlsx", before))

    def test_a_copy_that_somebody_works_in_is_not_written_over(self):
        self.plain()
        self.call("choose_library")
        copy = self.folder / "Copy.xlsx"
        self.save_as(copy)
        self.call("import_target")
        self.script.excel.fails = {1: RuntimeError("Excel does not answer.")}
        self.call("import_save")
        self.assertFalse(copy.exists(), "a file without its columns is no library yet")
        workbooks.save(copy, [("Finishes", [["Mark", "Name"], ["TL-77", "Somebody's own"]])])
        writes = self.script.excel.writes
        self.assertIn("Choose another name", self.call("import_save")["importing"]["failure"])
        self.assertIn("TL-77", self.in_library_of(copy))
        self.assertEqual(self.script.excel.writes, writes, "it is seen before Excel has anything to do")

    def in_library_of(self, path):
        return [line[0] for line in workbooks.sheets_of(self.module["source"], path)["Finishes"]]

    def test_a_file_that_somebody_saves_under_the_name_that_was_picked(self):
        self.write("List.csv", "Mark,Name\nTL-02,Quarry tile\n")
        self.call("choose_library")
        theirs = self.folder / "Harbor.xlsx"
        self.save_as(theirs)
        self.call("import_target")
        theirs.write_text("somebody's own", encoding="utf-8")
        self.assertIn("Somebody has just saved Harbor.xlsx", self.call("import_save")["importing"]["failure"])
        self.assertEqual((theirs.read_text(encoding="utf-8"), self.beside(), self.script.excel.writes), ("somebody's own", ["Harbor.xlsx", "List.csv"], 0))

    def test_an_excel_with_a_file_of_the_user_is_not_used_for_an_import(self):
        self.write("List.csv", "Mark,Name\nTL-02,Quarry tile\n")
        self.call("choose_library")
        session = self.window.control.excel()
        session.others = ["C:/Work/Budget.xlsx"]
        self.call("import_save")
        self.assertEqual((session.visible, self.window.control.session is session, session._app), (True, False, None), "it never had anything to do")

    def test_what_excel_makes_is_read_before_it_replaces_anything(self):
        self.write("List.csv", "Mark,Name\nTL-02,Quarry tile\n")
        old = Path(support.save_library(self.folder / "Harbor.xlsx", TWO))
        before = old.read_bytes()
        self.call("choose_library")
        self.save_as(old)
        self.call("import_target")
        self.script.excel._write_new_xlsx = lambda grid, temp, session, **more: Path(temp).write_text("half a file", encoding="utf-8")
        self.assertTrue(self.call("import_save")["importing"]["failure"])
        self.assertEqual((old.read_bytes(), self.beside()), (before, ["Harbor.xlsx", "List.csv"]))

    def test_a_file_that_somebody_saves_there_while_excel_writes(self):
        self.write("List.csv", "Mark,Name\nTL-02,Quarry tile\n")
        self.call("choose_library")
        write = self.script.excel._write_new_xlsx

        def slowly(*args, **more):
            write(*args, **more)
            (self.folder / "List.xlsx").write_text("somebody's own", encoding="utf-8")
        self.script.excel._write_new_xlsx = slowly
        self.assertTrue(self.call("import_save")["importing"]["failure"])
        self.assertEqual(((self.folder / "List.xlsx").read_text(encoding="utf-8"), self.beside()), ("somebody's own", ["List.csv", "List.xlsx"]))

    def test_a_working_file_that_comes_up_after_the_check(self):
        self.plain()
        self.call("choose_library")
        only_one = self.folder / "Finishes.materialsbatch-tmp.xlsx"
        only_one.write_text("the only new version", encoding="utf-8")
        self.assertIn("what was left when applying was cut off", self.call("import_save")["importing"]["failure"])
        self.assertEqual(only_one.read_text(encoding="utf-8"), "the only new version")

    def test_columns_and_sheets_that_only_look_like_the_tools(self):
        path = workbooks.save(self.folder / "Finishes.xlsx", [("Finishes", [["Mark", "Name", "Graphics", "Transparency"], ["TL-02", "Quarry tile", "see A-101", "none"]])])
        self.pick(path, path)
        self.assertIsNotNone(self.call("choose_library")["importing"], "they are the user's")
        self.call("import_save")
        sheet = workbooks.sheets_of(self.module["source"], path)["Finishes"]
        self.assertEqual((sheet[1][:4], sheet[0][4]), (["TL-02", "Quarry tile", "see A-101", "none"], "Graphics"))
        workbooks.save(path, [("Finishes", [["Mark", "Name"], ["TL-02", "Quarry tile"]]), ("_MaterialsBatch", [["My own notes"]])])
        self.call("choose_library")
        self.assertIn("a sheet called _MaterialsBatch that is not from this tool", self.state["importing"]["findings"][0]["text"])
        self.assertFalse(self.state["importing"]["can_save"])

    def test_a_list_in_which_nothing_can_be_applied_yet_gets_all_columns(self):
        path = workbooks.save(self.folder / "Finishes.xlsx", [("Finishes", [["Mark", "Name", "Graphics", "Transparency"], ["TL-02", "Quarry: tile", "see A-101", "none"]])])
        self.pick(path)
        self.call("choose_library")
        self.call("import_save")
        self.call("import_close")
        self.assertEqual(workbooks.sheets_of(self.module["source"], path)["Finishes"][0][4:], list(support.COLUMNS))
        self.call("edit_name", "TL-02", "Quarry tile")
        self.assertEqual(self.apply()["status"], "success")
        self.assertEqual(workbooks.sheets_of(self.module["source"], path)["Finishes"][1][:4], ["TL-02", "Quarry tile", "see A-101", "none"])

    def test_notes_that_start_like_the_tools_sheet(self):
        path = workbooks.save(self.folder / "Finishes.xlsx", [("Finishes", [["Mark"], ["TL-02"]]), ("_MaterialsBatch", [["Materials Batch notes"], ["mine"]])])
        self.pick(path)
        self.call("choose_library")
        self.assertFalse(self.state["importing"]["can_save"])

    def test_a_file_that_changes_after_it_was_looked_at(self):
        path = self.plain()
        old = Path(support.save_library(self.folder / "Harbor.xlsx", TWO))
        before = old.read_bytes()
        self.call("choose_library")
        self.save_as(old)
        self.call("import_target")
        path.write_text("no Excel file anymore", encoding="utf-8")
        self.assertIn("has changed since the tool looked at it", self.call("import_save")["importing"]["failure"])
        self.assertEqual((old.read_bytes(), self.beside()), (before, ["Finishes.xlsx", "Harbor.xlsx"]))

    def test_the_source_is_read_only_once(self):
        """Somebody empties it between the last look at it and the import."""
        source = self.write("List.csv", "Mark,Name\nTL-02,Quarry tile\n")
        old = support.save_library(self.folder / "Harbor.xlsx", TWO)
        self.call("choose_library")
        self.save_as(old)
        self.call("import_target")
        project, self.path = self.window.outside.project, old

        def meanwhile():
            source.write_text("Mark,Name\n", encoding="utf-8")
            return project()
        self.window.outside.project = meanwhile
        self.assertIsNotNone(self.call("import_save")["importing"]["saved"])
        self.assertEqual(sorted(self.in_library()), ["TL-02"], "what the user has seen")

    def test_an_export_is_read_only_once(self):
        path = workbooks.save(self.folder / "Export.xlsx", [("Report", [["Control #", "Item Description"], ["TL-02", "Quarry tile"]])])
        self.pick(path)
        self.call("choose_library", "spec_export")
        project = self.window.outside.project
        self.window.outside.project = lambda: (workbooks.save(path, [("Report", [["Control #", "Item Description"]])]), project())[1]
        self.path = self.call("import_save")["library"]["path"]
        self.assertEqual(sorted(self.in_library()), ["TL-02"])

    def test_an_import_that_does_not_have_what_was_seen(self):
        self.write("List.csv", "Mark,Name\nTL-02,Quarry tile\nTL-03,Tile\n")
        old = Path(support.save_library(self.folder / "Harbor.xlsx", TWO))
        before = old.read_bytes()
        self.call("choose_library")
        self.save_as(old)
        self.call("import_target")
        write = self.script.excel._write_new_xlsx
        for change in (lambda grid: grid[:2], lambda grid: [grid[0], grid[1], ["TL-03", "Another", *grid[2][2:]]]):
            self.script.excel._write_new_xlsx = lambda grid, *args, **more: write(change(grid), *args, **more)
            self.assertIn("doesn't have the same materials as List.csv", self.call("import_save")["importing"]["failure"])
            self.assertEqual((old.read_bytes(), self.beside()), (before, ["Harbor.xlsx", "List.csv"]))

    def test_an_import_that_is_saved_and_cannot_be_opened(self):
        for kind in ("csv", "workbook"):
            with self.subTest(kind=kind):
                self.setUp()
                if kind == "csv":
                    self.write("List.csv", "Mark,Name\nTL-02,Quarry tile\n")
                else:
                    self.plain()
                self.call("choose_library")
                publish = self.module["library"].Lease.release

                def and_then_the_project_breaks(lease):
                    publish(lease)
                    self.window.outside.project = lambda: (_ for _ in ()).throw(revit.Refusal("Not now."))
                self.module["library"].Lease.release = and_then_the_project_breaks
                importing = self.call("import_save")["importing"]
                self.assertEqual((importing["failure"], importing["can_save"], self.state["library"]), ("", False, None))
                self.assertIn("is saved in" if kind == "csv" else "has the columns", importing["saved"][0])
                self.assertIn("It could not be opened just now", importing["saved"][1])
                self.assertIn("Not now.", importing["saved"][1])

    def test_what_a_failed_import_left_is_told_apart(self):
        self.plain()
        self.script.files.File.Replace = staticmethod(lambda *args: (_ for _ in ()).throw(IOError("The network is gone.")))
        self.call("choose_library")
        self.assertIn("The network is gone", self.call("import_save")["importing"]["failure"])
        self.assertEqual(self.beside(), ["Finishes.xlsx"], "nothing goes by it, and it can be made again")
        (self.folder / "Finishes.materialsbatch-import-0a1b2c3d.xlsx").write_text("half of it", encoding="utf-8")       # Revit crashed
        self.call("import_close")
        self.plain()
        said = self.call("choose_library")["importing"]["findings"][-1]
        self.assertEqual(said["kind"], "stop")
        self.assertIn("left when an import was cut off: Finishes.materialsbatch-import-0a1b2c3d.xlsx", said["text"])
        self.assertNotIn("applying", said["text"])

    def test_a_save_over_the_target_while_excel_writes(self):
        self.write("List.csv", "Mark,Name\nTL-02,Quarry tile\n")
        old = support.save_library(self.folder / "Harbor.xlsx", TWO)
        self.call("choose_library")
        self.save_as(old)
        self.call("import_target")
        write, self.path = self.script.excel._write_new_xlsx, old

        def slowly(*args, **more):
            write(*args, **more)
            self.rewrite("CP-01", 1, "Somebody's own")
        self.script.excel._write_new_xlsx = slowly
        self.assertIn("Somebody has just saved Harbor.xlsx", self.call("import_save")["importing"]["failure"])
        self.assertEqual((self.in_library()["CP-01"][1], self.beside()), ("Somebody's own", ["Harbor.xlsx", "List.csv"]))

    def test_two_columns_that_could_be_the_name(self):
        path = workbooks.save(self.folder / "Finishes.xlsx", [("Finishes", [["Material Code", "Mark", "Description", "Name"], ["X1", "TL-02", "As shown", "Quarry tile"]])])
        self.pick(path)
        self.call("choose_library")
        self.assertEqual([each["text"] for each in self.state["importing"]["findings"] if "More than one" in each["text"]],
                         ["More than one column could be the Mark: Mark, Material Code. The tool uses Mark.", "More than one column could be the Name: Name, Description. The tool uses Name."])
        self.call("import_save")
        self.call("import_close")
        self.call("edit_mark", "TL-02", "TL-03")
        self.call("edit_name", "TL-02", "Quarry tile, red")
        self.assertEqual(self.apply()["status"], "success")
        self.assertEqual(workbooks.sheets_of(self.module["source"], path)["Finishes"][1][:4], ["X1", "TL-03", "As shown", "Quarry tile, red"])
        self.assertEqual(self.statuses()["TL-03"], "up_to_date")

    def test_names_that_are_taken(self):
        path = self.write("List.csv", "Mark,Name\nTL-02,Quarry tile\n")
        self.call("choose_library")
        (self.folder / "Old.v2.xlsx").write_text("there already", encoding="utf-8")
        self.save_as(self.folder / "Old.v2")
        self.assertIn("a file Old.v2.xlsx already", self.refused("import_target"))
        self.save_as(self.folder / "Old.pending.xlsx")
        self.assertIn("for its own working files", self.refused("import_target"))
        self.save_as(None)
        self.assertIsNone(self.call("import_target"))
        self.assertTrue(path.exists())

    def test_an_import_leaves_the_files_of_an_earlier_run_alone(self):
        self.write("List.csv", "Mark,Name\nTL-02,Quarry tile\n")
        only_one = self.folder / "Harbor.materialsbatch-tmp.xlsx"
        only_one.write_text("the only new version", encoding="utf-8")
        self.call("choose_library")
        self.save_as(self.folder / "Harbor.xlsx")
        self.call("import_target")
        self.assertIn("what was left when applying was cut off", self.call("import_save")["importing"]["failure"])
        self.assertEqual((only_one.read_text(encoding="utf-8"), self.beside()), ("the only new version", ["Harbor.materialsbatch-tmp.xlsx", "List.csv"]))

    def test_an_import_over_a_file_that_is_open_or_that_fails_leaves_nothing_behind(self):
        self.write("List.csv", "Mark,Name\nTL-02,Quarry tile\n")
        old = Path(support.save_library(self.folder / "Harbor.xlsx", TWO))
        before = old.read_bytes()
        self.call("choose_library")
        self.save_as(old)
        self.call("import_target")
        self.script.held.add(str(old))
        self.assertIn("Close Harbor.xlsx in Excel", self.call("import_save")["importing"]["failure"])
        self.script.held.clear()
        publish = self.module["library"].publish
        self.module["library"].publish = lambda *args: (_ for _ in ()).throw(IOError("The network is gone."))
        self.assertIn("The network is gone.", self.call("import_save")["importing"]["failure"])
        self.assertEqual((old.read_bytes(), self.beside()), (before, ["Harbor.xlsx", "List.csv"]))
        self.module["library"].publish = publish
        self.call("import_save")
        self.assertEqual([row["mark"] for row in self.state["rows"] if not row["leftover"]], ["TL-02"])

    def test_an_export_from_a_specification_program(self):
        path = workbooks.save(self.folder / "Export.xlsx", [("Report", [["Project", "Harbor"], [], ["Control #", "Item Description", "Notes"], ["TL-02", "Quarry tile", "Stair"]])])
        self.pick(path)
        importing = self.call("choose_library", "spec_export")["importing"]
        self.assertEqual((importing["kind"], importing["target"]["name"]), ("spec_export", "Export Library.xlsx"))
        self.call("import_save")
        self.path = self.state["library"]["path"]
        self.assertEqual(self.in_library()["TL-02"][:3], ["TL-02", "Quarry tile", "Stair"])

    def test_what_is_open_stays_when_another_file_cannot_be(self):
        path = support.save_library(self.folder / "Finishes.xlsx", TWO)
        self.pick(path, None, self.folder / "Finishes.pending.xlsx", self.folder / "Broken.xlsx", path)
        self.call("choose_library")
        self.assertIsNone(self.window.choose_library())
        self.assertIn("working file", self.refused("choose_library"))
        (self.folder / "Broken.xlsx").write_text("no", encoding="utf-8")
        self.call("choose_library")
        self.assertEqual((self.kinds(), self.state["library"]["name"]), (["stop"], "Finishes.xlsx"))
        self.call("edit_name", "WD-02", "Walnut, waxed")
        self.assertIn("edits first", self.refused("choose_library"))
        self.pick(None, path)
        self.assertIsNone(self.window.choose_library("table", True))
        self.assertEqual(self.window.control.edits(), ["WD-02"], "a canceled dialog costs nothing")
        self.assertEqual(self.call("choose_library", "table", True)["edits"], [])


class SharedTests(ToolCase):
    def shared(self, rows=TWO):
        doc = revit.project(workshared=True)
        return self.open(rows, doc=doc)

    def test_a_material_that_somebody_has_stays_as_it_is(self):
        self.shared()
        self.doc.others[self.doc.made[2].Id.Value] = "ana.reyes"
        self.call("reload")
        self.assertEqual((self.row("CP-01")["owner"], self.row("WD-02")["owner"], self.state["undo"]), ("ana.reyes", "", False))
        done = self.apply()
        self.assertEqual((done["status"], done["undo"], [each["name"] for each in done["applied"]]), ("partial", False, ["_WD-02_Walnut, oiled"]))
        self.assertEqual(done["skipped"], [{"name": "_CP-01_Carpet tile", "reason": "ana.reyes is editing it."}])
        self.assertEqual(self.doc.borrowed_now, [self.doc.made[1].Id.Value], "nothing else is borrowed")

    def test_a_detached_copy_has_nobody_to_ask(self):
        self.shared()
        self.doc.IsDetached, self.doc.central = True, revit.Refusal("There is none.")
        self.call("reload")
        self.assertTrue(self.state["undo"])
        self.assertEqual(self.apply()["status"], "success")

    def test_one_that_is_newer_in_the_central_model(self):
        self.shared()
        self.doc.newer = [self.doc.made[1].Id]
        self.call("edit_mark", "WD-02", "WD-20")
        done = self.apply()
        self.assertIn("Collaborate > Reload Latest", done["skipped"][0]["reason"])
        self.assertEqual((self.state["edits"], "WD-02" in self.in_library()), (["WD-02"], True))
        self.doc.newer = []
        done = self.apply()
        self.assertEqual((done["applied"][0]["name"], done["undo"], "WD-20" in done["undo_note"]), ("_WD-20_Walnut, oiled", True, True))
        self.doc.mine = set()
        self.call("edit_mark", "WD-20", "WD-21")
        done = self.apply()
        self.assertEqual((done["undo"], done["undo_note"]), (False, ""), "nobody should undo that by hand")

    def test_a_project_that_is_behind_makes_nothing(self):
        self.shared([*TWO, support.ROWS[5]])
        self.doc.behind = True
        before = Path(self.path).read_bytes()
        done = self.apply()
        self.assertEqual((done["status"], done["applied"], self.steps(), Path(self.path).read_bytes(), self.doc.borrowed_now), ("failed", [], [], before, []))
        self.assertIn("a material that would be made can be there already", done["message"])
        self.assertIn("Collaborate > Reload Latest", done["message"])
        self.doc.behind = False
        self.assertEqual((self.apply()["status"], self.doc.asked), ("success", 2))

    def test_whether_a_project_is_behind_is_only_asked_when_something_is_made(self):
        self.shared()
        self.doc.behind = True
        self.assertEqual((self.apply()["status"], self.doc.asked), ("success", 0))
        self.shared([*TWO, support.ROWS[5]])
        self.doc.IsDetached = True
        self.call("reload")
        self.assertEqual((self.apply()["status"], self.doc.asked), ("success", 0), "a detached copy has nobody to ask")

    def test_undo_after_a_run_that_borrowed_and_failed(self):
        self.shared()
        self.doc.failures = [("Materials Batch", ("Error", "Not today."))]
        done = self.apply()
        self.assertEqual((done["status"], done["undo"]), ("failed", False))

    def test_a_central_model_that_does_not_answer(self):
        self.shared([*TWO, support.ROWS[5]])
        self.doc.central = revit.Refusal("The central model could not be reached.")
        before = Path(self.path).read_bytes()
        done = self.apply()
        self.assertEqual((done["status"], self.steps(), Path(self.path).read_bytes()), ("failed", [], before), "not even what is new")
        self.assertIn("Try again in a minute", done["message"])

    def test_what_is_borrowed_already_can_be_undone(self):
        self.shared()
        self.doc.mine = {each.Id.Value for each in self.doc.made}
        self.call("reload")
        self.assertTrue(self.state["undo"])
        self.assertTrue(self.apply()["undo"])


if __name__ == "__main__":
    unittest.main()
