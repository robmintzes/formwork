# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that Renumber Along Path uses: a sheet with viewports, a plan with rooms and doors.

It runs the tool's real Python in tests, in the browser preview and on pyRevit's IronPython. It is not evidence
about Revit. Where Autodesk's documentation or the source tool's live runs say what happens, it does the same: a
sheet refuses a detail number that another viewport on it has, a door's rooms are asked for by phase, moving a
viewport moves its box and its label by the same amount, projecting the center of an arc on it is refused, and a
rolled-back transaction restores the project. Everything else is a choice.

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
import math

try:
    from tests.support import revit_families, revit_views
except ImportError:         # on IronPython, with this folder on the path
    import revit_families
    import revit_views

Element, ElementId, plain = revit_views.Element, revit_views.ElementId, revit_views.plain
XYZ, NONE = revit_families.XYZ, revit_families.NONE

NUMBERS = {"OST_Doors": -2000023, "OST_Rooms": -2000160, "OST_Walls": -2000011, "OST_Casework": -2001000, "OST_Viewports": -2000510,
           "OST_Lines": -2000051, "OST_Dimensions": -2000260, "OST_ScheduleGraphics": -2000570, "OST_Furniture": -2000080}


# -- curves ------------------------------------------------------------------------------------

class Measured(object):
    """What the tool asks of a curve beyond its points: ends, length, and the nearest point on it, by sampling."""

    IsClosed, IsBound = False, True

    def GetEndPoint(self, index):
        return self.Evaluate(float(index), True)

    @property
    def Length(self):
        return self.ApproximateLength

    def ComputeNormalizedParameter(self, parameter):
        return parameter

    def Project(self, point):
        def distance(at):
            return self.Evaluate(at, True).DistanceTo(point)
        steps = [index / 400.0 for index in range(401)]
        best = min(steps, key=distance)
        low, high = max(0.0, best - 1 / 400.0), min(1.0, best + 1 / 400.0)
        for _ in range(60):
            third = (high - low) / 3.0
            if distance(low + third) <= distance(high - third):
                high -= third
            else:
                low += third
        best = min((0.0, 1.0, (low + high) / 2.0), key=distance)
        return plain(Parameter=best, Distance=distance(best))


class Line(Measured, revit_families.Line):
    pass


class Arc(Measured, revit_families.Arc):
    """From angle 0, counterclockwise. ``sweep`` in radians; a whole circle is closed."""

    IsCyclic = True         # so is every arc in Revit, open or not

    def __init__(self, center, radius, sweep):
        revit_families.Arc.__init__(self, center, radius, sweep)
        self.IsClosed = sweep >= 2 * math.pi
        self.IsBound = not self.IsClosed

    def Project(self, point):
        if point.DistanceTo(self.center) < 1e-9:
            raise ValueError("The input point is the center of the arc.")
        return Measured.Project(self, point)


class Spline(Measured, revit_families.Curve):
    """A Bezier curve on its control points, which is the simplest curve that has some."""

    def __init__(self, *points):
        revit_families.Curve.__init__(self)
        self.CtrlPoints = list(points)

    def Evaluate(self, parameter, normalized):
        points = self.CtrlPoints
        while len(points) > 1:
            points = [a * (1.0 - parameter) + b * parameter for a, b in zip(points, points[1:])]
        return points[0]


# -- elements ----------------------------------------------------------------------------------

class Parameter(object):
    """One text parameter. ``check`` is called with a new value and raises when Revit would."""

    made = 0

    def __init__(self, name, value=None, read_only=False, storage="String", check=None, refuses=False, varies=True):
        Parameter.made += 1
        self.Id = ElementId(-Parameter.made)
        self.Definition, self.IsReadOnly, self.StorageType = plain(Name=name, VariesAcrossGroups=varies), read_only, storage
        self.value, self.check, self.refuses = value, check, refuses

    def AsString(self):
        return self.value

    def AsElementId(self):
        return self.value

    def Set(self, value):
        if self.IsReadOnly:
            raise ValueError("The parameter is read-only.")
        if self.refuses:
            return False
        if self.check:
            self.check(value)
        self.value = value
        return True


class Thing(Element):
    """Any element with a category, a place and text parameters."""

    NUMBERED_BY = "ALL_MODEL_MARK", "Mark"      # the built-in parameter Revit numbers it with, and its name
    DesignOption = None

    def __init__(self, doc, name, category, at=None, **parameters):
        Element.__init__(self, doc, name)
        self.Category = doc.category(category) if category else None
        self.Location = plain_location(at)
        self.Parameters = [Parameter(key.replace("_", " "), value) for key, value in parameters.items()]
        self.Pinned, self.IsValidObject, self.GroupId, self.OwnerViewId = False, True, NONE, NONE
        self.attached = []

    def GetParameters(self, name):
        return [parameter for parameter in self.Parameters if parameter.Definition.Name == name]

    def get_Parameter(self, parameter):
        """The first one made is the built-in one. A project can add another by the same name."""
        found = self.GetParameters(self.NUMBERED_BY[1]) if parameter == self.NUMBERED_BY[0] else ()
        return found[0] if found else None

    def get_BoundingBox(self, view):
        return getattr(self, "box", None)

    def GetDependentElements(self, wanted):
        return [self.Id] + [element.Id for element in self.attached]

    def text(self, name):
        return self.GetParameters(name)[0].AsString()


class LocationPoint(object):
    def __init__(self, point):
        self.Point = point


class LocationCurve(object):
    def __init__(self, curve):
        self.Curve = curve


def plain_location(at):
    if isinstance(at, XYZ):
        return LocationPoint(at)
    return LocationCurve(at) if at is not None else None


class CurveElement(Thing):
    def __init__(self, doc, curve, sheet=None):
        Thing.__init__(self, doc, "Detail Lines", "OST_Lines")
        self.GeometryCurve, self.ViewSpecific = curve, sheet is not None
        self.CurveElementType = "DetailCurve" if self.ViewSpecific else "ModelCurve"
        self.OwnerViewId = sheet.Id if sheet is not None else NONE


class FamilyInstance(Thing):
    SuperComponent = None


class Room(Thing):
    NUMBERED_BY = "ROOM_NUMBER", "Number"

    def __init__(self, doc, name, number, at, area=100.0, **parameters):
        Thing.__init__(self, doc, name, "OST_Rooms", at, Number=number, **parameters)
        self.Area = area

    @property
    def Number(self):
        return self.text("Number")


class Door(FamilyInstance):
    """``rooms`` maps a phase's name to (the room it opens into, the room it opens from)."""

    def __init__(self, doc, mark, at, into=None, out_of=None, **parameters):
        FamilyInstance.__init__(self, doc, "Single-Flush 3'-0\"", "OST_Doors", at, Mark=mark, Comments="", **parameters)
        self.rooms = {"New Construction": (into, out_of)}
        self.status = {}            # {a phase's name: its status}, where it isn't new

    def get_ToRoom(self, phase):
        return self.rooms.get(phase.Name, (None, None))[0]

    def get_FromRoom(self, phase):
        return self.rooms.get(phase.Name, (None, None))[1]

    def GetPhaseStatus(self, phase_id):
        return self.status.get(self.Document.GetElement(phase_id).Name, "New")


class Dimension(Element):
    pass


class IndependentTag(Element):
    pass


class ScheduleSheetInstance(Thing):
    pass


class PanelScheduleSheetInstance(Thing):
    """Not a kind of ScheduleSheetInstance, in Revit either."""


class SketchPlane(Thing):
    def __init__(self, doc, name):
        Thing.__init__(self, doc, name, "OST_SketchLines")


class ViewPlan(Thing):
    """A plan, or with ``up`` a section or an elevation."""

    def __init__(self, doc, name, phase, up=None):
        Thing.__init__(self, doc, name, None)
        self.phase, self.RightDirection, self.UpDirection = phase, XYZ(1, 0, 0), up or XYZ(0, 1, 0)

    def get_Parameter(self, parameter):
        return Parameter("Phase", self.phase.Id, storage="ElementId") if parameter == "VIEW_PHASE" and self.phase else None


class ViewSheet(Thing):
    def __init__(self, doc, name, number):
        Thing.__init__(self, doc, name, None)
        self.SheetNumber, self.viewports = number, []

    def GetAllViewports(self):
        return [viewport.Id for viewport in self.viewports]


class Outline(object):
    def __init__(self, low, high):
        self.MinimumPoint, self.MaximumPoint, self.IsEmpty = low, high, False


class Viewport(Thing):
    """``width`` and ``height`` in inches, and its label just under it. All places are inches on the sheet."""

    def __init__(self, sheet, view, number, left, bottom, width=8.0, height=6.0):
        doc = sheet.Document
        Thing.__init__(self, doc, "Viewport", "OST_Viewports")
        self.ViewId, self.SheetId = Element(doc, view).Id, sheet.Id
        self.center = XYZ((left + width / 2.0) / 12.0, (bottom + height / 2.0) / 12.0)
        self.half = XYZ(width / 24.0, height / 24.0)
        self.number = Parameter("Detail Number", number, check=self._is_free)
        sheet.viewports.append(self)
        self.sheet = sheet

    def _is_free(self, value):
        if any(other is not self and other.number.value == value and other.Id.Value in self.Document.elements for other in self.sheet.viewports):
            raise ValueError("The detail number is already in use.")

    def GetBoxCenter(self):
        return self.center

    def SetBoxCenter(self, point):
        self.center = point

    def GetBoxOutline(self):
        return Outline(self.center - self.half, self.center + self.half)

    def GetLabelOutline(self):
        low = self.center - self.half
        return Outline(low - XYZ(0, 0.5 / 12), low + XYZ(3.0 / 12, -0.125 / 12))

    def get_Parameter(self, parameter):
        return self.number if parameter == "VIEWPORT_DETAIL_NUMBER" else None


# -- the document ------------------------------------------------------------------------------

class Category(object):
    def __init__(self, name, built_in):
        self.Name, self.BuiltInCategory, self.Id = name, built_in, ElementId(NUMBERS.get(built_in, -1))
        self.CategoryType = "Annotation" if built_in in ("OST_Dimensions", "OST_ScheduleGraphics", "OST_Viewports") else "Model"
        self.AllowsBoundParameters = True


class Document(revit_views.Document):
    IsFamilyDocument = False
    NAMES = {"OST_ScheduleGraphics": "Schedule Graphics"}

    def __init__(self, title, metric=False):
        revit_views.Document.__init__(self, title)
        self.categories, self.quiet, self.at_commit = {}, [], None
        self.DisplayUnitSystem, self.ActiveView = "METRIC" if metric else "IMPERIAL", None
        self.Application = plain(DocumentChanged=revit_families.Event())
        self.Settings = plain(Categories=plain(get_Item=staticmethod(self.category)))

    @property
    def Phases(self):
        return [element for element in self.all() if isinstance(element, revit_families.Phase)]

    def category(self, built_in):
        if built_in not in self.categories:
            self.categories[built_in] = Category(self.NAMES.get(built_in, built_in[len("OST_"):]), built_in)
        return self.categories[built_in]

    def snapshot(self):
        def state(element):
            parameters = list(getattr(element, "Parameters", ())) + ([element.number] if isinstance(element, Viewport) else [])
            return dict(element.__dict__), [(parameter, parameter.value) for parameter in parameters]
        return dict((key, (element, state(element))) for key, element in self.elements.items())

    def restore(self, saved):
        self.elements = dict((key, element) for key, (element, _) in saved.items())
        for element, (values, parameters) in saved.values():
            element.__dict__.clear()
            element.__dict__.update(values)
            for parameter, value in parameters:
                parameter.value = value

    def Delete(self, element_id):
        """The element, what it says depends on it, and with ``goes_too`` something it kept quiet about."""
        element = self.elements[element_id.Value]
        self.events.append("delete " + element._name)
        gone = [element] + list(getattr(element, "attached", ())) + list(getattr(element, "goes_too", ()))
        for each in gone:
            self.elements.pop(each.Id.Value)
            each.IsValidObject = False
        return [each.Id for each in gone]


class Transaction(revit_views.Transaction):
    def Commit(self):
        status = revit_views.Transaction.Commit(self)
        if self.doc.at_commit:
            self.doc.at_commit()
        return status

    def GetFailureHandlingOptions(self):
        return plain(SetForcedModalHandling=staticmethod(self.doc.modal.append), SetClearAfterRollback=staticmethod(self.doc.quiet.append))


class Collector(object):
    def __init__(self, doc, view_id=None):
        self.doc, self.found = doc, doc.all()
        view = doc.GetElement(view_id) if view_id is not None else None
        if isinstance(view, ViewSheet):
            self.found = [e for e in self.found if getattr(e, "OwnerViewId", NONE) == view_id or e in view.viewports]

    def _only(self, test):
        self.found = [element for element in self.found if test(element)]
        return self

    def OfClass(self, kind):
        return self._only(lambda element: isinstance(element, kind))

    def OfCategory(self, built_in):
        return self._only(lambda element: getattr(element, "Category", None) is not None and element.Category.BuiltInCategory == built_in)

    def WhereElementIsNotElementType(self):
        return self._only(lambda element: isinstance(element, Thing))

    def __iter__(self):
        return iter(self.found)


class Names(object):
    """An enumeration whose values are their own names."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return name


def modules(doc, alerts=None):
    """{name: module} for sys.modules: the Revit API, and pyrevit with this document active."""
    found = revit_families.modules(doc, alerts)
    db = found["Autodesk.Revit.DB"]
    for kind in (CurveElement, FamilyInstance, LocationPoint, LocationCurve, ViewSheet, Viewport, ScheduleSheetInstance, Dimension,
                 IndependentTag, SketchPlane, Transaction):
        setattr(db, kind.__name__, kind)
    db.NurbSpline, db.HermiteSpline, db.Phase = Spline, type("HermiteSpline", (Spline,), {}), revit_families.Phase
    db.BuiltInCategory, db.BuiltInParameter = Names(), Names()
    db.CategoryType, db.StorageType = plain(Model="Model"), plain(String="String")
    db.DisplayUnit = plain(METRIC="METRIC", IMPERIAL="IMPERIAL")
    db.Electrical = plain(PanelScheduleSheetInstance=PanelScheduleSheetInstance)
    db.CurveElementType, db.ElementOnPhaseStatus = Names(), Names()
    db.FilteredElementCollector = Collector
    return found


# -- projects to work on -----------------------------------------------------------------------

def sheet_project(metric=False):
    """A sheet with six viewports in two rows, numbered out of order, a schedule, a polyline through the top row and
    back along the bottom one, and a spline that touches three. Returns (doc, sheet)."""
    doc = Document("Harbor Library", metric)
    sheet = doc.ActiveView = ViewSheet(doc, "Interior Elevations", "A-601")
    for view, number, left, bottom in (
            ("Lobby - North", "3", 1, 14), ("Lobby - East", "1", 11, 14), ("Lobby - South", "6", 21, 14),
            ("Reading Room - North", "2", 1, 4), ("Reading Room - East", "5", 11, 4), (u"Möbel - Detail", "4", 21, 4)):
        Viewport(sheet, view, number, left, bottom)
    schedule = ScheduleSheetInstance(doc, "Finish Schedule", "OST_ScheduleGraphics")
    schedule.OwnerViewId = sheet.Id
    schedule.box = plain(Min=XYZ(31 / 12.0, 4 / 12.0), Max=XYZ(35 / 12.0, 20 / 12.0))
    corners = [XYZ(x / 12.0, y / 12.0) for x, y in ((5, 17), (25, 17), (25, 7), (5, 7))]
    for start, end in zip(corners, corners[1:]):
        CurveElement(doc, Line(start, end), sheet)
    CurveElement(doc, Spline(*[XYZ(x / 12.0, y / 12.0) for x, y in ((5, 7), (10, 12), (15, 17), (25, 7))]), sheet)
    return doc, sheet


def plan_project():
    """A plan with a corridor and five rooms along it, their doors, some casework, and a line down the corridor. The
    doors open into their room or out of it, as they happened to be drawn. Returns (doc, view)."""
    doc = Document("Harbor Library")
    view = doc.ActiveView = ViewPlan(doc, "Level 1", revit_families.Phase(doc, "New Construction"))
    corridor = Room(doc, "Corridor", "100", XYZ(30, 5), 600.0)
    rooms = [Room(doc, name, number, XYZ(x, 12), area) for name, number, x, area in (
        ("Office", "026", 5, 120.0), ("Office", "024", 17, 120.0), ("Meeting", "031", 30, 240.0), (u"Café", "022", 43, 300.0),
        ("Storage", "019", 55, 60.0))]
    for index, (mark, x, number, inward) in enumerate((
            ("12", 4, 0, True), ("11", 16, 1, False), ("7", 27, 2, True), ("8", 33, 2, False), ("3", 40, 3, True), ("4", 43, 3, True),
            ("5", 46, 3, False), ("9", 54, 4, False))):
        room = rooms[number]
        Door(doc, mark, XYZ(x, 8), into=room if inward else corridor, out_of=corridor if inward else room)
    Door(doc, "1", XYZ(0, 5), into=corridor)
    for index, x in enumerate((10, 22, 48)):
        Thing(doc, "Base Cabinet", "OST_Casework", XYZ(x, 3), Mark="C{0}".format(3 - index), Comments="")
    CurveElement(doc, Line(XYZ(0, 5), XYZ(60, 5)))
    return doc, view


def of(doc, kind):
    """The project's elements of one class, in the order they were made."""
    return [element for element in doc.all() if type(element) is kind]
