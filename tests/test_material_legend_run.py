"""Material Legend, end to end on the stand-in Revit: reading a project, the window's calls, the run, and what it marks as its own.
What only Revit can answer is in the live list at the end of the tool's guide."""

from __future__ import annotations

import types
import unittest
from unittest import mock

from tests.support import revit_legends as revit
from tests.support.material_legend import Ui, loaded
from tests.support.revit_legends import XYZ, named
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")
PAINT, INK, STONE, OAK, FELT = "PT-1_White", "PT-2_Ink", "ST-1_Limestone", "WD-1_White Oak", "FB-1_Felt"


class ToolCase(unittest.TestCase):
    active, metric = "Level 1", False

    def setUp(self):
        self.doc, self.alerts = revit.project(self.metric), []
        self.doc.ActiveView = named(self.doc, self.active)
        context = loaded(PROFILE, self.doc, self.alerts)
        self.script = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.ui = Ui(self.doc, self.script.OperationCanceledException, [(3.0, 7.0, 0.0)])
        self.window = self.script.MaterialLegendWindow(self.doc, self.ui)
        self.init = self.window.init_data()
        self.state = self.init["state"]

    def id_of(self, name):
        return named(self.doc, name).Id.Value

    def rows(self, *names, **labels):
        """Rows for these materials, with the label that each starts with unless ``labels`` has another by its mark."""
        first = {each["id"]: each["first_label"] for each in self.init["materials"]}
        return [{"material_id": self.id_of(name), "label": labels.get(name.split("_")[0].replace("-", ""), first[self.id_of(name)])} for name in names]

    def preview(self, *names, state=None, **labels):
        self.state = dict(self.state, **(state or {}))
        if names:
            self.state["rows"] = self.rows(*names, **labels)
        if self.state["anchor"]:
            self.window.placed[self.state["target"]] = self.state["anchor"]
        return self.window.preview(self.state)

    def apply(self, *names, **how):
        """The result. After a success the test goes on from the state that the window gives, as the page does."""
        result = self.window.apply(self.preview(*names, **how)["revision"])
        if result.get("done", {}).get("status") == "success":
            self.state = result["done"]["state"]
        return result

    def draw(self, *names, **how):
        done = self.apply(*names or (PAINT, STONE, OAK), **how)["done"]
        self.assertEqual((done["status"], done["warnings"]), ("success", []))
        return self.doc.GetElement(revit.ElementId(done["view"]))

    def changed(self):
        """Revit says that the project has changed."""
        self.window.project_changed(None, types.SimpleNamespace(GetDocument=lambda: self.doc))

    def in_view(self, view, kind):
        return [each for each in self.doc.all() if isinstance(each, kind) and each.OwnerViewId == view.Id]

    def swatches(self, view):
        return sorted(self.in_view(view, revit.FilledRegion), key=lambda each: -each.loops[0][0][0].Y)

    def labels(self, view):
        return [note.Text.strip() for note in sorted(self.in_view(view, revit.TextNote), key=lambda each: -each.Coord.Y)]

    def types(self):
        return {each._name: each for each in self.doc.all() if isinstance(each, revit.FilledRegionType)}

    def actions(self, model):
        return [(row["label"], row["pill"]["text"]) for row in model["rows"]]


class ReadTests(ToolCase):
    def test_what_the_window_starts_with(self):
        init = self.init
        materials = {each["name"]: each for each in init["materials"]}
        self.assertEqual(len(materials), 10)
        self.assertEqual([each["name"] for each in init["materials"] if not each["in_use"]], ["CN-1_Concrete", "MT-1_Bronze"])
        self.assertEqual(materials[PAINT]["first_label"], "PT-1 Eggshell, warm white")
        self.assertEqual(materials[FELT]["first_label"], "FB-1 Felt")
        self.assertEqual(materials["Möbelplatte"]["first_label"], "Möbelplatte")
        self.assertEqual([(each["name"], each["kind"], each["has_legend"]) for each in init["views"]],
                         [("Door types", "legend", False), ("Finish notes", "drafting", False)])
        self.assertEqual((init["state"]["target"], init["state"]["new_name"], init["can_make_legend"], init["metric"]), ("new", "Finish Legend", True, False))
        self.assertEqual([style["name"] for style in init["line_styles"]], ["Medium Lines", "Thin Lines"])
        self.assertIn("Level 1", init["scopes"][0]["label"])

    def test_the_materials_in_the_view_it_was_started_from(self):
        found = self.window.scope_materials("view")
        self.assertEqual(sorted(found["ids"]), sorted(self.id_of(name) for name in (PAINT, STONE, FELT)))
        self.assertFalse(self.window.scope_materials("sheet")["ok"])
        self.doc.ActiveView = named(self.doc, "Door types")
        self.assertEqual(self.window.scope_materials("view"), found, "placing a legend opens another view")

    def test_the_materials_on_a_sheet_and_a_view_that_cannot_be_read(self):
        self.doc.ActiveView = self.doc.sheet
        window = self.script.MaterialLegendWindow(self.doc, self.ui)
        self.assertEqual(window.init_data()["scopes"][0]["key"], "sheet")
        self.assertEqual(len(window.scope_materials("sheet")["ids"]), 7)
        named(self.doc, "Section 1").breaks = True
        found = window.scope_materials("sheet")
        self.assertEqual(len(found["ids"]), 3)
        self.assertIn("Section 1", found["desc"])

    def test_a_pattern_that_cannot_be_read_costs_the_others_nothing(self):
        named(self.doc, "Sand").breaks = True
        self.changed()
        model = self.preview(PAINT, STONE, "TZ-1_Terrazzo")
        self.assertIn("error", model["patterns"][str(self.id_of("Sand"))])
        self.assertEqual(model["patterns"][str(self.id_of("12\" x 24\" tile"))]["target"], "model")
        self.assertTrue(model["primary"]["enabled"])

    def test_the_window_stays_with_its_project(self):
        model = self.preview(PAINT)
        with mock.patch.object(self.script.revit, "doc", None):
            self.assertRaisesRegex(ValueError, "Another project is active", self.window.preview, self.state)
        self.doc.IsReadOnly = True
        self.assertRaisesRegex(ValueError, "busy", self.window.apply, model["revision"])
        self.doc.IsReadOnly, self.doc.IsModifiable = False, True
        self.assertRaisesRegex(ValueError, "busy", self.window.apply, model["revision"])
        self.doc.IsValidObject = False
        self.assertRaisesRegex(ValueError, "closed", self.window.init_data)


    def test_a_material_without_a_pattern_or_a_color(self):
        oak = named(self.doc, OAK)
        oak.look((None, None), (named(self.doc, "Sand"), None))
        self.changed()
        snapshot = self.window._project()
        self.assertEqual((snapshot["materials"][oak.Id.Value]["fg"], snapshot["materials"][oak.Id.Value]["bg"]["color"]), ({"pattern_id": None, "color": ""}, ""))
        view = self.draw(OAK)
        self.assertEqual(self.types()["Legend_WD-1 White oak, rift cut"].BackgroundPatternColor.numbers, (0, 0, 0), "a color that Revit doesn't give stays as it was")
        self.assertEqual(self.actions(self.preview()), [("WD-1 White oak, rift cut", "Unchanged")])
        self.assertEqual(len(self.swatches(view)), 1)

    def test_which_materials_are_in_use(self):
        kind = named(self.doc, "Partition")
        with mock.patch.object(kind, "GetCompoundStructure", mock.Mock(wraps=kind.GetCompoundStructure), create=True) as asked:
            revit.Wall(self.doc, kind)
            revit.Placed(self.doc, revit.ElementType(self.doc, "In-place ceiling"), "OST_Ceilings")
            self.changed()
            self.assertEqual(len([each for each in self.window.init_data()["materials"] if each["in_use"]]), 8)
            self.assertEqual(asked.call_count, 1, "every type is read once")

    def test_where_it_can_be_started_from(self):
        for name, scopes in (("Section 1", 1), ("Finish Legend", 1), ("Door types", 0), ("Finish notes", 0), ("Working plans", 0)):
            self.doc.ActiveView = named(self.doc, name)
            self.assertEqual(len(self.script.MaterialLegendWindow(self.doc, self.ui).init_data()["scopes"]), scopes, name)
        window = self.script.MaterialLegendWindow(self.doc, self.ui)
        window.started_from = named(self.doc, "Section 1")
        window.started_from.IsValidObject = False
        self.assertEqual(window.init_data()["scopes"], [], "it has been deleted since")

    def test_templates_are_no_views_to_draw_in(self):
        revit.View(self.doc, "Legend template", "Legend", template=True)
        self.changed()
        self.assertNotIn("Legend template", [view["name"] for view in self.window.init_data()["views"]])

    def test_a_project_whose_types_all_mask(self):
        self.types()["Diagonal Up"].__dict__["_IsMasking"] = True
        self.changed()
        self.draw(OAK)
        self.assertFalse(self.types()["Legend_WD-1 White oak, rift cut"].IsMasking)


class NewViewTests(ToolCase):
    def test_a_new_drafting_view(self):
        view = self.draw()
        self.assertEqual((view.Name, view.ViewType, view.Scale), ("Finish Legend", "DraftingView", 48))
        self.assertEqual(self.labels(view), ["PT-1 Eggshell, warm white", "ST-1 Honed limestone", "WD-1 White oak, rift cut"])
        corners = [region.loops[0][0][0] for region in self.swatches(view)]
        self.assertEqual([(round(each.X, 6), round(each.Y, 6)) for each in corners], [(0, 0), (0, -2), (0, -4)], "3/8 and 1/8 of an inch at 1:48 are 2 feet")
        self.assertEqual(self.ui.opened, ["Finish Legend"])
        self.assertEqual([event for event in self.doc.events if event.startswith(("start", "commit"))], ["start Material Legend", "commit Material Legend"])

    def test_a_new_view_says_what_comes_next(self):
        done = self.apply(PAINT)["done"]
        self.assertEqual(done["next"], "Revit shows the view now. Next: drag it from the Project Browser onto a sheet.")
        self.assertNotIn("next", self.apply(PAINT, STONE)["done"], "the view is there, and likely on its sheet")
        done = self.apply(PAINT, state={"target": "new_legend", "new_name": "Other"})["done"]
        self.assertTrue(done["next"].endswith("onto as many sheets as you like."))

    def test_the_types_look_like_their_materials(self):
        self.draw()
        tile, stone = self.types()["Legend_ST-1 Honed limestone"], named(self.doc, STONE)
        self.assertEqual((tile.ForegroundPatternId, tile.BackgroundPatternId), (stone.SurfaceForegroundPatternId, stone.SurfaceBackgroundPatternId))
        self.assertEqual((tile.ForegroundPatternColor.Red, tile.BackgroundPatternColor.Blue, tile.LineWeight, tile.IsMasking), (120, 196, 1, False))
        self.assertEqual(tile.values["ALL_MODEL_DESCRIPTION"], "ST-1 Honed limestone")
        self.assertIn("Diagonal Up", self.types())
        self.assertEqual(self.types()["Diagonal Up"].written, [], "the type that new ones are copied from stays as it is")

    def test_a_new_legend_is_an_emptied_copy(self):
        def grouped(doc, view):
            group, note = revit.Group(doc, "Group"), revit.TextNote(doc, view.Id, XYZ(), "In a group", doc.default_text.Id)
            group.OwnerViewId, note.GroupId, group.attached = view.Id, group.Id, [note]
        self.doc.copies_bring = [
            lambda doc, view: setattr(revit.TextNote(doc, view.Id, XYZ(), "Copied", doc.default_text.Id), "Pinned", True),
            lambda doc, view: setattr(revit.Element(doc, "Component", "OST_LegendComponents"), "OwnerViewId", view.Id),
            lambda doc, view: setattr(revit.Element(doc, "Sketch plane"), "OwnerViewId", view.Id), grouped]
        view = self.draw(state={"target": "new_legend"})
        self.assertEqual((view.Name, view.ViewType), ("Finish Legend", "Legend"))
        self.assertNotIn("Copied", self.labels(view))
        left = [each._name for each in self.doc.all() if getattr(each, "OwnerViewId", None) == view.Id and isinstance(each, revit.Element)]
        self.assertFalse({"Component", "Group"} & set(left))
        self.assertNotIn("In a group", self.labels(view))
        self.assertIn("Sketch plane", left, "only what is drawn goes")

    def test_a_view_that_keeps_its_scale_gets_a_legend_of_the_same_size_on_the_sheet(self):
        self.doc.keeps_scale = True
        view = self.draw(PAINT, OAK)
        self.assertEqual(view.Scale, 96)
        self.assertAlmostEqual(self.swatches(view)[1].loops[0][0][0].Y, -4.0)
        self.assertEqual([pill for _, pill in self.actions(self.preview())], ["Unchanged", "Unchanged"], "the record has the scale that it was drawn at")

    def test_a_project_without_a_legend_to_copy(self):
        named(self.doc, "Door types").can_copy = False
        self.changed()
        model = self.preview(PAINT, state={"target": "new_legend"})
        self.assertFalse(model["primary"]["enabled"])
        self.assertEqual(model["errors"][0]["field"], "target")

    def test_a_metric_project(self):
        self.metric = True
        self.setUp()
        view = self.draw(PAINT, OAK)
        self.assertEqual(view.Scale, 50)
        self.assertAlmostEqual(self.swatches(view)[1].loops[0][0][0].Y, -13 * 50 / 304.8)


class PlaceTests(ToolCase):
    active = "Finish notes"

    def test_a_legend_in_a_view_that_is_there(self):
        self.assertEqual(self.state["target"], self.id_of("Finish notes"))
        model = self.preview(PAINT, OAK)
        self.assertTrue(model["needs_placement"])
        self.assertRaisesRegex(ValueError, "preview has changed", self.window.apply, model["revision"])
        anchor = self.window.place(self.state["target"])["anchor"]
        self.assertEqual(anchor, [3.0, 7.0, 0.0])
        self.assertIsNone(self.window.place(self.state["target"])["anchor"], "Escape")
        view = self.draw(PAINT, OAK, state={"anchor": anchor})
        first = self.swatches(view)[0].loops[0][0][0]
        self.assertEqual((view.Name, first.X, first.Y), ("Finish notes", 3.0, 7.0))
        self.assertEqual((self.ui.opened, self.ui.painted), ([], 1))

    def test_a_place_counts_in_its_own_view(self):
        view = self.draw(PAINT, OAK, state={"anchor": self.window.place(self.state["target"])["anchor"]})
        self.ui.points = [(50.0, 50.0, 0.0)]
        anchor = self.window.place(self.id_of("Door types"))["anchor"]
        model = self.window.preview(dict(self.state, target=view.Id.Value, anchor=anchor))
        self.assertEqual((model["anchor"], {pill for _, pill in self.actions(model)}), ([3.0, 7.0, 0.0], {"Unchanged"}))

    def test_placing_opens_the_view(self):
        self.window.place(self.id_of("Door types"))
        self.assertEqual(self.ui.opened, ["Door types"])
        self.ui.points = [self.script.InvalidOperationException("no work plane")]
        self.assertRaisesRegex(ValueError, "can't pick a point in Door types", self.window.place, self.id_of("Door types"))
        self.assertRaisesRegex(ValueError, "no longer", self.window.place, self.id_of("Level 1"))


class UpdateTests(ToolCase):
    active = "Finish notes"

    def setUp(self):
        super().setUp()
        self.view = self.draw(PAINT, STONE, OAK, state={"anchor": [3.0, 7.0, 0.0]})
        self.before = [region.Id for region in self.swatches(self.view)]

    def test_a_view_that_does_not_open_and_a_project_that_cannot_be_read_again(self):
        """The legend is drawn, whatever comes after."""
        with mock.patch.object(self.ui, "RefreshActiveView", mock.Mock(side_effect=revit.Refusal("Not now."))),                 mock.patch.object(self.script.plans, "views_payload", mock.Mock(side_effect=revit.Refusal("Not now."))):
            done = self.apply(PAINT, STONE, OAK, INK)["done"]
        self.assertEqual((done["status"], done["views"], done["state"]["target"]), ("success", None, self.view.Id.Value))

    def test_a_changed_row_says_what_changes(self):
        why = lambda model: [row["why"] for row in model["rows"]]
        thin, medium = [style.Id.Value for style in self.doc.styles]
        sizes = dict(self.state["sizes"], box_w="1 1/2")
        self.assertEqual(why(self.preview(state={"line_weight": 4}))[0], ["New line weight for the hatch."])
        self.assertEqual(why(self.preview(state={"line_weight": 1, "line_style_id": medium}))[0], ["New border."])
        self.assertEqual(why(self.preview(state={"line_style_id": thin, "sizes": sizes}))[0], ["New size, so it is drawn again."])
        self.state = dict(self.state, sizes=dict(sizes, box_w="3/4"))
        self.assertEqual(why(self.preview(PAINT, STONE, OAK, PT1="Milk"))[0], ["New label."])
        self.assertEqual(why(self.preview(PAINT, STONE, OAK, PT1=""))[0], ["Its label is removed."])
        model = self.preview(PAINT, STONE, OAK)
        self.assertEqual((why(model), model["rows"][0]["notes"]), ([[], [], []], []))

    def test_nothing_to_do(self):
        model = self.preview()
        self.assertEqual({pill for _, pill in self.actions(model)}, {"Unchanged"})
        self.assertFalse(model["primary"]["enabled"])

    def test_a_row_more_one_less_and_another_order(self):
        model = self.preview(OAK, PAINT, INK)
        self.assertEqual([pill for _, pill in self.actions(model)], ["Changed", "Changed", "New", "Will be removed"])
        self.window.apply(model["revision"])
        self.assertEqual(self.labels(self.view), ["WD-1 White oak, rift cut", "PT-1 Eggshell, warm white", "PT-2 Matte, ink blue"])
        after = [region.Id for region in self.swatches(self.view)]
        self.assertEqual(after[:2], [self.before[2], self.before[0]], "what is there is moved, not drawn again")
        self.assertIn("Legend_ST-1 Honed limestone", self.types(), "its type may be in use elsewhere")

    def test_a_row_that_isnt_chosen_can_stay(self):
        self.draw(PAINT, OAK, state={"remove_orphans": False})
        self.assertEqual(len(self.swatches(self.view)), 3)
        self.assertEqual(self.labels(self.view)[-1], "ST-1 Honed limestone")

    def test_another_label_renames_its_type(self):
        self.draw(PAINT, STONE, OAK, PT1="PT-1 Milk")
        self.assertEqual(self.labels(self.view)[0], "PT-1 Milk")
        self.assertIn("Legend_PT-1 Milk", self.types())
        self.assertNotIn("Legend_PT-1 Eggshell, warm white", self.types())
        self.assertEqual([region.Id for region in self.swatches(self.view)], self.before)
        self.draw(PAINT, STONE, OAK, PT1="ST-1 Honed limestone", ST1="PT-1 Milk")
        self.assertEqual(self.labels(self.view)[:2], ["ST-1 Honed limestone", "PT-1 Milk"], "names can swap")

    def test_a_row_without_a_label(self):
        self.draw(PAINT, STONE, OAK, ST1="")
        self.assertEqual(len(self.labels(self.view)), 2)
        self.draw(PAINT, STONE, OAK, ST1="Stone")
        self.assertEqual(self.labels(self.view), ["PT-1 Eggshell, warm white", "Stone", "WD-1 White oak, rift cut"])

    def test_another_size_draws_the_swatches_again(self):
        self.draw(PAINT, STONE, OAK, state={"sizes": dict(self.state["sizes"], box_w="1 1/2")})
        regions = self.swatches(self.view)
        self.assertEqual(len(regions), 3)
        self.assertFalse(set(region.Id for region in regions) & set(self.before))
        self.assertAlmostEqual(regions[0].loops[0][1][0].X, 3.0 + 1.5)

    def test_a_material_that_looks_different_now(self):
        named(self.doc, OAK).look((None, (0, 0, 0)), (named(self.doc, "<Solid fill>"), (120, 78, 48)))
        self.changed()
        model = self.preview()
        self.assertEqual([pill for _, pill in self.actions(model)], ["Unchanged", "Unchanged", "Changed"])
        for region_type in self.types().values():
            region_type.written = []
        self.assertEqual(self.window.apply(model["revision"])["done"]["status"], "success")
        oak = self.types()["Legend_WD-1 White oak, rift cut"]
        self.assertEqual((oak.ForegroundPatternId, oak.BackgroundPatternColor.Red), (revit.NONE, 120))
        self.assertEqual([name for name, each in self.types().items() if each.written], ["Legend_WD-1 White oak, rift cut"], "nobody is kept from editing the others")
        self.assertEqual([region.Id for region in self.swatches(self.view)], self.before)

    def test_a_legend_that_was_dragged_is_followed(self):
        way = XYZ(10, -4)
        for each in self.in_view(self.view, (revit.FilledRegion, revit.TextNote)):
            each.move(way)
        self.changed()
        model = self.preview(PAINT, STONE, OAK, INK)
        self.assertTrue(model["followed_move"])
        self.assertEqual([pill for _, pill in self.actions(model)], ["Unchanged"] * 3 + ["New"])
        self.window.apply(model["revision"])
        corners = [region.loops[0][0][0] for region in self.swatches(self.view)]
        self.assertEqual([(round(each.X, 6), round(each.Y, 6)) for each in corners], [(13.0, 3.0 - 0.5 * index) for index in range(4)])
        self.assertEqual([pill for _, pill in self.actions(self.preview())], ["Unchanged"] * 4)

    def test_one_row_that_was_dragged_goes_back(self):
        self.swatches(self.view)[1].move(XYZ(4, 0))
        self.changed()
        model = self.preview()
        self.assertEqual([pill for _, pill in self.actions(model)], ["Unchanged", "Moved", "Unchanged"])
        self.assertEqual(model["rows"][1]["notes"], ["It was moved in Revit, and goes back in line."])
        self.window.apply(model["revision"])
        self.assertAlmostEqual(self.swatches(self.view)[1].loops[0][0][0].X, 3.0)

    def test_swatches_that_were_dragged_without_their_labels_go_back(self):
        """One row up, every label would stand beside another material's swatch."""
        for region in self.swatches(self.view):
            region.move(XYZ(0, 0.5))
        self.changed()
        model = self.preview()
        self.assertEqual((model["followed_move"], {pill for _, pill in self.actions(model)}), (False, {"Moved"}))
        self.window.apply(model["revision"])
        self.assertAlmostEqual(self.swatches(self.view)[0].loops[0][0][0].Y, 7.0)

    def test_a_label_that_was_dragged_goes_back(self):
        for way in (XYZ(0.2, 0), XYZ(0, 0.2)):
            note = self.in_view(self.view, revit.TextNote)[1]
            place = note.Coord
            note.move(way)
            self.changed()
            self.assertEqual([pill for _, pill in self.actions(self.preview())], ["Unchanged", "Moved", "Unchanged"])
            self.draw()
            self.assertLess(note.Coord.DistanceTo(place), 1e-9)

    def test_a_swatch_a_hair_out_of_place_stops_nothing(self):
        self.swatches(self.view)[1].move(XYZ(0.0009, 0))
        self.changed()
        self.assertEqual({pill for _, pill in self.actions(self.preview())}, {"Unchanged"})
        self.draw(PAINT, STONE, OAK, INK)

    def test_a_swatch_without_an_outline(self):
        self.swatches(self.view)[0].loops = []
        self.changed()
        self.assertIn("Moved", [pill for _, pill in self.actions(self.preview())])

    def test_the_border_and_the_weight_of_the_lines(self):
        thin, medium = [style.Id for style in self.doc.styles]
        self.assertEqual({region.border for region in self.swatches(self.view)}, {thin})
        self.draw(PAINT, STONE, OAK, state={"line_style_id": medium.Value, "line_weight": 4})
        self.assertEqual([(region.Id, region.border) for region in self.swatches(self.view)], [(key, medium) for key in self.before])
        self.assertEqual({each.LineWeight for name, each in self.types().items() if name.startswith("Legend_")}, {4})
        self.doc.styles = []
        self.changed()
        self.draw(PAINT, STONE, OAK, INK, state={"line_style_id": None})
        self.assertIsNone(self.swatches(self.view)[3].border, "a project that offers no line styles")

    def test_a_kept_row_whose_swatch_was_deleted(self):
        [gone] = [region for region in self.swatches(self.view) if region.Id == self.before[1]]
        self.doc.elements.pop(gone.Id.Value)
        self.changed()
        self.draw(PAINT, OAK, state={"remove_orphans": False})
        self.assertEqual(self.swatches(self.view)[2].kind, gone.kind, "drawn again with the type that it had")

    def test_a_dimension_on_a_swatch(self):
        """Revit deletes it along with the swatch, so the report says so."""
        for region in self.swatches(self.view)[:2]:
            region.attached = [revit.Dimension(self.doc, "Dimension")]
            region.attached[0].OwnerViewId = self.view.Id
        done = self.apply(PAINT, STONE, OAK, state={"sizes": dict(self.state["sizes"], box_w="1 1/2")})["done"]
        self.assertEqual((done["status"], done["warnings"]), ("success", ["2 dimensions went with the swatches that they were on."]),
                         "the tool says this, not Revit")

    def test_a_label_that_was_edited_in_revit_is_kept(self):
        note = [each for each in self.in_view(self.view, revit.TextNote) if each.Text.startswith("ST-1")][0]
        note._text = "ST-1 Honed\rlimestone, sealed"
        self.changed()
        rows = self.window.target_defaults(self.view.Id.Value)["rows"]
        self.assertEqual(rows[1]["label"], "ST-1 Honed limestone, sealed")
        model = self.preview(state={"rows": rows + self.rows(INK)})
        self.assertEqual(self.window.apply(model["revision"])["done"]["status"], "success")
        self.assertEqual(note.Text, "ST-1 Honed\rlimestone, sealed\r", "and nobody touches its line break")
        self.assertIn("Legend_ST-1 Honed limestone, sealed", self.types())

    def test_what_somebody_has_deleted_is_drawn_again(self):
        gone, note = self.swatches(self.view)[0], [each for each in self.in_view(self.view, revit.TextNote) if each.Text.startswith("WD-1")][0]
        for each in (gone, note):
            self.doc.elements.pop(each.Id.Value)
        self.changed()
        model = self.preview()
        self.assertEqual([pill for _, pill in self.actions(model)], ["Changed", "Unchanged", "Changed"])
        self.window.apply(model["revision"])
        self.assertEqual((len(self.swatches(self.view)), len(self.labels(self.view))), (3, 3))

    def test_a_swatch_with_another_type_gets_its_own_back(self):
        self.swatches(self.view)[2].kind = self.types()["Diagonal Up"].Id
        self.changed()
        model = self.preview()
        self.assertEqual([pill for _, pill in self.actions(model)], ["Unchanged", "Unchanged", "Changed"])
        self.assertEqual(model["rows"][2]["notes"], ["It has another type in Revit, and gets its own back."])
        self.window.apply(model["revision"])
        self.assertEqual(self.swatches(self.view)[2].kind, self.types()["Legend_WD-1 White oak, rift cut"].Id)

    def test_two_types_for_one_material(self):
        """Two users can have made one each before they synchronized."""
        paint = self.types()["Legend_PT-1 Eggshell, warm white"]
        self.doc.IsModifiable = True
        other = paint.Duplicate("Legend_PT-1 Eggshell, warm white 1")
        self.script.reader.stamps.write(other, "type", named(self.doc, PAINT))
        self.doc.IsModifiable = False
        self.swatches(self.view)[0].kind = other.Id
        self.changed()
        self.assertEqual([pill for _, pill in self.actions(self.preview())], ["Changed", "Unchanged", "Unchanged"])
        self.draw()
        self.assertEqual(self.swatches(self.view)[0].kind, paint.Id)
        self.assertEqual({pill for _, pill in self.actions(self.preview())}, {"Unchanged"})

    def test_ids_that_have_changed_since(self):
        """As they can when a workshared project is synchronized. Another legend with the same materials isn't taken for this one."""
        self.draw(PAINT, STONE, OAK, state={"target": "new", "new_name": "Another"})
        self.state["target"] = self.view.Id.Value
        for region in self.swatches(self.view):
            self.doc.elements.pop(region.Id.Value)
            region.Id = self.doc.add(region)
        self.assertEqual({pill for _, pill in self.actions(self.preview())}, {"Unchanged"})

    def test_a_material_that_is_gone(self):
        self.doc.elements.pop(self.id_of(STONE))
        self.changed()
        self.state["rows"] = self.window.target_defaults(self.view.Id.Value)["rows"]
        model = self.preview()
        self.assertEqual(self.actions(model)[-1][1], "Will be removed")
        self.window.apply(model["revision"])
        self.assertEqual((len(self.swatches(self.view)), len(self.labels(self.view))), (2, 2))

    def test_what_others_have_made_is_left_alone(self):
        """A type that was duplicated, a row that was copied, and a note."""
        paint = self.types()["Legend_PT-1 Eggshell, warm white"]
        self.doc.IsModifiable = True
        mine = paint.Duplicate("My paint")
        self.doc.IsModifiable = False
        region = revit.FilledRegion(self.doc, mine.Id, self.view.Id, [[(XYZ(0, 0), XYZ(1, 0))]])
        region.stored = dict(self.swatches(self.view)[0].stored)
        note = revit.TextNote(self.doc, self.view.Id, XYZ(0, 9), "By hand", self.doc.default_text.Id)
        self.draw(OAK)
        self.assertEqual([each.Id for each in self.in_view(self.view, revit.FilledRegion) if each.Id not in self.before], [region.Id])
        self.assertIn("By hand", self.labels(self.view))
        self.assertIs(self.doc.GetElement(note.Id), note)
        self.assertIn("My paint", self.types())
        self.assertEqual(self.types()["My paint"].written, paint.written)

    def test_a_view_that_was_copied_with_its_legend_has_none(self):
        copy = revit.View(self.doc, "Finish notes copy", "DraftingView", 12)
        copy.stored = dict(self.view.stored)
        copies = []
        for each in self.in_view(self.view, (revit.FilledRegion, revit.TextNote)):
            made = revit.FilledRegion(self.doc, each.kind, copy.Id, each.loops) if isinstance(each, revit.FilledRegion) else revit.TextNote(
                self.doc, copy.Id, each.Coord, each._text, each.kind)
            made.stored = dict(each.stored)
            copies.append(made.Id)
        self.changed()
        self.assertEqual([view["has_legend"] for view in self.window.init_data()["views"]], [False, True, False])
        self.draw(PAINT, state={"target": copy.Id.Value, "anchor": [0.0, 0.0, 0.0]})
        self.assertTrue(all(self.doc.GetElement(key) for key in copies), "they are nobody's, so they stay")

    def test_a_type_that_was_copied_is_not_taken_for_the_first(self):
        paint = self.types()["Legend_PT-1 Eggshell, warm white"]
        self.doc.IsModifiable = True
        mine = paint.Duplicate("My paint")
        self.doc.IsModifiable = False
        for each in self.in_view(self.view, revit.FilledRegion):
            each.kind = mine.Id if each.kind == paint.Id else each.kind
        self.doc.elements.pop(paint.Id.Value)
        self.changed()
        self.window.apply(self.preview(PAINT, STONE, OAK)["revision"])
        self.assertEqual(mine._name, "My paint")
        self.assertIn("Legend_PT-1 Eggshell, warm white", self.types())

    def test_materials_whose_ids_have_changed(self):
        """Two that were new have changed places when the project was synchronized."""
        stone, felt = named(self.doc, STONE), named(self.doc, FELT)
        one, two = stone.Id, felt.Id
        stone.Id, felt.Id = two, one
        self.doc.elements[two.Value], self.doc.elements[one.Value] = stone, felt
        self.changed()
        self.state["rows"] = self.window.target_defaults(self.view.Id.Value)["rows"]
        self.assertEqual(self.state["rows"][1], {"material_id": two.Value, "label": "ST-1 Honed limestone"})
        self.assertEqual({pill for _, pill in self.actions(self.preview())}, {"Unchanged"})

    def test_a_label_edited_after_the_preview(self):
        """The row changes anyway, so only what is known of it tells that something else would be lost."""
        model = self.preview(state={"sizes": dict(self.state["sizes"], box_w="1 1/2")})
        note = [each for each in self.in_view(self.view, revit.TextNote) if each.Text.startswith("ST-1")][0]
        note._text = "ST-1 Limestone, sealed"
        self.assertEqual(self.window.apply(model["revision"])["changed"], [{"name": "ST-1 Honed limestone", "what": "Its label was edited in Revit."}])
        self.assertEqual(note._text, "ST-1 Limestone, sealed")

    def test_another_text_type_after_the_preview(self):
        model = self.preview(PAINT, STONE, OAK, INK)
        self.doc.default_text = named(self.doc, "1/8\" Arial")
        [found] = self.window.apply(model["revision"])["changed"]
        self.assertEqual(found, {"name": "", "what": "New labels would get the text type 1/8\" Arial now."})

    def test_the_project_is_read_once_for_a_preview(self):
        with mock.patch.object(self.script.reader, "drawn_in", mock.Mock(wraps=self.script.reader.drawn_in)) as asked:
            for _ in range(3):
                self.preview()
            self.assertEqual(asked.call_count, 0)
            self.changed()
            self.preview()
            self.assertEqual(asked.call_count, 1)

    def test_another_legend_that_changes_after_the_preview(self):
        self.draw(PAINT, state={"target": "new", "new_name": "Paints"})
        model = self.preview(PAINT, STONE, PT1="PT-1 Milk", state={"target": self.view.Id.Value})
        other = [each for each in self.doc.all() if isinstance(each, revit.TextNote) and each.OwnerViewId != self.view.Id][0]
        other._text = "PT-1 Cream"
        [found] = self.window.apply(model["revision"])["changed"]
        self.assertIn("PT-1 Cream", found["what"])

    def test_a_kept_row_whose_material_is_gone(self):
        self.doc.elements.pop(self.id_of(STONE))
        self.changed()
        self.state = dict(self.state, rows=self.rows(PAINT, OAK), remove_orphans=False)
        model = self.preview()
        self.assertEqual(self.actions(model)[-1], ("ST-1 Honed limestone", "Kept, unchecked"))
        self.assertEqual(self.window.apply(model["revision"])["done"]["status"], "success")
        self.assertFalse(self.preview()["primary"]["enabled"], "and that is all there is to do")
        self.draw(PAINT, OAK, state={"sizes": dict(self.state["sizes"], box_w="1 1/2")})
        self.assertEqual([region.loops[0][1][0].X for region in self.swatches(self.view)], [4.5] * 3, "it takes the new size, too")
        self.assertEqual(self.labels(self.view)[-1], "ST-1 Honed limestone")

    def test_two_kept_rows_whose_materials_are_gone(self):
        """One swatch was deleted, too, and the other isn't taken for it."""
        for name in (STONE, OAK):
            self.doc.elements.pop(self.id_of(name))
        self.doc.elements.pop(self.before[1].Value)
        self.changed()
        model = self.preview(PAINT, state={"remove_orphans": False})
        self.assertEqual(self.actions(model)[1:], [("WD-1 White oak, rift cut", "Kept, unchecked"), ("ST-1 Honed limestone", "Will be removed")])
        self.window.apply(model["revision"])
        self.assertEqual([region.Id for region in self.swatches(self.view)], [self.before[0], self.before[2]])

    def test_a_kept_row_that_cannot_be_drawn_says_that_it_goes(self):
        for region in self.swatches(self.view)[1:2]:
            self.doc.elements.pop(region.Id.Value)
        self.doc.elements.pop(self.types()["Legend_ST-1 Honed limestone"].Id.Value)
        self.changed()
        model = self.preview(PAINT, OAK, state={"remove_orphans": False})
        self.assertEqual(self.actions(model)[-1], ("ST-1 Honed limestone", "Will be removed"))
        self.window.apply(model["revision"])
        self.assertEqual(len(self.labels(self.view)), 2)

    def test_a_kept_row_whose_label_was_deleted(self):
        [note] = [each for each in self.in_view(self.view, revit.TextNote) if each.Text.startswith("WD-1")]
        middle = note.Coord.Y
        self.doc.elements.pop(note.Id.Value)
        self.changed()
        self.draw(PAINT, STONE, state={"remove_orphans": False})
        [note] = [each for each in self.in_view(self.view, revit.TextNote) if each.Text.startswith("WD-1")]
        self.assertAlmostEqual(note.Coord.Y, middle, msg="in the middle of its swatch again")

    def test_a_kept_row_that_was_dragged_goes_back(self):
        self.state = dict(self.state, rows=self.rows(PAINT, STONE), remove_orphans=False)
        self.swatches(self.view)[2].move(XYZ(3, 0))
        self.changed()
        self.assertTrue(self.preview()["primary"]["enabled"])
        self.draw(PAINT, STONE, PT1="PT-1 Milk")
        self.assertAlmostEqual(self.swatches(self.view)[2].loops[0][0][0].X, 3.0)
        self.assertFalse(self.preview()["primary"]["enabled"])

    def test_a_swatch_whose_type_was_deleted(self):
        self.swatches(self.view)[1].kind = self.types()["Diagonal Up"].Id
        self.doc.elements.pop(self.types()["Legend_ST-1 Honed limestone"].Id.Value)
        self.changed()
        self.assertEqual([pill for _, pill in self.actions(self.preview())], ["Unchanged", "Changed", "Unchanged"])
        self.draw()
        self.assertEqual(self.swatches(self.view)[1].kind, self.types()["Legend_ST-1 Honed limestone"].Id)

    def test_a_label_with_two_spaces(self):
        self.draw(PAINT, STONE, OAK, PT1="PT-1  Milk")
        self.assertEqual({pill for _, pill in self.actions(self.preview())}, {"Unchanged"})

    def test_a_legend_without_materials(self):
        """The button can't run, so the preview doesn't say that rows go."""
        model = self.window.preview(dict(self.state, rows=[]))
        self.assertEqual(({pill for _, pill in self.actions(model)}, any(row["struck"] for row in model["rows"])), ({"Unchanged"}, False))
        self.assertEqual((model["status"]["rest"], model["primary"]["enabled"]), ("To remove this one, delete it in Revit.", False))
        self.assertEqual(self.window.preview(dict(self.state, rows=[], mode="types"))["status"]["lead"], "Check the materials")

    def test_rows_that_only_move(self):
        """The row that stays goes to the end, and the others close the gap."""
        model = self.preview(STONE, OAK, state={"remove_orphans": False})
        self.assertEqual(self.actions(model)[-1][1], "Kept, unchecked")
        self.assertIn("It goes to the end.", model["rows"][-1]["notes"])
        self.assertTrue(model["disclosure"].startswith("Moves 2 rows in Finish notes."), model["disclosure"])
        self.assertEqual(model["status"], {"lead": "2 rows move into place.", "rest": ""})

    def test_why_a_type_changes_without_a_legend(self):
        named(self.doc, OAK).look((None, (0, 0, 0)))
        self.changed()
        rows = {row["name"]: row["why"] for row in self.preview(PAINT, OAK, INK, state={"mode": "types"}, PT1="PT-1 Milk")["rows"]}
        self.assertEqual(rows, {PAINT: ["Its filled-region type gets a new name."], OAK: ["Its color or pattern changed in Revit."], INK: []})

    def test_what_the_run_says(self):
        named(self.doc, OAK).look((None, (0, 0, 0)))
        self.changed()
        self.assertEqual(self.apply(state={"mode": "types"})["done"]["summary"], "1 filled-region type brought up to date")
        self.assertEqual(self.apply(INK, PAINT, PT1="PT-1 Milk")["done"]["summary"], "1 filled-region type made, 1 filled-region type brought up to date")
        self.apply(PAINT, STONE, OAK)
        for each in self.in_view(self.view, (revit.FilledRegion, revit.TextNote)):
            each.move(XYZ(5, 5))
        self.changed()
        self.assertEqual(self.apply(state={"mode": "draw"})["done"]["summary"], "Finish notes: its new place is saved")
        self.assertEqual(self.apply(INK, PAINT, STONE, OAK)["done"]["summary"], "Finish notes: 1 row added, 3 rows moved")

    def test_the_legend_of_another_view_shares_the_types(self):
        view = self.draw(PAINT, state={"target": "new", "new_name": "Paints"})
        self.assertEqual(view.Name, "Paints")
        self.assertEqual(len([name for name in self.types() if name.startswith("Legend_PT-1")]), 1)
        model = self.preview(PAINT, PT1="PT-1 Milk")
        self.assertIn("Finish notes", " ".join(model["rows"][0]["notes"]))

    def test_only_the_types(self):
        done = self.apply(INK, OAK, state={"mode": "types"})["done"]
        self.assertEqual((done["status"], done["view"]), ("success", None))
        self.assertIn("Legend_PT-2 Matte, ink blue", self.types())
        self.assertEqual(len(self.swatches(self.view)), 3)
        self.assertFalse(self.preview()["primary"]["enabled"], "they are up to date")


class RefusalTests(ToolCase):
    active = "Finish notes"

    def nothing_happened(self, work, summary="Nothing was changed"):
        before = self.doc.snapshot()
        done = work()["done"]
        self.assertEqual((done["status"], done["summary"]), ("failed", summary))
        self.assertEqual(self.doc.snapshot().keys(), before.keys())
        self.assertFalse(self.doc.IsModifiable)
        return " ".join(done["warnings"])

    def test_a_swatch_or_a_label_that_comes_out_wrong(self):
        self.state["anchor"] = [0.0, 0.0, 0.0]
        self.doc.swatches_shift = XYZ(0.1, 0)
        self.assertIn("The swatch for PT-1", self.nothing_happened(lambda: self.apply(PAINT)))
        self.doc.swatches_shift, self.doc.notes_come_out = None, "PT-1 Eggshell, warm whit"
        self.assertIn("The label PT-1", self.nothing_happened(lambda: self.apply(PAINT)))

    def test_a_type_that_comes_out_wrong(self):
        self.state["target"] = "new"
        with mock.patch.object(revit.FilledRegionType, "ForegroundPatternId", property(lambda self: revit.NONE, lambda self, value: None)):
            self.assertIn("The filled-region type Legend_ST-1", self.nothing_happened(lambda: self.apply(STONE)))
            self.assertIn("The filled-region type Legend_ST-1", self.nothing_happened(lambda: self.apply(STONE, state={"mode": "types"})))

    def test_a_swatch_that_keeps_another_type(self):
        view = self.draw(PAINT, OAK, state={"anchor": [0.0, 0.0, 0.0]})
        self.swatches(view)[0].kind = self.types()["Diagonal Up"].Id
        self.changed()
        with mock.patch.object(revit.FilledRegion, "ChangeTypeId", lambda self, key: None):
            self.assertIn("The swatch for PT-1", self.nothing_happened(lambda: self.apply(PAINT, OAK)))

    def test_a_label_whose_height_revit_does_not_say(self):
        with mock.patch.object(revit.TextNote, "Height", 0.0):
            view = self.draw(PAINT, state={"target": "new"})
        [note] = self.in_view(view, revit.TextNote)
        self.assertAlmostEqual(note.Coord.Y, -0.375 / 2 / 12 * 48 + 3 / 32 / 12 * 48 / 2)

    def test_a_project_without_text_types(self):
        for kind in [each for each in self.doc.all() if isinstance(each, revit.TextNoteType)]:
            self.doc.elements.pop(kind.Id.Value)
        self.doc.default_text = None
        self.changed()
        self.assertIn("no text type", self.nothing_happened(lambda: self.apply(PAINT, state={"target": "new"})))

    def test_revit_does_not_confirm_that_it_took_everything_back(self):
        self.doc.swatches_shift = XYZ(1, 0)
        with mock.patch.object(self.script.writer.DB.Transaction, "RollBack", lambda self: "Pending"):
            done = self.apply(PAINT, state={"target": "new"})["done"]
        self.doc.IsModifiable = False
        self.assertEqual((done["status"], done["summary"]), ("failed", "The change may be partly there"))

    def test_what_revit_warned_of_is_said_to_be_revits(self):
        self.doc.failures = [("Material Legend", ("Warning", "Lines overlap."))]
        done = self.apply(PAINT, state={"target": "new"})["done"]
        self.assertEqual((done["status"], done["warnings"]), ("success", ["Revit warns: Lines overlap."]))

    def test_revit_refuses(self):
        with mock.patch.object(revit.FilledRegion, "Create", staticmethod(mock.Mock(side_effect=revit.BadArgument("Details can't be drawn in the view.")))):
            self.assertIn("Details can't be drawn", self.nothing_happened(lambda: self.apply(PAINT, state={"target": "new"})))
        self.doc.failures = [("Material Legend", ("Error", "The region is not closed."))]
        self.assertIn("not closed", self.nothing_happened(lambda: self.apply(PAINT, state={"target": "new"})))

    def test_somebody_else_is_editing(self):
        view = self.draw(PAINT, OAK, state={"anchor": [0.0, 0.0, 0.0]})
        self.doc.IsWorkshared, self.doc.borrowed = True, [self.types()["Legend_WD-1 White oak, rift cut"].Id]
        self.assertIn("Someone else is editing the filled-region type Legend_WD-1", self.nothing_happened(lambda: self.apply(PAINT, OAK, WD1="Oak")))
        self.assertIn("filled-region type Legend_WD-1", self.nothing_happened(lambda: self.apply(PAINT, OAK, state={"prefix": "Finish_"})))
        self.state["prefix"] = "Legend_"
        self.assertEqual(self.apply(PAINT, OAK, INK)["done"]["status"], "success", "that type doesn't change")
        self.doc.borrowed, self.doc.newer = [], [self.swatches(view)[1].Id]
        self.changed()
        self.assertEqual(self.preview(PAINT)["errors"][0]["message"], "Finish notes was changed in the central model. Reload Latest, then come back.")
        self.doc.IsDetached = True
        self.changed()
        self.assertEqual(self.preview(PAINT)["errors"], [], "there is no central model to be newer")
        self.doc.newer, self.doc.IsDetached = [], False
        for other in (view, self.swatches(view)[0]):
            self.doc.borrowed = [other.Id]
            self.changed()
            self.assertFalse(self.preview(PAINT)["primary"]["enabled"])
        model = self.preview(PAINT, INK)
        self.assertEqual((model["primary"]["enabled"], model["errors"][0]["message"]), (False, "Someone else is editing Finish notes."))

    def test_a_legend_in_a_group(self):
        view = self.draw(PAINT, OAK, state={"anchor": [0.0, 0.0, 0.0]})
        self.swatches(view)[0].GroupId = view.Id
        self.changed()
        self.assertIn("in a group", self.preview(PAINT, INK)["errors"][0]["message"])
        self.swatches(view)[0].GroupId, self.swatches(view)[0].Pinned = revit.NONE, True
        self.changed()
        self.assertIn("is pinned", self.preview(PAINT, INK)["errors"][0]["message"])

    def test_a_project_that_has_changed_since_the_preview(self):
        self.state["anchor"] = [0.0, 0.0, 0.0]
        model = self.preview(PAINT, OAK)
        named(self.doc, OAK).look((None, (0, 0, 0)))
        before = self.doc.snapshot()
        found = self.window.apply(model["revision"])["changed"]
        self.assertEqual([each["name"] for each in found], ["WD-1 White oak, rift cut"])
        self.assertEqual(self.doc.snapshot().keys(), before.keys())
        self.assertRaisesRegex(ValueError, "preview has changed", self.window.apply, model["revision"])
        self.assertEqual(self.apply(PAINT, OAK)["done"]["status"], "success")

    def test_only_the_last_preview_can_run(self):
        self.state["anchor"] = [0.0, 0.0, 0.0]
        first = self.preview(PAINT)
        self.preview(OAK)
        self.assertRaisesRegex(ValueError, "preview has changed", self.window.apply, first["revision"])


class CommandTests(ToolCase):
    def test_not_in_a_family(self):
        self.script.revit.uidoc = self.ui
        self.script.main()
        self.assertEqual(self.alerts, [])
        self.doc.IsFamilyDocument = True
        self.script.main()
        self.assertEqual(len(self.alerts), 1)


if __name__ == "__main__":
    unittest.main()
