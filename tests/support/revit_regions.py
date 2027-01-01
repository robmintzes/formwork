# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that Curve Boolean uses: views to draw in, filled and masking regions, loops of curves that can be offset, and families. Lines, arcs and ellipses are those of revit_curves.py.

It runs the tool's real Python in tests, in the browser preview and on pyRevit's IronPython. It is not evidence about Revit. A positive offset makes a loop larger that runs counterclockwise about the normal, as
Revit does it. Loops with corners between arcs aren't offset here.

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
import math

try:
    from tests.support import revit_crops, revit_curves
except ImportError:         # on IronPython, with this folder on the path
    import revit_crops
    import revit_curves

plain, ElementId, XYZ, NONE, Element = revit_curves.plain, revit_curves.ElementId, revit_curves.XYZ, revit_curves.NONE, revit_curves.Element
Line, Arc, Ellipse, Refusal, BadArgument = revit_curves.Line, revit_curves.Arc, revit_curves.Ellipse, revit_curves.InvalidOperationException, revit_curves.ArgumentException
VIEWS = "FloorPlan", "CeilingPlan", "EngineeringPlan", "AreaPlan", "Elevation", "Section", "Detail", "DraftingView", "Legend", "ThreeD"


class View(Element):
    IsTemplate, IsValidObject = False, True

    def __init__(self, doc, name, kind="FloorPlan", right=XYZ(1, 0, 0), up=XYZ(0, 1, 0)):
        Element.__init__(self, doc, name)
        self.ViewType, self.RightDirection, self.UpDirection = kind, right, up

    @property
    def Name(self):
        return self._name


def _part_of_ellipse(center, across, up, x, y, start, end):
    if not start < end:
        raise BadArgument("The start parameter must be less than the end parameter.")
    return Ellipse(center, across, up, start, end, x, y)


Ellipse.CreateCurve = staticmethod(_part_of_ellipse)


class CurveLoop(object):
    def __init__(self):
        self.curves = []

    def Append(self, curve):
        if self.curves and self.curves[-1].GetEndPoint(1).DistanceTo(curve.GetEndPoint(0)) > 1e-6:
            raise BadArgument("The curves do not form a loop.")
        self.curves.append(curve)

    def __iter__(self):
        return iter(self.curves)

    def IsOpen(self):
        return self.curves[-1].GetEndPoint(1).DistanceTo(self.curves[0].GetEndPoint(0)) > 1e-6

    @staticmethod
    def CreateViaOffset(loop, distance, normal):
        made, curves = CurveLoop(), list(loop)

        def way(curve, end):
            first, second = [curve.Evaluate(curve.ComputeRawParameter(part), False) for part in ((0.0, 1e-6) if end == 0 else (1.0 - 1e-6, 1.0))]
            return (second - first).Normalize()

        def corner(before, after):
            """Where the edges before and after a corner meet once both have moved."""
            point, one, other = after.GetEndPoint(0), way(before, 1), way(after, 0)
            out, turn = one.CrossProduct(normal), one.CrossProduct(other).DotProduct(normal)
            if abs(turn) < 1e-4:
                return point + out * distance
            if not (isinstance(before, Line) and isinstance(after, Line)):
                raise Refusal("The curve loop cannot be offset.")
            return point + (one * -1.0 + other) * (distance / turn) * -1.0
        corners = [corner(curves[index - 1], curve) for index, curve in enumerate(curves)]
        for index, curve in enumerate(curves):
            start, end = corners[index], corners[(index + 1) % len(curves)]
            if isinstance(curve, Line):
                made.Append(Line(start, end))
            else:
                middle = curve.Evaluate(0.5, True)
                out = (middle - curve.Center).Normalize() * (1.0 if curve.Normal.DotProduct(normal) > 0 else -1.0)
                made.Append(Arc.Create(start, end, middle + out * distance))
        return made


class Pattern(Element):
    def __init__(self, doc, name, solid):
        Element.__init__(self, doc, name)
        self.solid = solid

    def GetFillPattern(self):
        return plain(IsSolidFill=self.solid)


def color(red, green, blue):
    return plain(Red=red, Green=green, Blue=blue, IsValid=True)


class FilledRegionType(Element):
    def __init__(self, doc, name, front=None, front_color=None, back=None, back_color=None):
        Element.__init__(self, doc, name)
        self.ForegroundPatternId, self.ForegroundPatternColor = front.Id if front else NONE, front_color
        self.BackgroundPatternId, self.BackgroundPatternColor = back.Id if back else NONE, back_color


class FilledRegion(Element):
    def __init__(self, doc, kind, where, loops):
        Element.__init__(self, doc, "Region")
        self.kind, self.where, self.loops, self.style, self.IsValidObject = kind, where, [list(loop) for loop in loops], None, True

    @staticmethod
    def Create(doc, kind, where, loops):
        return FilledRegion._make(doc, kind, where, loops)

    @staticmethod
    def CreateMaskingRegion(doc, where, loops):
        return FilledRegion._make(doc, None, where, loops)

    @staticmethod
    def _make(doc, kind, where, loops):
        assert doc.IsModifiable
        if doc.refuses_regions:
            raise BadArgument(doc.refuses_regions)
        if doc.refuses_corners:
            corners = [point for loop in loops for point in set(tuple(round(value, 6) for value in (point.X, point.Y, point.Z)) for point in [curve.GetEndPoint(0) for curve in loop])]
            if len(set(corners)) < len(corners):
                raise BadArgument("The curve loops intersect with each other.")
        if any(loop.IsOpen() for loop in loops):
            raise BadArgument("The loops are not closed.")
        return FilledRegion(doc, kind, where, loops)

    def SetLineStyleId(self, key):
        if key not in [style.Id for style in self.Document.styles]:
            raise BadArgument("lineStyleId is not a valid line style Id for a filled region.")
        self.style = key

    def GetBoundaries(self):
        return self.loops

    def GetTypeId(self):
        return self.kind

    @staticmethod
    def IsValidFilledRegionTypeId(doc, key):
        return isinstance(doc.GetElement(key), FilledRegionType)

    @staticmethod
    def GetValidLineStyleIdsForFilledRegion(doc):
        return [style.Id for style in doc.styles]


if not hasattr(Ellipse, "Distance"):
    Ellipse.Distance = lambda self, point: min(point.DistanceTo(self.Evaluate(part / 400.0, True)) for part in range(401))         # near enough for its own middle and ends


class Message(revit_curves.Message):
    """``ids`` are the numbers of the elements that a warning is about."""
    ids = ()

    def GetFailureDefinitionId(self):
        return "CurvesOverlap" if self.text.startswith("Highlighted lines overlap") else "Other"

    def GetFailingElementIds(self):
        return [ElementId(value) for value in Message.ids]

    def GetAdditionalElementIds(self):
        return []


class Selection(object):
    """``picks`` are what the user does: a list of elements, or an exception."""

    def __init__(self, doc):
        self.doc, self.selected, self.picks, self.refused = doc, [], [], []

    def GetElementIds(self):
        return self.selected

    def SetElementIds(self, keys):
        self.selected = list(keys)

    def PickObjects(self, kind, allowed, prompt):
        picked = self.picks.pop(0)
        if isinstance(picked, Exception):
            raise picked
        self.refused += [element for element in picked if not allowed.AllowElement(element)]
        return [plain(ElementId=element.Id) for element in picked if allowed.AllowElement(element)]


class Canceled(Exception):
    """The user pressed Esc."""


def modules(doc, alerts=None):
    """{name: module} for sys.modules: the Revit API, and pyrevit with this document active."""
    found = revit_curves.modules(doc, alerts)
    db, ui = found["Autodesk.Revit.DB"], found["Autodesk.Revit.UI.Selection"]
    for kind in (CurveLoop, FilledRegion, FilledRegionType, ElementId):
        setattr(db, kind.__name__, kind)
    db.ViewType = plain(**dict((name, name) for name in VIEWS))
    db.FamilyPlacementType = plain(ViewBased="ViewBased", CurveBasedDetail="CurveBasedDetail", OneLevelBased="OneLevelBased", Invalid="Invalid")
    db.BuiltInFailures = plain(OverlapFailures=plain(CurvesOverlap="CurvesOverlap"))
    db.SpecTypeId = plain(Length="length", Area="area")
    db.Plane = plain(CreateByNormalAndOrigin=staticmethod(lambda normal, origin: plain(Normal=normal, Origin=origin)))
    db.SketchPlane.Create = staticmethod(lambda doc, plane: plain(plane=plane, Id=NONE))

    def is_metric():
        return doc is not None and doc.DisplayUnitSystem == "METRIC"

    def write(units, spec, value, for_editing):
        return "{0:.2f} SF".format(value) if spec == "area" else revit_crops.write_length(value, is_metric())

    def parse(units, spec, text, value):
        read = revit_crops.read_length(text, is_metric())
        value.Value = read or 0.0
        return read is not None
    db.UnitFormatUtils = plain(Format=staticmethod(write), TryParse=staticmethod(parse))
    if not hasattr(getattr(getattr(db, "Element", None), "Name", None), "GetValue"):
        db.Element = plain(Name=plain(GetValue=staticmethod(lambda element: element._name)))
    system = found.get("System") or revit_curves.revit_families.types.ModuleType("System")
    system.Double, found["System"] = float, system
    system.Enum = plain(ToObject=staticmethod(lambda kind, number: dict((number, name) for name, number in OLD.items())[number]))
    found["clr"].GetClrType = lambda kind: kind
    ui.ISelectionFilter, ui.ObjectType = object, plain(Element="Element")
    found["Autodesk.Revit.Exceptions"].OperationCanceledException = Canceled
    if doc is not None:
        found["pyrevit.revit"].uidoc = found["pyrevit"].revit.uidoc = doc.uidoc
    return found


# -- a drawing to work on -------------------------------------------------------------------------------------

def draw(doc, *curves, **where):
    """Lines of the document's kind. ``kind`` is another one."""
    kind = where.get("kind", doc.lines)
    plane = None if kind is revit_curves.DetailCurve else doc.plane
    return [kind(doc, curve, doc.ActiveView if plane is None else None, plane) for curve in curves]


def box(left, low, right, high, z=0.0):
    corners = [XYZ(left, low, z), XYZ(right, low, z), XYZ(right, high, z), XYZ(left, high, z)]
    return [Line(start, end) for start, end in zip(corners, corners[1:] + corners[:1])]


def circle(x, y, radius, start=0.0, end=2 * math.pi):
    return Arc(XYZ(x, y), radius, start, end, XYZ(1, 0), XYZ(0, 1))


def ellipse(x, y, across, up, start=0.0, end=2 * math.pi):
    return Ellipse(XYZ(x, y), across, up, start, end, XYZ(1, 0), XYZ(0, 1))


OLD = {"OST_Lines": -2000051, "OST_SketchLines": -2000045, "OST_WeakDims": -2000269, "OST_Constraints": -2000266, "OST_Dimensions": -2000260}


def project(family=False, year="2026", lines=None):
    """A plan, or a family's view, with a square, a circle that crosses its right side, and a small square inside the big one. Three filled region types and three line styles."""
    doc = revit_curves.Document(family=family)
    if year == "2022":                  # a category has only a number
        doc.category = lambda built_in: plain(Name=built_in[len("OST_"):], Id=ElementId(OLD[built_in]))
    doc.lines = lines or (revit_curves.SymbolicCurve if family else revit_curves.DetailCurve)
    doc.ActiveView = doc.view = View(doc, "Level 1")
    doc.plane = revit_curves.SketchPlane(doc)
    doc.OwnerFamily, doc.refuses_regions, doc.refuses_corners = plain(FamilyPlacementType="OneLevelBased"), "", True
    doc.IsReadOnly, doc.message = False, Message
    doc.Application = plain(VersionNumber=year, ShortCurveTolerance=0.0026, DocumentChanged=revit_curves.revit_families.Event())
    doc.solid, doc.hatch = Pattern(doc, "Solid fill", True), Pattern(doc, "Diagonal up", False)
    doc.fills = [FilledRegionType(doc, "Wood 2", doc.hatch, color(120, 80, 40)), FilledRegionType(doc, "Carpet", None, None, doc.solid, color(200, 60, 60)), FilledRegionType(doc, "Wood 10")]
    doc.square, doc.round, doc.inner = draw(doc, *box(0, 0, 10, 10)), draw(doc, circle(10, 5, 2)), draw(doc, *box(2, 2, 4, 4))
    doc.round[0].LineStyle = doc.styles[-1]
    doc.all_lines = doc.square + doc.round + doc.inner
    doc.uidoc = plain(Document=doc, Selection=Selection(doc))
    real = doc.Delete

    def delete(which):
        """What was deleted can't be asked for anything anymore, unless it comes back."""
        there = list(doc.all())
        gone = real(which)
        for element in there:
            if element.Id in gone:
                for name in ("LineStyle", "GeometryCurve", "Parameters", "SketchPlane", "OwnerViewId", "Pinned", "GroupId"):
                    element.__dict__.pop(name, None)
        return gone
    doc.Delete = delete
    return doc
