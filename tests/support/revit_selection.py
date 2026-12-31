# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that 3D by Selection uses: things and rooms with a size, also in links, what is selected, and the parameters that the Project Browser goes by.

It runs the tool's real Python in tests, in the browser preview and on pyRevit's IronPython. It is not evidence about Revit. The 3D views, their types and the browser are those of revit_3d.py.

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
try:
    from tests.support import revit_3d, revit_curves, revit_links
except ImportError:         # on IronPython, with this folder on the path
    import revit_3d
    import revit_curves
    import revit_links

plain, ElementId, XYZ, NONE, Element, Line = revit_links.plain, revit_links.ElementId, revit_links.XYZ, revit_links.NONE, revit_links.Element, revit_curves.Line
Transform = revit_curves.revit_families.Transform
PHASE, LEVEL = ElementId(-1012101), ElementId(-1012102)         # two of Revit's own parameters


def box(low, high):
    return plain(Min=XYZ(*low), Max=XYZ(*high), Transform=Transform())


class Thing(Element):
    """``low`` and ``high`` are the corners of the box around it, or None when it has none."""
    kind = "Model"

    def __init__(self, doc, category, name, low=None, high=None, on_view=False):
        Element.__init__(self, doc, name)
        self.Category = plain(Name=category, CategoryType=self.kind) if category else None
        self.box, self.ViewSpecific = box(low, high) if low is not None else None, on_view

    @property
    def Name(self):
        return self._name

    def get_BoundingBox(self, view):
        assert view is None
        if self.Document.broken == self._name:
            raise revit_links.Refusal("The bounding box can't be worked out.")
        return self.box


class Datum(Thing):
    kind = "Annotation"


class SpatialElement(Thing):
    pass


class Area(SpatialElement):
    pass


class Several(Thing):
    """``members`` are what is in it."""

    def __init__(self, doc, name, members, category="Model Groups", low=None, high=None):
        Thing.__init__(self, doc, category, name, low, high)
        self.members = members

    def GetMemberIds(self):
        return [each.Id for each in self.members]


class Group(Several):
    pass


class AssemblyInstance(Several):
    pass


class Room(SpatialElement):
    """``outline`` are its corners in plan, in turn, or None when it isn't placed. ``shell`` is (how low, how high) it really is, when that is more than its box says, and how
    far its left side leans outward at the top."""
    BaseOffset, UnboundedHeight = 0.0, 0.0

    def __init__(self, doc, number, name, outline, low=0.0, high=10.0, shell=None):
        xs, ys = zip(*outline or [(0, 0)])
        Thing.__init__(self, doc, "Rooms", "{0} {1}".format(name, number), (min(xs), min(ys), low), (max(xs), max(ys), high))
        self.Number, self.own, self.outline = number, name, outline
        self.Location, self.Area, self.Level = object() if outline else None, 100.0 if outline else 0.0, plain(ProjectElevation=low)
        self.shell = shell

    @property
    def ClosedShell(self):
        if self.shell is None:
            raise revit_links.Refusal("The room has no shell.")
        low, high, lean = tuple(self.shell) + (0.0,) * (3 - len(self.shell))
        ends = [(XYZ(x, y, low), XYZ(x - (lean if x == min(self.outline)[0] else 0), y, high)) for x, y in self.outline]
        return ["a mesh", revit_curves.Solid([], [plain(Tessellate=staticmethod(lambda ends=ends: list(ends))) for ends in ends])]

    def get_Parameter(self, which):
        return plain(AsString=staticmethod(lambda: self.own)) if which == "ROOM_NAME" else None

    def GetBoundarySegments(self, options):
        ends = [XYZ(x, y) for x, y in self.outline or []]
        return [[plain(GetCurve=staticmethod(lambda a=a, b=b: Line(a, b))) for a, b in zip(ends, ends[1:] + ends[:1])]]


class Reference(object):
    def __init__(self, element, linked=None):
        self.ElementId, self.LinkedElementId = element.Id, linked.Id if linked is not None else NONE


class Canceled(Exception):
    """The user pressed Esc."""


class Selection(object):
    """``picks`` are what the user does, one after the other: a list of references, or an exception. ``asked`` is what they were asked for, and ``refused`` what the filters left out."""

    def __init__(self, doc):
        self.doc, self.selected, self.picks, self.asked, self.refused = doc, [], [], [], []

    def GetElementIds(self):
        return [reference.ElementId for reference in self.selected if reference.LinkedElementId == NONE]

    def GetReferences(self):
        return list(self.selected)

    def PickObjects(self, kind, allowed, prompt):
        self.asked.append((kind, prompt))
        picked = self.picks.pop(0)
        if isinstance(picked, Exception):
            raise picked
        found = [each for each in picked if allowed.AllowElement(self.doc.GetElement(each.ElementId)) and (kind == "Element" or allowed.AllowReference(each, None))]
        self.refused += [each for each in picked if each not in found]
        return found


class OldSelection(Selection):
    """Before Revit 2023."""
    GetReferences = property(lambda self: getattr(object(), "GetReferences"))


class Text(object):
    """A parameter of a view, as the browser finds it: a text, or a number."""

    def __init__(self, view, element):
        self.view, self.name, self.Id = view, element._name, element.Id
        self.StorageType, self.Definition, self.IsReadOnly = "String" if element.is_text else "Integer", plain(Name=element._name), view.get_Parameter(element.GetDefinition()).IsReadOnly

    def AsString(self):
        return self.view.texts.get(self.name)

    def AsInteger(self):
        return self.view.texts.get(self.name) or 0

    def Set(self, value):
        assert value is not None
        return self.view.get_Parameter(self._element().GetDefinition()).Set(value)

    def _element(self):
        return self.view.Document.GetElement(self.Id)


def _parameters(view):
    return [Text(view, each) for each in view.Document.all() if isinstance(each, revit_3d.ParameterElement) and each._name not in view.Document.without]


revit_3d.View.Parameters = property(_parameters)
revit_3d.View.GetTypeId = lambda self: self.type_id
revit_3d.View.Category, revit_3d.View.ViewSpecific = None, False
revit_links.RevitLinkInstance.Category, revit_links.RevitLinkInstance.ViewSpecific = None, False
revit_links.Document.broken = None


class UIDocument(object):
    def __init__(self, doc, old=False):
        self.Document, self.Selection, self.opened, self.zoomed = doc, (OldSelection if old else Selection)(doc), [], []

    @property
    def ActiveView(self):
        return self.opened[-1] if self.opened else None

    @ActiveView.setter
    def ActiveView(self, view):
        assert not self.Document.IsModifiable
        self.opened.append(view)

    def GetOpenUIViews(self):
        return [plain(ViewId=view.Id, ZoomToFit=lambda view=view: self.zoomed.append(view)) for view in [plain(Id=NONE)] + self.opened]


def modules(doc, alerts=None):
    """{name: module} for sys.modules: the Revit API, and pyrevit with this document active."""
    found = revit_3d.modules(doc, alerts)
    db, ui = found["Autodesk.Revit.DB"], found["Autodesk.Revit.UI.Selection"]
    db.Area, db.Group, db.AssemblyInstance, db.Architecture = Area, Group, AssemblyInstance, plain(Room=Room)
    db.SpatialElement, db.SpatialElementBoundaryOptions, db.Reference, db.Solid = SpatialElement, lambda: None, Reference, revit_curves.Solid
    db.CategoryType, db.StorageType = plain(Model="Model", Annotation="Annotation"), plain(String="String", Integer="Integer", ElementId="ElementId", Double="Double")
    db.BuiltInParameter = plain(ROOM_NAME="ROOM_NAME", VIEW_TEMPLATE=revit_3d.VIEW_TEMPLATE)
    ui.ISelectionFilter, ui.ObjectType = object, plain(LinkedElement="LinkedElement", Element="Element")
    found["Autodesk.Revit.Exceptions"].OperationCanceledException = Canceled
    if doc is not None:
        found["pyrevit"].revit.uidoc = found["pyrevit.revit"].uidoc = doc.uidoc
    return found


def project(old=False):
    """A library with furniture, rooms, a grid and a tag, and a link that is moved and turned by 30 degrees, with a wall and a room. Its views are sorted by two texts and their type. ``old`` is Revit 2022."""
    import math
    doc = revit_3d.project()
    doc.chair, doc.desk = Thing(doc, "Furniture", "Chair", (10, 10, 0), (12, 12, 3)), Thing(doc, "Furniture", "Desk", (14, 10, 0), (20, 13, 2.5))
    doc.rug, doc.ghost = Thing(doc, "Furniture", "Rug", (0, 0, 0), (8, 5, 0)), Thing(doc, "Furniture", "Ghost")
    doc.grid, doc.tag = Datum(doc, "Grids", "A", (-500, 0, -50), (500, 0, 200)), Thing(doc, "Furniture Tags", "Tag", (0, 0, 0), (1, 1, 0), on_view=True)
    doc.lobby = Room(doc, "101", "Lobby", [(0, 0), (30, 0), (30, 20), (0, 20)], shell=(-0.5, 14.0))
    doc.office, doc.nowhere = Room(doc, "102", "102 Office", [(30, 0), (40, 0), (40, 20), (30, 20)]), Room(doc, "103", "Storage", None)
    source = doc.source = revit_links.Document("Base Building")
    source.wall = Thing(source, "Walls", "Core", (0, 0, 0), (20, 1, 12))
    source.room = Room(source, "B1", "Pump: Room", [(0, 0), (10, 0), (10, 10), (0, 10)])
    doc.link = revit_links.RevitLinkInstance(doc, source, revit_links.Place(100, 50, 5, math.radians(30)), "1")
    doc.Application, doc.IsFamilyDocument, doc.IsReadOnly, doc.IsModelInCloud = plain(Username="Kim"), False, False, False
    doc.GetWorksharingCentralModelPath = lambda: None         # it was never saved to one
    doc.PathName = "C:\\Jobs\\Library.rvt"
    doc.uidoc = UIDocument(doc, old)
    return doc
