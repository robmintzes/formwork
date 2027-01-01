# SPDX-License-Identifier: MIT
"""Level tools: whole runs of the generated Python, on a stand-in for Revit."""

from __future__ import annotations

import unittest
from unittest import mock

from tests.support import level_tools, revit_levels
from tests.support.revit_levels import Level, Refusal, View, XYZ, reference
from tests.test_tool_ports import profile

THIRD = 1 / 3
OFFSET = {"distance": {"parameter": "Finish Floor Offset"}}
GONE = "It isn't there anymore, or its linked model isn't loaded."


class LevelsCase(unittest.TestCase):
    SHARED = False

    def setUp(self) -> None:
        self.doc, self.alerts = revit_levels.tower(self.SHARED), []
        opened = level_tools.loaded(profile("bimxbert"), self.doc, self.alerts)
        self.tool = opened.__enter__()
        self.addCleanup(opened.__exit__, None, None, None)
        self.before = self.doc.levels()

    def open(self, mode: str, *names: str, linked: tuple[str, ...] = ()):
        references = [reference(self.doc.level(name)) for name in names] + [reference(self.doc.arch, self.doc.arch.source.level(name)) for name in linked]
        self.window = self.tool.LevelsWindow(self.tool.uidoc, mode, self.tool.reader.picked_of(self.doc, references))
        self.window.init_data()
        return self.window

    def run_it(self, mode: str, *names: str, linked: tuple[str, ...] = (), **choices) -> dict:
        """What the page does: it shows the plan, and then has just that done."""
        window, choices = self.open(mode, *names, linked=linked), {**OFFSET, **choices}
        window.plan(choices)
        answer = window.execute(choices)
        self.assertIn("done", answer, answer)
        return answer["done"]

    def new(self) -> dict[str, float]:
        return {name: z for name, z in self.doc.levels().items() if name not in self.before}

    def kinds(self) -> list[str]:
        return [each.Name for each in self.doc.elements.values() if isinstance(each, revit_levels.LevelType)]

    def head(self, name: str) -> str:
        return self.doc.GetElement(self.doc.level(name).kind).Name


class FinishTests(LevelsCase):
    def test_slab_levels_get_their_names_and_finish_levels(self) -> None:
        done = self.run_it("finish", "Level 1", "Level 2")
        self.assertEqual(self.new(), {"Level 1 TOS": 0.0, "Level 1 FFL": round(THIRD, 6), "Level 2 TOS": 14.0, "Level 2 FFL": round(14 + THIRD, 6)})
        self.assertEqual([self.head(name) for name in ("Level 2 TOS", "Level 2 FFL")], ["TOS Head", "AFF Head"])
        self.assertEqual((done["sentence"], done["failed"]), ("2 levels renamed, 2 made.", []))
        self.assertEqual(self.doc.steps, ["Add Finish Levels"], "one step in Undo")
        self.assertEqual([[level.Name for level in dimension.both] for dimension in self.doc.offset.labels], [["Level 1 FFL", "Level 1 TOS"], ["Level 2 FFL", "Level 2 TOS"]], "tied by the global parameter")

    def test_the_page_hears_before_what_will_happen(self) -> None:
        found = self.open("finish", "Level 1", "Level 3 TOS", linked=("LEVEL 10",)).plan(OFFSET)
        self.assertEqual([(row["from"], row["linked"], row["to"], row["other"], row["what"], row["height"], row["state"]) for row in found["rows"]], [
            ("Level 1", False, "Level 1 TOS", "Level 1 FFL", "new", "0' - 4\"", "change"), ("Level 3 TOS", False, "Level 3 TOS", "Level 3 FFL", "there", "26' - 4\"", "same"),
            ("LEVEL 10", True, "LEVEL 10 TOS", "LEVEL 10 FFL", "new", "110' - 4\"", "change")])
        self.assertEqual((found["distance"], found["ready"], found["unmonitored"], found["views"], found["heads"], found["problem"]), ("0' - 4\"", True, True, 1, [], ""))
        self.assertEqual(self.doc.levels(), self.before)

    def test_a_linked_level_that_one_here_stands_for(self) -> None:
        window = self.open("finish", linked=("LEVEL 2",))
        found = window.plan(OFFSET)
        self.assertEqual((found["rows"][0]["from"], found["rows"][0]["notes"], found["unmonitored"]), ("Level 2", ["LEVEL 2 in the linked model is Level 2 here."], False))
        window.execute(OFFSET)
        self.assertEqual(sorted(self.new()), ["Level 2 FFL", "Level 2 TOS"])

    def test_a_linked_level_with_the_other_word(self) -> None:
        """A level here can monitor it at the same height, and would get the wrong name."""
        self.doc.arch.source.level("LEVEL 2")._name = "LEVEL 2 FFL"
        window = self.open("finish", linked=("LEVEL 2 FFL",))
        self.assertEqual([(row["state"], row["why"]) for row in window.plan(OFFSET)["rows"]], [("skip", "By its name this is a finish level, and not a slab level.")])
        self.assertIn("plan", window.execute(OFFSET))
        self.assertEqual(self.doc.levels(), self.before)

    def test_the_new_one_has_the_architects_extents(self) -> None:
        """The level here can be cut short in this view."""
        self.run_it("finish", "Level 2")
        self.assertEqual((self.doc.level("Level 2 TOS").extent, self.doc.level("Level 2 FFL").extent), (100.0, 200.0))
        self.assertNotIn("8mm Head", self.kinds(), "the architect's head doesn't stay")

    def test_a_linked_level_gets_a_copy_here(self) -> None:
        done = self.run_it("finish", linked=("LEVEL 10", "ROOF"))
        self.assertEqual(self.new(), {"LEVEL 10 TOS": 110.0, "LEVEL 10 FFL": round(110 + THIRD, 6), "ROOF TOS": 122.0, "ROOF FFL": round(122 + THIRD, 6)})
        self.assertEqual((done["sentence"], done["notes"]), ("4 new levels made.", []))
        self.assertFalse(any(self.doc.level(name).monitors for name in self.new()))

    def test_the_other_level_gets_another_name(self) -> None:
        self.doc.level("Level 3 FFL")._name = "LEVEL 3 F.F.L."
        found = self.open("finish", "Level 3 TOS", "LEVEL 3 F.F.L.").plan(OFFSET)
        self.assertEqual([(row["from"], row["other_from"], row["other"], row["what"], row["state"], row["notes"]) for row in found["rows"]],
                         [("Level 3 TOS", "LEVEL 3 F.F.L.", "Level 3 FFL", "renamed", "change", ["LEVEL 3 F.F.L. was selected, too. It is the finish level of this floor."])])
        self.assertEqual(self.window.execute(OFFSET)["done"]["sentence"], "1 level renamed.")
        self.assertEqual(self.doc.levels(), self.before)

    def test_heads_go_by_where_each_level_measures_from(self) -> None:
        self.doc.level("Level 3 TOS").kind = self.doc.heads["TOS Head - Survey"].Id
        found = self.open("finish", "Level 2", "Level 3 TOS").plan(OFFSET)
        self.assertEqual(([row["state"] for row in found["rows"]], found["heads"]), (["change", "same"], []), "the third has the right one already")
        self.window.execute(OFFSET)
        self.assertEqual([self.head(name) for name in ("Level 2 TOS", "Level 3 TOS", "Level 3 FFL")], ["TOS Head", "TOS Head - Survey", "AFF Head"])
        self.doc.level("Penthouse").kind = self.doc.heads["TOS Head - Survey"].Id
        done = self.run_it("finish", "Penthouse")
        self.assertEqual((self.head("Penthouse TOS"), self.head("Penthouse FFL"), done["notes"]), ("TOS Head - Survey", "TOS Head - Survey", []), "no finish head measures from there, so the new one shows its numbers as the slab does")
        self.assertEqual(self.open("finish", "Penthouse TOS").plan(OFFSET)["heads"], ["The level head AFF Head measures from another point, so it isn't used."])

    def test_a_linked_level_that_measures_from_another_point(self) -> None:
        self.doc.arch.source.elements[self.doc.arch.source.level("ROOF").kind].base = 2
        self.run_it("finish", linked=("ROOF",))
        self.assertEqual([self.head(name) for name in ("ROOF TOS", "ROOF FFL")], ["8mm Head", "AFF Head"], "two slab heads, and none that measures from there")
        del self.doc.elements[self.doc.heads["TOS Head - Survey"].Id]
        self.run_it("finish", linked=("LEVEL 10",))
        self.assertEqual([self.head(name) for name in ("LEVEL 10 TOS", "LEVEL 10 FFL")], ["TOS Head", "AFF Head"], "the firm's, when there is just one: these levels have shown no number here yet")

    def test_a_linked_slab_below_a_finish_that_is_here(self) -> None:
        """Only one of the two is new, and they belong together all the same."""
        Level(self.doc, "LEVEL 10 FFL", 110 + THIRD, self.doc.heads["AFF Head"])
        found = self.open("finish", linked=("LEVEL 10",)).plan(OFFSET)
        self.assertEqual((found["rows"][0]["what"], found["loose"], found["unmonitored"]), ("there", ["LEVEL 10 FFL"], True))
        self.window.execute(OFFSET)
        self.assertEqual([[level.Name for level in dimension.both] for dimension in self.doc.offset.labels], [["LEVEL 10 FFL", "LEVEL 10 TOS"]])
        self.doc.level("LEVEL 10 FFL").Pinned = True
        self.before = self.doc.levels()
        Level(self.doc, "ROOF FFL", 122 + THIRD + 0.0005, self.doc.heads["AFF Head"]).Pinned = True
        self.assertFalse(self.open("finish", linked=("ROOF",)).plan(OFFSET)["loose"])
        done = self.window.execute(OFFSET)["done"]
        self.assertEqual(done["notes"], ["ROOF FFL and ROOF TOS aren't tied to each other: they aren't exactly as far apart as Finish Floor Offset says."])
        self.assertEqual(len(self.doc.offset.labels), 1)

    def test_a_linked_finish_above_a_slab_that_is_here(self) -> None:
        Level(self.doc, "ROOF TOS", 122 - THIRD, self.doc.heads["TOS Head"])
        self.run_it("slab", linked=("ROOF",))
        self.assertEqual([[level.Name for level in dimension.both] for dimension in self.doc.offset.labels], [["ROOF FFL", "ROOF TOS"]])

    def test_the_engineers_way_to_write_it(self) -> None:
        """The word can come first."""
        self.open("slab", "Level 2")
        self.window.picked = self.tool.reader.picked_of(self.doc, [reference(self.doc.mep, self.doc.mep.source.level("T.O.S. 2"))])
        self.assertEqual(self.window.plan(OFFSET)["rows"][0]["why"], "By its name this is a slab level, and not a finish level.")

    def test_only_the_heads(self) -> None:
        self.doc.level("Level 3 TOS").kind = self.doc.heads["Circle Head"].Id
        self.assertEqual(self.run_it("finish", "Level 3 TOS")["sentence"], "The heads are set.")
        self.assertEqual(self.doc.offset.labels, [], "two that were there before aren't tied: they may be already")
        self.assertEqual(self.head("Level 3 TOS"), "TOS Head")

    def test_a_head_that_isnt_there(self) -> None:
        for name in ("AFF Head", "TOS Head", "TOS Head - Survey"):
            del self.doc.elements[self.doc.heads[name].Id]
        found = self.open("finish", "Level 2").plan(OFFSET)
        self.assertEqual(found["heads"], ["This project has no level head with TOS or AFF in its name, so the levels keep the heads that they have."])
        self.window.execute(OFFSET)
        self.assertEqual((self.head("Level 2 TOS"), self.head("Level 2 FFL")), ("Circle Head", "Circle Head"), "a new one is like the one it was made for")
        self.assertNotIn("8mm Head", self.kinds())
        done = self.run_it("finish", linked=("ROOF",))
        self.assertEqual((self.head("ROOF TOS"), self.head("ROOF FFL"), done["notes"]), ("8mm Head", "8mm Head", ["The level head 8mm Head came along from the linked model."]))

    def test_a_head_that_more_hangs_on(self) -> None:
        """It is only taken out again when nothing else goes with it."""
        real = revit_levels.LevelType.__init__

        def with_more(kind, doc, name, base=0):
            real(kind, doc, name, base)
            revit_levels.Element(doc, "More").hangs_on = kind.Id
        with mock.patch.object(revit_levels.LevelType, "__init__", with_more):
            done = self.run_it("finish", "Level 2")
        self.assertIn("The level head 8mm Head came along from the linked model.", done["notes"])
        self.assertIn("More", [each.Name for each in self.doc.elements.values()])
        self.assertIn("8mm Head", self.kinds())

    def test_revit_keeps_the_head(self) -> None:
        with mock.patch.object(revit_levels.Document, "Delete", mock.Mock(side_effect=Refusal("No."))):
            done = self.run_it("finish", "Level 1", "Level 2")
        self.assertEqual((done["sentence"], done["notes"].count("The level head 8mm Head came along from the linked model.")), ("2 levels renamed, 2 made.", 1), "it costs no floor")

    def test_plan_views_are_renamed_when_asked_to(self) -> None:
        self.assertEqual(self.run_it("finish", "Level 2", views=True)["sentence"], "1 level renamed, 1 made, 2 plan views renamed.")
        self.assertEqual(sorted((each.Name, each.ViewType) for each in self.doc.elements.values() if isinstance(each, revit_levels.ViewPlan)),
                         [("Finish Plan", "FloorPlan"), ("Level 1", "FloorPlan"), ("Level 2 TOS", "CeilingPlan"), ("Level 2 TOS", "FloorPlan")])
        self.assertEqual(self.doc.steps, ["Add Finish Levels"])
        revit_levels.ViewPlan(self.doc, "Penthouse", "FloorPlan", self.doc.level("Penthouse"), template=True)
        revit_levels.ViewPlan(self.doc, "Areas", "AreaPlan", self.doc.level("Penthouse"), template=True)
        revit_levels.ViewPlan(self.doc, "Penthouse", "CeilingPlan", self.doc.level("Penthouse"), primary=self.doc.section)
        self.assertEqual(self.open("finish", "Penthouse").plan(OFFSET)["views"], 0, "a template, and one that depends on another")
        self.run_it("finish", "Level 1")
        self.assertIn("Level 1", [each.Name for each in self.doc.elements.values() if isinstance(each, revit_levels.ViewPlan)])

    def test_a_floor_that_revit_refuses_costs_the_others_nothing(self) -> None:
        window = self.open("finish", "Level 1", "Level 2")
        window.plan(OFFSET)
        real = self.tool.writer._copy_linked

        def refuse(doc, linked, up, name, done):
            if name == "Level 1 FFL":
                raise self.tool.Refused("Revit says no.")
            return real(doc, linked, up, name, done)
        with mock.patch.object(self.tool.writer, "_copy_linked", refuse):
            done = window.execute(OFFSET)["done"]
        self.assertEqual((done["sentence"], done["failed"]), ("1 level renamed, 1 made.", [{"name": "Level 1", "why": "Revit says no."}]))
        self.assertEqual(sorted(self.new()), ["Level 2 FFL", "Level 2 TOS"], "and the one that failed is as it was")

    def test_a_name_that_revit_refuses(self) -> None:
        self.doc.refuses_name = "Level 1 FFL"
        done = self.run_it("finish", "Level 1", "Level 2", views=True)
        self.assertEqual((done["failed"], sorted(self.new())), ([{"name": "Level 1", "why": "This name is reserved."}], ["Level 2 FFL", "Level 2 TOS"]))
        self.assertIn("Level 1", [each.Name for each in self.doc.elements.values() if isinstance(each, revit_levels.ViewPlan)])
        choices = {**OFFSET, "floor": "Level 1", "height": "20'"}
        self.doc.level("Level 1")._name = "Ground"
        window = self.open("pair", "Level 2 TOS")
        window.plan(choices)
        before = self.doc.levels()
        self.assertEqual((window.execute(choices), self.doc.levels()), ({"why": "Revit refused it: This name is reserved."}, before))

    def test_nothing_is_left_when_all_fail(self) -> None:
        window = self.open("finish", "Level 1", "Level 2")
        window.plan(OFFSET)
        with mock.patch.object(self.tool.writer, "_floor", mock.Mock(side_effect=self.tool.Refused("Revit says no."))):
            self.assertEqual(window.execute(OFFSET), {"why": "Revit says no."})
        self.assertEqual((self.doc.levels(), self.doc.steps), (self.before, []))
        self.assertIn("done", window.execute(OFFSET), "it can be tried again")

    def test_when_revit_doesnt_say_that_all_is_taken_back(self) -> None:
        window = self.open("finish", "Level 1", "Level 2")
        window.plan(OFFSET)
        tries = []

        def unsure(*args, **more):
            tries.append(1)
            raise self.tool.writer.Unsure("Look at the project.")
        with mock.patch.object(self.tool.writer, "in_transaction", unsure):
            self.assertEqual((window.execute(OFFSET), len(tries)), ({"why": "Look at the project."}, 1), "no other floor is tried then")

    def test_a_level_that_changes_at_that_very_moment(self) -> None:
        window = self.open("finish", "Level 2")
        window.plan(OFFSET)
        with mock.patch.object(self.tool.writer, "borrow", lambda doc, ids: setattr(doc.level("Level 2"), "_name", "Level 2A") or {}):
            self.assertEqual(window.execute(OFFSET), {"why": "Level 2 has changed since the window looked."})

    def test_a_level_never_moves(self) -> None:
        """The label of a dimension moves what is tied to it when the distance is another one."""
        window = self.open("finish", "Level 2")
        window.plan(OFFSET)
        real = revit_levels.GlobalParameter.LabelDimension

        def lower(parameter, key):
            real(parameter, key)
            self.doc.GetElement(key).both[1].ProjectElevation -= 0.01
        with mock.patch.object(revit_levels.GlobalParameter, "LabelDimension", lower):
            self.assertEqual(window.execute(OFFSET), {"why": "Level 2 TOS would not be at the height that it should have."})
        self.assertEqual(self.doc.levels(), self.before)
        penthouse, why = self.doc.level("Penthouse"), "Penthouse was there before, and would have been moved or cut off from what it monitors. So nothing was changed."
        for mode, names, choices in (("finish", ("Level 2", "Penthouse"), OFFSET), ("finish", ("Level 2",), OFFSET), ("slab", ("Level 2",), OFFSET), ("pair", ("Level 2",), {**OFFSET, "floor": "Level 4", "height": "20'"})):
            window = self.open(mode, *names)
            window.plan(choices)
            with mock.patch.object(self.tool.writer, "_put_away_heads", lambda doc, name, done: setattr(penthouse, "ProjectElevation", 61.0)):
                self.assertEqual(window.execute(choices), {"why": why})
            self.assertEqual(self.doc.levels(), self.before, "also one that nobody has picked")

    def test_a_new_level_that_moves_costs_its_floor(self) -> None:
        real = revit_levels.GlobalParameter.LabelDimension

        def upper(parameter, key):
            real(parameter, key)
            self.doc.GetElement(key).both[0].ProjectElevation += 0.01 * (self.doc.GetElement(key).both[0].Name == "Level 1 FFL")
        with mock.patch.object(revit_levels.GlobalParameter, "LabelDimension", upper):
            done = self.run_it("finish", "Level 1", "Penthouse")
        self.assertEqual((done["sentence"], done["failed"]), ("1 level renamed, 1 made.", [{"name": "Level 1", "why": "Level 1 FFL would not be at the height that it should have."}]))

    def test_a_level_goes_on_monitoring(self) -> None:
        window = self.open("finish", "Level 2")
        window.plan(OFFSET)
        with mock.patch.object(self.tool.writer, "_give_head", lambda level, kind: level.monitors.clear()):
            self.assertRegex(window.execute(OFFSET)["why"], "^Level 2 was there before")
        self.assertTrue(self.doc.level("Level 2").monitors)

    def test_a_new_level_that_moves_at_the_end(self) -> None:
        window = self.open("finish", "Level 2")
        window.plan(OFFSET)
        with mock.patch.object(self.tool.writer, "_put_away_heads", lambda doc, name, done: setattr(doc.level("Level 2 FFL"), "ProjectElevation", 15.0)):
            self.assertEqual(window.execute(OFFSET), {"why": "A new level would not be at the height that it should have. So nothing was changed."})
        self.assertEqual(self.doc.levels(), self.before)

    def test_levels_that_arent_pinned(self) -> None:
        """What is tied can move when the parameter changes, and only Revit knows which one."""
        window = self.open("finish", "Level 2")
        self.assertEqual([window.plan({"distance": each})["loose"] for each in ({"parameter": "Finish Floor Offset"}, {"typed": "4\""})], [["Level 2"], []], "a typed distance ties nothing")
        self.doc.level("Level 2").Pinned = True
        self.assertFalse(window.plan(OFFSET)["loose"])
        self.assertFalse(self.open("finish", "Level 3 TOS", linked=("ROOF",)).plan(OFFSET)["loose"], "one is paired already, and both of the other floor are new")
        self.assertEqual(self.open("finish", "Level 3 FFL", "Penthouse").plan(OFFSET)["loose"], ["Penthouse"], "nothing is done for one")
        self.assertEqual(self.run_it("finish", "Penthouse")["notes"], [], "it has been said")

    def test_without_a_place_for_the_dimension(self) -> None:
        self.doc.level("Level 2").extent = None
        self.doc.arch.source.level("LEVEL 2").extent = None
        self.assertEqual(self.run_it("finish", "Level 2")["notes"], ["They aren't tied to each other: neither is drawn in this view, so there is no place for the dimension."])
        self.assertEqual(self.new()["Level 2 FFL"], round(14 + THIRD, 6))

    def test_a_label_that_revit_doesnt_take(self) -> None:
        self.doc.takes_labels = False
        self.assertEqual(self.run_it("finish", "Level 2")["notes"], ["They aren't tied to each other. Revit doesn't take Finish Floor Offset as the label of the dimension between them."])
        self.assertFalse([each for each in self.doc.elements.values() if isinstance(each, revit_levels.Dimension)], "and no dimension is left")

    def test_a_copy_that_monitors_is_said(self) -> None:
        self.doc.copies_monitor, self.doc.arch.transform = True, revit_levels.Transform(100.0, tilted=True)
        monitors = "{} monitors a level in a linked model, as the one that it was copied from. If it shouldn't, select it and press Stop Monitoring."
        self.assertEqual(self.run_it("finish", "Level 2")["notes"], [monitors.format("Level 2 FFL")])
        self.assertEqual(self.run_it("pair", "Level 1", floor="Level 4", height="40'")["notes"], [monitors.format("Level 4 FFL"), monitors.format("Level 4 TOS")])

    def test_a_link_that_is_tilted(self) -> None:
        self.doc.arch.transform = revit_levels.Transform(100.0, tilted=True)
        why = "The linked model with LEVEL 10 is tilted, so its levels can't be copied."
        self.assertEqual(self.open("finish", linked=("LEVEL 10",)).plan(OFFSET)["rows"][0]["why"], why)
        found = self.open("pair", linked=("LEVEL 10",)).plan({**OFFSET, "floor": "Level 4", "height": "20'"})
        self.assertEqual((found["pair"]["why"], found["ready"]), (why, False))

    def test_a_link_that_is_unloaded_meanwhile(self) -> None:
        window = self.open("finish", linked=("LEVEL 10",))
        found = window.plan(OFFSET)
        source, self.doc.arch.source = self.doc.arch.source, None
        self.assertEqual((found["ready"], window.execute(OFFSET)["plan"]["rows"][0]["why"]), (True, GONE))
        choices, self.doc.arch.source = {**OFFSET, "floor": "Level 4", "height": "20'"}, source
        window = self.open("pair", linked=("LEVEL 10",))
        window.plan(choices)
        self.doc.arch.source = None
        self.assertEqual(window.execute(choices)["plan"]["pair"]["why"], "LEVEL 10 isn't there anymore, or its linked model isn't loaded.")

    def test_only_what_the_page_has_shown_is_done(self) -> None:
        window = self.open("finish", "Level 2")
        self.assertIn("plan", window.execute(OFFSET), "it has shown nothing yet")
        for change in (lambda: setattr(self.doc.level("Level 2"), "_name", "Level 2A"), lambda: setattr(self.doc.offset, "value", 0.5), lambda: Level(self.doc, "New", 14.5, self.doc.heads["AFF Head"])):
            window.plan(OFFSET)
            change()
            self.assertIn("plan", window.execute(OFFSET))
        self.assertEqual(window.execute(OFFSET)["done"]["sentence"], "1 level renamed.")

    def test_what_the_page_shows_isnt_all_that_counts(self) -> None:
        """Another parameter that says the same, another level with the same name, another head, and a height that only differs in what is rounded away."""
        revit_levels.GlobalParameter(self.doc, "Topping", "Length", THIRD)
        window = self.open("finish", "Level 3 TOS", "Level 2")

        def swap():
            old = self.doc.level("Level 3 FFL")
            del self.doc.elements[old.Id]
            Level(self.doc, "Level 3 FFL", old.ProjectElevation, self.doc.heads["AFF Head"])
        before = window.plan(OFFSET)
        for change, choices in ((lambda: None, {"distance": {"parameter": "Topping"}}), (lambda: None, {"distance": {"typed": "4\""}}), (swap, OFFSET), (lambda: setattr(self.doc.heads["AFF Head"], "_name", "Other"), OFFSET),
                                (lambda: setattr(self.doc.level("Level 2"), "ProjectElevation", 14.0001), OFFSET)):
            window.plan(OFFSET)
            change()
            found = window.execute(choices)["plan"]
            self.assertEqual(found["rows"], before["rows"], "it reads the same")
        window.plan(OFFSET)
        self.assertIn("plan", window.execute({**OFFSET, "views": True}), "the views are a change of their own")
        window.plan(OFFSET)
        del self.doc.elements[self.doc.offset.Id]
        revit_levels.GlobalParameter(self.doc, "Finish Floor Offset", "Length", THIRD)
        self.assertIn("plan", window.execute(OFFSET), "another parameter with the same name")
        self.tool.standards.write(self.doc, dict(self.tool.standards.FIRM, distance_parameter="Other Offset"), [])
        self.assertIn("plan", window.execute(OFFSET), "the project goes on with another one now")
        self.assertIn("done", window.execute(OFFSET))

    def test_the_view_is_gone(self) -> None:
        window = self.open("finish", "Level 2")
        del self.doc.elements[self.doc.section.Id]
        with self.assertRaisesRegex(ValueError, "The view this window was opened in is gone"):
            window.plan(OFFSET)

    def test_nothing_twice(self) -> None:
        self.run_it("finish", "Level 2")
        for call in (self.window.plan, self.window.execute, self.window.init_data, self.window.pick_height):
            with self.assertRaisesRegex(ValueError, "done already"):
                call()
        self.doc.IsValidObject = False
        with self.assertRaisesRegex(ValueError, "closed"):
            self.window.plan()

    def test_what_revit_warns_of(self) -> None:
        window = self.open("finish", "Level 2")
        window.plan(OFFSET)
        self.doc.warns = ["Levels are close together."]
        self.assertEqual(window.execute(OFFSET)["done"]["notes"], ["Revit says: Levels are close together."])


class SlabTests(LevelsCase):
    def test_finish_levels_get_slab_levels_below(self) -> None:
        self.assertEqual(self.run_it("slab", "Penthouse", "Level 3 FFL")["sentence"], "1 level renamed, 1 made.")
        self.assertEqual(self.new(), {"Penthouse TOS": round(60 - THIRD, 6), "Penthouse FFL": 60.0})
        self.assertEqual([level.Name for level in self.doc.offset.labels[0].both], ["Penthouse FFL", "Penthouse TOS"])
        self.assertEqual((self.head("Penthouse FFL"), self.head("Penthouse TOS")), ("AFF Head", "TOS Head"))


class DistanceTests(LevelsCase):
    def without(self, **others) -> None:
        del self.doc.elements[self.doc.offset.Id]
        for name, feet in others.items():
            revit_levels.GlobalParameter(self.doc, name.replace("_", " "), "Length", feet)

    def test_what_the_page_can_offer(self) -> None:
        data = self.open("finish", "Level 2").init_data()
        self.assertEqual((data["parameter"], data["parameters"], data["no_parameter"]), ("Finish Floor Offset", [{"name": "Finish Floor Offset", "text": "0' - 4\""}], ""))
        self.without(Topping=0.25, Nothing=0.0)
        revit_levels.GlobalParameter(self.doc, "Angle", "Angle", 1.0)
        data = self.window.init_data()
        self.assertEqual((data["parameter"], data["parameters"]), ("", [{"name": "Topping", "text": "0' - 3\""}]))
        self.doc.parameters_allowed = False
        self.assertEqual((self.window.init_data()["parameters"], self.window.init_data()["no_parameter"]), ([], ""))

    def test_one_that_cant_say_it(self) -> None:
        self.doc.offset.value = 0.0
        self.assertEqual(self.open("finish", "Level 2").init_data()["no_parameter"], "The global parameter Finish Floor Offset is not a distance that a floor can have.")
        self.doc.offset.kind = "Angle"
        self.assertEqual(self.window.init_data()["no_parameter"], "The global parameter Finish Floor Offset is not a length.")
        self.assertEqual(self.window.plan({"distance": {"typed": "4\"", "make": True}})["problem"], "The global parameter Finish Floor Offset is not a length.", "it is never changed")
        self.doc.offset.kind, self.doc.offset.value, self.doc.offset.IsReporting = "Length", THIRD, True
        data = self.window.init_data()
        self.assertEqual((data["parameters"], data["no_parameter"]), ([], "The global parameter Finish Floor Offset only reports a dimension, so it can't say the distance."))

    def test_one_without_a_value(self) -> None:
        revit_levels.GlobalParameter(self.doc, "Later", "Length", None)
        self.assertEqual([each["name"] for each in self.open("finish", "Level 2").init_data()["parameters"]], ["Finish Floor Offset"])

    def test_another_one_is_remembered_in_the_project(self) -> None:
        self.without(Topping=0.25)
        self.run_it("finish", "Level 2", distance={"parameter": "Topping"})
        self.assertEqual(self.new()["Level 2 FFL"], 14.25)
        self.assertEqual((self.tool.standards.read(self.doc)["distance_parameter"], self.open("finish", "Level 1").init_data()["parameter"]), ("Topping", "Topping"))

    def test_when_the_project_cant_remember_it(self) -> None:
        """The levels don't depend on that."""
        self.without(Topping=0.25)
        write = self.tool.standards.write
        write(self.doc, dict(self.tool.standards.FIRM, workset="Levels"), [])
        self.doc.IsWorkshared, self.doc.held = True, {self.doc.stored[0].Id: "jdoe"}
        done = self.run_it("finish", "Level 2", distance={"parameter": "Topping"})
        self.assertEqual((done["sentence"], done["notes"][-1]), ("1 level renamed, 1 made.", "This project won't remember the global parameter Topping for the next time. jdoe is changing the names for this project. Ask them to synchronize, then try again."))
        record = next(iter(self.doc.stored[0].entities.values()))
        self.doc.held, record.values["text"] = {}, '{"version": 1, "changed": 5, "levels": {"slab_name": "{floor}"}}'
        done = self.run_it("finish", "Level 1", distance={"parameter": "Topping"})
        self.assertRegex(done["notes"][-1], "for the next time. 1 of this project's own names can't be used")
        self.assertIn('"{floor}"', record.values["text"], "and what can't be used isn't written over")

    def test_it_is_only_remembered_when_something_was_done(self) -> None:
        self.without(Topping=0.25)
        window, choices = self.open("finish", "Level 2"), {"distance": {"parameter": "Topping"}}
        window.plan(choices)
        with mock.patch.object(self.tool.writer, "_floor", mock.Mock(side_effect=self.tool.Refused("Revit says no."))):
            window.execute(choices)
        self.assertEqual((self.tool.standards.read(self.doc).own, self.doc.stored), (set(), []))

    def test_one_is_made(self) -> None:
        self.without()
        self.run_it("finish", "Level 2", distance={"typed": "6\"", "make": True})
        made = next(each for each in self.doc.elements.values() if isinstance(each, revit_levels.GlobalParameter))
        self.assertEqual((made.Name, made.value, len(made.labels), self.new()["Level 2 FFL"]), ("Finish Floor Offset", 0.5, 1, 14.5))
        self.assertEqual(self.open("finish", "Level 1").plan({"distance": {"typed": "6\"", "make": True}})["problem"], "There is a global parameter Finish Floor Offset already.")

    def test_a_typed_one_ties_nothing(self) -> None:
        self.without()
        self.assertEqual(self.run_it("finish", "Level 2", distance={"typed": "0' - 6\""})["notes"], [])
        self.assertEqual(self.new()["Level 2 FFL"], 14.5)
        self.assertFalse([each for each in self.doc.elements.values() if isinstance(each, (revit_levels.Dimension, revit_levels.GlobalParameter))])

    def test_what_is_no_distance(self) -> None:
        window = self.open("finish", "Level 2")
        for sent, why in (({}, "Choose how far the slab is below the finish."), ({"typed": ""}, "Type how far a slab is below its finish."), ({"typed": " "}, "Type how far a slab is below its finish."), ({"typed": "four"}, "four is not a length."), ({"typed": "0\""}, "The distance has to be more than nothing."),
                          ({"typed": "-4\""}, "The distance has to be more than nothing."), ({"typed": "2000'"}, "The distance has to be more than nothing."), ({"parameter": "Gone"}, "The global parameter Gone isn't there anymore.")):
            found = window.plan({"distance": sent})
            self.assertEqual((found["problem"], found["ready"], found["rows"]), (why, False, []))
            self.assertIsNone(window.lengths.read(None))
            self.assertIn("plan", window.execute({"distance": sent}))


class NamesTests(LevelsCase):
    def test_a_project_with_names_of_its_own(self) -> None:
        window = self.open("finish", "Level 2")
        data = window.init_data()["names"]
        self.assertEqual((data["values"], data["own"], data["whose"], data["trouble"]), (data["firm"], [], "BIMxBert", ""))
        answer = window.keep_names({**data["values"], "finish_name": "{floor} FIN", "slab_head": "Circle"})
        self.assertEqual(answer["data"]["names"]["own"], ["finish_name", "slab_head"])
        self.assertEqual(window.plan(OFFSET)["rows"][0]["other"], "Level 2 FIN")
        window.execute(OFFSET)
        self.assertEqual((sorted(self.new()), self.head("Level 2 TOS"), self.doc.steps), (["Level 2 FIN", "Level 2 TOS"], "Circle Head", ["Names for this project", "Add Finish Levels"]))

    def test_names_that_cant_be(self) -> None:
        window = self.open("finish", "Level 2")
        values = window.init_data()["names"]["values"]
        self.assertEqual(window.keep_names({**values, "finish_name": "FFL"}), {"wrong": {"finish_name": "This needs {floor} once, where the name of the floor goes."}})
        self.assertEqual(sorted(window.keep_names({})["wrong"]), sorted(values))
        self.doc.refuses = True
        self.assertIn("why", window.keep_names({**values, "finish_name": "{floor} FIN"}))

    def test_names_that_cant_be_read_are_replaced(self) -> None:
        window = self.open("finish", "Level 2")
        values = window.init_data()["names"]["values"]
        window.keep_names({**values, "finish_name": "{floor} FIN"})
        next(iter(self.doc.stored[0].entities.values())).values["text"] = "?"
        self.assertRegex(window.init_data()["names"]["trouble"], "can't be read")
        self.assertEqual(window.keep_names({**values, "workset": "Grids"})["data"]["names"]["own"], ["workset"], "somebody has pressed the button for it")

    def test_names_change_what_will_happen(self) -> None:
        window = self.open("finish", "Level 2")
        window.plan(OFFSET)
        window.keep_names({**window.init_data()["names"]["values"], "finish_name": "{floor} FIN"})
        self.assertIn("plan", window.execute(OFFSET), "the page hasn't shown that yet")
        window.keep_names({**window.init_data()["names"]["values"], "workset": "Grids"})
        self.assertIn("plan", window.execute(OFFSET), "also when nothing in the list is another")
        window.keep_names({**window.init_data()["names"]["values"], "slab_head": "TOS Head"})
        self.assertIn("plan", window.execute(OFFSET), "and when nothing at all is")


class PairTests(LevelsCase):
    def test_a_new_pair(self) -> None:
        choices = {**OFFSET, "floor": "Level 4", "height": "20'"}
        window = self.open("pair", "Level 2")
        self.assertEqual((window.init_data()["picked"], window.init_data()["height"]), (["Level 2"], "14' - 0\""))
        self.assertEqual(window.plan(choices)["pair"], {"names": ["Level 4 FFL", "Level 4 TOS"], "heights": ["34' - 0\"", "33' - 8\""], "why": "", "wrong": ""})
        self.assertEqual(window.execute(choices)["done"], {"sentence": "Level 4 FFL and Level 4 TOS are made.", "notes": [], "failed": []})
        self.assertEqual(self.new(), {"Level 4 TOS": round(34 - THIRD, 6), "Level 4 FFL": 34.0})
        self.assertEqual((self.head("Level 4 FFL"), self.head("Level 4 TOS"), len(self.doc.offset.labels), self.doc.steps), ("AFF Head", "TOS Head", 1, ["Level Pair"]))
        with self.assertRaisesRegex(ValueError, "done already"):
            window.plan(choices)

    def test_what_is_still_missing(self) -> None:
        window = self.open("pair", "Level 2")
        for more, why in (({}, "Type the name of the floor, such as Level 2."), ({"floor": "Level 4"}, "Click where the finish level goes, or type how far it is above Level 2."), ({"floor": "Level 4", "height": "up"}, "up is not a height."),
                          ({"floor": "level 3", "height": "20'"}, "This floor has a level Level 3 TOS already. To add its other one, use Add Finish Levels or Add Slab Levels."), ({"floor": "Level 4", "height": "-14'"}, "Level 1 is at 0' - 0\" already."),
                          ({"floor": "Level 4; 5", "height": "20'"}, "Revit doesn't allow this in a name: ;")):
            found = window.plan({**OFFSET, **more})
            self.assertEqual((found["pair"]["why"], found["ready"]), (why, False))
            self.assertEqual(found["pair"]["wrong"], "" if "Type" in why or "Click" in why else "height" if why[:5] in ("up is", "Level") else "floor")

    def test_a_height_that_is_clicked(self) -> None:
        window = self.open("pair", "Level 2")
        self.tool.uidoc.Selection.answers = [XYZ(3, 5, 34.01)]
        self.assertEqual(window.pick_height(), {"height": "20' - 0\""})
        choices = {**OFFSET, "floor": "Level 4", "height": "20' - 0\""}
        window.plan(choices)
        self.assertIn("plan", window.execute({**choices, "clicked": True}), "the same text, and another height")
        window.execute({**choices, "clicked": True})
        self.assertEqual(self.new()["Level 4 FFL"], 34.01, "just where it was clicked, though the field shows it rounded")

    def test_a_height_that_is_typed_over(self) -> None:
        window = self.open("pair", "Level 2")
        self.tool.uidoc.Selection.answers = [XYZ(3, 5, 34.01)]
        window.pick_height()
        self.assertEqual(window.plan({**OFFSET, "floor": "Level 4", "height": "20'"})["pair"]["heights"][0], "34' - 0\"")
        self.assertIsNone(window.pick_height()["height"], "Esc")
        window.plan({**OFFSET, "floor": "Level 4", "height": "20' - 0\""})
        window.execute({**OFFSET, "floor": "Level 4", "height": "20' - 0\""})
        self.assertEqual(self.new()["Level 4 FFL"], 34.0, "what is typed counts, and not the click before it, also when it reads the same")

    def test_a_click_that_never_was(self) -> None:
        window = self.open("pair", "Level 2")
        self.assertEqual(window.plan({**OFFSET, "floor": "Level 4", "height": "20'", "clicked": True})["pair"]["heights"][0], "34' - 0\"")

    def test_a_view_without_a_work_plane(self) -> None:
        self.doc.ActiveView = self.doc.elevation
        window = self.open("pair", "Level 2")
        self.tool.uidoc.Selection.answers = [XYZ(3, 5, 34)]
        self.assertEqual(window.pick_height(), {"height": "20' - 0\""})
        self.assertEqual((self.doc.elevation.SketchPlane, self.doc.steps), (None, []), "the view is as it was")
        self.doc.IsWorkshared = self.doc.IsDetached = True
        self.tool.uidoc.Selection.answers = [XYZ(3, 5, 34)]
        self.assertEqual(window.pick_height(), {"height": "20' - 0\""}, "a detached project has no central model to ask")
        self.doc.IsDetached = False
        self.doc.IsWorkshared, self.doc.held = True, {self.doc.elevation.Id: "jdoe"}
        self.assertRegex(window.pick_height()["why"], "^Somebody else is editing this view")
        self.doc.ActiveView = self.doc.section
        self.assertEqual(window.pick_height()["why"], "Go back to the view East first.")

    def test_a_linked_level_gives_its_extents(self) -> None:
        self.open("pair", linked=("ROOF",))
        choices = {**OFFSET, "floor": "Bulkhead", "height": "10'"}
        self.assertTrue(self.window.plan(choices)["unmonitored"])
        self.window.execute(choices)
        self.assertEqual((self.new(), self.doc.level("Bulkhead TOS").extent), ({"Bulkhead TOS": round(132 - THIRD, 6), "Bulkhead FFL": 132.0}, 200.0))
        self.assertNotIn("8mm Head", [each.Name for each in self.doc.elements.values() if isinstance(each, revit_levels.LevelType)])

    def test_the_picked_level_moves_meanwhile(self) -> None:
        window, choices = self.open("pair", "Level 2"), {**OFFSET, "floor": "Level 4", "height": "20'"}
        window.plan(choices)
        self.doc.level("Level 2").ProjectElevation = 15.0
        self.assertEqual(window.execute(choices)["plan"]["pair"]["heights"][0], "35' - 0\"")
        self.tool.uidoc.Selection.answers = [XYZ(3, 5, 34.01)]
        self.assertEqual(window.pick_height(), {"height": "19' - 0\""})
        self.doc.level("Level 2").ProjectElevation = 16.0
        self.assertEqual(window.plan({**choices, "height": "19' - 0\"", "clicked": True})["pair"]["heights"][0], "34' - 0\"", "what was clicked stays there")

    def test_heads_of_a_pair(self) -> None:
        """Both are new, so the firm's head counts, also when the one from here measures from another point."""
        self.doc.level("Level 2").kind = self.doc.heads["TOS Head - Survey"].Id
        self.run_it("pair", "Level 2", floor="Level 4", height="20'")
        self.assertEqual((self.head("Level 4 FFL"), self.head("Level 4 TOS")), ("AFF Head", "TOS Head - Survey"))
        del self.doc.elements[self.doc.heads["AFF Head"].Id]
        found = self.open("pair", "Level 1").plan({**OFFSET, "floor": "Level 5", "height": "80'"})
        self.assertEqual(found["heads"], ["This project has no level head with AFF in its name, so the new levels get the head of Level 1."])


class SharedTests(LevelsCase):
    SHARED = True

    def workset(self, name: str) -> str:
        return self.doc.worksets[self.doc.level(name).workset].Name

    def test_worksets(self) -> None:
        self.doc.level("Level 2").workset = 2
        self.run_it("finish", "Level 1", "Level 2", linked=("LEVEL 10",))
        self.assertEqual([self.workset(name) for name in ("Level 1 FFL", "Level 2 FFL", "LEVEL 10 TOS", "LEVEL 10 FFL")], ["Shell", "Shared Levels and Grids", "Shared Levels and Grids", "Shared Levels and Grids"],
                         "a new one is where the other of its floor is, and one from a link where levels belong")
        self.run_it("pair", "Level 2 TOS", floor="Level 4", height="20'")
        self.run_it("pair", linked=("ROOF",), floor="Bulkhead", height="10'")
        self.run_it("pair", "Level 1 TOS", floor="Level 5", height="80'")
        self.assertEqual([self.workset(name) for name in ("Level 4 FFL", "Level 4 TOS", "Bulkhead FFL", "Level 5 FFL")], ["Shared Levels and Grids"] * 3 + ["Shell"])
        self.doc.worksets[3] = revit_levels.Workset(3, "Datums")
        Level(self.doc, "ROOF FFL", 122 + THIRD, self.doc.heads["AFF Head"]).workset = 3
        self.run_it("finish", linked=("ROOF",))
        self.assertEqual(self.workset("ROOF TOS"), "Datums", "also when the other one was there first")

    def test_a_workset_that_revit_keeps(self) -> None:
        """Revit can say no without an exception."""
        self.doc.level("Level 2").workset, self.doc.keeps_worksets = 2, True
        why = "{} is on the workset Shell, because Revit doesn't let it be moved to Shared Levels and Grids."
        self.assertEqual(self.run_it("finish", "Level 2", linked=("LEVEL 10",))["notes"], [why.format("Level 2 FFL"), why.format("LEVEL 10 TOS")])

    def test_a_detached_project(self) -> None:
        """It is workshared, and has no central model to ask."""
        self.doc.IsDetached, self.doc.answers = True, False
        self.assertEqual(self.run_it("finish", "Level 2", views=True)["sentence"], "1 level renamed, 1 made, 2 plan views renamed.")

    def test_no_such_workset(self) -> None:
        self.doc.worksets[2].Name = "Grids"
        self.assertEqual(self.run_it("finish", linked=("LEVEL 10",))["notes"], ["LEVEL 10 TOS is on the workset Shell, because there is no workset Shared Levels and Grids."])

    def test_a_workset_that_somebody_is_editing(self) -> None:
        self.doc.worksets[2].held = "jdoe"
        self.doc.level("Level 2").workset = 2
        done = self.run_it("finish", "Level 2", linked=("LEVEL 10",))
        why = "{} is on the workset Shell, because jdoe is editing Shared Levels and Grids."
        self.assertEqual(done["notes"], [why.format("Level 2 FFL"), why.format("LEVEL 10 TOS")])

    def test_a_level_that_somebody_has(self) -> None:
        again = " Run this on Level 2 again when that is done."
        self.doc.held = {self.doc.level("Level 2").Id: "jdoe"}
        window, was = self.open("finish", "Level 1", "Level 2"), "jdoe was editing {} when this copy of the project last heard. If that is still so, this floor is left out."
        self.assertEqual([(row["state"], row["notes"]) for row in window.plan(OFFSET)["rows"]], [("change", []), ("change", [was.format("Level 2")])], "it is said before")
        with mock.patch.object(self.tool.writer, "borrow", lambda doc, ids: self.doc.held.clear() or {}):
            self.assertEqual(window.execute(OFFSET)["done"]["sentence"], "2 levels renamed, 2 made.", "and only the central model knows whether it is still so")
        self.doc.level("Level 1 TOS")._name, self.doc.level("Level 2 TOS")._name = "Level 1", "Level 2"
        for name in ("Level 1 FFL", "Level 2 FFL"):
            del self.doc.elements[self.doc.level(name).Id]
        self.doc.held = {self.doc.level("Level 2").Id: "jdoe"}
        self.doc.unseen = {self.doc.level("Level 2").Id}
        done = self.run_it("finish", "Level 1", "Level 2")
        self.assertEqual((done["sentence"], done["failed"]), ("1 level renamed, 1 made.", [{"name": "Level 2", "why": "Level 2: jdoe is editing it." + again}]), "when this copy of the project didn't know of it")
        window = self.open("finish", "Level 2")
        window.plan(OFFSET)
        self.assertEqual(window.execute(OFFSET), {"why": "Level 2: jdoe is editing it." + again})
        self.doc.held, self.doc.newer = {}, {self.doc.level("Level 2").Id}
        self.assertEqual(window.execute(OFFSET), {"why": "Level 2: Somebody has changed it in the central model. Reload Latest first." + again})
        self.doc.answers = False
        self.assertRegex(window.execute(OFFSET)["why"], "^The central model doesn't answer")

    def test_the_other_level_of_a_floor_that_somebody_has(self) -> None:
        self.doc.held = {self.doc.level("Level 3 FFL").Id: "jdoe"}
        self.assertRegex(self.open("finish", "Level 3 TOS").plan(OFFSET)["rows"][0]["notes"][0], "^jdoe was editing Level 3 FFL when")

    def test_a_view_that_somebody_has(self) -> None:
        plan_view = next(each for each in self.doc.elements.values() if isinstance(each, revit_levels.ViewPlan) and each.ViewType == "FloorPlan" and each.Name == "Level 2")
        self.doc.held = {plan_view.Id: "jdoe"}
        done = self.run_it("finish", "Level 2", views=True)
        self.assertEqual((done["sentence"], done["notes"][-1]), ("1 level renamed, 1 made, 1 plan view renamed.", "The view Level 2 keeps its name: jdoe is editing it."))

    def test_the_views_dont_work_out(self) -> None:
        """The levels are done by then, and the window says so."""
        real, asked = self.tool.writer.borrow, []

        def only_once(doc, ids):
            asked.append(ids)
            self.doc.answers = len(asked) == 1
            return real(doc, ids)
        with mock.patch.object(self.tool.writer, "borrow", only_once):
            done = self.run_it("finish", "Level 2", views=True)
        self.assertEqual((done["sentence"], done["notes"][-1]), ("1 level renamed, 1 made.", "The plan views keep their names. The central model doesn't answer, so nobody can tell who is editing what. Try again later."))
        with self.assertRaisesRegex(ValueError, "done already"):
            self.window.plan(OFFSET)

    def test_revit_takes_the_views_back(self) -> None:
        views = [each for each in self.doc.elements.values() if isinstance(each, revit_levels.ViewPlan) and each.Name == "Level 2"]
        self.doc.held = {views[0].Id: "jdoe"}
        real = self.tool.writer.rename_views

        def refused(doc, *args):
            doc.refuses = True
            return real(doc, *args)
        with mock.patch.object(self.tool.writer, "rename_views", refused):
            done = self.run_it("finish", "Level 2", views=True)
        self.assertEqual((done["sentence"], done["notes"][-2:]), ("1 level renamed, 1 made.", ["The view Level 2 keeps its name: jdoe is editing it.", "The plan views keep their names. Revit took the change back: it gave no reason."]))
        self.doc.refuses, self.doc.held = False, {each.Id: "jdoe" for each in views}
        self.assertEqual(self.tool.writer.rename_views(self.doc, "x", [(views[0].Id.Value, "A")], []), (0, ["The view Level 2 keeps its name: jdoe is editing it."]))
        self.doc.held, self.doc.refuses_name = {}, "A"
        self.assertEqual(self.tool.writer.rename_views(self.doc, "x", [(views[0].Id.Value, "A"), (views[1].Id.Value, "B")], []), (1, ["The view Level 2 keeps its name: This name is reserved."]))

    def test_no_view_of_a_floor_that_was_done(self) -> None:
        self.doc.held = {self.doc.level("Level 2").Id: "jdoe"}
        with mock.patch.object(self.tool.writer, "rename_views", mock.Mock(side_effect=AssertionError)):
            self.assertEqual(self.run_it("finish", "Level 2", "Penthouse", views=True)["sentence"], "1 level renamed, 1 made.")


class CommandTests(LevelsCase):
    def command(self, mode: str, *answers) -> list:
        self.tool.uidoc.Selection.answers = list(answers)
        self.tool.run(mode)
        return [each.Name if hasattr(each, "Name") else each.name for each in self.tool.windows[-1].picked] if self.tool.windows else []

    def test_what_is_selected_already(self) -> None:
        self.tool.uidoc.Selection.chosen = [reference(self.doc.level("Level 2")), reference(self.doc.section), reference(self.doc.level("Level 1"))]
        self.assertEqual((self.command("finish"), self.tool.uidoc.Selection.asked), (["Level 1", "Level 2"], []))

    def test_picking_here_and_then_in_a_link(self) -> None:
        self.assertEqual(self.command("finish", [reference(self.doc.level("Level 2"))]), ["Level 2"])
        self.assertEqual(self.command("slab", None, [reference(self.doc.arch, self.doc.arch.source.level("ROOF"))]), ["ROOF"])
        self.assertEqual(self.tool.uidoc.Selection.asked[-2:], ["Select the finish levels", "Select the finish levels in a linked model"])
        self.assertEqual(len(self.tool.windows), 2)
        self.command("finish", None, None)
        self.assertEqual((len(self.tool.windows), self.alerts), (2, []), "Esc twice")

    def test_a_pair_takes_one(self) -> None:
        self.tool.uidoc.Selection.chosen = [reference(self.doc.level("Level 2")), reference(self.doc.level("Level 1"))]
        self.assertEqual(self.command("pair", [reference(self.doc.level("Penthouse"))]), ["Penthouse"])

    def test_where_it_cant_be_used(self) -> None:
        self.doc.ActiveView = View(self.doc, "Plan", "FloorPlan")
        self.command("finish")
        self.doc.ActiveView = self.doc.section
        self.doc.section.UpDirection = XYZ(0, 0.6, 0.8)
        self.command("finish")
        self.doc.IsFamilyDocument = True
        self.command("finish")
        self.assertEqual(self.alerts, ["Open an elevation or a section first. Levels are drawn there.", "This view is tilted. Open an elevation or a section that is upright.", "Open a project that can be changed first."])

    def test_a_view_where_nothing_can_be_picked(self) -> None:
        self.command("finish", Refusal("No."))
        self.assertEqual(self.alerts, ["Nothing can be picked in this view. Open an elevation or a section."])

    def test_copy_monitor_instead(self) -> None:
        window = self.open("finish", linked=("LEVEL 10",))
        self.doc.can_post = False
        self.assertRegex(window.copy_monitor()["why"], "Collaborate tab")
        self.doc.can_post = True
        self.assertEqual((window.copy_monitor(), self.tool.uidoc.Application.posted, window.closed), ({"why": ""}, ["CopyMonitorSelectLink"], True))


if __name__ == "__main__":
    unittest.main()
