"""Auto Tag without its page: what it finds, where its tags go, and what a run leaves in the project. The tool's real Python runs over a stand-in
for Revit, which is no evidence about Revit."""

from __future__ import annotations

import importlib
import json
import sys
import unittest

from formwork_engine.adapters import layout
from tests.support import auto_tag as support
from tests.support import revit_curves
from tests.support import revit_tags as rt
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")
ROOMS, DOORS, FURNITURE, CASEWORK, COLUMNS, LIGHTS, WALLS, AREAS = (
    "OST_Rooms", "OST_Doors", "OST_Furniture", "OST_Casework", "OST_StructuralColumns", "OST_LightingFixtures", "OST_Walls", "OST_Areas")
EIGHTH = 1 / 96
LOOSE = "In this rotated view, some tags of Furniture can be further away than the offset."


class ToolCase(unittest.TestCase):
    def start(self, doc=None, find=True, on=(), **revit):
        """Open the window over a project, and find what is in its active view."""
        self.doc = doc = doc or support.project()
        held = support.loaded(PROFILE, doc, **revit)
        self.script = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)
        self.window = self.script.AutoTagWindow(self.script.uidoc)
        package = layout.web_host_package(PROFILE.config.technical)
        self.bridge = importlib.import_module(package + ".bridge").Bridge(self.window)
        self.state = self.call("init_data")
        if find:
            self.go("find")
        if on:
            self.call("choose", list(on), True)

    def call(self, method, *args, **kwargs):
        """As the page calls it, through the bridge."""
        answer = json.loads(self.bridge.dispatch_json(json.dumps({"id": "1", "method": method, "args": list(args), "kwargs": kwargs})))
        self.assertTrue(answer["ok"], answer.get("error"))
        if isinstance(answer["result"], dict) and "revision" in answer["result"]:
            self.state = answer["result"]
        return answer["result"]

    def refused(self, method, *args, **kwargs):
        answer = json.loads(self.bridge.dispatch_json(json.dumps({"id": "1", "method": method, "args": list(args), "kwargs": kwargs})))
        self.assertFalse(answer["ok"], "it was not refused")
        return answer["error"]

    def go(self, what, between=None):
        """Find or tag, step by step. ``between`` is called with the number of each step before it is done."""
        self.assertEqual(self.call(what), {"started": what})
        self.progress, step = [], 0
        while self.window.queue:
            if between is not None:
                between(step)
            self.window.queue.pop(0)()
            step += 1
        sent, self.window.sent = self.window.sent, []
        self.progress = [each["data"] for each in sent if each["event"] == "tag_progress"]
        self.assertEqual([each["event"] for each in sent][-1], "tag_finished")
        self.state = sent[-1]["data"]
        return self.state["result"]

    def rule(self, host, **changes):
        self.call("set_rule", host, changes)

    def category(self, host):
        return [each for each in self.state["categories"] if each["host"] == host][0]

    def names(self):
        return [each["name"] for each in self.state["found"]["views"]]

    def counts(self, *names):
        return dict([(each["host"], tuple([each[name] for name in names])) for each in self.state["categories"]])

    def tags(self, category=None, by_hand=False):
        """The tags that the tool has made."""
        found = [tag for tag in self.doc.all() if isinstance(tag, rt.Tag) and (category is None or tag.kind.Category.BuiltInCategory == category)]
        return found if by_hand else [tag for tag in found if tag.Id.Value > self.last]

    def tag(self, **more):
        self.last = self.doc.last_id
        return self.go("tag", **more)

    def touch(self, *names, how="TransactionCommitted"):
        """Revit tells about a change. Without the names of its transactions it is somebody's."""
        self.window.project_changed(None, rt.plain(GetDocument=lambda: self.doc, GetTransactionNames=lambda: list(names or ["Move"]), Operation=how))


class FindTests(ToolCase):
    def test_what_is_in_a_view_and_what_has_a_tag(self):
        self.start()
        self.assertEqual(self.counts("to_tag", "tagged"), {ROOMS: (2, 1), DOORS: (3, 0), FURNITURE: (6, 2), CASEWORK: (1, 0), WALLS: (3, 0)},
                         "a multi-category tag counts, too")
        self.assertEqual([each["label"] for each in self.state["categories"]], ["Rooms", "Doors", "Furniture", "Casework", "Walls"])
        self.assertEqual((self.state["found"]["views"], self.state["found"]["others"], self.state["found"]["current"]), ([{"name": "Level 1", "sheet": "A-101"}], [], True))
        self.assertEqual(self.state["primary"], {"label": "Tag elements", "enabled": False, "why": "Check the categories that get tags."})
        self.call("choose", [ROOMS, DOORS, CASEWORK], True)
        self.assertEqual(self.state["primary"], {"label": "Tag 5 elements in 1 view", "enabled": True, "why": ""})
        self.assertFalse(self.category(CASEWORK)["on"], "there is no tag for it")
        self.assertIn("no tag for Casework", self.category(CASEWORK)["why"])
        self.assertIn("no tag for Casework", self.refused("set_rule", CASEWORK, {"on": True}))

    def test_a_dependent_view_shares_its_tags(self):
        doc = support.project()
        self.start(doc, find=False)
        views = [doc.level_1.Id.Value, doc.north.Id.Value]
        self.call("set_scope", "views", views)
        self.go("find")
        self.assertEqual(self.counts("to_tag", "tagged")[FURNITURE], (6, 3), "what both show needs one tag, and the desk has it in both")
        self.call("choose", [ROOMS, DOORS, FURNITURE], True)
        self.assertEqual(self.state["primary"]["label"], "Tag 11 elements in 1 view")
        done = self.tag()
        self.assertEqual(([each["made"] for each in done["views"]], len(self.tags())), ([11], 11), "nothing is left for the other one")
        self.assertTrue(all(tag.OwnerViewId == doc.level_1.Id for tag in self.tags()))
        # And the other way around: made in the dependent view, they are the primary's.
        self.call("take_back")
        self.call("set_scope", "views", views[1:])
        self.go("find")
        self.assertEqual(self.tag()["made"], 6)
        self.call("set_scope", "views", views)
        self.go("find")
        self.assertEqual(self.counts("to_tag")[DOORS], (1,))

    def test_a_crop_leaves_out_what_is_outside(self):
        doc = support.project()
        doc.ActiveView = doc.north
        doc.north.shows = [*doc.offices, *doc.doors, *doc.desks, *doc.chairs]
        self.start(doc)
        self.assertEqual(self.counts("to_tag", "tagged", "outside"), {ROOMS: (1, 1, 0), DOORS: (2, 0, 1), FURNITURE: (3, 1, 4)})

    def test_a_split_crop_and_one_that_is_no_rectangle(self):
        doc = support.project()
        doc.ActiveView = doc.furniture
        doc.furniture.shows = [*doc.desks, *doc.chairs]
        doc.furniture.crop = [[(15, 20), (23, 20), (23, 40), (15, 40)], [(30, 20), (40, 20), (40, 40), (30, 26)]]
        self.start(doc)
        self.assertEqual(self.counts("to_tag", "outside"), {FURNITURE: (4, 4)})
        self.assertEqual(self.counts("to_tag")[FURNITURE], (4,), "the crop of a turned plan is in the model's coordinates")
        doc.furniture.RightDirection, doc.furniture.UpDirection = rt.XYZ(0.6, 0.8), rt.XYZ(-0.8, 0.6)
        self.go("find")
        self.assertEqual(self.counts("to_tag", "outside"), {FURNITURE: (4, 4)})

    def test_tags_that_a_view_does_not_show_are_not_made(self):
        doc = support.project()
        doc.level_1.off.add("OST_DoorTags")
        self.start(doc)
        self.assertEqual(self.counts("to_tag", "hidden", "off")[DOORS], (0, 3, 1))
        doc.level_1.AreAnnotationCategoriesHidden = True
        self.go("find")
        self.assertEqual(self.counts("to_tag", "hidden", "tagged")[FURNITURE], (0, 6, 2))
        self.call("choose", [FURNITURE], True)
        self.assertEqual(self.state["primary"]["enabled"], False)

    def test_linked_models_by_how_the_view_shows_them(self):
        doc = support.project()
        self.start(doc, find=False)
        self.call("set_scope", "on_sheets", linked=True)
        self.go("find")
        self.assertEqual(self.state["found"]["links"], [{"name": "Structure.rvt", "to_tag": 5, "by_view": 1, "unread": 0}], "all in one view, two in the custom one, none by view")
        self.assertEqual(self.counts("to_tag", "tagged", "linked")[COLUMNS], (5, 1, 5), "of those that need one, all are in a link")
        self.assertEqual(self.counts("linked")[FURNITURE], (0,))
        self.assertEqual((len(self.names()), self.state["found"]["others"]), (4, ["Section A"]))
        self.call("set_scope", "on_sheets", linked=False)
        self.assertFalse(self.state["found"]["current"])
        self.assertEqual(self.state["primary"]["why"], "What to look at has changed. Find the elements again.")
        self.assertIn("Find the elements again", self.refused("tag"))
        self.go("find")
        self.assertNotIn(COLUMNS, self.counts())

    def test_more_about_linked_models(self):
        doc = support.project()
        empty = rt.RevitLinkInstance(doc, doc.structure)
        empty.source = None                                     # not loaded
        by_type = rt.RevitLinkInstance(doc, doc.structure)
        by_type.kind.ways["Level 1"] = rt.way("ByLinkView", doc.structure.plan)
        dependent = rt.ViewPlan(doc.structure, "Framing - North", primary=doc.structure.plan)
        doc.link.ways["Level 1"] = rt.way("Custom", dependent)
        rt.Space(doc.structure, "Shaft", [(0, 0), (4, 0), (4, 4), (0, 4)], (2, 2))
        again = rt.RevitLinkInstance(doc, doc.structure)
        again.ways["Level 1"] = rt.way("ByLinkView", doc.structure.plan)
        doc.level_1.shows += [empty, by_type, again]
        self.start(doc, find=False)
        self.call("set_scope", "view", linked=True)
        self.go("find")
        self.assertEqual(self.counts("to_tag", "tagged")[COLUMNS], (2, 1), "the tags of a dependent view are its primary view's")
        self.assertEqual(self.state["found"]["links"], [{"name": "Structure.rvt", "to_tag": 2, "by_view": 1, "unread": 0}])
        self.assertNotIn("OST_MEPSpaces", self.counts(), "Revit can't tag a linked space")

    def test_what_has_no_shape_and_what_only_looks_like_a_tag(self):
        doc = support.project()
        open_room = rt.Room(doc, "Not enclosed", [(50, 0), (51, 0), (51, 1), (50, 1)], (50, 0))
        open_room.Area = 0.0
        doc.level_1.shows += [rt.Thing(doc, "OST_Rooms", "Not placed", None), open_room]
        rt.Thing(doc, "OST_RoomTags", "A symbol in the category of room tags", None).OwnerViewId = doc.level_1.Id
        self.start(doc)
        self.assertEqual((self.counts("to_tag", "tagged")[ROOMS], self.state["found"]["unread"]), ((2, 1), 0))

    def test_an_older_revit(self):
        self.start(links=False, columns=False)
        self.assertIn("Revit 2024 and newer", self.state["links_why"])
        self.call("set_scope", "view", linked=True)
        self.assertFalse(self.state["scope"]["linked"])
        self.go("find")
        self.assertEqual(self.state["found"]["links"], [])
        self.script.remembered.write("auto-tag", {"linked": True})
        self.assertFalse(self.script.AutoTagWindow(self.script.uidoc).init_data()["scope"]["linked"], "that was on another computer's Revit")

    def test_the_scopes(self):
        doc = support.project()
        self.start(doc)
        self.assertEqual((self.state["scope"]["what"], self.state["sheet"]), ("view", None))
        self.call("set_scope", "sheets", [], [doc.sheets[1].Id.Value, doc.sheets[2].Id.Value])
        self.go("find")
        self.assertEqual(self.state["found"]["views"], [{"name": "Level 2", "sheet": "A-102"}, {"name": "Level 1 - Furniture", "sheet": "A-102"}, {"name": "Level 1 - Ceiling", "sheet": "A-201"}])
        self.assertEqual([each["name"] for each in self.progress], ["", "Level 1 - Furniture", "Level 1 - Ceiling"])
        self.call("set_scope", "sheets", [], [doc.sheets[1].Id.Value])
        self.assertFalse(self.state["found"]["current"], "fewer sheets")
        self.assertIn("no such choice", self.refused("set_scope", "everything"))
        self.call("set_scope", "views", [])
        self.assertEqual(self.state["primary"]["why"], "Choose views first.")
        self.assertIn("no views", self.refused("find"))
        self.assertIsNotNone(self.state["found"], "what was found before is still there")
        # Another view is the active one now.
        self.call("set_scope", "view")
        doc.ActiveView = doc.section
        self.call("look_again")
        self.assertIn("Only floor, ceiling and area plans", self.state["active"]["why"])
        self.assertIn("None of these views", self.refused("find"))
        self.assertEqual(self.state["primary"]["why"], "Section A can't be tagged. Open a floor, ceiling or area plan, or choose other views.")
        doc.ActiveView = doc.sheets[0]
        self.call("look_again")
        self.assertEqual(self.state["sheet"]["name"], "A-101 First floor")
        self.call("set_scope", "sheet")
        self.go("find")
        self.assertEqual((self.names(), self.state["found"]["others"], self.state["found"]["current"]), (["Level 1"], ["Section A"], True))
        doc.ActiveView = doc.sheets[1]
        self.call("look_again")
        self.assertFalse(self.state["found"]["current"], "it was another sheet")

    def test_a_window_that_opens_on_a_sheet(self):
        doc = support.project()
        doc.ActiveView = doc.sheets[1]
        self.start(doc)
        self.assertEqual((self.state["scope"]["what"], self.names()), ("sheet", ["Level 2", "Level 1 - Furniture"]))

    def test_the_views_to_pick(self):
        doc = support.project()
        planned = rt.ViewSheet(doc, "A-900", "Planned")
        planned.IsPlaceholder = True
        self.start(doc)
        asked, answer = [], doc.level_1.get_Parameter
        doc.level_1.get_Parameter = lambda which: asked.append(which.Name) or answer(which)
        there = self.call("views_to_pick")
        self.assertEqual(asked, ["Never used", "View category"], "only those of views, because there can be hundreds")
        self.assertEqual(there["by"], ["View type", "View category"], "a parameter of doors is none of a view, and one without a value is no help")
        self.assertEqual([each["name"] for each in there["views"]], ["Gross areas", "Level 1", "Level 1 - Ceiling", "Level 1 - Furniture", "Level 1 - North", "Level 1 - Working", "Level 2"])
        first = there["views"][1]
        self.assertEqual((first["kind"], first["sheet"], first["by"]), ("Floor plan", "A-101", {"View type": "Floor Plan", "View category": "Documentation"}))
        self.assertEqual([(each["number"], each["views"]) for each in there["sheets"]], [("A-101", 1), ("A-102", 2), ("A-201", 1)])

    def test_a_view_that_is_asked_for_twice(self):
        doc = support.project()
        self.start(doc, find=False)
        self.call("set_scope", "views", [doc.level_2.Id.Value] * 2)
        self.go("find")
        self.assertEqual((self.names(), self.state["found"]["current"]), (["Level 2"], True))
        self.call("choose", [FURNITURE], True)
        self.assertEqual((self.tag()["made"], self.state["made"]), (2, 2))

    def test_what_two_views_show_of_a_link_is_counted_once(self):
        doc = support.project()
        doc.link.ways = {"Level 1": rt.way("ByLinkView", doc.structure.plan), "Level 1 - North": rt.way("ByLinkView", doc.structure.plan)}
        self.start(doc, find=False)
        views = [doc.level_1.Id.Value, doc.north.Id.Value]
        self.call("set_scope", "views", views, linked=True)
        self.go("find")
        self.assertEqual(self.state["found"]["links"], [{"name": "Structure.rvt", "to_tag": 0, "by_view": 2, "unread": 0}])
        doc.link.ways, doc.north.crop = {}, None
        self.go("find")
        self.assertEqual((self.state["found"]["links"], self.counts("to_tag")[COLUMNS]), ([{"name": "Structure.rvt", "to_tag": 3, "by_view": 0, "unread": 0}], (3,)))
        self.call("choose", [COLUMNS], True)
        self.tag()
        self.assertEqual(self.state["found"]["links"][0]["to_tag"], 0)

    def test_a_view_or_a_tag_that_cannot_be_read_costs_the_others_nothing(self):
        doc = support.project()
        doc.level_2.breaks = True
        broken = rt.tagged(doc.level_1, doc.doors[0], doc.kinds.door)
        broken.GetTaggedElementIds = lambda: 1 / 0
        self.start(doc, find=False)
        self.call("set_scope", "on_sheets")
        self.go("find")
        self.assertEqual(self.state["found"]["broken"], [{"name": "Level 2", "why": "The view is not valid for element iteration."}])
        self.assertEqual((len(self.names()), self.state["found"]["unread"], self.counts("to_tag")[DOORS]), (3, 1, (3,)))
        # And where it can matter, the report says so.
        self.call("choose", [ROOMS, DOORS], True)
        notes = [each["notes"] for each in self.tag()["views"]]
        self.assertEqual(notes, [["Revit couldn't tell what 1 tag here is on, so an element of Doors can have two now."], []], "one view has none of them")

    def test_a_link_that_cannot_be_read(self):
        doc = support.project()
        nested = rt.RevitLinkInstance(doc, rt.Document("Nested"))
        nested.nested = True
        doc.level_1.shows.append(nested)
        self.start(doc, find=False)
        self.call("set_scope", "view", linked=True)
        self.go("find")
        self.assertEqual(self.state["found"]["links"], [{"name": "Nested.rvt", "to_tag": 0, "by_view": 0, "unread": 1}, {"name": "Structure.rvt", "to_tag": 3, "by_view": 0, "unread": 0}])
        self.assertEqual(self.state["found"]["broken"], [])

    def test_a_tag_in_a_linked_model_that_cannot_be_read(self):
        doc = support.project()
        [tag] = [each for each in doc.structure.all() if isinstance(each, rt.Tag)]
        tag.GetTaggedElementIds = lambda: 1 / 0
        doc.link.ways = {"Level 1": rt.way("Custom", doc.structure.plan)}
        self.start(doc, find=False)
        self.call("set_scope", "view", linked=True)
        self.go("find")
        self.assertEqual((self.state["found"]["unread"], self.counts("to_tag")[COLUMNS]), (1, (3,)))
        self.call("choose", [COLUMNS], True)
        self.assertIn("an element of Structural Columns can have two", self.tag()["views"][0]["notes"][0])
        self.call("take_back")
        self.assertEqual(self.state["found"]["unread"], 1, "that didn't change")
        self.go("find")
        self.assertEqual(self.state["found"]["unread"], 1)

    def test_finding_is_stopped(self):
        doc = support.project()
        self.start(doc, find=False)
        self.call("set_scope", "on_sheets")
        self.go("find", between=lambda step: self.call("stop") if step == 2 else None)
        self.assertEqual((self.state["found"], self.state["busy"], self.state["categories"]), (None, "", []))
        self.go("find")
        self.assertNotEqual(self.state["categories"], [])
        types = self.window.outside.types
        self.window.outside.types = lambda: 1 / 0
        self.go("find", between=lambda step: self.call("stop") if step == 0 else None)
        self.assertEqual((self.state["found"], self.state["error"], self.state["categories"]), (None, "", []), "nothing is read anymore, and what was found before is gone")
        self.window.outside.types = types

    def test_what_only_shows_as_an_underlay(self):
        doc = support.project()
        lower, upper, roof = [revit_curves.Level(doc, name, height) for name, height in (("Level 1", 0.0), ("Level 2", 12.0), ("Roof", 24.0))]
        own = [rt.Thing(doc, "OST_Furniture", "Table", (0, 0, 4, 4)), rt.Thing(doc, "OST_Floors", "Slab", (0, 0, 40, 40), 1.0), rt.Thing(doc, "OST_Walls", "Tall wall", (0, 0, 40, 1), 20.0)]
        for each, base in zip(own, (12.0, 11.0, 0.0)):
            each.base = base
        gray = [rt.Thing(doc, "OST_Walls", "Wall below", (0, 5, 40, 6), 12.0), rt.Thing(doc, "OST_Floors", "Slab below", (0, 0, 40, 40), 0.5), rt.Thing(doc, "OST_Furniture", "Chair above", (9, 9, 11, 11))]
        gray[2].base = 24.0
        plan = doc.ActiveView = rt.ViewPlan(doc, "Second floor", shows=own + gray)
        db = None

        def found():
            self.go("find")
            return dict([(host, numbers) for host, numbers in self.counts("to_tag", "under").items()])
        self.start(doc, find=False)
        db = sys.modules["pyrevit"].DB
        plan.GenLevel = upper
        plan.planes = {"ViewDepthPlane": (db.PlanViewRange.Current, 0.0), "TopClipPlane": (db.PlanViewRange.LevelAbove, 0.0), "CutPlane": (upper.Id, 4.0)}
        everything = {FURNITURE: (2, 0), "OST_Floors": (2, 0), WALLS: (2, 0)}
        self.assertEqual(found(), everything, "without an underlay Revit lists nothing else")
        plan.underlay = lower
        self.assertEqual(found(), {FURNITURE: (1, 1), "OST_Floors": (1, 1), WALLS: (1, 1)})
        plan.planes["ViewDepthPlane"], plan.planes["TopClipPlane"] = (db.PlanViewRange.LevelBelow, 0.0), (db.PlanViewRange.Unlimited, 0.0)
        self.assertEqual(found(), everything, "it shows all of that itself")
        plan.GenLevel, plan.planes["ViewDepthPlane"] = lower, (db.PlanViewRange.LevelBelow, 0.0)
        self.assertEqual(found(), everything, "there is no level below")
        # A ceiling plan looks up from where it cuts.
        plan.ViewType, plan.GenLevel, plan.planes = "CeilingPlan", upper, {"CutPlane": (db.PlanViewRange.Current, 7.0), "ViewDepthPlane": (roof.Id, 0.0), "TopClipPlane": (roof.Id, 0.0)}
        self.assertEqual(found(), {FURNITURE: (0, 2), "OST_Floors": (0, 2), WALLS: (1, 1)})
        plan.planes["CutPlane"] = (db.PlanViewRange.Current, 3.0)
        self.assertEqual(found()["OST_Floors"], (0, 2), "it doesn't look down, so a slab 3 feet below isn't seen")
        plan.GenLevel = None
        self.assertEqual(found(), everything, "nobody can tell")

    def test_an_underlay_and_what_is_higher_in_a_link(self):
        doc = support.project()
        ground, upper = revit_curves.Level(doc, "Ground", 0.0), revit_curves.Level(doc, "Upper", 20.0)
        plan = doc.ActiveView = rt.ViewPlan(doc, "Upper", shows=[doc.link])
        plan.GenLevel, plan.underlay = upper, ground
        self.start(doc, find=False)
        db = sys.modules["pyrevit"].DB
        plan.planes = {"ViewDepthPlane": (db.PlanViewRange.Current, 0.0), "TopClipPlane": (db.PlanViewRange.Unlimited, 0.0)}
        self.call("set_scope", "view", linked=True)
        self.go("find")
        self.assertEqual(self.counts("to_tag", "under")[COLUMNS], (0, 3))
        doc.link.place = rt.Transform(rt.XYZ(0, 0, 20))
        self.go("find")
        self.assertEqual(self.counts("to_tag", "under")[COLUMNS], (3, 0))

    def test_areas_are_flat(self):
        doc = support.project()
        level = revit_curves.Level(doc, "Level 1", 5.0)
        doc.gross.GenLevel, doc.gross.underlay = level, level
        doc.ActiveView = doc.gross
        self.start(doc, find=False)
        doc.gross.planes = {"ViewDepthPlane": (level.Id, 9.0), "TopClipPlane": (level.Id, 9.5)}
        self.go("find")
        self.assertEqual(self.counts("to_tag", "under")[AREAS], (1, 0))

    def test_the_project_is_left_while_it_is_looked_through(self):
        doc = support.project()
        self.start(doc)
        self.call("set_scope", "on_sheets")
        revit = sys.modules["pyrevit"].revit

        def leave(step):
            if step == 1:
                self.assertIsNone(self.call("look_again")["found"], "what was found before is of other views")
            if step == 2:
                revit.doc = None
        self.go("find", between=leave)
        self.assertEqual((self.state["found"], "Another project is active" in self.state["error"]), (None, True))
        revit.doc = doc

        def close(step):
            if step == 1:
                doc.IsValidObject, doc.GetDefaultFamilyTypeId = False, lambda category: 1 / 0
        self.go("find", between=close)
        self.assertIn("The project this window was opened from is closed.", self.state["error"], "and not what Revit says of an object that is gone")

    def test_only_stop_gets_through_meanwhile(self):
        self.start(on=[ROOMS])

        def look(step):
            if step == 0:
                for method, args in (("find", ()), ("tag", ()), ("set_scope", ("view",)), ("set_rule", (ROOMS, {"on": False})), ("choose", ([ROOMS], False)), ("take_back", ()),
                                     ("save_preset", ("A",)), ("show_view", (1,))):
                    self.assertIn("Wait until this is done", self.refused(method, *args))
                self.assertEqual(self.call("look_again")["busy"], "find")
                self.assertEqual(self.call("preview", ROOMS)["state"], "reading")
                self.assertIn("Wait until this is done", self.refused("preview", ROOMS, read=True))
        self.go("find", between=look)
        self.assertEqual(self.state["busy"], "")


class PlacementTests(ToolCase):
    """Where the tags really are, measured on the stand-in, whose tags start somewhere else when they get a leader."""

    def gaps(self, tag, element, link=None):
        """How far the tag is from the box around its element to the (left, below, right, above), in the plane of the view and in feet."""
        frame = tag.view.Origin, tag.view.RightDirection, tag.view.UpDirection
        corners = [link.place.OfPoint(corner) if link is not None else corner for corner in element.corners()]
        us, vs = [(corner - frame[0]).DotProduct(frame[1]) for corner in corners], [(corner - frame[0]).DotProduct(frame[2]) for corner in corners]
        ink = tag.ink()
        return min(us) - ink[2], min(vs) - ink[3], ink[0] - max(us), ink[1] - max(vs)

    def head(self, tag):
        way = tag.head - tag.view.Origin
        return way.DotProduct(tag.view.RightDirection), way.DotProduct(tag.view.UpDirection)

    def test_every_position_with_and_without_a_leader_in_a_turned_view(self):
        sides = {"W": 0, "S": 1, "E": 2, "N": 3}
        for turned in (0, 30):
            for leader in (False, True):
                for position in ("NW", "N", "NE", "W", "E", "SW", "S", "SE"):
                    with self.subTest(turned=turned, leader=leader, position=position):
                        doc = support.project()
                        plan = rt.ViewPlan(doc, "Turned", scale=48, turned=turned, shows=[doc.desks[1]])
                        doc.ActiveView = plan
                        self.start(doc, on=[FURNITURE])
                        self.rule(FURNITURE, type=["Furniture Tag", "Mark and description"], position=position, offset="1/4", leader=leader)
                        self.assertEqual(self.tag()["made"], 1)
                        [tag] = self.tags()
                        self.assertEqual((tag.leader, tag.kind._name), (leader, "Mark and description"))
                        gaps, most = self.gaps(tag, doc.desks[1]), 0
                        for letter in position:         # the text of this one is longer than the sample of the family
                            over = gaps[sides[letter]] - 0.25 / 12 * 48
                            self.assertTrue(-1e-9 < over < (0.5 if turned else 1e-9), ("a quarter of an inch on paper", over))
                            most = max(most, over)
                        # In the turned view its description can have two lines, by the size of the tag's box. That matters above and below.
                        self.assertEqual(self.state["result"]["views"][0]["notes"], [LOOSE] if most > 0.05 / 12 * 48 + 1e-6 else [])
                        if len(position) == 1:          # and level with the middle of the element
                            left, bottom, right, top = doc.desks[1].box
                            middle = rt.XYZ((left + right) / 2, (bottom + top) / 2) - plan.Origin
                            axis = 1 if position in "EW" else 0
                            self.assertAlmostEqual(self.head(tag)[axis], middle.DotProduct([plan.RightDirection, plan.UpDirection][axis]), 9)

    def turned(self, doc, *shows, degrees=30, **rule):
        """Tag this furniture beside its right side in a plan that is turned. Returns ([how far each tag is from its element], the notes)."""
        doc.ActiveView = rt.ViewPlan(doc, "Turned", shows=list(shows), turned=degrees)
        self.start(doc)
        for each in self.state["categories"]:
            self.rule(each["host"], on=True, position="E", **rule)
        self.assertEqual(self.tag()["made"], len(shows))
        return [round(self.gaps(tag, tag.element)[2], 3) for tag in self.tags()], self.state["result"]["views"][0]["notes"]

    def test_elements_that_run_along_a_turned_view(self):
        doc = support.project()
        desk = rt.Thing(doc, "OST_Furniture", "Turned desk", (-10, -1, 10, 1), way=rt.turn(30, 60, 0))
        wall = rt.Thing(doc, "OST_Walls", "Turned wall", (-20, -0.25, 20, 0.25), way=rt.turn(120, 90, 40))
        (one, other), notes = self.turned(doc, desk, wall)
        self.assertEqual((one, 0.5 <= other < 0.65, notes), (0.5, True, []), "and not as far as the corner of a box along the axes of the model")
        # One whose geometry doesn't go around all of it: too far is better than on it.
        wall.extra = rt.XYZ(90, 65)
        (near, far), notes = self.turned(doc, desk, wall)
        self.assertEqual((near, far > 5), (0.5, True))
        self.assertEqual(notes, ["In this rotated view, some tags of Walls can be further away than the offset."])
        # A piece that sticks out within the box along the axes of the model: as a mesh it can be told, and as something else it can't.
        for piece, exact in ((rt.Mesh([rt.XYZ(60, 0), rt.XYZ(62, -4)]), True), (object(), False)):
            odd = rt.Thing(doc, "OST_Furniture", "Odd desk", (-10, -1, 10, 1), way=rt.turn(30, 60, 0))
            odd.more = [piece]
            [gap], notes = self.turned(doc, odd)
            self.assertEqual((len(notes), gap > 1), (0 if exact else 1, not exact), notes)
        # A family with something in it that has no box can stick out, and an empty one can't.
        for inside, exact in ((("a line",), False), ((), True)):
            odd = rt.Thing(doc, "OST_Furniture", "Odd desk", (-10, -1, 10, 1), way=rt.turn(30, 60, 0))
            odd.more = [rt.GeometryInstance(odd.box, 0, odd.way)]
            odd.more[0].inside = rt.SymbolGeometry(None, inside=inside)
            self.assertEqual(len(self.turned(doc, odd)[1]), 0 if exact else 1, inside)
        nothing = rt.Thing(doc, "OST_Furniture", "No geometry", (-10, -1, 10, 1), way=rt.turn(30, 60, 30))
        nothing.get_Geometry = lambda options: None
        self.assertEqual(self.turned(doc, desk, nothing)[1], [LOOSE])

    def test_rooms_in_a_turned_plan(self):
        doc = support.project()
        room = rt.Room(doc, "Turned", [(0, 0), (13.856, 8), (9.856, 14.928), (-4, 6.928)], (4, 6))
        self.assertEqual(self.turned(doc, room, doc.offices[0], type=["Room Tag", "Name only"])[1], [])
        self.assertAlmostEqual([self.gaps(tag, rt.plain(corners=lambda: [rt.XYZ(x, y) for x, y in room.outline]))[2] for tag in self.tags() if tag.element is room][0], 0)

    def test_stop_before_the_first_view(self):
        doc = support.project()
        doc.ActiveView = rt.ViewPlan(doc, "Turned", shows=[doc.desks[1]], turned=30)
        self.start(doc, on=[FURNITURE])
        done = self.tag(between=lambda step: self.call("stop") if step == 1 else None)
        self.assertEqual((done["status"], done["views"], doc.copies), ("stopped", [], []), "no family is opened anymore")

    def test_a_plan_that_is_turned_by_a_quarter(self):
        doc = support.project()
        self.assertEqual(self.turned(doc, doc.desks[1], degrees=90), ([0.5], []), "Revit's own box is right there")
        self.assertEqual(doc.copies, [], "and no family has to be opened")

    def test_a_tag_that_cannot_be_drawn_in_a_turned_view(self):
        doc = support.project()
        doc.open_family = "Furniture Tag"
        [gap], notes = self.turned(doc, doc.desks[1])
        self.assertGreater(gap, 0.5)
        self.assertEqual(notes, [LOOSE])
        doc.open_family = None
        self.assertEqual(self.turned(doc, doc.desks[1])[1], [])
        [family] = [each for each in doc.all() if isinstance(each, rt.TagFamily) and each._name == "Pill"]
        family.draw = lambda copy: 1 / 0
        self.assertEqual(self.turned(doc, doc.desks[1])[1], notes, "a part of it can't be drawn, so nobody knows how large it is")
        # In the middle it makes no difference.
        self.call("take_back")
        self.start(doc, on=[FURNITURE])
        self.rule(FURNITURE, position="C")
        self.assertEqual(self.tag()["views"][0]["notes"], [])

    def test_a_tag_that_reads_up_in_a_turned_view(self):
        doc = support.project()
        [gap], notes = self.turned(doc, doc.desks[1], degrees=40, turned=True, type=["Furniture Tag", "Mark and description"])
        self.assertEqual(notes, [LOOSE], "its text can have more lines there")
        self.assertTrue(0.5 <= gap < 1.6, gap)

    def test_something_in_a_turned_link(self):
        """The view is straight and the link isn't, so its walls are turned in the view, and its box isn't theirs."""
        doc = support.project()
        doc.link.place = rt.turn(30, 100, 50)
        bench = rt.Thing(doc.structure, "OST_Furniture", "Bench", (-10, -1, 10, 1), way=rt.turn(-30, 5, 5))
        self.start(doc, find=False)
        self.call("set_scope", "view", linked=True)
        self.go("find")
        self.rule(FURNITURE, on=True, position="N")
        self.tag()
        [tag] = [each for each in self.tags() if each.element is bench]
        self.assertAlmostEqual(self.gaps(tag, bench, doc.link)[3], EIGHTH * 48)

    def test_what_the_crop_cuts_off_does_not_count(self):
        doc = support.project()
        wall = rt.Thing(doc, "OST_Walls", "Long wall", (0, 10, 400, 10.5))
        room = rt.Room(doc, "Hall", [(0, 0), (100, 0), (100, 9), (0, 9)], (50, 4))
        doc.ActiveView = rt.ViewPlan(doc, "Part", shows=[wall, room], crop=[[(0, 0), (20, 0), (20, 30), (0, 30)], [(60, 0), (90, 0), (90, 30), (60, 30)], [(0, 50), (900, 50), (900, 60)]])
        self.start(doc, on=[WALLS, ROOMS])
        self.rule(WALLS, position="N")
        self.assertEqual(self.tag()["made"], 2)
        at = dict([(tag.element._name, round(tag.head.X, 6)) for tag in self.tags()])
        self.assertEqual(at, {"Long wall": 75, "Hall": 75}, "in the middle of the larger part that shows, and not of all 400 feet")

    def test_a_room_that_the_crop_cuts_off(self):
        doc = support.project()
        doc.ActiveView = rt.ViewPlan(doc, "Part", shows=[doc.lobby], crop=[[(15, -5), (41, -5), (41, 35), (15, 35)]])
        self.start(doc, on=[ROOMS])
        self.tag()
        [tag] = self.tags()
        self.assertTrue(tag.head.X > 16 and doc.lobby.has(rt.XYZ(tag.head.X, tag.head.Y, 1)), "in the room, and where it is seen: its own point is at 6")
        doc.ActiveView = rt.ViewPlan(doc, "Its own point", shows=[doc.lobby], crop=[[(-1, 5), (41, 5), (41, 35), (-1, 35)]])
        self.go("find")
        self.tag()
        self.assertEqual((self.tags()[0].head.X, self.tags()[0].head.Y), (6, 8), "which is as good as before when it is seen")
        # A square one whose middle is seen, but only through a crop that is a frame.
        square = rt.Room(doc, "Square", [(0, 0), (20, 0), (20, 20), (0, 20)], (10, 10))
        doc.ActiveView = rt.ViewPlan(doc, "U", shows=[square], crop=[[(0, 0), (30, 0), (30, 20), (14, 20), (14, 4), (6, 4), (6, 20), (0, 20)]])
        self.go("find")
        self.tag()
        self.assertTrue(self.tags()[0].head.X < 6 or self.tags()[0].head.X > 14 or self.tags()[0].head.Y < 4, "not in the notch")
        self.assertAlmostEqual(self.tags()[0].head.Z, 0)
        doc.ActiveView = rt.ViewPlan(doc, "Next to nothing", shows=[doc.lobby], crop=[[(11.9, 11.5), (41, 11.5), (41, 35), (11.9, 35)]])
        self.go("find")
        self.tag()
        [tag] = self.tags()
        self.assertTrue(11.9 < tag.head.X < 40 and 11.5 < tag.head.Y < 12, "where the little that is seen of it is")
        doc.ActiveView = rt.ViewPlan(doc, "The office beside it", shows=[doc.lobby], crop=[[(14, 14), (41, 14), (41, 35), (14, 35)]])
        self.go("find")
        self.assertEqual(self.counts("to_tag", "outside")[ROOMS], (0, 1), "some of the box around the L is seen, and nothing of the L")

    def test_the_middle_of_a_room_that_a_crop_hides(self):
        doc = support.project()
        room = rt.Room(doc, "Hall", [(0, 0), (20, 0), (20, 20), (0, 20)], (10, 10))
        doc.ActiveView = rt.ViewPlan(doc, "C", shows=[room], crop=[[(-5, -5), (30, -5), (30, 4), (-2, 4), (-2, 14), (30, 14), (30, 30), (-5, 30)]])
        self.start(doc, on=[ROOMS])
        self.tag()
        self.assertEqual((self.tags()[0].head.X, self.tags()[0].head.Y), (10, 17), "in the larger of the two parts that show")

    def test_a_room_without_a_point_of_its_own(self):
        doc = support.project()
        doc.lobby.Location = rt.plain()
        doc.ActiveView = rt.ViewPlan(doc, "L", shows=[doc.lobby])
        self.start(doc, on=[ROOMS])
        self.tag()
        [tag] = self.tags()
        self.assertTrue(doc.lobby.has(rt.XYZ(tag.head.X, tag.head.Y, 1)), "and not in the office next door")

    def test_a_text_with_a_line_break_in_a_turned_plan(self):
        """Its lines are short, and nothing in Revit's box says so. The tag is never on its element, and the report says that it can be too far."""
        doc = support.project()
        half, high = 0.12, 0.1          # two short lines above the pill
        pill = [point for point in doc.kinds.described.outline if point[1] < 0.149]
        doc.kinds.described.outline = pill + [(-half, 0.2 - high), (half, 0.2 - high), (half, 0.2 + high), (-half, 0.2 + high)]
        plan = doc.ActiveView = rt.ViewPlan(doc, "Turned", shows=[doc.desks[1]], turned=40)
        self.start(doc, on=[FURNITURE])
        self.rule(FURNITURE, type=["Furniture Tag", "Mark and description"], position="S")
        notes = self.tag()["views"][0]["notes"]
        [tag] = self.tags()
        self.assertGreaterEqual(self.gaps(tag, doc.desks[1])[1], EIGHTH * plan.Scale - 1e-9)
        self.assertEqual(notes, [LOOSE])

    def test_a_tag_keeps_its_height(self):
        doc = support.project()
        doc.level_1.Origin = rt.XYZ(3, 5, 12)
        self.start(doc, on=[ROOMS])
        self.rule(ROOMS, position="E")
        self.tag()
        self.assertEqual(set([tag.head.Z for tag in self.tags()]), {0.0})

    def test_the_scale_of_the_view_counts(self):
        doc = support.project()
        self.start(doc, find=False)
        self.call("set_scope", "views", [doc.furniture.Id.Value])
        self.go("find")
        self.call("choose", [FURNITURE], True)
        self.tag()
        chair = [tag for tag in self.tags() if tag.element is doc.chairs[0]][0]
        self.assertAlmostEqual(self.gaps(chair, doc.chairs[0])[2], EIGHTH * 96)

    def test_a_tag_that_reads_from_the_bottom_up(self):
        doc = support.project()
        doc.ActiveView = rt.ViewPlan(doc, "One", shows=[doc.desks[1]])
        self.start(doc, on=[FURNITURE])
        self.rule(FURNITURE, turned=True)
        self.tag()
        [tag] = self.tags()
        left, bottom, right, top = tag.ink()
        self.assertGreater(top - bottom, right - left)
        self.assertAlmostEqual(self.gaps(tag, doc.desks[1])[2], EIGHTH * 48)

    def test_rooms(self):
        doc = support.project()
        self.start(doc, on=[ROOMS])
        self.tag()
        at = dict([(tag.element._name, tag.head) for tag in self.tags()])
        self.assertEqual((round(at["Office 102"].X, 6), round(at["Office 102"].Y, 6)), (33.5, 23.5), "in the middle")
        self.assertEqual((at["Lobby"].X, at["Lobby"].Y), (6, 8), "the middle of an L is in another room, so it goes to the room's own point")
        self.assertFalse(any(tag.leader for tag in self.tags()))
        self.call("take_back")
        # Outside its room a tag has a leader, whether it was asked for or not.
        self.rule(ROOMS, position="E", offset="1/8", turned=True)
        self.assertEqual((self.category(ROOMS)["leader"], "Revit warns" in self.category(ROOMS)["leader_why"]), (True, True))
        self.assertEqual(self.tag()["made"], 2)
        for tag in self.tags():
            self.assertTrue(tag.leader and tag.turned)
            self.assertAlmostEqual(self.gaps(tag, tag.element)[2], EIGHTH * 48)

    def test_an_area_and_a_space(self):
        doc = support.project()
        space = rt.Space(doc, "Plant room", [(0, 0), (10, 0), (10, 4), (4, 4), (4, 10), (0, 10)], (2, 2))
        doc.usual["OST_MEPSpaceTags"] = rt.TagType(doc, "OST_MEPSpaceTags", rt.TagFamily(doc, "Space Tag"), "Space", usual=True)
        doc.level_2.shows.append(space)
        court = rt.Area(doc, "Around the court", [(0, 0), (30, 0), (30, 30), (0, 30)], (3, 3))
        solid = court.GetBoundarySegments
        hole = rt.Area(doc, "Court", [(10, 10), (20, 10), (20, 20), (10, 20)], (15, 15))
        court.GetBoundarySegments = lambda options: solid(options) + hole.GetBoundarySegments(options)
        doc.gross.shows.append(court)
        self.start(doc, find=False)
        self.call("set_scope", "views", [doc.level_2.Id.Value, doc.gross.Id.Value])
        self.go("find")
        self.call("choose", ["OST_MEPSpaces", AREAS], True)
        self.assertEqual(self.tag()["made"], 3)
        at = dict([(tag.element._name, (round(tag.head.X, 6), round(tag.head.Y, 6))) for tag in self.tags()])
        self.assertEqual(at, {"Plant room": (2, 2), "Gross area": (20, 17), "Around the court": (3, 3)}, "the middle of the last one is in the court")

    def test_a_rooms_tag_starts_in_the_room(self):
        doc = support.project()
        doc.warns = ["Auto Tag: Level 1"]
        self.start(doc, on=[ROOMS])
        self.rule(ROOMS, position="E", offset="2")
        self.assertEqual(self.tag()["views"][0]["warnings"], [], "or Revit would warn about it")

    def test_rooms_that_know_less(self):
        doc = support.project()
        doc.lobby.Location = rt.plain()                         # no point of its own
        near = rt.Room(doc.structure, "Linked room", [(0, 0), (10, 0), (10, 6), (0, 6)], (1, 1))
        doc.link.place = rt.Transform(rt.XYZ(100, 50), rt.XYZ(0, 1), rt.XYZ(-1, 0))
        self.start(doc, find=False)
        self.call("set_scope", "view", linked=True)
        self.go("find")
        self.call("choose", [ROOMS], True)
        self.assertEqual((self.tag()["made"], self.state["result"]["views"][0]["refused"]), (3, []))
        [tag] = [tag for tag in self.tags() if tag.element is near]
        self.assertEqual((round(tag.head.X, 6), round(tag.head.Y, 6)), (97, 55), "the middle, which is in the room where the link has it")

    def test_another_type_of_a_room_tag(self):
        doc = support.project()
        self.start(doc, on=[ROOMS])
        self.rule(ROOMS, type=["Room Tag", "Name only"])
        self.tag()
        self.assertEqual(set([tag.kind._name for tag in self.tags()]), {"Name only"})
        self.assertTrue(doc.kinds.room_name.Id == self.tags()[0].GetTypeId())

    def test_something_in_a_link_that_is_moved_and_turned(self):
        doc = support.project()
        doc.link.place = rt.Transform(rt.XYZ(100, 50), rt.XYZ(0, 1), rt.XYZ(-1, 0))
        far = rt.Room(doc.structure, "Linked room", [(0, 0), (20, 0), (20, 4), (4, 4), (4, 20), (0, 20)], (2, 3))
        self.start(doc, find=False)
        self.call("set_scope", "view", linked=True)
        self.go("find")
        self.assertEqual(self.counts("to_tag", "linked")[COLUMNS], (3, 3))
        self.call("choose", [COLUMNS, ROOMS], True)
        self.rule(COLUMNS, position="N", leader=True)
        self.assertEqual(self.tag()["made"], 6)
        for tag in self.tags("OST_StructuralColumnTags"):
            self.assertIs(tag.link, doc.link)
            self.assertAlmostEqual(self.gaps(tag, tag.element, doc.link)[3], EIGHTH * 48)
        [room] = [tag for tag in self.tags("OST_RoomTags") if tag.element is far]
        self.assertEqual((round(room.head.X, 6), round(room.head.Y, 6)), (97, 52), "its own point, where the link has it")
        self.assertEqual(self.counts("to_tag")[COLUMNS], (0,), "they have theirs now")

    def test_a_tag_that_shows_nothing_goes_there_all_the_same(self):
        doc = support.project()
        doc.kinds.furniture.ink = None
        doc.ActiveView = rt.ViewPlan(doc, "One", shows=[doc.desks[1]])
        self.start(doc, on=[FURNITURE])
        done = self.tag()
        self.assertEqual((done["made"], done["views"][0]["notes"]), (1, ["1 tag shows nothing in this view: the text is empty, or a filter hides it."]))
        self.assertAlmostEqual(self.head(self.tags()[0])[0], 33 + 2.5 + EIGHTH * 48 - 3)
        self.call("take_back")
        self.rule(FURNITURE, leader=True)
        self.tag()
        self.assertAlmostEqual(self.head(self.tags()[0])[0], 33 + 2.5 + EIGHTH * 48 - 3)


class RunTests(ToolCase):
    def test_a_run_and_what_it_says(self):
        self.start(on=[ROOMS, DOORS, FURNITURE])
        done = self.tag(between=lambda step: self.touch("Auto Tag: Level 1"))
        self.assertEqual(sorted(self.script.remembered.read("auto-tag")["last"]), [DOORS, FURNITURE, ROOMS], "kept before anything can go wrong")
        self.assertEqual((done["status"], done["summary"], self.state["made"], self.state["error"]), ("success", "11 tags in 1 view.", 11, ""))
        self.assertEqual(self.counts("to_tag", "tagged"), {ROOMS: (0, 3), DOORS: (0, 3), FURNITURE: (0, 8), CASEWORK: (1, 0), WALLS: (3, 0)})
        self.assertEqual(self.state["primary"], {"label": "Tag elements", "enabled": False, "why": "Nothing in the checked categories needs a tag."})
        self.assertFalse(self.state["found"]["old"], "the tool itself has changed the project")

    def test_views_are_read_again_before_they_are_tagged(self):
        doc = support.project()
        self.start(doc, on=[ROOMS, DOORS, FURNITURE])
        # Meanwhile somebody moves a desk, tags a door by hand, and puts another chair in.
        doc.desks[1].box = (50, 20, 55, 22.5)
        rt.tagged(doc.level_1, doc.doors[0], doc.kinds.door)
        doc.level_1.shows.append(rt.Thing(doc, "OST_Furniture", "Late chair", (60, 0, 62, 2)))
        self.touch()
        self.call("look_again")
        self.assertTrue(self.state["found"]["old"])
        self.assertTrue(self.state["primary"]["enabled"])
        self.assertEqual(self.tag()["made"], 11)
        [desk] = [tag for tag in self.tags() if tag.element is doc.desks[1]]
        self.assertAlmostEqual(PlacementTests.gaps(self, desk, doc.desks[1])[2], EIGHTH * 48, msg="beside where it is now")
        self.assertEqual(self.counts("to_tag", "tagged"), {ROOMS: (0, 3), DOORS: (0, 3), FURNITURE: (0, 9), CASEWORK: (1, 0), WALLS: (3, 0)}, "as they are now")
        self.assertEqual(len([tag for tag in self.tags(by_hand=True) if tag.element is doc.doors[0]]), 1)

    def test_somebody_tags_between_two_views(self):
        doc = support.project()
        self.start(doc, find=False)
        self.call("set_scope", "on_sheets")
        self.go("find")
        self.call("choose", [FURNITURE], True)
        by_hand = []

        def meanwhile(step):
            if step == 1:
                by_hand.append(rt.tagged(doc.level_2, doc.second[1], doc.kinds.furniture))
        self.last = doc.last_id
        self.go("tag", between=meanwhile)
        self.assertEqual([tag for tag in self.tags() if tag.element is doc.second[1]], by_hand, "and no second one")

    def test_the_views_are_others_by_then(self):
        doc = support.project()
        self.start(doc, find=False)
        self.call("set_scope", "sheets", [], [doc.sheets[2].Id.Value])
        self.go("find")
        self.call("choose", [ROOMS, LIGHTS], True)
        doc.sheets[2].views = [*doc.sheets[2].views, doc.gross]
        self.assertIn("Find the elements again", self.refused("tag"))
        self.assertEqual([each for each in self.doc.events if each.startswith("commit")], [])
        self.call("look_again")
        self.assertEqual((self.state["found"]["current"], self.state["primary"]["enabled"]), (False, False), "the button isn't about what was found anymore")
        self.go("find")
        self.assertEqual((self.names(), self.state["primary"]["enabled"]), (["Level 1 - Ceiling", "Gross areas"], True))
        doc.ActiveView = doc.level_2
        self.call("set_scope", "view")
        self.go("find")
        doc.ActiveView = doc.level_1
        self.assertIn("Find the elements again", self.refused("tag"), "another view is active, and nobody has looked at it")

    def test_what_is_gone_by_then(self):
        doc = support.project()
        self.start(doc, find=False)
        self.call("set_scope", "on_sheets")
        self.go("find")
        self.call("choose", [FURNITURE, LIGHTS], True)
        done = self.tag(between=lambda step: doc.elements.pop(doc.level_2.Id.Value) if step == 1 else None)
        self.assertEqual([(each["name"], each["status"], each["why"]) for each in done["views"]][1], ("Level 2", "left", "It is no longer there."))
        self.assertEqual((done["status"], self.counts("to_tag")[FURNITURE]), ("partial", (0,)), "what was in it needs no tag anymore")

    def test_what_revit_refuses_is_counted_and_the_others_stay(self):
        doc = support.project()
        doc.untaggable.update([doc.desks[1].Id.Value, doc.chairs[0].Id.Value, doc.doors[2].Id.Value])
        doc.stuck.add(doc.chairs[1].Id.Value)
        self.start(doc, on=[ROOMS, DOORS, FURNITURE])
        self.rule(FURNITURE, leader=True)
        done = self.tag()
        self.assertEqual((done["status"], done["made"]), ("partial", 7))
        self.assertEqual(done["views"][0]["refused"], [{"label": "Doors", "reason": "The reference can not be tagged.", "number": 1},
                                                       {"label": "Furniture", "reason": "The reference can not be tagged.", "number": 2},
                                                       {"label": "Furniture", "reason": "The tag can't be moved.", "number": 1}])
        self.assertEqual(len(self.tags()), 7, "one that can't be put where it goes isn't left on its element")
        self.assertTrue(done["summary"].startswith("7 tags in 1 view. 4 elements got none"), done["summary"])
        self.assertEqual(done["views"][0]["without"], 4)
        self.assertEqual(self.call("show_view", doc.level_1.UniqueId, "without")["selected"], 4)
        self.assertEqual(sorted(key.Value for key in self.script.uidoc.Selection.keys), sorted(doc.untaggable | doc.stuck))
        doc.elements.pop(doc.chairs[0].Id.Value)
        self.assertEqual(self.call("show_view", doc.level_1.UniqueId, "without")["selected"], 3)
        self.assertEqual(self.counts("to_tag")[FURNITURE], (3,))

    def test_a_tag_type_that_is_gone_by_then(self):
        doc = support.project()
        self.start(doc, on=[ROOMS, DOORS])
        kind = doc.elements.pop(doc.kinds.door.Id.Value)
        self.assertIn("The tag type for Doors is not in the project anymore. Choose another one.", self.refused("tag"))
        doc.elements[kind.Id.Value] = kind
        self.assertIn("The tag type for Doors is in the project again, so there would be tags for them, too.", self.refused("tag"), "the button said nothing of doors")
        self.assertEqual(self.call("look_again")["primary"]["label"], "Tag 5 elements in 1 view")
        done = self.tag(between=lambda step: doc.elements.pop(doc.kinds.door.Id.Value) if step == 1 else None)
        self.assertEqual(done["views"][0]["refused"], [{"label": "Doors", "reason": "The tag type is no longer there.", "number": 3}])

    def test_a_tag_type_that_was_loaded_again(self):
        """By its name it is the same, and its id is another one."""
        doc = support.project()
        self.start(doc, on=[DOORS])
        self.call("preview", DOORS, read=True)
        doc.elements.pop(doc.kinds.door.Id.Value)
        rt.TagType(doc, "OST_DoorTags", doc.kinds.door.Family, "Door Tag", usual=True)
        self.assertEqual(self.tag()["made"], 3)
        self.go("find")
        self.assertEqual(self.call("preview", DOORS)["state"], "reading", "its drawing can be another one, too")

    def test_what_the_annotation_crop_hides_is_not_made(self):
        doc = support.project()
        plan = doc.ActiveView = rt.ViewPlan(doc, "Cropped", shows=[*doc.desks, *doc.chairs], crop=[[(0, 18), (40, 18), (40, 34), (0, 34)]])
        plan.annotation = [(-1, 17), (37, 17), (37, 35), (-1, 35)]          # smaller than the crop, as it can't be
        self.start(doc, on=[FURNITURE])
        crop_note = "The annotation crop of this view can hide some of the new tags. Revit couldn't tell which."
        self.assertEqual(self.tag()["views"][0]["notes"], [crop_note])
        self.call("take_back")
        # The chair at the right ends at 34, its tag would start at 34.5 and end past 37.
        plan.crop, plan.annotation = [[(0, 18), (35.6, 18), (35.6, 34), (0, 34)]], [(-1, 17), (37, 17), (37, 35), (-1, 35)]
        for leader in (False, True):
            self.go("find")
            self.rule(FURNITURE, leader=leader)
            done = self.tag()
            self.assertEqual((done["views"][0]["refused"], done["views"][0]["notes"]), ([{"label": "Furniture", "reason": "The annotation crop would hide the tag.", "number": 2}], []))
            self.assertEqual(sorted(tag.element._name for tag in self.tags()), ["Chair 1", "Chair 3", "Chair 4", "Chair 5", "Chair 6", "Desk 1"])
            self.call("take_back")
        plan.GetCropRegionShapeManager = lambda was=plan.GetCropRegionShapeManager: rt.plain(**dict(was().__dict__, GetAnnotationCropShape=self.refuses))
        self.go("find")
        self.assertEqual(self.tag()["views"][0]["notes"], [crop_note])
        self.call("take_back")
        del plan.GetCropRegionShapeManager
        plan.crop = [plan.crop[0], [(50, 0), (60, 0), (60, 10), (50, 10)]]
        self.go("find")
        done = self.tag()["views"][0]
        self.assertEqual((done["refused"], done["notes"]), ([], []), "one in two parts has none")
        self.call("take_back")
        plan.crop, plan.filtered = plan.crop[:1], True
        self.go("find")
        self.assertIn("a filter hides them", self.tag()["views"][0]["notes"][0], "a tag without a box can't be in it or not")

    def test_the_annotation_crop_of_a_turned_view(self):
        """Revit's box of the tag is too large there. The tool's own isn't."""
        for top, made in ((2.0, 1), (1.2, 0)):
            doc = support.project()
            wall = rt.Thing(doc, "OST_Walls", "Wall along the view", (-20, -0.25, 20, 0.25), way=rt.turn(30, 60, 0))
            plan = doc.ActiveView = rt.ViewPlan(doc, "Turned", shows=[wall], turned=30)
            middle = rt.XYZ(60, 0) - plan.Origin
            u, v = middle.DotProduct(plan.RightDirection), middle.DotProduct(plan.UpDirection)

            def around(right, low, high):
                points = [rt._to_model(plan, u + x, v + y) for x, y in ((-right, low), (right, low), (right, high), (-right, high))]
                return [(point.X, point.Y) for point in points]
            plan.crop, plan.annotation = [around(0.7, -1, 1)], around(0.85, -1.1, top)
            self.start(doc, on=[WALLS])
            self.rule(WALLS, position="N")
            done = self.tag()["views"][0]
            self.assertEqual((done["made"], [each["reason"] for each in done["refused"]], done["notes"]), (made, ["The annotation crop would hide the tag."] * (1 - made), []))

    def refuses(self):
        raise rt.Refusal("The view has no annotation crop.")

    def test_a_leader_that_the_annotation_crop_touches(self):
        """It hides the tag, too. The leader goes to the middle of the wall, far outside."""
        doc = support.project()
        wall = rt.Thing(doc, "OST_Walls", "Long wall", (0, 10, 400, 10.5))
        for degrees, made in ((0, 0), (90, 0), (30, 1)):
            plan = doc.ActiveView = rt.ViewPlan(doc, "Part", shows=[wall], crop=[[(0, 0), (20, 0), (20, 30), (0, 30)]], turned=degrees)
            plan.annotation = [(-9, -9), (29, -9), (29, 39), (-9, 39)]
            self.start(doc, on=[WALLS])
            self.rule(WALLS, position="N", leader=True)
            done = self.tag()["views"][0]
            self.assertEqual((done["made"], len(done["refused"])), (made, 1 - made), degrees)
            self.assertEqual(done["notes"], ["The annotation crop of this view can hide some of the new tags. Revit couldn't tell which."] if made else [],
                             "in a turned view the box of the leader can't be told")
            self.rule(WALLS, leader=False)
            self.go("find")
            if not made:
                self.assertEqual(self.tag()["views"][0]["made"], 1, "without a leader it fits")

    def test_a_view_that_becomes_another_one(self):
        """After a synchronization, another view can have the id that a new one had."""
        doc = support.project()
        plan = rt.ViewPlan(doc, "New plan", shows=[doc.desks[1]])
        self.start(doc, find=False)
        self.call("set_scope", "views", [plan.Id.Value])
        self.go("find")
        self.call("choose", [FURNITURE], True)
        other = rt.ViewPlan(doc, "Somebody's", shows=[doc.desks[0], doc.desks[1]])
        doc.elements[plan.Id.Value], plan.Id = other, doc.add(plan)
        other.Id = rt.Id(self.state["scope"]["views"][0])
        self.assertIn("Find the elements again", self.refused("tag"))
        self.assertEqual(len([tag for tag in doc.all() if isinstance(tag, rt.Tag) and tag.view is other]), 0)

    def test_a_link_that_is_loaded_again_during_the_run(self):
        doc = support.project()
        second = rt.ViewPlan(doc, "Second", shows=[doc.link])
        doc.link.ways = {"Level 1": rt.way("Custom", doc.structure.plan), "Second": rt.way("Custom", doc.structure.plan)}
        self.start(doc, find=False)
        self.call("set_scope", "views", [doc.level_1.Id.Value, second.Id.Value], linked=True)
        self.go("find")
        self.call("choose", [COLUMNS], True)
        done = self.tag(between=lambda step: rt.tagged(doc.structure.plan, doc.structure.columns[1], doc.structure.kind) if step == 2 else None)
        self.assertEqual([each["made"] for each in done["views"]], [2, 1], "it has a tag there by now")

    def test_a_tag_that_revit_puts_somewhere_else(self):
        doc = support.project()
        doc.drifting.add(doc.chairs[0].Id.Value)
        self.start(doc, on=[FURNITURE])
        done = self.tag()
        self.assertEqual((done["made"], done["views"][0]["refused"]), (5, [{"label": "Furniture", "reason": "Revit moved the tag away from its place, so it was deleted again.", "number": 1}]))
        self.assertEqual(len(self.tags()), 5)

    def test_nothing_can_be_made(self):
        doc = support.project()
        doc.no_tag = True
        self.start(doc, on=[ROOMS])
        done = self.tag()
        self.assertEqual((done["status"], done["summary"], done["views"][0]["refused"][0]["reason"]), ("failed", "No tags were made. 2 elements got none.", "Revit made no tag."))
        self.assertEqual((self.tags(), self.state["made"]), ([], 0))
        self.assertEqual([each for each in doc.events if each.startswith("commit")], [], "and no step to undo")
        self.assertIn("nothing to take back", self.refused("take_back"))

    def test_an_error_takes_back_the_view_and_no_other(self):
        doc = support.project()
        doc.failures = [("Auto Tag: Level 2", ("Error", "It can't be done.")), ("Auto Tag: Level 1", ("Warning", "Elements are off axis."))]
        self.start(doc, find=False)
        self.call("set_scope", "views", [doc.level_1.Id.Value, doc.level_2.Id.Value])
        self.go("find")
        self.call("choose", [ROOMS, FURNITURE], True)
        done = self.tag()
        self.assertEqual([(each["status"], each["made"], each["warnings"]) for each in done["views"]], [("done", 8, ["Elements are off axis."]), ("failed", 0, [])])
        self.assertIn("It can't be done.", done["views"][1]["why"])
        self.assertEqual((len(self.tags()), self.state["made"], self.counts("to_tag")[ROOMS]), (8, 8, (1,)))

    def test_somebody_else_has_the_view_or_the_one_it_depends_on(self):
        doc = support.project(workshared=True)
        doc.others[doc.level_1.Id.Value] = "ana.reyes"
        self.start(doc, find=False)
        self.call("set_scope", "views", [doc.north.Id.Value, doc.level_2.Id.Value])
        self.go("find")
        self.call("choose", [ROOMS], True)
        done = self.tag()
        self.assertEqual([(each["status"], each["why"], each["made"]) for each in done["views"]], [("left", "ana.reyes is editing this view.", 0), ("done", "", 1)])
        self.assertEqual(done["status"], "partial")

    def test_overlaps_are_counted(self):
        doc = support.project()
        crowd = [rt.Thing(doc, "OST_Furniture", f"Stool {n}", (n * 0.5, 0, n * 0.5 + 0.4, 0.4)) for n in range(3)]
        doc.ActiveView = rt.ViewPlan(doc, "Bar", shows=crowd)
        self.start(doc, on=[FURNITURE])
        self.assertEqual(self.tag()["views"][0]["overlaps"], 3, "the one in the middle lies on both others")
        self.assertEqual((self.state["result"]["status"], self.state["result"]["summary"]), ("success", "3 tags in 1 view. 3 tags lie on others."))
        alone = rt.Thing(doc, "OST_Furniture", "Alone", (30, 0, 31, 1))
        doc.ActiveView.shows.append(alone)
        rt.tagged(doc.ActiveView, alone, doc.kinds.any, rt.XYZ(32, 0.5))
        door = rt.Thing(doc, "OST_Doors", "Door", (28, 0, 31, 0.5))
        doc.ActiveView.shows.append(door)
        self.go("find")
        self.call("choose", [DOORS], True)
        self.assertEqual(self.tag()["views"][0]["overlaps"], 1, "on one that was there")
        self.assertEqual(self.call("show_view", doc.ActiveView.UniqueId, "overlaps")["selected"], 1)
        self.assertEqual([key.Value for key in self.script.uidoc.Selection.keys], [self.tags()[0].Id.Value])

    def test_older_tags_in_a_turned_view(self):
        """Revit's boxes of them are too large there, so they would lie on everything."""
        doc = support.project()
        doc.ActiveView = plan = rt.ViewPlan(doc, "Turned", shows=[doc.desks[1], doc.desks[0]], turned=30)
        self.start(doc, on=[FURNITURE])
        self.tag()
        [head] = [tag.head for tag in self.tags() if tag.element is doc.desks[1]]
        self.call("take_back")
        rt.tagged(plan, doc.desks[0], doc.kinds.furniture, head + plan.UpDirection * 1.2)
        self.go("find")
        done = self.tag()["views"][0]
        self.assertEqual((done["made"], done["overlaps"], done["notes"]), (1, 0, ["In this rotated view, nobody can tell whether new tags lie on older ones."]))

    def test_a_design_option_that_is_being_edited(self):
        doc = support.project()
        option = rt.Element(doc, "Option 2")
        self.start(doc, find=False)
        self.call("set_scope", "on_sheets")
        self.go("find")
        self.call("choose", [FURNITURE], True)
        doc.edited_option = option.Id
        self.assertIn("You are editing the design option Option 2", self.refused("tag"))
        doc.edited_option = rt.NONE
        done = self.tag(between=lambda step: setattr(doc, "edited_option", option.Id) if step == 2 else None)
        self.assertEqual((done["status"], len(done["views"])), ("stopped", 1))
        self.assertIn("You are editing the design option Option 2", self.state["error"])

    def test_types_that_were_never_used(self):
        """Revit has no shape of them before they are activated and it has drawn."""
        doc = support.project()
        before = []
        make = doc.Regenerate
        doc.Regenerate = lambda: before.append(len([each for each in doc.all() if isinstance(each, rt.Tag)])) or make()
        doc.kinds.door.IsActive = False
        self.start(doc, on=[DOORS])
        self.tag()
        self.assertEqual(before, [3, 6, 6], "once before the first new tag")
        self.call("take_back")
        before[:] = []
        self.tag()
        self.assertEqual(before, [6, 6])

    def test_what_revit_says_again_and_again(self):
        doc = support.project()
        doc.failures = [("Auto Tag: Level 1", ("Warning", "Off axis."))] * 3 + [("Auto Tag: Level 1", ("Warning", "Another."))]
        self.start(doc, on=[ROOMS])
        self.assertEqual(self.tag()["views"][0]["warnings"], ["Off axis. (3 times)", "Another."])

    def test_a_run_is_stopped(self):
        doc = support.project()
        self.start(doc, find=False)
        self.call("set_scope", "on_sheets")
        self.go("find")
        self.call("choose", [ROOMS, FURNITURE, LIGHTS], True)
        done = self.tag(between=lambda step: self.call("stop") if step == 3 else None)
        self.assertEqual([(each["done"], each["total"]) for each in self.progress], [(0, 4), (1, 4), (2, 4)])
        self.assertEqual((done["status"], done["summary"]), ("stopped", "11 tags in 2 views. Stopped after 2 of 4 views."))
        self.assertEqual(self.state["made"], len(self.tags()))
        self.assertTrue(self.state["primary"]["enabled"], "the rest can still be done")

    def test_a_run_that_goes_on(self):
        """It is one run for the report and for Take back, and what is done already isn't called untagged."""
        doc = support.project()
        self.start(doc, find=False)
        self.call("set_scope", "on_sheets")
        self.go("find")
        self.call("choose", [ROOMS, FURNITURE, LIGHTS], True)
        self.tag(between=lambda step: self.call("stop") if step == 3 else None)
        self.assertTrue(self.state["goes_on"])
        self.assertEqual(self.state["primary"]["label"], "Tag 17 elements in 2 views", "not in all four")
        first, start = self.state["made"], self.last
        done = self.tag(between=lambda step: self.call("stop") if step == 1 else None)
        self.assertEqual((self.state["made"], len(done["views"]), done["summary"].split(". ")[-1]), (first, 2, "Stopped after 2 of 4 views."), "stopped again, before anything new")
        done = self.tag()
        self.last = start
        self.assertEqual((self.state["goes_on"], done["status"], done["made"], self.state["made"]), (False, "success", len(self.tags()), len(self.tags())))
        self.assertEqual([(each["name"], each["made"]) for each in done["views"]], [("Level 1", 8), ("Level 2", 3), ("Level 1 - Furniture", 8), ("Level 1 - Ceiling", 9)])
        self.assertEqual(self.call("show_view", doc.level_1.UniqueId, "tags")["selected"], 8)
        self.call("take_back")
        self.assertEqual((self.tags(), self.state["made"]), ([], 0))
        self.assertEqual((self.state["found"]["current"], self.state["primary"]["label"]), (True, "Tag 28 elements in 4 views"), "all of them again")
        self.assertEqual(self.tag()["made"], 28)

    def test_a_run_after_one_that_left_something_is_a_part_of_it(self):
        doc = support.project()
        doc.untaggable.add(doc.chairs[0].Id.Value)
        self.start(doc, on=[ROOMS, FURNITURE])
        self.assertEqual(self.tag()["status"], "partial")
        start = self.last
        self.assertEqual((self.state["goes_on"], self.state["made"], self.state["primary"]["label"]), (True, 7, "Tag 1 element in 1 view"))
        done = self.tag()
        self.assertEqual((done["status"], done["made"], self.state["made"]), ("partial", 7, 7), "it makes nothing, and what there was can still be taken back")
        self.assertEqual(done["views"][0]["refused"], [{"label": "Furniture", "reason": "The reference can not be tagged.", "number": 1}])
        doc.untaggable.clear()
        self.call("choose", [DOORS], True)
        done = self.tag()
        self.assertEqual((done["status"], done["made"], self.state["made"], self.state["goes_on"], done["views"][0]["refused"]), ("success", 11, 11, False, []))
        self.call("take_back")
        self.last = start
        self.assertEqual((self.tags(), self.state["primary"]["why"]), ([], "The tags are taken back, so these counts are old. Find the elements again."))
        self.go("find")
        self.assertEqual(self.state["primary"]["label"], "Tag 11 elements in 1 view")

    def test_a_find_after_the_run_keeps_its_report(self):
        doc = support.project()
        doc.untaggable.add(doc.chairs[0].Id.Value)
        self.start(doc, on=[ROOMS, FURNITURE])
        self.tag()
        self.go("find")
        self.assertEqual((self.state["result"]["made"], self.state["made"], self.state["goes_on"]), (7, 7, False), "but what is found now is another matter")
        self.assertEqual(self.call("show_view", doc.level_1.UniqueId, "tags")["selected"], 7)
        # A new run that makes nothing leaves that as it is.
        self.assertEqual((self.tag()["made"], self.state["made"]), (0, 7))
        self.call("take_back")
        self.assertEqual((self.tags(), self.state["result"], self.state["found"]["current"]), ([], None, False))
        self.go("find")
        doc.untaggable.clear()
        self.tag()
        self.go("find")
        self.call("choose", [DOORS], True)
        self.assertEqual((self.tag()["made"], self.state["made"]), (3, 3), "one that makes some is the last run now")

    def test_a_run_that_goes_on_with_one_that_made_nothing(self):
        """Take back stayed for the run before, whose tags are no part of the next one."""
        doc = support.project()
        self.start(doc, on=[FURNITURE])
        self.tag()
        self.go("find")
        doc.untaggable.update([door.Id.Value for door in doc.doors])
        self.call("choose", [DOORS], True)
        self.assertEqual((self.tag()["made"], self.state["made"], self.state["goes_on"]), (0, 6, True))
        doc.untaggable.clear()
        self.assertEqual((self.tag()["made"], self.state["made"], self.state["result"]["summary"]), (3, 3, "3 tags in 1 view."))
        self.last = 0
        before = len(self.tags())
        self.call("take_back")
        self.assertEqual((len(self.tags()), self.state["notices"]), (before - 3, ["3 tags are taken back."]))

    def test_stop_before_a_view_that_is_done_again(self):
        """Its result is there from the first time, and the run was cut short all the same."""
        doc = support.project()
        doc.untaggable.add(doc.chairs[0].Id.Value)
        self.start(doc, on=[FURNITURE])
        self.assertEqual(self.tag()["status"], "partial")
        done = self.tag(between=lambda step: self.call("stop") if step == 1 else None)
        self.assertEqual((done["status"], done["made"], done["summary"].split(". ")[-1]), ("stopped", 5, "Stopped after 0 of 1 view."))

    def test_a_split_crop_with_a_part_that_was_moved(self):
        doc = support.project()
        plan = doc.ActiveView = rt.ViewPlan(doc, "Split", shows=[doc.desks[1]], crop=[[(0, 0), (20, 0), (20, 40), (0, 40)], [(25, 0), (40, 0), (40, 40), (25, 40)]])
        self.start(doc, on=[FURNITURE])
        moved = "A part of this view's crop was moved, and tags can be in the wrong place there. Look at them in Revit."
        for offsets, notes in (((rt.XYZ(), rt.XYZ()), []), ((rt.XYZ(), rt.XYZ(-5)), [moved])):
            plan.offsets = offsets
            self.assertEqual(self.tag()["views"][0]["notes"], notes)
            self.call("take_back")

    def test_a_run_that_makes_nothing_in_other_views(self):
        doc = support.project()
        doc.untaggable.update([each.Id.Value for each in doc.second])
        self.start(doc, on=[FURNITURE])
        self.tag()
        self.call("set_scope", "views", [doc.level_1.Id.Value, doc.level_2.Id.Value])
        self.go("find")
        self.assertEqual((self.tag()["made"], self.state["made"]), (0, 6))
        self.call("take_back")
        self.assertFalse(self.state["found"]["current"], "Level 1 was read with the tags that are gone now")

    def test_a_rotated_view_that_gets_no_tags(self):
        doc = support.project()
        rotated = rt.ViewPlan(doc, "Rotated", shows=[doc.doors[0]], turned=30)
        self.start(doc, find=False)
        self.call("set_scope", "views", [doc.level_1.Id.Value, rotated.Id.Value])
        self.go("find")
        self.call("choose", [FURNITURE], True)
        self.assertEqual((len(self.tag()["views"]), doc.copies), (1, []), "no family has to be opened for it")

    def test_what_got_no_tag_before_stop(self):
        doc = support.project()
        doc.untaggable.add(doc.doors[0].Id.Value)
        self.start(doc, find=False)
        self.call("set_scope", "on_sheets")
        self.go("find")
        self.call("choose", [DOORS, FURNITURE], True)
        self.tag(between=lambda step: self.call("stop") if step == 2 else None)
        self.call("choose", [DOORS], False)
        done = self.tag()
        self.assertEqual((done["status"], done["views"][0]["refused"][0]["label"], done["views"][0]["without"]), ("partial", "Doors", 1), "it still has none")
        self.assertEqual(self.call("show_view", doc.level_1.UniqueId, "without")["selected"], 1)

    def test_a_run_after_one_that_ended_is_another_one(self):
        self.start(on=[ROOMS])
        self.tag()
        self.call("choose", [DOORS], True)
        self.assertEqual((self.tag()["made"], self.state["made"]), (3, 3))
        self.call("take_back")
        self.assertEqual(self.counts("to_tag")[ROOMS], (0,), "those of the run before stay")

    def test_a_change_that_a_stopped_run_did_not_get_to(self):
        self.start(find=False)
        self.call("set_scope", "on_sheets")
        self.go("find")
        self.call("choose", [FURNITURE], True)
        self.touch()
        self.tag(between=lambda step: self.call("stop") if step == 1 else None)
        self.assertTrue(self.state["found"]["old"])
        self.tag()
        self.assertTrue(self.state["found"]["old"], "nor did this one read the views that the first part was in")
        self.call("take_back")
        self.touch()
        self.tag()
        self.assertTrue(self.state["found"]["old"], "one of the views has no furniture, and nobody has looked at it again")
        self.call("take_back")
        self.call("set_scope", "views", [self.doc.level_1.Id.Value, self.doc.level_2.Id.Value])
        self.go("find")
        self.touch()
        self.tag()
        self.assertFalse(self.state["found"]["old"], "every view was read again")

    def test_the_project_is_closed_or_another_one_is_active(self):
        doc = support.project()
        self.start(doc, find=False)
        self.call("set_scope", "on_sheets")
        self.go("find")
        self.call("choose", [ROOMS, FURNITURE, LIGHTS], True)
        revit = sys.modules["pyrevit"].revit

        def leave(step):
            revit.doc = None if step == 2 else revit.doc
        done = self.tag(between=leave)
        self.assertEqual((done["status"], done["made"], len(done["views"])), ("stopped", 8, 1))
        self.assertIn("Another project is active", self.state["error"])
        self.assertIn("Another project is active", self.refused("find"))
        revit.doc = doc
        self.call("take_back")
        self.assertEqual((self.state["error"], self.tags()), ("", []))

    def test_revit_does_not_confirm_that_a_view_is_as_it_was(self):
        doc = support.project()
        doc.untaggable.add(doc.chairs[0].Id.Value)
        self.start(doc, on=[ROOMS, FURNITURE])
        db = sys.modules["pyrevit"].DB
        db.SubTransaction = type("Part", (db.SubTransaction,), {"RollBack": lambda part: "Error"})
        done = self.tag()
        self.assertEqual((done["status"], [(each["status"], each["made"]) for each in done["views"]]), ("unsure", [("unsure", 0)]))
        self.assertEqual((done["summary"], self.state["made"], len(self.tags())), ("Revit did not confirm what is left in Level 1.", 0, 0))
        self.assertTrue(self.state["goes_on"])
        self.assertIn("Look at the project", done["views"][0]["why"])
        self.assertIn("Look at the project", self.state["error"])
        self.assertEqual(self.state["busy"], "")

    def test_tags_that_are_left_when_revit_does_not_confirm(self):
        doc = support.project()
        doc.untaggable.add(doc.chairs[0].Id.Value)
        self.start(doc, on=[ROOMS, FURNITURE])
        db = sys.modules["pyrevit"].DB
        part, whole = db.SubTransaction, db.Transaction
        db.SubTransaction = type("Part", (part,), {"RollBack": lambda self: "Error"})
        db.Transaction = type("Whole", (whole,), {"RollBack": lambda self: self._end("left") or "Error"})
        done = self.tag()
        left = len(self.tags())
        self.assertGreater(left, 0)
        self.assertEqual((done["status"], self.state["made"], done["made"]), ("unsure", left, left), "what is there can be taken back")
        self.assertIn("Revit did not confirm what is left in Level 1. {} tags in 1 view.".format(left), done["summary"])
        # Going on, it isn't forgotten.
        db.SubTransaction, db.Transaction = part, whole
        start = self.last
        done = self.tag()
        self.last = start
        self.assertEqual((done["status"], done["made"], self.state["made"], len(self.tags())), ("partial", 7, 7, 7))
        self.assertIn("Before that: ", done["views"][0]["notes"][0])
        self.call("take_back")
        self.assertEqual(self.tags(), [])

    def test_a_page_that_cannot_be_told_does_not_keep_the_run_from_ending(self):
        doc = support.project()
        self.start(doc, find=False)
        self.call("set_scope", "on_sheets")
        self.go("find")
        self.call("choose", [FURNITURE], True)
        send, self.window.post_event = self.window.post_event, lambda event, data: 1 / 0
        self.assertEqual(self.call("tag"), {"started": "tag"})
        while self.window.queue:
            self.window.queue.pop(0)()
        self.window.post_event = send
        self.call("look_again")
        self.assertEqual((self.state["busy"], self.state["result"]["status"], self.state["made"]), ("", "stopped", 0))

    def test_whose_change_it_is(self):
        self.start()
        self.window.project_changed(None, rt.plain(GetDocument=lambda: support.project(), GetTransactionNames=lambda: ["Move"], Operation="TransactionCommitted"))
        self.assertFalse(self.call("look_again")["found"]["old"], "it is another project's")
        for names, how, old in ((["Auto Tag: Level 1"], "TransactionCommitted", False), (["Auto Tag: Level 1"], "TransactionRolledBack", False), (["Auto Tag: Level 1"], "TransactionUndone", True),
                                (["Auto Tag: Level 1"], "TransactionRedone", True), (["Auto Tag: Level 1", "Move"], "TransactionCommitted", True), (["Move"], "TransactionCommitted", True)):
            with self.subTest(names=names, how=how):
                self.go("find")
                self.assertFalse(self.state["found"]["old"])
                self.touch(*names, how=how)
                self.assertEqual(self.call("look_again")["found"]["old"], old)
        self.touch("Auto Tag: Level 1")
        self.assertTrue(self.call("look_again")["found"]["old"], "it still is")
        self.go("find")
        self.window.project_changed(None, rt.plain(GetDocument=lambda: self.doc, GetTransactionNames=lambda: [], Operation="TransactionCommitted"))
        self.assertTrue(self.call("look_again")["found"]["old"], "nobody knows whose it is")

    def test_a_window_that_is_closed_meanwhile_stops(self):
        doc = support.project()
        self.start(doc, find=False)
        self.call("set_scope", "on_sheets")
        self.go("find")
        self.call("choose", [FURNITURE], True)

        self.last = doc.last_id
        self.call("tag")
        self.window.queue.pop(0)()
        self.window.queue.pop(0)()
        made, reads = len(self.tags()), []
        self.assertGreater(made, 0)
        self.window._disposed = True            # the command has ended, so a step that waits may not ask Revit for anything
        self.window.outside.read = self.window.outside.types = lambda *args: reads.append(args)
        self.window.queue.pop(0)()
        self.assertEqual((len(self.tags()), reads, self.window.queue), (made, [], []))


class TakeBackTests(ToolCase):
    def test_only_what_the_last_run_made(self):
        doc = support.project()
        self.start(doc, on=[ROOMS, FURNITURE])
        self.tag()
        mine = self.tags()
        mine[0].head = rt.XYZ(1, 1)                 # somebody has moved one,
        doc.elements.pop(mine[1].Id.Value)          # deleted another,
        by_hand = rt.tagged(doc.level_1, doc.doors[0], doc.kinds.door)      # and made one
        self.touch()
        self.call("take_back")
        self.assertEqual((self.state["notices"], self.state["made"], self.state["result"]), (["7 tags are taken back. 1 was gone already."], 0, None))
        self.assertEqual(len(self.tags(by_hand=True)), 4)
        self.assertIs(doc.GetElement(by_hand.Id), by_hand)
        self.assertEqual(self.counts("to_tag")[ROOMS], (2,))
        self.assertTrue(self.state["found"]["old"], "what somebody else has changed is still not known")
        self.assertEqual(self.tag()["made"], 8, "and again")

    def test_what_was_found_after_the_run(self):
        """The elements had their tags then, so nobody knows how they lie. They have to be found again."""
        doc = support.project()
        self.start(doc, on=[ROOMS, FURNITURE])
        self.tag()
        self.go("find")
        self.assertEqual(self.counts("to_tag", "tagged")[FURNITURE], (0, 8))
        self.call("take_back")
        self.assertEqual((self.state["found"]["current"], self.state["primary"]["why"]), (False, "The tags are taken back, so these counts are old. Find the elements again."))
        self.go("find")
        self.assertEqual((self.counts("to_tag", "tagged")[FURNITURE], self.tag()["made"]), ((6, 2), 8))
        self.call("take_back")
        self.assertEqual((self.state["found"]["current"], self.counts("to_tag")[FURNITURE]), (True, (6,)), "this time they were found first")
        self.tag()
        self.go("find")
        self.call("choose", [DOORS], True)
        self.assertEqual(self.tag()["made"], 3)
        self.call("take_back")
        self.assertEqual((self.state["found"]["current"], self.counts("to_tag")), (True, {ROOMS: (0,), DOORS: (3,), FURNITURE: (0,), CASEWORK: (1,), WALLS: (3,)}))

    def test_something_else_would_go_along(self):
        doc = support.project()
        self.start(doc, on=[ROOMS])
        self.tag()
        tag = self.tags()[0]
        part = rt.Element(doc, "A part of the tag")
        tag.attached = [part]
        note = rt.Element(doc, "Somebody's note", "OST_TextNotes")
        self.tags()[1].attached = [note]
        self.assertIn("so all of them are still there: TextNotes (id {}).".format(note.Id.Value), self.refused("take_back"))
        self.assertEqual((len(self.tags()), doc.GetElement(note.Id) is note, self.call("look_again")["made"]), (2, True, 2))
        # Something that Revit didn't say belongs to them, also without a category.
        self.tags()[1].attached = []
        doc.goes_too = [rt.Element(doc, "Unannounced {}".format(number)) for number in range(4)]
        self.assertIn("an element (id {}), ".format(doc.goes_too[0].Id.Value), self.refused("take_back"))
        self.assertIn(" and ", self.refused("take_back"))
        self.assertEqual(len(self.tags()), 2)
        doc.goes_too = []
        self.call("take_back")
        self.assertEqual((self.tags(), doc.GetElement(part.Id)), ([], None))

    def test_revit_refuses(self):
        doc = support.project()
        self.start(doc, on=[ROOMS])
        self.tag()
        doc.failures = [("Auto Tag: take back", ("Error", "It can't be deleted."))]
        self.assertIn("It can't be deleted.", self.refused("take_back"))
        self.assertEqual(len(self.tags()), 2)
        self.assertEqual(self.call("look_again")["made"], 2, "they can still be taken back")

    def test_all_of_them_are_gone(self):
        doc = support.project()
        self.start(doc, on=[ROOMS])
        self.tag()
        for tag in self.tags():
            doc.elements.pop(tag.Id.Value)
        before = len(doc.events)
        self.call("take_back")
        self.assertEqual((self.state["notices"], len(doc.events)), (["0 tags are taken back. 2 were gone already."], before))

    def test_an_id_that_means_something_else_by_now(self):
        doc = support.project()
        self.start(doc, on=[ROOMS])
        self.tag()
        tag = self.tags()[0]
        tag.OwnerViewId = doc.level_2.Id
        self.call("take_back")
        self.assertEqual(self.tags(), [tag])

    def test_a_view_that_got_another_id(self):
        """As one that is new gets when the project is synchronized."""
        doc = support.project()
        self.start(doc, on=[ROOMS])
        self.tag()
        view = doc.elements.pop(doc.level_1.Id.Value)
        view.Id = doc.add(view)
        for tag in self.tags():
            tag.OwnerViewId = view.Id
        self.call("take_back")
        self.assertEqual((self.tags(), self.state["notices"]), ([], ["2 tags are taken back."]))

    def test_a_view_and_its_tags_are_shown(self):
        doc = support.project()
        self.start(doc, find=False)
        self.call("set_scope", "on_sheets")
        self.go("find")
        self.call("choose", [ROOMS], True)
        self.tag()
        self.assertEqual(self.call("show_view", doc.level_2.UniqueId, "tags")["selected"], 1)
        self.assertIs(self.script.uidoc.ActiveView, doc.level_2)
        self.assertEqual([key.Value for key in self.script.uidoc.Selection.keys], [tag.Id.Value for tag in self.tags() if tag.view is doc.level_2])
        before = self.script.uidoc.Selection.keys
        self.assertEqual(self.call("show_view", doc.level_1.UniqueId)["selected"], 0)
        self.assertIs(self.script.uidoc.Selection.keys, before, "only opening a view selects nothing else")
        self.assertIn("no such view", self.refused("show_view", 99))
        doc.elements.pop(doc.level_2.Id.Value)
        self.assertIn("no longer there", self.refused("show_view", doc.level_2.UniqueId))


class SharedTagTests(ToolCase):
    """Views that share their tags, because one depends on the other."""

    def both(self, doc, *views, on=(DOORS,)):
        self.start(doc, find=False)
        self.call("set_scope", "views", [view.Id.Value for view in views])
        self.go("find")
        self.call("choose", list(on), True)

    def test_what_gets_no_tag_in_the_first_is_tried_in_the_second(self):
        doc = support.project()
        doc.untaggable.add(doc.doors[0].Id.Value)
        self.both(doc, doc.level_1, doc.north)
        self.assertEqual(self.state["primary"]["label"], "Tag 3 elements in 1 view")
        done = self.tag(between=lambda step: doc.untaggable.clear() if step == 2 else None)
        self.assertEqual([(each["name"], each["made"], each["refused"]) for each in done["views"]], [("Level 1", 2, []), ("Level 1 - North", 1, [])], "it has one by now, so the first isn't without")
        self.assertEqual((done["status"], len(self.tags()), [(each["done"], each["total"]) for each in self.progress]), ("success", 3, [(0, 1), (1, 2)]))

    def test_what_gets_its_tag_in_the_second_is_not_without_one(self):
        doc = support.project()
        doc.untaggable.add(doc.doors[0].Id.Value)
        self.both(doc, doc.north, doc.level_1)
        done = self.tag(between=lambda step: doc.untaggable.clear() if step == 2 else None)
        self.assertEqual(([each["refused"] for each in done["views"]], done["status"], done["made"]), ([[], []], "success", 3))

    def test_what_gets_none_in_either_is_one_element(self):
        doc = support.project()
        doc.untaggable.add(doc.doors[0].Id.Value)
        self.both(doc, doc.level_1, doc.north)
        done = self.tag()
        self.assertEqual([len(each["refused"]) for each in done["views"]], [1, 1], "each view once, and then the run ends")
        self.assertEqual(done["summary"], "2 tags in 1 view. 1 element got none.")

    def test_take_back_when_the_dependent_view_was_done_first(self):
        """The primary view was read when it had the tags of the other already, so nobody knows how it lies without them."""
        doc = support.project()
        self.both(doc, doc.north, doc.level_1)
        self.assertEqual([each["made"] for each in self.tag()["views"]], [2, 1])
        self.call("take_back")
        self.assertEqual((self.tags(), self.state["found"]["current"], self.state["primary"]["why"]),
                         ([], False, "The tags are taken back, so these counts are old. Find the elements again."))
        self.go("find")
        self.assertEqual(self.tag()["made"], 3)

    def test_take_back_and_another_rule_need_no_new_look(self):
        doc = support.project()
        self.both(doc, doc.level_1)
        self.tag()
        self.call("take_back")
        self.rule(DOORS, position="N")
        self.assertEqual((self.state["found"]["current"], self.state["primary"]["label"]), (True, "Tag 3 elements in 1 view"))
        self.assertEqual(self.tag()["made"], 3)


class UndoTests(ToolCase):
    """Undo and Redo in Revit, while the window is open."""

    def undo(self, view=None):
        """Revit takes back the tags of a view, or of all."""
        gone = [tag for tag in self.tags() if view is None or tag.OwnerViewId == view.Id]
        for tag in gone:
            self.doc.elements.pop(tag.Id.Value)
        self.touch("Auto Tag: {}".format(view.Name if view is not None else "Level 1"), how="TransactionUndone")
        return gone

    def redo(self, tags):
        for tag in tags:
            self.doc.elements[tag.Id.Value] = tag
        self.touch("Auto Tag: Level 1", how="TransactionRedone")

    def two_views(self):
        self.start(find=False)
        self.call("set_scope", "views", [self.doc.level_1.Id.Value, self.doc.level_2.Id.Value])
        self.go("find")
        self.call("choose", [FURNITURE], True)

    def test_the_report_and_the_counts_are_of_the_tags_that_are_there(self):
        self.two_views()
        self.assertEqual(self.tag()["summary"], "8 tags in 2 views.")
        gone = self.undo(self.doc.level_2)
        self.call("look_again")
        self.assertEqual((self.state["made"], self.state["result"]["made"], [each["made"] for each in self.state["result"]["views"]]), (6, 6, [6, 0]))
        self.assertEqual(self.state["result"]["summary"], "6 tags in 1 view. 2 tags are gone again.")
        self.assertEqual((self.counts("to_tag")[FURNITURE], self.state["primary"]["label"]), ((2,), "Tag 2 elements in 1 view"))
        self.redo(gone)
        self.call("look_again")
        self.assertEqual((self.state["made"], self.state["result"]["summary"], self.counts("to_tag")[FURNITURE]), (8, "8 tags in 2 views.", (0,)))
        self.undo()
        self.call("look_again")
        self.assertEqual((self.state["made"], self.state["result"]["summary"]), (0, "No tags are left. 8 tags are gone again."))
        self.assertIn("nothing to take back", self.refused("take_back"))
        self.assertEqual((self.tag()["made"], self.state["made"]), (8, 8))

    def test_it_is_looked_at_once_for_each_undo(self):
        self.two_views()
        self.tag()
        asked, renew = [], self.window.outside.renew
        self.window.outside.renew = lambda tags, views: asked.append(len(views)) or renew(tags, views)
        self.call("look_again")
        self.touch()
        self.call("look_again")
        self.assertEqual(asked, [], "somebody's own change is no reason")
        self.undo(self.doc.level_2)
        self.call("look_again")
        self.call("look_again")
        self.assertEqual(asked, [2])

    def test_a_press_that_would_do_more_than_the_button_says(self):
        """The window didn't have the focus in between, so the page shows the counts of before."""
        self.two_views()
        self.tag()
        self.call("choose", [DOORS], True)
        self.assertEqual(self.state["primary"]["label"], "Tag 3 elements in 1 view")
        self.undo(self.doc.level_2)
        self.assertIn("Look at the counts, then press again", self.refused("tag"))
        self.assertEqual(self.call("look_again")["primary"]["label"], "Tag 5 elements in 2 views")
        self.assertEqual(self.tag()["made"], 5)

    def test_a_run_that_goes_on_after_an_undo(self):
        self.two_views()
        self.tag(between=lambda step: self.call("stop") if step == 2 else None)
        start = self.last
        self.undo()
        self.call("look_again")
        self.assertEqual((self.state["goes_on"], self.state["made"]), (True, 0))
        done = self.tag()
        self.last = start
        self.assertEqual((done["made"], done["summary"], self.state["made"], len(self.tags())), (8, "8 tags in 2 views.", 8, 8), "and nothing of what is gone")

    def test_an_undo_during_the_run(self):
        self.two_views()
        self.tag(between=lambda step: self.undo(self.doc.level_1) if step == 2 else None)
        self.assertEqual((self.state["made"], self.state["result"]["summary"], self.counts("to_tag")[FURNITURE]), (2, "2 tags in 1 view. 6 tags are gone again.", (6,)))

    def test_what_was_found_while_the_tags_were_there(self):
        self.start(on=[FURNITURE])
        self.tag()
        self.go("find")
        self.assertEqual(self.counts("to_tag", "tagged")[FURNITURE], (0, 8))
        self.undo()
        self.call("look_again")
        self.assertEqual((self.state["found"]["current"], self.state["primary"]["why"]), (False, "Some tags are gone again, so these counts are old. Find the elements again."))

    def test_take_back_is_undone(self):
        self.start(on=[FURNITURE])
        self.tag()
        tags = self.tags()
        self.call("take_back")
        self.assertIsNone(self.state["result"])
        for tag in tags:
            self.doc.elements[tag.Id.Value] = tag
        self.touch("Auto Tag: take back", how="TransactionUndone")
        self.call("look_again")
        self.assertEqual((self.state["made"], self.state["result"]["summary"], self.counts("to_tag")[FURNITURE]), (6, "6 tags in 1 view.", (0,)))
        self.call("take_back")
        self.assertEqual(self.tags(), [])


class NumberTests(ToolCase):
    """What is new gets another number when the project is synchronized, and its old one can become somebody else's."""

    def renumber(self, view):
        doc, tags = self.doc, [tag for tag in self.doc.all() if isinstance(tag, rt.Tag) and tag.OwnerViewId == view.Id]
        doc.elements.pop(view.Id.Value)
        view.Id = doc.add(view)
        for tag in tags:
            tag.OwnerViewId = view.Id

    def test_views_that_got_other_numbers(self):
        doc = support.project()
        self.start(doc, find=False)
        self.call("set_scope", "on_sheets")
        self.go("find")
        self.call("choose", [FURNITURE], True)

        def synchronize(step):
            if step in (1, 2):
                self.renumber(doc.level_1)
                self.renumber(doc.level_2)
        done = self.tag(between=synchronize)
        self.assertEqual(([(each["name"], each["made"]) for each in done["views"]], self.state["made"]), ([("Level 1", 6), ("Level 2", 2), ("Level 1 - Furniture", 8)], 16))
        self.assertEqual([each["sheet"] for each in self.state["found"]["views"]], ["A-101", "A-102", "A-102", "A-201"])
        self.renumber(doc.level_1)
        self.assertEqual(self.call("show_view", done["views"][0]["view"], "tags")["selected"], 6)
        self.assertIs(self.script.uidoc.ActiveView, doc.level_1)
        self.assertEqual(self.counts("to_tag")[FURNITURE], (0,))
        self.call("take_back")
        self.assertEqual(([tag for tag in self.tags()], self.state["primary"]["label"]), ([], "Tag 16 elements in 3 views"))

    def test_the_active_view_got_another_number(self):
        self.start(on=[FURNITURE])
        self.renumber(self.doc.level_1)
        self.assertTrue(self.call("look_again")["found"]["current"], "it is the same view")
        self.assertEqual(self.tag()["made"], 6)

    def test_the_number_of_a_tag_type_becomes_another_ones(self):
        doc = support.project()
        other = rt.TagType(doc, "OST_FurnitureTags", doc.kinds.furniture.Family, "Somebody's")
        self.start(doc, find=False)
        self.call("set_scope", "views", [doc.level_1.Id.Value, doc.level_2.Id.Value])
        self.go("find")
        self.call("choose", [FURNITURE], True)

        def swap(step):
            if step == 2:
                mine = doc.kinds.furniture
                mine.Id, other.Id = other.Id, mine.Id
                doc.elements[mine.Id.Value], doc.elements[other.Id.Value] = mine, other
        self.tag(between=swap)
        self.assertEqual([tag.kind._name for tag in self.tags()], ["Mark"] * 8)

    def test_the_page_hears_of_the_end_also_without_a_state(self):
        self.start(on=[FURNITURE])
        self.last = self.doc.last_id
        self.assertEqual(self.call("tag"), {"started": "tag"})
        state = self.window.control.state
        self.window.control.state = lambda: {}["gone"]
        while self.window.queue:
            self.window.queue.pop(0)()
        self.window.control.state = state
        self.assertEqual((self.window.sent[-1]["event"], list(self.window.sent[-1]["data"])), ("tag_finished", ["failed"]))
        self.assertTrue(self.window.sent[-1]["data"]["failed"].endswith("."))
        self.window.sent[:] = []
        self.assertEqual((self.call("look_again")["made"], self.state["busy"], len(self.tags())), (6, "", 6))
        self.go("find")
        self.assertEqual(self.state["error"], "")


class CertainTests(ToolCase):
    """What Revit doesn't confirm, or does along with something else."""

    def unconfirmed(self):
        """Revit doesn't take back what it should, and says so."""
        db = sys.modules["pyrevit"].DB
        db.SubTransaction = type("Part", (db.SubTransaction,), {"RollBack": lambda part: "Error"})
        db.Transaction = type("Whole", (db.Transaction,), {"RollBack": lambda change: change._end("left") or "Error"})

    def test_take_back_that_is_not_taken_back(self):
        doc = support.project()
        self.start(doc, on=[ROOMS])
        self.tag()
        self.tags()[0].attached = [rt.Element(doc, "Somebody's note", "OST_TextNotes")]
        self.unconfirmed()
        reason = self.refused("take_back")
        self.assertIn("Revit did not confirm that it took everything back", reason)
        self.assertNotIn("still there", reason)
        self.assertEqual((len(self.tags()), self.call("look_again")["made"]), (0, 0), "it is looked at again")

    def test_a_tag_that_would_take_something_else_along(self):
        doc = support.project()
        doc.stuck.add(doc.chairs[0].Id.Value)
        self.start(doc, on=[FURNITURE])
        draw, notes, kinds = doc.Regenerate, [], ["OST_TextNotes"]

        def regenerate():
            draw()
            for tag in self.tags():
                if tag.element is doc.chairs[0] and not getattr(tag, "attached", ()):
                    notes.append(rt.Element(doc, "Somebody's note", kinds[0]))
                    tag.attached = [notes[-1]]
        doc.Regenerate = regenerate
        done = self.tag()
        self.assertEqual((done["views"][0]["status"], done["made"], self.tags()), ("failed", 0, []))
        self.assertIn("Revit would delete something else along with a tag that can't stay: ", done["views"][0]["why"])
        kinds[0] = None
        done = self.tag()
        self.assertEqual((done["status"], done["made"], len(self.tags())), ("partial", 5, 5), "a part of the tag has no category")

    def test_a_tag_that_fails_right_after_it_was_made(self):
        doc = support.project()
        self.start(doc, on=[ROOMS])
        self.rule(ROOMS, type=["Room Tag", "Name only"])
        self.addCleanup(setattr, rt.Tag, "ChangeTypeId", rt.Tag.ChangeTypeId)
        rt.Tag.ChangeTypeId = lambda tag, key: 1 / 0
        self.unconfirmed()
        done = self.tag()
        self.assertEqual((done["status"], done["made"], self.state["made"], len(self.tags())), ("unsure", 1, 1, 1))
        self.assertEqual(self.counts("to_tag")[ROOMS], (1,), "one has a tag now, if a strange one")

    def test_revit_answers_nothing_anymore(self):
        """Then nobody knows what is left, and it isn't called undone."""
        doc = support.project()
        doc.untaggable.add(doc.chairs[0].Id.Value)
        self.start(doc, on=[FURNITURE])
        self.unconfirmed()
        find = doc.GetElement

        def silent(key):
            if [each for each in doc.events if each.startswith("left")]:
                raise rt.Refusal("The document is damaged.")
            return find(key)
        doc.GetElement = silent
        done = self.tag()
        self.assertEqual((done["status"], done["views"][0]["status"]), ("unsure", "unsure"))
        self.assertIn("did not confirm", done["views"][0]["why"])


class RuleTests(ToolCase):
    def test_what_a_rule_can_be(self):
        self.start()
        self.rule(DOORS, offset=" 1 1/2\" ", position="NE", leader=True, turned=True)
        door = self.category(DOORS)
        self.assertEqual((door["offset"], door["position"], door["leader"], door["leader_why"], door["turned"], door["on"]), ('1 1/2"', "NE", True, "", True, False))
        self.rule(DOORS, position="C")
        self.assertEqual((self.category(DOORS)["leader"], "middle" in self.category(DOORS)["leader_why"], self.category(DOORS)["offset_why"]), (False, True, "In the middle it isn't used."))
        self.rule(DOORS, position="S")
        self.assertTrue(self.category(DOORS)["leader"], "it is as it was before")
        for changes, words in (({"offset": "a bit"}, "like 1/8"), ({"offset": "-1"}, "like 1/8"), ({"offset": "3"}, "at most 2\""), ({"offset": ""}, "like 1/8"), ({"offset": "1/0"}, "like 1/8"),
                               ({"position": "X"}, "no such choice"), ({"size": 1}, "no such choice"), ({"type": "Door"}, "no such tag type")):
            with self.subTest(changes=changes):
                self.assertIn(words, self.refused("set_rule", DOORS, changes))
        self.assertIn("no such category", self.refused("set_rule", "OST_Roofs", {"on": True}))
        self.rule(DOORS, on=True)
        self.rule(DOORS, type=["Door Tag", "Another"])
        self.assertEqual((self.category(DOORS)["on"], self.category(DOORS)["missing"], self.category(DOORS)["type"]), (False, "Door Tag: Another", None))
        self.assertIn("Choose a tag type for Doors first", self.refused("set_rule", DOORS, {"on": True}))

    def test_millimeters(self):
        self.start(support.project(metric=True))
        self.assertEqual((self.state["metric"], self.category(DOORS)["offset"]), (True, "3 mm"))
        self.rule(DOORS, offset="2,5 mm")
        self.assertEqual(self.category(DOORS)["offset"], "2.5 mm")
        self.assertIn("like 2.5 or 3 mm", self.refused("set_rule", DOORS, {"offset": "1/8"}))
        self.assertIn("at most 50 mm", self.refused("set_rule", DOORS, {"offset": "50.5"}))

    def test_presets(self):
        self.start(on=[ROOMS, DOORS])
        self.rule(DOORS, position="N", type=["Door Tag", "Door Tag"])
        self.call("set_scope", "view", linked=True)
        self.call("save_preset", "  Plans  ")
        self.assertEqual(self.state["presets"], ["Plans"])
        self.call("choose", [ROOMS, DOORS], False)
        self.call("choose", [FURNITURE], True)
        self.rule(DOORS, position="S")
        self.call("set_scope", "view", linked=False)
        self.call("save_preset", "Another")
        self.call("use_preset", "Plans")
        self.assertEqual([(each["host"], each["on"], each["position"]) for each in self.state["categories"][:3]], [(ROOMS, True, "C"), (DOORS, True, "N"), (FURNITURE, False, "E")])
        self.assertTrue(self.state["scope"]["linked"])
        self.assertEqual(self.state["notices"], ["Preset Plans is in use: Rooms and Doors are checked, linked models included."])
        self.call("use_preset", "Another")
        self.assertEqual(self.state["notices"], ["Preset Another is in use: Furniture is checked, linked models not included."])
        self.call("use_preset", "Plans")
        self.call("save_preset", "plans")
        self.assertEqual(self.state["presets"], ["Another", "plans"], "the same name replaces it")
        self.call("delete_preset", "Another")
        self.assertEqual(self.state["presets"], ["plans"])
        self.assertIn("no such preset", self.refused("use_preset", "Another"))
        self.assertIn("a name", self.refused("save_preset", "  "))
        longest = self.script.remembered.LONGEST
        kept = len(json.dumps({"version": 1, "settings": self.script.remembered.read("auto-tag")}, ensure_ascii=False).encode("utf-8"))
        self.script.remembered.LONGEST = kept + 40
        self.assertIn("no room for another preset", self.refused("save_preset", "Long"))
        self.assertEqual(self.call("look_again")["presets"], ["plans"])
        self.script.remembered.LONGEST = kept - 40
        self.window.control.close()
        self.assertEqual([(kept["last"], len(kept["presets"])) for kept in [self.script.remembered.read("auto-tag")]], [({}, 1)], "the presets are worth more than what was used last")
        self.script.remembered.LONGEST = longest
        for number in range(14):
            self.call("save_preset", f"Preset {number}")
        self.assertIn("room for 15", self.refused("save_preset", "One more"))

    def test_what_was_used_last_and_a_preset_from_another_project(self):
        doc = support.project()
        self.start(doc, on=[ROOMS, FURNITURE])
        self.rule(FURNITURE, type=["Furniture Tag", "Mark and description"], position="N")
        self.call("save_preset", "Mine")
        self.rule(ROOMS, position="W")
        self.window.control.close()
        self.assertEqual(self.script.remembered.read("auto-tag")["last"][ROOMS]["position"], "W")
        # The next project has no such type, and no room tag at all.
        for kind in (doc.kinds.described, doc.kinds.room, doc.kinds.room_name):
            doc.elements.pop(kind.Id.Value)
        self.window = self.script.AutoTagWindow(self.script.uidoc)
        self.bridge = importlib.import_module(layout.web_host_package(PROFILE.config.technical) + ".bridge").Bridge(self.window)
        self.state = self.call("init_data")
        self.go("find")
        furniture = self.category(FURNITURE)
        self.assertEqual((furniture["on"], furniture["position"], furniture["missing"]), (False, "N", "Furniture Tag: Mark and description"))
        self.assertFalse(self.state["primary"]["enabled"], "nothing runs with a type that nobody has chosen")
        self.rule(FURNITURE, type=["Furniture Tag", "Mark"])
        self.assertTrue(self.category(FURNITURE)["on"], "it was on, and has a type now")
        self.call("use_preset", "Mine")
        self.assertEqual(self.state["notices"], ["Preset Mine is in use: nothing is checked, linked models not included.",
                                                 "This project doesn't have the tag types of the preset for Furniture. Choose others for them."])
        self.assertFalse(self.category(FURNITURE)["on"])

    def test_all_are_checked_but_for_those_without_a_tag(self):
        self.start()
        self.call("choose", [each["host"] for each in self.state["categories"]], True)
        self.assertEqual([each["host"] for each in self.state["categories"] if each["on"]], [ROOMS, DOORS, FURNITURE, WALLS])
        self.assertFalse(self.window.control.rules[CASEWORK]["on"], "nor later, when a tag is loaded and nobody thinks of it")

    def test_a_damaged_file_is_nothing(self):
        doc = support.project()
        self.start(doc, find=False)
        for kept in ({"last": [1], "presets": {"a": 1}, "linked": "x"}, {"last": {DOORS: {"position": "Q"}, FURNITURE: {"offset": 9.5, "position": "N"}, WALLS: {"offset": True}, "OST_Roofs": {}, ROOMS: 5}, "presets": [3, {"name": 4}, {"name": "Good", "rules": {DOORS: {"on": True, "more": 1}}}]}):
            self.script.remembered.write("auto-tag", kept)
            window = self.script.AutoTagWindow(self.script.uidoc)
            self.assertIn(window.init_data()["presets"], ([], ["Good"]))
            self.assertEqual(window.control.rules, {})


class PreviewTests(ToolCase):
    def test_a_family_is_read_when_it_is_asked_for(self):
        doc = support.project()
        self.start(doc)
        before = self.call("preview", DOORS)
        self.assertEqual((before["state"], doc.copies), ("reading", []))
        self.assertEqual(before["tag"]["texts"][0]["text"], "Door Tag", "its name, meanwhile")
        after = self.call("preview", DOORS, read=True)
        self.assertEqual((after["state"], after["tag"]["texts"][0]["text"], after["scale"]), ("ready", "101A", "1/4\" = 1'-0\""))
        self.assertEqual((before["view"], after["view"]), ("Level 1", "Level 1"))
        self.assertTrue(after["tag"]["fills"][0]["masks"])
        self.assertTrue(all(copy.closed for copy in doc.copies))
        self.call("preview", DOORS, read=True)
        self.assertEqual(len(doc.copies), 1, "once is enough")

    def test_types_show_what_is_on_in_them(self):
        self.start()
        shape = self.call("preview", ROOMS, read=True)["tag"]
        self.assertEqual((len(shape["lines"]), len(shape["texts"])), (4, 2), "and no reference line")
        self.assertEqual(shape["texts"][0]["bold"], True)
        self.rule(ROOMS, type=["Room Tag", "Name only"])
        self.assertEqual(len(self.call("preview", ROOMS)["tag"]["lines"]), 0)

    def test_annotations_in_a_tag(self):
        doc = support.project()
        self.start(doc)
        plain = self.call("preview", FURNITURE, read=True)
        self.assertEqual((plain["state"], plain["missed"], len(plain["tag"]["lines"])), ("ready", [], 4))
        self.assertTrue(all(copy.closed for opened in doc.copies for copy in [opened, *opened.copies]))
        self.assertAlmostEqual(plain["tag"]["box"][2], 0.36, 2)

    def read(self, draw, names=("Mark",)):
        """What is drawn of a tag family like this one."""
        doc = support.project()
        family = rt.TagFamily(doc, "Trial Tag", draw)
        for name in names:
            rt.TagType(doc, "OST_DoorTags", family, name)
        self.start(doc)
        self.rule(DOORS, type=["Trial Tag", names[0]])
        found = self.call("preview", DOORS, read=True)
        self.assertEqual(found["state"], "ready", found["why"])
        return found

    def test_what_does_not_print_is_not_drawn(self):
        def draw(copy):
            rt.lines(copy, [(0, 0), (1, 0)])
            rt.lines(copy, [(0, 1), (1, 1)], style="OST_InvisibleLines")
            rt.lines(copy, [(0, 2), (1, 2)], category="OST_InvisibleLines")
            rt.lines(copy, [(0, 3), (1, 3)], category="OST_SketchLines")
            rt.lines(copy, [(0, 4), (1, 4)])[0].CurveElementType = "ReferenceLine"
            rt.lines(copy, [(0, 5), (1, 5)])[0].IsReferenceLine = True
            rt.FilledRegion(copy, [(0, 6), (1, 6), (1, 7)], when=lambda tag: False)
            region = rt.FilledRegion(copy, [(0, 8), (1, 8), (1, 9)])
            region.sketch.lines[0].LineStyle = rt.plain(GraphicsStyleCategory=rt.plain(Id=rt.Id("OST_InvisibleLines")))
        tag = self.read(draw)["tag"]
        self.assertEqual(len(tag["fills"]), 1)
        self.assertEqual(sorted(set([point[1] for line in tag["lines"] for point in line])), [0, 8, 9])
        self.assertEqual(len(tag["lines"]), 3, "a line, and two of the three sides of the region")

    def test_a_nested_annotation_has_the_values_that_it_has_in_the_tag(self):
        def symbol(own_types, kind="A", **more):
            """How many lines there are of a symbol, whose line shows when its parameter Shown is on."""
            def draw_symbol(copy):
                rt.parameter(copy, "Shown", 0)
                rt.parameter(copy, "Worked out", 1, formula=True)
                rt.lines(copy, [(0, 0), (1, 0)], when=lambda inner: inner.value("Shown") == 1)
                rt.lines(copy, [(0, 1), (1, 1)])
            family = rt.TagFamily(rt.Document("Elsewhere"), "Symbol", draw_symbol, types=own_types)

            def draw(copy):
                rt.lines(copy, [(0, 5), (1, 5)])
                rt.AnnotationSymbol(copy, family, kind, **{"values": {"Shown": 1, "Worked out": 7}, **more})
            found = self.read(draw)
            return len(found["tag"]["lines"]) - 1, found["missed"]
        self.assertEqual(symbol(["A", "B"]), (2, []))
        self.assertEqual(symbol(["A", "B"], values={"Shown": 0}), (1, []))
        self.assertEqual(symbol(["Only one"]), (2, []), "there is nothing to choose")
        self.assertEqual(symbol([]), (2, []), "it has its one type only in the tag")
        self.assertEqual(symbol(["B", "C"]), (0, ["Symbol"]), "nobody knows which")
        self.assertEqual(symbol(["A"], values={"Shown": rt.ElementId(5)}), (0, ["Symbol"]), "something of the tag's own family")

    def test_the_same_annotation_twice(self):
        """Revit doesn't open a family that is open, so there is one copy for both."""
        def draw_symbol(copy):
            rt.parameter(copy, "Shown", 0)
            rt.lines(copy, [(0, 0), (1, 0)], when=lambda inner: inner.value("Shown") == 1)
            rt.lines(copy, [(0, 1), (1, 1)])
        family = rt.TagFamily(rt.Document("Elsewhere"), "Symbol", draw_symbol, types=["A"])

        def draw(copy):
            rt.lines(copy, [(0, 5), (1, 5)])
            rt.AnnotationSymbol(copy, family, "A", values={"Shown": 1})
            rt.AnnotationSymbol(copy, family, "A", at=(3, 0), values={"Shown": 0})
        found = self.read(draw)
        self.assertEqual((len(found["tag"]["lines"]), found["missed"]), (4, []))

    def test_annotations_that_are_too_deep_or_do_not_lie_flat(self):
        elsewhere = rt.Document("Elsewhere")
        endless = rt.TagFamily(elsewhere, "Endless", None, types=["A"])

        def draw(copy):
            rt.lines(copy, [(0, 0), (1, 0)])
            rt.AnnotationSymbol(copy, endless, "A")
        endless.draw = draw
        found = self.read(draw)
        self.assertEqual((len(found["tag"]["lines"]), found["missed"]), (5, ["Endless"]))
        upright = rt.TagFamily(elsewhere, "Upright", lambda copy: rt.lines(copy, [(0, 0), (1, 0)]), types=["A"])

        def stand(copy):
            rt.lines(copy, [(0, 0), (1, 0)])
            rt.AnnotationSymbol(copy, upright, "A").way.BasisY = rt.XYZ(0, 0, 1)
        found = self.read(stand)
        self.assertEqual((len(found["tag"]["lines"]), found["missed"]), (1, ["Upright"]))

    def test_one_that_cannot_be_drawn_is_left_out(self):
        doc = support.project()
        pill = [family for family in doc.all() if isinstance(family, rt.TagFamily) and family._name == "Pill"][0]
        pill.draw = lambda copy: 1 / 0
        self.start(doc)
        found = self.call("preview", FURNITURE, read=True)
        self.assertEqual((found["state"], found["missed"], len(found["tag"]["texts"])), ("ready", ["Pill"], 1))

    def test_a_family_that_somebody_has_open_can_be_tried_again(self):
        doc = support.project()
        doc.open_family = "Furniture Tag"
        self.start(doc)
        found = self.call("preview", FURNITURE, read=True)
        self.assertEqual((found["state"], found["why"]), ("broken", "This tag can't be drawn here: This family is being edited."))
        self.assertEqual(self.call("preview", FURNITURE)["state"], "broken")
        doc.open_family = None
        self.assertEqual(self.call("preview", FURNITURE, read=True)["state"], "ready")

    def test_where_the_tag_is_drawn(self):
        self.start()
        self.call("preview", DOORS, read=True)
        self.rule(DOORS, position="N", offset="1/4", leader=True)
        scene, shape = [self.call("preview", DOORS)[name] for name in ("scene", "tag")]
        self.assertAlmostEqual(scene["head"][1] + shape["box"][1], 0.25 * 12 / 48 + 0.25, 4, "the element ends 3 inches up, and the tag starts a quarter of an inch further, on paper")
        self.assertEqual((scene["leader"][0], scene["leader"][1], scene["from"], scene["to"]), ([0, 0.0625], [0, 0.3125], [0, 0.0625], [0, 0.3125]))
        self.rule(DOORS, turned=True)
        turned = self.call("preview", DOORS)["tag"]["box"]
        self.assertAlmostEqual(turned[2] - turned[0], shape["box"][3] - shape["box"][1])
        for room, inside in (("rectangle", [0, 0]), ("l", [-7 / 4, 2 / 4]), ("u", [-7 / 4, 2 / 4]), ("no such", [0, 0])):
            self.assertEqual(self.call("preview", ROOMS, room)["scene"]["head"], inside)
        # A leader of a room's tag goes to where the tag was made, because it has to end in the room.
        self.rule(ROOMS, position="E")
        for room, inside in (("rectangle", [0, 0]), ("l", [-7 / 4, 2 / 4])):
            leader = self.call("preview", ROOMS, room)["scene"]["leader"]
            self.assertEqual((leader[0], leader[1][0]), (inside, 2.5))
        self.rule(DOORS, position="E", offset="0")
        self.assertIsNone(self.call("preview", DOORS)["scene"]["leader"], "there is no room for one")
        nothing = self.call("preview", CASEWORK)
        self.assertEqual((nothing["state"], "no tag for Casework" in nothing["why"]), ("none", True))


class WindowTests(ToolCase):
    def test_what_the_window_needs(self):
        said = []
        with support.loaded(PROFILE, support.project(), said) as script:
            sys.modules["pyrevit"].revit.doc = None
            script.main()
            self.assertEqual(said, ["Open a project first. This tool tags the views of a project, not of a family."])
            self.assertIn("Annotation", support.TOOL.panel)

    def test_a_page_error_is_logged(self):
        self.start(find=False)
        self.call("client_error", "It broke", "at tool.js:1")
        self.assertIn("Auto Tag client error: It broke", self.script.said)


if __name__ == "__main__":
    unittest.main()
