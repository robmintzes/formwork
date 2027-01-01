"""Run generated Formwork code on pyRevit's engine without opening Revit."""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit
import zipfile

from formwork_engine.workspace import init_workspace, render_workspace
from tests.support import ironpython
from tests.test_sheet_export_combine import Reader

REPO = Path(__file__).resolve().parents[1]
WEBVIEW_ASSEMBLIES = ("Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.Wpf.dll")
CASE_TIMEOUT = 90

# Mirror the references pyrevit/framework.py makes before tool imports. In
# particular, .NET Framework's System.dll covers Process, but .NET 10 needs
# System.Diagnostics.Process explicitly before the generated host imports it.
PYREVIT_STUB = """\
import clr
for name in ("System.Runtime", "System.Diagnostics.Process", "System.ObjectModel", "System.Core",
             "PresentationCore", "PresentationFramework", "WindowsBase"):
    try:
        clr.AddReference(name)
    except Exception:
        pass  # Not every framework has every assembly name.

class _Host(object):
    version = 0
HOST_APP = _Host()

class _Execution(object):
    debug_mode = False
EXEC_PARAMS = _Execution()
"""

FORMS_STUB = """\
import clr
clr.AddReference("PresentationFramework")
clr.AddReference("PresentationCore")
clr.AddReference("WindowsBase")
from System.Windows import SystemParameters, Window, WindowStartupLocation
import wpf

ALERTS = []

def alert(message, title=None, **kwargs):
    ALERTS.append(message)

class WPFWindow(Window):
    def __init__(self, xaml, handle_esc=True):
        wpf.LoadComponent(self, xaml)
        self.WindowStartupLocation = WindowStartupLocation.Manual
        self.Left = SystemParameters.VirtualScreenLeft - 6000
        self.Top = SystemParameters.VirtualScreenTop - 6000
        self.ShowInTaskbar = False
        self.ShowActivated = False
"""

PAGE_HTML = """\
<!doctype html>
<html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; script-src https://bimxbert-tool.test https://bimxbert-assets.test;
               style-src https://bimxbert-assets.test; font-src https://bimxbert-assets.test">
<link rel="stylesheet" href="https://bimxbert-assets.test/tool.css">
</head><body><h1>Host test</h1>
<script src="https://bimxbert-assets.test/bridge.js"></script>
<script src="tool.js"></script>
</body></html>
"""

PAGE_JS = """\
var seen = [];
window.addEventListener("bimxbert:escape", function (event) {
    seen.push("escape");
    if (seen.length === 1) event.preventDefault();
});
bimxbert.onCloseRequest(function () {
    seen.push("close");
    bimxbert.call("report", {seen: seen}).then(function () { bimxbert.close(); });
});
document.fonts.load("600 20px 'Barlow Condensed'").then(function (fonts) {
    bimxbert.call("ready", {fonts: fonts.length});
});
"""

# Loads, reports ready, then starts a download, which the host blocks. The page is still
# there with its work, so it must still be asked.
DOWNLOAD_JS = PAGE_JS.replace(
    "bimxbert.call(\"ready\"", "location.href = \"draft.zip\"; bimxbert.call(\"ready\"")
# The rest of the page's script never ran, so nobody listens for a close request.
BROKEN_JS = "bimxbert.call(\"ready\", {fonts: 1}); undefinedFunction();"
# Steps aside for a pick in Revit twice, the second time canceled there, with work kept in the page.
PICK_JS = """\
var draft = "before";
bimxbert.onCloseRequest(function () {
    bimxbert.call("pick", {cancel: false}).then(function (picked) {
        draft += ", " + picked;
        return bimxbert.call("pick", {cancel: true});
    }).catch(function (error) {
        draft += ", " + error.message;
        return bimxbert.call("report", {seen: [draft, document.visibilityState]});
    }).then(function () { bimxbert.close(); });
});
document.fonts.load("600 20px 'Barlow Condensed'").then(function (fonts) {
    bimxbert.call("ready", {fonts: fonts.length});
});
"""

WEB_HOST_SCRIPT = """\
import os
import sys
import traceback
import clr
import System
from System.Threading import Thread, ThreadStart, ApartmentState

sys.path[:0] = [case["lib"], case["stub"]]
os.environ["LOCALAPPDATA"] = case["appdata"]
os.environ["BIMXBERT_WEBVIEW2_DIR"] = case["revit"]
clr.AddReferenceToFileAndPath(case["ipywpf"])
result = {}

def preload(kind, folder, names):
    if kind == "from":
        load = System.Reflection.Assembly.LoadFrom
    elif kind == "file":  # what clr.AddReferenceToFileAndPath does
        load = System.Reflection.Assembly.LoadFile
    else:
        clr.AddReference("System.Runtime.Loader")
        from System.Runtime.Loader import AssemblyLoadContext
        context = AssemblyLoadContext("pyRevit.WebView2", False) if kind == "isolated" else AssemblyLoadContext.Default
        load = context.LoadFromAssemblyPath
    for name in names:
        load(os.path.join(folder, name))

def body():
    try:
        for step in case["preload"]:
            preload(*step)
        import pyrevit
        pyrevit.HOST_APP.version = case["year"]
        from pyrevit import forms
        from bimxbert_web.bridge import expose
        from bimxbert_web import host

        class Escape(object):
            Key = host.Key.Escape
            Handled = False

        class Tool(host.WebToolWindow):
            html_file = case["html"]
            title = "Web host test"
            guard_close = True

            @expose
            def ready(self, fonts=None):
                result.update(ready=True, fonts=fonts)
                self.finish_loading()
                return True

            def _on_navigation_completed(self, sender, args):
                super(Tool, self)._on_navigation_completed(sender, args)
                self.navigations = getattr(self, "navigations", 0) + 1
                self.finish_loading()

            def finish_loading(self):
                # The font-ready message and NavigationCompleted can arrive in either
                # order. A blocked download completes a second navigation.
                if getattr(self, "navigations", 0) < case["navigations"] or not result.get("ready") or "note" in result:
                    return
                result["note"] = str(self.OpeningNote.Visibility)
                if case["close_box"]:
                    # Outside this handler, as a click on the close box would be.
                    self.Dispatcher.BeginInvoke(System.Action(self.Close))
                    return
                first, second = Escape(), Escape()
                self._on_preview_key_down(self, first)
                self._on_preview_key_down(self, second)
                result["handled"] = [first.Handled, second.Handled]

            @expose
            def report(self, seen=None):
                result["seen"] = seen
                return True

            def Activate(self):  # the real one would take the focus of whoever is running the tests
                result["shown"].append("activated " + str(self.Visibility))

            @expose
            def pick(self, cancel=False):
                shown = result.setdefault("shown", [])
                with self.step_aside():
                    shown.append(str(self.Visibility))
                    # Revit's own picks run a message loop like this one until the user is done.
                    frame, timer = host.DispatcherFrame(), host.DispatcherTimer()
                    timer.Interval = System.TimeSpan.FromMilliseconds(200)
                    def done(sender, args):
                        timer.Stop()
                        frame.Continue = False
                    timer.Tick += done
                    timer.Start()
                    host.Dispatcher.PushFrame(frame)
                    if cancel:
                        raise System.OperationCanceledException("The user canceled the pick.")
                return "picked"

        try:
            window = Tool()
        except host.WebView2HostError as error:
            result["refused"] = str(error)
            # A control that could not bind would end the process from its finalizer.
            System.GC.Collect()
            System.GC.WaitForPendingFinalizers()
            # The refusal must not have left a control behind that blocks the next add-in.
            from System.Reflection import Assembly
            wpf = Assembly.LoadFrom(os.path.join(case["preload"][0][1], "Microsoft.Web.WebView2.Wpf.dll"))
            result["next_addin"] = str(wpf.GetName().Version)
            return
        control = window.WebView.GetType().Assembly
        result.update(control=str(control.GetName().Version),
                      control_from=control.Location, core=window._core_version)
        if case["oversize"]:
            window.Width = window.Height = window.MinWidth = window.MinHeight = 20000
        window.show()
        result.update(alerts=forms.ALERTS, disposed=window._disposed)
        room = host.SystemParameters.WorkArea
        result["fits"] = [window.Width, window.MinWidth, window.Height, window.MinHeight] == [room.Width] * 2 + [room.Height] * 2
    except Exception:
        result["error"] = traceback.format_exc()

thread = Thread(ThreadStart(body))
thread.SetApartmentState(ApartmentState.STA)
thread.Start()
thread.Join()
"""

# Runs three copies: the page stops the first, the close box is clicked during the second, and
# Escape is pressed during the third. The page takes every close and Escape request it gets.
COPY_JS = """\
var seen = [], runs = 0, asked = 0;
bimxbert.onCloseRequest(function () { asked += 1; });
window.addEventListener("bimxbert:escape", function (event) { event.preventDefault(); asked += 1; });
function copy() {
    bimxbert.call("init_data").then(function (data) {
        var source = data.sources.templates.filter(function (t) { return t.name === "Construction Plan"; })[0].id;
        var selection = {};
        data.groups.forEach(function (group) {
            group.templates.forEach(function (t) { if (t.state === "ok" && t.id !== source) selection[t.id] = {scope: "all"}; });
        });
        bimxbert.call("get_filters", {source_id: source}).then(function (found) {
            var choices = {source_id: source, item_ids: [found.items[7].id], selection: selection};
            bimxbert.call("plan", choices).then(function (plan) {
                choices.fingerprint = plan.fingerprint;
                return bimxbert.call("execute", choices);
            }).then(function (reply) { seen.push(reply.status + " " + reply.total); });
        });
    });
}
bimxbert.on("copy_progress", function (data) {
    if (data.done === 1) bimxbert.call(["cancel", "click_close", "press_escape"][runs]);
});
bimxbert.on("copy_stopping", function () { seen.push("stopping"); });
bimxbert.on("copy_finished", function (result) {
    seen.push(result.status, result.items[0].message);
    runs += 1;
    if (runs < 3) copy();
    else bimxbert.call("report", {seen: seen, asked: asked}).then(function () { bimxbert.close(); });
});
copy();
"""

COPY_SCRIPT = """\
import os
import sys
import time
import traceback
import clr
import System
from System.Threading import Thread, ThreadStart, ApartmentState

sys.path[:0] = [case["lib"], case["stub"], case["support"], case["tool"]]
os.environ["LOCALAPPDATA"] = case["appdata"]
os.environ["BIMXBERT_WEBVIEW2_DIR"] = case["revit"]
clr.AddReferenceToFileAndPath(case["ipywpf"])
result = {}

def body():
    try:
        import pyrevit
        pyrevit.HOST_APP.version = case["year"]
        import revit_views
        doc = revit_views.project()
        found = revit_views.modules(doc)
        for name in ("Autodesk", "Autodesk.Revit", "Autodesk.Revit.DB", "pyrevit.revit"):
            sys.modules[name] = found[name]
        pyrevit.revit = found["pyrevit.revit"]
        commit = revit_views.Transaction.Commit
        def slowly(transaction):    # as long as a real template takes, or the run is over before any Stop
            time.sleep(0.15)
            return commit(transaction)
        revit_views.Transaction.Commit = slowly
        import script
        from bimxbert_web import host
        from bimxbert_web.bridge import expose

        class Escape(object):
            Key = host.Key.Escape
            Handled = False

        class Tool(script.CopyFiltersWindow):
            html_file = case["html"]

            @expose
            def press_escape(self):
                self.Dispatcher.BeginInvoke(System.Action(lambda: self._on_preview_key_down(self, Escape())))
                return True

            @expose
            def click_close(self):
                self.Dispatcher.BeginInvoke(System.Action(self.Close))
                return True

            @expose
            def report(self, seen=None, asked=None):
                result.update(seen=seen, asked=asked)
                return True

        window = Tool(doc)
        window.show()
        result.update(written=len([e for e in doc.events if e.startswith("commit")]), open=doc.IsModifiable,
                      disposed=window._disposed, left=window._run is not None)
    except Exception:
        result["error"] = traceback.format_exc()

thread = Thread(ThreadStart(body))
thread.SetApartmentState(ApartmentState.STA)
thread.Start()
thread.Join()
"""

# InPlace to Loadable's reading and its run, on the stand-in Revit: .NET's own file copy and out
# parameter, IronPython's exceptions, and names that aren't ASCII.
INPLACE_SCRIPT = r"""import os
import sys

sys.path[:0] = [case["lib"], case["support"], case["tool"]]
import revit_families
doc = revit_families.project()
found = revit_families.modules(doc)
for name in ("Autodesk", "Autodesk.Revit", "Autodesk.Revit.DB", "Autodesk.Revit.Exceptions", "pyrevit"):
    sys.modules[name] = found[name]
import bimxbert_inplace_choices as choices
import bimxbert_inplace_convert as convert
import bimxbert_inplace_source as source

desk = revit_families.in_place_families(doc)[0]
template = os.path.join(case["folder"], "Metric Casework.rft")
open(template, "wb").close()
runs = []
for number, replace in ((u"M\u00f6bel \u2013 1", False), (u"M\u00f6bel \u2013 2", True)):
    path = choices.file_path(case["folder"], number)
    if replace:
        with open(path, "wb") as old:
            old.write(b"old")
    choice = {"template": template, "name": number, "folder": case["folder"], "delete": replace, "replace": replace}
    done = convert.convert(doc, desk, source.read_geometry(doc, desk), choice)
    with open(path, "rb") as made:
        runs.append([done["status"], done["path"] == path, made.read() == b"family"])
bench = revit_families.in_place_families(doc)[0]
again = convert.convert(doc, bench, source.read_geometry(doc, bench), dict(choice, replace=False))
doc.Application.refuses = "Not a valid solid."
refused = convert.convert(doc, bench, source.read_geometry(doc, bench), dict(choice, name="B", delete=False))
key = choices.suggest_template([{"name": u"Mobilier m\u00e9trique"}, {"name": u"Mod\u00e8le g\u00e9n\u00e9rique m\u00e9trique"}], ["Walls"])
result = {"runs": runs, "gone": desk not in doc.all(), "again": again["log"][0].encode("unicode_escape"), "refused": refused["log"][0],
          "open": [made.is_open for made in doc.Application.opened], "generic": key, "events": doc.events,
          "files": len(os.listdir(case["folder"]))}
"""

# Renumber Along Path's whole Python but the window, on the stand-in Revit: whole-number text, integer
# division in the layout, Python 2's sorting, and names that aren't ASCII.
RENUMBER_SCRIPT = r"""import sys

sys.path[:0] = [case["lib"], case["support"], case["tool"]]
import revit_numbers
sheet_doc, sheet = revit_numbers.sheet_project()
plan_doc, view = revit_numbers.plan_project()
found = revit_numbers.modules(sheet_doc)
for name in ("Autodesk", "Autodesk.Revit", "Autodesk.Revit.DB", "pyrevit"):
    sys.modules[name] = found[name]
import bimxbert_renumber_plan as plans
import bimxbert_renumber_revit as reader
import bimxbert_renumber_write as writer
from bimxbert_web.bridge import dumps

lines = revit_numbers.of(sheet_doc, revit_numbers.CurveElement)[:3]
runs = reader.build_runs(lines, on_sheet=True)
viewports = reader.viewports_on(sheet_doc, sheet)
records, info = reader.viewport_records(sheet_doc, runs, viewports, "crossings")
review = plans.Review(sheet_doc, sheet, lines, runs, records, info, viewports)
model, plan = review.build({"waypoint_rule": "crossings", "start": u"7", "padding": u"2", "prefix": u"\u00c4-", "arrange": True, "inset": u"0",
                            "delete_paths": True})
sheet_result = writer.run(sheet_doc, plan)

rooms = revit_numbers.of(plan_doc, revit_numbers.Room)[1:]
runs = reader.build_runs(revit_numbers.of(plan_doc, revit_numbers.CurveElement), on_sheet=False, view=view)
review = plans.Review(plan_doc, view, [], runs, reader.records_along(plan_doc, view, runs, rooms))
rooms_model, plan = review.build({"pull_in_doors": True, "categories": {"Rooms": {"padding": 3}}})
writer.run(plan_doc, plan)

# Through the bridge's own encoder, which is how all of this leaves the tool.
result = {"text": dumps({
    "values": model["values"], "error": model["layout"]["error"], "shelves": model["layout"]["preview"]["shelf_count"],
    "summary": sheet_result["summary"], "log": sheet_result["log"], "lines": len(revit_numbers.of(sheet_doc, revit_numbers.CurveElement)),
    "numbers": [viewport.number.value for viewport in viewports],
    "rows": [[row["proposed"], row["cause"], row["label"]] for row in rooms_model["rows"]],
    "marks": [door.text("Mark") for door in revit_numbers.of(plan_doc, revit_numbers.Door)],
}).encode("unicode_escape")}
"""

# Grid Bubbles' whole Python but the window, on the stand-in Revit: division, sorting, sets, and a grid that isn't ASCII.
BUBBLES_SCRIPT = r"""import sys

sys.path[:0] = [case["lib"], case["support"], case["tool"]]
import revit_grids
doc = revit_grids.project()
found = revit_grids.modules(doc)
for name in ("Autodesk", "Autodesk.Revit", "Autodesk.Revit.DB", "Autodesk.Revit.Exceptions", "pyrevit"):
    sys.modules[name] = found[name]
import bimxbert_bubbles_plan as plans
import bimxbert_bubbles_reader as reader
import bimxbert_bubbles_writer as writer
from bimxbert_web.bridge import dumps

grids = reader.grids_of(doc)
views = reader.views_with_grids(doc, grids)
scans = [reader.scan(doc, view, grids) for view in views[:2]]
wanted = {"bubbles": {"top": False, u"wing:30.0:upper": False}, "align": ["top", "left", "wing:30.0:upper"], "lines": {str(scans[1]["view"]): {"top": 50}}}
plan = plans.Plan(scans, plans.settings_from(wanted))
grids[6].refuses = (scans[0]["view"],)
page = plan.for_page(scans[0]["view"])
done = writer.run(doc, plan)
grids[2].set_line(views[0], 40, -8, 40, 30)
again = plans.Plan([reader.scan(doc, view, grids) for view in views[:2]], plan.settings)
result = {"text": dumps({"names": [grid["name"] for grid in page["grids"]], "counts": page["counts"], "page": len(dumps(page)) > 5000, "summary": done["summary"],
                         "problems": done["views"][0]["problems"], "surprises": len(plans.surprises(plan, again)), "events": doc.events[-1]}).encode("unicode_escape")}
"""

# Auto Tag's whole Python but the window, on the stand-in Revit: real .NET lists, division, steps, names that aren't ASCII, and what is remembered.
TAGS_SCRIPT = r"""import os, sys, traceback

sys.path[:0] = [case["lib"], case["support"], case["tool"]]
os.environ["LOCALAPPDATA"] = case["folder"]
import revit_tags as rt
doc = rt.Document(u"M\u00f6bel")
def draw(copy):
    rt.lines(copy, [(-0.3, -0.125), (0.3, -0.125), (0.3, 0.125), (-0.3, 0.125), (-0.3, -0.125)])
    rt.CurveElement(copy, rt.Arc(rt.XYZ(), 0.01, 0, 3, rt.XYZ(1), rt.XYZ(0, 1)))
    rt.TextElement(copy, u"T\u00fcr", (0, 0), width=0.4)
furniture = rt.TagType(doc, "OST_FurnitureTags", rt.TagFamily(doc, u"M\u00f6belschild", draw), u"Gro\u00df", usual=True)
room = rt.TagType(doc, "OST_RoomTags", rt.TagFamily(doc, "Room Tag", draw), "Name", usual=True)
desk = rt.Thing(doc, "OST_Furniture", u"Schreibtisch \u00c4", (10, 10, 15, 12))
bar = rt.Thing(doc, "OST_Walls", "Wall", (-10, -0.25, 10, 0.25), way=rt.turn(30, 30, 30))
number = rt.TagType(doc, "OST_WallTags", rt.TagFamily(doc, "Wall Tag", draw), "Name", usual=True)
chair = rt.Thing(doc, "OST_Furniture", "Chair", (20, 10, 22, 12))
corner = rt.Room(doc, u"K\u00fcche", [(0, 0), (20, 0), (20, 4), (4, 4), (4, 20), (0, 20)], (2, 3))
steel = rt.Document("Structure")
linked = rt.Thing(steel, "OST_Furniture", "Bench", (0, 0, 6, 2))
link = rt.RevitLinkInstance(doc, steel, rt.Transform(rt.XYZ(50, 50), rt.XYZ(0, 1), rt.XYZ(-1, 0)))
plan = rt.ViewPlan(doc, u"Erdgescho\u00df", shows=[desk, chair, corner, bar, link], turned=30, crop=[[(-5, -5), (60, -5), (60, 60), (-5, 60)]])
plan.annotation = [(-15, -15), (75, -15), (75, 75), (-15, 75)]
upper = rt.ViewPlan(doc, "Upper", shows=[desk], scale=100)
sheet = rt.ViewSheet(doc, "A-101", u"Pl\u00e4ne", [plan, upper])
doc.ActiveView = plan
ground = rt.revit_curves.Level(doc, "Ground", 0.0)
plan.GenLevel = plan.underlay = ground
doc.view_texts = [(u"Plangr\u00f6\u00dfe", True)]
plan.texts = {u"Plangr\u00f6\u00dfe": u"gro\u00df"}
found = rt.modules(doc)
for name in ("Autodesk", "Autodesk.Revit", "Autodesk.Revit.DB", "Autodesk.Revit.Exceptions", "pyrevit"):
    sys.modules[name] = found[name]
planes = found["Autodesk.Revit.DB"].PlanViewRange
plan.planes = {"ViewDepthPlane": (planes.Current, -1.0), "TopClipPlane": (planes.LevelAbove, 0.0)}
import bimxbert_tags_control as control
import bimxbert_tags_family as family
import bimxbert_tags_reader as reader
import bimxbert_tags_writer as writer
from bimxbert_web import remembered
from bimxbert_web.bridge import dumps
from bimxbert_web.compat import eid, eid_int

class Outside(object):
    def project(self):
        view = doc.ActiveView
        return {"title": doc.Title, "metric": reader.is_metric(doc), "links": reader.can_read_links(), "active": {"unique": view.UniqueId, "name": view.Name, "why": ""}, "sheet": None}
    def views(self, scope): return [{"unique": view.UniqueId, "name": view.Name, "sheet": reader.sheets_of(doc)[eid_int(view.Id)]} for view in reader.views_on(doc, reader.all_sheets(doc))], []
    def may_tag(self): pass
    def types(self): return reader.tag_types(doc)
    def renew(self, tags, views): [reader.renew(doc, doc.GetElement(key), tags) for key in views]
    def read(self, key, tags, with_links): return reader.read_view(doc, doc.GetElement(key), tags, with_links)
    def tag(self, record, chosen, types, tags, shapes): return writer.tag_view(doc, doc.GetElement(record["view"]), record, chosen, types, tags, shapes)
    def there(self, made): return set([tag for tag in made if writer.tags_of(doc, [tag])])
    def take_back(self, made): return writer.take_back(doc, made)[0]
    def family(self, kind): return family.read(doc, doc.GetElement(kind).Family)
    def remembered(self): return remembered.read("auto-tag")
    def fits(self, values): return remembered.fits(values)
    def remember(self, values): remembered.write("auto-tag", values)

result, said = {}, {}
try:
    window = control.Control(Outside())
    window.set_scope("on_sheets", linked=True)
    said["steps"] = [each["name"] for each in window.start("find")]
    state = window.choose(["OST_Furniture", "OST_Rooms", "OST_Walls"], True)
    said["found"] = [[each["host"], each["to_tag"], each["linked"], each["on"]] for each in state["categories"]]
    window.set_rule("OST_Furniture", {"position": "NE", "offset": "3/16", "leader": True})
    window.set_rule("OST_Rooms", {"position": "W", "offset": "0"})
    said["button"] = window.state()["primary"]["label"]
    window.save_preset(u"M\u00f6bel gro\u00df")
    said["preset"] = window.use_preset(u"M\u00f6bel gro\u00df")["notices"]
    preview = window.preview("OST_Furniture", read=True)
    said["preview"] = [preview["state"], preview["tag"]["texts"][0]["text"], len(preview["tag"]["lines"]), [round(side, 3) for side in preview["tag"]["box"]], preview["scale"], len(dumps(preview)) > 1500]
    for each in window.start("tag"):
        said["steps"].append(each["name"])
        if each["name"]:
            window.stop()
    said["stopped"] = window.state()["result"]["summary"]
    list(window.start("tag"))
    state = window.state()
    said["result"] = [state["result"]["status"], state["result"]["summary"], state["error"]]
    tags = [each for each in doc.all() if isinstance(each, rt.Tag)]
    bench = [each for each in tags if each.element is linked][0]
    left, bottom, right, top = bench.ink()
    corners = [link.place.OfPoint(rt.XYZ(x, y)) - plan.Origin for x in (0, 6) for y in (0, 2)]
    said["gap"] = [round((left - max([each.DotProduct(plan.RightDirection) for each in corners])) / 48 * 12, 6), round((bottom - max([each.DotProduct(plan.UpDirection) for each in corners])) / 48 * 12, 6), bench.leader]
    [beside] = [each for each in tags if each.element is bar]
    said["gap"].append(round((beside.ink()[0] - max([(each - plan.Origin).DotProduct(plan.RightDirection) for each in bar.corners()])) / 48 * 12, 6))
    said["notes"] = [each["notes"] for each in state["result"]["views"]]
    said["left"] = [each["to_tag"] for each in state["categories"]]
    gone = [doc.elements.pop(each.Id.Value) for each in tags if each.view is upper]
    window.was_undone = True
    state = window.look_again()
    said["undone"] = [state["made"], state["result"]["summary"], state["primary"]["label"]]
    doc.elements.update([(each.Id.Value, each) for each in gone])
    window.was_undone = True
    said["undone"].append(window.look_again()["made"])
    said["took"] = [window.take_back()["notices"], len([each for each in doc.all() if isinstance(each, rt.Tag)])]
    said["pick"] = reader.views_to_pick(doc)
    window.close()
    said["again"] = [control.Control(Outside()).state()["presets"], sorted(control.Control(Outside()).rules["OST_Furniture"].items())]
except Exception:
    result["error"] = traceback.format_exc()
result["text"] = dumps(said).encode("unicode_escape")
"""

# Bulk Crop Adjust's whole Python but the window, on the stand-in Revit: division, lengths read through a .NET reference, a crop
# that isn't a rectangle, a view that is turned on its sheet, and what is remembered.
CROPS_SCRIPT = r"""import sys

sys.path[:0] = [case["lib"], case["support"], case["tool"]]
import revit_crops
doc = revit_crops.project()
found = revit_crops.modules(doc)
for name in ("Autodesk", "Autodesk.Revit", "Autodesk.Revit.DB", "Autodesk.Revit.Exceptions", "pyrevit"):
    sys.modules[name] = found[name]
import bimxbert_crop_plan as plans
import bimxbert_crop_reader as reader
import bimxbert_crop_writer as writer
from bimxbert_web import remembered
from bimxbert_web.bridge import dumps

remembered.FOLDER = case["folder"]
[port for port in doc.all() if isinstance(port, revit_crops.Viewport) and port.Name == "Section 1"][0].Rotation = "Clockwise"
doc.IsWorkshared = True
words, sheets = reader.Words(doc), reader.sheets_of(doc)
views = [view for view in doc.all() if isinstance(view, revit_crops.View) and view.Name in ("Level 1", "Level 2", "Wing - Enlarged", "Section 1", "Key")]
views[0].Name = u"M\u00f6bel"
facts = [reader.read(doc, view, sheets.get(view.UniqueId, reader.OFF_SHEETS)) for view in views]
held = [reader.held(doc, view) for view in reader.views_in(doc, views + views)[0]]
settings = plans.settings_from({"sides": {"top": "1/2\""}, "annotation": True, "offsets": {"top": "1/4\""}, "detach": True})
request, errors = plans.request_from(settings, words.read)
plan = plans.Plan(facts, request, [], lambda facts, by: reader.reshaped([view for view in views if view.Id.Value == facts["view"]][0], facts, by), words)
page = plan.for_page(facts[0]["view"], reader.behind(doc))
done = writer.run(doc, plan)
remembered.write("crop-adjust", dict(settings, name=u"M\u00f6bel"))
result = {"text": dumps({"rows": [[row["name"], row["state"], row["after"]] for row in page["views"]], "measured": page["measured"], "errors": errors, "page": len(dumps(page)) > 1000,
                         "summary": done["summary"], "said": done["views"][1]["said"], "bad": words.read("wide"), "again": remembered.read("crop-adjust")["name"],
                         "surprises": len(plans.surprises(plan, plan)), "same": plans.same_run(plan, plan), "held": held, "small": words.length(0.005 / 12),
                         "events": doc.events[-1]}).encode("unicode_escape")}
"""

# Copy Scope Boxes' whole Python but the window, on the stand-in Revit: a .NET list, closures, and names that aren't ASCII.
BOXES_SCRIPT = r"""import sys, System

sys.path[:0] = [case["lib"], case["support"], case["tool"]]
import revit_links
doc = revit_links.project()
found = revit_links.modules(doc)
found["Autodesk.Revit.DB"].ElementId = revit_links.ElementId
for name in ("Autodesk", "Autodesk.Revit", "Autodesk.Revit.DB", "Autodesk.Revit.Exceptions", "pyrevit"):
    sys.modules[name] = found[name]
import bimxbert_boxes_plan as plans
import bimxbert_boxes_reader as reader
import bimxbert_boxes_writer as writer
from bimxbert_web.bridge import dumps

for workset in doc.worksets:
    workset.UniqueId = System.Guid(workset.Id.IntegerValue, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
project = reader.read(doc)
keys = [plans.key_of(link, box) for link in project["links"] for box in link["boxes"]]
plan = plans.Plan(project, [{"key": key, "name": None} for key in keys[:6]], u"\u00dc ", "", {"new": u"M\u00f6bel"}, reader.is_valid_name, lambda name: reader.is_free_workset(doc, name))
doc.refuses_copies = ("Level 2",)
done = writer.run(doc, plan)
last = doc.events[-1]
def plan_again():
    return plans.Plan(reader.read(doc), [{"key": keys[4], "name": u"M\u00f6bel 2"}], "", "", {"id": 1}, reader.is_valid_name, lambda name: True)
def turn(name):                 # as an updater of an add-in would, when Revit commits
    for box in doc.all():
        if box._name == u"M\u00f6bel 2":
            box.turned = -box.turned
again = plan_again()
doc.at_commit = turn
taken = writer.run(doc, again)["warnings"]
result = {"text": dumps({"taken": taken, "unique": project["worksets"][0]["unique"], "corners": [len(box["corners"]) for link in project["links"] for box in link["boxes"]],
                         "same": plans.same(again, plan_again()), "labels": plans.names_of_links([(u"M\u00f6bel", ""), (u"m\u00f6BEL", "")]),
                         "names": [row["name"] for row in plan.for_page()["rows"]], "summary": done["summary"], "reasons": [row["reason"] for row in done["rows"]],
                         "first": plans.first_workset(project, u"M\u00f6bel"), "wrong": plans.wrong_with(u"a|\u00f6", reader.is_valid_name), "surprises": len(plans.surprises(plan, plan)),
                         "events": last}).encode("unicode_escape")}
"""

# Align Scope Box and Align Section Box, all of their Python, on the stand-in Revit: clicks in the model and in a link that is turned, names that aren't ASCII, and one that is of no use. The modules are the same,
# so the second tool finds them loaded, as it can in pyRevit.
ALIGN_SCRIPT = r"""import imp, math, os, sys, types

sys.path[:0] = [case["lib"], case["support"], case["scope"]]
import revit_align
from revit_align import Canceled, Clicked, XYZ
doc, alerts, steps = revit_align.project(), [], []
found = revit_align.modules(doc, alerts)
found["Autodesk.Revit.DB"].ElementId = revit_align.revit_links.ElementId
found["Autodesk.Revit.DB"].ElementId.InvalidElementId = revit_align.NONE
found["pyrevit.revit"].uidoc = doc.uidoc
sys.modules.update(dict((name, module) for name, module in found.items() if not name.startswith("System")))        # that is the real one
class Guide(object):
    def __init__(self, title, steps=1, uidoc=None):
        pass
    def __enter__(self):
        return self
    def __exit__(self, *error):
        return False
    def step(self, index, text, hint=None):
        steps.append(hint)
kit = types.ModuleType("bimxbert_ui.selection_guide")
kit.SelectionGuide = Guide
sys.modules.update({"bimxbert_ui": types.ModuleType("bimxbert_ui"), "bimxbert_ui.selection_guide": kit})
scope = imp.load_source("align_scope", os.path.join(case["scope"], "script.py"))
section = imp.load_source("align_section", os.path.join(case["section"], "script.py"))
doc.source.Title, doc.box._name = u"M\u00f6bel \u6771", u"Ebene \u00dc"
def turned(tool, *clicks):
    doc.uidoc.Selection.clicks = list(clicks)
    tool.main()
    frame = doc.view.GetSectionBox().Transform.BasisX
    return round(math.degrees(doc.box.turned if tool is scope else math.atan2(frame.Y, frame.X)), 6)
box = Clicked(doc.box)
said = [turned(scope, Clicked(doc.wall, "side", XYZ(9, 9, 4)), box), turned(scope, Canceled(), Clicked(doc.source.wall, link=doc.link), box), turned(scope, Canceled(), Clicked(doc.source.wall, link=doc.link), box),
        turned(scope, Clicked(doc.arc), box), turned(section, Clicked(doc.grid)), turned(section, Clicked(doc.wall, "top", XYZ(9, 9, 9)))]
doc.uidoc.Selection.selected = [doc.wall.Id]
said += [turned(section), turned(section, Clicked(doc.table, "edge", doc.table.frame.OfPoint(XYZ(-2, -1.5, 2.5)))), turned(section, Clicked(doc.wall, "refused", XYZ(0, 5, 0)))]
result = {"alerts": [each.encode("unicode_escape") for each in alerts], "said": said, "steps": steps, "left": len(doc.uidoc.Selection.selected), "events": doc.events[-1]}
"""

# 3D by Selection's whole Python but the window, on the stand-in Revit: names that aren't ASCII, a real Double for lengths, a room in a link that is turned, and two views, one of them in another folder.
SELECTION_SCRIPT = r"""import sys, types

sys.path[:0] = [case["lib"], case["support"], case["tool"]]
import revit_selection
doc = revit_selection.project()
found = revit_selection.modules(doc)
found["Autodesk.Revit.DB"].ElementId = revit_selection.ElementId
sys.modules.update(dict((name, module) for name, module in found.items() if not name.startswith("System")))
import bimxbert_select3d_reader as reader
import bimxbert_select3d_rules as rules
import bimxbert_select3d_writer as writer
from bimxbert_web.bridge import dumps

doc.source.Title, doc.source.room.own, doc.source.room.Number = u"M\u00f6bel \u6771", u"K\u00fcche", u"\u00dc1"
picked = reader.Picked(doc)
picked.add([revit_selection.Reference(doc.link, doc.source.room)])
items, box, without = picked.look()
places = reader.places_of(doc)
name = rules.suggested(items, u"J\u00fcrgen", reader.names_of_views(doc))
view, notes = writer.make(doc, "3D by Selection", name, places[0], rules.grown(box, 2.0))
picked.add([revit_selection.Reference(doc.chair), revit_selection.Reference(doc.ghost)])
more = picked.look()
second, others = writer.make(doc, "3D by Selection", rules.suggested(more[0], u"J\u00fcrgen", reader.names_of_views(doc)), places[1], rules.grown(more[1], 0.5))
lengths = reader.Lengths(doc)
kept = rules.with_kept({}, u"c:\\k\u00fcche.rvt", places[1]["key"], 2, lambda settings: True)
result = {"text": dumps({"what": rules.what(items), "names": [view.Name, second.Name], "texts": [view.texts, second.texts], "notes": notes + others, "low": [round(each, 6) for each in box[0]], "more": rules.what(more[0]),
                         "without": rules.left_out(more[2]), "kept": rules.kept_for(kept, u"c:\\k\u00fcche.rvt"), "first": rules.first_place(places, ""), "events": doc.events[-1],
                         "problem": rules.problem_of_name(u"a|\u00f6", reader.names_of_views(doc), reader.DB.NamingUtils.IsValidName), "offset": lengths.text(lengths.first)}).encode("unicode_escape")}
"""

# Curve Boolean's whole Python but the window, on the stand-in Revit: regions of a square, a circle and an ellipse, complex numbers for where round things meet, an offset, and names that aren't ASCII.
BOOLEAN_SCRIPT = r"""import sys, types

sys.path[:0] = [case["lib"], case["support"], case["tool"]]
import revit_regions
doc = revit_regions.project()
found = revit_regions.modules(doc)
del found["System.Collections.Generic"], found["System.Collections"], found["System"]           # the real ones
sys.modules.update(found)
import bimxbert_boolean_curves as curves
import bimxbert_boolean_plan as plans
import bimxbert_boolean_regions as regions
import bimxbert_boolean_writer as writer
from bimxbert_web.bridge import dumps

doc.fills[0]._name = u"M\u00f6bel \u6771"
measures = curves.Measures(doc)
fills, styles = curves.fills_of(doc), curves.styles_of(doc)
def made(elements, **sent):
    selected = curves.Selected(doc, doc.view, elements)
    arrangement = regions.Arrangement(selected.sources)
    settings = plans.settings_in(sent, len(arrangement.regions), [each["id"] for each in fills], [each["id"] for each in styles], curves.outputs_of(doc, selected.frame, fills)[0])
    shapes = plans.shapes(arrangement, settings, measures.read(settings["offset"]), selected.offset)
    page = plans.regions_for_page(arrangement, measures.area)
    new, notes = writer.make(doc, "Curve Boolean", selected, shapes, settings)
    return [each["area"] for each in page], plans.in_words(shapes, settings["output"]), notes
lines = made(doc.all_lines, selected=[0, 1, 2, 3])
fill = [each["id"] for each in fills if each["name"] == u"M\u00f6bel \u6771"][0]
filled = made(doc.all_lines, selected=[3], output="fills", fill=fill, offset="6\"", delete=True)
round_ones = made(revit_regions.draw(doc, revit_regions.ellipse(0, 0, 12, 6), revit_regions.ellipse(6, 0, 4, 9)), selected=[0, 1], output="masks")
try:
    made(revit_regions.draw(doc, revit_regions.ellipse(0, 0, 12, 6)), selected=[0], offset="1'")
    why = ""
except regions.NoRegions as reason:
    why = u"{}".format(reason)
try:
    measures.read(u"\u00fc")
except regions.NoRegions as reason:
    wrong = u"{}".format(reason)
region = [each for each in doc.all() if isinstance(each, revit_regions.FilledRegion)][0]
import time
import bimxbert_boolean_offsets as offsets
began = time.time()
tiles = regions.Arrangement([regions.Segment(*ends) for at in range(21) for ends in (((at, 0), (at, 20)), ((0, at), (20, at)))])
groups = tiles.region_groups(range(400), False)
inset = [[[regions.Segment((x + dx, y + dy), (x + ex, y + ey)) for dx, dy, ex, ey in ((.1, .1, .9, .1), (.9, .1, .9, .9), (.9, .9, .1, .9), (.1, .9, .1, .1))]] for x, y in [min(edge.a for edge in group[0]) for group in groups]]
for new, old in zip(inset, groups):
    offsets.validate_group(new, old, -.1)
offsets.validate_disjoint(inset)
seconds = time.time() - began
result = {"text": dumps({"lines": lines, "filled": filled, "round": round_ones, "why": why, "wrong": wrong, "names": [each["name"] for each in fills], "gone": [line.IsValidObject for line in doc.all_lines],
                         "tiles": len(groups), "seconds": seconds, "size": round(sum(curve.Length for curve in region.loops[0]), 6), "events": doc.events[-1]}).encode("unicode_escape")}
"""

# Custom Spot Elevation's whole Python but the window, on the stand-in Revit: the firm's labels from their file, what Revit can measure, a label that is added to a family and isn't ASCII, and one that is there.
SPOT_SCRIPT = r"""import io, os, sys

sys.path[:0] = [case["lib"], case["support"], case["tool"]]
import revit_spots
doc = revit_spots.project()
found = revit_spots.modules(doc)
sys.modules.update(dict((name, module) for name, module in found.items() if not name.startswith("System")))
import bimxbert_spot_reader as reader
import bimxbert_spot_symbols as symbols
import bimxbert_spot_words as words
import bimxbert_spot_writer as writer
from bimxbert_web.bridge import dumps

reader.Enum = found["System"].Enum
with io.open(os.path.join(case["tool"], "labels.json"), "r", encoding="utf-8-sig") as stream:
    vocabulary = words.vocabulary_in(stream.read())
doc.ceiling.kind.FamilyName, doc.ceiling.kind._name = u"Decke \u6771", u"T\u00fcr"
what = reader.clicked(doc, doc.ceiling)
suggested = words.suggested(vocabulary, what["family"], what["type"], what["category"])
clicked, head = revit_spots.click(doc.counter, "counter:SURFACE", 5, 3), revit_spots.XYZ(9, 0, 6)
kind, level = doc.usual, doc.levels[1]
places = reader.places(doc, doc.view, clicked)
tried = writer.try_out(doc, doc.view, places, head, kind, level)
label = words.label_in(u"m\u00f6bel \u6771", "T.O.", vocabulary)
symbol = reader.symbol_of(doc, kind)
new = symbols.add(doc, symbol.Family, label, reader.name_of(symbol))
spot, notes = writer.place(doc, "Custom Spot Elevation", doc.view, tried, head, kind, level, label, new)
family = reader.symbol_of(doc, kind).Family
there = [shown for shown, _ in symbols.read(doc, family).values()]
second, others = writer.place(doc, "Custom Spot Elevation", doc.view, tried, head, kind, level, label, reader.kinds_of(doc, family)[label])
wrong = ""
try:
    words.vocabulary_in(u'{"prefixes": 5}')
except ValueError as reason:
    wrong = u"{}".format(reason)
result = {"text": dumps({"what": what, "suggested": suggested, "label": label, "notes": notes, "others": others, "type": spot.kind._name, "again": second.GetTypeId() == spot.GetTypeId(), "height": tried["at"].Z, "wrong": wrong,
                         "labels": [each["label"] for each in words.all_labels(vocabulary, there) if each["there"]], "events": doc.events[-1]}).encode("unicode_escape")}
"""

# Material Legend's whole Python but the window, on the stand-in Revit: a real Guid and String, .NET lists, a record that is kept as
# text, and names that aren't ASCII. The second run reads what the first one marked.
LEGEND_SCRIPT = r"""import sys

sys.path[:0] = [case["lib"], case["support"], case["tool"]]
import revit_legends
doc = revit_legends.project()
found = revit_legends.modules(doc)
found["Autodesk.Revit.DB"].ElementId = revit_legends.ElementId
for name in ("Autodesk", "Autodesk.Revit", "Autodesk.Revit.DB", "Autodesk.Revit.DB.ExtensibleStorage", "Autodesk.Revit.Exceptions", "pyrevit"):
    sys.modules[name] = found[name]
import bimxbert_legend_plan as plans
import bimxbert_legend_reader as reader
import bimxbert_legend_writer as writer
from bimxbert_web.bridge import dumps

def planned(state):
    snapshot = reader.project(doc, doc.ActiveView)
    if state["target"] not in plans.NEW_TARGETS:
        reader.look_at(doc, snapshot, state["target"])
    return snapshot, plans.build_plan(snapshot, state)
snapshot = reader.project(doc, doc.ActiveView)
start = plans.init_payload(snapshot, doc.Title, reader.scope(doc, doc.ActiveView))
rows = [{"material_id": each["id"], "label": each["first_label"]} for each in start["materials"] if each["in_use"]][:5]
state = dict(start["state"], rows=rows, new_name=u"M\u00f6belplatten")
snapshot, plan = planned(state)
first = writer.run(doc, snapshot, plan)
state = dict(state, target=first["view"], rows=rows[1:] + [dict(rows[0], label=u"\u00c4-1 Filz")])
snapshot, again = planned(state)
second = writer.run(doc, snapshot, again)
snapshot, last = planned(state)
result = {"text": dumps({"labels": [row["label"] for row in last["rows"]], "pills": [row["pill"]["text"] for row in last["rows"]], "first": first, "second": second,
                         "types": sorted(name for name in snapshot["type_names"] if name.startswith("Legend_")), "used": len(reader.in_views(doc, [doc.ActiveView])[0]),
                         "surprises": len(plans.surprises(again, again)), "page": len(dumps(again)) > 1000, "status": last["status"], "events": doc.events[-1]}).encode("unicode_escape")}
"""

# Legend Labels' whole Python but the window, on the stand-in Revit: a real Guid, String and DateTime, a record that is kept as text,
# and values that aren't ASCII. The second run reads what the first one kept, and the third has nothing to do.
LABELS_SCRIPT = r"""import sys

sys.path[:0] = [case["lib"], case["support"], case["tool"]]
import revit_labels
doc = revit_labels.project()
found = revit_labels.modules(doc)
found["Autodesk.Revit.DB"].ElementId = revit_labels.ElementId
for name in ("Autodesk", "Autodesk.Revit", "Autodesk.Revit.DB", "Autodesk.Revit.DB.ExtensibleStorage", "Autodesk.Revit.Exceptions", "pyrevit"):
    sys.modules[name] = found[name]
import bimxbert_labels_plan as plans
import bimxbert_labels_reader as reader
import bimxbert_labels_rules as rules
import bimxbert_labels_writer as writer
from bimxbert_web.bridge import dumps

first = reader.look(doc, doc.legend)
state = dict(plans.first_state(first), names=["Type Mark", u"Gr\u00f6\u00dfe", "Description"], with_names=True, position="Top Center")
doc.parts[0].kind.says.append((u"Gr\u00f6\u00dfe", u"\u00c4-1"))
first = reader.look(doc, doc.legend)
added = writer.run(doc, doc.legend, first, plans.build(first, state))
doc.parts[0].kind.say(u"Gr\u00f6\u00dfe", u"\u00c4-2")
doc.parts[3].drag(1, 1)
second = reader.look(doc, doc.legend)
plan = plans.build(second, plans.first_state(second))
updated = writer.run(doc, doc.legend, second, plan)
last = reader.look(doc, doc.legend)
result = {"text": dumps({"added": added, "updated": updated, "names": plans.first_state(last)["names"], "when": [len(note["record"]["when"]) for note in last["notes"]],
                         "same": sorted(set(row["status"] for row in plans.build(last, plans.first_state(last))["rows"])), "surprises": len(plans.surprises(plan, plan)),
                         "lines": [rules.tidy(note["text"]) for note in last["notes"]], "parameters": [each["name"] for each in rules.coverage([each["values"] for each in last["components"]])],
                         "events": doc.events[-1]}).encode("unicode_escape")}
"""

# 3D by Workset's and 3D by Scope Box's whole Python but the window, on the stand-in Revit: names that aren't ASCII, a class with a setter-only Name, and
# a run of each. The modules are the same, so the second tool finds them loaded, as it can in pyRevit.
VIEWS_SCRIPT = r"""import sys

sys.path[:0] = [case["lib"], case["support"], case["tool"]]
import revit_3d
doc = revit_3d.project()
found = revit_3d.modules(doc)
for name in ("Autodesk", "Autodesk.Revit", "Autodesk.Revit.DB", "Autodesk.Revit.Exceptions", "pyrevit"):
    sys.modules[name] = found[name]
import bimxbert_views3d_reader as reader
import bimxbert_views3d_rules as rules
import bimxbert_views3d_writer as writer
from bimxbert_web.bridge import dumps
from json import loads

def run(tool, names):
    project = reader.read(doc, tool)
    state = dict(rules.first_state(project, tool, {}), checked=[source["id"] for source in project["sources"] if source["name"] in names])
    plan = rules.build(project, tool, loads(dumps(state)), reader.is_valid_name)
    again = rules.build(reader.read(doc, tool), tool, state, reader.is_valid_name)
    done = [writer.make(doc, tool, plan, row) for row in plan["make"]]
    kept = loads(dumps(rules.to_keep(plan)))
    return {"primary": plan["primary"], "surprises": rules.surprises(plan, again), "report": rules.report(plan, done), "first": rules.first_state(project, tool, kept) == dict(state, checked=[]),
            "details": [source["detail"] for source in project["sources"]], "folders": [rules.folder_name(folder) for folder in project["folders"]]}

worksets = run("3d-by-workset", (u"M\u00f6bel", "Links"))
boxes = run("3d-by-scope-box", (u"M\u00f6bellager", "Core"))
views = dict((view.Name, view) for view in doc.views())
turned = [each for each in doc.all() if isinstance(each, revit_3d.ScopeBox) and each.turned == 0.4][0]
off = max(abs(a - b) for one, other in zip(views[u"3D SCOPE BOX - M\u00f6bellager"].corners(), revit_3d.corners_of(turned)) for a, b in zip(one, other))
result = {"text": dumps({"worksets": worksets, "boxes": boxes, "off": off < 0.0001, "seen": sorted(views[u"3D WORKSET - M\u00f6bel"].worksets.items()), "texts": views["3D WORKSET - Links"].texts,
                         "events": doc.events[-1]}).encode("unicode_escape")}
"""

# Replace Element's whole Python but the window, on the stand-in Revit: parameters by their numbers and GUIDs, .NET lists of references, and names that aren't
# ASCII. First three chairs become cabinets, two of them with tags, and then two come back as stools.
REPLACE_SCRIPT = r"""import sys

sys.path[:0] = [case["lib"], case["support"], case["tool"]]
import revit_replace
doc = revit_replace.project()
doc.chairs[0].said = dict(doc.chairs[0].said, Comments=u"F\u00fcr M\u00f6bel")
doc.adds_level, doc.kinds["Oak"].Family.flips = False, "facing"
revit_replace.Dimension(doc, [doc.chairs[0], doc.table, doc.door.Host])
found = revit_replace.modules(doc)
for name in ("Autodesk", "Autodesk.Revit", "Autodesk.Revit.DB", "Autodesk.Revit.Exceptions", "pyrevit"):
    sys.modules[name] = found[name]
import bimxbert_replace_reader as reader
import bimxbert_replace_rules as rules
import bimxbert_replace_writer as writer
from bimxbert_web.bridge import dumps

def run(keys, name, **state):
    kind = doc.kinds[name]
    elements = reader.read(doc, keys)
    target = writer.probe(doc, kind, elements)
    plan = rules.build(elements, target, dict(state, type=kind.UniqueId))
    done, new = writer.run(doc, plan, elements)
    return {"groups": [dict((key, value) for key, value in group.items() if key != "ids") for group in plan["groups"]], "primary": plan["primary"], "done": done,
            "surprises": rules.surprises(plan, plan)}, new

first, new = run([each.UniqueId for each in doc.chairs], u"60 x 200 gr\u00fcn", pinned=True)
said = [doc.GetElement(key).said for key in new]
second, last = run(new[:2], "Oak")
result = {"text": dumps({"first": first, "second": second, "types": reader.types(doc, reader.read(doc, last)), "marks": [each.get("Mark") for each in said], "comments": said[0].get("Comments"),
                         "tags": [len(each.on) for each in doc.all() if isinstance(each, revit_replace.IndependentTag)], "events": doc.events[-1]}).encode("unicode_escape")}
"""

# Tag Doctor's whole Python but the window, on the stand-in Revit: tags of elements, materials and rooms, sets of numbers, curly quotation marks, and names that aren't ASCII. First the list, then
# a sheet that is read, and then each of the three things that it can do.
DOCTOR_SCRIPT = r"""import sys

sys.path[:0] = [case["lib"], case["support"], case["tool"]]
import revit_doctor
doc = revit_doctor.project()
doc.materials[1]._name = u"Fl" + unichr(228) + u"che"
umlaut = unichr(214)
doc.PathName, doc.ProjectInformation = u"C:\\" + umlaut + u"\\Haus.rvt", revit_doctor.plain(Number="24102", OrganizationName=u"B" + umlaut + u"HM & Co")
doc.share(umlaut + u"B-W" + unichr(228) + u"nde", umlaut + u"B-Decken", umlaut + u"B-T" + unichr(252) + u"ren", "Workset1")
found = revit_doctor.modules(doc)
for name in ("Autodesk", "Autodesk.Revit", "Autodesk.Revit.DB", "Autodesk.Revit.Exceptions", "pyrevit"):
    sys.modules[name] = found[name]
import bimxbert_doctor_owners as owners
import bimxbert_doctor_reader as reader
import bimxbert_doctor_rules as rules
import bimxbert_doctor_views as views
import bimxbert_doctor_writer as writer
from bimxbert_web import remembered
from bimxbert_web.bridge import dumps
from bimxbert_web.projects import key_of

def link(name, number, firm, *worksets):
    source = revit_doctor.Document(name)
    source.ProjectInformation = revit_doctor.plain(Number=number, OrganizationName=firm)
    source.share(*worksets)
    return name, reader.signs_of(source, name)
others = dict([link(u"K" + umlaut + u"LN_24102", "", ""), link("ARCH", "", "Ellis Vance"), link("FFE", "", u"b" + unichr(246) + u"hm & co", "Core", "Shell", "Stairs"), link("LAND", "", "", umlaut.lower() + u"b - Beete"), link("SITE", "", "")])
remembered.FOLDER = case["folder"]
where = key_of(doc)
for name, whose in (("SITE", "theirs"), (u"K" + umlaut + u"LN", "ours")):
    remembered.write("doctor", owners.with_answer(remembered.read("doctor"), where, name, whose, remembered.fits))
answers = owners.answers_in(remembered.read("doctor"), where)
whose = owners.guess(reader.signs_of(doc, doc.Title), others, answers)

sheets = reader.sheets_of(doc)
there = reader.views_in(doc, "sheets", doc.uidoc.ActiveView, sheets)
shown = reader.shown_in(there, sheets)
def look(project, tag):
    facts = reader.look(project, tag, shown[tag.OwnerViewId.Value])
    return dict(facts, near=reader.beside(project, tag, facts))
def model():
    project = reader.Project(doc, doc.uidoc)
    tags = [look(project, tag) for tag in reader.tags_in(doc, shown)]
    notes = [note for note in [reader.look_at_note(project, note, shown[note.OwnerViewId.Value]) for note in reader.notes_in(doc, shown)] if note is not None]
    places = reader.view_facts(project, there, sheets)
    return project, tags, notes, places, rules.build(tags, notes, places, project.marks())

project, tags, notes, places, first = model()
tour = views.Tour(doc.uidoc, rules.reading(first["rows"], places))
stops = []
while True:
    stop = tour.go_on()
    if stop is None:
        break
    stops.append(stop["name"])
    second = model()[4]
tour.end()
seen_before = dict((tag["id"], tag) for tag in tags)
def judge(tag):
    facts = look(project, tag)
    seen = rules.judge(facts, rules.over(facts, notes, places[facts["view"]]))
    return seen["action"] if seen else "", facts
done = []
for action in ("refresh", "reattach", "delete"):
    rows = [row for cause in first["causes"] if cause["action"] == action for row in cause["rows"]]
    done.append(writer.act(doc, doc.uidoc, action, [{"id": row["id"], "name": row["tag"], "facts": seen_before[row["id"]]} for row in rows], judge))
third = model()[4]
result = {"text": dumps({"first": first["counts"], "second": second["counts"], "third": third["counts"], "titles": [cause["title"] for cause in second["causes"]], "stops": stops, "done": done,
                         "whose": whose, "answers": answers, "project": where, "prints": [row["prints"] for row in second["rows"]], "log": doc.uidoc.log[:3], "events": doc.events[-1]}).encode("unicode_escape")}
"""

# Sheet Export with the real .NET around it: files, folders, processes and memory. Revit is made up, and writes small PDFs. Names have letters that aren't ASCII.
EXPORT_SCRIPT = r"""import io, json, os, sys, types
import clr
clr.AddReference("WindowsBase")
import System.Windows.Threading
sys.path[:0] = [case["lib"], case["tool"]]
kitchen = u"K" + unichr(252) + u"che " + unichr(26481)

class Named(object):
    def __init__(self, **values):
        self.__dict__.update(values)
class ElementId(object):
    InvalidElementId = None
    def __init__(self, value):
        self.Value = value
class ViewSheet(object):
    IsPlaceholder = IsTemplate = AreImportCategoriesHidden = ArePointCloudsHidden = False
    CanBePrinted = IsValidObject = True
    ViewType = "Sheet"
    def __init__(self, key, number, name):
        self.Id, self.SheetNumber, self.Name = ElementId(key), number, name
    def GetOrderedParameters(self):
        return [Named(Id=ElementId(9), Definition=Named(Name=u"Gr" + unichr(246) + u"sse"), StorageType="String", AsString=lambda: u"A" + unichr(8320))]
    def GetAllPlacedViews(self):
        return []
    def GetAllViewports(self):
        return Named(Count=0)
class Options(object):
    Combine, FileName, StopOnError, AlwaysUseRaster, MergedViews = True, "", False, False, False
    def Dispose(self):
        pass
class PDFExportOptions(Options):
    pass
class DWGExportOptions(Options):
    pass
class Collector(object):
    def __init__(self, doc):
        self.doc = doc
    def OfClass(self, kind):
        return [each for each in self.doc.sheets if isinstance(each, kind)]
def pdf(words):
    parts = ["<</Type /Catalog /Pages 2 0 R>>", "<</Type /Pages /Kids [3 0 R] /Count 1>>", "<</Type /Page /Parent 2 0 R /MediaBox [0 0 99 99] /Resources <<>> /Contents 4 0 R>>",
             "<</Length %d>>\nstream\n%s\nendstream" % (len(words), words)]
    text, places = "%PDF-1.4\n", []
    for number, part in enumerate(parts):
        places.append(len(text))
        text += "%d 0 obj\n%s\nendobj\n" % (number + 1, part)
    return text + "xref\n0 5\n0000000000 65535 f \n" + "".join(["%010d 00000 n \n" % place for place in places]) + "trailer\n<</Size 5 /Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % len(text)
class Doc(object):
    Title, PathName, IsValidObject, IsModifiable, IsModelInCloud, IsWorkshared, ActiveView = u"Haus " + kitchen, u"C:\\" + kitchen + u"\\Haus.rvt", True, False, False, False, None
    Application = Named(VersionNumber="2026")
    ProjectInformation = Named(GetOrderedParameters=lambda: [])
    def __init__(self):
        self.sheets, self.calls = [ViewSheet(11, "A-1", kitchen), ViewSheet(12, "A-2", "Bath"), ViewSheet(13, "A-3", "Fails")], []
    def GetElement(self, key):
        return None
    def Export(self, folder, *rest):
        ids, options = rest[-2], rest[-1]
        sheet = [each for each in self.sheets if each.Id is ids[0]][0]
        self.calls.append(sheet.SheetNumber)
        if sheet.Name == "Fails":
            raise System.InvalidOperationException("The printer says " + kitchen)
        if isinstance(options, PDFExportOptions):
            with open(os.path.join(folder, options.FileName + ".pdf"), "wb") as stream:
                stream.write(pdf("BT ET %% " + "".join(map(chr, range(128, 256)))))
        else:
            with io.open(os.path.join(folder, rest[0] + ".dwg"), "w", encoding="utf-8") as stream:
                stream.write(u"AC1032 " + sheet.Name + u"\n" + u"-" * 4096)
            with io.open(os.path.join(folder, "logo.png"), "w", encoding="utf-8") as stream:
                stream.write(u"the same for all")
        return True

import System
nothing = Named(ListNames=lambda doc: [], FindByName=lambda doc, name: None)
db = types.ModuleType("pyrevit.DB")
for name, value in dict(ElementId=ElementId, ViewSheet=ViewSheet, ImportInstance=type("I", (object,), {}), PointCloudInstance=type("P", (object,), {}), ViewSheetSet=type("S", (object,), {}), FilteredElementCollector=Collector,
                        PDFExportOptions=PDFExportOptions, DWGExportOptions=DWGExportOptions, ExportPDFSettings=nothing, ExportDWGSettings=nothing, StorageType=Named(String="String"),
                        ViewType=Named(**dict((key, key) for key in ("FloorPlan", "CeilingPlan", "Elevation", "Section", "ThreeD", "AreaPlan", "EngineeringPlan", "Detail"))),
                        BuiltInParameter=Named(SHEET_NUMBER=1, SHEET_NAME=2)).items():
    setattr(db, name, value)
doc = Doc()
host = types.ModuleType("bimxbert_web.host")
class Window(object):
    def __init__(self):
        self.waiting, self.heard, self._disposed = [], [], False
        self.Dispatcher = Named(BeginInvoke=lambda priority, work: self.waiting.append(work))
    def post_event(self, name, data=None):
        self.heard.append((name, json.loads(dumps(data))))
host.WebToolWindow, host.WebView2HostError = Window, Exception
revit = types.ModuleType("pyrevit.revit")
revit.doc = doc
pyrevit = types.ModuleType("pyrevit")
pyrevit.DB, pyrevit.revit, pyrevit.forms = db, revit, types.ModuleType("pyrevit.forms")
sys.modules.update({"pyrevit": pyrevit, "pyrevit.DB": db, "pyrevit.revit": revit, "pyrevit.forms": pyrevit.forms, "bimxbert_web.host": host})
from bimxbert_web.bridge import dumps
import imp
script = imp.load_source("export_script", os.path.join(case["tool"], "script.py"))
script.remembered.FOLDER = os.path.join(case["folder"], "remembered")
script.records.FOLDER = os.path.join(case["folder"], "records")
with io.open(os.path.join(case["tool"], "settings.json"), "r", encoding="utf-8-sig") as stream:
    settings = script.names.settings_in(stream.read())

def run(**more):
    window = script.SheetExportWindow(doc, settings)
    data = window.init_data()
    choices = json.loads(dumps(dict({"sheets": ["11", "12", "13"], "formats": ["pdf", "dwg"], "folder": case["out"], "template": u"{number} {name}", "combine": True, "combined_name": "Set", "open_folder": False}, **more)))
    plan = window.plan(choices)
    while window.look()["left"]:
        pass
    begun = window.execute(choices)
    while window.waiting:
        window.waiting.pop(0)()
    return data, plan, begun, window
data, plan, begun, window = run()
first = window.heard[-1][1]
again = run(sheets=["11", "12"], only_combined=True, template=u"{number} {Gr" + unichr(246) + u"sse}")
known = [script.is_running(*script.this_process()), script.is_running(script.this_process()[0], "1"), script.is_running(999999, "1")]
files = script.files
def says(path):
    with io.open(path, "r", encoding="utf-8") as stream:
        return stream.read().split("\n")[0]
def write(path, words):
    with io.open(path, "w", encoding="utf-8") as stream:
        stream.write(words)
target = plan["rows"][0]["files"]["dwg"]["path"]
# What .NET says of files that are there, that aren't, and that nobody can tell about
def told(path):
    try:
        return files.version_of(path)
    except Exception as error:
        return files.first_line(error)
def anything(name, version):
    return True
listed = files.listing(os.path.dirname(target))
looks = [listed[os.path.basename(target).lower()] == (files.version_of(target), os.path.basename(target)), told(target + "x"), told(os.path.dirname(target)), told(u"Q:\\nowhere\\a.pdf") != None,
         files.put_away(u"Q:\\nowhere\\.fw-123456", anything) != "", files.put_away(os.path.join(case["out"], ".fw-123456"), anything), files.listing(case["out"])["dwg"]]
# Three files that belong together: one from before, one that is new, and one that another program has open, or that has changed
def together(share, change=None):
    folder = os.path.dirname(target)
    working, places = files.working_folder(folder), [os.path.join(folder, "logo.png"), os.path.join(folder, "new.png"), target]
    pairs = [(os.path.join(working, name), place) for name, place in zip(("one", "two", "three"), places)]
    for new, _ in pairs:
        write(new, u"new")
    approved, journal = dict((place.lower(), files.version_of(place)) for place in places if os.path.exists(place)), []
    if change:
        write(change, u"changed")
    lock = System.IO.File.Open(target, System.IO.FileMode.Open, System.IO.FileAccess.Read, share) if share is not None else None
    kept = files.new_folder(case["out"], u"Before " + kitchen)
    try:
        away, said = files.put(pairs, approved, lambda: kept, journal.extend), ""
    except files.NotWritten as error:
        away, said = error.away, u"{}".format(error)
    finally:
        if lock is not None:
            lock.Close()
    left = [says(place) if os.path.exists(place) else None for place in places]
    return [said, left, files.put_away(working, anything), os.path.exists(working), sorted(os.listdir(kept)), len(away), [each[3] is not None for each in journal]]
files.WAITS = (0.01,)
locked, changed, done = together(System.IO.FileShare.Read), together(None, target), None
write(target, u"AC1032 " + kitchen)
done = together(None)
# As when Revit froze: a note of a process that is gone, while a file was on its way
gone = script.records.Records((999999, "1"), window.key)
working, kept = files.working_folder(os.path.dirname(target)), os.path.join(files.new_folder(case["out"], u"Replaced " + kitchen), os.path.basename(target))
write(os.path.join(working, os.path.basename(target)), u"half")
version = files.version_of(target)
System.IO.File.Move(target, kept)
gone.begin(sheet="11", number="A-1", name=kitchen, format="dwg", how="", path=target, working=[], index=1, of=2, title=doc.Title, year="2026", reports=case["out"], cad=[{"name": kitchen, "view": "x", "linked": True}])
gone.add(working=[working], moves=[[target, kept, [4, 5], version]])
gone.tell(replaced=os.path.dirname(kept))
later = script.SheetExportWindow(doc, settings).init_data()
# A report whose name somebody takes at the same moment, a note that is written over, and one that isn't the tool's in a working folder
write(os.path.join(case["out"], u"Report " + kitchen + u".txt"), u"theirs")
free, tries = files.free, []
def taken(path):
    tries.append(path)
    return path if len(tries) == 1 else free(path)
files.free = taken
report = files.write_new(case["out"], u"Report " + kitchen, ".txt", u"ours".encode("utf-8"))
files.free = free
note = os.path.join(case["folder"], "a", "note.json")
for words in (u"one", u"two"):
    files.write_over(note, words.encode("utf-8"))
other = files.working_folder(case["out"])
write(os.path.join(other, kitchen + u".txt"), u"theirs")
own = [os.path.basename(report), says(report), says(os.path.join(case["out"], u"Report " + kitchen + u".txt")), says(note), os.listdir(os.path.dirname(note)), files.put_away(other, lambda name, version: False)]
restored = [os.path.exists(target), says(kept)]
memory = window.outside.memory()
script.writer.ENOUGH = 1e6
low = window.outside.memory()
script.writer.PLENTY = 1e6
window.outside.rest()
def there():
    found = []
    for folder, folders, names in os.walk(case["out"]):
        found += [os.path.relpath(os.path.join(folder, name), case["out"]) for name in names + folders]
    return sorted(found)
result = {"text": dumps({"title": data["title"], "problems": plan["problems"], "begun": begun, "result": first, "events": [name for name, _ in window.heard], "files": [each for name, each in window.heard if name == "export_file"],
                         "again": again[3].heard[-1][1], "folder": again[0]["folder"], "known": known, "unfinished": later["unfinished"], "restored": restored, "memory": memory, "low": low, "there": there(),
                         "left": os.path.exists(working), "looks": looks, "own": own, "locked": locked, "changed": changed, "done": done, "ctypes": "ctypes" in sys.modules}).encode("unicode_escape")}
"""

# BIM Help, with names that aren't ASCII in the mail. Nothing is opened: only whether Windows could be asked.
HELP_SCRIPT = r"""import os, sys, types

sys.path[:0] = [case["tool"]]
def module(name, **values):
    made = types.ModuleType(name)
    made.__dict__.update(values)
    sys.modules[name] = made
    return made
asked, opened = [], []
class ChooserDialog(object):
    @staticmethod
    def ask(options, title, heading, **more):
        asked.append([key for key, _, _ in options])
        return "email"
class Named(object):
    Title, Name = u"M\u00f6bel & Co", u"Ebene 1 \u2013 \u00dcbersicht?"
Named.ActiveView = Named()
module("bimxbert_ui")
module("bimxbert_ui.chooser_dialog", ChooserDialog=ChooserDialog)
module("pyrevit", forms=module("pyrevit.forms"), revit=module("pyrevit.revit", doc=Named()), script=module("pyrevit.script"))
import script
ready = hasattr(os, "startfile")
script.EMAIL = "bim.help@quillmoor.example"
script.webbrowser = module("nobody", open=lambda address: opened.append(address) or True)
script.main()
result = {"asked": asked, "opened": opened, "ready": ready, "kind": type(opened[0]).__name__}
"""

# Type Mark Sync's whole Python but the window, on the stand-in Revit: a real HashSet, names that aren't ASCII, and a workbook by
# the xlsxwriter that pyRevit brings along.
MARKS_SCRIPT = r"""import datetime, sys

sys.path[:0] = [case["lib"], case["support"], case["tool"]]
sys.path.append(case["packages"])
import revit_marks
doc = revit_marks.project(workshared=True)
moebel = revit_marks.Material(doc, u"M\u00f6belplatte", u"M\u00d6-01")
kind = revit_marks.FloorType(doc, u"M\u00d6-07 F\u00fc\u00dfe", [("Finish1", 0.5, moebel)], u"M\u00d6-07")
code = revit_marks.FloorType(doc, u"WD-07 \u00c4hnlich", [("Finish1", 0.5, revit_marks.named(doc, "Oak, white"))], "WD-07")
doc.unheard = {revit_marks.named(doc, "Raised floor").Id.Value: u"Ren\u00e9"}
found = revit_marks.modules(doc)
found["Autodesk.Revit.DB"].ElementId = revit_marks.ElementId
for name in ("Autodesk", "Autodesk.Revit", "Autodesk.Revit.DB", "Autodesk.Revit.Exceptions", "pyrevit"):
    sys.modules[name] = found[name]
import bimxbert_typemark_plan as plans
import bimxbert_typemark_reader as reader
import bimxbert_typemark_writer as writer
import bimxbert_typemark_export as export
from bimxbert_web.bridge import dumps

letters = reader.refused_letters()
def planned(state):
    return plans.Plan(reader.project(doc, True), state, letters, reader.is_valid_name)
state = {"generic": True, "rename": True, "checked": [row["key"] for row in reader.project(doc, True)["rows"]], "marks": {kind.UniqueId: u"M\u00d6-02"},
         "names": {kind.UniqueId: u"F\u00fc\u00dfe neu"}}
plan = planned(state)
page = plans.types_for_page(plan.project, reader.in_view(doc, doc.ActiveView)[0], reader.selected(doc, revit_marks.plain(Selection=revit_marks.Selection(doc.first)))[0],
                            lambda feet: reader.in_words(doc, feet))
made = export.workbook(plan.sheet(plan.order), [(u"Project", u"M\u00f6bel")], "Type Mark Sync", "BIMxBert", datetime.datetime(2026, 12, 28, 9, 30))
with open(case["file"], "wb") as stream:
    stream.write(made)
borrowed = len(reader.to_borrow(doc, [each["type_id"] for each in plan.changes.values()]))
done = writer.run(doc, plan)
after = planned(state)
result = {"text": dumps({"letters": "".join(letters), "page": page, "model": plan.for_page(), "done": done, "left": sorted(after.types[key]["type_name"] for key in after.changes),
                         "surprises": len(plans.surprises(plan, plan)), "borrowed": borrowed,
                         "name": kind._name, "code": code._name, "events": doc.events[-1]}).encode("unicode_escape")}
"""

# Materials Batch's whole Python but the window, on the stand-in Revit and with the real Excel.
MATERIALS_WINDOW_SCRIPT = r"""import os, sys, traceback

sys.path[:0] = [case["lib"], case["support"], case["tool"]]
os.environ["LOCALAPPDATA"] = case["folder"] + "\\local"
import revit_materials
doc = revit_materials.project()
found = revit_materials.modules(doc)
found["Autodesk.Revit.DB"].ElementId = revit_materials.ElementId
for name in ("Autodesk", "Autodesk.Revit", "Autodesk.Revit.DB", "Autodesk.Revit.Exceptions", "pyrevit"):
    sys.modules[name] = found[name]
import bimxbert_materials_control as control
import bimxbert_materials_excel as excel
import bimxbert_materials_library as library
import bimxbert_materials_reader as reader
import bimxbert_materials_writer as writer
from bimxbert_web import remembered
from bimxbert_web.bridge import dumps

class Outside(object):
    standards = os.path.join(case["tool"], "standards.csv")
    def title(self): return doc.Title
    def project(self): return reader.project(doc)
    def run(self, rows, comments, values, patterns): return writer.run(doc, rows, comments, values, patterns)
    def can_undo(self, numbers): return not reader.to_borrow(doc, numbers)
    def key(self): return reader.key_of(doc)
    def folder(self): return reader.folder_of(doc)
    def now(self): return "2026-12-28 09:30"
    def new_session(self): return excel.ExcelSession()
    def remembered(self): return remembered.read("materials-batch")
    def remember(self, more): remembered.write("materials-batch", dict(remembered.read("materials-batch"), **more))

def type_in(session, path, cells):
    get, call = excel._com_get, excel._com_call
    books = get(session.app(), "Workbooks")
    wb = call(books, "Open", path)
    sheets = get(wb, "Worksheets")
    sheet = get(sheets, "Item", "Materials")
    for address, value in cells.items():
        if value.startswith("="):       # the tool's own columns are text, in which nothing is worked out
            excel._set_range_property(sheet, address, "NumberFormat", "General", session)
        excel._set_range_property(sheet, address, "Formula", value, session)
    call(wb, "Save")
    call(wb, "Close", False)
    excel._release_all([books, wb, sheets, sheet], session)
    excel._collect()

result, said = {}, {}
window = control.Control(Outside())
try:
    state = window.choose(os.path.join(case["folder"], "Liste.csv"), "table")
    window.importing.save()
    assert window.importing.saved, window.importing.failure
    said["saved"], said["pid"] = len(window.importing.saved), window.session.pid
    window.importing = None
    state = window.state()
    path = state["library"]["path"]
    state = window.apply(state["revision"])
    said["first"], said["again"] = [state["done"]["status"], len(state["done"]["applied"]), state["done"]["skipped"]], state["primary"]["label"]
    # Another run, in which Revit refuses the new Mark of one material and takes a leftover's new name.
    board = [each for each in doc.all() if getattr(each, "_name", "") == u"_M\u00d6-01_M\u00f6belplatte"][0]
    board.locked = True
    state = window.change(lambda now: now.edit_mark(u"M\u00d6-01", u"M\u00d6-09"))
    carpet = [row for row in state["rows"] if row["leftover"] and row["mark"] == "CP-01"][0]
    state = window.change(lambda now: now.choose([carpet["key"]], "retire"))
    state = window.apply(state["revision"])
    said["second"] = [state["done"]["status"], [each["name"] for each in state["done"]["applied"]], [[each["name"], "Mark" if "Mark" in each["reason"] else each["reason"]] for each in state["done"]["skipped"]]]
    said["library"], said["edits"] = [row["mark"] for row in library.read_library(path)["rows"]], state["edits"]
    board.locked = False
    state = window.apply(state["revision"])
    said["third"] = [state["done"]["status"], state["done"]["undo"]]
    said["materials"] = [[each.values["ALL_MODEL_MARK"], each._name] for each in doc.all() if getattr(each, "_name", "").startswith((u"_M\u00d6", "_Fuge"))]
    # What people type in Excel: a number, a line break, and formulas. The next version has to come back as it was planned all the same.
    columns = dict((text, letter) for letter, text in library.read_library(path)["raw_rows"][0]["values"].items())
    type_in(window.session, path, {columns["Transparency"] + "3": "15", columns["Comments"] + "3": u"ge\u00f6lt" + chr(10) + "matt", columns["Name"] + "4": '="Fu"&"ge"', columns["Comments"] + "4": "=1+1"})
    state = window.reload()
    said["typed"] = [[row["name"], row["comments"], row["cells"]["ShadingTransparency"]] for row in window.open.library["rows"]][1:]
    state = window.change(lambda now: now.edit_look([u"M\u00d6-09"], "surface_fg", {"color": "10,20,30"}))
    state = window.apply(state["revision"])
    said["fourth"] = [state["done"]["status"], state["done"]["message"], state["blocked"]]
    state = window.change(lambda now: now.edit_name("WD-02", "Walnut, oiled"))
    doc.made[1]._Transparency = 13
    doc.made[1].values = dict(doc.made[1].values, ALL_MODEL_INSTANCE_COMMENTS="x")
    state = window.apply(state["revision"])
    said["surprise"] = [each["name"].split(",")[0] for each in state["changed"]]
    said["events"] = len([event for event in doc.events if event.startswith("one step")])
except Exception:
    result["error"] = traceback.format_exc()
finally:
    session = window.session
    window.close()
    said["session"] = "closed" if session is None or session.closed else "open"
result["text"] = dumps(said).encode("unicode_escape")
"""

# Materials Batch's library on the engines: .NET's File with its locks, and, where Excel is installed, a hidden Excel of its own.
# The session is ended with its default, which shows the window instead of closing it if someone opened a file in it meanwhile.
MATERIALS_SCRIPT = r"""import io
import os
import sys
import traceback
import clr
from System.IO import File, FileAccess, FileAttributes, FileMode, FileShare, FileStream
from System.Threading import Thread, ThreadStart, ApartmentState

sys.path[:0] = [case["lib"], case["tool"]]
os.environ["LOCALAPPDATA"] = case["folder"]
result = {}

def at(name):
    return os.path.join(case["folder"], name)

def write(path, content):
    with open(path, "wb") as stream:
        stream.write(content)

def read(path):
    with open(path, "rb") as stream:
        return stream.read()

def held(path):     # as Excel holds an open file: others may read it, nobody may replace it
    return FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read)

def files(library, found):
    import bimxbert_materials_graphics as graphics
    lib = library.read_library(case["plain"])
    found["read"] = [[row["key"], row["name"]] for row in lib["rows"]]
    found["free"] = library.is_writable(case["plain"])[0]       # reading left no handle open
    plan = library.plan_writes(lib, {"XX-01": ("Standard", graphics.blank_values())}, {"name:white oak": u"Gr\u00fcn"})
    found["plan"] = [len(plan["new_columns"]), sorted(plan["snapshot"]), library.has_changed(lib)[0]]
    found["check"] = library.inspect_import(case["csv"])["count"]

    temp = at(u"Old.materialsbatch-new.xlsx")
    write(temp, b"x")
    library.put_away(temp)
    try:
        library.put_away(case["plain"])
        found["refused"] = False
    except ValueError:
        found["refused"] = not os.path.exists(temp) and os.path.exists(case["plain"])

    dest = at(u"Swap \u00e4.xlsx")
    write(dest, b"old")
    def swap(content, meanwhile=None):
        temp, read_before = library.temp_path_for(dest), {"path": dest, "fingerprint": library.fingerprint(dest)}
        write(temp, content)
        if meanwhile:
            write(dest, meanwhile)
        return library.swap_in(temp, read_before, library.checksum(temp))
    found["swap"] = [swap(b"new"), read(dest) == b"new"]
    stream = held(dest)
    try:
        found["held"] = [[swap(b"newer"), swap(b"newest")], library.is_writable(dest)]
    finally:
        stream.Close()
    found["conflict"] = [swap(b"ours", b"theirs"), str(read(dest)), str(read(at(u"Swap \u00e4.conflict.xlsx")))]
    first, second = library.Lease(dest), library.Lease(dest)
    first.take()
    try:
        second.take()
        found["lease"] = "taken twice"
    except ValueError as reason:
        found["lease"] = u"{}".format(reason)
    first.release()
    second.take()
    second.release()
    found["lock"] = os.path.exists(dest + ".materialsbatch-lock")
    found["kept"] = [[os.path.basename(path), str(read(path))] for path in library.leftover_files(dest)]
    File.SetAttributes(dest, FileAttributes.ReadOnly)
    found["read_only"] = library.is_writable(dest)[1]
    File.SetAttributes(dest, FileAttributes.Normal)

def write_new(library, excel, session, lib, plan, metadata):
    origin, temp = library.origin_path_for(lib["path"]), library.temp_path_for(lib["path"])
    assert library.take_copy(lib, origin)
    excel.write_version(lib, plan, metadata, origin, temp, session)
    library.put_away(origin)
    return temp

def saved(library, excel, session, lib, plan, metadata, found):
    temp = write_new(library, excel, session, lib, plan, metadata)
    found["writes"].append([library.swap_in(temp, lib, library.checksum(temp)), session.dress_problems])
    return library.read_library(lib["path"])

def shown(lib):
    return [[row["mark"], row["name"], row["marker"], row["cells"]["SurfaceFgColor"]] for row in lib["rows"]]

def make_plain(excel, session, path):
    # A workbook of the user's own, with formulas and a second sheet, made by Excel.
    get, call, put = excel._com_get, excel._com_call, excel._com_set
    books = get(session.app(), "Workbooks")
    wb = call(books, "Add")
    sheets = get(wb, "Worksheets")
    first = get(sheets, "Item", 1)
    put(first, "Name", "Materials")
    for address, value in (("A1", "Mark"), ("B1", "Name"), ("C1", "Cost"), ("A2", "XX-01"), ("B2", u"Eiche \u00e4"), ("C2", "=2*3")):
        excel._set_range_property(first, address, "Formula", value, session)
    second = excel._tool_sheet(sheets, "Notes", session)
    excel._set_range_property(second, "A1", "Formula", "=Materials!C2+1", session)
    call(wb, "SaveAs", path, 51)
    call(wb, "Close", False)
    excel._release_all([books, wb, sheets, first, second], session)
    excel._collect()

def hidden_excel(library, excel, found):
    import bimxbert_materials_graphics as graphics
    lists = library.pattern_lists({"Sand [Drafting]": {}})
    values = dict(graphics.blank_values(), SurfaceFgPattern="Sand", SurfaceFgColor="10,20,30", ShadingTransparency="5")
    session = excel.ExcelSession()
    try:
        path = at(u"Library \u00e4.xlsx")
        temp = library.temp_path_for(path, importing=True)
        excel.import_table(library.import_grid(case["csv"]), temp, session, lists, {"mode": "custom"})
        library.publish(temp, path, None, library.checksum(temp))
        found["pid"], found["new_problems"] = session.pid, session.dress_problems
        lib = library.read_library(path)
        found["new"] = shown(lib)
        found["writes"] = []

        writes = dict((row["key"], ("Standard", values)) for row in lib["rows"])
        plan = library.plan_writes(lib, writes, {"XX-01": u"M\u00f6bel neu"}, {"XX-02": "0012"})
        lib = saved(library, excel, session, lib, dict(plan, lists=lists), {"mode": "custom", "prefix": "_ "}, found)
        found["first"] = [shown(lib), lib["metadata"]["prefix"], sorted(lib["snapshot"])]
        writes = {"XX-01": ("Custom", dict(values, SurfaceFgColor="200,1,1"))}
        plan = library.plan_writes(lib, writes, {"0012": u"1/2"}, {"0012": "XX-02"})
        lib = saved(library, excel, session, lib, dict(plan, lists=lists), {"mode": "custom"}, found)
        found["second"] = shown(lib)

        # The second new version takes a Mark edit back out while the first one is still there.
        first = write_new(library, excel, session, lib, library.plan_writes(lib, {}, mark_edits={"XX-01": "XX-09"}), {})
        again = write_new(library, excel, session, lib, library.plan_writes(lib, {}, {"XX-01": "Kept"}), {})
        found["two_temps"] = [os.path.exists(first), os.path.exists(again), library.remove_quietly(first), library.swap_in(again, lib, library.checksum(again))[0]]
        lib = library.read_library(path)
        found["taken_back"] = shown(lib)

        stream = held(path)
        try:
            temp = write_new(library, excel, session, lib, library.plan_writes(lib, {}, {"XX-01": "While open"}), {})
            outcome, message = library.swap_in(temp, lib, library.checksum(temp))
            left = library.leftover_files(path)
            found["locked"] = [outcome, message, [os.path.basename(each) for each in left], library.is_writable(path)[1]]
        finally:
            stream.Close()
        found["unchanged"] = [shown(library.read_library(path))[0][1], shown(library.read_library(left[0]))[0][1]]

        origin = at("Plain.source.xlsx")
        make_plain(excel, session, origin)
        adopted = at("Adopted.xlsx")
        File.Copy(origin, adopted)
        lib = library.read_library(adopted)
        plan = library.plan_writes(lib, {"XX-01": ("Standard", values)})
        lib = saved(library, excel, session, lib, dict(plan, lists=lists), {"mode": "standard"}, found)
        found["adopted"] = shown(lib)
    finally:
        outcome = excel.end_session(session)
        found["ended"] = [outcome["action"], session.exit_path]

def body():
    try:
        import bimxbert_materials_library as library
        import bimxbert_materials_excel as excel
        from bimxbert_web.bridge import dumps
        found = {}
        files(library, found)
        if case["excel"]:
            hidden_excel(library, excel, found)
        result["text"] = dumps(found).encode("unicode_escape")
    except Exception:
        result["error"] = traceback.format_exc()

thread = Thread(ThreadStart(body))
thread.SetApartmentState(ApartmentState.STA)    # as Revit's thread is
thread.Start()
thread.Join()
"""

# The shared transactions, with real .NET errors in the place of Revit's: what a user reads is one sentence.
# What Revit 2022 doesn't have, with an enumeration of .NET in the place of Revit's.
COMPAT_SCRIPT = r"""import sys, types, System

sys.path.insert(0, case["lib"])
revit = types.ModuleType("Autodesk.Revit.DB")
revit.BuiltInCategory = System.DayOfWeek
sys.modules.update({"Autodesk": types.ModuleType("Autodesk"), "Autodesk.Revit": types.ModuleType("Autodesk.Revit"), "Autodesk.Revit.DB": revit})
from bimxbert_web.compat import built_in

class Id(object):
    def __init__(self, number): self.IntegerValue = number
class Category(object):
    def __init__(self, number): self.Id = Id(number)
found = built_in(Category(3))
result = {"same": found == System.DayOfWeek.Wednesday, "in": found in set([System.DayOfWeek.Wednesday]), "text": str(found), "own": built_in(Category(77)) == System.DayOfWeek.Wednesday, "own_text": str(built_in(Category(77)))}
"""

# The names for levels, with a hidden record that is made up. JSON and letters that aren't ASCII are what can go wrong here.
STANDARDS_SCRIPT = r"""import sys, types, System

sys.path.insert(0, case["lib"])
class Named(object):
    def __init__(self, **values): self.__dict__.update(values)
class Entity(object):
    def __init__(self, schema=None): self.schema, self.text = schema, u""
    def IsValid(self): return self.schema is not None
    Get = property(lambda self: {System.String: lambda name: self.text})
    Set = property(lambda self: {System.String: lambda name, value: setattr(self, "text", value)})
class DataStorage(object):
    UniqueId, Id, entity = "one", 1, Entity()
    def GetEntity(self, schema): return self.entity
    def SetEntity(self, entity): self.entity = entity
    @staticmethod
    def Create(doc):
        doc.stored.append(DataStorage())
        return doc.stored[-1]
class Schema(object):
    made = None
    @staticmethod
    def Lookup(guid): return Schema.made
class Builder(object):
    def __init__(self, guid): self.guid = guid
    def __getattr__(self, name): return lambda *args: None
    def GetField(self, name): return name
    def Finish(self):
        Schema.made = self
        return self
class Change(object):
    def __init__(self, doc, name): self.is_open = False
    def Start(self):
        self.is_open = True
        return "Started"
    def Commit(self):
        self.is_open = False
        return "Committed"
    Assimilate = Commit
    def HasStarted(self): return True
    def HasEnded(self): return not self.is_open
    def GetFailureHandlingOptions(self): return Builder(None)
    def SetFailureHandlingOptions(self, options): pass
    def Dispose(self): pass
def module(name, **values):
    made = types.ModuleType(name)
    made.__dict__.update(values)
    sys.modules[name] = made
    return made
storage = module("Autodesk.Revit.DB.ExtensibleStorage", Entity=Entity, DataStorage=DataStorage, Schema=Schema, SchemaBuilder=Builder, AccessLevel=Named(Public=1))
errors = module("Autodesk.Revit.Exceptions", **dict((name, type(name, (Exception,), {})) for name in ("ArgumentException", "InvalidOperationException", "CorruptModelException", "ModificationForbiddenException",
                                                                                                   "ModificationOutsideTransactionException", "RegenerationFailedException")))
revit_db = module("Autodesk.Revit.DB", ExtensibleStorage=storage)
module("Autodesk", Revit=module("Autodesk.Revit", DB=revit_db, Exceptions=errors))
db = module("pyrevit.DB", TransactionStatus=Named(Started="Started", Committed="Committed", RolledBack="RolledBack"), Transaction=Change, TransactionGroup=Change, IFailuresPreprocessor=object,
            FilteredElementCollector=lambda doc: Named(OfClass=lambda kind: doc.stored))
module("pyrevit", DB=db)
from bimxbert_web import standards
doc = Named(stored=[], IsWorkshared=False)
name = u"{floor} Fu\u00dfboden \u5b8c"
made = standards.write(doc, dict(standards.FIRM, finish_name=name), [])
again = standards.read(doc)
try:
    standards.write(doc, dict(standards.FIRM, workset=u"\u00dc|"), [])
    why = u""
except Exception as error:
    why = u"{}".format(error)
result = {"same": made["finish_name"] == name and again["finish_name"] == name, "own": sorted(again.own), "slab": again["slab_name"], "why": why.encode("unicode_escape"), "text": doc.stored[0].entity.text.encode("unicode_escape")}
"""

# What level names are read as, and what becomes of the floors. It runs here and in CPython, and has to say the same.
LEVELS_WORK = r"""
def level_work(names, plan):
    firm = {"finish_name": u"{floor} FFL", "slab_name": u"{floor} TOS"}
    said, say = [], lambda feet: u"{:.2f}".format(feet)
    floors = [u"Level 2", u"-1", u"\u20132", u"02", u"ROOF", u"\u00c9tage 3", u"B1 (Mezz)", u"\u5730\u4e0b1\u5c42", u"\u0130stanbul", u"Stra\u00dfe", u"L2 F", u"e\u0301", u"", u"Muffin", u"2nd - Floor"]
    ends = [u"", u" FFL", u"_ffl", u" F.F.L.", u" (FF)", u" fin  flr", u" TOS", u"\u2013TOS", u" T.O.S.", u" t.o. slab", u" TO Structure", u" SSL", u"FFL", u" \u017f\u017fl", u" Fertigfu\u00dfboden", u" \u5b8c"]
    for first in (u"FFL ", u"T.O.S. - ", u"ffl-", u"(SSL) ", u"Finished  Floor ", u"T.O. slab\u2013", u"fin. flr ", u"FFL - -"):
        for floor in floors:
            both = names.Names(firm, firm)
            said += [u"{}|{}".format(*both.split(first + floor)), u"{}|{}".format(*both.split(first + floor + u" TOS")), both.floor_typed(first + floor)]
    for finish, slab in ((u"{floor} FFL", u"{floor} TOS"), (u"{floor} TOS", u"{floor} FFL"), (u"FFL-{floor}", u"TOS-{floor}"), (u"{floor}F", u"{floor}S"), (u"{floor}1", u"9{floor}"), (u"{floor} Fertigfu\u00dfboden", u"{floor} Rohbau"), (u"{floor} \u5b8c", u"{floor} (HOST WALLS & DOORS)")):
        both = names.Names({"finish_name": finish, "slab_name": slab}, firm)
        for floor in floors:
            for end in ends + [finish.split(u"{floor}")[1], slab.split(u"{floor}")[1]]:
                role, found = both.split(floor + end)
                said.append(u"{}|{}|{}".format(role, found, both.floor_typed(floor + end)))
        levels = [plan.Level(number, floor + end, number * 0.25, [7] if number % 3 else [], 1) for number, (floor, end) in enumerate([(floor, end) for floor in floors for end in ends[:9]])]
        linked = [plan.Linked(7, number, floor, number * 1.5) for number, floor in enumerate(floors)]
        for role in names.ROLES:
            for floor in plan.floors(levels[::7] + linked, role, 0.25, levels, linked, both, say):
                said.append(u"|".join([floor.name, floor.partner_name, u"{}".format(floor.makes_partner), floor.why] + floor.notes))
        for each in linked:
            here, why = plan.here_for(each, names.SLAB, levels, linked, both, say)
            said.append(u"{}|{}".format(getattr(here, "id", None), why))
        said.append(u"{}".format([getattr(plan.linked_for(level, linked), "id", None) for level in levels]))
        said += [plan.pair(floor, 500.0, 0.25, levels[::3], both, say)["why"] for floor in floors]
    return said
"""
LEVELS_SCRIPT = r"""import sys
sys.path[:0] = [case["lib"], case["tool"]]
import bimxbert_levels_names as names, bimxbert_levels_plan as plan
""" + LEVELS_WORK + r"""
result = {"said": u"\n".join(level_work(names, plan)).encode("unicode_escape")}
"""

CHANGES_SCRIPT = r"""import sys, types, System

sys.path[:0] = [case["lib"], case["support"]]
import revit_curves
found = revit_curves.modules(revit_curves.project()[0])
kinds = found["Autodesk.Revit.Exceptions"]
kinds.ArgumentException, kinds.InvalidOperationException = System.ArgumentException, System.InvalidOperationException
kinds.RegenerationFailedException = System.ObjectDisposedException
for name in ("CorruptModelException", "ModificationForbiddenException", "ModificationOutsideTransactionException"):
    setattr(kinds, name, System.ObjectDisposedException)
for name in ("Autodesk", "Autodesk.Revit", "Autodesk.Revit.DB", "Autodesk.Revit.Exceptions", "pyrevit"):
    sys.modules[name] = found[name]
from bimxbert_web.changes import refused

def failing(kind, *words):
    def fail():
        raise kind(*words)
    return fail
said = [refused(failing(System.ArgumentException, "The curve is too short.", "curve"))[1],
        refused(failing(System.InvalidOperationException, "Not now."))[1], refused(lambda: 7)[0]]
try:
    refused(failing(System.ObjectDisposedException, "document"))
except Exception:
    said.append("raised")
result = {"said": said}
"""

# What the bridge does with text. pyRevit's engine has one type for text and for a string of bytes, and its JSON encoder takes the
# one for the other.
BRIDGE_SCRIPT = r"""import sys

sys.path.insert(0, case["lib"])
from bimxbert_web.bridge import Bridge, dumps, expose

class Tool(object):
    @expose
    def echo(self, value=None):
        return value

    @expose
    def lengths(self, value=None):
        return [len(each) for each in value]

    @expose
    def fail(self, value=None):
        raise ValueError(value)

names, bridge = case["names"], Bridge(Tool())
result = {"echoed": bridge.dispatch_json(json.dumps({"id": 1, "method": "echo", "kwargs": {"value": case["ascii"]}})),
          "sent": [bridge.dispatch_json(message) for message in case["messages"]],
          "keys": dumps(dict((name, [name, (name,)]) for name in names)),
          "bytes": dumps([bytes(bytearray(case["utf8"])), bytearray(case["utf8"]), bytes(bytearray([77, 0xf6, 98, 101, 108]))]),
          "other": dumps([None, True, 7, 0.5, "", "plain", u"a" + case["half"], {"n": 1}])}
"""

# Spline to Arcs' whole Python but the window, on the stand-in Revit: division, .NET lists, a class that Revit
# would call back, and names that aren't ASCII.
SPLINE_SCRIPT = r"""import sys

sys.path[:0] = [case["lib"], case["support"], case["tool"]]
import revit_curves
doc, source = revit_curves.project()
found = revit_curves.modules(doc)
for name in ("Autodesk", "Autodesk.Revit", "Autodesk.Revit.DB", "Autodesk.Revit.Exceptions", "pyrevit"):
    sys.modules[name] = found[name]
import bimxbert_arcs_annotate as annotate
import bimxbert_arcs_build as build
import bimxbert_arcs_fitter as fitter
import bimxbert_arcs_lines as lines
import bimxbert_arcs_profile as profile
import bimxbert_arcs_run as runner
from bimxbert_web.bridge import dumps

plane = fitter.Plane(source, doc.ActiveView)
fit = fitter.Fitter(source.GeometryCurve, fitter.settings_from({"tolerance_in": u"0.5"}), "mm").fit()
offered = build.for_page(doc, source, plane, "mm")
walls = dict(offered["defaults"], enabled=True, delete_arcs=True, type_id=offered["types"][1]["id"], base_level_id=offered["default_level_id"])
dimensions = {"place_dimensions": True, "arc_length": True, "wall_face": u"interior"}
plan = runner.plan(doc, source, plane, fit, {"walls": walls, "dimensions": dimensions}, "mm")
page = dumps({"segments": fitter.segments_for_page(fit, plane, profile.chain_layout(fit.rows(plane.xy))),
              "bends": fitter.bends_for_page(source.GeometryCurve, plane), "walls": build.drawing(doc, plane, fit, walls, None)})
done = runner.run(doc, plan)
result = {"text": dumps({"status": done["status"], "summary": done["summary"], "log": done["log"], "events": doc.events[-4:], "page": len(page) > 5000,
                         "left": [type(element).__name__ for element in doc.all() if type(element).__name__ in ("DetailCurve", "Wall")]}).encode("unicode_escape")}
"""

# Segment Slicer's whole Python but the window, on the stand-in Revit: division, sorting, dicts, and names that aren't ASCII.
SLICER_SCRIPT = r"""import sys

sys.path[:0] = [case["lib"], case["support"], case["tool"]]
import revit_curves
from revit_curves import Arc, DetailCurve, Dimension, Line, Thing, XYZ
doc = revit_curves.Document()
doc.ActiveView = view = revit_curves.ViewPlan(doc, "Level 1")
found = revit_curves.modules(doc)
for name in ("Autodesk", "Autodesk.Revit", "Autodesk.Revit.DB", "Autodesk.Revit.Exceptions", "pyrevit"):
    sys.modules[name] = found[name]
import bimxbert_slice_review as reviews
import bimxbert_slice_run as runner
from bimxbert_web.bridge import dumps

def draw(*ends):
    return DetailCurve(doc, Line(XYZ(*ends[:2]), XYZ(*ends[2:])), view=view)
box = [draw(0, 0, 10, 0), draw(10, 0, 10, 10), draw(10, 10, 0, 10), draw(0, 10, 0, 0)]
targets = [draw(-5, 5, 15, 5), DetailCurve(doc, Arc(XYZ(10, 5), 3, 0.5, 5.5, XYZ(1), XYZ(0, 1)), view=view), draw(1, 1, 3, 1)]
targets[2].attached = [Thing(doc, "Tag", u"OST_M\u00f6bel")]
draw(15, 5, 20, 5)
selection = reviews.Selection(doc, view, targets, box[:3])
open_one = reviews.Review(selection, reviews.settings_from({"mode": u"inside"})).for_page()
review = reviews.Review(selection, reviews.settings_from({"mode": u"inside", "add_targets": True, "add_cutters": True}))
page = review.for_page()
done = runner.run(doc, review)
result = {"text": dumps({"open": open_one["boundary"]["reason"], "states": [segment["state"] for segment in page["segments"]],
                         "why": page["unchanged"][0]["reason"], "summary": done["summary"], "events": doc.events[0::4],
                         "left": len([each for each in doc.all() if type(each) is DetailCurve])}).encode("unicode_escape")}
"""

COMPILE_SCRIPT = """\
import sys

sys.path.insert(0, case["lib"])
compiled = []
for path in case["paths"]:
    with open(path, "rb") as source:
        compile(source.read(), path, "exec")
    compiled.append(path)

# Import pure modules before loading any pyRevit stand-in. Modules that need
# the Revit API, including the ribbon entry points, were only compiled.
import bimxbert_ui.result_model
import bimxbert_web.bridge
import bimxbert_web.compat
import bimxbert_web.log
import bimxbert_web.session
import bimxbert_web.webview2_support

# Bootstrap needs WPF and pyRevit's framework references, but not the Revit API.
sys.path.insert(0, case["stub"])
import pyrevit
import bimxbert_ui.bootstrap
result = {"compiled": compiled}
"""

# Array Along Path's Revit-free modules, with the numbers that catch IronPython 2:
# whole feet (integer division), unicode reasons, and a view turned against the model.
ARRAY_SCRIPT = """import sys

sys.path[:0] = [case["lib"], case["tool"]]
import bimxbert_array_core as core
import bimxbert_array_plan as plan
from bimxbert_web.preview_frame import PreviewFrame, view_axes

sent = json.loads(case["payload"])
rows = plan.validate_plan(sent["placements"], {"center": [[0, 0, 0], [3, 0, 0], [3, 0, 0], [9, 0, 0]], "wall": [0, 0, 1, 1], "can_host": [True, True]})
settings = plan.validate_settings(sent["settings"], hosted=True)
frame = PreviewFrame(view_axes((0, 1, 0), (-1, 0, 0), (0, 0, 1)))
rows, settings = core.placements_to_model(frame, rows, settings)
from bimxbert_web.bridge import dumps

length = lambda feet: core.format_length(feet, "mm")
tally = core.tally_copies([(7, 4.0)], [7], True, length, 10, skipped=[(5, rows[1]["skip"])], nudges={7: -0.5})
# Through the bridge's own encoder, which is how text like this leaves the tool: Python 2's
# json module mistakes IronPython's unicode strings for bytes.
result = json.loads(dumps({
    "at": [rows[0][key] for key in "xyz"], "tangent": rows[0]["tan"],
    "station": core.station_on_polyline([(0, 0, 0), (3, 0, 0), (3, 4, 0)], (3, 1, 0)),
    "tally": tally,
    "lines": plan.run_lines("Door", settings, {"path_length": 10, "walls": 2, "hosted": True}, length),
}))
result["skipped"] = result["tally"]["items"].pop()["label"].encode("unicode_escape")
"""


def _revit_dir(year: int) -> Path | None:
    import winreg

    for root in ironpython.program_files():
        candidate = root / "Autodesk" / f"Revit {year}"
        if (candidate / "Revit.exe").is_file():
            return candidate
    # Localized product keys also record installations outside Program Files.
    key_name = rf"SOFTWARE\Autodesk\Revit\{year}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_name, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            for index in range(winreg.QueryInfoKey(key)[0]):
                try:
                    with winreg.OpenKey(key, winreg.EnumKey(key, index)) as product:
                        location, _ = winreg.QueryValueEx(product, "InstallationLocation")
                    if location and (Path(location) / "Revit.exe").is_file():
                        return Path(location)
                except FileNotFoundError:
                    pass
    except FileNotFoundError:
        pass
    return None


def _webview2_installed() -> bool:
    import winreg

    fixed = os.environ.get("WEBVIEW2_BROWSER_EXECUTABLE_FOLDER")
    if fixed and (Path(fixed) / "msedgewebview2.exe").is_file():
        return True
    # Evergreen Runtime product ID, independent of the Edge browser's registration.
    product = r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(hive, product, 0, winreg.KEY_READ | view) as key:
                    version, _ = winreg.QueryValueEx(key, "pv")
                if version and version != "0.0.0.0":
                    return True
            except FileNotFoundError:
                pass
    return False


def _small_xlsx(path: Path, rows: list) -> str:
    """One sheet of text cells, as little of an .xlsx as the tool's reader needs."""
    cells = "".join('<row r="{}">{}</row>'.format(number, "".join(
        '<c r="{}{}" t="inlineStr"><is><t>{}</t></is></c>'.format("ABC"[column], number, value) for column, value in enumerate(row) if value))
        for number, row in enumerate(rows, 1))
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("xl/worksheets/sheet1.xml", '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                         "<sheetData>{}</sheetData></worksheet>".format(cells))
    return str(path)


def _excel_registered() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "Excel.Application\\CLSID"):
            return True
    except FileNotFoundError:
        return False


def _excel_processes() -> set[int]:
    listed = subprocess.run(["tasklist", "/FI", "IMAGENAME eq EXCEL.EXE", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                            check=True, timeout=30, creationflags=ironpython.NO_WINDOW)
    return {int(row[1]) for row in csv.reader(listed.stdout.splitlines()) if len(row) > 1}


def _level_modules(tool: Path) -> list:
    """The generated modules of the level tools that need no Revit, in this Python."""
    made = []
    for name in ("bimxbert_levels_names", "bimxbert_levels_plan"):
        module = types.ModuleType(name)
        with mock.patch.dict(sys.modules, {each.__name__: each for each in made}):
            exec(compile((tool / (name + ".py")).read_text(encoding="utf-8"), name, "exec"), module.__dict__)
        made.append(module)
    return made


class IronPythonWebHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.workspace = None

    @classmethod
    def _prepare_workspace(cls) -> None:
        if cls.workspace is not None:
            return
        temp = tempfile.TemporaryDirectory(prefix="formwork-web-host-")
        cls.addClassCleanup(temp.cleanup)
        cls.base = Path(temp.name)
        workspace = cls.base / "workspace"
        # Use the profile with packaged fonts and the regular two-surface render.
        init = init_workspace(REPO / "profiles" / "bimxbert", workspace)
        if init["summary"]["outcome"] != "pass":
            raise AssertionError(init["diagnostics"])
        report = render_workspace(workspace)
        if report["summary"]["outcome"] != "pass":
            raise AssertionError(report["diagnostics"])
        cls.lib = workspace / "extensions" / "BIMxBert.extension" / "lib"
        cls.stub = cls.base / "stub"
        stub = cls.stub / "pyrevit"
        stub.mkdir(parents=True)
        (stub / "__init__.py").write_text(PYREVIT_STUB, encoding="ascii")
        (stub / "forms.py").write_text(FORMS_STUB, encoding="ascii")
        (stub / "script.py").write_text(
            "def get_output():\n    raise RuntimeError('output console must not open')\n",
            encoding="ascii",
        )
        cls.html = cls.base / "tool" / "tool.html"
        cls.html.parent.mkdir()
        cls.html.write_text(PAGE_HTML, encoding="ascii")
        cls.html.with_name("draft.zip").write_bytes(b"PK\x05\x06" + b"\0" * 18)  # an empty archive
        cls.workspace = workspace

    def _engine(self, runtime: str) -> Path:
        available, reason = ironpython.engine_available(runtime)
        if not available:
            self.skipTest(reason)
        engine = ironpython.engine_dir(runtime)
        self.assertIsNotNone(engine)
        return engine

    def _run(
        self, runtime: str, script: str, case: dict, log: Path | None = None,
    ) -> tuple[dict, str]:
        def log_text() -> str:
            if log is None:
                return ""
            try:
                return "\nTool log:\n" + log.read_text(encoding="utf-8", errors="replace")
            except FileNotFoundError:
                return "\nTool log: not created"
            except OSError as exc:
                return f"\nTool log: could not read {log}: {exc}"

        marker = ironpython.RESULT_MARKER
        source = f"import json\ncase = json.loads({json.dumps(case)!r})\n" + script
        source += f"\nprint({marker!r} + json.dumps(result))\n"
        try:
            completed = ironpython.run_script(source, runtime, timeout=CASE_TIMEOUT)
        except subprocess.TimeoutExpired as exc:
            raise self.failureException(f"IronPython exceeded its {exc.timeout}s timeout.{log_text()}") from None
        except Exception as exc:
            self.fail(f"IronPython runner failed: {exc}{log_text()}")
        details = (
            f"IronPython exit {completed.returncode}\nstdout:\n{completed.stdout}"
            f"\nstderr:\n{completed.stderr}{log_text()}"
        )
        self.assertEqual(completed.returncode, 0, details)
        results = [line[len(marker):] for line in completed.stdout.splitlines() if line.startswith(marker)]
        self.assertEqual(len(results), 1, details)
        try:
            data = json.loads(results[0])
        except json.JSONDecodeError:
            self.fail(details)
        self.assertIsInstance(data, dict, details)
        return data, details

    def _web_host(self, runtime: str, year: int, *order: str) -> None:
        result, details, pyrevit_bin = self._host_run(runtime, year, *order)
        self.assertEqual(result.get("control"), result.get("core"), details)
        if "isolated" in order:
            self.assertTrue(result.get("control_from"), details)
            control = Path(result["control_from"]).resolve()
            self.assertFalse(control.is_relative_to(pyrevit_bin.parent), details)

    def _host_run(
        self, runtime: str, year: int, *order: str | tuple, refused: bool = False,
        page: str = PAGE_JS, navigations: int = 1, close_box: bool = False,
        oversize: bool = False,
    ) -> tuple[dict, str, Path]:
        """Open the tool after the given preloads. A step is "revit", "pyrevit" or "isolated"
        for a whole pair, or (how, whose, file names) for part of one."""
        case, log, pyrevit_bin = self._window_case(runtime, year, page, order)
        case.update(navigations=navigations, close_box=close_box, oversize=oversize)
        result, details = self._run(runtime, WEB_HOST_SCRIPT, case, log)
        self.assertNotIn("error", result, details)
        if refused:
            self.assertIn("refused", result, details)
            return result, details, pyrevit_bin
        self.assertNotIn("refused", result, details)
        self.assertIs(result.get("ready"), True, details)
        self.assertGreater(result.get("fonts") or 0, 0, details)
        self.assertEqual(result.get("note"), "Collapsed", details)
        self.assertTrue(result.get("control"), details)
        if not close_box:
            self.assertEqual(result.get("handled"), [True, True], details)
            self.assertEqual(result.get("seen"), ["escape", "escape", "close"], details)
        self.assertEqual(result.get("alerts"), [], details)
        self.assertIs(result.get("disposed"), True, details)
        self.assertNotIn("Cannot access a disposed object", details)
        return result, details, pyrevit_bin

    def _window_case(self, runtime: str, year: int, page: str, order: tuple = ()) -> tuple[dict, Path, Path]:
        """What a script needs to open a window on this page: the case, its log file and pyRevit's folder."""
        engine = self._engine(runtime)
        revit = _revit_dir(year)
        if revit is None:
            self.skipTest(f"Revit {year} not found in Program Files or the Autodesk installation registry")
        if not _webview2_installed():
            self.skipTest("Microsoft Edge WebView2 Runtime is not installed")
        self._prepare_workspace()

        pyrevit_bin = engine.parents[2]
        pyrevit_webview = pyrevit_bin / runtime
        if runtime == ironpython.NETCORE and (pyrevit_webview / "isolated").is_dir():
            pyrevit_webview /= "isolated"
        def step(item: str | tuple) -> tuple:
            if isinstance(item, str):
                item = ("isolated" if item == "isolated" else "from", "pyrevit" if item == "isolated" else item, WEBVIEW_ASSEMBLIES)
            how, whose, names = item
            folder = {"revit": revit, "pyrevit": pyrevit_webview}.get(whose) or _revit_dir(whose)
            if folder is None:
                self.skipTest(f"Revit {whose} not found")
            return how, str(folder), names

        appdata = self.base / "{}-{}".format(self._testMethodName, year)
        appdata.mkdir()
        log = appdata / "bimxbert" / "logs" / "web.log"
        self.html.with_name("tool.js").write_text(page, encoding="ascii")
        case = {
            "year": year, "revit": str(revit), "preload": [step(item) for item in order],
            "lib": str(self.lib), "stub": str(self.stub), "html": str(self.html),
            "appdata": str(appdata), "ipywpf": str(engine / "pyRevitLabs.IronPython.Wpf.dll"),
        }
        return case, log, pyrevit_bin

    def test_2024_no_preloads(self) -> None:
        self._web_host(ironpython.NETFX, 2024)

    def test_2024_revit_then_pyrevit(self) -> None:
        self._web_host(ironpython.NETFX, 2024, "revit", "pyrevit")

    def test_2024_pyrevit_then_revit(self) -> None:
        self._web_host(ironpython.NETFX, 2024, "pyrevit", "revit")

    def test_2025_no_preloads(self) -> None:
        self._web_host(ironpython.NETCORE, 2025)

    def test_2025_pyrevit_isolated(self) -> None:
        self._web_host(ironpython.NETCORE, 2025, "isolated")

    def test_2025_pyrevit_in_default_context(self) -> None:
        self._web_host(ironpython.NETCORE, 2025, "pyrevit")

    def test_2026_revit_then_pyrevit_isolated(self) -> None:
        self._web_host(ironpython.NETCORE, 2026, "revit", "isolated")

    def test_2027_revit_preloaded(self) -> None:
        self._web_host(ironpython.NETCORE, 2027, "revit")

    # Another add-in may have loaded only half of a pair before the tool opens.
    CORE, WPF = WEBVIEW_ASSEMBLIES[:1], WEBVIEW_ASSEMBLIES[1:]

    def test_2024_someone_elses_core_alone(self) -> None:
        self._web_host(ironpython.NETFX, 2024, ("from", "pyrevit", self.CORE))

    def test_2024_someone_elses_control_alone(self) -> None:
        self._web_host(ironpython.NETFX, 2024, ("file", "pyrevit", self.WPF))

    def test_2025_newer_core_alone(self) -> None:
        # One version per load context: Revit's older control has to run on the newer Core.
        result, details, _ = self._host_run(ironpython.NETCORE, 2025, ("from", "pyrevit", self.CORE))
        self.assertLess(result["control"], result["core"], details)
        self.assertIn("WV2 WARNING", details)

    def test_2025_control_alone(self) -> None:
        self._web_host(ironpython.NETCORE, 2025, ("default", "pyrevit", self.WPF))

    def test_2026_older_core_alone_is_refused_without_ending_the_process(self) -> None:
        result, details, _ = self._host_run(ironpython.NETCORE, 2026, ("from", 2025, self.CORE), refused=True)
        self.assertIn("another add-in has loaded a WebView2 version", result["refused"], details)
        self.assertIn("WV2 already loaded: Microsoft.Web.WebView2.Core", details)
        self.assertTrue(result.get("next_addin"), details)

    def test_a_blocked_download_leaves_the_page_in_charge(self) -> None:
        for runtime, year in ((ironpython.NETFX, 2024), (ironpython.NETCORE, 2026)):
            with self.subTest(year=year):
                result, details, _ = self._host_run(runtime, year, page=DOWNLOAD_JS, navigations=2, close_box=True)
                self.assertIn("Navigation did not finish: ConnectionAborted", details)
                self.assertEqual(result.get("seen"), ["close"], details)

    def test_a_window_steps_aside_for_a_pick_and_comes_back_with_its_work(self) -> None:
        for runtime, year in ((ironpython.NETFX, 2024), (ironpython.NETCORE, 2026)):
            with self.subTest(year=year):
                result, details, _ = self._host_run(runtime, year, page=PICK_JS, close_box=True, oversize=True)
                self.assertEqual(result.get("shown"), ["Hidden", "activated Visible"] * 2, details)
                self.assertEqual(result["seen"], ["before, picked, The user canceled the pick.", "visible"], details)
                self.assertTrue(result["fits"], details)     # it asked for more room than any screen has

    def test_a_page_with_a_broken_script_cannot_hold_the_window(self) -> None:
        for runtime, year in ((ironpython.NETFX, 2024), (ironpython.NETCORE, 2026)):
            with self.subTest(year=year):
                result, details, _ = self._host_run(runtime, year, page=BROKEN_JS, close_box=True)
                self.assertNotIn("seen", result, details)
                self.assertIn("Nothing in the page took the close request", details)

    def test_a_stop_or_a_close_lands_between_two_templates(self) -> None:
        for runtime, year in ((ironpython.NETFX, 2024), (ironpython.NETCORE, 2026)):
            with self.subTest(year=year):
                case, log, _ = self._window_case(runtime, year, COPY_JS)
                tool = next(self.workspace.glob("extensions/*.extension/*.tab/Graphics.panel/CopyFilters.pushbutton"))
                case.update(tool=str(tool), support=str(REPO / "tests" / "support"))
                result, details = self._run(runtime, COPY_SCRIPT, case, log)
                self.assertNotIn("error", result, details)
                started = result["seen"][0]
                self.assertRegex(started, r"^started \d+$", details)
                stopped = ["canceled", "Changed Building Section."]
                self.assertEqual(result["seen"], [started] + stopped + [started, "stopping"] + stopped + [started, "stopping"] + stopped, details)
                self.assertLess(result["written"], int(started.split()[1]), details)     # three runs, none finished
                self.assertEqual((result["asked"], result["open"], result["left"], result["disposed"]), (0, False, False, True), details)

    def _compile_generated_modules(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        manifest = json.loads((self.workspace / ".formwork" / "manifest.json").read_text(encoding="utf-8"))
        paths = []
        for adapter in ("ui-kit", "web-host", "array-along-path", "copy-filters", "inplace-to-loadable", "renumber-along-path", "spline-to-arcs", "segment-slicer", "grid-bubbles", "crop-adjust", "copy-scope-boxes", "3d-by-workset", "3d-by-scope-box", "material-legend", "type-mark-sync", "materials-batch", "auto-tag", "legend-labels", "bim-help", "replace-element"):
            files = [
                str(self.workspace / rel) for rel, entry in sorted(manifest["files"].items())
                if rel.endswith(".py") and entry["adapter"] == adapter
            ]
            self.assertTrue(files, f"No Python modules generated by {adapter}")
            paths.extend(files)
        case = {"lib": str(self.lib), "stub": str(self.stub), "paths": paths}
        result, details = self._run(runtime, COMPILE_SCRIPT, case)
        self.assertEqual(result.get("compiled"), paths, details)

    def _array_modules(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Elements.panel/ArrayAlongPath.pushbutton"))
        row = {"x": 4, "y": 0, "z": 0, "station": 4, "rot_delta": 0, "host": 1, "tan": [1, 0, 0], "skip": None}
        payload = {
            "placements": [row, dict(row, skip="crosses a wall joint – café")],
            "settings": {"mode": "distance", "value": 5, "eff_spacing": 5, "offset": 0, "align": True, "preserve": False,
                         "rot_jit": 0, "pos_jit": 0, "seed": 3000000000, "anchor": "start", "measure": "center", "source_spots": 0,
                         "src_tan": [1, 0, 0], "joints": {"policy": "nudge", "max_nudge_ft": 1, "slide": False, "slide_offset_ft": 0, "conflicts": 0}},
        }
        case = {"lib": str(self.lib), "tool": str(tool), "payload": json.dumps(payload)}
        result, details = self._run(runtime, ARRAY_SCRIPT, case)
        self.assertEqual([round(value, 9) for value in result["at"]], [0, 4, 0], details)
        self.assertEqual([round(value, 9) for value in result["tangent"]], [0, 1, 0], details)
        self.assertEqual(result["station"], 4.0, details)
        self.assertEqual(result["tally"]["status"], "partial", details)
        self.assertIn("nudged 152 mm toward the path start", result["tally"]["items"][0]["label"], details)
        self.assertEqual(result["skipped"].encode("ascii").decode("unicode_escape")[-17:], "wall joint \u2013 caf\u00e9", details)
        self.assertIn("At wall joints: nudge, up to 305 mm", result["lines"], details)

    def _inplace_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Elements.panel/InPlaceToLoadable.pushbutton"))
        folder = self.base / ("families-" + runtime)
        folder.mkdir()
        case = {"lib": str(self.lib), "support": str(REPO / "tests" / "support"), "tool": str(tool), "folder": str(folder)}
        result, details = self._run(runtime, INPLACE_SCRIPT, case)
        self.assertEqual(result["runs"], [["success", True, True]] * 2, details)
        self.assertEqual((result["gone"], result["generic"], result["open"]), (True, 1, [False] * 3), details)
        self.assertEqual(result["files"], 3, details)       # the template and two families: no trace of the trial file
        self.assertIn("There is already a file at", result["again"], details)
        self.assertEqual(result["refused"], "Revit could not copy solid 1 of 1: Not a valid solid.", details)
        self.assertEqual(result["events"], ["start InPlace to Loadable", "commit InPlace to Loadable", "one step: InPlace to Loadable",
                                            "start InPlace to Loadable", "delete Reception Desk", "commit InPlace to Loadable",
                                            "one step: InPlace to Loadable"], details)

    def test_inplace_to_loadable_on_netfx(self) -> None:
        self._inplace_run(ironpython.NETFX)

    def test_inplace_to_loadable_on_netcore(self) -> None:
        self._inplace_run(ironpython.NETCORE)

    def _renumber_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Annotation.panel/RenumberAlongPath.pushbutton"))
        case = {"lib": str(self.lib), "support": str(REPO / "tests" / "support"), "tool": str(tool)}
        result, details = self._run(runtime, RENUMBER_SCRIPT, case)
        found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
        self.assertEqual((found["error"], found["values"], found["shelves"]), (None, ["Ä-07", "Ä-08", "Ä-09", "Ä-10", "Ä-11", "Ä-12"], 2), details)
        self.assertEqual((found["summary"], found["lines"]), ("Renumbered 6, arranged 6 and deleted 3 lines", 1), details)
        self.assertEqual(found["numbers"], ["Ä-07", "Ä-08", "Ä-09", "Ä-12", "Ä-11", "Ä-10"], details)
        self.assertIn("4 → Ä-10  Möbel - Detail", found["log"], details)
        self.assertEqual([row[:2] for row in found["rows"][:4]], [
            ["001", ""], ["001", "Room 026 → 001"], ["002", ""], ["002", "Room 024 → 002"]], details)
        self.assertTrue(any("Café" in row[2] for row in found["rows"]), details)
        self.assertEqual(found["marks"], ["001", "002", "003A", "003B", "004A", "004B", "004C", "005", "1"], details)

    def test_renumber_along_path_on_netfx(self) -> None:
        self._renumber_run(ironpython.NETFX)

    def test_renumber_along_path_on_netcore(self) -> None:
        self._renumber_run(ironpython.NETCORE)

    def _spline_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Elements.panel/SplineToArcs.pushbutton"))
        case = {"lib": str(self.lib), "support": str(REPO / "tests" / "support"), "tool": str(tool)}
        result, details = self._run(runtime, SPLINE_SCRIPT, case)
        found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
        self.assertEqual((found["status"], found["summary"]), ("success", "The spline is now 8 walls and 14 dimensions"), details)
        self.assertIn('Wall type: Möbel - 6", 152 mm wide.', found["log"], details)
        self.assertEqual(found["left"], ["Wall"] * 8, details)
        self.assertTrue(found["page"], details)
        self.assertEqual(found["events"], ["commit Spline to Arcs", "start Dimension the walls", "commit Dimension the walls",
                                           "one step: Spline to Arcs"], details)

    def _boxes_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Views.panel/CopyScopeBoxes.pushbutton"))
        result, details = self._run(runtime, BOXES_SCRIPT, {"lib": str(self.lib), "support": str(REPO / "tests" / "support"), "tool": str(tool)})
        found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
        self.assertEqual(found["names"], ["\u00dc Level 1", "\u00dc Level 2", "\u00dc Level 3", "\u00dc Level 10", "\u00dc M\u00f6bellager", "\u00dc Podium"], details)
        self.assertEqual(found["summary"], "Copied 5 of 6 scope boxes to the new workset M\u00f6bel", details)
        self.assertEqual([reason for reason in found["reasons"] if reason], ["Revit would not copy it (Can't paste this element)."], details)
        self.assertEqual((found["first"], found["wrong"], found["surprises"], found["events"]),
                         ({"id": 2}, "Revit names can't have any of these: \\ : { } [ ] | ; < > ? ` ~", 0, "one step: Copy Scope Boxes"), details)

        self.assertEqual(found["taken"], ["Something in Revit, such as an add-in, changed the copy M\u00f6bel 2 after it was made, so everything was taken back. "
                                          "The copy did not have the size of the original, or it was turned."], details)
        self.assertEqual((found["unique"], found["corners"], found["same"], found["labels"]),
                         ("00000001-0000-0000-0000-000000000000", [8] * 11, True, ["M\u00f6bel (1)", "m\u00f6BEL (2)"]), details)

    def test_copy_scope_boxes_on_netfx(self) -> None:
        self._boxes_run(ironpython.NETFX)

    def test_copy_scope_boxes_on_netcore(self) -> None:
        self._boxes_run(ironpython.NETCORE)

    def _align_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        scope, section = [next(self.workspace.glob("extensions/*.extension/*.tab/Views.panel/" + name + ".pushbutton")) for name in ("AlignScopeBox", "AlignSectionBox")]
        found, details = self._run(runtime, ALIGN_SCRIPT, {"lib": str(self.lib), "support": str(REPO / "tests" / "support"), "scope": str(scope), "section": str(section)})
        self.assertEqual(found["said"], [20, 30, 30, 11.309932, 12, 12, 20, 25, 25], details)
        self.assertEqual([each.encode("ascii").decode("unicode_escape") for each in found["alerts"]], [
            "Ebene Ü is in line with Walls: Core (in Möbel 東) already.", "It lies flat, so it has no direction in plan. Click an upright face or an edge instead.",
            "Revit doesn't say clearly which way this one runs. Click another edge of it, or a wall, a grid or a line instead."], details)
        self.assertEqual((found["left"], found["events"]), (0, "one step: Align Section Box"), details)

    def test_align_boxes_on_netfx(self) -> None:
        self._align_run(ironpython.NETFX)

    def test_align_boxes_on_netcore(self) -> None:
        self._align_run(ironpython.NETCORE)

    def _selection_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Views.panel/ThreeDBySelection.pushbutton"))
        result, details = self._run(runtime, SELECTION_SCRIPT, {"lib": str(self.lib), "support": str(REPO / "tests" / "support"), "tool": str(tool)})
        found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
        self.assertEqual((found["what"], found["more"], found["without"]), ("Room Ü1 Küche in Möbel 東", "2 elements, 1 of them in Möbel 東", "One more has no shape in 3D, so it is left out."), details)
        self.assertEqual((found["names"], found["notes"], found["events"]), (["3D - Ü1 Küche", "3D - Jürgen - 01"], [], "commit 3D by Selection"), details)
        self.assertEqual([texts["View Category"] for texts in found["texts"]], ["02-Presentation", "03-Coordination"], details)
        self.assertEqual((found["low"], found["kept"]), ([95.0, 50.0, 5.0], [found["first"], 2.0]), details)
        self.assertRegex(found["problem"], "^Revit names can't have any of these", details)

    def test_3d_by_selection_on_netfx(self) -> None:
        self._selection_run(ironpython.NETFX)

    def test_3d_by_selection_on_netcore(self) -> None:
        self._selection_run(ironpython.NETCORE)

    def _boolean_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Elements.panel/CurveBoolean.pushbutton"))
        result, details = self._run(runtime, BOOLEAN_SCRIPT, {"lib": str(self.lib), "support": str(REPO / "tests" / "support"), "tool": str(tool)})
        found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
        self.assertEqual((found["lines"], found["filled"]), ([["89.72 SF", "6.28 SF", "6.28 SF", "4.00 SF"], "6 lines", []], [["89.72 SF", "6.28 SF", "6.28 SF", "4.00 SF"], "1 filled region", []]), details)
        self.assertEqual((found["size"], found["gone"], found["names"][0]), (12.0, [False] * 9, "Carpet"), details)
        self.assertIn("Möbel 東", found["names"], details)
        self.assertRegex(found["why"], "elliptical edge", details)
        self.assertRegex(found["wrong"], "^Enter the offset as a length", details)
        self.assertEqual((len(found["round"][0]), found["round"][1], found["events"]), (5, "1 masking region", "one step: Curve Boolean"), details)
        self.assertEqual(found["tiles"], 400, details)
        self.assertLess(found["seconds"], 5, "a floor of 400 tiles, each by itself and with an offset, on the thread that draws Revit")

    def test_curve_boolean_on_netfx(self) -> None:
        self._boolean_run(ironpython.NETFX)

    def test_curve_boolean_on_netcore(self) -> None:
        self._boolean_run(ironpython.NETCORE)

    def _spot_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Annotation.panel/CustomSpotElevation.pushbutton"))
        result, details = self._run(runtime, SPOT_SCRIPT, {"lib": str(self.lib), "support": str(REPO / "tests" / "support"), "tool": str(tool)})
        found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
        self.assertEqual((found["what"], found["suggested"]), ({"family": "Decke 東", "type": "Tür", "category": "OST_Ceilings", "words": "Ceilings: Tür"}, ["FINISH CEILING", "SOFFIT"]), details)
        self.assertEqual((found["label"], found["type"], found["again"], found["height"]), ("T.O. MÖBEL 東", "T.O. MÖBEL 東", True, 3.0), details)
        self.assertEqual((found["notes"], found["others"], found["events"]), (["The type T.O. MÖBEL 東 is new. It is used again the next time."], [], "commit Custom Spot Elevation"), details)
        self.assertEqual(found["labels"], ["BAR", "COUNTER", "MÖBEL 東", "SOFFIT"], details)
        self.assertRegex(found["wrong"], '"prefixes", a list', details)

    def test_custom_spot_elevation_on_netfx(self) -> None:
        self._spot_run(ironpython.NETFX)

    def test_custom_spot_elevation_on_netcore(self) -> None:
        self._spot_run(ironpython.NETCORE)

    def _compat_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        result, details = self._run(runtime, COMPAT_SCRIPT, {"lib": str(self.lib)})
        self.assertEqual(result, {"same": True, "in": True, "text": "Wednesday", "own": False, "own_text": "77"}, details)

    def test_a_category_in_revit_2022_on_netfx(self) -> None:
        self._compat_run(ironpython.NETFX)

    def test_a_category_in_revit_2022_on_netcore(self) -> None:
        self._compat_run(ironpython.NETCORE)

    def _standards_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        result, details = self._run(runtime, STANDARDS_SCRIPT, {"lib": str(self.lib)})
        self.assertEqual((result["same"], result["own"], result["slab"], result["why"].encode("ascii").decode("unicode_escape")), (True, ["finish_name"], "{floor} TOS", "Revit doesn't allow this in a name: |"), details)
        self.assertEqual(json.loads(result["text"].encode("ascii").decode("unicode_escape"))["levels"], {"finish_name": "{floor} Fu\u00dfboden \u5b8c"}, details)

    def test_names_for_levels_on_netfx(self) -> None:
        self._standards_run(ironpython.NETFX)

    def test_names_for_levels_on_netcore(self) -> None:
        self._standards_run(ironpython.NETCORE)

    def _levels_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Levels.panel/LevelPair.pushbutton"))
        result, details = self._run(runtime, LEVELS_SCRIPT, {"lib": str(self.lib), "tool": str(tool)})
        here: dict = {}
        exec(LEVELS_WORK, here)
        said = here["level_work"](*_level_modules(tool))
        found = result["said"].encode("ascii").decode("unicode_escape").split("\n")
        self.assertEqual(len(found), len(said))
        self.assertEqual([pair for pair in zip(found, said) if pair[0] != pair[1]][:5], [])
        self.assertGreater(len(said), 1500)

    def test_levels_on_netfx(self) -> None:
        self._levels_run(ironpython.NETFX)

    def test_levels_on_netcore(self) -> None:
        self._levels_run(ironpython.NETCORE)

    def _legend_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Materials.panel/MaterialLegend.pushbutton"))
        result, details = self._run(runtime, LEGEND_SCRIPT, {"lib": str(self.lib), "support": str(REPO / "tests" / "support"), "tool": str(tool)})
        found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
        self.assertEqual((found["first"]["status"], found["first"]["summary"]), ("success", "Möbelplatten: 5 rows added"), details)
        self.assertEqual((found["second"]["status"], found["second"]["warnings"]), ("success", []), details)
        self.assertEqual(found["labels"][-1], "Ä-1 Filz", details)
        self.assertIn("Möbelplatte", found["labels"], details)
        self.assertIn("Legend_Ä-1 Filz", found["types"], details)
        self.assertEqual((len(found["types"]), set(found["pills"]), found["status"]["lead"]), (5, {"Unchanged"}, "Up to date."), details)
        self.assertEqual((found["used"], found["surprises"], found["page"], found["events"]), (3, 0, True, "one step: Material Legend"), details)

    def test_material_legend_on_netfx(self) -> None:
        self._legend_run(ironpython.NETFX)

    def test_material_legend_on_netcore(self) -> None:
        self._legend_run(ironpython.NETCORE)

    def _labels_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Annotation.panel/LegendLabels.pushbutton"))
        result, details = self._run(runtime, LABELS_SCRIPT, {"lib": str(self.lib), "support": str(REPO / "tests" / "support"), "tool": str(tool)})
        found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
        self.assertEqual([(each["status"], each["summary"], each["problems"]) for each in (found["added"], found["updated"])],
                         [("success", "5 labels added", []), ("success", "2 labels updated", [])], details)
        self.assertEqual((found["names"], found["same"], found["surprises"], set(found["when"])), (["Type Mark", "Größe", "Description"], ["same"], 0, {19}), details)
        self.assertIn("Type Mark: D3\nGröße: Ä-2\nDescription: Tür, zweiflügelig", found["lines"], details)
        self.assertIn("Größe", found["parameters"], details)
        self.assertEqual(found["events"], "commit Legend Labels", details)

    def test_legend_labels_on_netfx(self) -> None:
        self._labels_run(ironpython.NETFX)

    def test_legend_labels_on_netcore(self) -> None:
        self._labels_run(ironpython.NETCORE)

    def _views_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Views.panel/ThreeDByScopeBox.pushbutton"))
        result, details = self._run(runtime, VIEWS_SCRIPT, {"lib": str(self.lib), "support": str(REPO / "tests" / "support"), "tool": str(tool)})
        found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
        for name, names in (("worksets", ["3D WORKSET - Links", "3D WORKSET - Möbel"]), ("boxes", ["3D SCOPE BOX - Core", "3D SCOPE BOX - Möbellager"])):
            run = found[name]
            self.assertEqual((run["primary"]["label"], run["surprises"], run["first"]), ("Create 2 views", [], True), details)
            self.assertEqual((run["report"]["status"], [(row["name"], row["reason"], row["note"]) for row in run["report"]["rows"]]), ("success", [(each, "", "") for each in names]), details)
            self.assertEqual(run["report"]["rows"][0]["where"], "Views (Coordination) > 03-Coordination > 03-Coordination 3D > 02 - 3D View Coordination", details)
            self.assertIn("03-Coordination / 03-Coordination 3D", run["folders"], details)
        self.assertEqual((found["worksets"]["details"][2], found["boxes"]["details"][0]), ("Closed", "20'-0\" x 30'-0\" x 120'-0\""), details)
        self.assertEqual((found["off"], [value for _, value in found["seen"]]), (True, ["Hidden", "Hidden", "Hidden", "Visible", "Hidden"]), details)
        self.assertEqual(found["texts"], {"View Category": "03-Coordination", "View SubCategory": "03-Coordination 3D"}, details)
        self.assertEqual(found["events"], "commit 3D by Scope Box: 3D SCOPE BOX - Möbellager", details)

    def test_3d_views_on_netfx(self) -> None:
        self._views_run(ironpython.NETFX)

    def test_3d_views_on_netcore(self) -> None:
        self._views_run(ironpython.NETCORE)

    def _replace_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Elements.panel/ReplaceElement.pushbutton"))
        result, details = self._run(runtime, REPLACE_SCRIPT, {"lib": str(self.lib), "support": str(REPO / "tests" / "support"), "tool": str(tool)})
        found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
        for name, label in (("first", "Replace 3 elements"), ("second", "Replace 2 elements")):
            self.assertEqual((found[name]["primary"]["label"], found[name]["done"]["status"], found[name]["done"]["warnings"], found[name]["surprises"]), (label, "success", [], []), details)
        [group] = found["first"]["groups"]
        self.assertEqual((group["count"], group["way"], [tag["how"] for tag in group["tags"]], group["goes"], group["mirrored"]),
                         (3, "replaced", ["lost", "moves", "leaves"], [{"name": "Dimension segments", "count": 1}, {"name": "Dimensions", "count": 1}], 0), details)
        self.assertEqual((found["marks"], found["comments"], found["events"]), (["1", "2", "3"], "Für Möbel", "one step: Replace Element"), details)
        self.assertIn("60 x 200 grün", [each["name"] for each in found["types"]], details)
        self.assertEqual(sorted(found["tags"]), [1, 1, 1], details)

    def test_replace_element_on_netfx(self) -> None:
        self._replace_run(ironpython.NETFX)

    def test_replace_element_on_netcore(self) -> None:
        self._replace_run(ironpython.NETCORE)

    def _doctor_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Annotation.panel/TagDoctor.pushbutton"))
        result, details = self._run(runtime, DOCTOR_SCRIPT, {"lib": str(self.lib), "support": str(REPO / "tests" / "support"), "tool": str(tool), "folder": str(self.workspace / "remembered" / runtime)})
        found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
        self.assertEqual({name: (each["whose"], each["why"]) for name, each in found["whose"].items()}, {
            "KÖLN_24102": ("ours", "It has the same job number as this project: 24102."), "ARCH": ("theirs", "Its Organization Name is Ellis Vance, and this project's is BÖHM & Co."), "SITE": ("theirs", "You said so."),
            "FFE": ("", "Same Organization Name as this project: böhm & co. But its worksets aren't named like this project's: Core, Shell."),
            "LAND": ("ours", "Its worksets are named like this project's: öb - Beete.")}, details)
        self.assertEqual((found["answers"], found["project"]), ({"SITE": "theirs", "KÖLN": "ours"}, "c:\\ö\\haus.rvt"), details)
        self.assertEqual([[found[name][key] for key in ("lost", "nothing", "part", "place", "covered", "typed", "hidden", "unread")] for name in ("first", "second", "third")],
                         [[3, 3, 1, 3, 0, 2, 2, 5], [3, 4, 2, 3, 1, 1, 2, 0], [0, 2, 1, 3, 0, 2, 2, 5]], details)
        self.assertEqual([(done["status"], done["summary"]) for done in found["done"]], [("success", "Refreshed 3 tags"), ("success", "Reattached 1 tag"), ("success", "Deleted 2 tags")], details)
        self.assertIn("The material Fläche has no Mark.", found["titles"], details)
        self.assertEqual((found["stops"], found["log"], found["events"]), (["A-601 Lobby Elevations"], ["open Lobby Elevations", "open Level 1 - Finishes", "close Lobby Elevations"],
                                                                         "one step: Tag Doctor: delete tags"), details)
        self.assertIn("MT-73003?", found["prints"], details)

    def test_tag_doctor_on_netfx(self) -> None:
        self._doctor_run(ironpython.NETFX)

    def test_tag_doctor_on_netcore(self) -> None:
        self._doctor_run(ironpython.NETCORE)

    def _export_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Output.panel/SheetExport.pushbutton"))
        out = self.workspace / "exports é" / runtime
        out.mkdir(parents=True)
        result, details = self._run(runtime, EXPORT_SCRIPT, {"lib": str(self.lib), "tool": str(tool), "folder": str(self.workspace / "export state" / runtime), "out": str(out)})
        found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
        kitchen = "Küche 東"
        self.assertEqual((found["title"], found["problems"], found["begun"], found["folder"]), ("Haus " + kitchen, [], {"started": 6}, str(out)), details)
        self.assertEqual([(each["name"], each["status"], each["note"]) for each in found["files"]], [
            (f"A-1 {kitchen}.pdf", "ok", ""), (f"A-1 {kitchen}.dwg", "ok", ""), ("A-2 Bath.pdf", "ok", ""), ("A-2 Bath.dwg", "ok", ""), ("A-3 Fails.pdf", "failed", f"The printer says {kitchen}."),
            ("A-3 Fails.dwg", "failed", f"The printer says {kitchen}."), ("Set incomplete.pdf", "ok", "Without A-3.")], details)
        self.assertEqual((found["result"]["status"], found["result"]["sentence"], found["events"][-1]), ("partly", "4 files exported, 2 failed. The combined PDF lacks A-3. It is named Set incomplete.pdf.", "export_finished"), details)
        self.assertEqual((found["again"]["status"], found["again"]["singles"], found["again"]["sentence"][:34]), ("done", {"inside": True, "folder": "", "why": ""}, "The combined PDF has all 2 sheets."), details)
        combined = Reader((out / "PDF" / "Set.pdf").read_bytes())
        self.assertEqual([combined.objects[combined.ref(page, "/Contents")].rpartition("% ")[2][:128] for page in combined.pages], ["".join(map(chr, range(128, 256)))] * 2, details)
        self.assertEqual(found["known"], [True, False, False], details)
        self.assertEqual(found["own"], [f"Report {kitchen} 2.txt", "ours", "theirs", "two", ["note.json"], f"it has something in it that isn't from Sheet Export: {kitchen}.txt"], details)
        self.assertEqual(found["looks"], [True, None, "There is a folder named DWG.", True, True, "", [None, "DWG"]], details)
        self.assertEqual(found["locked"], [f"A-1 {kitchen}.dwg is open in another program. Close it there, then export again.", ["the same for all", None, f"AC1032 {kitchen}"], "", False, [], 0, [True, False, True]], details)
        self.assertEqual(found["changed"], [f"A-1 {kitchen}.dwg has changed since the list was made, so it isn't replaced.", ["the same for all", None, "changed"], "", False, [], 0, []], details)
        self.assertEqual(found["done"], ["", ["new", "new", "new"], "", False, [f"A-1 {kitchen}.dwg", "logo.png"], 2, [True, False, True]], details)
        self.assertEqual((found["restored"], found["left"], len(found["unfinished"]), found["ctypes"]), ([False, "new"], False, 1, False), details)
        before = f"{out}\\Replaced {kitchen}"
        self.assertEqual(found["unfinished"][0]["more"], [
            "It ended while files were taking their places.", f"Missing: A-1 {kitchen}.dwg.", f"In {before}, from before: A-1 {kitchen}.dwg. Put them back by hand if you need them.",
            f"Files from before that it had replaced are in {before}.", f"CAD that may be on it: {kitchen}."], details)
        self.assertEqual(found["memory"], "", details)
        self.assertRegex(found["low"], r"^Only [0-9.]+ GB of memory are left, and Revit uses [0-9]+ GB\.", details)
        self.assertEqual([name for name in found["there"] if not name.startswith(("_Export Reports\\", "Before ", "Replaced ", "Report ", ".fw-")) and "stopped" not in name], [
            "DWG", "DWG\\A-1 A₀.dwg", "DWG\\A-2 A₀.dwg", "DWG\\A-2 Bath.dwg", "DWG\\logo.png", "DWG\\new.png", "PDF", f"PDF\\A-1 {kitchen}.pdf", "PDF\\A-2 Bath.pdf", "PDF\\Set incomplete.pdf",
            "PDF\\Set.pdf", "_Export Reports"], details)

    def test_sheet_export_on_netfx(self) -> None:
        self._export_run(ironpython.NETFX)

    def test_sheet_export_on_netcore(self) -> None:
        self._export_run(ironpython.NETCORE)

    def _help_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Support.panel/BIMHelp.pushbutton"))
        result, details = self._run(runtime, HELP_SCRIPT, {"tool": str(tool)})
        self.assertEqual((result["asked"], result["ready"]), ([["email", "support"]], True), details)
        parts = urlsplit(result["opened"][0])
        self.assertEqual((parts.scheme, parts.path), ("mailto", "bim.help@quillmoor.example"), details)
        self.assertEqual(parse_qs(parts.query), {"subject": ["BIM Help"], "body": ["\r\n\r\nProject: Möbel & Co\r\nView: Ebene 1 – Übersicht?"]}, details)

    def test_bim_help_on_netfx(self) -> None:
        self._help_run(ironpython.NETFX)

    def test_bim_help_on_netcore(self) -> None:
        self._help_run(ironpython.NETCORE)

    def _marks_run(self, runtime: str) -> None:
        packages = self._engine(runtime).parents[3] / "site-packages"
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Materials.panel/TypeMarkSync.pushbutton"))
        with tempfile.TemporaryDirectory(prefix="formwork-marks-") as folder:
            file = Path(folder, "marks.xlsx")
            result, details = self._run(runtime, MARKS_SCRIPT, {
                "lib": str(self.lib), "support": str(REPO / "tests" / "support"), "tool": str(tool), "packages": str(packages), "file": str(file)})
            with zipfile.ZipFile(file) as workbook:
                words = workbook.read("xl/sharedStrings.xml").decode("utf-8")
        found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
        self.assertEqual((found["letters"], found["surprises"], found["events"]), (":;<>?[\\]`{|}~", 0, "commit Type Mark Sync"), details)
        self.assertEqual((found["name"], found["code"], "MÖ-07 Füße" in words, "Möbel<" in words), ("Füße neu", "WD-01 Ähnlich", True, True), details)
        done, page = found["done"], {each["name"]: each for each in found["page"]}
        self.assertEqual((done["status"], [each["reason"] for each in done["problems"]], done["undo"]), ("partial", ["René is editing it."], False), details)
        self.assertEqual((len(done["written"]), found["borrowed"]), (found["model"]["counts"]["types"] - 1, len(found["model"]["will_change"])), details)
        self.assertEqual((found["left"], page["Limestone 3/4\""]["parts"][0]["thick"], page["WD-01 Oak on sleepers"]["in_view"]), (["Raised floor"], "0.75\"", 2), details)

    def test_type_mark_sync_on_netfx(self) -> None:
        self._marks_run(ironpython.NETFX)

    def test_type_mark_sync_on_netcore(self) -> None:
        self._marks_run(ironpython.NETCORE)

    def _materials_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Materials.panel/MaterialsBatch.pushbutton"))
        registered = _excel_registered()
        before = _excel_processes() if registered else set()
        with tempfile.TemporaryDirectory(prefix="formwork-materials-") as folder:
            source = Path(folder, "materials.csv")
            source.write_bytes("Mark,Name,Comments\r\nXX-01,M\u00f6bel,first\r\nXX-02,Oak,\r\n".encode("utf-8-sig"))
            plain = _small_xlsx(Path(folder, "Plain.xlsx"), [["Mark", "Name"], ["XX-01", "M\u00f6bel"], ["", "White Oak"]])
            result, details = self._run(runtime, MATERIALS_SCRIPT, {
                "lib": str(self.lib), "tool": str(tool), "folder": folder, "csv": str(source), "plain": plain, "excel": registered})
            self.assertNotIn("error", result, details)
            found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
            names = sorted(path.name for path in Path(folder).iterdir())
            adopted = {}
            if registered:
                with zipfile.ZipFile(Path(folder, "Adopted.xlsx")) as workbook:
                    adopted = {name: workbook.read(name).decode("utf-8") for name in workbook.namelist() if name.startswith("xl/")}
        self.assertEqual([name for name in names if ".materialsbatch-" in name], [], details)
        self.assertEqual(found["read"], [["XX-01", "M\u00f6bel"], ["name:white oak", "White Oak"]], details)
        self.assertEqual((found["free"], found["plan"], found["check"], found["refused"]), (True, [12, ["XX-01"], False], 2, True), details)
        self.assertEqual(found["swap"], [["done", ""], True], details)
        messages, lock = found["held"]
        self.assertEqual([outcome for outcome, _ in messages], ["failed", "failed"], details)
        self.assertIn("The new version is beside it: Swap \u00e4.pending.2.xlsx.", messages[1][1], details)
        self.assertEqual((found["conflict"][0][0], found["conflict"][1:]), ("conflict", ["theirs", "ours"]), details)
        self.assertIn("Someone is writing into Swap \u00e4.xlsx just now", found["lease"], details)
        self.assertFalse(found["lock"], details)
        self.assertEqual(lock, [False, "Close Swap \u00e4.xlsx in Excel, then try again. The tool writes into it."], details)
        self.assertEqual(found["kept"], [["Swap \u00e4.pending.xlsx", "newer"], ["Swap \u00e4.pending.2.xlsx", "newest"], ["Swap \u00e4.conflict.xlsx", "ours"]], details)
        self.assertIn("is read-only.", found["read_only"], details)
        if not registered:
            return

        # Only the Excel that the script started is looked at: one that was running before is nobody's business here.
        self.assertNotIn(found["pid"], before, details)
        self.assertNotIn(found["pid"], _excel_processes(), details)
        self.assertEqual(found["ended"], ["closed", "exited"], details)
        self.assertEqual((found["new_problems"], found["writes"]), ([], [[["done", ""], []]] * 3), details)
        self.assertEqual(found["new"], [["XX-01", "M\u00f6bel", "", ""], ["XX-02", "Oak", "", ""]], details)
        self.assertEqual(found["first"], [[["XX-01", "M\u00f6bel neu", "Standard", "10,20,30"], ["0012", "Oak", "Standard", "10,20,30"]],
                                          "_ ", ["0012", "XX-01"]], details)
        self.assertEqual(found["second"], [["XX-01", "M\u00f6bel neu", "Custom", "200,1,1"], ["XX-02", "1/2", "Standard", "10,20,30"]], details)
        self.assertEqual(found["two_temps"], [True, True, [], "done"], details)
        self.assertEqual([row[:2] for row in found["taken_back"]], [["XX-01", "Kept"], ["XX-02", "1/2"]], details)
        outcome, message, left, asked = found["locked"]
        self.assertEqual((outcome, left), ("failed", ["Library \u00e4.pending.xlsx"]), details)
        self.assertIn("could not be replaced", message, details)
        self.assertTrue(asked.startswith("Close Library \u00e4.xlsx in Excel"), details)
        self.assertEqual(found["unchanged"], ["Kept", "While open"], details)
        self.assertEqual(found["adopted"], [["XX-01", "Eiche \u00e4", "Standard", "10,20,30"]], details)
        self.assertIn('name="Notes"', adopted["xl/workbook.xml"], details)
        formulas = "".join(content for name, content in adopted.items() if name.startswith("xl/worksheets/"))
        self.assertIn("<f>2*3</f>", formulas, details)
        self.assertIn("<f>Materials!C2+1</f>", formulas, details)

    def _materials_window_run(self, runtime: str) -> None:
        """What the window does, on the stand-in Revit and with the real Excel: a CSV becomes a library, and two runs change both."""
        self._engine(runtime)
        if not _excel_registered():
            self.skipTest("Excel is not installed.")
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Materials.panel/MaterialsBatch.pushbutton"))
        before = _excel_processes()
        with tempfile.TemporaryDirectory(prefix="formwork-materials-") as folder:
            Path(folder, "Liste.csv").write_bytes("Mark,Name,Comments\r\nMÖ-01,Möbelplatte,\r\nWD-02,Walnut,geölt\r\n,Fuge,\r\n".encode("utf-8-sig"))
            result, details = self._run(runtime, MATERIALS_WINDOW_SCRIPT, {
                "lib": str(self.lib), "support": str(REPO / "tests" / "support"), "tool": str(tool), "folder": folder})
            self.assertNotIn("error", result, details)
            names = sorted(path.name for path in Path(folder).iterdir() if path.is_file())
        found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
        self.assertNotIn(found["pid"], _excel_processes() - before, details)
        self.assertEqual(names, ["Liste.csv", "Liste.xlsx"], details)
        self.assertEqual((found["saved"], found["first"], found["again"]), (4, ["success", 3, []], "Apply"), details)
        self.assertEqual(found["second"], ["partial", ["_CP-01_Carpet tile"], [["_MÖ-09_Möbelplatte", "Mark"]]], details)
        self.assertEqual((found["library"], found["edits"]), (["MÖ-01", "WD-02", ""], ["MÖ-01"]), details)
        self.assertEqual(found["third"], ["success", True], details)
        self.assertEqual(found["materials"], [["MÖ-09", "_MÖ-09_Möbelplatte"], ["", "_Fuge"]], details)
        self.assertEqual(found["typed"], [["Walnut", "geölt\nmatt", "15"], ["Fuge", "2", ""]], details)
        self.assertEqual(found["fourth"], ["success", "", ""], details)
        self.assertEqual((found["events"], found["surprise"], found["session"]), (4, ["WD-02 Walnut"], "closed"), details)

    def test_the_window_of_materials_batch_on_netfx(self) -> None:
        self._materials_window_run(ironpython.NETFX)

    def test_the_window_of_materials_batch_on_netcore(self) -> None:
        self._materials_window_run(ironpython.NETCORE)

    def test_materials_batch_on_netfx(self) -> None:
        self._materials_run(ironpython.NETFX)

    def test_materials_batch_on_netcore(self) -> None:
        self._materials_run(ironpython.NETCORE)

    def _crops_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Views.panel/CropAdjust.pushbutton"))
        with tempfile.TemporaryDirectory(prefix="formwork-remembered-") as folder:
            result, details = self._run(runtime, CROPS_SCRIPT, {"lib": str(self.lib), "support": str(REPO / "tests" / "support"), "tool": str(tool), "folder": folder})
        found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
        self.assertEqual(found["rows"], [["Key", "stays", None], ["Level 2", "changes", ["104'-0\"", "84'-0\""]], ["M\u00f6bel", "changes", ["108'-0\"", "88'-0\""]],
                                         ["Section 1", "changes", ["54'-0\"", "98'-0\""]], ["Wing - Enlarged", "changes", ["44'-0\"", "34'-0\""]]], details)
        self.assertEqual(found["measured"], "1/2\" on the sheet is 4'-0\" at 1/8\" = 1'-0\" and 2'-0\" at 1/4\" = 1'-0\".", details)
        self.assertEqual((found["summary"], found["said"]), ("Changed 4 views", ["104'-0\" × 84'-0\", was 100'-0\" × 80'-0\"", "off scope box Core", "annotation crop changed"]), details)
        self.assertEqual((found["errors"], found["bad"], found["again"], found["page"], found["surprises"], found["events"]), ({}, None, "M\u00f6bel", True, 0, "one step: Bulk Crop Adjust"), details)
        self.assertEqual((found["same"], found["held"], found["small"]), (True, [""] * 5, '0.005"'), details)

    def test_crop_adjust_on_netfx(self) -> None:
        self._crops_run(ironpython.NETFX)

    def test_crop_adjust_on_netcore(self) -> None:
        self._crops_run(ironpython.NETCORE)

    def _tags_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Annotation.panel/AutoTag.pushbutton"))
        with tempfile.TemporaryDirectory(prefix="formwork-remembered-") as folder:
            result, details = self._run(runtime, TAGS_SCRIPT, {"lib": str(self.lib), "support": str(REPO / "tests" / "support"), "tool": str(tool), "folder": folder})
        self.assertNotIn("error", result, details)
        found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
        self.assertEqual(found["steps"], ["", "Upper", "", "Upper"], details)
        self.assertEqual((found["found"], found["button"]), ([["OST_Rooms", 1, 0, True], ["OST_Furniture", 4, 1, True], ["OST_Walls", 1, 0, True]], "Tag 6 elements in 2 views"), details)
        self.assertEqual(found["preview"], ["ready", "Tür", 5, [-0.3, -0.125, 0.3, 0.125], "1/4\" = 1'-0\"", True], details)
        self.assertEqual((found["result"], found["left"]), (["success", "6 tags in 2 views.", ""], [0, 0, 0]), details)
        self.assertEqual((found["stopped"], found["preset"]), ("5 tags in 1 view. Stopped after 1 of 2 views.", ["Preset Möbel groß is in use: Rooms, Furniture and Walls are checked, linked models included."]), details)
        # The plan is turned, and the text could have more lines by the size of the tag's box.
        self.assertEqual((found["gap"], found["notes"]), ([0.1875, 0.3625, True, 0.125], [["In this rotated view, some tags of Furniture can be further away than the offset."], []]), details)
        self.assertEqual(found["undone"], [5, "5 tags in 1 view. 1 tag is gone again.", "Tag 1 element in 1 view", 6], details)
        self.assertEqual(found["took"], [["6 tags are taken back."], 0], details)
        self.assertEqual((found["pick"]["by"], found["pick"]["views"][0]["by"]["Plangröße"]), (["View type", "Plangröße"], "groß"), details)
        self.assertEqual((found["again"][0], dict(found["again"][1])["type"], dict(found["again"][1])["position"]), (["Möbel groß"], ["Möbelschild", "Groß"], "NE"), details)

    def test_auto_tag_on_netfx(self) -> None:
        self._tags_run(ironpython.NETFX)

    def test_auto_tag_on_netcore(self) -> None:
        self._tags_run(ironpython.NETCORE)

    def _bubbles_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Annotation.panel/GridBubbles.pushbutton"))
        result, details = self._run(runtime, BUBBLES_SCRIPT, {"lib": str(self.lib), "support": str(REPO / "tests" / "support"), "tool": str(tool)})
        found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
        self.assertEqual(found["names"], ["1", "2", "3", "10", "A", "B", "R", "W1", "W2", "W3", "Ä"], details)
        self.assertEqual((found["counts"]["bubbles_hidden"], found["counts"]["alignments"], found["page"]), (14, 9, True), details)
        self.assertEqual(found["summary"], "14 bubbles off, 8 heads moved (7 to 2D), in 2 views", details)
        self.assertEqual(found["problems"], [{"grid": "Ä", "reason": "Revit would not move this head."}], details)
        self.assertEqual((found["surprises"], found["events"]), (1, "one step: Grid Bubbles"), details)

    def test_grid_bubbles_on_netfx(self) -> None:
        self._bubbles_run(ironpython.NETFX)

    def test_grid_bubbles_on_netcore(self) -> None:
        self._bubbles_run(ironpython.NETCORE)

    def test_text_goes_through_the_bridge_as_it_is(self) -> None:
        # The first two are genuine names whose letters are also the bytes of other text.
        names = ["Tower 90Â°", "MÃ¶bel", "90°", "Möbel", "Ångström – №5 “x”", "柱 1", "Roof 😀 é", "Plain"]
        messages = [json.dumps({"id": index, "method": method, "kwargs": {"value": names}}, ensure_ascii=ascii_only)
                    for index, (method, ascii_only) in enumerate((("echo", True), ("echo", False), ("lengths", True)))]
        messages += [json.dumps({"id": 9, "method": "fail", "args": [name]}) for name in names]
        case = {"names": names, "ascii": ["a", 1], "messages": messages, "utf8": list("Möbel".encode()), "half": chr(0xD800)}
        for runtime in (ironpython.NETFX, ironpython.NETCORE):
            with self.subTest(runtime=runtime):
                self._engine(runtime)
                self._prepare_workspace()
                result, details = self._run(runtime, BRIDGE_SCRIPT, dict(case, lib=str(self.lib)))
                echoed, raw, lengths, *errors = [json.loads(reply) for reply in result["sent"]]
                self.assertEqual((echoed["result"], raw["result"]), (names, names), details)
                self.assertEqual(lengths["result"], [len(name.encode("utf-16-le")) // 2 for name in names], details)     # Python got them whole, too
                self.assertEqual([reply["error"] for reply in errors], names, details)
                self.assertEqual(json.loads(result["keys"]), {name: [name, [name]] for name in names}, details)
                self.assertEqual(json.loads(result["bytes"]), ["Möbel"] * 3, details)
                self.assertEqual(json.loads(result["other"]), [None, True, 7, 0.5, "", "plain", "a?", {"n": 1}], details)
                self.assertEqual(json.loads(result["echoed"]), {"id": 1, "ok": True, "result": ["a", 1]}, details)

    def test_a_refusal_is_one_sentence(self) -> None:
        for runtime in (ironpython.NETFX, ironpython.NETCORE):
            with self.subTest(runtime=runtime):
                self._engine(runtime)
                self._prepare_workspace()
                result, details = self._run(runtime, CHANGES_SCRIPT, {"lib": str(self.lib), "support": str(REPO / "tests" / "support")})
                self.assertEqual(result["said"][0].split(" (")[0], "The curve is too short.", details)
                self.assertEqual(result["said"][1:], ["Not now.", 7, "raised"], details)

    def test_spline_to_arcs_on_netfx(self) -> None:
        self._spline_run(ironpython.NETFX)

    def test_spline_to_arcs_on_netcore(self) -> None:
        self._spline_run(ironpython.NETCORE)

    def _slicer_run(self, runtime: str) -> None:
        self._engine(runtime)
        self._prepare_workspace()
        tool = next(self.workspace.glob("extensions/*.extension/*.tab/Elements.panel/SegmentSlicer.pushbutton"))
        case = {"lib": str(self.lib), "support": str(REPO / "tests" / "support"), "tool": str(tool)}
        result, details = self._run(runtime, SLICER_SCRIPT, case)
        found = json.loads(result["text"].encode("ascii").decode("unicode_escape"))
        self.assertEqual(found["states"], ["keep", "delete", "keep", "keep", "delete", "keep", "same", "same"], details)
        self.assertIn("a gap, a branch", found["open"], details)
        self.assertEqual(found["why"], "Revit would delete what is attached: Möbel (1).", details)
        self.assertEqual(found["summary"], "Sliced 2 curves, drew 4 new segments and deleted 2 segments inside the boundary", details)
        self.assertEqual((found["events"], found["left"]), (["start Segment Slicer", "one step: Segment Slicer"], 10), details)

    def test_segment_slicer_on_netfx(self) -> None:
        self._slicer_run(ironpython.NETFX)

    def test_segment_slicer_on_netcore(self) -> None:
        self._slicer_run(ironpython.NETCORE)

    def test_array_along_path_on_netfx(self) -> None:
        self._array_modules(ironpython.NETFX)

    def test_array_along_path_on_netcore(self) -> None:
        self._array_modules(ironpython.NETCORE)

    def test_compile_on_netfx(self) -> None:
        self._compile_generated_modules(ironpython.NETFX)

    def test_compile_on_netcore(self) -> None:
        self._compile_generated_modules(ironpython.NETCORE)


if __name__ == "__main__":
    unittest.main()
