# SPDX-License-Identifier: MIT
"""Legend Labels' page: the generated HTML and script over a stand-in document, talking to the web kit's own bridge. The page runs
in Node, and what it asks Python is answered while it runs by the tool's real Python on the stand-in Revit, so a change on either
side of the contract shows here. The look is reviewed in a browser."""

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

from formwork_engine.adapters.legend_labels import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from formwork_engine.tokens import contrast_ratio
from tests.support import revit_labels
from tests.support.legend_labels import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "tool.js")
NODE = shutil.which("node")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- what somebody does in Revit meanwhile
def _changed(host):
    host.window.snapshot = None         # as Revit's DocumentChanged does


def _note(host, first_line):
    return [note for note in host.doc.all() if isinstance(note, revit_labels.TextNote) and note.stored
            and note.OwnerViewId == host.window.view.Id and note.lines()[0] == first_line][0]


def _kinds(host):
    return [each for each in host.doc.all() if isinstance(each, revit_labels.FamilyType)]


def say(host, part, name, value):
    host.doc.parts[part].kind.say(name, value)
    _changed(host)


def drop_param(host, name):
    for kind in _kinds(host):
        kind.says = [(each, value) for each, value in kind.says if each != name]
    _changed(host)


def add_params(host, number):
    for kind in _kinds(host):
        kind.says += [("Extra {:02d}".format(each), "x") for each in range(number)]
    _changed(host)


def unread(host, *parts):
    for part in parts:
        host.doc.parts[part].kind = None
    _changed(host)


def move_part(host, part, right, up):
    host.doc.parts[part].drag(right, up)
    _changed(host)


def delete_part(host, part):
    host.doc.elements.pop(host.doc.parts[part].Id.Value)
    _changed(host)


def group(host, first_line):
    _note(host, first_line).GroupId = revit_labels.ElementId(7)
    _changed(host)


def group_all(host):
    for note in host.doc.all():
        if isinstance(note, revit_labels.TextNote) and note.stored:
            note.GroupId = revit_labels.ElementId(7)
    _changed(host)


def stick(host, first_line):
    host.doc.stuck.add(_note(host, first_line).Id.Value)
    _changed(host)


def edit(host, first_line, words):
    _note(host, first_line)._text = words
    _changed(host)


def drag(host, first_line, right, up):
    _note(host, first_line).drag(right, up)
    _changed(host)


def pin(host, first_line):
    _note(host, first_line).Pinned = True
    _changed(host)


def stray(host, first_line):
    revit_labels.copy_of(_note(host, first_line), host.window.view, 40, 30)
    _changed(host)


def twin(host, first_line):
    """A second note for the same component, as after two people have run the tool."""
    first = _note(host, first_line)
    other = revit_labels.copy_of(first, host.window.view)
    other.stored = {key: dict(kept, uid=other.UniqueId) for key, kept in first.stored.items()}
    _changed(host)


def leader(host, first_line):
    _note(host, first_line).LeaderCount = 1
    _changed(host)


def copy_pair(host, part, first_line, right, up):
    """Somebody copies a component together with its label."""
    note = _note(host, first_line)
    revit_labels.copy_of(host.doc.parts[part], host.window.view, right, up)
    revit_labels.copy_of(note, host.window.view, right, up)
    _changed(host)


def drop_style(host, name):
    for each in [each for each in host.doc.all() if isinstance(each, revit_labels.TextNoteType) and name in (None, each._name)]:
        host.doc.elements.pop(each.Id.Value)
    _changed(host)


def away(host, yes):
    revit = sys.modules["labels_script"].revit
    if yes:
        host.was = revit.doc
        revit.doc = None
    else:
        revit.doc = host.was


CONTROLS = {function.__name__: function for function in
            (say, drop_param, add_params, unread, move_part, delete_part, group, group_all, stick, edit, drag, pin, stray, leader, twin, copy_pair,
             drop_style, away)}


# ---------------------------------------------------------------- the page in Node, Python beside it
BROWSER = r'''
window.matchMedia = () => ({matches: false, addEventListener() {}});
const animated = [];
El.prototype.getAnimations = function () { return []; };
El.prototype.animate = function (frames) { animated.push({el: this, frames}); return {cancel() {}}; };
document.getAnimations = () => [];
document.dispatchEvent = event => { document.on.filter(l => l.name === event.type).forEach(l => l.fn(event)); return true; };
'''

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
  const box = el.tagName === "input" && el.type === "checkbox";
  if (!box) return dispatch(el, "click");
  el.checked = !el.checked;
  dispatch(el, "click");
  dispatch(el, "change");
}
function choose(el, value) { moveFocus(el); el.value = value; dispatch(el, "change"); }
function type(el, value) { moveFocus(el); el.value = value; dispatch(el, "input"); }
const act = async el => { tap(el); await serve(); };
const key = (el, name) => { moveFocus(el); keyboard = true;
  return dispatch(el, "keydown", {key: name, shiftKey: false, ctrlKey: false, altKey: false, metaKey: false, repeat: false}); };
function windowEvent(type, props) {
  const event = Object.assign({type, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; },
    stopImmediatePropagation() {}, stopPropagation() {}}, props);
  window.dispatchEvent(event);
  return event;
}
const comeBack = () => { windowEvent("blur"); windowEvent("focus"); };
const escape = () => windowEvent(NS + ":escape", {cancelable: true});

const spoken = [];
const announce = window[NS + "ui"].announce;
window[NS + "ui"].announce = words => { spoken.push(words); announce(words); };
const reported = () => sent("client_error").map(m => m.kwargs.message);

const run = () => $("btn-apply"), label = () => $("apply-label").textContent, note = () => $("action-note").textContent;
const state = () => $("tool-state").textContent;
const locked = el => el.getAttribute("aria-disabled") === "true";
const problem = () => $("foot").classList.contains("problem");
const shown = id => !$(id).hidden;
const asked = () => clone(last("preview").kwargs.state);

const paramItems = () => $("param-list").children;
const paramNames = () => paramItems().filter(li => !li.hidden).map(li => li.querySelector(".ll-param__name").textContent);
const paramItem = name => paramItems().find(li => li.querySelector(".ll-param__name").textContent === name);
const param = name => paramItem(name).querySelector("input");
const values = name => { const badge = paramItem(name).querySelector(".ll-values"); return [badge.textContent, badge.getAttribute("data-tone")]; };
const tabStops = () => paramItems().filter(li => !li.hidden && li.querySelector("input").tabIndex === 0).length;
const orderRows = () => $("order-list").children;
const order = () => orderRows().map(row => row.querySelector(".ll-line-row__name").textContent);
const orderRow = name => orderRows().find(row => row.querySelector(".ll-line-row__name").textContent === name);
const part = (name, which) => which === "style" ? orderRow(name).querySelector("select") : orderRow(name).querySelector(".ll-icon--" + which);
const isGone = name => !orderRow(name).querySelector(".ll-line-row__gone").hidden;
const cards = () => $("cards").children;
const cardName = card => card.querySelector(".ll-card__name").textContent + " / " + card.querySelector(".ll-card__detail").textContent;
const cardOf = (name, detail = "Front") => cards().find(card => card.querySelector(".ll-card__name").textContent.startsWith(name)
  && card.querySelector(".ll-card__detail").textContent === detail);
const linesOf = card => card.querySelector(".ll-lines").children.map(li => li.querySelector(".ll-line__text").textContent);
const quiet = id => $(id).hidden ? "" : $(id).textContent;
const about = () => quiet("about"), copiedWords = () => quiet("copied-words");
const tones = card => card.querySelector(".ll-remarks").children.map(li => li.getAttribute("data-tone"));
const reread = async () => { tap($("btn-read")); await serve("init_data"); await serve(); };
const runNow = async () => { tap(run()); await serve("apply"); await serve(); };
const badge = card => { const pill = card.querySelector(".ll-badge"); return pill.hidden ? "" : pill.textContent; };
const remarks = card => card.querySelector(".ll-remarks").children.map(li => li.textContent);
const groups = id => $(id).querySelectorAll(".ll-group").map(box => [box.querySelector(".ll-group__why").textContent,
  box.querySelectorAll("li").map(li => li.textContent)]);
const spots = () => $("pad").querySelectorAll("button");
const spot = name => spots().find(b => b.getAttribute("aria-label") === name);
const chosenSpot = () => spots().filter(b => b.getAttribute("aria-checked") === "true").map(b => b.getAttribute("aria-label"));
const styleUid = name => $("style").querySelectorAll("option").find(o => o.textContent === name).value;
const dialog = () => document.querySelector(".ws-dialog");
const dialogButtons = () => dialog().querySelectorAll("button");

// Motion off, so that nothing is on its way while the test looks.
const open = async () => { window.ToolMotion.toggle(); await flush(); await serve("init_data"); await serve(); };
const check = async (...names) => { for (const name of names) await act(param(name)); };
const UNDO = " One Undo takes it all back.";
const DOORS = ["Single Flush : 36\" x 84\" / Front", "Single Glass : 36\" x 96\" / Front", "Double Flush : 72\" x 84\" / Front",
  "Single Flush : 36\" x 84\" / Floor Plan", "Fixed : 48\" x 60\" / Front"];
const ALL = ["Cost", "Description", "Fire Rating", "Height", "Manufacturer", "Type Comments", "Type Mark", "Width"];
const DASH = "—";
const MISSING = "Where a type doesn't have a parameter, its label has no line for it.", DASHED = "A dash is written where a type has no value.";
const WORDS_STAY = "The words stay. Its place or text style changes.";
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
            before, kit["bridge.js"], kit["tool-ui.js"], kit["motion.js"], files["tool.js"],
            HELPERS,
            "(async () => {", body, "})().then(() => process.exit(0), error => { console.error(error); process.exit(1); });",
        ))
        host = PreviewHost(profile(name), query)
        try:
            with tempfile.TemporaryDirectory(prefix="ll-page-") as folder:
                script = Path(folder, "page.js")
                script.write_text(code, encoding="utf-8")
                errors = Path(folder, "errors.txt")
                said = []
                with errors.open("w", encoding="utf-8") as log:
                    process = subprocess.Popen([NODE, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                               encoding="utf-8")
                    stop = threading.Timer(120, process.kill)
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
    def test_the_page_is_neutral_licensed_and_offline_for_both_profiles(self):
        for name in PROFILES:
            files = rendered(name)
            with self.subTest(profile=name):
                diags = Diagnostics()
                check_outputs([text_file("page/" + file, content, TOOL.surface) for file, content in files.items()], diags)
                self.assertFalse(diags.has_errors, diags.items)
            for file, content in files.items():
                with self.subTest(profile=name, file=file):
                    self.assertIn("SPDX-License-Identifier: GPL-3.0-only", content[:400])
                    self.assertNotRegex(content, r"(?i)rgdt|rockwell|\brg-")
                    self.assertNotRegex(content, r"\{\{")
                    self.assertNotIn("—", content, "the blank value's dash comes from Python")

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
        for part in ('class="ws-header"', 'class="ws-wordmark"', 'class="ws-motion"', 'data-usage="reusable"', "ws-divider",
                     "ws-actions", "ws-search", "ws-preview", "ws-check", "/bridge.js", "/tool-ui.js", "/motion.js", "/workspace.css",
                     'role="radiogroup"'):
            self.assertIn(part, page)
        steps = re.findall(r'<span class="ws-step__index"[^>]*>', page)
        self.assertEqual(len(steps), 3)
        for step in steps:
            self.assertIn('aria-hidden="true"', step)

    def test_nothing_is_built_from_markup_or_asked_with_a_native_box(self):
        script = rendered()["tool.js"]
        self.assertNotRegex(script, r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\b(confirm|alert|prompt)\(")
        self.assertNotRegex(script, r"=>|\bconst |\blet ")
        self.assertIn('"use strict"', script)

    def test_text_is_never_under_12px_and_colors_come_from_tokens(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            with self.subTest(profile=name):
                self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
                for size in re.findall(r"font(?:-size)?:[^;{}]*?\b(\d+(?:\.\d+)?)px", css):
                    self.assertGreaterEqual(float(size), 12, size)
                self.assertIn("forced-colors", css)
                for selector in re.findall(r"^\.([\w-]+)", css, flags=re.M):
                    self.assertRegex(selector, r"^(ll|ws)(-|$)")
            sizes = re.findall(r"--%s-font-size-[\w-]+: (\d+(?:\.\d+)?)px" % name, assets(name)["tool.css"])
            self.assertGreaterEqual(min(map(float, sizes)), 12)

    def test_the_tones_show_on_the_card_and_differ_by_more_than_color(self):
        for name in PROFILES:
            tokens = profile(name).tokens
            for tone in ("color.status.warning.fg", "color.status.success.fg", "color.text.primary"):
                with self.subTest(profile=name, tone=tone):
                    for behind in ("color.surface.card", "color.surface.sunken"):
                        self.assertGreaterEqual(contrast_ratio(tokens.color(tone), tokens.color(behind)), 3)
        css = rendered()["tool.css"]
        for selector, shape in ((r'\.ll-values\[data-tone="all"\]', "double"), (r'\.ll-values\[data-tone="none"\]', "dotted"), (r'\.ll-badge\[data-tone="same"\]', "double"),
                                (r'\.ll-badge\[data-tone="update"\]', "border-left-width"), (r'\.ll-remarks li\[data-tone="warn"\]', "dashed"),
                                (r'\.ll-group\[data-tone="warn"\]', "dashed")):
            with self.subTest(selector=selector):
                self.assertRegex(css, selector + r" \{[^}]*" + shape)

    @unittest.skipUnless(NODE, "Node required")
    def test_the_script_parses_for_both_profiles(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                result = subprocess.run([NODE, "--check", "-"], input=rendered(name)["tool.js"], capture_output=True, text=True,
                                        encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(NODE, "Node required")
class FirstScreenTests(NodeCase):
    def test_a_legend_without_labels(self):
        self.run_page(r'''
assert.ok(locked(run())); assert.equal(note(), "Reading the project…"); assert.ok($("main-body").inert);
assert.equal(state(), "Reading the project…");
await flush();
assert.deepEqual(last("init_data").kwargs, {});
await serve("init_data");
assert.deepEqual(asked(), {names: [], with_names: false, position: "Bottom Left", style: asked().style, styles: null, remove_old: true});
assert.ok(asked().style);
await serve();
assert.ok(!$("main-body").inert);
assert.deepEqual(paramNames(), ALL);
assert.deepEqual(values("Type Mark"), ["5 of 5", "all"]);
assert.deepEqual(values("Fire Rating"), ["2 of 5", "some"]);
assert.deepEqual(values("Cost"), ["no values", "none"]);
assert.equal($("pick-count").textContent, "0 checked · 8 listed");
assert.equal(orderRows().length, 0); assert.ok(shown("order-empty")); assert.ok(!shown("order-words"));
assert.ok(!$("with-names").checked && !$("per-line").checked); assert.ok(shown("style-field"));
assert.equal($("style").value, styleUid("3/32\" Arial"));
assert.deepEqual($("style").querySelectorAll("option").map(o => o.textContent), ["1/16\" Arial", "1/8\" Arial Bold", "3/32\" Arial"]);
assert.deepEqual(spots().map(b => b.getAttribute("aria-label")), ["Above, left", "Above, center", "Above, right", "Below, left", "Below, center", "Below, right"]);
assert.deepEqual(chosenSpot(), ["Below, left"]);
assert.equal($("distance-words"), null); assert.doesNotMatch(document.body.textContent, /0\.24/);
assert.equal(cards().length, 0); assert.ok(!shown("rest") && !shown("old") && !shown("strays") && !shown("btn-held") && !shown("btn-old"));
assert.equal($("preview-empty").textContent, "Check a parameter to see the labels here before anything is written.");
assert.equal($("sum").textContent, "");
assert.equal(note(), "Check at least one parameter."); assert.ok(locked(run()) && !problem());
assert.equal(label(), "Write labels"); assert.equal(state(), "Nothing chosen");
assert.equal(run().getAttribute("aria-describedby"), "action-note");
assert.equal(spoken.filter(w => w.startsWith("Preview ready.")).length, 1);
''')

    def test_labels_of_an_earlier_run(self):
        self.run_page(r'''
await open();
assert.deepEqual(order(), ["Type Mark", "Fire Rating", "Description"]);
assert.ok(param("Type Mark").checked && !param("Width").checked);
assert.deepEqual(cards().map(cardName), DOORS.slice(0, 4), "the window is gone");
assert.deepEqual(cards().map(badge), ["Up to date", "Update", "Update", "Up to date"]);
assert.deepEqual(linesOf(cardOf("Single Glass")), ["D2", "60 min", "Narrow stile"]);
assert.equal($("sum").textContent, "4 of 4 components get a label.");
assert.equal(label(), "Update 2 labels"); assert.ok(!locked(run()));
assert.equal(note(), "Updates 2 labels and removes 1 old label. Replaces 1 label that was edited in Revit." + UNDO);
assert.equal($("btn-old").textContent, "1 old label to remove: see");
assert.deepEqual(groups("old"), [["Its component is gone.", ["W1 " + DASH]]]);
assert.ok($("remove-old").checked);
assert.equal(state(), "Nothing written yet");
''', "again")

    def test_a_duplicated_legend_a_held_label_and_a_revit_that_refuses(self):
        self.run_page(r'''
await open();
assert.equal(cards().length, 5);
assert.deepEqual(new Set(cards().map(badge)), new Set(["Update"]));
assert.equal(copiedWords(), "These labels came with a copy of the legend. The tool takes them over.");
for (const card of cards()) assert.deepEqual(remarks(card), [], cardName(card));
assert.equal(label(), "Update 5 labels");
''', "copied")
        self.run_page(r'''
await open();
assert.equal(cards().length, 4);
assert.deepEqual(groups("rest"), [["Can't be written now. Its label is in a group. Ungroup it first.", ["Double Flush : 72\" x 84\" (Front)"]]]);
assert.equal($("btn-held").textContent, "1 can't be written: see why");
assert.equal($("sum").textContent, "4 of 5 components get a label.");
tap($("btn-held")); assert.equal(document.activeElement, $("rest")); assert.ok($("rest").scrolled);
assert.equal(label(), "Update 1 label");
''', "held")
        self.run_page(r'''
await open();
assert.equal(label(), "Update 2 labels"); assert.ok(!locked(run()));
''', "refuses")

    def test_sixty_components_and_blank_values(self):
        self.run_page(r'''
await open();
await check("Type Mark");
assert.equal(cards().length, 60);
assert.equal(note(), "Adds 60 labels." + UNDO);
assert.equal($("sum").textContent, "60 of 60 components get a label.");
''', "many")
        self.run_page(r'''
await open();
assert.deepEqual(values("Type Mark"), ["no values", "none"]);
assert.equal(note(), "No parameter has a value yet.");
assert.equal($("preview-empty").textContent, note() + " Fill them in on the types, then press “Read the legend again”.", "as the foot says it");
await check("Type Mark", "Width");
assert.equal(cards().length, 0); assert.equal($("sum").textContent, "", "the empty words say it");
assert.equal(note(), "No component has a value for these parameters."); assert.ok(locked(run()));
assert.equal(groups("rest")[0][0], "Every one of these parameters is empty.");
''', "blank")

    def test_the_second_firm_runs_the_same_page(self):
        self.run_page(r'''
await open();
await check("Type Mark");
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Done");
''', name="quillmoor")

    def test_outside_revit_it_says_so(self):
        self.run_page(r'''
assert.match(note(), /^This window needs Revit\./); assert.equal(state(), "Stopped");
''', before="delete window.chrome.webview; window.chrome = {};")


@unittest.skipUnless(NODE, "Node required")
class ParameterTests(NodeCase):
    def test_seventy_parameters_are_one_tab_stop_with_the_arrows(self):
        self.run_page(r'''
await control("add_params", 62);
await open();
assert.equal(paramNames().length, 70); assert.equal(tabStops(), 1);
const names = paramNames();
moveFocus(param(names[0]));
assert.ok(key(param(names[0]), "ArrowDown").defaultPrevented); assert.equal(document.activeElement, param(names[1]));
key(param(names[1]), "End"); assert.equal(document.activeElement, param(names[69])); assert.equal(tabStops(), 1);
key(param(names[69]), "ArrowDown"); assert.equal(document.activeElement, param(names[69]));
key(param(names[69]), "Home"); assert.equal(document.activeElement, param(names[0]));
key(param(names[0]), "ArrowUp"); assert.equal(document.activeElement, param(names[0]));
''')

    def test_search_narrows_and_says_how_many_once_typing_rests(self):
        self.run_page(r'''
await open();
type($("search"), "typ");
assert.deepEqual(paramNames(), ["Type Comments", "Type Mark"]);
assert.equal($("pick-count").textContent, "0 checked · 2 found");
await wait(499); assert.ok(!spoken.includes("2 found"));
await wait(2); assert.ok(spoken.includes("2 found"));
type($("search"), "type "); await wait(600);
assert.equal(spoken.filter(w => w === "2 found").length, 1);
type($("search"), "zzz");
assert.equal($("params-words").textContent, "No parameter matches. Try fewer letters."); assert.ok(!shown("param-list"));
await wait(500); assert.equal(spoken[spoken.length - 1], "No parameter found.");
assert.ok(escape().defaultPrevented); assert.equal($("search").value, ""); assert.equal(paramNames().length, 8);
assert.equal(tabStops(), 1); nothingWaits("close_window");
''')

    def test_checking_adds_a_line_and_unchecking_takes_it_away(self):
        self.run_page(r'''
await open();
await check("Fire Rating", "Type Mark");
assert.deepEqual(order(), ["Fire Rating", "Type Mark"]);
assert.deepEqual(asked().names, ["Fire Rating", "Type Mark"]);
assert.equal($("pick-count").textContent, "2 checked · 8 listed");
assert.ok(shown("order-words") && !shown("order-empty"));
await check("Fire Rating");
assert.deepEqual(order(), ["Type Mark"]); assert.ok(!shown("order-words"));
await act($("with-names"));
assert.equal(asked().with_names, true);
assert.deepEqual(linesOf(cardOf("Single Glass")), ["Type Mark: D2"]);
''')


@unittest.skipUnless(NODE, "Node required")
class OrderTests(NodeCase):
    def test_by_button_the_focus_stays_and_the_move_is_said(self):
        self.run_page(r'''
await open();
await check("Type Mark", "Width", "Height");
assert.ok(locked(part("Type Mark", "up")) && locked(part("Height", "down")));
moveFocus(part("Height", "up")); tap(part("Height", "up"));
assert.ok(spoken.includes("Height moved to line 2 of 3."));
assert.deepEqual(order(), ["Type Mark", "Height", "Width"]);
assert.equal(document.activeElement, part("Height", "up"));
await serve();
assert.deepEqual(asked().names, ["Type Mark", "Height", "Width"]);
assert.deepEqual(linesOf(cardOf("Single Flush")), ["D1", "7'-0\"", "3'-0\""]);
tap(part("Width", "down")); nothingWaits("preview");
tap(part("Height", "down")); await serve(); assert.deepEqual(order(), ["Type Mark", "Width", "Height"]);
''')

    def test_by_the_arrows_on_the_grip_and_one_tab_stop_for_the_list(self):
        self.run_page(r'''
await open();
await check("Type Mark", "Width", "Height");
const stops = () => orderRows().map(row => row.querySelectorAll("button").filter(b => b.tabIndex === 0).length);
assert.deepEqual(stops(), [4, 0, 0]);
moveFocus(part("Type Mark", "grip"));
assert.ok(key(part("Type Mark", "grip"), "ArrowDown").defaultPrevented);
assert.deepEqual(order(), ["Width", "Type Mark", "Height"]); assert.equal(document.activeElement, part("Type Mark", "grip"));
assert.match(part("Type Mark", "grip").getAttribute("aria-label"), /^Move Type Mark, line 2 of 3\./);
await serve();
key(part("Type Mark", "take"), "Home"); assert.equal(document.activeElement, part("Width", "take"));
assert.deepEqual(stops(), [4, 0, 0]);
key(part("Width", "take"), "End"); assert.equal(document.activeElement, part("Height", "take"));
key(part("Height", "take"), "ArrowUp"); assert.equal(document.activeElement, part("Type Mark", "take"));
nothingWaits("preview");
''')

    def test_by_drag(self):
        self.run_page(r'''
await open();
await check("Type Mark", "Width", "Height");
const data = {setData(kind, value) { this.value = value; }};
dispatch(part("Type Mark", "grip"), "dragstart", {dataTransfer: data});
assert.equal(data.value, "Type Mark");
const over = dispatch(orderRow("Height"), "dragover", {clientY: 30});
assert.ok(over.defaultPrevented && orderRow("Height").classList.contains("ll-line-row--over-bottom"));
dispatch(orderRow("Height"), "drop", {clientY: 30});
assert.deepEqual(order(), ["Width", "Height", "Type Mark"]);
assert.ok(!orderRow("Height").classList.contains("ll-line-row--over-bottom"));
await serve(); assert.deepEqual(asked().names, ["Width", "Height", "Type Mark"]);
dispatch(part("Type Mark", "grip"), "dragstart", {dataTransfer: data});
dispatch(orderRow("Width"), "drop", {clientY: 12});
assert.deepEqual(order(), ["Type Mark", "Width", "Height"]);
await serve();
assert.ok(dispatch(orderRow("Width").querySelector(".ll-line-row__name"), "dragstart", {dataTransfer: data}).defaultPrevented);
''')

    def test_taking_one_out_moves_the_focus_on(self):
        self.run_page(r'''
await open();
await check("Type Mark", "Width");
moveFocus(part("Type Mark", "take")); await act(part("Type Mark", "take"));
assert.deepEqual(order(), ["Width"]); assert.ok(!param("Type Mark").checked);
assert.equal(document.activeElement, part("Width", "take"));
await wait(500); assert.ok(spoken.some(w => w.startsWith("Type Mark taken out.")));
await act(part("Width", "take"));
assert.equal(document.activeElement, $("search")); assert.ok(shown("order-empty"));
''')

    def test_a_name_that_no_component_has_stays_in_the_order_until_it_is_taken_out(self):
        self.run_page(r'''
await open();
await control("drop_param", "Description");
tap($("btn-read")); await serve("init_data"); await serve();
assert.deepEqual(order(), ["Type Mark", "Fire Rating", "Description"]);
assert.ok(isGone("Description") && !isGone("Type Mark"));
assert.ok(!paramNames().includes("Description"));
assert.match(part("Description", "take").getAttribute("aria-label"), /not on any component now/);
assert.ok(about().startsWith(MISSING)); assert.doesNotMatch(cardOf("Single Flush").textContent, /Description/);
await act(part("Description", "take"));
assert.deepEqual(order(), ["Type Mark", "Fire Rating"]); assert.deepEqual(asked().names, ["Type Mark", "Fire Rating"]);
''', "again")


@unittest.skipUnless(NODE, "Node required")
class StyleAndPlaceTests(NodeCase):
    def test_one_style_then_one_for_each_line_and_back(self):
        self.run_page(r'''
await open();
await check("Type Mark", "Width");
assert.ok(part("Type Mark", "style").hidden);
choose($("style"), styleUid("1/8\" Arial Bold")); await serve();
const bold = asked().style;
await act($("per-line"));
assert.ok(!shown("style-field") && !part("Type Mark", "style").hidden);
assert.deepEqual(asked().styles, {"Type Mark": bold, "Width": bold});
assert.equal(cardOf("Single Flush").querySelectorAll(".ll-line__style").length, 0, "the rail has the style's name");
assert.doesNotMatch($("sheet").textContent, /Arial/);
assert.equal(part("Width", "style").getAttribute("aria-label"), "Text style for Width");
choose(part("Width", "style"), styleUid("1/16\" Arial")); await serve();
assert.equal(asked().styles.Width, styleUid("1/16\" Arial")); assert.equal(asked().styles["Type Mark"], bold);
await check("Height");
assert.equal(asked().styles.Height, bold, "a new line gets the style that was used for all");
assert.ok(!key(part("Width", "style"), "ArrowDown").defaultPrevented, "the arrows are the menu's");
await act($("per-line"));
assert.equal(asked().styles, null); assert.equal(asked().style, bold); assert.ok(shown("style-field"));
''')

    def test_a_style_that_is_gone_is_replaced(self):
        self.run_page(r'''
await open();
await check("Type Mark");
choose($("style"), styleUid("1/16\" Arial")); await serve();
const gone = asked().style;
await control("drop_style", "1/16\" Arial");
comeBack(); await serve(); await serve("init_data"); await serve(); nothingWaits("init_data");
assert.notEqual($("style").value, gone);
assert.deepEqual($("style").querySelectorAll("option").map(o => o.textContent), ["1/8\" Arial Bold", "3/32\" Arial"]);
''')

    def test_a_project_without_text_styles_says_so_at_the_menu_and_the_foot(self):
        self.run_page(r'''
await control("drop_style", null);
await open();
assert.equal($("style-problem").textContent, "This project has no text style. Make one in Revit: Annotate, then Text.");
assert.ok($("style").disabled && $("per-line").disabled);
await check("Type Mark");
assert.equal(note(), "This project has no text style."); assert.ok(locked(run()));
''')

    def test_the_six_places_by_mouse_and_by_keys(self):
        self.run_page(r'''
await open();
await check("Type Mark");
for (const [name, value, side] of [["Above, left", "Top Left", "left"], ["Above, center", "Top Center", "center"], ["Above, right", "Top Right", "right"],
    ["Below, center", "Bottom Center", "center"], ["Below, right", "Bottom Right", "right"], ["Below, left", "Bottom Left", "left"]]) {
  await act(spot(name));
  assert.equal(asked().position, value); assert.deepEqual(chosenSpot(), [name]);
  assert.equal(cardOf("Single Flush").querySelector(".ll-lines").getAttribute("data-align"), side);
}
tap(spot("Below, left")); nothingWaits("preview");
const stops = () => spots().filter(b => b.tabIndex === 0).map(b => b.getAttribute("aria-label"));
assert.deepEqual(stops(), ["Below, left"]);
const go = async (name, to) => { assert.ok(key(document.activeElement, name).defaultPrevented); assert.equal(document.activeElement, spot(to)); await serve(); };
moveFocus(spot("Below, left"));
await go("ArrowRight", "Below, center");
await go("ArrowUp", "Above, center");
await go("ArrowLeft", "Above, left");
await go("ArrowDown", "Below, left");
await go("End", "Below, right");
await go("Home", "Above, left");
await go("ArrowLeft", "Below, right");
assert.deepEqual(stops(), ["Below, right"]);
''')


@unittest.skipUnless(NODE, "Node required")
class CardTests(NodeCase):
    def test_new_update_and_up_to_date_with_their_badges(self):
        self.run_page(r'''
await open();
await check("Type Mark", "Fire Rating");
assert.deepEqual(cards().map(badge), ["", "", "", "", ""], "nothing to say about a new label");
assert.deepEqual(cards().map(cardName), DOORS);
tap(run()); await serve("apply"); await serve();
assert.deepEqual(new Set(cards().map(badge)), new Set(["Up to date"]));
await control("say", 3, "Fire Rating", "60 min");
comeBack(); await serve(); await serve("init_data"); await serve();
assert.equal(badge(cardOf("Single Glass")), "Update"); assert.equal(badge(cardOf("Double Flush")), "Up to date");
''')

    def test_blank_lines_and_parameters_that_a_type_does_not_have(self):
        self.run_page(r'''
await open();
await check("Type Mark", "Fire Rating", "Manufacturer");
assert.deepEqual(linesOf(cardOf("Single Flush")), ["D1", DASH, DASH]);
const blank = cardOf("Single Flush").querySelector(".ll-lines").children[1];
assert.equal(blank.querySelector(".ll-line__text").getAttribute("data-blank"), "yes");
assert.equal(blank.querySelector(".sr-only").textContent, " no value");
assert.deepEqual(remarks(cardOf("Fixed")), []);
assert.deepEqual(remarks(cardOf("Single Glass")), []);
''')

    def test_edited_moved_pinned(self):
        self.run_page(r'''
await open();
await check("Type Mark");
tap(run()); await serve("apply"); await serve();
await control("edit", "D2", "D2 (existing)");
await control("drag", "D3", 1, -0.5);
await control("pin", "W1");
await control("move_part", 2, 3, 0);
tap($("btn-read")); await serve("init_data"); await serve();
assert.deepEqual(remarks(cardOf("Single Glass")), ["Edited in Revit. This goes: “D2 (existing)”."]);
assert.equal(cardOf("Single Glass").querySelector(".ll-remarks li").getAttribute("data-tone"), "warn");
assert.deepEqual(remarks(cardOf("Double Flush")), ["Moved by hand. It stays there, and nothing else changes."]);
assert.deepEqual(remarks(cardOf("Fixed")), ["Pinned. It stays where it is."]);
assert.match(note(), /Replaces 1 label that was edited in Revit\./);
''')

    def test_rows_that_get_nothing_are_named_once_by_reason(self):
        self.run_page(r'''
await control("unread", 2);
await open();
await check("Fire Rating", "Cost");
assert.equal(cards().length, 2);
assert.deepEqual(groups("rest").map(g => [g[0], g[1].length]), [
  ["Can't be written now. Revit does not say which type it shows.", 1], ["Every one of these parameters is empty.", 2]]);
assert.equal($("rest").querySelectorAll(".ll-group")[0].getAttribute("data-tone"), "warn");
assert.equal($("rest").querySelectorAll(".ll-group")[1].getAttribute("data-tone"), "quiet");
assert.equal($("sum").textContent, "2 of 5 components get a label.");
assert.equal($("btn-held").textContent, "1 can't be written: see why");
''')

    def test_a_card_that_stays_is_not_rebuilt(self):
        self.run_page(r'''
await open();
await check("Type Mark");
const card = cardOf("Single Glass"), line = card.querySelector(".ll-lines").children[0];
await check("Width");
assert.equal(cardOf("Single Glass"), card); assert.equal(card.querySelector(".ll-lines").children[0], line);
''')


@unittest.skipUnless(NODE, "Node required")
class OldLabelTests(NodeCase):
    def test_the_switch_is_beside_them_and_they_stay_when_it_is_off(self):
        self.run_page(r'''
await open();
await act($("remove-old"));
assert.equal(asked().remove_old, false);
assert.equal($("btn-old").textContent, "1 old label stays: see");
assert.equal($("old").querySelector(".ll-olds__stays").textContent, "Stays.");
assert.equal(note(), "Updates 2 labels. Replaces 1 label that was edited in Revit." + UNDO);
tap($("btn-old")); assert.equal(document.activeElement, $("remove-old"));
await act($("remove-old"));
assert.equal($("old").querySelector(".ll-olds__stays"), null);
''', "again")

    def test_one_that_revit_holds_says_why_and_only_old_labels_left_offers_to_remove_them(self):
        self.run_page(r'''
await open();
await control("group", "W1");
comeBack(); await serve(); await serve("init_data"); await serve();
assert.equal($("old").querySelector(".ll-olds__stays").textContent, "Stays. Its label is in a group. Ungroup it first.");
assert.equal($("btn-old").textContent, "1 old label stays: see");
''', "again")
        self.run_page(r'''
await open();
await check("Type Mark");
tap(run()); await serve("apply"); await serve();
await control("delete_part", 2);
comeBack(); await serve(); await serve("init_data"); await serve();
assert.equal(label(), "Remove 1 old label"); assert.equal(note(), "Removes 1 old label." + UNDO);
''')

    def test_stray_copies_are_named_quietly(self):
        self.run_page(r'''
await open();
await check("Type Mark");
tap(run()); await serve("apply"); await serve();
assert.ok(!shown("strays"));
await control("stray", "D2");
comeBack(); await serve(); await serve("init_data"); await serve();
assert.equal($("strays").textContent, "1 copy of a label isn't beside a component. It stays.");
await control("stray", "D3");
comeBack(); await serve(); await serve("init_data"); await serve();
assert.equal($("strays").textContent, "2 copies of labels aren't beside a component. They stay.");
''')


@unittest.skipUnless(NODE, "Node required")
class WhatGoesTests(NodeCase):
    def test_a_card_says_what_goes_and_the_head_leads_to_it(self):
        self.run_page(r'''
await open();
assert.deepEqual(remarks(cardOf("Single Glass")), ["Edited in Revit. This goes: “See A-601”.", "Before: “45 min”."]);
assert.deepEqual(tones(cardOf("Single Glass")), ["warn", "quiet"]);
await act($("with-names"));
assert.deepEqual(remarks(cardOf("Single Glass")), ["Edited in Revit. This goes: “See A-601”.", "Before: “45 min”."], "a name before a value is no loss");
assert.deepEqual(remarks(cardOf("Single Flush")), []);
await act($("with-names"));
assert.equal($("btn-edited").textContent, "1 edited label will be replaced: see"); assert.ok(shown("btn-edited"));
tap($("btn-edited"));
assert.equal(document.activeElement, cardOf("Single Glass")); assert.ok(cardOf("Single Glass").scrolled);
assert.equal(cardOf("Single Glass").getAttribute("tabindex"), "-1");
''', "again")

    def test_edited_labels_are_counted_and_a_held_one_is_not_replaced(self):
        self.run_page(r'''
await open();
await check("Type Mark", "Fire Rating");
await runNow();
assert.ok(!shown("btn-edited"));
await control("edit", "D2", "D2"); await control("edit", "D3", "D3 (existing)\r90 min");
await reread();
assert.deepEqual(remarks(cardOf("Single Glass")), ["Edited in Revit. It will be replaced."], "a line was taken out, so nothing goes");
assert.equal($("btn-edited").textContent, "2 edited labels will be replaced: see");
assert.equal(note(), "Updates 2 labels. Replaces 2 labels that were edited in Revit." + UNDO);
await control("group", "D3 (existing)");
await reread();
assert.equal($("btn-edited").textContent, "1 edited label will be replaced: see");
assert.match(note(), /Replaces 1 label that was edited in Revit\./);
''')

    def test_what_an_update_changes(self):
        self.run_page(r'''
await open();
await check("Type Mark", "Fire Rating");
await runNow();
await control("say", 3, "Fire Rating", "60 min");
await reread();
assert.deepEqual(remarks(cardOf("Single Glass")), ["Before: “45 min”."]); assert.deepEqual(tones(cardOf("Single Glass")), ["quiet"]);
await act(spot("Above, left"));
assert.deepEqual(remarks(cardOf("Double Flush")), [], "it is said once"); assert.deepEqual(remarks(cardOf("Single Glass")), ["Before: “45 min”."]);
await act(spot("Below, left"));
await control("move_part", 0, 3, 0);
await reread();
assert.deepEqual(remarks(cardOf("Double Flush")), [WORDS_STAY]); assert.deepEqual(tones(cardOf("Double Flush")), ["quiet"]);
assert.ok(!/keeps its words|The words stay/.test($("about").textContent), "not for one of them");
''')

    def test_the_words_are_not_said_to_stay_when_a_line_comes_or_moves(self):
        self.run_page(r'''
await open();
await check("Type Mark", "Description");
await runNow();
await check("Width");
assert.equal(badge(cardOf("Double Flush")), "Update"); assert.deepEqual(remarks(cardOf("Double Flush")), []);
await check("Width");
assert.equal(badge(cardOf("Double Flush")), "Up to date");
tap(part("Description", "up")); await serve();
assert.equal(badge(cardOf("Double Flush")), "Update"); assert.deepEqual(remarks(cardOf("Double Flush")), []);
''')

    def test_the_words_stay_is_said_once_for_all_of_them(self):
        self.run_page(r'''
await open();
await check("Type Mark");
await runNow();
await act(spot("Above, left"));
assert.match($("about").textContent, /^The words stay\. The place or the text style of the labels changes\.$/);
for (const door of DOORS) assert.deepEqual(remarks(cardOf(door.split(" : ")[0])), []);
await control("say", 3, "Type Mark", "D2A");
await reread();
assert.equal($("about").textContent, "A label marked “Update” with nothing under it keeps its words. Only its place or text style changes.");
assert.deepEqual(remarks(cardOf("Double Flush")), []); assert.deepEqual(remarks(cardOf("Single Glass")), ["Before: “D2”."]);
''')

    def test_a_second_note_for_one_label(self):
        """Two people have run the tool before they synchronized."""
        self.run_page(r'''
await open();
await check("Type Mark");
await runNow();
await control("twin", "D2");
await reread();
assert.deepEqual(remarks(cardOf("Single Glass")), ["A second text note repeats a line. It goes."]);
await control("twin", "D2");
await reread();
assert.deepEqual(remarks(cardOf("Single Glass")), ["2 text notes repeat a line. They go."]);
''')

    def test_back_to_the_new_position_and_one_remark_where_two_would_say_the_same(self):
        self.run_page(r'''
await open();
await check("Type Mark");
await runNow();
await control("drag", "D3", 1, -0.5);
await control("drag", "D2", 1, -0.5); await control("pin", "D2");
await reread();
assert.deepEqual(remarks(cardOf("Double Flush")), ["Moved by hand. It stays there, and nothing else changes."]);
await check("Width");
assert.deepEqual(remarks(cardOf("Double Flush")), ["Moved by hand. It keeps its place."]);
await check("Width");
assert.deepEqual(remarks(cardOf("Single Glass")), ["Pinned. It stays where it is."]);
await act(spot("Above, left"));
assert.deepEqual(remarks(cardOf("Double Flush")), ["Moved by hand. It goes to the new position now."]);
assert.deepEqual(remarks(cardOf("Single Glass")), ["Pinned. It stays where it is."]);
''')

    def test_a_leader_that_goes_is_a_warning_and_the_remarks_keep_their_order(self):
        self.run_page(r'''
await open();
await check("Type Mark", "Fire Rating");
await act($("per-line"));
await runNow();
await control("leader", "45 min");
await reread();
await check("Fire Rating");
assert.deepEqual(remarks(cardOf("Single Glass")), ["A text note with a leader goes. The leader goes with it.", "Before: “45 min”."]);
assert.deepEqual(tones(cardOf("Single Glass")), ["warn", "quiet"]);
assert.equal($("btn-leaders").textContent, "1 label loses a leader: see"); assert.ok(shown("btn-leaders"));
assert.equal(note(), "Updates 4 labels. 1 label loses a leader." + UNDO);
assert.equal($("also").textContent, "Also removes a leader."); assert.ok(shown("also"));
tap($("btn-leaders"));
assert.equal(document.activeElement, cardOf("Single Glass"));
await control("drag", "D2", 1, -0.5); await control("edit", "D2", "D2 x");
await reread();
assert.deepEqual(remarks(cardOf("Single Glass")), ["Edited in Revit. This goes: “D2 x”.",
  "A text note with a leader goes. The leader goes with it.", "Moved by hand. It keeps its place.", "Before: “45 min”."]);
assert.equal($("also").textContent, "Also removes a leader and replaces 1 edited label.");
await check("Fire Rating");
assert.ok(!shown("btn-leaders"));
''')


    def test_back_to_one_note_for_all_lines_says_nothing_on_each_card(self):
        self.run_page(r'''
await open();
await check("Type Mark", "Fire Rating");
await act($("per-line"));
await runNow();
await act($("per-line"));
for (const door of DOORS) assert.deepEqual(remarks(cardOf(door.split(" : ")[0])), []);
assert.equal($("about").textContent, "The words stay. The place or the text style of the labels changes. " + MISSING + " " + DASHED);
''')

    def test_what_the_button_does_beyond_its_number_and_what_was_replaced(self):
        self.run_page(r'''
await open();
assert.equal($("also").textContent, "Also removes 1 old label and replaces 1 edited label."); assert.ok(shown("also"));
assert.equal($("also").getAttribute("aria-hidden"), "true");
assert.equal(state(), "Nothing written yet");
await act($("remove-old"));
assert.equal($("also").textContent, "Also replaces 1 edited label.");
await runNow();
assert.ok(!shown("also"));
const said = $("result-list").children.map(each => each.textContent);
assert.deepEqual(said, ['Single Glass : 36" x 96" (Front)' + "Replaced text that was edited in Revit: “See A-601”."]);
await check("Width");
assert.equal(state(), "New changes not written yet");
''', "again")


@unittest.skipUnless(NODE, "Node required")
class SaidOnceTests(NodeCase):
    def test_the_missing_and_the_dash_are_said_once_in_one_paragraph(self):
        self.run_page(r'''
await open();
await check("Type Mark");
assert.equal(about(), ""); assert.ok(!shown("about"));
await check("Description");
assert.equal(about(), DASHED, "the window's description is empty");
await check("Description", "Fire Rating");
assert.equal(about(), MISSING + " " + DASHED);
await control("say", 1, "Fire Rating", "30 min");
await reread();
assert.equal(about(), MISSING);
for (const card of cards()) assert.deepEqual(remarks(card), [], cardName(card));
''')

    def test_some_copies_say_it_on_their_cards(self):
        self.run_page(r'''
await open();
await check("Type Mark");
await runNow();
assert.equal(copiedWords(), "");
await control("copy_pair", 3, "D2", 30, -10);
await reread();
assert.equal(cards().length, 6); assert.equal(copiedWords(), "");
assert.deepEqual(cards().map(remarks).filter(each => each.length), [["Copied with its component. The tool takes it over."]]);
''')

    def test_the_chips_have_a_caption_and_a_name(self):
        self.run_page(r'''
await open();
assert.equal(quiet("values-caption"), "Components with a value");
assert.equal(param("Fire Rating").getAttribute("aria-label"), "Fire Rating, has a value on 2 of 5 components");
assert.equal(param("Cost").getAttribute("aria-label"), "Cost, has a value on 0 of 5 components");
type($("search"), "zzz");
assert.equal(quiet("values-caption"), "", "no chips, no caption");
''')

    def test_read_the_legend_again_is_what_it_is_called(self):
        page = rendered()["tool.html"]
        self.assertIn('id="btn-read" type="button">Read the legend again</button>', page)
        self.assertNotIn(">Read again<", page)

    def test_only_the_inner_region_of_the_preview_has_a_name(self):
        page = rendered()["tool.html"]
        section = re.search(r'<section[^>]*id="preview-pane"[^>]*>', page).group(0)
        self.assertNotRegex(section, r"aria-label")
        self.assertRegex(page, r'id="sheet"[^>]*role="region" aria-label="The labels as they will be"')

    def test_the_chip_for_some_is_a_plain_hairline(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            hairline = re.search(r"\.ll-order \{[^}]*border-top: (\S+) solid", css).group(1)
            rule = re.search(r'\.ll-values\[data-tone="some"\] \{([^}]*)\}', css).group(1)
            with self.subTest(profile=name):
                self.assertEqual(rule.strip(), "border-width: {};".format(hairline))


@unittest.skipUnless(NODE, "Node required")
class LowWindowTests(NodeCase):
    def test_a_slim_foot_stays_in_view_and_the_note_is_in_the_page(self):
        files = rendered()
        page, css = files["tool.html"], files["tool.css"]
        buttons = re.search(r'<div class="ll-buttons">(.*?)</div>', page, flags=re.S).group(1)
        self.assertEqual(re.findall(r'\sid="([\w-]+)"', buttons), ["also", "btn-close", "btn-apply", "apply-label"])
        self.assertIn('aria-describedby="action-note"', buttons)
        self.assertRegex(css, r"(?m)^\.ll-buttons \{ display: contents; \}")
        low = re.search(r"@media \(max-width: 760px\) and \(max-height: 560px\) \{(.*?)\n\}", css, flags=re.S).group(1)
        self.assertRegex(low, r"\.ll \.ws-actions \{ display: contents; \}")
        self.assertRegex(low, r"\.ll-buttons \{[^}]*position: sticky; bottom: 0;")
        self.assertRegex(low, r"html:has\(body\.ll\) \{ scroll-padding-bottom: 5\dpx; \}")

    def test_a_press_that_runs_nothing_brings_the_reason_into_view(self):
        self.run_page(r'''
await open();
assert.ok(!$("foot").scrolled);
tap(run()); assert.ok($("foot").scrolled);
''')

    def test_after_a_clean_run_in_one_column_the_report_has_the_focus(self):
        self.run_page(r'''
await open();
await check("Type Mark");
await runNow();
assert.equal($("result-title").textContent, "Done"); assert.equal(document.activeElement, $("result"));
''', before="window.matchMedia = query => ({matches: query === '(max-width: 760px)', addEventListener() {}});")


@unittest.skipUnless(NODE, "Node required")
class TravelTests(NodeCase):
    def test_a_late_answer_is_not_shown(self):
        self.run_page(r'''
await open();
await check("Type Mark");
tap(param("Width"));
const old = waiting("preview"); old.answered = true;
tap(param("Height"));
await answer(old, (await python(old)).result);
assert.ok(locked(run())); assert.deepEqual(linesOf(cardOf("Single Flush")), ["D1"], "nothing from the old answer");
await serve();
assert.deepEqual(linesOf(cardOf("Single Flush")), ["D1", "3'-0\"", "7'-0\""]); assert.ok(!locked(run()));
''')

    def test_a_slow_preview_says_so_after_400_ms(self):
        self.run_page(r'''
await open();
tap(param("Type Mark"));
await wait(399); assert.notEqual(state(), "Updating the preview…");
await wait(2);
assert.equal(state(), "Updating the preview…"); assert.equal(note(), "Updating the preview…");
await serve();
assert.notEqual(state(), "Updating the preview…");
''')

    def test_a_press_while_the_preview_updates_does_not_run(self):
        self.run_page(r'''
await open();
await check("Type Mark");
tap(param("Width"));
tap(run()); nothingWaits("apply");
assert.equal(sent("preview").filter(m => !m.answered).length, 1);
assert.equal(note(), "The preview is updating. Check it, then press the button again.");
await serve();
assert.equal(note(), "Check the preview, then press again. Adds 5 labels." + UNDO);
tap(run()); assert.equal(last("apply").kwargs.revision, model.revision);
''')

    def test_a_press_after_coming_back_is_carried_out_only_when_nothing_changed(self):
        self.run_page(r'''
await open();
await check("Type Mark");
comeBack(); tap(run()); nothingWaits("apply");
await serve();
assert.equal(sent("apply").length, 1); assert.equal(last("apply").kwargs.revision, model.revision);
''')
        self.run_page(r'''
await open();
await check("Type Mark");
await control("say", 3, "Type Mark", "D9");
comeBack(); tap(run()); await serve();
await serve("init_data"); await serve();
nothingWaits("apply"); assert.match(note(), /^Check the preview, then press again\./);
assert.deepEqual(linesOf(cardOf("Single Glass")), ["D9"]);
''')

    def test_focus_coming_back_asks_again_and_reads_the_parameters_again_when_something_changed(self):
        self.run_page(r'''
await open();
await check("Type Mark");
const before = sent("preview").length;
windowEvent("focus"); assert.equal(sent("preview").length, before, "it never left");
comeBack(); assert.equal(sent("preview").length, before + 1); await serve(); nothingWaits("init_data");
await control("say", 3, "Type Mark", "");
comeBack(); await serve(); await serve("init_data"); await serve(); nothingWaits("init_data");
assert.deepEqual(values("Type Mark"), ["4 of 5", "some"]);
assert.ok(param("Type Mark").checked, "the choices stay");
''')

    def test_read_again_keeps_the_choices(self):
        self.run_page(r'''
await open();
await check("Width", "Type Mark");
await act($("with-names"));
await act(spot("Above, right"));
await act($("per-line"));
const was = asked();
await control("add_params", 1);
tap($("btn-read")); assert.ok(locked($("btn-read"))); await serve("init_data"); await serve();
assert.ok(paramNames().includes("Extra 00"));
assert.deepEqual(asked(), was);
assert.deepEqual(order(), ["Width", "Type Mark"]);
''')

    def test_a_preview_that_fails_offers_try_again(self):
        self.run_page(r'''
await open();
await check("Type Mark");
await control("away", true);
tap(param("Width")); await serve();
assert.equal(label(), "Try again"); assert.ok(problem() && !locked(run()));
assert.match(note(), /^The preview can't be made: Another project is active in Revit\./);
assert.equal($("preview-problem").textContent, "The preview is not current.");
assert.equal(state(), "Preview not current"); assert.equal(spoken[spoken.length - 1], note());
assert.ok(reported().some(m => m.includes("preview failed")));
await control("away", false);
tap(run()); assert.equal(sent("apply").length, 0); await serve();
assert.equal(label(), "Add 5 labels"); assert.ok(!shown("preview-problem") && !problem());
''')

    def test_a_first_read_that_fails_can_be_tried_again(self):
        self.run_page(r'''
await flush();
await answer(waiting("init_data"), null, "Revit is busy.");
assert.equal(note(), "The legend can't be read: Revit is busy. Press Try again.");
assert.ok(problem()); assert.equal(label(), "Try again"); assert.ok(!locked(run()));
assert.equal(state(), "Legend not read"); assert.equal(spoken[spoken.length - 1], note());
tap(run()); await serve("init_data"); await serve();
assert.equal(label(), "Write labels"); assert.ok(!problem() && !$("main-body").inert);
''')

    def test_what_is_said_is_not_repeated(self):
        self.run_page(r'''
await open();
await check("Type Mark"); await wait(500);
const said = note();
assert.equal(spoken.filter(w => w === said).length, 1);
comeBack(); await serve(); await wait(500);
assert.equal(spoken.filter(w => w === said).length, 1);
await act(spot("Above, left")); await wait(500);
assert.equal(spoken.filter(w => w === said).length, 1, "nothing changed in what the foot says");
''')


@unittest.skipUnless(NODE, "Node required")
class ButtonTests(NodeCase):
    def test_every_reason_it_is_unavailable(self):
        self.run_page(r'''
await open();
assert.equal(note(), "Check at least one parameter."); assert.ok(locked(run()));
tap(run()); nothingWaits("apply"); assert.equal(spoken[spoken.length - 1], note());
await check("Cost");
assert.equal(note(), "No component has a value for these parameters."); assert.ok(locked(run()));
await check("Cost", "Type Mark");
tap(run()); await serve("apply"); await serve();
assert.equal(note(), "Every label is up to date."); assert.ok(locked(run())); assert.equal(label(), "Write labels");
await reread(); assert.equal(state(), "Nothing to write");
await control("group_all");
await control("say", 0, "Type Mark", "A"); await control("say", 1, "Type Mark", "B"); await control("say", 2, "Type Mark", "C"); await control("say", 3, "Type Mark", "E");
tap($("btn-read")); await serve("init_data"); await serve();
assert.equal(note(), "None of these labels can be written now."); assert.ok(locked(run()));
await control("say", 2, "Type Mark", "W1");
tap($("btn-read")); await serve("init_data"); await serve();
assert.equal(note(), "The labels that are left can't be changed now."); assert.ok(locked(run()));
''')


@unittest.skipUnless(NODE, "Node required")
class RunTests(NodeCase):
    def test_a_run_locks_the_page_reports_and_goes_on(self):
        self.run_page(r'''
await open();
await check("Type Mark", "Width");
tap(run());
assert.equal(last("apply").kwargs.revision, model.revision);
assert.ok($("main-body").inert); assert.ok(locked(run()) && locked($("btn-close")));
assert.equal(note(), "Revit is making the change…"); assert.equal(state(), "Changing in Revit…");
assert.ok(spoken.includes("Revit is making the change."));
tap(run()); tap($("btn-close")); assert.equal(sent("apply").length, 1);
windowEvent(NS + ":close-request", {cancelable: true}); nothingWaits("close_window");
assert.ok(escape().defaultPrevented, "Escape waits for Revit"); nothingWaits("close_window");
await serve("apply");
assert.ok(shown("result")); assert.equal($("result-title").textContent, "Done");
assert.equal($("result-summary").textContent, "5 labels added.");
assert.ok(!$("main-body").inert && !locked($("btn-close")));
assert.equal(document.activeElement, $("sheet"), "not on a button that runs");
await serve(); nothingWaits("init_data");
assert.equal(state(), "Done"); assert.equal(note(), "Every label is up to date.");
assert.deepEqual(asked().names, ["Type Mark", "Width"], "the settings stay");
let copied = "";
navigator.clipboard = {writeText: words => { copied = words; return Promise.resolve(); }};
tap($("btn-copy")); await flush();
assert.match(copied, /^Legend Labels\nDone\n5 labels added\./);
tap($("btn-dismiss")); assert.ok(!shown("result")); assert.equal(document.activeElement, $("search"));
''')

    def test_a_partial_run_names_what_was_refused_and_does_not_invite_the_same_press_in_silence(self):
        self.run_page(r'''
await open();
await check("Type Mark");
tap(run()); await serve("apply"); await serve();
await control("say", 3, "Type Mark", "X2"); await control("say", 0, "Type Mark", "X3");
await control("stick", "D2");
comeBack(); await serve(); await serve("init_data"); await serve();
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Done, but not all of it");
assert.equal($("result-summary").textContent, "1 label updated. Look at what is listed here. The preview shows what is still to do.");
assert.match($("result-list").textContent, /Single Glass : 36" x 96" \(Front\)The text note can't be changed\./);
assert.equal(document.activeElement, $("result")); assert.equal(document.body.getAttribute("data-state"), "partial");
await serve();
assert.equal(note(), "Pressing again tries the same change. Updates 1 label." + UNDO); assert.equal(state(), "Partly done");
escape(); escape(); assert.match(dialog().textContent, /Some of the labels have not been written\./);
tap(dialogButtons()[0]); await flush();
await act(spot("Above, left"));
escape(); assert.match(dialog().textContent, /The labels that you set up have not been written\./);
''')

    def test_two_refusals_are_counted_and_escape_asks_also_when_nothing_was_chosen(self):
        self.run_page(r'''
await open();
await check("Type Mark");
await runNow();
await control("say", 3, "Type Mark", "X2"); await control("say", 0, "Type Mark", "X3"); await control("say", 1, "Type Mark", "X1");
await control("stick", "D2"); await control("stick", "D3");
await reread();
await runNow();
assert.match($("result-summary").textContent, /Look at what is listed here\./);
''')
        self.run_page(r'''
await open();
await control("stick", "D2");
await runNow();
assert.equal($("result-title").textContent, "Done, but not all of it");
tap($("btn-dismiss")); escape();
assert.match(dialog().textContent, /Some of the labels have not been written\./); nothingWaits("close_window");
''', "again")

    def test_a_refused_run_says_so_and_then_that_revit_refused_again(self):
        self.run_page(r'''
await open();
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Nothing was changed");
assert.equal($("result-summary").textContent,
  "You can try once more. If Revit refuses again, copy the report and send it to whoever looks after your toolbar.");
assert.equal(document.activeElement, $("result")); assert.equal(document.body.getAttribute("data-state"), "failure");
await serve();
assert.match(note(), /^Pressing again tries the same change\./); assert.equal(state(), "Not changed");
tap(run()); await serve("apply"); await serve();
assert.ok($("result-summary").textContent.startsWith("Revit refused again. Copy the report"));
await act(spot("Above, left"));
assert.doesNotMatch(note(), /^Pressing again/, "another choice is another try");
''', "refuses")

    def test_an_unsure_run_and_warnings(self):
        self.run_page(r'''
await open();
await check("Type Mark");
tap(run());
await answer(waiting("apply"), {done: {status: "failed", summary: "The change may be partly there", problems: [{name: "", why: "Revit stopped"}], warnings: []}});
assert.equal($("result-title").textContent, "Check the project");
assert.equal($("result-summary").textContent, "The change may be partly there. Look at the legend in Revit. One Undo takes the change back.");
assert.match($("result-list").textContent, /WhyRevit stopped\./);
await serve();
tap(run());
await answer(waiting("apply"), {done: {status: "success", summary: "1 label added", problems: [], warnings: ["Revit warns: overlap"]}});
assert.equal(document.activeElement, $("result"), "something to look at");
assert.match($("result-list").textContent, /Revit also saysRevit warns: overlap/);
''')

    def test_a_changed_project_is_not_an_error_and_is_listed(self):
        self.run_page(r'''
await open();
await check("Type Mark");
await control("say", 1, "Type Mark", "D1-new");
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Nothing was written");
assert.equal($("result-summary").textContent, "The project changed since the preview. Check the new preview, then press the button again.");
assert.match($("result-list").textContent, /Single Flush : 36" x 84" \(Front\)Its label has changed, or what it will say\.Single Flush : 36" x 84" \(Floor Plan\)Its label/);
assert.equal(document.activeElement, $("result")); assert.equal(document.body.getAttribute("data-state"), "ready"); assert.ok(!problem());
await serve("init_data"); await serve();
assert.deepEqual(linesOf(cardOf("Single Flush")), ["D1-new"]);
assert.equal(state(), "Project changed"); assert.equal(note(), "Adds 5 labels." + UNDO);
assert.ok(spoken.some(w => w.startsWith("Nothing was written. The project changed since the preview.")));
''')

    def test_a_run_that_raises_says_so_in_the_report(self):
        self.run_page(r'''
await open();
await check("Type Mark");
await control("away", true);
tap(run()); await serve("apply");
assert.ok(!$("main-body").inert);
assert.equal($("result-title").textContent, "Nothing was changed");
assert.match($("result-summary").textContent, /^Another project is active in Revit\./);
assert.equal(document.activeElement, $("result"));
await serve();
assert.match(note(), /^The preview can't be made: Another project is active/);
await control("away", false);
tap(run()); await serve();
assert.ok(!problem()); assert.equal(cards().length, 5);
''')

    def test_a_page_that_breaks_stops_and_says_so_during_a_run_too(self):
        self.run_page(r'''
await open();
await check("Type Mark");
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.equal(state(), "Stopped"); assert.ok($("main-body").inert); assert.ok(locked(run()));
assert.equal(document.activeElement, $("btn-close")); assert.match(note(), /^The page stopped working, so nothing can be changed/);
assert.equal(spoken[spoken.length - 1], note()); assert.ok(reported().includes("boom"));
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 1);
tap(run()); nothingWaits("apply");
''')
        self.run_page(r'''
await open();
await check("Type Mark");
tap(run());
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.match(note(), /^The page stopped working while Revit was making the change\. Look at the legend; one Undo takes the change back\./);
assert.equal(document.activeElement, $("btn-close")); assert.ok(!locked($("btn-close")));
assert.ok(!escape().defaultPrevented, "so the window asks to close");
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 1);
await serve("apply");
assert.equal(note(), "The page stopped working. Revit made the change: 5 labels added. One Undo takes it back. " +
  "Close this window and run the tool again.");
assert.ok($("main-body").inert && !shown("result")); assert.equal(state(), "Stopped");
nothingWaits("preview");
''')


@unittest.skipUnless(NODE, "Node required")
class EscapeAndMotionTests(NodeCase):
    def test_escape_asks_before_it_throws_work_away_and_closes_the_report_first(self):
        self.run_page(r'''
await open();
await check("Type Mark");
assert.ok(escape().defaultPrevented);
assert.match(dialog().textContent, /Close Legend Labels\?/);
assert.equal(document.activeElement, dialogButtons()[0], "Enter alone doesn't close");
tap(dialogButtons()[0]); await flush();
assert.ok(!dialog()); nothingWaits("close_window");
key($("btn-read"), "Escape"); assert.ok(dialog());
tap(dialogButtons()[1]); await flush();
assert.equal(sent("close_window").length, 1);
''')
        self.run_page(r'''
await open();
assert.ok(escape().defaultPrevented);
assert.ok(!dialog()); assert.equal(sent("close_window").length, 1);
await check("Type Mark");
tap($("btn-close")); assert.ok(!dialog()); assert.equal(sent("close_window").length, 2);
tap(run()); await serve("apply"); await serve();
moveFocus($("btn-copy")); escape(); assert.ok(!shown("result")); assert.equal(sent("close_window").length, 2);
escape(); assert.ok(!dialog(), "it has been written"); assert.equal(sent("close_window").length, 3);
''')

    def test_only_a_new_order_glides_and_only_a_new_line_fades(self):
        self.run_page(r'''
El.prototype.getBoundingClientRect = function () {
  const top = this.parentNode ? this.parentNode.children.indexOf(this) * 30 : 0;
  return {left: 0, right: 100, width: 100, top, bottom: top + 30, height: 30};
};
await flush(); await serve("init_data"); await serve();
const moved = () => animated.splice(0).map(a => [a.el.className, a.frames[0].opacity === 0 ? "fade" : a.frames[0].transform]);
await check("Type Mark");
assert.deepEqual(moved().filter(a => a[1] === "fade").map(a => a[0]), ["ll-line-row", "ll-line", "ll-line", "ll-line", "ll-line", "ll-line"]);
await check("Width"); moved();
tap(part("Width", "up"));
assert.deepEqual(moved().map(a => a[0]), ["ll-line-row", "ll-line-row"], "the rows go at once");
await serve();
const lines = moved();
assert.equal(lines.length, 10); assert.ok(lines.every(a => a[0] === "ll-line" && /translateY\(-?30px\)/.test(a[1])));
await act($("with-names")); await act(spot("Above, left"));
assert.deepEqual(moved(), [], "nothing moves for any other reason");
''')

    def test_motion_off_moves_nothing(self):
        self.run_page(r'''
await open();
animated.length = 0;
await check("Type Mark", "Width");
tap(part("Width", "up")); await serve();
assert.equal(animated.length, 0); assert.equal(document.body.getAttribute("data-motion"), "off");
''')


if __name__ == "__main__":
    unittest.main()
