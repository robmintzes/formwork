"""Materials Batch's real Python, loaded over the stand-in Revit and a stand-in Excel: for tests and for the browser preview."""

from __future__ import annotations

import atexit
import contextlib
import functools
import importlib
import json
from pathlib import Path
import sys
import tempfile
import types

from formwork_engine.adapters import layout, web_host
from formwork_engine.adapters.materials_batch import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_materials, workbooks
from tests.support.inplace_to_loadable import Window

made: dict[str, Profile] = {}

COLUMNS = ("Graphics", "Surface FG Pattern", "Surface FG Color", "Surface BG Pattern", "Surface BG Color", "Cut FG Pattern", "Cut FG Color",
           "Cut BG Pattern", "Cut BG Color", "Shading Color", "Shading Uses Render Appearance", "Transparency")


def look(surface="", surface_color="", cut="", cut_color="", shading="", render="No", transparency="0", marker="Custom"):
    """The tool's columns of a row with graphics of its own."""
    return [marker, surface, surface_color, "", "", cut, cut_color, "", "", shading, render, transparency]


PLAIN = ["Standard"] + [""] * 11


# A library that goes with revit_materials.project.
ROWS = [
    ["Mark", "Name", "Comments", "Supplier", *COLUMNS],
    ["WD-01", "Oak, white", "Rift cut", "Any", *look(surface="Wood grain [Model]", surface_color="0,0,0", shading="205,172,125")],              # as it is
    ["WD-02", "Walnut, oiled", "", "Any", *look(surface="Wood grain [Model]", surface_color="0,0,0", shading="96,66,48")],                       # another name and color
    ["CP-01", "Carpet tile", "", "", *look(cut="Concrete", cut_color="60,60,60", shading="88,96,110")],                                           # another pattern
    ["ST-01", "Limestone, honed", "", "", *PLAIN],                                                                          # its Mark was cleared in Revit
    ["TL-01", "Porcelain tile", "12 x 24, stacked", "", *look(surface="Tile 12x24", surface_color="150,150,150", shading="196,200,202")],        # new
    ["GL-01", "Glass: laminated", "", "", *PLAIN],                                                                                      # a letter that Revit refuses
    ["MT-01", "Zinc", "", "", *look(surface="Zinc seams", surface_color="0,0,0")],                                                                 # a pattern that isn't there
    ["", "Sealant, clear", "", "", *PLAIN],                                                                                             # no Mark
]
NAMING = {"prefix": "_", "separator": "_", "include_mark": "Yes", "include_item_name": "Yes", "item_name_case": "source"}


@functools.lru_cache(maxsize=None)
def python_folder(name: str) -> str:
    """A folder with the generated Python of this profile's web kit and of the tool, and the standards. One for all tests, so that Python
    compiles eight thousand lines only once."""
    profile = made[name]
    library = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(profile) + "/"
    kept = tempfile.TemporaryDirectory(prefix="formwork-materials-python-")
    atexit.register(kept.cleanup)
    for file in web_host.render(profile).files + render_tool(profile, TOOL).files:
        for prefix in (library, folder):
            if file.path.startswith(prefix) and file.path.endswith((".py", ".csv")):
                target = Path(kept.name, file.path[len(prefix):].replace("script.py", "materials_script.py"))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(file.content)
    return kept.name


def save_library(path, rows=None, mode="custom", **more) -> str:
    """A library as the tool leaves one: with its hidden sheet. ``more`` goes in there, too."""
    rows = ROWS if rows is None else rows
    hidden = [["Materials Batch library data. Managed by the tool; do not edit."], ["mode", mode], *[[key, value] for key, value in {**NAMING, **more}.items()], ["Mark", *COLUMNS[1:]]]
    return workbooks.save(path, [("Materials", rows), ("Suppliers", [["Any", "Somewhere"]]), ("_MaterialsBatch", hidden, "veryHidden")])


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None, standards: str | None = None):
    """The generated ``script.py`` as a module, with its own modules and the real bridge. ``script.folder`` is a place for files, and what
    the tool remembers goes there, too. ``standards`` are the firm's, as the text of the CSV."""
    technical = profile.config.technical
    package, prefix = layout.web_host_package(technical), technical.namespace + "_materials"
    host = types.ModuleType(package + ".host")
    host.WebToolWindow, host.WebView2HostError = Window, type("WebView2HostError", (Exception,), {})
    stubs = {**revit_materials.modules(doc, alerts), package + ".host": host}
    stubs["System.IO"] = workbooks.system_io(stubs.get("System.IO"))
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-materials-") as directory:
        made[technical.namespace] = profile
        python = python_folder(technical.namespace)
        for name in list(sys.modules):
            if name.split(".")[0] == package or name.startswith((prefix, "materials_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, python)
        try:
            script = importlib.import_module("materials_script")
            script.said = []
            for name, module in list(sys.modules.items()):
                if (name.split(".")[0] == package or name.startswith((prefix, "materials_script"))) and hasattr(module, "log") and callable(module.log):
                    module.log = lambda text, *args: script.said.append(text.format(*args))
            script.remembered.FOLDER, script.folder = str(Path(directory, "remembered")), Path(directory, "project")
            script.folder.mkdir()
            if standards is not None:
                script.Outside.standards = str(Path(directory, "standards.csv"))
                Path(directory, "standards.csv").write_text(standards, encoding="utf-8")
            script.files, script.held = stubs["System.IO"], stubs["System.IO"].held
            workbooks.stand_in(script.excel, sys.modules[prefix + "_source"], sys.modules[prefix + "_library"])
            script.excel.ExcelSession = workbooks.Session
            yield script
        finally:
            sys.path.remove(python)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


STANDARDS = """FinishCode,SurfaceFgPattern,SurfaceFgColor,SurfaceBgPattern,SurfaceBgColor,CutFgPattern,CutFgColor,CutBgPattern,CutBgColor,ShadingColor,ShadingUseRenderAppearance,ShadingTransparency
WD,Wood grain [Model],"90,70,50",,,Diagonal up [Drafting],"90,70,50",,,"205,172,125",No,0
TL,Tile 12x24 [Model],"150,150,150",,,Sand [Drafting],"120,120,120",,,"230,230,230",No,0
CP,Sand [Drafting],"120,120,120",,,None,,,,"150,155,165",No,0
ST,Concrete [Drafting],"170,165,150",,,Concrete [Drafting],"120,120,120",,,"214,205,186",No,0
"""


def tower(folder):
    """A library with six hundred materials."""
    rows = [ROWS[0]]
    for number in range(1, 601):
        code = ("WD", "TL", "PT", "ST", "CP")[number % 5]
        shade = "{},{},{}".format(number * 7 % 200 + 40, number * 13 % 200 + 40, number * 29 % 200 + 40)
        rows.append([f"{code}-{number:03}", f"Finish {number}", "", "", *look(surface=("Sand", "Tile 12x24", "", "Concrete", "Diagonal up")[number % 5], surface_color="90,90,90", shading=shade)])
    return save_library(Path(folder, "Tower Library.xlsx"), rows)


class PreviewHost:
    """The tool behind the browser preview. It opens the library that the project used last. ``?first`` has none yet, ``?gone`` one that is no
    longer there, ``?custom`` is as without anything, ``?standards`` a firm with standards, ``?shared`` a workshared project in which somebody has a
    material, ``?old`` a Revit that can't say what is unused, ``?locked`` a library that Excel has open until somebody has tried
    three times, ``?tower`` six hundred materials, and ``?refuses`` a Revit that takes no change. The file dialogs give a CSV, a plain
    workbook, an export and a library in turn, and every fifth time nothing. Every third ``apply`` finds that somebody has changed a material
    meanwhile."""

    def __init__(self, profile: Profile, query: str = ""):
        self.doc = doc = revit_materials.project(workshared=query == "shared", old=query == "old")
        self.asked = self.picked = self.tried = 0
        self._loaded = loaded(profile, doc, standards=STANDARDS if query == "standards" else None)
        self.script = script = self._loaded.__enter__()
        folder = script.folder
        doc.PathName = str(folder / "Harbor Library.rvt")
        if query == "tower":
            path = tower(folder)
        else:
            path = save_library(folder / "Harbor Materials.xlsx", mode="standard" if query == "standards" else "custom", last_applied="2026-10-03 14:05")
        (folder / "Finish list.csv").write_text("Mark,Name\nWD-01,\"Oak, white\"\nTL-02,Quarry tile\n,Sealant\n", encoding="utf-8")
        workbooks.save(folder / "Finishes.xlsx", [("Finishes", [["Finishes of the library"], [], ["Mark", "Name", "Comments"], ["PT-01", "Paint, white", ""], ["PT-01", "Paint, gray", ""]])])
        workbooks.save(folder / "Specification export.xlsx", [("Report", [["Control #", "Item Description", "Notes"], ["CP-02", "Broadloom", "Stair"], ["WD-03", "Ash", ""]])])
        self.files = [folder / "Finish list.csv", folder / "Finishes.xlsx", folder / "Specification export.xlsx", Path(path), None]
        if query == "shared":
            doc.others[revit_materials.named(doc, "_CP-01_Carpet tile").Id.Value] = "ana.reyes"
        if query == "refuses":
            doc.failures = [("Materials Batch", ("Error", "The materials can't be changed now."))]
        if query == "locked":
            script.held.add(path)
        script.forms.pick_file, script.forms.save_file = self._pick, self._save
        script.os.startfile = lambda path: None
        self.window = script.MaterialsBatchWindow(doc)
        if query not in ("first", ""):
            self.window.outside.remember({"libraries": [[self.window.outside.key(), str(folder / "Old.xlsx") if query == "gone" else path]]})
        elif query == "":
            self.window.outside.remember({"libraries": [[self.window.outside.key(), path]]})
        self.bridge = importlib.import_module(layout.web_host_package(profile.config.technical) + ".bridge").Bridge(self.window)

    def _pick(self, **asked):
        self.picked += 1
        found = self.files[(self.picked - 1) % len(self.files)]
        return str(found) if found else None

    def _save(self, **asked):
        self.picked += 1
        return str(self.script.folder / "Another name.xlsx") if self.picked % 4 else None

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def message(self, text: str) -> list[dict]:
        method = json.loads(text).get("method")
        if method == "apply":
            self.asked += 1
            if self.asked % 3 == 0:
                there = dict([(each._name, each) for each in self.doc.all()])
                changed = there.get("_PT-07_Paint, sage", self.doc.made[6])
                changed.values["ALL_MODEL_INSTANCE_COMMENTS"] = "Changed meanwhile"
                self.doc.made[1]._Transparency = 40
        if method == "look_again" and self.script.held:
            self.tried += 1
            if self.tried > 3:
                self.script.held.clear()
        return [json.loads(self.bridge.dispatch_json(text))]

    def step(self) -> list[dict]:
        return []
