"""Copy Filters' words and rules, without Revit: the plan, the filter's look, the run's report, and the same
plan on pyRevit's IronPython engines. Adapted from the source tool's tests."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import tempfile
import types
import unittest

from formwork_engine.adapters.copy_filters import TOOL
from formwork_engine.adapters.tool_port import render_tool
from tests.support import ironpython
from tests.test_tool_ports import profile

RENDERED = {f.path.rsplit("/", 1)[-1]: f.content
            for f in render_tool(profile("bimxbert"), TOOL).files if f.path.endswith(".py")}


def load(name):
    filename = "bimxbert_filters_{}.py".format(name)
    module = types.ModuleType(filename[:-3])
    exec(compile(RENDERED[filename], filename, "exec"), module.__dict__)
    return module


planner, section, run = load("planner"), load("section"), load("run")

NOUN = section.NOUN
DOT = " · "
RUGS = {"id": 100, "name": "Rugs - Halftone"}
OWNED = {"id": 101, "name": "Furniture - Owner Supplied"}
SOURCE = {"id": 99, "name": "01 Presentation Plan", "kind": "template"}
FURNITURE_COPY = "ID1.4 Furniture Plans - Rugs - Halftone"
FLOOR = 9001    # the view family type every view here was made from
AUTO = object()


def views(first, count, label):
    return [{"id": first + i, "name": "L%02d - %s" % (i + 1, label), "sheet": None, "dependents": 0,
             "type_id": FLOOR, "type_name": "Floor Plan"} for i in range(count)]


def template(tid, name, rows=(), state="ok", owner=None, has=()):
    return {"id": tid, "name": name, "state": state, "owner": owner, "item_ids": list(has), "views": list(rows)}


def inventory(dependents=None, furniture="ID1.4 Furniture Plans"):
    templates = [
        template(1, furniture, views(11, 12, "Furniture"), has=[100]),
        template(2, "ID1.5 Power Plans", views(31, 7, "Power")),
        template(3, "03 Coordination Plan", views(41, 3, "Coordination"), state="uncontrolled"),
        template(4, "ID1.2 Ceiling Plans", views(51, 4, "Ceiling"), state="busy", owner="J. Smith"),
        template(5, "Unused"),
        template(6, "ID1.1 Construction Plans", views(201, 22, "Construction")),
    ]
    for row in templates:
        for view in row["views"]:
            view["dependents"] = (dependents or {}).get(view["id"], 0)
    return {"templates": templates, "template_names": [t["name"] for t in templates] + [SOURCE["name"]],
            "view_type_names": ["Ceiling Plan", "Floor Plan"]}


def build(sel=None, inv=None, source=AUTO, items=AUTO):
    return planner.build_plan(inventory() if inv is None else inv, SOURCE if source is AUTO else source,
                              [RUGS] if items is AUTO else items, sel or {}, section.plan_template, NOUN)


def one(sel, **kwargs):
    (operation,) = build(sel, **kwargs)["operations"]
    return operation


def some(ids, new_name=None, view_type=None):
    entry = {"scope": "some", "view_ids": list(ids), "new_name": new_name}
    if view_type is not None:
        entry["view_type"] = view_type
    return entry


ALL = {"scope": "all"}


class PlanTests(unittest.TestCase):
    def test_all_changes_the_template_and_some_makes_a_copy(self):
        change = one({"2": ALL})
        self.assertEqual((change["kind"], change["view_count"], change["adds"]), ("change", 7, [100]))
        plan = build({"1": some([14, 12, 13])})
        (new,) = plan["operations"]
        self.assertEqual((new["kind"], new["view_ids"], new["remaining_count"]), ("new", [12, 13, 14], 9))
        self.assertEqual(new["view_names"], ["L02 - Furniture", "L03 - Furniture", "L04 - Furniture"])
        self.assertEqual((new["already"], new["view_types"]), ([100], []))
        note = "ID1.4 Furniture Plans already has Rugs - Halftone; the copy sets its look to match the source."
        self.assertEqual((plan["notes"]["1"]["already"], new["text"]["lines"][-1]), (note, note))
        self.assertEqual(plan["names"], {"1": {"value": FURNITURE_COPY, "error": None, "default": True}})
        self.assertIs(plan["ready"], True)

    def test_skips_say_why_and_never_make_a_run_ready(self):
        broken = inventory()
        broken["templates"][3]["owner"] = None
        self.assertEqual(one({"4": ALL}, inv=broken)["reason"], "being edited by someone else")
        plan = build({"3": ALL, "4": ALL, "99": ALL})          # the source is dropped, not skipped
        self.assertEqual([(op["kind"], op["text"]["lines"]) for op in plan["operations"]], [
            ("skip", ["Doesn't control filters; its views keep their own."]),
            ("skip", ["Being edited by J. Smith."])])
        self.assertEqual((plan["counts"]["skipped"], plan["counts"]["templates"], plan["ready"]), (2, 0, False))
        self.assertEqual((plan["status"]["lead"], plan["primary_label"]), ("Pick at least one view template.", "Copy"))

    def test_operations_sort_by_name_without_case(self):
        inv = inventory()
        inv["templates"][5]["name"] = "alpha plans"
        plan = build({"6": ALL, "1": ALL, "5": ALL}, inv=inv)
        self.assertEqual([op["template_id"] for op in plan["operations"]], [6, 1, 5])

    def test_nothing_is_planned_without_a_source_and_an_item(self):
        sel = {"2": ALL, "1": some([12]), "4": ALL}
        for kwargs, lead in (({"source": None}, "Pick a source to start."), ({"items": []}, "Pick at least one filter.")):
            with self.subTest(lead=lead):
                plan = build(sel, **kwargs)
                self.assertEqual((plan["operations"], plan["names"], plan["notes"], plan["ready"]), ([], {}, {}, False))
                self.assertEqual((plan["status"], plan["primary_label"]), ({"lead": lead, "rest": ""}, "Copy"))

    def test_counts_status_and_button(self):
        plan = build({"2": ALL, "1": some([12, 13, 14]), "4": ALL})
        self.assertEqual(plan["counts"], {"items": 1, "templates": 2, "new": 1, "views": 10, "skipped": 1})
        self.assertEqual(plan["primary_label"], DOT.join(["Copy 1 filter", "2 templates (1 new)", "10 views"]))
        self.assertEqual(plan["status"], {"lead": "1 filter, 2 templates, 10 views.",
                                          "rest": "Each template is its own Undo step in Revit."})
        plan = build({"1": ALL, "2": ALL, "6": ALL}, items=[RUGS, OWNED])
        self.assertEqual(plan["primary_label"], DOT.join(["Copy 2 filters", "3 templates", "41 views"]))

    def test_a_change_card(self):
        both = inventory()
        both["templates"][0]["item_ids"] = [100, 101]
        lone = inventory()
        del lone["templates"][1]["views"][1:]
        lone_child = copy.deepcopy(lone)
        lone_child["templates"][1]["views"][0]["dependents"] = 1
        added = "Adds Rugs - Halftone. "
        cases = [
            ("1", None, [RUGS, OWNED], ["Adds Furniture - Owner Supplied. Rugs - Halftone is already there; its look is "
                                        "set to match the source. Its 12 views show them."]),
            ("1", both, [RUGS, OWNED], ["Rugs - Halftone and Furniture - Owner Supplied are already there; their looks "
                                        "are set to match the source. Its 12 views show them."]),
            ("2", None, [RUGS, OWNED], ["Adds Rugs - Halftone and Furniture - Owner Supplied. Its 7 views show them."]),
            ("2", lone, [RUGS], [added + "Its 1 view shows it."]),
            ("2", lone_child, [RUGS], [added + "Its 1 view and 1 dependent view show it."]),
            ("2", inventory({33: 1}), [RUGS], [added + "Its 7 views and 1 dependent view show it."]),
            ("2", inventory({31: 2, 33: 1}), [RUGS], [added + "Its 7 views and 3 dependent views show it."]),
            ("5", None, [RUGS], [added.strip(), "No views use this template yet."]),
        ]
        for tid, inv, items, lines in cases:
            with self.subTest(lines=lines):
                self.assertEqual(one({tid: ALL}, inv=inv, items=items)["text"]["lines"], lines)

    def test_a_copy_card_names_five_moving_views_and_counts_the_rest(self):
        names = ["L%02d - Construction" % i for i in range(1, 6)]
        start = "A copy of ID1.1 Construction Plans with Rugs - Halftone added. " + ", ".join(names[:4])
        for count, end in ((5, " and L05 - Construction move to it."), (6, ", L05 - Construction and 1 more move to it."),
                           (8, ", L05 - Construction and 3 more move to it.")):
            with self.subTest(count=count):
                lines = one({"6": some(range(201, 201 + count))})["text"]["lines"]
                self.assertEqual(lines[:2], [start + end,
                                             "The original and its other %d views are not changed." % (22 - count)])
        self.assertEqual(one({"2": some(range(31, 37))})["text"]["lines"][1],
                         "The original and its other 1 view are not changed.")
        both = inventory()
        both["templates"][0]["item_ids"] = [100, 101]
        lines = one({"1": some([12])}, inv=both, items=[RUGS, OWNED])["text"]["lines"]
        self.assertEqual(lines[0], "A copy of ID1.4 Furniture Plans. L02 - Furniture moves to it.")
        self.assertEqual(lines[-1], "ID1.4 Furniture Plans already has Rugs - Halftone and Furniture - Owner Supplied; "
                                    "the copy sets their looks to match the source.")

    def test_dependent_views_move_with_their_primary_and_are_named_apart(self):
        rest = "The original and its other 9 views{} are not changed."
        for counts, extra in (({}, ""), ({15: 1}, " and 1 dependent view"), ({15: 2, 20: 1}, " and 3 dependent views"),
                              ({12: 2}, "")):
            with self.subTest(counts=counts):
                op = one({"1": some([12, 13, 14])}, inv=inventory(counts))
                self.assertEqual(op["text"]["lines"][1], rest.format(extra))
                self.assertEqual(op["remaining_count"], 9 + sum(counts.values()) - op["dependent_count"])
        plan = build({"1": some([12])}, inv=inventory({12: 1, 15: 2}))
        (op,) = plan["operations"]
        self.assertEqual((op["dependent_count"], op["remaining_count"], plan["counts"]["views"]), (1, 13, 2))
        self.assertEqual(op["text"]["lines"][0], "A copy of ID1.4 Furniture Plans. L02 - Furniture and 1 dependent view "
                                                 "move to it.")
        op = one({"6": some(range(201, 208))}, inv=inventory({201: 1, 207: 1}))
        self.assertTrue(op["text"]["lines"][0].endswith("L05 - Construction, 2 more and 2 dependent views move to it."))


class NameAndSelectionTests(unittest.TestCase):
    def test_default_copy_names(self):
        for items, taken, want in ((["A"], [], "T - A"), (["A", "B", "C"], [], "T - A +2"), ([], [], "T"),
                                   (["A"], ["t - a"], "T - A (2)"), (["A"], ["T - A", "t - a (2)"], "T - A (3)")):
            with self.subTest(want=want):
                self.assertEqual(planner.default_copy_name("T", items, taken), want)

    def test_copy_name_validation(self):
        taken = ["ID1.5 Power Plans"]
        prohibited = "Names can't contain \\ : { } [ ] | ; < > ? ` ~"
        for name, error in (("  ", "Give the copy a name."), ("Plans [A]", prohibited), ("Plans\tA", prohibited),
                            ("Plans\u007fA", prohibited), ("Plans\u0085A", prohibited),
                            ("id1.5 power plans ", "A view template named 'id1.5 power plans' already exists."),
                            ("RG – Café (2) #1 & 'quotes'", None)):
            with self.subTest(name=name):
                self.assertEqual(planner.validate_copy_names({"1": name}, taken), {"1": error})
        self.assertEqual(planner.validate_copy_names({"1": "Same", "2": "same"}, taken), {
            "1": "Two copies can't share the name 'Same'.", "2": "Two copies can't share the name 'same'."})

    def test_typed_names_are_trimmed_reserved_and_block_a_bad_run(self):
        plan = build({"1": some([12]), "2": some([31], "  " + FURNITURE_COPY.lower() + " ")})
        self.assertEqual(plan["names"]["1"], {"value": FURNITURE_COPY + " (2)", "error": None, "default": True})
        self.assertEqual(plan["names"]["2"], {"value": "  " + FURNITURE_COPY.lower() + " ", "error": None,
                                              "default": False})
        self.assertEqual(plan["operations"][1]["new_name"], FURNITURE_COPY.lower())
        self.assertEqual(plan["operations"][1]["text"]["title"], FURNITURE_COPY.lower())
        plan = build({"1": some([12], "Same"), "2": some([31], "same")})
        self.assertEqual((plan["ready"], plan["status"]["lead"]), (False, "Fix the name for the copy."))

    def test_the_selection_is_cleaned(self):
        sel = {"99": ALL, "77": ALL, "x": ALL, "2": {"scope": "sideways"}, 5: {"scope": "all", "view_type": True},
               "1": some([14, 12, 12, 999], "Mine", True), "6": some(range(201, 223), view_type=True)}
        cleaned, notes = planner.normalize_selection(sel, inventory(), 99)
        self.assertEqual(cleaned, {"1": {"scope": "some", "view_ids": [12, 14], "new_name": "Mine", "view_type": True},
                                   "5": ALL, "6": ALL})
        self.assertEqual(notes, {"6": {"flipped": "That's all 22 views, so the template itself will change."}})
        self.assertEqual(planner.normalize_selection(None, inventory(), None), ({}, {}))
        cleaned, notes = planner.normalize_selection({"5": some([])}, inventory(), None)
        self.assertEqual((cleaned["5"]["scope"], notes), ("some", {}))       # no views, nothing to flip
        self.assertEqual(build({"5": some([])})["operations"], [])
        lone = inventory()
        del lone["templates"][1]["views"][1:]
        self.assertEqual(planner.normalize_selection({"2": some([31])}, lone, None), (
            {"2": ALL}, {"2": {"flipped": "That's the only view, so the template itself will change."}}))
        for sent, kept in ((None, False), (False, False), (True, True), ("true", False), (1, False)):
            with self.subTest(sent=sent):
                cleaned, _ = planner.normalize_selection({"1": some([12], view_type=sent)}, inventory(), None)
                self.assertIs(cleaned["1"]["view_type"], kept)


class ViewTypeTests(unittest.TestCase):
    LINE = "Also creates view type {} from {}, so new views of that type start with this template."

    def test_one_source_type_takes_the_copy_name(self):
        op = one({"1": some([12, 13], view_type=True)})
        self.assertEqual(op["view_types"], [{"source_type_id": FLOOR, "source_type_name": "Floor Plan",
                                             "new_type_name": FURNITURE_COPY}])
        self.assertEqual(op["text"]["lines"][2], self.LINE.format(FURNITURE_COPY, "Floor Plan"))
        unnamed = inventory()
        unnamed["templates"][0]["views"][1]["type_name"] = ""
        self.assertEqual(one({"1": some([12], "Plans", True)}, inv=unnamed)["text"]["lines"][2],
                         "Also creates view type Plans, so new views of that type start with this template.")
        self.assertNotIn("view type", " ".join(one({"1": some([12, 13])})["text"]["lines"]))

    def test_each_source_type_of_the_moving_views_gets_its_own(self):
        inv = inventory()
        rows = inv["templates"][0]["views"]
        rows[2].update(type_id=9003, type_name="Enlarged Plan")
        rows[4].update(type_id=9004, type_name="Area Plan")          # stays on the original
        op = one({"1": some([12, 13], "Rugs", True)}, inv=inv)
        self.assertEqual([(e["source_type_id"], e["new_type_name"]) for e in op["view_types"]],
                         [(9003, "Rugs - Enlarged Plan"), (FLOOR, "Rugs - Floor Plan")])
        self.assertEqual(op["text"]["lines"][2:4], [self.LINE.format("Rugs - Enlarged Plan", "Enlarged Plan"),
                                                    self.LINE.format("Rugs - Floor Plan", "Floor Plan")])
        plan = build({"1": some([12, 13], "Plans", True), "2": some([31], "Plans - Floor Plan", True)}, inv=inv)
        self.assertEqual([[e["new_type_name"] for e in op["view_types"]] for op in plan["operations"]],
                         [["Plans - Enlarged Plan", "Plans - Floor Plan"], ["Plans - Floor Plan (2)"]])

    def test_a_type_name_in_use_gets_a_suffix(self):
        inv = inventory()
        inv["view_type_names"] = ["a/c plans", "A/C PLANS (2)"]
        plan = build({"1": some([12], "A/C Plans", True)}, inv=inv)
        self.assertEqual(plan["operations"][0]["view_types"][0]["new_type_name"], "A/C Plans (3)")
        self.assertIs(plan["ready"], True)


class FingerprintTests(unittest.TestCase):
    def test_every_choice_moves_it(self):
        def of(sel, **kwargs):
            return build(sel, **kwargs)["fingerprint"]

        base = of({"1": some([12, 13])})
        self.assertRegex(base, "^[0-9a-f]{64}$")
        self.assertEqual(base, of({"1": some([13, 12], view_type=False)}))
        taken = inventory()
        taken["view_type_names"].append(FURNITURE_COPY)
        others = [of({"1": some([12])}), of({"1": some([12, 13], "Other")}), of({"1": some([12, 13], view_type=True)}),
                  of({"1": some([12, 13])}, items=[RUGS, OWNED]), of({"1": some([12, 13])}, source=dict(SOURCE, id=98)),
                  of({"1": some([12, 13], view_type=True)}, inv=taken)]
        self.assertEqual(len(set(others + [base])), len(others) + 1)

    def test_it_reads_facts_not_wording_or_order(self):
        op = {"kind": "change", "template_id": 2, "template_name": "A", "view_count": 7, "adds": [101, 100],
              "text": {"lines": ["x"]}}
        base = planner.fingerprint(99, [100, 101], [op])
        self.assertEqual(base, planner.fingerprint(99, [101, 100], [dict(op, adds=[100, 101], text={})]))
        self.assertNotEqual(base, planner.fingerprint(99, [100, 101], [dict(op, view_count=8)]))

    def test_non_ascii_text_is_escaped_one_to_one(self):
        for text, want in (("Café", "Caf\\u00e9"), ("a–b", "a\\u2013b"), ("\U0001f600", "\\ud83d\\ude00"),
                           ("x\\u00e9", "x\\\\u00e9")):
            with self.subTest(text=ascii(text)):
                self.assertEqual(planner._ascii_text(text), want)
        self.assertEqual(planner._ascii_safe({"ké": ["vé", 7, None]}), {"k\\u00e9": ["v\\u00e9", 7, None]})


class LookTests(unittest.TestCase):
    PLAIN = {"visible": True, "enabled": True, "halftone": False, "transparency": 0, "proj_line_rgb": None,
             "surface_fg_rgb": None, "cut_fg_rgb": None}

    def test_presence_splits_the_filters_in_the_callers_order(self):
        held = {"item_ids": [30, 10]}
        self.assertEqual(section.plan_template(held, [40, 30, 20, 10]), {"adds": [40, 20], "already": [30, 10]})
        self.assertEqual(section.plan_template({"item_ids": []}, [5]), {"adds": [5], "already": []})
        self.assertEqual(section.plan_template(held, []), {"adds": [], "already": []})
        self.assertEqual(held, {"item_ids": [30, 10]})

    def test_a_look_in_words(self):
        red, blue = [220, 30, 30], [40, 90, 210]
        every = {"halftone": True, "surface_fg_rgb": blue, "proj_line_rgb": red, "transparency": 50}
        cases = (
            ({}, "no change in look"), ({"halftone": True}, "halftone"), ({"proj_line_rgb": red}, "red lines"),
            ({"surface_fg_rgb": blue}, "blue fill"), ({"transparency": 50}, "50% transparent"),
            ({"cut_fg_rgb": red}, "red lines"), ({"proj_line_rgb": blue, "cut_fg_rgb": red}, "blue lines"),
            (every, "halftone, blue fill, red lines"),
            (dict(every, halftone=False), "blue fill, red lines, 50% transparent"),
            (dict(every, enabled=False), "turned off"), (dict(every, enabled=False, visible=False), "hidden"),
        )
        for changes, words in cases:
            with self.subTest(words=words, changes=changes):
                self.assertEqual(section.look_words(dict(self.PLAIN, **changes)), words)

    def test_the_nearest_named_color(self):
        cases = {(0, 0, 0): "black", (128, 128, 128): "gray", (255, 255, 255): "white", (220, 40, 40): "red",
                 (240, 140, 30): "orange", (240, 220, 40): "yellow", (50, 160, 70): "green", (40, 90, 200): "blue",
                 (130, 60, 170): "purple", (130, 85, 50): "brown", (10, 10, 10): "black", (200, 200, 200): "white",
                 (255, 0, 0): "red", (0, 0, 255): "blue", (255, 255, 0): "yellow", (0, 255, 0): "green",
                 (0, 90, 30): "black", (0, 85, 110): "green"}       # the last two are ties: the earlier color wins
        for rgb, name in cases.items():
            with self.subTest(rgb=rgb):
                self.assertEqual(section.nearest_color_name(list(rgb)), name)


def change(tid, name):
    return {"kind": "change", "template_id": tid, "template_name": name}


def new(tid, name, view_ids=(12, 13, 14), **extra):
    return dict({"kind": "new", "template_id": tid, "template_name": name, "new_name": name + " - Rugs",
                 "view_ids": list(view_ids)}, **extra)


def skip(tid, name, reason):
    return {"kind": "skip", "template_id": tid, "template_name": name, "reason": reason}


def done(op, message=None):
    """A runner's record: success, or a failure with its message."""
    return {"template_id": op["template_id"], "kind": op["kind"], "status": "failed" if message else "success",
            "message": message or "done"}


POWER, COPY = change(2, "Power"), new(1, "Furniture")
BUSY = skip(4, "Construction", "being edited by J. Smith")
OFF = skip(5, "Demolition", "doesn't control filters; its views keep their own")


class ReportTests(unittest.TestCase):
    def test_status_and_summary(self):
        ok, bad = done(COPY), done(COPY, "x")
        power, broke = done(POWER), done(POWER, "y")
        both = [COPY, POWER]
        cases = [   # operations, records, filters, stopped, error, status, summary
            (both, [ok, power], 2, False, None, "success", "Copied 2 filters to 2 templates (1 new)."),
            ([POWER], [power], 1, False, None, "success", "Copied 1 filter to 1 template."),
            (both, [ok, broke], 2, False, None, "partial", "Copied 2 filters to 1 of 2 templates; 1 failed."),
            ([BUSY, *both, OFF], [ok, power], 3, False, None, "partial",
             "Copied 3 filters to 2 templates (1 new). 2 templates skipped."),
            ([BUSY, *both], [bad, power], 1, False, None, "partial",
             "Copied 1 filter to 1 of 2 templates; 1 failed. 1 template skipped."),
            (both, [bad, broke], 2, False, None, "failed", "Nothing changed; 2 templates failed."),
            ([BUSY, POWER], [broke], 1, False, None, "failed",
             "Nothing changed; 1 template failed. 1 template skipped."),
            (both, [ok], 2, True, None, "canceled", "Stopped after 1 of 2 templates; 1 changed."),
            (both, [bad], 2, True, None, "canceled", "Stopped after 1 of 2 templates; 0 changed, 1 failed."),
            (both, [], 2, True, None, "canceled", "Stopped after 0 of 2 templates; 0 changed."),
            ([BUSY, *both], [ok], 2, True, None, "canceled",
             "Stopped after 1 of 2 templates; 1 changed. 1 template skipped."),
            ([BUSY, OFF], [], 1, False, None, "advisory", "Nothing changed; 2 templates skipped."),
            (both, [ok], 2, False, "boom", "partial", "Copied 2 filters to 1 template (1 new). 1 template not run."),
            (both, [], 2, False, "boom", "failed", "Nothing changed. 2 templates not run."),
        ]
        for operations, records, count, stopped, error, status, summary in cases:
            with self.subTest(summary=summary):
                result = run.run_result(operations, records, count, NOUN, canceled=stopped, error=error)
                self.assertEqual((result["status"], result["summary"]), (status, summary))

    def test_items_and_log_follow_the_plan(self):
        result = run.run_result([BUSY, COPY, POWER, OFF], [done(COPY), done(POWER, "Power was not changed: no")],
                                1, NOUN, notes=["Note."])
        self.assertEqual([(i["template_id"], i["status"]) for i in result["items"]],
                         [(4, "skipped"), (1, "success"), (2, "failed"), (5, "skipped")])
        self.assertEqual(result["items"][0]["message"], "Being edited by J. Smith.")
        self.assertEqual(result["log"], [
            "Note.", "Skipped: Construction: being edited by J. Smith", "Created: Furniture - Rugs (3 views moved)",
            "Failed: Power was not changed: no",
            "Skipped: Demolition: doesn't control filters; its views keep their own"])
        self.assertEqual(result["counts"], {"success": 1, "failed": 1, "skipped": 2, "not_run": 0})

    def test_a_stopped_run_names_what_never_ran(self):
        result = run.run_result([COPY, POWER], [done(COPY)], 1, NOUN, error="boom")
        self.assertEqual(result["log"][1:], ["Not run: Power", "Failed: the copy stopped unexpectedly: boom"])
        self.assertEqual(([i["template_id"] for i in result["items"]], result["counts"]["not_run"]), ([1], 1))

    def test_a_failure_line_names_the_template_once(self):
        for message, line in (("Power is being edited by J. Smith.", "Failed: Power is being edited by J. Smith."),
                              ("L02 no longer uses Power.", "Failed: Power: L02 no longer uses Power."),
                              ("Powered was not changed: no", "Failed: Power: Powered was not changed: no")):
            with self.subTest(message=message):
                self.assertEqual(run.failed_line("Power", message), line)

    def test_a_created_line_counts_what_moved_and_lists_new_view_types(self):
        for ids, dependents, moved in (((12,), None, "1 view"), ((12, 13), 0, "2 views"),
                                       ((12, 13, 14), 1, "3 views and 1 dependent view"),
                                       ((12,), 3, "1 view and 3 dependent views")):
            with self.subTest(moved=moved):
                op = new(1, "A", ids, dependent_count=dependents)
                self.assertEqual(run.run_result([op], [done(op)], 1, NOUN)["log"],
                                 ["Created: A - Rugs ({} moved)".format(moved)])
        entries = [{"source_type_name": "Enlarged Plan", "new_type_name": "A - Enlarged"},
                   {"source_type_name": "", "new_type_name": "A - Plain"}]
        op = new(1, "A", view_types=entries)
        # The planner words the same sentence for the runner's message; the two must not drift apart.
        self.assertEqual(run.run_result([op], [done(op)], 1, NOUN)["log"][1:],
                         [planner.view_type_sentence(entry, done=True) for entry in entries])
        self.assertEqual(planner.view_type_sentence(entries[0], done=True), "Also created view type A - Enlarged from "
                         "Enlarged Plan, so new views of that type start with this template.")
        self.assertEqual(len(run.run_result([op], [done(op, "A was not copied.")], 1, NOUN)["log"]), 1)

    def test_a_refusal_writes_nothing(self):
        self.assertEqual(run.refusal("Stale.", "Not run: Stale."), {
            "status": "failed", "summary": "Stale.", "log": ["Not run: Stale."], "items": [],
            "counts": {"success": 0, "failed": 0, "skipped": 0, "not_run": 0}})


class OwnershipTests(unittest.TestCase):
    """Ownership is taken from the preview's read, so a template taken since then fails by name in the runner
    instead of making the whole run stale."""

    SEL = {"1": some([11]), "2": ALL, "6": ALL}

    def inventory(self, **states):
        inv = inventory()
        for row in inv["templates"]:
            row["state"], row["owner"] = states.get("t%d" % row["id"], (row["state"], row["owner"]))
        return inv

    def print_of(self, inv):
        return build(self.SEL, inv=inv)["fingerprint"]

    def test_a_change_of_owner_alone_keeps_the_preview_good(self):
        previewed = self.inventory(t6=("busy", "J. Smith"))
        fresh = self.inventory(t2=("busy", "K. Lee"))
        fresh["templates"].append(template(7, "New since", state="busy", owner="A. Ng"))
        before = copy.deepcopy((fresh, previewed))
        overlaid = run.overlay_ownership(fresh, previewed)
        self.assertNotEqual(self.print_of(fresh), self.print_of(previewed))
        self.assertEqual(self.print_of(overlaid), self.print_of(previewed))
        states = {t["id"]: (t["state"], t["owner"]) for t in overlaid["templates"]}
        self.assertEqual((states[2], states[6], states[7]), (("ok", None), ("busy", "J. Smith"), ("busy", "A. Ng")))
        self.assertEqual((fresh, previewed), before)

    def test_any_other_change_still_makes_it_stale(self):
        moved, renamed = self.inventory(), self.inventory()
        moved["templates"][1]["views"].pop()
        renamed["templates"][5]["name"] += " (old)"
        off, on = self.inventory(t2=("uncontrolled", None)), self.inventory(t2=("busy", "K. Lee"))
        for fresh, previewed in ((moved, self.inventory()), (renamed, self.inventory()),
                                 (off, self.inventory()), (on, off)):
            overlaid = run.overlay_ownership(fresh, previewed)
            self.assertNotEqual(self.print_of(overlaid), self.print_of(previewed))
        self.assertEqual(run.overlay_ownership(on, off)["templates"][1]["state"], "busy")


# Runs inside pyRevit's engine. Its json cannot take non-ASCII text, so text comes back as code points.
ENGINE_SCRIPT = """
from __future__ import print_function
import json, sys
folder, names, blob = json.loads({data!r})
sys.path.insert(0, folder)
import bimxbert_filters_planner as planner, bimxbert_filters_section as section

def compiled(text, name):
    # Inherit no __future__ flag, as when Revit imports the file.
    try:
        compile(text, str(name), "exec", 0, True)
        return "ok"
    except SyntaxError as exc:
        return "SyntaxError line %s" % exc.lineno

def codes(text):
    return [ord(ch) for ch in text]

plan = planner.build_plan(blob[0], blob[1], blob[2], blob[3], section.plan_template, section.NOUN)
out = dict(
    compiled=dict((name, compiled(open(folder + "/" + name, "rb").read(), name)) for name in names),
    probe=compiled('print("a", end="")', "probe"),
    label=codes(plan["primary_label"]),
    names=dict((key, codes(entry["value"])) for key, entry in plan["names"].items()),
    fingerprint=plan["fingerprint"])
print({marker!r} + json.dumps(out))
"""


class EngineTests(unittest.TestCase):
    def test_rendered_python_is_ascii_or_declares_its_coding(self):
        self.assertEqual(sorted(RENDERED), ["bimxbert_filters_{}.py".format(n) for n in
                                            ("inventory", "planner", "revit", "run", "runner", "section")]
                         + ["script.py"])
        for name, content in RENDERED.items():
            with self.subTest(name=name):
                self.assertTrue(content.isascii() or b"coding: utf-8" in b"\n".join(content.splitlines()[:2]))

    def test_every_module_compiles_and_the_plan_matches_cpython(self):
        inv = inventory(furniture="ID1.4 – Café Plans")
        inv["templates"][0]["views"][1]["name"] = "L02 - Café"
        items = [{"id": 100, "name": "Rugs – Halftone"}, OWNED]
        sel = {"1": some([12, 13], view_type=True), "2": ALL, "6": some([201], "Café: –")}
        want = build(sel, inv=inv, items=items)
        self.assertIn("– Café", want["names"]["1"]["value"])
        data = json.dumps([inv, SOURCE, items, sel])
        for runtime in (ironpython.NETFX, ironpython.NETCORE):
            with self.subTest(runtime=runtime):
                available, reason = ironpython.engine_available(runtime)
                if not available:
                    self.skipTest(reason)
                with tempfile.TemporaryDirectory(prefix="formwork-filters-ipy-") as folder:
                    for name, content in RENDERED.items():
                        (Path(folder) / name).write_bytes(content)
                    script = ENGINE_SCRIPT.format(data=json.dumps([folder, sorted(RENDERED), json.loads(data)]),
                                                  marker=ironpython.RESULT_MARKER)
                    done_run = ironpython.run_script(script, runtime, timeout=90)
                self.assertEqual(done_run.returncode, 0, done_run.stdout + done_run.stderr)
                marker = ironpython.RESULT_MARKER
                ran = json.loads(next(line[len(marker):] for line in done_run.stdout.splitlines()
                                      if line.startswith(marker)))
                self.assertEqual(ran["compiled"], dict.fromkeys(RENDERED, "ok"))
                self.assertTrue(ran["probe"].startswith("SyntaxError"), ran["probe"])
                self.assertEqual(ran["label"], [ord(ch) for ch in want["primary_label"]])
                self.assertEqual(ran["names"], {key: [ord(ch) for ch in entry["value"]]
                                                for key, entry in want["names"].items()})
                self.assertEqual(ran["fingerprint"], want["fingerprint"])


if __name__ == "__main__":
    unittest.main()
