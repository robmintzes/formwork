# SPDX-License-Identifier: MIT
"""3D by Workset and 3D by Scope Box, end to end on the stand-in Revit: reading the project, the window's calls and the run. What only
Revit can answer is in the live lists at the end of the two guides."""

from __future__ import annotations

import json
import types
import unittest
from unittest import mock

from tests.support import revit_3d as revit
from tests.support.views_3d import SCOPE_BOX, WORKSET, loaded
from tests.test_tool_ports import profile

PROFILE = profile("bimxbert")
COORDINATION = "03-Coordination\x1f03-Coordination 3D"
FOLDER = {"View Category": "03-Coordination", "View SubCategory": "03-Coordination 3D"}


class ToolCase(unittest.TestCase):
    tool = WORKSET

    def setUp(self):
        self.use(revit.project())

    def use(self, doc):
        self.doc, self.alerts = doc, []
        context = loaded(PROFILE, self.tool, doc, self.alerts)
        self.script = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.window = self.script.Views3DWindow(doc)
        self.init = self.window.init_data()
        self.before = [view.Name for view in doc.views()]

    def state(self, *names, **more):
        ids = {source["name"]: source["id"] for source in self.init["sources"]}
        return dict(self.init["state"], checked=[ids[name] for name in names], **more)

    def rows(self, **more):
        return {row["source"]: row for row in self.window.preview(self.state(**more))["rows"]}

    def apply(self, *names, **more):
        return self.window.apply(self.window.preview(self.state(*names, **more))["revision"])

    def go_on(self, steps=1000):
        while self.window.queue and steps:
            self.window.queue.pop(0)()
            steps -= 1

    def run_(self, *names, **more):
        """The report of a whole run."""
        self.assertIn("started", self.apply(*names, **more))
        self.go_on()
        self.assertEqual(self.window.events[-1][0], "views_finished")
        return self.window.events[-1][1]

    def reasons(self, report):
        return [(row["source"], row["reason"]) for row in report["rows"]]

    def new(self):
        return {view.Name: view for view in self.doc.views() if view.Name not in self.before}

    def kind(self, name):
        return next(each for each in self.init["types"] if each["name"] == name)["id"]


class ReadTests(ToolCase):
    def test_what_the_window_starts_with(self):
        init = self.init
        self.assertEqual((init["title"], init["tool"]["kind"], init["tool"]["title"]), ("Harbor Library", "workset", "3D by Workset"))
        self.assertEqual([(each["name"], each["detail"]) for each in init["sources"]],
                         [("Architecture", "Open"), ("Interiors", "Open"), ("Links", "Closed"), ("Möbel", "Open"), ("Shared Levels and Grids", "Open")])
        self.assertEqual([(each["name"], each["template"]) for each in init["types"]], [("02 - 3D View Coordination", "3D Coordination"), ("3D View", ""), ("Presentation 3D", "")])
        self.assertEqual((init["levels"], [(each["name"], each["views"], each["views_3d"]) for each in init["folders"]]), (["View Category", "View SubCategory"], [
            ("01-Documentation / Floor Plans", 3, 0), ("02-Presentation / 02-Presentation 3D", 1, 1), ("03-Coordination / ???", 1, 1), ("03-Coordination / 03-Coordination 3D", 2, 2)]))
        self.assertEqual(init["state"], {"checked": [], "prefix": "3D WORKSET - ", "type": self.kind("02 - 3D View Coordination"), "folder": COORDINATION})
        json.dumps(init)

    def test_sheets_templates_and_other_things_have_no_folder_to_offer(self):
        names = [each["name"] for each in self.init["folders"]]
        self.assertNotIn("Sheets / ???", names)
        self.assertNotIn("03-Coordination / Plans", names)

    def test_a_project_browser_that_is_not_sorted_by_a_text(self):
        for sorted_by in ([], [revit.VIEW_TYPE], [revit.ParameterElement(self.doc, "Number", is_text=False)]):
            self.doc.sorted_by = sorted_by
            init = self.window.init_data()
            self.assertEqual((init["levels"], init["folders"], init["state"]["folder"]), ([], [], ""))
        report = self.run_("Links", folder="")
        self.assertEqual((report["status"], self.new()["3D WORKSET - Links"].texts), ("success", {"View SubCategory": "03-Working"}), "as the view template left it")

    def test_a_text_that_sorts_twice_counts_once(self):
        self.doc.sorted_by.insert(1, self.doc.sorted_by[0])
        self.assertEqual(self.window.init_data()["levels"], ["View Category", "View SubCategory"])

    def test_views_without_that_text_or_that_are_left_out(self):
        asked = []
        self.doc.leaves_out = lambda view: asked.append(view.Name) or view.Name != "Working"
        with mock.patch.object(revit.BrowserOrganization, "GetFolderItems", autospec=True, side_effect=self._only("Working")):
            self.assertEqual(self.window.init_data()["levels"], ["View Category", "View SubCategory"], "asked of a view that is shown")
        self.doc.leaves_out = lambda view: True
        self.assertEqual(self.window.init_data()["levels"], ["View Category", "View SubCategory"], "or of any")
        self.doc.leaves_out = lambda view: False
        with mock.patch.object(revit.BrowserOrganization, "GetFolderItems", autospec=True, side_effect=self._only("Working")):
            self.assertEqual(self.window.init_data()["levels"], ["View Category", "View SubCategory"], "one that is in no folder can't tell")
        real, self.doc.leaves_out = revit.BrowserOrganization.GetFolderItems, lambda view: view.Name != "Working"
        with mock.patch.object(revit.BrowserOrganization, "GetFolderItems",
                               lambda organization, key: real(organization, key)[:2 if self.doc.GetElement(key).Name == "Working" else 1]):
            self.assertEqual(self.window.init_data()["levels"], ["View Category", "View SubCategory"], "one that is shown knows better")

    def _only(self, name):
        real = revit.BrowserOrganization.GetFolderItems
        return lambda organization, key: real(organization, key) if self.doc.GetElement(key).Name == name else []

    def test_a_project_browser_that_cannot_be_read(self):
        self.doc.browser_fails = "Not now."
        init = self.window.init_data()
        self.assertEqual((init["levels"], init["folders"], len(init["sources"])), ([], [], 5))
        report = self.run_("Links", folder="")
        self.assertEqual((report["status"], report["rows"][0]["where"], report["rows"][0]["note"]),
                         ("success", "", "Revit does not say where it is in the Project Browser."))
        self.assertEqual(report["rows"][0]["reason"], "", "it is there all the same")
        self.assertTrue(any("can't be read" in line for line in self.script.logged))

    def test_names_that_are_there(self):
        revit.View3D(self.doc, "3d workset - LINKS", self.doc.types[0], FOLDER)
        revit.View(self.doc, "3D WORKSET - Interiors", texts=FOLDER)                    # a plan can have the same name
        revit.View3D(self.doc, "3D WORKSET - Architecture", template=True)              # and a view template, too
        self.window.project = None
        rows = self.rows()
        self.assertEqual((rows["Links"]["status"], rows["Links"]["where"]), ("there", "Views (Coordination) > 03-Coordination > 03-Coordination 3D > 3D View"))
        self.assertEqual([rows[name]["status"] for name in ("Interiors", "Architecture", "Möbel")], ["new"] * 3)
        self.assertEqual(self.rows(prefix="New ")["Links"]["status"], "new")

    def test_the_project_browser_is_only_asked_for_what_the_list_names(self):
        for number in range(300):
            revit.View3D(self.doc, "Other {}".format(number), self.doc.types[0], FOLDER)
        revit.View3D(self.doc, "3D WORKSET - Links", self.doc.types[0], FOLDER)
        real, asked = revit.BrowserOrganization.GetFolderItems, []
        with mock.patch.object(revit.BrowserOrganization, "GetFolderItems", lambda organization, key: asked.append(key.Value) or real(organization, key)):
            self.window.init_data()
            for prefix in ("3D WORKSET - ", "3D WORKSET -", "3D WORKSET - "):
                self.rows(prefix=prefix)
        self.assertEqual(len(asked), 2, "one to learn how it is sorted, and the one that is there")
        self.doc.views()[-1].texts = {"View Category": "Moved"}
        self.window.project_changed(None, types.SimpleNamespace(GetDocument=lambda: self.doc))
        self.assertEqual(self.rows()["Links"]["where"], "Views (Coordination) > Moved > ??? > 3D View")

    def test_the_view_template_is_there_until_the_view_has_its_settings(self):
        seen, real = [], revit.Document.Regenerate
        with mock.patch.object(revit.Document, "Regenerate", lambda doc: seen.append([view._template != revit.NONE for view in doc.views()][-1]) or real(doc)):
            self.run_("Links")
        self.assertEqual(seen, [True, False])

    def test_the_list_may_be_old(self):
        self.assertFalse(self.window.preview(self.state())["old"])
        self.doc.worksets[0].Name = "Walls"
        self.assertFalse(self.window.preview(self.state())["old"], "nobody has said that anything changed")
        for args, old in ((types.SimpleNamespace(GetDocument=lambda: revit.Document("Other")), False), (types.SimpleNamespace(GetDocument=lambda: self.doc), True)):
            self.window.project_changed(None, args)
            self.assertEqual(self.window.preview(self.state())["old"], old)
        self.window.init_data()
        self.assertFalse(self.window.preview(self.state())["old"])


class WorksetTests(ToolCase):
    def test_each_view_shows_its_own_workset(self):
        report = self.run_("Links", "Architecture")
        self.assertEqual((report["status"], report["summary"], report["why"], report["left"]), ("success", "Made 2 views", "", []))
        self.assertEqual([(row["name"], row["reason"], row["where"], row["note"]) for row in report["rows"]], [
            (name, "", "Views (Coordination) > 03-Coordination > 03-Coordination 3D > 02 - 3D View Coordination", "") for name in ("3D WORKSET - Architecture", "3D WORKSET - Links")])
        made = self.new()
        self.assertEqual({name: view.worksets for name, view in made.items()}, {
            "3D WORKSET - Architecture": {1: "Visible", 2: "Hidden", 3: "Hidden", 4: "Hidden", 5: "Hidden"},
            "3D WORKSET - Links": {1: "Hidden", 2: "Hidden", 3: "Hidden", 4: "Hidden", 5: "Visible"}})
        for view in made.values():
            self.assertEqual((view.texts, view.ViewTemplateId, view.type_id, view.IsSectionBoxActive), (FOLDER, revit.NONE, self.doc.types[1].Id, False))
        self.assertEqual([event for event in self.doc.events if event.startswith("commit")],
                         ["commit 3D by Workset: 3D WORKSET - Architecture", "commit 3D by Workset: 3D WORKSET - Links"], "each is one step to undo")
        self.assertEqual(self.rows()["Links"]["status"], "there")

    def test_what_is_there_stays_as_it_is(self):
        def look():
            return [(each._name, dict(getattr(each, "texts", {})), dict(getattr(each, "worksets", {})), getattr(each, "_template", None)) for each in self.doc.all()]
        before = look()
        self.run_("Links", "Möbel")
        self.assertEqual(look()[:len(before)], before)
        self.assertEqual(len(look()), len(before) + 2)

    def test_the_progress_and_the_end(self):
        self.assertEqual(self.apply("Links", "Architecture"), {"started": 2})
        self.assertEqual((self.window.events, len(self.window.queue)), ([], 1))
        self.go_on(1)
        self.assertEqual((self.window.events, self.new()), ([("views_progress", {"done": 0, "total": 2, "name": "3D WORKSET - Architecture"})], {}), "said before it is made")
        self.go_on(1)
        self.assertEqual((self.window.events[-1][1]["done"], list(self.new())), (1, ["3D WORKSET - Architecture"]))
        for call in (self.window.init_data, lambda: self.window.preview(self.state()), lambda: self.window.apply(1)):
            with self.assertRaisesRegex(ValueError, "Views are being made"):
                call()
        self.go_on()
        self.assertEqual([event for event, _ in self.window.events], ["views_progress", "views_progress", "views_finished"])
        self.assertEqual(self.window.queue, [])
        self.window.preview(self.state())

    def test_stop(self):
        self.apply("Links", "Architecture", "Möbel")
        self.go_on(2)
        self.assertEqual(self.window.stop(), {"stopping": True})
        self.go_on()
        report = self.window.events[-1][1]
        self.assertEqual((report["status"], report["summary"], report["left"], list(self.new())), ("stopped", "Made 1 of 3 views", [
            {"id": "workset-5", "name": "3D WORKSET - Links"}, {"id": "workset-4", "name": "3D WORKSET - Möbel"}], ["3D WORKSET - Architecture"]))
        self.assertEqual(self.run_("Links", "Möbel")["status"], "success", "the next run isn't stopped")

    def test_a_page_that_is_gone(self):
        self.apply("Links", "Architecture")
        self.window.deaf = True
        self.go_on()
        self.assertEqual((len(self.new()), self.window.steps), (0, None), "nobody can press Stop")

    def test_a_window_that_is_closed(self):
        self.apply("Links", "Architecture")
        self.go_on(2)
        self.window._disposed = True
        self.go_on()
        self.assertEqual((len(self.new()), self.window.steps, self.window.queue), (1, None, []))

    def test_revit_refuses_one(self):
        self.doc.refuses = {"3D WORKSET - Links": "Name must be unique.\nAt line 1"}
        report = self.run_("Links", "Architecture", "Möbel")
        self.assertEqual((report["status"], report["summary"]), ("partial", "Made 2 of 3 views"))
        self.assertEqual(self.reasons(report), [("Architecture", ""), ("Links", "Revit refused: Name must be unique."), ("Möbel", "")])
        self.assertEqual(len(self.new()), 2, "nothing is left of the one that was refused")

    def test_a_view_that_does_not_become_what_it_should_is_taken_back(self):
        def one(reason, **state):
            report = self.run_("Links", **state)
            self.assertEqual((report["status"], report["summary"], self.reasons(report)), ("failed", "No view was made", [("Links", reason)]))
            self.assertEqual(self.new(), {})
        self.doc.shows_all = True
        one("Revit did not keep which worksets the view shows.")
        real = revit.View3D.SetWorksetVisibility
        with mock.patch.object(revit.View3D, "SetWorksetVisibility", lambda view, key, value: real(view, key, value) if value == "Visible" else None):
            self.doc.shows_all = False
            one("Revit did not keep which worksets the view shows.")        # the others go by the project's setting, which shows them
        self.doc.shows_all = False
        self.doc.forgets = ("View Category",)
        one("Revit did not keep View Category of the view.")
        self.doc.forgets = ()
        self.doc.locked = ("View SubCategory",)
        one("Revit would not set View SubCategory of the view.")
        self.doc.locked, self.doc.read_only = (), ("View Category",)
        one("Revit would not set View Category of the view.")
        self.doc.read_only = ()
        with mock.patch.object(revit.View3D, "Name", property(lambda view: view._name, lambda view, value: None)):
            report = self.run_("Links")
            self.assertRegex(report["rows"][0]["reason"], r"^Revit called the view 3D View \d+\.$")
        with mock.patch.object(revit.View3D, "ViewTemplateId", property(lambda view: view._template, lambda view, value: None)):
            one("Revit would not take the view template off the view.", folder="")

    def test_an_error_when_revit_commits(self):
        name = "3D by Workset: 3D WORKSET - Links"
        self.doc.failures = [(name, ("Error", "Can't regenerate."))]
        self.assertEqual(self.reasons(self.run_("Links", "Möbel")), [("Links", "Revit took the change back: Can't regenerate."), ("Möbel", "")])
        self.doc.failures = [(name, ("Warning", "Something overlaps."))]
        report = self.run_("Links")
        self.assertEqual((report["status"], report["rows"][0]["note"]), ("success", "Revit warns: Something overlaps."))

    def test_a_break_in_one_view_costs_the_others_nothing(self):
        real = revit.View3D.CreateIsometric

        def create(doc, key, count=[0]):
            count[0] += 1
            if count[0] == 1:
                real(doc, key)
                raise RuntimeError("It broke.")
            return real(doc, key)
        with mock.patch.object(revit.View3D, "CreateIsometric", staticmethod(create)):
            report = self.run_("Links", "Architecture")
        self.assertEqual(self.reasons(report), [("Architecture", "Revit stopped the change: It broke."), ("Links", "")])
        self.assertEqual(list(self.new()), ["3D WORKSET - Links"])

    def test_nobody_knows_what_is_left(self):
        self.doc.refuses = {"3D WORKSET - Links": "No."}
        db = __import__("sys").modules["Autodesk.Revit.DB"]
        with mock.patch.object(db.Transaction, "RollBack", lambda transaction: "Pending"):
            report = self.run_("Links", "Architecture", "Möbel")
        self.doc.IsModifiable = False
        self.assertEqual((report["status"], report["summary"], [each["name"] for each in report["left"]]), ("unsure", "Made 1 of 3 views", ["3D WORKSET - Möbel"]))
        self.assertIn("Revit did not confirm", report["why"])
        self.assertEqual(self.reasons(report), [("Architecture", ""), ("Links", "Something of this view may be left.")])

    def test_the_project_is_left_in_the_middle(self):
        self.apply("Links", "Architecture", "Möbel")
        self.go_on(2)
        self.script.revit.doc = revit.Document("Other")
        self.go_on()
        report = self.window.events[-1][1]
        self.assertEqual((report["status"], report["summary"], report["why"], len(report["left"])),
                         ("partial", "Made 1 of 3 views", "Another project is active in Revit. Go back to Harbor Library to go on.", 2))

    def test_a_workset_or_a_type_that_goes_in_the_middle(self):
        self.apply("Links", "Architecture", "Möbel")
        self.go_on(2)
        self.doc.worksets = [each for each in self.doc.worksets if each.Name != "Links"]
        self.go_on(1)
        self.doc.elements.pop(self.doc.types[1].Id.Value)
        self.go_on()
        self.assertEqual(self.reasons(self.window.events[-1][1]), [("Architecture", ""), ("Links", "It is no longer there."), ("Möbel", "The 3D view type is no longer there.")])
        self.assertEqual(len(self.new()), 1)

    def test_a_text_of_the_views_that_goes_in_the_middle(self):
        self.apply("Links", "Architecture")
        self.go_on(2)
        self.doc.elements.pop(self.doc.sorted_by[1].Id.Value)
        self.doc.sorted_by = self.doc.sorted_by[:1]
        self.go_on()
        self.assertEqual(self.reasons(self.window.events[-1][1]), [("Architecture", ""), ("Links", "Revit would not set View SubCategory of the view.")])

    def test_a_workset_that_gets_another_name_in_the_middle(self):
        self.apply("Links", "Architecture")
        self.go_on(2)
        self.doc.worksets[4].Name = "RVT"
        self.go_on()
        self.assertEqual(self.reasons(self.window.events[-1][1]), [("Architecture", ""), ("Links", "It is called RVT now.")])

    def test_a_view_that_the_project_browser_leaves_out(self):
        self.doc.leaves_out = lambda view: view.Name.startswith("3D WORKSET")
        for items in (None, lambda organization, key: [], mock.Mock(side_effect=revit.BadArgument("Not in the browser."))):
            with mock.patch.object(revit.BrowserOrganization, "GetFolderItems", items or revit.BrowserOrganization.GetFolderItems):
                row = self.run_("Links", prefix="3D WORKSET {} ".format(len(self.new())), folder="")["rows"][0]
            self.assertEqual((row["where"], row["note"]), ("", "The Project Browser leaves this view out now, because of its filter."))

    def test_a_project_browser_that_shows_no_3d_views(self):
        """Revit may name no folders for what the filter leaves out, and a big project has hundreds of 3D views."""
        for number in range(205):
            revit.View3D(self.doc, "Coordination {}".format(number), self.doc.types[0], FOLDER)
        self.doc.leaves_out = lambda view: view.ViewType == "ThreeD"
        items = revit.BrowserOrganization.GetFolderItems
        with mock.patch.object(revit.BrowserOrganization, "GetFolderItems",
                               lambda organization, key: [] if self.doc.leaves_out(self.doc.GetElement(key)) else items(organization, key)):
            self.assertEqual(self.window.init_data()["levels"], ["View Category", "View SubCategory"])

    def test_views_of_assemblies_are_none_of_these(self):
        view = revit.View3D(self.doc, "3D WORKSET - Links", self.doc.types[0], {"View Category": "Assembly"})
        view.IsAssemblyView = True
        self.doc.elements = dict([(1, self.doc.elements.pop(view.Id.Value))] + list(self.doc.elements.items()))     # the first one there is
        view.Id = revit.ElementId(1)
        walk = revit.View3D(self.doc, "3D WORKSET - Interiors", self.doc.types[0], FOLDER)
        walk.ViewType = "Walkthrough"
        before, init = self.init["folders"], self.window.init_data()
        self.assertEqual((init["levels"], len(init["folders"])), (["View Category", "View SubCategory"], 4))
        self.assertEqual([each["views_3d"] for each in init["folders"]], [each["views_3d"] for each in before], "a walkthrough isn't a 3D view")
        self.assertEqual(sum(each["views"] for each in init["folders"]), sum(each["views"] for each in before) + 1)
        self.assertEqual([self.rows()[name]["status"] for name in ("Links", "Interiors")], ["new", "new"])

    def test_folders_that_come_from_a_sheet(self):
        """Since 2026, the Project Browser can sort a view by a parameter of its sheet or its level."""
        self.doc.paths = True
        self.assertEqual(self.window.init_data()["levels"], ["View Category", "View SubCategory"])
        self.doc.of_sheets = self.doc.sorted_by[:1]
        init = self.window.init_data()
        self.assertEqual((init["levels"], init["state"]["folder"]), (["View SubCategory"], "03-Coordination 3D"))

    def test_the_window_never_stays_locked(self):
        revision = self.window.preview(self.state("Links", "Möbel"))["revision"]
        with mock.patch.object(self.window.Dispatcher, "BeginInvoke", side_effect=RuntimeError("Not now.")), self.assertRaisesRegex(RuntimeError, "Not now."):
            self.window.apply(revision)
        self.assertEqual((self.window.steps, self.window.events), (None, []))
        self.assertIn("started", self.apply("Links", "Möbel"))
        self.go_on(1)
        with mock.patch.object(self.window.Dispatcher, "BeginInvoke", side_effect=RuntimeError("Not now.")):
            self.go_on()
        report = self.window.events[-1][1]
        self.assertEqual((self.window.events[-1][0], report["status"], report["summary"], report["why"], len(report["left"])),
                         ("views_finished", "partial", "Made 1 of 2 views", "Not now.", 1))
        self.window.init_data()

    def test_a_text_that_the_view_template_has_set_already(self):
        self.doc.template.texts = {"View Category": "03-Coordination", "View SubCategory": "03-Coordination 3D"}
        self.assertEqual((self.run_("Links")["status"], self.new()["3D WORKSET - Links"].texts), ("success", FOLDER))

    def test_another_folder_type_and_name(self):
        report = self.run_("Möbel", folder="03-Coordination\x1f", type=self.kind("02 - 3D View Coordination"), prefix="WS ")
        view = self.new()["WS Möbel"]
        self.assertEqual((view.texts, report["rows"][0]["where"]), ({"View Category": "03-Coordination", "View SubCategory": ""},
                                                                     "Views (Coordination) > 03-Coordination > ??? > 02 - 3D View Coordination"), "what the template left there goes")
        self.run_("Möbel", folder="", type=self.kind("Presentation 3D"), prefix="P ")
        self.assertEqual((self.new()["P Möbel"].texts, self.new()["P Möbel"].type_id), ({}, self.doc.types[2].Id))


class ChangeTests(ToolCase):
    def test_nothing_is_made_when_something_changed(self):
        for change, what in ((lambda: revit.View3D(self.doc, "3D WORKSET - Links"), [{"name": "Links", "what": "There is a 3D view with this name."}]),
                             (lambda: setattr(self.doc.worksets[4], "Name", "RVT Links"), [{"name": "Links", "what": "It is called RVT Links now."}])):
            self.window.init_data()
            shown = self.window.preview(self.state("Links", prefix="3D WORKSET - " if "3D view" in what[0]["what"] else "Other - "))
            change()
            self.assertEqual(self.window.apply(shown["revision"]), {"changed": what})
            self.assertEqual((self.window.queue, self.window.steps), ([], None))
            with self.assertRaisesRegex(ValueError, "The list has changed"):
                self.window.apply(shown["revision"])
        self.assertEqual([event for event in self.doc.events if event.startswith("start")], [])

    def test_no_more_is_made_than_the_button_said(self):
        there = revit.View3D(self.doc, "3D WORKSET - Links")
        self.window.init_data()
        shown = self.window.preview(self.state("Links", "Möbel"))
        self.assertEqual(shown["primary"]["label"], "Create 1 view")
        there._name = "Something else"
        self.assertEqual(self.window.apply(shown["revision"]), {"changed": [{"name": "Links", "what": "It can get a view now. The list said that it can't."}]})

    def test_only_the_last_plan_can_be_carried_out(self):
        first = self.window.preview(self.state("Links"))["revision"]
        self.window.preview(self.state("Möbel"))
        with self.assertRaisesRegex(ValueError, "The list has changed"):
            self.window.apply(first)
        nothing = self.window.preview(self.state())["revision"]
        for revision in (first, nothing, None):
            with self.assertRaisesRegex(ValueError, "The list has changed"):
                self.window.apply(revision)

    def test_a_preview_that_fails_leaves_no_plan(self):
        revision = self.window.preview(self.state("Links"))["revision"]
        self.window.project = None
        with mock.patch.object(self.script.reader, "read", side_effect=ValueError("No.")), self.assertRaises(ValueError):
            self.window.preview(self.state("Links"))
        for each in (revision, revision + 1):
            with self.assertRaisesRegex(ValueError, "The list has changed"):
                self.window.apply(each)

    def test_what_is_remembered(self):
        self.doc.refuses = {"3D WORKSET - Links": "No."}
        chosen = dict(type=self.kind("Presentation 3D"), folder="01-Documentation\x1fFloor Plans", prefix="X ")
        self.run_("Links", type=chosen["type"])
        self.assertEqual(self.script.remembered.read("3d-by-workset"), {}, "what failed isn't")
        self.run_("Links", **chosen)
        self.assertEqual(self.script.remembered.read("3d-by-workset"), {"type": "Presentation 3D", "folder": [["View Category", "01-Documentation"], ["View SubCategory", "Floor Plans"]]})
        self.assertEqual(self.script.Views3DWindow(self.doc).init_data()["state"], {"checked": [], "type": chosen["type"], "folder": chosen["folder"], "prefix": "3D WORKSET - "},
                         "but for the prefix: another one would hide which views are there already")

    def test_where_the_window_can_work(self):
        other = revit.Document("Other")
        for change, back, reason in (
                (lambda: setattr(self.script.revit, "doc", other), lambda: setattr(self.script.revit, "doc", self.doc), "Another project is active in Revit. Go back to Harbor Library to go on."),
                (lambda: setattr(self.script.revit, "doc", None), lambda: setattr(self.script.revit, "doc", self.doc), "Another project is active"),
                (lambda: setattr(self.doc, "IsModifiable", True), lambda: setattr(self.doc, "IsModifiable", False), "Revit is busy with this project"),
                (lambda: setattr(self.doc, "IsReadOnly", True), lambda: setattr(self.doc, "IsReadOnly", False), "Revit is busy with this project"),
                (lambda: setattr(self.doc, "IsValidObject", False), lambda: setattr(self.doc, "IsValidObject", True), "is closed. Close this window, too.")):
            revision = self.window.preview(self.state("Links"))["revision"]
            change()
            for call in (self.window.init_data, lambda: self.window.preview(self.state()), lambda: self.window.apply(revision)):
                with self.assertRaisesRegex(ValueError, reason):
                    call()
            back()
        self.assertEqual(self.new(), {})


class ScopeBoxTests(ToolCase):
    tool = SCOPE_BOX

    def test_what_the_window_starts_with(self):
        self.assertEqual((self.init["tool"]["kind"], self.init["state"]["prefix"]), ("box", "3D SCOPE BOX - "))
        self.assertEqual([(each["name"], each["detail"]) for each in self.init["sources"]], [
            ("Core", "20'-0\" x 30'-0\" x 120'-0\""), ("Level 1", "110'-0\" x 90'-0\" x 12'-0\""), ("Level 2", "110'-0\" x 90'-0\" x 12'-0\""), ("Level 10", "110'-0\" x 90'-0\" x 12'-0\""),
            ("Lobby", "24'-0\" x 36'-0\" x 18'-0\""), ("Möbellager", "40'-0\" x 30'-0\" x 12'-0\"")])

    def test_each_section_box_is_where_its_scope_box_is(self):
        boxes = {each.Name: each for each in self.doc.all() if isinstance(each, revit.ScopeBox)}
        report = self.run_(*boxes)
        self.assertEqual((report["status"], len(self.new())), ("success", 6))
        for name, box in boxes.items():
            view = self.new()["3D SCOPE BOX - " + name]
            for one, other in zip(view.corners(), revit.corners_of(box)):
                for a, b in zip(one, other):
                    self.assertAlmostEqual(a, b, 4)
            self.assertEqual((view.IsSectionBoxActive, view.worksets, view.texts), (True, {}, FOLDER))

    def test_worksets_and_scope_boxes_are_left_alone(self):
        def look():
            return [(each.Name, each.middle.X, each.size, each.turned) for each in self.doc.all() if isinstance(each, revit.ScopeBox)]
        before = look()
        self.run_("Core", "Lobby")
        self.assertEqual((look(), len(self.doc.worksets)), (before, 5))

    def test_a_scope_box_that_was_moved_since(self):
        shown = self.window.preview(self.state("Core", "Lobby"))
        core = next(each for each in self.doc.all() if each._name == "Core")
        core.middle = core.middle + revit.XYZ(0, 0, 0.5)
        self.assertEqual(self.window.apply(shown["revision"]), {"changed": [{"name": "Core", "what": "It was moved, turned or given another size."}]})

    def test_one_that_changes_in_the_middle(self):
        for change, reason in ((lambda box: self.doc.elements.pop(box.Id.Value), "It is no longer there."),
                               (lambda box: setattr(box, "turned", 0.1), "It was moved, turned or given another size."),
                               (lambda box: setattr(box, "_name", "Hall"), "It is called Hall now."),
                               (lambda box: setattr(box, "get_Geometry", lambda options: None), "Revit does not say where it is.")):
            self.use(revit.project())
            self.apply("Core", "Lobby")
            self.go_on(2)
            change(next(each for each in self.doc.all() if isinstance(each, revit.ScopeBox) and each._name == "Lobby"))
            self.go_on()
            self.assertEqual((self.reasons(self.window.events[-1][1]), list(self.new())), ([("Core", ""), ("Lobby", reason)], ["3D SCOPE BOX - Core"]))

    def test_a_section_box_somewhere_else(self):
        real = revit.View3D.SetSectionBox

        def elsewhere(view, box):
            box.Max = box.Max + revit.XYZ(0, 0, 0.02)
            real(view, box)
        with mock.patch.object(revit.View3D, "SetSectionBox", elsewhere):
            self.assertEqual(self.reasons(self.run_("Core")), [("Core", "Revit did not put the section box where the scope box is.")])
        self.assertEqual(self.new(), {})

    def test_one_that_cannot_be_read(self):
        def geometry(box, options):
            if box._name == "Core":
                raise RuntimeError("No geometry.")
            return None if box._name == "Lobby" else real(box, options)
        real = revit.ScopeBox.get_Geometry
        with mock.patch.object(revit.ScopeBox, "get_Geometry", geometry):
            self.window.init_data()
            rows = self.rows()
            self.assertEqual([(rows[name]["status"], rows[name]["why"]) for name in ("Core", "Lobby", "Level 1")],
                             [("wrong", "Revit does not say where it is."), ("wrong", "Revit does not say where it is."), ("new", "")])

    def test_one_without_a_size(self):
        real = revit.ScopeBox.get_Geometry
        with mock.patch.object(revit.ScopeBox, "get_Geometry", lambda box, options: [line for line in real(box, options) if line.GetEndPoint(0).Z == line.GetEndPoint(1).Z == 0]):
            self.window.init_data()
            self.assertEqual((self.rows()["Core"]["status"], self.rows()["Core"]["why"]), ("wrong", "It has no size."))

    def test_a_section_box_that_does_not_go_on(self):
        with mock.patch.object(revit.View3D, "IsSectionBoxActive", property(lambda view: False, lambda view, value: None)):
            self.assertEqual(self.reasons(self.run_("Core")), [("Core", "Revit did not turn the section box on.")])

    def test_a_project_without_worksets(self):
        self.use(revit.project(workshared=False))
        self.assertEqual(self.run_("Core")["status"], "success")

    def test_the_two_tools_remember_apart(self):
        self.run_("Core")
        self.assertEqual((bool(self.script.remembered.read("3d-by-scope-box")), self.script.remembered.read("3d-by-workset")), (True, {}))


class StartTests(unittest.TestCase):
    def start(self, tool, doc):
        alerts, shown = [], []
        with loaded(PROFILE, tool, doc, alerts) as script:
            script.Views3DWindow.show = lambda window: shown.append(len(doc.Application.DocumentChanged.handlers) if doc is not None else 0)
            script.main()
            if doc is not None:
                self.assertEqual(len(doc.Application.DocumentChanged.handlers), 0)
        return alerts, shown

    def test_when_the_window_opens(self):
        self.assertEqual(self.start(WORKSET, revit.project()), ([], [1]))
        self.assertEqual(self.start(SCOPE_BOX, revit.project(workshared=False)), ([], [1]))

    def test_when_it_does_not(self):
        family, closed = revit.project(), revit.project()
        family.IsFamilyDocument, closed.IsReadOnly = True, True
        for tool, doc, reason in ((WORKSET, None, "Open a project first."), (SCOPE_BOX, family, "Open a project first."), (WORKSET, closed, "This project is read-only"),
                                  (WORKSET, revit.project(workshared=False), "This project has no worksets."), (SCOPE_BOX, revit.Document("Empty"), "This project has no scope boxes.")):
            with self.subTest(reason=reason):
                alerts, shown = self.start(tool, doc)
                self.assertEqual((len(alerts), shown), (1, []))
                self.assertIn(reason, alerts[0])

    def test_a_host_that_cannot_open(self):
        alerts = []
        with loaded(PROFILE, WORKSET, revit.project(), alerts) as script:
            script.Views3DWindow.show = mock.Mock(side_effect=script.WebView2HostError("WebView2 is missing."))
            script.main()
        self.assertEqual(alerts, ["WebView2 is missing."])


if __name__ == "__main__":
    unittest.main()
