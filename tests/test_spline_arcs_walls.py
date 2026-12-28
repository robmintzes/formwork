"""Spline to Arcs' walls and dimensions, without Revit: where each wall goes, how neighbors meet, what cannot
be built, the walls payload, the result log, and which arcs get a dimension. Adapted from the source tool's tests.

The parity fixture holds the wall math that the page draws equal to Python's. After a deliberate change, run
``python -m tests.test_spline_arcs_walls --write-fixture``."""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys
import unittest

from tests.test_spline_arcs_profile import array_core, fp, load

sw, dims = load("walls"), load("dimensions")

FIXTURE = Path(__file__).with_name("fixtures") / "spline_arcs_walls.json"
SHORT = 0.00256  # Revit's short-curve tolerance, in feet
WIDTH = 0.75
# GetOffsetForLocationLine for an asymmetric compound structure, Finish Face: Exterior positive.
OFFSETS = {0: 0.0, 1: 0.05, 2: 0.375, 3: -0.375, 4: 0.2, 5: -0.1}
LEFT, RIGHT = sw.LEFT, sw.RIGHT


def chain(*pieces, start=(0.0, 0.0), heading=0.0):
    """Rows from turtle steps: ("line", kink, length) or ("arc", kink, radius, sweep). Angles are in degrees,
    a sweep is positive counterclockwise, and the kink turns the heading where the piece starts."""
    rows, p, h = [], start, math.radians(heading)
    for piece in pieces:
        h += math.radians(piece[1])
        if piece[0] == "line":
            b = (p[0] + piece[2] * math.cos(h), p[1] + piece[2] * math.sin(h))
            m = ((p[0] + b[0]) / 2.0, (p[1] + b[1]) / 2.0)
        else:
            radius, sweep = piece[2], math.radians(piece[3])
            s = math.copysign(1.0, sweep)
            c = (p[0] - s * radius * math.sin(h), p[1] + s * radius * math.cos(h))
            a0 = math.atan2(p[1] - c[1], p[0] - c[0])
            m, b = [(c[0] + radius * math.cos(a0 + part), c[1] + radius * math.sin(a0 + part))
                    for part in (sweep / 2.0, sweep)]
            h += sweep
        rows.append({"kind": piece[0], "a": p, "m": m, "b": b})
        p = b
    return rows


def dist(p, q):
    return math.hypot(p[0] - q[0], p[1] - q[1])


def off_centerline(point, row, l, side):
    """How far a point lies from the row's wall centerline, worked out from scratch: a line moved by -l along
    the exterior normal, or the concentric circle whose radius changes by l."""
    if row["kind"] == "line":
        length = dist(row["a"], row["b"])
        n = (-(row["b"][1] - row["a"][1]) / length, (row["b"][0] - row["a"][0]) / length)
        q = (row["a"][0] - l * side * n[0], row["a"][1] - l * side * n[1])
        return abs((point[0] - q[0]) * n[0] + (point[1] - q[1]) * n[1])
    cx, cy, r, ccw = fp.circle_through(row["a"], row["m"], row["b"])
    return abs(math.hypot(point[0] - cx, point[1] - cy) - (r + l * (side if ccw else -side)))


def plan(rows, location=0.0, side=LEFT, width=WIDTH):
    return sw.plan_walls(rows, width, location, side, SHORT)


def codes(result):
    return [(problem["code"], problem["index"]) for problem in result["problems"]]


class Near(unittest.TestCase):
    def near(self, got, want, places=7):
        self.assertEqual(len(got), len(want), (got, want))
        for g, w in zip(got, want):
            self.assertAlmostEqual(g, w, places, (got, want))


class LocationLineTests(Near):
    def test_array_along_path_reads_a_walls_location_line_the_same_way(self):
        aap = array_core()
        flipped = {key: -value for key, value in OFFSETS.items()}
        for width in (0.5, 0.75):
            for offsets in (None, {}, OFFSETS, flipped, {2: 0.0, 1: 0.3}):
                for location in range(7):
                    with self.subTest(width=width, offsets=offsets, location=location):
                        self.assertEqual(sw.location_line_distance(location, offsets, width),
                                         aap.location_line_distance(location, offsets, width))
        for tangent in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (-0.6, 0.8, 0.0), (0.3, -0.9, 0.0), (0.0, 0.0, 0.0)):
            for s in (1.0, -1.0, 0.0):
                orientation = (-tangent[1] * s, tangent[0] * s, 0.0)
                self.assertEqual(sw.exterior_sign(orientation, tangent), aap.exterior_sign(orientation, tangent))
        names = ("WALL_CENTER", "CORE_CENTER", "FINISH_EXTERIOR", "FINISH_INTERIOR", "CORE_EXTERIOR", "CORE_INTERIOR")
        self.assertEqual([getattr(sw, "LOC_" + name) for name in names], list(range(6)))
        self.assertEqual([getattr(aap, "LOC_" + name) for name in names], list(range(6)))

    def test_the_six_location_lines_are_named_and_measured_in_revits_order(self):
        self.assertEqual(sw.LOCATION_LINE_NAMES, [
            "Wall Centerline", "Core Centerline", "Finish Face: Exterior", "Finish Face: Interior",
            "Core Face: Exterior", "Core Face: Interior"])
        self.assertEqual(sw.location_offsets(OFFSETS, WIDTH), [0.0, 0.05, 0.375, -0.375, 0.2, -0.1])
        self.assertEqual(sw.location_offsets(None, 0.5), [0.0, 0.0, 0.25, -0.25, 0.25, -0.25])


class PlacementTests(Near):
    def assert_chain_meets(self, result, rows, l, side):
        walls, joints = result["walls"], result["joints"]
        self.assertEqual((len(walls), len(joints)), (len(rows), len(rows) - 1))
        station = 0.0
        for row, wall in zip(rows, walls):
            self.near([wall["station_start_ft"], wall["station_end_ft"]], (station, station + wall["length_ft"]), 12)
            station = wall["station_end_ft"]
            for point in (wall["a"], wall["m"], wall["b"]):
                self.assertAlmostEqual(off_centerline(point, row, l, side), 0.0, 9)
        for j, joint in enumerate(joints):
            self.assertEqual(walls[j]["b"], joint["point"])
            self.assertEqual(walls[j + 1]["a"], joint["point"])
            self.assertEqual(joint["station_ft"], walls[j]["station_end_ft"])
        self.assertAlmostEqual(result["length_ft"], station, 12)

    def test_an_arcs_centerline_radius_follows_the_bend_and_the_side(self):
        ccw = chain(("arc", 0, 10, 90), start=(10.0, 0.0), heading=90)
        cw = chain(("arc", 0, 10, -90), start=(0.0, 10.0))
        for l in sw.location_offsets(OFFSETS, WIDTH):
            for rows, side, radius in ((ccw, LEFT, 10 + l), (ccw, RIGHT, 10 - l), (cw, LEFT, 10 - l), (cw, RIGHT, 10 + l)):
                with self.subTest(l=l, side=side, radius=radius):
                    self.assertAlmostEqual(plan(rows, l, side)["walls"][0]["radius_ft"], radius)

    def test_a_line_moves_away_from_the_exterior(self):
        wall = plan(chain(("line", 0, 10)), 0.375)["walls"][0]
        self.near(wall["a"] + wall["b"], (0.0, -0.375, 10.0, -0.375))
        self.assertEqual((wall["kind"], wall["radius_ft"]), ("line", None))

    def test_on_the_wall_centerline_nothing_moves(self):
        rows = chain(("arc", 0, 10, 40), ("arc", 6, 7, -30), ("line", -4, 5))
        result = plan(rows)
        self.assertEqual(result["problems"], [])
        for row, wall in zip(rows, result["walls"]):
            self.near(wall["a"] + wall["m"] + wall["b"], row["a"] + row["m"] + row["b"])
        self.near([w["length_ft"] for w in result["walls"]], (10 * math.radians(40), 7 * math.radians(30), 5.0))

    def test_kinked_lines_meet_on_the_bisector(self):
        rows = chain(("line", 0, 10), ("line", 10, 10), start=(-10.0, 0.0))
        result = plan(rows, 0.25)
        self.assertEqual(result["problems"], [])
        self.assert_chain_meets(result, rows, 0.25, LEFT)
        reach = 0.25 * math.tan(math.radians(5))
        self.near(result["joints"][0]["point"], (reach, -0.25))
        self.near([w["length_ft"] for w in result["walls"]], (10 + reach, 10 + reach))

    def test_arcs_and_lines_meet_at_their_kinks(self):
        arcs = [chain(("arc", 0, 10, 60), ("arc", kink, 8, 45), start=(10.0, 0.0), heading=90) for kink in (5, -5)]
        mixed = chain(("arc", 0, 10, 50), ("line", 4, 5), ("arc", -3, 12, -40), start=(10.0, 0.0), heading=90)
        square = chain(("line", 0, 10), ("line", 90, 10), start=(-10.0, 0.0))
        for rows in arcs + [mixed, square]:
            for l, side in ((0.375, LEFT), (0.375, RIGHT), (-0.2, LEFT), (-0.2, RIGHT)):
                with self.subTest(rows=len(rows), l=l, side=side):
                    result = plan(rows, l, side)
                    self.assertEqual(result["problems"], [])
                    self.assertEqual([w["kind"] for w in result["walls"]], [r["kind"] for r in rows])
                    self.assert_chain_meets(result, rows, l, side)
                    for row, joint in zip(rows, result["joints"]):
                        self.assertLess(dist(joint["point"], row["b"]), WIDTH)

    def test_a_near_tangent_joint_far_from_the_origin_still_meets(self):
        # Planned in project coordinates, this 0.0003 degree kink about 4,600 ft out loses the digits of its
        # circle intersection and reads as too sharp to meet.
        rows = chain(("arc", 0, 3.99, -31), ("arc", -0.0003, 16.27, 48.9),
                     start=(3323.8327648331624, 3150.849173924502), heading=234.33641029434736)
        result = plan(rows, 0.375)
        self.assertEqual(result["problems"], [])
        self.assertEqual(result["walls"][0]["b"], result["walls"][1]["a"])
        for row, wall in zip(rows, result["walls"]):
            for point in (wall["a"], wall["m"], wall["b"]):
                self.assertAlmostEqual(off_centerline(point, row, 0.375, LEFT), 0.0, 7)
        self.assertAlmostEqual(dist(result["walls"][0]["a"], rows[0]["a"]), 0.375, 9)

    def test_one_wall_and_no_wall(self):
        result = plan(chain(("arc", 0, 10, 90), start=(10.0, 0.0), heading=90), 0.375)
        self.assertEqual((result["joints"], result["problems"]), ([], []))
        self.assertEqual(result["shortest_ft"], result["length_ft"])
        self.assertAlmostEqual(result["length_ft"], 10.375 * math.pi / 2)
        self.assertEqual(plan([]), {"walls": [], "joints": [], "problems": [], "length_ft": 0.0, "shortest_ft": None})


class ProblemTests(unittest.TestCase):
    def test_a_joint_too_sharp_to_meet(self):
        result = plan(chain(("line", 0, 10), ("line", 150, 10), start=(-10.0, 0.0)), 0.375)
        self.assertEqual(codes(result), [("cannot_meet", 0)])
        self.assertAlmostEqual(result["problems"][0]["kink_deg"], 150.0)
        self.assertEqual(result["joints"][0]["point"], (
            (result["walls"][0]["b"][0] + result["walls"][1]["a"][0]) / 2,
            (result["walls"][0]["b"][1] + result["walls"][1]["a"][1]) / 2))

    def test_an_arc_too_tight_for_the_wall(self):
        tight = chain(("arc", 0, 0.3, 90), start=(0.3, 0.0), heading=90)
        for side in (LEFT, RIGHT):
            with self.subTest(side=side):
                result = plan(tight, side=side)
                self.assertEqual(codes(result), [("too_tight", 0)])
                self.assertAlmostEqual(result["problems"][0]["radius_ft"], 0.3)
                self.assertAlmostEqual(result["problems"][0]["reach_ft"], 0.375)
        self.assertEqual(plan(chain(("arc", 0, 2, 90), start=(2.0, 0.0), heading=90))["problems"], [])

    def test_a_wall_trimmed_to_nothing(self):
        result = plan(chain(("line", 0, 10), ("line", 90, 0.2), ("line", 90, 10), start=(-10.0, 0.0)), 0.375, RIGHT)
        self.assertEqual(codes(result), [("too_short", 1)])
        self.assertEqual((result["problems"][0]["length_ft"], result["shortest_ft"]), (0.0, 0.0))

    def test_tight_arcs_are_listed_before_sharp_joints_and_short_walls(self):
        rows = chain(("line", 0, 10), ("line", 90, 0.2), ("line", 90, 10), ("line", 150, 10),
                     ("arc", 0, 0.3, 90), start=(-10.0, 0.0))
        self.assertEqual(codes(plan(rows, 0.375, RIGHT)), [("too_tight", 4), ("cannot_meet", 2), ("too_short", 1)])

    def test_a_fit_with_a_failed_segment_plans_no_walls(self):
        good = chain(("line", 0, 10), ("arc", 5, 10, 30))
        for why, change in (("invalid", {"kind": "invalid"}), ("no start", {"a": None}), ("no end", {"b": None}),
                            ("an arc without a middle", {"m": None})):
            with self.subTest(why):
                result = plan([good[0], dict(good[1], **change)])
                self.assertEqual(result["problems"], [{"code": "invalid_segment", "index": 1}])
                self.assertEqual((result["walls"], result["joints"]), ([], []))

    def test_the_top(self):
        # (base elevation, base offset, mode, height, top elevation, top offset, the problem)
        cases = ((0, 0, "unconnected", 0.0, None, 0, "height"), (0, 0, "unconnected", 30001.0, None, 0, "height"),
                 (0, 0, "unconnected", float("nan"), None, 0, "height"), (0, 0, "unconnected", 10, None, 0, None),
                 (0, 0, "level", 10, 0, 0, "top_below_base"), (0, 1, "level", 10, 12, -11, "top_below_base"),
                 (0, 0, "level", 10, 0, 1 / 12, None), (0, 0, "level", 10, 12, 0, None))
        for *args, code in cases:
            with self.subTest(args=args):
                self.assertEqual(sw.top_problem(*args), code and {"code": code})

    def test_a_built_wall_is_checked_against_its_arc(self):
        self.assertEqual(sw.FACE_CHECK_TOL_FT, 1.0 / 192)
        # (exterior face, interior face, location, how far off the arc)
        cases = ((0.0, -0.75, 0.375, None), (0.375, -0.375, 0.0, None), (0.9 / 192, -0.75, 0.375, None),
                 (0.75, 0.0, 0.375, 0.75), (1 / 96, -0.75 + 1 / 96, 0.375, 1 / 96), (0.0, -0.7, 0.375, 0.05))
        for exterior, interior, location, miss in cases:
            with self.subTest(exterior=exterior, interior=interior):
                problem = sw.face_check(exterior, interior, WIDTH, location)
                if miss is None:
                    self.assertIsNone(problem)
                else:
                    self.assertEqual(problem["code"], "face_off_arc")
                    self.assertAlmostEqual(problem["distance_ft"], miss)
        for faces in ((None, -0.75), (0.0, None)):
            self.assertEqual(sw.face_check(*faces, WIDTH, 0.0), {"code": "faces_unreadable"})

    def test_which_way_a_built_wall_faces(self):
        for orientation, side, flip in (((0, 1), LEFT, False), ((0, 1), RIGHT, True), ((0, -1), LEFT, True),
                                        ((0, -1), RIGHT, False)):
            with self.subTest(orientation=orientation, side=side):
                self.assertIs(sw.flip_needed(orientation, (1.0, 0.0), side), flip)
        # A wall Revit stored reversed starts at the chain's end, so the chain's direction there is compared.
        start, end = (0.0, 0.0), (10.0, 0.0)
        for point, tangent in ((start, (0.0, 1.0)), (end, (0.0, -1.0))):
            self.assertEqual(sw.chain_tangent_at(point, start, (0.0, 1.0), end, (0.0, -1.0)), tangent)

    def test_each_problem_is_one_sentence_in_the_page_unit(self):
        cases = (
            ({"code": "too_tight", "index": 2, "radius_ft": 0.3, "reach_ft": 0.375}, "ft",
             "Wall 3: the arc's radius is 0'-3 5/8\", but the wall reaches 0'-4 1/2\" toward its center."),
            ({"code": "cannot_meet", "index": 0, "kink_deg": 150.0}, "ft",
             "Joint 1: the arcs kink 150.0 deg, too sharp for these walls to meet."),
            ({"code": "too_short", "index": 1, "length_ft": 0.0}, "mm",
             "Wall 2: trimmed to 0 mm on its centerline where it meets its neighbors."),
            ({"code": "invalid_segment", "index": 4}, "ft", "Segment 5 did not fit, so no wall can be built on it."),
            ({"code": "height"}, "ft", "The unconnected height must be more than 0 and at most 30000 ft."),
            ({"code": "top_below_base"}, "ft",
             "The top level plus its offset must be above the base level plus its offset."),
            ({"code": "face_off_arc", "index": 0, "distance_ft": 1 / 96, "location_line": 2}, "ft",
             "Wall 1: its Finish Face: Exterior is 0'-0 1/8\" off its arc."),
            ({"code": "face_off_arc", "distance_ft": 1.0}, "mm", "Wall 1: its Wall Centerline is 305 mm off its arc."),
            ({"code": "faces_unreadable", "index": 0}, "ft",
             "Wall 1: its side faces could not be measured, so its placement could not be checked."),
            ({"code": "something_new", "index": 1}, "ft", "Wall 2: something_new"))
        for problem, units, text in cases:
            with self.subTest(code=problem["code"]):
                self.assertEqual(sw.problem_text(problem, units, SHORT), text)


PAYLOAD = {"enabled": True, "type_id": "311", "location_line": 2, "exterior": "right", "base_level_id": 42,
           "base_offset_ft": "0.5", "top_mode": "level", "height_ft": 10, "top_level_id": 43, "top_offset_ft": -1,
           "join": False, "delete_arcs": True}


class PayloadTests(unittest.TestCase):
    def test_the_walls_payload_is_typed(self):
        self.assertEqual(sw.walls_request(PAYLOAD), {
            "type_id": 311, "location_line": 2, "exterior": "right", "side": RIGHT, "base_level_id": 42,
            "base_offset_ft": 0.5, "top_mode": "level", "height_ft": 10.0, "top_level_id": 43, "top_offset_ft": -1.0,
            "join": False, "delete_arcs": True})
        bare = {key: value for key, value in PAYLOAD.items() if key not in ("join", "delete_arcs", "top_level_id")}
        request = sw.walls_request(dict(bare, top_mode="unconnected", exterior="left"))
        self.assertEqual((request["join"], request["delete_arcs"], request["top_level_id"], request["side"]),
                         (True, False, None, LEFT))
        for off in (None, "walls", {}, dict(PAYLOAD, enabled=False)):
            self.assertIsNone(sw.walls_request(off))

    def test_the_first_bad_field_is_named(self):
        cases = (
            ("location_line", 6, "location_line is out of range"), ("location_line", True, "location_line is not a number"),
            ("type_id", None, "type_id is not a number"), ("type_id", 1.5, "type_id is out of range"),
            ("type_id", "inf", "type_id is not a finite number"), ("type_id", "nan", "type_id is not a finite number"),
            ("type_id", 10 ** 400, "type_id is not a number"), ("base_level_id", "x", "base_level_id is not a number"),
            ("base_offset_ft", float("nan"), "base_offset_ft is not a finite number"),
            ("height_ft", None, "height_ft is not a number"), ("top_offset_ft", False, "top_offset_ft is not a number"),
            ("top_level_id", None, "top_level_id is not a number"), ("exterior", "up", "exterior must be left or right"),
            ("top_mode", "roof", "top_mode must be unconnected or level"))
        for key, value, message in cases:
            with self.subTest(key=key, value=value):
                with self.assertRaises(ValueError) as caught:
                    sw.walls_request(dict(PAYLOAD, **{key: value}))
                self.assertEqual(str(caught.exception), message)

    def test_dimensions_on_wall_faces_need_only_what_moves_a_face(self):
        want = {"type_id": 311, "location_line": 2, "side": RIGHT}
        self.assertEqual(sw.wall_dimensions_request(PAYLOAD), want)
        self.assertEqual(sw.wall_dimensions_request(dict(PAYLOAD, height_ft=None, top_mode="roof")), want)
        for off in (None, {}, dict(PAYLOAD, enabled=False), dict(PAYLOAD, delete_arcs=False)):
            self.assertIsNone(sw.wall_dimensions_request(off))
        for change in ({"type_id": None}, {"location_line": 6}, {"exterior": "up"}):
            with self.assertRaises(ValueError):
                sw.wall_dimensions_request(dict(PAYLOAD, **change))

    def test_first_use_walls_are_revits_wall_tool_defaults(self):
        imperial = {"location_line": 0, "exterior": "left", "base_offset_ft": 0.0, "top_mode": "unconnected",
                    "height_ft": 10.0, "top_offset_ft": 0.0, "join": True, "delete_arcs": False}
        for units, height in (("ft", 10.0), ("furlong", 10.0), ("mm", 3000 / 304.8), ("cm", 3000 / 304.8),
                              ("m", 3000 / 304.8)):
            with self.subTest(units=units):
                self.assertEqual(sw.default_walls(units), dict(imperial, height_ft=height))


class LogTests(unittest.TestCase):
    def test_the_result_log_says_what_was_built(self):
        result = plan(chain(("arc", 0, 10, 40), ("arc", 6, 7, -30), start=(10.0, 0.0), heading=90), 0.375)
        stations = fp.joint_stations_line([result["joints"][0]["station_ft"]], "ft")
        request = {"location_line": 2, "exterior": "left", "base_offset_ft": 0.0, "top_mode": "unconnected",
                   "height_ft": 10.0, "join": True, "delete_arcs": False}
        self.assertEqual(sw.walls_log_lines(request, "Interior - 6in", WIDTH, {"base": "Level 1", "top": None},
                                            result, "ft", ["Walls overlap."]), [
            "Wall type: Interior - 6in, 0'-9\" wide.",
            "Location line: Finish Face: Exterior, on the arcs.",
            "Exterior: left of the line, looking along the chain from its start.",
            "Base: Level 1, offset 0'-0\".",
            "Top: Unconnected, 10'-0\" high.",
            "Joins: the walls join at the joints.",
            "Arcs: kept.",
            "Shortest wall, on its centerline: %s." % fp.format_length(result["shortest_ft"], "ft"),
            "Measured on the wall centerline, where Array Along Path measures:",
            stations,
            "Revit warning: Walls overlap."])

        request = {"location_line": 0, "exterior": "right", "base_offset_ft": -0.5, "top_mode": "level",
                   "top_offset_ft": 1.0, "join": False, "delete_arcs": True}
        nothing = {"joints": [], "shortest_ft": None}
        self.assertEqual(sw.walls_log_lines(request, u"Wände", WIDTH, {"base": "EG", "top": "OG"}, nothing, "mm", None), [
            u"Wall type: Wände, 229 mm wide.",
            "Location line: Wall Centerline, on the arcs.",
            "Exterior: right of the line, looking along the chain from its start.",
            "Base: EG, offset -152 mm.",
            "Top: up to OG, offset 305 mm.",
            "Joins: off; the walls do not join at their ends.",
            "Arcs: deleted after the walls were built and checked.",
            "Measured on the wall centerline, where Array Along Path measures:",
            "No joints: the fit is one segment."])


class ParityTests(unittest.TestCase):
    def assert_close(self, want, got, path):
        if isinstance(want, dict):
            self.assertEqual(sorted(want), sorted(got), path)
            for key in want:
                self.assert_close(want[key], got[key], path + "." + key)
        elif isinstance(want, list):
            self.assertEqual(len(want), len(got), path)
            for i, pair in enumerate(zip(want, got)):
                self.assert_close(*pair, "%s[%d]" % (path, i))
        elif isinstance(want, float):
            self.assertAlmostEqual(want, got, 9, path)
        else:
            self.assertEqual(want, got, path)

    def test_the_stored_plans_are_what_python_computes(self):
        cases = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]
        for case in cases:
            with self.subTest(case["name"]):
                self.assert_close(case["expected"], computed(case), case["name"])
        self.assertLessEqual({"cannot_meet", "too_tight"},
                             {p["code"] for case in cases for p in case["expected"]["problems"]})
        self.assertEqual(len(cases), 7)


def computed(case):
    """A fixture case's plan as JSON holds it."""
    return json.loads(json.dumps(sw.plan_walls(
        case["rows"], case["width_ft"], case["location_ft"], case["side"], case["short_ft"])))


# -- dimensions ----------------------------------------------------------------

def arc(index, radius, sweep=30.0):
    return {"index": index, "kind": "arc", "radius_ft": radius, "length_ft": radius and radius * math.radians(sweep)}


def line(index):
    return {"index": index, "kind": "line", "radius_ft": None, "length_ft": 2.0}


def planned(segments, **changes):
    """The plan with dimensions switched on; the tool's default is off."""
    settings = dims.normalize_settings({})
    settings.update(dict({"place_dimensions": True}, **changes))
    return dims.plan_dimensions(segments, settings)


def indexes(entries):
    return [entry["index"] for entry in entries]


class DimensionSettingsTests(unittest.TestCase):
    def test_nothing_sent_means_the_defaults(self):
        want = {"place_dimensions": False, "radial": True, "arc_length": False, "min_sweep_deg": 5.0,
                "max_radius_ft": 100.0, "collapse_equal": True, "collapse_tolerance_pct": 2.0,
                "arc_length_offset_in": 12.0, "wall_face": "exterior", "radial_type_id": 0, "arc_length_type_id": 0}
        for raw in (None, {}):
            self.assertEqual(dims.normalize_settings(raw), want)
        self.assertEqual(dims.WALL_FACES, ("exterior", "interior"))

    def test_the_pages_values_are_coerced_and_clamped(self):
        cases = (
            ("min_sweep_deg", -10.0, 0.0), ("min_sweep_deg", 400, 90.0), ("min_sweep_deg", "not a number", 5.0),
            ("max_radius_ft", 0.0, 1.0), ("max_radius_ft", 9e9, 10000.0), ("max_radius_ft", None, 100.0),
            ("max_radius_ft", "nan", 100.0), ("collapse_tolerance_pct", -1, 0.0), ("collapse_tolerance_pct", 99, 25.0),
            ("arc_length_offset_in", -5, 0.0), ("arc_length_offset_in", 9999, 240.0),
            ("arc_length_offset_in", float("inf"), 12.0), ("radial_type_id", "482913", 482913),
            ("arc_length_type_id", "none", 0), ("arc_length_type_id", -3, 0), ("radial", 0, False),
            ("arc_length", 1, True), ("wall_face", "interior", "interior"), ("wall_face", "exterior", "exterior"))
        for key, raw, want in cases:
            with self.subTest(key=key, raw=raw):
                self.assertEqual(dims.normalize_settings({key: raw})[key], want)

    def test_an_unknown_wall_face_is_the_exterior(self):
        for raw in (None, "", "Interior", "centerline", 1, 0, True, 2.5, ["interior"], {"face": "interior"}):
            with self.subTest(raw=raw):
                self.assertEqual(dims.normalize_settings({"wall_face": raw})["wall_face"], "exterior")


class DimensionPlanTests(unittest.TestCase):
    def test_each_segment_left_out_is_counted_under_one_rule(self):
        segments = [arc(0, 10.0), line(1), arc(2, 10.0, sweep=1.0), arc(3, 500.0), arc(4, 500.0, sweep=0.5),
                    arc(5, 0.0), arc(6, None), arc(7, -4.0), arc(8, 40.0)]
        result = planned(segments)
        self.assertEqual(indexes(result["radial"]), [0, 8])
        self.assertEqual(result["skipped"], {"line": 1, "sweep": 2, "radius": 4, "typical": 0})
        self.assertEqual((result["segment_count"], result["arc_count"]), (9, 8))

    def test_neighbors_of_nearly_one_radius_share_a_typical_dimension(self):
        cases = (
            ("near equal, then another", [arc(0, 10), arc(1, 10.1), arc(2, 9.9), arc(3, 40)], [[0, 1, 2], [3]]),
            ("equal across a line", [arc(0, 10), line(1), arc(2, 10)], [[0, 2]]),
            ("apart by another arc", [arc(0, 10), arc(1, 40), arc(2, 10)], [[0], [1], [2]]),
            ("past the tolerance", [arc(0, 10), arc(1, 10.5)], [[0], [1]]),
            # Each arc is compared with the one that opened its run, so a slow drift does not chain.
            ("a slow drift", [arc(0, 10), arc(1, 10.15), arc(2, 10.3)], [[0, 1], [2]]))
        for why, segments, runs in cases:
            with self.subTest(why):
                result = planned(segments)
                self.assertEqual([entry["run_indexes"] for entry in result["radial"]], runs)
                self.assertEqual([(e["run_count"], e["typical"]) for e in result["radial"]],
                                 [(len(run), len(run) > 1) for run in runs])
                self.assertEqual(result["skipped"]["typical"], sum(len(run) - 1 for run in runs))

    def test_a_typical_run_is_dimensioned_on_its_longest_arc(self):
        result = planned([arc(0, 10, sweep=10), arc(1, 10, sweep=45), arc(2, 10, sweep=45)])
        self.assertEqual(result["radial"], [{
            "index": 1, "radius_ft": 10.0, "length_ft": 10 * math.radians(45), "run_indexes": [0, 1, 2],
            "run_count": 3, "typical": True}])

    def test_without_collapsing_every_arc_that_qualifies_is_dimensioned(self):
        result = planned([arc(0, 10), line(1), arc(2, 10)], collapse_equal=False)
        self.assertEqual((indexes(result["radial"]), result["skipped"]["typical"]), ([0, 2], 0))

    def test_arc_lengths_take_every_arc_past_the_minimum_sweep(self):
        # The radius limit and the typical runs are for radial dimensions only, and end segments are not special.
        segments = [arc(0, 10), arc(1, 10), line(2), arc(3, 500), arc(4, 10, sweep=1.0), arc(5, 10)]
        result = planned(segments, arc_length=True, radial=False)
        self.assertEqual((result["radial"], indexes(result["arc_length"])), ([], [0, 1, 3, 5]))
        self.assertEqual(result["arc_length"][0], {"index": 0, "radius_ft": 10.0, "length_ft": 10 * math.radians(30)})

    def test_only_what_was_asked_for_is_planned(self):
        segments = [arc(0, 10), arc(1, 10)]
        self.assertEqual(planned(segments)["arc_length"], [])
        off = planned(segments, place_dimensions=False, arc_length=True)
        self.assertEqual((off["radial"], off["arc_length"], sum(off["skipped"].values()), off["arc_count"]),
                         ([], [], 0, 2))
        self.assertEqual(planned(None)["segment_count"], 0)


def fitted(rows):
    """The dimension planner's segments, measured on the arcs themselves."""
    out = []
    for index, row in enumerate(rows):
        if row["kind"] != "arc":
            out.append({"index": index, "kind": "line", "radius_ft": None, "length_ft": dist(row["a"], row["b"])})
            continue
        r = fp.circle_through(row["a"], row["m"], row["b"])[2]
        out.append({"index": index, "kind": "arc", "radius_ft": r,
                    "length_ft": 4.0 * r * math.asin(dist(row["a"], row["m"]) / (2.0 * r))})
    return out


def faces(rows, face, side=LEFT, width=0.5, location=0.0):
    return sw.wall_face_segments(fitted(rows), plan(rows, location, side, width), width, side, face)


class WallFaceTests(unittest.TestCase):
    def test_a_walls_face_follows_the_bend_and_the_side(self):
        # A 6 in wall about a 10 ft centerline: Revit measures 9.75 ft on the face toward the center, 10.25 away.
        for sweep, side, exterior, interior in ((45, LEFT, 9.75, 10.25), (45, RIGHT, 10.25, 9.75),
                                                (-45, LEFT, 10.25, 9.75), (-45, RIGHT, 9.75, 10.25)):
            for face, radius in (("exterior", exterior), ("interior", interior)):
                with self.subTest(sweep=sweep, side=side, face=face):
                    segment, = faces(chain(("arc", 0, 10, sweep)), face, side)
                    self.assertAlmostEqual(segment["radius_ft"], radius)
                    self.assertAlmostEqual(segment["length_ft"], radius * math.radians(45))
                    self.assertEqual((segment["index"], segment["kind"], segment["bend_sign"]),
                                     (0, "arc", 1 if sweep > 0 else -1))

    def test_a_wall_built_on_a_face_keeps_that_face_on_its_arc(self):
        rows = chain(("arc", 0, 10, 60), ("line", 0, 4), ("arc", 0, 8, -60))
        for side in (LEFT, RIGHT):
            inner = faces(rows, "interior", side, location=-0.25)
            self.assertAlmostEqual(inner[0]["radius_ft"], 10.0)
            self.assertAlmostEqual(inner[2]["radius_ft"], 8.0)
            self.assertAlmostEqual(abs(faces(rows, "exterior", side, location=-0.25)[0]["radius_ft"] - 10.0), 0.5)

    def test_lines_stay_and_a_wall_with_no_curved_face_reads_as_a_line(self):
        rows = chain(("arc", 0, 10, 45), ("line", 0, 4), ("arc", 0, 0.3, 45))
        segments = fitted(rows)
        before = json.loads(json.dumps(segments))
        walls = plan(rows, width=1.0)
        result = sw.wall_face_segments(segments, walls, 1.0, LEFT, "exterior")
        self.assertEqual(segments, before)
        self.assertEqual(result[1], segments[1])
        self.assertIsNot(result[1], segments[1])
        # The 0.3 ft arc's exterior would be past its center.
        self.assertEqual((result[2]["index"], result[2]["kind"], result[2]["radius_ft"]), (2, "line", None))
        self.assertEqual(sw.wall_face_segments(segments, {"walls": []}, 1.0, LEFT, "exterior"), segments)
        walls["walls"][0].update({"kind": "line", "radius_ft": None})
        self.assertEqual(sw.wall_face_segments(segments, walls, 1.0, LEFT, "exterior")[0]["kind"], "line")

    def test_one_radius_bending_both_ways_is_not_typical_on_the_walls(self):
        rows = chain(("arc", 0, 10, 60), ("arc", 0, 10, -60))
        self.assertEqual([entry["run_count"] for entry in planned(fitted(rows))["radial"]], [2])
        for face, radii in (("exterior", [9.625, 10.375]), ("interior", [10.375, 9.625])):
            with self.subTest(face=face):
                result = planned(faces(rows, face, width=0.75))
                self.assertEqual([round(entry["radius_ft"], 9) for entry in result["radial"]], radii)
                self.assertEqual(result["skipped"]["typical"], 0)


if __name__ == "__main__":
    if "--write-fixture" in sys.argv:
        stored = json.loads(FIXTURE.read_text(encoding="utf-8"))
        for case in stored["cases"]:
            case["expected"] = computed(case)
        FIXTURE.write_text(json.dumps(stored, indent=1) + "\n", encoding="utf-8")
    else:
        unittest.main()
