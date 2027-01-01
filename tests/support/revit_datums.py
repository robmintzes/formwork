"""A stand-in for Revit with grids and levels on worksets, here and in linked models, view filters and view templates."""

from __future__ import annotations

import types

from tests.support import revit_levels
from tests.support.revit_levels import Element, ElementId, Level, Parameter, Refusal, RevitLinkInstance, View, Workset

GRIDS, LEVELS, PARTITION, FILTERS = -2000220, -2000240, "ELEM_PARTITION_PARAM", -1006965


class Grid(Element):
    """``in_group`` is one that Revit keeps on its workset, and ``stays`` one for which it says no without a word."""
    in_group = stays = False

    def get_Parameter(self, key):
        def put(number):
            if self.stays:
                return False
            if self.in_group or self.Document.worksets[number].held:
                raise Refusal("The element is in a group.")
            self.Document.must_change(self)
            self.workset = number
        return Parameter(lambda: self.workset, put)


class Filter(Element):
    @staticmethod
    def Create(doc, name, kinds, rule):
        doc.must_change()
        made = Filter(doc)
        made.Name, made.kinds, made.rule = name, [key.Value for key in kinds], rule
        return made

    def SetCategories(self, kinds):
        self.Document.must_change(self)
        self.kinds = [key.Value for key in kinds]

    def SetElementFilter(self, rule):
        self.Document.must_change(self)
        self.rule = rule


class Template(View):
    """A view, or a view template. ``filters`` is {id of a filter: whether it shows what it finds}."""

    def __init__(self, doc, name, kind="FloorPlan", template=True, controls=True, takes=True):
        View.__init__(self, doc, name, kind, template=template)
        self.filters, self.controls, self.takes = {}, controls, takes

    def AreGraphicsOverridesAllowed(self):
        return self.takes

    def GetNonControlledTemplateParameterIds(self):
        return [] if self.controls else [ElementId(FILTERS)]

    def IsFilterApplied(self, key):
        return key in self.filters

    def AddFilter(self, key):
        self.Document.must_change(self)
        if key in self.filters:
            raise Refusal("The filter is already applied.")
        self.filters = self.filters | {key: True}

    def SetFilterVisibility(self, key, shows):
        self.Document.must_change(self)
        self.filters = self.filters | {key: shows}

    def GetFilterVisibility(self, key):
        return self.filters[key]


class Link(RevitLinkInstance):
    def __init__(self, doc, source, kind=None):
        RevitLinkInstance.__init__(self, doc, source)
        self.kind = kind or ElementId(next(doc.numbers))

    def GetTypeId(self):
        return self.kind


def _category(doc, key):
    kinds = {GRIDS: Grid, LEVELS: Level}[key]
    return types.SimpleNamespace(WhereElementIsNotElementType=lambda: [each for each in doc.elements.values() if isinstance(each, kinds)])


def hidden(doc, view) -> list[str]:
    """What the filters of a view hide, here and in the linked models, by what was found in Revit: the workset's NAME counts there. "ARCH: A" is the grid A of the linked model ARCH."""
    found = []
    for key, shows in view.filters.items():
        rule = doc.GetElement(key)
        ours = doc.worksets[rule.rule].Name
        for source, title in [(doc, "")] + [(link.source, link.source.Title + ": ") for link in doc.elements.values() if isinstance(link, RevitLinkInstance) and link.source is not None]:
            for each in source.elements.values():
                if not shows and (isinstance(each, Grid) and GRIDS in rule.kinds or isinstance(each, Level) and LEVELS in rule.kinds):
                    if not source.IsWorkshared or source.worksets[each.workset].Name != ours:
                        found.append(title + each.Name)
    return sorted(set(found))


def modules(doc, alerts):
    """{name: module} for sys.modules."""
    found = revit_levels.modules(doc, alerts)
    db = found["pyrevit.DB"]
    collector = db.FilteredElementCollector

    def create_workset(document, name):
        document.must_change()
        if any(each.Name.lower() == name.lower() for each in document.worksets.values()):
            raise Refusal("The name is in use.")
        number = max(document.worksets) + 1
        document.worksets = document.worksets | {number: Workset(number, name)}
        return document.worksets[number]
    db.__dict__.update(
        View=Template, Workset=types.SimpleNamespace(Create=create_workset), ParameterFilterElement=Filter, BuiltInCategory=types.SimpleNamespace(OST_Grids=GRIDS, OST_Levels=LEVELS),
        BuiltInParameter=types.SimpleNamespace(ELEM_PARTITION_PARAM=PARTITION, VIS_GRAPHICS_FILTERS=FILTERS), ElementParameterFilter=lambda rule: rule,
        ParameterFilterRuleFactory=types.SimpleNamespace(CreateNotEqualsRule=lambda parameter, number: {True: number}[parameter.Value == PARTITION and isinstance(number, int)]),
        FilteredElementCollector=lambda document: types.SimpleNamespace(OfClass=collector(document).OfClass, OfCategory=lambda key: _category(document, key)))
    return found


def tower():
    """A workshared project with grids and levels of ours, two consultants' models, of which one has a workset of the same name, and five view templates."""
    doc = revit_levels.Document("Tower", True)
    architect, engineer = revit_levels.Document("ARCH", True), revit_levels.Document("MEP", True)
    engineer.worksets = {1: Workset(1, "Mechanical"), 2: Workset(2, "MEP Datums")}
    head = revit_levels.LevelType(doc, "Head")
    for source, grids, levels in ((doc, "1 2 3 A B", ("Level 1", "Level 2")), (architect, "1 2 3 4 A B C", ("LEVEL 1", "LEVEL 2", "ROOF")), (engineer, "1 A", ("L1",))):
        for name in grids.split():
            Grid(source, name).workset = 2
        for number, name in enumerate(levels):
            Level(source, name, number * 12.0, head).workset = 2
    doc.stray = Grid(doc, "9")
    doc.arch, doc.mep = Link(doc, architect), Link(doc, engineer)
    doc.same = Link(doc, architect, doc.arch.kind)
    Link(doc, None)
    doc.templates = {name: Template(doc, name, kind, **more) for name, kind, more in (
        ("Finish Plan", "FloorPlan", {}), ("Ceiling Plan", "CeilingPlan", {}), ("Elevation", "Elevation", {}), ("Working", "FloorPlan", {"controls": False}), ("Door Schedule", "Schedule", {"takes": False}))}
    doc.plan = Template(doc, "Level 1", "FloorPlan", template=False)
    doc.ActiveView = doc.plan
    return doc


# The elements' own collections are made anew at each change, so that taking a change back brings the old ones back. A project's worksets have to come back, too.
def _with_worksets(kind):
    start, back = kind.Start, kind.RollBack

    def first(self):
        self.worksets = self.doc.worksets
        return start(self)

    def second(self):
        self.doc.worksets = self.worksets
        return back(self)
    kind.Start, kind.RollBack = first, second


for _kind in (revit_levels.Transaction, revit_levels.TransactionGroup):
    _with_worksets(_kind)
