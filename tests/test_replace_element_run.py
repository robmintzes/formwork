# SPDX-License-Identifier: MIT
"""Replace Element, end to end on the stand-in Revit: reading, trying a type out, the window's calls and the run. What only Revit can answer is in the live list at the end
of the tool's guide."""

from __future__ import annotations

import json
import math
import types
import unittest
from unittest import mock

from tests.support import revit_replace as revit
from tests.support.replace_element import loaded
from tests.support.revit_replace import XYZ, FamilyInstance, IndependentTag
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")
CABINET, TALL, RED, STOOL, DESK, DOOR = "24 x 24", "60 x 200 grün", "Red", "Oak", "60 x 30", "30 x 84"
NO_FIT = "This tag can't be on the new category."


class ToolCase(unittest.TestCase):
    def setUp(self):
        self.use(revit.project())

    def use(self, doc, picked=None):
        self.doc, self.alerts = doc, []
        context = loaded(PROFILE, doc, self.alerts)
        self.script = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.open(*(picked or doc.chairs[:2]))

    def open(self, *picked):
        self.window = self.script.ReplaceElementWindow(self.script.uidoc, list(picked))
        self.init = self.window.init_data()

    def preview(self, name, **state):
        return self.window.preview(dict({"type": self.doc.kinds[name].UniqueId, "pinned": False, "tags": {}}, **state))

    def group(self, model, way="replaced"):
        found = [group for group in model["groups"] if group["way"] == way]
        self.assertEqual(len(found), 1, model["groups"])
        return found[0]

    def replace(self, name, **state):
        """The report of a run."""
        answer = self.window.apply(self.preview(name, **state)["revision"])
        self.assertIn("done", answer)
        return answer["done"]

    def changed(self):
        self.window.project_changed(None, types.SimpleNamespace(GetDocument=lambda: self.doc))

    def new(self):
        """What is selected in the end."""
        return sorted(self.script.selection(), key=lambda each: each.Id.Value)

    def tags(self):
        return [each for each in self.doc.all() if isinstance(each, IndependentTag)]

    def look(self):
        """Everything there is, to see that nothing else has changed."""
        return dict((each.UniqueId, (each._name, getattr(each, "said", None), str(getattr(each, "point", "") and self.script.reader.plain(each.point)), getattr(each, "on", None)))
                    for each in self.doc.all())

    def near(self, one, other):
        for a, b in zip(one, other):
            self.assertAlmostEqual(a, b, 6)


class ReadTests(ToolCase):
    def test_what_the_window_starts_with(self):
        self.open(*self.doc.chairs, self.doc.door)
        self.assertEqual((self.init["title"], self.init["picked"], self.init["gone"], self.init["state"]), ("Harbor Library", 4, 0, {"type": "", "pinned": False, "tags": {}}))
        self.assertEqual([(each["name"], each["category"], each["type_mark"], each["count"]) for each in self.init["elements"]],
                         [("Single Flush : 36 x 84", "Doors", "D1", 1), ("Task Chair : Black", "Furniture", "FRN-14", 3)])
        self.assertEqual([(each["category"], each["family"], each["name"]) for each in self.init["types"]], [
            ("Casework", "Base Cabinet", CABINET), ("Casework", "Hochschrank", TALL), ("Doors", "Single Flush", DOOR), ("Doors", "Single Flush", "36 x 84"), ("Furniture", "Desk", DESK),
            ("Furniture", "Stool", STOOL), ("Furniture", "Task Chair", "Black"), ("Furniture", "Task Chair", RED)], "no tags, no in-place family, nothing that needs a work plane")
        self.open(*self.doc.chairs)
        self.assertNotIn("Doors", [each["category"] for each in self.init["types"]], "a type that needs a wall is only for what is in one")

    def test_which_values_count(self):
        chair, reader = self.doc.chairs[0], self.script.reader
        chair.said = dict(chair.said, Comments="", Swivel=0)
        self.assertEqual([(each["name"], each["shown"], each["twice"]) for each in reader.values_of(chair)],
                         [("Finish", "Oak", False), ("Mark", "1", False), ("Phase Created", "New Construction", False), ("Workset", "1", False)], "nothing empty, off, or about its place")
        self.assertEqual([each["name"] for each in reader.values_of(self.doc.table)], ["Mark", "Width", "Workset"], "and nothing that follows from something else")
        self.doc.kinds["Black"].Family.asks += [revit.Asked("Arm Rests", "Integer")]
        chair.said = dict(chair.said, **{"Arm Rests": 1})
        self.assertEqual([each["twice"] for each in reader.values_of(chair) if each["name"] == "Arm Rests"], [True, True])
        self.assertNotIn("named Arm Rests", reader.by_key(chair))

    def test_what_something_hangs_on(self):
        self.open(self.doc.chairs[0], self.doc.door)
        self.doc.chairs[0].Host = self.doc.levels[1]
        self.assertEqual([each["host"] for each in self.script.reader.read(self.doc, [self.doc.chairs[0].UniqueId, self.doc.door.UniqueId])], ["Walls", ""])

    def test_nothing_is_chosen_yet(self):
        model = self.window.preview({})
        self.assertEqual((model["groups"], model["target"], model["primary"]), ([], None, {"label": "Replace", "enabled": False, "why": "Choose the type to put in their place."}))
        self.open(self.doc.table)
        self.assertEqual(self.window.preview({"type": "gone"})["primary"]["why"], "Choose the type to put in its place.")

    def test_a_look_at_a_type_leaves_nothing_behind(self):
        before, active = self.look(), self.doc.kinds[CABINET].IsActive
        for name in (CABINET, RED, TALL, DOOR, STOOL):
            json.dumps(self.preview(name))
        self.assertEqual((self.look(), self.doc.kinds[CABINET].IsActive, self.doc.IsModifiable), (before, active, False))
        self.assertEqual([event for event in self.doc.events if event.startswith("commit")], [])

    def test_each_type_is_tried_out_once(self):
        self.preview(CABINET)
        number = len(self.doc.events)
        self.preview(CABINET, pinned=True)
        self.preview(CABINET, tags={"a": "b"})
        self.assertEqual(len(self.doc.events), number)
        self.changed()
        self.preview(CABINET)
        self.assertGreater(len(self.doc.events), number, "the project has changed")

    def test_the_look_itself_is_no_change(self):
        """Nobody has measured whether Revit says that the project has changed when a transaction is taken back."""
        real = self.script.reader.probe
        with mock.patch.object(self.script.reader, "probe", lambda *args: (real(*args), self.changed())[0]):
            self.assertEqual(self.preview(CABINET)["primary"]["label"], "Replace 2 elements")
        number = len(self.doc.events)
        self.preview(CABINET, pinned=True)
        self.assertEqual(len(self.doc.events), number)

    def test_what_cannot_be_replaced(self):
        first, option = self.doc.chairs[0], revit.Element(self.doc, "Option 2")
        part = types.SimpleNamespace(Id=revit.ElementId(5))
        bench = FamilyInstance(self.doc, next(each for each in self.doc.all() if isinstance(each, revit.FamilySymbol) and each._name == "Lobby Bench"), (0, 0, 0))
        for change, back, why in (
                (lambda: setattr(first, "GroupId", revit.ElementId(7)), lambda: setattr(first, "GroupId", revit.NONE), "It is in a group. Edit the group, or ungroup it first."),
                (lambda: setattr(first, "AssemblyInstanceId", revit.ElementId(7)), lambda: setattr(first, "AssemblyInstanceId", revit.NONE), "It is in an assembly. Take it out first."),
                (lambda: setattr(first, "SuperComponent", part), lambda: setattr(first, "SuperComponent", None), "It is a part of another family."),
                (lambda: setattr(first, "DesignOption", option), lambda: setattr(first, "DesignOption", None), "It is in another design option than the one that is active, or in the main model."),
                (lambda: setattr(self.doc, "option", option), lambda: setattr(self.doc, "option", None), "It is in another design option than the one that is active, or in the main model."),
                (lambda: (setattr(self.doc, "IsWorkshared", True), self.doc.borrowed.append(first.Id)), lambda: self.doc.borrowed.clear(), "Someone else is editing it."),
                (lambda: self.doc.newer.update({first.Id.Value: "UpdatedInCentral"}), lambda: self.doc.newer.clear(), "It was changed in the central model. Reload Latest, then come back.")):
            change()
            for name in (RED, CABINET):
                self.changed()
                self.open(first)
                model = self.preview(name)
                self.assertEqual((self.group(model, "left")["why"], model["primary"]["why"], model["primary"]["enabled"]), (why, why, False))
            back()
        self.open(bench)
        self.assertEqual(self.group(self.preview(CABINET), "left")["why"], "It is an in-place family.")
        # Nothing new can stand where these are, and another type of the same category can be given to them all the same.
        for change, back, why in ((lambda: setattr(first, "is_curve", True), lambda: setattr(first, "is_curve", False), "It isn't placed at one point, so nothing else can take its place."),
                                  (lambda: setattr(first, "FacingOrientation", XYZ(0, 0.8, 0.6)), lambda: setattr(first, "FacingOrientation", XYZ(0, 1, 0)), "It is tilted, and a new one would stand upright.")):
            change()
            self.open(first)
            self.assertEqual(self.group(self.preview(CABINET), "left")["why"], why)
            self.assertEqual(self.replace(RED)["status"], "success")
            self.assertEqual(self.replace("Black")["status"], "success")
            back()

    def test_types_that_revit_cannot_place(self):
        self.doc.refuses = {CABINET: "Nothing can be placed here."}
        self.assertEqual(self.group(self.preview(CABINET), "left")["why"], "Revit can't make one of this type (Nothing can be placed here).")
        self.open(self.doc.chairs[0], self.doc.door)
        model = self.preview(DOOR)
        self.assertEqual([(group["way"], group["name"], group["why"]) for group in model["groups"]], [
            ("changed", "Single Flush : 36 x 84", ""), ("left", "Task Chair : Black", "This type needs a host, such as a wall. Only an element of the same category can get it.")])

    def test_what_is_already_of_the_type(self):
        self.doc.chairs[0].type_id = self.doc.kinds[RED].Id
        self.open(*self.doc.chairs[:2])
        model = self.preview(RED)
        self.assertEqual((model["counts"]["changed"], self.group(model, "left")["why"], model["primary"]["label"]), (1, "It is of this type already.", "Replace 1 element"))


class ChangeTests(ToolCase):
    """Within a category."""

    def test_the_element_stays_what_it_is(self):
        before, others = [(each.UniqueId, dict(each.said), self.script.reader.plain(each.point)) for each in self.doc.chairs[:2]], self.look()
        model = self.preview(RED)
        self.assertEqual((model["counts"], self.group(model, "changed")["lost"], self.group(model, "changed")["goes"], self.group(model, "changed")["tags"]),
                         ({"changed": 2, "replaced": 0, "left": 0, "pinned": 0}, [], [], []))
        self.assertEqual(self.replace(RED), {"status": "success", "summary": "Replaced 2 elements", "rows": [], "warnings": []})
        self.assertEqual([(each.UniqueId, dict(each.said), self.script.reader.plain(each.point)) for each in self.doc.chairs[:2]], before)
        self.assertEqual([each.Symbol._name for each in self.doc.chairs], ["Red", "Red", "Black"])
        self.assertEqual(self.look(), others, "tags and dimensions, too")
        self.assertEqual(self.doc.events[-1], "one step: Replace Element")
        self.assertEqual(self.new(), self.doc.chairs[:2])
        self.assertEqual(self.window.init_data()["elements"][0]["count"], 2, "each once")

    def test_values_that_the_type_does_not_have(self):
        model = self.preview(DESK)
        self.assertEqual([(each["name"], each["why"], each["count"]) for each in self.group(model, "changed")["lost"]], [("Swivel", "The new type doesn't have it.", 1)])
        self.assertEqual(self.replace(DESK)["status"], "success")

    def test_values_that_it_has_twice(self):
        self.doc.kinds["Black"].Family.asks += [revit.Asked("Arm Rests", "Integer")]
        self.doc.chairs[0].said = dict(self.doc.chairs[0].said, **{"Arm Rests": 1})
        self.assertEqual(self.group(self.preview(RED), "changed")["lost"], [])
        self.assertEqual(self.replace(RED)["status"], "success", "they stay where they are")
        self.assertEqual([(each["name"], each["why"]) for each in self.group(self.preview(TALL))["lost"]][:1], [("Arm Rests", "There are several with this name.")])
        self.assertEqual(self.replace(TALL)["status"], "success")

    def test_a_door_in_a_wall(self):
        self.open(self.doc.door)
        self.assertEqual(self.group(self.preview(DOOR), "changed")["hosts"], [])
        self.assertEqual(self.replace(DOOR)["status"], "success")
        self.assertEqual((self.doc.door.Symbol._name, self.doc.door.Host._name, len(self.tags())), (DOOR, "Basic Wall", 4))

    def test_one_that_moves(self):
        self.doc.slips = True
        done = self.replace(RED)
        self.assertEqual((done["status"], [row["reason"] for row in done["rows"]]), ("failed", ["It did not stay in its place."] * 2))
        self.assertEqual([each.Symbol._name for each in self.doc.chairs], ["Black"] * 3)
        self.doc.slips = False
        with mock.patch.object(FamilyInstance, "ChangeTypeId", lambda element, key: None):
            self.assertEqual([row["reason"] for row in self.replace(RED)["rows"]], ["Revit did not give it the new type."] * 2)


class ReplaceTests(ToolCase):
    """Across categories."""

    def test_what_the_window_says_first(self):
        model = self.preview(CABINET)
        group = self.group(model)
        self.assertEqual((group["name"], group["type_mark"], group["count"], model["target"]), ("Task Chair : Black", "FRN-14", 2, {"name": "Base Cabinet : 24 x 24", "category": "Casework", "type_mark": "CSW-03"}))
        self.assertEqual([(each["name"], each["why"], each["count"], each["shown"]) for each in group["lost"]], [("Swivel", "It is another kind of value there.", 1, ["1"])])
        self.assertEqual([(each["type_name"], each["how"], each["why"], each["count"]) for each in group["tags"]], [
            ("Furniture Tag : Mark", "lost", NO_FIT, 1), ("Any Tag : Type Mark, any", "moves", "", 1), ("Furniture Tag : Mark", "leaves", NO_FIT, 1)])
        self.assertEqual((group["goes"], group["mirrored"], group["hosts"]), ([{"name": "Dimensions", "count": 1}], 0, []))
        self.assertEqual([each["name"] for each in model["tag_types"]], ["Any Tag : Type Mark, any", "Casework Tag : Type Mark"])

    def test_the_new_ones_stand_where_the_old_ones_stood(self):
        for adds_level in (True, False):
            self.use(revit.project())
            self.doc.adds_level = adds_level
            old = [(self.script.reader.plain(each.point), self.script.reader.plain(each.HandOrientation), self.script.reader.plain(each.FacingOrientation), each.LevelId) for each in self.doc.chairs[:2]]
            self.assertEqual(self.replace(CABINET), {"status": "success", "summary": "Replaced 2 elements", "rows": [], "warnings": []})
            new = self.new()
            self.assertEqual((len(new), [each.Symbol._name for each in new], [each in self.doc.all() for each in self.doc.chairs]), (2, [CABINET] * 2, [False, False, True]))
            for made, (point, hand, facing, level) in zip(new, old):
                self.near(self.script.reader.plain(made.point), point)
                self.near(self.script.reader.plain(made.HandOrientation), hand)
                self.near(self.script.reader.plain(made.FacingOrientation), facing)
                self.assertEqual(made.LevelId, level)
            self.assertEqual([made.Mirrored for made in new], [False, True])
            self.assertEqual(self.doc.events[-1], "one step: Replace Element")

    def test_what_comes_along(self):
        self.replace(CABINET)
        first, second = [dict((name, value.Value if hasattr(value, "Value") else value) for name, value in each.said.items()) for each in self.new()]
        phase = self.doc.phase.Id.Value
        self.assertEqual(first, {"Mark": "1", "Comments": "By the window", "Finish": "Oak", "Phase Created": phase}, "and not its height, its level or its type")
        self.assertEqual(second, {"Mark": "2", "Finish": "Oak", "Phase Created": phase})

    def test_a_tag_moves_and_stays_itself(self):
        moved, shared = self.doc.tags[1], self.doc.tags[2]
        moved.words = "by hand"
        self.replace(CABINET)
        first, second = self.new()
        self.assertEqual((moved in self.doc.all(), list(moved.on), moved.words, self.script.reader.plain(moved.TagHead)), (True, [first.Id.Value], "by hand", (8, 13, 14)))
        self.assertEqual((shared in self.doc.all(), list(shared.on)), (True, [self.doc.table.Id.Value]), "it stays on the table")
        self.assertNotIn(self.doc.tags[0], self.doc.all())
        self.assertEqual(len(self.tags()), 3)

    def test_tags_are_off_the_old_one_before_it_goes(self):
        """Nobody has measured what Revit does with a tag that is on an element that is deleted."""
        real, seen = revit.Document.Delete, []
        with mock.patch.object(revit.Document, "Delete", lambda doc, key: seen.append([key.Value in tag.on for tag in self.doc.tags]) or real(doc, key)):
            self.replace(CABINET)
        self.assertEqual(seen, [[True, False, False, False], [False, False, False, False]], "only the one that the window calls lost")

    def test_a_tag_that_goes_all_the_same_is_counted(self):
        real = revit.Document.Delete

        def delete(doc, key):
            gone = real(doc, key)
            doc.elements.pop(self.doc.tags[1].Id.Value, None)
            self.doc.tags[1].IsValidObject = False
            return gone
        with mock.patch.object(revit.Document, "Delete", delete):
            done = self.replace(CABINET)
        self.assertEqual((done["status"], [(row["reason"], row["tags"]) for row in done["rows"]]), ("partial", [("", 1)]))
        self.use(revit.project())
        with mock.patch.object(revit.Document, "Delete", lambda doc, key: real(doc, key) + [self.doc.tags[1].Id]):
            self.assertEqual([row["reason"] for row in self.replace(CABINET)["rows"]], ["Revit would delete a tag that is on the new one already."])

    def test_a_leader_stays_as_it_was(self):
        """From a chair to a stool of another placement, so that the tag's category fits."""
        self.doc.kinds[STOOL].Family.category = self.doc.kinds[STOOL].Category = self.doc.kind_of("Furnitures")       # tagged by the same tags
        self.open(self.doc.chairs[0])
        for one_each in (False, True):
            self.doc.one_each = one_each
            tag = self.tags()[0]
            done = self.replace(STOOL if not one_each else CABINET, tags={})
            self.assertEqual(done["status"], "success")
            if one_each:
                break
            [made] = self.new()
            end, elbow = tag.on[made.Id.Value]
            self.assertEqual((self.script.reader.plain(end), self.script.reader.plain(elbow), self.script.reader.plain(tag.TagHead)), ((10.5, 10, 14), (11, 13, 14), (12, 13, 14)))

    def test_a_tag_that_revit_does_not_move_is_made_again(self):
        self.doc.one_each = True
        old = self.doc.tags[1]
        old.TagOrientation, old.angle = "AnyModelDirection", 0.5
        done = self.replace(CABINET)
        self.assertEqual(done["status"], "success")
        first = self.new()[0]
        [made] = [tag for tag in self.tags() if first.Id.Value in tag.on]
        self.assertNotIn(old, self.tags())
        self.assertEqual((made.kind, made.OwnerViewId, self.script.reader.plain(made.TagHead), made.TagOrientation, made.angle), (old.kind, old.OwnerViewId, (8, 13, 14), "AnyModelDirection", 0.5))

    def test_another_tag_type(self):
        mark, other = [self.doc.tag_kinds[name] for name in ("Mark", "Type Mark")]
        model = self.preview(CABINET, tags={mark.UniqueId: other.UniqueId})
        self.assertEqual([(each["how"], each["to"]) for each in self.group(model)["tags"]], [("other", other.UniqueId), ("moves", ""), ("leaves", "")])
        self.replace(CABINET, tags={mark.UniqueId: other.UniqueId})
        [made] = [tag for tag in self.tags() if tag.kind == other.Id]
        [(end, elbow)] = made.on.values()
        self.assertEqual((made.HasLeader, made.end, self.script.reader.plain(end), self.script.reader.plain(elbow), self.script.reader.plain(made.TagHead)),
                         (True, "Free", (10.5, 10, 14), (11, 13, 14), (12, 13, 14)))

    def test_a_tag_that_cannot_be_made_again(self):
        self.doc.one_each = True
        real = IndependentTag.Create

        def create(doc, kind, *more):
            if doc.events[-1] == "start Replace Element" and doc.modal:
                raise revit.BadArgument("The reference can not be tagged.")
            return real(doc, kind, *more)
        model = self.preview(CABINET)
        with mock.patch.object(IndependentTag, "Create", staticmethod(create)), mock.patch.object(self.window, "_try_out", lambda key, found=self.window.target: found):
            done = self.window.apply(model["revision"])["done"]
        self.assertEqual((done["status"], [(row["reason"], row["tags"]) for row in done["rows"]]), ("partial", [("", 1)]))

    def test_one_that_cannot_be_mirrored(self):
        self.assertEqual(self.group(self.preview(TALL))["mirrored"], 1)
        self.assertEqual(self.replace(TALL)["status"], "success", "the window has said so")
        second = self.new()[1]
        self.near(self.script.reader.plain(second.FacingOrientation), (-1, 0, 0))
        self.assertFalse(second.Mirrored)

    def test_pinned_ones(self):
        self.open(*self.doc.chairs)
        model = self.preview(CABINET)
        self.assertEqual((model["counts"], self.group(model, "left")["why"]), ({"changed": 0, "replaced": 2, "left": 1, "pinned": 1}, "It is pinned."))
        self.assertEqual(self.group(self.preview(CABINET, pinned=True))["pinned"], 1)
        self.replace(CABINET, pinned=True)
        self.assertEqual([each.Pinned for each in self.new()], [False, False, True])
        self.assertEqual([each for each in self.doc.chairs if each in self.doc.all()], [])

    def test_a_door_for_something_that_stands_free(self):
        self.open(self.doc.door)
        self.assertEqual(self.group(self.preview(CABINET))["hosts"], [{"name": "Walls", "count": 1}])
        self.assertEqual(self.replace(CABINET)["status"], "success")

    def test_the_level_when_revit_does_not_say_it(self):
        chair = self.doc.chairs[0]
        chair.LevelId, chair.said = revit.NONE, {}
        for height, level in ((14, 1), (13.9, 0), (40, 1), (-3, 0)):
            chair.point = XYZ(10, 10, height)
            self.assertEqual(self.script.reader.level_of(self.doc, chair), self.doc.levels[level])

    def test_the_window_goes_on_with_the_new_ones(self):
        self.open(*self.doc.chairs)
        self.replace(CABINET)
        self.init = self.window.init_data()
        self.assertEqual([(each["name"], each["count"]) for each in self.init["elements"]], [("Base Cabinet : 24 x 24", 2), ("Task Chair : Black", 1)])
        self.assertEqual((self.init["picked"], self.init["gone"]), (3, 0))
        self.assertEqual(self.replace(RED, pinned=True)["summary"], "Replaced 3 elements", "the two come back as chairs")


class RefusalTests(ToolCase):
    def one(self, reason, name=CABINET, picked=None, status="failed", **state):
        self.open(*(picked or self.doc.chairs[:1]))
        before = self.look()
        done = self.replace(name, **state)
        self.assertEqual((done["status"], [row["reason"] for row in done["rows"]]), (status, [reason]))
        if status == "failed":
            self.assertEqual((self.look(), done["summary"]), (before, "Nothing was replaced"))

    def test_nothing_is_deleted_that_the_window_did_not_list(self):
        self.doc.goes_too = [self.doc.table]
        self.doc.table.Category_ = None
        with mock.patch.object(FamilyInstance, "GetDependentElements", lambda element, wanted: [element.Id, self.doc.table.Id]), \
                mock.patch.object(self.script.reader, "goes_along", lambda *args: []):
            self.one("Revit would delete something else along with it (Furniture).")

    def test_a_new_one_that_does_not_come_out_right(self):
        with mock.patch.object(FamilyInstance, "flipHand", lambda element: False):
            self.one("The new one can't be mirrored.", picked=self.doc.chairs[1:2])
        self.doc.turns = 0.3
        self.open(self.doc.chairs[0])
        self.assertEqual(self.replace(CABINET)["status"], "success", "however it comes out, it is turned")

    def test_a_place_that_is_not_taken(self):
        db = __import__("sys").modules["Autodesk.Revit.DB"]
        with mock.patch.object(db.ElementTransformUtils, "MoveElement", staticmethod(lambda doc, key, way: None)):
            self.one("The new one was not in the same place.")
        with mock.patch.object(db.ElementTransformUtils, "RotateElement", staticmethod(lambda doc, key, axis, angle: None)):
            self.one("The new one was not turned the same way.")

    def test_one_that_revit_refuses_costs_the_others_nothing(self):
        real, seen = revit.Document.Delete, []

        def delete(doc, key):
            seen.append(key)
            if key == self.doc.chairs[0].Id:
                raise revit.Refusal("It can't be deleted.\nAt line 1")
            return real(doc, key)
        with mock.patch.object(revit.Document, "Delete", delete):
            done = self.replace(CABINET)
        self.assertEqual((done["status"], done["summary"], [(row["name"], row["reason"]) for row in done["rows"]]),
                         ("partial", "Replaced 1 of 2 elements", [("Task Chair : Black", "Revit refused: It can't be deleted.")]))
        self.assertEqual((self.doc.chairs[0] in self.doc.all(), self.doc.chairs[1] in self.doc.all(), len(self.new())), (True, False, 1))

    def test_values_that_do_not_stick_are_named(self):
        self.doc.refuses_values = ("Mark",)
        self.open(self.doc.chairs[0])
        done = self.replace(CABINET)
        self.assertEqual((done["status"], done["summary"], done["rows"][0]["lost"]), ("partial", "Replaced 1 element", ["Mark"]))

    def test_warnings_and_errors_of_revit(self):
        self.doc.failures = [("Replace Element", ("Warning", "There are identical instances in the same place."))]
        self.assertEqual(self.replace(CABINET)["warnings"], ["Revit warns: There are identical instances in the same place."] * 2)
        self.use(revit.project())
        self.doc.failures = [("Replace Element", ("Error", "Can't cut the wall."))]
        self.assertEqual([row["reason"] for row in self.replace(CABINET)["rows"]], ["Revit took the change back: Can't cut the wall."] * 2)
        with mock.patch.object(self.script.writer, "_one", side_effect=RuntimeError("It broke.")):
            self.assertEqual(self.replace(CABINET), {"status": "failed", "summary": "Nothing was replaced", "rows": [], "warnings": ["Revit stopped the change: It broke."]})


class WindowTests(ToolCase):
    def test_nothing_happens_when_something_changed(self):
        chair = self.doc.chairs[0]
        for change, name, what in ((lambda: chair.said.update(Mark="7"), None, None),
                                   (lambda: revit.Dimension(self.doc, [chair]), "Task Chair : Black", "Something about it has changed, or about its tags or what hangs on it."),
                                   (lambda: setattr(chair, "is_pinned", True), "Task Chair : Black", "It is pinned."),
                                   (lambda: self.doc.elements.pop(chair.Id.Value), "Task Chair : Black", "It is no longer there.")):
            shown = self.preview(CABINET)
            change()
            self.changed()
            if name is None:
                self.window.plan = None
                continue
            self.assertEqual(self.window.apply(shown["revision"]), {"changed": [{"name": name, "what": what}]})
            with self.assertRaisesRegex(ValueError, "The list has changed"):
                self.window.apply(shown["revision"])
        self.assertEqual([event for event in self.doc.events if event.startswith("commit")], [])
        self.assertEqual((self.window.init_data()["gone"], self.preview(CABINET)["old"]), (1, True))
        shown = self.preview(CABINET)
        self.doc.elements.pop(self.doc.kinds[CABINET].Id.Value)
        self.assertEqual(self.window.apply(shown["revision"])["changed"][-1], {"name": "", "what": "The new type is no longer there."})

    def test_the_project_is_read_again_before_anything_is_done(self):
        for name in (CABINET, RED):
            shown = self.preview(name)
            self.doc.chairs[0].is_pinned = True             # and Revit has not said that anything changed
            self.assertEqual(self.window.apply(shown["revision"]), {"changed": [{"name": "Task Chair : Black", "what": "It is pinned."}]})
            self.doc.chairs[0].is_pinned = False
            self.changed()

    def test_only_the_last_plan_can_be_carried_out(self):
        first = self.preview(CABINET)["revision"]
        second = self.preview(RED)["revision"]
        with self.assertRaisesRegex(ValueError, "The list has changed"):
            self.window.apply(first)
        nothing = self.window.preview({})["revision"]
        for revision in (first, second, nothing, None):
            with self.assertRaisesRegex(ValueError, "The list has changed"):
                self.window.apply(revision)

    def test_where_the_window_can_work(self):
        for change, back, reason in (
                (lambda: setattr(self.script.revit, "doc", revit.Document("Other")), lambda: setattr(self.script.revit, "doc", self.doc), "Another project is active in Revit. Go back to Harbor Library to go on."),
                (lambda: setattr(self.doc, "IsModifiable", True), lambda: setattr(self.doc, "IsModifiable", False), "Revit is busy with this project"),
                (lambda: setattr(self.doc, "IsValidObject", False), lambda: setattr(self.doc, "IsValidObject", True), "is closed. Close this window, too.")):
            revision = self.preview(CABINET)["revision"]
            change()
            for call in (self.window.init_data, lambda: self.window.preview({}), lambda: self.window.apply(revision), self.window.thumbnail):
                with self.assertRaisesRegex(ValueError, reason):
                    call()
            back()

    def test_a_type_without_a_picture(self):
        self.assertEqual([self.window.thumbnail(key) for key in ("", "gone", self.doc.kinds[RED].UniqueId)], ["", "", ""])


class StartTests(unittest.TestCase):
    def start(self, doc, **how):
        alerts, opened = [], []
        with loaded(PROFILE, doc, alerts, **how) as script:
            script.ReplaceElementWindow.show = lambda window: opened.append(window.picked)
            script.main()
            self.assertEqual(len(doc.Application.DocumentChanged.handlers), 0)
        return alerts, opened

    def test_what_is_selected_or_picked(self):
        doc = revit.project()
        chairs, door, tag = doc.chairs, doc.door, doc.tags[0]
        for how, picked in ((dict(selected=chairs[:2] + [tag]), chairs[:2]), (dict(selected=[tag], picks=[door, tag, doc.dimension]), [door]), (dict(picks=chairs), chairs)):
            self.assertEqual(self.start(doc, **how), ([], [[each.UniqueId for each in picked]]))
        self.assertEqual((self.start(doc), self.start(doc, picks=[])), (([], []),) * 2, "Escape, or nothing")
        note = FamilyInstance(doc, doc.tag_kinds["Mark"], (0, 0, 0))            # an annotation
        detail = FamilyInstance(doc, doc.kinds["Oak"], (0, 0, 0))
        detail.OwnerViewId = doc.views[0].Id
        self.assertEqual(self.start(doc, selected=[note, detail], picks=[note, detail]), ([], []))

    def test_when_it_does_not_open(self):
        family, closed = revit.project(), revit.project()
        family.IsFamilyDocument, closed.IsReadOnly = True, True
        for doc, reason in ((family, "Open a project first."), (closed, "This project is read-only")):
            alerts, opened = self.start(doc, selected=doc.chairs)
            self.assertEqual((len(alerts), opened), (1, []))
            self.assertIn(reason, alerts[0])


if __name__ == "__main__":
    unittest.main()
