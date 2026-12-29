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
        self.assertEqual((lines, missing), ([{"name": "Rating", "text": "Rating : —", "blank": True}, {"name": "Note", "text": "Note : a\nb", "blank": False}], ["Cost"]))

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


class RecordTests(RuleCase):
    def test_what_a_note_keeps(self):
        record = {"view": "v", "box": [0, 0, 1, 2], "anchor": [1.5, 2.0], "at": [1.5, 1.0], "by_hand": [0.0, 0.0], "height": 0.01, "position": "Top Left", "scale": 48, "text": "Tür",
                  "when": "x", "settings": {"names": ["Größe"]}}
        kept = self.rules.dump(record)
        self.assertIn("Größe", kept)
        self.assertEqual(self.rules.load(kept), dict(record, version=1))
        for change in ({"anchor": [1]}, {"at": "x"}, {"by_hand": ["1", 2]}, {"position": "Middle"}, {"scale": 0}, {"scale": None}, {"text": 5}, {"settings": []}, {"view": None}, {"box": [1, 2, 3]}, {"scale": "48"},
                       {"height": None}):
            self.assertIsNone(self.rules.load(self.rules.dump(dict(record, **change))), change)
        for text in ("", "{", "[]", "3", "null", "{}", kept.replace('"version": 1', '"version": 2'), kept.replace('"version": 1', '"version": null')):
            self.assertIsNone(self.rules.load(text), text)


class SettingTests(RuleCase):
    snapshot = {"styles": [{"uid": "a"}, {"uid": "b"}], "first_style": "a", "notes": []}

    def test_a_state_as_it_counts(self):
        found = self.plans.settings(self.snapshot, {"names": ["x", "y", "x"], "position": "Nowhere", "style": "gone", "styles": {"x": "b", "y": "gone", "z": "b"}, "with_names": 1})
        self.assertEqual(found, {"names": ["x", "y"], "with_names": True, "position": "Bottom Left", "style": "a", "styles": {"x": "b", "y": "a"}, "remove_old": True})
        self.assertEqual(self.plans.settings(self.snapshot, {"styles": {}, "names": ["x"], "style": "b"})["styles"], {"x": "b"}, "a line without a style has the usual one")
        self.assertFalse(self.plans.settings(self.snapshot, {"remove_old": False})["remove_old"])

    def test_the_newest_run_counts(self):
        notes = [{"own": True, "component": "c", "record": {"when": when, "settings": {"names": [when]}}} for when in ("2026-12-01T10:00:00", "2026-12-24T09:00:00", "2026-12-03T10:00:00")]
        gone = {"own": True, "component": "gone", "record": {"when": "2026-12-25T10:00:00", "settings": {"names": ["other"]}}}
        self.assertEqual(self.plans.first_state(dict(self.snapshot, components=[{"uid": "c"}], notes=notes + [gone]))["names"], ["2026-12-24T09:00:00"])

    def test_how_much_of_two_boxes_is_the_same(self):
        for one, two, wanted in (((0, 0, 2, 2), (0, 0, 2, 2), 1), ((0, 0, 2, 2), (1, 0, 3, 2), 1 / 3), ((0, 0, 2, 2), (3, 0, 4, 2), 0), ((0, 0, 2, 0), (0, 0, 2, 0), 1), ((0, 0, 4, 4), (1, 1, 2, 2), 1 / 16)):
            self.assertAlmostEqual(self.rules.shared(one, two), wanted, msg=(one, two))


if __name__ == "__main__":
    unittest.main()
