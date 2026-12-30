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
        for curves, why in ((path((0, 0), (5, 0), (5, 5)), "don't enclose a region"), ([], "up to 200"), ([ring(0, 0, 1)] * 201, "up to 200"), ([Segment((0, 0), (0, 0))], "too short")):
            with self.assertRaisesRegex(NoRegions, why):
                Arrangement(curves)
        with self.assertRaisesRegex(NoRegions, "touch without crossing"):
            Arrangement([ring(0, 0, 2), ring(1, 0, 1), ring(4, 0, 2)])

    def test_the_outline_of_several_regions(self) -> None:
        there = Arrangement(square(0, 0, 10) + square(5, 5, 10))
        whole = there.region_groups([0, 1, 2])
        self.assertEqual((len(whole), round(sum(edge.area() for edge in whole[0][0]), 6)), (1, 175))
        self.assertEqual(len(there.region_groups([0, 1, 2], False)), 3)
        self.assertEqual(len(there.region_groups([0, 1])), 2, "two that only touch at corners stay two")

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

    def test_round_corners_are_fine(self) -> None:
        corner = Segment((-1, 0), (0, -1), 0, (0, 0), math.pi / 2)
        self.assertTrue(offsets.comes_from(corner, square(0, 0, 10), 1.0))
        self.assertFalse(offsets.comes_from(corner, square(5, 5, 10), 1.0))

    def test_regions_stay_apart(self) -> None:
        offsets.validate_disjoint([[square(0, 0, 2)], [square(3, 0, 2)]])
        for others in ([square(1, 1, 2)], [square(0.5, 0.5, 1)], [square(-1, -1, 5)]):
            with self.assertRaisesRegex(NoRegions, "would overlap"):
                offsets.validate_disjoint([[square(0, 0, 2)], others])


class BooleanCase(unittest.TestCase):
    made = {}

    def setUp(self) -> None:
        self.doc, self.alerts, self.does = revit_regions.project(**self.made), [], lambda window: None
        revit_curves.Message.ids = ()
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

    def test_what_would_be_made(self) -> None:
        window = self.window()
        self.assertEqual({key: self.preview(window, [])[key] for key in ("can_run", "problem", "what", "area")}, {"can_run": False, "problem": "Click the regions to use.", "what": "", "area": ""})
        found = self.preview(window, [0, 1, 2, 3, 77])
        self.assertEqual((found["can_run"], found["what"], found["area"], len(found["shapes"]), len(found["shapes"][0]["loops"])), (True, "7 lines", "106.28 SF", 1, 1))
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
        self.assertEqual(found["problem"], "Choose a fill type for every region.")

    def test_lines_have_the_style_of_the_curve_they_are_a_piece_of(self) -> None:
        window, before = self.window(), len(self.doc.elements)
        self.assertEqual(self.make(window, [0, 1, 2, 3]), {"made": "7 lines"})
        styles = [element.LineStyle._name for element in window.new]
        self.assertEqual((len(self.doc.elements) - before, styles.count("Medium Lines"), styles.count("Thin Lines")), (7, 2, 5))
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
        self.assertEqual(self.doc.events[-1], "commit Curve Boolean")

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
        self.assertEqual(self.make(window, [0], delete=False)["made"], "11 lines", "none of that matters when they stay")

    def test_dimensions_that_revit_makes_by_itself_may_go(self) -> None:
        self.doc.square[0].attached.append(revit_curves.Thing(self.doc, "Automatic", "OST_WeakDims"))
        self.assertEqual(self.make(self.window(), [3], output="fills", delete=True)["made"], "1 filled region")

    def test_what_goes_too_without_a_word_calls_it_off(self) -> None:
        self.doc.goes_too = [self.doc.round[0]]
        before = len(self.doc.elements)
        answer = self.make(self.window(*self.doc.square), [0], delete=True)
        self.assertRegex(answer["why"], "would delete other elements along")
        self.assertEqual((len(self.doc.elements), self.doc.events[-1]), (before, "rollback Curve Boolean"))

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

    def test_lines_that_cant_keep_their_style(self) -> None:
        window = self.window()
        real = window.selected.offset
        for change in (lambda loop: loop[:-1], lambda loop: loop[1:] + loop[:1]):
            window.selected.offset = lambda loop, feet: change(real(loop, feet))
            self.assertRegex(self.preview(window, [3], offset="3\"")["problem"], "can't take the style of the old ones")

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
            self.assertEqual([type(element.GeometryCurve).__name__ for element in window.new], ["Ellipse"] * 4)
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
        self.assertEqual(self.make(window, [0], output="fills"), {"made": "", "why": "Revit can't make one of the regions: The loops intersect."})
        self.doc.refuses_regions, self.doc.failures = "", [("Curve Boolean", ("Error", "Can't make it."))]
        self.assertRegex(self.make(window, [0], output="fills")["why"], "Can't make it.")
        self.assertEqual(len(self.doc.elements), before)
        self.doc.failures = []
        self.assertEqual(self.make(window, [0], output="fills")["made"], "1 filled region", "and it can be tried again")

    def test_warnings_that_are_no_news(self) -> None:
        self.doc.failures = [("Curve Boolean", ("Warning", "Highlighted lines overlap.")), ("Curve Boolean", ("Warning", "Line is slightly off axis."))]
        revit_curves.Message.ids = (self.doc.square[0].Id.Value,)
        window = self.window()
        self.make(window, [0])
        self.assertEqual(window.notes, ["Revit: Line is slightly off axis."])
        revit_curves.Message.ids = (self.doc.square[0].Id.Value, self.doc.view.Id.Value)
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

    def test_curves_that_change_meanwhile(self) -> None:
        window = self.window()
        revision = self.preview(window, [3])["revision"]
        window.project_changed(None, types.SimpleNamespace(GetDocument=lambda: revit_regions.project()))
        self.assertFalse(window.changed, "that is another project")
        window.project_changed(None, types.SimpleNamespace(GetDocument=lambda: self.doc))
        self.doc.round[0].GeometryCurve = circle(10, 5, 3)
        answer = window.execute(revision)
        self.assertEqual((answer["made"], answer["again"], answer["why"]), ("", True, "The curves have changed in Revit. Look at the regions again."))
        self.assertEqual(window.init_data()["regions"][1]["area"], "14.14 SF")
        window.changed = True
        self.assertEqual(self.make(window, [3])["made"], "4 lines", "something else that changed doesn't matter")
        window = self.window(*self.doc.square)
        revision = self.preview(window, [0])["revision"]
        self.doc.Regenerate()
        self.doc.elements.pop(self.doc.square[0].Id.Value)
        window.changed = True
        self.assertRegex(window.execute(revision)["why"], "were deleted in Revit. Pick others")

    def test_another_view_is_open(self) -> None:
        window = self.window()
        revision = self.preview(window, [3])["revision"]
        self.doc.ActiveView = View(self.doc, "Level 2")
        self.assertEqual(window.execute(revision)["why"], "Go back to the view Level 1 in Revit first.")

    def test_other_curves_can_be_picked(self) -> None:
        window = self.window()
        self.selection.picks = [self.doc.square + [self.doc.view], Canceled(), self.doc.square[:3], self.script.InvalidOperationException("no")]
        self.assertEqual((window.pick_again(), len(window.init_data()["regions"]), self.selection.refused), ({"picked": True}, 1, [self.doc.view]))
        self.assertEqual(window.pick_again(), {"picked": False})
        self.assertRegex(window.pick_again()["why"], "don't enclose a region")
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
        self.assertEqual((len(self.selection.selected), self.alerts, self.doc.Application.DocumentChanged.handlers), (4, [], []))
        self.assertEqual({key.Value for key in self.selection.selected}, {element.Id.Value for element in self.script.windows[0].new})

    def test_or_the_user_picks(self) -> None:
        self.selection.picks = [self.doc.all_lines, Canceled(), [], self.script.InvalidOperationException("no"), self.doc.square[:2]]
        for _ in range(5):
            self.script.main()
        self.assertEqual((len(self.script.windows), len(self.alerts)), (1, 2))
        self.assertRegex(self.alerts[0], "^Nothing can be picked in this view")
        self.assertRegex(self.alerts[1], "don't enclose a region")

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
        self.assertEqual((self.alerts, self.doc.Application.DocumentChanged.handlers), (["The Edge runtime is missing."], []))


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

    def test_a_slanted_plane(self) -> None:
        self.doc.ActiveView = View(self.doc, "Slanted", "Section", XYZ(1, 0, 0), XYZ(0, 0.6, 0.8))
        corners = [XYZ(0, 0, 0), XYZ(4, 0, 0), XYZ(4, 0.6, 0.8), XYZ(0, 0.6, 0.8)]
        data = self.window(*draw(self.doc, *[Line(a, b) for a, b in zip(corners, corners[1:] + corners[:1])])).init_data()
        self.assertEqual((data["outputs"], data["note"]), (["lines"], "Revit only makes regions in a family on a level or an upright plane."))


class OldFamilyTests(BooleanCase):
    made = {"family": True, "year": "2022"}

    def test_what_revit_2022_cant_make(self) -> None:
        window = self.window()
        data = window.init_data()
        self.assertEqual((data["outputs"], data["note"]), (["lines"], "Revit makes filled regions in such a family since 2023. Revit makes masking regions for add-ins since 2024."))
        self.assertEqual(self.preview(window, [3], output="fills")["what"], "4 lines")


class OldProjectTests(BooleanCase):
    made = {"year": "2022"}

    def test_a_project_in_revit_2022(self) -> None:
        data = self.window().init_data()
        self.assertEqual((data["outputs"], data["note"]), (["lines", "fills"], "Revit makes masking regions for add-ins since 2024."))


class PlainTests(BooleanCase):
    made = {"year": "2023"}

    def test_without_fill_types(self) -> None:
        for fill in self.doc.fills:
            del self.doc.elements[fill.Id.Value]
        data = self.window().init_data()
        self.assertEqual((data["outputs"], data["note"], data["settings"]["fill"]), (["lines"], "There is no filled region type here yet. Revit makes masking regions for add-ins since 2024.", None))


if __name__ == "__main__":
    unittest.main()
