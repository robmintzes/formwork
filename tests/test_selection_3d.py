# SPDX-License-Identifier: MIT
"""3D by Selection: the generated Python, on a stand-in for Revit."""

from __future__ import annotations

import json
import math
import types
import unittest
from unittest import mock

from tests.support import revit_3d, selection_3d
from tests.support.revit_selection import Area, AssemblyInstance, Canceled, Datum, Group, Reference, Room, Thing, project
from tests.test_tool_ports import profile


class SelectionCase(unittest.TestCase):
    old = False

    def setUp(self) -> None:
        self.doc, self.alerts, self.does = project(self.old), [], lambda window: None
        context = selection_3d.loaded(profile("bimxbert"), self.doc, self.alerts, lambda window: self.does(window))
        self.script = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.uidoc, self.selection, self.rules = self.doc.uidoc, self.doc.uidoc.Selection, self.script.rules

    def select(self, *elements) -> None:
        self.selection.selected = [Reference(*each) if isinstance(each, tuple) else Reference(each) for each in elements]

    def window(self, *elements):
        picked = self.script.reader.Picked(self.doc)
        picked.add([Reference(*each) if isinstance(each, tuple) else Reference(each) for each in elements])
        return self.script.SelectionWindow(self.uidoc, picked)

    def look(self, *elements):
        return self.window(*elements).picked.look()

    def assertBox(self, found, low, high) -> None:
        for one, other in zip(found[0] + found[1], tuple(low) + tuple(high)):
            self.assertAlmostEqual(one, other, 6)


class RulesTests(SelectionCase):
    def item(self, name="", number="", category="", link="", room=False) -> dict:
        return {"room": room, "number": number, "name": name, "category": category, "link": link}

    def room(self, number, name, link="") -> dict:
        return self.item(name, number, "Rooms", link, True)

    def test_the_box_grows_and_is_nowhere_flat(self) -> None:
        self.assertEqual(self.rules.grown(((0, 0, 0), (4, 5, 6)), 2.0), ((-2, -2, -2), (6, 7, 8)))
        self.assertEqual(self.rules.grown(((0, 0, 1), (4, 0.1, 1)), 0.0), ((0, -0.075, 0.875), (4, 0.175, 1.125)))
        self.assertIsNone(self.rules.around([]))

    def test_what_a_length_can_be(self) -> None:
        self.assertEqual([self.rules.is_offset(feet) for feet in (0.0, 2.5, -0.1, float("nan"), float("inf"), None)], [True, True, False, False, False, False])

    def test_what_was_picked_in_a_few_words(self) -> None:
        chair = self.item("Chair", category="Furniture")
        for items, words in (([chair], "Furniture: Chair"), ([self.item(category="Furniture")], "Furniture"), ([self.item()], "One element"), ([dict(chair, link="Base")], "Furniture: Chair in Base"),
                             ([self.room("101", "Lobby")], "Room 101 Lobby"), ([self.room("101", "Lobby")] * 2, "2 rooms"), ([chair, self.room("101", "Lobby")], "2 elements"),
                             ([dict(chair, link="Base")] * 3, "3 elements in Base"), ([chair, dict(chair, link="Base")], "2 elements, 1 of them in Base"),
                             ([dict(chair, link="Base"), dict(chair, link="Site")], "2 elements in linked models"), ([chair, dict(chair, link="Base"), dict(chair, link="Site")], "3 elements, 2 of them in linked models")):
            self.assertEqual(self.rules.what(items), words)
        self.assertEqual([self.rules.left_out(number) for number in (0, 1, 3)], ["", "One more has no shape in 3D, so it is left out.", "3 more have no shape in 3D, so they are left out."])

    def test_a_name_to_begin_with(self) -> None:
        lobby, office, pump = self.room("101", "Lobby"), self.room("102", "102 Office"), self.room("B1", "Pump: Room")
        for items, taken, name in (([lobby], (), "3D - 101 Lobby"), ([lobby], ("3d - 101 lobby", "3d - 101 lobby (2)"), "3D - 101 Lobby (3)"), ([lobby, office], (), "3D - 101 Lobby & 102 Office"),
                                   ([lobby, office, pump], (), "3D - 101 Lobby + 2 Rooms"), ([pump], (), "3D - B1 Pump Room"), ([self.room("", "")], (), "3D - Room"), ([self.room("7", "")], (), "3D - 7"),
                                   ([lobby, self.room("102", "x" * 40)], (), "3D - 101 Lobby + 1 Room"), ([lobby, self.item("Chair")], ("3d - kim - 01",), "3D - Kim - 02")):
            self.assertEqual(self.rules.suggested(items, "Kim", set(taken)), name)
        self.assertEqual(self.rules.suggested([self.item()], " [:] ", set()), "3D - Selection - 01")

    def test_what_is_wrong_with_a_name(self) -> None:
        for name, why in (("", "Enter a name"), ("a:b", "can't have any of these"), ("LOBBY", "There is a view with this name already"), ("New", "^$")):
            self.assertRegex(self.rules.problem_of_name(name, {"lobby"}, lambda name: ":" not in name), why)

    def test_places_have_a_type_only_where_it_matters(self) -> None:
        def view(key, path, kind):
            return {"id": key, "path": path, "type": kind, "type_name": "Type {}".format(kind)}
        found = self.rules.places([view(1, ["B", "x"], 1), view(2, ["A"], 1), view(3, ["A"], 2), view(4, ["A"], 2), view(5, [], 1)])
        self.assertEqual([(place["name"], place["view"], place["type"], place["of"]) for place in found], [("A (Type 1)", 2, 1, 1), ("A (Type 2)", 3, 2, 2), ("B / x", 1, 1, 1), ("Type 1", 5, 1, 1)])
        self.assertEqual((self.rules.first_place(found, "B\nx\nType 1"), self.rules.first_place(found, "gone"), self.rules.first_place([], "gone")), ("B\nx\nType 1", "A\nType 2", ""))

    def test_folders_with_a_slash_in_their_names(self) -> None:
        views = [{"id": number, "path": path, "type": 1, "type_name": "3D View"} for number, path in enumerate((["A / B", "C"], ["A", "B / C"]))]
        found = self.rules.places(views)
        self.assertEqual(([place["name"] for place in found], len({place["key"] for place in found}), {place["view"] for place in found}), (['"A / B" / C', 'A / "B / C"'], 2, {0, 1}))

    def test_what_is_remembered(self) -> None:
        kept = self.rules.with_kept({}, "a", "one", 2.5, lambda settings: True)
        kept = self.rules.with_kept(json.loads(json.dumps(kept)), "b", "two", 3, lambda settings: True)
        kept = self.rules.with_kept(kept, "", "three", 3, lambda settings: True)
        self.assertEqual(self.rules.with_kept(kept, "a", "one", 3, lambda settings: True)["projects"], [["b", "two"], ["a", "one"]])
        self.assertEqual([self.rules.kept_for(kept, key) for key in "abc"], [("one", 3.0), ("two", 3.0), ("", 3.0)])
        self.assertEqual(self.rules.with_kept(kept, "a", "four", 1, lambda settings: len(settings["projects"]) < 2)["projects"], [["a", "four"]])
        for damaged in ({"projects": 5, "offset": "x"}, {"projects": [["a"], ["a", 5], "ab"], "offset": True}, {"offset": -1}, {"offset": float("nan")}):
            self.assertEqual(self.rules.kept_for(damaged, "a"), ("", None))
        for number in range(300):
            kept = self.rules.with_kept(kept, str(number), "x", 1, lambda settings: True)
        self.assertEqual((len(kept["projects"]), kept["projects"][-1]), (200, ["299", "x"]))


class ReadingTests(SelectionCase):
    def test_the_box_around_elements(self) -> None:
        items, around, without = self.look(self.doc.chair, self.doc.desk, self.doc.chair)
        self.assertBox(around, (10, 10, 0), (20, 13, 3))
        self.assertEqual(([item["name"] for item in items], without), (["Chair", "Desk"], 0))

    def test_a_box_that_is_turned_itself(self) -> None:
        self.doc.chair.box.Transform = self.script.reader.DB.Transform.Identity
        self.doc.chair.box.Transform.Origin = self.doc.chair.box.Min
        self.assertBox(self.look(self.doc.chair)[1], (20, 20, 0), (22, 22, 3))

    def test_what_has_no_shape_is_counted(self) -> None:
        self.doc.broken = "Desk"
        items, around, without = self.look(self.doc.rug, self.doc.ghost, self.doc.desk, self.doc.nowhere)
        self.assertEqual((len(items), without), (1, 3))
        self.assertBox(around, (0, 0, 0), (8, 5, 0))

    def test_what_nobody_means_is_left_out(self) -> None:
        items, _, without = self.look(self.doc.chair, self.doc.grid, self.doc.tag, self.doc.link, (self.doc.link, Datum(self.doc.source, "Grids", "B", (-900, 0, 0), (900, 0, 0))))
        self.assertEqual((len(items), without), (1, 0), "a grid would make the box as large as the building")
        self.doc.chair.Category = None
        self.assertEqual(self.look(self.doc.chair)[0][0]["category"], "")

    def test_groups_and_assemblies(self) -> None:
        inner = Group(self.doc, "Table with chairs", [self.doc.chair, self.doc.tag, self.doc.grid])
        for kind in (Group, AssemblyInstance):
            outer = kind(self.doc, "Lounge", [inner, self.doc.desk], low=(-900, -900, -900), high=(900, 900, 900))
            items, around, without = self.look(outer)
            self.assertBox(around, (10, 10, 0), (20, 13, 3))
            self.assertEqual((items[0]["name"], len(items), without), ("Lounge", 1, 0))
        empty = Group(self.doc, "Notes", [self.doc.tag], low=(1, 1, 1), high=(2, 2, 2))
        self.assertBox(self.look(empty)[1], (1, 1, 1), (2, 2, 2))

    def test_areas_and_spaces(self) -> None:
        self.assertEqual(self.look(Area(self.doc, "Areas", "Tenant", (0, 0, 0), (9, 9, 0))), ([], None, 0))
        space = Room(self.doc, "7", "Plant", [(0, 0), (4, 0), (4, 4)])
        space.Category = types.SimpleNamespace(Name="Spaces", CategoryType="Model")
        with mock.patch.object(self.script.reader.DB, "Architecture", types.SimpleNamespace(Room=Area)):
            items, around, _ = self.look(space)
        self.assertBox(around, (0, 0, 0), (4, 4, 10))
        self.assertEqual((items[0]["room"], self.rules.what(items)), (False, "Spaces: Plant 7"))

    def test_what_nobody_can_look_up_is_counted(self) -> None:
        nested = Thing(self.doc, "Furniture", "In a link of the link", (0, 0, 0), (1, 1, 1))
        items, _, without = self.look(self.doc.chair, (self.doc.link, nested))
        self.assertEqual((len(items), without), (1, 1))

    def test_a_room_reaches_as_high_as_it_does(self) -> None:
        items, around, _ = self.look(self.doc.lobby)
        self.assertBox(around, (0, 0, -0.5), (30, 20, 14))
        self.assertEqual((items[0]["number"], items[0]["name"], items[0]["room"]), ("101", "Lobby", True))
        self.assertBox(self.look(self.doc.office)[1], (30, 0, 0), (40, 20, 10))
        flat = Room(self.doc, "9", "Flat", [(0, 0), (4, 0), (4, 4)], low=12.0, high=12.0)
        flat.BaseOffset = 1.0
        self.assertBox(self.look(flat)[1], (0, 0, 13), (4, 4, 23))
        flat.UnboundedHeight = 8.0
        self.assertBox(self.look(flat)[1], (0, 0, 13), (4, 4, 21))
        flat.box = flat.Level = None
        self.assertBox(self.look(flat)[1], (0, 0, 1), (4, 4, 9))

    def test_a_room_under_a_slanted_wall(self) -> None:
        self.doc.lobby.shell = (0.0, 14.0, 3.0)
        self.assertBox(self.look(self.doc.lobby)[1], (-3, 0, 0), (30, 20, 14))

    def test_a_room_that_isnt_enclosed(self) -> None:
        self.doc.office.Area = 0.0
        self.assertEqual(self.look(self.doc.office)[1:], (None, 1), "Revit gives the edges of another room in the same place")

    def test_things_in_a_link_are_where_the_link_is(self) -> None:
        cos, sin = math.cos(math.radians(30)), math.sin(math.radians(30))
        items, around, _ = self.look((self.doc.link, self.doc.source.wall))
        self.assertBox(around, (100 - sin, 50, 5), (100 + 20 * cos, 50 + 20 * sin + cos, 17))
        self.assertEqual((items[0]["link"], items[0]["name"]), ("Base Building", "Core"))
        self.assertBox(self.look((self.doc.link, self.doc.source.room))[1], (100 - 10 * sin, 50, 5), (100 + 10 * cos, 50 + 10 * cos + 10 * sin, 15))

    def test_things_that_are_gone(self) -> None:
        window = self.window(self.doc.chair, (self.doc.link, self.doc.source.wall), self.doc.desk)
        del self.doc.elements[self.doc.desk.Id.Value]
        self.doc.link.source = None
        self.assertEqual([item["name"] for item in window.picked.look()[0]], ["Chair"])

    def test_where_the_projects_3d_views_are(self) -> None:
        found = self.script.reader.places_of(self.doc)
        self.assertEqual([place["name"] for place in found], ["02-Presentation / 02-Presentation 3D / Presentation 3D", "03-Coordination / 03-Coordination 3D / 02 - 3D View Coordination", "03-Coordination / ??? / 3D View", "??? / ??? / 3D View"])
        self.doc.sorted_by = []
        self.assertEqual([place["name"] for place in self.script.reader.places_of(self.doc)], ["02 - 3D View Coordination", "3D View", "Presentation 3D"])
        with mock.patch.object(revit_3d.BrowserOrganization, "GetCurrentBrowserOrganizationForViews", staticmethod(lambda doc: None)):
            self.assertTrue(all(place["view"] for place in self.script.reader.places_of(self.doc)))
        self.doc.views()[0].IsAssemblyView = True
        self.assertEqual(len(self.script.reader.places_of(self.doc)), 3, "a view that the browser says nothing about is no example")
        for view in self.doc.views()[1:]:
            del self.doc.elements[view.Id.Value]
        self.doc.views()[0].IsAssemblyView = False
        self.doc.views()[0].type_id = next(each for each in self.doc.all() if isinstance(each, revit_3d.ViewFamilyType) and each.ViewFamily == "FloorPlan").Id
        self.doc.template.type_id = self.doc.types[0].Id            # a template is no example either
        self.assertEqual([(place["name"], place["view"]) for place in self.script.reader.places_of(self.doc)], [("02 - 3D View Coordination", None), ("3D View", None), ("Presentation 3D", None)])


    def test_a_browser_with_a_filter(self) -> None:
        self.doc.leaves_out = lambda view: not view.texts.get("View Category", "").startswith("02")
        self.assertEqual([place["name"] for place in self.script.reader.places_of(self.doc)], ["02-Presentation / 02-Presentation 3D / Presentation 3D"])
        self.doc.leaves_out = lambda view: True
        self.assertEqual(len(self.script.reader.places_of(self.doc)), 4, "better one that is left out than none")


class WindowTests(SelectionCase):
    def make(self, window=None, **choices) -> dict:
        window = window or self.window(self.doc.chair)
        data = window.init_data()
        return window.execute(**{"name": data["name"], "offset": data["offset"], "place": data["place"], **choices})

    def place(self, start: str) -> str:
        return next(place["key"] for place in self.script.reader.places_of(self.doc) if place["name"].startswith(start))

    def test_what_the_page_starts_with(self) -> None:
        data = self.window(self.doc.chair, self.doc.ghost).init_data()
        self.assertEqual({key: data[key] for key in ("what", "left_out", "name", "offset", "links")},
                         {"what": "Furniture: Chair", "left_out": "One more has no shape in 3D, so it is left out.", "name": "3D - Kim - 01", "offset": "2'-0\"", "links": True})
        self.assertTrue(data["folders"])
        self.assertEqual(data["place"], self.place("03-Coordination / 03"), "where most of them are")
        self.assertEqual({key for place in data["places"] for key in place}, {"key", "name"})
        json.dumps(data)

    def test_a_view_is_made(self) -> None:
        window = self.window(self.doc.chair)
        self.assertEqual(self.make(window, name=" Chair in 3D ", offset="1' 6\""), {"made": "Chair in 3D"})
        view = window.view
        self.assertEqual((view.box.Min.X, view.box.Min.Z, view.box.Max.Y), (8.5, -1.5, 13.5))
        self.assertTrue(view.IsSectionBoxActive)
        self.assertEqual((view.type_id, view.texts), (self.doc.types[1].Id, {"View Category": "03-Coordination", "View SubCategory": "03-Coordination 3D"}))
        self.assertEqual((view.ViewTemplateId.Value, window.notes, self.doc.events[-1]), (-1, [], "commit 3D by Selection"))
        with self.assertRaisesRegex(ValueError, "made already"):
            window.execute("Another", "1'", "")

    def test_a_view_without_its_box_is_no_result(self) -> None:
        for wrong in (lambda view, box: None, lambda view, box: (setattr(view, "box", box), setattr(view, "_is_active", False)), lambda view, box: setattr(view, "box", types.SimpleNamespace(Transform=box.Transform, Min=box.Min, Max=box.Max * 2.0))):
            window, before = self.window(self.doc.chair), set(self.doc.elements)
            with mock.patch.object(revit_3d.View3D, "SetSectionBox", wrong):
                self.assertEqual(self.make(window), {"made": "", "why": "Revit didn't give the view its section box."})
            self.assertEqual(set(self.doc.elements), before)
        real = revit_3d.View3D.GetSectionBox

        def turned(view):
            box, frame = real(view), revit_3d.revit_curves.revit_families.Transform()
            frame.Origin = box.Min
            return types.SimpleNamespace(Transform=frame, Min=box.Min - box.Min, Max=box.Max - box.Min)
        with mock.patch.object(revit_3d.View3D, "GetSectionBox", turned):
            self.assertEqual(self.make(self.window(self.doc.chair))["made"], "3D - Kim - 01", "Revit may give it from another origin")

        def on_its_corner(view):
            """It reaches as far on each axis, and cuts off all corners."""
            box, half = real(view), 0.5
            middle, across, along = (box.Min + box.Max) * half, (box.Max.X - box.Min.X) * half, (box.Max.Y - box.Min.Y) * half
            frame = revit_3d.revit_curves.revit_families.Transform(middle, revit_3d.XYZ(across, along, 0) * half, revit_3d.XYZ(-across, along, 0) * half)
            return types.SimpleNamespace(Transform=frame, Min=revit_3d.XYZ(-1, -1, box.Min.Z - middle.Z), Max=revit_3d.XYZ(1, 1, box.Max.Z - middle.Z))
        with mock.patch.object(revit_3d.View3D, "GetSectionBox", on_its_corner):
            self.assertEqual(self.make(self.window(self.doc.chair))["why"], "Revit didn't give the view its section box.")

    def test_a_browser_that_is_sorted_by_the_template(self) -> None:
        """What puts the view into its folder must not bring the template back, not even for a moment."""
        key = revit_3d.ElementId(revit_3d.VIEW_TEMPLATE)
        real = self.script.writer._parameter

        def parameter(view, wanted):
            if wanted != key:
                return real(view, wanted)
            return types.SimpleNamespace(StorageType="ElementId", IsReadOnly=False, AsElementId=lambda: view.ViewTemplateId, Set=lambda value: self.fail("It would leave its settings."), Definition=types.SimpleNamespace(Name="View Template"))
        for view in self.doc.views():
            view._template = self.doc.template.Id
        folders = revit_3d.BrowserOrganization.GetFolderItems
        with mock.patch.object(self.script.writer, "_parameter", parameter), mock.patch.object(
                revit_3d.BrowserOrganization, "GetFolderItems", lambda browser, view: folders(browser, view) + [types.SimpleNamespace(ElementId=key, Name=str(browser.Document.GetElement(view).ViewTemplateId.Value))]):
            window = self.window(self.doc.chair)
            self.make(window)
        self.assertEqual((window.view.ViewTemplateId.Value, window.notes), (-1, ["Revit shows it in another folder of the Project Browser than Clash - Level 1."]))

    def test_a_number_that_the_others_dont_have(self) -> None:
        """A text can be made empty, and nothing else can."""
        given = []
        own = types.SimpleNamespace(StorageType="Integer", IsReadOnly=False, AsInteger=lambda: 5, Set=given.append, Definition=types.SimpleNamespace(Name="Order"))
        theirs = types.SimpleNamespace(StorageType="Integer", AsInteger=lambda: None)
        view, other = object(), object()
        with mock.patch.object(self.script.reader, "folders_of", lambda doc, view: [(revit_3d.ElementId(1), "x")]), mock.patch.object(self.script.writer, "_parameter", lambda which, key: theirs if which is other else own):
            self.script.writer._put_beside(self.doc, view, other)
            self.assertEqual(given, [])
            own.StorageType, own.AsString = "String", lambda: "a"
            self.script.writer._put_beside(self.doc, view, other)
        self.assertEqual(given, [""])

    def test_revit_refuses_the_view(self) -> None:
        with mock.patch.object(revit_3d.View3D, "SetSectionBox", mock.Mock(side_effect=revit_3d.Refusal("The box is too large."))):
            self.assertEqual(self.make(self.window(self.doc.chair)), {"made": "", "why": "Revit didn't make the view: The box is too large."})

    def test_a_browser_that_is_sorted_by_the_sheet(self) -> None:
        """Since Revit 2026, a folder can go by a parameter of the sheet that a view is on. That is nothing to give to a view."""
        self.doc.paths, self.doc.of_sheets = True, [self.doc.sorted_by[1]]
        window = self.window(self.doc.chair)
        self.make(window)
        self.assertEqual((window.view.texts, len(window.notes)), ({"View Category": "03-Coordination", "View SubCategory": "03-Working"}, 1), "that is what its type gave it")

    def test_a_browser_that_leaves_the_new_view_out(self) -> None:
        self.doc.leaves_out = lambda view: view._name.startswith("3D - ")
        window = self.window(self.doc.chair)
        self.make(window)
        self.assertEqual(window.notes, ["The Project Browser has a filter that leaves this view out."])

    def test_a_browser_that_doesnt_know_the_new_view(self) -> None:
        for name in ("GetFolderItems", "AreFiltersSatisfied"):
            real = getattr(revit_3d.BrowserOrganization, name)

            def refuse(browser, key, real=real):
                if browser.Document.GetElement(key)._name.startswith("3D - "):
                    raise revit_3d.BadArgument("elementId is not a valid Element identifier.")
                return real(browser, key)
            window = self.window(self.doc.chair)
            with mock.patch.object(revit_3d.BrowserOrganization, name, refuse):
                self.assertRegex(self.make(window)["made"], "^3D - Kim")
            self.assertEqual(window.notes, [])

    def test_something_that_goes_while_the_window_is_open(self) -> None:
        window = self.window(self.doc.chair, self.doc.desk)
        data = window.init_data()
        del self.doc.elements[self.doc.desk.Id.Value]
        self.assertEqual(window.execute(data["name"], data["offset"], data["place"]), {"made": "", "why": "Some of what you selected is no longer there. Look at what is left."})
        self.assertEqual(window.init_data()["what"], "Furniture: Chair")
        self.assertEqual(window.execute(data["name"], data["offset"], data["place"])["made"], "3D - Kim - 01")

    def test_a_folder_that_goes_by_the_first_letters(self) -> None:
        """The browser says "03", and the parameter has to say what the others say."""
        real = revit_3d.BrowserOrganization.GetFolderItems
        with mock.patch.object(revit_3d.BrowserOrganization, "GetFolderItems", lambda browser, key: [types.SimpleNamespace(ElementId=each.ElementId, Name=each.Name[:2]) for each in real(browser, key)]):
            window = self.window(self.doc.chair)
            self.make(window, place=self.place("03 / 03 / 02"))
        self.assertEqual((window.view.texts["View Category"], window.notes), ("03-Coordination", []))

    def test_a_folder_that_goes_by_a_number(self) -> None:
        order = next(each for each in self.doc.all() if isinstance(each, revit_3d.ParameterElement) and not each.is_text)
        self.doc.sorted_by = [order]
        for number, view in enumerate(self.doc.views()):
            view.texts = {"View Order": number + 1}
        real = revit_3d.BrowserOrganization.GetFolderItems
        with mock.patch.object(revit_3d.BrowserOrganization, "GetFolderItems", lambda browser, key: [types.SimpleNamespace(ElementId=each.ElementId, Name=str(each.Name)) for each in real(browser, key)]):
            window = self.window(self.doc.chair)
            self.make(window, place=self.place("3"))
        self.assertEqual((window.view.texts["View Order"], window.notes), (3, []))

    def test_a_folder_that_revit_doesnt_keep(self) -> None:
        self.doc.forgets = ("View SubCategory",)
        window = self.window(self.doc.chair)
        self.assertEqual(self.make(window)["made"], "3D - Kim - 01")
        self.assertEqual(window.notes, ["Revit shows it in another folder of the Project Browser than Clash - Level 1."])
        self.doc.forgets, self.doc.read_only = (), ("View Category",)
        window = self.window(self.doc.chair)
        self.make(window)
        self.assertEqual(len(window.notes), 1)

    def test_what_revit_warns_of_is_said(self) -> None:
        self.doc.failures = [("3D by Selection", ("Warning", "The view is empty."))]
        window = self.window(self.doc.chair)
        self.make(window)
        self.assertEqual(window.notes, ["Revit: The view is empty."])

    def test_a_template_of_the_type_has_no_say(self) -> None:
        self.doc.types[1].DefaultTemplateId = self.doc.template.Id
        window = self.window(self.doc.chair)
        self.make(window)
        self.assertEqual((window.view.ViewTemplateId.Value, window.view.texts["View SubCategory"]), (-1, "03-Coordination 3D"))

    def test_the_first_3d_view_of_a_project(self) -> None:
        for view in self.doc.views():
            del self.doc.elements[view.Id.Value]
        window = self.window(self.doc.chair)
        self.assertFalse(window.init_data()["folders"])
        self.make(window, place=self.place("3D View"))
        self.assertEqual((window.view.type_id, window.view.texts, window.notes), (self.doc.types[0].Id, {}, []))

    def test_what_is_wrong_is_said_and_nothing_is_made(self) -> None:
        window = self.window(self.doc.chair)
        self.assertEqual(window.check("Lobby", "0"), {"name": "There is a view with this name already.", "offset": ""})
        self.assertEqual(window.check("", "two"), {"name": "Enter a name for the view.", "offset": "Enter a length of 0 or more, such as 2'-0\"."})
        self.assertRegex(window.check("x", "-1'")["offset"], "^Enter a length")
        before = len(self.doc.elements)
        for choices, why in (({"name": "a:b"}, "can't have any"), ({"offset": ""}, "Enter a length"), ({"place": "gone"}, "no such place")):
            answer = self.make(window, **choices)
            self.assertEqual(answer["made"], "")
            self.assertRegex(answer["why"], why)
        self.doc.refuses = {"Bad": "The name is no good."}
        self.assertEqual(self.make(window, name="Bad"), {"made": "", "why": "Revit doesn't take the name Bad: The name is no good."})
        del self.doc.elements[self.doc.chair.Id.Value]
        self.assertRegex(self.make(window, name="x")["why"], "no longer in the project")
        self.assertEqual((len(self.doc.elements), window.view), (before - 1, None))

    def test_more_can_be_added(self) -> None:
        window = self.window(self.doc.lobby)
        self.assertEqual(window.init_data()["name"], "3D - 101 Lobby")
        self.selection.picks = [[Reference(self.doc.link, self.doc.source.wall), Reference(self.doc.link, Datum(self.doc.source, "Grids", "B", (0, 0, 0), (9, 9, 9)))], Canceled(), [Reference(self.doc.ghost), Reference(self.doc.grid)], []]
        self.assertEqual(window.add(True), {"picked": True, "what": "2 elements, 1 of them in Base Building", "left_out": "", "name": "3D - Kim - 01"})
        self.assertEqual((window.add(True), len(self.selection.asked)), ({"picked": False}, 2), "Esc goes back to the window")
        self.assertEqual(window.add()["left_out"], "One more has no shape in 3D, so it is left out.")
        self.assertEqual((window.add(), window.hidden, len(self.selection.refused)), ({"picked": False}, 4, 2))
        self.assertEqual({hint for _, hint in self.script.steps}, {"Esc to cancel"})
        self.selection.picks = [self.script.InvalidOperationException("no")]
        with self.assertRaisesRegex(ValueError, "Nothing can be picked in this view"):
            window.add()

    def test_the_place_and_the_offset_are_remembered(self) -> None:
        self.make(offset="3'", place=self.place("02"))
        data = self.window(self.doc.chair).init_data()
        self.assertEqual((data["offset"], data["place"]), ("3'-0\"", self.place("02")))
        self.doc.PathName = "C:\\Jobs\\Other.rvt"
        del self.doc.elements[self.doc.views()[-1].Id.Value]
        data = self.window(self.doc.chair).init_data()
        self.assertEqual((data["offset"], data["place"]), ("3'-0\"", self.place("03-Coordination / 03")))

    def test_a_metric_project(self) -> None:
        with mock.patch.object(type(self.doc), "DisplayUnitSystem", "METRIC"):
            self.assertEqual(self.window(self.doc.chair).init_data()["offset"], "600 mm")

    def test_a_project_that_was_closed(self) -> None:
        window = self.window(self.doc.chair)
        self.doc.IsValidObject = False
        for call in (window.init_data, window.check, window.add, window.execute):
            with self.assertRaisesRegex(ValueError, "Close this window, too"):
                call()

    def test_errors_of_the_page_are_logged(self) -> None:
        self.window(self.doc.chair).client_error("oh", "line 5")
        self.assertEqual(self.script.logged[-2:], ["3D by Selection client error: oh", "3D by Selection client stack: line 5"])


class CommandTests(SelectionCase):
    def create(self, window) -> None:
        data = window.init_data()
        window.execute(data["name"], data["offset"], data["place"])

    def test_what_is_selected_is_taken(self) -> None:
        self.does = self.create
        self.select(self.doc.chair, (self.doc.link, self.doc.source.wall))
        self.script.main()
        view = self.script.windows[0].view
        self.assertEqual((self.selection.asked, self.uidoc.opened, self.uidoc.zoomed, self.alerts), ([], [view], [view], []))
        self.assertEqual(len(self.script.windows[0].picked.keys), 2)

    def test_or_the_user_picks(self) -> None:
        self.select(self.doc.grid)
        self.selection.picks = [[Reference(self.doc.chair), Reference(self.doc.tag), Reference(self.doc.link)]]
        self.script.main()
        self.assertEqual(([each.ElementId for each in self.selection.refused], len(self.script.windows)), ([self.doc.tag.Id, self.doc.link.Id], 1))
        self.assertEqual((self.script.steps, self.uidoc.opened), ([("Select what the 3D view should show", "Esc to pick in a linked model")], []), "and closing the window makes nothing")

    def test_esc_goes_on_to_the_links(self) -> None:
        self.selection.picks = [Canceled(), [Reference(self.doc.link, self.doc.source.wall)]]
        self.script.main()
        self.assertEqual([kind for kind, _ in self.selection.asked], ["Element", "LinkedElement"])
        self.assertEqual(self.script.steps[1], ("Select what the 3D view should show, in a linked model", "Esc to cancel"))
        self.assertEqual(len(self.script.windows), 1)
        self.selection.picks = [Canceled(), Canceled()]
        self.script.main()
        self.assertEqual((len(self.script.windows), self.alerts), (1, []))
        self.doc.link.source, self.selection.picks = None, [Canceled()]
        self.script.main()
        self.assertEqual((len(self.script.windows), self.script.steps[-1][1]), (1, "Esc to cancel"))

    def test_a_link_that_is_unloaded_meanwhile(self) -> None:
        there, wall = self.script.InLinks(self.doc), Reference(self.doc.link, self.doc.source.wall)
        self.assertTrue(there.AllowReference(wall, None))
        self.doc.link.source = None
        self.assertFalse(there.AllowReference(wall, None))

    def test_nothing_that_could_be_shown(self) -> None:
        self.selection.picks = [[Reference(self.doc.ghost)], self.script.InvalidOperationException("no")]
        self.script.main()
        self.script.main()
        self.assertRegex(self.alerts[0], "^Nothing that you selected has a shape in 3D")
        self.assertRegex(self.alerts[1], "^Nothing can be picked in this view")
        self.assertEqual(self.script.windows, [])

    def test_what_there_is_to_say_is_said_when_the_view_is_open(self) -> None:
        self.doc.forgets, self.does = ("View Category",), self.create
        self.select(self.doc.chair)
        self.script.main()
        self.assertEqual((self.alerts, len(self.uidoc.opened)), (["3D - Kim - 01 is made.\n\nRevit shows it in another folder of the Project Browser than Clash - Level 1."], 1))

    def test_a_view_that_revit_doesnt_open(self) -> None:
        self.does = self.create
        self.select(self.doc.chair)
        with mock.patch.object(type(self.uidoc), "ActiveView", mock.PropertyMock(side_effect=revit_3d.Refusal("no"))):
            self.script.main()
        self.assertEqual(self.alerts, ["3D - Kim - 01 is made.\n\nRevit didn't open it."])

    def test_a_view_that_revit_doesnt_zoom(self) -> None:
        self.does = self.create
        self.select(self.doc.chair)
        with mock.patch.object(type(self.uidoc), "GetOpenUIViews", mock.Mock(side_effect=revit_3d.Refusal("no"))):
            self.script.main()
        self.assertEqual(([], 1), (self.alerts, len(self.uidoc.opened)), "it is open all the same")

    def test_a_project_without_types_of_3d_views(self) -> None:
        for kind in self.doc.types:
            del self.doc.elements[kind.Id.Value]
        self.script.main()
        self.assertRegex(self.alerts[0], "^This project has no type of 3D view")

    def test_only_in_a_project_that_can_change(self) -> None:
        self.doc.IsReadOnly = True
        self.script.main()
        self.doc.IsFamilyDocument = True
        self.script.main()
        self.script.revit.doc = None
        self.script.main()
        self.assertEqual([text.split(",")[0].split(".")[0] for text in self.alerts], ["This project is read-only", "Open a project first", "Open a project first"])

    def test_the_window_that_cant_open(self) -> None:
        def fail(window):
            raise self.script.WebView2HostError("The Edge runtime is missing.")
        self.does = fail
        self.select(self.doc.chair)
        self.script.main()
        self.assertEqual(self.alerts, ["The Edge runtime is missing."])


class OldRevitTests(SelectionCase):
    old = True

    def test_something_selected_that_is_gone(self) -> None:
        self.select(self.doc.chair, self.doc.desk)
        del self.doc.elements[self.doc.desk.Id.Value]
        self.script.main()
        self.assertEqual(len(self.script.windows[0].picked.keys), 1)

    def test_revit_2022_knows_what_is_selected_in_the_project(self) -> None:
        self.select(self.doc.chair, (self.doc.link, self.doc.source.wall))
        self.script.main()
        self.assertEqual([item["name"] for item in self.script.windows[0].picked.look()[0]], ["Chair"])


if __name__ == "__main__":
    unittest.main()
