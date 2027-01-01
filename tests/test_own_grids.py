# SPDX-License-Identifier: MIT
"""Show Own Grids & Levels Only: the generated Python on a stand-in for Revit, in which a filter goes by the name of a workset, as it was found in Revit."""

from __future__ import annotations

import unittest
from unittest import mock

from formwork_engine.adapters.own_grids import for_firm
from tests.support import own_grids, revit_datums
from tests.support.revit_datums import Filter, Grid, Workset, hidden
from tests.test_tool_ports import profile

OWN = "BIMxBert Levels and Grids"
FILTER = "BIMxBert - Hide Other Grids & Levels"


class GridsCase(unittest.TestCase):
    def setUp(self) -> None:
        self.doc, self.alerts = revit_datums.tower(), []
        opened = own_grids.loaded(profile("bimxbert"), self.doc, self.alerts)
        self.script = opened.__enter__()
        self.addCleanup(opened.__exit__, None, None, None)
        self.window = self.script.OwnGridsWindow(self.doc)

    def choices(self, *templates: str, **more) -> dict:
        return {"grids": True, "levels": True, "workset": "Shared Levels and Grids", "make": False, "move": False, "filter": "", "templates": [self.doc.templates[name].Id.Value for name in templates or ("Finish Plan",)], **more}

    def run_it(self, *templates: str, **more) -> dict:
        """What the page does: it shows the plan, and then has just that done."""
        choices = self.choices(*templates, **more)
        self.window.plan(choices)
        answer = self.window.execute(choices)
        self.assertIn("done", answer, answer)
        return answer["done"]

    def hides(self, name: str = "Finish Plan") -> list[str]:
        return hidden(self.doc, self.doc.templates[name])

    def filters(self) -> list[Filter]:
        return [each for each in self.doc.elements.values() if isinstance(each, Filter)]


class OpeningTests(GridsCase):
    def test_what_the_page_starts_with(self) -> None:
        data = self.window.init_data()
        self.assertEqual([(each["name"], each["grids"], each["levels"], each["held"], each["same"]) for each in data["worksets"]], [
            ("Shared Levels and Grids", 5, 2, "", [{"link": "ARCH", "grids": 7, "levels": 3}]), ("Shell", 1, 0, "", [{"link": "ARCH", "grids": 0, "levels": 0}])])
        self.assertEqual((data["workset"], data["standard"], data["own"], data["whose"], data["unloaded"]), ("Shared Levels and Grids", "Shared Levels and Grids", OWN, "BIMxBert", 1))
        self.assertEqual(data["links"], [{"link": "ARCH", "grids": 7, "levels": 3}, {"link": "MEP", "grids": 2, "levels": 1}], "a model that is linked twice counts once")

    def test_a_workset_that_somebody_is_editing(self) -> None:
        self.doc.worksets[2].held = "jdoe"
        self.assertEqual([each["held"] for each in self.window.init_data()["worksets"]], ["jdoe", ""])

    def test_the_workset_to_begin_with(self) -> None:
        self.doc.worksets[2].Name = "Grids"
        self.assertEqual(self.window.init_data()["workset"], "")
        self.doc.worksets[3] = Workset(3, OWN.upper())
        self.assertEqual(self.window.init_data()["workset"], OWN.upper(), "one of our own comes first")

    def test_where_it_cant_be_used(self) -> None:
        self.script.main()
        self.assertEqual((len(self.script.windows), self.alerts), (1, []))
        self.doc.IsWorkshared = False
        self.script.main()
        self.doc.IsReadOnly = True
        self.script.main()
        self.assertEqual((len(self.script.windows), [each[:33] for each in self.alerts]), (1, ["This project isn't workshared. Wh", "Open a project that can be change"]))

    def test_the_firms_name_is_on_the_button(self) -> None:
        self.assertEqual((self.script.TITLE, for_firm(profile("quillmoor")).title), ("Show BIMxBert Grids & Levels Only", "Show Quillmoor Grids & Levels Only"))


class PlanTests(GridsCase):
    def plan(self, *templates: str, **more) -> dict:
        return self.window.plan(self.choices(*templates, **more))

    def test_what_will_be_shown(self) -> None:
        found = self.plan()
        self.assertEqual((found["ours"], found["moves"], found["same"]), ({"grids": 5, "levels": 2}, {"grids": 0, "levels": 0}, [{"link": "ARCH", "grids": 7, "levels": 3}]))
        found = self.plan(levels=False, move=True)
        self.assertEqual((found["ours"], found["moves"], found["same"]), ({"grids": 6, "levels": 0}, {"grids": 1, "levels": 0}, [{"link": "ARCH", "grids": 7, "levels": 0}]))
        found = self.plan(workset=OWN, make=True)
        self.assertEqual((found["ours"], found["same"]), ({"grids": 0, "levels": 0}, []), "nothing is on a new workset yet")
        found = self.plan(workset=OWN, make=True, move=True)
        self.assertEqual((found["ours"], found["moves"]), ({"grids": 6, "levels": 2}, {"grids": 6, "levels": 2}))

    def test_what_is_in_the_way(self) -> None:
        for more, why in (({"grids": False, "levels": False}, "Choose grids, levels or both."), ({"workset": ""}, "Choose the workset that has our grids and levels."), ({"workset": " ", "make": True}, "Name the new workset."),
                          ({"workset": "shell", "make": True}, "There is a workset Shell already. Choose it instead."), ({"workset": "A:B", "make": True}, "Revit doesn't allow this in a name: :"), ({"workset": "Gone"}, "The workset Gone isn't there anymore."),
                          ({"filter": "a|b"}, "The name of the view filter can't be used. Revit doesn't allow this in a name: |"), ({"templates": []}, "Choose at least one view template.")):
            found = self.plan(**more)
            self.assertEqual((found["problem"], found["ready"]), (why, False))
            self.assertIn("plan", self.window.execute(self.choices(**more)))

    def test_view_templates(self) -> None:
        found = self.plan()
        self.assertEqual([(each["name"], each["kind"], each["has"], each["controls"]) for each in found["templates"]],
                         [("Ceiling Plan", "CeilingPlan", False, True), ("Elevation", "Elevation", False, True), ("Finish Plan", "FloorPlan", False, True), ("Working", "FloorPlan", False, False)], "one of a schedule takes no filters")

    def test_a_filter_that_is_there(self) -> None:
        self.assertEqual(self.plan()["filter"], {"name": FILTER, "there": False, "users": 0})
        self.run_it("Finish Plan", "Ceiling Plan")
        self.window = self.script.OwnGridsWindow(self.doc)
        found = self.plan()
        self.assertEqual((found["filter"], [each["name"] for each in found["templates"] if each["has"]]), ({"name": FILTER, "there": True, "users": 2}, ["Ceiling Plan", "Finish Plan"]))
        self.assertEqual([self.plan(**more)["filter"]["name"] for more in ({"levels": False}, {"grids": False}, {"filter": " Mine "})], ["BIMxBert - Hide Other Grids", "BIMxBert - Hide Other Levels", "Mine"])


class RunTests(GridsCase):
    def test_others_are_hidden(self) -> None:
        done = self.run_it("Finish Plan", "Elevation")
        self.assertEqual(self.hides(), ["9", "MEP: 1", "MEP: A", "MEP: L1"], "but for a model with a workset of the same name")
        self.assertEqual((self.hides("Elevation"), self.hides("Ceiling Plan")), (self.hides(), []))
        self.assertEqual((done, self.doc.steps), ({"sentence": "2 view templates set.", "notes": [], "failed": []}, ["Show BIMxBert Grids & Levels Only"]))
        self.assertEqual(self.doc.stored, [], "the project has nothing to remember")

    def test_a_workset_of_our_own_hides_all_others(self) -> None:
        done = self.run_it(workset=OWN, make=True, move=True)
        self.assertEqual(self.hides(), ["ARCH: 1", "ARCH: 2", "ARCH: 3", "ARCH: 4", "ARCH: A", "ARCH: B", "ARCH: C", "ARCH: LEVEL 1", "ARCH: LEVEL 2", "ARCH: ROOF", "MEP: 1", "MEP: A", "MEP: L1"])
        self.assertEqual((done["sentence"], self.script.standards.read(self.doc)["workset"]), ("1 view template set, 8 grids and levels moved to the workset " + OWN + ".", OWN), "the project remembers it")
        self.assertEqual(self.doc.steps, ["Show BIMxBert Grids & Levels Only"])

    def test_only_grids(self) -> None:
        self.run_it(levels=False, move=True)
        self.assertEqual((self.hides(), self.doc.stray.workset), (["MEP: 1", "MEP: A"], 2))

    def test_a_filter_of_that_name_is_changed(self) -> None:
        self.run_it()
        first = self.filters()[0].Id
        self.window = self.script.OwnGridsWindow(self.doc)
        self.run_it("Ceiling Plan", workset="Shell", levels=False, filter=FILTER.upper())
        self.assertEqual(([each.Id for each in self.filters()], self.filters()[0].rule, self.filters()[0].kinds), ([first], 1, [revit_datums.GRIDS]))
        self.assertEqual(self.hides(), self.hides("Ceiling Plan"))

    def test_one_that_shows_what_it_finds(self) -> None:
        self.run_it()
        template = self.doc.templates["Finish Plan"]
        template.filters = {self.filters()[0].Id: True}
        self.window = self.script.OwnGridsWindow(self.doc)
        self.assertFalse(self.window.plan(self.choices())["templates"][2]["has"])
        self.run_it()
        self.assertEqual(list(template.filters.values()), [False])

    def test_a_grid_that_revit_keeps_where_it_is(self) -> None:
        self.doc.stray.in_group = True
        done = self.run_it(workset=OWN, make=True, move=True)
        self.assertEqual((done["sentence"], done["notes"]), ("1 view template set, 7 grids and levels moved to the workset " + OWN + ".", ["One is still on another workset, so it is hidden, too: 9."]))
        Grid(self.doc, "8").in_group = True
        self.window = self.script.OwnGridsWindow(self.doc)
        self.assertEqual(self.run_it(workset=OWN, move=True)["notes"], ["2 are still on another workset, so they are hidden, too: 8, 9."])
        self.doc.stray.in_group, self.doc.stray.stays = False, True
        self.window = self.script.OwnGridsWindow(self.doc)
        self.assertEqual(self.run_it(workset=OWN, move=True)["notes"], ["2 are still on another workset, so they are hidden, too: 8, 9."])

    def test_a_detached_project(self) -> None:
        """It has worksets, and no central model to ask."""
        self.doc.IsDetached, self.doc.answers = True, False
        self.assertEqual(self.run_it(workset=OWN, make=True, move=True)["sentence"], "1 view template set, 8 grids and levels moved to the workset " + OWN + ".")

    def test_when_the_project_cant_remember_the_workset(self) -> None:
        self.script.standards.write(self.doc, dict(self.script.standards.FIRM, finish_name="{floor} FIN"), [])
        record = self.doc.stored[0]
        self.doc.held = {record.Id: "jdoe"}
        done = self.run_it(workset="Shell")
        self.assertEqual((done["sentence"], done["notes"]), ("1 view template set.", ["This project won't remember the workset Shell for other tools. jdoe is changing the names for this project. Ask them to synchronize, then try again."]))
        self.doc.held, entity = {}, next(iter(record.entities.values()))
        entity.values["text"] = "?"
        self.window = self.script.OwnGridsWindow(self.doc)
        self.assertRegex(self.run_it(workset="Shell")["notes"][0], "for other tools. This project has names of its own, but they can't be read")
        self.assertEqual(entity.values["text"], "?")

    def test_a_template_that_leaves_filters_to_its_views(self) -> None:
        self.assertEqual(self.run_it("Working", "Finish Plan")["notes"], ["This view template doesn't say which filters a view has, so nothing changes in its views: Working."])

    def test_what_somebody_else_has(self) -> None:
        self.doc.held = {self.doc.templates["Elevation"].Id: "jdoe", self.doc.stray.Id: "asmith"}
        done = self.run_it("Elevation", "Finish Plan", move=True)
        self.assertEqual((done["sentence"], done["failed"], done["notes"]), ("1 view template set.", [{"name": "Elevation", "why": "jdoe is editing it."}], ["One is still on another workset, so it is hidden, too: 9."]))
        self.window = self.script.OwnGridsWindow(self.doc)
        choices = self.choices("Elevation")
        self.window.plan(choices)
        self.assertEqual(self.window.execute(choices), {"why": "No view template could be changed, so nothing was. Elevation: jdoe is editing it."})
        self.doc.held = {self.filters()[0].Id: "jdoe"}
        self.assertEqual(self.window.execute(choices), {"why": "The view filter " + FILTER + " can't be changed now. jdoe is editing it."})
        self.doc.held, self.doc.newer = {}, {self.doc.templates["Elevation"].Id}
        self.assertRegex(self.window.execute(choices)["why"], "Reload Latest first")
        self.doc.answers = False
        self.assertRegex(self.window.execute(choices)["why"], "^The central model doesn't answer")

    def test_nothing_is_left_when_no_template_can_be_set(self) -> None:
        self.doc.held = {self.doc.templates["Elevation"].Id: "jdoe"}
        choices = self.choices("Elevation", workset=OWN, make=True, move=True)
        self.window.plan(choices)
        self.assertIn("why", self.window.execute(choices))
        self.assertEqual((self.filters(), sorted(each.Name for each in self.doc.worksets.values()), self.doc.stray.workset, self.doc.stored, self.doc.steps), ([], ["Shared Levels and Grids", "Shell"], 1, [], []))

    def test_a_workset_that_revit_refuses(self) -> None:
        choices = self.choices(workset=OWN, make=True, move=True)
        self.window.plan(choices)
        with mock.patch.object(self.script.writer.DB.Workset, "Create", mock.Mock(side_effect=revit_datums.Refusal("The name is in use."))):
            self.assertEqual(self.window.execute(choices), {"why": "Revit refused it: The name is in use."})
        self.assertEqual((self.filters(), self.doc.steps), ([], []))

    def test_a_template_that_revit_refuses(self) -> None:
        with mock.patch.object(self.script.writer, "_hide", lambda view, key, real=self.script.writer._hide: real(view, key) if view.Name != "Elevation" else view.AddFilter(key) or view.AddFilter(key)):
            done = self.run_it("Elevation", "Finish Plan")
        self.assertEqual((done["failed"], self.doc.templates["Elevation"].filters), ([{"name": "Elevation", "why": "The filter is already applied."}], {}))

    def test_when_revit_doesnt_say_that_all_is_taken_back(self) -> None:
        choices = self.choices("Elevation", "Finish Plan")
        self.window.plan(choices)
        with mock.patch.object(self.script.writer, "_hide", mock.Mock(side_effect=self.script.writer.Unsure("Look at the project."))):
            self.assertEqual(self.window.execute(choices), {"why": "Look at the project."})

    def test_only_what_the_page_has_shown_is_done(self) -> None:
        self.assertIn("plan", self.window.execute(self.choices()), "it has shown nothing yet")
        for change in (lambda: Grid(self.doc, "10"), lambda: setattr(self.doc.templates["Finish Plan"], "controls", False), lambda: self.doc.templates.update(New=revit_datums.Template(self.doc, "New"))):
            self.window.plan(self.choices(move=True))
            change()
            self.assertIn("plan", self.window.execute(self.choices(move=True)))
        self.assertIn("plan", self.window.execute(self.choices()), "nor other choices")
        self.assertIn("plan", self.window.execute(self.choices("Elevation")), "also when they make no difference to what is shown")
        self.assertEqual(self.window.plan({**self.choices(), "templates": [self.doc.plan.Id.Value, 5, None]})["problem"], "Choose at least one view template.", "only view templates count")
        self.window.plan(self.choices())
        self.assertIn("done", self.window.execute(self.choices()))
        for call in (self.window.plan, self.window.execute, self.window.init_data):
            with self.assertRaisesRegex(ValueError, "done already"):
                call()
        self.doc.IsValidObject = False
        with self.assertRaisesRegex(ValueError, "closed"):
            self.window.plan()


if __name__ == "__main__":
    unittest.main()
