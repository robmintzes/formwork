# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that Type Mark Sync uses: floor, ceiling and roof types with layers, sloped glazing, Generic
Model families, materials with marks, and types that are borrowed from a central model.

It runs the tool's real Python in tests, in the browser preview and on pyRevit's IronPython. It is not evidence about
Revit. What it does the same was measured in Revit 2024, 2026 and 2027, or is what Autodesk documents: which letters a name can't
have, that a name comes back without the spaces around it, that Revit 2027 refuses the same name within a family and the older
ones don't (``unique_names``), that a type's Name can't be read in IronPython, and that an error at commit takes the
whole transaction back.

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
try:
    from tests.support import revit_curves, revit_grids, revit_legends, revit_numbers
except ImportError:         # on IronPython, with this folder on the path
    import revit_curves
    import revit_grids
    import revit_legends
    import revit_numbers

plain, ElementId, NONE = revit_curves.plain, revit_curves.ElementId, revit_curves.NONE
Refusal, BadArgument = revit_curves.InvalidOperationException, revit_curves.ArgumentException
Element, View, ViewSheet = revit_legends.Element, revit_legends.View, revit_legends.ViewSheet
PROHIBITED = u":;<>?[\\]`{|}~"
DUPLICATE = plain(Guid="6e1efefe-c8e0-483d-8482-150b9f1da21a")


class Document(revit_legends.Document):
    """``others`` is {type's id: who has it}, ``unheard`` the same for what this copy of the project doesn't know yet, ``mine`` the ids of what this user has already, ``newer`` those that somebody has
    changed in the central model since, and ``central`` an error that it answers with, or None. ``locked_for`` is how often the
    central model is locked when it is asked. ``mark_comes_out`` and ``name_comes_out`` change what is written, as nobody
    expects of Revit, and ``refuses_marks`` is Revit's message for one."""

    def __init__(self, title, unit="feetFractionalInches"):
        revit_legends.Document.__init__(self, title, unit=unit)
        self.unheard = {}
        self.others, self.mine, self.central, self.locked_for, self.borrowed_now = {}, set(), None, 0, []
        self.mark_comes_out = self.name_comes_out = self.refuses_marks = None
        self.unique_names, self.IsReadOnly, self.IsModelInCloud, self.central_path = False, False, False, "//server/library.rvt"

    def GetWorksharingCentralModelPath(self):
        return plain(Empty=not self.central_path)


class Material(Element):
    def __init__(self, doc, name, mark="", color=(128, 128, 128)):
        Element.__init__(self, doc, name)
        self.values, self.Color = {"ALL_MODEL_MARK": mark}, revit_legends.Color(*(color or ()))


class Spec(object):
    """What a parameter is for."""

    def __init__(self, name):
        self.name = name

    def Equals(self, other):
        return isinstance(other, Spec) and other.name == self.name


MATERIAL = Spec("material")


class Parameter(object):
    """A material parameter, or with another ``spec`` one that only looks like it. ``breaks`` when it can't be read."""
    last = 0

    def __init__(self, name, material=None, spec=MATERIAL, storage="ElementId", breaks=False, number=None):
        Parameter.last += 1
        self.Id, self.StorageType, self.breaks = ElementId(700000 + Parameter.last if number is None else number), storage, breaks
        self.value, self.Definition = NONE if material is None else material.Id, plain(Name=name, GetDataType=staticmethod(lambda: self._spec(spec)))

    def _spec(self, spec):
        if self.breaks:
            raise Refusal("The parameter can't be read.")
        return spec

    def AsElementId(self):
        return self.value


class Kind(Element):
    """An element type. Its Name can be set, and only read as DB.Element.Name.GetValue reads it."""

    def __init__(self, doc, name, category, mark="", family="", parameters=(), locked=False):
        Element.__init__(self, doc, name, category)
        self.values["ALL_MODEL_TYPE_MARK"] = mark
        self.FamilyName, self.Parameters, self.locked = family, list(parameters), locked

    @property
    def Name(self):
        raise AttributeError("Name")

    @Name.setter
    def Name(self, value):
        doc = self.Document
        doc.must_be_open()
        if not value.strip() or any(letter in PROHIBITED for letter in value):
            raise BadArgument("name cannot include prohibited characters.")
        if doc.unique_names and any(type(each) is type(self) and each is not self and each.FamilyName == self.FamilyName
                                    and each._name.lower() == value.strip().lower() for each in doc.all()):
            raise BadArgument("The name is already in use for this element type.")
        self._name = doc.name_comes_out(value) if doc.name_comes_out else value.strip()

    def get_Parameter(self, which):
        found = Element.get_Parameter(self, which)
        if found is None or which != "ALL_MODEL_TYPE_MARK":
            return found
        doc, write = self.Document, found.Set

        def written(value):
            if doc.refuses_marks:
                raise Refusal(doc.refuses_marks)
            return write(doc.mark_comes_out(value) if doc.mark_comes_out else value)
        return plain(AsString=staticmethod(lambda: found.AsString()), Set=staticmethod(written), IsReadOnly=self.locked)


class Layered(Kind):
    """``layers`` is [(function, thickness in inches, material or None)] from the top down, or None for a type without any. The
    core is what is a structure."""
    category = family = None

    def __init__(self, doc, name, layers, mark="", family=None, category=None, **more):
        Kind.__init__(self, doc, name, category or self.category, mark, family or self.family, **more)
        self.layers = layers

    def GetCompoundStructure(self):
        if self.layers is None:
            return None
        core = [index for index, layer in enumerate(self.layers) if layer[0] == "Structure"] or [-1]
        return plain(GetFirstCoreLayerIndex=staticmethod(lambda: core[0]), GetLastCoreLayerIndex=staticmethod(lambda: core[-1]),
                     GetLayers=staticmethod(lambda: [plain(Function=function, Width=inches / 12.0, MaterialId=NONE if material is None else material.Id)
                                                     for function, inches, material in self.layers]))


class FloorType(Layered):
    category, family = "OST_Floors", "Floor"


class CeilingType(Layered):
    category, family = "OST_Ceilings", "Compound Ceiling"


class RoofType(Layered):
    """``parts`` is {built-in parameter: the type of a panel or mullion}, for a sloped glazing."""
    category, family = "OST_Roofs", "Basic Roof"

    def __init__(self, doc, name, layers, mark="", parts=None, **more):
        Layered.__init__(self, doc, name, layers, mark, family="Sloped Glazing" if parts is not None else None, **more)
        self.parts = parts or {}

    def get_Parameter(self, which):
        if which in self.parts:
            return plain(StorageType="ElementId", AsElementId=staticmethod(lambda: self.parts[which].Id if self.parts[which] else NONE))
        return Layered.get_Parameter(self, which)


class Family(Element):
    def __init__(self, doc, name, in_place=False):
        Element.__init__(self, doc, name)
        self.IsInPlace = in_place

    def GetFamilySymbolIds(self):
        return [each.Id for each in self.Document.all() if isinstance(each, FamilySymbol) and each.Family is self]


class FamilySymbol(Kind):
    def __init__(self, doc, family, name, mark="", parameters=(), category="OST_GenericModel", **more):
        Kind.__init__(self, doc, name, category, mark, family._name, parameters, **more)
        self.Family = family


class Placed(Element):
    """``shape`` and ``paint`` are the materials of its faces. ``lost`` when it doesn't say what type it is of, and ``breaks`` when it
    doesn't say what it is made of."""

    def __init__(self, doc, kind, shape=(), paint=(), parameters=(), grids=None, category=None):
        Element.__init__(self, doc, kind._name, category or kind.Category.BuiltInCategory)
        self.kind, self.shape, self.paint, self.Parameters, self.CurtainGrids = kind, shape, paint, list(parameters), grids
        self.lost = self.breaks = False

    def GetTypeId(self):
        if self.lost:
            raise Refusal("The element has no type.")
        return self.kind.Id

    def get_Geometry(self, options):
        """``empty`` for a panel that is only a hole."""
        return None if getattr(self, "empty", False) else ["a solid"]

    def GetMaterialIds(self, painted):
        if self.breaks:
            raise Refusal("The geometry can't be read.")
        return [material.Id for material in (self.paint if painted else self.shape)]


class FamilyInstance(Placed):
    """``nested`` are the shared families in it."""
    nested = ()

    def GetSubComponentIds(self):
        return [each.Id for each in self.nested]


def grid(panels=(), mullions=()):
    """A curtain grid with these in it."""
    return plain(GetPanelIds=staticmethod(lambda: [each.Id for each in panels]), GetMullionIds=staticmethod(lambda: [each.Id for each in mullions]))


class Collector(revit_legends.Collector):
    def WhereElementIsNotElementType(self):
        return self._some(lambda element: not isinstance(element, Kind))

    def WhereElementIsElementType(self):
        return self._some(lambda element: isinstance(element, Kind))

    def ToElementIds(self):
        return [element.Id for element in self.elements]


class About(type(u"")):
    """What Revit says, with the elements that it is about."""

    def __new__(cls, text, keys):
        made = type(u"").__new__(cls, text)
        made.keys = keys
        return made


class Transaction(revit_curves.Transaction):
    """Revit warns of every mark that types of a category share once one of them was written."""

    def Commit(self):
        before = dict((key, values.get("values", {}).get("ALL_MODEL_TYPE_MARK")) for key, (_, (values, _)) in self.saved.items())
        kinds = [each for each in self.doc.all() if isinstance(each, Kind)]
        marks = [(each.Category.BuiltInCategory, each.values["ALL_MODEL_TYPE_MARK"]) for each in kinds]
        touched = set([mark for each, mark in zip(kinds, marks) if mark[1] and mark[1] != before.get(each.Id.Value) and marks.count(mark) > 1])
        more, self.doc.failures = self.doc.failures, self.doc.failures + [
            (self.name, ("Warning", About("Elements have duplicate \"Type Mark\" values.", [
                each.Id for each, mark in zip(kinds, marks) if mark == shared]))) for shared in touched]
        try:
            return revit_curves.Transaction.Commit(self)
        finally:
            self.doc.failures = more


def _definition(message):
    return DUPLICATE if "duplicate" in message.text else plain(Guid="another")


revit_curves.Message.GetFailureDefinitionId = _definition
revit_curves.Message.GetFailingElementIds = lambda message: getattr(message.text, "keys", [])
revit_curves.Message.GetAdditionalElementIds = lambda message: getattr(message.text, "more", [])


# -- the central model -------------------------------------------------------------------------

class Options(object):
    patience, disposed = None, 0

    def Dispose(self):
        Options.disposed += 1

    def SetLockCallback(self, callback):
        self.patience = callback


def _status(doc, key):
    return "OwnedByOtherUser" if key.Value in doc.others else "OwnedByCurrentUser" if key.Value in doc.mine else "NotOwned"


def _check_out(doc, keys, options):
    assert not doc.IsModifiable, "Revit wants no transaction for this"
    if doc.central is not None:
        raise doc.central
    for _ in range(doc.locked_for):
        if not options.patience.ShouldWaitForLockAvailability():
            raise Refusal("Editing permissions for the central model are locked.")
    got = [key for key in keys if key.Value not in doc.others and key.Value not in doc.unheard]
    doc.borrowed_now += [key.Value for key in got if key.Value not in doc.mine]
    doc.mine.update([key.Value for key in got])
    return got


class Selection(object):
    """What is selected in Revit."""

    def __init__(self, elements=()):
        self.keys = [element.Id for element in elements]

    def GetElementIds(self):
        return list(self.keys)

    def SetElementIds(self, keys):
        self.keys = list(keys)


class HashSet(set):
    Add = set.add


def _inches(units, spec, feet, for_editing):
    return u"{0:g}\"".format(round(feet * 12, 4))


def modules(doc, alerts=None):
    """{name: module} for sys.modules: the Revit API, and pyrevit with this document active."""
    found = revit_legends.modules(doc, alerts)
    db = found["Autodesk.Revit.DB"]
    for kind in (Material, FloorType, CeilingType, RoofType, Family, FamilySymbol, FamilyInstance, Transaction):
        setattr(db, kind.__name__, kind)
    db.SubTransaction, db.FilteredElementCollector, db.StorageType = revit_grids.SubTransaction, Collector, revit_numbers.Names()
    db.SpecTypeId = plain(Length="length", Reference=plain(Material=MATERIAL))
    db.UnitFormatUtils = plain(Format=staticmethod(_inches))
    db.NamingUtils = plain(IsValidName=staticmethod(lambda name: not any(letter in PROHIBITED for letter in name)))
    db.Options = object
    db.LabelUtils = plain(GetLabelFor=staticmethod(lambda which: {"ALL_MODEL_TYPE_MARK": "Type Mark"}[which]))
    db.Category = plain(GetCategory=staticmethod(lambda doc, which: doc.category(which)))
    db.BuiltInFailures = plain(GeneralFailures=plain(DuplicateValue=DUPLICATE))
    db.ICentralLockedCallback, db.TransactWithCentralOptions = object, Options
    db.WorksharingUtils = plain(
        GetCheckoutStatus=staticmethod(_status), CheckoutElements=staticmethod(_check_out),
        GetWorksharingTooltipInfo=staticmethod(lambda doc, key: plain(Owner=doc.others.get(key.Value) or doc.unheard.get(key.Value) or "")),
        GetModelUpdatesStatus=staticmethod(lambda doc, key: "UpdatedInCentral" if key in doc.newer else "CurrentWithCentral"))
    found["System.Collections.Generic"].HashSet = revit_curves.revit_views.Generic(HashSet)
    if "clr" in found:
        found["clr"].AddReference = lambda name: None
    return found


# -- a project to work on ----------------------------------------------------------------------

def project(workshared=False):
    """A small project in which something is up with most types: see the comments."""
    doc = Document("Harbor Library")
    doc.IsWorkshared = workshared
    revit_numbers.NUMBERS.setdefault("OST_GenericModel", -2000151)

    def material(name, mark="", color=(150, 150, 150)):
        return Material(doc, name, mark, color)
    oak, walnut = material("Oak, white", "WD-01", (205, 172, 125)), material("Walnut", "WD-02", (110, 78, 55))
    carpet, stone = material("Carpet tile", "CPT-01", (88, 96, 110)), material("Limestone, honed", "ST-01", (214, 205, 186))
    tile, paint = material("Porcelain tile", "TL-01", (196, 200, 202)), material("Paint, warm white", "PT-01", (243, 240, 232))
    acoustic, zinc = material("Acoustic tile", "ACT-01", (232, 232, 228)), material("Zinc", "MT-01", (142, 150, 156))
    polished, glass = material("Concrete, polished", "CN-01", (168, 168, 164)), material("Glass, laminated", "GL-01", (190, 215, 220))
    plywood, concrete, gypsum = material("Plywood", color=(190, 160, 120)), material("Concrete, cast in place"), material("Gypsum board", color=(225, 225, 222))
    sealer, underlay = material("Clear sealer", color=None), material("Underlay", color=(70, 70, 70))
    bronze = material("Bronze, brushed", "MT-02", (120, 92, 60))

    slab = ("Structure", 6.0, concrete)
    floors = [
        FloorType(doc, "WD-01 Oak on sleepers", [("Finish1", 0.75, oak), ("Substrate", 0.5, plywood), slab]),                    # missing
        FloorType(doc, "CPT-03 Carpet tile", [("Finish1", 0.25, carpet), ("Membrane", 0.0, underlay), slab], "CPT-03"),         # another mark, in its name, too
        FloorType(doc, "WD-05 Walnut", [("Finish1", 0.75, walnut), slab], "WD-05"),                                             # a name that another type has
        FloorType(doc, "Limestone 3/4\"", [("Finish1", 0.75, stone), ("Substrate", 1.25, None), slab], "ST-01"),                 # in sync
        FloorType(doc, "Polished concrete", [("Finish1", 0.05, sealer), ("Structure", 6.0, polished)]),                         # the sealer has no mark
        FloorType(doc, "Raised floor", [("Finish1", 0.5, None), ("Structure", 1.5, bronze)]),                                   # only a layer that doesn't show
        FloorType(doc, "Concrete slab 6\"", [slab]),                                                                            # nothing to go by
        FloorType(doc, "TL-01 Porcelain", [("Finish1", 0.375, tile), ("Substrate", 0.5, None), slab])]                          # not placed
    FloorType(doc, "WD-02 Walnut", [slab], category="OST_StructuralFoundation", family="Foundation Slab")
    ceilings = [
        CeilingType(doc, "ACT-01 2x4 grid", [("Finish1", 0.75, acoustic)], "ACT-01"),
        CeilingType(doc, "Painted gypsum", [("Structure", 3.625, None), ("Finish1", 0.625, gypsum), ("Finish2", 0.01, paint)], "PT-1"),
        CeilingType(doc, "Plain", None, family="Basic Ceiling")]
    panel, mullion = Kind(doc, "Laminated glass", "OST_CurtainWallPanels", parameters=[Parameter("Material", glass)]), Kind(
        doc, "2 1/2\" x 5\"", "OST_CurtainWallMullions", parameters=[Parameter("Material")])
    roofs = [
        RoofType(doc, "Zinc over oak soffit", [("Finish1", 0.05, zinc), ("Structure", 9.5, None), ("Finish2", 0.75, oak)]),      # two faces that show
        RoofType(doc, "Skylight", None, parts={"AUTO_PANEL": panel, "AUTO_MULLION_INTERIOR_GRID1": mullion})]
    counter, bench, planter = Family(doc, "Reception counter"), Family(doc, "Bench"), Family(doc, "Planter", in_place=True)
    ramp = FamilySymbol(doc, Family(doc, "Ramp", in_place=True), "Ramp", category="OST_Floors")
    generic = [
        FamilySymbol(doc, counter, "ST-01 Stone top", parameters=[Parameter("Top", stone), Parameter("Base"), Parameter("Length", spec=Spec("length"), storage="Double")]),
        FamilySymbol(doc, counter, "Two materials", parameters=[Parameter("Top", stone), Parameter("Base", walnut)]),
        FamilySymbol(doc, bench, "72\""), FamilySymbol(doc, planter, "Planter")]
    seat = Parameter("Seat").Id.Value

    first = [Placed(doc, floors[0]), Placed(doc, floors[0]), Placed(doc, floors[1]), Placed(doc, floors[3], paint=[paint]), Placed(doc, ceilings[0]),
             Placed(doc, ceilings[1]), FamilyInstance(doc, generic[0], shape=[stone, plywood])]
    second = [Placed(doc, kind) for kind in floors[1:7] + ceilings] + [
        Placed(doc, roofs[0]), Placed(doc, roofs[1], grids=[grid([Placed(doc, panel)], [Placed(doc, mullion)])]),
        FamilyInstance(doc, generic[1], shape=[stone, walnut]), FamilyInstance(doc, generic[2], parameters=[Parameter("Seat", oak, number=seat)]),
        FamilyInstance(doc, generic[2], parameters=[Parameter("Seat", walnut, number=seat)]), FamilyInstance(doc, generic[3], shape=[bronze]),
        FamilyInstance(doc, ramp, shape=[concrete])]
    doc.ActiveView = View(doc, "Level 1", shows=first)
    doc.other_view = View(doc, "Level 2", shows=second)
    doc.sheet = ViewSheet(doc, "A-101", "Plans", [doc.ActiveView])
    doc.sheet.breaks = True
    doc.first, doc.second = first, second
    return doc


named = revit_legends.named
