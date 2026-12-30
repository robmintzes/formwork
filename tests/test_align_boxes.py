# SPDX-License-Identifier: MIT
"""Align Scope Box and Align Section Box: the angles, and the generated tools on a stand-in for Revit."""

from __future__ import annotations

import contextlib
import functools
import importlib
import math
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

from formwork_engine.adapters import align_boxes, layout, web_host
from formwork_engine.adapters.tool_port import render_template, render_tool, template_values
from tests.support import revit_align
from tests.support.inplace_to_loadable import Guide
from tests.support.revit_align import Canceled, Clicked, CurveElement, Edge, FamilyInstance, GeometryInstance, ImportInstance, Line, PlanarFace, ReferencePlane, Transform, XYZ, at
from tests.test_tool_ports import profile

TOOLS = {"scope": align_boxes.SCOPE_BOX, "section": align_boxes.SECTION_BOX}
angles = types.ModuleType("angles")
exec(compile(render_template(TOOLS["scope"], "angles.py", template_values(profile("bimxbert"), TOOLS["scope"])), "angles.py", "exec"), angles.__dict__)


@functools.lru_cache(maxsize=None)
def python_folder(which: str) -> tempfile.TemporaryDirectory:
    """The generated Python of the kit and of one of the tools, in one folder for the whole process: Python keeps what it has compiled there."""
    found, folder = profile("bimxbert"), tempfile.TemporaryDirectory(prefix="formwork-align-")
    library, tool = layout.web_host_dir(found.config.technical).rsplit("/", 1)[0] + "/", TOOLS[which].button_dir(found) + "/"
    for file in web_host.render(found).files + render_tool(found, TOOLS[which]).files:
        for start in (library, tool):
            if file.path.startswith(start) and file.path.endswith(".py"):
                target = Path(folder.name, file.path[len(start):].replace("script.py", "align_script.py"))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(file.content)
    return folder


@contextlib.contextmanager
def loaded(which: str, doc, alerts: list):
    """The generated ``script.py`` of one of the tools, with its modules and the real kit. ``script.guides`` are the steps that the user was led through."""
    technical = profile("bimxbert").config.technical
    package, ui, prefix = layout.web_host_package(technical), layout.ui_kit_package(technical), technical.namespace + "_align"
    guides: list = []

    class Kept(Guide):
        def __init__(self, title, steps=1, uidoc=None):
            Guide.__init__(self, title, steps)
            self.steps, self.of, self.is_open = [], steps, False
            guides.append(self)

        def __enter__(self):
            self.is_open = True
            return self

        def __exit__(self, *error):
            self.is_open = False
            return False

        def step(self, index, text, hint=None, **options):
            assert index <= self.of
            self.steps.append((index, text, hint))
    guide = types.ModuleType(ui + ".selection_guide")
    guide.SelectionGuide = Kept
    stubs = {**revit_align.modules(doc, alerts), ui: types.ModuleType(ui), ui + ".selection_guide": guide}
    stubs["pyrevit.revit"].uidoc = doc.uidoc if doc is not None else None
    before = dict(sys.modules)
    directory = python_folder(which).name
    for name in list(sys.modules):
        if name.split(".")[0] == package or name.startswith((prefix, "align_script")):
            del sys.modules[name]
    sys.modules.update(stubs)
    sys.path.insert(0, directory)
    try:
        script = importlib.import_module("align_script")
        script.guides, script.logged = guides, []
        for module in (script, script.references):
            module.log = lambda text, *args: script.logged.append(text.format(*args))
        yield script
    finally:
        sys.path.remove(directory)
        for name in set(sys.modules) - set(before):
            del sys.modules[name]
        sys.modules.update(before)


class AngleTests(unittest.TestCase):
    def way(self, degrees):
        return math.cos(math.radians(degrees)), math.sin(math.radians(degrees))

    def test_a_box_turns_as_little_as_it_can(self) -> None:
        for side, reference, turn in ((0, 10, 10), (0, 100, 10), (0, 190, 10), (0, -10, -10), (0, 80, -10), (30, 10, -20), (30, 100, -20), (0, 44, 44), (0, 46, -44), (170, 10, 20), (0, 0, 0), (90, 0, 0),
                                      (179, -179, 2)):
            self.assertAlmostEqual(math.degrees(angles.turn(self.way(side), self.way(reference))), turn, 9)
        self.assertAlmostEqual(abs(math.degrees(angles.turn(self.way(0), self.way(45)))), 45, 9)

    def test_what_is_in_line_is_left(self) -> None:
        self.assertTrue(angles.is_aligned(0.0) and angles.is_aligned(-9e-9))
        self.assertFalse(angles.is_aligned(2e-8), "Revit itself calls less than that slightly off axis")

    def test_only_a_clear_answer_counts(self) -> None:
        flat = angles.NoDirection(angles.FLAT)
        east, north, slanted = (1.0, 0.0), (0.0, 1.0), (0.6, 0.8)
        for found, answer in (([(0.0, east)], east), ([(0.0, slanted), (0.06, east)], slanted), ([(0.04, east), (0.0, north)], east), ([(0.0, east), (0.0, slanted)], angles.UNCLEAR), ([(0.0, flat), (9, east)], angles.FLAT),
                              ([(0.0, flat), (0.0, east)], angles.UNCLEAR), ([(0.06, east)], angles.UNCLEAR), ([(float("inf"), east), (float("inf"), slanted)], angles.UNCLEAR)):
            if isinstance(answer, tuple):
                self.assertEqual(angles.the_one(found), answer)
            else:
                with self.assertRaises(angles.NoDirection) as caught:
                    angles.the_one(found)
                self.assertEqual(str(caught.exception), answer)

    def test_how_far_a_point_is_from_a_path(self) -> None:
        path = [(0, 0, 5), (10, 0, 5), (10, 10, 99), (10, 10, 0)]
        for point, distance in (((5, 1), 1), ((-3, 4), 5), ((11, 5), 1), ((10, 13), 3)):
            self.assertAlmostEqual(angles.from_path(point, path), distance)
        self.assertEqual(angles.from_path((0, 0), []), float("inf"))

    def test_how_far_a_point_is_from_a_shape(self) -> None:
        outer, hole = [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)], [(4, 4), (6, 4), (6, 6), (4, 6), (4, 4)]
        for point, distance in (((1, 5), 0), ((5, 5), 1), ((-2, 5), 2), ((13, 14), 5), ((4.5, 3), 0)):
            self.assertAlmostEqual(angles.from_loops(point, [outer, hole]), distance)
        self.assertAlmostEqual(angles.from_loops((3, 1), [[(0, 0, 0), (9, 0, 0), (9, 0, 5), (0, 0, 5), (0, 0, 0)]]), 1, msg="one that stands upright")
        self.assertEqual(angles.from_loops((3, 1), []), float("inf"))

    def test_boxes_are_compared_by_their_corners(self) -> None:
        box = [(x, y, z) for x in (0, 20) for y in (0, 10) for z in (0, 9)]
        center = angles.middle(box)
        self.assertEqual(center, (10, 5, 4.5))
        turned = angles.turned(box, center, math.radians(20))
        self.assertTrue(angles.are_same(turned[::-1], turned) and angles.are_same(angles.turned(box, center, math.radians(200)), turned))
        for other in (angles.turned(box, center, math.radians(110)), angles.turned(box, center, math.radians(20.001)), box, turned[:4], [], turned + [(0, 0, 0)]):
            self.assertEqual((angles.are_same(other, turned), angles.are_same(turned, other)), (False, False))
        self.assertFalse(angles.are_same([], []))

    def test_which_way_a_line_runs(self) -> None:
        self.assertEqual(angles.between((0, 0, 0), (3, 4, 50)), (0.6, 0.8), "a sloped one as in plan")
        for end, why in (((0, 0, 0), angles.CLOSED), ((0, 0, 9), angles.UPRIGHT), ((0.0001, 0, 9), angles.UPRIGHT)):
            with self.assertRaises(angles.NoDirection) as caught:
                angles.between((0, 0, 0), end)
            self.assertEqual(str(caught.exception), why)

    def test_which_way_a_face_runs(self) -> None:
        self.assertEqual(angles.along_face((0, 1, 0)), (-1, 0))
        self.assertEqual(angles.along_face((3, 4, 5)), (-0.8, 0.6))
        self.assertEqual(angles.along_face((0, 0.2, 0.98)), (-1, 0))
        for normal in ((0, 0, -1), (0.01, 0, 1), (0, 0.09, 0.99)):
            with self.assertRaisesRegex(angles.NoDirection, "lies flat"):
                angles.along_face(normal)


class ToolCase(unittest.TestCase):
    which = ""

    def setUp(self) -> None:
        self.doc, self.alerts = revit_align.project(workshared=True), []
        context = loaded(self.which, self.doc, self.alerts)
        self.script = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.selection = self.doc.uidoc.Selection

    def turn(self) -> float:
        """How far the box stands from the project's axes, in degrees, from 0 to 90."""
        raise NotImplementedError

    def click(self, *clicks) -> None:
        raise NotImplementedError

    def assertTurned(self, degrees, *clicks) -> None:
        self.click(*clicks)
        self.assertEqual(self.alerts, [])
        self.assertAlmostEqual(self.turn() % 90, degrees % 90, 6)

    def assertStays(self, why, *clicks) -> None:
        before = self.turn()
        self.click(*clicks)
        self.assertRegex(self.alerts[-1], why)
        self.assertEqual(self.turn(), before)


class References:
    """What both tools align to."""

    def test_the_lines_of_elements(self) -> None:
        for element, degrees in ((self.doc.grid, 12), (self.doc.plane, 45), (self.doc.wall, 20), (self.doc.model_line, -7), (self.doc.arc, math.degrees(math.atan2(2, 10)))):
            with self.subTest(element.Name):
                self.setUp()
                self.assertTurned(degrees, Clicked(self.doc.GetElement(element.Id)))

    def test_edges_and_faces_go_before_the_elements_line(self) -> None:
        self.doc.wall.Location = object()
        self.assertTurned(20, Clicked(self.doc.wall, "edge", XYZ(0, 5, 9)))
        self.setUp()
        self.assertTurned(20, Clicked(self.doc.wall, "side", XYZ(9, 9, 4)))

    def test_what_has_no_direction_is_said(self) -> None:
        for click, why in ((Clicked(self.doc.wall, "top", XYZ(9, 9, 9)), "^It lies flat"), (Clicked(self.doc.wall, "upright", XYZ(0, 5, 1)), "^It runs straight up"),
                           (Clicked(self.doc.wall, "round", XYZ(0, 5, 1)), "^That face is curved"), (Clicked(self.doc.floor), "^It has no line to go by")):
            self.assertStays(why, click)
        self.doc.model_line.GeometryCurve = types.SimpleNamespace(IsBound=False)
        self.assertStays("^It is closed", Clicked(self.doc.model_line))

    def test_a_family_gives_its_edges_in_two_ways(self) -> None:
        for part, point in (("edge", (-2, -1.5, 2.5)), ("side", (1, -1.5, 1)), ("in place", (2, 1.5, 2.5))):
            with self.subTest(part):
                self.setUp()
                self.assertTurned(25, Clicked(self.doc.table, part, self.doc.table.frame.OfPoint(XYZ(*point))))

    def show_plan(self) -> None:
        """Align Section Box works in a 3D view only, where a click has a height. This is for what the two have in common."""
        self.script.references.ViewPlan = type(self.doc.ActiveView)

    def test_the_height_of_a_click_in_a_plan_means_nothing(self) -> None:
        for part, point in (("edge", (-2, -1.5)), ("side", (1, -1.5)), ("in place", (2, 1.5))):
            with self.subTest(part):
                self.setUp()
                self.show_plan()
                there = self.doc.table.frame.OfPoint(XYZ(*point))
                self.assertTurned(25, Clicked(self.doc.table, part, XYZ(there.X, there.Y, -60)))
        self.setUp()
        self.show_plan()
        self.doc.table.frame, far, half = at(0, 0, 60, 25), 1.5 / math.cos(math.radians(12.5)), math.radians(12.5)
        self.assertStays("^Revit doesn't say clearly", Clicked(self.doc.table, "edge", XYZ(far * math.sin(half), -far * math.cos(half), 0)))         # where the edge crosses itself as it lies in the family

    def test_a_click_that_could_be_on_either(self) -> None:
        self.doc.table.frame = at(0, 0, 0, 25)
        self.doc.table.parts["through"] = Edge(Line(XYZ(-3, 0, 0), XYZ(3, 0, 0)))
        self.assertStays("^Revit doesn't say clearly which way this one runs. Click another edge of it", Clicked(self.doc.table, "through", XYZ(0, 0, 0)))
        self.alerts.clear()
        self.assertTurned(25, Clicked(self.doc.table, "through", self.doc.table.frame.OfPoint(XYZ(2, 0, 0))))

    def test_a_family_that_is_mirrored(self) -> None:
        """Its own transform says nothing of that."""
        self.doc.table.mirrored = Transform(XYZ(0, 0), XYZ(-1, 0), XYZ(0, 1), XYZ(0, 0, 1))
        self.doc.table.parts["slanted"] = Edge(Line(XYZ(0, 0, 0), XYZ(4, 3, 0)))
        there = self.doc.table.frame.OfPoint(XYZ(-2, 1.5, 0))
        self.assertTurned(25 - math.degrees(math.atan2(3, 4)), Clicked(self.doc.table, "slanted", there))

    def test_a_family_in_a_family_and_a_block_in_a_drawing(self) -> None:
        for kind in (FamilyInstance, ImportInstance):
            with self.subTest(kind.__name__):
                self.setUp()
                chair = GeometryInstance(at(4, 0, 0, 30), [object()])
                thing = kind(self.doc, "Furniture", "Group", at(30, 20, 0, 5), [GeometryInstance(at(1, 1)), chair])
                thing.parts = {"seat": Edge(Line(XYZ(-1, 0, 0), XYZ(1, 0, 0)))}
                self.assertTurned(35, Clicked(thing, "seat", at(30, 20, 0, 5).Multiply(chair.Transform).OfPoint(XYZ(0.5, 0, 0))))

    def test_a_drawing_with_very_many_blocks(self) -> None:
        def drawing(number):
            made = ImportInstance(self.doc, "Imports", "Base.dwg", at(30, 20, 0, 5), [GeometryInstance(at(x, 50)) for x in range(number)])
            made.parts = {"line": Edge(Line(XYZ(-1, 0, 0), XYZ(1, 0, 0)))}
            return Clicked(made, "line", at(30, 20, 0, 5).OfPoint(XYZ(0.5, 0, 0)))
        self.assertTurned(5, drawing(3000))
        self.assertStays("^Revit doesn't say clearly", drawing(6000))

    def test_a_place_that_cant_be_looked_at_could_be_the_right_one(self) -> None:
        for name in ("GetTotalTransform", "get_Geometry"):
            with mock.patch.object(FamilyInstance, name, mock.Mock(side_effect=revit_align.Refusal("no"))):
                self.assertStays("^Revit doesn't say clearly", Clicked(self.doc.table, "in place", self.doc.table.frame.OfPoint(XYZ(2, 1.5, 2.5))))

    def test_a_slanted_face_is_clicked_inside(self) -> None:
        self.doc.table.parts["slanted"] = PlanarFace(XYZ(0, 0, 1), XYZ(0, -0.6, 0.8), 3.0)
        point = self.doc.table.frame.OfPoint(XYZ(0.5, 0.4, 0))
        self.show_plan()
        self.assertTurned(25, Clicked(self.doc.table, "slanted", XYZ(point.X, point.Y, -9)))

    def test_a_circle_in_a_family(self) -> None:
        self.doc.table.parts["round"] = Edge(mock.Mock(spec=Line, IsBound=False))
        self.assertStays("^It is closed", Clicked(self.doc.table, "round", XYZ(30, 20, 0)))

    def test_what_revit_cant_find_isnt_taken_for_something_else(self) -> None:
        for part in ("gone", "refused"):
            self.assertStays("^Revit doesn't say clearly", Clicked(self.doc.wall, part, XYZ(0, 5, 0)))
        link = self.doc.link
        with mock.patch.object(Clicked, "CreateReferenceInLink", mock.Mock(side_effect=revit_align.Refusal("no"))):
            self.assertStays("^Revit doesn't say clearly", Clicked(link.source.table, "edge", XYZ(0, 0, 0), link=link))
        gone = Clicked(link.source.wall, link=link)
        link.source.elements.clear()
        self.assertStays("^Revit doesn't say clearly", gone)

    def test_a_reference_plane_goes_by_how_it_stands(self) -> None:
        upright = ReferencePlane(self.doc, "Drawn in a section", XYZ(0, 0, 0), XYZ(0.1, 0, 9), normal=XYZ(-math.sin(math.radians(33)), math.cos(math.radians(33))))
        self.assertTurned(33, Clicked(upright))
        self.alerts.clear()
        self.assertTurned(75, Clicked(ReferencePlane(self.doc.link.source, "Axis", XYZ(0, 0), XYZ(5, 5)), link=self.doc.link))
        level = ReferencePlane(self.doc, "Ceiling", XYZ(0, 0, 9), XYZ(5, 5, 9), normal=XYZ(0, 0, 1))
        self.assertStays("^It lies flat", Clicked(level))
        self.assertStays("^It lies flat", Clicked(self.doc.level))

    def test_a_click_in_a_link(self) -> None:
        link = self.doc.link
        self.assertTurned(30, Clicked(link.source.wall, link=link))
        self.setUp()
        link = self.doc.link
        desk = link.GetTotalTransform().OfPoint(link.source.table.frame.OfPoint(XYZ(1, 0, 0)))
        self.assertTurned(40, Clicked(link.source.table, "edge", desk, link=link))

    def test_a_click_on_a_link_as_a_whole_is_of_no_use(self) -> None:
        self.assertStays("^That was a linked model as a whole. Start again, and press Esc once", Clicked(self.doc.link, point=XYZ(0, 0)))

    def test_a_click_that_doesnt_say_where_it_was(self) -> None:
        self.assertStays("^Revit doesn't say clearly", Clicked(self.doc.table, "in place"))
        self.alerts.clear()
        self.doc.table.frame, self.doc.table.parts["slanted"] = at(30, 20), Edge(Line(XYZ(0, 0, 0), XYZ(4, 3, 0)))
        self.assertTurned(math.degrees(math.atan2(3, 4)), Clicked(self.doc.table, "slanted"))
        self.assertTurned(20, Clicked(self.doc.wall, "edge", XYZ(7, 7, 7)))
        self.setUp()
        self.assertTurned(20, Clicked(self.doc.wall, "side"))

    def test_esc_goes_on_to_the_links(self) -> None:
        link = self.doc.link
        self.assertTurned(30, Canceled(), Clicked(link.source.column, link=link), Clicked(self.doc.wall), Clicked(link.source.grid, link=link))
        self.assertEqual(self.selection.passed[:3], [False, False, True], "only what has a line, and only in a link")
        self.assertEqual([hint for _, _, hint in self.script.guides[0].steps][:2], ["Esc to pick in a linked model", "Esc to cancel"])

    def test_without_links_esc_ends_it(self) -> None:
        self.doc.hidden = [self.doc.link]
        before = self.turn()
        for _ in range(2):
            self.click(Canceled())
            self.assertEqual((self.turn(), self.alerts, len(self.selection.asked), self.script.guides[-1].steps[0][2]), (before, [], 1, "Esc to cancel"), "also when this view doesn't show them")
            self.selection.asked, self.doc.hidden, self.doc.link.source = [], [], None

    def test_esc_twice_ends_it(self) -> None:
        before = self.turn()
        self.click(Canceled(), Canceled())
        self.assertEqual((self.turn(), self.alerts), (before, []))

    def test_what_is_selected_is_taken(self) -> None:
        self.selection.selected = [self.doc.grid.Id]
        self.assertTurned(12)
        self.assertEqual(self.selection.selected, [])
        upright = CurveElement(self.doc, Line(XYZ(0, 0, 0), XYZ(0, 0, 9)))
        for selected in ([self.doc.floor], [self.doc.grid, self.doc.wall], [upright]):
            self.setUp()
            self.selection.selected = [(self.doc.GetElement(each.Id) or CurveElement(self.doc, Line(XYZ(0, 0, 0), XYZ(0, 0, 9)))).Id for each in selected]
            self.assertTurned(20, Clicked(self.doc.wall))
            self.assertEqual(len(self.selection.selected), len(selected), "what isn't clear is left alone, and asked for")

    def test_what_is_in_line_already_is_said(self) -> None:
        self.click(Clicked(self.doc.wall))
        self.assertStays("is in line with Walls: Generic 6 already", Clicked(self.doc.wall))

    def test_names_say_where_something_is(self) -> None:
        link, names = self.doc.link, self.script.references.name_of
        self.assertEqual([names(self.doc.grid), names(self.doc.plane), names(self.doc.wall), names(link.source.wall, "Base Building")],
                         ["Grid C", "Reference plane Axis", "Walls: Generic 6", "Walls: Core (in Base Building)"])
        self.doc.plane._name, self.doc.wall.Category = "", None
        self.assertEqual([names(self.doc.plane), names(self.doc.wall)], ["Reference plane", "Element: Generic 6"])

    def test_the_guide_is_gone_before_anything_is_said_or_done(self) -> None:
        seen = []
        with mock.patch.object(self.script, "align", lambda *given: seen.append(self.script.guides[0].is_open)):
            self.click(Clicked(self.doc.wall))
        self.assertEqual(seen, [False])

    def test_a_view_where_nothing_can_be_picked(self) -> None:
        self.assertStays("^Nothing can be picked in this view", revit_align.Refusal("The user can't pick here."))
        self.assertStays("^Nothing can be picked in this view", Canceled(), revit_align.Refusal("The user can't pick here."))

    def test_what_revit_warns_of_is_said(self) -> None:
        self.doc.failures = [("Align {} Box".format(self.which.capitalize()), ("Warning", "Grids are no longer at right angles."))]
        self.click(Clicked(self.doc.wall))
        self.assertRegex(self.alerts[0], "is in line with Walls: Generic 6. Revit says about that:\n\nGrids are no longer at right angles.$")
        self.assertAlmostEqual(self.turn(), 20)

    def test_an_add_in_that_changes_it_when_revit_commits(self) -> None:
        def push(name):
            self.doc.box.middle = self.doc.box.middle + XYZ(1, 0)
            view = self.doc.view.box
            view.Max = view.Max + XYZ(1, 0)
        self.doc.at_commit = push
        self.assertStays("^Revit didn't turn .* the way it should, so it stays as it was", Clicked(self.doc.wall))
        self.assertRegex(self.doc.events[-1], "^taken back")

    def test_only_in_a_project(self) -> None:
        for change in (lambda: setattr(self.doc, "IsFamilyDocument", True), lambda: setattr(self.script.revit, "doc", None)):
            change()
            self.script.main()
            self.assertRegex(self.alerts[-1], "^Open a project first")
        self.assertEqual(self.selection.asked, [])


class ScopeBoxTests(References, ToolCase):
    which = "scope"
    box = None

    def setUp(self) -> None:
        ToolCase.setUp(self)
        self.box = self.doc.box

    def turn(self) -> float:
        return math.degrees(self.box.turned)

    def click(self, *clicks) -> None:
        self.selection.clicks = list(clicks) + [Clicked(self.box)]
        self.script.main()

    def test_it_turns_about_its_center_and_nothing_else_changes(self) -> None:
        self.box = self.doc.turned
        self.assertTurned(20, Clicked(self.doc.wall))
        self.assertAlmostEqual(self.turn(), 20, 6, "by 20 degrees back, and not by 70 on")
        self.assertEqual((self.box.middle.X, self.box.middle.Y, self.box.size), (10, 10, (12, 30, 12)))
        self.assertEqual(self.doc.box.turned, 0.0)

    def test_only_scope_boxes_can_be_clicked(self) -> None:
        self.assertTurned(20, Clicked(self.doc.wall), Clicked(self.doc.grid), Clicked(self.doc.link))
        self.assertEqual(self.selection.passed, [False, False, True])
        self.assertEqual([text for _, text, _ in self.script.guides[0].steps], ["Click a line, an edge or a face to align to", "Click the scope box to bring in line with Walls: Generic 6"])
        self.selection.selected = [self.doc.grid.Id]
        self.click()
        self.assertEqual([text for _, text, _ in self.script.guides[1].steps], ["Click the scope box to bring in line with Grid C"], "what was selected already is named")

    def test_a_reference_that_is_of_no_use_isnt_followed_by_another_click(self) -> None:
        self.assertStays("^It lies flat", Clicked(self.doc.wall, "top", XYZ(9, 9, 9)))
        self.assertEqual(len(self.selection.asked), 1)

    def test_boxes_that_cant_be_turned(self) -> None:
        self.box.Pinned = True
        self.assertStays("^Level 1 is pinned. Unpin it first.$", Clicked(self.doc.wall))
        self.box.Pinned = False
        self.doc.borrowed = [self.box.Id]
        self.assertStays("^Somebody else is editing Level 1", Clicked(self.doc.wall))
        self.doc.borrowed = []
        self.box.get_Geometry = lambda options: []
        self.assertStays("^Revit doesn't say how Level 1 lies", Clicked(self.doc.wall))

    def test_revit_doesnt_do_it(self) -> None:
        for part in (0.5, 5.5, 0.0):
            self.doc.turns_by = part
            self.assertStays("^Revit didn't turn Level 1 the way it should, so it stays as it was", Clicked(self.doc.wall))
        self.doc.turns_by, self.doc.slips = 1.0, 0.5
        self.assertStays("^Revit didn't turn Level 1 the way it should, so it stays as it was", Clicked(self.doc.wall))
        self.assertEqual(self.box.middle.X, 50, "and where it was")
        self.doc.slips, self.doc.refuses_turns = 0.0, True
        self.assertStays("^Revit can't turn Level 1: Can't rotate element into this position.$", Clicked(self.doc.wall))

    def test_a_very_small_turn_that_revit_leaves_out(self) -> None:
        self.doc.turns_by = 0.0
        self.assertStays("^Revit didn't turn Level 1", Clicked(CurveElement(self.doc, self.doc.line(0, 0, math.degrees(2e-6)))))

    def test_there_are_no_scope_boxes(self) -> None:
        self.doc.hidden = [self.doc.box, self.doc.turned]
        self.script.main()
        self.doc.hidden, self.doc.is_schedule = [], True
        self.script.main()
        self.assertEqual((len(self.alerts), len(set(self.alerts)), self.selection.asked), (2, 1, []))
        self.assertRegex(self.alerts[0], "^This view shows no scope boxes. Open a floor plan, and check Scope Boxes in Visibility/Graphics")


class SectionBoxTests(References, ToolCase):
    which = "section"

    def turn(self) -> float:
        way = self.doc.view.box.Transform.BasisX
        return math.degrees(math.atan2(way.Y, way.X))

    def click(self, *clicks) -> None:
        self.selection.clicks = list(clicks)
        self.script.main()

    def test_it_turns_about_its_center_and_keeps_its_size(self) -> None:
        view = self.doc.view
        view.box.Transform, view.box.Min, view.box.Max = at(100, 0, 3, 50), XYZ(10, 0, 0), XYZ(30, 10, 8)
        center = view.box.Transform.OfPoint(XYZ(20, 5, 4))
        self.assertTurned(20, Clicked(self.doc.wall))
        self.assertAlmostEqual(self.turn(), 20, 6)
        self.assertLess(view.box.Transform.OfPoint(XYZ(20, 5, 4)).DistanceTo(center), 1e-9)
        self.assertEqual((view.box.Min.X, view.box.Max.X, view.box.Max.Y), (10, 30, 10))

    def test_views_without_a_box_of_their_own(self) -> None:
        view = self.doc.view
        view.follows = self.doc.box
        self.assertStays("^The section box of this view follows the scope box Level 1. Turn that one with Align Scope Box, or", Clicked(self.doc.wall))
        view.is_held = True
        self.assertStays("or set Scope Box to None in the view template, which sets it.$", Clicked(self.doc.wall))
        view.follows = None
        view._is_active = False
        self.assertStays("^This view has no section box", Clicked(self.doc.wall))
        view.IsTemplate = True
        self.assertStays("^Open a 3D view with a section box first", Clicked(self.doc.wall))
        self.doc.ActiveView = self.doc.grid
        self.assertStays("^Open a 3D view with a section box first", Clicked(self.doc.wall))
        self.assertEqual(self.selection.asked, [], "it is said before the click")

    def test_a_very_small_turn_that_revit_leaves_out(self) -> None:
        self.doc.view.ignores = True
        self.assertStays("^Revit didn't turn the section box", Clicked(CurveElement(self.doc, self.doc.line(0, 0, math.degrees(2e-6)))))

    def test_revit_can_call_the_sides_something_else(self) -> None:
        self.doc.view.stands_on_its_side = True
        self.assertTurned(20, Clicked(self.doc.wall))

    def test_a_view_that_knows_nothing_of_scope_boxes(self) -> None:
        self.doc.view.get_Parameter = lambda which: None
        self.assertTurned(20, Clicked(self.doc.wall))

    def test_somebody_else_has_the_view(self) -> None:
        self.doc.borrowed = [self.doc.view.Id]
        self.assertStays("^Somebody else is editing this view", Clicked(self.doc.wall))

    def test_a_tilted_box(self) -> None:
        slope = math.radians(10)
        self.doc.view.box.Transform = revit_align.Transform(XYZ(0, 0, 0), XYZ(1, 0, 0), XYZ(0, math.cos(slope), math.sin(slope)), XYZ(0, -math.sin(slope), math.cos(slope)))
        self.assertStays("^This section box is tilted", Clicked(self.doc.wall))

    def test_revit_doesnt_do_it(self) -> None:
        for flaw in ("ignores", "shrinks", "slips"):
            setattr(self.doc.view, flaw, True)
            self.assertStays("^Revit didn't turn the section box the way it should", Clicked(self.doc.wall))
            setattr(self.doc.view, flaw, False)
        self.doc.refuses_turns = True
        self.assertStays("^Revit can't turn the section box: The section box is locked.$", Clicked(self.doc.wall))


if __name__ == "__main__":
    unittest.main()
