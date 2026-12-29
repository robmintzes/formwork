"""Material Legend's rules and plan, without Revit: sizes, labels, type names, what happens to every row, and the record.

A wrong answer renames somebody's type, writes over a label, or draws a swatch for the wrong material, so the plans are
also carried out on generated legends by a stand-in: after a run the same request says that everything is up to date,
and no rename passes through a name that is taken."""

from __future__ import annotations

import copy
import importlib
import itertools
import json
from pathlib import Path
import random
import re
import sys
import tempfile
import unittest

from formwork_engine.adapters import layout, web_host
from formwork_engine.adapters.material_legend import TOOL
from formwork_engine.adapters.tool_port import render_tool
from tests.support import ironpython
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")
PACKAGE = layout.web_host_package(PROFILE.config.technical)
RULES, PLAN = "bimxbert_legend_rules", "bimxbert_legend_plan"


def generated():
    """The generated modules and the parts of the kit that they import, by where they go on the path."""
    library = layout.web_host_dir(PROFILE.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(PROFILE) + "/"
    wanted = {PACKAGE + "/__init__.py", PACKAGE + "/words.py", RULES + ".py", PLAN + ".py"}
    files = web_host.render(PROFILE).files + render_tool(PROFILE, TOOL).files
    return {file.path[len(prefix):]: file.content for file in files for prefix in (library, folder)
            if file.path.startswith(prefix) and file.path[len(prefix):] in wanted}


FILES = generated()


def write(folder):
    for path, content in FILES.items():
        target = Path(folder, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)


def load():
    names = (PACKAGE, PACKAGE + ".words", RULES, PLAN)
    before = {name: sys.modules.pop(name) for name in names if name in sys.modules}
    with tempfile.TemporaryDirectory(prefix="formwork-legend-") as folder:
        write(folder)
        sys.path.insert(0, folder)
        try:
            return importlib.import_module(RULES), importlib.import_module(PLAN)
        finally:
            sys.path.remove(folder)
            for name in names:
                sys.modules.pop(name, None)
            sys.modules.update(before)


rules, plan = load()

SIZES = {"box_w": "3/4", "box_h": "3/8", "space": "1/8", "gap": "1/8"}
INCHES = {"box_w": 0.75, "box_h": 0.375, "pitch": 0.5, "gap": 0.125}
SOLID = {"pattern_id": 71, "color": "200,190,170"}
LINES = {"pattern_id": 70, "color": "0,0,0"}
BARE = {"pattern_id": None, "color": ""}


def material(key, name, mark="", description="", fg=BARE, bg=BARE, last=None, in_use=True):
    return {"id": key, "name": name, "mark": mark, "description": description, "in_use": in_use, "fg": dict(fg),
            "bg": dict(bg), "last_label": last}


def view(key, name, kind="drafting", scale=48, record=None, notes=None, **more):
    out = {"id": key, "name": name, "kind": kind, "scale": scale, "why_not": "",
           "record_text": rules.dump_record(record) if record else "", "alive_ids": [], "displaced_ids": [],
           "retyped_ids": [], "notes": notes or {}, "moved_by": None}
    for row in (record or {}).get("rows", []):
        out["alive_ids"] += [row[key] for key in ("box_id", "label_id") if row.get(key) is not None]
    out.update(more)
    return out


def record(*rows, **over):
    out = {"version": 1, "base_type_id": 4, "line_style_id": 30, "line_weight": 1, "sizes": dict(INCHES), "scale": 48,
           "anchor": [1.0, 2.0, 0.0], "prefix": "Legend_", "text_type_id": None, "rows": list(rows)}
    out.update(over)
    return out


def row(material_id, label, box=None, note=None):
    return {"material_id": material_id, "label": label, "box_id": 100 + material_id if box is None else box,
            "label_id": 200 + material_id if note is None else note}


def snapshot(legend=None, other=None, **over):
    """A small project. View 10 holds `legend` and is active; view 11 is a legend view that holds `other`."""
    out = {
        "metric": False,
        "materials": {
            1: material(1, "_CPT-1_Carpet Tile", "CPT-1", fg=LINES, bg=SOLID),
            2: material(2, "_PT-1_Paint", "PT-1", "Eggshell", bg=SOLID, last="PT-1 Eggshell paint"),
            3: material(3, "Oak", in_use=False),
        },
        "views": {10: view(10, "Finish Legend", record=legend), 11: view(11, "Level 2 Legend", "legend", 96, other)},
        "active_view_id": 10,
        "base_types": [{"id": 5, "name": "Solid Black", "masking": False, "line_weight": 1},
                       {"id": 6, "name": "Masking", "masking": True, "line_weight": 1},
                       {"id": 4, "name": "Diagonal", "masking": False, "line_weight": 3}],
        "stamped_types": {}, "type_looks": {},
        "type_names": {"Solid Black": [5, None], "Masking": [6, None], "Diagonal": [4, None]},
        "text_style": '3/32" Arial', "new_view_scale": 48,
        "line_styles": [{"id": 31, "name": "Wide Lines"}, {"id": 30, "name": "Thin Lines"},
                        {"id": 29, "name": "<Invisible lines>"}],
        "legend_source_id": 11, "view_names": ["Finish Legend", "Level 2 Legend", "Level 1 Floor Plan"],
        "patterns": {"70": {"name": "Diagonal up", "solid": False}, "71": {"name": "Solid fill", "solid": True}},
    }
    out.update(over)
    return out


def state(*rows, **over):
    out = {"rows": [{"material_id": key, "label": label} for key, label in rows] or
           [{"material_id": 1, "label": "CPT-1 Carpet Tile"}], "target": "new", "mode": "draw", "sizes": dict(SIZES),
           "prefix": "Legend_", "remove_orphans": True, "anchor": None}
    out.update(over)
    return out


def typed(snap, material_id, label, type_id=None, weight=1):
    """The snapshot with this material's filled-region type, looking as the material does."""
    type_id = type_id or 500 + material_id
    name = rules.type_name("Legend_", label, snap["materials"][material_id]["name"])
    snap["stamped_types"][material_id] = [type_id, name]
    snap["type_names"][name] = [type_id, material_id]
    look = {key: dict(snap["materials"][material_id][key]) for key in ("fg", "bg")}
    snap["type_looks"][material_id] = dict(look, masking=False, line_weight=weight)
    return snap


def built(legend_rows, **over):
    """A project whose view 10 holds a legend of these (material id, label) rows, with their types."""
    snap = snapshot(record(*[row(key, label) for key, label in legend_rows]), **over)
    for key, label in legend_rows:
        typed(snap, key, label)
    return snap


def actions(result):
    return {action["material_id"]: (action["action"], action["reasons"]) for action in result["actions"]}


class SizeTests(unittest.TestCase):
    def test_a_size_in_inches_or_millimeters(self):
        cases = (
            ("0.75", False, 0.75), ("0,75", False, 0.75), ("3/4", False, 0.75), (".5", False, 0.5), (",5", False, 0.5),
            ("1.", False, 1.0), ("1,5", False, 1.5), ("1 1/2", False, 1.5), (' 3/8" ', False, 0.375),
            ('1 1/2"', False, 1.5), ("2 in", False, 2.0), ("2IN", False, 2.0), ("25.4 mm", False, 1.0),
            ("2.54cm", False, 1.0), ("3/4 mm", False, 0.75 / 25.4), ("20", True, 20 / 25.4), ("12,5", True, 12.5 / 25.4),
            ('3/4"', True, 0.75), ("1 in", True, 1.0), ("2 cm", True, 2 / 2.54), ("1 1/2", True, 1.5 / 25.4),
            (u"5 mm", True, 5 / 25.4))
        for text, metric, inches in cases:
            with self.subTest(text=text, metric=metric):
                self.assertAlmostEqual(rules.parse_size(text, metric), inches, places=12)

    def test_anything_else_is_refused_with_an_example_in_the_projects_unit(self):
        bad = ("", "   ", None, "-0.5", "1e3", "nan", "inf", "abc", "1/2/3", "1 1", "1 1/2 3", "1.000,5", "1..5",
               "mm", "in", '"', "1 ft", "1 mm mm", "1/2.5", u"²", u"² 1/2", u"1/٢", "9" * 400,
               "9" * 400 + "/1", "-1 1/2")
        for text in bad:
            for metric, example in ((False, "Enter a size in inches, like 0.75 or 3/4."),
                                    (True, "Enter a size in millimeters, like 20 or 12.5.")):
                with self.subTest(text=text, metric=metric):
                    with self.assertRaises(ValueError) as caught:
                        rules.parse_size(text, metric)
                    self.assertEqual(str(caught.exception), example)

    def test_zero_and_a_zero_denominator(self):
        for text in ("0", "0/4", "0 mm", '0"', "0,0"):
            with self.subTest(text=text):
                self.assertEqual(rules.parse_size(text, False, allow_zero=True), 0.0)
                with self.assertRaisesRegex(ValueError, "^Sizes must be larger than zero.$"):
                    rules.parse_size(text, False)
        for text in ("1/0", "1 1/0"):
            with self.assertRaisesRegex(ValueError, "^A fraction can't have zero on the bottom.$"):
                rules.parse_size(text, False)

    def test_a_size_written_as_a_person_types_it(self):
        cases = (
            (0.75, False, "3/4"), (0.375, False, "3/8"), (1.5, False, "1 1/2"), (2.0, False, "2"), (0.0, False, "0"),
            (1.0 / 32, False, "1/32"), (33.0 / 32, False, "1 1/32"), (1.0 / 3, False, "0.3333"), (1.0 / 64, False, "0.0156"),
            (20 / 25.4, False, "0.7874"), (0.00001, False, "0.00001"), (-1e-17, False, "0"), (-0.125, False, "-0.125"),
            (20 / 25.4, True, "20"), (3 / 25.4, True, "3"), (0.75, True, "19.05"), (1.0 / 32, True, "0.79"),
            (12.5 / 25.4, True, "12.5"), (0.0, True, "0"), (0.0001, True, "0.00254"))
        for inches, metric, text in cases:
            with self.subTest(inches=inches, metric=metric):
                self.assertEqual(rules.size_text(inches, metric), text)

    def test_what_is_written_reads_back(self):
        rng = random.Random(7)
        values = [number / 64.0 for number in range(1, 400)] + [rng.uniform(1e-4, 40) for _ in range(3000)]
        for value in values:
            for metric, step in ((False, 0.00005), (True, 0.005 / 25.4)):
                text = rules.size_text(value, metric)
                back = rules.parse_size(text, metric)
                self.assertLessEqual(abs(back - value), step + 1e-12, (value, metric, text))
                self.assertEqual(rules.parse_size(rules.size_text(back, metric), metric), back, (value, metric))

    def test_the_same_printed_size_at_every_scale(self):
        for scale in (1, 48, 96, 500):
            self.assertAlmostEqual(rules.paper_to_model(0.75, scale) / scale, 0.75 / 12)
        with self.assertRaises(ValueError):
            rules.paper_to_model(0.75, 0)

    def test_rows_step_down_from_the_anchor(self):
        for scale in (1, 48, 500):
            feet = scale / 12.0
            rows = rules.row_layout(3, rules.DEFAULT_SIZES, scale)
            for got, want in zip(rows[2]["box"], (0.0, -1.0 * feet, 0.75 * feet, -1.375 * feet)):
                self.assertAlmostEqual(got, want)
            self.assertAlmostEqual(rows[1]["label_left_u"], 0.875 * feet)
            self.assertAlmostEqual(rows[1]["center_v"], -0.6875 * feet)
        self.assertEqual(rules.row_layout(0, rules.DEFAULT_SIZES, 48), [])
        self.assertEqual(len(rules.row_layout(1, rules.DEFAULT_SIZES, 48)), 1)
        self.assertAlmostEqual(rules.label_top_v(-2.0, 0.01, 48), -2.0 + 0.24)

    def test_what_a_new_legend_starts_with(self):
        for metric, sizes in ((False, SIZES), (True, {"box_w": "20", "box_h": "10", "space": "3", "gap": "3"})):
            start = plan.initial_state(snapshot(metric=metric))
            self.assertEqual(start["sizes"], sizes)
            self.assertEqual(plan.build_plan(snapshot(metric=metric), dict(start, rows=[{"material_id": 1}]))["errors"], [])


class LabelTests(unittest.TestCase):
    def test_the_first_label_of_a_material(self):
        cases = (
            ("CPT-1", "Carpet tile", "_CPT-1_Carpet Tile", "CPT-1 Carpet tile"),
            ("CPT-1", "", "_CPT-1_Carpet Tile", "CPT-1 Carpet Tile"),
            ("CPT-1", None, "A-CPT-1 - Carpet Tile", "CPT-1 Carpet Tile"),
            ("CPT-1", "", "_CPT-1_", "CPT-1"),
            ("CPT-1", "", "Carpet Tile", "CPT-1 Carpet Tile"),
            ("", "", "_CPT-1_Carpet Tile", "_CPT-1_Carpet Tile"),
            ("  ", "  ", "Oak", "Oak"),
            ("PT-1", "", "_PT-10_Paint", "PT-1 _PT-10_Paint"),
            ("PT-1", "", "_PT-10_PT-1_Paint", "PT-1 Paint"),
            (u"塗-1", "", u"_塗-1_Grün", u"塗-1 Grün"))
        for mark, description, name, label in cases:
            with self.subTest(name=name, mark=mark):
                self.assertEqual(rules.default_label(mark, description, name), label)

    def test_labels_are_trimmed_and_one_line(self):
        self.assertEqual(rules.clean_label("  PT-1 Paint "), "PT-1 Paint")
        self.assertEqual((rules.clean_label("   "), rules.clean_label(None)), ("", ""))
        self.assertEqual(rules.one_line(u"a\r\nb\rc\nd\x0be f\r"), "a b c d e f")
        self.assertEqual((rules.one_line(None), rules.one_line("\r\r")), ("", ""))

    def test_a_type_is_named_as_revit_takes_it(self):
        self.assertEqual(rules.type_name("Legend_", "CPT-1 Carpet", "x"), "Legend_CPT-1 Carpet")
        self.assertEqual(rules.type_name("Legend_", "  ", "_CPT-1"), "Legend__CPT-1")
        self.assertEqual(rules.type_name("Legend_", "PT-1: {a}[b]|c;d<e>f?g`h~i\\j", "x"),
                         "Legend_PT-1- -a--b--c-d-e-f-g-h-i-j")
        self.assertEqual(rules.type_name("Legend_", "A\tB\nC\x01", "x"), "Legend_A-B-C-")
        self.assertEqual(rules.type_name("Legend_", u"Grün \U0001f7e9", "x"), u"Legend_Grün \U0001f7e9")

    def test_a_prefix_and_a_view_name_are_checked_as_revit_would(self):
        self.assertEqual(rules.validate_prefix("Legend_"), "Legend_")
        for bad in ("", "   ", None):
            with self.assertRaisesRegex(ValueError, "^Enter a beginning for the names, like Legend_.$"):
                rules.validate_prefix(bad)
        for bad in ("A:B", "A{", "A\\B", "A~", "Line\nBreak", "Tab\t"):
            with self.assertRaisesRegex(ValueError, "^The beginning of a name can't contain "):
                rules.validate_prefix(bad)
        self.assertEqual(rules.validate_view_name("  Finish Legend (2) ", {"finish legend"}), "Finish Legend (2)")
        for bad, message in (("", "Enter a name for the new view."), ("A:B", "A view name can't contain "),
                             ("FINISH legend", "A view named FINISH legend already exists. Choose another name.")):
            with self.assertRaises(ValueError) as caught:
                rules.validate_view_name(bad, {"finish legend"})
            self.assertTrue(str(caught.exception).startswith(message))

    def test_the_first_free_name_whatever_its_case(self):
        self.assertEqual(rules.free_name("Legend", set()), "Legend")
        self.assertEqual(rules.free_name("Legend", {"legend", "legend (2)"}), "Legend (3)")
        taken = {"legend"} | {"legend (%d)" % number for number in range(2, 200)}
        self.assertEqual(rules.free_name("Legend", taken), "Legend (200)")

    def test_rows_that_would_share_a_type_name(self):
        def groups(*rows):
            return rules.duplicate_names([{"material_id": key, "label": label, "material_name": name}
                                          for key, label, name in rows], "Legend_")
        self.assertEqual(groups((1, "CPT-1", "a"), (2, " cpt-1 ", "b")), [[1, 2]])
        self.assertEqual(groups((1, "PT-1: A", "a"), (2, "PT-1; A", "b")), [[1, 2]])
        self.assertEqual(groups((1, "", "Oak"), (2, "Oak", "z")), [[1, 2]])
        self.assertEqual(groups((1, "", "Oak"), (2, "", "Oak"), (3, "x", "y"), (4, "X", "y")), [[1, 2], [3, 4]])
        self.assertEqual(groups((1, "", "Oak"), (2, "", "Ash")), [])
        self.assertEqual(groups(), [])


SETTINGS = {"sizes": dict(INCHES), "scale": 48, "line_style_id": 30, "line_weight": 1, "text_type_id": None,
            "prefix": "Legend_"}


def reconcile(planned, legend, alive=None, orphans_go=True, settings=None, **more):
    items = [{"material_id": key, "label": label} for key, label in planned]
    if alive is None:
        alive = [item[key] for item in (legend or {}).get("rows", []) for key in ("box_id", "label_id")]
    out = rules.reconcile(items, dict(SETTINGS, **(settings or {})), legend, alive, orphans_go, **more)
    return [(action["material_id"], action["action"], action["row"], action["reasons"]) for action in out]


class RowTests(unittest.TestCase):
    TWO = record(row(1, "A"), row(2, "B"))

    def test_what_happens_to_the_rows(self):
        a, b = (1, "A"), (2, "B")
        cases = (
            ("first run", [a, b], None, {}, [(1, "add", 0, []), (2, "add", 1, [])]),
            ("nothing new", [a, b], self.TWO, {}, [(1, "keep", 0, []), (2, "keep", 1, [])]),
            ("swapped", [b, a], self.TWO, {}, [(2, "update", 0, ["order"]), (1, "update", 1, ["order"])]),
            ("one on top", [(9, "N"), a, b], self.TWO, {},
             [(9, "add", 0, []), (1, "move", 1, ["slot"]), (2, "move", 2, ["slot"])]),
            ("relabeled", [(1, "A2"), b], self.TWO, {}, [(1, "update", 0, ["label"]), (2, "keep", 1, [])]),
            ("label cleared", [(1, " "), b], self.TWO, {}, [(1, "update", 0, ["label"]), (2, "keep", 1, [])]),
            ("removed", [a], self.TWO, {}, [(1, "keep", 0, []), (2, "remove", None, [])]),
            ("kept", [a], self.TWO, {"orphans_go": False}, [(1, "keep", 0, []), (2, "orphan", 1, [])]),
            ("kept below", [b], self.TWO, {"orphans_go": False},
             [(2, "move", 0, ["slot"]), (1, "orphan", 1, ["slot"])]),
            ("swatch deleted", [a, b], self.TWO, {"alive": [201, 102, 202]},
             [(1, "update", 0, ["missing_box"]), (2, "keep", 1, [])]),
            ("label deleted", [a, b], self.TWO, {"alive": [101, 102, 202]},
             [(1, "update", 0, ["missing_label"]), (2, "keep", 1, [])]),
            ("new label, deleted", [(1, "Z"), b], self.TWO, {"alive": [101, 102, 202]},
             [(1, "update", 0, ["label"]), (2, "keep", 1, [])]),
            ("dragged", [a, b], self.TWO, {"displaced_ids": [101, 202.0, 999]},
             [(1, "move", 0, ["position"]), (2, "move", 1, ["position"])]),
            ("another type", [a, b], self.TWO, {"retyped_ids": [101]},
             [(1, "update", 0, ["type"]), (2, "keep", 1, [])]),
            ("another look", [a, b], self.TWO, {"stale_ids": [2]},
             [(1, "keep", 0, []), (2, "update", 1, ["swatch"])]),
            ("a kept row, another type and look", [a], self.TWO,
             {"orphans_go": False, "retyped_ids": [102], "stale_ids": [2]},
             [(1, "keep", 0, []), (2, "orphan", 1, ["type"])]),
            ("no swatch to retype", [a], self.TWO, {"orphans_go": False, "alive": [101, 201, 202],
                                                    "retyped_ids": [102]},
             [(1, "keep", 0, []), (2, "orphan", 1, ["missing_box"])]),
            ("legend moved", [a], record(row(1, "A")), {"moved": True}, [(1, "update", 0, ["anchor"])]),
            ("nothing left", [], self.TWO, {}, [(1, "remove", None, []), (2, "remove", None, [])]),
        )
        for why, planned, legend, more, want in cases:
            with self.subTest(why):
                self.assertEqual(reconcile(planned, legend, **more), want)

    def test_legend_wide_changes_come_in_order(self):
        legend = record(row(1, "A"), line_style_id=31, line_weight=2)
        settings = {"sizes": dict(INCHES, box_w=1.0), "scale": 96, "text_type_id": 5, "prefix": "X_"}
        self.assertEqual(reconcile([(1, "A")], legend, settings=settings)[0][3],
                         ["sizes", "scale", "line_style_id", "line_weight", "text_type_id", "prefix"])
        noise = record(row(1, "A"), sizes=dict(INCHES, box_w=0.33333333333333337))
        self.assertEqual(reconcile([(1, "A")], noise, settings={"sizes": dict(INCHES, box_w=1 / 3)})[0][1], "keep")

    def test_ids_from_revit_still_match_and_none_is_no_element(self):
        out = rules.reconcile([{"material_id": 1, "label": "A"}], SETTINGS, record(row(1, "A")), {101.0, 201.0, None},
                              True)[0]
        self.assertEqual((out["action"], out["box_id"], out["label_id"]), ("keep", 101, 201))
        self.assertIs(type(out["box_id"]), int)

    def test_counts(self):
        out = rules.reconcile([{"material_id": 1, "label": "A"}, {"material_id": 3, "label": "C"}], SETTINGS, self.TWO,
                              {101, 201, 102, 202}, True)
        self.assertEqual(rules.counts(out), {"add": 1, "keep": 1, "update": 0, "remove": 1, "orphan": 0, "move": 0})

    def test_a_legend_dragged_as_a_whole_is_followed(self):
        cases = (([(2.0, -1.0)] * 2, [(2.0, -1.0), (2.0005, -1.0)], (2.0, -1.0)), ([(0.0005, 0.0)], [(0.0, 0.0)], None),
                 ([(0.0, 0.0), (2.0, 0.0)], [(0.0, 0.0), (2.0, 0.0)], None), ([(2.0, 0.0), (0.0, 0.0)], [(2.0, 0.0), (0.0, 0.0)], None),
                 ([(2.0, 0.0)] * 2, [(0.0, 0.0)] * 2, None), ([(0.0, 2.0)] * 2, [(0.0, 0.0)] * 2, None), ([], [(2.0, 0.0)], None))
        for boxes, labels, want in cases:
            self.assertEqual(rules.whole_legend_offset(boxes, labels, 1e-3), want)

    def test_a_label_as_its_note_says_it_now(self):
        legend = record(row(1, "A"), row(2, "B"), row(3, "C", note=0), {"material_id": 4, "label": "D", "box_id": 9,
                                                                        "label_id": None})
        before = copy.deepcopy(legend)
        out = rules.as_drawn(legend, {201: u" Grün\r\nzwei\r", "202": "", 999: "stray"})
        self.assertEqual([item["label"] for item in out["rows"]], [u"Grün zwei", "", "C", "D"])
        self.assertEqual(legend, before)
        self.assertIs(rules.as_drawn(legend, {}), legend)
        self.assertIsNone(rules.as_drawn(None, {1: "x"}))


class RecordTests(unittest.TestCase):
    LABELS = (u"Café ½", u"back\\slash", u"\\u{41} typed as text", "tab\there", u"\U0001f7e9 緑", "", '"q"')

    def test_any_label_survives_the_round_trip(self):
        for label in self.LABELS:
            with self.subTest(label=label):
                escaped = rules.to_ascii(label)
                self.assertTrue(all(32 <= ord(char) <= 126 for char in escaped))
                self.assertEqual(rules.from_ascii(escaped), label)
                legend = record(row(1, label), prefix=label or "Legend_")
                text = rules.dump_record(legend)
                self.assertTrue(all(32 <= ord(char) <= 126 for char in text))
                self.assertEqual(rules.load_record(text), legend)

    def test_ids_are_written_as_whole_numbers(self):
        text = rules.dump_record({"version": 1, "base_type_id": 7.0, "line_weight": 2.0, "rows": [
            {"material_id": 5.0, "label": "A", "box_id": 101.0, "label_id": None}]})
        self.assertNotIn(".0", text)
        self.assertEqual(rules.load_record(text)["rows"][0]["box_id"], 101)

    def test_what_a_record_is(self):
        def text(**over):
            return json.dumps(dict(record(row(1, "A")), **over))
        cases = [(None, "none"), ("", "none"), ("{not json", "unreadable"), ("[1]", "unreadable"),
                 ('{"rows": []}', "unreadable"), ('{"version": "1", "rows": []}', "unreadable"),
                 ('{"version": true, "rows": []}', "unreadable"), ('{"version": 0, "rows": []}', "unreadable"),
                 ('{"version": 2, "rows": []}', "newer"), (text(version=2, sizes="new shape"), "newer"),
                 ('{"version": 1, "rows": []}', "ok"), (text(sizes={}), "ok"), (text(sizes=None, anchor=None), "ok"),
                 (text(anchor=[]), "ok"), (text(extra="kept"), "ok")]
        for rows in ({}, "rows", [1], [{"label": "A"}], [{"material_id": "7"}], [{"material_id": True}],
                     [{"material_id": 7}, {"material_id": 7}], [{"material_id": 7, "label": 5}],
                     [{"material_id": 7, "box_id": "x"}]):
            cases.append((json.dumps({"version": 1, "rows": rows}), "unreadable"))
        for bad in ({"sizes": "x"}, {"sizes": {"box_w": "x"}}, {"sizes": {"box_w": 1}}, {"anchor": "abc"},
                    {"anchor": [1, 2]}, {"anchor": [1, 2, float("nan")]}, {"anchor": [1, 2, float("inf")]},
                    {"scale": "1:48"}, {"prefix": 5}, {"line_weight": "thin"}, {"line_style_id": [1]},
                    {"base_type_id": True}, {"prefix": "\\u{FFFFFFFFF}"}):
            cases.append((text(**bad), "unreadable"))
        for value, status in cases:
            with self.subTest(text=value):
                self.assertEqual(rules.record_status(value), status)
                self.assertEqual(rules.load_record(value) is not None, status == "ok")


class SentenceTests(unittest.TestCase):
    def test_the_footer_before_a_run(self):
        cases = (
            ({"add": 2, "keep": 2, "update": 1, "remove": 1}, "2 rows to add, 1 to change, 1 to remove.", "2 unchanged."),
            ({"add": 3}, "3 rows to add.", ""),
            ({"keep": 1, "update": 1, "move": 2}, "1 row to change.", "1 unchanged. 2 rows move into place."),
            ({"move": 1, "keep": 2}, "1 row moves into place.", ""),
            ({"keep": 3}, "Up to date.", "Nothing to change."),
            ({}, "Up to date.", "Nothing to change."))
        for tally, lead, rest in cases:
            self.assertEqual(rules.plan_status(tally), {"lead": lead, "rest": rest})

    def test_the_sentences_under_the_preview(self):
        base = {"view": "X", "adds": 0, "updates": 0, "moves": 0, "removes": 0, "new_types": 0, "new_notes": 0,
                "renamed_types": 0, "border": "Thin Lines", "line_weight": 1, "text_style": "Arial"}
        style = " Border Thin Lines, hatch line weight 1; labels in Arial."
        cases = (
            ({"adds": 2, "updates": 1, "removes": 1, "new_types": 2, "new_notes": 2, "renamed_types": 1},
             "Adds 2 rows, changes 1, and removes 1 in X. Makes 2 filled-region types and 2 labels, renames 1 "
             "filled-region type."),
            ({"adds": 1, "new_types": 1}, "Adds 1 row in X. Makes 1 filled-region type."),
            ({}, "No changes in X."),
            ({"updates": 2, "renamed_types": 2}, "Changes 2 rows in X. Renames 2 filled-region types."),
            ({"removes": 1}, "Removes 1 row in X."),
            ({"moves": 3}, "Moves 3 rows in X."),
            ({"updates": 1, "removes": 2}, "Changes 1 row and removes 2 in X."))
        for over, head in cases:
            self.assertEqual(rules.disclosure(dict(base, **over)), head + style)
        for args, head in (((3, 2), "Makes 3 filled-region types and updates 2."), ((1, 0), "Makes 1 filled-region type."),
                           ((0, 1), "Updates 1 filled-region type."), ((0, 0), "No filled-region type changes.")):
            self.assertEqual(rules.types_only_disclosure(*args), head + " Draws nothing.")
        # A row that stays although its material is unchecked can need its label again, too.
        rows = [{"action": action, "label": "PT-1", "label_id": None} for action in ("add", "orphan", "remove", "keep")]
        self.assertEqual(rules.plan_summary(rows, {})["new_notes"], 2)

    def test_the_other_sentences(self):
        self.assertEqual(rules.next_step("new", True),
                         "Revit shows the view now. Next: drag it from the Project Browser onto a sheet.")
        self.assertEqual(rules.next_step("new_legend", False),
                         "Next: drag it from the Project Browser onto as many sheets as you like.")
        self.assertEqual(rules.placement_status("D"), {"lead": "Place the legend", "rest": "to create it in D."})
        self.assertEqual(rules.failure_status("No."), {"lead": "Nothing was changed.", "rest": "No. Details are in the log."})
        labels = [rules.primary_label(mode, has, missing) for mode, has, missing in
                  (("draw", False, False), ("draw", True, False), ("types", False, True), ("types", True, False))]
        self.assertEqual(labels, ["Create legend", "Update legend", "Create types", "Update types"])

    def test_other_legends_that_share_a_type(self):
        others = [{"view_name": "A", "rows": [{"material_id": 7, "label": "CPT-1"}]},
                  {"view_name": u"B ü", "rows": [{"material_id": 7, "label": "  "}]},
                  {"view_name": "C", "rows": [{"material_id": 7, "label": "Carpet"}]}]
        found = rules.shared_material_warnings([{"material_id": 7.0, "label": "Carpet"},
                                                {"material_id": 9, "label": "X"}], others)
        self.assertEqual(found, {7: [
            "Also in A as 'CPT-1'. The two legends share one filled-region type.",
            u"Also in B ü with no label. The two legends share one filled-region type."]})

    def test_what_else_changes_along_with_a_type(self):
        self.assertEqual(rules.also_changes(["Lobby"]), "1 other filled region in Lobby has this type, too, and changes along.")
        self.assertEqual(rules.also_changes([u"Level 10", u"Level 2", u"Level 2"]),
                         "3 other filled regions in Level 2 and Level 10 have this type, too, and change along.")
        self.assertEqual(rules.also_changes(["A", "B", "C", "D", "A"]),
                         "5 other filled regions in A, B, and 2 more views have this type, too, and change along.")
        self.assertEqual(rules.also_changes(["A", "B", "C"]), "3 other filled regions in A, B, and C have this type, too, and change along.")

    def test_what_another_size_takes(self):
        for changed, wanted in ((dict(box_w=1.0), ["sizes"]), (dict(box_h=0.5, pitch=0.625), ["sizes"]), (dict(pitch=0.6), ["pitch"]),
                                (dict(gap=0.2), ["gap"]), (dict(pitch=0.6, gap=0.2), ["pitch", "gap"]), ({}, []), (dict(gap=0.125 + 1e-12), [])):
            self.assertEqual(rules.size_changes(INCHES, dict(INCHES, **changed)), wanted)
        self.assertEqual((rules.size_changes(None, INCHES), rules.size_changes(None, None)), (["sizes"], []))


def types_run(taken, result):
    """Run the renames and then the creates against {type id: name}; assert that no name is taken on the way."""
    names = dict(taken)
    for type_id, name in result["renames"]:
        for other, held in names.items():
            assert other == type_id or held.lower() != name.lower(), "rename onto %s" % name
        assert names[type_id].lower() != name.lower() or names[type_id] == name, "case-only rename to %s" % name
        names[type_id] = name
    made = {}
    for material_id, name in result["creates"]:
        assert name.lower() not in [held.lower() for held in names.values()], "create onto %s" % name
        made[material_id] = max(list(names) + [10000]) + 1
        names[made[material_id]] = name
    for material_id, entry in result["materials"].items():
        assert names[made[material_id] if entry["create"] else entry["type_id"]] == entry["name"]
    return names, made


def resolve(rows, stamped, others=(), prefix="Legend_"):
    """rows [(material id, label)], stamped {material id: (type id, name)}, others: names that no row's type holds."""
    by_name = {name: (type_id, key) for key, (type_id, name) in stamped.items()}
    by_name.update({name: (900 + index, None) for index, name in enumerate(others)})
    result = rules.resolve_types([{"material_id": key, "label": label, "material_name": "m%d" % key} for key, label in rows],
                                 stamped, by_name, prefix)
    types_run({type_id: name for name, (type_id, _) in by_name.items()}, result)
    return result


def names(result):
    return {key: entry["name"] for key, entry in result["materials"].items()}


class TypeNameTests(unittest.TestCase):
    def test_a_type_keeps_takes_or_is_given_a_name(self):
        out = resolve([(1, "A"), (2, "B")], {1: (501, "Legend_A")})
        self.assertEqual(out["materials"][1], {"type_id": 501, "name": "Legend_A", "create": False, "adopt": False,
                                               "rename": False, "note": None})
        self.assertEqual((out["renames"], out["creates"]), ([], [(2, "Legend_B")]))
        out = resolve([(1, "New")], {1: (501, "Legend_Old")})
        self.assertEqual(out["renames"], [(501, "Legend_New")])

    def test_a_type_without_the_stamp_is_never_taken_over(self):
        out = resolve([(1, "CPT-1")], {}, ["legend_cpt-1", "Legend_CPT-1 (2)"])
        self.assertEqual(out["materials"][1], {
            "type_id": None, "name": "Legend_CPT-1 (3)", "create": True, "adopt": False, "rename": False,
            "note": "Legend_CPT-1 is taken, so this one is named Legend_CPT-1 (3)."})

    def test_a_name_held_outside_the_run_blocks_a_rename(self):
        out = resolve([(1, "B")], {1: (501, "Legend_A")}, ["Legend_B"])
        self.assertEqual((names(out), out["renames"]), ({1: "Legend_A"}, []))
        self.assertEqual(out["materials"][1]["note"],
                         "Kept the name Legend_A: Legend_B is already used by another filled-region type.")

    def test_swaps_chains_and_changes_of_case(self):
        cases = (
            ([(1, "Y"), (2, "X")], {1: (501, "Legend_X"), 2: (502, "Legend_Y")}, {1: "Legend_Y", 2: "Legend_X"}, 4),
            ([(1, "PT-2"), (2, "PT-3")], {1: (501, "Legend_PT-1"), 2: (502, "Legend_PT-2")},
             {1: "Legend_PT-2", 2: "Legend_PT-3"}, 4),
            ([(1, "B"), (2, "C"), (3, "A")], {1: (501, "Legend_A"), 2: (502, "Legend_B"), 3: (503, "Legend_C")},
             {1: "Legend_B", 2: "Legend_C", 3: "Legend_A"}, 6),
            ([(1, "CPT-1")], {1: (501, "Legend_cpt-1")}, {1: "Legend_CPT-1"}, 2),
            ([(1, "New"), (2, "Old")], {1: (501, "Legend_Old")}, {1: "Legend_New", 2: "Legend_Old"}, 1))
        for rows, stamped, want, steps in cases:
            with self.subTest(rows=rows):
                out = resolve(rows, stamped)
                self.assertEqual((names(out), len(out["renames"])), (want, steps))

    def test_a_temporary_name_that_somebody_has_is_passed_over(self):
        out = resolve([(1, "Y"), (2, "X")], {1: (501, "Legend_X"), 2: (502, "Legend_Y")}, ["legend-renaming-501"])
        self.assertEqual(out["renames"][0], (501, "Legend-renaming-501 (2)"))

    def test_a_blocked_row_at_the_end_of_a_chain_stops_the_whole_chain(self):
        out = resolve([(1, "P"), (2, "Q"), (3, "Z")],
                      {1: (501, "Legend_A"), 2: (502, "Legend_P"), 3: (503, "Legend_Q")}, ["Legend_Z"])
        self.assertEqual((names(out), out["renames"]), ({1: "Legend_A", 2: "Legend_P", 3: "Legend_Q"}, []))

    def test_rows_that_share_a_name_are_refused(self):
        with self.assertRaises(ValueError):
            resolve([(1, "A"), (2, "a")], {})

    def test_no_generated_run_passes_through_a_taken_name(self):
        rng = random.Random(20261228)
        letters = ["A", "B", "C", "D", "a", "b", u"ä", u"Ä"]
        checked = 0
        for _ in range(4000):
            types, seen = {}, set()
            for _ in range(rng.randint(0, 6)):
                name = ("Legend_" if rng.random() < 0.85 else "X_") + rng.choice(letters)
                name += " (2)" if rng.random() < 0.15 else ""
                if name.lower() not in seen:
                    seen.add(name.lower())
                    types[500 + len(types)] = name
            stamped, owner = {}, {}
            for type_id in rng.sample(sorted(types), len(types)):
                free = [key for key in range(1, 6) if key not in stamped]
                if free and rng.random() < 0.6:
                    key = rng.choice(free)
                    stamped[key], owner[type_id] = (type_id, types[type_id]), key
            rows = [{"material_id": key, "label": rng.choice(letters + ["a (2)", "ab"]), "material_name": "m%d" % key}
                    for key in rng.sample(range(1, 6), rng.randint(0, 5))]
            if rules.duplicate_names(rows, "Legend_"):
                continue
            result = rules.resolve_types(rows, stamped, {types[t]: (t, owner.get(t)) for t in types}, "Legend_")
            types_run(types, result)
            checked += 1
        self.assertGreater(checked, 2000)


class PlanTests(unittest.TestCase):
    def test_a_new_drafting_view(self):
        out = plan.build_plan(snapshot(), state())
        self.assertEqual((out["errors"], out["needs_placement"], out["anchor"]), ([], False, [0.0, 0.0, 0.0]))
        self.assertEqual(out["primary"], {"label": "Create legend", "enabled": True})
        self.assertEqual((out["target"]["kind"], out["target"]["name"]), ("new", "Finish Legend (2)"))
        self.assertEqual(out["rows"][0]["pill"], {"text": "New", "tone": "ok"})
        self.assertEqual(out["rows"][0]["type_name"], "Legend_CPT-1 Carpet Tile")
        self.assertEqual(out["status"], {"lead": "1 row to add.", "rest": ""})
        self.assertEqual(out["disclosure"], "Adds 1 row in Finish Legend (2). Makes 1 filled-region type and 1 label. "
                         'Border Thin Lines, hatch line weight 1; labels in 3/32" Arial.')
        self.assertEqual(len(out["layout"]), 1)

    def test_a_view_without_a_legend_waits_for_a_place(self):
        out = plan.build_plan(snapshot(), state(target=10))
        self.assertEqual((out["needs_placement"], out["placement_label"], out["primary"]["enabled"]),
                         (True, "Place legend", False))
        self.assertEqual(out["status"], {"lead": "Place the legend", "rest": "to create it in Finish Legend."})
        picked = plan.build_plan(snapshot(), state(target=10, anchor=[3, 4, 0]))
        self.assertEqual((picked["needs_placement"], picked["anchor"], picked["primary"]["enabled"]),
                         (False, [3.0, 4.0, 0.0], True))

    def test_a_legend_is_updated_where_it_is(self):
        out = plan.build_plan(built([(1, "A"), (2, "B")]), state((1, "A"), target=10))
        self.assertEqual(out["primary"], {"label": "Update legend", "enabled": True})
        self.assertEqual((out["anchor"], out["placement_label"], out["followed_move"]), ([1.0, 2.0, 0.0], None, False))
        self.assertEqual([(item["material_id"], item["pill"]["text"], item["struck"]) for item in out["rows"]],
                         [(1, "Unchanged", False), (2, "Will be removed", True)])
        self.assertEqual(out["status"], {"lead": "1 row to remove.", "rest": "1 unchanged."})

    def test_nothing_to_change_is_no_run(self):
        out = plan.build_plan(built([(1, "A")]), state((1, "A"), target=10))
        self.assertEqual(out["status"], {"lead": "Up to date.", "rest": "Nothing to change."})
        self.assertEqual(out["primary"], {"label": "Update legend", "enabled": False})
        self.assertEqual(out["errors"], [])

    def test_a_type_that_no_longer_looks_like_its_material_is_brought_up_to_date(self):
        changes = (("color", lambda look: look["bg"].update(color="1,2,3")),
                   ("pattern", lambda look: look["fg"].update(pattern_id=71)),
                   ("pattern gone", lambda look: look["bg"].update(pattern_id=-1)),
                   ("masking", lambda look: look.update(masking=True)),
                   ("line weight", lambda look: look.update(line_weight=4)))
        for why, change in changes:
            with self.subTest(why):
                snap = built([(1, "A")])
                change(snap["type_looks"][1])
                out = plan.build_plan(snap, state((1, "A"), target=10))
                self.assertEqual(actions(out)[1], ("update", ["swatch"]))
                self.assertEqual(out["status"]["lead"], "1 row to change.")
                self.assertTrue(out["primary"]["enabled"])
        snap = built([(1, "A")])
        snap["materials"][1]["bg"]["color"] = ""                     # Revit has no color to give
        snap["materials"][1]["fg"] = {"pattern_id": 70, "color": ""}
        self.assertEqual(actions(plan.build_plan(snap, state((1, "A"), target=10)))[1], ("keep", []))
        snap = built([(1, "A"), (2, "B")])
        snap["type_looks"][2]["masking"] = True
        kept = plan.build_plan(snap, state((1, "A"), target=10, remove_orphans=False))
        self.assertEqual((actions(kept)[2], kept["primary"]["enabled"]), (("orphan", []), False))

    def test_a_label_edited_in_revit_is_kept(self):
        snap = built([(1, "A"), (2, "B")], other=None)
        snap["views"][10]["notes"] = {201: u"Teppich über\r", 202: "B\r"}
        start = plan.initial_state(snap)
        self.assertEqual(start["rows"][0], {"material_id": 1, "label": u"Teppich über"})
        out = plan.build_plan(snap, start)
        self.assertEqual(actions(out)[1], ("keep", []))
        self.assertEqual(out["rows"][0]["label"], u"Teppich über")
        self.assertEqual(out["status"], {"lead": "1 filled-region type to rename.", "rest": ""})
        self.assertTrue(out["primary"]["enabled"])
        stale = plan.build_plan(snap, state((1, "A"), (2, "B"), target=10))
        self.assertEqual(actions(stale)[1], ("update", ["label"]))
        other = snapshot(other=record(row(1, "Old")), stamped_types={1: [40, "Legend_Old"]}, uses={40: [[101, 11, "Level 2 Legend"]]})
        other["views"][11]["notes"] = {201: "New words"}
        warned = plan.build_plan(other, state())["rows"][0]["notes"]
        self.assertIn("Also in Level 2 Legend as 'New words'. The two legends share one filled-region type.", warned)
        # Two users have made a type each, and that legend has the other one.
        self.assertEqual(plan.build_plan(dict(other, uses={41: [[101, 11, "Level 2 Legend"]]}), state())["rows"][0]["notes"], [])

    def test_a_swatch_with_another_type_is_updated(self):
        snap = built([(1, "A")])
        snap["views"][10]["retyped_ids"] = [101]
        out = plan.build_plan(snap, state((1, "A"), target=10))
        self.assertEqual((actions(out)[1], out["rows"][0]["pill"]["text"]), (("update", ["type"]), "Changed"))

    def test_a_kept_row_that_needs_drawing_again(self):
        for why, change in (("swatch deleted", lambda v: v.update(alive_ids=[101, 201, 202])),
                            ("label deleted", lambda v: v.update(alive_ids=[101, 201, 102])),
                            ("another type", lambda v: v.update(retyped_ids=[102]))):
            with self.subTest(why):
                snap = built([(1, "A"), (2, "B")])
                change(snap["views"][10])
                out = plan.build_plan(snap, state((1, "A"), target=10, remove_orphans=False))
                self.assertEqual(out["status"], {"lead": "1 unchecked row to redraw.", "rest": ""})
                self.assertTrue(out["primary"]["enabled"])

    def test_a_dragged_legend_updates_where_it_now_is(self):
        snap = built([(1, "A")])
        snap["views"][10]["moved_by"] = [3.0, -1.5, 0.0]
        out = plan.build_plan(snap, state((1, "A"), target=10))
        self.assertEqual((out["anchor"], out["followed_move"], actions(out)[1]), ([4.0, 0.5, 0.0], True, ("keep", [])))
        self.assertEqual(out["status"], {"lead": "Save the new place.", "rest": "No rows change."})
        self.assertTrue(out["primary"]["enabled"])
        self.assertEqual(plan.record_for(out, [])["anchor"], [4.0, 0.5, 0.0])

    def test_why_a_view_cannot_be_changed(self):
        snap = built([(1, "A")])
        why = u"Jürgen is editing this view."
        snap["views"][10]["why_not"] = why
        out = plan.build_plan(snap, state((1, "B"), target=10))
        self.assertEqual(out["errors"], [{"field": "target", "message": why}])
        self.assertEqual((out["status"], out["primary"]["enabled"]), ({"lead": "Can't run yet.", "rest": why}, False))
        for over in ({"target": 11}, {"target": "new"}, {"mode": "types", "target": 10}):
            self.assertEqual(plan.build_plan(snap, state(**over))["errors"], [], over)

    def test_errors_block_the_run_and_lead_the_footer(self):
        out = plan.build_plan(snapshot(), state(sizes=dict(SIZES, box_w="3/0"), prefix=""))
        self.assertEqual([error["field"] for error in out["errors"]], ["prefix", "box_w"])
        self.assertEqual(out["errors"][1]["message"], "Swatch width: A fraction can't have zero on the bottom.")
        self.assertEqual((out["primary"]["enabled"], out["status"]["lead"]), (False, "Can't run yet."))
        metric = plan.build_plan(snapshot(metric=True), state(sizes={"box_w": "20", "box_h": "10", "space": "-1",
                                                                     "gap": "0"}))
        self.assertEqual([(error["field"], error["message"]) for error in metric["errors"]],
                         [("space", "Space between rows: Enter a size in millimeters, like 20 or 12.5."),
                          ("gap", "Space before label: Sizes must be larger than zero.")])
        self.assertIsNone(metric["layout"])
        for over, field in (({"line_style_id": 99}, "line_style"), ({"target": 99}, "target"),
                            ({"new_name": "level 1 floor plan"}, "new_name"), ({"new_name": ""}, "new_name")):
            out = plan.build_plan(snapshot(), state(**over))
            self.assertEqual(([error["field"] for error in out["errors"]], out["primary"]["enabled"]), ([field], False))
        gone = plan.build_plan(snapshot(), state(target=99))
        self.assertEqual((gone["target"], gone["disclosure"], gone["rows"]), (None, "", []))

    def test_two_materials_with_one_name_are_named_in_order(self):
        snap = snapshot()
        snap["materials"] = {1: material(1, "Level 10"), 2: material(2, "Level 2")}
        out = plan.build_plan(snap, state((1, "PT: A"), (2, "PT; A")))
        self.assertEqual(out["errors"][0], {"field": "labels", "message":
                         "These rows would share one filled-region type name: Level 2, Level 10. Give them different "
                         "labels."})
        self.assertEqual([item["duplicate"] for item in out["rows"]], [True, True])
        types = plan.build_plan(snap, state((1, "x"), (2, "X"), mode="types"))
        self.assertEqual((types["disclosure"], types["primary"]["enabled"]), ("", False))

    def test_hatch_line_weight_is_1_to_16(self):
        for bad in ("0", "17", "x", 2.5, u"²", float("inf"), True):
            out = plan.build_plan(snapshot(), state(line_weight=bad))
            self.assertEqual(out["errors"], [{"field": "line_weight",
                             "message": "Hatch line weight must be a whole number from 1 to 16."}], bad)
        for good in ("16", 16, 3.0, "", None):
            self.assertEqual(plan.build_plan(snapshot(), state(line_weight=good))["errors"], [], good)

    def test_rows_of_materials_that_are_gone_or_listed_twice(self):
        out = plan.build_plan(snapshot(), state((99, "gone"), (1, "A"), (1, "B"), (None, "x")))
        self.assertEqual([(item["material_id"], item["label"]) for item in out["rows"]], [(1, "A")])
        legend = built([(1, "A"), (2, "B")])
        del legend["materials"][2]
        for orphans_go, action in ((True, "remove"), (False, "orphan")):
            out = plan.build_plan(legend, state((1, "A"), (2, "B"), target=10, remove_orphans=orphans_go))
            self.assertEqual((actions(out)[2][0], out["rows"][1]["name"], out["rows"][1]["label"]), (action, "A material that is no longer in the project", "B"))

    def test_no_rows(self):
        out = plan.build_plan(snapshot(), dict(state(), rows=[]))
        self.assertEqual(out["status"], {"lead": "Check the materials", "rest": "that go in the legend."})
        self.assertEqual((out["disclosure"], out["primary"]["enabled"], out["rows"]), ("", False, []))

    def test_a_newer_or_unreadable_record_is_never_written_over(self):
        for text, words in (('{"version": 2, "rows": []}', "newer"), ("{junk", "can't be read")):
            snap = snapshot()
            snap["views"][10]["record_text"] = text
            out = plan.build_plan(snap, state(target=10))
            self.assertIn(words, out["errors"][0]["message"])
            self.assertFalse(out["primary"]["enabled"])
            self.assertEqual(plan.initial_state(snap)["rows"], [])

    def test_types_only(self):
        out = plan.build_plan(snapshot(), state((1, "A"), (3, ""), mode="types"))
        self.assertEqual((out["target"], out["layout"], out["actions"], out["sizes"]), (None, None, [], None))
        self.assertEqual(out["primary"], {"label": "Create types", "enabled": True})
        self.assertEqual(out["disclosure"], "Makes 2 filled-region types. Draws nothing.")
        self.assertEqual([item["pill"]["text"] for item in out["rows"]], ["New type", "New type"])
        snap = typed(typed(snapshot(), 1, "A"), 3, "")
        same = plan.build_plan(snap, state((1, "A"), (3, ""), mode="types"))
        self.assertEqual([item["pill"] for item in same["rows"]], [{"text": "Unchanged", "tone": "neutral"}] * 2)
        self.assertEqual(same["status"], {"lead": "Up to date.", "rest": "Nothing to change."})
        self.assertEqual(same["primary"], {"label": "Update types", "enabled": False})
        for why, change, rows in (("look", lambda: snap["type_looks"][1].update(masking=True), ((1, "A"), (3, ""))),
                                  ("name", lambda: None, ((1, "B"), (3, "")))):
            with self.subTest(why):
                change()
                out = plan.build_plan(snap, state(*rows, mode="types"))
                self.assertEqual([item["pill"]["text"] for item in out["rows"]], ["Update type", "Unchanged"])
                self.assertEqual(out["disclosure"], "Updates 1 filled-region type. Draws nothing.")
                self.assertTrue(out["primary"]["enabled"])
                snap["type_looks"][1]["masking"] = False

    def test_swatches_and_missing_patterns(self):
        out = plan.build_plan(snapshot(), state((2, "x"), (3, "y")))
        paint, oak = out["rows"]
        self.assertEqual(paint["swatch"], {"fg": {"pattern": "none", "color": ""},
                                           "bg": {"pattern": "71", "color": "200,190,170"}, "no_pattern": False})
        self.assertIn("No surface pattern.", oak["notes"])
        self.assertTrue(oak["swatch"]["no_pattern"])

    def test_a_project_with_only_the_tools_own_types_can_still_update(self):
        snap = built([(1, "A")], base_types=[])
        out = plan.build_plan(snap, state((1, "A"), (3, "Oak"), target=10))
        self.assertEqual((out["errors"], out["settings"]["base_type_id"]), ([], 501))
        out = plan.build_plan(snapshot(base_types=[]), state())
        self.assertEqual(out["errors"][0]["field"], "base")
        numbered = [{"id": key, "name": "Type %d" % key, "masking": False} for key in (10, 2)]
        self.assertEqual(plan.default_base_id(snapshot(base_types=numbered)), 2)
        self.assertEqual(plan.default_base_id(snapshot()), 4)

    def test_a_field_left_as_written_means_the_recorded_size(self):
        sizes = {"box_w": 1.0 / 3, "box_h": 1.0 / 64, "pitch": 1.0 / 64 + 1.0 / 7, "gap": 20 / 25.4}
        for metric in (False, True):
            with self.subTest(metric=metric):
                snap = typed(snapshot(record(row(1, "A"), sizes=sizes), metric=metric), 1, "A")
                start = plan.initial_state(snap)
                out = plan.build_plan(snap, start)
                self.assertEqual(actions(out)[1], ("keep", []))
                changed = dict(start, sizes=dict(start["sizes"], box_w="9" if metric else "0.34"))
                self.assertEqual(actions(plan.build_plan(snap, changed))[1], ("update", ["sizes"]))

    def test_a_record_is_read_in_the_projects_unit(self):
        legend = record(row(2, "PT-1"), sizes={"box_w": 1.0, "box_h": 0.5, "pitch": 0.625, "gap": 0.125})
        self.assertEqual(plan.state_from_record(legend, False)["sizes"],
                         {"box_w": "1", "box_h": "1/2", "space": "1/8", "gap": "1/8"})
        self.assertEqual(plan.state_from_record(legend, True)["sizes"],
                         {"box_w": "25.4", "box_h": "12.7", "space": "3.18", "gap": "3.18"})
        bare = record(row(2, "PT-1"), sizes={})
        self.assertEqual(plan.state_from_record(bare, True)["sizes"]["box_w"], "20")
        start = plan.initial_state(snapshot(legend))
        self.assertEqual((start["target"], start["rows"], start["line_style_id"], start["line_weight"]),
                         (10, [{"material_id": 2, "label": "PT-1"}], 30, 1))
        written = plan.build_plan(snapshot(), state())
        entry = plan.record_for(written, [{"material_id": 1, "label": "x", "box_id": 7, "label_id": 8}])
        self.assertEqual(rules.load_record(rules.dump_record(entry)), entry)
        self.assertEqual(entry["sizes"], INCHES)

    def test_a_new_views_scale(self):
        for metric, given, scale in ((False, None, 48), (True, None, 50), (False, 1, 1), (True, 500, 500)):
            snap = snapshot(metric=metric, new_view_scale=given)
            out = plan.build_plan(snap, state())
            self.assertEqual((out["scale"], out["target"]["scale"], out["settings"]["scale"]), (scale,) * 3)
            self.assertEqual(plan.build_plan(snap, state(mode="types"))["scale"], scale)

    def test_a_new_legend_view_copies_one(self):
        out = plan.build_plan(snapshot(), state(target="new_legend", new_name="  Ground Floor "))
        self.assertEqual((out["errors"], out["target"]["name"], out["anchor"]), ([], "Ground Floor", [0.0, 0.0, 0.0]))
        self.assertTrue(out["target"]["sheet_rule"].startswith("A legend can go on many sheets."))
        out = plan.build_plan(snapshot(legend_source_id=None), state(target="new_legend"))
        self.assertEqual(out["errors"], [{"field": "target", "message": plan.NO_LEGEND_TO_COPY}])
        self.assertFalse(plan.init_payload(snapshot(legend_source_id=None))["can_make_legend"])

    def test_the_plan_changes_neither_the_snapshot_nor_the_state(self):
        snap, asked = built([(1, "A")]), state((1, "B"), (2, "C"), target=10)
        before = copy.deepcopy((snap, asked))
        out = plan.build_plan(snap, asked)
        plan.surprises(out, plan.build_plan(snap, asked))
        self.assertEqual((snap, asked), before)

    def test_the_page_opens_with_lists_in_counting_order(self):
        snap = snapshot()
        snap["materials"] = {key: material(key, name) for key, name in enumerate(("Level 10", "level 2", "Level 1"), 1)}
        snap["views"] = {key: view(key, name) for key, name in enumerate(("Legend 10", "Legend 2"), 1)}
        snap["line_styles"] = [{"id": 2, "name": "Lines 10"}, {"id": 3, "name": "Lines 2"}]
        payload = plan.init_payload(snap, "Tower")
        self.assertEqual([item["name"] for item in payload["materials"]], ["Level 1", "level 2", "Level 10"])
        self.assertEqual([item["name"] for item in payload["views"]], ["Legend 2", "Legend 10"])
        self.assertEqual([item["name"] for item in payload["line_styles"]], ["Lines 2", "Lines 10"])
        self.assertEqual(payload["defaults"], {"line_style_id": 3, "line_weight": 1})
        self.assertEqual((payload["project"], payload["scopes"], payload["no_scope_hint"]),
                         ("Tower", [], plan.NO_SCOPE_HINT))
        self.assertEqual(plan.default_line_style_id(snapshot()), 30)
        self.assertEqual(plan.first_label(snapshot(), 2), "PT-1 Eggshell paint")
        self.assertEqual(plan.first_label(snapshot(), 1), "CPT-1 Carpet Tile")
        snap["view_names"] = ["finish legend"]
        self.assertEqual(plan.default_new_name(snap), "Finish Legend (2)")

    def test_the_view_or_sheet_the_tool_was_started_from(self):
        sheet = {"key": "sheet", "id": 40, "name": "Finish Plan", "number": "A-101", "views": 3}
        one = {"key": "view", "id": 41, "name": u"Ebene 1 Ü", "number": "", "views": 1}
        option = plan.scope_option(sheet)
        self.assertEqual(option["label"], "On this sheet: A-101 - Finish Plan")
        self.assertEqual(option["desc"], "Materials in walls, floors, roofs and ceilings shown in 3 views on sheet A-101.")
        self.assertIn("1 view on sheet", plan.scope_option(dict(sheet, views=1))["desc"])
        self.assertEqual(plan.scope_option(one)["label"], u"In this view: Ebene 1 Ü")
        for nothing in (None, dict(sheet, views=0), dict(one, key="schedule")):
            self.assertIsNone(plan.scope_option(nothing))
        result = plan.scope_result(sheet, [4, 1, 4], ["Level 10", "level 2"])
        self.assertEqual(result, {"ok": True, "key": "sheet", "ids": [1, 4], "desc": option["desc"] +
                                  " Could not read 2 views: level 2, Level 10."})
        self.assertEqual(plan.scope_result(None, [1]),
                         {"ok": False, "message": "That view or sheet is no longer in the project."})
        payload = plan.init_payload(snapshot(), "P", sheet)
        self.assertEqual(([item["key"] for item in payload["scopes"]], payload["no_scope_hint"]), (["sheet"], ""))


class SurpriseTests(unittest.TestCase):
    """What would happen now that the plan on screen didn't say."""

    def compare(self, change, rows=((1, "A"), (2, "B")), **over):
        snap = built([(1, "A"), (2, "B")])
        asked = state(*rows, target=10, **over)
        shown = plan.build_plan(snap, asked)
        later = copy.deepcopy(snap)
        change(later)
        return [(item["name"], item["what"]) for item in plan.surprises(shown, plan.build_plan(later, asked))]

    def test_no_change_is_no_surprise(self):
        self.assertEqual(self.compare(lambda snap: None), [])
        self.assertEqual(self.compare(lambda snap: None, ((2, "B"), (1, "C"))), [])
        self.assertEqual(self.compare(lambda snap: snap.update(text_style="Other")), [])

    def test_what_changed_since(self):
        def edit(key, value):
            return lambda snap: snap["views"][10].update({key: value})
        scaled = "New view scale, so it is drawn again."
        cases = (
            ("renamed", edit("name", "Other"), [("", "The view is named Other now.")]),
            ("scale", edit("scale", 96), [("", "The view's scale is 1:96 now."), ("A", scaled), ("B", scaled)]),
            ("dragged", edit("moved_by", [1.0, 0.0, 0.0]), [("", "The legend is in another place now.")]),
            ("swatch deleted", edit("alive_ids", [201, 102, 202]),
             [("A", "Its swatch was deleted in Revit, and is drawn again.")]),
            ("row dragged", edit("displaced_ids", [102]), [("B", "It would be moved now.")]),
            ("pattern shape", lambda snap: snap["patterns"].update({"70": {"name": "Other"}}),
             [("A", "Its pattern or color has changed.")]),
            ("somebody editing", edit("why_not", "Sam is editing it."), [("", "Sam is editing it.")]),
        )
        for why, change, found in cases:
            with self.subTest(why):
                self.assertEqual(self.compare(change), found)

    def test_a_view_that_is_gone_or_holds_no_legend(self):
        self.assertEqual(self.compare(lambda snap: snap["views"].pop(10)), [("", "The view is no longer in the project.")])
        found = self.compare(lambda snap: snap["views"][10].update(record_text=""))
        self.assertEqual(found[0], ("", "The view no longer holds a legend."))
        self.assertEqual(found[1:], [("A", "It would be added now."), ("B", "It would be added now.")])

    def test_materials_and_types(self):
        def material_gone(snap):
            del snap["materials"][2]
        self.assertEqual(self.compare(material_gone), [("B", "It would be removed now.")])
        self.assertEqual(self.compare(material_gone, remove_orphans=False),
                         [("B", "It would be kept now, though unchecked.")])

        def taken(snap):
            snap["type_names"]["Legend_C"] = [999, None]
        self.assertEqual(self.compare(taken, ((1, "C"), (2, "B"))), [("C", "It would be named Legend_A now.")])

        def recolored(snap):
            snap["materials"][1]["bg"]["color"] = "9,9,9"
            snap["type_looks"][1]["bg"]["color"] = "9,9,9"
        self.assertEqual(self.compare(recolored), [("A", "Its pattern or color has changed.")])
        self.assertEqual(self.compare(lambda snap: snap["type_looks"][1].update(masking=True)),
                         [("A", "Masking was turned on for its type in Revit. It is turned off again.")])

    def test_a_row_without_a_label_goes_by_its_materials_name(self):
        found = self.compare(lambda snap: snap["materials"][1].update(bg={"pattern_id": 70, "color": "1,1,1"}),
                             ((1, ""), (2, "B")))
        self.assertEqual([name for name, _ in found], ["_CPT-1_Carpet Tile"])

    def test_two_requests_that_differ(self):
        snap = built([(1, "A"), (2, "B")])
        shown = plan.build_plan(snap, state((1, "A"), (2, "B"), target=10))

        def against(*rows, **over):
            later = plan.build_plan(snap, state(*rows, target=10, **over))
            return [(item["name"], item["what"]) for item in plan.surprises(shown, later)]
        self.assertEqual(against((1, "A2"), (2, "B")), [("A", "New label.")])
        moved = "It has a new place in the order."
        self.assertEqual(against((2, "B"), (1, "A")), [("A", moved), ("B", moved)])
        self.assertEqual(against((1, "A"), (2, "B"), (3, "Oak")), [("Oak", "It would be added now.")])
        again = plan.build_plan(snap, state((1, "B2"), (2, "B"), target=10))
        other = plan.build_plan(snap, state((1, "C"), (2, "B"), target=10))
        self.assertEqual(plan.surprises(again, other), [{"name": "B2", "what": "Its label would be C now."}])
        other = plan.build_plan(snap, state((1, ""), (2, "B"), target=10))
        self.assertEqual(plan.surprises(again, other), [{"name": "B2", "what": "It would have no label now."}])

    def test_a_type_that_has_to_be_made_after_all(self):
        def untyped(snap):
            del snap["stamped_types"][1]
            del snap["type_names"]["Legend_A"]
        self.assertEqual(self.compare(untyped), [("A", "Its filled-region type is gone, so a new one is made.")])

    def test_a_new_view_whose_name_was_taken_meanwhile(self):
        asked = state(new_name="Ground")
        shown = plan.build_plan(snapshot(), asked)
        found = plan.surprises(shown, plan.build_plan(snapshot(view_names=["ground"]), asked))
        self.assertEqual(found, [{"name": "", "what": "A view named Ground already exists. Choose another name."}])

    def test_types_only(self):
        snap = typed(snapshot(), 1, "A")
        asked = state((1, "A"), (3, "x"), mode="types")
        shown = plan.build_plan(snap, asked)

        def later(change):
            after = copy.deepcopy(snap)
            change(after)
            return [(item["name"], item["what"]) for item in plan.surprises(shown, plan.build_plan(after, asked))]
        self.assertEqual(later(lambda after: None), [])
        self.assertEqual(later(lambda after: after["type_looks"][1].update(masking=True)),
                         [("A", "Its filled-region type would be updated now.")])
        self.assertEqual(later(lambda after: typed(after, 3, "x")),
                         [("x", "It would use an existing filled-region type now.")])
        self.assertEqual(later(lambda after: after["materials"].pop(3)), [("x", "It would no longer be in the legend.")])


WORDS = ("A", "B", "b", "PT-1", "PT-2", u"Grün", u"grün", "Level 2", "Level 10", "a: b", "a; b", "", u"緑 \U0001f7e9")


class Legend:
    """A project with one legend view, and a stand-in for the run."""

    def __init__(self, rng):
        self.rng = rng
        self.ids = itertools.count(1000)
        self.snap = snapshot(metric=rng.random() < 0.4, new_view_scale=rng.choice((None, 1, 48, 96, 500)))
        self.snap["materials"] = {
            key: material(key, rng.choice(WORDS[:-2]) + " %d" % key if rng.random() < 0.9 else "Oak",
                          rng.choice(("", "PT-1")), rng.choice(("", "Eggshell")), self.layer(), self.layer())
            for key in range(1, rng.randint(2, 7))}
        self.snap["type_names"]["Legend_B"] = [999, None]

    def layer(self):
        return self.rng.choice((BARE, SOLID, LINES, {"pattern_id": 70, "color": ""}, {"pattern_id": -1, "color": "1,2,3"}))

    def state(self, target):
        keys = self.rng.sample(sorted(self.snap["materials"]), self.rng.randint(1, len(self.snap["materials"])))
        start = plan.initial_state(self.snap)
        return dict(start, target=target, anchor=None,
                    rows=[{"material_id": key, "label": self.rng.choice(WORDS) + self.rng.choice(("", "", " %d" % key))}
                          for key in keys])

    def run(self, asked):
        """Carry out the plan for this state as the writer would, and return the plan and the view's id."""
        out = plan.build_plan(self.snap, asked)
        assert out["errors"] == [], out["errors"]
        types = out["types"]
        taken = {value[0]: name for name, value in self.snap["type_names"].items()}
        final, made = types_run(taken, types)
        labels = {item["material_id"]: item["label"] for item in out["rows"]}
        for key, entry in types["materials"].items():
            type_id = made[key] if entry["create"] else entry["type_id"]
            self.snap["stamped_types"][key] = [type_id, entry["name"]]
            self.snap["materials"][key]["last_label"] = labels[key] or None
            look = {layer: dict(self.snap["materials"][key][layer]) for layer in ("fg", "bg")}
            self.snap["type_looks"][key] = dict(look, masking=False, line_weight=out["settings"]["line_weight"])
        owners = {type_id: key for key, (type_id, _) in self.snap["stamped_types"].items()}
        self.snap["type_names"] = {name: [type_id, owners.get(type_id)] for type_id, name in final.items()}
        if out["mode"] == "types":
            return out, None

        key = out["target"]["view_id"]
        if key is None:
            key = next(self.ids)
            self.snap["views"][key] = view(key, out["target"]["name"], scale=out["target"]["scale"])
            self.snap["view_names"].append(out["target"]["name"])
        shown = self.snap["views"][key]
        notes = shown["notes"]
        rows = []
        redraw = {"sizes", "scale", "missing_box"}
        rewrite = redraw | {"anchor", "order", "slot", "position", "label", "missing_label"}
        for action in sorted((a for a in out["actions"] if a["row"] is not None), key=lambda a: a["row"]):
            box, note, reasons = action["box_id"], action["label_id"], set(action["reasons"])
            if box is None or reasons & redraw:
                if action["material_id"] not in self.snap["stamped_types"]:
                    continue
                box = next(self.ids)
            if not action["label"]:
                note = None
            elif note is None or action["action"] == "add" or reasons & rewrite:
                note = note or next(self.ids)
                notes[note] = action["label"] + "\r"
            rows.append({"material_id": action["material_id"], "label": action["label"], "box_id": box, "label_id": note})
        entry = plan.record_for(out, rows)
        shown["record_text"] = rules.dump_record(entry)
        shown["alive_ids"] = [item[part] for item in rows for part in ("box_id", "label_id") if item[part] is not None]
        shown["notes"] = {note: notes[note] for note in shown["alive_ids"] if note in notes}
        shown.update(displaced_ids=[], retyped_ids=[], moved_by=None)
        return out, key

    def disturb(self, key):
        """What people do to a project between two runs."""
        rng, shown = self.rng, self.snap["views"][key]
        legend = rules.load_record(shown["record_text"])
        ids = shown["alive_ids"]
        for _ in range(rng.randint(0, 4)):
            what = rng.randrange(9)
            if what == 0 and shown["notes"]:
                shown["notes"][rng.choice(sorted(shown["notes"]))] = rng.choice(WORDS) + "\r\nedited %d\r" % next(self.ids)
            elif what == 1 and ids:
                ids.remove(rng.choice(ids))
                shown["notes"] = {note: text for note, text in shown["notes"].items() if note in ids}
            elif what == 2:
                shown["retyped_ids"] = [item["box_id"] for item in legend["rows"] if rng.random() < 0.3]
            elif what == 3:
                shown["displaced_ids"] = [item for item in ids if rng.random() < 0.3]
            elif what == 4:
                shown["moved_by"], shown["displaced_ids"] = [rng.uniform(-5, 5), rng.uniform(-5, 5), 0.0], []
            elif what == 5:
                rng.choice(list(self.snap["materials"].values()))["bg"] = dict(self.layer())
            elif what == 6 and len(self.snap["materials"]) > 1:
                del self.snap["materials"][rng.choice(sorted(self.snap["materials"]))]
            elif what == 7:
                shown["scale"] = rng.choice((1, 48, 96, 500))
            elif what == 8:
                name = "Legend_" + rng.choice(WORDS[:9])
                if name.lower() not in [held.lower() for held in self.snap["type_names"]]:
                    self.snap["type_names"][name] = [next(self.ids), None]


class GeneratedLegendTests(unittest.TestCase):
    def test_after_a_run_the_same_request_is_up_to_date(self):
        seen = {"runs": 0, "reopened": 0, "types": 0}
        reasons = set()
        for seed in range(700):
            rng = random.Random(seed)
            legend = Legend(rng)
            asked = legend.state("new")
            if plan.build_plan(legend.snap, asked)["errors"]:
                continue
            with self.subTest(seed=seed):
                _, key = legend.run(asked)
                for turn in range(3):
                    legend.disturb(key)
                    asked = legend.state(key) if rng.random() < 0.6 else \
                        plan.initial_state(dict(legend.snap, active_view_id=key))
                    if turn == 0 and rng.random() < 0.6:
                        asked["remove_orphans"] = False
                    if rng.random() < 0.3:
                        asked["sizes"] = dict(asked["sizes"], **{rng.choice(("space", "gap", "box_w")): rng.choice(("1/2", "1/3", "1,5 mm"))})
                    if rng.random() < 0.15:
                        asked["line_weight"] = rng.choice((1, 4, 16))
                    if rng.random() < 0.15:
                        asked["prefix"] = rng.choice(("Legend_", "legend_", u"Légende "))
                    if rng.random() < 0.1:
                        asked["mode"] = "types"
                    shown = plan.build_plan(legend.snap, asked)
                    # A run needs a material: a legend whose materials are all gone has only rows to take away.
                    if shown["errors"] or not {item["material_id"] for item in asked["rows"]} & set(legend.snap["materials"]):
                        break
                    self.assertEqual(plan.surprises(shown, plan.build_plan(legend.snap, asked)), [])
                    if not shown["primary"]["enabled"]:
                        self.assertEqual(shown["status"]["lead"], "Up to date.", actions(shown))
                        continue
                    out, _ = legend.run(asked)
                    reasons.update(reason for action in out["actions"] for reason in action["reasons"])
                    again = plan.build_plan(legend.snap, asked)
                    self.assertEqual((again["errors"], again["status"]),
                                     ([], {"lead": "Up to date.", "rest": "Nothing to change."}), actions(again))
                    self.assertFalse(again["primary"]["enabled"])
                    seen["types" if asked["mode"] == "types" else "runs"] += 1
                    if asked["mode"] == "draw" and not any(a["action"] == "orphan" for a in out["actions"]):
                        start = plan.initial_state(dict(legend.snap, active_view_id=key))
                        reopened = plan.build_plan(legend.snap, start)
                        if not reopened["errors"]:
                            self.assertEqual(reopened["status"]["lead"], "Up to date.", actions(reopened))
                            seen["reopened"] += 1
        self.assertGreater(seen["runs"], 500, seen)
        self.assertGreater(seen["reopened"], 300, seen)
        self.assertGreater(seen["types"], 40, seen)
        self.assertEqual(reasons, {"sizes", "pitch", "gap", "scale", "line_weight", "prefix", "anchor", "label", "order", "slot",
                                   "missing_box", "missing_label", "type", "swatch", "position"} - {"anchor"})


# One legend with names that aren't ASCII, run here and on pyRevit's engines.
SCENARIO = u"""
def scenario(rules, plan):
    def layer(pattern, color):
        return {"pattern_id": pattern, "color": color}

    green = u"_PT-1_Gr\\u00fcn \\u7dd1"
    materials = {}
    for key, name, mark in ((1, green, u"PT-1"), (2, u"Level 10", u""), (3, u"Level 2", u"")):
        materials[key] = {"id": key, "name": name, "mark": mark, "description": u"", "in_use": True,
                          "fg": layer(70, "0,0,0"), "bg": layer(None, ""), "last_label": None}
    old = {"version": 1, "base_type_id": 4, "line_style_id": 30, "line_weight": 1, "scale": 48, "anchor": [1.0, 2.0, 0.0],
           "prefix": u"L\\u00e9gende_", "text_type_id": None,
           "sizes": {"box_w": 1.0 / 3, "box_h": 0.375, "pitch": 0.5, "gap": 0.125},
           "rows": [{"material_id": 1, "label": u"Gr\\u00fcn \\U0001f7e9 \\\\ one", "box_id": 101, "label_id": 201},
                    {"material_id": 2, "label": u"B", "box_id": 102, "label_id": 202}]}
    text = rules.dump_record(old)
    assert rules.dump_record(rules.load_record(text)) == text
    view = {"id": 10, "name": u"L\\u00e9gende", "kind": "drafting", "scale": 48, "why_not": u"", "record_text": text,
            "alive_ids": [101, 201, 102, 202], "displaced_ids": [], "retyped_ids": [], "moved_by": None,
            "notes": {201: u"Gr\\u00fcn neu\\r\\nzwei\\r", 202: u"B\\r"}}
    snapshot = {"metric": True, "materials": materials, "views": {10: view}, "active_view_id": 10,
                "base_types": [{"id": 4, "name": u"Schraffur \\u00fc", "masking": False, "line_weight": 1}],
                "stamped_types": {1: [501, u"L\\u00e9gende_PT-1"], 2: [502, u"L\\u00e9gende_B"]},
                "type_looks": {1: {"fg": layer(70, "0,0,0"), "bg": layer(None, ""), "masking": False, "line_weight": 1}},
                "type_names": {u"L\\u00e9gende_PT-1": [501, 1], u"L\\u00e9gende_B": [502, 2]},
                "text_style": u"Arial \\u00fc", "new_view_scale": None, "patterns": {"70": {"name": u"\\u00fc"}},
                "line_styles": [{"id": 30, "name": u"Thin Lines"}], "legend_source_id": None,
                "view_names": [u"L\\u00e9gende", u"Finish Legend"]}
    payload = plan.init_payload(snapshot, u"Haus \\u00fc", {"key": "view", "id": 1, "name": u"\\u00dc", "views": 1})
    state = payload["state"]
    shown = plan.build_plan(snapshot, state)
    other = dict(state, rows=[{"material_id": 2, "label": u"PT-1"}, {"material_id": 1, "label": u"B"},
                              {"material_id": 3, "label": u""}])
    swapped = plan.build_plan(snapshot, other)
    bad = plan.build_plan(snapshot, dict(state, target="new", new_name=u"L\\u00e9gende", prefix=u"\\u00fc:",
                                         sizes={"box_w": u"\\u00b2", "box_h": "1/0", "space": "0", "gap": "1,5 cm"}))
    return {"payload": payload, "shown": shown, "swapped": swapped, "bad": bad,
            "surprises": plan.surprises(shown, swapped), "record": rules.load_record(text),
            "newer": rules.record_status('{"version": 2, "rows": []}'), "junk": rules.record_status(u"\\u00fc"),
            "sizes": [rules.size_text(value, metric) for value in (0.75, 1.5, 1.0 / 3, 0.00001, -1e-17)
                      for metric in (False, True)],
            "scope": plan.scope_result({"key": "sheet", "views": 2, "number": u"A-1", "name": u"\\u00dc"}, [2, 1],
                                       [u"\\u00dc 10", u"\\u00dc 2"])}
"""

ENGINE_SCRIPT = u"""# -*- coding: utf-8 -*-
import json
import sys
import traceback

sys.path.append(json.loads({data}))
result = {{}}


def plain(value):
    # json.dumps on IronPython takes only ASCII text, so anything else goes as a character reference.
    if isinstance(value, basestring):
        return "".join(c if 32 <= ord(c) < 127 and c != "&" else "&#%d;" % ord(c) for c in value)
    if isinstance(value, dict):
        return dict((plain(u"{{}}".format(key)), plain(item)) for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    return value


try:
{scenario}
    result["run"] = scenario(__import__("{rules}"), __import__("{plan}"))
except Exception:
    result["error"] = traceback.format_exc()
print("{marker}" + json.dumps(plain(result)))
"""


def comparable(value):
    """What both engines can be compared by: text keys, rounded numbers, and characters outside UTF-16's first plane whole."""
    if isinstance(value, float):
        return round(value, 9)
    if isinstance(value, str):
        return value.encode("utf-16-le", "surrogatepass").decode("utf-16-le")
    if isinstance(value, dict):
        return {comparable(str(key)): comparable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [comparable(item) for item in value]
    return value


class IronPythonTests(unittest.TestCase):
    def test_the_modules_run_on_pyrevits_engines(self):
        for content in FILES.values():
            content.decode("ascii")
        namespace = {}
        exec(SCENARIO, namespace)
        here = namespace["scenario"](rules, plan)
        self.assertEqual([item["field"] for item in here["bad"]["errors"]], ["prefix", "box_w", "box_h", "new_name"])
        self.assertTrue(here["surprises"])
        self.assertEqual(here["shown"]["errors"], [])
        here = comparable(json.loads(json.dumps(here)))
        for runtime in (ironpython.NETFX, ironpython.NETCORE):
            with self.subTest(runtime=runtime):
                available, reason = ironpython.engine_available(runtime)
                if not available:
                    self.skipTest(reason)
                with tempfile.TemporaryDirectory(prefix="formwork-legend-ipy-") as folder:
                    write(folder)
                    script = ENGINE_SCRIPT.format(
                        data=repr(json.dumps(folder)), marker=ironpython.RESULT_MARKER, rules=RULES, plan=PLAN,
                        scenario="\n".join("    " + line for line in SCENARIO.strip().splitlines()))
                    done = ironpython.run_script(script, runtime, timeout=90)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                marker = ironpython.RESULT_MARKER
                sent = next(text[len(marker):] for text in done.stdout.splitlines() if text.startswith(marker))
                ran = json.loads(sent)
                self.assertNotIn("error", ran, unescaped(ran.get("error", "")))
                self.assertEqual(comparable(unescaped(ran["run"])), here)


def unescaped(value):
    """The character references of the engine's answer as characters again; html.unescape loses half characters."""
    if isinstance(value, str):
        return re.sub(r"&#(\d+);", lambda match: chr(int(match.group(1))), value)
    if isinstance(value, dict):
        return {unescaped(key): unescaped(item) for key, item in value.items()}
    if isinstance(value, list):
        return [unescaped(item) for item in value]
    return value


if __name__ == "__main__":
    unittest.main()
