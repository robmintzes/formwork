"""A stand-in for Revit that exports sheets: real, small PDFs, and texts that begin like a DWG."""

from __future__ import annotations

import enum
import os
from pathlib import Path
import shutil
import types


class Refusal(Exception):
    """What Revit raises. .NET's exceptions have their text in ``Message``, with the stack in str()."""

    def __init__(self, message):
        Exception.__init__(self, message + "\r\n   at Autodesk.Revit.DB.Document.Export()")
        self.Message = message


class ElementId:
    def __init__(self, value):
        self.Value = value if isinstance(value, int) else {"SHEET_NUMBER": -1007401, "SHEET_NAME": -1007400}[value]

    def __eq__(self, other):
        return isinstance(other, ElementId) and other.Value == self.Value

    def __hash__(self):
        return hash(self.Value)


ElementId.InvalidElementId = ElementId(-1)


class Element:
    IsValidObject = True

    def __init__(self, doc, name=""):
        self.Name, self.Document, self.Id = name, doc, ElementId(doc.next())
        doc.elements[self.Id.Value] = self


class Parameter:
    """``text`` is what it says; a number has it only as AsValueString."""

    def __init__(self, name, text, kind="String", key=None):
        self.Definition, self.StorageType, self.Id, self._text = types.SimpleNamespace(Name=name), kind, ElementId(key or 5000 + sum(map(ord, name))), text

    def AsString(self):
        return self._text if self.StorageType == "String" else None

    def AsValueString(self):
        return self._text


class View(Element):
    IsTemplate, CanBePrinted, AreImportCategoriesHidden, ArePointCloudsHidden = False, True, False, False

    def __init__(self, doc, name, kind="FloorPlan"):
        Element.__init__(self, doc, name)
        self.ViewType, self.hides = kind, set()

    def GetCategoryHidden(self, key):
        return key.Value in self.hides


class ViewSheet(View):
    IsPlaceholder = False

    def __init__(self, doc, number, name, views=(), **parameters):
        View.__init__(self, doc, name, "DrawingSheet")
        self.SheetNumber, self.views = number, list(views)
        self.parameters = [Parameter("Sheet Number", number, key="SHEET_NUMBER"), Parameter("Sheet Name", name, key="SHEET_NAME")] + [Parameter(key.replace("_", " "), text) for key, text in parameters.items()]
        self.read = 0

    def GetOrderedParameters(self):
        self.read += 1
        return self.parameters

    def GetAllPlacedViews(self):
        return {view.Id for view in self.views}

    def GetAllViewports(self):
        return types.SimpleNamespace(Count=len(self.views))


class ImportInstance(Element):
    """CAD. ``view`` is the one that it was put into, or None for the model."""

    def __init__(self, doc, name, linked=False, view=None):
        Element.__init__(self, doc)
        self.Category, self.IsLinked, self.ViewSpecific = types.SimpleNamespace(Name=name, Id=ElementId(doc.next())), linked, view is not None
        self.OwnerViewId, self.hidden_in = view.Id if view is not None else ElementId.InvalidElementId, set()

    def IsHidden(self, view):
        return view.Id.Value in self.hidden_in


class PointCloudInstance(ImportInstance):
    pass


class ViewSheetSet(Element):
    def __init__(self, doc, name, views, ordered=True):
        Element.__init__(self, doc, name)
        self.Views = set(views)
        if ordered:                     # since Revit 2023
            self.OrderedViewList = list(views)


class Rule:
    ParamId = Prefix = Separator = Suffix = None

    @staticmethod
    def Create():
        return Rule()


class PDFExportOptions:
    """``StopOnError`` and the like are as Revit has them at first."""

    def __init__(self, raster=False, quality="High"):
        self.Combine, self.FileName, self.StopOnError, self.AlwaysUseRaster, self.quality, self.rule, self.disposed = True, "", False, raster, quality, None, False

    def SetNamingRule(self, rule):
        self.rule = rule

    @staticmethod
    def IsValidNamingRule(rule):
        return PDFExportOptions.takes_rules and len(rule) == 1

    takes_rules = True

    def SetExportInBackground(self, there):
        self.background = there

    def Dispose(self):
        self.disposed = True


class DWGExportOptions:
    def __init__(self, layers="AIA"):
        self.MergedViews, self.layers, self.disposed = False, layers, False

    def Dispose(self):
        self.disposed = True


def _settings(kind, asked):
    """ExportPDFSettings and ExportDWGSettings: the setups that a project has saved."""
    def find(doc, name):
        return types.SimpleNamespace(**{asked: lambda: doc.setups[kind][name]()}) if name in doc.setups[kind] else None
    return types.SimpleNamespace(ListNames=lambda doc: list(doc.setups[kind]), FindByName=find)


def small_pdf(words, broken=False):
    """A PDF of one page that says something, as simple as they come."""
    drawing = "BT /F1 12 Tf 40 40 Td ({}) Tj ET".format(words.replace("(", "").replace(")", ""))
    parts = ["<</Type /Catalog /Pages 2 0 R>>", "<</Type /Pages /Kids [3 0 R] /Count 1 /MediaBox [0 0 612 396]>>", "<</Type /Page /Parent 2 0 R /Contents 4 0 R /Resources <</Font <</F1 5 0 R>>>>>>",
             "<</Length {}>>\nstream\n{}\nendstream".format(len(drawing), drawing), "<</Type /Font /Subtype /Type1 /BaseFont /Helvetica>>"]
    text, places = "%PDF-1.4\n", []
    for number, part in enumerate(parts):
        places.append(len(text))
        text += "{} 0 obj\n{}\nendobj\n".format(number + 1, part)
    end = "xref\n0 6\n0000000000 65535 f \n{}trailer\n<</Size 6 /Root 1 0 R>>\nstartxref\n{}\n%%EOF\n".format("".join("{:010} 00000 n \n".format(place) for place in places), len(text))
    return (text + ("" if broken else end)).encode("latin-1")


def small_dwg(words):
    """As much of a DWG as the tool looks at: how it begins, and its size."""
    return "AC1032 {}\n".format(words).ljust(4096, "-").encode("latin-1")


def says(path):
    """What one of these DWGs says, or any other file."""
    return Path(path).read_bytes().decode("latin-1").split("\n")[0].replace("AC1032 ", "")


class Document:
    """``trouble`` is {number of a sheet: what goes wrong with it, once or each time}: a function that gets (the document, its options) and raises, or returns False to have Revit say that."""

    IsValidObject, IsModifiable, IsFamilyDocument, IsReadOnly = True, False, False, False

    def __init__(self, title="Tower", path=""):
        self.Title, self.PathName, self.elements, self.last, self.watching = title, path, {}, 1000, []
        self.IsModelInCloud, self.IsWorkshared = False, False
        self.ProjectInformation, self.ActiveView = types.SimpleNamespace(GetOrderedParameters=lambda: self.information, parameters=None), None
        self.information, self.setups, self.trouble, self.calls = [], {"pdf": {}, "dwg": {}}, {}, []
        self.Application = types.SimpleNamespace(VersionNumber="2026", DocumentChanged=Watch(self.watching))

    def next(self):
        self.last += 1
        return self.last

    def Equals(self, other):
        return other is self

    def GetElement(self, key):
        return self.elements.get(key.Value)

    def change(self):
        """What Revit says after a transaction."""
        for watch in list(self.watching):
            watch(None, types.SimpleNamespace(GetDocument=lambda: self))

    def Export(self, folder, *rest):
        ids, options = rest[-2], rest[-1]
        sheet = self.elements[ids[0].Value]
        assert len(ids) == 1 and Path(folder).is_dir()
        kind = "pdf" if isinstance(options, PDFExportOptions) else "dwg"
        self.calls.append((sheet.SheetNumber, kind, options, folder))
        trouble = self.trouble.get((sheet.SheetNumber, kind))
        if trouble is not None and trouble(self, options) is False:
            return False
        if kind == "pdf":
            name = options.FileName if options.Combine else options.rule[0].Prefix
            Path(folder, name + ".pdf").write_bytes(small_pdf(sheet.SheetNumber + (" raster" if options.AlwaysUseRaster else "")))
        else:
            name = rest[0]
            Path(folder, name + ".dwg").write_bytes(small_dwg("{} {}".format(sheet.SheetNumber, options.layers)))
            Path(folder, name + ".pcp").write_text("plot")
            for view in [] if options.MergedViews else sheet.views:
                Path(folder, "{}-{}.dwg".format(name, view.Name)).write_bytes(small_dwg(view.Name))
        return True


class Watch:
    """An event of .NET."""

    def __init__(self, there):
        self.there = there

    def __iadd__(self, one):
        self.there.append(one)
        return self

    def __isub__(self, one):
        self.there.remove(one)
        return self


class Collector:
    def __init__(self, doc):
        self.found = [each for each in doc.elements.values() if each.IsValidObject]

    def OfClass(self, kind):
        self.found = [each for each in self.found if type(each) is kind]
        return self

    def __iter__(self):
        return iter(self.found)


class Attributes(enum.IntFlag):
    ReadOnly, Directory, Archive = 1, 16, 32


def _found(path):
    """What Windows says of a file. Its error 2 is that there is none in a folder that is there, and 3 that the way to it isn't there: only the first is .NET's FileNotFoundException."""
    try:
        return os.stat(path)
    except FileNotFoundError as error:
        if Path(path).parent.is_dir():
            raise
        raise OSError(3, "Could not find a part of the path '{}'.".format(path)) from error


def _ticks(seconds):
    return types.SimpleNamespace(Ticks=seconds // 100 + 621355968000000000)


class FileInfo:
    """Also what a DirectoryInfo lists."""

    def __init__(self, path):
        self.Name, self._path = Path(path).name, path

    Length = property(lambda self: _found(self._path).st_size)
    LastWriteTimeUtc = property(lambda self: _ticks(_found(self._path).st_mtime_ns))
    CreationTimeUtc = property(lambda self: _ticks(getattr(_found(self._path), "st_birthtime_ns", _found(self._path).st_ctime_ns)))
    Attributes = property(lambda self: Attributes.Directory if os.path.isdir(self._path) else Attributes.Archive)


class DirectoryInfo(FileInfo):
    def EnumerateFileSystemInfos(self):
        return [FileInfo(each.path) for each in os.scandir(self._path)]


def system_io(held):
    """What files.py uses of System.IO. ``held`` are the files that another program has open."""
    from tests.support import workbooks
    module = workbooks.system_io()
    module.held = held

    def free(path):
        if str(path) in held:
            raise OSError(32, "The process cannot access the file because it is being used by another process.")

    class File:
        @staticmethod
        def Delete(path):
            free(path)
            Path(path).unlink(missing_ok=True)

        @staticmethod
        def Move(path, place):
            free(path)
            _found(path)
            os.rename(path, place)          # on Windows not over another one

        @staticmethod
        def Replace(new, old, backup):
            assert backup is None and Path(old).exists() and Path(old).suffix == ".json", "only the tool's own notes are ever written over"
            os.replace(new, old)

        @staticmethod
        def Copy(source, target):
            assert not Path(target).exists()
            shutil.copy2(source, target)

        @staticmethod
        def GetAttributes(path):
            _found(path)
            return FileInfo(path).Attributes

    module.File, module.FileInfo, module.DirectoryInfo, module.FileAttributes, module.FileNotFoundException = File, FileInfo, DirectoryInfo, Attributes, FileNotFoundError
    return module


def modules(doc, alerts=None, held=()):
    """{name: module} for sys.modules: the Revit API, pyrevit with this document active, and what the tool uses of .NET."""
    def module(name, **values):
        made = types.ModuleType(name)
        made.__dict__.update(values)
        return made
    names = types.SimpleNamespace(**{name: name for name in ("FloorPlan", "CeilingPlan", "Elevation", "Section", "ThreeD", "AreaPlan", "EngineeringPlan", "Detail", "DrawingSheet", "DraftingView", "Legend")})
    db = module("pyrevit.DB", ElementId=ElementId, ViewSheet=ViewSheet, View=View, ImportInstance=ImportInstance, PointCloudInstance=PointCloudInstance, ViewSheetSet=ViewSheetSet,
                FilteredElementCollector=Collector, ViewType=names, StorageType=types.SimpleNamespace(String="String"), PDFExportOptions=PDFExportOptions, DWGExportOptions=DWGExportOptions,
                TableCellCombinedParameterData=Rule, ExportPDFSettings=_settings("pdf", "GetOptions"), ExportDWGSettings=_settings("dwg", "GetDWGExportOptions"),
                BuiltInParameter=types.SimpleNamespace(SHEET_NUMBER="SHEET_NUMBER", SHEET_NAME="SHEET_NAME"), ModelPathUtils=types.SimpleNamespace(ConvertModelPathToUserVisiblePath=lambda path: path.text))
    said = [] if alerts is None else alerts
    forms = module("pyrevit.forms", alert=lambda text, title=None, **more: said.append(text), pick_folder=lambda title=None, owner=None, init_dir="": init_dir and init_dir + "\\picked" or None)
    revit = module("pyrevit.revit", doc=doc, uidoc=None)
    process = types.SimpleNamespace(Id=4242, HasExited=False, StartTime=types.SimpleNamespace(Ticks=77), WorkingSet64=6 * 1024 ** 3)
    running = {4242: process}

    def by_number(number):
        if number not in running:
            raise ValueError("Process with an Id of {} is not running.".format(number))
        if isinstance(running[number], Exception):
            raise running[number]
        return running[number]
    computer = types.SimpleNamespace(AvailablePhysicalMemory=20 * 1024 ** 3)
    system = module("System", Action=lambda work: work, GC=types.SimpleNamespace(Collect=lambda: None, WaitForPendingFinalizers=lambda: None),
                    Environment=types.SimpleNamespace(GetFolderPath=lambda which: str(Path.home()), SpecialFolder=types.SimpleNamespace(MyDocuments="MyDocuments")))
    generic = types.SimpleNamespace()
    generic.__class_getitem__ = None

    class List:
        def __class_getitem__(cls, kind):
            return list
    return {
        "clr": module("clr", AddReference=lambda name: None), "System": system, "System.IO": system_io(set(held)), "System.Collections": module("System.Collections"),
        "System.Collections.Generic": module("System.Collections.Generic", List=List), "System.Diagnostics": module(
            "System.Diagnostics", Process=types.SimpleNamespace(GetCurrentProcess=lambda: process, GetProcessById=by_number, running=running)),
        "System.Windows": module("System.Windows"), "System.Windows.Threading": module("System.Windows.Threading", DispatcherPriority=types.SimpleNamespace(Background="Background")),
        "Microsoft": module("Microsoft"), "Microsoft.VisualBasic": module("Microsoft.VisualBasic"),
        "Microsoft.VisualBasic.Devices": module("Microsoft.VisualBasic.Devices", ComputerInfo=lambda: computer, computer=computer),
        "pyrevit": module("pyrevit", DB=db, forms=forms, revit=revit), "pyrevit.DB": db, "pyrevit.forms": forms, "pyrevit.revit": revit,
    }


def tower(path=""):
    """A project with nine sheets, two sets, CAD and a point cloud."""
    doc = Document("Tower", path)
    doc.information = [Parameter("Project Name", "Harbor Tower"), Parameter("Project Number", "24102"), Parameter("Client Name", "")]
    plan, ceiling, east, notes, scan = [View(doc, *each) for each in (("Level 1 - Finishes", "FloorPlan"), ("Level 1 - Ceiling", "CeilingPlan"), ("Lobby - East", "Elevation"),
                                                                      ("General Notes", "DraftingView"), ("Lobby 3D", "ThreeD"))]
    data = (("A-000", "Cover", [], "0"), ("A-001", "General Notes", [notes], "0"), ("A-101", "Finish Plan - Level 1", [plan], "2"), ("A-102", "Ceiling Plan - Level 1", [ceiling], "2"),
            ("A-201", "Lobby Elevations", [east, scan], "1"), ("A-10", "Details", [], "1"), ("A-9", "Schedules", [], "1"), ("ID-1", "1ST/GROUND: Furniture", [], ""), ("ID-2", "Furniture", [], "3"))
    doc.sheets = dict((number, ViewSheet(doc, number, name, views, Current_Revision=revision, Drawn_By="RM")) for number, name, views, revision in data)
    placeholder = ViewSheet(doc, "X-1", "Not drawn here")
    placeholder.IsPlaceholder = True
    doc.base, doc.logo, doc.cloud = ImportInstance(doc, "Base Building.dwg", True), ImportInstance(doc, "Logo.dwg", view=doc.sheets["A-000"]), PointCloudInstance(doc, "Lobby.rcp")
    doc.cloud.hidden_in = {plan.Id.Value, ceiling.Id.Value, east.Id.Value}
    doc.views = dict(plan=plan, ceiling=ceiling, east=east, notes=notes, scan=scan)
    doc.sets = [ViewSheetSet(doc, "Permit Set", [doc.sheets[number] for number in ("A-000", "A-201", "A-101", "A-9")]), ViewSheetSet(doc, "Views only", [plan])]
    doc.setups = {"pdf": {"Full Size": PDFExportOptions, "All raster": lambda: PDFExportOptions(raster=True)}, "dwg": {"Office Standard": lambda: DWGExportOptions("Office"), "Consultant": DWGExportOptions}}
    doc.ActiveView = doc.sheets["A-101"]
    return doc
