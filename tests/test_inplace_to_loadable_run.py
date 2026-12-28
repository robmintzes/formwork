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
        self.assertEqual(window.execute(template=index, name=name, folder=str(self.folder), **choice), {"accepted": True})
        return window

    def convert(self, element=None, **choice):
        result = self.script.convert(self.doc, self.submit(element, **choice))
        self.assertFalse([made for made in self.doc.Application.opened if made.is_open], "a family document stayed open")
        return result

    def refused(self, reason, element=None, **choice):
        """A run that fails: it says why, and the project, the user's folder and the temporary one are as before."""
        before = {key: id(value) for key, value in self.doc.elements.items()}
        files = {path.name: path.read_bytes() for path in self.folder.iterdir()}
        result = self.convert(element, **choice)
        self.assertEqual((result["status"], result["summary"], result["path"]), ("failed", "Nothing was changed", None), result)
        self.assertRegex(result["log"][0], reason)
        self.assertEqual({key: id(value) for key, value in self.doc.elements.items()}, before)
        self.assertEqual({path.name: path.read_bytes() for path in self.folder.iterdir()}, files)
        self.assertEqual(list(self.temporary.iterdir()), [])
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
        for name, words in (("", "Give"), ("   ", "Give"), ("a/b", "can't have /$"), ("a`b?", r"can't have \? `$"), ("a\tb", "doesn't show"),
                            (" a", "space"), ("a.", "period"), ("a.rfa", "Leave out .rfa"), ("Nul", "Windows"), ("com1.x", "Windows"),
                            ("DESK", "already has")):
            self.assertRegex(problem(name, ["Desk"]) or "", words, name)
        for name in ("Desk 2", "24017_Möbel – groß", "a.b"):
            self.assertIsNone(problem(name, ["Desk"]))

    def test_a_folder_has_to_be_one_that_can_be_reached(self):
        problem, here = self.choices.folder_problem, str(self.folder)
        (self.folder / "file").write_bytes(b"")
        for folder, words in (("", "Choose"), ("  ", "Choose"), ("Families", "whole path"), ("C:", "whole path"), ("C:Families", "whole path"),
                              (here + "\\a?b", "can't have"), (str(self.folder / "file"), "This is a file"),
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

    def test_a_family_it_hosts_goes_with_it_and_its_own_parts_do_not(self):
        element = self.original()
        outlet = revit.FamilyInstance(self.doc, self.original("Lobby Bench").Symbol, XYZ())
        part = revit.FamilyInstance(self.doc, self.original("Lobby Bench").Symbol, XYZ())
        outlet.Host = element
        element.dependents = [outlet, part]
        self.assertEqual(self.open(element).facts["goes_with"], [{"name": "Furniture", "count": 1}])

    def test_nothing_to_copy_is_a_problem(self):
        window = self.open(self.original("Empty"))
        self.assertRegex(window.facts["problem"], "no solids or lines")
        with self.assertRaisesRegex(ValueError, "no solids or lines"):
            window.execute(template=0, name="A", folder=str(self.folder))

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
            window.execute(template=0, name="A", folder=str(self.folder), delete=True)


class WindowTests(ToolCase):
    def test_the_page_starts_with_choices_that_would_run(self):
        self.doc.PathName = str(self.folder / "Tower.rvt")
        window = self.open()
        data = window.init_data()
        self.assertEqual((data["name"], data["folder"], data["templates"][data["template"]]),
                         ("24017_Reception Desk", str(self.folder), {"name": "Casework", "group": "English-Imperial", "suits": True}))
        self.assertEqual(window.execute(template=data["template"], name=data["name"], folder=data["folder"]), {"accepted": True})
        with self.assertRaisesRegex(ValueError, "already been started"):
            window.execute(template=0, name="B", folder=str(self.folder))

    def test_another_original_brings_its_own_suggestions(self):
        bench = self.original("Lobby Bench")
        window = self.open(picks=[bench])
        data = window.change_source()
        self.assertEqual((data["source"]["name"], data["name"], data["templates"][data["template"]]["name"]),
                         ("Lobby Bench", "24017_Lobby Bench", "Furniture"))
        self.assertNotIn("folder", data)
        self.assertEqual((window.element, window.hidden), (bench, 1))
        lines = self.open(self.original("Soffit Lines")).init_data()
        self.assertEqual(lines["templates"][lines["template"]], {"name": "Generic Model", "group": "English-Imperial", "suits": False})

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

    def test_browse_adds_a_template_once(self):
        window = self.open()
        count = len(window.templates)
        path = str(self.script.workspace / "Office.rft")
        with mock.patch.object(self.script.forms, "pick_file", create=True, side_effect=[path, path.upper(), window.templates[2]["path"], None]):
            for _ in range(2):
                answer = window.browse_template()
                self.assertEqual((answer["template"], answer["templates"][-1]["name"], len(answer["templates"])), (count, "Office", count + 1))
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
        window, here = self.open(), str(self.folder)
        (self.folder / "Desk.rfa").write_bytes(b"old")
        for words, choice in (("Choose a family template", {"template": None}), ("Choose a family template", {"template": True}),
                              ("Choose a family template", {"template": 99}), ("Choose a family template", {"template": -1}),
                              ("already has a family", {"name": "Lobby Bench"}), ("Choose a folder", {"folder": ""}),
                              ("already a file", {"name": "Desk"}), ("already a file", {"name": "Desk", "replace": "yes"})):
            with self.subTest(choice), self.assertRaisesRegex(ValueError, words):
                window.execute(**dict({"template": 0, "name": "A", "folder": here}, **choice))
        os.remove(window.templates[0]["path"])
        with self.assertRaisesRegex(ValueError, "no longer there"):
            window.execute(template=0, name="A", folder=here)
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
        self.assertEqual((self.doc.events, self.doc.modal, made.modal), (["start InPlace to Loadable", "commit InPlace to Loadable"], [True], [True]))
        self.assertEqual(list(self.temporary.iterdir()), [])

    def test_delete_takes_the_original_and_what_goes_with_it_and_says_so(self):
        element = self.original()
        element.Pinned = True
        gone = [element] + element.dependents
        result = self.convert(element, delete=True)
        self.assertEqual((result["status"], result["summary"]), ("success", "Placed 'A desk' where the original was"))
        self.assertFalse(set(map(id, gone)) & set(map(id, self.doc.all())))
        self.assertIn("The original was deleted. With it: Casework Tags (1) and Dimensions (2).", result["log"])
        self.assertIn("Not copied: 2 materials (Oak, white; Steel, blackened)", result["log"])

    def test_a_family_that_lands_elsewhere_is_moved_to_the_original(self):
        self.doc.shift = XYZ(0, 0, 3.5)
        self.assertEqual(self.convert()["status"], "success")
        self.assertEqual((self.placed().point.X, round(self.placed().point.Z, 9)), (10, 0))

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
        app.refuses, app.fails_to_save = None, "No room."
        self.refused("Revit stopped the conversion: No room.")
        app.fails_to_save, app.placement = None, "OneLevelBasedHosted"
        self.refused("needs a host")
        app.placement = "OneLevelBased"
        self.doc.statuses["InPlace to Loadable"] = "RolledBack"
        self.refused("did not keep the change", delete=True)
        with mock.patch.object(app, "NewFamilyDocument", return_value=None):
            self.refused("could not make a family from this template")

    def test_a_family_that_arrived_under_the_same_name_is_left_alone(self):
        self.submit()
        arrived = revit.Family(self.doc, "A Desk", self.doc.category("Casework"))
        result = self.script.run.convert(self.doc, self.window.element, self.window.geometry, self.window.pending)
        self.assertEqual((result["status"], result["log"]), ("failed", ["Revit did not load the new family."]))
        self.assertEqual([e for e in self.doc.all() if isinstance(e, revit.Family) and e.Name.lower() == "a desk"], [arrived])

    def test_a_new_family_that_revit_removes_is_not_called_a_success(self):
        self.doc.removed_at_commit = True
        result = self.convert(delete=True)
        self.assertEqual((result["status"], result["path"], list(self.folder.iterdir())), ("failed", None, []))
        self.assertEqual((result["summary"], result["log"]), ("Revit removed the new family while saving the change",
                                                              ["The original was deleted. Undo puts the project back as it was."]))

    def test_lines_alone_make_a_family_and_a_full_circle_is_one(self):
        result = self.convert(self.add(Line(XYZ(1, 1, 1), XYZ(4, 1, 1)), Line(XYZ(4, 1, 1), XYZ(4, 1, 9)), Arc(XYZ(2, 2, 1), 0.5), Arc(XYZ(2, 2, 1), 1, sweep=2)))
        self.assertEqual((result["status"], len(self.family_document().forms)), ("success", 4))
        self.assertIn("Copied: 4 lines", result["log"])
        self.assertEqual(len(self.family_document().parameters), 1)             # no solids, so no Material setting

    def test_a_line_in_no_plane_is_left_out_and_keeps_the_original(self):
        bent = Helix(XYZ(0, 0, 0), 1, 2)
        element = self.add(Solid(XYZ(), XYZ(1, 1, 1)), Line(XYZ(), XYZ(2, 0, 0)), bent)
        result = self.convert(element, delete=True)
        self.assertEqual(result["status"], "partial")
        self.assertRegex(result["log"][0], "^1 line could not be copied. .* The original was kept for that reason.$")
        self.assertIn("Copied: 1 solid and 1 line", result["log"])
        self.assertIn(element, self.doc.all())
        # The same for lines alone: what was copied is what has to match.
        self.assertEqual(self.convert(self.add(Line(XYZ(), XYZ(2, 0, 0)), bent), name="B")["status"], "partial")
        self.refused("could not copy any of the lines", self.add(bent), name="C")

    def test_a_file_is_replaced_only_after_the_run_has_worked(self):
        file = self.folder / "A desk.rfa"
        file.write_bytes(b"old")
        self.doc.Application.refuses = "No."
        self.refused("No.", replace=True)
        self.doc.Application.refuses = None
        self.assertEqual(self.convert(replace=True)["status"], "success")
        self.assertEqual(file.read_bytes(), b"family")

    def test_a_file_that_appeared_meanwhile_stops_the_run(self):
        window = self.submit()
        (self.folder / "A desk.rfa").write_bytes(b"new")
        result = self.script.convert(self.doc, window)
        self.assertRegex(result["log"][0], "already a file")
        self.assertEqual(((self.folder / "A desk.rfa").read_bytes(), self.doc.events), (b"new", []))

    def test_a_folder_that_cannot_be_written_to_stops_the_run_first(self):
        with mock.patch.object(tempfile, "mkstemp", side_effect=OSError("Access is denied")):
            self.refused("You can't save files in")
        (self.folder / "A desk.rfa").write_bytes(b"old")
        os.chmod(self.folder / "A desk.rfa", 0o444)
        self.addCleanup(os.chmod, self.folder / "A desk.rfa", 0o666)
        self.refused("read-only", replace=True)

    def test_a_file_that_cannot_be_saved_at_the_end_is_not_lost(self):
        with mock.patch.object(self.script.run.File, "Copy", side_effect=IOError("The network path was not found")):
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
        self.assertEqual((result["status"], result["log"][0]), ("partial", "Check its workset: Revit did not take the original's."))

    def test_a_template_with_a_material_setting_keeps_it(self):
        self.doc.Application.parameters = ["Material"]
        self.convert()
        self.assertEqual([p.Definition.Name for p in self.family_document().parameters], ["Material", "Material_Copy"])

    def test_the_result_says_when_the_category_changed(self):
        self.assertIn("Category: Generic Models (the original is Casework)", self.convert(template="Generic Model")["log"])

    def test_a_project_that_changed_is_not_converted(self):
        element = self.original()

        def moved():            # all of it, so it still has the size and the parts the window showed
            by = revit.Transform.CreateTranslation(XYZ(0, 0, 1))
            element.shapes = [shape.CreateTransformed(by) if isinstance(shape, revit.Curve) else shape.moved(by.Origin)
                              for shape in element.shapes if not isinstance(shape, revit.Mesh)]
        element.shapes = [shape for shape in element.shapes if not isinstance(shape, revit.Mesh)]
        for change in (moved, lambda: element.dependents.pop(), lambda: revit.Family(self.doc, "A desk", self.doc.category("Casework")),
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
    def start(self, selected=(), picks=(), ask=False):
        """Run the button. The window's page is a user who presses the button at once. Returns the files opened."""
        opened = []
        self.script.revit.uidoc = selection(picks, selected)
        self.script.HOST_APP.uiapp.OpenAndActivateDocument = staticmethod(opened.append)

        def press(window):
            data = window.init_data()
            window.execute(template=data["template"], name=data["name"], folder=str(self.folder))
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
