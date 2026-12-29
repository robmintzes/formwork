"""Auto Tag's rules on their own: where a tag goes, what lies on what, offsets as people write them, and what a drawing covers."""

from __future__ import annotations

import math
import random
import sys
import time
import unittest

from tests.support import auto_tag as support
from tests.support import revit_tags as rt
from tests.test_tool_ports import profile

BOX = (10, 20, 14, 22)          # an element, four feet by two


class RuleCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        held = support.loaded(profile("bimxbert"), rt.Document("Nothing"))
        held.__enter__()
        cls.addClassCleanup(held.__exit__, None, None, None)
        cls.placement, cls.drawing, cls.categories, cls.rules, cls.tally = [
            sys.modules.get("bimxbert_tags_" + name) for name in ("placement", "drawing", "categories", "rules", "tally")]


class PlacementTests(RuleCase):
    def test_where_a_tag_goes(self):
        target, head = self.placement.target, self.placement.head
        eighth = 1 / 96                                                 # half a foot at 1/4" = 1'-0"
        self.assertEqual([target(BOX, where, eighth, 48) for where in ("E", "NW", "S", "C")], [(14.5, 21), (9.5, 22.5), (12, 19.5), (12, 21)])
        self.assertEqual(target(BOX, "C", eighth, 48, (10.5, 20.5)), (10.5, 20.5), "the point that a room has")
        self.assertEqual(target(BOX, "E", eighth, 48, (10.5, 20.5)), (14.5, 21), "which is only for the middle")
        ink = (99, 49, 103, 52)                                         # a tag whose head at (100, 50) isn't in its middle
        self.assertEqual(head("E", (14.5, 21), ink, (100, 50)), (15.5, 21), "its left side is there, and the head is level with the element")
        self.assertEqual(head("NW", (9.5, 22.5), ink, (100, 50)), (6.5, 23.5))
        self.assertEqual(head("C", (12, 21), ink, (100, 50)), (12, 21))
        self.assertEqual(self.placement.shifted(ink, (100, 50), (15.5, 21)), (14.5, 20, 18.5, 23))

    def test_between_the_model_and_a_turned_view(self):
        frame = (3, 5, 0), (0.6, 0.8, 0), (-0.8, 0.6, 0)
        for point in ((0, 0), (7, -2), (-3.5, 11)):
            there = self.placement.in_model(point, frame)
            self.assertTrue(all(abs(a - b) < 1e-9 for a, b in zip(self.placement.in_plane(there, frame), point)))
        self.assertEqual(self.placement.moved((1, 2, 3), ((10, 0, 0), (0, 1, 0), (-1, 0, 0), (0, 0, 1))), (8, 1, 3))

    def test_inside_and_across(self):
        court = [[(0, 0), (30, 0), (30, 30), (0, 30)], [(10, 10), (20, 10), (20, 20), (10, 20)]]
        self.assertEqual([self.placement.is_inside(point, court) for point in ((5, 5), (15, 15), (31, 5))], [True, False, False])
        notch = [[(0, 0), (10, 0), (10, 4), (4, 4), (4, 10), (0, 10)]]
        for box, there in (((5, 5, 9, 9), False), ((3, 3, 5, 5), True), ((-5, 1, 15, 2), True), ((-5, -5, 20, 20), True), ((11, 0, 12, 1), False), ((1, 1, 2, 2), True)):
            with self.subTest(box=box):
                self.assertEqual(self.placement.seen_part(box, notch) is not None, there)

    def test_all_of_a_box_inside(self):
        turned = [(0, 0), (8, 6), (5, 10), (-3, 4)]
        for box, there in (((1, 3, 2, 4), True), ((1, 3, 6, 4), False), ((0, 0, 1, 1), False), ((-5, -5, 20, 20), False), ((1.5, 1.505, 2, 3), False), ((1.5, 1.52, 2, 3), True)):
            with self.subTest(box=box):
                self.assertEqual(self.placement.is_within(box, turned), there)

    def test_what_a_crop_leaves(self):
        seen = self.placement.seen_part
        wall, notch = (0, 5, 100, 6), [(0, 0), (40, 0), (40, 3), (10, 3), (10, 9), (0, 9)]
        self.assertEqual(seen(wall, [[(-5, 0), (30, 0), (30, 9), (-5, 9)]]), (0, 5, 30, 6))
        self.assertEqual(seen(wall, [notch]), (0, 5, 10, 6), "and not as far as the crop goes elsewhere")
        legs = [(0, 0), (99, 0), (99, 9), (70, 9), (70, 3), (20, 3), (20, 9), (0, 9)]
        self.assertEqual(seen(wall, [legs]), (70, 5, 99, 6), "the longer of the two pieces in the legs of a U, and not what is between them")
        turned = [(y, x) for x, y in legs]
        self.assertEqual(seen((5, 0, 6, 100), [turned]), (5, 70, 6, 99))
        self.assertIsNone(seen((5, 9, 8, 12), [[(0, 0), (20, 0), (20, 9), (0, 9)]]), "one that only touches it")
        self.assertEqual(seen((5, 4, 30, 4), [[(0, 0), (20, 0), (20, 9), (0, 9)]]), (5, 4, 20, 4), "one that is flat")
        self.assertEqual(seen(wall, [[(0, 0), (20, 0), (20, 9), (0, 9)], [(60, 0), (90, 0), (90, 9), (60, 9)]]), (60, 5, 90, 6), "the largest part of a split crop")
        self.assertEqual(seen((2, 2, 3, 3), [legs]), (2, 2, 3, 3))
        self.assertIsNone(seen((200, 2, 201, 3), [legs]))
        arms = [(0, -5), (20, -5), (20, 2), (3, 2), (3, 7), (20, 7), (20, 15), (0, 15)]
        self.assertEqual(seen((5, 0, 15, 10), [arms]), (5, 7, 15, 10), "neither of its center lines is in one of the arms")
        self.assertEqual(seen((0, 0, 10, 10), [[(0, 0), (10, 0), (5, 10)]]), (2.5, 5, 7.5, 5), "nothing is straight up in a triangle, so it is a line")

    def test_the_part_that_a_crop_leaves_is_the_largest(self):
        """Against all rectangles, in crops that are made of columns."""
        chance = random.Random(11)

        def size(part):
            return (part[2] - part[0] + 1) * (part[3] - part[1] + 1)
        for _ in range(200):
            columns, at, outline = [], 0, []
            for _ in range(chance.randint(1, 6)):
                columns.append((at, at + chance.randint(1, 4), chance.randint(0, 5), chance.randint(6, 12)))
                at = columns[-1][1]
            for left, right, _, top in columns:
                outline += [(left, top), (right, top)]
            for left, right, bottom, _ in reversed(columns):
                outline += [(right, bottom), (left, bottom)]
            box = (chance.randint(-3, at), chance.randint(-3, 8))
            box += box[0] + chance.randint(1, 20), box[1] + chance.randint(1, 12)
            best = 0
            for first in range(len(columns)):
                for last in range(first, len(columns)):
                    some = columns[first:last + 1]
                    part = max(box[0], some[0][0]), max([box[1]] + [each[2] for each in some]), min(box[2], some[-1][1]), min([box[3]] + [each[3] for each in some])
                    if part[0] < part[2] and part[1] < part[3]:
                        best = max(best, size(part))
            found = self.placement.seen_part(box, [outline])
            self.assertAlmostEqual(size(found) if found else 0, best)

    def test_what_is_seen_of_any_shape_is_found_and_nothing_else(self):
        """Outlines that cross themselves and each other, against a fine grid."""
        chance, inside = random.Random(12), self.placement.is_inside
        for _ in range(150):
            one, other = [[(chance.uniform(0, 10), chance.uniform(0, 10)) for _ in range(chance.randint(3, 7))] for _ in range(2)]
            grid = [(x / 4, y / 4) for x in range(41) for y in range(41)]
            spot = self.placement.spot_in([one], [other])
            if spot is None:
                self.assertFalse([point for point in grid if inside(point, [one]) and inside(point, [other])])
            else:
                self.assertTrue(inside(spot, [one]) and inside(spot, [other]))
            box = (2, 3, 8, 6)
            part = self.placement.seen_part(box, [one])
            if part is None:
                self.assertFalse([(u, v) for u, v in grid if 2 < u < 8 and 3 < v < 6 and inside((u, v), [one])])
            else:
                self.assertTrue(2 <= part[0] < part[2] <= 8 and 3 <= part[1] <= part[3] <= 6)
                for u in range(1, 8):
                    for v in range(1, 8):
                        self.assertTrue(inside((part[0] + (part[2] - part[0]) * u / 8, part[1] + (part[3] - part[1]) * v / 8), [one]))

    def test_a_spot_that_is_seen(self):
        room = [[(0, 0), (40, 0), (40, 12), (12, 12), (12, 34), (0, 34)]]
        crop = [[(15, -5), (40, -5), (40, 50), (15, 50)]]
        u, v = self.placement.spot_in(room, crop)
        self.assertEqual((u, v), (27.5, 6), "in the middle of what is seen of an L")
        self.assertIsNone(self.placement.spot_in(room, [[(15, 13), (40, 13), (40, 50), (15, 50)]]))
        self.assertEqual(self.placement.spot_in(room), (20, 6), "all of it")
        sliver = self.placement.spot_in(room, [[(11.99, 13), (40, 13), (40, 33), (11.99, 33)]])
        self.assertTrue(11.99 < sliver[0] < 12 and sliver[1] == 23, "however little that is")
        square, frame = [[(0, 0), (20, 0), (20, 20), (0, 20)]], [[(0, 0), (20, 0), (20, 20), (14, 20), (14, 4), (4, 4), (4, 20), (0, 20)]]
        self.assertTrue(self.placement.is_inside(self.placement.spot_in(square, frame), frame))

    def test_overlaps_are_all_found_once(self):
        chance = random.Random(3)

        def some(number, start):
            found = []
            for index in range(number):
                x, y = chance.uniform(0, 12), chance.uniform(0, 12)
                found.append((start + index, (x, y, x + chance.uniform(0, 4), y + chance.uniform(0, 4))))
            return found
        for _ in range(300):
            new, others = some(chance.randint(0, 9), 0), some(chance.randint(0, 9), 100)
            least = self.placement.TOUCHING * 48

            def on(a, b):
                return min(a[2], b[2]) - max(a[0], b[0]) > least and min(a[3], b[3]) - max(a[1], b[1]) > least
            wanted = [frozenset((a, b)) for index, (a, one) in enumerate(new) for b, two in new[index + 1:] + others if on(one, two)]
            found = self.placement.overlaps(new, others, 48)
            self.assertEqual(sorted(map(sorted, map(frozenset, found))), sorted(map(sorted, wanted)))
            self.assertTrue(all(one < 100 for one, _ in found), "a new one comes first")
        touching = [(1, (0, 0, 1, 1)), (2, (1, 0, 2, 1)), (3, (0, 1.0, 1, 2))]
        self.assertEqual(self.placement.overlaps(touching, [], 48), [])

    def test_offsets_as_people_write_them(self):
        read, name = self.placement.read_offset, self.placement.offset_name
        for text, inches in (("1/8", 0.125), (" 1 1/2\" ", 1.5), (".25", 0.25), ("0.25 in", 0.25), ("2", 2), ("0", 0), (u"3/16”", 0.1875), ("1  1/2", 1.5)):
            self.assertAlmostEqual(read(text, False) * 12, inches)
        for text, millimeters in (("3", 3), ("2.5mm", 2.5), ("2,5 mm", 2.5), ("50", 50)):
            self.assertAlmostEqual(read(text, True) * 304.8, millimeters)
        for text, metric in (("", False), ("x", False), ("1 2", False), ("1/0", False), ("-1", False), ("2.1", False), ("1/8", True), ("51", True), ("nan", False), ("1e-3", False), (None, False)):
            with self.subTest(text=text), self.assertRaises(ValueError):
                read(text, metric)
        for parts in range(129):
            self.assertAlmostEqual(read(name(parts / 64 / 12, False), False) * 12 * 64, parts)
        self.assertEqual([name(inches / 12, False) for inches in (0, 0.125, 1.5, 2)], ['0"', '1/8"', '1 1/2"', '2"'])


class DrawingTests(RuleCase):
    def text(self, words, **more):
        return {"text": words, "at": [0, 0], "along": [1, 0], "up": [0, 1], "width": 2.0, "height": 0.15, "h": "Center", "v": "Middle", "font": "Arial", "size": 0.1,
                "bold": False, "italic": False, "underline": False, "narrow": 1.0, "wraps": False, **more}

    def box(self, words, **more):
        return [round(side, 4) for side in self.drawing.text_box(self.text(words, **more))]

    def test_a_text_covers_what_it_says_and_not_its_frame(self):
        self.assertEqual(self.box("12345"), [-0.15, -0.075, 0.15, 0.075])
        self.assertEqual(self.box("12345", h="Left", v="Top"), [0, -0.15, 0.3, 0])
        self.assertEqual(self.box("1\r123456789\r12"), [-0.27, -0.075, 0.27, 0.075], "the longest line")
        self.assertEqual(self.box("1" * 100), [-1, -0.075, 1, 0.075], "it wraps at its frame")
        self.assertEqual(self.box("12345", narrow=0.5), [-0.075, -0.075, 0.075, 0.075])
        self.assertEqual(self.box("12345", along=[0, 1], up=[-1, 0]), [-0.075, -0.15, 0.075, 0.15])
        self.assertEqual(self.box(""), [-1, -0.075, 1, 0.075], "nothing says how wide it will be")

    def test_a_drawing_in_another_one(self):
        inner = self.drawing.drawing([[(0, 0), (1, 0)]], [{"loops": [[(0, 0), (1, 0), (1, 1)]], "masks": True}], [self.text("1")])
        there = self.drawing.placed(inner, (5, 5), (0, 1), (-1, 0))
        self.assertEqual((there["lines"], there["fills"][0]["loops"], there["fills"][0]["masks"]), ([[[5, 5], [5, 6]]], [[[5, 5], [5, 6], [4, 6]]], True))
        self.assertEqual((there["texts"][0]["at"], there["texts"][0]["along"], there["texts"][0]["up"]), ([5, 5], [0, 1], [-1, 0]))
        both = self.drawing.joined([inner, there])
        self.assertEqual((len(both["lines"]), len(both["texts"])), (2, 2))
        self.assertEqual(self.drawing.drawing()["box"], None)
        self.assertEqual(inner["lines"], [[(0, 0), (1, 0)]], "the first one is as it was")

    def turned(self, sample, degrees, points, position="NW"):
        """(what a tag that covers these points is taken for, whether that is close, how much it is too large on each side)"""
        c, s, extents = math.cos(math.radians(degrees)), math.sin(math.radians(degrees)), self.placement.extents
        found, is_close = self.drawing.Turned(sample, ((0, 0, 0), (c, s, 0), (-s, c, 0))).box(extents([(u * c - v * s, u * s + v * c) for u, v in points]), position)
        real = extents(points)
        return found, is_close, [real[0] - found[0], real[1] - found[1], found[2] - real[2], found[3] - real[3]] if found else None

    def test_a_text_with_line_breaks_in_a_turned_view(self):
        """However many lines a value has and however short they are, the tag is never taken for smaller than it is."""
        chance = random.Random(21)
        for _ in range(800):
            v, h, lines = chance.choice(("Top", "Middle", "Bottom")), chance.choice(("Left", "Center", "Right")), [chance.randint(1, 9) for _ in range(2)]
            texts = [self.text("101", at=[0, at], v=v, h=h) for at in (0.3, -0.3)]
            points = []
            for text, number in zip(texts, lines):
                left, bottom, right, top = self.drawing._frame_box(dict(text, height=0.15 * number), chance.uniform(0.03, 1.2))
                points += [(left, bottom), (right, bottom), (right, top), (left, top)]
            found, _, over = self.turned(self.drawing.drawing([], [], texts), chance.uniform(0, 360), points)
            self.assertGreater(min(over), -1e-6, lines)

    def test_whether_a_tag_is_close_in_a_turned_view(self):
        box = [(-0.4, -0.1), (0.4, -0.1), (0.4, 0.1), (-0.4, 0.1)]
        line = [(-0.3, -0.075), (0.3, -0.075), (0.3, 0.075), (-0.3, 0.075)]
        alone, framed = self.drawing.drawing([], [], [self.text("101")]), self.drawing.drawing([box], [], [self.text("101")])
        for degrees in (3, 10, 20, 25, 65, 80):
            found, is_close, over = self.turned(alone, degrees, line)
            self.assertEqual((is_close, max(over) < 0.05), (True, True), "one line is all that explains its box, at {} degrees".format(degrees))
        self.assertEqual(self.turned(alone, 44, line)[1], False, "two short ones look the same there")
        for position, is_close in (("E", True), ("W", True), ("N", False), ("SE", False), ("C", True)):
            self.assertEqual(self.turned(framed, 35, box, position)[1], is_close, "more lines go out of the frame above and below, and not at its sides")
        self.assertEqual(self.turned(framed, 8, box, "N")[1], True)

    def test_many_texts_and_one_without_an_end(self):
        stack = self.drawing.drawing([], [], [self.text("101", at=[0, 0.2 * index]) for index in range(13)])
        points = [(x, y) for x in (-0.3, 0.3) for y in (-0.075, 2.475)]
        start = time.perf_counter()
        _, _, over = self.turned(stack, 30, points)
        self.assertLess(time.perf_counter() - start, 1)
        self.assertGreater(min(over), -1e-6)
        self.assertEqual(self.turned(self.drawing.drawing([], [], [self.text("101", height=1e-4, size=0)]), 30, points)[:2], (None, False), "Revit's own box is as good as any then")

    def test_what_texts_of_several_lines_cover_in_a_turned_view(self):
        """Near 45 degrees nobody can tell a longer text from a higher one, so it is taken for both."""
        chance, extents = random.Random(9), self.placement.extents
        far = {}
        for _ in range(1500):
            degrees, width, points = chance.uniform(0, 360), chance.choice((0.6, 2.0)), []
            c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
            for at in (0.1, 0.3):
                number = chance.choice((1, 1, 2, 3))
                half = chance.uniform(0.02, width / 2) if number == 1 else chance.uniform(width / 4, width / 2)
                points += [(x, at + y) for x in (-half, half) for y in (-0.075 * number, 0.075 * number)]
            sample = self.drawing.drawing([], [], [self.text("101", at=[0, at], width=width) for at in (0.1, 0.3)])
            measured, real = extents([(u * c - v * s, u * s + v * c) for u, v in points]), extents(points)
            found = self.drawing.Turned(sample, ((0, 0, 0), (c, s, 0), (-s, c, 0))).box(measured, "C")[0]
            over = [real[0] - found[0], real[1] - found[1], found[2] - real[2], found[3] - real[3]]
            self.assertGreater(min(over), -1e-6)
            off = abs(degrees % 90 - 45) > 35
            far[off] = max(far.get(off, 0), max(over))
        self.assertLess(far[False], 1, "a text can have many lines in a box that is half empty, so the report calls that loose")
        self.assertLess(far[True], 0.18)

    def test_what_a_tag_covers_in_a_turned_view(self):
        """Revit's box is along the axes of the model. The texts of the project are longer or shorter than the samples."""
        chance, sin, cos, extents = random.Random(5), math.sin, math.cos, self.placement.extents
        circle = [(0.2 * cos(step / 24 * math.pi), 0.2 * sin(step / 24 * math.pi)) for step in range(49)]
        box = [(-0.4, -0.1), (0.4, -0.1), (0.4, 0.1), (-0.4, 0.1), (-0.4, -0.1)]
        for name, lines in (("nothing", []), ("a circle", [circle]), ("a box", [box])):
            most = 0
            for _ in range(200):
                angle, up, h = chance.uniform(0, 2 * math.pi), chance.random() < 0.5, chance.choice(("Left", "Center", "Right"))
                sample, real = [self.drawing.drawing(lines, [], [self.text("1" * chance.randint(1, 20), at=[0, 0.1], h=h), self.text("1" * chance.randint(1, 20), at=[0, 0.3], h=h)]) for _ in range(2)]
                if up:
                    sample, real = self.drawing.turned(sample), self.drawing.turned(real)
                frame = (0, 0, 0), (cos(angle), sin(angle), 0), (-sin(angle), cos(angle), 0)
                points = [point for line in real["lines"] for point in line]
                lean = chance.choice((0, 0.025))            # nobody knows whether Revit measures a line or its letters
                for text in real["texts"]:
                    left, bottom, right, top = self.drawing.text_box(text)
                    left, right, bottom, top = (left + lean, right - lean, bottom, top) if up else (left, right, bottom + lean, top - lean)
                    points += [(left, bottom), (right, bottom), (right, top), (left, top)]
                measured = extents([(u * cos(angle) - v * sin(angle), u * sin(angle) + v * cos(angle)) for u, v in points])
                found = self.drawing.Turned(sample, frame).box(measured, "C")[0]
                box_of_it = extents(points)
                over = [box_of_it[0] - found[0], box_of_it[1] - found[1], found[2] - box_of_it[2], found[3] - box_of_it[3]]
                self.assertGreater(min(over), -1e-9, (name, "a tag that is taken for smaller than it is would lie on its element"))
                most = max(most, max(over))
            self.assertLess(most, 0.6, name)
        # A family that draws something else than what Revit shows, and one that draws a bit less.
        there = self.drawing.Turned(self.drawing.drawing([box]), frame)
        self.assertEqual(there.box([-1, -1, 1, 1], "C"), (None, False))
        around = extents([(u * cos(angle) - v * sin(angle), u * sin(angle) + v * cos(angle)) for u, v in box])
        found = there.box([around[0] - 0.04, around[1], around[2], around[3]], "C")[0]
        self.assertEqual([round(side, 9) for side in found], [-0.44, -0.14, 0.44, 0.14])
        # A text that is empty in the project, one that wraps, and a tag that is all empty.
        self.assertEqual([round(side, 9) for side in self.drawing.Turned(self.drawing.drawing([box], [], [self.text("1", at=[0, 2])]), frame).box(around, "C")[0]], [-0.4, -0.1, 0.4, 0.1])
        half = [[(-0.15, -0.1), (0.15, -0.1), (0.15, 0.1), (-0.15, 0.1)]]
        frame = (0, 0, 0), (cos(0.5), sin(0.5), 0), (-sin(0.5), cos(0.5), 0)
        around = extents([(u * cos(0.5) - v * sin(0.5), u * sin(0.5) + v * cos(0.5)) for u, v in half[0]])
        for width, right in ((0.2, 0.15), (0.6, 0.177)):
            self.assertEqual(round(self.drawing.Turned(self.drawing.drawing(half, [], [self.text("1", width=width)]), frame).box(around, "C")[0][2], 3), right)
        self.assertIsNone(self.drawing.Turned(self.drawing.drawing([], [], [self.text("1", at=[0, 2])]), frame).box(around, "C")[0])

    def test_every_category_has_something_to_draw(self):
        for row in self.categories.ROWS:
            for room in self.drawing.ROOMS:
                box, lines, _ = self.drawing.element(row["glyph"], room)
                self.assertTrue(lines and box[0] < box[2] and box[1] < box[3], row["glyph"])
                self.assertAlmostEqual(box[0] + box[2], 0)
                self.assertAlmostEqual(box[1] + box[3], 0)

    def test_the_shapes_of_rooms(self):
        for room, in_the_middle in (("rectangle", True), ("l", False), ("u", False)):
            _, outline, point = self.drawing.ROOMS[room]
            self.assertEqual(self.placement.is_inside((0, 0), [outline]), in_the_middle)
            self.assertTrue(self.placement.is_inside(point, [outline]))


class CountTests(RuleCase):
    def test_two_parts_of_a_run(self):
        def view(number, **more):
            return {**self.tally.result_of({"view": number, "name": str(number)}), **more}
        still, again, by_now, other = [("OST_Doors", (0, number), "No.") for number in (5, 6, 7, 8)]
        earlier = [view(1, made=2, tags=["a", "b"], notes=["N"], warnings=["W"], overlaps=1, on_others=["a"], refused=[still, again, by_now]), view(2, status="unsure", why="Nobody knows.", made=3, tags=["x", "y", "z"])]
        later = [view(1, notes=["N", "M"], refused=[again[:2] + ("Never.",), other]), view(2, made=1, tags=["c"]), view(3)]
        tags = self.tally.Tagged()
        tags.renew(1, 1, [("OST_DoorTags", (0, 7))], {})
        one, two, three = self.tally.joined(earlier, later, tags)
        self.assertEqual((one["made"], one["tags"], one["notes"], one["warnings"], one["overlaps"], one["on_others"]), (2, ["a", "b"], ["N", "M"], ["W"], 1, ["a"]))
        self.assertEqual(one["refused"], [still, again[:2] + ("Never.",), other], "one that has a tag by now is no problem anymore")
        self.assertEqual((two["status"], two["why"], two["notes"], two["made"], two["tags"], three["view"]), ("done", "", ["Before that: Nobody knows."], 4, ["x", "y", "z", "c"], 3))
        self.assertEqual([each["view"] for each in self.tally.joined(earlier, later[:1], tags)], [1, 2])
        # What has a tag by now has it in each view that shares it, also in one that wasn't done again.
        tags.renew(2, 1, [("OST_DoorTags", (0, 5))], {})
        self.assertEqual([each["refused"] for each in self.tally.joined([view(1, refused=[still, again])], [view(2)], tags)], [[again], []])

    def test_a_result_without_the_tags_that_are_gone(self):
        result = {**self.tally.result_of({"view": 1, "name": "A"}), "made": 3, "tags": ["a", "b", "c"], "on_others": ["a", "b"], "overlaps": 2}
        left = self.tally.without(result, {"a", "x"})
        self.assertEqual((left["made"], left["tags"], left["on_others"], left["overlaps"], left["gone"]), (2, ["b", "c"], ["b"], 1, 1))
        self.assertEqual(self.tally.report([left], 0, 1)["summary"], "2 tags in 1 view. 1 tag lies on another, 1 tag is gone again.")
        self.assertEqual(result["tags"], ["a", "b", "c"], "a Redo brings them back")

    def test_a_tag_counts_in_every_view_that_shares_it(self):
        tags = self.tally.Tagged()
        tags.renew(1, 1, [(self.categories.ANY_CATEGORY, (0, 8))], {})
        tags.renew(2, 1, [(self.categories.ANY_CATEGORY, (0, 8))], {"OST_DoorTags": 2, self.categories.ANY_CATEGORY: 1})
        tags.in_links[2] = {"OST_DoorTags": 1}
        tags.renew(4, 4, [], {})
        tags.add(2, "OST_DoorTags", (0, 7))
        self.assertEqual([tags.has(view, "OST_DoorTags", (0, 7)) for view in (1, 2, 4, 9)], [True, True, False, False])
        self.assertEqual([tags.has(2, "OST_RoomTags", key) for key in ((0, 7), (0, 8), (5, 8))], [False, True, False])
        self.assertEqual([tags.unread_in(view, "OST_DoorTags") for view in (1, 2, 4, 9)] + [tags.unread_in(1, "OST_RoomTags")], [3, 4, 0, 0, 1], "a link is of the view that shows it")
        self.assertEqual(tags.all_unread(), 4)

    def test_which_views_get_tags(self):
        def record(view, *items):
            return {"view": view, "items": [{"host": host, "element": (0, number)} for host, number in items]}
        tags = self.tally.Tagged()
        for view, primary in ((1, 1), (2, 1), (3, 3), (4, 1)):
            tags.renew(view, primary, [("OST_DoorTags", (0, 9))], {})
        records = [record(1, ("OST_Doors", 7)), record(2, ("OST_Doors", 7), ("OST_Doors", 9)), record(3, ("OST_Doors", 7)), record(4, ("OST_Doors", 7), ("OST_Doors", 8)), record(5, ("OST_Rooms", 1)), record(6)]
        self.assertEqual(self.tally.to_do(records, ["OST_Doors"], tags), [0, 2, 3], "the second one shows nothing that the first doesn't, and shares its tags")
        self.assertEqual(self.tally.to_do(records, ["OST_Doors", "OST_Rooms"], tags), [0, 2, 3, 4])
        self.assertEqual(self.tally.to_do(records, ["OST_Doors"], tags, [0, 2]), [1, 3], "what the first one has left is there for the second")

    def test_a_report(self):
        def view(name, status="done", made=0, **more):
            return {**self.tally.result_of({"view": 1, "name": name}), "status": status, "made": made, **more}
        refused = {"refused": [("OST_Doors", (0, 7), "No."), ("OST_Doors", (5, 7), "No.")]}
        for views, stopped, status, summary in (
                ([view("A", made=3), view("B")], False, "success", "3 tags in 1 view."), ([view("A", made=1), view("B", made=1)], False, "success", "2 tags in 2 views."),
                ([view("A", made=3), view("B", "failed")], False, "partial", "3 tags in 1 view. 1 view failed."), ([view("A", made=3, **refused)], False, "partial", "3 tags in 1 view. 2 elements got none."),
                ([view("A", "left"), view("B", "failed")], False, "failed", "No tags were made. 1 view failed, 1 view was left alone."),
                ([view("A", made=9, overlaps=1)], False, "success", "9 tags in 1 view. 1 tag lies on another."), ([view("A")], False, "success", "No tags were made."),
                ([view("A", made=3), view("B", "unsure")], True, "unsure", "Revit did not confirm what is left in B. 3 tags in 1 view. Stopped after 2 of 5 views."),
                ([view("B", "unsure")], False, "unsure", "Revit did not confirm what is left in B."),
                ([view("A", made=3)], True, "stopped", "3 tags in 1 view. Stopped after 1 of 5 views."), ([], True, "stopped", "No tags were made. Stopped after 0 of 5 views.")):
            with self.subTest(summary=summary, status=status):
                report = self.tally.report(views, 5 - len(views) if stopped else 0, 5)
                self.assertEqual((report["status"], report["summary"], len(report["views"])), (status, summary, len(views)))
                self.assertFalse(any("tags" in each or "on_others" in each for each in report["views"]), "the page has no use for their ids")
                self.assertEqual([(each["without"], each["refused"]) for each in report["views"] if each["refused"]],
                                 [(1, [{"label": "Doors", "reason": "No.", "number": 2}]) for each in views if each["refused"]], "Revit can't select the one in a link")

    def test_the_same_reason_is_said_once(self):
        refused = [(host, (link, 7), reason) for host, link, reason in (("OST_Doors", 0, "No."), ("OST_Doors", 5, "No."), ("OST_Doors", 0, "Never."), ("OST_Rooms", 0, "No."))]
        self.assertEqual(self.tally.to_select(refused), [7, 7, 7], "not the one in a linked model")
        self.assertEqual([(each["label"], each["reason"], each["number"]) for each in self.tally.grouped(refused)], [("Doors", "No.", 2), ("Doors", "Never.", 1), ("Rooms", "No.", 1)])


if __name__ == "__main__":
    unittest.main()
