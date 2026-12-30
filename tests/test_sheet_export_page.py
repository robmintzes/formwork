# SPDX-License-Identifier: MIT
"""Sheet Export's page: the generated HTML and script over a stand-in document, talking to the web kit's own bridge. The page runs in Node, and what it asks Python is
answered while it runs by the tool's real Python on the stand-in Revit, events and all, so a change on either side of the contract shows here. The look is reviewed
in a browser."""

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

from formwork_engine.adapters.sheet_export import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from formwork_engine.tokens import Color, contrast_ratio
from tests.support import revit_export
from tests.support.sheet_export import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "tool.js")
NODE = shutil.which("node")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- what happens in Revit meanwhile
def _script():
    return sys.modules["export_script"]


def fail(host, method, message="Revit is busy with this project. Finish what you are doing there, then try again."):
    host.failing[method] = message


def mend(host, method):
    host.failing.pop(method, None)


def open_sheet(host, number=None):
    host.doc.ActiveView = host.doc.sheets[number] if number else host.doc.views["plan"]


def changed(host):
    """What the window hears after a transaction."""
    host.window.changed = True
    host.window.project.forget()


def add_sheet(host, number, name):
    host.doc.sheets[number] = revit_export.ViewSheet(host.doc, number, name, [], Current_Revision="1", Drawn_By="RM")
    changed(host)


def remove_sheet(host, number):
    del host.doc.elements[host.doc.sheets.pop(number).Id.Value]
    changed(host)


def remove_setup(host, kind, name):
    del host.doc.setups[kind][name]
    changed(host)


def firm_setups(host, pdf, dwg):
    host.window.settings.update(pdf_setup=pdf, dwg_setup=dwg)


def slow_look(host):
    """One sheet at each call."""
    _script().WHILE = -1


def trouble(host, number, kind, words):
    def refuse(document, options):
        raise revit_export.Refusal(words)
    host.doc.trouble[(number, kind)] = refuse


def unwritable(host, words):
    _script().files.why_not = lambda folder: words


def write(host, name):
    """A file that is in the folder already."""
    (_script().folder / name).write_bytes(b"%PDF-1.4 old")


def no_cache(host):
    """What is in a folder is read each time."""
    _script().FRESH = -1


def step(host, number=1):
    """Let the window do some of what waits, or with 0 all of it."""
    host.window.idle(number or None)


def seconds(host, value):
    """Each file takes this long."""
    clock = [1000.0]

    def time():
        clock[0] += value
        return clock[0]
    _script().runs.time = types.SimpleNamespace(time=time, strftime=_script().runs.time.strftime)


CONTROLS = {function.__name__: function for function in
            (fail, mend, open_sheet, changed, add_sheet, remove_sheet, remove_setup, firm_setups, slow_look, trouble, unwritable, write, no_cache, step, seconds)}


# ---------------------------------------------------------------- the page in Node, Python beside it
BROWSER = r'''
let narrow = false;
const scrolls = [], animations = [];
window.matchMedia = query => ({matches: narrow && query === "(max-width: 760px)", addEventListener() {}});
window.scrollBy = (x, y) => scrolls.push(y);
El.prototype.getAnimations = function () { return []; };
El.prototype.animate = function (frames) { animations.push({element: this, frames}); return {cancel() {}}; };
document.getAnimations = () => [];
document.dispatchEvent = event => { document.on.filter(l => l.name === event.type).forEach(l => l.fn(event)); return true; };
Date.now = () => now;
document.querySelectorAll("input").forEach(input => { if (input.hasAttribute("value")) input.value = input.getAttribute("value"); });
El.prototype.setSelectionRange = function (start, end) { this.selectionStart = start; this.selectionEnd = end; };
'''

HELPERS = r'''
const $ = id => document.getElementById(id);
const flush = async () => { for (let i = 0; i < 4; i++) await new Promise(resolve => setImmediate(resolve)); };
const sent = method => posted.filter(m => m.method === method);
const last = method => { const all = sent(method); assert.ok(all.length, "no " + method); return all[all.length - 1]; };
const choices = method => last(method || "plan").kwargs.choices;
const unanswered = method => sent(method).filter(m => !m.answered);
const waiting = method => { const found = unanswered(method)[0]; assert.ok(found, "nothing waits on " + method); return found; };
const nothingWaits = method => assert.ok(!unanswered(method).length, method + " was sent");
async function deliver(events) { for (const each of events || []) { receive({data: each}); await flush(); } }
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
async function control(name, ...args) { const reply = await ask({control: name, args}); await deliver(reply.events); }
async function wait(ms) { tick(ms); await flush(); }
// Answers the oldest message that waits with what Python really says, and passes on what it tells the page.
async function serve(method) {
  const message = waiting(method), reply = await python(message);
  await answer(message, reply.response.result, reply.response.ok ? null : reply.response.error);
  await deliver(reply.events);
  return reply.response;
}
const CALLS = ["init_data", "active_sheet", "browse", "plan", "execute", "look", "examples", "stop", "open_path", "close_window"];
// Serves all that is asked, and lets the moment after typing pass, until nothing waits.
async function settle() {
  for (let i = 0; i < 500; i++) {
    const next = posted.find(m => !m.answered && CALLS.includes(m.method));
    if (next) { await serve(next.method); continue; }
    if (timers.some(t => t.at <= now + 200)) { await wait(200); continue; }
    return;
  }
  assert.fail("the page does not stop asking");
}
// The window's idle moments, one at a time: each is one step of a run.
const steps = number => control("step", number);
async function finish() { await control("step", 0); await settle(); }

function tap(el, more) {
  assert.ok(el, "nothing to tap");
  if (el.tagName === "label") el = el.querySelector("input");
  if (el.disabled) return;
  keyboard = false;
  dispatch(el, "pointerdown");
  moveFocus(el);
  if (el.tagName !== "input") return dispatch(el, "click", more);
  const was = el.checked, box = el.type === "checkbox";
  el.checked = box ? !was : true;
  dispatch(el, "click", more);
  if (box || !was) dispatch(el, "change");
}
function typeIn(el, value) { el.value = value; dispatch(el, "input"); }
function choose(id, value) { $(id).value = value; dispatch($(id), "change"); }
function windowEvent(type, props) {
  const event = Object.assign({type, defaultPrevented: false, stopped: false, preventDefault() { this.defaultPrevented = true; },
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

const primary = () => $("btn-run"), label = () => $("run-label").textContent, note = () => $("action-note").textContent;
const state = () => $("tool-state").textContent, headline = () => $("headline").textContent;
const locked = el => el.getAttribute("aria-disabled") === "true";
const problem = () => $("foot").classList.contains("problem");
const shown = id => !$(id).hidden;
const words = id => $(id).hidden ? "" : $(id).textContent;

const boxes = () => $("sheet-list").querySelectorAll("input");
const numbers = () => $("sheet-list").querySelectorAll("li").filter(li => !li.hidden).map(li => li.querySelector(".se-pick__number").textContent);
const sheetBox = number => { const found = $("sheet-list").querySelectorAll("li").find(li => li.querySelector(".se-pick__number").textContent === number); assert.ok(found, "no sheet " + number); return found.querySelector("input"); };
const picked = () => boxes().filter(b => b.checked).map(b => b.parentNode.querySelector(".se-pick__number").textContent);
const menuItems = id => $(id).querySelectorAll(".ws-menu__item");
const itemWords = id => menuItems(id).map(i => i.querySelector(".se-item__words").textContent);
function menu(button, id, words) {
  tap($(button));
  const item = menuItems(id).find(i => i.querySelector(".se-item__words").textContent === words);
  assert.ok(item, "no " + words + " in " + itemWords(id));
  tap(item);
}
const which = words => menu("btn-which", "which-menu", words);
const named = words => menu("btn-names", "names-menu", words);
const format = value => tap($("format-" + value));
const rows = () => $("rows").children.filter(r => !r.hidden);
const rowOf = number => { const found = rows().find(r => r.querySelector(".se-number").textContent === number); assert.ok(found, "no row " + number); return found; };
const rowNumbers = () => rows().map(r => r.querySelector(".se-number").textContent);
const nameButtons = number => rowOf(number).querySelectorAll(".se-name");
const nameOf = (number, at) => nameButtons(number)[at || 0].textContent;
const notesOf = number => rowOf(number).querySelectorAll(".se-note").map(n => n.textContent);
const statesOf = number => rowOf(number).querySelectorAll(".se-state").map(n => n.textContent);
const above = () => $("notes").hidden ? [] : $("notes").querySelectorAll("li").map(li => li.textContent);
const columns = () => ["head-pdf", "head-raster", "head-dwg", "head-note"].filter(shown);
const field = number => rowOf(number).querySelector(".se-edit__field");
const listedProblems = () => $("problems").hidden ? [] : $("problems").querySelectorAll("li").map(li => li.textContent);

// Motion off, so that nothing is on its way while the test looks.
const open = async () => { window.ToolMotion.toggle(); await flush(); await serve("init_data"); await settle(); };
// A second time passes, so that a button that has just become another takes a press again.
const hit = async () => { await wait(600); tap(primary()); };
async function all() { tap($("chk-all")); await settle(); }
async function begin() { await hit(); await serve("execute"); }
'''


class NodeCase(unittest.TestCase):
    def run_page(self, body, query="", name="bimxbert", before="", hosted=True, errors=False):
        files = rendered(name)
        kit = assets(name)
        code = "\n".join((
            STAND_IN,
            "const NS = " + json.dumps(name) + ";",
            "const BODY = " + json.dumps(body_of(files["tool.html"])) + ";",
            DOM,
            BROWSER,
            before,
            "" if hosted else "delete window.chrome;",
            kit["bridge.js"], kit["tool-ui.js"], kit["motion.js"], files["tool.js"],
            HELPERS,
            "(async () => {", body, "" if errors or not hosted else "assert.deepEqual(reported(), []);",
            "})().then(() => process.exit(0), error => { console.error(error); process.exit(1); });",
        ))
        with mock.patch("tests.support.sheet_export.time.sleep"):
            host = PreviewHost(profile(name), query)
            host.failing = {}
            try:
                with tempfile.TemporaryDirectory(prefix="se-page-") as folder:
                    script = Path(folder, "page.js")
                    script.write_text(code, encoding="utf-8")
                    log_file = Path(folder, "errors.txt")
                    said = []
                    with log_file.open("w", encoding="utf-8") as log:
                        process = subprocess.Popen([NODE, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, encoding="utf-8")
                        stop = threading.Timer(180, process.kill)
                        stop.start()
                        try:
                            for line in process.stdout:
                                if not line.startswith("\x01"):
                                    said.append(line)
                                    continue
                                process.stdin.write(json.dumps(self.answer(host, json.loads(line[1:]))) + "\n")
                                process.stdin.flush()
                            process.wait()
                        finally:
                            stop.cancel()
                            process.kill()
                            process.stdin.close()
                            process.stdout.close()
                            process.wait()
                    self.assertEqual(process.returncode, 0, "".join(said) + log_file.read_text(encoding="utf-8")[-4000:])
            finally:
                host.close()

    def answer(self, host, sent):
        if "control" in sent:
            CONTROLS[sent["control"]](host, *sent["args"])
            return {"events": host._events()}
        method = sent.get("method")
        if method in host.failing:
            return {"response": {"id": sent["id"], "ok": False, "error": host.failing[method]}, "events": host._events()}
        # As the real window does: while an export runs, closing it stops the export instead.
        if method == "close_window" and host.window.steps is not None:
            args = types.SimpleNamespace(Cancel=False)
            host.window._on_window_closing(None, args)
            self.assertTrue(args.Cancel)
            return {"response": {"id": sent["id"], "ok": True, "result": {"closed": True}}, "events": host._events()}
        messages = host.message(json.dumps(sent))
        return {"response": messages[0], "events": messages[1:]}


def mix(one, other, share):
    """color-mix(in srgb, one share, other)"""
    return Color(*(round(a * share + b * (1 - share)) for a, b in zip(one.rgba[:3], other.rgba[:3])))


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
                    self.assertNotRegex(content, r"(?i)rgdt|rockwell|\brg-|adaptive")
                    self.assertNotRegex(content, r"\{\{")
                    self.assertNotIn("—", content)
                    self.assertNotRegex(content, "[‘’]")

    def test_the_policy_allows_the_two_hosts_no_data_pictures_and_nothing_inline(self):
        for name in PROFILES:
            page = rendered(name)["tool.html"]
            policy = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', page).group(1)
            with self.subTest(profile=name):
                rules = dict(rule.strip().split(" ", 1) for rule in policy.split(";"))
                self.assertEqual(rules["default-src"], "'none'")
                self.assertEqual(rules["connect-src"], "'none'")
                for kind in ("script-src", "style-src", "img-src"):
                    self.assertRegex(rules[kind], r"^'self' https://[\w.-]+$")
                self.assertNotIn("data:", policy)
                self.assertNotIn("unsafe", policy)
                self.assertNotRegex(page, r"<style|<script>| style=| on\w+=")
                values = template_values(profile(name), TOOL)
                self.assertLessEqual(set(re.findall(r"https://([\w.-]+)", page)), {values["assets_host"], values["tool_host"]})
            self.assertNotRegex(rendered(name)["tool.js"] + rendered(name)["tool.css"], r"https?://(?!www\.w3\.org/2000/svg)")

    def test_the_page_uses_the_kits_parts_and_its_own_prefix(self):
        page = rendered()["tool.html"]
        for part in ('class="ws-header"', 'class="ws-wordmark"', 'class="ws-motion"', 'data-usage="reusable"', "ws-divider", "ws-actions", "ws-preview", "ws-segment",
                     "ws-menu", "/bridge.js", "/tool-ui.js", "/motion.js", "/workspace.css"):
            self.assertIn(part, page)
        self.assertEqual(len(re.findall(r'<span class="ws-step__index" aria-hidden="true">', page)), 3)
        for selector in re.findall(r"^\.([\w-]+)", rendered()["tool.css"], flags=re.M):
            self.assertRegex(selector, r"^(se|ws)(-|$)")
        self.assertNotRegex(page + rendered()["tool.js"], r"class=\"[^\"]*(chip|drawer)")
        self.assertIn('var bridge = window.bimxbert, ui = window.bimxbertui;', rendered()["tool.js"])

    def test_nothing_is_built_from_markup_or_asked_with_a_native_box(self):
        script = rendered()["tool.js"]
        self.assertNotRegex(script, r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\b(confirm|alert|prompt)\(")
        self.assertNotRegex(script, r"\b(const|let)\s|=>|`")
        self.assertTrue(script.startswith('"use strict";'))
        # Only the width of the rail is remembered, and the kit does that.
        self.assertNotRegex(script, r"localStorage|sessionStorage|indexedDB")
        self.assertIn('storageKey: "bimxbert.sheetExport.rail"', script)

    def test_text_is_never_under_12px_and_colors_come_from_tokens(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            with self.subTest(profile=name):
                self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
                for size in re.findall(r"font(?:-size)?:[^;{}]*?\b(\d+(?:\.\d+)?)px", css):
                    self.assertGreaterEqual(float(size), 12, size)
                self.assertIn("forced-colors", css)
            sizes = re.findall(r"--%s-font-size-[\w-]+: (\d+(?:\.\d+)?)px" % name, assets(name)["tool.css"])
            self.assertGreaterEqual(min(map(float, sizes)), 12)

    def test_marks_show_and_text_reads_in_both_profiles(self):
        for name in PROFILES:
            tokens = profile(name).tokens
            card, ink, quiet = tokens.color("color.surface.card"), tokens.color("color.text.primary"), tokens.color("color.text.secondary")
            sunken = tokens.color("color.surface.sunken")
            with self.subTest(profile=name):
                self.assertGreaterEqual(contrast_ratio(ink, card), 4.5)
                self.assertGreaterEqual(contrast_ratio(quiet, card), 4.5)
                for tone in ("color.status.danger.fg", "color.status.warning.fg"):
                    self.assertGreaterEqual(contrast_ratio(tokens.color(tone), card), 3, tone)
                self.assertGreaterEqual(contrast_ratio(tokens.color("color.accent.default"), sunken), 3, "the bar's fill on its track")
                # What an unavailable button says.
                self.assertGreaterEqual(contrast_ratio(mix(quiet, ink, .75), sunken), 4.5)
                # The rail's quiet text.
                self.assertGreaterEqual(contrast_ratio(mix(quiet, ink, .8), sunken), 4.5)

    def test_kinds_of_note_and_of_state_differ_by_more_than_color(self):
        css = rendered()["tool.css"]
        self.assertRegex(css, r"\.se-note--problem \{ border-left: 3px solid")
        self.assertRegex(css, r"\.se-note--warn \{ border-left: 3px dashed")
        for state_of in ("now", "ok", "failed", "skipped"):
            self.assertRegex(css, r'\.se-state--%s::before \{ content: ' % state_of)
        script = rendered()["tool.js"]
        self.assertIn('var PREFIX = { problem: "Problem: ", warn: "Warning: ", note: "" };', script)

    def test_a_low_narrow_window_keeps_a_slim_foot_and_the_page_scrolls_past_the_list(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            narrow = css[css.index("@media (max-width: 760px) {"):]
            with self.subTest(profile=name):
                self.assertRegex(css, r"\.se-sheets \{ max-height: min\(264px, 45vh\);")
                self.assertRegex(narrow, r"\.se-sheet \{ flex: none; min-height: 0; overflow: visible; \}")
                slim = css[css.index("@media (max-width: 760px) and (max-height: 560px)"):]
                self.assertRegex(slim, r"\.ws-actions \{ display: contents; \}")
                self.assertRegex(slim, r"\.se-buttons \{ position: sticky; bottom: 0;")
                self.assertRegex(slim, r"\.se-short \{ display: block;")
                self.assertIn("overflow-wrap: anywhere", css)
                self.assertIn("table-layout: fixed", css)

    @unittest.skipUnless(NODE, "Node required")
    def test_the_script_parses_for_both_profiles(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                result = subprocess.run([NODE, "--check", "-"], input=rendered(name)["tool.js"], capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(NODE, "Node required")
class FirstScreenTests(NodeCase):
    def test_the_open_sheet_is_chosen_and_the_plan_is_asked_for_at_once(self):
        self.run_page(r'''
assert.ok($("main-body").inert); assert.ok(locked(primary())); assert.equal(note(), "Reading the project…"); assert.equal(headline(), "Reading the project…");
window.ToolMotion.toggle(); await flush();
await serve("init_data");
assert.ok(!$("main-body").inert); assert.equal(headline(), "Checking the file names…");
assert.deepEqual(choices().sheets.length, 1); assert.deepEqual(choices().formats, ["pdf"]); assert.equal(choices().template, "{Sheet Number} - {Sheet Name}");
await settle();
assert.equal($("which-words").textContent, "The open sheet (A-101)");
assert.deepEqual(picked(), ["A-101"]); assert.equal($("count-words").textContent, "1 of 9 chosen");
assert.equal(headline(), "1 file is ready"); assert.equal(label(), "Export 1 file"); assert.ok(!locked(primary()));
assert.deepEqual(rowNumbers(), ["A-101"]); assert.equal(nameOf("A-101"), "A-101 - Finish Plan - Level 1.pdf");
assert.deepEqual(columns(), ["head-pdf", "head-raster", "head-note"]);
assert.equal(note(), "Nothing in the project changes. Revit doesn't react while it exports.");
assert.equal(state(), "Nothing exported yet");
assert.equal($("short-note").textContent, note());
assert.equal(spoken.filter(w => w === "1 file is ready").length, 1);
for (const id of ["progress", "result", "unfinished", "preview-problem", "problems", "only-row", "btn-template-all", "looking", "dwg-box", "by-format-row", "combine-more"]) assert.ok(!shown(id), id);
assert.match($("raster-about").textContent, /^Raster makes each page a picture instead of lines\. It is larger and less sharp, but it works for a sheet that fails or freezes\.$/);
assert.ok($("folder").value.endsWith("out"));
''')

    def test_without_an_open_sheet_nothing_is_chosen(self):
        self.run_page(r'''
await control("open_sheet", null);
await open();
assert.equal($("which-words").textContent, "My own choice"); assert.deepEqual(picked(), []);
assert.equal(headline(), "Choose at least one sheet"); assert.equal(label(), "Export"); assert.ok(locked(primary()));
assert.equal(note(), "Choose at least one sheet.");
assert.ok(!shown("table")); assert.ok(!shown("example"));
tap(primary()); assert.equal(spoken[spoken.length - 1], note()); nothingWaits("execute");
''')

    def test_a_project_without_sheets_says_so(self):
        self.run_page(r'''
await open();
assert.equal(words("none-found"), "The project has no sheets that can be exported.");
assert.equal(headline(), "Choose at least one sheet"); assert.ok(locked(primary())); assert.ok($("chk-all").disabled);
''', query="empty")

    def test_a_project_that_cannot_be_read_can_be_tried_again(self):
        self.run_page(r'''
await control("fail", "init_data", "The project this window was opened from is closed. Close this window, too.");
window.ToolMotion.toggle(); await serve("init_data");
assert.equal(label(), "Try again"); assert.ok(!locked(primary())); assert.ok(problem());
assert.equal(words("preview-problem"), "The project can't be read. The project this window was opened from is closed. Close this window, too.");
assert.equal(note(), "The project this window was opened from is closed. Close this window, too. Press Try again.");
assert.equal(state(), "Project not read");
await control("mend", "init_data");
await hit(); await serve("init_data"); await settle();
assert.equal(label(), "Export 1 file"); assert.ok(!problem()); assert.ok(!shown("preview-problem"));
assert.equal(document.activeElement, $("headline"), "the button that exports does not get the keyboard");
''', errors=True)

    def test_outside_revit_only_close_is_left(self):
        self.run_page(r'''
assert.equal(note(), "This window needs Revit. Run Sheet Export from its button.");
assert.ok($("main-body").inert); assert.ok(locked(primary())); assert.ok(!locked($("btn-close")));
assert.equal(document.activeElement, $("btn-close"));
''', hosted=False)


@unittest.skipUnless(NODE, "Node required")
class SheetsTests(NodeCase):
    def test_all_a_set_and_the_menu(self):
        self.run_page(r'''
await open();
assert.deepEqual(itemWords("which-menu"), ["The open sheet (A-101)", "All sheets", "Permit Set", "My own choice"]);
which("All sheets"); await settle();
assert.equal(picked().length, 9); assert.equal(headline(), "9 files are ready"); assert.equal(label(), "Export 9 files");
assert.equal(choices().set, "");
which("Permit Set"); await settle();
assert.deepEqual(picked(), ["A-000", "A-9", "A-101", "A-201"]); assert.equal(choices().set, "Permit Set");
assert.deepEqual(rowNumbers(), ["A-000", "A-201", "A-101", "A-9"], "in the order of the set");
assert.equal($("which-words").textContent, "Permit Set");
tap(sheetBox("A-000")); await settle();
assert.equal($("which-words").textContent, "My own choice"); assert.equal(choices().set, "");
assert.deepEqual(rowNumbers(), ["A-9", "A-101", "A-201"], "a ticked box makes it one's own");
''')

    def test_the_open_sheet_is_asked_for_when_it_is_chosen(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
await control("open_sheet", "A-201");
which("The open sheet (A-101)"); await serve("active_sheet"); await settle();
assert.deepEqual(picked(), ["A-201"]); assert.equal($("which-words").textContent, "The open sheet (A-201)");
assert.equal(sheetBox("A-201").parentNode.parentNode.scrolled.block, "nearest");
await control("open_sheet", null);
which("The open sheet (A-201)"); await serve("active_sheet"); await settle();
assert.equal(words("which-why"), "No sheet is open in Revit. Open one there, then choose this again.");
assert.deepEqual(picked(), ["A-201"], "the choice stays");
assert.equal(spoken[spoken.length - 1], words("which-why"));
''')

    def test_a_search_a_range_and_the_box_over_all_that_it_shows(self):
        self.run_page(r'''
await open();
typeIn($("search"), "level"); await settle();
assert.deepEqual(numbers(), ["A-101", "A-102"]); assert.equal($("all-words").textContent, "All that are found");
assert.ok($("chk-all").indeterminate); assert.ok(!$("chk-all").checked);
tap($("chk-all")); await settle();
assert.deepEqual(picked(), ["A-101", "A-102"]); assert.ok($("chk-all").checked);
tap($("chk-all")); await settle();
assert.deepEqual(picked(), []);
typeIn($("search"), "nothing like this"); await flush();
assert.equal(words("none-found"), "No sheet has that in its number or name.");
typeIn($("search"), ""); await flush();
assert.equal(numbers().length, 9); assert.equal($("all-words").textContent, "All sheets");
tap(sheetBox("A-001")); tap(sheetBox("A-101"), {shiftKey: true}); await settle();
assert.deepEqual(picked(), ["A-001", "A-9", "A-10", "A-101"]);
tap(sheetBox("A-9"), {shiftKey: true}); await settle();
assert.deepEqual(picked(), ["A-10", "A-101"], "a range is let go of too, from the box that was ticked by itself");
assert.equal($("count-words").textContent, "2 of 9 chosen");
assert.equal(spoken[spoken.length - 1], "2 files are ready", "said once, with what the plan says");
''')

    def test_two_hundred_sheets_are_listed_once_and_keep_their_place(self):
        self.run_page(r'''
await open();
assert.equal(boxes().length, 199);
const list = $("sheet-list"), first = boxes()[0];
list.scrollTop = 500;
tap(sheetBox("A-202")); await settle();
assert.equal(boxes()[0], first, "not built again"); assert.equal(list.scrollTop, 500);
tap($("chk-all")); await settle();
assert.equal(headline(), "199 files are ready"); assert.equal(label(), "Export 199 files"); assert.equal(rows().length, 199);
const row = rows()[3];
tap(sheetBox("A-202")); await settle();
assert.equal(rows()[3], row, "rows are kept");
''', query="many")


@unittest.skipUnless(NODE, "Node required")
class FilesTests(NodeCase):
    def test_what_comes_and_goes_with_the_formats(self):
        self.run_page(r'''
await open();
format("dwg"); await settle();
assert.deepEqual(choices().formats, ["dwg"]); assert.deepEqual(columns(), ["head-dwg"]);
assert.ok(!shown("pdf-box")); assert.ok(!shown("combine-box")); assert.ok(shown("dwg-box")); assert.ok(!shown("by-format-row"));
assert.equal(nameOf("A-101"), "A-101 - Finish Plan - Level 1.dwg");
assert.equal($("one-dwg-words").textContent, "Views and links are drawn into the sheet's DWG.");
tap($("one-dwg")); await settle();
assert.equal(choices().one_dwg, false); assert.equal($("one-dwg-words").textContent, "Views and links become DWGs of their own, beside the sheet's DWG.");
format("both"); await settle();
assert.deepEqual(choices().formats, ["pdf", "dwg"]); assert.ok(shown("by-format-row")); assert.ok(shown("pdf-box"));
assert.equal(headline(), "2 files are ready"); assert.deepEqual(columns().slice(0, 3), ["head-pdf", "head-raster", "head-dwg"]);
tap($("by-format")); await settle(); assert.equal(choices().by_format, false);
tap($("open-folder")); await settle(); assert.equal(choices().open_folder, false);
tap($("raster-all")); await settle();
assert.equal(choices().raster_all, true);
const box = rowOf("A-101").querySelector(".se-raster").querySelector("input");
assert.ok(box.checked && box.disabled);
assert.ok(!shown("combine-more"));
tap($("combine")); await settle();
assert.ok(shown("combine-more")); assert.equal($("combined-name").value, "Tower Combined"); assert.equal(choices().combine, true);
assert.deepEqual(rows().map(r => r.querySelector(".se-number").textContent), ["A-101", "Combined PDF"]);
tap($("delete-singles")); await settle(); assert.equal(choices().delete_singles, true);
''')

    def test_raster_for_one_sheet_travels_with_the_choices(self):
        self.run_page(r'''
await open();
const box = () => rowOf("A-101").querySelector(".se-raster").querySelector("input");
assert.equal(box().getAttribute("aria-label"), "Raster for sheet A-101");
tap(box()); await settle();
assert.equal(choices().raster.length, 1); assert.ok(box().checked);
assert.equal(document.activeElement, box(), "the keyboard stays on the box that was drawn again");
tap(box()); await settle();
assert.deepEqual(choices().raster, []);
''')

    def test_the_folder_is_typed_and_checked_after_a_moment_or_picked(self):
        self.run_page(r'''
await open();
const before = sent("plan").length, field = $("folder"), start = field.value;
field.focus();
typeIn(field, start + "\\x"); await wait(199); typeIn(field, start + "\\xy"); await wait(199);
assert.equal(sent("plan").length, before, "not while letters come");
await wait(1); assert.equal(sent("plan").length, before + 1); await settle();
assert.ok(choices().folder.endsWith("xy"));
typeIn(field, "relative"); await settle();
assert.equal(headline(), "Give the whole path of the folder, from its drive on");
assert.ok(locked(primary())); assert.equal(note(), "Give the whole path of the folder, from its drive on.");
typeIn(field, start); await settle(); assert.ok(!locked(primary()));
tap($("btn-browse")); assert.ok(locked($("btn-browse")));
const asked = last("browse"); assert.equal(asked.kwargs.folder, start);
await serve("browse"); await settle();
assert.ok(!locked($("btn-browse")));
assert.equal($("folder").value, start + "\\picked"); assert.equal(choices().folder, start + "\\picked");
''')

    def test_the_firms_setups_are_chosen_and_another_one_is_named(self):
        self.run_page(r'''
await control("firm_setups", "Full Size", "Office Standard");
await open();
assert.equal($("pdf-setup").value, "Full Size"); assert.equal(choices().pdf_setup, "Full Size"); assert.equal(choices().dwg_setup, "Office Standard");
assert.deepEqual($("pdf-setup").querySelectorAll("option").map(o => o.textContent), ["Revit's own settings", "All raster", "Full Size"]);
assert.ok(!shown("pdf-firm"));
choose("pdf-setup", ""); await settle();
assert.equal(words("pdf-firm"), "The firm's setup is Full Size."); assert.equal(choices().pdf_setup, "");
format("dwg"); await settle(); assert.ok(!shown("dwg-firm"));
choose("dwg-setup", "Consultant"); await settle();
assert.equal(words("dwg-firm"), "The firm's setup is Office Standard.");
''')

    def test_a_firm_setup_that_the_project_does_not_have_is_not_chosen(self):
        self.run_page(r'''
await control("firm_setups", "No such", "");
await open();
assert.equal(choices().pdf_setup, ""); assert.ok(!shown("pdf-firm"));
''')

    def test_a_setup_that_goes_stays_chosen_and_is_a_problem(self):
        self.run_page(r'''
await control("firm_setups", "Full Size", "");
await open();
await control("remove_setup", "pdf", "Full Size");
comeBack(); await settle();
assert.equal($("pdf-setup").value, "Full Size");
assert.equal(headline(), "The PDF setup Full Size is no longer in the project");
assert.ok($("pdf-setup").querySelectorAll("option").some(o => o.textContent === "Full Size (no longer in the project)"));
assert.ok(locked(primary()));
choose("pdf-setup", ""); await settle();
assert.equal(headline(), "1 file is ready");
''')


@unittest.skipUnless(NODE, "Node required")
class NamesTests(NodeCase):
    def test_the_firms_names_with_an_example_of_each(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
assert.equal($("names-words").textContent, "Number and name");
assert.equal($("example").textContent, "For A-000: A-000 - Cover.pdf");
tap($("btn-names"));
await settle();
assert.deepEqual(itemWords("names-menu"), ["Number and name", "Number", "My own"]);
assert.deepEqual(menuItems("names-menu").map(i => i.querySelector(".se-item__detail").textContent), ["A-000 - Cover", "A-000", "Write your own template"]);
assert.equal(headline(), "9 files are ready");
tap(menuItems("names-menu")[1]); await settle();
assert.equal($("template").value, "{Sheet Number}"); assert.equal(nameOf("A-000"), "A-000.pdf");
assert.equal(document.activeElement, $("btn-names"));
''')

    def test_a_template_typed_over_becomes_my_own_and_a_parameter_is_put_in(self):
        self.run_page(r'''
await open();
typeIn($("template"), "{Sheet Number} X"); await settle();
assert.equal($("names-words").textContent, "My own"); assert.equal(nameOf("A-101"), "A-101 X.pdf");
assert.deepEqual(itemWords("insert-menu").slice(0, 3), ["Sheet Number", "Sheet Name", "Date"]);
assert.deepEqual($("insert-menu").querySelectorAll(".se-menu__group").map(g => g.textContent), ["Sheet parameters", "Project parameters"]);
assert.deepEqual($("insert-menu").querySelectorAll(".ws-menu__item").map(i => i.getAttribute("data-value")).filter(v => v.startsWith("{project:")),
  ["{project:Client Name}", "{project:Project Name}", "{project:Project Number}"]);
assert.ok(!itemWords("insert-menu").includes("Sheet Number", 3));
$("template").selectionStart = 0; $("template").selectionEnd = 0; dispatch($("template"), "keyup");
menu("btn-insert", "insert-menu", "Current Revision"); await settle();
assert.equal($("template").value, "{sheet:Current Revision}{Sheet Number} X"); assert.equal(nameOf("A-101"), "2A-101 X.pdf");
assert.equal(document.activeElement, $("template"));
menu("btn-insert", "insert-menu", "Date"); await settle();
assert.equal($("template").value, "{sheet:Current Revision}{date:%Y-%m-%d}{Sheet Number} X", "after what was put in before");
assert.match(nameOf("A-101"), /^2\d{4}-\d\d-\d\dA-101 X\.pdf$/);
named("Number"); await settle();
assert.equal($("template").value, "{Sheet Number}");
named("My own"); await settle();
assert.match($("template").value, /\{sheet:Current Revision\}/, "what was written is kept");
assert.equal(document.activeElement, $("template"));
''')

    def test_a_name_is_typed_over_marked_and_taken_back(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
assert.ok(!shown("btn-template-all"));
tap(nameButtons("A-101")[0]);
const input = field("A-101");
assert.equal(input.value, "A-101 - Finish Plan - Level 1"); assert.equal(document.activeElement, input); assert.ok(input.selected);
assert.equal(input.getAttribute("aria-label"), "PDF file name of sheet A-101, without .pdf");
input.value = "Floor plan.pdf";
dispatch(input, "keydown", {key: "Enter"}); await settle();
assert.equal(nameOf("A-101"), "Floor plan.pdf");
assert.equal(rowOf("A-101").querySelector(".se-typed").textContent, "Typed by you");
assert.deepEqual(Object.values(choices().typed), [{pdf: "Floor plan"}]);
assert.equal(document.activeElement, nameButtons("A-101")[0]);
assert.ok(shown("btn-template-all"));
// Escape drops what was typed now.
dispatch(nameButtons("A-101")[0], "keydown", {key: "F2"}); await flush();
field("A-101").value = "Another"; dispatch(field("A-101"), "keydown", {key: "Escape"}); await settle();
assert.equal(nameOf("A-101"), "Floor plan.pdf");
// The host's Escape closes the field first, and nothing else.
tap(nameButtons("A-101")[0]); field("A-101").value = "Another"; escape(); await settle();
assert.equal(nameOf("A-101"), "Floor plan.pdf"); nothingWaits("close_window");
// Empty goes back to the template.
tap(nameButtons("A-101")[0]); field("A-101").value = ""; dispatch(field("A-101"), "keydown", {key: "Enter"}); await settle();
assert.equal(nameOf("A-101"), "A-101 - Finish Plan - Level 1.pdf"); assert.ok(!rowOf("A-101").querySelector(".se-typed"));
assert.ok(!shown("btn-template-all"));
// Leaving the field keeps the name, and all go back together.
tap(nameButtons("A-102")[0]); field("A-102").value = "Ceilings"; $("headline").focus(); await settle();
assert.equal(nameOf("A-102"), "Ceilings.pdf");
tap($("btn-template-all")); await settle();
assert.equal(nameOf("A-102"), "A-102 - Ceiling Plan - Level 1.pdf"); assert.deepEqual(choices().typed, {});
assert.equal(document.activeElement, $("headline"));
'''.replace("press_ = null;\n", ""))

    def test_the_combined_name_can_be_typed_over_in_the_list(self):
        self.run_page(r'''
await open();
tap($("combine")); await settle();
const combined = () => rowOf("Combined PDF").querySelector(".se-name");
assert.equal(combined().textContent, "Tower Combined.pdf");
tap(combined()); const input = rowOf("Combined PDF").querySelector(".se-edit__field");
input.value = "Set"; dispatch(input, "keydown", {key: "Enter"}); await settle();
assert.equal(combined().textContent, "Set.pdf"); assert.equal($("combined-name").value, "Set");
tap(combined()); const again = rowOf("Combined PDF").querySelector(".se-edit__field");
again.value = ""; dispatch(again, "keydown", {key: "Enter"}); await settle();
assert.equal(combined().textContent, "Tower Combined.pdf");
''')

    def test_problems_are_marked_counted_and_can_be_shown_alone(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
typeIn($("template"), "{sheet:Current Revision}"); await settle();
assert.equal(headline(), "8 of 9 sheets have a problem"); assert.equal(label(), "Export"); assert.ok(locked(primary()));
assert.equal(note(), "Fix the sheets with a problem, or leave them out.");
assert.ok(shown("only-row"));
assert.deepEqual(notesOf("A-000").slice(0, 1), ["Problem: Sheet A-001 gets the same file name."]);
assert.ok(rowOf("A-000").classList.contains("se-row--problem")); assert.ok(!rowOf("ID-2").classList.contains("se-row--problem"));
tap($("only-problems")); await flush();
assert.equal(rows().length, 8); assert.ok(!rowNumbers().includes("ID-2"));
assert.equal(spoken[spoken.length - 1], "Only sheets with a problem are listed.");
typeIn($("template"), "{Sheet Number}"); await settle();
assert.ok(!shown("only-row")); assert.equal(rows().length, 9, "the switch goes with the problems"); assert.ok(!$("only-problems").checked);
''')

    def test_a_sentence_that_many_sheets_have_is_said_once_over_the_list(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
typeIn($("template"), "{Sheet Number} {project:Nope}"); await settle();
assert.equal(headline(), "9 of 9 sheets have a problem");
assert.deepEqual(above(), ["Problem on all sheets: There is no project parameter Nope."]);
assert.deepEqual(notesOf("A-000").filter(t => t.startsWith("Problem")), ["Problem: see above the list."]);
format("both"); await settle();
assert.deepEqual(above(), ["Problem on all sheets: There is no project parameter Nope."], "once, not once for each format");
''')

    def test_a_file_that_is_there_and_a_name_that_lost_characters(self):
        self.run_page(r'''
await control("write", "A-000 - Cover.pdf");
await open();
which("All sheets"); await settle();
assert.deepEqual(notesOf("A-000"), ["Replaces the one that is there.", "CAD in 1 view: Logo.dwg."]);
assert.equal(note(), "1 file will replace one that is there.");
assert.deepEqual(notesOf("ID-1"), ["Windows doesn't allow some characters, so the name has others in their place."]);
assert.ok(shown("head-note"));
''')

    def test_an_empty_parameter_and_no_name(self):
        self.run_page(r'''
await open();
typeIn($("template"), "{project:Client Name}"); await settle();
assert.equal(headline(), "The sheet has a problem"); assert.equal(nameOf("A-101"), "No name");
assert.ok(nameButtons("A-101")[0].classList.contains("se-name--none"));
assert.ok(notesOf("A-101").includes("Problem: Client Name is empty."));
assert.equal(words("example"), "For A-101: no name yet.");
''')


@unittest.skipUnless(NODE, "Node required")
class PlanTests(NodeCase):
    def test_files_that_appeared_meanwhile_are_shown_before_they_are_replaced(self):
        self.run_page(r'''
await open();
which("Permit Set"); await settle();
assert.equal(headline(), "4 files are ready");
await control("write", "A-101 - Finish Plan - Level 1.pdf");
await hit(); await settle();
assert.ok(note().startsWith("More files are in the folder now, so nothing was exported yet."), note());
assert.ok(notesOf("A-101").includes("Replaces the one that is there."));
assert.equal(label(), "Export 4 files");
await hit(); await settle(); await finish();
assert.equal(headline(), "Exported");
''')

    def test_a_press_right_after_a_typed_name_still_lands_and_the_foot_says_how_many(self):
        self.run_page(r'''
await control("write", "A-000 - Cover.pdf");
await control("write", "A-001 - General Notes.pdf");
await open();
which("All sheets"); await settle();
assert.equal(note(), "2 files will replace ones that are there.");
tap(nameButtons("A-101")[0]); field("A-101").value = "Kept";
const other = nameButtons("A-102")[0];
$("headline").focus(); await flush();
assert.equal(nameButtons("A-102")[0], other, "the row that says the same is not drawn again");
const box = () => rowOf("A-9").querySelector(".se-raster").querySelector("input");
tap(box()); assert.ok(box().checked); await settle();
tap(box()); assert.ok(!box().checked, "before the answer, too");
await settle();
''')

    def test_the_names_menu_opened_by_the_keyboard_shows_the_examples(self):
        self.run_page(r'''
await open();
tabTo($("btn-names")); press("Enter");
assert.ok(!$("names-menu").hidden);
const first = menuItems("names-menu")[0];
assert.equal(document.activeElement, first);
await settle();
assert.equal(menuItems("names-menu")[0], first, "the items stay where they are");
assert.equal(document.activeElement, first);
assert.equal(first.querySelector(".se-item__detail").textContent, "A-101 - Finish Plan - Level 1");
assert.ok(!$("names-menu").hidden);
''')

    def test_one_call_at_a_time_and_only_the_last_answer_counts(self):
        self.run_page(r'''
await open();
which("All sheets");
const first = waiting("plan");
format("dwg"); format("both"); await flush();
assert.equal(unanswered("plan").length, 1, "one at a time");
const reply = await python(first);
await answer(first, reply.response.result);
assert.equal(headline(), "1 file is ready", "what was asked before is not shown");
const second = waiting("plan");
assert.deepEqual(second.kwargs.choices.formats, ["pdf", "dwg"]);
await settle();
assert.equal(headline(), "18 files are ready");
''')

    def test_it_looks_at_the_sheets_and_asks_again_and_a_change_goes_first(self):
        self.run_page(r'''
await control("slow_look");
window.ToolMotion.toggle(); await serve("init_data");
await serve("plan");
waiting("look");
await serve("look");
await settle();
assert.ok(!shown("looking"));
tap($("chk-all")); await serve("plan");
assert.equal(words("looking"), "Still looking at 8 sheets for CAD and point clouds.");
assert.ok(!locked(primary()), "the names are checked, so it can be exported");
await serve("look");
assert.equal(words("looking"), "Still looking at 7 sheets for CAD and point clouds.");
format("dwg"); await flush();
assert.equal(unanswered("plan").length, 0, "a look is on its way");
await serve("look");
assert.equal(unanswered("plan").length, 1, "the change goes before the next look"); nothingWaits("look");
await settle();
assert.ok(!shown("looking"));
assert.equal(unanswered("plan").length, 0);
''')

    def test_cautions_come_when_the_sheets_have_been_looked_at(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
assert.deepEqual(notesOf("A-201"), ["CAD in 2 views: Base Building.dwg (linked).", "A point cloud in 1 view."]);
assert.deepEqual(notesOf("A-9"), []);
''')

    def test_a_project_that_changed_keeps_what_is_chosen_and_typed(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
tap(nameButtons("A-101")[0]); field("A-101").value = "Kept"; dispatch(field("A-101"), "keydown", {key: "Enter"}); await settle();
const list = $("sheet-list"); list.scrollTop = 40;
await control("add_sheet", "A-300", "New sheet");
comeBack(); await settle();
assert.equal(boxes().length, 10); assert.equal(picked().length, 10, "All sheets takes the new one");
assert.equal(nameOf("A-101"), "Kept.pdf"); assert.equal(headline(), "10 files are ready");
assert.equal(list.scrollTop, 40);
tap(sheetBox("A-000")); await settle();
await control("add_sheet", "A-301", "Another");
comeBack(); await settle();
assert.equal(picked().length, 9, "one's own choice stays as it is");
await control("remove_sheet", "A-101");
comeBack(); await settle();
assert.equal(boxes().length, 10); assert.ok(!rowNumbers().includes("A-101"));
assert.equal(headline(), "8 files are ready");
''')

    def test_coming_back_asks_once_and_says_nothing_that_did_not_change(self):
        self.run_page(r'''
await open();
const before = sent("plan").length, said = spoken.length;
comeBack(); await settle();
assert.equal(sent("plan").length, before + 1); assert.equal(spoken.length, said);
windowEvent("focus"); await settle();
assert.equal(sent("plan").length, before + 1, "not without having been away");
''')

    def test_a_plan_that_fails_can_be_tried_again(self):
        self.run_page(r'''
await open();
await control("fail", "plan");
format("dwg"); await serve("plan");
assert.equal(label(), "Try again"); assert.ok(problem()); assert.ok(!locked(primary()));
assert.equal(words("preview-problem"), "The file names could not be checked. Revit is busy with this project. Finish what you are doing there, then try again.");
assert.equal(state(), "Names not checked");
await control("mend", "plan");
await hit(); await settle();
assert.equal(label(), "Export 1 file"); assert.ok(!shown("preview-problem"));
nothingWaits("execute");
''', errors=True)

    def test_a_look_that_fails_does_not_go_on_asking(self):
        self.run_page(r'''
await control("slow_look");
await control("fail", "look", "Revit is busy.");
await open();
which("All sheets"); await settle();
assert.equal(sent("look").length, 2);
assert.equal(note(), "The sheets could not be checked for CAD and point clouds. Revit is busy.");
assert.ok(!locked(primary()));
''', errors=True)

    def test_exporting_waits_for_the_answer_to_a_change_that_is_on_its_way(self):
        self.run_page(r'''
await open();
typeIn($("folder"), $("folder").value + "\\new");
tap(primary());
nothingWaits("execute"); assert.equal(unanswered("plan").length, 1, "without waiting for the moment after typing");
await serve("plan");
assert.ok(last("execute").kwargs.choices.folder.endsWith("new"));
''')

    def test_it_does_not_export_what_has_not_been_seen(self):
        self.run_page(r'''
await control("no_cache");
await open();
typeIn($("folder"), $("folder").value);
await control("write", "A-101 - Finish Plan - Level 1.pdf");
await wait(1500);
await hit(); await settle();
nothingWaits("execute"); assert.equal(sent("execute").length, 0);
assert.equal(spoken[spoken.length - 1], "The list changed, so nothing was exported. Check it, then press Export again.");
assert.equal(note(), "1 file will replace one that is there.");
await hit(); await serve("execute");
assert.equal(sent("execute").length, 1);
''')


@unittest.skipUnless(NODE, "Node required")
class RunTests(NodeCase):
    def test_a_run_from_start_to_end_with_each_status(self):
        self.run_page(r'''
await control("trouble", "A-001", "pdf", "The printer driver reported an error.");
await control("seconds", 4);
await open();
which("All sheets"); await settle();
format("both"); await settle();
tap($("combine")); await settle();
$("sheet").rect = {left: 0, top: 0, right: 800, bottom: 600, width: 800, height: 600};
await begin();
assert.equal(headline(), "Starting the export…");
assert.equal(label(), "Stop"); assert.ok(!locked(primary())); assert.equal(state(), "Exporting…");
assert.equal(document.activeElement, $("headline"), "not the button that stops it");
assert.equal(note(), "Revit doesn't react until the export has ended. Close stops the export first.");
for (const id of ["step-sheets", "step-files", "step-names"]) assert.ok($(id).inert, id);
assert.ok(shown("progress")); assert.ok(!shown("only-row"));
assert.match(spoken[spoken.length - 1], /^Exporting 18 files\./);
assert.deepEqual(statesOf("A-000"), ["Waiting", "Waiting"]); assert.ok(!nameButtons("A-000").length);
assert.ok(rowOf("A-000").querySelector(".se-raster").querySelector("input").disabled);
await steps(1);
assert.equal(headline(), "0 of 18 files");
assert.equal($("now-words").textContent, "Revit has A-000 as PDF now.");
assert.deepEqual(statesOf("A-000"), ["Being exported", "Waiting"]);
assert.ok(rowOf("A-000").classList.contains("se-row--now"));
assert.equal(rowOf("A-000").scrolled, undefined, "what is in view is not moved");
await steps(1);
assert.equal(headline(), "1 of 18 files");
assert.deepEqual(statesOf("A-000"), ["Done, 4 s", "Waiting"]);
assert.equal($("progress-bar").getAttribute("aria-valuenow"), "6"); assert.equal($("progress-fill").style.width, "6%");
await steps(3); await steps(3);
assert.equal(headline(), "4 of 18 files");
assert.deepEqual(statesOf("A-001"), ["Failed", "Done, 4 s"]);
assert.match(rowOf("A-001").textContent, /The printer driver reported an error\./);
assert.equal(words("failed-so-far"), "1 file failed so far. The list says why.");
nothingWaits("plan"); comeBack(); nothingWaits("plan");
await finish();
assert.ok(!shown("progress")); assert.ok(shown("result"));
assert.equal(headline(), "Exported, but not all of it");
assert.equal($("result-sentence").textContent, "17 files exported, 1 failed. The combined PDF is without A-001, and is called incomplete.");
assert.deepEqual($("failures").querySelectorAll("li").map(li => li.textContent), ["A-001 - General Notes.pdfThe printer driver reported an error."]);
assert.equal(state(), "Exported, but not all of it");
assert.equal(label(), "Export again");
assert.ok(shown("btn-folder")); assert.ok(shown("btn-combined")); assert.ok(shown("btn-report"));
assert.deepEqual(statesOf("A-000"), ["Done, 4 s", "Done, 4 s"]);
assert.deepEqual(statesOf("Combined PDF"), ["Done"]);
assert.equal(nameOf("Combined PDF"), "Tower Combined incomplete.pdf");
assert.equal(spoken.filter(w => w.startsWith("Exported, but not all of it.")).length, 1);
assert.ok(!spoken.some(w => /Done, 4 s|of 18 files/.test(w)), "not every file is said");
assert.equal(document.activeElement, $("headline"));
assert.ok(!$("step-files").inert);
assert.equal(note(), "17 files will replace ones that are there.", "an incomplete set never takes the place of a complete one");
''')

    def test_stop_says_so_at_once_counts_and_leaves_out_the_rest(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
await begin();
await steps(2);
await hit();
assert.equal(label(), "Stopping…"); assert.ok(locked(primary())); assert.equal(state(), "Stopping…");
assert.equal(note(), "Stopping after the file that Revit has now. 0:00"); assert.equal($("short-note").textContent, note());
assert.equal(spoken[spoken.length - 1], "Stopping after the file that Revit has now.");
waiting("stop");
await wait(1000); await wait(61000);
assert.equal(note(), "Stopping after the file that Revit has now. 1:02");
await hit(); assert.equal(sent("stop").length, 1, "once");
await serve("stop");
await finish();
assert.equal(headline(), "Stopped");
assert.match($("result-sentence").textContent, /^\d files? exported, \d left out\.$/);
assert.equal(statesOf("ID-2")[0], "Left out"); assert.match(rowOf("ID-2").textContent, /Stopped before this file\./);
assert.equal(label(), "Export again");
''')

    def test_a_stop_that_comes_too_late_changes_nothing(self):
        self.run_page(r'''
await open();
await begin();
await hit();
const late = waiting("stop");
await control("step", 0);
assert.equal(headline(), "Exported");
const reply = await python(late);
assert.deepEqual(reply.response.result, {stopping: false});
await answer(late, reply.response.result);
assert.equal(headline(), "Exported"); assert.ok(!shown("progress"));
''')

    def test_a_stop_that_does_not_get_through_can_be_pressed_again(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
await begin(); await steps(1);
await control("fail", "stop", "The window is busy.");
await hit(); await serve("stop");
assert.equal(label(), "Stop"); assert.ok(!locked(primary()));
assert.equal(spoken[spoken.length - 1], "Stop didn't get through. The window is busy. Press Stop again.");
await control("mend", "stop");
await hit(); await serve("stop");
assert.equal(label(), "Stopping…");
await finish();
''', errors=True)

    def test_the_second_press_of_a_double_click_runs_nothing(self):
        self.run_page(r'''
await open();
await wait(600);
tap(primary());
tap(primary()); tap(primary(), {detail: 2});
assert.equal(sent("execute").length, 1); nothingWaits("stop");
await serve("execute"); await control("step", 0); await settle();
assert.equal(label(), "Export again");
tap(primary()); assert.equal(sent("execute").length, 1, "the press was meant for Stop");
await wait(600); tap(primary()); assert.equal(sent("execute").length, 2);
''')

    def test_the_time_so_far_and_the_time_that_is_left(self):
        self.run_page(r'''
await control("seconds", 30);
await open();
which("All sheets"); await settle();
await begin();
await steps(1);
assert.equal($("time-words").textContent, "0:00 so far", "nothing is left until a sheet is done");
await wait(5000);
assert.equal($("time-words").textContent, "0:05 so far");
await steps(2);
assert.match($("time-words").textContent, /so far\. About \d+ minutes left\.$/);
await wait(60000);
assert.match($("time-words").textContent, /^1:05 so far\. About \d+ minutes left\.$/);
await finish();
''')

    def test_a_file_that_takes_very_long_may_have_frozen_revit(self):
        self.run_page(r'''
await open();
await begin();
await steps(1);
await wait(599000); assert.ok(!shown("frozen"));
await wait(2000);
assert.ok(shown("frozen"));
assert.equal($("frozen-words").textContent, "A-101 as PDF has been at work for 10:01.");
assert.match($("frozen").textContent, /end Revit in Task Manager\. The next time you open Sheet Export, it says which sheet it was\./);
assert.equal(note(), "Revit may have frozen."); assert.ok(problem());
assert.equal(spoken.filter(w => w === "Revit may have frozen at A-101.").length, 1);
await wait(5000);
assert.equal(spoken.filter(w => w === "Revit may have frozen at A-101.").length, 1, "once");
await finish();
assert.ok(!shown("frozen"));
''')

    def test_a_sheet_with_many_views_gets_more_time(self):
        self.run_page(r'''
await open();
which("Permit Set"); await settle();
await begin();
await steps(1);
await control("step", 2);
assert.equal($("now-words").textContent, "Revit has A-201 as PDF now.", "the one with two views");
await wait(601000);
assert.ok(shown("frozen"), "two views need four minutes only");
await finish();
''')

    def test_the_row_at_work_stays_in_view_until_the_user_scrolls(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
$("sheet").rect = {left: 0, top: 0, right: 800, bottom: 600, width: 800, height: 600};
await begin();
const below = number => { rowOf(number).rect = {left: 10, top: 900, right: 110, bottom: 930, width: 100, height: 30}; };
below("A-000");
await steps(1);
assert.equal(rowOf("A-000").scrolled.block, "nearest");
below("A-001");
windowEvent("wheel");
await steps(2);
assert.equal(rowOf("A-001").scrolled, undefined);
await finish();
''')

    def test_the_combined_pdf_and_the_report_are_opened_and_each_file(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
tap($("combine")); await settle();
await begin(); await finish();
assert.equal(headline(), "Exported");
const file = rowOf("A-000").querySelector(".se-open");
assert.equal(file.getAttribute("aria-label"), "Open A-000 - Cover.pdf");
tap(file); assert.ok(last("open_path").kwargs.path.endsWith("A-000 - Cover.pdf")); await serve("open_path");
tap($("btn-folder")); assert.ok(last("open_path").kwargs.path.endsWith("out")); await serve("open_path");
tap($("btn-combined")); assert.ok(last("open_path").kwargs.path.endsWith("Tower Combined.pdf")); await serve("open_path");
tap($("btn-report")); assert.ok(last("open_path").kwargs.path.endsWith(".txt")); await serve("open_path");
await control("fail", "open_path", "No program opens it.");
tap(file); await serve("open_path");
assert.equal(note(), "It can't be opened. No program opens it.");
''', errors=True)

    def test_a_single_pdf_that_was_deleted_is_not_opened(self):
        self.run_page(r'''
await open();
tap($("combine")); await settle();
tap($("delete-singles")); await settle();
await begin(); await finish();
assert.equal(statesOf("A-101")[0].endsWith(", then deleted"), true);
assert.ok(!rowOf("A-101").querySelector(".se-open"));
assert.ok(rowOf("Combined PDF").querySelector(".se-open"));
''')

    def test_a_change_goes_back_to_the_plan_and_export_again_only_when_nothing_changed(self):
        self.run_page(r'''
await open();
await begin(); await finish();
assert.equal(label(), "Export again"); assert.ok(shown("result"));
comeBack(); await settle();
assert.ok(shown("result")); assert.equal(label(), "Export again");
format("dwg"); await settle();
assert.ok(!shown("result")); assert.equal(label(), "Export 1 file"); assert.equal(headline(), "1 file is ready");
format("pdf"); await settle();
assert.equal(label(), "Export again");
format("dwg"); await settle();
await begin(); await finish();
assert.ok(shown("result"));
tap($("btn-names-again")); await flush();
assert.ok(!shown("result")); assert.ok(nameButtons("A-101").length); assert.equal(document.activeElement, $("headline"));
''')

    def test_a_note_of_the_run_is_listed_and_the_report_of_a_failure_is_said(self):
        self.run_page(r'''
await control("trouble", "A-000", "dwg", "Exporting is not allowed in the current application mode.");
await control("trouble", "A-001", "dwg", "Exporting is not allowed in the current application mode.");
await control("trouble", "A-9", "dwg", "Exporting is not allowed in the current application mode.");
await open();
which("All sheets"); await settle();
format("dwg"); await settle();
await begin(); await finish();
assert.deepEqual(above(), ["Warning: Three DWG files in a row failed in the same way, so the rest of them is left out."]);
assert.equal(headline(), "Nothing was exported");
assert.equal(statesOf("A-10")[0], "Left out");
''')

    def test_execute_says_why_not(self):
        self.run_page(r'''
await open();
await control("unwritable", "D:\\out can't be written to: access is denied.");
await begin(); await settle();
assert.ok(!shown("progress")); assert.equal(label(), "Try again"); assert.equal(state(), "Not started");
assert.equal(words("preview-problem"), "The export could not start. D:\\out can't be written to: access is denied.");
for (const id of ["step-sheets", "step-files", "step-names"]) assert.ok(!$(id).inert, id);
assert.ok(nameButtons("A-101").length);
await control("unwritable", "");
await hit(); await serve("plan"); await serve("execute");
assert.equal(label(), "Stop");
await finish();
''')

    def test_something_in_the_way_now_is_shown_and_nothing_runs(self):
        self.run_page(r'''
await open();
typeIn($("template"), "{Sheet Number}"); await settle();
await control("remove_sheet", "A-101");
await begin(); await settle();
assert.ok(!shown("progress")); assert.equal(headline(), "Choose at least one sheet"); assert.ok(locked(primary()));
assert.equal(spoken.filter(w => w === "Something is in the way now, so nothing was exported.").length, 1);
''')

    def test_execute_that_fails_can_be_tried_again(self):
        self.run_page(r'''
await open();
await control("fail", "execute", "Revit is busy.");
await hit(); await serve("execute");
assert.equal(label(), "Try again"); assert.equal(words("preview-problem"), "The export could not start. Revit is busy."); assert.ok(!shown("progress"));
await control("mend", "execute");
await hit(); await serve("plan"); await serve("execute");
assert.equal(label(), "Stop");
await finish();
''', errors=True)

    def test_closing_during_a_run_stops_it_and_the_window_stays(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
await begin(); await steps(1);
assert.match(note(), /Close stops the export first\./);
tap($("btn-close")); await serve("close_window");
assert.equal(note(), "Stopping after the file that Revit has now. 0:00. Then close the window again.");
assert.equal(label(), "Stopping…");
assert.equal(spoken[spoken.length - 1], "Stopping after this file. Close the window again when it has ended.");
await finish();
assert.equal(headline(), "Stopped");
tap($("btn-close")); assert.equal(unanswered("close_window").length, 1);
''')

    def test_escape_does_not_stop_a_run(self):
        self.run_page(r'''
await open();
await begin(); await steps(1);
escape(); await flush();
nothingWaits("stop"); nothingWaits("close_window"); assert.equal(label(), "Stop");
assert.equal(spoken[spoken.length - 1], "The export goes on. Press Stop to end it.");
await finish();
''')

    def test_a_page_loaded_again_during_a_run_waits_for_the_end(self):
        self.run_page(r'''
window.ToolMotion.toggle(); await flush();
const first = waiting("init_data");
await answer(first, {running: true});
assert.equal(label(), "Stop"); assert.ok(shown("progress")); assert.equal(headline(), "Starting the export…");
await deliver([{event: "export_progress", data: {done: 3, of: 9, sheets_done: 3, sheets: 9, phase: "export", now: {id: "1", number: "A-9", format: "pdf", views: 0}, seconds: 75, average: 20, recent: 20, recent_of: 3, by_format: {}, combining: 0}}]);
assert.equal(headline(), "3 of 9 files"); assert.equal($("now-words").textContent, "Revit has A-9 as PDF now.");
assert.match($("time-words").textContent, /^1:15 so far\. About 2 minutes left\.$/);
await hit(); waiting("stop");
await deliver([{event: "export_finished", data: {status: "stopped", title: "Stopped", sentence: "3 files exported, 6 left out.", ok: 3, failed: 0, skipped: 6, others: 0, combined: null, deleted: [], folder: "D:\\out", reports: ["D:\\out\\r.txt"], seconds: 80}}]);
await serve("init_data"); await settle();
assert.equal(headline(), "Stopped"); assert.equal($("result-sentence").textContent, "3 files exported, 6 left out.");
assert.ok(shown("btn-folder")); assert.ok(!shown("btn-combined"));
''')


@unittest.skipUnless(NODE, "Node required")
class UnfinishedTests(NodeCase):
    def test_what_froze_is_on_top_and_the_sheet_is_set_to_raster(self):
        self.run_page(r'''
await open();
assert.ok(shown("unfinished"));
assert.match($("unfinished").textContent, /^Revit froze or closed while it exported A-201 as PDF \(vector\)/);
assert.match($("unfinished").textContent, /The sheet is set to raster now\./);
const report = $("unfinished").querySelectorAll("button").find(b => b.textContent === "Open the report");
tap(report); assert.ok(last("open_path").kwargs.path.endsWith(".txt")); await serve("open_path");
which("All sheets"); await settle();
assert.equal(choices().raster.length, 1);
assert.ok(rowOf("A-201").querySelector(".se-raster").querySelector("input").checked);
assert.match(notesOf("A-201")[0], /^Froze Revit before, as PDF \(vector\) on .* Raster leaves out the step that froze\.$/);
tap($("unfinished").querySelectorAll("button").find(b => b.textContent === "Dismiss")); await flush();
assert.ok(!shown("unfinished")); assert.equal(document.activeElement, $("headline"));
''', query="froze")


@unittest.skipUnless(NODE, "Node required")
class KeyboardTests(NodeCase):
    def test_a_problem_that_is_out_of_sight_has_a_way_to_it_in_each_foot(self):
        self.run_page(r'''
await open();
typeIn($("template"), "{project:Nope}"); await settle();
assert.ok(!shown("btn-goto") && !shown("btn-goto-short"), "not while it can be seen");
rowOf("A-101").rect = {left: 10, top: 900, right: 110, bottom: 930, width: 100, height: 30};
$("sheet").rect = {left: 0, top: 0, right: 800, bottom: 600, width: 800, height: 600};
windowEvent("scroll");
assert.equal(words("btn-goto"), "Show the first one"); assert.equal(words("btn-goto-short"), "Show the first one");
tap($("btn-goto-short"));
assert.equal(rowOf("A-101").scrolled.block, "nearest");
assert.equal(document.activeElement, nameButtons("A-101")[0]);
''')

    def test_escape_closes_what_is_open_first(self):
        self.run_page(r'''
await open();
tap($("btn-which"));
assert.ok(!$("which-menu").hidden);
escape(); assert.ok($("which-menu").hidden); nothingWaits("close_window");
$("search").focus(); typeIn($("search"), "level"); await flush();
escape(); assert.equal($("search").value, ""); assert.equal(numbers().length, 9); nothingWaits("close_window");
escape(); assert.equal(sent("close_window").length, 1);
''')

    def test_escape_asks_twice_when_names_were_typed(self):
        self.run_page(r'''
await open();
tap(nameButtons("A-101")[0]); field("A-101").value = "Kept"; dispatch(field("A-101"), "keydown", {key: "Enter"}); await settle();
escape(); await flush();
nothingWaits("close_window"); assert.equal(note(), "Press Escape again to close. The names you typed will be gone.");
assert.equal(spoken[spoken.length - 1], note());
dispatch(window, "keydown", {key: "Tab"}); await flush();
assert.match(note(), /^Nothing in the project/);
escape(); escape(); assert.equal(sent("close_window").length, 1);
'''.replace("press_ = 0;\n", ""))

    def test_a_page_that_breaks_leaves_only_close(self):
        self.run_page(r'''
await open();
windowEvent("error", {message: "boom"});
assert.equal(note(), "The page stopped working, so nothing can be done from here. Close this window and run the tool again.");
assert.ok($("main-body").inert); assert.ok(locked(primary())); assert.equal(document.activeElement, $("btn-close"));
assert.equal(state(), "Stopped");
assert.deepEqual(reported(), ["boom"]);
escape(); nothingWaits("close_window");
tap($("btn-close")); assert.equal(sent("close_window").length, 1);
''', errors=True)

    def test_a_page_that_breaks_during_a_run_says_that_the_export_goes_on(self):
        self.run_page(r'''
await open();
await begin(); await steps(1);
windowEvent("error", {message: "boom"});
assert.equal(note(), "The page stopped working. The export goes on. Close stops it after the file that Revit has now.");
assert.equal(document.activeElement, $("btn-close"));
await control("step", 0);
assert.equal(note(), "The page stopped working. The export goes on. Close stops it after the file that Revit has now.", "events change nothing");
''', errors=True)

    def test_the_keyboard_reaches_each_name_and_the_rows_stay(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
const name = nameButtons("A-101")[0];
name.focus();
typeIn($("template"), "{Sheet Number}"); $("template").focus(); await settle();
assert.equal(document.activeElement, $("template"), "the field that is typed in keeps the keyboard");
nameButtons("A-101")[0].focus(); comeBack(); await settle();
assert.equal(document.activeElement, nameButtons("A-101")[0]);
assert.equal(nameButtons("A-101")[0].getAttribute("aria-label"), "PDF file of sheet A-101: A-101.pdf. Press to type another name.");
''')

    def test_in_one_column_a_run_is_brought_into_view(self):
        self.run_page(r'''
await open();
await begin();
assert.deepEqual($("headline").scrolled, {block: "start"});
await finish();
''', before="narrow = true;")


if __name__ == "__main__":
    unittest.main()
