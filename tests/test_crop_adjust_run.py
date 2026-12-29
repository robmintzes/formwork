"""Bulk Crop Adjust, end to end on the stand-in Revit: what a request makes of every view, the drawing and the numbers for the
page, the window's calls and the run. What only Revit can answer is in the live list at the end of the tool's guide."""

from __future__ import annotations

import copy
import math
import types
import unittest
from unittest import mock

from tests.support import revit_crops as revit
from tests.support.crop_adjust import loaded, tower, uidoc
from tests.support.revit_crops import LEAST, View
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")
INCH = 1 / 12


def refuse(*args):
    raise revit.Refusal("Not now.")


class ToolCase(unittest.TestCase):
    def setUp(self):
        self.use(revit.project())

    def use(self, doc, *selected):
        self.doc, self.alerts = doc, []
        context = loaded(PROFILE, doc, self.alerts)
        self.script = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.views = {element.Name: element for element in doc.all() if isinstance(element, View)}
        self.open(*selected)

    def open(self, *selected):
        self.window = self.script.CropAdjustWindow(self.doc, uidoc(self.doc, *[self.views[name] for name in selected]))

    def id(self, *names):
        """What the page calls these views."""
        return [self.window.number_of(self.views[name]) for name in names]

    def delete(self, name):
        self.doc.elements.pop(self.views[name].Id.Value)

    def show_instead(self, name, other):
        """Another view in this one's viewport, as Revit lets a user choose."""
        next(port for port in self.doc.all() if isinstance(port, revit.Viewport) and port.ViewId == self.views[name].Id).ViewId = self.views[other].Id

    def preview(self, *names, left_out=(), shown=None, scope=None, **settings):
        """The model for these views, with the first one drawn. A text in ``sides`` or ``offsets`` goes for all four. The sheet, when
        that is the scope, is A-101."""
        for group in ("sides", "offsets"):
            if isinstance(settings.get(group), str):
                settings[group] = {"top": settings[group]}
        names = names or ("Level 1",)
        return self.window.preview(self.id(*names), self.id(shown or names[0])[0], settings, self.id(*left_out), scope, self.id("Floor plans")[0] if scope == "sheet" else None)

    def apply(self, *names, **settings):
        return self.window.apply(self.preview(*names, **settings)["revision"])

    def row(self, model, name):
        return next(row for row in model["views"] if row["name"] == name)


class StartTests(ToolCase):
    def test_what_the_window_starts_with(self):
        init = self.window.init_data()
        self.assertEqual([(view["name"], view["kind"], view["sheet"]) for view in init["views"]], [
            ("East", "Elevation", ""), ("Level 1", "Floor plan", "A-101"), ("Level 1 - East half", "Floor plan", ""), ("Level 1 - Split", "Floor plan", ""),
            ("Level 2", "Floor plan", "A-101"), ("Section 1", "Section", "A-102"), ("Wing - Enlarged", "Floor plan", "A-102")])
        self.assertEqual((init["start"], init["active"]["name"]), ({"views": self.id("Level 1"), "from": "view", "ignored": 0}, "Level 1"))
        self.assertEqual(init["sheet"], {"id": self.id("Floor plans")[0], "name": "A-101 - Floor plans", "views": self.id("Level 1", "Level 2", "Key")})
        self.assertEqual([(view["name"], view["kind"]) for view in init["more"]], [("Key", "Legend")])
        self.assertEqual((init["settings"]["mode"], init["settings"]["measured"], init["settings"]["linked"], init["metric"]), ("expand", "sheet", True, False))
        self.assertEqual((init["here"], init["one"]), (None, "1'-0\""))

    def test_the_selection_comes_first(self):
        grid = next(element for element in self.doc.all() if isinstance(element, revit.Grid))
        port = next(element for element in self.doc.all() if isinstance(element, revit.Viewport) and element.Name == "Level 2")
        gone = View(self.doc, "Gone", box=(0, 0, 1, 1))
        self.window = self.script.CropAdjustWindow(self.doc, uidoc(self.doc, self.views["Details"], port, self.views["Level 2"], grid, self.views["Working plans"], gone))
        self.doc.elements.pop(gone.Id.Value)
        start = self.window.init_data()["start"]
        self.assertEqual(start, {"views": self.id("Wing - Enlarged", "Section 1", "Notes", "Level 2"), "from": "selection", "ignored": 2})

    def test_on_a_sheet_it_starts_with_its_views_and_without_a_crop_with_nothing(self):
        self.doc.ActiveView = self.views["Details"]
        init = self.window.init_data()
        self.assertEqual((init["start"]["from"], init["start"]["views"], init["active"]), ("sheet", self.id("Wing - Enlarged", "Section 1", "Notes"), None))
        self.assertIsNone(init["here"], "a sheet is no view to choose")
        self.doc.ActiveView = self.views["Site"]
        self.assertEqual(self.window.init_data()["here"], {"name": "Site", "why": "Its crop is off. Turn on Crop View, then come back."})
        for active in ("Site", None):
            self.doc.ActiveView = self.views.get(active)
            init = self.window.init_data()
            self.assertEqual((init["start"], init["active"], init["sheet"]), ({"views": [], "from": "none", "ignored": 0}, None, None))
        self.doc.ActiveView = self.views["Details"]
        found = self.doc.GetElement
        with mock.patch.object(self.doc, "GetElement", lambda key: copy.copy(found(key)), create=True):      # Revit gives a new object each time
            self.assertEqual([view["name"] for view in self.window.init_data()["more"]], ["Notes"])
        self.doc.ActiveView = self.views["Key"]         # a legend on a sheet: its neighbors
        self.assertEqual(self.window.init_data()["start"]["from"], "sheet")

    def test_the_command(self):
        shown = []
        with mock.patch.object(self.script.CropAdjustWindow, "show", lambda window: shown.append(window), create=True):
            self.script.revit.uidoc = uidoc(self.doc)
            self.script.main()
            self.assertEqual((len(shown), self.alerts, self.doc.Application.DocumentChanged.handlers), (1, [], []))
            self.doc.IsFamilyDocument = True
            self.script.main()
            self.script.revit.uidoc = None
            self.script.main()
        self.assertEqual((len(shown), self.alerts), (1, ["Open a project first. The views of a family have no crops to change here."] * 2))


class RequestTests(ToolCase):
    def test_a_distance_on_the_sheet_goes_by_each_views_scale(self):
        model = self.preview("Level 1", "Section 1", sides='1/2"')
        self.assertEqual([(row["name"], row["now"], row["after"]) for row in model["views"]], [
            ("Level 1", ["100'-0\"", "80'-0\""], ["108'-0\"", "88'-0\""]), ("Section 1", ["94'-0\"", "50'-0\""], ["98'-0\"", "54'-0\""])])
        self.assertEqual(model["measured"], "1/2\" on the sheet is 4'-0\" at 1/8\" = 1'-0\" and 2'-0\" at 1/4\" = 1'-0\".")
        self.assertEqual((model["asked"]["crop"], model["asked"]["offsets"]), (dict.fromkeys(("top", "bottom", "left", "right"), '1/2"'), {}))
        model = self.preview("Level 1", "Level 1 - East half", mode="shrink", measured="model", linked=False, sides={"top": "2", "left": "0"}, annotation=True, offsets="4'")
        self.assertEqual(model["asked"], {"crop": {"top": "2'-0\""}, "offsets": dict.fromkeys(("top", "bottom", "left", "right"), "4'-0\"")}, "its distance is on the sheet all the same")
        self.assertEqual({row["name"]: row["offsets"] for row in model["views"]}, {"Level 1": True, "Level 1 - East half": False})
        model = self.preview("Level 1", "Section 1", sides="2'", measured="model")
        self.assertEqual([row["after"] for row in model["views"]], [["104'-0\"", "84'-0\""], ["98'-0\"", "54'-0\""]])
        self.assertEqual(model["measured"], "The same distance in every view, whatever its scale.")

    def test_single_sides_and_shrinking(self):
        model = self.preview(mode="shrink", linked=False, sides={"top": '1"', "left": '1/2"', "right": "", "bottom": "0"})
        self.assertEqual(model["drawing"]["after"], [[-6, -10], [90, -10], [90, 62], [-6, 62]])
        self.assertEqual([(move["side"], move["by"], move["text"]) for move in model["drawing"]["moves"]], [("top", -8, "-8'-0\""), ("left", -4, "-4'-0\"")])
        self.assertEqual(model["cards"][0], {"name": "Sides", "value": "Move in", "note": "Top 8'-0\" and left 4'-0\"."})
        model = self.preview(linked=False, sides={"top": '1/2"', "left": '1/2"'})
        self.assertEqual(model["cards"][0], {"name": "Top and left", "value": "4'-0\" out", "note": "1/2\" on the sheet at 1/8\" = 1'-0\"."})
        self.assertEqual(self.preview(linked=False, sides={"right": "1'"}, measured="model")["cards"][0], {"name": "Right", "value": "1'-0\" out", "note": "Measured in the model."})

    def test_a_size_keeps_the_middle(self):
        model = self.preview(mode="size", measured="model", size={"width": "50'", "height": ""})
        self.assertEqual(model["drawing"]["after"], [[15, -10], [65, -10], [65, 70], [15, 70]])
        self.assertEqual(model["cards"][0], {"name": "Crop", "value": "New size", "note": "Its middle stays where it is."})
        self.assertEqual(model["cards"][1:], [{"name": "Width", "value": "50'-0\"", "note": "Was 100'-0\", 50'-0\" narrower"}, {"name": "Height", "value": "80'-0\"", "note": "No change"}])
        self.assertEqual(self.preview(mode="size", size={"width": '10"', "height": '5"'})["views"][0]["after"], ["80'-0\"", "40'-0\""])
        self.assertEqual(self.row(self.preview(mode="size", measured="model", size={"width": "100'"}), "Level 1")["why"], "Its crop has that size already.")

    def test_a_distance_in_the_building_that_is_measured_on_the_sheet(self):
        self.assertEqual(self.preview(sides="2")["far"], "2'-0\" on the sheet is 192'-0\" in the model at 1/8\" = 1'-0\". For a distance in the building, choose In the model.")
        self.assertRegex(self.preview(mode="size", size={"width": "40'"})["far"], "^40'-0\" on the sheet is 3840'-0\" in the model")
        for settings in (dict(sides='4"'), dict(mode="size", size={"width": "49\""})):
            self.assertRegex(self.preview(**settings)["far"], "on the sheet is", settings)
        for settings in (dict(sides="2", measured="model"), dict(sides='3 7/8"'), dict(sides="2", mode="shrink"), {}, dict(annotation=True, offsets="2"),
                         dict(mode="size", size={"width": "48\"", "height": "36\""})):
            self.assertEqual(self.preview(**settings)["far"], "", settings)

    def test_a_crop_that_would_be_nothing(self):
        for settings, why in ((dict(mode="shrink", sides="60'", measured="model"), "Nothing would be left of its crop."),
                              (dict(mode="size", size={"height": "0.005"}, measured="model"), "That is too small for a crop.")):
            model = self.preview(**settings)
            self.assertEqual((model["can_run"], model["views"][0]["state"], model["views"][0]["why"], model["drawing"]["after"]), (False, "stays", why, None))
            self.assertEqual(model["cards"][0], {"name": "This view", "value": "Stays as it is", "note": why})

    def test_what_is_not_a_length(self):
        for settings, errors in (
                (dict(sides="wide"), {"sides.top": "\"wide\" is not a length. Try 4' 6\", 1/2\" or 25 mm."}),
                (dict(sides="-2'"), {"sides.top": "Enter zero or more. Shrink moves the sides the other way."}),
                (dict(sides="-2'", mode="shrink"), {"sides.top": "Enter zero or more. Expand moves the sides the other way."}),
                (dict(mode="size", size={"width": "0"}), {"size.width": "Enter more than zero."}),
                (dict(sides="9" * 40), {"sides.top": "9" * 40 + " is too far for Revit."}),
                (dict(mode="size", size={"width": "10'"}, annotation=True, offsets="-1"), {"offsets.top": "Enter zero or more."}),
                (dict(sides="1'", annotation=True, annotation_linked=False, offsets={"left": "x", "top": '1"'}), {"offsets.left": "\"x\" is not a length. Try 4' 6\", 1/2\" or 25 mm."})):
            model = self.preview(**settings)
            self.assertEqual((model["errors"], model["asks"], model["can_run"]), (errors, False, False), settings)
        self.assertEqual(self.preview(linked=True, sides={"top": "1'", "left": "nonsense"})["errors"], {}, "a linked side isn't read")

    def test_nothing_asked_is_no_mistake(self):
        for settings in ({}, dict(sides="0"), dict(sides="  "), dict(annotation=False, offsets='1"')):
            model = self.preview("Level 1", "Level 2", "Key", **settings)
            self.assertEqual((model["asks"], model["can_run"], model["errors"]), (False, False, {}), settings)
            self.assertEqual([(row["name"], row["state"]) for row in model["views"]], [("Key", "stays"), ("Level 1", "ready"), ("Level 2", "locked")])
            self.assertEqual(model["cards"][0]["note"], "Type a distance to see what moves.")
        self.assertEqual(self.preview("Level 2", detach=True)["views"][0]["state"], "ready")

    def test_settings_are_what_they_can_be(self):
        clean = self.script.plans.settings_from
        first = clean(None)
        for sent in ({}, [], {"mode": "grow", "measured": 3, "linked": None, "sides": [1], "size": {"width": 4}, "offsets": {"top": "9" * 41}, "detach": "yes", "annotation": 1}):
            self.assertEqual(clean(sent), first)
        self.assertEqual((first["linked"], first["annotation_linked"], first["annotation"], first["detach"]), (True, True, False, False))
        sent = dict(first, mode="size", measured="model", linked=False, sides=dict(first["sides"], left=u"1\""), size={"width": "3", "height": " 4 "}, detach=True)
        self.assertEqual(clean(sent), dict(sent, size={"width": "3", "height": "4"}))


class ViewTests(ToolCase):
    def test_views_that_stay_say_why(self):
        self.views["Section 1"].Scale = 0
        self.views["East"].refuses = "unreadable"
        self.views["Level 1 - East half"].shape, self.views["Level 1 - East half"].outlines = [(40, -10), (90, -10), (40, 70)], 2
        self.doc.IsWorkshared, self.doc.borrowed = True, [self.views["Level 2"].Id]
        names = ("Level 1", "Level 2", "Key", "Notes", "{3D}", "Site", "Level 1 - Split", "Section 1", "East", "Level 1 - East half", "Floor plans")
        model = self.preview(*names, sides="1'")
        self.assertEqual({row["name"]: row["why"] for row in model["views"] if row["state"] == "stays"}, {
            "Level 2": "Someone else is editing it.", "Key": "A legend has no crop.", "Notes": "A drafting view has no crop.", "{3D}": "The crop of a 3D view can't be changed here.",
            "Site": "Its crop is off. Turn on Crop View, then come back.", "Level 1 - Split": "Its crop is split into parts, which can't be moved together.",
            "Section 1": "It has no scale.", "East": "Revit did not give its crop (The view can't tell its crop).", "Level 1 - East half": "Its crop has more than one outline.",
            "Floor plans": "A view like this has no crop that can be changed here."})
        self.assertEqual(model["counts"], {"changes": 1, "left_out": 0, "ready": 0, "locked": 0, "stays": 10})
        self.assertEqual(self.preview("Level 1 - Split", sides="1'")["drawing"]["now"][0], [-10, -10], "it is drawn anyway")
        self.assertEqual(self.preview("Working plans", sides="1'")["views"][0]["why"], "A view template has no crop of its own.")
        self.views["Wing - Enlarged"].curved = True
        self.assertEqual(self.preview("Wing - Enlarged", sides="1'")["views"][0]["why"], "Its crop has a curved side, which can't be moved here.")
        self.assertIsNone(self.preview("Key", sides="1'")["drawing"])

    def test_who_has_a_view_is_asked_every_time(self):
        level = self.views["Level 1"].Id
        self.doc.IsWorkshared, self.doc.newer = True, {}

        def why():
            return self.row(self.preview("Level 1", "Section 1", sides="1'"), "Level 1")["why"]
        self.assertEqual(why(), "")
        self.doc.borrowed = [level]             # nothing that Revit's DocumentChanged tells
        self.assertEqual(why(), "Someone else is editing it.")
        self.doc.borrowed = []
        self.assertEqual(why(), "")
        for status, words in (("UpdatedInCentral", "The central model has a newer version of it. Use Reload Latest, then come back."),
                              ("DeletedInCentral", "Someone else has deleted it in the central model."), ("NotYetInCentral", "")):
            self.doc.newer = {level: status}
            self.assertEqual(why(), words)
        self.doc.newer, self.doc.IsDetached = {level: "UpdatedInCentral"}, True
        self.assertEqual(why(), "", "a detached copy has no central model")
        with mock.patch.object(self.script.reader.DB.WorksharingUtils, "GetCheckoutStatus", refuse):
            self.assertEqual(why(), "Revit did not say whether someone else has it (Not now).")
        self.doc.IsWorkshared, self.doc.borrowed = False, [level]
        self.assertEqual(why(), "", "nobody else has a project that isn't shared")

    def test_a_view_that_someone_took_since_stops_the_run_once(self):
        self.doc.IsWorkshared = True
        model = self.preview("Level 1", "Section 1", sides="1'")
        self.doc.borrowed = [self.views["Level 1"].Id]
        self.assertEqual(self.window.apply(model["revision"])["changed"], [{"view": "Level 1", "what": "It would no longer change. Someone else is editing it."}])
        self.assertEqual([view["name"] for view in self.apply("Level 1", "Section 1", sides="1'")["done"]["views"]], ["Section 1"])

    def test_a_view_that_breaks_costs_the_others_nothing(self):
        self.views["Section 1"].GetDependentViewIds = lambda: 1 / 0
        model = self.preview("Level 1", "Section 1", sides="1'")
        self.assertEqual([(row["state"], row["why"]) for row in model["views"]], [("changes", ""), ("stays", "Revit did not give its crop (it stopped with an error).")])

    def test_loops_are_the_same_wherever_they_start(self):
        same, box = self.script.plans.same_loop, [[0, 0], [4, 0], [4, 2], [0, 2]]
        for other, found in ((box[2:] + box[:2], True), (box[::-1], True), ([[0, 0], [1, 0], [4, 0], [4, 2], [0, 2]], True), ([[0, 0], [4, 0], [4, 2], [0, 2.01]], False),
                             ([[0, 0], [2, 0.0001], [4, 0], [4, 2], [0, 2]], False),
                             ([box[0], box[2], box[1], box[3]], False), (box[:3], False), (box[:3] + [[9, 9], [0, 2]], False)):
            self.assertIs(same(box, other), found, other)

    def test_every_side_has_to_move_out_or_in(self):
        out, box, up = self.script.plans.moved_out, [[0, 0, 0], [4, 0, 0], [4, 2, 0], [0, 2, 0]], [0, 0, 1]
        larger, smaller = [[-1, -1, 0], [5, -1, 0], [5, 3, 0], [-1, 3, 0]], [[0.5, 0.5, 0], [3.5, 0.5, 0], [3.5, 1.5, 0], [0.5, 1.5, 0]]
        past = [[2.5, 2.5, 0], [1.5, 2.5, 0], [1.5, -0.5, 0], [2.5, -0.5, 0]]           # in by 2.5, and out again on the other side
        for after, by, found in ((larger, 1, True), (larger[2:] + larger[:2], 1, True), (larger, -1, False), (smaller, -0.5, True), (smaller, -1, False), (past, -2.5, False),
                                 (larger[:3], 1, False), (larger[:1] + [[2, -1, 0]] + larger[1:], 1, True), ([[-1, -1, 0], [5, -1, 0], [5, 4, 0], [-1, 4, 0]], 1, False)):
            self.assertIs(out(box, after, up, by), found, (after, by))
        self.assertTrue(out([[0, 0, 0], [0, 2, 0], [4, 2, 0], [4, 0, 0]], larger[::-1], [0, 0, -1], 1), "drawn the other way around")
        self.assertIsNone(self.script.plans.normal_of(box[:2]))

    def test_a_scope_box_locks_its_views(self):
        model = self.preview("Level 1", "Level 2", sides='1/2"')
        self.assertEqual((self.row(model, "Level 2")["state"], self.row(model, "Level 2")["why"], model["counts"]["locked"]), ("locked", "Scope box Core sets its crop.", 1))
        model = self.preview("Level 2", sides='1/2"', annotation=True, offsets='1/2"')
        self.assertEqual((model["views"][0]["state"], model["views"][0]["after"], model["views"][0]["notes"]), ("changes", None, ["Scope box Core sets its crop."]), "its annotation crop is free")
        self.assertEqual(model["cards"][0], {"name": "Crop", "value": "Stays as it is", "note": "Only the annotation crop changes."})

    def test_a_crop_that_is_no_rectangle(self):
        model = self.preview("Wing - Enlarged", sides='1/2"')
        rounded = [[round(x, 6) + 0.0, round(y, 6) + 0.0] for x, y in model["drawing"]["after"]]
        self.assertEqual(rounded, [[-2, -2], [42, -2], [42, 16], [24, 16], [24, 32], [-2, 32]])
        self.assertEqual(model["drawing"]["moves"], [{"side": "all", "by": 2, "text": "+2'-0\""}])
        self.assertEqual((model["cards"][0]["name"], model["cards"][0]["value"], model["views"][0]["after"]), ("Every side", "2'-0\" out", ["44'-0\"", "34'-0\""]))
        for settings, why in ((dict(linked=False, sides={"top": "1'"}), "Its crop isn't a rectangle, so it needs the same distance on every side."),
                              (dict(mode="size", size={"width": "1'"}), "Its crop isn't a rectangle and can't be set to a size. Use Expand or Shrink, with the same distance on every side."),
                              (dict(mode="shrink", measured="model", sides="8'"), "Revit can't move the outline of its crop that far.")):
            self.assertEqual(self.preview("Wing - Enlarged", **settings)["views"][0]["why"], why)
        self.views["Wing - Enlarged"].refuses_shape = True
        self.window.forget()
        self.assertEqual(self.preview("Wing - Enlarged", sides="1'")["views"][0]["why"], "Revit can't move the outline of its crop that far.")

    def test_an_outline_may_come_in_either_coordinates_or_in_neither(self):
        view = self.views["Wing - Enlarged"]
        view.outline_in = "view"
        self.assertEqual(self.preview("Wing - Enlarged", sides='1/2"')["drawing"]["after"][0], [-2, -2])
        view.shifts_shape = 0.1
        self.assertEqual(self.apply("Wing - Enlarged", sides='1/2"')["done"]["views"][0]["reason"], "Its crop did not come out as it was drawn.")

    def test_an_outline_that_is_nowhere_stays(self):
        view = self.views["Wing - Enlarged"]
        view.box, before = (0, 0, 44, 30), view.shape           # Revit's box doesn't fit the outline
        for settings in (dict(sides='1/2"'), dict(mode="size", size={"width": "10'"})):
            model = self.preview("Wing - Enlarged", **settings)
            self.assertEqual((model["can_run"], model["views"][0]["state"], model["views"][0]["after"], model["views"][0]["why"]),
                             (False, "stays", None, "Revit doesn't say where the outline of its crop is."))
        self.assertEqual((model["drawing"]["after"], model["drawing"]["note"]), (None, "Drawn as a rectangle, because Revit doesn't say where its outline is."))
        done = self.apply("Wing - Enlarged", sides='1/2"', annotation=True, offsets='1/2"')["done"]
        self.assertEqual((done["status"], done["views"][0]["said"], view.shape), ("success", ["annotation crop changed"], before), "its annotation crop is a distance from it")

    def test_which_way_out_is_is_found_by_the_area(self):
        offset = revit.CurveLoop.CreateViaOffset
        with mock.patch.object(revit.CurveLoop, "CreateViaOffset", staticmethod(lambda loop, distance, normal: offset(loop, -distance, normal))):
            self.assertEqual(self.preview("Wing - Enlarged", sides='1/2"')["views"][0]["after"], ["44'-0\"", "34'-0\""])

    def turn(self, name, way):
        """A view's viewport, turned on its sheet."""
        next(port for port in self.doc.all() if isinstance(port, revit.Viewport) and port.ViewId == self.views[name].Id).Rotation = way
        self.window.forget()

    def test_a_view_that_is_turned_on_its_sheet(self):
        """Turned clockwise, its top is at the right of the sheet, and its left side at the top."""
        view = self.views["Level 1"]            # (-10, -10, 90, 70)
        view.offsets = (1 * INCH, 2 * INCH, 3 * INCH, 4 * INCH)
        for way, box, offsets in (("Clockwise", (-14, -10, 90, 70), (3, 4, 2, 1)), ("Counterclockwise", (-10, -10, 94, 70), (4, 3, 1, 2))):
            self.turn("Level 1", way)
            model = self.preview(linked=False, sides={"top": "4'"}, measured="model")
            self.assertEqual((model["views"][0]["now"], model["views"][0]["after"]), (["80'-0\"", "100'-0\""], ["80'-0\"", "104'-0\""]), way)
            self.assertEqual([(move["side"], move["by"]) for move in model["drawing"]["moves"]], [("top", 4)])
            left, bottom, right, top = self.script.plans.extents(model["drawing"]["now"])
            self.assertEqual((right - left, top - bottom, self.script.plans.extents(model["drawing"]["after"])), (80, 100, [left, bottom, right, top + 4]))
            self.assertEqual(self.script.plans.extents(model["drawing"]["annotation"]), [left - offsets[2] * 8, bottom - offsets[1] * 8, right + offsets[3] * 8, top + offsets[0] * 8])
            self.assertIn("It is turned {} on its sheet. Its sides, its width and its height are those on the sheet.".format(way.lower()), model["views"][0]["notes"])
            self.assertEqual(self.window.apply(model["revision"])["done"]["views"][0]["said"], ["80'-0\" × 104'-0\", was 80'-0\" × 100'-0\""])
            self.assertEqual((view.box, view.offsets), (box, (1 * INCH, 2 * INCH, 3 * INCH, 4 * INCH)))
            view.box = (-10, -10, 90, 70)
        self.turn("Level 1", "None")
        self.assertEqual(self.preview()["views"][0]["notes"], ["Its dependent view keeps its own crop."])

    def test_the_size_and_the_annotation_crop_of_a_turned_view(self):
        view = self.views["Level 1"]
        self.turn("Level 1", "Clockwise")
        self.apply(mode="size", measured="model", size={"width": "60'"}, annotation=True, annotation_linked=False, offsets={"top": '1/2"', "right": '1/4"'})
        self.assertEqual((view.box, view.offsets), ((-10, 0, 90, 60), (INCH / 4, INCH, INCH / 2, INCH)), "its width on the sheet is its height")

    def test_a_turned_outline_section_and_scope_box(self):
        self.turn("Wing - Enlarged", "Clockwise")
        for outline_in in ("project", "view"):
            wing = self.views["Wing - Enlarged"]
            wing.outline_in, before = outline_in, wing.shape
            model = self.preview("Wing - Enlarged", sides="2'", measured="model")
            now = {(round(x, 6) + 0.0, round(y, 6) + 0.0) for x, y in model["drawing"]["now"]}
            self.assertEqual(now, {(y, -x) for x, y in before}, outline_in)
            self.assertEqual(self.window.apply(model["revision"])["done"]["status"], "success")
            self.assertEqual({(round(x, 6) + 0.0, round(y, 6) + 0.0) for x, y in wing.shape}, {(-2, -2), (42, -2), (42, 16), (24, 16), (24, 32), (-2, 32)})
            wing.shape, wing.box = before, (0, 0, 40, 30)
            self.window.forget()
        for way, place in (("Clockwise", 14), ("Counterclockwise", -14)):
            self.turn("Section 1", way)
            level = next(line for line in self.preview("Section 1")["drawing"]["behind"] if line["name"] == "Level 2")
            self.assertEqual([x for x, _ in level["lines"][0]], [place, place], "a level is upright on the sheet")
        self.assertEqual(self.apply("Section 1", linked=False, sides={"left": "2'"}, measured="model")["done"]["status"], "success")
        self.assertEqual(self.views["Section 1"].box, (-6, -4, 88, 48))
        self.turn("Level 2", "Clockwise")
        self.assertEqual(self.apply("Level 2", linked=False, sides={"top": "2'"}, measured="model", detach=True)["done"]["status"], "success")
        self.assertEqual(self.views["Level 2"].box, (-12, -10, 90, 70))

    def test_a_viewport_that_was_turned_since(self):
        model = self.preview(linked=False, sides={"top": "1'"})
        self.turn("Level 1", "Clockwise")
        self.assertEqual(self.window.apply(model["revision"])["changed"], [{"view": "Level 1", "what": "Its place on a sheet is not what it was."}])

    def test_the_annotation_crop(self):
        model = self.preview(annotation=True, offsets='1/2"')
        self.assertEqual((model["views"][0]["state"], model["views"][0]["after"], model["drawing"]["after"]), ("changes", None, None))
        self.assertEqual((model["drawing"]["annotation"][0], model["drawing"]["annotation_after"][0]), ([-18, -18], [-22, -22]))
        self.assertEqual([(move["side"], move["by"], move["text"]) for move in model["drawing"]["offsets"]][:2], [("top", 4, "+1/2\""), ("bottom", 4, "+1/2\"")])
        self.assertEqual(model["cards"][3], {"name": "Annotation crop", "value": "1 1/2\"", "note": "Was 1\" from the crop, on the sheet."})
        model = self.preview("Level 2", mode="shrink", annotation=True, annotation_linked=False, offsets={"left": '1/4"'})
        self.assertEqual(model["cards"][3]["note"], "Was top 1\", bottom 1/2\", left 1\" and right 1\" from the crop, on the sheet. Now top 1\", bottom 1/2\", left 3/4\" and right 1\".")
        for measured in ("sheet", "model"):
            self.preview(mode="size", measured=measured, annotation=True, offsets='1/2"')
            self.assertAlmostEqual(self.window.plan.decisions[self.id("Level 1")[0]]["offsets"][0], INCH / 2)
        model = self.preview(sides='1/2"')
        self.assertEqual((model["drawing"]["annotation_after"][0], model["drawing"]["offsets"]), ([-22, -22], []), "it goes along")

    def test_the_least_that_an_annotation_crop_can_be(self):
        model = self.preview(mode="shrink", sides="1'", measured="model", annotation=True, annotation_linked=False, offsets={"top": '10"', "left": '10"', "right": '1/2"'})
        self.assertEqual(model["views"][0]["notes"], ["Its dependent view keeps its own crop.", "Annotation crop: top and left stop at 1/8\", the least that Revit allows."])
        self.assertEqual(self.window.plan.decisions[self.id("Level 1")[0]]["offsets"], [LEAST, INCH, LEAST, INCH / 2])
        self.assertEqual(self.preview("East", mode="shrink", annotation=True, offsets='1"')["views"][0]["why"], "Its annotation crop is as close as Revit allows, 1/8\" on the sheet.")
        self.assertEqual(self.preview(mode="size", annotation=True, offsets='1"')["views"][0]["why"], "Its annotation crop is like that already.")
        self.views["Section 1"].can_annotate = False
        self.assertEqual(self.preview("Section 1", annotation=True, offsets='1"')["views"][0]["why"], "It can't have an annotation crop.")
        self.assertEqual(self.preview("Level 1 - East half", annotation=True, offsets='1"')["views"][0]["why"], "Its annotation crop is off, so that stays as it is.")

    def test_dependent_views_are_named(self):
        self.assertEqual(self.preview("Level 1 - East half", sides="1'")["views"][0]["notes"], ["A dependent view of Level 1."])
        self.views["Level 1"].add_dependent("Level 1 - West half", (-10, -10, 40, 70))
        self.window.forget()
        self.assertEqual(self.preview(sides="1'")["views"][0]["notes"], ["Its 2 dependent views keep their own crops."])

    def test_what_is_behind_a_crop(self):
        behind = {line["name"]: line for line in self.preview()["drawing"]["behind"]}
        self.assertEqual((sorted(behind), behind["1"]["kind"], behind["1"]["lines"]), (["1", "2", "3", "4", "5", "A", "B", "R", "Ä"], "grid", [[[0, -16], [0, 76]]]))
        self.assertGreater(len(behind["R"]["lines"][0]), 20, "a round one stays round")
        section = self.preview("Section 1")["drawing"]["behind"]
        self.assertEqual([(line["kind"], line["name"], line["lines"][0][0][1]) for line in section], [
            ("level", "Level 1", 0), ("level", "Level 2 - Ceiling", 13.5), ("level", "Level 2", 14), ("level", "Level 3", 28), ("level", "Roof", 41)])
        self.views["Section 1"].box = (-6, -4, 88, 10)
        self.window.forget()
        self.assertEqual([line["name"] for line in self.preview("Section 1")["drawing"]["behind"]], ["Level 1", "Level 2 - Ceiling", "Level 2"], "as far as the drawing goes")
        turned = self.preview("Wing - Enlarged")["drawing"]["behind"]
        (x0, y0), (x1, y1) = next(line for line in turned if line["name"] == "4")["lines"][0]
        self.assertAlmostEqual(math.degrees(math.atan2(y1 - y0, x1 - x0)), 60)
        with mock.patch.object(revit.Level, "ProjectElevation", property(refuse), create=True):
            self.window.forget()
            for level in self.doc.all():
                level.__dict__.pop("ProjectElevation", None)
            self.assertEqual(self.preview()["drawing"]["behind"], [], "the drawing is still right without them")

    def test_lines_are_cut_at_the_edge(self):
        clip, box = self.script.plans.clip, [0, 0, 10, 10]
        for points, parts in (([[-5, 5], [15, 5]], [[[0, 5], [10, 5]]]), ([[2, 2], [4, 4], [6, 2]], [[[2, 2], [4, 4], [6, 2]]]), ([[-5, 20], [15, 20]], []),
                              ([[5, 5], [15, 5], [15, 8], [5, 8]], [[[5, 5], [10, 5]], [[10, 8], [5, 8]]]), ([[-5, 0], [5, 10]], [[[0, 5], [5, 10]]]), ([[3, 3], [3, 3]], [[[3, 3], [3, 3]]])):
            self.assertEqual(clip(points, box), parts, points)

    def test_views_are_in_the_order_of_their_sheets(self):
        for number in (2, 10):
            sheet = revit.ViewSheet(self.doc, "A-{}".format(number), "More")
            revit.Viewport(self.doc, sheet, View(self.doc, "Plan {}".format(number), box=(0, 0, 9, 9)))
        self.views = {element.Name: element for element in self.doc.all() if isinstance(element, View)}
        model = self.preview("East", "Plan 10", "Section 1", "Plan 2", "Level 2", "Level 1")
        self.assertEqual([row["name"] for row in model["views"]], ["Plan 2", "Plan 10", "Level 1", "Level 2", "Section 1", "East"])

    def test_metric_projects(self):
        self.use(revit.project(metric=True))
        model = self.preview("Level 1", "Section 1", sides="10")
        self.assertEqual(self.window.init_data()["one"], "1 mm")
        self.assertEqual((model["views"][0]["scale"], model["measured"]), ("1:96", "10 mm on the sheet is 960 mm at 1:96 and 480 mm at 1:48."))
        self.assertEqual(self.preview(mode="shrink", annotation=True, offsets="100 mm")["views"][0]["notes"][1], "Annotation crop: top, bottom, left and right stop at 3.2 mm, the least that Revit allows.")

    def test_printed_lengths_and_scales(self):
        plans = self.script.plans
        self.assertEqual([plans.sheet_length(inches / 12, False) for inches in (0.125, 0.5, 1, 1.5, 11.984375, 12, 30.75, 0)],
                         ['1/8"', '1/2"', '1"', '1 1/2"', '11 63/64"', "1'-0\"", "2'-6 3/4\"", '0"'])
        self.assertEqual([plans.sheet_length(feet, metric) for feet, metric in ((0.005 / 12, False), (0.00012 / 12, False), (0.02 / 304.8, True), (1e-12, False), (0, True))],
                         ['0.005"', '0.00012"', "0.02 mm", '0"', "0 mm"], "what isn't zero is never shown as zero")
        self.assertEqual([plans.scale_name(scale, False) for scale in (96, 128, 8, 100)], ["1/8\" = 1'-0\"", "3/32\" = 1'-0\"", "1 1/2\" = 1'-0\"", "1:100"])

    def test_a_small_distance_is_not_shown_as_nothing(self):
        for metric, shown in ((False, '0.005"'), (True, "0.02 mm")):
            self.use(revit.project(metric=metric))
            model = self.preview(sides=shown, measured="model")
            self.assertEqual((model["asked"]["crop"]["top"], model["drawing"]["moves"][0]["text"], model["cards"][0]["value"]), (shown, "+" + shown, shown + " out"))

    def test_a_large_project(self):
        self.use(tower())
        names = [name for name, view in self.views.items() if view.ViewType != "DrawingSheet"]
        model = self.preview(*names, sides='1/2"')
        self.assertEqual((len(model["views"]), model["counts"]["stays"], model["counts"]["locked"], model["counts"]["changes"]), (150, 15, 7, 128))
        self.assertTrue(model["measured"].endswith(" and other distances at 2 other scales."), model["measured"])


class RunTests(ToolCase):
    def test_several_views_in_one_step(self):
        done = self.apply("Level 1", "Section 1", "East", sides='1/2"', annotation=True, offsets='1/8"')["done"]
        self.assertEqual((done["status"], done["summary"]), ("success", "Changed 3 views"))
        self.assertEqual([(view["name"], view["said"]) for view in done["views"]], [
            ("Level 1", ["108'-0\" × 88'-0\", was 100'-0\" × 80'-0\"", "annotation crop changed"]), ("Section 1", ["98'-0\" × 54'-0\", was 94'-0\" × 50'-0\""]),
            ("East", ["208'-0\" × 55'-0\", was 200'-0\" × 47'-0\"", "annotation crop changed"])])
        self.assertEqual((self.views["Level 1"].box, self.views["Level 1"].depth), ((-14, -14, 94, 74), (-10.0, 0.0)), "how deep it is stays")
        self.assertAlmostEqual(self.views["East"].offsets[2], INCH / 4)
        self.assertEqual(self.doc.events, ["start Bulk Crop Adjust", "commit Bulk Crop Adjust"] * 3 + ["one step: Bulk Crop Adjust", "repaint"])

    def test_a_view_comes_off_its_scope_box_and_the_others_stay(self):
        self.views["Section 1"].scope_box = self.views["Level 2"].scope_box
        done = self.apply("Level 1", "Level 2", sides='1/2"', detach=True, left_out=())["done"]
        self.assertEqual(done["views"][1]["said"], ["104'-0\" × 84'-0\", was 100'-0\" × 80'-0\"", "off scope box Core"])
        self.assertEqual((self.views["Level 2"].scope_box, self.views["Level 2"].box), (revit.NONE, (-12, -12, 92, 72)))
        self.assertNotEqual(self.views["Section 1"].scope_box, revit.NONE)
        self.setUp()
        view = self.views["Level 2"]
        view._attach = lambda key: True
        done = self.apply("Level 2", sides='1/2"', detach=True)["done"]
        self.assertEqual((done["status"], view.box, done["views"][0]["reason"]), ("failed", (-10, -10, 90, 70), "It is still on scope box Core."))
        view.refuses_detach = True
        self.window.forget()
        self.assertEqual(self.preview("Level 2", sides="1'", detach=True)["views"][0]["why"], "Scope box Core sets its crop, and Revit doesn't let it come off.")

    def test_a_view_that_turns_or_moves_when_it_comes_off(self):
        for turned, moved in ((180, None), (90, None), (0, (5, 7))):
            self.setUp()
            view, frame = self.views["Level 2"], revit.revit_curves.revit_families.Transform
            view.box, scope = (-10, -10, 70, 70), view.scope_box
            if moved:           # the same place, seen from another origin
                view.without_box = frame(revit.XYZ(moved[0], moved[1], 3)), (-10 - moved[0], -10 - moved[1], 70 - moved[0], 70 - moved[1])
            else:
                cos, sin = round(math.cos(math.radians(turned))), round(math.sin(math.radians(turned)))
                view.without_box = frame(revit.XYZ(60, 60) if turned == 180 else revit.XYZ(60, 0), revit.XYZ(cos, sin), revit.XYZ(-sin, cos)), (-10, -10, 70, 70)
            done = self.apply("Level 2", sides='1/2"', detach=True)["done"]
            if moved:
                self.assertEqual((done["status"], view.box), ("success", (-17, -19, 67, 65)))
            else:
                self.assertEqual((done["views"][0]["reason"], view.scope_box), ("The view would turn when it comes off scope box Core.", scope))

    def test_how_far_a_section_sees_when_its_origin_moves(self):
        for depth, status in (((-5.0, 5.0), "success"), ((-10.0, 0.0), "failed")):         # the same planes from another origin, or others
            self.setUp()
            view = self.views["Section 1"]
            view.scope_box, view.box = self.views["Level 2"].scope_box, (-6, -4, 88, 46)
            view.without_box, view.leaves_depth = (revit.revit_curves.revit_families.Transform(revit.XYZ(0, 35, 0), revit.XYZ(1), revit.XYZ(0, 0, 1), revit.XYZ(0, -1)), view.box), depth
            done = self.apply("Section 1", sides="1'", detach=True)["done"]
            self.assertEqual((done["status"], done["views"][0]["reason"]), (status, "" if status == "success" else "How far the view sees would have changed."))

    def test_how_far_a_section_sees_stays(self):
        for name, status in (("Section 1", "failed"), ("Level 1", "success")):
            self.views[name].shifts_depth = 1.0
            done = self.apply(name, sides="1'")["done"]
            self.assertEqual((done["status"], done["views"][0]["reason"]), (status, "" if status == "success" else "How far the view sees would have changed."))

    def test_how_far_a_detail_sees_that_looks_down(self):
        view = View(self.doc, "Stair - Detail", "Detail", box=(0, 0, 10, 10), scale=12)
        self.views[view.Name], view.shifts_depth = view, 1.0
        self.assertEqual(self.apply(view.Name, sides="1'")["done"]["views"][0]["reason"], "How far the view sees would have changed.", "it is no plan")

    def test_a_small_change_that_revit_does_not_make(self):
        view = self.views["Level 1"]
        view.sticks = True
        done = self.apply(sides='0.005"', measured="model")["done"]
        self.assertEqual((done["status"], done["views"][0]["reason"]), ("failed", "Its crop did not come out as it was drawn."))
        view.sticks = False
        self.assertEqual(self.apply(sides='0.005"', measured="model")["done"]["status"], "success")
        for name in ("Level 1", "Wing - Enlarged"):
            model = self.preview(name, sides="0.0000001", measured="model")
            self.assertEqual((model["can_run"], model["views"][0]["why"]), (False, "That is too small to change its crop."), "nobody could tell whether it was made")

    def test_an_annotation_crop_alone_leaves_the_scope_box(self):
        done = self.apply("Level 2", annotation=True, offsets='1/2"', detach=True)["done"]
        self.assertEqual((done["views"][0]["said"], self.views["Level 2"].scope_box == revit.NONE), (["annotation crop changed"], False))

    def test_a_shape_moves_as_a_whole(self):
        self.apply("Wing - Enlarged", sides='1/2"')
        view = self.views["Wing - Enlarged"]
        self.assertEqual({(round(x, 6), round(y, 6)) for x, y in view.shape}, {(-2, -2), (42, -2), (42, 16), (24, 16), (24, 32), (-2, 32)})
        self.assertEqual(self.apply("Wing - Enlarged", mode="shrink", sides='1/2"')["done"]["status"], "success")
        self.assertEqual({(round(x, 6) + 0.0, round(y, 6) + 0.0) for x, y in view.shape}, {(0, 0), (40, 0), (40, 14), (22, 14), (22, 30), (0, 30)})

    def test_views_that_were_left_out_or_stay_are_not_touched(self):
        model = self.preview("Level 1", "Section 1", "Key", "Level 2", left_out=("Section 1", "Key"), sides='1/2"')
        self.assertEqual(model["counts"], {"changes": 1, "left_out": 1, "ready": 0, "locked": 1, "stays": 1})
        done = self.window.apply(model["revision"])["done"]
        self.assertEqual(([view["name"] for view in done["views"]], self.views["Section 1"].box), (["Level 1"], (-6, -4, 88, 46)))
        self.assertEqual(self.preview("Level 1", left_out=("Level 1",))["counts"]["left_out"], 1, "also before a distance is typed")

    def test_a_view_that_revit_refuses_costs_the_others_nothing(self):
        self.views["Section 1"].refuses = "The view is locked."
        self.views["East"].sticks = True
        done = self.apply("Level 1", "Section 1", "East", sides='1/2"')["done"]
        self.assertEqual((done["status"], done["summary"]), ("partial", "Changed 1 view; 2 stay as they were"))
        self.assertEqual([view["reason"] for view in done["views"]], ["", "Revit would not change it (The view is locked).", "Its crop did not come out as it was drawn."])
        self.assertEqual(self.views["Level 1"].on_paper(), (108, 88))

    def test_what_changes_a_view_again_after_it_was_done(self):
        """Another add-in can do that when a later view is committed. Then nothing is kept."""
        wing = [(-2, -2), (42, -2), (42, 16), (24, 16), (24, 32), (-2, 32)]
        crop, annotation = "Its crop did not come out as it was drawn.", "Its annotation crop did not come out as it was drawn."
        for name, changes, reason in (
                ("Level 1", dict(box=(-14, -14, 94, 74.001)), crop), ("Level 1", dict(offsets=(INCH, INCH, INCH, 2 * INCH)), annotation),
                ("Level 1", dict(annotates=False), annotation), ("Level 1", dict(Scale=48), "Its scale would have changed."),
                ("Level 1", dict(scope_box="Core"), "Its scope box would have changed."),
                ("Section 1", dict(depth=(-10.001, 0.0)), "How far the view sees would have changed."),
                ("Wing - Enlarged", dict(shape=wing[:2] + [(42, 16.001), (24, 16.001)] + wing[4:]), crop), ("Wing - Enlarged", dict(shape=None), crop),
                ("Level 1", dict(CropBoxActive=False), "Its crop is off. Turn on Crop View, then come back.")):
            self.setUp()
            view, last, commits = self.views[name], self.views["East"], []
            before = view.box, view.offsets, view.shape, last.box
            if "scope_box" in changes:
                changes = dict(scope_box=self.views["Level 2"].scope_box)

            def updater(transaction):
                commits.append(transaction)
                if len(commits) == 2:
                    view.__dict__.update(changes)
            self.doc.at_commit = updater
            done = self.apply(name, "East", sides='1/2"')["done"]
            self.assertEqual((done["status"], done["summary"], done["warnings"]),
                             ("failed", "Nothing was changed", ["Everything was put back, because {} did not stay as it was drawn. {}".format(name, reason)]), changes)
            self.assertEqual((view.box, view.offsets, view.shape, last.box), before)
            self.assertEqual(self.doc.events[-2:], ["taken back: Bulk Crop Adjust", "repaint"])

    def test_a_view_that_is_gone_after_it_was_done(self):
        commits = []
        self.doc.at_commit = lambda name: (commits.append(name), len(commits) == 2 and self.delete("Level 1"))
        done = self.apply("Level 1", "East", sides='1/2"')["done"]
        self.assertEqual(done["warnings"], ["Everything was put back, because Level 1 did not stay as it was drawn. It is no longer in the project."])

    def test_what_was_to_stay_is_looked_at_in_every_view(self):
        """What changes along with a view costs only that view."""
        view, regenerate = self.views["Level 1"], self.doc.Regenerate
        self.doc.Regenerate = lambda: (regenerate(), view.box != (-10, -10, 90, 70) and setattr(view, "offsets", (INCH, INCH, INCH, 2 * INCH)))
        done = self.apply("Level 1", "East", sides='1/2"')["done"]
        self.assertEqual([each["reason"] for each in done["views"]], ["Its annotation crop did not come out as it was drawn.", ""])

    def test_a_shaped_outline_is_compared_with_the_planned_one(self):
        """And not with the one that Revit makes during the run."""
        model = self.preview("Wing - Enlarged", sides="2'", measured="model")
        offset = self.script.reader.offset_loop
        with mock.patch.object(self.script.reader, "offset_loop", lambda view, by: offset(view, by + (0.001 if self.doc.IsModifiable else 0))):
            self.assertEqual(self.window.apply(model["revision"])["done"]["views"][0]["reason"], "Its crop did not come out as it was drawn.")

    def test_a_view_that_loses_its_crop_on_the_way(self):
        view, regenerate = self.views["Level 1"], self.doc.Regenerate
        self.doc.Regenerate = lambda: (regenerate(), setattr(view, "CropBoxActive", not view.waiting and view.box == (-10, -10, 90, 70)))
        done = self.apply("Level 1", "Section 1", sides='1/2"')["done"]
        self.assertEqual((done["status"], done["views"][0]["reason"]), ("partial", "Its crop is off. Turn on Crop View, then come back."))

    def test_an_annotation_crop_that_comes_out_differently(self):
        view = self.views["Level 1"]
        with mock.patch.object(revit, "LEAST", 0.2):
            done = self.apply(sides='1/2"', annotation=True, offsets='1/2"')["done"]
        self.assertEqual((done["views"][0]["reason"], view.on_paper(), view.offsets), ("Its annotation crop did not come out as it was drawn.", (100, 80), (INCH,) * 4))

    def test_when_nothing_works_there_is_nothing_to_undo(self):
        self.doc.failures = [("Bulk Crop Adjust", ("Error", "Can't keep the change."))]
        done = self.apply("Level 1", "Section 1", sides="1'")["done"]
        self.assertEqual((done["status"], done["summary"], [view["reason"] for view in done["views"]]),
                         ("failed", "Nothing was changed", ["Revit took the change back: Can't keep the change."] * 2))
        self.assertEqual((self.doc.events[-2:], self.views["Level 1"].on_paper()), (["taken back: Bulk Crop Adjust", "repaint"], (100, 80)))

    def test_what_revit_warns_about_and_what_breaks(self):
        self.doc.failures = [("Bulk Crop Adjust", ("Warning", "The crop is large."))]
        self.assertEqual(self.apply(sides="1'")["done"]["warnings"], ["Revit warns: The crop is large."])
        with mock.patch.object(self.script.writer, "ViewChange", side_effect=RuntimeError("broken")):
            done = self.apply(sides="1'")["done"]
        self.assertEqual((done["status"], done["warnings"]), ("failed", ["Revit stopped the change: broken"]))
        with mock.patch.object(self.script.writer.ViewChange, "in_words", side_effect=RuntimeError("broken")):
            self.window.uidoc.RefreshActiveView = lambda: 1 / 0
            done = self.apply(sides="1'")["done"]
        self.assertEqual((done["status"], done["views"][0]["said"]), ("success", []), "what is done is reported as done")
        group = self.script.writer.DB.TransactionGroup
        with mock.patch.object(group, "Assimilate", return_value="RolledBack"):
            done = self.apply(sides="1'")["done"]
        self.assertEqual((done["status"], done["warnings"]), ("failed", ["Revit did not finish the change."]))
        with mock.patch.object(group, "Assimilate", return_value="RolledBack"), mock.patch.object(group, "RollBack", return_value="Pending"):
            self.assertEqual(self.apply(sides="1'")["done"]["summary"], "The change may be partly there")


class WindowTests(ToolCase):
    def test_only_the_last_preview_can_run_and_only_once(self):
        first, last = self.preview(sides="1'"), self.preview(sides="2'")
        for stale in (first["revision"], None):
            with self.assertRaisesRegex(ValueError, "preview has changed"):
                self.window.apply(stale)
        self.assertEqual(self.window.apply(last["revision"])["done"]["status"], "success")
        for call in (lambda: self.window.apply(last["revision"]), lambda: self.window.apply(self.preview()["revision"])):
            with self.assertRaisesRegex(ValueError, "preview has changed"):
                call()

    def test_a_project_that_changed_so_that_something_else_would_happen(self):
        view = self.views["Level 1"]

        def meanwhile(change, *names, **settings):
            model = self.preview(*(names or ("Level 1", "Section 1")), **dict({"sides": '1/2"'}, **settings))
            change()
            before = list(self.doc.events)
            found = self.window.apply(model["revision"])
            self.assertEqual(self.doc.events, before)
            self.window.forget()
            return found["changed"]
        other = "Its crop is not what it was."
        self.assertEqual(meanwhile(lambda: setattr(view, "box", (-10, -10, 95, 70))), [{"view": "Level 1", "what": other}])
        self.assertEqual(meanwhile(lambda: setattr(view, "Scale", 48)), [{"view": "Level 1", "what": "Its scale is not what it was."}])
        self.assertEqual(meanwhile(lambda: setattr(view, "offsets", (INCH, INCH, INCH, 0.2))), [{"view": "Level 1", "what": "Its annotation crop is not what it was."}])
        self.assertEqual(meanwhile(lambda: setattr(view, "annotates", False)), [{"view": "Level 1", "what": "Its annotation crop is not what it was."}])
        self.assertEqual(meanwhile(lambda: setattr(view, "scope_box", self.views["Level 2"].scope_box), detach=True), [{"view": "Level 1", "what": "Its scope box is not what it was."}])
        self.assertEqual(meanwhile(lambda: setattr(view, "CropBoxActive", False), detach=True),
                         [{"view": "Level 1", "what": "It would no longer change. Its crop is off. Turn on Crop View, then come back."}])
        self.assertEqual(meanwhile(lambda: setattr(self.views["Wing - Enlarged"], "shape", [(0, 0), (40, 0), (40, 15), (22, 15), (22, 30), (0, 30)]), "Wing - Enlarged"),
                         [{"view": "Wing - Enlarged", "what": other}])
        self.views["Wing - Enlarged"].box = (0, 0, 44, 30)      # Revit doesn't say where the outline is, but it is another one
        self.assertEqual(meanwhile(lambda: setattr(self.views["Wing - Enlarged"], "shape", [(0, 0), (40, 0), (40, 16), (22, 16), (22, 30), (0, 30)]), "Wing - Enlarged",
                                   sides="", annotation=True, offsets='1/2"'),
                         [{"view": "Wing - Enlarged", "what": other}])
        view.CropBoxActive, view.scope_box = True, revit.NONE
        self.assertEqual(meanwhile(lambda: setattr(view, "frame", revit.revit_curves.revit_families.Transform(revit.XYZ(), revit.XYZ(0, 1), revit.XYZ(-1, 0)))), [{"view": "Level 1", "what": other}])
        self.assertEqual(meanwhile(lambda: self.delete("Section 1"), "Section 1"), [{"view": "Section 1", "what": "It is no longer in the project."}])
        self.assertEqual(self.window.preview([self.id("Level 1")[0], 4711, "4711"], None, {})["gone"], [4711])

    def test_it_is_what_a_view_was_planned_from_that_counts(self):
        """Not only where it ends up."""
        view, section = self.views["Level 1"], self.views["Section 1"]

        def meanwhile(change, *names, **settings):
            model = self.preview(*names, **settings)
            self.assertTrue(model["can_run"])
            change()
            return self.window.apply(model["revision"]).get("changed")
        size = dict(mode="size", measured="model", size={"width": "100'"}, annotation=True, offsets='1/2"')
        self.assertEqual(meanwhile(lambda: setattr(view, "box", (-15, -10, 95, 70)), "Level 1", **size), [{"view": "Level 1", "what": "Its crop is not what it was."}], "its crop was to stay")
        self.assertEqual(view.box, (-15, -10, 95, 70))
        self.assertEqual(meanwhile(lambda: setattr(view, "Scale", 48), "Level 1", sides="1'", measured="model"), [{"view": "Level 1", "what": "Its scale is not what it was."}])
        self.assertEqual(meanwhile(lambda: setattr(section, "depth", (-20.0, 0.0)), "Section 1", sides="1'"), [{"view": "Section 1", "what": "How far it sees is not what it was."}])
        self.assertIsNone(meanwhile(lambda: setattr(view, "depth", (-20.0, 0.0)), "Level 1", sides="1'"), "a plan's depth means nothing")

    def test_another_view_or_scope_box_in_the_place_of_one(self):
        """Revit gives an element another id at a sync, and its old one to another element."""
        view, other = self.views["Level 1"], View(self.doc, "New", box=(-10, -10, 90, 70), offsets=(INCH,) * 4)
        model = self.preview("Level 1", "Section 1", sides="1'")
        del self.doc.elements[other.Id.Value]
        other.Id = self.doc.renumber(view)
        self.doc.elements[other.Id.Value] = other
        self.assertEqual(self.window.apply(model["revision"])["done"]["status"], "success")
        self.assertNotEqual(view.box, (-10, -10, 90, 70))
        self.assertEqual(other.box, (-10, -10, 90, 70), "it has the id that the page was given")
        model = self.preview("Level 1", sides="1'")
        self.delete("Level 1")
        self.assertEqual(self.window.apply(model["revision"])["changed"], [{"view": "Level 1", "what": "It is no longer in the project."}])
        self.assertEqual(self.preview("Level 1")["gone"], self.id("Level 1"))
        model = self.preview("Level 2", sides="1'", detach=True)
        self.views["Level 2"].scope_box = revit.ScopeBox(self.doc, "Core").Id
        self.assertEqual(self.window.apply(model["revision"])["changed"], [{"view": "Level 2", "what": "Its scope box is not what it was."}], "another one of the same name")
        model = self.preview("Section 1", sides="1'")
        port = next(element for element in self.doc.all() if isinstance(element, revit.Viewport) and element.Name == "Section 1")
        port.SheetId = self.views["Floor plans"].Id
        self.assertEqual(self.window.apply(model["revision"])["changed"], [{"view": "Section 1", "what": "Its place on a sheet is not what it was."}])

    def test_a_sheet_that_shows_other_views_now(self):
        on_sheet, before = ("Level 1", "Level 2", "Key"), self.views["Level 1"].box
        model = self.preview(*on_sheet, scope="sheet", sides="1'")
        self.assertEqual((model["on"], model["off"]), ([], []))
        self.show_instead("Level 1", "East")
        self.assertEqual(self.window.apply(model["revision"]), {"changed": [{"view": "Level 1", "what": "It is no longer on the sheet."}, {"view": "East", "what": "It is on the sheet now."}]})
        self.assertEqual((self.views["Level 1"].box, self.doc.events), (before, []))
        model = self.preview(*on_sheet, scope="sheet", sides="1'")          # the page still has its old list
        self.assertEqual((model["on"], model["off"], model["gone"]), ([{"id": self.id("East")[0], "name": "East", "kind": "Elevation", "sheet": "A-101"}], self.id("Level 1"), []))
        self.assertEqual([row["name"] for row in model["views"]], ["East", "Key", "Level 2"])
        self.assertEqual([view["name"] for view in self.window.apply(model["revision"])["done"]["views"]], ["East"])
        self.assertEqual(self.preview(*on_sheet, sides="1'")["off"], [], "views that were picked stay picked")
        self.delete("Level 2")
        self.doc.elements.pop(next(port.Id.Value for port in self.doc.all() if isinstance(port, revit.Viewport) and port.Name == "Level 2"))
        model = self.preview("East", "Level 2", "Key", scope="sheet", sides="1'")
        self.assertEqual((model["gone"], model["off"]), (self.id("Level 2"), []))
        self.doc.elements.pop(self.views["Floor plans"].Id.Value)
        self.assertEqual(self.window.apply(model["revision"])["changed"][0], {"view": "East", "what": "It is no longer on the sheet."})

    def test_a_selected_viewport_that_shows_another_view_now(self):
        port = next(element for element in self.doc.all() if isinstance(element, revit.Viewport) and element.Name == "Level 1")
        self.window = self.script.CropAdjustWindow(self.doc, uidoc(self.doc, port, self.views["Section 1"]))
        self.assertEqual(self.window.init_data()["start"]["views"], self.id("Level 1", "Section 1"))
        model = self.preview("Level 1", "Section 1", scope="selected", sides="1'")
        self.show_instead("Level 1", "East")
        self.assertEqual(self.window.apply(model["revision"])["changed"], [
            {"view": "Level 1", "what": "What you selected no longer shows it."}, {"view": "East", "what": "What you selected shows it now."}])
        self.assertEqual(self.preview("Level 1", "Section 1", scope="selected", sides="1'")["off"], self.id("Level 1"))

    def test_what_a_run_would_do_has_a_number(self):
        """The page sees by it that a run would do something else, also in a view that isn't drawn."""
        def work(**settings):
            self.window.forget()
            return self.preview("Level 1", "Section 1", "Site", **dict({"sides": "1'"}, **settings))["work"]
        first, section = work(), self.views["Section 1"]
        self.assertEqual(work(), first)
        for change in (dict(box=(4, -4, 98, 46)), dict(Scale=24, box=(4, -4, 98, 46)), dict(depth=(-9.0, 0.0)), dict(offsets=(INCH,) * 4, annotates=True)):
            section.__dict__.update(change)
            after = work()
            self.assertGreater(after, first, change)
            self.assertEqual(work(), after)
            first = after
        self.views["Site"].box = (0, 0, 1, 1)
        self.assertEqual(work(), first, "it doesn't change")
        self.assertGreater(work(annotation=True, offsets='1/2"'), first)

    def test_a_view_of_no_interest_may_change(self):
        model = self.preview("Level 1", "Section 1", "Site", left_out=("Section 1",), sides='1/2"')
        self.views["Section 1"].box = (0, 0, 1, 1)
        self.views["Site"].CropBoxActive = True
        self.delete("Section 1")
        self.assertEqual(self.window.apply(model["revision"])["done"]["summary"], "Changed 1 view")

    def test_what_was_read_is_old_after_a_change(self):
        model = self.preview(sides="1'", measured="model")
        self.views["Level 1"].box = (0, 0, 20, 20)
        self.assertEqual(self.preview()["views"][0]["now"], model["views"][0]["now"], "read once")
        self.window.project_changed(None, types.SimpleNamespace(GetDocument=lambda: self.doc))
        self.assertEqual(self.preview()["views"][0]["now"], ["20'-0\"", "20'-0\""])
        self.doc.IsValidObject = False
        self.window.project_changed(None, types.SimpleNamespace(GetDocument=refuse))

    def test_a_project_that_is_away(self):
        model = self.preview(sides="1'")
        for change, back, words in ((dict(IsReadOnly=True), dict(IsReadOnly=False), "busy with this project"), (dict(IsModifiable=True), dict(IsModifiable=False), "busy with this project"),
                                    (dict(IsValidObject=False), dict(IsValidObject=True), "is closed")):
            self.doc.__dict__.update(change)
            for call in (lambda: self.window.apply(model["revision"]), self.preview, self.window.init_data):
                with self.assertRaisesRegex(ValueError, words):
                    call()
            self.doc.__dict__.update(back)
        with mock.patch.object(self.script.revit, "doc", revit.project()), self.assertRaisesRegex(ValueError, "Go back to Harbor Library"):
            self.preview()

    def test_the_last_settings_come_back_but_not_what_breaks_a_scope_box(self):
        self.preview("Level 1", mode="shrink", sides="3'")
        self.assertEqual(self.window.init_data()["settings"]["mode"], "expand", "only a run counts")
        self.apply("Level 2", mode="shrink", measured="model", linked=False, sides={"left": "2'"}, detach=True)
        self.open()
        settings = self.window.init_data()["settings"]
        self.assertEqual((settings["mode"], settings["measured"], settings["linked"], settings["sides"], settings["detach"]),
                         ("shrink", "model", False, {"top": "", "bottom": "", "left": "2'", "right": ""}, False))

    def test_a_file_that_cannot_be_read_or_written_is_no_trouble(self):
        remembered = self.script.remembered
        path = remembered._path("crop-adjust")
        remembered.write("crop-adjust", {"mode": "shrink", "name": u"Möbel"})
        self.assertEqual(remembered.read("crop-adjust"), {"mode": "shrink", "name": u"Möbel"})
        for text in ("", "{", "[]", "{\"version\": 2, \"settings\": {\"mode\": \"shrink\"}}", "{\"version\": 1, \"settings\": 4}", " " * (64 * 1024 + 1)):
            with open(path, "w", encoding="utf-8") as stream:
                stream.write(text)
            self.assertEqual(remembered.read("crop-adjust"), {}, text[:30])
        with mock.patch.object(remembered.io, "open", side_effect=OSError("full")):
            remembered.write("crop-adjust", {})


if __name__ == "__main__":
    unittest.main()
