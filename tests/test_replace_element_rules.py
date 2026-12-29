# SPDX-License-Identifier: MIT
"""Replace Element: what comes along, what is lost, what the list says and what the report says, without Revit."""

from __future__ import annotations

import unittest

from tests.support import revit_replace
from tests.support.replace_element import loaded
from tests.test_tool_ports import profile

NOT_THERE, SET_BY_TYPE, OTHER_KIND = "The new type doesn't have it.", "The new type sets it itself.", "It is another kind of value there."
BOUND, NO_FIT = "It belongs to another annotation.", "This tag can't be on the new category."


class RulesCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        context = loaded(profile("bimxbert"), revit_replace.project())
        cls.rules = context.__enter__().rules
        cls.addClassCleanup(context.__exit__, None, None, None)

    def value(self, name, kind="String", shown="x"):
        return {"key": "named " + name, "name": name, "kind": kind, "value": shown, "shown": shown, "twice": False}

    def tag(self, key="1", category=5, **more):
        return dict({"id": key, "type": "mark", "type_name": "Tag : Mark", "category": category, "several": False, "bound": False}, **more)

    def element(self, key, **more):
        return dict({"id": key, "name": "Chair : A", "category": "Furniture", "type": "chair-a", "type_mark": "F1", "why": "", "why_new": "", "pinned": False, "host": "", "mirrored": False,
                     "values": [], "tags": [], "goes": []}, **more)

    def target(self, **more):
        return dict({"id": "cabinet", "name": "Cabinet : B", "category": "Casework", "type_mark": "C1", "takes": [], "why": "", "keys": {}, "tags": [7], "flips": True}, **more)

    def build(self, elements, target=None, **state):
        return self.rules.build(elements, target or self.target(), dict({"type": "cabinet"}, **state))


class PlaceTests(RulesCase):
    def test_mirror_images(self):
        east, north, west, south = (1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0)
        for one, other, mirrored in (((east, north), (north, west), False), ((east, north), (west, south), False), ((east, north), (west, north), True), ((east, north), (east, south), True),
                                     ((west, north), (east, south), False)):
            self.assertEqual(self.rules.is_mirrored(*one, *other), mirrored)
        self.assertEqual([self.rules.is_level(way) for way in ((1, 0, 0), (0.8, 0, 0.6), (1, 0, 0.0001))], [True, False, True])
        self.assertEqual([self.rules.is_near((1, 2, 3), (1, 2, 3 + off)) for off in (0, 0.0009, 0.0011, -0.0011)], [True, True, False, False])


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

    def test_what_is_lost(self):
        element = self.element("a", values=[self.value("Same"), self.value("Gone", shown="Oak"), self.value("Follows"), self.value("Number", "Double", "3")])
        keys = {"named " + name: {"name": name, "kind": "String", "read_only": name == "Follows"} for name in ("Same", "Follows", "Number")}
        for takes, lost in (([], [("Gone", "Oak", NOT_THERE), ("Follows", "x", SET_BY_TYPE), ("Number", "3", OTHER_KIND)]), (["a"], [("Gone", "Oak", NOT_THERE)])):
            [row] = self.build([element], self.target(keys=keys, takes=takes))["rows"]
            self.assertEqual([(each["name"], each["shown"], each["why"]) for each in row["lost"]], lost)
        both = [dict(self.value("Same", shown=shown), twice=True) for shown in ("Oak", "Ash")]
        for takes, lost in (([], [("Oak", "There are several with this name."), ("Ash", "There are several with this name.")]), (["a"], [])):
            [row] = self.build([self.element("a", values=both)], self.target(keys=keys, takes=takes))["rows"]
            self.assertEqual([(each["shown"], each["why"]) for each in row["lost"]], lost)

    def test_what_becomes_of_a_tag(self):
        for more, tags, how, to, why in (
                (dict(category=7), {}, "moves", "", ""), (dict(category=7), {"mark": "other"}, "moves", "", ""), (dict(category=7, several=True), {}, "moves", "", ""),
                (dict(category=7, bound=True), {}, "lost", "", BOUND), (dict(), {}, "lost", "", NO_FIT), (dict(), {"mark": ""}, "lost", "", NO_FIT), (dict(), {"mark": "other"}, "other", "other", ""),
                (dict(several=True), {"mark": "other"}, "leaves", "", NO_FIT)):
            [row] = self.build([self.element("a", tags=[self.tag(**more)])], tags=tags)["rows"]
            self.assertEqual([(tag["how"], tag["to"], tag["why"]) for tag in row["tags"]], [(how, to, why)], more)

    def test_what_only_goes_with_a_new_element(self):
        element = self.element("a", host="Walls", mirrored=True, goes=[{"id": "d", "name": "Dimensions"}], tags=[self.tag()])
        for takes, flips, found in (([], False, ("Walls", True, 1, 1)), ([], True, ("Walls", False, 1, 1)), (["a"], False, ("", False, 0, 0))):
            [row] = self.build([element], self.target(takes=takes, flips=flips))["rows"]
            self.assertEqual((row["host"], row["mirrored"], len(row["goes"]), len(row["tags"])), found)


class ListTests(RulesCase):
    def test_equal_ones_are_one_entry(self):
        oak, ash = self.value("Finish", shown="Oak"), self.value("Finish", shown="Ash")
        elements = [self.element("1", values=[oak], tags=[self.tag("a"), self.tag("b", 7)], goes=[{"id": "x", "name": "Dimensions"}, {"id": "y", "name": "Dimensions"}]),
                    self.element("2", values=[ash], tags=[self.tag("c")], host="Walls"), self.element("3", values=[oak], pinned=True, host="Walls"),
                    self.element("4", name="Chair : 10", type="chair-10"), self.element("5", name="Chair : 9", type="chair-9"), self.element("6", why="No."), self.element("7", why="Never.")]
        model = self.build(elements, pinned=True)
        self.assertEqual([(group["name"], group["way"], group["why"], group["count"], group["ids"]) for group in model["groups"]], [
            ("Chair : 9", "replaced", "", 1, ["5"]), ("Chair : 10", "replaced", "", 1, ["4"]), ("Chair : A", "replaced", "", 3, ["1", "2", "3"]),
            ("Chair : A", "left", "No.", 1, ["6"]), ("Chair : A", "left", "Never.", 1, ["7"])])
        group = model["groups"][2]
        self.assertEqual(group["lost"], [{"name": "Finish", "why": NOT_THERE, "count": 3, "shown": ["Oak", "Ash"]}])
        self.assertEqual([(tag["how"], tag["count"]) for tag in group["tags"]], [("lost", 2), ("moves", 1)])
        self.assertEqual((group["goes"], group["hosts"], group["pinned"], group["mirrored"]), ([{"name": "Dimensions", "count": 2}], [{"name": "Walls", "count": 2}], 1, 0))
        self.assertEqual(model["counts"], {"changed": 0, "replaced": 5, "left": 2, "pinned": 0})
        self.assertEqual(model["primary"], {"label": "Replace 5 elements", "enabled": True, "why": ""})

    def test_the_button(self):
        none = self.rules.build([self.element("a")], None, {})
        self.assertEqual((none["primary"], none["rows"], none["target"]), ({"label": "Replace", "enabled": False, "why": "Choose the type to put in its place."}, [], ""))
        self.assertEqual(self.rules.build([self.element("a"), self.element("b")], None, {})["primary"]["why"], "Choose the type to put in their place.")
        self.assertEqual(self.build([self.element("a")])["primary"]["label"], "Replace 1 element")
        self.assertEqual(self.build([self.element("a", why="No.")])["primary"], {"label": "Replace", "enabled": False, "why": "No."})
        self.assertEqual(self.build([self.element("a", why="No."), self.element("b", why="No.")])["primary"]["why"], "None of them can get this type. The reasons are listed.")
        self.assertEqual(self.build([])["primary"]["enabled"], False)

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
        for changed in (dict(other, tags=[self.tag("n")]), dict(other, values=[self.value("Finish")]), dict(other, goes=[{"id": "d", "name": "Dimensions"}])):
            self.assertEqual(different(same, changed), [("Chair : A", "Something about it has changed, or about its tags or what hangs on it.")])
        self.assertEqual(self.rules.surprises(shown, self.rules.build([same, other], None, {}))[-1], {"name": "", "what": "The new type is no longer there."})


class ReportTests(RulesCase):
    def test_what_the_report_says(self):
        good = {"id": "a", "name": "Chair : A", "way": "replaced", "reason": "", "lost": [], "tags": 0, "again": 0}
        bad, less, without = dict(good, reason="No."), dict(good, lost=["Mark"]), dict(good, tags=1)
        for done, whole, status, summary, rows in (
                ([good, good], 2, "success", "Replaced 2 elements", []), ([good], 1, "success", "Replaced 1 element", []), ([dict(good, again=1)], 1, "success", "Replaced 1 element", []),
                ([good, bad], 2, "partial", "Replaced 1 of 2 elements", [bad]), ([bad], 1, "failed", "Nothing was replaced", [bad]), ([less], 1, "partial", "Replaced 1 element", [less]),
                ([without, good], 2, "partial", "Replaced 2 elements", [without])):
            self.assertEqual(self.rules.report(done, whole, ["W"]), {"status": status, "summary": summary, "rows": rows, "warnings": ["W"]})


if __name__ == "__main__":
    unittest.main()
