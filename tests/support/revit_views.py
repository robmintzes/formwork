# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that Copy Filters uses: views, view templates, filters.

It runs the tool's real Python in tests, in the browser preview and on pyRevit's IronPython.
It is not evidence about Revit. Where Revit's behavior was measured (2024 and 2026), it does
the same: a dependent view follows its primary's template; a copied template keeps its Include
flags, filters and looks; a view family type's ``.Name`` raises under IronPython, and it takes
any view template as its default unless it is a schedule or sheet type; an unplaced view's sheet
number reads "---". A rolled-back transaction restores the project. Everything else is a choice.

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
import copy
import sys
import types

VG_FILTERS, SHEET_NUMBER = -1006960, -1005112
PROHIBITED = u"\\:{}[]|;<>?`~"
NO_DEFAULT_TEMPLATE = ("Schedule", "Sheet")


def plain(**values):
    return type("StandIn", (object,), values)


class ElementId(object):
    def __init__(self, value):
        self.Value = int(value)

    def __eq__(self, other):
        return isinstance(other, ElementId) and other.Value == self.Value

    def __ne__(self, other):
        return not self == other

    def __hash__(self):
        return hash(self.Value)


ElementId.InvalidElementId = ElementId(-1)


class Color(object):
    def __init__(self, red=None, green=None, blue=None):
        self.IsValid = red is not None
        self.Red, self.Green, self.Blue = (red, green, blue) if self.IsValid else (0, 0, 0)


class OverrideGraphicSettings(object):
    def __init__(self, halftone=False, transparency=0, line=None, surface=None, cut=None):
        for name in ("CutLineColor", "SurfaceBackgroundPatternColor", "CutBackgroundPatternColor"):
            setattr(self, name, Color())
        for name in ("ProjectionLinePatternId", "CutLinePatternId", "SurfaceForegroundPatternId", "SurfaceBackgroundPatternId",
                     "CutForegroundPatternId", "CutBackgroundPatternId"):
            setattr(self, name, ElementId.InvalidElementId)
        for name in ("Surface", "Cut"):
            for layer in ("Foreground", "Background"):
                setattr(self, "Is{0}{1}PatternVisible".format(name, layer), True)
        self.ProjectionLineWeight, self.CutLineWeight, self.DetailLevel = -1, -1, "Undefined"
        self.Halftone, self.Transparency = halftone, transparency
        self.ProjectionLineColor = Color(*(line or ()))
        self.SurfaceForegroundPatternColor = Color(*(surface or ()))
        self.CutForegroundPatternColor = Color(*(cut or ()))


class Element(object):
    def __init__(self, doc, name):
        self.Document, self._name = doc, name
        self.Id = doc.add(self)

    @property
    def Name(self):
        return self._name

    @Name.setter
    def Name(self, value):
        self._name = value


class ParameterFilterElement(Element):
    pass


class ViewFamilyType(Element):
    def __init__(self, doc, name, family="FloorPlan"):
        Element.__init__(self, doc, name)
        self.ViewFamily, self._default = family, ElementId.InvalidElementId

    @property
    def Name(self):
        raise AttributeError("Name")

    def Duplicate(self, name):
        if any(isinstance(e, ViewFamilyType) and e._name.lower() == name.lower() for e in self.Document.all()):
            raise ValueError("The name is already in use for this element type.")
        made = ViewFamilyType(self.Document, name, self.ViewFamily)
        made._default = self._default
        return made

    def IsValidDefaultTemplate(self, template_id):
        template = self.Document.GetElement(template_id)
        return self.ViewFamily not in NO_DEFAULT_TEMPLATE and isinstance(template, View) and template.IsTemplate

    @property
    def DefaultTemplateId(self):
        return self._default

    @DefaultTemplateId.setter
    def DefaultTemplateId(self, value):
        if not self.IsValidDefaultTemplate(value):
            raise ValueError("The view template is not valid as a default.")
        self._default = value


class View(Element):
    def __init__(self, doc, name, view_type="FloorPlan", template=False, filters=(), controls=True, uses=None,
                 family_type=None, sheet="---"):
        Element.__init__(self, doc, name)
        self.IsTemplate, self.ViewType, self.sheet = template, view_type, sheet
        self.rows = [list(row) for row in filters]       # [filter id, visible, enabled, look]
        self.non_controlled = [ElementId(SHEET_NUMBER)] + ([] if controls else [ElementId(VG_FILTERS)])
        self.template_id = uses.Id if uses is not None else ElementId.InvalidElementId
        self.primary, self.dependents = ElementId.InvalidElementId, []
        self.type_id = family_type.Id if family_type is not None else ElementId.InvalidElementId

    @property
    def Name(self):
        return self._name

    @Name.setter
    def Name(self, value):
        if self.IsTemplate and any(isinstance(e, View) and e.IsTemplate and e is not self and e.Name == value
                                   for e in self.Document.all()):
            raise ValueError("The name is already in use.")
        self._name = value

    def add_dependent(self, name):
        dependent = View(self.Document, name, self.ViewType)
        dependent.primary, dependent.type_id = self.Id, self.type_id
        self.dependents.append(dependent.Id)
        return dependent

    @property
    def ViewTemplateId(self):
        if self.primary != ElementId.InvalidElementId:
            return self.Document.GetElement(self.primary).ViewTemplateId
        return self.template_id

    @ViewTemplateId.setter
    def ViewTemplateId(self, value):
        if self.primary != ElementId.InvalidElementId:
            raise RuntimeError("A dependent view's template follows its primary.")
        self.template_id = value

    def GetTypeId(self):
        return self.type_id

    def GetPrimaryViewId(self):
        return self.primary

    def GetDependentViewIds(self):
        return list(self.dependents)

    def GetNonControlledTemplateParameterIds(self):
        return list(self.non_controlled)

    def get_Parameter(self, parameter):
        return plain(HasValue=True, AsString=staticmethod(lambda: self.sheet)) if parameter == SHEET_NUMBER else None

    def _row(self, filter_id):
        return [row for row in self.rows if row[0] == filter_id][0]

    def GetOrderedFilters(self):
        return [row[0] for row in self.rows]

    def IsFilterApplied(self, filter_id):
        return filter_id in self.GetOrderedFilters()

    def AddFilter(self, filter_id):
        refused = self.Document.refuses.get((self._name, self.Document.GetElement(filter_id).Name))
        if refused:
            raise ValueError(refused)
        self.rows.append([filter_id, True, True, OverrideGraphicSettings()])

    def GetFilterOverrides(self, filter_id):
        return copy.deepcopy(self._row(filter_id)[3])

    def SetFilterOverrides(self, filter_id, look):
        self._row(filter_id)[3] = copy.deepcopy(look)

    def GetFilterVisibility(self, filter_id):
        return self._row(filter_id)[1]

    def SetFilterVisibility(self, filter_id, visible):
        self._row(filter_id)[1] = visible

    def GetIsFilterEnabled(self, filter_id):
        return self._row(filter_id)[2]

    def SetIsFilterEnabled(self, filter_id, enabled):
        self._row(filter_id)[2] = enabled


class Document(object):
    """``owners`` and ``updated`` make it a workshared model; ``refuses`` maps (template, filter) to
    Revit's message for AddFilter; ``statuses`` maps a transaction's name to what Commit answers."""

    def __init__(self, title="Tower"):
        self.Title, self.elements, self.events, self.modal = title, {}, [], []
        self.IsValidObject, self.IsReadOnly, self.IsModifiable, self.IsWorkshared = True, False, False, False
        self.owners, self.updated, self.refuses, self.statuses = {}, set(), {}, {}

    def Equals(self, other):
        return other is self

    def add(self, element):
        element_id = ElementId(1000 + len(self.elements))
        self.elements[element_id.Value] = element
        return element_id

    def all(self):
        return [self.elements[key] for key in sorted(self.elements)]

    def GetElement(self, element_id):
        return self.elements.get(element_id.Value)

    def named(self, name, template=None):
        return [e for e in self.all() if e._name == name and (template is None or getattr(e, "IsTemplate", None) == template)][0]

    def snapshot(self):
        def state(element):
            return copy.deepcopy(dict((k, v) for k, v in element.__dict__.items() if k != "Document"))
        return dict((key, (element, state(element))) for key, element in self.elements.items())

    def restore(self, saved):
        self.elements = dict((key, element) for key, (element, _) in saved.items())
        for element, state in saved.values():
            element.__dict__.update(state)


class Transaction(object):
    def __init__(self, doc, name=""):
        self.doc, self.name, self.started, self.ended = doc, name, False, False

    def Start(self):
        if self.doc.IsModifiable:
            raise RuntimeError("Starting a new transaction is not permitted.")
        self.saved, self.started, self.doc.IsModifiable = self.doc.snapshot(), True, True
        self.doc.events.append("start " + self.name)
        return "Started"

    def _end(self, what):
        self.ended, self.doc.IsModifiable = True, False
        self.doc.events.append(what + " " + self.name)

    def Commit(self):
        status = self.doc.statuses.get(self.name, "Committed")
        if status == "Committed":
            self._end("commit")
        else:
            self.doc.restore(self.saved)
            self._end("refused")
        return status

    def RollBack(self):
        self.doc.restore(self.saved)
        self._end("rollback")
        return "RolledBack"

    def HasStarted(self):
        return self.started

    def HasEnded(self):
        return self.ended

    def Dispose(self):
        pass

    def GetFailureHandlingOptions(self):
        return plain(SetForcedModalHandling=staticmethod(self.doc.modal.append))

    def SetFailureHandlingOptions(self, options):
        pass


def copy_elements(doc, element_ids, destination, transform, options):
    copies = []
    for element_id in element_ids:
        source = doc.GetElement(element_id)
        made = View(doc, source.Name + " Copy 1", source.ViewType, template=True)
        made.rows, made.non_controlled = copy.deepcopy(source.rows), list(source.non_controlled)
        copies.append(made.Id)
    return copies


class NetList(list):
    def Add(self, value):
        self.append(value)


class Generic(object):
    """List[ElementId]: subscripting gives back the type to build."""

    def __init__(self, built):
        self.built = built

    def __getitem__(self, item):
        return self.built


def revit_db():
    """The Autodesk.Revit.DB module, with the names the tool imports."""
    db = types.ModuleType("Autodesk.Revit.DB")
    for kind in (ElementId, Element, View, ViewFamilyType, Transaction):
        setattr(db, kind.__name__, kind)
    db.BuiltInParameter = plain(VIS_GRAPHICS_FILTERS=VG_FILTERS, VIEWER_SHEET_NUMBER=SHEET_NUMBER)
    db.ViewType = plain(**dict((name, name) for name in (
        "FloorPlan", "CeilingPlan", "ThreeD", "Section", "Elevation", "Detail", "AreaPlan", "EngineeringPlan")))
    db.FilteredElementCollector = lambda doc: plain(OfClass=staticmethod(
        lambda kind: [element for element in doc.all() if isinstance(element, kind)]))
    db.TransactionStatus = plain(Started="Started", Committed="Committed", RolledBack="RolledBack")
    db.ElementTransformUtils = plain(CopyElements=staticmethod(copy_elements))
    db.Transform, db.CopyPasteOptions = plain(Identity=None), plain()
    db.NamingUtils = plain(IsValidName=staticmethod(lambda name: not set(name) & set(PROHIBITED)))
    db.CheckoutStatus = plain(OwnedByOtherUser="OwnedByOtherUser")
    db.ModelUpdatesStatus = plain(UpdatedInCentral="UpdatedInCentral", DeletedInCentral="DeletedInCentral")
    db.WorksharingUtils = plain(
        GetCheckoutStatus=staticmethod(lambda doc, key: "OwnedByOtherUser" if key.Value in doc.owners else "NotOwned"),
        GetWorksharingTooltipInfo=staticmethod(lambda doc, key: plain(Owner=doc.owners.get(key.Value, ""))),
        GetModelUpdatesStatus=staticmethod(lambda doc, key: "UpdatedInCentral" if key.Value in doc.updated else "CurrentWithCentral"))
    return db


def modules(doc, alerts=None):
    """{name: module} for sys.modules: the Revit API, and pyrevit with this document active."""
    db = revit_db()
    autodesk, api = types.ModuleType("Autodesk"), types.ModuleType("Autodesk.Revit")
    autodesk.Revit, api.DB = api, db
    pyrevit, forms, revit = types.ModuleType("pyrevit"), types.ModuleType("pyrevit.forms"), types.ModuleType("pyrevit.revit")
    forms.alert = lambda text, **options: None if alerts is None else alerts.append(text)
    revit.doc = doc
    pyrevit.forms, pyrevit.revit = forms, revit
    return {"Autodesk": autodesk, "Autodesk.Revit": api, "Autodesk.Revit.DB": db,
            "pyrevit": pyrevit, "pyrevit.forms": forms, "pyrevit.revit": revit}


def install(found):
    """Put the modules in place. Returns what was there, for ``uninstall``."""
    before = dict((name, sys.modules.get(name)) for name in found)
    sys.modules.update(found)
    return before


def uninstall(before):
    for name, module in before.items():
        if module is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = module


# -- a project to work on ------------------------------------------------------------------------------------------

FILTERS = (
    ("Demolished elements", True, True, {"halftone": True, "line": (220, 40, 40)}),
    ("Furniture", True, True, {"halftone": True}),
    ("Rated walls", True, True, {"surface": (220, 40, 40), "transparency": 40}),
    ("Glazing", True, True, {"surface": (40, 90, 200), "transparency": 60, "line": (40, 90, 200)}),
    ("Casework by others", False, True, {}),
    ("Owner's equipment", True, True, {"cut": (240, 140, 30)}),
    ("Coordination only", True, False, {}),
    (u"Möbel – Phase 2", True, True, {}),
)


def project():
    """A small, made-up project: 13 view templates and their views, one template that leaves filters to its views,
    one that someone else is editing, a view with no template, and dependent views."""
    doc = Document("Harbor Library")
    kinds = dict((name, ViewFamilyType(doc, name, family)) for name, family in (
        ("Floor Plan", "FloorPlan"), ("Finish Plan", "FloorPlan"), ("Ceiling Plan", "CeilingPlan"),
        ("Building Section", "Section"), ("Interior Elevation", "Elevation"), ("3D View", "ThreeDimensional"),
        ("Schedule", "Schedule")))
    made = dict((row[0], [ParameterFilterElement(doc, row[0]).Id, row[1], row[2], OverrideGraphicSettings(**row[3])])
                for row in FILTERS)

    def template(name, view_type, kind, filters, views, controls=True):
        view = View(doc, name, view_type, template=True, controls=controls, filters=[copy.deepcopy(made[f]) for f in filters])
        for index, (label, sheet) in enumerate(views):
            used = View(doc, label, view_type, uses=view, family_type=kinds[kind], sheet=sheet)
            if not controls and index == 0:
                used.rows = [copy.deepcopy(made["Furniture"])]
        return view

    levels = ("Level 1", "Level 2", "Level 3", "Level 4", "Roof")
    everything = [row[0] for row in FILTERS]
    template("Construction Plan", "FloorPlan", "Floor Plan", everything,
             [(level + " - Construction", "A1{0:02d}".format(n + 1)) for n, level in enumerate(levels)])
    template("Demolition Plan", "FloorPlan", "Floor Plan", ["Demolished elements"],
             [(level + " - Demolition", "D1{0:02d}".format(n + 1)) for n, level in enumerate(levels[:3])])
    furniture = template("Furniture Plan", "FloorPlan", "Floor Plan", ["Furniture"],
                         [(level + " - Furniture", "A4{0:02d}".format(n + 1)) for n, level in enumerate(levels[:4])])
    template("Finish Plan", "FloorPlan", "Finish Plan", [], [(level + " - Finishes", "A5{0:02d}".format(n + 1)) for n, level in enumerate(levels[:4])])
    template("Working Plan", "FloorPlan", "Floor Plan", [], [("Level 1 - Working", "---"), ("Level 2 - Working", "---")], controls=False)
    template("Reflected Ceiling Plan", "CeilingPlan", "Ceiling Plan", ["Glazing"],
             [(level + " - Ceiling", "A2{0:02d}".format(n + 1)) for n, level in enumerate(levels[:4])])
    template("Lighting Plan", "CeilingPlan", "Ceiling Plan", [], [("Level 1 - Lighting", "A221")])
    template("Building Section", "Section", "Building Section", ["Rated walls"], [("Section " + n, "A31{0}".format(i)) for i, n in enumerate("ABCD")])
    template("Interior Elevation", "Elevation", "Interior Elevation", [], [("Lobby " + side, "A601") for side in ("North", "East", "South", "West")])
    template("Enlarged Detail", "Detail", "Building Section", [], [])
    template("Presentation 3D", "ThreeD", "3D View", ["Glazing"], [("Aerial", "---"), ("Lobby", "A001")])
    template("Coordination 3D", "ThreeD", "3D View", [], [("Coordination", "---")])
    busy = template("Egress Plan", "FloorPlan", "Floor Plan", [], [("Level 1 - Egress", "G101")])
    doc.IsWorkshared, doc.owners[busy.Id.Value] = True, "J. Rivera"
    for part in ("North", "South"):
        doc.named("Level 2 - Furniture").add_dependent("Level 2 - Furniture - " + part)
    View(doc, "Study - Glazing options", "FloorPlan", filters=[copy.deepcopy(made["Glazing"])], family_type=kinds["Floor Plan"])
    assert furniture.IsTemplate
    return doc
