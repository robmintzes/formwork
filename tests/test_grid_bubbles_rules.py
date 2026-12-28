"""Grid Bubbles' rules, without Revit: which edge or wing each grid end belongs to, and what a request changes.

A wrong answer shows the wrong bubbles or moves the wrong heads in many views at once, so the plans are also checked on
generated views: moved heads end on their lines, no grid turns around or gets too short, and nothing else moves."""

from __future__ import annotations

import copy
import html
import json
import math
from pathlib import Path
import random
import tempfile
import types
import unittest

from formwork_engine.adapters.grid_bubbles import TOOL
from formwork_engine.adapters.tool_port import render_tool
from tests.support import ironpython
from tests.test_tool_ports import profile

NAME = "bimxbert_bubbles_rules"
RENDERED = next(f.content for f in render_tool(profile("bimxbert"), TOOL).files if f.path.endswith(NAME + ".py"))
gb = types.ModuleType(NAME)
exec(compile(RENDERED, NAME + ".py", "exec"), gb.__dict__)

CROSSES = "the line would cross its other end"
TOO_SHORT = "the line would leave it shorter than 1/2 in on the sheet"
NO_BUBBLE = "one end has no bubble in this view"
NO_LENGTH = "it has no length in this view"
ALONG = "it runs along the line, not across it"
SAME_LINE = "both of its ends would move to the same line"
UNMEASURED = "it cannot be measured in this view"


def unit(degrees):
    return (math.cos(math.radians(degrees)), math.sin(math.radians(degrees)))


def end(region="top", bubble=True, visible=False, extent="view", **more):
    return dict(more, region=region, has_bubble=bubble, visible=visible, extent=extent)


def grid(grid_id, p0=(0.0, 0.0), p1=(0.0, 10.0), end0=None, end1=None, name=None, **more):
    """A vertical grid drawn upward, unless told otherwise."""
    row = {"grid_id": grid_id, "name": grid_id if name is None else name, "orientation": "orthogonal", "linear": True,
           "end0": end0 or end("bottom"), "end1": end1 or end("top"), "geometry": {"p0": list(p0), "p1": list(p1)}}
    row.update(more)
    return row


def slanted(grid_id, angle, across=0.0, start=0.0, stop=50.0, reverse=False, upper="view", lower="view"):
    """A diagonal grid at angle degrees, across feet sideways, from start to stop along its own direction."""
    u = unit(angle)
    points = [[-u[1] * across + u[0] * s, u[0] * across + u[1] * s] for s in (start, stop)]
    ends = [end("bottom", extent=lower, wing_role="lower"), end("top", extent=upper, wing_role="upper")]
    if points[0][1] > points[1][1]:
        points.reverse()
    if reverse:
        points.reverse()
        ends.reverse()
    return grid(grid_id, points[0], points[1], ends[0], ends[1], orientation="diagonal", angle=angle % 180.0)


def tops(*specs):
    """Vertical grids from (grid_id, x, bottom y, top y)."""
    return [grid(grid_id, (x, low), (x, high)) for grid_id, x, low, high in specs]


def plan(grids, **request):
    return gb.build_apply_plan(grids, request)


def moves(result):
    return dict(((op["grid_id"], op["end"]), op["align_t"]) for op in result["ops"] if op["align_t"] is not None)


def bubbles(result):
    return sorted((op["grid_id"], op["end"], op["bubble"]) for op in result["ops"] if op["bubble"] is not None)


def reasons(result):
    return [(item["grid_id"], item["end"], item["reason"]) for item in result["skipped"]]


class AngleTests(unittest.TestCase):
    def test_how_far_a_direction_is_from_the_view_axes(self):
        cases = (((5, 0), 0.0), ((0, -5), 0.0), ((-5, 0), 0.0), ((0, 0), 0.0), ((1, 1), 45.0), ((-1, 1), 45.0),
                 ((10, 1), 5.710593), ((1, 10), 5.710593), ((-10, -1), 5.710593))
        for direction, degrees in cases:
            with self.subTest(direction=direction):
                self.assertAlmostEqual(gb.deviation_from_axes(direction), degrees, places=5)

    def test_a_grid_is_diagonal_past_fifteen_degrees_of_either_axis(self):
        for angle, diagonal in ((0, False), (14.99, False), (15.0, False), (15.01, True), (45, True), (74.99, True),
                                (75.01, False), (90, False), (104.99, False), (105.01, True), (164.99, True),
                                (165.01, False), (180, False)):
            x, y = unit(angle)
            for direction in ((x, y), (-x, -y), (-x, y), (x, -y)):
                with self.subTest(angle=angle, direction=direction):
                    self.assertIs(gb.is_diagonal(direction), diagonal)
        self.assertTrue(gb.is_diagonal(unit(10), tolerance_deg=5.0))
        self.assertEqual(gb.DIAGONAL_TOLERANCE_DEG, 15.0)

    def test_a_screen_angle_has_no_arrow(self):
        cases = (((1, 1), 45), ((-1, -1), 45), ((-1, 1), 135), ((1, -1), 135), ((1, 0), 0), ((-1, 0), 0), ((-1, -0.0), 0),
                 ((0, 3), 90), ((0, -3), 90), ((1, -1e-13), 0), ((-1, 1e-13), 0))
        for direction, degrees in cases:
            with self.subTest(direction=direction):
                self.assertAlmostEqual(gb.screen_angle(direction), degrees)
                self.assertLess(gb.screen_angle(direction), 180.0)


class ClassifyTests(unittest.TestCase):
    def test_ends_are_named_for_the_grid_line_whichever_way_it_was_drawn(self):
        cases = (
            ("vertical", (0, -10), (0, 10), "orthogonal", ("bottom", "top")),
            ("vertical, far right", (500, -10), (500, 10), "orthogonal", ("bottom", "top")),
            ("short and in a corner", (-50, 40), (-50, 44), "orthogonal", ("bottom", "top")),
            ("horizontal", (-10, 0), (10, 0), "orthogonal", ("left", "right")),
            ("horizontal, far below", (-10, -400), (10, -400), "orthogonal", ("left", "right")),
            ("nearly vertical", (0, 0), (2, 40), "orthogonal", ("bottom", "top")),
            ("nearly horizontal", (0, 0), (40, -2), "orthogonal", ("left", "right")),
            ("diagonal, nearer flat", (0, 0), (10, 6), "diagonal", ("left", "right")),
            ("diagonal, nearer upright", (0, 0), (-6, 10), "diagonal", ("bottom", "top")),
            ("exactly 45 degrees reads as flat", (0, 0), (-5, 5), "diagonal", ("right", "left")))
        for why, p0, p1, orientation, regions in cases:
            for a, b, want in ((p0, p1, regions), (p1, p0, regions[::-1])):
                with self.subTest(why, drawn=(a, b)):
                    got = gb.classify_grid((b[0] - a[0], b[1] - a[1]), a, b)
                    self.assertEqual(got, {"orientation": orientation, "end0_region": want[0], "end1_region": want[1]})
        self.assertEqual(gb.classify_grid((40, 4), (0, 0), (40, 4), tolerance_deg=2.0)["orientation"], "diagonal")
        self.assertEqual(sorted(gb.REGIONS), sorted(gb.BAND_NORMALS))


class WingTests(unittest.TestCase):
    def test_the_upper_end_is_the_higher_one(self):
        self.assertEqual(gb.wing_roles((0, 0), (5, 3)), ("lower", "upper"))
        self.assertEqual(gb.wing_roles((5, 3), (0, 0)), ("upper", "lower"))
        self.assertEqual(gb.wing_roles((0, 3), (-5, 0)), ("upper", "lower"))

    def test_wing_names_and_what_is_not_one(self):
        self.assertEqual(gb.wing_key(30, "upper"), "wing:30.0:upper")
        self.assertEqual(gb.parse_wing_key(u"wing:135.5:lower"), (135.5, "lower"))
        self.assertEqual(gb.parse_wing_key("wing:0.0:upper"), (0.0, "upper"))
        for bad in ("top", "wing:30:side", "wing:x:upper", "wing:180:upper", "wing:-1:upper", "wing:nan:upper",
                    "wing:30.0", "wing:1:2:upper", u"Wände", "", None, 5):
            with self.subTest(bad=bad):
                self.assertIsNone(gb.parse_wing_key(bad))
        self.assertEqual(gb.WING_ROLES, ("upper", "lower"))

    def test_normals_point_out_of_the_drawing(self):
        for band, normal in (("top", (0, 1)), ("bottom", (0, -1)), ("left", (-1, 0)), ("right", (1, 0)),
                             ("wing:30.0:upper", unit(30)), ("wing:30.0:lower", unit(210)),
                             ("wing:135.0:upper", unit(135)), ("wing:135.0:lower", unit(315))):
            with self.subTest(band):
                for got, want in zip(gb.band_normal(band), normal):
                    self.assertAlmostEqual(got, want)
        for bad in ("sideways", "wing:200:upper", None):
            self.assertIsNone(gb.band_normal(bad))

    def test_grids_within_a_degree_of_a_neighbor_are_one_wing(self):
        rows = [slanted("C", 31.4), slanted("A", 30.0), slanted("B", 30.6), slanted("D", 45.0), slanted("E", 135.0),
                grid("V"), slanted("F", 46.5)]
        wings = gb.group_wings(rows)
        self.assertEqual(wings, [{"angle": 30.7, "grid_ids": ["A", "B", "C"]}, {"angle": 45.0, "grid_ids": ["D"]},
                                 {"angle": 46.5, "grid_ids": ["F"]}, {"angle": 135.0, "grid_ids": ["E"]}])
        self.assertEqual([row.get("wing") for row in rows], [30.7, 30.7, 30.7, 45.0, 135.0, None, 46.5])
        self.assertEqual(len(gb.group_wings(rows, tolerance_deg=2.0)), 3)
        self.assertEqual(gb.group_wings(None), [])
        self.assertEqual(gb.group_wings([grid("x", orientation="diagonal")]), [])  # no angle to group by

    def test_wings_either_side_of_vertical_stay_apart(self):
        rows = [slanted("A", 74.0), slanted("B", 106.0)]
        self.assertEqual([wing["angle"] for wing in gb.group_wings(rows)], [74.0, 106.0])

    def test_which_wing_a_key_drives(self):
        rows = [slanted("A", 30.0), slanted("B", 31.6, across=10)]
        gb.group_wings(rows)
        upper = "wing:30.0:upper"
        cases = (
            ("its own wing only", [upper, "top"], None, {30.0: {"upper": upper}}),
            ("too far from any", ["wing:35.0:upper"], None, {}),
            ("within two degrees", ["wing:33.0:lower"], None, {31.6: {"lower": "wing:33.0:lower"}}),
            ("the nearer of two keys", ["wing:29.0:upper", upper], None, {30.0: {"upper": upper}}),
            ("one key for each role", [upper, "wing:30.0:lower"], None, {30.0: {"upper": upper, "lower": "wing:30.0:lower"}}),
            ("the wing named for this view", [upper], {"30.0": 31.6}, {31.6: {"upper": upper}}),
            ("a key that is not named", [upper], {}, {}),
            ("a named wing this view does not have", [upper], {"30.0": 30.4}, {}),
            ("a name that is no angle", [upper], {"30.0": "north"}, {}),
            ("no keys", None, None, {}))
        for why, keys, members, found in cases:
            with self.subTest(why):
                self.assertEqual(gb.wing_key_map(rows, keys, members), found)
        self.assertEqual((gb.WING_CLUSTER_DEG, gb.WING_MATCH_DEG, gb.WING_EXACT_DEG), (1.0, 2.0, 0.05))

    def test_the_wing_band_of_an_end(self):
        row = slanted("A", 30.0)
        gb.group_wings([row])
        found = {30.0: {"upper": "wing:30.0:upper"}}
        self.assertEqual(gb.wing_band_of(row, row["end1"], found), "wing:30.0:upper")
        self.assertIsNone(gb.wing_band_of(row, row["end0"], found))
        self.assertIsNone(gb.wing_band_of(row, row["end1"], {}))
        self.assertIsNone(gb.wing_band_of(grid("V"), row["end1"], found))


class AlignmentTargetTests(unittest.TestCase):
    @staticmethod
    def members(*specs):
        return [{"grid_id": i, "end": e, "p0": list(p0), "p1": list(p1)} for i, e, p0, p1 in specs]

    def assert_line(self, band, heights, line, moved):
        """Heads at these offsets outward from the edge; the rest of each grid runs inward."""
        normal = gb.BAND_NORMALS[band]
        members = self.members(*[
            (chr(65 + i), 1, (i * normal[1] - 100 * normal[0], i * normal[0] - 100 * normal[1]),
             (i * normal[1] + h * normal[0], i * normal[0] + h * normal[1])) for i, h in enumerate(heights)])
        got = gb.alignment_targets(band, members)
        self.assertAlmostEqual(got["line_offset"], line)
        self.assertEqual("".join(sorted(got["targets"])), moved)

    def test_the_line_is_where_most_heads_are(self):
        cases = (
            ("one outlier moves inward", (8, 8, 14), 8, "C"),
            ("one outlier moves outward", (8, 8, 5), 8, "C"),
            ("an equal vote goes outward", (8, 8, 5, 5), 8, "CD"),
            ("every head alone: the outermost", (5, 8, 6), 8, "AC"),
            ("within an inch is one line, at its outermost head", (8, 8 - 1 / 24, 5), 8, "BC"),
            ("past an inch is another", (8, 7.9, 7.9), 7.9, "A"),
            ("a drifting run is measured from its outermost head", (8, 7.95, 7.9, 7.85), 8, "BCD"))
        for band in gb.REGIONS:
            for why, heights, line, moved in cases:
                with self.subTest(why, band=band):
                    self.assert_line(band, heights, line, moved)

    def test_a_target_is_a_fraction_of_the_grid(self):
        members = self.members(("A", 1, (0, 0), (0, 10)), ("B", 1, (5, 2), (5, 8)), ("C", 0, (7, 3), (7, -1)))
        got = gb.alignment_targets("top", members, line=10.0)
        self.assertEqual(sorted(got["targets"]), ["B", "C"])
        self.assertAlmostEqual(got["targets"]["B"]["t"], 8.0 / 6.0)
        self.assertEqual(got["targets"]["C"]["end"], 0)
        self.assertAlmostEqual(3 + got["targets"]["C"]["t"] * -4, 10.0)
        self.assertEqual((got["line_offset"], got["skipped"]), (10.0, {}))

    def test_what_cannot_be_lined_up(self):
        for why, p0, p1, reason in (("along the line", (-10, 9), (10, 9), ALONG),
                                    ("14 degrees from it", (0, 0), unit(14), ALONG),
                                    ("no length", (1, 1), (1, 1), NO_LENGTH)):
            with self.subTest(why):
                got = gb.alignment_targets("top", self.members(("Z", 1, p0, p1)))
                self.assertEqual((got["targets"], got["skipped"]), ({}, {"Z": reason}))
        self.assertEqual(gb.alignment_targets("top", self.members(("Z", 1, (0, 0), unit(16))), line=3.0)["skipped"], {})
        self.assertEqual(gb.alignment_targets("left", []), {"line_offset": None, "targets": {}, "skipped": {}})


class WritePlanTests(unittest.TestCase):
    """Where apply puts the ends of one grid's 2D line; drawn and modes are the ends as scanned."""

    def test_table(self):
        top = [{"end": 1, "band": "top", "switched": False}]
        switched_top = [{"end": 1, "band": "top", "switched": True}]
        both = [{"end": 0, "band": "bottom", "switched": True}, {"end": 1, "band": "top", "switched": False}]
        cases = (
            # A 3D end that stays is written where it is drawn, not at its stale 2D value, and goes back to 3D.
            ("a fixed 3D end", (0, 40), (0, 44), top, [(0, 0), (0, 44)], ["model", "view"], {"top": 40},
             [-10.0, 0.0], [1], [0]),
            ("a fixed 2D end keeps its value", (0, -3), (0, 35), switched_top, [(0, -3), (0, 37)], ["view", "model"],
             {"top": 40}, [0.0, 43.0 / 38.0], [1], []),
            ("a switch that puts the head on the line is a move", (0, 0), (0, 40), switched_top, [(0, 0), (0, 37)],
             ["view", "model"], {"top": 40}, [0.0, 1.0], [1], []),
            ("a switched end that does not move goes back", (0, 0), (0, 44), both, [(0, 0), (0, 44)],
             ["model", "view"], {"top": 40, "bottom": 0}, [0.0, 40.0 / 44.0], [1], [0]),
            ("nothing moves", (0, 0), (0, 40), switched_top, [(0, 0), (0, 40)], ["view", "model"], {"top": 40},
             [0.0, 1.0], [], [1]),
            ("both ends move", (0, 0), (0, 10), both, [(0, 0), (0, 10)], ["view", "view"], {"top": 30, "bottom": -20},
             [2.0, 3.0], [0, 1], []),
            ("a wing", (0, 0), (30, 40), [{"end": 1, "band": gb.wing_key(53.1, "upper"), "switched": False}],
             [(0, 0), (30, 40)], ["view", "view"], {"wing:53.1:upper": 60}, None, [1], []))
        for why, p0, p1, ops, drawn, modes, lines, t, moved, revert in cases:
            with self.subTest(why):
                got = gb.grid_write_plan(p0, p1, ops, drawn, modes, lines)
                self.assertEqual((got["moved"], got["revert"]), (moved, revert), got)
                for a, b in zip(got["t"], t or []):
                    self.assertAlmostEqual(a, b)

    def test_refusals(self):
        top = [{"end": 1, "band": "top", "switched": False}]
        cases = (
            ("no length", (0, 1), (0, 1), top, {"top": 40}, NO_LENGTH),
            ("an end with no line to go to", (0, 0), (0, 10), [{"end": 1, "band": None, "switched": False}], {},
             "this head is not on an edge or a wing"),
            ("the preview planned none", (0, 0), (0, 10), top, {}, "the preview has no line for this head"),
            ("along the line", (-4, 9), (4, 9), top, {"top": 40}, ALONG),
            ("no length left", (0, 40), (0, 50), top, {"top": 40}, "the move would leave it with no length"),
            ("turned around", (0, 42), (0, 55), top, {"top": 40}, "the move would turn it around"))
        for why, p0, p1, ops, lines, reason in cases:
            with self.subTest(why):
                got = gb.grid_write_plan(p0, p1, ops, [p0, p1], ["view", "view"], lines)
                self.assertEqual(got, {"refused": reason})


class BubblePlanTests(unittest.TestCase):
    def test_edges_and_exceptions(self):
        hidden = [grid("A")]
        shown = [grid("A", end0=end("bottom", visible=True), end1=end("top", visible=True))]
        cases = (
            ("an edge turns its ends on", hidden, {"regions": {"top": True}}, [("A", 1, True)]),
            ("no change asked", hidden, {"regions": {"top": None}}, []),
            ("already so", shown, {"regions": {"top": True, "bottom": True}}, []),
            ("off", shown, {"regions": {"bottom": False}}, [("A", 0, False)]),
            ("the exception wins", hidden, {"regions": {"top": True}, "overrides": {"A": [None, False]}}, []),
            ("an exception alone", hidden, {"overrides": {"A": [True, None]}}, [("A", 0, True)]),
            ("a short exception", hidden, {"overrides": {"A": [1]}}, [("A", 0, True)]),
            ("a curved grid", [grid("A", linear=False)], {"regions": {"top": True}}, [("A", 1, True)]))
        for why, grids, request, want in cases:
            with self.subTest(why):
                got = plan(grids, **request)
                self.assertEqual(bubbles(got), want)
                self.assertEqual(got["skipped"], [])
                self.assertFalse(any(op["convert_2d"] or op["align_t"] is not None for op in got["ops"]))
        self.assertEqual(gb.build_apply_plan(None, None), {"ops": [], "skipped": [], "align_lines": {}, "band_stats": {}})

    def test_an_end_without_a_bubble_is_named_only_when_one_was_asked_for(self):
        rows = [grid("1", end1=end("top", bubble=False), name=u"Küche"), grid("2", end1=end("top", bubble=False), name="")]
        self.assertEqual(plan(rows, regions={"top": False})["skipped"], [])
        got = plan(rows, regions={"top": True})
        self.assertEqual(got["ops"], [])
        self.assertEqual(got["skipped"], [{"grid_id": "1", "name": u"Küche", "end": 1, "reason": NO_BUBBLE},
                                          {"grid_id": "2", "name": u"Grid 2", "end": 1, "reason": NO_BUBBLE}])

    def test_diagonals_answer_to_their_wing_and_not_to_edges(self):
        rows = [slanted("W1", 30.0), slanted("W2", 30.0, 10, reverse=True), slanted("Q", 45.0), grid("V")]
        self.assertEqual(bubbles(plan(rows, regions={"top": True})), [("V", 1, True)])
        self.assertEqual(rows[0]["wing"], 30.0)  # grouped on the way
        got = plan(rows, regions={"wing:30.0:upper": True})
        self.assertEqual(bubbles(got), [("W1", 1, True), ("W2", 0, True)])
        got = plan(rows, regions={"wing:31.2:lower": True}, overrides={"W1": [False, None], "Q": [None, True]})
        self.assertEqual(bubbles(got), [("Q", 1, True), ("W2", 1, True)])
        got = plan(rows, regions={"wing:30.0:upper": True}, wing_members={"30.0": 45.0})
        self.assertEqual(bubbles(got), [("Q", 1, True)])


class AlignmentPlanTests(unittest.TestCase):
    def test_only_a_moving_3d_head_switches_to_2d(self):
        rows = [grid("A", (0, 0), (0, 8), end1=end(extent="model")), grid("B", (5, 0), (5, 10), end1=end(extent="model")),
                grid("C", (9, 0), (9, 10)), grid("D", (12, 0), (12, 9))]
        got = plan(rows, align_bands=["top"], regions={"top": True})
        self.assertEqual([(op["grid_id"], op["convert_2d"], op["align_t"] is not None, op["band"]) for op in got["ops"]],
                         [("A", True, True, "top"), ("B", False, False, None), ("C", False, False, None),
                          ("D", False, True, "top")])
        self.assertAlmostEqual(moves(got)[("A", 1)], 10.0 / 8.0)
        self.assertEqual(got["band_stats"], {"top": {"members": 4, "targets": 2, "converting": 1, "skipped": 0}})
        self.assertEqual(got["align_lines"], {"top": 10.0})
        self.assertEqual(plan(rows, align_bands=["top"], convert_3d=False), plan(rows, align_bands=["top"]))

    def test_an_empty_edge_an_unknown_one_and_grids_that_do_not_take_part(self):
        rows = [grid("C", linear=False), slanted("D", 30.0)]
        got = plan(rows, align_bands=["top", "left", "sideways"], lines={"left": -3})
        self.assertEqual((got["ops"], got["skipped"]), ([], []))
        self.assertEqual(got["align_lines"], {"top": None, "left": -3.0})
        empty = {"members": 0, "targets": 0, "converting": 0, "skipped": 0}
        self.assertEqual(got["band_stats"], {"top": empty, "left": empty})

    def test_grids_that_cannot_take_part_are_named(self):
        rows = [grid("S", end0=end("top"), end1=end("top")), grid("N", geometry={}),
                grid("H", (-4, 9), (4, 9), name=u"Ä-4"), grid("Z", (1, 1), (1, 1))]
        got = plan(rows, align_bands=["top"])
        self.assertEqual(reasons(got), [("S", None, SAME_LINE), ("N", 1, UNMEASURED), ("H", None, ALONG),
                                        ("Z", None, NO_LENGTH)])
        self.assertEqual(got["skipped"][2]["name"], u"Ä-4")
        self.assertEqual(got["band_stats"]["top"], {"members": 2, "targets": 0, "converting": 0, "skipped": 4})

    def test_a_pinned_line_replaces_the_vote(self):
        rows = tops(("A", 0, 0, 40), ("B", 5, 0, 40), ("C", 10, -2, 44))
        self.assertEqual(sorted(moves(plan(rows, align_bands=["top"]))), [("C", 1)])
        got = plan(rows, align_bands=["top", "bottom"], lines={"top": "42"})
        self.assertEqual(sorted(moves(got)), [("A", 1), ("B", 1), ("C", 0), ("C", 1)])
        self.assertEqual(got["align_lines"], {"top": 42.0, "bottom": 0.0})
        for lines in ({}, {"top": None}, {"top": "high"}, {"top": []}):
            with self.subTest(lines=lines):
                self.assertEqual(plan(rows, align_bands=["top"], lines=lines), plan(rows, align_bands=["top"]))

    def test_the_guards_on_one_head(self):
        cases = (
            ("past the other end", (39.999, 50), "top", 39, None, CROSSES),
            ("on the other end", (0, 40), "top", 0, None, CROSSES),
            ("below the top, for a bottom head", (0, 10), "bottom", -12, None, CROSSES),
            ("too short", (39.999, 50), "top", 41, 4.0, TOO_SHORT),
            ("too short at the bottom", (0, 50), "bottom", -48, 4.0, TOO_SHORT),
            ("exactly long enough", (38, 50), "top", 42, 4.0, None),
            ("no limit given", (39.999, 50), "top", 41, None, None),
            ("lengthened, and still too short", (0, 1), "top", 2, 4.0, TOO_SHORT))
        for why, (low, high), edge, line, limit, reason in cases:
            with self.subTest(why):
                rows = [grid("X", (0, low), (0, high), end0=end("bottom", extent="model"), end1=end("top", extent="model"))]
                got = plan(rows, align_bands=[edge], lines={edge: line}, min_length=limit)
                index = 1 if edge == "top" else 0
                if reason is None:
                    self.assertEqual(sorted(moves(got)), [("X", index)])
                    self.assertEqual(got["skipped"], [])
                else:
                    self.assertEqual((got["ops"], reasons(got)), ([], [("X", index, reason)]))
                    self.assertEqual(got["band_stats"][edge], {"members": 1, "targets": 0, "converting": 0, "skipped": 1})
        self.assertEqual((gb.GUARD_CROSSES, gb.GUARD_TOO_SHORT), (CROSSES, TOO_SHORT))

    def test_the_guards_hold_on_a_voted_line(self):
        rows = tops(("A", 0, 0, 40), ("B", 5, 0, 40), ("X", 9, 41, 50))
        self.assertEqual(reasons(plan(rows, align_bands=["top"])), [("X", 1, CROSSES)])
        rows = tops(("A", 0, 0, 40), ("B", 5, 0, 40), ("X", 9, 39.999, 50))
        self.assertEqual(reasons(plan(rows, align_bands=["top"], min_length=0.5 / 12 * 96)), [("X", 1, TOO_SHORT)])

    def test_both_ends_of_one_grid_are_judged_by_where_both_end_up(self):
        # The line for a bottom head is an offset outward, so -20 is y = 20.
        cases = (
            ("both move inward", (0, 40), 30, -10, 4.0, {1: 30, 0: 10}, []),
            ("both move past where the grid is now", (0, 10), 30, -20, 4.0, {1: 30, 0: 20}, []),
            ("both move below where it is now", (50, 60), 30, -20, 4.0, {1: 30, 0: 20}, []),
            ("a stub each way, long enough together", (0, 1), 3, 2, 4.0, {1: 3, 0: -2}, []),
            ("they cross", (0, 40), 18, -22, None, {}, [(0, CROSSES), (1, CROSSES)]),
            ("they leave a stub", (0, 40), 21, -20, 4.0, {}, [(0, TOO_SHORT), (1, TOO_SHORT)]),
            # Only one head can be judged alone, so it moves and the other is named.
            ("the bottom line is past everything", (0, 40), 10, -45, None, {1: 10}, [(0, CROSSES)]),
            ("the top line is below everything", (0, 40), -5, -5, None, {0: 5}, [(1, CROSSES)]))
        for why, (low, high), top, bottom, limit, ends, skipped in cases:
            for reverse in (False, True):
                with self.subTest(why, reverse=reverse):
                    rows = [grid("A", (0, low), (0, high), end0=end("bottom", extent="model"),
                                 end1=end("top", extent="model"))]
                    if reverse:
                        rows = [grid("A", (0, high), (0, low), end0=end("top", extent="model"),
                                     end1=end("bottom", extent="model"))]
                    got = plan(rows, align_bands=["top", "bottom"], lines={"top": top, "bottom": bottom},
                               min_length=limit)
                    flip = (lambda i: 1 - i) if reverse else (lambda i: i)
                    geometry = rows[0]["geometry"]
                    at = dict((flip(i), geometry["p0"][1] + t * (geometry["p1"][1] - geometry["p0"][1]))
                              for (_, i), t in moves(got).items())
                    self.assertEqual({i: round(y, 9) for i, y in at.items()}, ends)
                    self.assertEqual(sorted((flip(i), r) for _, i, r in reasons(got)), skipped)
                    for edge, stats in got["band_stats"].items():
                        moved = sum(1 for op in got["ops"] if op["band"] == edge)
                        self.assertEqual((stats["targets"], stats["converting"], stats["targets"] + stats["skipped"]),
                                         (moved, moved, 1))

    def test_a_pair_that_cannot_move_keeps_its_bubble_changes(self):
        rows = [grid("A", (0, 0), (0, 40), end1=end(extent="model"))]
        got = plan(rows, align_bands=["top", "bottom"], lines={"top": 18, "bottom": -22}, regions={"top": True})
        self.assertEqual(got["ops"], [{"grid_id": "A", "end": 1, "bubble": True, "convert_2d": False,
                                       "align_t": None, "band": None}])

    def test_wings_are_lined_up_across_the_wing(self):
        rows = [slanted("W1", 30.0), slanted("W2", 30.0, 10, reverse=True), slanted("W3", 30.0, 20, stop=55, upper="model"),
                slanted("Q", 45.0, stop=40), grid("V")]
        got = plan(rows, align_bands=["wing:30.0:upper", "wing:30.0:lower", "top"])
        self.assertAlmostEqual(got["align_lines"]["wing:30.0:upper"], 50.0)
        self.assertEqual([(op["grid_id"], op["end"], op["convert_2d"], op["band"]) for op in got["ops"]],
                         [("W3", 1, True, "wing:30.0:upper")])
        self.assertAlmostEqual(moves(got)[("W3", 1)], 50.0 / 55.0)
        self.assertEqual([got["band_stats"][key]["members"] for key in ("wing:30.0:upper", "wing:30.0:lower", "top")],
                         [3, 3, 1])
        got = plan(rows, align_bands=["wing:30.0:upper"], lines={"wing:30.0:upper": 60.0})
        self.assertEqual(sorted(moves(got)), [("W1", 1), ("W2", 0), ("W3", 1)])
        got = plan(rows, align_bands=["wing:30.0:upper"], wing_members={})
        self.assertEqual((got["ops"], got["band_stats"]["wing:30.0:upper"]["members"]), ([], 0))
        short = [slanted("S", 30.0, start=49.5, stop=52)]
        got = plan(short, align_bands=["wing:30.0:upper"], lines={"wing:30.0:upper": 49.0}, min_length=1.0)
        self.assertEqual(reasons(got), [("S", 1, CROSSES)])


class PreviewMatchTests(unittest.TestCase):
    PLAN = {"ops": [{"grid_id": "A", "end": 1, "bubble": None, "convert_2d": True, "align_t": 1.1},
                    {"grid_id": "B", "end": 0, "bubble": True, "convert_2d": False, "align_t": None},
                    {"grid_id": "C", "end": 1, "bubble": False, "convert_2d": False, "align_t": 0.9}], "skipped": []}

    def test_only_the_heads_that_move_are_compared(self):
        self.assertEqual(gb.moving_set(self.PLAN), {("A", 1, True), ("C", 1, False)})
        self.assertEqual(gb.moving_set(None), set())
        cases = (
            ("the same, whatever the distances", [["A", 1, True], ["C", 1, False]], [], []),
            ("as JSON brings it back", [[u"A", 1.0, 1], ["C", "1", 0]], [], []),
            ("one more, one less", [["A", 1, True], ["D", 0, False]], [["C", 1, False]], [["D", 0, False]]),
            ("a changed switch is both", [["A", 1, False], ["C", 1, False]], [["A", 1, True]], [["A", 1, False]]),
            ("nothing was expected", None, [["A", 1, True], ["C", 1, False]], []))
        for why, expected, added, removed in cases:
            with self.subTest(why):
                self.assertEqual(gb.plan_changes(expected, self.PLAN), {"added": added, "removed": removed})

    def test_counts(self):
        ops = self.PLAN["ops"]
        self.assertEqual(gb.summarize_ops(ops, [{}]), {"changes": 3, "bubbles_shown": 1, "bubbles_hidden": 1,
                                                      "conversions": 1, "alignments": 2, "skipped": 1})
        empty = dict.fromkeys(("changes", "bubbles_shown", "bubbles_hidden", "conversions", "alignments", "skipped"), 0)
        self.assertEqual(gb.summarize_ops([], None), empty)
        self.assertEqual(gb.summarize_ops([dict(ops[1], bubble=None)], []), empty)


def point_at(p0, p1, t):
    return [p0[0] + t * (p1[0] - p0[0]), p0[1] + t * (p1[1] - p0[1])]


def along(point, p0, p1):
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    return ((point[0] - p0[0]) * dx + (point[1] - p0[1]) * dy) / (dx * dx + dy * dy)


def random_view(rng):
    """One view's scan rows: grids near both axes and two wings, drawn either way, with 2D and 3D ends."""
    rows = []
    far = rng.choice((0.0, 0.0, 10000.0))
    wing_angles = (rng.uniform(17, 72), rng.uniform(108, 163))
    for number in range(rng.randint(1, 14)):
        kind = rng.choice(("vertical", "horizontal", "wing", "wing"))
        if kind == "wing":
            angle = rng.choice(wing_angles) + rng.choice((0.0, 0.0, 0.3))
        else:
            angle = (90.0 if kind == "vertical" else 0.0) + rng.choice((0.0, 0.0, 14.9, -14.9, rng.uniform(-14, 14)))
        u = unit(angle)
        # Heads often share a spot along the grid, so that the vote has something to count.
        low = rng.choice((-40.0, -40.0, rng.uniform(-60, 30)))
        high = max(low + 0.5, rng.choice((40.0, 40.0, rng.uniform(-30, 60))))
        across = rng.uniform(-50, 50)
        points = [[far + s * u[0] - across * u[1], far + s * u[1] + across * u[0]] for s in (low, high)]
        if rng.random() < 0.5:
            points.reverse()
        classified = gb.classify_grid((points[1][0] - points[0][0], points[1][1] - points[0][1]), *points)
        ends = [end(classified["end%d_region" % i], bubble=rng.random() < 0.9, visible=rng.random() < 0.5,
                    extent=rng.choice(("view", "model"))) for i in (0, 1)]
        row = grid(str(number), points[0], points[1], ends[0], ends[1], orientation=classified["orientation"],
                   angle=round(gb.screen_angle((points[1][0] - points[0][0], points[1][1] - points[0][1])), 3))
        if row["orientation"] == "diagonal":
            row["end0"]["wing_role"], row["end1"]["wing_role"] = gb.wing_roles(*points)
        rows.append(row)
    return rows


def near_a_head(rng, rows, band):
    """A hand-placed line: on some end of some grid, or a little way off it."""
    point = rng.choice(rows)["geometry"][rng.choice(("p0", "p1"))]
    x, y = gb.band_normal(band)
    return point[0] * x + point[1] * y + rng.choice((0.0, rng.uniform(-30, 30)))


class GeneratedViewTests(unittest.TestCase):
    def test_a_plan_does_what_it_says(self):
        rng = random.Random(20261228)
        seen = {"moves": 0, "pairs": 0, "wing moves": 0, CROSSES: 0, TOO_SHORT: 0}
        for trial in range(1500):
            rows = random_view(rng)
            wings = gb.group_wings(rows)
            keys = [gb.wing_key(wing["angle"], role) for wing in wings for role in gb.WING_ROLES]
            bands = list(gb.REGIONS) + keys
            aligned = [band for band in bands if rng.random() < 0.7]
            scale = rng.choice((1, 48, 96, 500))
            limit = 0.5 / 12 * scale
            request = {"align_bands": aligned, "min_length": limit,
                       "lines": dict((band, near_a_head(rng, rows, band)) for band in aligned if rng.random() < 0.4),
                       "regions": dict((band, rng.choice((True, False, None))) for band in bands),
                       "wing_members": dict(("%.1f" % wing["angle"], wing["angle"]) for wing in wings)}
            if rng.random() < 0.5:
                del request["wing_members"]
            result = gb.build_apply_plan(rows, request)
            with self.subTest(trial=trial):
                self.check(rows, request, result, limit, seen)
        self.assertGreater(min(seen.values()), 100, seen)

    def check(self, rows, request, result, limit, seen):
        ops = dict(((op["grid_id"], op["end"]), op) for op in result["ops"])
        self.assertEqual(len(ops), len(result["ops"]))
        after = copy.deepcopy(rows)
        for row, new in zip(rows, after):
            p0, p1 = row["geometry"]["p0"], row["geometry"]["p1"]
            length = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            pair = [ops.get((row["grid_id"], i)) for i in (0, 1)]
            t = [0.0, 1.0]
            moving = [i for i in (0, 1) if pair[i] and pair[i]["align_t"] is not None]
            for i in moving:
                op = pair[i]
                t[i] = op["align_t"]
                head = point_at(p0, p1, t[i])
                normal = gb.band_normal(op["band"])
                self.assertAlmostEqual(head[0] * normal[0] + head[1] * normal[1], result["align_lines"][op["band"]],
                                       delta=1e-6)
                self.assertEqual(op["convert_2d"], row["end%d" % i]["extent"] == "model")
                new["geometry"]["p%d" % i] = head
                new["end%d" % i]["extent"] = "view"
                seen["moves"] += 1
                seen["wing moves"] += op["band"].startswith("wing:")
            if moving:
                # It keeps its direction, and is not left shorter than the limit.
                self.assertGreater((t[1] - t[0]) * length, 0)
                self.assertGreaterEqual((t[1] - t[0]) * length, limit - 1e-5)
                seen["pairs"] += len(moving) == 2
                self.check_write(row, [(i, pair[i]) for i in moving], result, moving, t)
            for i in (0, 1):
                state, op = row["end%d" % i], pair[i]
                if op and op["bubble"] is not None:
                    self.assertTrue(state["has_bubble"])
                    self.assertNotEqual(state["visible"], op["bubble"])
                    new["end%d" % i]["visible"] = op["bubble"]
                if op and op["align_t"] is None:
                    self.assertEqual((op["convert_2d"], op["band"]), (False, None))
        for band, stats in result["band_stats"].items():
            moved = [op for op in result["ops"] if op["band"] == band]
            self.assertEqual((stats["targets"], stats["converting"]),
                             (len(moved), sum(op["convert_2d"] for op in moved)))
            self.assertGreaterEqual(stats["members"], stats["targets"])
        for item in result["skipped"]:
            if item["reason"] in seen:
                seen[item["reason"]] += 1
        # Once applied, the same request on the same lines has nothing left to do: one Apply is enough.
        pinned = dict((band, line) for band, line in result["align_lines"].items() if line is not None)
        again = gb.build_apply_plan(after, dict(request, lines=dict(request["lines"], **pinned)))
        self.assertEqual(again["ops"], [])

    def check_write(self, row, moving_ops, result, moving, t):
        """Apply's write for this grid agrees with the plan, also when a 3D end has a stale 2D value."""
        p0, p1 = row["geometry"]["p0"], row["geometry"]["p1"]
        stored = [point_at(p0, p1, i + (0.25 * (2 * i - 1) if row["end%d" % i]["extent"] == "model" and i not in moving
                                        else 0.0)) for i in (0, 1)]
        got = gb.grid_write_plan(
            stored[0], stored[1],
            [{"end": i, "band": op["band"], "switched": op["convert_2d"]} for i, op in moving_ops],
            [p0, p1], [row["end0"]["extent"], row["end1"]["extent"]], result["align_lines"])
        self.assertNotIn("refused", got)
        self.assertEqual(got["moved"], moving)
        self.assertEqual(got["revert"],
                         [i for i in (0, 1) if i not in moving and row["end%d" % i]["extent"] == "model"])
        for i in (0, 1):
            self.assertAlmostEqual(along(point_at(stored[0], stored[1], got["t"][i]), p0, p1), t[i], delta=1e-6)


# One view with everything in it, run here and on pyRevit's engines.
SCENARIO = u"""
def scenario(gb):
    def row(grid_id, name, p0, p1, extents):
        direction = (p1[0] - p0[0], p1[1] - p0[1])
        found = gb.classify_grid(direction, p0, p1)
        ends = [{"region": found["end%d_region" % i], "has_bubble": i == 0 or grid_id != "1", "visible": False,
                 "extent": extents[i]} for i in (0, 1)]
        out = {"grid_id": grid_id, "name": name, "orientation": found["orientation"], "linear": True,
               "angle": round(gb.screen_angle(direction), 3), "end0": ends[0], "end1": ends[1],
               "geometry": {"p0": p0, "p1": p1}}
        if found["orientation"] == "diagonal":
            ends[0]["wing_role"], ends[1]["wing_role"] = gb.wing_roles(p0, p1)
        return out

    rows = [row("1", u"K\\u00fcche", [0, 0], [0, 40], ("view", "view")),
            row("2", u"", [10, 40], [10, 0], ("model", "view")),
            row("3", u"C", [20, 0], [20, 44], ("view", "model")),
            row("4", u"D", [-10, 9], [30, 9], ("view", "view")),
            row("5", u"E", [100.0, 0.0], [143.30127, 25.0], ("view", "view")),
            row("6", u"F", [138.30127, 33.660254], [95.0, 8.660254], ("view", "model")),
            row("7", u"G", [90.0, 17.320508], [142.0, 47.342], ("view", "model"))]
    wings = gb.group_wings(rows)
    keys = [gb.wing_key(wing["angle"], role) for wing in wings for role in gb.WING_ROLES]
    request = {"regions": dict((key, True) for key in keys + ["top"]), "align_bands": ["top", "bottom"] + keys,
               "lines": {"bottom": -5}, "min_length": 4.0,
               "wing_members": dict(("%.1f" % wing["angle"], wing["angle"]) for wing in wings)}
    plan = gb.build_apply_plan(rows, request)
    movers = sorted(list(item) for item in gb.moving_set(plan))
    write = gb.grid_write_plan([20, 0], [20, 44], [{"end": 1, "band": "top", "switched": True}],
                               [[20, 0], [20, 44]], ["view", "model"], plan["align_lines"])

    def rounded(value):
        if isinstance(value, float):
            return round(value, 6)
        if isinstance(value, dict):
            return dict((key, rounded(item)) for key, item in value.items())
        if isinstance(value, (list, tuple)):
            return [rounded(item) for item in value]
        return value

    plan["skipped"].sort(key=lambda item: (item["grid_id"], item["reason"], str(item["end"])))
    return rounded({"wings": wings, "plan": plan, "movers": movers, "write": write,
                    "changes": gb.plan_changes(movers[1:], plan),
                    "counts": gb.summarize_ops(plan["ops"], plan["skipped"])})
"""

ENGINE_SCRIPT = u"""# -*- coding: utf-8 -*-
import json
import sys
import traceback

sys.path.append(json.loads({data}))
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
{scenario}
    result["run"] = scenario(__import__("bimxbert_bubbles_rules"))
except Exception:
    result["error"] = traceback.format_exc()
print("{marker}" + json.dumps(plain(result)))
"""


class IronPythonTests(unittest.TestCase):
    def test_the_module_runs_on_pyrevits_engines(self):
        RENDERED.decode("ascii")
        namespace = {}
        exec(SCENARIO, namespace)
        here = json.loads(json.dumps(namespace["scenario"](gb)))
        self.assertEqual(here["changes"]["added"], here["movers"][:1])
        self.assertGreaterEqual(len(here["movers"]), 3)
        self.assertEqual(len(here["wings"]), 1)
        self.assertIn(u"Küche", [item["name"] for item in here["plan"]["skipped"]])
        for runtime in (ironpython.NETFX, ironpython.NETCORE):
            with self.subTest(runtime=runtime):
                available, reason = ironpython.engine_available(runtime)
                if not available:
                    self.skipTest(reason)
                with tempfile.TemporaryDirectory(prefix="formwork-bubbles-ipy-") as folder:
                    (Path(folder) / (NAME + ".py")).write_bytes(RENDERED)
                    script = ENGINE_SCRIPT.format(
                        data=repr(json.dumps(folder)), marker=ironpython.RESULT_MARKER,
                        scenario="\n".join("    " + line for line in SCENARIO.strip().splitlines()))
                    done = ironpython.run_script(script, runtime, timeout=90)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                marker = ironpython.RESULT_MARKER
                sent = next(text[len(marker):] for text in done.stdout.splitlines() if text.startswith(marker))
                ran = json.loads(html.unescape(sent))
                self.assertNotIn("error", ran, ran.get("error"))
                self.assertEqual(ran["run"], here)


if __name__ == "__main__":
    unittest.main()
