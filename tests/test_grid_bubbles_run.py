"""Grid Bubbles, end to end on the stand-in Revit: reading views, planning several at once, the window's calls and the run.
What only Revit can answer is in the live list at the end of the tool's guide."""

from __future__ import annotations

import math
import types
import unittest
from unittest import mock

from tests.support import revit_curves, revit_grids as revit
from tests.support.grid_bubbles import loaded, tower
from tests.support.revit_curves import Arc, XYZ
from tests.support.revit_grids import IN_VIEW, MODEL, Grid, View
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")


def refuse(*args):
    raise revit_curves.InvalidOperationException("Not now.")


class ToolCase(unittest.TestCase):
    def setUp(self):
        self.use(revit.project())

    def use(self, doc):
        self.doc, self.alerts = doc, []
        context = loaded(PROFILE, doc, self.alerts)
        self.script = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.window = self.script.GridBubblesWindow(doc)
        self.views = {element.Name: element for element in doc.all() if isinstance(element, View)}
        self.grids = {element.Name: element for element in doc.all() if isinstance(element, Grid)}

    def id(self, *names):
        return [self.views[name].Id.Value for name in names]

    def preview(self, *names, **settings):
        """The model for these views, with the first one drawn."""
        views = self.id(*(names or ("Level 1",)))
        return self.window.preview(views, views[0], settings)

    def apply(self, *names, **settings):
        return self.window.apply(self.preview(*names, **settings)["revision"])

    def drawn(self, model, grid):
        return next(each for each in model["drawing"]["grids"] if each["name"] == grid)

    def look(self, grid, view="Level 1"):
        """How a grid is in a view: (its two ends, 2D or 3D, its bubbles)."""
        grid, view = self.grids[grid], self.views[view]
        state = grid._in(view)
        return grid.drawn(view), state["extents"], state["bubbles"]


class ReadTests(ToolCase):
    def test_a_refusal_is_one_line_and_never_empty(self):
        def fail(words):
            raise revit_curves.ArgumentException(words)
        refused = self.script.reader.refused
        self.assertEqual([refused(lambda: fail(words))[1] for words in ("Too short.\r\n   at Autodesk.Revit.DB", "")], ["Too short.", "ArgumentException"])

    def test_templates_and_sheets_are_no_views_to_pick(self):
        with mock.patch.object(Grid, "CanBeVisibleInView", lambda self, view: True):
            names = [view["name"] for view in self.window.init_data()["views"]]
        self.assertIn("Level 1", names)
        self.assertEqual([view.Name for view in self.doc.all() if isinstance(view, View) and (view.IsTemplate or isinstance(view, revit.ViewSheet)) and view.Name in names], [])

    def test_what_the_window_starts_with(self):
        init = self.window.init_data()
        self.assertEqual([(view["name"], view["kind"]) for view in init["views"]], [
            ("Level 1", "Floor plan"), ("Level 2", "Floor plan"), ("Section 1", "Section"), ("Wing - Enlarged", "Floor plan")])
        self.assertEqual((init["active"], init["sheet"]), (self.id("Level 1")[0], {"name": "A-101 - Floor plans", "views": self.id("Level 1", "Level 2")}))
        self.doc.ActiveView = self.views["Floor plans"]
        self.views["Level 2"].hides_grids = True
        init = self.window.init_data()
        self.assertEqual((init["active"], init["sheet"]["views"]), (None, self.id("Level 1")))
        self.views["Level 1"].AreAnnotationCategoriesHidden = True
        self.assertEqual(self.window.init_data()["sheet"]["views"], [])
        self.doc.ActiveView = self.views["Section 1"]
        self.assertIsNone(self.window.init_data()["sheet"])

    def test_every_end_is_read_where_revit_draws_it(self):
        grid, view = self.grids["2"], self.views["Level 1"]
        grid.set_line(view, 20, -5, 20, 30, extents=(IN_VIEW, MODEL))         # its 3D end has an old 2D place, too
        ends = self.drawn(self.preview(), "2")["ends"]
        self.assertEqual([(end["at"], end["in_2d"], end["band"]) for end in ends], [([20, -5], True, "bottom"), ([20, 48], False, "top")])

    def test_grids_are_in_the_order_people_count_in(self):
        self.assertEqual([grid["name"] for grid in self.preview()["grids"]], ["1", "2", "3", "10", "A", "B", "R", "W1", "W2", "W3", "Ä"])

    def test_a_turned_view_a_section_and_a_round_grid(self):
        turned = self.preview("Wing - Enlarged")
        self.assertEqual([wing["angle"] for wing in turned["wings"]], [60.0, 108.7, 150.0])
        self.assertEqual({end["band"] for name in ("W1", "W2") for end in self.drawn(turned, name)["ends"]}, {"left", "right"})
        section = self.preview("Section 1")
        self.assertEqual([[end["at"] for end in self.drawn(section, "2")["ends"]], [end["band"] for end in self.drawn(section, "2")["ends"]]],
                         [[[20, -4], [20, 40]], ["bottom", "top"]])
        ring = self.drawn(self.preview(), "R")
        self.assertEqual((ring["linear"], len(ring["pieces"][0])), (False, 17))
        self.window.scans = {}
        self.grids["R"].SetDatumExtentType("End1", self.views["Level 1"], IN_VIEW)
        self.assertEqual(len(self.drawn(self.preview(), "R")["pieces"][0]), 17, "with one end in 2D it is still round")

    def test_what_revit_will_not_say(self):
        view = self.views["Level 1"]
        with mock.patch.object(Grid, "GetDatumExtentTypeInView", refuse):
            model = self.preview(align=["top"], bubbles={"top": False}, lines={str(view.Id.Value): {"top": 50}})
        ends = self.drawn(model, "2")["ends"]
        self.assertEqual([(end["at"], end["in_2d"]) for end in ends], [([20, -8], False), ([20, 48], False)])
        self.assertEqual((model["counts"]["alignments"], model["counts"]["bubbles_hidden"], ends[1]["why_not"]), (0, 4, ["it cannot be measured in this view"]),
                         "a head may go to 2D unannounced, so it stays")
        self.window.scans = {}
        with mock.patch.object(Grid, "HasBubbleInView", refuse):
            self.assertEqual({end["has_bubble"] for end in self.drawn(self.preview(), "2")["ends"]}, {False})
        self.window.scans = {}
        self.grids["1"].absent = (view.Id.Value,)
        with mock.patch.object(Grid, "GetCurvesInView", lambda grid, extent, view: refuse() if grid.Name == "2" else [grid.curve]):
            self.assertEqual([grid["name"] for grid in self.preview()["grids"]][:2], ["3", "10"])

    def test_the_crop(self):
        crop = self.preview()["drawing"]["crop"]
        self.assertEqual((crop["loops"], crop["annotation"], crop["split"], crop["note"]), (
            [[[-14, -14], [78, -14], [78, 54], [-14, 54]]], [[-18, -18], [82, -18], [82, 58], [-18, 58]], False, ""))
        self.assertEqual(self.preview("Wing - Enlarged")["drawing"]["crop"]["loops"], [])
        self.views["Level 1"].split = True
        self.views["Level 2"].refuses_crop = True
        self.window.scans = {}
        self.assertRegex(self.preview()["drawing"]["crop"]["note"], "crop is split")
        crop = self.preview("Level 2")["drawing"]["crop"]
        self.assertEqual((crop["loops"], crop["note"]), ([], "Revit did not give this view's crop."))
        view = self.views["Level 1"]
        for annotation, error in (((), None), (None, "The view is not allowed to have an annotation crop.")):
            self.window.scans, view.annotation, view.annotation_error = {}, annotation, error
            crop = self.preview()["drawing"]["crop"]
            self.assertEqual((len(crop["loops"]), crop["annotation"]), (1, None), "the crop is drawn without its annotation crop")
        view.GetCropRegionShapeManager = lambda: revit_curves.plain(Split=False, CanHaveAnnotationCrop=False, GetCropShape=staticmethod(lambda: None))
        self.window.scans = {}
        self.assertEqual(self.preview()["drawing"]["crop"], {"loops": [], "annotation": None, "split": False, "note": ""})
        view.GetCropRegionShapeManager = lambda: None
        self.window.scans = {}
        self.assertEqual(self.preview()["drawing"]["crop"], {"loops": [], "annotation": None, "split": False, "note": ""})


class PlanTests(ToolCase):
    def test_bubbles_by_edge_and_what_a_grid_does_instead(self):
        model = self.preview(bubbles={"top": False, "left": True}, exceptions={str(self.grids["2"].Id.Value): [True, None]})
        self.assertEqual((model["counts"]["bubbles_shown"], model["counts"]["bubbles_hidden"], model["counts"]["alignments"]), (1, 4, 0))
        self.assertEqual([[end["will_have"] for end in self.drawn(model, name)["ends"]] for name in ("1", "2", "A")], [[False, False], [True, False], [True, False]])

    def test_heads_go_where_most_of_them_are(self):
        model = self.preview(align=["top", "left"])
        self.assertEqual([self.drawn(model, name)["ends"][1]["to"] for name in ("1", "3")], [None, [40, 48]])
        self.assertEqual(self.drawn(model, "Ä")["ends"][0]["to"], [-8, 40])
        band = model["drawing"]["bands"]["top"]
        self.assertEqual((band["line"], band["moves"], band["to_2d"], band["by_hand"], band["heads"], band["normal"]), (48, 1, 1, False, 4, [0, 1]))
        self.assertAlmostEqual(band["spread_in"], 2 / 96 * 12)
        self.assertEqual([(snap["what"], snap["at"], snap["name"]) for snap in band["snaps"]], [
            ("crop", 54, ""), ("annotation crop", 58, ""), ("auto", 48, ""), ("head", 46, "3"), ("head", 48, "1 and 2 more")])
        self.assertEqual(model["drawing"]["bands"]["bottom"]["snaps"], [])

    def test_a_line_by_hand_is_for_its_own_view(self):
        view = str(self.id("Level 1")[0])
        model = self.preview("Level 1", "Level 2", align=["top"], lines={view: {"top": 50}, "77": {"top": 1}})
        self.assertEqual([view["bands"]["top"]["line"] for view in model["views"]], [50, 48])
        self.assertEqual([view["bands"]["top"]["by_hand"] for view in model["views"]], [True, False])
        self.assertEqual(model["settings"]["lines"], {view: {"top": 50.0}}, "a view that isn't in scope keeps no line")

    def test_a_head_that_cannot_move_says_why(self):
        view = str(self.id("Level 1")[0])
        model = self.preview(align=["top"], lines={view: {"top": -20}})
        self.assertEqual((model["can_run"], len(model["views"][0]["skipped"])), (False, 4))
        self.assertEqual(self.drawn(model, "1")["ends"][1]["why_not"], ["the line would cross its other head"])
        self.assertEqual(self.drawn(model, "1")["ends"][0]["why_not"], [])

    def test_no_grid_gets_shorter_than_half_an_inch_on_the_sheet(self):
        view = str(self.id("Level 1")[0])               # at 1/8" = 1'-0" that is 4 feet, and these start at -8
        for line, why in ((-4.1, ["the line would leave it shorter than 1/2 in on the sheet"]), (-3.9, [])):
            self.assertEqual(self.drawn(self.preview(align=["top"], lines={view: {"top": line}}), "1")["ends"][1]["why_not"], why)

    def test_a_round_grid_has_no_part_in_a_line(self):
        model = self.preview(align=["top", "bottom", "left", "right"])
        bands = model["drawing"]["bands"]
        self.assertEqual({band: bands[band]["heads"] for band in ("top", "bottom", "left", "right")}, {"top": 4, "bottom": 4, "left": 3, "right": 3})
        self.assertNotIn("R", [snap["name"] for band in bands.values() for snap in band["snaps"]])
        self.assertEqual([bands[band]["heads"] for band in ("wing:138.7:upper", "wing:138.7:lower")], [0, 0], "its own wing")

    def test_wings_of_several_views_are_one(self):
        for name in ("W1", "W2", "W3"):         # in Level 2 the wing is turned by half a degree
            grid, turn = self.grids[name], math.radians(30.5)
            start = grid.curve.start
            grid.set_line(self.views["Level 2"], start.X, start.Y, start.X + 40 * math.cos(turn), start.Y + 40 * math.sin(turn))
        model = self.preview("Level 1", "Level 2", bubbles={"wing:30.0:upper": False}, align=["wing:30.0:lower"])
        self.assertEqual([(wing["angle"], wing["grids"], wing["names"], wing["curved"]) for wing in model["wings"]],
                         [(30.0, 3, ["W1", "W2", "W3"], False), (138.7, 1, ["R"], True)])
        self.assertEqual([view["counts"]["bubbles_hidden"] for view in model["views"]], [3, 3])
        alone = self.preview("Level 2", **model["settings"])
        self.assertEqual(alone["wings"][0]["angle"], 30.5)
        self.assertEqual((alone["settings"]["bubbles"], alone["settings"]["align"]), ({"wing:30.5:upper": False}, ["wing:30.5:lower"]))
        self.assertEqual(alone["counts"]["bubbles_hidden"], 3)
        both = self.preview("Level 2", bubbles={"wing:30.0:upper": True, "wing:30.5:upper": False})
        self.assertEqual(both["settings"]["bubbles"], {"wing:30.5:upper": False}, "the name that is right now counts, not the old one")
        gone = self.preview("Section 1", **alone["settings"])
        self.assertEqual((gone["settings"]["bubbles"], gone["settings"]["align"], gone["wings"]), ({}, [], []))

    def test_a_line_by_hand_stays_in_its_place_when_its_wing_changes_its_name(self):
        """Far from the view's origin, half a degree at the same distance would be many feet away."""
        def wing(degrees, index):
            x, y = 1000 + 6 * index, -10.392 * index
            way = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
            return x, y, x + 40 * way[0], y + 40 * way[1]
        for name in ("W1", "W2", "W3"):
            self.doc.elements.pop(self.grids[name].Id.Value)
        far = [Grid(self.doc, "X{}".format(index), wing(30, index)) for index in range(3)]
        for index, grid in enumerate(far):
            grid.set_line(self.views["Level 2"], *wing(30.5, index))
        both, upper = self.id("Level 1", "Level 2"), "wing:30.0:upper"
        lines = {str(both[1]): {upper: 915}}
        self.window.init_data()

        def heads(model):
            return [self.drawn(model, grid.Name)["ends"][1]["to"] for grid in far]
        first = self.window.preview(both, both[1], {"align": [upper], "lines": lines})
        alone = self.window.preview(both[1:], both[1], first["settings"])
        self.assertEqual((alone["settings"]["align"], list(alone["settings"]["lines"][str(both[1])])), (["wing:30.5:upper"], ["wing:30.5:upper"]))
        for before, after in zip(heads(first), heads(alone)):
            self.assertLess(math.hypot(before[0] - after[0], before[1] - after[1]), 0.2)

    def test_a_grid_that_someone_else_is_editing(self):
        self.doc.IsWorkshared, self.doc.borrowed = True, [self.grids["3"].Id]
        model = self.preview(align=["top"], bubbles={"top": False})
        self.assertEqual((model["counts"]["alignments"], model["counts"]["bubbles_hidden"], model["counts"]["conversions"]), (0, 3, 0))
        self.assertEqual((model["views"][0]["skipped"], model["drawing"]["bands"]["top"]["moves"], model["drawing"]["bands"]["top"]["to_2d"], model["drawing"]["bands"]["top"]["skipped"]),
                         ([{"grid": "3", "reason": "someone else is editing it"}], 0, 0, 1))
        self.assertEqual(self.preview(bubbles={"bottom": True})["views"][0]["skipped"], [{"grid": "3", "reason": "someone else is editing it"}])
        self.assertEqual(self.preview(bubbles={"left": False})["counts"]["skipped"], 0, "it only matters where it would change")

    def test_neighboring_wings_of_one_view_stay_apart(self):
        plans = self.script.plans

        def scan(view, *angles):
            return {"view": view, "wings": [{"angle": angle, "grid_ids": ["{}-{}".format(view, angle)]} for angle in angles]}
        for scans, angles in (((scan(1, 30.0, 31.5), scan(2, 30.8)), [30.0, 31.5]), ((scan(1, 30.0), scan(2, 30.6), scan(3, 31.2)), [30.0]),
                              ((scan(1, 30.0), scan(2, 31.2)), [30.0, 31.2]), ((scan(2, 31.0), scan(1, 30.2)), [31.0]), ((scan(1, 45.0), scan(2, 45.0)), [45.0])):
            wings = plans.join_wings(list(scans))
            self.assertEqual([wing["angle"] for wing in wings], angles, scans)
            for wing in wings:
                self.assertEqual(len(wing["views"]), wing["grids"])

    def test_settings_are_what_they_can_be(self):
        settings = self.script.plans.settings_from
        nothing = {"bubbles": {}, "exceptions": {}, "align": [], "lines": {}}
        for sent in (None, {}, {"bubbles": {"middle": True, "top": None, "left": 1}, "align": ["wing:1", "up"], "lines": {"7": {"top": "3", "left": True, "right": float("nan")}},
                                "exceptions": {"4": [None, None], "5": [True], "6": None}}):
            self.assertEqual(settings(sent), nothing)
        sent = {"bubbles": {"top": True, "wing:30.0:lower": False}, "align": ["top", "top"], "lines": {"7": {"top": -3}}, "exceptions": {"4": [None, False]}}
        self.assertEqual(settings(sent), dict(sent, align=["top"]))

    def test_a_large_project(self):
        self.use(tower())
        names = [name for name in self.views if name.startswith("Level")]
        model = self.preview(*names, bubbles={"top": True, "left": True, "bottom": False}, align=["top", "left", "wing:62.0:upper"])
        self.assertEqual((len(model["views"]), model["counts"]["alignments"], model["counts"]["skipped"]), (30, 30 * (20 + 11 + 7), 0))


class RunTests(ToolCase):
    def test_a_head_that_moves_goes_to_2d_in_that_view_and_nothing_else_does(self):
        done = self.apply("Level 1", "Level 2", align=["top"])["done"]
        self.assertEqual((done["status"], done["summary"]), ("success", "3 heads moved (2 to 2D), in 2 views"))
        self.assertEqual(self.look("3"), ([(40, -8), (40, 48)], (MODEL, IN_VIEW), (False, True)))
        self.assertEqual(self.look("1"), ([(0, -8), (0, 48)], (MODEL, MODEL), (False, True)))
        self.assertEqual(self.look("2", "Level 2"), ([(20, -8), (20, 48)], (IN_VIEW, IN_VIEW), (False, True)))
        self.assertEqual(self.grids["3"].curve.end.Y, 46, "its 3D end stays")
        self.assertEqual(self.look("3", "Wing - Enlarged")[1], (MODEL, MODEL))
        self.assertEqual(self.doc.events, ["start Grid Bubbles", "commit Grid Bubbles"] * 2 + ["one step: Grid Bubbles"])
        self.assertEqual(self.preview("Level 1", "Level 2", align=["top"])["counts"]["changes"], 0)

    def test_an_old_2d_place_of_a_3d_end_does_no_harm(self):
        grid, view = self.grids["3"], self.views["Level 1"]
        grid.set_line(view, 40, 100, 40, 120, extents=(MODEL, MODEL))       # both ends were in 2D here once, far away
        self.assertEqual(self.look("3")[0], [(40, -8), (40, 46)])
        self.apply(align=["top"])
        self.assertEqual(self.look("3")[:2], ([(40, -8), (40, 48)], (MODEL, IN_VIEW)))

    def test_bubbles_change_no_end(self):
        before = self.look("1")
        done = self.apply(bubbles={"top": False, "bottom": True})["done"]
        self.assertEqual(done["summary"], "4 bubbles on, 4 bubbles off, in 1 view")
        self.assertEqual(self.look("1"), (before[0], before[1], (True, False)))

    def test_both_ends_at_once(self):
        view = str(self.id("Level 1")[0])
        self.apply(align=["top", "bottom"], lines={view: {"top": 60, "bottom": -50}})
        self.assertEqual({self.look(name)[0][0][1] for name in ("1", "2", "3", "10")}, {50})
        self.assertEqual({self.look(name)[0][1][1] for name in ("1", "2", "3", "10")}, {60})

    def test_a_grid_that_revit_will_not_move_stays_as_it_was(self):
        self.grids["3"].refuses = tuple(self.id("Level 1"))
        self.grids["1"].refuses_bubbles = tuple(self.id("Level 1"))
        before = self.look("3")
        done = self.apply(align=["top", "left"], bubbles={"top": False})["done"]
        self.assertEqual(self.look("3")[:2], before[:2])
        self.assertEqual((done["status"], done["summary"]), ("partial", "3 bubbles off, 1 head moved (1 to 2D), in 1 view"))
        self.assertEqual(done["views"][0]["problems"], [
            {"grid": "1", "reason": "Revit would not change its bubble (This datum plane doesn't support bubble operations)."},
            {"grid": "3", "reason": "Revit would not move this head."}])
        with mock.patch.object(Grid, "SetCurveInView", refuse):
            done = self.apply(align=["top", "left"])["done"]
        self.assertEqual((done["status"], done["summary"]), ("failed", "Nothing was changed"))

    def test_a_move_that_only_shows_itself_to_be_wrong_in_2d_is_refused(self):
        with mock.patch.object(self.script.writer.rules, "grid_write_plan", return_value={"refused": "the move would turn it around"}):
            done = self.apply(align=["top"])["done"]
        self.assertEqual((done["status"], done["views"][0]["problems"]), ("failed", [{"grid": "3", "reason": "The move would turn it around."}]))
        self.assertEqual(self.look("3")[1], (MODEL, MODEL))

    def test_a_view_that_revit_takes_back_costs_the_others_nothing(self):
        failures = [("Grid Bubbles", ("Error", "Can't keep the change."))]

        def only_the_first(name):
            self.doc.failures = []
        self.doc.failures, self.doc.at_commit = failures, only_the_first
        done = self.apply("Level 1", "Level 2", align=["top"])["done"]
        self.assertEqual((done["status"], done["summary"]), ("partial", "2 heads moved (1 to 2D), in 1 view"))
        self.assertEqual(done["views"][0], {"id": self.id("Level 1")[0], "name": "Level 1", "said": [], "failed": True,
                                            "problems": [{"grid": "", "reason": "Revit took the change back: Can't keep the change."}]})
        self.assertEqual((self.look("3")[1], self.look("3", "Level 2")[1]), ((MODEL, MODEL), (MODEL, IN_VIEW)))

    def test_a_group_that_revit_takes_back_is_no_success(self):
        with mock.patch.object(self.script.writer.DB.TransactionGroup, "Assimilate", return_value="RolledBack"):
            done = self.apply(align=["top"])["done"]
        self.assertEqual((done["status"], done["summary"], done["views"], done["warnings"]), ("failed", "Nothing was changed", [], ["Revit did not finish the change."]))
        self.assertEqual(self.look("3")[1], (MODEL, MODEL))

    def test_a_view_that_kept_nothing_does_not_count(self):
        for name in ("1", "2", "3", "10"):
            self.grids[name].refuses_bubbles = tuple(self.id("Level 1"))
        done = self.apply("Level 1", "Level 2", bubbles={"top": False})["done"]
        self.assertEqual((done["status"], done["summary"]), ("partial", "4 bubbles off, in 1 view"))
        self.assertEqual([len(view["problems"]) for view in done["views"]], [4, 0])

    def test_when_somebody_has_done_all_of_it_nothing_is_written(self):
        model = self.preview(bubbles={"top": False})
        for name in ("1", "2", "3", "10"):
            self.grids[name].HideBubbleInView("End1", self.views["Level 1"])
        done = self.window.apply(model["revision"])["done"]
        self.assertEqual((done["status"], done["summary"], self.doc.events), ("success", "There was nothing left to change", []))

    def test_a_head_that_goes_to_2d_is_read_again_first(self):
        said, switch, regenerate, curves = [], Grid.SetDatumExtentType, self.doc.Regenerate, Grid.GetCurvesInView
        with mock.patch.object(Grid, "SetDatumExtentType", lambda grid, *how: (said.append("switch"), switch(grid, *how))[1]), \
                mock.patch.object(Grid, "GetCurvesInView", lambda grid, *how: (said.append("read"), curves(grid, *how))[1]):
            self.doc.Regenerate = lambda: (said.append("regenerate"), regenerate())[1]
            self.apply(align=["top"])
        at = said.index("switch")
        self.assertEqual(said[at:at + 3], ["switch", "regenerate", "read"])

    def test_a_grid_that_is_not_one_line_in_2d_stays(self):
        two = lambda grid, extent, view: [grid.curve, grid.curve] if extent == IN_VIEW else [grid.curve]
        with mock.patch.object(Grid, "GetCurvesInView", two):
            done = self.apply(align=["top"])["done"]
        self.assertEqual(done["views"][0]["problems"], [{"grid": "3", "reason": "In 2D it isn't one straight line in this view."}])
        self.assertEqual(self.look("3")[1], (MODEL, MODEL))

    def test_a_part_that_revit_does_not_keep(self):
        with mock.patch.object(revit.SubTransaction, "Commit", return_value="RolledBack"):
            done = self.apply(align=["top"])["done"]
        self.assertEqual((done["status"], done["views"][0]["problems"]), ("failed", [{"grid": "3", "reason": "Revit did not keep the change."}]))

    def test_when_every_view_fails_there_is_nothing_to_undo(self):
        self.doc.failures = [("Grid Bubbles", ("Error", "Can't keep the change."))]
        before = dict(self.doc.elements)
        done = self.apply("Level 1", "Level 2", align=["top"])["done"]
        self.assertEqual((done["status"], done["summary"], len(done["views"])), ("failed", "Nothing was changed", 2))
        self.assertEqual((self.doc.events[-1], self.doc.elements), ("taken back: Grid Bubbles", before))

    def test_a_part_that_may_be_left_is_not_called_undone(self):
        self.grids["3"].refuses = tuple(self.id("Level 1"))
        with mock.patch.object(revit.SubTransaction, "RollBack", return_value="Pending"):
            done = self.apply(align=["top"])["done"]
        self.assertEqual((done["status"], done["summary"]), ("failed", "The change may be partly there"))
        self.assertRegex(done["warnings"][0], "did not confirm")

    def test_what_revit_warns_about_and_what_breaks(self):
        self.doc.failures = [("Grid Bubbles", ("Warning", "Grids are close together."))]
        self.assertEqual(self.apply(align=["top"])["done"]["warnings"], ["Revit warns: Grids are close together."])
        self.doc.failures = [("Grid Bubbles", ("Warning", "Grids are close together.")), ("Grid Bubbles", ("Error", "Can't keep the change."))]
        self.assertEqual(self.apply(bubbles={"top": False})["done"]["warnings"], [], "what is taken back needs no warning")
        self.doc.failures = []
        with mock.patch.object(self.script.writer, "ViewRun", side_effect=RuntimeError("broken")):
            done = self.apply(bubbles={"top": False})["done"]
        self.assertEqual((done["status"], done["warnings"]), ("failed", ["Revit stopped the change: broken"]))


class WindowTests(ToolCase):
    def test_only_the_last_preview_can_run_and_only_once(self):
        first = self.preview(bubbles={"top": False})
        last = self.preview(bubbles={"bottom": True})
        for stale in (first["revision"], None):
            with self.assertRaisesRegex(ValueError, "preview has changed"):
                self.window.apply(stale)
        self.assertEqual(self.window.apply(last["revision"])["done"]["status"], "success")
        with self.assertRaisesRegex(ValueError, "preview has changed"):
            self.window.apply(last["revision"])
        with self.assertRaisesRegex(ValueError, "preview has changed"):
            self.window.apply(self.preview()["revision"])

    def test_a_project_that_changed_so_that_something_else_would_happen(self):
        view = self.views["Level 1"]

        def meanwhile(change, **settings):
            model = self.preview("Level 1", "Level 2", **settings)
            change()
            events = list(self.doc.events)
            found = self.window.apply(model["revision"])
            self.assertEqual(self.doc.events, events if "changed" in found else self.doc.events)
            return found.get("changed")
        self.assertEqual(meanwhile(lambda: self.grids["1"].set_line(view, 0, -8, 0, 44), align=["top"]),
                         [{"view": "Level 1", "grid": "1", "what": "its head would now move"}])
        self.assertIsNone(meanwhile(lambda: self.grids["3"].set_line(view, 40, -8, 40, 48), align=["top"]), "somebody else has put it there")
        self.grids["3"].set_line(view, 40, -8, 40, 46)
        self.window.scans = {}
        self.assertEqual(meanwhile(lambda: setattr(self.grids["3"], "absent", self.id("Level 1")), align=["top"]),
                         [{"view": "Level 1", "grid": "3", "what": "its head would no longer move"}])
        self.grids["3"].absent = ()
        self.grids["3"].set_line(view, 40, -8, 40, 46)
        self.window.scans = {}
        self.assertEqual(meanwhile(lambda: self.grids["3"].SetDatumExtentType("End1", view, MODEL), align=["top"]),
                         [{"view": "Level 1", "grid": "3", "what": "its head would now move and go to 2D"}], "said once")
        self.assertIsNone(meanwhile(lambda: self.grids["2"].HideBubbleInView("End1", view), bubbles={"top": False}), "right already is no surprise")
        self.assertEqual(meanwhile(lambda: self.grids["A"].HideBubbleInView("End0", view), bubbles={"left": True, "bottom": True}),
                         [{"view": "Level 1", "grid": "A", "what": "its bubble would now go on"}])
        self.assertEqual(meanwhile(lambda: self.doc.elements.pop(self.id("Level 2")[0]), bubbles={"right": True}),
                         [{"view": "Level 2", "grid": "", "what": "This view is no longer in the project."}])
        self.assertEqual(self.preview("Level 1")["gone"], [])

    def test_a_head_that_would_go_to_another_place(self):
        """The line is where it was, but the head it moves, or the view, is not."""
        view, wing = self.views["Level 1"], ["wing:30.0:upper"]

        def meanwhile(change, **settings):
            model = self.preview(**settings)
            change()
            return self.window.apply(model["revision"]).get("changed")

        def sideways():
            self.grids["3"].curve = revit_curves.Line(XYZ(45, -8), XYZ(45, 46))
        elsewhere = "its head would now go to another place"
        self.assertEqual(meanwhile(sideways, align=["top"]), [{"view": "Level 1", "grid": "3", "what": elsewhere}])
        self.window.forget()
        self.assertEqual({each["what"] for each in meanwhile(lambda: setattr(view, "Origin", XYZ(0, 1, 0)), align=["top"], lines={str(view.Id.Value): {"top": 50}})}, {elsewhere})
        self.window.forget()
        found = meanwhile(lambda: Grid(self.doc, "W4", (120, 0, 120 + 40 * math.cos(math.radians(30.8)), 40 * math.sin(math.radians(30.8)))),
                          align=wing, lines={str(view.Id.Value): {wing[0]: 115}})
        self.assertEqual([(each["grid"], each["what"]) for each in found if each["grid"] == "W1"], [("W1", elsewhere)], "the wing has another angle now")

    def test_a_bubble_that_would_no_longer_change(self):
        view = self.views["Level 1"]
        model = self.preview(bubbles={"top": False})
        self.grids["3"].curve = revit_curves.Line(XYZ(40, 30), XYZ(70, 30))
        self.assertEqual(self.window.apply(model["revision"]), {"changed": [{"view": "Level 1", "grid": "3", "what": "its bubble would no longer change"}]})
        self.assertTrue(self.grids["3"].IsBubbleVisibleInView("End1", view))
        model = self.preview(bubbles={"top": False})
        self.doc.elements.pop(self.grids["2"].Id.Value)
        self.assertEqual(self.window.apply(model["revision"]), {"changed": [{"view": "Level 1", "grid": "2", "what": "its bubble would no longer change"}]})

    def test_a_view_counts_once_however_it_is_sent(self):
        view = self.id("Level 1")[0]
        model = self.window.preview([view, str(view)], str(view), {"align": ["top"]})
        self.assertEqual((len(model["views"]), model["drawing"]["view"]), (1, view))

    def test_views_that_are_gone(self):
        self.assertEqual(self.window.preview([self.id("Level 1")[0], 4711], None, {})["gone"], [4711])

    def test_the_lines_stay_where_the_preview_had_them(self):
        model = self.preview(align=["top"])
        for name in ("1", "2", "10"):           # the heads that the line was found by
            self.doc.elements.pop(self.grids[name].Id.Value)
        self.window.apply(model["revision"])
        self.assertEqual(self.look("3")[0][1], (40, 48))

    def test_what_was_read_is_old_after_a_change(self):
        self.assertEqual(self.drawn(self.preview(), "1")["ends"][1]["at"], [0, 48])
        self.grids["1"].set_line(self.views["Level 1"], 0, -8, 0, 40)
        self.assertEqual(self.drawn(self.preview(), "1")["ends"][1]["at"], [0, 48], "read once")
        args = types.SimpleNamespace(GetDocument=lambda: self.doc)
        self.window.project_changed(None, args)
        self.assertEqual(self.drawn(self.preview(), "1")["ends"][1]["at"], [0, 40])
        Grid(self.doc, "4", (50, -8, 50, 48))
        self.doc.elements.pop(self.grids["2"].Id.Value)
        self.window.project_changed(None, args)
        self.assertEqual([grid["name"] for grid in self.preview()["grids"]][:4], ["1", "3", "4", "10"])
        self.doc.IsValidObject = False
        self.window.project_changed(None, types.SimpleNamespace(GetDocument=refuse))        # another project changed after this one was closed

    def test_what_a_run_would_do_has_a_number(self):
        """The page sees by it that a run would do something else, also in a view that isn't drawn."""
        level, grids = self.views["Level 2"], self.grids

        def look():
            self.window.forget()
            model = self.preview("Level 1", "Level 2", bubbles={"top": False})
            return model["work"], dict(model, work=0, revision=0)
        for grid in ("1", "3"):
            grids[grid]._set(level, bubbles=(False, grid == "3"))
        first, shown = look()
        self.assertEqual(look(), (first, shown))
        for grid in ("1", "3"):
            grids[grid]._set(level, bubbles=(False, grid == "1"))
        after, now = look()
        self.assertEqual(now, shown, "one bubble goes off for the other, which only the number tells")
        self.assertGreater(after, first)

    def test_a_project_that_is_away(self):
        model = self.preview(bubbles={"top": False})
        for change, back, words in ((dict(IsReadOnly=True), dict(IsReadOnly=False), "busy with this project"), (dict(IsModifiable=True), dict(IsModifiable=False), "busy with this project"),
                                    (dict(IsValidObject=False), dict(IsValidObject=True), "is closed")):
            self.doc.__dict__.update(change)
            for call in (lambda: self.window.apply(model["revision"]), self.preview, self.window.init_data):
                with self.assertRaisesRegex(ValueError, words):
                    call()
            self.doc.__dict__.update(back)
        with mock.patch.object(self.script.revit, "doc", revit.project()), self.assertRaisesRegex(ValueError, "Go back to Harbor Library"):
            self.preview()

    def test_the_command(self):
        shown = []
        with mock.patch.object(self.script.GridBubblesWindow, "show", lambda window: shown.append(window), create=True):
            self.script.main()
            self.assertEqual((len(shown), self.alerts, self.doc.Application.DocumentChanged.handlers), (1, [], []))
            for grid in self.grids.values():
                grid.absent = tuple(view.Id.Value for view in self.views.values())
            self.script.main()
            for grid in self.grids.values():
                self.doc.elements.pop(grid.Id.Value)
            self.script.main()
            self.doc.IsFamilyDocument = True
            self.script.main()
        self.assertEqual(self.alerts, ["No view in this project can show its grids.", "This project has no grids of its own.", "Open a project first. A family has no grids."])


if __name__ == "__main__":
    unittest.main()
