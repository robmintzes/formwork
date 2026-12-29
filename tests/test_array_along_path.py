"""Array Along Path: generation, placement math, and the transaction, without Revit."""

from __future__ import annotations

import contextlib
import importlib.util
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

from formwork_engine.adapters import array_along_path, web_host
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.profile import load_profile
from formwork_engine.workspace import init_workspace, render_workspace
from validators.check_bundle_structure import validate_bundle_structure
from validators.validate_toolbar_spec import validate_toolbar_spec

ROOT = Path(__file__).resolve().parents[1]
TOOL = array_along_path.TOOL


def profile(name):
    diags = Diagnostics()
    loaded = load_profile(ROOT / "profiles" / name, diags)
    assert loaded is not None and not diags.has_errors
    return loaded


def generated(name="bimxbert"):
    """File name -> content of the generated bundle."""
    loaded = profile(name)
    folder = TOOL.button_dir(loaded) + "/"
    return {f.path[len(folder):]: f.content for f in render_tool(loaded, TOOL).files if f.path.startswith(folder)}


# ---------------------------------------------------------------- a stand-in Revit
class Vector:
    def __init__(self, x, y, z):
        self.X, self.Y, self.Z = float(x), float(y), float(z)

    def __sub__(self, other):
        return Vector(self.X - other.X, self.Y - other.Y, self.Z - other.Z)

    def __add__(self, other):
        return Vector(self.X + other.X, self.Y + other.Y, self.Z + other.Z)

    def GetLength(self):
        return math.sqrt(self.X ** 2 + self.Y ** 2 + self.Z ** 2)


class Parameter:
    def __init__(self, name, value, storage="Double", read_only=False, refuses=False):
        self.Definition = types.SimpleNamespace(Name=name)
        if name == "Mark":
            self.Definition.BuiltInParameter = -1001203
        self.StorageType, self.IsReadOnly, self.HasValue, self.value, self.refuses = storage, read_only, True, value, refuses

    def AsDouble(self):
        return self.value

    AsString = AsInteger = AsElementId = AsDouble

    def Set(self, value):
        if self.refuses:
            raise RuntimeError("not settable")
        self.value = value


class Instance:
    """A family instance, as far as the script looks at one."""

    CanFlipFacing = CanFlipHand = True

    def __init__(self, id_, at=(0, 0, 0), facing=(0, 1, 0), hand=(1, 0, 0), host=None, parameters=()):
        self.Id = types.SimpleNamespace(Value=id_)
        self.Location = types.SimpleNamespace(Point=Vector(*at), Rotation=0.0)
        self.Category = types.SimpleNamespace(Id=1, Name="Doors")
        self.Name, self.Symbol, self.LevelId, self.Host = "Single", "the type", "level 1", host
        self.FacingOrientation, self.HandOrientation = Vector(*facing), Vector(*hand)
        self.Parameters = [Parameter(*p) for p in parameters]
        self.flipped = []

    def GetType(self):
        return "FamilyInstance"

    def GetTypeId(self):
        return 42

    def get_Parameter(self, definition):
        return next((p for p in self.Parameters if p.Definition.Name == definition.Name), None)

    def flipFacing(self):
        self.flipped.append("facing")
        return True

    def flipHand(self):
        self.flipped.append("hand")
        return True


class HostWall(str):
    """A wall that compares by name here and by element id in the script."""

    @property
    def Id(self):
        return types.SimpleNamespace(Value=str(self), Equals=lambda other: other.Value == str(self))


TWO_WALLS = [HostWall("wall a"), HostWall("wall b")]


class Document:
    """Counts what happens; `deletes_at_commit` are ids Revit's failure handling removes."""

    def __init__(self, source, commit="Committed", fail_copy=None, refuse_wall=None, silent_wall=None, deletes_at_commit=()):
        self.elements = {source.Id.Value: source, "level 1": "the level"}
        self.events, self.rotations, self.created = [], [], []
        self.commit, self.fail_copy, self.refuse_wall, self.deletes = commit, fail_copy, refuse_wall, deletes_at_commit
        self.next_id, self.options, self.silent_wall = 100, {}, silent_wall
        self.Create = types.SimpleNamespace(NewFamilyInstance=self.new_instance)

    def GetElement(self, id_):
        return self.elements.get(getattr(id_, "Value", id_))

    def Regenerate(self):
        self.events.append("regenerate")

    def add(self, element):
        self.elements[element.Id.Value] = element
        return element

    def new_instance(self, target, symbol, wall, level, structural):
        if wall == self.refuse_wall:
            raise RuntimeError("cannot host here")
        if wall == self.silent_wall:
            return None  # the API's other way to refuse
        self.next_id += 1
        self.events.append("create")
        self.created.append((wall, symbol, level, target.X, target.Y, target.Z))
        # Revit's default facing: against the source's side, so the script has to flip.
        return self.add(Instance(self.next_id, facing=(0, -1, 0), hand=(1, 0, 0), host=wall,
                                 parameters=[("Sill Height", 0.0), ("Mark", ""), ("Finish", "", "String", False, True)]))


def revit_modules(namespace="bimxbert"):
    """sys.modules entries that let the generated script import outside Revit."""
    def module(name, **values):
        made = types.ModuleType(name)
        made.__dict__.update(values)
        return made

    def any_name(name):
        """`from this import Anything` gives a distinct empty class, always the same one."""
        made, cache = types.ModuleType(name), {}

        def lookup(attribute):
            if attribute.startswith("__"):
                raise AttributeError(attribute)
            return cache.setdefault(attribute, type(attribute, (), {}))
        made.__getattr__ = lookup
        return made

    class Transaction:
        def __init__(self, doc, name):
            self.doc, self.started, self.ended = doc, False, False

        def Start(self):
            self.started = True
            self.doc.events.append("start")
            return "Started"

        def Commit(self):
            self.ended = True
            self.doc.events.append("commit")
            for id_ in self.doc.deletes if self.doc.commit == "Committed" else [k for k in self.doc.elements if isinstance(k, int) and k > 100]:
                self.doc.elements.pop(id_, None)
            return self.doc.commit

        def RollBack(self):
            self.ended = True
            self.doc.events.append("rollback")

        def HasStarted(self):
            return self.started

        def HasEnded(self):
            return self.ended

        def GetFailureHandlingOptions(self):
            return types.SimpleNamespace(
                SetForcedModalHandling=lambda on: self.doc.options.update(modal=on),
                SetClearAfterRollback=lambda on: self.doc.options.update(clear=on))

        def SetFailureHandlingOptions(self, options):
            self.doc.options["set"] = True

    class Transform:
        @staticmethod
        def CopyElement(doc, id_, movement):
            doc.events.append("copy")
            if doc.fail_copy and doc.events.count("copy") == doc.fail_copy:
                raise RuntimeError("Copy rejected")
            doc.next_id += 1
            at = doc.GetElement(id_).Location.Point + movement
            return [doc.add(Instance(doc.next_id, (at.X, at.Y, at.Z))).Id]

        @staticmethod
        def RotateElement(doc, id_, axis, angle):
            doc.rotations.append(round(math.degrees(angle), 6))

    db = any_name("Autodesk.Revit.DB")
    db.__dict__.update(
        XYZ=Vector, Transaction=Transaction, ElementTransformUtils=Transform,
        TransactionStatus=types.SimpleNamespace(Started="Started", Committed="Committed"),
        Line=types.SimpleNamespace(CreateBound=lambda a, b: (a, b)),
        SpecTypeId=types.SimpleNamespace(Length="length", Reference=types.SimpleNamespace(Material="material")),
        InternalDefinition=types.SimpleNamespace,
        ShellLayerType=types.SimpleNamespace(Exterior="exterior", Interior="interior"),
        ViewDetailLevel=types.SimpleNamespace(Medium="Medium", Fine="Fine", Coarse="Coarse"),
        StorageType=types.SimpleNamespace(Double="Double", Integer="Integer", String="String", ElementId="ElementId"),
    )
    web, kit = namespace + "_web", namespace + "_ui"

    class Window:
        def __init__(self):
            pass

    return {
        "Autodesk": module("Autodesk"), "Autodesk.Revit": module("Autodesk.Revit"),
        "Autodesk.Revit.DB": db,
        "Autodesk.Revit.DB.Structure": module("Autodesk.Revit.DB.Structure", StructuralType=types.SimpleNamespace(NonStructural="none")),
        "Autodesk.Revit.UI": module("Autodesk.Revit.UI"),
        "Autodesk.Revit.UI.Selection": any_name("Autodesk.Revit.UI.Selection"),
        "Autodesk.Revit.Exceptions": module("Autodesk.Revit.Exceptions", OperationCanceledException=type("Canceled", (Exception,), {})),
        "pyrevit": module("pyrevit", DB=db, forms=module("forms", alert=lambda *a, **k: None), revit=module("revit", doc=None, uidoc=None)),
        web: module(web, __path__=[]),
        web + ".host": module(web + ".host", WebToolWindow=Window, WebView2HostError=type("HostError", (Exception,), {})),
        web + ".bridge": module(web + ".bridge", expose=lambda fn: fn),
        web + ".compat": module(web + ".compat", eid_int=lambda id_: getattr(id_, "Value", id_)),
        web + ".log": module(web + ".log", log=lambda *a: None),
        kit: module(kit, __path__=[]),
        kit + ".selection_guide": module(kit + ".selection_guide", SelectionGuide=None),
    }


@contextlib.contextmanager
def loaded_script(namespace="bimxbert"):
    """The generated script.py, imported with its own generated modules beside it."""
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        for name, content in generated(namespace).items():
            if name.endswith(".py"):
                (folder / name).write_bytes(content)
        loaded = profile(namespace)
        lib = "/lib/{}_web/".format(namespace)
        frame = next(f.content for f in web_host.render(loaded).files if f.path.endswith(lib + "preview_frame.py"))
        (folder / "frame.py").write_bytes(frame)
        modules = revit_modules(namespace)
        before = dict(sys.modules)
        sys.path.insert(0, directory)
        sys.modules.update(modules)
        try:
            spec = importlib.util.spec_from_file_location(namespace + "_web.preview_frame", folder / "frame.py")
            preview = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(preview)
            sys.modules[namespace + "_web.preview_frame"] = preview
            sys.modules[namespace + "_web"].preview_frame = preview
            spec = importlib.util.spec_from_file_location("array_script", folder / "script.py")
            script = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(script)
            yield script
        finally:
            sys.path.remove(directory)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


SETTINGS = {"mode": "distance", "value": 5, "eff_spacing": 5, "offset": 0, "align": True, "preserve": False,
            "rot_jit": 0, "pos_jit": 0, "seed": 1, "anchor": "start", "measure": None, "source_spots": 0}
HOSTED = dict(SETTINGS, measure="center",
              joints={"policy": "nudge", "max_nudge_ft": 1, "slide": False, "slide_offset_ft": 0, "conflicts": 0})
# Two walls end to end along x, as the page is given them.
WALLS = {"center": [[0, 0, 0], [6, 0, 0], [6, 0, 0], [12, 0, 0]], "wall": [0, 0, 1, 1], "can_host": [True, True]}


def rows(*xs, **extra):
    return [dict({"x": x, "y": 0, "z": 0, "station": x, "rot_delta": 0}, **extra) for x in xs]


class SubmissionTests(unittest.TestCase):
    """What the page sends is checked before anything can be written."""

    def test_placements_are_bounded_numbers_and_copied(self):
        with loaded_script() as script:
            validate = script.plan_checks.validate_plan
            row = rows(0)[0]
            self.assertEqual(len(validate([row] * 2000)), 2000)
            for bad in (None, [], [row] * 2001, [None], [dict(row, x=float("nan"))], [dict(row, z=float("inf"))],
                        [dict(row, x=True)], [dict(row, x="1")], [dict(row, station=-1)], [dict(row, rot_delta=541)],
                        [dict(row, y=1e9)], [{}]):
                with self.subTest(payload=str(bad)[:60]), self.assertRaises(ValueError):
                    validate(bad)
            cleaned = validate([row])
            row["x"] = 10
            self.assertEqual(cleaned[0]["x"], 0)

    def test_hosted_placements_name_a_real_wall_and_a_direction(self):
        with loaded_script() as script:
            validate = script.plan_checks.validate_plan
            row = dict(rows(8)[0], host=1, tan=[1, 0, 0], skip=None, nudge_ft=0.5)
            self.assertEqual(validate([row], WALLS)[0]["host"], 1)
            for change in ({"host": 2}, {"host": -1}, {"host": 0.5}, {"host": None}, {"tan": [0, 0, 0]}, {"tan": [1, 0]},
                           {"skip": ""}, {"skip": 5}, {"skip": "x" * 301}, {"nudge_ft": "far"},
                           {"host": 0}, {"y": 1}, {"x": 700000, "y": 800000}, {"tan": [0, 0, 1]},  # not on that wall
                           {"tan": [-1, 0, 0]}, {"tan": [0, 1, 0]}):  # not the way that wall runs
                with self.subTest(change=change), self.assertRaises(ValueError):
                    validate([dict(row, **change)], WALLS)
            curtain = dict(WALLS, can_host=[True, False])
            with self.assertRaisesRegex(ValueError, "cannot hold"):
                validate([row], curtain)
            self.assertEqual(validate([dict(row, skip="lands on a curtain wall")], curtain)[0]["host"], 1)
            # On lines there is no wall, so a stray one is dropped rather than used.
            self.assertNotIn("host", validate([row])[0])
            # Rounding noise just before the start is the start, not an error.
            self.assertEqual(validate([dict(rows(0)[0], station=-3.6e-15)])[0]["station"], 0.0)

    def test_settings_are_checked(self):
        with loaded_script() as script:
            validate = script.plan_checks.validate_settings
            self.assertEqual(validate(dict(SETTINGS, stray="x")).get("stray"), None)
            self.assertEqual(validate(HOSTED, hosted=True)["joints"]["policy"], "nudge")
            for change in ({"mode": "random"}, {"mode": "count", "value": 0}, {"align": 1}, {"value": -1}, {"seed": None}, {"anchor": "end"}, {"measure": "core"}):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    validate(dict(SETTINGS, **change))
            for change in ({"joints": None}, {"joints": dict(HOSTED["joints"], policy="move")}):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    validate(dict(HOSTED, **change), hosted=True)

    def test_the_callback_only_keeps_a_plan_in_model_coordinates(self):
        with loaded_script() as script:
            # A view turned 90 degrees: the page's x is model Y.
            frame = script.PreviewFrame(((0, 1, 0), (-1, 0, 0), (0, 0, 1)))
            data = {"walls": {"hosted": True, "lines": {"center": [[0, 0, 0], [10, 0, 0]]}, "wall": [0, 0],
                              "can_host": [True], "source_tan": [1, 0, 0]}}
            window = script.ArrayAlongPathWindow(data, frame)
            sent = [dict(rows(4)[0], host=0, tan=[1, 0, 0], skip=None)]
            self.assertEqual(window.execute(sent, dict(HOSTED, src_tan=[-1, 0, 0])), {"accepted": True})  # Python knows better
            placed = window.pending_plan["placements"][0]
            self.assertEqual([round(placed[k], 9) for k in "xyz"], [0, 4, 0])
            self.assertEqual([round(v, 9) for v in placed["tan"]], [0, 1, 0])
            self.assertEqual([round(v, 9) for v in window.pending_plan["settings"]["src_tan"]], [0, 1, 0])
            with self.assertRaisesRegex(ValueError, "already"):
                window.execute(sent, HOSTED)
            text = generated()["script.py"].decode("utf-8")
            callback = text[text.index("    def execute("):text.index("def create_in_wall")]
            self.assertNotIn("Transaction(", callback)
            self.assertLess(text.index("window.show()"), text.index("show_result(place_copies("))
            # Walls that only guide the spacing do not make a copy hosted.
            data["walls"]["hosted"] = False
            self.assertIsNone(script.ArrayAlongPathWindow(data, frame).host_walls)


class PlacementTests(unittest.TestCase):
    """place_copies: one transaction, and a report of what the model holds afterward."""

    def place(self, placements, settings=SETTINGS, walls=None, source=None, **revit):
        with loaded_script() as script:
            source = source or Instance(1)
            doc = Document(source, **revit)
            plan = {"placements": script.plan_checks.validate_plan(placements, WALLS if walls else None),
                    "settings": dict(script.plan_checks.validate_settings(settings, hosted=bool(walls)), src_tan=[1, 0, 0])}
            facts = {"path_length": 10.0, "skipped_curves": 0, "walls": len(walls or ()), "hosted": bool(walls),
                     "length": lambda feet: script.core.format_length(feet, "ft")}
            result = script.place_copies(doc, source, source.Location.Point, Vector(0, 0, 1), plan, facts, walls)
            return result, doc

    def test_copies_in_one_transaction_and_leaves_the_original_alone(self):
        result, doc = self.place(rows(0, 5) + rows(10, rot_delta=90))
        self.assertEqual(doc.events, ["start", "copy", "copy", "commit"])
        self.assertEqual(doc.rotations, [90.0])
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["counts"], {"ok": 2, "warn": 0, "fail": 0})
        self.assertEqual(result["summary"], "2 copies placed along 10.00 ft")
        self.assertEqual(doc.options, {"modal": True, "clear": True, "set": True})
        for line in ("Distribution: 5.00 ft spacing", "Turn copies with the path: On", "Spots on the original, left as they are: 1",
                     "Original source unchanged.", "Undo removes this array in one step."):
            self.assertIn(line, result["log"])

    def test_a_failed_copy_rolls_everything_back(self):
        result, doc = self.place(rows(5, 10), fail_copy=2)
        self.assertEqual(doc.events[-1], "rollback")
        self.assertEqual((result["status"], result["counts"]["ok"], result["items"]), ("failed", 0, []))
        self.assertIn("No changes were kept: Copy rejected", result["log"])

    def test_cancel_in_revits_dialog_is_never_a_success(self):
        result, _ = self.place(rows(5, 10), commit="RolledBack")
        self.assertEqual((result["status"], result["counts"]["ok"]), ("failed", 0))
        self.assertNotIn("Undo removes this array in one step.", result["log"])

    def test_copies_revit_deletes_at_commit_are_reported(self):
        result, _ = self.place(rows(5, 10), deletes_at_commit=(102,))
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["counts"], {"ok": 1, "warn": 0, "fail": 1})
        self.assertEqual(result["summary"], "1 of 2 copies kept along 10.00 ft")
        self.assertIn("removed by Revit", result["items"][1]["label"])

    def hosted_rows(self):
        def row(x, wall, **extra):
            return dict(rows(x)[0], host=wall, tan=[1, 0, 0], skip=None, **extra)
        return [row(2, 0), dict(row(5, 0), skip="crosses a wall joint"), row(7, 1, nudge_ft=-0.5)]

    def test_hosted_copies_are_created_in_their_own_wall(self):
        source = Instance(1, host=HostWall("wall a"), parameters=[("Sill Height", 3.0), ("Mark", "D-1"), ("Finish", "Paint", "String")])
        result, doc = self.place(self.hosted_rows(), HOSTED, TWO_WALLS, source)
        self.assertEqual([c[:3] for c in doc.created], [("wall a", "the type", "the level"), ("wall b", "the type", "the level")])
        self.assertEqual(doc.events, ["start", "create", "create", "regenerate", "commit"])
        copy = doc.GetElement(101)
        self.assertEqual(copy.flipped, ["facing"])  # it came in facing the other side; the hand already matched
        self.assertEqual(copy.get_Parameter(types.SimpleNamespace(Name="Sill Height")).value, 3.0)
        self.assertEqual(copy.get_Parameter(types.SimpleNamespace(Name="Mark")).value, "")  # never two doors with one number
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["counts"], {"ok": 0, "warn": 3, "fail": 0})
        self.assertIn("2 of 3 copies placed along 10.00 ft; 2 to check; 1 nudged, 1 skipped", result["summary"])
        labels = [item["label"] for item in result["items"]]
        # A value Revit would not take is a copy to check, by name.
        self.assertTrue(labels[0].endswith("Revit did not take these values: Finish"), labels[0])
        self.assertIn("nudged 0.50 ft toward the path start", labels[1])
        self.assertEqual(labels[2], "At 5.00 ft - skipped: crosses a wall joint")
        self.assertIn("Copies flipped to face the way the source does: 2", result["log"])
        self.assertIn("Instance values copied from the source: 2 (2 could not be set)", result["log"])

    def test_a_hosted_copy_keeps_the_originals_height(self):
        # A sconce 4 ft up: the path runs at the walls' base, and its elevation follows from the point.
        source = Instance(1, at=(2, 0, 4), host=HostWall("wall a"))
        result, doc = self.place(self.hosted_rows(), HOSTED, TWO_WALLS, source)
        self.assertEqual([c[3:] for c in doc.created], [(7.0, 0.0, 4.0)])
        self.assertIn("Spots on the original, left as they are: 1", result["log"])  # the same place at another height

    def test_a_wall_crossing_the_originals_still_gets_its_copy(self):
        # Same plan point, another wall: the preview promises a copy there.
        source = Instance(1, at=(2, 0, 3), host=HostWall("wall b"))
        result, doc = self.place(self.hosted_rows()[:1], HOSTED, TWO_WALLS, source)
        self.assertEqual([c[0] for c in doc.created], ["wall a"])
        self.assertNotIn("Spots on the original, left as they are: 1", result["log"])

    def test_a_copy_revit_will_not_turn_is_something_to_check(self):
        with mock.patch.object(Instance, "CanFlipFacing", False):
            result, _ = self.place(self.hosted_rows()[:1], HOSTED, TWO_WALLS)
        self.assertEqual((result["status"], result["counts"]), ("partial", {"ok": 0, "warn": 1, "fail": 0}))
        self.assertIn("1 to check", result["summary"])
        self.assertIn("its facing differs from the original's; Revit could not flip it", result["items"][0]["label"])
        with mock.patch.object(Instance, "flipFacing", lambda self: False):  # able, but refused
            self.assertEqual(self.place(self.hosted_rows()[:1], HOSTED, TWO_WALLS)[0]["status"], "partial")

    def test_the_report_leaves_out_work_that_did_not_survive(self):
        source = Instance(1, host=HostWall("wall a"), parameters=[("Sill Height", 3.0)])
        canceled, _ = self.place(self.hosted_rows(), HOSTED, TWO_WALLS, source, commit="RolledBack")
        self.assertFalse([line for line in canceled["log"] if "flipped" in line or "values copied" in line or "Removed by" in line])
        self.assertEqual({item["label"].split(" - ")[1] for item in canceled["items"] if item["status"] == "fail"}, {"not kept"})
        partly, _ = self.place(self.hosted_rows(), HOSTED, TWO_WALLS, source, deletes_at_commit=(102,))
        self.assertIn("Copies flipped to face the way the source does: 1", partly["log"])
        self.assertIn("Instance values copied from the source: 1", partly["log"])

    def test_materials_are_copied_and_a_quiet_refusal_is_counted(self):
        with loaded_script() as script:
            reader = script.reader
            source = Instance(1, parameters=[("Finish", "oak", "ElementId"), ("Level", "L1", "ElementId"), ("Sill", 3.0)])
            copy = Instance(2, parameters=[("Finish", "none", "ElementId"), ("Level", "L2", "ElementId"), ("Sill", 0.0)])
            source.Parameters[0].Definition.GetDataType = lambda: reader.SpecTypeId.Reference.Material
            source.Parameters[1].Definition.GetDataType = lambda: "level"
            copy.Parameters[2].Set = lambda value: False  # Parameter.Set reports a refusal this way
            self.assertEqual(reader.copy_instance_parameters(source, copy), (1, ["Sill"]))
            self.assertEqual([p.value for p in copy.Parameters], ["oak", "L2", 0.0])

    def test_a_wall_that_refuses_a_copy_skips_only_that_spot(self):
        result, doc = self.place(self.hosted_rows(), HOSTED, TWO_WALLS, refuse_wall="wall b")
        self.assertEqual(doc.events[-1], "commit")
        self.assertEqual(result["counts"], {"ok": 1, "warn": 2, "fail": 0})
        self.assertIn("Revit refused it (cannot host here)", result["items"][-1]["label"])
        result, doc = self.place(self.hosted_rows(), HOSTED, TWO_WALLS, silent_wall="wall b")
        self.assertEqual((doc.events[-1], result["counts"]), ("commit", {"ok": 1, "warn": 2, "fail": 0}))
        self.assertIn("Revit refused it", result["items"][-1]["label"])


class WallMathTests(unittest.TestCase):
    def test_centerline_faces_and_chain(self):
        with loaded_script() as script:
            core = script.core
            # Location line on the exterior face of a 0.5 ft wall: the center is 0.25 ft inside.
            self.assertAlmostEqual(core.location_from_faces(0.0, -0.5, 0.5), 0.25)
            self.assertIsNone(core.location_from_faces(0.0, -0.4, 0.5))
            self.assertEqual(core.exterior_sign((0, 1, 0), (1, 0, 0)), 1)
            self.assertEqual(core.exterior_sign((0, -1, 0), (1, 0, 0)), -1)
            center, exterior, interior = core.wall_lines([(0, 0, 0), (10, 0, 0)], [(1, 0, 0)] * 2, 1, 0.25, 0.5)
            self.assertEqual((center[0], exterior[0], interior[0]), ((0, -0.25, 0), (0, 0.0, 0), (0, -0.5, 0)))
            order, skipped = core.chain_order([((0, 0, 0), (5, 0, 0)), ((9, 0, 0), (5, 0, 0)), ((50, 0, 0), (60, 0, 0))])
            self.assertEqual((order, skipped), ([(0, False), (1, True)], [2]))

    def joined(self, core, corners, width=1.0, location=0.0, sides=None, closed=False):
        """The page's wall lines for straight walls through `corners`, exterior on the right."""
        pieces = []
        for k, (a, b) in enumerate(zip(corners, corners[1:])):
            a, b = (a[0], a[1], 0.0), (b[0], b[1], 0.0)
            length = math.dist(a, b)
            along = ((b[0] - a[0]) / length, (b[1] - a[1]) / length, 0.0)
            pieces.append(core.wall_lines([a, b], [along] * 2, sides[k] if sides else -1, location, width))
        return core.join_wall_lines(pieces, closed)

    def corner(self, lines, key):
        """The line's points without repeats: its shape."""
        out = []
        for point in lines[key]:
            point = [round(v, 6) + 0.0 for v in point[:2]]
            if not out or out[-1] != point:
                out.append(point)
        return out

    def test_faces_meet_at_a_corner(self):
        # Each face used to run from one wall's end straight to the far end of the next wall.
        with loaded_script() as script:
            core = script.core
            lines = self.joined(core, [(0, 0), (10, 0), (10, 10)])
            self.assertEqual(self.corner(lines, "center"), [[0, 0], [9.5, 0], [10, 0], [10, 0.5], [10, 10]])
            self.assertEqual(self.corner(lines, "exterior"), [[0, -0.5], [9.5, -0.5], [10, -0.5], [10.5, -0.5], [10.5, 0], [10.5, 0.5], [10.5, 10]])
            self.assertEqual(self.corner(lines, "interior")[-2:], [[9.5, 0.5], [9.5, 10]])
            self.assertEqual(len({len(lines[key]) for key in ("center", "exterior", "interior", "wall")}), 1)
            self.assertAlmostEqual(core.length_of(lines["exterior"], lines["wall"]), 21.0)
            self.assertAlmostEqual(core.length_of(lines["interior"], lines["wall"]), 19.0)
            # Every point of a face is square to its center point, except where a line waits at the corner.
            for center, exterior, wall in zip(lines["center"], lines["exterior"], lines["wall"]):
                if center[:2] != [10, 0]:
                    self.assertAlmostEqual(exterior[wall] - center[wall], 0.0)

    def test_walls_drawn_on_a_face_meet_on_their_centers(self):
        # Location lines on the exterior face meet at (10, 0); the centers are half a wall inside.
        with loaded_script() as script:
            core = script.core
            lines = self.joined(core, [(0, 0), (10, 0), (10, 10)], location=0.5)
            self.assertEqual(self.corner(lines, "center")[-1], [9.5, 10])
            self.assertIn([9.5, 0.5], self.corner(lines, "center"))
            self.assertAlmostEqual(core.length_of(lines["center"], lines["wall"]), 19.0)
            self.assertAlmostEqual(core.length_of(lines["exterior"], lines["wall"]), 20.0)

    def test_walls_that_cannot_meet_keep_square_ends_and_the_step_has_no_length(self):
        with loaded_script() as script:
            core = script.core
            straight = self.joined(core, [(0, 0), (10, 0), (20, 0)], sides=[-1, 1])  # the exterior changes sides
            self.assertAlmostEqual(core.length_of(straight["exterior"], straight["wall"]), 20.0)
            sharp = self.joined(core, [(0, 0), (10, 0), (0, 0.5)])                     # about 3 degrees
            self.assertAlmostEqual(core.length_of(sharp["center"], sharp["wall"]), 10 + math.hypot(10, 0.5))
            loop = self.joined(core, [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)], closed=True)
            self.assertAlmostEqual(math.dist(loop["exterior"][0], loop["exterior"][-1]), 0.0)
            self.assertAlmostEqual(core.length_of(loop["exterior"], loop["wall"]), 44.0)
            # A door in wall 1 is found on wall 1, and its station leaves out the step between walls.
            self.assertAlmostEqual(core.station_on_polyline(straight["exterior"], (15, 0.5, 0), straight["wall"], 1), 15.0)

    def arc_then_wall(self, core, count, turn, width=1.0):
        """A 10 ft radius quarter circle in `count` segments, ending north at (10, 10), then 10 ft east or west."""
        angles = [-math.pi / 2 + math.pi / 2 * k / count for k in range(count + 1)]
        arc = [(10 * math.cos(a), 10 + 10 * math.sin(a), 0.0) for a in angles]
        end = (10.0 + 10 * turn, 10.0, 0.0)
        pieces = [core.wall_lines(arc, [(-math.sin(a), math.cos(a), 0.0) for a in angles], -1, 0.0, width),
                  core.wall_lines([arc[-1], end], [(turn, 0.0, 0.0)] * 2, -1, 0.0, width)]
        return core.join_wall_lines(pieces)

    def test_a_corner_does_not_depend_on_how_finely_an_arc_is_cut(self):
        with loaded_script() as script:
            core = script.core
            for turn, expected in ((-1, 27.493), (1, 25.493)):   # around the outside of the corner, then the inside
                for count in (4, 10, 32, 128):
                    with self.subTest(turn=turn, count=count):
                        lines = self.arc_then_wall(core, count, turn)
                        self.assertAlmostEqual(core.length_of(lines["exterior"], lines["wall"]), expected, delta=0.12)
                        joint = lines["wall"].index(1)
                        for key in ("center", "exterior", "interior"):   # every line meets itself
                            self.assertAlmostEqual(math.dist(lines[key][joint - 1], lines[key][joint]), 0.0)
                        # and stays square across the wall: half a wall from the center until it waits at the corner
                        for center, face in zip(lines["center"][:joint], lines["exterior"][:joint]):
                            self.assertGreater(math.dist(center, face), 0.49)

    def test_a_short_wall_between_two_corners_keeps_its_direction(self):
        with loaded_script() as script:
            core = script.core
            for length in (0.2, 0.9, 1.1, 3.0):
                lines = self.joined(core, [(0, 0), (10, 0), (10, length), (0, length)])
                for key in ("center", "exterior", "interior"):
                    ys = [point[1] for point, wall in zip(lines[key], lines["wall"]) if wall == 1]
                    self.assertEqual(ys, sorted(ys), (length, key))

    @unittest.skipUnless(shutil.which("node"), "Node required for the placement math")
    def test_the_page_measures_a_face_around_a_corner(self):
        with loaded_script() as script:
            lines = self.joined(script.core, [(0, 0), (10, 0), (10, 10)])
            loop = self.joined(script.core, [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)], closed=True)
        PlacementMathTests.run_node(self, PlacementMathTests.WALLS + "const L = " + json.dumps(lines) + ", LOOP = " + json.dumps(loop) + r''';
const use = (l, change) => { const wall = l.wall, lines = {center: l.center, exterior: l.exterior, interior: l.interior};
  walls([[0,0,0],[10,0,0]], Object.assign({lines, wall, labels: []}, change)); };
use(L, {source_wall: 1}); S.source = {anchor: [10,5,0], offset_vector: [0,0,0]};
for (const [measure, total, own] of [["center", 20, 15], ["exterior", 21, 16], ["interior", 19, 14]]) {
  S.measure = measure; setWallPath(); analyzeSource();
  near(S.totalLen, total); near(S.srcCenterStation, 15); near(S.srcStation, own);
  assert.deepEqual(S.srcTan.map(v => +v.toFixed(9) + 0), [0,1,0]);
  // Across the corner every spot is still square to its own wall.
  computePlacements(input({value: 0.25}));
  S.placements.forEach(p => { assert.ok(Math.min(Math.abs(p.y), Math.abs(p.x - 10)) < 1e-6);
    near(vlen(p.tan), 1); near(Math.abs(p.rot_delta), p.host ? 0 : 90); assert.ok(p.cs >= S.wallSpans[p.host][0] - 1e-9 && p.cs <= S.wallSpans[p.host][1] + 1e-9); });
}
// Just past the inside corner the interior face is still waiting: the original's direction is its own wall's.
use(L, {source_wall: 1}); S.source = {anchor: [10,.4,0], offset_vector: [0,0,0]}; S.measure = "interior"; setWallPath(); analyzeSource();
assert.deepEqual(S.srcTan.map(v => +v.toFixed(9) + 0), [0,1,0]);
computePlacements(input({value: 3})); S.placements.forEach(p => near(Math.abs(p.rot_delta), p.host ? 0 : 90));
S.source = {anchor: [10,5,0], offset_vector: [0,0,0]};
S.measure = "exterior"; setWallPath(); analyzeSource();
computePlacements(input({value: 4}));   // 4 ft along the face from the start, and 1.5 ft past the outside corner
assert.deepEqual(seen().slice(0, 4).map(r => r.slice(0, 2)), [[0,0],[4,0],[8,0],[10,1]]); near(S.placements[3].y, 1);
assert.equal(S.placements[3].skip, "crosses a wall joint");
use(LOOP, {source_wall: null, closed: true}); S.measure = "exterior"; setWallPath(); analyzeSource();
near(S.totalLen, 44); assert.equal(S.closed, true);
computePlacements(input({value: 11})); assert.equal(S.placements.length, 4);
assert.equal(S.placements[0].skip, "crosses a wall joint");   // a loop has no end to run past
''')

    def test_the_page_and_the_report_use_the_same_units(self):
        with loaded_script() as script:
            page = generated()["placement.js"].decode("utf-8")
            found = {key: (float(per_foot), int(places)) for key, per_foot, places in
                     re.findall(r'(\w+): \{ label: "\w+", perFt: ([\d.]+), places: (\d)', page)}
            self.assertEqual(found, script.core.UNIT_FORMAT)
            self.assertEqual(script.core.format_length(5, "mm"), "1524 mm")


class ReaderTests(unittest.TestCase):
    """Which walls and families can be used, from what Revit reports about them."""

    def wall(self, reader, kind="basic", section="vertical"):
        wall = reader.Wall()
        wall.WallType = types.SimpleNamespace(Kind=kind)
        wall.CrossSection = section
        wall.Location = types.SimpleNamespace(Curve="its line")
        return wall

    def names(self, reader):
        return (mock.patch.object(reader, "WallKind", types.SimpleNamespace(Basic="basic")),
                mock.patch.object(reader, "WallCrossSection", types.SimpleNamespace(Vertical="vertical")),
                mock.patch.object(reader, "FamilyPlacementType", types.SimpleNamespace(OneLevelBasedHosted="hosted")))

    def test_only_a_family_made_for_a_wall_is_created_in_one(self):
        with loaded_script() as script:
            reader = script.reader
            kinds, sections, placements = self.names(reader)
            with kinds, sections, placements:
                def family(placement, host):
                    return types.SimpleNamespace(Host=host, Symbol=types.SimpleNamespace(Family=types.SimpleNamespace(FamilyPlacementType=placement)))
                self.assertEqual(reader.host_kind(family("hosted", self.wall(reader))), "wall")
                self.assertEqual(reader.host_kind(family("face", self.wall(reader))), "other")   # NewFamilyInstance needs a face
                self.assertEqual(reader.host_kind(family("hosted", self.wall(reader, "curtain"))), "other")
                self.assertIsNone(reader.host_kind(family("hosted", None)))
                self.assertEqual([reader.can_host(self.wall(reader, kind)) for kind in ("basic", "curtain", "stacked")], [True, False, False])

    def test_a_slanted_walls_faces_are_not_measured(self):
        # Projected at 9 ft up a 10 degree wall, its faces put the centerline 1.5 ft off.
        with loaded_script() as script:
            reader = script.reader
            kinds, sections, placements = self.names(reader)
            with kinds, sections, placements, mock.patch.object(reader, "_side_faces", side_effect=AssertionError("measured")):
                self.assertIsNone(reader._measured_location_distance(self.wall(reader, section="slanted"), None, 1))
                with self.assertRaises(AssertionError):
                    reader._measured_location_distance(self.wall(reader), None, 1)


@unittest.skipUnless(shutil.which("node"), "Node required for the placement math")
class PlacementMathTests(unittest.TestCase):
    """placement.js itself, with no page around it."""

    def run_node(self, body):
        prelude = r'''
const assert = require("node:assert/strict");
const near = (a, b, tol) => assert.ok(Math.abs(a - b) < (tol || 1e-9), a + " is not " + b);
const input = change => Object.assign({mode: "distance", value: 5, offset: 0, align: true, preserve: false,
  rotJit: 0, posJit: 0, joints: "skip", maxNudge: 1, slide: false, startOffset: 0}, change);
const xs = () => S.placements.map(p => +p.x.toFixed(6));
function line(points, source) {
  Object.assign(S, {path: points, source: source || null, walls: null, hostedMode: false, anchor: "start", seed: 1});
  buildCumdist(); analyzeSource();
}
'''
        code = generated()["placement.js"].decode("utf-8") + prelude + body
        result = subprocess.run(["node", "-"], input=code, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr[-1500:])

    def test_spacing_count_cap_and_seed(self):
        self.run_node(r'''
line([[0,0,0],[20,0,0]], {anchor: [0,0,0], offset_vector: [0,0,0]});
computePlacements(input()); assert.deepEqual(xs(), [5,10,15,20]); assert.equal(S.sourceSpots, 1);
// A count is of new copies: the spot on the original is made up for.
computePlacements(input({mode: "count", value: 3})); assert.equal(S.placements.length, 3); near(S.placements[0].x, 20/3);
computePlacements(input({mode: "count", value: 1})); assert.deepEqual(xs(), [20]);
computePlacements(input({mode: "count", value: 2000})); assert.equal(S.placements.length, 2000);
computePlacements(input({mode: "count", value: 3, offset: 4.5})); assert.deepEqual(xs(), [0,10,20]);
assert.ok(S.placements.every(p => p.y === 4.5)); assert.equal(S.sourceSpots, 0);
const jitter = input({rotJit: 30, posJit: 2});
S.seed = 42; computePlacements(jitter); const first = JSON.stringify(S.placements);
computePlacements(jitter); assert.equal(JSON.stringify(S.placements), first);
S.seed = 43; computePlacements(jitter); assert.notEqual(JSON.stringify(S.placements), first);
line([[0,0,0],[5000,0,0]]); assert.equal(computePlacements(input({value: 0.5})).capped, true);
assert.equal(S.placements.length, 2000);
''')

    def test_an_original_partway_along_a_curve_keeps_its_side_and_angle(self):
        # Every copy used to turn, and shift, by the angle from the path's start.
        self.run_node(r'''
const arc = [...Array(91).keys()].map(d => [30 * Math.sin(d * Math.PI / 180), 30 - 30 * Math.cos(d * Math.PI / 180), 0]);
const at = 45, foot = arc[at], out = [Math.sin(at * Math.PI / 180), -Math.cos(at * Math.PI / 180), 0];
line(arc, {anchor: vadd(foot, vscale(out, 2)), offset_vector: vscale(out, 2)});
computePlacements(input({value: S.srcStation / 3, preserve: true}));
assert.equal(S.sourceSpots, 1);   // the third station is the original's own
const center = [0, 30, 0];
S.placements.forEach(p => near(vlen(vsub([p.x, p.y, p.z], center)), 32, 0.02));   // always 2 ft outside
const before = S.placements[0], turn = (before.station - S.srcStation) / 30 * 180 / Math.PI;
near(before.rot_delta, turn, 1.1);
''')

    def test_starting_from_the_original_counts_it_as_the_first(self):
        self.run_node(r'''
line([[0,0,0],[20,0,0]], {anchor: [6,3,0], offset_vector: [0,3,0]});
S.anchor = "source";
computePlacements(input({preserve: true})); assert.deepEqual(xs(), [1,11,16]); assert.equal(S.sourceSpots, 1);
computePlacements(input({mode: "count", value: 7, preserve: true}));
assert.deepEqual(xs(), [8,10,12,14,16,18,20]); near(S.effSpacing, 2);
''')

    def test_a_closed_path_gives_its_seam_one_copy(self):
        self.run_node(r'''
const square = [[0,0,0],[10,0,0],[10,10,0],[0,10,0],[0,0,0]];
const spots = () => S.placements.map(p => [Math.round(p.x * 1e4) / 1e4, Math.round(p.y * 1e4) / 1e4].join());
line(square, {anchor: [2,0,0], offset_vector: [0,0,0]});
computePlacements(input({mode: "count", value: 5})); assert.equal(new Set(spots()).size, 5); near(S.effSpacing, 8);
computePlacements(input({value: 10})); assert.deepEqual(spots(), ["0,0","10,0","10,10","0,10"]);
line(square, {anchor: [0,0,0], offset_vector: [0,0,0]});
computePlacements(input({mode: "count", value: 1})); assert.deepEqual(spots(), ["10,10"]);
line(square, {anchor: [2,0,0], offset_vector: [0,0,0]}); S.anchor = "source";
computePlacements(input({mode: "count", value: 3})); assert.deepEqual(spots(), ["10,2","8,10","0,8"]);
''')

    def test_a_count_from_the_original_never_runs_past_the_start(self):
        self.run_node(r'''
line([[0,0,0],[30,0,0]], {anchor: [29,0,0], offset_vector: [0,0,0]}); S.anchor = "source";
computePlacements(input({mode: "count", value: 7}));
assert.equal(S.placements.length, 7); assert.ok(S.placements.every(p => p.station >= 0 && p.station <= 30));
''')

    WALLS = r'''
function walls(corners, change) {
  const w = {lines: {center: [], exterior: [], interior: []}, wall: [], labels: [], hosted: true, opening_width: 3, source_wall: 0, inserts: []};
  corners.slice(1).forEach((b, i) => [corners[i], b].forEach(p => {
    w.lines.center.push(p); w.lines.exterior.push([p[0], p[1] - .25, 0]); w.lines.interior.push([p[0], p[1] + .25, 0]); w.wall.push(i); }));
  Object.assign(S, {walls: Object.assign(w, change), hostedMode: true, measure: "center", anchor: "start", halfWidth: 1.5,
    source: {anchor: [2,0,0], offset_vector: [0,0,0]}});
  buildWallSpans(); setWallPath(); analyzeSource();
}
const seen = () => S.placements.map(p => [+p.x.toFixed(4), p.host, p.skip]);
'''

    def test_openings_skip_or_nudge_at_wall_joints(self):
        self.run_node(self.WALLS + r'''
walls([[0,0,0],[10,0,0],[30,0,0]]);
computePlacements(input({value: 5}));
assert.deepEqual(seen(), [[0,0,"runs past the end of the walls"],[5,0,null],[10,0,"crosses a wall joint"],[15,1,null],[20,1,null],[25,1,null],[30,1,"runs past the end of the walls"]]);
computePlacements(input({value: 5, joints: "nudge", maxNudge: 2}));
const joint = S.placements.find(p => p.regular_cs === 10);
near(joint.x, 10 - 1.5 - 1/12); near(joint.nudge_ft, -1.5 - 1/12); assert.equal(joint.skip, null);
near(S.placements[6].x, 30 - 1.5 - 1/12);
// The first spot could only move onto the original, so it stays skipped and says how far a fit is.
assert.match(S.placements[0].skip, /^runs past the end of the walls; the nearest fit is .* away \(max 2\.00 ft\)$/);
''')

    def test_a_nudge_keeps_clear_of_existing_doors_and_the_original(self):
        self.run_node(self.WALLS + r'''
walls([[0,0,0],[10,0,0],[30,0,0]], {inserts: [{id: 7, station: 8, half_width: 1.5, wall: 0}]});
computePlacements(input({value: 5, joints: "nudge", maxNudge: 4}));
near(S.placements.find(p => p.regular_cs === 10).x, 10 + 1.5 + 1/12);   // pushed to the other side
walls([[0,0,0],[10,0,0],[30,0,0]]);
computePlacements(input({value: 1.5}));
assert.ok(S.placements.some(p => p.skip === "overlaps the source"));
// A source hosted in some other wall has no spot here to keep clear of.
walls([[0,0,0],[10,0,0],[30,0,0]], {source_wall: null}); S.anchor = "source";
computePlacements(input({value: 5})); assert.equal(S.sourceSpots, 0); assert.ok(S.placements.some(p => p.x === 2));
''')

    def test_the_original_is_found_on_its_own_wall(self):
        # The chain crosses itself above the window: the nearest wall is not the one that hosts it.
        self.run_node(self.WALLS + r'''
walls([[0,0,0],[10,0,0],[10,-5,0],[5,-5,0],[5,5,0]], {source_wall: 3, opening_width: 2});
S.halfWidth = 1; S.source = {anchor: [5,0,3], offset_vector: [0,0,0]}; analyzeSource();
near(S.srcCenterStation, 25);
computePlacements(input({value: 5}));
const at = station => S.placements.find(p => Math.abs(p.station - station) < 1e-6);
assert.equal(at(25), undefined);            // the original's own spot
assert.equal(at(5).host, 0); assert.equal(at(5).skip, null);
''')

    def test_a_nudge_clears_the_original_when_measuring_a_thick_walls_face(self):
        self.run_node(self.WALLS + r'''
walls([[0,0,0],[10,0,0],[10,10,0]], {source_wall: 1});
S.walls.lines.exterior = [[0,-.5,0],[10,-.5,0],[10.5,0,0],[10.5,10,0]]; S.measure = "exterior"; setWallPath();
S.source = {anchor: [10,5.5,0], offset_vector: [0,0,0]}; analyzeSource();
near(S.srcCenterStation, 15.5); near(S.srcStation, 15.5);
computePlacements(input({value: 19.5, joints: "nudge", maxNudge: 2}));
S.placements.filter(p => !p.skip && p.host === 1).forEach(p => assert.ok(Math.abs(p.y - 5.5) >= 3 - 1e-6, "overlaps the original at " + p.y));
''')

    def test_a_nudge_can_go_back_across_a_loops_seam(self):
        self.run_node(self.WALLS + r'''
walls([[0,0,0],[10,0,0],[10,10,0],[0,10,0],[0,0,0]], {source_wall: null, closed: true,
  inserts: [{id: 1, station: 2, half_width: 1.5, wall: 0}]});
computePlacements(input({value: 40, joints: "nudge", maxNudge: 2}));
const seam = S.placements[0]; assert.equal(S.placements.length, 1);
assert.equal(seam.skip, null); assert.equal(seam.host, 3); near(seam.nudge_ft, -1.5 - 1/12); near(seam.y, 1.5 + 1/12);
''')

    def test_nothing_is_planned_in_a_wall_that_cannot_hold_it(self):
        self.run_node(self.WALLS + r'''
walls([[0,0,0],[10,0,0],[20,0,0],[30,0,0]], {source_wall: null, can_host: [true,false,true]});
computePlacements(input({value: 5, joints: "nudge", maxNudge: 20}));
const middle = S.placements.filter(p => p.host === 1);
assert.deepEqual(middle.map(p => p.x), [15,20]);
middle.forEach(p => assert.match(p.skip, /^lands on a curtain or stacked wall/));
// The spot on the first joint is nudged back into its own wall, never into the curtain wall.
near(S.placements.find(p => p.regular_cs === 10).x, 10 - 1.5 - 1/12);
computePlacements(input({value: 10, slide: true})); assert.equal(S.slide.gained, 2);
''')

    def test_an_original_in_another_wall_turns_from_that_wall(self):
        # The original's wall runs north; the path runs east. Its copies turn 90 degrees clockwise.
        self.run_node(self.WALLS + r'''
walls([[0,0,0],[30,0,0]], {source_wall: null, source_tan: [0,1,0]});
S.source = {anchor: [5,8,0], offset_vector: [0,8,0]}; analyzeSource();
assert.deepEqual(S.srcTan, [0,1,0]);
computePlacements(input({value: 5})); S.placements.forEach(p => near(p.rot_delta, -90));
''')

    def test_a_path_seen_from_below_turns_copies_the_way_revit_will(self):
        # rot_delta turns about the path's normal. Pointing away from the viewer, that is clockwise on the page.
        self.run_node(r'''
const corner = [[0,0,0],[10,0,0],[10,10,0]], source = {anchor: [0,0,0], offset_vector: [0,0,0]};
S.normal = [0,0,1]; line(corner, source); computePlacements(input({value: 15}));
near(S.placements[0].rot_delta, 90); near(pageTurn(S.placements[0]), 90);
S.normal = [0,0,-1]; line(corner, source); computePlacements(input({value: 15}));
near(S.placements[0].rot_delta, -90); near(pageTurn(S.placements[0]), 90);
''')

    def test_existing_openings_are_flagged_and_a_slide_avoids_them(self):
        self.run_node(self.WALLS + r'''
walls([[0,0,0],[20,0,0]], {source_wall: null, inserts: [{id: 1, station: 1.6, half_width: 1.5, wall: 0}]});
computePlacements(input({value: 10, slide: true}));
S.placements.filter(p => !p.skip).forEach(p => assert.ok(Math.abs(p.cs - 1.6) >= 3 - 1e-6));
computePlacements(input({value: 2}));
assert.equal(S.placements.find(p => p.x === 2).conflict, "a door or window already in the wall");
assert.equal(S.placements.find(p => p.x === 10).conflict, "the copy beside it");   // 3 ft doors, 2 ft apart
computePlacements(input({value: 5})); assert.equal(S.placements.find(p => p.x === 10).conflict, undefined);
''')

    def test_sliding_the_run_finds_a_better_start(self):
        self.run_node(self.WALLS + r'''
walls([[0,0,0],[10,0,0],[20,0,0],[30,0,0]], {source_wall: null});
computePlacements(input({value: 10})); assert.equal(S.placements.filter(p => !p.skip).length, 0);
computePlacements(input({value: 10, slide: true}));
assert.equal(S.placements.filter(p => !p.skip).length, 3); assert.equal(S.slide.gained, 3);
''')


class GenerationTests(unittest.TestCase):
    def test_both_profiles_generate_valid_neutral_outputs(self):
        for name in ("bimxbert", "quillmoor"):
            with self.subTest(profile=name):
                files = array_along_path.render(profile(name)).files
                diags = Diagnostics()
                check_outputs(files, diags)
                self.assertFalse(diags.has_errors, diags.items)
                content = "\n".join(f.content.decode("utf-8") for f in files if f.text)
                for forbidden in ("rgdt", "Rockwell", "D:\\", "IvyPresto", "Proxima Nova", "aap_core"):
                    self.assertNotIn(forbidden, content)
                page = generated(name)["tool.html"].decode("utf-8")
                self.assertNotRegex(page, r"<style|<script>| on\w+=| style=")
                self.assertIn("connect-src 'none'", page)
                # The kit is shared: nothing of it is copied into the tool.
                self.assertFalse([f for f in files if f.path.endswith((".ttf", "bridge.js", "motion.js", "theme.css"))])

    def test_every_element_the_page_script_uses_exists(self):
        files = generated()
        page, script = files["tool.html"].decode("utf-8"), files["tool.js"].decode("utf-8")
        used = set(re.findall(r'\$\("([\w-]+)"\)', script)) | set(re.findall(r'"((?:in|sl|chk|mode|anchor|joints|measure)-[a-z]+)"', script))
        declared = set(re.findall(r'\bid="([\w-]+)"', page))
        self.assertEqual(used - declared, set())
        for target in re.findall(r'(?:for|aria-labelledby|aria-describedby|aria-controls)="([\w-]+)"', page):
            self.assertIn(target, declared)

    def test_the_demo_walls_are_what_revit_would_send(self):
        page = generated()["tool.js"].decode("utf-8")
        demo = json.loads(re.search(r"var DEMO_WALLS = (\{.*?\});", page, re.S).group(1))
        with loaded_script() as script:
            lines = WallMathTests.joined(self, script.core, [(0, 0), (22, 0), (40, 10), (40, 32)], width=0.5)
        self.assertEqual(demo.pop("wall"), lines.pop("wall"))
        self.assertEqual(demo, {key: [[round(v, 3) + 0.0 for v in point] for point in points] for key, points in lines.items()})

    def test_a_hidden_nudge_limit_never_blocks_the_run(self):
        script = generated()["tool.js"].decode("utf-8")
        self.assertIn('maxNudge: joints === "nudge" ? toFeet(numberIn("in-nudge")) : 0', script)
        self.assertIn("rotate(\" + (-pageTurn(row)).toFixed(2)", script)

    def test_workspace_spec_and_repeat_render(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory) / "Workspace"
            self.assertEqual(init_workspace(ROOT / "profiles/bimxbert", workspace)["summary"]["outcome"], "pass")
            report = render_workspace(workspace)
            self.assertEqual(report["summary"]["outcome"], "pass", report["diagnostics"])
            self.assertFalse(validate_bundle_structure(workspace)[0])
            self.assertFalse(validate_toolbar_spec(workspace)[1])
            self.assertEqual(render_workspace(workspace)["summary"]["changes"], 0)
            manifest = json.loads((workspace / ".formwork/manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["files"][TOOL.button_dir(profile("bimxbert")) + "/script.py"]["adapter"], "array-along-path")
            # A write-capable ribbon tool must coexist with the read-only MCP bridge.
            tests = workspace / "extensions/BIMxBert.extension/tests"
            command = [sys.executable, "-m", "unittest", "discover", "-s", str(tests), "-q"]
            run = subprocess.run(command, cwd=workspace, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            bridge = workspace / "extensions/BIMxBert.extension/lib/revit_mcp_bridge/response.py"
            bridge.write_text(bridge.read_text(encoding="utf-8") + '\ndef forbidden_write(doc):\n    return DB.Transaction(doc, "Write")\n', encoding="utf-8")
            rejected = subprocess.run(command + ["-k", "test_bridge_never_opens_a_revit_transaction"], cwd=workspace, capture_output=True, text=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("response.py", rejected.stderr)

    def test_missing_web_host_dependency_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            firm = Path(directory) / "firm"
            shutil.copytree(ROOT / "profiles/bimxbert", firm)
            data = json.loads((firm / "firm.json").read_text(encoding="utf-8"))
            data["surfaces"].remove("web-host")
            (firm / "firm.json").write_text(json.dumps(data), encoding="utf-8")
            diags = Diagnostics()
            self.assertIsNone(load_profile(firm, diags))
            self.assertTrue(diags.has_errors)


if __name__ == "__main__":
    unittest.main()
