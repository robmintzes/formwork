"""Auto Tag's real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

from __future__ import annotations

import atexit
import contextlib
import functools
import importlib
import json
import math
from pathlib import Path
import sys
import tempfile
import types

from formwork_engine.adapters import layout, web_host
from formwork_engine.adapters.auto_tag import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_tags as rt
from tests.support.copy_filters import Window

made: dict[str, Profile] = {}


# -- a project to work on ----------------------------------------------------------------------

def _room_tag(copy):
    rt.TextElement(copy, "Room name", (0, 0.09), 0.125, 1.5, bold=1)
    rt.TextElement(copy, "101", (0, -0.12), 0.09375, 0.6)
    rt.lines(copy, [(-0.22, -0.21), (0.22, -0.21), (0.22, -0.03), (-0.22, -0.03), (-0.22, -0.21)], when=lambda tag: tag.FamilyManager.CurrentType.Name != "Name only")
    rt.CurveElement(copy, rt.Line(rt.inch(-2, 0), rt.inch(2, 0)), category="OST_ReferenceLines")


def _door_tag(copy):
    corners = [(0.2 * math.cos(math.radians(60 * step)), 0.2 * math.sin(math.radians(60 * step))) for step in range(7)]
    rt.FilledRegion(copy, corners[:-1], masks=True)
    rt.TextElement(copy, "101A", (0, 0))


def _pill(copy):
    """What the furniture tag has in it: how wide it is comes from the tag."""
    rt.parameter(copy, "Width", 0.5 / 12)
    rt.parameter(copy, "Rounded", 1, instance=False)

    def side(end):
        return rt.Arc(rt.inch(end * 0.25, 0), 0.11 / 12, 0, math.pi, rt.XYZ(0, -end), rt.XYZ(end))
    for end in (-1, 1):
        rt.CurveElement(copy, side(end))
    rt.lines(copy, [(-0.25, 0.11), (0.25, 0.11)])
    rt.lines(copy, [(-0.25, -0.11), (0.25, -0.11)])


def _furniture_tag(pill):
    def draw(copy):
        rt.TextElement(copy, "CH-01", (0, 0), width=2.0)
        rt.TextElement(copy, "DESCRIPTION", (0, 0.2), 0.0625, 2.0, when=lambda tag: tag.FamilyManager.CurrentType.Name == "Mark and description")
        rt.AnnotationSymbol(copy, pill, "Pill", values={"Width": 0.5 / 12}, type_values={"Rounded": 1})
    return draw


def _light_tag(copy):
    rt.CurveElement(copy, rt.Arc(rt.XYZ(), 0.14 / 12, 0, 2 * math.pi, rt.XYZ(1), rt.XYZ(0, 1)))
    rt.TextElement(copy, "L1", (0, 0), 0.078125)


def _box_tag(words, wide):
    def draw(copy):
        rt.lines(copy, [(-wide, -0.1), (wide, -0.1), (wide, 0.1), (-wide, 0.1), (-wide, -0.1)])
        rt.TextElement(copy, words, (0, 0))
    return draw


def tag_types(doc):
    """The tags of the project. Casework has none."""
    pill = rt.TagFamily(doc, "Pill", _pill, types=[])
    # What the labels of a room tag cover: the letters, which are less high than their line.
    name = [(-0.3375, 0.0275), (0.3375, 0.0275), (0.3375, 0.1525), (-0.3375, 0.1525), (0.085, -0.167), (-0.085, -0.167)]
    # The pill, with a real description above it, which is longer than the sample.
    around = [(end * (0.25 + 0.11 * math.cos(math.radians(step))), 0.11 * math.sin(math.radians(step))) for end in (-1, 1) for step in range(-90, 91, 5)]
    described = around + [(-0.45, 0.15), (0.45, 0.15), (0.45, 0.25), (-0.45, 0.25)]
    room, door = rt.TagFamily(doc, "Room Tag", _room_tag), rt.TagFamily(doc, "Door Tag", _door_tag, types=[])
    furniture, light = rt.TagFamily(doc, "Furniture Tag", _furniture_tag(pill)), rt.TagFamily(doc, "Lighting Fixture Tag", _light_tag)
    return types.SimpleNamespace(
        room=rt.TagType(doc, "OST_RoomTags", room, "Name and number", usual=True, outline=name + [(-0.22, -0.21), (0.22, -0.21)]),
        room_name=rt.TagType(doc, "OST_RoomTags", room, "Name only", outline=name),
        area=rt.TagType(doc, "OST_AreaTags", rt.TagFamily(doc, "Area Tag", _box_tag("150 SF", 0.3)), "Area", (-0.3, -0.1, 0.3, 0.1), usual=True),
        door=rt.TagType(doc, "OST_DoorTags", door, "Door Tag", usual=True, outline=[(0.2 * math.cos(math.radians(60 * step)), 0.2 * math.sin(math.radians(60 * step))) for step in range(6)]),
        furniture=rt.TagType(doc, "OST_FurnitureTags", furniture, "Mark", usual=True, outline=around),
        described=rt.TagType(doc, "OST_FurnitureTags", furniture, "Mark and description", outline=described),
        light=rt.TagType(doc, "OST_LightingFixtureTags", light, "Type mark", (-0.14, -0.14, 0.14, 0.14), usual=True),
        column=rt.TagType(doc, "OST_StructuralColumnTags", rt.TagFamily(doc, "Column Tag", _box_tag("W10x33", 0.32)), "Type", (-0.32, -0.1, 0.32, 0.1), usual=True),
        wall=rt.TagType(doc, "OST_WallTags", rt.TagFamily(doc, "Wall Tag", _box_tag("W1", 0.15)), "Type mark", (-0.15, -0.1, 0.15, 0.1), usual=True),
        any=rt.TagType(doc, "OST_MultiCategoryTags", rt.TagFamily(doc, "Multi-Category Tag", _box_tag("Mark", 0.2)), "Mark"))


def project(workshared=False, metric=False):
    """A small library building: two floors, a ceiling plan, an area plan, a section, three sheets, and a linked model with the structure."""
    doc = rt.Document("Harbor Library", "millimeters" if metric else "feetFractionalInches")
    doc.IsWorkshared, doc.view_texts = workshared, [("View category", True), ("Door note", False), ("Never used", True)]
    doc.kinds = kinds = tag_types(doc)
    plan_type, working = rt.ElementType(doc, "Floor Plan"), rt.ElementType(doc, "Working Plan")

    def thing(category, name, x, y, wide, deep, height=3.0):
        return rt.Thing(doc, category, name, (x - wide / 2, y - deep / 2, x + wide / 2, y + deep / 2), height)
    # The lobby is an L, and the middle of the box around it is in the office next door.
    lobby = rt.Room(doc, "Lobby", [(0, 0), (40, 0), (40, 12), (12, 12), (12, 34), (0, 34)], (6, 8))
    offices = [rt.Room(doc, f"Office {n}", [(x, 13), (x + 13, 13), (x + 13, 34), (x, 34)], (x + 6, 20)) for n, x in ((101, 13), (102, 27))]
    doors = [thing("OST_Doors", f"Door {n}", x, 12.5, 3, 0.5, 7) for n, x in ((101, 18), (102, 32))] + [thing("OST_Doors", "Entrance", 6, 0, 6, 0.5, 7)]
    desks = [thing("OST_Furniture", f"Desk {n}", x, 28, 5, 2.5) for n, x in ((1, 19), (2, 33))]
    chairs = [thing("OST_Furniture", f"Chair {n}", x, y, 2, 2) for n, (x, y) in enumerate(((19, 25), (33, 25), (4, 20), (4, 24), (4, 28), (8, 28)), 1)]
    counter = thing("OST_Casework", "Reception counter", 24, 6, 8, 2.5)
    walls = [thing("OST_Walls", f"Wall {n}", *box, 9) for n, box in enumerate(((26, 12.5, 28, 0.5), (12.5, 23, 0.5, 22), (26.5, 23, 0.5, 22)), 1)]
    lights = [thing("OST_LightingFixtures", f"Downlight {n}", x, y, 0.5, 0.5) for n, (x, y) in enumerate(((6, 6), (16, 6), (26, 6), (36, 6), (19, 24), (33, 24)), 1)]
    first = [lobby, *offices, *doors, *desks, *chairs, counter, *walls]
    second = [rt.Room(doc, "Reading room", [(0, 0), (40, 0), (40, 34), (0, 34)], (20, 17))] + [thing("OST_Furniture", f"Table {n}", x, 17, 8, 3.5) for n, x in ((1, 10), (2, 30))]
    areas = [rt.Area(doc, "Gross area", [(0, 0), (40, 0), (40, 34), (0, 34)], (20, 17))]

    structure = rt.Document("Structure")
    structure.columns = [rt.Thing(structure, "OST_StructuralColumns", f"Column {n}", (x - 0.5, -0.5, x + 0.5, 0.5), 12) for n, x in enumerate((0, 20, 40), 1)]
    structure.plan = rt.ViewPlan(structure, "Framing plan")
    structure.kind = rt.TagType(structure, "OST_StructuralColumnTags", rt.TagFamily(structure, "Column Tag"), "Type", usual=True)
    rt.tagged(structure.plan, structure.columns[0], structure.kind)
    link = rt.RevitLinkInstance(doc, structure, rt.Transform(rt.XYZ(0, 34)))

    texts = {"of_type": plan_type, "View_category": "Documentation"}
    level_1 = rt.ViewPlan(doc, "Level 1", shows=first + [link], **texts)
    north = rt.ViewPlan(doc, "Level 1 - North", shows=[*offices, *doors[:2], *desks, *chairs[:2], link], crop=[[(12, 12), (41, 12), (41, 35), (12, 35)]], primary=level_1, **texts)
    furniture = rt.ViewPlan(doc, "Level 1 - Furniture", scale=96, shows=[*desks, *chairs, counter, link], **texts)
    level_2 = rt.ViewPlan(doc, "Level 2", shows=second + [link], **texts)
    ceiling = rt.ViewPlan(doc, "Level 1 - Ceiling", "CeilingPlan", shows=[lobby, *offices, *lights], **texts)
    gross = rt.ViewPlan(doc, "Gross areas", "AreaPlan", scale=96, shows=areas, of_type=working, View_category="Study")
    rt.ViewPlan(doc, "Level 1 - Working", shows=first, of_type=working)
    rt.ViewPlan(doc, "Plan template", template=True)
    section = rt.OtherView(doc, "Section A", "Section", shows=first)
    link.ways = {"Level 2": rt.way("ByLinkView", structure.plan), "Level 1 - Furniture": rt.way("Custom", structure.plan)}
    doc.sheets = [rt.ViewSheet(doc, "A-101", "First floor", [level_1, section]), rt.ViewSheet(doc, "A-102", "Second floor and furniture", [level_2, furniture]),
                  rt.ViewSheet(doc, "A-201", "Ceilings", [ceiling])]
    # Somebody has tagged one office, one desk and a chair by hand.
    rt.tagged(level_1, offices[0], kinds.room)
    rt.tagged(level_1, desks[0], kinds.furniture, rt.XYZ(23, 28))
    rt.tagged(level_1, chairs[2], kinds.any, rt.XYZ(4, 17.5))
    doc.first, doc.second, doc.lobby, doc.offices, doc.doors, doc.desks, doc.chairs, doc.link, doc.structure = first, second, lobby, offices, doors, desks, chairs, link, structure
    doc.level_1, doc.north, doc.furniture, doc.level_2, doc.ceiling, doc.gross, doc.section = level_1, north, furniture, level_2, ceiling, gross, section
    doc.ActiveView = level_1
    return doc


def tower(doc, floors=60):
    """Many plans on sheets, each with a dozen chairs."""
    plans = []
    for floor in range(3, floors + 3):
        chairs = [rt.Thing(doc, "OST_Furniture", f"Chair {floor}-{n}", (n % 4 * 5, n // 4 * 5, n % 4 * 5 + 2, n // 4 * 5 + 2)) for n in range(12)]
        plans.append(rt.ViewPlan(doc, f"Level {floor}", scale=96, shows=chairs))
        rt.ViewSheet(doc, f"A-{floor + 100}", f"Floor {floor}", plans[-1:])
    return plans


# -- the tool ----------------------------------------------------------------------------------

@functools.lru_cache(maxsize=None)
def python_folder(name: str) -> str:
    """A folder with the generated Python of this profile's web kit and of the tool. One for all tests, so that Python compiles it only once."""
    profile = made[name]
    library = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(profile) + "/"
    kept = tempfile.TemporaryDirectory(prefix="formwork-tags-python-")
    atexit.register(kept.cleanup)
    for file in web_host.render(profile).files + render_tool(profile, TOOL).files:
        for prefix in (library, folder):
            if file.path.startswith(prefix) and file.path.endswith(".py"):
                target = Path(kept.name, file.path[len(prefix):].replace("script.py", "tags_script.py"))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(file.content)
    return kept.name


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None, **revit):
    """The generated ``script.py`` as a module, with its own modules and the real bridge. ``revit`` says which version it is, as
    revit_tags.modules takes it. ``script.said`` is what went to the log."""
    technical = profile.config.technical
    package, prefix = layout.web_host_package(technical), technical.namespace + "_tags"
    host, threading = types.ModuleType(package + ".host"), types.ModuleType("System.Windows.Threading")
    host.WebToolWindow, host.WebView2HostError = Window, type("WebView2HostError", (Exception,), {})
    threading.DispatcherPriority = types.SimpleNamespace(Background="Background")
    stubs = {**rt.modules(doc, alerts, **revit), package + ".host": host, "System.Windows": types.ModuleType("System.Windows"), "System.Windows.Threading": threading}
    stubs["System"].Action = lambda callback: callback
    selection = rt.revit_marks.Selection()
    stubs["pyrevit.revit"].uidoc = types.SimpleNamespace(Document=doc, ActiveView=doc.ActiveView, Selection=selection, RefreshActiveView=lambda: None)
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-tags-") as directory:
        made[technical.namespace] = profile
        python = python_folder(technical.namespace)
        for name in list(sys.modules):
            if name.split(".")[0] == package or name.startswith((prefix, "tags_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, python)
        try:
            script = importlib.import_module("tags_script")
            script.said = []
            for name, module in list(sys.modules.items()):
                if (name.split(".")[0] == package or name.startswith((prefix, "tags_script"))) and hasattr(module, "log") and callable(module.log):
                    module.log = lambda text, *args: script.said.append(text.format(*args))
            script.remembered.FOLDER = str(Path(directory, "remembered"))
            script.uidoc = stubs["pyrevit.revit"].uidoc
            yield script
        finally:
            sys.path.remove(python)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


class PreviewHost:
    """The tool behind the browser preview. ``?sheet`` starts on a sheet, ``?section`` on a view that can't be tagged, ``?metric`` is in millimeters,
    ``?old`` a Revit that can't tell what a link shows, ``?tower`` has sixty more floors on sheets, ``?shared`` is a workshared project in which somebody is
    editing Level 2, ``?refuses`` a Revit that refuses some tags and takes one view back, and ``?broken`` has a tag family that can't be read. Each step is a view."""

    def __init__(self, profile: Profile, query: str = ""):
        self.doc = doc = project(workshared=query == "shared", metric=query == "metric")
        if query == "tower":
            tower(doc)
        if query == "sheet":
            doc.ActiveView = doc.sheets[1]
        if query == "section":
            doc.ActiveView = doc.section
        if query == "shared":
            doc.others[doc.level_2.Id.Value] = "ana.reyes"
        if query == "refuses":
            doc.untaggable.update([doc.desks[1].Id.Value, doc.doors[2].Id.Value])
            doc.failures = [("Auto Tag: Level 2", ("Error", "The tags of this view can't be made now."))]
        if query == "broken":
            doc.open_family = "Furniture Tag"
        self._loaded = loaded(profile, doc, links=query != "old", columns=query != "old")
        self.script = script = self._loaded.__enter__()
        self.window = script.AutoTagWindow(script.uidoc)
        self.bridge = importlib.import_module(layout.web_host_package(profile.config.technical) + ".bridge").Bridge(self.window)

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def _take(self) -> list[dict]:
        sent, self.window.sent = self.window.sent, []
        return sent

    def message(self, text: str) -> list[dict]:
        answer = json.loads(self.bridge.dispatch_json(text))
        self.doc.ActiveView = self.script.uidoc.ActiveView
        return [answer, *self._take()]

    def step(self) -> list[dict]:
        if self.window.queue:
            self.window.queue.pop(0)()
        return self._take()
