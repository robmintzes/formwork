"""Spline to Arcs, end to end on the stand-in Revit: the pick, the fit, the window's calls and the run. What only Revit can
answer is in the live list at the end of the tool's guide."""

from __future__ import annotations

import math
import types
import unittest
from unittest import mock

from tests.support import revit_curves as revit
from tests.support.revit_curves import Arc, CylindricalFace, DetailCurve, Edge, Dimension, Line, ModelCurve, NurbSpline, Parameter, SketchPlane, Solid, Thing, Wall, XYZ
from tests.support.spline_to_arcs import loaded
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")


class Knotted(NurbSpline):
    """Straight, but for a bend between knots that are very close together."""
    Knots = [0.0, 0.6, 0.6018, 0.6036, 0.6054, 0.6072, 3.0]

    def Evaluate(self, raw, normalized):
        return NurbSpline.Evaluate(self, raw, normalized) + XYZ(0, max(0.0, 1 - abs(raw - 0.6036) / 0.0036))


class Bumped(NurbSpline):
    """Straight, but for a bump between two of the 17 places where a piece is measured."""

    def Evaluate(self, raw, normalized):
        return NurbSpline.Evaluate(self, raw, normalized) + XYZ(0, 2 * max(0.0, 1 - abs(raw / 3.0 - 3 / 128) / 0.02))


def refuse(*args):
    raise revit.InvalidOperationException("Not now.")


class ToolCase(unittest.TestCase):
    def setUp(self):
        self.use(*revit.project())

    def use(self, doc, source, **options):
        self.doc, self.source, self.alerts = doc, source, []
        context = loaded(PROFILE, doc, self.alerts, **options)
        self.script = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.window = self.script.SplineToArcsWindow(doc, source)

    def of(self, kind):
        return [element for element in self.doc.all() if type(element) is kind]

    def walls(self, **choice):
        """What the page sends for walls of the project's first type on its first level."""
        offered = self.window.init_data()["walls"]
        return dict(offered["defaults"], **dict({
            "enabled": True, "type_id": offered["default_type_id"], "base_level_id": offered["default_level_id"], "top_level_id": None}, **choice))

    def dimensions(self, **choice):
        return dict(self.window.init_data()["dimensions"]["defaults"], **dict({"place_dimensions": True}, **choice))

    def run_it(self, **choice):
        self.window.pending = None      # a new window, to the user
        model = self.window.preview(**choice)
        self.assertEqual(self.window.execute(model["revision"]), {"accepted": True}, model["walls"])
        return self.script.runner.run(self.doc, self.window.pending)

    def undone(self, words, **choice):
        """A run that fails: it says why, and the project is as it was."""
        before = dict(self.doc.elements)
        result = self.run_it(**choice)
        self.assertEqual((result["status"], result["summary"]), ("failed", "Nothing was changed"), result)
        self.assertRegex(" ".join(result["log"]), words)
        self.assertEqual(self.doc.elements, before)
        return result


class FitTests(ToolCase):
    def test_every_piece_is_within_the_limits_and_the_chain_is_whole(self):
        model = self.window.preview()
        self.assertTrue(model["valid"] and model["can_run"])
        self.assertEqual((model["segments"][0]["a"], model["segments"][-1]["b"]), ([0, 0], [28, 6]))
        for left, right in zip(model["segments"], model["segments"][1:]):
            self.assertEqual(left["b"], right["a"])
        self.assertTrue(all(segment["deviation_in"] <= 0.5 for segment in model["segments"]))
        self.assertTrue(all(joint["kink_deg"] <= 10 for joint in model["joints"]))
        self.assertAlmostEqual(model["chain_length_ft"], sum(segment["length_ft"] for segment in model["segments"]))
        self.assertEqual(model["metrics"]["segment_count"], 8)

    def test_a_tighter_fit_has_more_pieces_and_a_looser_one_fewer(self):
        counts = [self.window.preview(fit={"tolerance_in": tolerance, "enforce_tangency": False})["metrics"]["segment_count"] for tolerance in (0.1, 0.5, 5)]
        self.assertEqual(counts, sorted(counts, reverse=True))
        self.assertEqual(len(set(counts)), 3)

    def test_joints_are_softened_only_when_asked(self):
        loose = {"tolerance_in": 6, "max_angle_deg": 1}
        rough = self.window.preview(fit=dict(loose, enforce_tangency=False))
        smooth = self.window.preview(fit=loose)
        self.assertGreater(rough["metrics"]["max_joint_angle_deg"], 1)
        self.assertGreater(smooth["metrics"]["segment_count"], rough["metrics"]["segment_count"])

    def test_a_straight_spline_becomes_a_line(self):
        self.use(self.doc, DetailCurve(self.doc, NurbSpline(XYZ(0, 0), XYZ(3, 3), XYZ(6, 6), XYZ(9, 9)), view=self.doc.ActiveView))
        model = self.window.preview()
        self.assertEqual([(segment["kind"], segment["radius_ft"]) for segment in model["segments"]], [("line", None)])
        self.assertEqual(self.window.init_data()["source"]["bends"], {"inflections": [], "peaks": []})
        self.assertRegex(self.run_it()["log"][0], "^Made: 0 arcs and 1 straight line")

    def test_a_fit_that_is_too_coarse_says_where_and_what_to_try(self):
        model = self.window.preview(fit={"tolerance_in": 0.05, "min_length_in": 120, "max_angle_deg": 1})
        self.assertFalse(model["valid"] or model["can_run"])
        self.assertEqual(model["message"], "3 places are outside the limits. The worst is piece 1.")
        worst = model["diagnosis"]["issues"][0]
        self.assertEqual((worst["kind"], worst["segment_index"], model["diagnosis"]["primary_segment"]), ("deviation", 0, 0))
        self.assertIn("from the spline", worst["title"])
        tried = self.window.preview(fit={"tolerance_in": 0.05, "enforce_tangency": False, worst["actions"][0]["setting"]: worst["actions"][0]["value"]})
        self.assertGreater(tried["metrics"]["segment_count"], model["metrics"]["segment_count"])
        with self.assertRaisesRegex(ValueError, "preview has changed"):
            self.window.execute(model["revision"])

    def test_the_shorter_piece_that_is_offered_works_for_all_of_them(self):
        limits = {"tolerance_in": 0.05, "min_length_in": 120}
        for more in ({}, {"enforce_tangency": False}):
            model = self.window.preview(fit=dict(limits, **more))
            action = [action for action in model["diagnosis"]["issues"][0]["actions"] if action["setting"] == "min_length_in"][0]
            self.assertTrue(self.window.preview(fit=dict(limits, min_length_in=action["value"], **more))["valid"], action)
        self.assertEqual(self.window.fit.settings["min_length_in"], action["value"])

    def test_the_greater_distance_that_is_offered_works_for_all_of_them(self):
        limits = {"tolerance_in": 0.05, "min_length_in": 60, "enforce_tangency": False}
        issues = self.window.preview(fit=limits)["diagnosis"]["issues"]
        self.assertGreater(len({round(issue["measured"], 3) for issue in issues}), 1)
        for issue in issues:
            action = [action for action in issue["actions"] if action["setting"] == "tolerance_in"][0]
            self.assertTrue(self.window.preview(fit=dict(limits, tolerance_in=action["value"]))["valid"], action)

    def test_a_joint_that_stays_too_sharp_is_named(self):
        model = self.window.preview(fit={"tolerance_in": 6, "min_length_in": 100, "max_angle_deg": 1})
        issues = {issue["kind"] for issue in model["diagnosis"]["issues"]}
        self.assertIn("tangency", issues)
        self.assertTrue(any(segment["invalid_tangency"] for segment in model["segments"]))

    def test_a_bend_between_the_places_measured_is_not_missed(self):
        self.use(self.doc, DetailCurve(self.doc, Bumped(XYZ(), XYZ(10), XYZ(20), XYZ(30)), view=self.doc.ActiveView))
        model = self.window.preview(fit={"enforce_tangency": False, "min_length_in": 1})
        self.assertGreater(model["metrics"]["segment_count"], 3)
        self.assertTrue(all(segment["invalid"] or segment["deviation_in"] <= 0.5 for segment in model["segments"]))
        coarse = self.window.preview(fit={"enforce_tangency": False, "min_length_in": 120})
        worst = max(coarse["segments"], key=lambda segment: segment["deviation_in"])
        self.assertAlmostEqual(worst["max_deviation_point"][0], 30 * 3 / 128)
        self.assertAlmostEqual(max(abs(place["deviation_in"]) for place in worst["profile"]), worst["deviation_in"], places=6)

    def test_a_bend_between_two_close_knots_is_not_missed(self):
        self.use(self.doc, DetailCurve(self.doc, Knotted(XYZ(), XYZ(33), XYZ(67), XYZ(100)), view=self.doc.ActiveView))
        model = self.window.preview(fit={"enforce_tangency": False})
        self.assertTrue(len(model["segments"]) > 1 or model["segments"][0]["deviation_in"] > 6, model["segments"])

    def test_an_arc_is_not_shorter_than_asked_either(self):
        curve = NurbSpline(XYZ(), XYZ(0.1, 0.25), XYZ(0.25, -1), XYZ(1, 0))
        self.use(self.doc, DetailCurve(self.doc, curve, view=self.doc.ActiveView))
        for shortest in (2, 5, 7, 8):
            model = self.window.preview(fit={"tolerance_in": 0.7, "min_length_in": shortest, "enforce_tangency": False})
            if model["metrics"]["segment_count"] > 1:
                self.assertGreaterEqual(model["metrics"]["shortest_segment_ft"] * 12, shortest - 1e-6)
        self.assertEqual(model["segments"][0]["stop_reason"] or "min_length", "min_length")

    def test_a_spline_with_many_control_points_is_checked_at_more_places(self):
        fitter = self.script.fitter
        for points, places in ((4, 256), (40, 320)):
            wave = NurbSpline(*[XYZ(index, index % 2) for index in range(points)])
            self.assertEqual(len(fitter.Fitter(wave, fitter.settings_from({}), "ft").checks), places - 1)

    def test_no_piece_is_shorter_than_asked_where_the_spline_runs_unevenly(self):
        uneven = NurbSpline(XYZ(), XYZ(0.1, 0.4), XYZ(0.2, 0.1), XYZ(0.4, 0.6), XYZ(20, 9), XYZ(24, -6))
        self.use(self.doc, DetailCurve(self.doc, uneven, view=self.doc.ActiveView))
        model = self.window.preview(fit={"tolerance_in": 0.05, "min_length_in": 12})
        self.assertGreater(model["metrics"]["segment_count"], 4)
        self.assertGreater(model["metrics"]["shortest_segment_ft"], 0.99)

    def test_a_distance_that_revit_cannot_measure_is_too_far(self):
        with mock.patch.object(Arc, "Distance", refuse):
            model = self.window.preview(fit={"min_length_in": 48})
        self.assertFalse(model["valid"])
        self.assertEqual({(segment["deviation_in"], segment["invalid_deviation"]) for segment in model["segments"]}, {(None, True)})
        slopes = NurbSpline.ComputeDerivatives

        def but_not_at_the_start(curve, parameter, normalized):
            return refuse() if parameter < 0.1 else slopes(curve, parameter, normalized)
        with mock.patch.object(NurbSpline, "ComputeDerivatives", but_not_at_the_start):
            self.assertEqual(len(self.window.init_data()["source"]["bends"]["inflections"]), 1)

    def test_settings_stay_within_their_limits(self):
        settings = self.window.preview(fit={"tolerance_in": 99, "min_length_in": -4, "max_angle_deg": "x", "enforce_tangency": None})["settings"]
        self.assertEqual(settings, {"tolerance_in": 6.0, "min_length_in": 1.0, "max_angle_deg": 10.0, "enforce_tangency": True})
        self.assertEqual(self.window.preview(fit={"tolerance_in": float("nan")})["settings"]["tolerance_in"], 0.5)

    def test_the_bends_are_where_the_spline_turns_and_is_tightest(self):
        bends = self.window.init_data()["source"]["bends"]
        self.assertEqual(len(bends["inflections"]), 1)
        x, y = bends["inflections"][0]["point"]
        self.assertAlmostEqual(x, 11.27, places=1)
        self.assertEqual([peak["tightest"] for peak in bends["peaks"]], [True, False])
        self.assertLess(bends["peaks"][0]["radius_ft"], bends["peaks"][1]["radius_ft"])

    def test_a_turned_view_is_drawn_the_way_it_looks(self):
        view = revit.ViewPlan(self.doc, "Turned", self.doc.ActiveView.GenLevel, right=XYZ(0, 1), up=XYZ(-1, 0))
        self.use(self.doc, DetailCurve(self.doc, NurbSpline(XYZ(0, 0), XYZ(8, 14), XYZ(16, -14), XYZ(28, 6)), view=view))
        last = self.window.preview()["segments"][-1]["b"]
        self.assertEqual([round(value, 9) for value in last], [6, -28])

    def test_a_view_without_directions_is_no_trouble(self):
        self.use(*revit.project("model"))
        with mock.patch.object(revit.ViewPlan, "RightDirection", property(lambda view: (_ for _ in ()).throw(revit.InvalidOperationException("No."))),
                               create=True):
            window = self.script.SplineToArcsWindow(self.doc, self.source)
        self.assertEqual(window.preview()["segments"][-1]["b"], [28, 6])

    def test_a_view_that_sees_the_plan_from_below_swaps_left_and_right(self):
        view = self.doc.ActiveView = revit.ViewPlan(self.doc, "Reflected", self.doc.ActiveView.GenLevel, right=XYZ(-1, 0), up=XYZ(0, 1))
        self.use(self.doc, DetailCurve(self.doc, NurbSpline(XYZ(0, 0), XYZ(8, 14), XYZ(28, 6)), view=view))
        self.assertTrue(self.window.init_data()["walls"]["plan_mirrored"])
        self.assertEqual(self.window.preview(walls=self.walls(exterior="left"))["walls"]["side"], -1)


class LineTests(ToolCase):
    def test_a_detail_spline_becomes_detail_arcs_in_its_view_with_its_style(self):
        self.source.LineStyle = self.doc.styles[1]
        result = self.run_it()
        self.assertEqual((result["status"], result["summary"]), ("success", "The spline is now 8 arcs"))
        made = self.of(DetailCurve)
        self.assertNotIn(self.source, made)
        self.assertEqual({type(line.GeometryCurve) for line in made}, {Arc})
        self.assertEqual({(line.LineStyle._name, line.OwnerViewId) for line in made}, {("Medium Lines", self.doc.ActiveView.Id)})
        self.assertEqual(result["select"], [line.Id for line in made])
        self.assertEqual(self.doc.events, ["start Spline to Arcs", "delete Lines", "commit Spline to Arcs", "one step: Spline to Arcs"])

    def test_a_model_spline_becomes_model_arcs_on_its_plane(self):
        self.use(*revit.project("model"))
        plane = self.source.SketchPlane
        self.run_it()
        self.assertEqual({line.SketchPlane for line in self.of(ModelCurve)}, {plane})

    def test_a_model_spline_keeps_its_workset(self):
        def shared():
            doc, source = revit.project("model")
            source.settings["ELEM_PARTITION_PARAM"].value, doc.active_workset, doc.IsWorkshared = 7, 3, True
            self.use(doc, source)
        shared()
        self.assertEqual(self.run_it()["status"], "success")
        self.assertEqual({line.WorksetId.IntegerValue for line in self.of(ModelCurve)}, {7})
        shared()
        draw = self.doc.Create.NewModelCurve

        def not_editable(curve, plane):
            made = draw(curve, plane)
            made.settings["ELEM_PARTITION_PARAM"].IsReadOnly = True
            return made
        self.doc.Create.NewModelCurve = not_editable
        result = self.run_it()
        self.assertEqual((result["status"], result["counts"]["warn"]), ("partial", 1))
        self.assertEqual(result["log"][0], "The new lines are not on the workset of the spline. Revit would not put them there.")
        shared()

        def moved(name):
            for line in self.of(ModelCurve):
                line.settings["ELEM_PARTITION_PARAM"].value = 3
        self.doc.at_commit = moved
        self.assertEqual((self.run_it()["status"], result["log"][0][:31]), ("partial", "The new lines are not on the wo"))

    def test_a_spline_that_someone_else_is_editing_is_refused(self):
        self.doc.IsWorkshared, self.doc.borrowed = True, [self.source.Id]
        self.assertEqual(self.script.lines.problem_with(self.doc, self.source), "This spline is being edited by someone else.")

    def test_a_spline_in_another_design_option_is_refused(self):
        self.use(*revit.project("model"))
        problem, option = self.script.lines.problem_with, Thing(self.doc, "Option 2", None)
        self.source.DesignOption = option
        self.assertEqual(problem(self.doc, self.source), "This spline is in the design option Option 2. Edit that option first.")
        self.doc.edited_option = option.Id
        self.assertIsNone(problem(self.doc, self.source))
        self.source.DesignOption = None
        self.assertRegex(problem(self.doc, self.source), "in the main model, and a design option is being edited")
        self.assertIsNone(problem(self.doc, DetailCurve(self.doc, NurbSpline(XYZ(), XYZ(5, 5), XYZ(9, 0)), view=self.doc.ActiveView)))

    def test_lines_that_change_while_revit_saves_them_undo_everything(self):
        def shorten(name):
            line = self.of(DetailCurve)[2]
            line.GeometryCurve = Line(line.GeometryCurve.GetEndPoint(0), XYZ(1, 1))

        def erase(name):
            self.of(DetailCurve)[2].IsValidObject = False

        def mirror(name):
            line = self.of(DetailCurve)[2]
            start, end, middle = [line.GeometryCurve.Evaluate(line.GeometryCurve.ComputeRawParameter(at), False) for at in (0, 1, 0.5)]
            line.GeometryCurve = Arc.Create(start, end, start + end - middle)
        for change in (shorten, erase, mirror):
            self.doc.at_commit = change
            self.undone("changed or deleted while Revit saved them")
            self.undone("changed or deleted while Revit saved them", walls=self.walls())
        self.doc.at_commit = None
        self.assertEqual(self.run_it()["status"], "success")

    def test_what_goes_with_the_spline_is_said_before_and_after(self):
        self.source.attached = [Dimension(self.doc), Thing(self.doc, "Lock", "OST_Constraints"), Thing(self.doc, "Lock", "OST_Constraints"),
                                Thing(self.doc, "Tag", "OST_DetailComponentTags"), Thing(self.doc, "Hidden", "OST_WeakDims"), Thing(self.doc, "Bare", None)]
        losses = "1 dimension and 2 locks or alignments, DetailComponentTags (1), Thing (1)"
        self.assertEqual(self.window.init_data()["source"]["losses"], losses)
        result = self.run_it()
        self.assertEqual(result["status"], "success")
        self.assertIn("Deleted with the spline: {}.".format(losses), result["log"])

    def test_nothing_goes_that_nobody_was_told_about(self):
        tag = Thing(self.doc, "Tag", "OST_DetailComponentTags")
        self.doc.goes_too = [tag]
        self.undone("^Revit would delete another element along with the spline\\.$")
        delete = self.doc.Delete

        def with_the_arcs(which):
            self.doc.goes_too = [] if isinstance(which, revit.ElementId) else [tag]
            return delete(which)
        with mock.patch.object(self.doc, "Delete", with_the_arcs):
            self.undone("^Revit would delete another element along with the lines it was built on\\.$", walls=self.walls(delete_arcs=True))

    def test_new_lines_that_go_with_the_spline_undo_everything(self):
        draw = self.doc.Create.NewDetailCurve
        self.doc.Create.NewDetailCurve = lambda view, curve: self.doc.goes_too.append(draw(view, curve)) or self.doc.goes_too[-1]
        self.undone("would delete the new lines along with the spline")

    def test_which_splines_are_refused(self):
        problem, view = self.script.lines.problem_with, self.doc.ActiveView
        closed = DetailCurve(self.doc, NurbSpline(XYZ(), XYZ(5, 5), XYZ(9, 0), XYZ()), view=view)
        pinned, grouped = (DetailCurve(self.doc, NurbSpline(XYZ(), XYZ(5, 5), XYZ(9, 0)), view=view) for _ in range(2))
        pinned.Pinned, grouped.GroupId = True, view.Id
        for element, words in ((closed, "closed"), (pinned, "pinned"), (grouped, "group or an array"),
                               (DetailCurve(self.doc, Line(XYZ(), XYZ(4)), view=view), "Pick a spline"), (view, "Pick a spline")):
            self.assertRegex(problem(self.doc, element) or "", words)
        self.assertIsNone(problem(self.doc, self.source))

    def test_a_failure_leaves_the_spline(self):
        with mock.patch.object(self.doc.Create, "NewDetailCurve", staticmethod(lambda view, curve: None)):
            self.undone("did not draw one of the new lines")
        self.doc.failures = [("Spline to Arcs", ("Error", "Can't keep elements joined."))]
        self.undone("Revit took the change back: Can't keep elements joined.")
        self.assertIn(self.source, self.doc.all())

    def test_a_change_that_may_be_partly_there_is_not_called_undone(self):
        for rolled_back in ({"return_value": "Pending"}, {"side_effect": RuntimeError("broken")}):
            self.use(*revit.project())
            with mock.patch.object(self.doc.Create, "NewDetailCurve", staticmethod(lambda view, curve: None)), \
                    mock.patch.object(revit.Transaction, "RollBack", **rolled_back):
                result = self.run_it()
            self.assertEqual((result["status"], result["summary"]), ("failed", "The change may be partly there"))
            self.assertRegex(result["log"][0], "^Revit did not confirm that it took everything back")

    def test_a_warning_is_told_and_keeps_the_work(self):
        self.doc.failures = [("Spline to Arcs", ("Warning", "Line is slightly off axis."))]
        result = self.run_it()
        self.assertEqual((result["status"], result["counts"]["warn"], result["log"][0]), ("success", 1, "Revit warns: Line is slightly off axis."))


class FamilyTests(ToolCase):
    def setUp(self):
        self.use(*revit.family())

    def test_the_arcs_take_over_how_the_spline_shows(self):
        width = types.SimpleNamespace(Definition=types.SimpleNamespace(Name="Show Front"))
        self.source.settings["GEOM_VISIBILITY_PARAM"].value = 4
        self.source.Subcategory, self.source.visibility, self.source.IsDrawnInForeground = "Hidden Lines", "plan only", True
        self.source.settings["IS_VISIBLE_PARAM"].value = 0
        self.doc.FamilyManager.drives.append((self.source.Parameters[0], width))
        result = self.run_it()
        made = self.of(revit.SymbolicCurve)
        self.assertEqual((result["summary"], len(made)), ("The spline is now 4 arcs", 4))
        self.assertEqual({(line.Subcategory, line.visibility, line.IsDrawnInForeground, line.settings["IS_VISIBLE_PARAM"].value) for line in made},
                         {("Hidden Lines", "plan only", True, 0)})

    def test_a_parameter_that_drives_the_spline_drives_the_arcs(self):
        parameter, driver = self.source.Parameters[0], types.SimpleNamespace(Definition=types.SimpleNamespace(Name="Show Front"))
        self.doc.FamilyManager.drives.append((parameter, driver))
        result = self.run_it()         # the new lines have no parameter by the spline's own definition
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["log"][0], "Visible is no longer driven by the family parameter Show Front. Link it again on the new lines.")
        self.use(*revit.family())
        shared = self.source.Parameters[0].Definition
        self.doc.FamilyManager.drives.append((self.source.Parameters[0], driver))
        draw = self.doc.FamilyCreate.NewSymbolicCurve

        def with_the_parameter(curve, plane):
            made = draw(curve, plane)
            made.Parameters[0].Definition = shared
            return made
        self.doc.FamilyCreate.NewSymbolicCurve = with_the_parameter
        self.assertEqual(self.run_it()["status"], "success")
        self.assertEqual(len(self.doc.FamilyManager.drives), 5)

    def test_a_setting_that_is_right_already_is_left_alone(self):
        def strict(line, name, value):
            if name in ("IsDrawnInForeground", "ReferenceType") and name in line.__dict__:
                refuse()
            line.__dict__[name] = value
        with mock.patch.object(revit.SymbolicCurve, "__setattr__", strict, create=True):
            self.assertEqual(self.run_it()["status"], "success")

    def test_geometry_that_hangs_on_the_spline_keeps_it(self):
        self.source.attached = [Thing(self.doc, "Extrusion", "OST_GenericModel"), Thing(self.doc, "Bare", None)]
        self.assertRegex(self.script.lines.problem_with(self.doc, self.source), r"would delete them: GenericModel \(1\), Thing \(1\)\.$")
        self.source.attached, self.source.IsReferenceLine = [], True
        model = ModelCurve(self.doc, self.source.GeometryCurve, plane=self.source.SketchPlane)
        model.IsReferenceLine = True
        self.assertRegex(self.script.lines.problem_with(self.doc, model), "reference line")

    def test_a_model_line_s_reference_setting_goes_along(self):
        plane, curve = self.source.SketchPlane, NurbSpline(XYZ(0, 0), XYZ(2, 3), XYZ(4, 3), XYZ(6, 0))
        draw = self.doc.FamilyCreate.NewModelCurve

        def with_the_parameter(curve, plane):
            made = draw(curve, plane)
            made.settings["ELEM_REFERENCE_NAME"] = Parameter("Reference", 14)
            made.settings["ELEM_REFERENCE_NAME"].AsInteger = lambda: made.settings["ELEM_REFERENCE_NAME"].value
            made.settings["ELEM_REFERENCE_NAME"].refuses = self.refuses
            return made
        self.doc.FamilyCreate.NewModelCurve = with_the_parameter
        for self.refuses, status in ((False, "success"), (True, "partial")):
            source = with_the_parameter(curve, plane)
            source.settings["ELEM_REFERENCE_NAME"].value = 13
            self.window = self.script.SplineToArcsWindow(self.doc, source)
            result = self.run_it()
            self.assertEqual(result["status"], status, result["log"])
            made = [self.doc.GetElement(key) for key in result["select"]]
            self.assertEqual({line.settings["ELEM_REFERENCE_NAME"].value for line in made}, {14 if self.refuses else 13})
        self.assertEqual(result["log"][0], "The new lines have another Reference setting than the spline. Revit would not carry it over.")

    def test_a_hidden_dimension_that_revit_makes_meanwhile_does_not_stop_the_run(self):
        draw = self.doc.FamilyCreate.NewSymbolicCurve
        self.doc.FamilyCreate.NewSymbolicCurve = lambda curve, plane: (
            self.source.attached.append(Thing(self.doc, "Hidden", "OST_WeakDims")) or draw(curve, plane))
        self.assertEqual(self.run_it()["status"], "success")

    def test_something_that_goes_unannounced_stops_the_run(self):
        self.doc.goes_too = [Thing(self.doc, "Extrusion", "OST_GenericModel")]
        self.undone("Revit would delete another element along with the spline")

    def test_walls_and_dimensions_are_for_projects(self):
        offered = self.window.init_data()
        self.assertEqual((offered["walls"]["available"], offered["dimensions"]["available"]), (False, False))
        self.assertRegex(offered["walls"]["reason"] + offered["dimensions"]["reason"], "not in a family.*projects only")
        self.assertEqual(self.window.preview(dimensions=self.dimensions())["dimension_plan"]["radial"], [])
        self.assertFalse(self.window.preview(walls={"enabled": True, "type_id": 1, "location_line": 0, "exterior": "left"})["can_run"])


class WallTests(ToolCase):
    def test_a_wall_stands_on_every_arc_where_the_preview_shows_it(self):
        choice = self.walls(location_line=2)
        drawn = self.window.preview(walls=choice)["walls"]
        self.assertFalse(drawn["arcs_go"])
        result = self.run_it(walls=choice)
        walls = self.of(Wall)
        self.assertEqual((result["summary"], result["select"]), ("The spline is now 8 arcs and 8 walls", [wall.Id for wall in walls]))
        self.assertEqual((len(drawn["walls"]), drawn["problems"], drawn["broken"], drawn["width_ft"]), (8, [], [], 0.40625))
        for wall, entry in zip(walls, drawn["walls"]):
            start = wall.Location.Curve.GetEndPoint(0)
            self.assertAlmostEqual(start.X, entry["a"][0])
            self.assertAlmostEqual(start.Y, entry["a"][1])
            self.assertEqual(wall.settings["WALL_KEY_REF_PARAM"].value, 2)
        self.assertEqual(self.doc.events[0::2], ["start Spline to Arcs", "commit Spline to Arcs"])

    def test_the_exterior_is_on_the_side_that_was_chosen(self):
        for exterior, flipped in (("left", False), ("right", True)):
            self.use(*revit.project())
            self.run_it(walls=self.walls(exterior=exterior, location_line=3))
            self.assertEqual({wall.flipped for wall in self.of(Wall)}, {flipped})

    def test_the_arcs_can_go_and_the_walls_stay(self):
        self.assertTrue(self.window.preview(walls=self.walls(delete_arcs=True))["walls"]["arcs_go"])
        result = self.run_it(walls=self.walls(delete_arcs=True))
        self.assertEqual((result["summary"], self.of(DetailCurve)), ("The spline is now 8 walls", []))
        self.assertIn("Fitted: 8 arcs.", result["log"])
        self.assertIn("Arcs: deleted after the walls were built and checked.", result["log"])

    def test_up_to_a_level_and_without_joins(self):
        levels = {level["name"]: level["id"] for level in self.window.init_data()["walls"]["levels"]}
        result = self.run_it(walls=self.walls(top_mode="level", top_level_id=levels["Level 2"], top_offset_ft=-1, base_offset_ft=0.5, join=False))
        wall = self.of(Wall)[0]
        self.assertEqual((wall.settings["WALL_HEIGHT_TYPE"].value.Value, wall.settings["WALL_TOP_OFFSET"].value, wall.joins, wall.bottom),
                         (levels["Level 2"], -1, [False, False], 0.5))
        self.assertIn("Top: up to Level 2, offset -1'-0\".", result["log"])

    def test_what_cannot_be_built_is_said_and_drawn(self):
        thick = revit.WallType(self.doc, "Thick", 12.0)
        fields = [None, "height_ft", None, "type_id", "base_level_id", "top_level_id"]
        for choice, words, broken in ((dict(type_id=thick.Id.Value), "Wall 2: the arc's radius is", True), (dict(height_ft=0), "height must be more than 0", False),
                                      (dict(type_id=None), "could not be read", False), (dict(type_id=self.doc.ActiveView.Id.Value), "no longer in the project", False),
                                      (dict(base_level_id=thick.Id.Value), "base level is no longer", False),
                                      (dict(top_mode="level", top_level_id=self.walls()["base_level_id"]), "must be above the base", False)):
            model = self.window.preview(walls=self.walls(**choice))
            self.assertRegex(" ".join(model["walls"]["problems"]), words)
            self.assertEqual(model["walls"]["field"], fields.pop(0), choice)
            self.assertEqual((model["can_run"], bool(model["walls"]["broken"])), (False, broken), choice)

    def test_a_wall_that_lands_elsewhere_undoes_everything(self):
        self.doc.moves_walls = 0.1
        self.undone(r"^Wall 1: its .* is 0'-1 1/4\" off its arc", walls=self.walls())
        self.doc.moves_walls = 0.0
        with mock.patch.object(Wall, "GetGeometryObjectFromReference", lambda wall, reference: None):
            self.undone("side faces could not be measured", walls=self.walls())
        self.doc.refuses_walls = "The wall is too short."
        self.undone("too short", walls=self.walls())
        self.doc.refuses_walls = None
        with mock.patch.object(Wall, "get_Parameter", lambda wall, which: None):
            self.undone("would not set the location line", walls=self.walls())

    def test_a_wall_that_moves_when_it_is_joined_undoes_everything(self):
        def shift(name):
            for wall in self.of(Wall):
                wall.shift = 0.1
        self.doc.at_commit = shift
        for delete_arcs in (False, True):
            self.undone(r"^Wall 1: its .* is 0'-1 1/4\" off its arc", walls=self.walls(delete_arcs=delete_arcs))
            self.assertEqual(self.doc.events[-2], "commit Spline to Arcs")

        def erase(name):
            self.of(Wall)[2].IsValidObject = False
        self.doc.at_commit = erase
        self.undone("Wall 3: .*could not be measured", walls=self.walls())

    def test_a_wall_that_revit_makes_longer_or_shorter_is_named(self):
        def shorten(name):
            curve = self.of(Wall)[0].Location.Curve
            low, high = curve.angles
            curve.angles, curve.Length = (low, high - (high - low) * 0.2), curve.Length * 0.8
        self.doc.at_commit = shorten
        result = self.run_it(walls=self.walls())
        self.assertEqual((result["status"], len(self.of(Wall))), ("partial", 8), result["log"])
        self.assertRegex(result["log"][0], r"^Wall 1: it is \S+ \S+ long, and the preview shows \S+ \S+\. Revit may have joined it")

    def test_a_type_with_layers_that_change_on_the_way_up_is_left_out(self):
        choice = self.walls()
        self.doc.default_wall.varies = True
        self.assertEqual([entry["name"] for entry in self.window.init_data()["walls"]["types"]], ['Möbel - 6"'])
        model = self.window.preview(walls=choice)
        self.assertFalse(model["can_run"])
        self.assertRegex(" ".join(model["walls"]["problems"]), "or they change with its height")

    def test_only_basic_walls_with_layers_are_offered_and_the_usual_one_first(self):
        offered = self.window.init_data()["walls"]
        self.assertEqual([entry["name"] for entry in offered["types"]], ['Interior - 4 7/8" Partition', 'Möbel - 6"'])
        self.assertEqual(offered["default_type_id"], self.doc.default_wall.Id.Value)
        self.assertEqual([round(value, 6) for value in offered["types"][1]["location_ft"]], [0, -0.05, 0.25, -0.25, 0.15, -0.25])
        self.doc.default_wall = None
        self.assertEqual(self.window.init_data()["walls"]["default_type_id"], offered["types"][0]["id"])

    def test_where_walls_can_stand(self):
        self.doc.ActiveView.GenLevel = None
        self.assertRegex(self.window.init_data()["walls"]["reason"], "no level")
        doc, source = revit.project("model")
        source.SketchPlane = SketchPlane(doc, XYZ(0, 0, 12.5))
        self.use(doc, source)
        offered = self.window.init_data()["walls"]
        nearest = [level["name"] for level in offered["levels"] if level["id"] == offered["default_level_id"]]
        self.assertEqual((offered["available"], nearest), (True, ["Level 2"]))
        source.SketchPlane = SketchPlane(doc, y=XYZ(0, 0, 1))
        self.use(doc, source)
        self.assertRegex(self.window.init_data()["walls"]["reason"], "not on a horizontal plane")


class DimensionTests(ToolCase):
    def placed(self):
        return self.of(revit.RadialDimension), self.of(revit.ArcLengthDimension)

    def test_on_the_arcs(self):
        types_ = self.window.init_data()["dimensions"]
        choice = self.dimensions(arc_length=True, radial_type_id=types_["radial_types"][0]["id"])
        plan = self.window.preview(dimensions=choice)["dimension_plan"]
        result = self.run_it(dimensions=choice)
        radial, lengths = self.placed()
        self.assertEqual((len(radial), len(lengths)), (len(plan["radial"]), len(plan["arc_length"])))
        self.assertEqual({dimension.DimensionType._name for dimension in radial}, {'Radius - 3/32"'})
        self.assertEqual({dimension.view for dimension in radial}, {self.doc.ActiveView})
        self.assertIn("Dimensions: {0} of {0} placed.".format(len(radial) + len(lengths)), result["log"])
        for dimension in lengths:       # a foot out from the arc
            arc = self.doc.GetElement(dimension.reference.ElementId).GeometryCurve
            self.assertAlmostEqual(dimension.arc.Radius, arc.Radius + 1)

    def test_on_the_walls_when_the_arcs_go_after_the_walls_are_committed(self):
        for face, side in (("exterior", "Exterior"), ("interior", "Interior")):
            self.use(*revit.project())
            choice = dict(walls=self.walls(delete_arcs=True), dimensions=self.dimensions(arc_length=True, wall_face=face))
            plan = self.window.preview(**choice)["dimension_plan"]
            result = self.run_it(**choice)
            radial, lengths = self.placed()
            self.assertEqual((result["status"], len(radial), len(lengths)), ("success", len(plan["radial"]), len(plan["arc_length"])), result)
            self.assertEqual({dimension.reference.what for dimension in radial + lengths}, {side})
            for dimension, entry in zip(radial, plan["radial"]):
                wall = self.doc.GetElement(dimension.reference.ElementId)
                self.assertAlmostEqual(wall.faces()[side].curve.Radius, entry["radius_ft"])
            self.assertEqual(self.doc.events[-4:], [
                "commit Spline to Arcs", "start Dimension the walls", "commit Dimension the walls", "one step: Spline to Arcs"])

    def test_one_that_stands_for_its_neighbors_is_marked(self):
        choice = self.dimensions(collapse_equal=True, collapse_tolerance_pct=25, arc_length=True)
        plan = self.window.preview(dimensions=choice)["dimension_plan"]["radial"]
        self.assertEqual({entry["typical"] for entry in plan}, {True, False})
        self.run_it(dimensions=choice)
        radial, lengths = self.placed()
        self.assertEqual([dimension.Suffix for dimension in radial], ["TYP" if entry["typical"] else "" for entry in plan])
        self.assertEqual({dimension.Suffix for dimension in lengths}, {""})

    def test_a_radius_needs_no_edges(self):
        choice = dict(walls=self.walls(delete_arcs=True), dimensions=self.dimensions(radial=True, arc_length=False))
        with mock.patch.object(Wall, "get_Geometry", refuse):
            self.assertEqual(self.run_it(**choice)["status"], "success")
        self.assertTrue(self.placed()[0])

    def test_dimensions_that_revit_takes_back_leave_the_arcs(self):
        self.doc.failures = [("Dimension the arcs", ("Error", "Dimension references are invalid."))]
        result = self.run_it(dimensions=self.dimensions())
        self.assertEqual((result["status"], result["summary"], len(self.of(DetailCurve))), ("partial", "The spline is now 8 arcs", 8))
        self.assertRegex(result["log"][0], "^The arcs have no dimensions. .*Dimension references are invalid.")

    def test_dimensions_that_may_be_partly_there_stop_the_run(self):
        roll_back = revit.Transaction.RollBack
        with mock.patch.object(self.script.runner.annotate, "place", side_effect=self.script.runner.Refused("No.")), mock.patch.object(
                revit.Transaction, "RollBack", lambda transaction: roll_back(transaction) and "Pending"):
            result = self.run_it(dimensions=self.dimensions())
        self.assertEqual((result["status"], result["summary"], self.of(DetailCurve)), ("failed", "The change may be partly there", [self.source]))

    def test_walls_that_move_while_they_are_dimensioned_undo_everything(self):
        def shift(name):
            if name == "Dimension the walls":
                self.of(Wall)[3].shift = 0.1
        self.doc.at_commit = shift
        self.undone("^Wall 4: its ", walls=self.walls(delete_arcs=True), dimensions=self.dimensions())

    def test_a_side_in_two_faces_gets_no_arc_length(self):
        faces = self.script.annotate.build.side_faces
        with mock.patch.object(self.script.annotate.build, "side_faces", lambda wall, side: faces(wall, side) * 2):
            result = self.run_it(walls=self.walls(delete_arcs=True), dimensions=self.dimensions(arc_length=True))
        self.assertEqual((result["status"], self.placed()[1]), ("partial", []))
        self.assertTrue(self.placed()[0])

    def test_a_face_that_revit_cannot_read_costs_only_its_dimension(self):
        with mock.patch.object(CylindricalFace, "GetBoundingBox", side_effect=revit.InvalidOperationException("No box.")):
            result = self.run_it(walls=self.walls(delete_arcs=True), dimensions=self.dimensions())
        self.assertEqual((result["status"], len(self.of(Wall)), self.placed()[0]), ("partial", 8, []))
        self.assertRegex(result["log"][0], r"^Dimension \d: Revit gives nothing to measure \(No box\.\)\.$")

    def test_a_wall_that_the_view_cuts_is_measured_whole(self):
        def seen(part):
            def shows(wall):
                face = wall.faces()["Exterior"]
                curve = face.curve
                start, end = curve.angles
                cut = Arc(curve.Center, curve.Radius, start, start + (end - start) * part, curve.XDirection, curve.YDirection)
                edges = [Edge(wall, "seen", cut)]
                shown = CylindricalFace(face.Reference, cut, face.box)
                shown.EdgeLoops = [edges]
                return [Solid([shown], edges)]
            return shows
        for part, edge in ((0.5, "Exterior bottom 0"), (1.0, "seen")):
            self.use(*revit.project())
            self.doc.shows = seen(part)
            result = self.run_it(walls=self.walls(delete_arcs=True), dimensions=self.dimensions(radial=False, arc_length=True))
            self.assertEqual(result["status"], "success")
            lengths = self.placed()[1]
            self.assertEqual({reference.what for dimension in lengths for reference in dimension.ends}, {edge + " end 0", edge + " end 1"})
            for dimension in lengths:
                wall = self.doc.GetElement(dimension.reference.ElementId)
                self.assertEqual(dimension.arc.angles, wall.Location.Curve.angles)

    def test_a_dimension_that_revit_turns_down_costs_nothing_else(self):
        self.doc.refuses_dimensions = "The reference can't be dimensioned."
        result = self.run_it(dimensions=self.dimensions())
        self.assertEqual((result["status"], result["summary"]), ("partial", "The spline is now 8 arcs"))
        self.assertEqual(result["log"][0], "Piece 1: Revit made no radius dimension (The reference can't be dimensioned.).")

    def test_dimensions_that_revit_takes_back_leave_the_walls(self):
        self.doc.failures = [("Dimension the walls", ("Error", "Dimension references are invalid."))]
        result = self.run_it(walls=self.walls(delete_arcs=True), dimensions=self.dimensions())
        self.assertEqual((result["status"], result["summary"]), ("partial", "The spline is now 8 walls"))
        self.assertRegex(result["log"][0], "^The walls have no dimensions. .*Dimension references are invalid.")
        self.assertEqual((len(self.of(Wall)), self.placed()), (8, ([], [])))

    def test_an_edge_that_measures_only_a_part_is_not_used(self):
        self.doc.splits_edges = True
        result = self.run_it(walls=self.walls(delete_arcs=True), dimensions=self.dimensions(radial=False, arc_length=True))
        self.assertRegex(result["log"][0], "no single edge with two ends")
        self.assertEqual(self.placed(), ([], []))
        self.use(*revit.project())
        self.doc.hides_ends = True
        result = self.run_it(walls=self.walls(delete_arcs=True), dimensions=self.dimensions(radial=False, arc_length=True))
        self.assertEqual((result["status"], self.placed()), ("partial", ([], [])))

    def test_a_revit_without_them_says_so_and_converts(self):
        self.use(*revit.project(), dimensions=False)
        offered = self.window.init_data()["dimensions"]
        self.assertFalse(offered["available"])
        self.assertIn("Revit 2025 or later", offered["reason"])
        result = self.run_it(dimensions=dict(offered["defaults"], place_dimensions=True))
        self.assertEqual(result["status"], "success")
        self.assertFalse(any("Dimensions" in line for line in result["log"]))


class WindowTests(ToolCase):
    def test_only_the_last_preview_can_run_and_only_once(self):
        shown = self.window.preview()
        self.window.preview(fit={"tolerance_in": 1})
        for stale in (shown["revision"], None):
            with self.assertRaisesRegex(ValueError, "preview has changed"):
                self.window.execute(stale)
        with mock.patch.object(self.script.runner, "plan", side_effect=RuntimeError("busy")), self.assertRaises(RuntimeError):
            self.window.preview()
        with self.assertRaisesRegex(ValueError, "preview has changed"):
            self.window.execute(self.window.revision)
        self.assertEqual(self.window.execute(self.window.preview()["revision"]), {"accepted": True})
        for again in (lambda: self.window.execute(self.window.revision), self.window.preview):
            with self.assertRaisesRegex(ValueError, "already been started"):
                again()

    def test_a_change_of_walls_or_dimensions_keeps_the_fit(self):
        self.window.preview(fit={"tolerance_in": 1})
        fit = self.window.fit
        self.window.preview(fit={"tolerance_in": 1}, walls=self.walls())
        self.assertIs(self.window.fit, fit)
        self.window.preview(fit={"tolerance_in": 2})
        self.assertIsNot(self.window.fit, fit)

    def test_settings_are_remembered(self):
        self.assertEqual(self.window.init_data()["remembered"], {})
        self.assertEqual(self.window.remember({"tolerance_in": 0.25, "layers": {"comb": True}, "walls": {"type_name": 'Möbel - 6"'}, "x": 1}), {"kept": True})
        self.assertEqual(self.window.init_data()["remembered"], {"tolerance_in": 0.25, "layers": {"comb": True}, "walls": {"type_name": 'Möbel - 6"'}})
        with mock.patch.object(self.script.preferences, "write_preferences", side_effect=OSError("full")):
            self.assertEqual(self.window.remember({}), {"kept": False})

    def test_a_metric_project_reads_in_its_own_unit(self):
        self.use(*revit.project(unit="millimeters"))
        self.assertEqual(self.window.init_data()["unit"], "mm")
        self.assertRegex(" ".join(self.run_it()["log"]), r"Farthest from the spline: \d+\.\d mm\. Shortest piece: \d+ mm\.")


class CommandTests(ToolCase):
    def command(self, picks=(), selected=(), while_open=lambda window: window.execute(window.preview()["revision"])):
        """``main``, with a user who has these selected, picks these in turn, and then does ``while_open`` in the window."""
        waiting, self.results, self.selected = list(picks), [], []

        def pick(kind, allowed, prompt):
            found = waiting.pop(0)
            if isinstance(found, Exception):
                raise found
            assert allowed.AllowElement(found), "Revit would not let the user pick it"
            return types.SimpleNamespace(ElementId=found.Id)
        self.script.revit.uidoc = types.SimpleNamespace(Selection=types.SimpleNamespace(
            GetElementIds=lambda: [element.Id for element in selected], PickObject=pick, SetElementIds=self.selected.extend))
        with mock.patch.object(self.script.SplineToArcsWindow, "show", while_open, create=True), \
                mock.patch.object(self.script, "show_result", self.results.append):
            self.script.main()
        self.assertEqual(self.doc.Application.DocumentChanged.handlers, [])

    def test_the_selected_spline_or_the_picked_one(self):
        self.command(selected=[self.source])
        self.assertEqual([result["status"] for result in self.results], ["success"])
        self.assertEqual(self.selected, [line.Id for line in self.of(DetailCurve)])
        self.use(*revit.project())
        self.command(picks=[self.source], selected=[self.source, self.doc.ActiveView])
        self.assertEqual(len(self.results), 1)

    def test_the_result_is_shown_when_revit_will_not_select_it(self):
        def hold(window):
            window.execute(window.preview()["revision"])
            self.script.revit.uidoc.Selection.SetElementIds = refuse
        self.command(selected=[self.source], while_open=hold)
        self.assertEqual([result["status"] for result in self.results], ["success"])

    def test_backing_out_does_nothing(self):
        self.command(picks=[self.script.OperationCanceledException()])
        self.command(picks=[self.source], while_open=lambda window: None)
        self.assertEqual((self.results, self.alerts, self.doc.events), ([], [], []))

    def test_what_stops_it_is_said(self):
        with self.assertRaisesRegex(AssertionError, "would not let the user pick"):
            self.command(picks=[DetailCurve(self.doc, Line(XYZ(), XYZ(4)), view=self.doc.ActiveView)])
        self.source.Pinned = True
        self.command(picks=[self.source])
        self.command(picks=[self.script.InvalidOperationException()])
        with mock.patch.object(self.script.build, "for_page", side_effect=self.script.InvalidOperationException("Not now.")), \
                self.assertRaisesRegex(self.script.InvalidOperationException, "Not now"):       # and not that nothing can be picked here
            self.source.Pinned = False
            self.command(picks=[self.source], while_open=lambda window: window.init_data())
        self.source.Pinned = True
        self.doc.IsReadOnly = True
        self.command()
        for words, alert in zip(("is pinned", "can't pick elements in this view", "Open an editable project or family"), self.alerts):
            self.assertIn(words, alert)
        self.assertEqual((len(self.alerts), self.results), (3, []))

    def test_a_project_that_changed_meanwhile_is_left_alone(self):
        def changed(window):
            window.execute(window.preview()["revision"])
            self.doc.Application.DocumentChanged.fire(self.doc)

        def moved(window):
            window.execute(window.preview()["revision"])
            self.source.GeometryCurve = NurbSpline(XYZ(), XYZ(5, 9), XYZ(9, 0), XYZ(12, 1))

        def another_option(window):
            window.execute(window.preview()["revision"])
            self.doc.edited_option = self.doc.ActiveView.Id
        for meanwhile in (changed, moved, another_option):
            self.command(picks=[self.source], while_open=meanwhile)
        self.assertEqual((self.results, self.doc.events, self.alerts), ([], [], [self.script.CHANGED] * 3))


if __name__ == "__main__":
    unittest.main()
