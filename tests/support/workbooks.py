"""Excel files for tests, and a stand-in for the Excel that writes a material library.

``save`` writes an .xlsx with what a test needs of one: values, in sheets that are hidden or not. ``stand_in`` does with values what
the tool's excel.py has Excel do. Neither knows formulas or formats: those are Excel's, and are tried with the real one in
test_web_host_ironpython.py.
"""

from __future__ import annotations

import errno
import io
from pathlib import Path
import time
import types
from xml.sax.saxutils import escape, quoteattr
import zipfile

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
PACKAGE = "http://schemas.openxmlformats.org/package/2006/"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
KINDS = "application/vnd.openxmlformats-officedocument.spreadsheetml."
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'


def letters(number: int) -> str:
    found = ""
    while number:
        number, rest = divmod(number - 1, 26)
        found = chr(65 + rest) + found
    return found


def _sheet(grid) -> str:
    rows = []
    for number, line in enumerate(grid, start=1):
        cells = "".join(f'<c r="{letters(column)}{number}" t="inlineStr"><is><t xml:space="preserve">{escape(str(value))}</t></is></c>'
                        for column, value in enumerate(line, start=1) if value not in (None, ""))
        rows.append(f'<row r="{number}">{cells}</row>')
    return f'{HEAD}<worksheet xmlns="{MAIN}"><sheetData>{"".join(rows)}</sheetData></worksheet>'


def _links(entries) -> str:
    found = "".join(f'<Relationship Id="rId{number}" Type="{OFFICE}/{kind}" Target="{target}"/>' for number, kind, target in entries)
    return f'{HEAD}<Relationships xmlns="{PACKAGE}relationships">{found}</Relationships>'


def save(path, sheets) -> str:
    """``sheets`` is [(name, [[value]])] or [(name, [[value]], "veryHidden")]."""
    parts = [(number, *sheet, "")[:4] for number, sheet in enumerate(sheets, start=1)]
    kinds = "".join(f'<Override PartName="/xl/worksheets/sheet{number}.xml" ContentType="{KINDS}worksheet+xml"/>' for number, *_ in parts)
    names = "".join(f'<sheet name={quoteattr(name)} sheetId="{number}" r:id="rId{number}"' + (f' state="{state}"/>' if state else "/>")
                    for number, name, _, state in parts)
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", f'{HEAD}<Types xmlns="{PACKAGE}content-types">'
                         f'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                         f'<Default Extension="xml" ContentType="application/xml"/>'
                         f'<Override PartName="/xl/workbook.xml" ContentType="{KINDS}sheet.main+xml"/>{kinds}</Types>')
        archive.writestr("_rels/.rels", _links([(1, "officeDocument", "xl/workbook.xml")]))
        archive.writestr("xl/workbook.xml", f'{HEAD}<workbook xmlns="{MAIN}" xmlns:r="{OFFICE}"><sheets>{names}</sheets></workbook>')
        archive.writestr("xl/_rels/workbook.xml.rels", _links([(number, "worksheet", f"worksheets/sheet{number}.xml") for number, *_ in parts]))
        for number, _, grid, _ in parts:
            archive.writestr(f"xl/worksheets/sheet{number}.xml", _sheet(grid))
    for left in range(20, -1, -1):
        try:
            Path(path).write_bytes(made.getvalue())
            break
        except OSError as error:            # Windows says this while something else, such as a virus scanner, has the old file mapped
            if error.errno != errno.EINVAL or not left:
                raise
            time.sleep(0.1)
    return str(path)


def give_names(path, names) -> None:
    """Give the workbook these names, {name: what it refers to}."""
    with zipfile.ZipFile(path) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    found = "".join(f"<definedName name={quoteattr(name)}>{escape(refers_to)}</definedName>" for name, refers_to in names.items())
    parts["xl/workbook.xml"] = parts["xl/workbook.xml"].replace(b"</sheets>", f"</sheets><definedNames>{found}</definedNames>".encode())
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in parts.items():
            archive.writestr(name, content)


def _put(line, number, value) -> None:
    line.extend([""] * (number - len(line)))
    line[number - 1] = value


def sheets_of(source, path) -> dict[str, list[list[str]]]:
    """The values of every sheet, read with the tool's own source.py."""
    found = {}
    with zipfile.ZipFile(path) as archive:
        strings = source.read_shared_strings(archive)
        for name, part in source.workbook_sheets(archive):
            grid = found[name] = []
            for row in source.read_xlsx_sheet_rows(archive, part, strings):
                grid.extend([] for _ in range(row["row_number"] - len(grid)))
                for column, value in row["values"].items():
                    _put(grid[row["row_number"] - 1], source.column_number(column), value)
    return found


def stand_in(excel, source, library) -> None:
    """Put the values into the files here, where excel.py would have Excel do it. ``excel.fails`` is {number of a write from now on, from 1:
    the error it ends with}, ``excel.writes`` counts them, and ``excel.between`` is called after each new version of a library."""
    excel.fails, excel.writes, excel.between = {}, 0, None

    def count(session):
        session.app()
        excel.writes += 1
        if excel.writes in excel.fails:
            raise excel.fails[excel.writes]

    def write_plan(loaded, plan, metadata, origin, temp, session):
        assert not Path(temp).exists(), "a run writes over nothing"
        count(session)
        sheets = sheets_of(source, origin)
        grid = sheets[loaded["sheet"]]
        for column, label in plan["new_columns"]:
            _put(grid[loaded["header_row_number"] - 1], source.column_number(column), label)
        for (number, column), value in plan["cells"].items():
            _put(grid[number - 1], source.column_number(column), value)
        sheets[library.METADATA_SHEET] = excel._metadata_grid(metadata, plan["snapshot"])
        save(temp, [(name, lines, "veryHidden") if name == library.METADATA_SHEET else (name, lines) for name, lines in sheets.items()])
        if excel.between:
            excel.between()

    def write_grid(grid, temp, session, lists=None, metadata=None, snapshot=None, header_row=1):
        assert not Path(temp).exists(), "an import writes over nothing"
        count(session)
        save(temp, [("Materials", grid), (library.METADATA_SHEET, excel._metadata_grid(metadata or {}, snapshot or {}), "veryHidden")])
    excel.write_version, excel._write_new_xlsx = write_plan, write_grid


class Session:
    """An Excel that only counts as one. ``others`` are files of the user that landed in it."""

    def __init__(self):
        self.closed, self.poisoned, self.dress_problems, self.exit_path = False, None, [], None
        self.others, self._app, self.visible = [], None, False

    def app(self):
        assert not self.closed, "the session is closed"
        self._app = self._app or object()
        return self._app

    def foreign_workbooks(self):
        return list(self.others)

    def hand_over(self, reveal=True):
        self.closed = self.visible = True
        return "handed over"

    def close(self, wait_ms=0):
        self.closed = True
        return "exited"


def system_io(module=None):
    """What library.py uses of System.IO. ``held`` are the files that somebody else has open."""
    module = module or types.ModuleType("System.IO")
    held: set[str] = set()

    def free(path):
        if str(path) in held:
            raise OSError(32, "The process cannot access the file because it is being used by another process.")
        return Path(path)

    class File:
        @staticmethod
        def Delete(path):
            free(path).unlink(missing_ok=True)

        @staticmethod
        def Move(old, new):
            if Path(new).exists():
                raise OSError(183, "Cannot create a file when that file already exists.")
            free(old).rename(new)

        @staticmethod
        def Replace(new, old, backup):
            free(new)
            if not free(old).exists():
                raise OSError(2, "Could not find the file.")
            if backup:
                Path(old).replace(backup)
            Path(new).replace(old)

        @staticmethod
        def Open(path, mode, access, share):
            if not free(path).exists():
                raise OSError(2, "Could not find the file.")
            return types.SimpleNamespace(Close=lambda: None)

        @staticmethod
        def GetAttributes(path):
            return 0

    class FileStream:
        """A file that is there for as long as it is open, and that nobody else can open meanwhile."""

        def __init__(self, path, mode, access, share, size, options):
            free(path)
            self.path = str(path)
            Path(path).touch()
            held.add(self.path)

        def Dispose(self):
            held.discard(self.path)
            Path(self.path).unlink()
    module.File, module.FileStream, module.held = File, FileStream, held
    module.FileOptions = types.SimpleNamespace(DeleteOnClose=0x4000000)
    module.FileAttributes, module.FileMode = types.SimpleNamespace(ReadOnly=1), types.SimpleNamespace(Open=3, OpenOrCreate=4)
    module.FileAccess, module.FileShare = types.SimpleNamespace(ReadWrite=3, Read=1), types.SimpleNamespace(**{"None": 0})
    return module
