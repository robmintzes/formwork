# SPDX-License-Identifier: MIT
"""Show Own Grids & Levels Only's page: the generated HTML and script over a stand-in document, talking to the web kit's own bridge.
The page runs in Node, and what it asks Python is answered while it runs by the tool's real Python on the stand-in Revit, so a
change on either side of the contract shows here. The look is reviewed in a browser."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import unittest

from formwork_engine.adapters.own_grids import for_firm
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from formwork_engine.tokens import contrast_ratio
from tests.support import revit_datums
from tests.support.own_grids import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "tool.js")
NODE = shutil.which("node")


def rendered(name="bimxbert"):
    loaded = profile(name)
    tool = for_firm(loaded)
    values = template_values(loaded, tool)
    return {file: render_template(tool, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- what somebody does in Revit meanwhile
def add_grid(host):
    revit_datums.Grid(host.doc, "10")


def two_models_of_that_name(host):
    """The other consultant's model has a workset of the same name, too."""
    host.doc.mep.source.worksets[2].Name = "Shared Levels and Grids"
    host.window.links = host.script.reader.in_links(host.doc)


def one_user_of_the_filter(host):
    host.doc.templates["Ceiling Plan"].filters = {}


def no_user_of_the_filter(host):
    for name in ("Finish Plan", "Ceiling Plan"):
        host.doc.templates[name].filters = {}


def hold_filter(host):
    found = next(each for each in host.doc.elements.values() if isinstance(each, revit_datums.Filter))
    host.doc.held = {found.Id: "jdoe"}


def hide_workset(host):
    """Five elevations don't show the workset with our grids and levels."""
    for name in ("North", "East", "South", "West", "Lobby"):
        revit_datums.Template(host.doc, name, "Elevation", template=False).without = {2}


def close_project(host):
    host.doc.IsValidObject = False


CONTROLS = {function.__name__: function for function in (add_grid, two_models_of_that_name, one_user_of_the_filter, no_user_of_the_filter, hold_filter, hide_workset, close_project)}


# ---------------------------------------------------------------- the page in Node, Python beside it
BROWSER = r'''
window.matchMedia = () => ({matches: false, addEventListener() {}});
El.prototype.getAnimations = function () { return []; };
El.prototype.animate = () => ({cancel() {}});
document.getAnimations = () => [];
document.dispatchEvent = event => { document.on.filter(l => l.name === event.type).forEach(l => l.fn(event)); return true; };
// As a browser does, a box that the markup checks is checked.
document.body.querySelectorAll("input[checked]").forEach(el => { el.checked = true; });
'''

HELPERS = r'''
const $ = id => document.getElementById(id);
const flush = async () => { for (let i = 0; i < 4; i++) await new Promise(resolve => setImmediate(resolve)); };
const sent = method => posted.filter(m => m.method === method);
const last = method => { const all = sent(method); assert.ok(all.length, "no " + method); return all[all.length - 1]; };
const waiting = method => { const found = sent(method).find(m => !m.answered); assert.ok(found, "nothing waits on " + method); return found; };
const open_calls = () => posted.filter(m => !m.answered && m.method !== "client_error" && m.method !== "close_window");
const nothingWaits = method => assert.ok(!sent(method).some(m => !m.answered), method + " was sent");
async function answer(message, result, error) {
  message.answered = true;
  receive({data: error ? {id: message.id, ok: false, error} : {id: message.id, ok: true, result}});
  await flush();
}
const inbox = [];
let wake = null;
require("node:readline").createInterface({input: process.stdin}).on("line", line => { inbox.push(JSON.parse(line)); if (wake) wake(); });
function ask(payload) {
  return new Promise(resolve => {
    wake = () => { if (inbox.length) { wake = null; resolve(inbox.shift()); } };
    process.stdout.write("\u0001" + JSON.stringify(payload) + "\n");
    wake();
  });
}
const python = message => ask({id: message.id, method: message.method, args: message.args, kwargs: message.kwargs});
const control = name => ask({control: name});
// Answers the oldest message of a method that waits with what Python really says.
async function serve(method = "plan") {
  const message = waiting(method), reply = await python(message);
  await answer(message, reply.result, reply.ok ? null : reply.error);
  return reply;
}
async function settle() { while (open_calls().length) await serve(open_calls()[0].method); }
async function wait(ms) { tick(ms); await flush(); }
const open = async () => { await flush(); await serve("init_data"); await serve(); };

function tap(el) {
  assert.ok(el, "nothing to tap");
  keyboard = false;
  dispatch(el, "pointerdown");
  moveFocus(el);
  if (el.tagName === "input" && el.type === "checkbox") {
    el.checked = !el.checked;
    dispatch(el, "click");
    dispatch(el, "change");
    return;
  }
  dispatch(el, "click");
}
function press(name, more) {
  const el = document.activeElement;
  keyboard = true;
  const event = dispatch(el, "keydown", Object.assign({key: name, ctrlKey: false, altKey: false, metaKey: false, shiftKey: false, repeat: false}, more));
  if (!event.defaultPrevented && el.tagName === "button" && name === "Enter") dispatch(el, "click");
  return event;
}
function choose(value) { moveFocus($("workset")); $("workset").value = value; dispatch($("workset"), "change"); }
function type(id, value) { moveFocus($(id)); $(id).value = value; dispatch($(id), "input"); }
function windowEvent(name, props) {
  const event = Object.assign({type: name, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; },
    stopImmediatePropagation() {}, stopPropagation() {}}, props);
  window.dispatchEvent(event);
  return event;
}

const spoken = [];
const announce = window[NS + "ui"].announce;
window[NS + "ui"].announce = words => { spoken.push(words.trim()); announce(words); };
const said = words => spoken.filter(each => each.includes(words)).length;

const run = () => $("btn-run"), label = () => $("run-label").textContent, line = () => $("line").textContent;
const locked = el => el.getAttribute("aria-disabled") === "true";
const shown = id => !$(id).hidden;
const words = id => shown(id) ? $(id).textContent : "";
const clash = () => shown("clash") ? $("clash-words").textContent : "";
const news = () => shown("news") ? $("news").textContent : "";
const menu = () => $("workset").children.map(o => o.textContent);
const rows = () => $("templates").children.filter(row => !row.hidden).map(row => row.querySelector("input"));
const names = () => $("templates").children.filter(row => !row.hidden).map(row => row.querySelectorAll(".og-template__name")[0].textContent);
const row = name => $("templates").children.find(row => row.querySelectorAll(".og-template__name")[0].textContent === name);
const box = name => row(name).querySelector("input");
const note = name => { const found = row(name).querySelector(".og-template__note"); return found ? found.textContent : ""; };
const kindOf = name => { const found = row(name).querySelector(".og-template__kind"); return found ? found.textContent : ""; };
const checked = () => $("templates").children.filter(row => row.querySelector("input").checked).map(row => row.querySelectorAll(".og-template__name")[0].textContent);
const asked = () => last("plan").kwargs.choices;
// Check all, and what Python says of it.
async function checkAll() { tap($("btn-all")); await serve(); }

const OWN = NAME + " Levels and Grids";
const CLASH = "The linked model ARCH also has a workset called Shared Levels and Grids, so its 7 grids and 3 levels would still show.";
const NO_TEMPLATES = "Choose at least one view template.";
const CHOOSE = "Choose the workset that has our grids and levels.";
const MOVED = "Something has changed in Revit. Look again, then press again.";
const WAIT = "Still looking at the project. Press again in a moment.";
'''

SHORT_NAMES = {"bimxbert": "BIMxBert", "quillmoor": "Quillmoor"}


class NodeCase(unittest.TestCase):
    def run_page(self, body, query="", name="bimxbert", before="", hosted=True):
        files = rendered(name)
        kit = assets(name)
        code = "\n".join((
            STAND_IN,
            "const NS = " + json.dumps(name) + ";",
            "const NAME = " + json.dumps(SHORT_NAMES[name]) + ";",
            "const BODY = " + json.dumps(body_of(files["tool.html"])) + ";",
            DOM,
            BROWSER,
            "" if hosted else "window.chrome = undefined;",
            before, kit["bridge.js"], kit["tool-ui.js"], kit["motion.js"], files["tool.js"],
            HELPERS,
            "(async () => {", body, "})().then(() => process.exit(0), error => { console.error(error); process.exit(1); });",
        ))
        host = PreviewHost(profile(name), query)
        try:
            with tempfile.TemporaryDirectory(prefix="og-page-") as folder:
                script = Path(folder, "page.js")
                script.write_text(code, encoding="utf-8")
                errors = Path(folder, "errors.txt")
                heard = []
                with errors.open("w", encoding="utf-8") as log:
                    process = subprocess.Popen([NODE, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, encoding="utf-8")
                    stop = threading.Timer(90, process.kill)
                    stop.start()
                    try:
                        for text in process.stdout:
                            if not text.startswith("\x01"):
                                heard.append(text)
                                continue
                            message = json.loads(text[1:])
                            if "control" in message:
                                CONTROLS[message["control"]](host)
                                reply = {"ok": True}
                            else:
                                reply = host.message(json.dumps(message))[-1]
                            process.stdin.write(json.dumps(reply) + "\n")
                            process.stdin.flush()
                        process.wait()
                    finally:
                        stop.cancel()
                        process.kill()
                        process.stdin.close()
                        process.stdout.close()
                        process.wait()
                self.assertEqual(process.returncode, 0, "".join(heard) + errors.read_text(encoding="utf-8")[-3000:])
        finally:
            host.close()


class RenderTests(unittest.TestCase):
    def test_the_page_is_neutral_mit_and_offline_for_both_profiles(self):
        for name in PROFILES:
            files = rendered(name)
            with self.subTest(profile=name):
                diags = Diagnostics()
                check_outputs([text_file("page/" + file, content, "own-grids-levels") for file, content in files.items()], diags)
                self.assertFalse(diags.has_errors, diags.items)
            for file, content in files.items():
                with self.subTest(profile=name, file=file):
                    self.assertNotIn("SPDX", content)
                    self.assertNotRegex(content, r"(?i)rgdt|rockwell|\brg-")
                    self.assertNotRegex(content, r"\{\{|—")

    def test_the_policy_allows_the_two_hosts_and_nothing_inline(self):
        for name in PROFILES:
            page = rendered(name)["tool.html"]
            policy = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', page).group(1)
            with self.subTest(profile=name):
                rules = dict(rule.strip().split(" ", 1) for rule in policy.split(";"))
                self.assertEqual((rules["default-src"], rules["connect-src"]), ("'none'", "'none'"))
                self.assertNotIn("unsafe", policy)
                self.assertNotRegex(page, r"<style|<script>| style=| on\w+=")

    def test_the_head_and_the_foot_are_the_kits(self):
        page = rendered()["tool.html"]
        self.assertIn('<h1 class="ws-title">Show BIMxBert Grids & Levels Only</h1>', page)
        for part in ('class="ws-kicker"', 'class="ws-wordmark"', 'class="ws-motion"', 'data-usage="one-time"', "ws-actions", "ws-search", "/bridge.js", "/tool-ui.js", "/motion.js", "/workspace.css"):
            self.assertIn(part, page)

    def test_the_script_is_es5_and_writes_no_markup(self):
        script = rendered()["tool.js"]
        code = re.sub(r"/\*.*?\*/|//[^\n]*|\"(?:[^\"\\]|\\.)*\"", "", script, flags=re.S)
        self.assertNotRegex(code, r"=>|\b(const|let|class|async|await)\b|`|\.includes\(|\.find\(|Object\.assign")
        self.assertNotRegex(script, r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\b(confirm|alert|prompt)\(")

    @unittest.skipUnless(NODE, "Node required")
    def test_the_script_parses_for_both_profiles(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                result = subprocess.run([NODE, "--check", "-"], input=rendered(name)["tool.js"], capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_text_is_never_under_12px_colors_are_tokens_and_classes_are_its_own(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            with self.subTest(profile=name):
                self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
                for size in re.findall(r"font(?:-size)?:[^;{}]*?\b(\d+(?:\.\d+)?)px", css):
                    self.assertGreaterEqual(float(size), 12, size)
                self.assertIn("forced-colors", css)
                for selector in re.findall(r"^\.([\w-]+)", css, flags=re.M):
                    self.assertRegex(selector, r"^(og|ws)(-|$)")

    def test_the_warning_can_be_read_and_its_mark_seen_in_both_profiles(self):
        for name in PROFILES:
            tokens = profile(name).tokens
            ink, ground, mark = (tokens.color("color." + key) for key in ("text.primary", "status.warning.bg", "status.warning.fg"))
            with self.subTest(profile=name):
                self.assertGreaterEqual(contrast_ratio(ink, ground), 4.5)
                self.assertGreaterEqual(contrast_ratio(mark, ground), 3)


@unittest.skipUnless(NODE, "Node required")
class FirstScreenTests(NodeCase):
    def test_what_is_there_at_first(self):
        self.run_page(r'''
assert.ok(locked(run())); assert.equal(line(), "Reading the project…"); assert.ok($("main-body").inert);
assert.equal(document.querySelector("[aria-live]").textContent, "Reading the project.");
await flush();
assert.deepEqual(last("init_data").kwargs, {});
await serve("init_data");
assert.ok(!$("main-body").inert);
assert.ok($("grids").checked && $("levels").checked);
assert.equal(document.activeElement.id, "grids");
assert.deepEqual(menu(), ["Choose a workset", "Shared Levels and Grids: 5 grids, 2 levels", "Shell: 1 grid", "New workset…"]);
assert.equal($("workset").value, "w:Shared Levels and Grids");
assert.ok($("workset").children[0].disabled);
assert.ok(!shown("new-row"));
assert.deepEqual(asked(), {grids: true, levels: true, workset: "Shared Levels and Grids", make: false, move: false, filter: "", templates: []});
await serve();
assert.equal(clash(), CLASH);
assert.equal($("clash").querySelector(".sr-only").textContent, "Warning: ");
assert.ok(shown("btn-own"));
assert.ok(shown("move-row")); assert.equal($("move-words").textContent, "Move all grids and levels of this project to it");
assert.equal($("move-note").textContent, "1 grid of ours is on another workset, so it would be hidden, too. Check this to keep it.");
assert.ok(!$("move").checked);
assert.equal(words("unloaded"), "1 linked model isn't loaded, so its grids and levels weren't checked.");
assert.equal(words("filter-there"), ""); assert.ok(!shown("remembers") && !shown("trouble"));
assert.equal(line(), NO_TEMPLATES); assert.equal(label(), "Set view templates"); assert.ok(locked(run()));
assert.equal(run().getAttribute("aria-describedby"), "line");
assert.deepEqual(spoken, ["Ready. " + CLASH]);
await checkAll();
assert.equal(said(CLASH), 1, "what was heard isn't said again");
''')

    def test_without_the_firms_workset_nothing_is_chosen(self):
        self.run_page(r'''
await open();
assert.equal($("workset").value, "");
assert.ok(!shown("move-row")); assert.equal(clash(), "");
assert.equal(line(), CHOOSE); assert.ok(locked(run()));
assert.equal(spoken[spoken.length - 1], "Ready. " + CHOOSE);
choose("w:Grids"); await serve();
assert.equal(line(), NO_TEMPLATES);
''', query="missing")

    def test_a_project_with_one_of_our_own_and_no_links_has_nothing_to_warn_of(self):
        self.run_page(r'''
await open();
assert.equal($("workset").value, "w:" + OWN);
assert.equal(clash(), ""); assert.equal(words("unloaded"), ""); assert.ok(!shown("move-row"));
assert.equal(asked().move, false);
''', query="own&alone")

    def test_the_other_firms_name_is_on_the_own_workset(self):
        self.run_page(r'''
await open();
assert.equal($("workset").value, "");
choose("new"); await serve();
assert.equal($("new-name").value, "Quillmoor Levels and Grids");
''', name="quillmoor")


@unittest.skipUnless(NODE, "Node required")
class WorksetTests(NodeCase):
    def test_the_warning_counts_what_is_checked_and_names_every_model(self):
        self.run_page(r'''
await open();
tap($("levels")); await serve();
assert.equal(clash(), "The linked model ARCH also has a workset called Shared Levels and Grids, so its 7 grids would still show.");
tap($("levels")); tap($("grids")); await settle();
assert.equal(clash(), "The linked model ARCH also has a workset called Shared Levels and Grids, so its 3 levels would still show.");
tap($("grids")); await serve();
await control("two_models_of_that_name");
tap($("levels")); tap($("levels")); await settle();
assert.equal(clash(), "The linked models ARCH and MEP also have a workset called Shared Levels and Grids, so their 9 grids and 4 levels would still show.");
assert.equal(said("ARCH and MEP also have"), 1);
// A workset that a model has, with nothing of the kind on it, is no trouble.
choose("w:Shell"); await serve();
assert.equal(clash(), "");
''')

    def test_the_button_for_a_workset_of_our_own_makes_one(self):
        self.run_page(r'''
await open();
await checkAll();
tap($("btn-own"));
assert.equal($("workset").value, "new"); assert.ok(shown("new-row")); assert.equal($("new-name").value, OWN);
assert.equal(document.activeElement.id, "new-name"); assert.ok($("new-name").selected);
assert.ok($("move").checked);
assert.equal(said("A workset of our own is chosen."), 1);
assert.deepEqual([asked().make, asked().workset, asked().move], [true, OWN, true]);
await serve();
assert.equal(clash(), ""); assert.ok(!shown("btn-own"));
assert.equal($("move-note").textContent, "6 grids and 2 levels are on other worksets.");
assert.equal(line(), "Makes the workset " + OWN + ", moves 6 grids and 2 levels to it, and hides linked models' grids and levels in 2 views (3 view templates).");
assert.equal(label(), "Set 3 view templates"); assert.ok(!locked(run()));
''')

    def test_the_button_chooses_our_own_when_it_is_there(self):
        self.run_page(r'''
await open();
choose("w:Shared Levels and Grids"); await serve();
assert.equal(clash(), CLASH);
tap($("btn-own"));
assert.equal($("workset").value, "w:" + OWN); assert.ok(!shown("new-row"));
assert.equal(asked().make, false); assert.equal(asked().workset, OWN);
assert.equal(document.activeElement.id, "workset");
await serve();
assert.equal(clash(), "");
''', query="own")

    def test_the_last_entry_of_the_menu_is_the_same_choice(self):
        self.run_page(r'''
await open();
await checkAll();
choose("new");
assert.equal($("new-name").value, OWN); assert.ok($("move").checked); assert.equal(document.activeElement.id, "new-name");
await serve();
// Typing asks 150 ms after the last key, and not before.
type("new-name", "Shel"); await wait(100);
type("new-name", "Shell"); await wait(149); nothingWaits("plan");
await wait(1);
assert.equal(asked().workset, "Shell");
await serve();
assert.equal(line(), "There is a workset Shell already. Choose it instead."); assert.ok(locked(run()));
assert.equal(said("There is a workset Shell already"), 1);
// A workset that is chosen from the menu doesn't take the moving with it.
choose("w:Shell");
assert.ok(!$("move").checked); assert.equal(asked().move, false);
''')

    def test_a_taken_own_name_is_not_offered_as_new(self):
        self.run_page(r'''
await open();
choose("new");
assert.equal($("new-name").value, "");
await serve();
assert.equal(line(), "Name the new workset.");
''', query="own")

    def test_moving(self):
        self.run_page(r'''
await open();
await checkAll();
tap($("levels")); await serve();
assert.equal($("move-words").textContent, "Move all grids of this project to it");
tap($("move")); assert.equal(asked().move, true); await serve();
assert.equal(line(), "Moves 1 grid to the workset Shared Levels and Grids and hides linked models' grids in 2 views (3 view templates). ARCH's 7 grids still show.");
// With levels alone there is none elsewhere, so there is nothing to move, and nothing is sent to move.
tap($("levels")); tap($("grids")); await settle();
assert.ok(!shown("move-row")); assert.equal(asked().move, false);
assert.equal(line(), "Hides linked models' levels in 2 views (3 view templates). ARCH's 3 levels still show.");
''')

    def test_views_that_dont_show_the_workset(self):
        self.run_page(r'''
await open(); await control("hide_workset");
tap($("move")); await serve();
const WARN = "This workset is hidden in North, East, South, and 2 more, so our grids and levels would vanish there. Show it in those views first (Visibility/Graphics, Worksets), or choose another workset.";
assert.equal($("vanish-words").textContent, WARN); assert.ok(shown("vanish")); assert.equal(said(WARN), 1);
await checkAll(); assert.match(line(), / Ours vanish from 5 views\./);
tap($("move")); await serve(); assert.ok(!shown("vanish"));
''')

    def test_a_template_that_changes_nothing_isnt_promised_anything(self):
        self.run_page(r'''
await open();
tap(box("Working")); await serve();
assert.equal(line(), "Sets the filter in 1 view template, but no view changes: it doesn't control filters.");
tap(box("Finish Plan")); await serve();
assert.equal(line(), "Hides linked models' grids and levels in 2 views (1 view template). Also hides 1 grid of ours. ARCH's 7 grids and 3 levels still show.");
''')

    def test_who_has_a_view_template_is_said_before(self):
        self.run_page(r'''
await open(); assert.equal(note("Elevation"), "jdoe may be editing it. Then it isn't set"); assert.equal(note("Finish Plan"), "");
''', query="held")

    def test_none_of_ours_would_show(self):
        self.run_page(r'''
await open();
choose("new"); await serve();
assert.equal(line(), NO_TEMPLATES); assert.ok(shown("remembers"));
tap($("move")); await serve();
assert.equal(line(), "None of our grids and levels are on the workset " + OWN + ", so all would be hidden. Move them there, or choose another one.");
assert.equal(said("None of our grids and levels are on"), 1); assert.ok(locked(run()));
choose("w:Shell"); await serve();
assert.equal(line(), "None of our levels are on the workset Shell, so all would be hidden. Move them there, or choose another one.");
tap($("levels")); await serve();
assert.equal(line(), NO_TEMPLATES, "its one grid would show"); assert.ok(!shown("remembers"));
''')


@unittest.skipUnless(NODE, "Node required")
class TemplateTests(NodeCase):
    def test_each_has_its_kind_and_what_there_is_to_say(self):
        self.run_page(r'''
await open();
assert.deepEqual(names(), ["Ceiling Plan", "Elevation", "Finish Plan", "Working"]);
assert.deepEqual(names().map(kindOf), ["Ceiling plan, no views", "Elevation, no views", "Floor plan, 2 views", "Floor plan, no views"]);
assert.deepEqual(names().map(note), ["Hides them already", "", "Hides them already", "Doesn't control filters, so its views won't change"]);
assert.ok(!shown("no-templates")); assert.ok(shown("template-tools"));
''', query="there")

    def test_every_kind_is_said_in_words_and_another_not_at_all(self):
        values = template_values(profile("bimxbert"), for_firm(profile("bimxbert")))
        script = render_template(for_firm(profile("bimxbert")), "tool.js", values)
        kinds = json.loads(re.sub(r"(\w+):", r'"\1":', re.search(r"var KINDS = (\{.*?\});", script, re.S).group(1)))
        self.assertEqual(kinds, {"FloorPlan": "Floor plan", "CeilingPlan": "Ceiling plan", "Elevation": "Elevation", "Section": "Section", "ThreeD": "3D view", "Detail": "Detail",
                                 "DraftingView": "Drafting view", "AreaPlan": "Area plan", "EngineeringPlan": "Structural plan", "Legend": "Legend"})
        self.run_page(r'''
await flush(); await serve("init_data");
const message = waiting("plan"), reply = await python(message);
reply.result.templates[0].kind = "Walkthrough";
await answer(message, reply.result);
assert.equal(kindOf(names()[0]), "no views");
''')

    def test_search_check_all_and_the_count(self):
        self.run_page(r'''
await open();
assert.equal($("count").textContent, "0 checked"); assert.equal($("btn-all").textContent, "Check all");
await checkAll();
assert.deepEqual(checked(), ["Ceiling Plan", "Elevation", "Finish Plan"], "not the one that leaves filters to its views");
assert.equal($("count").textContent, "3 checked"); assert.equal($("btn-all").textContent, "Uncheck all");
assert.equal(asked().templates.length, 3);
assert.equal(said("3 checked."), 1);
type("search", "ceiling");
assert.deepEqual(names(), ["Ceiling Plan"]); assert.equal($("count").textContent, "3 checked, 2 not shown");
await wait(500); assert.equal(spoken[spoken.length - 1], "1 view template shown.");
tap($("btn-all")); await serve();
assert.equal($("count").textContent, "2 checked, 2 not shown"); assert.equal($("btn-all").textContent, "Check all");
tap($("btn-all")); await serve();
assert.equal($("count").textContent, "3 checked, 2 not shown", "only what the search shows");
type("search", "floor plan");
assert.deepEqual(names(), ["Finish Plan", "Working"], "the kind is searched, too");
type("search", "zz");
assert.deepEqual(names(), []); assert.ok(shown("no-found")); assert.ok(locked($("btn-all")));
type("search", "working");
assert.ok(locked($("btn-all")), "nothing here that Check all would check");
tap(box("Working")); await serve();
assert.ok(checked().includes("Working") && locked($("btn-all")));
assert.equal(asked().templates.length, 4, "by hand it can be checked");
''')

    def test_eighty_of_them(self):
        self.run_page(r'''
await open();
assert.equal(names().length, 84);
await checkAll();
assert.equal($("count").textContent, "74 checked"); assert.equal(label(), "Set 74 view templates");
type("search", "section");
assert.equal(names().length, 16);
''', query="many")

    def test_a_row_keeps_the_keyboard_when_the_list_changes(self):
        self.run_page(r'''
await open();
tap(box("Finish Plan")); await serve();
assert.equal(document.activeElement, box("Finish Plan"));
assert.equal(label(), "Set 1 view template");
// Somebody takes the filter out of one meanwhile: the list is made again, and the keyboard stays on the same row.
const before = box("Finish Plan");
await control("one_user_of_the_filter");
tap($("levels")); moveFocus(before); await serve();
assert.notStrictEqual(box("Finish Plan"), before);
assert.equal(document.activeElement, box("Finish Plan"));
assert.ok(box("Finish Plan").checked);
''', query="there")

    def test_without_any(self):
        self.run_page(r'''
await open();
assert.equal(words("no-templates"), "This project has no view templates that can have filters.");
assert.ok(!shown("template-tools")); assert.ok(locked(run()));
''', query="none")


@unittest.skipUnless(NODE, "Node required")
class FilterTests(NodeCase):
    def test_it_is_under_more_and_the_usual_name_is_the_placeholder(self):
        self.run_page(r'''
await open();
assert.ok(!shown("more-panel")); assert.equal($("more").getAttribute("aria-expanded"), "false");
tap($("more"));
assert.ok(shown("more-panel")); assert.equal($("more").getAttribute("aria-expanded"), "true");
assert.equal($("filter").getAttribute("placeholder"), "BIMxBert - Hide Other Grids & Levels");
tap($("levels")); await serve();
assert.equal($("filter").getAttribute("placeholder"), "BIMxBert - Hide Other Grids");
type("filter", "Mine"); await wait(150);
assert.equal(asked().filter, "Mine"); await serve();
assert.equal($("filter").getAttribute("placeholder"), "BIMxBert - Hide Other Grids");
tap($("more")); assert.ok(!shown("more-panel"));
''')

    def test_one_that_other_views_have_is_said_when_more_is_folded(self):
        self.run_page(r'''
await open();
const THERE = "Ceiling Plan and Finish Plan share this view filter, so they will hide the same grids and levels.";
assert.ok(!shown("more-panel")); assert.equal(words("filter-there"), THERE); assert.equal(said(THERE), 1);
await control("one_user_of_the_filter");
tap($("more")); type("filter", "Mine"); await wait(150); await serve();
assert.equal(words("filter-there"), "", "there is none of that name");
type("filter", ""); await wait(150); await serve();
assert.equal(words("filter-there"), "Finish Plan has this view filter, so it will hide the same grids and levels.");
await control("no_user_of_the_filter");
tap(box("Finish Plan")); await serve();
assert.equal(words("filter-there"), "", "nothing else is changed by one that nothing has");
''', query="there")


@unittest.skipUnless(NODE, "Node required")
class PressTests(NodeCase):
    def test_locked_with_the_reason_and_nothing_else_presses(self):
        self.run_page(r'''
await open();
tap(run()); assert.equal(sent("execute").length, 0); assert.equal(spoken[spoken.length - 1], NO_TEMPLATES);
tap($("grids")); tap($("levels")); await settle();
assert.equal(line(), "Choose grids, levels or both.");
tap($("grids")); tap($("levels")); await settle();
await checkAll();
assert.ok(!locked(run()));
// Enter in a field doesn't press the button.
for (const id of ["search", "new-name", "filter"]) { moveFocus($(id)); assert.ok(press("Enter").defaultPrevented, id); }
assert.equal(sent("execute").length, 0);
// A held Enter on the button presses nothing more, and a double click presses once.
moveFocus(run()); press("Enter", {repeat: true}); assert.equal(sent("execute").length, 0);
dispatch(run(), "click", {detail: 2}); assert.equal(sent("execute").length, 0);
''')

    def test_a_press_while_revit_looks_again_waits_for_the_answer(self):
        self.run_page(r'''
await open();
await checkAll();
type("filter", "Mine");
tap(run()); assert.equal(sent("execute").length, 0); assert.equal(spoken[spoken.length - 1], WAIT);
await wait(150);
tap(run()); assert.equal(sent("execute").length, 0);
await serve();
tap(run()); assert.equal(sent("execute").length, 1);
assert.equal(last("execute").kwargs.choices.filter, "Mine");
''')

    def test_answers_that_come_late_are_dropped(self):
        self.run_page(r'''
await open();
tap(box("Finish Plan"));
tap($("levels"));
assert.equal(open_calls().length, 2);
await serve();                              // for both kinds: too late
assert.equal(line(), NO_TEMPLATES);
await serve();
assert.equal(line(), "Hides linked models' grids in 2 views (1 view template). Also hides 1 grid of ours. ARCH's 7 grids still show.");
''')

    def test_done_without_anything_to_say_closes_the_window(self):
        self.run_page(r'''
await open();
await checkAll();
tap(run());
assert.equal(label(), "Setting them…"); assert.ok($("main-body").inert); assert.ok(locked($("btn-close"))); assert.ok(locked(run()));
tap($("btn-close")); windowEvent(NS + ":escape"); windowEvent(NS + ":close-request"); assert.equal(sent("close_window").length, 0);
await wait(400); assert.equal(spoken[spoken.length - 1], "Setting the view templates.");
assert.deepEqual(last("execute").kwargs.choices, asked());
await serve("execute");
assert.equal(sent("close_window").length, 1);
''')

    def test_what_couldnt_be_done_stays_in_sight(self):
        self.run_page(r'''
await open();
await checkAll();
tap(run()); await serve("execute");
assert.equal(sent("close_window").length, 0);
assert.equal($("result-title").textContent, "2 view templates set.");
assert.ok(shown("result")); assert.ok(!shown("form"));
assert.deepEqual($("failed").children.map(li => li.textContent), ["Elevation: jdoe is editing it."]);
assert.ok(shown("failed-part")); assert.ok(!shown("notes-part"));
assert.ok(!shown("btn-run")); assert.equal($("btn-close").textContent, "Close"); assert.ok(!locked($("btn-close")));
assert.equal(document.activeElement.id, "result-title");
assert.equal(said("jdoe is editing it."), 1);
tap($("btn-close")); assert.equal(sent("close_window").length, 1);
''', query="held")

    def test_notes_stay_in_sight_too(self):
        self.run_page(r'''
await open();
tap(box("Working")); await serve();
tap(run()); await serve("execute");
assert.equal(sent("close_window").length, 0);
assert.deepEqual($("notes").children.map(li => li.textContent), ["Working doesn't control filters, so its views won't change."]);
assert.ok(shown("notes-part")); assert.ok(!shown("failed-part"));
windowEvent(NS + ":escape"); assert.equal(sent("close_window").length, 1);
''')

    def test_something_else_in_revit_shows_the_new_plan(self):
        self.run_page(r'''
await open();
await checkAll();
tap($("move")); await serve();
await control("add_grid");
tap(run()); await serve("execute");
assert.equal(news(), MOVED); assert.equal(said(MOVED), 1);
assert.equal(run().getAttribute("aria-describedby"), "news line");
assert.ok(!$("main-body").inert);
await serve("init_data");
assert.deepEqual(menu()[1], "Shared Levels and Grids: 5 grids, 2 levels");
assert.deepEqual(menu()[2], "Shell: 2 grids", "the grid that came is on the active workset");
await serve();
assert.equal(news(), MOVED);
tap(run()); await serve("execute");
assert.equal(sent("close_window").length, 1);
''')

    def test_why_nothing_was_changed(self):
        self.run_page(r'''
await open();
await checkAll();
await control("hold_filter");
tap(run()); await serve("execute");
assert.equal(news(), "The view filter BIMxBert - Hide Other Grids & Levels can't be changed now. jdoe is editing it.");
assert.equal(label(), "Set 3 view templates"); assert.ok(!locked(run())); assert.ok(!$("main-body").inert);
assert.deepEqual(checked(), ["Ceiling Plan", "Elevation", "Finish Plan"]); assert.equal(open_calls().length, 0);
tap($("levels")); assert.equal(news(), "", "what was said of the last press no longer holds");
''', query="there")


@unittest.skipUnless(NODE, "Node required")
class FailureTests(NodeCase):
    def test_a_project_that_cant_be_read_can_be_tried_again(self):
        self.run_page(r'''
await flush();
await answer(waiting("init_data"), null, "Revit is busy");
assert.equal(news(), "Revit is busy."); assert.equal(label(), "Try again"); assert.ok(!locked(run()));
assert.equal(document.activeElement.id, "btn-run"); assert.equal(said("Revit is busy."), 1);
assert.equal(last("client_error").kwargs.message, "init_data failed: Revit is busy");
tap(run()); await serve("init_data"); await serve();
assert.equal(news(), ""); assert.equal($("workset").value, "w:Shared Levels and Grids");
''')

    def test_a_plan_that_fails_can_be_asked_again(self):
        self.run_page(r'''
await open();
await checkAll();
tap($("levels")); await answer(waiting("plan"), null, "Revit is busy");
assert.equal(news(), "Revit is busy."); assert.equal(label(), "Try again");
tap(run()); assert.equal(sent("execute").length, 0); await serve();
assert.equal(news(), ""); assert.equal(label(), "Set 3 view templates");
''')

    def test_a_run_that_fails_can_be_tried_again(self):
        self.run_page(r'''
await open();
await checkAll();
tap(run()); await answer(waiting("execute"), null, "Revit is busy");
assert.equal(news(), "Revit is busy."); assert.equal(label(), "Try again"); assert.ok(!$("main-body").inert);
tap(run()); await serve("execute");
assert.equal(sent("close_window").length, 1);
''')

    def test_a_closed_project_is_said(self):
        self.run_page(r'''
await open();
await control("close_project");
tap($("levels")); await serve();
assert.match(news(), /is closed/);
''')

    def test_a_window_that_doesnt_close_says_so(self):
        self.run_page(r'''
await open();
tap($("btn-close")); await answer(waiting("close_window"), null, "no");
assert.equal(news(), "This window didn't close. Use the X in its corner.");
''')

    def test_a_broken_page_leaves_only_cancel(self):
        self.run_page(r'''
await open();
windowEvent("error", {message: "boom"});
assert.ok($("main-body").inert); assert.ok(locked(run()));
assert.match(line(), /stopped working/);
tap($("btn-close")); assert.equal(sent("close_window").length, 1);
''')

    def test_outside_revit(self):
        self.run_page(r'''
await flush();
assert.equal(line(), "This window needs Revit. Run the tool from its button.");
assert.ok(locked(run()));
''', hosted=False)


@unittest.skipUnless(NODE, "Node required")
class KeyTests(NodeCase):
    def test_escape_clears_the_search_first_and_then_closes(self):
        self.run_page(r'''
await open();
type("search", "ceil");
windowEvent(NS + ":escape"); assert.equal($("search").value, ""); assert.equal(names().length, 4);
assert.equal(sent("close_window").length, 0);
windowEvent(NS + ":escape"); assert.equal(sent("close_window").length, 1);
''')

    def test_the_close_box_and_cancel_close(self):
        self.run_page(r'''
await open();
windowEvent(NS + ":close-request"); assert.equal(sent("close_window").length, 1);
tap($("btn-close")); assert.equal(sent("close_window").length, 2);
''')


if __name__ == "__main__":
    unittest.main()
