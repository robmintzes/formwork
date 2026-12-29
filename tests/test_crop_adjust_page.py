"""Bulk Crop Adjust's page: the generated HTML and scripts over a stand-in document, talking to the web kit's own bridge and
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

from formwork_engine.adapters.crop_adjust import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from tests.support import revit_crops
from tests.support.crop_adjust import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_segment_slicer_page import BROWSER
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "crop-drawing.css", "crop-drawing.js", "tool.js")
SCRIPTS = ("crop-drawing.js", "tool.js")
NODE = shutil.which("node")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- what somebody does in Revit meanwhile
def _views(host):
    return {element.Name: element for element in host.doc.all() if isinstance(element, revit_crops.View)}


def set_crop(host, name, box):
    _views(host)[name].box = tuple(box)
    host.window.forget()                # as Revit's DocumentChanged does


def delete_view(host, name):
    host.doc.elements.pop(_views(host)[name].Id.Value)
    host.window.forget()


def activate(host, name):
    host.doc.ActiveView = _views(host)[name]


def select(host, *names):
    """What is selected when the window opens: views and sheets by name, and "grid" for something that is no view."""
    grid = next(element for element in host.doc.all() if isinstance(element, revit_crops.Grid))
    host.window.selected = [(grid if name == "grid" else _views(host)[name]).UniqueId for name in names]


def show_instead(host, name, other):
    """Another view in this one's viewport."""
    views = _views(host)
    next(port for port in host.doc.all() if isinstance(port, revit_crops.Viewport) and port.ViewId == views[name].Id).ViewId = views[other].Id
    host.window.forget()


def turn(host, name, way):
    """A view's viewport, on its sheet."""
    next(port for port in host.doc.all() if isinstance(port, revit_crops.Viewport) and port.Name == name).Rotation = way
    host.window.forget()


def away(host, yes):
    revit = sys.modules["crop_script"].revit
    if yes:
        host.was = revit.doc
        revit.doc = None
    else:
        revit.doc = host.was


def set_crop_on(host, name):
    _views(host)[name].CropBoxActive = True
    host.window.forget()


CONTROLS = {"set_crop_on": set_crop_on, "set_crop": set_crop, "delete_view": delete_view, "activate": activate, "select": select, "away": away,
            "show_instead": show_instead, "turn": turn}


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
let model = null, init = null;          // what the page was last given
async function serve(method = "preview") {
  const message = waiting(method), reply = await python(message);
  if (method === "preview" && reply.ok) model = reply.result;
  if (method === "init_data" && reply.ok) init = reply.result;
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
const act = async el => { tap(el); await serve(); };
// Types a distance and waits for the answer.
const enter = async (id, value) => { type($(id), value); await wait(250); await serve(); };

const spoken = [];
const announce = window[NS + "ui"].announce;
window[NS + "ui"].announce = words => { spoken.push(words); announce(words); };
const lastSaid = () => spoken[spoken.length - 1];
const reported = () => sent("client_error").map(m => m.kwargs.message);

const run = () => $("btn-apply"), label = () => $("apply-label").textContent;
const note = () => { const link = $("btn-why").hidden ? "" : " " + $("btn-why").textContent;
  return ($("note-words").textContent + link + (link ? "." : "") + ($("note-far").textContent ? " " + $("note-far").textContent : "") +
    $("note-tail").textContent).trim(); };
const words = () => $("note-words").textContent;
const state = () => $("tool-state").textContent;
const locked = el => el.getAttribute("aria-disabled") === "true";
const problem = () => $("action-note").classList.contains("problem");
const shown = id => !$(id).hidden;
const asked = () => clone(last("preview").kwargs);
const settings = () => asked().settings;
const scope = () => ["selected", "active", "sheet", "picked"].filter(name => $("scope-" + name).checked).join();
const idOf = name => init.views.concat(init.more).filter(v => v.name === name)[0].id;
const rowNamed = name => model.views.filter(v => v.name === name)[0];
const nameIn = li => li.querySelector("button");
const allRows = () => $("scope-rows").querySelectorAll("li.ca-row").concat($("view-rows").querySelectorAll("li.ca-row"));
const listRow = name => { const li = allRows().find(each => nameIn(each).textContent === name); assert.ok(li, "no row " + name); return li; };
const tick_ = name => listRow(name).querySelector("input");
const b_name = box => init.views.filter(v => v.id === Number(box.getAttribute("data-view")))[0].name;
const board = () => $("canvas-wrap");
const svg = () => board().querySelector("svg");
const drawn = cls => svg().querySelector("path." + cls);
const pointsOf = path => path.getAttribute("d").split("M").filter(Boolean)
  .map(part => part.replace("Z", "").split("L").map(p => p.split(" ").map(Number)));
const corners = cls => pointsOf(drawn(cls))[0];
const names = () => svg().querySelectorAll("g.ca-name").map(g => g.querySelector("text").textContent);
const dims = () => svg().querySelectorAll("g.ca-dim").map(g => [g.getAttribute("data-side"), g.querySelector("text").textContent,
  g.getAttribute("class").includes("ca-dim--ann")]);
// Pixels per foot, from the crop as it is drawn and as the model has it. Both ways the same, y up.
function scaleOf() {
  const now = corners("ca-now"), feet = model.drawing.now;
  const sx = (now[1][0] - now[0][0]) / (feet[1][0] - feet[0][0]);
  const sy = (now[2][1] - now[1][1]) / (feet[2][1] - feet[1][1]);
  assert.ok(Math.abs(sx + sy) < 0.01, "one scale both ways, y up: " + sx + " " + sy);
  return sx;
}
function screenOf(p) {
  const s = scaleOf(), first = corners("ca-now")[0], feet = model.drawing.now[0];
  return [first[0] + (p[0] - feet[0]) * s, first[1] - (p[1] - feet[1]) * s];
}
const near = (a, b, within, message) => assert.ok(Math.hypot(a[0] - b[0], a[1] - b[1]) <= (within || 0.1), (message || "") + ": " + a + " != " + b);
const nearAll = (path, feet, within) => { assert.equal(path.length, feet.length); path.forEach((p, i) => near(p, screenOf(feet[i]), within)); };
const key = (el, name, more) => { moveFocus(el); keyboard = true;
  return dispatch(el, "keydown", Object.assign({key: name, shiftKey: false, ctrlKey: false, altKey: false, metaKey: false}, more)); };
function windowEvent(type, props) {
  const event = Object.assign({type, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; },
    stopPropagation() {}, stopImmediatePropagation() { this.stopped = true; }}, props);
  window.dispatchEvent(event);
  return event;
}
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
            with tempfile.TemporaryDirectory(prefix="ca-page-") as folder:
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

    def test_the_tool_ships_every_file_of_the_page(self):
        self.assertLessEqual(set(PAGE_FILES), {target for target, _ in TOOL.files})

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
                     "/canvas-nav.js", "/workspace.css", 'href="crop-drawing.css"', 'src="crop-drawing.js"', 'tabindex="0"'):
            self.assertIn(part, page)
        self.assertLess(page.index('src="crop-drawing.js"'), page.index('src="tool.js"'))
        numbers = re.findall(r'<span class="ws-step__index"[^>]*>', page)
        self.assertEqual(len(numbers), 3)
        self.assertTrue(all('aria-hidden="true"' in number for number in numbers))

    def test_nothing_is_built_from_markup_or_asked_with_a_native_box(self):
        for script in SCRIPTS:
            self.assertNotRegex(rendered()[script], r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\b(confirm|alert|prompt)\(")

    def test_text_is_never_under_12px_and_colors_come_from_tokens(self):
        for name in PROFILES:
            for file in ("tool.css", "crop-drawing.css"):
                css = rendered(name)[file]
                with self.subTest(profile=name, file=file):
                    self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
                    for size in re.findall(r"font(?:-size)?:[^;{}]*?\b(\d+(?:\.\d+)?)px", css):
                        self.assertGreaterEqual(float(size), 12, size)
                    self.assertIn("forced-colors", css)
                for selector in re.findall(r"^\.([\w-]+)", css, flags=re.M):
                    self.assertRegex(selector, r"^(ca|ws)(-|$)")
            sizes = re.findall(r"--%s-font-size-[\w-]+: (\d+(?:\.\d+)?)px" % name, assets(name)["tool.css"])
            self.assertGreaterEqual(min(map(float, sizes)), 12)

    def test_a_person_reads_plain_words(self):
        files = rendered()
        said = re.sub(r"<!--.*?-->|<[^>]+>", " ", files["tool.html"], flags=re.S)
        said += " ".join(found for script in SCRIPTS for found in re.findall(r'"([^"\n]*)"', files[script]) if " " in found and "M" != found[:1])
        self.assertNotRegex(said, r"(?i)\b(bounds?|offsets?|regions?|frames?|trace|ops?)\b(?![-_.])")
        self.assertNotRegex(said, r"(?i)\blocked\b(?! by)")

    def test_the_caption_names_every_key(self):
        caption = re.search(r'id="canvas-keys">(.*?)</span>', rendered()["tool.html"]).group(1)
        for word in ("middle-drag", "arrows", "wheel", "+ and -", "F ", "double middle-click", "[ and ]"):
            self.assertIn(word, caption)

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
    def test_it_opens_on_the_active_view(self):
        self.run_page(r'''
assert.ok(locked(run())); assert.equal(words(), "Reading the views…"); assert.ok($("main-body").inert);
await flush();
assert.deepEqual(last("init_data").kwargs, {});
await serve("init_data");
const first = asked();
assert.deepEqual(first.views, [idOf("Level 1")]); assert.equal(first.shown, idOf("Level 1")); assert.deepEqual(first.left_out, []);
assert.deepEqual(first.settings, init.settings);
assert.equal(state(), "Reading the views…");
await serve();
assert.ok(!$("main-body").inert);
assert.equal(scope(), "active");
assert.ok(!shown("scope-selected-label"), "nothing was selected");
assert.ok(shown("scope-sheet-label"));
assert.equal($("scope-words").textContent, "1 view: the active one, Level 1.");
assert.equal($("view-name").textContent, "Level 1"); assert.ok(!shown("view-shown"));
assert.equal($("view-meta").textContent, "Sheet A-101 · 1/8\" = 1'-0\" · Floor plan");
assert.equal(state(), "Nothing to change");
assert.equal(note(), "Type a distance to see what moves."); assert.ok(!problem());
assert.ok(locked(run())); assert.equal(label(), "Change crops");
assert.match(spoken[spoken.length - 1], /^Preview ready\. 1 view: the active one, Level 1\. Type a distance/);
assert.equal(spoken.filter(w => w.startsWith("Preview ready")).length, 1);
assert.ok(drawn("ca-now") && drawn("ca-ann") && !drawn("ca-after"));
assert.ok(shown("key-ann") && !shown("key-after") && shown("key-behind") && $("key-scale").classList.contains("ca-unseen"));
assert.equal($("key-behind-words").textContent, "Grid");
assert.equal($("cards").children[0].textContent, "This viewStays as it isType a distance to see what moves.");
assert.equal($("views-count").textContent, "1 view: 1 can change.");
assert.equal(tick_("Level 1").checked, true);
tap(run()); nothingWaits("apply"); assert.equal(lastSaid(), note());
''')

    def test_a_selection_comes_first_and_says_what_was_no_view(self):
        self.run_page(r'''
await flush();
await control("select", "Floor plans", "Details", "grid");
window.ToolMotion.toggle();
await serve("init_data");
assert.equal(asked().views.length, 6);
await serve();
assert.equal(scope(), "selected"); assert.ok(shown("scope-selected-label"));
assert.equal($("scope-words").textContent, "6 views: the ones you selected.");
assert.equal($("scope-ignored").textContent, "1 other selected element isn't a view and is left aside.");
assert.deepEqual($("scope-names").children.map(c => c.textContent), ["Level 1", "Level 2 · locked by its scope box", "Key · stays as it is", "Wing - Enlarged", "Section 1", "Notes · stays as it is"]);
assert.equal($("view-shown").children.length, 6);
assert.equal($("views-count").textContent, "6 views: 3 can change, 1 locked by a scope box, 2 stay as they are.");
assert.equal(note(), "Type a distance to see what moves. 2 views can't change. 1 view is locked by a scope box. Show why.");
assert.equal(words().indexOf("locked by a scope box") > 0, true);
''')

    def test_a_sheet_and_a_view_without_a_crop(self):
        self.run_page(r'''
await flush();
await control("activate", "Floor plans");
window.ToolMotion.toggle();
await serve("init_data"); await serve();
assert.equal(scope(), "sheet"); assert.ok($("scope-active").disabled);
assert.equal($("scope-words").textContent, "3 views on A-101 - Floor plans:");
assert.deepEqual($("scope-names").children.map(c => c.textContent), ["Level 1", "Level 2 · locked by its scope box", "Key · stays as it is"]);
''')
        self.run_page(r'''
await open();
assert.equal(scope(), "picked"); assert.ok(shown("picker"));
assert.ok($("scope-active").disabled); assert.ok(!shown("scope-sheet-label"));
assert.deepEqual(asked().views, []); assert.equal(asked().shown, null);
assert.equal($("scope-words").textContent, "No view is picked yet.");
assert.equal(words(), "Choose at least one view."); assert.equal(state(), "No view chosen"); assert.ok(locked(run()));
assert.equal($("view-name").textContent, "No view chosen");
assert.ok(shown("no-drawing") && !drawn("ca-now"));
assert.equal($("views-count").textContent, "No view chosen.");
assert.equal($("cards").children.length, 0);
''', "nothing")

    def test_an_empty_box_is_empty_and_the_note_says_what_to_type(self):
        self.assertNotIn("placeholder", " ".join(re.findall(r'<input type="text"[^>]*>', rendered()["tool.html"])))
        self.assertNotIn("placeholder =", rendered()["tool.js"])
        self.assertNotIn("::placeholder", rendered()["tool.css"])
        self.run_page(r'''
await open();
assert.equal($("type-words").textContent, "Type it as in Revit: 25 mm, 2.5 m or 1/2\". 1 alone is 1 mm.");
assert.match($("annotation-words").textContent, /keeps its distance/);
''', "metric")
        self.run_page(r'''
await flush(); window.ToolMotion.toggle();
const message = waiting("init_data"), reply = await python(message);
reply.result.one = ""; init = reply.result; await answer(message, reply.result);
await serve();
assert.equal($("type-words").textContent, "Type it as in Revit: 1/2\", 4' 6\" or 25 mm.", "Revit does not read a number alone");
''')
        self.run_page(r'''
await open();
assert.equal($("type-words").textContent, "Type it as in Revit: 1/2\", 4' 6\" or 25 mm. 1 alone is 1'-0\".");
assert.equal($("view-name").textContent, "Section 1");
assert.equal($("key-behind-words").textContent, "Level");
''', "section")


@unittest.skipUnless(NODE, "Node required")
class ScopeTests(NodeCase):
    def test_picking_searching_and_clearing_in_a_large_project(self):
        self.run_page(r'''
await open();
tap($("scope-picked")); assert.equal(asked().views.length, 5, "the views on the sheet start the pick"); await serve();
tap($("btn-clear-views")); await serve();
const list = () => $("view-list").children.filter(c => !c.hidden);
assert.equal($("view-list").children.length, init.views.length);
assert.match($("view-list").children[0].textContent, /Level 01 - CeilingCeiling plan · A-201/);
type($("view-search"), "a-202 floor");
assert.equal(list().length, 2, "by sheet and kind: Floor, and Finishes, which is a floor plan");
assert.equal($("btn-select-found").textContent, "Pick 2 found");
assert.equal($("pick-count").textContent, "0 of " + init.views.length + " views picked · 2 shown");
tap($("btn-select-found")); assert.equal(asked().views.length, 2); await serve();
assert.equal($("scope-words").textContent, "2 views picked.");
type($("view-search"), "elevation"); assert.ok(list().length > 1);
type($("view-search"), "zebra"); assert.ok(shown("no-views-found"));
type($("view-search"), "");
tap($("chk-selected-only")); assert.equal(list().length, 2);
tap($("chk-selected-only"));
tap($("btn-clear-views")); await serve();
assert.equal(words(), "Choose at least one view."); assert.equal(state(), "No view chosen");
assert.ok(locked($("btn-clear-views")));
''', "tower")

    def test_quick_picks_are_sent_once(self):
        self.run_page(r'''
await open();
tap($("scope-picked")); await serve();
tap($("btn-clear-views")); await serve();
const before = sent("preview").length, boxes = $("view-list").querySelectorAll("input");
tap(boxes[1]); tap(boxes[2]); tap(boxes[3]);
assert.equal(sent("preview").length, before);
await wait(250);
assert.equal(sent("preview").length, before + 1);
assert.equal(asked().views.length, 3);
tap(run()); nothingWaits("apply");
await serve();
''', "tower")


@unittest.skipUnless(NODE, "Node required")
class ChangeTests(NodeCase):
    def test_typing_waits_and_the_button_is_locked_from_the_first_keystroke(self):
        self.run_page(r'''
await open();
await enter("sides-top", "1/2\"");
assert.ok(!locked(run())); assert.equal(label(), "Change 1 crop");
assert.equal(words(), "Expands 1 crop by 1/2\" on the sheet."); assert.equal(note(), "Expands 1 crop by 1/2\" on the sheet. One Undo takes it all back.");
assert.equal(state(), "Nothing changed yet");
const before = sent("preview").length;
type($("sides-top"), "1");
assert.ok(locked(run()), "from the first keystroke");
await wait(249); assert.equal(sent("preview").length, before);
type($("sides-top"), "1\"");
await wait(249); assert.equal(sent("preview").length, before);
tap(run()); nothingWaits("apply");
assert.equal(words(), "The preview is updating. Check it, then press the button again.");
assert.equal(sent("preview").length, before + 1, "the press sends it now");
assert.equal(settings().sides.top, "1\"");
assert.ok(locked(run()));
await serve();
assert.ok(!locked(run()));
assert.match(words(), /^Check the preview, then press again\. Expands 1 crop by 1"/);
''')

    def test_a_box_takes_no_more_than_python_reads(self):
        page = rendered()["tool.html"]
        boxes = re.findall(r'<input type="text"[^>]*>', page)
        self.assertEqual(len(boxes), 10)
        self.assertTrue(all('maxlength="40"' in box for box in boxes))

    def test_one_distance_for_all_four_sides_or_one_each(self):
        self.run_page(r'''
await open();
const read = side => $("sides-" + side);
await enter("sides-top", "1/2\"");
assert.equal(read("left").value, "1/2\""); assert.equal(read("bottom").readOnly, true); assert.equal(read("top").readOnly, false);
assert.equal($("sides-words").textContent, "Linked: Top goes for all four sides. Press the chain to set each side.");
assert.equal($("sides-link").getAttribute("title"), "Press to set each side");
assert.equal($("sides-link").getAttribute("aria-pressed"), "true");
await act($("sides-link"));
assert.equal(settings().linked, false);
assert.deepEqual(settings().sides, {top: "1/2\"", bottom: "1/2\"", left: "1/2\"", right: "1/2\""});
assert.equal(read("left").readOnly, false);
assert.equal($("sides-words").textContent, "An empty box leaves its side alone.");
assert.equal($("sides-link").getAttribute("title"), "Press to use one distance for all four sides");
assert.equal(words(), "Expands 1 crop by 1/2\" on the sheet.");
await enter("sides-left", ""); await enter("sides-bottom", ""); await enter("sides-right", "");
await enter("sides-left", "1\"");
assert.equal(words(), "Expands 1 crop: top 1/2\" and left 1\" on the sheet.");
assert.equal(model.drawing.moves.map(m => m.side).join(), "top,left");
assert.deepEqual(dims().map(d => d[0]), ["top", "left"]);
await act($("sides-link"));
assert.equal(read("left").value, "1/2\""); assert.equal(words(), "Expands 1 crop by 1/2\" on the sheet.");
''')

    def test_shrink_size_and_measured(self):
        self.run_page(r'''
await open();
assert.equal($("measured-words").textContent.indexOf("Printed size"), 0);
await enter("sides-top", "1/2\"");
assert.equal($("measured-words").textContent, model.measured);
await act($("measured-model"));
assert.equal(settings().measured, "model");
assert.equal($("measured-words").textContent, "The same distance in every view, whatever its scale.");
await enter("sides-top", "2'");
assert.equal(words(), "Expands 1 crop by 2'-0\" in the model.");
await act($("mode-shrink"));
assert.equal(settings().mode, "shrink"); assert.equal(words(), "Shrinks 1 crop by 2'-0\" in the model.");
await act($("mode-size"));
assert.ok(!shown("sides-group") && shown("size-group"));
assert.equal(words(), "Type a width or a height to see what changes.");
await enter("size-width", "50'");
assert.equal(words(), "Resizes 1 crop to 50'-0\" wide in the model.");
await enter("size-height", "40'");
assert.equal(words(), "Resizes 1 crop to 50'-0\" wide and 40'-0\" high in the model.");
assert.equal($("cards").children[0].textContent, "CropNew sizeIts middle stays where it is.");
''')

    def test_the_annotation_crop(self):
        self.run_page(r'''
await open();
assert.ok(!shown("offsets-group"));
assert.equal($("annotation-words").textContent, "It keeps its distance from the crop.");
await act($("chk-annotation"));
assert.equal(settings().annotation, true); assert.ok(shown("offsets-group"));
assert.equal($("offsets-label").textContent, "Add to its distance from the crop, on the sheet");
await enter("offsets-top", "1/8\"");
assert.equal($("offsets-left").value, "1/8\""); assert.ok($("offsets-left").readOnly);
assert.equal(words(), "Changes 1 annotation crop."); assert.equal(label(), "Change 1 view", "no crop changes, one view does");
assert.equal(dims().filter(d => d[2]).length, 4);
await enter("sides-top", "1/2\"");
assert.equal(words(), "Expands 1 crop by 1/2\" on the sheet. Changes 1 annotation crop, too.");
assert.equal(label(), "Change 1 crop");
await act($("offsets-link")); assert.equal(settings().annotation_linked, false);
await act($("mode-shrink"));
assert.equal($("offsets-label").textContent, "Take from its distance from the crop, on the sheet");
await act($("mode-size"));
assert.equal($("offsets-label").textContent, "Its distance from the crop, on the sheet");
await act($("chk-annotation"));
assert.ok(!shown("offsets-group"));
''')

    def test_a_mistake_is_said_once_the_typing_rests_or_leaves(self):
        self.run_page(r'''
await open();
const before = spoken.length;
type($("sides-top"), "wide"); await wait(250); await serve();
assert.ok(!shown("error-sides-top"), "still typing"); assert.ok(!$("sides-top").getAttribute("aria-invalid"));
assert.equal(words(), "Reading what you type…"); assert.ok(locked(run()) && !problem());
await wait(900);
const sentence = "Top: \"wide\" is not a length. Try 4' 6\", 1/2\" or 25 mm.";
assert.equal($("error-sides-top").textContent, sentence); assert.equal($("sides-top").getAttribute("aria-invalid"), "true");
assert.equal(words(), sentence); assert.ok(problem()); assert.equal(state(), "Check what you typed");
await wait(500); assert.equal(spoken.filter(w => w.includes("is not a length")).length, 1);
assert.ok(!shown("error-sides-left"), "linked boxes say it once");
tap(run()); nothingWaits("apply");
type($("sides-top"), "x"); assert.ok(!shown("error-sides-top"));
await wait(250); await serve();
moveFocus(document.body);
assert.ok(shown("error-sides-top"), "leaving the box says it");
await act($("mode-size"));
await enter("size-width", "0"); moveFocus(document.body);
assert.match($("error-size-width").textContent, /^Width: Enter more than zero\./);
assert.ok(!shown("error-sides-top"));
''')


@unittest.skipUnless(NODE, "Node required")
class ListTests(NodeCase):
    SETUP = r'''
await open();
await act($("scope-sheet"));
await enter("sides-top", "1/2\"");
'''

    def test_views_on_a_scope_box_are_gathered_and_can_come_off_it(self):
        self.run_page(self.SETUP + r'''
assert.ok(shown("scope-group"));
assert.deepEqual($("scope-rows").children.map(li => nameIn(li).textContent), ["Level 2"]);
assert.match(listRow("Level 2").textContent, /Sheet A-101\. Stays at 100'-0" × 80'-0"/);
assert.equal(listRow("Level 2").textContent.match(/Scope box Core/g).length, 1, "a scope box is named once");
assert.match(listRow("Level 2").textContent, /Scope box Core sets its crop\./);
assert.ok(listRow("Level 2").querySelector("label").hidden, "nothing to leave out");
assert.match(listRow("Level 1").textContent, /100'-0" × 80'-0" becomes 108'-0" × 88'-0"/);
assert.match(listRow("Key").textContent, /A legend has no crop\./);
assert.deepEqual($("view-rows").children.map(li => li.className), ["ca-sheet", "ca-row", "ca-row"]);
assert.equal(note(), "Expands 1 crop by 1/2\" on the sheet. 2 views stay as they are. Show why. One Undo takes it all back.");
assert.equal(label(), "Change 1 crop");
tap($("btn-why")); assert.equal(document.activeElement, $("views-title")); assert.ok($("views-title").scrolled);
await act($("chk-detach"));
assert.equal(settings().detach, true); assert.equal($("chk-detach").checked, true);
assert.equal(note(), "Takes 1 view off its scope box. Expands 2 crops by 1/2\" on the sheet. 1 view stays as it is. Show why. One Undo takes it all back.");
assert.equal(label(), "Change 2 crops");
assert.match(listRow("Level 2").textContent, /Scope box Core\./, "named where no reason names it");
assert.match(listRow("Level 2").textContent, /100'-0" × 80'-0" becomes 104'-0" × 84'-0"/);
assert.equal(note().match(/One Undo/g).length, 1);
''')

    def test_the_foot_says_when_a_scope_box_keeps_a_crop_or_every_crop(self):
        self.run_page(self.SETUP + r'''
await act($("chk-annotation"));
await enter("offsets-top", "1/8\"");
assert.equal(words(), "Expands 1 crop by 1/2\" on the sheet. Changes 2 annotation crops, too. 1 view on a scope box keeps its crop. 1 view stays as it is.");
await act($("chk-annotation"));
tap(tick_("Level 1")); await serve();
assert.match(words(), /^Every view/);
await act($("scope-picked"));
for (const box of $("view-list").querySelectorAll("input").filter(b => b.checked)) if (b_name(box) !== "Level 2") tap(box);
await wait(250); await serve();
assert.equal(words(), "Level 2 stays as it is. Scope box Core sets its crop.");
assert.ok(locked(run()) && !$("btn-why").hidden);
''')

    def test_a_view_can_be_left_out(self):
        self.run_page(self.SETUP + r'''
tap(tick_("Level 1"));
assert.deepEqual(asked().left_out, [idOf("Level 1")]); await serve();
assert.equal(listRow("Level 1").getAttribute("data-state"), "left-out");
assert.match(listRow("Level 1").textContent, /Left out\./);
assert.equal($("view-shown").children.filter(o => o.value === String(idOf("Level 1")))[0].textContent, "Level 1 · A-101 (left out)");
assert.equal(words().indexOf("Every view"), 0);
assert.match(words(), /left out|a reason to stay/i);
assert.ok(locked(run())); assert.ok(!drawn("ca-after"));
assert.equal($("cards").children.length, 0, "no numbers of a change that will not happen");
assert.equal($("view-why-words").textContent, "Left out, so it stays as it is.");
tap(tick_("Level 1")); assert.deepEqual(asked().left_out, []); await serve();
assert.ok(!locked(run()));
''')

    def test_the_reason_stands_above_the_canvas_and_the_name_draws_it(self):
        self.run_page(self.SETUP + r'''
await act(nameIn(listRow("Level 2")));
assert.equal(asked().shown, idOf("Level 2"));
assert.equal(nameIn(listRow("Level 2")).getAttribute("aria-current"), "true");
assert.equal($("view-why-words").textContent, "Stays as it is. Scope box Core sets its crop.");
assert.ok(drawn("ca-now") && !drawn("ca-after") && !drawn("ca-ann-after"), "drawn in ink");
tap($("btn-view-why")); assert.equal(document.activeElement, nameIn(listRow("Level 2")));
await act(nameIn(listRow("Key")));
assert.ok(shown("no-drawing") && !drawn("ca-now"));
assert.equal($("view-why-words").textContent, "Stays as it is. A legend has no crop.");
assert.equal($("view-meta").textContent, "Sheet A-101 · Legend");
''')

    def test_the_arrows_go_through_the_views_that_change_and_the_list_has_all(self):
        self.run_page(r'''
await flush();
await control("select", "Floor plans", "Details");
window.ToolMotion.toggle();
await serve("init_data"); await serve();
await enter("sides-top", "1/2\"");
assert.deepEqual($("view-shown").children.map(o => o.textContent),
  ["Key · A-101 (stays)", "Level 1 · A-101", "Level 2 · A-101 (stays)", "Notes · A-102 (stays)", "Section 1 · A-102", "Wing - Enlarged · A-102"]);
const seen = [];
for (let i = 0; i < 3; i++) { await act($("btn-next-view")); seen.push(rowNamed(model.drawing.name).name); }
assert.deepEqual(seen, ["Section 1", "Wing - Enlarged", "Level 1"]);
await act($("btn-prev-view")); assert.equal(model.drawing.name, "Wing - Enlarged");
key(board(), "]"); await serve(); assert.equal(model.drawing.name, "Level 1");
key(board(), "["); await serve(); assert.equal(model.drawing.name, "Wing - Enlarged");
choose($("view-shown"), String(idOf("Key"))); await serve();
assert.equal($("view-why-words").textContent, "Stays as it is. A legend has no crop.");
await wait(500); assert.match(lastSaid(), /^Key: /);
''')


@unittest.skipUnless(NODE, "Node required")
class DrawingTests(NodeCase):
    def test_the_drawing_is_the_models_to_scale(self):
        self.run_page(r'''
await open();
await enter("sides-top", "1/2\"");
await act($("chk-annotation"));
await enter("offsets-top", "1/4\"");
const d = model.drawing;
nearAll(corners("ca-now"), d.now);
nearAll(corners("ca-after"), d.after);
nearAll(corners("ca-ann"), d.annotation);
nearAll(corners("ca-ann-after"), d.annotation_after);
assert.equal(drawn("ca-band").getAttribute("fill-rule"), "evenodd");
const layer = node => svg().children.findIndex(group => group.contains(node));
const under = [drawn("ca-band"), drawn("ca-behind"), drawn("ca-now"), svg().querySelector("g.ca-name"), svg().querySelector("g.ca-dim")].map(layer);
assert.deepEqual(under, [0, 1, 2, 3, 4], "the tint hides no grid and no name");
assert.equal(pointsOf(drawn("ca-band")).length, 2);
assert.deepEqual(dims().filter(x => !x[2]).map(x => x.slice(0, 2)), d.moves.map(m => [m.side, m.text]));
assert.deepEqual(dims().filter(x => x[2]).map(x => x.slice(0, 2)), d.offsets.map(m => [m.side, m.text]));
assert.deepEqual(names().slice().sort(), ["1", "2", "3", "4", "5", "A", "B", "R", "Ä"].sort());
assert.equal(svg().querySelectorAll("path.ca-behind--grid").length >= 9, true);
assert.ok(shown("key-after") && shown("key-band") && shown("key-ann-after") && $("key-scale").classList.contains("ca-unseen"));
assert.match($("drawing-text").textContent, /^Level 1: crop 100'-0" × 80'-0" becomes 108'-0" × 88'-0"\. top \+4'-0"/);
''')

    def test_a_crop_that_is_no_rectangle(self):
        self.run_page(r'''
await open();
await enter("sides-top", "1/2\"");
assert.equal(corners("ca-now").length, 6); assert.equal(corners("ca-after").length, 6);
nearAll(corners("ca-after"), model.drawing.after);
assert.deepEqual(dims().filter(x => !x[2]), [["all", "+2'-0\"", false]]);
''', "shaped")

    def test_levels_that_lie_on_each_other_are_joined(self):
        self.run_page(r'''
await open();
// Two levels almost on each other: one is named at the left end of its line, the other at the right.
const named = words => svg().querySelectorAll("g.ca-name text").find(t => t.textContent === words);
assert.equal(named("Level 2 - Ceiling").getAttribute("text-anchor"), "start");
assert.equal(named("Level 2").getAttribute("text-anchor"), "end");
assert.ok(Number(named("Level 2").getAttribute("x")) > Number(named("Level 2 - Ceiling").getAttribute("x")));
''', "section")
        self.run_page(r'''
await flush(); window.ToolMotion.toggle();
await serve("init_data");
const message = waiting("preview"), reply = await python(message);
const lines = reply.result.drawing.behind, at = lines[0].lines;
reply.result.drawing.behind = ["Level 2 - Ceiling", "Level 2", "Level 2 - Steel"].map(name => ({kind: "level", name, lines: at}));
model = reply.result; await answer(message, reply.result);
assert.deepEqual(names(), ["Level 2 - Ceiling (+1 more)", "Level 2"], "three on one line: two ends, and the third joins");
const joined = svg().querySelector("g.ca-name");
assert.equal(joined.querySelector("title").textContent, "Level 2 - Ceiling, Level 2 - Steel");
''', "section")

    def test_a_view_that_is_turned_on_its_sheet_is_drawn_that_way(self):
        self.run_page(r'''
await flush();
await control("turn", "Section 1", "Clockwise");
await open();
await act($("sides-link"));
await enter("sides-top", "1/2\"");
nearAll(corners("ca-now"), model.drawing.now); nearAll(corners("ca-after"), model.drawing.after);
const box = corners("ca-now"), wide = Math.abs(box[1][0] - box[0][0]), high = Math.abs(box[2][1] - box[1][1]);
assert.ok(high > wide * 1.5, "94 by 50 feet, standing");
assert.deepEqual(dims().map(d => d[0]), ["top"]);
pointsOf(drawn("ca-behind--level")).forEach(([a, b]) => assert.ok(Math.abs(a[0] - b[0]) < 0.1 && Math.abs(a[1] - b[1]) > 10, "levels are upright"));
assert.match(listRow("Section 1").textContent, /It is turned clockwise on its sheet\. Its sides, its width and its height are those on the sheet\./);
''', "section")

    def test_a_move_too_small_to_see_is_drawn_larger_and_said(self):
        self.run_page(r'''
await open();
await act($("mode-shrink"));
await enter("sides-top", "1/64\"");
const s = scaleOf(), now = corners("ca-now"), after = corners("ca-after");
assert.ok(Math.abs(model.drawing.moves[0].by) * s < 3, "too small to see");
// Wide enough that the hatch shows between the two outlines, which cover 2.4 pixels of it.
[[1, 0], [1, 1], [0, 0]].forEach(([axis, corner]) => assert.ok(Math.abs(Math.abs(after[corner][axis] - now[corner][axis]) - 7) < 0.05, "7 pixels"));
assert.ok(!$("key-scale").classList.contains("ca-unseen"));
assert.match($("key-scale").textContent, /^Not to scale/);
await enter("sides-top", "1\"");
assert.ok($("key-scale").classList.contains("ca-unseen"));
nearAll(corners("ca-after"), model.drawing.after);
''', "section")

    def test_a_crop_that_stays_is_drawn_as_it_is(self):
        self.run_page(r'''
await open();
tap($("scope-picked")); await serve();
const boxes = $("view-list").querySelectorAll("input");
tap(boxes[3]); await wait(250); await serve();
assert.equal(asked().views.length, 2);
await enter("sides-top", "1/2\"");
const split = rowNamed("Level 1 - Split");
choose($("view-shown"), String(split.id)); await serve();
assert.equal($("view-why-words").textContent, "Stays as it is. Its crop is split into parts, which can't be moved together.");
assert.ok(drawn("ca-now") && !drawn("ca-after") && !drawn("ca-band"));
assert.equal(dims().length, 0);
''')

    def test_the_outline_travels_with_motion_on_and_the_camera_does_not(self):
        self.run_page(r'''
await open();
window.ToolMotion.toggle(); assert.ok(window.ToolMotion.allowed());
await enter("sides-top", "4'");
const gap = () => Math.abs(corners("ca-after")[0][0] - corners("ca-now")[0][0]);
assert.ok(gap() < 0.05, "it starts where the crop is");
await wait(100); const half = gap(); assert.ok(half > 0.5);
await wait(400); assert.ok(gap() > half); nearAll(corners("ca-after"), model.drawing.after);
window.ToolMotion.toggle(); assert.ok(!window.ToolMotion.allowed());
await enter("sides-top", "6'");
nearAll(corners("ca-after"), model.drawing.after);
window.ToolMotion.toggle();
await enter("sides-top", "8'");
dispatch(board(), "wheel", {deltaY: -100, deltaMode: 0, clientX: 400, clientY: 250});
nearAll(corners("ca-after"), model.drawing.after, 0.3);
''')

    def test_pan_zoom_and_show_everything(self):
        self.run_page(r'''
await open();
const fitted = corners("ca-now");
key(board(), "+"); assert.ok(corners("ca-now")[1][0] - corners("ca-now")[0][0] > fitted[1][0] - fitted[0][0]);
key(board(), "ArrowLeft"); tap($("btn-fit")); near(corners("ca-now")[0], fitted[0]);
size = [400, 300]; windowEvent("resize");
assert.ok(corners("ca-now")[1][0] - corners("ca-now")[0][0] < fitted[1][0] - fitted[0][0], "it fits the new size");
''')


@unittest.skipUnless(NODE, "Node required")
class TravelTests(NodeCase):
    def test_a_late_answer_never_replaces_a_newer_one(self):
        self.run_page(r'''
await open();
type($("sides-top"), "1'"); await wait(250);
const first = waiting("preview"), old = await python(first);
type($("sides-top"), "2'"); await wait(250);
const second = sent("preview").filter(m => !m.answered)[1];
const fresh = await python(second);
await answer(second, fresh.result);
assert.equal(words(), "Expands 1 crop by 2'-0\" on the sheet.");
await answer(first, old.result);
assert.equal(words(), "Expands 1 crop by 2'-0\" on the sheet.");
''')

    def test_a_slow_preview_says_so_in_both_places(self):
        self.run_page(r'''
await open();
await act($("measured-model"));
tap($("mode-shrink"));
await wait(399); assert.notEqual(state(), "Updating the preview…");
await wait(2); assert.equal(state(), "Updating the preview…"); assert.equal(words(), "Updating the preview…");
assert.ok(drawn("ca-now"), "the drawing stays");
await serve();
assert.notEqual(state(), "Updating the preview…");
''')

    def test_a_first_read_that_fails_can_be_tried_again(self):
        self.run_page(r'''
await flush();
await answer(waiting("init_data"), null, "Revit is busy.");
assert.equal(words(), "The views could not be read: Revit is busy.");
assert.ok(problem()); assert.equal(label(), "Try again"); assert.ok(!locked(run()));
assert.equal(state(), "Views not read");
assert.ok(reported().some(m => m.includes("init_data failed")));
tap(run()); await serve("init_data"); await serve();
assert.equal(label(), "Change crops"); assert.ok(!problem());
''')

    def test_a_preview_that_fails_keeps_the_drawing_and_offers_try_again(self):
        self.run_page(r'''
await open();
await control("away", true);
await enter("sides-top", "1'");
assert.equal(label(), "Try again"); assert.ok(problem() && !locked(run()));
assert.match(words(), /^The preview could not be made: Another project is active in Revit\./);
assert.match($("preview-problem").textContent, /^The preview is not current: /);
assert.ok(drawn("ca-now"));
assert.equal(lastSaid(), note());
await control("away", false);
tap(run()); assert.equal(sent("apply").length, 0); await serve();
assert.equal(label(), "Change 1 crop"); assert.ok(!shown("preview-problem"));
''')

    def test_a_new_change_is_said_once_and_only_what_changed(self):
        self.run_page(r'''
await open();
const before = spoken.length;
await enter("sides-top", "1'"); await wait(600);
assert.deepEqual(spoken.slice(before), [note()]);
tap($("btn-fit")); await wait(600); assert.equal(spoken.length, before + 1);
''')


@unittest.skipUnless(NODE, "Node required")
class RunTests(NodeCase):
    def test_a_run_reports_clears_the_distances_and_asks_again(self):
        self.run_page(r'''
await open();
await act($("scope-sheet"));
await act($("measured-model"));
await act($("sides-link"));
await enter("sides-top", "2'"); await enter("sides-left", "1'");
await act($("chk-detach"));
const before = sent("preview").length;
tap(run());
assert.equal(last("apply").kwargs.revision, model.revision);
assert.ok($("main-body").inert); assert.ok(locked(run()) && locked($("btn-close")));
assert.equal(words(), "Revit is making the change…"); assert.equal(state(), "Changing in Revit…");
tap(run()); tap($("btn-close")); assert.equal(sent("apply").length, 1);
windowEvent(NS + ":close-request", {cancelable: true}); nothingWaits("close_window");
await serve("apply");
assert.ok(shown("result"));
assert.equal($("result-title").textContent, "Done");
assert.equal($("result-summary").textContent, "Changed 2 views.");
assert.match($("result-list").textContent, /Level 1.*101'-0" × 82'-0".*Level 2.*off scope box Core/);
assert.ok(!$("main-body").inert && !locked($("btn-close")));
assert.equal(document.activeElement, $("result"), "not the button that runs by itself");
assert.equal(sent("preview").length, before + 1);
assert.deepEqual(settings().sides, {top: "", bottom: "", left: "", right: ""});
assert.equal(settings().mode, "expand"); assert.equal(settings().measured, "model"); assert.equal(settings().linked, false);
assert.equal(settings().detach, false);
assert.equal($("sides-top").value, "");
await serve();
assert.equal(state(), "Changed");
assert.equal(note(), "Changed 2 views. The distances are cleared.", "after a run the foot says only how it went");
assert.ok(locked(run()));
await act($("btn-next-view"));
assert.equal(note(), "Changed 2 views. The distances are cleared.", "drawing another view is no change");
assert.equal(state(), "Changed");
let copied = "";
navigator.clipboard = {writeText: text => { copied = text; return Promise.resolve(); }};
tap($("btn-copy")); await flush();
assert.match(copied, /^Bulk Crop Adjust\nDone\nChanged 2 views\./);
await enter("sides-top", "1'");
assert.ok(shown("result"), "the next change does not wipe the report");
tap($("btn-dismiss")); assert.ok(!shown("result")); assert.equal(document.activeElement, $("sides-top"));
''')

    def test_a_partial_run_lists_what_revit_refused(self):
        self.run_page(r'''
await open();
await enter("sides-top", "1/2\"");
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Partly changed");
assert.match($("result-list").textContent, /Section 1.*Revit would not change it \(The view is locked\)\./);
assert.equal(document.body.getAttribute("data-state"), "partial");
await serve();
assert.equal(note(), "Changed 1 view; 1 stays as it was. The report says why. The distances are cleared.");
assert.equal(state(), "Partly changed", "the header says what the report's title says");
''', "refuses")

    def test_a_run_that_changes_nothing_keeps_the_distances_and_escape_still_asks(self):
        self.run_page(r'''
await open();
await enter("sides-top", "1/2\"");
tap(tick_("Level 1")); await serve();
tap(run()); await serve("apply"); await serve();
assert.equal($("result-title").textContent, "Nothing was changed");
assert.equal(state(), "Nothing was changed", "the header says what the report's title says");
assert.equal(note(), "Nothing was changed. The report says why.");
assert.equal(settings().sides.top, "1/2\"");
moveFocus(document.body);
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented);
assert.ok(document.body.querySelector(".ws-dialog"));
''', "refuses")

    def test_a_changed_project_writes_nothing_and_is_not_an_error(self):
        self.run_page(r'''
await open();
await enter("sides-top", "1/2\"");
await control("set_crop", "Level 1", [-10, -10, 95, 70]);
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Nothing was written");
assert.match($("result-summary").textContent, /^The project changed since the preview, so nothing was written\./);
assert.match($("result-list").textContent, /Level 1.*Its crop is not what it was/);
assert.ok(!problem() && document.body.getAttribute("data-state") === "ready");
assert.equal(settings().sides.top, "1/2\"", "the distances stay");
await serve();
assert.match(words(), /^Nothing was written, because the project changed\./);
assert.equal(state(), "Project changed");
assert.ok(!locked(run()));
assert.match($("cards").textContent, /Was 105'-0"/);
''')

    def test_a_run_that_fails_says_so_keeps_the_distances_and_asks_again(self):
        self.run_page(r'''
await open();
await enter("sides-top", "1/2\"");
await control("away", true);
tap(run()); await serve("apply");
assert.ok(!$("main-body").inert);
assert.match(lastSaid(), /^Nothing was changed: Another project is active/);
await serve();
assert.match(words(), /^The preview could not be made: Another project is active/);
assert.equal(settings().sides.top, "1/2\"");
await control("away", false);
tap(run()); await serve();
assert.ok(!problem());
''')


# The boxes of the drawing's words, measured as the drawing measures them.
BOXES = r'''
const boxOf = t => { const words = t.textContent, width = words.length * 7.2 + 4, x = Number(t.getAttribute("x")), y = Number(t.getAttribute("y"));
  const anchor = t.getAttribute("text-anchor"), left = anchor === "end" ? x - width : anchor === "middle" ? x - width / 2 : x;
  return [left, y - 11, left + width, y + 3]; };
const hit = (a, b) => a[0] < b[2] - 0.05 && b[0] < a[2] - 0.05 && a[1] < b[3] - 0.05 && b[1] < a[3] - 0.05;
function clearOfEachOther(where) {
  const all = svg().querySelectorAll("g.ca-name text").concat(svg().querySelectorAll("g.ca-dim text"));
  all.forEach((a, i) => all.slice(i + 1).forEach(b => assert.ok(!hit(boxOf(a), boxOf(b)), where + ": " + a.textContent + " lies on " + b.textContent)));
  svg().querySelectorAll("g.ca-dim text").forEach(t => { const box = boxOf(t);
    assert.ok(box[0] >= 0 && box[1] >= 0 && box[2] <= size[0] && box[3] <= size[1], where + ": " + t.textContent + " is off the drawing " + box); });
}
const ends = path => path.getAttribute("d").slice(1).split("L").map(p => p.split(" ").map(Number));
async function only(name) {
  tap($("scope-picked")); await serve();
  tap($("btn-clear-views")); await serve();
  tap($("view-list").querySelectorAll("input").filter(box => b_name(box) === name)[0]); await wait(250); await serve();
}
'''


@unittest.skipUnless(NODE, "Node required")
class LabelTests(NodeCase):
    def test_no_words_lie_on_each_other_on_a_long_low_elevation(self):
        for width, height in ((320, 240), (835, 325)):
            with self.subTest(width=width):
                self.run_page(BOXES + r'''
size = [WIDTH, HEIGHT];
await open();
windowEvent("resize");
await only("East");
await enter("sides-top", "1/2\"");
clearOfEachOther("expand");
assert.equal(dims().length, 4);
await act($("chk-annotation"));
await enter("offsets-top", "1/4\"");
assert.equal(dims().length, 8);
clearOfEachOther("with the annotation crop");
await act($("mode-shrink"));
clearOfEachOther("shrink");
'''.replace("WIDTH", str(width)).replace("HEIGHT", str(height)))

    def test_words_with_no_room_go_outside_the_annotation_crop_with_a_line(self):
        self.run_page(BOXES + r'''
size = [320, 240];
await open();
windowEvent("resize");
await only("East");
await enter("sides-top", "1/2\"");
const leaders = svg().querySelectorAll("path.ca-leader");
assert.ok(leaders.length, "there is no room for every side of a crop this low");
const ann = corners("ca-ann"), xs = ann.map(p => p[0]), ys = ann.map(p => p[1]);
const round = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
leaders.forEach(line => {
  const words = line.parentNode.querySelector("text");
  assert.ok(!hit(boxOf(words), round), words.textContent + " is outside the annotation crop");
  const [from, to] = ends(line), box = boxOf(words);
  assert.ok(to[0] >= box[0] - 0.1 && to[0] <= box[2] + 0.1 && to[1] >= box[1] - 0.1 && to[1] <= box[3] + 0.1, "the line ends at the words");
  assert.ok(Math.hypot(to[0] - from[0], to[1] - from[1]) < 130, "a short line");
});
''')

    def test_a_dimension_does_not_lie_on_a_grid(self):
        self.run_page(BOXES + r'''
size = [835, 325];
await open();
windowEvent("resize");
await enter("sides-top", "1/2\"");
const grids = svg().querySelectorAll("path.ca-behind--grid").map(ends);
svg().querySelectorAll("g.ca-dim").forEach(group => {
  const [a, b] = ends(group.querySelector("path")), upright = Math.abs(a[0] - b[0]) < Math.abs(a[1] - b[1]), axis = upright ? 0 : 1;
  grids.filter(line => Math.abs(line[0][axis] - line[line.length - 1][axis]) < 1)
    .forEach(line => assert.ok(Math.abs(line[0][axis] - a[axis]) >= 5, group.getAttribute("data-side") + " lies on a grid at " + line[0][axis]));
});
clearOfEachOther("the first screen");
''')

    def test_joined_names_never_run_into_each_other(self):
        self.run_page(BOXES + r'''
size = [835, 385];
await open();
windowEvent("resize");
await enter("sides-top", "2");
assert.ok(names().some(words => words.includes("more)")), "grids this close share a name");
clearOfEachOther("far out");
''')

    def test_what_changes_is_hatched_in_the_drawing_and_in_the_key(self):
        files = rendered()
        self.assertIn('fill="url(#ca-hatch-key)"', files["tool.html"])
        for drawing, key in (("ca-hatch", "ca-key-hatch"), ("ca-hatch-ground", "ca-key-ground")):
            rule = lambda name, file: re.search(r"^\.%s \{ ([^}]*) \}" % name, files[file], re.M).group(1)
            self.assertEqual(rule(drawing, "crop-drawing.css"), rule(key, "tool.css"), "the key draws it the same way")
        self.run_page(r'''
await open();
await enter("sides-top", "1/2\"");
assert.equal(drawn("ca-band").getAttribute("fill"), "url(#ca-hatch)");
const pattern = svg().querySelector("pattern");
assert.equal(pattern.getAttribute("id"), "ca-hatch");
assert.ok(pattern.querySelector("path.ca-hatch") && pattern.querySelector("rect.ca-hatch-ground"));
''')


@unittest.skipUnless(NODE, "Node required")
class ReviewTests(NodeCase):
    def test_a_distance_in_the_building_measured_on_the_sheet_is_warned_about_once(self):
        self.run_page(r'''
await open();
assert.ok(!shown("far-words") && !shown("note-far"));
const said = () => spoken.filter(w => w.includes("choose In the model")).length;
await enter("sides-top", "2"); await wait(600);
assert.ok(model.far);
assert.equal($("far-words").textContent, model.far); assert.ok(shown("far-words"));
assert.equal(note(), "Expands 1 crop by 2'-0\" on the sheet. " + model.far + " One Undo takes it all back.");
assert.ok(!locked(run()), "it locks nothing");
assert.equal(said(), 1);
assert.match(lastSaid(), /choose In the model\. One Undo takes it all back\.$/);
await enter("sides-top", "3"); await wait(600);
assert.equal(said(), 1, "said when it appears, not with every change");
assert.match(lastSaid(), /^Expands 1 crop by 3'-0"/);
assert.doesNotMatch(lastSaid(), /choose In the model/);
await act($("measured-model")); await wait(600);
assert.ok(!shown("far-words") && !shown("note-far"));
await act($("measured-sheet")); await wait(600);
assert.equal(said(), 2, "and again when it comes back");
''')

    def test_an_active_view_that_cant_be_chosen_says_why_and_is_looked_at_again(self):
        self.run_page(r'''
await open();
assert.equal($("scope-here").textContent, "Site, the active view: its crop is off. Turn on Crop View, then come back.");
assert.ok(shown("scope-here") && shown("picker"), "also when nothing is chosen");
windowEvent("blur"); windowEvent("focus"); await serve("init_data"); await serve();
assert.ok(shown("scope-here") && $("scope-active").disabled, "nothing was turned on");
await control("set_crop_on", "Site");
windowEvent("blur"); windowEvent("focus"); await serve("init_data"); await serve();
assert.ok(!shown("scope-here")); assert.ok(!$("scope-active").disabled);
assert.equal(scope(), "active"); assert.equal($("view-name").textContent, "Site");
const reads = sent("init_data").length;
windowEvent("blur"); windowEvent("focus"); await serve();
assert.equal(sent("init_data").length, reads, "no need to read again");
''', "nothing")

    def test_the_list_is_one_stop_with_the_arrows_inside(self):
        self.run_page(ListTests.SETUP + r'''
const stops = () => allRows().flatMap(li => li.querySelectorAll("button,input")).filter(el => el.tabIndex === 0);
const names = () => allRows().map(li => nameIn(li).textContent);
assert.equal(stops().length, 1, "one stop for the whole list");
assert.equal(stops()[0], nameIn(listRow("Level 1")), "the view that is drawn");
assert.deepEqual(names(), ["Level 2", "Key", "Level 1"].sort((a, b) => names().indexOf(a) - names().indexOf(b)));
const first = names()[0], last = names()[names().length - 1];
const down = key(nameIn(listRow(first)), "End"); assert.ok(down.defaultPrevented);
assert.equal(document.activeElement, nameIn(listRow(last))); assert.deepEqual(stops(), [nameIn(listRow(last))]);
key(document.activeElement, "ArrowDown"); assert.equal(document.activeElement, nameIn(listRow(last)), "the end is the end");
key(document.activeElement, "Home"); assert.equal(document.activeElement, nameIn(listRow(first)));
key(document.activeElement, "ArrowDown"); assert.equal(document.activeElement, nameIn(listRow(names()[1])));
key(document.activeElement, "ArrowUp"); assert.equal(document.activeElement, nameIn(listRow(first)));

const one = nameIn(listRow("Level 1"));
assert.equal(one.getAttribute("aria-label"), "Level 1. 100'-0\" × 80'-0\" becomes 108'-0\" × 88'-0\".");
assert.ok(key(one, " ").defaultPrevented);
assert.deepEqual(asked().left_out, [idOf("Level 1")]); await serve();
assert.match(one.getAttribute("aria-label"), /^Level 1\. .*Left out\.$/);
assert.equal(document.activeElement, one, "the keyboard stays on the row");
key(one, " "); assert.deepEqual(asked().left_out, []); await serve();
assert.ok(dispatch(one, "keyup", {key: " "}).defaultPrevented, "Space presses no button on the way up");

const two = nameIn(listRow("Level 2"));
assert.match(two.getAttribute("aria-label"), /^Level 2\. .*Stays at .* Scope box Core sets its crop\.$/);
const before = sent("preview").length;
key(two, " "); assert.equal(sent("preview").length, before, "nothing to leave out");
assert.ok(key(two, "Enter").defaultPrevented);
assert.equal(asked().shown, idOf("Level 2")); await serve();
assert.equal(two.getAttribute("aria-current"), "true");
assert.deepEqual(stops(), [two]);
assert.ok(!key(two, "Home", {ctrlKey: true}).defaultPrevented);
''')

    def test_the_list_and_its_heading_in_a_narrow_window(self):
        page = rendered()["tool.html"]
        box = page.index('id="list-scroll"')
        self.assertLess(page.index('id="views-title"'), box)
        self.assertLess(page.index('id="views-count"'), box)
        self.assertLess(box, page.index('id="scope-rows"'))
        self.assertRegex(page, r'id="scope-names" aria-label="Views in scope"')
        css = rendered()["tool.css"]
        self.assertRegex(css, r"\.ca \.ca-preview \{ position: relative;", "what is for a screen reader alone stays in the pane")
        narrow = css[css.index("@media (max-width: 760px) {"):]
        self.assertRegex(narrow, r"\.ca-list \{ max-height: 60vh; overflow: auto; \}")
        self.run_page(r'''
assert.deepEqual($("main-body").children.map(c => c.id), ["preview-pane", "control-rail", "pane-divider"], "the drawing first");
''', before="narrow = true;")

    def test_enter_in_a_box_goes_to_the_button_and_does_not_press_it(self):
        self.run_page(r'''
await open();
await enter("sides-top", "1/2\"");
assert.ok(!locked(run()));
assert.ok(key($("sides-top"), "Enter").defaultPrevented);
assert.equal(document.activeElement, run()); nothingWaits("apply");
assert.ok(dispatch(run(), "keydown", {key: "Enter", repeat: true}).defaultPrevented, "a held Enter presses nothing");
assert.ok(!dispatch(run(), "keydown", {key: "Enter", repeat: false}).defaultPrevented);
type($("sides-top"), "wide"); key($("sides-top"), "Enter");
await wait(250); await serve();
assert.ok(shown("error-sides-top"), "the mistake is said at once");
''')

    def test_linked_boxes_are_no_stops_for_tab(self):
        self.run_page(r'''
await open();
const stop = side => $("sides-" + side).tabIndex;
assert.deepEqual(["top", "left", "right", "bottom"].map(stop), [0, -1, -1, -1]);
await act($("sides-link"));
assert.deepEqual(["top", "left", "right", "bottom"].map(stop), [0, 0, 0, 0]);
''')

    def test_the_start_of_a_run_is_said_and_the_window_dims(self):
        self.assertRegex(rendered()["tool.css"], r"#main-body\[inert\]\s*\{[^}]*opacity")
        self.run_page(r'''
await open();
await enter("sides-top", "1/2\"");
tap(run());
assert.equal(lastSaid(), "Revit is making the change."); assert.ok($("main-body").inert);
await serve("apply"); await serve();
''')

    def test_the_button_counts_views_when_they_and_the_crops_differ(self):
        self.run_page(ListTests.SETUP + r'''
assert.equal(label(), "Change 1 crop");
await act($("chk-annotation"));
await enter("offsets-top", "1/8\"");
assert.equal(model.views.filter(v => v.state === "changes" && v.after).length, 1);
assert.equal(label(), "Change 2 views", "one view changes its annotation crop alone");
''')

    def test_the_link_in_the_foot_says_where_it_goes(self):
        self.run_page(r'''
await open();
await act($("scope-sheet"));
await enter("sides-top", "1/2\"");
assert.equal($("btn-why").textContent, "Show why");
tap(tick_("Level 1")); await serve();
assert.equal($("btn-why").textContent, "Show why", "a view still stays for a reason");
''')
        self.run_page(r'''
await open();
tap($("scope-picked")); await serve();
tap($("btn-clear-views")); await serve();
for (const name of ["Level 1", "Level 2"]) tap($("view-list").querySelectorAll("input").filter(box => b_name(box) === name)[0]);
await wait(250); await serve();
await enter("sides-top", "1/2\"");
await act($("chk-detach"));
assert.equal(words(), "Takes 1 view off its scope box. Expands 2 crops by 1/2\" on the sheet.");
assert.equal($("btn-why").textContent, "Show the list", "nothing stays");
assert.ok(shown("btn-why"));
tap(tick_("Level 2")); await serve();
tap(tick_("Level 1")); await serve();
assert.equal(words(), "Every view that could change is left out. Check one in the list.");
assert.equal($("btn-why").textContent, "Show the list");
''')

    def test_the_picker_and_the_scopes_use_the_words_of_grid_bubbles(self):
        page = rendered()["tool.html"]
        for words in ("<span>On its sheet</span>", "<span>Picked only</span>", ">Pick all</button>", ">List of views</button>",
                      "An empty box keeps the width or the height as it is."):
            self.assertIn(words, page)
        self.assertRegex(rendered()["tool.css"], r"\.ws-segment label span \{ white-space: nowrap")
        self.run_page(r'''
await open();
assert.ok($("scopes").classList.contains("ca-four"), "selected, active, its sheet and picked");
assert.equal($("scopes").style["--col"], "0"); assert.equal($("scopes").style["--row"], "0");
tap($("scope-picked")); await serve();
assert.equal($("scopes").style["--col"], "1"); assert.equal($("scopes").style["--row"], "1");
''', "refuses")
        self.run_page(r'''
await open();
assert.ok(!$("scopes").classList.contains("ca-four"));
''')

    def test_a_number_in_the_search_is_a_whole_number(self):
        self.run_page(r'''
await open();
tap($("scope-picked")); await serve();
const found = () => $("view-list").children.filter(c => !c.hidden).map(c => c.textContent);
type($("view-search"), "level 1"); assert.equal(found().length, 5, "1 is 01, and not 10 or 21");
assert.ok(found().every(words => words.startsWith("Level 01")));
type($("view-search"), "level 0"); assert.equal(found().length, 0);
type($("view-search"), "21 elev"); assert.equal(found().length, 1);
await wait(500); assert.equal(lastSaid(), "1 found");
''', "tower")

    def test_escape_asks_before_it_throws_changes_away(self):
        self.run_page(r'''
const escape = () => windowEvent(NS + ":escape", {cancelable: true});
const dialog = () => document.body.querySelector(".ws-dialog");
const answerWith = word => tap(dialog().querySelectorAll("button").find(b => b.textContent === word));
await open();
assert.ok(!escape().defaultPrevented, "nothing was set up: the window closes");
await enter("sides-top", "1/2\"");
assert.ok(escape().defaultPrevented);
assert.equal(dialog().querySelector(".ws-dialog__title").textContent, "Close Bulk Crop Adjust?");
assert.equal(dialog().querySelector(".ws-dialog__body").textContent, "The changes you set up have not been made.");
answerWith("Cancel"); await flush(); assert.equal(sent("close_window").length, 0);
escape(); answerWith("Close"); await flush(); assert.equal(sent("close_window").length, 1);
type($("sides-top"), "2");
assert.ok(escape().defaultPrevented, "typed and not yet shown"); answerWith("Cancel"); await flush();
await wait(250); await serve();
tap(run()); await serve("apply"); await serve();
moveFocus(document.body);
assert.ok(!escape().defaultPrevented, "it was made");
''')

    def test_what_the_window_opened_with_is_closed_without_asking(self):
        self.run_page(r'''
await flush(); window.ToolMotion.toggle();
const message = waiting("init_data"), reply = await python(message);
reply.result.settings.sides = {top: "1/2\"", bottom: "", left: "", right: ""};
init = reply.result; await answer(message, reply.result);
await serve();
assert.ok(!locked(run()), "what was used last is there already");
assert.ok(!windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented);
''')


@unittest.skipUnless(NODE, "Node required")
class WindowTests(NodeCase):
    def test_focus_back_from_revit_asks_again(self):
        self.run_page(r'''
await open();
const before = sent("preview").length;
windowEvent("focus"); assert.equal(sent("preview").length, before, "it never left");
windowEvent("blur"); await control("set_crop", "Level 1", [0, 0, 40, 40]); windowEvent("focus");
assert.equal(sent("preview").length, before + 1);
await serve();
assert.match($("cards").textContent, /40'-0"/);
windowEvent("focus"); assert.equal(sent("preview").length, before + 1);
''')

    def test_a_press_on_coming_back_from_revit(self):
        self.run_page(r'''
await open();
await enter("sides-top", "1/2\"");
windowEvent("blur"); windowEvent("focus"); tap(run());
nothingWaits("apply");
assert.equal(words(), "Looking at the project again. If nothing has changed there, Revit makes the change.");
await serve("preview");
assert.equal(sent("apply").length, 1, "nothing had changed, so one press is enough");
await serve("apply"); await serve();
await enter("sides-top", "1/2\"");
windowEvent("blur"); await control("set_crop", "Level 1", [0, 0, 40, 40]); windowEvent("focus"); tap(run());
await serve("preview");
assert.equal(sent("apply").length, 1, "something else would happen now, so it has to be looked at");
assert.match(note(), /^Check the preview, then press again\./);
type($("sides-top"), "2\""); tap(run()); await serve();
assert.equal(sent("apply").length, 1, "what was just typed has not been seen yet");
''')

    def test_a_press_on_coming_back_when_a_view_that_is_not_drawn_has_moved(self):
        self.run_page(r'''
await flush();
await control("select", "Level 1", "Section 1");
window.ToolMotion.toggle();
await serve("init_data"); await serve();
await enter("sides-top", "1/2\"");
assert.equal(model.drawing.name, "Level 1");
windowEvent("blur"); await control("set_crop", "Section 1", [4, -4, 98, 46]); windowEvent("focus"); tap(run());
await serve("preview");
assert.equal(sent("apply").length, 0, "as large as it was, and in another place");
assert.match(note(), /^Check the preview, then press again\./);
tap(run()); assert.equal(sent("apply").length, 1);
''')

    def test_a_sheet_that_shows_other_views_now(self):
        self.run_page(r'''
await open();
await act($("scope-sheet"));
assert.equal(asked().scope, "sheet");
await enter("sides-top", "1/2\"");
windowEvent("blur"); await control("show_instead", "Level 2", "East"); windowEvent("focus"); tap(run());
await serve("preview");
assert.equal(sent("apply").length, 0);
const words = "The sheet shows other views now. New: East. No longer there: Level 2.";
assert.equal($("preview-problem").textContent, words); assert.ok(spoken.includes(words));
assert.deepEqual($("scope-names").children.map(c => c.textContent), ["Level 1", "Key · stays as it is", "East"]);
assert.deepEqual(allRows().map(li => nameIn(li).textContent), ["East", "Key", "Level 1"]);
windowEvent("blur"); windowEvent("focus"); tap(run());
assert.deepEqual(asked().views, [idOf("Level 1"), idOf("Key"), idOf("East")]);
await serve("preview");
assert.equal(sent("apply").length, 1, "the new list has been seen");
await control("show_instead", "Level 1", "Level 2");
await serve("apply");
assert.equal($("result-title").textContent, "Nothing was written");
assert.match($("result-list").textContent, /Level 1.*It is no longer on the sheet\..*Level 2.*It is on the sheet now\./);
await serve();
assert.equal($("preview-problem").textContent, "The sheet shows other views now. New: Level 2. No longer there: Level 1.");
await serve();
assert.notEqual($("view-shown").value, String(idOf("Level 1")), "the view that was drawn is not there any more");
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
await enter("sides-top", "1/2\"");
tap(run());
assert.ok($("near-words").textContent.length > 0);
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.equal($("action-note").textContent.trim(), words(), "nothing of the old sentence stays"); assert.equal($("near-words").textContent, "");
assert.equal(words(), "The page stopped working while Revit was making the change. Look at the project; one Undo takes the change back. Then close this window and run the tool again.");
''')

    def test_what_went_wrong_is_still_said_after_a_look_at_revit(self):
        self.run_page(r'''
await open();
await enter("sides-top", "1/2\"");
assert.equal($("near-words").textContent, words(), "beside what is typed, for a window too low to show the foot");
tap(run()); await answer(waiting("apply"), null, "Revit said no."); await serve();
assert.equal(words(), "Nothing was changed: Revit said no.");
windowEvent("blur"); windowEvent("focus"); await serve();
assert.equal(words(), "Nothing was changed: Revit said no.");
await enter("sides-top", "1\"");
assert.doesNotMatch(words(), /Revit said no/);
''')

    def test_a_view_that_is_gone_is_said_and_dropped(self):
        self.run_page(r'''
await open();
await act($("scope-sheet"));
await control("delete_view", "Level 2");
windowEvent("blur"); windowEvent("focus"); await serve();
assert.equal($("preview-problem").textContent, "1 view is no longer in the project.");
assert.ok(spoken.includes("1 view is no longer in the project."));
assert.equal($("scope-names").children.length, 2);
assert.equal(allRows().length, 2);
''')

    def test_escape_clears_the_search_and_then_the_report(self):
        self.run_page(r'''
await open();
tap($("scope-picked")); await serve();
type($("view-search"), "level");
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented);
assert.equal($("view-search").value, "");
assert.ok(!windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented);
''')

    def test_the_window_closes_when_asked_and_a_broken_page_stops(self):
        self.run_page(r'''
await open();
tap($("btn-close")); assert.equal(sent("close_window").length, 1);
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 2);
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.equal(state(), "Stopped"); assert.ok($("main-body").inert); assert.ok(locked(run()));
assert.equal(document.activeElement, $("btn-close")); assert.match(words(), /^The page stopped working/);
assert.equal(lastSaid(), words()); assert.ok(reported().includes("boom"));
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 3);
tap(run()); nothingWaits("apply");
''')

    def test_outside_revit_it_says_so(self):
        self.run_page(r'''
assert.match(words(), /^This window needs Revit\./); assert.equal(state(), "Stopped");
''', before="delete window.chrome.webview; window.chrome = {};")

    def test_the_second_firm_runs_the_same_page(self):
        self.run_page(r'''
await open();
await enter("sides-top", "1/2\"");
tap(run()); await serve("apply"); await serve();
assert.equal($("result-title").textContent, "Done");
''', name="quillmoor")


if __name__ == "__main__":
    unittest.main()
