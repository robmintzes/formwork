# SPDX-License-Identifier: MIT
"""Sheet Export: whole runs of the generated Python, on a stand-in for Revit that writes small real PDFs."""

from __future__ import annotations

import csv
import io
import json
import os
from pathlib import Path
import types
import unittest
from unittest import mock

from tests.support import revit_export, sheet_export
from tests.support.revit_export import DWGExportOptions, PDFExportOptions, Refusal
from tests.test_sheet_export_combine import Reader
from tests.test_tool_ports import profile


def refuse(words):
    def trouble(doc, options):
        raise Refusal(words)
    return trouble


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

    def export(self, *numbers: str, **more) -> dict:
        """A whole run. Returns its result."""
        self.window.heard = []
        self.assertTrue(self.window.execute(self.choices(*numbers, **more))["started"])
        self.window.idle()
        return self.heard("export_finished")[0]

    def files(self, folder: str = "Issue") -> list[str]:
        return sorted(str(path.relative_to(self.out / folder)) for path in (self.out / folder).rglob("*") if path.is_file() and not path.name.startswith("Sheet Export "))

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

    def cautions(self, number: str, **choices) -> list[str]:
        self.window.plan(self.choices(*self.doc.sheets, **choices))
        self.look()
        made = self.window.plan(self.choices(*self.doc.sheets, **choices))
        self.assertEqual(made["unlooked"], 0)
        return [each["text"] for each in next(row for row in made["rows"] if row["number"] == number)["cautions"]]

    def test_what_is_on_a_sheet_is_looked_at_apart(self) -> None:
        self.assertEqual(self.window.plan(self.choices("A-101", "A-201"))["unlooked"], 2)
        with mock.patch.object(self.script, "WHILE", -1):
            self.assertEqual([self.window.look()["left"] for _ in range(3)], [1, 0, 0])
        for number, words in (("A-000", ["CAD in 1 view: Logo.dwg."]), ("A-001", []), ("A-101", ["CAD in 1 view: Base Building.dwg (linked)."]),
                              ("A-201", ["CAD in 2 views: Base Building.dwg (linked).", "A point cloud in 1 view."])):
            self.assertEqual(self.cautions(number), words)
        self.assertEqual(self.cautions("A-201", raster_all=True), [])
        self.assertEqual(self.cautions("A-201", formats=["dwg"]), [])

    def test_what_a_view_hides_isnt_on_the_sheet(self) -> None:
        east, scan = self.doc.views["east"], self.doc.views["scan"]
        self.doc.base.hidden_in = {east.Id.Value}
        self.assertEqual(self.cautions("A-201")[0], "CAD in 1 view: Base Building.dwg (linked).")
        self.doc.change()
        scan.AreImportCategoriesHidden = scan.ArePointCloudsHidden = True
        self.assertEqual(self.cautions("A-201"), [])
        self.doc.change()
        scan.AreImportCategoriesHidden = scan.ArePointCloudsHidden = False
        scan.hides = {self.doc.base.Category.Id.Value}
        self.assertEqual(self.cautions("A-201"), ["A point cloud in 1 view."])

    def test_many_cad_files_are_counted(self) -> None:
        for name in ("b.dwg", "a.dwg", "c.dwg"):
            revit_export.ImportInstance(self.doc, name, view=self.doc.sheets["A-001"])
        self.assertEqual(self.cautions("A-001"), ["CAD in 1 view: a.dwg, b.dwg and 1 more."])

    def test_a_sheet_that_revit_cant_tell_about(self) -> None:
        self.doc.sheets["A-101"].GetAllPlacedViews = refuse("no")
        self.assertEqual(self.cautions("A-101"), [])


class RunTests(ExportCase):
    def test_pdfs(self) -> None:
        done = self.export("A-101", "ID-1", pdf_setup="Full Size")
        self.assertEqual((done["status"], done["title"], done["sentence"], done["folder"]), ("done", "Exported", "2 files exported.", str(self.out / "Issue")))
        self.assertEqual(self.files(), ["A-101 - Finish Plan - Level 1.pdf", "ID-1 - 1ST-GROUND- Furniture.pdf"])
        self.assertEqual(self.pages("A-101 - Finish Plan - Level 1.pdf"), ["A-101"])
        for _, _, options, folder in self.doc.calls:
            self.assertEqual((options.Combine, options.FileName, options.StopOnError, options.AlwaysUseRaster, options.background, options.disposed), (True, "sheet", True, False, False, True))
            self.assertRegex(folder, r"\\\.fw-[0-9a-f]{6}$")
        self.assertEqual([path.name for path in (self.out / "Issue").iterdir() if path.is_dir()], [], "no working folder stays")

    def test_dwgs(self) -> None:
        done = self.export("A-101", "A-201", formats=["dwg"], dwg_setup="Office Standard")
        self.assertEqual((done["status"], done["others"]), ("done", 2))
        self.assertEqual((self.out / "Issue" / "A-101 - Finish Plan - Level 1.dwg").read_text(), "A-101 Office")
        self.assertTrue(all(options.MergedViews and options.disposed for _, _, options, _ in self.doc.calls))
        done = self.export("A-201", formats=["dwg"], one_dwg=False)
        self.assertEqual(done["others"], 3)
        self.assertEqual(self.heard("export_file")[0]["note"], "2 DWGs of views and links beside it.")

    def test_both_in_folders_of_their_own(self) -> None:
        self.export("A-9", formats=["pdf", "dwg"])
        self.assertEqual(self.files(), ["DWG\\A-9 - Schedules.dwg", "DWG\\A-9 - Schedules.pcp", "PDF\\A-9 - Schedules.pdf"])
        self.assertEqual([path.name.split(" ")[0] for path in (self.out / "Issue" / "_Export Reports").iterdir()], ["Sheet", "Sheet"])
        self.export("A-9", formats=["pdf", "dwg"], folder=str(self.out / "Flat"), by_format=False)
        self.assertEqual(self.files("Flat"), ["A-9 - Schedules.dwg", "A-9 - Schedules.pcp", "A-9 - Schedules.pdf"])

    def test_the_page_hears_of_each_file_before_revit_gets_it(self) -> None:
        self.window.execute(self.choices("A-201", "A-9"))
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

    def test_a_sheet_that_only_works_as_raster(self) -> None:
        self.doc.trouble = {("A-9", "pdf"): lambda doc, options: options.AlwaysUseRaster or refuse("InternalException.")(doc, options)}
        self.assertEqual(self.export("A-9")["status"], "done")
        file = self.heard("export_file")[0]
        self.assertEqual((file["how"], file["note"]), ("raster", "Raster, because it failed as vector: InternalException."))
        self.doc.trouble = {("A-9", "pdf"): lambda doc, options: options.AlwaysUseRaster}
        self.export("A-9")
        self.assertEqual(self.heard("export_file")[0]["note"], "Raster, because it failed as vector: Revit could not export the sheet, and gives no reason.")

    def test_revits_own_rule_for_names_isnt_in_the_way(self) -> None:
        self.doc.trouble = {("A-9", "pdf"): lambda doc, options: not options.Combine or refuse("The following characters are not allowed in file name: / Parameter name: Options.GetNamingRule()")(doc, options)}
        self.assertEqual(self.export("A-9")["status"], "done")
        self.assertEqual((self.heard("export_file")[0]["how"], self.heard("export_file")[0]["note"]), ("vector", ""))
        self.assertEqual([options.AlwaysUseRaster for _, _, options, _ in self.doc.calls], [False, False])
        with mock.patch.object(PDFExportOptions, "takes_rules", False):
            self.export("A-9")
        self.assertEqual(self.heard("export_file")[0]["note"], "Revit takes no name for this file.")

    def test_one_that_fails_costs_the_others_nothing(self) -> None:
        self.doc.trouble = {("A-10", "pdf"): refuse("The printer is on fire")}
        done = self.export("A-9", "A-10", "A-101")
        self.assertEqual((done["status"], done["title"], done["sentence"]), ("partly", "Exported, but not all of it", "2 files exported, 1 failed."))
        self.assertEqual([(each["status"], each["note"]) for each in self.heard("export_file")], [("ok", ""), ("failed", "The printer is on fire."), ("ok", "")])
        self.assertEqual(self.files(), ["A-101 - Finish Plan - Level 1.pdf", "A-9 - Schedules.pdf"])

    def test_a_format_that_always_fails_is_given_up(self) -> None:
        self.doc.trouble = {(number, "dwg"): refuse("Can't write 'D:\\x\\{}.dwg' at 0x{}".format(number, at)) for at, number in enumerate(self.doc.sheets)}
        done = self.export("A-000", "A-001", "A-9", "A-10", "A-101", formats=["pdf", "dwg"])
        self.assertEqual((done["ok"], done["failed"], done["skipped"], done["status"]), (5, 3, 2, "partly"))
        self.assertEqual([each["text"] for each in self.heard("export_note")], ["Three DWG files in a row failed in the same way, so the rest of them is left out."])
        self.assertEqual(self.heard("export_file")[-1]["note"], "Left out, because three DWG files in a row failed in the same way.")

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
        real = self.doc.Export
        for write, why in ((lambda folder: None, "Revit said that it had exported the sheet, but there is no complete PDF."), (lambda folder: Path(folder, "sheet.pdf").write_bytes(b"%PDF-"), "no complete PDF"),
                           (lambda folder: Path(folder, "sheet.pdf").write_bytes(b"nothing like it"), "no complete PDF")):
            self.doc.Export = lambda folder, *rest: write(folder) or True
            self.export("A-9")
            self.assertIn(why, self.heard("export_file")[0]["note"])
            self.assertEqual(self.files(), [])
        self.doc.Export = lambda *rest: True
        self.export("A-9", formats=["dwg"])
        self.assertEqual(self.heard("export_file")[0]["note"], "Revit said that it had exported the sheet, but there is no A-9 - Schedules.dwg.")
        self.doc.Export = real

    def test_a_dwg_with_another_name_gets_its_own(self) -> None:
        def named(*names):
            def export(folder, *rest):
                for name in names:
                    Path(folder, name).write_text("new")
                return True
            return export
        self.doc.Export = named("Sheet - A-9.dwg", "logo.png")
        self.assertEqual((self.export("A-9", formats=["dwg"])["others"], self.files()), (1, ["A-9 - Schedules.dwg", "logo.png"]))
        self.doc.Export = named("one.dwg", "two.dwg")
        self.export("A-10", formats=["dwg"])
        self.assertEqual(self.heard("export_file")[0]["status"], "failed", "nobody can tell which one it is")

    def test_a_sheet_that_goes_meanwhile(self) -> None:
        self.window.execute(self.choices("A-9", "A-10"))
        self.window.idle(1)
        self.doc.sheets["A-9"].IsValidObject = False
        self.window.idle()
        self.assertEqual([each["note"] for each in self.heard("export_file")], ["The sheet is no longer in the project.", ""])

    def test_a_project_that_closes_meanwhile(self) -> None:
        self.window.execute(self.choices("A-9"))
        self.window.idle(1)
        self.doc.IsValidObject = False
        self.window.idle()
        self.assertEqual(self.heard("export_file")[0]["note"], "The project is closed.")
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
        answer = self.window.execute(self.choices("A-9"))
        self.assertEqual(answer["started"], 0)
        self.assertRegex(answer["why"], r"Issue can't be written to: ")
        self.assertEqual((self.window.waiting, self.doc.calls), ([], []))

    def test_one_run_at_a_time(self) -> None:
        self.window.execute(self.choices("A-9"))
        for call in (lambda: self.window.execute(self.choices("A-9")), lambda: self.window.plan(self.choices("A-9")), self.window.look, self.window.browse, self.window.active_sheet):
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
        self.window.execute(self.choices("A-9", "A-10"))
        with mock.patch.object(self.window.outside, "views", mock.Mock(side_effect=ZeroDivisionError("oh"))):
            self.window.idle()
        done = self.heard("export_finished")[0]
        self.assertEqual(done["status"], "stopped")
        self.assertIn("The export stopped, because of an error in this tool: oh.", [each["text"] for each in self.heard("export_note")])
        self.assertEqual(self.export("A-9")["status"], "done")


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
        self.export("A-9", formats=["pdf", "dwg"], by_format=False)
        self.assertEqual((self.pages("A-9 - Schedules.pdf"), self.dwg.read_text()), (["A-9"], "A-9 AIA"))
        self.assertEqual(self.files(), ["A-9 - Schedules.dwg", "A-9 - Schedules.pcp", "A-9 - Schedules.pdf"])

    def test_an_export_that_fails_leaves_the_old_ones(self) -> None:
        def half(doc, options):
            if isinstance(options, DWGExportOptions):
                self.assertFalse(self.dwg.exists(), "Revit writes a DWG in its place")
                self.dwg.write_text("half")
            raise Refusal("no")
        self.doc.trouble = {("A-9", "pdf"): half, ("A-9", "dwg"): half}
        self.export("A-9", formats=["pdf", "dwg"], by_format=False)
        self.assertEqual((self.pdf.read_bytes(), self.dwg.read_text(), self.files()), (b"%PDF-1.4 from before", "from before", [self.dwg.name, self.pdf.name]))

    def test_half_a_dwg_doesnt_stay(self) -> None:
        def half(doc, options):
            (self.folder / "A-10 - Details.dwg").write_text("half")
            raise Refusal("no")
        self.doc.trouble = {("A-10", "dwg"): half}
        self.export("A-10", formats=["dwg"])
        self.assertEqual(self.files(), [self.dwg.name, self.pdf.name])

    def test_a_file_that_is_open_elsewhere_stays(self) -> None:
        self.held.add(str(self.pdf))
        rename = os.rename

        def locked(old, new):
            if str(old) == str(self.dwg):
                raise OSError(13, "The process cannot access the file because it is being used by another process")
            rename(old, new)
        with mock.patch.object(self.script.files.os, "rename", locked):
            done = self.export("A-9", "A-10", formats=["pdf", "dwg"], by_format=False)
        self.assertEqual((done["ok"], done["failed"]), (2, 2))
        for each in self.heard("export_file")[:2]:
            self.assertRegex(each["note"], r"^A-9 - Schedules\.(pdf|dwg) can't be replaced\. Close it where it is open, then try again\. \(")
        self.assertEqual((self.pdf.read_bytes(), self.dwg.read_text()), (b"%PDF-1.4 from before", "from before"))
        self.assertEqual([number for number, *_ in self.doc.calls].count("A-9"), 1, "no raster for a file that is only locked, and no DWG at all")

    def test_windows_can_lose_the_old_one_on_the_way(self) -> None:
        def replace(new, old, backup):
            os.replace(old, backup)
            raise OSError(1176, "Unable to move the replacement file")
        with mock.patch.object(self.script.files.File, "Replace", staticmethod(replace)):
            self.export("A-9")
        self.assertEqual(self.pdf.read_bytes(), b"%PDF-1.4 from before")

    def test_only_working_folders_and_own_files_are_ever_deleted(self) -> None:
        files = self.script.files
        for path in (self.folder, self.folder / ".fw-xyz123", self.folder / ".fw-12345", self.folder / "a.fw-123456.d"):
            with self.assertRaisesRegex(ValueError, "so it stays"):
                files.put_away(str(path))
        for path in (str(self.pdf), str(self.dwg)):
            with self.assertRaisesRegex(ValueError, "so it stays"):
                files.delete_single(path, {str(self.dwg)})
        self.assertTrue(self.pdf.exists() and self.dwg.exists())

    def test_what_belongs_to_a_dwg_is_only_what_is_new(self) -> None:
        (self.folder / "old.pcp").write_text("old")
        (self.folder / "A-9 - Schedules.pcp").write_text("older than that")
        done = self.export("A-9", formats=["dwg"])
        self.assertEqual(done["others"], 1)


class CombinedTests(ExportCase):
    def test_one_pdf_of_all(self) -> None:
        done = self.export("A-101", "A-9", "A-000", combine=True, set="Permit Set")
        self.assertEqual((done["status"], done["sentence"]), ("done", "3 files exported. The combined PDF has all of them."))
        self.assertEqual(self.pages("Tower Combined.pdf"), ["A-000", "A-101", "A-9"])
        self.assertEqual(self.files(), ["A-000 - Cover.pdf", "A-101 - Finish Plan - Level 1.pdf", "A-9 - Schedules.pdf", "Tower Combined.pdf"])
        self.assertEqual({key: self.heard("export_file")[-1][key] for key in ("id", "name", "note", "status")}, {"id": "", "name": "Tower Combined.pdf", "note": "", "status": "ok"})
        self.assertIn("combine", [each["phase"] for each in self.heard("export_progress")])

    def test_single_ones_go_when_they_are_all_in_it(self) -> None:
        done = self.export("A-9", "A-10", combine=True, delete_singles=True, formats=["pdf", "dwg"], by_format=False)
        self.assertEqual(self.files(), ["A-10 - Details.dwg", "A-10 - Details.pcp", "A-9 - Schedules.dwg", "A-9 - Schedules.pcp", "Tower Combined.pdf"])
        self.assertEqual([Path(path).name for path in done["deleted"]], ["A-9 - Schedules.pdf", "A-10 - Details.pdf"])

    def test_single_ones_stay_when_a_sheet_is_missing(self) -> None:
        self.doc.trouble = {("A-10", "pdf"): refuse("no")}
        done = self.export("A-9", "A-10", "A-101", combine=True, delete_singles=True)
        self.assertEqual((done["status"], done["combined"]["missing"], done["deleted"]), ("partly", ["A-10"], []))
        self.assertEqual(done["sentence"], "2 files exported, 1 failed. The combined PDF is without A-10.")
        self.assertEqual(self.heard("export_file")[-1]["note"], "Without A-10.")
        self.assertEqual(self.pages("Tower Combined.pdf"), ["A-9", "A-101"])
        self.assertIn("A-9 - Schedules.pdf", self.files())
        self.assertEqual([each["text"] for each in self.heard("export_note")], ["The single PDFs stay, because the combined one doesn't have all sheets."])

    def test_a_single_one_that_is_open_stays(self) -> None:
        self.window.execute(self.choices("A-9", "A-10", combine=True, delete_singles=True))
        self.held.add(str(self.out / "Issue" / "A-9 - Schedules.pdf"))
        self.window.idle()
        self.assertEqual(self.files(), ["A-9 - Schedules.pdf", "Tower Combined.pdf"])
        self.assertEqual(self.heard("export_note")[0]["text"], "1 single PDF could not be deleted: A-9 - Schedules.pdf.")
        self.assertEqual([Path(path).name for path in self.heard("export_finished")[0]["deleted"]], ["A-10 - Details.pdf"])

    def test_a_pdf_that_cant_be_combined(self) -> None:
        (self.out / "Issue").mkdir()
        old = self.out / "Issue" / "Tower Combined.pdf"
        old.write_bytes(b"%PDF-1.4 from before")
        real = self.doc.Export

        def layered(folder, *rest):
            real(folder, *rest)
            path = Path(folder, "sheet.pdf")
            path.write_bytes(path.read_bytes().replace(b"/Type /Catalog", b"/Encrypt 5 0 R")[:-40])
            return True
        self.doc.Export = layered
        done = self.export("A-9", combine=True, delete_singles=True)
        self.assertEqual((done["status"], done["combined"]["path"], done["deleted"]), ("partly", "", []))
        self.assertRegex(done["sentence"], r"^1 file exported\. A-9 can't be combined: its end is missing\.$")
        self.assertEqual(old.read_bytes(), b"%PDF-1.4 from before")
        self.assertEqual(self.files(), ["A-9 - Schedules.pdf", "Tower Combined.pdf"])

    def test_a_combined_one_that_is_open(self) -> None:
        self.export("A-9", combine=True)
        self.held.add(str(self.out / "Issue" / "Tower Combined.pdf"))
        done = self.export("A-9", "A-10", combine=True, delete_singles=True)
        self.assertRegex(done["combined"]["why"], "^Tower Combined.pdf can't be replaced. Close it where it is open")
        self.assertEqual(self.pages("Tower Combined.pdf"), ["A-9"])
        self.assertIn("A-10 - Details.pdf", self.files())

    def test_nothing_to_combine(self) -> None:
        self.doc.trouble = {("A-9", "pdf"): refuse("no")}
        done = self.export("A-9", combine=True)
        self.assertEqual(done["combined"]["why"], "The PDFs were not combined, because none of them was made.")
        self.assertIsNone(self.export("A-9", formats=["dwg"], combine=True)["combined"])


class StoppingTests(ExportCase):
    def test_a_stop_comes_between_two_files(self) -> None:
        self.window.execute(self.choices("A-9", "A-10", "A-101", combine=True, delete_singles=True, open_folder=True))
        self.window.idle(2)
        self.assertEqual(self.window.stop(), {"stopping": True})
        self.window.idle()
        done = self.heard("export_finished")[0]
        self.assertEqual((done["status"], done["title"], done["ok"], done["skipped"]), ("stopped", "Stopped", 1, 2))
        self.assertEqual(done["sentence"], "1 file exported, 2 left out. The PDFs were not combined, because the export was stopped.")
        self.assertEqual(self.files(), ["A-9 - Schedules.pdf"])
        self.assertEqual({each["note"] for each in self.heard("export_file")[1:]}, {"Stopped before this file."})
        self.assertNotIn("combine", [each["phase"] for each in self.heard("export_progress")])
        self.assertEqual(self.window.stop(), {"stopping": False})

    def test_a_stop_while_the_page_reads_which_file_is_next(self) -> None:
        self.window.execute(self.choices("A-9"))
        self.window.idle(1)
        self.window.stop()
        self.window.idle()
        self.assertEqual((self.doc.calls, self.heard("export_finished")[0]["title"]), ([], "Stopped"))

    def test_a_stop_while_they_are_combined(self) -> None:
        self.window.execute(self.choices("A-9", "A-10", "A-101", combine=True, delete_singles=True))
        while not self.heard("export_progress") or not self.heard("export_progress")[-1]["combining"]:
            self.window.idle(1)
        self.window.stop()
        self.window.idle()
        done = self.heard("export_finished")[0]
        self.assertEqual((done["status"], done["combined"]["why"]), ("stopped", "The PDFs were not combined, because the export was stopped."))
        self.assertEqual(len(self.files()), 3)
        self.assertEqual([path.name for path in (self.out / "Issue").iterdir() if path.is_dir()], [])

    def test_closing_stops_it_first(self) -> None:
        args = types.SimpleNamespace(Cancel=False)
        self.window.execute(self.choices("A-9", "A-10"))
        self.window.idle(2)
        self.window._allow_close = True
        self.window._on_window_closing(None, args)
        self.assertEqual((args.Cancel, self.window._allow_close, len(self.heard("export_stopping"))), (True, False, 1))
        self.window.idle()
        self.assertEqual(self.heard("export_finished")[0]["title"], "Stopped")
        args = types.SimpleNamespace(Cancel=False)
        self.window._on_window_closing(None, args)
        self.assertFalse(args.Cancel)

    def test_a_page_that_is_gone_stops_it(self) -> None:
        self.window.execute(self.choices("A-9", "A-10", "A-101"))
        self.window.deaf = True
        self.window.idle()
        self.assertEqual(len(self.doc.calls), 0)
        self.assertIsNone(self.window.steps)

    def test_nothing_is_exported_once_the_window_has_gone(self) -> None:
        self.window.execute(self.choices("A-9"))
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
        self.assertEqual([(row["Sheet"], row["Format"], row["Result"]) for row in rows], [("A-9", "pdf", "ok"), ("A-9", "dwg", "ok"), ("A-10", "pdf", "failed"), ("A-10", "dwg", "ok")])
        self.assertEqual((rows[0]["Name"], rows[2]["Note"]), ("'=Schedules, é", "The, \"printer\"."))
        text = story.decode("utf-8-sig")
        for words in ("Project: Tower", "Revit: 2026", "PDF setup: Revit's own", "DWG setup: Consultant", "DWG: one for each sheet", "Failed\r\n  A-10 - Details.pdf (", "): The, \"printer\"."):
            self.assertIn(words, text)
        self.assertLess(text.index("Failed"), text.index("\r\nExported\r\n"))

    def test_a_report_that_cant_be_written(self) -> None:
        with mock.patch.object(self.script.files, "write_text", mock.Mock(side_effect=OSError(28, "No space left"))):
            done = self.export("A-9")
        self.assertEqual((done["ok"], done["reports"]), (1, []))
        self.assertRegex(done["sentence"], "The report could not be written: .*No space left")


class FreezeTests(ExportCase):
    def freeze(self, number: str, form: str, index: int = 2, **choices) -> dict:
        """Revit freezes at a sheet, and its user ends it. Returns the note that is left."""
        class Ended(BaseException):
            pass

        def freeze(doc, options):
            raise Ended()
        window = self.open()
        window.records = self.script.records.Records((99, "1"), window.key)
        self.doc.trouble = {(number, form): freeze}
        window.execute(self.choices("A-10", number, formats=[form], **choices))
        end, put_away = self.script.records.Records.end, self.script.files.put_away
        with mock.patch.object(self.script.records.Records, "end", lambda records: end(records) if records.note["number"] != number else None), \
                mock.patch.object(self.script.files, "put_away", lambda path: put_away(path) if window.run.now is not None or not self.waits(path) else ""), self.assertRaises(Ended), \
                mock.patch.object(self.script.files, "put_back", lambda *paths: None):
            window.idle()
        self.doc.trouble = {}
        return json.loads(Path(self.script.records.FOLDER, "note-99.json").read_text(encoding="utf-8"))

    def waits(self, path: str) -> bool:
        return bool(self.doc.calls) and self.doc.calls[-1][0] != "A-10"

    def journal(self, *lines: str) -> None:
        folder = Path(self.script.records.JOURNALS.format("2026"))
        folder.mkdir(parents=True, exist_ok=True)
        Path(folder, "journal.0042.txt").write_text("\n".join(lines), encoding="utf-8")

    def test_a_note_is_written_before_revit_gets_a_file(self) -> None:
        seen = []

        def look(doc, options):
            seen.append(json.loads(Path(self.script.records.FOLDER, "note-4242.json").read_text(encoding="utf-8")))
        self.doc.trouble = {("A-201", "pdf"): look}
        self.export("A-201", raster=[self.id("A-201")])
        note = seen[0]
        self.assertEqual({key: note[key] for key in ("number", "format", "how", "index", "of", "year", "title", "views", "looked", "process", "started")},
                         {"number": "A-201", "format": "pdf", "how": "raster", "index": 1, "of": 1, "year": "2026", "title": "Tower", "views": ["Lobby - East", "Lobby 3D"], "looked": True, "process": 4242, "started": "77"})
        self.assertEqual(Path(self.script.records.FOLDER, "note-4242.json").read_text(encoding="utf-8"), "{}")
        self.assertEqual(self.open().init_data()["unfinished"], [])

    def test_the_next_time_it_is_told(self) -> None:
        self.freeze("A-201", "pdf")
        self.journal("' 0:< Delta VM", "Export Range = [{}]".format(self.id("A-201")), "' RAM Statistics", "'facetFace is triangulating a thin face", "last")
        data = self.open().init_data()
        told = data["unfinished"][0]
        self.assertRegex(told["sentence"], r"^Revit froze or closed while it exported A-201 as PDF \(vector\), on 20[0-9-]+ [0-9:]+\.$")
        self.assertEqual(told["more"], ["Its journal ends while it worked out shapes, which it doesn't do for a raster PDF.", "The sheet is set to raster now.", "CAD that may be on it: Base Building.dwg."])
        self.assertEqual(data["raster"], [self.id("A-201")])
        self.assertEqual(told["lines"], ["Export Range = [{}]".format(self.id("A-201")), "facetFace is triangulating a thin face", "last"])
        report = Path(told["report"]).read_text(encoding="utf-8")
        for words in ("Sheet: A-201 - Lobby Elevations", "It was file 2 of 2.", "  Lobby 3D", "  Base Building.dwg in Lobby - East, linked", "  last"):
            self.assertIn(words, report)
        self.assertEqual(Path(told["report"]).parent, self.out / "Issue")
        window = self.open()
        self.assertEqual(window.init_data()["unfinished"], [], "once")
        made = window.plan(self.choices("A-201"))
        self.assertRegex(made["rows"][0]["cautions"][0]["text"], r"^Froze Revit before, as PDF \(vector\) on .*\. Choose raster for it, which leaves that step out\.$")
        self.assertTrue(made["rows"][0]["cautions"][0]["warns"])
        made = window.plan(self.choices("A-201", raster_all=True))
        self.assertRegex(made["rows"][0]["cautions"][0]["text"], r"Raster leaves out the step that froze\.$")
        self.assertFalse(made["rows"][0]["cautions"][0]["warns"])
        self.assertEqual(window.plan(self.choices("A-201", formats=["dwg"]))["rows"][0]["cautions"], [])

    def test_the_dwg_from_before_comes_back(self) -> None:
        (self.out / "Issue").mkdir()
        target = self.out / "Issue" / "A-201 - Lobby Elevations.dwg"
        target.write_text("from before")
        note = self.freeze("A-201", "dwg")
        self.assertTrue(Path(note["working"], "before").exists())
        target.write_text("half")
        told = self.open().init_data()["unfinished"][0]
        self.assertEqual((told["raster"], told["more"]), (False, ["CAD that may be on it: Base Building.dwg."]))
        self.assertEqual(target.read_text(), "from before")
        self.assertFalse(Path(note["working"]).exists())
        self.assertTrue(self.open().plan(self.choices("A-201", formats=["dwg"])))

    def test_a_revit_that_still_runs_isnt_frozen(self) -> None:
        self.freeze("A-201", "pdf")
        running = self.script.stubs["System.Diagnostics"].Process.running
        running[99] = types.SimpleNamespace(HasExited=False, StartTime=types.SimpleNamespace(Ticks=1))
        self.assertEqual(self.open().init_data()["unfinished"], [])
        running[99] = types.SimpleNamespace(HasExited=False)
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
        self.assertEqual(path.read_text(encoding="utf-8"), "{}")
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
