# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that Grid Bubbles uses: grids with 2D and 3D ends in views, crops, sheets, and
sub-transactions.

It runs the tool's real Python in tests, in the browser preview and on pyRevit's IronPython. It is not evidence about
Revit. What it does the same is what Autodesk documents, or what the source tool's runs in Revit 2024, 2026 and 2027 showed:
an end that goes to 2D starts where the view's own line has it, which may be somewhere it was left long ago; writing a 2D
line sends a 3D end to 2D when the line ends anywhere else; and a line that isn't on the grid is not valid.

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
import math

try:
    from tests.support import revit_curves
except ImportError:         # on IronPython, with this folder on the path
    import revit_curves

Element, ElementId, plain, XYZ, NONE = revit_curves.Element, revit_curves.ElementId, revit_curves.plain, revit_curves.XYZ, revit_curves.NONE
Line, Arc = revit_curves.Line, revit_curves.Arc
MODEL, IN_VIEW = "Model", "ViewSpecific"
NUMBER = {"End0": 0, "End1": 1}


class View(Element):
    """A plan unless it says otherwise. ``crop`` is a box in the view's own coordinates (left, bottom, right, top)."""

    def __init__(self, doc, name, kind="FloorPlan", right=None, up=None, scale=96, origin=None, crop=None, template=False):
        Element.__init__(self, doc, name)
        self.ViewType, self.Scale, self.IsTemplate, self.Origin = kind, scale, template, origin or XYZ()
        self.RightDirection, self.UpDirection = right or XYZ(1), up or XYZ(0, 1)
        self.crop, self.annotation, self.split, self.hides_grids, self.refuses_crop = crop, None, False, False, False
        self.CropBoxActive, self.CropBoxVisible = crop is not None, crop is not None
        self.AreAnnotationCategoriesHidden, self.annotation_error = False, None

    def GetCategoryHidden(self, key):
        return self.hides_grids

    def _loop(self, box):
        left, bottom, right, top = box
        corners = [self.Origin + self.RightDirection * x + self.UpDirection * y for x, y in ((left, bottom), (right, bottom), (right, top), (left, top))]
        return [Line(a, b) for a, b in zip(corners, corners[1:] + corners[:1])]

    def GetCropRegionShapeManager(self):
        if self.refuses_crop:
            raise revit_curves.InvalidOperationException("The view has no crop.")
        def annotation():
            if self.annotation_error is not None:
                raise revit_curves.InvalidOperationException(self.annotation_error)
            return self._loop(self.annotation) if self.annotation else None
        return plain(Split=self.split, CanHaveAnnotationCrop=True, GetCropShape=staticmethod(lambda: [self._loop(self.crop)]),
                     GetAnnotationCropShape=staticmethod(annotation))

    def get_Parameter(self, which):
        return plain(AsInteger=staticmethod(lambda: int(self.annotation is not None or self.annotation_error is not None)))


class ViewSheet(View):
    def __init__(self, doc, number, name):
        View.__init__(self, doc, name, "DrawingSheet")
        self.SheetNumber = number


class Viewport(Element):
    def __init__(self, doc, sheet, view):
        Element.__init__(self, doc, view._name)
        self.SheetId, self.ViewId, self.Category = sheet.Id, view.Id, doc.category("OST_Viewports")


class Grid(Element):
    """``ends`` are its 3D ends in plan, or an arc. ``at`` has what differs in a view: {view's id: {"extents", "bubbles", "line"}}."""

    def __init__(self, doc, name, ends, bubbles=(True, False)):
        Element.__init__(self, doc, name)
        self.curve = ends if isinstance(ends, Arc) else Line(XYZ(*ends[:2]), XYZ(*ends[2:]))
        self.Category, self.at, self.bubbles, self.absent, self.has_bubbles = doc.category("OST_Grids"), {}, bubbles, (), (True, True)
        self.refuses, self.refuses_bubbles = (), ()     # ids of views in which Revit won't move it, or change its bubbles

    def _in(self, view):
        if view.Id.Value in self.absent:
            raise revit_curves.ArgumentException("The datum plane cannot be visible in the view.")
        return self.at.get(view.Id.Value) or {"extents": (MODEL, MODEL), "bubbles": self.bubbles, "line": None}

    def _set(self, view, **values):
        self.at = dict(self.at)         # never changed in place, so that a snapshot of the project keeps the old one
        self.at[view.Id.Value] = dict(self._in(view), **values)

    def set_line(self, view, *ends, **state):
        """What a user has drawn: this 2D line in this view, with both ends in 2D unless ``extents`` says otherwise."""
        self._set(view, line=Line(XYZ(*ends[:2]), XYZ(*ends[2:])), extents=state.get("extents", (IN_VIEW, IN_VIEW)))

    def CanBeVisibleInView(self, view):
        if view.IsTemplate or isinstance(view, ViewSheet) or view.Id.Value in self.absent:
            return False
        return abs(view.UpDirection.Z) < 0.5 or not isinstance(self.curve, Arc)

    def _model(self, view):
        """Where the grid's plane meets a view: its own curve in a plan, and an upright line in a section."""
        if abs(view.UpDirection.Z) < 0.5:
            return self.curve
        return Line(XYZ(self.curve.start.X, self.curve.start.Y, -4.0), XYZ(self.curve.start.X, self.curve.start.Y, 40.0))

    def GetCurvesInView(self, extent, view):
        found = self._in(view)["line"] if extent == IN_VIEW else None
        return [found or self._model(view)]

    def GetDatumExtentTypeInView(self, end, view):
        return self._in(view)["extents"][NUMBER[end]]

    def SetDatumExtentType(self, end, view, extent):
        extents = list(self._in(view)["extents"])
        extents[NUMBER[end]] = extent
        self._set(view, extents=tuple(extents), line=self._in(view)["line"] or self._model(view))

    def HasBubbleInView(self, end, view):
        self._in(view)
        return self.has_bubbles[NUMBER[end]]

    def IsBubbleVisibleInView(self, end, view):
        return self._in(view)["bubbles"][NUMBER[end]]

    def _bubble(self, end, view, on):
        if view.Id.Value in self.refuses_bubbles:
            raise revit_curves.InvalidOperationException("This datum plane doesn't support bubble operations.")
        bubbles = list(self._in(view)["bubbles"])
        bubbles[NUMBER[end]] = on
        self._set(view, bubbles=tuple(bubbles))

    def ShowBubbleInView(self, end, view):
        self._bubble(end, view, True)

    def HideBubbleInView(self, end, view):
        self._bubble(end, view, False)

    def IsCurveValidInView(self, extent, view, curve):
        own = self._model(view)
        way = (own.end - own.start).Normalize()
        return view.Id.Value not in self.refuses and all((point - own.start).CrossProduct(way).GetLength() < 1e-6 for point in (curve.start, curve.end))

    def SetCurveInView(self, extent, view, curve):
        if not self.IsCurveValidInView(extent, view, curve):
            raise revit_curves.ArgumentException("The curve is unbound or not coincident with the original one of the datum plane.")
        before = self._in(view)["line"] or self._model(view)
        moved = [old.DistanceTo(new) > 1e-9 for old, new in ((before.start, curve.start), (before.end, curve.end))]
        self._set(view, line=curve, extents=tuple(IN_VIEW if changed else extent for extent, changed in zip(self._in(view)["extents"], moved)))

    def drawn(self, view):
        """Where a user sees its two ends: (x, y) in the view."""
        ends = []
        for index, extent in enumerate(self._in(view)["extents"]):
            curve = self.GetCurvesInView(extent, view)[0]
            way = curve.GetEndPoint(index) - view.Origin
            ends.append((round(way.DotProduct(view.RightDirection), 6), round(way.DotProduct(view.UpDirection), 6)))
        return ends


class SubTransaction(object):
    def __init__(self, doc):
        self.doc, self.started, self.ended = doc, False, False

    def Start(self):
        if not self.doc.IsModifiable:
            raise revit_curves.InvalidOperationException("A sub-transaction can only be active inside an open Transaction.")
        self.saved, self.started = self.doc.snapshot(), True
        return "Started"

    def Commit(self):
        self.ended = True
        return "Committed"

    def RollBack(self):
        self.doc.restore(self.saved)
        self.ended = True
        return "RolledBack"

    def HasStarted(self):
        return self.started

    def HasEnded(self):
        return self.ended

    def Dispose(self):
        pass


class Collector(object):
    def __init__(self, doc, view_id=None):
        self.elements = doc.all()

    def _only(self, test):
        self.elements = [element for element in self.elements if test(element)]
        return self

    def OfCategory(self, built_in):
        return self._only(lambda element: getattr(element, "Category", None) is not None and element.Category.BuiltInCategory == built_in)

    def OfClass(self, kind):
        return self._only(lambda element: isinstance(element, kind))

    def WhereElementIsNotElementType(self):
        return self

    def __iter__(self):
        return iter(self.elements)


def modules(doc, alerts=None):
    """{name: module} for sys.modules: the Revit API, and pyrevit with this document active."""
    found = revit_curves.modules(doc, alerts)
    db = found["Autodesk.Revit.DB"]
    for kind in (View, ViewSheet, Grid, SubTransaction):
        setattr(db, kind.__name__, kind)
    db.FilteredElementCollector = Collector
    db.DatumEnds, db.DatumExtentType = plain(End0="End0", End1="End1"), plain(Model=MODEL, ViewSpecific=IN_VIEW)
    db.Category = plain(GetCategory=staticmethod(lambda doc, built_in: doc.category(built_in)))
    return found


# -- a project to work on ----------------------------------------------------------------------

def project():
    """A small project: four numbered grids up the page and three lettered ones across, a wing of three at 30 degrees, and a
    round one, in two plans, a turned plan and a section, two of them on a sheet."""
    doc = revit_curves.Document("Harbor Library")
    plans = [View(doc, name, scale=scale, crop=(-14, -14, 78, 54)) for name, scale in (("Level 1", 96), ("Level 2", 48))]
    turned = View(doc, "Wing - Enlarged", scale=48, right=XYZ(math.cos(math.radians(30)), math.sin(math.radians(30))),
                  up=XYZ(-math.sin(math.radians(30)), math.cos(math.radians(30))))
    section = View(doc, "Section 1", "Section", up=XYZ(0, 0, 1), scale=48)
    View(doc, "Working plans", template=True)
    sheet = ViewSheet(doc, "A-101", "Floor plans")
    for view in plans:
        Viewport(doc, sheet, view)
    grids = [Grid(doc, str(number), (x, -8, x, top), bubbles=(False, True)) for number, x, top in ((1, 0, 48), (2, 20, 48), (3, 40, 46), (10, 60, 48))]
    grids += [Grid(doc, name, (left, y, 70, y), bubbles=(True, False)) for name, y, left in (("A", 0, -8), ("B", 20, -8), (u"Ä", 40, -6.5))]
    cos, sin = math.cos(math.radians(30)), math.sin(math.radians(30))
    grids += [Grid(doc, "W{0}".format(index), (70 + 12 * index * sin, 0 - 12 * index * cos, 70 + 12 * index * sin + reach * cos, reach * sin - 12 * index * cos),
                   bubbles=(False, True)) for index, reach in ((1, 40), (2, 42), (3, 40))]
    grids.append(Grid(doc, "R", Arc(XYZ(20, 20), 18, 0.3, 1.4, XYZ(1), XYZ(0, 1)), bubbles=(True, True)))
    for grid in grids:
        if isinstance(grid.curve, Arc) or grid.Name[0] in "ABW":
            grid.absent = (section.Id.Value,)
    grids[1].set_line(plans[1], 20, -8, 20, 44)
    plans[0].annotation = (-18, -18, 82, 58)
    doc.ActiveView = plans[0]
    return doc
