# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that InPlace to Loadable uses: shapes, families, one project.

It runs the tool's real Python in tests, in the browser preview and on pyRevit's IronPython. It
is not evidence about Revit. Where Autodesk's documentation says what a call does or refuses, it
does the same: a form's subcategory is the family category or one of its own subcategories, a
subcategory name is used once, a model curve lies in its sketch plane, an unbound curve can't be
evaluated by a normalized parameter, a new element gets the active view's phase and the active
workset, deleting an element deletes what depends on it. A rolled-back transaction restores the
document. Everything else is a choice. Solids are boxes.

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
import math
import os
import shutil
import types

try:
    from tests.support import revit_views
except ImportError:         # on IronPython, with this folder on the path
    import revit_views

Element, ElementId, plain = revit_views.Element, revit_views.ElementId, revit_views.plain

NONE = ElementId.InvalidElementId


# -- shapes ------------------------------------------------------------------------------------

class XYZ(object):
    def __init__(self, x=0.0, y=0.0, z=0.0):
        self.X, self.Y, self.Z = float(x), float(y), float(z)

    def __add__(self, other):
        return XYZ(self.X + other.X, self.Y + other.Y, self.Z + other.Z)

    def __sub__(self, other):
        return self + other.Negate()

    def __mul__(self, factor):
        return XYZ(self.X * factor, self.Y * factor, self.Z * factor)

    def Negate(self):
        return self * -1.0

    def GetLength(self):
        return math.sqrt(self.X ** 2 + self.Y ** 2 + self.Z ** 2)

    def IsZeroLength(self):
        return self.GetLength() < 1e-9

    def DistanceTo(self, other):
        return (self - other).GetLength()

    def Normalize(self):
        return self * (1.0 / self.GetLength())

    def DotProduct(self, other):
        return self.X * other.X + self.Y * other.Y + self.Z * other.Z

    def CrossProduct(self, other):
        return XYZ(self.Y * other.Z - self.Z * other.Y, self.Z * other.X - self.X * other.Z, self.X * other.Y - self.Y * other.X)


XYZ.Zero, XYZ.BasisX, XYZ.BasisY, XYZ.BasisZ = XYZ(), XYZ(1), XYZ(0, 1), XYZ(0, 0, 1)


class Transform(object):
    """A move, which is all the tool makes; also the frame ComputeDerivatives answers with."""

    def __init__(self, origin=XYZ.Zero, x=XYZ.BasisX, y=XYZ.BasisY, z=XYZ.BasisZ):
        self.Origin, self.BasisX, self.BasisY, self.BasisZ = origin, x, y, z

    @staticmethod
    def CreateTranslation(vector):
        return Transform(vector)

    def OfPoint(self, point):
        return point + self.Origin


class NetArray(list):
    @property
    def Size(self):
        return len(self)


class Shape(object):
    def __init__(self, style=None):
        self.GraphicsStyleId = style.Id if style is not None else NONE


class Solid(Shape):
    """A box between two corners. ``materials`` are given to its faces in turn."""

    def __init__(self, low, high, style=None, materials=(), volume=None):
        Shape.__init__(self, style)
        self.low, self.high = low, high
        self.Volume = (high.X - low.X) * (high.Y - low.Y) * (high.Z - low.Z) if volume is None else volume
        self.Faces = NetArray(plain(MaterialElementId=materials[n % len(materials)].Id if materials else NONE) for n in range(6))

    def ComputeCentroid(self):
        return (self.low + self.high) * 0.5

    def moved(self, vector):
        made = Solid(self.low + vector, self.high + vector, volume=self.Volume)
        made.GraphicsStyleId, made.Faces = self.GraphicsStyleId, self.Faces
        return made

    def corners(self):
        return [self.low, self.high]


class Mesh(Shape):
    def __init__(self, low, high):
        Shape.__init__(self)
        self.low, self.high = low, high

    def corners(self):
        return [self.low, self.high]


class PolyLine(Shape):
    def __init__(self, low, high):
        Shape.__init__(self)
        self.low, self.high = low, high

    def corners(self):
        return [self.low, self.high]


class Curve(Shape):
    IsBound = True

    def _at(self, parameter, normalized):
        if normalized and not self.IsBound:
            raise ValueError("The curve cannot be evaluated as normalized because it is unbound.")
        return parameter

    def Tessellate(self):
        return [self.Evaluate(step / 16.0, True) for step in range(17)]

    @property
    def ApproximateLength(self):
        points = self.Tessellate() if self.IsBound else [self.Evaluate(self.Period * step / 64.0, False) for step in range(65)]
        return sum(start.DistanceTo(end) for start, end in zip(points, points[1:]))

    def corners(self):
        points = self.Tessellate() if self.IsBound else [self.Evaluate(self.Period * step / 16.0, False) for step in range(17)]
        return [XYZ(*(pick(getattr(point, axis) for point in points) for axis in "XYZ")) for pick in (min, max)]


class Line(Curve):
    def __init__(self, start, end):
        Curve.__init__(self)
        self.start, self.end = start, end

    def Evaluate(self, parameter, normalized):
        return self.start + (self.end - self.start) * self._at(parameter, normalized)

    def ComputeDerivatives(self, parameter, normalized):
        return Transform(self.Evaluate(parameter, normalized), self.end - self.start, XYZ.Zero, XYZ.Zero)

    def CreateTransformed(self, transform):
        return Line(transform.OfPoint(self.start), transform.OfPoint(self.end))


class Arc(Curve):
    """Part of a circle in a horizontal plane, or a whole one, which is unbound."""

    def __init__(self, center, radius, sweep=None):
        Curve.__init__(self)
        self.center, self.radius, self.sweep = center, radius, sweep
        self.IsBound, self.Period = sweep is not None, 2 * math.pi

    def _angle(self, parameter, normalized):
        return self._at(parameter, normalized) * (self.sweep if normalized else 1.0)

    def Evaluate(self, parameter, normalized):
        angle = self._angle(parameter, normalized)
        return self.center + XYZ(math.cos(angle), math.sin(angle)) * self.radius

    def ComputeDerivatives(self, parameter, normalized):
        angle = self._angle(parameter, normalized)
        along, back = XYZ(-math.sin(angle), math.cos(angle)) * self.radius, XYZ(-math.cos(angle), -math.sin(angle)) * self.radius
        return Transform(self.Evaluate(parameter, normalized), along, back, along.CrossProduct(back))

    def CreateTransformed(self, transform):
        return Arc(transform.OfPoint(self.center), self.radius, self.sweep)


class Helix(Curve):
    """A curve in no plane at all."""

    def __init__(self, center, radius, height):
        Curve.__init__(self)
        self.center, self.radius, self.height = center, radius, height

    def Evaluate(self, parameter, normalized):
        angle = 2 * math.pi * self._at(parameter, normalized)
        return self.center + XYZ(math.cos(angle) * self.radius, math.sin(angle) * self.radius, parameter * self.height)

    def ComputeDerivatives(self, parameter, normalized):
        turn = 2 * math.pi
        angle = turn * self._at(parameter, normalized)
        along = XYZ(-math.sin(angle) * self.radius * turn, math.cos(angle) * self.radius * turn, self.height)
        back = XYZ(-math.cos(angle), -math.sin(angle)) * (self.radius * turn ** 2)
        return Transform(self.Evaluate(parameter, normalized), along, back, along.CrossProduct(back))

    def CreateTransformed(self, transform):
        return Helix(transform.OfPoint(self.center), self.radius, self.height)


class GeometryElement(list):
    def GetBoundingBox(self):
        corners = [corner for shape in _flat(self) for corner in shape.corners()]
        if not corners:
            return None
        return plain(Transform=Transform(), Min=XYZ(*(min(getattr(c, axis) for c in corners) for axis in "XYZ")),
                     Max=XYZ(*(max(getattr(c, axis) for c in corners) for axis in "XYZ")))


class GeometryInstance(Shape):
    def __init__(self, items):
        Shape.__init__(self)
        self.items = items

    def GetInstanceGeometry(self):
        return GeometryElement(self.items)


def _flat(items):
    for item in items:
        if isinstance(item, GeometryInstance):
            for inner in _flat(item.items):
                yield inner
        else:
            yield item


# -- categories --------------------------------------------------------------------------------

class SubCategories(list):
    pass


class Category(object):
    def __init__(self, doc, name, number=None, parent=None):
        self.Name, self.Parent, self.SubCategories = name, parent, SubCategories()
        self.Id = ElementId(number) if number is not None else ElementId(-1)
        self.BuiltInCategory = "OST_" + BUILT_IN.get(name, name).replace(" ", "") if parent is None else "INVALID"
        self.style = Element(doc, name)
        self.style.GraphicsStyleCategory = self


BUILT_IN = {"Generic Models": "GenericModel"}
NUMBERS = {"Casework": -2001000, "Generic Models": -2000151, "Furniture": -2000080, "Walls": -2000011, "Dimensions": -2000260,
           "Casework Tags": -2005006, "Lighting Fixtures": -2001120}


# -- the project's elements --------------------------------------------------------------------

class Material(Element):
    pass


class DesignOption(Element):
    pass


class Phase(Element):
    pass


class Annotation(Element):
    def __init__(self, doc, category):
        Element.__init__(self, doc, category)
        self.Category, self.OwnerViewId = doc.category(category), doc.view.Id


class Family(Element):
    def __init__(self, doc, name, category, shapes=(), in_place=False):
        Element.__init__(self, doc, name)
        self.FamilyCategory, self.shapes, self.IsInPlace = category, list(shapes), in_place
        self.symbol = FamilySymbol(doc, name, self)

    def GetFamilySymbolIds(self):
        return [self.symbol.Id] if self.symbol is not None else []


class FamilySymbol(Element):
    def __init__(self, doc, name, family):
        Element.__init__(self, doc, name)
        self.Family, self.IsActive = family, family.IsInPlace

    def Activate(self):
        self.IsActive = True


class FamilyInstance(Element):
    """An in-place one holds its shapes where they are; a loaded one shows its family's, moved to its point."""

    def __init__(self, doc, symbol, point=None, shapes=()):
        Element.__init__(self, doc, symbol._name)
        self.Symbol, self.Category, self.point, self.shapes = symbol, symbol.Family.FamilyCategory, point, list(shapes)
        self.Pinned, self.Host, self.IsValidObject = False, None, True
        self.OwnerViewId, self.GroupId, self.DesignOption = NONE, NONE, doc.active_option
        self.CreatedPhaseId, self.DemolishedPhaseId = doc.view_phase.Id, NONE
        self.WorksetId = plain(IntegerValue=doc.active_workset)
        self.dependents = []

    def get_Geometry(self, options):
        if options.DetailLevel != "Fine":
            raise AssertionError("The tool reads Fine detail.")
        if self.point is None:
            return GeometryElement([GeometryInstance(self.shapes)])
        move = Transform.CreateTranslation(self.point)
        return GeometryElement([GeometryInstance([shape.moved(self.point) if isinstance(shape, Solid) else shape.CreateTransformed(move)
                                                  for shape in self.Symbol.Family.shapes])])

    def GetDependentElements(self, wanted):
        return [self.Id] + [element.Id for element in self.dependents]

    def HasPhases(self):
        return True

    def get_Parameter(self, parameter):
        def set_workset(value):
            if value in self.Document.closed_worksets:
                return False
            self.WorksetId = plain(IntegerValue=value)
            return True
        return plain(Set=staticmethod(set_workset)) if parameter == "ELEM_PARTITION_PARAM" else None


# -- documents ---------------------------------------------------------------------------------

class Document(revit_views.Document):
    """``shift`` moves whatever is placed, as a template or a level might; ``grows`` changes its volume;
    ``removed_at_commit`` empties the new instance out, as Revit's failure handling can."""

    IsFamilyDocument = False

    def __init__(self, title="Tower", path=""):
        revit_views.Document.__init__(self, title)
        self.PathName, self.categories = path, {}
        self.view, self.view_phase = Element(self, "Level 1"), Phase(self, "New Construction")
        self.active_option, self.active_workset, self.closed_worksets = None, 0, ()
        self.shift, self.removed_at_commit = XYZ.Zero, False
        self.ProjectInformation = plain(Number="")
        self.Application = Application()
        self.Create = plain(NewFamilyInstance=self._new_instance)
        self.Regenerate = lambda: None
        self.GetUnits = lambda: "feet"

    def category(self, name):
        if name not in self.categories:
            self.categories[name] = Category(self, name, NUMBERS.get(name, -2999000 - len(self.categories)))
        return self.categories[name]

    def snapshot(self):
        return dict((key, (element, dict(element.__dict__))) for key, element in self.elements.items())

    def restore(self, saved):
        self.elements = dict((key, element) for key, (element, _) in saved.items())
        for element, state in saved.values():
            element.__dict__.clear()
            element.__dict__.update(state)

    def LoadFamily(self, path, options, reference):
        name = os.path.splitext(os.path.basename(path))[0]
        if not self.IsModifiable or not os.path.isfile(path):
            raise ValueError("The family can't be loaded.")
        if any(isinstance(e, Family) and e.Name.lower() == name.lower() for e in self.all()):
            if not options.OnFamilyFound(True, plain(Value=False)):
                return False
        category, shapes = self.Application.saved[os.path.normcase(path)]
        reference.Value = Family(self, name, self.category(category), shapes)
        return True

    def _new_instance(self, point, symbol, structural):
        if not symbol.IsActive:
            raise ValueError("The symbol is not active.")
        return FamilyInstance(self, symbol, point + self.shift)

    def Delete(self, element_id):
        element = self.elements[element_id.Value]
        if getattr(element, "Pinned", False):
            raise ValueError("ElementId cannot be deleted.")
        for gone in [element] + list(getattr(element, "dependents", ())):
            del self.elements[gone.Id.Value]
        self.events.append("delete " + element._name)

    def in_place(self, name, category, shapes, **values):
        """Add an in-place family with these shapes. ``values`` set its properties."""
        family = Family(self, name, self.category(category), in_place=True)
        instance = FamilyInstance(self, family.symbol, shapes=shapes)
        for key, value in values.items():
            setattr(instance, key, value)
        return instance


class Transaction(revit_views.Transaction):
    def Commit(self):
        status = revit_views.Transaction.Commit(self)
        if getattr(self.doc, "removed_at_commit", False):
            newest = [e for e in self.doc.all() if isinstance(e, FamilyInstance) and e.point is not None][-1]
            del self.doc.elements[newest.Id.Value]
        return status

    def GetFailureHandlingOptions(self):
        return plain(SetForcedModalHandling=staticmethod(self.doc.modal.append), SetClearAfterRollback=staticmethod(lambda value: None))


class Application(object):
    """``placement`` is what the next template makes; ``refuses`` a message for the next solid; ``extra`` a shape
    the template brings along; ``fails_to_save`` a message for SaveAs."""

    def __init__(self):
        self.FamilyTemplatePath, self.saved, self.opened = "", {}, []
        self.placement, self.refuses, self.extra, self.fails_to_save, self.parameters = "OneLevelBased", None, None, None, ["Default Elevation"]

    def NewFamilyDocument(self, template):
        made = FamilyDocument(self, template)
        self.opened.append(made)
        return made


class FamilyDocument(revit_views.Document):
    IsFamilyDocument = True
    KINDS = ("Casework", "Furniture", "Lighting Fixture")

    def __init__(self, app, template):
        revit_views.Document.__init__(self, "Family1")
        self.app, self.template, self.is_open, self.path = app, template, True, None
        stem = os.path.splitext(os.path.basename(template))[0].replace("Metric ", "")
        name = {"Lighting Fixture": "Lighting Fixtures"}.get(stem, stem) if stem in self.KINDS else "Generic Models"
        self.OwnerFamily = plain(FamilyPlacementType=app.placement, FamilyCategory=Category(self, name))
        self.forms, self.links = [app.extra] if app.extra else [], []
        self.parameters = [plain(Definition=plain(Name=name)) for name in app.parameters]
        self.FamilyManager = plain(Parameters=self.parameters, AddParameter=staticmethod(self._add_parameter),
                                   CanElementParameterBeAssociated=staticmethod(lambda parameter: True),
                                   AssociateElementParameterToFamilyParameter=staticmethod(lambda own, shared: self.links.append((own, shared))))
        self.Settings = plain(Categories=plain(NewSubcategory=staticmethod(self._new_subcategory)))
        self.FamilyCreate = plain(NewModelCurve=staticmethod(self._new_curve))
        self.Regenerate = lambda: None

    def snapshot(self):
        return list(self.forms)

    def restore(self, saved):
        self.forms[:] = saved

    def _add_parameter(self, name, group, spec, is_instance):
        if name in [parameter.Definition.Name for parameter in self.parameters]:
            raise ValueError("The name is already in use.")
        self.parameters.append(plain(Definition=plain(Name=name), is_instance=is_instance))
        return self.parameters[-1]

    def _new_subcategory(self, parent, name):
        if any(existing.Name == name for existing in parent.SubCategories):
            raise ValueError("The name is already in use.")
        made = Category(self, name, parent=parent)
        parent.SubCategories.append(made)
        return made

    def _new_curve(self, curve, sketch_plane):
        plane = sketch_plane.plane
        points = curve.Tessellate() if curve.IsBound else [curve.Evaluate(curve.Period * step / 16.0, False) for step in range(17)]
        if any(abs((point - plane.origin).DotProduct(plane.normal)) > 1e-6 for point in points):
            raise ValueError("curve is not in the plane")
        self.forms.append(curve)
        return curve

    def SaveAs(self, path, options):
        if self.IsModifiable or not self.is_open:
            raise ValueError("The document can't be saved now.")
        if self.app.fails_to_save:
            raise ValueError(self.app.fails_to_save)
        with open(path, "wb") as target:
            target.write(b"family")
        shapes = [form.solid if isinstance(form, FreeForm) else form for form in self.forms]
        self.app.saved[os.path.normcase(path)] = (self.OwnerFamily.FamilyCategory.Name, shapes)
        self.path = path

    def Close(self, save):
        self.is_open = False
        return True


class FreeForm(object):
    def __init__(self, doc, solid):
        self.doc, self.solid, self._subcategory = doc, solid, doc.OwnerFamily.FamilyCategory

    @property
    def Subcategory(self):
        return self._subcategory

    @Subcategory.setter
    def Subcategory(self, value):
        family = self.doc.OwnerFamily.FamilyCategory
        if value is not family and value not in family.SubCategories:
            raise ValueError("The subcategory can be set to either the family category or one of its subcategories.")
        self._subcategory = value

    def get_Parameter(self, parameter):
        return "material" if parameter == "MATERIAL_ID_PARAM" else None


def _free_form(doc, solid):
    if not doc.IsModifiable:
        raise ValueError("The document has no open transaction.")
    if doc.app.refuses:
        raise ValueError(doc.app.refuses)
    made = FreeForm(doc, solid)
    doc.forms.append(made)
    return made


def _move(doc, element_id, vector):
    element = doc.GetElement(element_id)
    element.point = element.point + vector


# -- the modules -------------------------------------------------------------------------------

def _feet_and_inches(units, spec, value, for_editing):
    feet, inches = divmod(int(round(value * 12)), 12)
    return "{0}' - {1}\"".format(feet, inches)


def revit_db():
    db = revit_views.revit_db()
    for kind in (XYZ, Transform, Solid, Mesh, PolyLine, Curve, Line, GeometryInstance, Family, FamilySymbol, FamilyInstance, Transaction):
        setattr(db, kind.__name__, kind)
    db.Options = type("Options", (object,), {"DetailLevel": None})
    db.SaveAsOptions = type("SaveAsOptions", (object,), {"OverwriteExistingFile": False})
    db.IFamilyLoadOptions = object
    db.ViewDetailLevel = plain(Fine="Fine")
    db.BuiltInParameter = plain(MATERIAL_ID_PARAM="MATERIAL_ID_PARAM", ELEM_PARTITION_PARAM="ELEM_PARTITION_PARAM")
    db.GroupTypeId, db.SpecTypeId = plain(Materials="materials"), plain(Length="length", Reference=plain(Material="material"))
    db.FamilyPlacementType = plain(OneLevelBased="OneLevelBased")
    db.Structure = plain(StructuralType=plain(NonStructural="NonStructural"))
    db.SolidUtils = plain(CreateTransformed=staticmethod(lambda solid, transform: solid.moved(transform.Origin)))
    db.FreeFormElement = plain(Create=staticmethod(_free_form))
    db.Plane = plain(CreateByNormalAndOrigin=staticmethod(lambda normal, origin: plain(normal=normal, origin=origin)))
    db.SketchPlane = plain(Create=staticmethod(lambda doc, plane: plain(plane=plane)))
    db.ElementTransformUtils = plain(MoveElement=staticmethod(_move))
    db.DesignOption = plain(GetActiveDesignOptionId=staticmethod(lambda doc: doc.active_option.Id if doc.active_option else NONE))
    db.UnitFormatUtils = plain(Format=staticmethod(_feet_and_inches))
    return db


def _copy_file(source, target, overwrite):
    if os.path.exists(target) and not overwrite:
        raise IOError("The file '{0}' already exists.".format(target))
    shutil.copyfile(source, target)


class Reference(object):
    """clr.Reference[T]()"""

    def __getitem__(self, kind):
        return lambda: plain(Value=None)()


def modules(doc, alerts=None):
    """{name: module} for sys.modules: the Revit API, and pyrevit with this document active."""
    found = revit_views.modules(doc, alerts)
    db = revit_db()
    found["Autodesk.Revit"].DB = found["Autodesk.Revit.DB"] = db
    pyrevit = found["pyrevit"]
    pyrevit.DB, pyrevit.HOST_APP = db, plain(version="2026", uiapp=plain(OpenAndActivateDocument=staticmethod(lambda path: None)))
    exceptions, selection, ui = (types.ModuleType(name) for name in (
        "Autodesk.Revit.Exceptions", "Autodesk.Revit.UI.Selection", "Autodesk.Revit.UI"))
    exceptions.OperationCanceledException = type("OperationCanceledException", (Exception,), {})
    exceptions.InvalidOperationException = type("InvalidOperationException", (Exception,), {})
    selection.ISelectionFilter, selection.ObjectType = object, plain(Element="Element")
    clr, system, system_io = (types.ModuleType(name) for name in ("clr", "System", "System.IO"))
    clr.Reference = Reference()
    system_io.File = plain(Copy=staticmethod(_copy_file))
    system.Environment = plain(SpecialFolder=plain(MyDocuments="documents"),
                               GetFolderPath=staticmethod(lambda which: os.path.expanduser("~")))
    system.IO = system_io
    found.update({"Autodesk.Revit.Exceptions": exceptions, "Autodesk.Revit.UI": ui, "Autodesk.Revit.UI.Selection": selection,
                  "clr": clr, "System": system, "System.IO": system_io})
    return found


# -- a project to work on ----------------------------------------------------------------------

def project(path=""):
    """A small, made-up project with four in-place families: a desk with everything on it, a bench of one solid,
    a soffit of lines alone, and an empty one. The desk comes first."""
    doc = Document("Harbor Library", path)
    doc.ProjectInformation = plain(Number="24017")
    casework = doc.category("Casework")
    top, panel = (Category(doc, name, parent=casework) for name in ("Countertop", "Panels"))
    oak, steel = Material(doc, "Oak, white"), Material(doc, "Steel, blackened")
    desk = doc.in_place("Reception Desk", "Casework", [
        Solid(XYZ(10, 20, 3), XYZ(18, 23, 3.125), top.style, [oak]),
        Solid(XYZ(10, 20, 0), XYZ(10.125, 23, 3), panel.style, [steel, oak]),
        Solid(XYZ(17.875, 20, 0), XYZ(18, 23, 3), panel.style, [steel]),
        Solid(XYZ(10.125, 22, 0), XYZ(17.875, 22.125, 3), casework.style, [oak]),
        Line(XYZ(10, 20, 3.125), XYZ(18, 23, 3.125)), Arc(XYZ(14, 21.5, 3.125), 0.5),
        Mesh(XYZ(12, 21, 3.125), XYZ(12.5, 21.5, 3.5)),
    ])
    desk.dependents = [Annotation(doc, "Dimensions"), Annotation(doc, "Dimensions"), Annotation(doc, "Casework Tags")]
    doc.in_place("Lobby Bench", "Furniture", [Solid(XYZ(0, 0, 0), XYZ(6, 1.5, 1.5), materials=[oak])])
    doc.in_place("Soffit Lines", "Walls", [Line(XYZ(0, 0, 9), XYZ(12, 0, 9)), Line(XYZ(12, 0, 9), XYZ(12, 4, 9))])
    doc.in_place("Empty", "Generic Models", [])
    return doc


def in_place_families(doc):
    return [e for e in doc.all() if isinstance(e, FamilyInstance) and e.Symbol.Family.IsInPlace]
