# SPDX-License-Identifier: MIT
"""Legend Labels: what a label says, where it goes, and what a note keeps. Nothing here needs Revit."""

from __future__ import annotations

import random
import unittest

from tests.support import revit_labels as revit
from tests.support.legend_labels import loaded
from tests.test_tool_ports import profile


class RuleCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.held = loaded(profile("bimxbert"), revit.project())
        script = cls.held.__enter__()
        cls.rules, cls.plans = script.rules, script.plans
        cls.addClassCleanup(cls.held.__exit__, None, None, None)


class TextTests(RuleCase):
    def test_a_text_as_it_is_compared(self):
        for text, wanted in (("D1\r", "D1"), ("D1\r\nOak\r", "D1\nOak"), ("D1\vOak", "D1\nOak"), ("D1  \rOak ", "D1\nOak"), (None, ""), ("\r\r", ""), ("a\r\rb", "a\n\nb"), (" a", " a")):
            self.assertEqual(self.rules.tidy(text), wanted)
        self.assertEqual((self.rules.for_revit("a\nb"), self.rules.one_line(" a\n b ")), ("a\rb", "a b"))

    def test_lines_and_what_is_missing(self):
        values, several = self.rules.values_of([("Mark", "D1"), ("Rating", None), ("Rating", "45 min"), ("Mark", "D2"), ("Mark", "D1"), ("Mark", "D3"), ("", "x"), ("", "y"),
                                                ("Note", "a\r\nb\r\n"), ("Note", "a\nb"), ("Note", "")])
        self.assertEqual((values, several), ({"Mark": "D1", "Rating": "45 min", "Note": "a\nb"}, {"Mark": ["D1", "D2", "D3"]}))
        lines, missing = self.rules.lines_of(["Rating", "Cost", "Note"], dict(values, Rating=""), True)
        self.assertEqual((lines, missing), ([{"name": "Rating", "text": "Rating: —", "blank": True}, {"name": "Note", "text": "Note: a\nb", "blank": False}], ["Cost"]))

    def test_coverage(self):
        self.assertEqual(self.rules.coverage([{"b": "1", "A": ""}, {"b": ""}, {}]), [{"name": "A", "present": 1, "filled": 0}, {"name": "b", "present": 2, "filled": 1}])

    def test_a_summary(self):
        for counts, words in (((1, 0, 0), "1 label added"), ((2, 1, 1), "2 labels added, 1 updated, 1 old one removed"), ((0, 3, 2), "3 labels updated, 2 old ones removed"),
                              ((0, 0, 1), "1 old label removed"), ((0, 0, 4), "4 old labels removed"), ((0, 0, 0), "No label was changed")):
            self.assertEqual(self.plans.summary(*counts), words)


class PlaceTests(RuleCase):
    def test_anchors(self):
        box = (0, 10, 4, 18)
        self.assertEqual([self.rules.anchor(box, position, 50) for position in self.rules.POSITIONS], [(0, 19), (2, 19), (4, 19), (0, 9), (2, 9), (4, 9)])

    def test_stacks_never_overlap_and_stand_or_hang(self):
        dice = random.Random(3)
        for _ in range(300):
            heights = [dice.uniform(0.01, 3) for _ in range(dice.randint(1, 7))]
            for position in self.rules.POSITIONS:
                tops = self.rules.tops(heights, position)
                bottoms = [top - height for top, height in zip(tops, heights)]
                for bottom, below in zip(bottoms, tops[1:]):
                    self.assertAlmostEqual(bottom, below)
                self.assertAlmostEqual(bottoms[-1] if position.startswith("Top") else tops[0], 0)

    def test_the_order_that_somebody_reads_in(self):
        # Doors with other heights and one that hangs a little lower, a second row, and one without a place.
        boxes = [(20, -1, 23, 7), None, (0, 0, 3, 8), (10, 0, 13, 7.5), (5, -12, 8, -5), (0, -12, 3, -4), (30, 5, 33, 6)]
        self.assertEqual(self.rules.reading_order(boxes), [2, 3, 0, 6, 5, 4, 1])
        self.assertEqual(self.rules.reading_order([]), [])


class OwnerTests(RuleCase):
    """Whose label a copy is. Doors are 3 by 7, and their labels start a foot under them. The legend is "here"."""

    def component(self, uid, x, y=0.0, wide=3.0, high=7.0):
        return {"uid": uid, "box": (x, y, x + wide, y + high)}

    def note(self, uid, component, x, y=0.0, own=False, way=(0.0, 0.0), line="", text="D1", said="D1", view="here", when="1", names=("Mark",), box=None):
        """A note that the tool wrote for a component at (x, y), and that is this way from there now."""
        at = [x, y - 1.0]
        return {"uid": uid, "own": own, "component": component, "line": line, "text": text, "place": (at[0] + way[0], at[1] + way[1]), "align": "Left",
                "record": {"view": view, "box": list(box or (x, y, x + 3.0, y + 7.0)), "anchor": at, "at": at, "by_hand": [0.0, 0.0], "position": "Bottom Left", "scale": 50, "text": said,
                           "when": when, "settings": {"names": list(names), "styles": None}}}

    def owners(self, components, notes):
        """({component: [note]}, [note whose component is gone], how many are nobody's), the same for any order of the notes."""
        said = []
        for order in (notes, notes[::-1]):
            found, gone, strays = self.plans.owners.owners({"uid": "here", "components": components, "notes": order})
            said.append(({uid: sorted(note["uid"] for note in owned) for uid, owned in found.items() if owned}, sorted(note["uid"] for note in gone), strays))
            self.assertEqual(sum(len(owned) for owned in found.values()) + len(gone) + strays, len(notes), "none is forgotten")
        self.assertEqual(said[0], said[1])
        return said[0]

    def test_its_own_notes(self):
        a, b = self.component("a", 0), self.component("b", 10)
        self.assertEqual(self.owners([a, b], [self.note("1", "a", 0, own=True), self.note("2", "a", 0, own=True, line="Width"), self.note("3", "x", 50, own=True)]), ({"a": ["1", "2"]}, ["3"], 0))

    def test_copies_in_the_same_legend(self):
        first, own = self.component("a", 0), self.note("1", "a", 0, own=True)
        # Two copies of a door with its label, and one label alone.
        copies = [self.note("2", "a", 0, way=(20, 0)), self.note("3", "a", 0, way=(40, 0)), self.note("4", "a", 0, way=(60, 0))]
        self.assertEqual(self.owners([first, self.component("b", 20), self.component("c", 40)], [own] + copies), ({"a": ["1"], "b": ["2"], "c": ["3"]}, [], 1))
        # A label in two notes comes as two notes.
        both = [self.note("2", "a", 0, way=(20, 0), line="Mark"), self.note("3", "a", 0, way=(20, 0), line="Width")]
        self.assertEqual(self.owners([first, self.component("b", 20)], [own] + both), ({"a": ["1"], "b": ["2", "3"]}, [], 0))
        # Two copies in one place: one is the label, and the other isn't.
        twins = [self.note("2", "a", 0, way=(20, 0)), self.note("3", "a", 0, way=(20, 0), text="D1 old")]
        self.assertEqual(self.owners([first, self.component("b", 20)], [own] + twins), ({"a": ["1"], "b": ["2"]}, [], 1))

    def test_a_component_that_has_a_label_takes_no_other(self):
        a, b = self.component("a", 0), self.component("b", 20)
        notes = [self.note("1", "a", 0, own=True, line="Mark"), self.note("2", "b", 20, own=True), self.note("3", "a", 0, way=(20, 0)), self.note("4", "a", 0)]
        self.assertEqual(self.owners([a, b], notes), ({"a": ["1"], "b": ["2"]}, [], 2))

    def test_the_most_alike_wins(self):
        # The copy of a's label stands at b, and overlaps c, which is 4 feet wide, by more than half as well.
        a, b, c = self.component("a", 0), self.component("b", 20), self.component("c", 20.5, wide=4.0)
        own, copy = self.note("1", "a", 0, own=True), self.note("2", "a", 0, way=(20, 0))
        for components in ([a, b, c], [a, c, b]):
            self.assertEqual(self.owners(components, [own, copy]), ({"a": ["1"], "b": ["2"]}, [], 0))
        self.assertEqual(self.owners([a, c], [own, copy]), ({"a": ["1"], "c": ["2"]}, [], 0), "and one that is alike will do")
        self.assertEqual(self.owners([a, self.component("d", 22.5)], [own, copy]), ({"a": ["1"]}, [], 1), "but not one that only touches it")
        nowhere = dict(self.component("e", 20), box=None)
        self.assertEqual(self.owners([a, nowhere], [own, copy]), ({"a": ["1"]}, [], 1))
        for x, y, wide, high in ((20, 0, 13, 7), (21, 2, 1, 1), (20, 0, 9, 40), (20, 0, 12, 1)):
            self.assertEqual(self.owners([a, self.component("e", x, y, wide, high)], [own, copy]), ({"a": ["1"], "e": ["2"]}, [], 0), "whatever its size is, there or starting there")

    def test_a_duplicated_legend(self):
        there = [self.component("new a", 0), self.component("new b", 10)]
        notes = [self.note("1", "a", 0, view="old"), self.note("2", "b", 10, view="old", way=(0, -2))]
        self.assertEqual(self.owners(there, notes), ({"new a": ["1"], "new b": ["2"]}, [], 0), "the second one was moved by hand before")
        # One of the lines of a label was moved, too.
        lines = [self.note("1", "a", 0, view="old", line="Mark"), self.note("2", "a", 0, view="old", line="Width", way=(1, 0)), self.note("3", "b", 10, view="old")]
        self.assertEqual(self.owners(there, lines), ({"new a": ["1", "2"], "new b": ["3"]}, [], 0))
        # What somebody wrote in a copy was nobody's label in the first legend, and isn't one here. It is a line that the label doesn't have.
        lines = [self.note("1", "a", 0, view="old", line="Mark"), self.note("2", "a", 0, view="old", way=(6, 6), text="See A-601")]
        self.assertEqual(self.owners(there, lines), ({"new a": ["1"]}, [], 1))
        # Nor is a copy that was left far away, without a word changed.
        self.assertEqual(self.owners(there, [self.note("1", "a", 0, view="old", way=(0, 80))]), ({}, [], 1))
        # A copy of the label beside the label: the one in its place counts.
        self.assertEqual(self.owners(there, [self.note("1", "a", 0, view="old", way=(1, 1)), self.note("2", "a", 0, view="old")]), ({"new a": ["2"]}, [], 1))

    def test_a_component_that_was_copied_in_a_duplicated_legend(self):
        """With its label, before the tool was run there."""
        there = [self.component("new a", 0), self.component("newer a", 30, wide=4.0, high=5.0)]
        notes = [self.note("1", "a", 0, view="old"), self.note("2", "a", 0, view="old", way=(30, 0))]
        self.assertEqual(self.owners(there, notes), ({"new a": ["1"], "newer a": ["2"]}, [], 0))

    def test_a_line_that_was_moved_by_itself(self):
        a, b = self.component("a", 0), self.component("b", 20)
        own = [self.note("1", "a", 0, own=True, line="Mark"), self.note("2", "a", 0, own=True, line="Width")]
        copies = [self.note("3", "a", 0, way=(20, 0), line="Mark"), self.note("4", "a", 0, way=(20, -0.2), line="Width")]
        self.assertEqual(self.owners([a, b], own + copies), ({"a": ["1", "2"], "b": ["3", "4"]}, [], 0))
        found = self.plans.owners.owners({"uid": "here", "components": [a, b], "notes": own + copies})[0]
        self.assertEqual([[round(each, 6) for each in self.plans.owners.by_hand(note, b)] for note in sorted(found["b"], key=lambda note: note["uid"])], [[0, 0], [0, -0.2]])
        # Not one that was moved far, one that somebody wrote in, one that is there, or a label for all lines.
        for other in (self.note("4", "a", 0, way=(20, -40), line="Width"), self.note("4", "a", 0, way=(20, -0.2), line="Width", text="See A-601"),
                      self.note("4", "a", 0, way=(20, -0.2), line="Mark"), self.note("4", "a", 0, way=(20, -0.2))):
            self.assertEqual(self.owners([a, b], own + [copies[0], other]), ({"a": ["1", "2"], "b": ["3"]}, [], 1))
        # One line of a component's own label was cut and pasted.
        self.assertEqual(self.owners([a, b], own[:1] + [self.note("5", "a", 0, way=(1, 0), line="Width")]), ({"a": ["1", "5"]}, [], 0))

    def test_what_stands_there_by_chance(self):
        """A copy with other words that lies where another component's label would be. Nobody can tell whether it is one."""
        a, b, copy = self.component("a", 0), self.component("b", 20), self.note("2", "a", 0, way=(20, 0), text="See A-601")
        snapshot = {"uid": "here", "components": [a, b], "notes": [self.note("1", "a", 0, own=True), copy]}
        self.assertEqual([note["doubtful"] for note in self.plans.owners.owners(snapshot)[0]["b"]], [True])
        self.assertEqual([note["doubtful"] for note in self.plans.owners.owners(dict(snapshot, notes=[snapshot["notes"][0], dict(copy, text="D1")]))[0]["b"]], [False])
        there = [self.note("2", "a", 0, view="old", text="D1 existing")]
        self.assertEqual([note["doubtful"] for note in self.plans.owners.owners(dict(snapshot, components=[a], notes=there))[0]["a"]], [False], "in a duplicated legend it can only be that one")

    def test_a_swapped_type_and_what_somebody_wrote(self):
        wide = self.component("new a", -1.5, wide=6.0)
        self.assertEqual(self.owners([wide], [self.note("1", "a", 0, view="old")]), ({"new a": ["1"]}, [], 0))
        self.assertEqual(self.owners([wide], [self.note("1", "a", 0, view="old", text="D1 existing")]), ({}, [], 1), "it was about another door")
        self.assertEqual(self.owners([self.component("new a", 0)], [self.note("1", "a", 0, view="old", text="D1 existing")]), ({"new a": ["1"]}, [], 0), "it is in the label's place")
        self.assertEqual(self.owners([self.component("new a", 0)], [self.note("1", "a", 0, view="old", text="D1 existing", way=(1, 0))]), ({}, [], 1))

    def test_the_settings_of_its_own_labels_come_first(self):
        components = [self.component("a", 0), self.component("b", 20)]
        notes = [self.note("1", "a", 0, own=True, when="1", names=["Mark"]), self.note("2", "x", 20, view="old", when="2", names=["Width"])]
        snapshot = {"uid": "here", "components": components, "notes": notes, "styles": [], "first_style": None}
        self.assertEqual(self.plans.first_state(snapshot)["names"], ["Mark"])
        self.assertEqual(self.plans.first_state(dict(snapshot, notes=notes[1:]))["names"], ["Width"])


class RecordTests(RuleCase):
    def test_what_a_note_keeps(self):
        record = {"view": "v", "box": [0, 0, 1, 2], "anchor": [1.5, 2.0], "at": [1.5, 1.0], "by_hand": [0.0, 0.0], "position": "Top Left", "scale": 48, "text": "Tür",
                  "when": "x", "settings": {"names": ["Größe"], "styles": {"Größe": "s"}}}
        kept = self.rules.dump(record)
        self.assertIn("Größe", kept)
        self.assertEqual(self.rules.load(kept), dict(record, version=1))
        for change in ({"anchor": [1]}, {"at": "x"}, {"by_hand": ["1", 2]}, {"position": "Middle"}, {"scale": 0}, {"scale": None}, {"text": 5}, {"settings": []}, {"view": None}, {"box": [1, 2, 3]}, {"scale": "48"},
                       {"scale": True}, {"when": 5}, {"settings": {}}, {"settings": {"names": 5, "styles": None}}, {"settings": {"names": [5], "styles": None}},
                       {"settings": {"names": [], "styles": {"a": 5}}}, {"settings": {"names": [], "styles": "a"}}):
            self.assertIsNone(self.rules.load(self.rules.dump(dict(record, **change))), change)
        for text in ("", "{", "[]", "3", "null", "{}", kept.replace('"version": 1', '"version": 2'), kept.replace('"version": 1', '"version": null'),
                     kept.replace('"version": 1', '"version": true')):
            self.assertIsNone(self.rules.load(text), text)


class SettingTests(RuleCase):
    snapshot = {"styles": [{"uid": "a"}, {"uid": "b"}], "first_style": "a", "notes": []}

    def test_a_state_as_it_counts(self):
        found = self.plans.settings(self.snapshot, {"names": ["x", "y", "x"], "position": "Nowhere", "style": "gone", "styles": {"x": "b", "y": "gone", "z": "b"}, "with_names": 1})
        self.assertEqual(found, {"names": ["x", "y"], "with_names": True, "position": "Bottom Left", "style": "a", "styles": {"x": "b", "y": "a"}, "remove_old": True})
        self.assertEqual(self.plans.settings(self.snapshot, {"styles": {}, "names": ["x"], "style": "b"})["styles"], {"x": "b"}, "a line without a style has the usual one")
        self.assertFalse(self.plans.settings(self.snapshot, {"remove_old": False})["remove_old"])

    def test_the_newest_run_counts(self):
        notes = [{"own": True, "line": "", "component": "c", "record": {"when": when, "settings": {"names": [when]}}} for when in ("2026-12-01T10:00:00", "2026-12-24T09:00:00", "2026-12-03T10:00:00")]
        gone = {"own": True, "component": "gone", "record": {"when": "2026-12-25T10:00:00", "settings": {"names": ["other"]}}}
        self.assertEqual(self.plans.first_state(dict(self.snapshot, components=[{"uid": "c"}], notes=notes))["names"], ["2026-12-24T09:00:00"])
        self.assertEqual(self.plans.first_state(dict(self.snapshot, components=[{"uid": "c"}], notes=notes + [gone]))["names"], ["other"], "that was a run here, too")

    def test_how_much_of_two_boxes_is_the_same(self):
        for one, two, both, within in (((0, 0, 2, 2), (0, 0, 2, 2), 1, 1), ((0, 0, 2, 2), (1, 0, 3, 2), 1 / 3, 1 / 2), ((0, 0, 2, 2), (3, 0, 4, 2), 0, 0),
                                       ((0, 0, 2, 0), (0, 0, 2, 0), 1, 1), ((0, 0, 4, 4), (1, 1, 2, 2), 1 / 16, 1)):
            found = self.rules.shared(one, two)
            self.assertAlmostEqual(found[0], both, msg=(one, two))
            self.assertAlmostEqual(found[1], within, msg=(one, two))


if __name__ == "__main__":
    unittest.main()
