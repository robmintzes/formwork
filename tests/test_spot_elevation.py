# SPDX-License-Identifier: MIT
"""Custom Spot Elevation: its words, and the generated tool on a stand-in for Revit."""

from __future__ import annotations

import json
from pathlib import Path
import unittest
from unittest import mock

from tests.support import revit_curves, revit_spots, spot_elevation
from tests.support.revit_spots import Canceled, Family, Level, Parameter, PARAMETERS, SpotDimensionType, View, XYZ, click
from tests.test_tool_ports import profile

HEAD = XYZ(9, 0, 6)


class SpotCase(unittest.TestCase):
    def setUp(self) -> None:
        self.doc, self.alerts, self.does = revit_spots.project(), [], lambda window: None
        context = spot_elevation.loaded(profile("bimxbert"), self.doc, self.alerts, lambda window: self.does(window))
        self.script = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.words, self.vocabulary = self.script.words, spot_elevation.vocabulary_of(self.script)
        self.target, self.plain, self.project_based, self.bare = [kind.Id.Value for kind in self.doc.kinds]
        self.basement, self.level_1, self.level_2 = [level.Id.Value for level in sorted(self.doc.levels, key=lambda level: level.ProjectElevation)]

    def window(self, clicked=None, head=HEAD):
        return self.script.SpotWindow(self.doc, self.doc.view, self.vocabulary, clicked or click(self.doc.counter, "counter:SURFACE", 5, 3), head)

    def spots(self) -> list:
        return [each for each in self.doc.all() if isinstance(each, revit_spots.Spot)]

    def kinds(self) -> list:
        return sorted(each._name for each in self.doc.all() if isinstance(each, SpotDimensionType))


class WordsTests(SpotCase):
    def suggest(self, family, kind="", category="OST_Casework") -> list:
        return self.words.suggested(self.vocabulary, family, kind, category)

    def test_labels_that_fit(self) -> None:
        for given, labels in ((("CG - Base Cabinet", "36 Counter"), ["COUNTER", "BACKSPLASH", "CABINET"]), (("Bar Stool", "", "OST_Furniture"), ["STOOL", "SEAT"]), (("Back Bar",), ["BAR", "COUNTER"]), (("Grab Bar",), []),
                              (("Compound Ceiling", "Gyp", "OST_Ceilings"), ["FINISH CEILING", "SOFFIT"]), (("Compound Ceiling", "Soffit 1", "OST_Ceilings"), ["SOFFIT", "FINISH CEILING"]), (("BAR - Thing",), []),
                              (("Bed - King", "", "OST_Furniture"), ["BED"]), (("Embedded",), []), (("Table Lamp", "", "OST_Furniture"), []), (("Counter", "", "OST_Walls"), [])):
            self.assertEqual(self.suggest(*given), labels, given)

    def test_rules_of_a_firm(self) -> None:
        words = self.words.vocabulary_in(json.dumps({"prefixes": [" t.o. "], "labels": dict.fromkeys("ABCDEF", True), "rules": [
            {"categories": ["OST_Casework"], "suggest": ["F"]}, {"words": ["coat rack"], "suggest": ["B"]}, {"words": ["rack"], "categories": ["OST_Casework"], "suggest": ["A", "B", "C", "D", "E"]}]}))
        self.assertEqual(words["prefixes"], ["T.O."])
        for given, labels in ((("Coat Hook", "", "OST_Casework"), ["F"]), (("Coat Rack", "", "OST_Walls"), ["B"]), (("Rack", "", "OST_Casework"), ["A", "B", "C", "D"]), (("Old Coat Rack", "", "OST_Casework"), ["A", "B", "C", "D"]), (("Rack",), [])):
            self.assertEqual(self.words.suggested(words, given[0], "", given[2] if len(given) > 2 else ""), labels, given)

    def test_the_firms_words_can_be_wrong(self) -> None:
        good = {"prefixes": ["T/"], "labels": {"Counter": True}, "rules": [{"words": ["counter"], "suggest": ["counter"]}]}
        self.assertEqual(self.words.vocabulary_in(json.dumps(good))["labels"], {"COUNTER": True})
        for change, why in (("{", "can't be used"), ([], "it needs"), ({**good, "prefixes": "T/"}, "it needs"), ({**good, "labels": ["x"]}, "it needs"), ({**good, "rules": 5}, "it needs"), ({**good, "rules": [{"suggest": ["COUNTER"]}]}, "each rule needs"),
                            ({**good, "rules": [{"words": ["a"], "suggest": ["TABLE"]}]}, "a rule suggests TABLE, which isn't in")):
            with self.assertRaisesRegex(ValueError, "^labels.json of Custom Spot Elevation can't be used: .*" + why if why != "can't be used" else why):
                self.words.vocabulary_in(change if isinstance(change, str) else json.dumps(change))

    def test_what_is_written_on_the_drawing(self) -> None:
        for text, prefix, label in (("counter", "T.O.", "T.O. COUNTER"), ("COUNTER", "", "COUNTER"), (" b.o.  soffit ", "T.O.", "B.O. SOFFIT"), ("FINISH CEILING", "T.O.", "FINISH CEILING"), ("t.o. fin floor", "", "T.O. FIN FLOOR"),
                                    ("ledge", "B.O.", "B.O. LEDGE"), ("ledge", "X", "LEDGE"), ("", "T.O.", "")):
            self.assertEqual(self.words.label_in(text, prefix, self.vocabulary), label)
        for text, why in (("x" * 61, "up to 60 letters"), ("[]", "needs a letter"), ("- .", "needs a letter"), ("a\x07b", "needs a letter")):
            with self.assertRaisesRegex(ValueError, why):
                self.words.label_in(text, "", self.vocabulary)

    def test_labels_of_the_firm_and_of_the_symbol(self) -> None:
        found = self.words.all_labels(self.vocabulary, ["T.O. Counter", "B.O. LEDGE", "T.O. LEDGE", "Ledge", "T.O. FIN FLOOR"])
        there = {each["label"]: (each["takes"], each["there"]) for each in found if each["there"]}
        self.assertEqual((there, len(found), found[0]["label"]), ({"COUNTER": (True, ["T.O."]), "LEDGE": (True, ["", "T.O.", "B.O."]), "T.O. FIN FLOOR": (False, [""])}, 20, "ARM"))
        found = self.words.all_labels({"prefixes": [], "labels": {"BAR: TOP": True}}, ["Bar- top"])
        self.assertEqual(found, [{"label": "BAR: TOP", "takes": True, "there": [""]}], "Revit takes no colon in the name of a type")

    def test_which_type_shows_a_label(self) -> None:
        for types, answer in (([("x", True, 2), ("COUNTER", True, 1)], (1, "")), ([("COUNTER", False, 1), ("x", True, 2)], (2, "")), ([("Target", False, 1)], (None, "COUNTER")),
                              ([("counter", False, 1)], (None, "COUNTER - Target")), ([("counter", False, 1), ("COUNTER - Target", False, 2)], (None, "COUNTER - Target (2)"))):
            self.assertEqual(self.words.type_for("COUNTER", "Target", types), answer)
        self.assertEqual([self.words.plain_name("A", taken) for taken in ([], ["a - no arrowhead"])], ["A - No Arrowhead", "A - No Arrowhead (2)"])
        self.assertEqual(self.words.plain_name("A - No Arrowhead", ["A - No Arrowhead"]), "A - No Arrowhead (2)")

    def test_the_level_under_a_height(self) -> None:
        for height, level in ((9, 1), (0, 1), (-3, 2), (-50, 2), (20, 3)):
            self.assertEqual(self.words.level_under([(3, 14.0), (1, 0.0), (2, -10.0)], height), level)
        self.assertIsNone(self.words.level_under([], 5))


class WindowTests(SpotCase):
    def test_what_the_page_starts_with(self) -> None:
        data = self.window().init_data()
        json.dumps(data)
        self.assertEqual({key: data[key] for key in ("what", "suggested", "prefixes", "type", "level")},
                         {"what": "Casework: CG - Base Cabinet", "suggested": ["COUNTER", "BACKSPLASH", "CABINET"], "prefixes": ["T.O.", "B.O."], "type": self.target, "level": self.level_1})
        self.assertEqual([(each["name"], each["labels"]) for each in data["types"]], [("No Symbol", False), ("Project", True), ("Target", True), ("Target Plain", True)])
        self.assertEqual([each["name"] for each in data["levels"]], ["Basement", "Level 1", "Level 2"])
        self.assertEqual((self.spots(), self.doc.events[-1]), ([], "taken back: Custom Spot Elevation"), "trying it out leaves nothing")

    def test_a_label_for_each_type(self) -> None:
        window = self.window()
        self.assertEqual({each["label"] for each in window.labels(self.target) if each["there"]}, {"BAR", "COUNTER", "SOFFIT"})
        self.assertEqual(window.labels(self.bare), [])

    def test_what_would_be_made(self) -> None:
        window = self.window()
        empty = {"label": "", "value": "3'-0\"", "new": "", "note": "", "problem": ""}
        for given, found in (((self.target, self.level_1), {}), ((self.target, self.basement, "soffit", "B.O."), {"label": "B.O. SOFFIT", "value": "13'-0\"", "new": "Level Target"}), ((self.target, self.level_1, "counter", "T.O."), {"label": "T.O. COUNTER"}),
                             ((self.bare, self.level_1, "x"), {"label": "X", "problem": "This type has no symbol, so it can't have a label. Choose another type."}),
                             ((self.project_based, self.level_1), {"value": "", "note": "This type measures from the project's base point or the survey point, and not from a level."}),
                             ((self.target, self.level_1, "?" * 5), {"problem": "A label needs a letter or a number."})):
            self.assertEqual(window.preview(*given), {**empty, **found}, given)
        tried = len(self.doc.tried)
        window.preview(self.target, self.level_1, "a")
        self.assertEqual(len(self.doc.tried), tried, "each type and level is only tried once")

    def test_what_is_wrong_makes_nothing(self) -> None:
        window = self.window()
        self.assertEqual(window.execute(self.target, self.level_1, "?" * 5), {"made": "", "why": "A label needs a letter or a number."})
        self.assertEqual(self.spots(), [])

    def test_types_of_other_things_arent_offered(self) -> None:
        SpotDimensionType(self.doc, "Northing").StyleType = "SpotCoordinate"
        self.assertNotIn("Northing", [each["name"] for each in self.window().init_data()["types"]])

    def test_a_spot_with_a_label_that_is_there(self) -> None:
        window = self.window()
        self.assertEqual(window.execute(self.target, self.level_1, "counter", "T.O."), {"made": "T.O. COUNTER"})
        spot, = self.spots()
        self.assertEqual((spot.kind._name, spot.level._name, spot.stable, spot.turned_over), ("T.O. COUNTER", "Level 1", "counter:SURFACE", False))
        self.assertEqual(self.doc.GetElement(spot.kind.get_Parameter(PARAMETERS.SPOT_ELEV_SYMBOL).value)._name, "T.O. Counter")
        self.assertEqual(spot.kind.get_Parameter(PARAMETERS.SPOT_ELEV_LEADER_ARROWHEAD).value, revit_curves.NONE)
        self.assertEqual((window.notes, self.doc.opened, self.kinds()), (["The type T.O. COUNTER is new. It is used again the next time."], [], ["No Symbol", "Project", "T.O. COUNTER", "Target", "Target Plain"]))
        with self.assertRaisesRegex(ValueError, "made already"):
            window.preview(self.target, self.level_1)
        self.window().execute(self.target, self.level_1, "counter", "T.O.")
        self.assertEqual(len(self.kinds()), 5, "and the next time it is used again")

    def test_the_label_stands_level_with_the_point(self) -> None:
        for x, side, text in ((9, 1, 0.5), (1, -1, -0.5), (9, 1, -0.5)):
            self.doc.text_side = text
            window = self.window(head=XYZ(x, 0, 1))
            window.execute(self.plain, self.level_1)
            spot = self.spots()[-1]
            self.assertAlmostEqual(spot.LeaderEndPosition.Z, 3.001)
            self.assertAlmostEqual(spot.LeaderShoulderPosition.X, x + side * 1.5, msg="three eighths of an inch at 1/4 inch to the foot")
            self.assertEqual((spot.LeaderHasShoulder, (spot.TextPosition.X - x) * side > 0, spot.is_reset), (True, True, True), "with the number under the label")
        self.doc.moves_text = False
        self.assertEqual(self.window().execute(self.plain, self.level_1)["made"], "3'-0\"", "some types say where the number is")

    def test_a_label_that_is_new_to_the_symbol(self) -> None:
        old = self.doc.symbol
        window = self.window()
        self.assertEqual(window.execute(self.target, self.level_1, "ledge", "B.O.")["made"], "B.O. LEDGE")
        self.assertIsNot(self.doc.symbol, old)
        self.assertEqual(self.doc.symbol.texts, {"T.O. Counter": "T.O. COUNTER", "SOFFIT": "SOFFIT", "Bar": "BAR", "B.O. LEDGE": "B.O. LEDGE"})
        self.assertEqual((self.doc.opened[0].closed, self.spots()[0].kind._name), ([True], "B.O. LEDGE"))
        manager = self.doc.opened[0].FamilyManager
        self.assertEqual({parameter.Definition.Name for parameter in manager.Parameters}, {"T.O. Counter", "SOFFIT", "Bar", "Offset", "B.O. LEDGE"})
        made = {parameter.Definition.Name: value for parameter, value in manager.Types[-1].values.items()}
        self.assertEqual(made, {"T.O. Counter": 0, "SOFFIT": 0, "Bar": 0, "B.O. LEDGE": 1, "Offset": 1}, "the rest is as in SOFFIT, which this type of spot elevations shows")
        self.window().execute(self.plain, self.level_1, "B.O. ledge")
        self.assertEqual(len(self.doc.opened), 1)

    def test_a_new_label_is_a_copy_of_the_one_that_is_shown(self) -> None:
        copied = []
        real = self.script.symbols.DB.ElementTransformUtils.CopyElement
        with mock.patch.object(self.script.symbols.DB.ElementTransformUtils, "CopyElement", staticmethod(lambda source, key, vector: copied.append(source.GetElement(key).Text) or real(source, key, vector))):
            self.window().execute(self.target, self.level_1, "ledge")
            self.window().execute(self.plain, self.level_1, "shelf")
        self.assertEqual(copied, ["SOFFIT", "BAR"])

    def test_other_texts_in_the_symbol_are_no_labels(self) -> None:
        self.doc.symbol.has_switches, self.doc.symbol.has_extras = False, True
        self.assertRegex(self.window().execute(self.target, self.level_1, "ledge")["why"], "has no text that a Yes/No parameter of its type shows or hides")

    def test_a_label_that_cant_be_added(self) -> None:
        window = self.window()

        def refused(label, why) -> None:
            answer = window.execute(self.target, self.level_1, label)
            self.assertEqual(answer["made"], "")
            self.assertRegex(answer["why"], why)
        refused("Offset", "has a parameter with the name Offset already")
        self.doc.symbol.has_switches = False
        refused("Ledge", "^The symbol Level Target has no text that a Yes/No parameter of its type shows or hides")
        self.doc.symbol.has_switches, self.doc.symbol.IsEditable = True, False
        refused("Ledge", "doesn't let the symbol Level Target be edited")
        self.doc.symbol.IsEditable, self.doc.IsWorkshared, self.doc.borrowed = True, True, [self.doc.symbol.symbols[1]]
        refused("Ledge", "^Somebody else is editing the symbol Level Target")
        self.doc.IsWorkshared, self.doc.loads_nothing = False, True
        refused("Ledge", "the new label isn't in it")
        self.assertEqual((len(self.doc.opened), all(each.closed for each in self.doc.opened), self.spots(), len(self.kinds())), (3, True, [], 4))
        self.doc.loads_nothing = False
        self.assertEqual(window.execute(self.target, self.level_1, "Ledge")["made"], "LEDGE", "and it can be tried again")

    def test_a_spot_without_a_label(self) -> None:
        window = self.window()
        self.assertEqual(window.execute(self.target, self.level_1), {"made": "3'-0\""})
        self.assertEqual((self.spots()[0].kind._name, window.notes), ("Target - No Arrowhead", ["The type Target - No Arrowhead is new. It is used again the next time."]))
        self.window().execute(self.target, self.level_1)
        bar = next(self.doc.GetElement(key) for key in self.doc.symbol.symbols if self.doc.GetElement(key)._name == "Bar")
        SpotDimensionType(self.doc, "Another like Plain", bar)
        self.window().execute(self.plain, self.level_1)
        self.assertEqual([spot.kind._name for spot in self.spots()[1:]], ["Target - No Arrowhead", "Target Plain"], "a type without an arrowhead is used as it is")

    def test_types_that_look_different_arent_used(self) -> None:
        symbol = next(self.doc.GetElement(key) for key in self.doc.symbol.symbols if self.doc.GetElement(key)._name == "SOFFIT")
        for name, color, arrow in (("SOFFIT", 7, False), ("Soffit 2", 0, True)):
            SpotDimensionType(self.doc, name, symbol, arrow=arrow, color=color)
        SpotDimensionType(self.doc, "Soffit 3", symbol).accuracy = 0.5
        for name, parameter in (("Soffit 4", Parameter("LEADER_LINE", self.doc.view.Id, "ElementId")), ("Soffit 5", Parameter("TEXT_SIZE_2", 0.5, "Double"))):
            SpotDimensionType(self.doc, name, symbol).Parameters.append(parameter)
        self.window().execute(self.target, self.level_1, "SOFFIT")
        self.assertEqual(self.spots()[0].kind._name, "SOFFIT - Target")
        SpotDimensionType(self.doc, "Like it", symbol).Parameters.append(Parameter("HOW_MANY", 5, "Integer", True))          # nobody chose that
        del self.doc.elements[self.spots()[0].kind.Id.Value]
        self.window().execute(self.target, self.level_1, "SOFFIT")
        self.assertEqual(self.spots()[-1].kind._name, "Like it")

    def test_a_type_that_measures_from_somewhere_else(self) -> None:
        window = self.window()
        window.execute(self.project_based, self.level_2)
        self.assertEqual((self.spots()[0].level, window.notes), (None, ["This type doesn't measure from a level, so Level 2 doesn't count."]))

    def test_revit_refuses(self) -> None:
        window = self.window()
        self.doc.failures = [("Custom Spot Elevation", ("Error", "Can't create it."))]
        self.assertRegex(window.execute(self.target, self.level_1)["why"], "Can't create it.")
        self.assertEqual((self.spots(), len(self.kinds())), ([], 4))
        self.doc.failures = [("Custom Spot Elevation", ("Warning", "It is slightly off."))]
        window.execute(self.plain, self.level_1)
        self.assertEqual(window.notes, ["Revit: It is slightly off."])

    def test_the_type_is_remembered(self) -> None:
        self.window().execute(self.plain, self.level_1)
        self.assertEqual(self.window().init_data()["type"], self.plain)
        del self.doc.elements[self.plain]
        self.assertEqual(self.window().init_data()["type"], self.target)
        self.doc.usual = Level(self.doc, "gone", 0)
        self.assertEqual(self.window().init_data()["type"], self.bare, "the first one, when Revit's own isn't one of them")

    def test_a_project_that_was_closed(self) -> None:
        window = self.window()
        self.doc.IsValidObject = False
        for call in (window.init_data, window.labels, window.preview, window.execute):
            with self.assertRaisesRegex(ValueError, "Close this window, too"):
                call()

    def test_errors_of_the_page_are_logged(self) -> None:
        self.window().client_error("oh", "line 5")
        self.assertEqual(self.script.logged[-2:], ["Custom Spot Elevation client error: oh", "Custom Spot Elevation client stack: line 5"])


class MeasuringTests(SpotCase):
    def refused(self, clicked) -> str:
        with self.assertRaises(self.script.Refused) as caught:
            self.window(clicked)
        return str(caught.exception)

    def test_a_place_that_revit_cant_measure_is_looked_for_near_it(self) -> None:
        self.doc.unmeasurable = {"counter:SURFACE"}
        self.window(click(self.doc.counter, "counter:SURFACE", 5, 3)).execute(self.plain, self.level_1)
        self.assertEqual(self.spots()[0].stable, "counter:1:LINEAR")
        self.assertEqual(self.doc.tried[:2], ["counter:SURFACE", "counter:1:LINEAR"])

    def test_the_other_sides_of_what_was_clicked_come_first(self) -> None:
        self.doc.ceiling.geometry = [revit_spots.Solid([revit_spots.Face("x:1:SURFACE", XYZ(0, 0, 9.01)), revit_spots.Face("x:2:SURFACE", XYZ(0, 0, 9.05)), revit_spots.Face("x:-9999:SURFACE", XYZ(0, 0, 9)), revit_spots.Face(None, XYZ(0, 0, 9)),
                                                        revit_spots.Face("x:5:SURFACE", XYZ(3, 0, 9))],
                                                       [revit_spots.Edge("x:3:LINEAR", XYZ(0.05, 0, 9), XYZ(5, 0, 9))])]
        self.doc.ceiling.drawn = [revit_spots.Solid([revit_spots.Face("x:4:SURFACE", XYZ(0, 0, 9.06))])]
        self.doc.view.Scale = 1
        found = self.script.reader.places(self.doc, self.doc.view, click(self.doc.ceiling, "x:2:LINEAR/1", 0, 9))
        self.assertEqual([name for name, _ in found], ["x:2:LINEAR/1", "x:2:SURFACE", "x:1:SURFACE", "x:3:LINEAR", "x:4:SURFACE"])
        self.assertEqual((found[3][1].X, found[4][1].Z), (0.05, 9.06), "the end of the edge, and what only this view cuts, up to an inch away")
        self.assertEqual(self.script.logged, [])

    def test_a_line_that_only_the_view_shows(self) -> None:
        self.assertRegex(self.refused(click(self.doc.stool, "stool:-9999:LINEAR", 8.5, 2)), "^Revit can't measure there. Click a face or a straight edge of something that is built in 3D. Lines that a family only draws")
        self.doc.stool.geometry = [revit_spots.Solid([revit_spots.Face("seat:SURFACE", XYZ(8.5, 0, 2.02), 1)])]
        self.window(click(self.doc.stool, "stool:-9999:LINEAR", 8.5, 2)).execute(self.plain, self.level_1)
        self.assertEqual((self.spots()[0].stable, round(self.spots()[0].point.Z, 6)), ("seat:SURFACE", 2.02))

    def test_only_what_is_near_counts(self) -> None:
        found = self.script.reader.places(self.doc, self.doc.view, click(self.doc.counter, "x:1:SURFACE", 5, 2))
        self.assertEqual([name for name, _ in found], ["x:1:SURFACE"], "a foot away is another thing")
        found = self.script.reader.places(self.doc, self.doc.view, click(self.doc.counter, "counter:1:SURFACE", 6.2, 3))
        self.assertEqual([(name, round(point.X, 6)) for name, point in found], [("counter:1:SURFACE", 6.2), ("counter:1:LINEAR", 6)], "the end of an edge")

    def test_a_face_that_cant_be_looked_at(self) -> None:
        with mock.patch.object(revit_spots.Face, "Project", mock.Mock(side_effect=revit_spots.Refusal("no"))):
            found = self.script.reader.places(self.doc, self.doc.view, click(self.doc.counter, "counter:SURFACE", 5, 3))
        self.assertEqual([name for name, _ in found], ["counter:SURFACE", "counter:1:LINEAR"])
        with mock.patch.object(revit_spots.Thing, "get_Geometry", mock.Mock(side_effect=revit_spots.Refusal("no"))):
            self.assertEqual(len(self.script.reader.places(self.doc, self.doc.view, click(self.doc.counter, "counter:SURFACE", 5, 3))), 1)

    def test_revit_measures_the_thing_and_not_the_click(self) -> None:
        self.doc.heights = {"ceiling:SURFACE": 14.02}
        window = self.window(click(self.doc.ceiling, "ceiling:SURFACE", 5, 13.98))
        self.assertEqual((window.level, window.preview(self.target, self.level_1)["value"]), (self.level_2, "14'-0 1/4\""))

    def test_the_things_own_level_comes_before_the_one_below(self) -> None:
        self.doc.counter.LevelId = self.doc.levels[0].Id
        self.assertEqual(self.window().level, self.level_2)

    def test_what_something_is_called(self) -> None:
        clicked = self.script.reader.clicked
        self.assertEqual(clicked(self.doc, self.doc.ceiling), {"family": "Compound Ceiling", "type": "GWB on Metal Stud", "category": "OST_Ceilings", "words": "Ceilings: GWB on Metal Stud"})
        own = revit_spots.Thing(self.doc, "Ours", revit_spots.FamilySymbol(self.doc, "Lamp", "A"))
        self.assertEqual(clicked(self.doc, own), {"family": "Lamp", "type": "A", "category": "", "words": "Ours: Lamp"})
        own.Category = None
        self.assertFalse(self.script.reader.can_be_measured(own))

    def test_which_level_something_belongs_to(self) -> None:
        reader, ceiling = self.script.reader, self.doc.ceiling
        self.assertIsNone(reader.level_of(ceiling))
        ceiling.settings[PARAMETERS.WALL_BASE_CONSTRAINT] = Parameter("WALL_BASE_CONSTRAINT", revit_curves.NONE, "ElementId")
        self.assertIsNone(reader.level_of(ceiling))
        ceiling.settings[PARAMETERS.LEVEL_PARAM] = Parameter("LEVEL_PARAM", self.doc.levels[0].Id, "ElementId")
        self.assertEqual(reader.level_of(ceiling).Value, self.level_2)

    def test_a_project_without_levels(self) -> None:
        for level in self.doc.levels:
            del self.doc.elements[level.Id.Value]
        window = self.window(click(self.doc.ceiling, "ceiling:SURFACE", 5, 9))
        self.assertEqual((window.level, window.execute(self.target, None)["made"]), (None, "Custom Spot Elevation"))


class CommandTests(SpotCase):
    def clicks(self, *clicks) -> None:
        self.doc.uidoc.Selection.clicks = list(clicks)
        self.script.main()

    def test_two_clicks_and_the_window(self) -> None:
        self.does = lambda window: window.execute(self.target, self.level_1, "counter", "T.O.")
        self.clicks(click(self.doc.counter, "counter:SURFACE", 5, 3), HEAD)
        self.assertEqual((len(self.spots()), self.alerts), (1, ["The spot elevation is made.\n\nThe type T.O. COUNTER is new. It is used again the next time."]))
        self.assertIsNone(self.doc.view.SketchPlane, "the view had no work plane, and has none now")

    def test_a_work_plane_that_is_there_stays(self) -> None:
        self.doc.view.SketchPlane = plane = object()
        self.clicks(click(self.doc.counter, "counter:SURFACE", 5, 3), HEAD)
        self.assertIs(self.doc.view.SketchPlane, plane)
        self.assertEqual((self.alerts, len(self.doc.events)), ([], 3), "only the try before the window")

    def test_esc(self) -> None:
        for clicks in ((Canceled(),), (click(self.doc.counter, "counter:SURFACE", 5, 3), Canceled())):
            self.clicks(*clicks)
        self.assertEqual((self.script.windows, self.alerts, self.doc.view.SketchPlane), ([], [], None))

    def test_what_cant_be_clicked(self) -> None:
        linked, tag = click(self.doc.counter, "x", 5, 3), click(self.doc.ceiling, "x", 5, 3)
        linked.LinkedElementId, self.doc.ceiling.Category.CategoryType = self.doc.counter.Id, "Annotation"
        self.clicks(linked)
        self.clicks(tag)
        self.clicks(self.script.InvalidOperationException("no"))
        self.assertRegex(self.alerts[0], "^Click something that is built in this project")
        self.assertRegex(self.alerts[1], "^Click something that is built in this project")
        self.assertRegex(self.alerts[2], "^Nothing can be picked in this view")

    def test_where_it_works(self) -> None:
        self.doc.ActiveView = View(self.doc, "Level 1", "FloorPlan")
        self.script.main()
        self.doc.ActiveView = View(self.doc, "Elevations", "Elevation")
        self.doc.ActiveView.IsTemplate = True
        self.script.main()
        self.doc.ActiveView = self.doc.view
        for kind in self.doc.kinds:
            del self.doc.elements[kind.Id.Value]
        self.script.main()
        self.doc.IsReadOnly = True
        self.script.main()
        self.assertEqual([text.split(".")[0] for text in self.alerts], ["Open an elevation or a section first"] * 2 + ["This project has no types of spot elevations", "Open a project that can be changed first"])

    def test_words_of_the_firm_that_cant_be_read(self) -> None:
        broken = Path(self.script.remembered.FOLDER).parent
        (broken / "labels.json").write_text("{", encoding="utf-8")
        with mock.patch.object(self.script, "HERE", str(broken)):
            self.script.main()
        self.assertRegex(self.alerts[0], "^labels.json of Custom Spot Elevation can't be used")

    def test_the_window_that_cant_open(self) -> None:
        def fail(window):
            raise self.script.WebView2HostError("The Edge runtime is missing.")
        self.does = fail
        self.clicks(click(self.doc.counter, "counter:SURFACE", 5, 3), HEAD)
        self.assertEqual(self.alerts, ["The Edge runtime is missing."])


if __name__ == "__main__":
    unittest.main()
