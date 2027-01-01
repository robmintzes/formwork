# SPDX-License-Identifier: MIT
"""Show Own Grids & Levels Only: the generated Python on a stand-in for Revit, in which a filter goes by the name of a workset, as it was found in Revit."""

from __future__ import annotations

import unittest
from unittest import mock

from formwork_engine.adapters.own_grids import for_firm
from tests.support import own_grids, revit_datums
from tests.support.revit_datums import Chain, Filter, Grid, Level, Selection, Template, Workset, hidden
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
        self.assertEqual(self.window.init_data()["workset"], OWN.upper(), "one of our own comes before the firm's usual one")
        self.doc.worksets[2].Name = "Shared Levels and Grids"
        self.assertEqual(self.window.init_data()["workset"], OWN.upper(), "also when that one is there")
        self.doc.worksets[2].Name = "SHARED levels and grids"
        self.script.standards.write(self.doc, dict(self.script.standards.FIRM, workset="shell"), [])
        self.assertEqual(self.window.init_data()["workset"], "Shell", "and what this project has said before both")
        next(iter(self.doc.stored[0].entities.values())).values["text"] = "?"
        del self.doc.worksets[3]
        self.assertEqual(self.window.init_data()["workset"], "SHARED levels and grids")
        self.assertRegex(self.window.init_data()["trouble"], "can't be read")

    def test_links_are_looked_at_once(self) -> None:
        """A model can be linked here and come along with another one, and one of its two places can be closed."""
        revit_datums.Link(self.doc, self.doc.mep.source)
        revit_datums.Link(self.doc, None, self.doc.arch.kind)
        data = self.script.OwnGridsWindow(self.doc).init_data()
        self.assertEqual(([each["link"] for each in data["links"]], data["unloaded"]), (["ARCH", "MEP"], 1))

    def test_a_grid_of_several_segments_is_one(self) -> None:
        for each in Chain(self.doc, "C", 3).segments:
            each.workset = 2
        self.assertEqual(self.window.init_data()["worksets"][0]["grids"], 6)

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
        self.assertEqual(found["left"], {"grids": 1, "levels": 0}, "and the one that wouldn't")
        found = self.plan(levels=False, move=True)
        self.assertEqual(found["left"], {"grids": 0, "levels": 0})
        self.assertEqual((found["ours"], found["moves"], found["same"]), ({"grids": 6, "levels": 0}, {"grids": 1, "levels": 0}, [{"link": "ARCH", "grids": 7, "levels": 0}]))
        found = self.plan(workset=OWN, make=True)
        self.assertEqual((found["ours"], found["same"], found["ready"]), ({"grids": 0, "levels": 0}, [], False), "nothing is on a new workset yet")
        found = self.plan(workset=OWN, make=True, move=True)
        self.assertEqual((found["ours"], found["moves"]), ({"grids": 6, "levels": 2}, {"grids": 6, "levels": 2}))

    def test_what_is_in_the_way(self) -> None:
        self.doc.changing += 1
        Filter.Create(self.doc, "Walls", [revit_datums.ElementId(-2000011), revit_datums.ElementId(revit_datums.GRIDS)], None)
        self.doc.changing -= 1
        Selection(self.doc, "Picked")
        for more, why in (({"grids": False, "levels": False}, "Choose grids, levels or both."), ({"workset": ""}, "Choose the workset that has our grids and levels."), ({"workset": " ", "make": True}, "Name the new workset."),
                          ({"workset": "shell", "make": True}, "There is a workset Shell already. Choose it instead."), ({"workset": "A:B", "make": True}, "Revit doesn't allow this in a name: :"), ({"workset": "Gone"}, "The workset Gone isn't there anymore."),
                          ({"filter": "a|b"}, "The name of the view filter can't be used. Revit doesn't allow this in a name: |"), ({"templates": []}, "Choose at least one view template."),
                          ({"workset": OWN, "make": True}, "None of our grids and levels are on the workset " + OWN + ", so all would be hidden. Move them there, or choose another one."),
                          ({"workset": "Shell"}, "None of our levels are on the workset Shell, so all would be hidden. Move them there, or choose another one."),
                          ({"filter": "Walls"}, "There is a view filter Walls already, and it is for other things, too. Type another name under More."),
                          ({"filter": "picked"}, "Something else is called picked already, such as a saved selection. Type another name under More.")):
            found = self.plan(**more)
            self.assertEqual((found["problem"], found["ready"]), (why, False))
            self.assertIn("plan", self.window.execute(self.choices(**more)))
        self.doc.worksets[2].IsOpen = False
        self.assertEqual(self.plan()["problem"], "The workset Shared Levels and Grids is closed, so nobody sees what is on it. Open it first.")

    def test_a_grid_in_a_group(self) -> None:
        self.doc.stray.in_group = True
        self.assertEqual(self.plan(move=True)["problem"], "Revit keeps 9 on another workset, for example because of a group, and would hide it then. Take it out of the group first, or choose that workset.")
        Grid(self.doc, "8").in_group = True
        self.assertRegex(self.plan(move=True)["problem"], "^Revit keeps 8, 9 on another workset, .* would hide them then. Take them")
        self.assertEqual(self.plan()["problem"], "", "without moving, it is where it was")

    def test_what_the_project_remembers(self) -> None:
        """Where new levels go. An older filter can hide them everywhere else, so it only changes when the levels move."""
        for more, remembers in (({}, False), ({"move": True}, False), ({"workset": OWN, "make": True, "move": True}, True), ({"workset": "Shell", "levels": False}, False), ({"workset": "Shell", "move": True}, True),
                                ({"workset": OWN, "make": True, "move": True, "levels": False}, False)):
            self.assertEqual(self.plan(**more)["remembers"], remembers, more)

    def test_view_templates(self) -> None:
        found = self.plan()
        self.assertEqual([(each["name"], each["kind"], each["views"], each["has"], each["controls"]) for each in found["templates"]],
                         [("Ceiling Plan", "CeilingPlan", 0, False, True), ("Elevation", "Elevation", 0, False, True), ("Finish Plan", "FloorPlan", 2, False, True), ("Working", "FloorPlan", 0, False, False)], "one of a schedule takes no filters")
        self.doc.templates["Elevation"].knows = False
        self.assertFalse(self.plan()["templates"][1]["controls"], "one of a kind that has no such parameter")

    def test_a_view_template_that_somebody_has(self) -> None:
        """It is said before, and only the central model knows whether it is still so."""
        self.doc.held = {self.doc.templates["Elevation"].Id: "jdoe"}
        self.assertEqual([each["held"] for each in self.plan()["templates"]], ["", "jdoe", "", ""])
        self.doc.IsDetached = True
        self.assertEqual([each["held"] for each in self.plan()["templates"]], [""] * 4)

    def test_a_project_without_view_templates(self) -> None:
        for each in self.doc.templates.values():
            del self.doc.elements[each.Id]
        self.assertEqual(self.window.plan({**self.choices(), "templates": []})["problem"], "This project has no view templates to set. Make one in Revit, then run the tool again.")

    def test_another_filter_that_hides_ours(self) -> None:
        self.doc.changing += 1
        other = Filter.Create(self.doc, "Datums of MEP", [revit_datums.ElementId(revit_datums.GRIDS)], 1)
        self.doc.changing -= 1
        for name in ("Finish Plan", "Elevation", "Working"):
            self.doc.templates[name].filters = {other.Id: name == "Working"}
        self.doc.templates["Elevation"].off = {other.Id}
        self.assertEqual([each["also"] for each in self.plan()["templates"]], ["", "", "Datums of MEP", ""], "it shows what it finds in one, and is switched off in another")
        self.assertEqual([each["also"] for each in self.plan(workset="Shell", levels=False)["templates"]], [""] * 4, "ours are others then")
        self.assertEqual([each["also"] for each in self.plan(grids=False)["templates"]], [""] * 4, "it doesn't find levels")
        other.rule = None
        self.assertEqual(self.plan()["templates"][2]["also"], "Datums of MEP", "one without rules finds all")
        self.assertEqual(self.plan(workset=OWN, make=True, move=True)["templates"][2]["also"], "", "none is on a new workset yet")
        other.rule, other.only = 1, {"1", "2"}
        self.assertEqual(self.plan()["templates"][2]["also"], "", "two of five can be meant to be hidden")
        other.only = None
        self.assertEqual(self.plan(filter="Datums of MEP")["templates"][2]["also"], "", "it is the one that is going to be changed")
        Grid(self.doc, "C").workset = 2
        self.doc.elements[other.Id].rule = 1
        self.assertEqual(self.plan()["templates"][2]["also"], "Datums of MEP")

    def test_a_filter_that_is_there(self) -> None:
        self.assertEqual(self.plan()["filter"], {"name": FILTER, "there": False, "also": [], "drops": []})
        self.run_it("Finish Plan", "Ceiling Plan")
        self.window = self.script.OwnGridsWindow(self.doc)
        self.doc.plan.filters = {self.filters()[0].Id: False}
        Template(self.doc, "Dependent", template=False, primary=self.doc.plan).filters = self.doc.plan.filters
        Template(self.doc, "Free", template=False, of=self.doc.templates["Working"]).filters = self.doc.plan.filters
        found = self.plan()
        self.assertEqual((found["filter"], [each["name"] for each in found["templates"] if each["has"]]), ({"name": FILTER, "there": True, "also": [], "drops": []}, ["Ceiling Plan", "Finish Plan"]), "it is right as it is")
        self.assertEqual(self.plan(workset="Shell", move=True)["filter"]["also"], ["Ceiling Plan", "Free", "Level 1"], "those that have it from their template or from another view aren't counted again")
        self.assertEqual(self.plan(levels=False, filter=FILTER)["filter"]["drops"], ["levels"])
        self.doc.templates["Working"].filters = self.doc.plan.filters
        self.assertNotIn("Working", self.plan(levels=False, filter=FILTER)["filter"]["also"], "what it says of filters shows nowhere")
        self.doc.templates["Working"].filters = {}
        self.doc.templates["Finish Plan"].off = {self.filters()[0].Id}
        self.assertEqual([each["name"] for each in self.plan()["templates"] if each["has"]], ["Ceiling Plan"], "one that is switched off hides nothing")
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
        self.assertEqual(self.run_it("Ceiling Plan", workset="Shell", levels=False, filter=FILTER.upper())["notes"], [], "the project doesn't have to remember a workset for one filter")
        self.assertEqual(self.doc.stored, [])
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
        template.off = {self.filters()[0].Id}
        self.window = self.script.OwnGridsWindow(self.doc)
        self.assertNotIn("MEP: 1", self.hides())
        self.run_it()
        self.assertIn("MEP: 1", self.hides(), "also one that was switched off")

    def refused(self, **more) -> str:
        """What the window says when nothing was changed."""
        before = ([each.Id for each in self.filters()], sorted(each.Name for each in self.doc.worksets.values()), {name: dict(each.filters) for name, each in self.doc.templates.items()}, list(self.doc.stored), list(self.doc.steps))
        worksets = {key: each.workset for key, each in self.doc.elements.items()}
        choices = self.choices(**more)
        self.window.plan(choices)
        answer = self.window.execute(choices)
        self.assertEqual(list(answer), ["why"], answer)
        self.assertEqual(before, ([each.Id for each in self.filters()], sorted(each.Name for each in self.doc.worksets.values()), {name: dict(each.filters) for name, each in self.doc.templates.items()}, self.doc.stored, self.doc.steps))
        self.assertEqual(worksets, {key: each.workset for key, each in self.doc.elements.items()})
        return answer["why"]

    def test_all_move_or_none(self) -> None:
        """One that stays behind would be hidden in all the drawings."""
        self.doc.stray.stays = True
        self.assertEqual(self.refused(workset=OWN, make=True, move=True), "Revit keeps these on another workset, and they would be hidden then, so nothing was changed: 9.")
        self.doc.stray.stays = False
        self.doc.held = {self.doc.stray.Id: "asmith"}
        self.assertEqual(self.refused(move=True), "Nothing was changed. These can't be moved now, and would be hidden then. 9: asmith is editing it.")
        self.doc.held, self.doc.worksets[2].held = {}, "jdoe"
        self.assertRegex(self.refused(move=True), "^Revit keeps these on another workset")
        self.assertRegex(" ".join(self.script.logged), "9 stays on its workset: The workset is not editable.")

    def test_a_grid_of_several_segments(self) -> None:
        for says_it in (False, True):
            chain = Chain(self.doc, "C{:d}".format(says_it), 3, says_it)
            self.window = self.script.OwnGridsWindow(self.doc)
            self.assertEqual(self.window.plan(self.choices(move=True))["moves"]["grids"], 1 + (not says_it))
            self.assertRegex(self.run_it(move=True)["sentence"], "set, {}".format(("1" if says_it else "2") + " grid"))
            self.assertEqual({each.workset for each in chain.segments}, {2})

    def test_an_older_filter_that_would_hide_what_is_moved(self) -> None:
        """Both kinds first, and then only the grids, on a workset of our own: the filter of before finds them there."""
        self.run_it("Elevation", "Finish Plan")
        self.window = self.script.OwnGridsWindow(self.doc)
        why = self.refused(workset=OWN, make=True, move=True, levels=False)
        self.assertEqual(why, "The view filter " + FILTER + " would hide our own grids or levels after the move, in Elevation, Finish Plan. So nothing was changed. Take it off there, or type its name under More: then it is changed, too.")
        self.assertEqual(self.run_it(workset=OWN, make=True, move=True)["sentence"], "1 view template set, 8 grids and levels moved to the workset " + OWN + ".")
        self.assertFalse([each for each in self.hides("Elevation") if ":" not in each], "ours are all there")

    def test_an_older_filter_that_hides_them_already(self) -> None:
        self.doc.changing += 1
        other = Filter.Create(self.doc, "Neither", [revit_datums.ElementId(revit_datums.GRIDS)], 7)
        self.doc.changing -= 1
        self.doc.templates["Elevation"].filters = {other.Id: False}
        self.doc.templates["Ceiling Plan"].filters = {Selection(self.doc, "Picked").Id: False}
        self.assertEqual(self.run_it(move=True)["sentence"], "1 view template set, 1 grid or level moved to the workset Shared Levels and Grids.", "what it found before is nothing new")

    def test_a_view_that_doesnt_show_the_workset(self) -> None:
        """Grids there vanish from it, whatever the filters say."""
        view = Template(self.doc, "West", "Elevation", template=False)
        view.without = {2}
        self.doc.plan.without = {1, 2}
        self.assertEqual((self.window.plan(self.choices(move=True))["vanish"], self.window.plan(self.choices())["vanish"]), (["West"], []), "the other one doesn't show it now")
        self.assertIn("done", self.window.execute(self.choices()) if self.window.plan(self.choices()) else {})
        view.without = {3}
        self.window = self.script.OwnGridsWindow(self.doc)
        self.assertEqual(self.refused(workset=OWN, make=True, move=True),
                         "A new workset isn't shown in West, and our grids and levels would vanish there. So nothing was changed. Make the workset in Revit first, show it in these views, and choose it here.")
        self.window.plan(self.choices(move=True))
        view.without = {2}
        self.assertIn("plan", self.window.execute(self.choices(move=True)), "it is said before")

    def test_a_template_that_leaves_filters_to_its_views_is_in_nobodys_way(self) -> None:
        self.run_it("Working")
        self.window = self.script.OwnGridsWindow(self.doc)
        self.assertEqual(self.run_it(workset=OWN, make=True, move=True, levels=False)["sentence"], "1 view template set, 6 grids and levels moved to the workset " + OWN + ".")

    def test_a_filter_that_is_right_already(self) -> None:
        """Whoever has it: it stays as it is."""
        self.run_it()
        self.doc.held = {self.filters()[0].Id: "jdoe"}
        self.window = self.script.OwnGridsWindow(self.doc)
        self.assertEqual(self.run_it("Ceiling Plan")["sentence"], "1 view template set.")
        self.assertEqual(self.hides("Ceiling Plan"), self.hides())
        for shape in ("inverted", "equals", "two", "greater", "parameter", "text", "and"):
            self.filters()[0].shape = shape
            self.window = self.script.OwnGridsWindow(self.doc)
            self.assertRegex(self.refused(), "can't be changed now. jdoe is editing it.", shape)
        self.filters()[0].shape = "ours"
        self.assertRegex(self.refused(filter=FILTER, levels=False), "can't be changed now", "other kinds")
        self.assertRegex(self.refused(filter=FILTER, workset="Shell", levels=False), "can't be changed now", "another workset")

    def test_an_older_filter_that_is_switched_off(self) -> None:
        self.run_it("Elevation")
        self.doc.templates["Elevation"].off = {self.filters()[0].Id}
        self.window = self.script.OwnGridsWindow(self.doc)
        self.assertEqual(self.run_it(workset=OWN, make=True, move=True, levels=False)["failed"], [], "it hides nothing now")

    def test_a_project_without_levels(self) -> None:
        for key in [key for key, each in self.doc.elements.items() if isinstance(each, Level)]:
            del self.doc.elements[key]
        self.assertTrue(self.window.plan(self.choices())["ready"])

    def test_a_detached_project(self) -> None:
        """It has worksets, and no central model to ask."""
        self.doc.IsDetached, self.doc.answers = True, False
        self.assertEqual(self.run_it(workset=OWN, make=True, move=True)["sentence"], "1 view template set, 8 grids and levels moved to the workset " + OWN + ".")

    def test_when_the_project_cant_remember_the_workset(self) -> None:
        self.script.standards.write(self.doc, dict(self.script.standards.FIRM, finish_name="{floor} FIN"), [])
        record = self.doc.stored[0]
        self.doc.held = {record.Id: "jdoe"}
        done = self.run_it(workset="Shell", move=True)
        self.assertEqual((done["sentence"], done["notes"]), ("1 view template set, 7 grids and levels moved to the workset Shell.", ["This project won't remember the workset Shell for other tools. jdoe is changing the names for this project. Ask them to synchronize, then try again."]))
        self.doc.held, entity = {}, next(iter(record.entities.values()))
        entity.values["text"] = "?"
        self.window = self.script.OwnGridsWindow(self.doc)
        self.doc.level("Level 1").workset = 2
        self.assertRegex(self.run_it(workset="Shell", move=True)["notes"][0], "for other tools. This project has names of its own, but they can't be read")
        self.assertEqual(entity.values["text"], "?")

    def test_a_template_that_leaves_filters_to_its_views(self) -> None:
        self.assertEqual(self.run_it("Working", "Finish Plan")["notes"], ["Working doesn't control filters, so its views won't change."])

    def test_what_somebody_else_has(self) -> None:
        self.doc.held = {self.doc.templates["Elevation"].Id: "jdoe"}
        done = self.run_it("Elevation", "Finish Plan")
        self.assertEqual((done["sentence"], done["failed"], done["notes"]), ("1 view template set.", [{"name": "Elevation", "why": "jdoe is editing it."}], []))
        self.window = self.script.OwnGridsWindow(self.doc)
        choices = self.choices("Elevation")
        self.window.plan(choices)
        self.assertEqual(self.window.execute(choices), {"why": "No view template could be changed, so nothing was. Elevation: jdoe is editing it."})
        self.doc.held = {self.filters()[0].Id: "jdoe"}
        wider = self.choices("Elevation", workset="Shell", move=True)
        self.window.plan(wider)
        self.assertEqual(self.window.execute(wider), {"why": "The view filter " + FILTER + " can't be changed now. jdoe is editing it."})
        self.window.plan(choices)
        self.doc.held, self.doc.newer = {}, {self.doc.templates["Elevation"].Id}
        self.assertRegex(self.window.execute(choices)["why"], "Reload Latest first")
        self.doc.answers = False
        self.assertRegex(self.window.execute(choices)["why"], "^The central model doesn't answer")

    def test_a_template_that_has_it_already_isnt_borrowed(self) -> None:
        """It changes with the filter, whoever has the view template."""
        self.run_it()
        self.window = self.script.OwnGridsWindow(self.doc)
        self.doc.held = {self.doc.templates["Finish Plan"].Id: "bob"}
        self.assertEqual(self.window.plan(self.choices())["templates"][2]["held"], "", "it doesn't matter who has it")
        done = self.run_it("Finish Plan", "Ceiling Plan", workset="Shell", levels=False, filter=FILTER)
        self.assertEqual((done["sentence"], done["failed"], self.hides()), ("2 view templates set.", [], self.hides("Ceiling Plan")))

    def test_nothing_is_borrowed_for_nothing(self) -> None:
        asked, real = [], self.script.writer.borrow
        self.doc.held = {self.doc.templates["Elevation"].Id: "jdoe"}
        choices = self.choices("Elevation", move=True)
        self.window.plan(choices)
        with mock.patch.object(self.script.writer, "borrow", lambda doc, ids: asked.append(ids) or real(doc, ids)):
            self.assertIn("why", self.window.execute(choices))
        self.assertEqual(asked, [{self.doc.templates["Elevation"].Id.Value}], "the grids aren't, when no view template can be set")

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
        self.window = self.script.OwnGridsWindow(self.doc)
        with mock.patch.object(self.script.writer, "_hide", mock.Mock(side_effect=self.script.Refused("No."))):
            self.assertEqual(self.refused(templates=[self.doc.templates["Elevation"].Id.Value]), "No view template could be changed, so nothing was. Elevation: No.")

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
        self.window.plan(self.choices(workset="Shell", move=True))
        self.script.standards.write(self.doc, dict(self.script.standards.FIRM, workset="Shell"), [])
        self.assertIn("plan", self.window.execute(self.choices(workset="Shell", move=True)), "the project would have remembered it before")
        self.window.plan(self.choices())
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
