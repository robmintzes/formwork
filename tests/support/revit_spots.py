# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that Custom Spot Elevation uses: faces and edges that can be measured or not, spot elevations and their types, and the family of a symbol with labels that Yes/No parameters show.

It runs the tool's real Python in tests, in the browser preview and on pyRevit's IronPython. It is not evidence about Revit. What it does the same is what Rockwell Group found out in Revit: a line that a family only draws in a view
can be clicked and not be measured, and loading a family again makes another object of it. A symbol that is turned over because the leader falls toward it is only noted here (``Spot.turned_over``).

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
import copy

try:
    from tests.support import revit_crops, revit_curves
except ImportError:         # on IronPython, with this folder on the path
    import revit_crops
    import revit_curves

plain, ElementId, XYZ, NONE, Element, Line = revit_curves.plain, revit_curves.ElementId, revit_curves.XYZ, revit_curves.NONE, revit_curves.Element, revit_curves.Line
Refusal, BadArgument, Transform = revit_curves.InvalidOperationException, revit_curves.ArgumentException, revit_curves.revit_families.Transform
CATEGORIES = {"OST_Casework": -2001000, "OST_Ceilings": -2000038, "OST_Furniture": -2000080, "OST_Floors": -2000032}


class Numbers(object):
    """An enumeration of .NET: each name is a number."""

    def __init__(self, first, known=()):
        self._first, self._known = first, dict(known)

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return self._known.setdefault(name, self._first - len(self._known))


PARAMETERS = Numbers(-1006000)


class Parameter(object):
    def __init__(self, name, value=None, kind="Integer", locked=False):
        self.Id, self.Definition, self.StorageType, self.IsReadOnly, self.value = ElementId(getattr(PARAMETERS, name)), plain(Name=name), kind, locked, value

    def AsInteger(self):
        return self.value

    AsDouble = AsString = AsElementId = AsInteger

    def Set(self, value):
        if self.IsReadOnly:
            raise BadArgument("The parameter is read-only.")
        self.value = value
        return True


# -- things to click ---------------------------------------------------------------------------------------------

class Reference(object):
    def __init__(self, stable, element=None, point=None):
        self.stable, self.GlobalPoint, self.LinkedElementId = stable, point, NONE
        self.ElementId = element.Id if element is not None else NONE

    def ConvertToStableRepresentation(self, doc):
        return self.stable

    @staticmethod
    def ParseFromStableRepresentation(doc, stable):
        return Reference(stable)


class Face(object):
    """Level, at a height, as far as ``reach`` from its middle. ``stable`` is the name of its reference, or None."""

    def __init__(self, stable, middle, reach=1.0):
        self.Reference, self.middle, self.reach = Reference(stable) if stable else None, middle, reach

    def Project(self, point):
        if max(abs(point.X - self.middle.X), abs(point.Y - self.middle.Y)) > self.reach:
            return None
        return plain(XYZPoint=XYZ(point.X, point.Y, self.middle.Z))


class Edge(object):
    def __init__(self, stable, start, end):
        self.Reference, self.curve = Reference(stable), Line(start, end)
        self.curve.IsInside = lambda parameter: 1e-9 < parameter < self.curve.Length - 1e-9
        self.curve.Project = self._project

    def _project(self, point):
        """As if the line had no ends."""
        start = self.curve.GetEndPoint(0)
        along = (self.curve.GetEndPoint(1) - start) * (1 / self.curve.Length)
        parameter = (point - start).DotProduct(along)
        return plain(XYZPoint=start + along * parameter, Parameter=parameter)

    def AsCurve(self):
        return self.curve


class Solid(object):
    def __init__(self, faces=(), edges=()):
        self.Faces, self.Edges = list(faces), list(edges)


class GeometryInstance(object):
    def __init__(self, frame, inside):
        self.Transform, self.inside = frame, inside

    def GetSymbolGeometry(self):
        return self.inside


class Frame(Transform):
    """A move."""

    def Multiply(self, right):
        return Frame(self.Origin + right.Origin)

    @property
    def Inverse(self):
        return Frame(self.Origin.Negate())


class Options(object):
    ComputeReferences, View, DetailLevel = False, None, "Medium"


class Kind(Element):
    """A type of furniture, or of ceilings."""

    def __init__(self, doc, family, name):
        Element.__init__(self, doc, name)
        self.FamilyName = family


class FamilySymbol(Kind):
    pass


class Thing(Element):
    """``geometry`` is what it is made of, and ``drawn`` what only the view shows."""

    def __init__(self, doc, category, kind, geometry=(), drawn=(), level=None):
        Element.__init__(self, doc, kind._name)
        self.Category = plain(Name=category, Id=ElementId(CATEGORIES.get("OST_" + category, 77)), CategoryType="Model")
        self.fine = []                      # what only a fine view shows
        self.kind, self.geometry, self.drawn, self.LevelId, self.settings = kind, list(geometry), list(drawn), level.Id if level is not None else NONE, {}

    def GetTypeId(self):
        return self.kind.Id

    def get_Geometry(self, options):
        assert options.ComputeReferences and (options.View is None or options.DetailLevel == "Medium"), "Revit takes one or the other."
        return self.geometry + (self.drawn if options.View is not None else []) + (self.fine if options.DetailLevel == "Fine" else [])

    def get_Parameter(self, which):
        return self.settings.get(which)


class Level(Element):
    def __init__(self, doc, name, height):
        Element.__init__(self, doc, name)
        self.ProjectElevation = height

    @property
    def Name(self):
        return self._name


class View(Element):
    IsTemplate, SketchPlane, Scale, DetailLevel = False, None, 48, "Medium"

    def __init__(self, doc, name, kind="Elevation"):
        Element.__init__(self, doc, name)
        self.ViewType, self.RightDirection, self.UpDirection, self.ViewDirection = kind, XYZ(1, 0, 0), XYZ(0, 0, 1), XYZ(0, -1, 0)


# -- the symbol's family ----------------------------------------------------------------------------------------------

class Family(Element):
    """``labels`` are its types, each of which shows one text of its own. ``has_switches`` is whether parameters show them, and ``has_extras`` whether parameters of other kinds show the texts that are no labels.
    ``changes`` are functions that get the family's document when it is opened."""
    IsEditable, has_switches, has_extras, changes = True, True, False, ()

    def __init__(self, doc, name, labels):
        Element.__init__(self, doc, name)
        self.texts = dict((label, label.upper()) for label in labels)
        self.symbols = [Symbol(doc, self, label).Id for label in labels]

    @property
    def Name(self):
        assert self.Document.elements.get(self.Id.Value) is self, "Revit has another object for it since it was loaded again."
        return self._name

    def GetFamilySymbolIds(self):
        return list(self.symbols)


class Symbol(FamilySymbol):
    def __init__(self, doc, family, name):
        FamilySymbol.__init__(self, doc, family._name, name)
        self.Family = family


class TextElement(Element):
    def __init__(self, doc, text):
        Element.__init__(self, doc, "Text")
        self.Text, self.visible = text, Parameter("IS_VISIBLE_PARAM", 0 if text in ("Always there", "For each one", "With a length") else 1)

    def get_Parameter(self, which):
        return self.visible if which == PARAMETERS.IS_VISIBLE_PARAM else None


class FamilyParameter(object):
    """``result`` works its formula out, for a type."""
    IsDeterminedByFormula, Formula, result = False, None, None

    def __init__(self, name, kind="yesno", is_instance=False):
        self.Definition, self.IsInstance = plain(Name=name, GetDataType=staticmethod(lambda: kind)), is_instance


class FamilyType(object):
    def __init__(self, name, values):
        self.Name, self.values = name, values

    def AsInteger(self, parameter):
        return self.values.get(parameter) if parameter.result is None else int(parameter.result(self))


class Manager(object):
    def __init__(self):
        self.Parameters, self.Types, self.CurrentType, self.links = [], [], None, []

    def GetAssociatedFamilyParameter(self, parameter):
        return next((driver for one, driver in self.links if one is parameter), None)

    def AssociateElementParameterToFamilyParameter(self, parameter, driver):
        self.links.append((parameter, driver))

    def AddParameter(self, name, group, kind, is_instance):
        assert (group, kind, is_instance) == ("visibility", "yesno", False)
        self.Parameters.append(FamilyParameter(name))
        for kind in self.Types:
            kind.values[self.Parameters[-1]] = 1            # a new Yes/No parameter is checked everywhere
        return self.Parameters[-1]

    def NewType(self, name):
        self.Types.append(FamilyType(name, dict((self.CurrentType.values if self.CurrentType else {}).items())))
        return self.Types[-1]

    def Set(self, parameter, value):
        if parameter.IsDeterminedByFormula:
            raise Refusal("The parameter is determined by a formula.")
        self.CurrentType.values[parameter] = value


class FamilyDocument(revit_curves.Document):
    """A family that is open for editing."""

    def __init__(self, family):
        revit_curves.Document.__init__(self, family._name, family=True)
        self.family, self.FamilyManager, self.closed, self.Title = family, Manager(), [], family._name
        manager = self.FamilyManager
        for label, text in family.texts.items():
            element = TextElement(self, text)
            if family.has_switches:
                parameter = FamilyParameter(label)
                manager.Parameters.append(parameter)
                manager.links.append((element.visible, parameter))
        offset = FamilyParameter("Offset", "length")
        for number, label in enumerate(family.texts):
            manager.Types.append(FamilyType(label, dict((parameter, int(parameter.Definition.Name == label)) for parameter in manager.Parameters)))
            manager.Types[-1].values[offset] = number
        manager.Parameters.append(offset)
        for change in family.changes:
            change(self)
        for name, parameter in (("Always there", None), ("For each one", FamilyParameter("Shown", is_instance=True)), ("With a length", offset)):         # texts that are no labels
            element = TextElement(self, name)
            if family.has_extras and parameter is not None:
                manager.links.append((element.visible, parameter))

    def LoadFamily(self, doc, options):
        """Each type shows what its parameters say."""
        assert not doc.IsModifiable and not self.IsModifiable
        overwrite, source = plain(Value=False)(), plain(Value="Family")()
        assert options.OnFamilyFound(True, overwrite) and overwrite.Value
        assert options.OnSharedFamilyFound(object(), True, source, overwrite) and (source.Value, overwrite.Value) == ("Project", False)
        if doc.refuses_family:
            raise Refusal(doc.refuses_family)
        manager, old = self.FamilyManager, self.family
        if doc.loads_nothing:
            return old
        doc.elements.pop(old.Id.Value)
        made = Family(doc, old._name, [])
        del doc.elements[made.Id.Value]
        made.Id = old.Id
        doc.elements[made.Id.Value] = made
        made.has_extras = old.has_extras
        made.symbols = list(old.symbols)
        for kind in manager.Types:
            drivers = [(text.Text, manager.GetAssociatedFamilyParameter(text.visible)) for text in self.all() if isinstance(text, TextElement)]
            shown = [text for text, driver in drivers if driver is not None and driver.Definition.GetDataType() == "yesno" and not driver.IsInstance and kind.AsInteger(driver)]
            assert len(shown) == 1 or old.changes, (kind.Name, shown)
            made.texts[kind.Name] = shown[-1] if shown else ""
            if kind.Name not in [doc.GetElement(key)._name for key in made.symbols]:
                made.symbols.append(Symbol(doc, made, kind.Name).Id)
        for key in made.symbols:
            doc.GetElement(key).Family = made
        doc.symbol = made
        return made

    def Close(self, keep):
        assert not keep
        self.closed.append(True)
        return True


def _copy_text(doc, key, vector):
    return [TextElement(doc, doc.GetElement(key).Text).Id]


# -- spot elevations ---------------------------------------------------------------------------------------------------------

class SpotDimensionType(Element):
    """``base`` is whether it measures from a level that each spot can have of its own."""
    StyleType, accuracy = "SpotElevation", None

    def __init__(self, doc, name, symbol=None, arrow=False, base=True, color=0):
        Element.__init__(self, doc, name)
        self.base = base
        self.Parameters = [Parameter("SPOT_ELEV_SYMBOL", symbol.Id if symbol is not None else NONE, "ElementId"), Parameter("SPOT_ELEV_LEADER_ARROWHEAD", ElementId(55) if arrow else NONE, "ElementId"),
                           Parameter("LINE_COLOR", color), Parameter("TEXT_SIZE", 0.0078, "Double"), Parameter("TEXT_FONT", "Arial", "String"), Parameter("EDITED_BY", "", "String", True)]

    def get_Parameter(self, which):
        return next((each for each in self.Parameters if each.Id.Value == which), None)

    def Duplicate(self, name):
        assert self.Document.IsModifiable
        if name in [each._name for each in self.Document.all() if isinstance(each, SpotDimensionType)]:
            raise BadArgument("The name is in use.")
        made = SpotDimensionType(self.Document, name, base=self.base)
        made.Parameters, made.accuracy = [copy.copy(each) for each in self.Parameters], self.accuracy
        for each in made.Parameters:
            if each.Definition.Name in self.Document.stubborn:
                each.Set = lambda value: False
        return made

    def GetUnitsFormatOptions(self):
        if self.accuracy is None:
            return plain(UseDefault=True)
        unit = plain(TypeId="inches")
        return plain(UseDefault=False, GetUnitTypeId=staticmethod(lambda: unit), GetSymbolTypeId=staticmethod(lambda: unit), Accuracy=self.accuracy, RoundingMethod="Nearest", SuppressLeadingZeros=False, SuppressTrailingZeros=False,
                     SuppressSpaces=False, UseDigitGrouping=False, UsePlusPrefix=False)

    def GetAlternateUnitsFormatOptions(self):
        return None


class Spot(Element):
    """``height`` is what it measures, in the project's feet."""

    def __init__(self, doc, view, stable, point, bend, end, kind):
        Element.__init__(self, doc, "Spot")
        self.view, self.stable, self.point, self.kind, self.level = view, stable, point, kind, None
        self.LeaderHasShoulder, self.LeaderShoulderPosition, self.LeaderEndPosition = False, bend, end
        self._text, self.is_reset, self.height = end + XYZ(-0.5, 0, -0.1), False, doc.heights.get(stable, point.Z)
        self.turned_over = end.Z < point.Z

    def GetTypeId(self):
        return self.kind.Id

    def ChangeTypeId(self, key):
        self.kind = self.Document.GetElement(key)

    @property
    def TextPosition(self):
        assert self.IsTextPositionAdjustable()
        return self._text

    @TextPosition.setter
    def TextPosition(self, point):
        assert self.IsTextPositionAdjustable()
        self._text = point

    def IsTextPositionAdjustable(self):
        return self.Document.moves_text

    def ResetTextPosition(self):
        self.TextPosition, self.is_reset = self.LeaderEndPosition + XYZ(self.Document.text_side, 0, -0.1), True

    def _set_level(self, key):
        if key in self.Document.no_levels:
            return False
        self.level = self.Document.GetElement(key)
        return True

    def get_Parameter(self, which):
        if which == PARAMETERS.SPOT_ELEV_RELATIVE_BASE:
            return plain(IsReadOnly=not self.kind.base, Set=staticmethod(self._set_level), AsElementId=staticmethod(lambda: self.level.Id if self.level is not None else NONE))
        if which == PARAMETERS.SPOT_ELEV_SINGLE_OR_UPPER_VALUE:
            return plain(AsDouble=staticmethod(lambda: self.height - (self.level.ProjectElevation if self.level is not None else 0.0)))
        return None


def new_spot(doc):
    def make(view, reference, point, bend, end, origin, has_leader):
        assert doc.IsModifiable and has_leader
        doc.tried.append(reference.stable)
        if reference.stable in doc.unmeasurable:
            raise BadArgument("The reference is not valid for a spot elevation.")
        return Spot(doc, view, reference.stable, point, bend, end, doc.usual)
    return make


class Canceled(Exception):
    """The user pressed Esc."""


class Selection(object):
    """``clicks`` are what the user does: a reference, a point or an exception. A point needs a work plane."""

    def __init__(self, doc):
        self.doc, self.clicks, self.asked = doc, [], []

    def _next(self, prompt):
        self.asked.append(prompt)
        click = self.clicks.pop(0)
        if isinstance(click, Exception):
            raise click
        return click

    def PickObject(self, kind, prompt):
        assert kind == "PointOnElement"
        return self._next(prompt)

    def PickPoint(self, prompt):
        plane = self.doc.ActiveView.SketchPlane
        if plane is None or abs(plane.GetPlane().Normal.DotProduct(self.doc.ActiveView.ViewDirection)) < 0.01:
            raise Refusal("No work plane set in current view.")
        return self._next(prompt)


def work_plane(normal):
    return plain(GetPlane=staticmethod(lambda: plain(Normal=normal)))


def modules(doc, alerts=None):
    """{name: module} for sys.modules: the Revit API, and pyrevit with this document active."""
    found = revit_curves.modules(doc, alerts)
    db, ui = found["Autodesk.Revit.DB"], found["Autodesk.Revit.UI.Selection"]
    for kind in (Reference, Face, Edge, Solid, GeometryInstance, Options, FamilySymbol, Family, TextElement, SpotDimensionType, Level, ElementId):
        setattr(db, kind.__name__, kind)
    db.Transform, db.TransactionGroup = plain(Identity=Frame()), revit_curves.revit_families.TransactionGroup
    db.BuiltInParameter, db.StorageType = PARAMETERS, plain(Integer="Integer", Double="Double", String="String", ElementId="ElementId")
    db.CategoryType, db.DimensionStyleType, db.ViewType = plain(Model="Model"), plain(SpotElevation="SpotElevation"), plain(Elevation="Elevation", Section="Section", Detail="Detail")
    db.ElementTypeGroup, db.IFamilyLoadOptions = plain(SpotElevationType="SpotElevationType"), object
    db.GroupTypeId, db.SpecTypeId = plain(Visibility="visibility"), plain(Length="length", Boolean=plain(YesNo="yesno"))
    db.ElementTransformUtils = plain(CopyElement=staticmethod(_copy_text))
    db.Plane = plain(CreateByNormalAndOrigin=staticmethod(lambda normal, origin: plain(Normal=normal, Origin=origin)))
    db.SketchPlane = plain(Create=staticmethod(lambda doc, plane: work_plane(plane.Normal)))
    db.WorksharingUtils.GetModelUpdatesStatus = staticmethod(lambda doc, key: "UpdatedInCentral" if key in doc.outdated else "CurrentWithCentral")
    db.ModelUpdatesStatus = plain(UpdatedInCentral="UpdatedInCentral", DeletedInCentral="DeletedInCentral")

    class FormatValueOptions(object):
        own = None

        def SetFormatOptions(self, own):
            self.own = own

    def write(units, spec, feet, for_editing, options):
        return revit_crops.write_length(feet, False) if options.own.UseDefault else "{0:.2f} m".format(feet * 0.3048)
    db.UnitFormatUtils, db.FormatValueOptions, db.FamilySource = plain(Format=staticmethod(write)), FormatValueOptions, plain(Project="Project", Family="Family")
    if not hasattr(getattr(getattr(db, "Element", None), "Name", None), "GetValue"):
        db.Element = plain(Name=plain(GetValue=staticmethod(lambda element: element._name)))
    names = dict((number, name) for name, number in CATEGORIES.items())
    db.BuiltInCategory = "BuiltInCategory"
    found["clr"].GetClrType = lambda kind: kind
    system = found.get("System") or revit_curves.revit_families.types.ModuleType("System")
    system.Enum, found["System"] = plain(ToObject=staticmethod(lambda kind, number: names.get(number, number)), IsDefined=staticmethod(lambda kind, member: member in CATEGORIES)), system
    ui.ObjectType = plain(PointOnElement="PointOnElement")
    found["Autodesk.Revit.Exceptions"].OperationCanceledException = Canceled
    if doc is not None:
        found["pyrevit.revit"].uidoc = found["pyrevit"].revit.uidoc = doc.uidoc
    return found


# -- a project to work on ------------------------------------------------------------------------------------------------------

def project():
    """An elevation of a counter in a family, a ceiling, and a stool that is only drawn there; three levels; a symbol with three labels; and four types of spot elevations: with an arrowhead, without one, one that measures from the
    project's base, and one without a symbol."""
    doc = revit_curves.Document("Harbor Library")
    doc.stubborn, doc.no_levels, doc.refuses_family, doc.outdated = (), [], "", []
    doc.IsReadOnly, doc.tried, doc.unmeasurable, doc.heights, doc.loads_nothing, doc.text_side, doc.moves_text = False, [], set(), {}, False, 0.5, True
    doc.ActiveView = doc.view = View(doc, "East")
    doc.levels = [Level(doc, name, height) for name, height in (("Level 2", 14.0), ("Level 1", 0.0), ("Basement", -10.0))]
    doc.symbol = Family(doc, "Level Target", ["T.O. Counter", "SOFFIT", "Bar"])
    symbols = dict((doc.GetElement(key)._name, doc.GetElement(key)) for key in doc.symbol.symbols)
    doc.kinds = [SpotDimensionType(doc, "Target", symbols["SOFFIT"], arrow=True), SpotDimensionType(doc, "Target Plain", symbols["Bar"]), SpotDimensionType(doc, "Project", symbols["Bar"], base=False, color=3),
                 SpotDimensionType(doc, "No Symbol")]
    doc.usual = doc.kinds[0]
    doc.GetDefaultElementTypeId = lambda group: doc.usual.Id
    doc.Create = plain(NewSpotElevation=staticmethod(new_spot(doc)))

    def edit(family):
        if not family.IsEditable:
            raise BadArgument("The family is not editable.")
        doc.opened.append(FamilyDocument(family))
        return doc.opened[-1]
    doc.EditFamily = edit
    doc.opened = []
    top = Face("counter:SURFACE", XYZ(0, 0, 3), 1.0)
    doc.counter = Thing(doc, "Casework", FamilySymbol(doc, "CG - Base Cabinet", "36 Counter"), [GeometryInstance(Frame(XYZ(5, 0, 0)), [Solid([top], [Edge("counter:1:LINEAR", XYZ(-1, 0, 3), XYZ(1, 0, 3))])])], level=doc.levels[1])
    doc.ceiling = Thing(doc, "Ceilings", Kind(doc, "Compound Ceiling", "GWB on Metal Stud"), [Solid([Face("ceiling:SURFACE", XYZ(0, 0, 9), 20)])])
    doc.stool = Thing(doc, "Furniture", FamilySymbol(doc, "Bar Stool", "30"), [], [Solid([], [Edge("stool:-9999:LINEAR", XYZ(8, 0, 2), XYZ(9, 0, 2))])])
    doc.uidoc = plain(Document=doc, Selection=Selection(doc))
    return doc


def click(element, stable, x, z):
    return Reference(stable, element, XYZ(x, 0, z))
