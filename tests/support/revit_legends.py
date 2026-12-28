# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that Material Legend uses: materials with fill patterns, filled regions and their types, text
notes, drafting and legend views, and Extensible Storage.

It runs the tool's real Python in tests, in the browser preview and on pyRevit's IronPython. It is not evidence about
Revit. What it does the same is what Autodesk documents: nothing changes outside a transaction, a background pattern has to be
a drafting one, a line weight is 1 to 16, names of types and views are unique, a note's height is only known after Regenerate and
is on the sheet, a legend view can only be copied, and data in an element is copied along with it. That a type's Name can't be
read in IronPython is so in pyRevit.

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
import math
import types

try:
    from tests.support import revit_curves
except ImportError:         # on IronPython, with this folder on the path
    import revit_curves

plain, ElementId, XYZ, NONE = revit_curves.plain, revit_curves.ElementId, revit_curves.XYZ, revit_curves.NONE
Refusal, BadArgument = revit_curves.InvalidOperationException, revit_curves.ArgumentException
PROHIBITED = u"\\:{}[]|;<>?`~"


class Color(object):
    """Without its three numbers it isn't valid, and has none to give."""

    def __init__(self, *numbers):
        self.numbers, self.IsValid = numbers, bool(numbers)

    def _number(index):
        def read(self):
            if not self.IsValid:
                raise Refusal("The color is not valid.")
            return self.numbers[index]
        return property(read)
    Red, Green, Blue = _number(0), _number(1), _number(2)


class Document(revit_curves.Document):
    """``newer`` are the ids of what somebody has changed in the central model since. ``notes_come_out`` changes the text of every new note, and ``swatches_shift`` the place of every new region, as nobody
    expects of Revit. ``copies_bring`` is what a copied legend view has in it. ``keeps_scale`` is a view template's."""

    def __init__(self, title, unit="feetFractionalInches"):
        revit_curves.Document.__init__(self, title, unit=unit)
        self.notes_come_out, self.swatches_shift, self.copies_bring, self.keeps_scale, self.schemas = None, None, (), False, {}
        self.default_text, self.newer, self.IsDetached = None, [], False
        for style in self.styles:
            style.UniqueId = "style-{0}".format(style.Id.Value)

    def GetElement(self, key):
        if isinstance(key, ElementId):
            return self.elements.get(key.Value)
        return dict((element.UniqueId, element) for element in self.all() if isinstance(element, Element)).get(key)

    def GetDefaultElementTypeId(self, group):
        return self.default_text.Id if self.default_text is not None else NONE

    def Regenerate(self):
        revit_curves.Document.Regenerate(self)
        for note in [element for element in self.all() if isinstance(element, TextNote)]:
            note.measured = True

    def Delete(self, which):
        for key in [which] if isinstance(which, ElementId) else which:
            element = self.elements[key.Value]
            if element.Pinned or element.GroupId != NONE:
                raise BadArgument("ElementId cannot be deleted.")
        return revit_curves.Document.Delete(self, which)

    def must_be_open(self):
        if not self.IsModifiable:
            raise Refusal("Modifying is forbidden because the document has no open transaction.")


class Element(revit_curves.Element):
    unique = 0

    def __init__(self, doc, name, category=None):
        revit_curves.Element.__init__(self, doc, name)
        Element.unique += 1
        self.UniqueId = "{0:08x}-{1:08x}".format(Element.unique, self.Id.Value)
        self.stored, self.values, self.OwnerViewId, self.GroupId, self.IsValidObject = {}, {}, NONE, NONE, True
        self.Category, self.Pinned = None if category is None else doc.category(category), False

    def GetDependentElements(self, wanted):
        """What Revit deletes along with it: ``attached``."""
        return [self.Id] + [element.Id for element in getattr(self, "attached", ())]

    def GetEntity(self, schema):
        return Entity(schema, self.stored.get(schema.guid))

    def SetEntity(self, entity):
        self.Document.must_be_open()
        self.stored = dict(self.stored)
        self.stored[entity.schema.guid] = dict(entity.fields)

    def get_Parameter(self, which):
        if which not in self.values:
            return None

        def write(value):
            self.Document.must_be_open()
            self.values = dict(self.values)
            self.values[which] = value
            return True
        return plain(AsString=staticmethod(lambda: self.values[which]), Set=staticmethod(write), IsReadOnly=False)


# -- Extensible Storage ------------------------------------------------------------------------

class Schema(object):
    registered = {}

    def __init__(self, guid, name, fields):
        self.guid, self.name, self.fields = guid, name, fields

    @staticmethod
    def Lookup(guid):
        return Schema.registered.get("{0}".format(guid))


class SchemaBuilder(object):
    def __init__(self, guid):
        self.guid, self.name, self.fields = "{0}".format(guid), None, []

    def SetSchemaName(self, name):
        if not name.replace("_", "").isalnum():
            raise BadArgument("The name is not acceptable.")
        self.name = name

    def SetReadAccessLevel(self, level):
        pass

    SetWriteAccessLevel = SetReadAccessLevel

    def AddSimpleField(self, name, kind):
        self.fields.append(name)

    def Finish(self):
        if self.name is None or self.guid in Schema.registered:
            raise Refusal("A different Schema with a matching identity already exists.")
        Schema.registered[self.guid] = Schema(self.guid, self.name, self.fields)
        return Schema.registered[self.guid]


class Entity(object):
    def __init__(self, schema, fields=()):
        self.schema, self.valid = schema, fields is not None
        self.fields = dict((name, "") for name in schema.fields)
        self.fields.update(fields or {})

        def write(name, value):
            if name not in self.fields:
                raise BadArgument("The name matches no field in this Entity's Schema.")
            self.fields[name] = value

        def read(name):
            if not self.valid:
                raise Refusal("This Entity is invalid.")
            return self.fields[name]
        self.Set, self.Get = revit_curves.revit_views.Generic(write), revit_curves.revit_views.Generic(read)

    def IsValid(self):
        return self.valid


# -- patterns, materials and types -------------------------------------------------------------

class FillPatternElement(Element):
    """``grids`` are (angle in degrees, offset, segments) in inches."""

    def __init__(self, doc, name, grids=(), target="Drafting", solid=False):
        Element.__init__(self, doc, name)
        self.grids, self.target, self.solid, self.breaks = grids, target, solid, False

    def GetFillPattern(self):
        if self.breaks:
            raise Refusal("The pattern is damaged.")
        grids = [plain(Angle=math.radians(grid[0]), Offset=grid[1] / 12.0, Origin=plain(U=0.0, V=0.0), Shift=(grid[3] if len(grid) > 3 else 0.0) / 12.0,
                       GetSegments=staticmethod((lambda segments: lambda: [each / 12.0 for each in segments])(grid[2]))) for grid in self.grids]
        return plain(GetFillGrids=staticmethod(lambda: grids), Target=self.target, IsSolidFill=self.solid)


class Material(Element):
    """``fg`` and ``bg`` are (pattern or None, (red, green, blue) or None)."""

    def __init__(self, doc, name, fg=(None, (0, 0, 0)), bg=(None, (0, 0, 0)), mark="", description=""):
        Element.__init__(self, doc, name)
        self.values = {"ALL_MODEL_MARK": mark, "ALL_MODEL_DESCRIPTION": description}
        self.look(fg, bg)

    def look(self, fg, bg=(None, (0, 0, 0))):
        self.SurfaceForegroundPatternId, self.SurfaceBackgroundPatternId = [NONE if each[0] is None else each[0].Id for each in (fg, bg)]
        self.SurfaceForegroundPatternColor, self.SurfaceBackgroundPatternColor = [Color(*(each[1] or ())) for each in (fg, bg)]


class ElementType(Element):
    """Its Name can be set, and only read as DB.Element.Name.GetValue reads it."""

    @property
    def Name(self):
        raise AttributeError("Name")

    @Name.setter
    def Name(self, value):
        self.Document.must_be_open()
        self._name = self._checked(value)

    def _checked(self, name):
        if not name.strip() or any(letter in PROHIBITED for letter in name):
            raise BadArgument("name cannot include prohibited characters.")
        if any(type(each) is type(self) and each is not self and each._name.lower() == name.lower() for each in self.Document.all()):
            raise BadArgument("The name is already in use for this element type.")
        return name


def _guarded(name, check=None):
    def write(self, value):
        self.Document.must_be_open()
        if check is not None:
            check(self, value)
        self.__dict__["_" + name] = value
        self.written = self.written + [name]
    return property(lambda self: self.__dict__["_" + name], write)


def _weight(self, value):
    if not 1 <= value <= 16:
        raise BadArgument("lineWeight is not a valid line weight value (it must be within the range of 1-16).")


def _pattern(self, value):
    if value != NONE and not isinstance(self.Document.GetElement(value), FillPatternElement):
        raise BadArgument("The patternId must either be InvalidElementId or represent a valid FillPatternElement.")


def _drafting(self, value):
    _pattern(self, value)
    if value != NONE and self.Document.GetElement(value).target != "Drafting":
        raise BadArgument("The patternId must be a 'Drafting' pattern.")


class FilledRegionType(ElementType):
    def __init__(self, doc, name, masking=False, pattern=None):
        ElementType.__init__(self, doc, name)
        self.values, self.written = {"ALL_MODEL_DESCRIPTION": ""}, []
        self.__dict__.update(_LineWeight=1, _IsMasking=masking, _ForegroundPatternId=pattern.Id if pattern else NONE, _BackgroundPatternId=NONE,
                             _ForegroundPatternColor=Color(0, 0, 0), _BackgroundPatternColor=Color(0, 0, 0))

    LineWeight, IsMasking = _guarded("LineWeight", _weight), _guarded("IsMasking")
    ForegroundPatternId, BackgroundPatternId = _guarded("ForegroundPatternId", _pattern), _guarded("BackgroundPatternId", _drafting)
    ForegroundPatternColor, BackgroundPatternColor = _guarded("ForegroundPatternColor"), _guarded("BackgroundPatternColor")

    def Duplicate(self, name):
        self.Document.must_be_open()
        made = FilledRegionType(self.Document, self._checked(name))
        kept = made.Id, made.UniqueId, made._name
        made.__dict__.update(dict(self.__dict__))
        made.Id, made.UniqueId, made._name = kept
        return made


class TextNoteType(ElementType):
    pass


class ViewFamilyType(ElementType):
    def __init__(self, doc, name, family):
        ElementType.__init__(self, doc, name)
        self.ViewFamily = family


class HostObjAttributes(ElementType):
    """The type of a wall, floor, roof or ceiling, with these materials in its layers; None for a type without layers."""

    def __init__(self, doc, name, materials):
        ElementType.__init__(self, doc, name)
        self.materials = materials

    def GetCompoundStructure(self):
        if self.materials is None:
            return None
        return plain(GetLayers=staticmethod(lambda: [plain(MaterialId=NONE if each is None else each.Id) for each in self.materials]))


# -- what is drawn -----------------------------------------------------------------------------

class CurveLoop(list):
    Append = list.append


class CurveElement(Element):
    pass


class Dimension(Element):
    pass


class Group(Element):
    pass


class ImageInstance(Element):
    pass


class ImportInstance(Element):
    pass


class FamilyInstance(Element):
    pass


class FilledRegion(Element):
    def __init__(self, doc, kind, view, loops):
        Element.__init__(self, doc, "Filled region")
        self.kind, self.OwnerViewId, self.loops, self.border, self.bulges = kind, view, loops, None, False

    @staticmethod
    def Create(doc, kind, view, loops):
        doc.must_be_open()
        if not isinstance(doc.GetElement(kind), FilledRegionType) or doc.GetElement(view) is None or not loops:
            raise BadArgument("The Id typeId is invalid.")
        for loop in loops:
            if any(one.end.DistanceTo(two.start) > 1e-9 for one, two in zip(loop, loop[1:] + loop[:1])):
                raise BadArgument("The input curve loops cannot compose a valid boundary.")
        shift = doc.swatches_shift or XYZ()
        return FilledRegion(doc, kind, view, [[(line.start + shift, line.end + shift) for line in loop] for loop in loops])

    @staticmethod
    def GetValidLineStyleIdsForFilledRegion(doc):
        return [style.Id for style in doc.styles]

    def SetLineStyleId(self, key):
        self.Document.must_be_open()
        if key not in [style.Id for style in self.Document.styles]:
            raise BadArgument("lineStyleId is not a valid line style Id for a filled region.")
        self.border = key

    def GetBoundaries(self):
        """``bulges`` when somebody has made an arc of its first side."""
        found = [[revit_curves.Line(start, end) for start, end in loop] for loop in self.loops]
        if self.bulges:
            found[0][0].Length *= 1.2
        return found

    def GetTypeId(self):
        return self.kind

    def ChangeTypeId(self, key):
        self.Document.must_be_open()
        self.kind = key

    def move(self, way):
        self.loops = [[(start + way, end + way) for start, end in loop] for loop in self.loops]


class TextNote(Element):
    def __init__(self, doc, view, point, text, kind):
        Element.__init__(self, doc, "Text note")
        self.OwnerViewId, self._coord, self._text, self.kind, self.measured, self.HorizontalAlignment = view, point, text, kind, False, "Left"
        self.VerticalAlignment = "Top"

    @staticmethod
    def Create(doc, view, point, text, options):
        doc.must_be_open()
        if not isinstance(doc.GetElement(options.kind), TextNoteType) or not text:
            raise BadArgument("The options structure does not contain a valid text type.")
        made = TextNote(doc, view, point, doc.notes_come_out or text, options.kind)
        made.VerticalAlignment, made.HorizontalAlignment = options.VerticalAlignment, options.HorizontalAlignment
        return made

    @property
    def Height(self):
        return 0.14 / 12 * len(self._text.split("\r")) if self.measured else 0.0

    @property
    def Text(self):
        return self._text + "\r"            # as Revit gives it

    @Text.setter
    def Text(self, value):
        self.Document.must_be_open()
        self._text, self.measured = value, False

    @property
    def Coord(self):
        return self._coord

    @Coord.setter
    def Coord(self, value):
        self.Document.must_be_open()
        self._coord = value

    def move(self, way):
        self._coord = self._coord + way


def text_options(kind):
    return type("TextNoteOptions", (object,), {"kind": kind, "HorizontalAlignment": None, "VerticalAlignment": None})()


def move_element(doc, key, way):
    doc.must_be_open()
    doc.GetElement(key).move(way)


# -- views -------------------------------------------------------------------------------------

class View(Element):
    """``shows`` are the elements that a model view has in it."""

    def __init__(self, doc, name, kind="FloorPlan", scale=48, template=False, shows=()):
        Element.__init__(self, doc, name)
        self.ViewType, self._scale, self.IsTemplate, self.shows, self.can_copy = kind, scale, template, list(shows), True
        self.RightDirection, self.UpDirection, self.breaks = XYZ(1), XYZ(0, 1), False

    @property
    def Name(self):
        return self._name

    @Name.setter
    def Name(self, value):
        self.Document.must_be_open()
        if any(letter in PROHIBITED for letter in value) or any(
                isinstance(each, View) and not isinstance(each, ViewSheet) and each is not self and each.Name == value for each in self.Document.all()):
            raise BadArgument("Name must be unique.")
        self._name = value

    @property
    def Scale(self):
        return self._scale

    @Scale.setter
    def Scale(self, value):
        self.Document.must_be_open()
        if self.Document.keeps_scale:
            raise Refusal("The view's scale is controlled by its view template.")
        self._scale = value

    def CanViewBeDuplicated(self, option):
        return self.can_copy

    def Duplicate(self, option):
        self.Document.must_be_open()
        if not self.can_copy:
            raise Refusal("View cannot be duplicated")
        made = View(self.Document, self.Name + " Copy 1", self.ViewType, self.Scale)
        made.stored = dict(self.stored)
        for bring in self.Document.copies_bring:
            bring(self.Document, made)
        return made.Id


class ViewSheet(View):
    def __init__(self, doc, number, name, views=()):
        View.__init__(self, doc, name, "DrawingSheet", 1)
        self.SheetNumber, self.views = number, views

    def GetAllPlacedViews(self):
        return [view.Id for view in self.views]


def _drafting_view(doc, kind):
    doc.must_be_open()
    if doc.GetElement(kind).ViewFamily != "Drafting":
        raise BadArgument("viewFamilyTypeId is not a valid ViewFamilyType for a drafting view.")
    number = len([each for each in doc.all() if isinstance(each, View)])
    return View(doc, "Drafting {0}".format(number), "DraftingView", 96)


class Placed(Element):
    """A wall, floor, roof or ceiling."""

    def __init__(self, doc, kind, category=None):
        Element.__init__(self, doc, "Placed", category)
        self.kind = kind

    def GetTypeId(self):
        return self.kind.Id


class Wall(Placed):
    pass


class Floor(Placed):
    pass


class RoofBase(Placed):
    pass


class Collector(object):
    def __init__(self, doc, view=None):
        self.elements = doc.all()
        if view is not None:
            seen = doc.GetElement(view)
            if seen.breaks:
                raise Refusal("The view is not valid for element iteration.")
            self.elements = list(seen.shows)

    def _some(self, test):
        self.elements = [element for element in self.elements if test(element)]
        return self

    def OfClass(self, kind):
        return self._some(lambda element: isinstance(element, kind))

    def OfCategory(self, built_in):
        return self._some(lambda element: getattr(element, "Category", None) is not None and element.Category.BuiltInCategory == built_in)

    def WhereElementIsNotElementType(self):
        return self._some(lambda element: not isinstance(element, ElementType))

    def WherePasses(self, test):
        return self._some(test)

    def FirstElement(self):
        return self.elements[0] if self.elements else None

    def __iter__(self):
        return iter(self.elements)


def modules(doc, alerts=None):
    """{name: module} for sys.modules: the Revit API, and pyrevit with this document active."""
    found = revit_curves.modules(doc, alerts)
    db = found["Autodesk.Revit.DB"]
    for kind in (FillPatternElement, Material, FilledRegionType, TextNoteType, ViewFamilyType, HostObjAttributes, CurveLoop, CurveElement, Dimension,
                 FamilyInstance, Group, ImageInstance, ImportInstance, FilledRegion, TextNote, View, ViewSheet, Wall, Floor, RoofBase):
        setattr(db, kind.__name__, kind)
    db.FilteredElementCollector, db.TextNoteOptions = Collector, text_options
    db.ElementOwnerViewFilter = lambda view: lambda element: getattr(element, "OwnerViewId", NONE) == view
    db.ViewDrafting = plain(Create=staticmethod(_drafting_view))
    db.ViewFamily, db.ViewDuplicateOption = plain(Drafting="Drafting"), plain(Duplicate="Duplicate")
    db.FillPatternTarget = plain(Drafting="Drafting", Model="Model")
    db.HorizontalTextAlignment, db.VerticalTextAlignment = plain(Left="Left", Right="Right"), plain(Top="Top", Middle="Middle")
    db.ElementTransformUtils = plain(MoveElement=staticmethod(move_element))
    db.DisplayUnit = plain(METRIC="METRIC", IMPERIAL="IMPERIAL")
    db.Line = plain(CreateBound=staticmethod(revit_curves.Line))
    db.Element = plain(Name=plain(GetValue=staticmethod(lambda element: element._name)))
    db.WorksharingUtils.GetModelUpdatesStatus = staticmethod(lambda doc, key: "UpdatedInCentral" if key in doc.newer else "CurrentWithCentral")
    db.ModelUpdatesStatus = plain(UpdatedInCentral="UpdatedInCentral", DeletedInCentral="DeletedInCentral")
    storage = types.ModuleType("Autodesk.Revit.DB.ExtensibleStorage")
    storage.Schema, storage.SchemaBuilder, storage.Entity, storage.AccessLevel = Schema, SchemaBuilder, Entity, plain(Public="Public")
    found["Autodesk.Revit.DB.ExtensibleStorage"] = storage
    system = found["System"]
    system.Guid, system.String = str, str
    Schema.registered = {}
    return found


# -- a project to work on ----------------------------------------------------------------------

def project(metric=False):
    """A small project with a dozen materials, most of them on walls, floors, roofs and ceilings, a plan and a section on a sheet,
    two legends and a drafting view."""
    doc = Document("Harbor Library", unit="millimeters" if metric else "feetFractionalInches")
    solid = FillPatternElement(doc, "<Solid fill>", solid=True)
    diagonal = FillPatternElement(doc, "Diagonal up", [(45, 0.0625, ())])
    crosshatch = FillPatternElement(doc, "Crosshatch", [(45, 0.09, ()), (135, 0.09, ())])
    sand = FillPatternElement(doc, "Sand", [(10, 0.08, (0, -0.11), 0.03), (80, 0.11, (0, -0.07), 0.05)])
    tile = FillPatternElement(doc, "12\" x 24\" tile", [(0, 12.0, ()), (90, 24.0, (12.0, -12.0), 12.0)], target="Model")
    planks = FillPatternElement(doc, "6\" planks", [(0, 6.0, ())], target="Model")
    paint = Material(doc, "PT-1_White", fg=(None, (0, 0, 0)), bg=(solid, (243, 240, 232)), mark="PT-1", description="Eggshell, warm white")
    dark = Material(doc, "PT-2_Ink", bg=(solid, (52, 58, 66)), mark="PT-2", description="Matte, ink blue")
    stone = Material(doc, "ST-1_Limestone", fg=(tile, (120, 112, 96)), bg=(solid, (222, 214, 196)), mark="ST-1", description="Honed limestone")
    oak = Material(doc, "WD-1_White Oak", fg=(planks, (150, 112, 70)), bg=(solid, (226, 198, 158)), mark="WD-1", description="White oak, rift cut")
    felt = Material(doc, "FB-1_Felt", fg=(crosshatch, (96, 104, 92)), mark="FB-1")
    terrazzo = Material(doc, "TZ-1_Terrazzo", fg=(sand, (90, 90, 90)), bg=(solid, (234, 230, 224)), mark="TZ-1", description="Terrazzo, gray")
    moebel = Material(doc, u"Möbelplatte", fg=(diagonal, (128, 90, 60)))
    glass = Material(doc, "Glass")
    Material(doc, "CN-1_Concrete", fg=(sand, (140, 140, 140)), mark="CN-1", description="Cast in place")
    Material(doc, "MT-1_Bronze", bg=(solid, (112, 86, 56)), mark="MT-1", description="Bronze, brushed")
    kinds = dict((name, HostObjAttributes(doc, name, layers)) for name, layers in (
        ("Partition", [paint, None, paint]), ("Feature wall", [dark, None]), ("Stone floor", [stone, None]), ("Oak floor", [oak, None]),
        ("Terrazzo", [terrazzo]), ("Felt ceiling", [felt]), ("Curtain wall", None), ("Cabinet wall", [moebel, glass])))
    first = [Wall(doc, kinds["Partition"]), Wall(doc, kinds["Curtain wall"]), Floor(doc, kinds["Stone floor"]), Placed(doc, kinds["Felt ceiling"], "OST_Ceilings")]
    second = [Wall(doc, kinds["Feature wall"]), Floor(doc, kinds["Oak floor"]), Wall(doc, kinds["Cabinet wall"])]
    RoofBase(doc, kinds["Terrazzo"])
    plan, section = View(doc, "Level 1", shows=first), View(doc, "Section 1", "Section", shows=first[:1] + second)
    legend = View(doc, "Door types", "Legend")
    View(doc, "Finish notes", "DraftingView", 12)
    View(doc, "Working plans", template=True)
    doc.sheet = ViewSheet(doc, "A-601", "Finish Legend", [plan, section, legend])
    FilledRegionType(doc, "Mask", masking=True)
    FilledRegionType(doc, "Diagonal Up", pattern=diagonal)
    TextNoteType(doc, "1/8\" Arial")
    doc.default_text = TextNoteType(doc, "3/32\" Arial")
    ViewFamilyType(doc, "Floor Plan", "FloorPlan")
    ViewFamilyType(doc, "Detail View", "Drafting")
    doc.ActiveView = plan
    return doc


def named(doc, name):
    return [element for element in doc.all() if element._name == name][0]
