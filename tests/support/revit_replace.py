# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that Replace Element uses: families that stand on a level or in a wall, their instances with their parameters, tags, dimensions.

It is not evidence about Revit. What it does the same is what Autodesk documents: a type has to be active before anything is made of it, a pinned element can't
be deleted, deleting an element deletes what only depends on it, what stands on a level goes up and down only by its offset, a tag can be put on more elements and taken
off some, only a tag of the right category can be on an element, a 3D view takes tags only while it is locked, and a leader has an end of its own only when that is free.
What nobody has measured can be switched: with ``adds_level`` a new instance lands the height of its level too high, ``one_each`` tags can't be on two elements at once, and
``offset`` is the parameter that moves something up. A tag that has no element left goes, a dimension that measures to less than two places goes, too, and no tag is ever taken
off its last element, because Autodesk doesn't say what that does.

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
import math
import types

try:
    from tests.support import revit_curves
except ImportError:         # on IronPython, with this folder on the path
    import revit_curves

plain, ElementId, XYZ, NONE = revit_curves.plain, revit_curves.ElementId, revit_curves.XYZ, revit_curves.NONE
Refusal, BadArgument, Element = revit_curves.InvalidOperationException, revit_curves.ArgumentException, revit_curves.Element
NUMBERS = {"ALL_MODEL_TYPE_MARK": -1001405, "ALL_MODEL_MARK": -1001203, "ALL_MODEL_INSTANCE_COMMENTS": -1010106, "ELEM_PARTITION_PARAM": -1002053, "PHASE_CREATED": -1012103,
           "PHASE_DEMOLISHED": -1012104, "FAMILY_LEVEL_PARAM": -1001352, "INSTANCE_ELEVATION_PARAM": -1001360, "ELEM_TYPE_PARAM": -1002050, "INSTANCE_FREE_HOST_OFFSET_PARAM": -1001361}
CATEGORIES = {"Floors": ("OST_Floors", -2000032), "Curtain Panels": ("OST_CurtainWallPanels", -2000170), "Curtain Wall Mullions": ("OST_CurtainWallMullions", -2000171),
              "Balusters": ("OST_StairsRailingBaluster", -2000127), "Detail Items": ("OST_DetailComponents", -2002000), "Profiles": ("OST_ProfileFamilies", -2003000),
              "Structural Foundations": ("OST_StructuralFoundation", -2001300), "Material Tags": ("OST_MaterialTags", -2005400), "Keynote Tags": ("OST_KeynoteTags", -2005401),
              "Multi-Category Tags": ("OST_MultiCategoryTags", -2005402)}
BUILT_IN = dict(list(NUMBERS.items()) + list(CATEGORIES.values()))
DATA = {"Double": "autodesk.spec.aec:length-2.0.0", "Integer": "autodesk.spec:spec.int64-2.0.0", "String": "autodesk.spec:spec.string-2.0.0", "ElementId": ""}
HEIGHTS = "Elevation from Level", "Offset from Host"


class Id(ElementId):
    """Also of a built-in parameter."""

    def __init__(self, value):
        ElementId.__init__(self, BUILT_IN[value] if isinstance(value, type("")) else value)


Id.InvalidElementId = NONE


class Category(object):
    def __init__(self, name, number, kind="Model", is_tag=False):
        self.Name, self.Id, self.CategoryType, self.IsTagCategory = name, ElementId(number), kind, is_tag


class Asked(object):
    """A parameter that a family has: ``number`` of Revit's own, ``guid`` of a shared one. ``read_only`` for one that follows from others, ``data`` for what it measures, and
    ``other`` for one that has only the name of another."""

    def __init__(self, name, kind="String", number=None, guid="", read_only=False, start=None, data=None, other=0):
        self.name, self.kind, self.number, self.guid, self.read_only, self.start, self.data, self.other = name, kind, number, guid, read_only, start, DATA[kind] if data is None else data, other


def own(name, kind="String", start=None):
    return Asked({"ALL_MODEL_MARK": "Mark", "ALL_MODEL_INSTANCE_COMMENTS": "Comments", "ELEM_PARTITION_PARAM": "Workset", "PHASE_CREATED": "Phase Created", "PHASE_DEMOLISHED":
                  "Phase Demolished", "FAMILY_LEVEL_PARAM": "Level", "INSTANCE_ELEVATION_PARAM": "Elevation from Level", "INSTANCE_FREE_HOST_OFFSET_PARAM": "Offset from Host", "ELEM_TYPE_PARAM": "Type"}[name], kind, NUMBERS[name], start=start)


ALWAYS = [own("ALL_MODEL_MARK"), own("ALL_MODEL_INSTANCE_COMMENTS"), own("ELEM_PARTITION_PARAM", "Integer", 1), own("PHASE_CREATED", "ElementId"), own("PHASE_DEMOLISHED", "ElementId"),
          own("FAMILY_LEVEL_PARAM", "ElementId"), own("INSTANCE_ELEVATION_PARAM", "Double"),
          own("INSTANCE_FREE_HOST_OFFSET_PARAM", "Double"), own("ELEM_TYPE_PARAM", "ElementId")]


class Parameter(object):
    def __init__(self, element, asked):
        self.element, self.asked = element, asked
        self.Definition = plain(Name=asked.name, GetDataType=staticmethod(lambda: plain(TypeId=asked.data)))
        self.StorageType, self.IsReadOnly, self.IsShared = asked.kind, asked.read_only or asked.name in HEIGHTS and asked.name not in (element.Document.offset, element.Document.deaf), bool(asked.guid)
        self.Id, self.GUID = ElementId(asked.number if asked.number is not None else 900000 + asked.other + sum(ord(letter) for letter in asked.name)), asked.guid

    def _level(self):
        level = self.element.Document.GetElement(self.element.LevelId)
        return level.ProjectElevation if level is not None else 0.0

    @property
    def value(self):
        if self.asked.name in HEIGHTS and self.asked.name != self.element.Document.deaf:
            return self.element.point.Z - self._level()
        return self.element.said.get(self.asked.name, self.asked.start)

    HasValue = property(lambda self: self.value is not None)

    def AsString(self):
        return self.value if self.asked.kind == "String" else None

    def AsDouble(self):
        return self.value or 0.0

    def AsInteger(self):
        return self.value or 0

    def AsElementId(self):
        return self.value if self.value is not None else NONE

    def AsValueString(self):
        if self.asked.kind == "ElementId":
            there = self.element.Document.GetElement(self.value) if self.value is not None else None
            return there._name if there is not None else ""
        return None if self.asked.kind == "String" or self.value is None else "{0}".format(self.value)

    def Set(self, value):
        doc = self.element.Document
        doc.must_be_open()
        if self.IsReadOnly:
            raise Refusal("The parameter is read-only.")
        if type(value) not in {"String": (type(""), type(u"")), "Integer": (int,), "Double": (float,), "ElementId": (ElementId, Id)}[self.asked.kind]:
            raise AssertionError("A {0} for a {1}".format(type(value), self.asked.kind))
        if self.asked.name in doc.refuses_values:
            return False
        if self.asked.name in HEIGHTS and self.asked.name != doc.deaf:
            self.element.point = XYZ(self.element.point.X, self.element.point.Y, self._level() + value)
            return True
        said = dict(self.element.said)
        said[self.asked.name] = value
        self.element.said = said
        for one, other in doc.follow:           # as a depth that is worked out from a width, once Revit regenerates
            if one == self.asked.name:
                doc.pending.append((self.element, other, value))
        return True


class Family(Element):
    """``flips`` for one with a control to flip its hand, and ``control`` is how far that is from its insertion point."""

    def __init__(self, doc, name, category, placement="OneLevelBased", in_place=False, asks=(), flips=True):
        Element.__init__(self, doc, name)
        self.FamilyPlacementType, self.IsInPlace, self.category, self.asks, self.flips, self.control = placement, in_place, category, list(asks), flips, XYZ(0, 0, 0)


class FamilySymbol(Element):
    def __init__(self, doc, family, name, mark="", is_active=True):
        Element.__init__(self, doc, name)
        self.Family, self.FamilyName, self.Category, self.mark, self.IsActive = family, family._name, family.category, mark, is_active

    @property
    def Name(self):
        raise AttributeError("Name")

    def Activate(self):
        self.Document.must_be_open()
        self.IsActive = True

    def get_Parameter(self, which):
        return plain(AsString=staticmethod(lambda: self.mark or None)) if which == "ALL_MODEL_TYPE_MARK" else None

    def GetPreviewImage(self, size):
        return None


class Level(Element):
    def __init__(self, doc, name, height):
        Element.__init__(self, doc, name)
        self.ProjectElevation, self.Category = float(height), doc.kind_of("Levels")


class View3D(Element):
    IsLocked = False


class LocationPoint(object):
    def __init__(self, element):
        self.Point = element.point


def turned(way, angle):
    return XYZ(way.X * math.cos(angle) - way.Y * math.sin(angle), way.X * math.sin(angle) + way.Y * math.cos(angle), way.Z)


class FamilyInstance(Element):
    """``said`` is {name: value} of its parameters. ``parts`` are nested, shared families, and ``over`` one that hangs head down."""

    def __init__(self, doc, symbol, point, level=None, angle=0.0, mirrored=False, **said):
        Element.__init__(self, doc, symbol._name)
        self.type_id, self.point, self.said = symbol.Id, XYZ(*point), dict((name.replace("_", " "), value) for name, value in said.items())
        self.LevelId = level.Id if level is not None else NONE
        self.HandOrientation, self.FacingOrientation = turned(XYZ(-1 if mirrored else 1, 0, 0), angle), turned(XYZ(0, 1, 0), angle)
        self.is_pinned, self.Host, self.SuperComponent, self.OwnerViewId = False, None, None, NONE
        self.GroupId, self.AssemblyInstanceId, self.DesignOption, self.parts, self.is_curve = NONE, NONE, None, [], False
        self.over, self.MEPModel = False, None

    Symbol = property(lambda self: self.Document.GetElement(self.type_id))
    Category = property(lambda self: self.Symbol.Category)
    Location = property(lambda self: "a curve" if self.is_curve else LocationPoint(self))
    Mirrored = property(lambda self: self.HandOrientation.X * self.FacingOrientation.Y - self.HandOrientation.Y * self.FacingOrientation.X < 0)
    CanFlipHand = property(lambda self: self.Symbol.Family.flips is True)
    CanFlipFacing = property(lambda self: self.Symbol.Family.flips == "facing")
    Parameters = property(lambda self: [Parameter(self, asked) for asked in ALWAYS + self.Symbol.Family.asks])

    def get_Parameter(self, which):
        found = [parameter for parameter in self.Parameters if parameter.Id.Value == NUMBERS.get(which)]
        return found[0] if found else None

    @property
    def Pinned(self):
        return self.is_pinned

    @Pinned.setter
    def Pinned(self, value):
        self.Document.must_be_open()
        self.is_pinned = value

    def flipHand(self):
        self.Document.must_be_open()
        self.HandOrientation, self.point = self.HandOrientation * -1, self.point + self.Symbol.Family.control
        return True

    def flipFacing(self):
        self.Document.must_be_open()
        self.FacingOrientation = self.FacingOrientation * -1
        return True

    def GetTotalTransform(self):
        return plain(BasisZ=XYZ(0, 0, -1 if self.over else 1))

    def GetTypeId(self):
        return self.type_id

    def IsValidType(self, key):
        kind = self.Document.GetElement(key)
        return kind.Category is self.Category and kind.Family.FamilyPlacementType == self.Symbol.Family.FamilyPlacementType

    def ChangeTypeId(self, key):
        self.Document.must_be_open()
        if not self.IsValidType(key):
            raise BadArgument("This type is not valid for this element.")
        kept = [asked.name for asked in ALWAYS + self.Document.GetElement(key).Family.asks]
        self.type_id, self.said = key, dict((name, value) for name, value in self.said.items() if name in kept)
        if self.Document.slips:
            self.point = self.point + XYZ(1, 0, 0)
        return NONE

    def GetSubComponentIds(self):
        return [part.Id for part in self.parts]

    def GetDependentElements(self, wanted):
        doc = self.Document
        tags = [each for each in doc.all() if isinstance(each, IndependentTag) and list(each.on) == [self.Id.Value] and not each.links]
        return [each.Id for each in [self] + self.parts + [each for each in doc.all() if isinstance(each, Kept) and each.goes_with(self.Id.Value)] + tags]


class Kept(Element):
    """Something that Revit keeps for itself, or a ``category``, and that goes with an element that it needs."""

    def __init__(self, doc, elements, category=None):
        Element.__init__(self, doc, "Linear")
        self.needs, self.Category = [element.Id.Value for element in elements], Category(category, -2000260, "Annotation") if category else None

    def goes_with(self, number):
        return number in self.needs


class Dimension(Kept):
    """``elements`` are those that it measures to, once for each place."""

    def __init__(self, doc, elements, category="Dimensions"):
        Kept.__init__(self, doc, elements, category)

    References = property(lambda self: [Reference(self.Document.GetElement(ElementId(key))) for key in self.needs])

    def goes_with(self, number):
        return number in self.needs and len([each for each in self.needs if each != number]) < 2


class Reference(object):
    """To an element, or to one in a link."""

    def __init__(self, element):
        self.ElementId, self.LinkedElementId = element.Id if element is not None else ElementId(77), NONE if element is not None else ElementId(5)


class IndependentTag(Element):
    """``on`` is {an element's number: (where its leader ends, or None, where its elbow is, or None)}, and ``links`` how many elements in links it is on, too. With ``faces`` it is on
    two faces of each."""
    IsMaterialTag = False

    def __init__(self, doc, kind, view, elements, head, leader=False, orientation="Horizontal"):
        Element.__init__(self, doc, kind._name)
        self.kind, self.OwnerViewId, self.on, self.TagHead, self.HasLeader = kind.Id, view, dict((element.Id.Value, (None, None)) for element in elements), head, leader
        self.Category = kind.Category
        self.TagOrientation, self.end, self.angle, self.MultiReferenceAnnotationId, self.words = orientation, "Attached", 0.0, NONE, ""
        self.links, self.faces = 0, 1

    @staticmethod
    def Create(doc, kind, view, reference, leader, orientation, point):
        doc.must_be_open()
        kind, element = doc.GetElement(kind), doc.GetElement(reference.ElementId)
        if not isinstance(kind, FamilySymbol) or not doc.fits(kind, element):
            raise BadArgument("The reference can not be tagged.")
        there = doc.GetElement(view)
        if not kind.IsActive or isinstance(there, View3D) and not there.IsLocked or not doc.shows_in(there, element):
            raise BadArgument("The tag can not be placed.")
        return IndependentTag(doc, kind, view, [element], point if not leader else point + XYZ(2, 2, 0), leader, orientation)

    @property
    def TagHeadPosition(self):
        return self.TagHead

    @TagHeadPosition.setter
    def TagHeadPosition(self, point):
        self.Document.must_be_open()
        self.TagHead = point

    @property
    def LeaderEndCondition(self):
        if not self.HasLeader:
            raise Refusal("For this tag leaders are not allowed.")
        return self.end

    @LeaderEndCondition.setter
    def LeaderEndCondition(self, value):
        self.Document.must_be_open()
        self.end = value

    @property
    def RotationAngle(self):
        return self.angle

    @RotationAngle.setter
    def RotationAngle(self, value):
        if self.TagOrientation != "AnyModelDirection":
            raise Refusal("Angle can only be changed for AnyModelDirection orientation.")
        self.angle = value

    def CanLeaderEndConditionBeAssigned(self, value):
        return True

    def GetTypeId(self):
        return self.kind

    def GetTaggedLocalElementIds(self):
        return [ElementId(key) for key in sorted(self.on)] * self.faces

    def GetTaggedReferences(self):
        return [Reference(self.Document.GetElement(ElementId(key))) for key in sorted(self.on)] * self.faces + [Reference(None)] * self.links

    def AddReferences(self, references):
        self.Document.must_be_open()
        if self.Document.one_each:
            raise Refusal("This type of tag does not support multiple references.")
        on = dict(self.on)
        for reference in references:
            if not self.Document.fits(self.Document.GetElement(self.kind), self.Document.GetElement(reference.ElementId)):
                raise BadArgument("The operation failed. Please verify that the references are all taggable.")
            if not self.Document.shows_in(self.Document.GetElement(self.OwnerViewId), self.Document.GetElement(reference.ElementId)):
                raise BadArgument("The operation failed. The element isn't in the view.")
            on[reference.ElementId.Value] = (None, None)
        self.on = on

    def RemoveReferences(self, references):
        self.Document.must_be_open()
        self.on = dict((key, each) for key, each in self.on.items() if key not in [reference.ElementId.Value for reference in references])
        if not self.on and not self.links:
            raise AssertionError("Nobody knows what Revit does with a tag that is on nothing.")

    def _leader(self, reference):
        if not self.HasLeader or reference.ElementId.Value not in self.on:
            raise BadArgument("The specified reference is not currently tagged.")
        return self.on[reference.ElementId.Value]

    def _lay(self, reference, end, elbow):
        self.Document.must_be_open()
        on = dict(self.on)
        on[reference.ElementId.Value] = end, elbow
        self.on = on

    def GetLeaderEnd(self, reference):
        end = self._leader(reference)[0]
        if self.end != "Free":
            raise Refusal("There is no leader end because the tag does not use a free end leader.")
        return end

    def SetLeaderEnd(self, reference, point):
        elbow = self._leader(reference)[1]
        if self.end != "Free":
            raise Refusal("There is no leader end because the tag does not use a free end leader.")
        self._lay(reference, point, elbow)

    def HasLeaderElbow(self, reference):
        return self._leader(reference)[1] is not None

    def GetLeaderElbow(self, reference):
        return self._leader(reference)[1]

    def SetLeaderElbow(self, reference, point):
        self._lay(reference, self._leader(reference)[0], point)


class Document(revit_curves.Document):
    """``goes_too`` is deleted along with an element without being announced. ``refuses_values`` are the names of parameters that keep what they say, ``slips`` moves an
    element when its type is changed, and ``turns`` turns a new one a little. ``unfit`` are the names of tag types that can't be on anything, ``follow`` [(name, name)] of parameters
    of which one sets the other, ``offset`` the parameter that lifts what stands on a level (None: only moving does), ``on_floors`` whether a new one can have a floor as its host,
    ``deaf`` one that can be set and lifts nothing, ``mirrors`` whether Revit can mirror a family without a control, and ``phase_now`` the phase that new ones get."""

    def __init__(self, title="Harbor Library"):
        revit_curves.Document.__init__(self, title)
        self.categories_ = {}
        self.adds_level, self.one_each, self.refuses_values, self.slips, self.turns, self.option, self.IsDetached, self.newer = True, False, (), False, 0.0, None, False, {}
        self.unfit, self.follow, self.offset, self.on_floors, self.mirrors, self.phase_now, self.makes_nothing, self.used = (), (), HEIGHTS[0], True, True, None, False, []
        self.deaf, self.pending = None, []
        self.Create = plain(NewFamilyInstance=staticmethod(self._place))

    def add(self, element):
        key = revit_curves.Document.add(self, element)
        element.UniqueId = "5d1f0c33-0b6e-4c39-9a53-1e0d4a7b8c20-{0:08x}".format(key.Value)
        element.IsValidObject = True
        return key

    def GetElement(self, key):
        """By its id, or by its unique id."""
        if key is None:
            raise BadArgument("A non-optional argument was null")
        if hasattr(key, "Value"):
            return self.elements.get(key.Value)
        found = [element for element in self.elements.values() if element.UniqueId == key]
        return found[0] if found else None

    def must_be_open(self):
        if not self.IsModifiable:
            raise Refusal("Modifying is forbidden because the document has no open transaction.")

    def kind_of(self, name, kind="Model", is_tag=False):
        if name not in self.categories_:
            self.categories_[name] = Category(name, CATEGORIES[name][1] if name in CATEGORIES else -2001000 - len(self.categories_), kind, is_tag)
        return self.categories_[name]

    def fits(self, kind, element):
        """Whether a tag of this type can be on an element."""
        return kind._name not in self.unfit and kind.Category.IsTagCategory and kind.Category.Name in (
            element.Category.Name[:-1] + " Tags", element.Category.Name + " Tags", "Multi-Category Tags", "Keynote Tags")

    def Regenerate(self):
        revit_curves.Document.Regenerate(self)
        for element, name, value in self.pending:
            element.said = dict(element.said, **{name: value})
        self.pending = []

    @staticmethod
    def shows_in(view, element):
        """A view shows what is of its phase, when it has one, and in its range."""
        phase, (low, high) = getattr(view, "phase", None), getattr(view, "range", (-1000, 1000))
        return (phase is None or element.said.get("Phase Created") == phase.Id) and low <= element.point.Z <= high

    def _place(self, point, kind, *more):
        """On a floor and a level, on a level, or on nothing."""
        self.must_be_open()
        structural, level, floor = more[-1], more[-2] if len(more) > 1 else None, more[0] if len(more) > 2 else None
        if len(more) > 1 and level is None:
            raise BadArgument("A non-optional argument was null")
        self.used.append(structural)
        if self.makes_nothing:
            return None
        if not kind.IsActive:
            raise BadArgument("The symbol is not active.")
        if kind.Family.FamilyPlacementType != "OneLevelBased" or kind._name in self.refuses:
            raise BadArgument(self.refuses.get(kind._name, "The family needs a host."))
        up = level.ProjectElevation if self.adds_level and level is not None else 0.0
        made = FamilyInstance(self, kind, (point.X, point.Y, point.Z + up), level, self.turns)
        made.Host = floor if self.on_floors else level
        if self.phase_now is not None:
            made.said = {"Phase Created": self.phase_now.Id}
        return made

    def Delete(self, key):
        self.must_be_open()
        element = self.elements[key.Value]
        if getattr(element, "is_pinned", False):
            raise Refusal("The element is pinned.")
        gone = [self.elements.get(each.Value) for each in element.GetDependentElements(None)] if isinstance(element, FamilyInstance) else [element]
        for part in getattr(element, "parts", []):
            gone += [self.elements.get(each.Value) for each in part.GetDependentElements(None)]
        gone = [each for index, each in enumerate(gone) if each is not None and each not in gone[:index]] + self.goes_too
        for each in self.all():
            if isinstance(each, IndependentTag) and key.Value in each.on:
                each.on = dict((number, look) for number, look in each.on.items() if number != key.Value)
            if isinstance(each, Dimension) and each not in gone:
                each.needs = [number for number in each.needs if number != key.Value]
        for each in gone:
            self.elements.pop(each.Id.Value, None)
            each.IsValidObject = False
        return [each.Id for each in gone]

    def restore(self, saved):
        revit_curves.Document.restore(self, saved)
        for element in self.elements.values():
            element.IsValidObject = True


def move_element(doc, key, way):
    """What stands on a level doesn't go up or down, unless nothing else lifts it."""
    doc.must_be_open()
    doc.GetElement(key).point = doc.GetElement(key).point + (way if doc.offset is None else XYZ(way.X, way.Y, 0))


def mirror_elements(doc, keys, plane, copies):
    doc.must_be_open()
    if copies or not doc.mirrors:
        raise BadArgument("elementsToMirror cannot be mirrored.")

    def across(way):
        return way - plane.normal * (2 * way.DotProduct(plane.normal))
    for element in [doc.GetElement(key) for key in keys]:
        element.HandOrientation, element.FacingOrientation = across(element.HandOrientation), across(element.FacingOrientation)
        element.point = plane.origin + across(element.point - plane.origin)


def rotate_element(doc, key, axis, angle):
    doc.must_be_open()
    element = doc.GetElement(key)
    away = element.point - axis.origin
    element.point = axis.origin + turned(away, angle)
    element.HandOrientation, element.FacingOrientation = turned(element.HandOrientation, angle), turned(element.FacingOrientation, angle)


def modules(doc, alerts=None):
    found = revit_curves.modules(doc, alerts)
    db = found["Autodesk.Revit.DB"]
    for kind in (ElementId, XYZ, FamilyInstance, FamilySymbol, Level, LocationPoint, IndependentTag, Reference, Dimension, View3D):
        setattr(db, kind.__name__, kind)
    db.ElementId = Id
    db.Element = plain(Name=plain(GetValue=staticmethod(lambda element: element._name)))
    db.StorageType = plain(**dict((name, name) for name in ("String", "Integer", "Double", "ElementId", "None")))
    db.CategoryType, db.LeaderEndCondition, db.TagOrientation = plain(Model="Model", Annotation="Annotation"), plain(Free="Free", Attached="Attached"), plain(Horizontal="Horizontal")
    db.BuiltInParameter = plain(**dict((name, name) for name in NUMBERS))
    db.BuiltInCategory = plain(**dict((name, name) for name, _ in CATEGORIES.values()))
    db.Plane = plain(CreateByNormalAndOrigin=staticmethod(lambda normal, origin: plain(normal=normal, origin=origin)))
    db.DesignOption = plain(GetActiveDesignOptionId=staticmethod(lambda doc: doc.option.Id if doc.option is not None else NONE))
    db.ElementTransformUtils = plain(MoveElement=staticmethod(move_element), RotateElement=staticmethod(rotate_element), MirrorElements=staticmethod(mirror_elements))
    db.Line = plain(CreateUnbound=staticmethod(lambda origin, way: plain(origin=origin)))
    db.Structure = plain(StructuralType=plain(NonStructural="NonStructural", Footing="Footing"))
    db.CheckoutStatus = plain(OwnedByOtherUser="OwnedByOtherUser")
    db.ModelUpdatesStatus = plain(UpdatedInCentral="UpdatedInCentral", DeletedInCentral="DeletedInCentral")
    db.WorksharingUtils = plain(GetCheckoutStatus=staticmethod(lambda doc, key: "OwnedByOtherUser" if key in doc.borrowed else "NotOwned"),
                                GetModelUpdatesStatus=staticmethod(lambda doc, key: doc.newer.get(key.Value, "CurrentWithCentral")))
    try:
        from tests.support import revit_grids
    except ImportError:
        import revit_grids
    db.SubTransaction = revit_grids.SubTransaction
    if "System.Collections" not in found:
        found["System.Collections"] = types.ModuleType("System.Collections")
    return found


# -- a project to work on ----------------------------------------------------------------------

def project():
    """Chairs, a table, casework and a light on two levels, with tags and dimensions. The first three chairs are of one type: one is turned, with a tag that has a leader, one is
    mirrored and dimensioned, and one is pinned."""
    doc = Document()
    doc.levels = [Level(doc, "Level 1", 0), Level(doc, "Level 2", 14)]
    furniture, casework, lights, doors = [doc.kind_of(name) for name in ("Furniture", "Casework", "Lighting Fixtures", "Doors")]
    tags = dict((name, doc.kind_of(name, "Annotation", True)) for name in ("Furniture Tags", "Casework Tags", "Multi-Category Tags", "Door Tags"))
    doc.phase = Element(doc, "New Construction")
    finish, width = Asked("Finish", guid="9d0c2f3e-1111-4c4c-8a8a-000000000001"), Asked("Width", "Double", start=2.0)
    chair = Family(doc, "Task Chair", furniture, asks=[finish, Asked("Swivel", "Integer", start=1), Asked("Arm Rests", "Integer")])
    stool, desk = Family(doc, "Stool", furniture, asks=[finish]), Family(doc, "Desk", furniture, asks=[finish, width, Asked("Area", "Double", read_only=True, start=12.0)])
    base = Family(doc, "Base Cabinet", casework, asks=[finish, width, Asked("Swivel", "String"), Asked("Arm Rests", "Integer", read_only=True)])
    tall = Family(doc, u"Hochschrank", casework, asks=[], flips=False)
    door = Family(doc, "Single Flush", doors, "OneLevelBasedHosted")
    doc.kinds = dict((name, FamilySymbol(doc, family, name, mark, active)) for family, name, mark, active in (
        (chair, "Black", "FRN-14", True), (chair, "Red", "FRN-15", False), (stool, "Oak", "FRN-20", True), (desk, "60 x 30", "", True), (base, "24 x 24", "CSW-03", False),
        (tall, u"60 x 200 grün", "", True), (door, "36 x 84", "D1", True), (door, "30 x 84", "D2", True)))
    FamilySymbol(doc, Family(doc, "Lobby Bench", furniture, in_place=True), "Lobby Bench")
    FamilySymbol(doc, Family(doc, "Pendant", lights, "WorkPlaneBased"), "Small")
    doc.tag_kinds = dict((name, FamilySymbol(doc, Family(doc, family, tags[category], "Invalid"), name)) for family, name, category in (
        ("Furniture Tag", "Mark", "Furniture Tags"), ("Furniture Tag", "Mark, boxed", "Furniture Tags"), ("Casework Tag", "Type Mark", "Casework Tags"), ("Any Tag", "Type Mark, any", "Multi-Category Tags"),
        ("Door Tag", "Door", "Door Tags")))
    first, second = doc.levels
    black = doc.kinds["Black"]
    doc.chairs = [FamilyInstance(doc, black, (10, 10, 14), second, math.radians(30), Mark="1", Comments="By the window", Finish="Oak", Swivel=0),
                  FamilyInstance(doc, black, (20, 10, 14), second, math.radians(90), True, Mark="2", Finish="Oak"),
                  FamilyInstance(doc, black, (30, 10, 0.5), first, Mark="3", Arm_Rests=1)]
    doc.chairs[2].is_pinned = True
    for each in doc.chairs:
        each.said = dict(each.said, **{"Phase Created": doc.phase.Id, "Phase Demolished": NONE, "Level": each.LevelId, "Type": each.type_id})
    doc.table = FamilyInstance(doc, doc.kinds["60 x 30"], (15, 20, 14), second, Mark="4")
    doc.door = FamilyInstance(doc, doc.kinds["36 x 84"], (0, 5, 14), second, Mark="201")
    wall = Element(doc, "Basic Wall")
    wall.Category, doc.door.Host = doc.kind_of("Walls"), wall
    doc.views = [Element(doc, "Level 2 - Furniture"), Element(doc, "Level 2 - Enlarged")]
    here, there = [view.Id for view in doc.views]
    mark, any_mark = doc.tag_kinds["Mark"], doc.tag_kinds["Type Mark, any"]
    doc.tags = [IndependentTag(doc, mark, here, doc.chairs[:1], XYZ(12, 13, 14), True), IndependentTag(doc, any_mark, there, doc.chairs[:1], XYZ(8, 13, 14)),
                IndependentTag(doc, mark, here, [doc.chairs[1], doc.table], XYZ(18, 15, 14), True), IndependentTag(doc, doc.tag_kinds["Door"], here, [doc.door], XYZ(1, 5, 14))]
    doc.tags[0].end, doc.tags[0].on = "Free", {doc.chairs[0].Id.Value: (XYZ(10.5, 10, 14), XYZ(11, 13, 14))}
    doc.dimension = Dimension(doc, [doc.chairs[1], wall])
    Kept(doc, doc.chairs[:1])
    doc.ActiveView = doc.views[0]
    return doc
