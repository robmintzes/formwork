# SPDX-License-Identifier: MIT
"""Sheet Export: whole runs of the generated Python, on a stand-in for Revit that writes small real PDFs."""

from __future__ import annotations

import csv
import io
import json
import os
from pathlib import Path
import time
import types
import unittest
from unittest import mock

from tests.support import revit_export, sheet_export
from tests.support.revit_export import PDFExportOptions, Refusal, says, small_dwg
from tests.test_sheet_export_combine import Reader
from tests.test_tool_ports import profile


def refuse(words):
    def trouble(doc, options):
        raise Refusal(words)
    return trouble


@unittest.skipUnless(os.name == "nt", "The tool writes files by Windows' rules, and Revit runs nowhere else")
class ExportCase(unittest.TestCase):
    def setUp(self) -> None:
        self.doc, self.alerts, self.held = revit_export.tower(), [], set()
        self.prepare()
        loaded = sheet_export.loaded(profile("bimxbert"), self.doc, self.alerts)
        self.script = loaded.__enter__()
        self.addCleanup(loaded.__exit__, None, None, None)
        self.held = self.script.stubs["System.IO"].held
        self.out = self.script.folder
        self.doc.PathName = str(self.out / "Tower.rvt")
        Path(self.doc.PathName).write_text("project")
        self.window = self.open()
        self.data = self.window.init_data()

    def prepare(self) -> None:
        pass

    def open(self):
        return self.script.SheetExportWindow(self.doc, sheet_export.settings_of(self.script))

    def id(self, number: str) -> str:
        return str(self.doc.sheets[number].Id.Value)

    def choices(self, *numbers: str, **more) -> dict:
        return {**sheet_export.CHOICES, "sheets": [self.id(number) for number in numbers], "folder": str(self.out / "Issue"), **more}

    def heard(self, name: str) -> list:
        return [data for event, data in self.window.heard if event == name]

    def begin(self, *numbers: str, **more) -> None:
        """What the page does: it asks for the plan, and then has just that done."""
        self.window.heard = []
        self.window.plan(self.choices(*numbers, **more))
        self.assertTrue(self.window.execute(self.choices(*numbers, **more))["started"])

    def export(self, *numbers: str, **more) -> dict:
        """A whole run. Returns its result."""
        self.begin(*numbers, **more)
        self.window.idle()
        return self.heard("export_finished")[0]

    def files(self, folder: str = "Issue") -> list[str]:
        return sorted(str(path.relative_to(self.out / folder)) for path in (self.out / folder).rglob("*") if path.is_file() and "_Export Reports" not in path.parts)

    def replaced(self, folder: str = "Issue") -> dict[str, str]:
        """The files from before that were in the way, and what they say."""
        return {path.name: says(path) for path in sorted((self.out / folder / "_Export Reports").glob("Replaced */*"))}

    def replaced_folders(self) -> list[Path]:
        return sorted((self.out / "Issue" / "_Export Reports").glob("Replaced *"))

    def working(self) -> list[str]:
        """The working folders that are there."""
        return [path.name for path in (self.out / "Issue").rglob("*") if path.is_dir() and path.name.startswith(".fw-")]

    def sets(self) -> list[str]:
        """The combined PDFs that are still being made."""
        return [path.name for path in Path(self.script.records.FOLDER).glob("set-*")]

    def pages(self, name: str) -> list[str]:
        made = Reader((self.out / "Issue" / name).read_bytes())
        return [made.words(page) for page in made.pages]


class OpeningTests(ExportCase):
    def test_what_the_page_starts_with(self) -> None:
        data = self.data
        self.assertEqual([each["number"] for each in data["sheets"]], ["A-000", "A-001", "A-9", "A-10", "A-101", "A-102", "A-201", "ID-1", "ID-2"])
        self.assertEqual(data["sets"], [{"name": "Permit Set", "sheets": [self.id(number) for number in ("A-000", "A-201", "A-101", "A-9")]}])
        self.assertEqual((data["active"], data["folder"], data["combined_name"], data["title"], data["year"], data["keeps"]), (self.id("A-101"), str(self.out), "Tower Combined", "Tower", "2026", True))
        self.assertEqual((data["pdf_setups"], data["dwg_setups"], data["pdf_setup"], data["dwg_setup"]), (["All raster", "Full Size"], ["Consultant", "Office Standard"], "", ""))
        self.assertEqual((data["sheet_parameters"], data["project_parameters"]), (["Current Revision", "Drawn By"], ["Client Name", "Project Name", "Project Number"]))
        self.assertEqual((data["raster"], data["unfinished"]), ([], []))

    def test_a_set_of_revit_2022_goes_by_number(self) -> None:
        revit_export.ViewSheetSet(self.doc, "Old", [self.doc.sheets[number] for number in ("ID-1", "A-10", "A-9")], ordered=False)
        self.doc.sets[0].OrderedViewList = []
        twice = revit_export.ViewSheetSet(self.doc, "Twice", [self.doc.sheets["A-9"]] * 2)
        self.assertEqual([each["sheets"] for each in self.open().init_data()["sets"] if each["name"] == twice.Name], [[self.id("A-9")]])
        found = dict((each["name"], each["sheets"]) for each in self.window.init_data()["sets"])
        self.assertEqual(found["Old"], [self.id(number) for number in ("A-9", "A-10", "ID-1")])
        self.assertEqual(found["Permit Set"], [self.id(number) for number in ("A-000", "A-9", "A-101", "A-201")])

    def test_a_sheet_that_cant_be_printed_isnt_offered(self) -> None:
        self.doc.sheets["A-9"].CanBePrinted = False
        self.assertNotIn("A-9", [each["number"] for each in self.open().init_data()["sheets"]])

    def test_the_open_view_is_not_always_a_sheet(self) -> None:
        for view in (self.doc.views["plan"], None):
            self.doc.ActiveView = view
            self.assertEqual(self.window.active_sheet(), "")
        self.doc.ActiveView = self.doc.sheets["A-9"]
        self.assertEqual(self.window.active_sheet(), self.id("A-9"))

    def test_a_project_without_a_folder(self) -> None:
        for path in ("", "Autodesk Docs://Tower/Tower.rvt"):
            self.doc.PathName = path
            self.window = self.open()
            data = self.window.init_data()
            self.assertEqual((data["folder"], data["keeps"]), (str(Path.home()), bool(path)))

    def test_only_in_a_project(self) -> None:
        for doc in (None, types.SimpleNamespace(IsFamilyDocument=True)):
            self.script.revit.doc = doc
            self.script.main()
        self.assertEqual(self.alerts, ["Open a project first. This tool exports the sheets of a project."] * 2)

    def test_it_watches_the_project_only_while_it_is_open(self) -> None:
        seen = []
        with mock.patch.object(self.script.SheetExportWindow, "show", lambda window: seen.append(len(self.doc.watching))):
            self.script.main()
        self.assertEqual((seen, self.doc.watching, self.alerts), ([1], [], []))

    def test_settings_that_cant_be_used_are_named(self) -> None:
        broken = self.out / "settings.json"
        broken.write_text("{", encoding="utf-8")
        with mock.patch.object(self.script, "HERE", str(self.out)):
            self.script.main()
        self.assertRegex(self.alerts[0], "^settings.json of Sheet Export can't be read")

    def test_a_folder_is_picked(self) -> None:
        self.assertEqual(self.window.browse(str(self.out)), str(self.out) + "\\picked")
        self.assertEqual(self.window.browse("D:\\Not there"), "")


class PlanTests(ExportCase):
    def setUp(self) -> None:
        ExportCase.setUp(self)
        self.doc.watching.append(self.window.project_changed)

    def test_names_come_from_the_project(self) -> None:
        made = self.window.plan(self.choices("A-101", "A-9", template="{project:Project Number}_{Sheet Number}_{Current Revision}"))
        self.assertEqual([row["files"]["pdf"]["name"] for row in made["rows"]], ["24102_A-9_1.pdf", "24102_A-101_2.pdf"])
        made = self.window.plan(self.choices("ID-1", template="{Current Revision}{Client Name}"))
        self.assertEqual(made["rows"][0]["problems"], ["Current Revision is empty.", "Client Name is empty."])

    def test_an_example_of_each_of_the_firms_names(self) -> None:
        self.assertEqual(self.window.examples(self.id("ID-1")), ["ID-1 - 1ST-GROUND- Furniture", "ID-1"])
        self.window.settings["names"] = [{"name": "x", "template": "{Current Revision}"}]
        self.assertEqual((self.window.examples(self.id("ID-1")), self.window.examples("77")), (["Current Revision is empty."], []))

    def test_a_number_reads_as_revit_shows_it(self) -> None:
        sheet = self.doc.sheets["A-101"]
        sheet.parameters += [revit_export.Parameter("Area", "240 SF", "Double"), revit_export.Parameter("Twice", ""), revit_export.Parameter("Twice", "second"), revit_export.Parameter("Twice", ""), revit_export.Parameter("Nothing", None)]
        made = self.window.plan(self.choices("A-101", template="{Area} {Twice}"))
        self.assertEqual(made["rows"][0]["files"]["pdf"]["name"], "240 SF second.pdf")
        self.assertEqual(self.window.plan(self.choices("A-101", template="{Nothing}"))["rows"][0]["problems"], ["Nothing is empty."])

    def test_a_set_keeps_its_order(self) -> None:
        def order(**choices):
            return [row["number"] for row in self.window.plan(self.choices("A-9", "A-101", "A-000", "A-10", **choices))["rows"]]
        self.assertEqual(order(set="Permit Set"), ["A-000", "A-101", "A-9", "A-10"], "and what isn't in it comes after it")
        self.assertEqual(order(), ["A-000", "A-9", "A-10", "A-101"])
        self.assertEqual(order(set="Gone"), ["A-000", "A-9", "A-10", "A-101"])

    def test_parameters_are_read_once_for_all_letters(self) -> None:
        choices = self.choices("A-101", "A-102", template="{Current Revision} {Sheet Number}")
        for _ in range(5):
            self.window.plan(choices)
        self.assertEqual(self.doc.sheets["A-102"].read, 1)
        self.doc.sheets["A-102"].parameters[2]._text = "7"
        self.doc.change()
        self.assertEqual(self.window.plan(choices)["rows"][1]["files"]["pdf"]["name"], "7 A-102.pdf")

    def test_a_project_that_changed_is_told_once(self) -> None:
        choices = self.choices("A-101")
        self.assertIsNone(self.window.plan(choices)["there"])
        window = self.window
        self.doc.sheets["A-101"].Name = "Renamed"
        self.doc.sheets["New"] = revit_export.ViewSheet(self.doc, "A-103", "New")
        self.doc.change()
        made = window.plan(choices)
        self.assertEqual(made["rows"][0]["files"]["pdf"]["name"], "A-101 - Renamed.pdf")
        self.assertIn("A-103", [each["number"] for each in made["there"]["sheets"]])
        self.assertIsNone(window.plan(choices)["there"])
        self.doc.sheets["A-101"].IsValidObject = False
        self.doc.change()
        self.assertEqual(window.plan(choices)["problems"], ["Choose at least one sheet."])

    def test_a_setup_that_is_gone(self) -> None:
        made = self.window.plan(self.choices("A-101", formats=["pdf", "dwg"], pdf_setup="Full Size", dwg_setup="Lost"))
        self.assertEqual((made["ready"], made["problems"]), (False, ["The DWG setup Lost is no longer in the project."]))
        self.assertTrue(self.window.plan(self.choices("A-101", dwg_setup="Lost"))["ready"], "no DWG, no matter")

    def look(self) -> None:
        for _ in range(50):
            if not self.window.look()["left"]:
                return
        self.fail("It never ends.")

    def heavy(self, *numbers: str, **choices) -> str:
        self.window.plan(self.choices(*numbers, **choices))
        self.look()
        made = self.window.plan(self.choices(*numbers, **choices))
        self.assertEqual((made["unlooked"], [row["cautions"] for row in made["rows"]]), (0, [[]] * len(numbers)))
        return made["heavy"]

    def test_what_is_on_a_sheet_is_looked_at_apart(self) -> None:
        self.assertEqual(self.window.plan(self.choices("A-101", "A-201"))["unlooked"], 2)
        with mock.patch.object(self.script, "WHILE", -1):
            self.assertEqual([self.window.look()["left"] for _ in range(3)], [1, 0, 0])
        self.assertEqual(self.heavy(*self.doc.sheets), "CAD or a point cloud can make these sheets take longer: A-000, A-101, A-102 and 1 more.")
        for numbers, words in ((["A-000", "A-001"], "CAD can make this sheet take longer: A-000."), (["A-001", "A-9"], ""), (["A-201"], "CAD or a point cloud can make this sheet take longer: A-201.")):
            self.assertEqual(self.heavy(*numbers), words)
        self.assertEqual(self.heavy("A-000", "A-201", raster=[self.id("A-201")]), "CAD can make this sheet take longer: A-000.")
        self.assertEqual((self.heavy("A-201", raster_all=True), self.heavy("A-201", formats=["dwg"])), ("", ""))

    def test_what_a_view_hides_isnt_on_the_sheet(self) -> None:
        east, scan = self.doc.views["east"], self.doc.views["scan"]
        self.doc.base.hidden_in = {east.Id.Value}
        self.assertEqual(self.heavy("A-201"), "CAD or a point cloud can make this sheet take longer: A-201.", "it is in the other view")
        self.doc.change()
        scan.AreImportCategoriesHidden = scan.ArePointCloudsHidden = True
        self.assertEqual(self.heavy("A-201"), "")
        self.doc.change()
        scan.AreImportCategoriesHidden = scan.ArePointCloudsHidden = False
        scan.hides = {self.doc.base.Category.Id.Value}
        self.assertEqual(self.heavy("A-201"), "A point cloud can make this sheet take longer: A-201.")

    def test_a_folder_that_isnt_there_yet_is_told(self) -> None:
        self.assertEqual([self.window.plan(self.choices("A-9", folder=str(self.out / name)))["new_folder"] for name in ("Isued", "")], [True, False])
        with mock.patch.object(self.script.os.path, "isdir", lambda path: not path.startswith(("Q:", "\\\\gone\\")) and os.path.exists(path)):
            for folder, why in (("Q:\\Issue", "Q: can't be reached."), ("\\\\gone\\jobs\\Issue", "\\\\gone\\jobs can't be reached.")):
                made = self.window.plan(self.choices("A-9", folder=folder))
                self.assertEqual((made["ready"], made["problems"]), (False, [why]))
        self.assertFalse(self.window.plan(self.choices("A-9", folder="Issue"))["new_folder"], "nobody knows where that is")

    def test_a_project_without_sheets(self) -> None:
        self.doc.elements = {}
        self.window = self.open()
        made = self.window.plan(self.choices())
        self.assertEqual((made["ready"], made["problems"]), (False, ["This project has no sheets to export."]))

    def test_a_sheet_that_revit_cant_tell_about(self) -> None:
        self.doc.sheets["A-101"].GetAllPlacedViews = refuse("no")
        self.assertEqual(self.heavy("A-101"), "")


class RunTests(ExportCase):
    def test_pdfs(self) -> None:
        done = self.export("A-101", "ID-1", pdf_setup="Full Size")
        self.assertEqual((done["status"], done["title"], done["sentence"], done["folder"]), ("done", "Exported", "2 files exported.", str(self.out / "Issue")))
        self.assertEqual(self.files(), ["A-101 - Finish Plan - Level 1.pdf", "ID-1 - 1ST-GROUND- Furniture.pdf"])
        self.assertEqual(self.pages("A-101 - Finish Plan - Level 1.pdf"), ["A-101"])
        for _, _, options, folder in self.doc.calls:
            self.assertEqual((options.Combine, options.FileName, options.StopOnError, options.AlwaysUseRaster, options.background, options.disposed), (True, "sheet", True, False, False, True))
            self.assertRegex(folder, r"\\\.fw-[0-9a-f]{6}$")
        self.assertEqual([path.name for path in (self.out / "Issue").iterdir() if path.is_dir()], ["_Export Reports"], "no working folder stays")

    def test_dwgs(self) -> None:
        done = self.export("A-101", "A-201", formats=["dwg"], dwg_setup="Office Standard")
        self.assertEqual((done["status"], done["others"]), ("done", 2))
        self.assertEqual(says(self.out / "Issue" / "A-101 - Finish Plan - Level 1.dwg"), "A-101 Office")
        self.assertTrue(all(options.MergedViews and options.disposed for _, _, options, _ in self.doc.calls))
        done = self.export("A-201", formats=["dwg"], one_dwg=False)
        self.assertEqual(done["others"], 3)
        self.assertEqual(self.heard("export_file")[0]["note"], "2 DWGs of views and links beside it.")
        self.assertEqual(self.files(), ["A-101 - Finish Plan - Level 1.dwg", "A-101 - Finish Plan - Level 1.pcp", "A-201 - Lobby Elevations-Lobby - East.dwg", "A-201 - Lobby Elevations-Lobby 3D.dwg",
                                        "A-201 - Lobby Elevations.dwg", "A-201 - Lobby Elevations.pcp"])
        self.assertEqual(self.working(), [])

    def test_both_in_folders_of_their_own(self) -> None:
        self.export("A-9", formats=["pdf", "dwg"])
        self.assertEqual(self.files(), ["DWG\\A-9 - Schedules.dwg", "DWG\\A-9 - Schedules.pcp", "PDF\\A-9 - Schedules.pdf"])
        self.assertEqual([path.name.split(" ")[0] for path in (self.out / "Issue" / "_Export Reports").iterdir()], ["Sheet", "Sheet"])
        self.export("A-9", formats=["pdf", "dwg"], folder=str(self.out / "Flat"), by_format=False)
        self.assertEqual(self.files("Flat"), ["A-9 - Schedules.dwg", "A-9 - Schedules.pcp", "A-9 - Schedules.pdf"])

    def test_the_page_hears_of_each_file_before_revit_gets_it(self) -> None:
        self.begin("A-201", "A-9")
        self.assertEqual((self.window.heard, self.doc.calls), ([], []), "nothing happens while the call runs")
        self.window.idle(1)
        now = self.heard("export_progress")[0]
        self.assertEqual((now["now"], now["done"], now["of"]), ({"id": self.id("A-9"), "number": "A-9", "format": "pdf", "views": 0}, 0, 2))
        self.assertEqual(self.doc.calls, [])
        self.window.idle()
        last = self.heard("export_progress")[-1]
        self.assertEqual((last["done"], last["sheets_done"], last["sheets"], last["phase"], last["now"], last["recent_of"]), (2, 2, 2, "report", None, 2))
        self.assertEqual([(each["number"], each["status"], each["how"]) for each in self.heard("export_file")], [("A-9", "ok", "vector"), ("A-201", "ok", "vector")])

    def test_how_long_it_takes(self) -> None:
        clock = types.SimpleNamespace(at=100.0)

        def slow(seconds):
            def trouble(doc, options):
                clock.at += seconds
            return trouble
        self.doc.trouble = {("A-9", "pdf"): slow(10), ("A-9", "dwg"): slow(2), ("A-10", "pdf"): slow(20), ("A-10", "dwg"): slow(4), ("A-101", "pdf"): refuse("no")}
        with mock.patch.object(self.script.runs, "time", types.SimpleNamespace(time=lambda: clock.at)):
            self.export("A-9", "A-10", "A-101", formats=["pdf", "dwg"])
        last = self.heard("export_progress")[-1]
        self.assertEqual((last["average"], last["recent"], last["recent_of"], last["sheets_done"], last["seconds"]), (18, 18, 2, 2, 36))
        self.assertEqual(last["by_format"], {"pdf": 15, "dwg": 2}, "a file that failed says nothing about how long one takes")
        self.assertIsNone(self.heard("export_progress")[0]["average"])
        self.assertEqual([each["sheets_done"] for each in self.heard("export_progress")[:6]], [0, 0, 0, 1, 1, 1], "a sheet is done when both of its files are")

    def test_a_raster_pdf(self) -> None:
        self.export("A-9", "A-10", raster=[self.id("A-10")])
        self.assertEqual([each["how"] for each in self.heard("export_file")], ["vector", "raster"])
        self.assertEqual(self.pages("A-10 - Details.pdf"), ["A-10 raster"])
        self.export("A-9", pdf_setup="All raster")
        self.assertEqual(self.heard("export_file")[0]["how"], "raster", "a setup that says raster stays raster")
        self.export("A-9", raster_all=True)
        self.assertEqual(self.heard("export_file")[0]["how"], "raster")
        self.doc.trouble, self.doc.calls = {("A-9", "pdf"): refuse("no")}, []
        self.export("A-9", raster_all=True)
        self.assertEqual((len(self.doc.calls), self.heard("export_file")[0]["note"]), (1, "no."), "raster isn't tried twice")
        self.export("A-9", pdf_setup="All raster")
        self.assertEqual((len(self.doc.calls), self.heard("export_file")[0]["note"]), (2, "no."), "also when the setup says raster")

    def test_a_sheet_that_only_works_as_raster(self) -> None:
        self.doc.trouble = {("A-9", "pdf"): lambda doc, options: options.AlwaysUseRaster or refuse("InternalException.")(doc, options)}
        self.assertEqual(self.export("A-9")["status"], "done")
        file = self.heard("export_file")[0]
        self.assertEqual((file["how"], file["note"]), ("raster", "Raster, because it failed as vector: InternalException."))
        self.assertEqual([(each["text"], each["warns"]) for each in self.heard("export_note")], [("One PDF is raster, because Revit could not export it as vector: A-9.", True)])
        self.doc.trouble = {(number, "pdf"): lambda doc, options: options.AlwaysUseRaster for number in self.doc.sheets}
        self.export("A-9", "A-10", "A-101", "A-102", "A-201", raster=[self.id("A-10")])
        self.assertEqual([each["text"] for each in self.heard("export_note")], ["4 PDFs are raster, because Revit could not export them as vector: A-9, A-101, A-102 and 1 more."], "one that was meant to be is no news")
        self.doc.trouble = {("A-9", "pdf"): lambda doc, options: options.AlwaysUseRaster}
        self.export("A-9")
        self.assertEqual(self.heard("export_file")[0]["note"], "Raster, because it failed as vector: Revit could not export the sheet, and gives no reason.")

    def test_revits_own_rule_for_names_isnt_in_the_way(self) -> None:
        self.doc.trouble = {("A-9", "pdf"): lambda doc, options: not options.Combine or refuse("The following characters are not allowed in file name: / Parameter name: Options.GetNamingRule()")(doc, options)}
        self.assertEqual(self.export("A-9")["status"], "done")
        self.assertEqual((self.heard("export_file")[0]["how"], self.heard("export_file")[0]["note"]), ("vector", ""))
        self.assertEqual([options.AlwaysUseRaster for _, _, options, _ in self.doc.calls], [False, False])
        self.doc.trouble, self.doc.calls = {("A-9", "pdf"): refuse("Parameter name: Options.GetNamingRule()")}, []
        self.assertEqual(self.export("A-9")["status"], "failed")
        self.assertEqual([(options.Combine, options.AlwaysUseRaster) for _, _, options, _ in self.doc.calls], [(True, False), (False, False), (False, True)], "and then it is enough")
        with mock.patch.object(PDFExportOptions, "takes_rules", False):
            self.export("A-9")
        self.assertEqual(self.heard("export_file")[0]["note"], "Revit takes no name for this file.")

    def test_one_that_fails_costs_the_others_nothing(self) -> None:
        self.doc.trouble = {("A-10", "pdf"): refuse("The printer is on fire")}
        done = self.export("A-9", "A-10", "A-101")
        self.assertEqual((done["status"], done["title"], done["sentence"], done["not_done"]), ("partly", "Exported, but not all of it", "2 files exported, 1 failed.", [self.id("A-10")]))
        self.assertEqual([(each["status"], each["note"]) for each in self.heard("export_file")], [("ok", ""), ("failed", "The printer is on fire."), ("ok", "")])
        self.assertEqual(self.files(), ["A-101 - Finish Plan - Level 1.pdf", "A-9 - Schedules.pdf"])

    def test_a_format_that_always_fails_is_given_up(self) -> None:
        self.doc.trouble = {(number, "dwg"): refuse("Can't write 'D:\\x\\{}.dwg' at 0x{}".format(number, at)) for at, number in enumerate(self.doc.sheets)}
        done = self.export("A-000", "A-001", "A-9", "A-10", "A-101", formats=["pdf", "dwg"])
        self.assertEqual((done["ok"], done["failed"], done["skipped"], done["status"]), (5, 3, 2, "partly"))
        self.assertEqual([each["text"] for each in self.heard("export_note")], ["Three DWG files in a row failed in the same way, so the rest of them is left out."])
        self.assertEqual(self.heard("export_file")[-1]["note"], "Left out, because three DWG files in a row failed in the same way.")
        self.assertEqual([(each["now"]["number"], each["now"]["format"]) for each in self.heard("export_progress") if each["now"]][-3:], [("A-9", "dwg"), ("A-10", "pdf"), ("A-101", "pdf")],
                         "what is left out isn't announced")

    def test_an_apostrophe_is_no_quotation_mark(self) -> None:
        numbers = ("A-000", "A-001", "A-9", "A-10", "A-101")
        for words in ("It can't read {} and won't.", "The file 'Plan {}' can't be read. The disk doesn't answer."):
            self.doc.trouble = {(number, "dwg"): refuse(words.format(name)) for number, name in zip(numbers, ("one", "two's", "three", "four", "five"))}
            done = self.export(*numbers, formats=["dwg"])
            self.assertEqual((done["failed"], done["skipped"]), (3, 2) if "'Plan" in words else (5, 0), "what is not quoted may be another reason")

    def test_different_errors_are_no_reason_to_give_up(self) -> None:
        self.doc.trouble = {(number, "pdf"): refuse(words) for number, words in (("A-000", "one"), ("A-001", "one"), ("A-9", "two"), ("A-10", "one"), ("A-101", "one"))}
        done = self.export("A-000", "A-001", "A-9", "A-10", "A-101", "A-102")
        self.assertEqual((done["ok"], done["failed"], done["skipped"]), (1, 5, 0))
        self.doc.trouble.pop(("A-9", "pdf"))
        self.assertEqual(self.export("A-000", "A-001", "A-9", "A-10", "A-101", "A-102")["skipped"], 0, "one that works starts the count again")

    def test_nothing_works(self) -> None:
        self.doc.trouble = {("A-9", "pdf"): refuse("no")}
        done = self.export("A-9", open_folder=True)
        self.assertEqual((done["status"], done["title"], self.script.opened), ("failed", "Nothing was exported", []))

    def test_an_export_that_says_it_worked_and_didnt(self) -> None:
        def written(name, content):
            return lambda folder, *rest: Path(folder, name).write_bytes(content) and True
        for write in (lambda *rest: True, written("sheet.pdf", b"%PDF-1.6 and then the disk was full"), written("sheet.pdf", b"nothing like it %%EOF"), written("sheet.txt", b"%PDF-1.6 %%EOF")):
            self.doc.Export = write
            self.export("A-9")
            self.assertEqual(self.heard("export_file")[0]["note"], "Revit said that it had exported the sheet, but there is no complete PDF.")
        def beside(folder, *rest):
            Path(folder, "A-9 - Schedules.dwg").write_bytes(small_dwg("A-9"))
            return written("A-9 - Schedules-View-1.dwg", b"AC1032 cut")(folder)
        for write in (lambda *rest: True, written("A-9 - Schedules.dwg", b"half" * 2048), written("A-9 - Schedules.dwg", b"AC1032" + b"-" * 4089), written("A-9 - Schedules.dwg", b"AC10xx" + b"-" * 4090),
                      written("A-9 - Schedules.pcp", small_dwg("A-9")), beside):
            self.doc.Export = write
            self.export("A-9", formats=["dwg"])
            self.assertEqual(self.heard("export_file")[0]["note"], "Revit said that it had exported the sheet, but there is no usable DWG.")
        self.assertEqual((self.files(), self.working()), ([], []))

    def test_what_a_first_try_has_left_isnt_taken_for_the_second(self) -> None:
        def export(folder, *rest):
            self.assertEqual(list(Path(folder).iterdir()), [], "each try has a folder of its own")
            Path(folder, "sheet.pdf").write_bytes(revit_export.small_pdf("first"))
            if not rest[-1].AlwaysUseRaster:
                raise Refusal("InternalException.")
            Path(folder, "sheet.pdf").unlink()
            return True
        self.doc.Export = export
        self.assertEqual(self.export("A-9")["status"], "failed")
        self.assertEqual(self.files(), [])

    def test_a_dwg_with_another_name_gets_its_own(self) -> None:
        def named(*names):
            def export(folder, *rest):
                for name in names:
                    Path(folder, name).write_bytes(small_dwg(name))
                return True
            return export
        self.doc.Export = named("Sheet - A-9.dwg", "logo.png")
        self.assertEqual((self.export("A-9", formats=["dwg"])["others"], self.files()), (1, ["A-9 - Schedules.dwg", "logo.png"]))
        self.doc.Export = named("one.dwg", "two.dwg")
        self.export("A-10", formats=["dwg"])
        self.assertEqual(self.heard("export_file")[0]["status"], "failed", "nobody can tell which one it is")

    def test_a_dwg_of_somebody_else_isnt_touched(self) -> None:
        def export(folder, *rest):
            (self.out / "Issue" / "Other team.dwg").write_bytes(small_dwg("other"))
            return True
        self.doc.Export = export
        self.assertEqual(self.export("A-9", formats=["dwg"])["status"], "failed")
        self.assertEqual((self.files(), says(self.out / "Issue" / "Other team.dwg")), (["Other team.dwg"], "other"))

    def test_two_sheets_that_need_other_files_of_the_same_name(self) -> None:
        def export(folder, name, ids, options):
            sheet = self.doc.elements[ids[0].Value]
            Path(folder, name + ".dwg").write_bytes(small_dwg(name))
            Path(folder, "Logo.png").write_text("ours")
            Path(folder, "Image.png").write_text("of " + sheet.SheetNumber)
            return True
        self.doc.Export = export
        self.export("A-9", "A-10", formats=["dwg"])
        self.assertEqual([(each["status"], each["note"]) for each in self.heard("export_file")], [
            ("ok", ""), ("failed", "Revit wrote Image.png with it, and sheet A-9 has another file of that name. Export this sheet into a folder of its own.")])
        self.assertEqual((self.files(), (self.out / "Issue" / "Image.png").read_text()), (["A-9 - Schedules.dwg", "Image.png", "Logo.png"], "of A-9"))
        self.export("A-10", formats=["dwg"])
        self.assertEqual(self.heard("export_file")[0]["note"], "Revit wrote Image.png with it, and the folder has another file of that name. Export this sheet into a folder of its own.", "nor in another run")
        self.assertEqual((self.files(), (self.out / "Issue" / "Image.png").read_text(), self.working()), (["A-9 - Schedules.dwg", "Image.png", "Logo.png"], "of A-9", []))
        self.assertEqual(self.export("A-9", formats=["dwg"])["status"], "done", "its own is still the same")

    def test_what_belongs_to_a_dwg_is_replaced_with_it_or_not_at_all(self) -> None:
        issue, names = self.out / "Issue", ["A-201 - Lobby Elevations-Lobby - East.dwg", "A-201 - Lobby Elevations-Lobby 3D.dwg", "A-201 - Lobby Elevations.dwg", "A-201 - Lobby Elevations.pcp"]
        issue.mkdir()
        for name in names[:1] + names[2:]:
            (issue / name).write_text("issued")
        self.held.add(str(issue / names[2]))
        self.export("A-201", formats=["dwg"], one_dwg=False)
        self.assertRegex(self.heard("export_file")[0]["note"], r"^A-201 - Lobby Elevations.dwg is open in another program. Close it there, then export again.$")
        self.assertEqual((self.files(), [says(issue / name) for name in self.files()], self.working()), (names[:1] + names[2:], ["issued"] * 3, []))
        self.held.clear()
        self.assertEqual(self.export("A-201", formats=["dwg"], one_dwg=False)["status"], "done")
        self.assertEqual((self.files(), [says(issue / name) for name in names[:3]], self.working()), (names, ["Lobby - East", "Lobby 3D", "A-201 AIA"], []))
        self.assertEqual(self.replaced(), {name: "issued" for name in names[:1] + names[2:]})

    def test_the_dwg_of_a_view_isnt_the_one_of_the_sheet(self) -> None:
        issue, name = self.out / "Issue", "A-201 - Lobby Elevations"
        issue.mkdir()
        (issue / (name + ".dwg")).write_text("issued")

        def only(kept):
            def export(folder, *rest):
                real(folder, *rest)
                for path in list(Path(folder).iterdir()):
                    if path.name != kept:
                        path.unlink()
                return True
            return export
        real = self.doc.Export
        self.doc.Export = only(name + "-Lobby 3D.dwg")
        self.assertEqual(self.export("A-201", formats=["dwg"], one_dwg=False)["status"], "failed")
        self.assertEqual((says(issue / (name + ".dwg")), self.working()), ("issued", []))

        def other_name(folder, *rest):
            real(folder, *rest)
            Path(folder, name + ".dwg").rename(Path(folder, "A-201 Lobby.dwg"))
            return True
        self.doc.Export = other_name
        self.assertEqual(self.export("A-201", formats=["dwg"])["status"], "done", "with everything in one there is no doubt")

    def test_a_file_beside_a_dwg_that_is_empty(self) -> None:
        issue, real = self.out / "Issue", self.doc.Export
        issue.mkdir()
        (issue / "A-9 - Schedules.pcp").write_text("issued")

        def export(folder, *rest):
            real(folder, *rest)
            Path(folder, "A-9 - Schedules.pcp").write_text("")
            return True
        self.doc.Export = export
        self.export("A-9", formats=["dwg"])
        self.assertEqual(self.heard("export_file")[0]["note"], "Revit said that it had exported the sheet, but A-9 - Schedules.pcp is empty.")
        self.assertEqual((self.files(), (issue / "A-9 - Schedules.pcp").read_text()), (["A-9 - Schedules.pcp"], "issued"))

    def test_what_cant_go_back_is_told(self) -> None:
        issue = self.out / "Issue"
        issue.mkdir()
        for name in ("A-9 - Schedules.dwg", "A-9 - Schedules.pcp"):
            (issue / name).write_text("issued")
        self.held.add(str(issue / "A-9 - Schedules.dwg"))
        move = self.script.files.File.Move

        def no_way_back(path, place):
            if ".fw-" in place or "Replaced " in path:
                raise OSError(5, "The network path was not found")
            move(path, place)
        with mock.patch.object(self.script.files.File, "Move", staticmethod(no_way_back)):
            done = self.export("A-9", formats=["dwg"])
        self.assertEqual((says(issue / "A-9 - Schedules.pcp"), says(issue / "A-9 - Schedules.dwg"), self.replaced(), self.working()), ("plot", "issued", {"A-9 - Schedules.pcp": "issued"}, []))
        self.assertEqual(self.heard("export_file")[0]["note"], "A-9 - Schedules.dwg is open in another program. Close it there, then export again. New already: A-9 - Schedules.pcp. "
                         "In {} now, from before: A-9 - Schedules.pcp.".format(self.replaced_folders()[0]))
        self.assertEqual((done["replaced"]["count"], done["replaced"]["folder"], done["replaced"]["size"]), (1, str(self.replaced_folders()[0]), 6))

    def test_a_file_beside_a_dwg_that_somebody_has_changed(self) -> None:
        """Another program, or a sync, is faster than the way back."""
        issue, name = self.out / "Issue", "A-9 - Schedules"
        issue.mkdir()
        for ending in (".dwg", ".pcp"):
            (issue / (name + ending)).write_text("issued")
        move = self.script.files.File.Move

        def meanwhile(path, place):
            if path.endswith("Issue\\" + name + ".dwg"):
                (issue / (name + ".pcp")).write_text("synced just now")
                raise OSError(32, "The process cannot access the file")
            move(path, place)
        with mock.patch.object(self.script.files.File, "Move", staticmethod(meanwhile)):
            self.export("A-9", formats=["dwg"])
        self.assertEqual((says(issue / (name + ".pcp")), says(issue / (name + ".dwg")), self.replaced()), ("synced just now", "issued", {name + ".pcp": "issued"}), "all three are there")
        self.assertEqual(self.heard("export_file")[0]["note"], "{0}.dwg is open in another program. Close it there, then export again. In {1} now, from before: {0}.pcp.".format(name, self.replaced_folders()[0]))

    def test_only_files_that_the_list_has_named_are_replaced_beside_a_dwg(self) -> None:
        issue, ours, other = self.out / "Issue", "A-201 - Lobby Elevations-Lobby 3D.dwg", "A-201 - Lobby Elevations-Lobby - East.dwg"
        issue.mkdir()
        (issue / ours).write_bytes(small_dwg("issued"))
        choices = {"formats": ["dwg"], "one_dwg": False}
        made = self.window.plan(self.choices("A-201", "A-9", **choices))
        self.assertNotIn("approved", made, "that is not for the page")
        self.assertEqual((made["rows"][1]["files"]["dwg"]["beside"], made["rows"][0]["files"]["dwg"]["beside"], made["may_replace"], made["replaces"]), ([ours], [], 1, 0))
        self.assertEqual(self.window.plan(self.choices("A-201", formats=["dwg"]))["may_replace"], 0, "with everything in one, Revit writes none")
        self.begin("A-201", **choices)
        (issue / other).write_bytes(small_dwg("came just now"))
        self.window.idle()
        self.assertEqual(self.heard("export_file")[0]["note"], "Revit wrote {} with it, and the folder has another file of that name. Export this sheet into a folder of its own.".format(other))
        self.assertEqual((self.files(), says(issue / ours)), ([other, ours], "issued"))
        self.assertEqual(self.export("A-201", **choices)["status"], "done")
        self.assertEqual(self.replaced(), {ours: "issued", other: "came just now"})

    def test_two_sheets_can_need_the_same_file(self) -> None:
        real = self.doc.Export

        def export(folder, *rest):
            Path(folder, "Logo.png").write_text("ours")
            return real(folder, *rest)
        self.doc.Export = export
        self.assertEqual((self.export("A-9", "A-10", formats=["dwg"])["status"], (self.out / "Issue" / "Logo.png").read_text()), ("done", "ours"))

    def test_a_file_beside_one_never_takes_the_place_of_a_sheet(self) -> None:
        self.doc.sheets["A-10"].SheetNumber, self.doc.sheets["A-10"].Name = "A-201 - Lobby Elevations-Lobby", "East"
        self.export("A-201", "A-10", formats=["dwg"], one_dwg=False)
        self.assertRegex(self.heard("export_file")[0]["note"], "^Revit wrote A-201 - Lobby Elevations-Lobby - East.dwg with it, and another sheet has another file of that name")
        self.assertEqual(says(self.out / "Issue" / "A-201 - Lobby Elevations-Lobby - East.dwg"), "A-201 - Lobby Elevations-Lobby AIA")
        (self.out / "Issue" / "A-201 - Lobby Elevations-Lobby - East.dwg").write_bytes(small_dwg("Lobby - East"))
        self.export("A-201", "A-10", formats=["dwg"], one_dwg=False)
        self.assertEqual(self.heard("export_file")[0]["status"], "failed", "also when there is just that one now: the other sheet's is going to replace it")

    def test_a_file_that_comes_beside_a_dwg_at_the_last_moment(self) -> None:
        put, logo = self.script.files.put, self.out / "Issue" / "Logo.png"
        real = self.doc.Export

        def export(folder, *rest):
            Path(folder, "Logo.png").write_text("ours")
            return real(folder, *rest)

        def after_somebody_else(*args):
            logo.write_text("theirs")
            return put(*args)
        self.doc.Export = export
        with mock.patch.object(self.script.files, "put", after_somebody_else):
            self.export("A-9", formats=["dwg"])
        self.assertEqual(self.heard("export_file")[0]["note"], "Logo.png has come into the folder since the list was made, so it isn't replaced.")
        self.assertEqual((logo.read_text(), self.files(), self.working()), ("theirs", ["Logo.png"], []))

    def test_a_sheet_that_goes_meanwhile(self) -> None:
        self.begin("A-9", "A-10")
        self.window.idle(1)
        self.doc.sheets["A-9"].IsValidObject = False
        self.window.idle()
        self.assertEqual([each["note"] for each in self.heard("export_file")], ["The sheet is no longer in the project.", ""])

    def test_a_sheet_that_goes_between_the_plan_and_the_press(self) -> None:
        choices = self.choices("A-9", "A-10", combine=True)
        self.window.plan(choices)
        self.doc.sheets["A-9"].IsValidObject = False
        answer = self.window.execute(choices)
        self.assertEqual((answer["started"], [row["number"] for row in answer["plan"]["rows"]]), (0, ["A-10"]), "nobody asked for a set without it")

    def test_only_what_the_page_has_shown_is_done(self) -> None:
        choices = self.choices("A-9")
        self.assertEqual(self.window.execute(choices)["started"], 0, "it has shown nothing yet")
        for change in (lambda: setattr(self.doc.sheets["A-9"], "Name", "Renamed"), lambda: choices.update(raster=[self.id("A-9")]), lambda: choices.update(folder=str(self.out / "Else")),
                       lambda: choices.update(combine=True), lambda: choices.update(only_combined=True), lambda: choices.update(pdf_setup="Full Size")):
            self.window.plan(choices)
            change()
            self.doc.change()
            self.window.project.forget()
            self.assertEqual(self.window.execute(choices)["started"], 0)
        self.assertEqual(self.window.execute(choices)["started"], 1)

    def test_a_sheet_that_changes_while_it_runs_isnt_put_under_the_old_name(self) -> None:
        self.doc.watching.append(self.window.project_changed)
        for change in (lambda sheet: setattr(sheet, "SheetNumber", "ID-42"), lambda sheet: setattr(sheet, "Name", "Other"), lambda sheet: setattr(sheet.parameters[2], "_text", "9")):
            self.begin("A-9", "A-10", template="{Sheet Number} - {Sheet Name} - {Current Revision}")
            self.window.idle(2)
            change(self.doc.sheets["A-10"])
            self.doc.change()
            self.window.idle()
            files = self.heard("export_file")
            self.assertEqual([each["status"] for each in files], ["ok", "failed"])
            self.assertRegex(files[1]["note"], "^The sheet has changed since the file was named: it is .* now. Export it again.$")
        self.begin("A-10", template="{Current Revision}", typed={self.id("A-10"): {"pdf": "Mine"}})
        self.window.idle(1)
        self.doc.sheets["A-10"].parameters[2]._text = "10"
        self.doc.change()
        self.window.idle()
        self.assertEqual(self.heard("export_file")[0]["status"], "ok", "a name that was typed doesn't depend on it")
        self.begin("A-10", typed={self.id("A-10"): {"pdf": "Mine"}})
        self.window.idle(1)
        self.doc.sheets["A-10"].SheetNumber = "A-11"
        self.window.idle()
        self.assertEqual(self.heard("export_file")[0]["status"], "failed", "but it was typed for another number")

    def test_a_project_that_closes_meanwhile(self) -> None:
        self.begin("A-9")
        self.window.idle(1)
        self.doc.IsValidObject = False
        del self.doc.Title, self.doc.Application            # Revit tells nothing anymore
        self.window.idle()
        self.assertEqual(self.heard("export_file")[0]["note"], "The project is closed.")
        self.assertIn("Project: Tower", Path(self.heard("export_finished")[0]["reports"][0]).read_text(encoding="utf-8-sig"))
        with self.assertRaisesRegex(ValueError, "Close this window, too"):
            self.window.plan(self.choices("A-9"))

    def test_revit_is_busy(self) -> None:
        self.doc.IsModifiable = True
        self.assertEqual(self.export("A-9")["status"], "failed")
        self.assertEqual(self.heard("export_file")[0]["note"], "Revit is busy with this project.")

    def test_nothing_begins_when_something_is_in_the_way(self) -> None:
        answer = self.window.execute(self.choices())
        self.assertEqual((answer["started"], answer["plan"]["problems"]), (0, ["Choose at least one sheet."]))
        Path(self.out, "Issue").write_text("a file")
        self.window.plan(self.choices("A-9"))
        answer = self.window.execute(self.choices("A-9"))
        self.assertEqual(answer["started"], 0)
        self.assertRegex(answer["why"], r"Issue can't be written to: ")
        self.assertEqual((self.window.waiting, self.doc.calls), ([], []))

    def test_a_file_that_the_page_hasnt_heard_of_isnt_replaced(self) -> None:
        folder, choices = self.out / "Issue", self.choices("A-9", "A-10")
        folder.mkdir()
        (folder / "A-9 - Schedules.pdf").write_bytes(b"old")
        self.window.plan(choices)
        (folder / "a-10 - DETAILS.pdf").write_bytes(b"somebody else's")
        answer = self.window.execute(choices)
        self.assertEqual((answer["started"], answer["plan"]["ready"], answer["plan"]["replaces"], self.window.waiting), (0, True, 2, []))
        self.assertEqual(self.window.execute(choices)["started"], 2, "now it has")
        self.window.idle()
        self.window.plan(choices)
        (folder / "A-9 - Schedules.pdf").unlink()
        self.assertEqual(self.window.execute(choices)["started"], 2, "one file less is no reason to ask")

    def test_a_file_that_comes_while_it_runs_isnt_replaced(self) -> None:
        issue = self.out / "Issue"
        self.begin("A-9", "A-10", formats=["pdf", "dwg"], by_format=False, combine=True)
        for name in ("A-9 - Schedules.pdf", "a-9 - schedules.DWG", "Tower Combined.pdf"):
            (issue / name).write_text("somebody else's")
        self.window.idle()
        words = "{} has come into the folder since the list was made, so it isn't replaced."
        self.assertEqual([each["note"] for each in self.heard("export_file")], [words.format("A-9 - Schedules.pdf"), words.format("A-9 - Schedules.dwg"), "", "", "Without A-9."])
        self.assertEqual({says(issue / name) for name in ("A-9 - Schedules.pdf", "A-9 - Schedules.dwg", "Tower Combined.pdf")}, {"somebody else's"})
        choices = self.choices("A-10")
        self.window.plan(choices)
        (issue / "A-10 - Details.pdf").unlink()
        self.assertTrue(self.window.execute(choices)["started"])
        (issue / "A-10 - Details.pdf").write_text("somebody else's")
        self.window.idle()
        self.assertEqual(self.heard("export_file")[-1]["note"], words.format("A-10 - Details.pdf"), "the one that would have been replaced was gone")
        self.begin("A-10", combine=True, folder=str(self.out / "Two"))
        (self.out / "Two" / "Tower Combined.pdf").write_text("somebody else's")
        self.window.idle()
        done = self.heard("export_finished")[0]
        self.assertEqual((done["combined"]["why"], done["replaced"], self.files("Two")), (words.format("Tower Combined.pdf"), None, ["A-10 - Details.pdf", "Tower Combined.pdf"]))
        self.assertEqual((self.working(), self.sets()), ([], []))

    def test_one_run_at_a_time(self) -> None:
        self.begin("A-9")
        for call in (lambda: self.window.execute(self.choices("A-9")), lambda: self.window.plan(self.choices("A-9")), self.window.look, self.window.browse, self.window.active_sheet, self.window.examples):
            with self.assertRaisesRegex(ValueError, "An export is running"):
                call()
        self.assertEqual(self.window.init_data(), {"running": True})
        self.window.idle()
        self.window.plan(self.choices("A-9"))

    def test_memory_that_runs_out_is_said_once(self) -> None:
        self.script.stubs["Microsoft.VisualBasic.Devices"].computer.AvailablePhysicalMemory = 1024 ** 3 // 2
        self.export("A-9", "A-10")
        self.assertEqual([each["text"] for each in self.heard("export_note")], [
            "Only 0.5 GB of memory are left, and Revit uses 6 GB. An export can fail when there is none left: close what you don't need."])

    def test_an_error_of_the_tool_itself_ends_the_run(self) -> None:
        self.begin("A-9", "A-10", "A-101", combine=True)
        self.window.idle(2)
        with mock.patch.object(self.window.outside, "views", mock.Mock(side_effect=ZeroDivisionError("oh"))):
            self.window.idle()
        done = self.heard("export_finished")[0]
        self.assertEqual((done["status"], done["ok"], done["skipped"], done["combined"]["path"]), ("partly", 1, 2, ""))
        self.assertEqual(done["sentence"], "1 file exported, 2 left out. The PDFs were not combined, because of an error in this tool.")
        self.assertIn("The export ended early, because of an error in this tool: oh.", [each["text"] for each in self.heard("export_note")])
        self.assertEqual((self.working(), self.export("A-9")["status"]), ([], "done"))


class ReplacingTests(ExportCase):
    def setUp(self) -> None:
        ExportCase.setUp(self)
        self.folder = self.out / "Issue"
        self.folder.mkdir()
        self.pdf, self.dwg = self.folder / "A-9 - Schedules.pdf", self.folder / "A-9 - Schedules.dwg"
        self.pdf.write_bytes(b"%PDF-1.4 from before")
        self.dwg.write_text("from before")

    def test_new_files_take_the_place_of_old_ones(self) -> None:
        self.assertEqual(self.window.plan(self.choices("A-9", formats=["pdf", "dwg"], by_format=False))["replaces"], 2)
        done = self.export("A-9", formats=["pdf", "dwg"], by_format=False)
        self.assertEqual((self.pages("A-9 - Schedules.pdf"), says(self.dwg)), (["A-9"], "A-9 AIA"))
        self.assertEqual((self.files(), self.working()), (["A-9 - Schedules.dwg", "A-9 - Schedules.pcp", "A-9 - Schedules.pdf"], []))
        self.assertEqual(self.replaced(), {self.dwg.name: "from before", self.pdf.name: "%PDF-1.4 from before"}, "the old ones are still there")
        folder = self.replaced_folders()[0]
        self.assertRegex(folder.name, r"^Replaced 20[0-9]{2}-[0-9]{2}-[0-9]{2} [0-9]{4}$")
        self.assertEqual(done["replaced"], {"count": 2, "folder": str(folder), "size": 31})
        self.assertEqual(done["sentence"], "2 files exported. 2 files from before are in _Export Reports\\{} now (1 KB).".format(folder.name))
        self.assertIn("From before, and in {} now\n  {}\n  {}".format(folder, folder / self.pdf.name, folder / self.dwg.name), Path(done["reports"][0]).read_text(encoding="utf-8-sig"))
        self.assertEqual(self.window.open_path(str(folder)), {"why": ""})

    def test_each_run_has_a_folder_of_its_own_for_them(self) -> None:
        for _ in range(3):
            self.export("A-9")
        self.assertEqual([[path.name for path in folder.iterdir()] for folder in self.replaced_folders()], [[self.pdf.name]] * 3)
        self.assertEqual(says(self.replaced_folders()[0] / self.pdf.name), "%PDF-1.4 from before")

    def test_a_run_that_replaces_nothing_has_no_folder_for_it(self) -> None:
        self.assertIsNone(self.export("A-10")["replaced"])
        self.held.add(str(self.pdf))
        self.assertIsNone(self.export("A-9")["replaced"])
        self.assertEqual(self.replaced_folders(), [])

    def test_a_file_that_has_changed_since_the_list_isnt_replaced(self) -> None:
        self.begin("A-9", "A-10")
        self.pdf.write_bytes(b"%PDF-1.4 with somebody's comments")
        self.window.idle()
        self.assertEqual([(each["status"], each["note"]) for each in self.heard("export_file")], [("failed", "A-9 - Schedules.pdf has changed since the list was made, so it isn't replaced."), ("ok", "")])
        self.assertEqual((self.pdf.read_bytes(), self.replaced_folders()), (b"%PDF-1.4 with somebody's comments", []))

    def test_one_that_has_changed_when_export_is_pressed_is_shown_first(self) -> None:
        choices = self.choices("A-9")
        self.window.plan(choices)
        os.utime(self.pdf, (1700000000, 1700000000))
        self.assertEqual((self.window.execute(choices)["started"], self.window.execute(choices)["started"]), (0, 1))

    def test_one_that_changes_at_that_very_moment_goes_back(self) -> None:
        move = self.script.files.File.Move

        def meanwhile(path, place):
            if path == str(self.pdf):
                self.pdf.write_bytes(b"%PDF-1.4 with somebody's comments")
            move(path, place)
        with mock.patch.object(self.script.files.File, "Move", staticmethod(meanwhile)):
            self.export("A-9")
        self.assertRegex(self.heard("export_file")[0]["note"], "^A-9 - Schedules.pdf has changed since the list was made, so it isn't replaced")
        self.assertEqual((self.pdf.read_bytes(), self.replaced_folders()), (b"%PDF-1.4 with somebody's comments", []), "with what somebody wrote")

    def test_somebody_puts_a_file_there_on_the_way(self) -> None:
        move = self.script.files.File.Move

        def meanwhile(path, place):
            move(path, place)
            if path == str(self.pdf):
                self.pdf.write_text("somebody else's")
        with mock.patch.object(self.script.files.File, "Move", staticmethod(meanwhile)):
            done = self.export("A-9")
        self.assertRegex(self.heard("export_file")[0]["note"], r"^A-9 - Schedules.pdf can't be put in its place\. .* In .* now, from before: A-9 - Schedules.pdf\.$")
        self.assertEqual((says(self.pdf), self.replaced(), done["replaced"]["count"]), ("somebody else's", {self.pdf.name: "%PDF-1.4 from before"}, 1))

    def test_a_move_that_somebody_elses_got_ahead_of(self) -> None:
        """The file isn't where it was, and another one is where it should be: that is no answer that got lost."""
        def taken(path, place):
            os.unlink(path)
            Path(place).write_text("somebody else's")
            raise OSError(59, "An unexpected network error occurred")
        with mock.patch.object(self.script.files.File, "Move", staticmethod(taken)):
            self.assertEqual(self.export("A-10")["status"], "failed")
        self.assertEqual(says(self.folder / "A-10 - Details.pdf"), "somebody else's")

    def test_a_place_that_nobody_can_look_at(self) -> None:
        attributes = self.script.files.File.GetAttributes

        def refused(path):
            if path == str(self.pdf):
                raise PermissionError(5, "Access is denied")
            return attributes(path)
        with mock.patch.object(self.script.files.File, "GetAttributes", staticmethod(refused)):
            self.export("A-9")
        self.assertEqual((self.heard("export_file")[0]["note"], says(self.pdf)), ("Nobody can tell whether A-9 - Schedules.pdf is there. Access is denied.", "%PDF-1.4 from before"))

    def test_two_from_before_with_the_same_name_are_both_kept(self) -> None:
        """Two computers can export in the same minute."""
        files, kept, journal = self.script.files, self.out / "Kept", []
        kept.mkdir()
        (kept / self.pdf.name).write_text("of the other computer")
        new = Path(files.working_folder(str(self.folder)), "sheet.pdf")
        new.write_text("new")
        away = files.put([(str(new), str(self.pdf))], {str(self.pdf).lower(): files.version_of(str(self.pdf))}, lambda: str(kept), journal.extend)
        self.assertEqual({path.name: says(path) for path in kept.iterdir()}, {"A-9 - Schedules.pdf": "of the other computer", "A-9 - Schedules 2.pdf": "%PDF-1.4 from before"})
        self.assertEqual((away, journal[0][:2]), ([(str(self.pdf), str(kept / "A-9 - Schedules 2.pdf"), 20)], [str(self.pdf), str(kept / "A-9 - Schedules 2.pdf")]))
        new.write_text("newer")
        move = files.File.Move

        def no_way(path, place):
            if ".fw-" in path or str(kept) in path:
                raise OSError(5, "Access is denied")
            move(path, place)
        with mock.patch.object(files.File, "Move", staticmethod(no_way)), self.assertRaises(files.NotWritten) as reason:
            files.put([(str(new), str(self.pdf))], {str(self.pdf).lower(): files.version_of(str(self.pdf))}, lambda: str(kept), journal.extend)
        self.assertRegex(str(reason.exception), r"Kept now, from before: A-9 - Schedules 3\.pdf\.$", "the name that it has there")

    # What the fourth review found: each of these lost a file, or said something that wasn't so.

    def test_a_move_looks_at_the_file_again_before_each_try(self) -> None:
        files, move, tries = self.script.files, self.script.files.File.Move, []
        version, place = files.version_of(str(self.pdf)), str(self.folder / "there.pdf")

        def busy(path, target):
            tries.append(1)
            self.pdf.write_text("somebody's")
            raise OSError(32, "The process cannot access the file")
        with mock.patch.object(files.File, "Move", staticmethod(busy)), mock.patch.object(files, "WAITS", (0, 0, 0)), self.assertRaises(files.Changed):
            files._move(str(self.pdf), place, version)
        self.assertEqual((len(tries), says(self.pdf)), (1, "somebody's"), "that one isn't touched")
        with self.assertRaises(files.Changed):
            files._move(str(self.folder / "none.pdf"), place, None)
        version, attributes, gone = files.version_of(str(self.dwg)), files.File.GetAttributes, []

        def lost(path, target):
            move(path, target)
            gone.append(1)
            raise OSError(59, "An unexpected network error occurred")

        def once(path):
            if len(gone) == 1:
                gone.append(1)
                raise OSError(53, "The network path was not found")
            return attributes(path)
        with mock.patch.object(files.File, "Move", staticmethod(lost)), mock.patch.object(files.File, "GetAttributes", staticmethod(once)), mock.patch.object(files, "WAITS", (0, 0)):
            files._move(str(self.dwg), place, version)
        self.assertEqual((says(place), self.dwg.exists()), ("from before", False), "it was done, though nobody could see it at first")

    def test_another_file_gets_there_while_it_waits_to_try_again(self) -> None:
        """On the way back, too: a sync writes the new companion again just when it is to be taken away."""
        files, move, pcp = self.script.files, self.script.files.File.Move, self.folder / "A-9 - Schedules.pcp"
        self.held.add(str(self.dwg))
        tries = []

        def synced(path, place):
            if path == str(pcp):
                tries.append(1)
                if len(tries) == 1:
                    pcp.write_text("synced just now")
                    raise OSError(32, "The process cannot access the file")
            move(path, place)
        with mock.patch.object(files.File, "Move", staticmethod(synced)), mock.patch.object(files, "WAITS", (0, 0)):
            self.export("A-9", formats=["dwg"], by_format=False)
        self.assertEqual((says(pcp), says(self.dwg)), ("synced just now", "from before"))

    def test_another_file_comes_along_on_the_way_back(self) -> None:
        files, move, pcp = self.script.files, self.script.files.File.Move, self.folder / "A-9 - Schedules.pcp"
        self.held.add(str(self.dwg))
        for can_go_back in (True, False):
            pcp.unlink(missing_ok=True)

            def synced(path, place):
                if path == str(pcp):
                    pcp.write_text("synced just now")
                elif ".fw-" in path and place == str(pcp) and pcp.with_name("seen").exists() and not can_go_back:
                    raise OSError(5, "Access is denied")
                move(path, place)
                pcp.with_name("seen").write_text("")
            with mock.patch.object(files.File, "Move", staticmethod(synced)):
                self.export("A-9", formats=["dwg"], by_format=False)
            pcp.with_name("seen").unlink()
            found = [path for path in self.folder.rglob("A-9 - Schedules.pcp") if says(path) == "synced just now"]
            self.assertEqual(len(found), 1, "it is never deleted with the working folder")
            if not can_go_back:
                self.assertIn("{} could not be deleted: it has something in it that isn't from Sheet Export: A-9 - Schedules.pcp.".format(found[0].parent), [each["text"] for each in self.heard("export_note")])

    def test_a_new_file_that_is_gone_before_it_goes(self) -> None:
        put = self.script.files.put

        def without(pairs, *rest):
            os.unlink(pairs[0][0])
            return put(pairs, *rest)
        with mock.patch.object(self.script.files, "put", without):
            self.export("A-9")
        self.assertEqual((self.heard("export_file")[0]["note"], says(self.pdf), self.replaced_folders()), ("The new A-9 - Schedules.pdf was taken away before it got to its place.", "%PDF-1.4 from before", []))

    def test_an_old_file_that_nobody_can_find_is_told(self) -> None:
        """A server can say for a moment that there is no such file, though it has just put it there."""
        files, attributes = self.script.files, self.script.files.File.GetAttributes

        def stale(path):
            if "Replaced " in path and path.endswith(".pdf"):
                raise FileNotFoundError(2, "Could not find file")
            return attributes(path)
        with mock.patch.object(files.File, "GetAttributes", staticmethod(stale)):
            self.export("A-9")
        folder = self.replaced_folders()[0]
        self.assertEqual((self.pdf.exists(), self.replaced()), (False, {self.pdf.name: "%PDF-1.4 from before"}))
        self.assertRegex(self.heard("export_file")[0]["note"], r"Nobody can tell now what became of A-9 - Schedules\.pdf\. Look there again, and in .*Replaced ")
        more = self.open().init_data()["unfinished"][0]
        self.assertRegex(more["sentence"], "^Not everything of an export got to its place, on ")
        self.assertEqual(more["more"][:3], ["It ended while files were taking their places.", "Missing: A-9 - Schedules.pdf.", "In {}, from before: A-9 - Schedules.pdf. Put them back by hand if you need them.".format(folder)])
        (folder / self.pdf.name).rename(self.pdf)
        self.assertEqual(self.open().init_data()["unfinished"], [])

    def test_a_way_back_whose_answer_got_lost(self) -> None:
        files, move, attributes, gone = self.script.files, self.script.files.File.Move, self.script.files.File.GetAttributes, []

        def lost(path, place):
            if ".fw-" in path:
                raise OSError(5, "Access is denied")
            move(path, place)
            if "Replaced " in path:
                gone.append(1)
                raise OSError(59, "An unexpected network error occurred")

        def unreachable(path):
            if gone:
                raise OSError(53, "The network path was not found")
            return attributes(path)
        with mock.patch.object(files.File, "Move", staticmethod(lost)), mock.patch.object(files.File, "GetAttributes", staticmethod(unreachable)):
            self.export("A-9")
        self.assertEqual((says(self.pdf), self.replaced()), ("%PDF-1.4 from before", {}))
        self.assertNotIn("now, from before", self.heard("export_file")[0]["note"], "it isn't said to be where it isn't")
        self.assertEqual(self.open().init_data()["unfinished"], [], "and the next time everybody can see that all is well")

    def test_nothing_moves_that_cant_be_written_down(self) -> None:
        with mock.patch.object(self.script.records, "_write", mock.Mock(side_effect=OSError(28, "No space left"))):
            self.export("A-9", "A-10")
        self.assertEqual([each["note"] for each in self.heard("export_file")], ["Nothing was replaced, because Sheet Export can't write down on this computer what it is doing. Is there room left on the disk?", ""])
        self.assertEqual((says(self.pdf), self.replaced_folders()), ("%PDF-1.4 from before", []))

    def test_without_a_report_the_next_window_says_where_the_old_ones_are(self) -> None:
        with mock.patch.object(self.script.files, "write_new", mock.Mock(side_effect=OSError(53, "The network path was not found"))):
            self.export("A-9")
        self.assertEqual(self.open().init_data()["unfinished"][0]["more"], ["Files from before that it had replaced are in {}.".format(self.replaced_folders()[0])])
        self.assertEqual((self.open().init_data()["unfinished"], list(Path(self.script.records.FOLDER).glob("note-*"))), ([], []))
        with mock.patch.object(self.script.files, "write_new", mock.Mock(side_effect=OSError(53, "The network path was not found"))):
            self.export("A-10", combine=True, only_combined=True, folder=str(self.out / "Else"))
        self.assertEqual(self.open().init_data()["unfinished"], [], "nothing from before has moved")

    def test_a_file_beside_a_dwg_is_only_replaced_by_its_own_sheet(self) -> None:
        for name in ("Logo.png", "A-10 - Details-Logo.png"):
            (self.folder / name).write_text("issued")
        real = self.doc.Export

        def export(folder, name, ids, options):
            Path(folder, "A-10 - Details-Logo.png").write_text("of " + name)
            return real(folder, name, ids, options)
        self.doc.Export = export
        self.export("A-9", "A-10", formats=["dwg"], by_format=False)
        self.assertEqual([(each["status"], each["note"][:49]) for each in self.heard("export_file")], [("failed", "Revit wrote A-10 - Details-Logo.png with it, and "), ("ok", "")])
        self.assertEqual((says(self.folder / "A-10 - Details-Logo.png"), self.replaced()), ("of A-10 - Details", {"A-10 - Details-Logo.png": "issued"}))

    def test_a_file_that_a_dwg_relies_on_goes_meanwhile(self) -> None:
        pcp, move = self.folder / "A-9 - Schedules.pcp", self.script.files.File.Move
        pcp.write_text("plot")

        def meanwhile(path, place):
            move(path, place)
            pcp.unlink(missing_ok=True)
        with mock.patch.object(self.script.files.File, "Move", staticmethod(meanwhile)):
            self.export("A-9", formats=["dwg"], by_format=False)
        self.assertEqual((self.heard("export_file")[0]["note"], says(self.dwg)), ("A-9 - Schedules.pcp, which belongs to it, was changed or taken away meanwhile.", "from before"))

    def test_two_reports_at_the_same_moment(self) -> None:
        files, free = self.script.files, self.script.files.free

        def taken(path):
            found = free(path)
            if not Path(found).exists() and "2" not in Path(found).stem:
                Path(found).write_text("another computer's")
            return found
        with mock.patch.object(files, "free", taken):
            made = files.write_new(str(self.folder), "Report", ".txt", b"ours")
        self.assertEqual((Path(made).name, says(made), says(self.folder / "Report.txt")), ("Report 2.txt", "ours", "another computer's"))
        with self.assertRaises(OSError):
            files.write_new(str(self.folder / "gone"), "Report", ".txt", b"ours")

    def test_a_folder_in_the_place_of_a_file(self) -> None:
        self.pdf.unlink()
        self.pdf.mkdir()
        made = self.window.plan(self.choices("A-9"))
        self.assertEqual((made["ready"], made["rows"][0]["problems"], made["replaces"]), (False, ["There is a folder named A-9 - Schedules.pdf."], 0))

    def test_without_a_folder_for_the_old_one_it_stays(self) -> None:
        with mock.patch.object(self.script.files, "new_folder", mock.Mock(side_effect=OSError(28, "There is not enough space on the disk"))):
            self.export("A-9")
        self.assertEqual(self.heard("export_file")[0]["note"], "There is no folder for the file from before, so it isn't replaced. There is not enough space on the disk.")
        self.assertEqual((says(self.pdf), self.working()), ("%PDF-1.4 from before", []))

    def test_an_export_that_fails_leaves_the_old_ones(self) -> None:
        def half(doc, options):
            self.assertTrue(self.dwg.exists() and self.pdf.exists(), "they are where they were while Revit works")
            Path(self.doc.calls[-1][3], "sheet.pdf").write_text("half")
            raise Refusal("no")
        self.doc.trouble = {("A-9", "pdf"): half, ("A-9", "dwg"): half}
        self.export("A-9", formats=["pdf", "dwg"], by_format=False)
        self.assertEqual((self.pdf.read_bytes(), self.dwg.read_text(), self.files(), self.working()), (b"%PDF-1.4 from before", "from before", [self.dwg.name, self.pdf.name], []))

    def test_a_file_that_somebody_has_for_a_moment(self) -> None:
        """As a virus scanner has one that was just written."""
        real, tries = self.script.files.File.Move, []

        def busy(*args):
            tries.append(args)
            if len(tries) < 3:
                raise OSError(1224, "The requested operation cannot be performed on a file with a user-mapped section open")
            real(*args)
        with mock.patch.object(self.script.files.File, "Move", staticmethod(busy)), mock.patch.object(self.script.files, "WAITS", (0, 0, 0)):
            self.assertEqual(self.export("A-9")["status"], "done")
        self.assertEqual((len(tries), self.pages("A-9 - Schedules.pdf"), self.working()), (4, ["A-9"], []))

    def test_a_move_whose_answer_got_lost_is_done(self) -> None:
        real = self.script.files.File.Move

        def lost(path, place):
            real(path, place)
            raise OSError(59, "An unexpected network error occurred")
        with mock.patch.object(self.script.files.File, "Move", staticmethod(lost)):
            self.assertEqual(self.export("A-9")["status"], "done")
        self.assertEqual((self.pages("A-9 - Schedules.pdf"), self.replaced(), self.working()), (["A-9"], {self.pdf.name: "%PDF-1.4 from before"}, []))

    def test_a_read_only_file_stays(self) -> None:
        self.pdf.chmod(0o444)
        self.addCleanup(self.pdf.chmod, 0o666)
        with mock.patch.object(self.script.files, "WAITS", (0,)), mock.patch.object(self.script.files.time, "sleep", mock.Mock(side_effect=AssertionError("it stays read-only"))):
            self.export("A-9")
        self.assertEqual(self.heard("export_file")[0]["note"], "A-9 - Schedules.pdf is read-only, so it isn't replaced.")
        self.assertEqual(self.pdf.read_bytes(), b"%PDF-1.4 from before")

    def test_a_file_that_is_open_elsewhere_stays(self) -> None:
        self.held.update((str(self.pdf), str(self.dwg)))
        done = self.export("A-9", "A-10", formats=["pdf", "dwg"], by_format=False)
        self.assertEqual((done["ok"], done["failed"]), (2, 2))
        for each in self.heard("export_file")[:2]:
            self.assertRegex(each["note"], r"^A-9 - Schedules\.(pdf|dwg) is open in another program. Close it there, then export again.$")
        self.assertEqual((self.pdf.read_bytes(), self.dwg.read_text(), self.working()), (b"%PDF-1.4 from before", "from before", []))
        self.assertEqual([(number, kind) for number, kind, *_ in self.doc.calls].count(("A-9", "pdf")), 1, "no raster for a file that is only locked")

    def test_a_connection_that_is_gone_in_the_middle(self) -> None:
        """Nobody can tell then what has happened, so nothing is said to be as it was."""
        files, move, gone = self.script.files, self.script.files.File.Move, []

        def until(path, place):
            if path == str(self.pdf):
                move(path, place)
                gone.append(True)
            if gone:
                raise OSError(53, "The network path was not found")
            move(path, place)
        attributes = files.File.GetAttributes

        def unreachable(path):
            if gone:
                raise OSError(53, "The network path was not found")
            return attributes(path)
        with mock.patch.object(files.File, "Move", staticmethod(until)), mock.patch.object(files.File, "GetAttributes", staticmethod(unreachable)):
            done = self.export("A-9")
        self.assertEqual((self.pdf.exists(), self.replaced(), done["replaced"]), (False, {self.pdf.name: "%PDF-1.4 from before"}, None))
        self.assertEqual(self.heard("export_file")[0]["note"], "A-9 - Schedules.pdf can't be replaced. The network path was not found. Nobody can tell now what became of A-9 - Schedules.pdf. Look there again, and in {}.".format(
            self.replaced_folders()[0]))
        self.assertRegex(self.heard("export_note")[-1]["text"], r"\.fw-[0-9a-f]{6} could not be deleted: The network path was not found\.$")
        self.assertIn(self.heard("export_file")[0]["note"], [each["text"] for each in self.heard("export_note")], "nobody has to look for it in the list")
        self.assertIn(self.working()[0], Path(done["reports"][0]).read_text(encoding="utf-8-sig"))

    def test_only_working_folders_and_own_files_are_ever_deleted(self) -> None:
        files = self.script.files
        for path in (self.folder, self.folder / ".fw-xyz123", self.folder / ".fw-12345", self.folder / "a.fw-123456", self.folder / ".fw-123456" / "x"):
            with self.assertRaisesRegex(ValueError, "so it stays"):
                files.put_away(str(path), lambda *_: True)
        for path in (self.pdf, self.folder / "set-12345.pdf", self.folder / "set-0123456789ab.pdf.dwg", self.folder / "a set-0123456789ab.pdf"):
            with self.assertRaisesRegex(ValueError, "so it stays"):
                files.delete_set(str(path))

        for path in (self.folder, self.folder / "singles-123", self.folder / "singles-0123456789ab x"):
            with self.assertRaisesRegex(ValueError, "so it stays"):
                files.delete_singles(str(path), {})
        folder = Path(files.working_folder(str(self.folder)))
        for name in ("ours.pdf", "changed.pdf", "theirs.txt"):
            (folder / name).write_text(name)
        made = {name: files.version_of(str(folder / name)) for name in ("ours.pdf", "changed.pdf")}
        (folder / "changed.pdf").write_text("by somebody else")
        (folder / "a folder").mkdir()
        self.assertEqual(files.put_away(str(folder), lambda name, version: made.get(name) == version), "it has something in it that isn't from Sheet Export: a folder, changed.pdf, theirs.txt")
        self.assertEqual(sorted(path.name for path in folder.iterdir()), ["a folder", "changed.pdf", "theirs.txt"])

    def test_a_place_that_cant_be_reached_isnt_empty(self) -> None:
        files, folder = self.script.files, Path(self.script.files.working_folder(str(self.folder)))
        self.assertEqual(files.put_away(str(self.folder / ".fw-123456"), lambda *_: True), "")
        self.assertRegex(files.put_away(str(self.out / "gone" / ".fw-123456"), lambda *_: True), "Could not find a part of the path")
        with mock.patch.object(files.File, "GetAttributes", staticmethod(mock.Mock(side_effect=PermissionError(5, "Access is denied")))):
            self.assertEqual((files.put_away(str(folder), lambda *_: True), folder.exists()), ("Access is denied", True))

    def test_what_is_in_a_folder(self) -> None:
        files = self.script.files
        found = files.listing(str(self.folder))
        self.assertEqual(found[self.pdf.name.lower()], (files.version_of(str(self.pdf)), self.pdf.name))
        self.assertEqual((files.version_of(str(self.folder / "none.pdf")), files.listing(str(self.out))["issue"]), (None, (None, "Issue")))
        with self.assertRaisesRegex(files.NotWritten, "^There is a folder named Issue.$"):
            files.version_of(str(self.folder))
        with self.assertRaisesRegex(OSError, "Could not find a part of the path"):
            files.version_of(str(self.out / "gone" / "a.pdf"))


class CombinedTests(ExportCase):
    def test_one_pdf_of_all(self) -> None:
        done = self.export("A-101", "A-9", "A-000", combine=True, set="Permit Set")
        self.assertEqual((done["status"], done["sentence"]), ("done", "3 files exported. The combined PDF has all sheets."))
        self.assertEqual(self.pages("Tower Combined.pdf"), ["A-000", "A-101", "A-9"])
        self.assertEqual(self.files(), ["A-000 - Cover.pdf", "A-101 - Finish Plan - Level 1.pdf", "A-9 - Schedules.pdf", "Tower Combined.pdf"])
        self.assertEqual({key: self.heard("export_file")[-1][key] for key in ("id", "name", "note", "status")}, {"id": "", "name": "Tower Combined.pdf", "note": "", "status": "ok"})
        self.assertIn("combine", [each["phase"] for each in self.heard("export_progress")])

    def singles(self) -> list[str]:
        """The folders on this computer with single PDFs that wait for the combined one."""
        return [path.name for path in Path(self.script.records.FOLDER).glob("singles-*")]

    def test_only_the_combined_one(self) -> None:
        issue = self.out / "Issue"
        issue.mkdir()
        (issue / "A-9 - Schedules.pdf").write_text("issued")
        self.assertEqual(self.window.plan(self.choices("A-9", "A-10", combine=True, only_combined=True))["replaces"], 0, "a single one from before is in nobody's way")
        self.begin("A-9", "A-10", combine=True, only_combined=True, formats=["pdf", "dwg"], by_format=False)
        self.window.idle(3)
        self.assertEqual((self.files(), len(self.singles())), (["A-9 - Schedules.pdf"], 1), "there is never a single one in the folder")
        self.window.idle()
        done = self.heard("export_finished")[0]
        self.assertEqual(self.files(), ["A-10 - Details.dwg", "A-10 - Details.pcp", "A-9 - Schedules.dwg", "A-9 - Schedules.pcp", "A-9 - Schedules.pdf", "Tower Combined.pdf"])
        self.assertEqual((says(issue / "A-9 - Schedules.pdf"), self.singles(), done["replaced"]), ("issued", [], None))
        self.assertEqual((done["status"], done["singles"]), ("done", {"inside": True, "folder": "", "why": ""}))
        self.assertEqual(done["sentence"], "The combined PDF has all 2 sheets. 2 other files exported.")
        self.assertEqual([each["number"] for each in self.heard("export_file") if each["inside"]], ["A-9", "A-10"], "the page hears of it")
        self.assertEqual(self.export("A-9", combine=True, only_combined=True)["sentence"], "The combined PDF has the one sheet. 1 file from before is in _Export Reports\\{} now (1 KB).".format(
            self.replaced_folders()[0].name))

    def test_a_sheet_that_is_missing_in_it(self) -> None:
        self.export("A-9", "A-10", "A-101", combine=True)
        before = {name: (self.out / "Issue" / name).read_bytes() for name in self.files()}
        self.doc.trouble = {("A-10", "pdf"): refuse("no")}
        done = self.export("A-9", "A-10", "A-101", combine=True, only_combined=True)
        folder = Path(done["singles"]["folder"])
        self.assertEqual((done["status"], done["combined"]["missing"], done["singles"]["inside"], folder.parent), ("partly", ["A-10"], False, self.out / "Issue"))
        self.assertRegex(folder.name, r"^Single PDFs 20[0-9-]{8} [0-9]{4}$")
        self.assertEqual(done["sentence"], "2 files exported, 1 failed. The combined PDF lacks A-10. It is named Tower Combined incomplete.pdf. The single PDFs are in the folder {}.".format(folder.name))
        self.assertEqual(sorted(path.name for path in folder.iterdir()), ["A-101 - Finish Plan - Level 1.pdf", "A-9 - Schedules.pdf"])
        self.assertEqual([Path(each["path"]).parent for each in self.heard("export_file")[-2:]], [folder, folder], "the page opens them there")
        self.assertEqual((self.window.open_path(str(folder / "A-9 - Schedules.pdf")), self.window.open_path(str(folder)), self.singles()), ({"why": ""}, {"why": ""}, []))
        self.assertEqual({name: (self.out / "Issue" / name).read_bytes() for name in before}, before, "those from before are as they were")
        self.assertEqual([each["phase"] for each in self.heard("export_progress")][-4:], ["combine", "singles", "singles", "report"])
        self.assertIn(("Tower Combined incomplete.pdf", "Without A-10."), [(each["name"], each["note"]) for each in self.heard("export_file")])
        self.assertEqual((self.pages("Tower Combined incomplete.pdf"), self.pages("Tower Combined.pdf")), (["A-9", "A-101"], ["A-9", "A-10", "A-101"]))
        self.doc.trouble = {("A-9", "pdf"): refuse("no")}
        self.assertEqual(Path(self.export("A-9", "A-10", combine=True)["combined"]["path"]).name, "Tower Combined incomplete 2.pdf", "another one that lacks other sheets doesn't replace it")
        self.assertEqual(self.pages("Tower Combined incomplete.pdf"), ["A-9", "A-101"])

    def test_single_ones_that_cant_get_there(self) -> None:
        self.doc.trouble = {("A-10", "pdf"): refuse("no")}
        copy = self.script.files.File.Copy

        def full(source, target):
            if "Single PDFs" in target and "A-101" in target:
                raise OSError(112, "There is not enough space on the disk")
            copy(source, target)
        with mock.patch.object(self.script.files.File, "Copy", staticmethod(full)):
            done = self.export("A-9", "A-10", "A-101", combine=True, only_combined=True)
        local = Path(self.script.records.FOLDER, self.singles()[0])
        self.assertEqual(sorted(path.name for path in local.iterdir()), ["A-101 - Finish Plan - Level 1.pdf", "A-9 - Schedules.pdf"], "nothing is lost")
        self.assertEqual(done["singles"]["why"], "Not all single PDFs could be copied into the folder. There is not enough space on the disk. All of them are in {}. Delete that folder when you don't need it.".format(local))
        self.assertEqual((self.heard("export_note")[-1], done["sentence"]), ({"text": done["singles"]["why"], "warns": True}, "2 files exported, 1 failed. The combined PDF lacks A-10. It is named Tower Combined incomplete.pdf."))

    def test_an_error_after_they_are_there_doesnt_copy_them_again(self) -> None:
        self.doc.trouble = {("A-10", "pdf"): refuse("no")}
        self.begin("A-9", "A-10", combine=True, only_combined=True)
        progress = self.window.run.progress

        def broken():
            if self.window.run.phase == "report":
                raise RuntimeError("odd")
            return progress()
        with mock.patch.object(self.window.run, "progress", broken):
            self.window.idle()
        self.assertEqual(len(list((self.out / "Issue").glob("Single PDFs *"))), 1)

    def test_no_single_ones_and_no_combined_one(self) -> None:
        self.doc.trouble = {("A-9", "pdf"): refuse("no")}
        done = self.export("A-9", combine=True, only_combined=True)
        self.assertEqual((done["status"], done["singles"], self.files(), self.singles()), ("failed", None, [], []))

    def test_a_stop_leaves_the_single_ones(self) -> None:
        self.begin("A-9", "A-10", combine=True, only_combined=True)
        self.window.idle(2)
        self.window.stop()
        self.window.idle()
        done = self.heard("export_finished")[0]
        self.assertEqual((done["status"], [Path(name).name for name in self.files()], self.singles()), ("stopped", ["A-9 - Schedules.pdf"], []))

    def test_an_error_of_the_tool_leaves_the_single_ones(self) -> None:
        self.begin("A-9", "A-10", combine=True, only_combined=True)
        self.window.idle(2)
        with mock.patch.object(self.window.outside, "rest", mock.Mock(side_effect=RuntimeError("odd"))):
            self.window.idle()
        done = self.heard("export_finished")[0]
        self.assertEqual((len(self.files()), Path(done["singles"]["folder"]).is_dir()), (done["ok"], True))

    def test_it_is_made_on_this_computer_and_checked_where_it_arrives(self) -> None:
        self.begin("A-9", "A-10", combine=True)
        self.window.idle(2)
        self.assertEqual((len(self.sets()), self.working()), (1, []))
        copy = self.script.files.File.Copy

        def cut(source, target):
            copy(source, target)
            Path(target).write_bytes(Path(target).read_bytes().replace(b"A-9", b"B-9"))
        with mock.patch.object(self.script.files.File, "Copy", staticmethod(cut)):
            self.window.idle()
        done = self.heard("export_finished")[0]
        self.assertEqual(done["status"], "partly")
        self.assertRegex(done["combined"]["why"], r"^set-[0-9a-f]{12}\.pdf did not arrive in .*\.fw-[0-9a-f]{6} as it was made\.$")
        self.assertEqual((self.files(), self.working(), self.sets()), (["A-10 - Details.pdf", "A-9 - Schedules.pdf"], [], []))

    def test_a_file_that_somebody_puts_beside_the_copy_of_it(self) -> None:
        move = self.script.files.File.Move

        def meanwhile(path, place):
            if place.endswith("Tower Combined.pdf"):
                Path(path).with_name("theirs.txt").write_text("theirs")
            move(path, place)
        with mock.patch.object(self.script.files.File, "Move", staticmethod(meanwhile)):
            self.assertEqual(self.export("A-9", combine=True)["status"], "done")
        self.assertIn("theirs.txt", [Path(name).name for name in self.files()])
        self.assertRegex(self.heard("export_note")[-1]["text"], "could not be deleted: it has something in it that isn't from Sheet Export: theirs.txt.$")

    def test_a_page_that_doesnt_get_into_it(self) -> None:
        combining, choices = self.script.writer.combining, {"combine": True}
        real = combining.read
        with mock.patch.object(combining, "read", lambda path: "" if self.doc.calls[-1][0] == "A-9" else real(path)):
            done = self.export("A-9", "A-10", **choices)
        self.assertEqual((done["status"], done["combined"]["why"]), ("partly", "The PDFs were not combined, because these didn't get into it: A-9."))
        self.assertEqual((self.files(), self.sets()), (["A-10 - Details.pdf", "A-9 - Schedules.pdf"], []))
        add = combining.Combined.add
        with mock.patch.object(combining.Combined, "add", lambda whole, text: add(whole, text) + 1):
            self.assertEqual(self.export("A-9", **choices)["combined"]["why"], "A-9 can't be combined: it has 2 pages.")

    def test_a_page_is_never_in_it_twice(self) -> None:
        """What can go wrong for a sheet goes wrong before its page is in there: it is tried again as raster."""
        put, tries = self.script.files.put, []

        def full(*args):
            tries.append(1)
            if len(tries) == 1:
                raise MemoryError("There is no memory left.")
            return put(*args)
        with mock.patch.object(self.script.files, "put", full):
            done = self.export("A-9", "A-10", combine=True, only_combined=True)
        self.assertEqual((self.pages("Tower Combined.pdf"), done["status"], self.files()), (["A-9 raster", "A-10"], "done", ["Tower Combined.pdf"]))

    def test_one_that_a_frozen_revit_left_goes_a_week_later(self) -> None:
        folder = Path(self.script.records.FOLDER)
        folder.mkdir()
        old, young, other = [folder / name for name in ("set-000000000001.pdf", "set-000000000002.pdf", "settled.pdf")]
        singles = folder / "singles-000000000001"
        singles.mkdir()
        for path in (old, young, other, singles / "redlines.txt"):
            path.write_text("half")
        for path in (old, other, singles):
            os.utime(path, (1700000000, 1700000000))
        self.export("A-9", combine=True)
        self.assertEqual((self.sets(), other.exists(), (singles / "redlines.txt").exists()), ([young.name], True, True), "single PDFs wait until somebody deletes them")

    def test_the_combined_one_never_looks_at_the_place_of_a_file(self) -> None:
        put = self.script.files.put

        def and_then_somebody_else(pairs, *rest):
            away = put(pairs, *rest)
            if pairs[0][1].endswith("A-9 - Schedules.pdf"):
                Path(pairs[0][1]).write_bytes(revit_export.small_pdf("OTHER JOB"))
            return away
        with mock.patch.object(self.script.files, "put", and_then_somebody_else):
            self.export("A-9", "A-10", combine=True)
        self.assertEqual((self.pages("Tower Combined.pdf"), self.pages("A-9 - Schedules.pdf")), (["A-9", "A-10"], ["OTHER JOB"]))

    def test_a_pdf_that_cant_be_combined(self) -> None:
        (self.out / "Issue").mkdir()
        old = self.out / "Issue" / "Tower Combined.pdf"
        old.write_bytes(b"%PDF-1.4 from before")
        real = self.doc.Export

        def protected(folder, *rest):
            real(folder, *rest)
            path = Path(folder, "sheet.pdf")
            path.write_bytes(path.read_bytes().replace(b"/Root 1 0 R", b"/Encrypt 5 0 R /Root 1 0 R"))
            return True
        self.doc.Export = protected
        done = self.export("A-9", "A-10", combine=True, only_combined=True)
        self.assertEqual((done["status"], done["ok"], done["combined"]["path"], done["replaced"]), ("partly", 2, "", None))
        folder = Path(done["singles"]["folder"]).name
        self.assertEqual(done["sentence"], "2 files exported. A-9 can't be combined: it is protected. The single PDFs are in the folder {}.".format(folder))
        self.assertEqual((old.read_bytes(), self.working()), (b"%PDF-1.4 from before", []))
        self.assertEqual(self.files(), [folder + "\\A-10 - Details.pdf", folder + "\\A-9 - Schedules.pdf", "Tower Combined.pdf"])
        with mock.patch.object(self.script.writer.combining, "LARGEST", 100):
            self.doc.Export = real
            done = self.export("A-9", combine=True)
        self.assertEqual((done["ok"], done["combined"]["why"], len(self.doc.calls)), (1, "A-9 can't be combined: it is too large.", 3), "that is no reason to try raster")

    def test_a_combined_one_that_is_open(self) -> None:
        self.export("A-9", combine=True)
        self.held.add(str(self.out / "Issue" / "Tower Combined.pdf"))
        done = self.export("A-9", "A-10", combine=True, only_combined=True)
        self.assertRegex(done["combined"]["why"], "^Tower Combined.pdf is open in another program")
        self.assertEqual(self.pages("Tower Combined.pdf"), ["A-9"])
        self.assertIn("A-10 - Details.pdf", [Path(name).name for name in self.files()])

    def test_nothing_to_combine(self) -> None:
        self.doc.trouble = {("A-9", "pdf"): refuse("no")}
        done = self.export("A-9", combine=True)
        self.assertEqual(done["combined"]["why"], "The PDFs were not combined, because none of them was made.")
        self.assertIsNone(self.export("A-9", formats=["dwg"], combine=True)["combined"])


class StoppingTests(ExportCase):
    def test_a_stop_comes_between_two_files(self) -> None:
        self.begin("A-9", "A-10", "A-101", combine=True, only_combined=True, open_folder=True)
        self.window.idle(2)
        self.assertEqual(self.window.stop(), {"stopping": True})
        self.window.idle()
        done = self.heard("export_finished")[0]
        self.assertEqual((done["status"], done["title"], done["ok"], done["skipped"], done["not_done"]), ("stopped", "Stopped", 1, 2, [self.id("A-10"), self.id("A-101")]))
        self.assertEqual(done["sentence"], "1 file exported, 2 left out. The PDFs were not combined, because the export was stopped. The single PDFs are in the folder {}.".format(
            Path(done["singles"]["folder"]).name))
        self.assertEqual(([Path(name).name for name in self.files()], self.working()), (["A-9 - Schedules.pdf"], []))
        self.assertEqual([each["note"] for each in self.heard("export_file")], ["", "Stopped before this file.", "Stopped before this file.", ""], "and where the first one is now")
        self.assertEqual(self.window.stop(), {"stopping": False})

    def test_a_stop_while_the_page_reads_which_file_is_next(self) -> None:
        self.begin("A-9")
        self.window.idle(1)
        self.window.stop()
        self.window.idle()
        self.assertEqual((self.doc.calls, self.heard("export_finished")[0]["title"]), ([], "Stopped"))

    def test_a_stop_that_comes_too_late_changes_nothing(self) -> None:
        for phase in ("combine", "report"):
            self.begin("A-9", "A-10", combine=True)
            while not self.heard("export_progress") or self.heard("export_progress")[-1]["phase"] != phase:
                self.window.idle(1)
            self.window.stop()
            self.window.idle()
            done = self.heard("export_finished")[0]
            self.assertEqual((done["status"], done["sentence"].startswith("2 files exported. The combined PDF has all sheets.")), ("done", True))

    def test_closing_stops_it_first(self) -> None:
        args = types.SimpleNamespace(Cancel=False)
        self.begin("A-9", "A-10")
        self.window.idle(2)
        self.window._allow_close = True
        self.window._on_window_closing(None, args)
        self.assertEqual((args.Cancel, self.window._allow_close, len(self.heard("export_stopping"))), (True, False, 1))
        self.window.idle()
        self.assertEqual(self.heard("export_finished")[0]["title"], "Stopped")
        args = types.SimpleNamespace(Cancel=False)
        self.window._on_window_closing(None, args)
        self.assertFalse(args.Cancel)

    def test_close_says_that_it_doesnt_close_yet(self) -> None:
        self.begin("A-9", "A-10")
        self.window.idle(2)
        self.assertEqual((self.window.close_window(), self.window.closed), ({"closed": False}, False))
        self.window.idle()
        self.assertEqual((self.heard("export_finished")[0]["title"], len(self.doc.calls)), ("Stopped", 1))
        self.assertEqual((self.window.close_window(), self.window.closed), ({"closed": True}, True))

    def test_a_page_that_is_gone_stops_it(self) -> None:
        self.begin("A-9", "A-10", "A-101")
        self.window.deaf = True
        self.window.idle()
        self.assertEqual(len(self.doc.calls), 0)
        self.assertIsNone(self.window.steps)

    def test_nothing_is_exported_once_the_window_has_gone(self) -> None:
        self.begin("A-9")
        self.window._disposed = True
        self.window.idle()
        self.assertEqual((self.doc.calls, self.window.steps, self.window.waiting), ([], None, []))


class AfterwardsTests(ExportCase):
    def test_the_folder_is_opened_and_what_was_made_can_be(self) -> None:
        done = self.export("A-9", combine=True, open_folder=True)
        self.assertEqual(self.script.opened, [str(self.out / "Issue")])
        path = self.heard("export_file")[0]["path"]
        for each in [path, done["combined"]["path"], done["folder"]] + done["reports"]:
            self.assertEqual(self.window.open_path(each), {"why": ""})
        self.assertEqual(self.window.open_path(self.doc.PathName), {"why": "It is no longer there."})
        os.unlink(path)
        self.assertEqual(self.window.open_path(path), {"why": "It is no longer there."})

    def test_the_folder_and_the_raster_sheets_are_remembered(self) -> None:
        self.export("A-9", raster=[self.id("A-9"), "77"])
        data = self.open().init_data()
        self.assertEqual((data["folder"], data["raster"]), (str(self.out / "Issue"), [self.id("A-9")]))
        self.doc.PathName = str(self.out / "Other.rvt")
        self.assertEqual(self.open().init_data()["raster"], [])

    def test_the_report(self) -> None:
        self.doc.trouble = {("A-10", "pdf"): refuse("The, \"printer\"")}
        self.doc.sheets["A-9"].Name = "=Schedules, é"
        done = self.export("A-9", "A-10", combine=True, formats=["pdf", "dwg"], dwg_setup="Consultant")
        story, table = [Path(path).read_bytes() for path in done["reports"]]
        self.assertTrue(story.startswith(b"\xef\xbb\xbf") and table.startswith(b"\xef\xbb\xbf"), "or Excel takes it for another alphabet")
        rows = list(csv.DictReader(io.StringIO(table.decode("utf-8-sig"))))
        self.assertEqual([(row["Sheet"], row["Format"], row["Result"], row["Note"]) for row in rows], [
            ("A-9", "pdf", "exported", ""), ("A-9", "dwg", "exported", ""), ("A-10", "pdf", "failed", "The, \"printer\"."), ("A-10", "dwg", "exported", ""), ("", "pdf", "exported", "Without A-10.")])
        self.assertEqual((rows[0]["Name"], rows[-1]["Name"]), ("'=Schedules, é", "Combined PDF"))
        text = story.decode("utf-8-sig")
        for words in ("Project: Tower", "Revit: 2026", "PDF setup: Revit's own", "DWG setup: Consultant", "DWG: one for each sheet", "Failed\r\n  A-10 - Details.pdf (", "): The, \"printer\"."):
            self.assertIn(words, text)
        self.assertLess(text.index("Failed"), text.index("\r\nExported\r\n"))

    def test_the_report_says_which_are_only_in_the_combined_one(self) -> None:
        done = self.export("A-9", combine=True, only_combined=True)
        story, table = [Path(path).read_text(encoding="utf-8-sig") for path in done["reports"]]
        self.assertIn("Only in the combined PDF\n  A-9 - Schedules.pdf", story)
        self.assertEqual([(row["Result"], row["File"]) for row in csv.DictReader(io.StringIO(table))], [("only in the combined PDF", ""), ("exported", str(self.out / "Issue" / "Tower Combined.pdf"))])
        self.assertEqual(story.count("  A-9 - Schedules.pdf"), 1)

    def test_how_large_files_are(self) -> None:
        words = self.script.runs.size_words
        self.assertEqual([words(size) for size in (0, 1500, 1024 ** 2, 120.4 * 1024 ** 2, 2.25 * 1024 ** 3)], ["1 KB", "1 KB", "1 MB", "120 MB", "2.2 GB"])

    def test_a_report_never_takes_the_place_of_another(self) -> None:
        with mock.patch.object(self.script.writer, "time", types.SimpleNamespace(strftime=lambda form: "now")):
            names = [[Path(path).name for path in self.export("A-9")["reports"]] for _ in range(2)]
        self.assertEqual(names, [["Sheet Export Tower now.txt", "Sheet Export Tower now.csv"], ["Sheet Export Tower now 2.txt", "Sheet Export Tower now 2.csv"]])

    def test_a_report_that_cant_be_written(self) -> None:
        real = self.script.files.write_new

        def full(folder, name, ending, text):
            if ending == ".csv":
                raise OSError(28, "No space left")
            return real(folder, name, ending, text)
        with mock.patch.object(self.script.files, "write_new", full):
            done = self.export("A-9")
        self.assertEqual((done["ok"], [Path(path).suffix for path in done["reports"]]), (1, [".txt"]))
        self.assertRegex(done["sentence"], "The report could not be written: .*No space left")


class FreezeTests(ExportCase):
    def freeze(self, number: str, form: str, **choices) -> dict:
        """Revit freezes at a sheet, and its user ends it. Returns the note that is left."""
        class Ended(BaseException):
            pass

        def freeze(doc, options):
            raise Ended()
        window = self.open()
        window.records = self.script.records.Records((99, "1"), window.key)
        self.doc.trouble = {(number, form): freeze}
        window.plan(self.choices("A-10", number, formats=[form], **choices))
        window.execute(self.choices("A-10", number, formats=[form], **choices))
        window.idle(3)              # up to the moment before Revit gets the sheet
        # What stands in a "finally" isn't done either when the process ends.
        with mock.patch.object(self.script.records.Records, "end", lambda records: None), mock.patch.object(self.script.files, "put_away", lambda *_: ""), self.assertRaises(Ended):
            window.idle()
        self.doc.trouble = {}
        return self.script.records._read(str(Path(self.script.records.FOLDER, "note-99.json")))

    def ended(self, *numbers: str, at: str, **choices) -> None:
        """Revit's process ends while files take their places, when one of them is to go to a path that ends with ``at``. That one has gone."""
        class Ended(BaseException):
            pass
        window, files = self.open(), self.script.files
        window.records = self.script.records.Records((99, "1"), window.key)
        window.plan(self.choices(*numbers, **choices))
        self.assertTrue(window.execute(self.choices(*numbers, **choices))["started"])
        move = files.File.Move

        def until(path, place):
            move(path, place)
            if place.endswith(at):
                raise Ended()
        records = self.script.records.Records
        with mock.patch.object(files.File, "Move", staticmethod(until)), mock.patch.object(records, "end", lambda _: None), mock.patch.object(files, "put_away", lambda *_: ""), mock.patch.object(
                files, "delete_set", lambda path: ""), self.assertRaises(Ended):
            window.idle()

    def journal(self, *lines: str) -> None:
        folder = Path(self.script.records.JOURNALS.format("2026"))
        folder.mkdir(parents=True, exist_ok=True)
        Path(folder, "journal.0042.txt").write_text("\n".join(lines), encoding="utf-8")

    def test_a_note_is_written_before_revit_gets_a_file(self) -> None:
        seen = []

        def look(doc, options):
            seen.append(self.script.records._read(str(Path(self.script.records.FOLDER, "note-4242.json"))))
        self.doc.trouble = {("A-201", "pdf"): look}
        self.export("A-201", raster=[self.id("A-201")])
        note = seen[0]
        self.assertEqual({key: note[key] for key in ("number", "format", "how", "index", "of", "year", "title", "views", "looked", "process", "started")},
                         {"number": "A-201", "format": "pdf", "how": "raster", "index": 1, "of": 1, "year": "2026", "title": "Tower", "views": ["Lobby - East", "Lobby 3D"], "looked": True, "process": 4242, "started": "77"})
        self.assertEqual(list(Path(self.script.records.FOLDER).glob("note-*")), [])
        self.assertEqual(self.open().init_data()["unfinished"], [])

    def test_two_that_froze_in_the_same_minute_have_a_report_each(self) -> None:
        note = self.freeze("A-201", "pdf")
        reports = [self.script.records._report(note, {"sentence": sentence, "more": [], "journal": "", "lines": []}) for sentence in ("The first.", "The second.")]
        self.assertEqual([("The first." in Path(path).read_text(encoding="utf-8"), "The second." in Path(path).read_text(encoding="utf-8")) for path in reports], [(True, False), (False, True)])

    def test_the_next_time_it_is_told(self) -> None:
        self.freeze("A-201", "pdf")
        self.journal("' 0:< Delta VM", "Export Range = [{}]".format(self.id("A-201")), "' RAM Statistics", "'facetFace is triangulating a thin face", "last")
        data = self.open().init_data()
        told = data["unfinished"][0]
        self.assertRegex(told["sentence"], r"^Revit froze or closed while it exported A-201 as PDF \(vector\), on 20[0-9-]+ [0-9:]+\.$")
        self.assertEqual(told["more"], ["Revit's journal stops while it worked out the geometry of the sheet, which it doesn't do for a raster PDF.", "The sheet is set to raster now.", "CAD that may be on it: Base Building.dwg."])
        self.assertEqual(data["raster"], [self.id("A-201")])
        self.assertEqual(told["lines"], ["Export Range = [{}]".format(self.id("A-201")), "facetFace is triangulating a thin face", "last"])
        report = Path(told["report"]).read_text(encoding="utf-8")
        for words in ("Sheet: A-201 - Lobby Elevations", "It was file 2 of 2.", "  Lobby 3D", "  Base Building.dwg in Lobby - East, linked", "  last"):
            self.assertIn(words, report)
        self.assertEqual(Path(told["report"]).parent, self.out / "Issue" / "_Export Reports")
        window = self.open()
        self.assertEqual(window.init_data()["unfinished"], [], "once")
        made = window.plan(self.choices("A-201"))
        self.assertRegex(made["rows"][0]["cautions"][0]["text"], r"^Froze Revit before, as PDF \(vector\) on .*\. Choose raster for it, which leaves that step out\.$")
        self.assertTrue(made["rows"][0]["cautions"][0]["warns"])
        made = window.plan(self.choices("A-201", raster_all=True))
        self.assertRegex(made["rows"][0]["cautions"][0]["text"], r"Raster leaves out the step that froze\.$")
        self.assertFalse(made["rows"][0]["cautions"][0]["warns"])
        self.assertEqual(window.plan(self.choices("A-201", formats=["dwg"]))["rows"][0]["cautions"], [])

    def test_files_are_as_they_were_and_working_folders_go(self) -> None:
        (self.out / "Issue").mkdir()
        target = self.out / "Issue" / "A-201 - Lobby Elevations.dwg"
        for form, content in (("dwg", "from before"), ("pdf", "%PDF from before")):
            target = target.with_suffix("." + form)
            target.write_text(content)
            note = self.freeze("A-201", form, combine=True)
            self.assertEqual([Path(each).name for each in note["working"]], self.working())
            told = self.open().init_data()["unfinished"]
            self.assertEqual((len(told), told[0]["raster"], target.read_text(), self.working()), (1, form == "pdf", content, []))

    def test_a_pdf_that_was_on_its_way_is_told_and_not_moved(self) -> None:
        issue = self.out / "Issue"
        issue.mkdir()
        (issue / "A-9 - Schedules.pdf").write_text("issued")
        self.ended("A-9", at=time.strftime("%Y-%m-%d %H%M") + "\\A-9 - Schedules.pdf")
        told, folder = self.open().init_data()["unfinished"], self.replaced_folders()[0]
        self.assertEqual(told[0]["more"][:4], ["It ended while files were taking their places.", "Missing: A-9 - Schedules.pdf.",
                                               "In {}, from before: A-9 - Schedules.pdf. Put them back by hand if you need them.".format(folder), "Files from before that it had replaced are in {}.".format(folder)])
        self.assertIn(told[0]["more"][2], Path(told[0]["report"]).read_text(encoding="utf-8"))
        self.assertEqual((self.files(), self.replaced(), self.working()), ([], {"A-9 - Schedules.pdf": "issued"}, []), "nothing is moved by itself")
        (folder / "A-9 - Schedules.pdf").rename(issue / "A-9 - Schedules.pdf")
        self.assertEqual(self.open().init_data()["unfinished"], [], "once")

    def test_files_that_belong_together_and_are_half_done(self) -> None:
        issue, name = self.out / "Issue", "A-201 - Lobby Elevations"
        issue.mkdir()
        for each in (name + ".dwg", name + "-Lobby 3D.dwg"):
            (issue / each).write_bytes(small_dwg("issued"))
        self.ended("A-201", at="Issue\\" + name + "-Lobby 3D.dwg", formats=["dwg"], one_dwg=False)
        more = self.open().init_data()["unfinished"][0]["more"]
        self.assertEqual(more[:5], ["It ended while files were taking their places.", "New already: {0}-Lobby - East.dwg, {0}-Lobby 3D.dwg.".format(name), "As before: {}.dwg.".format(name), "Missing: {}.pcp.".format(name),
                                    "In {}, from before: {}-Lobby 3D.dwg. Put them back by hand if you need them.".format(self.replaced_folders()[0], name)])

    def test_a_new_file_with_the_dwg_from_before(self) -> None:
        issue = self.out / "Issue"
        issue.mkdir()
        for each in ("A-9 - Schedules.dwg", "A-9 - Schedules.pcp"):
            (issue / each).write_text("issued")
        self.ended("A-9", at="Issue\\A-9 - Schedules.pcp", formats=["dwg"])
        self.assertEqual(self.open().init_data()["unfinished"][0]["more"][:3], ["It ended while files were taking their places.", "New already: A-9 - Schedules.pcp.", "As before: A-9 - Schedules.dwg."])

    def test_new_files_without_the_dwg_that_they_are_for(self) -> None:
        self.ended("A-201", at="Issue\\A-201 - Lobby Elevations-Lobby 3D.dwg", formats=["dwg"], one_dwg=False)
        self.assertEqual(self.open().init_data()["unfinished"][0]["more"][2], "Missing: A-201 - Lobby Elevations.pcp, A-201 - Lobby Elevations.dwg.")

    def test_files_that_are_neither_the_old_nor_the_new_ones(self) -> None:
        issue, stamp = self.out / "Issue", time.strftime("%Y-%m-%d %H%M")
        issue.mkdir()
        (issue / "A-9 - Schedules.pdf").write_text("issued")
        self.ended("A-9", at=stamp + "\\A-9 - Schedules.pdf")
        kept, folder = self.replaced_folders()[0] / "A-9 - Schedules.pdf", self.replaced_folders()[0]
        kept.write_text("somebody's")
        more = self.open().init_data()["unfinished"][0]["more"]
        self.assertEqual(more[1:3], ["Missing: A-9 - Schedules.pdf.", "In {}, changed by somebody since: A-9 - Schedules.pdf.".format(folder)], "nobody is told to put that one back")
        found, _ = self.script.records.whereabouts([[str(issue / "A.dwg"), str(kept), [1, 2], [3, 4]], [str(issue / "B.dwg"), "", [1, 2], None], [str(kept), "", [1, 2], None]])
        self.assertEqual(found, ["It ended while files were taking their places.", "Missing: A.dwg, B.dwg.", "Changed by somebody since: A-9 - Schedules.pdf.", "In {}, changed by somebody since: A-9 - Schedules.pdf.".format(folder)])

    def test_what_is_said_of_two_that_belong_together(self) -> None:
        files, whereabouts = self.script.files, self.script.records.whereabouts
        paths = {name: str(self.out / name) for name in ("a.dwg", "b.dwg", "kept a.dwg", "kept b.dwg")}
        for path in paths.values():
            Path(path).write_text(Path(path).name)
        version = {name: files.version_of(path) for name, path in paths.items()}
        a, b = [paths["a.dwg"], paths["kept a.dwg"], [1, 1], version["a.dwg"]], [paths["b.dwg"], paths["kept b.dwg"], [1, 1], version["kept b.dwg"]]
        os.unlink(b[0])
        self.assertEqual(whereabouts([a, b])[0], ["It ended while files were taking their places.", "As before: a.dwg.", "Missing: b.dwg.", "In {}, from before: kept b.dwg. Put them back by hand if you need them.".format(self.out)],
                         "a copy of one that is back needs no word")
        Path(b[0]).write_text("somebody's")
        self.assertEqual(whereabouts([[paths["a.dwg"], "", version["a.dwg"], None], [b[0], "", [1, 1], None]])[0], ["It ended while files were taking their places.", "New already: a.dwg.", "Changed by somebody since: b.dwg."])

    def test_a_folder_that_somebody_has_emptied_since(self) -> None:
        issue = self.out / "Issue"
        issue.mkdir()
        (issue / "A-9 - Schedules.pdf").write_text("issued")
        self.ended("A-9", at="Issue\\A-9 - Schedules.pdf")
        (self.replaced_folders()[0] / "A-9 - Schedules.pdf").unlink()
        self.assertEqual(self.open().init_data()["unfinished"][0]["more"], ["The sheet is set to raster now."])

    def test_the_name_that_an_old_file_really_has(self) -> None:
        issue = self.out / "Issue"
        issue.mkdir()
        (issue / "A-9 - Schedules.pdf").write_text("issued")
        free = self.script.files.free
        with mock.patch.object(self.script.files, "free", lambda path: free(path).replace("A-9 - Schedules.pdf", "A-9 - Schedules 2.pdf")):
            self.ended("A-9", at="A-9 - Schedules 2.pdf")
        self.assertIn("In {}, from before: A-9 - Schedules 2.pdf. Put them back by hand if you need them.".format(self.replaced_folders()[0]), self.open().init_data()["unfinished"][0]["more"])

    def test_files_that_have_all_arrived_are_no_news(self) -> None:
        issue = self.out / "Issue"
        issue.mkdir()
        (issue / "A-9 - Schedules.pdf").write_text("issued")
        self.ended("A-9", at="Issue\\A-9 - Schedules.pdf")
        self.assertEqual(self.open().init_data()["unfinished"][0]["more"], ["Files from before that it had replaced are in {}.".format(self.replaced_folders()[0]), "The sheet is set to raster now."])

    def test_the_combined_one_on_its_way(self) -> None:
        issue = self.out / "Issue"
        issue.mkdir()
        (issue / "Tower Combined.pdf").write_text("issued")
        self.ended("A-9", at="\\Tower Combined.pdf", combine=True, only_combined=True)
        self.assertEqual(([name for name in self.files() if ".fw-" not in name], self.replaced()), ([], {"Tower Combined.pdf": "issued"}))
        told = self.open().init_data()["unfinished"]
        self.assertRegex(told[0]["sentence"], "^Revit froze or closed while the combined PDF was finished, on 20[0-9-]+ [0-9:]+\\.$")
        self.assertEqual((told[0]["sheet"], told[0]["raster"], told[0]["more"][1]), ("", False, "Missing: Tower Combined.pdf."))
        singles = next(Path(self.script.records.FOLDER).glob("singles-*"))
        self.assertEqual(told[0]["more"][-1], "The single PDFs that were done are in {}. Delete that folder when you don't need it.".format(singles))
        self.assertTrue((singles / "A-9 - Schedules.pdf").exists())
        self.assertNotIn("Views on the sheet", Path(told[0]["report"]).read_text(encoding="utf-8"))
        self.assertEqual((self.working(), self.script.records.Records((1, "1"), self.window.key).froze()), ([], {}), "it was at no sheet")

    def test_between_two_files(self) -> None:
        issue = self.out / "Issue"
        issue.mkdir()
        (issue / "A-9 - Schedules.pdf").write_text("issued")
        window = self.open()
        window.records = self.script.records.Records((99, "1"), window.key)
        window.plan(self.choices("A-9", "A-10"))
        window.execute(self.choices("A-9", "A-10"))
        window.idle(2)
        told = self.open().init_data()["unfinished"]
        self.assertRegex(told[0]["sentence"], "^Revit closed between two files of an export, on ")
        self.assertEqual(told[0]["more"], ["Files from before that it had replaced are in {}.".format(self.replaced_folders()[0])])

    def test_a_run_that_has_ended_leaves_nothing_to_tell(self) -> None:
        issue = self.out / "Issue"
        issue.mkdir()
        (issue / "A-9 - Schedules.pdf").write_text("issued")
        window = self.open()
        window.records = self.script.records.Records((99, "1"), window.key)
        choices = self.choices("A-9", "A-10", combine=True)
        window.plan(choices)
        window.execute(choices)
        window.idle()
        self.assertEqual((len(self.replaced()), self.open().init_data()["unfinished"]), (1, []))

    def test_it_ends_while_the_single_ones_are_copied(self) -> None:
        class Ended(BaseException):
            pass

        def end(*_):
            raise Ended()
        for place, more in (("copy_single", 1), ("report", 0)):         # before the single ones have got anywhere, and after they were dropped
            window = self.open()
            window.records = self.script.records.Records((99, "1"), window.key)
            (self.out / "Issue").mkdir(exist_ok=True)
            (self.out / "Issue" / "Tower Combined.pdf").write_text("issued")
            self.doc.trouble = {("A-10", "pdf"): refuse("no")} if more else {}
            choices = self.choices("A-9", "A-10", combine=True, only_combined=True)
            window.plan(choices)
            window.execute(choices)
            setattr(window.outside, place, end)
            with self.assertRaises(Ended):
                window.idle()
            told = self.open().init_data()["unfinished"][0]
            self.assertRegex(told["sentence"], "^Revit closed between two files of an export, on ")
            self.assertEqual(len([each for each in told["more"] if each.startswith("The single PDFs that were done are in ")]), more)

    def test_what_couldnt_go_back_is_still_known_after_a_freeze(self) -> None:
        issue, move = self.out / "Issue", self.script.files.File.Move
        issue.mkdir()
        (issue / "A-10 - Details.pdf").write_text("issued")

        def lost(path, place):
            if place.endswith("Issue\\A-10 - Details.pdf"):
                raise OSError(5, "The network path was not found")
            move(path, place)
        with mock.patch.object(self.script.files.File, "Move", staticmethod(lost)):
            self.freeze("A-201", "pdf")
        more = self.open().init_data()["unfinished"][0]["more"]
        self.assertIn("Missing: A-10 - Details.pdf.", more)
        self.assertIn("In {}, from before: A-10 - Details.pdf. Put them back by hand if you need them.".format(self.replaced_folders()[0]), more)

    def test_a_note_that_was_cut_off(self) -> None:
        """There is always a whole one: the new one takes the place of the one before in one step."""
        class Ended(BaseException):
            pass
        records = self.script.records.Records((99, "1"), self.window.key)
        records.begin(sheet="1", number="A-1", format="pdf")
        real, path = io.open, Path(self.script.records.FOLDER, "note-99.json")

        def cut(name, mode="r", **more):
            stream = real(name, mode, **more)
            if "w" in mode:
                stream.write(b'{"begun": 17')
                stream.close()
                raise Ended()
            return stream
        with mock.patch.object(self.script.files, "io", types.SimpleNamespace(open=cut)), self.assertRaises(Ended):
            records.begin(sheet="2", number="A-2", format="pdf")
        self.assertEqual(self.script.records._read(str(path))["number"], "A-1")
        records.begin(sheet="2", number="A-2", format="pdf")
        self.assertEqual(self.script.records._read(str(path))["number"], "A-2")

    def test_what_isnt_from_the_export_stays(self) -> None:
        note = self.freeze("A-201", "dwg")
        folder = Path(note["working"][0])
        for name in ("theirs.dwg", "A-201 - Lobby Elevations.dwg", "a-201 - lobby elevations-Lobby 3D.dwg", "A-201 - Lobby Elevations 2.dwg"):
            (folder / name).write_text("half")
        more = self.open().init_data()["unfinished"][0]["more"]
        self.assertEqual(sorted(path.name for path in folder.iterdir()), ["A-201 - Lobby Elevations 2.dwg", "theirs.dwg"], "only what Revit was asked to write goes")
        self.assertEqual(more[0], "{} is still there: it has something in it that isn't from Sheet Export: A-201 - Lobby Elevations 2.dwg, theirs.dwg.".format(folder))
        self.assertEqual(self.open().init_data()["unfinished"], [], "it is said once")
        for path in list(folder.iterdir()):
            path.unlink()
        self.assertEqual((self.open().init_data()["unfinished"], self.working()), ([], []))

    def test_a_folder_that_cant_be_reached_now_is_looked_at_again(self) -> None:
        issue = self.out / "Issue"
        issue.mkdir()
        (issue / "A-9 - Schedules.pdf").write_text("issued")
        self.ended("A-9", at=time.strftime("%Y-%m-%d %H%M") + "\\A-9 - Schedules.pdf")
        with mock.patch.object(self.script.files.File, "GetAttributes", staticmethod(mock.Mock(side_effect=OSError(53, "The network path was not found")))):
            more = self.open().init_data()["unfinished"][0]["more"]
            self.assertEqual(more[0], "Nobody can tell now what became of A-9 - Schedules.pdf, because the folder can't be reached. If one from before is missing, look in {}.".format(self.replaced_folders()[0]))
            self.assertEqual(self.open().init_data()["unfinished"], [], "it is only said once")
        self.assertEqual(len(self.working()), 1)
        self.assertEqual(self.open().init_data()["unfinished"][0]["more"][1], "Missing: A-9 - Schedules.pdf.", "and what is so is said when it is known")
        self.assertEqual((self.open().init_data()["unfinished"], self.working()), ([], []))

    def test_what_was_put_right_by_hand_is_no_news(self) -> None:
        issue, attributes = self.out / "Issue", self.script.files.File.GetAttributes
        issue.mkdir()
        (issue / "A-9 - Schedules.pdf").write_text("issued")
        self.ended("A-9", at=time.strftime("%Y-%m-%d %H%M") + "\\A-9 - Schedules.pdf")

        def refused(path):
            if path.endswith("Schedules.pdf"):
                raise PermissionError(5, "Access is denied")
            return attributes(path)
        with mock.patch.object(self.script.files.File, "GetAttributes", staticmethod(refused)):
            self.assertEqual((len(self.open().init_data()["unfinished"]), self.working()), (1, []))
        self.assertTrue(self.script.records._read(str(Path(self.script.records.FOLDER, "note-99.json"))), "it isn't certain yet")
        (self.replaced_folders()[0] / "A-9 - Schedules.pdf").rename(issue / "A-9 - Schedules.pdf")
        self.assertEqual(self.open().init_data()["unfinished"], [])

    def test_it_is_told_also_when_nothing_can_be_written_about_it(self) -> None:
        self.freeze("A-201", "pdf")
        with mock.patch.object(self.script.records, "_write", mock.Mock(side_effect=OSError(28, "No space left"))), mock.patch.object(
                self.script.files, "write_new", mock.Mock(side_effect=OSError(28, "No space left"))), mock.patch.object(self.script.records, "_add_line", mock.Mock(side_effect=OSError(28, "No space left"))), mock.patch.object(self.script.records, "journal_end", mock.Mock(side_effect=OSError(5, "no"))):
            told = self.open().init_data()["unfinished"]
        self.assertEqual((told[0]["number"], told[0]["report"], told[0]["lines"]), ("A-201", "", []))

    def test_a_revit_that_still_runs_isnt_frozen(self) -> None:
        self.freeze("A-201", "pdf")
        running = self.script.stubs["System.Diagnostics"].Process.running
        running[99] = types.SimpleNamespace(HasExited=False, StartTime=types.SimpleNamespace(Ticks=1))
        self.assertEqual(self.open().init_data()["unfinished"], [])
        for unclear in (types.SimpleNamespace(HasExited=False), Refusal("Access is denied.")):
            running[99] = unclear
            self.assertEqual(self.open().init_data()["unfinished"], [], "nobody can tell, so it may")
        running[99] = types.SimpleNamespace(HasExited=False, StartTime=types.SimpleNamespace(Ticks=2))
        self.assertEqual(len(self.open().init_data()["unfinished"]), 1, "another program has its number now")

    def test_a_note_of_an_earlier_revit_with_the_same_number(self) -> None:
        self.freeze("A-201", "pdf")
        os.replace(Path(self.script.records.FOLDER, "note-99.json"), Path(self.script.records.FOLDER, "note-4242.json"))
        self.assertEqual(len(self.open().init_data()["unfinished"]), 1)

    def test_notes_of_other_projects_wait(self) -> None:
        self.freeze("A-201", "pdf")
        own, self.doc.PathName = self.doc.PathName, "D:\\Other.rvt"
        self.assertEqual(self.open().init_data()["unfinished"], [])
        self.doc.PathName = own
        self.assertEqual(len(self.open().init_data()["unfinished"]), 1)

    def test_an_old_or_damaged_note_says_nothing(self) -> None:
        note, path = self.freeze("A-201", "pdf"), Path(self.script.records.FOLDER, "note-99.json")
        path.write_text(json.dumps(dict(note, begun=note["begun"] - 31 * 24 * 3600)), encoding="utf-8")
        self.assertEqual(self.open().init_data()["unfinished"], [])
        self.assertFalse(path.exists())
        path.write_text("{", encoding="utf-8")
        Path(self.script.records.FOLDER, "froze.jsonl").write_text("{\n5\n{}\n", encoding="utf-8")
        self.assertEqual(self.open().init_data()["unfinished"], [])

    def test_the_wrong_journal_is_none(self) -> None:
        self.freeze("A-201", "pdf")
        self.journal("Export Range = [1]", "facet")
        told = self.open().init_data()["unfinished"][0]
        self.assertEqual((told["journal"], told["more"][0]), ("", "The sheet is set to raster now."))

    def test_a_journal_from_before_is_none(self) -> None:
        note = self.freeze("A-201", "pdf")
        self.journal("Export Range = [{}]".format(self.id("A-201")), "facet")
        path = Path(self.script.records.JOURNALS.format("2026"), "journal.0042.txt")
        os.utime(path, (note["begun"] - 3600, note["begun"] - 3600))
        self.assertEqual(self.open().init_data()["unfinished"][0]["journal"], "")

    def test_a_raster_pdf_that_froze_isnt_set_to_raster_again(self) -> None:
        self.freeze("A-201", "pdf", raster_all=True)
        data = self.open().init_data()
        self.assertEqual((data["unfinished"][0]["how"], data["unfinished"][0]["raster"], data["raster"]), ("raster", False, []))

    def test_the_last_time_counts(self) -> None:
        path = Path(self.script.records.FOLDER, "froze.jsonl")
        path.parent.mkdir(parents=True)
        path.write_text("".join(json.dumps({"project": self.window.key, "sheet": self.id("A-9"), "format": "pdf", "how": "raster", "when": "day {}".format(day)}) + "\n" for day in range(5)), encoding="utf-8")
        window = self.open()
        window.init_data()
        self.assertEqual([each["when"] for each in window.froze[self.id("A-9")]], ["day 4", "day 3", "day 2"])
        self.assertEqual(window.plan(self.choices("A-9"))["rows"][0]["cautions"], [{"text": "Froze Revit before, as PDF (raster) on day 4.", "warns": True}])

    def test_a_report_goes_somewhere_else_when_its_folder_is_gone(self) -> None:
        note, path = self.freeze("A-201", "pdf"), Path(self.script.records.FOLDER, "note-99.json")
        path.write_text(json.dumps(dict(note, reports="D:\\gone\\for good")), encoding="utf-8")
        told = self.open().init_data()["unfinished"][0]
        self.assertEqual(Path(told["report"]).parent, Path(self.script.records.FOLDER, "reports"))

    def test_without_a_process_number_nothing_is_written_down(self) -> None:
        with mock.patch.object(self.script.writer.Process, "GetCurrentProcess", mock.Mock(side_effect=Refusal("no")), create=True):
            self.window = self.open()
        self.window.init_data()
        self.assertEqual(self.export("A-9")["status"], "done")
        self.assertFalse(Path(self.script.records.FOLDER).exists())


if __name__ == "__main__":
    unittest.main()
