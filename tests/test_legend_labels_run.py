# SPDX-License-Identifier: MIT
"""Legend Labels without its page: what it reads, what a run leaves in the legend, and what it does the next time. The tool's real
Python runs over a stand-in for Revit, which is no evidence about Revit. What only Revit can answer is in the live list at the end
of the tool's guide."""

from __future__ import annotations

import importlib
import json
import sys
import types
import unittest
from unittest import mock

from formwork_engine.adapters import layout
from tests.support import revit_labels as revit
from tests.support.legend_labels import loaded
from tests.support.revit_labels import XYZ, ElementId, named
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")
DOUBLE, SINGLE, WINDOW, GLASS, PLAN = range(5)          # the components of the project, as they were placed
GAP = 0.02 * 48


class ToolCase(unittest.TestCase):
    def setUp(self):
        self.open(revit.project())

    def open(self, doc, view=None):
        self.doc, self.alerts, self.view = doc, [], view or doc.legend
        held = loaded(PROFILE, doc, self.alerts)
        self.script = held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)
        self.window_on(self.view)

    def window_on(self, view):
        self.view = view
        self.window = self.script.LegendLabelsWindow(self.doc, self.script.uidoc, view)
        package = layout.web_host_package(PROFILE.config.technical)
        self.bridge = importlib.import_module(package + ".bridge").Bridge(self.window)
        self.init = self.call("init_data")
        self.state = self.init["state"]

    def call(self, method, **kwargs):
        """As the page calls it, through the bridge."""
        answer = json.loads(self.bridge.dispatch_json(json.dumps({"id": "1", "method": method, "kwargs": kwargs})))
        self.assertTrue(answer["ok"], answer.get("error"))
        return answer["result"]

    def refused(self, method, **kwargs):
        answer = json.loads(self.bridge.dispatch_json(json.dumps({"id": "1", "method": method, "kwargs": kwargs})))
        self.assertFalse(answer["ok"], "it was not refused")
        return answer["error"]

    def preview(self, *names, **state):
        if names:
            state["names"] = list(names)
        self.state = dict(self.state, **state)
        self.model = self.call("preview", state=self.state)
        return self.model

    def apply(self, *names, **state):
        self.changed()
        return self.call("apply", revision=self.preview(*names, **state)["revision"])

    def write(self, *names, **state):
        done = self.done = self.apply(*names, **state)["done"]
        self.assertEqual((done["status"], done["problems"], done["warnings"]), ("success", [], []))
        return done["summary"]

    def changed(self):
        """Revit says that the project has changed."""
        self.window.project_changed(None, types.SimpleNamespace(GetDocument=lambda: self.doc))

    def part(self, which):
        return self.doc.parts[which]

    def style(self, name):
        return named(self.doc, name).UniqueId

    def notes(self, view=None):
        """The tool's notes in a view, and copies of them, from the top left."""
        view = view or self.view
        return sorted([note for note in self.doc.all() if isinstance(note, revit.TextNote) and note.OwnerViewId == view.Id and note.stored],
                      key=lambda note: (-note._coord.Y, note._coord.X))

    def note(self, first_line, view=None):
        return [note for note in self.notes(view) if note.lines()[0] == first_line][0]

    def rows(self, model=None):
        return [(row["label"].split(" : ")[0], row["status"]) for row in (model or self.model)["rows"]]

    def row(self, label, detail="Front", model=None):
        return [row for row in (model or self.model)["rows"] if row["label"].startswith(label) and row["detail"] == detail][0]

    def top(self, note):
        """(x of the side that it is aligned to, y of its top), whatever Coord is about."""
        return round(note._coord.X, 6), round(note._coord.Y, 6)


class ReadTests(ToolCase):
    def test_what_the_window_starts_with(self):
        self.assertEqual((self.init["title"], self.init["view"], self.init["scale"], self.init["components"], self.init["again"]), ("Harbor Library", "Door types", 48, 5, False))
        self.assertEqual([(each["name"], each["present"], each["filled"]) for each in self.init["parameters"]],
                         [("Cost", 4, 0), ("Description", 5, 4), ("Fire Rating", 4, 2), ("Height", 5, 5), ("Manufacturer", 4, 0), ("Type Comments", 4, 1), ("Type Mark", 5, 5), ("Width", 5, 5)])
        self.assertEqual([(each["name"], each["inches"]) for each in self.init["styles"]], [("1/16\" Arial", 0.0625), ("1/8\" Arial Bold", 0.125), ("3/32\" Arial", 0.09375)])
        self.assertEqual(self.state, {"names": [], "with_names": False, "position": "Bottom Left", "style": self.style("3/32\" Arial"), "styles": None, "remove_old": True})
        self.assertEqual(self.preview()["primary"], {"label": "Write labels", "enabled": False, "why": "Check at least one parameter."})

    def test_it_reads_the_project_again_when_it_is_asked(self):
        self.part(GLASS).kind.say("Manufacturer", "Oldcastle")
        self.assertEqual([each["filled"] for each in self.init["parameters"] if each["name"] == "Manufacturer"], [0])
        self.assertEqual([each["filled"] for each in self.call("init_data")["parameters"] if each["name"] == "Manufacturer"], [1])

    def test_the_components_as_somebody_reads_the_legend(self):
        self.preview("Type Mark")
        self.assertEqual([(row["label"], row["detail"], row["lines"][0]["text"]) for row in self.model["rows"]], [
            ("Single Flush : 36\" x 84\"", "Front", "D1"), ("Single Glass : 36\" x 96\"", "Front", "D2"), ("Double Flush : 72\" x 84\"", "Front", "D3"),
            ("Single Flush : 36\" x 84\"", "Floor Plan", "D1"), ("Fixed : 48\" x 60\"", "Front", "W1")])
        self.assertEqual(self.model["rows"][0]["size"], [0.75, 1.75], "3 by 7 feet at 1/4\", in inches on the sheet")
        self.assertEqual(self.model["primary"], {"label": "Add 5 labels", "enabled": True, "why": ""})

    def test_what_a_label_will_not_say_anymore(self):
        self.write("Type Mark", "Fire Rating")
        self.assertEqual([row["goes"] for row in self.preview()["rows"]], [[]] * 5)
        self.part(GLASS).kind.say("Fire Rating", "60 min")
        self.note("D3")._text += "\r\rSee A-601"
        self.changed()
        self.assertEqual([(row["goes"], row["own"], row["edited"]) for row in self.preview()["rows"][1:3]], [(["45 min"], [], False), ([], ["See A-601"], True)])
        styles = {"Type Mark": self.style("1/8\" Arial Bold"), "Fire Rating": self.style("3/32\" Arial")}
        self.assertEqual([(row["goes"], row["own"]) for row in self.preview("Fire Rating", styles=styles)["rows"]],
                         [([], []), (["D2", "45 min"], []), (["D3"], ["See A-601"]), ([], []), ([], [])])
        self.write()
        self.assertEqual(self.done["replaced"], [{"name": "Double Flush : 72\" x 84\" (Front)", "text": "See A-601"}])
        self.assertEqual([row["goes"] for row in self.preview("Type Mark")["rows"]][1:3], [["60 min"], ["90 min"]])
        # Of two lines that say the same, one that goes is one that goes.
        self.part(GLASS).kind.say("Description", "60 min")
        self.changed()
        self.write("Fire Rating", "Description", styles=None)
        self.assertEqual([(row["goes"], row["stays"]) for row in self.preview("Fire Rating")["rows"][1:3]], [(["60 min"], False), (["Tür, zweiflügelig"], False)])
        self.assertEqual([(row["goes"], row["stays"]) for row in self.preview("Fire Rating", "Description", position="Top Left")["rows"][1:3]], [([], True)] * 2)
        self.assertEqual([(row["goes"], row["stays"]) for row in self.preview("Description", "Fire Rating")["rows"][1:3]], [([], True), ([], False)], "another order says something else")

    def test_the_name_before_a_value_is_no_loss_and_somebodys_words_are_told_apart(self):
        self.write("Type Mark", "Fire Rating")
        self.part(GLASS).kind.say("Fire Rating", "60 min")
        self.note("D2")._text += "\rSee A-601"
        self.note("D3")._text = "D3 (existing)\r90 min"
        self.changed()
        for with_names in (False, True):
            rows = self.preview(with_names=with_names)["rows"]
            self.assertEqual([(row["goes"], row["own"]) for row in rows], [([], []), (["45 min"], ["See A-601"]), ([], ["D3 (existing)"]), ([], []), ([], [])])
        self.assertEqual([row["stays"] for row in rows], [False] * 5)
        self.write(with_names=True)
        self.assertEqual([each["text"] for each in self.done["replaced"]], ["See A-601", "D3 (existing)"])
        self.assertEqual(set(row["status"] for row in self.preview(with_names=True)["rows"]), {"same"})
        self.assertEqual([(row["goes"], row["own"]) for row in self.preview(with_names=False)["rows"]], [([], [])] * 5)
        self.note("Type Mark: D2")._text = "Type Mark: D2A\rFire Rating: 60 min"
        self.changed()
        self.assertEqual([(row["goes"], row["own"]) for row in self.preview(with_names=False)["rows"]][1], ([], ["D2A"]))
        # A line that somebody has written once more is theirs, and a value that begins like a name is a value.
        self.write("Type Mark", with_names=False)
        self.note("D2")._text = "D2\rD2"
        self.part(DOUBLE).kind.say("Type Mark", "Type Mark: D3")
        self.changed()
        self.assertEqual([(row["goes"], row["own"]) for row in self.preview()["rows"]][1:3], [([], ["D2"]), (["D3"], [])])
        self.write()
        self.part(DOUBLE).kind.say("Type Mark", "D3")
        self.changed()
        self.assertEqual(self.preview()["rows"][2]["goes"], ["Type Mark: D3"])

    def test_a_run_that_only_keeps_that_a_label_was_moved(self):
        self.write("Type Mark")
        self.note("D2").drag(1, -0.5)
        self.changed()
        self.assertEqual([(row["status"], row["moved"], row["settled"]) for row in self.preview()["rows"][:2]], [("same", False, False), ("update", True, True)])
        self.assertFalse(self.preview(style=self.style("1/16\" Arial"))["rows"][1]["settled"], "it gets another text style")
        twin = revit.copy_of(self.note("D2"), self.view)
        for stored in twin.stored.values():
            stored = dict(stored, uid=twin.UniqueId)
            twin.stored = {key: stored for key in twin.stored}
        self.changed()
        row = self.preview(style=self.style("3/32\" Arial"))["rows"][1]
        self.assertEqual((row["moved"], row["fewer"], row["settled"]), (True, 1, False), "a second note goes")

    def test_a_legend_without_any_value(self):
        for kind in [each for each in self.doc.all() if isinstance(each, revit.FamilyType)]:
            kind.says = [(name, "") for name, _ in kind.says]
        self.changed()
        self.assertEqual(self.preview()["primary"]["why"], "No parameter has a value yet.")

    def test_what_a_label_says(self):
        self.preview("Type Mark", "Fire Rating", "Manufacturer")
        self.assertEqual([[line["text"] for line in row["lines"]] for row in self.model["rows"]], [["D1", "—", "—"], ["D2", "45 min", "—"], ["D3", "90 min", "—"], ["D1", "—", "—"], ["W1"]])
        self.assertEqual([line["blank"] for line in self.model["rows"][1]["lines"]], [False, False, True])
        self.assertEqual([row["missing"] for row in self.model["rows"]][3:], [[], ["Fire Rating", "Manufacturer"]])
        self.preview("Fire Rating", "Cost")
        self.assertEqual([(row["status"], row["why"]) for row in self.model["rows"]], [
            ("none", "Every one of these parameters is empty."), ("new", ""), ("new", ""), ("none", "Every one of these parameters is empty."), ("none", "Its type has none of these parameters.")])
        self.preview("Cost")
        self.assertEqual(self.model["primary"], {"label": "Write labels", "enabled": False, "why": "No component has a value for these parameters."})
        self.preview("Width", "Type Mark", "Width", with_names=True)
        self.assertEqual([line["text"] for line in self.model["rows"][4]["lines"]], ["Width: 4'-0\"", "Type Mark: W1"], "each once, in this order")
        self.assertEqual(self.model["settings"]["names"], ["Width", "Type Mark"])

    def test_two_parameters_with_one_name(self):
        kind = self.part(WINDOW).kind
        for values in ((None, "Oak"), ("Oak", None), ("Oak", "Oak")):
            kind.says = [("Finish", value) for value in values]
            self.changed()
            self.assertEqual(self.preview("Finish")["rows"][4]["lines"][0]["text"], "Oak")
        self.write()
        kind.says = [("Finish", "Oak"), ("Finish", "Ash"), ("Type Mark", "W1")]
        self.changed()
        self.assertEqual((self.preview()["rows"][4]["status"], self.model["rows"][4]["why"], self.model["old"]), ("held", "Its type has several parameters called Finish, and they say Oak and Ash. Make them say the same on the type, or uncheck Finish.", []))
        self.assertEqual(self.preview("Type Mark")["rows"][4]["status"], "update", "it matters only when it is asked for")

    def test_a_parameter_that_cannot_be_read(self):
        self.write("Type Mark", "Height")
        self.part(WINDOW).kind.broken = ("Height",)
        self.window_on(self.view)
        self.assertEqual([(each["present"], each["filled"]) for each in self.init["parameters"] if each["name"] in ("Height", "Width")], [(5, 4), (5, 5)])
        for names in (["Height"], ["Type Mark", "Height"]):
            self.assertEqual((self.preview(names=names)["rows"][4]["why"], self.model["old"]), ("Revit did not give the value of Height. Uncheck Height, or tell whoever looks after your toolbar.", []), "its label stays as it is")
        self.assertEqual(self.preview(names=["Type Mark"])["rows"][4]["status"], "update")
        # One that doesn't even say its name could be any that the type doesn't seem to have.
        with mock.patch.object(revit.FamilyType, "Parameters", property(lambda kind: [revit.plain(), kind._parameter("Type Mark", "X")])):
            self.changed()
            self.assertEqual(self.preview(names=["Type Mark"])["rows"][4]["lines"][0]["text"], "X")
            self.assertEqual(self.preview(names=["Type Mark", "Height"])["rows"][4]["why"], "Revit did not give all of its parameters. Tell whoever looks after your toolbar.")

    def test_parameters_that_nothing_here_has(self):
        """The project is open in another language, for example."""
        self.write("Type Mark")
        for kind in [each for each in self.doc.all() if isinstance(each, revit.FamilyType)]:
            kind.says = [("Typenmarkierung" if name == "Type Mark" else name, value) for name, value in kind.says]
        self.doc.elements.pop(self.part(GLASS).Id.Value)
        self.window_on(self.view)
        self.preview()
        self.assertEqual((self.state["names"], self.model["old"], self.model["primary"]["enabled"]), (["Type Mark"], [], False), "that is no reason to remove labels")

    def test_a_value_that_is_another_element_and_one_that_revit_does_not_show(self):
        self.part(WINDOW).kind.says += [("Head Detail", self.doc.plan.Id), ("Type Image", revit.NONE), ("Sill Detail", ElementId(5))]
        self.window_on(self.view)
        texts = [[line["text"] for line in self.preview("Type Mark", name)["rows"][4]["lines"]] for name in ("Head Detail", "Type Image")]
        self.assertEqual(texts, [["W1", "Level 1"], ["W1", "—"]])
        self.assertEqual(self.preview("Type Mark", "Sill Detail")["rows"][4]["why"], "Revit did not give the value of Sill Detail. Uncheck Sill Detail, or tell whoever looks after your toolbar.")

    def test_a_component_that_says_little(self):
        self.part(WINDOW).kind = None
        self.part(GLASS).box = None
        self.part(DOUBLE).kind = self.doc.plan          # not a type at all
        self.changed()
        self.preview("Type Mark")
        self.assertEqual([(row["label"], row["status"], row["why"]) for row in self.model["rows"]], [
            ("Single Flush : 36\" x 84\"", "new", ""), ("Level 1", "held", "Revit does not say which type it shows."), ("Single Flush : 36\" x 84\"", "new", ""),
            ("Legend component {}".format(self.part(WINDOW).Id.Value), "held", "Revit does not say which type it shows."),
            ("Single Glass : 36\" x 96\"", "held", "Revit does not say where it is.")])
        self.assertIsNone(self.model["rows"][-1]["size"])
        self.assertEqual(self.write(), "2 labels added")

    def test_a_type_is_read_once(self):
        with mock.patch.object(revit.FamilyType, "Parameters", property(mock.Mock(return_value=[]))) as asked:
            self.window_on(self.view)
        self.assertEqual(asked.fget.call_count, 4, "the first door is there twice")

    def test_where_it_can_be_started_from(self):
        for view, words in ((self.doc.plan, "Open a legend view first."), (self.doc.empty, "This legend has no legend components."), (None, "Open a legend view first.")):
            self.doc.ActiveView = view
            self.script.main()
            self.assertIn(words, self.alerts.pop())
        self.doc.ActiveView = self.doc.legend
        self.doc.legend.IsTemplate = True
        self.script.main()
        self.assertIn("Open a legend view first.", self.alerts.pop())
        self.doc.legend.IsTemplate = False
        shown = []
        with mock.patch.object(self.script.LegendLabelsWindow, "show", lambda window: shown.append(window.view)):
            self.script.main()
        self.assertEqual((shown, self.alerts, self.doc.Application.DocumentChanged.handlers), ([self.doc.legend], [], []))
        with mock.patch.object(self.script, "LegendLabelsWindow", side_effect=self.script.WebView2HostError("No WebView2.")):
            self.script.main()
        self.assertEqual(self.alerts, ["No WebView2."])

    def test_the_window_stays_with_its_legend(self):
        model = self.preview("Type Mark")
        self.doc.ActiveView = self.doc.plan
        self.assertEqual(self.preview()["rows"][0]["label"], model["rows"][0]["label"], "whatever else is open")
        revision = self.model["revision"]
        with mock.patch.object(self.script.revit, "doc", None):
            self.assertIn("Another project is active", self.refused("preview", state=self.state))
        self.doc.IsReadOnly = True
        self.assertIn("busy", self.refused("apply", revision=revision))
        self.doc.IsReadOnly, self.doc.IsModifiable = False, True
        self.assertIn("busy", self.refused("apply", revision=revision))
        self.doc.IsModifiable, self.doc.legend.IsValidObject = False, False
        self.assertIn("legend this window was opened from is deleted", self.refused("apply", revision=revision))
        self.doc.IsValidObject = False
        self.assertIn("closed", self.refused("init_data"))


class PlaceTests(ToolCase):
    """Where the labels are, by the stand-in's own measure: the top corner on the side that a note is aligned to."""

    def test_the_six_places(self):
        high = 1.5 * 0.09375 / 12 * 48 * 2                 # two lines of 3/32"
        places = {"Bottom Left": (10, 20 - GAP), "Bottom Center": (11.5, 20 - GAP), "Bottom Right": (13, 20 - GAP),
                  "Top Left": (10, 28 + GAP + high), "Top Center": (11.5, 28 + GAP + high), "Top Right": (13, 28 + GAP + high)}
        for corner in (False, True):
            for position, (x, y) in places.items():
                with self.subTest(position=position, corner=corner):
                    self.open(revit.project())
                    self.doc.bottom_corner = corner
                    self.write("Type Mark", "Width", position=position)
                    note = self.note("D2")
                    self.assertEqual(self.top(note), (round(x, 6), round(y, 6)))
                    self.assertEqual((note.HorizontalAlignment, note.VerticalAlignment), (position.split()[1], "Top"))
                    self.assertEqual(note.lines(), ["D2", "3'-0\""])
                    # Nothing is new to it the next time, whatever corner Revit tells.
                    self.changed()
                    self.assertEqual((set(status for _, status in self.rows(self.preview())), self.model["primary"]["why"]), ({"same"}, "Every label is up to date."))

    def test_lines_with_styles_of_their_own(self):
        styles = {"Type Mark": self.style("1/8\" Arial Bold"), "Type Comments": self.style("1/16\" Arial"), "Width": self.style("3/32\" Arial")}
        for position in ("Bottom Left", "Top Right"):
            self.assertEqual(self.write("Type Mark", "Type Comments", "Width", position=position, styles=styles), "5 labels added")
            stack = sorted([note for note in self.notes() if note.HorizontalAlignment == position.split()[1] and 9 < note._coord.X < 14 and note._coord.Y > 15], key=lambda note: -note._coord.Y)
            self.assertEqual([note.lines() for note in stack], [["D2"], ["Closer by others", "Card reader"], ["3'-0\""]], "a value with two lines is one note")
            high = [1.5 * size / 12 * 48 for size in (0.125, 0.0625 * 2, 0.09375)]
            first = 20 - GAP if position.startswith("Bottom") else 28 + GAP + sum(high)
            self.assertEqual([round(note._coord.Y, 6) for note in stack], [round(first - sum(high[:index]), 6) for index in range(3)])
            self.assertEqual(set(note.VerticalAlignment for note in stack), {"Top"})
            self.assertEqual(set(status for _, status in self.rows(self.preview())), {"same"})
            for note in self.notes():
                self.doc.elements.pop(note.Id.Value)
            self.changed()

    def test_a_text_style_that_is_larger_now(self):
        styles = {"Type Mark": self.style("1/8\" Arial Bold"), "Width": self.style("3/32\" Arial")}
        self.write("Type Mark", "Width", styles=styles)
        named(self.doc, "1/8\" Arial Bold").size *= 2
        self.assertEqual(self.write(), "5 labels updated")
        first, second = [note for note in self.notes() if 9 < note._coord.X < 14 and note._coord.Y > 15]
        self.assertAlmostEqual(first._coord.Y - second._coord.Y, first.Height * 48, msg="and no line lies on another")
        self.assertEqual(set(status for _, status in self.rows(self.preview())), {"same"})

    def test_a_label_above_that_somebody_made_longer(self):
        self.write("Type Mark", position="Top Left")
        before = self.top(self.note("D2"))
        self.note("D2")._text = "D2\rexisting\rsee note"
        self.changed()
        self.assertFalse(self.row("Single Glass", model=self.preview())["moved"])
        self.write()
        self.assertEqual(self.top(self.note("D2")), before)

    def test_the_scale_counts(self):
        self.write("Type Mark")
        self.doc.legend._scale = 96
        self.assertEqual(self.write(), "5 labels updated")
        self.assertEqual(self.top(self.note("D2")), (10, round(20 - 2 * GAP, 6)))

    def test_a_note_that_has_no_height(self):
        with mock.patch.object(revit.TextNote, "Height", 0.0):
            self.write("Type Mark", "Width", styles={"Type Mark": self.style("3/32\" Arial"), "Width": self.style("3/32\" Arial")})
        first, second = [note for note in self.notes() if 9 < note._coord.X < 14 and note._coord.Y > 15]
        self.assertAlmostEqual(first._coord.Y - second._coord.Y, 3 / 32 / 12 * 48, msg="and not one on the other")


class AgainTests(ToolCase):
    def test_nothing_is_written_twice(self):
        self.assertEqual(self.write("Type Mark", "Fire Rating"), "5 labels added")
        before = [(note.Id.Value, note.stored) for note in self.notes()]
        self.window_on(self.view)
        self.assertTrue(self.init["again"])
        self.assertEqual((self.state["names"], self.state["position"]), (["Type Mark", "Fire Rating"], "Bottom Left"), "it starts with what was written last")
        self.assertEqual(self.preview()["primary"], {"label": "Write labels", "enabled": False, "why": "Every label is up to date."})
        self.assertIn("The preview has changed", self.refused("apply", revision=self.model["revision"]))
        self.part(GLASS).kind.say("Fire Rating", "60 min")
        self.assertEqual(self.write(), "1 label updated")
        self.assertEqual([note.Id.Value for note in self.notes()], [number for number, _ in before], "the same notes, which keep their leaders")
        self.assertEqual(len([note for note, (_, stored) in zip(self.notes(), before) if note.stored != stored]), 1, "and the others aren't touched")
        self.assertEqual(self.note("D2").lines(), ["D2", "60 min"])

    def test_the_settings_of_the_last_run(self):
        self.write("Type Mark")
        styles = {"Type Mark": self.style("1/8\" Arial Bold"), "Width": self.style("1/16\" Arial")}
        self.write("Width", "Type Mark", with_names=True, position="Top Center", styles=styles)
        self.window_on(self.view)
        self.assertEqual(self.state, {"names": ["Width", "Type Mark"], "with_names": True, "position": "Top Center", "style": self.style("3/32\" Arial"), "styles": styles, "remove_old": True})
        small = self.doc.elements.pop(named(self.doc, "1/16\" Arial").Id.Value)
        for note in [note for note in self.notes() if note.GetTypeId() == small.Id]:
            self.doc.elements.pop(note.Id.Value)            # as Revit does
        self.window_on(self.view)
        self.assertEqual(self.state["styles"], {"Type Mark": styles["Type Mark"], "Width": self.style("3/32\" Arial")}, "one that is gone is the usual one again")

    def test_another_place_or_style_changes_the_notes_that_are_there(self):
        self.write("Type Mark")
        ids = [note.Id.Value for note in self.notes()]
        self.preview(position="Top Right")
        self.assertEqual(set(status for _, status in self.rows()), {"update"})
        self.assertEqual(self.write(), "5 labels updated")
        self.assertEqual(self.top(self.note("D2")), (13, round(28 + GAP + 1.5 * 0.09375 / 12 * 48, 6)))
        self.assertEqual(self.write(style=self.style("1/8\" Arial Bold")), "5 labels updated")
        self.assertEqual(set(self.doc.GetElement(note.GetTypeId())._name for note in self.notes()), {"1/8\" Arial Bold"})
        self.assertEqual(sorted(note.Id.Value for note in self.notes()), sorted(ids))

    def test_from_above_to_below(self):
        for corner in (False, True):
            self.open(revit.project())
            self.doc.bottom_corner = corner
            self.write("Type Mark", "Width", position="Top Left")
            self.note("D2").bold = "D2"
            self.write(position="Bottom Left")
            note = self.note("D2")
            self.assertEqual((self.top(note), note.VerticalAlignment, note.bold), ((10, round(20 - GAP, 6)), "Top", "D2"), "and what is bold in it stays")

    def test_a_line_that_somebody_deleted(self):
        styles = {"Type Mark": self.style("1/8\" Arial Bold"), "Width": self.style("3/32\" Arial")}
        self.write("Type Mark", "Width", styles=styles)
        width = [note for note in self.notes() if note.lines() == ["3'-0\""] and 9 < note._coord.X < 14][0]
        self.doc.elements.pop(width.Id.Value)
        self.assertEqual(self.write(), "1 label updated")
        self.assertEqual(len(self.notes()), 10)

    def test_a_label_follows_its_component(self):
        self.write("Type Mark")
        self.part(GLASS).drag(2, -1)
        self.assertEqual(self.write(), "1 label updated")
        self.assertEqual(self.top(self.note("D2")), (12, round(19 - GAP, 6)))
        # Moved together, they only have to be told where they are.
        self.part(GLASS).drag(5, 5)
        self.note("D2").drag(5, 5)
        self.write()
        self.assertEqual(self.top(self.note("D2")), (17, round(24 - GAP, 6)))

    def test_what_somebody_moved_stays_beside_its_component(self):
        self.write("Type Mark")
        self.note("D2").drag(1, -0.5)
        self.changed()
        self.assertEqual((self.preview()["primary"]["label"], self.row("Single Glass")["moved"]), ("Update 1 label", True))
        self.write()
        self.assertEqual(self.top(self.note("D2")), (11, round(19.5 - GAP, 6)), "it is where they put it")
        self.assertEqual(set(status for _, status in self.rows(self.preview())), {"same"})
        self.part(GLASS).kind.say("Type Mark", "D2A")
        self.part(GLASS).drag(3, 0)
        self.write()
        self.assertEqual(self.top(self.note("D2A")), (14, round(19.5 - GAP, 6)), "and goes along with the component from there")
        self.assertTrue(self.row("Single Glass", model=self.preview())["moved"])
        self.note("D2A").drag(-1, 0.5)                      # back where the tool would have it
        self.changed()
        self.assertFalse(self.row("Single Glass", model=self.preview())["moved"])
        self.write(position="Bottom Right")
        self.assertEqual(self.top(self.note("D2A")), (16, round(20 - GAP, 6)))

    def test_another_position_for_a_label_that_somebody_moved(self):
        self.write("Type Mark")
        self.note("D2").drag(0, -1.5)
        self.changed()
        self.preview(position="Top Left")
        self.assertEqual([(row["moved"], row["back"]) for row in self.model["rows"][:3]], [(False, False), (False, True), (False, False)])
        self.write()
        self.assertEqual(self.top(self.note("D2")), (10, round(28 + GAP + 1.5 * 0.09375 / 12 * 48, 6)), "and not 1.5 feet lower, on the door")

    def test_another_position_for_a_pinned_label(self):
        self.write("Type Mark")
        note = self.note("D2")
        note.Pinned = True
        before = note.HorizontalAlignment, self.top(note)
        self.write(position="Top Right")
        self.assertEqual((note.HorizontalAlignment, self.top(note)), before, "all of it stays as it is")
        self.assertEqual(self.row("Single Glass", model=self.preview())["status"], "same")
        note.Pinned = False
        self.write()
        self.assertEqual((note.HorizontalAlignment, self.top(note)[0]), ("Right", 13))
        # Not when its text changes, either, and one that was moved before it was pinned isn't said to go back.
        note.drag(0, 1)
        self.write()
        note.Pinned = True
        self.part(GLASS).kind.say("Type Mark", "D2A")
        self.changed()
        row = self.row("Single Glass", model=self.preview(position="Bottom Left"))
        self.assertEqual((row["back"], row["pinned"], row["status"]), (False, True, "update"))
        before = note.HorizontalAlignment, self.top(note)
        self.write()
        self.assertEqual((note.lines(), note.HorizontalAlignment, self.top(note)), (["D2A"],) + before)
        note.Pinned = False
        # On the same side, too.
        self.write(position="Top Right")
        note.Pinned = True
        self.write(position="Bottom Right")
        note.Pinned = False
        self.write()
        self.assertEqual(self.top(note), (13, round(20 - GAP, 6)))

    def test_a_value_that_starts_with_an_empty_line(self):
        self.part(GLASS).kind.say("Type Comments", "\r\nCloser by others  \r\nCard reader")
        self.changed()
        styles = {"Type Comments": self.style("3/32\" Arial")}
        self.assertEqual(self.write("Type Comments", with_names=True, styles=styles), "1 label added")
        self.assertEqual(self.notes()[0].lines(), ["Type Comments:", "Closer by others", "Card reader"])
        self.assertEqual(self.row("Single Glass", model=self.preview())["status"], "same")

    def test_a_note_that_is_aligned_otherwise_by_hand(self):
        self.write("Type Mark")
        note = self.note("D2")
        note.__dict__["_HorizontalAlignment"] = "Right"
        note.drag(2, 0)                 # its place is another corner of the same text now
        self.assertEqual(self.write(), "1 label updated")
        self.assertEqual((note.HorizontalAlignment, self.top(note)), ("Left", (10, round(20 - GAP, 6))))
        note.__dict__["_HorizontalAlignment"] = "Center"
        self.assertEqual(self.write(), "1 label updated", "also when its place is still the same")
        note.__dict__["_VerticalAlignment"] = "Bottom"
        self.assertEqual((self.write(), note.VerticalAlignment), ("1 label updated", "Top"))

    def test_a_pinned_note_stays(self):
        self.write("Type Mark")
        note = self.note("D2")
        note.Pinned = True
        self.part(GLASS).drag(2, 0)
        self.part(GLASS).kind.say("Type Mark", "D2A")
        self.changed()
        self.assertEqual((self.preview()["primary"]["label"], self.row("Single Glass")["pinned"]), ("Update 1 label", True))
        self.write()
        self.assertEqual((note.lines(), self.top(note)), (["D2A"], (10, round(20 - GAP, 6))))
        self.assertEqual(set(status for _, status in self.rows(self.preview())), {"same"})
        note.Pinned = False
        self.assertEqual(self.write(), "1 label updated")
        self.assertEqual(self.top(note), (12, round(20 - GAP, 6)), "now it goes along")

    def test_a_pinned_line_of_several(self):
        styles = dict((name, self.style("3/32\" Arial")) for name in ("Type Mark", "Width", "Height"))
        self.write("Type Mark", "Width", styles=styles)
        [width] = [note for note in self.notes() if note.lines() == ["3'-0\""] and 9 < note._coord.X < 14]
        width.Pinned = True
        self.changed()
        self.assertEqual(self.row("Single Glass", model=self.preview())["status"], "same")
        self.preview("Type Mark", "Height", "Width")
        self.assertEqual((self.row("Single Glass")["status"], self.row("Single Glass")["why"]),
                         ("held", "Its label, or a line of it, is pinned, so its lines can't be put in place. Unpin it first."), "or two lines would lie on each other")
        width.Pinned = False
        self.write()
        self.assertEqual([note.lines() for note in self.notes() if 9 < note._coord.X < 14 and note._coord.Y > 15], [["D2"], ["8'-0\""], ["3'-0\""]])

    def test_text_that_somebody_edited(self):
        self.write("Type Mark")
        self.note("D2")._text = "D2 (existing)"
        self.changed()
        self.assertTrue(self.row("Single Glass", model=self.preview())["edited"])
        self.assertEqual(self.write(), "1 label updated")
        self.assertEqual(self.note("D2").lines(), ["D2"])
        # The same change in the type and in the note is no matter.
        self.note("D2")._text = "D2B"
        self.part(GLASS).kind.say("Type Mark", "D2B")
        self.changed()
        self.assertEqual((self.row("Single Glass", model=self.preview())["status"], self.row("Single Glass")["edited"]), ("same", False))

    def test_from_one_note_to_one_for_each_line_and_back(self):
        self.write("Type Mark", "Width")
        ids = [note.Id.Value for note in self.notes()]
        styles = {"Type Mark": self.style("1/8\" Arial Bold"), "Width": self.style("3/32\" Arial")}
        self.note("D2").LeaderCount = 1
        self.assertEqual(self.write(styles=styles, remove_old=False), "5 labels updated")
        self.assertEqual((len(self.notes()), [number for number in ids if number not in self.doc.elements]), (10, []), "each note is its first line now, with its leader")
        self.assertEqual([note.lines() for note in self.notes() if note.LeaderCount], [["D2"]])
        [other] = [note for note in self.notes() if note.lines() == ["3'-0\""] and 9 < note._coord.X < 14]
        self.changed()
        self.assertFalse(self.row("Single Glass", model=self.preview(styles=None))["leaders"], "the one with the leader stays")
        other.LeaderCount = 2
        self.changed()
        self.assertTrue(self.row("Single Glass", model=self.preview())["leaders"], "one of them goes")
        self.write()
        self.assertEqual((other.lines(), other.Id.Value in self.doc.elements), (["D2", "3'-0\""], True), "and the one with more leaders stays")
        self.assertEqual(sorted(note.lines() for note in self.notes())[0], ["D1", "3'-0\""])
        self.assertEqual(len(self.notes()), 5)
        # A line less.
        self.write(styles=styles)
        self.assertEqual(self.write("Type Mark"), "5 labels updated")
        self.assertEqual([note.lines() for note in self.notes()], [["D1"], ["D2"], ["D3"], ["D1"], ["W1"]])

    def test_another_order_and_nothing_else(self):
        styles = dict((name, self.style("3/32\" Arial")) for name in ("Type Mark", "Width"))
        self.write("Type Mark", "Width", styles=styles)
        self.assertEqual(self.write("Width", "Type Mark"), "5 labels updated")
        self.assertEqual([note.lines()[0] for note in self.notes() if 9 < note._coord.X < 14 and note._coord.Y > 15], ["3'-0\"", "D2"])
        self.assertEqual(set(status for _, status in self.rows(self.preview())), {"same"})

    def test_a_line_does_not_become_another_one(self):
        """Its leader points at what it said, and it was moved for that."""
        styles = dict((name, self.style("3/32\" Arial")) for name in ("Type Mark", "Width", "Height"))
        self.write("Type Mark", "Width", styles=styles)
        [width] = [note for note in self.notes() if note.lines() == ["3'-0\""] and 9 < note._coord.X < 14]
        width.LeaderCount = 1
        width.drag(3, 0)
        self.changed()
        row = self.row("Single Glass", model=self.preview("Type Mark", "Height"))
        self.assertEqual((row["leaders"], row["fewer"], row["moved"]), (True, 0, False), "it doesn't repeat a line")
        self.write()
        [height] = [note for note in self.notes() if note.lines() == ["8'-0\""]]
        self.assertEqual((height.LeaderCount, self.top(height)[0], width.Id.Value in self.doc.elements), (0, 10, False))

    def test_every_line_keeps_its_own_note(self):
        styles = dict((name, self.style("3/32\" Arial")) for name in ("Type Mark", "Width", "Height"))
        self.write("Type Mark", "Width", "Height", styles=styles)
        ids = dict((note.lines()[0], note.Id.Value) for note in self.notes() if 9 < note._coord.X < 14 and note._coord.Y > 15)
        [width] = [self.doc.elements[ids[text]] for text in ids if text == "3'-0\""]
        width.drag(2, 0)
        self.write("Height", "Width", "Type Mark")
        after = [note for note in self.notes() if note.Id.Value in ids.values()]
        self.assertEqual([(note.lines()[0], note.Id.Value) for note in after], [(text, ids[text]) for text in ("8'-0\"", "3'-0\"", "D2")], "the same notes in another order")
        self.assertEqual([self.top(note)[0] for note in after], [10, 12, 10])
        [height] = [note for note in self.notes() if note.lines() == ["8'-0\""]]
        height._text = "8'-0\" (verify)"
        self.changed()
        self.assertEqual((self.row("Single Glass", model=self.preview("Width"))["edited"], self.row("Single Glass")["goes"], self.row("Single Glass")["own"]), (True, ["D2"], ["8'-0\" (verify)"]))
        self.write("Width")
        self.assertEqual([(note.Id.Value, self.top(note)[0]) for note in self.notes() if note.lines() == ["3'-0\""] and 9 < note._coord.X < 14], [(width.Id.Value, 12)])

    def test_another_note_takes_the_place_of_one_that_somebody_changed(self):
        styles = {"Type Mark": self.style("1/8\" Arial Bold"), "Width": self.style("3/32\" Arial")}
        self.write("Type Mark", "Width")
        self.note("D2").drag(1, -0.5)
        self.note("D3")._text = "D3 (existing)"
        self.note("W1").Pinned = True
        self.changed()
        self.preview(styles=styles)
        self.assertEqual([(row["status"], row["moved"], row["edited"], row["why"]) for row in self.model["rows"]], [
            ("update", False, False, ""), ("update", True, False, ""), ("update", False, True, ""), ("update", False, False, ""),
            ("held", False, False, "Its label, or a line of it, is pinned, so its lines can't be put in place. Unpin it first.")])
        self.assertEqual(self.write(), "4 labels updated")
        self.note("W1").Pinned = False
        self.write()
        self.assertEqual([self.top(note)[0] for note in self.notes() if 9 < note._coord.X < 14 and note._coord.Y > 15], [11, 11], "where somebody had put the first one")
        self.assertEqual(self.top(self.note("W1")), (10, round(2 - GAP, 6)))
        # And a line more goes where the others are.
        self.write("Type Mark", "Width", "Height", styles=dict(styles, Height=self.style("3/32\" Arial")))
        self.assertEqual([self.top(note)[0] for note in self.notes() if note.lines() == ["8'-0\""]], [11])
        # Of two that become one, a pinned one that would go is in the way.
        [size] = [note for note in self.notes() if note.lines() == ["5'-0\""]]
        size.Pinned = True
        self.changed()
        self.preview(styles=None)
        self.assertEqual((self.model["rows"][4]["status"], self.model["rows"][4]["why"]), ("held", "Its label is pinned, and a part of it would go. Unpin it first."))

    def test_an_old_label_that_is_pinned_stays(self):
        self.write("Type Mark")
        self.note("D3").Pinned = True
        self.doc.elements.pop(self.part(DOUBLE).Id.Value)
        self.changed()
        self.assertEqual([(each["goes"], each["held"]) for each in self.preview()["old"]], [(False, "It is pinned. Unpin it first.")])
        self.assertFalse(self.model["primary"]["enabled"])

    def test_labels_that_nobody_needs_anymore(self):
        self.write("Type Mark", "Description")
        window, gone = self.note("W1"), self.note("D3")
        self.doc.elements.pop(self.part(DOUBLE).Id.Value)
        self.changed()
        self.assertEqual(self.preview(names=[])["old"], [], "nothing is chosen, so nothing is old")
        self.preview("Description", remove_old=False)
        self.assertEqual([(each["text"], each["why"], each["goes"]) for each in self.model["old"]],
                         [("D3 Tür, zweiflügelig", "Its component is gone.", False), ("W1 —", "Its component has no value for these parameters now.", False)])
        self.assertEqual(self.write(), "3 labels updated")
        self.assertTrue(gone.Id.Value in self.doc.elements and window.Id.Value in self.doc.elements)
        self.assertEqual(self.preview(remove_old=True)["primary"], {"label": "Remove 2 old labels", "enabled": True, "why": ""})
        self.assertEqual(self.write(), "2 old labels removed")
        self.assertEqual([note.lines()[0] for note in self.notes()], ["Painted, flush", "Narrow stile", "Painted, flush"])
        self.assertIn(self.doc.note.Id.Value, self.doc.elements, "and nothing of somebody's own")

    def test_an_old_label_of_several_notes_goes_all_or_not_at_all(self):
        styles = {"Type Mark": self.style("1/8\" Arial Bold"), "Fire Rating": self.style("3/32\" Arial")}
        self.write("Type Mark", "Fire Rating", styles=styles)
        [mark, rating] = [note for note in self.notes() if 9 < note._coord.X < 14 and note._coord.Y > 15]
        self.doc.elements.pop(self.part(GLASS).Id.Value)
        self.doc.stuck.add(rating.Id.Value)
        done = self.apply()["done"]
        self.assertEqual((done["status"], [each["name"] for each in done["problems"]]), ("failed", ["D2 45 min"]))
        rating.GroupId = ElementId(5)
        self.changed()
        self.assertEqual([(each["text"], each["goes"], each["held"]) for each in self.preview()["old"]], [("D2 45 min", False, "Its label is in a group. Ungroup it first.")])
        rating.GroupId, self.doc.stuck = revit.NONE, set()
        self.assertEqual(self.write(), "1 old label removed", "one label, whatever it is made of")
        self.assertFalse(mark.Id.Value in self.doc.elements or rating.Id.Value in self.doc.elements)

    def test_the_label_of_a_component_that_is_hidden_stays(self):
        self.write("Type Mark")
        self.part(GLASS).is_hidden = True
        self.changed()
        self.assertEqual([(each["text"], each["goes"], each["held"]) for each in self.preview()["old"]], [("D2", False, "Its component is hidden in this legend.")])
        self.assertFalse(self.model["primary"]["enabled"])

    def test_nothing_goes_along_with_an_old_label(self):
        self.write("Type Mark")
        note = self.note("D2")
        self.doc.elements.pop(self.part(GLASS).Id.Value)
        leader = revit.revit_legends.Element(self.doc, "A part of the note")
        note.attached = [leader]
        self.assertEqual(self.write(), "1 old label removed", "what has no category is a part of it")
        other = self.note("D3")
        self.doc.elements.pop(self.part(DOUBLE).Id.Value)
        other.attached = [revit.revit_legends.Element(self.doc, "Somebody's dimension", "OST_Dimensions")]
        done = self.apply()["done"]
        self.assertEqual((done["status"], done["problems"]), ("failed", [{"name": "D3", "why": "Revit would delete something else along with it."}]))
        self.assertIn(other.attached[0].Id.Value, self.doc.elements)

    def test_a_type_that_cannot_be_read_costs_no_label(self):
        self.write("Type Mark")
        self.part(GLASS).kind = None
        self.changed()
        self.assertEqual((self.preview()["old"], self.row("Legend component")["status"], self.model["primary"]["why"]), ([], "held", "The labels that are left can't be changed now."))

    def test_two_notes_for_one_component(self):
        """Two people have run it before they synchronized."""
        self.write("Type Mark")
        first = self.note("D2")
        twin = revit.copy_of(first, self.view)
        for stored in twin.stored.values():
            stored = dict(stored, uid=twin.UniqueId)
            twin.stored = {key: stored for key in twin.stored}
        self.changed()
        self.assertEqual((self.row("Single Glass", model=self.preview())["fewer"], self.row("Single Glass")["goes"]), (1, []), "though no word goes")
        twin._text = "D2 (north)"
        self.changed()
        self.assertEqual((self.row("Single Glass", model=self.preview())["own"], self.row("Single Glass")["fewer"]), (["D2 (north)"], 0))
        twin._text = "D2"
        self.changed()
        self.assertEqual(self.write(), "1 label updated")
        self.assertEqual((first.Id.Value in self.doc.elements, twin.Id.Value in self.doc.elements), (True, False))


class CopyTests(ToolCase):
    def test_a_legend_that_was_duplicated(self):
        self.write("Type Mark", "Width", position="Top Center")
        self.note("D3").drag(2, 1)              # by hand, before it was copied
        copy = revit.duplicate(self.view, "Door types - Phase 2")
        swapped = [part for part in copy.shows if isinstance(part, revit.LegendComponent) and part.kind is self.part(GLASS).kind][0]
        swapped.kind = self.part(WINDOW).kind
        self.window_on(copy)
        self.assertEqual((self.state["names"], self.state["position"], self.init["again"]), (["Type Mark", "Width"], "Top Center", True))
        self.preview()
        self.assertEqual((set(status for _, status in self.rows()), self.model["strays"], self.model["old"]), ({"update"}, 0, []))
        self.assertTrue(all(row["copied"] for row in self.model["rows"]))
        self.assertEqual(self.write(), "5 labels updated")
        self.assertEqual((len(self.notes()), len([note for note in self.notes() if note.lines()[0] == "W1"])), (5, 2), "one label each, also for what was swapped")
        self.assertEqual(self.top(self.note("D3"))[0], 25, "two feet to the right, as it was")
        self.assertEqual(set(status for _, status in self.rows(self.preview())), {"same"})
        self.window_on(self.doc.legend)
        self.assertEqual([status for _, status in self.rows(self.preview())].count("same"), 4, "and the first legend is as it was")

    def test_a_component_that_was_copied_with_its_label(self):
        self.write("Type Mark")
        part = revit.copy_of(self.part(GLASS), self.view, 30, -10)
        label = revit.copy_of(self.note("D2"), self.view, 30, -10)
        part.kind = self.part(WINDOW).kind
        self.changed()
        self.assertEqual((self.preview()["primary"]["label"], self.model["strays"]), ("Update 1 label", 0))
        self.write()
        self.assertEqual((label.lines(), len(self.notes())), (["W1"], 6))
        self.assertEqual(self.note("D2").Id.Value in self.doc.elements, True)

    def test_a_copied_label_goes_with_the_component_beside_it(self):
        """Also when the label that it was copied from is gone, and one of the components has no place."""
        self.write("Type Mark")
        revit.copy_of(self.part(GLASS), self.view, 30, -10)
        label = revit.copy_of(self.note("D2"), self.view, 30, -10)
        self.doc.elements.pop(self.note("D2").Id.Value)
        revit.copy_of(self.note("W1"), self.view, 50, 50)
        self.part(DOUBLE).box = None
        self.assertEqual(self.write(), "1 label added, 1 updated")
        self.assertEqual((self.top(label)[0], sorted(self.top(note)[0] for note in self.notes() if note.lines() == ["D2"])), (40, [10, 40]), "one for each of them")
        self.assertEqual(json.loads(list(label.stored.values())[0]["record"])["by_hand"], [0, 0])
        self.assertEqual(self.preview()["strays"], 1)

    def test_a_legend_that_was_built_again(self):
        self.write("Type Mark", "Width", position="Top Right")
        for part in self.doc.parts:
            self.doc.elements.pop(part.Id.Value)
        revit.LegendComponent(self.doc, self.view, self.part(DOUBLE).kind, (100, 0, 106, 7))
        self.window_on(self.view)
        self.assertEqual((self.init["again"], self.state["names"], self.state["position"]), (True, ["Type Mark", "Width"], "Top Right"))
        self.assertEqual(self.preview()["primary"]["label"], "Add 1 label")
        self.assertEqual(len(self.model["old"]), 5)

    def test_a_value_that_the_copied_component_does_not_have(self):
        self.write("Fire Rating")
        copy = revit.duplicate(self.view, "Door types - Phase 2")
        [glass] = [part for part in copy.shows if isinstance(part, revit.LegendComponent) and part.kind is self.part(GLASS).kind]
        glass.kind = self.part(SINGLE).kind
        self.window_on(copy)
        self.assertEqual([(each["text"], each["goes"]) for each in self.preview()["old"]], [("45 min", True)], "it would be a wrong rating")
        self.write()
        self.assertEqual([note.lines() for note in self.notes()], [["90 min"]])

    def test_a_label_that_was_moved_and_copied_with_its_component(self):
        self.write("Type Mark")
        self.note("D2").drag(1, 0)
        revit.copy_of(self.part(GLASS), self.view, 30, 0)
        label = revit.copy_of(self.note("D2"), self.view, 30, 0)
        self.write()
        self.assertEqual((self.top(label)[0], sorted(self.top(note)[0] for note in self.notes() if note.lines() == ["D2"])), (41, [11, 41]))

    def test_a_component_that_became_much_larger(self):
        self.write("Type Mark")
        self.part(GLASS).box = (10, 20, 23, 28)
        self.assertEqual(self.write(), "1 label updated", "its words and its place are the same, and what it was made for isn't")
        copy = revit.duplicate(self.view, "Door types - Phase 2")
        self.window_on(copy)
        self.assertEqual((self.write(), len(self.notes())), ("5 labels updated", 5))

    def test_a_copied_label_that_nobody_needs(self):
        self.write("Type Mark", "Description")
        self.window_on(revit.duplicate(self.view, "Door types - Phase 2"))
        self.assertEqual([(each["text"], each["goes"]) for each in self.preview("Description")["old"]], [("W1 —", True)], "as in the first legend")

    def test_a_component_in_a_copy_that_is_larger_now(self):
        """Swapped for a wider type, its label has to be found all the same, or there would be two that say different things."""
        self.write("Type Mark")
        copy = revit.duplicate(self.view, "Door types - Phase 2")
        [glass] = [part for part in copy.shows if isinstance(part, revit.LegendComponent) and part.kind is self.part(GLASS).kind]
        glass.kind, glass.box = self.part(WINDOW).kind, (9.5, 20, 13.5, 27)
        self.window_on(copy)
        self.assertEqual((self.preview()["strays"], self.write()), (0, "5 labels updated"))
        self.assertEqual([(note.lines()[0], self.top(note)[0]) for note in self.notes() if 9 < note._coord.X < 14 and note._coord.Y > 15], [("W1", 9.5)])
        # And in the same legend.
        part = revit.copy_of(self.part(DOUBLE), self.doc.legend, 0, 30)
        label = revit.copy_of(self.note("D3", self.doc.legend), self.doc.legend, 0, 30)
        part.kind, part.box = self.part(SINGLE).kind, (21, 50, 24, 57)
        self.window_on(self.doc.legend)
        self.assertEqual(self.write(), "1 label updated")
        self.assertEqual((label.lines(), self.top(label)[0]), (["D1"], 21))

    def test_a_moved_label_in_a_copy_goes_with_its_own_component(self):
        self.write("Type Mark")
        self.note("D2").drag(6, 0)                      # nearer to the next door
        copy = revit.duplicate(self.view, "Door types - Phase 2")
        self.window_on(copy)
        self.write()
        self.assertEqual(sorted((note.lines()[0], self.top(note)[0]) for note in self.notes() if note._coord.Y > 15), [("D1", 0), ("D2", 16), ("D3", 20)])

    def test_a_copy_that_somebody_wrote_in_is_never_taken(self):
        self.write("Type Mark", "Width")
        copy = revit.copy_of(self.note("D2"), self.view, 4, 3)
        copy._text = "See A-601"
        styles = {"Type Mark": self.style("1/8\" Arial Bold"), "Width": self.style("3/32\" Arial")}
        for state in ({"styles": styles, "remove_old": False}, {}, {"styles": None}, {"names": ["Width"]}, {"position": "Top Left"}):
            self.changed()
            self.assertEqual(self.preview(**state)["strays"], 1)
            if self.model["primary"]["enabled"]:
                self.write()
        self.assertEqual(copy.lines(), ["See A-601"])
        # Nor when its first one is deleted, or in a copy of the legend.
        self.doc.elements.pop([note for note in self.notes() if 9 < note._coord.X < 11 and note._coord.Y > 15][0].Id.Value)
        self.assertEqual(self.write(), "1 label added")
        other = revit.duplicate(self.view, "Door types - Phase 2")
        self.window_on(other)
        self.assertEqual((self.preview()["strays"], self.write()), (1, "5 labels updated"))
        self.assertEqual([note.lines() for note in self.notes() if note.lines()[0].startswith("See")], [["See A-601"]])

    def test_an_edited_label_that_was_copied_with_its_component(self):
        self.write("Type Mark")
        self.note("D2")._text = "D2 (existing)"
        revit.copy_of(self.part(GLASS), self.view, 30, -10)
        copy = revit.copy_of(self.note("D2 (existing)"), self.view, 30, -10)
        self.changed()
        self.preview()
        self.assertEqual([(row["status"], row["why"]) for row in self.model["rows"] if row["label"].startswith("Single Glass")],
                         [("update", ""), ("held", "A text that says \u201cD2 (existing)\u201d is where its label goes. It began as a copy of another label. Move it away or delete it first.")])
        self.write()
        self.assertEqual(copy.lines(), ["D2 (existing)"], "nobody can tell whether it is more than a label")
        copy.drag(9, 0)
        self.assertEqual(self.write(), "1 label added")
        self.assertEqual(copy.lines(), ["D2 (existing)"])

    def test_an_edited_label_in_a_copy_stays_when_its_component_has_nothing_to_say(self):
        """It was held as long as the component had a value, and went as an old label when it had none."""
        self.write("Fire Rating")
        self.note("45 min")._text = "45 MIN (SEE SPEC)"
        part = revit.copy_of(self.part(GLASS), self.view, 30, -10)
        copy = revit.copy_of(self.note("45 MIN (SEE SPEC)"), self.view, 30, -10)
        part.kind = revit.FamilyType(self.doc, "Single Glass", "36\" x 96\" NR", [("Type Mark", "D2N"), ("Fire Rating", "")])
        self.changed()
        [old] = self.preview()["old"]
        self.assertEqual((old["text"], old["goes"], "45 MIN (SEE SPEC)" in old["held"]), ("45 MIN (SEE SPEC)", False, True))
        self.apply()
        self.assertIn(copy.Id.Value, self.doc.elements)

    def test_a_copy_of_a_line_that_the_label_does_not_have_anymore(self):
        """Somebody copied one line and left it there. It isn't a line of the label that was moved."""
        styles = dict((name, self.style("3/32\" Arial")) for name in ("Type Mark", "Width", "Height"))
        self.write("Type Mark", "Width", styles=styles)
        width = min([note for note in self.notes() if note.lines() == ["3'-0\""]], key=lambda note: abs(note._coord.X - 10))
        mine = revit.copy_of(width, self.view, 4, 2)
        self.changed()
        self.assertEqual(self.preview()["strays"], 1)
        self.write("Height")
        self.changed()
        model = self.preview()
        self.assertEqual((model["strays"], model["primary"]["enabled"], mine.Id.Value in self.doc.elements), (1, False, True), "all of it is done")

    def test_a_line_that_was_moved_by_itself_in_a_duplicated_legend(self):
        """It is still a line of the label that was copied along with it."""
        styles = dict((name, self.style("3/32\" Arial")) for name in ("Type Mark", "Width"))
        self.write("Type Mark", "Width", styles=styles)
        copy = revit.duplicate(self.view, "Phase 2")
        self.window_on(copy)
        self.note("D2", copy).drag(1, 0.5)
        self.changed()
        before = len(self.notes(copy))
        self.assertEqual(self.preview()["strays"], 0)
        self.write()
        self.assertEqual((len(self.notes(copy)), self.preview()["strays"], self.row("Single Glass")["status"]), (before, 0, "same"))

    def test_a_new_line_does_not_go_where_one_was_that_is_gone(self):
        styles = dict((name, self.style("3/32\" Arial")) for name in ("Type Mark", "Width", "Height"))
        self.write("Type Mark", "Width", styles=styles)
        self.note("D2").drag(5, 3)
        self.write("Width", "Height", styles=styles)
        self.preview()
        self.assertEqual((self.row("Single Glass")["status"], self.row("Single Glass")["moved"]), ("same", False), "it goes under the line that stays")
        for note in [note for note in self.notes() if 9 < note._coord.X < 14]:
            note.drag(5, 3)
        self.write("Type Mark", styles=styles)
        self.preview()
        self.assertEqual((self.row("Single Glass")["status"], self.row("Single Glass")["moved"]), ("same", True), "when none stays, the label is still where it was put")

    def test_the_settings_of_somebody_elses_copy_do_not_count(self):
        self.write("Type Mark")
        copy = revit.duplicate(self.view, "Other")
        self.window_on(copy)
        self.write("Description", position="Top Left")
        stray = revit.copy_of(self.note("Narrow stile"), self.doc.legend, 200, 200)
        self.window_on(self.doc.legend)
        self.assertEqual((self.state["names"], self.state["position"], self.preview()["strays"]), (["Type Mark"], "Bottom Left", 1))
        self.assertTrue(stray)
        revit.copy_of(self.note("D2"), self.doc.empty)
        self.window_on(self.doc.empty)
        self.assertEqual((self.init["again"], self.state["names"]), (False, []))

    def test_a_copy_that_is_somebodys_own_text(self):
        self.write("Type Mark")
        copy = revit.copy_of(self.note("D2"), self.view, 4, 3)
        copy._text = "See A-601"
        self.changed()
        self.assertEqual((self.preview()["strays"], self.model["old"], set(status for _, status in self.rows())), (1, [], {"same"}))
        self.part(GLASS).kind.say("Type Mark", "D9")
        self.write()
        self.assertEqual(copy.lines(), ["See A-601"])

    def test_a_label_that_was_cut_and_pasted(self):
        """The one that is pasted is another element."""
        self.write("Type Mark")
        old = self.note("D2")
        new = revit.copy_of(old, self.view, 1, 0)
        self.doc.elements.pop(old.Id.Value)
        self.assertEqual(self.write(), "1 label updated")
        self.assertEqual((self.top(new)[0], len(self.notes())), (11, 5))


class RefusalTests(ToolCase):
    def test_labels_that_cannot_be_changed_now(self):
        self.write("Type Mark")
        glass, double = self.note("D2"), self.note("D3")
        for part in (GLASS, DOUBLE):
            self.part(part).kind.say("Type Mark", "X" + str(part))
        glass.GroupId, self.doc.IsWorkshared, self.doc.borrowed = ElementId(77), True, [double.Id]
        self.changed()
        self.preview()
        self.assertEqual([(row["status"], row["why"]) for row in self.model["rows"][1:3]], [("held", "Its label is in a group. Ungroup it first."), ("held", "Someone else is editing its label.")])
        self.assertEqual((self.model["primary"]["enabled"], self.model["primary"]["why"]), (False, "The labels that are left can't be changed now."))
        self.doc.borrowed, self.doc.newer = [], [double.Id]
        self.changed()
        self.assertEqual(self.preview()["rows"][2]["why"], "Its label was changed in the central model. Reload Latest, then come back.")
        self.doc.IsDetached = True
        self.assertEqual(self.write(), "1 label updated")
        # An old one that can't go stays, and says why.
        self.doc.elements.pop(self.part(GLASS).Id.Value)
        self.changed()
        self.assertEqual([(each["goes"], each["held"]) for each in self.preview()["old"]], [(False, "Its label is in a group. Ungroup it first.")])

    def test_a_type_that_is_newer_in_the_central_model(self):
        self.write("Type Mark")
        self.part(GLASS).kind.say("Type Mark", "D2A")
        self.doc.IsWorkshared, self.doc.newer = True, [self.part(GLASS).kind.Id]
        self.changed()
        for newer in (self.part(GLASS).kind, self.part(GLASS)):
            self.doc.newer = [newer.Id]
            self.changed()
            self.assertEqual((self.preview()["rows"][1]["why"], self.model["old"]), ("It or its type was changed in the central model. Reload Latest, then come back.", []))

    def test_what_revit_refuses_costs_the_others_nothing(self):
        self.write("Type Mark")
        glass, double = self.note("D2"), self.note("D3")
        for part in (GLASS, DOUBLE, WINDOW):
            self.part(part).kind.say("Type Mark", "X" + str(part))
        gone = self.note("D1")
        self.doc.elements.pop(self.part(SINGLE).Id.Value)
        self.doc.stuck.update([glass.Id.Value, gone.Id.Value])
        done = self.apply()["done"]
        self.assertEqual((done["status"], done["summary"]), ("partial", "2 labels updated"))
        self.assertEqual(done["problems"], [{"name": "Single Glass : 36\" x 96\" (Front)", "why": "The text note can't be changed."}, {"name": "D1", "why": "ElementId cannot be deleted."}])
        self.assertEqual((glass.lines(), double.lines(), gone.Id.Value in self.doc.elements), (["D2"], ["X0"], True))
        self.doc.stuck.add(double.Id.Value)
        self.doc.elements.pop(self.part(WINDOW).Id.Value)
        self.doc.stuck.add(self.note("X2").Id.Value)
        done = self.apply()["done"]
        self.assertEqual((done["status"], done["summary"], len(done["problems"])), ("failed", "Nothing was changed", 3))
        self.assertEqual(self.doc.events[-1], "rollback Legend Labels")

    def test_a_new_label_that_revit_makes_otherwise(self):
        self.doc.notes_come_out = "something"
        done = self.apply("Type Mark")["done"]
        self.assertEqual((done["status"], done["problems"][0]["why"], self.notes()), ("failed", "Revit made something else of its label.", []))

    def test_a_label_that_revit_puts_elsewhere(self):
        real = revit.TextNote.Coord
        with mock.patch.object(revit.TextNote, "Coord", property(real.fget, lambda note, value: real.fset(note, value + XYZ(1, 0)))):
            self.assertEqual(self.apply("Type Mark", position="Top Left")["done"]["status"], "failed")
        self.assertEqual(self.notes(), [])

    def test_an_error_takes_everything_back(self):
        self.doc.failures = [("Legend Labels", ("Error", "The text is too long."))]
        done = self.apply("Type Mark")["done"]
        self.assertEqual((done["status"], done["problems"]), ("failed", [{"name": "", "why": "Revit took the change back: The text is too long."}]))
        self.assertEqual(self.notes(), [])
        self.doc.failures = [("Legend Labels", ("Warning", "Text overlaps."))]
        done = self.apply()["done"]
        self.assertEqual((done["status"], done["warnings"]), ("success", ["Revit warns: Text overlaps."]))
        # The reason for all of them comes before that of one.
        self.doc.failures = [("Legend Labels", ("Error", "The text is too long."))]
        self.doc.stuck.add(self.note("D2").Id.Value)
        done = self.apply(position="Top Left")["done"]
        self.assertEqual([each["why"] for each in done["problems"]], ["Revit took the change back: The text is too long.", "The text note can't be changed."])

    def test_something_breaks_on_the_way(self):
        changes = sys.modules[layout.web_host_package(PROFILE.config.technical) + ".changes"]
        fatal = changes.FATAL[0]
        with mock.patch.object(self.script.writer.stamps, "write", side_effect=fatal("The model is corrupt.")):
            done = self.apply("Type Mark")["done"]
        self.assertEqual((done["status"], done["summary"], self.notes()), ("failed", "Nothing was changed", []))
        self.assertIn("The model is corrupt.", done["problems"][0]["why"])
        with mock.patch.object(changes, "_take_back", side_effect=changes.Unsure("Look at the project.")):
            with mock.patch.object(self.script.writer.stamps, "write", side_effect=fatal("The model is corrupt.")):
                done = self.apply("Type Mark")["done"]
        self.assertEqual((done["status"], done["summary"], done["problems"][0]["why"]), ("failed", "The change may be partly there", "Look at the project."))

    def test_one_label_that_cannot_be_taken_back_calls_off_all_of_them(self):
        changes = sys.modules[layout.web_host_package(PROFILE.config.technical) + ".changes"]
        real, self.doc.stuck = changes._take_back, {self.doc.last_id + 1}

        def unsure(change):
            real(change)
            if isinstance(change, changes.DB.SubTransaction):
                raise changes.Unsure("Look at the project.")
        with mock.patch.object(changes, "_take_back", side_effect=unsure):
            done = self.apply("Type Mark", position="Top Left")["done"]
        self.assertEqual((done["summary"], self.notes()), ("The change may be partly there", []))

    def test_another_add_in_changes_a_label_at_commit(self):
        def meanwhile(name):
            self.note("D2")._text = "other"
        self.doc.at_commit = meanwhile
        done = self.apply("Type Mark")["done"]
        problem = {"name": "Single Glass : 36\" x 96\" (Front)", "why": "Revit or another add-in changed this label afterward. Look at it."}
        self.assertEqual((done["status"], done["problems"]), ("partial", [problem]))

        def another_style(name):
            for note in self.notes():
                if 9 < note._coord.X < 14 and note._coord.Y > 15:
                    note.kind = named(self.doc, "1/16\" Arial").Id
        def elsewhere(name):
            self.note("D2").drag(10, 0)

        def without_a_mark(name):
            self.note("D2").stored = {}
        def without_a_style(name):
            self.note("D2").kind = revit.NONE
        def with_another_mark(name):
            note = self.note("D2")
            note.stored = {key: dict(stored, line="Other") for key, stored in note.stored.items()}
        for change in (elsewhere, without_a_mark, without_a_style, with_another_mark):
            for note in self.notes():
                self.doc.elements.pop(note.Id.Value)
            self.doc.at_commit = change
            self.assertEqual(self.apply("Type Mark")["done"]["problems"], [problem], change.__name__)
        self.doc.at_commit = None
        with mock.patch.object(self.script.writer.Labels, "changed_since", side_effect=ZeroDivisionError):
            done = self.apply("Type Mark", position="Top Left")["done"]
        self.assertEqual((done["status"], done["problems"][0]["why"]), ("partial", "The labels are written, and Revit did not let them be read again. Look at the legend."))
        self.doc.at_commit = another_style
        styles = {"Type Mark": self.style("1/8\" Arial Bold"), "Width": self.style("3/32\" Arial")}
        self.assertEqual(self.apply("Type Mark", "Width", styles=styles)["done"]["problems"], [problem], "once, though both of its lines are others")

    def test_a_run_does_what_the_window_showed(self):
        self.write("Type Mark")
        old = self.note("W1")
        self.preview("Type Mark", "Width")
        self.part(GLASS).kind.say("Type Mark", "D2A")
        self.doc.elements.pop(self.part(WINDOW).Id.Value)
        self.part(PLAN).drag(1, 0)
        new = revit.LegendComponent(self.doc, self.view, self.part(WINDOW).kind, (50, 0, 54, 5))
        found = self.call("apply", revision=self.model["revision"])["changed"]
        self.assertEqual(found, [{"name": "Single Glass : 36\" x 96\" (Front)", "what": "Its label has changed, or what it will say."}, {"name": "Fixed : 48\" x 60\" (Front)", "what": "It is new in this legend."},
                                 {"name": "Fixed : 48\" x 60\" (Front)", "what": "It is gone from this legend."}, {"name": "W1", "what": "This old label would go, too, or not as it was."}])
        self.assertEqual((self.note("D2").lines(), old.Id.Value in self.doc.elements), (["D2"], True), "nothing is written")
        self.assertIn("The preview has changed", self.refused("apply", revision=self.model["revision"]), "a plan is good for one press")
        self.assertEqual(self.write(), "1 label added, 4 updated, 1 old one removed")
        self.assertTrue(new)
        self.preview(style=self.style("1/16\" Arial"))
        self.doc.elements.pop(named(self.doc, "1/16\" Arial").Id.Value)
        self.assertIn({"name": "", "what": "A text style that you chose is gone from the project."}, self.call("apply", revision=self.model["revision"])["changed"])

    def test_somebody_edits_or_copies_a_label_that_was_going_to_change(self):
        self.write("Type Mark")
        what = {"name": "Single Glass : 36\" x 96\" (Front)", "what": "Its label has changed, or what it will say."}
        self.preview(position="Top Left")
        self.note("D2")._text = "D2 (existing)"
        self.assertEqual(self.call("apply", revision=self.model["revision"])["changed"], [what], "nobody has said that this would be lost")
        self.preview()
        self.note("D2 (existing)")._text = "D2 (existing), see A-601"
        self.assertEqual(self.call("apply", revision=self.model["revision"])["changed"], [what], "and this is more than that")
        self.note("D2 (existing), see A-601")._text = "D2 (existing)"
        self.preview()
        first = self.note("D2 (existing)")
        twin = revit.copy_of(first, self.view)
        twin.stored = {key: dict(stored, uid=twin.UniqueId) for key, stored in first.stored.items()}
        self.assertEqual(self.call("apply", revision=self.model["revision"])["changed"], [what])

    def test_what_else_can_change_before_the_press(self):
        self.write("Type Mark")
        self.part(GLASS).kind.say("Type Mark", "D2A")
        self.changed()
        self.preview(position="Top Right")
        self.note("D2").Pinned = True
        self.assertEqual([each["name"] for each in self.call("apply", revision=self.model["revision"])["changed"]], ["Single Glass : 36\" x 96\" (Front)"], "it was going to move")
        self.note("D2").Pinned = False
        self.part(GLASS).kind.say("Type Mark", "D2")
        self.changed()
        self.preview(position="Top Left")
        self.doc.legend._scale = 96
        self.assertEqual(self.call("apply", revision=self.model["revision"])["changed"], [{"name": "", "what": "The legend has another scale."}])
        self.write()
        self.doc.elements.pop(self.part(GLASS).Id.Value)
        self.changed()
        self.assertEqual(self.preview()["primary"]["label"], "Remove 1 old label")
        self.note("D2").Pinned = True
        self.assertEqual(self.call("apply", revision=self.model["revision"])["changed"], [{"name": "D2", "what": "This old label would not go anymore."}])
        self.note("D2").Pinned = False
        self.changed()
        self.preview()
        self.note("D2").LeaderCount = 1
        self.assertEqual(self.call("apply", revision=self.model["revision"])["changed"], [{"name": "D2", "what": "This old label would go, too, or not as it was."}])

    def test_only_the_last_preview_can_run(self):
        first = self.preview("Type Mark")["revision"]
        self.preview("Width")
        self.assertIn("The preview has changed", self.refused("apply", revision=first))
        self.assertEqual(self.notes(), [])

    def test_one_step_to_undo_and_the_view_is_painted(self):
        self.write("Type Mark")
        self.assertEqual([each for each in self.doc.events if each.startswith(("start", "commit"))], ["start Legend Labels", "commit Legend Labels"])
        self.assertEqual(self.doc.painted, 1)
        self.script.uidoc.RefreshActiveView = lambda: 1 / 0
        self.assertEqual(self.write(position="Top Left"), "5 labels updated", "what is done is done")

    def test_a_project_without_text_types(self):
        for kind in [each for each in self.doc.all() if isinstance(each, revit.TextNoteType)]:
            self.doc.elements.pop(kind.Id.Value)
        self.window_on(self.view)
        self.assertEqual((self.state["style"], self.preview("Type Mark")["primary"]["why"]), (None, "This project has no text style."))

    def test_notes_that_only_look_like_the_tools(self):
        self.write("Type Mark")
        note = self.note("D2")
        [key] = note.stored
        for change in ({"record": "{"}, {"record": "[]"}, {"record": json.dumps(dict(json.loads(note.stored[key]["record"]), version=9))},
                       {"record": json.dumps(dict(json.loads(note.stored[key]["record"]), scale=0))}, {"record": json.dumps(dict(json.loads(note.stored[key]["record"]), at=[1]))}):
            with self.subTest(change=change):
                before, note.stored = note.stored, {key: dict(note.stored[key], **change)}
                self.changed()
                self.assertEqual(self.row("Single Glass", model=self.preview())["status"], "new", "it is somebody's own, or from a newer version")
                note.stored = before

    def test_the_page_reports_its_errors(self):
        self.assertEqual(self.call("client_error", message="x", stack="y"), {"logged": True})


if __name__ == "__main__":
    unittest.main()
