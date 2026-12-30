# SPDX-License-Identifier: MIT
"""Tag Doctor, end to end on the stand-in Revit: looking at tags, reading what sheets print, the window's calls, and what it changes. What only Revit can answer is in the live list at the
end of the tool's guide."""

from __future__ import annotations

import json
import types
import unittest
from unittest import mock

from tests.support import revit_doctor as revit
from tests.support.revit_doctor import DESCRIPTION, KEYNOTE, MARK, NAME, NUMBER, TYPE_MARK, XYZ, IndependentTag, Reference, Thing, View
from tests.support.tag_doctor import loaded
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")
STALE = "The values that such a tag usually shows are filled in, so these may only be out of date."
OR_OLD = " If they show something else, they may only be out of date."
SEVERAL = "What they point at has several materials, and no Mark here: "
CHANGED = "It changed after the window listed it, so it was left alone. The list is new now: a tag that is no longer in it prints right."
UNSAID = "Revit doesn't find what they are on, and doesn't say that it is gone either."
CLOSED = "What they were on is gone, or on a workset that is closed. Open all worksets to find out."
NOT_BACK = "Revit did not go back to the view that was open before."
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
        self.window.start(scope)
        for _ in range(1000):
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

    def change(self):
        """Something in the project has changed, as Revit tells the window."""
        self.window.project_changed(None, types.SimpleNamespace(GetDocument=lambda: self.doc))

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


class OwnerTests(ToolCase):
    """Whose model each link is, from the project to the list."""

    def setUp(self):
        doc = revit.project()
        revit.add_links(doc)
        self.use(doc)

    def links(self, model):
        return {link["name"]: (link["whose"], link["why"]) for link in model["links"]}

    def again(self):
        """Another window on the same project, on the same computer."""
        self.window = self.script.TagDoctorWindow(self.ui)
        return self.links(self.look())

    def test_what_it_guesses(self):
        model = self.look()
        json.dumps(model)
        self.assertEqual([link["name"] for link in model["links"]], ["ARCH", "Harbor_Landscape", "Harbor_AOR_0101880", "Harbor_FFE", "Harbor_Guest Rooms_24102_R2026"], "first those that it asks about")
        self.assertEqual([(link["asked"], link["matters"]) for link in model["links"]], [(True, False), (True, True)] + [(False, True)] * 3, "on ARCH is only a door, whose tag is fine")
        self.assertEqual(self.links(model), {
            "ARCH": ("", "Nothing to go by."), "Harbor_AOR_0101880": ("theirs", "Its Organization Name is Ellis Vance Architects, and this project's is Quill & Moor."),
            "Harbor_FFE": ("ours", "Its worksets are named like this project's: QM-Furniture, QM-Lighting."), "Harbor_Guest Rooms_24102_R2026": ("ours", "It has the same job number as this project: 24102."),
            "Harbor_Landscape": ("", "Same Organization Name as this project: Quill & Moor. But its worksets aren't named like this project's: Grading, Paving.")})
        self.assertEqual((self.script.logged, self.doc.events), ([], []))

    def test_only_links_that_a_tag_is_on(self):
        source = revit.Document("SURVEY")
        revit.RevitLinkInstance(self.doc, "SURVEY", source)
        self.assertNotIn("SURVEY", self.links(self.look()))
        self.doc.link.source = None
        self.doc.GetElement(self.doc.link.kind).loaded = False
        self.assertNotIn("ARCH", self.links(self.look()), "nobody can see what is in it")
        self.assertEqual(self.links(self.look("active")), {}, "no tag of this view is on any of them")
        self.assertEqual(self.window.results()["links"], [])

    def test_what_it_says_of_their_tags(self):
        more, before = self.doc.more, self.look()
        self.assertNotIn("foreign", [cause["finding"] for cause in before["causes"]], "their sheet isn't read yet")
        self.assertEqual([self.cause_of(before, each.tag) for each in more.values()], [None] * 4)
        self.read()
        model = self.window.results()
        fixes = {row["id"]: cause["fix"] for cause in model["causes"] for row in cause["rows"]}
        aor, ffe = more["Harbor_AOR_0101880"], more["Harbor_FFE"]
        self.assertEqual(self.cause_of(model, aor.fine)[:3], ("foreign", "They show materials of Harbor_AOR_0101880, another firm's model.", ""))
        self.assertEqual(self.cause_of(model, aor.tag)[:2], ("part", "The material Paint - Harbor_AOR_0101880 has no Description."))
        self.assertEqual([fixes[each.tag.UniqueId] for each in (aor, ffe)],
                         ["That is in Harbor_AOR_0101880, another firm's model: ask them to fill in the Description. Or tag the finish on your own model instead.",
                          "In Harbor_FFE, your firm's model, fill in the Description."])
        self.assertEqual([self.cause_of(model, more[name].tag) for name in ("Harbor_Guest Rooms_24102_R2026", "Harbor_Landscape")], [None, None], "the user's own, and one of which nobody can tell")
        self.assertEqual([(row["prints"], row["on"]) for cause in model["causes"] for row in cause["rows"] if row["id"] == aor.fine.UniqueId], [("PL-3SMOOTH", "Basic Wall : Partition, in Harbor_AOR_0101880")])

    def test_a_room_in_a_link(self):
        doc, room = self.doc, revit.SpatialElement(self.doc.more["Harbor_AOR_0101880"].source, "900", "Lift Lobby", (0, 0), area=0.0)
        tag = revit.RoomTag(doc, doc.kinds["RoomTags"], doc.views["first"], [Reference(room, doc.more["Harbor_AOR_0101880"].link)], (0, 0, 0), (NAME, NUMBER))
        for whose, fix in (("theirs", "That is in Harbor_AOR_0101880, another firm's model: ask them to close the walls or the separation lines around it."),
                           ("ours", "In Harbor_AOR_0101880, your firm's model, close the walls or the separation lines around it.")):
            self.look()
            model = self.window.set_owner("Harbor_AOR_0101880", whose)
            self.assertEqual([(cause["title"], cause["fix"]) for cause in model["causes"] if [row["id"] for row in cause["rows"]] == [tag.UniqueId]], [("Room 900 Lift Lobby isn't enclosed.", fix)])

    def test_an_answer(self):
        doc, tag = self.doc, self.doc.more["Harbor_Landscape"].tag
        self.look()
        self.read()
        first = self.window.results()
        model = self.window.set_owner("Harbor_Landscape", "theirs")
        self.assertEqual((self.links(model)["Harbor_Landscape"], self.cause_of(model, tag)[0], self.window.read != set()), (("theirs", "You said so. Same Organization Name as this project: Quill & Moor. But its worksets aren't named like this project's: Grading, Paving."), "foreign", True),
                         "what was read stays read")
        self.assertEqual([link["name"] for link in model["links"]], [link["name"] for link in first["links"]], "it stays where it was")
        self.assertNotEqual(model["revision"], first["revision"])
        with self.assertRaisesRegex(ValueError, "The list has changed"):
            self.window.act("delete", [each.UniqueId for each in doc.lost], first["revision"])
        self.assertEqual(self.act("delete", *doc.lost, model=self.window.results())["status"], "success")
        self.assertIsNone(self.cause_of(self.window.set_owner("Harbor_Landscape", "ours"), tag))
        for name, whose in (("Harbor_Landscape", ""), ("Harbor_Landscape", "mine"), ("SURVEY", "ours"), ("", "ours")):
            with self.assertRaisesRegex(ValueError, "no longer in the list"):
                self.window.set_owner(name, whose)

    def test_an_answer_before_anything_was_looked_at(self):
        self.window.start("sheets")
        with self.assertRaisesRegex(ValueError, "not been looked at yet"):
            self.window.set_owner("ARCH", "ours")

    def test_what_is_remembered(self):
        doc = self.doc
        self.look()
        self.window.set_owner("ARCH", "theirs")
        self.window.set_owner("Harbor_FFE", "theirs")
        self.assertEqual([self.again()[name] for name in ("ARCH", "Harbor_FFE")],
                         [("theirs", "You said so."), ("theirs", "You said so. The guess was your firm's: its worksets are named like this project's: QM-Furniture, QM-Lighting.")])
        self.assertEqual([link["name"] for link in self.window.results()["links"] if link["asked"]], ["Harbor_Landscape"], "nobody asks about ARCH again")
        self.assertEqual(self.init["scope"], "sheets")
        doc.central = "\\\\server\\Harbor.rvt"
        self.assertEqual(self.again()["ARCH"][0], "", "another project, as far as anybody can tell")
        self.window.set_owner("ARCH", "ours")
        doc.PathName = "D:\\Local\\Harbor_someone.rvt"
        self.assertEqual(self.again()["ARCH"][0], "ours", "another copy of the same central model")
        doc.central = ""
        self.assertEqual(self.again()["ARCH"][0], "", "a detached copy that was saved: there is no central model, so it is known by its file")
        self.window.set_owner("ARCH", "ours")
        self.assertEqual(self.again()["ARCH"][0], "ours")
        doc.cloud = ("p", "m")
        self.assertEqual(self.again()["ARCH"][0], "")
        self.window.set_owner("ARCH", "theirs")
        self.assertEqual(self.again()["ARCH"][0], "theirs")
        doc.cloud = ("p", "n")
        self.assertEqual(self.again()["ARCH"][0], "")
        doc.cloud, doc.central, doc.PathName = None, None, "C:\\PROJECTS\\Harbor\\Harbor Library.rvt"
        self.assertEqual(self.again()["ARCH"][0], "theirs", "the file that it began with")
        self.assertEqual(self.script.logged, [])

    def test_a_project_that_was_never_saved(self):
        self.doc.PathName = ""
        self.look()
        self.window.set_owner("ARCH", "theirs")
        model = self.look()
        self.assertEqual((self.links(model)["ARCH"], model["keeps"]), (("theirs", "You said so."), False), "as long as the window is open")
        self.assertEqual(self.again()["ARCH"][0], "")
        self.doc.PathName = "C:\\New.rvt"
        self.assertTrue(self.window.set_owner("ARCH", "theirs")["keeps"], "it was saved meanwhile")
        self.assertEqual(self.again()["ARCH"][0], "theirs")

    def test_what_cant_be_read(self):
        """A guess is never worth a list."""
        def refuse(*_):
            raise RuntimeError("No.")
        with mock.patch.object(type(self.doc), "ProjectInformation", property(refuse, lambda *_: None), create=True), mock.patch.object(self.script.reader, "key_of", refuse):
            links = self.links(self.look())
            self.window.set_owner("ARCH", "ours")
        self.assertEqual((links["Harbor_AOR_0101880"], links["Harbor_FFE"][0]), (("theirs", "Its worksets aren't named like this project's: Core, Shell."), "ours"))
        self.assertIn("Tag Doctor: the organization of Harbor_AOR_0101880 can't be read: No.", self.script.logged)
        self.assertEqual(self.again()["ARCH"][0], "", "nobody can tell which project it was")

    def test_worksets_of_a_link_that_isnt_shared(self):
        for name in ("Harbor_FFE", "Harbor_Landscape"):
            self.doc.more[name].source.IsWorkshared = False
        links = self.links(self.look())
        self.assertEqual((links["Harbor_FFE"], links["Harbor_Landscape"]), (("", "Nothing to go by."), ("ours", "Same Organization Name as this project: Quill & Moor.")))

    def test_a_link_that_is_there_twice(self):
        """One file, so one answer."""
        doc, aor = self.doc, self.doc.more["Harbor_AOR_0101880"]
        second = revit.RevitLinkInstance(doc, "Harbor_AOR_0101880", aor.source, XYZ(0, 900, 0))
        tag = self.tag("MaterialTags", "lobby", [Reference(aor.wall, second, 1)], shows=(MARK,))
        self.look()
        self.read()
        model = self.window.results()
        self.assertEqual(len(model["links"]), 5)
        self.assertEqual([len(cause["rows"]) for cause in model["causes"] if cause["finding"] == "foreign"], [2])
        self.assertIsNone(self.cause_of(self.window.set_owner("Harbor_AOR_0101880", "ours"), tag))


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
            ("lost", "What they were on is gone."): ids(*doc.lost), ("lost", NEAR): ids(doc.beside), ("nothing", "What they are on has no Mark (Doors)." + OR_OLD): ids(*doc.no_mark), ("nothing", STALE): ids(doc.old),
            ("part", "Room 104 has no Name."): ids(doc.room_tags[3]), ("place", "Room 102 Office isn't placed."): ids(doc.room_tags[1]), ("place", "Room 103 Closet isn't enclosed."): ids(doc.room_tags[2]),
            ("place", "They are outside their room."): ids(doc.room_tags[4]), ("typed", "Text notes that say PT-1, the Mark of the material Paint - White."): ids(doc.typed),
            ("typed", "Text notes that say MT-29, the Mark of the material Brass."): ids(doc.cover),
            ("hidden", "They are hidden in their view, with Hide in View."): ids(doc.hidden), ("hidden", "They lie outside the annotation crop of their view."): ids(doc.cropped)})
        self.assertEqual((model["wrong"], model["fine"], model["checked"], model["changed"]), (10, 4, 21, False), "two doors, one in a link, and a room are fine")
        self.assertEqual([row["on"] for row in self.window.model["rows"] if row["id"] in ids(doc.hidden)], ["Single Flush : 36 x 84, Mark 101"], "somebody who wants to know why it is hidden asks for it")
        self.assertEqual([row["on"] for row in self.window.model["rows"] if row["id"] in ids(doc.old)], ["Single Flush : 36 x 84, Mark 105"])
        revit.Material(doc, "Accent", "PT-1")
        revit.Material(doc, "Zinc", "PT-1")
        self.assertIn(("typed", "Text notes that say PT-1, the Mark of the material Accent."), self.causes(self.look()), "the first of three with the same mark")
        self.assertEqual(model["reading"], {"tags": 5, "sheets": 1, "time": "less than a minute", "more": 0, "views": 0, "time_all": "less than a minute"})
        self.assertEqual(self.cause_of(model, doc.beside)[2:], ("reattach", "Beside it: Single Flush : 30 x 84, Mark 106"))
        self.assertEqual(self.doc.events, [], "nothing is changed")
        self.assertEqual([(cause["views"], cause["time"]) for cause in model["causes"][:2]], [(2, "less than a minute"), (1, "less than a minute")])

    def test_where_it_looks(self):
        doc = self.doc
        self.assertEqual([self.look(scope)["checked"] for scope in ("sheets", "active", "all")], [21, 13, 22])
        doc.cropped.head = XYZ(0, 100.2, 0)
        self.assertIsNone(self.cause_of(self.look(), doc.cropped), "a hair outside the crop, which Revit still shows")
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

    def test_a_plan_in_parts_on_two_sheets(self):
        """Each part shows its own tags, and has to be drawn for them."""
        doc = self.doc
        whole = doc.views["whole"] = View(doc, "Level 3")
        parts = [View(doc, "Level 3 - " + name, primary=whole) for name in ("North", "South", "East")]
        for part, frame, annotation in zip(parts, ((0, 100, 0, 100), (100, 200, 0, 100), (200, 300, 0, 100)), (True, False, True)):
            part.frame, part.annotation = frame, annotation
        sheets = [revit.ViewSheet(doc, number, "Level 3", [part]) for number, part in (("A-104", parts[1]), ("A-103", parts[0]))]
        tags = [self.tag("MaterialTags", "whole", [Reference(doc.wall, None, 1)], (x, 50, 0), (MARK,)) for x in (50, 150, 250, 350)]
        door = self.tag(view="whole", on=[doc.doors[2]], head=(150, 60, 0))
        note = revit.TextNote(doc, whole, "PT-1", (150, 60.2, 0))
        far = revit.TextNote(doc, whole, "PT-1", (250, 20, 0))
        model = self.look()
        self.assertEqual((model["checked"], model["reading"]["sheets"]), (24, 3), "what is in none of the parts on sheets prints nowhere")
        row = next(row for row in self.window.model["rows"] if row["id"] == door.UniqueId)
        self.assertEqual((row["sheet"], row["view"], row["finding"], self.cause_of(model, far), self.cause_of(model, note)), ("A-104", "Level 3 - South", "covered", None, None))
        self.assertEqual(self.read(), ["A-103 Level 3", "A-104 Level 3", "A-601 Lobby Elevations"])
        model = self.window.results()
        self.assertIsNone(model["reading"])
        rows = {row["id"]: (row["finding"], row["sheet"]) for row in self.window.model["rows"]}
        self.assertEqual([rows.get(tag.UniqueId) for tag in tags], [("nothing", "A-103"), ("nothing", "A-104"), None, None])
        self.window.go_to(door.UniqueId, True)
        self.assertEqual((self.ui.active, self.ui.picked), (sheets[0], sheets[0].ports))
        self.window.go_to(door.UniqueId)
        self.assertEqual(self.ui.active, parts[1])
        self.ui.active = sheets[1]
        self.assertEqual(self.look("active")["checked"], 1, "only what is on this sheet")
        everything = {row["id"]: row["view"] for row in (self.look("all"), self.window.model)[1]["rows"]}
        self.assertEqual([everything.get(tag.UniqueId) for tag in tags], ["Level 3 - North", "Level 3 - South", "Level 3", "Level 3"])
        cause = next(cause for cause in self.window.results()["causes"] if any(row["id"] == tags[0].UniqueId for row in cause["rows"]))
        rows = [row for row in cause["rows"] if row["view"].startswith("Level 3")]
        self.assertEqual((len(rows), {row["owner"] for row in rows}, cause["views"]), (2, {str(whole.Id.Value)}, len({row["owner"] for row in cause["rows"]})), "a refresh opens the whole plan, once")

    def test_parts_of_a_plan_that_overlap(self):
        """A tag prints where it is shown, and that part has to be drawn for it."""
        doc = self.doc
        whole = doc.views["whole"] = View(doc, "Level 3")
        parts = [View(doc, "Level 3 - " + name, primary=whole) for name in ("North", "South")]
        for part, frame in zip(parts, ((0, 100, 0, 100), (50, 200, 0, 100))):
            part.frame = frame
        for number, part in zip(("A-103", "A-104"), parts):
            revit.ViewSheet(doc, number, "Level 3", [part])
        tag = self.tag("MaterialTags", "whole", [Reference(doc.wall, None, 1)], (75, 50, 0), (MARK,))
        self.look()
        self.assertEqual(next(row for row in self.window.model["rows"] if row["id"] == tag.UniqueId)["sheet"], "A-103")
        parts[0].hides = [tag.Id.Value]
        self.ui.ActiveView = whole
        model = self.look()
        row = next(row for row in self.window.model["rows"] if row["id"] == tag.UniqueId)
        self.assertEqual((row["sheet"], row["finding"], model["reading"]["sheets"]), ("A-104", "unread", 2), "the whole plan is open, and prints nowhere")
        parts[1].hides = [tag.Id.Value]
        self.assertEqual(self.cause_of(self.look(), tag)[0], "hidden")

    def test_what_a_view_did_not_show_is_known_when_it_is_closed_again(self):
        """Two parts of a plan show the place of a tag, and a filter turns it off in the first, which only shows once it is drawn."""
        doc = self.doc
        whole = doc.views["whole"] = View(doc, "Level 3")
        parts = [View(doc, "Level 3 - " + name, primary=whole) for name in ("North", "South")]
        for part in parts:
            part.frame = (0, 200, 0, 100)
        for number, part in zip(("A-103", "A-104"), parts):
            revit.ViewSheet(doc, number, "Level 3", [part])
        tag, other = [self.tag("MaterialTags", "whole", [Reference(doc.wall, None, 1)], (at, 50, 0), (MARK,)) for at in (75, 90)]
        parts[0].off = [tag.Id.Value]
        self.look()
        self.assertEqual(self.read(), ["A-103 Level 3", "A-601 Lobby Elevations"])
        sheets = lambda: dict((row["id"], (row["sheet"], row["finding"])) for row in self.window._model()["rows"])
        self.assertEqual((sheets()[tag.UniqueId], sheets()[other.UniqueId]), (("A-104", "unread"), ("A-103", "nothing")))
        self.assertEqual(self.read(), ["A-104 Level 3"])
        self.assertEqual(sheets()[tag.UniqueId], ("A-104", "nothing"), "not back on the first")
        self.look()
        self.assertEqual(sheets()[tag.UniqueId], ("A-104", "nothing"), "nor when somebody looks again")
        parts[0].off = []
        self.change()
        self.look()
        self.assertEqual(sheets()[tag.UniqueId], ("A-103", "unread"), "until something changes")
        self.ui.ActiveView = parts[0]
        parts[0].off = [tag.Id.Value]
        self.look()
        parts[0].off = []
        self.look()
        self.assertEqual(sheets()[tag.UniqueId][0], "A-103", "an open view is asked each time")

    def test_a_note_that_revit_does_not_show_covers_nothing(self):
        doc = self.doc
        doc.views["lobby"].off = [doc.cover.Id.Value]
        self.look()
        self.read()
        self.assertEqual(self.cause_of(self.window.results(), doc.material_tags[4])[:2], ("nothing", "The material Default Wall has no Mark."), "it is only known once the sheet is open")
        self.use(revit.project())
        doc = self.doc
        self.look()
        self.window.read_start()
        self.window.open_next()
        del doc.elements[doc.cover.Id.Value]
        self.window.read_open()
        self.assertEqual((self.cause_of(self.window.results(), doc.material_tags[4])[0], self.script.logged), ("nothing", []), "or it is gone meanwhile")

    def test_it_goes_in_steps(self):
        with mock.patch.object(self.script.time, "time", side_effect=range(1000)):
            self.assertEqual(self.window.start("sheets"), {"of": 21})
            with self.assertRaisesRegex(ValueError, "not been looked at yet"):
                self.window.results()
            self.assertEqual([self.window.go_on() for _ in range(2)], [{"done": 1, "of": 21, "finished": False}, {"done": 2, "of": 21, "finished": False}])
            self.window.start("active")
            steps = [self.window.go_on()]
            while not steps[-1]["finished"]:
                steps.append(self.window.go_on())
        self.assertEqual((steps[-1], self.window.results()["checked"]), ({"done": 13, "of": 13, "finished": True}, 13))
        self.assertGreater(len(steps), 16, "what could be beside a tag, and the notes, are steps of their own")
        self.assertEqual(self.window.go_on()["finished"], True, "asked once more")

    def test_no_tags_at_all(self):
        for tag in [each for each in self.doc.all() if isinstance(each, (revit.Tag, revit.TextNote))]:
            del self.doc.elements[tag.Id.Value]
        model = self.look()
        self.assertEqual((model["checked"], model["causes"], model["reading"]), (0, [], None))

    def test_a_tag_that_is_gone_or_broken_costs_the_others_nothing(self):
        broken, gone = self.doc.fine
        real = self.script.reader.look
        with mock.patch.object(self.script.reader, "look", lambda project, tag, shown: 1 / 0 if tag is broken else real(project, tag, shown)):
            self.window.start("sheets")
            gone.IsValidObject = False
            while not self.window.go_on()["finished"]:
                pass
            model = self.window.results()
        self.assertEqual((model["checked"], self.cause_of(model, broken)[:2]), (20, ("unknown", "Revit doesn't tell anything about them.")))
        for name, tag, causes in (("beside", self.doc.beside, ("lost", "What they were on is gone.")), ("look_at_note", self.doc.typed, None)):
            with mock.patch.object(self.script.reader, name, side_effect=RuntimeError("No.")):
                found = self.cause_of(self.look(), tag)
            self.assertEqual(found and found[:2], causes)

    def test_what_is_no_tag(self):
        self.look()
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
        self.assertEqual(self.one(tag)[1:3], ("What they are on has no Type Mark (Furniture)." + OR_OLD, "refresh"), "it may be the Mark that it shows")
        self.say(kind, **{TYPE_MARK: "F1"})
        self.assertIsNone(self.one(tag))
        bench.said = {}
        self.say(kind, **{TYPE_MARK: ""})
        self.assertEqual(self.one(tag)[1], "What they are on has no Type Mark (Furniture).", "one that it has no room for isn't empty")

    def test_a_link(self):
        doc, tag = self.doc, self.doc.in_link
        self.say(doc.linked_door, **{MARK: ""})
        self.assertEqual(self.one(tag)[1], "What they are on has no Mark (Doors)." + OR_OLD)
        doc.link.source, doc.GetElement(doc.link.kind).loaded = None, False
        model = self.look("all")
        self.assertEqual(self.cause_of(model, tag)[:2], ("unknown", "They are on something in ARCH, a link that isn't loaded."))
        self.assertEqual(self.cause_of(model, doc.lost[0])[:2], ("unknown", "They are on something in ARCH, a link that isn't loaded."), "it may be there again")
        doc.link.source, doc.GetElement(doc.link.kind).loaded = doc.architect, True
        del doc.elements[doc.link.Id.Value]
        with mock.patch.object(IndependentTag, "GetTaggedReferences", lambda tag: list(tag.on)), mock.patch.object(IndependentTag, "TagText", "?"):
            for orphaned, found in ((True, ("lost", "What they were on is gone.", "delete")), (False, ("unknown", UNSAID, ""))):
                with mock.patch.object(IndependentTag, "IsOrphaned", orphaned):
                    self.assertEqual(self.one(tag)[:3], found, "the link itself is gone")

    def test_a_tag_without_anything_while_a_link_is_not_loaded(self):
        tag = self.doc.lost[0]
        revit.RevitLinkInstance(self.doc, "STRUCT", None)
        self.assertEqual(self.one(tag)[:2], ("unknown", "They are on nothing now, while a link isn't loaded: they could belong in there."))

    def test_links_inside_links(self):
        doc = self.doc
        kind = revit.RevitLinkType(doc, "STRUCT.rvt")
        kind.loaded = False
        self.assertEqual(self.one(doc.lost[0])[:2], ("unknown", "They are on nothing now, while a link isn't loaded: they could belong in there."), "no link of this project, but of one of its links")
        kind.loaded = True
        inner = revit.RevitLinkInstance(doc.architect, "INTERIORS", revit.Document("INTERIORS"))
        why = ("unknown", "They are on something in a link inside ARCH. Revit doesn't tell a tool more about those.")
        self.assertEqual(self.one(doc.lost[0])[0], "lost", "an overlay is not part of this project")
        doc.architect.GetElement(inner.kind).AttachmentType = "Attachment"
        self.assertEqual(self.one(doc.lost[0])[:2], ("unknown", "They are on nothing now, and ARCH brings links of its own along: they could belong in there."))
        room = revit.SpatialElement(doc.architect, "900", "Shaft", (0, 0))
        tag = revit.RoomTag(doc, doc.kinds["RoomTags"], doc.views["first"], [Reference(room, doc.link)], (400, 0, 0), (NAME,))
        self.assertIsNone(self.one(tag))
        del doc.architect.elements[room.Id.Value]
        self.assertEqual(self.one(tag)[0], "unknown", "Revit doesn't say in which link the room was")
        self.assertEqual(self.one(self.tag(on=[Reference(inner, doc.link)], keeps="?"))[:2], why)
        with mock.patch.object(IndependentTag, "GetTaggedReferences", lambda tag: list(tag.on)):
            self.assertEqual(self.one(doc.lost[0])[:2], why, "Revit names something that ARCH doesn't have itself")

    def test_nothing_is_lost_without_revit_saying_so(self):
        doc = self.doc
        why = ("unknown", UNSAID, "")
        for orphaned, on in ((False, doc.fine[0]), (True, doc.fine[0]), (False, doc.lost[0])):
            with mock.patch.object(IndependentTag, "GetTaggedReferences", lambda tag: []), mock.patch.object(IndependentTag, "IsOrphaned", orphaned), mock.patch.object(IndependentTag, "TagText", "101"):
                self.assertEqual(self.one(on)[:3], why, "what it is on by its number is still there" if orphaned else "it isn't called orphaned")
        with mock.patch.object(IndependentTag, "GetTaggedElementIds", side_effect=revit.Refusal("No.")):
            self.assertEqual(self.one(doc.lost[0])[:3], why, "nobody knows whether something is left")
        self.assertEqual(self.one(doc.lost[0])[0], "lost")
        self.assertEqual(next(row["on"] for row in self.window.model["rows"] if row["id"] == doc.lost[0].UniqueId), "", "its title says that it is gone")
        with mock.patch.object(IndependentTag, "GetTaggedReferences", lambda tag: list(tag.on)):
            self.assertEqual(self.one(doc.lost[0])[0], "lost", "Revit names what is gone, and says that it is")
            site = revit.Document("SITE")
            revit.RevitLinkInstance(doc, "SITE", site)
            site.GetElement(revit.RevitLinkInstance(site, "SURVEY", revit.Document("SURVEY")).kind).AttachmentType = "Attachment"
            self.assertEqual(self.one(doc.lost[0])[0], "lost", "it was in ARCH, so what another link brings along doesn't matter")
            doc.link, doc.architect = doc.link, doc.architect
            del doc.elements[max(key for key, each in doc.elements.items() if isinstance(each, revit.RevitLinkInstance))]
            with mock.patch.object(IndependentTag, "IsOrphaned", False):
                self.assertEqual(self.one(doc.lost[0])[:3], why, "and here it doesn't say so")
        del doc.elements[doc.rooms[0].Id.Value]
        self.assertEqual(self.one(doc.room_tags[0])[:3], ("lost", "What they were on is gone.", "delete"))
        with mock.patch.object(revit.SpatialElementTag, "IsOrphaned", False):
            self.assertEqual(self.one(doc.room_tags[0])[:3], why, "the same of a room")

    def test_a_workset_that_is_closed_somewhere(self):
        """Revit may give no reference at all for what is on it."""
        for source in (self.doc, self.doc.architect):
            self.use(revit.project())
            source = self.doc if source.Title == "Harbor Library" else self.doc.architect
            source.IsWorkshared, source.worksets = True, [revit.Workset("Core", False)]
            model = self.look()
            self.assertEqual([self.cause_of(model, tag)[:3] for tag in self.doc.lost + [self.doc.beside]], [("unknown", CLOSED, "")] * 3)
            del self.doc.elements[self.doc.rooms[0].Id.Value]
            self.assertEqual(self.one(self.doc.room_tags[0])[:2], ("unknown", CLOSED))

    def test_worksets_that_are_closed(self):
        """An element on one could look as if it were gone."""
        why = ("unknown", CLOSED)
        for source in (self.doc, self.doc.architect):
            source.IsWorkshared, source.worksets = True, [revit.Workset("Shell"), revit.Workset("Core", False)]
        door, tag = self.doc.doors[0], self.doc.fine[0]
        del self.doc.elements[door.Id.Value]
        with mock.patch.object(IndependentTag, "GetTaggedReferences", lambda tag: list(tag.on)), mock.patch.object(IndependentTag, "TagText", "?"):
            model = self.look()
            self.assertEqual([self.cause_of(model, each)[:2] for each in (tag, self.doc.lost[0])], [why, why], "here, and in a link")
            with mock.patch.object(IndependentTag, "IsOrphaned", False):
                model = self.look()
            self.assertEqual([self.cause_of(model, each)[:2] for each in (tag, self.doc.lost[0])], [why, why], "whatever Revit calls them")
            self.doc.IsWorkshared = self.doc.architect.IsWorkshared = False
            self.assertEqual(self.cause_of(self.look(), self.doc.lost[0])[0], "lost", "only a project that is shared has worksets that count")
            self.doc.IsWorkshared = self.doc.architect.IsWorkshared = True
            for source in (self.doc, self.doc.architect):
                source.worksets = source.worksets[:1]
            model = self.look()
            self.assertEqual([self.cause_of(model, each)[:2] for each in (tag, self.doc.lost[0])], [("unknown", UNSAID), ("lost", "What they were on is gone.")], "all are open")

    def test_a_tag_on_several(self):
        doc = self.doc
        gone = Reference(types.SimpleNamespace(Id=revit.ElementId(987654)), doc.link)
        tag = self.tag(on=[doc.doors[0], gone])
        self.assertTrue(tag.IsOrphaned)
        tag.head = self.doc.beside.head
        self.assertEqual(self.one(tag)[:3], ("lost", "They were on several elements, and some are gone.", ""), "Revit only names the one that is left")
        self.assertIsNone(self.window.tags[tag.UniqueId]["near"], "though a door without a tag stands beside it")
        tag.keeps = "101"
        self.one(tag)
        self.assertEqual(next(row["on"] for row in self.window.model["rows"] if row["id"] == tag.UniqueId), "Single Flush : 36 x 84, Mark 101, something that is gone", "also when it prints right")
        with mock.patch.object(IndependentTag, "GetTaggedReferences", lambda tag: list(tag.on)), mock.patch.object(IndependentTag, "IsOrphaned", False):
            self.one(tag)
        self.assertEqual(next(row["on"] for row in self.window.model["rows"] if row["id"] == tag.UniqueId), "Single Flush : 36 x 84, Mark 101, something that is gone", "or when Revit names what is gone")
        tag = self.tag(on=[doc.doors[0], doc.doors[1], gone])
        self.assertEqual(self.one(tag)[:3], ("lost", "They were on several elements, and some are gone.", ""))

    def test_materials(self):
        doc, wall = self.doc, self.doc.wall
        values = (MARK, DESCRIPTION)
        for faces, materials, on, title in (
                ({0: 1}, (0, 1, 2), 0, "The material Default Wall has no Mark."), ({}, (1,), 9, "The material Default Wall has no Mark."), ({}, (0, 2, 3), 9, "What they point at has several materials, and no Description here: The material Drink Rail Face."),
                ({}, (1, 2), 9, SEVERAL + "The material Default Wall."), ({}, (0,), 9, STALE), ({}, (), 9, "What they point at has no material of its own."),
                ({0: None}, (1,), 0, "What they point at has no material of its own.")):
            wall.faces, wall.materials = {key: doc.materials[place] if place is not None else None for key, place in faces.items()}, [doc.materials[place].Id for place in materials]
            tag = self.tag("MaterialTags", on=[Reference(wall, None, on)], shows=values)
            tag.drawn_text = "?"
            self.assertEqual(self.one(tag)[1], title, (faces, materials))
        painted = self.tag("MaterialTags", on=[Reference(wall, None, 0)], shows=values)
        wall.faces, wall.painted, painted.drawn_text = {0: doc.materials[1]}, {0: doc.materials[2]}, "?"
        self.assertEqual(self.one(painted)[1], "The material Drink Rail Face has no Description.", "the paint, and not what is under it")
        wall.faces, wall.materials = {}, [each.Id for each in doc.materials]
        other = revit.Material(doc, "Tile", "T-1", "")
        wall.materials.append(other.Id)
        tag.drawn_text = "MT-73003?"
        self.assertEqual(self.one(tag)[:2], ("part", "What they point at has several materials, and no Description here: The material Drink Rail Face."), "the one whose mark it prints")
        tag.drawn_text = "?"
        doc.materials[0].said = {MARK: "", DESCRIPTION: ""}
        self.assertEqual(self.one(tag)[1:3], (SEVERAL + "The material Default Wall, The material Paint - White.", "refresh"))
        direct = self.tag("MaterialTags", on=[doc.materials[1]], shows=values)
        direct.drawn_text = "?"
        self.assertEqual(self.one(direct)[1], "The material Default Wall has no Mark.")

    def test_keynotes(self):
        doc = self.doc
        kind = revit.FamilySymbol(doc, "Bench", "Oak", "Furniture", **{KEYNOTE: "", TYPE_MARK: "F1"})
        bench = Thing(doc, kind, (300, 0), **{MARK: ""})
        tag = self.tag("KeynoteTags", on=[bench], shows=(KEYNOTE,))
        tag.keeps = "?"
        self.assertEqual(self.one(tag)[1], "What they are on has no Keynote (Furniture).")
        self.say(kind, **{KEYNOTE: "12 50 00"})
        self.assertEqual(self.one(tag)[1:3], (STALE, "refresh"))
        far = self.tag("KeynoteTags", "lobby", [doc.materials[0]], keeps="")
        model = self.look()
        self.assertEqual((self.cause_of(model, far), model["counts"]["unread"]), (None, 6), "it could be of a material, so it is read with those")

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
        doc.warnings = [("SomethingElse", [doc.rooms[2].Id])]
        self.assertEqual(self.one(tags[2])[1], "Room 103 Closet isn't enclosed.")
        doc.warnings = [("RoomsInSameRegionRooms", [doc.rooms[2].Id])]
        self.assertEqual(self.one(tags[2])[1], "Room 103 Closet shares its walls with another one.")
        tags[4].HasLeader = True
        self.assertIsNone(self.one(tags[4]), "a tag with a leader may be anywhere")
        self.say(doc.rooms[3], **{NAME: "", NUMBER: ""})
        self.assertEqual(self.one(tags[3])[:2], ("nothing", "Room has no Name and no Number."))
        del doc.elements[doc.rooms[0].Id.Value]
        self.assertEqual(self.one(tags[0])[:3], ("lost", "What they were on is gone.", "delete"))
        linked = revit.SpatialElement(doc.architect, "900", "Shaft", (0, 0), area=0.0)
        tag = revit.RoomTag(doc, doc.kinds["RoomTags"], doc.views["first"], [Reference(linked, doc.link)], (400, 0, 0), (NAME,))
        doc.warnings = [("RoomsInSameRegionRooms", [linked.Id])]            # another room, with the same number here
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
        self.assertEqual(self.one(tag)[0], "hidden", "that was found out before somebody isolated something for a moment")
        self.change()
        self.assertEqual(self.one(tag)[0], "nothing", "and now nobody can tell")
        first.isolates = False
        part = View(doc, "Level 1 - North", primary=first)
        self.assertEqual(self.one(tag)[0], "nothing", "a dependent view may show it")
        self.assertEqual(self.cause_of(self.look(), tag)[0], "hidden", "but that one is on no sheet")
        part.primary = None
        self.ui.open = [doc.views["second"].Id]
        self.change()
        self.assertEqual(self.one(tag)[0], "nothing", "nobody knows what a view shows that isn't drawn")
        first.turned_off = ("DoorTags",)
        self.assertEqual(self.one(tag)[1], "Revit doesn't draw them in their view: turned off in Visibility/Graphics, by a filter or by a phase.", "but whether a category is turned off")

    def test_tags_that_revit_says_nothing_about(self):
        tag = self.doc.fine[0]
        with mock.patch.object(IndependentTag, "GetTaggedReferences", side_effect=revit.Refusal("The tag has no behavior.\nat line 1")):
            self.assertEqual(self.one(tag)[:2], ("unknown", "Revit doesn't tell anything about them (The tag has no behavior)."))
        with mock.patch.object(IndependentTag, "TagText", mock.PropertyMock(side_effect=revit.Refusal("The tagging element is in the link."))):
            self.assertEqual(self.one(tag)[:2], ("unknown", "Revit doesn't say what they print."))
        with mock.patch.object(IndependentTag, "TagHeadPosition", mock.PropertyMock(side_effect=revit.Refusal("No head."))):
            self.assertIsNone(self.one(tag), "one without a head can't be outside a crop or under a note")
            self.doc.views["first"].frame = (0, 1, 0, 1)
            self.assertIsNone(self.one(tag))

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
        here = Thing(doc, doc.door_kind, (60, 0), **{MARK: "108"})
        self.assertEqual(self.one(tag)[1], "What they were on is gone.", "so one that is here needn't be the only one")
        doc.link.source = None
        self.assertEqual(self.one(tag)[0], "unknown")
        self.assertEqual(self.script.logged, [], "none of this is a surprise")
        doc.link.source = doc.architect
        del doc.elements[here.Id.Value]
        with mock.patch.object(self.script.reader, "_collected", side_effect=revit.BadArgument("viewId is not valid for element iteration.")):
            doc.year = 2026
            self.assertEqual(self.one(tag)[1], "What they were on is gone.")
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

    def test_what_was_read_stays_read_until_something_changes(self):
        self.look()
        self.read()
        self.assertIsNone(self.look()["reading"])
        self.window.project_changed(None, types.SimpleNamespace(GetDocument=lambda: self.doc))
        self.assertEqual(self.look()["reading"]["tags"], 5)
        self.read()
        with mock.patch.object(IndependentTag, "worked_out", lambda tag: "?"):
            self.window.project_changed(None, types.SimpleNamespace(GetDocument=lambda: self.doc))
            self.look()
            self.read()
            model = self.window.results()
            self.window.act("refresh", [self.doc.material_tags[3].UniqueId], model["revision"])
        self.assertEqual(self.window.results()["reading"]["tags"], 1)
        self.assertEqual(self.look()["reading"]["tags"], 1, "only that one was out of its place")

    def test_a_material_tag_that_was_not_moved_is_still_read(self):
        with mock.patch.object(IndependentTag, "worked_out", lambda tag: "?"):
            self.look()
            self.read()
            one, other = self.doc.material_tags[3], self.doc.material_tags[0]
            one.GroupId = revit.ElementId(9)
            done = self.act("refresh", one, other, model=self.window.results())
        self.assertEqual((done["summary"], done["unread"], [row["reason"] for row in done["rows"]]), ("Refreshed 1 of 2 tags", 1, ["It is in a group. Edit the group in Revit."]))
        self.assertEqual(self.cause_of(self.window.results(), one)[0], "nothing")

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

    def test_when_the_view_to_go_back_to_is_gone(self):
        self.look()
        self.window.read_start()
        self.window.open_next()
        del self.doc.elements[self.doc.views["first"].Id.Value]
        self.window.read_stop()
        self.assertEqual((self.ui.log, self.ui.active), (["open Lobby Elevations"], self.doc.sheets[2]), "the active view isn't closed")

    def test_when_the_user_is_in_a_view_on_a_sheet(self):
        """Revit names that view as the open one, and the sheet once another view is opened."""
        doc = self.doc
        for sheet, view, log in ((doc.sheets[0], doc.views["first"], ["open Lobby Elevations", "open Level 1", "close Lobby Elevations"]), (doc.sheets[2], doc.views["lobby"], ["open Lobby Elevations"])):
            self.look("all")
            self.ui.log = []
            for tag in doc.material_tags:
                tag.drawn_text = None
            self.ui.open, self.ui.active, self.window.changed = [doc.views["first"].Id], doc.views["first"], True
            self.look("sheets")
            self.ui.enter(sheet, view)
            self.assertEqual(self.read(), ["A-601 Lobby Elevations"])
            self.assertEqual((self.ui.log, self.ui.active, self.ui.open), (log, sheet, [sheet.Id]), "back on the sheet, which stays open")

    def test_when_the_user_is_in_a_view_on_a_sheet_that_is_read(self):
        """It was open all the time, also when another view is read after it, and when others are open."""
        doc = self.doc
        self.look("all")
        self.ui.enter(doc.sheets[2], doc.views["lobby"])
        self.assertEqual(self.read(True), ["A-601 Lobby Elevations", "Level 1 - Working"])
        self.assertEqual((self.ui.log, self.ui.open), (["open Lobby Elevations", "open Level 1 - Working", "open Lobby Elevations", "close Level 1 - Working"], [doc.sheets[2].Id]))
        self.use(revit.project())
        doc = self.doc
        self.look()
        self.ui.enter(doc.sheets[0], doc.views["first"])
        self.ui.open.insert(0, doc.views["second"].Id)
        self.read()
        self.assertEqual((self.ui.active, self.ui.open), (doc.sheets[0], [doc.views["second"].Id, doc.sheets[0].Id]), "to the sheet, and not to the other one")

    def test_what_the_user_opens_meanwhile_stays_open(self):
        doc = self.doc
        self.look("all")
        self.window.read_start(True)
        self.window.open_next()
        self.ui.open.append(doc.views["working"].Id)
        while not self.window.open_next()["finished"]:
            self.window.read_open()
        self.assertEqual(self.ui.open, [doc.views["first"].Id, doc.views["working"].Id])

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
        self.assertEqual((self.window.read_stop(), self.window.open_next(), self.window.read_open()), ({"stopped": False, "note": ""}, {"finished": True}, {"blank": 0}))

    def test_when_revit_does_not_go_back(self):
        """It says so, after reading and after a refresh."""
        doc = self.doc
        self.look()
        self.window.read_start()
        self.window.open_next()
        self.ui.wont_open = ("Level 1 - Finishes",)
        self.assertEqual((self.window.open_next(), self.window.read_stop()), ({"finished": True}, {"stopped": False, "note": NOT_BACK}))
        self.ui.wont_open = ()
        self.ui.ActiveView = doc.views["second"]
        self.look()
        self.ui.wont_open = ("Level 2 - Finishes",)
        done = self.act("refresh", doc.old)
        self.assertEqual((done["summary"], done["warnings"]), ("Refreshed 1 tag", ["Revit warns: " + NOT_BACK]))
        self.ui.wont_open = ()
        self.look()
        self.read()
        self.assertEqual(self.window.read_stop()["note"], "", "the next one goes well")

    def test_a_view_that_is_open_twice(self):
        """In a window of its own, and activated on a sheet, where the user is."""
        doc = self.doc
        first, sheet = doc.views["first"], doc.sheets[0]
        self.look()
        self.ui.enter(sheet, first)
        self.ui.open.append(first.Id)
        self.read()
        self.assertEqual((self.ui.active, sorted(key.Value for key in self.ui.open)), (sheet, sorted([sheet.Id.Value, first.Id.Value])), "both stay, and the user is on the sheet again")

    def test_stopping_when_the_project_is_not_in_front(self):
        for away in (lambda: setattr(self.ui, "away", True), lambda: setattr(self.doc, "IsValidObject", False)):
            self.use(revit.project())
            self.look()
            self.window.read_start()
            self.window.open_next()
            away()
            self.assertEqual(self.window.read_stop(), {"stopped": True, "note": ""})
            self.assertEqual(self.ui.log, ["open Lobby Elevations"], "nothing more can be done there")

    def test_reading_before_anything_is_open(self):
        self.look()
        self.window.read_start()
        self.assertEqual(self.window.read_open(), {"blank": 0})

    def test_the_list_is_only_made_when_it_is_asked_for(self):
        self.look("all")
        with mock.patch.object(self.script.rules, "build", side_effect=self.script.rules.build) as build:
            self.read(True)
            self.assertEqual(build.call_count, 0)
            self.window.results()
            self.window.results()
            self.assertEqual(build.call_count, 1)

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
        self.assertEqual(self.act("refresh", old), {"status": "success", "summary": "Refreshed 1 tag", "rows": [], "warnings": [], "unread": 0})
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

    def test_refreshing_a_material_tag_that_was_read(self):
        """Its sheet is closed again by then. What it prints afterwards has to be read again."""
        doc, tag = self.doc, self.doc.material_tags[3]
        self.look()
        self.read()
        tag.drawn_text = "?"
        with mock.patch.object(IndependentTag, "worked_out", lambda tag: "?"):
            self.look()
            self.read()
        model = self.window.results()
        self.assertEqual(self.cause_of(model, tag)[2], "refresh")
        done = self.window.act("refresh", [tag.UniqueId], model["revision"])
        self.assertEqual((done["status"], done["unread"], self.ui.open), ("success", 1, [doc.views["first"].Id]))
        model = self.window.results()
        self.assertEqual((model["reading"]["tags"], self.cause_of(model, tag)), (1, None))
        self.read()
        self.assertIsNone(self.cause_of(self.window.results(), tag))

    def test_a_leader_that_does_not_come_back(self):
        """A leader that ends free moves with its tag, and points at something."""
        old = self.doc.old
        old.HasLeader, old.end, old.elbow = True, XYZ(41, 0, 0), XYZ(41, 2, 0)
        self.assertEqual(self.act("refresh", old)["status"], "success")
        self.assertEqual(self.script.reader.plain(old.end), (41, 0, 0))
        old.keeps, old.drifts, before = "?", True, self.everything()
        self.assertEqual(self.act("refresh", old)["warnings"], ["Revit did not put a tag back in its place."])
        self.assertEqual((self.everything(), self.script.reader.plain(old.end)), (before, (41, 0, 0)))

    def test_refreshing_in_the_view_on_a_sheet_that_the_user_is_in(self):
        doc = self.doc
        self.look()
        self.ui.enter(doc.sheets[0], doc.views["first"])
        self.assertEqual(self.act("refresh", doc.old)["status"], "success")
        self.assertEqual((self.ui.active, self.ui.open), (doc.sheets[0], [doc.sheets[0].Id]), "the view had a window of its own for that")

    def test_a_material_tag_in_a_view_that_is_open(self):
        """Revit can have drawn it last while it was out of its place."""
        doc = self.doc
        tag = self.tag("MaterialTags", on=[Reference(doc.wall, None, 0)], shows=(MARK,))
        tag.drawn_text = "?"
        self.assertEqual(self.act("refresh", tag)["status"], "success")
        tag.drawn_text = "PT-1"
        model = self.window.results()
        self.assertEqual((self.cause_of(model, tag), model["reading"]["tags"]), (None, 6), "it isn't believed yet")
        self.assertEqual(self.look()["reading"]["tags"], 6)
        self.read()
        self.assertIsNone(self.window.results()["reading"])

    def test_the_leader_of_a_room_tag(self):
        doc, tag = self.doc, self.doc.room_tags[0]
        tag.keeps, tag.HasLeader, tag.end, tag.elbow = "?", True, XYZ(5, 40, 0), XYZ(5, 42, 0)
        self.assertEqual(self.act("refresh", tag)["status"], "success")
        tag.keeps, tag.drifts = "?", True
        self.assertEqual(self.act("refresh", tag)["warnings"], ["Revit did not put a tag back in its place."])
        self.assertEqual(self.script.reader.plain(tag.end), (5, 40, 0))

    def test_a_leader_that_ends_at_its_element(self):
        old = self.doc.old
        old.HasLeader = True
        self.assertEqual((self.act("refresh", old)["status"], old.TagText), ("success", "105"), "Revit doesn't say where such a leader ends, and nobody has to know")

    def test_a_leader_that_revit_says_nothing_about(self):
        doc, old = self.doc, self.doc.old
        old.HasLeader, old.unsaid = True, True
        done = self.act("refresh", old)
        self.assertEqual([row["reason"] for row in done["rows"]],
                         ["It isn't refreshed, because Revit doesn't say where all of it is (There is no leader end because the tag does not use a free end leader)."])
        self.assertEqual([event for event in doc.events if event.startswith("one step")], [])
        other = self.tag(on=[doc.doors[0]], keeps="?")
        self.assertEqual((self.act("refresh", old, other)["summary"], other.TagText, old.TagText), ("Refreshed 1 of 2 tags", "101", "?"))

    def test_a_tag_that_revit_does_not_say_the_place_of(self):
        old = self.doc.old
        with mock.patch.object(IndependentTag, "TagHeadPosition", mock.PropertyMock(side_effect=revit.Refusal("No head."))):
            self.assertEqual([row["reason"] for row in self.act("refresh", old)["rows"]], ["It isn't refreshed, because Revit doesn't say where all of it is (Revit doesn't say where it is)."])
        real, asked = self.script.writer._all_points, []

        def points(tags, reasons):
            asked.append(tags)
            if len(asked) == 2:
                reasons[old.UniqueId] = "It isn't refreshed."
                return {}
            return real(tags, reasons)
        with mock.patch.object(self.script.writer, "_all_points", points):
            self.assertEqual(self.act("refresh", old)["warnings"], ["Revit did not put a tag back in its place."], "nobody knows whether it is back")
        self.assertEqual(old.TagText, "?")

    def test_going_back_that_fails_is_no_failure(self):
        old, real = self.doc.old, self.script.views.show

        def show(uidoc, view):
            if self.doc.events[-1].startswith("one step"):
                raise RuntimeError("Not now.")
            real(uidoc, view)
        self.look()
        self.ui.ActiveView = self.doc.views["second"]
        with mock.patch.object(self.script.views, "show", show):
            done = self.act("refresh", old)
        self.assertEqual((done["summary"], done["warnings"], old.TagText), ("Refreshed 1 tag", ["Revit warns: Revit did not go back to the view that was open before."], "105"))

    def test_a_tag_that_does_not_move(self):
        doc = self.doc
        group = self.tag("FurnitureTags", on=[doc.doors[0]], keeps="?")
        doc.stays = (group._name,)
        done = self.act("refresh", doc.old, group)
        self.assertEqual((done["status"], done["summary"], [row["reason"] for row in done["rows"]]), ("partial", "Refreshed 1 of 2 tags", ["Revit doesn't move it (The element can not be moved)."]))
        doc.events, self.ui.log = [], []
        self.assertEqual(self.act("refresh", group)["summary"], "Nothing was refreshed")
        self.assertEqual(([event for event in doc.events if event.startswith("one step")], self.ui.log), ([], []), "no view was opened, and there is nothing to undo")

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
        self.assertEqual(self.act("reattach", tag), {"status": "success", "summary": "Reattached 1 tag", "rows": [], "warnings": [], "unread": 0})
        self.assertEqual((tag in doc.all(), tag.on[0].ElementId, tag.head, tag.TagText), (True, doc.free.Id, head, "106"))
        self.assertEqual(doc.events[-1], "one step: Tag Doctor: reattach tags")
        self.assertIsNone(self.cause_of(self.window.results(), tag))

    def test_a_tag_that_jumps_to_its_element(self):
        doc, tag = self.doc, self.doc.beside
        doc.pulls, head = True, tag.head
        self.assertEqual((self.act("reattach", tag)["rows"], tag in doc.all(), tag.head), ([], True, head), "it is put back in its place, and stays itself")

    def test_two_that_could_be_on_the_same(self):
        doc = self.doc
        gone = Reference(types.SimpleNamespace(Id=revit.ElementId(987654)), doc.link)
        second = self.tag(on=[gone], head=(60, -1, 0))
        done = self.act("reattach", doc.beside, second)
        self.assertEqual((done["summary"], [row["reason"] for row in done["rows"]]), ("Reattached 1 of 2 tags", ["Another tag is put on that element already."]))
        self.assertEqual(self.cause_of(self.window.results(), second)[1], "What they were on is gone.")

    def test_a_pinned_tag_stays_itself(self):
        tag = self.doc.beside
        tag.Pinned = True
        self.assertEqual(self.act("reattach", tag)["rows"], [])
        self.assertEqual((tag in self.doc.all(), tag.Pinned, tag.TagText), (True, True, "106"))

    def test_reattach_in_a_link(self):
        doc, tag = self.doc, self.doc.beside
        del doc.elements[doc.free.Id.Value]
        linked = Thing(doc.architect, doc.architect.GetElement(doc.linked_door.kind), (-40, 0), **{MARK: "S2"})
        self.assertEqual(self.act("reattach", tag)["status"], "success")
        self.assertEqual((tag.on[0].ElementId, tag.on[0].LinkedElementId, tag.TagText), (doc.link.Id, linked.Id, "S2"))

    def test_a_tag_that_stays_orphaned_is_made_again(self):
        doc, tag = self.doc, self.doc.beside
        doc.keeps_lost = True
        self.assertEqual([row["note"] for row in self.act("reattach", tag)["rows"]], ["Another tag like it is in its place."])
        self.assertNotIn(tag, doc.all())

    def test_a_pinned_or_hidden_tag_is_not_made_again(self):
        doc, tag = self.doc, self.doc.beside
        doc.never_again, tag.Pinned = True, True
        self.assertEqual([row["reason"] for row in self.act("reattach", tag)["rows"]], ["Revit doesn't put it on another element, and it is pinned, so it isn't replaced by another tag."])
        self.assertEqual((tag in doc.all(), tag.Pinned), (True, True))
        tag.Pinned, doc.views["first"].hides = False, [tag.Id.Value]
        self.assertEqual([row["reason"] for row in self.act("reattach", tag)["rows"]], ["Revit doesn't put it on another element, and it is hidden, so it isn't replaced by another tag."])
        self.assertIn(tag, doc.all())

    def test_a_tag_that_is_made_again_looks_the_same_in_the_parts_of_a_plan(self):
        """A part that is on another sheet can hide it, or show it in another way."""
        doc, tag = self.doc, self.doc.beside
        doc.never_again = True
        part, other = [View(doc, "Level 1 - " + name, primary=doc.views["first"]) for name in ("East", "West")]
        part.hides = [tag.Id.Value]
        self.assertEqual([row["reason"] for row in self.act("reattach", tag)["rows"]], ["Revit doesn't put it on another element, and it is hidden, so it isn't replaced by another tag."])
        part.hides, part.overrides = [], {tag.Id.Value: "gray"}
        self.assertEqual([row["note"] for row in self.act("reattach", tag)["rows"]], ["Another tag like it is in its place."])
        [made] = [each for each in doc.all() if isinstance(each, IndependentTag) and each.on and each.on[0].ElementId == doc.free.Id]
        self.assertEqual([view.overrides[made.Id.Value] for view in (doc.views["first"], part, other)], ["none", "gray", "none"])

    def test_a_tag_that_revit_does_not_put_on_anything_again(self):
        doc, tag = self.doc, self.doc.beside
        doc.never_again, tag.angle, doc.views["first"].overrides = True, 0.5, {tag.Id.Value: "red"}
        done = self.act("reattach", tag)
        self.assertEqual((done["status"], done["summary"], [(row["reason"], row["note"]) for row in done["rows"]]), ("partial", "Reattached 1 tag", [("", "Another tag like it is in its place.")]))
        [made] = [each for each in doc.all() if isinstance(each, IndependentTag) and each.on and each.on[0].ElementId == doc.free.Id]
        self.assertEqual((tag in doc.all(), made.kind, made.OwnerViewId, self.script.reader.plain(made.head), made.angle, doc.views["first"].overrides[made.Id.Value]),
                         (False, tag.kind, tag.OwnerViewId, (60, 1, 0), 0.5, "red"))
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
        self.assertEqual([row["name"] for row in done["rows"]], ["A-101 · Level 1 - Finishes"], "as the list calls it")
        self.assertEqual((done["summary"], [row["reason"] for row in done["rows"]], doc.lost[1] in doc.all()), ("Deleted 1 of 2 tags", ["Revit refused: ElementId cannot be deleted."], False))
        with mock.patch.object(IndependentTag, "AddReferences", lambda tag, references: None), mock.patch.object(IndependentTag, "Create", lambda *args: revit.IndependentTag(doc, doc.kinds["DoorTags"], doc.views["first"], [], (60, 1, 0), (MARK,))):
            self.assertEqual([row["reason"] for row in self.act("reattach", doc.beside)["rows"]], ["Revit did not put it on that element, and on nothing else."])

    def test_delete(self):
        doc = self.doc
        self.assertEqual(self.act("delete", *doc.lost), {"status": "success", "summary": "Deleted 2 tags", "rows": [], "warnings": [], "unread": 0})
        self.assertEqual([tag in doc.all() for tag in doc.lost], [False, False])
        self.assertEqual(self.window.results()["checked"], 19)
        self.use(revit.project())
        doc = self.doc
        doc.lost[0].dependents = [doc.doors[0].Id]
        self.assertEqual([row["reason"] for row in self.act("delete", *doc.lost[:1])["rows"]], ["Something else would go with it (Doors)."])
        self.assertTrue(doc.lost[0] in doc.all() and doc.doors[0] in doc.all())
        nameless = revit.Element(doc, "Something")
        nameless.Category, real = None, revit.Document.Delete
        with mock.patch.object(revit.Document, "Delete", lambda source, key: real(source, key) + real(source, nameless.Id)):
            self.assertEqual([row["reason"] for row in self.act("delete", doc.lost[1])["rows"]], ["Something else would go with it (something without a name)."])
        self.assertIn(nameless, doc.all())
        for dependents in ([nameless.Id], [revit.ElementId(987654)]):
            doc.lost[1].dependents = dependents
            with mock.patch.object(revit.Document, "Delete", lambda source, key: real(source, key) + dependents):
                self.assertEqual([row["reason"] for row in self.act("delete", doc.lost[1])["rows"]], ["Something else would go with it (something without a name)."])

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
        self.assertTrue(self.window.results()["changed"], "nobody knows what is left of it")
        with mock.patch.object(self.script.writer, "one_by_one", side_effect=RuntimeError("It broke.")):
            self.assertEqual(self.act("delete", doc.lost[1])["warnings"], ["Revit stopped the change: It broke."])

    def test_each_tag_is_looked_at_again(self):
        doc = self.doc
        changed = CHANGED
        for change, action, tag, reason in (
                (lambda: doc.elements.pop(doc.lost[0].Id.Value), "delete", doc.lost[0], "It is no longer there."), (lambda: setattr(doc.lost[1], "on", [Reference(doc.doors[0])]), "delete", doc.lost[1], changed),
                (lambda: setattr(doc.old, "keeps", None), "refresh", doc.old, changed), (lambda: Thing(doc, doc.door_kind, (61, 0), **{MARK: "9"}), "reattach", doc.beside, changed)):
            model = self.look()
            change()
            done = self.window.act(action, [tag.UniqueId], model["revision"])
            self.assertEqual((done["status"], [row["reason"] for row in done["rows"]]), ("failed", [reason]))
        kind = revit.FamilySymbol(doc, "Bench", "Oak", "Furniture", **{TYPE_MARK: "F1"})
        tag = self.tag("FurnitureTags", on=[Thing(doc, kind, (300, 0))], keeps="?")
        model = self.look()
        self.assertEqual(self.cause_of(model, tag)[1:3], (STALE, "refresh"))
        self.say(kind, **{TYPE_MARK: ""})
        self.assertEqual([row["reason"] for row in self.act("refresh", tag, model=model)["rows"]], [CHANGED], "it prints wrong all the same, but a refresh is no help now")
        self.assertEqual(doc.events, [], "nothing was begun")

    def test_a_tag_that_was_moved_meanwhile(self):
        doc = self.doc
        for change in (lambda tag: setattr(tag, "head", XYZ(201, 50, 0)), lambda tag: setattr(tag, "HasLeader", True), lambda tag: setattr(tag, "kind", doc.kinds["FurnitureTags"].Id)):
            model = self.look()
            change(doc.lost[0])
            self.assertEqual([row["reason"] for row in self.act("delete", doc.lost[0], model=model)["rows"]], [CHANGED])
            self.assertIn(doc.lost[0], doc.all())

    def test_a_tag_that_was_put_on_something_else_meanwhile(self):
        """Its leader pulled, the same door in another copy of the link, and another one that is gone."""
        doc = self.doc
        again = revit.RevitLinkInstance(doc, "ARCH", doc.architect, XYZ(300, 0, 0))
        led, linked = doc.old, doc.in_link
        led.HasLeader, led.end, linked.keeps = True, XYZ(210, 50, 0), "?"
        gone = [Reference(types.SimpleNamespace(Id=revit.ElementId(number)), doc.link) for number in (987654, 987655)]
        for tag, action, change in ((led, "refresh", lambda: setattr(led, "end", XYZ(211, 50, 0))), (led, "refresh", lambda: setattr(led, "elbow", XYZ(205, 50, 0))),
                                    (linked, "refresh", lambda: setattr(linked, "on", [Reference(doc.linked_door, again)])), (doc.lost[1], "delete", lambda: setattr(doc.lost[1], "on", gone[:1])),
                                    (doc.lost[1], "delete", lambda: setattr(doc.lost[1], "on", gone[1:]))):
            model = self.look()
            self.assertEqual(self.cause_of(model, tag)[2], action)
            change()
            self.assertEqual([row["reason"] for row in self.act(action, tag, model=model)["rows"]], [CHANGED])
        self.assertEqual(doc.events, [])
        for tag, action in ((led, "refresh"), (linked, "refresh"), (doc.lost[1], "delete")):
            self.assertEqual(self.act(action, tag)["status"], "success", "nothing has changed since the new list")

    def test_a_room_tag_that_was_put_on_something_else_meanwhile(self):
        doc = self.doc
        rooms = [revit.SpatialElement(source, "7", "Vault", (0, 0)) for source in (doc, doc.architect)]
        for on in ([Reference(rooms[0])], [Reference(rooms[1], doc.link)]):
            tag = revit.RoomTag(doc, doc.kinds["RoomTags"], doc.views["first"], on, (0, 0, 0), (NAME,), keeps="?")
            tag.HasLeader, tag.end = True, XYZ(1, 1, 0)
            model = self.look()
            self.assertEqual(self.cause_of(model, tag)[1:3], (STALE, "refresh"))
            tag.end = XYZ(2, 1, 0)
            self.assertEqual([row["reason"] for row in self.act("refresh", tag, model=model)["rows"]], [CHANGED])
            model, tag.elbow = self.look(), XYZ(1, 0, 0)
            self.assertEqual([row["reason"] for row in self.act("refresh", tag, model=model)["rows"]], [CHANGED])
            tag.elbow = None
            self.assertEqual(self.act("refresh", tag)["status"], "success")
        tag.keeps, model = "?", None
        model, tag.on = self.look(), [Reference(rooms[1], revit.RevitLinkInstance(doc, "ARCH", doc.architect, XYZ(300, 0, 0)))]
        self.assertEqual([row["reason"] for row in self.act("refresh", tag, model=model)["rows"]], [CHANGED], "the same room in another copy of the link")
        area = revit.SpatialElement(doc, "1", "Retail", (0, 0), category="Areas")
        tag = revit.AreaTag(doc, doc.kinds["AreaTags"], doc.views["first"], [Reference(area)], (0, 0, 0), (NAME,), keeps="?")
        self.assertEqual(self.act("refresh", tag)["status"], "success")

    def test_another_element_beside_it(self):
        doc, model = self.doc, self.look()
        doc.free.at = (400, 0)
        Thing(doc, doc.door_kind, (61, 0), **{MARK: "9"})
        self.assertEqual([row["reason"] for row in self.window.act("reattach", [doc.beside.UniqueId], model["revision"])["rows"]], [CHANGED])

    def test_what_somebody_else_has(self):
        doc = self.doc
        doc.IsWorkshared, doc.worksets = True, []
        doc.borrowed = [doc.lost[0].Id]
        doc.newer = {doc.lost[1].Id.Value: "UpdatedInCentral"}
        self.assertEqual([row["reason"] for row in self.act("delete", *doc.lost)["rows"]], ["Someone else is editing it.", "It was changed in the central model. Reload Latest, then come back."])
        doc.IsDetached, doc.borrowed = True, []
        self.assertEqual(self.act("delete", *doc.lost)["status"], "success")

    def test_what_is_left_alone(self):
        doc, tag = self.doc, self.doc.lost[0]
        option = revit.Element(doc, "Option 2")
        for change, back, reason in (
                (lambda: setattr(tag, "GroupId", revit.ElementId(9)), lambda: setattr(tag, "GroupId", revit.NONE), "It is in a group. Edit the group in Revit."),
                (lambda: setattr(tag, "Pinned", True), lambda: setattr(tag, "Pinned", False), "It is pinned. Unpin it first."),
                (lambda: setattr(tag, "DesignOption", option), lambda: setattr(tag, "DesignOption", None), "It is in another design option than the one that is active, or in the main model."),
                (lambda: setattr(doc, "edited_option", option.Id), lambda: setattr(doc, "edited_option", revit.NONE), "It is in another design option than the one that is active, or in the main model.")):
            change()
            self.assertEqual([row["reason"] for row in self.act("delete", tag)["rows"]], [reason])
            back()
        self.assertEqual(doc.events, [])
        doc.never_again, doc.beside.dependents = True, [doc.doors[0].Id]
        self.assertEqual([row["reason"] for row in self.act("reattach", doc.beside)["rows"]], ["Something else would go with it (Doors)."])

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
        self.look("all")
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
        sheet = revit.ViewSheet(doc, "A-103", "Parts", [doc.views["legend"], part, View(doc, "Details", "DraftingView", 12)])
        self.look()
        self.window.go_to(doc.working_tag.UniqueId, True)
        self.assertEqual((self.ui.active, self.ui.picked), (sheet, sheet.ports[1:2]))
        sheet.IsValidObject = False
        self.window.go_to(doc.working_tag.UniqueId, True)
        self.assertEqual(self.ui.active, part, "the sheet was deleted meanwhile")
        del doc.elements[part.Id.Value]
        with self.assertRaisesRegex(ValueError, "no longer there"):
            self.window.go_to(doc.working_tag.UniqueId)

    def test_a_note_that_is_hidden(self):
        doc = self.doc
        doc.views["first"].hides = doc.views["first"].hides + [doc.typed.Id.Value]
        self.assertIsNone(self.cause_of(self.look(), doc.typed))
        self.read()
        self.assertEqual(self.cause_of(self.window.results(), doc.material_tags[4])[0], "covered")
        for change in (lambda view: setattr(view, "turned_off", ("TextNotes",)), lambda view: (setattr(view, "turned_off", ()), setattr(view, "frame", (0, 48, 0, 100)))):
            change(doc.views["lobby"])
            self.look()
            self.read()
            self.assertEqual(self.cause_of(self.window.results(), doc.material_tags[1])[0], "nothing")
            self.assertNotIn("covered", [cause["finding"] for cause in self.window.results()["causes"]], "turned off, or outside the crop")

    def test_a_project_that_can_only_be_read(self):
        self.doc.IsReadOnly = True
        model = self.look()
        self.assertEqual(model["wrong"], 10)
        with self.assertRaisesRegex(ValueError, "This project is read-only, so nothing can be changed in it."):
            self.act("delete", *self.doc.lost, model=model)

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
