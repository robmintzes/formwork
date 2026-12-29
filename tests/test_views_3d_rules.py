# SPDX-License-Identifier: MIT
"""3D by Workset and 3D by Scope Box: names, scope boxes, folders, the plan and the report, without Revit."""

from __future__ import annotations

import itertools
import math
import random
import unittest

from tests.support import revit_3d
from tests.support.views_3d import WORKSET, loaded
from tests.test_tool_ports import profile

BOXES, WORKSETS = "3d-by-scope-box", "3d-by-workset"


def edges_of(origin, size, turned, order=None):
    """The twelve edges of a box as pairs of points, in any order and either way around."""
    cos, sin = math.cos(turned), math.sin(turned)
    corners = [(origin[0] + x * cos - y * sin, origin[1] + x * sin + y * cos, origin[2] + z)
               for x, y, z in itertools.product((0, size[0]), (0, size[1]), (0, size[2]))]
    edges = [(corners[a], corners[b]) for a, b in itertools.combinations(range(8), 2) if bin(a ^ b).count("1") == 1]
    if order is not None:
        edges = [edge if order.random() < 0.5 else edge[::-1] for edge in order.sample(edges, len(edges))]
    return corners, edges


class RulesCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        context = loaded(profile("bimxbert"), WORKSET, revit_3d.project())
        cls.rules = context.__enter__().rules
        cls.addClassCleanup(context.__exit__, None, None, None)

    def project(self, *names, **more):
        return dict({"title": "Tower", "sources": [{"id": name.lower(), "name": name, "detail": "", "why": "", "box": None} for name in names], "levels": [], "folders": [],
                     "types": [{"id": "t", "name": "3D View", "template": "", "usual": True}], "there": {}}, **more)

    def build(self, project, tool=WORKSETS, **state):
        return self.rules.build(project, tool, dict({"checked": [], "prefix": "3D - ", "type": "t", "folder": ""}, **state), lambda name: bool(name) and ":" not in name and name != "3D - odd")


class BoxTests(RulesCase):
    def near(self, one, other):
        for a, b in zip(sorted(tuple(round(value, 4) + 0.0 for value in point) for point in one), sorted(tuple(round(value, 4) + 0.0 for value in point) for point in other)):
            for x, y in zip(a, b):
                self.assertAlmostEqual(x, y, 3)

    def test_a_box_that_is_not_turned_has_the_ways_of_the_model(self):
        for size in ((10, 40, 12), (40, 10, 12), (5, 5, 100)):
            corners, edges = edges_of((3, -7, 2), size, 0.0)
            box = self.rules.box_of(edges)
            self.assertEqual((box["x"], box["y"], self.rules.size_of(box)), ([1, 0, 0], [0, 1, 0], list(size)))
            self.near(self.rules.corners_of(box), corners)

    def test_any_box_however_its_edges_come(self):
        order = random.Random(7)
        for _ in range(400):
            size = [order.uniform(0.5, 300) for _ in range(3)]
            corners, edges = edges_of([order.uniform(-5000, 5000) for _ in range(3)], size, order.uniform(-7, 7), order)
            box = self.rules.box_of(edges)
            self.near(self.rules.corners_of(box), corners)
            self.assertGreaterEqual(box["x"][0], math.sqrt(0.5) - 1e-6, "turned as little as it can be")
            self.assertAlmostEqual(box["x"][0] * box["y"][0] + box["x"][1] * box["y"][1], 0)
            self.assertAlmostEqual(box["x"][0] * box["y"][1] - box["x"][1] * box["y"][0], 1)        # right-handed, or Revit refuses it
            for one, other in zip(sorted(self.rules.size_of(box)), sorted(size)):
                self.assertAlmostEqual(one, other, 5)

    def test_corners_are_the_same_both_ways(self):
        corners, _ = edges_of((3, -7, 2), (4, 5, 6), 0.5)
        flat = [corner[:2] + (2.0,) for corner in corners]
        for ones, others, same in ((corners, corners[::-1], True), (corners, corners[:1] * 8, False), (corners[:1] * 8, corners, False), (flat, corners, False), (corners, flat, False)):
            self.assertEqual(self.rules.are_same_corners(ones, others), same)

    def test_the_size_does_not_depend_on_how_the_edges_come(self):
        order = random.Random(3)
        for turned in (math.pi / 4, -math.pi / 4, 3 * math.pi / 4, 0, math.pi / 2, math.pi):
            sizes = [tuple(round(side, 6) for side in self.rules.size_of(self.rules.box_of(edges_of((5, 5, 0), (100, 20, 12), turned, order)[1]))) for _ in range(40)]
            self.assertEqual(len(set(sizes)), 1, turned)

    def test_what_is_no_box(self):
        for edges, why in (([], "Revit does not say where it is."), ([((0, 0, 0), (0, 0, 9))], "Revit does not say where it is."), ([((0, 0, 0), (5, 0, 0))], "It has no size."),
                           (edges_of((0, 0, 0), (5, 5, 0), 0)[1], "It has no size.")):
            with self.assertRaises(ValueError) as caught:
                self.rules.box_of(edges)
            self.assertEqual(str(caught.exception), why)

    def test_the_same_box_or_another(self):
        box = self.rules.box_of(edges_of((0, 0, 0), (10, 20, 8), 0.3)[1])
        self.assertTrue(self.rules.is_same_box(box, self.rules.box_of(edges_of((0, 0, 0), (10, 20, 8), 0.3, random.Random(1))[1])))
        half_around = self.rules.box_of(edges_of((10 * math.cos(0.3) - 20 * math.sin(0.3), 10 * math.sin(0.3) + 20 * math.cos(0.3), 0), (10, 20, 8), 0.3 + math.pi)[1])
        self.assertTrue(self.rules.is_same_box(box, half_around), "from the corner on the other side")
        for origin, size, turned in (((0.01, 0, 0), (10, 20, 8), 0.3), ((0, 0, 0), (10, 20, 8.01), 0.3), ((0, 0, 0), (10, 20, 8), 0.301), ((0, 0, 0), (20, 10, 8), 0.3)):
            self.assertFalse(self.rules.is_same_box(box, self.rules.box_of(edges_of(origin, size, turned)[1])))
        self.assertEqual([self.rules.is_same_box(*both) for both in ((None, None), (box, None), (None, box))], [True, False, False])


class FolderTests(RulesCase):
    def test_folders_are_what_the_views_have(self):
        found = self.rules.folders_of([(["10", "b"], False), (["2", "b"], True), (["2", "b"], False), (["2", ""], True), (["", ""], True), ([], True)])
        self.assertEqual([(self.rules.folder_name(each), each["values"], each["views"], each["views_3d"]) for each in found],
                         [("2 / ???", ["2", ""], 1, 1), ("2 / b", ["2", "b"], 2, 1), ("10 / b", ["10", "b"], 1, 0)])
        self.assertEqual(len(set(each["id"] for each in self.rules.folders_of([(["a / b", "c"], True), (["a", "b / c"], True)]))), 2, "though they read the same")

    def folders(self, *rows):
        return [{"id": name, "values": name.split("/"), "views": 9, "views_3d": number} for name, number in rows]

    def test_the_first_choice(self):
        types = [dict(id=str(index), name=name, template="", usual=index == 2) for index, name in enumerate(("Analysis", "3D COORDINATION", "3D View"))]
        levels = [{"id": "1", "name": "Category"}, {"id": "2", "name": "Sub"}]
        folders = self.folders(("01/Plans", 0), ("02/Coordination A", 1), ("02/Coordination B", 3), ("02/Coordination C", 0), ("09/3D", 8))
        project = self.project("A", types=types, levels=levels, folders=folders)

        def first(kept, **more):
            state = self.rules.first_state(dict(project, **more), WORKSETS, kept)
            return state["type"], state["folder"]
        self.assertEqual(first({}), ("1", "02/Coordination B"), "for coordination, where most 3D views are")
        self.assertEqual(first({}, types=[types[0], types[2]], folders=folders[:1] + folders[3:]), ("2", ""), "Revit's own type, and no folder by a guess")
        self.assertEqual(first({}, types=types[:1], folders=[]), ("0", ""))
        self.assertEqual(first({}, types=[]), ("", "02/Coordination B"))
        self.assertEqual(first({"type": "analysis ", "folder": [["Category", "01"], ["Sub", "Plans"]]}), ("0", "01/Plans"), "what was used last")
        self.assertEqual(first({"type": "Gone", "folder": []}), ("1", ""), "it was left to Revit")
        for last in ([["Category", "01"]], [["Discipline", "01"], ["Sub", "Plans"]], [["Category", "01"], ["Sub", "Gone"]]):
            self.assertEqual(first({"type": "Gone", "folder": last}), ("1", "02/Coordination B"), "another project")
        for damaged in ("no", 7, {"Category": "01"}, None, [None], [["Category"]]):
            self.assertEqual(first({"type": 7, "folder": damaged}), ("1", "02/Coordination B"), "a damaged file")
        self.assertEqual(self.rules.first_state(project, BOXES, {})["prefix"], "3D SCOPE BOX - ")
        self.assertEqual((self.rules.first_state(project, WORKSETS, {})["prefix"], self.rules.first_state(project, WORKSETS, {})["checked"]), ("3D WORKSET - ", []))

    def test_what_is_kept_leads_back_to_the_same_choice(self):
        project = self.project("A", levels=[{"id": "1", "name": "Category"}, {"id": "2", "name": "Sub"}], folders=self.folders(("01/Plans", 0), ("01/", 0)))
        for folder in ("01/Plans", "01/", ""):
            plan = self.build(project, folder=folder)
            self.assertEqual(self.rules.first_state(project, WORKSETS, self.rules.to_keep(plan))["folder"], folder)
        self.assertEqual(self.rules.to_keep(plan), {"type": "3D View", "folder": []})
        # Two texts can have one name, as a project's own and a shared one.
        project = self.project("A", levels=[{"id": "1", "name": "Group"}, {"id": "2", "name": "Group"}], folders=self.folders(("3D/3D", 1), ("Arch/3D", 1)))
        self.assertEqual(self.rules.first_state(project, WORKSETS, self.rules.to_keep(self.build(project, folder="Arch/3D")))["folder"], "Arch/3D")


class PlanTests(RulesCase):
    def test_what_becomes_of_each(self):
        project = self.project("Walls", "Links", "odd", "a:b", "Core", "core ", there={"3d - links": "view-7"})
        project["sources"][0]["why"] = ""
        project["sources"].append(dict(project["sources"][0], id="x", name="Broken", why="It has no size."))
        plan = self.build(project, BOXES, checked=[each["id"] for each in project["sources"]] + ["nobody"])
        self.assertEqual([(row["source"], row["name"], row["status"], row["why"], row["view"]) for row in plan["rows"]], [
            ("Walls", "3D - Walls", "new", "", ""),
            ("Links", "3D - Links", "there", "There is a 3D view with this name.", "view-7"),
            ("odd", "3D - odd", "wrong", "Revit does not take this name.", ""),
            ("a:b", "3D - a:b", "wrong", "Revit names can't have any of these: \\ : { } [ ] | ; < > ? ` ~", ""),
            ("Core", "3D - Core", "wrong", "Another scope box would give its view the same name.", ""),
            ("core ", "3D - core", "wrong", "Another scope box would give its view the same name.", ""),
            ("Broken", "3D - Broken", "wrong", "It has no size.", "")])
        self.assertEqual(plan["counts"], {"new": 1, "there": 1, "wrong": 5, "checked": 1})
        self.assertEqual([row["source"] for row in plan["make"]], ["Walls"])
        self.assertEqual(plan["primary"], {"label": "Create 1 view", "enabled": True, "why": ""})

    def test_a_name_is_what_is_put_before_it_and_its_own(self):
        for prefix, name in (("", "Walls"), ("  ", "Walls"), ("3D ", "3D Walls"), ("3D", "3DWalls"), (None, "Walls"), (7, "Walls")):
            self.assertEqual(self.build(self.project("Walls"), prefix=prefix)["rows"][0]["name"], name)

    def test_whether_it_is_the_text_before_the_name(self):
        letters = "Revit names can't have any of these: \\ : { } [ ] | ; < > ? ` ~"
        for prefix, why in (("3D - ", ""), ("", ""), ("  ", ""), (None, ""), ("a:", letters), (" : ", letters)):
            plan = self.build(self.project("Walls", "b:"), prefix=prefix)
            self.assertEqual((plan["prefix_why"], [row["why"] for row in plan["rows"]]), (why, [why, letters]))
        plan = self.rules.build(self.project("Walls"), BOXES, {"prefix": "x"}, lambda name: name.startswith("3"))
        self.assertEqual((plan["prefix_why"], plan["rows"][0]["why"]), ("Revit does not take this name.",) * 2)

    def test_the_button_and_why_it_cannot_be_pressed(self):
        two = self.project("A", "B")
        self.assertEqual(self.build(two, checked=["a", "b"])["primary"], {"label": "Create 2 views", "enabled": True, "why": ""})
        for project, state, why in (
                (two, {}, "Check each workset you want a 3D view of."),
                (two, {"checked": "a"}, "Check each workset you want a 3D view of."),
                (two, {"checked": ["a"], "type": "u"}, "Choose a 3D view type."),
                (dict(two, types=[]), {"checked": ["a"]}, "This project has no 3D view type. Make one in Revit first."),
                (two, {"checked": ["a"], "folder": "gone"}, "This folder is no longer in the Project Browser. Choose another one."),
                (dict(two, there={"3d - a": "", "3d - b": ""}), {"checked": ["a"]}, "Every workset already has its view. To make new ones, change the text before each name."),
                (dict(two, there={"3d - a": ""}), {"checked": ["a"]}, "Check each workset you want a 3D view of."),
                (two, {"checked": ["a"], "prefix": "a:"}, "Revit won't take these names."),
                (dict(self.project("A", "b:"), there={"3d - a": ""}), {}, "None of them can get a view. The list says why.")):
            with self.subTest(why=why, state=state):
                self.assertEqual(self.build(project, **state)["primary"], {"label": "Create views" if state.get("checked") != ["a"] or "folder" not in state and "type" not in state
                                                                           and project["types"] else "Create 1 view", "enabled": False, "why": why})

    def test_what_is_different_from_what_was_shown(self):
        box, moved = [self.rules.box_of(edges_of((x, 0, 0), (5, 6, 7), 0)[1]) for x in (0, 1)]
        level = [{"id": "1", "name": "Category"}]
        folder = {"id": "01", "values": ["01"], "views": 1, "views_3d": 1}
        project = self.project("A", "B", "C", levels=level, folders=[folder])
        project["sources"][0]["box"] = box
        state = {"checked": ["a", "b"], "folder": "01"}
        shown = self.build(project, BOXES, **state)

        def different(**more):
            return [(each["name"], each["what"]) for each in self.rules.surprises(shown, self.build(dict(project, **more), BOXES, **state))]

        def source(index, **more):
            return project["sources"][:index] + [dict(project["sources"][index], **more)] + project["sources"][index + 1:]
        self.assertEqual(different(), [])
        self.assertEqual(different(title="Other", sources=source(2, name="D"), there={"3d - c": ""}, folders=[dict(folder, views=4)]), [], "nothing that matters")
        self.assertEqual(different(sources=project["sources"][1:]), [("A", "It is no longer there.")])
        self.assertEqual(different(sources=source(1, name="B2")), [("B", "It is called B2 now.")])
        self.assertEqual(different(there={"3d - b": ""}), [("B", "There is a 3D view with this name.")])
        self.assertEqual(different(sources=source(0, box=moved)), [("A", "It was moved, turned or given another size.")])
        kind = project["types"][0]
        for types in ([], [dict(kind, name="Other")], [dict(kind, template="T")]):
            self.assertEqual(different(types=types), [("3D View", "This view type was changed or deleted.")])
        self.assertEqual(different(types=[dict(kind, usual=False)]), [])
        both = self.build(dict(project, there={"3d - b": "v"}), BOXES, **state)
        self.assertEqual(self.rules.surprises(both, shown), [{"name": "B", "what": "It can get a view now. The list said that it can't."}])
        for more in ({"folders": []}, {"levels": [{"id": "2", "name": "Other"}]}):
            self.assertEqual(different(**more), [("01", "The Project Browser is sorted in another way now, or this folder is gone.")])


class ReportTests(RulesCase):
    def test_what_the_report_says(self):
        plan = self.build(self.project("A", "B", "C"), checked=["a", "b", "c"])
        rows = [{"id": row["id"], "source": row["source"], "name": row["name"], "reason": "", "where": "", "note": ""} for row in plan["make"]]
        bad = [dict(row, reason="No.") for row in rows]
        for done, ending, status, summary, left in (
                (rows, "", "success", "Made 3 views", []), (rows[:2] + bad[2:], "", "partial", "Made 2 of 3 views", []), (bad, "", "failed", "No view was made", []),
                (rows[:1], "stopped", "stopped", "Made 1 of 3 views", ["3D - B", "3D - C"]), ([], "stopped", "stopped", "No view was made", ["3D - A", "3D - B", "3D - C"]),
                (rows[:1] + bad[1:2], "unsure", "unsure", "Made 1 of 3 views", ["3D - C"]), (rows[:2], "broken", "partial", "Made 2 of 3 views", ["3D - C"]),
                ([], "broken", "failed", "No view was made", ["3D - A", "3D - B", "3D - C"])):
            with self.subTest(ending=ending, summary=summary):
                found = self.rules.report(plan, done, ending, "Why.")
                self.assertEqual(dict(found, left=[each["name"] for each in found["left"]]), {"status": status, "summary": summary, "why": "Why.", "rows": done, "left": left})
                self.assertEqual([each["id"] for each in found["left"]], [name[-1].lower() for name in left])
        one = self.build(self.project("A"), checked=["a"])
        self.assertEqual(self.rules.report(one, rows[:1])["summary"], "Made 1 view")


if __name__ == "__main__":
    unittest.main()
