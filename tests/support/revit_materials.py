# -*- coding: utf-8 -*-
"""A stand-in for the part of Revit that Materials Batch uses: materials with marks, patterns, colors and shading, and what nothing
uses.

It runs the tool's real Python in tests, in the browser preview and on pyRevit's IronPython. It is not evidence about
Revit. What it does the same is what Autodesk documents, or what the source measured in Revit: names of materials are unique and some letters
are refused, only the foreground of the surface takes a model pattern, GetUnusedElements came with Revit 2024, and an error at
commit takes the whole transaction back.

Runs on CPython 3 and IronPython 2.7: ASCII source, no f-strings, no annotations.
"""
try:
    from tests.support import revit_curves, revit_legends, revit_marks
except ImportError:         # on IronPython, with this folder on the path
    import revit_curves
    import revit_legends
    import revit_marks

plain, ElementId, NONE = revit_curves.plain, revit_curves.ElementId, revit_curves.NONE
Refusal, BadArgument = revit_curves.InvalidOperationException, revit_curves.ArgumentException
Element, Color, FillPatternElement, named = revit_legends.Element, revit_legends.Color, revit_legends.FillPatternElement, revit_legends.named
PROHIBITED = revit_legends.PROHIBITED
MATERIALS = -2000700


class Document(revit_marks.Document):
    """``unused_breaks`` is an error that Revit has instead of the unused materials. ``meddles`` is called with every material that a
    transaction has changed, once it is committed, as an add-in that listens would be. ``takes_along`` are elements that a deleted
    material takes along. ``behind`` when others have synchronized something that this copy of the project doesn't have, and ``asked`` counts
    how often that was asked."""

    def __init__(self, title):
        revit_marks.Document.__init__(self, title)
        self.unused_breaks, self.meddles, self.takes_along = None, None, []
        self.behind, self.asked = False, 0

    def HasAllChangesFromCentral(self):
        self.asked += 1
        if not self.IsWorkshared:
            raise Refusal("This Document is not a workshared document.")
        if self.central is not None:
            raise self.central
        return not self.behind

    def GetWorksharingCentralModelPath(self):
        return plain(Empty=not self.central_path, path=self.central_path)

    def GetUnusedElements(self, kinds):
        if self.unused_breaks is not None:
            raise self.unused_breaks
        assert [key.Value for key in kinds] == [MATERIALS], "ask for materials only"
        used = [key.Value for each in self.all() if isinstance(each, Layers) for key in each.keys]
        return [each.Id for each in self.all() if isinstance(each, Material) and each.Id.Value not in used]

    def Delete(self, which):
        gone = list(revit_marks.Document.Delete(self, which))
        return gone + [each.Id for each in self.takes_along]


class OldDocument(Document):
    """Revit 2023 doesn't say what is unused."""

    @property
    def GetUnusedElements(self):
        raise AttributeError("GetUnusedElements")


class Layers(Element):
    """Something that uses these materials."""

    def __init__(self, doc, name, materials):
        Element.__init__(self, doc, name)
        self.keys = [each.Id for each in materials]


def _pattern(self, value):
    if value != NONE and not isinstance(self.Document.GetElement(value), FillPatternElement):
        raise BadArgument("The patternId must either be InvalidElementId or represent a valid FillPatternElement.")


def _drafting(self, value):
    _pattern(self, value)
    if value != NONE and self.Document.GetElement(value).target != "Drafting":
        raise BadArgument("The patternId must be a 'Drafting' pattern.")


def _percent(self, value):
    if not 0 <= value <= 100:
        raise BadArgument("The transparency must be in the range [0, 100].")


def _guarded(name, check=None):
    def write(self, value):
        self.Document.must_be_open()
        if check is not None:
            check(self, value)
        self.__dict__["_" + name] = value
    return property(lambda self: self.__dict__["_" + name], write)


class Material(Element):
    """``locked`` when its Mark can't be written. ``keeps_color`` when it has its own idea of its shading."""

    def __init__(self, doc, name, mark="", comments="", color=(120, 120, 120), surface=None, cut=None):
        Element.__init__(self, doc, name)
        self.values = {"ALL_MODEL_MARK": mark, "ALL_MODEL_INSTANCE_COMMENTS": comments}
        self.locked, self.keeps_color, self.UniqueId = False, False, "uid-{0}".format(self.Id.Value)
        black = Color(0, 0, 0)
        self.__dict__.update(_SurfaceForegroundPatternId=surface.Id if surface else NONE, _SurfaceBackgroundPatternId=NONE, _CutForegroundPatternId=cut.Id if cut else NONE,
                             _CutBackgroundPatternId=NONE, _SurfaceForegroundPatternColor=black, _SurfaceBackgroundPatternColor=black, _CutForegroundPatternColor=black,
                             _CutBackgroundPatternColor=black, _UseRenderAppearanceForShading=False, _Transparency=0, _color=Color(*color))

    SurfaceForegroundPatternId, SurfaceBackgroundPatternId = _guarded("SurfaceForegroundPatternId", _pattern), _guarded("SurfaceBackgroundPatternId", _drafting)
    CutForegroundPatternId, CutBackgroundPatternId = _guarded("CutForegroundPatternId", _drafting), _guarded("CutBackgroundPatternId", _drafting)
    SurfaceForegroundPatternColor, SurfaceBackgroundPatternColor = _guarded("SurfaceForegroundPatternColor"), _guarded("SurfaceBackgroundPatternColor")
    CutForegroundPatternColor, CutBackgroundPatternColor = _guarded("CutForegroundPatternColor"), _guarded("CutBackgroundPatternColor")
    UseRenderAppearanceForShading, Transparency = _guarded("UseRenderAppearanceForShading"), _guarded("Transparency", _percent)

    @property
    def Color(self):
        return self._color

    @Color.setter
    def Color(self, value):
        self.Document.must_be_open()
        if not self.keeps_color:
            self._color = value

    @staticmethod
    def Create(doc, name):
        doc.must_be_open()
        _check(doc, name)
        return Material(doc, name).Id

    @property
    def Name(self):
        return self._name

    @Name.setter
    def Name(self, value):
        self.Document.must_be_open()
        _check(self.Document, value, self)
        self._name = value.strip()

    def get_Parameter(self, which):
        found = Element.get_Parameter(self, which)
        if self.locked and which == "ALL_MODEL_MARK":
            return plain(AsString=staticmethod(lambda: found.AsString()), Set=None, IsReadOnly=True)
        return found


def _check(doc, name, own=None):
    if not name.strip() or any(letter in PROHIBITED for letter in name):
        raise BadArgument("name cannot include prohibited characters.")
    if any(isinstance(each, Material) and each is not own and each._name.lower() == name.strip().lower() for each in doc.all()):
        raise BadArgument("The given value for name is already in use as a material name.")


class Transaction(revit_curves.Transaction):
    def Commit(self):
        doc, before = self.doc, dict((each.Id.Value, (each._name, dict(each.values))) for each in self.doc.all() if isinstance(each, Material))
        done = revit_curves.Transaction.Commit(self)
        if done == "Committed" and doc.meddles is not None:
            for each in [each for each in doc.all() if isinstance(each, Material) and before.get(each.Id.Value) is not None]:
                doc.meddles(each)
        return done


def modules(doc, alerts=None):
    """{name: module} for sys.modules: the Revit API, and pyrevit with this document active."""
    found = revit_marks.modules(doc, alerts)
    db = found["Autodesk.Revit.DB"]
    db.Material, db.FillPatternElement, db.Transaction, db.Color = Material, FillPatternElement, Transaction, Color
    db.BuiltInCategory.OST_Materials = MATERIALS
    db.FillPatternTarget = plain(Drafting="Drafting", Model="Model")
    db.ModelPathUtils = plain(ConvertModelPathToUserVisiblePath=staticmethod(lambda path: path.path))
    return found


# -- a project to work on ----------------------------------------------------------------------

def patterns(doc):
    """The fill patterns of the project, by name."""
    made = [FillPatternElement(doc, "<Solid fill>", solid=True), FillPatternElement(doc, "Sand", [(37, 0.09, [0.02, 0.1]), (0, 0.13, [0.01, 0.17])]),
            FillPatternElement(doc, "Diagonal up", [(45, 0.125, [])]), FillPatternElement(doc, "Concrete", [(50, 0.4, [0.05, 0.5]), (355, 0.33, [0.04, 0.44])]),
            FillPatternElement(doc, "Tile 12x24", [(0, 12, []), (90, 24, [])], target="Model"), FillPatternElement(doc, "Brick, running", [(0, 2.67, []), (90, 8, [2.67, 2.67], 4)], target="Model"),
            FillPatternElement(doc, "Wood grain", [(0, 0.2, [3, 0.4]), (0, 0.55, [1.2, 0.9])], target="Model"), FillPatternElement(doc, "Wood grain", [(0, 0.06, [0.5, 0.1])])]
    return dict(((each._name, each.target), each) for each in made)


def project(workshared=False, old=False):
    """A small project. What goes with it is ``library.csv`` in materials_batch.py: see the comments there."""
    doc = (OldDocument if old else Document)("Harbor Library")
    doc.IsWorkshared, doc.PathName = workshared, "C:\\Projects\\Harbor\\Harbor Library.rvt"
    found = patterns(doc)
    wood, sand = found["Wood grain", "Model"], found["Sand", "Drafting"]
    made = [
        Material(doc, "_WD-01_Oak, white", "WD-01", "Rift cut", (205, 172, 125), wood),                     # as the library has it
        Material(doc, "_WD-02_Walnut", "WD-02", "", (110, 78, 55), wood),                                    # renamed and recolored
        Material(doc, "_CP-01_Carpet tile", "CP-01", "", (88, 96, 110), cut=sand),                           # another pattern
        Material(doc, "_ST-01_Limestone, honed", "", "", (214, 205, 186)),                                   # somebody cleared its Mark
        Material(doc, "_PT-07_Paint, sage", "PT-07", "", (164, 178, 150)),                                   # not in the library, not used
        Material(doc, "_PT-08_Paint, rust", "PT-08", "", (150, 78, 48)),                                     # not in the library, and used
        Material(doc, "Default", "", "", (128, 128, 128)), Material(doc, "Glass", "", "", (190, 215, 220))]
    doc.floor = Layers(doc, "Floor", [made[0], made[5]])
    doc.made = made
    return doc
