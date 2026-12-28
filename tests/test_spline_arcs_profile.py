"""Spline to Arcs' fit profile, without Revit: stations, signed deviations, joints, length units, and the
wording of a failed fit with its quick fixes. Adapted from the source tool's tests."""

from __future__ import annotations

import math
import sys
import types
import unittest

from formwork_engine.adapters import array_along_path
from formwork_engine.adapters.spline_to_arcs import TOOL
from formwork_engine.adapters.tool_port import render_tool
from tests.test_tool_ports import profile

RENDERED = {f.path.rsplit("/", 1)[-1]: f.content
            for f in render_tool(profile("bimxbert"), TOOL).files if f.path.endswith(".py")}


def load(name):
    """A generated module, registered so that the others can import it by its generated name."""
    filename = "bimxbert_arcs_{}.py".format(name)
    module = sys.modules[filename[:-3]] = types.ModuleType(filename[:-3])
    exec(compile(RENDERED[filename], filename, "exec"), module.__dict__)
    return module


def array_core():
    """Array Along Path's generated core, whose unit and wall rules this tool shares."""
    source = next(f.content for f in render_tool(profile("bimxbert"), array_along_path.TOOL).files
                  if f.path.endswith("core.py"))
    module = types.ModuleType("array_core")
    exec(compile(source, "core.py", "exec"), module.__dict__)
    return module


fp = load("profile")


def on_circle(radius, degrees):
    return (radius * math.cos(math.radians(degrees)), radius * math.sin(math.radians(degrees)))


# A quarter circle of radius 10 about the origin, counterclockwise from (10, 0) to (0, 10).
CCW = ((10.0, 0.0), on_circle(10.0, 45.0), (0.0, 10.0))
CW = tuple(reversed(CCW))
QUARTER = 5.0 * math.pi


def arc_rows(points, samples, station=0.0):
    a, m, b = points
    return fp.segment_profile("arc", a, m, b, QUARTER, samples, station)


class Near(unittest.TestCase):
    def near(self, got, want, places=7):
        self.assertEqual(len(got), len(want), (got, want))
        for g, w in zip(got, want):
            self.assertAlmostEqual(g, w, places, (got, want))


class GeometryTests(Near):
    def test_the_circle_through_three_points_turns_the_way_they_run(self):
        self.near(fp.circle_through((1, 0), (0, 1), (-1, 0))[:3], (0.0, 0.0, 1.0))
        self.assertIs(fp.circle_through((1, 0), (0, 1), (-1, 0))[3], True)
        self.assertIs(fp.circle_through((-1, 0), (0, 1), (1, 0))[3], False)
        self.assertIsNone(fp.circle_through((0, 0), (1, 1), (2, 2)))

    def test_a_deviation_is_revits_distance_signed_by_the_side_of_travel(self):
        inside, outside = on_circle(9.9, 45.0), on_circle(10.1, 45.0)
        # The arithmetic says 0.1 ft in both; Revit's 0.25 ft is what counts. Left of travel is positive.
        for why, points, want in (("counterclockwise", CCW, [3.0, -3.0]), ("clockwise", CW, [-3.0, 3.0])):
            with self.subTest(why):
                rows = arc_rows(points, [(inside, 0.25), (outside, 0.25)])["profile"]
                self.near([row["deviation_in"] for row in rows], want)

    def test_an_arc_sample_has_its_foot_normal_and_station(self):
        result = arc_rows(CCW, [(on_circle(9.9, 45.0), 0.1)], station=5.0)
        row, half = result["profile"][0], math.sqrt(0.5)
        self.near(row["foot"], (10.0 * half, 10.0 * half))
        self.near(row["normal"], (-half, -half))
        self.assertAlmostEqual(row["station_ft"], 5.0 + QUARTER / 2.0)
        self.near([result["station_start_ft"], result["station_end_ft"]], (5.0, 5.0 + QUARTER))
        self.near(result["start_normal"], (-1.0, 0.0))
        self.near(result["end_normal"], (0.0, -1.0))

    def test_a_sample_past_an_end_is_measured_to_that_end(self):
        for degrees, foot, station in ((100.0, (0.0, 10.0), 2.0 + QUARTER), (-10.0, (10.0, 0.0), 2.0)):
            with self.subTest(degrees=degrees):
                row = arc_rows(CCW, [(on_circle(10.0, degrees), 1.7)], station=2.0)["profile"][0]
                self.near(row["foot"], foot)
                self.assertAlmostEqual(row["station_ft"], station)

    def test_a_line_sample_is_measured_along_it_and_never_past_it(self):
        result = fp.segment_profile("line", (0.0, 0.0), None, (10.0, 0.0), 10.0,
                                    [((4.0, 0.2), 0.2), ((12.0, -0.5), 0.5), ((5.0, 0.0), float("inf"))], 3.0)
        self.assertEqual(len(result["profile"]), 2)
        first, past = result["profile"]
        self.near([first["deviation_in"], past["deviation_in"]], (2.4, -6.0))
        self.near(first["foot"] + past["foot"], (4.0, 0.0, 10.0, 0.0))
        self.near([first["station_ft"], past["station_ft"]], (7.0, 13.0))
        self.near(result["start_normal"] + result["end_normal"], (0.0, 1.0, 0.0, 1.0))

    def test_an_arc_that_cannot_be_drawn_as_one_is_read_as_a_line(self):
        for why, m in (("no middle point", None), ("straight", (5.0, 0.0))):
            with self.subTest(why):
                result = fp.segment_profile("arc", (0.0, 0.0), m, (10.0, 0.0), 10.0, [((4.0, 1.0), 1.0)], 0.0)
                self.near(result["profile"][0]["foot"], (4.0, 0.0))

    def test_a_segment_without_a_curve_keeps_its_length_and_has_no_profile(self):
        cases = (("invalid", "invalid", (0.0, 0.0), (3.0, 0.0), 3.0, 4.0),
                 ("no start", "arc", None, (3.0, 0.0), 3.0, 4.0),
                 ("no length in a line of no length", "line", (1.0, 1.0), (1.0, 1.0), float("nan"), 1.0))
        for why, kind, a, b, length, end in cases:
            with self.subTest(why):
                result = fp.segment_profile(kind, a, None, b, length, [((1.0, 1.0), 0.0)], 1.0)
                self.assertEqual((result["profile"], result["start_normal"], result["end_normal"]), ([], None, None))
                self.assertEqual(result["station_end_ft"], end)


def chain_rows():
    """A quarter arc, a line, and a half circle, with a 2.5 degree kink after the line."""
    return [
        {"kind": "arc", "a": CCW[0], "m": CCW[1], "b": CCW[2], "length_ft": QUARTER,
         "samples": [(CCW[0], 0.0), (CCW[2], 0.0)], "radius_ft": 10.0, "joint_angle_deg": 0.0},
        {"kind": "line", "a": (0.0, 10.0), "m": None, "b": (-5.0, 10.0), "length_ft": 5.0,
         "samples": [((-2.5, 10.1), 0.1)], "radius_ft": None, "joint_angle_deg": 2.5},
        {"kind": "arc", "a": (-5.0, 10.0), "m": (-10.0, 15.0), "b": (-15.0, 10.0), "length_ft": QUARTER,
         "samples": [((-15.0, 10.0), 0.0)], "radius_ft": 5.0, "joint_angle_deg": 0.0},
    ]


class ChainTests(Near):
    def test_joints_ends_and_stations_run_along_the_fitted_chain(self):
        layout = fp.chain_layout(chain_rows())
        first, second = layout["joints"]
        self.assertEqual([(j["index"], j["kink_deg"], j["radius_before_ft"], j["radius_after_ft"])
                          for j in layout["joints"]], [(0, 0.0, 10.0, None), (1, 2.5, None, 5.0)])
        self.near([first["station_ft"], second["station_ft"]], (QUARTER, QUARTER + 5.0))
        self.near(first["point"], (0.0, 10.0))
        self.near(first["normal"], (0.0, -1.0))  # the joint's tick lies across the segment before it
        self.assertEqual(layout["ends"], {"start": [10.0, 0.0], "end": [-15.0, 10.0]})
        self.assertAlmostEqual(layout["shortest_segment_ft"], 5.0)
        self.assertAlmostEqual(layout["chain_length_ft"], 2.0 * QUARTER + 5.0)
        self.assertAlmostEqual(layout["segments"][1]["profile"][0]["deviation_in"], -1.2)
        self.assertAlmostEqual(layout["segments"][2]["station_start_ft"], QUARTER + 5.0)

    def test_a_failed_segment_still_moves_the_stations_on(self):
        rows = chain_rows()
        rows[1] = {"kind": "invalid", "a": (0.0, 10.0), "b": (-5.0, 10.0), "length_ft": 3.0}
        layout = fp.chain_layout(rows)
        self.assertEqual(layout["segments"][1]["profile"], [])
        self.assertAlmostEqual(layout["segments"][2]["station_start_ft"], QUARTER + 3.0)
        self.assertIsNone(layout["joints"][1]["normal"])

    def test_short_chains(self):
        self.assertEqual(fp.chain_layout(chain_rows()[:1])["joints"], [])
        self.assertEqual(fp.chain_layout([]), {"segments": [], "joints": [], "ends": None,
                                               "shortest_segment_ft": None, "chain_length_ft": 0.0})


class UnitTests(unittest.TestCase):
    def test_a_project_reads_in_its_own_metric_unit_and_array_along_path_agrees(self):
        aap = array_core()
        cases = (("millimeters-1.0.1", True, "mm"), ("centimeters-1.0.1", True, "cm"), ("meters-1.0.1", True, "m"),
                 ("metersCentimeters-1.0.0", True, "m"), ("decimeters-1.0.1", True, "mm"),
                 ("feetFractionalInches-1.0.0", False, "ft"), (None, False, "ft"), (None, True, "mm"))
        for unit, metric, key in cases:
            type_id = unit and "autodesk.unit.unit:" + unit
            with self.subTest(unit=unit, metric=metric):
                self.assertEqual((fp.length_unit_key(type_id, metric), aap.length_unit_key(type_id, metric)), (key, key))

    def test_lengths(self):
        cases = ((12.375, "ft", "12'-4 1/2\""), (0.0104, "ft", "0'-0 1/8\""), (5.0, "ft", "5'-0\""),
                 (4.9999, "ft", "5'-0\""), (-1.5, "ft", "-1'-6\""), (1.5, "furlong", "1'-6\""),
                 (1500.0 / 304.8, "mm", "1500 mm"), (5.0, "cm", "152.4 cm"), (1500.0 / 304.8, "m", "1.500 m"),
                 (-0.5, "mm", "-152 mm"),
                 # Nothing rounds to "-0": the preview's JavaScript writes "0".
                 (-0.001, "mm", "0 mm"), (-0.0001, "cm", "0.0 cm"), (-0.0001, "ft", "0'-0\""))
        for feet, key, text in cases:
            with self.subTest(feet=feet, key=key):
                self.assertEqual(fp.format_length(feet, key), text)

    def test_deviations_round_an_exact_half_away_from_zero(self):
        cases = ((0.3126, "ft", None, "0.313 in"), (0.3125, "ft", None, "0.313 in"), (-0.3125, "ft", None, "-0.313 in"),
                 (-0.0001, "ft", None, "0.000 in"), (0.5, "mm", None, "12.7 mm"), (0.5, "m", None, "12.7 mm"),
                 (-0.001, "cm", None, "0.0 mm"), (0.5, "ft", 4, "0.5000 in"), (0.5, "mm", 0, "13 mm"))
        for inches, key, places, text in cases:
            with self.subTest(inches=inches, key=key, places=places):
                self.assertEqual(fp.format_deviation(inches, key, places), text)

    def test_small_spans(self):
        cases = ((11.4, "ft", "11.4 in"), (6.0, "ft", "6 in"), (5.96, "ft", "6 in"), (0.0, "ft", "0 in"),
                 (-2.5, "ft", "-2.5 in"), (11.4, "mm", "290 mm"), (150.0 / 25.4, "m", "150 mm"),
                 (150.0 / 25.4, "cm", "150 mm"), (-0.001, "mm", "0 mm"))
        for inches, key, text in cases:
            with self.subTest(inches=inches, key=key):
                self.assertEqual(fp.format_span_length(inches, key), text)

    def test_a_measured_value_past_its_limit_never_reads_as_equal_to_it(self):
        cases = ((fp.format_deviation_pair, (0.68, 0.5, "ft"), ("0.680 in", "0.500 in")),
                 (fp.format_deviation_pair, (0.5001, 0.5, "ft"), ("0.5001 in", "0.5000 in")),
                 (fp.format_deviation_pair, (12.001 / 25.4, 12.0 / 25.4, "mm"), ("12.001 mm", "12.000 mm")),
                 (fp.format_deviation_pair, (0.5, 0.5, "ft"), ("0.500 in", "0.500 in")),
                 (fp.format_angle_pair, (13.44, 10.0), ("13.4 deg", "10.0 deg")),
                 (fp.format_angle_pair, (10.0001, 10.0), ("10.0001 deg", "10.0000 deg")),
                 (fp.format_angle_pair, (-0.01, 0.0), ("0.0 deg", "0.0 deg")))
        for function, args, want in cases:
            with self.subTest(args=args):
                self.assertEqual(function(*args), want)
        for measured, limit in (fp.format_deviation_pair(0.5 + 1e-12, 0.5, "ft"),
                                fp.format_angle_pair(10.000000000000012, 10.0)):
            self.assertNotEqual(measured, limit)

    def test_first_launch_values_are_round_and_metric_is_never_looser(self):
        imperial = {"tolerance_in": 0.5, "min_length_in": 6.0, "enforce_tangency": True, "max_angle_deg": 10.0}
        metric = dict(imperial, tolerance_in=12.0 / 25.4, min_length_in=150.0 / 25.4)
        for key, settings, offset in (("ft", imperial, 12.0), ("mm", metric, 300.0 / 25.4),
                                      ("cm", metric, 300.0 / 25.4), ("m", metric, 300.0 / 25.4),
                                      ("furlong", imperial, 12.0)):
            with self.subTest(key=key):
                self.assertEqual((fp.default_settings(key), fp.default_arc_length_offset_in(key)), (settings, offset))

    def test_the_log_lists_every_joints_station(self):
        self.assertEqual(fp.joint_stations_line([38.0 / 12.0, 93.5 / 12.0], "ft"),
                         "Joints along the chain from its start: 3'-2\", 7'-9 1/2\"")
        self.assertEqual(fp.joint_stations_line([], "ft"), "No joints: it is one piece.")


class QuickFixTests(unittest.TestCase):
    def check(self, got, setting, value, label):
        if label is None:
            self.assertIsNone(got)
            return
        self.assertEqual((got["setting"], got["label"]), (setting, label))
        self.assertAlmostEqual(got["value"], value)

    def test_a_shorter_minimum_is_offered_only_when_the_span_can_then_split(self):
        # (source length in feet, current minimum in inches, unit, the new minimum, its button)
        cases = ((8 / 12, 6.0, "ft", 3.0, "Allow pieces of 3 in"),
                 (2.5 / 12, 6.0, "ft", 1.0, "Allow pieces of 1 in"),
                 (2 / 12, 6.0, "ft", None, None),              # the fitter splits only above twice the minimum
                 (1.5 / 12, 6.0, "ft", None, None),
                 (8 / 12, 3.0, "ft", None, None),              # no smaller than the current one
                 (170 / 304.8, 150 / 25.4, "mm", 75 / 25.4, "Allow pieces of 75 mm"),
                 (170 / 304.8, 150 / 25.4, "m", 75 / 25.4, "Allow pieces of 75 mm"),
                 (60 / 304.8, 150 / 25.4, "mm", 26 / 25.4, "Allow pieces of 26 mm"),
                 (40 / 304.8, 150 / 25.4, "mm", None, None),
                 (60 / 304.8, 26 / 25.4, "mm", None, None),
                 (float("nan"), 6.0, "ft", None, None),
                 (1.0, None, "ft", None, None))
        for length, current, key, value, label in cases:
            with self.subTest(length=length, current=current, key=key):
                self.check(fp.suggest_min_length_action(length, current, key), "min_length_in", value, label)

    def test_a_looser_deviation_is_offered_only_when_the_slider_can_reach_it(self):
        cases = ((0.68, 0.5, "ft", 0.7, "Allow 0.70 in from the spline"),
                 (5.9, 0.5, "ft", 5.95, "Allow 5.95 in from the spline"),
                 (5.995, 0.5, "ft", 6.0, "Allow 6.00 in from the spline"),
                 (8.5, 0.5, "ft", None, None),
                 (0.3, 0.5, "ft", None, None),
                 (None, 0.5, "ft", None, None),
                 (0.68, 12 / 25.4, "mm", 18 / 25.4, "Allow 18 mm from the spline"),
                 (0.68, 12 / 25.4, "m", 18 / 25.4, "Allow 18 mm from the spline"),
                 (149.9 / 25.4, 12 / 25.4, "mm", 150 / 25.4, "Allow 150 mm from the spline"),
                 (149.9 / 25.4, 150 / 25.4, "mm", None, None),
                 (9.0, 12 / 25.4, "mm", None, None),
                 (0.2, 12 / 25.4, "mm", None, None))
        for measured, current, key, value, label in cases:
            with self.subTest(measured=measured, current=current, key=key):
                self.check(fp.suggest_tolerance_action(measured, current, key), "tolerance_in", value, label)

    def test_a_wider_kink_limit_is_a_whole_degree_above_the_kink(self):
        cases = ((13.4, 10.0, 14.0), (44.5, 10.0, 45.0), (10.000000000000012, 10.0, 11.0), (12.0, 10.0, 13.0),
                 (60.0, 10.0, None), (60.0, 45.0, None), (9.5, 10.0, None), (None, 10.0, None))
        for measured, current, value in cases:
            with self.subTest(measured=measured, current=current):
                self.check(fp.suggest_angle_action(measured, current), "max_angle_deg", value,
                           value and "Allow %d degrees at a joint" % value)


class IssueTextTests(unittest.TestCase):
    def test_a_segment_off_the_spline_says_why_it_stopped_splitting(self):
        def issue(measured, limit, minimum, stop, key="ft"):
            return fp.deviation_issue_copy(3, measured, limit, 11.4 / 12.0, minimum, stop, 512, key)

        self.assertEqual(issue(None, 0.5, 6.0, "geometry"),
                         ("Piece 3 can't be made into an arc or a line.",
                          "Revit could make neither of them here."))
        self.assertEqual(issue(float("inf"), 0.5, 6.0, "geometry"), issue(None, 0.5, 6.0, "geometry"))
        self.assertEqual(issue(0.68, 0.5, 6.0, "min_length"),
                         ("Piece 3 is 0.680 in from the spline. The limit is 0.500 in.",
                          "It is 11.4 in long. Split again, it would be under your shortest piece, 6 in."))
        self.assertEqual(issue(0.68, 12 / 25.4, 150 / 25.4, "min_length", "m"),
                         ("Piece 3 is 17.3 mm from the spline. The limit is 12.0 mm.",
                          "It is 290 mm long. Split again, it would be under your shortest piece, 150 mm."))
        for stop, detail in (
                ("segment_limit", "There are 512 pieces already, which is as many as there can be."),
                ("depth_limit",
                 "The bend is too tight to split further. Allow more distance from the spline, or shorter pieces."),
                ("fit_limit", "It is still farther from the spline than your limit.")):
            with self.subTest(stop=stop):
                self.assertEqual(issue(0.6, 0.5, 6.0, stop)[1], detail)

    def test_a_kinked_joint_says_what_to_change(self):
        self.assertEqual(fp.tangency_issue_copy(4, 13.44, 10.0), (
            "The joint after piece 4 bends 13.4 deg. The limit is 10.0 deg.",
            "Allow shorter pieces, so that the bend can be split, or a larger angle."))


if __name__ == "__main__":
    unittest.main()
