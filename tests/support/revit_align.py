# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that Align Scope Box and Align Section Box use: clicks on lines, edges and faces, also in links and families, and boxes that turn.

It runs the tools' real Python in tests and on pyRevit's IronPython. It is not evidence about Revit. What a click gives there was seen by the source tool: of a family, Revit can give an edge as it lies in the
family or as it lies in the model, without saying which.

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
import math

try:
    from tests.support import revit_3d, revit_curves, revit_links
except ImportError:         # on IronPython, with this folder on the path
    import revit_3d
    import revit_curves
    import revit_links

Element, plain, XYZ, NONE, Line, Arc = revit_curves.Element, revit_curves.plain, revit_curves.XYZ, revit_curves.NONE, revit_curves.Line, revit_curves.Arc
ScopeBox, Refusal = revit_links.ScopeBox, revit_links.Refusal


class Transform(object):
    """A move and a turn, or a mirrored frame."""

    def __init__(self, origin=XYZ.Zero, x=XYZ.BasisX, y=XYZ.BasisY, z=XYZ.BasisZ):
        self.Origin, self.BasisX, self.BasisY, self.BasisZ = origin, x, y, z

    def OfVector(self, way):
        return self.BasisX * way.X + self.BasisY * way.Y + self.BasisZ * way.Z

    def OfPoint(self, point):
        return self.Origin + self.OfVector(point)

    def Multiply(self, right):
        return Transform(self.OfPoint(right.Origin), self.OfVector(right.BasisX), self.OfVector(right.BasisY), self.OfVector(right.BasisZ))

    @property
    def Inverse(self):
        x, y, z = self.BasisX, self.BasisY, self.BasisZ
        back = Transform(XYZ.Zero, XYZ(x.X, y.X, z.X), XYZ(x.Y, y.Y, z.Y), XYZ(x.Z, y.Z, z.Z))
        back.Origin = back.OfVector(self.Origin).Negate()
        return back

    @staticmethod
    def CreateRotationAtPoint(axis, angle, origin):
        assert (axis.X, axis.Y, axis.Z) == (0, 0, 1)
        turned = Transform(XYZ.Zero, XYZ(math.cos(angle), math.sin(angle)), XYZ(-math.sin(angle), math.cos(angle)))
        turned.Origin = origin - turned.OfPoint(origin)
        return turned


Transform.Identity = Transform()


def at(x, y, z=0.0, degrees=0.0):
    """A frame that is moved and turned."""
    angle = math.radians(degrees)
    return Transform(XYZ(x, y, z), XYZ(math.cos(angle), math.sin(angle)), XYZ(-math.sin(angle), math.cos(angle)))


def moved(curve, frame):
    return Line(frame.OfPoint(curve.GetEndPoint(0)), frame.OfPoint(curve.GetEndPoint(1)))


class LocationCurve(object):
    def __init__(self, curve):
        self.Curve = curve


class Named(Element):
    """An element with a category, and a line of its own if it has one."""

    def __init__(self, doc, category, name, line=None):
        Element.__init__(self, doc, name)
        self.Category, self.Location, self.parts = plain(Name=category, Id=NONE) if category else None, LocationCurve(line) if line is not None else object(), {}

    @property
    def Name(self):
        return self._name

    def GetGeometryObjectFromReference(self, reference):
        assert reference.LinkedElementId == NONE            # Revit wants one that names something in this very model
        if reference.part == "refused":
            raise Refusal("The geometric information could not be taken for this element.")
        return self.parts.get(reference.part)


class Grid(Named):
    def __init__(self, doc, name, curve):
        Named.__init__(self, doc, "Grids", name)
        self.Curve = curve


class ReferencePlane(Named):
    """It stands upright when it has no ``normal`` of its own. Its ends lie in the view that it was drawn in."""

    def __init__(self, doc, name, start, end, normal=None):
        Named.__init__(self, doc, "Reference Planes", name)
        way = end - start
        self.BubbleEnd, self.FreeEnd, self.Normal = start, end, normal or XYZ(-way.Y, way.X).Normalize()


class Level(Named):
    def __init__(self, doc, name):
        Named.__init__(self, doc, "Levels", name)


class CurveElement(Named):
    def __init__(self, doc, curve):
        Named.__init__(self, doc, "Lines", "Model Lines")
        self.GeometryCurve = curve


class GeometryInstance(object):
    def __init__(self, frame, inside=()):
        self.Transform, self.inside = frame, list(inside)

    def GetSymbolGeometry(self):
        return self.inside


class Instance(Named):
    """``frame`` is where it stands. Its parts lie as in the family, or in what is ``nested`` in it: [GeometryInstance]. ``mirrored`` is a frame that turns it around, which only its geometry tells."""

    def __init__(self, doc, category, name, frame, nested=(), mirrored=None):
        Named.__init__(self, doc, category, name)
        self.frame, self.nested, self.mirrored = frame, nested, mirrored

    def GetTotalTransform(self):
        return self.frame

    def get_Geometry(self, options):
        return [object(), GeometryInstance(self.frame.Multiply(self.mirrored) if self.mirrored else self.frame, self.nested)]


class FamilyInstance(Instance):
    pass


class ImportInstance(Instance):
    """A drawing."""


class Edge(object):
    def __init__(self, curve):
        self.curve = curve

    def AsCurveFollowingFace(self, face):
        return self.curve

    def AsCurve(self):
        return self.curve


class Face(object):
    pass


class PlanarFace(Face):
    """An upright or level rectangle: its middle, what stands on it, and how far it reaches."""

    def __init__(self, origin, normal, reach=5.0):
        self.Origin, self.FaceNormal, self.reach = origin, normal, reach

    def Project(self, point):
        off = (point - self.Origin).DotProduct(self.FaceNormal)
        beside = point - self.FaceNormal * off - self.Origin
        return plain(Distance=abs(off)) if beside.GetLength() <= self.reach else None

    @property
    def EdgeLoops(self):
        across = XYZ(-self.FaceNormal.Y, self.FaceNormal.X).Normalize() if abs(self.FaceNormal.Z) < 0.99 else XYZ(1, 0)
        up = self.FaceNormal.CrossProduct(across)
        corners = [self.Origin + across * self.reach * a + up * self.reach * b for a, b in ((1, 1), (-1, 1), (-1, -1), (1, -1))]
        return [[Edge(Line(start, end)) for start, end in zip(corners, corners[1:] + corners[:1])]]


class Clicked(object):
    """What PickObject gives. ``part`` is which edge or face of the element it is on. Without a ``link`` it can be on a link as a whole."""

    def __init__(self, element, part=None, point=None, link=None):
        self.part, self.GlobalPoint, self.ElementReferenceType = part, point, "SURFACE" if part else "NONE"
        self.ElementId, self.LinkedElementId = (link.Id, element.Id) if link is not None else (element.Id, NONE)

    def CreateReferenceInLink(self):
        return Clicked(plain(Id=self.LinkedElementId), self.part)


class Canceled(Exception):
    """The user pressed Esc."""


class Selection(object):
    """``clicks`` are what the user does, one after the other: something that was Clicked, or an exception. ``asked`` is what they were asked for."""

    def __init__(self, doc):
        self.doc, self.clicks, self.asked, self.selected, self.passed = doc, [], [], [], []

    def GetElementIds(self):
        return self.selected

    def SetElementIds(self, keys):
        self.selected = list(keys)

    def PickObject(self, kind, *rest):
        self.asked.append((kind, rest[-1]))
        click = self.clicks.pop(0)
        if isinstance(click, Exception):
            raise click
        if len(rest) > 1:
            element = self.doc.GetElement(click.ElementId)
            allowed = rest[0].AllowElement(element) and (kind != "LinkedElement" or rest[0].AllowReference(click, None))
            self.passed.append(allowed)
            if not allowed:
                return self.PickObject(kind, *rest)
        return click


class Collector(revit_links.Collector):
    """``view`` is the id of a view, which shows all but what is in ``doc.hidden``. A schedule shows nothing."""

    def __init__(self, doc, view=None):
        revit_links.Collector.__init__(self, doc)
        if view is not None and doc.is_schedule:
            raise revit_links.BadArgument("viewId is not valid for element iteration.")
        self.elements = [element for element in self.elements if view is None or element not in doc.hidden]

    def OfCategory(self, built_in):
        found = [element for element in self.elements if isinstance(element, ScopeBox)] if built_in == "OST_VolumeOfInterest" else []
        return plain(WhereElementIsNotElementType=staticmethod(lambda: found))


class View3D(revit_3d.View3D):
    IsTemplate, follows, is_held, shrinks, ignores, slips, stands_on_its_side = False, None, False, False, False, 0.0, False

    def SetSectionBox(self, box):
        self.Document.must_be_open()
        if self.Document.refuses_turns:
            raise Refusal("The section box is locked.")
        if self.ignores:
            return
        less, frame = (box.Max - box.Min) * (0.01 if self.shrinks else 0.0), box.Transform
        self.box = plain(Transform=Transform(frame.Origin + XYZ(self.slips, 0), frame.BasisX, frame.BasisY, frame.BasisZ), Min=box.Min + less, Max=box.Max - less)
        if self.stands_on_its_side:                 # the same box, whose sides have changed their names
            low, high = self.box.Min, self.box.Max
            self.box = plain(Transform=Transform(frame.Origin, frame.BasisY, frame.BasisX.Negate(), frame.BasisZ), Min=XYZ(low.Y, -high.X, low.Z), Max=XYZ(high.Y, -low.X, high.Z))

    def GetSectionBox(self):
        return plain(Transform=self.box.Transform, Min=self.box.Min, Max=self.box.Max)         # another one each time, as in Revit

    def get_Parameter(self, which):
        return plain(AsElementId=staticmethod(lambda: self.follows.Id if self.follows is not None else NONE), IsReadOnly=self.is_held) if which == "VIEWER_VOLUME_OF_INTEREST_CROP" else None


def section_view(doc, frame, size=(20, 10, 9)):
    view = View3D(doc, "Lobby")
    half = XYZ(*size) * 0.5
    view.box, view._is_active = plain(Transform=frame, Min=half.Negate(), Max=half), True
    return view


def rotate(doc, key, axis, angle):
    """ElementTransformUtils.RotateElement, for a scope box."""
    doc.must_be_open()
    box, center = doc.GetElement(key), axis.GetEndPoint(0)
    if doc.refuses_turns:
        raise Refusal("Can't rotate element into this position.")
    assert center.DistanceTo(box.middle) < 1e-9 and axis.GetEndPoint(1).Z > center.Z
    doc.turning.append((box, angle * doc.turns_by))


class Transaction(revit_curves.Transaction):
    def Commit(self):
        """What was turned looks as before until then."""
        for box, angle in self.doc.turning:
            box.turned, box.middle = box.turned + angle, box.middle + XYZ(self.doc.slips, 0)
        self.doc.turning = []
        return revit_curves.Transaction.Commit(self)


revit_links.Document.refuses_turns, revit_links.Document.turns_by, revit_links.Document.slips, ScopeBox.Pinned = False, 1.0, 0.0, False


def modules(doc, alerts=None):
    """{name: module} for sys.modules: the Revit API, and pyrevit with this document active."""
    found = revit_3d.modules(doc, alerts)
    db, ui = found["Autodesk.Revit.DB"], found["Autodesk.Revit.UI.Selection"]
    for kind in (Transform, LocationCurve, Grid, Level, ReferencePlane, CurveElement, Instance, GeometryInstance, Transaction, Edge, Face, PlanarFace, View3D, Line, XYZ):
        setattr(db, kind.__name__, kind)
    db.Curve, db.ElementId, db.FilteredElementCollector, db.RevitLinkInstance = revit_curves.Curve, plain(InvalidElementId=NONE), Collector, revit_links.RevitLinkInstance
    db.ElementTransformUtils, db.ElementReferenceType = plain(RotateElement=staticmethod(rotate)), plain(REFERENCE_TYPE_NONE="NONE", REFERENCE_TYPE_SURFACE="SURFACE")
    ui.ISelectionFilter, ui.ObjectType = object, plain(PointOnElement="PointOnElement", LinkedElement="LinkedElement", Element="Element")
    found["Autodesk.Revit.Exceptions"].OperationCanceledException = Canceled
    return found


def project(workshared=False):
    """A plan at right angles with two scope boxes, one of them turned; a grid, a wall and a curved one that aren't; a table; and a link that is moved and turned by 30 degrees, with a wall and a grid."""
    doc = revit_links.Document("Tower", ("Interiors",) if workshared else ())
    doc.box, doc.turned = ScopeBox(doc, "Level 1", (50, 40, 6)), ScopeBox(doc, "Core", (10, 10, 6), (12, 30, 12), turned=math.radians(40))

    def line(x, y, degrees, length=20.0, z=0.0):
        way = XYZ(math.cos(math.radians(degrees)), math.sin(math.radians(degrees)))
        return Line(XYZ(x, y, z), XYZ(x, y, z) + way * length)
    doc.line = line
    doc.grid, doc.plane = Grid(doc, "C", line(0, 0, 12)), ReferencePlane(doc, "Axis", XYZ(0, 0), XYZ(10, 10))
    doc.wall, doc.model_line = Named(doc, "Walls", "Generic 6", line(0, 5, 20)), CurveElement(doc, line(3, 3, -7))
    doc.arc = Named(doc, "Walls", "Curved", Arc.Create(XYZ(0, 0), XYZ(10, 2), XYZ(6, 4)))
    doc.floor = Named(doc, "Floors", "Slab")
    doc.wall.parts = {"side": PlanarFace(XYZ(9, 9, 4), XYZ(-math.sin(math.radians(20)), math.cos(math.radians(20)))), "top": PlanarFace(XYZ(9, 9, 9), XYZ(0, 0, 1)), "edge": Edge(line(0, 5, 20, z=9.0)),
                      "upright": Edge(Line(XYZ(0, 5, 0), XYZ(0, 5, 9))), "round": Face()}
    doc.level, doc.hidden, doc.is_schedule = Level(doc, "Level 1"), (), False
    doc.table = FamilyInstance(doc, "Furniture", "Table", at(30, 20, 0, 25))
    doc.table.parts = {"edge": Edge(Line(XYZ(-3, -1.5, 2.5), XYZ(3, -1.5, 2.5))), "side": PlanarFace(XYZ(0, -1.5, 1.25), XYZ(0, -1, 0), 3.0),
                       "in place": Edge(moved(Line(XYZ(-3, 1.5, 2.5), XYZ(3, 1.5, 2.5)), at(30, 20, 0, 25)))}
    source = doc.source = revit_links.Document("Base Building")
    source.wall, source.grid = Named(source, "Walls", "Core", line(0, 0, 0)), Grid(source, "1", line(0, 0, 90))
    source.column = Named(source, "Columns", "Round")
    source.table = FamilyInstance(source, "Furniture", "Desk", at(5, 5, 0, 10))
    source.table.parts = {"edge": Edge(Line(XYZ(-3, 0, 0), XYZ(3, 0, 0)))}
    doc.link = revit_links.RevitLinkInstance(doc, source, at(100, 50, 0, 30), "1")
    doc.turning = []
    doc.uidoc = plain(Document=doc, Selection=Selection(doc))
    doc.ActiveView = doc.view = section_view(doc, at(5, 6, 4, 0))
    doc.plan = revit_links.revit_crops.ViewPlan(doc, "Level 1")
    return doc
