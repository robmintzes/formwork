# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that Copy Scope Boxes uses: links with scope boxes, worksets, and copying between models.

It runs the tool's real Python in tests, in the browser preview and on pyRevit's IronPython. It is not evidence about
Revit. What it does the same is what Autodesk documents: a copy gets its place from the transform it is given, a new element
goes to the active workset, and worksets and names are refused by the rules in the API's documentation. That a copy whose name
is taken gets a number is how Revit's interface does it.

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
import math
import types

try:
    from tests.support import revit_crops, revit_curves
except ImportError:         # on IronPython, with this folder on the path
    import revit_crops
    import revit_curves

Element, ElementId, plain, XYZ, NONE = revit_curves.Element, revit_curves.ElementId, revit_curves.plain, revit_curves.XYZ, revit_curves.NONE
Refusal, BadArgument = revit_curves.InvalidOperationException, revit_curves.ArgumentException
PROHIBITED = "\\:{}[]|;<>?`~"


class WorksetId(object):
    def __init__(self, value):
        self.IntegerValue = value


class Workset(object):
    def __init__(self, key, name, is_open=True):
        self.UniqueId = "workset-{0}".format(key)
        self.Id, self.Name, self.IsOpen, self.Owner, self.IsEditable = WorksetId(key), name, is_open, "", False

    @staticmethod
    def Create(doc, name):
        doc.must_be_open()
        if doc.refuses_worksets:
            raise Refusal(doc.refuses_worksets)
        if not doc.IsWorkshared or not name.strip() or any(letter in PROHIBITED for letter in name) or name.lower() in [each.Name.lower() for each in doc.worksets]:
            raise BadArgument("The given workset name is already in use.")
        made = Workset(100 + len(doc.worksets), name)
        doc.worksets = doc.worksets + [made]
        return made


class Document(revit_curves.Document):
    """``worksets`` make it workshared. ``refuses_copies`` are the names of scope boxes that Revit won't copy. ``shifts`` moves
    every copy, and ``turns`` turns it."""

    def __init__(self, title, worksets=(), unit="feetFractionalInches"):
        revit_curves.Document.__init__(self, title, unit=unit)
        self.worksets = [Workset(index + 1, name) for index, name in enumerate(worksets)]
        self.IsWorkshared, self.refuses_worksets, self.refuses_copies, self.shifts, self.brings = bool(worksets), None, (), None, 1
        self.turns, self.PathName = 0.0, ""             # not saved yet

    def must_be_open(self):
        if not self.IsModifiable:
            raise Refusal("Modifying is forbidden because the document has no open transaction.")

    def GetWorksetTable(self):
        return plain(GetActiveWorksetId=staticmethod(lambda: WorksetId(self.active_workset)),
                     GetWorkset=staticmethod(lambda key: [each for each in self.worksets if each.Id.IntegerValue == key.IntegerValue][0]))

    def snapshot(self):
        return revit_curves.Document.snapshot(self), list(self.worksets)

    def restore(self, saved):
        revit_curves.Document.restore(self, saved[0])
        self.worksets = saved[1]


def unique_id(element):
    """Unique within its document only: a copy of a file has the same ones."""
    return "60f91daf-3dd7-4283-a86d-24137b73f3da-{0:08x}".format(element.Id.Value)


class ScopeBox(Element):
    """``middle`` and ``size`` in its own model, and how far it is turned."""

    def __init__(self, doc, name, middle, size=(40, 30, 12), workset=1, turned=0.0):
        self.Document = doc
        self._name = self._free(name)
        self.middle, self.size, self.turned = XYZ(*middle), size, turned
        self.Category, self.WorksetId, self.IsValidObject = doc.category("OST_VolumeOfInterest"), WorksetId(workset), True
        self.Id = doc.add(self)
        self.UniqueId = unique_id(self)

    def _free(self, name):
        taken, number, found = [box.Name for box in self.Document.all() if isinstance(box, ScopeBox) and box is not self], 1, name
        while found in taken:
            found, number = "{0} {1}".format(name, number), number + 1
        return found

    @property
    def Name(self):
        return self._name

    @Name.setter
    def Name(self, value):
        raise Refusal("This element does not support assignment of a user-specified name.")

    def _call(self, value):
        self.Document.must_be_open()
        if any(letter in PROHIBITED for letter in value):
            raise BadArgument("name cannot include prohibited characters.")
        if self._free(value) != value:
            raise BadArgument("Name must be unique.")
        if value == self._name:
            return False                # Revit may say no to what is so already
        if not self.Document.keeps_names:
            self._name = value
        return True

    def get_BoundingBox(self, view):
        cos, sin = abs(math.cos(self.turned)), abs(math.sin(self.turned))
        wide, deep, high = self.size
        half = XYZ((wide * cos + deep * sin) / 2.0, (wide * sin + deep * cos) / 2.0, high / 2.0)
        return plain(Min=self.middle - half, Max=self.middle + half)

    def get_Geometry(self, options):
        """Its twelve edges. Nothing says which one comes first."""
        if options is None:
            raise BadArgument("A non-optional argument was null")
        cos, sin, (wide, deep, high) = math.cos(self.turned), math.sin(self.turned), [side / 2.0 for side in self.size]
        across, along, up = XYZ(cos, sin) * wide, XYZ(-sin, cos) * deep, XYZ(0, 0, 1) * high
        edges = []
        for way, one, other in ((across, along, up), (along, up, across), (up, across, along)):
            for a, b in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
                side = self.middle + one * a + other * b
                edges.append(revit_curves.Line(side - way, side + way))
        first = self.Id.Value % len(edges)
        return edges[first:] + edges[:first]

    def get_Parameter(self, which):
        if which in self.Document.without:
            return None
        return plain(Set=staticmethod(self._call if which == "VOLUME_OF_INTEREST_NAME" else self._move_to), IsReadOnly=which in self.Document.locked)

    def _move_to(self, workset):
        self.Document.must_be_open()
        if workset == self.WorksetId.IntegerValue:
            return False
        if not self.Document.stuck:
            self.WorksetId = WorksetId(workset)
        return True


Document.stuck, Document.keeps_names, Document.without, Document.locked, Document.stretches = False, False, (), (), None


class Place(revit_curves.revit_families.Transform):
    """Where a link is: moved, and turned around its own origin."""

    def __init__(self, x=0.0, y=0.0, z=0.0, turned=0.0):
        cos, sin = math.cos(turned), math.sin(turned)
        revit_curves.revit_families.Transform.__init__(self, XYZ(x, y, z), XYZ(cos, sin), XYZ(-sin, cos), XYZ(0, 0, 1))
        self.turned = turned


class RevitLinkInstance(Element):
    def __init__(self, doc, source, place=None, name="", title=None):
        Element.__init__(self, doc, "{0} : {1}".format(title or source.Title, name))
        self.source, self.place, self.own = source, place or Place(), name
        self.kind = Element(doc, title or source.Title)
        self.kind.IsNestedLink = False
        self.UniqueId = unique_id(self)

    def GetLinkDocument(self):
        return self.source

    def GetTypeId(self):
        return self.kind.Id

    def GetTotalTransform(self):
        return self.place

    def get_Parameter(self, which):
        return plain(AsString=staticmethod(lambda: self.own))


def copy_elements(source, keys, doc, place, options):
    doc.must_be_open()
    made = []
    for key in keys:
        box = source.GetElement(key)
        if box is None:
            raise BadArgument("The element is not in the document.")
        if box.Name in doc.refuses_copies:
            raise Refusal("Can't paste this element.")
        middle = place.OfPoint(box.middle)
        middle = middle + doc.shifts if doc.shifts is not None else middle
        for _ in range(doc.brings):
            made.append(ScopeBox(doc, box.Name, (middle.X, middle.Y, middle.Z), doc.stretches or box.size, doc.active_workset, box.turned + place.turned + doc.turns).Id)
    return made


class Collector(object):
    def __init__(self, doc):
        self.elements = list(doc.all())

    def OfCategory(self, built_in):
        return plain(WhereElementIsNotElementType=staticmethod(lambda: [
            element for element in self.elements if getattr(element, "Category", None) is not None and element.Category.BuiltInCategory == built_in]))

    def OfClass(self, kind):
        return [element for element in self.elements if isinstance(element, kind)]


def modules(doc, alerts=None):
    """{name: module} for sys.modules: the Revit API, and pyrevit with this document active."""
    found = revit_crops.modules(doc, alerts)
    db = found["Autodesk.Revit.DB"]
    db.RevitLinkInstance, db.FilteredElementCollector, db.Workset = RevitLinkInstance, Collector, Workset
    db.FilteredWorksetCollector = lambda doc: plain(OfKind=staticmethod(lambda kind: list(doc.worksets)))
    db.WorksetKind = plain(UserWorkset="UserWorkset")
    db.WorksetTable = plain(IsWorksetNameUnique=staticmethod(lambda doc, name: name.lower() not in [each.Name.lower() for each in doc.worksets] + ["project info"]))
    db.NamingUtils = plain(IsValidName=staticmethod(lambda name: not any(letter in PROHIBITED for letter in name)))
    db.ElementTransformUtils = plain(CopyElements=staticmethod(copy_elements))
    db.CopyPasteOptions = lambda: plain(SetDuplicateTypeNamesHandler=staticmethod(lambda handler: None))
    db.IDuplicateTypeNamesHandler, db.DuplicateTypeAction = object, plain(UseDestinationTypes="UseDestinationTypes")
    names = getattr(db, "Element", None)
    if names is None or not hasattr(getattr(names, "Name", None), "GetValue"):
        db.Element = plain(Name=plain(GetValue=staticmethod(lambda element: element._name)))
    return found


# -- a project to work on ----------------------------------------------------------------------

def project(workshared=True):
    """A small project with four links: a structural model at the origin, a tower that is moved, turned and placed twice, a site
    without scope boxes, and one that isn't loaded."""
    doc = Document("Harbor Library", ("Architecture", "Shared Levels and Grids", "Interiors", "Links") if workshared else ())
    if workshared:
        doc.worksets[3].IsOpen = False
        doc.active_workset = 3
    ScopeBox(doc, "Level 1", (50, 40, 6), (100, 80, 12), workset=2 if workshared else 1)
    ScopeBox(doc, "Core", (50, 40, 30), workset=2 if workshared else 1)
    structure = Document("Harbor Library - Structure", ("Structure", "Shared Levels and Grids"))
    for number in (10, 1, 2, 3):
        ScopeBox(structure, "Level {0}".format(number), (50, 40, 12 * number - 6), (110, 90, 12), workset=2)
    ScopeBox(structure, u"M\u00f6bellager", (20, 20, 6), turned=0.4, workset=1)
    tower = Document("Tower")
    for name, x in (("Tower - Low", 0), ("Tower - High", 0), ("Podium", 60)):
        ScopeBox(tower, name, (x, 0, 100 if "High" in name else 20), (60, 60, 80))
    RevitLinkInstance(doc, tower, Place(200, 0, 0, math.radians(30)), "North")
    RevitLinkInstance(doc, tower, Place(400, 100, 10), "South")
    RevitLinkInstance(doc, structure, None, "1")
    RevitLinkInstance(doc, Document("Site"), None, "1")
    RevitLinkInstance(doc, None, None, "1", title="Landscape.rvt")
    doc.ActiveView = None
    return doc
