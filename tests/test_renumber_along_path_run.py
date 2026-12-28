"""Renumber Along Path, end to end on the stand-in Revit: the picks, the reading, the window's calls and the run.
What only Revit can answer is in the live list at the end of the tool's guide."""

from __future__ import annotations

import contextlib
import math
import types
import unittest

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

    def run_it(self, **settings):
        self.assertEqual(self.window.execute(settings), {"accepted": True})
        return self.script.writer.run(self.doc, self.window.pending)

    def refused(self, words, **settings):
        """These settings can't run, the model says why, and the project is as it was."""
        model = self.show(**settings)
        self.assertRegex(model["numbering_error"] or model["layout"]["error"] or "", words)
        self.assertFalse(model["apply_enabled"])
        self.assertIsNone(self.window.plan)
        answer = self.window.execute(settings)
        self.assertEqual((answer["accepted"], self.window.pending), (False, None))
        self.assertEqual(self.doc.events, [])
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

    def test_a_number_someone_elses_viewport_has_is_skipped_and_said(self):
        self.start(self.spline)             # 2, 1 and 4; the others have 3, 6 and 5
        model = self.show()
        self.assertEqual([row["proposed"] for row in model["rows"]], ["1", "2", "4"])
        self.assertEqual(model["notice"], {"kind": "info", "message": "3 is taken by a viewport not on the path, so the numbering skips it."})
        self.assertEqual(self.run_it()["status"], "success")
        self.assertEqual(self.numbered()["Lobby - North"], "3")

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
        self.assertEqual((model["state"]["waypoint_rule"], len(model["rows"])), ("crossings", 3))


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
        self.assertRegex(model["layout"]["error"], "would cover .*Lobby|would cover .*Reading")
        self.assertFalse(model["apply_enabled"])

    def test_a_picked_area_and_corner(self):
        self.assertRegex(self.show(arrange=True, bounds="picked")["layout"]["error"], "Pick the layout area first")
        model = self.window.pick_layout_area({"waypoint_rule": "crossings", "inset": 0})
        area = model["layout"]["preview"]
        self.assertEqual((area["area_label"], round(area["area_width"], 6), round(area["area_height"], 6)), ("Picked area", 29.5, 22.0))
        self.assertEqual((area["start_corner"], area["start_is_auto"]), ("tl", True))
        model = self.window.pick_start_corner(model["state"])
        self.assertEqual((model["layout"]["preview"]["start_corner"], model["layout"]["preview"]["start_is_auto"]), ("bl", False))
        self.assertEqual(self.window.hidden, 2)

    def test_escape_at_a_pick_changes_nothing(self):
        self.start(self.polyline, points=[inches(0, 0), self.cancel(), self.cancel()])
        before = self.show(waypoint_rule="crossings")
        self.assertEqual(self.window.pick_layout_area(before["state"]), before)
        self.assertEqual(self.window.pick_start_corner(before["state"]), before)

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

    def test_a_number_that_locked_while_the_window_was_open_stops_the_run(self):
        self.start(self.polyline)
        self.window.execute({"waypoint_rule": "crossings"})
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
        self.assertIn("Curves deleted: 1", result["log"])
        self.assertEqual(revit.of(self.doc, CurveElement), [first, second] + self.spline)
        first.Pinned, first.GroupId = False, second.Id
        self.assertEqual(self.script.reader.curves_to_delete(self.doc, [first]), ([], ["in a group"]))

    def test_the_lines_stay_when_not_asked(self):
        self.start(self.polyline)
        self.run_it(waypoint_rule="crossings")
        self.assertEqual(len(revit.of(self.doc, CurveElement)), 4)

    def test_what_someone_else_is_editing_stops_it_before_and_after(self):
        self.doc.IsWorkshared = True
        self.doc.owners[self.viewports["Lobby - North"].Id.Value] = "J. Rivera"
        self.start(self.polyline)
        self.refused("J. Rivera is editing 1 of", waypoint_rule="crossings")
        self.doc.owners.clear()
        self.window.execute({"waypoint_rule": "crossings"})
        self.doc.owners[self.polyline[0].Id.Value] = "J. Rivera"
        self.assertNotIn("editing", self.script.writer.run(self.doc, self.window.pending)["log"][0], "the line isn't being deleted")
        self.start(self.polyline)
        model = self.show(waypoint_rule="crossings", reversed=True, delete_paths=True)
        self.assertRegex(model["numbering_error"], "J. Rivera is editing 1")
        self.window.execute({"waypoint_rule": "crossings", "reversed": True})
        self.doc.owners[self.viewports["Lobby - East"].Id.Value] = "A. Chen"
        self.assertRegex(self.script.writer.run(self.doc, self.window.pending)["log"][0], "A. Chen is editing 1")

    def test_one_window_makes_one_run(self):
        self.start(self.polyline)
        self.window.execute({"waypoint_rule": "crossings"})
        with self.assertRaisesRegex(ValueError, "already been started"):
            self.window.execute({"waypoint_rule": "crossings"})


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
        with self.assertRaisesRegex(ValueError, r"no place along the path: Casework: Base Cabinet \[\d+\]$"):
            self.start([arc], self.cabinets)
        nowhere = Thing(self.doc, "Loose", "OST_Casework", Mark="")
        with self.assertRaisesRegex(ValueError, "Casework: Loose"):
            self.start(self.curves, [nowhere])
        nowhere.box = types.SimpleNamespace(Min=XYZ(1, 1), Max=XYZ(3, 3))
        self.assertIsNotNone(self.start(self.curves, [nowhere]))

    def test_two_at_the_same_place_are_pointed_out(self):
        Thing(self.doc, "Base Cabinet", "OST_Casework", XYZ(10, 7), Mark="", Comments="")
        self.start(self.curves, revit.of(self.doc, Thing))
        self.assertEqual(self.show()["notice"], {
            "kind": "warn", "message": "Two elements are at almost the same place along the path. Check their order."})


class ParameterTests(PlanCase):
    def test_only_what_every_element_can_take_is_offered(self):
        first, second, third = self.cabinets
        for cabinet in self.cabinets:
            cabinet.Parameters += [Parameter("Level", "1", read_only=True), Parameter("Count", 1, storage="Integer"), Parameter("Zone", "")]
        second.Parameters.append(Parameter("Comments", ""))             # two by one name can't be told apart
        third.Parameters[-1].IsReadOnly = True                          # Zone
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


class RoomDoorTests(PlanCase):
    def numbered_from_rooms(self, **settings):
        return dict(settings, categories={"Doors": {"parameter": "Mark", "source": "room"}})

    def test_the_doors_come_along_with_their_rooms_and_take_the_new_numbers(self):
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
        self.refused("Nothing is set to be numbered", pull_in_doors=True, categories={"Rooms": {"parameter": ""}, "Doors": {"parameter": ""}})

    def test_a_start_that_is_no_number_is_refused_in_a_category_too(self):
        self.start(self.curves, self.along)
        self.refused("whole number", pull_in_doors=True, categories={"Rooms": {"parameter": "Number", "start": "x"}})
        # A door that takes its room's number has no start of its own.
        self.assertTrue(self.show(pull_in_doors=True, categories={"Doors": {"parameter": "Mark", "start": "x"}})["apply_enabled"])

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
        self.assertEqual([entry["reason"] for entry in skipped], ["no room on the side it opens from, but there is one on the other"])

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
        self.view.phase = None
        self.start(self.curves, self.along)
        self.assertEqual(self.window.init_data()["room_derived"]["available"], 8)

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
        self.assertEqual(window.execute({"waypoint_rule": "crossings"}), {"accepted": True})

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
