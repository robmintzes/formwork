# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that Tag Doctor uses: tags of elements, materials, rooms and areas, what they are on here and in links, text notes, views on sheets, and the windows that are open.

It is not evidence about Revit. What it does the same is what Autodesk documents, or what the original tool measured in Revit 2024 and 2025: a material tag has no text until its view is
drawn, a tag that lost something in a link gives no reference to it, an empty value prints a question mark and the values run together, the active view can't be changed while a transaction is
open, Revit can't close its last view, a sheet that is open draws the views on it, and of a user who is in a view on a sheet Revit names that view as the open one until another is opened. What nobody knows can be switched: ``late`` has a view drawn only at the second look, ``pulls`` has a
tag jump when it is put on something, ``never_again`` has Revit refuse to put a tag that is on nothing on something, and ``stays`` keeps a tag from moving back.

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
import types

try:
    from tests.support import revit_curves, revit_grids
except ImportError:         # on IronPython, with this folder on the path
    import revit_curves
    import revit_grids

plain, ElementId, NONE, Element = revit_curves.plain, revit_curves.ElementId, revit_curves.NONE, revit_curves.Element
Refusal, BadArgument, Transform = revit_curves.InvalidOperationException, revit_curves.ArgumentException, revit_curves.revit_families.Transform


class XYZ(revit_curves.XYZ):
    def __add__(self, other):
        return XYZ(self.X + other.X, self.Y + other.Y, self.Z + other.Z)

    def __sub__(self, other):
        return XYZ(self.X - other.X, self.Y - other.Y, self.Z - other.Z)

    def __mul__(self, factor):
        return XYZ(self.X * factor, self.Y * factor, self.Z * factor)

    def IsAlmostEqualTo(self, other, within=1e-9):
        return self.DistanceTo(other) <= within


CATEGORIES = {}
for _place, _name in enumerate((
        "Doors", "DoorTags", "Windows", "WindowTags", "Walls", "WallTags", "Furniture", "FurnitureTags", "Casework", "CaseworkTags", "Rooms", "RoomTags", "Areas", "AreaTags", "Materials",
        "MaterialTags", "MultiCategoryTags", "KeynoteTags", "SpanDirectionSymbol", "RevisionCloudTags", "TextNotes", "Views", "Sheets")):
    CATEGORIES["OST_" + _name] = -2000100 - _place
WORDS = {"DoorTags": "Door Tags", "WindowTags": "Window Tags", "WallTags": "Wall Tags", "FurnitureTags": "Furniture Tags", "CaseworkTags": "Casework Tags", "RoomTags": "Room Tags",
         "AreaTags": "Area Tags", "MaterialTags": "Material Tags", "MultiCategoryTags": "Multi-Category Tags", "KeynoteTags": "Keynote Tags", "SpanDirectionSymbol": "Span Direction Symbol",
         "RevisionCloudTags": "Revision Cloud Tags", "TextNotes": "Text Notes"}
MARK, TYPE_MARK, DESCRIPTION, NUMBER, NAME, KEYNOTE = "ALL_MODEL_MARK", "ALL_MODEL_TYPE_MARK", "ALL_MODEL_DESCRIPTION", "ROOM_NUMBER", "ROOM_NAME", "KEYNOTE_PARAM"


class Id(ElementId):
    """Also of a built-in category."""

    def __init__(self, value):
        ElementId.__init__(self, CATEGORIES[value] if isinstance(value, type("")) else value)


Id.InvalidElementId = NONE


class Category(object):
    def __init__(self, name):
        self.BuiltIn, self.Id, self.Name = "OST_" + name, ElementId(CATEGORIES["OST_" + name]), WORDS.get(name, name)


class Kind(Element):
    """A type. ``said`` is {parameter: text}."""

    def __init__(self, doc, family, name, category, **said):
        Element.__init__(self, doc, name)
        self.FamilyName, self.Category, self.said = family, Category(category), said

    @property
    def Name(self):
        raise AttributeError("Name")

    def get_Parameter(self, which):
        return asked(self, which)


class FamilySymbol(Kind):
    IsActive = True


def asked(element, which):
    return plain(AsString=staticmethod(lambda: element.said[which])) if which in element.said else None


class Thing(Element):
    """An element that has a tag. ``at`` is the middle of its box, ``size`` its width and depth, ``materials`` are those of the element, and ``faces`` {reference's face: material, or None for one without its
    own}, of which ``painted`` are {face: material} those that are painted."""

    def __init__(self, doc, kind, at, size=(3, 1), materials=(), **said):
        Element.__init__(self, doc, kind._name if kind is not None else "")
        self.kind, self.at, self.size, self.said, self.materials, self.out_of = kind.Id if kind is not None else NONE, at, size, said, [each.Id for each in materials], []
        self.Category, self.faces, self.painted = kind.Category if kind is not None else None, {}, {}

    def get_Parameter(self, which):
        return asked(self, which)

    def GetTypeId(self):
        return self.kind

    def get_BoundingBox(self, view):
        if self.at is None:
            return None
        x, y, (w, d) = self.at[0], self.at[1], self.size
        return plain(Min=XYZ(x - w / 2.0, y - d / 2.0, 0), Max=XYZ(x + w / 2.0, y + d / 2.0, 7), Transform=Transform())

    def GetMaterialIds(self, paint):
        return [] if paint else list(self.materials)

    def GetGeometryObjectFromReference(self, reference):
        if reference.face not in self.faces:
            raise BadArgument("There is no such geometry.")
        of = self.faces[reference.face]
        return plain(MaterialElementId=of.Id if of is not None else NONE, paint=self.painted.get(reference.face))


class Material(Thing):
    def __init__(self, doc, name, mark="", description=""):
        Thing.__init__(self, doc, None, None, **{MARK: mark, DESCRIPTION: description})
        self._name, self.Category = name, Category("Materials")


class SpatialElement(Thing):
    """A room or an area, from one corner to the other. Without ``at`` it isn't placed, and with an ``area`` of 0 it isn't enclosed."""

    def __init__(self, doc, number, name, at, size=(20, 12), area=240.0, category="Rooms"):
        Thing.__init__(self, doc, None, at, size, **{NUMBER: number, NAME: name})
        self._name, self.Category, self.Area = name, Category(category), area if at is not None else 0.0

    @property
    def Location(self):
        return plain(Point=XYZ(*self.at)) if self.at is not None else None


class Reference(object):
    """To an element, or to one in a link."""

    def __init__(self, element, link=None, face=None):
        self.face = face
        self.ElementId, self.LinkedElementId = (link.Id, element.Id) if link is not None else (element.Id, NONE)

    def CreateLinkReference(self, link):
        made = Reference.__new__(Reference)
        made.face, made.ElementId, made.LinkedElementId = self.face, link.Id, self.ElementId
        return made

    def CreateReferenceInLink(self):
        return self


class LinkElementId(object):
    def __init__(self, link, element, host=NONE):
        self.LinkInstanceId, self.LinkedElementId, self.HostElementId = link, element, host


class RevitLinkType(Element):
    loaded, AttachmentType = True, "Overlay"

    @staticmethod
    def IsLoaded(doc, key):
        return doc.GetElement(key).loaded


class RevitLinkInstance(Element):
    """``source`` is the linked document, or None while it isn't loaded."""

    def __init__(self, doc, name, source, origin=None):
        Element.__init__(self, doc, name + ".rvt : 1")
        kind = RevitLinkType(doc, name + ".rvt")
        self.kind, self.source, self.place, self.Category, kind.loaded = kind.Id, source, Transform(origin or XYZ()), None, source is not None

    def GetLinkDocument(self):
        return self.source

    def GetTypeId(self):
        return self.kind

    def GetTotalTransform(self):
        return self.place


# -- tags ----------------------------------------------------------------------------------------

class Tag(Element):
    """``on`` are references. ``shows`` are the parameters that its family prints. ``keeps`` is what it prints as long as nothing has it worked out again, as a tag that is out of date does."""

    def __init__(self, doc, kind, view, on, head, shows, leader=False, keeps=None):
        Element.__init__(self, doc, kind._name)
        self.kind, self.OwnerViewId, self.on, self.head, self.shows, self.HasLeader, self.keeps = kind.Id, view.Id, list(on), XYZ(*head), shows, leader, keeps
        self.Category, self.Pinned, self.drawn_text, self.TagOrientation, self.angle, self.dependents = kind.Category, False, None, "Horizontal", 0.0, []
        self.GroupId, self.DesignOption, self.end, self.elbow, self.drifts = NONE, None, None, None, False

    def GetTypeId(self):
        return self.kind

    def IsHidden(self, view):
        return self.Id.Value in view.hides

    def GetLeaderEnd(self, reference):
        if self.end is None:
            raise Refusal("There is no leader end because the tag does not use a free end leader.")
        return self.end

    def HasLeaderElbow(self, reference):
        return self.elbow is not None

    def GetLeaderElbow(self, reference):
        return self.elbow

    def GetDependentElements(self, wanted):
        return [self.Id] + self.dependents

    LeaderEndCondition = property(lambda self: "Free" if self.end is not None or self.unsaid else "Attached")
    unsaid = False              # whether Revit doesn't say where its leader ends

    @property
    def TagHeadPosition(self):
        return self.head

    @TagHeadPosition.setter
    def TagHeadPosition(self, point):
        self.Document.must_be_open()
        if self.Pinned:
            raise Refusal("The tag is pinned.")
        self.head = point

    def _there(self):
        """[(document, element or None)]"""
        doc, found = self.Document, []
        for reference in self.on:
            if reference.LinkedElementId != NONE:
                link = doc.GetElement(reference.ElementId)
                source = link.source if link is not None else None
                found.append((source, source.GetElement(reference.LinkedElementId) if source is not None else None))
            else:
                found.append((doc, doc.GetElement(reference.ElementId)))
        return found

    def worked_out(self):
        text = ""
        for source, element in self._there():
            for which in self.shows:
                of = source.GetElement(element.GetTypeId()) if element is not None and which == TYPE_MARK else element
                text += (of.said.get(which) if of is not None else "") or "?"
        return text or "?"

    @property
    def TagText(self):
        if self.keeps is not None:
            return self.keeps
        return self.worked_out()


class IndependentTag(Tag):
    IsMaterialTag = property(lambda self: self.Category.BuiltIn == "OST_MaterialTags")

    @property
    def TagText(self):
        if self.IsMaterialTag:
            return self.drawn_text or ""
        return Tag.TagText.fget(self)

    def worked_out(self):
        if not self.IsMaterialTag:
            return Tag.worked_out(self)
        text = ""
        for reference, (source, element) in zip(self.on, self._there()):
            material = element.faces.get(reference.face) if element is not None else None
            material = element.painted.get(reference.face, material) if element is not None else None
            values = [material.said.get(which) if material is not None else "" for which in self.shows]
            text += "".join(value or "?" for value in values) if material is not None else ""
        return text

    @property
    def IsOrphaned(self):
        return any(reference.LinkedElementId != NONE and element is None for reference, (_, element) in zip(self.on, self._there()))

    def GetTaggedReferences(self):
        """What is gone from a link isn't among them."""
        return [reference for reference, (_, element) in zip(self.on, self._there()) if reference.LinkedElementId == NONE or element is not None or self.Document.GetElement(reference.ElementId).source is None]

    def GetTaggedElementIds(self):
        """Also of what is gone."""
        return [LinkElementId(each.ElementId, each.LinkedElementId) if each.LinkedElementId != NONE else LinkElementId(NONE, NONE, each.ElementId) for each in self.on]

    def AddReferences(self, references):
        self.Document.must_be_open()
        if self.Document.never_again and not self.GetTaggedReferences():
            raise Refusal("The tag does not have a valid reference.")
        self.on = (self.on if self.Document.keeps_lost else self.GetTaggedReferences()) + list(references)
        if self.Document.pulls:
            self.head = self.head + XYZ(0.5, 0, 0)

    @property
    def RotationAngle(self):
        return self.angle

    @RotationAngle.setter
    def RotationAngle(self, value):
        self.angle = value

    @staticmethod
    def Create(doc, kind, view, reference, leader, orientation, point):
        doc.must_be_open()
        if doc.refuses_tags:
            raise Refusal("The reference can not be tagged.")
        made = IndependentTag(doc, doc.GetElement(kind), doc.GetElement(view), [reference], (point.X + 0.5, point.Y, point.Z), (MARK,), leader)
        made.TagOrientation = orientation
        return made


class SpatialElementTag(Tag):
    TagText = property(lambda self: Tag.TagText.fget(self))
    IsTaggingLink = property(lambda self: bool(self.on) and self.on[0].LinkedElementId != NONE)
    HasElbow = property(lambda self: self.elbow is not None)

    @property
    def LeaderEnd(self):
        if not self.HasLeader:
            raise Refusal("The tag has no leader.")
        return self.end

    @property
    def LeaderElbow(self):
        if self.elbow is None:
            raise Refusal("The leader has no elbow.")
        return self.elbow
    IsOrphaned = property(lambda self: self._there()[0][1] is None)


class RoomTag(SpatialElementTag):
    @property
    def Room(self):
        raise AssertionError("In Revit 2026 this gave IronPython something else.")

    @property
    def TaggedLocalRoomId(self):
        return self.on[0].ElementId if self._there()[0][1] is not None else NONE

    @property
    def TaggedRoomId(self):
        """Of one that is gone Revit doesn't even say in which link it was."""
        source, room = self._there()[0]
        return LinkElementId(NONE, NONE) if source is not None and room is None else LinkElementId(self.on[0].ElementId, self.on[0].LinkedElementId)

    @property
    def IsInRoom(self):
        room = self._there()[0][1]
        return abs(self.head.X - room.at[0]) <= room.size[0] / 2.0 and abs(self.head.Y - room.at[1]) <= room.size[1] / 2.0


class AreaTag(SpatialElementTag):
    Area = property(lambda self: self._there()[0][1])


class TextNote(Element):
    """``width`` and ``height`` are on paper."""

    def __init__(self, doc, view, text, at, width=0.1, height=0.02, side="Left", level="Top"):
        Element.__init__(self, doc, "Text")
        self.OwnerViewId, self.Text, self.Coord, self.Width, self.Height, self.HorizontalAlignment, self.VerticalAlignment = view.Id, text, XYZ(*at), width, height, side, level
        self.BaseDirection, self.Category = view.RightDirection, Category("TextNotes")

    def IsHidden(self, view):
        return self.Id.Value in view.hides


# -- views ---------------------------------------------------------------------------------------

class View(Element):
    """``frame`` is its annotation crop, (left, right, bottom, top), or None, or that of its crop when ``annotation`` is False. ``turned_off`` are the names of categories. ``hides`` are the numbers of what is hidden in it, and ``off`` of what it doesn't draw for another reason."""

    def __init__(self, doc, name, kind="FloorPlan", scale=48, primary=None, template=False, up=None, right=None):
        Element.__init__(self, doc, name)
        self.ViewType, self.Scale, self.IsTemplate, self.primary, self.frame, self.hides, self.off, self.isolates = kind, scale, template, primary, None, [], [], False
        self.annotation, self.turned_off, self.overrides = True, (), {}
        self.Origin, self.RightDirection, self.UpDirection = XYZ(), right or XYZ(1, 0, 0), up or XYZ(0, 1, 0)
        self.Category = Category("Views")

    CropBoxActive = property(lambda self: self.frame is not None)

    def GetElementOverrides(self, key):
        return self.overrides.get(key.Value, "none")

    def SetElementOverrides(self, key, looks):
        self.Document.must_be_open()
        self.overrides = dict(list(self.overrides.items()) + [(key.Value, looks)])

    def GetPrimaryViewId(self):
        return self.primary.Id if self.primary is not None else NONE

    def GetDependentViewIds(self):
        return [each.Id for each in self.Document.all() if isinstance(each, View) and each.primary is self]

    def IsTemporaryHideIsolateActive(self):
        return self.isolates

    def get_Parameter(self, which):
        return plain(AsInteger=staticmethod(lambda: int(self.frame is not None and self.annotation))) if which == "VIEWER_ANNOTATION_CROP_ACTIVE" else None

    def GetCropRegionShapeManager(self):
        left, right, bottom, top = self.frame
        corners = [self.Origin + self.RightDirection * x + self.UpDirection * y for x, y in ((left, bottom), (right, bottom), (right, top), (left, top))]
        loop = [plain(GetEndPoint=staticmethod(lambda end, corner=corner: corner)) for corner in corners]

        def annotation():
            if not self.annotation:
                raise Refusal("View is not allowed to have an annotation crop.")
            return loop
        return plain(GetAnnotationCropShape=staticmethod(annotation), GetCropShape=staticmethod(lambda: [loop]))

    def GetCategoryHidden(self, key):
        return key.Value in [CATEGORIES["OST_" + name] for name in self.turned_off]


class ViewSheet(View):
    def __init__(self, doc, number, name, views):
        View.__init__(self, doc, name, "DrawingSheet", 1)
        self.SheetNumber, self.IsPlaceholder, self.ports = number, False, [Viewport(doc, view, place).Id for place, view in enumerate(views)]

    def GetAllViewports(self):
        return list(self.ports)

    def GetAllPlacedViews(self):
        return [self.Document.GetElement(key).ViewId for key in self.ports]


class Viewport(Element):
    def __init__(self, doc, view, place):
        Element.__init__(self, doc, "Viewport")
        self.ViewId, self.place, self.Category = view.Id, place, None

    def GetBoxOutline(self):
        return plain(MinimumPoint=XYZ(self.place, 0), MaximumPoint=XYZ(self.place + 0.9, 1))


class UIView(object):
    def __init__(self, uidoc, key):
        self.uidoc, self.ViewId = uidoc, key

    def Close(self):
        if len(self.uidoc.open) == 1:
            raise Refusal("Cannot close a project's only open view.")
        self.uidoc.open.remove(self.ViewId)
        self.uidoc.log.append("close " + self.uidoc.Document.GetElement(self.ViewId)._name)

    def ZoomAndCenterRectangle(self, one, other):
        self.uidoc.zoomed = (self.ViewId, one, other)


class UIDocument(object):
    """``log`` is what was opened and closed. ``wont_open`` are the names of views that Revit doesn't open. ``inside`` is the sheet on which the user is in a view, and with ``away`` another project
    is in front."""
    inside, away = None, False

    def __init__(self, doc, view):
        self.Document, self.active, self.open, self.log, self.wont_open, self.zoomed, self.waiting = doc, view, [view.Id], [], (), None, []
        self.picked = []
        self.Selection = plain(SetElementIds=staticmethod(self._pick), GetElementIds=staticmethod(lambda: self.picked))
        self.draw(view)

    def _pick(self, keys):
        self.picked = list(keys)

    def GetOpenUIViews(self):
        return [UIView(self, key) for key in self.open]

    def enter(self, sheet, view):
        """The user double-clicks a view on a sheet."""
        self.open, self.active, self.inside = [view.Id], view, sheet

    @property
    def ActiveView(self):
        return None if self.away else self.active

    @ActiveView.setter
    def ActiveView(self, view):
        if self.Document.IsModifiable:
            raise Refusal("The active view can't be changed while a transaction is open.")
        if view._name in self.wont_open:
            raise BadArgument("The view can not be activated.")
        if self.inside is not None:
            self.open[self.open.index(self.active.Id)], self.inside = self.inside.Id, None
        self.active = view
        self.log.append("open " + view._name)
        if view.Id not in self.open:
            self.open.append(view.Id)
        if self.Document.late:
            self.waiting.append(view)
        else:
            self.draw(view)

    def RefreshActiveView(self):
        pass

    def wait(self):
        """Revit has had the time to draw what is open."""
        while self.waiting:
            self.draw(self.waiting.pop())

    def draw(self, view):
        doc = self.Document
        views = [view] + ([doc.GetElement(key) for key in view.GetAllPlacedViews()] if isinstance(view, ViewSheet) else [])
        for each in views:
            whole = each.primary or each
            left, right, bottom, top = each.frame if each.primary is not None and each.frame is not None else (-1e9, 1e9, -1e9, 1e9)
            for tag in [tag for tag in doc.all() if isinstance(tag, IndependentTag) and tag.IsMaterialTag and tag.OwnerViewId == whole.Id]:
                if left <= tag.head.X <= right and bottom <= tag.head.Y <= top:
                    tag.drawn_text = tag.worked_out()


# -- the project ---------------------------------------------------------------------------------

class Workset(object):
    def __init__(self, name, is_open=True):
        self.Name, self.IsOpen = name, is_open


class Document(revit_curves.Document):
    """``year`` decides which collectors there are. ``worksets`` are Worksets, ``central`` is the path of the central model, and ``cloud`` (project, model) when it is in the cloud."""
    PathName, central, cloud = "", None, None

    def __init__(self, title="Harbor Library"):
        revit_curves.Document.__init__(self, title)
        self.pulls = False
        self.keeps_lost, self.year, self.late, self.never_again, self.refuses_tags, self.stays, self.IsDetached, self.newer, self.worksets, self.warnings = False, 2026, False, False, False, (), False, {}, [], []
        self.ProjectInformation = plain(Number="", OrganizationName="")

    def share(self, *names):
        self.IsWorkshared, self.worksets = bool(names), [Workset(name) for name in names]

    IsModelInCloud = property(lambda self: self.cloud is not None)

    def GetCloudModelPath(self):
        return plain(GetProjectGUID=staticmethod(lambda: self.cloud[0]), GetModelGUID=staticmethod(lambda: self.cloud[1]))

    def GetWorksharingCentralModelPath(self):
        if not self.IsWorkshared:
            raise Refusal("The document is not workshared.")
        return plain(path=self.central, Empty=not self.central) if self.central is not None else None

    def add(self, element):
        key = revit_curves.Document.add(self, element)
        element.UniqueId = "7c2e4b10-5a1d-4d0e-8f77-{0:08x}".format(key.Value)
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

    def snapshot(self):
        return dict((key, (element, dict(element.__dict__))) for key, element in self.elements.items())

    def restore(self, saved):
        self.elements = dict((key, element) for key, (element, _) in saved.items())
        for element, state in saved.values():
            element.__dict__.clear()
            element.__dict__.update(state)

    def must_be_open(self):
        if not self.IsModifiable:
            raise Refusal("Modifying is forbidden because the document has no open transaction.")

    def IsPainted(self, key, face):
        return face.paint is not None

    def GetPaintedMaterial(self, key, face):
        return face.paint.Id if face.paint is not None else NONE

    def GetWarnings(self):
        return [plain(GetFailureDefinitionId=staticmethod(lambda guid=guid: plain(Guid=guid)), GetFailingElements=staticmethod(lambda keys=keys: keys)) for guid, keys in self.warnings]

    def Delete(self, key):
        self.must_be_open()
        if key.Value in [each.Value for each in self.refuses.get("delete", ())] if isinstance(self.refuses, dict) else False:
            raise Refusal("ElementId cannot be deleted.")
        gone = [key] + [each for each in getattr(self.elements[key.Value], "dependents", []) if each.Value in self.elements]
        for each in gone:
            element = self.elements.pop(each.Value)
            element.IsValidObject = False
            element.__dict__.pop("Category", None)          # nobody can ask what is deleted
        return gone


def move_element(doc, key, way):
    """A tag that is moved has its text worked out again."""
    doc.must_be_open()
    tag = doc.GetElement(key)
    if tag.Pinned:
        raise Refusal("The element is pinned.")
    if tag._name in doc.stays:
        raise BadArgument("The element can not be moved.")
    tag.head, tag.keeps = tag.head + way, None
    if tag.end is not None:
        tag.end = tag.end + way * (0.5 if tag.drifts and way.X < 0 else 1)


class Collector(object):
    """Of the project, of what a view shows, or of what it shows of a link, since Revit 2024."""

    def __init__(self, doc, view=None, link=None):
        if link is not None and doc.year < 2024:
            raise TypeError("FilteredElementCollector() takes at most 2 arguments")
        self.elements = doc.all()
        if view is not None:
            seen = doc.GetElement(view)
            if link is not None:
                self.elements = [each for each in doc.GetElement(link).source.all() if isinstance(each, Thing)]
            else:
                keys = [view, seen.GetPrimaryViewId()]         # a dependent view shows what belongs to the one that it depends on
                self.elements = [each for each in doc.all() if (getattr(each, "OwnerViewId", view) in keys) and each.Id.Value not in seen.hides + seen.off and seen not in getattr(each, "out_of", [])]

    def _some(self, test):
        self.elements = [element for element in self.elements if test(element)]
        return self

    def OfClass(self, kind):
        return self._some(lambda element: isinstance(element, kind))

    def OfCategory(self, name):
        return self._some(lambda element: getattr(element, "Category", None) is not None and element.Category.BuiltIn == name)

    def WhereElementIsNotElementType(self):
        return self._some(lambda element: not isinstance(element, Kind))

    def ToElementIds(self):
        return [element.Id for element in self.elements]

    def __iter__(self):
        return iter(self.elements)


def visible_path(path):
    if path.Empty:
        raise BadArgument("The path is empty.")
    return path.path


def modules(doc, alerts=None):
    found = revit_curves.modules(doc, alerts)
    db = found["Autodesk.Revit.DB"]
    for kind in (XYZ, FamilySymbol, Material, SpatialElement, Reference, RevitLinkInstance, RevitLinkType, IndependentTag, SpatialElementTag, AreaTag, TextNote, View, ViewSheet):
        setattr(db, kind.__name__, kind)
    db.ElementId, db.FilteredElementCollector, db.SubTransaction = Id, Collector, revit_grids.SubTransaction
    db.Element = plain(Name=plain(GetValue=staticmethod(lambda element: element._name)))
    db.BuiltInCategory = plain(**dict((name, name) for name in CATEGORIES))
    db.WorksetKind, db.AttachmentType, db.LeaderEndCondition = plain(UserWorkset="UserWorkset"), plain(Attachment="Attachment", Overlay="Overlay"), plain(Free="Free", Attached="Attached")
    db.FilteredWorksetCollector = lambda source: plain(OfKind=staticmethod(lambda kind: list(source.worksets)))
    db.ModelPathUtils = plain(ConvertModelPathToUserVisiblePath=staticmethod(visible_path))
    db.BuiltInFailures = plain(RoomFailures=plain(**dict((name, plain(Guid=name)) for name in ("RoomsInSameRegion", "RoomsInSameRegionRooms", "RoomsInSameRegionAreas"))))
    db.ElementTransformUtils = plain(MoveElement=staticmethod(move_element))
    db.CheckoutStatus = plain(OwnedByOtherUser="OwnedByOtherUser")
    db.ModelUpdatesStatus = plain(UpdatedInCentral="UpdatedInCentral", DeletedInCentral="DeletedInCentral")
    db.WorksharingUtils = plain(GetCheckoutStatus=staticmethod(lambda source, key: "OwnedByOtherUser" if key in source.borrowed else "NotOwned"),
                                GetModelUpdatesStatus=staticmethod(lambda source, key: source.newer.get(key.Value, "CurrentWithCentral")))
    if "System.Collections" not in found:
        found["System.Collections"] = types.ModuleType("System.Collections")
    return found


# -- a project to work on ------------------------------------------------------------------------

def tag_types(doc):
    """{category: the type of its tags}"""
    return dict((name, FamilySymbol(doc, WORDS[name][:-1], label, name)) for name, label in (
        ("DoorTags", "Mark"), ("WallTags", "Type Mark"), ("FurnitureTags", "Boxed"), ("MaterialTags", "Mark and description"), ("MultiCategoryTags", "Type Mark"), ("RoomTags", "Name and number"),
        ("AreaTags", "Name"), ("KeynoteTags", "Text"), ("SpanDirectionSymbol", "One way")))


def project():
    """Two finish plans and an elevation on three sheets, and a working plan on none. On the plan that is open: doors with and without a mark, one whose tag is out of date, rooms that aren't placed,
    enclosed or under their tag, tags that lost their element, one of them beside a door without a tag, a tag that is hidden and one outside the crop. On the elevation, which isn't drawn:
    tags of four materials, one of them under a text note."""
    doc = Document()
    doc.kinds = tag_types(doc)
    first, second = View(doc, "Level 1 - Finishes"), View(doc, "Level 2 - Finishes")
    lobby, working, legend = View(doc, "Lobby - North", "Elevation", 24), View(doc, "Level 1 - Working"), View(doc, "Door Legend", "Legend", 1)
    View(doc, "Finish Plan", template=True)
    doc.views = dict(first=first, second=second, lobby=lobby, working=working, legend=legend)
    doc.sheets = [ViewSheet(doc, "A-101", "Level 1", [first]), ViewSheet(doc, "A-102", "Level 2", [second]), ViewSheet(doc, "A-601", "Lobby Elevations", [lobby]), ViewSheet(doc, "A-001", "Notes", [])]
    architect = doc.architect = Document("ARCH")
    doc.link = RevitLinkInstance(doc, "ARCH", architect, XYZ(100, 0, 0))
    door = doc.door_kind = FamilySymbol(doc, "Single Flush", "36 x 84", "Doors", **{TYPE_MARK: "D1"})
    plain_door = FamilySymbol(doc, "Single Flush", "30 x 84", "Doors", **{TYPE_MARK: ""})
    glass = FamilySymbol(architect, "Storefront Door", "72 x 96", "Doors", **{TYPE_MARK: "SF"})
    doc.doors = [Thing(doc, door, (10 * place, 0), **{MARK: mark}) for place, mark in enumerate(("101", "102", "", "", "105"))]
    doc.free = Thing(doc, plain_door, (60, 0), **{MARK: "106"})
    doc.linked_door = Thing(architect, glass, (0, 0), **{MARK: "S1"})
    kinds, mark = doc.kinds, (MARK,)

    def on(kind, view, things, head, shows=mark, link=None, face=None, **more):
        return IndependentTag(doc, kinds[kind], view, [Reference(each, link, face) for each in things], head + (0,) * (3 - len(head)), shows, **more)
    doc.fine = [on("DoorTags", first, [each], (each.at[0], 2)) for each in doc.doors[:2]]
    doc.no_mark = [on("DoorTags", first, [each], (each.at[0], 2)) for each in doc.doors[2:4]]
    doc.old = on("DoorTags", first, [doc.doors[4]], (40, 2), keeps="?")
    doc.in_link = on("DoorTags", second, [doc.linked_door], (100, 2), link=doc.link)
    gone = Thing(architect, glass, (90, 90), **{MARK: "S9"})
    doc.beside = on("DoorTags", first, [gone], (60, 1), link=doc.link)
    doc.lost = [on("DoorTags", first, [gone], (200, 50), link=doc.link), on("DoorTags", second, [gone], (210, 50), link=doc.link)]
    del architect.elements[gone.Id.Value]
    doc.rooms = [SpatialElement(doc, "101", "Lobby", (0, 40)), SpatialElement(doc, "102", "Office", None), SpatialElement(doc, "103", "Closet", (60, 40), area=0.0), SpatialElement(doc, "104", "", (90, 40)),
                 SpatialElement(doc, "105", "Library", (120, 40))]
    both, room = (NAME, NUMBER), kinds["RoomTags"]
    doc.room_tags = [RoomTag(doc, room, first, [Reference(each)], head, both) for each, head in zip(doc.rooms, ((0, 40, 0), (30, 40, 0), (60, 40, 0), (90, 40, 0), (170, 40, 0)))]
    paints = [Material(doc, name, code, words) for name, code, words in (("Paint - White", "PT-1", "WHITE"), ("Default Wall", "", ""), ("Drink Rail Face", "MT-73003", ""), ("Brass", "MT-29", "BRUSHED"))]
    doc.materials = paints
    wall = doc.wall = Thing(doc, FamilySymbol(doc, "Basic Wall", "Partition", "Walls", **{TYPE_MARK: "W1"}), (0, 80), (40, 1), paints, **{MARK: ""})
    wall.faces = dict(enumerate(paints))
    values = (MARK, DESCRIPTION)
    lobby.UpDirection = XYZ(0, 1, 0)
    doc.material_tags = [on("MaterialTags", lobby, [wall], (place * 10, 90), values, face=place) for place in range(4)] + [on("MaterialTags", lobby, [wall], (50, 90), values, face=1)]
    doc.working_tag = on("MaterialTags", working, [wall], (5, 90), values, face=0)
    doc.cover = TextNote(doc, lobby, "MT-29", (49, 90.3))
    doc.typed = TextNote(doc, first, "PT-1\nWHITE", (300, 10))
    doc.note = TextNote(doc, first, "ALL WALLS PT-1 U.N.O.", (300, 30))
    doc.hidden = on("DoorTags", first, [doc.doors[0]], (0, 5))
    first.hides = [doc.hidden.Id.Value]
    second.frame = (-50, 250, -50, 100)
    doc.cropped = on("DoorTags", second, [doc.doors[0]], (0, 200))
    doc.symbol = on("SpanDirectionSymbol", first, [doc.doors[0]], (0, 5))
    doc.uidoc = UIDocument(doc, first)
    doc.ActiveView = first
    return doc


def add_links(doc):
    """More links in ``project()``, and a tag of a material in each: one of the same firm by its worksets, one by its job number, one of another firm by its name, one whose signs contradict
    each other, and ARCH, of which nothing is known. The first and the third material have no description, and a second tag in the third prints right. ``doc.more`` is what was made."""
    doc.PathName, doc.ProjectInformation = "C:\\Projects\\Harbor\\Harbor Library.rvt", plain(Number="24102", OrganizationName="Quill & Moor")
    doc.share("Shared Levels and Grids", "Workset1", "QM-Walls", "QM-Ceilings", "QM-Furniture", "Z-Link Architect")
    view, found = doc.views["lobby"], {}
    for place, (name, number, firm, worksets) in enumerate((
            ("Harbor_FFE", "", "", ("Shared Levels and Grids", "QM-Furniture", "QM-Lighting")), ("Harbor_Guest Rooms_24102_R2026", "", "", ()),
            ("Harbor_AOR_0101880", "0101880", "Ellis Vance Architects", ("Shared Levels and Grids", "Core", "Shell", "Stairs")), ("Harbor_Landscape", "", "Quill & Moor", ("Grading", "Paving", "Planting")))):
        source = Document(name)
        source.ProjectInformation = plain(Number=number, OrganizationName=firm)
        source.share(*worksets)
        link = RevitLinkInstance(doc, name, source, XYZ(0, 300 + 50 * place, 0))
        paint = Material(source, "Paint - " + name, "PT-{0}".format(20 + place), "WARM GRAY" if place % 2 else "")
        wall = Thing(source, FamilySymbol(source, "Basic Wall", "Partition", "Walls", **{TYPE_MARK: "W9"}), (0, 0), (40, 1), [paint], **{MARK: ""})
        wall.faces = {0: paint, 1: Material(source, "Plaster", "PL-3", "SMOOTH")}
        found[name] = plain(source=source, link=link, paint=paint, wall=wall,
                            tag=IndependentTag(doc, doc.kinds["MaterialTags"], view, [Reference(wall, link, 0)], (10 * place, 300, 0), (MARK, DESCRIPTION)))
    third = found["Harbor_AOR_0101880"]
    third.fine = IndependentTag(doc, doc.kinds["MaterialTags"], view, [Reference(third.wall, third.link, 1)], (60, 300, 0), (MARK, DESCRIPTION))
    doc.more = found
    return found
