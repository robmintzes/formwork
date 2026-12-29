"""Renumber Along Path, end to end on the stand-in Revit: the picks, the reading, the window's calls and the run.
What only Revit can answer is in the live list at the end of the tool's guide."""

from __future__ import annotations

import contextlib
import math
import types
import unittest
from unittest import mock

from tests.support import revit_numbers as revit
from tests.support.renumber_along_path import loaded, user
from tests.support.revit_numbers import Arc, CurveElement, Door, Line, Parameter, Room, Spline, Thing, Viewport, XYZ
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")


def inches(x, y):
    return XYZ(x / 12, y / 12)


class ToolCase(unittest.TestCase):
    project = staticmethod(revit.sheet_project)

    def setUp(self):
        self.answers = []
        self.use(*self.project())

    def use(self, doc, view):
        self.doc, self.view, self.alerts = doc, view, []
        context = loaded(PROFILE, doc, self.alerts, self.answers)
        self.script = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.curves = revit.of(doc, CurveElement)

    def start(self, *picks, points=(), selected=()):
        """The window, once the user has picked these."""
        uidoc = user(self.doc, picks, points, selected)
        review = self.script.start(self.doc, uidoc)
        self.window = self.script.RenumberWindow(review, uidoc) if review else None
        return self.window

    def cancel(self):
        """What a pick raises when the user presses Escape."""
        return self.script.OperationCanceledException()

    def show(self, **settings):
        """The model for these settings; a run's numbers are in ``self.numbers``, by label."""
        model = self.window.preview(settings)
        self.numbers = {row["label"].split(" [")[0]: row["proposed"] for row in model["rows"]}
        return model

    def accept(self, **settings):
        """The user presses the button once the list for these settings is on screen."""
        self.assertEqual(self.window.execute(self.show(**settings)["revision"]), {"accepted": True})

    def run_it(self, **settings):
        self.accept(**settings)
        return self.script.writer.run(self.doc, self.window.pending)

    def refused(self, words, **settings):
        """These settings can't run, the model says why, and the project is as it was."""
        model = self.show(**settings)
        self.assertRegex(model["numbering_error"] or model["layout"]["error"] or "", words)
        self.assertFalse(model["apply_enabled"])
        self.assertIsNone(self.window.plan)
        with self.assertRaisesRegex(ValueError, "not the latest list"):
            self.window.execute(model["revision"])
        self.assertEqual((self.window.pending, self.doc.events), (None, []))
        return model


class SheetCase(ToolCase):
    def setUp(self):
        super().setUp()
        self.viewports = {self.doc.GetElement(v.ViewId)._name: v for v in revit.of(self.doc, Viewport)}
        self.polyline, self.spline = self.curves[:3], self.curves[3:]

    def numbered(self):
        return {name: viewport.number.value for name, viewport in self.viewports.items()}


class SheetPathTests(SheetCase):
    def test_a_polyline_numbers_what_it_was_clicked_through_in_the_order_it_runs(self):
        self.start(self.polyline)
        model = self.show(waypoint_rule="crossings")
        self.assertEqual([row["label"] for row in model["rows"]], [
            "Lobby - North", "Lobby - East", "Lobby - South", "Möbel - Detail", "Reading Room - East", "Reading Room - North"])
        self.assertEqual([row["proposed"] for row in model["rows"]], ["1", "2", "3", "4", "5", "6"])
        self.assertEqual([row["current"] for row in model["rows"]], ["3", "1", "6", "4", "5", "2"])
        self.assertEqual((model["changes"], model["apply_enabled"], model["meta"]["path_count"]), (4, True, 1))
        # Its corners lie in four of the six; the straight stretches cross the other two.
        corners = self.show(waypoint_rule="points")
        self.assertEqual([row["label"] for row in corners["rows"]], [
            "Lobby - North", "Lobby - South", "Möbel - Detail", "Reading Room - North"])
        self.assertTrue(corners["waypoints"]["choosable"])

    def test_the_order_of_the_lines_picked_does_not_matter_but_their_direction_is_the_first_ones(self):
        self.start([self.polyline[0], self.polyline[2], self.polyline[1]])
        first = [row["label"] for row in self.show(waypoint_rule="crossings")["rows"]]
        self.assertEqual((first[0], first[-1]), ("Lobby - North", "Reading Room - North"))
        self.assertEqual([row["label"] for row in self.show(waypoint_rule="crossings", reversed=True)["rows"]], first[::-1])

    def test_what_the_path_only_passes_is_not_crossed_and_a_corner_it_cuts_is(self):
        under = CurveElement(self.doc, Line(inches(0, 13.8), inches(30, 13.8)), self.view)
        with self.assertRaisesRegex(ValueError, "reaches no viewport"):
            self.start([under])
        corner = CurveElement(self.doc, Line(inches(0.1, -1), inches(30.1, 29)), self.view)
        self.start([corner])
        self.assertIn("Lobby - South", [row["label"] for row in self.show()["rows"]])

    def test_a_line_beside_the_viewports_can_still_mean_them_by_its_points(self):
        self.start([CurveElement(self.doc, Line(inches(5, 13.875), inches(25, 13.875)), self.view)])
        model = self.window.init_data()
        self.assertEqual((model["waypoints"]["rule"], model["state"]["waypoint_rule"]), ("points", "points"))
        self.assertEqual([row["label"] for row in model["rows"]], ["Lobby - North", "Lobby - South"])

    def test_an_arc_crosses_what_it_runs_through(self):
        self.start([CurveElement(self.doc, Arc(inches(15, 7), 10.0 / 12, math.pi), self.view)])
        self.assertEqual([row["label"] for row in self.show()["rows"]], [
            "Möbel - Detail", "Lobby - South", "Lobby - East", "Lobby - North", "Reading Room - North"])

    def test_a_line_drawn_backward_is_walked_the_way_the_path_goes(self):
        for curve in self.polyline[1:]:
            curve.GeometryCurve = Line(curve.GeometryCurve.GetEndPoint(1), curve.GeometryCurve.GetEndPoint(0))
        self.start(self.polyline)
        self.assertEqual([row["label"] for row in self.show()["rows"]][3:], ["Möbel - Detail", "Reading Room - East", "Reading Room - North"])

    def test_paths_run_in_the_order_they_were_picked(self):
        top = CurveElement(self.doc, Line(inches(5, 17), inches(25, 17)), self.view)
        self.start([self.spline[0], top])
        model = self.show()
        self.assertEqual([row["run"] for row in model["rows"]], [1, 1, 2, 2, 2])
        self.start([top, self.spline[0]])
        self.assertEqual([row["label"] for row in self.show()["rows"]][:3], ["Lobby - North", "Lobby - East", "Lobby - South"])

    def test_a_legend_has_no_number_and_stays_where_it_is(self):
        self.viewports["Lobby - East"].number = Parameter("Detail Number", None, read_only=True)
        self.start(self.polyline)
        model = self.show(waypoint_rule="crossings")
        self.assertNotIn("Lobby - East", self.numbers)
        self.assertEqual((model["values"], model["meta"]["other_count"]), (["1", "2", "3", "4", "5"], 0))
        self.refused("would cover Lobby - East", waypoint_rule="crossings", arrange=True, inset=0)
        for viewport in self.viewports.values():
            viewport.number = Parameter("Detail Number", None, read_only=True)
        with self.assertRaisesRegex(ValueError, "no viewports to number"):
            self.start(self.polyline)

    def test_a_splines_points_choose_the_viewports(self):
        self.start(self.spline)
        model = self.show()
        self.assertEqual([row["label"] for row in model["rows"]], ["Reading Room - North", "Lobby - East", "Möbel - Detail"])
        self.assertEqual((model["waypoints"]["rule"], model["waypoints"]["skipped_points"]), ("points", 1))

    def test_what_cannot_be_a_path_is_refused_with_the_reason(self):
        sheet, line = self.view, Line(inches(0, 0), inches(40, 0))
        circle = CurveElement(self.doc, Arc(inches(5, 5), 0.1, 2 * math.pi), sheet)
        in_the_model = CurveElement(self.doc, line)
        elsewhere = CurveElement(self.doc, line, revit.ViewSheet(self.doc, "Plans", "A-101"))
        branch = [CurveElement(self.doc, Line(inches(5, 17), inches(x, y)), sheet) for x, y in ((15, 17), (5, 7), (15, 7))]
        nowhere = CurveElement(self.doc, Line(inches(0, 30), inches(40, 30)), sheet)
        for curves, words in (([circle], "closed curve has no start"), ([in_the_model], "detail lines on the sheet itself"),
                              ([elsewhere], "detail lines on the sheet itself"), (branch, "branch"), ([nowhere], "reaches no viewport")):
            with self.assertRaisesRegex(ValueError, words):
                self.start(curves)

    def test_backing_out_of_the_pick_does_nothing(self):
        for answer in ([], self.cancel()):
            self.assertIsNone(self.start(answer))

    def test_a_sheet_without_viewports_says_so(self):
        self.doc.ActiveView = revit.ViewSheet(self.doc, "Cover", "A-000")
        with self.assertRaisesRegex(ValueError, "no viewports"):
            self.start(self.polyline)


class SheetNumberTests(SheetCase):
    def test_two_that_swap_numbers_both_get_them(self):
        self.start(self.polyline)
        result = self.run_it(waypoint_rule="crossings")
        self.assertEqual((result["status"], result["summary"]), ("success", "Renumbered 4"), result)
        self.assertEqual(self.numbered(), {"Lobby - North": "1", "Lobby - East": "2", "Lobby - South": "3", "Möbel - Detail": "4",
                                           "Reading Room - East": "5", "Reading Room - North": "6"})
        self.assertIn("3 → 1  Lobby - North", result["log"])
        self.assertIn("Had the right number already: 2", result["log"])
        self.assertEqual(self.doc.events, ["start Renumber Along Path", "commit Renumber Along Path"])

    def test_a_number_that_is_right_already_is_left_alone(self):
        self.viewports["Möbel - Detail"].number.refuses = True
        self.start(self.polyline)
        self.assertEqual(self.run_it(waypoint_rule="crossings")["status"], "success")

    def test_a_number_someone_elses_viewport_has_is_skipped_and_said(self):
        self.start(self.spline)             # 2, 1 and 4; the others have 3, 6 and 5
        model = self.show()
        self.assertEqual([row["proposed"] for row in model["rows"]], ["1", "2", "4"])
        self.assertEqual(model["notice"], {"kind": "info", "message": "3 is taken by a viewport not on the path, so the numbering skips it.", "check": []})
        self.assertEqual(self.run_it()["status"], "success")
        self.assertEqual(self.numbered()["Lobby - North"], "3")

    def test_a_number_that_differs_only_in_its_capitals_is_taken(self):
        self.viewports["Lobby - North"].number.value = "d1"
        self.start(self.spline)
        self.assertEqual(self.show(prefix="D")["values"], ["D2", "D3", "D4"])

    def test_the_numbers_in_between_are_plain_letters_and_digits(self):
        seen, check = [], Viewport._is_free
        self.start(self.polyline)
        with mock.patch.object(Viewport, "_is_free", lambda viewport, value: (seen.append(value), check(viewport, value))):
            for viewport in self.viewports.values():
                viewport.number.check = viewport._is_free
            self.run_it(waypoint_rule="crossings")
        self.assertTrue(all(value.isalnum() for value in seen), seen)

    def test_a_format_and_a_prefix(self):
        self.start(self.spline)
        model = self.show(start="7", prefix="D-", padding="2")
        self.assertEqual(model["values"], ["D-07", "D-08", "D-09"])
        self.assertIn("D-07", model["format_options"][1]["label"])

    def test_a_number_that_is_none_is_refused(self):
        self.start(self.spline)
        for start in ("", "a", "-1", "1.5", None):
            self.refused("whole number", start=start)
        self.assertTrue(self.show(start=" 0 ")["apply_enabled"])

    def test_settings_nobody_can_choose_fall_back(self):
        self.start(self.spline)
        model = self.show(waypoint_rule="x", direction="up", spacing=None, bounds="all", room_convention="", arrange="yes", categories=[1], other=2)
        self.assertEqual({key: model["state"][key] for key in ("waypoint_rule", "direction", "spacing", "bounds", "room_convention", "arrange", "categories")}, {
            "waypoint_rule": "points", "direction": "ltr", "spacing": "fit", "bounds": "current", "room_convention": "smaller",
            "arrange": False, "categories": {}})
        self.assertNotIn("other", model["state"])
        self.assertTrue(model["apply_enabled"])

    def test_nothing_to_change_is_nothing_to_run(self):
        for viewport, number in zip(revit.of(self.doc, Viewport), "ABCDEF"):
            viewport.number.value = number
        for name, number in (("Reading Room - North", "1"), ("Lobby - East", "2"), ("Möbel - Detail", "3")):
            self.viewports[name].number.value = number
        self.start(self.spline)
        model = self.show()
        self.assertEqual((model["changes"], model["apply_enabled"], self.window.plan), (0, False, None))

    def test_a_rule_that_reaches_nothing_leaves_the_one_before_in_force(self):
        line = CurveElement(self.doc, Line(inches(0.5, 12), inches(36, 12.1)), self.view)     # between the rows
        joined = CurveElement(self.doc, Line(inches(36, 12.1), inches(36, 7)), self.view)
        last = CurveElement(self.doc, Line(inches(36, 7), inches(0.5, 7)), self.view)
        self.start([line, joined, last])
        self.assertEqual(self.window.init_data()["waypoints"]["rule"], "crossings")
        model = self.refused("no viewport|single out", waypoint_rule="points")
        self.assertEqual((model["state"]["waypoint_rule"], len(model["rows"]), model["numbering_field"]), ("crossings", 3, "waypoint_rule"))


class ArrangeTests(SheetCase):
    def setUp(self):
        super().setUp()
        self.start(self.polyline, points=[inches(0.5, 1), inches(30, 23), inches(29, 2)])

    def test_the_viewports_go_where_the_preview_shows_them(self):
        model = self.show(waypoint_rule="crossings", arrange=True, inset=0)
        self.assertEqual((model["layout"]["valid"], model["layout"]["error"]), (True, None))
        shown = {place["label"]: (place["center_x"], place["center_y"]) for place in model["layout"]["preview"]["placements"]}
        result = self.run_it(waypoint_rule="crossings", arrange=True, inset=0)
        self.assertEqual(result["summary"], "Renumbered 4 and arranged 6")
        self.assertEqual({name: (viewport.center.X, viewport.center.Y) for name, viewport in self.viewports.items()}, shown)
        rows = sorted(self.viewports.values(), key=lambda v: (-round(v.center.Y, 3), v.center.X))
        self.assertEqual([v.number.value for v in rows], ["1", "2", "3", "4", "5", "6"])

    def test_the_title_under_a_viewport_is_part_of_it(self):
        rect = self.show(waypoint_rule="crossings", arrange=True, inset=0)["layout"]["preview"]["placements"][0]["rect"]
        self.assertAlmostEqual((rect["max_y"] - rect["min_y"]) * 12, 6.5)

    def test_a_viewport_without_a_title_is_only_its_box(self):
        for viewport in self.viewports.values():
            viewport.GetLabelOutline = lambda: revit.Outline(XYZ(0, 0), XYZ(0, 0))
        rect = self.show(waypoint_rule="crossings", arrange=True, inset=0)["layout"]["preview"]["placements"][0]["rect"]
        self.assertAlmostEqual((rect["max_y"] - rect["min_y"]) * 12, 6)

    def test_an_error_says_which_setting_it_is_about(self):
        for field, settings in (("gap", {"spacing": "fixed", "gap": "x"}), ("inset", {"inset": -1}), ("inset", {"inset": 9}),
                                ("bounds", {"bounds": "picked"})):
            self.assertEqual(self.show(arrange=True, **settings)["layout"]["field"], field)
        self.assertEqual(self.show(start="x")["numbering_field"], "start")
        self.assertIsNone(self.show()["numbering_field"])

    def test_the_layout_alone_is_a_run(self):
        self.run_it(waypoint_rule="crossings")
        self.doc.events.clear()
        self.start(self.polyline)
        self.assertFalse(self.show(waypoint_rule="crossings")["apply_enabled"])
        self.assertEqual(self.run_it(waypoint_rule="crossings", arrange=True, inset=0)["summary"], "Arranged 6")

    def test_what_is_not_on_the_path_moves_along_or_stands_in_the_way(self):
        self.start(self.spline)
        shown = self.show(arrange=True, inset=0)["layout"]["preview"]
        self.assertEqual([(place["number"], place["label"], place["numbered"]) for place in shown["placements"]], [
            ("1", "Reading Room - North", True), ("2", "Lobby - East", True), ("3", "Lobby - North", False), ("4", "Möbel - Detail", True),
            ("5", "Reading Room - East", False), ("6", "Lobby - South", False)])
        self.assertEqual((shown["viewport_count"], shown["shelf_count"], shown["shelf_word"]), (6, 2, "rows"))
        model = self.show(arrange=True, include_untouched=False, inset=0)
        # Three stay where they are and lie inside the footprint of the three that move.
        self.assertRegex(model["layout"]["error"], "^This layout would cover .*(Lobby|Reading).*\\. Also move the viewports that aren't on the path, pick another area or")
        self.assertFalse(model["apply_enabled"])

    def test_a_picked_area_and_corner(self):
        self.assertRegex(self.show(arrange=True, bounds="picked")["layout"]["error"], "Pick the area in Revit to see the layout")
        model = self.window.pick_layout_area({"waypoint_rule": "crossings", "inset": 0})
        area = model["layout"]["preview"]
        self.assertEqual((area["area_label"], round(area["area_width"], 6), round(area["area_height"], 6)), ("Picked area", 29.5, 22.0))
        self.assertEqual((area["start_corner"], area["start_is_auto"]), ("tl", True))
        model = self.window.pick_start_corner(model["state"])
        self.assertEqual((model["layout"]["preview"]["start_corner"], model["layout"]["preview"]["start_is_auto"]), ("bl", False))
        model = self.window.preview(dict(model["state"], corner="auto"))
        self.assertEqual((model["layout"]["preview"]["start_corner"], model["layout"]["preview"]["start_is_auto"]), ("tl", True))
        self.assertEqual(self.window.hidden, 2)

    def test_escape_at_a_pick_changes_nothing(self):
        self.start(self.polyline, points=[inches(0, 0), self.cancel(), self.cancel()])
        before = self.show(waypoint_rule="crossings")
        for pick in (self.window.pick_layout_area, self.window.pick_start_corner):
            self.assertEqual(dict(pick(before["state"]), revision=before["revision"]), before)

    def test_a_pick_that_can_give_no_area_says_so(self):
        self.start(self.polyline, points=[inches(1, 1), inches(1.05, 9), self.script.InvalidOperationException()])
        with self.assertRaisesRegex(ValueError, "same place"):
            self.window.pick_layout_area({})
        with self.assertRaisesRegex(ValueError, "can't pick a point"):
            self.window.pick_start_corner({})
        self.window.uidoc.ActiveView = revit.ViewSheet(self.doc, "Plans", "A-101")
        with self.assertRaisesRegex(ValueError, "Go back to the sheet"):
            self.window.pick_start_corner({})

    def test_a_layout_that_cannot_be_is_refused(self):
        self.refused("covers?.*Finish Schedule|too|fit", waypoint_rule="crossings", arrange=True, inset=0, spacing="fixed", gap=6)
        self.refused("gap", arrange=True, spacing="fixed", gap="a")
        self.refused("inset", arrange=True, inset="-1")
        self.refused("inset", arrange=True, inset="nan")
        self.viewports["Lobby - East"].Pinned = True
        self.refused("Unpin these viewports first: Lobby - East", waypoint_rule="crossings", arrange=True)
        self.assertTrue(self.show(waypoint_rule="crossings")["apply_enabled"], "a pinned viewport can still be numbered")

    def test_a_panel_schedule_is_in_the_way_too(self):
        for schedule in revit.of(self.doc, revit.ScheduleSheetInstance):
            schedule.Pinned = True
        panel = revit.PanelScheduleSheetInstance(self.doc, "Panel LP-1", "OST_ScheduleGraphics")
        panel.OwnerViewId, panel.box = self.view.Id, types.SimpleNamespace(Min=inches(3, 6), Max=inches(5, 9))
        self.refused("would cover the schedule Panel LP-1", waypoint_rule="crossings", arrange=True, inset=0)

    def test_a_metric_project_measures_in_millimeters(self):
        self.use(*revit.sheet_project(metric=True))
        self.start(self.curves[:3])
        model = self.window.init_data()
        self.assertEqual((model["meta"]["unit"], model["state"]["gap"], model["state"]["inset"]), ("mm", 12, 12))
        width = self.show(arrange=True, inset="0", waypoint_rule="crossings")["layout"]["preview"]["area_width"]
        self.assertAlmostEqual(width, 28 * 25.4, places=3)


class RunTests(SheetCase):
    def test_a_refusal_leaves_everything_as_it_was(self):
        before = self.numbered()
        self.viewports["Reading Room - North"].number.refuses = True
        self.start(self.polyline)
        result = self.run_it(waypoint_rule="crossings", delete_paths=True, arrange=True, inset=0)
        self.assertEqual((result["status"], result["summary"]), ("failed", "Nothing was changed"))
        self.assertRegex(result["log"][0], "refused the number .* for Reading Room - North")
        self.assertEqual(self.numbered(), before)
        self.assertEqual(self.doc.events[-1], "rollback Renumber Along Path")
        self.assertEqual(len(revit.of(self.doc, CurveElement)), 4)

    def test_a_commit_revit_does_not_make_is_a_failure(self):
        for status in ("RolledBack", "Pending"):
            self.doc.statuses["Renumber Along Path"] = status
            self.start(self.polyline)
            self.assertEqual(self.run_it(waypoint_rule="crossings")["log"], ["Revit did not keep the change."])
        self.assertEqual((self.doc.modal, self.doc.quiet), ([True] * 2, [True] * 2))

    def test_what_revit_changed_at_the_end_is_reported(self):
        self.start(self.polyline)

        def change():
            self.viewports["Lobby - North"].number.value = "99"
        self.doc.at_commit = change
        result = self.run_it(waypoint_rule="crossings")
        self.assertEqual((result["status"], result["counts"]), ("partial", {"ok": 3, "warn": 1, "fail": 0}))
        self.assertEqual(result["log"][0], "Lobby - North has 99 and not 1.")

    def test_a_run_that_revit_undid_is_a_failure(self):
        self.start(self.polyline)
        before = self.numbered()

        def undo():
            for name, viewport in self.viewports.items():
                viewport.number.value = before[name]
        self.doc.at_commit = undo
        result = self.run_it(waypoint_rule="crossings")
        self.assertEqual((result["status"], result["summary"], len(result["log"])), ("failed", "Revit kept none of the changes", 4))

    def test_a_number_that_came_out_as_a_third_one_is_a_change(self):
        self.start(self.spline)
        self.doc.at_commit = lambda: [setattr(viewport.number, "value", "99" + name) for name, viewport in self.viewports.items()]
        result = self.run_it(start=77)
        self.assertEqual((result["status"], result["counts"]["ok"]), ("partial", 0))
        self.assertIn("Undo takes all of it back in one step.", result["log"])

    def test_a_layout_that_revit_undid_is_a_failure(self):
        self.start(self.polyline)
        centers = {name: viewport.center for name, viewport in self.viewports.items()}
        before = self.numbered()

        def undo():
            for name, viewport in self.viewports.items():
                viewport.center, viewport.number.value = centers[name], before[name]
        self.doc.at_commit = undo
        self.assertEqual(self.run_it(waypoint_rule="crossings", arrange=True, inset=0)["summary"], "Revit kept none of the changes")
        self.start(self.polyline)

        def undo_all_but_one():
            undo()
            self.viewports["Lobby - North"].center = inches(100, 100)
        self.doc.at_commit = undo_all_but_one
        result = self.run_it(waypoint_rule="crossings", arrange=True, inset=0)
        self.assertEqual(result["status"], "partial")
        self.assertIn("Undo takes all of it back in one step.", result["log"])

    def test_a_viewport_that_ended_up_elsewhere_is_reported(self):
        self.start(self.polyline)
        self.doc.at_commit = lambda: self.viewports["Lobby - North"].SetBoxCenter(self.viewports["Lobby - East"].center)
        result = self.run_it(waypoint_rule="crossings", arrange=True, inset=0)
        self.assertEqual((result["status"], result["summary"]), ("partial", "Renumbered 4 and arranged 5"))
        self.assertEqual(result["log"][0], "Lobby - North is not where the layout drawing showed it.")
        self.start(self.polyline)
        north = self.viewports["Lobby - North"]
        self.doc.at_commit = lambda: north.SetBoxCenter(north.center + inches(0, 1))
        self.assertIn("Lobby - North is not where the layout drawing showed it.", self.run_it(waypoint_rule="crossings", arrange=True, inset=0)["log"])

    def test_a_line_that_is_still_there_is_reported(self):
        self.start(self.polyline)
        self.doc.at_commit = lambda: setattr(self.polyline[0], "IsValidObject", True)
        result = self.run_it(waypoint_rule="crossings", delete_paths=True)
        self.assertEqual((result["status"], result["log"][0]), ("partial", "Not every line was deleted."))
        self.assertIn("Lines deleted: 2", result["log"])

    def test_a_title_that_grew_over_its_neighbor_is_reported(self):
        self.start(self.polyline)
        north = self.viewports["Lobby - North"]
        outline = north.GetLabelOutline
        north.GetLabelOutline = lambda: revit.Outline(outline().MinimumPoint, outline().MaximumPoint + inches(9, 0)) if north.number.value == "1" else outline()
        result = self.run_it(waypoint_rule="crossings", arrange=True, inset=0)
        self.assertEqual((result["status"], result["log"][0]), ("partial", "Lobby - North now overlaps Lobby - East."))
        north.number.value, self.viewports["Lobby - East"].number.value = "3", "1"
        self.start(self.polyline)
        self.assertEqual(self.run_it(waypoint_rule="crossings")["log"][0], "Lobby - North now overlaps Lobby - East.", "without a layout too")

    def test_an_overlap_there_was_already_is_not_blamed_on_the_run(self):
        north = self.viewports["Lobby - North"]
        outline = north.GetLabelOutline()
        north.GetLabelOutline = lambda: revit.Outline(outline.MinimumPoint, outline.MaximumPoint + inches(9, 0))      # over its neighbor's
        self.start(self.polyline)
        self.assertEqual(self.run_it(waypoint_rule="crossings", start=50)["status"], "success")

    def test_a_number_that_locked_while_the_window_was_open_stops_the_run(self):
        self.start(self.polyline)
        self.accept(waypoint_rule="crossings")
        self.viewports["Lobby - South"].number.IsReadOnly = True
        self.assertRegex(self.script.writer.run(self.doc, self.window.pending)["log"][0], "Lobby - South can't be changed")
        self.assertEqual(self.numbered()["Lobby - North"], "3")

    def test_the_lines_go_when_asked_and_only_the_free_ones(self):
        first, second, third = self.polyline
        first.Pinned = True
        second.attached = [revit.Dimension(self.doc, "Dimension")]
        self.start(self.polyline)
        model = self.show(waypoint_rule="crossings", delete_paths=True)
        self.assertEqual(model["paths"], {"total": 3, "deletable": 1, "kept": ["pinned", "dimensioned or tagged"]})
        result = self.run_it(waypoint_rule="crossings", delete_paths=True)
        self.assertIn("Lines deleted: 1", result["log"])
        self.assertEqual(revit.of(self.doc, CurveElement), [first, second] + self.spline)
        first.Pinned, first.GroupId = False, second.Id
        self.assertEqual(self.script.reader.curves_to_delete(self.doc, [first]), ([], ["in a group"], set()))

    def test_a_line_that_is_more_than_a_path_stays(self):
        first, second, third = self.polyline
        first.CurveElementType = "Cloud"
        second.attached = [Thing(self.doc, "Filled region", "OST_DetailComponents")]
        third.attached = [revit.SketchPlane(self.doc, "Plane"), Thing(self.doc, "Bare", None)]
        self.start(self.polyline)
        self.assertEqual(self.show()["paths"], {"total": 3, "deletable": 1, "kept": ["not a plain detail or model line", "used by something else"]})
        self.assertIn("Lines deleted: 1", self.run_it(waypoint_rule="crossings", delete_paths=True)["log"], "its own sketch plane goes along")

    def test_a_line_that_would_take_something_along_stops_the_run(self):
        region = Thing(self.doc, "Filled region", "OST_DetailComponents")
        self.polyline[1].goes_too = [region]
        self.start(self.polyline)
        before = self.numbered()
        self.assertRegex(self.run_it(waypoint_rule="crossings", delete_paths=True)["log"][0], "something else along with the line")
        self.assertEqual((self.numbered(), len(revit.of(self.doc, CurveElement)), region in self.doc.all()), (before, 4, True))

    def test_a_dimension_put_on_the_line_meanwhile_stops_the_run(self):
        self.start(self.polyline)
        self.accept(waypoint_rule="crossings", delete_paths=True)
        self.polyline[0].attached = [revit.Dimension(self.doc, "Dimension")]
        self.assertRegex(self.script.writer.run(self.doc, self.window.pending)["log"][0], "something else along with the line")
        self.assertEqual(len(revit.of(self.doc, CurveElement)), 4)

    def test_the_lines_can_go_without_anything_else_to_change(self):
        self.start(self.polyline)
        self.run_it(waypoint_rule="crossings")
        self.start(self.polyline)
        self.assertFalse(self.show(waypoint_rule="crossings")["apply_enabled"])
        self.assertEqual(self.run_it(waypoint_rule="crossings", delete_paths=True)["summary"], "Deleted 3 lines")

    def test_the_lines_stay_when_not_asked(self):
        self.start(self.polyline)
        self.run_it(waypoint_rule="crossings")
        self.assertEqual(len(revit.of(self.doc, CurveElement)), 4)

    def test_what_someone_else_is_editing_stops_it_before_and_after(self):
        self.doc.IsWorkshared = True
        self.doc.owners[self.viewports["Lobby - North"].Id.Value] = "J. Rivera"
        self.start(self.polyline)
        self.refused("J. Rivera is editing 1 of", waypoint_rule="crossings")
        self.refused("J. Rivera is editing 1 of", waypoint_rule="crossings", arrange=True, inset=0)      # it is numbered and moved, once
        self.doc.owners.clear()
        self.accept(waypoint_rule="crossings")
        self.doc.owners[self.polyline[0].Id.Value] = "J. Rivera"
        self.assertNotIn("editing", self.script.writer.run(self.doc, self.window.pending)["log"][0], "the line isn't being deleted")
        self.start(self.polyline)
        model = self.show(waypoint_rule="crossings", reversed=True, delete_paths=True)
        self.assertRegex(model["numbering_error"], "J. Rivera is editing 1")
        self.accept(waypoint_rule="crossings", reversed=True)
        self.doc.owners[self.viewports["Lobby - East"].Id.Value] = "A. Chen"
        self.assertRegex(self.script.writer.run(self.doc, self.window.pending)["log"][0], "A. Chen is editing 1")

    def test_what_changed_in_the_central_model_stops_it(self):
        self.doc.IsWorkshared, self.doc.updated = True, {self.viewports["Lobby - North"].Id.Value, self.viewports["Lobby - East"].Id.Value}
        self.start(self.polyline)
        self.refused("^2 of the elements this would change have changed in the central model. Use Reload Latest first.$", waypoint_rule="crossings")

    def test_one_window_makes_one_run(self):
        self.start(self.polyline)
        self.accept(waypoint_rule="crossings")
        with self.assertRaisesRegex(ValueError, "already been started"):
            self.window.execute(self.window.revision)

    def test_only_the_last_list_that_was_shown_can_run(self):
        self.start(self.polyline)
        shown = self.show(waypoint_rule="crossings")
        self.show(waypoint_rule="crossings", prefix="A")
        for stale in (shown["revision"], None, 0):
            with self.assertRaisesRegex(ValueError, "not the latest list"):
                self.window.execute(stale)
        shown = self.show(waypoint_rule="crossings")
        with mock.patch.object(self.window.review, "build", side_effect=RuntimeError("no attribute Id")), \
                self.assertRaisesRegex(ValueError, "^The changes could not be worked out"):
            self.window.preview({})
        for revision in (shown["revision"], self.window.revision):
            with self.assertRaisesRegex(ValueError, "not the latest list"):
                self.window.execute(revision)
        self.assertIsNone(self.window.pending)


class PlanCase(ToolCase):
    project = staticmethod(revit.plan_project)

    def setUp(self):
        super().setUp()
        self.corridor, *self.along = revit.of(self.doc, Room)
        self.doors = {door.text("Mark"): door for door in revit.of(self.doc, Door)}
        self.cabinets = [thing for thing in revit.of(self.doc, Thing)]

    def marks(self):
        return {old: door.text("Mark") for old, door in self.doors.items()}


class PickTests(PlanCase):
    def test_a_path_selected_beforehand_is_not_asked_for(self):
        self.start(self.along, selected=self.curves + self.along)
        self.assertEqual(len(self.show()["rows"]), 5)

    def test_the_order_is_the_paths(self):
        self.start(self.curves, self.along[::-1])
        model = self.show(categories={"Rooms": {"padding": 3}})
        self.assertEqual([row["current"] for row in model["rows"]], ["026", "024", "031", "022", "019"])
        self.assertEqual([row["proposed"] for row in model["rows"]], ["001", "002", "003", "004", "005"])
        self.assertEqual((model["categories"][0]["parameter"], model["meta"]["phase"], model["meta"]["viewport_mode"]),
                         ("Number", "New Construction", False))

    def test_a_spline_and_lines_join_into_one_path(self):
        self.curves[0].GeometryCurve = Line(XYZ(30, 5), XYZ(0, 5))              # drawn toward the spline's far end
        bend = CurveElement(self.doc, Spline(XYZ(30, 5), XYZ(40, 5), XYZ(50, 5), XYZ(60, 5)))
        self.start([self.curves[0], bend], self.along)
        self.assertEqual([row["current"] for row in self.show()["rows"]], ["019", "022", "031", "024", "026"])

    def test_a_selection_of_two_categories_asks_which(self):
        self.answers[:] = ["Casework"]
        self.start(self.curves, self.along + self.cabinets)
        self.assertEqual(self.script.asked[0][0], "Which of these do you want to number?")
        self.assertEqual([option[2] for option in self.script.asked[0][1]], ["3 selected", "5 selected"])
        self.assertEqual({row["category"] for row in self.show()["rows"]}, {"Casework"})
        self.answers[:] = [None]
        self.assertIsNone(self.start(self.curves, self.along + self.cabinets))

    def test_escape_offers_to_narrow_the_pick_to_one_category(self):
        self.answers[:] = ["Doors"]
        self.start(self.curves, self.cancel(), list(self.doors.values()))
        heading, options = self.script.asked[0]
        self.assertEqual(options, ["Casework", "Doors", "Rooms"])       # no lines, nothing of the view's own
        self.assertEqual(len(self.show()["rows"]), 9)
        self.answers[:] = ["Doors"]
        with self.assertRaisesRegex(AssertionError, "would not let the user pick"):
            self.start(self.curves, self.cancel(), self.cabinets)
        self.answers[:] = [None]
        self.assertIsNone(self.start(self.curves, self.cancel()))

    def test_finishing_with_nothing_or_escaping_the_path_ends_it(self):
        for picks in ([[]], [self.cancel()], [self.curves, []]):
            self.assertIsNone(self.start(*picks))
        self.assertEqual(self.script.asked, [])

    def test_a_line_cannot_be_numbered(self):
        with self.assertRaisesRegex(AssertionError, "would not let the user pick"):
            self.start(self.curves, self.curves)

    def test_what_has_no_place_is_named(self):
        arc = CurveElement(self.doc, Arc(XYZ(10, 3), 4.0, math.pi))
        with self.assertRaisesRegex(ValueError, r"no clear place along the path: Casework: Base Cabinet \[\d+\]$"):
            self.start([arc], self.cabinets)
        nowhere = Thing(self.doc, "Loose", "OST_Casework", Mark="")
        with self.assertRaisesRegex(ValueError, "Casework: Loose"):
            self.start(self.curves, [nowhere])
        nowhere.box = types.SimpleNamespace(Min=XYZ(1, 1), Max=XYZ(3, 3))
        self.assertIsNotNone(self.start(self.curves, [nowhere]))

    def test_an_element_at_the_center_of_an_arc_does_not_go_to_a_line_far_away(self):
        arc = CurveElement(self.doc, Arc(XYZ(10, 3), 4.0, math.pi))
        far = CurveElement(self.doc, Line(XYZ(200, 0), XYZ(200, 9)))
        with self.assertRaisesRegex(ValueError, "no clear place along the path"):
            self.start([arc, far], self.cabinets[:1])
        near = CurveElement(self.doc, Line(XYZ(0, 2), XYZ(60, 2)))
        self.assertIsNotNone(self.start([arc, near], self.cabinets[:1]))

    def test_lines_at_different_heights_order_as_the_plan_shows_them(self):
        path = [CurveElement(self.doc, Line(XYZ(0, 0, 10), XYZ(10, 0, 10))), CurveElement(self.doc, Line(XYZ(10, 0, 0), XYZ(0, 5, 0)))]
        near, far = (Thing(self.doc, str(x), "OST_Casework", XYZ(x, 0), Mark=str(x)) for x in (2, 8))
        self.start(path, [far, near])
        self.assertEqual([row["current"] for row in self.show()["rows"]], ["2", "8"])

    def test_a_line_up_a_section_is_a_path(self):
        self.doc.ActiveView = revit.ViewPlan(self.doc, "Section 1", self.view.phase, up=XYZ(0, 0, 1))
        wire = [CurveElement(self.doc, Line(XYZ(0, 0, 0), XYZ(0, 0, 10))), CurveElement(self.doc, Line(XYZ(0, 0, 10), XYZ(8, 0, 10)))]
        shelves = [Thing(self.doc, "Shelf", "OST_Casework", XYZ(1, 2, height), Mark=str(height)) for height in (8, 2, 5)]
        self.start(wire, shelves)
        self.assertEqual([row["current"] for row in self.show()["rows"]], ["2", "5", "8"])

    def test_one_path_ends_before_the_next_begins(self):
        first, second = (CurveElement(self.doc, Line(XYZ(x, 0), XYZ(x + 10, 0))) for x in (0, 50))
        past, before = (Thing(self.doc, name, "OST_Casework", XYZ(x, 0), Mark=name) for name, x in (("Past", 11), ("Before", 49.5)))
        self.start([first, second], [before, past])
        model = self.show()
        self.assertEqual([(row["current"], row["run"]) for row in model["rows"]], [("Past", 1), ("Before", 2)])
        self.assertIsNone(model["notice"])

    def test_two_at_the_same_place_are_pointed_out(self):
        Thing(self.doc, "Base Cabinet", "OST_Casework", XYZ(10, 7), Mark="", Comments="")
        self.start(self.curves, revit.of(self.doc, Thing))
        self.assertEqual(self.show()["notice"], {
            "kind": "warn", "message": "Two elements are at almost the same place along the path. Check their order.",
            "check": sorted([self.cabinets[0].Id.Value, revit.of(self.doc, Thing)[-1].Id.Value])})


class ParameterTests(PlanCase):
    def test_only_what_every_element_can_take_is_offered(self):
        first, second, third = self.cabinets
        for cabinet in self.cabinets:
            cabinet.Parameters += [Parameter("Level", "1", read_only=True), Parameter("Count", 1, storage="Integer"), Parameter("Zone", "")]
        for cabinet, storage in ((first, "String"), (second, "Integer"), (third, "String")):
            cabinet.Parameters.append(Parameter("Finish", "", storage=storage))
        second.Parameters.append(Parameter("Comments", ""))             # two by one name can't be told apart
        third.GetParameters("Zone")[0].IsReadOnly = True
        self.start(self.curves, self.cabinets)
        groups = self.show()["categories"][0]["option_groups"]
        self.assertEqual([name for group in groups for name in group["names"]], ["Mark"])

    def test_elements_with_nothing_to_write_to_say_so(self):
        for cabinet in self.cabinets:
            cabinet.Parameters = [Parameter("Mark", "1", read_only=True)]
        self.start(self.curves, self.cabinets)
        self.refused("share no text parameter")

    def test_the_parameter_chosen_is_the_one_written(self):
        self.start(self.curves, self.cabinets)
        self.assertEqual(self.show()["categories"][0]["parameter"], "Mark")
        result = self.run_it(categories={"Casework": {"parameter": "Comments", "prefix": "B"}})
        self.assertEqual([cabinet.text("Comments") for cabinet in self.cabinets], ["B1", "B2", "B3"])
        self.assertEqual([cabinet.text("Mark") for cabinet in self.cabinets], ["C3", "C2", "C1"])
        self.assertRegex(result["log"][0], r"^\(blank\) → B1  Casework: Base Cabinet \[\d+\]$")


    def test_a_group_keeps_what_its_copies_share(self):
        def offered():
            self.start(self.curves, self.cabinets)
            return [name for group in self.show()["categories"][0]["option_groups"] for name in group["names"]]
        for cabinet in self.cabinets:
            cabinet.GetParameters("Comments")[0].Definition.VariesAcrossGroups = False
        self.assertEqual(offered(), ["Mark", "Comments"], "none of them is in a group")
        self.cabinets[0].GroupId = self.curves[0].Id
        self.cabinets[0].GetParameters("Comments")[0].Definition.VariesAcrossGroups = True
        self.assertEqual(offered(), ["Mark", "Comments"], "each copy has its own")
        self.cabinets[0].GetParameters("Comments")[0].Definition.VariesAcrossGroups = False
        self.cabinets[0].GetParameters("Mark")[0].Definition.VariesAcrossGroups = False       # Revit's own number is each one's own
        self.start(self.curves, self.cabinets)
        self.assertEqual(self.show()["categories"][0]["option_groups"], [{"label": "Numbering", "names": ["Mark"]}])

    def test_a_parameter_that_only_sounds_like_the_number_does_not_come_first(self):
        for door in self.doors.values():
            door.Parameters.append(Parameter("Number", ""))
        self.start(self.curves, list(self.doors.values()))
        self.assertEqual(self.show()["categories"][0]["parameter"], "Mark")

    def test_what_is_wrong_leaves_the_rest_of_the_window_as_it_was(self):
        self.start(self.curves, self.cabinets)
        model = self.refused("whole number", categories={"Casework": {"parameter": "Mark", "start": "x"}})
        entry = model["categories"][0]
        self.assertEqual((entry["parameter"], entry["start_problem"]), ("Mark", model["numbering_error"]))
        self.assertEqual([(row["current"], row["proposed"]) for row in model["rows"]], [("C3", None), ("C2", None), ("C1", None)])


    def test_settings_that_make_no_sense_do_no_harm(self):
        self.start(self.curves, self.cabinets)
        self.assertEqual(self.show(categories={"Casework": "x", "Doors": None})["values"], ["1", "2", "3"])
        self.assertEqual(self.show(categories={"Casework": {"padding": 5000}})["values"][0], "00000001")
        self.assertEqual(self.show(categories={"Casework": {"padding": -5}})["values"][0], "1")


class RoomDoorTests(PlanCase):
    def numbered_from_rooms(self, **settings):
        return dict(settings, categories={"Doors": {"parameter": "Mark", "source": "room"}})

    def test_the_doors_come_along_with_their_rooms_and_take_the_new_numbers(self):
        Thing(self.doc, "Opening", "OST_Doors", XYZ(9, 8), Mark="")             # filed under Doors and not a door
        self.start(self.curves, self.along)
        self.assertEqual(self.window.init_data()["room_derived"]["available"], 8)
        settings = {"pull_in_doors": True, "categories": {"Rooms": {"padding": 3}}}
        model = self.show(**settings)
        self.assertEqual(model["room_derived"]["pulled_in"], 8)
        order = [(row["category"], row["current"], row["proposed"]) for row in model["rows"]]
        self.assertEqual(order[:4], [("Rooms", "026", "001"), ("Doors", "12", "001"), ("Rooms", "024", "002"), ("Doors", "11", "002")])
        self.assertEqual([row["order"] is None for row in model["rows"][:2]], [False, True])
        self.assertIsNone(model["notice"], "a door next to its own room is no surprise")
        result = self.run_it(**settings)
        self.assertEqual((result["status"], result["summary"]), ("success", "Renumbered 13"))
        self.assertEqual(self.marks(), {"12": "001", "11": "002", "7": "003A", "8": "003B", "3": "004A", "4": "004B", "5": "004C",
                                        "9": "005", "1": "1"})
        self.assertEqual([room.Number for room in self.along], ["001", "002", "003", "004", "005"])

    def test_doors_alone_take_the_numbers_their_rooms_have(self):
        doors = [door for mark, door in self.doors.items() if mark != "1"]
        self.start(self.curves, doors)
        self.show(**self.numbered_from_rooms())
        self.assertEqual({row["current"]: row["proposed"] for row in self.show(**self.numbered_from_rooms())["rows"]}, {
            "12": "026", "11": "024", "7": "031A", "8": "031B", "3": "022A", "4": "022B", "5": "022C", "9": "019"})

    def test_nothing_of_one_list_is_left_in_the_next(self):
        self.start(self.curves, [self.doors["12"], self.doors["11"]])
        before = self.show()["rows"]
        self.assertTrue(all(row["cause"] and row["room_sides"] for row in self.show(**self.numbered_from_rooms())["rows"]))
        self.assertEqual(self.show()["rows"], before)

    def test_a_door_left_out_of_the_pick_keeps_its_letter(self):
        self.doors["3"].Parameters[0].value = "022A"
        self.start(self.curves, [self.doors["4"], self.doors["5"]])
        self.assertEqual([row["proposed"] for row in self.show(**self.numbered_from_rooms())["rows"]], ["022B", "022C"])

    def test_a_category_can_be_left_as_it_is(self):
        self.start(self.curves, self.along)
        model = self.show(pull_in_doors=True, categories={"Rooms": {"parameter": ""}})
        self.assertEqual([(entry["name"], entry["skipped"]) for entry in model["categories"]], [("Rooms", True), ("Doors", False)])
        # The doors still go by their rooms, which keep the numbers they have.
        self.assertEqual([(row["current"], row["proposed"], row["cause"]) for row in model["rows"][:2]], [("026", "", ""), ("12", "026", "Room 026")])
        self.refused("Choose a parameter", pull_in_doors=True, categories={"Rooms": {"parameter": ""}, "Doors": {"parameter": ""}})

    def test_a_start_that_is_no_number_is_refused_in_a_category_too(self):
        self.start(self.curves, self.along)
        self.refused("whole number", pull_in_doors=True, categories={"Rooms": {"parameter": "Number", "start": "x"}})
        # A door that takes its room's number has no start of its own.
        self.assertTrue(self.show(pull_in_doors=True, categories={"Doors": {"parameter": "Mark", "start": "x"}})["apply_enabled"])

    def test_a_room_lends_its_number_and_not_what_is_written_elsewhere(self):
        self.along[0].Parameters.append(Parameter("Comments", ""))
        self.start(self.curves, self.along[:1])
        model = self.show(pull_in_doors=True, categories={"Rooms": {"parameter": "Comments", "start": 301}})
        self.assertEqual([(row["proposed"], row["cause"]) for row in model["rows"]], [("301", ""), ("026", "Room 026")])

    def test_a_number_on_a_door_outside_the_run_is_pointed_out(self):
        self.start(self.curves, self.along[:1])
        model = self.show(pull_in_doors=True)
        self.assertEqual((model["rows"][1]["proposed"], model["notice"]), (
            "1", {"kind": "warn", "message": "1 is already the number of a door that isn't in this list, so two doors would share it.", "check": [self.doors["12"].Id.Value]}))
        self.doors["1"].status = {"New Construction": "Demolished"}
        self.start(self.curves, self.along[:1])
        self.assertIsNone(self.show(pull_in_doors=True)["notice"])

    def test_a_letter_on_a_door_that_cannot_be_written_is_taken(self):
        self.doors["3"].Parameters[0].value, self.doors["3"].Parameters[0].IsReadOnly = "022A", True
        self.start(self.curves, [self.doors["4"], self.doors["5"]])
        self.assertEqual([row["proposed"] for row in self.show(**self.numbered_from_rooms())["rows"]], ["022B", "022C"])

    def test_doors_that_are_not_there_do_not_count(self):
        self.doors["3"].DesignOption = types.SimpleNamespace(IsPrimary=False)
        self.doors["4"].status = {"New Construction": "Demolished"}
        self.start(self.curves, self.along[3:4])
        model = self.show(pull_in_doors=True)
        self.assertEqual([(row["current"], row["proposed"]) for row in model["rows"]], [("022", "1"), ("5", "1")])
        self.doors["3"].DesignOption.IsPrimary = True
        self.start(self.curves, self.along[3:4])
        self.assertEqual(len(self.show(pull_in_doors=True)["rows"]), 3)

    def test_a_part_of_a_door_is_not_a_door(self):
        self.doors["4"].SuperComponent = self.doors["3"]
        self.start(self.curves, self.along[3:4])
        self.assertEqual([row["current"] for row in self.show(pull_in_doors=True)["rows"]], ["022", "3", "5"])

    def test_something_filed_under_doors_that_is_none_has_no_room(self):
        shape = Thing(self.doc, "Opening", "OST_Doors", XYZ(9, 8), Mark="X")
        self.start(self.curves, [shape, self.doors["12"]])
        model = self.show(**self.numbered_from_rooms())
        self.assertEqual([entry["reason"] for entry in model["room_derived"]["skipped"]], ["no room on either side"])

    def test_a_door_without_a_place_goes_where_its_room_is(self):
        self.doors["7"].Location = None
        self.start(self.curves, self.along)
        model = self.show(pull_in_doors=True)
        self.assertEqual([(row["current"], row["proposed"]) for row in model["rows"] if row["cause"] == "Room 031 → 3"], [("7", "3A"), ("8", "3B")])

    def test_the_doors_that_come_along_can_change_with_the_convention(self):
        self.doors["12"].Parameters.append(Parameter("Hardware", ""))
        self.start(self.curves, self.along[:1])
        chosen = {"Doors": {"parameter": "Hardware"}}
        self.assertEqual(self.show(pull_in_doors=True, categories=chosen)["categories"][1]["parameter"], "Hardware")
        for mark in ("7", "3", "4"):                # with "12", all that open out of the corridor
            self.doors[mark].Parameters.append(Parameter("Hardware", ""))
        self.start(self.curves, [self.corridor])
        self.assertTrue(self.show(pull_in_doors=True, room_convention="from", categories=chosen)["apply_enabled"])
        model = self.refused("^Hardware is no longer on all of these Doors. Choose another parameter.$",
                             pull_in_doors=True, room_convention="to", categories=chosen)
        self.assertEqual((model["categories"][1]["parameter"], model["numbering_field"]), (None, "parameter"))
        self.assertEqual(self.run_it(pull_in_doors=True, room_convention="to")["status"], "success")

    def test_a_category_that_is_left_as_it_is_can_have_anything_in_its_other_fields(self):
        self.start(self.curves, self.along)
        self.assertTrue(self.show(pull_in_doors=True, categories={"Rooms": {"parameter": "", "start": "x"}})["apply_enabled"])

    def test_the_numbers_that_the_run_itself_replaces_are_free(self):
        for mark, held in (("4", "022A"), ("5", "022B")):
            self.doors[mark].Parameters[0].value = held
        self.start(self.curves, [self.doors["3"], self.doors["4"], self.doors["5"]])
        model = self.show(**self.numbered_from_rooms())
        self.assertEqual([row["proposed"] for row in model["rows"]], ["022A", "022B", "022C"])
        self.assertIsNone(model["notice"], "and nobody else has them")

    def test_a_door_whose_mark_cannot_be_written_does_not_get_its_number_somewhere_else(self):
        door = self.doors["12"]
        door.Parameters[0].IsReadOnly, door.Parameters[1].value = True, "90 minute fire door"
        self.start(self.curves, self.along[:1])
        model = self.show(pull_in_doors=True)
        self.assertEqual({row["current"]: row["proposed"] for row in model["rows"]}, {"026": "1", "12": ""})
        self.assertEqual((model["categories"][1]["parameter"], model["categories"][1]["skipped"]), (None, True))
        self.start(self.curves, [door])
        self.refused("Choose a parameter")

    def test_a_door_in_another_option_has_no_say_and_gets_no_number(self):
        for mark in ("7", "8"):
            self.doors[mark].DesignOption = types.SimpleNamespace(IsPrimary=False)
        self.doors["8"].Parameters[0].value = "031"
        self.start(self.curves, [self.doors["7"], self.doors["12"]])
        model = self.show(**self.numbered_from_rooms())
        self.assertEqual({row["current"]: row["proposed"] for row in model["rows"]}, {"7": "", "12": "026"})
        self.assertRegex(model["room_derived"]["skipped"][0]["reason"], "design option that isn't the primary one")
        self.assertFalse(any(side["chosen"] for row in model["rows"] if row["current"] == "7" for side in row["room_sides"]))

    def test_a_number_from_a_room_that_changed_in_the_central_model_waits(self):
        self.doc.IsWorkshared, self.doc.updated = True, {self.along[0].Id.Value}
        self.start(self.curves, [self.doors["12"]])
        self.refused("^1 of the rooms and doors these numbers depend on has changed", **self.numbered_from_rooms())
        self.assertTrue(self.show()["apply_enabled"], "in order, it doesn't depend on the room")

    def test_a_number_in_order_that_another_door_has_is_pointed_out_too(self):
        self.start(self.curves, [self.doors["12"]])
        self.assertEqual(self.show()["notice"], {"kind": "warn", "message": "1 is already the number of a door that isn't in this list, so two doors would share it.",
                                                 "check": [self.doors["12"].Id.Value]})
        self.assertIsNone(self.show(categories={"Doors": {"start": 200}})["notice"])

    def test_several_numbers_that_other_doors_have_are_pointed_out_together(self):
        for mark, taken in zip(("4", "5"), ("1", "2")):
            self.doors[mark].Parameters[0].value = taken
        self.start(self.curves, [self.doors["12"], self.doors["11"]])
        self.assertEqual(self.show()["notice"]["message"], "1, 2 are already numbers of doors that aren't in this list, so doors would share them.")

    def test_which_side_counts_is_the_users_choice_and_a_door_without_a_room_says_why(self):
        self.start(self.curves, [self.doors["12"], self.doors["11"], self.doors["1"]])
        wanted = {"smaller": ["026", "024"], "to": ["026", None], "from": [None, "024"]}
        for convention, numbers in wanted.items():
            model = self.show(**self.numbered_from_rooms(room_convention=convention))
            by_door = {row["current"]: row["proposed"] for row in model["rows"]}
            for mark, number in zip(("12", "11"), numbers):
                if number:
                    self.assertEqual(by_door[mark], number, convention)
                else:
                    self.assertTrue(by_door[mark].startswith("100"), convention)
        self.doors["1"].rooms = {}
        model = self.show(**self.numbered_from_rooms())
        self.assertEqual([entry["reason"] for entry in model["room_derived"]["skipped"]], ["no room on either side"])
        self.assertEqual({row["current"]: row["proposed"] for row in model["rows"]}["1"], "")

    def test_a_door_that_only_has_a_room_on_the_other_side(self):
        self.start(self.curves, [self.doors["1"], self.doors["12"]])          # "1" opens into the corridor, from nowhere
        skipped = self.show(**self.numbered_from_rooms(room_convention="from"))["room_derived"]["skipped"]
        self.assertEqual([entry["reason"] for entry in skipped], ["no room on the side it opens out of, but there is one on the other"])

    def test_a_door_of_a_room_without_a_number_keeps_its_own(self):
        self.along[0].Parameters[0].value = ""
        self.start(self.curves, [self.doors["12"], self.doors["11"]])
        model = self.show(**self.numbered_from_rooms())
        self.assertEqual({row["current"]: row["proposed"] for row in model["rows"]}, {"12": "", "11": "024"})
        self.assertEqual([entry["reason"] for entry in model["room_derived"]["skipped"]], ["its room has no number"])

    def test_two_rooms_that_would_lend_one_number_are_refused(self):
        self.along[2].Parameters[0].value = "026"
        self.start(self.curves, [self.doors["12"], self.doors["7"]])
        self.refused("026", **self.numbered_from_rooms())

    def test_the_doors_are_read_in_the_views_phase(self):
        self.view.phase = revit.revit_families.Phase(self.doc, "Existing")
        self.start(self.curves, self.along)
        model = self.window.init_data()
        self.assertEqual((model["room_derived"]["phase"], model["room_derived"]["available"]), ("Existing", 0))
        self.view.phase = None          # then the project's last phase, and it says which that is
        self.start(self.curves, self.along)
        self.assertEqual(self.window.init_data()["room_derived"]["phase"], "Existing")

    def test_a_room_cannot_take_its_own_number_from_a_room(self):
        self.start(self.curves, self.along)
        model = self.show(categories={"Rooms": {"parameter": "Number", "source": "room"}})
        self.assertEqual((model["categories"][0]["source"], model["categories"][0]["can_derive"]), ("sequential", False))


class CommandTests(SheetCase):
    @contextlib.contextmanager
    def command(self, *picks, while_open=lambda window: None):
        """``main``, with a user who picks these and then does ``while_open`` in the window."""
        self.script.revit.uidoc = user(self.doc, picks)
        shown, results = [], []
        self.script.RenumberWindow.show = lambda window: (shown.append(window), while_open(window))
        self.script.show_result = lambda result, on_sheet: results.append(result)
        yield results
        self.assertEqual(self.doc.Application.DocumentChanged.handlers, [])

    def accept(self, window):
        self.assertEqual(window.execute(window.preview({"waypoint_rule": "crossings"})["revision"]), {"accepted": True})

    def test_a_run(self):
        with self.command(self.polyline, while_open=self.accept) as results:
            self.script.main()
        self.assertEqual([result["status"] for result in results], ["success"])
        self.assertEqual(self.alerts, [])

    def test_closing_the_window_does_nothing(self):
        with self.command(self.polyline) as results:
            self.script.main()
        self.assertEqual((results, self.alerts, self.doc.events), ([], [], []))

    def test_a_change_to_the_project_meanwhile_stops_the_run(self):
        def change(window):
            self.accept(window)
            self.doc.Application.DocumentChanged.fire(self.doc)
        with self.command(self.polyline, while_open=change) as results:
            self.script.main()
        self.assertEqual((results, self.doc.events), ([], []))
        self.assertIn("The project changed", str(self.alerts))

    def test_a_change_to_another_project_does_not(self):
        def change(window):
            self.doc.Application.DocumentChanged.fire(revit.Document("Another"))
            self.accept(window)
        with self.command(self.polyline, while_open=change) as results:
            self.script.main()
        self.assertEqual(len(results), 1)

    def test_what_stops_it_is_said(self):
        with self.command([CurveElement(self.doc, Line(inches(0, 0), inches(9, 0)))]) as results:
            self.script.main()
        self.assertIn("detail lines on the sheet itself", str(self.alerts))
        with self.command(self.script.InvalidOperationException()):
            self.script.main()
        self.assertIn("can't pick elements in this view", str(self.alerts))
        self.doc.IsReadOnly = True
        with self.command():
            self.script.main()
        self.assertIn("editable project", str(self.alerts))
        self.assertEqual(results, [])


if __name__ == "__main__":
    unittest.main()
