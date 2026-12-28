# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that Bulk Crop Adjust uses: views with crops and annotation crops, scope boxes, sheets, grids
and levels, and lengths as text.

It runs the tool's real Python in tests, in the browser preview and on pyRevit's IronPython. It is not evidence about
Revit. What it does the same is what Autodesk documents: a crop box is in its own frame, setting it does nothing while the
crop has another shape, an outline that is offset moves to the right of the way it runs, the offsets of an annotation crop
are on the sheet and at least 1/8 inch, and a new crop reads back only after Regenerate. A plan of any kind is a ViewPlan, a
unique id stays when the id changes, and who has an element is no dependable answer during a transaction. That a scope box keeps
its views' crops from changing, and that a view keeps its crop when it comes off one, is a choice.

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
import math
import re
import types

try:
    from tests.support import revit_curves
except ImportError:         # on IronPython, with this folder on the path
    import revit_curves

Element, ElementId, plain, XYZ, NONE, Line = (
    revit_curves.Element, revit_curves.ElementId, revit_curves.plain, revit_curves.XYZ, revit_curves.NONE, revit_curves.Line)
Refusal, BadArgument = revit_curves.InvalidOperationException, revit_curves.ArgumentException
LEAST = 1.0 / 96


PLANS = "FloorPlan", "CeilingPlan", "EngineeringPlan", "AreaPlan"


class Document(revit_curves.Document):
    """``borrowed`` are the ids of what someone else has, and ``newer`` {id: "UpdatedInCentral" or "DeletedInCentral"}."""
    IsDetached, newer = False, {}

    def add(self, element):
        key = revit_curves.Document.add(self, element)
        element.UniqueId = "7c1c0f5e-6d0b-4a53-9d3e-2f1f0c2b9a11-{0:08x}".format(key.Value)
        return key

    def GetElement(self, key):
        """By its id, or by its unique id."""
        if hasattr(key, "Value"):
            return revit_curves.Document.GetElement(self, key)
        found = [element for element in self.elements.values() if element.UniqueId == key]
        return found[0] if found else None

    def renumber(self, element):
        """What a sync can do: another id for the same element, and for whatever refers to it. Returns the one it had."""
        old, new = element.Id, ElementId(self.last_id + 1)
        self.last_id = new.Value
        self.elements[new.Value] = self.elements.pop(old.Value)
        for each in self.all():
            for name, value in list(each.__dict__.items()):
                if isinstance(value, ElementId) and value == old:
                    each.__dict__[name] = new
                elif isinstance(value, list) and old in value:
                    each.__dict__[name] = [new if key == old else key for key in value]
        return old

    def Regenerate(self):
        revit_curves.Document.Regenerate(self)
        for view in [element for element in self.all() if isinstance(element, View) and element.waiting]:
            view.__dict__.update(view.waiting)
            view.waiting = {}


class BoundingBox(object):
    def __init__(self, frame, box, depth):
        self.Transform = frame
        self.Min, self.Max = XYZ(box[0], box[1], depth[0]), XYZ(box[2], box[3], depth[1])


class CurveLoop(list):
    @staticmethod
    def CreateViaOffset(loop, distance, normal):
        """Straight sides only. Raises when a side would turn around, as Revit does when the outline can't be made."""
        sides = []
        for line in loop:
            way = (line.end - line.start).Normalize()
            sides.append((line.start + way.CrossProduct(normal) * distance, way))
        points = []
        for (a, one), (b, two) in zip(sides[-1:] + sides[:-1], sides):
            across = two.CrossProduct(normal)
            points.append(a + one * ((b - a).DotProduct(across) / one.DotProduct(across)))
        return CurveLoop(Line(a, b) for a, b in zip(points, points[1:] + points[:1]))


class CropManager(object):
    """View.GetCropRegionShapeManager()"""

    def __init__(self, view):
        self.view = view

    Split = property(lambda self: self.view.split)
    ShapeSet = property(lambda self: self.view.shape is not None)
    CanHaveAnnotationCrop = property(lambda self: self.view.can_annotate)

    def _loop(self, points):
        view = self.view
        place = view.frame.OfPoint if view.outline_in == "project" else (lambda point: point)
        corners = [place(XYZ(x, y)) for x, y in points]
        return CurveLoop(Line(a, b) for a, b in zip(corners, corners[1:] + corners[:1]))

    def GetCropShape(self):
        left, bottom, right, top = self.view.box
        points = self.view.shape or [(left, bottom), (right, bottom), (right, top), (left, top)]
        if self.view.curved:
            return [CurveLoop(list(self._loop(points))[:-1] + [revit_curves.Arc(XYZ(), 1, 0, 1, XYZ(1), XYZ(0, 1))])]
        return [self._loop(points)] * (self.view.outlines if self.view.shape else 1)

    def IsCropRegionShapeValid(self, loop):
        return not self.view.refuses_shape

    def SetCropShape(self, loop):
        self.view._change()
        points = []
        for line in loop:
            point, frame = line.start, self.view.frame
            if self.view.outline_in == "project":
                way = point - frame.Origin
                point = XYZ(way.DotProduct(frame.BasisX), way.DotProduct(frame.BasisY))
            points.append((point.X + self.view.shifts_shape * len(points), point.Y))
        points = points[1:] + points[:1]            # Revit may start anywhere
        self.view.waiting = dict(self.view.waiting, shape=points, box=(
            min(x for x, _ in points), min(y for _, y in points), max(x for x, _ in points), max(y for _, y in points)))


def _offset(index):
    def read(self):
        if not self.view.can_annotate:
            raise Refusal("View is not allowed to have an annotation crop.")
        return self.view.offsets[index]

    def write(self, value):
        self.view._change()
        if value < 0:
            raise BadArgument("The given value for offset must be non-negative.")
        offsets = list(self.view.waiting.get("offsets", self.view.offsets))
        offsets[index] = max(value, LEAST)
        self.view.waiting = dict(self.view.waiting, offsets=tuple(offsets))
    return property(read, write)


for _index, _name in enumerate(("Top", "Bottom", "Left", "Right")):
    setattr(CropManager, _name + "AnnotationCropOffset", _offset(_index))


class View(Element):
    """``box`` is its crop (left, bottom, right, top) in its own frame, and ``shape`` [(x, y)] when it isn't a rectangle.
    ``offsets`` are those of the annotation crop (top, bottom, left, right), None when that is off."""

    def __init__(self, doc, name, kind="FloorPlan", box=None, scale=96, right=None, up=None, origin=None, shape=None, offsets=None, template=False):
        Element.__init__(self, doc, name)
        if type(self) is View and kind in PLANS:
            self.__class__ = ViewPlan
        self.ViewType, self.Scale, self.IsTemplate, self.CropBoxActive = kind, scale, template, box is not None
        right, up = right or XYZ(1), up or XYZ(0, 1)
        self.ViewDirection = right.CrossProduct(up)
        self.frame = revit_curves.revit_families.Transform(origin or XYZ(), right, up, self.ViewDirection)
        self.box, self.depth, self.shape, self.split, self.outline_in, self.outlines = box or (0, 0, 10, 10), (-10.0, 0.0), shape, False, "project", 1
        self.annotates, self.offsets, self.can_annotate = offsets is not None, offsets or (1.0 / 12,) * 4, True
        self.scope_box, self.primary, self.dependents, self.without_box = NONE, NONE, [], None
        self.IsValidObject = True
        self.curved, self.shifts_shape, self.shifts_depth, self.leaves_depth = False, 0.0, 0.0, None
        self.refuses, self.refuses_shape, self.refuses_detach, self.sticks, self.waiting = None, False, False, False, {}

    def _change(self):
        if not self.Document.IsModifiable:
            raise Refusal("Modifying is forbidden because the document has no open transaction.")
        if self.refuses:
            raise Refusal(self.refuses)

    @property
    def CropBox(self):
        return BoundingBox(self.frame, self.box, self.depth)

    @CropBox.setter
    def CropBox(self, box):
        self._change()
        if self.shape is None and self.scope_box == NONE and not self.sticks:
            self.waiting = dict(self.waiting, box=(box.Min.X, box.Min.Y, box.Max.X, box.Max.Y), depth=(box.Min.Z + self.shifts_depth, box.Max.Z))

    def GetCropRegionShapeManager(self):
        if self.refuses == "unreadable":
            raise Refusal("The view can't tell its crop.")
        return CropManager(self)

    def get_Parameter(self, which):
        if which == "VIEWER_VOLUME_OF_INTEREST_CROP":
            return plain(AsElementId=staticmethod(lambda: self.scope_box), IsReadOnly=self.refuses_detach, Set=staticmethod(self._attach))
        return plain(AsInteger=staticmethod(lambda: int(self.annotates)))

    def _attach(self, key):
        self._change()
        self.scope_box = key
        if key == NONE and self.without_box:            # the frame it has on its own, and its crop there
            self.waiting = dict(self.waiting, frame=self.without_box[0], box=self.without_box[1], depth=self.leaves_depth or self.depth)
        return True

    def GetPrimaryViewId(self):
        return self.primary

    def GetDependentViewIds(self):
        return self.dependents

    def add_dependent(self, name, box):
        made = View(self.Document, name, self.ViewType, box, self.Scale)
        made.primary, self.dependents = self.Id, self.dependents + [made.Id]
        return made

    def on_paper(self):
        """The size of its crop, rounded, as a test wants it."""
        return round(self.box[2] - self.box[0], 6), round(self.box[3] - self.box[1], 6)


class ViewPlan(View):
    pass


class ViewSheet(View):
    def __init__(self, doc, number, name):
        View.__init__(self, doc, name, "DrawingSheet")
        self.SheetNumber = number

    def GetAllViewports(self):
        return [port.Id for port in self.Document.all() if isinstance(port, Viewport) and port.SheetId == self.Id]


class Viewport(Element):
    """``Rotation`` is "None", "Clockwise" or "Counterclockwise"."""
    Rotation = "None"

    def __init__(self, doc, sheet, view):
        Element.__init__(self, doc, view.Name)
        self.SheetId, self.ViewId, self.IsValidObject = sheet.Id, view.Id, True


class ScopeBox(Element):
    pass


class Grid(Element):
    def __init__(self, doc, name, *points):
        Element.__init__(self, doc, name)
        self.IsValidObject = True
        self.Curve = plain(Tessellate=staticmethod(lambda: [XYZ(x, y) for x, y in points]))


class Level(Element):
    def __init__(self, doc, name, height):
        Element.__init__(self, doc, name)
        self.ProjectElevation = height


# -- lengths as text ---------------------------------------------------------------------------

MILLIMETER = 1 / 304.8
NUMBER = r"(?:\d+\s+\d+/\d+|\d+/\d+|\d*[.,]?\d+)"


def _number(text):
    total = 0.0
    for part in text.replace(",", ".").split():
        over = part.split("/")
        total += float(over[0]) / float(over[1]) if len(over) == 2 else float(part)
    return total


def read_length(text, metric):
    """Feet, or None: 4' 6", 4'-6 1/2", 1/2", 25 mm, 2.5 m, and a bare number in feet or millimeters."""
    text = text.strip()
    less = text.startswith("-")
    text = text.lstrip("-").strip()
    feet = re.match(r"^(?:({0})\s*')?\s*-?\s*(?:({0})\s*\")?$".format(NUMBER), text)
    other = re.match(r"^({0})\s*(mm|cm|m|)$".format(NUMBER), text)
    if text and feet:
        value = _number(feet.group(1) or "0") + _number(feet.group(2) or "0") / 12
    elif other:
        value = _number(other.group(1)) * {"mm": MILLIMETER, "cm": 10 * MILLIMETER, "m": 1000 * MILLIMETER, "": MILLIMETER if metric else 1.0}[other.group(2)]
    else:
        return None
    return -value if less else value


def write_length(feet, metric):
    if metric:
        return "{0:g} mm".format(round(feet / MILLIMETER, 1))
    parts = int(round(abs(feet) * 12 * 16))
    whole, over = divmod(parts, 16)
    size = 16
    while over and over % 2 == 0:
        over, size = over // 2, size // 2
    return "{0}{1}'-{2}{3}\"".format("-" if feet < 0 else "", whole // 12, whole % 12, " {0}/{1}".format(over, size) if over else "")


def modules(doc, alerts=None):
    """{name: module} for sys.modules: the Revit API, and pyrevit with this document active."""
    found = revit_curves.modules(doc, alerts)
    db = found["Autodesk.Revit.DB"]
    for kind in (View, ViewPlan, ViewSheet, Viewport, Grid, Level, CurveLoop):
        setattr(db, kind.__name__, kind)
    db.ModelUpdatesStatus, db.WorksharingUtils = revit_curves.Names(), plain(
        GetCheckoutStatus=staticmethod(lambda doc, key: "OwnedByOtherUser" if key in doc.borrowed or doc.IsModifiable else "NotOwned"),
        GetModelUpdatesStatus=staticmethod(lambda doc, key: doc.newer.get(key, "UpdatedInCentral" if doc.IsModifiable else "CurrentWithCentral")))
    db.DisplayUnit = plain(METRIC="METRIC", IMPERIAL="IMPERIAL")

    def parse(units, spec, text, value):
        read = read_length(text, doc.DisplayUnitSystem == "METRIC")
        value.Value = read or 0.0
        return read is not None
    db.UnitFormatUtils = plain(Format=staticmethod(lambda units, spec, feet, for_editing: write_length(feet, doc.DisplayUnitSystem == "METRIC")),
                               TryParse=staticmethod(parse))
    system = found.get("System") or types.ModuleType("System")
    system.Double, found["System"] = float, system
    return found


# -- a project to work on ----------------------------------------------------------------------

def project(metric=False):
    """A small project. On sheet A-101: a plan, a plan on a scope box, and a legend; on A-102: a turned plan with an L-shaped
    crop, a section and a drafting view. On no sheet: a long, low elevation, a plan without a crop, a split one, a 3D view, and a
    dependent view."""
    doc = Document("Harbor Library", unit="millimeters" if metric else "feetFractionalInches")
    cos, sin = math.cos(math.radians(30)), math.sin(math.radians(30))
    inch = 1.0 / 12
    first = View(doc, "Level 1", box=(-10, -10, 90, 70), offsets=(inch, inch, inch, inch))
    second = View(doc, "Level 2", box=(-10, -10, 90, 70), scale=48, offsets=(inch, inch / 2, inch, inch))
    second.scope_box = ScopeBox(doc, "Core").Id
    legend = View(doc, "Key", "Legend")
    wing = View(doc, "Wing - Enlarged", box=(0, 0, 40, 30), scale=48, right=XYZ(cos, sin), up=XYZ(-sin, cos), origin=XYZ(60, 10),
                shape=[(0, 0), (40, 0), (40, 14), (22, 14), (22, 30), (0, 30)], offsets=(inch, inch, inch, inch))
    section = View(doc, "Section 1", "Section", box=(-6, -4, 88, 46), scale=48, up=XYZ(0, 0, 1), origin=XYZ(0, 30, 0))
    notes = View(doc, "Notes", "DraftingView")
    View(doc, "East", "Elevation", box=(-20, -3, 180, 44), scale=96, right=XYZ(0, 1), up=XYZ(0, 0, 1), origin=XYZ(120, 0, 0), offsets=(LEAST,) * 4)
    View(doc, "Site")
    split = View(doc, "Level 1 - Split", box=(-10, -10, 90, 70))
    split.split = True
    View(doc, "{3D}", "ThreeD", box=(0, 0, 10, 10))
    first.add_dependent("Level 1 - East half", (40, -10, 90, 70))
    View(doc, "Working plans", box=(0, 0, 10, 10), template=True)
    for number, name, views in (("A-101", "Floor plans", (first, second, legend)), ("A-102", "Details", (wing, section, notes))):
        sheet = ViewSheet(doc, number, name)
        for view in views:
            Viewport(doc, sheet, view)
    for number, x in ((1, 0), (2, 20), (3, 40), (4, 60), (5, 80)):
        Grid(doc, str(number), (x, -16), (x, 76))
    for name, y in (("A", 0), ("B", 30), (u"Ä", 60)):
        Grid(doc, name, (-16, y), (96, y))
    Grid(doc, "R", *[(80 + 30 * math.cos(turn / 10.0), 30 + 30 * math.sin(turn / 10.0)) for turn in range(-12, 13)])
    for name, height in (("Level 1", 0), ("Level 2 - Ceiling", 13.5), ("Level 2", 14), ("Level 3", 28), ("Roof", 41)):
        Level(doc, name, height)
    doc.ActiveView = first
    return doc
