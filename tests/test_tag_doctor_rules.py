# SPDX-License-Identifier: MIT
"""Tag Doctor: what is wrong with a tag, which tags have the same cause, what is read by opening sheets and what the report says, without Revit."""

from __future__ import annotations

import math
import unittest

from tests.support import revit_doctor
from tests.support.tag_doctor import loaded
from tests.test_tool_ports import profile

DOOR = {"name": "Single Flush : 36 x 84, Mark 101", "category": "Doors", "link": "", "there": True}
GONE = {"name": "", "category": "", "link": "", "there": False}
STALE = "The values that such a tag usually shows are filled in, so these may only be out of date."


class RulesCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        context = loaded(profile("bimxbert"), revit_doctor.project())
        cls.rules = context.__enter__().rules
        cls.addClassCleanup(context.__exit__, None, None, None)

    def tag(self, key="t", **more):
        return dict({"owner": more.get("view", "plan"), "filled": False, "sure": True, "id": key, "kind": "element", "category": "Door Tags", "type": "Door Tag : Mark", "view": "plan", "at": (0.0, 0.0), "leader": False, "text": "101", "drawn": True, "hidden": "", "why": "",
                     "on": [dict(DOOR)], "empty": [], "place": "", "near": None, "trail": None}, **more)

    def empty(self, value="Mark", of="a door"):
        return {"value": value, "of": of}

    def note(self, key="n", text="MT-29", **more):
        return dict({"views": [more.get("view", "plan")], "id": key, "view": "plan", "text": text, "at": (0.0, 0.5), "along": (1.0, 0.0), "box": (0.0, 4.0, -1.0, 0.0)}, **more)

    def view(self, name="Level 1", sheet="A-101", **more):
        return dict({"name": name, "sheet": sheet, "sheet_name": "Plans" if sheet else "", "sheet_id": "sheet " + sheet if sheet else "", "model": True, "drawn": True, "scale": 48}, **more)

    def judge(self, notes=(), **more):
        return self.rules.judge(self.tag(**more), notes)

    def said(self, *notes, **more):
        """(finding, title, action), or None."""
        found = self.judge(notes, **more)
        return found and (found["finding"], found["title"], found["action"])

    def build(self, tags, notes=(), views=None, marks=()):
        return self.rules.build(tags, list(notes), views or {"plan": self.view()}, dict(marks))


class TextTests(RulesCase):
    def test_what_a_text_says_about_a_tag(self):
        for text, state in (("101", "fine"), ("", "nothing"), (None, "nothing"), ("  \r\n ", "nothing"), ("?", "all"), ("??\r\n?", "all"), ("? / ?", "all"), ("MT-73003?", "part"), ("?104", "part"),
                            ("-", "fine"), ("EXIT", "fine")):
            self.assertEqual(self.rules.state_of(text), state, repr(text))

    def test_the_words_of_a_text(self):
        self.assertEqual(self.rules.tokens("MT-73003?\r\n(drink rail)/face"), ["MT-73003", "DRINK", "RAIL", "FACE"])
        self.assertEqual(self.rules.tokens(None), [])
        self.assertEqual((self.rules.on_one_line("  a\r\n b "), len(self.rules.on_one_line("x" * 100)), self.rules.on_one_line("x" * 100)[-1]), ("a b", 60, "…"))

    def test_a_mark_that_is_typed(self):
        marks = {"PT-1": "Paint", "12": "Steel", "WOOD": "Oak", "MT-29": "Brass"}
        for text, mark in (("PT-1", "PT-1"), ("pt-1", "PT-1"), ("PT-1\nWHITE", "PT-1"), ("MT-29 / BRUSHED BRASS", "MT-29"), ("PT-1 a b c d e", "PT-1"), ("PT-1 a b c d e f", ""), ("PT-1\nA\nB", ""),
                           ("PT-10", ""), ("ALL WALLS PT-1", ""), ("PT-1, UNLESS NOTED", ""), ("PT-1 TO MATCH.", ""), ("SEE: PT-1", ""), ("12 GA STUDS", ""), ("WOOD BLOCKING", ""), ("", ""), ("//", ""), (None, "")):
            self.assertEqual(self.rules.typed_mark(text, marks), mark, repr(text))


class NoteTests(RulesCase):
    def test_where_a_note_lies(self):
        for side, level, box in (("Left", "Top", (0, 4, -2, 0)), ("Center", "Middle", (-2, 2, -1, 1)), ("Right", "Bottom", (-4, 0, 0, 2))):
            self.assertEqual(self.rules.note_box(4.0, 2.0, side, level), box)

    def test_what_it_covers(self):
        note = self.note(at=(10.0, 10.0), box=(0.0, 4.0, -2.0, 0.0))
        for point, covered in (((12, 9), True), ((10, 10), True), ((14, 8), True), ((9.8, 9), True), ((9.7, 9), False), ((14.3, 9), False), ((12, 10.3), False), ((12, 7.7), False), ((12, 10.2), True)):
            self.assertEqual(self.rules.covers(note, point, 0.25), covered, point)
        up = dict(note, along=(0.0, 1.0))           # its lines run upward, so it lies to the right of its point
        for point, covered in (((11, 12), True), ((9, 12), False), ((12, 9), False)):
            self.assertEqual(self.rules.covers(up, point, 0.1), covered, point)
        slanted = dict(note, along=(math.cos(math.pi / 4), math.sin(math.pi / 4)))
        self.assertEqual([self.rules.covers(slanted, point, 0.01) for point in ((12, 11), (12, 9))], [True, False])

    def test_only_in_its_view_and_by_the_scale(self):
        tag, near = self.tag(at=(-0.2, 0.0)), self.note()
        self.assertEqual([len(self.rules.over(tag, [near], self.view(scale=scale))) for scale in (48, 24)], [1, 0], "a sixteenth of an inch on paper")
        self.assertEqual(self.rules.over(tag, [self.note(view="other")], self.view()), [])
        self.assertEqual(self.rules.over(self.tag(at=None), [near], self.view()), [])


class JudgeTests(RulesCase):
    def test_a_tag_that_is_fine(self):
        self.assertIsNone(self.judge())
        self.assertIsNone(self.judge([self.note()]), "a note over a tag that prints")
        self.assertIsNone(self.judge(empty=[self.empty("Type Mark")]), "a value that it doesn't show")
        self.assertIsNone(self.judge(kind="material", text="PT-1"))

    def test_what_comes_first(self):
        """What keeps a tag from being judged, then what it has lost, then whether it shows, and only then what it prints."""
        everything = dict(why="They are in a link.", on=[], hidden="They are hidden.", place="open", text="?", kind="material", drawn=False)
        for more, finding in ((dict(), "unknown"), (dict(why=""), "lost"), (dict(on=[dict(DOOR)]), "hidden"), (dict(hidden=""), "place"), (dict(place=""), "unread"), (dict(drawn=True), "nothing"),
                              (dict(text="PT-1?"), "part"), (dict(text=None), "unknown")):
            everything.update(more)
            self.assertEqual(self.judge(**everything)["finding"], finding)
        self.assertEqual(self.judge(drawn=False, text="?")["finding"], "nothing", "a tag of an element says what it prints without being drawn")
        self.assertEqual([self.said(kind="keynote", drawn=drawn, text=text) for drawn, text in ((False, ""), (False, "09 91 00"))], [("unread", "Revit has not drawn their view yet.", ""), None],
                         "nobody can tell whether a keynote is of a material")
        self.assertEqual(self.judge(kind="keynote", text="?", empty=[self.empty("Keynote")])["title"], "What they are on has no Keynote (Doors).")

    def test_what_is_gone(self):
        self.assertEqual(self.said(on=[]), ("lost", "What they were on is gone.", "delete"))
        self.assertEqual(self.said(on=[GONE, GONE]), ("lost", "What they were on is gone.", "delete"))
        self.assertEqual(self.said(on=[DOOR, GONE]), ("lost", "They were on several elements, and some are gone.", ""), "it still has one, so it isn't deleted")
        near = self.judge(on=[], near={"id": "d", "link": "", "name": "Door 106"})
        self.assertEqual((near["action"], near["what"]), ("reattach", "Beside it: Door 106"))
        self.assertEqual(self.said(on=[DOOR, GONE], near={"id": "d", "link": "", "name": "Door 106"})[2], "")

    def test_which_value_is_empty(self):
        mark, kind = self.empty(), self.empty("Type Mark")
        for more, title, action in (
                (dict(), STALE, "refresh"), (dict(empty=[mark]), "What they are on has no Mark (Doors).", ""), (dict(empty=[mark, kind]), "What they are on has no Mark and no Type Mark (Doors).", ""),
                (dict(empty=[mark], filled=True), "What they are on has no Mark (Doors). If they show something else, they may only be out of date.", "refresh"),
                (dict(kind="material", empty=[self.empty("material", "")]), "What they point at has no material of its own.", ""),
                (dict(kind="room", empty=[self.empty("Name", "Room 104")]), "Room 104 has no Name.", ""),
                (dict(kind="material", empty=[self.empty("Mark", "The material Paint")]), "The material Paint has no Mark.", ""),
                (dict(kind="material", empty=[self.empty("Mark", "The material B"), self.empty("Mark", "The material A")]), "What they point at has several materials, and no Mark here: The material A, The material B.", "refresh"),
                (dict(kind="material", sure=False, empty=[self.empty("Mark", "The material A")]), "What they point at has several materials, and no Mark here: The material A.", "refresh")):
            for text, finding in (("?", "nothing"), ("", "nothing"), ("PT-1?", "part")):
                self.assertEqual(self.said(text=text, **more), (finding, title, action))

    def test_rooms(self):
        room = dict(DOOR, name="Room 103 Closet", category="Rooms")
        for place, title in (("unplaced", "Room 103 Closet isn't placed."), ("open", "Room 103 Closet isn't enclosed."), ("twice", "Room 103 Closet shares its walls with another one."),
                             ("outside", "They are outside their room.")):
            self.assertEqual(self.said(kind="room", on=[room], place=place), ("place", title, ""))

    def test_a_note_over_it(self):
        found = self.judge([self.note(text="MT-29"), self.note("m"), self.note("o")], text="?", empty=[self.empty()])
        self.assertEqual((found["finding"], found["title"], found["what"], found["action"]), ("covered", "What they are on has no Mark (Doors).", "The note says “MT-29”. There are 2 more.", ""))
        self.assertTrue(found["fix"].endswith("Then see that each tag says what its note says, and delete the note."))
        self.assertEqual(self.judge([self.note(), self.note("m")], text="?")["what"], "The note says “MT-29”. There is 1 more.")
        self.assertEqual(self.said(self.note(), text="?"), ("covered", STALE, "refresh"))
        self.assertEqual(self.said(self.note(), kind="room", place="outside")[0], "covered")
        self.assertEqual(self.judge([self.note()], on=[])["what"], "A note over it says “MT-29”.", "it would stay behind")
        self.assertEqual(self.judge([self.note()], on=[], near={"id": "d", "link": "", "name": "Door 106"})["what"], "Beside it: Door 106 A note over it says “MT-29”.")
        for more, finding in ((dict(on=[]), "lost"), (dict(hidden="x"), "hidden"), (dict(why="x"), "unknown"), (dict(kind="material", drawn=False), "unread")):
            self.assertEqual(self.said(self.note(), **more)[0], finding)


class OwnerTests(RulesCase):
    """Whose model a tag is on: what there is to do, and by whom."""

    OPEN, OURS, THEIRS = "In LAND, ", "In FFE, your firm's model, ", "That is in ARC, another firm's model: ask them to "

    def at(self, link, **more):
        """(finding, title, fix, action) of a tag on something in a link, or None. The fix leads to the link that it names, and to no other."""
        thing = dict({"name": "Single Flush : 36 x 84", "category": "Doors", "link": link, "there": True}, **more.pop("thing", {}))
        found = self.rules.judge(self.tag(on=[thing], **more), (), {"FFE": "ours", "ARC": "theirs", "LAND": ""})
        if found:
            self.assertEqual(found["link"], link if link and link in found["fix"] + found["title"] else "")
        return found and (found["finding"], found["title"], found["fix"], found["action"])

    def fixes(self, **more):
        """What to do here, in a link of which nobody knows whose it is, in one of the user's own, and in another firm's. The rest has to be the same."""
        found = [self.at(link, **more) for link in ("", "LAND", "FFE", "ARC")]
        self.assertEqual(len(set((finding, title, action) for finding, title, _, action in found)), 1)
        return [fix for _, _, fix, _ in found]

    def test_what_is_empty(self):
        refresh, own = " If the tag doesn't show that, refresh it.", " Or tag the finish on your own model instead."
        paint, brass = self.empty("Mark", "The material Paint"), self.empty("Mark", "The material Brass")
        for more, here, there, then, theirs in (
                (dict(empty=[self.empty()]), "Fill in the Mark of each.", "fill in the Mark of each.", "", ""),
                (dict(empty=[self.empty()], filled=True), "Fill in the Mark of each.", "fill in the Mark of each.", refresh, ""),
                (dict(kind="keynote", empty=[self.empty("Keynote")]), "Fill in the Keynote of its type.", "fill in the Keynote of its type.", " A keynote of a material, or one that somebody chose, has its own.", ""),
                (dict(kind="room", empty=[self.empty("Name", "Room 104")]), "Fill in the Name.", "fill in the Name.", "", ""),
                (dict(kind="material", empty=[self.empty("material", "")]), "Give it a material.", "give it a material.", " Or point the tag at something that has one.", ""),
                (dict(kind="material", empty=[paint]), "Fill in the Mark.", "fill in the Mark.", "", own),
                (dict(kind="material", empty=[paint, brass]), "Fill it in, if that is the one that the tag points at.", "fill it in, if that is the one that the tag points at.", " If it isn't, refresh the tag.", own)):
            for text in ("?", "PT-1?"):
                self.assertEqual(self.fixes(text=text, **more), [here + then, self.OPEN + there + then, self.OURS + there + then, self.THEIRS + there + then + theirs])
        self.assertEqual(self.at("ARC", text="?"), self.at("", text="?"), "nothing is empty, so a refresh is for the tag, which is here")

    def test_rooms_and_areas(self):
        room = {"name": "Room 103 Closet", "category": "Rooms"}
        for place, here, there, then in (("open", "Close the walls or the separation lines around it.", "close the walls or the separation lines around it.", ""),
                                         ("unplaced", "Place it again.", "place it again.", " Or delete the tag in Revit.")):       # the tag is here, whoever the room belongs to
            self.assertEqual(self.fixes(kind="room", thing=room, place=place), [here + then, self.OPEN + there + then, self.OURS + there + then, self.THEIRS + there + then])
        self.assertEqual(self.fixes(kind="room", thing=room, place="outside"), ["Move each into its room, or give it a leader."] * 4, "that is about the tag alone")

    def test_material_tags_that_print_right(self):
        self.assertEqual(self.at("ARC", kind="material", text="PT-1"),
                         ("foreign", "They show materials of ARC, another firm's model.",
                          "If a finish is yours, tag it on your own model, here or in one of your links. A tag on another firm's model changes when they change it.", ""))
        self.assertEqual([self.at(link, kind="material", text="PT-1") for link in ("", "LAND", "FFE", "UNLOADED")], [None] * 4)
        self.assertEqual([self.at("ARC", kind=kind) for kind in ("element", "keynote", "room", "area")], [None] * 4, "a door of the architect is the architect's to number")
        for more, finding in ((dict(drawn=False), "unread"), (dict(hidden="x"), "hidden"), (dict(why="x"), "unknown"), (dict(text="PT-1?"), "part"), (dict(text=None), "unknown")):
            self.assertEqual(self.at("ARC", **dict(dict(kind="material", text="PT-1"), **more))[0], finding)
        on = [dict(DOOR, link="ARC"), dict(DOOR)]
        self.assertIsNone(self.rules.judge(self.tag(kind="material", text="PT-1", on=on), (), {"ARC": "theirs"}), "it is on something here, too")
        on = [dict(DOOR, link="ARC"), dict(DOOR, link="MEP")]
        self.assertEqual(self.rules.judge(self.tag(text="?", empty=[self.empty()], on=on), (), {"ARC": "theirs", "MEP": "theirs"})["fix"], "Fill in the Mark of each.", "no link can be named")

    def test_a_note_over_it(self):
        found = self.rules.judge(self.tag(text="?", empty=[self.empty()], on=[dict(DOOR, link="ARC")]), [self.note()], {"ARC": "theirs"})
        self.assertEqual((found["finding"], found["link"], found["fix"]),
                         ("covered", "ARC", self.THEIRS + "fill in the Mark of each. Then see that each tag says what its note says, and delete the note."))

    def test_the_list(self):
        """The same problem in two links isn't one thing to do. It is worth a look, and doesn't make a sheet print wrong."""
        paint = [self.empty("Mark", "The material Paint")]
        tags = [self.tag("t{}".format(number), kind="material", text=text, empty=paint if text == "?" else [], on=[dict(DOOR, link=link)])
                for number, (link, text) in enumerate((("", "?"), ("LAND", "?"), ("ARC", "?"), ("FFE", "?"), ("ARC", "PT-1"), ("ARC", "PT-2"), ("MEP", "PT-3"), ("FFE", "PT-4")))]
        owners = {"ARC": "theirs", "MEP": "theirs", "FFE": "ours", "LAND": ""}
        made = self.rules.build(tags, [], {"plan": self.view()}, {}, owners)
        self.assertEqual([(cause["finding"], [row["id"] for row in cause["rows"]]) for cause in made["causes"]],
                         [("nothing", ["t0"]), ("nothing", ["t1"]), ("nothing", ["t2"]), ("nothing", ["t3"]), ("foreign", ["t4", "t5"]), ("foreign", ["t6"])])
        self.assertEqual((made["wrong"], made["fine"], made["counts"]["foreign"]), (4, 1, 3))
        self.assertEqual([cause["link"] for cause in made["causes"]], ["", "LAND", "ARC", "FFE", "ARC", "MEP"])
        self.assertEqual(len(set(cause["id"] for cause in made["causes"])), 6)
        turned = self.rules.build(tags, [], {"plan": self.view()}, {}, dict(owners, ARC="ours", LAND="theirs"))
        self.assertEqual([cause["id"] for cause in turned["causes"]], [cause["id"] for cause in made["causes"] if "foreign | ARC" not in cause["id"]], "an answer leaves open what is open")
        mark, material = self.empty(), self.empty("material", "")
        for more in (dict(empty=[mark]), dict(empty=[mark], filled=True), dict(kind="keynote", empty=[self.empty("Keynote")]), dict(kind="material", empty=[material]), dict(kind="material", empty=paint),
                     dict(kind="material", empty=paint, sure=False), dict(kind="room", empty=[mark]), dict(kind="room", place="open")):
            same = [self.tag(link, text="?", on=[dict(DOOR, link=link)], **more) for link in ("", "LAND", "ARC", "FFE", "MEP")]
            rows = [[row["id"] for row in cause["rows"]] for cause in self.rules.build(same, [], {"plan": self.view()}, {}, owners)["causes"]]
            self.assertEqual(sorted(sum(rows, [])), ["", "ARC", "FFE", "LAND", "MEP"])
            self.assertEqual(len(rows), 5, "each is something else to do")
        self.assertEqual([len(self.rules.build(tags, [], {"plan": self.view()}, {}, none)["causes"]) for none in ({}, None)], [4, 4])

    def test_which_links_matter(self):
        """Nobody is asked whose a link is when the list would say the same."""
        def matters(*tags):
            return sorted(self.rules.build([self.tag("t{}".format(number), **dict(more, on=[dict(DOOR, link=link)])) for number, (link, more) in enumerate(tags)], [], {"plan": self.view()}, {}, {})["matters"])
        self.assertEqual(matters(("A", {}), ("B", dict(text="?")), ("C", dict(hidden="x", kind="material")), ("D", dict(why="x")), ("", dict(kind="material"))), [], "fine, or for a refresh, which is for the tag")
        self.assertEqual(matters(("A", dict(kind="material")), ("B", dict(kind="material", drawn=False)), ("C", dict(text="?", empty=[self.empty()])), ("D", dict(kind="room", place="open")),
                                 ("E", dict(kind="room", place="outside")), ("F", dict(kind="material", text="?"))), ["A", "B", "C", "D", "F"])


class ListTests(RulesCase):
    def test_the_same_cause_is_one_entry(self):
        views = {"plan": self.view(), "second": self.view("Level 2", "A-102"), "tenth": self.view("Level 10", "A-110"), "loose": self.view("Working", "")}
        no_mark = dict(text="?", empty=[self.empty()])
        tags = [self.tag("1", view="loose", **no_mark), self.tag("2", view="tenth", **no_mark), self.tag("3", view="second", **no_mark), self.tag("4", text="?", kind="material", empty=[self.empty(of="The material A")]),
                self.tag("5", text="?", kind="material", empty=[self.empty(of="The material B")]), self.tag("6", on=[]), self.tag("7"), self.tag("8", hidden="They are hidden."), self.tag("9", kind="material", drawn=False)]
        model = self.build(tags, views=views)
        self.assertEqual([(cause["finding"], cause["title"], [row["id"] for row in cause["rows"]]) for cause in model["causes"]], [
            ("lost", "What they were on is gone.", ["6"]), ("nothing", "What they are on has no Mark (Doors).", ["3", "2", "1"]), ("nothing", "The material A has no Mark.", ["4"]),
            ("nothing", "The material B has no Mark.", ["5"]), ("hidden", "They are hidden.", ["8"])], "by weight, by number, and the tags by sheet, those on none last")
        self.assertEqual((model["wrong"], model["fine"], model["checked"], model["counts"]["nothing"], model["counts"]["unread"], model["counts"]["hidden"], model["counts"]["place"]), (6, 1, 9, 5, 1, 1, 0))
        self.assertEqual(len(set(cause["id"] for cause in model["causes"])), 5)
        row = model["causes"][1]["rows"][0]
        self.assertEqual([row[key] for key in ("tag", "prints", "on", "view", "sheet", "sheet_name", "what")], ["Door Tag : Mark", "?", "Single Flush : 36 x 84, Mark 101", "Level 2", "A-102", "Plans", ""])
        self.assertIsNone(next(row for row in model["rows"] if row["id"] == "9")["prints"], "nobody knows what it prints")

    def test_what_a_tag_is_on(self):
        linked = dict(DOOR, name="Door S1", link="ARCH")
        for things, words in (([], ""), ([linked], "Door S1, in ARCH"), ([DOOR, GONE], "Single Flush : 36 x 84, Mark 101, something that is gone"),
                              ([DOOR, linked, dict(DOOR, name="Door 2")], "Door 2, Door S1, in ARCH and 1 more")):
            [row] = self.build([self.tag(on=things, hidden="They are hidden.", why="" if things else "Nobody knows.")])["rows"]
            self.assertEqual(row["on"], words)

    def test_typed_marks(self):
        marks = {"PT-1": "Paint", "MT-29": "Brass"}
        views = {"plan": self.view(), "legend": self.view("Finish Legend", "", model=False)}
        far = dict(at=(500.0, 0.0))
        notes = [self.note("over"), self.note("a", "PT-1", **far), self.note("b", "PT-1 WHITE", **far), self.note("c", "PT-1", view="legend", **far), self.note("d", "HELLO", **far)]
        model = self.build([self.tag(text="?")], notes, views, marks)
        self.assertEqual([(cause["finding"], cause["title"], [row["id"] for row in cause["rows"]]) for cause in model["causes"]], [
            ("covered", STALE, ["t"]), ("typed", "Text notes that say PT-1, the Mark of the material Paint.", ["a", "b"])], "one that lies over a tag is told of there, and a legend may say what it likes")
        self.assertEqual((model["wrong"], model["checked"], model["fine"]), (1, 1, 0))
        fine = self.build([self.tag()], notes[:1], views, marks)
        self.assertEqual([cause["finding"] for cause in fine["causes"]], ["typed"], "over a tag that prints it is only a typed mark")

    def test_what_is_read_by_opening(self):
        views = {"a": self.view("Lobby", "A-601"), "b": self.view("Hall", "A-601"), "c": self.view("Roof", "A-9"), "d": self.view("1 - Working", "")}
        rows = self.build([self.tag(key, view=view, kind="material", drawn=False) for key, view in (("1", "a"), ("2", "b"), ("3", "c"), ("4", "d"), ("5", "a"))] + [self.tag("6", view="a", text="?")], views=views)["rows"]
        self.assertEqual(self.rules.reading(rows, views), [
            {"id": "sheet A-9", "name": "A-9 Plans", "tags": ["3"], "prints": True}, {"id": "sheet A-601", "name": "A-601 Plans", "tags": ["1", "2", "5"], "prints": True},
            {"id": "d", "name": "1 - Working", "tags": ["4"], "prints": False}], "the sheets first")
        self.assertEqual([self.rules.how_long(number) for number in (0, 1, 2, 4, 14, 54)], ["less than a minute"] * 2 + ["less than a minute", "about 1 minute", "about 4 minutes", "about 14 minutes"])

    def test_what_has_to_be_as_it_was(self):
        before = self.tag(near={"id": "d", "link": "", "name": "Door 106"})
        for more, kept in ((dict(), True), (dict(text="102", empty=[self.empty()], hidden="x"), True), (dict(at=(0.0, 0.1)), False), (dict(view="other", owner="plan"), False), (dict(type="Door Tag : Boxed"), False),
                           (dict(leader=True), False), (dict(on=[]), False), (dict(owner="other"), False), (dict(trail=([(0, 0, 7)], [])), False)):
            self.assertEqual(self.rules.is_as_it_was(dict(before, **more), before, "delete"), kept, more)
        self.assertEqual([self.rules.is_as_it_was(dict(before, near=None), before, action) for action in ("delete", "reattach")], [True, False])

    def test_the_report(self):
        good = {"id": "a", "name": "Door Tag", "reason": "", "note": ""}
        bad, noted = dict(good, reason="No."), dict(good, note="Another tag like it is in its place.")
        for action, done, status, summary, rows in (
                ("refresh", [good, good], "success", "Refreshed 2 tags", []), ("delete", [good], "success", "Deleted 1 tag", []), ("delete", [good, bad], "partial", "Deleted 1 of 2 tags", [bad]),
                ("reattach", [noted], "partial", "Reattached 1 tag", [noted]), ("reattach", [bad], "failed", "Nothing was reattached", [bad])):
            self.assertEqual(self.rules.report(action, done, ["W"]), {"status": status, "summary": summary, "rows": rows, "warnings": ["W"]})


if __name__ == "__main__":
    unittest.main()
