# SPDX-License-Identifier: MIT
"""Curve Boolean: the geometry, and the generated tool on a stand-in for Revit."""

from __future__ import annotations

import json
import math
import random
import types
import unittest
from unittest import mock

from formwork_engine.adapters.curve_boolean import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from tests.support import curve_boolean, revit_curves, revit_regions
from tests.support.revit_regions import Canceled, Line, View, XYZ, box, circle, draw, ellipse
from tests.test_tool_ports import profile

regions, offsets = types.ModuleType("bimxbert_boolean_regions"), types.ModuleType("offsets")
exec(compile(render_template(TOOL, "regions.py", template_values(profile("bimxbert"), TOOL)), "regions.py", "exec"), regions.__dict__)
with mock.patch.dict("sys.modules", {"bimxbert_boolean_regions": regions}):
    exec(compile(render_template(TOOL, "offsets.py", template_values(profile("bimxbert"), TOOL)), "offsets.py", "exec"), offsets.__dict__)
Segment, Arrangement, NoRegions, TAU = regions.Segment, regions.Arrangement, regions.NoRegions, regions.TAU


def path(*points):
    return [Segment(a, b) for a, b in zip(points, points[1:])]


def square(left, low, size):
    return path((left, low), (left + size, low), (left + size, low + size), (left, low + size), (left, low))


def ring(x, y, radius):
    return Segment((x + radius, y), (x + radius, y), 0, (x, y), TAU)


def oval(x, y, across, up, turned=0.0):
    a, b = (across * math.cos(turned), across * math.sin(turned)), (-up * math.sin(turned), up * math.cos(turned))
    return Segment((x + a[0], y + a[1]), (x + a[0], y + a[1]), 0, (x, y), TAU, (a, b))


def drafted(luck) -> list:
    """[(center of a conic or first point, second point or None, radii, start, sweep)]: rectangles whose lines may go too far, circles, ellipses, arcs with their chord, and single lines."""
    made = []
    for _ in range(luck.randint(1, 5)):
        what, x, y = luck.choice(["rectangle", "rectangle", "circle", "ellipse", "arc", "line"]), luck.randint(-6, 6), luck.randint(-6, 6)
        if what == "rectangle":
            right, top, over = x + luck.randint(1, 9), y + luck.randint(1, 9), luck.choice([0, 0, 1])
            made += [((x - over, y), (right + over, y)), ((right, y - over), (right, top + over)), ((right + over, top), (x - over, top)), ((x, top + over), (x, y - over))]
        elif what == "line":
            made.append(((x, y), (x + luck.randint(-9, 9), y + luck.randint(1, 9))))
        elif what == "arc":
            radius, start, sweep = luck.randint(1, 5), luck.randint(0, 3) * math.pi / 2, luck.randint(1, 3) * math.pi / 2
            made += [((x, y), None, (radius, radius), start, sweep)] + [tuple((x + radius * math.cos(angle), y + radius * math.sin(angle)) for angle in (start, start + sweep))]
        else:
            across = luck.randint(1, 6)
            made.append(((x, y), None, (across, across if what == "circle" else luck.randint(1, 6)), luck.choice([0.0, 1.0]), TAU))
    return made


def laid_out(made, turn=0.0, aside=0.0, back=False) -> list:
    def at(x, y):
        return aside + math.cos(turn) * x - math.sin(turn) * y, -aside + math.sin(turn) * x + math.cos(turn) * y
    found = []
    for number, (first, second, *more) in enumerate(made):
        if second is not None:
            edge = Segment(at(*first), at(*second), number)
        else:
            (across, up), start, sweep = more
            ends = [at(first[0] + across * math.cos(angle), first[1] + up * math.sin(angle)) for angle in (start, start + sweep)]
            axes = None if across == up else ((across * math.cos(turn), across * math.sin(turn)), (-up * math.sin(turn), up * math.cos(turn)))
            edge = Segment(ends[0], ends[0] if sweep == TAU else ends[1], number, at(*first), sweep, axes)
        found.append(edge.reverse() if back else edge)
    return found


def areas_of(curves) -> list:
    try:
        there = Arrangement(curves)
    except NoRegions as reason:
        assert "don't enclose" in str(reason), reason
        return []
    assert abs(sum(edge.area() for group in there.region_groups(range(len(there.regions))) for loop in group for edge in loop) - sum(region.area for region in there.regions)) < 1e-4
    return sorted(region.area for region in there.regions)


class RegionTests(unittest.TestCase):
    def areas(self, *curves):
        return [round(region.area, 6) for region in Arrangement([edge for each in curves for edge in (each if isinstance(each, list) else [each])]).regions]

    def test_what_curves_enclose(self) -> None:
        lens = 2 * (4 * math.acos(0.5) - 0.5 * 2 * math.sqrt(3))
        for curves, areas in (((square(0, 0, 10),), [100]), ((square(0, 0, 10), square(2, 2, 2)), [96, 4]), ((square(0, 0, 10), square(5, 5, 10)), [75, 75, 25]),
                              ((ring(0, 0, 2), ring(2, 0, 2)), [4 * math.pi - lens, 4 * math.pi - lens, lens]), ((oval(0, 0, 4, 2),), [8 * math.pi]),
                              ((square(0, 0, 10), Segment((-5, 5), (15, 5))), [50, 50]), ((square(0, 0, 2), square(2, 0, 2)), [4, 4])):
            found = self.areas(*curves)
            self.assertEqual(len(found), len(areas))
            for one, other in zip(found, sorted(areas, reverse=True)):
                self.assertAlmostEqual(one, other, 5)

    def test_arcs_of_one_circle_that_overlap(self) -> None:
        def arc(start, sweep):
            a, b = [(3 * math.cos(math.radians(angle)), 3 * math.sin(math.radians(angle))) for angle in (start, start + sweep)]
            return Segment(a, b, 0, (0, 0), math.radians(sweep))
        for sweeps in (((0, 250), (200, 200)), ((0, 250), (40, -200)), ((10, 300), (200, 250), (0, 45))):
            found = Arrangement([arc(*each) for each in sweeps])
            self.assertEqual([round(region.area, 6) for region in found.regions], [round(9 * math.pi, 6)])

    def test_a_line_that_ends_inside(self) -> None:
        found = Arrangement(square(0, 0, 10) + path((0, 5), (5, 5), (5, 7)))
        self.assertEqual((len(found.regions), len(found.regions[0].outer), found.regions[0].area), (1, 5, 100))

    def test_a_point_as_high_as_a_corner(self) -> None:
        region = Arrangement(path((0, 5), (5, 0), (10, 5), (5, 10), (0, 5))).regions[0]
        self.assertEqual([region.contains(point) for point in ((5, 5), (-5, 5), (15, 5), (4, 10), (6, 0))], [True, False, False, False, False])

    def test_a_point_as_high_as_the_ends_of_arcs(self) -> None:
        region = Arrangement(square(-5, -5, 10) + [ring(0, 0, 2)]).regions[0]
        self.assertEqual([region.contains(point) for point in ((0, 0), (3, 0), (-3, 0), (0, 2.5))], [False, True, True, True])

    def test_random_drawings_add_up(self) -> None:
        """All regions together are as large as what is inside of any of the curves, measured by throwing darts."""
        luck = random.Random(7)
        for _ in range(12):
            curves = []
            for _ in range(luck.randint(2, 5)):
                x, y = luck.uniform(-5, 5), luck.uniform(-5, 5)
                curves += luck.choice([lambda: [ring(x, y, luck.uniform(1, 5))], lambda: square(x, y, luck.uniform(1, 6)), lambda: [oval(x, y, luck.uniform(2, 5), luck.uniform(1, 2), luck.uniform(0, 3))]])()
            found = Arrangement(curves).regions
            darts = [(luck.uniform(-12, 12), luck.uniform(-12, 12)) for _ in range(1500)]
            hits = [len([region for region in found if region.contains(dart)]) for dart in darts]
            self.assertLessEqual(max(hits), 1, "no place is in two regions")
            self.assertAlmostEqual(sum(region.area for region in found) / 576, sum(hits) / 1500, delta=0.05)
            for region in found:
                self.assertTrue(region.contains(region.label_point()))

    def test_curves_that_dont_enclose_anything(self) -> None:
        for curves, why in ((path((0, 0), (5, 0), (5, 5)), "don't enclose an area"), ([], "up to 200"), ([ring(0, 0, 1)] * 201, "up to 200"), ([Segment((0, 0), (0, 0))], "too short")):
            with self.assertRaisesRegex(NoRegions, why):
                Arrangement(curves)
        with self.assertRaisesRegex(NoRegions, "so close to each other"):
            Arrangement(square(0, 0, 10) + path((0, 0), (10, 0.000001), (0, 1)))

    def test_a_rectangle_beside_one_with_a_line_that_goes_too_far(self) -> None:
        """In the sixteenth digit, the corner of the second one was higher than the middle of the first one, and that made the first one a hole of it."""
        there = Arrangement(path((0, 0), (0, 14), (-1, 14), (-1, 0), (0, 0)) + path((3, 0), (7, 0)) + path((7, 0), (7, 25)) + path((7, 7), (3, 7), (3, 0)))
        self.assertEqual(([round(region.area, 6) for region in there.regions], len(there.region_groups([0, 1]))), ([28, 14], 2))
        # The same in the bend of one that reaches around it.
        around = path((-5, -1), (-5, -2), (12, -2), (12, 20), (7, 20)) + path((7, 0), (7, 25)) + path((7, 7), (3, 7), (3, -1), (-5, -1))
        there = Arrangement(path((0, 0), (0, 14), (-1, 14), (-1, 0), (0, 0)) + around)
        self.assertEqual([(round(region.area, 6), len(region.holes)) for region in there.regions], [(154, 0), (14, 0)])

    def test_where_curves_touch_there_is_one_place(self) -> None:
        """Also where a circle begins there, and where a third curve goes through."""
        for number in range(40):
            turn = number * 0.157
            for start in (math.pi / 2, 0.0, 1.0):
                made = [((2, -6), None, (7, 7), start, TAU), ((-4, 1), (9, 1)), ((2, -3), (2, 6)), ((9, 1), (2, 6)), ((-4, 1), (2, 6))]
                there = Arrangement(laid_out(made, turn, 30 * number))
                self.assertGreater(min(edge.length for edge in there.edges), 0.5, (number, start))
                self.assertEqual(len(there.regions), 3, (number, start))

    def test_crossings_with_another_one_half_way_between(self) -> None:
        for curves, count in (([ring(0, 0, 5), oval(0, 0, 7, 1)], 5), ([oval(0, 0, 5, 3), ring(-2, 0, 3)], 4)):
            for each in (curves, curves[::-1]):
                self.assertEqual(len(Arrangement(each).regions), count)

    def test_a_triangle_inside_of_a_flat_ellipse(self) -> None:
        for halves in (2, 1):
            whole = Segment((10 * math.cos(-0.45), math.sin(-0.45)), (10 * math.cos(-0.45), math.sin(-0.45)), 0, (0, 0), TAU, ((10, 0), (0, 1)))
            curves = [whole.portion(0, .5), whole.portion(.5, 1)] if halves == 2 else [whole.portion(0, .5), Segment(whole.point(.5), whole.a)]
            corner = whole.a
            others = [(corner[0] + math.cos(math.radians(angle)), corner[1] + math.sin(math.radians(angle))) for angle in (24, 30)]
            curves += path(corner, others[0], others[1], corner)
            for number, edge in enumerate(curves):
                edge.source = number
            there = Arrangement(curves)
            self.assertAlmostEqual(sum(region.area for region in there.regions), 10 * math.pi / (1 if halves == 2 else 2), 6)
            self.assertEqual(len(there.region_groups([0, 1])), 1)

    def test_the_order_the_direction_and_the_angle_of_curves_dont_matter(self) -> None:
        """On whole numbers, things line up, touch and overshoot, as in a drafter's drawing."""
        for case in range(60):
            luck = random.Random(case)
            made = drafted(luck)
            order = luck.sample(made, len(made))
            first = areas_of(laid_out(made))
            for other in (laid_out(order), laid_out(made, back=True), laid_out(order, luck.uniform(0, 7), luck.uniform(-200, 200))):
                self.assertEqual(len(first), len(areas_of(other)), case)
                for one, two in zip(first, areas_of(other)):
                    self.assertAlmostEqual(one, two, 3, case)

    def test_curves_that_touch(self) -> None:
        there = Arrangement([ring(0, 0, 2), ring(1, 0, 1), ring(4, 0, 2)])
        self.assertEqual([round(region.area / math.pi, 6) for region in there.regions], [4, 3, 1])
        self.assertEqual([len(loop) for loop in there.region_groups([1])[0]], [2, 2])
        there = Arrangement(square(-2, -2, 4) + [ring(0, 0, 2), oval(0, 0, 2, 1)])
        self.assertEqual([round(region.area, 6) for region in there.regions], [round(area, 6) for area in [2 * math.pi] + [math.pi] * 2 + [4 - math.pi] * 4])

    def test_round_corners_and_waves_at_any_angle(self) -> None:
        """Where a side goes over into a round corner, they touch, and at most angles not to the last digit."""
        luck = random.Random(3)
        for _ in range(60):
            turn, x, y, width, height, radius = luck.uniform(0, 7), luck.uniform(-300, 300), luck.uniform(-300, 300), luck.uniform(3, 20), luck.uniform(14, 40), luck.uniform(0.1, 1.4)

            def at(right, up):
                return x + math.cos(turn) * right - math.sin(turn) * up, y + math.sin(turn) * right + math.cos(turn) * up
            corners = [Segment(at(cx + radius * across, cy + radius * along), at(cx - radius * along, cy + radius * across), number, at(cx, cy), math.pi / 2)
                       for number, (cx, cy, across, along) in enumerate(((width - radius, radius, 0, -1), (width - radius, height - radius, 1, 0), (radius, height - radius, 0, 1), (radius, radius, -1, 0)))]
            sides = [Segment(corners[at].b, corners[(at + 1) % 4].a, 4 + at) for at in range(4)]
            wave = [Segment(at(0, height / 2), at(width / 2, height / 2), 8, at(width / 4, height / 2), -math.pi), Segment(at(width / 2, height / 2), at(width, height / 2), 9, at(3 * width / 4, height / 2), math.pi)]
            there = Arrangement(corners + sides + wave)
            self.assertEqual([round(region.area, 5) for region in there.regions], [round((width * height - (4 - math.pi) * radius ** 2) / 2, 5)] * 2)
            self.assertEqual([len(loop) for loop in there.region_groups([0, 1])[0]], [8])
            self.assertGreater(min(edge.length for edge in there.edges), 0.1)

    def test_outlines_that_nearly_touch(self) -> None:
        gap = 10.00005
        there = Arrangement(path((10, 0), (10, 10), (0, 10), (0, 0), (10, 0)) + path((gap, 10), (gap, 0), (gap + 10, 0), (gap + 10, 10), (gap, 10)))
        self.assertEqual(([round(region.area, 6) for region in there.regions], [len(region.holes) for region in there.regions], len(there.region_groups([0, 1]))), ([100, 100], [0, 0], 2))
        there = Arrangement(square(0, 0, 10) + square(3, 3, 4) + square(3.00005, 3.00005, 3.9999))
        self.assertEqual([(round(region.area, 4), len(region.holes)) for region in there.regions], [(84, 1), (15.9992, 0), (0.0008, 1)])

    def test_a_line_that_connects_two_outlines(self) -> None:
        there = Arrangement(square(0, 0, 10) + square(3, 3, 4) + path((0, 5), (3, 5)))
        for combine in (True, False):
            group, = there.region_groups([0], combine)
            self.assertEqual((sorted(len(loop) for loop in group), round(sum(edge.length for loop in group for edge in loop), 6)), ([4, 4], 56), "the line has the region on both sides")

    def test_loops_that_only_touch_in_a_corner(self) -> None:
        grid = [edge for at in range(5) for edge in path((at, 0), (at, 4)) + path((0, at), (4, at))]
        there = Arrangement(grid)
        out = [number for number, region in enumerate(there.regions) if region.outer[0].a not in ((1, 1), (2, 2)) and tuple(round(value) for value in min(edge.a for edge in region.outer)) not in ((1, 1), (2, 2))]
        self.assertEqual(len(out), 14)
        group, = there.region_groups(out)
        self.assertEqual(([len(loop) for loop in group], offsets.is_pinched(group)), ([4, 4, 4], True), "an outline and two holes, and none crosses itself")
        diamond = path((5, 0), (7, 2), (5, 4), (3, 2), (5, 0))
        there = Arrangement(square(0, 0, 10) + diamond)
        group, = there.region_groups([0])
        self.assertEqual(([len(loop) for loop in group], offsets.is_pinched(group), round(sum(edge.area() for loop in group for edge in loop), 6)), ([4, 4], True, 92))

    def test_a_line_that_begins_far_away(self) -> None:
        for line in (((-10000, 0), (50, 0)), ((50, 0), (-10000, 0))):
            for small, area in ((ring(0, 0, 0.01), math.pi * 0.00005), (oval(0, 0, 0.02, 0.01, 0.3), math.pi * 0.0001)):
                self.assertEqual([round(region.area, 9) for region in Arrangement([small, Segment(*line)]).regions], [round(area, 9)] * 2)

    def test_a_line_that_touches_an_arc_but_for_the_last_digits(self) -> None:
        for off in (1e-12, 0.0, -1e-12):
            self.assertEqual(len(regions.intersections(Segment((-5, 10 + off), (5, 10 + off)), ring(0, 0, 10), 1e-7)), 1)

    def test_a_line_that_touches_a_circle_where_it_begins(self) -> None:
        """The line cuts off less than the tolerance, once before and once after the point where the circle begins."""
        for line in (Segment((10 - 0.5e-7, -5), (10 - 0.5e-7, 5)), Segment((10 - 0.5e-7, 5), (10 - 0.5e-7, -5))):
            for curves in ((ring(0, 0, 10), line), (line, ring(0, 0, 10))):
                there = regions.intersections(*(curves + (1e-7,)))
                self.assertEqual([(round(x, 6), round(y, 6)) for x, y in there], [(10, 0)])
                self.assertEqual(len(Arrangement(list(curves)).regions), 1)

    def test_a_flat_ellipse(self) -> None:
        flat = Segment((100, 0), (0, 1), 0, (0, 0), math.pi / 2, ((100, 0), (0, 1)))
        point, along = flat._at_angle(0.4), flat.tangent(0.4 / (math.pi / 2))
        out = 0.5e-7 / math.hypot(*along)
        self.assertIsNotNone(flat.parameter((point[0] + along[1] * out, point[1] - along[0] * out), 1e-7), "a little beside it")
        tick = flat.point(1 - 0.9e-7 / flat.length)
        found = Arrangement([flat] + path((0, 1), (0, 0), (100, 0)) + [Segment(tick, (tick[0], 3))]).regions
        self.assertEqual([round(region.area, 5) for region in found], [round(25 * math.pi, 5)], "its end stays where the next curve begins")

    def test_pieces_of_one_curve_are_one_again(self) -> None:
        there = Arrangement([ring(0, 0, 5), Segment((0.001, -9), (0.001, 9), 1)])
        group, = there.region_groups([0, 1])
        self.assertEqual([round(edge.sweep, 6) for edge in group[0]], [round(math.pi, 6)] * 2, "a circle in two halves, and no tiny piece between the line and where the circle was cut")
        there = Arrangement(square(0, 0, 10) + [Segment((5, 0), (5, 10), 1)])
        self.assertEqual([len(loop) for loop in there.region_groups([0, 1])[0]], [4])

    def test_curves_that_lie_on_each_other(self) -> None:
        first, second = square(0, 0, 10), square(0, 0, 10)
        for number, edge in enumerate(first + second):
            edge.source = number
        group, = Arrangement(first + second).region_groups([0])
        self.assertEqual(sorted((edge.source, sorted(edge.also)) for edge in group[0]), [(0, [4]), (1, [5]), (2, [6]), (3, [7])])
        self.assertEqual({tuple(edge.reverse().also) for edge in group[0]}, {(4,), (5,), (6,), (7,)})
        for start, end in ((3, 6), (6, 3)):
            group, = Arrangement(square(0, 0, 10) + [Segment((start, 0), (end, 0), 1)]).region_groups([0])
            self.assertEqual(sorted((edge.source, sorted(edge.also)) for edge in group[0]), [(0, [])] * 3 + [(0, [1])], "a short one on a long one")

    def test_ends_that_differ_in_the_last_digits(self) -> None:
        for shift in (0.6e-7, 1.4e-7, 1.9e-7):
            corner = 2e-7 * 5e6 + shift             # on either side of where the search for a place begins anew
            loose = path((0, 0), (corner, 0)) + path((corner + 0.8e-7, 0), (corner, 1), (0, 1), (0, 0))
            self.assertEqual(len(Arrangement(loose).regions), 1, shift)

    def test_the_outline_of_several_regions(self) -> None:
        there = Arrangement(square(0, 0, 10) + square(5, 5, 10))
        whole = there.region_groups([0, 1, 2])
        self.assertEqual((len(whole), round(sum(edge.area() for edge in whole[0][0]), 6)), (1, 175))
        self.assertEqual(len(there.region_groups([0, 1, 2], False)), 3)
        self.assertEqual(len(there.region_groups([0, 1])), 2, "two that only touch at corners stay two")

    def test_an_island_in_a_hole_has_its_own(self) -> None:
        there = Arrangement(square(0, 0, 10) + square(1, 1, 8) + square(2, 2, 6) + square(3, 3, 4))
        groups = there.region_groups([number for number, region in enumerate(there.regions) if round(region.area) in (36, 20)])
        self.assertEqual(sorted([round(sum(edge.area() for edge in loop)) for loop in group] for group in groups), [[36, -16], [100, -64]])

    def test_a_ring_keeps_its_hole(self) -> None:
        there = Arrangement(square(0, 0, 10) + square(2, 2, 2))
        self.assertEqual([len(loops) for loops in there.region_groups([0])], [2])
        self.assertEqual([len(loops) for loops in there.region_groups([0, 1])], [1])


class OffsetTests(unittest.TestCase):
    def refused(self, group, original, offset) -> str:
        with self.assertRaises(NoRegions) as caught:
            offsets.validate_group(group, original, offset)
        return str(caught.exception)

    def test_what_comes_out_has_to_be_the_same_shape(self) -> None:
        outline, hole = square(0, 0, 10), [edge.reverse() for edge in square(4, 4, 2)][::-1]
        offsets.validate_group([square(-0.5, -0.5, 11), [edge.reverse() for edge in square(4.5, 4.5, 1)][::-1]], [outline, hole], 0.5)
        for group, original, offset in (([[]], [outline], 1), ([square(1, 1, 8)[:3]], [outline], -1), ([square(0, 0, 10)], [outline], 1), ([[edge.reverse() for edge in square(-1, -1, 12)][::-1]], [outline], 1),
                                        ([square(3, 3, 4), [edge.reverse() for edge in square(1, 1, 8)][::-1]], [outline, hole], -3), ([square(-3, -3, 16)], [square(-3, -3, 16)], 0.1)):
            self.assertRegex(self.refused(group, original, offset), "too large for this shape")

    def test_a_hole_that_reaches_the_outline(self) -> None:
        def hole(*of):
            return [edge.reverse() for edge in square(*of)][::-1]
        self.assertRegex(self.refused([square(1, 1, 8), hole(0.5, 3, 4)], [square(0, 0, 10), hole(1.5, 4, 2)], -1), "too large for this shape")
        self.assertRegex(self.refused([square(1, 1, 8), hole(5.5, 3, 4)], [square(0, 0, 10), hole(6.5, 4, 2)], -1), "too large for this shape")

    def test_what_an_offset_of_an_edge_is(self) -> None:
        side, corner = Segment((0, 0), (10, 0)), Segment((-1, 0), (0, -1), 0, (0, 0), math.pi / 2)
        for edge, answer in ((Segment((1, -1), (9, -1)), True), (Segment((9, -1), (1, -1)), False), (Segment((1, -1.5), (9, -0.5)), False), (Segment((1, 1), (9, 1)), False), (corner, False)):
            self.assertEqual(offsets.is_offset_of(side, edge, 1), answer)
        long_way = Segment((-1, 0), (0, -1), 0, (0, 0), -3 * math.pi / 2)
        for edge, offset, answer in ((corner, 1, True), (corner, -1, False), (corner.reverse(), -1, True), (long_way, 1, False), (long_way, -1, False), (corner, 2, False), (side, 1, False)):
            self.assertEqual(offsets.is_corner_at((0, 0), edge, offset), answer)
        self.assertFalse(offsets.is_corner_at((1, 0), corner, 1))

    def rounded(self):
        """A square of 10 with an offset of 1 that keeps its distance: four sides and four round corners."""
        sides = path((0, -1), (10, -1)) + path((11, 0), (11, 10)) + path((10, 11), (0, 11)) + path((-1, 10), (-1, 0))
        corners = [Segment(sides[at].b, sides[(at + 1) % 4].a, 0, center, math.pi / 2) for at, center in enumerate(((10, 0), (10, 10), (0, 10), (0, 0)))]
        return [edge for pair in zip(sides, corners) for edge in pair]

    def test_round_corners(self) -> None:
        original = square(0, 0, 10)
        for number, edge in enumerate(original):
            edge.source, edge.also = number, frozenset([number + 10])
        for turn in range(8):
            loop = self.rounded()
            loop = loop[turn:] + loop[:turn]
            offsets.validate_group([loop], [original], 1.0)
            sides = {tuple(round(value) for value in edge.point(.5)): (edge.source, set(edge.also)) for edge in loop if edge.center is None}
            self.assertEqual(sides, {(5, -1): (0, {10}), (11, 5): (1, {11}), (5, 11): (2, {12}), (-1, 5): (3, {13})}, "wherever Revit begins")
            self.assertEqual([loop[at - 1].source for at, edge in enumerate(loop) if edge.center is not None], [edge.source for edge in loop if edge.center is not None])
        for loop in ([edge for edge in self.rounded() if edge.center is None], [Segment((1, 0), (1, 0), 0, (0, 0), TAU)], self.rounded()[:2] + self.rounded()[4:], [self.rounded()[at] for at in (0, 3, 2, 1, 4, 5, 6, 7)], [edge.reverse() for edge in self.rounded()][::-1]):
            self.assertRegex(self.refused([loop], [original], 1.0), "too large for this shape")

    def test_which_half_of_a_circle_is_which(self) -> None:
        halves = [ring(0, 0, 3).portion(0, .5), ring(0, 0, 3).portion(.5, 1)]
        halves[1].source = 1
        for turn in (0, 1):
            loop = [ring(0, 0, 4).portion(0, .5), ring(0, 0, 4).portion(.5, 1)]
            loop = loop[turn:] + loop[:turn]
            offsets.validate_group([loop], [halves], 1.0)
            self.assertEqual([edge.source for edge in loop], [turn, 1 - turn])

    def test_a_part_that_is_gone(self) -> None:
        dumbbell = path((0, 0), (10, 0), (10, 4), (11, 4), (11, 0), (21, 0), (21, 10), (11, 10), (11, 5), (10, 5), (10, 10), (0, 10), (0, 0))
        for turn in range(4):
            self.assertRegex(self.refused([square(1, 1, 8)[turn:] + square(1, 1, 8)[:turn]], [dumbbell], -1), "too large for this shape")

    def test_an_arc_that_goes_the_long_way(self) -> None:
        original = [Segment((3, 0), (0, 3), 0, (0, 0), math.pi / 2)] + path((0, 3), (0, 0), (3, 0))
        loop = path((-1, 4), (-1, -1), (4, -1))
        self.assertRegex(self.refused([[Segment((4, -1), (-1, 4), 0, (0, 0), math.pi / 2)] + loop], [original], 1), "too large for this shape")

    def test_many_regions_are_compared_quickly(self) -> None:
        tiles = [[square(x + 0.1, y + 0.1, 0.8)] for x in range(20) for y in range(20)]
        looked = []
        with mock.patch.dict(offsets.__dict__, intersections=lambda *of: looked.append(of) or []):
            offsets.validate_disjoint(tiles)
        self.assertEqual(looked, [], "their boxes are enough")
        with self.assertRaisesRegex(NoRegions, "would overlap"):
            offsets.validate_disjoint(tiles + [[square(7.5, 7.5, 0.5)]])

    def test_regions_stay_apart(self) -> None:
        offsets.validate_disjoint([[square(0, 0, 2)], [square(3, 0, 2)]])
        offsets.validate_disjoint([[square(0, 0, 10), [edge.reverse() for edge in square(2, 2, 6)][::-1]], [square(3, 3, 4)]])
        with self.assertRaisesRegex(NoRegions, "would overlap"):            # the box of a circle is a little larger, so nobody knows by the boxes which one is inside
            offsets.validate_disjoint([[square(-10.02, -10.02, 20.04), [ring(0, 0, 9.97).reverse()]], [[ring(0, 0, 10.005)]]])
        for others in ([square(1, 1, 2)], [square(0.5, 0.5, 1)], [square(-1, -1, 5)]):
            with self.assertRaisesRegex(NoRegions, "would overlap"):
                offsets.validate_disjoint([[square(0, 0, 2)], others])


class BooleanCase(unittest.TestCase):
    made = {}

    def setUp(self) -> None:
        self.doc, self.alerts, self.does = revit_regions.project(**self.made), [], lambda window: None
        revit_regions.Message.ids = ()
        context = curve_boolean.loaded(profile("bimxbert"), self.doc, self.alerts, lambda window: self.does(window))
        self.script = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.selection = self.doc.uidoc.Selection

    def window(self, *elements):
        return self.script.CurveBooleanWindow(self.doc.uidoc, list(elements) or self.doc.all_lines)

    def preview(self, window, selected, **more) -> dict:
        found = window.preview(dict(window.init_data()["settings"], selected=selected, **more))
        json.dumps(found)
        return found

    def make(self, window, selected, **more) -> dict:
        found = self.preview(window, selected, **more)
        self.assertEqual(found["problem"], "")
        return window.execute(found["revision"])

    def regions(self) -> list:
        return [each for each in self.doc.all() if isinstance(each, revit_regions.FilledRegion)]

    def size(self, loops) -> list:
        return [round(sum(curve.Length for curve in loop), 4) for loop in loops]


class WindowTests(BooleanCase):
    def test_what_the_page_starts_with(self) -> None:
        data = self.window().init_data()
        json.dumps(data)
        self.assertEqual([(each["id"], len(each["loops"]), each["area"]) for each in data["regions"]], [(0, 2, "89.72 SF"), (1, 1, "6.28 SF"), (2, 1, "6.28 SF"), (3, 1, "4.00 SF")])
        self.assertEqual((len(data["curves"]), data["curves"][4][0]["type"], data["curves"][0][0]["type"]), (9, "conic", "line"))
        self.assertEqual((data["outputs"], data["note"], data["kind"]), (["lines", "fills", "masks"], "", "detail"))
        self.assertEqual([(each["name"], each["color"], each["solid"]) for each in data["fills"]], [("Carpet", "#c83c3c", True), ("Wood 2", "#785028", False), ("Wood 10", "", False)])
        self.assertEqual([each["name"] for each in data["styles"]], ["Medium Lines", "Thin Lines"])
        self.assertEqual((data["settings"]["output"], data["settings"]["selected"], data["settings"]["fill"], data["settings"]["combine"], data["settings"]["delete"]), ("lines", [], data["fills"][0]["id"], True, False))
        first = data["example"]
        self.doc.unit = "millimeters"
        examples = first, self.window().init_data()["example"]
        self.assertEqual(examples, ("0'-1\"", "25 mm"))

    def test_what_would_be_made(self) -> None:
        window = self.window()
        self.assertEqual({key: self.preview(window, [])[key] for key in ("can_run", "problem", "what", "area")}, {"can_run": False, "problem": "Click the areas you want to use.", "what": "", "area": ""})
        found = self.preview(window, [0, 1, 2, 3, 77])
        self.assertEqual((found["can_run"], found["what"], found["area"], len(found["shapes"]), len(found["shapes"][0]["loops"])), (True, "6 lines", "106.28 SF", 1, 1))
        found = self.preview(window, [0, 3], output="fills", combine=False)
        self.assertEqual((found["what"], [len(shape["loops"]) for shape in found["shapes"]], found["shapes"][0]["fill"]), ("2 filled regions", [2, 1], window.init_data()["fills"][0]["id"]))
        self.assertEqual(self.preview(window, [3], output="masks")["what"], "1 masking region")
        with self.assertRaisesRegex(ValueError, "can't use what the page sent"):
            window.preview({"selected": 5})

    def test_regions_with_types_of_their_own(self) -> None:
        window = self.window()
        carpet, wood = [each["id"] for each in window.init_data()["fills"]][:2]
        found = self.preview(window, [0, 1, 2], output="fills", fill=carpet, given={"1": wood, "2": 12345})
        self.assertEqual([shape["fill"] for shape in found["shapes"]], [carpet, carpet, wood], "those of one type are only one region when they touch")
        found = self.preview(window, [0, 1], output="fills", fill=None, given={"0": wood})
        self.assertEqual(found["problem"], "Choose a fill type for every area.")

    def test_lines_have_the_style_of_the_curve_they_are_a_piece_of(self) -> None:
        window, before = self.window(), len(self.doc.elements)
        self.assertEqual(self.make(window, [0, 1, 2, 3]), {"made": "6 lines"})
        styles = [element.LineStyle._name for element in window.new]
        self.assertEqual((len(self.doc.elements) - before, styles.count("Medium Lines"), styles.count("Thin Lines")), (6, 1, 5))
        self.assertTrue(all(element.OwnerViewId == self.doc.view.Id for element in window.new))
        self.assertAlmostEqual(sum(element.GeometryCurve.Length for element in window.new), 36 + 2 * math.pi, 6)
        with self.assertRaisesRegex(ValueError, "made already"):
            window.preview({})

    def test_filled_regions(self) -> None:
        window = self.window()
        data = window.init_data()
        self.make(window, [0], output="fills", style=data["styles"][0]["id"])
        region = self.regions()[0]
        self.assertEqual((region.kind.Value, region.where, region.style.Value, len(region.loops)), (data["fills"][0]["id"], self.doc.view.Id, data["styles"][0]["id"], 2))
        self.assertEqual(self.size(region.loops), [round(36 + 2 * math.pi, 4), 8])

    def test_masking_regions(self) -> None:
        window = self.window()
        self.make(window, [1, 2], output="masks", combine=False)
        self.assertEqual([(region.kind, region.style) for region in self.regions()], [(None, None)] * 2)

    def test_the_selected_curves_go_only_when_asked_to(self) -> None:
        self.make(self.window(), [3], output="fills")
        self.assertTrue(all(line.IsValidObject for line in self.doc.all_lines))
        self.make(self.window(), [3], output="fills", delete=True)
        self.assertFalse(any(line.IsValidObject for line in self.doc.all_lines))
        self.assertEqual(self.doc.events[-1], "one step: Curve Boolean")

    def test_only_a_plain_yes_deletes(self) -> None:
        for sent in ("false", "true", 1, None):
            self.make(self.window(), [3], output="fills", delete=sent)
        self.assertTrue(all(line.IsValidObject for line in self.doc.all_lines))

    def test_nothing_is_never_made(self) -> None:
        window = self.window()
        window.arrangement.region_groups = lambda numbers, combine: []
        self.assertRegex(self.preview(window, [0], delete=True)["problem"], "can't be followed all the way around")

    def test_what_has_changed_when_revit_saved_it_is_taken_back(self) -> None:
        before = set(self.doc.elements)

        def lose_lines(name):
            for key in [key for key in self.doc.elements if key not in before]:
                self.doc.elements.pop(key).IsValidObject = False

        def turn_around(name):
            for region in self.regions():
                region.loops = region.loops[:1]

        def grow(name):
            for region in self.regions():
                region.loops = region.loops + [box(1, 1, 2, 2)]

        def retype(name):
            for region in self.regions():
                region.kind = self.doc.fills[0].Id
        for change, output, why in ((lose_lines, "lines", "One of the new lines was changed or deleted"), (lose_lines, "fills", "One of the new regions was changed or deleted"), (turn_around, "fills", "One of the new regions was changed or deleted"), (grow, "fills", "One of the new regions was changed or deleted"),
                                    (retype, "fills", "One of the new regions was changed or deleted")):
            window, self.doc.at_commit = self.window(), change
            self.assertRegex(self.make(window, [0], output=output, delete=True)["why"], why)
            self.assertEqual((set(self.doc.elements), all(line.IsValidObject for line in self.doc.all_lines), self.doc.events[-1]), (before, True, "taken back: Curve Boolean"))
        self.doc.at_commit = None
        self.assertEqual(self.make(window, [0], delete=True)["made"], "10 lines", "and it can be tried again")

    def test_a_region_that_was_moved(self) -> None:
        def move(name):
            for region in self.regions():
                region.loops = [box(500, 0, 510, 10), box(502, 2, 504, 4)]
        self.doc.at_commit = move
        self.assertRegex(self.make(self.window(*(self.doc.square + self.doc.inner)), [0], output="fills")["why"], "One of the new regions was changed or deleted")

    def test_an_offset_is_closed_to_the_last_digit(self) -> None:
        window = self.window(*draw(self.doc, *[Line(XYZ(a, b), XYZ(c, d)) for a, b, c, d in ((0, 0, 7.1, 1.3), (7.1, 1.3, 5.7, 8.9), (5.7, 8.9, 0, 0))]))
        loop = window.selected.offset(window.arrangement.region_groups([0])[0][0], 0.1)
        self.assertEqual([edge.a for edge in loop], [loop[at - 1].b for at in range(3)])
        real = self.script.curves.read
        with mock.patch.object(self.script.curves, "read", lambda curve, frame, source=0: (lambda edge: edge.between((edge.a[0] + 1e-12, edge.a[1]), edge.b))(real(curve, frame, source))):
            loop = window.selected.offset(window.arrangement.region_groups([0])[0][0], 0.1)
        self.assertEqual([edge.a for edge in loop], [loop[at - 1].b for at in range(3)])

    def test_revit_may_give_a_region_another_beginning(self) -> None:
        """And it moves the curves of model lines onto the plane of the view."""
        def cut(name):
            for region in self.regions():
                loop = [Line(XYZ(a.X, a.Y, 7), XYZ(b.X, b.Y, 7)) for a, b in [(curve.GetEndPoint(1), curve.GetEndPoint(0)) for curve in region.loops[0]]]
                first = loop[0]
                region.loops = [[Line(first.Evaluate(0.3, True), first.GetEndPoint(1))] + loop[1:] + [Line(first.GetEndPoint(0), first.Evaluate(0.3, True))]]
        self.doc.at_commit = cut
        self.assertEqual(self.make(self.window(*self.doc.square), [0], output="fills")["made"], "1 filled region")

    def test_curves_that_have_more_to_lose(self) -> None:
        window = self.window()
        self.doc.square[0].tangent_locks = (False, True)
        self.assertRegex(self.make(window, [3], delete=True)["why"], "locked to stay tangent to its neighbor")
        self.doc.square[0].tangent_locks, self.doc.square[1].DesignOption = (False, False), types.SimpleNamespace(Id=self.doc.view.Id, Name="Option 2")
        self.assertRegex(self.make(window, [3], delete=True)["why"], "in the design option Option 2")

    def test_curves_on_each_other(self) -> None:
        there = draw(self.doc, *box(0, 0, 3, 3), *box(0, 0, 3, 3))
        window = self.window(*there)
        self.assertEqual((self.make(window, [0], delete=True)["made"], window.notes), ("4 lines", []), "they look the same")
        there = draw(self.doc, *box(0, 0, 3, 3), *box(0, 0, 3, 3))
        there[-1].LineStyle = self.doc.styles[-1]
        window = self.window(*there)
        self.assertRegex(self.make(window, [0], delete=True)["why"], "lie on each other, and the new lines can only have the settings of one")
        self.make(window, [0], delete=False)
        self.assertEqual(window.notes, ["Some of the selected curves lie on each other, and the new lines can only have the settings of one of them."])
        window = self.window(*there)
        self.assertEqual((self.make(window, [0], output="fills", delete=True)["made"], window.notes), ("1 filled region", []))

    def test_curves_that_cant_be_deleted(self) -> None:
        window = self.window()
        for change, why in ((lambda: setattr(self.doc.square[0], "Pinned", True), "pinned"), (lambda: setattr(self.doc.square[0], "GroupId", self.doc.view.Id), "in a group"),
                            (lambda: self.doc.square[0].attached.append(revit_curves.Dimension(self.doc)), "hangs on them: 1 dimension")):
            change()
            answer = self.make(window, [0], delete=True)
            self.assertEqual(answer["made"], "")
            self.assertRegex(answer["why"], "^The selected curves can't be deleted. .*" + why)
            self.doc.square[0].Pinned, self.doc.square[0].GroupId, self.doc.square[0].attached = False, revit_curves.NONE, []
        self.doc.IsWorkshared, self.doc.borrowed = True, [self.doc.square[1].Id]
        self.assertRegex(self.make(window, [0], delete=True)["why"], "One of them is being edited by someone else.")
        self.doc.IsWorkshared, real = False, self.doc.Delete
        self.doc.Delete = lambda which: real(which)[1:]
        self.assertRegex(self.make(window, [0], delete=True)["why"], "did not delete all of the selected curves")
        self.doc.Delete = real
        self.assertEqual(self.make(window, [0], delete=False)["made"], "10 lines", "none of that matters when they stay")

    def test_dimensions_that_revit_makes_by_itself_may_go(self) -> None:
        self.doc.square[0].attached.append(revit_curves.Thing(self.doc, "Automatic", "OST_WeakDims"))
        self.assertEqual(self.make(self.window(), [3], output="fills", delete=True)["made"], "1 filled region")

    def test_what_goes_too_without_a_word_calls_it_off(self) -> None:
        self.doc.goes_too = [self.doc.round[0]]
        before = len(self.doc.elements)
        answer = self.make(self.window(*self.doc.square), [0], delete=True)
        self.assertRegex(answer["why"], "would delete other elements along")
        self.assertEqual((len(self.doc.elements), self.doc.events[-1]), (before, "taken back: Curve Boolean"))

    def test_an_offset(self) -> None:
        window = self.window()
        for text, area in (("6\"", 9), ("-6\"", 1), ("", 4), ("0", 4)):
            self.assertEqual(self.preview(window, [3], output="fills", offset=text)["area"], "{:.2f} SF".format(area))
        found = self.preview(window, [3], offset="6\"")
        self.assertEqual((found["problem"], found["what"], found["around"]), ("", "4 lines", "12'-0\""))
        ring_only = self.window(*(self.doc.square + self.doc.inner))
        self.assertEqual(self.preview(ring_only, [0], output="fills", offset="6\"")["area"], "120.00 SF", "the hole gets smaller while the outline gets larger")

    def test_offsets_that_cant_be(self) -> None:
        window = self.window(*(self.doc.square + self.doc.inner))
        for text, why in (("two", "^Enter the offset as a length, such as 0'-1\" or -0'-1\"."), ("-2'", "too large for this shape"), ("-1' 6\"", "too large for this shape"), ("-11\"", "^$"), ("1'", "^$")):
            self.assertRegex(self.preview(window, [1], output="fills", offset=text)["problem"], why)
        self.assertRegex(self.preview(window, [0, 1], output="fills", offset="3\"", combine=False)["problem"], "would overlap")
        self.assertRegex(self.preview(self.window(*draw(self.doc, ellipse(0, 0, 4, 2))), [0], offset="1'")["problem"], "elliptical edge")
        self.assertRegex(self.preview(self.window(), [0], offset="1'")["problem"], "Revit can't offset this shape")

    def test_lines_with_an_offset_keep_their_style(self) -> None:
        there = draw(self.doc, *box(0, 0, 5, 5), circle(20, 20, 3))
        there[-1].LineStyle = self.doc.styles[-1]
        window = self.window(*there)
        self.make(window, [0], offset="3\"")
        self.assertEqual(({line.LineStyle._name for line in window.new}, {round(line.GeometryCurve.Radius, 6) for line in window.new}), ({"Medium Lines"}, {3.25}))

    def test_an_offset_that_lacks_a_side(self) -> None:
        window = self.window()
        real = window.selected.offset
        window.selected.offset = lambda loop, feet: real(loop, feet)[:-1]
        self.assertRegex(self.preview(window, [3], offset="3\"")["problem"], "too large for this shape")

    def test_regions_that_touch_in_a_corner(self) -> None:
        window = self.window(*draw(self.doc, *box(0, 0, 10, 10), *box(2, 2, 5, 5), *box(5, 5, 8, 8)))
        self.assertRegex(self.make(window, [0], output="fills")["why"], "^Revit can't make a region whose hole only touches")
        self.assertRegex(self.preview(window, [0], output="fills", offset="1\"")["problem"], "^Where two parts of an area only meet in a corner")
        self.assertEqual(self.make(window, [0])["made"], "12 lines")

    def test_a_line_style_that_is_gone(self) -> None:
        window = self.window()
        found = self.preview(window, [3], output="fills", style=window.init_data()["styles"][0]["id"])
        self.doc.styles.pop()
        self.doc.styles.pop()
        self.assertEqual(window.execute(found["revision"])["why"], "Revit didn't make it: lineStyleId is not a valid line style Id for a filled region.")
        self.assertEqual(self.regions(), [])

    def test_arcs_that_run_the_other_way(self) -> None:
        half = circle(0, 0, 4, 0.0, math.pi)
        half.YDirection, half.Normal = half.YDirection * -1.0, half.Normal * -1.0
        window = self.window(*draw(self.doc, half, Line(XYZ(-4, 0), XYZ(4, 0))))
        self.assertEqual(window.init_data()["regions"][0]["area"], "{:.2f} SF".format(8 * math.pi))
        self.make(window, [0])
        self.assertEqual({round(line.GeometryCurve.Evaluate(0.5, True).Y, 4) <= 0 for line in window.new}, {True})

    def test_an_ellipse_as_a_hole(self) -> None:
        window = self.window(*(self.doc.square + draw(self.doc, ellipse(5, 5, 3, 2))))
        self.assertEqual(self.make(window, [0], output="masks")["made"], "1 masking region")
        for curve in self.regions()[0].loops[1]:
            point = curve.Evaluate(0.5, True) - XYZ(5, 5)
            self.assertAlmostEqual((point.X / 3) ** 2 + (point.Y / 2) ** 2, 1, 6)

    def test_an_ellipse_stays_one(self) -> None:
        for turned in (1, -1):
            curve = ellipse(3, 4, 5, 2)
            curve.YDirection = curve.YDirection * turned
            curve.Normal = curve.XDirection.CrossProduct(curve.YDirection)
            window = self.window(*draw(self.doc, curve))
            self.make(window, [0])
            self.assertEqual([type(element.GeometryCurve).__name__ for element in window.new], ["Ellipse"] * 2)
            for element in window.new:
                point = element.GeometryCurve.Evaluate(0.5, True) - XYZ(3, 4)
                self.assertAlmostEqual((point.X / 5) ** 2 + (point.Y / 2) ** 2, 1, 6)

    def test_pieces_that_revit_cant_draw(self) -> None:
        window = self.window(*(self.doc.square + draw(self.doc, Line(XYZ(9.999, -1), XYZ(9.999, 11)))))
        self.assertRegex(self.preview(window, [1])["problem"], "shorter than what Revit can draw")
        self.assertTrue(self.preview(window, [0])["can_run"])

    def test_revit_refuses(self) -> None:
        window, before = self.window(), len(self.doc.elements)
        self.doc.refuses_regions = "The loops intersect."
        self.assertEqual(self.make(window, [0], output="fills"), {"made": "", "why": "Revit can't make one of the regions: The loops intersect. Choose other areas, or make lines instead."})
        self.doc.refuses_regions, self.doc.failures = "", [("Curve Boolean", ("Error", "Can't make it."))]
        self.assertRegex(self.make(window, [0], output="fills")["why"], "Can't make it.")
        self.assertEqual(len(self.doc.elements), before)
        self.doc.failures = []
        self.assertEqual(self.make(window, [0], output="fills")["made"], "1 filled region", "and it can be tried again")

    def test_warnings_that_are_no_news(self) -> None:
        self.doc.failures = [("Curve Boolean", ("Warning", "Highlighted lines overlap.")), ("Curve Boolean", ("Warning", "Line is slightly off axis."))]
        revit_regions.Message.ids = (self.doc.square[0].Id.Value,)
        window = self.window()
        self.make(window, [0])
        self.assertEqual(window.notes, ["Revit: Line is slightly off axis."])
        revit_regions.Message.ids = (self.doc.square[0].Id.Value, self.doc.view.Id.Value)
        window = self.window()
        self.make(window, [0])
        self.assertEqual(len(window.notes), 2, "one on somebody else's line is")

    def test_only_the_last_preview_can_be_made(self) -> None:
        window = self.window()
        first = self.preview(window, [0])["revision"]
        for selected in ([], [1]):
            self.preview(window, selected)
            for revision in (first, None) + ((window.revision,) if not selected else ()):
                with self.assertRaisesRegex(ValueError, "The preview has changed"):
                    window.execute(revision)
        self.selection.picks = [self.doc.square]
        window.pick_again()
        with self.assertRaisesRegex(ValueError, "The preview has changed"):
            window.execute(window.revision)
        self.preview(window, [0])
        with self.assertRaisesRegex(ValueError, "can't use what the page sent"):
            window.preview({"selected": 5})
        for revision in range(20):
            with self.assertRaisesRegex(ValueError, "The preview has changed"):
                window.execute(revision)

    def again(self, window, revision) -> str:
        answer = window.execute(revision)
        self.assertEqual((answer["made"], answer["again"]), ("", True))
        with self.assertRaisesRegex(ValueError, "The preview has changed"):
            window.execute(revision)            # pressed twice
        return answer["why"]

    def test_curves_that_change_meanwhile(self) -> None:
        window = self.window()
        revision = self.preview(window, [3], delete=True)["revision"]
        self.doc.round[0].GeometryCurve = circle(10, 5, 3)
        self.assertEqual(self.again(window, revision), "The curves have changed in Revit. Look at the areas again.")
        self.assertEqual(window.init_data()["regions"][1]["area"], "14.14 SF")
        self.assertEqual(self.make(window, [3])["made"], "4 lines")
        window = self.window(*self.doc.square)
        revision = self.preview(window, [0])["revision"]
        self.doc.elements.pop(self.doc.square[0].Id.Value)
        self.assertRegex(self.again(window, revision), "were deleted in Revit. Pick others")

    def test_curves_that_are_moved_together(self) -> None:
        window = self.window(*self.doc.square)
        revision = self.preview(window, [0])["revision"]
        for line, there in zip(self.doc.square, box(50, 50, 60, 60)):
            line.GeometryCurve = there
        self.assertEqual(self.again(window, revision), "The curves have changed in Revit. Look at the areas again.")
        self.make(window, [0])
        self.assertEqual(min(line.GeometryCurve.GetEndPoint(0).X for line in window.new), 50)

    def test_curves_that_enclose_nothing_anymore(self) -> None:
        window = self.window(*self.doc.square)
        revision = self.preview(window, [0])["revision"]
        self.doc.square[0].GeometryCurve = Line(XYZ(0, -3), XYZ(10, -3))
        self.assertRegex(self.again(window, revision), "don't enclose an area")

    def test_curves_that_became_something_else(self) -> None:
        window = self.window()
        revision = self.preview(window, [0], delete=True)["revision"]
        self.doc.square[0].CurveElementType = "RoomSeparation"
        self.assertRegex(self.again(window, revision), "Pick others")

    def test_the_curves_are_fetched_again_for_each_try(self) -> None:
        window = self.window()
        revision = self.preview(window, [3])["revision"]
        fresh = {line.Id.Value: draw(self.doc, line.GeometryCurve)[0] for line in self.doc.inner}
        for key, line in fresh.items():
            del self.doc.elements[line.Id.Value]
            line.Id = self.doc.elements[key].Id
            self.doc.elements[key].IsValidObject, self.doc.elements[key].GeometryCurve = False, None
            line.LineStyle, self.doc.elements[key] = self.doc.styles[-1], line
        self.assertEqual(window.execute(revision)["made"], "4 lines", "Revit has other objects for them after something was taken back")
        self.assertEqual({line.LineStyle._name for line in window.new}, {"Medium Lines"})

    def test_another_design_option(self) -> None:
        window = self.window()
        revision = self.preview(window, [3])["revision"]
        self.doc.edited_option = self.doc.view.Id
        self.assertRegex(self.again(window, revision), "Another design option is being edited")
        self.assertEqual(self.make(window, [3])["made"], "4 lines", "it is said once")

    def test_revit_is_busy_or_elsewhere(self) -> None:
        window, other = self.window(), revit_regions.project()
        revision = self.preview(window, [3], delete=True)["revision"]
        with mock.patch.object(self.script.revit, "uidoc", types.SimpleNamespace(Document=other)):
            self.assertEqual(window.execute(revision), {"made": "", "why": "Go back to the project Harbor Library in Revit first."})
            self.assertRegex(window.pick_again()["why"], "Go back to the project")
        with mock.patch.object(self.script.revit, "uidoc", None):
            self.assertRegex(window.execute(revision)["why"], "Go back to the project")
        self.doc.IsReadOnly = True
        self.assertEqual(window.execute(revision), {"made": "", "why": "Finish what you are doing in Revit first."})
        self.doc.IsReadOnly, self.doc.IsInEditMode = False, lambda: True
        self.assertEqual(window.execute(revision), {"made": "", "why": "Finish what you are doing in Revit first."}, "a sketch, for example")
        self.doc.IsInEditMode = lambda: False
        self.assertEqual(window.execute(revision)["made"], "4 lines", "and then the page is still right")

    def test_another_view_is_open(self) -> None:
        window = self.window()
        revision = self.preview(window, [3])["revision"]
        self.doc.ActiveView = View(self.doc, "Level 2")
        self.assertEqual(window.execute(revision), {"made": "", "why": "Go back to the view Level 1 in Revit first."})
        window.view = types.SimpleNamespace(IsValidObject=False)
        self.assertEqual(window.execute(revision), {"made": "", "why": "The view was deleted in Revit. Pick others."})

    def test_picking_in_another_view(self) -> None:
        window, self.doc.ActiveView = self.window(), View(self.doc, "Level 2")
        there = draw(self.doc, *box(0, 0, 3, 3))
        self.selection.picks = [self.doc.square, there]
        self.assertRegex(window.pick_again()["why"], "in another view")
        self.assertEqual((window.view._name, window.pick_again(), window.view._name), ("Level 1", {"picked": True}, "Level 2"))
        self.make(window, [0], output="fills")
        self.assertEqual(self.regions()[0].where, self.doc.ActiveView.Id)
        window, self.doc.ActiveView = self.window(*there), View(self.doc, "3D", "ThreeD")
        self.assertRegex(window.pick_again()["why"], "^Open a plan, a section")

    def test_other_curves_can_be_picked(self) -> None:
        window = self.window()
        self.selection.picks = [self.doc.square + [self.doc.view], Canceled(), self.doc.square[:3], self.script.InvalidOperationException("no")]
        self.assertEqual((window.pick_again(), len(window.init_data()["regions"]), self.selection.refused), ({"picked": True}, 1, [self.doc.view]))
        self.assertEqual(window.pick_again(), {"picked": False})
        self.assertRegex(window.pick_again()["why"], "don't enclose an area")
        self.assertEqual((len(window.init_data()["regions"]), window.hidden), (1, 3), "those from before still count")
        with self.assertRaisesRegex(ValueError, "Nothing can be picked in this view"):
            window.pick_again()

    def test_choices_are_remembered(self) -> None:
        window = self.window()
        data = window.init_data()
        self.make(window, [0], output="fills", fill=data["fills"][1]["id"], style=data["styles"][1]["id"], combine=False, delete=True, offset="0")
        settings = self.window(*draw(self.doc, *box(0, 0, 3, 3))).init_data()["settings"]
        self.assertEqual((settings["output"], settings["fill"], settings["style"], settings["combine"], settings["delete"]), ("fills", data["fills"][1]["id"], data["styles"][1]["id"], False, False))

    def test_a_project_that_was_closed(self) -> None:
        window = self.window()
        self.doc.IsValidObject = False
        for call in (window.init_data, window.preview, window.pick_again, window.execute):
            with self.assertRaisesRegex(ValueError, "Close this window, too"):
                call()

    def test_errors_of_the_page_are_logged(self) -> None:
        self.window().client_error("oh", "line 5")
        self.assertEqual(self.script.logged[-2:], ["Curve Boolean client error: oh", "Curve Boolean client stack: line 5"])


class SelectionTests(BooleanCase):
    def refused(self, *elements) -> str:
        with self.assertRaises(self.script.regions.NoRegions) as caught:
            self.window(*elements)
        return str(caught.exception)

    def test_curves_that_cant_be_used(self) -> None:
        spline = revit_curves.NurbSpline(XYZ(0, 0), XYZ(8, 14), XYZ(16, -14), XYZ(28, 6))
        raised = draw(self.doc, *box(0, 0, 5, 5, 1.0), kind=revit_curves.ModelCurve)
        tilted = circle(0, 0, 3)
        tilted.Normal = XYZ(0, 1, 1).Normalize()
        for elements, why in ((draw(self.doc, spline), "^Splines can't be used. Spline to Arcs"), (raised + self.doc.square, "one kind of curves at a time"),
                              (raised + draw(self.doc, circle(0, 0, 3), kind=revit_curves.ModelCurve), "on one plane"), (draw(self.doc, tilted), "isn't on the plane")):
            self.assertRegex(self.refused(*elements), why)
        self.doc.square[0].OwnerViewId = revit_curves.NONE
        self.assertRegex(self.refused(*self.doc.square), "in another view")

    def test_a_whole_circle_that_has_ends(self) -> None:
        with mock.patch.object(revit_curves.Arc, "IsBound", True):          # one from an import can be
            self.assertEqual(self.window(*draw(self.doc, circle(0, 0, 3))).init_data()["regions"][0]["area"], "28.27 SF")

    def test_which_lines_can_be_picked(self) -> None:
        line = self.doc.square[0]
        self.assertTrue(self.script.curves.is_curve(line))
        for change in (lambda: setattr(line, "CurveElementType", "RoomSeparation"), lambda: (setattr(line, "CurveElementType", "DetailCurve"), setattr(line, "Category", self.doc.category("OST_SketchLines")))):
            change()
            self.assertFalse(self.script.curves.is_curve(line))
        self.assertFalse(self.script.curves.is_curve(self.doc.view))

    def test_a_section_has_its_own_axes(self) -> None:
        self.doc.ActiveView = section = View(self.doc, "Section 1", "Section", XYZ(0, 1, 0), XYZ(0, 0, 1))
        corners = [XYZ(7, 0, 0), XYZ(7, 4, 0), XYZ(7, 4, 3), XYZ(7, 0, 3)]
        window = self.window(*draw(self.doc, *[Line(a, b) for a, b in zip(corners, corners[1:] + corners[:1])]))
        self.make(window, [0], output="fills")
        region = self.regions()[0]
        self.assertEqual((region.where, {(round(curve.GetEndPoint(0).X, 6), round(curve.GetEndPoint(0).Y, 6), round(curve.GetEndPoint(0).Z, 6)) for curve in region.loops[0]}),
                         (section.Id, {(7, 0, 0), (7, 4, 0), (7, 4, 3), (7, 0, 3)}))


class CommandTests(BooleanCase):
    def create(self, window) -> None:
        window.execute(self.preview(window, [3])["revision"])

    def test_what_is_selected_is_taken_and_the_result_is_selected(self) -> None:
        self.does, self.selection.selected = self.create, [each.Id for each in self.doc.all_lines + [self.doc.view]]
        self.script.main()
        self.assertEqual((len(self.selection.selected), self.alerts), (4, []))
        self.assertEqual({key.Value for key in self.selection.selected}, {element.Id.Value for element in self.script.windows[0].new})

    def test_or_the_user_picks(self) -> None:
        self.selection.picks = [self.doc.all_lines, Canceled(), [], self.script.InvalidOperationException("no"), self.doc.square[:2]]
        for _ in range(5):
            self.script.main()
        self.assertEqual((len(self.script.windows), len(self.alerts)), (1, 2))
        self.assertRegex(self.alerts[0], "^Nothing can be picked in this view")
        self.assertRegex(self.alerts[1], "don't enclose an area")

    def test_what_there_is_to_say(self) -> None:
        self.does, self.selection.selected, self.doc.failures = self.create, [each.Id for each in self.doc.all_lines], [("Curve Boolean", ("Warning", "Line is slightly off axis."))]
        self.script.main()
        self.assertEqual(self.alerts, ["This is made. There is something to know about it:\n\nRevit: Line is slightly off axis."])

    def test_where_it_works(self) -> None:
        self.doc.ActiveView = View(self.doc, "3D", "ThreeD")
        self.script.main()
        self.doc.IsReadOnly = True
        self.script.main()
        self.assertRegex(self.alerts[0], "^Open a plan, a section")
        self.assertRegex(self.alerts[1], "^Open a project or a family that can be changed first")

    def test_the_window_that_cant_open(self) -> None:
        def fail(window):
            raise self.script.WebView2HostError("The Edge runtime is missing.")
        self.does, self.selection.selected = fail, [each.Id for each in self.doc.all_lines]
        self.script.main()
        self.assertEqual(self.alerts, ["The Edge runtime is missing."])


class FamilyTests(BooleanCase):
    made = {"family": True}

    def test_regions_lie_on_a_plane_of_the_family(self) -> None:
        window = self.window()
        self.make(window, [3], output="fills")
        self.assertEqual((self.regions()[0].where.plane.Normal.Z, window.selected.kind), (1, "symbolic"))
        self.doc.OwnerFamily.FamilyPlacementType = "ViewBased"
        window = self.window()
        self.make(window, [3], output="fills")
        self.assertEqual(self.regions()[1].where, self.doc.view.Id, "a detail item has a view and no planes")
        self.doc.OwnerFamily.FamilyPlacementType = "Invalid"
        self.make(self.window(), [3], output="fills")
        self.assertEqual(self.regions()[2].where, self.doc.view.Id, "and so has a title block")

    def test_a_curve_that_a_family_parameter_drives(self) -> None:
        for lines in (self.doc.square, self.doc.inner):
            lines[0].Parameters = [revit_curves.Parameter("Visible", 1)]
        self.doc.FamilyManager.drives.append((self.doc.inner[0].Parameters[0], types.SimpleNamespace(Definition=types.SimpleNamespace(Name="Show inner"))))
        window = self.window()
        for choice in ({"selected": [3], "output": "fills"}, {"selected": [1]}):
            self.assertRegex(self.make(window, delete=True, **choice)["why"], "One of them is driven by a family parameter")
        self.doc.FamilyManager.refuses = True
        self.assertRegex(self.make(window, [3], delete=True)["why"], "^Revit doesn't link the new lines to the family parameter Show inner, so")
        self.assertTrue(self.doc.inner[0].IsValidObject)
        other = self.window()
        self.assertEqual((self.make(other, [3])["made"], len(other.notes)), ("4 lines", 1), "without deleting, it is only said")
        self.doc.FamilyManager.refuses = False
        real = self.doc.FamilyCreate.NewSymbolicCurve

        def draw_with_parameters(curve, plane):
            line = real(curve, plane)
            line.Parameters[0].Definition = self.doc.inner[0].Parameters[0].Definition
            return line
        self.doc.FamilyCreate.NewSymbolicCurve = draw_with_parameters
        self.assertEqual(self.make(window, [3], delete=True), {"made": "4 lines"}, "the new line is, too")

    def test_curves_on_each_other_in_a_family(self) -> None:
        window = self.window(*draw(self.doc, *box(0, 0, 3, 3), *box(0, 0, 3, 3)))
        self.assertRegex(self.make(window, [0], delete=True)["why"], "lie on each other", "one of them may only show at another detail level")

    def test_a_family_without_fill_types(self) -> None:
        for fill in self.doc.fills:
            del self.doc.elements[fill.Id.Value]
        self.assertEqual(self.window().init_data()["note"], "This family has no filled region types yet.")

    def test_a_slanted_plane(self) -> None:
        self.doc.ActiveView = View(self.doc, "Slanted", "Section", XYZ(1, 0, 0), XYZ(0, 0.6, 0.8))
        corners = [XYZ(0, 0, 0), XYZ(4, 0, 0), XYZ(4, 0.6, 0.8), XYZ(0, 0.6, 0.8)]
        data = self.window(*draw(self.doc, *[Line(a, b) for a, b in zip(corners, corners[1:] + corners[:1])])).init_data()
        self.assertEqual((data["outputs"], data["note"]), (["lines"], "In a family, Revit only makes regions that are parallel to its level, its front or its side."))


class OldFamilyTests(BooleanCase):
    made = {"family": True, "year": "2022"}

    def test_what_revit_2022_cant_make(self) -> None:
        window = self.window()
        data = window.init_data()
        self.assertEqual((data["outputs"], data["note"]), (["lines"], "Filled regions in a family like this one need Revit 2023 or later. Masking regions need Revit 2024 or later in this tool."))
        self.assertEqual(self.preview(window, [3], output="fills")["what"], "4 lines")


class OldProjectTests(BooleanCase):
    made = {"year": "2022"}

    def test_a_project_in_revit_2022(self) -> None:
        data = self.window().init_data()
        self.assertEqual((data["outputs"], data["note"]), (["lines", "fills"], "Masking regions need Revit 2024 or later in this tool."))
        self.doc.square[0].attached.append(revit_curves.Thing(self.doc, "Automatic", "OST_WeakDims"))
        self.assertEqual(self.make(self.window(), [3], delete=True)["made"], "4 lines")
        self.assertFalse(self.script.curves.is_curve(revit_curves.Thing(self.doc, "Other", "OST_Lines")))
        line = draw(self.doc, circle(0, 0, 3))[0]
        self.assertTrue(self.script.curves.is_curve(line))
        line.Category = self.doc.category("OST_SketchLines")
        self.assertFalse(self.script.curves.is_curve(line))


class PlainTests(BooleanCase):
    made = {"year": "2023"}

    def test_without_fill_types(self) -> None:
        for fill in self.doc.fills:
            del self.doc.elements[fill.Id.Value]
        data = self.window().init_data()
        self.assertEqual((data["outputs"], data["note"], data["settings"]["fill"]), (["lines"], "This project has no filled region types yet. Masking regions need Revit 2024 or later in this tool.", None))


if __name__ == "__main__":
    unittest.main()
