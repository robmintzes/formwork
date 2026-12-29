# SPDX-License-Identifier: MIT
"""Replace Element: what comes along, what is lost, what the list says and what the report says, without Revit."""

from __future__ import annotations

import unittest

from tests.support import revit_replace
from tests.support.replace_element import loaded
from tests.test_tool_ports import profile

NOT_THERE, SET_BY_TYPE, OTHER_KIND = "The new type doesn't have it.", "The new type sets it itself.", "It is another kind of value there."
TWICE, DRIVEN = "There are several with this name.", "The old type set it itself."
BOUND, NO_FIT, BY_HAND = "It belongs to another annotation.", "This tag can't be on the new category.", "Material tags and keynotes have to be placed again."
FITS, OTHER = "any", "boxed"             # tag types that can be on the new type; "mark" can't


class RulesCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        context = loaded(profile("bimxbert"), revit_replace.project())
        cls.rules = context.__enter__().rules
        cls.addClassCleanup(context.__exit__, None, None, None)

    def value(self, name, kind="String", shown="x", **more):
        return dict({"key": "named " + name, "name": name, "kind": kind, "value": shown, "shown": str(shown), "twice": False, "driven": False}, **more)

    def there(self, kind="String", value="", **more):
        return dict({"kind": kind, "read_only": False, "twice": False, "value": value}, **more)

    def tag(self, key="1", kind="mark", *others, why=""):
        return {"id": key, "type": kind, "type_name": "Tag : " + kind, "why": why, "others": list(others)}

    def element(self, key, **more):
        return dict({"id": key, "name": "Chair : A", "category": "Furniture", "type": "chair-a", "type_mark": "F1", "why": "", "why_new": "", "pinned": False, "host": "", "floor": False,
                     "mirrored": False, "upside_down": False, "connected": False, "values": [], "tags": [], "goes": [], "dimensions": []}, **more)

    def target(self, **more):
        return dict({"id": "cabinet", "name": "Cabinet : B", "category": "Casework", "type_mark": "C1", "takes": [], "why": "", "keys": {}, "tag_types": [FITS, OTHER], "flips": True, "floor": False}, **more)

    def build(self, elements, target=None, **state):
        return self.rules.build(elements, target or self.target(), dict({"type": "cabinet"}, **state))

    def dimension(self, key, *others, name="Dimensions"):
        return {"id": key, "name": name, "others": list(others)}


class PlaceTests(RulesCase):
    def test_mirror_images(self):
        east, north, west, south = (1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0)
        for hand, facing, mirrored in ((east, north, False), (north, west, False), (west, south, False), (west, north, True), (east, south, True)):
            self.assertEqual((self.rules.is_mirrored(hand, facing), self.rules.is_mirrored(hand, facing, True)), (mirrored, not mirrored), "what hangs head down is seen from its other side")
        self.assertEqual([self.rules.is_level(way) for way in ((1, 0, 0), (0.8, 0, 0.6), (1, 0, 0.0001))], [True, False, True])
        self.assertEqual([self.rules.is_near((1, 2, 3), (1, 2, 3 + off)) for off in (0, 0.0009, 0.0011, -0.0011)], [True, True, False, False])

    def test_the_same_value(self):
        for one, other, same in ((1.0, 1.0 + 1e-12, True), (1.0, 1.0001, False), (1000.0, 1000.0 + 1e-7, True), ("a", "a", True), ("a", "", False), (0, 0.0, True), (None, 0, False), (3, 4, False), (None, "", True), ("", None, True), (None, "a", False)):
            self.assertEqual(self.rules.is_same(one, other), same, (one, other))


class RowTests(RulesCase):
    def test_which_way_an_element_goes(self):
        target = self.target(takes=["a", "b"], why="It needs a host.")
        cases = ((dict(), "changed", ""), (dict(why="It is in a group."), "left", "It is in a group."), (dict(type="cabinet"), "left", "It is of this type already."),
                 (dict(pinned=True), "left", "It is pinned."), (dict(why_new="It is tilted."), "changed", ""))
        for more, way, why in cases:
            [row] = self.build([self.element("a", **more)], target)["rows"]
            self.assertEqual((row["way"], row["why"]), (way, why))
        for more, way, why in ((dict(), "left", "It needs a host."), (dict(why_new="It is tilted."), "left", "It is tilted."), (dict(pinned=True), "left", "It is pinned.")):
            [row] = self.build([self.element("c", **more)], target)["rows"]
            self.assertEqual((row["way"], row["why"]), (way, why))
        self.assertEqual([self.build([self.element(key, pinned=True)], self.target(takes=["a"]), pinned=True)["rows"][0]["way"] for key in "ac"], ["changed", "replaced"])

    def test_what_is_lost_and_what_comes_along(self):
        number, yes = "Double autodesk.spec.aec:length", "Integer autodesk.spec:spec.bool"
        cases = (  # the old value, the new parameter, why it is lost or None when nothing is said, and whether it is given to the new one
            (self.value("a"), self.there(), None, True), (self.value("a"), None, NOT_THERE, False), (self.value("a"), self.there(read_only=True), SET_BY_TYPE, False),
            (self.value("a"), self.there(read_only=True, value="x"), None, False), (self.value("a", number, 3.0), self.there(), OTHER_KIND, False),
            (self.value("a", number, 3.0), self.there("Double autodesk.spec.aec:angle", 0.0), OTHER_KIND, False), (self.value("a"), self.there(twice=True), TWICE, False),
            (self.value("a", twice=True), self.there(), TWICE, False), (self.value("a", twice=True), None, NOT_THERE, False),
            # a zero, a box that isn't checked, an empty text and "none" are given to the new one, and are nothing to lose
            (self.value("a", yes, 0), self.there(yes, 1), None, True), (self.value("a", number, 0.0), self.there(number, 1.5), None, True), (self.value("a", shown=""), self.there(value="TBD"), None, True),
            (self.value("a", yes, 0), None, None, False), (self.value("a", shown=""), None, None, False), (self.value("a", number, 0.0), self.there(), None, False),
            (self.value("a", shown="", twice=True), self.there(), None, False), (self.value("a", "ElementId 7", -1), None, None, False), (self.value("a", "ElementId 7", 12), None, NOT_THERE, False),
            (self.value("a", yes, -1), None, NOT_THERE, False), (self.value("a", yes, 0), self.there(yes, 1, read_only=True), SET_BY_TYPE, False),
            # nobody has set it: it is only worth a word when the new one could say the same
            (self.value("a", number, 3.0, driven=True), self.there(number, 2.0), DRIVEN, False), (self.value("a", number, 3.0, driven=True), self.there(number, 3.0), None, False),
            (self.value("a", number, 0.0, driven=True), self.there(number, 3.0), None, False), (self.value("a", number, 3.0, driven=True), None, None, False),
            (self.value("a", number, 3.0, driven=True), self.there(number, 2.0, read_only=True), None, False), (self.value("a", number, 3.0, driven=True), self.there(yes, 2), None, False),
            (self.value("a", number, 3.0, driven=True), self.there(number, 2.0, twice=True), None, False))
        for value, there, why, kept in cases:
            for takes in ([], ["a"]):
                [row] = self.build([self.element("a", values=[value])], self.target(keys={"named a": there} if there else {}, takes=takes))["rows"]
                self.assertEqual(([(each["key"], each["name"], each["shown"], each["why"]) for each in row["lost"]], row["keeps"]),
                                 ([("named a", "a", value["shown"], why)] if why else [], ["named a"] if kept else []), (value, there, takes))
        both = [self.value("a", shown=shown, twice=True) for shown in ("Oak", "Ash")]
        for takes, lost in (([], [("Oak", TWICE), ("Ash", TWICE)]), (["a"], [])):
            [row] = self.build([self.element("a", values=both)], self.target(keys={"named a": self.there(twice=True)}, takes=takes))["rows"]
            self.assertEqual(([(each["shown"], each["why"]) for each in row["lost"]], row["keeps"]), (lost, []), "an element that stays keeps both, if the type has both")

    def test_what_becomes_of_a_tag(self):
        for tag, tags, how, to, why in (
                (self.tag(kind=FITS), {}, "moves", "", ""), (self.tag(kind=FITS), {FITS: OTHER}, "moves", "", ""), (self.tag("1", FITS, "x"), {}, "moves", "", ""),
                (self.tag(kind=FITS, why=BOUND), {FITS: OTHER}, "lost", "", BOUND), (self.tag("1", FITS, "x", why=BY_HAND), {}, "leaves", "", BY_HAND),
                (self.tag(), {}, "lost", "", NO_FIT), (self.tag(), {"mark": ""}, "lost", "", NO_FIT), (self.tag(), {"mark": OTHER}, "other", OTHER, ""),
                (self.tag(), {"mark": "gone"}, "lost", "", NO_FIT), (self.tag("1", "mark", "x"), {"mark": OTHER}, "leaves", "", NO_FIT), (self.tag("1", "mark", ""), {}, "leaves", "", NO_FIT)):
            [row] = self.build([self.element("a", tags=[tag])], tags=tags)["rows"]
            self.assertEqual([(each["how"], each["to"], each["why"]) for each in row["tags"]], [(how, to, why)], (tag, tags))

    def test_a_tag_that_two_share(self):
        """There is no place left to stay for a tag when all that it is on is replaced."""
        two = [self.element("a", tags=[self.tag("t", "mark", "b")]), self.element("b", tags=[self.tag("t", "mark", "a")])]
        for tags, how in (({}, "lost"), ({"mark": OTHER}, "other")):
            model = self.build(two, tags=tags)
            self.assertEqual(([row["tags"][0]["how"] for row in model["rows"]], [(tag["how"], tag["count"]) for tag in model["groups"][0]["tags"]]), ([how] * 2, [(how, 1)]), "one tag, not two")
            self.assertEqual(model["deletes"], [{"name": "Tags", "count": 1}] if how == "lost" else [])
        for other in (dict(why="It is in a group."), dict(id="c")):
            model = self.build([two[0], dict(two[1], **other)])
            self.assertEqual(model["rows"][0]["tags"][0]["how"], "leaves", "one of them stays")
        self.assertEqual(self.build(two, self.target(takes=["b"]))["rows"][0]["tags"][0]["how"], "leaves", "one of them only gets another type")

    def test_dimensions(self):
        """One needs two places. It goes when fewer are left, and else it only gets shorter."""
        for others, names in ((["w"], ["Dimensions"]), ([], ["Dimensions"]), (["w", "x"], ["Dimension segments"]), (["w", "w"], ["Dimension segments"]), (["w", "b"], ["Dimensions"]),
                              (["", ""], ["Dimension segments"]), (["w", "x", "b"], ["Dimension segments"])):
            rows = self.build([self.element("a", dimensions=[self.dimension("d", *others)]), self.element("b")])["rows"]
            self.assertEqual([each["name"] for each in rows[0]["goes"]], names, others)
        [row] = self.build([self.element("a", goes=[{"id": "x", "name": "Walls"}], dimensions=[self.dimension("d", "w", "x"), self.dimension("e", "w")])])["rows"]
        self.assertEqual([each["id"] for each in row["goes"]], ["x", "part of d", "e"], "what only gets shorter may not be deleted")

    def test_what_only_goes_with_a_new_element(self):
        element = self.element("a", host="Walls", mirrored=True, upside_down=True, connected=True, goes=[{"id": "d", "name": "Dimensions"}], tags=[self.tag()])
        for takes, flips, found in (([], False, ("Walls", True, True, True, 1, 1)), ([], True, ("Walls", False, True, True, 1, 1)), (["a"], False, ("", False, False, False, 0, 0))):
            [row] = self.build([element], self.target(takes=takes, flips=flips))["rows"]
            self.assertEqual((row["host"], row["mirrored"], row["upside_down"], row["connected"], len(row["goes"]), len(row["tags"])), found)
        for on_floor, takes_floor, host in ((True, True, ""), (True, False, "Floors"), (False, True, "Floors")):
            [row] = self.build([self.element("a", host="Floors", floor=on_floor)], self.target(floor=takes_floor))["rows"]
            self.assertEqual(row["host"], host)


class ListTests(RulesCase):
    def test_equal_ones_are_one_entry(self):
        oak, ash = self.value("Finish", shown="Oak"), self.value("Finish", shown="Ash")
        elements = [self.element("1", values=[oak], tags=[self.tag("a"), self.tag("b", FITS)], goes=[{"id": "x", "name": "Dimensions"}, {"id": "y", "name": "Dimensions"}], connected=True),
                    self.element("2", values=[ash], tags=[self.tag("c")], host="Walls", goes=[{"id": "y", "name": "Dimensions"}]),
                    self.element("3", values=[oak], pinned=True, host="Walls", upside_down=True), self.element("4", name="Chair : 10", type="chair-10", goes=[{"id": "x", "name": "Dimensions"}]),
                    self.element("5", name="Chair : 9", type="chair-9", tags=[self.tag("a")]), self.element("6", why="No."), self.element("7", why="Never.")]
        model = self.build(elements, pinned=True)
        self.assertEqual([(group["name"], group["way"], group["why"], group["count"], group["ids"]) for group in model["groups"]], [
            ("Chair : 9", "replaced", "", 1, ["5"]), ("Chair : 10", "replaced", "", 1, ["4"]), ("Chair : A", "replaced", "", 3, ["1", "2", "3"]),
            ("Chair : A", "left", "No.", 1, ["6"]), ("Chair : A", "left", "Never.", 1, ["7"])])
        group = model["groups"][2]
        self.assertEqual(group["lost"], [{"name": "Finish", "why": NOT_THERE, "count": 3, "shown": ["Oak", "Ash"]}])
        self.assertEqual([(tag["how"], tag["count"]) for tag in group["tags"]], [("lost", 2), ("moves", 1)])
        self.assertEqual((group["goes"], group["hosts"]), ([{"name": "Dimensions", "count": 2}], [{"name": "Walls", "count": 2}]), "a dimension between two of them is one")
        self.assertEqual([group[flag] for flag in ("pinned", "mirrored", "upside_down", "connected")], [1, 0, 1, 1])
        self.assertEqual(model["counts"], {"changed": 0, "replaced": 5, "left": 2, "pinned": 0})
        self.assertEqual(model["deletes"], [{"name": "Dimensions", "count": 2}, {"name": "Tags", "count": 2}], "each once, also over two entries")
        self.assertEqual(model["primary"], {"label": "Replace 5 elements", "enabled": True, "why": ""})

    def test_one_value_lost_for_two_reasons(self):
        elements = [self.element("1", values=[self.value("Width", "Double", 3.0)]), self.element("2", values=[self.value("Width", "Integer", 4), self.value("Depth", shown="5")])]
        [group] = self.build(elements, self.target(keys={"named Width": self.there("Double", 1.0, read_only=True)}))["groups"]
        self.assertEqual([(each["name"], each["why"], each["shown"]) for each in group["lost"]], [("Width", SET_BY_TYPE, ["3.0"]), ("Width", OTHER_KIND, ["4"]), ("Depth", NOT_THERE, ["5"])])

    def test_the_button(self):
        none = self.rules.build([self.element("a")], None, {})
        self.assertEqual((none["primary"], none["rows"], none["target"], none["deletes"]), ({"label": "Replace", "enabled": False, "why": "Choose the type to put in its place."}, [], "", []))
        self.assertEqual(self.rules.build([self.element("a"), self.element("b")], None, {})["primary"]["why"], "Choose the type to put in their place.")
        self.assertEqual(self.build([self.element("a")])["primary"]["label"], "Replace 1 element")
        self.assertEqual(self.build([self.element("a", why="No.")])["primary"], {"label": "Replace", "enabled": False, "why": "No."})
        self.assertEqual(self.build([self.element("a", why="No."), self.element("b", why="No.")])["primary"]["why"], "None of them can get this type. The reasons are listed.")
        for target in (None, self.target()):
            self.assertEqual(self.rules.build([], target, {})["primary"], {"label": "Replace", "enabled": False, "why": "The picked elements are no longer there."})

    def test_a_damaged_state(self):
        for state in ({}, {"type": None, "pinned": None, "tags": None}, {"tags": "no"}):
            self.assertEqual(self.rules.clean(state), {"type": "", "pinned": False, "tags": {}})

    def test_what_is_different_from_what_was_shown(self):
        shown = self.build([self.element("a", tags=[self.tag()]), self.element("b")])

        def different(*elements, **target):
            return [(each["name"], each["what"]) for each in self.rules.surprises(shown, self.build(list(elements), self.target(**target)))]
        same, other = self.element("a", tags=[self.tag()]), self.element("b")
        self.assertEqual(different(same, other), [])
        self.assertEqual(different(same, dict(other, values=[]), type_mark="C2"), [], "nothing that matters to them")
        self.assertEqual(different(same), [("Chair : A", "It is no longer there.")])
        self.assertEqual(different(same, dict(other, why="It is in a group.")), [("Chair : A", "It is in a group.")])
        tags, values, goes = dict(tags=[self.tag("n")]), dict(values=[self.value("Finish")]), dict(goes=[{"id": "d", "name": "Dimensions"}])
        for changed, what in ((tags, "its tags"), (values, "its values"), (goes, "what is deleted with it"), (dict(tags, **goes), "its tags and what is deleted with it"),
                              (dict(tags, **dict(values, **goes)), "its values, its tags and what is deleted with it"), (dict(host="Walls"), "it")):
            self.assertEqual(different(same, dict(other, **changed)), [("Chair : A", "Something is different about {}.".format(what))])
        self.assertEqual(self.rules.surprises(shown, self.rules.build([same, other], None, {}))[-1], {"name": "", "what": "The new type is no longer there."})


class ReportTests(RulesCase):
    def test_what_the_report_says(self):
        good = {"id": "a", "name": "Chair : A", "way": "replaced", "reason": "", "lost": [], "tags": 0, "notes": []}
        bad, less, without, noted = dict(good, reason="No."), dict(good, lost=["Mark"]), dict(good, tags=1), dict(good, notes=["The leader of a tag runs another way now."])
        for done, whole, status, summary, rows in (
                ([good, good], 2, "success", "Replaced 2 elements", []), ([good], 1, "success", "Replaced 1 element", []), ([noted], 1, "partial", "Replaced 1 element", [noted]),
                ([good, bad], 2, "partial", "Replaced 1 of 2 elements", [bad]), ([bad], 1, "failed", "Nothing was replaced", [bad]), ([less], 1, "partial", "Replaced 1 element", [less]),
                ([without, good], 2, "partial", "Replaced 2 elements", [without])):
            self.assertEqual(self.rules.report(done, whole, ["W"]), {"status": status, "summary": summary, "rows": rows, "warnings": ["W"]})


if __name__ == "__main__":
    unittest.main()
