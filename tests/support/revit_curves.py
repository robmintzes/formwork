# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that Spline to Arcs and Segment Slicer use: lines, arcs, ellipses and splines, where they
meet, walls with faces, and dimensions.

It runs the tool's real Python in tests, in the browser preview and on pyRevit's IronPython. It is not evidence
about Revit. Where Autodesk's documentation or the source tool's runs in Revit say what happens, it does the same: no arc
goes through three points on a line, an edge's curve has no references, a new line has none before Regenerate, walls miter
only when they are committed, a wall's exterior is on the left of the direction it is drawn in until it is flipped, and an
error at commit goes to the failures preprocessor. Everything else is a choice.

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
import copy
import math

try:
    from tests.support import revit_families, revit_numbers, revit_views
except ImportError:         # on IronPython, with this folder on the path
    import revit_families
    import revit_numbers
    import revit_views

Element, ElementId, plain = revit_views.Element, revit_views.ElementId, revit_views.plain
XYZ, NONE, Names, Parameter = revit_families.XYZ, revit_families.NONE, revit_numbers.Names, revit_numbers.Parameter
Phase = revit_families.Phase
SHORT = 1.0 / 384.0             # Revit's own tolerance is about 1/32 inch


class ArgumentException(Exception):
    pass


class InvalidOperationException(Exception):
    pass


class RegenerationFailedException(InvalidOperationException):
    pass


def _angle_to(self, other):
    return math.acos(max(-1.0, min(1.0, self.DotProduct(other) / (self.GetLength() * other.GetLength()))))


XYZ.AngleTo = _angle_to


class UV(object):
    def __init__(self, u=0.0, v=0.0):
        self.U, self.V = u, v


# -- curves ------------------------------------------------------------------------------------

class Curve(object):
    IsBound, IsClosed, IsCyclic, owner = True, False, False, None

    def Clone(self):
        made = copy.copy(self)
        made.owner = None
        return made

    def Project(self, point):
        """The nearest point: searched for, and then closed in on."""
        low, high = self.GetEndParameter(0), self.GetEndParameter(1)
        step = (high - low) / 200.0

        def away(raw):
            return self.Evaluate(min(high, max(low, raw)), False).DistanceTo(point)
        best = min((low + step * index for index in range(201)), key=away)
        while step > 1e-13 * max(1.0, abs(high)):
            best, step = min((best, best - step, best + step), key=away), step * 0.6
        best = min(high, max(low, best))
        return plain(Parameter=best, XYZPoint=self.Evaluate(best, False), Distance=away(best))

    def Intersect(self, other, how):
        """Until 2025 ``how`` is a box for the points, and from 2026 on it says how much to work out."""
        points, stretches = meeting(self, other)
        same = bool(stretches) and abs(self.Length - other.Length) < 1e-9 and [raw for raw, _ in stretches[0]] == [
            self.GetEndParameter(0), self.GetEndParameter(1)]
        relation = "Equal" if same else "Overlap" if points else "Subset" if stretches else "Disjoint"
        if hasattr(how, "Value"):
            how.Value = [plain(XYZPoint=point, UVPoint=UV(raw, other.Project(point).Parameter)) for raw, point in points] or None if not same else None
            return relation
        found = [plain(Type="Intersection", FirstParameter=raw, SecondParameter=other.Project(point).Parameter, Point=point) for raw, point in points]
        for start, end in stretches:
            found += [plain(Type=kind, FirstParameter=raw, SecondParameter=other.Project(point).Parameter, Point=point)
                      for kind, (raw, point) in (("IntervalStart", start), ("IntervalEnd", end))]
        return plain(Result=relation, GetOverlaps=staticmethod(lambda: found))

    def GetEndPoint(self, end):
        return self.Evaluate(self.GetEndParameter(end), False)

    def ComputeRawParameter(self, part):
        return self.GetEndParameter(0) + part * (self.GetEndParameter(1) - self.GetEndParameter(0))

    def Tessellate(self):
        return [self.Evaluate(self.ComputeRawParameter(index / 16.0), False) for index in range(17)]

    @property
    def Reference(self):
        return self._reference("curve")

    def GetEndPointReference(self, end):
        return self._reference("end {0}".format(end))

    def _reference(self, what):
        """Only the curve of an element in the project has references, and only once Revit has regenerated."""
        if self.owner is None or not self.owner.Document.regenerated:
            return None
        return Reference(self.owner, what)


class Reference(object):
    def __init__(self, element, what):
        self.ElementId, self.what = element.Id, what

    def EqualTo(self, other):
        return self.ElementId == other.ElementId and self.what == other.what


class Line(Curve):
    def __init__(self, start, end):
        self.start, self.end = start, end
        self.Length = start.DistanceTo(end)

    @staticmethod
    def CreateBound(start, end):
        if start.DistanceTo(end) < SHORT:
            raise ArgumentException("Curve length is too small for Revit's tolerance.")
        return Line(start, end)

    def GetEndParameter(self, end):
        return self.Length * end

    def MakeBound(self, start, end):
        self.__init__(self.Evaluate(start, False), self.Evaluate(end, False))

    def Evaluate(self, raw, normalized):
        return self.start + (self.end - self.start) * (raw if normalized else raw / self.Length)

    def ComputeDerivatives(self, parameter, normalized):
        point = self.Evaluate(self.ComputeRawParameter(parameter) if normalized else parameter, False)
        return plain(Origin=point, BasisX=(self.end - self.start) * (1.0 if normalized else 1.0 / self.Length), BasisY=XYZ())

    def Distance(self, point):
        way = self.end - self.start
        part = max(0.0, min(1.0, (point - self.start).DotProduct(way) / way.DotProduct(way)))
        return (self.start + way * part).DistanceTo(point)


class Round(Curve):
    """What arcs and ellipses share."""
    IsCyclic, Period = True, 2 * math.pi

    def __init__(self, center, start, end, x, y):
        self.Center, self.XDirection, self.YDirection, self.Normal = center, x, y, x.CrossProduct(y)
        self.MakeBound(start, end)

    @property
    def IsClosed(self):
        return self.angles[1] - self.angles[0] > 2 * math.pi - 1e-9

    @property
    def IsBound(self):              # Revit draws a circle as an arc without ends
        return not self.IsClosed

    def GetEndPoint(self, end):
        if not self.IsBound:
            raise InvalidOperationException("The input curve is not bound.")
        return Curve.GetEndPoint(self, end)

    def GetEndParameter(self, end):
        return self.angles[end]


class Ellipse(Round):
    def __init__(self, center, across, up, start, end, x, y):
        self.RadiusX, self.RadiusY = across, up
        Round.__init__(self, center, start, end, x, y)

    def MakeBound(self, start, end):
        self.angles = start, end
        points = [self.Evaluate(start + (end - start) * index / 400.0, False) for index in range(401)]
        self.Length = sum(a.DistanceTo(b) for a, b in zip(points, points[1:]))

    def Evaluate(self, raw, normalized):
        raw = self.ComputeRawParameter(raw) if normalized else raw
        return self.Center + self.XDirection * (self.RadiusX * math.cos(raw)) + self.YDirection * (self.RadiusY * math.sin(raw))

    def ComputeDerivatives(self, parameter, normalized):
        return plain(Origin=self.Evaluate(parameter, False), BasisX=self.YDirection * (self.RadiusY * math.cos(parameter)) - self.XDirection * (
            self.RadiusX * math.sin(parameter)))


class Arc(Round):
    def __init__(self, center, radius, start, end, x, y):
        self.Radius = radius
        Round.__init__(self, center, start, end, x, y)

    def MakeBound(self, start, end):
        self.angles, self.Length = (start, end), self.Radius * (end - start)

    @staticmethod
    def Create(*given):
        if len(given) == 6:
            return Arc(*given)
        start, end, middle = given
        first, second = middle - start, end - start
        normal = first.CrossProduct(second)
        if normal.GetLength() < 1e-9 * max(1.0, second.GetLength() ** 2):
            raise ArgumentException("The three points are on a line.")
        square = 2.0 * normal.DotProduct(normal)
        center = start + (normal.CrossProduct(first) * second.DotProduct(second) + second.CrossProduct(normal) * first.DotProduct(first)) * (1.0 / square)
        radius, normal = center.DistanceTo(start), normal.Normalize()
        x = (start - center).Normalize()
        y = normal.CrossProduct(x)
        arc = Arc(center, radius, 0.0, 1.0, x, y)
        return Arc(center, radius, 0.0, arc._angle(end), x, y)

    def _angle(self, point):
        """From the arc's own start, counterclockwise about its normal, in [0, 2 pi)."""
        way = point - self.Center
        return math.atan2(way.DotProduct(self.YDirection), way.DotProduct(self.XDirection)) % (2 * math.pi)

    def Evaluate(self, raw, normalized):
        raw = self.ComputeRawParameter(raw) if normalized else raw
        return self.Center + (self.XDirection * math.cos(raw) + self.YDirection * math.sin(raw)) * self.Radius

    def ComputeDerivatives(self, parameter, normalized):
        raw = self.ComputeRawParameter(parameter) if normalized else parameter
        scale = self.Radius * (self.angles[1] - self.angles[0] if normalized else 1.0)
        return plain(Origin=self.Evaluate(raw, False), BasisX=(self.YDirection * math.cos(raw) - self.XDirection * math.sin(raw)) * scale)

    def Distance(self, point):
        turn = self._angle(point)
        if self.angles[0] <= turn <= self.angles[1]:
            return abs(point.DistanceTo(self.Center) - self.Radius)
        return min(point.DistanceTo(self.GetEndPoint(end)) for end in (0, 1))


class NurbSpline(Curve):
    """A Bezier curve. Its own parameter runs from 0 to 3, so that a normalized one can't be taken for it."""

    def __init__(self, *points):
        self.points = self.CtrlPoints = self.ControlPoints = list(points)
        self.IsClosed = points[0].DistanceTo(points[-1]) < 1e-9

    @property
    def Knots(self):
        return [0.0] * len(self.points) + [3.0] * len(self.points)

    Parameters = Knots

    def ComputeNormalizedParameter(self, raw):
        return raw / 3.0

    def GetEndParameter(self, end):
        return 3.0 * end

    @staticmethod
    def _at(points, part):
        while len(points) > 1:
            points = [a * (1.0 - part) + b * part for a, b in zip(points, points[1:])]
        return points[0]

    def _slopes(self, points):
        return [(b - a) * ((len(points) - 1) / 3.0) for a, b in zip(points, points[1:])]

    def MakeBound(self, start, end):
        """The same curve between these two, by de Casteljau's rule."""
        def cut(points, part):
            left, right = [], []
            while points:
                left.append(points[0])
                right.insert(0, points[-1])
                points = [a * (1.0 - part) + b * part for a, b in zip(points, points[1:])]
            return left, right
        rest = cut(self.points, start / 3.0)[1] if start > 0 else self.points
        NurbSpline.__init__(self, *(cut(rest, (end - start) / (3.0 - start))[0] if end < 3.0 else rest))

    @property
    def Length(self):
        points = [self.Evaluate(index * 3.0 / 400.0, False) for index in range(401)]
        return sum(a.DistanceTo(b) for a, b in zip(points, points[1:]))

    def Evaluate(self, raw, normalized):
        return self._at(self.points, raw / 3.0)

    def ComputeDerivatives(self, parameter, normalized):
        part, first = parameter / 3.0, self._slopes(self.points)
        return plain(Origin=self._at(self.points, part), BasisX=self._at(first, part), BasisY=self._at(self._slopes(first), part))


class HermiteSpline(NurbSpline):
    pass


# -- where two curves meet ---------------------------------------------------------------------

def meeting(first, second):
    """([(parameter on the first, point)], [(start, end)] of stretches where they run along each other, the same way)."""
    if isinstance(first, Line) and isinstance(second, Line):
        way, other = (first.end - first.start).Normalize(), (second.end - second.start).Normalize()
        if way.CrossProduct(other).GetLength() < 1e-9:
            if (second.start - first.start).CrossProduct(way).GetLength() > 1e-9:
                return [], []
            low, high = sorted((point - first.start).DotProduct(way) for point in (second.start, second.end))
            return _stretch(first, max(0.0, low), min(first.Length, high))
    if type(first) is Arc and type(second) is Arc and first.Center.DistanceTo(second.Center) < 1e-9 and abs(first.Radius - second.Radius) < 1e-9:
        points, stretches = [], []
        low = first._angle(second.Evaluate(second.angles[0 if first.Normal.DotProduct(second.Normal) > 0 else 1], False))
        for turn in (-1, 0, 1):
            start = low + turn * 2 * math.pi
            more = _stretch(first, max(first.angles[0], start), min(first.angles[1], start + second.angles[1] - second.angles[0]))
            points, stretches = points + more[0], stretches + more[1]
        return points, stretches
    return _crossings(first, second), []


def _stretch(curve, start, end):
    if end - start < -1e-9:
        return [], []
    ends = (start, curve.Evaluate(start, False)), (end, curve.Evaluate(end, False))
    return ([ends[0]], []) if end - start < 1e-9 else ([], [ends])


def _crossings(first, second, pieces=48):
    """Newton's method from every place where two short chords come close."""
    def chords(curve):
        low, high = curve.GetEndParameter(0), curve.GetEndParameter(1)
        raws = [low + (high - low) * index / float(pieces) for index in range(pieces + 1)]
        points = [curve.Evaluate(raw, False) for raw in raws]
        return [((a + b) / 2.0, (p + q) * 0.5, p.DistanceTo(q)) for a, b, p, q in zip(raws, raws[1:], points, points[1:])]
    found, others = [], chords(second)
    for raw, middle, size in chords(first):
        for other, across, length in others:
            if middle.DistanceTo(across) < 0.6 * (size + length):
                met = _close_in(first, second, raw, other)
                if met is not None and all(met[1].DistanceTo(point) > 1e-7 for _, point in found):
                    found.append(met)
    return sorted(found, key=lambda each: each[0])


def _close_in(first, second, raw, other):
    spans = [(curve.GetEndParameter(0), curve.GetEndParameter(1)) for curve in (first, second)]
    for _ in range(60):
        gap = first.Evaluate(raw, False) - second.Evaluate(other, False)
        if gap.GetLength() < 1e-12:
            break
        one = first.ComputeDerivatives(raw, False).BasisX
        two = second.ComputeDerivatives(other, False).BasisX
        a, b, c = one.DotProduct(one), -one.DotProduct(two), two.DotProduct(two)
        e, f, whole = -one.DotProduct(gap), two.DotProduct(gap), a * c - b * b
        if whole < 1e-14 * a * c:
            break
        raw, other = raw + (e * c - b * f) / whole, other + (a * f - b * e) / whole
        raw, other = [min(high + 0.01, max(low - 0.01, value)) for value, (low, high) in zip((raw, other), spans)]
    raw, other = [min(high, max(low, value)) for value, (low, high) in zip((raw, other), spans)]
    point = first.Evaluate(raw, False)
    return (raw, point) if point.DistanceTo(second.Evaluate(other, False)) < 1e-8 else None


# -- lines in the project ----------------------------------------------------------------------

class CurveElement(Element):
    kind = None

    def __init__(self, doc, curve, view=None, plane=None):
        Element.__init__(self, doc, "Lines")
        self.GeometryCurve, curve.owner = curve, self
        self.OwnerViewId, self.SketchPlane, self.LineStyle = view.Id if view is not None else NONE, plane, doc.styles[0]
        self.Pinned, self.GroupId, self.IsValidObject, self.Category = False, NONE, True, doc.category("OST_Lines")
        self.attached, self.IsReferenceLine, self.Parameters, self.DesignOption = [], False, [], None
        self.settings = {"IS_VISIBLE_PARAM": Parameter("Visible", 1), "GEOM_VISIBILITY_PARAM": Parameter("Visibility", 57406),
                         "ELEM_PARTITION_PARAM": Parameter("Workset", doc.active_workset)}
        for parameter in self.settings.values():
            parameter.AsInteger = lambda parameter=parameter: parameter.value
        self.Subcategory, self.IsDrawnInForeground, self.ReferenceType, self.visibility = None, False, "NotAReference", "as drawn"
        self.CurveElementType, self.SupportsTangentLocks, self.tangent_locks = type(self).__name__, True, (False, False)

    def HasTangentLocks(self, end):
        return self.tangent_locks[end]

    def GetDependentElements(self, wanted):
        return [self.Id] + [element.Id for element in self.attached]

    def get_Parameter(self, which):
        found = [parameter for parameter in self.Parameters if parameter.Definition is which]
        return found[0] if found else self.settings.get(which) if not hasattr(which, "Name") else None

    @property
    def WorksetId(self):
        return plain(IntegerValue=self.settings["ELEM_PARTITION_PARAM"].value)

    def GetVisibility(self):
        return self.visibility

    def SetVisibility(self, value):
        self.visibility = value


class DetailCurve(CurveElement):
    pass


class ModelCurve(CurveElement):
    def ChangeToReferenceLine(self):
        self.IsReferenceLine, self.CurveElementType = True, "ReferenceLine"


class SymbolicCurve(CurveElement):
    pass


class Thing(Element):
    """Something that can hang on a line: a tag, a constraint, a face."""

    def __init__(self, doc, name, built_in):
        Element.__init__(self, doc, name)
        self.Category = doc.category(built_in) if built_in else None


class Dimension(Element):
    def __init__(self, doc, name="Linear"):
        Element.__init__(self, doc, name)
        self.Category, self.DimensionType, self.Suffix = doc.category("OST_Dimensions"), None, ""


class SketchPlane(Element):
    def __init__(self, doc, origin=None, x=None, y=None):
        Element.__init__(self, doc, "Plane")
        self.Category = doc.category("OST_SketchLines")
        x, y = x or XYZ(1), y or XYZ(0, 1)
        self.plane = plain(Origin=origin or XYZ(), XVec=x, YVec=y, Normal=x.CrossProduct(y))

    def GetPlane(self):
        return self.plane


class ViewPlan(Element):
    def __init__(self, doc, name, level=None, right=None, up=None):
        Element.__init__(self, doc, name)
        self.GenLevel, self.RightDirection, self.UpDirection, self.Origin = level, right or XYZ(1), up or XYZ(0, 1), XYZ()
        self.ViewDirection = self.RightDirection.CrossProduct(self.UpDirection)


# -- walls -------------------------------------------------------------------------------------

class Level(Element):
    def __init__(self, doc, name, height):
        Element.__init__(self, doc, name)
        self.ProjectElevation = height


class WallType(Element):
    """``core`` is how far the core's faces are from the finish faces, outside and inside, in feet."""

    def __init__(self, doc, name, width, core=(0.0, 0.0), kind="Basic"):
        Element.__init__(self, doc, name)
        self.Width, self.core, self.Kind, self.varies = width, core, kind, False

    def GetCompoundStructure(self):
        if self.core is None:
            return None
        half, (outside, inside) = self.Width / 2.0, self.core
        offsets = {"WallCenterline": 0.0, "CoreCenterline": (inside - outside) / 2.0, "FinishFaceExterior": half, "FinishFaceInterior": -half,
                   "CoreExterior": half - outside, "CoreInterior": inside - half}

        def offset(line):
            if self.varies:
                raise InvalidOperationException("The structure is not vertically homogeneous.")
            return offsets[line]
        return plain(GetOffsetForLocationLine=staticmethod(offset))


class Face(object):
    def __init__(self, reference, curve, box):
        self.Reference, self.curve, self.box = reference, curve, box
        self.Area = curve.Length * (box[1] - box[0])
        self.EdgeLoops = []

    def Project(self, point):
        nearest = min((self.curve.Evaluate(self.curve.ComputeRawParameter(index / 400.0), False) for index in range(401)),
                      key=lambda other: math.hypot(other.X - point.X, other.Y - point.Y))
        nearest = XYZ(nearest.X, nearest.Y, point.Z)
        return plain(Distance=nearest.DistanceTo(point), XYZPoint=nearest)

    def GetBoundingBox(self):
        return plain(Min=UV(0.0, self.box[0]), Max=UV(1.0, self.box[1]))

    def Evaluate(self, uv):
        return self.curve.Evaluate(self.curve.ComputeRawParameter(uv.U), False)


class CylindricalFace(Face):
    pass


class PlanarFace(Face):
    pass


class Edge(object):
    def __init__(self, wall, what, curve):
        self.curve, self.what = curve, what
        self.Reference = Reference(wall, what)
        self.wall = wall

    def AsCurve(self):
        return self.curve               # which has no owner, and so no references

    def GetEndPointReference(self, end):
        return None if self.wall.Document.hides_ends else Reference(self.wall, "{0} end {1}".format(self.what, end))


class Solid(object):
    Volume = 1.0

    def __init__(self, faces, edges):
        self.Faces, self.Edges = faces, edges


class Wall(Element):
    """On its centerline whatever its location line says. The exterior is on the left of the way it is drawn until it is flipped."""

    def __init__(self, doc, curve, wall_type, level, height, offset):
        Element.__init__(self, doc, wall_type._name)
        self.WallType, self.IsValidObject, self.flipped, self.shift = wall_type, True, False, 0.0
        self.Location = plain(Curve=curve)
        self.settings = {"WALL_KEY_REF_PARAM": Parameter("Location Line", 0), "WALL_HEIGHT_TYPE": Parameter("Top Constraint", NONE),
                         "WALL_TOP_OFFSET": Parameter("Top Offset", 0.0)}
        self.bottom, self.height, self.joins = level.ProjectElevation + offset, height, [True, True]
        self.Category = doc.category("OST_Walls")

    @staticmethod
    def Create(doc, curve, type_id, level_id, height, offset, flip, structural):
        if doc.refuses_walls:
            raise InvalidOperationException(doc.refuses_walls)
        return Wall(doc, curve, doc.GetElement(type_id), doc.GetElement(level_id), height, offset)

    def get_Parameter(self, which):
        return self.settings.get(which)

    def Flip(self):
        self.flipped = not self.flipped

    @property
    def Orientation(self):
        way = self.Location.Curve.ComputeDerivatives(0.0, True).BasisX.Normalize()
        return XYZ(-way.Y, way.X) * (-1.0 if self.flipped else 1.0)

    def _face(self, outside):
        """The curve of one side, at the bottom of the wall."""
        left = (self.WallType.Width / 2.0) * (1.0 if outside != self.flipped else -1.0) + self.shift
        curve, z = self.Location.Curve, self.bottom
        if isinstance(curve, Line):
            way = (curve.end - curve.start).Normalize()
            aside = XYZ(-way.Y, way.X) * left
            return Line(XYZ(curve.start.X, curve.start.Y, z) + aside, XYZ(curve.end.X, curve.end.Y, z) + aside)
        radius = curve.Radius - left * (1.0 if curve.Normal.Z > 0 else -1.0)
        return Arc(XYZ(curve.Center.X, curve.Center.Y, z), radius, curve.angles[0], curve.angles[1], curve.XDirection, curve.YDirection)

    def faces(self):
        """{"Exterior": face, "Interior": face}, each with its bottom and top edge."""
        found = {}
        for side in ("Exterior", "Interior"):
            curve = self._face(side == "Exterior")
            face = (CylindricalFace if isinstance(curve, Arc) else PlanarFace)(Reference(self, side), curve, (self.bottom, self.bottom + self.height))
            top = curve
            if isinstance(curve, Arc):
                top = Arc(curve.Center + XYZ(0, 0, self.height), curve.Radius, curve.angles[0], curve.angles[1], curve.XDirection, curve.YDirection)
            pieces = [curve]
            if self.Document.splits_edges and isinstance(curve, Arc):
                middle = sum(curve.angles) / 2.0
                pieces = [Arc(curve.Center, curve.Radius, a, b, curve.XDirection, curve.YDirection)
                          for a, b in ((curve.angles[0], middle), (middle, curve.angles[1]))]
            edges = [Edge(self, "{0} bottom {1}".format(side, index), piece) for index, piece in enumerate(pieces)]
            face.EdgeLoops = [edges + [Edge(self, side + " top", top)]]
            found[side] = face
        return found

    def GetGeometryObjectFromReference(self, reference):
        return self.faces()[reference.what]

    def get_Geometry(self, options):
        if getattr(options, "View", None) is not None and self.Document.shows is not None:
            return self.Document.shows(self)
        faces = list(self.faces().values())
        return [Solid(faces, [edge for face in faces for edge in face.EdgeLoops[0]])]

    def get_BoundingBox(self, view):
        return plain(Min=XYZ(0, 0, self.bottom), Max=XYZ(0, 0, self.bottom + self.height))


def _disallow(wall, end):
    wall.joins[end] = False


# -- dimensions --------------------------------------------------------------------------------

class DimensionType(Element):
    def __init__(self, doc, name, style):
        Element.__init__(self, doc, name)
        self.StyleType = style


class RadialDimension(Dimension):
    @staticmethod
    def Create(doc, view, reference, diameter):
        return _dimension(doc, RadialDimension, view, reference)


class ArcLengthDimension(Dimension):
    @staticmethod
    def Create(doc, view, arc, reference, ends):
        if len(ends) != 2 or None in ends or not isinstance(arc, Arc):
            raise ArgumentException("The references do not intersect the ends of the arc.")
        made = _dimension(doc, ArcLengthDimension, view, reference)
        made.arc, made.ends = arc, ends
        return made


def _dimension(doc, kind, view, reference):
    if reference is None or view is None:
        raise ArgumentException("The reference is not valid.")
    if doc.refuses_dimensions:
        raise InvalidOperationException(doc.refuses_dimensions)
    made = kind(doc)
    made.reference, made.view = reference, view
    return made


# -- the document ------------------------------------------------------------------------------

class FamilyManager(object):
    """``drives`` is [(element, parameter, family parameter)]."""

    def __init__(self):
        self.drives, self.refuses = [], False

    def GetAssociatedFamilyParameter(self, parameter):
        found = [driver for driven, driver in self.drives if driven is parameter]
        return found[0] if found else None

    def AssociateElementParameterToFamilyParameter(self, parameter, driver):
        if self.refuses:
            raise InvalidOperationException("The parameter can't be associated.")
        self.drives.append((parameter, driver))


class Document(revit_views.Document):
    """``failures`` are [("Error" or "Warning", text)] that the next commit reports. ``refuses_walls`` and
    ``refuses_dimensions`` are Revit's messages for them. ``moves_walls`` shifts each new wall, in feet. ``splits_edges`` and
    ``hides_ends`` make a wall's edges harder to dimension, and ``shows(wall)`` is its geometry in a view, where that is not
    all of it. ``at_commit(name)`` is called just before a transaction ends. ``goes_too`` is deleted along with a line, unannounced."""

    def __init__(self, title="Harbor Library", family=False, unit="feetFractionalInches"):
        revit_views.Document.__init__(self, title)
        self.IsFamilyDocument, self.categories, self.quiet, self.failures = family, {}, [], []
        self.last_id, self.active_workset, self.IsWorkshared, self.edited_option, self.borrowed = 1000, 1, False, NONE, []
        self.refuses_walls = self.refuses_dimensions = self.at_commit = None
        self.shows, self.moves_walls, self.splits_edges, self.hides_ends, self.regenerated, self.goes_too = None, 0.0, False, False, True, []
        self.Application = plain(DocumentChanged=revit_families.Event(), ShortCurveTolerance=SHORT)
        self.unit, self.ActiveView, self.default_wall = unit, None, None
        self.styles = [Element(self, name) for name in ("Thin Lines", "Medium Lines")]
        self.FamilyManager = FamilyManager()
        self.Create = plain(NewDetailCurve=staticmethod(self._detail), NewModelCurve=staticmethod(self._model))
        self.FamilyCreate = plain(NewDetailCurve=staticmethod(self._detail), NewModelCurve=staticmethod(self._model),
                                  NewSymbolicCurve=staticmethod(lambda curve, plane: self._line(SymbolicCurve, curve, plane=plane)))

    def add(self, element):
        self.last_id += 1               # an id is never used again
        self.elements[self.last_id] = element
        return ElementId(self.last_id)

    def _line(self, kind, curve, **where):
        self.regenerated = False
        made = kind(self, curve, **where)
        if self.IsFamilyDocument:
            made.Parameters = [Parameter("Visible", 1)]
        return made

    def _detail(self, view, curve):
        return self._line(DetailCurve, curve, view=view)

    def _model(self, curve, plane):
        return self._line(ModelCurve, curve, plane=plane)

    @property
    def DisplayUnitSystem(self):
        return "IMPERIAL" if self.unit.startswith("feet") else "METRIC"

    def GetUnits(self):
        type_id = plain(TypeId="autodesk.unit.unit:{0}-1.0.1".format(self.unit))
        return plain(GetFormatOptions=staticmethod(lambda spec: plain(GetUnitTypeId=staticmethod(lambda: type_id))))

    def GetDefaultElementTypeId(self, group):
        return self.default_wall.Id if self.default_wall is not None else NONE

    def category(self, built_in):
        if built_in not in self.categories:
            self.categories[built_in] = revit_numbers.Category(built_in[len("OST_"):], built_in)
        return self.categories[built_in]

    def Regenerate(self):
        self.regenerated = True
        for wall in [element for element in self.all() if isinstance(element, Wall)]:
            wall.shift = self.moves_walls

    def Delete(self, which):
        """One element with what hangs on it, or a list of them."""
        gone = []
        for key in [which] if isinstance(which, ElementId) else which:
            element = self.elements[key.Value]
            self.events.append("delete " + element._name)
            gone += [element] + list(getattr(element, "attached", ())) + self.goes_too
        for element in gone:
            self.elements.pop(element.Id.Value, None)
            element.IsValidObject = False
        return [element.Id for element in gone]

    def snapshot(self):
        def state(element):
            return dict(element.__dict__), [(each, each.value) for each in getattr(element, "settings", {}).values()]
        return dict((key, (element, state(element))) for key, element in self.elements.items())

    def restore(self, saved):
        self.elements = dict((key, element) for key, (element, _) in saved.items())
        for element, (values, settings) in saved.values():
            element.__dict__.clear()
            element.__dict__.update(values)
            for parameter, value in settings:
                parameter.value = value


class Message(object):
    def __init__(self, severity, text):
        self.severity, self.text = severity, text

    def GetSeverity(self):
        return self.severity

    def GetDescriptionText(self):
        return self.text


class Transaction(revit_views.Transaction):
    preprocessor = None

    def GetFailureHandlingOptions(self):
        return plain(SetForcedModalHandling=staticmethod(self.doc.modal.append), SetClearAfterRollback=staticmethod(self.doc.quiet.append),
                     SetFailuresPreprocessor=staticmethod(self._keep))

    def _keep(self, preprocessor):
        self.preprocessor = preprocessor

    def Commit(self):
        messages = [getattr(self.doc, "message", Message)(*failure) for name, failure in self.doc.failures if name == self.name]
        self.doc.regenerated = True
        if self.doc.at_commit:
            self.doc.at_commit(self.name)
        accessor = plain(GetFailureMessages=staticmethod(lambda: messages), DeleteWarning=staticmethod(messages.remove))
        if self.preprocessor is not None and self.preprocessor.PreprocessFailures(accessor) == "ProceedWithRollBack":
            self.doc.restore(self.saved)
            self._end("refused")
            return "RolledBack"
        return revit_views.Transaction.Commit(self)


class Collector(object):
    """Of the project, or of a view. ``out_of_view`` on an element keeps it out of every view."""

    def __init__(self, doc, view_id=None):
        self.elements = [element for element in doc.all() if view_id is None or not getattr(element, "out_of_view", False)]

    def OfClass(self, kind):
        return [element for element in self.elements if isinstance(element, kind)]


class Box(object):
    """clr.StrongBox, for what a method gives back beside its result."""

    def __init__(self):
        self.Value = None


def modules(doc, alerts=None, dimensions=True, overlaps=True):
    """{name: module} for sys.modules: the Revit API, and pyrevit with this document active. ``dimensions`` is False for a
    Revit before 2025, and ``overlaps`` for one before 2026."""
    found = revit_families.modules(doc, alerts)
    db = found["Autodesk.Revit.DB"]
    for kind in (Line, Arc, Ellipse, NurbSpline, HermiteSpline, CurveElement, DetailCurve, ModelCurve, SymbolicCurve, Dimension, SketchPlane, Level,
                 WallType, Wall, CylindricalFace, PlanarFace, Solid, DimensionType, Reference, Transaction, UV):
        setattr(db, kind.__name__, kind)
    db.CheckoutStatus, db.WorksharingUtils = Names(), plain(GetCheckoutStatus=staticmethod(
        lambda doc, key: "OwnedByOtherUser" if key in doc.borrowed else "NotOwned"))
    db.Element, db.DesignOption = Element, plain(GetActiveDesignOptionId=staticmethod(lambda doc: doc.edited_option))
    if overlaps:
        db.CurveIntersectResult, db.CurveIntersectResultOption, db.CurveOverlapPointType = object, Names(), Names()
    else:
        db.IntersectionResultArray, found["clr"].StrongBox = object, revit_views.Generic(Box)
    if dimensions:
        db.RadialDimension, db.ArcLengthDimension = RadialDimension, ArcLengthDimension
    for name in ("BuiltInCategory", "BuiltInParameter", "WallLocationLine", "WallKind", "ShellLayerType", "DimensionStyleType",
                 "CurveElementType", "SetComparisonResult", "ElementTypeGroup", "DisplayUnit", "FailureSeverity", "FailureProcessingResult"):
        setattr(db, name, Names())
    db.SpecTypeId, db.IFailuresPreprocessor, db.FilteredElementCollector = plain(Length="length"), object, Collector
    db.Options = type("Options", (object,), {})
    db.HostObjectUtils = plain(GetSideFaces=staticmethod(lambda wall, side: [wall.faces()[side].Reference]))
    db.WallUtils = plain(DisallowWallJoinAtEnd=staticmethod(_disallow))
    exceptions = found["Autodesk.Revit.Exceptions"]
    exceptions.ArgumentException, exceptions.InvalidOperationException = ArgumentException, InvalidOperationException
    exceptions.RegenerationFailedException = RegenerationFailedException
    for name in ("CorruptModelException", "ModificationForbiddenException", "ModificationOutsideTransactionException"):
        setattr(exceptions, name, type(name, (InvalidOperationException,), {}))
    found["Autodesk.Revit"].Exceptions = exceptions
    generic = revit_families.types.ModuleType("System.Collections.Generic")
    generic.List = revit_views.Generic(list)
    found["System.Collections"], found["System.Collections.Generic"] = revit_families.types.ModuleType("System.Collections"), generic
    return found


# -- projects to work on -----------------------------------------------------------------------

def _library(doc):
    levels = [Level(doc, name, height) for name, height in (("Level 1", 0.0), ("Level 2", 14.0), ("Roof", 27.5))]
    thin = WallType(doc, u"Interior - 4 7/8\" Partition", 0.40625, (0.052, 0.052))
    WallType(doc, u"Möbel - 6\"", 0.5, (0.1, 0.0))
    WallType(doc, "Storefront", 0.1, None)
    WallType(doc, "Curtain Wall", 0.0, None, kind="Curtain")
    doc.default_wall = thin
    for name, style in (("Radius - 3/32\"", "Radial"), ("Arc Length", "ArcLength"), ("Linear", "Linear")):
        DimensionType(doc, name, style)
    return levels


def project(kind="detail", unit="feetFractionalInches"):
    """A plan with one S-shaped spline, about 30 feet long. Returns (doc, the spline)."""
    doc = Document(unit=unit)
    levels = _library(doc)
    view = doc.ActiveView = ViewPlan(doc, "Level 1", levels[0])
    curve = NurbSpline(XYZ(0, 0), XYZ(8, 14), XYZ(16, -14), XYZ(28, 6))
    if kind == "detail":
        return doc, DetailCurve(doc, curve, view=view)
    return doc, ModelCurve(doc, curve, plane=SketchPlane(doc))


def family():
    """A family with a symbolic spline. Returns (doc, the spline)."""
    doc = Document("Counter", family=True)
    doc.ActiveView = ViewPlan(doc, "Ref. Level")
    made = SymbolicCurve(doc, NurbSpline(XYZ(0, 0), XYZ(2, 3), XYZ(4, 3), XYZ(6, 0)), plane=SketchPlane(doc))
    made.Parameters = [Parameter("Visible", 1)]
    return doc, made
