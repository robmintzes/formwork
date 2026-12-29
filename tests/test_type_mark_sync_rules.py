"""Type Mark Sync's rules and Excel file, without Revit.

A wrong answer writes another material's mark into a type that every instance shares, or renames it, so the analysis is
checked branch by branch for what it decides: which material, and whether it warns. The sentences are free to change,
but every branch has its own."""

from __future__ import annotations

import datetime
import importlib
import io
import itertools
from pathlib import Path
import sys
import tempfile
import types
import unittest
import zipfile

from formwork_engine.adapters import layout, web_host
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.adapters.type_mark_sync import TOOL
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")
PACKAGE = layout.web_host_package(PROFILE.config.technical)
RULES, EXPORT = "bimxbert_typemark_rules", "bimxbert_typemark_export"


def generated():
    """The generated modules and the parts of the kit that they import, by where they go on the path."""
    library = layout.web_host_dir(PROFILE.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(PROFILE) + "/"
    wanted = {PACKAGE + "/__init__.py", PACKAGE + "/words.py", RULES + ".py", EXPORT + ".py"}
    files = web_host.render(PROFILE).files + render_tool(PROFILE, TOOL).files
    return {file.path[len(prefix):]: file.content for file in files for prefix in (library, folder)
            if file.path.startswith(prefix) and file.path[len(prefix):] in wanted}


class Sheet:
    def __init__(self, name):
        self.name, self.cells, self.widths, self.heights = name, {}, {}, {}
        self.frozen = self.filtered = None
        self.active = False

    def write_string(self, row, column, value, style):
        assert isinstance(value, str)
        self.cells[row, column] = (value, style)

    def write_number(self, row, column, value, style):
        assert type(value) is int
        self.cells[row, column] = (value, style)

    def set_column(self, first, last, width):
        self.widths[first] = width

    def set_row(self, row, height):
        self.heights[row] = height

    def freeze_panes(self, row, column):
        self.frozen = (row, column)

    def autofilter(self, *area):
        self.filtered = area

    def activate(self):
        self.active = True

    def row(self, number):
        return [self.cells[key][0] for key in sorted(self.cells) if key[0] == number]


class Book:
    """Stands in for xlsxwriter.Workbook and records what is written."""

    made: list = []

    def __init__(self, stream, options):
        self.stream, self.options, self.sheets = stream, options, []
        Book.made.append(self)

    def set_properties(self, properties):
        self.properties = properties

    def add_format(self, properties):
        return dict(properties)

    def add_worksheet(self, name):
        self.sheets.append(Sheet(name))
        return self.sheets[-1]

    def close(self):
        self.stream.write(b"closed")


def load(xlsxwriter):
    names = (PACKAGE, PACKAGE + ".words", RULES, EXPORT, "xlsxwriter")
    before = {name: sys.modules.pop(name) for name in names if name in sys.modules}
    with tempfile.TemporaryDirectory(prefix="formwork-typemark-") as folder:
        for path, content in generated().items():
            target = Path(folder, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        sys.path.insert(0, folder)
        sys.modules["xlsxwriter"] = xlsxwriter
        try:
            return importlib.import_module(RULES), importlib.import_module(EXPORT)
        finally:
            sys.path.remove(folder)
            for name in names:
                sys.modules.pop(name, None)
            sys.modules.update(before)


rules, export = load(types.SimpleNamespace(Workbook=Book))

IDS = itertools.count(100)


def layer(function, mark="", name=None, width=0.05):
    """A named material when it has a mark or a name, else <By Category>."""
    number = next(IDS) if mark or name is not None else None
    return {"function": function, "width": width, "core": function == "Structure",
            "material_id": number, "material_uid": number,
            "material_name": name if name is not None else "Mat " + mark if mark else "<By Category>",
            "material_mark": mark, "color": None}


def source(role, mark="", label="Body", **more):
    number = next(IDS)
    return dict({"key": "%s:%d" % (role, number), "role": role, "label": label, "material_id": number, "material_uid": number,
                 "material_name": "Mat " + mark, "material_mark": mark, "color": None}, **more)


def record(category, *layers, **more):
    number = next(IDS)
    out = {"type_id": number, "unique_id": "unique %d" % number, "category": category, "family_name": "Family", "type_name": "Type %d" % number,
           "rename_scope": "class:" + category, "type_mark": "", "type_mark_read_only": False,
           "placed_ids": [number * 10], "painted_count": 0, "painted_capped": False,
           "compound": category != "generic", "layers": [dict(item, index=i) for i, item in enumerate(layers)],
           "sources": [], "in_place": False, "instance_varies": [], "evidence_incomplete": [], "scan_incomplete": []}
    out.update(more)
    return out


def row(*args, **more):
    return rules.analyze([record(*args, **more)])[0]


def kinds(found):
    return [warning["kind"] for warning in found["warnings"]]


def slab(mark="CN-01"):
    return layer("Structure", mark, width=0.5)


def plain(function="Finish1"):
    return layer(function)


def membrane(mark="MB-01"):
    return layer("Membrane", mark, width=0.0)


OAK = "Wood - Oak"


class AnalysisTests(unittest.TestCase):
    def check(self, cases):
        """(what, record, base, index of the governing candidate, warning kinds); returns the sentences."""
        sentences = []
        for what, made, base, index, warned in cases:
            with self.subTest(what):
                found = rules.analyze([made])[0]
                chosen = None if index is None else found["candidates"][index]["key"]
                self.assertEqual((found["base"], found["auto_source"], kinds(found)), (base, chosen, warned))
                sentences.append(found["reason"])
                sentences += [warning["text"] for warning in found["warnings"]]
        for sentence in sentences:
            self.assertTrue(sentence.endswith("."), sentence)
            self.assertNotRegex(sentence, "(?i)\\b(un)?coded\\b|\u2014")
        return sentences

    def test_floors_and_ceilings(self):
        sentences = self.check([
            ("no layers", record("floors"), "nomark", None, []),
            ("only membranes", record("floors", membrane(), layer("Finish1", "A-1", width=0.0)), "nomark", None, []),
            ("the top shows", record("floors", layer("Finish1", "WD-01"), slab()), "auto", 0, []),
            ("under a membrane", record("floors", membrane(), layer("Finish1", "WD-01"), slab()), "auto", 1, []),
            ("by category, no mark", record("floors", plain(), slab("")), "nomark", None, []),
            ("named, no mark", record("floors", layer("Finish1", name=OAK), membrane()), "nomark", None, []),
            ("one finish mark", record("floors", plain(), layer("Finish2", "UL-01"), slab()), "auto", 1, ["exposed"]),
            ("two finishes, one mark",
             record("floors", plain(), layer("Finish2", "UL-01"), layer("Finish1", "UL-01")), "auto", 1, ["exposed"]),
            ("finishes differ",
             record("floors", plain(), layer("Finish2", "A-1"), layer("Finish2", "B-2")), "decision", None, []),
            ("named over a slab", record("floors", layer("Finish1", name=OAK), slab()), "decision", None, []),
            ("blank name over a slab", record("floors", layer("Finish1", name="   "), slab()), "decision", None, []),
            ("by category over one", record("floors", plain(), slab()), "auto", 1, ["exposed"]),
            ("by category over two alike", record("floors", plain(), slab(), slab()), "auto", 1, ["exposed"]),
            ("by category over two marks",
             record("floors", plain(), layer("Substrate", "PL-01"), slab()), "decision", None, []),
            ("ceiling from the room side", record("ceilings", slab("GB-9"), layer("Finish1", "PT-04")), "auto", 1, []),
            ("ceiling structure shows", record("ceilings", plain(), slab("CN-02"), membrane()), "auto", 1, []),
            ("basic ceiling", record("ceilings", compound=False), "nomark", None, []),
        ])
        # Two sentences come twice: the top showing under a membrane, and the warning for two finishes with one mark.
        self.assertEqual(len(set(sentences)), len(sentences) - 2)
        self.check([("named over an underlayment", record("floors", layer("Finish1", name=OAK), layer("Finish2", "UL-01")), "decision", None, []),
                    ("ceiling named", record("ceilings", layer("Finish2", "GB-9"), layer("Finish1", name=OAK)), "decision", None, [])])
        self.assertEqual([row("floors", plain())["kind"], row("ceilings", plain())["kind"],
                          row("ceilings", compound=False)["kind"]],
                         ["Compound floor", "Compound ceiling", "Basic ceiling"])
        floor = row("floors", plain(), slab())
        self.assertEqual([c["face"] for c in floor["candidates"]], ["TOP", ""])
        ceiling = row("ceilings", slab(), plain("Finish1"))
        self.assertEqual([c["face"] for c in ceiling["candidates"]], ["", "RCP"])

    def test_roofs(self):
        sentences = self.check([
            ("no thickness", record("roofs", membrane()), "nomark", None, []),
            ("faces differ", record("roofs", layer("Finish1", "RF-01"), slab(""), layer("Finish2", "SF-02")),
             "decision", None, []),
            ("top only", record("roofs", layer("Finish1", "RF-01"), slab("")), "auto", 0, []),
            ("faces alike", record("roofs", layer("Finish1", "RF-01"), layer("Finish2", "RF-01")), "auto", 0, []),
            ("soffit only", record("roofs", plain(), slab(""), layer("Finish2", "SF-02")), "auto", 2, []),
            ("nothing", record("roofs", plain(), slab("")), "nomark", None, []),
            ("one inside", record("roofs", plain(), slab(), plain("Finish2")), "auto", 1, ["exposed"]),
            ("alike inside", record("roofs", plain(), slab(), slab(), plain("Finish2")), "auto", 1, ["exposed"]),
            ("named face", record("roofs", plain(), slab(), layer("Finish2", name=OAK)), "decision", None, []),
            ("unnamed face", record("roofs", layer("Finish1", name=""), slab(), plain()), "decision", None, []),
            ("inside differs", record("roofs", plain(), layer("Insulation", "IN-01"), slab(), plain("Finish2")),
             "decision", None, []),
        ])
        self.assertEqual(len(set(sentences)), len(sentences))
        found = row("roofs", membrane(), plain(), slab(), plain("Finish2"), membrane())
        self.assertEqual([c["face"] for c in found["candidates"]], ["", "TOP / EXT", "", "BOTTOM / RCP", ""])
        self.assertEqual(found["kind"], "Basic roof")

    def test_sloped_glazing_and_generic_models(self):
        def glazing(*sources):
            return record("roofs", compound=False, sources=list(sources))

        def generic(*sources, **more):
            return record("generic", sources=list(sources), **more)

        sentences = self.check([
            ("no parts", glazing(), "nomark", None, []),
            ("panels", glazing(source("mullion"), source("panel", "GL-01")), "auto", 1, []),
            ("alike", glazing(source("panel", "GL-01"), source("mullion", "GL-01")), "auto", 0, []),
            ("glass unmarked", glazing(source("panel"), source("mullion")), "nomark", None, []),
            ("panels differ", glazing(source("panel", "GL-01"), source("panel", "GL-02")), "decision", None, []),
            ("a panel without one", glazing(source("panel", "GL-01"), source("panel")), "decision", None, []),
            ("a panel by category", glazing(source("panel", "GL-01"), dict(source("panel"), material_id=None, material_uid=None, material_name="<By Category>")), "auto", 0, []),
            ("mullions only", glazing(source("panel"), source("mullion", "MT-02")), "decision", None, []),
            ("parts differ", glazing(source("panel", "GL-01"), source("mullion", "MT-02")), "decision", None, []),
            ("one mark", generic(source("type_param", "WD-06"), source("geometry", "WD-06")), "auto", 0, []),
            ("two marks", generic(source("type_param", "WD-06"), source("geometry", "MT-02")), "decision", None, []),
            ("another on its instances", generic(source("type_param", "MT-02"), source("instance_param", "WD-01")), "decision", None, []),
            ("a family in it", generic(source("type_param", "WD-01"), source("nested", "MT-02")), "decision", None, []),
            ("only a family in it", generic(source("type_param"), source("nested", "MT-03")), "decision", None, []),
            ("a family in it alike", generic(source("type_param", "WD-01"), source("nested", "WD-01"), source("nested")), "auto", 0, []),
            ("the same on its instances", generic(source("type_param", "WD-01"), source("instance_param", "WD-01")), "auto", 0, []),
            ("no material", generic(), "nomark", None, []),
            ("no mark", generic(source("type_param")), "nomark", None, []),
            ("varies", generic(source("type_param", "WD-06"), instance_varies=["Finish"]), "nomark", None,
             ["instance"]),
            ("instance only", generic(source("type_param"), source("instance_param", "MT-01")), "nomark", None,
             ["instance"]),
        ])
        self.assertEqual(len(set(sentences)), len(sentences) - 4)     # the three clean panel cases, and three with one mark
        self.assertEqual(rules.analyze([glazing()])[0]["kind"], "Sloped glazing")
        bench = rules.analyze([generic(family_name="Bench", type_name="Long", in_place=True)])[0]
        self.assertEqual((bench["kind"], bench["display_name"], bench["rename_allowed"]),
                         ("In-place Generic Model", "Bench : Long", False))
        self.assertTrue(row("generic")["rename_allowed"])
        self.assertTrue(rules.analyze([generic(instance_varies=["Finish"])])[0]["blocked"])
        self.assertFalse(row("generic")["blocked"])

    def test_what_a_decision_is_between(self):
        """A mark in the type that comes from one of these says that somebody has decided."""
        for made, choices in (
                (record("roofs", layer("Finish1", "RF-01"), slab(), layer("Finish2", "SF-02")), [0, 2]),
                (record("floors", plain(), layer("Finish1", "A-1"), layer("Finish2", "B-2"), slab()), [1, 2]),
                (record("floors", plain(), layer("Substrate", "PL-01"), slab()), [1, 2]),
                (record("floors", layer("Finish1", name=OAK), layer("Finish2", "UL-01"), slab()), []),
                (record("roofs", compound=False, sources=[source("panel", "GL-01"), source("panel")]), []),
                (record("roofs", compound=False, sources=[source("panel", "GL-01"), source("mullion", "MT-02"), source("mullion")]), [0, 1]),
                (record("generic", sources=[source("type_param", "A-1"), source("geometry", "B-2"), source("instance_param", "C-3")]), [0, 1]),
                (record("roofs", layer("Finish1", "RF-01"), layer("Finish2", "SF-02"), scan_incomplete=["a floor"]), [])):
            found = rules.analyze([made])[0]
            self.assertEqual((found["base"], found["choices"]), ("decision", [found["candidates"][index]["key"] for index in choices]))

    def test_nothing_is_proposed_from_an_incomplete_scan(self):
        notes = ["the type of 1 placed floor could not be read"]
        for category in ("floors", "ceilings", "roofs"):
            with self.subTest(category):
                found = row(category, layer("Finish1", "WD-01"), scan_incomplete=notes)
                self.assertEqual((found["base"], found["auto_source"], found["incomplete"], kinds(found)),
                                 ("decision", None, True, ["incomplete"]))
                self.assertIn(notes[0], found["warnings"][0]["text"])
                self.assertEqual(rules.row_status(found, found["candidates"][0]["key"]), "missing")
        # What single instances couldn't say matters only where the proposal looked at them.
        self.assertEqual(row("floors", layer("Finish1", "WD-01"), evidence_incomplete=notes)["base"], "auto")
        self.assertEqual(row("roofs", layer("Finish1", "WD-01"), evidence_incomplete=notes)["base"], "auto")
        for category in ("roofs", "generic"):
            found = row(category, compound=False, sources=[source("panel" if category == "roofs" else "type_param",
                                                                  "GL-01")], evidence_incomplete=notes)
            self.assertEqual((found["base"], found["auto_source"]), ("decision", None))
        nothing = row("ceilings", compound=False, scan_incomplete=notes)
        self.assertEqual((nothing["base"], kinds(nothing)), ("nomark", ["incomplete"]))

    def test_paint_and_a_read_only_mark_are_warned_about(self):
        found = row("floors", layer("Finish1", "WD-01"), painted_count=3, type_mark_read_only=True)
        self.assertEqual(kinds(found), ["painted", "readonly"])
        self.assertIn("3 placed instances have", found["warnings"][0]["text"])
        capped = row("floors", layer("Finish1", "WD-01"), painted_count=1, painted_capped=True)
        self.assertIn("At least 1 placed instance has", capped["warnings"][0]["text"])


class StateTests(unittest.TestCase):
    def test_statuses_with_picks_and_typed_marks(self):
        def states(found, pick=None, typed=None):
            return rules.effective_mark(found, pick, typed), rules.row_status(found, pick, typed)

        for current, state in (("", "missing"), ("OLD", "mismatch"), (" WD-01 ", "insync")):
            found = row("floors", layer("Finish1", " WD-01 "), type_mark=current)
            self.assertEqual(states(found), ("WD-01", state))
        roof = row("roofs", layer("Finish1", "RF-01"), slab(""), layer("Finish2", "SF-02"))
        top, inside, soffit = [c["key"] for c in roof["candidates"]]
        self.assertEqual(states(roof), ("", "decision"))
        self.assertEqual(states(roof, soffit), ("SF-02", "missing"))
        self.assertEqual(states(roof, inside), ("", "decision"))          # it has no mark, so it can't be picked
        self.assertEqual(states(roof, "gone", "  "), ("", "decision"))
        self.assertEqual(states(roof, top, " X-1 "), ("X-1", "missing"))
        none = row("floors", plain(), type_mark="OLD")
        self.assertEqual(states(none), ("", "nomark"))
        self.assertEqual(states(none, typed="FL-9"), ("FL-9", "mismatch"))
        self.assertEqual(states(none, typed="OLD"), ("OLD", "insync"))
        blocked = row("generic", sources=[source("type_param", "WD-06")], instance_varies=["Finish"])
        self.assertEqual(rules.row_status(blocked, typed="GM-1"), "nomark")
        bench = row("generic", sources=[source("type_param", "WD-06"), source("instance_param", "MT-01")])
        self.assertEqual(states(bench, bench["candidates"][1]["key"]), ("", "decision"))      # what one instance has can't be picked
        self.assertEqual(states(bench, bench["candidates"][0]["key"]), ("WD-06", "missing"))
        self.assertEqual([s for s in rules.STATUSES if rules.is_checkable(s)], ["missing", "mismatch"])
        self.assertEqual([rules.STATUS_LABELS[s] for s in rules.STATUSES],
                         ["No Type Mark yet", "Mismatch", "Needs a decision", "No Material Mark", "In sync"])

    def test_rows_come_by_category_then_as_people_count(self):
        made = [record("generic", type_name="A", family_name="Z"), record("roofs", type_name="A"),
                record("floors", type_name="Floor 10"), record("floors", type_name="floor 2", type_id=9),
                record("floors", type_name="Floor 2", type_id=3, unique_id="its own", placed_ids=[1, 2]), record("ceilings", type_name="B")]
        rows = rules.analyze(made)
        self.assertEqual([r["display_name"] for r in rows], ["Floor 2", "floor 2", "Floor 10", "B", "A", "Z : A"])
        first = rows[0]
        self.assertEqual((first["key"], first["type_id"], first["placed"], first["type_name"]),
                         ("its own", 3, [1, 2], "Floor 2"))
        self.assertFalse({"name", "placed_ids", "placed_total"} & set(first))
        self.assertEqual(row("floors", rename_scope="")["rename_scope"], "category:floors")

    def test_marks_shared_within_a_category(self):
        rows = rules.analyze([record("floors", type_name="B", type_mark="WD-10", type_id=1),
                              record("floors", type_name="A", type_id=2),
                              record("floors", type_name="C", type_mark="WD-2", type_id=3),
                              record("floors", type_name="D", type_mark="WD-2", type_id=4),
                              record("ceilings", type_name="E", type_mark="WD-10", type_id=5),
                              record("floors", type_name="F", type_id=6)])
        found = rules.find_duplicates(rows, {2: " WD-10 "})
        self.assertEqual([(d["category"], d["mark"], d["names"], sorted(d["type_ids"]), d["changed"]) for d in found],
                         [("floors", "WD-2", ["C", "D"], [3, 4], []), ("floors", "WD-10", ["A", "B"], [1, 2], [2])])
        self.assertEqual(found[0]["category_label"], "Floors")
        self.assertEqual([d["mark"] for d in rules.find_duplicates(rows, {})], ["WD-2"])

    def test_marks_that_cannot_be_written(self):
        self.assertEqual(rules.validate_mark("WD-01"), "")
        self.assertEqual(rules.validate_mark("x" * 255), "")
        for mark in ("", "x" * 256, "A\nB", "A\tB"):
            self.assertTrue(rules.validate_mark(mark).endswith("."), repr(mark))


# (name, current Type Mark, proposed, suggestion)
SUGGESTIONS = [
    ("FELT PANELS - SP-XX", "", "SP-XY", "FELT PANELS - SP-XY"),
    ("FELT PANELS - PLACEHOLDER", "ACP-01", "SP-XY", ""),
    ("FL - WD-01 Oak", "WD-01", "WD-02", "FL - WD-02 Oak"),
    ("!FL - WD-01 Oak", "WD-01", "WD-02", "!FL - WD-02 Oak"),
    ('~CLG - _ACT-101_ 5/8" GWB', "ACT-101", "ACT-102", '~CLG - _ACT-102_ 5/8" GWB'),
    ("_FIN - Plaster - PT-04", "PT-04", "PT-05", "_FIN - Plaster - PT-05"),
    ("FL - ABC-WD-01 / TL-02", "WD-01", "WD-02", ""),
    ("WD-01 over WD-01", "WD-01", "WD-02", ""),
    ("FL - WD-01 / CN-01", "", "WD-02", ""),
    ("FL - WD-02 Oak", "", "WD-02", ""),
    ("FL - WD-01 Oak", "WD-01", "WD-01", ""),
    ("FL - WD-01 Oak", "WD-02", "WD-02", "FL - WD-02 Oak"),
    ('GL - LOW-IRON 1/2"', "", "GL-01", ""),
    ("FL - LOW-E Glass", "", "GL-01", ""),
    ('FL - 3/4" WD-01 "Oak"', "", "WD-03", 'FL - 3/4" WD-03 "Oak"'),
    ("Floor Oak Plank", "Oak", "WD-01", "Floor WD-01 Plank"),
    ("FL - wd-01 oak", "WD-01", "WD-02", ""),
    ("FL - ABC-WD-01", "", "ABC-WD-02", "FL - ABC-WD-02"),
    ("CLG - MT-XY Slat", "", "MT-02", "CLG - MT-02 Slat"),
    ("FL - WD-01 Oak", "", "", ""),
    ("_SP-XX_Felt Panel", "ACP-01", "SP-XY", "_SP-XY_Felt Panel"),
    ("Caf\u00e9WD-01 Oak", "WD-01", "WD-02", ""),
    ("FL \u4e2dWD-01", "WD-01", "WD-02", ""),
    ("FL WD-01\u00e9", "WD-01", "WD-02", ""),
    ("FL WD-01\u0661", "WD-01", "WD-02", ""),
    ("Caf\u00e9 WD-01", "WD-01", "WD-02", "Caf\u00e9 WD-02"),
    ("WD-01_Ch\u00eane", "WD-01", "WD-02", "WD-02_Ch\u00eane"),
    ("\U00010400WD-01", "WD-01", "WD-02", ""),
    ("FL WD-01\U00010400", "WD-01", "WD-02", ""),
    ("\U00010400 WD-01", "WD-01", "WD-02", "\U00010400 WD-02"),
    ('FIN - Rubber Border SF-73101 - 1"', "SP-02B", "SF-73102", 'FIN - Rubber Border SF-73102 - 1"'),
    ('FIN - Rubber Field SF-73102 - 1"', "SP-02A", "SF-73102", ""),
    ("CLG - ACOUSTIC-101 Tile", "", "ACOUSTIC-102", "CLG - ACOUSTIC-102 Tile"),
    ("WALL - SP-XYXYX Felt", "", "SP-01", "WALL - SP-01 Felt"),
    ("GL - EXTRA-CLEAR Glass", "", "GL-01", ""),
    ("FL - SF-73101\u00b2 / WD-01", "", "WD-02", "FL - SF-73101\u00b2 / WD-02"),
    ("FL - A12 SF-73101", "A12", "A12", ""),
    ("FL - SF-73101 / WD-01", "", "WD-02", ""),
    ("CLG - ABC-ACOUSTIC-101 Panel", "", "ABC-ACOUSTIC-102", "CLG - ABC-ACOUSTIC-102 Panel"),
    ("FL - UL-D916 2HR", "", "CN-01", ""),
    ("FL - WD-01 on UL-D916", "", "WD-02", "FL - WD-02 on UL-D916"),
    ("FL - UL-D916", "UL-D916", "CN-01", ""),
    ("Roof R-30", "", "MT-01", ""),
    ("R-1 Zinc", "R-1", "R-2", "R-2 Zinc"),
    ("Roof U-0.25", "", "MT-01", ""),
    ("FL - WD-01.5", "", "WD-02", ""),
    ("3 mm build up", "3", "CN-01", ""),
    ('3/4" Oak', "3/4", "CN-01", ""),
    ("Wall 2hr", "2", "CN-01", ""),
    ("Fire 2 Hr", "2", "CN-01", ""),
    ("3 Mmosaic", "3", "4", "4 Mmosaic"),
    ('FL - 3" Slab', "3", "CN-01", ""),
    ('FL - 3/4" Oak', "4", "WD-01", ""),
    ("FL - 1.5 mm Vinyl", "5", "VN-01", ""),
    ("Floor 3 Oak", "3", "4", "Floor 4 Oak"),
    ("Oak 3", "3", "4", "Oak 4"),
    ("Oak W3/B", "W3", "W4", "Oak W4/B"),
    ("Roof U-0.25", "U-0", "MT-01", ""),
    ("WD-01.5 Oak", "WD-01", "WD-02", ""),
    ('Oak 1 1/2"', "1", "WD-01", ""),
    ("Tile 12 x 24", "12", "TL-01", ""),
    ("Tile 12\" x 24", "24", "TL-01", ""),
    ("Tile 3, 12 mm", "3", "4", "Tile 4, 12 mm"),
    ('Floor 1 \u00bd" Oak', "1", "TL-01", ""),
    ("Floor 1\u00bd Oak", "1", "TL-01", ""),
    ("Floor \u00be x 3 Oak", "3", "TL-01", ""),
    ("Tile 12 mm x 24", "24", "TL-01", ""),
    ("Tile 12 mm x 24", "12", "TL-01", ""),
    ("TILE 12 X 24", "X", "TL-01", ""),
    ("TILE 12\u00d724", "24", "TL-01", ""),
    ("TILE 12 X 24 X 3", "3", "TL-01", ""),
    ("TILE X 24", "X", "TL-01", "TILE TL-01 24"),
    ("WD-01 x 24 mm", "WD-01", "WD-02", "WD-02 x 24 mm"),
    ('CPT-03 12" x 24"', "CPT-03", "CPT-01", 'CPT-01 12" x 24"'),
    ("Type 5 X", "5", "6", "Type 6 X"),
    ("Oak W3 x 24", "W3", "W4", "Oak W4 x 24"),
]


class NameTests(unittest.TestCase):
    def test_what_nobody_can_see(self):
        nothing = [u"\u200b", u"\ufeff", u"\u200d", u"\u3164", u" \u00ad ", u"\ufe0f"]
        row = {"type_id": 1, "type_name": "Oak"}
        for value in nothing:
            self.assertIn("nothing in it that can be seen", rules.validate_mark(value), repr(value))
            self.assertIn("nothing in it that can be seen", rules.type_name_problem(value, row, {}, "", {}), repr(value))
        for value in (u"CPT\u200b-01", u"\ufeffCPT-01", u"CPT-01\u202e", u"CPT\u00ad01", "CPT\n01"):
            self.assertIn("another hidden character", rules.validate_mark(value), repr(value))
            self.assertIn("another hidden character", rules.type_name_problem(value, row, {}, "", {}), repr(value))
        for value in (u"\u0646\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645", u"CPT-01 \u2714\ufe0f", u"Gr\u00fcn\u00a01"):
            self.assertEqual((rules.validate_mark(value), rules.type_name_problem(value, row, {}, "", {})), ("", ""), "at home in its script")

    def test_suggestions(self):
        for name, current, proposed, expected in SUGGESTIONS:
            with self.subTest(name=name, current=current, proposed=proposed):
                self.assertEqual(rules.suggest_type_name(name, current, proposed), expected)
        self.assertEqual(rules.suggest_type_name("FL - WD-01", None, None), "")

    def test_codes_and_tokens(self):
        name = "!FL - WD-01 / LOW-IRON / wd-02 / ACT-101 / SP-XX_WD-01A"
        self.assertEqual([code for _start, _end, code in rules.code_tokens(name)],
                         ["WD-01", "ACT-101", "SP-XX", "WD-01A"])
        self.assertEqual(rules.token_spans("WD-01 WD-012 _WD-01_", "WD-01"), [(0, 5), (14, 19)])
        self.assertEqual(rules.token_spans("WD-01", ""), [])
        self.assertEqual([rules.is_token_char(c) for c in "a7-_ \u00bd\ud801"],
                         [True, True, True, False, False, True, True])

    def test_problems_with_a_name(self):
        own = {"type_id": 10, "type_name": "FL - WD-01 Oak"}
        names = {10: "FL - WD-01 Oak", 12: " FL - CN-01 Slab ", 13: "!FL - Terrazzo"}
        queued = {"fl - tz-02": [11], "fl - wd-03": [10]}

        def problem(name):
            return rules.type_name_problem(name, own, rules.names_by_key(names), list("{}[]|;<>?`:~"), queued)

        for name in ("FL - WD-02 Oak", "!FL - WD-02 Oak", "FL - wd-01 Oak", "FL - WD-03", "x" * 255):
            self.assertEqual(problem(name), "", name)
        self.assertIn("\"FL - CN-01 Slab\"", problem("fl - cn-01 slab  "))
        self.assertIn(" ~ ", problem("!~FL - WD-02 Oak"))
        self.assertIn(" [ ] : ", problem("FL: [WD-01] [Oak]"))
        found = [problem(name) for name in ("   ", None, "x" * 256, "FL\nWD", "FL - TZ-02", "FL - CN-01 Slab")]
        self.assertEqual(found[0], found[1])
        self.assertEqual(len(set(found)), 5)
        self.assertTrue(all(text.endswith(".") for text in found), found)
        # Two types may already share a name: the other one still counts.
        self.assertTrue(rules.type_name_problem("fl - wd-01 oak", own, rules.names_by_key({**names, 14: "FL - WD-01 Oak"}), [], {}))

    def test_a_new_name_is_trimmed_and_compared_without_case(self):
        own = {"type_name": "FL - WD-01"}
        self.assertEqual(rules.planned_type_name(own, "  "), "")
        self.assertEqual(rules.planned_type_name(own, None), "")
        self.assertEqual(rules.planned_type_name(own, "\u00a0FL - WD-01 "), "")
        self.assertEqual(rules.planned_type_name(own, " fl - wd-01 "), "fl - wd-01")
        self.assertEqual(rules.trim_name("\u3000a\u00a0b\u2009"), "a\u00a0b")
        self.assertEqual(rules.trim_name("\ufeffa\x1c"), "\ufeffa\x1c")
        self.assertEqual(rules.name_key("  FL - Oak "), rules.name_key("fl - oak"))


ROW = {"category": "Floors", "kind": "Compound floor", "name": "FL - Oak", "new_name": "", "placed": 3,
       "checked": True, "material": "_WD-01_Oak", "material_mark": "WD-01", "mark": "", "new_mark": "WD-01",
       "status": "No Type Mark yet", "notes": ""}
NOW = datetime.datetime(2030, 1, 2, 15, 4)


def table_row(**values):
    return dict(ROW, **values)


class WorkbookTests(unittest.TestCase):
    def test_both_tabs(self):
        rows = [table_row(), table_row(category="Ceilings", status="In sync", checked=False, placed=0,
                                       notes="A long note. " * 30),
                table_row(category="Ceilings", status="No Type Mark yet", name="=HYPERLINK(\"x\")", notes="<r>a</r>")]
        data = export.workbook(rows, [("Model", "-Lobby"), ("Scope", "Whole model")], "Type Mark Sync", "A firm", NOW)
        self.assertEqual(data, b"closed")
        book = Book.made[-1]
        self.assertFalse(book.options["strings_to_formulas"])
        self.assertEqual(book.properties, {"title": "Type Mark Sync", "author": "A firm"})
        first, summary = book.sheets
        self.assertEqual((first.name, summary.name, first.active, first.frozen, first.filtered),
                         ("Types", "Summary", True, (1, 0), (0, 0, 3, 11)))
        self.assertEqual(first.row(0), ["Category", "Kind", "Type", "New type name", "Placed", "Checked", "Material",
                                        "Material Mark", "Type Mark", "New Type Mark", "Status", "Notes"])
        self.assertEqual(first.row(1), ["Floors", "Compound floor", "FL - Oak", "", 3, "Yes", "_WD-01_Oak", "WD-01",
                                        "", "WD-01", "No Type Mark yet", ""])
        self.assertEqual(first.row(2)[4:6], [0, ""])
        self.assertEqual((first.row(3)[2], first.row(3)[11]), ("'=HYPERLINK(\"x\")", "'<r>a</r>"))
        self.assertEqual({first.cells[1, at][1].get("font_name") for at in (7, 8, 9)}, {"Consolas"})
        self.assertTrue(first.cells[2, 11][1]["text_wrap"])
        self.assertEqual(sorted(first.heights), [2])
        self.assertTrue(all(low <= first.widths[at] <= high
                            for at, (_key, _header, low, high) in enumerate(export.COLUMNS)))
        lines = [summary.row(number) for number in range(16)]
        self.assertEqual(lines, [["Type Mark Sync"], [], ["Model", "'-Lobby"], ["Scope", "Whole model"],
                                 ["Exported", "2030-01-02 15:04"], [], ["Status", "Types"], ["No Type Mark yet", 2],
                                 ["In sync", 1], [], ["Category", "Types", "Checked"], ["Floors", 1, 1],
                                 ["Ceilings", 2, 1], [], [], []])

    def test_no_rows(self):
        export.workbook([], [], "Title", "A firm", NOW)
        first, summary = Book.made[-1].sheets
        self.assertEqual((first.filtered, sorted({row for row, _column in first.cells})), ((0, 0, 1, 11), [0]))
        self.assertEqual(summary.row(4), ["Status", "Types"])

    def test_text_is_never_a_formula_and_fits_a_cell(self):
        for value in ("=1", "+1", "-2", "@SUM(A1)", "\tTab", "\rCR", "  =1", "\x00=1", "\x1f\x02 @S"):
            self.assertEqual(export.cell_text(value), "'" + value, repr(value))
        for value in ("WD-01", "Oak - Select", "\x01WD-01", ""):
            self.assertEqual(export.cell_text(value), value)
        self.assertEqual((export.cell_text(None), export.cell_text(3)), ("", "3"))
        self.assertEqual(len(export.cell_text("=" * 40000)), 32767)
        pair = chr(0xD83D) + chr(0xDE00)                 # one character as IronPython holds it
        self.assertEqual(export.cell_text("a" * 32766 + pair), "a" * 32766)
        self.assertTrue(export.cell_text("<r>" + "a" * 32760 + "</r>tail").startswith("'<r>"))
        self.assertEqual([export.line_count(v, 30) for v in ("", "a" * 58, "a\nb\nc", "a\n" * 40)], [1, 2, 3, 8])

    def test_a_real_file_opens_and_holds_no_formula(self):
        try:
            real = importlib.import_module("xlsxwriter")
        except ImportError:
            self.skipTest("xlsxwriter is not installed")
        data = load(real)[1].workbook([table_row(name="=1+1", notes="<r>x</r>")], [("Model", "Lobby")], "Title",
                                      "A firm", NOW)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            parts = {name: archive.read(name).decode("utf-8") for name in archive.namelist()}
        self.assertIn('name="Types"', parts["xl/workbook.xml"])
        self.assertIn('name="Summary"', parts["xl/workbook.xml"])
        self.assertIn('state="frozen"', parts["xl/worksheets/sheet1.xml"])
        self.assertNotIn("<f>", parts["xl/worksheets/sheet1.xml"])
        self.assertIn("&lt;r&gt;x", parts["xl/sharedStrings.xml"])
        self.assertIn("'=1+1", parts["xl/sharedStrings.xml"])


if __name__ == "__main__":
    unittest.main()
