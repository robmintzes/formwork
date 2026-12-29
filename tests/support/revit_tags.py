# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that Auto Tag uses: plans with rooms, doors and furniture, their tags, linked models, sheets, and the families
of the tags.

It runs the tool's real Python in tests, in the browser preview and on pyRevit's IronPython. It is not evidence about
Revit. What it does the same is what Autodesk documents, or what the source measured in Revit 2022: a tag that is made with a leader has its head
somewhere else than where it was asked for, a tag has no box before Regenerate, its box takes the leader along, every box is along the axes of the
model, also in a view that is turned, a dependent view's tags belong to its primary view, a room's tag can't leave the room without a leader, a family
that is open can't be opened again, and the crop of a view comes in the coordinates of the model.
What HasLeader does to the head of a tag nobody has measured, so here it moves it.

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
import math

try:
    from tests.support import revit_curves, revit_legends, revit_marks, revit_numbers
except ImportError:         # on IronPython, with this folder on the path
    import revit_curves
    import revit_legends
    import revit_marks
    import revit_numbers

plain, ElementId, XYZ, NONE = revit_curves.plain, revit_curves.ElementId, revit_curves.XYZ, revit_curves.NONE
Refusal, BadArgument, Line, Arc = revit_curves.InvalidOperationException, revit_curves.ArgumentException, revit_curves.Line, revit_curves.Arc
Element, Transform, ElementType = revit_legends.Element, revit_curves.revit_families.Transform, revit_legends.ElementType
NUMBERS = revit_numbers.NUMBERS
HOSTS = ["OST_" + _name for _name in (
    "Rooms", "MEPSpaces", "Areas", "Doors", "Windows", "Furniture", "FurnitureSystems", "Casework", "Columns", "StructuralColumns", "Planting", "LightingFixtures",
    "PlumbingFixtures", "SpecialityEquipment", "GenericModel", "ElectricalFixtures", "MechanicalEquipment", "Walls", "Ceilings", "Floors")]


def tag_of(host):
    return (host[:-1] if host.endswith("s") else host) + "Tags"


for _place, _name in enumerate(HOSTS + [tag_of(_host) for _host in HOSTS] + ["OST_MultiCategoryTags", "OST_Views", "OST_InvisibleLines", "OST_ReferenceLines", "OST_SketchLines"]):
    NUMBERS.setdefault(_name, -2900000 - _place)


class Name(str):
    """What db.BuiltInCategory is: a class, for a .NET list of them, with each as an attribute."""


class Id(ElementId):
    """Also of a built-in category."""

    def __init__(self, value):
        ElementId.__init__(self, NUMBERS[value] if isinstance(value, type("")) else value)


Id.InvalidElementId = NONE


def _to_model(view, u, v):
    return view.Origin + view.RightDirection * u + view.UpDirection * v


def turn(degrees, x=0, y=0):
    """What turns something about the origin, and then moves it."""
    angle = math.radians(degrees)
    return Transform(XYZ(x, y), XYZ(math.cos(angle), math.sin(angle)), XYZ(-math.sin(angle), math.cos(angle)))


def _around(points, low, high):
    """A box along the axes of the model."""
    xs, ys = [point.X for point in points], [point.Y for point in points]
    return plain(Min=XYZ(min(xs), min(ys), low), Max=XYZ(max(xs), max(ys), high), Transform=Transform())


# -- the project ---------------------------------------------------------------------------------

class Document(revit_marks.Document):
    """``untaggable`` are the ids of elements that Revit refuses to tag, and ``stuck`` those whose tags it won't move. ``usual`` is {tag category: its
    default type}. ``view_texts`` are [(name, whether it is for views)] of the project's own text parameters. ``open_family`` is the name
    of a family that somebody has open. ``drifting`` are the ids of elements whose tags Revit puts somewhere else when it draws them."""

    def __init__(self, title, unit="feetFractionalInches"):
        revit_marks.Document.__init__(self, title, unit)
        self.untaggable, self.stuck, self.drifting, self.usual, self.view_texts, self.open_family, self.copies = set(), set(), set(), {}, [], None, []
        self.Create = plain(NewRoomTag=staticmethod(self._room_tag), NewSpaceTag=staticmethod(self._space_tag), NewAreaTag=staticmethod(self._area_tag))
        self.no_tag = False         # Revit can return nothing instead of a tag
        self.warns = ()             # the names of the transactions in which a tag that starts outside of its room is a warning

    def GetDefaultFamilyTypeId(self, category):
        found = [kind for name, kind in self.usual.items() if NUMBERS[name] == category.Value]
        return found[0].Id if found else NONE

    @property
    def ParameterBindings(self):
        rows = [(plain(Name=name), InstanceBinding([plain(Id=Id("OST_Views" if for_views else "OST_Doors"))])) for name, for_views in self.view_texts]
        return plain(ForwardIterator=staticmethod(lambda: _Bindings(rows)))

    def Regenerate(self):
        revit_marks.Document.Regenerate(self)
        for tag in [each for each in self.all() if isinstance(each, Tag)]:
            tag.measured = True
            if tag.element.Id.Value in self.drifting:
                tag.head = tag.head + XYZ(1)

    def _spatial(self, kind, element, link, place, view):
        self.must_be_open()
        if self.no_tag:
            return None
        if not element.has(XYZ(*[getattr((link.GetTotalTransform().Inverse.OfPoint if link is not None else lambda point: point)(XYZ(place.U, place.V)), each) for each in "XY"] + [1])):
            self.failures = self.failures + [(name, ("Warning", "The tag is outside of its element.")) for name in self.warns]
        height = 0.0
        return kind(self, self.GetElement(view), self.usual[kind.category], element, link, XYZ(place.U, place.V, height))

    def _room_tag(self, room, place, view):
        link = self.GetElement(room.LinkInstanceId) if room.LinkInstanceId != NONE else None
        element = link.GetLinkDocument().GetElement(room.LinkedElementId) if link is not None else self.GetElement(room.HostElementId)
        return self._spatial(RoomTag, element, link, place, view)

    def _space_tag(self, space, place, view):
        return self._spatial(SpaceTag, space, None, place, view.Id)

    def _area_tag(self, view, area, place):
        return self._spatial(AreaTag, area, None, place, view.Id)

    def EditFamily(self, family):
        if self.IsModifiable:
            raise Refusal("The document is currently modifiable.")
        if family._name == self.open_family:
            raise Refusal("This family is being edited.")
        return _opened(self, family)


def _opened(doc, family):
    if [copy for copy in doc.copies if copy.family is family and not copy.closed]:
        raise Refusal("This family is being edited.")
    doc.copies.append(FamilyCopy(family))
    return doc.copies[-1]


class InstanceBinding(object):
    def __init__(self, categories):
        self.Categories = categories


class _Bindings(object):
    def __init__(self, rows):
        self.rows, self.at = rows, -1

    def MoveNext(self):
        self.at += 1
        return self.at < len(self.rows)

    @property
    def Key(self):
        return self.rows[self.at][0]

    @property
    def Current(self):
        return self.rows[self.at][1]


# -- elements ------------------------------------------------------------------------------------

class Thing(Element):
    """``box`` is (left, bottom, right, top) in its own coordinates, or None for something without a shape, and ``way`` how it stands in its
    model. ``extra`` is a point of it that its geometry doesn't tell about, ``more`` what else is in its geometry, and ``base`` how high it starts."""
    base, more = 0.0, ()

    def __init__(self, doc, category, name, box, height=3.0, way=None):
        Element.__init__(self, doc, name, category)
        self.box, self.height, self.Location, self.way, self.extra = box, height, plain(), way or Transform(), None

    def corners(self):
        """Of what is around it, in its model."""
        left, bottom, right, top = self.box
        return [self.way.OfPoint(XYZ(x, y)) for x, y in ((left, bottom), (right, bottom), (right, top), (left, top))]

    def get_BoundingBox(self, view):
        assert view is None, "a box in a view makes Revit draw the view"
        return _around(self.corners() + ([self.extra] if self.extra else []), self.base, self.base + self.height) if self.box is not None else None

    def get_Geometry(self, options):
        """Revit builds walls itself, and what is of a family has the shape of the family, turned and moved."""
        corners = self.corners()
        if self.Category.BuiltInCategory in ("OST_Walls", "OST_Floors", "OST_Ceilings"):
            return [Solid([Line(corners[index - 1], corner) for index, corner in enumerate(corners)])] + list(self.more)
        return [GeometryInstance(self.box, self.height, self.way)] + list(self.more)


class Mesh(object):
    def __init__(self, vertices):
        self.Vertices = vertices


class Solid(object):
    def __init__(self, edges):
        self.Edges = edges


class GeometryInstance(object):
    def __init__(self, box, height, way):
        self.box, self.height, self.Transform = box, height, way

    inside = None               # what is in the family, when it isn't that box

    def GetSymbolGeometry(self):
        return self.inside or SymbolGeometry(self.box, self.height)


class SymbolGeometry(object):
    """What is in a family. Without a ``box`` nothing says where that is, and with nothing ``inside`` it is empty."""

    def __init__(self, box, height=0.0, inside=("a solid",)):
        self.box, self.height, self.inside = box, height, inside

    def __iter__(self):
        return iter(self.inside)

    def GetBoundingBox(self):
        if self.box is None:
            return None
        left, bottom, right, top = self.box
        return _around([XYZ(left, bottom), XYZ(right, top)], 0, self.height)


class Room(Thing):
    category, asks, Area = "OST_Rooms", "IsPointInRoom", 100.0

    def __init__(self, doc, name, outline, point):
        xs, ys = [x for x, _ in outline], [y for _, y in outline]
        Thing.__init__(self, doc, self.category, name, (min(xs), min(ys), max(xs), max(ys)), 9.0)
        self.outline, self.Location = outline, plain(Point=XYZ(point[0], point[1], 0))
        setattr(self, self.asks, self.has)

    def has(self, point):
        """By the angle that the outline makes around the point."""
        around = 0.0
        for index, (x, y) in enumerate(self.outline):
            before = self.outline[index - 1]
            turn = math.atan2(y - point.Y, x - point.X) - math.atan2(before[1] - point.Y, before[0] - point.X)
            around += turn - 2 * math.pi * round(turn / (2 * math.pi))
        return abs(around) > math.pi and 0 <= point.Z <= 9

    def get_Geometry(self, options):
        """An area has none, and a room only when the project works out volumes."""
        return None

    def GetBoundarySegments(self, options):
        points = [XYZ(x, y) for x, y in self.outline]
        return [[plain(GetCurve=staticmethod(lambda line=Line(points[index - 1], point): line)) for index, point in enumerate(points)]]


class Space(Room):
    category, asks = "OST_MEPSpaces", "IsPointInSpace"


class Area(Room):
    category, asks = "OST_Areas", "in_it"


class LinkElementId(object):
    def __init__(self, *keys):
        self.LinkInstanceId, self.LinkedElementId = keys if len(keys) == 2 else (NONE, NONE)
        self.HostElementId = keys[0] if len(keys) == 1 else NONE


class Reference(object):
    def __init__(self, element, link=None):
        self.element, self.link = element, link

    def CreateLinkReference(self, link):
        return Reference(self.element, link)


class RevitLinkInstance(Element):
    """``ways`` is {view's name: how it shows this link}, as ``way`` makes one. Without a ``source`` it isn't loaded."""

    def __init__(self, doc, source, place=None):
        Element.__init__(self, doc, source.Title + " : 1")
        self.source, self.place, self.kind, self.ways = source, place or Transform(), Element(doc, source.Title + ".rvt"), {}
        self.kind.ways = {}         # the same of its type, for views where the link has none of its own

    def GetLinkDocument(self):
        return self.source

    def GetTypeId(self):
        return self.kind.Id

    def GetTotalTransform(self):
        place = self.place
        back = plain(OfPoint=staticmethod(lambda point: XYZ(*[(point - place.Origin).DotProduct(way) for way in (place.BasisX, place.BasisY, place.BasisZ)])))
        return plain(Origin=place.Origin, BasisX=place.BasisX, BasisY=place.BasisY, BasisZ=place.BasisZ, OfPoint=place.OfPoint, Inverse=back)


def way(how, view=None):
    return plain(LinkVisibilityType=how, LinkedViewId=view.Id if view is not None else NONE)


# -- tags ----------------------------------------------------------------------------------------

class TagType(revit_marks.FamilySymbol):
    """``ink`` is what it draws around its head, (left, bottom, right, top) in inches on paper, or None for one that shows nothing. ``outline`` are
    points around it, when it isn't a rectangle."""

    def __init__(self, doc, category, family, name, ink=(-0.3, -0.125, 0.3, 0.125), usual=False, outline=None):
        revit_marks.FamilySymbol.__init__(self, doc, family, name, category=category)
        self.ink, self.IsActive, self.outline = ink, usual, outline
        family.types.append(self)
        if usual:
            doc.usual[category] = self

    def Activate(self):
        self.Document.must_be_open()
        self.IsActive = True


class Tag(Element):
    """What the two kinds of tags share."""
    LEAP = 0.7, 0.4             # where a leader puts the head, on paper in inches

    def __init__(self, doc, view, kind, element, link, head, turned=False):
        Element.__init__(self, doc, "Tag", kind.Category.BuiltInCategory)
        self.view, self.kind, self.element, self.link, self.turned = view, kind, element, link, turned
        self.head, self.leader, self.measured = head, False, False
        self.OwnerViewId = view.Id if view.primary is None else view.primary.Id

    def GetTypeId(self):
        return self.kind.Id

    def ChangeTypeId(self, key):
        self.Document.must_be_open()
        self.kind, self.measured = self.Document.GetElement(key), False

    def refuses(self, point):
        """Why the head can't go there, or None."""

    @property
    def TagHeadPosition(self):
        return self.head

    @TagHeadPosition.setter
    def TagHeadPosition(self, point):
        self.Document.must_be_open()
        if self.element.Id.Value in self.Document.stuck:
            raise Refusal("The tag can't be moved.")
        if self.refuses(point):
            raise BadArgument(self.refuses(point))
        self.head = point

    @property
    def HasLeader(self):
        return self.leader

    @HasLeader.setter
    def HasLeader(self, value):
        self.Document.must_be_open()
        if value and not self.leader:
            self.head = _to_model(self.view, *[inches / 12.0 * self.view.Scale for inches in self.LEAP]) - self.view.Origin + self.head
        self.leader = value

    def _drawn(self):
        """Points around it, without a leader, in the plane of the view."""
        left, bottom, right, top = self.kind.ink
        from_origin, scale = self.head - self.view.Origin, self.view.Scale / 12.0
        u, v = from_origin.DotProduct(self.view.RightDirection), from_origin.DotProduct(self.view.UpDirection)
        return [(u + (-y if self.turned else x) * scale, v + (x if self.turned else y) * scale)
                for x, y in self.kind.outline or ((left, bottom), (right, bottom), (right, top), (left, top))]

    def ink(self):
        """Its box without a leader, (left, bottom, right, top) in the plane of the view."""
        us, vs = [u for u, _ in self._drawn()], [v for _, v in self._drawn()]
        return min(us), min(vs), max(us), max(vs)

    def get_BoundingBox(self, view):
        """Along the axes of the model. A leader goes down to the element."""
        assert view is not None
        if not self.measured or self.kind.ink is None or view.filtered:
            return None
        return _around([_to_model(self.view, u, v) for u, v in self._drawn()] + ([_middle(self.element, self.link)] if self.leader else []), 0, 0)


def _middle(element, link):
    corners = element.corners()
    point = (corners[0] + corners[2]) * 0.5
    return link.place.OfPoint(point) if link is not None else point


class IndependentTag(Tag):
    @staticmethod
    def Create(doc, kind, view, reference, leader, orientation, point):
        doc.must_be_open()
        symbol, element, view = doc.GetElement(kind), reference.element, doc.GetElement(view)
        if not symbol.IsActive or element.Id.Value in doc.untaggable:
            raise Refusal("The reference can not be tagged.\n   at Autodesk.Revit.DB.IndependentTag.Create")
        if symbol.Category.BuiltInCategory not in ("OST_MultiCategoryTags", tag_of(element.Category.BuiltInCategory)):
            raise BadArgument("The ElementId symId can not tag the reference.")
        made = IndependentTag(doc, view, symbol, element, reference.link, point, orientation == "Vertical")
        if leader:
            made.HasLeader = True       # and the point was that of the leader's end
        return made

    def GetTaggedElementIds(self):
        return [LinkElementId(self.link.Id, self.element.Id) if self.link is not None else LinkElementId(self.element.Id)]


class SpatialElementTag(Tag):
    TagOrientation = property(lambda self: "Vertical" if self.turned else "Horizontal", lambda self, value: setattr(self, "turned", value == "Vertical"))

    def refuses(self, point):
        place = self.link.GetTotalTransform().Inverse.OfPoint(point) if self.link is not None else point
        if not self.leader and not self.element.has(XYZ(place.X, place.Y, 1)):
            return "Head position of the tag with no leader could not be located outside of the host element."
        return None


class RoomTag(SpatialElementTag):
    category = "OST_RoomTags"
    TaggedRoomId = property(lambda self: LinkElementId(self.link.Id, self.element.Id) if self.link is not None else LinkElementId(self.element.Id))


class SpaceTag(SpatialElementTag):
    category = "OST_MEPSpaceTags"
    Space = property(lambda self: self.element)


class AreaTag(SpatialElementTag):
    category = "OST_AreaTags"
    Area = property(lambda self: self.element)


def tagged(view, element, kind, at=None, link=None):
    """A tag that somebody has made."""
    made = {"OST_Rooms": RoomTag, "OST_MEPSpaces": SpaceTag, "OST_Areas": AreaTag}.get(element.Category.BuiltInCategory, IndependentTag)(
        view.Document, view, kind, element, link, _middle(element, link) if at is None else at)
    made.measured = True
    return made


# -- views ---------------------------------------------------------------------------------------

class ViewPlan(revit_legends.View):
    """``shows`` are the elements in it, ``crop`` the outlines of its crop in the model, or None, ``annotation`` that of its annotation crop, or None, ``off`` the
    tag categories that are turned off, ``turned`` how far it is turned, in degrees, and ``primary`` the view that it depends on. ``underlay`` is the level that
    shows under it, ``planes`` {plane of its view range: (a level or one of PlanViewRange's own, offset)}, ``filtered`` whether a filter hides its tags, and
    ``offsets`` how far each part of a split crop was moved, which the outlines leave out."""
    offsets = ()
    annotation = underlay = GenLevel = None
    filtered = False

    def GetUnderlayBaseLevel(self):
        return self.underlay.Id if self.underlay is not None else NONE

    def GetViewRange(self):
        return plain(GetLevelId=staticmethod(lambda plane: self.planes[plane][0]), GetOffset=staticmethod(lambda plane: self.planes[plane][1]))

    def __init__(self, doc, name, kind="FloorPlan", scale=48, shows=(), crop=None, turned=0, primary=None, template=False, of_type=None, **texts):
        revit_legends.View.__init__(self, doc, name, kind, scale, template, shows)
        angle = math.radians(turned)
        self.Origin, self.RightDirection, self.UpDirection = XYZ(3, 5, 0), XYZ(math.cos(angle), math.sin(angle)), XYZ(-math.sin(angle), math.cos(angle))
        self.crop, self.off, self.primary, self.of_type, self.texts, self.AreAnnotationCategoriesHidden = crop, set(), primary, of_type, texts, False

    @property
    def CropBoxActive(self):
        return self.crop is not None

    def GetCropRegionShapeManager(self):
        def annotation():
            if len(self.crop or ()) != 1:
                raise Refusal("The view can't have an annotation crop.")
            return loop(self.annotation)

        def loop(outline):
            points = [XYZ(x, y) for x, y in outline]
            return [Line(points[index - 1], point) for index, point in enumerate(points)]

        def offset(index):
            if not 0 <= index < len(self.crop or ()):
                raise BadArgument("The provided region index is invalid.")
            return self.offsets[index] if self.offsets else XYZ()
        return plain(NumberOfSplitRegions=len(self.crop or ()) or 1, GetSplitRegionOffset=staticmethod(offset), GetCropShape=staticmethod(lambda: [loop(outline) for outline in self.crop]), CanHaveAnnotationCrop=len(self.crop or ()) == 1,
                     GetAnnotationCropShape=staticmethod(annotation))

    def GetPrimaryViewId(self):
        return self.primary.Id if self.primary is not None else NONE

    def GetCategoryHidden(self, key):
        return key.Value in [NUMBERS[name] for name in self.off]

    def GetTypeId(self):
        return self.of_type.Id if self.of_type is not None else NONE

    def get_Parameter(self, which):
        if which == "VIEWER_ANNOTATION_CROP_ACTIVE":
            return plain(AsInteger=staticmethod(lambda: int(self.annotation is not None)))
        name = getattr(which, "Name", None)
        return plain(StorageType="String", AsString=staticmethod(lambda: self.texts[name.replace(" ", "_")])) if name and name.replace(" ", "_") in self.texts else None


class OtherView(revit_legends.View):
    """A section, a legend: anything that isn't a plan."""

    def GetPrimaryViewId(self):
        return NONE


def _overrides(view, key):
    link = view.Document.GetElement(key)
    if getattr(link, "nested", False):
        raise BadArgument("The input id is not a valid RevitLinkInstance or RevitLinkType id.")
    return link.ways.get(view._name)


class ViewSheet(revit_legends.ViewSheet):
    IsPlaceholder = False

    def GetPrimaryViewId(self):
        return NONE


class Collector(revit_marks.Collector):
    def __init__(self, doc, view=None, link=None):
        self.elements = doc.all()
        if view is not None:
            seen = doc.GetElement(view)
            if seen.breaks:
                raise Refusal("The view is not valid for element iteration.")
            whole = seen.primary or seen
            self.elements = list(seen.shows) + [tag for tag in doc.all() if isinstance(tag, Tag) and tag.OwnerViewId == whole.Id]
            if link is not None:
                self.elements = [each for each in doc.GetElement(link).source.all() if isinstance(each, Thing)]

    def OwnedByView(self, key):
        return self._some(lambda element: getattr(element, "OwnerViewId", NONE) == key)


# -- the family of a tag -------------------------------------------------------------------------

class TagFamily(revit_marks.Family):
    """``draw(copy)`` makes what is in it. ``shows`` is {type: [parts]} where not all of it shows in each."""

    def __init__(self, doc, name, draw=None, types=None):
        revit_marks.Family.__init__(self, doc, name)
        self.draw, self.types, self.own_types = draw, [], types


class _Manager(object):
    """The types of a family."""

    def __init__(self, copy, names):
        self.copy, self.Types, self.Parameters = copy, [plain(Name=name) for name in names], []
        self.current = self.Types[0] if self.Types else None

    CurrentType = property(lambda self: self.current, lambda self, value: self._open() or setattr(self, "current", value))

    def _open(self):
        self.copy.must_be_open()

    def NewType(self, name):
        self._open()
        self.current = plain(Name=name)

    def Set(self, parameter, value):
        self._open()
        if parameter.IsDeterminedByFormula:
            raise Refusal("The parameter is determined by a formula.")
        parameter.value = value


class FamilyCopy(revit_legends.Document):
    def __init__(self, family):
        revit_legends.Document.__init__(self, family._name + ".rfa")
        self.IsFamilyDocument, self.family, self.closed, self.copies = True, family, False, []
        names = family.own_types if family.own_types is not None else [each._name for each in family.types]
        self.FamilyManager = _Manager(self, names)
        family.draw(self)

    def EditFamily(self, family):
        if self.IsModifiable:
            raise Refusal("The document is currently modifiable.")
        return _opened(self, family)

    def Close(self, save):
        assert all(copy.closed for copy in self.copies), "the innermost first"
        assert save is False and not self.IsModifiable and not [each for each in self.events if each.startswith("commit")]
        self.closed = True

    def value(self, name):
        return [each.value for each in self.FamilyManager.Parameters if each.Definition.Name == name][0]


class Part(Element):
    """Something in a family. ``when(copy)`` says whether it shows."""

    def __init__(self, copy, when=None, category=None):
        Element.__init__(self, copy, "Part", category)
        self.when = when

    def get_Parameter(self, which):
        if which != "IS_VISIBLE_PARAM":
            return None
        return plain(AsInteger=staticmethod(lambda: 1 if self.when is None or self.when(self.Document) else 0))


class CurveElement(Part):
    CurveElementType, IsReferenceLine = "DetailCurve", False

    def __init__(self, copy, curve, when=None, category="OST_Lines", style=None):
        Part.__init__(self, copy, when, category)
        self.GeometryCurve = curve
        self.LineStyle = plain(GraphicsStyleCategory=plain(Id=Id(style))) if style else None


class TextElement(Part):
    def __init__(self, copy, text, at, size=0.09375, width=1.0, when=None, h="Center", v="Middle", **style):
        Part.__init__(self, copy, when)
        self.Text, self.Coord, self.Width, self.Height = text, inch(*at), width / 12.0, size * 1.6 * len(text.split("\r")) / 12.0
        self.HorizontalAlignment, self.VerticalAlignment, self.BaseDirection, self.UpDirection, self.IsTextWrappingActive = h, v, XYZ(1), XYZ(0, 1), False
        found = {"TEXT_FONT": style.get("font", "Arial"), "TEXT_SIZE": size / 12.0, "TEXT_STYLE_BOLD": int(style.get("bold", 0)), "TEXT_STYLE_ITALIC": 0, "TEXT_STYLE_UNDERLINE": 0,
                 "TEXT_WIDTH_SCALE": style.get("narrow", 1.0)}

        def read(which):
            value = lambda: found[which]
            return plain(AsString=staticmethod(value), AsDouble=staticmethod(value), AsInteger=staticmethod(value))
        self.Symbol = plain(get_Parameter=staticmethod(read))


class Sketch(Part):
    def __init__(self, copy, lines):
        Part.__init__(self, copy)
        self.lines = lines

    def GetAllElements(self):
        return [line.Id for line in self.lines]


class FilledRegion(Part):
    def __init__(self, copy, outline, masks=False, when=None):
        Part.__init__(self, copy, when)
        points = [inch(x, y) for x, y in outline]
        self.curves, self.IsMasking, self.kind = [Line(points[index - 1], point) for index, point in enumerate(points)], False, Element(copy, "Region type")
        self.kind.IsMasking = masks
        self.sketch = Sketch(copy, [CurveElement(copy, curve, when, "OST_SketchLines") for curve in self.curves])

    def GetBoundaries(self):
        return [self.curves]

    def GetTypeId(self):
        return self.kind.Id

    def GetDependentElements(self, wanted):
        return [self.Id, self.sketch.Id]


class AnnotationSymbol(Part):
    """``values`` and ``type_values`` are {name: value} of its parameters, in the tag."""

    def __init__(self, copy, family, kind, at=(0, 0), turned=0, when=None, values=(), type_values=()):
        Part.__init__(self, copy, when)
        angle = math.radians(turned)
        self.way = Transform(inch(*at), XYZ(math.cos(angle), math.sin(angle)), XYZ(-math.sin(angle), math.cos(angle)))
        nested = copy.elements.setdefault(-family.Id.Value, family)
        self.Symbol = Element(copy, kind)
        self.Symbol.Family, self.Symbol.Parameters = plain(Id=ElementId(-family.Id.Value), Name=nested._name), [_value(*each) for each in dict(type_values).items()]
        self.Parameters = [_value(*each) for each in dict(values).items()]

    def GetTransform(self):
        return self.way


def _value(name, value):
    kind = "String" if isinstance(value, type("")) else "Integer" if isinstance(value, int) else "Double" if isinstance(value, float) else "ElementId"
    read = staticmethod(lambda: value)
    return plain(Definition=plain(Name=name), StorageType=kind, HasValue=True, AsString=read, AsInteger=read, AsDouble=read)


def parameter(copy, name, value, instance=True, formula=False):
    """A parameter that the family has itself."""
    made = _value(name, value)
    made.value, made.IsInstance, made.IsReadOnly, made.IsDeterminedByFormula = value, instance, False, formula
    copy.FamilyManager.Parameters.append(made)


def inch(x, y):
    return XYZ(x / 12.0, y / 12.0)


def lines(copy, points, **more):
    points = [inch(x, y) for x, y in points]
    return [CurveElement(copy, Line(start, end), **more) for start, end in zip(points, points[1:])]


# -- the modules ---------------------------------------------------------------------------------

def modules(doc, alerts=None, links=True, columns=True):
    """{name: module} for sys.modules: the Revit API, and pyrevit with this document active. Without ``links`` it is a Revit before 2024, and without
    ``columns`` one before 2023."""
    found = revit_marks.modules(doc, alerts)
    db = found["Autodesk.Revit.DB"]
    for kind in (ViewPlan, ViewSheet, RevitLinkInstance, IndependentTag, SpatialElementTag, LinkElementId, Reference, CurveElement, TextElement, FilledRegion, Sketch,
                 AnnotationSymbol, InstanceBinding, Line, Solid, Mesh, GeometryInstance):
        setattr(db, kind.__name__, kind)
    db.SpatialElement, db.Level = Room, revit_curves.Level
    db.PlanViewRange, db.PlanViewPlane = plain(Current=Id(-1010), LevelAbove=Id(-1011), LevelBelow=Id(-1012), Unlimited=Id(-1013)), revit_numbers.Names()
    for name in NUMBERS:
        setattr(Name, name, Name(name) if columns or name != "OST_ColumnTags" else None)
    db.BuiltInCategory = Name
    db.ElementId, db.XYZ, db.UV, db.FilteredElementCollector = Id, XYZ, revit_curves.UV, Collector
    if links:
        ViewPlan.GetLinkOverrides = _overrides
    elif hasattr(ViewPlan, "GetLinkOverrides"):
        del ViewPlan.GetLinkOverrides
    db.View = _ViewClass("View", (object,), {"GetLinkOverrides": _overrides} if links else {})
    db.ElementMulticategoryFilter = lambda wanted: lambda element: getattr(element, "Category", None) is not None and element.Category.BuiltInCategory in list(wanted)
    db.TagOrientation = db.SpatialElementTagOrientation = plain(Horizontal="Horizontal", Vertical="Vertical")
    db.SpatialElementBoundaryOptions = object
    db.StorageType, db.CurveElementType = plain(String="String"), plain(ReferenceLine="ReferenceLine")
    status = db.WorksharingUtils.GetCheckoutStatus

    def asked(doc, key):
        if not doc.IsWorkshared:
            raise Refusal("The document is not workshared.")
        return status(doc, key)
    db.WorksharingUtils.GetCheckoutStatus = asked
    return found


class _ViewClass(type):
    """db.View: every view is one, and what it has depends on the version of Revit."""

    def __instancecheck__(cls, element):
        return isinstance(element, revit_legends.View)
