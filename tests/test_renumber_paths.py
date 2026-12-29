"""Renumber Along Path's geometry, without Revit: joining drawn curves into paths, deciding which viewports
a path numbers, and laying viewports out. Also the four modules on pyRevit's IronPython engines. Adapted from
the source tool's tests."""

from __future__ import annotations

import html
import json
import math
from pathlib import Path
import tempfile
import types
import unittest

from formwork_engine.adapters.renumber_along_path import TOOL
from formwork_engine.adapters.tool_port import render_tool
from tests.support import ironpython
from tests.test_tool_ports import profile

MODULES = ("categories", "layout", "paths", "rooms")
RENDERED = {f.path.rsplit("/", 1)[-1]: f.content
            for f in render_tool(profile("bimxbert"), TOOL).files if f.path.endswith(".py")}


def load(name):
    filename = "bimxbert_renumber_{}.py".format(name)
    module = types.ModuleType(filename[:-3])
    exec(compile(RENDERED[filename], filename, "exec"), module.__dict__)
    return module


layout, paths = load("layout"), load("paths")

INCH = 1.0 / 12.0


def at(x, y):
    """A sheet point given in inches."""
    return (x * INCH, y * INCH)


def vbox(key, left, bottom, right, top):
    """A viewport box given in inches."""
    return (key, (left * INCH, bottom * INCH, right * INCH, top * INCH))


def crossing(*corners):
    return {"kind": "crossings", "points": [at(*corner) for corner in corners]}


def spline(*points):
    return {"kind": "waypoints", "points": [at(*p) for p in points]}


# Three 4" x 3" viewports in a row, 2" apart.
ROW = [vbox("A", 0, 0, 4, 3), vbox("B", 6, 0, 10, 3), vbox("C", 12, 0, 16, 3)]
LABELS = {"A": "Detail 1: Plan", "B": "Detail 2: Section", "PLAN": "Detail 3: Level 1", "DETAIL": "Detail 4: Stair"}


def match(runs, boxes=ROW):
    return paths.match_runs_to_viewports(runs, boxes)


def keys(result):
    return [[hit["key"] for hit in run] for run in result["runs"]]


def segments(*ends):
    return [{"id": i + 1, "start": start, "end": end} for i, (start, end) in enumerate(ends)]


def walked(chains):
    return [[(link["id"], link["reversed"]) for link in chain] for chain in chains]


class SortTests(unittest.TestCase):
    def test_records_go_by_station_then_distance_then_id(self):
        records = [{"id": 3, "station": 1.0}, {"id": 2, "station": 0.5, "distance": 0.2},
                   {"id": 1, "station": 0.5, "distance": 0.2}, {"id": 4, "station": 0.5, "distance": 0.1}]
        self.assertEqual([r["id"] for r in paths.sort_records(records)], [4, 1, 2, 3])
        self.assertEqual([r["id"] for r in paths.sort_records(records, reverse=True)], [3, 2, 1, 4])

    def test_neighbors_at_nearly_the_same_station_are_flagged(self):
        records = [{"id": 1, "station": 0.5}, {"id": 2, "station": 0.500001}, {"id": 3, "station": 0.6}]
        self.assertEqual([(a["id"], b["id"]) for a, b in paths.ambiguous_neighbors(records)], [(1, 2)])

    def test_the_nearest_segment_wins_and_a_tie_goes_to_the_earlier_one(self):
        candidates = [{"segment": 2, "distance": 0.5}, {"segment": 1, "distance": 0.1}, {"segment": 0, "distance": 0.1}]
        self.assertEqual(paths.best_chain_projection(candidates)["segment"], 0)
        self.assertIsNone(paths.best_chain_projection([]))
        self.assertLess(paths.chain_station(2, 0.99), paths.chain_station(3, 0.01))


class ChainTests(unittest.TestCase):
    def test_curves_join_end_to_end_in_the_direction_first_picked(self):
        cases = (
            ("one curve", segments(((0, 0), (1, 0))), [[(1, False)]]),
            ("drawn in order", segments(((0, 0), (1, 0)), ((1, 0), (2, 0)), ((2, 0), (3, 0))),
             [[(1, False), (2, False), (3, False)]]),
            ("one drawn backwards", segments(((0, 0), (1, 0)), ((2, 0), (1, 0))), [[(1, False), (2, True)]]),
            ("the first pick sets the direction", segments(((1, 0), (0, 0)), ((1, 0), (2, 0))),
             [[(2, True), (1, False)]]),
            ("picked out of order", segments(((2, 0), (3, 0)), ((0, 0), (1, 0)), ((1, 0), (2, 0))),
             [[(2, False), (3, False), (1, False)]]),
            ("apart, so two paths", segments(((0, 0), (1, 0)), ((1, 0), (2, 0)), ((50, 0), (51, 0))),
             [[(1, False), (2, False)], [(3, False)]]),
            ("a snapping gap is closed", segments(((0, 0), (1, 0)), ((1 + 1e-9, 1e-10), (2, 0))),
             [[(1, False), (2, False)]]),
        )
        for why, curves, expected in cases:
            with self.subTest(why):
                chains, problems = paths.build_chains(curves)
                self.assertEqual((walked(chains), problems), (expected, []))
        chains, _ = paths.build_chains(segments(((0, 0), (1, 0)), ((1.5, 0), (2, 0))), tolerance=0.001)
        self.assertEqual(len(chains), 2)
        self.assertEqual(paths.build_chains([]), ([], []))

    def test_a_shape_with_no_single_route_is_refused_by_name(self):
        cases = (
            ("fork", segments(((0, 0), (1, 0)), ((1, 0), (2, 0)), ((1, 0), (1, 1))),
             "3 selected curves branch at a shared point. A path has to be one unbroken line, "
             "so split the selection or delete the branch."),
            ("loop", segments(((0, 0), (1, 0)), ((1, 0), (1, 1)), ((1, 1), (0, 0))),
             "3 selected curves make a closed loop, so there is no clear start. Use an open path."),
            ("one closed curve", segments(((0, 0), (0, 0))),
             "Curve 1 is a closed loop, so it has no clear start. Use an open path."),
            ("figure 8", segments(((0, 0), (1, 1)), ((1, 1), (0, 2)), ((0, 2), (0, 0)),
                                  ((1, 1), (2, 0)), ((2, 0), (2, 2)), ((2, 2), (1, 1))),
             "6 selected curves make a figure 8, so there is no clear start or way through. "
             "Draw an open path that does not cross itself."),
            ("crosses itself", segments(((0, 0), (1, 1)), ((1, 1), (2, 2)), ((2, 2), (2, 0)),
                                        ((2, 0), (1, 1)), ((1, 1), (0, 2))),
             "5 selected curves make a path that crosses itself at a corner, so the way through is unclear. "
             "Redraw it or split it into two paths."),
        )
        for why, curves, message in cases:
            with self.subTest(why):
                self.assertEqual(paths.build_chains(curves), ([], [message]))

    def test_one_bad_path_does_not_sink_a_good_one(self):
        chains, problems = paths.build_chains(segments(
            ((0, 0), (1, 0)), ((50, 0), (51, 0)), ((51, 0), (52, 0)), ((51, 0), (51, 1))))
        self.assertEqual((walked(chains), len(problems)), ([[(1, False)]], 1))

    def test_a_paths_corners_read_in_walking_order(self):
        corners = paths.chain_vertices([{"start": (0, 0), "end": (1, 0), "reversed": False},
                                        {"start": (2, 0), "end": (1, 0), "reversed": True}])
        self.assertEqual(corners, [(0, 0), (1, 0), (2, 0)])
        self.assertEqual(paths.chain_vertices([{"start": (3, 1), "end": (4, 1)}]), [(3, 1), (4, 1)])
        self.assertEqual(paths.chain_vertices([]), [])


class ViewportTests(unittest.TestCase):
    def test_the_first_point_in_a_viewport_decides_its_place(self):
        result = match([spline((1, 1), (3, 2), (8, 1), (2, 2), (14, 1))])
        self.assertEqual(keys(result), [["A", "B", "C"]])
        self.assertEqual([hit["waypoint"] for hit in result["runs"][0]], [1, 3, 5])
        self.assertEqual((result["shared"], result["unresolved"], result["steering_count"]), ([], [], 0))

    def test_a_point_within_a_quarter_inch_picks_the_viewport_and_farther_only_steers(self):
        result = match([spline((4.2, 1), (4.3, 1), (8, 1))])
        self.assertEqual((keys(result), result["steering_count"]), ([["A", "B"]], 1))
        self.assertEqual([hit["waypoint"] for hit in result["runs"][0]], [1, 3])

    def test_being_inside_one_viewport_beats_being_near_another(self):
        tight = [vbox("A", 0, 0, 4, 3), vbox("B", 4.1, 0, 8, 3)]
        result = match([spline((3.95, 1), (6, 1))], tight)
        self.assertEqual((keys(result), result["unresolved"]), ([["A", "B"]], []))

    def test_a_point_between_two_close_viewports_picks_neither_and_says_so(self):
        gap = [vbox("A", 0, 0, 4, 3), vbox("B", 4.25, 0, 8, 3), vbox("C", 12, 0, 16, 3)]
        result = match([spline((4.125, 1), (14, 1))], gap)
        self.assertEqual(keys(result), [["C"]])
        self.assertEqual(result["unresolved"], [{"keys": ["A", "B"], "near": [], "reason": "gap", "runs": [1]}])
        self.assertEqual(result["empty_runs"], [])

    def test_a_line_numbers_what_it_crosses_in_the_order_it_was_drawn(self):
        self.assertEqual(keys(match([crossing((1, 1.5), (15, 1.5))])), [["A", "B", "C"]])
        self.assertEqual(keys(match([crossing((15, 1.5), (1, 1.5))])), [["C", "B", "A"]])
        zigzag = match([crossing((2, 1.5), (8, 1.5), (8, 2.5), (2, 2.5), (2, 5), (14, 5), (14, 1.5))])
        self.assertEqual(keys(zigzag), [["A", "B", "C"]])
        self.assertEqual([hit["waypoint"] for hit in zigzag["runs"][0]], [1, 2, 3])

    def test_a_line_that_only_passes_a_viewport_does_not_cross_it(self):
        for height, expected in ((2.99, ["A", "B", "C"]), (3.0, ["A", "C"]), (3.1, ["A", "C"])):
            with self.subTest(height=height):
                result = match([crossing((2, 1.5), (5, 1.5), (5, height), (11, height), (11, 1.5), (14, 1.5))],
                               [vbox("A", 0, 0, 4, 3), vbox("B", 6, 0, 10, 3), vbox("C", 12, 0, 16, 3)])
                self.assertEqual((keys(result), result["unresolved"]), ([expected], []))

    def test_a_viewport_whose_edge_a_line_only_touches_is_not_crossed(self):
        boxes = [vbox("A", 0, 0, 1, 1), vbox("B", 1.5, 0.5, 2.5, 1.5), vbox("C", 3, 0, 4, 1)]
        self.assertEqual(keys(match([crossing((-1, 0.5), (5, 0.5))], boxes)), [["A", "C"]])

    def test_no_corner_is_too_small_to_be_crossed(self):
        for reach in (0.001, 100.0):
            self.assertEqual(keys(match([crossing((-reach, 2.999 - reach), (0.0005 + reach, 2.9995 + reach))],
                                        [vbox("A", 0, 0, 4, 3)])), [["A"]], reach)

    def test_a_path_that_comes_back_numbers_a_viewport_where_it_first_reached_it(self):
        there_and_back = crossing((2, 1), (8, 1), (8, 2), (2, 2), (2, 5), (14, 5), (14, 1))
        self.assertEqual(keys(match([there_and_back])), [["A", "B", "C"]])

    def test_viewports_a_line_cannot_tell_apart_are_skipped_and_reported_once(self):
        stacked = [vbox("TOP", 0, 3.4, 4, 6.4), vbox("BOT", 0, 0, 4, 3), vbox("RIGHT", 8, 0, 12, 6.4)]
        nested = [vbox("PLAN", 0, 0, 12, 8), vbox("DETAIL", 4, 3, 7, 5)]
        overlapping = [vbox("A", 0, 0, 6, 3), vbox("B", 4, 0, 10, 3)]
        cases = (
            ("narrow gutter", stacked, spline((0.5, 3.2), (10, 3.2)), ["RIGHT"],
             {"keys": ["TOP", "BOT"], "near": [], "reason": "gap", "runs": [1]}),
            ("one inside another", nested, crossing((-2, 4), (14, 4)), ["PLAN"],
             {"keys": ["DETAIL"], "near": ["PLAN"], "reason": "overlap", "runs": [1]}),
            ("overlapping", overlapping, crossing((5, -1), (5, 4)), [],
             {"keys": ["A", "B"], "near": [], "reason": "overlap", "runs": [1]}),
        )
        for why, boxes, run, numbered, entry in cases:
            with self.subTest(why):
                result = match([run], boxes)
                self.assertEqual((keys(result), result["unresolved"], result["empty_runs"]), ([numbered], [entry], []))

    def test_a_viewport_numbered_anyway_is_not_reported(self):
        gap = [vbox("A", 0, 0, 4, 3), vbox("B", 4.25, 0, 8, 3)]
        result = match([crossing((1, 1.5), (7, 1.5))], gap)
        self.assertEqual((keys(result), result["unresolved"]), ([["A", "B"]], []))

    def test_the_first_path_keeps_a_viewport_two_paths_reach(self):
        result = match([crossing((2, 1.5), (8, 1.5)), crossing((8, 1.5), (14, 1.5))])
        self.assertEqual(keys(result), [["A", "B"], ["C"]])
        self.assertEqual([hit["waypoint"] for hit in result["runs"][1]], [1])
        self.assertEqual(result["shared"], [{"key": "B", "runs": [1, 2]}])
        three = match([spline((8, 1), (8, 2)), spline((8, 1), (1, 1)), spline((14, 1), (9, 2))])
        self.assertEqual(three["shared"], [{"key": "B", "runs": [1, 2, 3]}])

    def test_only_a_path_that_came_near_nothing_is_empty(self):
        result = match([crossing((2, 1.5), (8, 1.5)), spline((8, 2), (8, 9)), crossing((0, 9), (16, 9))])
        self.assertEqual((keys(result), result["empty_runs"]), ([["A", "B"], [], []], [3]))


class NearestTests(unittest.TestCase):
    def test_the_nearest_place_on_a_line_and_how_far_along_it_is(self):
        bend = [(0, 0), (10, 0), (10, 10)]
        for point, expected in (((2, 3), (3, 0.1)), ((13, 5), (3, 0.75)), ((-4, -3), (5, 0)), ((12, -1), (math.sqrt(5), 0.5))):
            found = paths.nearest_on(point, bend)
            self.assertAlmostEqual(found[0], expected[0])
            self.assertAlmostEqual(found[1], expected[1])
        self.assertEqual(paths.nearest_on((3, 4), [(0, 0), (0, 0)]), (5, 0))

    def test_the_center_of_an_arc_is_nowhere_along_it_and_an_ellipses_focus_is(self):
        turns = [math.pi * index / 200 for index in range(201)]
        distance, place = paths.nearest_on((0, 0), [(4 * math.cos(turn), 4 * math.sin(turn)) for turn in turns])
        self.assertAlmostEqual(distance, 4, places=3)
        self.assertIsNone(place)
        distance, place = paths.nearest_on((4, 0), [(-5 * math.cos(turn), 3 * math.sin(turn)) for turn in turns])
        self.assertAlmostEqual(distance, 1, places=3)
        self.assertAlmostEqual(place, 1, places=1)


class MessageTests(unittest.TestCase):
    def test_the_messages_name_the_viewports_and_paths(self):
        findings = {"shared": [{"key": "B", "runs": [1, 2]}], "unresolved": [
            {"keys": ["A", "B"], "near": [], "reason": "gap", "runs": [2]},
            {"keys": ["DETAIL"], "near": ["PLAN"], "reason": "overlap", "runs": [1, 2, 3]},
            {"keys": ["DETAIL"], "near": [], "reason": "gap", "runs": [1]}]}
        self.assertEqual(paths.path_findings_messages(findings, LABELS), [
            "Detail 2: Section is reached by paths 1 and 2; it is numbered with path 1.",
            "Detail 1: Plan and Detail 2: Section were skipped because path 2 runs between Detail 1: Plan and "
            "Detail 2: Section, close to each, so it is unclear which one is meant.",
            "Detail 4: Stair was skipped because it overlaps Detail 3: Level 1 on the sheet, so paths 1, 2, and 3 "
            "cannot tell them apart.",
            "Detail 4: Stair was skipped because path 1 runs between Detail 4: Stair and another viewport, close to "
            "each, so it is unclear which one is meant."])
        self.assertEqual(paths.path_findings_messages({"shared": [], "unresolved": []}, {}), [])

    def test_a_viewport_without_a_label_is_named_by_its_key(self):
        messages = paths.path_findings_messages({"shared": [{"key": 2500080, "runs": [1, 3]}]}, {})
        self.assertTrue(messages[0].startswith("2500080 is reached"), messages)
        named = paths.path_findings_messages({"shared": [{"key": 7, "runs": [1, 2]}]}, {7: u"Möbel"})
        self.assertTrue(named[0].startswith(u"Möbel is reached"), named)

    def test_a_viewport_left_over_from_an_overlap_is_said_to_overlap_another(self):
        # B overlaps both neighbors. A and B are reported together, which leaves C on its own.
        boxes = [("A", (0, 0, 6, 3)), ("B", (4, 0, 10, 3)), ("C", (8, 0, 14, 3))]
        result = match([{"kind": "waypoints", "points": [(5, 1), (9, 1)]}], boxes)
        self.assertEqual(paths.path_findings_messages(result, {})[1],
                         "C was skipped because it overlaps another viewport on the sheet, so path 1 cannot tell "
                         "them apart.")


class RuleTests(unittest.TestCase):
    def test_only_splines_open_on_their_points(self):
        for kinds, rule in ((["waypoints"], "points"), (["waypoints", "waypoints"], "points"),
                            (["crossings"], "crossings"), (["waypoints", "crossings"], "crossings"),
                            (["crossings", "waypoints"], "crossings"), ([], "crossings")):
            with self.subTest(kinds=kinds):
                self.assertEqual(paths.default_waypoint_rule(kinds), rule)

    def test_the_choice_of_rule_is_offered_for_any_path(self):
        for kinds in (["waypoints"], ["crossings"], ["waypoints", "crossings"]):
            with self.subTest(kinds=kinds):
                self.assertTrue(paths.rule_is_choosable(kinds))
        self.assertFalse(paths.rule_is_choosable([]))

    def test_corners_number_in_click_order_and_crossings_in_line_order(self):
        # A zigzag with corners in A, then C, then B, whose first stretch passes over B.
        corners = paths.chain_vertices([{"start": at(2, 1.5), "end": at(14, 1.5)},
                                        {"start": at(14, 1.5), "end": at(8, 1.5)}])
        self.assertEqual(keys(match([{"kind": "waypoints", "points": corners}])), [["A", "C", "B"]])
        self.assertEqual(keys(match([crossing((2, 1.5), (14, 1.5), (8, 1.5))])), [["A", "B", "C"]])


ZONE = {"min_x": 0.0, "min_y": 0.0, "max_x": 10.0, "max_y": 6.0}


def item(width=4.0, height=2.0, **extra):
    out = {"width": width, "height": height, "left": -width / 2.0, "bottom": -height / 2.0}
    out.update(extra)
    return out


def pack(items, direction="ltr", spacing="fixed", gap=0.0, start_corner=None):
    return layout.pack_rectangles(items, ZONE, direction, spacing, gap, start_corner)


def rects(result):
    return [p["rect"] for p in result["placements"]]


class LayoutTests(unittest.TestCase):
    def test_each_direction_places_the_second_viewport_that_way(self):
        for direction, edge, sign in (("ltr", "min_x", 1), ("rtl", "min_x", -1), ("ttb", "min_y", -1), ("btt", "min_y", 1)):
            with self.subTest(direction=direction):
                first, second = rects(pack([item(3.0), item(3.0)], direction, "fit"))
                self.assertGreater((second[edge] - first[edge]) * sign, 0)

    def test_the_first_viewport_sits_in_the_start_corner(self):
        for direction, corner, edges in (("ltr", "tl", {"min_x": 0.0, "max_y": 6.0}),
                                         ("rtl", "br", {"max_x": 10.0, "min_y": 0.0}),
                                         ("ttb", "tr", {"max_x": 10.0, "max_y": 6.0}),
                                         ("btt", "br", {"max_x": 10.0, "min_y": 0.0})):
            for spacing in ("fixed", "fit"):
                with self.subTest(direction=direction, spacing=spacing):
                    rect = rects(pack([item(3.0)], direction, spacing, 0.5, corner))[0]
                    self.assertEqual({edge: rect[edge] for edge in edges}, edges)

    def test_a_full_row_wraps_away_from_the_start_corner(self):
        result = pack([item(), item(3.0), item()], gap=1.0)
        first, second, third = rects(result)
        self.assertEqual(result["shelf_count"], 2)
        self.assertEqual(second["min_x"] - first["max_x"], 1.0)
        self.assertLess(third["max_y"], first["max_y"])
        up = rects(pack([item(), item(), item()], gap=1.0, start_corner="bl"))
        self.assertGreater(up[2]["min_y"], up[0]["min_y"])
        left = rects(pack([item(2.0, 3.0)] * 3, "ttb", gap=1.0, start_corner="tr"))
        self.assertLess(left[2]["max_x"], left[0]["max_x"])

    def test_fit_spreads_viewports_from_edge_to_edge(self):
        result = pack([item(2.0), item(2.0), item(2.0)], spacing="fit")
        self.assertEqual([r["min_x"] for r in rects(result)], [0.0, 4.0, 8.0])
        self.assertEqual((result["horizontal"], result["start_corner"]), (True, "tl"))

    def test_the_center_allows_for_an_off_center_view_title(self):
        placement = pack([item(left=-1.0, bottom=-0.25, label="Stair")])["placements"][0]
        self.assertEqual((placement["center_x"], placement["center_y"]),
                         (placement["rect"]["min_x"] + 1.0, placement["rect"]["min_y"] + 0.25))
        self.assertEqual((placement["label"], placement["source_index"], placement["shelf"]), ("Stair", 0, 1))

    def test_a_layout_that_cannot_work_is_refused(self):
        flat = dict(ZONE, max_y=0.0)
        for why, items, zone, direction, spacing, gap, corner in (
                ("too wide", [item(11.0)], ZONE, "ltr", "fixed", 0.0, None),
                ("too many rows", [item(10.0, 4.0)] * 2, ZONE, "ltr", "fit", 0.0, None),
                ("spacing too wide", [item(10.0)] * 3, ZONE, "ltr", "fixed", 1.0, None),
                ("unknown direction", [item()], ZONE, "up", "fit", 0.0, None),
                ("wrong corner", [item()], ZONE, "ltr", "fit", 0.0, "br"),
                ("unknown spacing", [item()], ZONE, "ltr", "even", 0.0, None),
                ("negative spacing", [item()], ZONE, "ltr", "fixed", -1.0, None),
                ("no height", [item()], flat, "ltr", "fit", 0.0, None)):
            with self.subTest(why), self.assertRaises(ValueError):
                layout.pack_rectangles(items, zone, direction, spacing, gap, corner)

    def test_a_picked_point_snaps_to_a_corner_its_direction_allows(self):
        self.assertEqual(layout.nearest_start_corner(ZONE, "ltr", {"x": 0.1, "y": 0.2}), "bl")
        self.assertEqual(layout.nearest_start_corner(ZONE, "ttb", {"x": 9.8, "y": 0.1}), "tr")
        with self.assertRaises(ValueError):
            layout.nearest_start_corner(ZONE, "up", {"x": 0, "y": 0})
        with self.assertRaises(ValueError):
            layout.corner_point(ZONE, "middle")
        self.assertEqual(layout.default_start_corner("btt"), "bl")

    def test_the_inset_shrinks_every_edge_but_not_to_nothing(self):
        self.assertEqual(layout.inset_rectangle(ZONE, 0.5), {"min_x": 0.5, "min_y": 0.5, "max_x": 9.5, "max_y": 5.5})
        for inset in (3.0, -0.1):
            with self.subTest(inset=inset), self.assertRaises(ValueError):
                layout.inset_rectangle(ZONE, inset)

    def test_a_collision_names_both_sides_and_touching_is_not_one(self):
        square = {"min_x": 1.0, "min_y": 1.0, "max_x": 3.0, "max_y": 3.0}
        other = {"min_x": 2.0, "min_y": 2.0, "max_x": 4.0, "max_y": 4.0}
        self.assertEqual(layout.find_collisions([{"label": "Viewport A", "rect": square}],
                                                [{"label": "Schedule", "rect": other}]),
                         [{"item": "Viewport A", "obstacle": "Schedule"}])
        self.assertEqual(layout.find_collisions([{"rect": square}], [{"rect": other}]),
                         [{"item": "Viewport", "obstacle": "sheet item"}])
        self.assertFalse(layout.rectangles_overlap(square, dict(other, min_x=3.0, max_x=5.0)))
        self.assertEqual(layout.find_collisions([{"rect": square}], None), [])
        self.assertEqual(layout.union_rectangles([square, None, other]),
                         {"min_x": 1.0, "min_y": 1.0, "max_x": 4.0, "max_y": 4.0})
        self.assertIsNone(layout.union_rectangles([None]))

    def test_detail_numbers_sort_as_people_read_them_with_blanks_last(self):
        values = ["A10", "", "10", "a2", "2", None]
        self.assertEqual(sorted(values, key=layout.natural_value_key), ["2", "10", "a2", "A10", "", None])
        # A superscript counts as a digit to str.isdigit but not to int.
        odd = [u"1²", u"²", "1"]
        self.assertEqual(sorted(odd, key=layout.natural_value_key), ["1", u"1²", u"²"])

    def test_untouched_viewports_take_their_place_among_the_new_numbers(self):
        merged = layout.merge_arrangement_records([{"id": 10}, {"id": 30}], ["1", "3"],
                                                  [{"id": 20, "layout_value": "2"}, {"id": 5}])
        self.assertEqual([(r["id"], r["layout_value"], r["numbered"]) for r in merged],
                         [(10, "1", True), (20, "2", False), (30, "3", True), (5, "", False)])


ENGINE_SCRIPT = r"""
import json
import sys
import traceback
folder, names = json.loads({data})
sys.path.insert(0, folder)
result = {{}}


def plain(value):
    # json.dumps on IronPython takes only ASCII text, so anything else goes as a character reference.
    if isinstance(value, basestring):
        return "".join(c if ord(c) < 128 else "&#%d;" % ord(c) for c in value)
    if isinstance(value, dict):
        return dict((key, plain(item)) for key, item in value.items())
    if isinstance(value, list):
        return [plain(item) for item in value]
    return value


try:
    m = dict((name, __import__("bimxbert_renumber_" + name)) for name in names)
    wide = u"M\u00f6bel"
    paths, rooms = m["paths"], m["rooms"]
    boxes = [(1, (0.0, 0.0, 6.0, 3.0)), (2, (4.0, 0.0, 10.0, 3.0))]
    found = paths.match_runs_to_viewports([{{"kind": "crossings", "points": [(5.0, 1.0), (5.0, 2.0)]}}], boxes)
    result["messages"] = paths.path_findings_messages(found, {{1: wide}})
    result["problems"] = paths.build_chains([{{"id": 9, "start": (0.0, 0.0), "end": (0.0, 0.0)}}])[1]
    result["values"] = m["categories"].build_values(2, 1, wide, 2)
    stems, problems = rooms.room_stems([{{"id": 1, "current": wide}}, {{"id": 2, "current": wide}}])
    result["problems"] += problems
    doors = [{{"id": 10, "room_id": 1}}, {{"id": 11, "room_id": 1}}]
    values = rooms.plan_room_derived_values(stems, doors, {{1: 2}}, {{}})[0]
    result["doors"] = [v["value"] + u"|" + v["cause"] for v in values]
    key = m["layout"].natural_value_key
    result["sorted"] = sorted([u"A10", u"", u"1\u00b2", u"A2", wide, u"1"], key=key)
    packed = m["layout"].pack_rectangles([{{"width": 2.0, "height": 2.0, "left": -1.0, "bottom": -1.0}}],
                                         {{"min_x": 0.0, "min_y": 0.0, "max_x": 9.0, "max_y": 9.0}})
    result["center"] = [packed["placements"][0]["center_x"], packed["placements"][0]["center_y"]]
except Exception:
    result["error"] = traceback.format_exc()
print("{marker}" + json.dumps(plain(result)))
"""


class IronPythonTests(unittest.TestCase):
    def test_the_modules_run_on_pyrevits_engines_with_names_that_are_not_ascii(self):
        wide = u"Möbel"
        for name in MODULES:
            RENDERED["bimxbert_renumber_{}.py".format(name)].decode("ascii")
        for runtime in (ironpython.NETFX, ironpython.NETCORE):
            with self.subTest(runtime=runtime):
                available, reason = ironpython.engine_available(runtime)
                if not available:
                    self.skipTest(reason)
                with tempfile.TemporaryDirectory(prefix="formwork-renumber-ipy-") as folder:
                    for name, content in RENDERED.items():
                        (Path(folder) / name).write_bytes(content)
                    script = ENGINE_SCRIPT.format(data=repr(json.dumps([folder, MODULES])),
                                                  marker=ironpython.RESULT_MARKER)
                    done = ironpython.run_script(script, runtime, timeout=90)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                marker = ironpython.RESULT_MARKER
                sent = next(text[len(marker):] for text in done.stdout.splitlines() if text.startswith(marker))
                ran = json.loads(html.unescape(sent))
                self.assertNotIn("error", ran, ran.get("error"))
                self.assertEqual(ran["messages"], [
                    wide + u" and 2 were skipped because they overlap on the sheet, so path 1 cannot tell them apart."])
                self.assertEqual(ran["problems"], [
                    u"Curve 9 is a closed loop, so it has no clear start. Use an open path.",
                    u"Two rooms would have the number " + wide + u", so their doors would get the same numbers. "
                    u"Give one of them another number first (IDs 1 and 2)."])
                self.assertEqual(ran["values"], [wide + u"01", wide + u"02"])
                self.assertEqual(ran["doors"], [wide + u"A|Room " + wide, wide + u"B|Room " + wide])
                self.assertEqual(ran["sorted"], [u"1", u"1²", u"A2", u"A10", wide, u""])
                self.assertEqual(ran["center"], [1.0, 8.0])


if __name__ == "__main__":
    unittest.main()
