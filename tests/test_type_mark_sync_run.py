"""Type Mark Sync, end to end on the stand-in Revit: reading the types, the window's calls and the run. What only Revit can answer is
in the live list at the end of the tool's guide."""

from __future__ import annotations

from pathlib import Path
import tempfile
import types
import unittest
from unittest import mock

from tests.support import revit_marks as revit
from tests.support.revit_marks import Parameter, Placed, named
from tests.support.type_mark_sync import loaded, tower, ui
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")
OAK, CARPET, WALNUT, STONE, POLISHED, RAISED, SLAB, TILE = (
    "WD-01 Oak on sleepers", "CPT-03 Carpet tile", "WD-05 Walnut", "Limestone 3/4\"", "Polished concrete", "Raised floor", "Concrete slab 6\"", "TL-01 Porcelain")
GYPSUM, ROOF, SKYLIGHT, COUNTER, TWO, BENCH, PLANTER = "Painted gypsum", "Zinc over oak soffit", "Skylight", "ST-01 Stone top", "Two materials", "72\"", "Planter"


class ToolCase(unittest.TestCase):
    workshared = False

    def setUp(self):
        self.doc, self.alerts = revit.project(self.workshared), []
        self.open()

    def open(self, selected=(), **more):
        if hasattr(self, "script"):
            self.doCleanups()
        context = loaded(PROFILE, self.doc, self.alerts, **more)
        self.script = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.ui = ui(self.doc, selected)
        self.window = self.script.TypeMarkSyncWindow(self.doc, self.ui)
        self.init = self.window.init_data()
        self.state = {}
        return self.init

    def kind(self, name):
        """The type with this name."""
        [found] = [each for each in self.doc.all() if isinstance(each, revit.Kind) and each._name == name]
        return found

    def key(self, name):
        return self.kind(name).UniqueId

    def type(self, name, init=None):
        return {each["key"]: each for each in (init or self.init)["types"]}[self.key(name)]

    def preview(self, *checked, **state):
        """The model for these types checked. ``picks``, ``marks`` and ``names`` go by the types' names."""
        self.state = {name: {self.key(kind): value for kind, value in given.items()} if isinstance(given, dict) else given for name, given in state.items()}
        self.state["checked"] = [self.key(name) for name in checked]
        return self.window.preview(self.state)

    def row(self, name, model):
        return model["rows"][self.key(name)]

    def apply(self, *checked, **state):
        return self.window.apply(self.preview(*checked, **state)["revision"])

    def done(self, *checked, **state):
        return self.apply(*checked, **state)["done"]

    def changed(self):
        """Revit says that the project has changed."""
        self.window.project_changed(None, types.SimpleNamespace(GetDocument=lambda: self.doc))

    def mark(self, kind):
        """What a type has in the project now, whatever it is called."""
        return kind.values["ALL_MODEL_TYPE_MARK"]


class ReadingTests(ToolCase):
    def test_what_becomes_of_every_type(self):
        model = self.window.preview({"generic": True})
        self.assertEqual({named_["name"]: (model["rows"][named_["key"]]["status"], model["rows"][named_["key"]]["mark"]) for named_ in model["types"]}, {
            OAK: ("missing", "WD-01"), CARPET: ("mismatch", "CPT-01"), WALNUT: ("mismatch", "WD-02"), STONE: ("insync", "ST-01"), POLISHED: ("decision", ""),
            RAISED: ("missing", "MT-02"), SLAB: ("nomark", ""), TILE: ("missing", "TL-01"), "ACT-01 2x4 grid": ("insync", "ACT-01"),
            GYPSUM: ("mismatch", "PT-01"), "Plain": ("nomark", ""), ROOF: ("decision", ""), SKYLIGHT: ("missing", "GL-01"),
            "Reception counter : " + COUNTER: ("missing", "ST-01"), "Reception counter : " + TWO: ("decision", ""),
            "Bench : " + BENCH: ("nomark", ""), "Planter : " + PLANTER: ("missing", "MT-02")})
        self.assertEqual([each["category"] for each in model["types"]], ["floors"] * 8 + ["ceilings"] * 3 + ["roofs"] * 2 + ["generic"] * 4)

    def test_the_layers_from_the_top_down(self):
        oak = self.type(OAK)
        self.assertEqual([(part["label"], part["material"], part["mark"], part["thick"], part["core"], part["can_govern"]) for part in oak["parts"]], [
            ("Finish 1", "Oak, white", "WD-01", "0.75\"", False, True), ("Substrate", "Plywood", "", "0.5\"", False, False),
            ("Structure", "Concrete, cast in place", "", "6\"", True, False)])
        self.assertEqual((oak["parts"][0]["color"], oak["parts"][0]["layer"], oak["kind"]), ("#cdac7d", True, "Compound floor"))
        self.assertEqual((oak["auto"], self.type(ROOF)["auto"]), (oak["parts"][0]["key"], None))
        self.assertEqual([(part["membrane"], part["material"], part["color"]) for part in self.type(CARPET)["parts"]][1], (True, "Underlay", "#464646"))
        self.assertEqual((self.type(STONE)["parts"][1]["material"], self.type(POLISHED)["parts"][0]["color"]), ("<By Category>", None))

    def test_where_its_elements_are(self):
        kinds = self.open([self.doc.first[0], self.doc.second[0]])["types"]
        where = {kind["name"]: (kind["placed"], kind["in_view"], kind["in_selection"]) for kind in kinds}
        self.assertEqual((where[OAK], where[CARPET], where[TILE]), ((2, 2, 1), (2, 1, 1), (0, 0, 0)))
        self.assertIn("painted faces", " ".join(self.type(STONE)["warnings"]))

    def test_generic_models_are_read_when_someone_wants_them(self):
        """Every one of their elements has parameters of its own to look at."""
        with mock.patch.object(self.script.reader, "_generic", side_effect=AssertionError("read")):
            self.assertFalse(self.window.init_data()["generic"])
        model = self.window.preview({"generic": True})
        self.assertEqual(len(model["types"]), 17)
        self.assertIsNone(self.window.preview({"generic": True, "read": model["read"]})["types"], "the page has them")
        self.assertIsNone(self.window.preview({"read": model["read"]})["types"], "and may keep them")
        self.assertTrue(self.open([self.doc.first[-1]])["generic"], "one is selected")

    def test_a_generic_model_whose_elements_differ(self):
        self.window.preview({"generic": True})
        bench = self.type(BENCH, self.window.init_data(True))
        self.assertTrue(bench["blocked"])
        self.assertEqual([part["material"] for part in bench["parts"]], ["Oak, white"])
        self.doc.second[-4].Parameters[0].value = revit.NONE
        self.assertEqual([part["material"] for part in self.type(BENCH, self.window.init_data(True))["parts"]], ["Walnut"], "rather than none")
        model = self.preview(BENCH, generic=True, marks={BENCH: "BN-01"})
        self.assertEqual((self.row(BENCH, model)["status"], self.row(BENCH, model)["typed"], model["will_change"]), ("nomark", False, []))
        self.assertEqual(self.row(BENCH, self.preview(generic=True, picks={BENCH: "gone"}))["mark_problem"], "", "there is nothing to pick again")

    def test_what_a_generic_model_is_made_of(self):
        counter = self.type(COUNTER, self.window.init_data(True))
        self.assertEqual([(part["label"], part["material"], part["can_govern"]) for part in counter["parts"]], [
            ("Top (type)", "Limestone, honed", True), ("Base (type)", "<By Category>", False), ("Its geometry", "Plywood", False)])

    def test_a_panel_that_somebody_put_in_a_roof(self):
        steel = revit.Material(self.doc, "Steel, blackened", "MT-03")
        other = revit.Kind(self.doc, "Steel panel", "OST_CurtainWallPanels", parameters=[Parameter("Material", steel)])
        [roof] = [each for each in self.doc.second if each._name == SKYLIGHT]
        roof.CurtainGrids = [revit.grid([Placed(self.doc, other, shape=[named(self.doc, "Plywood"), steel]), Placed(self.doc, other)])]
        self.changed()
        model = self.preview()
        self.assertEqual(self.row(SKYLIGHT, model)["status"], "decision")
        [part] = [part for part in self.type(SKYLIGHT, model)["parts"] if part["label"].startswith("Panel in a roof")]
        self.assertEqual(self.row(SKYLIGHT, self.preview(picks={SKYLIGHT: part["key"]}))["mark"], "MT-03")

    def test_panels_without_a_material_of_their_own(self):
        """A wall can be a panel, and a family can have its material inside."""
        [roof] = [each for each in self.doc.second if each._name == SKYLIGHT]
        wall = revit.Kind(self.doc, "Spandrel", "OST_Walls")
        stone, plywood, glass = [named(self.doc, name) for name in ("Limestone, honed", "Plywood", "Glass, laminated")]
        for shapes, status, marks in (([[stone]], "decision", ["GL-01", "ST-01"]), ([[plywood]], "decision", ["GL-01", ""]),
                                      ([[glass], [glass]], "missing", ["GL-01", "GL-01"]), ([[]], "decision", ["GL-01", ""])):
            with self.subTest(marks):
                roof.CurtainGrids = [revit.grid([Placed(self.doc, wall, shape=shape) for shape in shapes])]
                init = self.window.init_data()
                self.assertEqual([part["mark"] for part in self.type(SKYLIGHT, init)["parts"] if not part["label"].startswith("Interior")], marks)
                self.assertEqual(self.row(SKYLIGHT, self.preview())["status"], status)
        lost = Placed(self.doc, wall)
        roof.CurtainGrids = [revit.grid([lost])]
        self.doc.elements.pop(lost.Id.Value)
        self.changed()
        self.assertEqual(self.row(SKYLIGHT, self.preview())["status"], "decision")
        roof.CurtainGrids = [revit.grid([Placed(self.doc, wall)])]
        self.doc.elements.pop(wall.Id.Value)
        self.changed()
        self.assertEqual(self.row(SKYLIGHT, self.preview())["status"], "decision", "the panel is there, and its type isn't")

    def skylight(self, *panels):
        """Sloped glazing with only these panels in it."""
        [roof] = [each for each in self.doc.second if each._name == SKYLIGHT]
        roof.CurtainGrids = [revit.grid(panels)]
        self.changed()
        return self.row(SKYLIGHT, self.preview())["status"]

    def test_a_replaced_panel_that_says_no_material(self):
        """The roof type's own panel is glass, and there is none of it in the roof any more."""
        other, plywood = revit.Kind(self.doc, "Infill", "OST_CurtainWallPanels"), named(self.doc, "Plywood")
        own = revit.FamilyInstance(self.doc, other, parameters=[Parameter("Infill", plywood)])
        self.assertEqual(self.skylight(own), "decision")
        self.assertIn("Plywood, which has no Material Mark", self.type(SKYLIGHT, self.window.init_data())["reason"])
        own.Parameters = [Parameter("Infill")]
        self.assertEqual(self.skylight(own), "decision", "<By Category>, and still no glass")
        self.assertIn("is in none of the roofs", self.type(SKYLIGHT, self.window.init_data())["reason"])
        own.Parameters = []
        self.assertEqual(self.skylight(own), "decision")
        self.assertIn("Revit doesn't say what some of the panels are made of", self.type(SKYLIGHT, self.window.init_data())["reason"])
        glass = Placed(self.doc, self.kind("Laminated glass"), shape=[named(self.doc, "Glass, laminated")])
        self.assertEqual(self.skylight(own, glass), "decision", "also beside the glass")
        own.empty = True
        self.assertEqual(self.skylight(own, glass), "missing", "a panel that is only a hole shows nothing")
        self.assertEqual(self.skylight(own), "decision", "and no glass either")
        self.kind(SKYLIGHT).values = {"ALL_MODEL_TYPE_MARK": "GL-01"}
        self.assertEqual(self.skylight(own), "insync", "somebody has decided")
        self.kind(SKYLIGHT).values = {"ALL_MODEL_TYPE_MARK": ""}
        own.empty, own.Parameters = False, [Parameter("Infill", named(self.doc, "Glass, laminated"))]
        self.assertEqual(self.skylight(own), "missing", "it says glass itself")

    def test_what_says_nothing_about_a_glazed_roof(self):
        """A mullion that doesn't say what it is made of, and a roof type that isn't placed."""
        glass = Placed(self.doc, self.kind("Laminated glass"), shape=[named(self.doc, "Glass, laminated")])
        [roof] = [each for each in self.doc.second if each._name == SKYLIGHT]
        for grids in ([revit.grid([glass], [Placed(self.doc, revit.Kind(self.doc, "Bar", "OST_CurtainWallMullions"))])], []):
            roof.CurtainGrids = grids
            self.changed()
            self.assertEqual(self.row(SKYLIGHT, self.preview())["status"], "missing")

    def test_a_family_in_a_panel(self):
        other, stone = revit.Kind(self.doc, "Infill", "OST_CurtainWallPanels"), named(self.doc, "Limestone, honed")
        host = revit.FamilyInstance(self.doc, other)
        host.nested = [revit.FamilyInstance(self.doc, self.kind(BENCH), shape=[named(self.doc, "Plywood"), stone])]
        self.assertEqual(self.skylight(host), "decision")
        parts = [part for part in self.type(SKYLIGHT, self.window.init_data())["parts"] if "a family in it" in part["label"]]
        self.assertEqual([part["mark"] for part in parts], ["ST-01"], "hardware has no mark, and doesn't count")

    def test_the_order_of_the_elements_decides_nothing(self):
        """One of them has the oak in a family, and the other one of its own."""
        oak, bench = named(self.doc, "Oak, white"), self.kind(BENCH)
        for each in self.doc.second[-4:-2]:
            self.doc.elements.pop(each.Id.Value)
        inside, outside = [revit.FamilyInstance(self.doc, bench, shape=shape) for shape in ([], [oak])]
        inside.nested = [revit.FamilyInstance(self.doc, self.kind(PLANTER), shape=[oak])]
        found = []
        for _ in range(2):
            self.changed()
            model = self.window.preview({"generic": True})
            found.append((self.row(BENCH, model)["status"], [(part["label"], part["mark"]) for part in self.type(BENCH, model)["parts"]]))
            keys = [inside.Id, outside.Id]
            inside.Id, outside.Id = outside.Id, inside.Id
            self.doc.elements[keys[1].Value], self.doc.elements[keys[0].Value] = inside, outside
        self.assertEqual(found, [("missing", [("Its geometry", "WD-01")])] * 2)

    def test_a_panel_with_another_material_than_its_type(self):
        """Its type says glass, and somebody has made this one of stone."""
        [roof] = [each for each in self.doc.second if each._name == SKYLIGHT]
        panel = self.kind("Laminated glass")
        for shape, status in (([named(self.doc, "Limestone, honed")], "decision"), ([named(self.doc, "Glass, laminated"), named(self.doc, "Plywood")], "missing"),
                              ([named(self.doc, "Plywood")], "decision"), ([], "missing")):
            roof.CurtainGrids = [revit.grid([Placed(self.doc, panel, shape=shape)])]
            self.changed()
            self.assertEqual(self.row(SKYLIGHT, self.preview())["status"], status, "a gasket has no mark, and is no matter beside the glass")

    def test_a_family_in_a_family(self):
        """Revit doesn't count a shared one's materials as its host's."""
        counter, walnut = self.doc.first[-1], named(self.doc, "Walnut")
        shelf = revit.FamilyInstance(self.doc, self.kind(BENCH), shape=[named(self.doc, "Plywood")])
        shelf.nested, counter.nested = [revit.FamilyInstance(self.doc, self.kind(BENCH), shape=[walnut])], [shelf]
        model = self.window.preview({"generic": True})
        self.assertEqual(self.row(COUNTER, model)["status"], "decision")
        self.assertEqual([part["mark"] for part in self.type(COUNTER, model)["parts"] if part["label"] == "A family in it"], ["WD-02"])
        self.kind(COUNTER).Parameters = []
        counter.shape = []
        self.changed()
        self.assertEqual(self.row(COUNTER, self.window.preview({"generic": True}))["status"], "decision", "also when it is the only mark")
        with mock.patch.object(self.script.reader, "MOST_NESTED", 1):
            self.changed()
            self.assertIn("more than 1 families", " ".join(self.type(COUNTER, self.window.preview({"generic": True}))["warnings"]))

    def test_what_cannot_be_read_proposes_nothing(self):
        """A mark goes for everything that is made of the type."""
        Placed(self.doc, self.kind(SLAB)).lost = Placed(self.doc, self.kind(SLAB)).lost = True
        self.changed()
        model = self.window.preview({"generic": True})
        self.assertEqual({self.row(name, model)["status"] for name in (OAK, CARPET, TILE)}, {"decision"})
        self.assertEqual((self.row(COUNTER, model)["status"], self.row(GYPSUM, model)["status"]), ("missing", "mismatch"), "it is a floor")
        self.assertEqual("".join(self.type(OAK, model)["warnings"]).count("could not be read"), 1, "once is enough")
        self.assertEqual(self.row(STONE, model)["status"], "decision", "whatever it has: that could be the mark of a layer that doesn't show")

    def test_parameters_that_cannot_be_read(self):
        counter = named(self.doc, COUNTER)
        for parameters in ([Parameter("Unknown", breaks=True)], [Parameter("Edge", number=-1), Parameter("Edge", number=-1)]):
            before, counter.Parameters = counter.Parameters, counter.Parameters + parameters
            self.changed()
            self.assertEqual(self.row(COUNTER, self.window.preview({"generic": True}))["status"], "decision")
            counter.Parameters = before
        self.doc.first[-1].breaks = True
        self.changed()
        self.assertEqual(self.row(COUNTER, self.window.preview({"generic": True}))["status"], "decision")

    def test_two_parameters_with_one_name(self):
        """An add-in's parameters can have no id. The second one is as good a reason as the first."""
        oak, walnut = named(self.doc, "Oak, white"), named(self.doc, "Walnut")
        self.kind(COUNTER).Parameters = [Parameter("Finish", number=-1), Parameter("Finish", oak, number=-1)]
        self.doc.second[-3].Parameters = [Parameter("Seat", number=-1), Parameter("Seat", oak, number=-1)]
        self.doc.second[-4].Parameters = [Parameter("Seat", number=-1), Parameter("Seat", walnut, number=-1)]
        init = self.window.init_data(True)
        self.assertEqual([part["mark"] for part in self.type(COUNTER, init)["parts"]][:2], ["", "WD-01"])
        self.assertEqual(len(set(part["key"] for part in self.type(COUNTER, init)["parts"][:2])), 2, "to be picked, they need a key each")
        self.assertTrue(self.type(BENCH, init)["blocked"])
        self.assertIn("could not be told apart", " ".join(self.type(COUNTER, init)["warnings"]))

    def test_paint_that_cannot_be_read_is_no_matter(self):
        with mock.patch.object(revit.Placed, "GetMaterialIds", lambda element, painted: (_ for _ in ()).throw(RuntimeError("No.")) if painted else [m.Id for m in element.shape]):
            self.assertEqual(self.row(COUNTER, self.window.preview({"generic": True}))["status"], "missing")

    def test_a_type_that_cannot_be_read(self):
        """The others are none the worse for it."""
        with mock.patch.object(self.kind(OAK), "GetCompoundStructure", side_effect=RuntimeError("Damaged."), create=True):
            self.changed()
            model = self.preview()
        self.assertEqual((self.row(OAK, model)["status"], self.row(CARPET, model)["status"]), ("nomark", "mismatch"))
        self.assertIn("could not read all", " ".join({each["key"]: each for each in model["types"]}[self.key(OAK)]["warnings"]))

    def test_more_elements_than_it_looks_at(self):
        for limit in ("MOST_SHAPES", "MOST_PARTS"):
            with mock.patch.object(self.script.reader, limit, 0):
                self.changed()
                model = self.window.preview({"generic": True})
                self.assertEqual(self.row(COUNTER if limit == "MOST_SHAPES" else SKYLIGHT, model)["status"], "decision", limit)
        with mock.patch.object(self.script.reader, "MOST_PAINTED", 1):
            self.doc.first[1].paint = [named(self.doc, "Zinc")]
            self.assertEqual(self.type(OAK, self.window.init_data())["warnings"], [], "the first one isn't painted")

    def test_a_layer_whose_material_is_gone(self):
        """That isn't the same as a layer that nobody gave one: what shows is not known."""
        self.kind(OAK).layers = [("Finish1", 0.75, named(self.doc, "Oak, white")), ("Finish2", 0.5, named(self.doc, "Walnut"))]
        self.doc.elements.pop(named(self.doc, "Oak, white").Id.Value)
        init = self.window.init_data()
        self.assertEqual((self.type(OAK, init)["parts"][0]["material"], self.type(OAK, init)["auto"]), ("a material that is gone", None))
        self.kind(COUNTER).Parameters, self.doc.first[-1].shape = [], [types.SimpleNamespace(Id=revit.NONE)]
        self.assertEqual(self.type(COUNTER, self.window.init_data(True))["parts"], [], "no material at all is none that is gone")

    def test_a_view_that_has_no_elements(self):
        self.doc.ActiveView = self.doc.sheet
        view = self.window.init_data()["view"]
        self.assertEqual((view["name"], bool(view["note"])), ("Plans", True))
        self.assertEqual(self.init["view"], {"name": "Level 1", "note": ""})
        self.doc.ActiveView = revit.View(self.doc, "Door types", "Legend")
        self.assertTrue(self.window.init_data()["view"]["note"])

    def test_four_hundred_types(self):
        self.doc = tower()
        self.open()
        self.assertEqual([each["name"] for each in self.init["types"]][:2], ["Concrete slab 6\"", CARPET])
        self.assertEqual(len(self.window.preview({})["rows"]), 405)


class ChoosingTests(ToolCase):
    def test_a_layer_that_the_user_picks(self):
        top, bottom = [part["key"] for part in self.type(ROOF)["parts"] if part["can_govern"]]
        for pick, mark in ((top, "MT-01"), (bottom, "WD-01")):
            row = self.row(ROOF, self.preview(ROOF, picks={ROOF: pick}))
            self.assertEqual((row["status"], row["mark"], row["source"]), ("missing", mark, pick))

    def test_a_pick_that_is_lost(self):
        """It isn't replaced by the next best."""
        soffit = [part["key"] for part in self.type(ROOF)["parts"]][-1]
        oak = named(self.doc, "Oak, white")
        for change in (lambda: setattr(oak, "values", {"ALL_MODEL_MARK": ""}),
                       lambda: setattr(self.kind(ROOF), "layers", self.kind(ROOF).layers[:-1] + [("Finish2", 0.75, named(self.doc, "Walnut"))])):
            saved = self.doc.snapshot()
            self.assertEqual(self.row(ROOF, self.preview(ROOF, picks={ROOF: soffit}))["mark"], "WD-01")
            change()
            self.changed()
            model = self.preview(ROOF, picks={ROOF: soffit})
            self.assertEqual((self.row(ROOF, model)["status"], self.row(ROOF, model)["source"], model["will_change"]), ("decision", None, []))
            self.assertIn("Pick again", self.row(ROOF, model)["mark_problem"])
            self.assertEqual(self.row(ROOF, self.preview(ROOF, picks={ROOF: soffit}, marks={ROOF: "RF-1"}))["mark"], "RF-1")
            self.doc.restore(saved)
            self.changed()

    def test_what_was_decided_before_stays_decided(self):
        named(self.doc, ROOF).values = {"ALL_MODEL_TYPE_MARK": "WD-01"}
        self.changed()
        row = self.row(ROOF, self.preview())
        self.assertEqual((row["status"], row["source"]), ("insync", [part["key"] for part in self.type(ROOF)["parts"]][-1]))
        self.assertEqual(self.row(ROOF, self.preview(picks={ROOF: self.type(ROOF)["parts"][0]["key"]}))["status"], "mismatch", "until somebody decides again")
        named(self.doc, ROOF).values = {"ALL_MODEL_TYPE_MARK": "RF-1"}
        self.changed()
        self.assertEqual(self.row(ROOF, self.preview())["status"], "decision")

    def test_the_mark_of_a_layer_that_does_not_show_decides_nothing(self):
        self.kind(POLISHED).values = {"ALL_MODEL_TYPE_MARK": "CN-01"}
        self.changed()
        self.assertEqual(self.row(POLISHED, self.preview())["status"], "decision", "the sealer on top has no mark")

    def test_a_mark_that_is_typed(self):
        model = self.preview(SLAB, STONE, marks={SLAB: " CN-02 ", STONE: "ST-01"})
        self.assertEqual([(self.row(name, model)["status"], self.row(name, model)["typed"], self.row(name, model)["source"]) for name in (SLAB, STONE)],
                         [("missing", True, None), ("insync", True, None)])
        self.assertEqual((model["will_change"], model["primary"]), ([self.key(SLAB)], {"label": "Write 1 Type Mark", "enabled": True}))
        self.assertFalse(self.row(SLAB, self.preview(marks={SLAB: "  "}))["typed"])

    def test_a_mark_that_cannot_be_written(self):
        named(self.doc, OAK).locked = True
        self.changed()
        model = self.preview(OAK, SLAB, marks={SLAB: "CN\n02"}, rename=True)
        self.assertEqual((model["will_change"], model["primary"]["enabled"]), ([], False))
        self.assertTrue(self.row(OAK, model)["mark_problem"] and self.row(SLAB, model)["mark_problem"])
        self.kind(CARPET).locked = True
        self.changed()
        self.assertEqual(self.row(CARPET, self.preview(rename=True))["suggested"], "", "it would say a mark that the type doesn't get")

    def test_marks_that_types_share(self):
        model = self.preview(SLAB, marks={SLAB: "ST-01"})
        self.assertEqual(model["duplicates"], [{"category": "Floors", "mark": "ST-01", "keys": mock.ANY, "changes": True}])
        self.assertEqual(set(model["duplicates"][0]["keys"]), {self.key(SLAB), self.key(STONE)})
        self.assertEqual(self.preview(marks={SLAB: "ST-01"})["duplicates"], [], "nothing is written that isn't checked")

    def test_the_button(self):
        self.assertEqual(self.preview()["primary"], {"label": "Write Type Marks", "enabled": False})
        self.assertEqual(self.preview(OAK, CARPET, rename=True)["primary"]["label"], "Write 2 Type Marks and 1 type name")
        named(self.doc, CARPET).values = {"ALL_MODEL_TYPE_MARK": "CPT-01"}
        self.changed()
        self.assertEqual(self.preview(CARPET, rename=True)["primary"]["label"], "Write 1 type name")

    def test_a_type_that_has_the_id_of_another_one(self):
        """What was set for the first one is not meant for it."""
        oak = self.kind(OAK)
        old = {"checked": [oak.UniqueId], "marks": {oak.UniqueId: "FOR-OAK"}}
        new = revit.FloorType(self.doc, "Something else", oak.layers)
        self.doc.elements.pop(new.Id.Value)
        new.Id = oak.Id
        self.doc.elements[oak.Id.Value] = new
        self.changed()
        model = self.window.preview(old)
        self.assertEqual((model["will_change"], self.row("Something else", model)["mark"]), ([], "WD-01"))

    def test_a_typed_mark_of_nothing_but_white_space(self):
        """U+0085 is white space to Python, and none to the page."""
        for typed, status in ((u"\u0085", "missing"), (u"\u2003", "missing"), (u"\x1c", "missing")):
            row = self.row(OAK, self.preview(marks={OAK: typed}))
            self.assertEqual((row["status"], row["typed"]), (status, typed == u"\x1c"))
        self.assertTrue(row["mark_problem"], "a letter that nobody sees is no mark")

    def test_a_checked_type_that_is_gone(self):
        self.state = {"checked": ["12345", self.key(OAK)]}
        self.assertEqual(self.window.preview(self.state)["will_change"], [self.key(OAK)])


class NameTests(ToolCase):
    def test_the_code_in_a_name(self):
        model = self.preview(CARPET, rename=True)
        row = self.row(CARPET, model)
        self.assertEqual((row["suggested"], row["name"], row["writes"], model["counts"]), (
            "CPT-01 Carpet tile", "CPT-01 Carpet tile", {"mark": True, "name": True}, {"types": 1, "marks": 1, "names": 1, "replaced": 1}))
        self.assertEqual(self.row(CARPET, self.preview(CARPET))["name"], "", "only when the user wants it")

    def test_an_example_from_the_project(self):
        self.assertEqual(self.init["example"], [CARPET, "CPT-01 Carpet tile"])
        self.kind(CARPET).values = self.kind(WALNUT).values = {"ALL_MODEL_TYPE_MARK": ""}
        self.kind(CARPET)._name, self.kind(WALNUT)._name = "Carpet tile", "Walnut"
        self.assertIsNone(self.window.init_data()["example"])

    def test_a_name_that_another_type_has(self):
        """The foundation slab isn't in the list, and is a floor type all the same."""
        row = self.row(WALNUT, self.preview(WALNUT, rename=True))
        self.assertEqual((row["name"], row["writes"]), ("WD-02 Walnut", {"mark": True, "name": False}))
        self.assertIn("WD-02 Walnut", row["name_problem"])
        done = self.done(WALNUT, rename=True)
        self.assertEqual((done["status"], done["written"][0]["new"], done["written"][0]["new_name"]), ("success", "WD-02", None))

    def test_two_names_that_are_the_same(self):
        names = {OAK: "Oak", RAISED: "oak "}
        model = self.preview(OAK, RAISED, rename=True, names=names)
        self.assertEqual([self.row(name, model)["writes"]["name"] for name in names], [False, False])
        self.assertTrue(self.row(OAK, self.preview(OAK, rename=True, names=names))["writes"]["name"], "the other one isn't checked")
        self.assertFalse(self.row(RAISED, self.preview(OAK, rename=True, names=names))["writes"]["name"], "and couldn't be")

    def test_names_that_are_typed(self):
        model = self.preview(SLAB, CARPET, STONE, rename=True, names={SLAB: "Slab [6\"]", CARPET: "", STONE: STONE + " "})
        self.assertEqual([self.row(name, model)["name"] for name in (SLAB, CARPET, STONE)], ["Slab [6\"]", "", ""])
        self.assertIn("[ ]", self.row(SLAB, model)["name_problem"])
        self.assertEqual(model["will_change"], [self.key(CARPET)])

    def test_a_letter_that_only_revit_knows_of(self):
        with mock.patch.object(self.script.reader.DB, "NamingUtils", types.SimpleNamespace(IsValidName=lambda name: u"é" not in name)):
            self.assertTrue(self.row(SLAB, self.preview(SLAB, rename=True, names={SLAB: "Dallé"}))["name_problem"])

    def test_a_type_in_place_is_called_as_its_family(self):
        model = self.preview(PLANTER, generic=True, rename=True, names={PLANTER: "MT-02 Planter"})
        self.assertEqual((self.row(PLANTER, model)["name"], self.type(PLANTER, self.window.init_data(True))["can_rename"]), ("", False))

    def test_a_type_that_can_have_no_mark_here_gets_no_name_either(self):
        """Its elements differed only after a name was typed."""
        model = self.preview(BENCH, generic=True, rename=True, names={BENCH: "Oak bench"})
        self.assertEqual((self.row(BENCH, model)["name"], model["will_change"]), ("", []))
        self.assertFalse(self.type(BENCH, self.window.init_data(True))["can_rename"])

    def test_a_name_that_nobody_can_see(self):
        model = self.preview(SLAB, OAK, rename=True, names={SLAB: u"\ufeff"}, marks={OAK: u"\u200b"})
        self.assertIn("can be seen", self.row(SLAB, model)["name_problem"])
        self.assertIn("can be seen", self.row(OAK, model)["mark_problem"])
        self.assertEqual(model["will_change"], [])

    def test_names_within_a_family(self):
        for name, fine in (("Two materials", False), ("72\"", True)):
            self.assertEqual(self.row(COUNTER, self.preview(COUNTER, generic=True, rename=True, names={COUNTER: name}))["writes"]["name"], fine)


class RunTests(ToolCase):
    def test_marks_and_names(self):
        oak, carpet, before = named(self.doc, OAK), named(self.doc, CARPET), {key: dict(getattr(each, "values", {})) for key, each in self.doc.elements.items()}
        done = self.done(OAK, CARPET, rename=True)
        self.assertEqual((self.mark(oak), self.mark(carpet), carpet._name, oak._name), ("WD-01", "CPT-01", "CPT-01 Carpet tile", OAK))
        self.assertEqual(done, {"status": "success", "summary": "2 Type Marks and 1 type name written", "problems": [], "warnings": [], "undo": True, "duplicates": [],
                                "written": [{"key": carpet.UniqueId, "name": CARPET, "old": "CPT-03", "new": "CPT-01", "old_name": CARPET, "new_name": "CPT-01 Carpet tile"},
                                            {"key": oak.UniqueId, "name": OAK, "old": "", "new": "WD-01", "old_name": OAK, "new_name": None}]})
        self.assertEqual({key for key, each in self.doc.elements.items() if getattr(each, "values", {}) != before[key]}, {oak.Id.Value, carpet.Id.Value}, "nothing else")
        self.assertEqual([event for event in self.doc.events if "Type Mark Sync" in event], ["start Type Mark Sync", "commit Type Mark Sync"])

    def test_a_second_run_has_nothing_to_do(self):
        self.done(OAK, CARPET, rename=True)
        model = self.window.preview(dict(self.state))
        self.assertEqual((model["will_change"], len(model["types"])), ([], 13))

    def test_a_mark_that_revit_refuses(self):
        oak, carpet = named(self.doc, OAK), named(self.doc, CARPET)
        self.doc.mark_comes_out = lambda mark: mark.replace("CPT-01", "CPT01")
        done = self.done(OAK, CARPET, rename=True)
        self.assertEqual((done["status"], self.mark(oak), self.mark(carpet), carpet._name), ("partial", "WD-01", "CPT-03", CARPET))
        self.assertEqual([(each["name"], each["what"]) for each in done["problems"]], [(CARPET, "mark"), (CARPET, "name")])

    def test_a_name_of_ones_own_goes_without_the_mark(self):
        carpet = named(self.doc, CARPET)
        self.doc.refuses_marks = "The parameter is locked by another add-in."
        done = self.done(OAK, CARPET, rename=True, names={CARPET: "Carpet, blue"})
        self.assertEqual((done["status"], self.mark(carpet), carpet._name, done["summary"]), ("partial", "CPT-03", "Carpet, blue", "1 type name written"))
        self.assertIn("locked by another add-in", done["problems"][0]["reason"])

    def test_a_name_that_revit_refuses(self):
        self.doc.unique_names = True
        carpet = named(self.doc, CARPET)
        with mock.patch.object(self.script.rules, "type_name_problem", lambda *args: ""):
            done = self.done(CARPET, rename=True, names={CARPET: SLAB})
        self.assertEqual((done["status"], self.mark(carpet), carpet._name), ("partial", "CPT-01", CARPET))
        self.doc.name_comes_out = lambda name: name.upper()
        done = self.done(OAK, rename=True, names={OAK: "Oak"})
        self.assertEqual([(each["what"], each["reason"]) for each in done["problems"]], [("name", "Revit made it OAK.")])

    def test_revit_takes_nothing(self):
        self.doc.refuses_marks = "The parameter is locked by another add-in."
        done = self.done(OAK, CARPET)
        self.assertEqual((done["status"], done["summary"], len(done["problems"]), done["warnings"]), ("failed", "Nothing was changed", 2, []))
        self.assertEqual(self.doc.events[-1], "rollback Type Mark Sync")

    def test_an_error_takes_everything_back(self):
        self.doc.failures = [("Type Mark Sync", ("Error", "The types can't be edited."))]
        done = self.done(OAK, CARPET)
        self.assertEqual((done["status"], self.mark(named(self.doc, OAK))), ("failed", ""))
        self.assertIn("The types can't be edited.", done["warnings"][0])

    def test_revit_breaks(self):
        with mock.patch.object(self.script.writer.TypeRun, "_mark", side_effect=RuntimeError("Out of memory.")):
            done = self.done(OAK)
        self.assertEqual((done["status"], done["warnings"]), ("failed", ["Revit stopped the change: Out of memory."]))
        self.assertFalse(self.doc.IsModifiable)

    def test_revit_does_not_confirm_that_it_took_a_mark_back(self):
        self.doc.refuses_marks = "No."
        with mock.patch.object(self.script.writer.DB.SubTransaction, "RollBack", lambda part: "Pending"):
            done = self.done(OAK, CARPET)
        self.assertEqual((done["status"], done["summary"]), ("unsure", "The change may be partly there"))
        self.assertEqual(self.doc.events[-1], "rollback Type Mark Sync")

    def test_another_add_in_has_the_last_word(self):
        """Revit tells other add-ins of a change when it is committed, and they can change it."""
        def change(name):
            self.kind(OAK).values, self.kind(CARPET).values = {"ALL_MODEL_TYPE_MARK": "X-1"}, {"ALL_MODEL_TYPE_MARK": "CPT-03"}
        self.doc.at_commit = change
        done = self.done(OAK, CARPET)
        self.assertEqual((done["status"], done["summary"], [(each["name"], each["old"], each["new"]) for each in done["written"]]), (
            "partial", "1 Type Mark written", [(OAK, "", "X-1")]))
        self.assertEqual([(each["name"], each["reason"].split(".")[0]) for each in done["problems"]], [(CARPET, "It is CPT-03 now"), (OAK, "It is X-1 now")])

    def test_a_name_that_lost_its_mark(self):
        """Another add-in puts the old mark back, and leaves the new name."""
        carpet = self.kind(CARPET)
        self.doc.at_commit = lambda name: setattr(carpet, "values", {"ALL_MODEL_TYPE_MARK": "CPT-03"})
        done = self.done(CARPET, rename=True)
        self.assertEqual((done["status"], done["written"][0]["new"], done["written"][0]["new_name"]), ("partial", None, "CPT-01 Carpet tile"))
        self.assertIn("It has CPT-01 in it, and the Type Mark is CPT-03.", [each["reason"] for each in done["problems"]])
        carpet._name, carpet.values = CARPET, {"ALL_MODEL_TYPE_MARK": "CPT-01"}
        self.changed()
        done = self.done(CARPET, rename=True)
        self.assertEqual((done["status"], [each["what"] for each in done["problems"]]), ("partial", ["name"]), "also when only the name was to change")
        carpet._name, carpet.values = CARPET, {"ALL_MODEL_TYPE_MARK": "CPT-03"}
        self.changed()
        done = self.done(CARPET, rename=True, names={CARPET: "Blue carpet"})
        self.assertEqual([each["what"] for each in done["problems"]], ["mark"], "this name doesn't say one")
        carpet._name, self.doc.at_commit = CARPET, None
        self.changed()
        self.assertEqual(self.done(CARPET, rename=True, names={CARPET: "Blue carpet"})["status"], "success", "a name of one's own says nothing")

    def test_a_mark_is_read_back_to_the_letter(self):
        self.doc.mark_comes_out = lambda mark: " " + mark
        self.assertEqual((self.done(OAK)["status"], self.mark(self.kind(OAK))), ("failed", ""))

    def test_revit_stumbles_after_the_commit(self):
        with mock.patch.object(self.script.writer.DB.Transaction, "Dispose", side_effect=RuntimeError("It is gone already.")):
            done = self.done(OAK)
        self.assertEqual((done["status"], self.mark(self.kind(OAK))), ("success", "WD-01"))

    def test_the_types_cannot_be_read_after_the_run(self):
        """They are written, and nobody may think that they aren't."""
        with mock.patch.object(self.script.writer.TypeRun, "look_again", side_effect=RuntimeError("Out of memory.")):
            done = self.done(CARPET)
        self.assertEqual((done["written"][0]["new"], self.mark(self.kind(CARPET))), ("CPT-01", "CPT-01"))
        self.assertEqual(done["warnings"], ["The types could not be read again after the change. Look at them in Revit."])

    def test_a_shared_mark_that_the_report_does_not_know_of(self):
        """The ramp was modeled in place, so it isn't in the list. Then Revit's own warning has to do."""
        self.kind("Ramp").values = {"ALL_MODEL_TYPE_MARK": "CPT-01"}
        done = self.done(CARPET)
        self.assertEqual((done["duplicates"], done["warnings"]), ([], ["Revit warns: Elements have duplicate \"Type Mark\" values."]))
        self.kind(CARPET).values = {"ALL_MODEL_TYPE_MARK": ""}
        self.kind(SLAB).values = {"ALL_MODEL_TYPE_MARK": "CPT-01"}
        self.changed()
        done = self.done(CARPET)
        self.assertEqual((done["duplicates"][0]["types"], len(done["warnings"])), (2, 1), "there are three, and the report knows of two")
        about = revit.About("Elements have duplicate \"Type Mark\" values.", [self.kind(SLAB).Id])
        about.more = [self.kind("Ramp").Id]
        self.kind("Ramp").values, self.kind(CARPET).values = {"ALL_MODEL_TYPE_MARK": ""}, {"ALL_MODEL_TYPE_MARK": ""}
        self.changed()
        self.doc.failures = [("Type Mark Sync", ("Warning", about))]
        self.assertEqual(len(self.done(CARPET)["warnings"]), 1, "Revit names some of them as related ones")

    def test_a_warning_about_types_that_shared_a_mark_before(self):
        """It is about something else that they share, so the report has no word of it."""
        self.kind(SLAB).values = {"ALL_MODEL_TYPE_MARK": "ST-01"}
        for what in ("Keynote", "Type Mark"):
            about = revit.About("Elements have duplicate \"{0}\" values.".format(what), [self.kind(SLAB).Id, self.kind(STONE).Id])
            self.doc.failures = [("Type Mark Sync", ("Warning", about))]
            self.assertEqual(self.done(OAK)["warnings"], ["Revit warns: Elements have duplicate \"{0}\" values.".format(what)])
            self.kind(OAK).values = {"ALL_MODEL_TYPE_MARK": ""}
            self.changed()

    def test_a_warning_about_another_parameter_of_the_same_types(self):
        """The third type gets the mark of two that have one keynote, too."""
        self.kind(SLAB).values = {"ALL_MODEL_TYPE_MARK": "CPT-01"}
        self.kind(TILE).values = {"ALL_MODEL_TYPE_MARK": "CPT-01"}
        self.changed()
        both = [self.kind(SLAB).Id, self.kind(TILE).Id]
        for keys in (both, both + [self.kind(CARPET).Id]):
            about = revit.About("Elements have duplicate \"Keynote\" values.", keys)
            self.doc.failures = [("Type Mark Sync", ("Warning", about))]
            self.assertEqual(self.done(CARPET)["warnings"], ["Revit warns: Elements have duplicate \"Keynote\" values."])
            self.kind(CARPET).values = {"ALL_MODEL_TYPE_MARK": "CPT-03"}
            self.changed()
        self.doc.failures = [("Type Mark Sync", ("Warning", revit.About("Elements have duplicate \"Type Mark\" values.", both)))]
        done = self.done(CARPET)
        self.assertEqual((done["warnings"], done["duplicates"][0]["types"]), ([], 3), "the report says it of all three")

    def test_shared_marks_as_they_are_after_the_run(self):
        """Another add-in gives the other type a mark of its own at the same time."""
        self.kind(SLAB).values = {"ALL_MODEL_TYPE_MARK": "CPT-01"}
        self.changed()
        slab = self.kind(SLAB)
        self.doc.at_commit = lambda name: setattr(slab, "values", {"ALL_MODEL_TYPE_MARK": "CN-01"})
        self.assertEqual(self.done(CARPET)["duplicates"], [])
        self.doc.at_commit = None
        self.kind(CARPET).values = {"ALL_MODEL_TYPE_MARK": "CPT-03"}
        self.changed()
        model, read = self.preview(CARPET, marks={CARPET: "ST-01"}), self.script.reader.project
        with mock.patch.object(self.script.reader, "project", side_effect=[read(self.doc, False), RuntimeError("Not now.")]):
            done = self.window.apply(model["revision"])["done"]
        self.assertEqual((done["status"], done["duplicates"]), ("success", []), "written all the same")

    def test_a_name_that_somebody_changed_again_says_nothing_of_the_mark(self):
        carpet = self.kind(CARPET)

        def change(name):
            carpet._name, carpet.values = "Other carpet", {"ALL_MODEL_TYPE_MARK": "CPT-09"}
        self.doc.at_commit = change
        done = self.done(CARPET, rename=True)
        self.assertEqual(sorted(each["reason"].split(".")[0] for each in done["problems"]), ["It is CPT-09 now", "It is Other carpet now"])

    def test_another_add_in_deletes_a_type(self):
        oak = self.kind(OAK)
        self.doc.at_commit = lambda name: self.doc.elements.pop(oak.Id.Value)
        done = self.done(OAK, CARPET)
        self.assertEqual((done["status"], [each["name"] for each in done["written"]], [each["name"] for each in done["problems"]]), ("partial", [CARPET], [OAK]))

    def test_every_reason_is_said(self):
        """One mark is refused, and then Revit takes the other one back."""
        self.doc.mark_comes_out = lambda mark: mark.replace("CPT-01", "CPT01")
        self.doc.failures = [("Type Mark Sync", ("Error", "The types can't be edited."))]
        done = self.done(OAK, CARPET)
        self.assertEqual((done["status"], [each["name"] for each in done["problems"]]), ("failed", [CARPET]))
        self.assertIn("The types can't be edited.", done["warnings"][0])

    def test_a_warning_about_something_else(self):
        """Another add-in can give a door the mark of its neighbor in the same change."""
        self.doc.failures = [("Type Mark Sync", ("Warning", revit.About("Elements have duplicate \"Mark\" values.", [self.doc.sheet.Id])))]
        self.assertEqual(self.done(OAK)["warnings"], ["Revit warns: Elements have duplicate \"Mark\" values."])

    def test_marks_that_are_shared_now(self):
        self.doc.failures = [("Type Mark Sync", ("Warning", "Something else.")), ("Type Mark Sync", ("Warning", "Something else."))]
        done = self.done(SLAB, marks={SLAB: "ST-01"})
        self.assertEqual((done["status"], done["duplicates"]), ("success", [{"category": "Floors", "mark": "ST-01", "types": 2}]))
        self.assertEqual(done["warnings"], ["Revit warns: Something else. (2 times)"], "its warning of the same mark is said once, by the tool")
        self.doc.failures = []
        self.assertEqual(self.done(OAK)["duplicates"], [], "this run has no part in the other two")

    def test_only_the_last_preview_runs(self):
        first = self.preview(OAK)["revision"]
        self.preview(CARPET)
        for revision in (first, None, 99):
            with self.assertRaisesRegex(ValueError, "preview has changed"):
                self.window.apply(revision)
        with self.assertRaisesRegex(ValueError, "preview has changed"):
            self.window.apply(self.preview()["revision"])
        self.assertEqual(self.doc.events, [])

    def test_the_project_changes_before_the_run(self):
        oak, carpet = named(self.doc, OAK), named(self.doc, CARPET)
        cases = [(lambda: setattr(oak, "_name", "Oak"), OAK, "called Oak"), (lambda: setattr(oak, "values", {"ALL_MODEL_TYPE_MARK": "W-1"}), OAK, "is W-1 now"),
                 (lambda: setattr(named(self.doc, "Oak, white"), "values", {"ALL_MODEL_MARK": "WD-09"}), OAK, "WD-09, not WD-01"),
                 (lambda: setattr(named(self.doc, "Oak, white"), "values", {"ALL_MODEL_MARK": ""}), OAK, "no Type Mark for it"),
                 (lambda: setattr(oak, "locked", True), OAK, "read-only"), (lambda: self.doc.elements.pop(oak.Id.Value), OAK, "no longer in the project"),
                 (lambda: setattr(named(self.doc, SLAB), "_name", "CPT-01 Carpet tile"), CARPET, "already"),
                 (lambda: setattr(carpet, "layers", carpet.layers[1:]), CARPET, "no Type Mark for it"),
                 (lambda: setattr(oak, "layers", [("Finish1", 0.75, revit.Material(self.doc, "Oak, red", "WD-01"))] + oak.layers[1:]), OAK, "another material now: Oak, red")]
        for change, name, said in cases:
            with self.subTest(said=said, name=name):
                model, saved = self.preview(OAK, CARPET, rename=True), self.doc.snapshot()
                change()
                self.changed()
                changed = self.window.apply(model["revision"])["changed"]
                self.assertEqual([each["name"] for each in changed], [name])
                self.assertIn(said, changed[0]["what"])
                self.doc.restore(saved)
                self.changed()
        self.assertEqual(self.doc.events, [])

    def test_a_checked_type_that_would_change_now(self):
        model = self.preview(STONE, OAK)
        named(self.doc, "Limestone, honed").values = {"ALL_MODEL_MARK": "ST-09"}
        self.assertEqual(self.window.apply(model["revision"])["changed"], [{"name": STONE, "what": "It would change now, too."}])

    def test_a_type_that_comes_back(self):
        """Somebody deletes it, and then takes that back."""
        oak = self.kind(OAK)
        self.doc.elements.pop(oak.Id.Value)
        self.changed()
        self.state = {"checked": [oak.UniqueId, self.key(CARPET)]}
        model = self.window.preview(self.state)
        self.doc.elements[oak.Id.Value] = oak
        self.assertEqual([each["name"] for each in self.window.apply(model["revision"])["changed"]], [OAK])
        self.assertEqual(self.mark(oak), "")

    def test_a_preview_that_fails(self):
        """The page has got nothing, so it gets the new types the next time, and the plan before it can't run any more."""
        self.preview(CARPET)
        self.changed()
        with mock.patch.object(self.script.reader, "to_borrow", side_effect=RuntimeError("Out of memory.")), self.assertRaises(RuntimeError):
            self.preview(OAK)
        with self.assertRaisesRegex(ValueError, "preview has changed"):
            self.window.apply(self.window.revision)
        self.assertEqual(len(self.preview(OAK)["types"]), 13)

    def test_an_answer_that_the_page_does_not_use(self):
        """Something else was checked in the meantime. The page still has the old list, and says so."""
        old, oak = self.init["read"], self.kind(OAK)
        oak._name, oak.values = "Renamed", {"ALL_MODEL_TYPE_MARK": "NEW"}
        self.changed()
        for _ in range(2):
            model = self.window.preview({"read": old})
            self.assertEqual([each["mark"] for each in model["types"] if each["name"] == "Renamed"], ["NEW"])
        self.assertIsNone(self.window.preview({"read": model["read"]})["types"])

    def test_the_project_is_read_once_for_a_preview(self):
        with mock.patch.object(self.script.reader, "project", mock.Mock(wraps=self.script.reader.project)) as asked:
            for _ in range(3):
                self.preview(OAK)
            self.assertEqual(asked.call_count, 0)
            self.changed()
            self.assertEqual(len(self.preview(OAK)["types"]), 13)
        self.assertEqual(asked.call_count, 1)

    def test_away_from_home(self):
        model = self.preview(OAK)
        self.doc.IsModifiable = True
        for call in (self.window.init_data, self.preview, lambda: self.window.apply(model["revision"]), self.window.select, self.window.export):
            with self.assertRaisesRegex(ValueError, "Revit is busy"):
                call()


class WorksharedTests(ToolCase):
    workshared = True

    def ids(self, *names):
        return [named(self.doc, name).Id.Value for name in names]

    def test_types_are_borrowed_before_the_run(self):
        """After that, Revit can't be counted on to undo."""
        self.assertFalse(self.preview(OAK, CARPET)["undo"])
        done = self.done(OAK, CARPET)
        self.assertEqual((done["status"], done["undo"], sorted(self.doc.borrowed_now)), ("success", False, sorted(self.ids(OAK, CARPET))))
        named(self.doc, OAK).values = {"ALL_MODEL_TYPE_MARK": ""}
        self.changed()
        self.assertTrue(self.preview(OAK)["undo"], "it is this user's by now")
        self.assertTrue(self.done(OAK)["undo"])

    def test_a_type_that_somebody_else_has(self):
        self.doc.others = dict.fromkeys(self.ids(CARPET), "ana.reyes")
        self.changed()
        model = self.preview(OAK, CARPET, rename=True, names={CARPET: "Blue carpet"})
        self.assertEqual((self.type(CARPET, model)["owner"], self.type(OAK, model)["owner"]), ("ana.reyes", ""))
        self.assertEqual((self.row(CARPET, model)["mark_problem"], self.row(CARPET, model)["name_problem"]), ("ana.reyes is editing this type.",) * 2)
        self.assertEqual((model["will_change"], model["counts"]["marks"]), ([self.key(OAK)], 1))
        self.assertFalse(self.preview(CARPET)["primary"]["enabled"])
        self.doc.mine = set(self.ids(OAK))
        self.assertTrue(self.preview(OAK, CARPET)["undo"], "nothing has to be borrowed")

    def test_a_type_that_is_free_again(self):
        """The window has said that it stays as it is."""
        self.doc.others = dict.fromkeys(self.ids(CARPET), "ana.reyes")
        self.changed()
        model = self.preview(OAK, CARPET)
        self.doc.others = {}
        self.assertEqual(self.window.apply(model["revision"])["changed"], [{"name": CARPET, "what": "It would change now, too."}])

    def test_a_type_that_somebody_has_taken_since(self):
        """Only the central model knows."""
        self.doc.unheard = dict.fromkeys(self.ids(CARPET), "ana.reyes")
        done = self.done(OAK, CARPET)
        self.assertEqual((done["status"], done["problems"]), ("partial", [{"name": CARPET, "what": "type", "reason": "ana.reyes is editing it."}]))
        self.assertEqual((self.mark(named(self.doc, OAK)), self.mark(named(self.doc, CARPET))), ("WD-01", "CPT-03"))
        self.assertEqual(self.done(CARPET)["status"], "failed")

    def test_a_type_that_is_newer_in_the_central_model(self):
        self.doc.newer = [named(self.doc, OAK).Id]
        done = self.done(OAK)
        self.assertEqual((done["status"], done["undo"]), ("failed", True))
        self.assertIn("Reload the latest", done["problems"][0]["reason"])
        self.assertNotIn("start Type Mark Sync", self.doc.events)

    def test_a_material_that_is_newer_in_the_central_model(self):
        """Its mark can be another one there."""
        self.doc.newer = [named(self.doc, "Oak, white").Id]
        done = self.done(OAK, CARPET)
        self.assertEqual((done["status"], [each["name"] for each in done["written"]]), ("partial", [CARPET]))
        self.assertIn("the material Oak, white", done["problems"][0]["reason"])
        self.assertEqual(self.done(OAK, marks={OAK: "WD-01"})["status"], "success", "a typed one is nobody's")
        self.doc.newer = [self.kind("Laminated glass").Id]
        self.assertIn("the type that its mark comes from", self.done(SKYLIGHT)["problems"][0]["reason"])

    def test_what_an_automatic_mark_goes_by_that_is_newer_in_the_central_model(self):
        """The panels agree here, and in the central model one of them may be something else by now."""
        glass = named(self.doc, "Glass, laminated")
        other = revit.Kind(self.doc, "Glass, tinted", "OST_CurtainWallPanels", parameters=[Parameter("Material", glass)])
        [roof] = [each for each in self.doc.second if each._name == SKYLIGHT]
        first, second = Placed(self.doc, self.kind("Laminated glass"), shape=[glass]), Placed(self.doc, other, shape=[glass])
        roof.CurtainGrids = [revit.grid([first, second])]
        counter = self.doc.first[-1]
        inside = revit.FamilyInstance(self.doc, self.kind(BENCH), shape=[named(self.doc, "Limestone, honed")])
        counter.nested = [inside]
        self.changed()
        for name, relied in ((SKYLIGHT, (other, second, first, roof)), (COUNTER, (counter, inside, self.kind(BENCH), named(self.doc, "Plywood")))):
            for each in relied:
                self.doc.newer = [each.Id]
                done = self.done(name, generic=True)
                self.assertEqual(done["status"], "failed", each._name)
                self.assertRegex(done["problems"][0]["reason"], "^Someone has changed (an element or a type that its mark goes by|the material Plywood) in the central model")
        self.assertEqual(self.done(COUNTER, generic=True, marks={COUNTER: "ST-09"})["status"], "success", "a typed mark goes by nothing")
        self.kind(COUNTER).values = {"ALL_MODEL_TYPE_MARK": ""}
        self.changed()
        [top] = [part["key"] for part in self.type(COUNTER, self.window.init_data(True))["parts"] if part["label"].startswith("Top")]
        self.assertEqual(self.done(COUNTER, generic=True, picks={COUNTER: top})["status"], "success", "who picks one has looked at it")
        self.kind(CARPET).values = {"ALL_MODEL_TYPE_MARK": "CPT-01"}
        self.changed()
        self.doc.newer = [named(self.doc, "Carpet tile").Id]
        self.assertEqual(self.done(CARPET, rename=True)["status"], "success", "only its name changes, to the mark that it has")
        self.doc.newer = [named(self.doc, "Concrete, cast in place").Id]
        self.assertEqual(self.done(OAK)["status"], "success", "the slab under the oak doesn't show")
        self.doc.newer = [named(self.doc, "Concrete, polished").Id]
        self.kind(RAISED).layers = [("Finish1", 0.5, None), ("Finish2", 0.5, named(self.doc, "Bronze, brushed")), ("Structure", 1.5, named(self.doc, "Concrete, polished"))]
        self.changed()
        self.assertEqual(self.done(RAISED)["status"], "failed", "without a material on top, every layer has a say")

    def test_whatever_was_borrowed_counts(self):
        self.doc.newer, self.doc.mine = [self.kind(CARPET).Id], set(self.ids(OAK))
        done = self.done(OAK, CARPET)
        self.assertEqual((done["status"], done["undo"]), ("partial", False), "the carpet was borrowed, and then left alone")
        self.doc.mine, self.doc.newer = set(self.ids(RAISED)), []
        self.doc.mine, self.doc.unheard = set(self.ids(RAISED)), dict.fromkeys(self.ids(WALNUT), "ana.reyes")
        done = self.done(RAISED, WALNUT)
        self.assertEqual((done["status"], done["undo"]), ("partial", True), "nothing was borrowed: the walnut stays with Ana")

    def test_a_project_that_is_not_in_the_central_model_yet(self):
        self.doc.central_path, self.doc.central = "", RuntimeError("There is no central model.")
        self.assertEqual(self.done(OAK)["status"], "success")
        self.doc.IsModelInCloud = True
        self.assertEqual(self.done(CARPET)["status"], "failed", "a cloud project has one")

    def test_revit_does_not_confirm_after_borrowing(self):
        self.doc.refuses_marks = "No."
        with mock.patch.object(self.script.writer.DB.SubTransaction, "RollBack", lambda part: "Pending"):
            done = self.done(OAK)
        self.assertEqual((done["status"], done["undo"]), ("unsure", False))

    def test_the_central_model_does_not_answer(self):
        self.doc.central = RuntimeError("The network is down.")
        done = self.done(OAK, CARPET)
        self.assertEqual((done["status"], len(done["problems"]), self.mark(named(self.doc, OAK))), ("failed", 2, ""))

    def test_somebody_is_synchronizing(self):
        self.doc.locked_for, before = 3, revit.Options.disposed
        self.assertEqual((self.done(OAK)["status"], revit.Options.disposed), ("success", before + 1))
        with mock.patch.object(self.script.writer, "PATIENCE", 0.0):
            self.assertEqual(self.done(CARPET)["status"], "failed")

    def test_a_detached_copy_has_nobody_to_ask(self):
        self.doc.IsDetached, self.doc.central = True, RuntimeError("There is no central model.")
        self.assertTrue(self.preview(OAK)["undo"])
        self.assertEqual(self.done(OAK)["status"], "success")


class ListTests(ToolCase):
    def test_selecting_in_revit(self):
        self.open([self.doc.first[1]])
        for where, many in (("whole", 2), ("view", 2), ("selection", 1)):
            self.assertEqual((self.window.select(self.key(OAK), where), len(self.ui.Selection.keys)), ({"selected": many}, many))
        self.assertEqual(self.window.select(self.key(CARPET), "view"), {"selected": 1})

    def test_what_is_remembered(self):
        self.assertTrue(self.init["placed_only"])
        self.window.remember(False)
        self.assertFalse(self.window.init_data()["placed_only"])

    def export(self, model, *names, path=None, **more):
        """[(rows, facts, title, author)] of what was asked of the workbook, and what the window answered."""
        made, asked = types.ModuleType("bimxbert_typemark_export"), []
        made.workbook = lambda *given: asked.append(given) or b"workbook"
        self.script.forms.save_file = lambda **given: self.saving.append(given) or path
        self.saving = []
        with mock.patch.dict("sys.modules", {"bimxbert_typemark_export": made}):
            return asked, self.window.export(model["revision"], [self.key(name) for name in names], [["Search", "oak"]], **more)

    def test_the_excel_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder, "marks.xlsx"))
            model = self.preview(CARPET, rename=True)
            asked, answer = self.export(model, OAK, CARPET, STONE, POLISHED, path=path)
            self.assertEqual((answer, Path(path).read_bytes()), ({"file": "marks.xlsx", "types": 4}, b"workbook"))
        [(rows, facts, title, author, _)] = asked
        self.assertEqual((facts, title, author), ([("Project", "Harbor Library"), ("Search", "oak")], "Type Mark Sync", self.script.__author__))
        self.assertEqual([(row["name"], row["mark"], row["new_mark"], row["new_name"], row["checked"], row["placed"], row["material_mark"], row["status"]) for row in rows], [
            (OAK, "", "WD-01", "", False, 2, "WD-01", "No Type Mark yet"), (CARPET, "CPT-03", "CPT-01", "CPT-01 Carpet tile", True, 2, "CPT-01", "Mismatch"),
            (STONE, "ST-01", "", "", False, 2, "ST-01", "In sync"), (POLISHED, "", "", "", False, 1, "", "Needs a decision")])

    def test_the_excel_file_has_what_is_checked_and_what_will_be_written(self):
        """A type that somebody else has is checked all the same, and a name that can't be had isn't its new one."""
        self.doc.IsWorkshared, self.doc.others = True, {self.kind(CARPET).Id.Value: "ana.reyes"}
        self.changed()
        self.preview(CARPET, WALNUT, rename=True)
        rows = self.window.plan.sheet([self.key(name) for name in (CARPET, WALNUT, OAK)])
        self.assertEqual([(row["checked"], row["new_mark"], row["new_name"]) for row in rows], [(True, "", ""), (True, "WD-02", ""), (False, "WD-01", "")])
        self.assertIn("Another type already uses the name", rows[1]["notes"])

    def test_a_note_is_in_the_file_once(self):
        self.kind(CARPET).locked = True
        self.changed()
        self.preview(CARPET)
        [row] = self.window.plan.sheet([self.key(CARPET), "12345"])
        self.assertEqual(row["notes"].count("read-only"), 1)

    def test_an_export_that_is_canceled_or_cannot_be_written(self):
        model = self.preview()
        self.assertIsNone(self.export(model, OAK)[1])
        self.assertEqual(self.saving[0]["default_name"], "Type Mark Sync - Harbor Library.xlsx")
        self.doc.Title = "24017.01: Harbor / Library"
        self.export(model, OAK)
        self.assertEqual(self.saving[0]["default_name"], "Type Mark Sync - 24017.01- Harbor - Library.xlsx")
        with tempfile.TemporaryDirectory() as folder, self.assertRaisesRegex(ValueError, "can't be written"):
            self.export(model, OAK, path=folder)
        self.preview(OAK)
        with self.assertRaisesRegex(ValueError, "list has changed"):
            self.export(model, OAK)

    def test_an_excel_file_that_is_there_already(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "marks.xlsx")
            path.write_bytes(b"the last one")
            with mock.patch.object(self.script, "File", types.SimpleNamespace(Replace=mock.Mock(side_effect=IOError("The disk is full.")))):
                with self.assertRaisesRegex(ValueError, "can't be written"):
                    self.export(self.preview(), OAK, path=str(path))
            self.assertEqual(path.read_bytes(), b"the last one")
            [left] = [each for each in Path(folder).iterdir() if each != path]
            path.chmod(0o444)               # as if Excel had it open
            with self.assertRaisesRegex(ValueError, "can't be written"):
                self.export(self.preview(), OAK, path=str(path))
            path.chmod(0o666)
            self.assertEqual(len(list(Path(folder).iterdir())), 2, "it looks before it writes")
            Path(folder, "marks.xlsx.new").write_bytes(b"somebody's")
            self.export(self.preview(), OAK, path=str(path))
            self.assertEqual((path.read_bytes(), Path(folder, "marks.xlsx.new").read_bytes()), (b"workbook", b"somebody's"))
            self.assertEqual({each.name for each in Path(folder).iterdir()}, {"marks.xlsx", "marks.xlsx.new", left.name}, "nothing else is left")


class LifeTests(ToolCase):
    def test_a_family_has_no_types(self):
        self.doc.IsFamilyDocument, self.script.revit.uidoc = True, self.ui
        self.script.main()
        self.assertEqual(len(self.alerts), 1)


if __name__ == "__main__":
    unittest.main()
