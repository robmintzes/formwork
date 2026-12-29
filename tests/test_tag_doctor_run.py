# SPDX-License-Identifier: MIT
"""Tag Doctor, end to end on the stand-in Revit: looking at tags, reading what sheets print, the window's calls, and what it changes. What only Revit can answer is in the live list at the
end of the tool's guide."""

from __future__ import annotations

import json
import types
import unittest
from unittest import mock

from tests.support import revit_doctor as revit
from tests.support.revit_doctor import DESCRIPTION, MARK, NAME, NUMBER, TYPE_MARK, XYZ, IndependentTag, Reference, Thing, View
from tests.support.tag_doctor import loaded
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")
STALE = "The values that such a tag usually shows are filled in, so these may only be out of date."
NEAR = "What they were on is gone, and just one element without a tag stands beside each."


class ToolCase(unittest.TestCase):
    def setUp(self):
        self.use(revit.project())

    def use(self, doc):
        self.doc, self.alerts, self.ui = doc, [], doc.uidoc
        context = loaded(PROFILE, doc, self.alerts)
        self.script = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.window = self.script.TagDoctorWindow(self.ui)
        self.init = self.window.init_data()

    def look(self, scope="sheets"):
        """The whole list."""
        number = self.window.start(scope)["of"]
        for _ in range(number + 1):
            if self.window.go_on()["finished"]:
                return self.window.results()
        raise AssertionError("It never finished.")

    def read(self, everything=False):
        """Read the sheets as the page does. Returns the names of what was opened."""
        self.window.read_start(everything)
        names = []
        while True:
            answer = self.window.open_next()
            if answer["finished"]:
                return names
            names.append(answer["name"])
            if self.window.read_open()["blank"]:
                self.ui.wait()
                self.window.read_open()

    def causes(self, model):
        return {(cause["finding"], cause["title"]): [row["id"] for row in cause["rows"]] for cause in model["causes"]}

    def cause_of(self, model, tag):
        """(finding, title, action, what) of a tag, or None when it is fine."""
        for cause in model["causes"]:
            for row in cause["rows"]:
                if row["id"] == tag.UniqueId:
                    return cause["finding"], cause["title"], cause["action"], row["what"]
        return None

    def act(self, action, *tags, model=None):
        model = model or self.look()
        return self.window.act(action, [tag.UniqueId for tag in tags], model["revision"])

    def tag(self, kind="DoorTags", view="first", on=(), head=(500, 0, 0), shows=(MARK,), **more):
        return IndependentTag(self.doc, self.doc.kinds[kind], self.doc.views[view], [each if isinstance(each, Reference) else Reference(each) for each in on], head, shows, **more)

    def say(self, element, **said):
        element.said = dict(element.said, **said)

    def everything(self):
        """All there is, to see that nothing else has changed."""
        return dict((element.UniqueId, (str(getattr(element, "head", "") and self.script.reader.plain(element.head)), getattr(element, "Pinned", None), len(getattr(element, "on", ()))))
                    for element in self.doc.all())


class LookTests(ToolCase):
    def test_what_the_window_starts_with(self):
        self.assertEqual((self.init["title"], self.init["scope"], [(scope["name"], scope["detail"]) for scope in self.init["scopes"]]),
                         ("Harbor Library", "sheets", [("Views on sheets", ""), ("This view", "Level 1 - Finishes"), ("The whole project", "")]))
        self.assertEqual([finding["id"] for finding in self.init["findings"] if finding["wrong"]], ["covered", "lost", "nothing", "part", "place"])
        self.ui.active = self.doc.sheets[0]
        self.assertEqual([(scope["name"], scope["detail"]) for scope in self.window.init_data()["scopes"]][1], ("This sheet", "A-101 Level 1"))
        self.look("all")
        self.assertEqual(self.window.init_data()["scope"], "all", "what was chosen last")
        for sheet in self.doc.sheets:
            sheet.IsPlaceholder = True
        self.look("sheets")
        init = self.window.init_data()
        self.assertEqual((init["scope"], init["scopes"][0]["detail"]), ("active", "No view is on a sheet yet."))

    def test_the_whole_list(self):
        model = self.look()
        json.dumps(model)
        doc, ids = self.doc, lambda *tags: [tag.UniqueId for tag in tags]
        self.assertEqual(self.causes(model), {
            ("lost", "What they were on is gone."): ids(*doc.lost), ("lost", NEAR): ids(doc.beside), ("nothing", "What they are on has no Mark (Doors)."): ids(*doc.no_mark), ("nothing", STALE): ids(doc.old),
            ("part", "Room 104 has no Name."): ids(doc.room_tags[3]), ("place", "Room 102 Office isn't placed."): ids(doc.room_tags[1]), ("place", "Room 103 Closet isn't enclosed."): ids(doc.room_tags[2]),
            ("place", "They are outside their room."): ids(doc.room_tags[4]), ("typed", "Text notes that say PT-1, the Mark of the material Paint - White."): ids(doc.typed),
            ("typed", "Text notes that say MT-29, the Mark of the material Brass."): ids(doc.cover),
            ("hidden", "They are hidden in their view, with Hide in View."): ids(doc.hidden), ("hidden", "They lie outside the annotation crop of their view."): ids(doc.cropped)})
        self.assertEqual((model["wrong"], model["fine"], model["checked"], model["changed"]), (10, 4, 21, False), "two doors, one in a link, and a room are fine")
        self.assertEqual(model["reading"], {"tags": 5, "sheets": 1, "time": "less than a minute", "more": 0, "views": 0, "time_all": "less than a minute"})
        self.assertEqual(self.cause_of(model, doc.beside)[2:], ("reattach", "Beside it: Single Flush : 30 x 84, Mark 106"))
        self.assertEqual(self.doc.events, [], "nothing is changed")

    def test_where_it_looks(self):
        doc = self.doc
        self.assertEqual([self.look(scope)["checked"] for scope in ("sheets", "active", "all")], [21, 13, 22])
        self.ui.active = doc.sheets[1]
        self.assertEqual(self.look("active")["checked"], 3, "the views on the sheet")
        part = View(doc, "Level 1 - Working - North", primary=doc.views["working"])
        self.ui.active = part
        self.assertEqual(self.look("active")["checked"], 1, "a dependent view has the tags of the view that it depends on")
        doc.sheets.append(revit.ViewSheet(doc, "A-103", "Parts", [part]))
        model = self.look()
        self.assertEqual((model["checked"], model["reading"]["sheets"]), (22, 2))
        self.read()
        self.assertIsNone(self.cause_of(self.window.results(), doc.working_tag), "read on the sheet of its part")

    def test_it_goes_in_steps(self):
        with mock.patch.object(self.script.time, "time", side_effect=range(1000)):
            self.assertEqual(self.window.start("sheets"), {"of": 21})
            with self.assertRaisesRegex(ValueError, "not been looked at yet"):
                self.window.results()
            self.assertEqual([self.window.go_on() for _ in range(2)], [{"done": 1, "of": 21, "finished": False}, {"done": 2, "of": 21, "finished": False}])
            self.window.start("active")
            for _ in range(13):
                last = self.window.go_on()
        self.assertEqual((last, self.window.results()["checked"]), ({"done": 13, "of": 13, "finished": True}, 13))
        self.assertEqual(self.window.go_on()["finished"], True, "asked once more")

    def test_no_tags_at_all(self):
        for tag in [each for each in self.doc.all() if isinstance(each, (revit.Tag, revit.TextNote))]:
            del self.doc.elements[tag.Id.Value]
        model = self.look()
        self.assertEqual((model["checked"], model["causes"], model["reading"]), (0, [], None))

    def test_a_tag_that_is_gone_or_broken_costs_the_others_nothing(self):
        broken, gone = self.doc.fine
        real = self.script.reader.look
        with mock.patch.object(self.script.reader, "look", lambda project, tag: 1 / 0 if tag is broken else real(project, tag)):
            self.window.start("sheets")
            gone.IsValidObject = False
            while not self.window.go_on()["finished"]:
                pass
            model = self.window.results()
        self.assertEqual((model["checked"], self.cause_of(model, broken)[:2]), (20, ("unknown", "Revit doesn't tell anything about them.")))

    def test_what_is_no_tag(self):
        self.assertNotIn(self.doc.symbol.UniqueId, self.window.tags)
        Thing(self.doc, self.doc.kinds["RoomTags"], (0, 0)).OwnerViewId = self.doc.views["first"].Id       # a tag's family that is placed as a symbol
        self.assertEqual(self.look()["checked"], 21)


class FactTests(ToolCase):
    """What Revit says of one tag."""

    def one(self, tag):
        return self.cause_of(self.look("all"), tag)

    def test_values(self):
        kind = revit.FamilySymbol(self.doc, "Bench", "Oak", "Furniture", **{TYPE_MARK: ""})
        bench = Thing(self.doc, kind, (300, 0), **{MARK: ""})
        tag = self.tag("FurnitureTags", on=[bench], shows=(TYPE_MARK,))
        self.assertEqual(self.one(tag)[1], "What they are on has no Mark and no Type Mark (Furniture).")
        self.say(bench, **{MARK: "7"})
        self.assertEqual(self.one(tag)[1], "What they are on has no Type Mark (Furniture).")
        self.say(kind, **{TYPE_MARK: "F1"})
        self.assertIsNone(self.one(tag))
        bench.said = {}
        self.say(kind, **{TYPE_MARK: ""})
        self.assertEqual(self.one(tag)[1], "What they are on has no Type Mark (Furniture).", "one that it has no room for isn't empty")

    def test_a_link(self):
        doc, tag = self.doc, self.doc.in_link
        self.say(doc.linked_door, **{MARK: ""})
        self.assertEqual(self.one(tag)[1], "What they are on has no Mark (Doors).")
        doc.link.source = None
        model = self.look("all")
        self.assertEqual(self.cause_of(model, tag)[:2], ("unknown", "They are on something in ARCH, a link that isn't loaded."))
        self.assertEqual(self.cause_of(model, doc.lost[0])[:2], ("unknown", "They are on something in ARCH, a link that isn't loaded."), "it may be there again")
        doc.link.source = doc.architect
        del doc.elements[doc.link.Id.Value]
        with mock.patch.object(IndependentTag, "GetTaggedReferences", lambda tag: list(tag.on)), mock.patch.object(IndependentTag, "IsOrphaned", False), mock.patch.object(IndependentTag, "TagText", "?"):
            self.assertEqual(self.one(tag)[:3], ("lost", "What they were on is gone.", "delete"), "the link itself is gone")

    def test_a_tag_without_anything_while_a_link_is_not_loaded(self):
        tag = self.doc.lost[0]
        revit.RevitLinkInstance(self.doc, "STRUCT", None)
        self.assertEqual(self.one(tag)[:2], ("unknown", "They are on nothing now, while a link isn't loaded: they could belong in there."))

    def test_worksets_that_are_closed(self):
        """An element on one could look as if it were gone."""
        why = ("unknown", "What they were on is gone, or on a workset that is closed. Open all worksets to find out.")
        for source in (self.doc, self.doc.architect):
            source.IsWorkshared, source.worksets = True, [types.SimpleNamespace(IsOpen=True), types.SimpleNamespace(IsOpen=False)]
        door, tag = self.doc.doors[0], self.doc.fine[0]
        del self.doc.elements[door.Id.Value]
        with mock.patch.object(IndependentTag, "GetTaggedReferences", lambda tag: list(tag.on)), mock.patch.object(IndependentTag, "TagText", "?"):
            model = self.look()
            self.assertEqual([self.cause_of(model, each)[:2] for each in (tag, self.doc.lost[0])], [why, why], "here, and in a link")
            for source in (self.doc, self.doc.architect):
                source.worksets = source.worksets[:1]
            model = self.look()
            self.assertEqual([self.cause_of(model, each)[0] for each in (tag, self.doc.lost[0])], ["lost", "lost"])

    def test_a_tag_on_several(self):
        doc = self.doc
        gone = Reference(types.SimpleNamespace(Id=revit.ElementId(987654)), doc.link)
        tag = self.tag(on=[doc.doors[0], gone])
        self.assertTrue(tag.IsOrphaned)
        self.assertEqual(self.one(tag)[:3], ("lost", "They were on several elements, and some are gone.", ""), "Revit only names the one that is left")
        tag = self.tag(on=[doc.doors[0], doc.doors[1], gone])
        self.assertEqual(self.one(tag)[:3], ("lost", "They were on several elements, and some are gone.", ""))

    def test_materials(self):
        doc, wall = self.doc, self.doc.wall
        values = (MARK, DESCRIPTION)
        for faces, materials, on, title in (
                ({0: 1}, (0, 1, 2), 0, "The material Default Wall has no Mark."), ({}, (1,), 9, "The material Default Wall has no Mark."), ({}, (0, 2, 3), 9, "The material Drink Rail Face has no Description."),
                ({}, (1, 2), 9, "The material Default Wall has no Mark."), ({}, (0,), 9, STALE), ({}, (), 9, STALE)):
            wall.faces, wall.materials = {key: doc.materials[place] for key, place in faces.items()}, [doc.materials[place].Id for place in materials]
            tag = self.tag("MaterialTags", on=[Reference(wall, None, on)], shows=values)
            tag.drawn_text = "?"
            self.assertEqual(self.one(tag)[1], title, (faces, materials))
        wall.materials = [each.Id for each in doc.materials]
        other = revit.Material(doc, "Tile", "T-1", "")
        wall.materials.append(other.Id)
        tag.drawn_text = "MT-73003?"
        self.assertEqual(self.one(tag)[:2], ("part", "The material Drink Rail Face has no Description."), "the one whose mark it prints")
        tag.drawn_text = "?"
        doc.materials[0].said = {MARK: "", DESCRIPTION: ""}
        self.assertEqual(self.one(tag)[1], "One of these materials has no Mark: The material Default Wall, The material Paint - White.")
        direct = self.tag("MaterialTags", on=[doc.materials[1]], shows=values)
        direct.drawn_text = "?"
        self.assertEqual(self.one(direct)[1], "The material Default Wall has no Mark.")

    def test_a_material_tag_is_only_believed_when_its_view_is_drawn(self):
        """Revit keeps an old text."""
        tag = self.doc.material_tags[1]
        tag.drawn_text = "PT-9 OLD"
        model = self.look()
        self.assertIsNone(self.cause_of(model, tag))
        self.assertEqual((model["counts"]["unread"], model["fine"]), (5, 4))
        self.assertIsNone(next(row for row in self.window.model["rows"] if row["id"] == tag.UniqueId)["prints"])

    def test_rooms(self):
        doc, tags = self.doc, self.doc.room_tags
        doc.warnings = [("SomethingElse", [doc.rooms[4].Id]), ("RoomsInSameRegionRooms", [doc.rooms[2].Id])]
        self.assertEqual(self.one(tags[2])[1], "Room 103 Closet shares its walls with another one.")
        tags[4].HasLeader = True
        self.assertIsNone(self.one(tags[4]), "a tag with a leader may be anywhere")
        self.say(doc.rooms[3], **{NAME: "", NUMBER: ""})
        self.assertEqual(self.one(tags[3])[:2], ("nothing", "Room has no Name and no Number."))
        del doc.elements[doc.rooms[0].Id.Value]
        self.assertEqual(self.one(tags[0])[:3], ("lost", "What they were on is gone.", "delete"))
        linked = revit.SpatialElement(doc.architect, "900", "Shaft", (0, 0), area=0.0)
        tag = revit.RoomTag(doc, doc.kinds["RoomTags"], doc.views["first"], [Reference(linked, doc.link)], (400, 0, 0), (NAME,))
        self.assertEqual(self.one(tag)[1], "Room 900 Shaft isn't enclosed.", "Revit's warnings are about this project")
        linked.Area = 5.0
        self.assertIsNone(self.one(tag), "nobody asks whether it is outside a room in a link")

    def test_areas(self):
        doc = self.doc
        area = revit.SpatialElement(doc, "1", "", (0, 0), category="Areas")
        tag = revit.AreaTag(doc, doc.kinds["AreaTags"], doc.views["first"], [Reference(area)], (0, 0, 0), (NAME,))
        self.assertEqual(self.one(tag)[1], "Area 1 has no Name.")
        self.say(area, **{NAME: "Retail"})
        self.assertIsNone(self.one(tag))
        area.Area = 0.0
        self.assertEqual(self.one(tag)[1], "Area 1 Retail isn't enclosed.")
        tag.on = [Reference(area, doc.link)]
        self.assertEqual(self.one(tag)[:2], ("unknown", "They are on areas in a link, and Revit doesn't say on which."))

    def test_what_is_not_shown(self):
        doc, tag = self.doc, self.doc.no_mark[0]
        first = doc.views["first"]
        first.off = [tag.Id.Value]
        self.assertEqual(self.one(tag)[0], "hidden")
        first.isolates = True
        self.assertEqual(self.one(tag)[0], "nothing", "somebody has isolated something for a moment")
        first.isolates = False
        part = View(doc, "Level 1 - North", primary=first)
        self.assertEqual(self.one(tag)[0], "nothing", "a dependent view may show it")
        part.primary = None
        self.ui.open = [doc.views["second"].Id]
        self.assertEqual(self.one(tag)[0], "nothing", "nobody knows what a view shows that isn't drawn")

    def test_tags_that_revit_says_nothing_about(self):
        tag = self.doc.fine[0]
        with mock.patch.object(IndependentTag, "GetTaggedReferences", side_effect=revit.Refusal("The tag has no behavior.\nat line 1")):
            self.assertEqual(self.one(tag)[:2], ("unknown", "Revit doesn't tell anything about them (The tag has no behavior)."))
        with mock.patch.object(IndependentTag, "TagText", mock.PropertyMock(side_effect=revit.Refusal("The tagging element is in the link."))):
            self.assertEqual(self.one(tag)[:2], ("unknown", "Revit doesn't say what they print."))
        with mock.patch.object(IndependentTag, "TagHeadPosition", mock.PropertyMock(side_effect=revit.Refusal("No head."))):
            self.assertIsNone(self.one(tag), "one without a head can't be outside a crop or under a note")

    def test_a_note_in_a_view_that_is_turned(self):
        doc = self.doc
        turned = View(doc, "Turned", right=XYZ(0, 1, 0), up=XYZ(-1, 0, 0))
        doc.views["turned"] = turned
        tag = self.tag(view="turned", on=[doc.doors[2]], head=(-1, 10, 0))
        note = revit.TextNote(doc, turned, "103", (0, 9, 0))        # 4.8 ft long and 0.96 ft high at this scale: across is north, and down is east
        self.assertEqual(self.one(tag)[0], "nothing", "above it")
        tag.head = XYZ(0.5, 10, 0)
        self.assertEqual(self.one(tag)[::3], ("covered", "The note says “103”."))
        note.HorizontalAlignment = "Right"
        self.assertEqual(self.one(tag)[0], "nothing")

    def test_what_a_tag_could_be_on_again(self):
        doc, tag = self.doc, self.doc.beside
        for change, back, near in (
                (lambda: setattr(doc.free, "at", (60, 6)), lambda: setattr(doc.free, "at", (60, 0)), False),       # an inch at 1/4 inch to the foot is 4 feet
                (lambda: setattr(doc.free, "at", (60, 5.4)), lambda: setattr(doc.free, "at", (60, 0)), True),
                (lambda: setattr(tag, "HasLeader", True), lambda: setattr(tag, "HasLeader", False), False),
                (lambda: setattr(doc.doors[0], "at", (61, 0)), lambda: setattr(doc.doors[0], "at", (0, 0)), True),       # has a tag there
                (lambda: setattr(doc.free, "out_of", [doc.views["first"]]), lambda: setattr(doc.free, "out_of", []), False),
                (lambda: setattr(doc.free, "at", None), lambda: setattr(doc.free, "at", (60, 0)), False)):
            change()
            self.assertEqual(self.one(tag)[1] == NEAR, near)
            back()
        second = Thing(doc, doc.door_kind, (62, 0), **{MARK: "107"})
        self.assertEqual(self.one(tag)[1], "What they were on is gone.", "one of two, and nobody knows which")
        del doc.elements[second.Id.Value], doc.elements[doc.free.Id.Value]
        linked = Thing(doc.architect, doc.architect.GetElement(doc.linked_door.kind), (-40, 0), **{MARK: "S2"})
        self.assertEqual(self.one(tag)[3], "Beside it: Storefront Door : 72 x 96, Mark S2, in ARCH")
        doc.year = 2023
        self.assertEqual(self.one(tag)[1], "What they were on is gone.", "Revit 2023 doesn't say what a view shows of a link")
        doc.year = 2026
        other = self.tag("MultiCategoryTags", on=[Reference(types.SimpleNamespace(Id=revit.ElementId(987654)), doc.link)], head=(60, 1, 0))
        self.assertEqual(self.one(other)[1], "What they were on is gone.", "such a tag can be on anything")
        self.tag(on=[Reference(linked, doc.link)], head=(61, 0, 0))
        self.assertEqual(self.one(tag)[1], "What they were on is gone.", "it has a tag now")


class ReadTests(ToolCase):
    def test_reading_a_sheet(self):
        doc, model = self.doc, self.look()
        self.assertEqual(self.read(), ["A-601 Lobby Elevations"])
        self.assertEqual(self.ui.log, ["open Lobby Elevations", "open Level 1 - Finishes", "close Lobby Elevations"])
        self.assertEqual((self.ui.active, self.ui.open), (doc.views["first"], [doc.views["first"].Id]))
        model = self.window.results()
        white, wall, rail, brass, covered = doc.material_tags
        self.assertEqual([self.cause_of(model, tag) and self.cause_of(model, tag)[:2] for tag in (white, wall, rail, brass, covered)], [
            None, ("nothing", "The material Default Wall has no Mark."), ("part", "The material Drink Rail Face has no Description."), None, ("covered", "The material Default Wall has no Mark.")])
        self.assertEqual(self.cause_of(model, covered)[3], "The note says “MT-29”.")
        self.assertIsNone(self.cause_of(model, doc.cover), "the note is told of with its tag")
        self.assertIsNone(model["reading"])
        self.assertEqual(self.doc.events, [])

    def test_views_that_are_on_no_sheet(self):
        model = self.look("all")
        self.assertEqual([model["reading"][key] for key in ("tags", "sheets", "more", "views")], [5, 1, 1, 1])
        self.assertEqual(self.read(), ["A-601 Lobby Elevations"])
        self.assertEqual([self.window.results()["reading"][key] for key in ("tags", "sheets", "more", "views")], [0, 0, 1, 1])
        self.assertEqual(self.read(True), ["Level 1 - Working"])
        self.assertIsNone(self.window.results()["reading"])

    def test_one_view_is_open_at_a_time(self):
        self.look("all")
        self.read(True)
        self.assertEqual(self.ui.log, ["open Lobby Elevations", "open Level 1 - Working", "close Lobby Elevations", "open Level 1 - Finishes", "close Level 1 - Working"])

    def test_what_was_open_stays_open(self):
        doc = self.doc
        self.look("all")
        self.ui.open.append(doc.sheets[2].Id)               # opened meanwhile, by the user
        self.read(True)
        self.assertEqual(self.ui.open, [doc.views["first"].Id, doc.sheets[2].Id])
        self.assertIsNone(self.look()["reading"], "it is drawn, so its tags are read at once")

    def test_when_revit_is_slow_to_draw(self):
        self.doc.late = True
        self.look()
        self.window.read_start()
        self.window.open_next()
        self.assertEqual(self.window.read_open(), {"blank": 5})
        self.ui.wait()
        self.assertEqual((self.window.read_open(), self.window.open_next()), ({"blank": 0}, {"finished": True}))
        self.assertIsNone(self.window.results()["reading"])

    def test_stopping_and_closing(self):
        for stop in (lambda: self.window.read_stop(), lambda: self.window.start("sheets"), lambda: self.window.show()):
            self.use(revit.project())
            self.look("all")
            self.window.read_start(True)
            self.window.open_next()
            self.assertEqual(len(self.ui.open), 2)
            stop()
            self.assertEqual((self.ui.active, len(self.ui.open)), (self.doc.views["first"], 1))
        self.assertEqual((self.window.read_stop(), self.window.open_next(), self.window.read_open()), ({"stopped": False}, {"finished": True}, {"blank": 0}))

    def test_sheets_that_do_not_open(self):
        self.look("all")
        self.ui.wont_open = ("Lobby Elevations",)
        self.assertEqual(self.read(True), ["Level 1 - Working"])
        self.assertIn("Tag Doctor: Revit can't open Lobby Elevations (The view can not be activated).", self.script.logged)
        self.window.read_start()
        del self.doc.elements[self.doc.sheets[2].Id.Value]
        self.assertEqual(self.window.open_next(), {"finished": True})

    def test_a_tag_that_is_deleted_while_it_is_read(self):
        self.look()
        self.window.read_start()
        self.window.open_next()
        del self.doc.elements[self.doc.material_tags[0].Id.Value]
        self.assertEqual(self.window.read_open(), {"blank": 0})


class ActTests(ToolCase):
    def test_refresh(self):
        doc, old = self.doc, self.doc.old
        old.Pinned, before = True, None
        before = self.everything()
        self.assertEqual(self.act("refresh", old), {"status": "success", "summary": "Refreshed 1 tag", "rows": [], "warnings": []})
        self.assertEqual((self.everything(), old.TagText), (before, "105"))
        self.assertEqual([event for event in doc.events if not event.startswith("start")], ["commit Tag Doctor: refresh tags"] * 2 + ["one step: Tag Doctor: refresh tags"])
        model = self.window.results()
        self.assertEqual((self.cause_of(model, old), model["changed"]), (None, False))

    def test_refresh_opens_views_and_closes_them(self):
        doc = self.doc
        far = self.tag(view="second", on=[doc.doors[0]], head=(0, 10, 0), keeps="?")
        self.assertEqual(self.act("refresh", doc.old, far)["summary"], "Refreshed 2 tags")
        self.assertEqual((self.ui.active, self.ui.open, "open Level 2 - Finishes" in self.ui.log), (doc.views["first"], [doc.views["first"].Id], True))
        far = self.tag(view="second", on=[doc.doors[0]], head=(0, 10, 0), keeps="?")
        self.ui.wont_open = ("Level 2 - Finishes",)
        self.assertEqual((self.act("refresh", far)["status"], far.TagText), ("success", "101"), "its text is worked out again all the same")

    def test_a_tag_that_does_not_move(self):
        doc = self.doc
        group = self.tag("FurnitureTags", on=[doc.doors[0]], keeps="?")
        doc.stays = (group._name,)
        done = self.act("refresh", doc.old, group)
        self.assertEqual((done["status"], done["summary"], [row["reason"] for row in done["rows"]]), ("partial", "Refreshed 1 of 2 tags", ["Revit doesn't move it (The element can not be moved)."]))
        self.assertEqual(self.act("refresh", group)["summary"], "Nothing was refreshed")

    def test_a_tag_that_does_not_come_back(self):
        doc, before = self.doc, None
        before, real, moves = self.everything(), revit.move_element, []

        def move(source, key, way):
            moves.append(way)
            if len(moves) == 2:
                raise revit.BadArgument("Not back.")
            real(source, key, way)
        for broken in (move, lambda source, key, way: real(source, key, way if way.X > 0 else way * 0.5)):
            with mock.patch.object(__import__("sys").modules["Autodesk.Revit.DB"].ElementTransformUtils, "MoveElement", staticmethod(broken)):
                done = self.act("refresh", doc.old)
            self.assertEqual((done["status"], done["summary"], done["warnings"]), ("failed", "Nothing was refreshed", ["Revit did not put a tag back in its place."]))
            self.assertEqual((self.everything(), doc.old.TagText), (before, "?"))

    def test_reattach(self):
        doc, tag = self.doc, self.doc.beside
        tag.angle, head = 0.5, tag.head
        self.assertEqual(self.act("reattach", tag), {"status": "success", "summary": "Reattached 1 tag", "rows": [], "warnings": []})
        self.assertEqual((tag in doc.all(), tag.on[0].ElementId, tag.head, tag.TagText), (True, doc.free.Id, head, "106"))
        self.assertEqual(doc.events[-1], "one step: Tag Doctor: reattach tags")
        self.assertIsNone(self.cause_of(self.window.results(), tag))

    def test_reattach_in_a_link(self):
        doc, tag = self.doc, self.doc.beside
        del doc.elements[doc.free.Id.Value]
        linked = Thing(doc.architect, doc.architect.GetElement(doc.linked_door.kind), (-40, 0), **{MARK: "S2"})
        self.assertEqual(self.act("reattach", tag)["status"], "success")
        self.assertEqual((tag.on[0].ElementId, tag.on[0].LinkedElementId, tag.TagText), (doc.link.Id, linked.Id, "S2"))

    def test_a_tag_that_revit_does_not_put_on_anything_again(self):
        doc, tag = self.doc, self.doc.beside
        doc.never_again, tag.angle, tag.Pinned = True, 0.5, True
        done = self.act("reattach", tag)
        self.assertEqual((done["status"], done["summary"], [(row["reason"], row["note"]) for row in done["rows"]]), ("partial", "Reattached 1 tag", [("", "Another tag like it is in its place.")]))
        [made] = [each for each in doc.all() if isinstance(each, IndependentTag) and each.on and each.on[0].ElementId == doc.free.Id]
        self.assertEqual((tag in doc.all(), made.kind, made.OwnerViewId, self.script.reader.plain(made.head), made.angle, made.Pinned), (False, tag.kind, tag.OwnerViewId, (60, 1, 0), 0.5, True))
        model = self.window.results()
        self.assertEqual((self.cause_of(model, made), model["checked"]), (None, 21), "the new one is looked at, too")

    def test_what_revit_refuses(self):
        doc = self.doc
        doc.never_again = doc.refuses_tags = True
        before = self.everything()
        self.assertEqual([row["reason"] for row in self.act("reattach", doc.beside)["rows"]], ["Revit refused: The reference can not be tagged."])
        doc.refuses = {"delete": [doc.lost[0].Id]}
        self.assertEqual(self.everything(), before)
        done = self.act("delete", *doc.lost)
        self.assertEqual((done["summary"], [row["reason"] for row in done["rows"]], doc.lost[1] in doc.all()), ("Deleted 1 of 2 tags", ["Revit refused: ElementId cannot be deleted."], False))
        with mock.patch.object(IndependentTag, "AddReferences", lambda tag, references: None), mock.patch.object(IndependentTag, "Create", lambda *args: self.fail("It said that it worked.")):
            self.assertEqual([row["reason"] for row in self.act("reattach", doc.beside)["rows"]], ["Revit did not put it on that element."])

    def test_delete(self):
        doc = self.doc
        self.assertEqual(self.act("delete", *doc.lost), {"status": "success", "summary": "Deleted 2 tags", "rows": [], "warnings": []})
        self.assertEqual([tag in doc.all() for tag in doc.lost], [False, False])
        self.assertEqual(self.window.results()["checked"], 19)
        self.use(revit.project())
        doc = self.doc
        doc.lost[0].dependents = [doc.doors[0].Id]
        self.assertEqual([row["reason"] for row in self.act("delete", *doc.lost[:1])["rows"]], ["Something else would go with it (Doors)."])
        self.assertIn(doc.lost[0], doc.all())

    def test_when_revit_takes_it_back(self):
        """The original tool said that they were deleted."""
        doc = self.doc
        doc.failures = [("Tag Doctor: delete tags", ("Error", "The tag is needed."))]
        done = self.act("delete", *doc.lost)
        self.assertEqual((done["status"], done["summary"], [row["reason"] for row in done["rows"]]), ("failed", "Nothing was deleted", ["Revit took the change back: The tag is needed."] * 2))
        self.assertTrue(all(tag in doc.all() for tag in doc.lost))
        doc.failures = [("Tag Doctor: delete tags", ("Warning", "Mind the gap."))]
        self.assertEqual(self.act("delete", doc.lost[0])["warnings"], ["Revit warns: Mind the gap."])
        with mock.patch.object(self.script.writer, "one_by_one", side_effect=self.script.writer.Unsure("Look at the project.")):
            self.assertEqual(self.act("delete", doc.lost[1])["summary"], "The change may be partly there")
        with mock.patch.object(self.script.writer, "one_by_one", side_effect=RuntimeError("It broke.")):
            self.assertEqual(self.act("delete", doc.lost[1])["warnings"], ["Revit stopped the change: It broke."])

    def test_each_tag_is_looked_at_again(self):
        doc = self.doc
        changed = "It isn't as the window showed it any more. Look at the new list."
        for change, action, tag, reason in (
                (lambda: doc.elements.pop(doc.lost[0].Id.Value), "delete", doc.lost[0], "It is no longer there."), (lambda: setattr(doc.lost[1], "on", [Reference(doc.doors[0])]), "delete", doc.lost[1], changed),
                (lambda: setattr(doc.old, "keeps", None), "refresh", doc.old, changed), (lambda: Thing(doc, doc.door_kind, (61, 0), **{MARK: "9"}), "reattach", doc.beside, changed)):
            model = self.look()
            change()
            done = self.window.act(action, [tag.UniqueId], model["revision"])
            self.assertEqual((done["status"], [row["reason"] for row in done["rows"]]), ("failed", [reason]))
        self.assertEqual(doc.events, [], "nothing was begun")

    def test_another_element_beside_it(self):
        doc, model = self.doc, self.look()
        doc.free.at = (400, 0)
        Thing(doc, doc.door_kind, (61, 0), **{MARK: "9"})
        self.assertEqual([row["reason"] for row in self.window.act("reattach", [doc.beside.UniqueId], model["revision"])["rows"]], ["It isn't as the window showed it any more. Look at the new list."])

    def test_what_somebody_else_has(self):
        doc = self.doc
        doc.IsWorkshared, doc.worksets = True, []
        doc.borrowed = [doc.lost[0].Id]
        doc.newer = {doc.lost[1].Id.Value: "UpdatedInCentral"}
        self.assertEqual([row["reason"] for row in self.act("delete", *doc.lost)["rows"]], ["Someone else is editing it.", "It was changed in the central model. Reload Latest, then come back."])
        doc.IsDetached, doc.borrowed = True, []
        self.assertEqual(self.act("delete", *doc.lost)["status"], "success")

    def test_only_what_the_list_offers(self):
        doc, model = self.doc, self.look()
        ids = lambda *tags: [tag.UniqueId for tag in tags]
        for action, tags, revision in (("delete", ids(doc.old), model["revision"]), ("refresh", ids(doc.lost[0]), model["revision"]), ("delete", ids(*doc.lost), model["revision"] - 1), ("delete", ids(*doc.lost), None),
                                       ("delete", [], model["revision"]), ("delete", ["gone"], model["revision"]), ("", ids(doc.no_mark[0], doc.fine[0]), model["revision"]), ("delete", ids(doc.beside), model["revision"])):
            with self.assertRaisesRegex(ValueError, "The list has changed"):
                self.window.act(action, tags, revision)
        self.window.start("sheets")
        with self.assertRaisesRegex(ValueError, "The list has changed"):
            self.window.act("delete", ids(*doc.lost), model["revision"])
        self.assertEqual(doc.events, [])


class WindowTests(ToolCase):
    def test_going_to_a_tag(self):
        doc = self.doc
        self.look()
        self.window.go_to(doc.lost[1].UniqueId)
        self.assertEqual((self.ui.active, self.ui.picked), (doc.views["second"], [doc.lost[1].Id]))
        key, low, high = self.ui.zoomed
        self.assertEqual((key, self.script.reader.plain(low), self.script.reader.plain(high)), (doc.views["second"].Id, (194, 34, 0), (226, 66, 0)), "four inches on paper around it, both ways")
        self.window.go_to(doc.typed.UniqueId)
        self.assertEqual((self.ui.active, self.ui.picked), (doc.views["first"], [doc.typed.Id]))
        self.window.go_to(doc.lost[1].UniqueId, True)
        self.assertEqual((self.ui.active, self.ui.picked, self.ui.zoomed[0]), (doc.sheets[1], doc.sheets[1].ports, doc.sheets[1].Id))
        self.window.go_to(doc.working_tag.UniqueId, True)
        self.assertEqual(self.ui.active, doc.views["working"], "it is on no sheet")
        with self.assertRaisesRegex(ValueError, "no longer there"):
            self.window.go_to("gone")
        self.ui.wont_open = ("Level 2 - Finishes",)
        with self.assertRaisesRegex(ValueError, r"Revit can't open Level 2 - Finishes \(The view can not be activated\)\."):
            self.window.go_to(doc.lost[1].UniqueId)

    def test_a_view_that_is_on_a_sheet_in_parts(self):
        doc = self.doc
        part = View(doc, "Level 1 - Working - North", primary=doc.views["working"])
        sheet = revit.ViewSheet(doc, "A-103", "Parts", [doc.views["legend"], part])
        self.look()
        self.window.go_to(doc.working_tag.UniqueId, True)
        self.assertEqual((self.ui.active, self.ui.picked), (sheet, sheet.ports[1:]))

    def test_selecting(self):
        doc = self.doc
        self.assertEqual((self.window.select([doc.old.UniqueId, "gone", doc.typed.UniqueId]), self.ui.picked), ({"selected": 2}, [doc.old.Id, doc.typed.Id]))
        self.assertEqual((self.window.select(["gone"]), self.window.select(), len(self.ui.picked)), ({"selected": 0}, {"selected": 0}, 2))

    def test_a_project_that_changes(self):
        self.look()
        for doc, changed in ((revit.Document("Other"), False), (self.doc, True)):
            self.window.project_changed(None, types.SimpleNamespace(GetDocument=lambda doc=doc: doc))
            self.assertEqual(self.window.results()["changed"], changed)
        self.act("delete", self.doc.lost[0], model=self.window.results())
        self.assertEqual(self.window.results()["changed"], True, "it had changed before")
        self.assertEqual(self.look()["changed"], False)

    def test_where_the_window_can_work(self):
        doc = self.doc
        calls = (self.window.init_data, self.window.start, self.window.go_on, self.window.results, self.window.read_start, self.window.open_next, self.window.read_open, self.window.go_to, self.window.select,
                 self.window.act)
        for change, back, reason in (
                (lambda: setattr(self.script.revit, "doc", revit.Document("Other")), lambda: setattr(self.script.revit, "doc", doc), "Another project is active in Revit. Go back to Harbor Library to go on."),
                (lambda: setattr(doc, "IsModifiable", True), lambda: setattr(doc, "IsModifiable", False), "Revit is busy with this project"),
                (lambda: setattr(doc, "IsValidObject", False), lambda: setattr(doc, "IsValidObject", True), "is closed. Close this window, too.")):
            change()
            for call in calls:
                with self.assertRaisesRegex(ValueError, reason):
                    call()
            back()
        for call in (self.window.go_on, self.window.results, self.window.read_start):
            with self.assertRaisesRegex(ValueError, "The tags have not been looked at yet"):
                call()


class StartTests(unittest.TestCase):
    def start(self, doc):
        alerts, opened = [], []
        with loaded(PROFILE, doc, alerts) as script:
            with mock.patch.object(script.TagDoctorWindow, "show", lambda window: opened.append(window)):
                script.main()
            self.assertEqual(len(doc.Application.DocumentChanged.handlers), 0)
        return alerts, len(opened)

    def test_it_opens_in_a_project(self):
        doc, family = revit.project(), revit.project()
        family.IsFamilyDocument = True
        self.assertEqual(self.start(doc), ([], 1))
        self.assertEqual(self.start(family), (["Open a project first. This tool looks at the tags in a project, not in a family."], 0))


if __name__ == "__main__":
    unittest.main()
