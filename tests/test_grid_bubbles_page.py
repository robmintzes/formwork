"""Grid Bubbles' page: the generated HTML and scripts over a stand-in document, talking to the web kit's own bridge and
canvas navigation. The page runs in Node, and what it asks Python is answered while it runs by the tool's real Python on
the stand-in Revit, so a change on either side of the contract shows here. The look is reviewed in a browser."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

from formwork_engine.adapters.grid_bubbles import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from tests.support import revit_curves, revit_grids
from tests.support.grid_bubbles import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_segment_slicer_page import BROWSER
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "grid-drawing.css", "grid-drawing.js", "tool.js")
SCRIPTS = ("grid-drawing.js", "tool.js")
NODE = shutil.which("node")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- what somebody does in Revit meanwhile
def _views(host):
    return {element.Name: element for element in host.doc.all() if isinstance(element, revit_grids.View)}


def _changed(host):
    host.window.scans = {}              # as Revit's DocumentChanged does


def delete_view(host, name):
    host.doc.elements.pop(_views(host)[name].Id.Value)
    _changed(host)


def turn_view(host, name, degrees):
    """Turns a view a little, so that its wing has another name."""
    import math
    view, turn = _views(host)[name], math.radians(degrees)
    view.RightDirection = revit_curves.XYZ(math.cos(turn), math.sin(turn))
    view.UpDirection = revit_curves.XYZ(-math.sin(turn), math.cos(turn))
    _changed(host)


def move_grid(host, number, top):
    view = host.doc.ActiveView
    host.grids[number].set_line(view, 20, -8, 20, top)
    _changed(host)


def hide_bubbles(host, name, *numbers):
    """In one view, of these grids and of no others."""
    view = next(element for element in host.doc.all() if element.Name == name)
    for index, grid in enumerate(host.grids[:3]):
        grid._set(view, bubbles=(False, index not in numbers))
    _changed(host)


def away(host, yes):
    revit = sys.modules["bubbles_script"].revit
    if yes:
        host.was = revit.doc
        revit.doc = None
    else:
        revit.doc = host.was


CONTROLS = {"delete_view": delete_view, "turn_view": turn_view, "move_grid": move_grid, "away": away, "hide_bubbles": hide_bubbles}


# ---------------------------------------------------------------- the page in Node, Python beside it
HELPERS = r'''
const $ = id => document.getElementById(id);
const flush = async () => { for (let i = 0; i < 4; i++) await new Promise(resolve => setImmediate(resolve)); };
const sent = method => posted.filter(m => m.method === method);
const last = method => { const all = sent(method); assert.ok(all.length, "no " + method); return all[all.length - 1]; };
const clone = value => JSON.parse(JSON.stringify(value));
const waiting = method => {
  const found = sent(method).find(m => !m.answered);
  assert.ok(found, "nothing waits on " + method);
  return found;
};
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
const python = async message => ask({id: message.id, method: message.method, args: message.args, kwargs: message.kwargs});
const control = (name, ...args) => ask({control: name, args});
let model = null;                   // the last model the page was given
// Answers the oldest message that waits with what Python really says.
async function serve(method = "preview") {
  const message = waiting(method), reply = await python(message);
  if (method === "preview" && reply.ok) model = reply.result;
  await answer(message, reply.result, reply.ok ? null : reply.error);
  return reply;
}
async function wait(ms) { tick(ms); await flush(); }

function tap(el) {
  assert.ok(el, "nothing to tap");
  if (el.disabled) return;
  keyboard = false;
  dispatch(el, "pointerdown");
  moveFocus(el);
  const box = el.tagName === "input" && el.type === "checkbox", radio = el.tagName === "input" && el.type === "radio";
  if (!box && !radio) return dispatch(el, "click");
  const changes = box || !el.checked;
  el.checked = box ? !el.checked : true;
  dispatch(el, "click");
  if (changes) dispatch(el, "change");
}
function choose(el, value) { moveFocus(el); el.value = value; dispatch(el, "change"); }
function type(el, value) { moveFocus(el); el.value = value; dispatch(el, "input"); }
const act = async (el) => { tap(el); await serve(); };

const spoken = [];
const announce = window[NS + "ui"].announce;
window[NS + "ui"].announce = words => { spoken.push(words); announce(words); };
const reported = () => sent("client_error").map(m => m.kwargs.message);

const run = () => $("btn-apply"), label = () => $("apply-label").textContent, note = () => $("action-note").textContent;
const state = () => $("tool-state").textContent;
const locked = el => el.getAttribute("aria-disabled") === "true";
const problem = () => $("action-note").classList.contains("problem");
const shown = id => !$(id).hidden;
const asked = () => clone(last("preview").kwargs);
const settings = () => asked().settings;
const scope = () => ["active", "sheet", "picked"].filter(name => $("scope-" + name).checked).join();
const board = () => $("canvas-wrap");
const svg = () => board().querySelector("svg");
const heads = () => svg().querySelectorAll("g.gb-head").filter(node => !node.closest("[aria-hidden]") || node.parentNode.getAttribute("aria-hidden"));
const headOf = (grid, end) => svg().querySelectorAll("g.gb-head").find(n => n.getAttribute("data-grid") === grid && n.getAttribute("data-end") === String(end));
const ghosts = () => svg().querySelectorAll("g.gb-ghost").filter(n => n.getAttribute("display") !== "none" && n.children.length);
const lineOf = band => svg().querySelector('[data-band="' + band + '"]');
const lines = () => svg().querySelectorAll("g.gb-line").map(n => n.getAttribute("data-band"));
const where = node => node.getAttribute("transform").match(/translate\((\S+) (\S+)\)/).slice(1).map(Number);
function camera() {
  const m = svg().children[0].getAttribute("transform").match(/matrix\((\S+) 0 0 (\S+) (\S+) (\S+)\)/);
  assert.ok(m, "no transform");
  assert.ok(Math.abs(Number(m[1]) + Number(m[2])) < 1e-9, "one scale both ways, y up");
  return {scale: Number(m[1]), tx: Number(m[3]), ty: Number(m[4])};
}
// The drawing's origin is worked out from its own grids, so a point of the project is found by one head.
function screenOf(p) {
  const d = model.drawing, all = d.grids.flatMap(g => g.pieces.flat());
  const mid = i => Math.round((Math.min(...all.map(q => q[i])) + Math.max(...all.map(q => q[i]))) / 2);
  const c = camera();
  return [(p[0] - mid(0)) * c.scale + c.tx, -(p[1] - mid(1)) * c.scale + c.ty];
}
const near = (a, b, within, message) => assert.ok(Math.hypot(a[0] - b[0], a[1] - b[1]) <= (within || 0.01), (message || "") + ": " + a + " != " + b);
const gridNamed = name => model.drawing.grids.find(g => g.name === name);
const key = (el, name, more) => { moveFocus(el); keyboard = true;
  return dispatch(el, "keydown", Object.assign({key: name, shiftKey: false, ctrlKey: false, altKey: false, metaKey: false}, more)); };
function windowEvent(type, props) {
  const event = Object.assign({type, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; },
    stopPropagation() {}, stopImmediatePropagation() { this.stopped = true; }}, props);
  window.dispatchEvent(event);
  return event;
}
function pointer(el, type, at, more) { return dispatch(el, type, Object.assign({clientX: at[0], clientY: at[1], button: 0, pointerId: 1, detail: 1, altKey: false}, more)); }
const move = (at, more) => windowEvent("pointermove", Object.assign({clientX: at[0], clientY: at[1], pointerId: 1, altKey: false}, more));
const release = at => windowEvent("pointerup", {clientX: at[0], clientY: at[1], pointerId: 1});
const hover = at => pointer(board(), "mousemove", at);
const click2 = at => { pointer(board(), "mousedown", at); pointer(board(), "mouseup", at); };
const hoverNote = () => { const node = board().querySelector(".gb-note"); return node.classList.contains("visible") ? node.textContent : ""; };
const catchWords = () => { const node = board().querySelector(".gb-catch"); return node.hidden ? "" : node.textContent; };
// Motion off, so that what is drawn is where it is going. The test of motion turns it on again.
const open = async () => { window.ToolMotion.toggle(); await flush(); await serve("init_data"); await serve(); };
'''


class NodeCase(unittest.TestCase):
    def run_page(self, body, query="", name="bimxbert", before=""):
        files = rendered(name)
        kit = assets(name)
        code = "\n".join((
            STAND_IN,
            "const NS = " + json.dumps(name) + ";",
            "const BODY = " + json.dumps(body_of(files["tool.html"])) + ";",
            DOM,
            BROWSER,
            before, kit["bridge.js"], kit["tool-ui.js"], kit["motion.js"], kit["canvas-nav.js"], *(files[script] for script in SCRIPTS),
            HELPERS,
            "(async () => {", body, "})().then(() => process.exit(0), error => { console.error(error); process.exit(1); });",
        ))
        host = PreviewHost(profile(name), query)
        try:
            with tempfile.TemporaryDirectory(prefix="gb-page-") as folder:
                script = Path(folder, "page.js")
                script.write_text(code, encoding="utf-8")
                errors = Path(folder, "errors.txt")
                said = []
                with errors.open("w", encoding="utf-8") as log:
                    process = subprocess.Popen([NODE, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                               encoding="utf-8")
                    stop = threading.Timer(90, process.kill)
                    stop.start()
                    try:
                        for line in process.stdout:
                            if not line.startswith("\x01"):
                                said.append(line)
                                continue
                            sent = json.loads(line[1:])
                            if "control" in sent:
                                CONTROLS[sent["control"]](host, *sent["args"])
                                reply = {"ok": True}
                            else:
                                reply = host.message(json.dumps(sent))[-1]
                            process.stdin.write(json.dumps(reply) + "\n")
                            process.stdin.flush()
                        process.wait()
                    finally:
                        stop.cancel()
                        process.kill()
                        process.stdin.close()
                        process.stdout.close()
                        process.wait()
                self.assertEqual(process.returncode, 0, "".join(said) + errors.read_text(encoding="utf-8")[-3000:])
        finally:
            host.close()


class RenderTests(unittest.TestCase):
    def test_words_say_head_and_snap_and_nothing_under_the_drawing_repeats_the_foot(self):
        page = rendered()["tool.html"]
        self.assertNotIn("ws-stats", page)
        self.assertIn("Alt: no snapping", page)
        self.assertIn("Esc: put a line back.", page)
        self.assertEqual(page.count('class="ws-step__index" aria-hidden="true"'), 3)
        self.assertRegex(rendered()["tool.css"], r"#main-body\[inert\]\s*\{[^}]*opacity")
        guide = render_template(TOOL, "doc.md", template_values(profile("bimxbert"), TOOL))
        self.assertIn("snaps to heads and to the edge of the crop", guide)
        self.assertIn("Curved grid R", guide)
        self.assertNotRegex(guide, r"(?i)\bcatch|upper and its lower ends|the other end of the grid")

    def test_the_page_is_neutral_mit_and_offline_for_both_profiles(self):
        for name in PROFILES:
            files = rendered(name)
            with self.subTest(profile=name):
                diags = Diagnostics()
                check_outputs([text_file("page/" + file, content, TOOL.surface) for file, content in files.items()], diags)
                self.assertFalse(diags.has_errors, diags.items)
            for file, content in files.items():
                with self.subTest(profile=name, file=file):
                    self.assertNotIn("SPDX", content)
                    self.assertNotRegex(content, r"(?i)rgdt|rockwell|\brg-")
                    self.assertNotRegex(content, r"\{\{")
                    self.assertNotIn("—", content)

    def test_the_policy_allows_the_two_hosts_and_nothing_inline(self):
        for name in PROFILES:
            page = rendered(name)["tool.html"]
            policy = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', page).group(1)
            with self.subTest(profile=name):
                rules = dict(rule.strip().split(" ", 1) for rule in policy.split(";"))
                self.assertEqual(rules["default-src"], "'none'")
                self.assertEqual(rules["connect-src"], "'none'")
                self.assertRegex(rules["script-src"], r"^'self' https://[\w.-]+$")
                self.assertRegex(rules["style-src"], r"^'self' https://[\w.-]+$")
                self.assertNotIn("unsafe", policy)
                self.assertNotRegex(page, r"<style|<script>| style=| on\w+=")
                values = template_values(profile(name), TOOL)
                self.assertLessEqual(set(re.findall(r"https://([\w.-]+)", page)), {values["assets_host"], values["tool_host"]})

    def test_the_page_uses_the_kits_parts(self):
        page = rendered()["tool.html"]
        for part in ('class="ws-header"', 'class="ws-wordmark"', 'class="ws-motion"', 'data-usage="reusable"', "ws-divider", "ws-actions",
                     "ws-segment", "ws-check", "ws-canvas", "ws-caption", "ws-search", "/bridge.js", "/tool-ui.js", "/motion.js",
                     "/canvas-nav.js", "/workspace.css", 'href="grid-drawing.css"', 'src="grid-drawing.js"', 'tabindex="0"'):
            self.assertIn(part, page)
        self.assertLess(page.index('src="grid-drawing.js"'), page.index('src="tool.js"'))

    def test_nothing_is_built_from_markup_or_asked_with_a_native_box(self):
        for script in SCRIPTS:
            self.assertNotRegex(rendered()[script], r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\b(confirm|alert|prompt)\(")

    def test_text_is_never_under_12px_and_colors_come_from_tokens(self):
        for name in PROFILES:
            for file in ("tool.css", "grid-drawing.css"):
                css = rendered(name)[file]
                with self.subTest(profile=name, file=file):
                    self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
                    for size in re.findall(r"font(?:-size)?:[^;{}]*?\b(\d+(?:\.\d+)?)px", css):
                        self.assertGreaterEqual(float(size), 12, size)
                    self.assertIn("forced-colors", css)
                for selector in re.findall(r"^\.([\w-]+)", css, flags=re.M):
                    self.assertRegex(selector, r"^(gb|ws)(-|$)")
            sizes = re.findall(r"--%s-font-size-[\w-]+: (\d+(?:\.\d+)?)px" % name, assets(name)["tool.css"])
            self.assertGreaterEqual(min(map(float, sizes)), 12)

    def test_a_person_reads_grids_heads_edges_and_wings_and_none_of_the_old_words(self):
        files = rendered()
        said = re.sub(r"<!--.*?-->|<[^>]+>", " ", files["tool.html"], flags=re.S)
        said += " ".join(found for script in SCRIPTS for found in re.findall(r'"([^"\n]*)"', files[script]) if " " in found and "'" + " +" not in found)
        self.assertNotRegex(said, r"(?i)\b(bands?|regions?|datums?|ops?|trace)\b(?![-_])")

    @unittest.skipUnless(NODE, "Node required")
    def test_the_scripts_parse_for_both_profiles(self):
        for name in PROFILES:
            for script in SCRIPTS:
                with self.subTest(profile=name, script=script):
                    result = subprocess.run([NODE, "--check", "-"], input=rendered(name)[script], capture_output=True, text=True,
                                            encoding="utf-8")
                    self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(NODE, "Node required")
class FirstScreenTests(NodeCase):
    def test_the_small_project_opens_on_the_active_view(self):
        self.run_page(r'''
assert.ok(locked(run())); assert.equal(note(), "Reading the grids…"); assert.ok($("main-body").inert);
await flush();
assert.deepEqual(last("init_data").kwargs, {});
await serve("init_data");
const first = asked();
assert.equal(first.views.length, 1); assert.equal(first.shown, first.views[0]);
assert.deepEqual(first.settings, {bubbles: {}, align: [], lines: {}, exceptions: {}}, "nothing is chosen to start with");
assert.equal(state(), "Reading the grids…");
await serve();
assert.ok(!$("main-body").inert);
assert.equal(scope(), "active"); assert.ok(shown("scope-sheet-label"));
assert.equal($("scope-words").textContent, "Changes the active view, Level 1.");
assert.equal($("view-name").textContent, "Level 1"); assert.ok(!shown("view-shown"));
assert.equal(state(), "Nothing to change");
assert.equal(note(), "Nothing is asked for yet. Set bubbles to On or Off, or line up heads.");
assert.ok(locked(run()) && !problem()); assert.equal(label(), "Change views");
assert.match(spoken[spoken.length - 1], /^Preview ready\. Changes the active view, Level 1\. Nothing is asked for yet\./);
assert.equal(spoken.filter(w => w.startsWith("Preview ready")).length, 1);
assert.equal(svg().querySelectorAll("g.gb-head").length, model.drawing.grids.length * 2);
assert.match($("drawing-text").textContent, /^Level 1: 11 grids\.$/);
''')

    def test_a_turned_plan_a_section_a_sheet_and_a_tower(self):
        self.run_page(r'''
await open();
assert.equal($("scope-words").textContent, "Changes the active view, Wing - Enlarged.");
assert.ok(!shown("scope-sheet-label"), "not on a sheet");
assert.equal($("wing-list").children.length, model.wings.length);
''', "turned")
        self.run_page(r'''
await open();
assert.equal($("view-name").textContent, "Section 1");
assert.equal(model.drawing.grids.length, 5, "the grids that cross it stand upright in it");
assert.ok(locked($("edge-left")) && locked($("edge-right")));
assert.equal($("words-left").textContent, "No grids");
assert.ok(!locked($("edge-top")));
tap($("edge-left")); nothingWaits("preview");
''', "section")
        self.run_page(r'''
await flush(); await serve("init_data");
assert.equal(asked().views.length, 2, "the views on the sheet");
await serve();
assert.equal(scope(), "sheet"); assert.ok($("scope-active").disabled);
assert.match($("scope-words").textContent, /^Changes 2 views on A-101 - Floor plans:$/);
assert.deepEqual($("scope-names").children.map(c => c.textContent), ["Level 1", "Level 2"]);
assert.ok(shown("view-shown")); assert.equal($("view-shown").children.length, 2);
''', "sheet")
        self.run_page(r'''
await open();
assert.equal(model.drawing.grids.length, 60);
assert.equal($("view-name").textContent, "Level 01");
assert.equal(scope(), "active"); assert.ok(!shown("scope-sheet-label"));
assert.ok(svg().classList.contains("gb-dense") === false);
''', "tower")

    def test_what_will_not_move_is_told_the_same_way_on_a_refusing_project(self):
        self.run_page(r'''
await open();
assert.equal(note(), "Nothing is asked for yet. Set bubbles to On or Off, or line up heads.");
assert.equal(scope(), "active");
''', "refuses")


@unittest.skipUnless(NODE, "Node required")
class ScopeTests(NodeCase):
    def test_the_views_on_the_sheet_and_the_drawn_view(self):
        self.run_page(r'''
await open();
tap($("scope-sheet")); assert.equal(asked().views.length, 2); await serve();
assert.equal($("view-shown").value, String(asked().shown)); assert.equal($("view-name").hidden, true);
const first = asked().shown;
tap($("btn-next-view")); assert.notEqual(asked().shown, first); await serve();
assert.equal($("view-shown").value, String(asked().shown));
tap($("btn-next-view")); assert.equal(asked().shown, first, "round again"); await serve();
tap($("btn-prev-view")); assert.notEqual(asked().shown, first); await serve();
choose($("view-shown"), String(first)); assert.equal(asked().shown, first); await serve();
assert.match($("drawing-text").textContent, /^Level/);
''')

    def test_picking_searching_and_clearing_among_thirty_views(self):
        self.run_page(r'''
await open();
tap($("scope-picked")); assert.equal(asked().views.length, 1, "the view that was in scope starts the pick"); await serve();
assert.ok(shown("picker")); assert.equal($("view-list").children.length, 30);
assert.equal($("pick-count").textContent, "1 of 30 views picked");
assert.equal($("scope-words").textContent, "Changes the 1 view you picked.");
const rows = () => $("view-list").children.filter(c => !c.hidden).length;
type($("view-search"), "level 1"); assert.equal(rows(), 1, "a number is a whole number: Level 01 alone");
type($("view-search"), "level 21"); assert.equal(rows(), 1);
type($("view-search"), "1"); assert.equal(rows(), 1, "1 is also 01");
type($("view-search"), "level 0"); assert.equal(rows(), 0);
type($("view-search"), "lev 2"); assert.equal($("btn-select-found").textContent, "Select 1 found");
assert.equal($("pick-count").textContent, "1 of 30 views picked · 1 shown");
await wait(600);
const said = spoken.length;
type($("view-search"), "le"); type($("view-search"), "lev");
await wait(499); assert.equal(spoken.length, said, "said once the typing rests");
await wait(2); assert.equal(spoken[spoken.length - 1], "30 found"); assert.equal(spoken.length, said + 1);
for (const box of $("view-list").querySelectorAll("input").slice(1, 12)) tap(box);
await wait(200); assert.equal(asked().views.length, 12); await serve();
type($("view-search"), "floor plan"); assert.equal($("view-list").children.filter(c => !c.hidden).length, 30, "by kind, too");
type($("view-search"), "zebra"); assert.ok(shown("no-views-found"));
type($("view-search"), "");
tap($("chk-selected-only")); assert.equal($("view-list").children.filter(c => !c.hidden).length, 12);
tap($("chk-selected-only"));
tap($("btn-select-found")); assert.equal(asked().views.length, 30); await serve();
assert.ok(locked($("btn-select-found")));
assert.equal($("view-shown").children.length, 30);
const before = sent("preview").length;
tap($("btn-clear-views")); await flush();
assert.equal(sent("preview").length, before, "nothing is asked of Python for no views");
assert.equal(note(), "Choose at least one view."); assert.equal(state(), "No view chosen"); assert.ok(locked(run()));
assert.equal($("scope-words").textContent, "No view is picked yet.");
assert.equal(svg().querySelectorAll("g.gb-head").length, 0);
assert.equal($("view-name").textContent, "No view chosen");
''', "tower")

    def test_quick_picks_are_sent_once(self):
        self.run_page(r'''
await open();
tap($("scope-picked")); await serve();
const before = sent("preview").length, boxes = $("view-list").querySelectorAll("input");
tap(boxes[1]); tap(boxes[2]); tap(boxes[3]);
assert.equal(sent("preview").length, before);
await wait(200);
assert.equal(sent("preview").length, before + 1); assert.equal(asked().views.length, 4);
tap(run()); nothingWaits("apply");
await serve();
''', "tower")


@unittest.skipUnless(NODE, "Node required")
class BubbleTests(NodeCase):
    def test_an_edge_goes_round_no_change_on_and_off(self):
        self.run_page(r'''
await open();
const top = $("edge-top");
assert.equal(top.getAttribute("aria-label"), "Top edge bubbles: No change. Press for On.");
await act(top);
assert.deepEqual(settings().bubbles, {top: true}); assert.equal($("words-top").textContent, "On"); assert.equal(top.getAttribute("data-state"), "on");
assert.equal(note(), "Everything is that way already in this view.");
await act(top);
assert.deepEqual(settings().bubbles, {top: false}); assert.equal($("words-top").textContent, "Off");
assert.equal(model.counts.bubbles_hidden, 4);
assert.equal(note(), "Will turn 4 bubbles off in 1 view. One Undo takes it all back."); assert.equal(label(), "Change 1 view"); assert.ok(!locked(run()));
assert.equal(state(), "Nothing changed yet");
await wait(500);
assert.equal(spoken[spoken.length - 1], "Top bubbles: off. Changes the active view, Level 1. Change 1 view. Will turn 4 bubbles off in 1 view. One Undo takes it all back.");
await act(top);
assert.deepEqual(settings().bubbles, {}); assert.equal($("words-top").textContent, "No change");
assert.ok(locked(run()));
''')

    def test_all_at_once_and_the_wings(self):
        self.run_page(r'''
await open();
await act($("btn-all-off"));
const wanted = ["top", "bottom", "left", "right"].concat(model.wings.flatMap(w => [w.upper, w.lower]));
assert.deepEqual(Object.keys(settings().bubbles).sort(), wanted.sort());
assert.ok(Object.values(settings().bubbles).every(v => v === false));
assert.equal($("btn-all-off").getAttribute("aria-pressed"), "true");
await act($("btn-all-on")); assert.ok(Object.values(settings().bubbles).every(v => v === true));
await act($("btn-all-none")); assert.deepEqual(settings().bubbles, {});
const wing = model.wings[0];
const row = $("wing-list").children[0];
assert.match(row.textContent, /30° wing: W1, W2 and W3/);
assert.match(row.title, /grids at 30°/);
const upper = row.querySelectorAll("button")[0];
await act(upper);
assert.deepEqual(settings().bubbles, {[wing.upper]: true});
await act(upper);
assert.deepEqual(settings().bubbles, {[wing.upper]: false}); assert.match(upper.textContent, /Off/);
assert.ok(model.counts.bubbles_hidden > 0);
''')

    def test_a_wing_takes_another_name_and_its_choice_goes_with_it(self):
        self.run_page(r'''
await open();
tap($("scope-picked")); await serve();
const boxes = $("view-list").querySelectorAll("input");
tap(boxes[1]); tap(boxes[0]); await wait(200); await serve();
assert.equal(asked().views.length, 1, "Level 2 alone");
await control("turn_view", "Level 2", 0.6);
tap(boxes[1]); tap(boxes[1]); await wait(200); await serve();
const old = model.wings.find(w => w.upper.startsWith("wing:29"));
assert.ok(old, "Level 2's wing has its own name: " + JSON.stringify(model.wings));
const row = $("wing-list").children[model.wings.indexOf(old)];
await act(row.querySelectorAll("button")[0]);
assert.equal(settings().bubbles[old.upper], true);
tap(boxes[0]); await wait(200); await serve();
const now = model.wings.find(w => w.upper.startsWith("wing:30"));
assert.ok(now, "Level 1 names the wing now");
assert.deepEqual(model.settings.bubbles, {[now.upper]: true});
assert.match($("wing-list").children[model.wings.indexOf(now)].querySelectorAll("button")[0].textContent, /On/);
tap(boxes[0]); await wait(200);
assert.deepEqual(settings().bubbles, {[now.upper]: true}, "the page sends what Python made of it");
await serve();
''')

    def test_exceptions_for_one_grid(self):
        self.run_page(r'''
await open();
assert.equal($("exception-count").textContent, "None");
assert.equal($("grid-list").children.length, 0, "not built while folded");
$("exceptions").open = true; dispatch($("exceptions"), "toggle");
assert.equal($("grid-list").children.length, model.grids.length);
const row = $("grid-list").children[0], selects = row.querySelectorAll("select");
assert.equal(row.querySelector("span").textContent, "Grid 1");
assert.equal(selects[0].getAttribute("aria-label"), "Bubble at the bottom head of grid 1");
assert.equal(selects[0].children[0].textContent, "As its edge");
choose(selects[1], "off"); assert.deepEqual(settings().exceptions, {[model.grids[0].id]: [null, false]}); await serve();
assert.equal($("exception-count").textContent, "1 grid");
assert.equal(note(), "Will turn 1 bubble off in 1 view. One Undo takes it all back.");
assert.equal(selects[1].value, "off");
choose(selects[1], ""); assert.deepEqual(settings().exceptions, {}); await serve();
assert.equal($("exception-count").textContent, "None");
type($("grid-filter"), "w");
assert.equal($("grid-list").children.length, 3);
assert.equal($("grid-list").querySelectorAll("select")[0].children[0].textContent, "As its wing");
type($("grid-filter"), "zz"); assert.ok(shown("no-grids-found"));
''')


@unittest.skipUnless(NODE, "Node required")
class LineTests(NodeCase):
    def test_checking_an_edge_lines_up_its_heads(self):
        self.run_page(r'''
await open();
const status = band => $("line-list").children.find(li => li.querySelector("input").getAttribute("data-line") === band).textContent;
assert.equal($("line-list").children.length, 6, "each edge, and both ends of the straight wing");
assert.equal(status("top"), "Top headsRagged: 1/4 in on the sheet");
assert.equal(status("bottom"), "Bottom headsDead straight");
assert.equal(status("left"), "Left headsRagged: 3/16 in on the sheet");
assert.ok(!lines().length);
tap($("line-list").querySelector('[data-line="top"]')); assert.deepEqual(settings().align, ["top"]); await serve();
assert.equal(status("top"), "Top heads1 head moves, to 2D");
assert.deepEqual(lines(), ["top"]);
assert.equal(note(), "Will move 1 head to 2D in 1 view. One Undo takes it all back.");
assert.equal(lineOf("top").getAttribute("aria-label"), "Top heads line");
assert.equal(lineOf("top").getAttribute("role"), "slider");
assert.equal(lineOf("top").getAttribute("tabindex"), "0");
assert.equal(ghosts().length, 1);
tap($("line-list").querySelector('[data-line="top"]')); assert.deepEqual(settings().align, []); await serve();
assert.ok(!lines().length);
''')

    def test_dragging_moves_the_heads_at_once_and_catches(self):
        self.run_page(r'''
await open();
tap($("line-list").querySelector('[data-line="top"]')); await serve();
const bands = model.drawing.bands.top, line = bands.line;
const three = gridNamed("3"), end = 1;
const head = () => where(headOf(three.id, end));
const start = screenOf([40, line]), scale = camera().scale;
near(head(), start, 0.05, "a head on the line");
const before = sent("preview").length;
const group = lineOf("top").querySelector("path");
pointer(group, "pointerdown", [300, 100]);
assert.equal(document.activeElement, lineOf("top"));
move([300, 101]);
assert.equal(catchWords(), "", "a press is not a drag");
move([300, 100 + 6 * scale]);
near(head(), screenOf([40, line - 6]), 0.05, "it follows at once");
assert.equal(ghosts().length, 4, "all four move off");
assert.equal(sent("preview").length, before, "nothing is sent while dragging");
// Catch at the crop, 6 units above the line.
move([300, 100 - (54 - line) * scale + 4]);
assert.equal(catchWords(), "Crop");
near(head(), screenOf([40, 54]), 0.05);
move([300, 100 - (54 - line) * scale + 4], {altKey: true});
assert.equal(catchWords(), "", "Alt lets it pass");
assert.ok(Math.abs(head()[1] - screenOf([40, 54])[1]) > 1);
move([300, 100 + (line - 46) * scale]);
assert.equal(catchWords(), "Grid 3");
windowEvent("keydown", {key: "Escape"});
assert.equal(catchWords(), ""); near(head(), start, 0.05, "Escape puts it back");
release([300, 100]);
assert.equal(sent("preview").length, before);
pointer(lineOf("top").querySelector("path"), "pointerdown", [300, 100]);
move([300, 100 - (54 - line) * scale]);
release([300, 100 - (54 - line) * scale]);
assert.equal(sent("preview").length, before + 1);
const view = String(model.drawing.view);
assert.deepEqual(settings().lines, {[view]: {top: 54}});
near(head(), screenOf([40, 54]), 0.05, "the drawing keeps it until Python answers");
tap(run()); nothingWaits("apply");
assert.equal(note(), "The preview is updating. Check it, then press the button again.");
await serve();
assert.equal(model.drawing.bands.top.by_hand, true);
assert.match($("hand-list").textContent, /Level 1 · Top headsPut back/);
assert.ok(shown("hand"));
assert.match(lineOf("top").getAttribute("aria-valuetext"), /^Placed by hand/);
assert.ok(lineOf("top").classList.contains("gb-line--hand"));
''')

    def test_escape_in_revit_lets_go_of_the_line_first(self):
        self.run_page(r'''
await open();
tap($("line-list").querySelector('[data-line="top"]')); await serve();
pointer(lineOf("top").querySelector("path"), "pointerdown", [300, 100]); move([300, 40]);
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented, "the line, not the window");
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented, "the line up is not made yet, so it asks");
assert.ok(document.body.querySelector(".ws-dialog"));
''')

    def test_arrows_across_a_line_move_it_by_a_sixteenth(self):
        self.run_page(r'''
await open();
tap($("line-list").querySelector('[data-line="top"]')); await serve();
const view = String(model.drawing.view), line = model.drawing.bands.top.line, scale = model.drawing.scale;
const before = sent("preview").length;
let event = key(lineOf("top"), "ArrowUp");
assert.ok(event.defaultPrevented);
await wait(100); assert.equal(sent("preview").length, before, "arrow keys rest before they are sent");
event = key(lineOf("top"), "ArrowUp");
await wait(200); assert.equal(sent("preview").length, before + 1);
assert.ok(Math.abs(settings().lines[view].top - (line + 2 * scale / 192)) < 1e-9);
await serve();
assert.equal(document.activeElement, lineOf("top"), "focus stays on the line");
key(lineOf("top"), "ArrowDown", {shiftKey: true}); await wait(200);
assert.ok(Math.abs(settings().lines[view].top - (line + 2 * scale / 192 - scale / 48)) < 1e-9);
await serve();
const cam = camera();
key(lineOf("top"), "ArrowLeft"); await flush();
assert.notEqual(camera().tx, cam.tx, "arrows along the line pan");
const sofar = sent("preview").length; await wait(300); assert.equal(sent("preview").length, sofar);
key(lineOf("top"), "Home");
assert.deepEqual(settings().lines, {}); await serve();
assert.ok(!shown("hand"));
assert.match(lineOf("top").getAttribute("aria-valuetext"), /^Automatic/);
''')

    def test_a_double_click_and_the_put_back_button_return_it_to_automatic(self):
        self.run_page(r'''
await open();
tap($("line-list").querySelector('[data-line="top"]')); await serve();
key(lineOf("top"), "ArrowUp"); await wait(200); await serve();
dispatch(lineOf("top").querySelector("path"), "dblclick", {button: 0});
assert.deepEqual(settings().lines, {}); await serve();
key(lineOf("top"), "ArrowUp"); await wait(200); await serve();
tap($("hand-list").querySelector("button"));
assert.deepEqual(settings().lines, {}); await serve();
assert.ok(!shown("hand"));
''')

    def test_a_line_placed_far_out_is_framed_so_that_it_can_be_reached(self):
        self.run_page(r'''
await open();
tap($("line-list").querySelector('[data-line="top"]')); await serve();
pointer(lineOf("top").querySelector("path"), "pointerdown", [300, 100]);
move([300, -600]); release([300, -600]); await serve();
const handle = lineOf("top").querySelector("rect");
const y = Number(handle.getAttribute("y")) + 5, x = Number(handle.getAttribute("x")) + 5;
assert.ok(y >= 0 && y <= 500 && x >= 0 && x <= 800, "on the canvas: " + x + "," + y);
''')

    def test_the_caption_names_every_key(self):
        page = rendered()["tool.html"]
        caption = re.search(r'id="canvas-keys">(.*?)</span>', page).group(1)
        for word in ("middle-drag", "arrows", "wheel", "+ and -", "F.", "[ and ]", "drag", "Tab", "Shift", "Home", "double-click", "Alt", "Esc"):
            self.assertIn(word, caption)


@unittest.skipUnless(NODE, "Node required")
class DrawingTests(NodeCase):
    CHECK = r'''
function checkEnds() {
  const d = model.drawing, scale = camera().scale;
  d.grids.forEach(grid => grid.ends.forEach((end, index) => {
    const node = headOf(grid.id, index), who = grid.name + " end " + index;
    const has = c => node.querySelectorAll(c).length;
    assert.equal(has(".gb-ring"), end.will_have ? 1 : 0, who + " ring");
    assert.equal(has(".gb-cap"), end.will_have ? 0 : 1, who + " cap");
    assert.equal(has(".gb-flip"), end.will_have && !end.bubble ? 1 : 0, who + " turns on");
    assert.equal(has(".gb-gone"), !end.will_have && end.bubble ? 1 : 0, who + " turns off");
    assert.equal(has(".gb-stay"), end.why_not.length || (!grid.linear && d.bands[end.band] && model.settings.align.indexOf(end.band) >= 0) ? 1 : 0, who + " stays");
    near(where(node), screenOf(end.to || end.at), 0.05, who + " position");
    const ghost = svg().querySelectorAll("g.gb-ghost")[d.grids.indexOf(grid) * 2 + index];
    assert.equal(ghost.getAttribute("display") !== "none", !!end.to, who + " ghost");
  }));
}
'''

    def test_every_end_looks_as_the_model_says(self):
        self.run_page(self.CHECK + r'''
await open();
checkEnds();
await act($("btn-all-off")); checkEnds();
await act($("btn-all-on")); checkEnds();
for (const band of ["top", "left", "right", "bottom"]) { tap($("line-list").querySelector('[data-line="' + band + '"]')); await serve(); checkEnds(); }
assert.ok(ghosts().length >= 2);
assert.ok(svg().querySelectorAll("text.gb-2d").length, "2D where a head goes to 2D");
''')

    def test_a_line_past_the_other_end_marks_the_heads_and_says_why(self):
        self.run_page(self.CHECK + r'''
await open();
tap($("line-list").querySelector('[data-line="top"]')); await serve();
const scale = camera().scale, line = model.drawing.bands.top.line;
pointer(lineOf("top").querySelector("path"), "pointerdown", [300, 100]);
move([300, 100 + (line + 10) * scale]); release([300, 0]); await serve();
checkEnds();
const stuck = model.drawing.grids.filter(g => g.ends[1].why_not.length);
assert.ok(stuck.length, "a head that would cross its other head stays");
assert.match(stuck[0].ends[1].why_not[0], /cross its other head/);
assert.match(note(), /Point at a head, or press \[ and \], to see why\.$/);
assert.match(note(), /has a reason to stay/);
assert.ok(locked(run()));
const spot = where(headOf(stuck[0].id, 1));
hover(spot);
assert.match(hoverNote(), new RegExp("^Grid " + stuck[0].name + ", top head"));
assert.match(hoverNote(), /Stays: the line would cross its other head\./);
''')

    def test_notes_say_now_and_then_by_pointer_and_by_key(self):
        self.run_page(r'''
await open();
tap($("line-list").querySelector('[data-line="top"]')); await serve();
await act($("edge-bottom"));
await act($("edge-bottom"));
const three = gridNamed("3");
hover(where(headOf(three.id, 1)));
assert.equal(hoverNote(), "Grid 3, top head\nNow: bubble on, 3D\nThen: head moved 1/4 in on the sheet, goes to 2D");
hover([2, 2]); assert.equal(hoverNote(), "");
click2(where(headOf(three.id, 0)));
assert.equal(hoverNote(), "Grid 3, bottom head\nNow: bubble off, 3D\nThen: the same");
key(board(), "Escape"); assert.equal(hoverNote(), "");
const before = spoken.length;
key(board(), "]"); assert.match(hoverNote(), /^Grid 3, top head/, "the one head that changes or stays");
key(board(), "]"); assert.match(hoverNote(), /^Grid 3, top head/);
key(board(), "["); assert.match(hoverNote(), /^Grid 3, top head/);
assert.equal(spoken.length, before + 3); assert.ok(spoken[spoken.length - 1].startsWith("Grid 3, top head, Now:"));
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented);
assert.equal(hoverNote(), "");
''')

    def test_layers_hide_without_changing_the_planned_heads(self):
        self.run_page(r'''
await open();
tap($("line-list").querySelector('[data-line="top"]')); await serve();
const three = gridNamed("3"), at = where(headOf(three.id, 1));
assert.equal(ghosts().length, 1);
tap($("layer-moves")); assert.equal(ghosts().length, 0); near(where(headOf(three.id, 1)), at);
assert.equal(svg().querySelectorAll("text.gb-2d").length, 0);
const rings = () => svg().querySelectorAll("g.gb-head circle.gb-ring").length;
tap($("layer-bubbles")); assert.equal(rings(), 0);
tap($("layer-bubbles")); tap($("layer-moves"));
assert.ok(rings());
const crops = () => svg().querySelector("g.gb-crops");
assert.equal(crops().children.length, 2, "the crop and the annotation crop");
tap($("layer-crop")); assert.equal(crops().getAttribute("display"), "none");
''')

    def test_heads_travel_with_motion_on_and_jump_with_it_off(self):
        self.run_page(r'''
await open();
window.ToolMotion.toggle(); assert.ok(window.ToolMotion.allowed());
const three = () => gridNamed("3");
tap($("line-list").querySelector('[data-line="top"]')); await serve();
const goal = screenOf(three().ends[1].to), from = where(headOf(three().id, 1));
assert.ok(Math.hypot(goal[0] - from[0], goal[1] - from[1]) > 1, "it has not arrived yet");
await wait(100);
const mid = where(headOf(three().id, 1));
assert.ok(Math.hypot(mid[0] - goal[0], mid[1] - goal[1]) < Math.hypot(from[0] - goal[0], from[1] - goal[1]));
await wait(400);
near(where(headOf(three().id, 1)), screenOf(three().ends[1].to), 0.05);
window.ToolMotion.toggle(); assert.ok(!window.ToolMotion.allowed());
tap($("line-list").querySelector('[data-line="top"]')); await serve();
near(where(headOf(three().id, 1)), screenOf(three().ends[1].at), 0.05, "at once");
''')


@unittest.skipUnless(NODE, "Node required")
class TravelTests(NodeCase):
    def test_a_late_answer_never_replaces_a_newer_one(self):
        self.run_page(r'''
await open();
tap($("edge-top"));
const first = waiting("preview"), old = await python(first);
tap($("edge-top"));
const second = sent("preview").filter(m => !m.answered)[1];
assert.deepEqual(second.kwargs.settings.bubbles, {top: false});
const fresh = await python(second);
await answer(second, fresh.result);
assert.equal(note(), "Will turn 4 bubbles off in 1 view. One Undo takes it all back.");
await answer(first, old.result);
assert.equal(note(), "Will turn 4 bubbles off in 1 view. One Undo takes it all back.");
assert.equal($("words-top").textContent, "Off");
''')

    def test_a_slow_preview_says_so_and_keeps_the_drawing(self):
        self.run_page(r'''
await open();
const drawn = svg().querySelectorAll("g.gb-head").length;
tap($("edge-top"));
await wait(399); assert.notEqual(state(), "Updating the preview…");
await wait(2); assert.equal(state(), "Updating the preview…");
assert.equal(svg().querySelectorAll("g.gb-head").length, drawn);
await serve();
assert.notEqual(state(), "Updating the preview…");
''')

    def test_the_button_says_why_it_is_unavailable(self):
        self.run_page(r'''
await open();
assert.equal(note(), "Nothing is asked for yet. Set bubbles to On or Off, or line up heads.");
tap(run()); nothingWaits("apply"); assert.equal(spoken[spoken.length - 1], note());
await act($("edge-top"));
assert.equal(note(), "Everything is that way already in this view.");
tap(run()); nothingWaits("apply");
tap($("scope-picked")); await serve();
tap($("view-list").querySelector("input")); await wait(200);
assert.equal(note(), "Choose at least one view."); assert.ok(locked(run()));
tap(run()); nothingWaits("apply"); nothingWaits("preview");
''')

    def test_a_first_read_that_fails_can_be_tried_again(self):
        self.run_page(r'''
await flush();
await answer(waiting("init_data"), null, "Revit is busy.");
assert.equal(note(), "The grids could not be read: Revit is busy. Press Try again.");
assert.ok(problem()); assert.equal(label(), "Try again"); assert.ok(!locked(run()));
assert.equal(state(), "Grids not read");
assert.ok(reported().some(m => m.includes("init_data failed")));
tap(run()); await serve("init_data"); await serve();
assert.equal(label(), "Change views"); assert.ok(!problem());
''')

    def test_a_preview_that_fails_keeps_the_drawing_and_offers_try_again(self):
        self.run_page(r'''
await open();
const drawn = svg().querySelectorAll("g.gb-head").length;
await control("away", true);
tap($("edge-top")); await serve();
assert.equal(label(), "Try again"); assert.ok(problem() && !locked(run()));
assert.match(note(), /^The preview could not be made: Another project is active in Revit\./);
assert.match($("preview-problem").textContent, /^The preview is not current: /);
assert.equal(svg().querySelectorAll("g.gb-head").length, drawn);
assert.equal(spoken[spoken.length - 1], note());
await control("away", false);
tap(run()); assert.equal(sent("apply").length, 0); await serve();
assert.equal(label(), "Change views"); assert.ok(!shown("preview-problem"));
assert.equal($("words-top").textContent, "On");
''')


@unittest.skipUnless(NODE, "Node required")
class ReviewTests(NodeCase):
    FORGE = r'''
async function forge(change) {
  const message = waiting("preview"), reply = await python(message);
  change(reply.result); model = reply.result; await answer(message, reply.result);
}
const escapeKey = () => windowEvent(NS + ":escape", {cancelable: true});
const dialog = () => document.body.querySelector(".ws-dialog");
const answerWith = word => tap(dialog().querySelectorAll("button").find(b => b.textContent === word));
'''

    def test_the_foot_says_what_will_happen(self):
        self.run_page(self.FORGE + r'''
await open();
const cases = [
  [{bubbles_hidden: 24, alignments: 5, conversions: 4}, "Will turn 24 bubbles off and move 5 heads, 4 of them to 2D, in 2 views."],
  [{bubbles_shown: 1}, "Will turn 1 bubble on in 2 views."],
  [{bubbles_shown: 3, bubbles_hidden: 2}, "Will turn 3 bubbles on and 2 off in 2 views."],
  [{bubbles_shown: 3, bubbles_hidden: 2, alignments: 1, conversions: 1}, "Will turn 3 bubbles on and 2 off, and move 1 head to 2D, in 2 views."],
  [{alignments: 2, conversions: 2}, "Will move 2 heads, all of them to 2D, in 2 views."],
  [{alignments: 2}, "Will move 2 heads in 2 views."],
];
for (const [counts, words] of cases) {
  tap($("edge-top"));
  await forge(m => { m.counts = Object.assign({changes: 9, skipped: 0}, counts); m.can_run = true;
    m.views = [1, 2].map(() => Object.assign({}, m.views[0], {counts: {changes: 1}, bands: {}})); });
  assert.equal(note(), words + " One Undo takes it all back.");
}
''')

    def test_after_a_run_the_foot_says_done_and_after_an_error_only_what_went_wrong(self):
        self.run_page(r'''
await open();
tap($("scope-sheet")); await serve();
await act($("edge-top")); await act($("edge-top"));
tap(run());
assert.ok(spoken.includes("Revit is making the change."));
await serve("apply"); await serve();
assert.match(note(), /^Done: .* in 2 views\.$/);
tap($("btn-next-view")); await serve();
assert.match(note(), /^Done: .* in 2 views\.$/, "drawing another view is no change");
await act($("edge-top"));
assert.doesNotMatch(note(), /Done/);
await act($("btn-all-on"));
tap(run());
await answer(waiting("apply"), null, "Revit said no.");
await serve();
assert.equal(note(), "Nothing was changed: Revit said no.");
assert.ok(problem());
''')

    def test_a_partial_run_marks_what_was_refused_until_a_setting_changes(self):
        self.run_page(r'''
await open();
await act($("btn-all-off"));
tap($("line-list").querySelector('[data-line="top"]')); await serve();
tap(run()); await serve("apply");
const refused = $("result-list").querySelectorAll("ul li").filter(li => li.textContent.startsWith("Grid ")).length;
assert.ok(refused >= 2);
assert.equal(document.activeElement, $("result"));
assert.match(spoken[spoken.length - 1], new RegExp("Revit refused " + refused + " changes"));
await serve();
assert.equal(note(), "Done, but Revit refused " + refused + " changes. The report lists them. Pressing again asks Revit for the same " + refused + ".");
assert.ok(!locked(run()));
const one = gridNamed("1"), three = gridNamed("3");
const marked = () => [headOf(one.id, 1), headOf(three.id, 1)].map(node => node.querySelectorAll(".gb-stay").length);
assert.deepEqual(marked(), [1, 1]);
assert.equal(headOf(one.id, 1).querySelectorAll(".gb-gone").length, 0, "drawn as it is");
assert.equal(headOf(one.id, 1).querySelectorAll(".gb-ring").length, 1);
hover(where(headOf(one.id, 1)));
assert.match(hoverNote(), /Stays: Revit refused this change\./);
await act($("btn-all-none"));
assert.equal(headOf(one.id, 1).querySelectorAll(".gb-stay").length, 0, "a setting changed");
assert.doesNotMatch(note(), /refused/);
''', "refuses")

    def test_escape_puts_a_line_placed_by_hand_back(self):
        self.run_page(self.FORGE + r'''
await open();
tap($("line-list").querySelector('[data-line="top"]')); await serve();
key(lineOf("top"), "ArrowUp"); await wait(200); await serve();
assert.ok(key(lineOf("top"), "Escape").defaultPrevented);
assert.deepEqual(settings().lines, {}); await serve();
key(lineOf("top"), "ArrowUp"); await wait(200); await serve();
moveFocus(lineOf("top"));
assert.ok(escapeKey().defaultPrevented, "Revit's Escape, too");
assert.deepEqual(settings().lines, {}); await serve();
assert.ok(!dialog());
''')

    def test_an_escape_that_nothing_else_takes_asks_only_when_changes_are_waiting(self):
        self.run_page(self.FORGE + r'''
await open();
assert.ok(!escapeKey().defaultPrevented, "nothing set up: the window closes"); assert.ok(!dialog());
await act($("edge-top")); await act($("edge-top"));
assert.ok(escapeKey().defaultPrevented);
assert.equal(dialog().querySelector(".ws-dialog__title").textContent, "Close Grid Bubbles?");
assert.equal(dialog().querySelector(".ws-dialog__body").textContent, "The changes you set up have not been made.");
assert.ok(escapeKey().defaultPrevented, "a second Escape answers the question, not the window"); await flush();
assert.ok(!dialog()); assert.equal(sent("close_window").length, 0);
assert.ok(windowEvent("keydown", {key: "Escape"}).defaultPrevented); answerWith("Close"); await flush();
assert.equal(sent("close_window").length, 1);
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 2, "the X closes");
tap($("btn-close")); assert.equal(sent("close_window").length, 3); assert.ok(!dialog());
tap(run()); await serve("apply"); await serve();
assert.ok(!escapeKey().defaultPrevented, "they have been made"); assert.ok(!dialog());
''')

    def test_each_view_has_its_own_line_and_says_so(self):
        self.run_page(r'''
await open();
assert.ok(!shown("own-line"));
assert.equal($("lines-note").textContent, "A head that moves goes to 2D in that view, and no longer follows the grid's 3D end there.");
tap($("scope-sheet")); await serve();
assert.equal($("own-line").textContent, "Each view gets its own line. This is Level 1. Use the arrows above the drawing to see the others.");
tap($("btn-next-view")); await serve();
assert.match($("own-line").textContent, /This is Level 2\./);
tap($("btn-prev-view")); await serve();
tap($("line-list").querySelector('[data-line="top"]')); await serve();
key(lineOf("top"), "ArrowUp"); await wait(200); await serve();
assert.match($("status-top").textContent, /placed by hand in Level 1 only$/);
''')

    def test_wings_are_named_by_their_grids(self):
        self.run_page(self.FORGE + r'''
await open();
const names = () => $("wing-list").querySelectorAll(".gb-wing__name").map(n => n.textContent);
assert.deepEqual(names(), ["30° wing: W1, W2 and W3", "Curved grid R"]);
const force = async list => { tap($("edge-top")); await forge(m => { m.wings = list; }); };
const wing = (angle, names, curved) => ({angle, upper: "wing:" + angle.toFixed(1) + ":upper", lower: "wing:" + angle.toFixed(1) + ":lower",
  grids: names.length, names, curved: !!curved});
await force([wing(29.6, ["W1", "W2", "W3", "W4", "W5"]), wing(30.4, ["X10", "X1", "X2", "X3"]), wing(62, ["Y1"]), wing(100, ["R", "S"], true)]);
assert.deepEqual(names(), ["29.6° wing: W1 to W5", "30.4° wing: X1 to X10", "62° wing: Y1", "Curved grids R and S"]);
await force([wing(29.8, ["W1"]), wing(62.2, ["Y1"])]);
assert.deepEqual(names(), ["30° wing: W1", "62° wing: Y1"]);
''')
        self.run_page(r'''
await open();
assert.equal($("wing-list").querySelectorAll(".gb-wing__name")[0].textContent, "62° wing: X1 to X8");
''', "tower")

    def test_the_same_wing_words_everywhere_and_its_grids_light_up(self):
        self.run_page(r'''
await open();
const wing = model.wings[0];
const row = $("line-list").children.find(li => li.querySelector("input").getAttribute("data-line") === wing.upper);
assert.match(row.textContent, /^30° wing: W1, W2 and W3, upper heads/);
$("exceptions").open = true; dispatch($("exceptions"), "toggle");
const grid = $("grid-list").children.find(li => li.textContent.startsWith("Grid W1"));
assert.match(grid.textContent, /30° wing: W1, W2 and W3/);
assert.equal(grid.querySelectorAll("select")[0].getAttribute("aria-label"), "Bubble at the lower head of grid W1");
hover(where(headOf(gridNamed("W1").id, 1)));
assert.match(hoverNote(), /^Grid W1, upper head\n30° wing: W1, W2 and W3\n/);
hover([2, 2]);
const lit = () => svg().querySelectorAll("path.gb-grid--lit").length;
const control = $("wing-list").children[0], button = control.querySelectorAll("button")[0];
assert.equal(button.getAttribute("aria-label"), "30° wing: W1, W2 and W3, upper heads, bubbles: No change. Press for On.");
assert.equal(lit(), 0);
dispatch(control, "pointerenter", {}, false); assert.equal(lit(), 3);
dispatch(control, "pointerleave", {}, false); assert.equal(lit(), 0);
moveFocus(button); assert.equal(lit(), 3);
await act(button); assert.equal(lit(), 3, "it stays through the new drawing");
moveFocus($("btn-fit")); assert.equal(lit(), 0);
''')

    def test_the_preview_comes_first_in_a_narrow_window(self):
        order = "Array.prototype.map.call($('main-body').children, c => c.id)"
        self.run_page("await open();\nassert.deepEqual(%s, ['preview-pane', 'control-rail', 'pane-divider']);" % order,
                      before="narrow = true;")
        self.run_page("await open();\nassert.deepEqual(%s, ['control-rail', 'pane-divider', 'preview-pane']);" % order)

    def test_the_drawn_view_is_said_when_stepping(self):
        self.run_page(r'''
await open();
tap($("scope-sheet")); await serve();
tap($("line-list").querySelector('[data-line="top"]')); await serve(); await wait(600);
tap($("btn-next-view")); await serve(); await wait(600);
assert.match(spoken[spoken.length - 1], /^Drawing Level 2: 11 grids(, \d+ heads? moves?)?\.$/);
''')

    def test_line_sliders_speak_in_inches_on_the_sheet(self):
        self.run_page(r'''
await open();
tap($("line-list").querySelector('[data-line="top"]')); await serve();
const number = (name) => Number(lineOf("top").getAttribute(name));
assert.equal(lineOf("top").getAttribute("aria-orientation"), "vertical");
assert.equal(number("aria-valuenow"), 0, "inches from the automatic line, not feet");
assert.ok(number("aria-valuemin") <= 0 && number("aria-valuemax") > 0);
key(lineOf("top"), "ArrowUp", {shiftKey: true}); await wait(200); await serve();
assert.ok(Math.abs(number("aria-valuenow") - 0.25) < 1e-6);
assert.ok(number("aria-valuemax") >= 0.25);
assert.match(lineOf("top").getAttribute("aria-valuetext"), /^Placed by hand, 1\/4 in outward of automatic on the sheet, /);
tap($("line-list").querySelector('[data-line="left"]')); await serve();
assert.equal(lineOf("left").getAttribute("aria-orientation"), "horizontal");
''')

    def test_the_brackets_walk_the_heads_that_change_or_stay_and_work_on_a_line(self):
        self.run_page(r'''
await open();
key(board(), "]"); assert.match(hoverNote(), /^Grid 1, bottom head/, "with nothing changing, every head");
key(board(), "]"); assert.match(hoverNote(), /^Grid 1, top head/);
key(board(), "Escape");
tap($("line-list").querySelector('[data-line="top"]')); await serve();
await act($("btn-all-off"));
const changing = model.drawing.grids.flatMap(g => g.ends.filter(e => e.to || e.bubble !== e.will_have || e.why_not.length));
assert.ok(changing.length > 1);
const seen = new Set();
for (let i = 0; i < changing.length; i++) { key(lineOf("top"), "]"); seen.add(hoverNote().split("\n")[0]); }
assert.equal(seen.size, changing.length);
assert.equal(document.activeElement, lineOf("top"), "the line keeps focus");
key(lineOf("top"), "]"); assert.ok(seen.has(hoverNote().split("\n")[0]), "round again");
''')

    def test_the_scope_control_has_no_bar_while_reading(self):
        self.run_page(r'''
const bar = () => $("scopes").querySelector(".ws-segment__indicator");
assert.ok(bar().hidden);
await open();
assert.ok(!bar().hidden);
''')

    def test_moved_heads_read_at_any_size(self):
        self.run_page(r'''
await open();
tap($("line-list").querySelector('[data-line="top"]')); await serve();
assert.equal(svg().querySelectorAll("g.gb-head.gb-moved").length, ghosts().length);
assert.equal(svg().querySelectorAll("g.gb-head.gb-moved circle.gb-ring").length, ghosts().length);
assert.ok(ghosts().length && svg().querySelectorAll("text.gb-2d").length, "read at this size");
for (let i = 0; i < 40; i++) dispatch(board(), "keydown", {key: "-", ctrlKey: false, altKey: false, metaKey: false});
await flush();
assert.equal(ghosts().length, 0, "too small to read");
assert.equal(svg().querySelectorAll("text.gb-2d").length, 0);
assert.ok(svg().querySelectorAll("g.gb-head.gb-moved circle.gb-ring").length, "the moved head still shows");
''')


@unittest.skipUnless(NODE, "Node required")
class RunTests(NodeCase):
    def test_a_run_reports_keeps_the_settings_and_asks_again(self):
        self.run_page(r'''
await open();
await act($("edge-top")); await act($("edge-top"));
tap($("line-list").querySelector('[data-line="top"]')); await serve();
const before = sent("preview").length;
tap(run());
assert.equal(last("apply").kwargs.revision, model.revision);
assert.ok($("main-body").inert); assert.ok(locked(run()) && locked($("btn-close")));
assert.equal(note(), "Revit is making the change…");
tap(run()); tap($("btn-close")); assert.equal(sent("apply").length, 1);
assert.ok(!windowEvent(NS + ":close-request", {cancelable: true}).defaultPrevented === false, "the request is taken");
nothingWaits("close_window");
await serve("apply");
assert.ok(shown("result"));
assert.equal($("result-title").textContent, "Done");
assert.match($("result-summary").textContent, /4 bubbles off, 1 head moved \(1 to 2D\), in 1 view\./);
assert.match($("result-list").textContent, /Level 1/);
assert.ok(!$("main-body").inert && !locked($("btn-close")));
assert.equal(document.activeElement, run(), "a run that did all of it keeps the button");
assert.equal(sent("preview").length, before + 1);
assert.equal(settings().bubbles.top, false, "the settings stay");
await serve();
assert.equal(state(), "Changed");
assert.equal(note(), "Done: 4 bubbles off, 1 head moved (1 to 2D), in 1 view.");
assert.ok(locked(run()));
let copied = "";
navigator.clipboard = {writeText: words => { copied = words; return Promise.resolve(); }};
tap($("btn-copy")); await flush();
assert.match(copied, /^Grid Bubbles\nDone\n4 bubbles off/);
await act($("edge-bottom"));
assert.ok(shown("result"), "the next change does not wipe the report");
tap($("btn-dismiss")); assert.ok(!shown("result")); assert.equal(document.activeElement, run());
''')

    def test_a_partial_run_lists_what_revit_refused(self):
        self.run_page(r'''
await open();
await act($("btn-all-off"));
tap($("line-list").querySelector('[data-line="top"]')); await serve();
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Done, but not all of it");
assert.match($("result-list").textContent, /Grid 1: Revit would not change its bubble/);
assert.match($("result-list").textContent, /Grid 3: Revit would not move this head\./);
assert.ok(document.body.getAttribute("data-state") === "partial");
await serve();
assert.match(note(), /^Done, but Revit refused \d+ changes\./);
assert.equal(state(), "Partly changed");
assert.match($("line-list").textContent, /Revit refused 1 head/, "the rail says what the drawing shows");
tap(run()); await serve("apply"); await serve();
assert.match(note(), /^Nothing was changed: Revit refused \d+ changes\. The report lists them\. Pressing again asks Revit for the same \d+\.$/);
await act($("btn-all-none"));
assert.equal($("result-title").textContent, "Last run: nothing changed", "the report isn't about what is set up now");
''', "refuses")

    def test_a_changed_project_is_not_an_error(self):
        self.run_page(r'''
await open();
await act($("btn-all-off"));
tap($("line-list").querySelector('[data-line="top"]')); await serve();
await control("move_grid", 1, 60);
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Nothing was written");
assert.match($("result-summary").textContent, /^The project changed since the preview, so nothing was written\./);
assert.match($("result-list").textContent, /Grid 2: its head would now move/);
assert.ok(!problem() && document.body.getAttribute("data-state") === "ready");
await serve();
assert.match(note(), /^Nothing was written, because the project changed\./);
assert.equal(state(), "Project changed");
assert.ok(!locked(run()));
await wait(1500);
assert.match(spoken[spoken.length - 1], /^New preview: .*Will turn/, "a plan that nobody has heard");
''')

    def test_views_that_stay_are_named_and_the_list_says_what_happens_in_each(self):
        self.run_page(r'''
await open();
await act($("btn-all-off"));
tap(run()); await serve("apply"); await serve();
await act($("scope-sheet"));
assert.equal(label(), "Change 1 view");
assert.match(note(), /^Will turn \d+ bubbles off in 1 of the 2 views\. Level 1 stays as it is\. /);
const named = $("view-shown").children.map(option => option.textContent);
assert.equal(named[0], "Level 1 · no change"); assert.match(named[1], /^Level 2 · \d+ bubbles$/);
await act($("btn-all-none"));
assert.deepEqual($("view-shown").children.map(option => option.textContent), ["Level 1", "Level 2"], "nothing is asked");
''')

    def test_the_brackets_work_from_anywhere_but_a_text_field(self):
        self.run_page(r'''
await open();
await act($("btn-all-off"));
const before = spoken.length;
assert.ok(key(run(), "]").defaultPrevented);
assert.equal(document.activeElement, board()); assert.ok(spoken.length > before); assert.match(spoken[spoken.length - 1], /^Grid /);
assert.ok(!key(run(), "]", {ctrlKey: true}).defaultPrevented);
assert.ok(!key($("grid-filter"), "[").defaultPrevented);
assert.equal($("layers").parentNode.id, "layers-above");
''')

    def test_a_short_window_has_the_drawing_before_the_rest(self):
        self.run_page(r'''
await open();
assert.deepEqual($("layers-below").children.map(each => each.id), ["wing-list", "layers"]);
''', before='window.matchMedia = query => ({matches: query === "(max-height: 560px)", addEventListener() {}});')

    def test_a_run_that_fails_says_so_and_asks_again(self):
        self.run_page(r'''
await open();
await act($("btn-all-off"));
await control("away", true);
tap(run()); await serve("apply");
assert.ok(!$("main-body").inert);
assert.match(spoken[spoken.length - 1], /^Nothing was changed: Another project is active/);
await serve();
assert.match(note(), /^The preview could not be made: Another project is active/);
await control("away", false);
tap(run()); await serve();
assert.ok(!problem());
''')


@unittest.skipUnless(NODE, "Node required")
class WindowTests(NodeCase):
    def test_focus_back_from_revit_asks_again(self):
        self.run_page(r'''
await open();
const before = sent("preview").length;
windowEvent("focus"); assert.equal(sent("preview").length, before, "it never left");
windowEvent("blur"); await control("move_grid", 1, 60); windowEvent("focus");
assert.equal(sent("preview").length, before + 1);
await serve();
windowEvent("focus"); assert.equal(sent("preview").length, before + 1);
''')

    def test_a_press_on_coming_back_when_a_view_that_is_not_drawn_has_changed(self):
        self.run_page(r'''
await open();
await control("hide_bubbles", "Level 2", 0);
await act($("scope-sheet"));
await act($("btn-all-off"));
windowEvent("blur"); await control("hide_bubbles", "Level 2", 2); windowEvent("focus"); tap(run());
await serve("preview");
assert.equal(sent("apply").length, 0, "as many bubbles as before, and other ones");
assert.match(note(), /^Check the preview, then press again\./);
''')

    def test_a_press_on_coming_back_from_revit(self):
        self.run_page(r'''
await open();
await act($("btn-all-off"));
windowEvent("blur"); windowEvent("focus"); tap(run());
nothingWaits("apply");
assert.equal(note(), "Looking at the project again. If nothing has changed there, Revit makes the change.");
await serve("preview");
assert.equal(sent("apply").length, 1, "nothing had changed, so one press is enough");
await serve("apply"); await serve();
await act($("btn-all-on"));
windowEvent("blur"); await control("move_grid", 1, 60); windowEvent("focus"); tap(run());
await serve("preview");
assert.equal(sent("apply").length, 1, "something else would happen now, so it has to be looked at");
assert.match(note(), /^Check the preview, then press again\./);
''')

    def test_a_note_of_the_browser_about_sizes_is_no_error(self):
        """It comes when a small window is maximized."""
        self.run_page(r'''
await open();
const before = state();
windowEvent("error", {message: "ResizeObserver loop completed with undelivered notifications."});
assert.equal(state(), before); assert.ok(!$("main-body").inert);
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.equal(state(), "Stopped");
''')

    def test_a_page_that_breaks_during_the_run(self):
        self.run_page(r'''
await open();
await act($("btn-all-off"));
tap(run());
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.equal(note(), "The page stopped working while Revit was making the change. Look at the project; one Undo takes the change back. Then close this window and run the tool again.");
''')

    def test_a_view_that_is_gone_is_said_and_dropped(self):
        self.run_page(r'''
await open();
tap($("scope-sheet")); await serve();
await control("delete_view", "Level 2");
windowEvent("blur"); windowEvent("focus"); await serve();
assert.equal($("preview-problem").textContent, "1 view is no longer in the project.");
assert.ok(spoken.includes("1 view is no longer in the project."));
assert.equal(asked().views.length, 1 + 1, "the answer that said so was for two");
assert.equal($("scope-names").children.length, 1);
''')

    def test_the_window_closes_when_asked_and_a_broken_page_stops(self):
        self.run_page(r'''
await open();
tap($("btn-close")); assert.equal(sent("close_window").length, 1);
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 2);
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.equal(state(), "Stopped"); assert.ok($("main-body").inert); assert.ok(locked(run()));
assert.equal(document.activeElement, $("btn-close")); assert.match(note(), /^The page stopped working/);
assert.equal(spoken[spoken.length - 1], note()); assert.ok(reported().includes("boom"));
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 3);
tap(run()); nothingWaits("apply");
''')

    def test_outside_revit_it_says_so(self):
        self.run_page(r'''
assert.match(note(), /^This window needs Revit\./); assert.equal(state(), "Stopped");
''', before="delete window.chrome.webview; window.chrome = {};")

    def test_the_second_firm_runs_the_same_page(self):
        self.run_page(r'''
await open();
await act($("btn-all-off"));
assert.match(note(), /^Will turn \d+ bubbles off in 1 view\. One Undo takes it all back\.$/);
''', name="quillmoor")


if __name__ == "__main__":
    unittest.main()
