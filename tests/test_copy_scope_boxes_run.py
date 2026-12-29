"""Copy Scope Boxes, end to end on the stand-in Revit: reading links, names and worksets, the window's calls and the run. What
only Revit can answer is in the live list at the end of the tool's guide."""

from __future__ import annotations

import math
import types
import unittest
from unittest import mock

from tests.support import revit_links as revit
from tests.support.copy_scope_boxes import campus, loaded
from tests.support.revit_links import ScopeBox
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")
OTHER_SHAPE = "The copy did not have the size of the original, or it was turned."


def refuse(*args):
    raise revit.Refusal("Not now.")


class ToolCase(unittest.TestCase):
    def setUp(self):
        self.use(revit.project())

    def use(self, doc):
        self.doc, self.alerts = doc, []
        context = loaded(PROFILE, doc, self.alerts)
        self.script = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.window = self.script.CopyScopeBoxesWindow(doc)
        self.init = self.window.init_data()
        self.keys = {(link["name"], box["name"]): box["key"] for link in self.init["links"] for box in link["boxes"]}

    def preview(self, *boxes, own=None, workset=None, prefix="", suffix=""):
        """The model for these boxes: names in the structural link, or (link, name)."""
        keys = [self.keys[box if isinstance(box, tuple) else ("Harbor Library - Structure", box)] for box in boxes]
        chosen = [{"key": key, "name": (own or {}).get(box)} for key, box in zip(keys, boxes)]
        return self.window.preview(chosen, prefix, suffix, workset or self.init["workset"])

    def apply(self, *boxes, **how):
        return self.window.apply(self.preview(*boxes, **how)["revision"])

    def boxes(self):
        return {box.Name: box for box in self.doc.all() if isinstance(box, ScopeBox)}

    def link(self, name):
        return next(link for link in self.doc.all() if isinstance(link, revit.RevitLinkInstance) and link._name == name)


class ReadTests(ToolCase):
    def test_what_the_window_starts_with(self):
        init = self.init
        self.assertEqual([(link["name"], len(link["boxes"]), link["note"]) for link in init["links"]],
                         [("Harbor Library - Structure", 5, ""), ("Site", 0, ""), ("Tower (North)", 3, ""), ("Tower (South)", 3, "")])
        self.assertEqual([(box["name"], box["here"], box["workset"]) for box in init["links"][0]["boxes"]], [
            ("Level 1", True, "Shared Levels and Grids"), ("Level 2", False, "Shared Levels and Grids"), ("Level 3", False, "Shared Levels and Grids"),
            ("Level 10", False, "Shared Levels and Grids"), ("Möbellager", False, "Structure")])
        self.assertEqual((init["links"][2]["boxes"][0]["workset"], init["links"][2]["boxes"][0]["size"]), ("", "60'-0\" x 60'-0\" x 80'-0\" overall"))
        self.assertEqual((init["unloaded"], init["own"], init["workshared"]), (["Landscape.rvt"], 2, True))
        self.assertEqual(init["worksets"][0], {"id": 1, "name": "Architecture", "open": True, "owner": ""})
        self.link("Landscape.rvt : 1").kind.IsNestedLink = True
        self.assertEqual(self.window.init_data()["unloaded"], [], "it comes with the link it is in")

    def test_links_that_are_placed_twice_have_a_name_each(self):
        names = self.script.plans.names_of_links
        self.assertEqual(names([("A", "1"), ("B", "x"), ("B", "y")]), ["A", "B (x)", "B (y)"])
        self.assertEqual(names([("B", ""), ("B", ""), ("B", "y")]), ["B (1 of 3)", "B (2 of 3)", "B (y)"])
        self.assertEqual(names([("B", "x"), ("B", "x")]), ["B (1 of 2)", "B (2 of 2)"])

    def test_no_two_links_have_the_same_name(self):
        names = self.script.plans.names_of_links
        self.assertEqual(names([("Tower", "North"), ("Tower", "South"), ("Tower (North)", "1")]), ["Tower (North) (1)", "Tower (South)", "Tower (North) (2)"])
        self.assertEqual(names([("Site", "1"), ("SITE", "1"), ("Site (1)", "1")]), ["Site (2)", "SITE (3)", "Site (1)"], "whatever case, and not a name that is there")
        self.assertEqual(names([("B", ""), ("B", ""), ("b (1 OF 2)", "")]), ["B (1 of 2) (1)", "B (2 of 2)", "b (1 OF 2) (2)"])

    def test_a_link_that_cannot_be_read(self):
        with mock.patch.object(revit.Place, "OfPoint", refuse):
            init = self.window.init_data()
        self.assertEqual((init["links"][0]["boxes"], init["links"][0]["note"]), ([], "Revit could not read it (Not now)."))
        self.link("Tower : North").GetTotalTransform = lambda: 1 / 0
        self.assertEqual([link["note"] for link in self.window.init_data()["links"]], ["", "", "Revit could not read it (it stopped with an error).", ""])
        with mock.patch.object(ScopeBox, "get_BoundingBox", lambda box, view: None):
            self.assertEqual([len(link["boxes"]) for link in self.window.init_data()["links"]], [0, 0, 0, 0], "no place, no copy")

    def test_where_the_copies_go_first(self):
        first = self.script.plans.first_workset
        worksets = [{"id": 1, "name": "Architecture"}, {"id": 2, "name": "Scope Boxes"}, {"id": 3, "name": "Levels"}]
        project = {"workshared": True, "worksets": worksets, "active": 1, "used": [3, 1, 3]}
        self.assertEqual(first(project, "scope boxes"), {"id": 2})
        self.assertEqual(first(project, "Boxes"), {"id": 3}, "a new workset is never the first idea")
        self.assertEqual(first(project, ""), {"id": 3})
        self.assertEqual(first(dict(project, used=[1, 3]), ""), {"id": 1}, "as many on each: the first")
        self.assertEqual(first(dict(project, used=[]), ""), {"id": 2})
        self.assertEqual(first(dict(project, used=[9], worksets=worksets[:1]), ""), {"id": 1})
        self.assertIsNone(first(dict(project, workshared=False), "Scope Boxes"))

    def test_a_large_project(self):
        self.use(campus())
        self.assertEqual((len(self.keys), self.init["workset"]), (300, {"id": 3}))
        model = self.window.preview([{"key": key} for key in self.keys.values()], "", "", self.init["workset"])
        self.assertEqual((model["can_run"], model["counts"]), (True, {"chosen": 300, "wrong": 0}))


class PlanTests(ToolCase):
    def test_names_that_are_taken_or_that_two_copies_would_have(self):
        model = self.preview("Level 1", "Level 2", ("Tower (North)", "Podium"), ("Tower (South)", "Podium"))
        self.assertEqual([(row["name"], row["problem"]) for row in model["rows"]], [
            ("Level 1", "This project has a scope box with this name. If it is the same one, press Remove."), ("Level 2", ""), ("Podium", "Another copy has this name."), ("Podium", "Another copy has this name.")])
        self.assertEqual((model["can_run"], model["counts"]), (False, {"chosen": 4, "wrong": 3}))
        model = self.preview("Level 1", ("Tower (North)", "Podium"), ("Tower (South)", "Podium"), prefix="S - ", own={("Tower (South)", "Podium"): " Podium south "})
        self.assertEqual([(row["name"], row["own"], row["problem"]) for row in model["rows"]], [("S - Level 1", False, ""), ("S - Podium", False, ""), ("Podium south", True, "")])
        self.assertTrue(model["can_run"])
        self.assertEqual(self.preview("Level 2", own={"Level 2": "CORE"})["rows"][0]["problem"], "This project has a scope box with this name. If it is the same one, press Remove.", "Revit doesn't care about case")
        self.assertEqual(self.preview("Level 2", suffix=" (link)")["rows"][0]["name"], "Level 2 (link)")
        self.assertEqual(self.preview("Level 2", prefix="x" * 200)["rows"][0]["problem"], "Enter a shorter name.")
        ScopeBox(self.doc, "Level 3 ", (0, 0, 0))
        self.window.project = None
        self.assertEqual(self.preview("Level 3")["rows"][0]["problem"], "This project has a scope box with this name. If it is the same one, press Remove.", "a space at the end is not another name")

    def test_names_that_revit_does_not_take(self):
        for name, problem in (("", "Enter a name."), ("  ", "Enter a name."), ("a:b", "Revit names can't have any of these: \\ : { } [ ] | ; < > ? ` ~"), ("x" * 201, "Enter a shorter name.")):
            self.assertEqual(self.preview("Level 2", own={"Level 2": name})["rows"][0]["problem"], problem)
        with mock.patch.object(self.script.reader.DB.NamingUtils, "IsValidName", staticmethod(lambda name: False)):
            self.assertEqual(self.preview("Level 2")["rows"][0]["problem"], "Revit won't take this name.")

    def test_the_workset(self):
        for asked, found in (({"id": 1}, {"id": 1, "name": "Architecture", "note": "", "problem": ""}),
                             ({"id": 4}, {"id": 4, "name": "Links", "note": "This workset is closed. You won't see the copies until you open it.", "problem": ""}),
                             ({"id": 99}, {"id": None, "name": "", "note": "", "problem": "Choose a workset."}),
                             ("x", {"id": None, "name": "", "note": "", "problem": "Choose a workset."}),
                             ({"new": " Scope Boxes "}, {"id": None, "name": "Scope Boxes", "note": "", "problem": ""}),
                             ({"new": ""}, {"id": None, "name": "", "note": "", "problem": "Enter a name."}),
                             ({"new": "LINKS"}, {"id": None, "name": "LINKS", "note": "", "problem": "This workset is there already. Choose it from the list."}),
                             ({"new": "Project Info"}, {"id": None, "name": "Project Info", "note": "", "problem": "Revit has a workset of its own with this name."})):
            model = self.preview("Level 2", workset=asked)
            self.assertEqual((model["workset"], model["can_run"]), (found, not found["problem"]), asked)

    def test_a_workset_that_someone_else_has(self):
        self.doc.worksets[0].Owner = self.doc.worksets[3].Owner = self.doc.worksets[1].Owner = "J. Rivera"
        self.doc.worksets[1].IsEditable = True          # that is me
        self.window.project = None
        self.assertEqual([self.preview("Level 2", workset={"id": key})["workset"]["note"] for key in (1, 2, 4)], [
            "J. Rivera has this workset, so Revit may refuse the copies.", "",
            "J. Rivera has this workset, so Revit may refuse the copies. This workset is closed. You won't see the copies until you open it."])

    def test_boxes_that_are_gone_or_named_twice(self):
        key = self.keys["Harbor Library - Structure", "Level 2"]
        model = self.window.preview([{"key": "1:2"}, {"key": key}, {"key": key, "name": "x"}, {"key": "1:2"}], 7, None, self.init["workset"])
        self.assertEqual((model["gone"], [row["name"] for row in model["rows"]], model["affixes"]), (["1:2"], ["Level 2"], {"prefix": "", "suffix": ""}))
        self.assertFalse(self.window.preview(None)["can_run"])


class RunTests(ToolCase):
    def test_copies_come_to_the_place_the_link_shows(self):
        done = self.apply("Level 2", ("Tower (North)", "Podium"), ("Tower (South)", "Podium"), own={("Tower (South)", "Podium"): "Podium south"})["done"]
        self.assertEqual((done["status"], done["summary"]), ("success", "Copied 3 scope boxes to the workset Shared Levels and Grids"))
        boxes = self.boxes()
        north, south = boxes["Podium"].middle, boxes["Podium south"].middle
        self.assertEqual([round(value, 6) for value in (north.X, north.Y, north.Z)], [round(200 + 60 * math.cos(math.radians(30)), 6), 30, 20])
        self.assertEqual((south.X, south.Y, south.Z), (460, 100, 30))
        self.assertAlmostEqual(boxes["Podium"].turned, math.radians(30))
        self.assertEqual({boxes[name].WorksetId.IntegerValue for name in ("Level 2", "Podium", "Podium south")}, {2})
        self.assertEqual(self.doc.events, ["start Copy Scope Boxes", "commit Copy Scope Boxes"] * 3 + ["one step: Copy Scope Boxes"])

    def test_a_new_workset_is_part_of_the_step(self):
        done = self.apply("Level 2", workset={"new": "Scope Boxes"})["done"]
        self.assertEqual(done["summary"], "Copied 1 scope box to the new workset Scope Boxes")
        self.assertEqual((self.doc.worksets[-1].Name, self.boxes()["Level 2"].WorksetId.IntegerValue), ("Scope Boxes", self.doc.worksets[-1].Id.IntegerValue))
        self.window = self.script.CopyScopeBoxesWindow(self.doc)
        init = self.window.init_data()
        self.assertEqual((init["workset"], init["last"]), ({"id": self.doc.worksets[-1].Id.IntegerValue}, ""), "remembered by name")
        self.doc.worksets = self.doc.worksets[:-1]
        init = self.window.init_data()
        self.assertEqual((init["workset"], init["last"]), ({"id": 2}, "Scope Boxes"), "another project has no such workset")

    def test_no_copy_no_workset(self):
        self.doc.refuses_copies = ("Level 2",)
        done = self.apply("Level 2", workset={"new": "Scope Boxes"})["done"]
        self.assertEqual((done["status"], done["summary"], done["rows"][0]["reason"]), ("failed", "Nothing was copied", "Revit would not copy it (Can't paste this element)."))
        self.assertEqual((len(self.doc.worksets), self.doc.events[-1]), (4, "taken back: Copy Scope Boxes"))
        self.doc.refuses_copies, self.doc.refuses_worksets = (), "Worksets are locked."
        done = self.apply("Level 2", workset={"new": "Scope Boxes"})["done"]
        self.assertEqual((done["status"], done["warnings"], len(self.boxes())), ("failed", ["Revit would not make the workset Scope Boxes (Worksets are locked)."], 2))
        self.assertEqual(self.script.remembered.read("copy-scope-boxes"), {}, "what failed isn't remembered")
        self.doc.refuses_worksets, self.doc.failures = None, [("Copy Scope Boxes", ("Error", "Not this workset."))]
        self.doc.at_commit = lambda name: setattr(self.doc, "failures", [])         # it is made, and taken back when that ends
        done = self.apply("Level 2", workset={"new": "Scope Boxes"})["done"]
        self.assertEqual((done["status"], done["warnings"], len(self.boxes()), len(self.doc.worksets)), ("failed", ["Revit took the change back: Not this workset."], 2, 4))

    def test_what_is_right_already_is_left_alone(self):
        self.assertEqual(self.apply("Level 2", workset={"id": self.doc.active_workset})["done"]["status"], "success")

    def test_without_worksets(self):
        self.use(revit.project(workshared=False))
        done = self.apply("Level 2")["done"]
        self.assertEqual((self.init["workset"], done["summary"]), (None, "Copied 1 scope box"))

    def test_a_prefix_that_no_name_can_have(self):
        model = self.preview("Level 2", "Level 3", prefix="A: ", suffix=" - new")
        self.assertRegex(model["affixes"]["prefix"], "can't have any of these")
        self.assertEqual((model["affixes"]["suffix"], model["counts"]["wrong"]), ("", 2))

    def test_one_that_revit_refuses_costs_the_others_nothing(self):
        self.doc.refuses_copies = ("Level 2",)
        done = self.apply("Level 2", "Level 3")["done"]
        self.assertEqual((done["status"], done["summary"]), ("partial", "Copied 1 of 2 scope boxes to the workset Shared Levels and Grids"))
        self.assertEqual([(row["name"], bool(row["reason"])) for row in done["rows"]], [("Level 2", True), ("Level 3", False)])

    def test_a_copy_that_comes_out_differently_is_taken_back(self):
        for change, back, reason in ((dict(shifts=revit.XYZ(0, 0, 1)), dict(shifts=None), "The copy was not in the same place as the original."),
                                     (dict(brings=2), dict(brings=1), "Revit copied something else along for it."), (dict(brings=0), dict(brings=1), "Revit copied nothing for it."),
                                     (dict(stuck=True), dict(stuck=False), "Revit did not put the copy on the workset Shared Levels and Grids."),
                                     (dict(stretches=(110, 91, 12)), dict(stretches=None), OTHER_SHAPE), (dict(turns=0.1), dict(turns=0.0), OTHER_SHAPE),
                                     (dict(without=("ELEM_PARTITION_PARAM",)), dict(without=()), "Revit would not set the workset of the copy."),
                                     (dict(locked=("VOLUME_OF_INTEREST_NAME",)), dict(locked=()), "Revit would not set the name of the copy.")):
            self.doc.__dict__.update(change)
            self.assertEqual(self.apply("Level 2", own={"Level 2": "Second"})["done"]["rows"][0]["reason"], reason)
            self.doc.__dict__.update(back)
            self.assertEqual(set(self.boxes()), {"Level 1", "Core"})
        self.doc.keeps_names = True
        self.assertEqual(self.apply("Level 2", own={"Level 2": "Second"})["done"]["rows"][0]["reason"], "Revit called the copy Level 2.")

    def test_a_copy_is_compared_by_its_corners_in_a_turned_link_too(self):
        podium, lager = ("Tower (North)", "Podium"), "Möbellager"
        for change in (dict(stretches=(61, 60, 80)), dict(stretches=(60, 60, 81)), dict(stretches=None, turns=0.1)):
            self.doc.__dict__.update(change)
            self.assertEqual(self.apply(podium)["done"]["rows"][0]["reason"], OTHER_SHAPE, change)
        self.doc.turns = -0.8               # from 0.4 to -0.4, which a box along the axes doesn't show
        self.assertEqual(self.apply(lager)["done"]["rows"][0]["reason"], OTHER_SHAPE)
        self.doc.turns = 0.0
        self.assertEqual(self.apply(podium, lager)["done"]["status"], "success")

    def test_a_copy_without_edges_is_compared_by_the_box_around_it(self):
        for edges in (None, []):
            with mock.patch.object(ScopeBox, "get_Geometry", lambda box, options: edges):
                self.use(revit.project())
                self.doc.stretches = (110, 91, 12)
                self.assertEqual(self.apply("Level 2")["done"]["rows"][0]["reason"], OTHER_SHAPE)
                self.doc.stretches = (61, 60, 80)
                self.assertEqual(self.apply(("Tower (North)", "Podium"))["done"]["status"], "success", "in a turned link only the height can be compared")
                self.doc.stretches = (60, 60, 81)
                self.assertEqual(self.apply(("Tower (North)", "Tower - Low"))["done"]["rows"][0]["reason"], OTHER_SHAPE)

    def after(self, commits, change):
        """Something in Revit, such as an updater of an add-in, makes this change when the run commits for this many-th time."""
        def at_commit(name):
            self.count += 1
            if self.count == commits:
                change()
        self.count, self.doc.at_commit = 0, at_commit

    def test_what_changes_a_copy_after_its_check_takes_the_whole_run_back(self):
        def level():
            return self.boxes()["Level 2"]
        gone, moved = "It is gone.", "The copy was not in the same place as the original."
        for commits, change, reason in ((1, lambda: self.doc.elements.pop(level().Id.Value), gone), (2, lambda: self.doc.elements.pop(level().Id.Value), gone),
                                        (2, lambda: setattr(level(), "_name", "Other"), "Revit called the copy Other."),
                                        (2, lambda: setattr(level(), "middle", revit.XYZ(0, 0, 0)), moved), (1, lambda: setattr(level(), "turned", 0.1), OTHER_SHAPE),
                                        (2, lambda: setattr(level(), "WorksetId", revit.WorksetId(1)), "Revit did not put the copy on the workset Shared Levels and Grids.")):
            self.after(commits, change)
            done = self.apply("Level 2", "Level 3")["done"]
            self.assertEqual((done["status"], done["summary"], done["rows"]), ("failed", "Nothing was copied", []))
            self.assertEqual(done["warnings"], ["Something in Revit, such as an add-in, changed the copy Level 2 after it was made, so everything was taken back. " + reason])
            self.assertEqual((set(self.boxes()), self.doc.events[-1]), ({"Level 1", "Core"}, "taken back: Copy Scope Boxes"))
        self.after(2, lambda: setattr(self.boxes()["Core"], "_name", "Other"))
        self.assertEqual(self.apply("Level 2", "Level 3")["done"]["status"], "success", "what the run didn't make isn't its business")

    def test_a_workset_that_changes_after_it_was_made_takes_the_whole_run_back(self):
        def rename():
            self.doc.worksets = self.doc.worksets[:-1] + [revit.Workset(self.doc.worksets[-1].Id.IntegerValue, "Other")]
        for change in (rename, lambda: setattr(self.doc, "worksets", self.doc.worksets[:-1])):
            self.after(3, change)
            done = self.apply("Level 2", "Level 3", workset={"new": "Scope Boxes"})["done"]
            self.assertEqual((done["status"], done["warnings"]), ("failed", [
                "Something in Revit, such as an add-in, changed the workset Scope Boxes during the run, so everything was taken back."]))
            self.assertEqual((set(self.boxes()), len(self.doc.worksets)), ({"Level 1", "Core"}, 4))

    def test_a_copy_that_revit_refused_is_not_looked_for(self):
        self.doc.refuses_copies = ("Level 2",)
        self.assertEqual(self.apply("Level 2", "Level 3", workset={"new": "Scope Boxes"})["done"]["status"], "partial")

    def test_revit_may_not_say_where_a_copy_on_a_closed_workset_is(self):
        around = ScopeBox.get_BoundingBox
        closed = lambda box: box.Document is self.doc and not self.doc.worksets[box.WorksetId.IntegerValue - 1].IsOpen
        with mock.patch.object(ScopeBox, "get_BoundingBox", lambda box, view: None if closed(box) else around(box, view)):
            self.assertEqual(self.apply("Level 2", workset={"id": 4})["done"]["status"], "success")
            self.after(1, lambda: setattr(self.boxes()["Level 3"], "_name", "Other"))
            self.assertRegex(self.apply("Level 3", workset={"id": 4})["done"]["warnings"][0], "Revit called the copy Other")

    def test_corners_have_no_order(self):
        same, square = self.script.plans.same_corners, [[0, 0, 0], [4, 0, 0], [4, 3, 0], [0, 3, 0]]
        self.assertTrue(same(square, [[4, 3, 0.009], [0, 0, 0], [0, 3, 0], [4, 0, 0]], 0.01))
        self.assertFalse(same(square, [[4, 3, 0.011], [0, 0, 0], [0, 3, 0], [4, 0, 0]], 0.01))
        self.assertFalse(same(square, square[:3], 0.01))
        self.assertFalse(same(square, square[:3] + [[0, 0, 0]], 0.01), "each of both has one in the other")

    def test_a_link_that_goes_while_it_is_copied(self):
        with mock.patch.object(self.script.plans, "surprises", return_value=[]):
            model = self.preview("Level 2", "Level 3")
            link, asked = self.link("Harbor Library - Structure : 1"), []
            source = link.source
            link.GetLinkDocument = lambda: asked.append(1) or (source if len(asked) < 3 else None)
            done = self.window.apply(model["revision"])["done"]
        self.assertEqual([row["reason"] for row in done["rows"]], ["", "Harbor Library - Structure is no longer loaded."])

    def test_what_revit_warns_about_and_what_breaks(self):
        self.doc.failures = [("Copy Scope Boxes", ("Warning", "Scope boxes overlap."))]
        self.assertEqual(self.apply("Level 2")["done"]["warnings"], ["Revit warns: Scope boxes overlap."])
        self.doc.failures = []
        with mock.patch.object(self.script.writer.Copying, "_copy", side_effect=RuntimeError("broken")):
            done = self.apply("Level 3")["done"]
        self.assertEqual((done["status"], done["warnings"], self.doc.events[-1]), ("failed", ["Revit stopped the change: broken"], "taken back: Copy Scope Boxes"))
        group = self.script.writer.DB.TransactionGroup
        with mock.patch.object(group, "Assimilate", return_value="RolledBack"):
            self.assertEqual(self.apply("Level 3")["done"]["warnings"], ["Revit did not finish the change."])
        with mock.patch.object(group, "Assimilate", return_value="RolledBack"), mock.patch.object(group, "RollBack", return_value="Pending"):
            self.assertEqual(self.apply("Level 3")["done"]["summary"], "The change may be partly there")


class WindowTests(ToolCase):
    def test_only_the_last_preview_can_run_and_only_once(self):
        first, last = self.preview("Level 2"), self.preview("Level 3")
        for stale in (first["revision"], None):
            with self.assertRaisesRegex(ValueError, "names were checked before"):
                self.window.apply(stale)
        self.assertEqual(self.window.apply(last["revision"])["done"]["status"], "success")
        for call in (lambda: self.window.apply(last["revision"]), lambda: self.window.apply(self.preview("Level 1")["revision"])):
            with self.assertRaisesRegex(ValueError, "names were checked before"):
                call()

    def test_a_project_or_a_link_that_changed(self):
        structure = self.link("Harbor Library - Structure : 1")
        box = next(each for each in structure.source.all() if each._name == "Level 2")

        def meanwhile(change, back, box="Level 2", **how):
            model = self.preview(box, **how)
            change()
            events = list(self.doc.events)
            found = self.window.apply(model["revision"])
            self.assertEqual(self.doc.events, events)
            back()
            self.window.project = None
            return found["changed"]

        def put(thing, **values):
            return lambda: thing.__dict__.update(values)
        moved = [{"box": "Level 2", "what": "It has moved or turned, or it has another size."}]
        self.assertEqual(meanwhile(put(structure, place=revit.Place(50 * (1 - math.cos(1)) + 40 * math.sin(1), 40 * (1 - math.cos(1)) - 50 * math.sin(1), 0, 1)), put(structure, place=revit.Place())),
                         moved, "turned around its own middle")
        self.assertEqual(meanwhile(put(box, size=(110, 90.004, 12)), put(box, size=(110, 90, 12))), moved, "less than the units show")
        self.assertEqual(meanwhile(put(structure, place=revit.Place(0, 1, 0)), put(structure, place=revit.Place())), moved)
        self.assertEqual(meanwhile(put(box, size=(10, 10, 10)), put(box, size=(110, 90, 12))), moved)
        lager = next(each for each in structure.source.all() if each._name == "Möbellager")
        self.assertEqual(meanwhile(put(lager, turned=-0.4), put(lager, turned=0.4), box="Möbellager"), [{"box": "Möbellager", "what": moved[0]["what"]}], "the box around it is the same")
        self.assertEqual(meanwhile(put(box, _name="Second"), put(box, _name="Level 2")), [{"box": "Level 2", "what": "It is called Second now."}])
        self.assertEqual(meanwhile(put(box, size=(10, 10, 10)), put(box, size=(110, 90, 12)), own={"Level 2": "Mine"}), moved)
        self.assertEqual(meanwhile(put(box, _name="Second"), put(box, _name="Level 2"), own={"Level 2": "Mine"}), [{"box": "Level 2", "what": "It is called Second now."}],
                         "also when the copy has a name of its own")
        source = structure.source
        self.assertEqual(meanwhile(put(structure, source=None), put(structure, source=source)),
                         [{"box": "Level 2", "what": "It is no longer in Harbor Library - Structure, or the link isn't loaded."}])
        core = self.boxes()["Core"]
        self.assertEqual(meanwhile(put(core, _name="Level 2"), put(core, _name="Core")), [{"box": "Level 2", "what": "This project has a scope box with this name. If it is the same one, press Remove."}])
        shared = self.doc.worksets[1]
        self.assertEqual(meanwhile(put(shared, Name="Grids"), put(shared, Name="Shared Levels and Grids")), [{"box": "", "what": "The workset Shared Levels and Grids is not what it was."}])
        self.assertEqual(meanwhile(put(shared, IsOpen=False), put(shared, IsOpen=True)),
                         [{"box": "", "what": "The workset Shared Levels and Grids is not what it was. This workset is closed. You won't see the copies until you open it."}])
        self.assertEqual(meanwhile(put(self.doc, IsWorkshared=False), put(self.doc, IsWorkshared=True)), [{"box": "", "what": "The workset Shared Levels and Grids is not what it was."}])
        self.doc.IsWorkshared = False
        model = self.preview("Level 2")
        self.doc.IsWorkshared = True
        self.assertEqual(self.window.apply(model["revision"]), {"changed": [{"box": "", "what": "The project has worksets now. Choose one for the copies."}]})
        self.assertEqual(meanwhile(put(shared, Name="Boxes"), put(shared, Name="Shared Levels and Grids"), workset={"new": "Boxes"}),
                         [{"box": "", "what": "The workset Boxes is not what it was. This workset is there already. Choose it from the list."}])

    def test_another_link_file_box_or_workset_with_the_same_numbers(self):
        link = self.link("Harbor Library - Structure : 1")
        box, shared = next(each for each in link.source.all() if each._name == "Level 2"), self.doc.worksets[1]
        other = [{"box": "Level 2", "what": "Harbor Library - Structure is another link or another file now."}]
        for thing, name, value, changed in ((link, "UniqueId", "x", other), (link.source, "PathName", r"C:\Links\Copy.rvt", other), (link.source, "Title", "Copy", other),
                                            (box, "UniqueId", "x", [{"box": "Level 2", "what": "Another scope box has taken its place."}]),
                                            (shared, "UniqueId", "x", [{"box": "", "what": "The workset Shared Levels and Grids is not what it was."}])):
            model, was = self.preview("Level 2"), getattr(thing, name)
            setattr(thing, name, value)
            events = list(self.doc.events)
            found = self.window.apply(model["revision"]).get("changed")
            self.assertEqual((found, self.doc.events), (changed, events), name)
            setattr(thing, name, was)
            self.window.project = None

    def test_a_link_that_is_reloaded_is_the_same_one(self):
        link = self.link("Harbor Library - Structure : 1")
        link.source.PathName = r"C:\Links\Structure.rvt"
        self.window.init_data()
        model = self.preview("Level 2")
        again = revit.project()
        fresh = next(each.source for each in again.all() if isinstance(each, revit.RevitLinkInstance) and each._name == link._name)
        fresh.PathName = r"c:\links\STRUCTURE.rvt"
        self.assertIsNot(fresh, link.source)
        link.source = fresh
        self.assertEqual(self.window.apply(model["revision"])["done"]["status"], "success")

    def test_what_was_read_is_old_after_a_change(self):
        ScopeBox(self.doc, "Level 2", (0, 0, 0))
        self.assertTrue(self.preview("Level 2")["can_run"], "read once")
        self.window.project_changed(None, types.SimpleNamespace(GetDocument=lambda: self.doc))
        self.assertFalse(self.preview("Level 2")["can_run"])
        self.doc.IsValidObject = False
        self.window.project_changed(None, types.SimpleNamespace(GetDocument=refuse))

    def test_the_number_goes_up_when_the_run_would_do_something_else(self):
        link = self.link("Harbor Library - Structure : 1")
        box, shared = next(each for each in link.source.all() if each._name == "Level 2"), self.doc.worksets[1]

        def number(**how):
            self.window.project = None              # Revit says that something changed
            return self.preview("Level 2", **how)["number"]
        last = number()
        self.assertEqual((number(), number()), (last, last))
        for thing, name, value in ((link, "place", revit.Place(250)), (link, "place", revit.Place(250, turned=0.001)), (box, "size", (150, 90, 12)), (box, "turned", 0.1),
                                   (box, "_name", "Second"), (box, "UniqueId", "x"), (link, "UniqueId", "x"), (link.source, "PathName", "C:/Copy.rvt"),
                                   (shared, "Name", "Grids"), (shared, "UniqueId", "x"), (shared, "IsOpen", False)):
            setattr(thing, name, value)
            now = number()
            self.assertGreater(now, last, name)
            last = now
            self.assertEqual(number(), last, name)
        for how in (dict(prefix="A "), dict(prefix="A ", own={"Level 2": "Mine"}), dict(workset={"id": 1}), dict(workset={"id": 1}, own={"Level 2": "a:b"}), {}):
            now = number(**how)
            self.assertGreater(now, last, how)
            self.assertEqual(number(**how), now, how)
            last = now
        self.window.init_data()
        self.assertEqual(self.preview("Level 2")["number"], last, "reading again changes nothing")
        self.assertGreater(self.preview("Level 2", "Level 3")["number"], last)

    def test_a_model_says_when_the_list_on_the_page_is_old(self):
        link = self.link("Harbor Library - Structure : 1")
        box, shared = next(each for each in link.source.all() if each._name == "Level 3"), self.doc.worksets[1]

        def old():
            self.window.project = None
            return self.preview("Level 2")["old"]
        self.assertFalse(old())
        link.place = revit.Place(250)
        self.assertFalse(old(), "the list doesn't say where a link is")
        for change in (lambda: setattr(box, "size", (150, 90, 12)), lambda: setattr(box, "_name", "Third"), lambda: setattr(box, "WorksetId", revit.WorksetId(1)),
                       lambda: setattr(shared, "Name", "Grids"), lambda: setattr(shared, "IsOpen", False), lambda: ScopeBox(self.doc, "Level 10", (0, 0, 0)),
                       lambda: ScopeBox(link.source, "Level 4", (0, 0, 0)), lambda: setattr(link.source, "Title", "Structure")):
            change()
            self.assertTrue(old())
            self.window.init_data()
            self.assertFalse(old())
        link.source = None
        self.assertTrue(old())

    def test_a_project_that_is_away(self):
        model = self.preview("Level 2")
        for change, back, words in ((dict(IsReadOnly=True), dict(IsReadOnly=False), "busy with this project"), (dict(IsModifiable=True), dict(IsModifiable=False), "busy with this project"),
                                    (dict(IsValidObject=False), dict(IsValidObject=True), "is closed")):
            self.doc.__dict__.update(change)
            for call in (lambda: self.window.apply(model["revision"]), lambda: self.window.preview([]), self.window.init_data):
                with self.assertRaisesRegex(ValueError, words):
                    call()
            self.doc.__dict__.update(back)
        with mock.patch.object(self.script.revit, "doc", revit.project()), self.assertRaisesRegex(ValueError, "Go back to Harbor Library"):
            self.window.preview([])

    def test_the_command(self):
        shown = []
        with mock.patch.object(self.script.CopyScopeBoxesWindow, "show", lambda window: shown.append(window), create=True):
            self.script.main()
            self.assertEqual((len(shown), self.alerts, self.doc.Application.DocumentChanged.handlers), (1, [], []))
            self.doc.IsFamilyDocument = True
            self.script.main()
        self.assertEqual((len(shown), self.alerts), (1, ["Open a project first. A family has no linked models."]))


if __name__ == "__main__":
    unittest.main()
