"""Materials Batch's rules without Revit: reading a file, what a Mark says, graphics, and the review.

The file wins over the project, so a wrong answer here renames, creates, or changes the wrong material. The review is
checked for which material each row is and what happens to it. The sentences are free to change, except where they
name materials or rows."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from xml.sax.saxutils import escape
import zipfile

from formwork_engine.adapters import layout, web_host
from formwork_engine.adapters.materials_batch import TOOL
from formwork_engine.adapters.tool_port import render_tool
from tests.support import ironpython
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")
PACKAGE = layout.web_host_package(PROFILE.config.technical)
SOURCE_NAME, GRAPHICS_NAME, REVIEW_NAME = ("bimxbert_materials_" + name for name in ("source", "graphics", "review"))


def generated():
    """The generated modules and the parts of the kit that they import, by where they go on the path."""
    library = layout.web_host_dir(PROFILE.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(PROFILE) + "/"
    wanted = {PACKAGE + "/__init__.py", PACKAGE + "/words.py", "standards.csv"} | {
        name + ".py" for name in (SOURCE_NAME, GRAPHICS_NAME, REVIEW_NAME)}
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
    names = (PACKAGE, PACKAGE + ".words", SOURCE_NAME, GRAPHICS_NAME, REVIEW_NAME)
    before = {name: sys.modules.pop(name) for name in names if name in sys.modules}
    with tempfile.TemporaryDirectory(prefix="formwork-materials-") as folder:
        write(folder)
        sys.path.insert(0, folder)
        try:
            return tuple(importlib.import_module(name) for name in (SOURCE_NAME, GRAPHICS_NAME, REVIEW_NAME))
        finally:
            sys.path.remove(folder)
            for name in names:
                sys.modules.pop(name, None)
            sys.modules.update(before)


source, graphics, review = load()


def write_xlsx(path, sheets, shared=False):
    """A minimal workbook. sheets: [(name, rows)]; a row is a list of texts, and None is no cell."""
    strings: list[str] = []

    def cell(ref, value):
        if not shared:
            return '<c r="{}" t="inlineStr"><is><t>{}</t></is></c>'.format(ref, escape(value))
        strings.append(value)
        return '<c r="{}" t="s"><v>{}</v></c>'.format(ref, len(strings) - 1)

    main = source.MAIN_NS
    with zipfile.ZipFile(path, "w") as archive:
        entries, rels = [], []
        for number, (name, rows) in enumerate(sheets, start=1):
            entries.append('<sheet name="{}" sheetId="{}" r:id="rId{}"/>'.format(name, number, number))
            rels.append('<Relationship Id="rId{0}" Target="worksheets/sheet{0}.xml"/>'.format(number))
            body = "".join(
                '<row r="{}">{}</row>'.format(line, "".join(
                    cell(chr(65 + column) + str(line), value) for column, value in enumerate(values)
                    if value is not None))
                for line, values in enumerate(rows, start=1))
            archive.writestr("xl/worksheets/sheet{}.xml".format(number),
                             '<worksheet xmlns="{}"><sheetData>{}</sheetData></worksheet>'.format(main, body))
        archive.writestr("xl/workbook.xml", '<workbook xmlns="{}" xmlns:r="{}"><sheets>{}</sheets></workbook>'.format(
            main, source.DOC_REL_NS, "".join(entries)))
        archive.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="{}">{}</Relationships>'.format(
            source.PKG_REL_NS, "".join(rels)))
        if shared:
            archive.writestr("xl/sharedStrings.xml", '<sst xmlns="{}">{}</sst>'.format(
                main, "".join("<si><t>{}</t></si>".format(escape(value)) for value in strings)))


class TempFolder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="formwork-materials-files-")
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def file(self, name, content):
        path = self.folder / name
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return str(path)

    def workbook(self, name, sheets, shared=False):
        path = str(self.folder / name)
        write_xlsx(path, sheets, shared)
        return path


class GeneratedTests(unittest.TestCase):
    def test_the_modules_are_ascii_and_name_no_firm(self):
        for path, content in FILES.items():
            with self.subTest(path):
                content.decode("ascii")
                if path.startswith("bimxbert_materials_"):
                    self.assertNotIn(b"RG Standard", content)


class MarkTests(unittest.TestCase):
    def test_a_mark_is_read_from_the_right(self):
        cases = [
            # mark, prefix, code, item, keys, numbered, placeholder
            ("PS-TL-01A", "PS", "TL", "01A", ["PS:TL", "TL"], True, False),
            ("RF-GR-TL-04B", "RF-GR", "TL", "04B", ["RF-GR:TL", "TL"], True, False),
            ("tl_07", "", "TL", "07", ["TL"], True, False),
            ("P-TL-01", "P", "TL", "01", ["P:TL", "TL"], True, False),
            ("TL-XX", "", "TL", "XX", ["TL"], False, True),
            ("PT-LOBBY", "", "PT", "LOBBY", ["PT"], False, False),
            ("PS-XY-01", "", "", "", [], False, False),
            ("", "", "", "", [], False, False),
        ]
        for mark, prefix, code, item, keys, numbered, placeholder in cases:
            with self.subTest(mark=mark):
                found = source.parse_material_mark(mark)
                self.assertEqual(
                    (found["scope_prefix"], found["finish_code"], found["item_code"], found["mapping_candidates"],
                     found["is_numbered"], found["is_placeholder"]),
                    (prefix, code, item, keys, numbered, placeholder))

    def test_a_firms_own_codes_come_from_its_marks_and_its_standards(self):
        cases = [
            # marks, standards, codes beyond the defaults
            (["LAM-01"], {}, {"LAM"}),
            (["L2-LAM-01"], {}, {"LAM"}),
            (["lam_xx"], {}, {"LAM"}),
            (["LVT-01", "PS-LVT-02", "A-101"], {}, {"LVT", "A"}),
            (["XX-01"], {}, set()),
            (["01-LAM"], {}, set()),
            (["LAM"], {}, set()),
            (["AB1-01"], {}, set()),
            (["PS-TL-01", "L2-TL-01", None, ""], {}, set()),
            (["PS-VT-01"], {"LOBBY:VT": {}, "xy": {}}, {"VT", "XY"}),
        ]
        for marks, standards, extra in cases:
            with self.subTest(marks=marks):
                self.assertEqual(source.finish_codes(marks, standards), source.DEFAULT_FINISH_CODES | extra)
        codes = source.finish_codes(["PS-LAM-01"])
        self.assertEqual(source.parse_material_mark("PS-LAM-01", codes)["scope_prefix"], "PS")
        self.assertEqual(source.parse_material_mark("PS-LAM-01")["finish_code"], "")
        self.assertIsInstance(codes, frozenset)

    def test_leftovers_never_cross_into_a_prefix_that_is_not_loaded(self):
        cases = [
            (["GR-TL-01A", "GR-MT-01"], {"GR-TL-99": True, "PS-TL-01": False, "TL-01": False}),
            (["TL-01", "MT-01"], {"TL-99": True, "GR-TL-01": False, "CUSTOM MATERIAL": False}),
        ]
        for marks, expected in cases:
            scope = source.deprecation_scope(marks)
            for mark, inside in expected.items():
                with self.subTest(marks=marks, mark=mark):
                    self.assertIs(source.mark_is_in_deprecation_scope(mark, scope), inside)

    def test_placeholders_are_looked_for_with_the_prefix_first(self):
        for mark, expected in (("PS-TL-01A", ["PS-TL-XX", "TL-XX"]), ("TL-01", ["TL-XX"]), ("XY-01", [])):
            with self.subTest(mark=mark):
                self.assertEqual(source.placeholder_mark_candidates(mark), expected)

    def test_an_entry_for_a_prefix_wins_over_the_code_alone(self):
        defaults = {"TL": {"SurfaceFgPattern": "Generic"}, "PS:TL": {"SurfaceFgPattern": "Public"}}
        for mark, key, pattern in (("PS-TL-01", "PS:TL", "Public"), ("GR-TL-01", "TL", "Generic")):
            with self.subTest(mark=mark):
                found, entry = source.select_mapping_for_mark(mark, defaults)
                self.assertEqual((found, entry["SurfaceFgPattern"]), (key, pattern))

    def test_a_rows_identity_is_its_mark_or_its_name(self):
        for mark, name, key in (("ps-tl-03", "Oak", "PS-TL-03"), ("  ", "White Oak", "name:white oak"),
                                (None, None, "")):
            with self.subTest(mark=mark, name=name):
                self.assertEqual(source.row_key(mark, name), key)
        for stored, key in (("NAME:White Oak", "name:white oak"), ("tl-01", "TL-01")):
            with self.subTest(stored=stored):
                self.assertEqual(source.normalize_key(stored), key)

    def test_a_code_behind_a_prefix_with_a_number(self):
        for mark, code in (("LVL-02-LAM-01", "LAM"), ("FL-3-BRK-XX", "BRK"), ("LAM-01-02", "LAM")):
            with self.subTest(mark=mark):
                self.assertEqual(source.finish_codes([mark]) - source.DEFAULT_FINISH_CODES, {code})

    def test_colors(self):
        cases = [
            ("128,128,128", (128, 128, 128)),
            ("Light Gray = 128, 128, 128", (128, 128, 128)),
            ("1;2;3", (1, 2, 3)),
            ("300,1,1", None),
            ("1000,1,1", None),
            ("1,1,1000", None),
            ("green", None),
            ("a = b", None),
        ]
        for text, color in cases:
            with self.subTest(text=text):
                found, warning = source.parse_color(text)
                self.assertEqual(found, color)
                self.assertEqual(warning is None, color is not None)
        for blank in ("", None):
            with self.subTest(blank=blank):
                self.assertEqual(source.parse_color(blank), (None, None))


class ReadingTests(TempFolder):
    def test_a_head_row_under_titles_is_found_and_the_tools_own_sheets_are_not_read(self):
        sheets = [
            ("_MaterialsBatch", [["Mark", "Name"], ["TL-99", "Not this"]]),
            ("Report", [["Item report"], ["Project", "Sample"], ["Control #", "Item Name", "Revision Date"],
                        ["PS-TL-01A", "Mosaic Tile"], ["PS-MT-01", "Bronze"], [None, None]]),
        ]
        for shared in (False, True):
            with self.subTest(shared_strings=shared):
                path = self.workbook("report.xlsx", sheets, shared)
                found = source.read_material_source(path)
                self.assertEqual(found, {"warnings": [], "rows": [
                    {"mark": "PS-TL-01A", "name": "Mosaic Tile", "comments": "", "row_number": 4},
                    {"mark": "PS-MT-01", "name": "Bronze", "comments": "", "row_number": 5}]})

    def test_other_column_names_are_read(self):
        path = self.file("export.csv", "Material Code,Description,Notes\nGR-WC-03,Wallcovering,Check seams\n")
        self.assertEqual(source.read_material_source(path)["rows"], [
            {"mark": "GR-WC-03", "name": "Wallcovering", "comments": "Check seams", "row_number": 2}])

    def test_warnings_name_the_file_the_prefixes_and_the_rows_without_a_code(self):
        marks = ["PS-TL-01", "GR-TL-02", "XY-5"]
        path = self.file("mixed.csv", "Mark,Name\n" + "".join(mark + ",A\n" for mark in marks))
        warnings = source.read_material_source(path)["warnings"]
        self.assertEqual(len(warnings), 2)
        self.assertRegex(warnings[0], r"mixed\.csv.*GR, PS")
        self.assertRegex(warnings[1], r"mixed\.csv.*\b1 row\b")
        self.assertEqual(len(source.read_material_source(path, source.finish_codes(marks))["warnings"]), 1)

    def test_accented_names_survive_every_encoding_that_excel_saves(self):
        names = [u"Façade Limestone", u"Crème Brûlée Paint"]
        content = u"Mark,Name\r\nPS-ST-01,{}\r\nGR-PT-02,{}\r\n".format(*names)
        for encoding in ("utf-8", "utf-8-sig", "cp1252"):
            with self.subTest(encoding=encoding):
                path = self.file(encoding + ".csv", content.encode(encoding))
                self.assertEqual([row["name"] for row in source.read_material_source(path)["rows"]], names)

    def test_a_csv_that_cannot_be_decoded_says_how_to_save_it(self):
        path = self.file("bad.csv", b"Mark,Name\r\nTL-03,Tile \x81\r\n")
        with self.assertRaisesRegex(ValueError, r"bad\.csv.*CSV UTF-8"):
            source.read_material_source(path)

    def test_a_file_without_a_mark_column_shows_its_column_names(self):
        rows = [[None], ["Number", "Label"], ["1", "2"]]
        cases = [self.file("none.csv", "\nNumber,Label\n1,2\n"),
                 self.workbook("none.xlsx", [("_MaterialsBatch", [["Mark"]]), ("Data", rows)])]
        for path in cases:
            with self.subTest(path=Path(path).name):
                with self.assertRaises(source.NoMarkColumn):
                    source.read_material_source(path)
                self.assertEqual(source.first_row_values(path), ["Number", "Label"])

    def test_files_that_cannot_be_read(self):
        for path in (self.file("list.txt", "Mark\n"), self.file("broken.xlsx", "not a workbook")):
            with self.subTest(path=Path(path).name):
                with self.assertRaisesRegex(ValueError, re.escape(Path(path).name)):
                    source.read_material_source(path)
                self.assertEqual(source.first_row_values(path), [])
        self.assertEqual(source.first_row_values(str(self.folder / "missing.csv")), [])


STANDARD = {"TL": dict(graphics.blank_values(), SurfaceFgPattern='4" Tile [Model]',
                       SurfaceFgColor="Light Gray = 192,192,192")}
TILE = graphics.standard_values_for_mark("PS-TL-03", STANDARD)[1]


def blank(**values):
    return dict(graphics.blank_values(), **values)


class StandardsFileTests(TempFolder):
    def test_the_fields_are_in_the_order_of_their_columns(self):
        self.assertEqual(graphics.GRAPHICS_FIELDS, (
            "SurfaceFgPattern", "SurfaceFgColor", "SurfaceBgPattern", "SurfaceBgColor",
            "CutFgPattern", "CutFgColor", "CutBgPattern", "CutBgColor",
            "ShadingColor", "ShadingUseRenderAppearance", "ShadingTransparency"))
        self.assertEqual([field for field, _ in graphics.COLUMN_HEADERS], list(graphics.GRAPHICS_FIELDS))

    def test_the_file_beside_the_script_comes_empty(self):
        path = self.file("standards.csv", FILES["standards.csv"])
        self.assertEqual(graphics.load_standards(path), {})

    def test_a_firms_file_is_read_under_any_head_name(self):
        for head in ("FinishCode", "Finish Code", "Key", "Code"):
            with self.subTest(head=head):
                content = "Our standards\n{},Surface Pattern,Surface Pattern Target,Cut Pattern Color\ntl,Tile,Model,\"1,2,3\"\n,x,,\n".format(head)
                found = graphics.load_standards(self.file("standards.csv", content))
                self.assertEqual(list(found), ["TL"])
                values = graphics.standard_values_for_mark("PS-TL-01", found)[1]
                self.assertEqual((values["SurfaceFgPattern"], values["CutFgColor"]), ("Tile [Model]", "1,2,3"))

    def test_a_workbook_is_read_like_a_csv(self):
        path = self.workbook("standards.xlsx", [("Standards", [["Key", "SurfaceFgPattern"], ["LOBBY:TL", "None"]])])
        self.assertEqual(graphics.load_standards(path)["LOBBY:TL"]["SurfaceFgPattern"], "None")

    def test_a_file_without_the_key_column_is_refused(self):
        for content in ("Name,Color\nTile,1\n", ""):
            with self.subTest(content=content):
                with self.assertRaisesRegex(ValueError, "standards.csv"):
                    graphics.load_standards(self.file("standards.csv", content))

    def test_the_version_follows_the_content(self):
        first = graphics.standards_version(self.file("a.csv", "Key\n"))
        self.assertEqual(len(first), 12)
        self.assertEqual(first, graphics.standards_version(self.file("b.csv", "Key\n")))
        self.assertNotEqual(first, graphics.standards_version(self.file("c.csv", "Key\nTL\n")))


class GraphicsTests(unittest.TestCase):
    def test_the_key_with_a_prefix_wins_and_a_missing_one_has_no_values(self):
        standards = {"TL": blank(SurfaceFgPattern="Tile [Model]"), "PS:TL": blank(SurfaceFgPattern="Hex [Model]")}
        for mark, key, pattern in (("PS-TL-03", "PS:TL", "Hex [Model]"), ("GR-TL-01", "TL", "Tile [Model]"),
                                   ("PS-XY-01", "", None), ("PS-WD-01", "WD", None)):
            with self.subTest(mark=mark):
                found, values = graphics.standard_values_for_mark(mark, standards)
                self.assertEqual((found, values and values["SurfaceFgPattern"]), (key, pattern))

    def test_a_target_column_becomes_a_suffix(self):
        for pattern, target, expected in (("Tile", "model", "Tile [Model]"), ("Tile [Drafting]", "model", "Tile [Drafting]"),
                                          ("None", "model", "None"), ("Tile", "", "Tile")):
            with self.subTest(pattern=pattern, target=target):
                standards = {"TL": blank(SurfaceFgPattern=pattern, SurfaceFgPatternTarget=target)}
                self.assertEqual(
                    graphics.standard_values_for_mark("TL-01", standards)[1]["SurfaceFgPattern"], expected)

    def test_a_rows_state(self):
        edited = dict(TILE, CutFgPattern="Diagonal [Drafting]")
        typed = blank(SurfaceFgPattern="Hex [Model]")
        cases = [
            # what, mark, marker, cells, snapshot, state
            ("fresh", "PS-TL-03", "", {}, None, graphics.STATE_STANDARD),
            ("custom", "PS-TL-03", "Custom", typed, None, graphics.STATE_CUSTOM),
            ("custom in any case", "PS-TL-03", " custom ", {}, None, graphics.STATE_CUSTOM),
            ("changed since the last write", "PS-TL-03", "Standard", edited, TILE, graphics.STATE_EDITED_IN_EXCEL),
            ("typed without a snapshot", "PS-TL-09", "", typed, None, graphics.STATE_EDITED_IN_EXCEL),
            ("equal to the standard", "PS-TL-03", "Standard", TILE, None, graphics.STATE_STANDARD),
            ("an earlier file's marker", "PS-TL-03", "RG Standard", TILE, TILE, graphics.STATE_STANDARD),
            ("an earlier file's marker, edited", "PS-TL-03", "RG Standard", edited, TILE, graphics.STATE_EDITED_IN_EXCEL),
            ("all cells blank", "PS-TL-03", "Standard", {}, TILE, graphics.STATE_STANDARD),
            ("one cell blank", "PS-TL-03", "Standard", dict(TILE, SurfaceFgColor=""), TILE, graphics.STATE_STANDARD),
            ("blank without a snapshot", "PS-TL-03", "Standard", dict(TILE, SurfaceFgColor=""), None, graphics.STATE_STANDARD),
            ("unknown code", "PS-XY-01", "", {}, None, graphics.STATE_NO_STANDARD),
            ("code without a standard", "PS-WD-01", "", {}, None, graphics.STATE_NO_STANDARD),
        ]
        for what, mark, marker, cells, snapshot, state in cases:
            with self.subTest(what):
                found = graphics.resolve_row(mark, marker, cells, snapshot, STANDARD)
                self.assertEqual(found["state"], state)

    def test_a_followed_standard_moves_with_it(self):
        written = dict(TILE, SurfaceFgPattern="Old Tile [Model]")
        found = graphics.resolve_row("PS-TL-03", "Standard", written, written, STANDARD)
        self.assertEqual(found["values"], TILE)

    def test_values_and_notes(self):
        custom = graphics.resolve_row("PS-TL-03", "Custom", blank(SurfaceFgPattern="Hex [Model]"), None, STANDARD)
        self.assertEqual(custom["values"]["SurfaceFgPattern"], "Hex [Model]")
        self.assertEqual(custom["standard_values"], TILE)
        unknown = graphics.resolve_row("PS-XY-01", "", {}, None, STANDARD)
        self.assertEqual(unknown["values"], graphics.blank_values())
        self.assertIn("PS-XY-01", unknown["note"])
        self.assertIn("WD", graphics.resolve_row("PS-WD-01", "", {}, None, STANDARD)["note"])
        self.assertIn("LAM", graphics.no_standard_note("LAM-01", source.finish_codes(["LAM-01"])))
        self.assertIn("A-101", graphics.no_standard_note("A-101"))
        no_mark = graphics.resolve_row("", "", {}, None, STANDARD)
        self.assertEqual((no_mark["state"], no_mark["note"]), (graphics.STATE_NO_STANDARD, ""))

    def test_a_firms_own_code_reaches_the_row(self):
        standards = {"LAM": blank(SurfaceFgPattern="Lines")}
        codes = source.finish_codes(["PS-LAM-01"], standards)
        for codes_given, state in ((codes, graphics.STATE_STANDARD), (None, graphics.STATE_NO_STANDARD)):
            with self.subTest(codes=bool(codes_given)):
                self.assertEqual(graphics.resolve_row("PS-LAM-01", "", {}, None, standards, codes_given)["state"], state)
                library = {"rows": [{"mark": "PS-LAM-01", "marker": "", "cells": {}}]}
                self.assertEqual(
                    graphics.resolve_library(library, standards, codes_given)["PS-LAM-01"]["state"], state)

    def test_what_each_mode_uses_and_writes(self):
        custom = graphics.resolve_row("PS-TL-04", "Custom", blank(SurfaceFgPattern="Hex [Model]"), None, STANDARD)
        plain = graphics.resolve_row("PS-TL-03", "", {}, None, STANDARD)
        unknown = graphics.resolve_row("PS-XY-01", "", {}, None, STANDARD)
        hex_values = blank(SurfaceFgPattern="Hex [Model]")
        cases = [
            # resolution, mode, values used, what is written
            (custom, graphics.MODE_CUSTOM, hex_values, ("Custom", hex_values)),
            (custom, graphics.MODE_STANDARD, TILE, ("Standard", TILE)),
            (custom, graphics.MODE_NONE, None, None),
            (plain, graphics.MODE_CUSTOM, TILE, ("Standard", TILE)),
            (unknown, graphics.MODE_STANDARD, graphics.blank_values(), ("Standard", graphics.blank_values())),
        ]
        for resolution, mode, used, written in cases:
            with self.subTest(mark=resolution["mark"], mode=mode):
                self.assertEqual(graphics.effective_values(resolution, mode), used)
                self.assertEqual(graphics.cells_to_write(resolution, mode), written)

    def test_graphics_that_the_standard_has_nothing_for_stay_in_the_library(self):
        tiles = blank(SurfaceFgPattern="Hex [Model]", ShadingColor="1,2,3")
        custom = graphics.resolve_row("PS-XY-01", "Custom", tiles, None, STANDARD)
        # The library was written where the standard had it, and this computer has another standard, or none.
        gone = graphics.resolve_row("TL-01", "Standard", tiles, tiles, {})
        self.assertEqual(gone["state"], graphics.STATE_NO_STANDARD)
        for found, mode in ((custom, graphics.MODE_STANDARD), (gone, graphics.MODE_STANDARD), (gone, graphics.MODE_CUSTOM)):
            with self.subTest(mark=found["mark"], mode=mode):
                self.assertIsNone(graphics.cells_to_write(found, mode))
                self.assertEqual(graphics.effective_values(found, mode), graphics.blank_values())
        edited = graphics.apply_edits({"TL-01": gone}, {"TL-01": {"ShadingColor": "4,5,6"}})["TL-01"]
        self.assertEqual(graphics.cells_to_write(edited, graphics.MODE_CUSTOM), ("Custom", dict(tiles, ShadingColor="4,5,6")))

    def test_returned_values_are_copies(self):
        found = graphics.resolve_row("PS-TL-03", "", {}, None, STANDARD)
        found["values"]["SurfaceFgPattern"] = "Changed"
        graphics.cells_to_write(found, graphics.MODE_STANDARD)[1]["SurfaceFgPattern"] = "Changed again"
        graphics.effective_values(found, graphics.MODE_STANDARD)["SurfaceFgPattern"] = "A third time"
        self.assertEqual(found["standard_values"]["SurfaceFgPattern"], '4" Tile [Model]')

    def test_an_unknown_mode_raises(self):
        found = graphics.resolve_row("PS-TL-03", "", {}, None, STANDARD)
        for call, mode in ((graphics.effective_values, "Standard"), (graphics.cells_to_write, "rg_standard")):
            with self.subTest(mode=mode):
                with self.assertRaises(ValueError):
                    call(found, mode)

    def test_the_mode_a_library_opens_in(self):
        plain = graphics.resolve_row("PS-TL-03", "", {}, None, STANDARD)
        edited = graphics.resolve_row("PS-TL-04", "", dict(TILE, CutBgPattern="None"), TILE, STANDARD)
        custom = graphics.resolve_row("PS-TL-05", "Custom", {}, None, STANDARD)
        cases = [
            # saved mode, resolutions, firm has standards, opens in
            ("standard", [plain, edited], True, graphics.MODE_CUSTOM),
            ("no_graphics", [custom], True, graphics.MODE_CUSTOM),
            ("no_graphics", [plain], True, graphics.MODE_NONE),
            ("no_graphics", [plain], False, graphics.MODE_NONE),
            ("standard", [plain], True, graphics.MODE_STANDARD),
            ("rg_standard", [plain], True, graphics.MODE_STANDARD),
            ("RG Standard", [plain], True, graphics.MODE_STANDARD),
            (None, [], True, graphics.MODE_STANDARD),
            ("standard", [plain], False, graphics.MODE_CUSTOM),
            ("rg_standard", [plain], False, graphics.MODE_CUSTOM),
            (None, [], False, graphics.MODE_CUSTOM),
        ]
        for saved, found, has_standards, mode in cases:
            with self.subTest(saved=saved, has_standards=has_standards, rows=len(found)):
                metadata = {"mode": saved} if saved else {}
                self.assertEqual(graphics.initial_mode(metadata, found, has_standards), mode)
                keyed = dict((item["mark"], item) for item in found)
                self.assertEqual(graphics.initial_mode(metadata, keyed, has_standards), mode)
        self.assertEqual(graphics.initial_mode(None, None, True), graphics.MODE_STANDARD)

    def test_custom_marks_lists_custom_and_edited_rows(self):
        rows = [graphics.resolve_row("PS-TL-03", "", {}, None, STANDARD),
                graphics.resolve_row("PS-TL-05", "Custom", {}, None, STANDARD),
                graphics.resolve_row("PS-TL-04", "", dict(TILE, CutBgPattern="None"), TILE, STANDARD)]
        self.assertEqual(graphics.custom_marks(rows), ["PS-TL-04", "PS-TL-05"])

    def test_a_library_resolves_by_row_key_with_its_snapshot(self):
        library = {"rows": [
            {"mark": "PS-TL-03", "marker": "Standard", "cells": dict(TILE, CutFgPattern="Hex")},
            {"mark": "ps-tl-04", "marker": "Custom", "cells": {}},
            {"mark": "PS-TL-05", "marker": "", "cells": TILE},
            {"mark": "", "name": "White Oak", "marker": "", "cells": {}},
            {"mark": "", "name": "white oak", "key": "name:white oak#9", "marker": "", "cells": {}},
        ], "snapshot": {"PS-TL-03": TILE, "name:white oak#9": graphics.blank_values()}}
        found = graphics.resolve_library(library, STANDARD)
        self.assertEqual(dict((key, value["state"]) for key, value in found.items()), {
            "PS-TL-03": graphics.STATE_EDITED_IN_EXCEL, "PS-TL-04": graphics.STATE_CUSTOM,
            "PS-TL-05": graphics.STATE_STANDARD, "name:white oak": graphics.STATE_NO_STANDARD,
            "name:white oak#9": graphics.STATE_NO_STANDARD})

    def test_unsaved_edits_lie_over_the_resolutions(self):
        standard = blank(SurfaceFgPattern="Diagonal", SurfaceFgColor="1,1,1")

        def resolution(state, values, has_standard=standard):
            return {"mark": "PS-TL-03", "state": state, "values": values, "standard_values": has_standard, "note": "x"}

        edited = graphics.apply_edits(
            {"a": resolution(graphics.STATE_STANDARD, dict(standard))}, {"a": {"SurfaceFgColor": "9,9,9"}})["a"]
        self.assertEqual((edited["state"], edited["edited"], edited["note"]), (graphics.STATE_CUSTOM, True, ""))
        self.assertEqual((edited["values"]["SurfaceFgPattern"], edited["values"]["SurfaceFgColor"]),
                         ("Diagonal", "9,9,9"))
        reverted = graphics.apply_edits(
            {"a": resolution(graphics.STATE_CUSTOM, dict(standard, SurfaceFgColor="5,5,5"))}, reverts={"a"})["a"]
        self.assertEqual((reverted["state"], reverted["values"]), (graphics.STATE_STANDARD, standard))
        for what, found, arguments in (
                ("a revert without a standard", resolution(graphics.STATE_CUSTOM, dict(standard), None), {"reverts": {"a"}}),
                ("a row without edits", resolution(graphics.STATE_STANDARD, dict(standard)), {})):
            with self.subTest(what):
                self.assertIs(graphics.apply_edits({"a": found}, **arguments)["a"], found)


INDEX = {"sand": {"drafting"}}
SAND = {"TL": blank(SurfaceFgPattern="Sand [Drafting]")}


def lib(*rows):
    return [{"mark": mark, "name": name, "comments": "", "row_number": number}
            for number, (mark, name) in enumerate(rows, start=2)]


def resolved(rows, cells=None):
    cells = cells or {}
    return dict((row["mark"].upper(), graphics.resolve_row(row["mark"], "", cells.get(row["mark"], {}), None, SAND))
                for row in rows)


def mat(number, name, mark="", purge=None, **values):
    return {"id": number, "name": name, "mark": mark, "comments": "", "graphics": blank(**values),
            "purge_eligible": purge}


def run(rows, materials, mode=graphics.MODE_STANDARD, naming=None, **more):
    return review.build_review(rows, resolved(rows), materials, mode, naming, INDEX, **more)


def row(mark, name, number=2, key=None, match_mark=None, match_name=None):
    found = {"mark": mark, "name": name, "comments": "", "row_number": number,
             "key": key or source.row_key(mark, name)}
    if match_mark is not None:
        found["match_mark"] = match_mark
    if match_name is not None:
        found["match_name"] = match_name
    return found


def plain(rows, materials, naming=None, history=None, mode=graphics.MODE_NONE):
    """A review without graphics, unless a mode says otherwise."""
    resolutions = dict((item["key"], {"state": graphics.STATE_STANDARD, "standard_values": None, "values": None})
                       for item in rows)
    return review.build_review(rows, resolutions, materials, mode, naming, load_namings=history)


def naming(**changes):
    return dict(review.DEFAULT_NAMING, **changes)


def outcome(rows):
    return [(item["key"], item["material_id"], item["action"]) for item in rows]


def blocks(found):
    return [item["text"] for item in found["attention"] if item["blocking"]]


def leftovers(rows):
    return [(item["key"], item["mark"], item["note"], item["shares_mark"]) for item in rows if item["not_in_file"]]


def fields(found):
    return [diff["field"] for diff in found["diffs"]]


OAK, CREATE, UPDATE = "White Oak", review.ACTION_CREATE, review.ACTION_UPDATE
SAME, ATTENTION = review.ACTION_UP_TO_DATE, review.ACTION_ATTENTION
STONE, QUARTZ = "Gray Stone", "White Quartz"


class NameAndValueTests(unittest.TestCase):
    def test_material_names(self):
        cases = [
            ("PS-TL-03", "Porcelain Tile", None, "_PS-TL-03_Porcelain Tile"),
            ("PS-TL-03", "Porcelain Tile", naming(include_mark=False, item_name_case="upper", prefix=""), "PORCELAIN TILE"),
            ("", "White Marble", None, "_White Marble"),
            ("PT-05", "", None, "_PT-05"),
            ("PT-05", "oak floor", naming(item_name_case="title", separator=" - "), "_PT-05 - Oak Floor"),
        ]
        for mark, name, given, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(review.combined_name(mark, name, given), expected)

    def test_a_retired_name_keeps_one_underscore_after_zz(self):
        for name, expected in (("_PS-CP-02_Carpet", "ZZ_PS-CP-02_Carpet_DEPRECATED"), ("X_Y", "ZZ_X_Y_DEPRECATED"),
                               ("__X", "ZZ_X_DEPRECATED")):
            with self.subTest(name=name):
                self.assertEqual(review.retired_name(name), expected)

    def test_patterns_and_colors_compare_by_meaning(self):
        self.assertEqual(review.split_pattern('4" Tile [Model]'), ('4" tile', "model"))
        self.assertEqual(review.split_pattern("Sand"), ("sand", ""))
        self.assertEqual(review.split_pattern("none"), ("", "none"))
        cases = [
            ("SurfaceFgPattern", "Sand", "Sand [Drafting]", True),
            ("SurfaceFgPattern", "Sand [Model]", "Sand [Drafting]", False),
            ("CutBgPattern", "None", "None", True),
            ("CutBgPattern", "None", "Sand [Drafting]", False),
            ("SurfaceFgColor", "Light Gray = 192,192,192", "192, 192, 192", True),
            ("SurfaceFgColor", "192,192,192", "128,128,128", False),
            ("ShadingUseRenderAppearance", "Yes", "true", True),
            ("ShadingTransparency", "10", "10.0", True),
            ("ShadingTransparency", "1e999", "0", False),
        ]
        for field, library_text, model_text, expected in cases:
            with self.subTest(field=field, library=library_text, model=model_text):
                self.assertIs(review.field_matches(field, library_text, model_text), expected)

    def test_diffs_leave_blank_cells_and_a_shading_color_that_shading_does_not_use(self):
        model = blank(SurfaceFgPattern="Sand [Drafting]", CutFgPattern="Concrete [Drafting]", ShadingColor="10,10,10",
                      ShadingUseRenderAppearance="Yes")
        self.assertEqual(review.graphics_diffs(blank(SurfaceFgPattern="Sand [Drafting]"), model), [])
        self.assertEqual(review.graphics_diffs(
            blank(ShadingColor="255,255,255", ShadingUseRenderAppearance="Yes"), model), [])
        self.assertEqual(review.graphics_diffs(blank(CutFgPattern="Diagonal [Drafting]"), model), [{
            "field": "CutFgPattern", "label": "Cut foreground pattern",
            "model": "Concrete [Drafting]", "library": "Diagonal [Drafting]"}])

    def test_values_that_cannot_be_applied(self):
        index = {"sand": {"drafting"}, '4" tile': {"model"}, "diagonal": {"model", "drafting"}}
        cases = [
            # field, value, what the problem names; None for no problem
            ("SurfaceFgPattern", "Tile 6x6 [Model]", "Tile 6x6"),
            ("SurfaceFgPattern", '4" Tile', None),
            ("SurfaceFgPattern", "Sand [Model]", "Sand"),
            ("CutFgPattern", '4" Tile [Model]', "Cut foreground pattern"),
            ("SurfaceBgPattern", '4" Tile', "Surface background pattern"),
            ("SurfaceBgPattern", "Diagonal [Model]", "Surface background pattern"),
            ("SurfaceBgPattern", "Sand", None),
            ("SurfaceBgPattern", "Diagonal [Drafting]", None),
            ("CutBgPattern", "None", None),
            ("SurfaceFgColor", "green", "Surface foreground color"),
            ("ShadingTransparency", "140", "140"),
            ("ShadingTransparency", "1e999", "1e999"),
            ("ShadingTransparency", "100", None),
        ]
        for field, value, named in cases:
            with self.subTest(field=field, value=value):
                problems = review.value_problems(blank(**{field: value}), index)
                if named is None:
                    self.assertEqual(problems, [])
                else:
                    self.assertEqual(len(problems), 1)
                    self.assertIn(named, problems[0])
        self.assertEqual(review.value_problems(blank(CutBgPattern="None"), {}), [])
        self.assertEqual(graphics.DRAFTING_ONLY_FIELDS, ("SurfaceBgPattern", "CutFgPattern", "CutBgPattern"))


class ReviewTests(unittest.TestCase):
    def test_new_update_and_up_to_date(self):
        current = mat(7, "_PS-TL-03_Porcelain Tile", "PS-TL-03", SurfaceFgPattern="Sand [Drafting]")
        one = lib(("PS-TL-03", "Porcelain Tile"))
        cases = [
            # materials, mode, id, action, diffs
            ([], graphics.MODE_STANDARD, None, CREATE, []),
            ([current], graphics.MODE_STANDARD, 7, SAME, []),
            ([mat(7, "_PS-TL-03_Porcelain", "ps-tl-03")], graphics.MODE_STANDARD, 7, UPDATE, ["Name", "SurfaceFgPattern"]),
            ([mat(7, "_PS-TL-03_Porcelain Tile", "PS-TL-03")], graphics.MODE_NONE, 7, SAME, []),
        ]
        for materials, mode, number, action, diffs in cases:
            with self.subTest(action=action, mode=mode, count=len(materials)):
                found = run(one, materials, mode)[0]
                self.assertEqual((found["material_id"], found["action"], fields(found)), (number, action, diffs))
                self.assertEqual(found["material_name"], "_PS-TL-03_Porcelain Tile")

    def test_comments_are_written_only_when_the_library_has_them(self):
        material = dict(mat(7, "_PS-TL-03_Tile", "PS-TL-03"), comments="Old")
        for comments, expected in (("", []), ("Old", []), ("New", ["Comments"])):
            with self.subTest(comments=comments):
                one = [dict(row("PS-TL-03", "Tile"), comments=comments)]
                self.assertEqual(fields(plain(one, [material])[0]), expected)

    def test_a_missing_pattern_blocks(self):
        one = lib(("PS-TL-03", "Porcelain Tile"))
        resolutions = {"PS-TL-03": graphics.resolve_row(
            "PS-TL-03", "Custom", {"SurfaceFgPattern": "Hex [Model]"}, None, SAND)}
        found = review.build_review(one, resolutions, [], graphics.MODE_CUSTOM, None, INDEX)[0]
        self.assertEqual(found["action"], ATTENTION)

    def test_a_row_without_a_standard_is_warned_and_still_made(self):
        one = lib(("PS-XY-01", "Resin Panel"), ("PS-WD-01", "Oak"))
        resolutions = {
            "PS-XY-01": graphics.resolve_row("PS-XY-01", "Custom", {"SurfaceFgPattern": "Sand"}, None, SAND),
            "PS-WD-01": graphics.resolve_row("PS-WD-01", "", {"SurfaceFgPattern": "Sand"}, None, SAND),
        }
        cases = [(graphics.MODE_STANDARD, [["PS-XY-01"], ["WD"]]), (graphics.MODE_CUSTOM, [[], []])]
        for mode, named in cases:
            with self.subTest(mode=mode):
                found = review.build_review(one, resolutions, [], mode, None, INDEX)
                self.assertEqual([item["action"] for item in found], [CREATE, CREATE])
                for item, names in zip(found, named):
                    self.assertEqual([note["blocking"] for note in item["attention"]], [False] * len(names))
                    for note, expected in zip(item["attention"], names):
                        self.assertIn(expected, note["text"])
        unknown = run(lib(("PS-XY-01", "Resin Panel")), [])[0]
        self.assertEqual((unknown["action"], len(unknown["attention"])), (CREATE, 1))

    def test_a_firms_own_code_is_used_in_the_review(self):
        codes = source.finish_codes(["PS-LAM-01"])
        materials = [mat(1, "_PS-LAM-09_Old", "PS-LAM-09")]
        found = run(lib(("PS-LAM-01", "Panel")), materials, graphics.MODE_NONE, finish_codes=codes)
        self.assertEqual(leftovers(found), [("model:1", "PS-LAM-09", "", "")])
        self.assertEqual(leftovers(run(lib(("PS-LAM-01", "Panel")), materials, graphics.MODE_NONE)), [])

    def test_a_row_without_a_mark_or_a_name_is_new_and_warned(self):
        for mark, name, expected in (("", OAK, "_White Oak"), ("PT-05", "", "_PT-05")):
            with self.subTest(mark=mark, name=name):
                found = plain([row(mark, name)], [], mode=graphics.MODE_STANDARD)[0]
                self.assertEqual((found["action"], found["material_name"]), (CREATE, expected))
                self.assertEqual([item["blocking"] for item in found["attention"]], [False] * len(found["attention"]))
                self.assertIn("No Mark." if not mark else "No Name.",
                              " ".join(item["text"] for item in found["attention"]))
        without_mark = plain([row("", OAK)], [], mode=graphics.MODE_STANDARD)[0]
        self.assertEqual(len(without_mark["attention"]), 1)

    def test_the_name_without_a_mark_finds_only_unmarked_materials(self):
        unmarked, marked = mat(7, "_White Oak"), mat(7, "_White Oak", "WD-09")
        cases = [
            (row("", OAK), unmarked, 7, SAME, []),
            (row("WD-01", OAK), unmarked, 7, UPDATE, ["Name", "Mark"]),
            (row("", OAK), marked, None, ATTENTION, []),
        ]
        for one, material, number, action, diffs in cases:
            with self.subTest(mark=one["mark"], material_mark=material["mark"]):
                found = plain([one], [material])[0]
                self.assertEqual((found["material_id"], found["action"], fields(found)), (number, action, diffs))

    def test_a_row_takes_one_unmarked_material_and_an_exact_name_comes_first(self):
        model = [mat(7, "_White Oak")]
        cases = [
            # rows, outcome
            ([row("WD-01", OAK, 2), row("WD-02", OAK, 3)],
             [("WD-01", 7, UPDATE), ("WD-02", None, CREATE)]),
            ([row("WD-01", OAK, 2), row("", OAK, 3)],
             [("WD-01", None, CREATE), ("name:white oak", 7, SAME)]),
        ]
        for rows, expected in cases:
            with self.subTest(second=rows[1]["mark"]):
                self.assertEqual(outcome(plain(rows, model)), expected)

    def test_two_rows_with_the_same_material_name_block_the_second(self):
        rows = plain([row("", OAK, 31), row("", "white oak", 44, key="name:white oak#44")], [])
        self.assertEqual([item["action"] for item in rows], [CREATE, ATTENTION])
        self.assertIn("Row 44 would get the same material name as row 31.", blocks(rows[1]))

    def test_a_mark_typed_in_the_tool_must_be_on_no_other_material(self):
        model = [mat(1, "_PT-01_Paint", "PT-01"), mat(2, "_PT-05_Other", "PT-05")]
        oak = mat(1, "_White Oak")
        retired = mat(3, review.retired_name("_ST-97_Old"), "ST-97")
        cases = [
            ("an edited Mark that is free", row("PT-02", "Paint", key="PT-01", match_mark="PT-01"), model[:1], 1, UPDATE),
            ("an edited Mark held by another", row("PT-05", "Paint", key="PT-01", match_mark="PT-01"), model, 1, ATTENTION),
            ("on a new row", row("PT-05", "Paint", key="PT-09", match_mark="PT-09"), model[1:], None, ATTENTION),
            ("added to a new row", row("PT-05", OAK, key="name:white oak", match_mark=""), model[1:], None, ATTENTION),
            ("added to a row on an unmarked material", row("PT-05", OAK, key="name:white oak", match_mark=""),
             [oak, model[1]], 1, ATTENTION),
            ("added to its own unmarked material", row("PT-05", OAK, key="name:white oak", match_mark=""), [oak], 1, UPDATE),
            ("held by a retired material", row("ST-97", "Paint", key="PT-01", match_mark="PT-01"),
             [model[0], retired], 1, ATTENTION),
        ]
        for what, one, materials, number, action in cases:
            with self.subTest(what):
                found = plain([one], materials)[0]
                self.assertEqual((found["material_id"], found["action"]), (number, action))
                if action == ATTENTION:
                    self.assertIn(one["mark"], " ".join(blocks(found)))
                    self.assertTrue(blocks(found)[0].startswith("Another material"))
                else:
                    self.assertEqual(blocks(found), [])

    def test_a_name_that_another_material_has_blocks_and_names_it(self):
        model = [mat(9, "_PS-TL-03_Porcelain Tile", "OLD-TL-01")]
        found = run(lib(("PS-TL-03", "Porcelain Tile")), model)[0]
        self.assertEqual((found["material_id"], found["action"]), (None, ATTENTION))
        self.assertRegex(blocks(found)[0], r"^_PS-TL-03_Porcelain Tile has Mark OLD-TL-01\b")
        found = plain([row("", OAK)], [mat(7, "_White Oak", "WD-09")])[0]
        self.assertRegex(blocks(found)[0], r"^_White Oak has Mark WD-09\b")

    def test_a_name_that_revit_refuses_blocks_and_says_where_to_change_it(self):
        excel, under_naming = "Excel file", "under Names"
        cases = [
            # mark, name, naming, where
            ("AP-01", "Paint | Eggshell", None, (excel,)),
            ("PS-TL-03", "Tile", naming(separator="|"), (under_naming,)),
            ("PS-TL-03", "Tile", naming(prefix="<"), (under_naming,)),
            ("PS-TL-03", "A|B", naming(separator="|"), (excel, under_naming)),
            ("PS-TL-03", "A|B", naming(separator="|", include_mark=False), (excel,)),
        ]
        for mark, name, given, where in cases:
            with self.subTest(name=name, where=where):
                found = run(lib((mark, name)), [], naming=given)[0]
                self.assertEqual(found["action"], ATTENTION)
                reason = blocks(found)[0]
                self.assertEqual([place for place in (excel, under_naming) if place in reason], list(where))

    def test_every_refused_character_is_named_once_in_order(self):
        found = run(lib(("AP-03", "Wall {A|B}; Coat|Two?")), [])[0]
        self.assertIn('"{", "|", "}", ";", "?"', blocks(found)[0])
        for char in "\\:{}[]|;<>?`~":
            with self.subTest(char=char):
                one = run(lib(("PS-TL-03", u"Tile {0} Two".format(char))), [])[0]
                self.assertEqual(one["action"], ATTENTION)
                self.assertIn(u'"{0}"'.format(char), blocks(one)[0])
        allowed = run(lib(("PS-TL-03", "Tile - Two (3/4\") & 'more'")), [])[0]
        self.assertEqual(allowed["action"], CREATE)

    def test_a_rename_to_a_refused_name_blocks_and_keeps_the_material(self):
        model = [mat(7, "_PS-TL-03_Porcelain", "PS-TL-03", SurfaceFgPattern="Sand [Drafting]")]
        found = run(lib(("PS-TL-03", "Porcelain | Tile")), model)[0]
        self.assertEqual((found["material_id"], found["action"]), (7, ATTENTION))

    def test_blocking_reasons_come_before_warnings(self):
        found = run(lib(("AP-01", "Paint | Eggshell")), [])[0]
        self.assertEqual([item["blocking"] for item in found["attention"]], [True, False])
        rows = run(lib(("AP-01", "Paint | Eggshell"), ("PS-TL-03", "Porcelain Tile")), [])
        counts = review.chip_counts(rows)
        self.assertEqual((counts["attention"], counts["changes"]), (1, 1))


class NamingChangeTests(unittest.TestCase):
    """A naming change renames a material and never makes a second one."""

    def test_a_mark_less_row_keeps_its_material(self):
        history = [naming()]
        older = [naming(prefix="Y_"), naming(prefix="X_"), naming()]
        oak = [mat(1, "_White Oak")]
        cases = [
            # what, current naming, history, materials, id, action, name after
            ("a prefix", naming(prefix=""), history, oak, 1, UPDATE, "White Oak"),
            ("capitalization", naming(item_name_case="upper"), history, oak, 1, UPDATE, "_WHITE OAK"),
            ("the current name wins", naming(prefix=""), history, oak + [mat(2, "White Oak")], 2, SAME, "White Oak"),
            ("an older naming", naming(prefix="Y_"), older, oak, 1, UPDATE, "Y_White Oak"),
            ("a newer earlier naming wins", naming(prefix="Y_"), [naming(prefix="X_"), naming()],
             oak + [mat(2, "X_White Oak")], 2, UPDATE, "Y_White Oak"),
            ("no history", naming(prefix=""), None, oak, None, CREATE, "White Oak"),
        ]
        for what, given, earlier, materials, number, action, name in cases:
            with self.subTest(what):
                found = plain([row("", OAK, match_mark="")], materials, given, earlier)[0]
                self.assertEqual((found["material_id"], found["action"], found["material_name"]), (number, action, name))
                if action == UPDATE:
                    self.assertEqual(fields(found), ["Name"])

    def test_a_row_that_only_has_the_name_of_a_material_says_so(self):
        """The library had no prefix once, so a new row with a Mark takes a material that somebody has made and called Glass."""
        history, takes_over = [naming(), naming(prefix="")], "This is Glass in the project, which has no Mark. If it is something else, give that material another name first."
        for given, material, notes in ((naming(), "Glass", [takes_over]), (naming(), "_GL-05_Glass", []), (naming(prefix=""), "Glass", [takes_over])):
            with self.subTest(material=material, prefix=given["prefix"]):
                [found] = plain([row("GL-05", "Glass")], [mat(1, material)], given, history)
                self.assertEqual((found["material_id"], found["action"], [each["text"] for each in found["attention"]], blocks(found)), (1, UPDATE, notes, []))
        [found] = plain([row("GL-05", "Glass")], [mat(1, "Glass", "GL-05")], naming(), history)
        self.assertEqual((found["material_id"], found["attention"]), (1, []))

    def test_a_reserved_name_is_not_taken_by_another_row(self):
        oak = [mat(1, "_White Oak")]
        cases = [
            # what, rows, current naming, history, outcome
            ("the load-time name", [row("WD-01", "_White Oak", 2), row("", OAK, 3, match_mark="")], [naming()],
             [("WD-01", None, CREATE), ("name:white oak", 1, UPDATE)]),
            ("the current name over another row's load-time name",
             [row("", OAK, 2, match_mark=""), row("", "_White Oak", 3, match_mark="")], [naming()],
             [("name:white oak", None, CREATE), ("name:_white oak", 1, SAME)]),
            ("the current name over an older one",
             [row("", OAK, 2, match_mark=""), row("", "_White Oak", 3, match_mark="")], [naming(prefix="X_"), naming()],
             [("name:white oak", None, CREATE), ("name:_white oak", 1, SAME)]),
        ]
        for what, rows, history, expected in cases:
            with self.subTest(what):
                self.assertEqual(outcome(plain(rows, oak, naming(prefix=""), history)), expected)

    def test_a_marked_row_ignores_the_history_when_a_material_has_its_mark(self):
        paint = [mat(5, "_PT-05_Paint", "PT-05")]
        found = plain([row("PT-05", "Paint")], paint, naming(prefix=""), [naming()])[0]
        self.assertEqual((found["material_id"], found["action"], found["material_name"]), (5, UPDATE, "PT-05_Paint"))
        found = plain([row("PT-05", "Paint")], paint + [mat(1, "_Paint")], naming(prefix=""), [naming()])[0]
        self.assertEqual(found["material_id"], 5)

    def test_a_marked_row_finds_an_unmarked_material_by_an_earlier_name(self):
        """A run that changed the naming can have left the material out."""
        history, oak = [naming(prefix="X_"), naming()], [mat(1, "_White Oak")]
        found = plain([row("WD-01", OAK)], oak, naming(prefix="Y_"), history)[0]
        self.assertEqual((found["material_id"], found["action"], found["material_name"]), (1, UPDATE, "Y_WD-01_White Oak"))
        rows = [row("WD-01", OAK, 2), row("WD-02", "_White Oak", 3)]
        self.assertEqual(outcome(plain(rows, oak, naming(prefix=""), [naming()])), [("WD-01", None, CREATE), ("WD-02", 1, UPDATE)], "its name now comes first")
        rows = [row("WD-01", OAK, 2), row("", OAK, 3)]
        self.assertEqual(outcome(plain(rows, oak, naming(prefix="Y_"), history)), [("WD-01", None, CREATE), ("name:white oak", 1, UPDATE)])

    def test_a_name_edited_in_the_tool_keeps_the_row_on_its_material(self):
        edited = [row("", "Ash", match_mark="", match_name=OAK, key="name:white oak")]
        self.assertEqual(outcome(plain(edited, [mat(1, "_White Oak")])), [("name:white oak", 1, UPDATE)])
        rows = edited + [row("PT-05", OAK, 3, match_mark="PT-05", match_name=OAK)]
        self.assertEqual([item["material_id"] for item in plain(rows, [mat(1, "_White Oak")])], [1, None])


class ClearedMarkTests(unittest.TestCase):
    """A Mark cleared in Revit leaves the material's name, which still says which row it belongs to."""

    def test_the_full_name_brings_the_material_back(self):
        cleared = [mat(9, "_ST-99_" + STONE)]
        older = [naming(prefix="X_"), naming()]
        cases = [
            # what, row, current naming, history, diffs
            ("a plain row", row("ST-99", STONE), None, None, ["Mark"]),
            ("a Mark added to a row without one", row("ST-99", STONE, key="name:gray stone", match_mark=""),
             None, None, ["Mark"]),
            ("a re-marked row", row("ST-98", STONE, key="ST-99", match_mark="ST-99"), None, None, ["Name", "Mark"]),
            ("after a naming change", row("ST-99", STONE), naming(prefix=""), [naming()], ["Name", "Mark"]),
            ("re-marked after a naming change", row("ST-98", STONE, key="ST-99", match_mark="ST-99"),
             naming(prefix=""), [naming()], ["Name", "Mark"]),
            ("under an older naming", row("ST-99", STONE), naming(prefix="Y_"), older, ["Name", "Mark"]),
        ]
        for what, one, given, history, diffs in cases:
            with self.subTest(what):
                found = plain([one], cleared, given, history)[0]
                self.assertEqual((found["material_id"], found["action"], fields(found), found["attention"]),
                                 (9, UPDATE, diffs, []))

    def test_the_new_marks_full_name_wins_over_the_load_time_one(self):
        model = [mat(8, "_ST-99_" + STONE), mat(9, "_ST-98_" + STONE)]
        found = plain([row("ST-98", STONE, key="ST-99", match_mark="ST-99")], model)[0]
        self.assertEqual((found["material_id"], found["action"]), (9, UPDATE))

    def test_what_beats_the_full_name(self):
        cleared, bare = mat(9, "_ST-99_" + STONE), mat(8, "_" + STONE)
        held = mat(4, "_ST-99_Other", "ST-99")
        cases = [
            # what, rows, materials, outcome
            ("an exact Mark", [row("ST-99", STONE)], [mat(4, "_ST-99_Old", "ST-99"), cleared], [("ST-99", 4, ATTENTION)]),
            ("a Mark held by another", [row("ST-99", STONE, key="name:gray stone", match_mark="")], [cleared, held],
             [("name:gray stone", None, ATTENTION)]),
            ("a new Mark held by another", [row("ST-98", STONE, key="ST-99", match_mark="ST-99")],
             [cleared, mat(4, "_ST-98_Other", "ST-98")], [("ST-99", None, ATTENTION)]),
            ("the full name, not the one without the Mark", [row("ST-99", STONE)], [bare, cleared], [("ST-99", 9, UPDATE)]),
            ("one material for two rows with one Mark", [row("ST-99", STONE, 2), row("ST-99", STONE, 3, key="ST-99#3")],
             [cleared], [("ST-99", 9, UPDATE), ("ST-99#3", None, ATTENTION)]),
        ]
        for what, rows, materials, expected in cases:
            with self.subTest(what):
                found = plain(rows, materials)
                self.assertEqual(outcome(found)[:len(rows)], expected)
                if "held" in what:
                    self.assertTrue(blocks(found[0])[0].startswith("Another material"))

    def test_a_mark_held_by_another_material_is_the_only_blocking_reason(self):
        model = [mat(9, "_ST-99_" + STONE), mat(4, "_ST-99_Other", "ST-99")]
        found = plain([row("ST-99", STONE, key="name:gray stone", match_mark="")], model)[0]
        self.assertEqual(len(blocks(found)), 1)
        self.assertIn("ST-99", blocks(found)[0])

    def test_a_mark_less_rows_exact_name_keeps_its_material(self):
        model = [mat(9, "_ST-99_" + STONE)]
        named = "ST-99_" + STONE
        for order in ((0, 1), (1, 0)):
            with self.subTest(order=order):
                rows = [row("", named, 2), row("ST-99", STONE, 3)]
                found = dict((item["key"], item) for item in plain([rows[index] for index in order], model))
                marked = found["ST-99"]
                self.assertEqual((found["name:" + named.lower()]["material_id"], marked["material_id"], marked["action"]),
                                 (9, None, ATTENTION))
                self.assertIn("_" + named, " ".join(blocks(marked)))
        re_marked = [row("ST-98", STONE, 2, key="ST-99", match_mark="ST-99"), row("", named, 3)]
        self.assertEqual([(item["key"], item["material_id"]) for item in plain(re_marked, model)],
                         [("ST-99", None), ("name:" + named.lower(), 9)])


class PinnedTests(unittest.TestCase):
    """Which material a row is was found before anything was edited."""

    def pinned(self, rows, materials, pins, **more):
        materials = [dict(each, uid="u{}".format(each["id"])) for each in materials]
        return review.build_review(rows, {}, materials, graphics.MODE_NONE, None, pinned=pins, **more)

    def test_a_row_keeps_its_material_and_leaves_the_others_alone(self):
        rows = [row("ST-09", "Stone", 2, "ST-01", "ST-01", "Stone"), row("X-1", "ST-09_Stone", 3)]
        found = self.pinned(rows, [mat(1, "_ST-01_Stone"), mat(2, "_ST-09_Stone")], {"ST-01": "u1"})
        self.assertEqual([each["material_id"] for each in found[:2]], [1, 2], "the second row finds the other one by its name")

    def test_a_material_that_a_row_has_is_not_anothers(self):
        rows = [row("WD-20", "Oak", 2, "WD-20"), row("WD-02", "Pine", 3), row("", "Sealant", 4)]
        materials = [mat(1, "_WD-02_Oak", "WD-02"), mat(2, "_Sealant"), mat(3, "M-Sealant")]
        earlier = [dict(review.DEFAULT_NAMING, prefix="M-")]
        found = self.pinned(rows, materials, {"WD-20": "u1"}, load_namings=earlier)
        self.assertEqual([(each["material_id"], each["action"]) for each in found[:3]], [(1, "update"), (None, "attention"), (2, "up_to_date")])
        self.assertIn("belongs to row 2", found[1]["attention"][0]["text"])
        found = self.pinned(rows, materials, {"WD-20": "u2"}, load_namings=earlier)
        self.assertEqual([each["material_id"] for each in found[:3]], [2, 1, 3], "the next name that it was called by")

    def test_two_rows_are_never_one_material(self):
        found = self.pinned([row("WD-01", "Oak", 2), row("WD-02", "Pine", 3)], [mat(1, "_WD-01_Oak", "WD-01")], {"WD-01": "u1", "WD-02": "u1"})
        self.assertEqual([each["material_id"] for each in found], [1, None])

    def test_a_row_that_nobody_can_say_the_material_of(self):
        rows = [row("WD-02", "Oak", 2), row("X-1", "Sealant", 3)]
        materials = [mat(1, "_WD-02_Oak", "WD-02"), mat(2, "_WD-07_Pine", "WD-07"), mat(3, "_Sealant")]
        found = self.pinned(rows, materials, {"WD-02": "u2"}, blocked={"WD-02": ("Nobody knows.", ["u2", "u1", "u3", "u9"])})
        self.assertEqual([(each["key"], each["material_id"], each["action"]) for each in found], [("WD-02", 2, ATTENTION), ("X-1", None, CREATE)], "and none is a leftover")
        self.assertEqual(blocks(found[0]), ["Nobody knows."])

    def test_a_pin_to_a_material_that_is_gone(self):
        found = self.pinned([row("WD-01", "Oak", 2)], [mat(1, "_WD-01_Oak", "WD-01")], {"WD-01": "u7"})
        self.assertEqual(found[0]["material_id"], 1)


class LeftoverTests(unittest.TestCase):
    def test_materials_in_scope_that_the_library_lacks_are_kept(self):
        model = [mat(11, "_PS-CP-02_Broadloom", "PS-CP-02"), mat(12, "_GR-CP-02_Carpet", "GR-CP-02"),
                 mat(13, "_Something")]
        found = run(lib(("PS-TL-03", "Porcelain Tile")), model)
        self.assertEqual([(item["mark"], item["action"]) for item in found if item["not_in_file"]],
                         [("PS-CP-02", "keep")])

    def test_a_retired_material_is_never_listed(self):
        for name in (review.retired_name("_PS-CP-02_Carpet"), "ZZ_PS-CP-02_Carpet", "_PS-CP-02_Carpet_DEPRECATED"):
            with self.subTest(name=name):
                found = run(lib(("PS-TL-03", "Tile")), [mat(11, name, "PS-CP-02")])
                self.assertEqual(leftovers(found), [])

    def test_a_replaced_placeholder_says_what_replaced_it(self):
        found = run(lib(("PS-TL-03", "Porcelain Tile")), [mat(20, "_PS-TL-XX_Tile placeholder", "PS-TL-XX")])
        placeholder = found[-1]
        self.assertEqual((placeholder["action"], placeholder["replaced_by"]), ("keep", "PS-TL-03"))
        self.assertIn("PS-TL-03", placeholder["note"])

    def test_an_old_mark_is_not_a_leftover_after_a_mark_edit(self):
        found = plain([row("PS-TL-04", "Tile", key="PS-TL-03", match_mark="PS-TL-03")],
                      [mat(1, "_PS-TL-03_Tile", "PS-TL-03")])
        self.assertEqual(leftovers(found), [])

    def test_a_cleared_material_that_no_row_takes_is_listed_with_the_mark_in_its_name(self):
        model = [mat(8, "_ST-98_" + STONE, "ST-98"), mat(9, "_ST-99_" + STONE), mat(10, "Concrete - Polished")]
        found = plain([row("ST-98", STONE)], model)
        orphan = found[-1]
        self.assertEqual(leftovers(found), [("model:9", "", orphan["note"], "")])
        self.assertIn("ST-99", orphan["note"])
        self.assertEqual((orphan["name_mark"], orphan["material_id"], orphan["material_name"]),
                         ("ST-99", 9, "_ST-99_" + STONE))
        self.assertEqual(review.chip_counts(found)["not_in_file"], 1)

    def test_only_a_name_in_the_tools_shape_gives_a_mark(self):
        hand_made = [mat(10, "Concrete - Polished"), mat(11, "_Concrete_Polished"), mat(12, "_ST-99"),
                     mat(13, "ST-99 Gray")]
        self.assertEqual(leftovers(plain([row("ST-98", STONE)], hand_made)), [])
        unsure = [mat(9, "_ST-99-" + STONE), mat(10, "_ST-99" + STONE), mat(11, "_" + STONE)]
        for given in (naming(separator="-"), naming(separator=""), naming(include_mark=False)):
            with self.subTest(naming=given):
                self.assertEqual(leftovers(plain([row("ST-98", STONE)], unsure, given, [given])), [])
        cleared = [mat(9, "_ST-99_" + STONE)]
        older = plain([row("ST-98", STONE)], cleared, naming(prefix="Y_"), [naming(prefix="X_"), naming()])
        self.assertEqual([item["name_mark"] for item in older if item["not_in_file"]], ["ST-99"])

    def test_a_cleared_material_outside_the_scope_or_matched_or_retired_is_not_listed(self):
        cases = [
            ("outside the scope", [row("PS-PT-05", "Paint")], [mat(9, "_ST-99_" + STONE)]),
            ("matched and retired", [row("ST-99", STONE)],
             [mat(9, "_ST-99_" + STONE), mat(10, "ZZ_ST-97_Old_DEPRECATED")]),
        ]
        for what, rows, materials in cases:
            with self.subTest(what):
                self.assertEqual(leftovers(plain(rows, materials)), [])

    def test_the_other_cleared_material_is_listed_beside_a_mark_less_rows_one(self):
        model = [mat(8, "_" + STONE), mat(9, "_ST-99_" + STONE), mat(4, "_ST-01_Stone", "ST-01")]
        rows = [row("ST-99", STONE, key="name:gray stone", match_mark=""), row("ST-01", "Stone", 3)]
        found = plain(rows, model)
        self.assertEqual(found[0]["material_id"], 8)
        self.assertEqual([item["key"] for item in found if item["not_in_file"]], ["model:9"])

    def test_a_cleared_leftover_retires_like_any_other(self):
        found = plain([row("ST-98", STONE)], [mat(9, "_ST-99_" + STONE, purge=False)])
        leftover = found[-1]
        self.assertEqual(leftover["retire_blocked"], "")
        self.assertEqual(review.selection_action(leftover, review.ACTION_RETIRE), (True, ""))
        self.assertIs(review.selection_action(leftover, review.ACTION_DELETE)[0], False)
        chosen, kept = review.apply_choices(found, {"model:9": review.ACTION_RETIRE})
        self.assertEqual((kept, chosen[-1]["action"]), ({"model:9": review.ACTION_RETIRE}, review.ACTION_RETIRE))


class SharedMarkTests(unittest.TestCase):
    """Two materials with one Mark: the name breaks the tie, or the row waits for a person."""

    quartz = mat(1, "_ST-99_" + QUARTZ, "ST-99")
    stone = mat(2, "_ST-99_" + STONE, "ST-99")

    def test_the_name_says_which_is_the_rows(self):
        xstone, ystone = mat(1, "X_ST-99_" + QUARTZ, "ST-99"), mat(2, "_ST-99_" + QUARTZ, "ST-99")
        history = [naming(prefix="X_"), naming()]
        cases = [
            # what, materials, row, current naming, history, id, action, the other leftover
            ("the current naming", [self.quartz, self.stone], row("ST-99", QUARTZ), None, None, 1, SAME, "model:2"),
            ("in any order", [self.stone, self.quartz], row("ST-99", QUARTZ), None, None, 1, SAME, "model:2"),
            ("a load-time naming", [self.quartz, self.stone], row("ST-99", QUARTZ), naming(prefix="Y_"), [naming()],
             1, UPDATE, "model:2"),
            ("the newer naming first", [xstone, ystone], row("ST-99", QUARTZ), naming(prefix="Y_"), history,
             1, UPDATE, "model:2"),
            ("the current naming first", [self.quartz, mat(2, "Y_ST-99_" + QUARTZ, "ST-99")], row("ST-99", QUARTZ),
             naming(prefix="Y_"), [naming()], 2, SAME, "model:1"),
            ("the load-time Name", [self.quartz, self.stone],
             row("ST-99", "Quartz White", key="ST-99", match_mark="ST-99", match_name=QUARTZ), None, None,
             1, UPDATE, "model:2"),
            ("an edited Mark", [self.quartz, self.stone], row("ST-97", QUARTZ, key="ST-99", match_mark="ST-99"),
             None, None, 1, UPDATE, "model:2"),
        ]
        for what, materials, one, given, earlier, number, action, other in cases:
            with self.subTest(what):
                found = plain([one], materials, given, earlier)
                self.assertEqual((found[0]["material_id"], found[0]["action"], found[0]["attention"],
                                  found[0]["ambiguous"]), (number, action, [], False))
                self.assertEqual([(item[0], item[3]) for item in leftovers(found)], [(other, "ST-99")])
                self.assertIn("ST-99", leftovers(found)[0][2])
                self.assertEqual(found[0]["model_name"], dict((m["id"], m["name"]) for m in materials)[number])

    def test_an_edited_mark_moves_only_the_named_material(self):
        found = plain([row("ST-97", QUARTZ, key="ST-99", match_mark="ST-99")], [self.quartz, self.stone])
        self.assertEqual([(diff["field"], diff["model"], diff["library"]) for diff in found[0]["diffs"]],
                         [("Name", "_ST-99_" + QUARTZ, "_ST-97_" + QUARTZ), ("Mark", "ST-99", "ST-97")])

    def test_a_tie_that_no_name_breaks_names_every_material(self):
        model = [mat(1, "Quartz A", "ST-99"), mat(2, "Stone B", "ST-99"), mat(3, "Marble C", "ST-99")]
        edited = row("ST-97", QUARTZ, key="ST-99", match_mark="ST-99")
        cleared = row("", QUARTZ, key="ST-99", match_mark="ST-99")
        cases = [
            # what, row, materials, the reason's names, what else it names
            ("two", row("ST-99", QUARTZ), model[:2], "Quartz A and Stone B", "2 materials"),
            ("three", row("ST-99", QUARTZ), model, "Quartz A, Stone B and Marble C", "3 materials"),
            ("case only is not an edit", row("st-99", QUARTZ, key="ST-99", match_mark="ST-99"), model[:2],
             "Quartz A and Stone B", "2 materials"),
            ("an edited Mark", edited, model[:2], "Quartz A and Stone B", "ST-97"),
            ("an edited Mark, three", edited, model, "Quartz A, Stone B and Marble C", "ST-97"),
            ("a cleared Mark", cleared, model[:2], "Quartz A and Stone B", "clear"),
        ]
        for what, one, materials, names, also in cases:
            with self.subTest(what):
                found = plain([one], materials)
                first = found[0]
                self.assertEqual((first["material_id"], first["action"], first["ambiguous"], first["diffs"],
                                  first["model_name"]), (None, ATTENTION, True, [], ""))
                reason = " ".join(blocks(first))
                self.assertIn(names, reason)
                self.assertIn(also, reason)
                self.assertEqual([(item[0], item[3]) for item in leftovers(found)],
                                 [("model:{}".format(m["id"]), "ST-99") for m in materials])

    def test_two_names_that_pick_two_materials_leave_the_tie(self):
        found = plain([row("ST-99", QUARTZ, key="ST-99", match_mark="ST-99", match_name=STONE)], [self.quartz, self.stone])
        self.assertEqual((found[0]["material_id"], found[0]["ambiguous"]), (None, True))
        self.assertEqual(len(blocks(found[0])), 1)
        self.assertEqual([item[0] for item in leftovers(found)], ["model:1", "model:2"])

    def test_leftovers_keep_their_keys_across_a_reload(self):
        model = [mat(1, "Quartz A", "ST-99"), mat(2, "Stone B", "ST-99")]
        first, again = plain([row("ST-99", QUARTZ)], model), plain([row("ST-99", QUARTZ)], [dict(m) for m in model])
        self.assertEqual([item["key"] for item in first], ["ST-99", "model:1", "model:2"])
        self.assertEqual([item["key"] for item in again], ["ST-99", "model:1", "model:2"])
        self.assertEqual(review.apply_choices(again, {"model:1": review.ACTION_RETIRE})[1],
                         {"model:1": review.ACTION_RETIRE})
        named = [self.quartz, self.stone]
        for one in (row("ST-99", QUARTZ), row("ST-97", QUARTZ, key="ST-99", match_mark="ST-99")):
            with self.subTest(mark=one["mark"]):
                self.assertEqual([item["key"] for item in plain([one], named)], ["ST-99", "model:2"])

    def test_a_shared_mark_leftover_retires_and_deletes_like_any_other(self):
        model = [self.quartz, dict(self.stone, purge_eligible=True), mat(3, "_ST-99_" + STONE + "2", "ST-99")]
        two, three = [item for item in plain([row("ST-99", QUARTZ)], model) if item["not_in_file"]]
        self.assertEqual((two["purge_eligible"], two["retire_blocked"]), (True, ""))
        self.assertEqual(review.selection_action(two, review.ACTION_DELETE), (True, ""))
        self.assertIs(review.selection_action(three, review.ACTION_DELETE)[0], False)
        self.assertEqual(review.selection_action(three, review.ACTION_RETIRE), (True, ""))

    def test_a_mark_taken_from_a_shared_material_keeps_the_other_holder_listed(self):
        model = [self.quartz, self.stone, mat(3, "_ST-50_Slate", "ST-50")]
        rows = [row("ST-97", QUARTZ, 2, key="ST-99", match_mark="ST-99"),
                row("ST-99", "Slate", 3, key="ST-50", match_mark="ST-50")]
        found = plain(rows, model)
        self.assertEqual(outcome(found)[:2], [("ST-99", 1, UPDATE), ("ST-50", 3, ATTENTION)])
        self.assertIn("ST-99", blocks(found[1])[0])
        self.assertEqual([item[0] for item in leftovers(found)], ["model:2"])


class RetiredMaterialTests(unittest.TestCase):
    """Retire renames a material and keeps its Mark, so a retired one counts only when it was the row's own."""

    own = mat(1, "ZZ_ST-99_" + QUARTZ + "_DEPRECATED", "ST-99")
    other = mat(2, "ZZ_ST-99_Old Stone_DEPRECATED", "ST-99")
    live = mat(3, "_ST-99_Something Else", "ST-99")

    def test_who_holds_the_mark(self):
        cases = [
            # what, materials, id, action, ambiguous, diffs
            ("its own, alone", [self.own], 1, UPDATE, False, ["Name"]),
            ("its own and another retired", [self.other, self.own], 1, UPDATE, False, ["Name"]),
            ("only others retired", [self.other], None, CREATE, False, []),
            ("a live one beside another's retired", [self.other, self.live], 3, UPDATE, False, ["Name"]),
            ("a live one beside its own", [self.own, self.live], None, ATTENTION, True, []),
            ("in the other order", [self.live, self.own], None, ATTENTION, True, []),
            ("a live one with the row's name", [self.own, mat(2, "_ST-99_" + QUARTZ, "ST-99")], 2, SAME, False, []),
        ]
        for what, materials, number, action, ambiguous, diffs in cases:
            with self.subTest(what):
                found = plain([row("ST-99", QUARTZ)], materials)
                first = found[0]
                self.assertEqual((first["material_id"], first["action"], first["ambiguous"], fields(first)),
                                 (number, action, ambiguous, diffs))
                self.assertEqual([item["key"] for item in found if item["not_in_file"]],
                                 ["model:3"] if ambiguous else [])

    def test_a_new_row_that_reuses_a_retired_mark_leaves_it_alone(self):
        found = plain([row("ST-99", "New Stone")], [mat(1, review.retired_name("_ST-99_" + STONE), "ST-99")])
        self.assertEqual((found[0]["material_id"], found[0]["action"], found[0]["attention"], found[0]["diffs"]),
                         (None, CREATE, [], []))
        self.assertEqual(len(found), 1)

    def test_a_tie_with_the_rows_own_retired_material_names_both_and_offers_the_live_one(self):
        for one, named in ((row("ST-99", QUARTZ), "ST-99"),
                           (row("ST-97", QUARTZ, key="ST-99", match_mark="ST-99"), "ST-97")):
            with self.subTest(mark=one["mark"]):
                found = plain([one], [self.own, self.live])
                reason = " ".join(blocks(found[0]))
                self.assertIn(self.own["name"], reason)
                self.assertIn(self.live["name"], reason)
                self.assertIn(named, reason)
                self.assertEqual([item[0] for item in leftovers(found)], ["model:3"])

    def test_retiring_a_holder_gives_a_clean_match_on_the_next_load(self):
        def retire(materials, number):
            return [dict(m, name=review.retired_name(m["name"])) if m["id"] == number else dict(m) for m in materials]

        quartz, stone = mat(1, "Quartz A", "ST-99"), mat(2, "_ST-99_Other Stone", "ST-99")
        found = plain([row("ST-99", QUARTZ)], retire([quartz, stone], 2))
        self.assertEqual((found[0]["material_id"], found[0]["action"], found[0]["attention"], len(found)),
                         (1, UPDATE, [], 1))
        found = plain([row("ST-99", QUARTZ)], retire([self.own, self.live], 3))
        self.assertEqual((found[0]["material_id"], found[0]["action"], found[0]["attention"], len(found)),
                         (1, UPDATE, [], 1))

    def test_the_rows_own_is_found_under_an_earlier_naming_or_name(self):
        model = [self.own]
        found = plain([row("ST-99", QUARTZ)], model, naming(prefix="Y_"), [naming()])[0]
        self.assertEqual((found["material_id"], found["material_name"]), (1, "Y_ST-99_" + QUARTZ))
        edited = row("ST-99", "Quartz White", key="ST-99", match_mark="ST-99", match_name=QUARTZ)
        found = plain([edited], model)[0]
        self.assertEqual((found["material_id"], found["action"]), (1, UPDATE))

    def test_no_row_gets_a_name_that_looks_retired(self):
        for one, given in ((row("ST-99", "Old_DEPRECATED"), None), (row("ZZ_1", "Stone"), naming(prefix="")), (row("ST-99", QUARTZ), naming(prefix="ZZ_"))):
            with self.subTest(row=one["key"], naming=given):
                found = plain([one], [], given)[0]
                self.assertEqual((found["action"], len(blocks(found))), (ATTENTION, 1))
        self.assertEqual([review.makes_retired_names(naming(prefix=prefix)) for prefix in ("ZZ_", " ZZ_", "ZZ", "zz_", "_", "")], [True, True, False, False, False, False])

    def test_a_retired_material_for_another_row_does_not_stop_the_cleared_one(self):
        model = [mat(1, review.retired_name("_ST-99_" + STONE), "ST-99"), mat(2, "_ST-99_New Stone")]
        found = plain([row("ST-99", "New Stone")], model)
        self.assertEqual((found[0]["material_id"], found[0]["action"], fields(found[0]), found[0]["attention"]),
                         (2, UPDATE, ["Mark"], []))
        self.assertEqual(len(found), 1)


class ChoiceTests(unittest.TestCase):
    def leftover(self, key, purge=None):
        made = review._new_row(key, "PS-CP-02", "Carpet", "Carpet", None)
        made.update(action=review.ACTION_KEEP, not_in_file=True, material_id=7, purge_eligible=purge)
        return made

    def test_who_can_be_retired_or_deleted(self):
        keep = {"not_in_file": True, "purge_eligible": False}
        for found, action, allowed in ((keep, "retire", True), (keep, "delete", False),
                                       (dict(keep, purge_eligible=True), "delete", True),
                                       ({"not_in_file": False}, "retire", False), (keep, "explode", False)):
            with self.subTest(action=action, row=found):
                ok, reason = review.selection_action(found, action)
                self.assertEqual((ok, bool(reason)), (allowed, not allowed))

    def test_choices_apply_to_leftovers_and_stale_ones_are_dropped(self):
        rows = [self.leftover("model:7", purge=True), self.leftover("model:8", purge=False)]
        choices = {"model:7": review.ACTION_DELETE, "model:8": review.ACTION_DELETE, "model:9": review.ACTION_RETIRE}
        chosen, kept = review.apply_choices(rows, choices)
        self.assertEqual([item["action"] for item in chosen], [review.ACTION_DELETE, review.ACTION_KEEP])
        self.assertEqual(kept, {"model:7": review.ACTION_DELETE})
        self.assertEqual(rows[0]["action"], review.ACTION_KEEP)
        library_row = dict(review._new_row("PS-TL-03", "PS-TL-03", "Tile", "_PS-TL-03_Tile", 2), action=CREATE)
        chosen, kept = review.apply_choices([library_row], {"PS-TL-03": review.ACTION_RETIRE})
        self.assertEqual((chosen[0]["action"], kept), (CREATE, {}))

    def test_a_retire_onto_a_name_that_exists_waits(self):
        taken = "ZZ_PS-CP-02_Carpet_DEPRECATED"
        model = [mat(11, "_PS-CP-02_Carpet", "PS-CP-02"), mat(12, taken, "PS-CP-02")]
        chosen, kept = review.apply_choices(run(lib(("PS-TL-03", "Tile")), model), {"model:11": review.ACTION_RETIRE})
        found = [item for item in chosen if item["key"] == "model:11"][0]
        self.assertEqual((found["action"], kept), (ATTENTION, {"model:11": review.ACTION_RETIRE}))
        self.assertIn(taken, blocks(found)[0])
        counts = review.chip_counts(chosen)
        self.assertEqual((counts["changes"], counts["attention"]), (1, 1))
        free = review.apply_choices(run(lib(("PS-TL-03", "Tile")), model[:1]), {"model:11": review.ACTION_RETIRE})[0]
        self.assertEqual([item["action"] for item in free if item["key"] == "model:11"], [review.ACTION_RETIRE])

    def test_chip_counts(self):
        rows = [{"action": action, "attention": notes, "not_in_file": leftover} for action, notes, leftover in [
            ("create", [], False), ("update", [], False), ("up_to_date", [], False), ("keep", [], True),
            ("retire", [], True), ("attention", [{"text": "x", "blocking": True}], False),
            ("create", [{"text": "w", "blocking": False}], False)]]
        self.assertEqual(review.chip_counts(rows), {
            "all": 7, "changes": 4, "create": 2, "update": 1, "up_to_date": 1, "not_in_file": 2, "attention": 2})
        skipped = [{"action": "create", "attention": [], "not_in_file": False, "skipped": reason}
                   for reason in ("Owned by someone else.", "")]
        self.assertEqual(review.chip_counts(skipped)["attention"], 1)


SCENARIO = u"""
def scenario(source, graphics, review, folder):
    standards = graphics.load_standards(folder + "/standards.csv")
    read = source.read_material_source(folder + "/list.csv", source.finish_codes([u"LAM-01"], standards))
    library = {"rows": [dict(item, key=source.row_key(item["mark"], item["name"]), marker="", cells={}) for item in read["rows"]]}
    codes = source.finish_codes([item["mark"] for item in library["rows"]], standards)
    resolutions = graphics.resolve_library(library, standards, codes)
    materials = [
        {"id": 1, "name": u"_PS-TL-03_Tile", "mark": u"PS-TL-03", "comments": u"", "graphics": {}},
        {"id": 2, "name": u"_PS-TL-03_Other", "mark": u"PS-TL-03", "comments": u"", "graphics": {}},
        {"id": 3, "name": u"ZZ_PS-ST-01_Fa\\u00e7ade_DEPRECATED", "mark": u"PS-ST-01", "comments": u"", "graphics": {}},
        {"id": 4, "name": u"_White Oak", "mark": u"", "comments": u"", "graphics": {}},
        {"id": 5, "name": u"_PS-CP-09_Old", "mark": u"PS-CP-09", "comments": u"", "graphics": {}},
    ]
    rows = review.build_review(library["rows"], resolutions, materials, graphics.MODE_STANDARD, None,
                               {u"sand": set([u"drafting"])}, codes, [review.DEFAULT_NAMING])
    chosen = review.apply_choices(rows, {u"model:5": u"retire"})[0]
    mode = graphics.initial_mode({"mode": "rg_standard"}, resolutions, bool(standards))
    return {
        "read": read,
        "codes": sorted(codes),
        "mode": mode,
        "rows": [[item["key"], item["action"], item["material_id"], item["material_name"], item["note"],
                  [[diff["field"], diff["library"]] for diff in item["diffs"]],
                  [[note["text"], note["blocking"]] for note in item["attention"]]] for item in chosen],
        "counts": review.chip_counts(chosen),
        "colors": [source.parse_color(value) for value in (u"1,2,3", u"nope", u"300,1,1", u"")],
    }
"""

ENGINE_SCRIPT = u"""# -*- coding: utf-8 -*-
import json
import sys
import traceback



def plain(value):
    # json.dumps on IronPython takes only ASCII text, so anything else goes as a character reference.
    if isinstance(value, basestring):
        return "".join(c if 32 <= ord(c) < 127 and c != "&" else "&#%d;" % ord(c) for c in value)
    if isinstance(value, dict):
        return dict((plain(key), plain(item)) for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    return value


result = {{}}
try:
    folder = json.loads({folder})
    sys.path.insert(0, folder)
    import {source} as source
    import {graphics} as graphics
    import {review} as review

{scenario}

    result["run"] = scenario(source, graphics, review, folder)
except Exception:
    result["error"] = traceback.format_exc()
print("{marker}" + json.dumps(plain(result)))
"""

def unescaped(value):
    """The character references of the engine's answer as characters again."""
    if isinstance(value, str):
        return re.sub(r"&#(\d+);", lambda match: chr(int(match.group(1))), value)
    if isinstance(value, dict):
        return {unescaped(key): unescaped(item) for key, item in value.items()}
    if isinstance(value, list):
        return [unescaped(item) for item in value]
    return value


SCENARIO_STANDARDS = u"Key,SurfaceFgPattern,SurfaceFgColor\nTL,Sand [Drafting],\"1,2,3\"\nLAM,Sand [Drafting],\n"
SCENARIO_LIST = (u"Mark,Name,Comments\nPS-TL-03,Tile,Note\nPS-ST-01,Façade,\n,White Oak,\nLAM-01,Panel,\n"
                 u"PS-XY-01,Resin | Panel,\n")


class IronPythonTests(unittest.TestCase):
    def test_the_modules_run_on_pyrevits_engines(self):
        namespace: dict = {}
        exec(SCENARIO, namespace)
        with tempfile.TemporaryDirectory(prefix="formwork-materials-ipy-") as folder:
            write(folder)
            Path(folder, "standards.csv").write_bytes(SCENARIO_STANDARDS.encode("utf-8"))
            Path(folder, "list.csv").write_bytes(SCENARIO_LIST.encode("utf-8"))
            here = json.loads(json.dumps(namespace["scenario"](source, graphics, review, folder)))
            self.assertEqual([item[1] for item in here["rows"]], ["update", "update", "up_to_date", "create",
                                                                  "attention", "keep", "retire"])
            for runtime in (ironpython.NETFX, ironpython.NETCORE):
                with self.subTest(runtime=runtime):
                    available, reason = ironpython.engine_available(runtime)
                    if not available:
                        self.skipTest(reason)
                    script = ENGINE_SCRIPT.format(
                        folder=repr(json.dumps(folder)), marker=ironpython.RESULT_MARKER, source=SOURCE_NAME,
                        graphics=GRAPHICS_NAME, review=REVIEW_NAME,
                        scenario="\n".join("    " + line for line in SCENARIO.strip().splitlines()))
                    done = ironpython.run_script(script, runtime, timeout=90)
                    self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                    marker = ironpython.RESULT_MARKER
                    sent = next(line[len(marker):] for line in done.stdout.splitlines() if line.startswith(marker))
                    ran = json.loads(sent)
                    self.assertNotIn("error", ran, unescaped(ran.get("error", "")))
                    self.assertEqual(unescaped(ran["run"]), here)


if __name__ == "__main__":
    unittest.main()
