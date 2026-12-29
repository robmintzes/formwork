"""Offline contracts for the generated Pattern Studio modules, adapted from the source tests."""

from contextlib import contextmanager
import importlib
import inspect
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import types
import unittest
from unittest import mock

from formwork_engine.textutil import PLACEHOLDER, TEMPLATE_DIR, render
from tests.support import ironpython


NS = "bimxbert"
PACKAGE = NS + "_web"
MODULES = ("engine", "library", "storage", "pattern_file", "source_import", "guide_view")
TEMPLATES = TEMPLATE_DIR / "pattern_studio"
VALUES = {"ns": NS, "package": PACKAGE, "author_literal": '"BIMxBert"'}
PATTERN_DOCUMENT = {
    "format": "formwork-pattern-studio", "version": 1, "name": 'Caf\u00e9 Rail 6" \U0001f33f',
    "drawing": {"shapes": [{"type": "line", "a": {"x": 0, "y": 0}, "b": {"x": 1, "y": 1}}]},
}
LEGACY_FORMAT = ("rgpattern", "rgdt-pattern-studio")


def render_bundle(folder):
    for name in MODULES:
        template = (TEMPLATES / (name + ".py.tmpl")).read_text(encoding="ascii")
        source = render(template, {key: VALUES[key] for key in PLACEHOLDER.findall(template)})
        (folder / (NS + "_pattern_" + name + ".py")).write_text(source, encoding="ascii")
    web = folder / PACKAGE
    web.mkdir()
    (web / "__init__.py").touch()
    for name, values in (("compat", {}), ("log", {"ns": NS, "console_env": "BIMXBERT_TEST_LOG"})):
        template = (TEMPLATE_DIR / "web_host" / (name + ".py.tmpl")).read_text(encoding="ascii")
        (web / (name + ".py")).write_text(render(template, values), encoding="ascii")


def revit_stubs(on_ironpython):
    """Only the API surface these modules use; also run inside both IronPython hosts."""
    def module(name, **values):
        made = types.ModuleType(name)
        made.__dict__.update(values)
        sys.modules[name] = made
        return made

    class Item(object):
        def __init__(self, **values):
            self.__dict__.update(values)

    class Generic(object):
        def __init__(self, method):
            self.method = method

        def __getitem__(self, kind):
            return lambda *args: self.method(kind, *args)

    if on_ironpython:
        import System
        element_id = System.String
    else:
        module("clr", GetClrType=lambda value: value)
        module("System", Guid=str, Int32=int, String=str)
        module("System.Collections")
        module("System.Collections.Generic", List={float: list, str: list}, IList={str: list})
        element_id = str

    class UV(object):
        def __init__(self, u, v):
            self.U, self.V = u, v

        def AngleTo(self, other):
            cross = self.U * other.V - self.V * other.U
            dot = self.U * other.U + self.V * other.V
            return math.atan2(cross, dot) % (2 * math.pi)

    class FillGrid(object):
        def __init__(self):
            self.segments = []

        def GetSegments(self):
            return self.segments

        def SetSegments(self, values):
            self.segments = list(values)

    class FillPattern(object):
        IsSolidFill = False

        def __init__(self, name, target, orientation):
            self.Name, self.Target, self.HostOrientation = name, target, orientation
            self.grids = []

        def SetFillGrids(self, values):
            self.grids = list(values)

        def GetFillGrids(self):
            return self.grids

    class FillPatternElement(object):
        def __init__(self, id_, pattern):
            self.Id = Item(Value=id_)
            self.Name = pattern.Name
            self.pattern = pattern

        def GetFillPattern(self):
            return self.pattern

        def SetFillPattern(self, pattern):
            self.pattern = pattern

        @staticmethod
        def Create(doc, pattern):
            element = FillPatternElement(len(doc.elements) + 1, pattern)
            doc.elements.append(element)
            return element

    class Transaction(object):
        def __init__(self, doc, name):
            self.doc, self.started, self.ended = doc, False, False

        def Start(self):
            self.started = True
            self.doc.events.append("start")
            return "Started"

        def Commit(self):
            self.doc.events.append("commit")
            if isinstance(self.doc.status, Exception):
                raise self.doc.status
            self.ended = True
            return self.doc.status

        def RollBack(self):
            self.ended = True
            self.doc.events.append("rollback")

        def GetFailureHandlingOptions(self):
            return Item(SetForcedModalHandling=lambda modal: None)

        def SetFailureHandlingOptions(self, options):
            pass

        def HasStarted(self):
            return self.started

        def HasEnded(self):
            return self.ended

    class Schema(object):
        registered = {}

        @staticmethod
        def Lookup(guid):
            return Schema.registered.get(guid)

    class SchemaBuilder(object):
        def __init__(self, guid):
            self.guid, self.fields = guid, []

        def SetSchemaName(self, name):
            self.name = name

        def SetDocumentation(self, text):
            self.documentation = text

        def SetReadAccessLevel(self, access):
            self.read = access

        def SetWriteAccessLevel(self, access):
            self.write = access

        def SetVendorId(self, vendor):
            self.vendor = vendor

        def AddSimpleField(self, name, kind):
            self.fields.append((name, kind, "simple"))

        def AddArrayField(self, name, kind):
            self.fields.append((name, kind, "array"))

        def Finish(self):
            Schema.registered[self.guid] = self
            return self

    class Entity(object):
        def __init__(self, schema):
            self.schema, self.values, self.types = schema, {}, {}
            self.Set, self.Get = Generic(self._set), Generic(self._get)

        def _set(self, kind, name, value):
            self.values[name], self.types[name] = value, kind

        def _get(self, kind, name):
            assert self.types[name] == kind
            return self.values[name]

        def IsValid(self):
            return self.schema is not None

    class Carrier(object):
        def __init__(self):
            self.entities = {}

        def GetEntity(self, schema):
            return self.entities.get(schema.guid, Entity(None))

        def SetEntity(self, entity):
            self.entities[entity.schema.guid] = entity

    class PyRevitException(Exception):
        pass

    def collect(doc):
        return Item(OfClass=lambda cls: [element for element in doc.elements if isinstance(element, cls)])

    module("Autodesk")
    revit_api = module("Autodesk.Revit")
    db = module("Autodesk.Revit.DB", UV=UV, FillGrid=FillGrid, FillPattern=FillPattern,
                FillPatternElement=FillPatternElement, Transaction=Transaction,
                TransactionStatus=Item(Started="Started", Committed="Committed"), FilteredElementCollector=collect,
                FillPatternHostOrientation=Item(ToView="ToView", AsText="AsText", ToHost="ToHost"),
                FillPatternTarget=Item(Model="Model", Drafting="Drafting"), ElementId=element_id)
    revit_api.DB = db
    module("Autodesk.Revit.DB.ExtensibleStorage", Schema=Schema, SchemaBuilder=SchemaBuilder,
           Entity=Entity, AccessLevel=Item(Public="Public"))
    coreutils = module("pyrevit.coreutils", current_time=lambda: "01:02:03",
                       current_date=lambda: "2026-12-27", cleanup_filename=lambda name: name)
    doc = Item(elements=[], events=[], status="Committed")
    pyrevit = module("pyrevit", PyRevitException=PyRevitException, HOST_APP=None,
                     coreutils=coreutils, DB=db, revit=Item(doc=doc))
    # A .NET generic can't take the Python stand-in FillGrid class as its type.
    module("pyrevit.framework", List={FillGrid: list})
    return Item(db=db, doc=doc, Item=Item, Carrier=Carrier, pyrevit=pyrevit)


def load_modules(engine_stubs):
    return {name: importlib.import_module(NS + "_pattern_" + name)
            for name in MODULES if name != "engine" or engine_stubs}


@contextmanager
def generated_modules(folder):
    with mock.patch.dict(sys.modules), mock.patch.object(sys, "path", [str(folder)] + sys.path):
        stubs = revit_stubs(False)
        # Keep the real web logger, but contain any diagnostics in test scratch.
        logger = importlib.import_module(PACKAGE + ".log")
        logger.LOG_DIR = str(folder)
        logger.LOG_FILE = str(folder / "web.log")
        yield load_modules(True), stubs


def box(x0=0.0, y0=0.0, width=1.0, height=1.0):
    return [(11, -1.0, 0.0, x0, y0), (12, 1.0, 0.0, x0 + width, y0),
            (13, 0.0, 1.0, x0, y0), (14, 0.0, -1.0, x0, y0 + height)]


def point(x, y):
    return {"x": x, "y": y}


def arc(p1, p2, p3, **extra):
    return dict(p1=point(*p1), p2=point(*p2), p3=point(*p3), **extra)


class PatternStudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix="formwork-pattern-")
        cls.addClassCleanup(temp.cleanup)
        folder = Path(temp.name)
        render_bundle(folder)
        generated = generated_modules(folder)
        cls.modules, cls.stubs = generated.__enter__()
        cls.addClassCleanup(generated.__exit__, None, None, None)
        cls.folder = folder

    def test_templates_are_ascii_namespaced_and_licensed(self):
        firm = re.compile(r"Rockwell|\bRG\b|rgdt|rg_compat|rgpattern", re.IGNORECASE)
        for name in MODULES:
            with self.subTest(name=name):
                raw = (TEMPLATES / (name + ".py.tmpl")).read_text(encoding="ascii")
                self.assertTrue(raw.startswith("# -*- coding: utf-8 -*-\n# SPDX-License-Identifier: GPL-3.0-only\n"))
                if name == "pattern_file":
                    # Legacy identifiers are confined to one named constant.
                    raw = raw.replace("LEGACY_FORMAT = " + repr(LEGACY_FORMAT).replace("'", '"'), "")
                self.assertIsNone(firm.search(raw))
                self.assertEqual(self.modules[name].__author__, "BIMxBert")
        self.assertIn("SPDX-License-Identifier: GPL-3.0-only",
                      (TEMPLATES / "LICENSE.md").read_text(encoding="ascii")[:400])

    def test_data_modules_import_without_revit(self):
        missing = dict.fromkeys(("pyrevit", "Autodesk", "clr", "System"))
        fresh = {NS + "_pattern_" + name: sys.modules.pop(NS + "_pattern_" + name)
                 for name in MODULES if name != "engine"}
        try:
            with mock.patch.dict(sys.modules, missing):
                self.assertEqual(set(load_modules(False)), set(MODULES) - {"engine"})
        finally:
            sys.modules.update(fresh)

    def test_dry_run_reports_only_the_corrected_lines_in_radians(self):
        engine = self.modules["engine"]
        domain = ((0.0, 0.0), (1.0, 1.0))
        straight = [((0.0, 0.5), (1.0, 0.5)), ((0.25, 0.0), (0.25, 1.0)), ((0.0, 0.0), (1.0, 1.0))]
        self.assertEqual(engine.dry_run_angle_corrections(straight, domain), [])
        lines = straight[:1] + [((0.0, 0.0), (1.0, 0.43))] + straight[1:]
        pairs = engine.dry_run_angle_corrections_by_line(lines, domain)
        self.assertEqual([index for index, _ in pairs], [1])
        self.assertGreater(pairs[0][1], 0)
        self.assertLess(pairs[0][1], math.radians(5))
        self.assertEqual(engine.dry_run_angle_corrections(lines, domain), [pairs[0][1]])
        self.assertEqual(engine.get_angle_corrections(), [])

    def test_cell_too_small_has_a_domain_error_not_division_by_zero(self):
        engine = self.modules["engine"]
        for width, height in ((0, 1), (1, 0), (0.001 / 304.8, 1 / 304.8)):
            with self.subTest(width=width, height=height):
                with self.assertRaisesRegex(self.stubs.pyrevit.PyRevitException, "zero domain"):
                    engine.dry_run_angle_corrections([], ((0, 0), (width, height)))

    def test_create_and_update_preserve_raw_grid_values_and_orientation(self):
        engine, library = self.modules["engine"], self.modules["library"]
        data = {"angle": 1.0, "origin": {"u": 1e-6, "v": -2e-6}, "shift": 0.1, "offset": 0.2,
                "dashes": [0.0, -0.25, 0.125], "segments": [0.0, 0.25, 0.125, 0.0]}
        grid = library.dict_to_fill_grid(data)
        domain = ((0.0, 0.0), (1.0, 1.0))
        with mock.patch.object(self.stubs.pyrevit.revit, "doc", self.stubs.Item(elements=[], events=[], status="Committed")):
            made = engine.make_pattern("Brick", [], domain, fillgrids=[grid], model_pattern=False,
                                       host_orientation="AsText")
            same = engine.make_pattern("Brick", [], domain, fillgrids=[grid], model_pattern=False,
                                       host_orientation="ToView")
            self.assertIs(made, same)
            self.assertEqual(library.pattern_grids(same), [data])
            self.assertEqual(same.GetFillPattern().HostOrientation, "ToView")
            self.assertEqual(same.GetFillPattern().Target, "Drafting")
            path = self.folder / "raw-grid.pat"
            engine.export_pattern(str(self.folder), "Brick", [], domain, fillgrids=[grid],
                                  model_pattern=False, pat_file_path=str(path))
            row = [float(value) for value in path.read_text(encoding="utf-8").splitlines()[-1].split(",")]
            self.assertAlmostEqual(row[1], 12e-6)
            self.assertAlmostEqual(row[2], -24e-6)

    def test_rolled_back_or_failed_commit_is_not_reported_as_success(self):
        engine = self.modules["engine"]
        for status, error, events in (
                ("RolledBack", "did not keep", ["start", "commit"]),
                (RuntimeError("refused"), "refused", ["start", "commit", "rollback"])):
            with self.subTest(status=status):
                doc = self.stubs.Item(elements=[], events=[], status=status)
                with mock.patch.object(self.stubs.pyrevit.revit, "doc", doc):
                    with self.assertRaisesRegex(Exception, error):
                        engine.make_pattern("Brick", [((0, 0), (1, 0))], ((0, 0), (1, 1)))
                self.assertEqual(doc.events, events)

    def test_library_converts_dashes_without_changing_period(self):
        library = self.modules["library"]
        for raw, dashes in (
                ([0.5, 0.25, 0.1, 0.15], [0.5, -0.25, 0.1, -0.15]),
                ([0, 0.25, 0.125, 0], [0, -0.25, 0.125]),
                ([0.3125, 0.0625, 0, 0.0625], [0.3125, -0.0625, 0, -0.0625])):
            self.assertEqual(library.revit_segments_to_dashes(raw), dashes)
        for dashes, dot, segments, lead in (
                ([0.5, -0.25], 0.01, [0.5, 0.25], 0),
                ([-0.25, 0.125], 0.01, [0.125, 0.25], 0.25),
                ([0.5, -0.25, 0.1], 0.01, [0.6, 0.25], -0.1),
                ([0, -0.1, -0.05], 0.002, [0.002, 0.148], 0),
                ([0, -0.25], 1.0 / 128.0, [1.0 / 128.0, 0.25 - 1.0 / 128.0], 0),
                ([-0.1, 0.5, -0.25, 0], 0.01, [0.01, 0.09, 0.5, 0.25], 0),
                ([0.5, 0, 0.25], 0.01, [], 0), ([], 0.01, [], 0)):
            with self.subTest(dashes=dashes, dot=dot):
                actual, shift = library.dashes_to_revit_segments(dashes, dot)
                self.assertEqual(len(actual), len(segments))
                for value, expected in zip(actual, segments):
                    self.assertAlmostEqual(value, expected)
                self.assertAlmostEqual(shift, lead)
                if segments:
                    self.assertAlmostEqual(sum(actual), sum(map(abs, dashes)))
        self.assertEqual(library.dashes_to_revit_segments([0, -0.25]), ([0, 0.25], 0))

    def test_library_moves_a_pat_grids_origin_along_its_angle(self):
        library = self.modules["library"]
        grid = library.dict_to_fill_grid({"angle": math.pi / 2, "origin": {"u": 1.0, "v": 2.0},
                                         "shift": 0, "offset": 0.2, "dashes": [-0.25, 0.125]})
        self.assertEqual(grid.GetSegments(), [0.125, 0.25])
        self.assertAlmostEqual(grid.Origin.U, 1.0)
        self.assertAlmostEqual(grid.Origin.V, 2.25)

    def test_fingerprint_and_usage_wording(self):
        library = self.modules["library"]
        grid = {"angle": 0.5, "origin": {"u": -0.0, "v": 0.0}, "shift": 0.1,
                "offset": 0.2, "dashes": [0.1, -0.1]}
        fingerprint = library.grids_fingerprint([grid])
        self.assertEqual(fingerprint, library.grids_fingerprint([dict(grid, offset=0.2 + 1e-12)]))
        self.assertNotEqual(fingerprint, library.grids_fingerprint([dict(grid, offset=0.2001)]))
        sentence = library.usage_sentence
        self.assertEqual(sentence("Brick", {"region_types": 3, "materials": 1, "template_overrides": 2}),
                         "Updating 'Brick' changes 3 filled region types, 1 material, and 2 view-template "
                         "filter overrides that use it. Overrides in individual views and color schemes aren't counted.")
        self.assertIn("1 material that uses it", sentence("Brick", {"materials": 1}))
        self.assertIn("materials that use it", sentence("Brick", {"materials": 2}))
        self.assertIn("nothing this tool can count uses it", sentence("Brick", {}))

    def test_library_lists_patterns_and_counts_only_documented_uses(self):
        library, db, make = self.modules["library"], self.stubs.db, self.stubs.Item
        model = db.FillPatternElement(9000000001, db.FillPattern("Zigzag", "Model", "ToHost"))
        drafting = db.FillPatternElement(8, db.FillPattern("brick", "Drafting", "ToView"))
        solid = db.FillPatternElement(9, db.FillPattern("Solid", "Drafting", "ToView"))
        solid.pattern.IsSolidFill = True
        region_type = type("FilledRegionType", (make,), {})
        material = type("Material", (make,), {})
        view = type("View", (make,), {})
        unused = make(IntegerValue=-1)
        overrides = make(SurfaceForegroundPatternId=model.Id, SurfaceBackgroundPatternId=unused,
                         CutForegroundPatternId=unused, CutBackgroundPatternId=unused)
        doc = make(elements=[
            model, drafting, solid,
            region_type(ForegroundPatternId=make(IntegerValue=8), BackgroundPatternId=model.Id),
            material(SurfaceForegroundPatternId=unused, SurfaceBackgroundPatternId=model.Id,
                     CutForegroundPatternId=model.Id, CutBackgroundPatternId=unused),
            view(IsTemplate=True, GetFilters=lambda: [1, 2], GetFilterOverrides=lambda key: overrides),
            view(IsTemplate=False, GetFilters=lambda: [1], GetFilterOverrides=lambda key: overrides),
        ])
        with mock.patch.multiple(db, create=True, FilledRegionType=region_type, Material=material, View=view):
            self.assertEqual(library.list_patterns(doc, lambda element: element is model),
                             [{"id": 8, "name": "brick", "target": "drafting", "has_studio_drawing": False},
                              {"id": 9000000001, "name": "Zigzag", "target": "model", "has_studio_drawing": True}])
            self.assertEqual(library.usage_counts(doc, model.Id),
                             {"region_types": 1, "materials": 1, "template_overrides": 2})
        self.assertEqual(library.orientation_name("FillPatternHostOrientation.ToView"), "ToView")
        self.assertEqual(library.orientation_value("AsText"), "AsText")
        self.assertEqual(library.orientation_value(None), "ToHost")

    def test_a_pattern_is_updated_by_element_in_the_document_given(self):
        # Revit ignores case in names, so "brick" must update "Brick" and not try to create it.
        engine, stubs = self.modules["engine"], self.stubs
        other = types.SimpleNamespace(elements=[], events=[], status="Committed")
        given = types.SimpleNamespace(elements=[], events=[], status="Committed")
        lines, domain = [((0.0, 0.5), (1.0, 0.5))], ((0.0, 0.0), (1.0, 1.0))
        with mock.patch.object(sys.modules["pyrevit"].revit, "doc", other), mock.patch.object(engine.revit, "doc", other):
            first = engine.make_pattern("Brick", lines, domain, doc=given, existing=None)
            again = engine.make_pattern("brick", lines, domain, doc=given, existing=first)
        self.assertIs(again, first)
        self.assertEqual((len(given.elements), len(other.elements), other.events), (1, 0, []))
        self.assertEqual(first.GetFillPattern().Name, "brick")

    def test_a_gap_of_nothing_is_not_written_as_a_dot(self):
        engine = self.modules["engine"]
        pattern = engine._RevitPattern(engine._PatternDomain(0, 0, 1, 1, True, False), "Hex", scale=12.0)
        pattern._pattern_grids = [types.SimpleNamespace(angle=0.0, origin=engine._PatternPoint(0, 0), shift=0.0, offset=1.0,
                                                        segments=[0.0, 0.25, 0.125, 0.0])]
        row = pattern.get_pat_data().strip().split("\n")[-1]
        self.assertEqual([float(value) for value in row.split(",")][5:], [0.0, -3.0, 1.5])

    def test_storage_schemas_are_distinct_public_and_reused(self):
        storage = self.modules["storage"]
        guide, drawing = storage.guide_view_schema(), storage.drawing_schema()
        self.assertIs(guide, storage.guide_view_schema())
        self.assertIs(drawing, storage.drawing_schema())
        self.assertEqual((guide.guid, drawing.guid), ("33eb0454-1dd5-450d-82c5-1b7bc27395aa",
                                                     "d884dd9e-b5fb-408a-885d-84075391ca84"))
        self.assertEqual((guide.name, drawing.name), ("FormworkPatternStudioGuideView", "FormworkPatternStudioDrawing"))
        for schema in (guide, drawing):
            self.assertEqual((schema.read, schema.write, schema.vendor), ("Public", "Public", "FMWK"))
        self.assertEqual(guide.fields, [("Tool", str, "simple"), ("PatternName", str, "simple"),
                                        ("Target", str, "simple"), ("Version", int, "simple"),
                                        ("DrawnIds", str, "array"), ("PlaneIds", str, "array")])
        self.assertEqual(drawing.fields, [("Tool", str, "simple"), ("Version", int, "simple"),
                                          ("Drawing", str, "simple"), ("Fingerprint", str, "simple")])

    def test_storage_round_trips_marks_and_drawings_and_ignores_other_tools(self):
        storage = self.modules["storage"]
        guide, drawing = storage.guide_view_schema(), storage.drawing_schema()
        view, element = self.stubs.Carrier(), self.stubs.Carrier()
        self.assertIsNone(storage.read_guide_mark(guide, view))
        self.assertIsNone(storage.read_drawing(drawing, element))
        storage.write_guide_mark(guide, view, "Brick", "drafting", iter(["1", "2"]), iter(["7"]))
        storage.write_drawing(drawing, element, '{"shapes":[]}', "fingerprint")
        self.assertEqual(storage.read_guide_mark(guide, view),
                         {"pattern_name": "Brick", "target": "drafting", "version": 1, "drawn_ids": ["1", "2"], "plane_ids": ["7"]})
        self.assertEqual(storage.read_drawing(drawing, element),
                         {"drawing": '{"shapes":[]}', "fingerprint": "fingerprint", "version": 1})
        self.assertIsNone(storage.read_guide_mark(guide, element))
        self.assertIsNone(storage.read_drawing(drawing, view))
        view.GetEntity(guide).values["Tool"] = "Another tool"
        self.assertIsNone(storage.read_guide_mark(guide, view))

    def test_pattern_file_writes_ascii_and_accepts_legacy_on_read(self):
        files = self.modules["pattern_file"]
        with tempfile.TemporaryDirectory(dir=self.folder) as temp:
            path = Path(temp) / "Rail.FWPATTERN"
            self.assertEqual(files.save_document(PATTERN_DOCUMENT, lambda default: str(path), "Rail"),
                             {"path": str(path)})
            raw = path.read_bytes().decode("ascii")
            self.assertIn(r'Caf\u00e9 Rail 6\" \ud83c\udf3f', raw)
            self.assertEqual(files.load_document(path), PATTERN_DOCUMENT)
            old_path = path.with_name("Legacy." + LEGACY_FORMAT[0])
            legacy = dict(PATTERN_DOCUMENT, format=LEGACY_FORMAT[1])
            old_path.write_text(files.dumps_document(legacy), encoding="ascii")
            self.assertEqual(files.load_document(old_path), legacy)
            with self.assertRaisesRegex(ValueError, "Choose a Pattern Studio file"):
                files.load_document(path.with_suffix(".txt"))
            path.write_text("{}", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "supported Pattern Studio drawing"):
                files.load_document(path)
            self.assertEqual(files.save_document(legacy, lambda default: str(old_path), "Rail"),
                             {"path": str(old_path.with_suffix(".fwpattern"))})
            self.assertEqual(files.load_document(old_path.with_suffix(".fwpattern")), PATTERN_DOCUMENT)
            self.assertEqual(files.load_document(old_path), legacy)

    def test_save_dialog_cancel_extension_and_overwrite(self):
        files = self.modules["pattern_file"]
        with tempfile.TemporaryDirectory(dir=self.folder) as temp:
            seen = []
            self.assertEqual(files.save_document(PATTERN_DOCUMENT, seen.append, "Herringbone 2.5"),
                             {"path": None, "message": files.CANCELED_MESSAGE})
            self.assertEqual(seen, ["Herringbone 2.5.fwpattern"])
            self.assertEqual(list(Path(temp).iterdir()), [])
            name = Path(temp) / "Herringbone 2.5"
            path = Path(str(name) + ".fwpattern")
            self.assertEqual(files.save_document(PATTERN_DOCUMENT, lambda default: str(name), "Other"),
                             {"path": str(path)})
            path.write_text("old", encoding="ascii")
            blocked = files.save_document(PATTERN_DOCUMENT, lambda default: str(name), "Other")
            self.assertIsNone(blocked["path"])
            self.assertIn("already exists", blocked["message"])
            self.assertEqual(path.read_text(encoding="ascii"), "old")
            self.assertEqual(files.save_document(PATTERN_DOCUMENT, lambda default: str(path), "Other"),
                             {"path": str(path)})
            self.assertEqual(files.load_document(path), PATTERN_DOCUMENT)

    def test_save_refuses_invalid_documents_before_opening_the_dialog(self):
        files = self.modules["pattern_file"]
        for bad, error in (
                (None, files.NOT_A_FILE), ([], files.NOT_A_FILE),
                (dict(PATTERN_DOCUMENT, format="other"), files.NOT_A_FILE),
                (dict(PATTERN_DOCUMENT, version=2), files.NOT_A_FILE),
                (dict(PATTERN_DOCUMENT, version=True), files.NOT_A_FILE),
                (dict(PATTERN_DOCUMENT, drawing={"shapes": []}), files.NO_DRAWING),
                (dict(PATTERN_DOCUMENT, drawing=None), files.NO_DRAWING)):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(ValueError, re.escape(error)):
                    files.save_document(bad, lambda default: self.fail("opened save dialog"), "Rail")

    def test_guide_scale_and_template_controls(self):
        guide = self.modules["guide_view"]
        for target, scale, controls, length, change, remove in (
                ("model", 8, True, 1.0, False, False),
                ("drafting", 1, True, 1.0, False, False),
                ("drafting", 8, False, 8.0, True, False),
                ("drafting", 8, True, 8.0, True, True)):
            self.assertEqual(guide.view_length_multiplier(target, scale), length)
            self.assertEqual(guide.scale_plan(target, scale, controls),
                             {"set_scale": change, "remove_template": remove})
        with self.assertRaisesRegex(ValueError, "Unknown pattern target"):
            guide.view_length_multiplier("detail", 1)
        self.assertTrue(guide.template_controls([-1005151, 7], [7], [-1005151]))
        self.assertFalse(guide.template_controls([-1005151, 7], [-1005151], [-1005151]))
        self.assertFalse(guide.template_controls([7], [], [-1005151]))
        self.assertIn("1:8", guide.true_size_error(8))

    def test_guide_fits_valid_planes_without_touching_extras_on_refresh(self):
        guide = self.modules["guide_view"]
        planes = box(0.25, -0.5)
        self.assertEqual(guide.classify_planes(reversed(planes)),
                         {"left": 11, "right": 12, "bottom": 13, "top": 14,
                          "x_left": 0.25, "x_right": 1.25, "y_bottom": -0.5, "y_top": 0.5})
        self.assertEqual(guide.classify_planes(box(width=-1, height=-1))["left"], 12)
        self.assertIsNotNone(guide.classify_planes(planes[:3] + [(14, 1e-6, -1, 0.25, 0.5)]))
        extra = planes + [(15, 1, 0, 0.75, -0.5)]
        keys = [11, 12, 13, 14]
        for unusable in ([], planes[:3], extra, planes[:3] + [(14, 1, 0, 0, 0)],
                         planes[:3] + [(14, 0.02, -1, 0.25, 0.5)],
                         planes[:3] + [(14, 0, 0, 0.25, 0.5)], box(width=0), box(height=0)):
            with self.subTest(unusable=unusable):
                self.assertIsNone(guide.classify_planes(unusable))
                self.assertEqual(guide.fit_plan(unusable, keys, False),
                                 {"action": "remove", "box": None, "warning": guide.PLANES_WARNING})
                self.assertEqual(guide.fit_plan(unusable, [], True),
                                 {"action": "keep", "box": None, "warning": guide.REFRESH_PLANES_WARNING})
        for selection, refresh in ((planes, False), (planes, True), (extra, True)):
            plan = guide.fit_plan(selection, keys, refresh)
            self.assertEqual((plan["action"], plan["warning"]), ("fit", None))
            self.assertEqual(guide.plane_moves(plan["box"], 0.5, 0.25, 8.0), (3.0, 1.0))

    def test_guide_region_is_three_whole_cells_with_clearance(self):
        guide = self.modules["guide_view"]
        self.assertEqual(guide.region_rectangle(0, 0, 1, 1), (2, -1, 5, 2))
        self.assertEqual(guide.region_rectangle(0, 0, 1, 1, origin=(0.25, 0.5)),
                         (2.25, -0.5, 5.25, 2.5))
        self.assertAlmostEqual(guide.region_rectangle(1e-15, 0, 0.1, 0.1)[0], 0.2)
        for y, expected in ((1.5, 1.0), (-0.5, -1.0)):
            self.assertEqual(guide.region_rectangle(0, y, 1, 1)[1], expected)
        for x, y, w, h in ((0, 0, 0.5 / 12, 0.5 / 12), (-3.7, 12.25, 0.125, 0.3),
                           (5, -2, 1.0 / 3, 0.75), (0.0417, 0.0833, 0.0417, 0.0833),
                           (100, 100, 7, 2)):
            with self.subTest(x=x, y=y, w=w, h=h):
                left, bottom, right, top = guide.region_rectangle(x, y, w, h)
                self.assertAlmostEqual(right - left, 3 * w)
                self.assertAlmostEqual(top - bottom, 3 * h)
                self.assertAlmostEqual(left / w, round(left / w))
                self.assertAlmostEqual(bottom / h, round(bottom / h))
                self.assertGreaterEqual(left, x + 2 * w - 1e-9)
                self.assertLessEqual(abs((bottom + top) / 2 - (y + h / 2)), h / 2 + 1e-9)
        self.assertTrue(guide.region_too_small(0.00256 / 3, 0.5, 0.00256))
        self.assertTrue(guide.region_too_small(0.5, 0.002 / 12, 0.00256))
        self.assertFalse(guide.region_too_small(0.5 / 12, 0.5 / 12, 0.00256))

    def test_guide_places_segments_and_curves_and_counts_unusable_shapes(self):
        guide = self.modules["guide_view"]
        segments = [((0, 0), (1, 0.5)), ((0, 0), (0.0001, 0)), ((0, 0), (0, 0.0005))]
        self.assertEqual(guide.place_segments(segments, 2, 3, 2, 0.001),
                         ([((2, 3), (4, 4))], 2))
        shapes = [{"kind": "line", "a": point(0, 0), "b": point(12, 6)},
                  arc((0, 0), (24, 0), (12, 12), kind="arc"),
                  {"kind": "circle", "center": point(6, 6), "radius": 3}]
        bad = [{"kind": "line", "a": point(0, 0), "b": point(0, 0)},
               arc((0, 0), (4, 0), (2, 0), kind="arc"),
               arc((0, 0), (0.01, 0), (0.005, 0.004), kind="arc"),
               {"kind": "circle", "center": point(1, 1), "radius": 0.0001},
               {"kind": "unknown"}]
        self.assertEqual(guide.place_shapes(shapes + bad, "in", 2, 3, 1, 0.00256),
                         ([("line", (2, 3), (3, 3.5)), ("arc", (2, 3), (4, 3), (3, 4)),
                           ("circle", (2.5, 3.5), 0.25)], len(bad)))
        metric = [{"kind": "line", "a": point(0, 0), "b": point(304.8, 0)}]
        self.assertEqual(guide.place_shapes(metric, "mm", 0, 0, 2, 0.001), ([("line", (0, 0), (2, 0))], 0))
        flat = [arc((0, 0), (12, 0), (6, 0.0001), kind="arc")]
        self.assertEqual(guide.place_shapes(flat, "in", 0, 0, 1, 0.001), ([("line", (0, 0), (1, 0))], 0))

    def test_guide_refreshes_its_own_drafting_view_and_preserves_other_names(self):
        guide = self.modules["guide_view"]
        mark = {"pattern_name": " brICK ", "target": "drafting"}
        hand = {"key": 1, "name": "  BRICK  ", "drafting": True, "mark": None}
        renamed = dict(hand, key=2, name="Renamed", mark=mark)
        named = dict(renamed, key=3, name="Brick")
        another = dict(renamed, key=4, name="Newer")
        other_target = dict(renamed, key=5, name="Brick (2)", mark=dict(mark, target="model"))
        non_drafting = dict(renamed, key=6, name="Plan", drafting=False)
        choose = guide.choose_guide_view
        self.assertEqual(choose("Brick", "drafting", [])["name"], "Brick")
        self.assertEqual(choose("Brick", "drafting", [hand, renamed, named])["key"], 3)
        self.assertEqual(choose("Brick", "drafting", [hand, another, renamed])["key"], 2)
        self.assertEqual(choose("Brick", "model", [hand, renamed, other_target])["key"], 5)
        choice = choose("Brick", "drafting", [hand, renamed, other_target, non_drafting], exclude_key=2)
        self.assertEqual((choice["action"], choice["name"], choice["collision"]), ("create", "Brick (3)", "hand-made"))
        suffixed = dict(renamed, key=7, name=choice["name"])
        self.assertEqual(choose("Brick", "drafting", [hand, suffixed])["key"], 7)
        self.assertIn("A hand-made view", guide.naming_note(choice))
        studio_collision = choose("Brick", "model", [named])
        self.assertIn("guide for the drafting pattern", guide.naming_note(studio_collision))
        taken = [hand] + [dict(hand, name="Brick ({})".format(i)) for i in range(2, guide.NAME_WALK_LIMIT + 1)]
        with self.assertRaisesRegex(RuntimeError, "No free view name"):
            choose("Brick", "drafting", taken)

    def test_guide_result_text_and_region_type_name(self):
        guide = self.modules["guide_view"]
        self.assertEqual(guide.format_cell(12, 6, "in"), '12" x 6"')
        self.assertEqual(guide.format_cell(304.8, 152.4, "mm"), "304.8 x 152.4 mm")
        for old in (None, "drafting"):
            self.assertEqual(guide.region_type_plan("Brick", "drafting", old), ("Brick", None))
        name, note = guide.region_type_plan("Brick", "drafting", "model")
        self.assertEqual(name, "Brick (drafting)")
        self.assertIn("already shows a model pattern", note)
        self.assertIn("dimensions updated", guide.guide_summary("Brick", '12" x 6"', True, 3, 0))
        self.assertIn("drawn without reference planes", guide.guide_summary("Brick", "12 x 6 mm", False, 3, 0))
        note = guide.guide_summary("Brick", "12 x 6 mm", False, 3, 2, planes_kept=True, replaced=1)
        self.assertIn("reference planes left as they were", note)
        self.assertIn("3 lines drawn (2 too short to draw), replacing the 1 line picked from this view", note)
        self.assertEqual(guide.refresh_note("Brick"), "Refreshed the existing guide view 'Brick'.")
        self.assertEqual(guide.guide_failure_message(RuntimeError("view failed."), "Created", "Created"),
                         "The pattern and filled region type were created; the guide view was not: view failed.")

    def test_import_cell_precedence_overlap_and_zero_width(self):
        source = self.modules["source_import"]
        selected = box(0, 0, 2, 2)
        view = box(-1, -1, 4, 4)
        keys = [11, 12, 13, 14]
        for picked, available, guide, extent, expected in (
                (selected, view, False, (0, 0, 1, 1), "selected-planes"),
                ([], view, False, (0, 0, 1, 1), "view-planes"),
                ([], view + [(15, 1, 0, 0, 0)], True, (0, 0, 1, 1), "view-planes"),
                ([], view + [(15, 1, 0, 0, 0)], False, (0, 0, 1, 1), "bounds"),
                (selected, view, False, (0, 0, 1, 0), "selected-planes"),
                (selected, view, False, (3, 0, 4, 0), "bounds"),
                (selected, view, False, (2, 0, 4, 1), "bounds"),
                (selected, view, False, (3, 0, 4, 1), "bounds"),
                (selected[:3], view, False, (0, 0, 1, 1), "bounds"),
                (box(width=0), view, False, (-1, 0, 1, 1), "bounds"),
                ([], [], False, (0, 0, 1, 1), "bounds")):
            with self.subTest(picked=picked, available=available, extent=extent):
                result = source.choose_cell(picked, available, keys, guide, "Example", extent)
                self.assertEqual(result["source"], expected)
                self.assertEqual(result["box"] is None, expected == "bounds")
        self.assertIn("Example", source.choose_cell([], [], [], False, "Example", (0, 0, 1, 1))["note"])

    def test_import_bounds_transforms_and_complementary_arcs(self):
        source = self.modules["source_import"]
        upper = arc((-1, 0), (1, 0), (0, 1), type="arc", id="upper")
        lower = arc((-1, 0), (1, 0), (0, -1), type="arc", id="lower")
        circle = {"type": "circle", "id": "upper", "center": point(0, 0), "radius": 1}
        self.assertEqual(source.join_half_arcs([upper, lower]), [circle])
        self.assertEqual(source.join_half_arcs([upper, dict(lower, p1=lower["p2"], p2=lower["p1"])]), [circle])
        self.assertEqual(source.join_half_arcs([upper, upper]), [upper, upper])
        self.assertEqual(source.join_half_arcs([upper, dict(lower, p3=point(0, -2))]),
                         [upper, dict(lower, p3=point(0, -2))])
        self.assertEqual(source.arc_center_radius(upper), (0, 0, 1))
        quarter = arc((0, 1), (1, 0), (math.sqrt(0.5), math.sqrt(0.5)), type="arc")
        for shape, expected in (
                (upper, (-1, 0, 1, 1)), (circle, (-1, -1, 1, 1)),
                (quarter, (0, 0, 1, 1)), ({"type": "line", "a": point(1, 2), "b": point(3, -1)}, (1, -1, 3, 2)),
                ({"type": "spline", "points": [point(0, 0), point(2, -1), point(3, 1)]}, (0, -1, 3, 1))):
            for actual, want in zip(source.shape_bounds(shape), expected):
                self.assertAlmostEqual(actual, want)
        changed = source.scale_shape(source.translate_shape(circle, 1, -2), 3)
        self.assertEqual(changed, dict(circle, center=point(3, -6), radius=3))
        self.assertEqual(circle["center"], point(0, 0))

    def test_import_types_curves_and_simplifies_sampled_linework(self):
        source = self.modules["source_import"]
        samples = [(math.cos(i * math.pi / 64), math.sin(i * math.pi / 64)) for i in range(128)]
        circle = {"kind": "Arc", "bound": False, "center": (0, 0), "radius": 1}
        curve = {"kind": "Arc", "bound": True, "start": (1, 0), "end": (-1, 0), "mid": (0, 1),
                 "samples": samples[:65]}
        for facts, kind, closed in (
                ({"kind": "Line", "a": (0, 0), "b": (1, 1)}, "line", None),
                (circle, "circle", None), (dict(circle, bound=True, start=(1, 0), end=(1, 0)), "circle", None),
                (curve, "arc", None), (dict(curve, parallel=0.7), "polyline", False),
                ({"kind": "Ellipse", "bound": False, "samples": samples}, "polyline", True),
                ({"kind": "NurbSpline", "bound": True, "samples": samples[:40]}, "polyline", False),
                ({"kind": "HermiteSpline", "control_points": samples[:4], "periodic": True}, "spline", True),
                ({"kind": "Other", "tessellated": samples[:4]}, "polyline", False)):
            with self.subTest(facts=facts["kind"], kind=kind):
                shape = source.shape_from_facts(facts, "import-1")
                self.assertEqual((shape["id"], shape["type"], shape.get("closed")), ("import-1", kind, closed))
        for facts in ({"kind": "Line", "a": (0, 0), "b": (1e-7, 0)},
                      dict(circle, radius=1e-7), {"kind": "Other", "tessellated": [(0, 0)]}):
            self.assertIsNone(source.shape_from_facts(facts, "tiny"))
        straight = [(i / 8, 0) for i in range(16)]
        self.assertEqual(source.fit_samples(straight, False, 1e-6), [straight[0], straight[-1]])
        for closed in (False, True):
            fitted = source.fit_samples(samples, closed, 0.003)
            self.assertLess(len(fitted), len(samples))
            self.assertEqual(samples[0], fitted[0])
            if closed:
                self.assertNotEqual(fitted[0], fitted[-1])
            else:
                self.assertEqual(fitted[-1], samples[-1])
            edges = list(zip(fitted, fitted[1:] + (fitted[:1] if closed else [])))
            for sample in samples:
                self.assertLessEqual(min(source._segment_distance(sample, *edge) for edge in edges), 0.003)

    def test_import_normalizes_to_cell_origin_and_keeps_a_guide_link_only_for_a_box(self):
        source = self.modules["source_import"]
        mark = {"pattern_name": "Brick", "target": "drafting", "pattern_id": 5, "has_drawing": True}
        facts = [{"kind": "Line", "a": (2, 3), "b": (3, 3)}]
        kwargs = {"dimension_keys": [], "is_marked_guide": True, "guide_mark": mark,
                  "view_info": {"name": "Guide"}, "skipped": {"TextNote": 1}, "off_plane": True}
        result = source.build_source(facts, [], box(2, 3), **kwargs)
        self.assertEqual(result["guide"], mark)
        self.assertEqual(result["cell"], {"width": 12.0, "height": 12.0})
        self.assertEqual(result["planes"], {"x": [0.0, 12.0], "y": [0.0, 12.0]})
        self.assertEqual(result["shapes"], [{"id": "import-1", "type": "line", "a": point(0, 0), "b": point(12, 0)}])
        self.assertEqual(result["counts"]["line"], 1)
        self.assertEqual(result["skipped"], {"TextNote": 1})
        self.assertTrue(result["off_plane"])
        self.assertEqual(json.loads(json.dumps(result)), result)
        fallback = source.build_source(facts, [], [], **kwargs)
        self.assertEqual(fallback["cell"], {"width": 12.0, "height": 0.25})
        self.assertIsNone(fallback["guide"])
        self.assertIsNone(fallback["planes"])
        self.assertIsNone(source.build_source([], [], [], **kwargs))
        arcs = [{"kind": "Arc", "bound": True, "start": (-1, 0), "end": (1, 0), "mid": (0, y)} for y in (1, -1)]
        circle = source.build_source(arcs, [], [], **kwargs)
        self.assertEqual(circle["counts"]["circle"], 1)
        self.assertEqual(circle["counts"]["arc"], 0)
        self.assertEqual(circle["cell"], {"width": 24.0, "height": 24.0})


def runtime_battery(modules, make, folder, document):
    """The same cases run in CPython and each pyRevit IronPython engine."""
    engine, library = modules["engine"], modules["library"]
    guide, source = modules["guide_view"], modules["source_import"]
    storage, files = modules["storage"], modules["pattern_file"]
    data = {"angle": 0.5, "origin": {"u": 1e-6, "v": 0.25}, "shift": 0.125, "offset": 0.25,
            "dashes": [0, -0.25, 0.125], "segments": [0, 0.25, 0.125, 0]}
    raw = library.dict_to_fill_grid(data)
    domain = ((0, 0), (1, 1))
    lines = [((0, 0.5), (1, 0.5)), ((0, 0), (1, 0.43)), ((0.5, 0), (0.5, 1))]
    created = engine.make_pattern("Cell", [], domain, fillgrids=[raw], host_orientation="ToView")
    path = os.path.join(folder, "Cell.pat")
    engine.export_pattern(folder, "Cell", lines, domain, pat_file_path=path)
    with open(path) as stream:
        pat = stream.read().splitlines()
    pat_rows = [[float(value) for value in row.split(",")] for row in pat if not row.startswith((";", "*"))]

    guide_schema, drawing_schema = storage.guide_view_schema(), storage.drawing_schema()
    view, element = make(), make()
    storage.write_guide_mark(guide_schema, view, "Cell", "model", ["1", "2"])
    storage.write_drawing(drawing_schema, element, '{"shapes":[]}', "fingerprint")
    guide_mark = storage.read_guide_mark(guide_schema, view)
    drawing = storage.read_drawing(drawing_schema, element)
    source_view = source.build_source([{"kind": "Line", "a": (2, 3), "b": (3, 3)}], [], box(2, 3),
                                      [], True, guide_mark, {"name": "Guide"}, {}, False)
    path = os.path.join(folder, "Cell." + files.EXTENSION)
    files.save_document(document, lambda default: path, "Cell")
    with open(path) as stream:
        exchange = stream.read()
    assert files.load_document(path) == document
    return {
        "angles": [[index, round(value, 10)]
                   for index, value in engine.dry_run_angle_corrections_by_line(lines, domain)],
        "pat_rows": [[round(value, 10) + 0.0 for value in row] for row in pat_rows],
        "raw": library.pattern_grids(created),
        "orientation": created.GetFillPattern().HostOrientation,
        "fingerprint": library.grids_fingerprint([data]),
        "dashes": [library.dashes_to_revit_segments(dashes, dot) for dashes, dot in
                   (([0.5, -0.25], 0), ([-0.25, 0.125], 0), ([0, -0.25], 0.015625),
                    ([0.5, -0.25, 0.125], 0.01), ([0, -0.25], 0), ([0.5, 0, 0.25], 0))],
        "usage": library.usage_sentence("Brick", {"region_types": 3, "materials": 1}),
        "guide": guide.region_rectangle(0, 1.5, 1, 1),
        "box": guide.fit_plan(box(), [], False),
        "source": source_view,
        "drawing": drawing,
        "exchange": json.loads(exchange),
    }


class IronPythonPatternStudioTests(unittest.TestCase):
    def run_battery(self, runtime):
        available, reason = ironpython.engine_available(runtime)
        if not available:
            self.skipTest(reason)

        with tempfile.TemporaryDirectory(prefix="formwork-pattern-ipy-") as temp:
            folder = Path(temp)
            render_bundle(folder)
            with generated_modules(folder) as (modules, stubs):
                expected = runtime_battery(modules, stubs.Carrier, str(folder), PATTERN_DOCUMENT)
                expected = json.loads(json.dumps(expected))
            # Start fresh so the runtime must create both files itself.
            (folder / "Cell.pat").unlink()
            (folder / "Cell.fwpattern").unlink()
            script = "\n".join((
                "from __future__ import print_function",
                "import clr, importlib, json, math, os, sys, types",
                "NS, MODULES = {!r}, {!r}".format(NS, MODULES),
                "folder = u" + ascii(str(folder)),
                "sys.path.insert(0, folder)",
                "document = json.loads({!r})".format(json.dumps(PATTERN_DOCUMENT)),
                inspect.getsource(revit_stubs),
                inspect.getsource(load_modules),
                inspect.getsource(box),
                inspect.getsource(runtime_battery),
                "stubs = revit_stubs(True)",
                "logger = importlib.import_module({!r})".format(PACKAGE + ".log"),
                "logger.LOG_DIR, logger.LOG_FILE = folder, os.path.join(folder, 'web.log')",
                "modules = load_modules(True)",
                "out = runtime_battery(modules, stubs.Carrier, folder, document)",
                "storage = modules['storage']",
                "view, schema = stubs.Carrier(), storage.guide_view_schema()",
                "storage.write_guide_mark(schema, view, 'Cell', 'model', ['1', '2'])",
                "entity = view.GetEntity(schema)",
                "field_type = clr.GetClrType(entity.types['DrawnIds'])",
                "assert field_type.GetGenericTypeDefinition().Name == 'IList`1'",
                "assert field_type.GetGenericArguments()[0].FullName == 'System.String'",
                "assert entity.values['DrawnIds'].GetType().GetGenericTypeDefinition().Name == 'List`1'",
                # Exchange text is already ASCII; do not send it through IronPython's Unicode JSON encoder twice.
                "del out['exchange']",
                "print({!r} + json.dumps(out))".format(ironpython.RESULT_MARKER),
                "",
            ))
            result = ironpython.run_script(script, runtime, timeout=55)
            details = result.stdout + "\n" + result.stderr
            self.assertEqual(result.returncode, 0, details)
            prefix = ironpython.RESULT_MARKER
            output = [line[len(prefix):] for line in result.stdout.splitlines() if line.startswith(prefix)]
            self.assertEqual(len(output), 1, details)
            actual = json.loads(output[0])
            actual["exchange"] = json.loads((folder / "Cell.fwpattern").read_text(encoding="ascii"))
            self.assertEqual(actual, expected)
            self.assertEqual(actual["orientation"], "ToView")
            self.assertEqual([line for line, angle in actual["angles"]], [1])

    def test_netfx(self):
        self.run_battery(ironpython.NETFX)

    def test_netcore(self):
        self.run_battery(ironpython.NETCORE)
