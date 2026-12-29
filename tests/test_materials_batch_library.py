"""Materials Batch's library without Excel or Revit: reading, planning, swapping files, and what Excel is told.

A wrong answer here loses a user's Excel file, writes a material's graphics onto another one, or leaves a hidden Excel behind.
Excel and .NET's File are stand-ins; ``tests/test_web_host_ironpython.py`` runs the same modules with the real ones.
"""

from __future__ import annotations

import contextlib
import csv
import errno
import importlib
import io
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import types
import unittest
from unittest import mock
import zipfile
from xml.sax.saxutils import escape, quoteattr

from formwork_engine.adapters import layout, web_host
from formwork_engine.adapters.materials_batch import TOOL
from formwork_engine.adapters.tool_port import render_tool
from tests.test_tool_ports import profile
from validators.check_safety_rules import BANNED_PATTERNS

PROFILE = profile("bimxbert")
PACKAGE = layout.web_host_package(PROFILE.config.technical)
NAMESPACE = PROFILE.config.technical.namespace
NAMES = ["{}_materials_{}".format(NAMESPACE, name) for name in ("source", "graphics", "library", "excel")]


# -- .NET, for the modules -------------------------------------------------------------------

class File:
    """System.IO.File, as far as the tool uses it. Replace and Move refuse what .NET refuses."""

    @staticmethod
    def Replace(source, destination, backup):
        if not os.path.isfile(source) or not os.path.isfile(destination):
            raise IOError(errno.ENOENT, "Could not find file.")
        if backup is not None:
            os.replace(destination, backup)
        os.replace(source, destination)

    @staticmethod
    def Move(source, destination):
        if os.path.exists(destination):
            raise IOError(errno.EEXIST, "Cannot create a file when that file already exists.")
        os.rename(source, destination)

    @staticmethod
    def Delete(path):
        if os.path.exists(path):
            os.remove(path)

    @staticmethod
    def Open(path, mode, access, share):
        stream = io.open(path, "r+b")
        return types.SimpleNamespace(Close=stream.close)

    @staticmethod
    def GetAttributes(path):
        return 0 if os.stat(path).st_mode & stat.S_IWRITE else FileAttributes.ReadOnly


class FileStream:
    """A file that is there for as long as it is open, and that nobody else can open meanwhile."""

    def __init__(self, path, mode, access, share, size, options):
        if os.path.exists(path):
            sharing()
        self.path = path
        io.open(path, "wb").close()

    def Dispose(self):
        os.remove(self.path)


class FileAttributes:
    ReadOnly = 1


class Marshal:
    released: list = []

    @staticmethod
    def IsComObject(value):
        return False

    @staticmethod
    def ReleaseComObject(value):
        Marshal.released.append(value)


class Array:
    @staticmethod
    def CreateInstance(kind, rows, columns):
        return {}


class Excel:
    """What Type and Activator answer: the application that the test put here, or none."""

    app = None

    @staticmethod
    def GetTypeFromProgID(name):
        return None if Excel.app is None else name

    @staticmethod
    def CreateInstance(kind):
        return Excel.app


def dotnet():
    modules = {name: types.ModuleType(name) for name in (
        "clr", "System", "System.IO", "System.Reflection", "System.Runtime", "System.Runtime.InteropServices")}
    modules["clr"].AddReference = lambda name: None
    modules["System"].Array, modules["System"].Object = Array, object
    modules["System"].Type, modules["System"].Activator = Excel, Excel
    modules["System"].GC = types.SimpleNamespace(Collect=lambda: None, WaitForPendingFinalizers=lambda: None)
    for name, value in (("File", File), ("FileAttributes", FileAttributes), ("FileMode", types.SimpleNamespace(Open=3, OpenOrCreate=4)),
                        ("FileStream", FileStream), ("FileOptions", types.SimpleNamespace(DeleteOnClose=0x4000000)),
                        ("FileAccess", types.SimpleNamespace(ReadWrite=3)), ("FileShare", types.SimpleNamespace(**{"None": 0}))):
        setattr(modules["System.IO"], name, value)
    modules["System.Reflection"].Missing = types.SimpleNamespace(Value=None)
    modules["System.Runtime.InteropServices"].Marshal = Marshal
    return modules


DOTNET = dotnet()


def load():
    """The generated modules and the parts of the kit that they import."""
    library = layout.web_host_dir(PROFILE.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(PROFILE) + "/"
    wanted = {PACKAGE + "/__init__.py", PACKAGE + "/log.py", PACKAGE + "/words.py"} | {name + ".py" for name in NAMES}
    files = web_host.render(PROFILE).files + render_tool(PROFILE, TOOL).files
    content = {file.path[len(prefix):]: file.content for file in files for prefix in (library, folder)
               if file.path.startswith(prefix) and file.path[len(prefix):] in wanted}
    names = (PACKAGE, PACKAGE + ".log", PACKAGE + ".words", *NAMES)
    before = {name: sys.modules.pop(name) for name in names if name in sys.modules}
    with tempfile.TemporaryDirectory(prefix="formwork-materials-") as directory, mock.patch.dict(sys.modules, DOTNET):
        for path, data in content.items():
            target = Path(directory, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        sys.path.insert(0, directory)
        try:
            found = [importlib.import_module(name) for name in NAMES]
        finally:
            sys.path.remove(directory)
    for name in names:
        sys.modules.pop(name, None)
    sys.modules.update(before)
    return content, found


GENERATED, (source, graphics, library, excel) = load()


# -- small Excel files -----------------------------------------------------------------------

def write_xlsx(path, sheets):
    """An .xlsx of [(sheet name, rows, state)], every cell an inline string."""
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    links = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    book, targets = [], []
    with zipfile.ZipFile(str(path), "w") as archive:
        for number, (name, rows, state) in enumerate(sheets, 1):
            lines = []
            for row, values in enumerate(rows, 1):
                cells = "".join('<c r="{}{}" t="inlineStr"><is><t xml:space="preserve">{}</t></is></c>'.format(
                    library.column_letter(column), row, escape(value)) for column, value in enumerate(values, 1) if value != "")
                lines.append('<row r="{}">{}</row>'.format(row, cells))
            archive.writestr("xl/worksheets/sheet{}.xml".format(number), '<worksheet xmlns="{}"><sheetData>{}</sheetData></worksheet>'.format(
                main, "".join(lines)))
            book.append('<sheet name={} sheetId="{}" r:id="rId{}"{}/>'.format(
                quoteattr(name), number, number, ' state="{}"'.format(state) if state else ""))
            targets.append('<Relationship Id="rId{0}" Target="worksheets/sheet{0}.xml"/>'.format(number))
        archive.writestr("xl/workbook.xml", '<workbook xmlns="{}" xmlns:r="{}"><sheets>{}</sheets></workbook>'.format(main, links, "".join(book)))
        archive.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{}</Relationships>'.format(
            "".join(targets)))
    return str(path)


MOST = library.MOST_COLUMNS
HEADERS = [label for _, label in graphics.COLUMN_HEADERS]
FIELDS = len(graphics.GRAPHICS_FIELDS)
BLANK = graphics.blank_values()
TILE_VALUES = dict(BLANK, SurfaceFgPattern='4" Tile [Model]', SurfaceFgColor="Light Gray = 192,192,192")


def write_library(path, text, snapshot=None):
    """A library with the rows of this CSV text, and perhaps a saved snapshot. One with the tool's columns has its hidden sheet, too."""
    sheets = [("Materials", list(csv.reader(io.StringIO(text, newline=""))), "")]
    if snapshot is not None or "Graphics" in text:
        sheets.append((library.METADATA_SHEET, [[library.METADATA_TITLE], [library.SNAPSHOT_HEADER] + HEADERS] + (snapshot or []), "veryHidden"))
    return write_xlsx(path, sheets)


def shade(number):
    return dict(BLANK, ShadingColor=",".join([str(number)] * 3))


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="formwork-materials-")
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.logged = []
        # Most of these libraries have only the columns that the test is about. What makes a column the tool's has a test of its own.
        patches = [mock.patch.dict(sys.modules, DOTNET), mock.patch.object(library, "MOST_COLUMNS", 2)]
        patches += [mock.patch.object(module, "log", lambda message, *args: self.logged.append(message.format(*args))) for module in (library, excel)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        Marshal.released, Excel.app = [], None

    def path(self, name):
        return str(self.folder / name)

    def put(self, name, text="x"):
        (self.folder / name).write_bytes(text.encode("utf-8"))
        return self.path(name)

    def read(self, name):
        return (self.folder / name).read_bytes().decode("utf-8")

    def names(self):
        return sorted(each.name for each in self.folder.iterdir())

    def lib(self, text, name="Lib.xlsx", snapshot=None):
        return library.read_library(write_library(self.folder / name, text, snapshot))


# -- reading ---------------------------------------------------------------------------------

class ReadingTests(Case):
    def test_a_library_of_two_columns(self):
        lib = self.lib("Mark,Name\nXX-TL-03,Porcelain Tile\n,orphan\n,\n")
        self.assertIs(lib["has_tool_columns"], False)
        self.assertEqual(lib["rows"], [
            {"mark": "XX-TL-03", "name": "Porcelain Tile", "key": "XX-TL-03", "comments": "", "row_number": 2, "marker": "", "cells": BLANK, "formulas": []},
            {"mark": "", "name": "orphan", "key": "name:orphan", "comments": "", "row_number": 3, "marker": "", "cells": BLANK, "formulas": []}])
        self.assertEqual((lib["metadata"], lib["snapshot"], lib["warnings"], lib["kind"]), ({}, {}, [], ".xlsx"))

    def test_tool_columns_data_and_snapshot(self):
        tile = ['4" Tile [Model]', "Light Gray = 192,192,192"] + [""] * (FIELDS - 2)
        lib = library.read_library(write_xlsx(self.folder / "Lib.xlsx", [
            ("Materials", [["Mark", "Name", "Graphics"] + HEADERS, ["XX-TL-03", "Porcelain Tile", "Standard"] + tile], ""),
            (library.METADATA_SHEET, [[library.METADATA_TITLE], ["mode", " custom "], ["prefix", " "], ["separator", " - "],
                                      ["Mark"] + HEADERS, ["xx-tl-03"] + tile], "veryHidden")]))
        self.assertIs(lib["has_tool_columns"], True)
        self.assertEqual(lib["tool_columns"]["Graphics"], "C")
        self.assertEqual(lib["rows"][0]["cells"]["SurfaceFgPattern"], '4" Tile [Model]')
        # Spaces are part of a prefix and a separator: stripping them would rename every material.
        self.assertEqual(lib["metadata"], {"mode": "custom", "prefix": " ", "separator": " - "})
        self.assertEqual(lib["snapshot"]["XX-TL-03"]["SurfaceFgColor"], "Light Gray = 192,192,192")

    def test_a_csv_is_read_without_data_or_snapshot(self):
        self.put("Lib.materialsbatch.json", '{"metadata": {"mode": "custom"}}')
        lib = library.read_library(self.put("Lib.csv", "Mark,Name\r\nXX-TL-03,Tile\r\n"))
        self.assertEqual((lib["kind"], lib["metadata"], lib["snapshot"]), (".csv", {}, {}))
        self.assertEqual(lib["rows"][0]["mark"], "XX-TL-03")

    def test_the_same_mark_twice_stops_the_read(self):
        with self.assertRaises(ValueError) as caught:
            self.lib("Mark,Name\nXX-TL-03,a\nxx-tl-03,b\n")
        self.assertIn("xx-tl-03 (rows 2 and 3)", str(caught.exception))

    def test_a_users_own_column_is_not_the_tools(self):
        lib = self.lib("Mark,Name,Graphics,Finish\nXX-TL-03,Tile,Glossy,Matte\n")
        self.assertEqual((lib["has_tool_columns"], lib["tool_columns"], lib["rows"][0]["marker"], lib["rows"][0]["cells"], lib["warnings"]),
                         (False, {}, "", BLANK, []))

    def test_the_rightmost_graphics_with_fields_after_it_starts_the_block(self):
        lib = self.lib("Mark,Name,Transparency,Graphics,Notes,Graphics,Surface FG Pattern,Transparency\n"
                       "XX-TL-03,Tile,30%,Glossy,x,Custom,Sand [Drafting],0\n")
        self.assertEqual((lib["tool_columns"]["Graphics"], lib["tool_columns"]["ShadingTransparency"]), ("F", "H"))
        self.assertEqual((lib["rows"][0]["marker"], lib["rows"][0]["cells"]["ShadingTransparency"], lib["warnings"]), ("Custom", "0", []))

    def test_a_marker_that_means_nothing_warns_and_a_named_standard_does_not(self):
        lib = self.lib("Mark,Graphics,Surface FG Pattern\nXX-01,Glossy,Sand\nXX-02,Old Standard,\nXX-03,standard,\nXX-04,CUSTOM,\nXX-05,Nonstandard,\n")
        self.assertEqual(lib["warnings"], [
            'Row 2: Graphics says "Glossy", not Standard or Custom. It counts as Standard.',
            'Row 6: Graphics says "Nonstandard", not Standard or Custom. It counts as Standard.'])

    def test_marks_without_names_and_names_without_marks_get_their_own_keys(self):
        lib = self.lib("Mark,Name\nXX-TL-03,Tile\n,White Oak\nPT-05,\n,white oak\n")
        self.assertEqual([row["key"] for row in lib["rows"]], ["XX-TL-03", "name:white oak", "PT-05", "name:white oak#5"])

    def test_a_suffixed_key_is_checked_against_the_keys_already_taken(self):
        lib = self.lib("Mark,Name\n,A\n,a#5\n,b\n,a\n")
        self.assertEqual([row["key"] for row in lib["rows"]], ["name:a", "name:a#5", "name:b", "name:a#5.2"])

    def test_the_tools_own_sheets_are_never_the_library(self):
        path = write_xlsx(self.folder / "Lib.xlsx", [
            (library.LISTS_SHEET, [["Standard", "None", "None", "Yes"], ["Custom", "Name", "Mark", "No"], ["", "XX-01"]], "veryHidden"),
            (library.METADATA_SHEET, [[library.METADATA_TITLE], ["Mark", "Name"], ["XX-02", "From the other one"]], "veryHidden"),
            ("Materials", [["Mark", "Name"], ["XX-TL-03", "Tile"]], "")])
        self.assertEqual([row["mark"] for row in library.read_library(path)["rows"]], ["XX-TL-03"])

    def test_a_sheet_of_somebody_else_stops_the_read(self):
        for name in (library.METADATA_SHEET, library.LISTS_SHEET):
            path = write_xlsx(self.folder / "Lib.xlsx", [("Materials", [["Mark"], ["XX-01"]], ""), (name, [["Materials Batch notes"]], "")])
            with self.assertRaises(ValueError) as caught:
                library.read_library(path)
            self.assertIn("a sheet called {} that is not from this tool".format(name), str(caught.exception))

    def test_the_sheet_with_the_lists_is_the_tools_only_when_it_looks_so(self):
        own = [["Standard", "None", "None", "Yes"], ["Custom", "Brick", "Sand", "No"], ["", "Sand"]]
        cases = [(own, True), ([["Old Standard", "None", "None", "Yes"], ["Custom", "", "", "No"]], True), ([], True), ([["Standard"], ["Custom"]], True),
                 ([["Suppliers"], ["Any"]], False), ([line + ["mine"] for line in own], False), ([["Standard", "None", "None", "Yes"], ["Custom", "", "", "Perhaps"]], False),
                 ([["", "Brick"]], False), (own + [["mine"]], False)]
        for lines, fine in cases:
            path = write_xlsx(self.folder / "Lib.xlsx", [("Materials", [["Mark"], ["XX-01"]], ""), (library.METADATA_SHEET, [[library.METADATA_TITLE]], "veryHidden"),
                                                         (library.LISTS_SHEET, lines, "veryHidden")])
            with self.subTest(lines=lines):
                if fine:
                    self.assertEqual(len(library.read_library(path)["rows"]), 1)
                else:
                    with self.assertRaises(ValueError) as caught:
                        library.read_library(path)
                    self.assertIn("a sheet called _MaterialsBatchLists that is not from this tool", str(caught.exception))
        self.assertFalse(library._are_lists([{"values": {"A": "Standard"}, "formulas": ["A"]}]))

    def test_columns_are_the_tools_with_its_sheet_and_most_of_them_or_when_all_are_there(self):
        for count, own in ((7, False), (8, True), (12, True)):
            text = [",".join(["Mark"] + (["Graphics"] + HEADERS)[:count]), "XX-01" + "," * count]
            with self.subTest(count=count), mock.patch.object(library, "MOST_COLUMNS", MOST):
                self.assertIs(self.lib("\n".join(text))["has_tool_columns"], own)
        rows = [["Mark", "Graphics", "Transparency"], ["XX-01", "see A-101", "none"]]
        self.assertIs(library.read_library(write_xlsx(self.folder / "Own.xlsx", [("Materials", rows, "")]))["has_tool_columns"], False)
        whole = [["Mark", "Graphics"] + HEADERS, ["XX-01", "Custom"] + [""] * FIELDS]
        self.assertIs(library.read_library(write_xlsx(self.folder / "All.xlsx", [("Materials", whole, "")]))["has_tool_columns"], True)

    def test_one_column_for_the_mark_and_one_for_the_name(self):
        path = write_xlsx(self.folder / "Lib.xlsx", [("Materials", [["Material Code", "Mark", "Description", "Item Name"], ["X1", "XX-01", "As shown", "Tile"]], "")])
        lib = library.read_library(path)
        self.assertEqual((lib["header_mapping"], lib["rows"][0]["mark"], lib["rows"][0]["name"]), ({"B": "Mark", "C": "Name"}, "XX-01", "As shown"))
        self.assertEqual(library.plan_writes(lib, {}, {"XX-01": "New"}, {"XX-01": "XX-02"})["cells"], {(2, "B"): "XX-02", (2, "C"): "New"})
        self.assertEqual(library.inspect_import(path)["doubtful"], [("Mark", ["Mark", "Material Code"]), ("Name", ["Description", "Item Name"])])

    def test_a_formula_takes_its_cell_even_when_it_shows_nothing(self):
        path = write_xlsx(self.folder / "Lib.xlsx", [("Materials", [["Mark", "Name"], ["XX-01", "Tile"]], "")])
        with zipfile.ZipFile(path) as archive:
            parts = {name: archive.read(name) for name in archive.namelist()}
        sheet = parts["xl/worksheets/sheet1.xml"].decode("utf-8")
        sheet = sheet.replace('</row></sheetData>', '<c r="E2" t="str"><f>IF(A2="","","")</f><v></v></c></row></sheetData>').replace(
            '<c r="B2" t="inlineStr"><is><t xml:space="preserve">Tile</t></is></c>', '<c r="B2" t="str"><f>A2&amp;"x"</f><v>Tile</v></c>')
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in parts.items():
                archive.writestr(name, sheet if name.endswith("sheet1.xml") else data)
        lib = library.read_library(path)
        self.assertEqual((lib["rows"][0]["name"], lib["rows"][0]["formulas"]), ("Tile", ["Name"]))
        self.assertEqual(library.plan_writes(lib, {"XX-01": ("Standard", BLANK)})["new_columns"][0], ("F", "Graphics"))

    def test_a_mark_less_rows_snapshot_keeps_its_lower_case_key(self):
        lib = self.lib("Mark,Name\n,White Oak\n", snapshot=[["NAME:White Oak"] + [""] * FIELDS])
        self.assertEqual(sorted(lib["snapshot"]), ["name:white oak"])


class StaleTests(Case):
    def test_a_rewrite_with_the_same_size_and_time_is_seen(self):
        lib = library.read_library(self.put("Lib.csv", "Mark,Name\nXX-TL-03,Tile\n"))
        self.assertEqual(library.has_changed(lib), (False, ""))
        stamp = os.stat(lib["path"])
        self.put("Lib.csv", "Mark,Name\nXX-TL-04,Tile\n")
        os.utime(lib["path"], ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.assertEqual(library.has_changed(lib), (True, "Lib.csv changed since it was opened. Press Read again to see what is new."))

    def test_a_missing_file_counts_as_changed(self):
        lib = self.lib("Mark\nXX-01\n")
        os.rename(lib["path"], self.path("moved.xlsx"))
        self.assertTrue(library.has_changed(lib)[0])


class ImportCheckTests(Case):
    def test_findings_never_raise(self):
        info = library.inspect_import(self.put("M.csv", "Mark,Name\nPT-05,A\nPT-05,B\n,C\n"))
        self.assertEqual((info["ok"], info["duplicates"], info["no_mark_rows"], info["count"]), (True, [("PT-05", [2, 3])], [4], 3))

    def test_a_workbook(self):
        path = write_library(self.folder / "M.xlsx", "Mark,Name,Comments\nPT-05,\npt-05,B\n,C\nPT-05,D\n,,\n")
        self.assertEqual(library.inspect_import(path), {
            "ok": True, "no_mark_column": False, "headers": ["Mark", "Name", "Comments"], "count": 4, "has_name_column": True,
            "has_comments_column": True, "no_mark_rows": [4], "no_name_rows": [2], "duplicates": [("PT-05", [2, 3, 5])],
            "has_tool_columns": False, "doubtful": [], "in_the_way": "", "error": ""})
        done = write_library(self.folder / "L.xlsx", "Mark,Name,Graphics,Surface FG Color\nPT-05,A,,\n")
        self.assertIs(library.inspect_import(done)["has_tool_columns"], True)

    def test_without_a_name_column_no_row_is_missing_one(self):
        info = library.inspect_import(self.put("M.csv", "Mark\nPT-05\nPT-06\n"))
        self.assertEqual((info["has_name_column"], info["no_name_rows"], info["count"]), (False, [], 2))

    def test_no_mark_column_and_an_unreadable_file(self):
        info = library.inspect_import(self.put("M.csv", "Item,Desc\nA,B\n"))
        self.assertEqual((info["ok"], info["no_mark_column"], info["headers"]), (False, True, ["Item", "Desc"]))
        info = library.inspect_import(self.put("M.xlsx", "not a zip"))
        self.assertEqual((info["ok"], info["no_mark_column"]), (False, False))
        self.assertIn("M.xlsx", info["error"])
        self.assertNotIn("ValueError", info["error"])
        self.assertTrue(any("ValueError" in line for line in self.logged), self.logged)

    def test_an_unexpected_error_is_reported_without_its_type(self):
        with mock.patch.object(library, "_marked_rows", side_effect=KeyError("header")):
            info = library.inspect_import(self.put("M.csv", "Mark\nPT-05\n"))
        self.assertEqual((info["ok"], info["error"]), (False, "'header'"))

    def test_a_spec_export(self):
        path = write_library(self.folder / "export.xlsx", "Mark,Name\nPT-05,A\n,B\nPT-06,\nPT-05,C\n,\n")
        info = library.inspect_spec_export(path)
        self.assertEqual((info["ok"], info["count"], info["has_name_column"], info["has_tool_columns"]), (True, 4, True, False))
        self.assertEqual((info["no_mark_rows"], info["no_name_rows"], info["duplicates"]), ([3], [4], [("PT-05", [2, 5])]))
        rows = library.spec_export_rows(path)["rows"]
        self.assertEqual([(row["mark"], row["name"]) for row in rows], [("PT-05", "A"), ("", "B"), ("PT-06", ""), ("PT-05", "C")])
        self.assertEqual(set(rows[0]), {"mark", "name", "comments"})
        self.assertFalse(library.inspect_spec_export(self.path("missing.xlsx"))["ok"])

    def test_a_free_name_for_the_new_library(self):
        taken = {os.path.join("f", "M.xlsx"), os.path.join("f", "M (2).xlsx")}
        self.assertEqual(library.free_destination("f", "M", exists=taken.__contains__), os.path.join("f", "M (3).xlsx"))
        self.assertEqual(library.free_destination("f", "M", exists=lambda path: False), os.path.join("f", "M.xlsx"))


# -- planning --------------------------------------------------------------------------------

class PlanTests(Case):
    def test_tool_columns_come_after_the_last_used_column(self):
        lib = self.lib("Mark,Name,Notes\nXX-TL-03,Porcelain Tile,x\n")
        plan = library.plan_writes(lib, {"XX-TL-03": ("Standard", TILE_VALUES)})
        self.assertEqual((plan["new_columns"][:2], len(plan["new_columns"])), ([("D", "Graphics"), ("E", "Surface FG Pattern")], FIELDS + 1))
        self.assertEqual((plan["cells"][(2, "D")], plan["cells"][(2, "E")], plan["snapshot"]["XX-TL-03"]), ("Standard", '4" Tile [Model]', TILE_VALUES))

    def test_a_plan_without_writes_adds_no_columns(self):
        lib = self.lib("Mark,Name\nXX-TL-03,Tile\n")
        self.assertEqual((library.plan_writes(lib, {})["new_columns"], library.plan_writes(lib, {})["cells"]), ([], {}))
        plan = library.plan_writes(lib, {}, name_edits={"XX-TL-03": "Porcelain Tile"})
        self.assertEqual(plan["cells"], {(2, "B"): "Porcelain Tile"})

    def test_a_complete_plan_makes_the_columns_for_nothing(self):
        lib = self.lib("Mark\nXX-01\n")
        self.assertEqual((len(library.plan_writes(lib, {}, complete=True)["new_columns"]), library.plan_writes(lib, {}, complete=True)["cells"]), (12, {}))

    def test_a_partial_block_keeps_its_columns_and_gets_the_missing_fields(self):
        lib = self.lib("Mark,Name,Graphics,Surface FG Pattern,Notes\nXX-TL-03,Tile,Standard,Sand [Drafting],x\n")
        plan = library.plan_writes(lib, {"XX-TL-03": ("Standard", TILE_VALUES)})
        self.assertEqual((plan["columns"]["Graphics"], plan["columns"]["SurfaceFgPattern"]), ("C", "D"))
        added = [library.column_letter(number) for number in range(6, 16)]
        self.assertEqual([key for key, _ in plan["new_columns"]], added)
        self.assertEqual([plan["columns"][field] for field in graphics.GRAPHICS_FIELDS if field != "SurfaceFgPattern"], added)

    def test_snapshot_entries_of_rows_that_left_the_library_are_dropped(self):
        lib = self.lib("Mark,Name\nXX-TL-03,Tile\nXX-ST-01,Stone\n", snapshot=[["XX-TL-03"] + [""] * FIELDS, ["OLD-01"] + [""] * FIELDS])
        self.assertEqual(sorted(lib["snapshot"]), ["OLD-01", "XX-TL-03"])
        self.assertEqual(sorted(library.plan_writes(lib, {})["snapshot"]), ["XX-TL-03"])
        self.assertEqual(sorted(library.plan_writes(lib, {"XX-ST-01": ("Standard", TILE_VALUES)})["snapshot"]), ["XX-ST-01", "XX-TL-03"])

    def test_a_mark_edit_moves_its_rows_snapshot(self):
        lib = self.lib("Mark,Name\nXX-TL-03,Tile\nPT-05,Paint\n")
        lib["snapshot"] = {"XX-TL-03": shade(1), "PT-05": shade(5)}
        plan = library.plan_writes(lib, {}, mark_edits={"XX-TL-03": "XX-TL-04"})
        self.assertEqual(plan["cells"], {(2, "A"): "XX-TL-04"})
        self.assertEqual(plan["snapshot"], {"XX-TL-04": shade(1), "PT-05": shade(5)})

    def test_swapped_marks_and_swapped_names_swap_their_snapshots(self):
        lib = self.lib("Mark,Name\nPT-05,Paint\nPT-06,Wall\n")
        lib["snapshot"] = {"PT-05": shade(5), "PT-06": shade(6)}
        plan = library.plan_writes(lib, {}, mark_edits={"PT-05": "PT-06", "PT-06": "PT-05"})
        self.assertEqual(plan["snapshot"], {"PT-06": shade(5), "PT-05": shade(6)})
        lib = self.lib("Mark,Name\n,White Oak\n,Black Walnut\n")
        lib["snapshot"] = {"name:white oak": shade(1), "name:black walnut": shade(2)}
        edits = {"name:white oak": "Black Walnut", "name:black walnut": "White Oak"}
        self.assertEqual(library.rekeyed_rows(lib, edits), {"name:white oak": "name:black walnut", "name:black walnut": "name:white oak"})
        self.assertEqual(library.plan_writes(lib, {}, edits)["snapshot"], {"name:black walnut": shade(1), "name:white oak": shade(2)})

    def test_rows_that_were_not_edited_move_as_the_reload_will_key_them(self):
        lib = self.lib("Mark,Name\n,White Oak\n,white oak\n,Ash\n")
        lib["snapshot"] = {"name:white oak#3": shade(3), "name:ash": shade(4)}
        edits = {"name:white oak": "Cherry", "name:ash": "WHITE OAK"}
        self.assertEqual(library.rekeyed_rows(lib, edits), {"name:white oak": "name:cherry", "name:white oak#3": "name:white oak",
                                                            "name:ash": "name:white oak#4"})
        plan = library.plan_writes(lib, {}, edits)
        self.assertEqual(plan["snapshot"], {"name:white oak": shade(3), "name:white oak#4": shade(4)})

    def test_names_renamed_onto_each_other(self):
        lib = self.lib("Mark,Name\n,White Oak\n,Black Walnut\n,Ash\n")
        self.assertEqual(library.rekeyed_rows(lib, {"name:white oak": "Ash", "name:black walnut": "Elm"}),
                         {"name:white oak": "name:ash", "name:black walnut": "name:elm", "name:ash": "name:ash#4"})
        self.assertEqual(library.rekeyed_rows(lib, {"name:white oak": "Elm", "name:black walnut": "Elm", "name:ash": "White Oak"}),
                         {"name:white oak": "name:elm", "name:black walnut": "name:elm#3", "name:ash": "name:white oak"})

    def test_mark_edits_rekey_as_the_reload_does(self):
        lib = self.lib("Mark,Name\nXX-TL-03,Tile\n,White Oak\nPT-05,Paint\n,Paint\n")
        edits = {"XX-TL-03": "xx-tl-04", "name:white oak": "WD-01", "PT-05": ""}
        self.assertEqual(library.rekeyed_rows(lib, None, edits), {
            "XX-TL-03": "XX-TL-04", "name:white oak": "WD-01", "PT-05": "name:paint", "name:paint": "name:paint#5"})
        self.assertEqual(library.rekeyed_rows(lib, {"name:white oak": "Ash"}, {"name:white oak": "WD-01"}), {"name:white oak": "WD-01"})

    def test_rekeyed_rows_leaves_marked_rows_and_a_library_without_names(self):
        lib = self.lib("Mark,Name\nPT-05,Paint\n,White Oak\n")
        self.assertEqual(library.rekeyed_rows(lib, {"PT-05": "Paint 2", "name:white oak": "Ash"}), {"name:white oak": "name:ash"})
        self.assertEqual(library.rekeyed_rows(self.lib("Mark\nPT-05\n", "N.xlsx"), {"PT-05": "Paint"}), {})

    def test_a_write_without_graphics_leaves_the_tool_columns_unformatted(self):
        lib = self.lib("Mark,Name,Graphics,Surface FG Pattern\nXX-TL-03,Tile,Standard,Sand\n")
        self.assertEqual(excel._tool_columns_to_format(library.plan_writes(lib, {}, {"XX-TL-03": "Tile 2"})), [])
        plan = library.plan_writes(lib, {"XX-TL-03": ("Standard", TILE_VALUES)})
        self.assertEqual(excel._tool_columns_to_format(plan), [plan["columns"][f] for f in ("Graphics",) + graphics.GRAPHICS_FIELDS])

    def test_what_is_written_reads_back(self):
        lib = self.lib("Mark,Name\nXX-TL-03,Fa\u00e7ade\n,White Oak\n")
        writes = {"XX-TL-03": ("Custom", {"SurfaceFgColor": "1,2,3"}), "name:white oak": ("Standard", BLANK)}
        plan = library.plan_writes(lib, writes, {"XX-TL-03": "Renamed", "name:white oak": "Oak"})
        cells = {(row["row_number"], column): value for row in lib["raw_rows"] for column, value in row["values"].items()}
        for column, header in plan["new_columns"]:
            cells[(1, column)] = header
        cells.update(plan["cells"])
        columns = range(1, FIELDS + 4)
        rows = [[cells.get((row, library.column_letter(column)), "") for column in columns] for row in (1, 2, 3)]
        data = excel._metadata_grid({"mode": "custom", "prefix": "_ ", "separator": " \u00b7 "}, plan["snapshot"])
        again = library.read_library(write_xlsx(self.folder / "Again.xlsx", [
            ("Materials", rows, ""), (library.METADATA_SHEET, data, "veryHidden")]))
        first = again["rows"][0]
        self.assertEqual((first["name"], first["marker"], first["cells"]["SurfaceFgColor"]), ("Renamed", "Custom", "1,2,3"))
        self.assertEqual(again["metadata"], {"mode": "custom", "prefix": "_ ", "separator": " \u00b7 "})
        self.assertEqual(sorted(again["snapshot"]), sorted(row["key"] for row in again["rows"]))


class PatternTests(Case):
    SHAPES = dict.fromkeys(['4" Tile [Model]', "Brick, running [Model]", "Brick, running [Drafting]", "Diagonal [Drafting]", "aggregate [Model]"], {})

    def test_lists_keep_quotes_and_commas_and_split_both_targets(self):
        lists = library.pattern_lists(self.SHAPES)
        self.assertEqual((lists["graphics"], lists["yes_no"]), (["Standard", "Custom"], ["Yes", "No"]))
        self.assertEqual(lists["surface"], ["None", '4" Tile', "aggregate", "Brick, running [Model]", "Brick, running [Drafting]", "Diagonal"])
        self.assertEqual(lists["drafting"], ["None", "Brick, running [Drafting]", "Diagonal"])
        self.assertEqual(library.pattern_groups(self.SHAPES), {"model": ['4" Tile', "aggregate", "Brick, running [Model]"],
                                                               "drafting": ["Brick, running [Drafting]", "Diagonal"]})

    def test_a_project_without_patterns_offers_only_none(self):
        self.assertEqual(library.pattern_groups(None), {"model": [], "drafting": []})
        self.assertEqual((library.pattern_lists({})["surface"], library.pattern_lists(None)["drafting"]), (["None"], ["None"]))


# -- the formatting, as data -----------------------------------------------------------------

COLUMNS = {field: library.column_letter(number) for number, field in enumerate((graphics.MARKER_HEADER,) + graphics.GRAPHICS_FIELDS, 3)}
LISTS = {"graphics": ["Standard", "Custom"], "surface": ["None", "Diagonal"], "drafting": ["None"], "yes_no": ["Yes", "No"]}


class DressTests(Case):
    def test_the_columns_follow_a_header_below_row_one(self):
        spec = excel.dress_spec(3, 10, COLUMNS, created={"C", "D"}, lists=LISTS, colors=[])
        by = {item["range"].split(":")[0].rstrip("0123456789"): item for item in spec["validations"]}
        self.assertEqual((spec["freeze_row"], by["C"]["range"], by["C"]["formula1"], by["C"]["alert"]), (3, "C4:C1010", "=MB_Graphics", excel._XL_ALERT_STOP))
        self.assertEqual((by["D"]["formula1"], by["D"]["alert"]), ("=MB_SurfacePatterns", excel._XL_ALERT_INFO))
        # The surface background and both cut columns take drafting patterns only (Revit API).
        self.assertEqual([by[column]["formula1"] for column in "FHJ"], ["=MB_DraftingPatterns"] * 3)
        self.assertEqual(by["M"]["formula1"], "=MB_YesNo")
        self.assertEqual((by["N"]["kind"], by["N"]["formula1"], by["N"]["formula2"]), (excel._XL_VALIDATE_WHOLE, "0", "100"))
        self.assertIn("R,G,B", by["E"]["input"])
        self.assertTrue(dict(spec["notes"])["C3"].startswith("Managed by Materials Batch."))
        self.assertEqual((spec["widths"], spec["lists"]), ([("C", 14), ("D", 26)], LISTS))

    def test_without_lists_or_tool_columns(self):
        kinds = [item["kind"] for item in excel.dress_spec(1, 5, COLUMNS, set(), None, [])["validations"]]
        self.assertNotIn(excel._XL_VALIDATE_LIST, kinds)
        self.assertIn(excel._XL_VALIDATE_WHOLE, kinds)
        spec = excel.dress_spec(1, 5, {}, set(), LISTS, [])
        self.assertEqual((spec["freeze_row"], spec["validations"], spec["notes"], spec["fills"], spec["lists"]), (1, [], [], [], None))

    def test_notes_cover_every_column_and_fit_excels_limits(self):
        self.assertEqual(set(excel.HEADER_NOTES), set((graphics.MARKER_HEADER,) + graphics.GRAPHICS_FIELDS))
        for item in excel.dress_spec(1, 5, COLUMNS, set(), LISTS, [])["validations"]:
            self.assertLessEqual(len(item["error"]), 225, item)
            self.assertLessEqual(len(item["input"]), 255, item)

    def test_each_list_has_its_own_name(self):
        self.assertEqual(excel.LIST_NAMES, (("graphics", "MB_Graphics"), ("surface", "MB_SurfacePatterns"),
                                            ("drafting", "MB_DraftingPatterns"), ("yes_no", "MB_YesNo")))

    def test_color_cells_follow_row_numbers_across_blank_rows(self):
        lib = self.lib('Mark,Name,Graphics,Surface FG Color\nXX-01,A,Custom,"10,20,30"\n,,,\nXX-02,B,Custom,bad\nXX-03,C,Custom,\n')
        plan = library.plan_writes(lib, {"XX-03": ("Custom", {"SurfaceFgColor": "1,2,3"})})
        cells = excel._color_cells(lib, plan, plan["columns"])
        column = plan["columns"]["SurfaceFgColor"]
        for row, text in ((2, "10,20,30"), (4, "bad"), (5, "1,2,3")):
            self.assertIn((row, column, text), cells)
        self.assertEqual([cell for cell in cells if cell[0] == 3], [])

    def test_a_color_that_this_write_blanks_loses_its_fill(self):
        lib = self.lib('Mark,Name,Graphics,Surface FG Color\nXX-01,A,Custom,"10,20,30"\n')
        plan = library.plan_writes(lib, {"XX-01": ("Custom", {"SurfaceFgColor": ""})})
        columns = {field: plan["columns"][field] for field in ("SurfaceFgColor", "ShadingColor")}
        spec = excel.dress_spec(1, 2, columns, set(), None, excel._color_cells(lib, plan, columns))
        self.assertEqual((spec["fills"], spec["clear_fills"]),
                         ([], ["{}2,{}2".format(*sorted(columns.values()))]))

    def test_fills_group_by_color_in_short_addresses(self):
        spec = excel.dress_spec(1, 4, {"SurfaceFgColor": "E"}, set(), None, [(2, "E", "10,20,30"), (3, "E", "Mid = 10,20,30"), (4, "E", "bad")])
        self.assertEqual(spec["fills"], [(10 + 20 * 256 + 30 * 65536, excel._WHITE, ["E2,E3"])])
        self.assertEqual(spec["clear_fills"], ["E4"])
        spec = excel.dress_spec(1, 201, {"SurfaceFgColor": "E"}, set(), None, [(row, "E", "250,250,240") for row in range(2, 202)])
        fill, font, groups = spec["fills"][0]
        self.assertEqual((font, sum(len(group.split(",")) for group in groups)), (excel._INK, 200))
        self.assertLessEqual(max(len(group) for group in groups), 240)


# -- words about errors ----------------------------------------------------------------------

class Clr:
    def __init__(self, name, message):
        self.name, self.Message = name, message

    def GetType(self):
        return types.SimpleNamespace(Name=self.name)


def clr_error(name="UnauthorizedAccessException", message="Access to the path is denied."):
    error = SystemError(message)
    error.clsException = Clr(name, message)
    return error


class ErrorTests(Case):
    def test_a_user_reads_the_first_line_of_the_errors_own_message(self):
        self.assertEqual(library.why(ValueError("Bad value.\nMore detail.")), "Bad value.")
        self.assertEqual(library.why(clr_error(message="Refused.\r\n   at Excel")), "Refused.")
        self.assertEqual(library.why(RuntimeError()), "RuntimeError")
        self.assertEqual(library.why(clr_error(message="")), "UnauthorizedAccessException")

    def test_the_log_gets_the_type_too(self):
        self.assertEqual(library.error_text(OSError("busy")), "OSError: busy")
        self.assertEqual(library.error_text(clr_error()), "UnauthorizedAccessException: Access to the path is denied.")
        self.assertEqual(library.error_text(clr_error("Exception")), "SystemError: Access to the path is denied.")

    def test_what_is_retried(self):
        def os_error(number, winerror=None):
            error = OSError("x")
            error.errno, error.winerror = number, winerror
            return error
        sharing = [(32, None), (33, None), (13, 32)]
        denied = [(13, 5), (13, None), (None, 5)]
        for number, winerror in sharing:
            self.assertTrue(library._is_sharing_error(os_error(number, winerror)), (number, winerror))
        for number, winerror in denied + [(5, None)]:
            self.assertFalse(library._is_sharing_error(os_error(number, winerror)), (number, winerror))
        for number, winerror in sharing + denied:
            self.assertTrue(library._is_retryable(os_error(number, winerror)), (number, winerror))
        for error in (os_error(2), os_error(None, 2), clr_error("ArgumentException"), SystemError("no .NET type")):
            self.assertFalse(library._is_retryable(error), error)
        self.assertTrue(library._is_retryable(clr_error()))


# -- locks -----------------------------------------------------------------------------------

def sharing(*args, **kwargs):
    raise IOError(32, "busy")


class LockTests(Case):
    def test_missing_and_read_only(self):
        self.assertEqual(library.is_writable(self.path("Lib.xlsx")), (False, "Lib.xlsx was not found."))
        path = self.put("Lib.xlsx")
        os.chmod(path, stat.S_IREAD)
        self.addCleanup(os.chmod, path, stat.S_IREAD | stat.S_IWRITE)
        self.assertEqual(library.is_writable(path), (False, "Lib.xlsx is read-only. Clear its read-only setting in File Explorer, then try again."))

    def test_a_brief_lock_is_waited_out_and_a_lasting_one_asks_to_close_excel(self):
        path, calls, slept = self.put("Lib.xlsx"), [], []

        def twice(*args):
            calls.append(1)
            if len(calls) < 3:
                sharing()
            return types.SimpleNamespace(Close=lambda: None)

        with mock.patch.object(File, "Open", twice):
            self.assertEqual(library.is_writable(path, sleep=slept.append), (True, ""))
        self.assertEqual(len(calls), 3)
        del slept[:]
        with mock.patch.object(File, "Open", sharing):
            self.assertEqual(library.is_writable(path, sleep=slept.append),
                             (False, "Close Lib.xlsx in Excel, then try again. The tool writes into it."))
        self.assertEqual(len(slept), library.LOCK_CHECK_ATTEMPTS - 1)

    def test_another_error_gives_its_own_reason(self):
        with mock.patch.object(File, "Open", side_effect=clr_error()):
            self.assertEqual(library.is_writable(self.put("Lib.xlsx")), (False, "Could not open Lib.xlsx for writing: Access to the path is denied."))


# -- putting away and swapping ---------------------------------------------------------------

class PutAwayTests(Case):
    def test_only_the_tools_temp_and_backup_files_are_deleted(self):
        for name in ("Lib.materialsbatch-new.xlsx", "Lib.materialsbatch-second.xlsx", "Lib.materialsbatch-old.xlsm"):
            path = self.put(name)
            library.put_away(path)
            self.assertFalse(os.path.exists(path), name)
        for name in ("Lib.xlsx", "Lib.pending.xlsx", "Lib.pending.2.xlsx", "Lib.csv", "materialsbatch-new.xlsx"):
            path = self.put(name)
            with self.assertRaises(ValueError):
                library.put_away(path)
            self.assertTrue(os.path.exists(path), name)
        folder = self.folder / "x.materialsbatch-new.d"
        folder.mkdir()
        with self.assertRaises(OSError):
            library.put_away(str(folder))

    def test_what_could_not_be_removed_is_reported(self):
        stuck = self.folder / "x.materialsbatch-new.xlsx"
        stuck.mkdir()
        failures = library.remove_quietly(str(stuck))
        self.assertEqual(len(failures), 1)
        self.assertTrue(failures[0].startswith(str(stuck) + ": "), failures)
        gone, kept = self.put("y.materialsbatch-new.xlsx"), self.put("Lib.xlsx")
        self.assertEqual((library.remove_quietly(gone), library.remove_quietly(gone)), ([], []))
        self.assertEqual((len(library.remove_quietly(kept)), os.path.exists(kept)), (1, True))

    def test_no_generated_module_deletes_any_other_way(self):
        for name, content in GENERATED.items():
            for pattern in BANNED_PATTERNS:
                self.assertNotRegex(content.decode("utf-8"), pattern, name)


def plain_name(text):
    """Without what is random in the names of the working files."""
    return re.sub("-[0-9a-f]{8}[.]", ".", text)


class SwapTests(Case):
    def pair(self, dest="Lib.xlsx", old="old", new="new"):
        stem, extension = os.path.splitext(dest)
        temp = self.put(stem + ".materialsbatch-new" + extension, new)
        if old is not None:
            self.put(dest, old)
        return temp, self.path(dest)

    def test_replace_file_retries_sharing_errors_then_succeeds(self):
        temp, dest = self.pair()
        real, calls = File.Replace, []

        def flaky(*args):
            calls.append(1)
            if len(calls) < 3:
                sharing()
            real(*args)

        with mock.patch.object(File, "Replace", flaky):
            self.assertEqual(library.replace_file(temp, dest, sleep=lambda s: None), (True, ""))
        self.assertEqual((len(calls), self.read("Lib.xlsx")), (3, "new"))

    def test_other_errors_are_not_retried(self):
        temp, dest = self.pair()
        for error, message in ((ValueError("Bad path."), "Bad path."), (RuntimeError(), "RuntimeError")):
            with mock.patch.object(File, "Replace", side_effect=error) as replace:
                self.assertEqual(library.replace_file(temp, dest, sleep=lambda s: None), (False, message))
            self.assertEqual(replace.call_count, 1)

    def swap(self, **more):
        """A new version for a library that was read. (outcome, message, {file: what is in it})."""
        temp, dest = self.pair()
        lib = {"path": dest, "fingerprint": library.fingerprint(dest)}
        before = more.pop("before", None)
        if before:
            before()
        made = library.checksum(temp)
        if more.get("then"):
            more["then"](temp)
        outcome, message = library.swap_in(temp, lib, made, sleep=more.get("sleep", lambda seconds: None), keep=more.get("keep", True))
        return outcome, message, {plain_name(name): self.read(name) for name in self.names()}

    def test_a_new_version_takes_the_librarys_place(self):
        self.assertEqual(self.swap(), ("done", "", {"Lib.xlsx": "new"}))

    def test_a_library_that_stays_locked_keeps_the_new_version_as_pending(self):
        slept = []
        with mock.patch.object(File, "Replace", sharing):
            outcome, message, files = self.swap(sleep=slept.append)
        self.assertEqual((outcome, len(slept), files), ("failed", 4, {"Lib.xlsx": "old", "Lib.pending.xlsx": "new"}))
        self.assertEqual(message, "Lib.xlsx could not be replaced ([Errno 32] busy). The new version is beside it: Lib.pending.xlsx.")

    def test_what_somebody_saves_in_the_last_moment_stays(self):
        outcome, message, files = self.swap(before=lambda: self.put("Lib.xlsx", "theirs"))
        self.assertEqual((outcome, files), ("conflict", {"Lib.xlsx": "theirs", "Lib.conflict.xlsx": "new"}))
        self.assertIn("so that version stays. The new version is beside it: Lib.conflict.xlsx.", message)

    def test_two_saves_by_somebody_else(self):
        """One right before the new version comes, and one before what was there is put back, or while that is done."""
        real = File.Replace
        for before_it_is_looked_at, last, other in ((True, "theirs, again", "theirs"), (False, "theirs", "theirs, again")):
            with self.subTest(before_it_is_looked_at=before_it_is_looked_at):
                calls = []

                def replace(origin, destination, backup):
                    if calls and not before_it_is_looked_at:
                        self.put("Lib.xlsx", "theirs, again")
                    real(origin, destination, backup)
                    if not calls and before_it_is_looked_at:
                        self.put("Lib.xlsx", "theirs, again")
                    calls.append(1)
                with mock.patch.object(File, "Replace", replace):
                    outcome, message, files = self.swap(before=lambda: self.put("Lib.xlsx", "theirs"))
                self.assertEqual((outcome, files), ("conflict", {"Lib.xlsx": last, "Lib.materialsbatch-old.xlsx": other, "Lib.conflict.xlsx": "new"}))
                self.assertIn("Somebody saved Lib.xlsx more than once at the same time.", message)
                self.assertIn("The new version is beside it: Lib.conflict.xlsx.", message)
                for name in self.names():
                    File.Delete(self.path(name))

    def test_a_save_right_after_the_new_version_came(self):
        real = File.Replace

        def replace(origin, destination, backup):
            real(origin, destination, backup)
            self.put("Lib.xlsx", "theirs")
        with mock.patch.object(File, "Replace", replace):
            outcome, message, files = self.swap()
        self.assertEqual((outcome, files), ("conflict", {"Lib.xlsx": "theirs", "Lib.conflict.xlsx": "new"}))

    def test_a_new_version_that_is_not_what_was_looked_at(self):
        outcome, message, files = self.swap(then=lambda temp: Path(temp).write_text("another", encoding="utf-8"))
        self.assertEqual((outcome, files), ("failed", {"Lib.xlsx": "old", "Lib.materialsbatch-new.xlsx": "another"}))
        self.assertIn("is not what the tool has written anymore", message)

    def test_what_can_be_made_again_is_not_kept(self):
        with mock.patch.object(File, "Replace", sharing):
            outcome, message, files = self.swap(keep=False)
        self.assertEqual((outcome, message, files), ("failed", "Lib.xlsx could not be replaced ([Errno 32] busy).", {"Lib.xlsx": "old"}))
        outcome, message, files = self.swap(keep=False, before=lambda: self.put("Lib.xlsx", "theirs"))
        self.assertEqual((outcome, files), ("conflict", {"Lib.xlsx": "theirs"}))

    def test_what_somebody_saves_between_two_attempts_stays(self):
        real, calls = File.Replace, []

        def flaky(*args):
            calls.append(1)
            if len(calls) == 1:
                self.put("Lib.xlsx", "theirs")
                sharing()
            real(*args)
        with mock.patch.object(File, "Replace", flaky):
            outcome, message, files = self.swap()
        self.assertEqual((outcome, files), ("conflict", {"Lib.xlsx": "theirs", "Lib.conflict.xlsx": "new"}))

    def test_a_version_of_somebody_that_cannot_go_back_is_named(self):
        real = File.Replace

        def one_way(origin, destination, backup):
            if ".materialsbatch-old-" in origin:
                raise ValueError("No way back.")
            real(origin, destination, backup)
        with mock.patch.object(File, "Replace", one_way):
            outcome, message, files = self.swap(before=lambda: self.put("Lib.xlsx", "theirs"))
        self.assertEqual((outcome, files), ("conflict", {"Lib.xlsx": "new", "Lib.materialsbatch-old.xlsx": "theirs"}))
        self.assertIn("That version is beside it now: Lib.materialsbatch-old.xlsx.", plain_name(message))

    def test_a_backup_with_somebodys_version_is_never_deleted(self):
        """Windows has moved a newer version to the backup and stopped, and then somebody saves once more."""
        def half(origin, destination, backup):
            os.replace(destination, backup)
            self.put("Lib.xlsx", "theirs, again")
            raise ValueError("Stopped halfway.")
        with mock.patch.object(File, "Replace", half):
            outcome, message, files = self.swap(before=lambda: self.put("Lib.xlsx", "theirs"))
        self.assertEqual((outcome, files), ("conflict", {"Lib.xlsx": "theirs, again", "Lib.materialsbatch-old.xlsx": "theirs", "Lib.conflict.xlsx": "new"}))

    def test_a_library_that_is_newer_when_replacing_it_fails(self):
        with mock.patch.object(File, "Replace", side_effect=ValueError("No.")):
            outcome, message, files = self.swap(before=lambda: self.put("Lib.xlsx", "theirs"))
        self.assertEqual((outcome, files), ("conflict", {"Lib.xlsx": "theirs", "Lib.conflict.xlsx": "new"}), "nobody is told to put ours in its place")

    def test_a_version_that_waits_there_is_never_written_over(self):
        self.put("Lib.pending.xlsx", "earlier")
        self.put("Lib.pending.2.xlsx", "second")
        temp, dest = self.pair()
        self.assertEqual(library.put_aside(temp, dest), "The new version is beside it: Lib.pending.3.xlsx.")
        self.assertEqual([self.read(name) for name in ("Lib.pending.xlsx", "Lib.pending.2.xlsx", "Lib.pending.3.xlsx")], ["earlier", "second", "new"])
        temp, dest = self.pair()
        self.assertEqual(library.put_aside(temp, dest, conflict=True), "The new version is beside it: Lib.conflict.xlsx.")
        self.assertEqual(library.leftover_files(dest), [self.path(name) for name in ("Lib.pending.xlsx", "Lib.pending.2.xlsx", "Lib.pending.3.xlsx", "Lib.conflict.xlsx")])

    def test_a_new_version_that_cannot_be_moved_stays_and_is_named(self):
        with mock.patch.object(File, "Replace", sharing), mock.patch.object(File, "Move", side_effect=clr_error()):
            outcome, message, files = self.swap()
        self.assertEqual((outcome, files), ("failed", {"Lib.xlsx": "old", "Lib.materialsbatch-new.xlsx": "new"}))
        self.assertIn("beside it: Lib.materialsbatch-new.xlsx.", plain_name(message))

    def test_a_replace_that_stops_after_the_backup_puts_the_old_library_back(self):
        def half(origin, destination, backup):
            os.replace(destination, backup)
            raise ValueError("Stopped halfway.")
        with mock.patch.object(File, "Replace", half):
            self.assertEqual(self.swap()[2], {"Lib.xlsx": "old", "Lib.pending.xlsx": "new"})
        # And when even that fails, both versions are still there, and the user is told where to look.
        with mock.patch.object(File, "Replace", half), mock.patch.object(File, "Move", side_effect=clr_error()):
            outcome, message, files = self.swap()
        self.assertEqual((outcome, files["Lib.materialsbatch-old.xlsx"], files["Lib.materialsbatch-new.xlsx"]), ("failed", "old", "new"))
        self.assertIn(".materialsbatch", message)

    def test_a_backup_that_cannot_be_removed_does_not_undo_a_good_save(self):
        with mock.patch.object(File, "Delete", side_effect=clr_error()):
            outcome, message, files = self.swap()
        self.assertEqual((outcome, message, files["Lib.xlsx"]), ("done", "", "new"))
        self.assertIn("could not remove", self.logged[-1])


class OneRunTests(Case):
    def test_the_copy_is_what_was_read_or_there_is_none(self):
        lib = self.lib("Mark,Name\nXX-01,Tile\n")
        copy, other = library.origin_path_for(lib["path"]), library.origin_path_for(lib["path"])
        self.assertIs(library.take_copy(lib, copy), True)
        self.assertEqual((plain_name(os.path.basename(copy)), Path(copy).read_bytes()), ("Lib.materialsbatch-origin.xlsx", Path(lib["path"]).read_bytes()))
        self.assertNotEqual(copy, other)
        self.put("Lib.xlsx", "changed")
        self.assertIs(library.take_copy(lib, other), False)
        with self.assertRaises(ValueError):
            library.take_copy(lib, copy)
        with mock.patch.object(library.shutil, "copyfile", side_effect=lambda path, target: (Path(target).write_text("half"), sharing())):
            with self.assertRaises(OSError):
                library.take_copy(lib, library.origin_path_for(lib["path"]))
        self.assertEqual(len(self.names()), 3, "nothing is left of half a copy")

    def test_only_what_the_tool_made_is_put_away(self):
        path = self.put("Lib.materialsbatch-new-0a1b2c3d.xlsx", "ours")
        made = library.checksum(path)
        self.put("Lib.materialsbatch-new-0a1b2c3d.xlsx", "theirs")
        library.remove_own(path, made)
        self.assertTrue(os.path.exists(path))
        self.put("Lib.materialsbatch-new-0a1b2c3d.xlsx", "ours")
        library.remove_own(path, made)
        self.assertFalse(os.path.exists(path))
        library.remove_own(path, made)

    def test_two_runs_do_not_write_at_once(self):
        first, second = library.Lease(self.path("Lib.xlsx")), library.Lease(self.path("Lib.xlsx"))
        with mock.patch.object(library.time, "sleep", lambda seconds: None):
            first.take()
            with self.assertRaises(ValueError) as caught:
                second.take()
            self.assertIn("Someone is writing into Lib.xlsx just now", str(caught.exception))
            first.release()
            self.assertEqual(self.names(), [])
            second.take()
            second.release()

    def test_a_folder_that_takes_nothing(self):
        with mock.patch.object(library, "FileStream", side_effect=ValueError("The network is gone.")):
            with self.assertRaises(ValueError) as caught:
                library.Lease(self.path("Lib.xlsx")).take()
        self.assertEqual(str(caught.exception), "Nothing can be written beside Lib.xlsx (The network is gone).")


class WorkingFileTests(Case):
    def test_the_files_of_the_tool_that_works_with_the_same_libraries(self):
        dest = self.put("Lib.xlsx")
        names = ["Lib.materialsbatch" + "-tmp.xlsx", "Lib.rewrite.materialsbatch" + "-tmp.xlsx", "Lib.materialsbatch" + "-bak.xlsx"]
        for name in names:
            path = self.put(name)
            self.assertTrue(library.is_working_file(path))
            with self.assertRaises(ValueError):
                library.put_away(path)
        self.assertEqual([os.path.basename(path) for path in library.leftover_files(dest)], names)
        self.assertEqual([library.leftover_kind(name) for name in names], ["temp", "temp", "backup"])

    def test_the_tools_own_files_are_recognized(self):
        for name in ("Lib.pending.xlsx", "Lib.pending.2.xlsx", "Lib.materialsbatch-old.xlsm", "Lib.materialsbatch-new.csv", "lib.PENDING.XLSX", "Lib.materialsbatch-new-0a1b2c3d.xlsx"):
            self.assertTrue(library.is_working_file(self.path(name)), name)
        for name in ("Lib.xlsx", "pending list.xlsx", "Lib.csv", "Lib.materialsbatch.json"):
            self.assertFalse(library.is_working_file(self.path(name)), name)
        self.assertTrue(library.same_path(self.path("a.xlsx"), os.path.join(str(self.folder), ".", "a.xlsx")))

    def test_the_files_left_beside_this_library(self):
        dest = self.put("Lib.xlsx")
        self.assertEqual(library.leftover_files(dest), [])
        for name in ("Lib.pending.xlsx", "Lib.materialsbatch-old.xlsx", "Lib.materialsbatch-new.xlsx", "Lib.materialsbatch-second.xlsx",
                     "Lib.materialsbatch-origin.xlsx", "Lib.conflict.2.xlsx", "Other.pending.xlsx", "Lib.2.pending.xlsx", "Lib.pending.old.xlsx", "Lib.pending.2.xlsm"):
            self.put(name)
        found = [os.path.basename(path) for path in library.leftover_files(dest)]
        self.assertEqual(found, ["Lib.pending.xlsx", "Lib.conflict.2.xlsx", "Lib.materialsbatch-old.xlsx", "Lib.materialsbatch-new.xlsx",
                                 "Lib.materialsbatch-second.xlsx", "Lib.materialsbatch-origin.xlsx"])
        self.assertEqual([library.leftover_kind(name) for name in found], ["pending", "conflict", "backup", "temp", "temp", "temp"])
        dest = self.put("New.xlsx")
        for name in ("New.pending.10.xlsx", "New.pending.9.xlsx", "New.materialsbatch-new-0a1b2c3d.xlsx", "New.materialsbatch-import-0a1b2c3d.xlsx", "New.materialsbatch-new-mine.xlsx"):
            self.put(name)
        found = [os.path.basename(path) for path in library.leftover_files(dest)]
        self.assertEqual(found, ["New.pending.9.xlsx", "New.pending.10.xlsx", "New.materialsbatch-new-0a1b2c3d.xlsx", "New.materialsbatch-import-0a1b2c3d.xlsx"])
        self.assertEqual([library.leftover_kind(name) for name in found], ["pending", "pending", "temp", "import"])


class CopyAndImportTests(Case):
    def test_a_new_file_goes_where_nothing_is_or_where_the_user_said_so(self):
        temp = self.put("New.materialsbatch-new.xlsx", "new")
        dest = self.path("New.xlsx")
        with self.assertRaises(ValueError):
            library.publish(temp, dest, None, "another checksum")
        library.publish(temp, dest, None, library.checksum(temp))
        self.assertEqual((self.names(), self.read("New.xlsx")), (["New.xlsx"], "new"))
        there = library.fingerprint(dest)
        self.put("New.materialsbatch-new.xlsx", "newer")
        made = library.checksum(temp)
        with self.assertRaises(ValueError):
            library.publish(temp, dest, None, made)
        self.put("New.xlsx", "somebody's")
        with self.assertRaises(ValueError) as caught:
            library.publish(temp, dest, there, made)
        self.assertIn("Somebody has just saved New.xlsx", str(caught.exception))
        self.assertEqual((self.read("New.xlsx"), self.read("New.materialsbatch-new.xlsx")), ("somebody's", "newer"))
        library.publish(temp, dest, library.fingerprint(dest), made)
        self.assertEqual((self.names(), self.read("New.xlsx")), (["New.xlsx"], "newer"))

    def test_a_new_file_that_a_scanner_holds_for_a_moment(self):
        temp, real, calls = self.put("New.materialsbatch-new.xlsx", "new"), File.Move, []

        def flaky(*args):
            calls.append(1)
            if len(calls) < 3:
                sharing()
            real(*args)
        with mock.patch.object(File, "Move", flaky), mock.patch.object(library.time, "sleep", lambda seconds: None):
            library.place_new(temp, self.path("New.xlsx"))
        self.assertEqual((len(calls), self.names()), (3, ["New.xlsx"]))

    def captured(self, origin, **kwargs):
        seen = {}
        with mock.patch.object(excel, "_write_new_xlsx", lambda grid, temp, session, **more: seen.update(more, grid=grid)):
            excel.import_table(library.import_grid(origin), self.path("New.xlsx"), None, kwargs.get("lists"), {"mode": "new"})
        return seen

    def test_import_keeps_title_rows_and_dresses_from_the_header(self):
        seen = self.captured(self.put("Lib.csv", 'Project Hotel,,,,\n,,,,\nMark,Name,Graphics,Surface FG Pattern,Surface FG Color\n'
                                                 'XX-TL-03,Tile,Custom,Sand [Drafting],"10,20,30"\n'), lists=library.pattern_lists({}))
        self.assertEqual((seen["header_row"], seen["grid"][0][0], seen["grid"][2][0], seen["metadata"], seen["snapshot"]),
                         (3, "Project Hotel", "Mark", {"mode": "new"}, None))
        self.assertEqual(seen["grid"][2][5:7], ["Graphics", "Surface FG Pattern"], "three of the columns are the user's own, and the tool's come after them")
        spec = excel._new_library_spec(seen["grid"], seen["lists"], seen["header_row"])
        self.assertEqual((spec["freeze_row"], len(spec["validations"])), (3, 12))

    def test_import_keeps_every_cell_as_written(self):
        seen = self.captured(self.put("Lib.csv", "Mark,Name,Notes,Extra\nXX-TL-03,Tile,  padded  ,\nXX-TL-04,Stone\n"))
        self.assertEqual([line[:4] for line in seen["grid"]], [["Mark", "Name", "Notes", "Extra"], ["XX-TL-03", "Tile", "  padded  ", ""], ["XX-TL-04", "Stone", "", ""]])
        self.assertEqual((seen["grid"][0][4:], set(seen["grid"][1][4:])), (["Graphics"] + HEADERS, {""}))

    def test_import_of_a_workbook_brings_its_own_data_along(self):
        origin = write_xlsx(self.folder / "Plain.xlsx", [
            ("Materials", [["Title"], ["Mark", "Name"], ["XX-TL-03", "Tile"]], ""),
            (library.METADATA_SHEET, [["Materials Batch library data. Managed by the tool; do not edit."], ["mode", "custom"], ["Mark"] + HEADERS, ["XX-TL-03"] + [""] * FIELDS], "veryHidden")])
        self.put("Plain.pending.xlsx")      # only a CSV's working files stop an import
        seen = self.captured(origin)
        self.assertEqual(([line[:2] for line in seen["grid"]], seen["header_row"], seen["grid"][1][2]), ([["Title", ""], ["Mark", "Name"], ["XX-TL-03", "Tile"]], 2, "Graphics"))
        self.assertEqual((seen["metadata"], list(seen["snapshot"])), ({"mode": "custom"}, ["XX-TL-03"]))


class Com:
    """A COM object of the stand-in Excel: each one that is handed out has to be released."""

    def __init__(self, app, **values):
        self.__dict__.update(values, app=app)
        app.handed.append(self)


class Range(Com):
    NumberFormat = "General"

    @property
    def Interior(self):
        return Range(self.app, sheet=self.sheet, address=self.address + " fill")

    @property
    def Font(self):
        return Range(self.app, sheet=self.sheet, address=self.address + " font")

    @property
    def Validation(self):
        return Validation(self.app)

    Comment = None

    def AddComment(self, text):
        return Com(self.app)

    def __setattr__(self, name, value):
        super().__setattr__(name, value)
        if name in ("Value2", "NumberFormat", "Color", "Bold"):
            self.app.events.append((name, self.sheet, self.address, value))


class Validation(Com):
    def Delete(self):
        pass

    def Add(self, *args):
        pass


class Sheet(Com):
    def __setattr__(self, name, value):
        if name == "Name":
            self.book[self.index] = value
        else:
            super().__setattr__(name, value)

    @property
    def Name(self):
        return self.book[self.index]

    def Range(self, address):
        return Range(self.app, sheet=self.Name, address=address)

    @property
    def UsedRange(self):
        return Com(self.app, Row=1, Rows=Com(self.app, Count=2))

    @property
    def Cells(self):
        return Com(self.app, Clear=lambda: None)

    def Activate(self):
        pass


class Sheets(Com):
    @property
    def Count(self):
        return len(self.names)

    def Item(self, which):
        return Sheet(self.app, book=self.names, index=which - 1 if isinstance(which, int) else self.names.index(which))

    def Add(self, before, after):
        self.names.append("Sheet{}".format(len(self.names) + 1))
        return self.Item(len(self.names))


class Book(Com):
    @property
    def Worksheets(self):
        return Sheets(self.app, names=self.names)

    @property
    def Windows(self):
        window = Com(self.app, FreezePanes=False, SplitRow=0, SplitColumn=0)
        return Com(self.app, Item=lambda index: window)

    @property
    def Names(self):
        return Com(self.app, Add=lambda name, where: Com(self.app))

    def SaveCopyAs(self, path):
        self.save("SaveCopyAs", path)

    def SaveAs(self, path, file_format):
        self.save("SaveAs", path)

    def save(self, how, path):
        self.app.events.append((how, os.path.basename(path)))
        Path(path).write_bytes(b"made by Excel")

    def Close(self, save_changes):
        self.app.events.append(("Close", save_changes))
        if self.app.stuck:
            raise IOError("close refused")


class Books(Com):
    @property
    def Count(self):
        if self.app.busy:
            raise RuntimeError("RPC_E_CALL_REJECTED")
        return len(self.app.open_books)

    def Item(self, index):
        return Com(self.app, FullName=self.app.open_books[index - 1])

    def Open(self, path, links, read_only):
        self.app.events.append(("Open", os.path.basename(path), links, read_only))
        return Book(self.app, names=["Materials"])

    def Add(self):
        return Book(self.app, names=["Sheet1"])


class App:
    """Excel.Application: it records what it is told, in order."""

    Hwnd = 1

    def __init__(self, open_books=(), stuck=False, busy=False, refuses=()):
        self.__dict__.update(events=[], handed=[], open_books=list(open_books), stuck=stuck, busy=busy, refuses=refuses, Visible=False)

    def __setattr__(self, name, value):
        if name in self.refuses:
            raise RuntimeError("RPC_E_CALL_REJECTED")
        super().__setattr__(name, value)
        self.events.append(("set", name, value))

    @property
    def Workbooks(self):
        return Books(self)

    def Quit(self):
        self.events.append(("Quit",))


class Process:
    Id, HasExited = 4242, True

    def __init__(self, events):
        self.events = events

    def WaitForExit(self, wait_ms):
        self.events.append(("wait", wait_ms))
        return True

    def Dispose(self):
        self.events.append(("Dispose",))


class ExcelCase(Case):
    def setUp(self):
        super().setUp()
        self.jobs = []
        patches = [
            mock.patch.object(excel, "_excel_process", lambda app: (app.events.append(("process",)) or Process(app.events), "")),
            mock.patch.object(excel, "_bind_to_job", lambda process: (process.events.append(("bind",)) or "JOB", "")),
            mock.patch.object(excel, "_close_job", lambda job: self.jobs.append(("closed", job)) or ""),
            mock.patch.object(excel, "_release_job", lambda job: self.jobs.append(("released", job)) or ""),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def started(self, **kwargs):
        Excel.app = app = App(**kwargs)
        session = excel.ExcelSession()
        session.app()
        del app.events[:]
        return session, app


class SessionTests(ExcelCase):
    def test_the_order_of_a_sessions_life(self):
        Excel.app = app = App()
        session = excel.ExcelSession()
        self.assertIs(session.app(), app)
        self.assertEqual(app.events, [("process",), ("bind",), ("set", "Visible", False), ("set", "DisplayAlerts", False),
                                      ("set", "ScreenUpdating", False), ("set", "AutomationSecurity", 3), ("set", "EnableEvents", False)])
        self.assertIs(session.app(), app)       # one Excel for the whole session
        del app.events[:]
        self.assertEqual(session.close(), "exited")
        self.assertEqual(app.events, [("Quit",), ("wait", 10000), ("Dispose",)])
        self.assertEqual((Marshal.released, self.jobs, session.exit_path, session.closed), ([app], [("closed", "JOB")], "exited", True))
        with self.assertRaises(RuntimeError) as raised:
            session.app()
        self.assertEqual(str(raised.exception), "ExcelSession is closed; start a new session.")
        never = excel.ExcelSession()
        never.close()
        with self.assertRaises(RuntimeError):
            never.app()

    def test_a_computer_without_excel_says_so_in_one_sentence(self):
        session = excel.ExcelSession()
        with self.assertRaises(excel.ExcelUnavailable) as raised:
            session.app()
        self.assertEqual(str(raised.exception), "Saving the library needs Excel on this computer.")
        self.assertTrue(session.exit_path.startswith("not started: RuntimeError: Excel.Application is not registered"), session.exit_path)
        self.assertTrue(session.closed and self.logged)

    def test_an_excel_that_cannot_be_watched_quits_before_it_does_anything(self):
        Excel.app = app = App()
        with mock.patch.object(excel, "_excel_process", lambda app: (None, "failed: pid lookup: no")):
            with self.assertRaises(RuntimeError) as raised:
                excel.ExcelSession().app()
        self.assertEqual((app.events, Marshal.released), ([("Quit",)], [app]))
        self.assertNotIn("pid lookup", str(raised.exception))
        self.assertTrue(any("pid lookup" in line for line in self.logged))

    def test_settings_that_fail_end_the_excel(self):
        Excel.app = app = App(refuses=("ScreenUpdating",))
        session = excel.ExcelSession()
        with self.assertRaises(RuntimeError) as raised:
            session.app()
        self.assertEqual(str(raised.exception), "RPC_E_CALL_REJECTED")
        self.assertIn(("Quit",), app.events)
        self.assertTrue(session.closed)

    def test_open_workbooks_and_hand_over(self):
        self.assertEqual(excel.ExcelSession().foreign_workbooks(), [])
        session, app = self.started(open_books=["C:/x/Budget.xlsx"])
        self.assertEqual(session.foreign_workbooks(), ["C:/x/Budget.xlsx"])
        path = session.hand_over()
        self.assertEqual(path, "handed over pid 4242")
        self.assertEqual([event for event in app.events if event[0] != "Dispose"], [
            ("set", "Visible", True), ("set", "UserControl", True), ("set", "ScreenUpdating", True), ("set", "EnableEvents", True),
            ("set", "DisplayAlerts", True), ("set", "AutomationSecurity", 2)])
        self.assertEqual((self.jobs, session.closed), ([("released", "JOB")], True))

    def test_hand_over_without_reveal_stays_hidden(self):
        session, app = self.started()
        session.hand_over(reveal=False)
        self.assertEqual((app.Visible, self.jobs), (False, [("released", "JOB")]))

    def test_a_setting_that_fails_in_hand_over_does_not_stop_the_others(self):
        session, app = self.started(open_books=["C:/x/Budget.xlsx"])
        app.__dict__["refuses"] = ("ScreenUpdating",)
        path = session.hand_over()
        self.assertEqual((app.Visible, app.EnableEvents, app.DisplayAlerts, self.jobs), (True, True, True, [("released", "JOB")]))
        self.assertIn("hand over ScreenUpdating: RuntimeError: RPC_E_CALL_REJECTED", path)

    def test_ending_a_session(self):
        self.assertEqual(excel.end_session(None)["action"], "none")
        self.assertEqual(excel.end_session(excel.ExcelSession())["action"], "none")
        session, app = self.started()
        self.assertEqual(excel.end_session(session)["action"], "closed")
        self.assertIn(("Quit",), app.events)
        session, app = self.started(open_books=["C:/x/Budget.xlsx"])
        outcome = excel.end_session(session)
        self.assertEqual(outcome, {"action": "handed_over", "detail": session.exit_path, "workbooks": ["C:/x/Budget.xlsx"]})
        self.assertNotIn(("Quit",), app.events)
        session, app = self.started(busy=True)
        outcome = excel.end_session(session)
        self.assertEqual((outcome["action"], outcome["workbooks"]), ("handed_over", ["(could not list workbooks: RPC_E_CALL_REJECTED)"]))
        self.assertNotIn(("Quit",), app.events)

    def test_the_late_binding_uses_plain_attributes_for_a_stand_in(self):
        calls = []
        plain = types.SimpleNamespace(Visible=False, Range=lambda address: "range " + address, Add=lambda *args: calls.append(args) or "added")
        self.assertEqual((excel._com_get(plain, "Visible"), excel._com_get(plain, "Range", "A1")), (False, "range A1"))
        excel._com_set(plain, "Visible", True)
        self.assertEqual((plain.Visible, excel._com_call(plain, "Add"), excel._com_call(plain, "Add", 1, "x")), (True, "added", "added"))
        self.assertEqual(calls, [(), (1, "x")])
        with self.assertRaises(TypeError):
            excel._com_set(plain, "Value", "x", 10)


class WriteTests(ExcelCase):
    def assert_released(self, app):
        self.assertEqual([each for each in app.handed if each not in Marshal.released], [])

    def library_and_plan(self):
        lib = self.lib("Mark,Name\nXX-TL-03,Tile\nXX-TL-04,Stone\n")
        plan = library.plan_writes(lib, {"XX-TL-03": ("Standard", TILE_VALUES)}, {"XX-TL-04": "1/2"})
        return lib, dict(plan, lists=library.pattern_lists({}))

    def write(self, lib, plan, session, metadata=None):
        excel.write_version(lib, plan, metadata or {}, self.path("Lib.materialsbatch-origin.xlsx"), self.path("Lib.materialsbatch-new.xlsx"), session)

    def test_a_write_fills_a_copy_and_releases_everything(self):
        lib, plan = self.library_and_plan()
        session, app = self.started()
        self.write(lib, plan, session, {"mode": "custom"})
        self.assertEqual(app.events[0], ("Open", "Lib.materialsbatch-origin.xlsx", 0, True), "never the library itself")
        self.assertEqual(app.events[-2:], [("SaveCopyAs", "Lib.materialsbatch-new.xlsx"), ("Close", False)])
        written = {(sheet, address): value for kind, sheet, address, value in (e for e in app.events if len(e) == 4) if kind == "Value2"}
        self.assertEqual(written[("Materials", "C1")], "Graphics")
        # Text in a user's column that isn't formatted Text gets Excel's quote prefix, or 1/2 becomes a date.
        self.assertEqual(written[("Materials", "B3:B3")], {(0, 0): "'1/2"})
        self.assertEqual(written[("Materials", "D2:D2")], {(0, 0): '4" Tile [Model]'})
        self.assertIn((library.METADATA_SHEET, "A1:L{}".format(len(excel._metadata_grid({"mode": "custom"}, plan["snapshot"])))), written)
        self.assertEqual(session.dress_problems, [])
        self.assertFalse(session.closed)
        self.assert_released(app)

    def test_a_refused_formatting_step_costs_only_that_step(self):
        lib, plan = self.library_and_plan()
        session, app = self.started()
        with mock.patch.object(Validation, "Add", side_effect=RuntimeError("The sheet is protected.\nDetail")):
            self.write(lib, plan, session)
        self.assertTrue(all(problem.endswith(": The sheet is protected.") for problem in session.dress_problems))
        self.assertTrue(session.dress_problems and session.dress_problems[0].startswith("dropdown C2:"), session.dress_problems)
        self.assertEqual(app.events[-2], ("SaveCopyAs", "Lib.materialsbatch-new.xlsx"))
        self.assert_released(app)

    def test_a_new_library(self):
        session, app = self.started()
        dest = self.path("New.xlsx")
        excel.write_new_library([{"mark": "XX-01", "name": "1/2"}], dest, session, None, {"mode": "custom"})
        self.assertEqual(self.names(), ["New.xlsx"])
        written = [e for e in app.events if len(e) == 4]
        self.assertIn(("NumberFormat", "Materials", "A:O", "@"), written)
        grid = next(value for kind, sheet, address, value in written if (kind, sheet, address) == ("Value2", "Materials", "A1:O2"))
        self.assertEqual([grid[0, column] for column in range(15)], ["Mark", "Name", "Comments", "Graphics"] + HEADERS)
        self.assertEqual([grid[1, column] for column in range(4)], ["XX-01", "1/2", "", ""])
        self.assertIn(("Bold", "Materials", "A1:O1 font", True), written)
        self.assertTrue([1 for kind, sheet, address, value in written if (kind, sheet) == ("Value2", library.METADATA_SHEET)], "so that it is a library")
        self.assert_released(app)

    def test_a_workbook_that_will_not_close_poisons_the_session(self):
        lib, plan = self.library_and_plan()
        session, app = self.started(stuck=True, open_books=[self.path("Lib.materialsbatch-origin.xlsx")])
        with self.assertRaises(RuntimeError) as raised:
            self.write(lib, plan, session)
        self.assertEqual(str(raised.exception), "Materials Batch could not close Lib.xlsx in its hidden Excel, so it asked that Excel to quit. "
                                            "Nothing was saved.")
        self.assertEqual(session.poisoned, "close workbook: OSError: close refused")
        self.assertEqual(session.exit_path, "exited; close workbook: OSError: close refused")
        self.assertIn(("Quit",), app.events)
        self.assertEqual(self.names(), ["Lib.xlsx"])
        with self.assertRaises(RuntimeError) as again:
            session.app()
        self.assertIn("ExcelSession is closed: close workbook", str(again.exception))

    def test_a_poisoned_session_that_holds_a_users_workbook_is_handed_over(self):
        lib, plan = self.library_and_plan()
        session, app = self.started(stuck=True, open_books=[self.path("Lib.materialsbatch-origin.xlsx"), "C:/x/Budget.xlsx"])
        with self.assertRaises(RuntimeError) as raised:
            self.write(lib, plan, session)
        self.assertIn("so it made that Excel visible instead of quitting it, because it also holds C:/x/Budget.xlsx.", str(raised.exception))
        self.assertNotIn(("Quit",), app.events)
        self.assertEqual((app.Visible, self.jobs), (True, [("released", "JOB")]))
        self.assertEqual(self.names(), ["Lib.xlsx"])

    def test_a_new_library_that_will_not_close_is_abandoned(self):
        for books, ended in ((["C:/x/Budget.xlsx"], "handed over"), ([], "exited")):
            session, app = self.started(stuck=True, open_books=books)
            with self.assertRaises(RuntimeError) as raised:
                excel.write_new_library([{"mark": "XX-01"}], self.path("New.materialsbatch-new.xlsx"), session, None, {})
            self.assertIn("could not close the new library", str(raised.exception))
            self.assertTrue(session.exit_path.startswith(ended), session.exit_path)
            self.assertEqual(self.names(), [])

    def test_a_new_library_that_cannot_be_saved_leaves_nothing(self):
        def half(book, path, file_format):
            Path(path).write_bytes(b"half")
            raise IOError("The disk is full.")
        session, app = self.started()
        with mock.patch.object(Book, "SaveAs", half), self.assertRaises(IOError):
            excel.write_new_library([{"mark": "XX-01"}], self.path("New.materialsbatch-new.xlsx"), session, None, {})
        self.assertEqual((self.names(), session.closed), ([], False))

    def test_a_write_that_fails_leaves_the_session_open(self):
        session, app = self.started()
        with mock.patch.object(excel, "_fill_workbook", side_effect=ValueError("bad sheet")):
            with self.assertRaises(ValueError):
                self.write(self.lib("Mark\nXX-01\n"), {}, session)
        self.assertEqual((session.poisoned, session.closed), (None, False))

    def test_a_collect_that_fails_cannot_skip_closing_a_poisoned_session(self):
        lib, plan = self.library_and_plan()
        session, app = self.started(stuck=True)
        with mock.patch.object(excel, "_collect", side_effect=RuntimeError("gc failed")):
            with self.assertRaises(RuntimeError):
                self.write(lib, plan, session)
        self.assertIn(("Quit",), app.events)
        self.assertIn("collect: RuntimeError: gc failed", session.exit_path)

    def test_a_working_file_that_is_not_of_this_run_is_never_written_over(self):
        lib, plan = self.library_and_plan()
        session, app = self.started()
        other = self.put("Lib.materialsbatch-new.xlsx", "the only new version")
        with self.assertRaises(RuntimeError):
            self.write(lib, plan, session)
        self.put("New.materialsbatch-new.xlsx", "another one")
        with self.assertRaises(RuntimeError):
            excel.write_new_library([], self.path("New.materialsbatch-new.xlsx"), session, None, {})
        self.assertEqual((Path(other).read_bytes(), self.read("New.materialsbatch-new.xlsx"), app.events), (b"the only new version", "another one", []))


if __name__ == "__main__":
    unittest.main()
