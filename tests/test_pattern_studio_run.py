"""Pattern Studio's checks and its write to the model, against a stand-in Revit."""

import contextlib
import copy
import importlib
import math
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

from formwork_engine.textutil import PLACEHOLDER, TEMPLATE_DIR, render
from tests.test_pattern_studio_python import NS, PACKAGE, TEMPLATES, VALUES, render_bundle

SQUARE = [{"id": str(i), "shapeId": str(i), "a": {"x": a[0], "y": a[1]}, "b": {"x": b[0], "y": b[1]}}
          for i, (a, b) in enumerate((((0, 0), (12, 0)), ((0, 0), (0, 12))))]
PAYLOAD = {"name": " Grid ", "target": "model", "unit": "in", "cell": {"width": 12, "height": 12}, "lines": SQUARE,
           "studio_drawing": {"version": 1}, "guide_shapes": [], "shape_kinds": {}, "seam_issue_count": 0,
           "create_region_type": True, "create_guide_view": True}


class Transaction:
    kind = "tx"

    def __init__(self, doc, name):
        self.doc, self.name, self.started, self.ended = doc, name, False, False

    def note(self, what):
        self.doc.events.append("{} {}".format(what, self.kind if self.kind == "group" else self.name))

    def Start(self):
        self.started = True
        self.note("start")
        return "Started"

    def finish(self, what):
        status = self.doc.statuses.get(self.kind if self.kind == "group" else self.name, "Committed")
        self.ended = True
        self.note(what if status == "Committed" else "refused")
        return status

    def Commit(self):
        return self.finish("commit")

    def RollBack(self):
        self.ended = True
        self.note("rollback")

    def HasStarted(self):
        return self.started

    def HasEnded(self):
        return self.ended

    def GetFailureHandlingOptions(self):
        return types.SimpleNamespace(SetForcedModalHandling=lambda modal: self.doc.modal.append(modal))

    def SetFailureHandlingOptions(self, options):
        pass


class TransactionGroup(Transaction):
    kind = "group"

    def Assimilate(self):
        return self.finish("assimilate")


class UV:
    def __init__(self, u, v):
        self.U, self.V = u, v

    def AngleTo(self, other):
        return math.atan2(self.U * other.V - self.V * other.U, self.U * other.U + self.V * other.V) % (2 * math.pi)


def element(id_, **values):
    return types.SimpleNamespace(Id=types.SimpleNamespace(Value=id_), **values)


def document(**statuses):
    made = types.SimpleNamespace(events=[], modal=[], statuses=statuses, IsFamilyDocument=False, region_type="a type",
                                 IsValidObject=True, Title="Tower")
    made.Equals = lambda other: other is made
    return made


@contextlib.contextmanager
def tool():
    """The generated script with its real checks, its real engine module and a stand-in Revit."""
    def module(name, **values):
        made = types.ModuleType(name)
        made.__dict__.update(values)
        return made

    def any_name(name, **known):
        made, cache = module(name, **known), {}

        def lookup(attribute):
            if attribute.startswith("__"):
                raise AttributeError(attribute)
            return cache.setdefault(attribute, type(attribute, (), {}))
        made.__getattr__ = lookup
        return made

    db = any_name("Autodesk.Revit.DB", UV=UV, Transaction=Transaction, TransactionGroup=TransactionGroup,
                  TransactionStatus=types.SimpleNamespace(Started="Started", Committed="Committed"),
                  BuiltInParameter=types.SimpleNamespace(VIEW_SCALE_PULLDOWN_IMPERIAL=1, VIEW_SCALE_PULLDOWN_METRIC=2, VIEW_SCALE=3),
                  FillPatternHostOrientation=types.SimpleNamespace(ToHost="ToHost", ToView="ToView", AsText="AsText"),
                  FillPatternTarget=types.SimpleNamespace(Model="Model", Drafting="Drafting"),
                  NamingUtils=types.SimpleNamespace(IsValidName=lambda name: not set(name) & set("\\:{}[]|;<>?`~")),
                  FilteredElementCollector=lambda doc: types.SimpleNamespace(
                      OfClass=lambda kind: types.SimpleNamespace(FirstElement=lambda: doc.region_type)))
    canceled = type("Canceled", (Exception,), {})

    class Window:
        def __init__(self):
            self.aside = 0

        @contextlib.contextmanager
        def step_aside(self):
            self.aside += 1
            yield

    class Guide:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def step(self, *args, **kwargs):
            pass

    kit = NS + "_ui"
    stubs = {
        "System": module("System"), "System.Collections": module("System.Collections"),
        "System.Collections.Generic": module("System.Collections.Generic", List=None),
        "Autodesk": module("Autodesk"), "Autodesk.Revit": module("Autodesk.Revit", DB=db), "Autodesk.Revit.DB": db,
        "Autodesk.Revit.Exceptions": module("Autodesk.Revit.Exceptions", OperationCanceledException=canceled,
                                             InvalidOperationException=type("Invalid", (Exception,), {})),
        "Autodesk.Revit.UI": module("Autodesk.Revit.UI"), "Autodesk.Revit.UI.Selection": any_name("Autodesk.Revit.UI.Selection", ObjectType=types.SimpleNamespace(Element="element")),
        "pyrevit": module("pyrevit", DB=db, HOST_APP=None, PyRevitException=type("PyRevitException", (Exception,), {}),
                          coreutils=module("coreutils"), revit=module("revit", doc=None, uidoc=None),
                          forms=module("forms", alert=lambda *a, **k: None), versionmgr=module("versionmgr")),
        "pyrevit.framework": module("pyrevit.framework", List=None),
        PACKAGE + ".host": module(PACKAGE + ".host", WebToolWindow=Window, WebView2HostError=type("HostError", (Exception,), {})),
        PACKAGE + ".bridge": module(PACKAGE + ".bridge", expose=lambda fn: fn),
        kit: module(kit, __path__=[]), kit + ".selection_guide": module(kit + ".selection_guide", SelectionGuide=Guide),
    }
    values = dict(VALUES, ui_package=kit)
    with tempfile.TemporaryDirectory(prefix="formwork-pattern-run-") as directory:
        folder = Path(directory)
        render_bundle(folder)
        for name in ("plan", "revit", "script"):
            source = (TEMPLATES / (name + ".py.tmpl")).read_text(encoding="utf-8")
            target = "pattern_script.py" if name == "script" else NS + "_pattern_" + name + ".py"
            (folder / target).write_text(render(source, {key: values[key] for key in PLACEHOLDER.findall(source)}), encoding="utf-8")
        before = dict(sys.modules)
        for name in [name for name in sys.modules if name.startswith((NS + "_pattern", PACKAGE, "pattern_script"))]:
            del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, directory)
        try:
            script = importlib.import_module("pattern_script")
            with mock.patch.object(script.reader, "log", lambda *a: None), mock.patch.object(script, "log", lambda *a: None):
                yield script
        finally:
            sys.path.remove(directory)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


class CheckTests(unittest.TestCase):
    def test_a_payload_is_checked_value_by_value(self):
        with tool() as script:
            check = script.plan.check_payload
            self.assertEqual(check(PAYLOAD), ([], []))
            for change, message in (
                    ({"name": "  "}, "Enter a pattern name."), ({"unit": "ft"}, "Choose inches or millimeters."),
                    ({"target": "both"}, "Choose a model or drafting pattern."), ({"lines": []}, "Draw at least one line."),
                    ({"cell": {"width": 0, "height": 12}}, "Repeat width must be greater than zero."),
                    ({"cell": {"width": 12, "height": float("nan")}}, "Repeat height must be greater than zero."),
                    ({"cell": {"width": 0.4, "height": 12}}, "The repeat cell is too small for a model pattern."),
                    ({"cell": {"width": 1201, "height": 12}}, "The repeat cell is too large for a model pattern."),
                    ({"create_region_type": False}, "The 3 x 3 guide view requires a filled region type."),
                    ({"lines": SQUARE * 601}, "Reduce the drawing to 1200 lines or fewer."),
                    ({"lines": [{"a": {"x": 1}}]}, "Line 1 is malformed."), ({"lines": [None]}, "Line 1 is malformed."),
                    ({"lines": [{"a": {"x": 1, "y": 1}, "b": {"x": 1, "y": 1}}]}, "Line 1 has no length, or too little for Revit to draw."),
                    ({"unit": "mm", "cell": {"width": 300, "height": 300}, "lines": [{"a": {"x": 1, "y": 1}, "b": {"x": 1.001, "y": 1}}]},
                     "Line 1 has no length, or too little for Revit to draw."),
                    ({"lines": [{"a": {"x": 20, "y": 1}, "b": {"x": 30, "y": 1}}]}, "No line geometry crosses the repeat cell."),
                    ({"original_grids": [{"angle": 0}]}, "Line grid 1 is malformed."),
                    ({"name": "x" * 201}, "Shorten the pattern name to 200 characters.")):
                with self.subTest(change=str(change)[:60]):
                    self.assertIn(message, check(dict(PAYLOAD, **change))[0])
            # What only the page's own code could get wrong never reaches a transaction.
            for change in ({"create_region_type": "false"}, {"guide_shapes": [{"kind": "line"}]}, {"guide_shapes": {}}, {"host_orientation": "Up"},
                           {"source_picked_ids": ["x"]}, {"source_picked_ids": {"a": 1}}, {"source_view_id": "here"}, {"lines": {"a": 1}}, {"cell": 5}):
                with self.subTest(change=str(change)):
                    self.assertIn("sent something Revit can't use", check(dict(PAYLOAD, **change))[0][0])
            raw = dict(PAYLOAD, lines=None, raw_grid_conversion=True, create_guide_view=False,
                       original_grids=[{"angle": 0, "origin": {"u": 0, "v": 0}, "shift": 0, "offset": 1, "dashes": []}])
            self.assertEqual(check(raw)[0], [])
            self.assertEqual(check(dict(raw, cell={"width": 1e-5, "height": 1e-5}))[0], ["The pattern's line spacing is too small for Revit."])
            self.assertEqual(script.plan.compile_lines(raw)[0], [])
            for junk in (None, [], "x", {}):
                self.assertTrue(check(junk)[0])

    def test_the_cell_limits_are_the_engines(self):
        with tool() as script:
            self.assertEqual(script.plan.MAX_CELL, {"model": script.engine.MAX_MODEL_DOMAIN, "drafting": script.engine.MAX_DETAIL_DOMAIN})

    def test_lines_are_clipped_to_the_cell_in_feet(self):
        with tool() as script:
            over = dict(PAYLOAD, lines=SQUARE + [{"a": {"x": -6, "y": 6}, "b": {"x": 18, "y": 6}}, {"a": {"x": 13, "y": 1}, "b": {"x": 14, "y": 1}}])
            lines, trimmed, ignored, width, height = script.plan.compile_lines(over)
            self.assertEqual((len(lines), trimmed, ignored, width, height), (3, 1, 1, 1.0, 1.0))
            self.assertEqual(lines[2], ((0.0, 0.5), (1.0, 0.5)))
            self.assertIn("completely outside the repeat cell", script.plan.check_payload(over)[1][0])

    def test_a_line_that_only_nicks_the_cell_is_outside_it_and_not_a_dot(self):
        with tool() as script:
            for unit, size in (("in", 12.0), ("mm", 304.8)):
                k = size / 12.0
                nick = {"a": {"x": 10.99998 * k, "y": -1 * k}, "b": {"x": 13.99998 * k, "y": 2 * k}}
                payload = dict(PAYLOAD, unit=unit, cell={"width": size, "height": size},
                               lines=[{"a": {"x": 0, "y": 6 * k}, "b": {"x": size, "y": 6 * k}}, nick])
                errors, warnings = script.plan.check_payload(payload)
                self.assertEqual((errors, len(warnings)), ([], 1), unit)
                self.assertIn("completely outside the repeat cell", warnings[0])
                lines, _, ignored, _, _ = script.plan.compile_lines(payload)
                self.assertEqual((len(lines), ignored, len(script.plan._compiled_line_shapes(payload))), (1, 1, 1), unit)

    def test_what_the_engine_turns_or_drops_is_said_before_the_run(self):
        with tool() as script:
            engine_warnings = script.plan.engine_warnings
            self.assertEqual(engine_warnings(PAYLOAD, [], []), [])
            turned, dropped = engine_warnings(PAYLOAD, [(0, math.radians(1.5))], [1])
            self.assertIn("tilt 1 line by up to 1.50 degrees", turned)
            self.assertEqual(dropped, "Revit's pattern engine can't repeat 1 line, so it will be missing from the pattern.")

    def test_the_engine_says_which_lines_it_leaves_out(self):
        # It used to write them to the log and create the pattern without them.
        with tool() as script:
            lines, _, _, width, height = script.plan.compile_lines(PAYLOAD)
            self.assertEqual(script.engine.dry_run(lines, ((0, 0), (width, height))), ([], []))
            pattern = script.engine._RevitPattern
            real, seen = pattern.append_line, []

            def refuse_second(self, line):
                seen.append(line)
                if len(seen) == 2:
                    raise ValueError("no grid")
                return real(self, line)
            with mock.patch.object(pattern, "append_line", refuse_second):
                self.assertEqual(script.engine.dry_run(lines, ((0, 0), (width, height)))[1], [1])
            self.assertEqual(script.engine.dry_run(lines, ((0, 0), (width, height)))[1], [])   # nothing carried over


class RunTests(unittest.TestCase):
    """create_pattern: one undoable step, and a report of what was kept."""

    def run_tool(self, doc=None, payload=PAYLOAD, existing=None, replaces=None, guide=None, make=None, store=None, warnings=(), dropped=0):
        doc = doc or document()
        with tool() as script:
            calls = []

            def made(name, lines, domain, **options):
                calls.append((name, lines, domain, options))
                script.in_transaction(doc, "Create Fill Pattern", lambda: None)
                return element(50)

            def drew(doc_, anchor, name, target, region_type_id, *args, **options):
                calls.append(("guide", anchor, options.get("replace_ids")))
                return script.in_transaction(doc, "Guide", lambda: {"id": 70, "name": name, "log": ["Guide view drawn."], "warnings": []})
            with mock.patch.multiple(
                    script.reader, find_pattern=lambda *a: existing, _store_drawing=store or (lambda *a: None),
                    _find_named_view=lambda *a, **k: None, _build_guide_view=guide or drew,
                    _ensure_region_type=lambda *a: (element(60), "Created", "Grid", None)), \
                    mock.patch.object(script.engine, "make_pattern", make or made):
                result = script.create_pattern(doc, {"payload": payload, "warnings": list(warnings), "notices": [], "replaces": replaces, "dropped": dropped})
        return result, doc, calls

    def test_everything_is_one_undoable_step(self):
        result, doc, calls = self.run_tool()
        self.assertEqual(doc.events, ["start group", "start Create Fill Pattern", "commit Create Fill Pattern", "start Filled region type",
                                      "commit Filled region type", "start Guide", "commit Guide", "assimilate group"])
        self.assertEqual((result["status"], result["summary"]), ("success", "Created model pattern 'Grid'"))
        self.assertEqual(result["counts"], {"ok": 3, "warn": 0, "fail": 0})
        self.assertEqual([item["id"] for item in result["items"]], [50, 60, 70])
        self.assertEqual(result["guide_view_id"], 70)
        self.assertIn('Repeat cell: 12" x 12"', result["log"])
        self.assertIn("Lines: 2 drawn, 2 used, 0 trimmed at the cell's edge, 0 outside it.", result["log"])
        self.assertTrue(doc.modal and all(doc.modal))   # never a pending answer, which would trap the group
        self.assertIn("Undo removes all of this in one step.", result["log"])
        name, lines, domain, options = calls[0]
        self.assertEqual((name, len(lines), domain, options["host_orientation"]), ("Grid", 2, ((0.0, 0.0), (1.0, 1.0)), "ToHost"))
        self.assertEqual((options["doc"], options["existing"]), (doc, None))
        self.assertIsNone(calls[1][1])  # no view to copy in this project: a plain guide view

    def test_a_failure_keeps_nothing_and_says_why(self):
        def refuses(*args, **kwargs):
            raise RuntimeError("Revit did not keep the fill pattern change")
        for label, options in (("pattern", {"make": refuses}), ("region type", {"doc": document(**{"Filled region type": "RolledBack"})}),
                               ("group", {"doc": document(group="RolledBack")})):
            with self.subTest(label):
                result, doc, _ = self.run_tool(**options)
                self.assertEqual((result["status"], result["items"], result["counts"]["ok"]), ("failed", [], 0))
                self.assertIn("No changes were kept: Revit did not keep", " ".join(result["log"]))
                self.assertIn(doc.events[-1], ("rollback group", "refused group"))
                self.assertNotIn("Undo removes all of this in one step.", result["log"])

    def test_a_guide_view_that_fails_leaves_the_pattern(self):
        def fails(*args, **kwargs):
            raise RuntimeError("the planes did not move")
        result, doc, _ = self.run_tool(guide=fails)
        self.assertEqual(doc.events[-1], "assimilate group")
        self.assertEqual((result["status"], result["counts"]), ("partial", {"ok": 2, "warn": 0, "fail": 1}))
        self.assertIn("the planes did not move", " ".join(result["log"]))
        self.assertIsNone(result["guide_view_id"])

    def test_a_pattern_that_changed_meanwhile_is_not_overwritten(self):
        existing = element(9, GetFillPattern=lambda: types.SimpleNamespace(HostOrientation="AsText"))
        result, doc, calls = self.run_tool(existing=existing, replaces=None)
        self.assertEqual((result["status"], doc.events, calls), ("failed", [], []))
        self.assertIn("patterns changed while the window was open", result["log"][-1])
        result, _, calls = self.run_tool(existing=existing, replaces=9)
        self.assertEqual(result["summary"], "Updated model pattern 'Grid'")
        self.assertEqual(calls[0][3]["host_orientation"], "AsText")  # kept from the pattern it replaces
        # Also when the drawing was opened from a pattern with another orientation, then given this one's name.
        _, _, calls = self.run_tool(existing=existing, replaces=9, payload=dict(PAYLOAD, host_orientation="ToView"))
        self.assertEqual(calls[0][3]["host_orientation"], "AsText")
        _, _, calls = self.run_tool(payload=dict(PAYLOAD, host_orientation="ToView"))
        self.assertEqual(calls[0][3]["host_orientation"], "ToView")  # a copy of the opened one

    def test_a_surprise_in_the_drawing_is_a_result_and_not_a_crash(self):
        result, doc, _ = self.run_tool(payload=dict(PAYLOAD, cell=None))
        self.assertEqual((result["status"], doc.events), ("failed", []))
        self.assertIn("No changes were kept:", result["log"][-1])

    def test_lines_the_engine_left_out_are_not_counted_as_used(self):
        result, _, _ = self.run_tool(dropped=1)
        self.assertIn("Lines: 2 drawn, 1 used, 0 trimmed at the cell's edge, 0 outside it.", result["log"])

    def test_a_refused_pattern_brings_the_drawing_back(self):
        with tool() as script:
            opened = []

            class Window:
                def __init__(self, doc, uidoc, source, restore=None):
                    opened.append(restore)
                    self.pending = {"document": {"name": "Grid"}} if len(opened) < 3 else None

                def show(self):
                    pass
            doc = types.SimpleNamespace(IsReadOnly=False, IsModifiable=False, IsValidObject=True, Title="Tower", Equals=lambda other: other is doc)
            uidoc = types.SimpleNamespace(Selection=types.SimpleNamespace(GetElementIds=lambda: []))
            shown = []
            failed = {"status": "failed", "log": ["No changes were kept: owned by Bob"]}
            with mock.patch.multiple(script, PatternStudioWindow=Window, show_result=shown.append, create_pattern=lambda *a: failed), \
                    mock.patch.multiple(script.revit, doc=doc, uidoc=uidoc):
                script.main()
                self.assertEqual(opened, [None] + [{"document": {"name": "Grid"}, "message": failed["log"][0]}] * 2)
                self.assertEqual(len(shown), 2)
                del opened[:]
                with mock.patch.object(script, "create_pattern", lambda *a: {"status": "partial", "log": []}):
                    script.main()
                self.assertEqual(opened, [None])   # something was kept: done

                # Another document came to the front as the window closed: nothing runs, nothing is lost.
                class Switched(Window):
                    def show(self):
                        script.revit.doc = document()
                del opened[:], shown[:]
                with mock.patch.object(script, "PatternStudioWindow", Switched), mock.patch.object(script.revit, "doc", doc):
                    script.main()
                self.assertEqual(([entry and entry["document"] for entry in opened], shown), ([None, {"name": "Grid"}, {"name": "Grid"}], []))
                self.assertIn("Go back to 'Tower'", opened[1]["message"])

    def test_a_guide_view_warning_is_the_guide_views_alone(self):
        result, _, _ = self.run_tool(guide=lambda *a, **k: {"id": 70, "name": "Grid", "log": [], "warnings": ["Its planes are missing."]})
        self.assertEqual([item["status"] for item in result["items"]], ["ok", "ok", "warn"])
        self.assertEqual((result["status"], result["counts"]), ("partial", {"ok": 2, "warn": 1, "fail": 0}))

    def test_warnings_make_the_result_partial(self):
        result, _, _ = self.run_tool(warnings=["Revit will tilt 1 line."], store=lambda *a: "The drawing is too large to store.")
        self.assertEqual((result["status"], result["items"][0]["status"], result["counts"]["warn"]), ("partial", "warn", 1))
        for line in ("Revit will tilt 1 line.", "The drawing is too large to store."):
            self.assertIn(line, result["log"])


class WindowTests(unittest.TestCase):
    def window(self, script, **changes):
        script.revit.doc = document()   # the active document
        window = script.PatternStudioWindow(script.revit.doc, None, None)
        for name, value in changes.items():
            setattr(window, name, value)
        return window

    def test_submitting_checks_and_keeps_but_never_writes(self):
        with tool() as script:
            window = self.window(script)
            with mock.patch.multiple(script.reader, find_pattern=lambda *a: None, edit_blockers=lambda *a: [], opened_note=lambda *a: None):
                with self.assertRaisesRegex(ValueError, "Enter a pattern name"):
                    window.execute(dict(PAYLOAD, name=""))
                self.assertIsNone(window.pending)
                with self.assertRaisesRegex(ValueError, "changed since they were checked"):
                    window.execute(PAYLOAD)                      # never checked, so nobody was asked
                self.assertEqual(window.validate(PAYLOAD), {"valid": True, "errors": [], "warnings": [], "notices": []})
                with mock.patch.object(script.reader, "find_pattern", lambda *a: element(9, GetFillPattern=None)), \
                        mock.patch.object(script.reader, "usage_note", lambda *a: None), self.assertRaisesRegex(ValueError, "changed since"):
                    window.execute(PAYLOAD)                      # a pattern of that name appeared after the check
                with self.assertRaisesRegex(ValueError, "not picked"):
                    window.execute(dict(PAYLOAD, source_view_id=7, source_picked_ids=[44]))
                self.assertIsNone(window.pending)
                window.replaceable = {7: {44, 45}}
                sent = dict(copy.deepcopy(PAYLOAD), source_view_id=7, source_picked_ids=[44])
                self.assertEqual(window.execute(sent, {"name": "Grid"}), {"accepted": True})
                self.assertEqual(window.pending["document"], {"name": "Grid"})
                with self.assertRaisesRegex(ValueError, "already"):
                    window.execute(PAYLOAD)
                with mock.patch.object(script.engine, "dry_run", lambda lines, *a, **k: ([], list(range(len(lines))))):
                    self.assertIn("can't repeat any of these lines", window.validate(PAYLOAD)["errors"][0])
            self.assertEqual((window.pending["replaces"], window.doc.events), (None, []))
        text = (TEMPLATE_DIR / "pattern_studio/script.py.tmpl").read_text(encoding="utf-8")
        body = text[text.index("class PatternStudioWindow"):text.index("def original_grids")]
        self.assertNotIn("Transaction", body)
        self.assertLess(text.index("        window.show()"), text.index("result = create_pattern("))

    def test_a_run_waits_for_its_own_project_instead_of_losing_the_drawing(self):
        with tool() as script, mock.patch.multiple(script.reader, find_pattern=lambda *a: None, edit_blockers=lambda *a: [], opened_note=lambda *a: None):
            window = self.window(script)
            self.assertTrue(window.validate(PAYLOAD)["valid"])
            own, script.revit.doc = script.revit.doc, document()
            self.assertIn("Go back to 'Tower'", window.validate(PAYLOAD)["errors"][0])
            script.revit.doc = own
            window.validate(PAYLOAD)
            script.revit.doc = None                             # switched between the check and the run
            with self.assertRaisesRegex(ValueError, "Another document is active"):
                window.execute(PAYLOAD, {"name": "Grid"})
            own.IsValidObject = False
            self.assertIn("Save pattern file", window.validate(PAYLOAD)["errors"][0])
            self.assertIsNone(window.pending)

    def test_a_project_without_the_template_view_can_still_have_a_guide_view(self):
        with tool() as script:
            for view in (None, element(3)):
                with mock.patch.object(script.reader, "_find_named_view", lambda *a, **k: view):
                    self.assertEqual(self.window(script).init_data()["guide_anchor_found"], view is not None)
        page = (TEMPLATES / "js/shell.js.tmpl").read_text(encoding="utf-8")
        outputs = page[page.index("function syncOutputs()"):page.index("PR.tickGuideOutputs")]
        self.assertIn("guide.disabled = S.busy;", outputs)     # only a run in progress holds it back
        self.assertIn("plain drafting view", outputs)

    def test_replacing_a_pattern_by_name_is_asked_about(self):
        with tool() as script:
            existing = element(9)
            with mock.patch.multiple(script.reader, find_pattern=lambda *a: existing, edit_blockers=lambda *a: ["Owned by someone else."],
                                     opened_note=lambda *a: None, usage_note=lambda *a: "Updating 'Grid' changes 2 materials."):
                found = script.check_run(document(), PAYLOAD)
                self.assertEqual((found["errors"], found["notices"]), (["Owned by someone else."], []))
                self.assertEqual(found["warnings"], ["A model pattern named 'Grid' already exists, so this replaces it. Updating 'Grid' changes 2 materials."])
                found = script.check_run(document(), dict(PAYLOAD, source_pattern_id=9))
                self.assertEqual((found["warnings"], found["notices"]), ([], ["Updating 'Grid' changes 2 materials."]))  # the one that was opened

    def test_what_revit_would_refuse_is_said_before_the_window_closes(self):
        with tool() as script:
            with mock.patch.multiple(script.reader, find_pattern=lambda *a: None, edit_blockers=lambda *a: [], opened_note=lambda *a: None):
                self.assertIn("Revit doesn't allow this name", script.check_run(document(), dict(PAYLOAD, name="Brick [8x4]"))["errors"][0])
                bare = document()
                bare.region_type = None
                self.assertIn("no filled region type to copy", script.check_run(bare, PAYLOAD)["errors"][0])
                self.assertEqual(script.check_run(bare, dict(PAYLOAD, create_region_type=False, create_guide_view=False))["errors"], [])

    def test_a_family_can_only_fill_a_region_with_a_drafting_pattern(self):
        with tool() as script:
            family = document()
            family.IsFamilyDocument = True
            with mock.patch.multiple(script.reader, find_pattern=lambda *a: None, edit_blockers=lambda *a: [], opened_note=lambda *a: None):
                self.assertIn("In a family", script.check_run(family, PAYLOAD)["errors"][0])
                for change in ({"target": "drafting", "cell": {"width": 1, "height": 1}, "lines": [{"a": {"x": 0, "y": 0}, "b": {"x": 1, "y": 0}}]},
                               {"create_region_type": False, "create_guide_view": False}):
                    self.assertEqual(script.check_run(family, dict(PAYLOAD, **change))["errors"], [])

    def test_picking_steps_aside_and_escape_on_the_planes_uses_the_bounds(self):
        with tool() as script:
            line = script.DB.CurveElement()
            line.Id = types.SimpleNamespace(Value=5)
            answers = [[types.SimpleNamespace(ElementId=5)], sys.modules["Autodesk.Revit.Exceptions"].OperationCanceledException()]

            def pick(*args):
                answer = answers.pop(0)
                if isinstance(answer, Exception):
                    raise answer
                return answer
            here = element(7)
            window = self.window(script, uidoc=types.SimpleNamespace(ActiveView=here, Selection=types.SimpleNamespace(PickObjects=pick)))
            window.doc.GetElement = lambda key: line
            with mock.patch.object(script.reader, "_read_source", lambda doc, view, elements: {
                    "cell_source": "bounds", "count": len(elements), "view": {"id": 7}}):
                self.assertEqual(window.pick_source(), {"cell_source": "bounds", "count": 1, "view": {"id": 7}, "picked_ids": [5]})
                self.assertEqual(window.replaceable, {7: {5}})
                self.assertEqual(window.aside, 1)
                answers[:] = [sys.modules["Autodesk.Revit.Exceptions"].OperationCanceledException()]
                self.assertEqual(window.pick_source(), {"canceled": True})  # Escape on the linework is a cancel
                self.assertEqual(window.picked, [5])                         # and keeps what was picked before
            line.Id = types.SimpleNamespace(Value=6)
            answers[:] = [[types.SimpleNamespace(ElementId=6)], []]
            with mock.patch.object(script.reader, "_read_source", lambda *a: None):
                self.assertIn("could be used", window.pick_source()["message"])
            self.assertEqual((window.picked, window.replaceable), ([5], {7: {5}}))   # the review card is still about line 5
            here.Id.Value = 8
            with mock.patch.object(script, "eid", lambda key: key):
                self.assertEqual(window.pick_source("planes")["message"], script.PICK_OTHER_VIEW)
            answers[:] = [sys.modules["Autodesk.Revit.Exceptions"].InvalidOperationException("no picks here")]
            self.assertEqual(window.pick_source()["message"], script.PICK_NOWHERE)


class GuideAndRegionTests(unittest.TestCase):
    """What a refresh may touch, and which region type a pattern may use."""

    def test_a_region_type_that_shows_the_other_target_is_never_repointed(self):
        with tool() as script:
            shows = {"Grid": "drafting", "Grid (model)": "drafting", "Grid (model) 2": "model"}
            with mock.patch.multiple(script.reader, _find_region_type=lambda doc, name: element(1, name=name, ForegroundPatternId=name) if name in shows else None,
                                     _pattern_target_key=lambda doc, key: shows[key]):
                found, name, note = script.reader._region_type_for(None, "Grid", "model")
                self.assertEqual((found.name, name), ("Grid (model) 2", "Grid (model) 2"))
                self.assertIn("uses 'Grid (model) 2' instead", note)
                del shows["Grid (model) 2"]
                self.assertEqual(script.reader._region_type_for(None, "Grid", "model")[:2], (None, "Grid (model) 2"))
                self.assertEqual(script.reader._region_type_for(None, "Grid", "drafting")[1:], ("Grid", None))

    def test_only_what_the_run_changes_can_block_it(self):
        with tool() as script:
            asked = []
            with mock.patch.multiple(script.reader, _edit_blockers=lambda doc, labeled: asked.append([label for e, label in labeled if e is not None]) or [],
                                     _region_type_for=lambda doc, name, kind: (element(4), name, None),
                                     _marked_guide_view=lambda doc, name, kind: {"id": 7, "name": "Grid guide"}):
                doc = types.SimpleNamespace(GetElement=lambda key: element(7))
                with mock.patch.object(script.reader, "eid", lambda key: key):
                    script.reader.edit_blockers(doc, PAYLOAD, "Grid", True, element(1))
                    script.reader.edit_blockers(doc, dict(PAYLOAD, create_region_type=False, create_guide_view=False), "Grid", True, None)
            self.assertEqual(asked, [["The model pattern 'Grid'", "The filled region type 'Grid'", "The guide view 'Grid guide'"], []])

    def test_a_refresh_moves_only_the_templates_planes_and_locks_them_again(self):
        with tool() as script:
            reader = script.reader

            class Plane:
                def __init__(self, id_, normal, at):
                    self.Id, self.Normal, self.Pinned = types.SimpleNamespace(Value=id_), types.SimpleNamespace(X=normal[0], Y=normal[1]), False
                    self.BubbleEnd = self.FreeEnd = types.SimpleNamespace(X=at[0], Y=at[1])
            planes = {1: Plane(1, (1, 0), (0, 0)), 2: Plane(2, (1, 0), (1, 0)), 3: Plane(3, (0, 1), (0, 0)), 4: Plane(4, (0, 1), (0, 1)), 9: Plane(9, (1, 0), (30, 0))}

            def dimension(*keys):
                return types.SimpleNamespace(NumberOfSegments=0, IsLocked=True, touched=0,
                                             References=[types.SimpleNamespace(ElementId=types.SimpleNamespace(Value=key)) for key in keys])
            own, personal = dimension(1, 2), dimension(2, 9)

            def move(doc, id_, by):
                self.assertFalse(own.IsLocked)
                end = planes[id_.Value].BubbleEnd
                end.X, end.Y = end.X + by.X, end.Y + by.Y
            with mock.patch.multiple(reader, _guide_planes=lambda *a: dict(planes), _owned=lambda *a: [own, personal],
                                     XYZ=lambda x, y, z: types.SimpleNamespace(X=x, Y=y, Z=z),
                                     ElementTransformUtils=types.SimpleNamespace(MoveElement=move)):
                doc = types.SimpleNamespace(Regenerate=lambda: None)
                self.assertEqual(reader._fit_planes(doc, None, 2.0, 3.0, 1.0, True, [1, 2, 3, 4]), (0.0, 0.0, "fit", None))
                self.assertEqual((planes[2].BubbleEnd.X, planes[4].BubbleEnd.Y, planes[9].BubbleEnd.X), (2.0, 3.0, 30))
                self.assertEqual((own.IsLocked, personal.IsLocked), (True, True))
                # A plain guide view was made with no planes, so four that someone added are theirs.
                self.assertEqual(reader._fit_planes(doc, None, 5.0, 5.0, 1.0, True, []), (0.0, 0.0, "none", None))
                self.assertEqual(planes[2].BubbleEnd.X, 2.0)

    def test_a_refresh_says_when_someones_dimension_went_with_an_old_line(self):
        with tool() as script:
            reader = script.reader
            note, mark = reader.Dimension(), reader.DetailCurve()
            line = element(5, GetDependentElements=lambda every: [types.SimpleNamespace(Value=key) for key in (5, 6, 7)])
            doc = types.SimpleNamespace(GetElement=lambda key: {6: note, 7: mark}.get(key.Value))
            self.assertEqual(reader._attached(doc, [line]), [note])   # the dimension counts; Revit's own parts of a line don't

    def test_a_refresh_says_when_someones_dimension_went_with_a_picked_line(self):
        with tool() as script:
            reader = script.reader
            view, other, note = element(7), element(8), reader.Dimension()

            def line(id_, owner):
                made = reader.DetailCurve()
                made.Id, made.OwnerViewId = types.SimpleNamespace(Value=id_), owner.Id
                made.GetDependentElements = lambda every: [types.SimpleNamespace(Value=6)]
                return made
            model = {4: line(4, other), 5: line(5, view), 6: note}
            gone = []
            doc = types.SimpleNamespace(GetElement=lambda key: model.get(key.Value))
            with mock.patch.multiple(reader, eid=lambda key: types.SimpleNamespace(Value=key), _delete=lambda doc, elements: gone.extend(elements)):
                self.assertEqual(reader._replace_picked(doc, view, [4, 5, 99]), (1, 1))
            self.assertEqual(gone, [model[5]])       # the other view's line stays
        text = (TEMPLATE_DIR / "pattern_studio/revit.py.tmpl").read_text(encoding="utf-8")
        body = text[text.index("def _build_guide_view"):]
        self.assertLess(body.index("replaced, more = _replace_picked("), body.index("Redrawing the guide view removed"))

    def test_someone_editing_what_a_refresh_changes_blocks_it_before_the_run(self):
        with tool() as script:
            reader = script.reader
            view, owners = element(7), {}
            line, region, plane, note, theirs = reader.DetailCurve(), reader.FilledRegion(), reader.ReferencePlane(), reader.Dimension(), reader.Dimension()
            model = {7: view, 11: line, 12: region, 13: plane, 14: note, 15: theirs, 16: reader.DetailCurve(), 99: reader.ReferencePlane()}
            for key, made in model.items():
                made.Id, made.OwnerViewId = types.SimpleNamespace(Value=key), view.Id
                made.GetDependentElements = lambda every: []
            model[16].OwnerViewId = types.SimpleNamespace(Value=8)     # a copied view's mark can name another view's lines
            for dimension, keys in ((note, (13,)), (theirs, (99,))):
                dimension.References = [types.SimpleNamespace(ElementId=types.SimpleNamespace(Value=key)) for key in keys]
            ids = [types.SimpleNamespace(Value=key) for key in (11, 12, 16)]
            doc = types.SimpleNamespace(IsWorkshared=True, Application=types.SimpleNamespace(Username="me"), GetElement=lambda key: model.get(key.Value))
            sharing = types.SimpleNamespace(GetModelUpdatesStatus=lambda *a: None,
                                            GetWorksharingTooltipInfo=lambda doc, id_: types.SimpleNamespace(Owner=owners.get(id_.Value, "")))
            payload = dict(PAYLOAD, create_region_type=False)
            with mock.patch.multiple(reader, eid=lambda key: types.SimpleNamespace(Value=key), WorksharingUtils=sharing,
                                     ModelUpdatesStatus=types.SimpleNamespace(UpdatedInCentral=1, DeletedInCentral=2),
                                     _marked_guide_view=lambda *a: {"id": 7, "name": "Grid guide"}, _owned=lambda *a: [note, theirs],
                                     _guide_planes=lambda *a: {13: plane, 99: model[99]}), \
                    mock.patch.object(reader.storage, "guide_view_schema", lambda: "schema"), \
                    mock.patch.object(reader.storage, "read_guide_mark", lambda *a: {"drawn_ids": ids, "plane_ids": [plane.Id]}):
                self.assertEqual(reader.edit_blockers(doc, payload, "Grid", True, None), [])
                for key in (11, 12, 13, 14):
                    owners.clear()
                    owners[key] = "Bob"
                    found = reader.edit_blockers(doc, payload, "Grid", True, None)
                    self.assertEqual(len(found), 1, key)
                    self.assertIn("Part of the guide view 'Grid guide' is being edited by Bob", found[0])
                owners.clear()
                owners.update({15: "Bob", 16: "Bob", 99: "Bob"})   # nothing the run touches
                self.assertEqual(reader.edit_blockers(doc, payload, "Grid", True, None), [])
                model[16].OwnerViewId = view.Id                  # now it is a line picked from this view
                mark = {"drawn_ids": [], "plane_ids": []}
                with mock.patch.object(reader.storage, "read_guide_mark", lambda *a: mark):
                    self.assertEqual(reader.edit_blockers(doc, payload, "Grid", True, None), [])
                    self.assertEqual(len(reader.edit_blockers(doc, dict(payload, source_view_id=7, source_picked_ids=[16]), "Grid", True, None)), 1)


if __name__ == "__main__":
    unittest.main()
