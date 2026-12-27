"""Copy Filters' window and its writing, end to end on the stand-in Revit: the tool's real Python
behind the kit's real bridge. The plan's words and the run's report have tests of their own."""

from __future__ import annotations

import json
import types
import unittest
from unittest import mock

from tests.support import revit_views
from tests.support.copy_filters import loaded
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")


class ToolCase(unittest.TestCase):
    def setUp(self):
        self.doc, self.alerts = revit_views.project(), []
        context = loaded(PROFILE, self.doc, self.alerts)
        self.script = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.open()

    def open(self):
        from bimxbert_web.bridge import Bridge
        self.window = self.script.CopyFiltersWindow(self.doc)
        self.bridge = Bridge(self.window)

    def call(self, method, **kwargs):
        """What the page gets back: the result, or the error's words as an exception."""
        reply = json.loads(self.bridge.dispatch_json(json.dumps({"id": "1", "method": method, "kwargs": kwargs})))
        if not reply["ok"]:
            raise AssertionError(reply["error"])
        return reply["result"]

    def template(self, name):
        return self.doc.named(name, True)

    def ask(self, source="Construction Plan", filters=("Demolished elements", "Furniture"), **choices):
        """The three choices, by name: {"Finish_Plan": "all"} or {"Furniture_Plan": {"views": [...], ...}}.
        The page has looked at the source's filters by the time it can make them."""
        view = self.doc.named(source)
        self.call("get_filters", source_id=view.Id.Value)
        selection = {}
        for name, choice in choices.items():
            template = self.template(name.replace("_", " "))
            if choice != "all":
                choice = dict(choice, scope="some", view_ids=[self.doc.named(v).Id.Value for v in choice["views"]])
                del choice["views"]
            selection[str(template.Id.Value)] = {"scope": "all"} if choice == "all" else choice
        return {"source_id": view.Id.Value, "item_ids": [self.doc.named(f).Id.Value for f in filters], "selection": selection}

    def start(self, **choices):
        asked = self.ask(**choices)
        plan = self.call("plan", **asked)
        self.assertTrue(plan["ready"], plan["status"])
        return self.call("execute", fingerprint=plan["fingerprint"], **asked)

    def events(self, name):
        return [event["data"] for event in self.window.sent if event["event"] == name]

    def drain(self):
        while self.window.queue:
            self.window.queue.pop(0)()
        return self.events("copy_finished")[-1]

    def looks(self, template):
        """[(filter, visible, enabled, halftone, line color)] in the template's own order."""
        return [(self.doc.GetElement(key).Name, visible, enabled, look.Halftone, look.ProjectionLineColor.Red)
                for key, visible, enabled, look in self.template(template).rows]


class ReadingTests(ToolCase):
    def test_the_page_gets_templates_in_groups_and_says_why_one_cannot_be_ticked(self):
        data = self.call("init_data")
        self.assertEqual([group["label"] for group in data["groups"]],
                         ["Floor plans", "Ceiling plans", "3D views", "Elevations, sections, and details"])
        plans = {t["name"]: t for t in data["groups"][0]["templates"]}
        self.assertEqual(list(plans), sorted(plans))
        self.assertEqual({name: t["state"] for name, t in plans.items() if t["state"] != "ok"},
                         {"Egress Plan": "busy", "Working Plan": "uncontrolled"})
        self.assertEqual(plans["Egress Plan"]["owner"], "J. Rivera")
        views = {v["name"]: v for v in plans["Furniture Plan"]["views"]}
        self.assertEqual(len(views), 4)                              # the dependent views are counted, not listed
        self.assertEqual((views["Level 2 - Furniture"]["dependents"], views["Level 2 - Furniture"]["sheet"]), (2, "A402"))
        self.assertIsNone(plans["Working Plan"]["views"][0]["sheet"])

    def test_the_sources_are_what_keeps_its_own_filters(self):
        sources = self.call("init_data")["sources"]
        self.assertEqual({v["name"]: v["reason"] for v in sources["views"]},
                         {"Level 1 - Working": "own filters", "Study - Glazing options": "no template"})
        self.assertNotIn("Finish Plan", [t["name"] for t in sources["templates"]])       # it has none to copy
        self.assertIn(("Level 1 - Construction", "Construction Plan"), [(v["name"], v["template_name"]) for v in sources["uses"]])

    def test_a_sources_filters_come_in_its_order_with_their_look_in_words(self):
        items = self.call("get_filters", source_id=self.template("Construction Plan").Id.Value)["items"]
        self.assertEqual([i["name"] for i in items], [row[0] for row in revit_views.FILTERS])
        self.assertEqual([i["words"] for i in items][:3], ["halftone, red lines", "halftone", "red fill, 40% transparent"])
        self.assertEqual((items[4]["words"], items[6]["words"], items[7]["swatch_rgb"]), ("hidden", "turned off", None))
        for gone in (None, 999999, self.doc.named("Furniture").Id.Value):                # nothing, gone, not a view
            self.assertEqual(self.call("get_filters", source_id=gone), {"items": []})


class RunTests(ToolCase):
    def test_all_changes_the_template_and_keeps_what_it_had(self):
        self.assertEqual(self.start(Demolition_Plan="all"), {"status": "started", "total": 1})
        self.assertEqual(self.doc.events, [])                         # nothing is written inside the call
        result = self.drain()
        self.assertEqual((result["status"], result["summary"]), ("success", "Copied 2 filters to 1 template."))
        # The one it had keeps its place and takes the source's look; the new one goes last.
        self.assertEqual(self.looks("Demolition Plan"),
                         [("Demolished elements", True, True, True, 220), ("Furniture", True, True, True, 0)])
        self.assertEqual(self.doc.events, ["start Copy Filters: Demolition Plan", "commit Copy Filters: Demolition Plan"])
        self.assertEqual(self.doc.modal, [True])                      # Commit answers for good

    def test_visibility_and_the_on_switch_are_part_of_the_look(self):
        self.start(filters=("Casework by others", "Coordination only"), Finish_Plan="all")
        self.drain()
        self.assertEqual([row[:3] for row in self.looks("Finish Plan")],
                         [("Casework by others", False, True), ("Coordination only", True, False)])

    def test_only_some_moves_those_views_to_a_copy(self):
        choice = {"views": ["Level 2 - Furniture"], "view_type": True, "new_name": "Furniture Plan - Demo"}
        self.start(filters=("Demolished elements",), Furniture_Plan=choice)
        result = self.drain()
        self.assertEqual(result["status"], "success")
        copy = self.template("Furniture Plan - Demo")
        moved, stayed = self.doc.named("Level 2 - Furniture"), self.doc.named("Level 1 - Furniture")
        self.assertEqual((moved.ViewTemplateId, stayed.ViewTemplateId), (copy.Id, self.template("Furniture Plan").Id))
        self.assertEqual(self.doc.named("Level 2 - Furniture - North").ViewTemplateId, copy.Id)       # dependents follow
        self.assertEqual([row[0] for row in self.looks("Furniture Plan - Demo")], ["Furniture", "Demolished elements"])
        self.assertEqual([row[0] for row in self.looks("Furniture Plan")], ["Furniture"])
        made = self.doc.named("Furniture Plan - Demo", None)
        types = [e for e in self.doc.all() if isinstance(e, revit_views.ViewFamilyType) and e._name == "Furniture Plan - Demo"]
        self.assertEqual(([t.DefaultTemplateId for t in types], made is not None), ([copy.Id], True))
        self.assertEqual(moved.type_id, self.doc.named("Floor Plan").Id)                              # no view's type changes
        self.assertEqual(len([e for e in self.doc.events if e.startswith("start")]), 1)               # one Undo step

    def test_a_template_that_fails_is_left_as_it_was_and_the_rest_go_on(self):
        self.doc.refuses[("Demolition Plan", "Furniture")] = "Revit says no."
        before = self.looks("Demolition Plan")
        self.start(Demolition_Plan="all", Finish_Plan="all")
        result = self.drain()
        self.assertEqual((result["status"], result["counts"]["success"], result["counts"]["failed"]), ("partial", 1, 1))
        self.assertIn("Failed: Demolition Plan was not changed: Furniture: Revit says no.", result["log"])
        self.assertEqual(self.looks("Demolition Plan"), before)
        self.assertEqual(len(self.looks("Finish Plan")), 2)

    def test_a_commit_revit_refuses_is_a_failure(self):
        self.doc.statuses["Copy Filters: Finish Plan"] = "RolledBack"
        self.start(Finish_Plan="all")
        result = self.drain()
        self.assertEqual((result["status"], self.looks("Finish Plan")), ("failed", []))
        self.assertIn("Revit rolled it back", result["log"][0])

    def test_a_copy_that_fails_late_takes_everything_back(self):
        kinds = len(self.doc.elements)
        with mock.patch.object(revit_views.ViewFamilyType, "Duplicate", side_effect=ValueError("No more types.")):
            self.start(filters=("Demolished elements",), Furniture_Plan={"views": ["Level 1 - Furniture"], "view_type": True})
            result = self.drain()
        self.assertEqual((result["status"], len(self.doc.elements)), ("failed", kinds))
        self.assertIn("could not be made: No more types.", result["log"][0])
        self.assertEqual(self.doc.named("Level 1 - Furniture").ViewTemplateId, self.template("Furniture Plan").Id)

    def test_what_changed_hands_after_the_preview_fails_by_name(self):
        asked = self.ask(Finish_Plan="all", Lighting_Plan="all", Interior_Elevation="all")
        plan = self.call("plan", **asked)
        self.doc.owners[self.template("Finish Plan").Id.Value] = "A. Chen"
        self.doc.updated.add(self.template("Lighting Plan").Id.Value)
        self.call("execute", fingerprint=plan["fingerprint"], **asked)
        log = self.drain()["log"]
        self.assertIn("Failed: Finish Plan is being edited by A. Chen.", log)
        self.assertIn("Failed: Lighting Plan has changed in the central model. Reload Latest, then try again.", log)
        self.assertIn("Changed: Interior Elevation", log)

    def test_a_view_type_is_copied_unless_it_is_out_of_date(self):
        choice = {"views": ["Level 1 - Furniture"], "view_type": True}
        kind = self.doc.named("Floor Plan").Id.Value
        self.doc.updated.add(kind)
        self.start(filters=("Glazing",), Furniture_Plan=choice)
        self.assertEqual(self.drain()["log"], ["Failed: Furniture Plan: The view type Floor Plan has changed in the central model. "
                                               "Reload Latest, then try again."])
        self.assertEqual(self.doc.events, [])
        self.doc.updated.clear()
        self.doc.owners[kind] = "A. Chen"                            # a copy leaves theirs alone
        self.start(filters=("Glazing",), Furniture_Plan=choice)
        self.assertEqual(self.drain()["status"], "success")

    def test_a_dependent_view_someone_has_keeps_its_primary_from_moving(self):
        choice = {"views": ["Level 2 - Furniture"]}
        asked = self.ask(filters=("Glazing",), Furniture_Plan=choice)
        plan = self.call("plan", **asked)
        self.doc.owners[self.doc.named("Level 2 - Furniture - South").Id.Value] = "A. Chen"
        self.call("execute", fingerprint=plan["fingerprint"], **asked)
        self.assertEqual(self.drain()["log"], ["Failed: Furniture Plan: Level 2 - Furniture - South is being edited by A. Chen."])
        self.assertEqual(self.doc.events, [])


class RefusalTests(ToolCase):
    def refused(self, asked, fingerprint):
        result = self.call("execute", fingerprint=fingerprint, **asked)
        self.assertEqual((result["status"], self.window.queue, self.doc.events), ("failed", [], []))
        return result["summary"]

    def test_only_the_plan_that_was_shown_can_run(self):
        asked = self.ask(Finish_Plan="all")
        self.assertIn("changed since the preview", self.refused(asked, None))               # never previewed
        shown = self.call("plan", **asked)["fingerprint"]
        self.assertIn("changed since the preview", self.refused(asked, "something else"))
        self.assertIn("changed since the preview", self.refused(self.ask(Lighting_Plan="all"), shown))
        self.doc.named("Level 1 - Finishes").template_id = self.template("Construction Plan").Id
        self.assertIn("changed since the preview", self.refused(asked, shown))              # a view moved in Revit

    def test_what_the_preview_showed_of_the_source_and_the_views_has_to_hold(self):
        def look(view):
            view.rows[0][1] = False                                    # hidden at the source now

        def weight(view):                                              # the page has no words for it, and it is copied
            view.rows[0][3].ProjectionLineWeight = 8

        def name(view):
            self.doc.named("Furniture").Name = "Loose furniture"

        def order(view):
            view.rows.reverse()                                       # filters are added in the source's order

        def views(view):                                               # one view in, one out: the count is the same
            self.doc.named("Level 1 - Finishes").template_id = view.Id
            self.doc.named("Level 1 - Construction").template_id = self.template("Finish Plan").Id

        def dependents(view):                                          # not one of the views that move
            self.doc.named("Level 3 - Furniture").add_dependent("Level 3 - Furniture - East")

        def swapped(view):                                             # one dependent of a view that moves, for another
            primary, other = self.doc.named("Level 2 - Furniture"), self.doc.named("Level 1 - Furniture")
            gone = self.doc.GetElement(primary.dependents.pop())
            gone.primary = other.Id
            primary.add_dependent("Level 2 - Furniture - West")
            other.dependents.append(gone.Id)
            other.dependents.pop()
        for change in (look, weight, name, order, views, dependents, swapped):
            with self.subTest(change=change.__name__):
                asked = self.ask(Finish_Plan="all", Furniture_Plan={"views": ["Level 2 - Furniture"]})
                shown = self.call("plan", **asked)["fingerprint"]
                saved = self.doc.snapshot()
                change(self.template("Construction Plan"))
                self.assertIn("changed since the preview", self.refused(asked, shown))
                self.doc.restore(saved)

    def test_a_new_preview_is_not_enough_when_the_filters_look_different(self):
        asked = self.ask(Finish_Plan="all")
        self.call("plan", **asked)
        self.template("Construction Plan").rows[0][1] = False
        again = self.call("plan", **asked)["fingerprint"]              # the plan's words are the same
        reply = self.call("execute", fingerprint=again, **asked)
        self.assertEqual((reply["status"], reply["stale"]), ("failed", True))       # the page reads everything again
        self.call("get_filters", source_id=asked["source_id"])
        self.assertEqual(self.call("execute", fingerprint=self.call("plan", **asked)["fingerprint"], **asked)["status"], "started")

    def test_the_page_can_only_send_choices(self):
        good = self.ask(Finish_Plan="all", Furniture_Plan={"views": ["Level 1 - Furniture"], "new_name": "Copy", "view_type": True})
        some = str(self.template("Furniture Plan").Id.Value)
        self.assertTrue(self.call("plan", **good)["ready"])
        for change in ({"source_id": 1015.7}, {"source_id": True}, {"source_id": "1015"}, {"source_id": -1}, {"source_id": 10 ** 25}, {"item_ids": [1007.9]}, {"item_ids": "10"},
                       {"selection": []}, {"selection": {"x": {"scope": "all"}}}, {"selection": {str(2 ** 63): {"scope": "all"}}},
                       {"selection": {some: "all"}}, {"selection": {some: {"scope": "every"}}},
                       {"selection": {some: {"scope": "some", "view_ids": None}}}, {"selection": {some: {"scope": "some", "view_ids": [1.5]}}},
                       {"selection": {some: {"scope": "some", "view_ids": [], "new_name": 123}}},
                       {"selection": {some: {"scope": "some", "view_ids": [], "view_type": "yes"}}}):
            with self.subTest(change=change):
                for method in ("plan", "execute"):
                    with self.assertRaisesRegex(AssertionError, "page sent"):
                        self.call(method, **dict(good, **change))
        with self.assertRaisesRegex(AssertionError, "page sent"):
            self.call("get_filters", source_id=1015.7)

    def test_a_plan_that_is_not_ready_says_what_is_missing(self):
        asked = dict(self.ask(Finish_Plan="all"), item_ids=[])
        self.assertEqual(self.refused(asked, self.call("plan", **asked)["fingerprint"]), "Pick at least one filter.")

    def test_a_closed_or_switched_project_is_left_alone(self):
        asked = self.ask(Finish_Plan="all")
        shown = self.call("plan", **asked)["fingerprint"]
        self.script.revit.doc = revit_views.Document("Other")
        self.assertIn("Go back to 'Harbor Library'", self.refused(asked, shown))
        self.doc.IsValidObject = False
        self.assertIn("is closed", self.refused(asked, shown))

    def test_the_tool_needs_a_document_it_can_change(self):
        with mock.patch.object(self.script, "CopyFiltersWindow") as window:
            self.doc.IsReadOnly = True
            self.script.main()
            self.assertIn("editable document", self.alerts[0])
            window.assert_not_called()
            self.doc.IsReadOnly = False
            self.script.main()
            window.assert_called_once_with(self.doc)


class StopTests(ToolCase):
    def begin(self):
        self.start(Building_Section="all", Finish_Plan="all", Lighting_Plan="all")
        self.window.queue.pop(0)()                                    # the first template is written

    def test_stop_lands_between_two_templates(self):
        self.begin()
        self.assertEqual(self.events("copy_progress"), [{"done": 1, "total": 3, "label": "Copying filters 1 / 3", "status": "success",
                                                        "template_id": self.template("Building Section").Id.Value}])
        for method in ("init_data", "plan", "execute"):
            with self.assertRaisesRegex(AssertionError, "still copying"):
                self.call(method)
        self.call("cancel")
        result = self.drain()
        self.assertEqual((result["status"], result["summary"]), ("canceled", "Stopped after 1 of 3 templates; 1 changed."))
        self.assertEqual(result["log"][1:], ["Not run: Finish Plan", "Not run: Lighting Plan"])
        self.assertEqual((self.looks("Finish Plan"), len(self.looks("Building Section"))), ([], 3))

    def test_closing_during_a_run_stops_it_and_the_window_stays(self):
        self.begin()
        for close in (self.window.Close, lambda: self.call("close_window")):
            close()
            self.assertFalse(self.window.closed)
        self.assertEqual(len(self.events("copy_stopping")), 2)
        self.assertEqual(self.drain()["status"], "canceled")
        self.window.Close()
        self.assertFalse(self.window.closed)                          # the page is asked again, as at any other time
        self.call("close_window")
        self.assertTrue(self.window.closed)

    def test_a_run_ends_when_its_window_or_its_project_goes_away(self):
        self.begin()
        self.window._disposed = True                                  # closed without being asked, as when Revit shuts it
        while self.window.queue:
            self.window.queue.pop(0)()
        self.assertEqual((self.looks("Finish Plan"), self.events("copy_finished")), ([], []))
        self.assertIn("Stopped after 1 of 3 templates; 1 changed.", self.alerts[0])               # nobody is left to show it

        self.open()
        self.start(Finish_Plan="all", Lighting_Plan="all")
        self.window.queue.pop(0)()
        self.script.revit.doc = revit_views.Document("Other")
        result = self.drain()
        self.assertEqual((result["status"], result["counts"]["not_run"], self.looks("Lighting Plan")), ("partial", 1, []))
        self.assertIn("Go back to 'Harbor Library'", result["log"][-1])

    def test_a_copy_whose_dependents_changed_during_the_run_fails(self):
        self.start(filters=("Glazing",), Finish_Plan="all", Furniture_Plan={"views": ["Level 2 - Furniture"]})
        self.window.queue.pop(0)()
        self.doc.named("Level 2 - Furniture").add_dependent("Level 2 - Furniture - East")
        self.assertIn("Failed: Furniture Plan: The dependent views of the views to move changed since the preview.", self.drain()["log"])
        self.assertEqual(self.doc.named("Level 2 - Furniture").ViewTemplateId, self.template("Furniture Plan").Id)

    def test_a_page_that_started_over_during_a_run_is_not_the_only_one_told(self):
        self.begin()
        with self.assertRaisesRegex(AssertionError, "still copying"):
            self.call("init_data")                                    # WebView2 failed, and the host loaded the page again
        self.assertEqual(self.drain()["status"], "success")
        self.assertIn("Copied 2 filters to 3 templates.", self.alerts[0])
        self.start(Demolition_Plan="all")
        self.drain()
        self.assertEqual(len(self.alerts), 1)

    def test_a_result_the_page_cannot_take_is_shown_another_way(self):
        self.start(Finish_Plan="all")
        with mock.patch.object(self.window, "post_event", side_effect=RuntimeError("The page is gone.")):
            while self.window.queue:
                self.window.queue.pop(0)()
        self.assertEqual(len(self.alerts), 1)
        self.assertIn("Copied 2 filters to 1 template.", self.alerts[0])
        self.assertIn("Changed: Finish Plan", self.alerts[0])

    def test_escape_stops_a_run_unless_the_activity_drawer_is_open(self):
        def press(key="Escape"):
            self.window._on_preview_key_down(self.window, types.SimpleNamespace(Key=key, Handled=False))
            return self.window.asked, len(self.events("copy_stopping"))
        self.assertEqual(press(), (1, 0))                             # no run: the page's, as in any tool
        self.begin()
        self.call("drawer", is_open=True)
        self.assertEqual(press(), (2, 0))                             # the page closes the drawer, and says so
        self.call("drawer", is_open=False)
        self.assertEqual(press("Tab"), (3, 0))
        self.assertEqual(press(), (3, 1))
        self.assertEqual(self.drain()["status"], "canceled")

    def test_a_stop_belongs_to_one_run(self):
        self.begin()
        self.call("cancel")
        self.drain()
        self.start(Finish_Plan="all")
        self.assertEqual(self.drain()["status"], "success")

    def test_a_run_always_ends_even_when_it_breaks(self):
        self.start(Finish_Plan="all", Lighting_Plan="all")
        with mock.patch.object(self.window, "_write", side_effect=RuntimeError("Broken.")):
            result = self.drain()
        self.assertEqual((result["status"], result["counts"]["not_run"]), ("failed", 2))
        self.assertIn("Failed: the copy stopped unexpectedly: Broken.", result["log"])
        self.start(Finish_Plan="all")
        with mock.patch.object(self.script.copy_run, "run_result", side_effect=KeyError("counts")):
            result = self.drain()
        self.assertEqual((result["status"], result["counts"]["success"]), ("partial", 1))
        self.assertIn("could not report", result["summary"])
        self.assertTrue(self.call("init_data")["groups"])             # and the window is ready for the next one

    def test_a_run_that_cannot_start_leaves_the_window_ready(self):
        with mock.patch.object(self.window.Dispatcher, "BeginInvoke", side_effect=RuntimeError("No dispatcher.")):
            with self.assertRaisesRegex(AssertionError, "No dispatcher"):
                self.start(Finish_Plan="all")
        self.start(Finish_Plan="all")
        self.assertEqual(self.drain()["status"], "success")


if __name__ == "__main__":
    unittest.main()
