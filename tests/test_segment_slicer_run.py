"""Segment Slicer, end to end on the stand-in Revit: the picks, the cuts, the window's calls and the run. What only Revit can
answer is in the live list at the end of the tool's guide."""

from __future__ import annotations

import math
import types
import unittest
from unittest import mock

from tests.support import revit_curves as revit
from tests.support.revit_curves import Dimension, NurbSpline, SketchPlane, Thing, XYZ
from tests.support.segment_slicer import Drawing, loaded, picker
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")


def shape(element):
    """A line's or an arc's ends, rounded, for comparing."""
    curve = element.GeometryCurve
    return tuple(round(value, 6) for end in (0, 1) for value in (curve.GetEndPoint(end).X, curve.GetEndPoint(end).Y))


def refuse():
    raise revit.InvalidOperationException("Not now.")


class ToolCase(unittest.TestCase):
    KIND, OVERLAPS = "detail", True

    def setUp(self):
        self.use(Drawing(self.KIND))

    def use(self, drawing):
        self.drawing, self.doc, self.alerts = drawing, drawing.doc, []
        context = loaded(PROFILE, self.doc, self.alerts, overlaps=self.OVERLAPS)
        self.script = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def open(self, targets, cutters):
        self.uidoc = types.SimpleNamespace(Selection=types.SimpleNamespace(GetElementIds=lambda: []))
        self.window = self.script.SegmentSlicerWindow(self.doc, self.uidoc, (targets, cutters))
        return self.window

    def square(self):
        """A line through a 10-foot square. (the line, the square's sides)"""
        return self.drawing.line(-5, 5, 15, 5), self.drawing.box(0, 0, 10, 10)

    def lines(self):
        return [element for element in self.doc.all() if isinstance(element, revit.CurveElement)]

    def connected(self, *picked):
        return self.script.curves.connected(self.doc, list(picked), self.script.curves.in_view(self.doc, self.drawing.view))

    def run_it(self, **settings):
        self.window.pending = None      # a new window, to the user
        model = self.window.preview(settings)
        self.assertEqual(self.window.execute(model["revision"]), {"accepted": True})
        return self.script.runner.run(self.doc, self.window.pending)

    def undone(self, words, **settings):
        """A run that fails: it says why, and the project is as it was."""
        before = dict(self.doc.elements)
        result = self.run_it(**settings)
        self.assertEqual((result["status"], result["summary"]), ("failed", "Nothing was changed"), result)
        self.assertRegex(" ".join(result["log"]), words)
        self.assertEqual(self.doc.elements, before)

    def why(self, target, cutters=None, **settings):
        """Why this curve stays as it is."""
        self.open([target], cutters or [self.drawing.line(5, -50, 5, 50)])
        model = self.window.preview(settings)
        self.assertFalse(model["can_run"], model["segments"])
        self.assertEqual({segment["state"] for segment in model["segments"]}, {"same"})
        return model["unchanged"][0]["reason"]


class SliceTests(ToolCase):
    def test_every_crossing_cuts_and_the_cutting_curves_stay(self):
        rows = [self.drawing.line(0, row, 12, row) for row in range(18)]
        blades = [self.drawing.line(4, -1, 4, 18), self.drawing.line(8, -1, 8, 18)]
        for line in rows:
            line.LineStyle = self.doc.styles[1]
        model = self.open(rows, blades).preview()
        self.assertEqual(model["counts"], {"targets": 18, "cutters": 2, "changed": 18, "cuts": 36, "new": 54, "deleted": 0, "gone": 0, "unchanged": 0})
        self.assertEqual((len(model["segments"]), len(model["cuts"])), (54, 36))
        result = self.run_it()
        self.assertEqual((result["status"], result["summary"]), ("success", "Sliced 18 curves and drew 54 new segments"))
        self.assertEqual(result["log"], ["Cuts: 36.", "New segments: 54.", "One Undo takes it all back."])
        left = self.lines()
        self.assertEqual((left[:2], len(left)), (blades, 56))
        self.assertEqual({line.LineStyle._name for line in left[2:]}, {"Medium Lines"})
        self.assertEqual(sorted(shape(line) for line in left[2:5]), [(0, 0, 4, 0), (4, 0, 8, 0), (8, 0, 12, 0)])
        self.assertEqual([event for event in self.doc.events if "delete" not in event], ["start Segment Slicer", "commit Segment Slicer", "one step: Segment Slicer"])

    def test_every_kind_of_curve_is_cut_along_itself(self):
        blade = self.drawing.line(0, -20, 0, 20)
        spline = self.drawing.draw(NurbSpline(XYZ(-6, 0), XYZ(-2, 9), XYZ(3, -9), XYZ(7, 2)))
        for target, count in ((self.drawing.arc(0, 0, 5), 2), (self.drawing.arc(0, 0, 6, 20, 160), 2), (self.drawing.arc(0, 0, 7, 200, 460), 3),
                              (self.drawing.ellipse(1, 0, 8, 3), 2), (spline, 2)):
            self.open([target], [blade])
            whole = target.GeometryCurve
            entry = self.window.selection.slices({"add_targets": False, "add_cutters": False}).targets[0]
            self.assertEqual(len(entry.segments), count, type(whole))
            self.assertAlmostEqual(sum(segment.Length for segment in entry.segments), whole.Length, places=3)
            for segment in entry.segments:
                middle = segment.Evaluate(segment.ComputeRawParameter(0.5), False)
                self.assertLess(whole.Project(middle).Distance, 1e-6)
            ends = [segment.GetEndPoint(end) for segment in entry.segments for end in (0, 1)]
            self.assertTrue(all(first.DistanceTo(second) < 1e-6 for first, second in zip(ends[1::2], ends[2::2])))

    def test_what_does_not_cut(self):
        target = self.drawing.line(0, 0, 10, 0)
        for blade in (self.drawing.line(0, -5, 0, 5), self.drawing.line(10, 0, 20, 0), self.drawing.line(2, 0, 7, 0), self.drawing.line(0, 0, 10, 0),
                      self.drawing.line(0, 1, 10, 1), self.drawing.line(0.0005, -5, 0.0005, 5), self.drawing.line(9.9995, -5, 9.9995, 5)):
            self.assertEqual(self.why(target, [blade]), "Not crossed by a cutting curve.", shape(blade))

    def test_two_cutting_curves_at_one_point_cut_once(self):
        self.open([self.drawing.line(0, 0, 10, 0)], [self.drawing.line(5, -5, 5, 5), self.drawing.line(0, -5, 10, 5), self.drawing.line(5.0004, -5, 5.0004, 5)])
        self.assertEqual(self.window.preview()["counts"]["cuts"], 1)

    def test_two_cuts_that_are_close_but_far_apart_along_the_curve(self):
        flat = self.drawing.ellipse(0, 0, 1000, 0.01, -90, 90)          # it comes back 0.0009 feet from where it was, two feet on
        target = self.open([flat], self.drawing.box(999, -10, 1010, 10)).preview({"mode": "outside"})
        self.assertEqual([segment["state"] for segment in target["segments"]], ["delete", "keep", "delete"])
        ring, almost = self.drawing.arc(0, 0, 5), self.drawing.arc(0, 0, 5, 0.005, 359.995)
        self.assertRegex(self.why(ring, [almost, self.drawing.line(-6, 0, -4, 0)]), "cut in only one place")
        self.assertRegex(self.why(ring, [self.drawing.arc(0, 0, 5), self.drawing.line(-6, 0, -4, 0)]), "cut in only one place")

    def test_where_revit_counts_from_does_not_matter(self):
        arc, turn = revit.Arc(XYZ(), 5, 4.0, 7.0, XYZ(1), XYZ(0, 1)), 2 * math.pi
        within = self.script.curves._within
        self.assertEqual([round(within(arc, value), 9) for value in (4.0, 5.0, 7.0, 0.5, 5.0 - turn, 1.0)], [4.0, 5.0, 7.0, round(0.5 + turn, 9), 5.0, round(1 + turn, 9)])
        if not self.OVERLAPS:
            return
        ring = revit.Arc(XYZ(), 5, 0.0, turn, XYZ(1), XYZ(0, 1))

        def stretch(start, end):
            ends = [types.SimpleNamespace(Type=kind, FirstParameter=at, SecondParameter=0.0) for kind, at in (("IntervalStart", start), ("IntervalEnd", end))]
            return types.SimpleNamespace(Result="Overlap", GetOverlaps=lambda: ends)
        for start, end, found in ((6.0, 0.5, ([], True)), (3.0, 3.0 - 1e-5, ([], True)), (3.0, 3.0, ([(3.0, 0.0)], False)), (3.0, 3.0 - 1e-12, ([(3.0 - 1e-12, 0.0)], False))):
            self.assertEqual(self.script.curves._overlaps(ring, stretch(start, end)), found, (start, end))

    def test_a_cutting_curve_that_runs_along_an_arc_past_its_start_does_not_cut(self):
        ring, blade = self.drawing.arc(0, 0, 5), self.drawing.arc(0, 0, 5, 200, 560 - 0.001)
        self.assertRegex(self.why(ring, [blade, self.drawing.line(4, 0, 6, 0)]), "cut in only one place")

    def test_a_cutting_curve_that_ends_on_a_curve_cuts_it(self):
        self.open([self.drawing.line(0, 0, 10, 0)], [self.drawing.line(4, 9, 4, 0)])
        self.assertEqual(self.window.preview()["cuts"], [[0, -9]])        # from the start of the first cutting curve

    def test_which_curves_stay_whole_and_why(self):
        draw = self.drawing
        pinned, grouped, special, hanging = (draw.line(0, row, 10, row) for row in range(4))
        pinned.Pinned, grouped.GroupId, special.CurveElementType = True, self.doc.ActiveView.Id, "RoomSeparation"
        hanging.attached = [Dimension(self.doc), Thing(self.doc, "Hidden", "OST_WeakDims")]
        sketch = draw.line(0, 5, 10, 5)
        sketch.Category = self.doc.category("OST_SketchLines")
        closed = draw.draw(NurbSpline(XYZ(), XYZ(20, 20), XYZ(20, -20), XYZ()))
        for target, words in ((pinned, "^Pinned"), (grouped, "^In a group or an array"), (special, "special lines can't be sliced"),
                              (sketch, "^Sketch lines"), (hanging, r"what is attached: 1 dimension\.$"), (closed, "^A closed spline"),
                              (draw.line(4.998, 0, 10, 0), "too short for Revit"),
                              (draw.arc(0, 0, 5), "cut in only one place")):
            self.assertRegex(self.why(target), words)
        locked = draw.line(0, 7, 10, 7)
        locked.tangent_locks = False, True
        self.assertRegex(self.why(locked), "^Locked at one end")
        self.doc.IsWorkshared, self.doc.borrowed = True, [locked.Id]
        self.assertEqual(self.why(locked), "Being edited by someone else.")
        with mock.patch.object(revit.Line, "Intersect", side_effect=revit.InvalidOperationException("No solution.")):
            self.assertEqual(self.why(draw.line(0, 0, 10, 0)), "Revit could not work out the crossings (No solution.).")
        with mock.patch.object(self.script.curves, "meet", lambda first, second: ([(5.0, 5.0)], False)), \
                mock.patch.object(revit.Line, "Evaluate", side_effect=revit.ArgumentException("Not on the curve.")):
            entry = self.script.reviews.Target.__new__(self.script.reviews.Target)
            with self.assertRaises(revit.ArgumentException):
                entry._cut(self.window.selection, draw.line(0, 0, 10, 0), revit.Line(XYZ(), XYZ(10)), [None])

    def test_a_curve_that_revit_will_not_cut_does_not_stop_the_others(self):
        bound = revit.Line.MakeBound

        def strict(curve, start, end):
            if end - start < revit.SHORT:
                raise revit.ArgumentException("Curve length is too small for Revit's tolerance.")
            return bound(curve, start, end)
        with mock.patch.object(revit.Line, "MakeBound", strict):
            model = self.open([self.drawing.line(4.998, 0, 10, 0), self.drawing.line(0, 1, 10, 1)], [self.drawing.line(5, -5, 5, 5)]).preview()
        self.assertEqual((model["counts"]["new"], model["unchanged"][0]["reason"]), (2, "One segment would be too short for Revit."))
        spline = self.drawing.draw(NurbSpline(XYZ(0, 0), XYZ(3, 1), XYZ(6, -1), XYZ(10, 0)))
        with mock.patch.object(NurbSpline, "Tessellate", side_effect=revit.InvalidOperationException("No.")):
            model = self.open([spline, self.drawing.line(0, 1, 10, 1)], [self.drawing.line(5, -5, 5, 5)]).preview()
        self.assertEqual((model["counts"]["new"], model["unchanged"][0]["reason"]), (2, "Revit gives nothing to draw."))
        self.assertEqual(model["segments"][0]["points"], [])

    def test_a_place_that_is_no_number_is_no_place(self):
        with mock.patch.object(revit, "meeting", lambda first, second: ([(float("nan"), XYZ(5))], [])):
            self.assertEqual(self.why(self.drawing.line(0, 0, 10, 0)), "Revit could not work out the crossings.")

    def test_the_others_are_sliced_and_the_result_says_which_were_not(self):
        rows = [self.drawing.line(0, row, 10, row) for row in range(4)]
        rows[1].Pinned = rows[2].Pinned = True
        self.open(rows, [self.drawing.line(5, -1, 5, 1.5)])
        self.assertEqual(self.window.preview()["unchanged"], [
            {"reason": "Pinned. Unpin first.", "uncut": False, "ids": [rows[1].Id.Value, rows[2].Id.Value]},
            {"reason": "Not crossed by a cutting curve.", "uncut": True, "ids": [rows[3].Id.Value]}])
        result = self.run_it()
        self.assertEqual((result["status"], result["summary"], result["counts"]), ("partial", "Sliced 1 curve and drew 2 new segments", {"ok": 1, "warn": 2, "fail": 0}))
        self.assertIn("2 curves stay as they are: Pinned. Unpin first. (IDs {}, {})".format(rows[1].Id.Value, rows[2].Id.Value), result["log"])
        self.assertIn("1 curve stays as it is: Not crossed by a cutting curve. (ID {})".format(rows[3].Id.Value), result["log"])
        self.assertEqual([item["label"] for item in result["items"]], ["Segment of ID {}".format(rows[0].Id.Value)] * 2)

    def test_curves_that_nothing_crosses_are_no_trouble(self):
        self.open([self.drawing.line(0, 0, 10, 0), self.drawing.line(0, 9, 10, 9)], [self.drawing.line(5, -1, 5, 1)])
        self.window.preview()
        self.assertEqual(self.run_it()["status"], "success")

    def test_a_curve_in_both_sets_only_cuts(self):
        across, down = self.drawing.line(-5, 0, 5, 0), self.drawing.line(0, -5, 0, 5)
        model = self.open([across, down], [down]).preview()
        self.assertEqual((model["both"], model["counts"]["targets"], model["counts"]["new"]), (1, 1, 2))
        self.run_it()
        self.assertIn(down, self.lines())


class OlderSliceTests(SliceTests):
    """The same on a Revit before 2026."""
    OVERLAPS = False


class ModelTests(ToolCase):
    KIND = "model"

    def test_segments_stay_on_the_curve_s_plane(self):
        target = self.drawing.line(0, 0, 10, 0)
        self.open([target], [self.drawing.line(5, -5, 5, 5)])
        self.run_it()
        self.assertEqual({(type(line).__name__, line.SketchPlane) for line in self.lines()}, {("ModelCurve", self.drawing.plane)})

    def test_curves_on_another_plane_are_neither_inside_nor_outside(self):
        target, box = self.square()
        above = SketchPlane(self.doc, XYZ(0, 0, 3))
        high = self.drawing.draw(revit.Line(XYZ(2, 2, 3), XYZ(4, 2, 3)), above)
        model = self.open([target, high], box).preview({"mode": "inside"})
        self.assertEqual((model["settings"]["mode"], model["boundary"]["curves"]), ("all", []))
        self.assertEqual(model["boundary"]["reason"], "Curve {} is not on the plane of the cutting curves, so it is neither inside nor outside.".format(high.Id.Value))
        side = self.drawing.draw(revit.Line(XYZ(0, 10, 3), XYZ(0, 0, 3)), above)
        self.assertIn("not all on one plane", self.open([target], box[:3] + [side]).preview()["boundary"]["reason"])

    def test_a_curve_that_stands_upright_is_not_sliced_unseen(self):
        upright = self.drawing.draw(revit.Line(XYZ(0, 0, -5), XYZ(0, 0, 5)))
        self.assertRegex(self.why(upright, [self.drawing.line(-5, 0, 5, 0)]), "^Upright on the plane")
        standing = self.drawing.draw(revit.Arc(XYZ(0, 0), 3, 0, 2 * math.pi, XYZ(1), XYZ(0, 0, 1)), SketchPlane(self.doc, XYZ(), XYZ(1), XYZ(0, 0, 1)))
        self.assertRegex(self.why(standing, [self.drawing.line(-5, 0, 5, 0)]), "^Upright on the plane")
        steep = self.drawing.draw(revit.Line(XYZ(0, 0, -5), XYZ(2, 0, 5)))
        self.assertTrue(self.open([steep], [self.drawing.line(1, -5, 1, 5)]).preview()["segments"])

    def test_chains_stay_in_their_design_option(self):
        first, second = self.drawing.line(0, 0, 5, 0), self.drawing.line(5, 0, 9, 0)
        second.DesignOption = Thing(self.doc, "Option 1", None)
        self.assertEqual(self.connected(first), ([first], 0))
        self.assertRegex(self.why(second, [self.drawing.line(7, -5, 7, 5)]), "^In the design option Option 1")

    def test_chains_go_on_across_planes_that_are_one(self):
        first = self.drawing.line(0, 0, 5, 0)
        same = self.drawing.draw(revit.Line(XYZ(5, 0), XYZ(9, 0)), SketchPlane(self.doc, XYZ(40, 7), XYZ(0, 1), XYZ(1)))
        tilted = SketchPlane(self.doc, XYZ(9, 0), XYZ(1), XYZ(0, 0.8, 0.6))
        self.drawing.draw(revit.Line(XYZ(9, 0), XYZ(12, 0)), tilted)
        self.assertEqual(self.connected(first), ([first, same], 0))
        self.drawing.draw(revit.Line(XYZ(0, 0, 0.0005), XYZ(-5, 0, 0.0005)), SketchPlane(self.doc, XYZ(0, 0, 0.0005)))
        self.assertEqual(self.connected(first), ([first, same], 0), "close to the plane is not on it")
        weird = self.drawing.line(9, 0, 9, 5)
        with mock.patch.object(type(weird), "GeometryCurve", property(lambda element: refuse() if element is weird else element.__dict__["curve"]), create=True):
            for line in self.lines():
                line.__dict__["curve"] = line.__dict__.get("GeometryCurve")
            self.assertEqual(self.connected(first), ([first, same], 0))


class FamilyTests(ToolCase):
    KIND = "symbolic"

    def test_segments_take_over_how_the_curve_shows(self):
        target = self.drawing.line(0, 0, 10, 0)
        target.Subcategory, target.visibility, target.IsDrawnInForeground = "Hidden Lines", "plan only", True
        self.open([target], [self.drawing.line(5, -5, 5, 5)])
        self.assertEqual(self.run_it()["status"], "success")
        made = self.lines()[1:]
        self.assertEqual([(line.Subcategory, line.visibility, line.IsDrawnInForeground) for line in made], [("Hidden Lines", "plan only", True)] * 2)

    def test_a_family_parameter_drives_the_new_lines_or_nothing_changes(self):
        target, driver = self.drawing.line(0, 0, 10, 0), types.SimpleNamespace(Definition=types.SimpleNamespace(Name="Show Front"))
        target.Parameters = [revit.Parameter("Visible", 1)]
        self.doc.FamilyManager.drives.append((target.Parameters[0], driver))
        self.open([target], [self.drawing.line(5, -5, 5, 5)])
        self.undone(r"^Visible of ID \d+ is driven by the family parameter Show Front, and Revit would not let it drive the new lines\.$")

    def test_reference_lines_stay_reference_lines(self):
        plane = self.drawing.plane
        target = revit.ModelCurve(self.doc, revit.Line(XYZ(), XYZ(10)), plane=plane)
        target.ChangeToReferenceLine()
        target.Subcategory, target.LineStyle = "Reference Lines", self.doc.styles[1]
        self.open([target], [self.drawing.line(5, -5, 5, 5)])
        self.assertEqual(self.run_it()["status"], "success")
        made = [line for line in self.lines() if type(line) is revit.ModelCurve]
        self.assertEqual([(line.IsReferenceLine, line.Subcategory, line.LineStyle) for line in made], [(True, None, self.doc.styles[0])] * 2)


class BoundaryTests(ToolCase):
    def test_either_side_can_go(self):
        for mode, states, kept in (("inside", ["keep", "delete", "keep"], [(-5, 5, 0, 5), (10, 5, 15, 5)]), ("outside", ["delete", "keep", "delete"], [(0, 5, 10, 5)])):
            self.use(Drawing())
            target, box = self.square()
            self.open([target], box)
            model = self.window.preview({"mode": mode})
            self.assertEqual([segment["state"] for segment in model["segments"]], states)
            self.assertEqual((model["boundary"]["valid"], len(model["boundary"]["curves"])), (True, 4))
            result = self.run_it(mode=mode)
            drawn, gone = ("2 new segments", "1 segment") if mode == "inside" else ("1 new segment", "2 segments")
            self.assertEqual((result["status"], result["summary"]), ("success", "Sliced 1 curve, drew {} and deleted {} {} the boundary".format(drawn, gone, mode)))
            self.assertEqual((self.lines()[:4], [shape(line) for line in self.lines()[4:]]), (box, kept))

    def test_a_curve_all_on_that_side_goes_whole(self):
        _, box = self.square()
        inside, outside = self.drawing.line(2, 2, 4, 2), self.drawing.arc(20, 20, 3)
        self.open([inside, outside], box)
        model = self.window.preview({"mode": "inside"})
        self.assertEqual((model["counts"]["gone"], model["counts"]["cuts"], model["counts"]["unchanged"]), (1, 0, 1))
        result = self.run_it(mode="inside")
        self.assertEqual(result["summary"], "Deleted 1 segment inside the boundary")
        self.assertIn("Curves deleted completely: 1.", result["log"])
        self.assertFalse(inside in self.lines() or outside not in self.lines())

    def test_a_curve_that_has_to_stay_stays_on_either_side(self):
        target, box = self.square()
        inside = self.drawing.line(2, 2, 4, 2)
        inside.Pinned = target.Pinned = True
        self.open([target, inside], box)
        for mode in ("inside", "outside"):
            model = self.window.preview({"mode": mode})
            self.assertEqual((model["can_run"], [segment["state"] for segment in model["segments"]]), (False, ["same", "same"]))

    def test_a_curve_that_has_to_stay_does_not_need_a_side(self):
        target, box = self.square()
        spline = self.drawing.draw(NurbSpline(XYZ(-5, 5), XYZ(2, 9), XYZ(8, 1), XYZ(15, 5)))
        spline.Pinned = True
        self.assertEqual(self.open([target, spline], box).preview({"mode": "inside"})["counts"]["deleted"], 1)

    def test_round_boundaries_and_what_crosses_them(self):
        ring, target = self.drawing.arc(0, 0, 5), self.drawing.arc(5, 0, 5)
        model = self.open([target], [ring]).preview({"mode": "inside"})
        self.assertEqual(sorted(segment["state"] for segment in model["segments"]), ["delete", "keep"])
        gone = next(segment for segment in model["segments"] if segment["state"] == "delete")
        middle = (gone["start"] + gone["end"]) / 2
        self.assertAlmostEqual(5 + 5 * math.cos(middle), 0)

    def test_why_there_is_no_inside(self):
        target, box = self.square()
        spline = self.drawing.draw(NurbSpline(XYZ(-5, 5), XYZ(2, 9), XYZ(8, 1), XYZ(15, 5)))
        closing = self.drawing.draw(NurbSpline(XYZ(0, 10), XYZ(-1, 7), XYZ(-1, 3), XYZ(0, 0)))
        bow = [self.drawing.line(*ends) for ends in ((0, 0, 10, 10), (10, 10, 10, 0), (10, 0, 0, 10), (0, 10, 0, 0))]
        twice = [self.drawing.arc(0, 0, 5, 0, 200), self.drawing.arc(0, 0, 5, 0, 200)]
        for targets, cutters, words in (([target], box[:3], "meet end to end in one closed loop"), ([target], box + self.drawing.box(20, 0, 30, 10), "more than one boundary"),
                                        ([target], box[:3] + [closing], "One of the cutting curves is a spline"), ([spline], box, "is a spline. Deleting a side works only with lines, arcs and ellipses"),
                                        ([target], bow, "cross each other"), ([target], twice, "run along each other"),
                                        ([target, self.drawing.line(2, 10, 8, 10)], box, "runs along the boundary, or too close to it")):
            model = self.open(targets, cutters).preview({"mode": "outside"})
            self.assertRegex(model["boundary"]["reason"], words)
            self.assertEqual((model["settings"]["mode"], model["counts"]["deleted"], self.window.review.mode), ("all", 0, "all"))
        with mock.patch.object(revit.Line, "Intersect", side_effect=revit.InvalidOperationException("No solution.")):
            self.assertRegex(self.open([target], box).preview()["boundary"]["reason"], r"could not check .*\(No solution\.\)")


    def test_the_curves_that_keep_a_side_from_being_deleted_are_named(self):
        rows = [self.drawing.line(-5, 5, 15, 5), self.drawing.line(2, 10, 8, 10), self.drawing.line(2, 0, 8, 0)]
        box = self.drawing.box(0, 0, 10, 10)
        boundary = self.open(rows, box).preview({"mode": "inside"})["boundary"]
        ids = [row.Id.Value for row in rows]
        self.assertEqual((boundary["ids"], boundary["reason"]), (ids[1:], "Curves {} and {} run along the boundary, or too close to it to tell which side they are on. "
                         "Move them, or use Pick again and leave them out.".format(*ids[1:])))
        self.assertEqual(self.open(rows[:1], box).preview({"mode": "inside"})["boundary"]["ids"], [])
        self.assertEqual(self.open(rows, box[:3]).preview({"mode": "inside"})["boundary"]["ids"], [], "the cutting curves are the reason")

    def test_a_boundary_that_crosses_itself_close_to_a_corner(self):
        start = -math.degrees(math.acos(0.999))
        flat = self.drawing.ellipse(0, 0, 1000, 0.01, start, 90)
        corner = flat.GeometryCurve.GetEndPoint(0)
        sides = [self.drawing.line(*ends) for ends in ((corner.X, corner.Y, corner.X, 5), (corner.X, 5, 0, 5), (0, 5, 0, 0.01))]
        model = self.open([self.drawing.line(500, -5, 500, 8)], [flat] + sides).preview({"mode": "outside"})
        self.assertRegex(model["boundary"]["reason"], "cross each other")

    def test_a_curve_that_comes_back_through_a_gap_in_the_boundary(self):
        flat = self.drawing.ellipse(0, 0, 1000, 0.01, -90, 90)
        sides = [self.drawing.line(*ends) for ends in (
            (999, -10, 1010, -10), (1010, -10, 1010, 10), (1010, 10, 999, 10), (999, 10, 999, 0.00055), (999, 0.00035, 999, -10))]
        model = self.open([flat], sides).preview({"mode": "outside"})
        self.assertRegex(model["boundary"]["reason"], "too close to it to tell")
        self.assertEqual(model["counts"]["deleted"], 0)

    def test_a_crossing_between_two_corners_is_a_crossing(self):
        points = [(-10, 0), (0.0009, 0), (10, -10), (0, -10), (0, 0.0009), (-10, 10)]
        sides = [self.drawing.line(*(a + b)) for a, b in zip(points, points[1:] + points[:1])]
        model = self.open([self.drawing.line(-8, 2, -6, 2)], sides).preview({"mode": "inside"})
        self.assertRegex(model["boundary"]["reason"], "cross each other")

    def test_sides_that_run_along_each_other_by_either_account(self):
        box = [self.drawing.arc(0, 0, 5, 0, 200), self.drawing.arc(0, 0, 5, 0, 200)]
        target, curves = self.drawing.line(-5, 2, 15, 2), self.script.curves
        with mock.patch.object(curves.geometry, "coincident_overlap", return_value=False):
            self.assertRegex(self.open([target], box).preview()["boundary"]["reason"], "run along each other")
        meet = curves.meet
        with mock.patch.object(curves, "meet", lambda first, second: (meet(first, second)[0], False)):
            self.assertRegex(self.open([target], box).preview()["boundary"]["reason"], "run along each other")

    def test_a_corner_that_is_slightly_open_or_overshot_is_a_corner(self):
        box = [self.drawing.line(*ends) for ends in ((0, 0, 10.0004, 0), (10, -0.0004, 10, 10), (10, 10, 0, 10), (0, 10.0004, 0, 0))]
        self.assertEqual(self.open([self.drawing.line(-5, 5, 15, 5)], box).preview()["boundary"]["reason"], "")


class OlderBoundaryTests(BoundaryTests):
    OVERLAPS = False


class ChainTests(ToolCase):
    def test_curves_that_touch_join_in_only_when_asked(self):
        target, box = self.square()
        after = self.drawing.line(15, 5, 25, 5)
        hidden = self.drawing.line(25, 5, 30, 5)
        hidden.out_of_view = True
        self.open([target], box[:1])
        model = self.window.preview()
        self.assertEqual([curve["id"] for curve in model["left_out"]["targets"]], [after.Id.Value])
        self.assertEqual({curve["id"] for curve in model["left_out"]["cutters"]}, {side.Id.Value for side in box[1:]})
        self.assertEqual(model["connected"], {"targets": {"found": 1, "stopped": 0}, "cutters": {"found": 3, "stopped": 0}})
        self.assertIn("a gap, a branch", model["boundary"]["reason"])
        model = self.window.preview({"mode": "outside", "add_targets": True, "add_cutters": True})
        self.assertEqual((model["left_out"], model["counts"]["targets"], model["counts"]["deleted"]), ({"targets": [], "cutters": []}, 2, 3))
        self.assertEqual([curve["connected"] for curve in model["cutters"]], [False, True, True, True])
        self.assertEqual([segment["connected"] for segment in model["segments"]], [False, False, False, True])

    def test_a_chain_stops_where_more_than_two_meet(self):
        first, second = self.drawing.line(0, 0, 5, 0), self.drawing.line(5, 0, 9, 0)
        self.drawing.line(9, 0, 12, 3), self.drawing.line(9, 0, 12, -3)
        self.assertEqual(self.connected(first), ([first, second], 1))


class WindowTests(ToolCase):
    def test_only_the_last_preview_can_run_and_only_once(self):
        target, box = self.square()
        self.open([target], box)
        shown = self.window.preview()
        self.window.preview({"mode": "inside"})
        for stale in (shown["revision"], None):
            with self.assertRaisesRegex(ValueError, "preview has changed"):
                self.window.execute(stale)
        with mock.patch.object(self.script.reviews, "Review", side_effect=RuntimeError("busy")), self.assertRaises(RuntimeError):
            self.window.preview()
        with self.assertRaisesRegex(ValueError, "preview has changed"):
            self.window.execute(self.window.revision)
        self.assertEqual(self.window.execute(self.window.preview()["revision"]), {"accepted": True})
        for again in (lambda: self.window.execute(self.window.revision), self.window.preview):
            with self.assertRaisesRegex(ValueError, "already been started"):
                again()

    def test_nothing_to_change_can_not_run(self):
        model = self.open([self.drawing.line(0, 0, 5, 0)], [self.drawing.line(9, 0, 9, 5)]).preview()
        with self.assertRaisesRegex(ValueError, "preview has changed"):
            self.window.execute(model["revision"])

    def test_settings_are_what_they_can_be(self):
        settings = self.script.reviews.settings_from
        for sent in (None, {}, {"mode": "both", "add_targets": 1, "add_cutters": "yes"}):
            self.assertEqual(settings(sent), {"mode": "all", "add_targets": False, "add_cutters": False})

    def test_the_picture_is_turned_the_way_the_view_is(self):
        view = self.doc.ActiveView
        view.RightDirection, view.UpDirection = XYZ(0, 1), XYZ(-1)
        view.ViewDirection = XYZ(0, 0, 1)
        self.open([self.drawing.line(0, 0, 10, 0)], [self.drawing.line(4, -5, 4, 5)])
        self.assertEqual([[round(value, 9) for value in point] for point in self.window.preview()["cuts"]], [[5, 0]])

    def test_a_view_without_directions_is_no_trouble(self):
        self.use(Drawing("model"))
        target, box = self.square()
        with mock.patch.object(revit.ViewPlan, "RightDirection", property(lambda view: refuse()), create=True):
            window = self.open([target], box)
        self.assertEqual(window.preview()["counts"]["new"], 3)

    def test_picking_again_is_over_once_a_run_has_started(self):
        target, box = self.square()
        self.open([target], box)
        self.window.execute(self.window.preview()["revision"])
        self.window.changed = True
        with self.assertRaisesRegex(ValueError, "already been started"):
            self.window.pick_again()
        self.assertTrue(self.window.changed)

    def test_picking_again(self):
        target, box = self.square()
        other, blade = self.drawing.line(0, 0, 10, 0), self.drawing.line(5, -5, 5, 5)
        self.open([target], box)
        shown = self.window.preview()
        picks = []
        self.uidoc.Selection.PickObjects = picker(picks, self.script.OperationCanceledException)
        self.assertEqual((self.window.pick_again(), self.window.hidden), ({"picked": False}, 1))
        self.assertEqual(self.window.review.for_page()["counts"], shown["counts"])
        picks.append(self.script.InvalidOperationException())
        with self.assertRaisesRegex(ValueError, "can't pick elements in this view"):
            self.window.pick_again()
        self.window.changed = True
        picks += [[other], [blade]]
        self.assertEqual((self.window.pick_again(), self.window.changed), ({"picked": True}, False))
        with self.assertRaisesRegex(ValueError, "preview has changed"):
            self.window.execute(shown["revision"])
        self.assertEqual(self.window.preview()["counts"]["new"], 2)


class RunTests(ToolCase):
    def setUp(self):
        ToolCase.setUp(self)
        target, box = self.square()
        self.open([target], box)

    def test_a_failure_leaves_everything(self):
        with mock.patch.object(self.doc.Create, "NewDetailCurve", staticmethod(lambda view, curve: None)):
            self.undone("did not draw one of the new lines")
        self.doc.failures = [("Segment Slicer", ("Error", "Can't keep elements joined."))]
        self.undone("Revit took the change back: Can't keep elements joined.")
        self.doc.failures = []
        with mock.patch.object(self.doc, "Delete", side_effect=RuntimeError("broken")):
            self.undone("Revit stopped the change: broken")

    def test_lines_that_change_while_revit_saves_them_undo_everything(self):
        def erase(name):
            self.lines()[-1].IsValidObject = False
        self.doc.at_commit = erase
        self.undone("changed or deleted while Revit saved them")

    def test_a_change_that_may_be_partly_there_is_not_called_undone(self):
        with mock.patch.object(self.doc.Create, "NewDetailCurve", staticmethod(lambda view, curve: None)), \
                mock.patch.object(revit.Transaction, "RollBack", return_value="Pending"):
            result = self.run_it()
        self.assertEqual((result["status"], result["summary"]), ("failed", "The change may be partly there"))

    def test_something_that_goes_unannounced_undoes_everything(self):
        self.doc.goes_too = [Thing(self.doc, "Tag", "OST_DetailComponentTags")]
        self.undone(r"^Revit would delete another element along with ID \d+\.$")

    def test_a_warning_is_told_and_keeps_the_work(self):
        self.doc.failures = [("Segment Slicer", ("Warning", "Line is slightly off axis."))]
        result = self.run_it()
        self.assertEqual((result["status"], result["counts"]["warn"], result["log"][0]), ("success", 1, "Revit warns: Line is slightly off axis."))


class CommandTests(ToolCase):
    def command(self, picks=(), selected=(), while_open=lambda window: window.execute(window.preview()["revision"])):
        """``main``, with a user who has these selected, picks these in turn, and then does ``while_open`` in the window."""
        self.results = []
        self.script.revit.uidoc = types.SimpleNamespace(Selection=types.SimpleNamespace(
            GetElementIds=lambda: [element.Id for element in selected], PickObjects=picker(list(picks), self.script.OperationCanceledException)))
        with mock.patch.object(self.script.SegmentSlicerWindow, "show", while_open, create=True), \
                mock.patch.object(self.script, "show_result", self.results.append):
            self.script.main()
        self.assertEqual(self.doc.Application.DocumentChanged.handlers, [])

    def test_what_is_selected_already_is_what_to_slice(self):
        target, box = self.square()
        self.command(selected=[target], picks=[box])
        self.assertEqual([result["summary"] for result in self.results], ["Sliced 1 curve and drew 3 new segments"])
        target, box = self.square()
        self.command(selected=[target, self.doc.ActiveView], picks=[[target], box])
        self.assertEqual(len(self.results), 1)

    def test_backing_out_does_nothing(self):
        target, box = self.square()
        for picks in ([], [[]], [[target]], [[target], []]):
            self.command(picks=picks)
        self.command(picks=[[target], box], while_open=lambda window: None)
        self.assertEqual((self.results, self.alerts, self.doc.events), ([], [], []))

    def test_what_stops_it_is_said(self):
        target, box = self.square()
        with self.assertRaisesRegex(AssertionError, "would not let the user pick"):
            self.command(picks=[[self.doc.ActiveView]])
        self.command(picks=[self.script.InvalidOperationException()])
        box[0].OwnerViewId = revit.NONE
        self.command(picks=[[target], box])
        self.doc.IsReadOnly = True
        self.command()
        for words, alert in zip(("can't pick elements in this view", "no longer has the plane", "Open an editable project or family"), self.alerts):
            self.assertIn(words, alert)
        self.assertEqual((len(self.alerts), self.results), (3, []))

    def test_a_project_that_changed_meanwhile_is_left_alone(self):
        target, box = self.square()

        def changed(window):
            window.execute(window.preview()["revision"])
            self.doc.Application.DocumentChanged.fire(self.doc)

        def another_option(window):
            window.execute(window.preview()["revision"])
            self.doc.edited_option = self.doc.ActiveView.Id
        for meanwhile in (changed, another_option):
            self.command(picks=[[target], box], while_open=meanwhile)
        self.assertEqual((self.results, self.doc.events, self.alerts), ([], [], [self.script.CHANGED] * 2))


if __name__ == "__main__":
    unittest.main()
