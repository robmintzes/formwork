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
    return types.SimpleNamespace(events=[], statuses=statuses)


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
                  FillPatternTarget=types.SimpleNamespace(Model="Model", Drafting="Drafting"))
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
        "Autodesk.Revit.Exceptions": module("Autodesk.Revit.Exceptions", OperationCanceledException=canceled),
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
                    ({"lines": [{"a": {"x": 1, "y": 1}, "b": {"x": 1, "y": 1}}]}, "Line 1 has zero length."),
                    ({"lines": [{"a": {"x": 20, "y": 1}, "b": {"x": 30, "y": 1}}]}, "No line geometry crosses the repeat cell."),
                    ({"original_grids": [{"angle": 0}]}, "Line grid 1 is malformed.")):
                with self.subTest(change=str(change)[:60]):
                    self.assertIn(message, check(dict(PAYLOAD, **change))[0])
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

    def run_tool(self, doc=None, payload=PAYLOAD, existing=None, replaces=None, guide=None, make=None, store=None, warnings=()):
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
                result = script.create_pattern(doc, {"payload": payload, "warnings": list(warnings), "notices": [], "replaces": replaces})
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
        self.assertIn("Undo removes all of this in one step.", result["log"])
        name, lines, domain, options = calls[0]
        self.assertEqual((name, len(lines), domain, options["host_orientation"]), ("Grid", 2, ((0.0, 0.0), (1.0, 1.0)), "ToHost"))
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
        result, _, calls = self.run_tool(existing=existing, replaces=9)
        self.assertEqual(result["summary"], "Updated model pattern 'Grid'")
        self.assertEqual(calls[0][3]["host_orientation"], "AsText")  # kept from the pattern it replaces

    def test_warnings_make_the_result_partial(self):
        result, _, _ = self.run_tool(warnings=["Revit will tilt 1 line."], store=lambda *a: "The drawing is too large to store.")
        self.assertEqual((result["status"], result["items"][0]["status"], result["counts"]["warn"]), ("partial", "warn", 1))
        for line in ("Revit will tilt 1 line.", "The drawing is too large to store."):
            self.assertIn(line, result["log"])


class WindowTests(unittest.TestCase):
    def window(self, script, **changes):
        window = script.PatternStudioWindow(document(), None, None)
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
                self.assertEqual(window.execute(copy.deepcopy(PAYLOAD)), {"accepted": True})
                with self.assertRaisesRegex(ValueError, "already"):
                    window.execute(PAYLOAD)
                self.assertEqual(window.validate(PAYLOAD), {"valid": True, "errors": [], "warnings": [], "notices": []})
                with mock.patch.object(script.engine, "dry_run", lambda lines, *a, **k: ([], list(range(len(lines))))):
                    self.assertIn("can't repeat any of these lines", window.validate(PAYLOAD)["errors"][0])
            self.assertEqual((window.pending["replaces"], window.doc.events), (None, []))
        text = (TEMPLATE_DIR / "pattern_studio/script.py.tmpl").read_text(encoding="utf-8")
        body = text[text.index("class PatternStudioWindow"):text.index("def original_grids")]
        self.assertNotIn("Transaction", body)
        self.assertLess(text.index("        window.show()"), text.index("result = create_pattern("))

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
                errors, warnings, notices = script.check_run(document(), PAYLOAD)
                self.assertEqual((errors, notices), (["Owned by someone else."], []))
                self.assertEqual(warnings, ["A model pattern named 'Grid' already exists, so this replaces it. Updating 'Grid' changes 2 materials."])
                _, warnings, notices = script.check_run(document(), dict(PAYLOAD, source_pattern_id=9))
                self.assertEqual((warnings, notices), ([], ["Updating 'Grid' changes 2 materials."]))  # the one that was opened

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
            window = self.window(script, uidoc=types.SimpleNamespace(ActiveView="view", Selection=types.SimpleNamespace(PickObjects=pick)))
            window.doc.GetElement = lambda key: line
            with mock.patch.object(script.reader, "_read_source", lambda doc, view, elements: {"cell_source": "bounds", "count": len(elements)}):
                self.assertEqual(window.pick_source(), {"cell_source": "bounds", "count": 1, "picked_ids": [5]})
                self.assertEqual(window.aside, 1)
                answers[:] = [sys.modules["Autodesk.Revit.Exceptions"].OperationCanceledException()]
                self.assertEqual(window.pick_source(), {"canceled": True})  # Escape on the linework is a cancel
                self.assertEqual(window.picked, [5])                         # and keeps what was picked before


if __name__ == "__main__":
    unittest.main()
