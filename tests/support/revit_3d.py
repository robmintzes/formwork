# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that 3D by Workset and 3D by Scope Box use: 3D views and their types, texts of views, the Project
Browser, worksets and scope boxes. The last two are Copy Scope Boxes', in revit_links.py.

It is not evidence about Revit. What it does the same is what Autodesk documents: a new view gets a name of its own and the default
template of its type, a section box needs a size, and a workset's visibility can be set whether it is open or not. What a view template
controls can't be changed on a view that has it, and taking the template off leaves its settings: that is how Revit's interface does it.

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
try:
    from tests.support import revit_curves, revit_links
except ImportError:         # on IronPython, with this folder on the path
    import revit_curves
    import revit_links

plain, ElementId, XYZ, NONE = revit_links.plain, revit_links.ElementId, revit_links.XYZ, revit_links.NONE
VIEW_TEMPLATE = -1005150          # the number of the built-in parameter, whatever it is in Revit
Refusal, BadArgument, Element, ScopeBox = revit_links.Refusal, revit_links.BadArgument, revit_links.Element, revit_links.ScopeBox
VIEW_TYPE = ElementId(-1007400)         # one of Revit's own parameters, that views can be sorted by


class Document(revit_links.Document):
    """``refuses`` maps the name of a view to what Revit says when it gets it. ``forgets`` are the names of texts that a view doesn't keep, and ``shows_all``
    makes worksets stay visible. ``read_only`` are names of texts that can't be set. ``sorted_by`` are the parameters that the Project Browser is sorted by: texts, or VIEW_TYPE. ``leaves_out(view)`` is
    its filter. ``browser_fails`` is what Revit says instead of an answer about it. ``paths`` is a Revit since 2026, which says of a folder by which path
    from the view its parameter is found: a parameter in ``of_sheets`` is one of the view's sheet."""

    def __init__(self, title="Harbor Library", worksets=(), unit="feetFractionalInches"):
        revit_links.Document.__init__(self, title, worksets, unit)
        self.read_only, self.paths, self.of_sheets = (), False, ()
        self.refuses, self.forgets, self.shows_all, self.browser_fails, self.usual_3d = {}, (), False, "", None
        self.sorted_by, self.leaves_out, self.browser_name = [], lambda view: False, "Coordination"

    def add(self, element):
        key = revit_links.Document.add(self, element)
        element.UniqueId = "0c5fd7a2-91b4-4e0f-8d3b-6a1e2f7c9b10-{0:08x}".format(key.Value)
        return key

    def GetElement(self, key):
        """By its id, or by its unique id."""
        if key is None:
            raise BadArgument("A non-optional argument was null")
        if hasattr(key, "Value"):
            return self.elements.get(key.Value)
        found = [element for element in self.elements.values() if element.UniqueId == key]
        return found[0] if found else None

    def GetDefaultElementTypeId(self, group):
        return self.usual_3d.Id if group == "ViewType3D" and self.usual_3d is not None else NONE

    def views(self):
        return [element for element in self.all() if isinstance(element, View3D) and not element.IsTemplate]


class ParameterElement(Element):
    """A text that the project gives its views, or a number when it isn't ``is_text``."""

    def __init__(self, doc, name, is_text=True):
        Element.__init__(self, doc, name)
        self.is_text = is_text

    def GetDefinition(self):
        return plain(Name=self._name, element=self)


class ViewFamilyType(Element):
    def __init__(self, doc, name, family="ThreeDimensional", template=None):
        Element.__init__(self, doc, name)
        self.ViewFamily, self.DefaultTemplateId = family, template.Id if template is not None else NONE

    @property
    def Name(self):
        raise AttributeError("Name")


class View(Element):
    """``texts`` is {name: value}. A view template with ``controls`` keeps a view that has it from changing what is in there: names of texts, or
    "worksets"."""

    def __init__(self, doc, name, kind="FloorPlan", texts=None, template=False, controls=()):
        Element.__init__(self, doc, name)
        self.ViewType, self.texts, self.IsTemplate, self.controls = kind, dict(texts or {}), template, controls
        self._template, self.type_id, self.IsAssemblyView = NONE, NONE, False

    @property
    def Name(self):
        return self._name

    @Name.setter
    def Name(self, value):
        self.Document.must_be_open()
        if value in self.Document.refuses:
            raise BadArgument(self.Document.refuses[value])
        if any(isinstance(each, View) and each is not self and each.IsTemplate == self.IsTemplate and each.ViewType == self.ViewType and each._name == value
               for each in self.Document.all()):
            raise BadArgument("Name must be unique.")
        self._name = value

    @property
    def ViewTemplateId(self):
        return self._template

    @ViewTemplateId.setter
    def ViewTemplateId(self, key):
        self.Document.must_be_open()
        self._template = key

    def _held(self, what):
        template = self.Document.GetElement(self._template)
        return template is not None and what in template.controls

    def get_Parameter(self, definition):
        element = definition.element
        if self.Document.GetElement(element.Id) is None or element._name in self.Document.without:
            return None
        name = element._name
        is_held = self._held(name) or name in self.Document.read_only

        def write(value):
            self.Document.must_be_open()
            if is_held:
                raise Refusal("The parameter is read-only.")
            if self.texts.get(name) == value:
                return False                    # Revit may say no to what is so already
            if name not in self.Document.forgets:
                self.texts = dict(self.texts)       # another one, so that a rollback has the one before
                self.texts[name] = value
            return name not in self.Document.locked
        return plain(StorageType="String" if element.is_text else "Integer", IsReadOnly=is_held, AsString=staticmethod(lambda: self.texts.get(name)),
                     Set=staticmethod(write))


class BoundingBoxXYZ(object):
    def __init__(self):
        self.Transform, self.Min, self.Max = revit_curves.revit_families.Transform(), None, None


class View3D(View):
    """``worksets`` is {the number of a workset: "Visible" or "Hidden"}, for those that were set."""
    _is_active = False

    def __init__(self, doc, name, kind=None, texts=None, template=False, controls=()):
        View.__init__(self, doc, name, "ThreeD", texts, template, controls)
        self.worksets, self.box = {}, None
        self.type_id = kind.Id if kind is not None else NONE

    @staticmethod
    def CreateIsometric(doc, key):
        doc.must_be_open()
        kind = doc.GetElement(key)
        if not isinstance(kind, ViewFamilyType) or kind.ViewFamily != "ThreeDimensional":
            raise BadArgument("This View Family Type is not a ThreeDimensional view type.")
        made, template = View3D(doc, "", kind), doc.GetElement(kind.DefaultTemplateId)
        made._name = "3D View {0}".format(made.Id.Value)
        if template is not None:
            made._template, made.texts, made.worksets = template.Id, dict(template.texts), dict(template.worksets)
        return made

    def SetWorksetVisibility(self, workset, value):
        self.Document.must_be_open()
        if workset.IntegerValue not in [each.Id.IntegerValue for each in self.Document.worksets]:
            raise BadArgument("There is no workset with this Id in the document associated with this view.")
        if not self._held("worksets") and not self.Document.shows_all:
            self.worksets = dict(self.worksets)
            self.worksets[workset.IntegerValue] = value

    def GetWorksetVisibility(self, workset):
        return self.worksets.get(workset.IntegerValue, "UseGlobalSetting")

    @property
    def IsSectionBoxActive(self):
        return self._is_active

    @IsSectionBoxActive.setter
    def IsSectionBoxActive(self, value):
        """Nobody has measured whether turning it on gives the view a box around all of the model. Here it does."""
        self.Document.must_be_open()
        if value and not self._is_active:
            self.box = plain(Transform=revit_curves.revit_families.Transform(), Min=XYZ(-999, -999, -999), Max=XYZ(999, 999, 999))
        self._is_active = value

    def SetSectionBox(self, box):
        self.Document.must_be_open()
        if any(getattr(box.Max, axis) - getattr(box.Min, axis) <= 0 for axis in "XYZ"):
            raise BadArgument("Bounding box cannot be empty.")
        self.box = box

    def GetSectionBox(self):
        return self.box

    def corners(self):
        """The corners of its section box, in the model."""
        box = self.box
        return sorted(tuple(round(value, 6) for value in (point.X, point.Y, point.Z)) for point in [
            box.Transform.OfPoint(XYZ(x, y, z)) for x in (box.Min.X, box.Max.X) for y in (box.Min.Y, box.Max.Y) for z in (box.Min.Z, box.Max.Z)])


def corners_of(box):
    """The corners of a scope box."""
    found = set()
    for edge in box.get_Geometry(object()):
        for end in (0, 1):
            point = edge.GetEndPoint(end)
            found.add(tuple(round(value, 6) for value in (point.X, point.Y, point.Z)))
    return sorted(found)


class BrowserOrganization(Element):
    def __init__(self, doc):
        self.Document, self._name = doc, doc.browser_name

    @staticmethod
    def GetCurrentBrowserOrganizationForViews(doc):
        if doc.browser_fails:
            raise Refusal(doc.browser_fails)
        return BrowserOrganization(doc)

    def AreFiltersSatisfied(self, key):
        return not self.Document.leaves_out(self.Document.GetElement(key))

    def GetFolderItems(self, key):
        view, found = self.Document.GetElement(key), []
        if view.IsAssemblyView:
            raise BadArgument("elementId is not a valid Element identifier.")
        for each in self.Document.sorted_by:
            kind = self.Document.GetElement(view.type_id)
            name = (view.texts.get(each._name) or "???") if isinstance(each, ParameterElement) else kind._name if kind is not None else view.ViewType
            own = each.Id if isinstance(each, ParameterElement) else each
            more = {"GetGroupingParameterIdPath": staticmethod(lambda own=own, each=each: ([ElementId(-1005112)] if each in self.Document.of_sheets else []) + [own])}
            found.append(plain(ElementId=own, Name=name, Dispose=staticmethod(lambda: None), **(more if self.Document.paths else {})))
        return found


def modules(doc, alerts=None):
    found = revit_links.modules(doc, alerts)
    db = found["Autodesk.Revit.DB"]
    for kind in (View, View3D, ViewFamilyType, ParameterElement, BrowserOrganization, BoundingBoxXYZ, ElementId, XYZ):
        setattr(db, kind.__name__, kind)
    db.ViewFamily, db.WorksetVisibility = plain(ThreeDimensional="ThreeDimensional", FloorPlan="FloorPlan"), plain(Visible="Visible", Hidden="Hidden")
    db.StorageType, db.ViewType = plain(String="String", Integer="Integer"), plain(ThreeD="ThreeD")

    class Fresh(type):
        Identity = property(lambda self: revit_curves.revit_families.Transform())       # Revit gives another one each time
    db.Transform = Fresh("Transform", (object,), {})
    return found


# -- a project to work on ----------------------------------------------------------------------

def project(workshared=True):
    """A project whose views are sorted by two texts and then by their type. It has five worksets, one of them closed, and six scope boxes, one of them turned."""
    doc = Document("Harbor Library", ("Architecture", "Shared Levels and Grids", "Interiors", u"Möbel", "Links") if workshared else ())
    if workshared:
        doc.worksets[4].IsOpen = False
    category, part = ParameterElement(doc, "View Category"), ParameterElement(doc, "View SubCategory")
    ParameterElement(doc, "View Order", is_text=False)
    doc.sorted_by = [category, part, VIEW_TYPE]
    doc.template = View3D(doc, "3D Coordination", template=True, controls=("worksets", "View SubCategory"), texts={"View SubCategory": "03-Working"})
    doc.types = [ViewFamilyType(doc, "3D View"), ViewFamilyType(doc, "02 - 3D View Coordination", template=doc.template), ViewFamilyType(doc, "Presentation 3D")]
    doc.usual_3d = doc.types[0]
    ViewFamilyType(doc, "Floor Plan Coordination", "FloorPlan")
    for name, kind, where in (("{3D}", 0, {}), ("Lobby", 2, {"View Category": "02-Presentation", "View SubCategory": "02-Presentation 3D"}),
                              ("Clash - Level 1", 1, {"View Category": "03-Coordination", "View SubCategory": "03-Coordination 3D"}),
                              ("Clash - Level 2", 1, {"View Category": "03-Coordination", "View SubCategory": "03-Coordination 3D"}),
                              ("Working", 0, {"View Category": "03-Coordination"})):
        View3D(doc, name, doc.types[kind], where)
    for name in ("Level 1", "Level 2", "Level 10"):
        View(doc, name, texts={"View Category": "01-Documentation", "View SubCategory": "Floor Plans"})
    View(doc, "Cover", "DrawingSheet", {"View Category": "Sheets"})
    View(doc, "Coordination Plan", texts={"View Category": "03-Coordination", "View SubCategory": "Plans"}, template=True)
    for number in (10, 1, 2):
        ScopeBox(doc, "Level {0}".format(number), (50, 40, 12 * number - 6), (110, 90, 12))
    ScopeBox(doc, "Core", (50, 40, 60), (20, 30, 120))
    ScopeBox(doc, u"Möbellager", (20, 20, 6), turned=0.4)
    ScopeBox(doc, "Lobby", (10, -15.5, 9), (36, 24, 18), turned=1.2)
    return doc
