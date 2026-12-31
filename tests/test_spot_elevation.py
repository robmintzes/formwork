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
        for change, why in (("{", "can't be used"), ([], "it needs"), ({**good, "prefixes": "T/"}, "it needs"), ({**good, "labels": ["x"]}, "it needs"), ({**good, "rules": 5}, "it needs"), ({**good, "labels": {"A": "false"}}, "the label \"A\" needs true or false"), ({**good, "labels": {"A": 1}}, "the label \"A\" needs true or false"), ({**good, "prefixes": ["T:"]}, "the prefix \"T:\" needs letters"), ({**good, "labels": {" ": True}}, "the label \" \" needs"), ({**good, "labels": {"A: B": True}}, "letters that Revit takes"),
                            ({**good, "rules": [{"words": ["counter"]}]}, "each rule needs"), ({**good, "rules": [{"suggest": ["COUNTER"]}]}, "each rule needs"),
                            ({**good, "rules": [{"words": ["a"], "suggest": ["TABLE"]}]}, "a rule suggests TABLE, which isn't in")):
            with self.assertRaisesRegex(ValueError, "^labels.json of Custom Spot Elevation can't be used: .*" + why if why != "can't be used" else why):
                self.words.vocabulary_in(change if isinstance(change, str) else json.dumps(change))

    def test_what_is_written_on_the_drawing(self) -> None:
        for text, prefix, label in (("t.o. finish ceiling", "", "T.O. FINISH CEILING"), ("counter", "T.O.", "T.O. COUNTER"), ("COUNTER", "", "COUNTER"), (" b.o.  soffit ", "T.O.", "B.O. SOFFIT"), ("FINISH CEILING", "T.O.", "FINISH CEILING"), ("t.o. fin floor", "", "T.O. FIN FLOOR"),
                                    ("ledge", "B.O.", "B.O. LEDGE"), ("ledge", "X", "LEDGE"), ("", "T.O.", "")):
            self.assertEqual(self.words.label_in(text, prefix, self.vocabulary), label)
        for text, why in (("X" * 61, "up to 60 letters"), ("[]", "Revit takes none of these"), ("A: B", "Revit takes none of these"), ("- .", "needs a letter"), ("a\x07b", "needs a letter"), ("T.O. BAR (2)", "^$")):
            self.assertRegex(self.words.why_no_name(text), why)

    def test_which_text_is_the_label(self) -> None:
        for shown, name, answer in ((["SOFFIT"], "x", 0), (["TYP.", "Soffit "], "SOFFIT", 1), (["TYP.", "N.I.C."], "SOFFIT", None), (["SOFFIT", "soffit"], "SOFFIT", None), ([], "SOFFIT", None)):
            self.assertEqual(self.words.label_among(shown, name), answer)

    def test_labels_of_the_firm_and_of_the_symbol(self) -> None:
        found = self.words.all_labels(self.vocabulary, ["T.O. Counter", "B.O. LEDGE", "T.O. LEDGE", "Ledge", "T.O. FIN FLOOR"])
        there = {each["label"]: (each["takes"], each["there"]) for each in found if each["there"]}
        self.assertEqual((there, len(found), found[0]["label"]), ({"COUNTER": (True, ["T.O."]), "LEDGE": (True, ["", "T.O.", "B.O."]), "T.O. FIN FLOOR": (False, [""])}, 20, "ARM"))
        found = self.words.all_labels(self.vocabulary, ["T.O. Finish Ceiling"])
        self.assertEqual([each for each in found if "CEILING" in each["label"]], [{"label": "FINISH CEILING", "takes": False, "there": []}, {"label": "T.O. FINISH CEILING", "takes": True, "there": [""]}], "it is there, whatever the firm says")

    def test_which_type_shows_a_label(self) -> None:
        for types, answer in (([("x", True, 2), ("COUNTER", True, 1)], (1, "")), ([("COUNTER", False, 1), ("x", True, 2)], (2, "")), ([("Target", False, 1)], (None, "COUNTER")),
                              ([("counter", False, 1)], (None, "COUNTER - Target")), ([("counter", False, 1), ("COUNTER - Target", False, 2)], (None, "COUNTER - Target (2)"))):
            self.assertEqual(self.words.type_for("COUNTER", "Target", types), answer)
        self.assertEqual([self.words.name_without("A", taken, " - No Label") for taken in ([], ["a - no label"])], ["A - No Label", "A - No Label (2)"])
        self.assertEqual(self.words.name_without("A - No Label", ["A - No Label"], " - No Label"), "A - No Label (2)")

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
        self.assertEqual({each["label"] for each in window.labels(self.target)["labels"] if each["there"]}, {"BAR", "COUNTER", "SOFFIT"})
        self.assertEqual(window.labels(self.bare)["labels"], [])

    def test_what_would_be_made(self) -> None:
        window = self.window()
        empty = {"label": "", "value": "3'-0\"", "symbol": True, "new": "", "note": "", "problem": ""}
        for given, found in (((self.target, self.level_1), {"symbol": False}), ((self.target, self.basement, "soffit", "B.O."), {"label": "B.O. SOFFIT", "value": "13'-0\"", "new": "Level Target"}), ((self.target, self.level_1, "counter", "T.O."), {"label": "T.O. COUNTER"}),
                             ((self.bare, self.level_1, "x"), {"label": "X", "symbol": False, "problem": "This type has no symbol, so it can't have a label. Choose another type under More, or no label."}),
                             ((self.project_based, self.level_1, "bar"), {"label": "BAR", "note": "This type measures from the project's base point or the survey point, and not from a level."}),
                             ((self.target, self.level_1, "?" * 5), {"label": "?" * 5, "problem": "Revit takes none of these in the name of a label: \\ : { } [ ] | ; < > ? ` ~"})):
            self.assertEqual(window.preview(*given), {**empty, **found}, given)
        tried = len(self.doc.tried)
        window.preview(self.target, self.level_1, "a")
        self.assertEqual(len(self.doc.tried), tried, "each type and level is only tried once")

    def test_what_is_wrong_makes_nothing(self) -> None:
        window = self.window()
        self.assertEqual(window.execute(self.target, self.level_1, "- "), {"made": "", "why": "A label needs a letter or a number."})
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
        self.assertEqual(({each.closed == [True] for each in self.doc.opened}, len(self.doc.opened)), ({True}, 1), "the symbol was only looked at")
        self.assertEqual((window.notes, self.kinds()), (["The type T.O. COUNTER is new. It is used again the next time."], ["No Symbol", "Project", "T.O. COUNTER", "Target", "Target Plain"]))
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
        for x, wanted in ((5.2, 6.5), (4.9, 3.5), (5.0, 6.5)):
            self.window(head=XYZ(x, 0, 8)).execute(self.plain, self.level_1, "bar")
            self.assertAlmostEqual(self.spots()[-1].LeaderEndPosition.X, wanted, msg="right above the point there is no room for a leader")
        self.doc.moves_text = False
        self.assertEqual(self.window().execute(self.plain, self.level_1)["made"], "3'-0\"", "some types say where the number is")

    def test_a_label_that_is_new_to_the_symbol(self) -> None:
        old = self.doc.symbol
        window = self.window()
        self.assertEqual(window.execute(self.target, self.level_1, "ledge", "B.O.")["made"], "B.O. LEDGE")
        self.assertIsNot(self.doc.symbol, old)
        self.assertEqual(self.doc.symbol.texts, {"T.O. Counter": "T.O. COUNTER", "SOFFIT": "SOFFIT", "Bar": "BAR", "B.O. LEDGE": "B.O. LEDGE"})
        self.assertEqual(([each.closed for each in self.doc.opened], self.spots()[0].kind._name), ([[True]] * 2, "B.O. LEDGE"))
        manager = self.doc.opened[1].FamilyManager
        self.assertEqual({parameter.Definition.Name for parameter in manager.Parameters}, {"T.O. Counter", "SOFFIT", "Bar", "Offset", "B.O. LEDGE"})
        made = {parameter.Definition.Name: value for parameter, value in manager.Types[-1].values.items()}
        self.assertEqual(made, {"T.O. Counter": 0, "SOFFIT": 0, "Bar": 0, "B.O. LEDGE": 1, "Offset": 1}, "the rest is as in SOFFIT, which this type of spot elevations shows")
        self.window().execute(self.plain, self.level_1, "B.O. ledge")
        self.assertEqual((len(self.doc.opened), len(self.doc.symbol.texts)), (3, 4))

    def test_a_new_label_is_a_copy_of_the_one_that_is_shown(self) -> None:
        copied = []
        real = self.script.symbols.DB.ElementTransformUtils.CopyElement
        with mock.patch.object(self.script.symbols.DB.ElementTransformUtils, "CopyElement", staticmethod(lambda source, key, vector: copied.append(source.GetElement(key).Text) or real(source, key, vector))):
            self.window().execute(self.target, self.level_1, "ledge")
            self.window().execute(self.plain, self.level_1, "shelf")
        self.assertEqual(copied, ["SOFFIT", "BAR"])

    def test_other_texts_in_the_symbol_are_no_labels(self) -> None:
        self.doc.symbol.has_switches, self.doc.symbol.has_extras = False, True
        for word in ("ledge", "shelf"):
            found = self.window().preview(self.target, self.level_1, word)
            self.assertEqual(found["problem"], word.upper() + " isn't in the symbol Level Target, which takes no new labels. Choose another label, or another type under More.")

    def test_only_what_can_be_had_is_offered(self) -> None:
        self.assertEqual((self.window().labels(self.target)["closed"], self.window().labels(self.bare)), ("", {"labels": [], "closed": ""}))
        self.doc.symbol.has_switches = False
        found = self.window().labels(self.target)
        self.assertEqual((found["closed"], [each["label"] for each in found["labels"]]), ("The symbol Level Target takes no new labels.", ["BAR", "COUNTER", "SOFFIT"]))
        self.doc.symbol.IsEditable = False
        self.assertEqual(self.window().labels(self.target), {"labels": [], "closed": "Revit doesn't open the symbol Level Target: The family is not editable. So its labels can't be read."})

    def switched(self, *texts):
        """More texts in the symbol that a Yes/No parameter of the type shows, in all types."""
        def change(source):
            for text in texts:
                element, parameter = revit_spots.TextElement(source, text), revit_spots.FamilyParameter("Show " + text)
                source.FamilyManager.links.append((element.visible, parameter))
                source.FamilyManager.Parameters.append(parameter)
                for kind in source.FamilyManager.Types:
                    kind.values[parameter] = 1
        self.doc.symbol.changes = (change,)

    def test_another_text_beside_the_label_stays(self) -> None:
        self.switched("TYP.")
        window = self.window()
        self.assertEqual({each["label"] for each in window.labels(self.target)["labels"] if each["there"]}, {"BAR", "COUNTER", "SOFFIT"})
        self.assertEqual(window.execute(self.target, self.level_1, "ledge")["made"], "LEDGE")
        manager = self.doc.opened[-1].FamilyManager
        self.assertEqual({parameter.Definition.Name for parameter, value in manager.Types[-1].values.items() if value and parameter.Definition.GetDataType() == "yesno"}, {"LEDGE", "Show TYP."})

    def test_a_text_that_is_always_there(self) -> None:
        self.doc.symbol.changes = (lambda source: revit_spots.TextElement(source, "TYP."),)
        self.assertEqual(self.window().execute(self.target, self.level_1, "ledge")["made"], "LEDGE")

    def test_symbols_that_take_no_labels(self) -> None:
        def formula(source):
            for parameter in source.FamilyManager.Parameters:
                parameter.IsDeterminedByFormula = True

        def rename(source):
            for element in [each for each in source.all() if isinstance(each, revit_spots.TextElement) and each.Text != "TYP."]:
                element.Text = "THE " + element.Text

        def beside(parameter):
            def change(source):
                element = revit_spots.TextElement(source, "TYP.")
                source.FamilyManager.links.append((element.visible, parameter))
                for kind in source.FamilyManager.Types:
                    kind.values[parameter] = 0
            return change
        for changes in ((formula,), (self.switched("TYP.") or self.doc.symbol.changes[0], rename), (beside(revit_spots.FamilyParameter("Each", is_instance=True)), rename), (beside(revit_spots.FamilyParameter("Long", "length")), rename)):
            self.doc.symbol.changes = changes
            self.assertRegex(self.window().preview(self.target, self.level_1, "ledge")["problem"], "takes no new labels")
        self.doc.symbol.changes = (rename,)
        self.assertEqual(self.window().preview(self.target, self.level_1, "ledge")["problem"], "", "the only text is the label, whatever its type is called")
        self.doc.symbol.changes, self.doc.symbol.IsEditable = (), False
        window = self.window()
        self.assertEqual({each["label"] for each in window.labels(self.target)["labels"] if each["there"]}, set(), "a type can be called something else than what it shows")
        for label in ("bar", "ledge"):
            self.assertEqual(window.preview(self.target, self.level_1, label)["problem"], "Revit doesn't open the symbol Level Target: The family is not editable. So its labels can't be read. Choose another type under More, or no label.")
        self.assertEqual((window.execute(self.target, self.level_1)["made"], self.spots()[0].kind.get_Parameter(PARAMETERS.SPOT_ELEV_SYMBOL).value), ("3'-0\"", revit_curves.NONE))

    def test_texts_that_go_by_each_other(self) -> None:
        """The first says so before, as its formula names the label. The other one goes by it in a roundabout way, which only shows once the label is there."""
        def goes_by(formula):
            def change(source):
                soffit = next(each for each in source.FamilyManager.Parameters if each.Definition.Name == "SOFFIT")
                element, parameter = revit_spots.TextElement(source, "VERIFY"), revit_spots.FamilyParameter("Verify")
                parameter.IsDeterminedByFormula, parameter.Formula, parameter.result = True, formula, lambda kind: not kind.values[soffit]
                source.FamilyManager.links.append((element.visible, parameter))
            return change
        window = self.window()
        for formula, before, why in (("not(SOFFIT)", "takes no new labels", "takes no new labels"), ("not(Any)", "^$", "^Other texts in the symbol Level Target would come or go with a new label")):
            self.doc.symbol.changes, window.symbols = (goes_by(formula),), {}
            self.assertRegex(window.preview(self.target, self.level_1, "ledge")["problem"], before)
            self.assertRegex(window.execute(self.target, self.level_1, "ledge")["why"], why)
        self.assertEqual((window.added, self.spots(), sorted(self.doc.symbol.texts)), ([], [], ["Bar", "SOFFIT", "T.O. Counter"]))

    def test_symbols_with_the_same_text_and_another_shape(self) -> None:
        def same(source):
            for element in [each for each in source.all() if isinstance(each, revit_spots.TextElement)]:
                element.Text = "COUNTER"
        self.doc.symbol.changes, window = (same,), self.window()
        now = self.doc.kinds[0].get_Parameter(PARAMETERS.SPOT_ELEV_SYMBOL).value
        self.assertGreater(self.doc.GetElement(now)._name, "Bar", "another one comes first by name")
        window.execute(self.target, self.level_1, "counter")
        self.assertEqual(self.spots()[0].kind.get_Parameter(PARAMETERS.SPOT_ELEV_SYMBOL).value, now)

    def test_a_type_that_isnt_called_what_it_shows(self) -> None:
        self.doc.symbol.texts["Bar"] = "B.O. SHELF"
        window = self.window()
        self.assertEqual([(each["label"], each["there"]) for each in window.labels(self.target)["labels"] if each["there"]], [("COUNTER", ["T.O."]), ("SHELF", ["B.O."]), ("SOFFIT", [""])])
        self.assertEqual(window.preview(self.target, self.level_1, "shelf", "B.O.")["new"], "")
        window.execute(self.target, self.level_1, "shelf", "B.O.")
        self.assertEqual(self.doc.GetElement(self.spots()[0].kind.get_Parameter(PARAMETERS.SPOT_ELEV_SYMBOL).value)._name, "Bar")
        self.assertRegex(self.window().execute(self.target, self.level_1, "bar")["why"], "has something else with the name Bar already")
        self.doc.symbol.changes = (lambda source: setattr(source.FamilyManager.Types[-1], "Name", "Shelf"),)
        self.assertRegex(self.window().execute(self.target, self.level_1, "shelf")["why"], "has something else with the name Shelf already")

    def test_a_label_that_cant_be_added(self) -> None:
        window = self.window()

        def refused(label, why) -> None:
            answer = window.execute(self.target, self.level_1, label)
            self.assertEqual(answer["made"], "")
            self.assertRegex(answer["why"], why)
        refused("Offset", "has something else with the name Offset already")
        self.doc.IsWorkshared, self.doc.borrowed = True, [self.doc.symbol.symbols[1]]
        refused("Ledge", "^Somebody else is editing the symbol Level Target")
        self.doc.borrowed, self.doc.outdated = [], [self.doc.symbol.Id]
        refused("Ledge", "^Somebody else has changed the symbol Level Target. Reload the latest")
        self.doc.outdated = []
        self.doc.IsWorkshared, self.doc.symbol.IsEditable = False, False
        refused("Ledge", "^Revit doesn't open the symbol Level Target: The family is not editable")
        self.doc.symbol.IsEditable, self.doc.symbol.has_switches = True, False
        refused("Ledge", "^No label can be added to the symbol Level Target.$")
        self.doc.symbol.has_switches, self.doc.refuses_family = True, "The family is in use."
        refused("Ledge", "^Revit didn't add the label to the symbol Level Target: The family is in use.")
        self.doc.refuses_family, self.doc.loads_nothing = "", True
        refused("Ledge", "the new label isn't in it")
        self.assertEqual((all(each.closed for each in self.doc.opened), self.spots(), len(self.kinds()), window.added), (True, [], 4, []))
        self.doc.loads_nothing = False
        self.assertEqual(window.execute(self.target, self.level_1, "Ledge")["made"], "LEDGE", "and it can be tried again")

    def test_a_label_that_stays_though_the_spot_failed(self) -> None:
        window = self.window()
        self.doc.failures = [("Custom Spot Elevation", ("Error", "Placement failed."))]
        self.assertRegex(window.execute(self.target, self.level_1, "ledge")["why"], "Placement failed. The label LEDGE is in the symbol Level Target now, and stays there. Undo takes it out again.$")
        self.doc.failures = []
        opened = len(self.doc.opened)
        self.assertEqual((window.preview(self.target, self.level_1, "ledge")["new"], window.execute(self.target, self.level_1, "ledge")["made"]), ("", "LEDGE"))
        self.assertEqual(len(self.doc.opened), opened + 1, "it is only read again")

    def test_revit_says_no_without_a_word(self) -> None:
        for name in ("SPOT_ELEV_SYMBOL", "SPOT_ELEV_LEADER_ARROWHEAD"):
            self.doc.stubborn = (name,)
            self.assertEqual(self.window().execute(self.target, self.level_1, "counter", "T.O.")["why"], "Revit doesn't give a copy of the type Target this symbol without an arrowhead. Choose another type.")
            self.assertEqual((self.spots(), len(self.kinds())), ([], 4))

    def test_an_arrowhead_that_nobody_can_take_off(self) -> None:
        for kind in self.doc.kinds:
            kind.get_Parameter(PARAMETERS.SPOT_ELEV_LEADER_ARROWHEAD).IsReadOnly = True
        for _ in range(2):
            self.assertEqual(self.window().execute(self.target, self.level_1, "counter", "T.O.")["made"], "T.O. COUNTER")
        self.assertEqual(len(self.kinds()), 5, "it is used again")

    def test_a_spot_without_a_label(self) -> None:
        window = self.window()
        self.doc.kinds[3].accuracy = 0.5
        self.assertEqual(window.execute(self.target, self.level_1), {"made": "3'-0\""})
        self.assertEqual((self.spots()[0].kind._name, window.notes), ("Target - No Label", ["The type Target - No Label is new. It is used again the next time."]))
        self.assertEqual(self.spots()[0].kind.get_Parameter(PARAMETERS.SPOT_ELEV_SYMBOL).value, revit_curves.NONE, "the symbol of the type would show SOFFIT")
        self.window().execute(self.target, self.level_1)
        self.assertEqual((self.spots()[1].kind._name, len(self.kinds())), ("Target - No Label", 5))
        self.window().execute(self.plain, self.level_1)
        self.assertEqual(self.spots()[2].kind.get_Parameter(PARAMETERS.SPOT_ELEV_SYMBOL).value, revit_curves.NONE, "also when the type has no arrowhead")

    def test_a_symbol_that_has_no_label_stays(self) -> None:
        def nothing(source):
            for element in [each for each in source.all() if isinstance(each, revit_spots.TextElement)]:
                element.visible.value = 0
        target = Family(self.doc, "Plain Target", ["Target"])
        target.has_switches, target.changes = False, (nothing,)
        symbol = self.doc.GetElement(target.symbols[0])
        for arrow, name in ((True, "Round"), (False, "Round Plain")):
            kind = SpotDimensionType(self.doc, name, symbol, arrow=arrow, color=9)
            window = self.window()
            self.assertEqual((window.preview(kind.Id.Value, self.level_1)["symbol"], [each for each in window.labels(kind.Id.Value)["labels"] if each["there"]]), (True, []))
            window.execute(kind.Id.Value, self.level_1)
            self.assertEqual(self.spots()[-1].kind.get_Parameter(PARAMETERS.SPOT_ELEV_SYMBOL).value, symbol.Id)
            self.assertEqual(self.spots()[-1].kind._name, name + (" - No Arrowhead" if arrow else ""))

    def test_a_type_that_writes_numbers_in_its_own_way(self) -> None:
        self.doc.kinds[1].accuracy = 0.01
        window = self.window()
        self.assertEqual([window.preview(kind, self.level_1, "bar")["value"] for kind in (self.target, self.plain)], ["3'-0\"", "0.91 m"])

    def test_types_that_look_different_arent_used(self) -> None:
        symbol = next(self.doc.GetElement(key) for key in self.doc.symbol.symbols if self.doc.GetElement(key)._name == "SOFFIT")
        for name, color, arrow in (("SOFFIT", 7, False), ("Soffit 2", 0, True)):
            SpotDimensionType(self.doc, name, symbol, arrow=arrow, color=color)
        SpotDimensionType(self.doc, "Soffit 3", symbol).accuracy = 0.5
        for name, parameter in (("Soffit 4", Parameter("LEADER_LINE", self.doc.view.Id, "ElementId")), ("Soffit 5", Parameter("TEXT_SIZE_2", 0.5, "Double"))):
            SpotDimensionType(self.doc, name, symbol).Parameters.append(parameter)
        self.window().execute(self.target, self.level_1, "SOFFIT")
        self.assertEqual(self.spots()[0].kind._name, "SOFFIT - Target")
        like = SpotDimensionType(self.doc, "Like it", symbol)
        like.Parameters.append(Parameter("HOW_MANY", 5, "Integer", True))          # nobody chose that
        like.Parameters.append(Parameter("COMMENTS", "", "String"))
        self.doc.kinds[0].Parameters.append(Parameter("COMMENTS", None, "String"))
        like.get_Parameter(PARAMETERS.TEXT_SIZE).value += 1e-12
        del self.doc.elements[self.spots()[0].kind.Id.Value]
        self.window().execute(self.target, self.level_1, "SOFFIT")
        self.assertEqual(self.spots()[-1].kind._name, "Like it")

    def test_a_type_that_measures_from_somewhere_else(self) -> None:
        window = self.window()
        window.execute(self.project_based, self.level_2, "bar")
        self.assertEqual((self.spots()[0].level, window.notes), (None, []))

    def test_a_level_that_revit_doesnt_measure_from(self) -> None:
        self.doc.no_levels = [self.doc.GetElement(revit_curves.ElementId(self.level_1)).Id]
        window = self.window()
        self.assertEqual(window.preview(self.target, self.level_1, "bar")["problem"], "Revit doesn't measure from Level 1 there. Choose another level.")
        self.assertEqual(len(self.doc.tried), 1, "and it isn't looked for elsewhere")
        self.assertEqual(window.execute(self.target, self.level_1, "bar")["made"], "")
        self.assertEqual(window.execute(self.target, self.level_2, "bar")["made"], "BAR")

    def test_a_type_that_turns_out_to_measure_from_somewhere_else(self) -> None:
        window = self.window()
        tried = window._try(self.target, self.level_1)
        tried["relative"] = False
        self.assertRegex(window.execute(self.target, self.level_1, "bar")["why"], "^The type BAR doesn't measure from where Target does|^The type Target Plain doesn't measure from where Target does")
        self.assertEqual(self.spots(), [])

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

    def test_what_only_a_fine_view_shows(self) -> None:
        self.doc.stool.fine = [revit_spots.Solid([revit_spots.Face("fine:SURFACE", XYZ(8.5, 0, 2.01), 1)])]
        clicked = click(self.doc.stool, "stool:-9999:LINEAR", 8.5, 2)
        self.assertRegex(self.refused(clicked), "^Revit can't measure there")
        self.doc.view.DetailLevel = "Fine"
        self.assertEqual([name for name, _ in self.script.reader.places(self.doc, self.doc.view, clicked)], ["fine:SURFACE"])

    def test_a_place_that_revit_cant_even_name(self) -> None:
        real = revit_spots.Reference.ParseFromStableRepresentation

        def parse(doc, stable):
            if stable == "counter:SURFACE":
                raise revit_spots.BadArgument("The string is not a reference.")
            return real(doc, stable)
        with mock.patch.object(revit_spots.Reference, "ParseFromStableRepresentation", staticmethod(parse)):
            self.window().execute(self.plain, self.level_1, "bar")
        self.assertEqual(self.spots()[0].stable, "counter:1:LINEAR")

    def test_revit_refuses_more_than_the_place(self) -> None:
        window = self.window()
        with mock.patch.object(revit_spots.Spot, "ChangeTypeId", mock.Mock(side_effect=revit_spots.BadArgument("This type is not valid."))):
            self.assertRegex(window.preview(self.plain, self.level_1, "bar")["problem"], "^Revit can't measure there")
        with mock.patch.object(self.script.writer, "_lay_out", mock.Mock(side_effect=revit_spots.Refusal("There is no leader."))):
            self.assertEqual(window.execute(self.target, self.level_1, "bar"), {"made": "", "why": "Revit didn't make the spot elevation: There is no leader."})

    def test_a_try_that_isnt_taken_back_ends_it(self) -> None:
        self.doc.unmeasurable = {"counter:SURFACE"}
        with mock.patch.object(revit_curves.revit_families.TransactionGroup, "RollBack", lambda group: "Error"):
            with self.assertRaisesRegex(self.script.Unsure, "did not confirm"):
                self.window()
        self.assertEqual(self.doc.tried, ["counter:SURFACE"])

    def test_a_window_that_doesnt_know_what_is_left_does_nothing_more(self) -> None:
        window = self.window()
        tried = len(self.doc.tried)
        with mock.patch.object(revit_curves.revit_families.TransactionGroup, "RollBack", lambda group: "Error"):
            with self.assertRaisesRegex(self.script.Unsure, "did not confirm"):
                window.preview(self.target, self.level_2)
        for ask in (lambda: window.preview(self.target, self.level_1), lambda: window.execute(self.target, self.level_1), window.init_data):
            with self.assertRaisesRegex(ValueError, "did not confirm that it took everything back"):
                ask()
        self.assertEqual(len(self.doc.tried), tried + 1)

    def test_a_spot_that_revit_doesnt_take_back_ends_it_too(self) -> None:
        window = self.window()
        with mock.patch.object(self.script.writer, "_lay_out", mock.Mock(side_effect=self.script.Unsure("Look at the project."))):
            self.assertEqual(window.execute(self.target, self.level_1, "bar"), {"made": "", "why": "Look at the project."})
        with self.assertRaisesRegex(ValueError, "^Look at the project.$"):
            window.execute(self.target, self.level_1, "bar")

    def test_a_place_that_revit_measures_somewhere_else(self) -> None:
        self.doc.heights = {"counter:SURFACE": 3.1}
        self.window().execute(self.plain, self.level_1)
        self.assertEqual((self.spots()[0].stable, self.doc.tried[:2]), ("counter:1:LINEAR", ["counter:SURFACE", "counter:1:LINEAR"]))

    def test_the_other_sides_of_what_was_clicked_come_first(self) -> None:
        self.doc.ceiling.geometry = [revit_spots.Solid([revit_spots.Face("x:1:SURFACE", XYZ(0, 0, 9.015)), revit_spots.Face("x:2:SURFACE", XYZ(0, 0, 9.018)), revit_spots.Face("x:6:SURFACE", XYZ(0, 0, 9.05)), revit_spots.Face("x:-9999:SURFACE", XYZ(0, 0, 9)), revit_spots.Face(None, XYZ(0, 0, 9)),
                                                        revit_spots.Face("x:5:SURFACE", XYZ(3, 0, 9))],
                                                       [revit_spots.Edge("x:3:LINEAR", XYZ(0.05, 0, 9), XYZ(5, 0, 9)), revit_spots.Edge("x:7:LINEAR", XYZ(0.09, 0, 9), XYZ(5, 0, 9)), revit_spots.Edge("x:2:LINEAR", XYZ(0.045, 0, 9), XYZ(5, 0, 9))])]
        self.doc.ceiling.drawn = [revit_spots.Solid([revit_spots.Face("x:4:SURFACE", XYZ(0, 0, 9.04))])]
        self.doc.view.Scale = 1
        found = self.script.reader.places(self.doc, self.doc.view, click(self.doc.ceiling, "x:2:LINEAR/1", 0, 9))
        self.assertEqual([name for name, _ in found], ["x:2:LINEAR/1", "x:2:SURFACE", "x:1:SURFACE", "x:4:SURFACE", "x:2:LINEAR", "x:3:LINEAR"])
        self.assertEqual((found[5][1].X, found[3][1].Z), (0.05, 9.04), "the end of the edge, and what only this view cuts, up to an inch away, but half an inch higher")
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
        window.execute(self.target, self.level_2, "soffit")
        self.assertAlmostEqual(self.spots()[0].LeaderEndPosition.Z, 14.021, msg="a hair above what was measured, or Revit turns the symbol over")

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
        self.assertEqual((window.level, window.execute(self.target, None)["made"]), (None, "9'-0\""))


class CommandTests(SpotCase):
    def clicks(self, *clicks) -> None:
        self.doc.uidoc.Selection.clicks = list(clicks)
        self.script.main()

    def test_two_clicks_and_the_window(self) -> None:
        self.does = lambda window: window.execute(self.target, self.level_1, "counter", "T.O.")
        self.clicks(click(self.doc.counter, "counter:SURFACE", 5, 3), HEAD)
        self.assertEqual((len(self.spots()), self.alerts), (1, ["The spot elevation is made.\n\nThe type T.O. COUNTER is new. It is used again the next time."]))
        self.assertIsNone(self.doc.view.SketchPlane, "the view had no work plane, and has none now")

    def test_a_label_that_stays_when_the_window_is_closed(self) -> None:
        def fail(window):
            self.doc.failures = [("Custom Spot Elevation", ("Error", "Placement failed."))]
            window.execute(self.target, self.level_1, "ledge")
        self.does = fail
        self.clicks(click(self.doc.counter, "counter:SURFACE", 5, 3), HEAD)
        said = "The label LEDGE is in the symbol Level Target now, and stays there. Undo takes it out again."
        self.assertEqual(self.alerts.pop(), "No spot elevation was made.\n\n" + said)

        def crash(window):
            fail(window)
            raise self.script.WebView2HostError("The window is gone.")
        self.doc.failures, self.does = [], crash
        self.clicks(click(self.doc.counter, "counter:SURFACE", 5, 3), HEAD)
        self.assertRegex(self.alerts.pop(), "^The window is gone.$", "it was there from before")

    def test_labels_that_stay_when_another_one_is_used(self) -> None:
        def change_ones_mind(window):
            for label in ("ledge", "shelf"):
                self.doc.failures = [("Custom Spot Elevation", ("Error", "Placement failed."))]
                self.why = window.execute(self.target, self.level_1, label)["why"]
            self.doc.failures = []
            window.execute(self.target, self.level_1, self.label)
        both = "The label LEDGE is in the symbol Level Target now, and stays there. The label SHELF is in the symbol Level Target now, and stays there. Undo takes them out again, one at a time."
        self.does, self.label = change_ones_mind, "counter"
        self.clicks(click(self.doc.counter, "counter:SURFACE", 5, 3), HEAD)
        self.assertEqual((self.why, self.alerts.pop().split("\n\n")[2]), ("Revit took the change back: Placement failed. " + both, both))

    def test_what_revit_doesnt_tell(self) -> None:
        clicked = click(self.doc.counter, "counter:SURFACE", 5, 3)
        clicked.ConvertToStableRepresentation = mock.Mock(side_effect=revit_spots.Refusal("The reference is not valid."))
        self.clicks(clicked, HEAD)
        self.assertEqual(self.alerts, ["Revit doesn't tell enough about what you clicked: The reference is not valid."])

    def test_a_work_plane_that_is_there_stays(self) -> None:
        self.doc.view.SketchPlane = plane = revit_spots.work_plane(XYZ(0, 1, 0))
        self.clicks(click(self.doc.counter, "counter:SURFACE", 5, 3), HEAD)
        self.assertIs(self.doc.view.SketchPlane, plane)
        self.assertEqual((self.alerts, len(self.doc.events)), ([], 3), "only the try before the window")

    def test_a_work_plane_that_is_seen_from_its_edge(self) -> None:
        self.doc.view.SketchPlane = level = revit_spots.work_plane(XYZ(0, 0, 1))
        self.clicks(click(self.doc.counter, "counter:SURFACE", 5, 3), HEAD)
        self.assertEqual((len(self.script.windows), self.alerts), (1, []))
        self.assertIs(self.doc.view.SketchPlane, level, "it is as it was")

    def test_a_view_that_somebody_else_is_editing(self) -> None:
        self.doc.IsWorkshared, self.doc.borrowed = True, [self.doc.view.Id]
        self.clicks(click(self.doc.counter, "counter:SURFACE", 5, 3), HEAD)
        self.assertRegex(self.alerts[0], "^Somebody else is editing this view")
        self.doc.view.SketchPlane = revit_spots.work_plane(XYZ(0, 1, 0))
        self.clicks(click(self.doc.counter, "counter:SURFACE", 5, 3), HEAD)
        self.assertEqual(len(self.script.windows), 1)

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
        self.doc.ActiveView = View(self.doc, "Callout of a plan", "Detail")
        self.doc.ActiveView.ViewDirection = XYZ(0, 0, 1)
        self.script.main()
        self.doc.ActiveView = View(self.doc, "Callout of an elevation", "Detail")
        self.assertEqual(self.script.why_not_here(self.doc), "")
        self.doc.ActiveView = self.doc.view
        for kind in self.doc.kinds:
            del self.doc.elements[kind.Id.Value]
        self.script.main()
        self.doc.IsReadOnly = True
        self.script.main()
        self.assertEqual([text.split(".")[0] for text in self.alerts], ["Open an elevation, a section or a callout of one first"] * 3 + ["This project has no types of spot elevations", "Open a project that can be changed first"])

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
