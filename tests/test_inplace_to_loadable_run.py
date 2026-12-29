"""InPlace to Loadable, end to end on the stand-in Revit: the choices, the reading, the window's calls and the
run. What only Revit can answer is in the live list at the end of the tool's guide."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from tests.support import revit_families as revit
from tests.support.inplace_to_loadable import TEMPLATES, loaded, selection
from tests.support.revit_families import Arc, Helix, Line, Solid, XYZ
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")


@unittest.skipUnless(os.name == "nt", "The tool saves files by Windows' rules, and Revit runs nowhere else")
class ToolCase(unittest.TestCase):
    def setUp(self):
        self.doc, self.alerts = revit.project(), []
        context = loaded(PROFILE, self.doc, self.alerts)
        self.script = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.choices, self.reader = self.script.choices, self.script.reader
        self.folder = self.script.workspace / "Families"
        self.folder.mkdir()
        self.temporary = self.script.workspace / "temporary"
        self.temporary.mkdir()
        patched = mock.patch.object(tempfile, "tempdir", str(self.temporary))
        patched.start()
        self.addCleanup(patched.stop)

    def original(self, name="Reception Desk"):
        return [e for e in revit.in_place_families(self.doc) if e.Symbol.Family.Name == name][0]

    def add(self, *shapes, category="Casework", **values):
        return self.doc.in_place("New shape", category, list(shapes), **values)

    def open(self, element=None, **picks):
        self.window = self.script.InPlaceToLoadableWindow(self.doc, selection(**picks), element or self.original())
        return self.window

    def submit(self, element=None, template="Casework", name="A desk", **choice):
        window = self.open(element)
        index = [item["name"] for item in window.templates].index(template)
        self.assertEqual(self.send(window, template=index, name=name, **choice), {"accepted": True})
        return window

    def send(self, window, **choice):
        """What the page sends for the original it shows."""
        return window.execute(**dict({"source": window.facts["id"], "template": 0, "name": "A", "folder": str(self.folder)}, **choice))

    def convert(self, element=None, **choice):
        result = self.script.convert(self.doc, self.submit(element, **choice))
        self.assertFalse([made for made in self.doc.Application.opened if made.is_open], "a family document stayed open")
        return result

    def refused(self, reason, element=None, **choice):
        """A run that fails: it says why, and the project and the user's folder are as before. All that can be left is
        the new family, in Windows' temporary folder."""
        before = {key: id(value) for key, value in self.doc.elements.items()}
        files = {path.name: path.read_bytes() for path in self.folder.iterdir()}
        result = self.convert(element, **choice)
        self.assertEqual((result["status"], result["summary"], result["path"]), ("failed", "Nothing was changed", None), result)
        self.assertRegex(result["log"][0], reason)
        self.assertEqual({key: id(value) for key, value in self.doc.elements.items()}, before)
        self.assertEqual({path.name: path.read_bytes() for path in self.folder.iterdir()}, files)
        left = [path.name for path in self.temporary.rglob("*") if path.is_file()]
        self.assertIn(left, ([], [self.window.pending["name"] + ".rfa"]))
        for path in sorted(self.temporary.rglob("*"), reverse=True):
            path.unlink() if path.is_file() else path.rmdir()
        return result

    def placed(self):
        return [e for e in self.doc.all() if isinstance(e, revit.FamilyInstance) and e.point is not None][-1]

    def family_document(self):
        return self.doc.Application.opened[-1]


class ChoiceTests(ToolCase):
    def test_the_list_starts_with_revits_own_folder_and_leaves_out_what_needs_a_host(self):
        listed = self.open().templates
        alone = [name for name in TEMPLATES if name not in ("Casework wall based", "Door", "Generic Model face based", "Profile")]
        self.assertEqual([t["name"] for t in listed], alone + ["Metric " + name for name in alone])
        self.assertEqual({t["group"] for t in listed}, {"English-Imperial", "English"})

    def test_another_language_is_listed_when_revit_is_set_to_it_or_there_is_nothing_else(self):
        base = str(self.script.workspace)
        german = os.path.join(base, "Autodesk", "RVT 2026", "Family Templates", "German")
        self.assertEqual(self.choices.list_templates(german, base, "2026")[0]["name"], "Allgemeines Modell")
        self.assertEqual(self.choices.list_templates(os.path.join(german, "Allgemeines Modell.rft"), None, "2026")[0]["group"], "German")
        self.assertEqual(self.choices.list_templates("", None, "2026"), [])
        with tempfile.TemporaryDirectory() as only_german:
            folder = Path(only_german, "Autodesk/RVT 2026/Family Templates/German")
            folder.mkdir(parents=True)
            (folder / "Leuchten.rft").write_bytes(b"")
            self.assertEqual([t["name"] for t in self.choices.list_templates("", only_german, "2026")], ["Leuchten"])

    def test_the_suggestion_is_the_originals_category_then_a_generic_model(self):
        def suggested(categories, *names):
            index = self.choices.suggest_template([{"name": name} for name in names], categories)
            return None if index is None else names[index]
        for category, template in (("Furniture Systems", "Metric Furniture System"), ("Casework", "Casework"),
                                   ("Mobilier", "Mobilier métrique"), ("Meubles de rangement", "Meubles de rangement métriques"),
                                   ("Mobiliario", "Mobiliario métrico"), ("Leuchten", "Leuchten"), ("家具", "公制家具"), ("家具", "家具(メートル単位)")):
            self.assertEqual(suggested([category], "Metric Generic Model", "Metric Furniture", template), template)
        for generic in ("Metric Generic Model", "Modèle générique métrique", "Allgemeines Modell", "Modelo genérico métrico",
                        "Modello generico metrico", "Model ogólny (metryczny)", "Obecný model", "Метрическая система, типовая модель",
                        "一般モデル(メートル単位)", "미터법 일반 모델", "公制常规模型", "公制通用模型"):
            self.assertEqual(suggested(["Walls", ""], "Metric Furniture", generic + " adaptive", generic), generic)
        self.assertIsNone(suggested(["Walls"], "Furniture"))

    def test_a_suggested_name_is_one_that_can_be_used(self):
        suggest = self.choices.suggest_name
        self.assertEqual(suggest("24017", "Desk", []), "24017_Desk")
        self.assertEqual(suggest(None, "Desk", []), "000_Desk")
        self.assertEqual(suggest(" 24/017 ", "Desk: 6'-0\" <A>. ", []), "24-017_Desk- 6'-0- -A-")
        self.assertEqual(suggest("1", "Desk", ["1_DESK", "1_Desk_Copy"]), "1_Desk_Copy2")
        for name in (suggest("24/017", "Desk: <A>.", []), suggest("", "...", [])):
            self.assertIsNone(self.choices.name_problem(name, []), name)

    def test_a_name_has_to_do_for_revit_and_for_windows(self):
        problem = self.choices.name_problem
        for name, words in (("", "Give"), ("   ", "Give"), ("a/b", "characters: /$"), ("a`b?", r"characters: \? `$"), ("a\tb", "doesn't show"),
                            (" a", "space"), ("a.", "period"), ("a.rfa", "Leave out .rfa"), ("Nul", "Windows"), ("com1.x", "Windows"),
                            ("DESK", "already has")):
            self.assertRegex(problem(name, ["Desk"]) or "", words, name)
        for name in ("Desk 2", "24017_Möbel – groß", "a.b"):
            self.assertIsNone(problem(name, ["Desk"]))

    def test_a_folder_has_to_be_one_that_can_be_reached(self):
        problem, here = self.choices.folder_problem, str(self.folder)
        (self.folder / "file").write_bytes(b"")
        for folder, words in (("", "Choose"), ("  ", "Choose"), ("Families", "whole path"), ("C:", "whole path"), ("C:Families", "whole path"),
                              (here + "\\a?b", "can't have"), (str(self.folder / "file"), "is a file"), (here + "\\file\\sub", "is a file"),
                              ("\\\\no-such-server-here\\share\\x", "can't be reached"), (here + "\\" + "a" * 250, "too long")):
            self.assertRegex(problem(folder, "Desk") or "", words, folder)
        self.assertIsNone(problem(here, "Desk"))
        self.assertIsNone(problem(here + "\\new\\deeper", "Desk"))
        self.assertEqual(self.choices.nearest_folder(here + "\\new\\deeper"), here)

    def test_a_project_without_a_folder_saves_to_documents(self):
        self.assertEqual(self.choices.default_folder(str(self.folder / "Tower.rvt"), "documents"), str(self.folder))
        for path in ("", "Autodesk Docs://Tower/Tower.rvt"):
            self.assertEqual(self.choices.default_folder(path, "documents"), "documents")


class ReadingTests(ToolCase):
    def test_what_is_copied_and_what_is_not(self):
        facts = self.open().facts
        self.assertEqual((facts["name"], facts["category"], facts["problem"]), ("Reception Desk", "Casework", None))
        self.assertEqual((facts["kept"], facts["size"]), (["4 solids", "2 lines"], ["8' - 0\"", "3' - 0\"", "3' - 6\""]))
        self.assertEqual(facts["subcategories"], ["Countertop", "Panels"])         # and not the category itself
        self.assertEqual([(row["what"], row["names"]) for row in facts["left_behind"]],
                         [("2 materials", ["Oak, white", "Steel, blackened"]), ("1 mesh", [])])
        self.assertEqual(facts["goes_with"], [{"name": "Casework Tags", "count": 1}, {"name": "Dimensions", "count": 2}])

    def test_open_surfaces_and_shapes_inside_shapes_are_found(self):
        sheet = Solid(XYZ(0, 0, 0), XYZ(1, 1, 0))
        element = self.add(sheet, revit.GeometryInstance([Solid(XYZ(0, 0, 0), XYZ(1, 1, 1))]), revit.PolyLine(XYZ(), XYZ(1, 1, 0)))
        facts = self.open(element).facts
        self.assertEqual((facts["kept"], [row["what"] for row in facts["left_behind"]]), (["1 solid"], ["1 open surface", "1 polyline"]))

    def test_a_turned_box_is_measured_by_all_its_corners(self):
        half = 0.5 ** 0.5
        turned = revit.Transform(XYZ(), XYZ(half, half), XYZ(-half, half))
        box = revit.plain(Transform=turned, Min=XYZ(), Max=XYZ(10, 10, 3))
        with mock.patch.object(revit.GeometryElement, "GetBoundingBox", lambda shapes: box):
            found = self.reader.read_geometry(self.doc, self.original())
        self.assertEqual([round(side, 3) for side in found.size] + [round(found.corner.X, 3)], [14.142, 14.142, 3, -7.071])

    def test_a_panel_without_a_type_is_no_in_place_family(self):
        panel = self.original("Lobby Bench")
        panel.Symbol = None
        self.assertFalse(self.reader.is_in_place(panel))

    def test_a_family_it_hosts_goes_with_it_and_its_own_parts_do_not(self):
        element = self.original()
        outlet = revit.FamilyInstance(self.doc, self.original("Lobby Bench").Symbol, XYZ())
        part = revit.FamilyInstance(self.doc, self.original("Lobby Bench").Symbol, XYZ())
        outlet.Host = element
        element.dependents, element.parts = [outlet], element.parts + [part]
        self.assertEqual(self.open(element).facts["goes_with"], [{"name": "Furniture", "count": 1}])

    def test_what_is_not_in_a_view_and_not_part_of_it_is_listed_too(self):
        element = self.original()
        element.dependents = [revit.Constraint(self.doc), revit.CurveElement(self.doc)]
        self.assertEqual(self.open(element).facts["goes_with"], [{"name": "Constraints", "count": 1}, {"name": "Lines", "count": 1}])

    def test_nothing_to_copy_is_a_problem(self):
        window = self.open(self.original("Empty"))
        self.assertRegex(window.facts["problem"], "no solids or lines")
        with self.assertRaisesRegex(ValueError, "no solids or lines"):
            self.send(window)

    def test_a_design_option_that_is_not_the_active_one_is_a_problem(self):
        option = revit.DesignOption(self.doc, "Curved desk")
        element = self.original()
        element.DesignOption = option
        self.assertRegex(self.open(element).facts["problem"], "in the design option 'Curved desk', and the main model is active")
        self.doc.active_option = option
        self.assertIsNone(self.open(element).facts["problem"])
        self.assertRegex(self.open(self.original("Lobby Bench")).facts["problem"], "in the main model, and the design option 'Curved desk'")

    def test_an_original_that_cannot_be_deleted_says_why(self):
        element = self.original()
        self.doc.IsWorkshared = True
        self.assertIsNone(self.open(element).facts["delete_problem"])
        self.doc.updated.add(element.Id.Value)
        self.assertRegex(self.open(element).facts["delete_problem"], "Reload Latest")
        self.doc.owners[element.Id.Value] = "J. Rivera"
        self.assertEqual(self.open(element).facts["delete_problem"], "J. Rivera is editing it.")
        element.GroupId = revit.ElementId(5)
        window = self.open(element)
        self.assertRegex(window.facts["delete_problem"], "in a group")
        with self.assertRaisesRegex(ValueError, "in a group"):
            self.send(window, delete=True)


class WindowTests(ToolCase):
    def test_the_page_starts_with_choices_that_would_run(self):
        self.doc.PathName = str(self.folder / "Tower.rvt")
        window = self.open()
        data = window.init_data()
        self.assertEqual((data["name"], data["folder"], data["templates"][data["template"]]),
                         ("24017_Reception Desk", str(self.folder), {"name": "Casework", "group": "English-Imperial", "suits": True, "stands_alone": True}))
        self.assertEqual(self.send(window, template=data["template"], name=data["name"], folder=data["folder"]), {"accepted": True})
        with self.assertRaisesRegex(ValueError, "already been started"):
            self.send(window, name="B")

    def test_another_original_brings_its_own_suggestions(self):
        bench = self.original("Lobby Bench")
        window = self.open(picks=[bench])
        data = window.change_source()
        self.assertEqual((data["source"]["name"], data["name"], data["templates"][data["template"]]["name"]),
                         ("Lobby Bench", "24017_Lobby Bench", "Furniture"))
        self.assertNotIn("folder", data)
        self.assertEqual((window.element, window.hidden), (bench, 1))
        lines = self.open(self.original("Soffit Lines")).init_data()
        self.assertEqual(lines["templates"][lines["template"]], {"name": "Generic Model", "group": "English-Imperial", "suits": False, "stands_alone": True})

    def test_a_pick_that_does_not_happen_changes_nothing(self):
        from Autodesk.Revit.Exceptions import InvalidOperationException, OperationCanceledException
        window = self.open(picks=[OperationCanceledException(), InvalidOperationException("no")])
        element = window.element
        self.assertEqual(window.change_source(), {"canceled": True})
        with self.assertRaisesRegex(ValueError, "can't pick elements in this view"):
            window.change_source()
        self.script.revit.doc = revit.Document("Other")
        with self.assertRaisesRegex(ValueError, "Another project is active"):
            window.change_source()
        self.assertIs(window.element, element)

    def test_another_original_is_taken_whole_or_not_at_all(self):
        window = self.open(picks=[self.original("Lobby Bench")] * 2)
        desk = window.element
        with mock.patch.object(self.reader, "category_names", side_effect=RuntimeError("no category")):
            with self.assertRaises(RuntimeError):
                window.change_source()
        self.assertEqual((window.element, window.facts["name"]), (desk, "Reception Desk"))
        shown = window.facts["id"]
        window.change_source()
        with self.assertRaisesRegex(ValueError, "lost track"):          # a page that never heard about it
            self.send(window, source=shown)
        with self.assertRaisesRegex(ValueError, "lost track"):
            self.send(window, source=None)

    def test_browse_adds_a_template_once(self):
        window = self.open()
        count = len(window.templates)
        path = str(self.script.workspace / "Office hosted.rft")
        with mock.patch.object(self.script.forms, "pick_file", create=True, side_effect=[path, path.upper(), window.templates[2]["path"], None]):
            for _ in range(2):
                answer = window.browse_template()
                self.assertEqual((answer["template"], len(answer["templates"])), (count, count + 1))
                self.assertEqual((answer["templates"][-1]["name"], answer["templates"][-1]["stands_alone"]), ("Office hosted", False))
            self.assertEqual(window.browse_template()["template"], 2)
            self.assertEqual(window.browse_template(), {"canceled": True})
        with mock.patch.object(self.script.forms, "pick_folder", create=True, side_effect=["C:\\Families", None]):
            self.assertEqual((window.browse_folder(), window.browse_folder()), ({"folder": "C:\\Families"}, {"canceled": True}))

    def test_a_name_and_a_folder_are_checked_as_they_are_typed(self):
        window, here = self.open(), str(self.folder)
        fine = {"name_problem": None, "folder_problem": None, "free_name": None, "exists": False, "new_folder": False}
        self.assertEqual(window.check("Desk", here), fine)
        self.assertEqual(window.check("Desk", here + "\\new"), dict(fine, new_folder=True))
        (self.folder / "Desk.rfa").write_bytes(b"old")
        self.assertEqual(window.check("Desk", here), dict(fine, exists=True))
        taken = window.check("lobby bench", here)
        self.assertEqual((taken["free_name"], bool(taken["name_problem"])), ("lobby bench_Copy", True))
        self.assertFalse(window.check("Desk", "")["exists"])

    def test_nothing_is_kept_that_could_not_run(self):
        window = self.open()
        (self.folder / "Desk.rfa").write_bytes(b"old")
        for words, choice in (("Choose a family template", {"template": None}), ("Choose a family template", {"template": True}),
                              ("Choose a family template", {"template": 99}), ("Choose a family template", {"template": -1}),
                              ("already has a family", {"name": "Lobby Bench"}), ("Choose a folder", {"folder": ""}),
                              ("already a file", {"name": "Desk"}), ("already a file", {"name": "Desk", "replace": "yes"})):
            with self.subTest(choice), self.assertRaisesRegex(ValueError, words):
                self.send(window, **choice)
        os.remove(window.templates[0]["path"])
        with self.assertRaisesRegex(ValueError, "no longer there"):
            self.send(window)
        self.assertIsNone(window.pending)


class RunTests(ToolCase):
    def test_the_new_family_takes_the_originals_place_and_the_original_stays(self):
        result = self.convert()
        made, placed = self.family_document(), self.placed()
        self.assertEqual((result["status"], result["summary"]), ("success", "Placed 'A desk' where the original is"))
        self.assertEqual(result["path"], str(self.folder / "A desk.rfa"))
        self.assertEqual((self.folder / "A desk.rfa").read_bytes(), b"family")
        self.assertEqual((placed.Symbol.Family.Name, placed.Category.Name), ("A desk", "Casework"))
        self.assertEqual((placed.point.X, placed.point.Y, placed.point.Z), (10, 20, 0))
        solids = [form for form in made.forms if isinstance(form, revit.FreeForm)]
        self.assertEqual([form.Subcategory.Name for form in solids], ["Countertop", "Panels", "Panels", "Casework"])
        self.assertEqual((solids[0].solid.low.X, solids[0].solid.low.Z, len(made.forms) - len(solids)), (0, 3, 2))
        # One instance setting, for every solid.
        self.assertEqual((made.parameters[-1].Definition.Name, made.parameters[-1].is_instance), ("Material", True))
        self.assertEqual([shared for _, shared in made.links], [made.parameters[-1]] * 4)
        self.assertIn(self.original(), self.doc.all())
        self.assertEqual(self.doc.events, ["start InPlace to Loadable", "commit InPlace to Loadable", "one step: InPlace to Loadable"])
        self.assertEqual((self.doc.modal, made.modal), ([True], [True]))
        self.assertEqual((placed.LevelId, "Level: Level 1" in result["log"]), (self.doc.levels[0].Id, True))
        self.assertEqual(list(self.temporary.iterdir()), [])

    def test_delete_takes_the_original_and_what_goes_with_it_and_says_so(self):
        element = self.original()
        element.Pinned = True
        gone = [element] + element.own + element.dependents
        result = self.convert(element, delete=True)
        self.assertEqual((result["status"], result["summary"]), ("success", "Placed 'A desk' where the original was"))
        self.assertFalse(set(map(id, gone)) & set(map(id, self.doc.all())))
        self.assertIn("The original was deleted. With it: Casework Tags (1) and Dimensions (2).", result["log"])
        self.assertIn("Not copied: 2 materials (Oak, white; Steel, blackened)", result["log"])

    def test_a_family_that_lands_elsewhere_is_moved_to_the_original(self):
        self.doc.shift = XYZ(0, 0, 3.5)
        self.assertEqual(self.convert()["status"], "success")
        self.assertEqual((self.placed().point.X, round(self.placed().point.Z, 9)), (10, 0))

    def test_it_goes_on_the_originals_level_or_the_closest_one_below(self):
        def level(name, **values):
            self.convert(self.add(Solid(XYZ(0, 0, 13), XYZ(1, 1, 14)), **values), name=name)
            self.assertEqual(round(self.placed().point.Z, 9), 13)
            return self.doc.GetElement(self.placed().LevelId).Name
        self.assertEqual(level("A"), "Level 2")
        self.assertEqual(level("B", LevelId=self.doc.levels[0].Id), "Level 1")
        self.convert(self.add(Solid(XYZ(0, 0, -9), XYZ(1, 1, -8))), name="C")               # below them all
        self.assertEqual(self.placed().LevelId, self.doc.levels[0].Id)
        for each in self.doc.levels:
            del self.doc.elements[each.Id.Value]
        self.refused("no level to place", name="D")

    def test_a_family_that_will_not_go_there_changes_nothing(self):
        self.doc.shift = XYZ(1, 0, 0)
        with mock.patch.object(self.script.run.DB.ElementTransformUtils, "MoveElement", lambda *args: None):
            self.refused("could not be put where the original is", delete=True)

    def test_a_template_with_a_shape_of_its_own_changes_nothing(self):
        app = self.doc.Application
        app.extra = Solid(XYZ(), XYZ(1, 1, 1))
        self.refused("came out larger than the original", delete=True)
        app.extra = None
        with mock.patch.object(revit.FreeForm, "solid", property(lambda form: Solid(XYZ(), XYZ(1, 1, 1)), lambda form, value: None), create=True):
            self.refused("came out smaller than the original", delete=True)

    def test_what_revit_refuses_changes_nothing(self):
        app = self.doc.Application
        app.refuses = "The solid is not valid."
        self.refused("could not copy solid 1 of 4: The solid is not valid.", delete=True)
        self.assertEqual(self.doc.events, [])                                   # the project was never written to
        app.holds = 1                                                            # an add-in refuses once
        self.assertEqual(len(self.refused("could not copy solid 1 of 4")["log"]), 1)
        app.refuses, app.holds = None, 2
        self.assertEqual(len(self.refused("did not close the new family", delete=True)["log"]), 1)
        self.assertEqual(self.doc.events, [])
        app.fails_to_save = "No room."
        self.refused("Revit stopped the conversion: No room.")
        app.fails_to_save, app.placement = None, "OneLevelBasedHosted"
        self.refused("needs a host")
        app.placement = "OneLevelBased"
        self.doc.statuses["InPlace to Loadable"] = "RolledBack"
        self.refused("did not keep the change", delete=True)
        with mock.patch.object(app, "NewFamilyDocument", return_value=None):
            self.refused("could not make a family from this template")

    def test_a_family_that_stays_open_is_mentioned(self):
        app = self.doc.Application
        app.refuses, app.holds = "The solid is not valid.", 9
        window = self.submit()
        log = self.script.convert(self.doc, window)["log"]
        self.assertRegex(log[0], "could not copy solid")
        self.assertRegex(log[1], "still has the unfinished family open")
        self.assertTrue(self.family_document().is_open)

    def test_a_family_that_arrived_under_the_same_name_is_left_alone(self):
        self.submit()
        arrived = revit.Family(self.doc, "A Desk", self.doc.category("Casework"))
        desk = self.window.element
        result = self.script.run.convert(self.doc, desk, self.reader.read_geometry(self.doc, desk), self.window.pending)
        self.assertEqual((result["status"], result["log"]), ("failed", ["Revit did not load the new family."]))
        self.assertEqual([e for e in self.doc.all() if isinstance(e, revit.Family) and e.Name.lower() == "a desk"], [arrived])

    def test_what_revit_does_as_it_commits_is_checked_and_taken_back(self):
        def remove(newest):
            del self.doc.elements[newest.Id.Value]

        def move(newest):
            newest.point = newest.point + XYZ(1, 0, 0)
        for change, reason in ((remove, "removed the new family again"), (move, "could not be put where the original is")):
            self.doc.at_commit = change
            self.refused(reason, delete=True)
            self.assertEqual(self.doc.events[-1], "taken back: InPlace to Loadable")

    def test_the_originals_fate_is_the_one_that_was_decided(self):
        element, doc = self.original(), self.doc

        def lose(newest):
            for each in [element] + element.own + element.dependents:
                doc.elements.pop(each.Id.Value, None)

        def other_workset(newest):
            newest.WorksetId = revit.plain(IntegerValue=8)
        doc.IsWorkshared, element.WorksetId = True, revit.plain(IntegerValue=7)
        doc.at_commit = lose
        self.refused("Revit removed the original as it saved the change")
        doc.at_commit = other_workset
        self.refused("changed the new family as it saved it.* the original's workset", delete=True)
        result = self.convert()                             # with Keep, there is nothing to lose
        self.assertEqual((result["status"], result["log"][0]), ("partial", "Revit did not put the new family on the original's workset."))

    def test_every_piece_is_accounted_for_and_not_only_their_sum(self):
        large, small = Solid(XYZ(), XYZ(10, 10, 10)), Solid(XYZ(4, 4, 4), XYZ(4.5, 4.5, 4.5))
        element, save = self.add(large, small), revit.FamilyDocument.SaveAs

        def without_the_small_one(made, path, options):
            made.forms.pop()
            save(made, path, options)
        with mock.patch.object(revit.FamilyDocument, "SaveAs", without_the_small_one):
            result = self.convert(element, delete=True)     # an eight-thousandth of the volume, and in the middle
        self.assertEqual((result["status"], result["log"][:2]), ("partial", [
            "Not every solid and line of the original was found again in the new family. Compare them.", "Because of this, the original was kept."]))
        self.assertIn(element, self.doc.all())

        def loses_it_later(newest):
            newest.Symbol.Family.shapes.pop()
        self.doc.at_commit = loses_it_later
        self.refused("changed the new family as it saved it", element, delete=True, name="B")

    def test_a_templates_own_line_does_not_move_the_copy(self):
        soffit = self.original("Soffit Lines")
        self.doc.Application.extra = Line(XYZ(0, 0, 0), XYZ(4, 0, 0))
        self.assertEqual(self.convert(soffit, delete=True, template="Generic Model")["status"], "success")
        self.assertEqual([round(getattr(self.placed().point, axis), 9) for axis in "XYZ"], [0, 0, 9])

    def test_pieces_that_look_alike_are_told_apart_by_where_they_are(self):
        legs = [Solid(XYZ(x, y, 0), XYZ(x + 0.25, y + 0.25, 3)) for x in (0, 4, 9) for y in (0, 2)]
        self.doc.shift = XYZ(4, 0, 0)                       # one leg lands on another's place
        self.assertEqual(self.convert(self.add(*legs), delete=True)["status"], "success")
        self.assertEqual((round(self.placed().point.X, 9), round(self.placed().point.Y, 9)), (0, 0))

    def test_a_cancel_in_revit_ends_the_run(self):
        from Autodesk.Revit.Exceptions import OperationCanceledException
        db = self.script.run.DB

        def cancel(*args):
            raise OperationCanceledException()
        self.doc.IsWorkshared, self.original().WorksetId = True, revit.plain(IntegerValue=7)
        for owner, name in ((db.FreeFormElement, "Create"), (db.SketchPlane, "Create"), (revit.FamilyInstance, "get_Parameter"),
                            (self.doc, "Delete"), (self.doc, "LoadFamily")):
            with self.subTest(name), mock.patch.object(owner, name, cancel):
                self.refused("canceled in Revit", delete=True)

    def test_a_refused_delete_keeps_the_original_as_it_was(self):
        element = self.original()
        element.Pinned = True
        self.doc.hidden = [revit.Constraint(self.doc)]
        self.assertEqual(self.convert(element, delete=True)["status"], "partial")
        self.assertTrue(element.Pinned)
        with mock.patch.object(self.doc, "Delete", side_effect=ValueError("ElementId cannot be deleted.")):
            result = self.convert(element, delete=True, name="B")
        self.assertEqual((result["status"], result["log"][0]), ("partial", "Revit could not delete the original: ElementId cannot be deleted."))
        self.assertTrue(element.Pinned and element in self.doc.all())

    def test_a_run_that_is_taken_back_shows_none_of_revits_messages(self):
        self.doc.Application.extra = Solid(XYZ(), XYZ(1, 1, 1))
        self.refused("came out larger")
        self.assertEqual((self.doc.quiet, self.doc.modal), ([True], [True]))

    def test_lines_alone_make_a_family_and_a_full_circle_is_one(self):
        result = self.convert(self.add(Line(XYZ(1, 1, 1), XYZ(4, 1, 1)), Line(XYZ(4, 1, 1), XYZ(4, 1, 9)), Arc(XYZ(2, 2, 1), 0.5), Arc(XYZ(2, 2, 1), 1, sweep=2)))
        self.assertEqual((result["status"], len(self.family_document().forms)), ("success", 4))
        self.assertIn("Copied: 4 lines", result["log"])
        self.assertEqual(len(self.family_document().parameters), 1)             # no solids, so no Material setting

    def test_a_flat_spline_is_copied_whatever_its_bends(self):
        self.assertEqual(self.convert(self.add(revit.Wave(XYZ(1, 1, 5), 4)))["status"], "success")

    def test_a_line_in_no_plane_is_left_out_and_keeps_the_original(self):
        bent = Helix(XYZ(0, 0, 0), 1, 2)
        element = self.add(Solid(XYZ(), XYZ(1, 1, 1)), Line(XYZ(), XYZ(2, 0, 0)), bent)
        result = self.convert(element, delete=True)
        self.assertEqual(result["status"], "partial")
        self.assertRegex(result["log"][0], "^1 line could not be copied. ")
        self.assertEqual(result["log"][1], "Because of this, the original was kept.")
        self.assertIn("Copied: 1 solid and 1 line", result["log"])
        self.assertEqual(len(self.family_document().planes), 1)                 # and no sketch plane for the one left out
        self.assertIn(element, self.doc.all())
        # The same for lines alone: what was copied is what has to match.
        self.assertEqual(self.convert(self.add(Line(XYZ(), XYZ(2, 0, 0)), bent), name="B")["status"], "partial")
        self.refused("could not copy any of the lines", self.add(bent), name="C")

    def test_a_line_that_goes_missing_quietly_keeps_the_original(self):
        self.doc.Application.refuses_lines = True               # NewModelCurve may answer with nothing
        result = self.convert(delete=True)
        self.assertEqual((result["status"], result["log"][:2]), ("partial", [
            "2 lines could not be copied. A family takes lines that lie in one plane and aren't tiny.", "Because of this, the original was kept."]))
        self.assertIn("Copied: 4 solids", result["log"])
        self.doc.Application.refuses_lines = False
        save = revit.FamilyDocument.SaveAs

        def without_the_last(made, path, options):
            made.forms.pop()
            save(made, path, options)
        with mock.patch.object(revit.FamilyDocument, "SaveAs", without_the_last):
            result = self.convert(delete=True, name="B")
            self.assertRegex(" ".join(result["log"][:2]), "Not every solid and line .* Because of this, the original was kept")
            self.assertFalse([line for line in result["log"] if line.startswith("Copied")], "no claim about what is in it")
            self.refused("without all of the original's lines", self.original("Soffit Lines"), delete=True, name="C")

    def test_a_solid_without_the_material_setting_is_reported(self):
        self.doc.Application.links_materials = False
        result = self.convert(delete=True)
        self.assertEqual((result["status"], result["log"][0]), ("partial", "The family's Material setting has no effect on 4 solids."))
        self.assertTrue(result["summary"].endswith("was"))

    def test_a_file_is_replaced_only_after_the_run_has_worked(self):
        file = self.folder / "A desk.rfa"
        file.write_bytes(b"old")
        self.doc.Application.refuses = "No."
        self.refused("No.", replace=True)
        self.doc.Application.refuses = None
        self.assertEqual(self.convert(replace=True)["status"], "success")
        self.assertEqual((file.read_bytes(), list(self.folder.iterdir())), (b"family", [file]))

    def test_a_copy_that_breaks_off_does_not_cost_the_file_that_was_there(self):
        file, api = self.folder / "A desk.rfa", self.script.run.File
        file.write_bytes(b"old")

        for name in ("Move", "Replace"):
            with mock.patch.object(api, name, mock.Mock(side_effect=IOError("The network name is no longer available"))):
                result = self.convert(name="A desk", replace=True)
            self.assertEqual((result["status"], file.read_bytes(), list(self.folder.iterdir())), ("partial", b"old", [file]))
            self.assertEqual(Path(result["log"][1].split(": ", 1)[1]).read_bytes(), b"family")
            family = [e for e in self.doc.all() if isinstance(e, revit.Family) and e.Name == "A desk"][0]
            for each in (self.placed(), family.symbol, family):
                del self.doc.elements[each.Id.Value]

    def test_a_file_that_appeared_meanwhile_stops_the_run(self):
        window = self.submit()
        (self.folder / "A desk.rfa").write_bytes(b"new")
        result = self.script.convert(self.doc, window)
        self.assertRegex(result["log"][0], "already a file")
        self.assertEqual(((self.folder / "A desk.rfa").read_bytes(), self.doc.events), (b"new", []))

    def test_a_folder_that_went_away_stops_the_run_first(self):
        window = self.submit(delete=True)
        window.pending["folder"] = "\\\\no-such-server-here\\share\\Families"
        result = self.script.convert(self.doc, window)
        self.assertRegex(result["log"][0], "can't be reached")
        self.assertEqual(self.doc.events, [])

    def test_a_folder_that_cannot_be_written_to_stops_the_run_first(self):
        with mock.patch.object(tempfile, "TemporaryFile", side_effect=OSError("Access is denied")):
            self.refused("You can't save files in")
        (self.folder / "A desk.rfa").write_bytes(b"old")
        os.chmod(self.folder / "A desk.rfa", 0o444)
        self.addCleanup(os.chmod, self.folder / "A desk.rfa", 0o666)
        self.refused("read-only", replace=True)

    def test_a_file_that_cannot_be_saved_at_the_end_is_not_lost(self):
        with mock.patch.object(self.script.run.File, "Move", side_effect=IOError("The network path was not found")):
            result = self.convert(delete=True)
        self.assertEqual((result["status"], result["path"]), ("partial", None))
        self.assertRegex(result["log"][0], "could not be saved in .*network path")
        self.assertEqual(Path(result["log"][1].split(": ", 1)[1]).read_bytes(), b"family")

    def test_a_file_that_appears_during_the_run_is_not_replaced(self):
        file, make = self.folder / "A desk.rfa", self.doc.Application.NewFamilyDocument

        def meanwhile(template):
            file.write_bytes(b"someone else's")
            return make(template)
        with mock.patch.object(self.doc.Application, "NewFamilyDocument", meanwhile):
            result = self.convert()
        self.assertEqual((result["status"], result["path"], file.read_bytes()), ("partial", None, b"someone else's"))

    def test_a_new_folder_is_made_only_at_the_end(self):
        self.folder = self.folder / "2026" / "Desks"
        window = self.submit()
        self.assertFalse(self.folder.exists())
        self.assertEqual(self.script.convert(self.doc, window)["status"], "success")
        self.assertTrue((self.folder / "A desk.rfa").is_file())

    def test_the_new_family_gets_the_originals_phases_and_workset(self):
        element, doc = self.original(), self.doc
        existing, later = revit.Phase(doc, "Existing"), revit.Phase(doc, "Later")
        element.CreatedPhaseId, element.DemolishedPhaseId = existing.Id, later.Id
        doc.IsWorkshared, element.WorksetId = True, revit.plain(IntegerValue=7)
        self.assertEqual(self.convert()["status"], "success")
        placed = self.placed()
        self.assertEqual((placed.CreatedPhaseId, placed.DemolishedPhaseId, placed.WorksetId.IntegerValue), (existing.Id, later.Id, 7))
        doc.closed_worksets = (7,)
        result = self.convert(name="B")
        self.assertEqual((result["status"], result["log"][0]), ("partial", "Revit did not put the new family on the original's workset."))
        # Not where the original was, so the original is still needed.
        result = self.convert(name="C", delete=True)
        self.assertEqual((result["log"][1], element in doc.all()), ("Because of this, the original was kept.", True))
        doc.closed_worksets = ()
        with mock.patch.object(revit.FamilyInstance, "DemolishedPhaseId", revit.NONE, create=True), \
                mock.patch.object(revit.FamilyInstance, "__setattr__", lambda e, k, v: None if k == "DemolishedPhaseId" else object.__setattr__(e, k, v)):
            result = self.convert(name="D", delete=True)
        self.assertEqual((result["log"][:2], element in doc.all()), (
            ["Revit did not give the new family the original's phases.", "Because of this, the original was kept."], True))

    def test_what_the_window_did_not_list_is_not_deleted(self):
        bench = self.original("Lobby Bench")
        self.assertEqual(self.script.run.reason_to_keep(self.doc, bench.Id, [{"name": "Dimensions", "count": 1}]),
                         "Deleting the original would no longer delete anything with it, which is not what the window listed.")
        self.assertIsNone(self.script.run.reason_to_keep(self.doc, bench.Id, []))
        element = self.original()
        self.doc.hidden = [revit.Constraint(self.doc)]
        result = self.convert(element, delete=True)
        self.assertEqual((result["status"], result["log"][:2]), ("partial", [
            "Deleting the original would also delete Casework Tags (1), Constraints (1) and Dimensions (2), which is not what the window listed.",
            "Because of this, the original was kept."]))
        self.assertIn(element, self.doc.all())
        self.assertIn(self.doc.hidden[0], self.doc.all())
        self.assertNotIn("delete Reception Desk", self.doc.events)

    def test_a_template_with_a_material_setting_keeps_it(self):
        self.doc.Application.parameters = ["Material"]
        self.convert()
        self.assertEqual([p.Definition.Name for p in self.family_document().parameters], ["Material", "Material_Copy"])

    def test_the_result_says_when_the_category_changed(self):
        self.assertIn("Category: Generic Models (the original is Casework)", self.convert(template="Generic Model")["log"])

    def test_a_project_that_changed_is_not_converted(self):
        element = self.original()

        def edited():           # Revit says so for every change, and nothing else has to notice
            self.window.project_changed(None, revit.plain(GetDocument=staticmethod(lambda: self.doc)))
        for change in (edited, lambda: element.dependents.pop(), lambda: revit.Family(self.doc, "A desk", self.doc.category("Casework")),
                       lambda: setattr(self.script.revit, "doc", revit.Document("Other")), lambda: setattr(element, "IsValidObject", False)):
            window = self.submit(element, name="A desk")
            change()
            del self.alerts[:]
            self.assertIsNone(self.script.convert(self.doc, window))
            self.assertEqual((self.alerts, self.doc.events), ([self.script.CHANGED], []))
            for family in [e for e in self.doc.all() if e._name == "A desk"]:
                del self.doc.elements[family.Id.Value]
            self.script.revit.doc = self.doc


class CommandTests(ToolCase):
    def start(self, selected=(), picks=(), ask=False, meanwhile=None):
        """Run the button. The window's page is a user who presses the button at once. Returns the files opened."""
        opened = []
        self.script.revit.uidoc = selection(picks, selected)
        self.script.HOST_APP.uiapp.OpenAndActivateDocument = staticmethod(opened.append)

        def press(window):
            data = window.init_data()
            if meanwhile:
                meanwhile(window)
            self.send(window, source=window.facts["id"], template=data["template"], name=data["name"])
        with mock.patch.object(self.script.InPlaceToLoadableWindow, "show", press, create=True), \
                mock.patch.object(self.script, "show_result", side_effect=lambda result: self.results.append(result) or ask):
            self.results = []
            self.script.main()
        return opened

    def test_one_selected_family_is_used_and_anything_else_asks(self):
        desk, bench = self.original(), self.original("Lobby Bench")
        self.start(selected=[bench])
        self.assertEqual(self.results[0]["path"], str(self.folder / "24017_Lobby Bench.rfa"))
        for selected in ([], [desk, bench], [self.doc.view]):
            self.start(selected=selected, picks=[desk])
            self.assertIn("Reception Desk", self.results[0]["path"])

    def test_a_change_to_the_project_while_the_window_is_open_stops_the_run(self):
        changed = self.doc.Application.DocumentChanged
        self.start(selected=[self.original()], meanwhile=lambda window: changed.fire(self.doc))
        self.assertEqual((self.alerts, self.results), ([self.script.CHANGED], []))
        self.start(selected=[self.original()], meanwhile=lambda window: changed.fire(revit.Document("Other")))
        self.assertEqual((len(self.alerts), len(self.results), changed.handlers), (1, 1, []))

        def change_then_pick(window):           # the original is read again, after the change
            changed.fire(self.doc)
            window.change_source()
        self.start(selected=[self.original()], picks=[self.original("Lobby Bench")], meanwhile=change_then_pick)
        self.assertEqual((len(self.alerts), len(self.results)), (1, 1))

    def test_edit_family_opens_the_file_that_was_saved(self):
        self.assertEqual(self.start(selected=[self.original()], ask=True), [str(self.folder / "24017_Reception Desk.rfa")])

    def test_escape_ends_quietly_and_a_view_that_cannot_be_picked_in_says_so(self):
        from Autodesk.Revit.Exceptions import InvalidOperationException, OperationCanceledException
        self.start(picks=[OperationCanceledException()])
        self.assertEqual((self.alerts, self.results), ([], []))
        self.start(picks=[InvalidOperationException()])
        self.assertEqual((self.alerts, self.results), ([self.script.PICK_NOWHERE], []))

    def test_a_document_it_cannot_change_is_refused(self):
        for name in ("IsFamilyDocument", "IsReadOnly", "IsModifiable"):
            setattr(self.doc, name, True)
            self.start(selected=[self.original()])
            setattr(self.doc, name, False)
        self.assertEqual((len(self.alerts), self.results), (3, []))


if __name__ == "__main__":
    unittest.main()
