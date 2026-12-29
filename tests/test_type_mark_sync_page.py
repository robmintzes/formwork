"""Type Mark Sync's page: the generated HTML and script over a stand-in document, talking to the web kit's own bridge. The page
runs in Node, and what it asks Python is answered while it runs by the tool's real Python on the stand-in Revit, so a change on
either side of the contract shows here. The look is reviewed in a browser."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.adapters.type_mark_sync import TOOL
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from formwork_engine.tokens import contrast_ratio
from tests.support import revit_marks
from tests.support.type_mark_sync import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile
from tests.test_type_mark_sync_rules import Book

PAGE_FILES = ("tool.html", "tool.css", "tool.js")
NODE = shutil.which("node")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- what somebody does in Revit meanwhile
def _kind(host, name):
    [found] = [each for each in host.doc.all() if isinstance(each, revit_marks.Kind) and each._name == name]
    return found


def _material(host, name):
    [found] = [each for each in host.doc.all() if isinstance(each, revit_marks.Material) and each.Name == name]
    return found


def _changed(host):
    host.window.project = None          # as Revit's DocumentChanged does


def rename(host, old, new):
    _kind(host, old)._name = new
    _changed(host)


def set_mark(host, material, mark):
    _material(host, material).values["ALL_MODEL_MARK"] = mark
    _changed(host)


def set_type_mark(host, name, mark):
    _kind(host, name).values["ALL_MODEL_TYPE_MARK"] = mark
    _changed(host)


def delete_type(host, name):
    host.doc.elements.pop(_kind(host, name).Id.Value)
    _changed(host)


def select(host, *names):
    wanted = {_kind(host, name).Id.Value for name in names}
    placed = [each for each in host.doc.all() if isinstance(each, revit_marks.Placed) and each.kind.Id.Value in wanted]
    host.window.uidoc.Selection.SetElementIds([each.Id for each in placed])


def refuses_marks(host, message):
    host.doc.refuses_marks = message


def cannot_take_back(host):
    """Revit refuses the mark, and doesn't say whether it is gone again."""
    host.doc.refuses_marks = "The parameter is locked by another add-in."
    sys.modules["typemark_script"].writer.DB.SubTransaction = type("Part", (revit_marks.revit_grids.SubTransaction,), {"RollBack": lambda part: "Pending"})


def odd_names(host):
    host.doc.name_comes_out = lambda value: value + " (by an add-in)"


def take(host, name, owner):
    host.doc.others[_kind(host, name).Id.Value] = owner


def away(host, yes):
    revit = sys.modules["typemark_script"].revit
    if yes:
        host.was = revit.doc
        revit.doc = None
    else:
        revit.doc = host.was


def export_fails(host):
    sys.modules["typemark_script"].forms.save_file = lambda **asked: str(Path(tempfile.gettempdir()))          # a folder can't be written


def set_color(host, material, red, green, blue):
    _material(host, material).Color = revit_marks.revit_legends.Color(red, green, blue)
    _changed(host)


def only_a_generic_model_in_view(host):
    host.doc.ActiveView.shows = [host.doc.first[-1]]


def saved_preference(host):
    return sys.modules["typemark_script"].remembered.read("type-mark-sync").get("placed_only")


CONTROLS = {function.__name__: function for function in
            (rename, set_mark, set_type_mark, delete_type, select, refuses_marks, cannot_take_back, odd_names, take, away, export_fails, set_color, only_a_generic_model_in_view,
             saved_preference)}


# ---------------------------------------------------------------- the page in Node, Python beside it
BROWSER = r'''
window.matchMedia = () => ({matches: false, addEventListener() {}});
El.prototype.getAnimations = function () { return []; };
El.prototype.animate = () => ({cancel() {}});
document.getAnimations = () => [];
document.dispatchEvent = event => { document.on.filter(l => l.name === event.type).forEach(l => l.fn(event)); return true; };
document.body.querySelectorAll("input[checked]").forEach(el => { el.checked = true; });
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
async function serve(method = "preview", change) {
  const message = waiting(method), reply = await python(message);
  if (method === "preview" && reply.ok) model = reply.result;
  if (change) change(reply.result);
  await answer(message, reply.result, reply.ok ? null : reply.error);
  return reply;
}
// Every preview that waits, the newest last.
async function settle() { while (sent("preview").some(m => !m.answered)) await serve(); }
async function wait(ms) { tick(ms); await flush(); }

function tap(el) {
  assert.ok(el, "nothing to tap");
  if (el.disabled) return;
  keyboard = false;
  dispatch(el, "pointerdown");
  moveFocus(el);
  activate(el);
}
function activate(el) {
  const box = el.tagName === "input" && el.type === "checkbox", radio = el.tagName === "input" && el.type === "radio";
  if (!box && !radio) return dispatch(el, "click");
  const was = el.checked, changes = box || !was;
  el.checked = box ? !was : true;
  const event = dispatch(el, "click");
  if (changes) { dispatch(el, "input"); dispatch(el, "change"); }
  return event;
}
function type(el, value) { moveFocus(el); el.value = value; dispatch(el, "input"); }
const act = async el => { tap(el); await settle(); };
function key(el, name, more) {
  moveFocus(el);
  keyboard = true;
  const event = dispatch(el, "keydown", Object.assign({key: name, shiftKey: false, ctrlKey: false, altKey: false, metaKey: false, repeat: false}, more));
  if (!event.defaultPrevented && el.tagName === "button" && (name === "Enter" || name === " ")) activate(el);
  return event;
}
function windowEvent(type, props) {
  const event = Object.assign({type, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; },
    stopImmediatePropagation() {}, stopPropagation() {}}, props);
  window.dispatchEvent(event);
  return event;
}
const comeBack = () => { windowEvent("blur"); windowEvent("focus"); };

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

const rows = () => $("type-rows").children.filter(c => c.classList.contains("tm-row"));
const nameOf = row => row.querySelector(".tm-name").textContent;
const names = () => rows().map(nameOf);
const row = name => { const found = rows().find(r => nameOf(r) === name); assert.ok(found, "no row " + name + " in " + names()); return found; };
const headings = () => $("type-rows").children.filter(c => c.classList.contains("tm-group")).map(c => c.textContent);
const nameButton = name => row(name).querySelector(".tm-name");
const box = name => row(name).querySelector(".tm-rowcheck").querySelector("input");
const mark = name => row(name).querySelector(".tm-mark");
const pill = name => row(name).querySelector(".tm-pill").textContent;
const why = name => { const p = row(name).querySelector(".tm-why"); return p.hidden ? "" : p.textContent; };
const newName = name => { const p = row(name).querySelector(".tm-newname"); return p.hidden ? "" : p.textContent; };
const badge = name => row(name).querySelector(".tm-shared");
const detail = name => row(name).querySelector(".tm-detail");
const radios = name => detail(name).querySelectorAll("input[type=radio]");
const parts = name => detail(name).querySelectorAll(".tm-part");
const partWords = name => parts(name).map(p => p.textContent);
const tagOf = part => part.querySelector(".tm-part__tag").textContent;
const nameField = name => detail(name).querySelector(".tm-name-field");
const nameButtonsIn = name => detail(name).querySelector(".tm-names__actions").children;
const openRow = async name => { tap(nameButton(name)); await settle(); };
const keyOf = name => row(name).getAttribute("data-key");
const categoryBox = label => $("categories").children.find(c => c.querySelector(".tm-choice__words").textContent === label).querySelector("input");
const categoryCount = label => $("categories").children.find(c => c.querySelector(".tm-choice__words").textContent === label).querySelector(".tm-choice__count").textContent;
const showChoice = words => $("show-list").children.find(c => c.querySelector(".tm-choice__words").textContent === words);
const showCounts = () => $("show-list").children.map(c => c.querySelector(".tm-choice__words").textContent + " " + c.querySelector(".tm-choice__count").textContent);
const choose = async words => { await act(showChoice(words).querySelector("input")); };
const scope = async name => { await act($("scope-" + name)); };
const dialog = () => document.querySelector(".ws-dialog");
const dialogButtons = () => dialog().querySelectorAll("button");
const escape = () => windowEvent(NS + ":escape", {cancelable: true});
const emptyWords = () => shown("empty") ? $("empty-title").textContent + " | " + $("empty-words").textContent : "";
// Motion off, so that nothing is on its way while the test looks.
const open = async () => { window.ToolMotion.toggle(); await flush(); await serve("init_data"); await settle(); };
// What the page copies.
let copied = "";
navigator.clipboard = {writeText: words => { copied = words; return Promise.resolve(); }};
const run_ = async () => { tap(run()); await serve("apply"); await settle(); };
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
            with tempfile.TemporaryDirectory(prefix="tm-page-") as folder:
                script = Path(folder, "page.js")
                script.write_text(code, encoding="utf-8")
                errors = Path(folder, "errors.txt")
                said = []
                with errors.open("w", encoding="utf-8") as log:
                    process = subprocess.Popen([NODE, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, encoding="utf-8")
                    stop = threading.Timer(150, process.kill)
                    stop.start()
                    try:
                        for line in process.stdout:
                            if not line.startswith("\x01"):
                                said.append(line)
                                continue
                            sent = json.loads(line[1:])
                            if "control" in sent:
                                reply = CONTROLS[sent["control"]](host, *sent["args"])
                                reply = {"ok": True, "value": reply}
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

    def test_the_page_uses_the_kits_parts_and_keeps_the_rules_out(self):
        page = rendered()["tool.html"]
        for part in ('class="ws-header"', 'class="ws-wordmark"', 'class="ws-motion"', 'data-usage="reusable"', "ws-divider",
                     "ws-actions", "ws-search", "ws-preview", "/bridge.js", "/tool-ui.js", "/motion.js", "/workspace.css"):
            self.assertIn(part, page)
        for step in re.findall(r'<span class="ws-step__index"[^>]*>', page):
            self.assertIn('aria-hidden="true"', step)
        script = rendered()["tool.js"]
        self.assertNotRegex(script, r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\b(confirm|alert|prompt)\(")
        self.assertNotRegex(script, r"RegExp\(|\.replace\(/\[A-Z\]")          # no rule about codes or names

    def test_text_is_never_under_12px_and_colors_come_from_tokens(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            with self.subTest(profile=name):
                self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
                for size in re.findall(r"font(?:-size)?:[^;{}]*?\b(\d+(?:\.\d+)?)px", css):
                    self.assertGreaterEqual(float(size), 12, size)
                self.assertIn("forced-colors", css)
                self.assertRegex(css, r"\.tm-swatch, \.tm-fill \{ forced-color-adjust: none")
                for selector in re.findall(r"^\.([\w-]+)", css, flags=re.M):
                    self.assertRegex(selector, r"^(tm|ws)(-|$)")
            sizes = re.findall(r"--%s-font-size-[\w-]+: (\d+(?:\.\d+)?)px" % name, assets(name)["tool.css"])
            self.assertGreaterEqual(min(map(float, sizes)), 12)

    def test_the_tones_show_on_the_card_and_a_status_has_more_than_a_color(self):
        css = rendered()["tool.css"]
        for name in PROFILES:
            tokens = profile(name).tokens
            for tone in ("color.status.danger.fg", "color.status.warning.fg", "color.status.success.fg"):
                with self.subTest(profile=name, tone=tone):
                    self.assertGreaterEqual(contrast_ratio(tokens.color(tone), tokens.color("color.surface.card")), 3)
        for status in ("missing", "mismatch", "decision", "nomark", "insync"):
            self.assertRegex(css, r'\.tm-pill\[data-status="%s"\]::before \{ content: ' % status)

    def test_a_narrow_or_short_window_keeps_the_button_in_reach(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            narrow = css[css.index("@media (max-width: 760px) {"):css.index("@media (max-width: 560px)")]
            with self.subTest(profile=name):
                self.assertRegex(narrow, r"\.tm-list \{[^}]*max-height: 60vh;[^}]*\}")
                self.assertRegex(css, r"@media \(max-width: 760px\) and \(max-height: 560px\) \{[^@]*\.ws-actions \{ position: static; \}")
                self.assertRegex(css, r"@media \(min-width: 761px\) and \(max-height: 800px\) \{[^@]*flex-direction: row-reverse")
                self.assertRegex(css, r"\.tm-row \{[^}]*content-visibility: auto")

    def test_a_small_window_has_more_than_one_type_in_view(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            narrow = css[css.index("@container (max-width: 500px)"):css.index("/* The foot")]
            short = css[css.index("@media (max-height: 560px) {"):css.index("@media (max-width: 760px) {")]
            with self.subTest(profile=name):
                self.assertRegex(narrow, r"\.tm-what \{ display: contents; \}")               # the status beside the name
                self.assertRegex(narrow, r"\.tm-pill \{ grid-area: 1 / 3")
                self.assertRegex(css, r"\.tm-material \{ grid-area: material; display: flex;")   # the material with its mark
                self.assertRegex(short, r"\.tm-row:not\(\[data-open\]\) \.tm-kind \{ display: none; \}")
                # Without room for one line, the hint at the keys is still there for screen readers.
                self.assertRegex(short, r"\.tm-keys \{ position: absolute;")
                self.assertNotRegex(css, r"\.tm-keys \{ display: none")

    @unittest.skipUnless(NODE, "Node required")
    def test_the_script_parses_for_both_profiles(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                result = subprocess.run([NODE, "--check", "-"], input=rendered(name)["tool.js"], capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(NODE, "Node required")
class FirstScreenTests(NodeCase):
    def test_from_a_plan(self):
        self.run_page(r'''
assert.ok(locked(run())); assert.equal(note(), "Reading the types…"); assert.ok($("main-body").inert);
assert.equal(state(), "Reading the types…");
await flush();
assert.deepEqual(last("init_data").kwargs, {});
await serve("init_data");
assert.deepEqual(asked(), {read: 1, generic: false, picks: {}, marks: {}, rename: false, names: {}, checked: []});
await serve();
assert.ok(!$("main-body").inert); nothingWaits("preview");
assert.deepEqual(names(), ["CPT-03 Carpet tile", "Polished concrete", "Raised floor", "WD-01 Oak on sleepers", "WD-05 Walnut",
  "Painted gypsum", "Skylight", "Zinc over oak soffit"], "to do, and only types in use: TL-01 Porcelain has none");
assert.deepEqual(headings(), ["Floors", "Ceilings", "Roofs"]);
assert.deepEqual(showCounts(), ["To do 8", "No Type Mark yet 3", "Mismatch 3", "Needs a decision 2", "No Material Mark 2", "In sync 2",
  "Shared marks 0", "All 12"]);
assert.ok(showChoice("To do").querySelector("input").checked);
assert.equal(categoryCount("Floors"), "7"); assert.equal(categoryCount("Ceilings"), "3"); assert.equal(categoryCount("Roofs"), "2");
assert.equal(categoryCount("Generic Models"), "", "not read yet");
assert.ok(categoryBox("Floors").checked); assert.ok(!categoryBox("Generic Models").checked);
assert.equal($("scope-view-words").textContent, "In this view: Level 1"); assert.ok(!$("scope-view").disabled);
assert.equal($("chk-placed").parentNode.textContent.trim(), "Only types that are placed");
assert.equal($("list-keys").textContent, "Up and Down move between types. Space checks one, Enter opens it.");
assert.ok($("scope-whole").checked); assert.ok($("scope-selected").disabled); assert.ok(shown("selected-note"));
assert.match($("selected-note").textContent, /Select .* in Revit, then press Read again\./);
assert.ok($("chk-placed").checked); assert.ok(!$("chk-rename").checked);
assert.equal($("rename-words").textContent, "In this project, CPT-03 Carpet tile would become CPT-01 Carpet tile.");
assert.equal(note(), "Check the types to change. Each gets the Mark of its finish material as its Type Mark.");
assert.ok(locked(run()) && !problem());
assert.equal(label(), "Write Type Marks"); assert.equal(state(), "Nothing checked");
assert.ok(!shown("result")); assert.ok(!shown("only-bar")); assert.ok(shown("list-keys"));
assert.equal(pill("CPT-03 Carpet tile"), "Mismatch"); assert.equal(pill("WD-01 Oak on sleepers"), "No Type Mark yet");
assert.equal(mark("WD-01 Oak on sleepers").value, "WD-01");
assert.equal(row("WD-01 Oak on sleepers").querySelector(".tm-now").textContent, "empty");
assert.equal(row("CPT-03 Carpet tile").querySelector(".tm-now").textContent, "CPT-03");
assert.equal(row("CPT-03 Carpet tile").querySelector(".tm-matname").textContent, "Carpet tile");
assert.equal(row("CPT-03 Carpet tile").querySelector(".tm-matmark").textContent, "CPT-01");
assert.equal(row("CPT-03 Carpet tile").querySelector(".tm-placed").textContent, "2");
assert.equal(row("Polished concrete").querySelector(".tm-matname").textContent, "Needs a pick");
assert.equal(why("Polished concrete"), "Open the row to pick the layer.");
assert.equal(why("Zinc over oak soffit"), "Open the row to pick the layer.");
assert.ok(box("Polished concrete").disabled, "nothing to write yet");
assert.ok(!box("WD-01 Oak on sleepers").disabled && !box("WD-01 Oak on sleepers").checked);
assert.equal(newName("CPT-03 Carpet tile"), "", "names are off");
assert.equal($("btn-missing").textContent, "Check those without a Type Mark (2)", "not the one with a warning");
assert.ok(locked($("btn-uncheck")) && !locked($("btn-export")));
assert.match(nameButton("CPT-03 Carpet tile").getAttribute("aria-label"),
  /^CPT-03 Carpet tile, Compound floor\. Status Mismatch\. Type Mark CPT-03, new one CPT-01\./);
assert.equal(box("CPT-03 Carpet tile").getAttribute("aria-label"), "Check CPT-03 Carpet tile");
assert.equal(mark("CPT-03 Carpet tile").getAttribute("aria-label"), "New Type Mark of CPT-03 Carpet tile");
assert.equal(spoken[spoken.length - 1], "Ready. 8 types shown. " + note());
assert.equal(rows().filter(r => r.querySelector(".tm-name").getAttribute("tabindex") === "0").length, 1, "one tab stop");
''')

    def test_with_a_selection(self):
        self.run_page(r'''
await open();
assert.ok($("scope-selected").checked); assert.ok(!$("scope-selected").disabled); assert.ok(!shown("selected-note"));
assert.ok(categoryBox("Generic Models").checked, "one is selected");
assert.deepEqual(names(), ["CPT-03 Carpet tile", "Reception counter : ST-01 Stone top"]);
assert.equal(row("CPT-03 Carpet tile").querySelector(".tm-placed").textContent, "1", "as many as are selected");
assert.ok($("chk-placed").disabled); assert.ok(shown("placed-note"));
assert.equal(categoryCount("Generic Models"), "1");
''', "selected")

    def test_from_a_sheet_and_without_types(self):
        self.run_page(r'''
await open();
assert.ok($("scope-view").disabled); assert.equal($("view-note").textContent, "This view shows no floors, ceilings, roofs or Generic Models.");
assert.equal($("scope-view-words").textContent, "In this view: Plans");
assert.ok($("scope-whole").checked);
''', "sheet")
        self.run_page(r'''
await open();
assert.equal(emptyWords(), "No types to show | This project has no floor, ceiling or roof types. Generic Models are off under Categories.");
assert.ok(!shown("type-list")); assert.equal(state(), "No types");
assert.equal(note(), "This project has no floor, ceiling or roof types to change."); assert.ok(locked(run()) && !problem());
assert.ok(locked($("btn-export")) && locked($("btn-missing")) && locked($("btn-uncheck")));
''', "none")

    def test_outside_revit_it_says_so(self):
        self.run_page(r'''
assert.match(note(), /^This window needs Revit\./); assert.equal(state(), "Stopped");
''', before="delete window.chrome.webview; window.chrome = {};")

    def test_a_first_read_that_fails_can_be_tried_again(self):
        self.run_page(r'''
await flush();
await answer(waiting("init_data"), null, "Revit is busy.");
assert.equal(note(), "The types can't be read: Revit is busy. Press Try again.");
assert.ok(problem()); assert.equal(label(), "Try again"); assert.ok(!locked(run()));
assert.equal(state(), "Types not read"); assert.equal(spoken[spoken.length - 1], note());
assert.ok(reported().some(m => m.includes("init_data failed")));
tap(run()); await serve("init_data"); await settle();
assert.ok(!problem()); assert.equal(label(), "Write Type Marks"); assert.equal(names().length, 8);
''')


@unittest.skipUnless(NODE, "Node required")
class ListTests(NodeCase):
    def test_scope_categories_what_to_show_and_search(self):
        self.run_page(r'''
await open();
const before = sent("preview").length;
await scope("view");
assert.deepEqual(names(), ["CPT-03 Carpet tile", "WD-01 Oak on sleepers", "Painted gypsum"]);
assert.equal(categoryCount("Floors"), "3"); assert.equal(showCounts()[0], "To do 3"); assert.equal(showCounts()[7], "All 5");
assert.ok($("chk-placed").disabled && shown("placed-note"));
assert.equal(sent("preview").length, before, "nothing is checked, so Python isn't asked");
await wait(500); assert.equal(spoken[spoken.length - 1], "3 types shown");
await choose("All");
assert.equal(names().length, 5);
await choose("In sync"); assert.deepEqual(names(), ["Limestone 3/4\"", "ACT-01 2x4 grid"]);
await choose("To do");
await act(categoryBox("Floors")); assert.deepEqual(names(), ["Painted gypsum"]);
assert.equal(categoryCount("Floors"), "3", "a category's own box doesn't change its count");
assert.equal(showCounts()[0], "To do 1");
await act(categoryBox("Ceilings"));
assert.equal(emptyWords(), "No category checked | Check a category to list its types.");
await act(categoryBox("Floors")); await act(categoryBox("Ceilings"));
await scope("whole");
type($("type-search"), "oak"); await wait(500);
assert.deepEqual(names(), ["WD-01 Oak on sleepers", "Zinc over oak soffit"], "a name, or a material that shows");
assert.equal(spoken.filter(w => w === "2 found").length, 1);
assert.equal(showCounts()[0], "To do 2"); assert.equal(categoryCount("Floors"), "1");
type($("type-search"), "cpt-01"); assert.deepEqual(names(), ["CPT-03 Carpet tile"], "the new mark");
type($("type-search"), "walnut 05"); assert.deepEqual(names(), ["WD-05 Walnut"], "every word");
type($("type-search"), "zebra"); assert.deepEqual(names(), []);
assert.equal(emptyWords(), "Nothing found | No type matches your search. Try fewer letters.");
assert.ok(escape().defaultPrevented); assert.equal($("type-search").value, "");
assert.equal(names().length, 8); nothingWaits("close_window");
''')

    def test_types_in_use_are_remembered_and_read_again_keeps_the_choices(self):
        self.run_page(r'''
await open();
await choose("All");
assert.ok(!names().includes("TL-01 Porcelain"));
await act($("chk-placed"));
assert.deepEqual(last("remember").kwargs, {placed_only: false});
await serve("remember"); assert.equal((await control("saved_preference")).value, false);
assert.ok(names().includes("TL-01 Porcelain"));
await control("select", "CPT-03 Carpet tile", "Painted gypsum");
tap($("btn-read"));
assert.ok(locked($("btn-read")) && locked(run())); assert.equal(note(), "Reading the types again…");
assert.deepEqual(last("init_data").kwargs, {});
await serve("init_data"); await settle();
assert.ok(!$("scope-selected").disabled, "now it can be chosen"); assert.ok($("scope-whole").checked, "as before");
assert.ok(showChoice("All").querySelector("input").checked); assert.ok(!$("chk-placed").checked);
await scope("selected"); assert.deepEqual(names(), ["CPT-03 Carpet tile", "Painted gypsum"]);
await act(box("Painted gypsum"));
await control("select");
tap($("btn-read")); await serve("init_data"); await settle();
assert.ok($("scope-whole").checked, "nothing is selected any more");
assert.ok(box("Painted gypsum").checked);
''')

    def test_read_again_keeps_what_was_set_for_generic_models_that_are_hidden(self):
        self.run_page(r'''
await open();
await choose("All");
await act(categoryBox("Generic Models")); await settle();
const top = "Reception counter : ST-01 Stone top";
type(mark(top), "ST-09"); await wait(250); await settle();
await act(categoryBox("Generic Models")); await settle();
assert.ok(!names().includes(top));
tap($("btn-read")); assert.deepEqual(last("init_data").kwargs, {generic: true});
await serve("init_data"); await settle();
assert.ok(!categoryBox("Generic Models").checked);
await act(categoryBox("Generic Models")); await settle();
assert.equal(mark(top).value, "ST-09"); assert.ok(box(top).checked);
''')

    def test_a_name_of_nothing_that_shows(self):
        """Python says which characters count for nothing, and the page doesn't say otherwise."""
        self.run_page(r'''
await open();
await act($("chk-rename"));
await openRow("CPT-03 Carpet tile");
type(nameField("CPT-03 Carpet tile"), "\ufeff"); await wait(250); await settle();
assert.match(detail("CPT-03 Carpet tile").textContent, /The type name has nothing in it that can be seen\./);
assert.ok(!detail("CPT-03 Carpet tile").textContent.includes("It keeps the name it has."));
type(nameField("CPT-03 Carpet tile"), " \u0085 "); await wait(250); await settle();
assert.ok(detail("CPT-03 Carpet tile").textContent.includes("It keeps the name it has."));
''')

    def test_a_view_or_selection_with_none_of_them(self):
        self.run_page(r'''
await open();
await control("only_a_generic_model_in_view"); tap($("btn-read")); await serve("init_data"); await settle();
await scope("view");
assert.equal(emptyWords(), "Nothing here | No floor, ceiling or roof type is placed in this view. Check Generic Models to list those, too.");
assert.ok(!shown("type-list") && !shown("btn-show-all")); assert.ok(locked($("btn-export")));
assert.equal(note(), "Nothing here needs a change. You can still type a Type Mark.");
await act(categoryBox("Generic Models"));
assert.deepEqual(names(), ["Reception counter : ST-01 Stone top"]);
''')

    def test_a_mark_that_is_right_beside_a_name_that_is_not(self):
        self.run_page(r'''
await open();
await control("set_type_mark", "CPT-03 Carpet tile", "CPT-01"); tap($("btn-read")); await serve("init_data"); await settle();
assert.ok(!names().includes("CPT-03 Carpet tile"));
await act($("chk-rename"));
assert.ok(names().includes("CPT-03 Carpet tile"), "its name has the old code"); assert.equal(showCounts()[0], "To do 8");
await act(box("CPT-03 Carpet tile"));
assert.equal(label(), "Write 1 type name");
await act($("chk-rename"));
assert.ok(!names().includes("CPT-03 Carpet tile"));
''')

    def test_nothing_to_do(self):
        self.run_page(r'''
await open();
for (const name of ["CPT-03 Carpet tile", "Raised floor", "WD-01 Oak on sleepers", "WD-05 Walnut", "Painted gypsum", "Skylight"]) {
  await act(box(name));
}
await run_();
await choose("To do");
assert.deepEqual(names(), ["Polished concrete", "Zinc over oak soffit"], "only what needs a decision is left");
await act(categoryBox("Floors")); await act(categoryBox("Roofs"));
assert.equal(emptyWords(), "Nothing to do | Every type here has the mark of its material. Some have no mark to copy.");
assert.ok(shown("btn-show-all")); assert.match(note(), /^Nothing here needs a change\./);
await act($("btn-show-all"));
assert.ok(showChoice("All").querySelector("input").checked); assert.ok(names().length > 0);
''')

    def test_sorting_by_a_column(self):
        self.run_page(r'''
await open();
await choose("All");
tap($("sort-name"));
assert.deepEqual(headings(), []); assert.equal(names()[0], "ACT-01 2x4 grid");
assert.match($("sort-name").getAttribute("aria-label"), /ascending/); assert.equal($("sort-name").getAttribute("data-way"), "up");
tap($("sort-name")); assert.equal(names()[0], "Zinc over oak soffit");
tap($("sort-name")); assert.equal(headings()[0], "Floors", "back to the grouped list");
tap($("sort-status")); assert.equal(pill(names()[0]), "No Type Mark yet"); assert.equal(pill(names()[names().length - 1]), "In sync");
tap($("sort-mark"));
const marks = names().map(n => mark(n).value);
assert.equal(marks[0], "ACT-01"); assert.equal(marks[marks.length - 1], "", "blank marks last");
tap($("sort-mark")); assert.equal(names().map(n => mark(n).value).pop(), "", "both ways");
''')

    def test_four_hundred_types_by_keyboard(self):
        self.run_page(r'''
await open();
await choose("All");
assert.ok(rows().length > 395);
const stops = () => rows().filter(r => r.querySelector(".tm-name").getAttribute("tabindex") === "0").length;
assert.equal(stops(), 1);
const first = nameButton(names()[0]), second = nameButton(names()[1]), lastOne = nameButton(names()[names().length - 1]);
moveFocus(first);
assert.ok(key(first, "ArrowDown").defaultPrevented); assert.equal(document.activeElement, second);
assert.equal(second.getAttribute("tabindex"), "0"); assert.equal(first.getAttribute("tabindex"), "-1"); assert.equal(stops(), 1);
key(second, "End"); assert.equal(document.activeElement, lastOne);
key(lastOne, "Home"); assert.equal(document.activeElement, first);
key(first, "ArrowUp"); assert.equal(document.activeElement, first, "there is no row above");
nothingWaits("preview");
const oak = nameButton("FN-001 Floor 1");
moveFocus(oak);
assert.ok(key(oak, " ").defaultPrevented); await settle();
assert.ok(box("FN-001 Floor 1").checked); assert.equal(spoken.includes("1 checked"), true);
assert.ok(key(oak, " ", {repeat: true}).defaultPrevented); assert.ok(box("FN-001 Floor 1").checked, "a held key doesn't flip it");
key(oak, "Enter");
assert.ok(detail("FN-001 Floor 1")); assert.equal(oak.getAttribute("aria-expanded"), "true");
assert.deepEqual(detail("FN-001 Floor 1").querySelectorAll("button").map(b => b.getAttribute("tabindex")).filter(t => t !== "0"), [], "Tab goes on into it");
assert.equal(mark("FN-001 Floor 1").getAttribute("tabindex"), "0");
key(oak, "ArrowDown"); assert.equal(mark("FN-001 Floor 1").getAttribute("tabindex"), "-1", "not the current row any more");
key(oak, "Enter"); assert.ok(!detail("FN-001 Floor 1"));
const field = mark("FN-001 Floor 1");
moveFocus(field); assert.ok(!key(field, "ArrowLeft").defaultPrevented, "the field's own");
assert.ok(key(field, "ArrowDown").defaultPrevented); assert.equal(document.activeElement, mark(names()[names().indexOf("FN-001 Floor 1") + 1]));
''', "tower")


@unittest.skipUnless(NODE, "Node required")
class CheckingTests(NodeCase):
    def test_by_hand_and_the_foot(self):
        self.run_page(r'''
await open();
const before = sent("preview").length;
tap(box("CPT-03 Carpet tile"));
assert.equal(sent("preview").length, before + 1, "at once"); assert.ok(locked(run()), "until the answer is on screen");
assert.deepEqual(asked().checked, [keyOf("CPT-03 Carpet tile")]); assert.equal(asked().rename, false);
assert.equal(spoken[spoken.length - 1], "1 checked");
await settle();
assert.equal(note(), "1 Type Mark changes in 1 type; it replaces another mark. One Undo takes it all back.");
assert.equal(label(), "Write 1 Type Mark"); assert.ok(!locked(run()) && !problem());
assert.equal(state(), "Nothing written yet");
await act(box("WD-01 Oak on sleepers"));
assert.equal(note(), "2 Type Marks change in 2 types; 1 of them replaces another mark. One Undo takes it all back.");
assert.equal(label(), "Write 2 Type Marks");
await act(box("WD-01 Oak on sleepers")); await wait(500);
assert.equal(label(), "Write 1 Type Mark");
assert.ok(!spoken.slice(-1)[0].includes("Undo"), "after a check, the count is what changed");
assert.ok(!locked($("btn-uncheck")));
await act($("btn-uncheck"));
assert.ok(!box("CPT-03 Carpet tile").checked); assert.match(note(), /^Check the types to change\./); assert.ok(locked(run()));
await act(box("WD-01 Oak on sleepers"));
assert.equal(note(), "1 Type Mark changes in 1 type. One Undo takes it all back.", "nothing is replaced");
''')

    def test_one_button_checks_those_without_a_mark_that_leave_no_doubt(self):
        self.run_page(r'''
await open();
await act(categoryBox("Generic Models"));
assert.equal($("btn-missing").textContent, "Check those without a Type Mark (2)", "the planter has none, too, but isn't counted");
await act($("btn-missing"));
assert.deepEqual(asked().checked.map(k => rows().find(r => r.getAttribute("data-key") === k)).map(nameOf),
  ["WD-01 Oak on sleepers", "Skylight"]);
assert.ok(!box("Raised floor").checked, "it has a warning"); assert.ok(!box("Reception counter : ST-01 Stone top").checked);
assert.equal($("list-note").textContent, "1 type with a warning was left unchecked."); assert.ok(shown("list-note"));
assert.ok(spoken.includes("2 checked. 1 type with a warning was left unchecked."));
assert.ok(locked($("btn-missing"))); assert.equal($("btn-missing").textContent, "Check those without a Type Mark");
assert.equal(label(), "Write 2 Type Marks");
''')

    def test_checked_types_that_go_off_screen_stay(self):
        self.run_page(r'''
await open();
await act(box("CPT-03 Carpet tile")); await act(box("Skylight"));
assert.ok(!shown("hidden-part"));
await scope("view");
assert.deepEqual(asked().checked, [keyOf("CPT-03 Carpet tile")], "only what is on screen");
assert.equal($("hidden-words").textContent, "1 checked type is filtered out and stays as it is.");
assert.equal($("btn-hidden").textContent, "Show it");
assert.equal(label(), "Write 1 Type Mark"); assert.ok(shown("hidden-part"));
type($("type-search"), "gyp"); await settle();
assert.equal($("hidden-words").textContent, "2 checked types are filtered out and stay as they are.");
assert.equal($("btn-hidden").textContent, "Show them");
assert.equal(note(), "Nothing in the list is checked."); assert.ok(locked(run())); assert.equal(state(), "Nothing in the list is checked");
await act($("btn-hidden"));
assert.deepEqual(names(), ["CPT-03 Carpet tile", "Skylight"]); assert.ok(shown("only-bar"));
assert.match($("only-words").textContent, /^Checked types · 2\./);
assert.ok(box("CPT-03 Carpet tile").checked && box("Skylight").checked);
assert.ok(!shown("hidden-part")); assert.equal(label(), "Write 2 Type Marks");
assert.equal(document.activeElement, nameButton("CPT-03 Carpet tile"));
assert.equal($("type-search").value, "", "the search steps aside, so that it agrees with the list");
assert.equal(categoryCount("Floors"), "3", "and so do the counts");
await act($("btn-only-off"));
assert.equal($("type-search").value, "gyp");
assert.ok(!shown("only-bar")); assert.deepEqual(names(), ["Painted gypsum"], "the search is back");
type($("type-search"), ""); await settle();
assert.equal(names().length, 3);
''')

    def test_someone_else_has_a_type(self):
        self.run_page(r'''
await open();
const owner = name => { const p = row(name).querySelector(".tm-owner"); return p.hidden ? "" : p.textContent; };
assert.equal(owner("CPT-03 Carpet tile"), "ana.reyes is editing this type.", "before it is checked");
assert.equal(owner("WD-05 Walnut"), ""); assert.ok(!mark("CPT-03 Carpet tile").getAttribute("aria-invalid"), "nothing is wrong with the mark");
assert.match(nameButton("CPT-03 Carpet tile").getAttribute("aria-label"), /ana\.reyes is editing it\./);
await act(box("CPT-03 Carpet tile"));
assert.equal(note(), "ana.reyes is editing the only checked type in the list. Once it is free, reload the latest in Revit, then press Read again.");
assert.ok(locked(run())); assert.equal(why("CPT-03 Carpet tile"), "", "it is said once"); assert.equal(owner("CPT-03 Carpet tile"), "ana.reyes is editing this type.");
await act(box("WD-05 Walnut"));
assert.equal(note(), "1 Type Mark changes in 1 type; it replaces another mark. In this workshared project, Revit may not be able to undo it. " +
  "The report keeps the old marks and names. ana.reyes is editing CPT-03 Carpet tile, so it will be left as it is.");
''', "shared")

    def test_an_answer_that_comes_too_late_has_the_new_list_in_it(self):
        """Somebody goes on checking while the list is on its way. The next answer brings it again, or the row would keep an old mark."""
        self.run_page(r'''
await open();
await control("set_type_mark", "WD-01 Oak on sleepers", "NEW-1");
tap(box("Skylight"));
tap(box("Raised floor"));
await serve(); await settle();
assert.equal(row("WD-01 Oak on sleepers").querySelector(".tm-now").textContent, "NEW-1");
const before = sent("preview").length;
await act(box("Skylight"));
assert.ok(sent("preview").length > before); assert.equal(row("WD-01 Oak on sleepers").querySelector(".tm-now").textContent, "NEW-1");
''')

    def test_revit_does_not_say_whether_it_took_everything_back(self):
        self.run_page(r'''
await open();
await act(box("WD-01 Oak on sleepers"));
await control("cannot_take_back");
tap(run()); await serve("apply"); await settle();
assert.equal($("result-title").textContent, "The change may be partly there");
assert.match($("result-undo").textContent, /may not be able to undo it/);
assert.match($("result-next").textContent, /^Look at the checked types in Revit before/);
assert.doesNotMatch($("result").textContent, /not changed|Nothing was/); assert.equal(state(), "Look at the project");
''', "shared")

    def test_a_typed_mark_that_is_only_white_space_to_python(self):
        self.run_page(r'''
await open();
type(mark("WD-01 Oak on sleepers"), "\u0085"); await wait(250); await serve(); await settle();
dispatch(mark("WD-01 Oak on sleepers"), "blur");
assert.deepEqual(asked().marks, {}); assert.ok(!box("WD-01 Oak on sleepers").checked);
''')

    def test_a_pick_that_is_lost(self):
        self.run_page(r'''
await open();
await openRow("Zinc over oak soffit");
await act(radios("Zinc over oak soffit")[2]);
assert.equal(mark("Zinc over oak soffit").value, "WD-01"); assert.match(detail("Zinc over oak soffit").textContent, /You picked the layer\./);
await control("set_mark", "Oak, white", ""); tap($("btn-read")); await serve("init_data"); await settle();
assert.match(why("Zinc over oak soffit"), /Pick again\./); assert.ok(locked(run()));
assert.ok(!radios("Zinc over oak soffit").some(r => r.checked)); assert.doesNotMatch(detail("Zinc over oak soffit").textContent, /You picked/);
await act(radios("Zinc over oak soffit")[0]);
assert.equal(mark("Zinc over oak soffit").value, "MT-01"); assert.equal(why("Zinc over oak soffit"), ""); assert.ok(!locked(run()));
''')

    def test_the_report_has_the_type_that_was_left(self):
        self.run_page(r'''
await open();
await act(box("CPT-03 Carpet tile")); await act(box("WD-01 Oak on sleepers"));
tap(run()); await serve("apply"); await settle();
assert.equal($("result-title").textContent, "Done, but not all of it");
assert.match($("result-lists").textContent, /CPT-03 Carpet tileLeft as it is, because ana\.reyes is editing it\./);
assert.equal($("result-next").textContent, "Check more types to write them.");
''', "shared")

    def test_a_mark_that_changes_in_revit_is_said(self):
        self.run_page(r'''
await open();
await act(box("WD-01 Oak on sleepers")); await act(box("Skylight")); await wait(900);
await control("set_mark", "Oak, white", "WD-77"); tap($("btn-read")); await serve("init_data"); await settle(); await wait(900);
assert.match(spoken.join(" "), /WD-01 Oak on sleepers: new Type Mark WD-77\./); assert.doesNotMatch(spoken.join(" "), /Skylight: new/);
''')

    def test_several_types_that_others_have(self):
        self.run_page(r'''
await open();
const again = async () => { tap($("btn-read")); await serve("init_data"); await settle(); };
await control("take", "WD-05 Walnut", "ana.reyes"); await again();
await act(box("CPT-03 Carpet tile")); await act(box("WD-05 Walnut"));
assert.equal(note(), "ana.reyes is editing both checked types in the list. Once they are free, reload the latest in Revit, then press Read again.");
await act(box("Skylight"));
assert.match(note(), / ana\.reyes is editing CPT-03 Carpet tile and WD-05 Walnut, so they will be left as they are\.$/);
await control("take", "WD-05 Walnut", "ben.k"); await again();
assert.match(note(), / ana\.reyes is editing CPT-03 Carpet tile and ben\.k is editing WD-05 Walnut, so they will be left as they are\.$/);
await control("take", "Painted gypsum", "ben.k"); await again(); await act(box("Painted gypsum"));
assert.match(note(), / Other people are editing 3 of the checked types, so they will be left as they are\.$/);
''', "shared")


@unittest.skipUnless(NODE, "Node required")
class PickingAndTypingTests(NodeCase):
    def test_picking_a_layer_checks_the_type(self):
        self.run_page(r'''
await open();
await openRow("Polished concrete");
assert.deepEqual(row("Polished concrete").scrolled, {block: "nearest"}, "what opened is brought into view");
assert.match(detail("Polished concrete").textContent, /Clear sealer, which has no Material Mark/);
assert.equal(why("Polished concrete"), "", "an open row doesn't say to open it");
assert.equal(detail("Polished concrete").querySelector("legend").textContent, "Which layer sets the Type Mark?");
assert.deepEqual(radios("Polished concrete").map(r => [r.disabled, r.checked]), [[true, false], [false, false]]);
assert.match(partWords("Polished concrete")[0], /has no Material Mark/);
assert.match(partWords("Polished concrete")[1], /Concrete, polished · CN-01/);
await act(radios("Polished concrete")[1]); await wait(500);
assert.match(Object.values(asked().picks)[0], /^layer:1:[0-9a-f-]+$/);
assert.deepEqual(asked().checked, [keyOf("Polished concrete")]);
assert.ok(box("Polished concrete").checked); assert.equal(mark("Polished concrete").value, "CN-01");
assert.equal(pill("Polished concrete"), "No Type Mark yet", "the row stays until the list is asked for again");
assert.equal(label(), "Write 1 Type Mark");
assert.ok(radios("Polished concrete")[1].checked); assert.match(tagOf(parts("Polished concrete")[1]), /Sets the Type Mark/);
assert.ok(spoken.includes("Polished concrete: new Type Mark CN-01."));
assert.equal(document.activeElement, radios("Polished concrete")[1], "the keyboard stays where it was");
''')

    def test_the_tools_choice_is_marked_and_picking_it_again_goes_back(self):
        self.run_page(r'''
await open();
await openRow("Zinc over oak soffit");
assert.deepEqual(radios("Zinc over oak soffit").map(r => r.disabled), [false, true, false]);
assert.ok(!parts("Zinc over oak soffit").some(p => /Chosen by the tool/.test(p.textContent)), "it didn't choose");
await openRow("CPT-03 Carpet tile");
assert.ok(!detail("Zinc over oak soffit"), "one at a time");
assert.match(tagOf(parts("CPT-03 Carpet tile")[0]), /Chosen by the tool · Sets the Type Mark/);
assert.ok(radios("CPT-03 Carpet tile")[0].checked);
await act(box("CPT-03 Carpet tile")); await act(box("CPT-03 Carpet tile"));
await act(radios("CPT-03 Carpet tile")[0]);
assert.deepEqual(asked().picks, {}); assert.ok(box("CPT-03 Carpet tile").checked, "picking checks");
await openRow("Raised floor");
assert.match(tagOf(parts("Raised floor")[1]), /Chosen by the tool/);
''')

    def test_picking_in_the_drawing_and_back(self):
        self.run_page(r'''
await open();
await openRow("Zinc over oak soffit");
const bar = index => parts("Zinc over oak soffit")[index].querySelector(".tm-bar-cell");
assert.ok(!bar(1).classList.contains("tm-pickable"));
await act(bar(2)); assert.equal(mark("Zinc over oak soffit").value, "WD-01"); assert.ok(box("Zinc over oak soffit").checked);
await act(bar(0)); assert.equal(mark("Zinc over oak soffit").value, "MT-01");
assert.match(Object.values(asked().picks)[0], /^layer:0:/);
''')

    def test_typing_a_mark_and_going_back(self):
        self.run_page(r'''
await open();
const field = () => mark("WD-01 Oak on sleepers");
type(field(), "OAK-9");
assert.ok(locked(run()), "from the first keystroke");
assert.ok(box("WD-01 Oak on sleepers").checked);
const before = sent("preview").length;
await wait(200); type(field(), "OAK-90"); await wait(200);
assert.equal(sent("preview").length, before, "not while typing");
await wait(50); assert.equal(sent("preview").length, before + 1);
assert.deepEqual(Object.values(asked().marks), ["OAK-90"]);
await settle();
assert.ok(!locked(run())); assert.equal(field().value, "OAK-90");
assert.ok(field().classList.contains("tm-typed-mark"));
const typed = row("WD-01 Oak on sleepers").querySelector(".tm-typed");
assert.ok(!typed.hidden); assert.match(typed.textContent, /Typed/);
assert.equal(row("WD-01 Oak on sleepers").querySelector(".tm-matname").textContent, "Your own mark");
assert.match(nameButton("WD-01 Oak on sleepers").getAttribute("aria-label"), / Typed\. Checked\./);
await openRow("WD-01 Oak on sleepers");
assert.match(detail("WD-01 Oak on sleepers").textContent, /You typed this Type Mark\. It is used instead of the material's\./);
await openRow("WD-01 Oak on sleepers");
const reset = typed.querySelector("button");
assert.equal(reset.getAttribute("aria-label"), "Use the material's mark for WD-01 Oak on sleepers");
await act(reset);
assert.equal(field().value, "WD-01"); assert.ok(typed.hidden); assert.deepEqual(asked().marks, {});
assert.ok(!box("WD-01 Oak on sleepers").checked, "only the typing had checked it");
assert.equal(document.activeElement, field());
// Emptying it goes back, too, but is not written over while the field has the keyboard.
await act(box("WD-01 Oak on sleepers"));
type(field(), "X"); type(field(), ""); await wait(250); await settle();
assert.equal(field().value, "", "still being typed in");
assert.ok(box("WD-01 Oak on sleepers").checked, "it was checked before");
moveFocus($("type-search")); dispatch(field(), "change");
assert.equal(field().value, "WD-01");
// A mark that the type has already is nothing to write.
type(mark("CPT-03 Carpet tile"), "CPT-03"); await wait(250); await settle();
assert.equal(pill("CPT-03 Carpet tile"), "In sync"); assert.ok(!box("CPT-03 Carpet tile").checked);
assert.equal(mark("CPT-03 Carpet tile").value, "CPT-03");
''')

    def test_a_row_being_typed_in_is_not_redrawn_and_a_late_answer_is_dropped(self):
        self.run_page(r'''
await open();
const field = mark("WD-01 Oak on sleepers");
type(field, "A"); await wait(250);
const slow = waiting("preview");
type(field, "AB ");
await answer(slow, (await python(slow)).result);
assert.equal(mark("WD-01 Oak on sleepers"), field, "the same field"); assert.equal(field.value, "AB ");
assert.equal(document.activeElement, field); assert.ok(locked(run()), "the answer was for an older mark");
await wait(250); await settle();
assert.equal(field.value, "AB ", "Python trims it, the field keeps what was typed");
assert.ok(!locked(run()));
tap(box("CPT-03 Carpet tile"));
const old = waiting("preview"); old.answered = true;
const reply = await python(old);
tap(box("WD-05 Walnut"));
await answer(old, reply.result);
assert.ok(locked(run()), "nothing from the old answer");
await settle(); assert.equal(label(), "Write 3 Type Marks");
''')

    def test_a_press_while_typing_waits_for_the_answer(self):
        self.run_page(r'''
await open();
type(mark("WD-01 Oak on sleepers"), "OAK");
tap(run()); nothingWaits("apply");
assert.equal(sent("preview").filter(m => !m.answered).length, 1, "sent at once");
assert.equal(note(), "The preview is updating. Check it, then press the button again.");
await settle();
assert.match(note(), /^Check the preview, then press again\. 1 Type Mark changes/);
tap(run()); assert.equal(last("apply").kwargs.revision, model.revision);
''')

    def test_a_slow_answer_says_so(self):
        self.run_page(r'''
await open();
tap(box("Skylight"));
await wait(399); assert.notEqual(state(), "Updating the preview…");
await wait(2);
assert.equal(state(), "Updating the preview…"); assert.equal(note(), "Updating the preview…");
await settle();
assert.notEqual(state(), "Updating the preview…");
''')

    def test_a_failed_preview_can_be_tried_again(self):
        self.run_page(r'''
await open();
await act(box("Skylight"));
await control("away", true);
type(mark("Skylight"), "GL-2"); await wait(250); await settle();
assert.equal(label(), "Try again"); assert.ok(problem() && !locked(run()));
assert.match(note(), /^The preview can't be made: Another project is active in Revit\./);
assert.equal($("preview-problem").textContent, "The list is not current."); assert.equal(state(), "Preview not current");
assert.ok(locked($("btn-export")));
await control("away", false);
tap(run()); nothingWaits("apply"); await settle();
assert.equal(label(), "Write 1 Type Mark"); assert.ok(!shown("preview-problem"));
''')


@unittest.skipUnless(NODE, "Node required")
class NameTests(NodeCase):
    def test_off_on_suggested_typed_kept(self):
        self.run_page(r'''
await open();
await act(box("CPT-03 Carpet tile"));
await openRow("CPT-03 Carpet tile");
assert.ok(!detail("CPT-03 Carpet tile").querySelector(".tm-name-field"), "names are off");
await act($("chk-rename"));
assert.equal(asked().rename, true);
assert.equal(newName("CPT-03 Carpet tile"), "New name: CPT-01 Carpet tile");
assert.equal(label(), "Write 1 Type Mark and 1 type name");
assert.equal(note(), "1 Type Mark and 1 name change in 1 type; the Type Mark replaces another mark. One Undo takes it all back.");
const field = () => nameField("CPT-03 Carpet tile");
const [keep, use] = nameButtonsIn("CPT-03 Carpet tile");
assert.equal(keep.textContent, "Keep the name"); assert.equal(use.textContent, "Use the suggestion");
assert.equal(field().value, "CPT-01 Carpet tile"); assert.match(detail("CPT-03 Carpet tile").textContent, /Suggested: CPT-01 Carpet tile/);
assert.ok(locked(use), "it is the suggestion already"); assert.ok(!locked(keep));
await act(keep);
assert.deepEqual(Object.values(asked().names), [""]);
assert.equal(newName("CPT-03 Carpet tile"), "Keeps its name"); assert.equal(field().value, "CPT-03 Carpet tile");
assert.ok(box("CPT-03 Carpet tile").checked, "the mark still goes"); assert.equal(label(), "Write 1 Type Mark");
assert.ok(!locked(use));
await act(use);
assert.deepEqual(asked().names, {}); assert.equal(newName("CPT-03 Carpet tile"), "New name: CPT-01 Carpet tile");
type(field(), "Carpet, blue"); assert.ok(locked(run()));
await wait(250); await settle();
assert.equal(newName("CPT-03 Carpet tile"), "New name: Carpet, blue"); assert.equal(field().value, "Carpet, blue");
type(field(), ""); await wait(250); await settle();
assert.equal(newName("CPT-03 Carpet tile"), "Keeps its name"); assert.equal(field().value, "", "not written over while typing");
moveFocus($("type-search")); dispatch(field(), "change");
assert.equal(field().value, "CPT-03 Carpet tile");
// Names off again: what was typed is kept, and nothing changes a name.
await act($("chk-rename"));
assert.equal(newName("CPT-03 Carpet tile"), ""); assert.equal(label(), "Write 1 Type Mark");
''')

    def test_a_name_problem_is_said_in_the_row_and_the_foot_goes_to_it(self):
        self.run_page(r'''
await open();
await act($("chk-rename"));
await openRow("CPT-03 Carpet tile");
type(nameField("CPT-03 Carpet tile"), "wd-05 walnut"); await wait(250); await settle(); await wait(500);
assert.equal(why("CPT-03 Carpet tile"), "", "open, it is under the field, once");
assert.equal(nameField("CPT-03 Carpet tile").getAttribute("aria-invalid"), "true");
assert.match(detail("CPT-03 Carpet tile").textContent, /Another type already uses the name "WD-05 Walnut"\./);
await openRow("CPT-03 Carpet tile");
assert.match(why("CPT-03 Carpet tile"), /^Name: Another type already uses the name "WD-05 Walnut"\./, "closed, the row says it");
assert.ok(row("CPT-03 Carpet tile").querySelector(".tm-why").classList.contains("tm-bad"));
await openRow("CPT-03 Carpet tile");
assert.ok(spoken.some(w => w.includes("Another type already uses the name")));
assert.equal(label(), "Write 1 Type Mark", "the mark still goes"); assert.ok(!problem());
assert.match(note(), / 1 checked type gets its Type Mark but not its new name, because the name can't be used\.$/);
assert.ok(shown("btn-goto"));
await openRow("WD-05 Walnut");
tap($("btn-goto")); assert.ok(detail("CPT-03 Carpet tile")); assert.equal(document.activeElement, nameButton("CPT-03 Carpet tile"));
// Without a mark to write, it is what stands in the way.
await act(box("CPT-03 Carpet tile")); await act(box("CPT-03 Carpet tile"));
type(mark("CPT-03 Carpet tile"), "CPT-03"); await wait(250); await settle();
assert.equal(note(), "1 checked type has a Type Mark or a name that needs a change."); assert.ok(problem() && locked(run()));
assert.ok(box("CPT-03 Carpet tile").checked && !box("CPT-03 Carpet tile").disabled, "it can be taken back");
''')

    def test_a_run_says_which_names_stayed(self):
        self.run_page(r'''
await open();
await act($("chk-rename"));
await act(box("CPT-03 Carpet tile"));
await openRow("CPT-03 Carpet tile");
type(nameField("CPT-03 Carpet tile"), "WD-05 Walnut"); await wait(250); await settle();
await run_();
assert.equal($("result-title").textContent, "Done, but not all of it");
assert.equal($("result-summary").textContent, "1 Type Mark written.");
const stayed = /Name: not changed\. Another type already uses the name "WD-05 Walnut"\./;
assert.match($("result-lists").textContent, new RegExp("Problems.*CPT-03 Carpet tile.*" + stayed.source));
assert.equal(document.body.getAttribute("data-state"), "partial"); assert.equal(state(), "Partly written");
tap($("btn-copy")); await flush();
assert.match(copied, /\nProblems\nCPT-03 Carpet tile: Name: not changed\. Another type already uses the name "WD-05 Walnut"\.\n/);
''')

    def test_a_name_that_cant_be_used_is_only_a_note_until_its_type_is_checked(self):
        self.run_page(r'''
await open();
await act($("chk-rename"));
await openRow("CPT-03 Carpet tile");
type(nameField("CPT-03 Carpet tile"), "WD-05 Walnut"); await wait(250); await settle();
const said = () => detail("CPT-03 Carpet tile").querySelectorAll("p").find(p => /already uses/.test(p.textContent));
assert.ok(said().classList.contains("ws-problem")); assert.equal(nameField("CPT-03 Carpet tile").getAttribute("aria-invalid"), "true");
await act(box("CPT-03 Carpet tile"));
assert.ok(!said().classList.contains("ws-problem")); assert.ok(!nameField("CPT-03 Carpet tile").getAttribute("aria-invalid"));
await openRow("CPT-03 Carpet tile");
const note_ = row("CPT-03 Carpet tile").querySelector(".tm-why");
assert.match(why("CPT-03 Carpet tile"), /^Name: Another type/);
assert.ok(note_.classList.contains("tm-quiet") && !note_.classList.contains("tm-bad"));
await act(box("CPT-03 Carpet tile"));
assert.ok(note_.classList.contains("tm-bad") && !note_.classList.contains("tm-quiet"));
''')

    def test_a_name_that_revit_would_not_take(self):
        self.run_page(r'''
await open();
await act($("chk-rename"));
await openRow("CPT-03 Carpet tile");
type(nameField("CPT-03 Carpet tile"), "a:b"); await wait(250); await settle();
await openRow("CPT-03 Carpet tile");
assert.match(why("CPT-03 Carpet tile"), /^Name: Revit does not allow : in a type name\./);
''')


@unittest.skipUnless(NODE, "Node required")
class GenericTests(NodeCase):
    def test_on_request_and_a_blocked_type(self):
        self.run_page(r'''
await open();
tap(categoryBox("Generic Models"));
assert.equal(asked().generic, true);
assert.equal($("generic-note").textContent, "Reading the Generic Models. This can take a while in a large project.");
assert.ok(shown("generic-note")); assert.equal(note(), $("generic-note").textContent); assert.equal(state(), "Reading Generic Models…");
assert.ok(spoken.includes("Reading the Generic Models. This can take a while in a large project."));
await settle();
assert.ok(!shown("generic-note"));
assert.ok(categoryCount("Generic Models") !== "");
assert.ok(names().includes("Reception counter : ST-01 Stone top"));
await choose("All");
const bench = "Bench : 72\"";
assert.ok(box(bench).disabled); assert.ok(mark(bench).disabled);
assert.equal(why(bench), "Can't be checked: open the row to see why.");
moveFocus(nameButton(bench));
key(nameButton(bench), " "); assert.ok(!box(bench).checked);
assert.match(spoken[spoken.length - 1], /^Bench : 72" can't be checked\. The finish is set on each instance/);
await openRow(bench);
assert.match(detail(bench).textContent, /The finish is set on each instance/);
assert.ok(radios(bench).every(r => r.disabled));
assert.ok(parts(bench).every(p => !p.querySelector(".tm-bar-cell")), "no drawing for what has no layers");
// Turning them off keeps what was set up, and Python still reads them.
await act(box("Reception counter : ST-01 Stone top"));
await act(categoryBox("Generic Models"));
assert.ok(!names().includes("Reception counter : ST-01 Stone top"));
assert.equal(asked().generic, true); assert.deepEqual(asked().checked, []);
assert.ok(shown("hidden-part"));
''')

    def test_parts_of_a_glazing_and_an_in_place_type_keeps_its_name(self):
        self.run_page(r'''
await open();
await openRow("Skylight");
assert.equal(detail("Skylight").querySelector("legend").textContent, "Which material sets the Type Mark?");
assert.deepEqual(radios("Skylight").map(r => [r.disabled, r.checked]), [[false, true], [true, false]]);
assert.ok(!detail("Skylight").querySelector(".tm-bar-cell"));
await act(categoryBox("Generic Models"));
await act($("chk-rename"));
await openRow("Planter : Planter");
assert.ok(!detail("Planter : Planter").querySelector(".tm-name-field"));
assert.match(detail("Planter : Planter").textContent, /The tool leaves this type's name as it is\./);
''')


@unittest.skipUnless(NODE, "Node required")
class SectionTests(NodeCase):
    def test_layers_are_drawn_to_scale_as_far_as_they_stay_readable(self):
        self.run_page(r'''
await open();
await openRow("CPT-03 Carpet tile");
const carpet = parts("CPT-03 Carpet tile");
const bar = index => carpet[index].querySelector(".tm-bar-cell");
assert.equal(bar(0).style.minHeight, "34px", "a thin finish still shows");
assert.ok(bar(1).classList.contains("tm-membrane")); assert.ok(bar(1).querySelector(".tm-membrane-line")); assert.ok(!bar(1).querySelector(".tm-fill"));
assert.equal(bar(2).style.minHeight, "84px");
assert.equal(bar(0).querySelector(".tm-fill").style.background, "#58606e");
assert.ok(bar(2).classList.contains("tm-core"));
assert.ok(carpet[2].classList.contains("tm-core-first") && carpet[2].classList.contains("tm-core-last"));
assert.match(carpet[2].textContent, /Structure · 6" · core/);
assert.match(carpet[1].textContent, /Membrane/);
assert.deepEqual(detail("CPT-03 Carpet tile").querySelectorAll(".tm-side").map(p => p.textContent), ["Top"]);
await openRow("Painted gypsum");
assert.deepEqual(detail("Painted gypsum").querySelectorAll(".tm-side").map(p => p.textContent), ["Room side"]);
assert.match(partWords("Painted gypsum")[2], /0\.01"/);
assert.equal(parts("Painted gypsum")[2].querySelector(".tm-bar-cell").style.minHeight, "34px");
await openRow("Zinc over oak soffit");
assert.deepEqual(detail("Zinc over oak soffit").querySelectorAll(".tm-side").map(p => p.textContent), ["Top", "Underside"]);
assert.ok(parts("Zinc over oak soffit")[1].querySelector(".tm-fill").classList.contains("tm-nocolor"), "no color");
''')

    def test_thick_layers_stop_growing_and_a_color_that_is_none_is_not_used(self):
        self.run_page(r'''
await flush(); window.ToolMotion.toggle();
await serve("init_data", data => {
  const oak = data.types.find(t => t.name === "WD-01 Oak on sleepers");
  oak.parts[0].color = "javascript:alert(1)";
  oak.parts[1].color = "red";
  oak.parts[2].width = 5;
});
await settle();
await openRow("WD-01 Oak on sleepers");
const oak = parts("WD-01 Oak on sleepers");
for (const index of [0, 1]) {
  assert.equal(oak[index].querySelector(".tm-fill").style.background, "");
  assert.ok(oak[index].querySelector(".tm-fill").classList.contains("tm-nocolor"));
}
assert.equal(oak[2].querySelector(".tm-bar-cell").style.minHeight, "96px");
''')

    def test_a_row_says_that_there_is_something_to_read(self):
        self.run_page(r'''
await open();
await choose("All");
const flag = row("Limestone 3/4\"").querySelector(".tm-flag");
assert.equal(flag.textContent, "1 warning, open to read");
assert.match(nameButton("Limestone 3/4\"").getAttribute("aria-label"), / 1 warning\./);
assert.equal(why("Concrete slab 6\""), "Open the row to see why.");
await openRow("Limestone 3/4\"");
assert.match(detail("Limestone 3/4\"").textContent, /painted faces/);
assert.equal(flag.textContent, "1 warning", "it is open");
await openRow("Plain");
assert.match(detail("Plain").textContent, /A Basic ceiling has no layers/);
''')


@unittest.skipUnless(NODE, "Node required")
class SharedMarkTests(NodeCase):
    def test_a_badge_shows_who_shares_a_mark(self):
        self.run_page(r'''
await open();
assert.ok(badge("WD-05 Walnut").hidden);
type(mark("WD-05 Walnut"), "CPT-01"); await wait(250); await settle();
await act(box("CPT-03 Carpet tile"));
assert.equal(badge("CPT-03 Carpet tile").textContent, "Shared by 2");
assert.equal(badge("WD-05 Walnut").textContent, "Shared by 2");
assert.equal(showCounts()[6], "Shared marks 2");
await choose("Shared marks"); assert.deepEqual(names(), ["CPT-03 Carpet tile", "WD-05 Walnut"]); assert.ok(shown("shared-note"));
await choose("To do");
assert.ok(!shown("shared-note"));
await act(box("Skylight"));
assert.match(nameButton("WD-05 Walnut").getAttribute("aria-label"), / Shares its mark with 1 other type\./);
type($("type-search"), "cpt-01"); await settle();
await act(badge("WD-05 Walnut"));
assert.equal($("type-search").value, "");
assert.deepEqual(names(), ["CPT-03 Carpet tile", "WD-05 Walnut"]);
assert.equal($("only-words").textContent, "Shared mark CPT-01 · Floors · 2 types.");
assert.ok(shown("shared-note")); assert.equal($("shared-note").textContent, "A shared mark can be right: the same finish on two build-ups.");
assert.equal(document.activeElement, badge("WD-05 Walnut"));
assert.equal($("hidden-words").textContent, "1 checked type is filtered out and stays as it is.");
assert.ok(escape().defaultPrevented); await settle();
assert.equal($("type-search").value, "cpt-01", "back as it was");
assert.ok(!shown("only-bar")); assert.deepEqual(names(), ["CPT-03 Carpet tile", "WD-05 Walnut"]);
nothingWaits("close_window");
''')


@unittest.skipUnless(NODE, "Node required")
class RunTests(NodeCase):
    def test_a_run_reports_takes_out_what_was_written_and_copies(self):
        self.run_page(r'''
await open();
await act($("chk-rename"));
await act(box("CPT-03 Carpet tile")); await act(box("WD-05 Walnut"));
type(mark("WD-01 Oak on sleepers"), "OAK-1"); await wait(250); await settle();
tap(run());
assert.equal(last("apply").kwargs.revision, model.revision);
assert.ok($("main-body").inert); assert.ok(locked(run()) && locked($("btn-close")));
assert.equal(note(), "Revit is writing the Type Marks…"); assert.equal(state(), "Writing in Revit…");
tap(run()); tap($("btn-close")); assert.equal(sent("apply").length, 1);
windowEvent(NS + ":close-request", {cancelable: true}); nothingWaits("close_window");
assert.ok(escape().defaultPrevented, "Escape waits for Revit"); nothingWaits("close_window");
await serve("apply");
assert.ok(shown("result")); assert.equal($("result-title").textContent, "Done, but not all of it", "WD-05 Walnut keeps its name");
assert.equal($("result-summary").textContent, "3 Type Marks and 2 type names written.");
assert.equal(document.activeElement, $("result")); assert.ok(!shown("result-undo"));
assert.ok(shown("result-written")); assert.ok(!$("result-written").open, "folded when Revit can undo");
const written = $("result-written-list").textContent;
assert.match(written, /CPT-03 Carpet tile: CPT-03 to CPT-01, now called CPT-01 Carpet tile/);
assert.match(written, /WD-05 Walnut: WD-05 to WD-02, now called WD-02 Walnut \(2\)|WD-05 Walnut: WD-05 to WD-02/);
assert.match(written, /WD-01 Oak on sleepers: empty to OAK-1/);
assert.equal($("result-next").textContent, "Open a type to give it another name.");
await settle();
assert.ok(!names().includes("CPT-03 Carpet tile"), "done with");
assert.equal(state(), "Partly written"); assert.ok(locked(run()));
assert.match(note(), /^Check the types to change\./, "the foot says what comes, not what was");
tap($("btn-copy")); await flush();
assert.match(copied, /^Type Mark Sync\nHarbor Library\nDone, but not all of it\n3 Type Marks and 2 type names written\./);
assert.match(copied, /What was written\nCPT-03 Carpet tile: CPT-03 to CPT-01, now called CPT-01 Carpet tile/);
assert.ok(spoken.includes("Report copied."));
tap($("btn-dismiss")); assert.ok(!shown("result")); assert.notEqual(document.activeElement, run());
assert.equal(document.activeElement, $("type-search"));
''')

    def test_shared_marks_after_a_run_and_no_undo(self):
        self.run_page(r'''
await open();
type(mark("WD-05 Walnut"), "MT-02"); await wait(250); await settle();
await act(box("Raised floor"));
await run_();
assert.equal($("result-title").textContent, "Done");
assert.ok(shown("result-undo"));
const undo = "Revit may not be able to undo this. The old marks and names are under What was written. Copy the report to keep them.";
assert.equal($("result-undo").textContent, undo);
assert.ok(spoken.some(words => words.includes(undo)), "said, too");
assert.ok($("result-written").open, "open when it can't");
assert.match($("result-lists").textContent, /Shared marks now.*Floors: 2 types have the Type Mark MT-02\..*the same finish on two build-ups/);
''', "shared")

    def test_a_refused_run_leaves_the_checks_and_says_so_before_the_next_press(self):
        self.run_page(r'''
await open();
await act(box("CPT-03 Carpet tile")); await act(box("WD-01 Oak on sleepers"));
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Nothing was changed");
assert.equal($("result-summary").textContent, "Nothing was changed."); assert.ok(!shown("result-summary"), "the title has said it");
assert.equal(spoken[spoken.length - 1], "Nothing was changed. 2 types were not changed. They are still checked.");
assert.match($("result-lists").textContent, /Problems.*Revit would not take the new Type Mark \(The parameter is locked by another add-in\)\.CPT-03 Carpet tileWD-01 Oak on sleepers/);
assert.equal($("result-next").textContent, "2 types were not changed. They are still checked.");
assert.equal(document.activeElement, $("result")); assert.equal(document.body.getAttribute("data-state"), "failure");
await settle();
assert.ok(box("CPT-03 Carpet tile").checked); assert.equal(state(), "Not written");
assert.match(note(), /^Pressing again tries the 2 types that were not changed\. 2 Type Marks change in 2 types/);
''', "refuses")

    def test_types_with_the_same_reason_are_one_entry(self):
        self.run_page(r'''
await open();
await act(box("CPT-03 Carpet tile")); await act(box("Skylight"));
await run_();
assert.equal($("result-title").textContent, "Nothing was changed"); assert.ok(!shown("result-undo"), "there is nothing to keep");
const entries = $("result-lists").querySelectorAll("li");
assert.equal(entries.length, 1);
const reason = "The central model did not answer, or someone is synchronizing. Try again in a minute.";
assert.equal(entries[0].textContent, reason + "CPT-03 Carpet tileSkylight");
tap($("btn-copy")); await flush();
assert.ok(copied.includes("Nothing was changed\nProblems\n" + reason + "\n  CPT-03 Carpet tile\n  Skylight\n"), copied);
''', "central")

    def test_the_list_of_checked_types_ends_with_a_run(self):
        self.run_page(r'''
await open();
await act(box("CPT-03 Carpet tile"));
type($("type-search"), "gyp"); await settle();
await act($("btn-hidden"));
assert.ok(shown("only-bar"));
await run_();
assert.ok(!shown("only-bar")); assert.equal($("type-search").value, "gyp");
assert.deepEqual(names(), ["Painted gypsum"]);
''')

    def test_a_partial_run(self):
        self.run_page(r'''
await open();
await act($("chk-rename"));
await act(box("CPT-03 Carpet tile"));
await control("odd_names");
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Done, but not all of it");
assert.equal($("result-summary").textContent, "1 Type Mark written.");
assert.match($("result-lists").textContent, /Name: Revit made it CPT-01 Carpet tile \(by an add-in\)\./);
assert.equal($("result-written-list").textContent, "CPT-03 Carpet tile: CPT-03 to CPT-01");
assert.equal($("result-next").textContent, "Open a type to give it another name.");
assert.equal(document.body.getAttribute("data-state"), "partial");
await settle();
assert.equal(state(), "Partly written");
''')

    def test_a_changed_project_is_not_an_error(self):
        self.run_page(r'''
await open();
await act(box("CPT-03 Carpet tile")); await act(box("Skylight"));
await control("set_type_mark", "CPT-03 Carpet tile", "CPT-99");
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Nothing was written");
assert.match($("result-summary").textContent, /^The project changed since the preview, so nothing was written\./);
assert.match($("result-lists").textContent, /CPT-03 Carpet tile.*Its Type Mark is CPT-99 now\./);
assert.ok(!problem()); assert.equal(document.body.getAttribute("data-state"), "ready");
assert.equal(document.activeElement, $("result"));
await settle();
assert.equal(row("CPT-03 Carpet tile").querySelector(".tm-now").textContent, "CPT-99", "the new list");
assert.ok(box("CPT-03 Carpet tile").checked); assert.equal(state(), "Project changed");
assert.match(note(), /^2 Type Marks change in 2 types; 1 of them replaces another mark\./);
''')

    def test_a_run_that_raises(self):
        self.run_page(r'''
await open();
await act(box("Skylight"));
await control("away", true);
tap(run()); await serve("apply");
assert.ok(!$("main-body").inert);
assert.equal($("result-title").textContent, "Nothing was changed");
assert.match($("result-summary").textContent, /^Another project is active in Revit\./);
assert.equal(document.activeElement, $("result"));
await settle();
assert.equal(label(), "Try again");
await control("away", false);
tap(run()); await settle();
assert.ok(!problem()); assert.ok(box("Skylight").checked);
''')

    def test_the_report_of_the_last_run_goes_when_the_next_one_starts(self):
        self.run_page(r'''
await open();
await act(box("Skylight"));
await run_();
assert.ok(shown("result"));
await act(box("WD-01 Oak on sleepers"));
tap(run()); assert.ok(!shown("result"));
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.match(note(), /while Revit was writing/); assert.equal(state(), "Stopped");
assert.equal(document.activeElement, $("btn-close"));
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 1, "also while Revit works");
await serve("apply");
assert.equal(note(), "Revit has finished: 1 Type Mark written. Close this window and run the tool again.");
assert.ok($("main-body").inert); assert.ok(!shown("result")); assert.ok(locked(run()));
assert.equal(sent("close_window").length, 1);
''')

    def test_a_type_that_is_gone(self):
        self.run_page(r'''
await open();
await act(box("Skylight")); await act(box("CPT-03 Carpet tile"));
await control("delete_type", "Skylight");
await control("set_mark", "Oak, white", "WD-09");
moveFocus(nameButton("Skylight"));
comeBack(); await settle();
assert.equal(document.activeElement, $("type-search"), "the row with the keyboard is gone");
assert.equal($("preview-problem").textContent, "Skylight is no longer in the project.");
assert.ok(!names().includes("Skylight"));
assert.equal(mark("WD-01 Oak on sleepers").value, "WD-09", "the new list of types");
assert.ok(box("CPT-03 Carpet tile").checked);
assert.equal(label(), "Write 1 Type Mark");
''')


@unittest.skipUnless(NODE, "Node required")
class ReturningTests(NodeCase):
    def test_a_press_after_coming_back_runs_when_nothing_differs(self):
        self.run_page(r'''
await open();
await act(box("Skylight"));
const before = sent("preview").length;
windowEvent("focus"); assert.equal(sent("preview").length, before, "it never left");
comeBack(); tap(run()); tap(run()); nothingWaits("apply");
assert.equal(note(), "Looking at the project again. If nothing has changed there, Revit makes the change.");
await serve();
assert.equal(sent("apply").length, 1); assert.equal(last("apply").kwargs.revision, model.revision);
assert.ok(spoken.includes("Revit is writing the Type Marks."));
''')

    def test_a_press_after_coming_back_asks_again_when_something_differs(self):
        self.run_page(r'''
await open();
await act(box("Skylight"));
await control("set_type_mark", "Painted gypsum", "X-1");
comeBack(); tap(run()); await settle();
nothingWaits("apply");
assert.match(note(), /^Check the preview, then press again\./);
tap(run()); assert.equal(sent("apply").length, 1);
''')

    def test_a_refresh_alone_does_not_run(self):
        self.run_page(r'''
await open();
await act(box("Skylight"));
comeBack(); await settle(); nothingWaits("apply");
assert.equal(label(), "Write 1 Type Mark");
''')


@unittest.skipUnless(NODE, "Node required")
class ExportAndSelectTests(NodeCase):
    @mock.patch.dict(sys.modules, {"xlsxwriter": types.SimpleNamespace(Workbook=Book)})       # it is pyRevit's, and not everywhere else
    def test_export_what_is_on_screen(self):
        self.run_page(r'''
await open();
await scope("view");
type($("type-search"), "cpt"); await settle();
tap($("btn-export"));
const kwargs = last("export").kwargs;
assert.equal(kwargs.revision, model.revision);
assert.deepEqual(kwargs.keys, [keyOf("CPT-03 Carpet tile")]);
assert.deepEqual(kwargs.facts, [["Shown", "In this view: Level 1"], ["Status", "To do"], ["Categories", "Floors, Ceilings, Roofs"], ["Search", "cpt"]]);
await serve("export");
assert.match($("list-note").textContent, /^Saved 1 type to Type Mark Sync - Harbor Library\.xlsx\.|^Saved 1 type to formwork-preview\.xlsx\./);
tap($("btn-export")); await serve("export");
assert.equal($("list-note").textContent, "Nothing was saved."); assert.ok(!problem());
await control("export_fails");
tap($("btn-export")); await serve("export");
assert.ok($("list-note").classList.contains("tm-bad")); assert.match($("list-note").textContent, /can't be written/);
assert.match(note(), /The list could not be exported\./);
type($("type-search"), ""); await settle();
assert.ok(!shown("list-note"));
''')

    def test_select_in_revit(self):
        self.run_page(r'''
await open();
await openRow("CPT-03 Carpet tile");
const button = () => detail("CPT-03 Carpet tile").querySelector(".tm-select").querySelector("button");
assert.equal(button().textContent, "Select in Revit (2)");
tap(button());
assert.deepEqual(last("select").kwargs, {key: keyOf("CPT-03 Carpet tile"), where: "whole"});
await serve("select");
assert.match(detail("CPT-03 Carpet tile").textContent, /2 selected in Revit\./);
assert.ok(spoken.includes("2 selected in Revit."));
await scope("view");
assert.equal(button().textContent, "Select in Revit (1)");
tap(button()); assert.equal(last("select").kwargs.where, "view"); await serve("select");
await control("away", true);
tap(button()); await serve("select"); await settle();
assert.match(detail("CPT-03 Carpet tile").textContent, /Another project is active/);
''')


@unittest.skipUnless(NODE, "Node required")
class WindowTests(NodeCase):
    def test_escape_lets_go_of_one_thing_at_a_time_and_asks_before_work_is_lost(self):
        self.run_page(r'''
await open();
await openRow("CPT-03 Carpet tile");
assert.ok(escape().defaultPrevented); assert.ok(!detail("CPT-03 Carpet tile"));
assert.equal(document.activeElement, nameButton("CPT-03 Carpet tile")); nothingWaits("close_window");
await act(box("Skylight"));
await run_(); assert.ok(shown("result")); moveFocus($("btn-copy"));
assert.ok(escape().defaultPrevented); assert.ok(!shown("result")); nothingWaits("close_window");
await act(box("WD-01 Oak on sleepers"));
assert.ok(escape().defaultPrevented); assert.ok(dialog()); assert.match(dialog().textContent, /Close Type Mark Sync\?/);
assert.equal(document.activeElement, dialogButtons()[0], "Enter alone doesn't close");
tap(dialogButtons()[0]); await flush(); assert.ok(!dialog()); nothingWaits("close_window");
key($("btn-read"), "Escape"); assert.ok(dialog());
tap(dialogButtons()[1]); await flush(); assert.equal(sent("close_window").length, 1);
''')

    def test_uncheck_all_keeps_picks_and_typed_marks_which_are_work(self):
        self.run_page(r'''
await open();
type(mark("WD-01 Oak on sleepers"), "OAK"); await wait(250); await settle();
await act($("btn-uncheck"));
assert.ok(!box("WD-01 Oak on sleepers").checked); assert.equal(mark("WD-01 Oak on sleepers").value, "OAK");
assert.ok(escape().defaultPrevented); assert.ok(dialog());
''')

    def test_close_never_asks_and_escape_without_work_closes(self):
        self.run_page(r'''
await open();
assert.ok(escape().defaultPrevented); assert.ok(!dialog()); assert.equal(sent("close_window").length, 1);
await act(box("Skylight"));
tap($("btn-close")); assert.ok(!dialog()); assert.equal(sent("close_window").length, 2);
windowEvent(NS + ":close-request", {cancelable: true}); assert.ok(!dialog()); assert.equal(sent("close_window").length, 3);
''')

    def test_a_broken_page_stops(self):
        self.run_page(r'''
await open();
await act(box("Skylight"));
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.equal(state(), "Stopped"); assert.ok($("main-body").inert); assert.ok(locked(run()));
assert.equal(document.activeElement, $("btn-close")); assert.match(note(), /^The page stopped working, so nothing can be changed\./);
assert.equal(spoken[spoken.length - 1], note()); assert.ok(reported().includes("boom"));
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 1);
tap(run()); nothingWaits("apply");
''')

    def test_the_second_firm_runs_the_same_page(self):
        self.run_page(r'''
await open();
await act(box("Skylight"));
await run_();
assert.equal($("result-title").textContent, "Done");
''', name="quillmoor")


if __name__ == "__main__":
    unittest.main()
