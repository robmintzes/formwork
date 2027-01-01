"""A stand-in for Revit with grids and levels on worksets, here and in linked models, view filters and view templates."""

from __future__ import annotations

import types

from tests.support import revit_levels
from tests.support.revit_levels import Element, ElementId, Level, Parameter, Refusal, RevitLinkInstance, View, Workset

GRIDS, LEVELS, PARTITION, FILTERS = -2000220, -2000240, "ELEM_PARTITION_PARAM", -1006965


class Grid(Element):
    """``in_group`` is one that Revit doesn't let on another workset, and ``stays`` one for which it says no without a word. ``chain`` is the grid that it is a segment of."""
    in_group = stays = False
    chain = None
    Category = types.SimpleNamespace(Id=ElementId(GRIDS))

    def get_Parameter(self, key):
        def put(number):
            if self.stays:
                return False
            if self.Document.worksets[number].held:
                raise Refusal("The workset is not editable.")
            self.Document.must_change(self)
            for each in self.chain.segments if self.chain is not None else [self]:
                each.workset = number
        return Parameter(lambda: self.workset, None if self.in_group or self.chain is not None and self.chain.says_it else put)


class Chain(Element):
    """A grid of several segments. ``says_it`` is whether only the whole can be put on another workset: nobody here knows whether it is like that in Revit."""

    def __init__(self, doc, name, count, says_it=False):
        Element.__init__(self, doc, name)
        self.segments, self.says_it = [Grid(doc, "{}.{}".format(name, number)) for number in range(count)], says_it
        for each in self.segments:
            each.chain = self

    def get_Parameter(self, key):
        def put(number):
            for each in self.segments:
                each.workset = number
        return Parameter(lambda: self.segments[0].workset, put)


Level.Category = types.SimpleNamespace(Id=ElementId(LEVELS))


class Selection(Element):
    """A saved selection, which a view can have as a filter, too."""


class FilterIntegerRule:
    def __init__(self, parameter, number):
        self.parameter, self.RuleValue, self.evaluator = parameter, number, FilterNumericEquals()

    def GetEvaluator(self):
        return self.evaluator

    def GetRuleParameter(self):
        return self.parameter


class FilterInverseRule:
    def __init__(self, inner):
        self.inner = inner

    def GetInnerRule(self):
        return self.inner


class FilterNumericEquals:
    pass


def NOT_EQUAL(parameter, number):
    assert isinstance(number, int)
    return FilterInverseRule(FilterIntegerRule(parameter, number))


class ElementParameterFilter:
    Inverted = False

    def __init__(self, rule):
        self.rules, self.number = [rule], rule.inner.RuleValue

    def GetRules(self):
        return self.rules


class Filter(Element):
    """``rule`` is the number of the workset whose elements it doesn't find, or None when it finds all. ``only`` are the names that it finds, when it isn't about worksets."""
    only = None
    shape = "ours"          # how the rule is made

    def GetCategories(self):
        return [ElementId(each) for each in self.kinds]

    def GetElementFilter(self):
        if self.rule is None:
            return None
        made = ElementParameterFilter(NOT_EQUAL(ElementId(PARTITION if self.shape != "parameter" else "OTHER"), self.rule))
        made.PassesFilter = lambda doc, key: doc.GetElement(key).Name in self.only if self.only else doc.GetElement(key).workset != self.rule
        made.Inverted = self.shape == "inverted"
        made.rules = made.rules * (2 if self.shape == "two" else 1) if self.shape != "equals" else [made.rules[0].inner]
        if self.shape == "greater":
            made.rules[0].inner.evaluator = object()
        if self.shape == "text":
            made.rules[0].inner = object()
        return made if self.shape != "and" else types.SimpleNamespace(PassesFilter=made.PassesFilter)

    @staticmethod
    def Create(doc, name, kinds, rule):
        doc.must_change()
        made = Filter(doc)
        made.Name, made.kinds, made.rule = name, [key.Value for key in kinds], rule.number if isinstance(rule, ElementParameterFilter) else rule
        return made

    def SetCategories(self, kinds):
        self.Document.must_change(self)
        self.kinds = [key.Value for key in kinds]

    def SetElementFilter(self, rule):
        self.Document.must_change(self)
        self.rule = rule.number


class Template(View):
    """A view, or a view template. ``filters`` is {id of a filter: whether it shows what it finds}, ``off`` the ids of those that are switched off, ``of`` the template that a view has, and ``without`` the
    numbers of the worksets that it doesn't show."""
    without = ()

    def __init__(self, doc, name, kind="FloorPlan", template=True, controls=True, takes=True, of=None, primary=None):
        View.__init__(self, doc, name, kind, template=template, primary=primary)
        self._filters, self._off, self.controls, self.takes, self.of, self.knows = {}, frozenset(), controls, takes, of, True

    def _source(self):
        return self.of if self.of is not None and self.of.controls else self

    filters = property(lambda self: self._source()._filters, lambda self, value: setattr(self._source(), "_filters", value))
    off = property(lambda self: self._source()._off, lambda self, value: setattr(self._source(), "_off", value))

    @property
    def ViewTemplateId(self):
        return self.of.Id if self.of is not None else ElementId.InvalidElementId

    def IsWorksetVisible(self, key):
        assert not self.IsTemplate
        return key.IntegerValue not in self.without

    def GetFilters(self):
        return list(self.filters)

    def GetIsFilterEnabled(self, key):
        return key not in self.off

    def SetIsFilterEnabled(self, key, on):
        self.Document.must_change(self)
        assert key in self.filters, "Revit refuses it for a filter that the view doesn't have"
        self.off = self.off - {key} if on else self.off | {key}

    def GetTemplateParameterIds(self):
        return [ElementId(-1005151)] + [ElementId(FILTERS)] * self.knows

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
        if key in view.off:
            continue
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
        Grid=Grid, MultiSegmentGrid=types.SimpleNamespace(GetMultiSegementGridId=lambda grid: grid.chain.Id if grid.chain is not None else ElementId.InvalidElementId),
        FilterElement=types.SimpleNamespace(IsNameUnique=lambda document, name: not any(isinstance(each, (Filter, Selection)) and each.Name.lower() == name.lower() for each in document.elements.values())),
        BuiltInParameter=types.SimpleNamespace(ELEM_PARTITION_PARAM=PARTITION, VIS_GRAPHICS_FILTERS=FILTERS), ElementParameterFilter=ElementParameterFilter, FilterInverseRule=FilterInverseRule,
        FilterIntegerRule=FilterIntegerRule, FilterNumericEquals=FilterNumericEquals, ParameterFilterRuleFactory=types.SimpleNamespace(CreateNotEqualsRule=NOT_EQUAL),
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
    for name in ("Level 1 Finishes", "Level 2 Finishes"):
        Template(doc, name, "FloorPlan", template=False, of=doc.templates["Finish Plan"])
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
