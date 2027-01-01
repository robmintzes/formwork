# SPDX-License-Identifier: MIT
"""Sheet Export: which file each sheet goes to, and what stands in the way."""

from __future__ import annotations

import datetime
import json
import types
import unittest
import unittest.mock

from formwork_engine.adapters.sheet_export import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from tests.support.sheet_export import CHOICES
from tests.test_tool_ports import profile

names = types.ModuleType("names")
exec(compile(render_template(TOOL, "names.py", template_values(profile("bimxbert"), TOOL)), "names.py", "exec"), names.__dict__)
NOW = datetime.datetime(2026, 12, 30, 9, 5)
SHEETS = [{"id": "1", "number": "A-101", "name": "Finish Plan"}, {"id": "2", "number": "A-102", "name": "1ST/GROUND: RCP"}, {"id": "3", "number": "A-103", "name": "Details"}]
VALUES = {("1", "sheet", "issue"): "3", ("2", "sheet", "issue"): "", ("3", "sheet", "issue"): "4", ("", "project", "job"): "24102", ("", "project", "client"): "", ("1", "sheet", "job"): "own", ("2", "sheet", "job"): ""}


def value_of(key, kind, name):
    return VALUES.get((key if kind == "sheet" else "", kind, name.strip().lower()))


def plan(there=(), sheets=SHEETS, **choices):
    choices = names.choices_in({**CHOICES, "sheets": [each["id"] for each in sheets], "folder": "D:\\Out", **choices})
    return names.plan(choices, sheets, value_of, lambda folder: {name.lower(): (None if name.endswith("/") else (len(name), 7), name) for where, name in there if where == folder}, NOW)


def files(made, form="pdf"):
    return [row["files"][form]["name"] for row in made["rows"]]


class NameTests(unittest.TestCase):
    def test_a_name_is_one_that_windows_takes(self) -> None:
        for text, name in (("A/B: C", "A-B- C"), ("a <>|? b", "a - b"), ("  two   words ", "two words"), ("ends. . ", "ends"), ("con", "_con"), ("CON.set", "_CON.set"), ("Contract", "Contract"),
                           ("lpt1", "_lpt1"), ("COM", "COM"), ("A--B", "A--B"), ("tab\tline\n", "tab line"), ("", ""), ("...", ""), ("Küche 東", "Küche 東")):
            self.assertEqual(names.safe(text), name)
        self.assertEqual(names.safe("bell\x07"), "bell-")

    def fill(self, template, sheet=0):
        return names.fill(template, SHEETS[sheet], value_of, NOW)

    def test_a_template_is_filled(self) -> None:
        for template, name in (("{Sheet Number} - {Sheet Name}", "A-101 - Finish Plan"), ("{number}_{NAME}", "A-101_Finish Plan"), ("{date}", "20261230"), ("{date:%Y-%m-%d} { Sheet Number }", "2026-12-30 A-101"),
                               ("{date:%H/%M}", "09-05"), ("{sheet:Issue}", "3"), ("{Sheet: issue }", "3"), ("{project:Job}", "24102"), ("{Issue}-{Job}", "3-own"), ("plain", "plain")):
            self.assertEqual(self.fill(template)[:2], (name, []), template)

    def test_a_sheets_parameter_that_is_empty_leaves_it_to_the_project(self) -> None:
        self.assertEqual(self.fill("{Job}", 1)[:2], ("24102", []))
        self.assertEqual(self.fill("{sheet:Job}", 1)[1], ["Job is empty."])

    def test_what_a_name_lacks_is_said(self) -> None:
        for template, sheet, why in (("{sheet:Issue}", 1, "Issue is empty."), ("{sheet:Nothing}", 0, "There is no sheet parameter Nothing."), ("{project:Client}", 0, "Client is empty."),
                                     ("{project:Nothing}", 0, "There is no project parameter Nothing."), ("{Nothing}", 0, "There is no sheet parameter Nothing."), ("{Client}", 0, "Client is empty."),
                                     ("{}", 0, "{} stands for nothing.")):
            self.assertEqual(self.fill(template, sheet)[1], [why], template)
        self.assertEqual(self.fill("{sheet:Issue} {Issue}{Issue}", 1)[1], ["Issue is empty."], "each once")
        self.assertEqual(self.fill("...")[1], ["The template makes no name for this sheet."])
        self.assertTrue(self.fill("{Sheet Name}", 1)[2])
        self.assertFalse(self.fill("{Sheet Name}", 0)[2])

    def test_a_date_that_ironpython_would_leave_out_is_said(self) -> None:
        for form in ("%F", "%Y-%m-%e", "%Q", "%", "100%"):
            self.assertEqual(self.fill("A {date:" + form + "}")[1], ["{date:" + form + "} is not a way to write a date. Try {date:%Y-%m-%d}."])
        self.assertEqual(self.fill("{date:%d %b %y 100%%}")[0], "30 Dec 26 100%")

    def test_a_date_that_nobody_can_write_is_said(self) -> None:
        now = types.SimpleNamespace(strftime=unittest.mock.Mock(side_effect=ValueError))
        self.assertEqual(names.fill("{date:%Q}", SHEETS[0], value_of, now)[1], ["{date:%Q} is not a way to write a date. Try {date:%Y-%m-%d}."])


class PlanTests(unittest.TestCase):
    def test_a_plan(self) -> None:
        made = plan()
        self.assertTrue(made["ready"])
        self.assertEqual(files(made), ["A-101 - Finish Plan.pdf", "A-102 - 1ST-GROUND- RCP.pdf", "A-103 - Details.pdf"])
        self.assertEqual([row["changed"] for row in made["rows"]], [False, True, False])
        self.assertEqual(made["rows"][0]["files"]["pdf"]["path"], "D:\\Out\\A-101 - Finish Plan.pdf")
        self.assertEqual((made["files"], made["blocked"], made["replaces"], made["combined"]), (3, 0, 0, None))

    def test_both_formats_go_apart_or_together(self) -> None:
        both = {"formats": ["dwg", "pdf"]}
        made = plan(**both)
        self.assertEqual(made["folders"], {"pdf": "D:\\Out\\PDF", "dwg": "D:\\Out\\DWG", "reports": "D:\\Out\\_Export Reports"})
        self.assertEqual((made["files"], made["rows"][0]["files"]["dwg"]["path"]), (6, "D:\\Out\\DWG\\A-101 - Finish Plan.dwg"))
        for made in (plan(by_format=False, **both), plan(formats=["pdf"])):
            self.assertEqual(made["folders"], {"pdf": "D:\\Out", "dwg": "D:\\Out", "reports": "D:\\Out\\_Export Reports"}, "a report never lies beside what goes to a client")

    def test_what_is_missing(self) -> None:
        for choices, why in (({"sheets": SHEETS[:0]}, "Choose at least one sheet."), ({"formats": []}, "Choose PDF, DWG or both."), ({"folder": " "}, "Choose a folder."), ({"template": ""}, "Choose how the files are named."),
                             ({"folder": "Out"}, "Give the whole path of the folder, from its drive on."), ({"folder": "D:"}, "Give the whole path of the folder, from its drive on."),
                             ({"folder": "D:\\" + "x" * 220}, "The path of the folder is too long for Windows. Choose one that is nearer to the drive.")):
            made = plan(**choices)
            self.assertFalse(made["ready"])
            self.assertIn(why, made["problems"])
        for folder in ("D:\\", "D:/Out", "\\\\server\\share", "\\\\server\\share\\Out"):
            self.assertEqual(plan(folder=folder)["problems"], [], folder)

    def test_sheets_that_would_get_the_same_file(self) -> None:
        made = plan(template="{date}")
        self.assertEqual([row["problems"] for row in made["rows"]], [["2 other sheets get the same file name."]] * 3)
        twins = [dict(SHEETS[0]), dict(SHEETS[0], id="3", name="finish plan")]
        made = plan(sheets=twins, formats=["pdf", "dwg"], by_format=False)
        self.assertEqual([row["problems"] for row in made["rows"]], [["Sheet A-101 gets the same file name."]] * 2, "once for both formats")
        self.assertEqual((made["ready"], made["blocked"]), (False, 2))

    def test_a_name_that_was_typed_wins(self) -> None:
        made = plan(formats=["pdf", "dwg"], template="{sheet:Issue}", typed={"2": {"pdf": " Ceiling.PDF ", "dwg": "Cei/ling"}, "1": {"dwg": "only"}, "3": {"pdf": "  "}, "9": {"pdf": "gone"}})
        self.assertEqual(files(made), ["only.pdf", "Ceiling.pdf", "4.pdf"], "one that was typed for a single format goes for the other one, too")
        self.assertEqual(files(made, "dwg"), ["only.dwg", "Cei-ling.dwg", "4.dwg"])
        self.assertEqual([[row["files"][form]["typed"] for form in ("pdf", "dwg")] for row in made["rows"]], [[True, True], [True, True], [False, False]])
        self.assertTrue(made["ready"], "the template isn't needed where a file has a name")
        self.assertEqual([row["changed"] for row in made["rows"]], [False, True, False])
        self.assertEqual(plan(typed={"2": {"pdf": "a-101 - finish plan"}})["blocked"], 2)
        self.assertEqual([row["changed"] for row in plan(typed={"2": {"pdf": "Fine"}})["rows"]], [False, False, False])

    def test_what_is_there_already(self) -> None:
        made = plan(there=[("D:\\Out", "a-103 - DETAILS.pdf"), ("D:\\Out", "tower combined.PDF"), ("D:\\Else", "A-101 - Finish Plan.pdf")], combine=True)
        self.assertEqual([row["files"]["pdf"]["replaces"] for row in made["rows"]], [False, False, True])
        self.assertEqual((made["replaces"], made["combined"]["replaces"], made["ready"]), (2, True, True))
        self.assertEqual(made["approved"], {"d:\\out\\a-103 - details.pdf": (19, 7), "d:\\out\\tower combined.pdf": (18, 7)}, "which version of each")

    def test_a_folder_in_the_place_of_a_file(self) -> None:
        there = [("D:\\Out", "A-103 - Details.pdf/"), ("D:\\Out", "Tower Combined.pdf/")]
        made = names.plan(names.choices_in({**CHOICES, "sheets": ["3"], "folder": "D:\\Out", "combine": True}), SHEETS[2:], value_of, lambda folder: {name[:-1].lower(): (None, name[:-1]) for _, name in there}, NOW)
        self.assertEqual((made["rows"][0]["problems"], made["problems"], made["approved"], made["ready"]), (["There is a folder named A-103 - Details.pdf."], ["There is a folder named Tower Combined.pdf."], {}, False))

    def test_what_belongs_to_a_dwg_that_is_there(self) -> None:
        names_there = ["A-101 - Finish Plan-Level 1.dwg", "a-101 - finish plan.PCP", "A-101 - Finish Plan.pdf", "A-101 - Finish Plan 2.dwg", "A-101 - Finish Planning.dwg", "A-103 - Details-Logo.png", "Logo.png", "A-101 - Finish Plan-old/"]
        there = [("D:\\Out", name) for name in names_there]
        made = plan(there=there, formats=["dwg"], one_dwg=False)
        self.assertEqual([row["files"]["dwg"]["beside"] for row in made["rows"]], [["A-101 - Finish Plan-Level 1.dwg", "a-101 - finish plan.PCP"], [], ["A-103 - Details-Logo.png"]])
        self.assertEqual((made["may_replace"], made["replaces"], sorted(made["approved"])), (3, 0, ["d:\\out\\a-101 - finish plan-level 1.dwg", "d:\\out\\a-101 - finish plan.pcp", "d:\\out\\a-103 - details-logo.png"]))
        self.assertEqual(plan(there=there, formats=["dwg"])["rows"][0]["files"]["dwg"]["beside"], ["a-101 - finish plan.PCP"], "with all in one, Revit makes no other DWGs")
        made = plan(there=there, formats=["dwg"], one_dwg=False, typed={"2": {"dwg": "A-101 - Finish Plan-Level 1"}})
        self.assertEqual((made["rows"][0]["files"]["dwg"]["beside"], made["replaces"]), (["a-101 - finish plan.PCP"], 1), "what is another sheet's is never beside one")
        self.assertNotIn("beside", plan(there=there)["rows"][0]["files"]["pdf"])

    def test_only_the_combined_one(self) -> None:
        there = [("D:\\Out", "A-101 - Finish Plan.pdf"), ("D:\\Out", "Tower Combined.pdf")]
        made = plan(there=there, combine=True, only_combined=True)
        self.assertEqual((made["replaces"], list(made["approved"])), (1, ["d:\\out\\tower combined.pdf"]), "a single one stays as it is")
        self.assertEqual(plan(there=there, only_combined=True)["replaces"], 1, "without a combined one, it is as if it weren't checked")
        self.assertEqual(plan(combine=True, only_combined=True, formats=["dwg"])["ready"], True)

    def test_a_path_that_is_too_long(self) -> None:
        long = "x" * (259 - len("D:\\Out\\.fw-123456\\.pdf"))
        self.assertTrue(plan(template=long, sheets=SHEETS[:1])["ready"], "it has to fit there, too, on its way")
        made = plan(template=long + "yy", sheets=SHEETS[:1], formats=["pdf", "dwg"], by_format=False)
        self.assertEqual(made["rows"][0]["problems"], ["The path of the PDF is too long for Windows, by 2.", "The path of the DWG is too long for Windows, by 2."])
        long = "x" * (259 - len("D:\\Out\\ incomplete 999.pdf"))
        self.assertEqual(len(plan(combine=True, combined_name=long)["combined"]["part"]) + len(" 999"), 259, "an incomplete one has room for a number")
        self.assertTrue(plan(combine=True, combined_name=long)["ready"])
        self.assertEqual(plan(combine=True, combined_name=long + "y")["problems"], ["The path of the combined PDF is too long for Windows, by 1."])
        room = 259 - len("D:\\Out\\_Export Reports\\Replaced 2026-12-31 1430 2\\.pdf")
        for more, why in (("", []), ("yyy", ["{}.pdf is there already and can't be kept, because its path would be too long for Windows, by 3."])):
            name = "x" * room + more
            made = plan(there=[("D:\\Out", name + ".pdf")], template=name, sheets=SHEETS[:1])
            self.assertEqual((made["rows"][0]["problems"], made["replaces"]), ([each.format(name) for each in why], 1))
        name = "x" * (room - 20)
        made = plan(there=[("D:\\Out", name + "-Level 1 - Finishes and more.dwg")], template=name, sheets=SHEETS[:1], formats=["dwg"], one_dwg=False)
        self.assertRegex(made["rows"][0]["problems"][0], "-Level 1 - Finishes and more.dwg is there already and can't be kept, because its path would be too long for Windows, by [0-9]+\\.$", "what belongs to a DWG has to fit, too")
        room = 259 - len("D:\\Out\\Single PDFs 2026-12-31 1430 2\\.pdf")
        self.assertTrue(plan(template="x" * room, sheets=SHEETS[:1], combine=True, only_combined=True)["ready"])
        self.assertEqual(plan(template="x" * (room + 1), sheets=SHEETS[:1], combine=True, only_combined=True)["rows"][0]["problems"], ["The path of the PDF is too long for Windows, by 1."])

    def test_a_name_that_windows_has_for_another_file(self) -> None:
        made = plan(typed={"1": {"pdf": "FINISH~1"}, "2": {"pdf": "Plan ~1"}, "3": {"pdf": "Finishes~1"}}, formats=["pdf", "dwg"], template="{number}")
        self.assertEqual([row["problems"] for row in made["rows"]], [["Windows could take FINISH~1 for another file."], [], []])
        self.assertEqual(plan(combine=True, combined_name="TOWER~2")["problems"], ["Windows could take TOWER~2 for another file."])

    def test_an_incomplete_one_has_a_name_of_its_own(self) -> None:
        self.assertEqual(plan(combine=True)["combined"]["part"], "D:\\Out\\Tower Combined incomplete.pdf")
        self.assertEqual(plan(combine=True, typed={"1": {"pdf": "tower combined incomplete"}})["combined"]["part"], "D:\\Out\\Tower Combined incomplete 2.pdf")

    def test_raster(self) -> None:
        self.assertEqual([row["raster"] for row in plan(raster=["3"])["rows"]], [False, False, True])
        self.assertEqual([row["raster"] for row in plan(raster_all=True)["rows"]], [True] * 3)

    def test_the_combined_pdf_never_takes_a_sheets_name(self) -> None:
        def combined(**choices):
            made = plan(combine=True, **choices)["combined"]
            return made and (made["name"], made["renamed"])
        self.assertEqual(combined(), ("Tower Combined.pdf", False))
        self.assertEqual(combined(combined_name="Set 1/2.pdf"), ("Set 1-2.pdf", False))
        self.assertEqual(combined(combined_name=" "), ("Combined.pdf", False))
        self.assertEqual(combined(combined_name="a-103 - details"), ("a-103 - details Combined.pdf", True))
        self.assertEqual(combined(combined_name="Set", typed={"1": {"pdf": "set"}, "2": {"pdf": "Set Combined"}}), ("Set Combined 2.pdf", True))
        self.assertIsNone(combined(formats=["dwg"]))
        self.assertIsNone(combined(sheets=[]))
        self.assertEqual(plan(combine=True, formats=["pdf", "dwg"])["combined"]["path"], "D:\\Out\\PDF\\Tower Combined.pdf")


class ChoiceTests(unittest.TestCase):
    def test_choices_are_completed(self) -> None:
        made = names.choices_in({"sheets": ["1"], "formats": ["dwg", "txt", "pdf"], "folder": " D:\\Out "})
        self.assertEqual((made["formats"], made["folder"], made["typed"]), (["pdf", "dwg"], "D:\\Out", {}))
        self.assertEqual([made[key] for key in ("one_dwg", "raster_all", "combine", "only_combined", "open_folder", "by_format")], [True, False, False, False, True, True])
        self.assertEqual(names.choices_in(None)["sheets"], [])

    def test_anything_else_is_refused(self) -> None:
        for sent in ([], "x", {"sheets": "1"}, {"sheets": [1]}, {"raster": None}, {"formats": [["pdf"]]}, {"combine": "yes"}, {"combine": 1}, {"folder": None}, {"template": 5}, {"typed": []}, {"typed": {"1": "x"}},
                     {"typed": {"1": {"pdf": None}}}):
            with self.subTest(sent), self.assertRaisesRegex(ValueError, "Close the window and open it again"):
                names.choices_in(sent)


class SettingTests(unittest.TestCase):
    def test_the_ones_that_come_with_it(self) -> None:
        found = names.settings_in(render_template(TOOL, "settings.json", {}))
        self.assertEqual([each["name"] for each in found["names"]], ["Number and name", "Number"])
        self.assertEqual((found["pdf_setup"], found["dwg_setup"]), ("", ""))

    def test_a_firms_own(self) -> None:
        found = names.settings_in(json.dumps({"names": [{"name": " Aconex ", "template": "{sheet:Aconex Number}", "more": 1}], "dwg_setup": "Office"}))
        self.assertEqual(found, {"names": [{"name": "Aconex", "template": "{sheet:Aconex Number}"}], "pdf_setup": "", "dwg_setup": "Office"})

    def test_mistakes_are_named(self) -> None:
        for text, why in (("{", "can't be read"), ("[]", "needs \"names\""), ('{"names": []}', "needs \"names\""), ('{"names": [{"name": "x"}]}', "needs \"names\""), ('{"names": [{"name": "", "template": "x"}]}', "needs \"names\""),
                          ('{"names": ["x"]}', "needs \"names\""), ('{"names": [{"name": "x", "template": "y"}], "pdf_setup": 1}', "needs the name of a setup")):
            with self.assertRaisesRegex(ValueError, "^settings.json of Sheet Export .*" + why):
                names.settings_in(text)


class RememberedTests(unittest.TestCase):
    def test_a_project_is_remembered(self) -> None:
        kept = names.with_kept({}, "one", "D:\\One", ["2", "1"], lambda made: True)
        kept = names.with_kept(json.loads(json.dumps(kept)), "two", "D:\\Two", [], lambda made: True)
        self.assertEqual(names.kept_for(kept, "one"), ("D:\\One", ["1", "2"]))
        self.assertEqual(names.kept_for(names.with_kept(kept, "one", "D:\\New", [], lambda made: True), "one"), ("D:\\New", []))
        self.assertEqual(names.kept_for(kept, "three"), ("", []))

    def test_the_oldest_are_forgotten(self) -> None:
        kept = {}
        for number in range(names.MOST_PROJECTS + 5):
            kept = names.with_kept(kept, str(number), "D:\\", [], lambda made: True)
        self.assertEqual([each["project"] for each in kept["projects"]], [str(number) for number in range(5, names.MOST_PROJECTS + 5)])
        kept = names.with_kept(kept, "new", "D:\\", [], lambda made: len(made["projects"]) <= 3)
        self.assertEqual([each["project"] for each in kept["projects"]][-1], "new")
        self.assertEqual(len(kept["projects"]), 3)
        self.assertEqual(len(names.with_kept({}, "large", "D:\\", [], lambda made: False)["projects"]), 1)

    def test_a_damaged_file_says_nothing(self) -> None:
        for kept in ({}, {"projects": 5}, {"projects": [5, {}, {"project": "a", "folder": 1, "raster": []}, {"project": "a", "folder": "D:", "raster": "x"}]}):
            self.assertEqual(names.kept_for(kept, "a"), ("", []))
        self.assertEqual(names.kept_for({"projects": [{"project": "a", "folder": "D:", "raster": [1, "2"]}]}, "a"), ("D:", ["2"]))


class ReportTests(unittest.TestCase):
    def test_its_name_fits(self) -> None:
        self.assertEqual(names.report_name("Tower: A/B", "2026-12-30 0905", "D:\\Out"), "Sheet Export Tower- A-B 2026-12-30 0905")
        name = names.report_name("T" * 300, "2026-12-30 0905", "D:\\" + "x" * 217)
        self.assertLessEqual(len("D:\\" + "x" * 217 + "\\" + name + ".csv"), names.LONGEST)
        self.assertTrue(name.startswith("Sheet Export T"), "also in the longest folder that is taken")


if __name__ == "__main__":
    unittest.main()
