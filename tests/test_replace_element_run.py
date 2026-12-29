# SPDX-License-Identifier: MIT
"""Replace Element, end to end on the stand-in Revit: reading, trying a type out, the window's calls and the run. What only Revit can answer is in the live list at the end
of the tool's guide."""

from __future__ import annotations

import json
import math
import sys
import types
import unittest
from unittest import mock

from tests.support import revit_replace as revit
from tests.support.replace_element import loaded
from tests.support.revit_replace import XYZ, Asked, FamilyInstance, IndependentTag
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
        self.assertEqual(len(one), len(other))
        for a, b in zip(one, other):
            self.assertAlmostEqual(a, b, 6)

    def place(self, element):
        plain = self.script.reader.plain
        return plain(element.point) + plain(element.HandOrientation) + plain(element.FacingOrientation)

    def cabinet(self, *asks):
        """More parameters for the cabinet."""
        self.doc.kinds[CABINET].Family.asks += asks

    def say(self, element, **said):
        element.said = dict(element.said, **{name.replace("_", " "): value for name, value in said.items()})

    def reasons(self, done):
        return [row["reason"] for row in done["rows"]]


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
        self.assertEqual([(each["name"], each["value"], each["shown"]) for each in reader.values_of(chair)],
                         [("Comments", "", ""), ("Finish", "Oak", "Oak"), ("Mark", "1", "1"), ("Phase Created", self.doc.phase.Id.Value, "New Construction"), ("Phase Demolished", -1, ""), ("Swivel", 0, "0"),
                          ("Workset", 1, "1")], "a zero and an empty text, too, but nothing without a value, and nothing about its place")
        self.assertEqual([(each["name"], each["driven"]) for each in reader.values_of(self.doc.table)], [("Area", True), ("Mark", False), ("Width", False), ("Workset", False)])
        self.doc.kinds["60 x 30"].Family.asks[-1].number = -1012805
        self.assertEqual([each["name"] for each in reader.values_of(self.doc.table)], ["Mark", "Width", "Workset"], "what Revit works out, it works out again")
        self.doc.kinds["Black"].Family.asks += [revit.Asked("Arm Rests", "Integer")]
        chair.said = dict(chair.said, **{"Arm Rests": 1})
        self.assertEqual([each["twice"] for each in reader.values_of(chair) if each["name"] == "Arm Rests"], [True, True])
        self.assertNotIn("named Arm Rests", reader.by_key(chair))

    def test_what_kind_of_value_it_is(self):
        kinds = self.script.reader.keys_of(FamilyInstance(self.doc, self.doc.kinds[DESK], (0, 0, 0)))
        self.assertEqual([kinds[key]["kind"] for key in ("named Width", "revit -1002053", "revit -1001203", "revit -1012103")],
                         ["Double autodesk.spec.aec:length", "Integer autodesk.spec:spec.int64", "String", "ElementId"])
        self.doc.kinds[DESK].Family.asks = [Asked("Style", "ElementId", other=3), Asked("Leg", "ElementId", data="autodesk.revit.category.family:furniture-1.0.0")]
        kinds = self.script.reader.keys_of(FamilyInstance(self.doc, self.doc.kinds[DESK], (0, 0, 0)))
        self.assertEqual(kinds["named Leg"]["kind"], "ElementId autodesk.revit.category.family:furniture")
        self.assertRegex(kinds["named Style"]["kind"], "^ElementId 900[0-9]{3}$", "only the same one takes the keys of a key schedule")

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
        real = self.script.writer.probe
        with mock.patch.object(self.script.writer, "probe", lambda *args: (real(*args), self.changed())[0]):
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

    def test_parts_of_other_things_are_not_offered(self):
        for number, name in enumerate(("Curtain Panels", "Curtain Wall Mullions", "Balusters", "Detail Items", "Profiles")):
            kind = revit.FamilySymbol(self.doc, revit.Family(self.doc, "Part", self.doc.kind_of(name)), "Part {}".format(number))
            part = FamilyInstance(self.doc, kind, (0, 0, 0))
            self.assertFalse(self.script.reader.can_be_picked(part), name)
        self.assertNotIn("Part", [each["family"] for each in self.window.init_data()["types"]])
        with mock.patch.object(FamilyInstance, "Symbol", None), mock.patch.object(FamilyInstance, "Category", self.doc.kind_of("Furniture")):
            self.assertFalse(self.script.reader.can_be_picked(self.doc.chairs[0]))

    def test_pipes_and_circuits(self):
        def connector(connected=False, system=None):
            """Revit doesn't answer both questions for each kind."""
            made = mock.Mock(MEPSystem=system)
            type(made).IsConnected = mock.PropertyMock(**({"side_effect": revit.Refusal("Logical.")} if connected is None else {"return_value": connected}))
            return made
        chair = self.doc.chairs[0]
        for connectors, is_connected in (([], False), ([connector()], False), ([connector(None)], False), ([connector(None), connector(True)], True), ([connector(None, "Power 1")], True)):
            chair.MEPModel = types.SimpleNamespace(ConnectorManager=types.SimpleNamespace(Connectors=connectors))
            self.changed()
            self.assertEqual(self.group(self.preview(CABINET))["connected"], int(is_connected))
        chair.MEPModel = types.SimpleNamespace(ConnectorManager=None)
        self.changed()
        self.assertEqual((self.group(self.preview(CABINET))["connected"], self.group(self.preview(RED), "changed")["connected"]), (0, 0))

    def test_types_that_revit_cannot_place(self):
        self.doc.refuses = {CABINET: "Nothing can be placed here."}
        self.assertEqual(self.group(self.preview(CABINET), "left")["why"], "Revit can't make one of this type (Nothing can be placed here).")
        self.doc.refuses, self.doc.makes_nothing = {}, True
        self.changed()
        self.assertEqual(self.group(self.preview(CABINET), "left")["why"], "Revit can't make one of this type (Revit did not make a new one).")
        self.doc.makes_nothing = False
        self.open(self.doc.chairs[0], self.doc.door)
        model = self.preview(DOOR)
        self.assertEqual([(group["way"], group["name"], group["why"]) for group in model["groups"]], [
            ("changed", "Single Flush : 36 x 84", ""), ("left", "Task Chair : Black", "This type needs a host or a work plane. Only an element that is placed the same way, of the same category, can get it.")])

    def test_what_cannot_be_changed_is_not_tried(self):
        chairs = [FamilyInstance(self.doc, self.doc.kinds["Black"], (number, 0, 14), self.doc.levels[1]) for number in range(5)]
        for chair in chairs[:4]:
            chair.GroupId = revit.ElementId(9)
        real = FamilyInstance.ChangeTypeId

        def change(element, key):
            if element.GroupId != revit.NONE:
                raise revit.Refusal("It is in a group.")
            return real(element, key)
        self.open(*chairs)
        with mock.patch.object(FamilyInstance, "ChangeTypeId", change):
            self.assertEqual(self.preview(RED)["counts"]["changed"], 1)

    def test_a_type_that_somebody_else_is_editing(self):
        """A look at a type that isn't used yet borrows it."""
        self.doc.IsWorkshared = True
        self.doc.borrowed += [self.doc.kinds[CABINET].Id, self.doc.kinds[TALL].Id]
        self.assertEqual(self.group(self.preview(CABINET), "left")["why"], "Someone else is editing this type, which isn't used anywhere yet.")
        self.assertEqual(self.preview(TALL)["counts"]["replaced"], 2, "one that is used can be placed")
        number = len(self.doc.events)
        self.doc.borrowed.append(self.doc.kinds[RED].Id)
        self.changed()
        self.assertEqual(self.group(self.preview(RED), "left")["why"], "Someone else is editing this type, which isn't used anywhere yet.")
        self.assertEqual(len(self.doc.events), number, "nor is it given to one")
        self.assertTrue(all(event.startswith(("start", "roll")) or "look" in event for event in self.doc.events), self.doc.events)

    def test_a_type_is_seen_on_one_that_can_have_it(self):
        self.doc.chairs[0].GroupId = revit.ElementId(9)
        self.changed()
        model = self.preview(RED)
        self.assertEqual([(group["way"], group["lost"]) for group in model["groups"]], [("changed", []), ("left", [])])
        self.doc.chairs[0].GroupId = revit.NONE
        real = FamilyInstance.ChangeTypeId

        def change(element, key):
            if element is self.doc.chairs[0]:
                raise revit.Refusal("Not this one.")
            return real(element, key)
        with mock.patch.object(FamilyInstance, "ChangeTypeId", change):
            self.changed()
            self.assertEqual(self.preview(RED)["counts"]["changed"], 2)
        with mock.patch.object(FamilyInstance, "ChangeTypeId", side_effect=revit.Refusal("None of them.")):
            self.changed()
            self.assertEqual(self.group(self.preview(RED), "left")["why"], "Revit can't give them this type (None of them).")

    def test_what_stays_and_what_does_not_in_one_plan(self):
        """A chair is changed to a stool, and a cabinet is replaced by one."""
        cabinet = FamilyInstance(self.doc, self.doc.kinds[CABINET], (40, 10, 14), self.doc.levels[1], Finish="Ash", Width=3.0)
        self.open(self.doc.chairs[0], cabinet)
        model = self.preview(STOOL)
        self.assertEqual([(group["way"], group["name"], [each["name"] for each in group["lost"]]) for group in model["groups"]],
                         [("replaced", "Base Cabinet : 24 x 24", ["Width"]), ("changed", "Task Chair : Black", [])])
        self.doc.refuses = {STOOL: "Nothing can be placed here."}
        self.changed()
        self.assertEqual([(group["way"], [each["name"] for each in group["lost"]]) for group in self.preview(STOOL)["groups"]], [("changed", []), ("left", [])],
                         "what the type has is seen on the one that is changed")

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
        self.assertEqual([(each["name"], each["why"], each["count"]) for each in self.group(model, "changed")["lost"]], [("Swivel", "The new type doesn't have it.", 1)], "the first one doesn't swivel")
        self.assertEqual(self.replace(DESK)["status"], "success")

    def test_a_value_of_another_kind(self):
        """Revit doesn't keep it, and a text can't be given to a number."""
        for name, kind in (("Black", "String"), (DESK, "Integer")):
            self.doc.kinds[name].Family.asks += [Asked("Grade", kind)]
        self.say(self.doc.chairs[0], Grade="A-Plus")
        self.open(self.doc.chairs[0])
        self.assertEqual([(each["name"], each["why"]) for each in self.group(self.preview(DESK), "changed")["lost"]], [("Grade", "It is another kind of value there.")])
        self.assertEqual(self.replace(DESK)["status"], "success")

    def test_one_that_gets_another_id(self):
        """Autodesk says that Revit makes another element of some when their type is changed."""
        old, real = self.doc.chairs[0], FamilyInstance.ChangeTypeId
        other = FamilyInstance(self.doc, self.doc.kinds[RED], (10, 10, 14), self.doc.levels[1])

        def change(element, key):
            real(element, key)
            other.point = element.point
            return other.Id
        self.open(old)
        with mock.patch.object(FamilyInstance, "ChangeTypeId", change):
            self.assertEqual((self.replace(RED)["status"], self.new()), ("success", [other]))
        self.assertEqual(other.said["Mark"], "1")

    def test_values_that_it_has_twice(self):
        self.doc.kinds["Black"].Family.asks += [revit.Asked("Arm Rests", "Integer")]
        self.doc.chairs[0].said = dict(self.doc.chairs[0].said, **{"Arm Rests": 1})
        self.assertEqual(self.group(self.preview(RED), "changed")["lost"], [])
        self.assertEqual(self.replace(RED)["status"], "success", "they stay where they are")
        self.assertEqual([(each["name"], each["why"]) for each in self.group(self.preview(TALL))["lost"]][:1], [("Arm Rests", "The new type doesn't have it.")])
        self.assertEqual(self.replace(TALL)["status"], "success")

    def test_a_door_in_a_wall(self):
        self.open(self.doc.door)
        self.assertEqual(self.group(self.preview(DOOR), "changed")["hosts"], [])
        self.assertEqual(self.replace(DOOR)["status"], "success")
        self.assertEqual((self.doc.door.Symbol._name, self.doc.door.Host._name, len(self.tags())), (DOOR, "Basic Wall", 4))

    def test_one_that_moves(self):
        revision = self.preview(RED)["revision"]
        self.doc.slips = True
        done = self.window.apply(revision)["done"]
        self.assertEqual((done["status"], self.reasons(done)), ("failed", ["It did not stay in its place."] * 2))
        self.assertEqual([each.Symbol._name for each in self.doc.chairs], ["Black"] * 3)
        self.changed()
        self.assertEqual(self.group(self.preview(RED), "left")["why"], "Revit can't give them this type (It did not stay in its place).", "seen before anything is done")
        self.doc.slips = False
        self.changed()
        revision = self.preview(RED)["revision"]
        with mock.patch.object(FamilyInstance, "ChangeTypeId", lambda element, key: None):
            self.assertEqual(self.reasons(self.window.apply(revision)["done"]), ["Revit did not give it the new type."] * 2)


class ReplaceTests(ToolCase):
    """Across categories."""

    def test_what_the_window_says_first(self):
        model = self.preview(CABINET)
        group = self.group(model)
        self.assertEqual((group["name"], group["type_mark"], group["count"], model["target"]), ("Task Chair : Black", "FRN-14", 2, {"name": "Base Cabinet : 24 x 24", "category": "Casework", "type_mark": "CSW-03"}))
        self.assertEqual([(each["name"], each["why"], each["count"], each["shown"]) for each in group["lost"]], [("Swivel", "It is another kind of value there.", 1, ["1"])],
                         "the other one doesn't swivel")
        self.assertEqual([(each["type_name"], each["how"], each["why"], each["count"]) for each in group["tags"]], [
            ("Furniture Tag : Mark", "lost", NO_FIT, 1), ("Any Tag : Type Mark, any", "moves", "", 1), ("Furniture Tag : Mark", "leaves", NO_FIT, 1)])
        self.assertEqual((group["goes"], group["mirrored"], group["hosts"]), ([{"name": "Dimensions", "count": 1}], 0, []))
        self.assertEqual([each["name"] for each in model["tag_types"]], ["Any Tag : Type Mark, any", "Casework Tag : Type Mark"])

    def test_the_new_ones_stand_where_the_old_ones_stood(self):
        """However Revit counts the height, and whatever lifts what stands on a level."""
        for adds_level, offset, control in ((True, "Elevation from Level", 0), (False, "Elevation from Level", 0), (True, "Offset from Host", 0), (True, None, 0), (True, "Elevation from Level", 1.5)):
            self.use(revit.project())
            self.doc.adds_level, self.doc.offset, self.doc.kinds[CABINET].Family.control = adds_level, offset, XYZ(control, 0, 0)
            self.doc.chairs[0].point = XYZ(10, 10, 16.25)
            self.changed()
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
        self.assertEqual(first, {"Mark": "1", "Comments": "By the window", "Finish": "Oak", "Phase Created": phase, "Phase Demolished": -1}, "and not its height, its level or its type")
        self.assertEqual(second, {"Mark": "2", "Finish": "Oak", "Phase Created": phase, "Phase Demolished": -1})

    def test_a_box_that_is_not_checked_stays_so(self):
        self.doc.kinds["Black"].Family.asks += [Asked("Lockable", "Integer"), Asked("Shelf Offset", "Double"), Asked("Note"), Asked("Wood", "ElementId")]
        self.cabinet(Asked("Lockable", "Integer", start=1), Asked("Shelf Offset", "Double", start=1.5), Asked("Note", start="TBD"), Asked("Wood", "ElementId", start=self.doc.phase.Id))
        chair = self.doc.chairs[0]
        self.say(chair, Lockable=0, Shelf_Offset=0.0, Note="", Wood=revit.NONE)
        self.open(chair)
        self.assertEqual(self.group(self.preview(CABINET))["lost"], [])
        self.assertEqual(self.replace(CABINET)["status"], "success")
        [made] = self.new()
        self.assertEqual([made.said[name] for name in ("Lockable", "Shelf Offset", "Note")] + [made.said["Wood"].Value], [0, 0.0, "", -1])

    def test_values_that_mean_something_else(self):
        self.doc.kinds["Black"].Family.asks += [Asked("Slope", "Double"), Asked("Style", "ElementId"), Asked("Depth", "Double", read_only=True, start=3.0)]
        self.cabinet(Asked("Slope", "Double", data="autodesk.spec.aec:angle-2.0.0"), Asked("Style", "ElementId", other=1), Asked("Depth", "Double", start=2.0))
        chair = self.doc.chairs[0]
        self.say(chair, Slope=0.25, Style=self.doc.phase.Id)
        self.open(chair)
        other = "It is another kind of value there."
        self.assertEqual([(each["name"], each["why"]) for each in self.group(self.preview(CABINET))["lost"]], [("Depth", "The old type set it itself."), ("Slope", other), ("Style", other)])
        self.assertEqual(self.replace(CABINET)["status"], "success")
        self.assertFalse({"Slope", "Style", "Depth"} & set(self.new()[0].said))

    def test_a_value_that_another_one_changes(self):
        """Each was written and stuck, but one is no longer there in the end."""
        self.doc.follow = (("Mark", "Comments"),)
        self.open(self.doc.chairs[0])
        done = self.replace(CABINET)
        self.assertEqual((done["status"], [row["lost"] for row in done["rows"]], self.new()[0].said["Comments"]), ("partial", [["Comments"]], "1"))
        self.assertEqual(self.preview(STOOL)["primary"]["enabled"], True)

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
        self.assertEqual(seen[1::2], [[True, False, False, False], [False, False, False, False]], "only the one that the window calls lost")
        self.assertEqual(seen[::2], seen[1::2], "each is tried first")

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
            self.assertEqual(self.reasons(self.replace(CABINET)), ["Revit would delete a tag that has to stay.", "Revit would delete something else along with it (Multi-Category Tags)."])
        self.use(revit.project())
        with mock.patch.object(revit.Document, "Delete", lambda doc, key: real(doc, key) + [self.doc.tags[2].Id]):
            self.open(self.doc.chairs[1])
            self.assertEqual(self.reasons(self.replace(CABINET)), ["Revit would delete a tag that has to stay."], "the one that stays on the table")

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

    def test_a_tag_that_two_share_and_that_cannot_be_on_both(self):
        self.doc.one_each = True
        shared = self.doc.tags[1]
        shared.on = {chair.Id.Value: (None, None) for chair in self.doc.chairs[:2]}
        self.changed()
        done = self.replace(CABINET)
        self.assertEqual([(row["reason"], row["notes"], row["tags"]) for row in done["rows"]], [("", ["A tag that is on other elements, too, is a tag of its own here now."], 0)])
        first, second = self.new()
        self.assertEqual(sorted(list(tag.on) for tag in self.tags() if tag.kind == shared.kind), [[first.Id.Value], [second.Id.Value]])
        self.use(revit.project())
        self.doc.one_each = True
        self.doc.tags[1].on = {element.Id.Value: (None, None) for element in (self.doc.chairs[0], self.doc.table)}
        self.open(self.doc.chairs[0])
        self.assertEqual(self.replace(CABINET)["rows"][0]["notes"], ["A tag that is on other elements, too, is a tag of its own here now."])
        self.assertEqual(list(self.doc.tags[1].on), [self.doc.table.Id.Value], "and it stays there")

    def test_one_tag_on_two_that_are_replaced(self):
        mark, other = [self.doc.tag_kinds[name] for name in ("Mark", "Type Mark")]
        for tags, why, number in (({}, "lost", 0), ({mark.UniqueId: other.UniqueId}, "other", 1)):
            self.use(revit.project())
            mark, other = [self.doc.tag_kinds[name] for name in ("Mark", "Type Mark")]
            shared = self.doc.tags[2]
            shared.on = {chair.Id.Value: (None, XYZ(1, 2, 14)) for chair in self.doc.chairs[:2]}
            self.doc.elements.pop(self.doc.tags[0].Id.Value)
            self.changed()
            tags = {mark.UniqueId: other.UniqueId} if number else {}
            self.assertEqual([(tag["how"], tag["count"]) for tag in self.group(self.preview(CABINET, tags=tags))["tags"] if tag["type"] == mark.UniqueId], [(why, 1)])
            self.assertEqual(self.replace(CABINET, tags=tags)["status"], "success")
            self.assertNotIn(shared, self.tags())
            made = [tag for tag in self.tags() if tag.kind == other.Id]
            self.assertEqual([sorted(tag.on) for tag in made], [[each.Id.Value for each in self.new()]] * number, "one tag on both again")
            self.assertEqual([look[1] is not None for tag in made for look in tag.on.values()], [True, True] * number)

    def test_a_tag_on_two_of_which_one_stays(self):
        """The second one is refused. It keeps the tag, and the first one has its own."""
        mark, other = [self.doc.tag_kinds[name] for name in ("Mark", "Type Mark")]
        first, second = self.doc.chairs[:2]
        shared = self.doc.tags[2]
        shared.on = {chair.Id.Value: (None, None) for chair in (first, second)}
        self.changed()
        real = revit.Document.Delete

        def delete(doc, key):
            if key == second.Id:
                raise revit.Refusal("Not this one.")
            return real(doc, key)
        with mock.patch.object(revit.Document, "Delete", delete):
            done = self.replace(CABINET, tags={mark.UniqueId: other.UniqueId})
        self.assertEqual((self.reasons(done), list(shared.on), shared in self.tags()), (["Revit refused: Not this one."], [second.Id.Value], True))

    def test_a_tag_that_goes_with_one_of_its_elements(self):
        """Nobody has measured whether Revit deletes a tag with the first thing that it is on. It is taken off before."""
        self.doc.one_each, real = True, revit.Document.Delete
        shared = self.doc.tags[1]
        shared.on = {element.Id.Value: (None, None) for element in (self.doc.chairs[0], self.doc.table)}
        self.open(self.doc.chairs[0])

        def delete(doc, key):
            on_it = [tag for tag in self.tags() if key.Value in tag.on]
            gone = real(doc, key)
            for tag in on_it:
                doc.elements.pop(tag.Id.Value, None)
            return gone + [tag.Id for tag in on_it if tag.Id not in gone]
        with mock.patch.object(revit.Document, "Delete", delete):
            self.assertEqual(self.reasons(self.replace(CABINET)), [""])
        self.assertEqual((shared in self.tags(), list(shared.on)), (True, [self.doc.table.Id.Value]))

    def test_a_tag_that_goes_before_its_turn(self):
        shared, real, seen = self.doc.tags[1], revit.Document.Delete, []
        shared.on = {chair.Id.Value: (None, None) for chair in self.doc.chairs[:2]}
        self.changed()

        def delete(doc, key):
            gone = real(doc, key)
            seen.append(key)
            if len(seen) == 2:              # the first is only tried
                doc.elements.pop(shared.Id.Value)
            return gone
        with mock.patch.object(revit.Document, "Delete", delete):
            self.assertEqual([row["tags"] for row in self.replace(CABINET)["rows"]], [1, 1])

    def test_a_tag_that_is_on_something_else_in_the_end_stays(self):
        lost, real = self.doc.tags[0], revit.Document.Delete

        def delete(doc, key):
            gone = real(doc, key)
            if key == self.doc.chairs[0].Id:
                doc.elements[lost.Id.Value], lost.on = lost, {self.doc.table.Id.Value: (None, None)}
            return gone
        with mock.patch.object(revit.Document, "Delete", delete):
            self.replace(CABINET)
        self.assertIn(lost, self.tags())

    def test_a_tag_that_revit_leaves_on_nothing(self):
        """When Revit doesn't delete a tag with the last thing that it is on, the tool does."""
        lost, real = self.doc.tags[0], revit.Document.Delete

        def delete(doc, key):
            there = lost in doc.all()
            gone = real(doc, key)
            if there and key == self.doc.chairs[0].Id:
                doc.elements[lost.Id.Value], lost.on = lost, {}
                return [each for each in gone if each != lost.Id]
            return gone
        with mock.patch.object(revit.Document, "Delete", delete):
            self.assertEqual(self.replace(CABINET)["status"], "success")
        self.assertNotIn(lost, self.tags())

    def test_a_tag_on_two_faces_and_one_on_something_in_a_link(self):
        self.doc.tags[0].faces, self.doc.tags[1].links = 2, 1
        self.changed()
        self.preview(CABINET)
        self.assertEqual([len(row["tags"]) for row in self.window.plan["rows"]], [2, 1], "each once")
        self.assertEqual([(tag["how"], tag["count"]) for tag in self.group(self.preview(CABINET))["tags"]], [("lost", 1), ("moves", 1), ("leaves", 1)])
        self.doc.tags[0].links = 1
        self.changed()
        self.assertEqual([(tag["how"], tag["count"]) for tag in self.group(self.preview(CABINET))["tags"]], [("leaves", 2), ("moves", 1)], "it stays on what is in the link")
        self.assertEqual(self.replace(CABINET)["status"], "success")
        self.assertEqual((self.doc.tags[0] in self.tags(), self.doc.tags[0].on, list(self.doc.tags[1].on)), (True, {}, [self.new()[0].Id.Value]))

    def test_material_tags_and_keynotes(self):
        by_hand = "Material tags and keynotes have to be placed again."
        self.doc.tags[1].IsMaterialTag = True
        keynote = revit.FamilySymbol(self.doc, revit.Family(self.doc, "Keynote Tag", self.doc.kind_of("Keynote Tags", "Annotation", True), "Invalid"), "Keynote")
        IndependentTag(self.doc, keynote, self.doc.views[0].Id, self.doc.chairs[:1], XYZ(1, 1, 14))
        self.changed()
        model = self.preview(CABINET, tags={keynote.UniqueId: self.doc.tag_kinds["Type Mark"].UniqueId})
        self.assertEqual(sorted((tag["type_name"], tag["why"]) for tag in self.group(model)["tags"] if tag["how"] == "lost"),
                         [("Any Tag : Type Mark, any", by_hand), ("Furniture Tag : Mark", NO_FIT), ("Keynote Tag : Keynote", by_hand)])
        self.assertNotIn("Keynote Tag : Keynote", [each["name"] for each in model["tag_types"]])
        self.assertEqual(self.replace(CABINET)["status"], "success")

    def test_a_tag_that_belongs_to_another_annotation(self):
        self.doc.tags[1].MultiReferenceAnnotationId = revit.ElementId(5)
        self.changed()
        self.assertEqual([(tag["how"], tag["why"]) for tag in self.group(self.preview(CABINET))["tags"]][1], ("lost", "It belongs to another annotation."))

    def test_a_tag_type_that_nobody_uses_is_not_tried(self):
        """To try it would borrow it. One that is in use says the same."""
        family = self.doc.tag_kinds["Type Mark"].Family
        self.doc.tag_kinds["Type Mark"].IsActive = False
        revit.FamilySymbol(self.doc, family, "Type Mark, large")
        used, real = [], revit.FamilySymbol.Activate
        with mock.patch.object(revit.FamilySymbol, "Activate", lambda kind: used.append(kind._name) or real(kind)):
            self.changed()
            self.assertIn("Casework Tag : Type Mark", [each["name"] for each in self.preview(CABINET)["tag_types"]])
        self.assertEqual(used, [CABINET])

    def test_which_tag_types_fit(self):
        """What a tag of any category can be on depends on its label, so each such family is tried."""
        other = revit.FamilySymbol(self.doc, revit.Family(self.doc, "Any Number", self.doc.kind_of("Multi-Category Tags"), "Invalid"), "Number", is_active=False)
        fits = lambda: [each["name"] for each in self.preview(CABINET)["tag_types"]]
        both = ["Any Number : Number", "Any Tag : Type Mark, any", "Casework Tag : Type Mark"]
        self.changed()
        self.assertEqual((fits(), other.IsActive), (both, False), "also one that isn't used yet")
        for name, left in (("Number", both[1:]), ("Type Mark, any", [both[0], both[2]])):
            self.doc.unfit = (name,)
            self.changed()
            self.assertEqual(fits(), left)
        self.assertEqual([tag["how"] for tag in self.group(self.preview(CABINET))["tags"]], ["lost", "lost", "leaves"])

    def test_in_which_views_a_tag_is_tried(self):
        view, plan = revit.View3D(self.doc, "Lobby 3D"), self.doc.views[0]
        self.doc.tags[0].OwnerViewId = self.doc.tags[1].OwnerViewId = view.Id
        self.open(self.doc.chairs[0])
        for locked, number in ((False, 0), (True, 2)):
            view.IsLocked = locked
            self.changed()
            self.assertEqual(len(self.preview(CABINET)["tag_types"]), number)
        view.IsLocked = False
        more = [revit.View3D(self.doc, "3D {}".format(number)) for number in range(3)]
        for each in more + [plan]:
            IndependentTag(self.doc, self.doc.tag_kinds["Mark"], each.Id, self.doc.chairs[:1], XYZ(1, 1, 14))
        self.changed()
        self.assertEqual(len(self.preview(CABINET)["tag_types"]), 2, "3D views that aren't locked don't count")
        self.doc.views[1].phase = revit.Element(self.doc, "Existing")
        IndependentTag(self.doc, self.doc.tag_kinds["Mark"], self.doc.views[1].Id, self.doc.chairs[:1], XYZ(1, 1, 14))
        plan.phase, self.doc.views[1].phase = self.doc.views[1].phase, None
        self.changed()
        self.assertEqual(len(self.preview(CABINET)["tag_types"]), 2, "one view may not show it, and another does")
        plan.phase = None
        self.open(*self.doc.chairs[:2])
        self.assertEqual((len(self.preview(CABINET)["tag_types"]), self.doc.tags[2].OwnerViewId), (2, plan.Id), "the view of the other chair")
        self.open(self.doc.chairs[2])
        self.assertEqual((self.preview(CABINET)["tag_types"], self.group(self.preview(CABINET, pinned=True))["tags"]), ([], []), "no tags, so nothing to try")

    def test_a_tag_is_tried_where_it_can_be(self):
        """A plan shows what is in its range. The new one has to stand where one stands that has a tag there."""
        self.doc.views[0].range = self.doc.views[1].range = (13, 15)
        self.doc.chairs[2].is_pinned = False
        self.open(self.doc.chairs[2], self.doc.chairs[0])
        self.assertEqual(len(self.preview(CABINET)["tag_types"]), 2)
        IndependentTag(self.doc, self.doc.tag_kinds["Mark"], revit.View3D(self.doc, "3D").Id, self.doc.chairs[2:], XYZ(1, 1, 1))
        self.changed()
        self.assertEqual(len(self.preview(CABINET)["tag_types"]), 2, "a tag in a 3D view that isn't locked is no help")

    def test_a_text_that_was_emptied(self):
        """Nobody has measured whether Revit then says that there is no value."""
        self.cabinet(Asked("Note", start="TBD"))
        self.doc.kinds["Black"].Family.asks += [Asked("Note")]
        self.say(self.doc.chairs[0], Note="")
        self.open(self.doc.chairs[0])
        with mock.patch.object(revit.Parameter, "HasValue", property(lambda parameter: parameter.value not in (None, ""))):
            chair_says = [each for each in self.script.reader.values_of(self.doc.chairs[0]) if each["name"] == "Note"]
        self.assertEqual(chair_says, [])
        revision = self.preview(CABINET)["revision"]
        with mock.patch.object(self.script.reader, "read", lambda doc, keys, read=self.window.elements: read),                 mock.patch.object(revit.Parameter, "HasValue", property(lambda parameter: parameter.value not in (None, ""))):
            self.assertEqual(self.window.apply(revision)["done"]["status"], "success")
        self.assertEqual(self.new()[0].said["Note"], "")

    def test_an_element_of_another_phase(self):
        """A new one gets the phase of the active view. The view of the tag doesn't show it before it has its own."""
        old = revit.Element(self.doc, "Existing")
        for chair in self.doc.chairs[:2]:
            self.say(chair, Phase_Created=old.Id, Phase_Demolished=self.doc.phase.Id)
        self.doc.views[0].phase = self.doc.views[1].phase = old
        self.doc.phase_now = self.doc.phase
        self.changed()
        self.assertEqual([tag["how"] for tag in self.group(self.preview(CABINET))["tags"]], ["lost", "moves", "leaves"])
        self.assertEqual(self.replace(CABINET), {"status": "success", "summary": "Replaced 2 elements", "rows": [], "warnings": []})
        first = self.new()[0]
        self.assertEqual((first.said["Phase Created"], first.said["Phase Demolished"], list(self.doc.tags[1].on)), (old.Id, self.doc.phase.Id, [first.Id.Value]))

    def test_a_leader_that_runs_another_way(self):
        self.doc.kinds[STOOL].Family.category = self.doc.kinds[STOOL].Category = self.doc.kind_of("Furnitures")
        self.open(self.doc.chairs[0])
        with mock.patch.object(IndependentTag, "SetLeaderElbow", side_effect=revit.Refusal("No.")):
            done = self.replace(STOOL)
        self.assertEqual((done["status"], [(row["reason"], row["notes"]) for row in done["rows"]]), ("partial", [("", ["The leader of a tag runs another way now."])]))

    def test_a_leader_that_is_attached_stays_attached(self):
        mark, other = [self.doc.tag_kinds[name] for name in ("Mark", "Type Mark")]
        chair = self.doc.chairs[0]
        self.doc.tags[0].end, self.doc.tags[0].on = "Attached", {chair.Id.Value: (None, XYZ(11, 13, 14))}
        self.open(chair)
        self.replace(CABINET, tags={mark.UniqueId: other.UniqueId})
        [made] = [tag for tag in self.tags() if tag.kind == other.Id]
        [(end, elbow)] = made.on.values()
        self.assertEqual((made.end, end, self.script.reader.plain(elbow)), ("Attached", None, (11, 13, 14)))

    def test_a_tag_type_that_is_no_longer_there(self):
        mark, other = [self.doc.tag_kinds[name] for name in ("Mark", "Type Mark")]
        revision = self.preview(CABINET, tags={mark.UniqueId: other.UniqueId})["revision"]
        self.doc.elements.pop(other.Id.Value)
        self.changed()
        self.assertEqual([each["what"] for each in self.window.apply(revision)["changed"]], ["Something is different about its tags."])
        self.assertEqual([tag["how"] for tag in self.group(self.preview(CABINET, tags={mark.UniqueId: self.doc.kinds[DESK].UniqueId}))["tags"]], ["lost", "moves", "leaves"], "a desk is no tag")

    def test_what_is_nested_in_it(self):
        chair = self.doc.chairs[0]
        chair.parts = [FamilyInstance(self.doc, self.doc.kinds[STOOL], (10, 10, 14), self.doc.levels[1])]
        chair.parts[0].SuperComponent = chair
        inner = FamilyInstance(self.doc, self.doc.kinds[STOOL], (10, 10, 14), self.doc.levels[1])
        chair.parts[0].parts = [inner]
        IndependentTag(self.doc, self.doc.tag_kinds["Mark"], self.doc.views[0].Id, chair.parts, XYZ(1, 1, 14))
        revit.Dimension(self.doc, [chair.parts[0], self.doc.table])
        self.open(chair)
        self.assertEqual(self.group(self.preview(CABINET))["goes"], [{"name": "Furniture Tags", "count": 1}, {"name": "Nested families", "count": 2}, {"name": "Dimensions", "count": 1}])
        self.assertEqual(self.replace(CABINET)["status"], "success")
        self.use(revit.project())
        chair = self.doc.chairs[0]
        chair.parts = [FamilyInstance(self.doc, self.doc.kinds[STOOL], (10, 10, 14), self.doc.levels[1])]
        over_both = revit.Dimension(self.doc, [chair, chair.parts[0], self.doc.table, self.doc.door.Host])
        self.open(chair)
        self.assertEqual(self.group(self.preview(CABINET))["goes"], [{"name": "Nested families", "count": 1}, {"name": "Dimension segments", "count": 1}])
        self.assertEqual(len(self.window.plan["rows"][0]["goes"]), 2, "it is one dimension")
        over_both.goes_with = lambda number: True               # Revit says that all of it goes
        self.changed()
        self.assertEqual(self.group(self.preview(CABINET))["goes"], [{"name": "Dimensions", "count": 1}, {"name": "Nested families", "count": 1}])

    def test_dimensions_that_go_and_those_that_get_shorter(self):
        chairs, table, wall = self.doc.chairs, self.doc.table, self.doc.door.Host
        self.doc.elements.pop(self.doc.dimension.Id.Value)
        between, long, spot = revit.Dimension(self.doc, [chairs[0], chairs[1], wall]), revit.Dimension(self.doc, [chairs[0], table, wall]), revit.Dimension(self.doc, chairs[1:2], "Spot Elevations")
        self.changed()
        model = self.preview(CABINET)
        self.assertEqual(sorted((each["name"], each["count"]) for each in model["deletes"]), [("Dimension segments", 1), ("Dimensions", 1), ("Spot Elevations", 1), ("Tags", 1)])
        self.assertEqual(self.replace(CABINET)["status"], "success")
        self.assertEqual([each in self.doc.all() for each in (between, long, spot)], [False, True, False])
        self.use(revit.project())
        long = revit.Dimension(self.doc, [self.doc.chairs[0], self.doc.table, self.doc.door.Host])
        self.open(self.doc.chairs[0])
        self.doc.goes_too = [long]
        self.assertEqual(self.reasons(self.replace(CABINET)), ["Revit would delete something else along with it (Dimensions)."], "the window only spoke of a segment")

    def test_one_that_hangs_head_down(self):
        light = self.doc.chairs[0]
        light.over, light.HandOrientation, light.FacingOrientation = True, XYZ(1, 0, 0), XYZ(0, -1, 0)
        self.open(light)
        self.assertEqual([self.group(self.preview(name))[flag] for name in (CABINET, TALL) for flag in ("upside_down", "mirrored")], [1, 0, 1, 0])
        self.assertEqual(self.replace(CABINET)["status"], "success")
        [made] = self.new()
        self.near(self.place(made), (10, 10, 14, -1, 0, 0, 0, -1, 0))
        self.assertFalse(made.Mirrored)
        self.use(revit.project())
        light = self.doc.chairs[0]
        light.over, light.HandOrientation, light.FacingOrientation = True, XYZ(1, 0, 0), XYZ(0, 1, 0)       # and mirrored
        self.open(light)
        self.replace(CABINET)
        self.near(self.place(self.new()[0]), (10, 10, 14, -1, 0, 0, 0, 1, 0))
        self.use(revit.project())
        self.doc.chairs[0].over = True
        self.open(self.doc.chairs[0])
        with mock.patch.object(sys.modules["Autodesk.Revit.DB"].ElementTransformUtils, "RotateElement", staticmethod(lambda doc, key, axis, angle: None)):
            self.assertEqual(self.reasons(self.replace(CABINET)), ["The new one was not turned the same way."])

    def test_what_stands_on_a_floor(self):
        """A family without a host can have a floor as its host, too, and then goes up and down with it."""
        floor = revit.Element(self.doc, "Concrete 6 in")
        floor.Category = self.doc.kind_of("Floors")
        for takes, hosts, host in ((True, [], floor), (False, [{"name": "Floors", "count": 1}], self.doc.levels[1])):
            self.use(self.doc)
            first, second = FamilyInstance(self.doc, self.doc.kinds["Black"], (1, 1, 14), self.doc.levels[1]), FamilyInstance(self.doc, self.doc.kinds["Black"], (2, 1, 14), self.doc.levels[1])
            for on_it, other in ((first, second), (second, first)):
                on_it.Host, other.Host, self.doc.on_floors = floor, None, takes
                self.open(first, second)
                self.assertEqual(self.group(self.preview(CABINET))["hosts"], hosts)
            self.assertEqual(self.replace(CABINET)["status"], "success")
            self.assertEqual([each.Host for each in self.new()], [None if takes else host, host])
        self.doc.on_floors = True
        chair = FamilyInstance(self.doc, self.doc.kinds["Black"], (1, 1, 14), self.doc.levels[1])
        chair.Host = floor
        self.open(chair)
        revision = self.preview(CABINET)["revision"]
        self.doc.on_floors = False
        self.assertEqual(self.window.apply(revision)["done"]["rows"][0]["notes"], ["It no longer follows the floor that it stood on."], "which the window didn't say")

    def test_a_project_without_levels_and_a_foundation(self):
        self.doc.kinds[CABINET].Family.category = self.doc.kinds[CABINET].Category = self.doc.kind_of("Structural Foundations")
        self.open(self.doc.chairs[0])
        self.assertEqual((self.replace(CABINET)["status"], set(self.doc.used)), ("success", {"Footing"}))
        self.doc.used.clear()
        for level in self.doc.levels:
            self.doc.elements.pop(level.Id.Value)
        self.open(self.doc.chairs[1])
        self.assertEqual((self.replace(TALL)["status"], set(self.doc.used), self.new()[0].LevelId), ("success", {"NonStructural"}, revit.NONE))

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
        self.doc.mirrors = False
        self.assertEqual(self.group(self.preview(TALL))["mirrored"], 1)
        self.assertEqual(self.replace(TALL)["status"], "success", "the window has said so")
        second = self.new()[1]
        self.near(self.script.reader.plain(second.FacingOrientation), (-1, 0, 0))
        self.assertFalse(second.Mirrored)

    def test_families_without_a_control_are_mirrored_all_the_same(self):
        for flips, mirrors in ((False, True), ("facing", False), (True, False)):
            self.use(revit.project())
            self.doc.kinds[TALL].Family.flips, self.doc.mirrors = flips, mirrors
            old = [self.place(each) for each in self.doc.chairs[:2]]
            self.assertEqual(self.group(self.preview(TALL))["mirrored"], 0)
            self.assertEqual(self.replace(TALL)["status"], "success")
            for made, place in zip(self.new(), old):
                self.near(self.place(made), place)
        self.use(revit.project())
        with mock.patch.object(FamilyInstance, "flipHand", lambda element: True):
            self.assertEqual((self.replace(CABINET)["status"], self.new()[1].Mirrored), ("success", True), "a control that does nothing")
        self.use(revit.project())
        with mock.patch.object(sys.modules["Autodesk.Revit.DB"].ElementTransformUtils, "MirrorElements", staticmethod(lambda doc, keys, plane, copies: None)):
            self.assertEqual(self.group(self.preview(TALL))["mirrored"], 1, "a mirror that does nothing")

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
        self.one("Revit would delete something else along with it (Furniture).")
        self.assertIn(self.doc.table, self.doc.all())
        self.doc.goes_too = [revit.Kept(self.doc, [self.doc.table])]
        self.assertEqual(self.replace(CABINET)["status"], "success", "what Revit keeps for itself has no name")
        self.assertIn("Replace Element: Kept goes along, which has no category", self.script.logged)

    def test_a_new_one_that_does_not_come_out_right(self):
        looked = self.script.writer._look_at
        with mock.patch.object(self.script.writer, "_look_at", lambda *args, **more: dict(looked(*args), flips=True)), \
                mock.patch.object(FamilyInstance, "flipHand", lambda element: False):
            self.doc.mirrors = False
            self.one("The new one can't be mirrored.", picked=self.doc.chairs[1:2])
        self.doc.turns = 0.3
        self.open(self.doc.chairs[0])
        self.assertEqual(self.replace(CABINET)["status"], "success", "however it comes out, it is turned")

    def test_a_place_that_is_not_taken(self):
        db = sys.modules["Autodesk.Revit.DB"]
        self.doc.offset = "nothing"
        self.one("The new one was not in the same place.")
        self.doc.offset, self.doc.adds_level, self.doc.kinds[CABINET].Family.control = "Elevation from Level", False, XYZ(1, 0, 0)
        with mock.patch.object(db.ElementTransformUtils, "MoveElement", staticmethod(lambda doc, key, way: None)):
            self.one("The new one was not in the same place.", picked=self.doc.chairs[1:2])
        with mock.patch.object(db.ElementTransformUtils, "RotateElement", staticmethod(lambda doc, key, axis, angle: None)):
            self.one("The new one was not turned the same way.")
        made, writer = self.doc.chairs[0], self.script.writer
        point, (hand, facing) = made.point, self.script.reader.ways_of(made)
        writer._check_place(made, point, hand, facing, True)
        for way in (hand, facing):
            back = tuple(-each for each in way)
            with self.assertRaisesRegex(writer.Refused, "The new one was not turned the same way."):
                writer._check_place(made, point, back if way is hand else hand, back if way is facing else facing, True)

    def test_an_offset_that_lifts_nothing_is_put_back(self):
        self.doc.offset, self.doc.deaf = "Offset from Host", "Elevation from Level"
        self.open(self.doc.chairs[0])
        self.assertEqual(self.replace(CABINET)["status"], "success")
        [made] = self.new()
        self.assertEqual((made.said["Elevation from Level"], made.point.Z), (0.0, 14))

    def test_one_of_another_type(self):
        revision, real = self.preview(CABINET)["revision"], self.doc._place
        with mock.patch.object(self.doc.Create, "NewFamilyInstance", lambda point, kind, *more: real(point, self.doc.kinds[TALL], *more)):
            done = self.window.apply(revision)["done"]
        self.assertEqual(self.reasons(done)[0], "Revit gave the new one another type.")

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

    def test_one_that_revit_does_not_make(self):
        revision, real, seen = self.preview(CABINET)["revision"], self.doc._place, []

        def place(*more):
            seen.append(more)
            return None if len(seen) == 1 else real(*more)
        with mock.patch.object(self.doc.Create, "NewFamilyInstance", place):
            done = self.window.apply(revision)["done"]
        self.assertEqual((done["summary"], self.reasons(done)), ("Replaced 1 of 2 elements", ["Revit did not make a new one."]))

    def test_another_add_in_that_changes_what_was_made(self):
        """It is told when a change is committed. Everything is taken back then."""
        for change in (lambda made: setattr(made, "point", made.point + XYZ(0, 0, 1)), lambda made: self.doc.elements.pop(made.Id.Value), lambda made: setattr(made, "type_id", self.doc.kinds[TALL].Id)):
            self.use(revit.project())
            before, revision = self.look(), self.preview(CABINET)["revision"]
            numbers = set(self.doc.elements)

            def at_commit(name):
                made = [each for each in self.doc.all() if isinstance(each, FamilyInstance) and each.Id.Value not in numbers]
                if len(made) == 2:
                    change(made[0])
            self.doc.at_commit = at_commit
            done = self.window.apply(revision)["done"]
            self.assertEqual((done["status"], done["summary"], done["warnings"], self.look()), (
                "failed", "Nothing was replaced", ["Something in Revit, perhaps another add-in, changed or deleted a new element right after it was made."], before))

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
                                   (lambda: revit.Dimension(self.doc, [chair]), "Task Chair : Black", "Something is different about what is deleted with it."),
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
        self.assertTrue(self.preview(CABINET)["old"])
        self.assertEqual((self.window.init_data()["gone"], self.preview(CABINET)["old"]), (1, False), "the page knows now")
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
            for call in (self.window.init_data, lambda: self.window.preview({}), lambda: self.window.apply(revision), self.window.thumbnail, self.window.select):
                with self.assertRaisesRegex(ValueError, reason):
                    call()
            back()

    def test_a_type_is_not_tried_out_again_for_the_run(self):
        for change, looks in ((lambda: None, 1), (self.changed, 2)):
            self.use(revit.project())
            revision = self.preview(CABINET)["revision"]
            change()
            self.assertIn("done", self.window.apply(revision))
            self.assertEqual(len([event for event in self.doc.events if event == "start Replace Element: a look at the new type"]), looks)

    def test_nothing_is_left(self):
        for chair in self.doc.chairs[:2]:
            self.doc.elements.pop(chair.Id.Value)
        self.changed()
        self.assertEqual(self.preview(CABINET)["primary"]["why"], "The picked elements are no longer there.")

    def test_what_is_selected_in_the_end(self):
        self.window._select([self.doc.chairs[0].UniqueId, "gone", self.doc.table.UniqueId])
        self.assertEqual(self.new(), [self.doc.chairs[0], self.doc.table])

    def test_those_that_stayed_can_be_selected(self):
        self.doc.refuses = {}
        chairs, real = self.doc.chairs, revit.Document.Delete

        def delete(doc, key):
            if key == chairs[0].Id:
                raise revit.Refusal("Not this one.")
            return real(doc, key)
        with mock.patch.object(revit.Document, "Delete", delete):
            done = self.replace(CABINET)
        [made] = self.new()
        self.assertEqual(self.window.select([row["id"] for row in done["rows"]]), {"selected": 1})
        self.assertEqual(self.new(), [chairs[0]])
        self.assertEqual([self.window.select(ids) for ids in (None, ["gone"], [self.doc.table.UniqueId], [chairs[1].UniqueId])], [{"selected": 0}] * 4, "only what is there and was picked")
        self.assertEqual(self.new(), [chairs[0]])
        self.assertEqual(self.window.select([made.UniqueId]), {"selected": 1})
        self.doc.elements.pop(made.Id.Value)
        self.assertEqual(self.window.select([made.UniqueId, chairs[0].UniqueId]), {"selected": 1})

    def test_a_picture(self):
        """Windows has only so many of these, so each is given back."""
        for breaks in (False, True):
            image, stream = mock.Mock(), mock.Mock(ToArray=lambda: b"\x89PNG")
            image.Save.side_effect = RuntimeError("No.") if breaks else None
            drawing, imaging, io = types.ModuleType("System.Drawing"), types.ModuleType("System.Drawing.Imaging"), types.ModuleType("System.IO")
            drawing.Size, imaging.ImageFormat, io.MemoryStream = lambda *size: size, types.SimpleNamespace(Png="Png"), lambda: stream
            system = types.ModuleType("System")
            system.Convert = types.SimpleNamespace(ToBase64String=lambda data: "iVBO" if data == b"\x89PNG" else "")
            with mock.patch.dict(sys.modules, {"System": system, "System.Drawing": drawing, "System.Drawing.Imaging": imaging, "System.IO": io}), \
                    mock.patch.object(revit.FamilySymbol, "GetPreviewImage", lambda kind, size: image if size == (96, 96) else None):
                self.assertEqual(self.window.thumbnail(self.doc.kinds[RED].UniqueId), "" if breaks else "data:image/png;base64,iVBO")
            self.assertEqual((image.Dispose.call_count, stream.Dispose.call_count), (1, 1))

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
