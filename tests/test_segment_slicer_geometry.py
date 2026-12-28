"""Segment Slicer's geometry, without Revit: chains of touching curves, the closed boundary, and which side of it
a piece lies on. A wrong side deletes the wrong lines, so the sides are also checked against a winding number."""

from __future__ import annotations

import html
import itertools
import json
import math
from pathlib import Path
import random
import tempfile
import types
import unittest

from formwork_engine.adapters.segment_slicer import TOOL
from formwork_engine.adapters.tool_port import render_tool
from tests.support import ironpython
from tests.test_tool_ports import profile

NAME = "bimxbert_slice_geometry"
RENDERED = next(f.content for f in render_tool(profile("bimxbert"), TOOL).files if f.path.endswith(NAME + ".py"))
sg = types.ModuleType(NAME)
exec(compile(RENDERED, NAME + ".py", "exec"), sg.__dict__)

TOL = sg.TOLERANCE
TURN = 2.0 * math.pi
HALF = math.pi

AMBIGUOUS = "Some ends of the cutting curves are too close together to tell which of them connect."
NOTHING = "Select cutting curves that form one closed boundary."
SEPARATE = "The cutting curves form more than one boundary. Only one works, without holes."
TOO_SHORT = "A cutting curve is too short, or both of its ends are at one point."
NOT_CLOSED = "Delete inside and Delete outside need cutting curves that meet end to end in one closed loop. These have a gap, a branch, or curves that cross instead of ending at a corner."
EDGE_ON = "A cutting curve is an arc or ellipse seen edge-on in this plane."
UNSURE = ("A curve is too close to the boundary to tell which side it is on. "
          "Move it, or use Pick again and leave it out.")


def line(a, b):
    return {"type": "line", "a": list(a), "b": list(b)}


def conic(center, rx, ry=None, start=0.0, end=TURN, tilt=0.0):
    c, s = math.cos(tilt), math.sin(tilt)
    ry = rx if ry is None else ry
    return {"type": "conic", "center": list(center), "x": [rx * c, rx * s], "y": [-ry * s, ry * c],
            "start": start, "end": end}


def loop(*points):
    return [line(a, b) for a, b in zip(points, points[1:] + points[:1])]


def backwards(boundary):
    return [sg.reversed_curve(curve) for curve in reversed(boundary)]


def shifted(curve, dx, dy):
    moved = dict(curve)
    for key in ("a", "b", "center"):
        if key in moved:
            moved[key] = [moved[key][0] + dx, moved[key][1] + dy]
    return moved


SQUARE = loop((0, 0), (10, 0), (10, 10), (0, 10))
# A U: two prongs above a 4 ft base.
CONCAVE = loop((0, 0), (10, 0), (10, 10), (6, 10), (6, 4), (4, 4), (4, 10), (0, 10))


class CurveTests(unittest.TestCase):
    def near(self, got, want):
        for g, w in zip(got, want):
            self.assertAlmostEqual(g, w)

    def test_points_ends_and_direction(self):
        self.assertEqual(sg.distance((0, 0), (3, 4)), 5.0)
        self.assertEqual(sg.distance((1, 2, 3), (3, 5, 9)), 7.0)
        straight = dict(line((1, 1), (5, 3)), id="7", depth=[0, 0])
        self.assertEqual(sg.at(straight, 0.25), [2.0, 1.5])
        self.assertEqual(sg.ends(straight), ([1, 1], [5, 3]))
        arc = conic((10, 20), 4, 2, 0.0, HALF / 2)
        self.near(sg.at(arc, HALF / 2), (10, 22))
        self.near(sg.ends(arc)[0], (14, 20))
        for curve in (straight, arc):
            with self.subTest(curve["type"]):
                before = json.loads(json.dumps(curve))
                turned = sg.reversed_curve(curve)
                self.assertEqual(curve, before)
                self.assertEqual(sg.ends(turned), tuple(reversed(sg.ends(curve))))
                self.assertEqual(turned.get("id"), curve.get("id"))
        self.assertEqual(TOL, 0.001)


def rows(*ends, **scopes):
    return [{"id": i, "scope": scopes.get("s%d" % i, "model"), "ends": pair} for i, pair in enumerate(ends)]


class ChainTests(unittest.TestCase):
    def test_a_chain_grows_end_to_end_and_stops_where_it_could_go_two_ways(self):
        straight = [((0, 0, 0), (1, 0, 0)), ((1, 0, 0), (2, 0, 0)), ((3, 0, 0), (2, 0.0009, 0))]
        fork = [((0, 0), (1, 0)), ((1, 0), (2, 0)), ((1, 0), (1, 1)), ((-1, 0), (0, 0)), ((-0.5, -1), (-0.5, 1))]
        cases = (
            ("from either end, within tolerance", rows(*straight), [0], {0, 1, 2}, 0),
            ("from the far end", rows(*straight), [2], {0, 1, 2}, 0),
            ("past tolerance", rows(((0, 0), (1, 0)), ((1.0011, 0), (2, 0))), [0], {0}, 0),
            ("apart in height", rows(((0, 0, 0), (1, 0, 0)), ((1, 0, 0.01), (2, 0, 0))), [0], {0}, 0),
            ("a junction stops it, a crossing mid-curve does not join", rows(*fork), [0], {0, 3}, 1),
            ("both sides of one junction, counted once", rows(*fork), [0, 1], {0, 1, 3}, 1),
            ("only its own scope", rows(*straight, s1="detail"), [0], {0}, 0),
            ("seeds in two scopes", rows(*straight, s2="detail"), [0, 2], {0, 1, 2}, 0),
            ("a closed pair of curves", rows(((0, 0), (1, 0)), ((1, 0), (0, 0))), [0], {0, 1}, 0),
            ("a curve without ends and a seed without a row",
             rows(((0, 0), (1, 0))) + [{"id": 5, "scope": "model"}], [0, 9], {0, 9}, 0))
        for why, members, seeds, ids, stopped in cases:
            with self.subTest(why):
                self.assertEqual(sg.expand_chains(members, seeds), (ids, stopped))
        self.assertEqual(sg.expand_chains(rows(((0, 0), (1, 0)), ((1.01, 0), (2, 0))), [0], 0.02), ({0, 1}, 0))

    def test_ends_that_nearly_touch_add_nothing_in_any_order(self):
        # Three ends 0.0009 ft apart in a row: the middle one is within tolerance of both, the outer two are not.
        members = rows(((0, 0), (1, 0)), ((1.0009, 0), (2, 0)), ((1.0018, 0), (1, 1)))
        for order in itertools.permutations(members):
            for seed in (0, 1, 2):
                with self.subTest(order=[row["id"] for row in order], seed=seed):
                    self.assertEqual(sg.expand_chains(list(order), [seed]), ({seed}, 1))
        # A chain elsewhere is still followed, in this scope or another.
        apart = members + rows(((5, 0), (6, 0)), ((6, 0), (7, 0)))
        for index, row in enumerate(apart):
            row.update(id=index)
        self.assertEqual(sg.expand_chains(apart, [0, 3]), ({0, 3, 4}, 1))
        more = members + rows(((5, 0), (6, 0)), ((6, 0), (7, 0)))
        for index, row in enumerate(more[3:], 3):
            row.update(id=index, scope="detail")
        self.assertEqual(sg.expand_chains(more, [0, 3]), ({0, 3, 4}, 1))


class BoundaryTests(unittest.TestCase):
    def assert_loop(self, ordered, count):
        self.assertEqual(len(ordered), count)
        for first, second in zip(ordered, ordered[1:] + ordered[:1]):
            self.assertLessEqual(sg.distance(sg.ends(first)[1], sg.ends(second)[0]), TOL)

    def test_any_order_and_direction_becomes_one_loop(self):
        arc = conic((10, 5), 5, start=-HALF / 2, end=HALF / 2)
        mixed = [line((0, 0), (10, 0)), arc, line((10, 10), (0, 10)), line((0, 10), (0, 0))]
        gapped = [line((0, 0), (10, 0)), line((10.0009, 0), (10, 10)), line((10, 10), (0, 10)), line((0, 10.0005), (0, 0))]
        halves = [conic((0, 0), 8, 3, 0, HALF), conic((0, 0), 8, 3, HALF, TURN)]
        random.seed(5)
        for name, curves in (("square", SQUARE), ("concave", CONCAVE), ("mixed", mixed), ("gapped", gapped),
                             ("two half ellipses", halves)):
            for trial in range(20):
                with self.subTest(name, trial=trial):
                    jumbled = [sg.reversed_curve(c) if random.random() < 0.5 else dict(c) for c in curves]
                    random.shuffle(jumbled)
                    self.assert_loop(sg.order_boundary(jumbled), len(curves))

    def test_a_full_circle_or_ellipse_is_a_loop_by_itself(self):
        for whole in (conic((3, 4), 2), conic((3, 4), 5, 1, TURN, 0.0, tilt=0.4), conic((0, 0), 2, start=1, end=1 + TURN)):
            curves = [whole]
            ordered = sg.order_boundary(curves)
            self.assertEqual(ordered, curves)
            self.assertIsNot(ordered, curves)

    def test_what_is_not_one_closed_loop_is_refused(self):
        away = [shifted(curve, 30, 0) for curve in SQUARE]
        cases = (
            ("nothing", [], NOTHING),
            ("open", SQUARE[:3], NOT_CLOSED),
            ("one line", SQUARE[:1], NOT_CLOSED),
            ("a gap past tolerance", SQUARE[:3] + [line((0, 10), (0, 0.0011))], NOT_CLOSED),
            ("a branch", SQUARE + [line((0, 0), (10, 10))], NOT_CLOSED),
            ("a dangling curve", SQUARE + [line((20, 0), (21, 0))], NOT_CLOSED),
            ("two loops", SQUARE + away, SEPARATE),
            ("a circle beside a loop", SQUARE + [conic((5, 5), 1)], SEPARATE),
            ("two circles", [conic((0, 0), 1), conic((5, 5), 1)], SEPARATE),
            ("an arc just short of a circle", [conic((0, 0), 5, end=TURN - 1e-5)], TOO_SHORT),
            ("a curve shorter than tolerance", SQUARE + [line((20, 0), (20.0005, 0))], TOO_SHORT),
            ("ends in a row", [line((0, 0), (10, 0)), line((10.0009, 0), (10, 10)), line((10.0018, 0), (0, 0))], AMBIGUOUS))
        for why, curves, message in cases:
            for order in (list(curves), list(reversed(curves)), curves[1:] + curves[:1]):
                with self.subTest(why):
                    with self.assertRaises(ValueError) as caught:
                        sg.order_boundary(order)
                    self.assertEqual(str(caught.exception), message)


class OverlapTests(unittest.TestCase):
    def test_curves_that_run_along_each_other(self):
        base = line((0, 0), (10, 0))
        half = conic((0, 0), 5, start=0, end=HALF)
        oval = conic((2, 3), 8, 3, 0, HALF, tilt=0.3)
        cases = (
            ("part of a line", base, line((5, 0), (15, 0)), True),
            ("inside a line, backwards", base, line((8, 0), (2, 0)), True),
            ("end to end", base, line((10, 0), (20, 0)), False),
            ("parallel", base, line((0, 1e-6), (10, 1e-6)), False),
            ("crossing", base, line((5, -1), (5, 1)), False),
            ("a line of no length", line((1, 1), (1, 1)), base, True),
            ("a line and an arc", base, half, False),
            ("an arc and itself", half, half, True),
            ("the other half", half, dict(half, start=HALF, end=TURN), False),
            ("overlapping across a turn", half, dict(half, start=HALF / 2 - TURN, end=3 * HALF / 2 - TURN), True),
            ("turned axes and a mirrored direction", half, dict(half, x=[0, 5], y=[5, 0], start=-HALF / 2, end=HALF / 2), True),
            ("a circle and an arc of it", conic((0, 0), 5), half, True),
            ("another radius", half, conic((0, 0), 5.01, start=0, end=HALF), False),
            ("another center", half, conic((0.01, 0), 5, start=0, end=HALF), False),
            ("an ellipse and itself reversed", oval, sg.reversed_curve(oval), True),
            ("an ellipse with its axes swapped", oval,
             dict(oval, x=oval["y"], y=oval["x"], start=HALF / 2 - 1.0, end=HALF / 2 - 0.2), True),
            ("an ellipse tilted differently", oval, conic((2, 3), 8, 3, 0, HALF, tilt=0.5), False),
            ("arcs that close an ellipse", oval, dict(oval, start=HALF, end=TURN), False))
        for why, first, second, overlap in cases:
            with self.subTest(why):
                self.assertIs(sg.coincident_overlap(first, second), overlap)


class LocationTests(unittest.TestCase):
    def assert_sides(self, boundary, cases, far=(0.0, 0.0)):
        """Every case in both directions, where it is and 10,000 ft away."""
        dx, dy = far
        for moved in (boundary, backwards(boundary)):
            for (x, y), side in cases:
                with self.subTest(point=(x, y)):
                    self.assertEqual(sg.location((x, y), moved), side)
                    there = [shifted(curve, 10000.0 + dx, -10000.0 + dy) for curve in moved]
                    self.assertEqual(sg.location((x + 10000.0 + dx, y - 10000.0 + dy), there), side)

    def test_lines(self):
        self.assert_sides(SQUARE, (
            ((5, 5), "inside"), ((-5, 5), "outside"), ((15, 5), "outside"), ((5, 15), "outside"),
            ((-5, 0.5), "outside"), ((-5, 0), "outside"), ((-5, 10), "outside"),
            ((5, 0), "boundary"), ((10, 10), "boundary"), ((5, 0.0005), "boundary"), ((5, 0.003), "inside"),
            ((10.0005, 5), "boundary"), ((10.003, 5), "outside")))
        # Level with a vertex, with an edge along the ray, and in the notch.
        self.assert_sides(CONCAVE, (
            ((2, 4), "inside"), ((8, 4), "inside"), ((-1, 4), "outside"), ((11, 4), "outside"), ((5, 4), "boundary"),
            ((2, 6), "inside"), ((5, 6), "outside"), ((5, 2), "inside")))
        diamond = loop((0, -5), (5, 0), (0, 5), (-5, 0))
        self.assert_sides(diamond, (((0, 0), "inside"), ((-9, 0), "outside"), ((-9, 5), "outside"), ((-9, -5), "outside")))
        self.assertEqual(sg.location((0, 0), []), "outside")

    def test_circles_ellipses_and_their_seams(self):
        circle = [conic((0, 0), 5)]
        self.assert_sides(circle, (
            ((0, 0), "inside"), ((-9, 0), "outside"), ((-9, 5), "outside"), ((-9, -5), "outside"), ((-3, 0), "inside"),
            ((0, 4.998), "inside"), ((0, 5.002), "outside"), ((0, 5), "boundary"), ((5.0005, 0), "boundary")))
        for tilt in (0.0, 0.63, HALF / 2, 2.0):
            whole = conic((0, 0), 8, 3, tilt=tilt)
            halves = [dict(whole, end=HALF), dict(whole, start=HALF)]
            seam = [dict(whole, start=5.0, end=5.0 + HALF), dict(whole, start=5.0 + HALF, end=5.0 + TURN)]
            top = math.hypot(whole["x"][1], whole["y"][1])
            cases = (((0, 0), "inside"), ((20, 0), "outside"), ((-20, top), "outside"), ((-20, -top), "outside"),
                     (tuple(sg.at(whole, 0)), "boundary"), (tuple(sg.at(whole, 5.0)), "boundary"))
            for boundary in ([whole], halves, seam):
                with self.subTest(tilt=tilt, pieces=len(boundary)):
                    self.assert_sides(boundary, cases)

    def test_an_arc_that_touches_the_ray_at_a_corner(self):
        arc = conic((0, 0), 5, start=1.5 * HALF, end=TURN)
        points = [(5, 0), (5, -6), (-5, -6), (-5, -5), (0, -5)]
        boundary = [arc] + [line(a, b) for a, b in zip(points, points[1:])]
        self.assert_sides(boundary, (((-10, -5), "outside"), ((2, -5), "inside"), ((-2, -5), "boundary")))

    def test_ends_that_are_not_quite_the_same_number_still_close_the_loop(self):
        def sides(low, high):
            return [line((0, 0), (10, 0)), line((10, 0), (10, low)), line((10, high), (10, 10)),
                    line((10, 10), (0, 10)), line((0, 10), (0, 0))]

        cases = (("a gap", 5.0, 5.0005, 5.0002), ("an overlap", 5.0005, 5.0, 5.0002),
                 ("round-off", 5.0 + 9e-16, 5.0 - 9e-16, 5.0), ("round-off the other way", 5.0 - 9e-16, 5.0 + 9e-16, 5.0))
        for why, low, high, y in cases:
            with self.subTest(why):
                boundary = sg.order_boundary(sides(low, high))
                self.assertEqual(sg.location((2, y), boundary), "inside")
                self.assertEqual(sg.location((-2, y), boundary), "outside")
                self.assertEqual(sg.classify_piece(line((2, y), (8, y)), boundary), "inside")
        # An arc's end is computed, so it is rarely the very number the line beside it holds.
        for degrees in range(5, 90, 5):
            arc = conic((0, 0), 7, start=0, end=math.radians(degrees))
            x, y = sg.ends(arc)[1]
            boundary = [arc, line((round(x, 12), round(y, 12)), (-9, y + 1)), line((-9, y + 1), (-9, 0)),
                        line((-9, 0), (7, 0))]
            with self.subTest(degrees=degrees):
                for level in (y, round(y, 12), y + 1e-15, y - 1e-15):
                    self.assertEqual(sg.location((0, level), sg.order_boundary(boundary)), "inside")

    def test_a_point_within_tolerance_of_a_flat_ellipse_arc_is_on_it(self):
        # Near the arc's end the closest point of the ellipse is at another angle than the point's own, one
        # that the arc does not reach.
        flat = conic((0, 0), 10, 0.01, 0.5, 2.0)
        x0, x1 = sg.at(flat, 2.0)[0], sg.at(flat, 0.5)[0]
        boundary = [flat, line(sg.at(flat, 2.0), (x0, -3)), line((x0, -3), (x1, -3)), line((x1, -3), sg.at(flat, 0.5))]
        for t, offset, side in ((0.55, -0.0009, "boundary"), (0.55, 0.0009, "boundary"), (1.99, -0.0009, "boundary"),
                                (1.0, -0.5, "inside"), (1.0, 0.5, "outside")):
            with self.subTest(t=t, offset=offset):
                point = (10 * math.cos(t), 0.01 * math.sin(t) + offset)
                self.assertEqual(sg.location(point, boundary), side)
        # Far from the arc, but close to the part of the ellipse it leaves out.
        self.assertEqual(sg.location((10 * math.cos(2.8), 0.0), boundary), "outside")

    def test_an_arc_seen_edge_on_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            sg.location((5, 5), [conic((0, 0), 5, 0.0)])
        self.assertEqual(str(caught.exception), EDGE_ON)


class PieceTests(unittest.TestCase):
    def test_a_piece_is_on_the_side_its_points_are_on(self):
        ring = [conic((0, 0), 10)]
        cases = (
            ("a line inside", line((1, 1), (9, 9)), SQUARE, "inside"),
            ("a line outside", line((11, 1), (19, 9)), SQUARE, "outside"),
            ("from one side to the other", line((0, 5), (10, 5)), SQUARE, "inside"),
            ("an arc bulging out", conic((10, 5), 3, start=-HALF / 2, end=HALF / 2), SQUARE, "outside"),
            ("the same arc reversed", conic((10, 5), 3, start=HALF / 2, end=-HALF / 2), SQUARE, "outside"),
            ("an arc through the seam", conic((0, 0), 4, start=TURN - 1, end=TURN + 1), ring, "inside"),
            ("a full circle", conic((5, 5), 2), SQUARE, "inside"),
            ("an elliptical arc", conic((20, 0), 4, 1, 0, HALF), ring, "outside"))
        for why, piece, boundary, side in cases:
            with self.subTest(why):
                self.assertEqual(sg.classify_piece(piece, boundary), side)

    def test_a_piece_that_cannot_be_placed_is_refused(self):
        gap = [line((0, 0), (10, 0)), line((10, 0), (10, 5)), line((10, 5.0008), (10, 10)), line((10, 10), (0, 10)),
               line((0, 10), (0, 0))]
        cases = (
            ("along an edge", line((0, 0), (10, 0)), SQUARE),
            ("crossing, not cut", line((5, 5), (15, 5)), SQUARE),
            ("part along the edge", line((-5, 0), (15, 0)), SQUARE),
            ("an arc on the boundary", conic((0, 0), 10, start=0, end=1), [conic((0, 0), 10)]),
            # Nothing is there to cut it, and all three sample points are inside.
            ("through the gap in a corner", line((1, 5.0004), (11, 5.0004)), sg.order_boundary(gap)),
            ("an arc through that gap", conic((0, 5.0004), 10, start=-0.1, end=0.02), sg.order_boundary(gap)))
        for why, piece, boundary in cases:
            with self.subTest(why):
                with self.assertRaises(ValueError) as caught:
                    sg.classify_piece(piece, boundary)
                self.assertEqual(str(caught.exception), UNSURE)
        # A piece that was cut at the gap, and one that passes through an exact corner it was cut at.
        self.assertEqual(sg.classify_piece(line((1, 5.0004), (10, 5.0004)), sg.order_boundary(gap)), "inside")
        self.assertEqual(sg.classify_piece(line((10, 10), (15, 15)), SQUARE), "outside")


def random_loop(rng, far):
    """A closed chain of lines, circle arcs and ellipse arcs, which may cross itself. Joints are exact, or off by
    round-off, or by a gap inside tolerance."""
    start = point = (far + rng.uniform(-8, 8), far + rng.uniform(-8, 8))
    curves = []
    for _ in range(rng.randint(2, 6)):
        slip = rng.choice((0.0, 1e-15, 0.0004))
        point = (point[0] + rng.uniform(-slip, slip), point[1] + rng.uniform(-slip, slip))
        if rng.random() < 0.4:
            end = (far + rng.uniform(-8, 8), far + rng.uniform(-8, 8))
            curves.append(line(point, end))
        else:
            rx = rng.uniform(0.5, 8)
            ry = rng.choice((rx, rng.uniform(0.02, 8)))
            first = rng.choice((0.0, HALF / 2, HALF, 1.5 * HALF, rng.uniform(-7, 7)))
            sweep = rng.choice((1, -1)) * rng.choice((HALF / 2, HALF, rng.uniform(0.2, 6)))
            arc = conic((0, 0), rx, ry, first, first + sweep, tilt=rng.choice((0.0, HALF / 2, rng.uniform(0, 7))))
            offset = sg.at(arc, first)
            arc["center"] = [point[0] - offset[0], point[1] - offset[1]]
            curves.append(arc)
            end = tuple(sg.at(arc, first + sweep))
        point = end
    curves.append(line(point, start))
    return curves


def sampled(boundary):
    points = []
    for curve in boundary:
        count = 1 if curve["type"] == "line" else int(abs(curve["end"] - curve["start"]) * 120) + 2
        first, last = (0.0, 1.0) if curve["type"] == "line" else (curve["start"], curve["end"])
        points.extend(sg.at(curve, first + (last - first) * i / count) for i in range(count + 1))
    return list(zip(points, points[1:] + points[:1]))


def winding(point, edges):
    """Turns of the polygon about the point, and its distance from the polygon."""
    px, py = point
    turned, clear = 0.0, float("inf")
    for (ax, ay), (bx, by) in edges:
        ux, uy, vx, vy = ax - px, ay - py, bx - px, by - py
        turned += math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        dx, dy = bx - ax, by - ay
        length = dx * dx + dy * dy
        t = max(0.0, min(1.0, -(ux * dx + uy * dy) / length)) if length else 0.0
        clear = min(clear, math.hypot(ux + t * dx, uy + t * dy))
    return int(round(turned / TURN)), clear


class WindingTests(unittest.TestCase):
    def test_location_agrees_with_the_winding_number_of_a_sampled_polygon(self):
        rng = random.Random(20261228)
        checked = {"inside": 0, "outside": 0}
        for trial in range(160):
            far = rng.choice((0.0, 10000.0, -10000.0))
            curves = random_loop(rng, far)
            edges = sampled(curves)
            jumbled = [sg.reversed_curve(c) if rng.random() < 0.5 else c for c in curves]
            rng.shuffle(jumbled)
            # Level with vertices and with the tops and bottoms of arcs, where a ray is hardest to count.
            levels = [end[1] for curve in curves for end in sg.ends(curve)]
            levels += [c["center"][1] + sign * math.hypot(c["x"][1], c["y"][1])
                       for c in curves if c["type"] == "conic" for sign in (1, -1)]
            for number in range(30):
                x = far + rng.uniform(-14, 14)
                y = (rng.choice(levels) + rng.choice((0.0, 2e-15, -2e-15, 0.002, -0.002))
                     if number % 2 else far + rng.uniform(-14, 14))
                turns, clear = winding((x, y), edges)
                if clear <= 2 * TOL:  # past the tolerance and the polygon's own sag
                    continue
                want = "inside" if turns % 2 else "outside"
                self.assertEqual(sg.location((x, y), jumbled), want, (trial, number, x, y, curves))
                checked[want] += 1
        self.assertGreater(min(checked.values()), 400)


ENGINE_SCRIPT = u"""# -*- coding: utf-8 -*-
import json
import sys
import traceback

folder = json.loads({data})
sys.path.append(folder)
result = {{}}


def plain(value):
    # json.dumps on IronPython takes only ASCII text, so anything else goes as a character reference.
    if isinstance(value, basestring):
        return "".join(c if ord(c) < 128 else "&#%d;" % ord(c) for c in value)
    if isinstance(value, dict):
        return dict((key, plain(item)) for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    return value


try:
    sg = __import__("bimxbert_slice_geometry")
    line = lambda a, b: {{"type": "line", "a": list(a), "b": list(b)}}
    far = 10000.0
    arc = {{"type": "conic", "center": [far + 10.0, far + 5.0], "x": [5.0, 0.0], "y": [0.0, 5.0],
           "start": 1.5707963267948966, "end": -1.5707963267948966, "id": u"W\\u00e4nde"}}
    curves = [line((far, far), (far + 10.0, far)), arc, line((far + 10.0, far + 10.0005), (far, far + 10.0)),
              line((far, far), (far, far + 10.0))]
    boundary = sg.order_boundary(curves)
    result["ids"] = [curve.get("id") for curve in boundary if "id" in curve]
    result["sides"] = [sg.location((far + x, far + y), boundary) for x, y in ((5, 5), (14, 5), (16, 5), (5, 10), (5, 0))]
    result["piece"] = sg.classify_piece(line((far + 1, far + 5), (far + 14, far + 5)), boundary)
    result["overlap"] = [sg.coincident_overlap(arc, sg.reversed_curve(arc)), sg.coincident_overlap(curves[0], curves[2])]
    rows = [{{"id": i, "scope": ("model", 0), "ends": sg.ends(curve)}} for i, curve in enumerate(curves)]
    ids, stopped = sg.expand_chains(rows, [0])
    result["chain"] = [sorted(ids), stopped]
    refused = []
    for bad in ([], curves[:3]):
        try:
            sg.order_boundary(bad)
        except ValueError as error:
            refused.append(str(error))
    result["refused"] = refused
except Exception:
    result["error"] = traceback.format_exc()
print("{marker}" + json.dumps(plain(result)))
"""


class IronPythonTests(unittest.TestCase):
    def test_the_module_runs_on_pyrevits_engines(self):
        RENDERED.decode("ascii")
        for runtime in (ironpython.NETFX, ironpython.NETCORE):
            with self.subTest(runtime=runtime):
                available, reason = ironpython.engine_available(runtime)
                if not available:
                    self.skipTest(reason)
                with tempfile.TemporaryDirectory(prefix="formwork-slicer-ipy-") as folder:
                    (Path(folder) / (NAME + ".py")).write_bytes(RENDERED)
                    script = ENGINE_SCRIPT.format(data=repr(json.dumps(folder)), marker=ironpython.RESULT_MARKER)
                    done = ironpython.run_script(script, runtime, timeout=90)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                marker = ironpython.RESULT_MARKER
                sent = next(text[len(marker):] for text in done.stdout.splitlines() if text.startswith(marker))
                ran = json.loads(html.unescape(sent))
                self.assertNotIn("error", ran, ran.get("error"))
                self.assertEqual(ran, {
                    "ids": [u"Wände"], "sides": ["inside", "inside", "outside", "boundary", "boundary"],
                    "piece": "inside", "overlap": [True, False], "chain": [[0, 1, 2, 3], 0],
                    "refused": [NOTHING, NOT_CLOSED]})


if __name__ == "__main__":
    unittest.main()
