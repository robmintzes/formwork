"""A stand-in for Revit with levels: heads, monitored links, global parameters that drive dimensions, worksets, plan views, and two sections to pick in."""

from __future__ import annotations

import itertools
import re
import types

from tests.support import revit_storage
from tests.support.revit_storage import Schema


class ElementId:
    def __init__(self, value):
        self.Value = value

    def __eq__(self, other):
        return isinstance(other, ElementId) and other.Value == self.Value

    def __hash__(self):
        return hash(self.Value)


ElementId.InvalidElementId = ElementId(-1)
WorksetId = type("WorksetId", (), {"__init__": lambda self, number: setattr(self, "IntegerValue", number)})


class XYZ:
    def __init__(self, x=0.0, y=0.0, z=0.0):
        self.X, self.Y, self.Z = float(x), float(y), float(z)

    def DotProduct(self, other):
        return self.X * other.X + self.Y * other.Y + self.Z * other.Z

    def Add(self, other):
        return XYZ(self.X + other.X, self.Y + other.Y, self.Z + other.Z)

    def Subtract(self, other):
        return XYZ(self.X - other.X, self.Y - other.Y, self.Z - other.Z)

    def Multiply(self, number):
        return XYZ(self.X * number, self.Y * number, self.Z * number)


class Transform:
    """Only moved up, or tilted, which is all that counts for levels."""

    def __init__(self, up=0.0, tilted=False):
        self.up, self.BasisZ = up, XYZ(0, 0.1 if tilted else 0, 0.995 if tilted else 1)

    def OfPoint(self, point):
        return XYZ(point.X, point.Y, point.Z + self.up)

    def Multiply(self, other):
        return Transform(self.up + other.up, other.BasisZ.Z != 1)

    @staticmethod
    def CreateTranslation(vector):
        return Transform(vector.Z)


class Refusal(Exception):
    """An ArgumentException or InvalidOperationException of Revit."""

    def __init__(self, message):
        Exception.__init__(self, message + "\r\n   at Autodesk.Revit.DB.Element.set_Name(String value)")
        self.Message = message


class Parameter:
    def __init__(self, get, put=None):
        self._get, self._put, self.IsReadOnly = get, put, put is None

    def AsInteger(self):
        return self._get()

    def Set(self, value):
        assert not self.IsReadOnly
        return self._put(value) is not False


class Element:
    def __init__(self, doc, name=""):
        self._name, self.Document, self.Id, self.workset = name, doc, ElementId(next(doc.numbers)), doc.active_workset
        doc.elements[self.Id] = self

    @property
    def Name(self):
        return self._name

    @Name.setter
    def Name(self, value):
        self.Document.must_change(self)
        if value == self.Document.refuses_name:
            raise Refusal("This name is reserved.")
        if re.search(r"[\\:{}\[\]|;<>?`~]", value) or not value.strip():
            raise Refusal("The name cannot contain prohibited characters.")
        if any(other is not self and type(other) is type(self) and other.Name.lower() == value.lower() and getattr(other, "ViewType", None) == getattr(self, "ViewType", None) for other in self.Document.elements.values()):
            raise Refusal("The name entered is already in use. Enter a unique name.")
        self._name = value

    @property
    def WorksetId(self):
        return WorksetId(self.workset)


class LevelType(Element):
    def __init__(self, doc, name, base=0):
        Element.__init__(self, doc, name)
        self.base = base

    def get_Parameter(self, key):
        return Parameter(lambda: self.base) if key == "LEVEL_RELATIVE_BASE_TYPE" else None


class Level(Element):
    """``monitors`` are links. ``extent`` is how far it reaches to the right in a section, or None when it isn't drawn."""

    Pinned = False

    def __init__(self, doc, name, z, kind, monitors=(), extent=100.0):
        Element.__init__(self, doc, name)
        self.ProjectElevation, self.kind, self.monitors, self.extent, self.tied = z, kind.Id, list(monitors), extent, None

    def GetTypeId(self):
        return self.kind

    def ChangeTypeId(self, key):
        self.Document.must_change(self)
        assert isinstance(self.Document.GetElement(key), LevelType)
        self.kind = key

    def IsMonitoringLinkElement(self):
        return bool(self.monitors)

    def GetMonitoredLinkElementIds(self):
        return [link.Id for link in self.monitors]

    def GetCurvesInView(self, how, view):
        assert how == "ViewSpecific"
        ends = [XYZ(-self.extent, 0, self.ProjectElevation), XYZ(self.extent, 0, self.ProjectElevation)] if self.extent is not None else []
        return [types.SimpleNamespace(GetEndPoint=lambda end: ends[end])] if ends else []

    def GetPlaneReference(self):
        return self

    def get_Parameter(self, key):
        if key != "ELEM_PARTITION_PARAM" or not self.Document.IsWorkshared:
            return None

        def put(number):
            if self.Document.keeps_worksets:
                return False
            if self.Document.worksets[number].held:
                raise Refusal("The workset is not editable.")
            self.workset = number
        return Parameter(lambda: self.workset, put)


class RevitLinkInstance(Element):
    def __init__(self, doc, source, up=0.0, tilted=False):
        Element.__init__(self, doc, source.Title if source is not None else "gone")
        self.source, self.transform = source, Transform(up, tilted)

    def GetLinkDocument(self):
        return self.source

    def GetTotalTransform(self):
        return self.transform


class Workset:
    def __init__(self, number, name):
        self.Id, self.Name, self.held, self.IsOpen = WorksetId(number), name, "", True

    IsEditable = property(lambda self: not self.held)
    Owner = property(lambda self: self.held)


class GlobalParameter(Element):
    """One with the value None is one that nobody has given a value yet."""

    IsReporting = False

    def __init__(self, doc, name, kind="Length", value=0.0):
        Element.__init__(self, doc, name)
        self.kind, self.value, self.labels = kind, value, []

    @staticmethod
    def Create(doc, name, kind):
        doc.must_change()
        if any(isinstance(each, GlobalParameter) and each.Name == name for each in doc.elements.values()):
            raise Refusal("The name is in use.")
        return GlobalParameter(doc, name, kind)

    def GetDefinition(self):
        return types.SimpleNamespace(GetDataType=lambda: self.kind)

    def GetValue(self):
        return types.SimpleNamespace(Value=self.value) if self.value is not None else types.SimpleNamespace()

    def SetValue(self, value):
        self.Document.must_change()
        self.value = value.Value

    def CanLabelDimension(self, key):
        return self.Document.takes_labels

    def LabelDimension(self, key):
        dimension = self.Document.GetElement(key)
        self.labels.append(dimension)
        upper, lower = dimension.both
        # Revit moves one of the two when they aren't as far apart as the parameter says.
        if abs(upper.ProjectElevation - lower.ProjectElevation - self.value) > 1e-9:
            upper.ProjectElevation = lower.ProjectElevation + self.value


class Dimension(Element):
    def __init__(self, doc, view, line, both):
        Element.__init__(self, doc, "")
        self.view, self.line, self.both = view, line, sorted(both, key=lambda level: -level.ProjectElevation)


class View(Element):
    """``plane`` is the normal of its work plane."""

    def __init__(self, doc, name, kind="Section", level=None, plane=None, template=False, primary=None, scheme=None):
        Element.__init__(self, doc, name)
        self.ViewType, self.GenLevel, self.IsTemplate, self.primary, self.AreaScheme = kind, level, template, primary, scheme
        self.ViewDirection, self.RightDirection, self.UpDirection, self.Origin = XYZ(0, -1, 0), XYZ(1, 0, 0), XYZ(0, 0, 1), XYZ(0, 5, 0)
        self.SketchPlane = SketchPlane(plane) if plane is not None else None

    def GetPrimaryViewId(self):
        return self.primary.Id if self.primary is not None else ElementId.InvalidElementId


class ViewPlan(View):
    @property
    def AreaScheme(self):
        if self.IsTemplate:
            raise Refusal("A view template has no area scheme.")
        return self.scheme

    @AreaScheme.setter
    def AreaScheme(self, value):
        self.scheme = value


class SketchPlane:
    def __init__(self, normal):
        self.normal = normal

    def GetPlane(self):
        return types.SimpleNamespace(Normal=self.normal)

    @staticmethod
    def Create(doc, plane):
        doc.must_change()
        return SketchPlane(plane)


class Collector:
    def __init__(self, doc):
        self.found = list(doc.elements.values())

    def OfClass(self, kind):
        return [each for each in self.found if isinstance(each, kind)]


class Document(revit_storage.Document):
    """``trouble`` is {name of a level: why Revit refuses to copy it to there}. ``warns`` are warnings that the next commits bring."""

    def __init__(self, title="Tower", workshared=False):
        revit_storage.Document.__init__(self, workshared)
        self.Title, self.elements, self.numbers, self.IsValidObject, self.IsFamilyDocument, self.IsReadOnly = title, {}, itertools.count(1000), True, False, False
        self.worksets, self.active_workset, self.parameters_allowed, self.takes_labels, self.trouble, self.warns, self.after = {1: Workset(1, "Shell"), 2: Workset(2, "Shared Levels and Grids")}, 1, True, True, {}, [], None
        self.answers = True
        self.Create = types.SimpleNamespace(NewDimension=lambda view, line, both: self.must_change() or Dimension(self, view, line, both))

    def must_change(self, element=None):
        assert self.changing, "outside a transaction"
        if element is not None and self.IsWorkshared and element.Id in self.held:
            raise Refusal("The element is owned by another user.")

    def GetElement(self, key):
        return self.elements.get(key)

    def Delete(self, key):
        """Whatever depends on an element goes with it, and Revit says what has."""
        self.must_change()
        gone = [key] + [each.Id for each in self.elements.values() if isinstance(each, Level) and each.kind == key or getattr(each, "hangs_on", None) == key]
        for each in gone:
            del self.elements[each]
        return gone

    def GetUnits(self):
        return "feet and inches"

    def Regenerate(self):
        assert self.changing

    def GetWorksetTable(self):
        return types.SimpleNamespace(GetWorkset=lambda key: self.worksets[key.IntegerValue])

    def levels(self):
        """{name: height}, from below."""
        return {level.Name: round(level.ProjectElevation, 6) for level in sorted((each for each in self.elements.values() if isinstance(each, Level)), key=lambda each: (each.ProjectElevation, each.Name))}

    def level(self, name):
        return next(each for each in self.elements.values() if isinstance(each, Level) and each.Name == name)

    def state(self):
        return dict(self.elements), {key: {name: list(value) if isinstance(value, list) else value for name, value in vars(each).items()} for key, each in self.elements.items()}


class _Kept:
    """What a transaction, a part of one or a group has to bring back: the elements, as they were."""

    def Start(self):
        self.kept = self.doc.state()
        return super().Start()

    def RollBack(self):
        elements, values = self.kept
        self.doc.elements = elements
        for key, each in elements.items():
            vars(each).clear()
            vars(each).update(values[key])
        return super().RollBack()


class Transaction(_Kept, revit_storage.Transaction):
    verdict = None

    def GetFailureHandlingOptions(self):
        return types.SimpleNamespace(SetFailuresPreprocessor=lambda each: setattr(self, "verdict", each), SetForcedModalHandling=lambda each: None, SetClearAfterRollback=lambda each: None)

    def Commit(self):
        warns, self.doc.warns = self.doc.warns, []
        messages = [types.SimpleNamespace(GetDescriptionText=lambda text=text: text, GetSeverity=lambda: "Warning") for text in warns]
        if messages:
            self.verdict.PreprocessFailures(types.SimpleNamespace(GetFailureMessages=lambda: messages, DeleteWarning=lambda message: None))
        return super().Commit()


class SubTransaction(_Kept, revit_storage.Transaction):
    def __init__(self, doc):
        revit_storage.Transaction.__init__(self, doc, "")

    def Commit(self):
        return self._end("Committed")


class TransactionGroup(_Kept, revit_storage.TransactionGroup):
    pass


def _copy_here(doc, keys, up):
    doc.must_change()
    made = []
    for key in keys:
        level = doc.GetElement(key)
        made.append(Level(doc, "Copy of " + level.Name, level.ProjectElevation + up.Z, doc.GetElement(level.kind), level.monitors if doc.copies_monitor else (), level.extent).Id)
    return made                 # on the active workset, as all that is new


def _copy_from(source, keys, doc, transform, options):
    doc.must_change()
    if transform.BasisZ.Z != 1:
        raise Refusal("The levels are not parallel.")
    made = []
    for key in keys:
        level = source.GetElement(key)
        kind, there = source.GetElement(level.kind), None
        there = next((each for each in doc.elements.values() if isinstance(each, LevelType) and each.Name == kind.Name), None)
        if there is not None:
            assert options.handler.OnDuplicateTypeNamesFound(None) == "UseDestinationTypes"
        made.append(Level(doc, "Copy of " + level.Name, level.ProjectElevation + transform.up, there or LevelType(doc, kind.Name, kind.base), (), level.extent).Id)
    return made


Document.copies_monitor = Document.keeps_worksets = False
Document.PathName = ""


class CopyPasteOptions:
    def SetDuplicateTypeNamesHandler(self, handler):
        self.handler = handler


def _copy(*args):
    return _copy_here(*args) if len(args) == 3 else _copy_from(*args)


def feet_text(feet, for_editing=False):
    """Feet and inches, as Revit writes them, to a quarter of an inch."""
    inches = round(abs(feet) * 48) / 4.0
    whole, rest = divmod(inches, 12)
    text = "{}' - {}\"".format(int(whole), "{:g}".format(rest))
    return ("-" if feet < 0 and inches else "") + text


def feet_read(text):
    found = re.fullmatch(r"\s*(-?)\s*(?:(\d+(?:\.\d+)?)\s*'?)?\s*-?\s*(?:(\d+(?:\.\d+)?)\s*\")?\s*", text)
    if not found or not (found.group(2) or found.group(3)):
        return None
    return (float(found.group(2) or 0) + float(found.group(3) or 0) / 12.0) * (-1 if found.group(1) else 1)


class Selection:
    """``answers`` is what the user does at each pick: [references], a point, or None for Esc. ``asked`` are the prompts."""

    def __init__(self, doc):
        self.doc, self.answers, self.asked, self.chosen = doc, [], [], []

    def GetReferences(self):
        return list(self.chosen)

    def _answer(self, prompt):
        self.asked.append(prompt)
        answer = self.answers.pop(0) if self.answers else None
        if answer is None:
            raise OperationCanceled("The user aborted the pick operation.")
        if isinstance(answer, Exception):
            raise answer
        return answer

    def PickObjects(self, kind, only, prompt):
        found = self._answer(prompt)
        assert all(only.AllowReference(each, None) if kind == "LinkedElement" else only.AllowElement(self.doc.GetElement(each.ElementId)) for each in found), "the filter lets them through"
        return found

    def PickObject(self, kind, only, prompt):
        return self.PickObjects(kind, only, prompt)[0]

    def PickPoint(self, snaps, prompt):
        assert snaps == 63, "a click snaps"
        view = self.doc.ActiveView
        assert view.SketchPlane is not None, "No work plane set in current view."
        return self._answer(prompt)


class UIDocument:
    def __init__(self, doc, application):
        self.Document, self.Application, self.Selection = doc, application, Selection(doc)

    ActiveView = property(lambda self: self.Document.ActiveView)


class OperationCanceled(Exception):
    pass


def reference(element, linked=None):
    return types.SimpleNamespace(ElementId=element.Id, LinkedElementId=linked.Id if linked is not None else ElementId.InvalidElementId)


def modules(doc, alerts):
    """{name: module} for sys.modules: the Revit API, pyrevit with this project open, and what the tool uses of .NET."""
    found = revit_storage.modules()
    db = found["pyrevit.DB"]

    def plain(*names):
        return types.SimpleNamespace(**{name: name for name in names})

    def try_parse(units, kind, text, value):
        feet = feet_read(text)
        value.Value = feet
        return feet is not None

    def find(document, name):
        return next((each.Id for each in document.elements.values() if isinstance(each, GlobalParameter) and each.Name == name), ElementId.InvalidElementId)

    def check_out(document, keys):
        if not document.answers:
            raise Refusal("The central model cannot be reached.")
        return [key for key in keys if key not in document.held]
    stored = db.FilteredElementCollector
    values = dict(
        ElementId=ElementId, XYZ=XYZ, Transform=Transform, Level=Level, LevelType=LevelType, RevitLinkInstance=RevitLinkInstance, GlobalParameter=GlobalParameter, ViewPlan=ViewPlan, SketchPlane=SketchPlane,
        Transaction=Transaction, SubTransaction=SubTransaction, TransactionGroup=TransactionGroup, CopyPasteOptions=CopyPasteOptions, IDuplicateTypeNamesHandler=object, WorksetKind=plain("UserWorkset"),
        FilteredElementCollector=lambda document: types.SimpleNamespace(OfClass=lambda kind: stored(document).OfClass(kind) if kind is revit_storage.DataStorage else Collector(document).OfClass(kind)),
        FilteredWorksetCollector=lambda document: types.SimpleNamespace(OfKind=lambda kind: list(document.worksets.values())), Element=types.SimpleNamespace(Name=types.SimpleNamespace(GetValue=lambda each: each.Name)),
        BuiltInParameter=plain("LEVEL_RELATIVE_BASE_TYPE", "ELEM_PARTITION_PARAM"), SpecTypeId=plain("Length"), DatumExtentType=plain("ViewSpecific"), DuplicateTypeAction=plain("UseDestinationTypes"),
        FailureSeverity=plain("Warning", "Error"), FailureProcessingResult=plain("Continue", "ProceedWithRollBack"),
        ViewType=plain("Section", "Elevation", "Detail", "FloorPlan", "CeilingPlan", "AreaPlan", "EngineeringPlan"), ElementTransformUtils=types.SimpleNamespace(CopyElements=_copy),
        Line=types.SimpleNamespace(CreateBound=lambda one, other: (one, other)), DoubleParameterValue=lambda feet: types.SimpleNamespace(Value=feet), ReferenceArray=type("ReferenceArray", (list,), {"Append": list.append}),
        Plane=types.SimpleNamespace(CreateByNormalAndOrigin=lambda normal, origin: normal), UnitFormatUtils=types.SimpleNamespace(Format=lambda units, kind, feet, editing: feet_text(feet, editing), TryParse=try_parse),
        GlobalParametersManager=types.SimpleNamespace(AreGlobalParametersAllowed=lambda document: document.parameters_allowed, FindByName=find, GetAllGlobalParameters=lambda document: [
            each.Id for each in document.elements.values() if isinstance(each, GlobalParameter)]), Reference=lambda element: reference(element))
    db.__dict__.update(values)
    db.WorksharingUtils.CheckoutElements = check_out
    errors = found["Autodesk.Revit.Exceptions"]
    errors.ArgumentException = errors.InvalidOperationException = Refusal
    errors.OperationCanceledException = OperationCanceled

    def module(name, **more):
        made = types.ModuleType(name)
        made.__dict__.update(more)
        return made
    selection = module("Autodesk.Revit.UI.Selection", ISelectionFilter=object, ObjectType=plain("Element", "LinkedElement"),
                       ObjectSnapTypes=types.SimpleNamespace(Endpoints=1, Midpoints=2, Nearest=4, Intersections=8, Points=16, WorkPlaneGrid=32))
    posted = []
    ui = module("Autodesk.Revit.UI", Selection=selection, PostableCommand=plain("CopyMonitorSelectLink"), RevitCommandId=types.SimpleNamespace(LookupPostableCommandId=lambda which: which))
    uidoc = UIDocument(doc, types.SimpleNamespace(CanPostCommand=lambda which: doc.can_post, PostCommand=posted.append, posted=posted))
    revit = module("pyrevit.revit", doc=doc, uidoc=uidoc)
    forms = module("pyrevit.forms", alert=lambda text, title=None, **_: alerts.append(text))
    system = found["System"]
    system.Double, system.Int64 = float, int
    found["Autodesk.Revit.DB"].__dict__.update(ElementId=ElementId, BuiltInCategory=plain())

    class List:
        def __class_getitem__(cls, kind):
            return list
    found["pyrevit"].__dict__.update(revit=revit, forms=forms)
    found.update({"Autodesk.Revit.UI": ui, "Autodesk.Revit.UI.Selection": selection, "pyrevit.revit": revit, "pyrevit.forms": forms, "System.Collections": module("System.Collections"),
                  "System.Collections.Generic": module("System.Collections.Generic", List=List), "clr": module("clr", Reference={float: lambda: types.SimpleNamespace(Value=None)})})
    return found


Document.can_post, Document.refuses_name = True, None


def tower(workshared=False):
    """A project with five floors of slab levels, the architect's model that three of them monitor, and one more linked model. ``doc.arch`` and ``doc.mep`` are the links."""
    doc = Document("Tower", workshared)
    architect, engineer = Document("ARCH"), Document("MEP")
    theirs = LevelType(architect, "8mm Head")
    for name, z in (("LEVEL 1", 0.0), ("LEVEL 1 MEZZ", 9.0), ("LEVEL 2", 14.0), ("LEVEL 3", 26.0), ("LEVEL 10", 110.0), ("ROOF", 122.0)):
        Level(architect, name, z - 100.0, theirs, extent=200.0)
    Level(engineer, "T.O.S. 2", 14.0, LevelType(engineer, "Circle Head"))
    doc.arch, doc.mep = RevitLinkInstance(doc, architect, up=100.0), RevitLinkInstance(doc, engineer)
    doc.heads = {name: LevelType(doc, name, base) for name, base in (("Circle Head", 0), ("AFF Head", 0), ("TOS Head", 0), ("TOS Head - Survey", 1))}
    for name, z, head, monitors in (("Level 1", 0.0, "Circle Head", [doc.arch]), ("Level 2", 14.0, "Circle Head", [doc.arch]), ("Level 3 TOS", 26.0, "TOS Head", []), ("Level 3 FFL", 26.0 + 1 / 3, "AFF Head", []),
                                    ("Penthouse", 60.0, "Circle Head", [])):
        Level(doc, name, z, doc.heads[head], monitors)
    doc.offset = GlobalParameter(doc, "Finish Floor Offset", "Length", 1 / 3)
    doc.section, doc.elevation = View(doc, "Section 1", "Section", plane=XYZ(0, 1, 0)), View(doc, "East", "Elevation")
    doc.ActiveView = doc.section
    for name, level, kind in (("Level 2", "Level 2", "FloorPlan"), ("Level 2", "Level 2", "CeilingPlan"), ("Finish Plan", "Level 2", "FloorPlan"), ("Level 1", "Level 1", "FloorPlan")):
        ViewPlan(doc, name, kind, doc.level(level))
    return doc
