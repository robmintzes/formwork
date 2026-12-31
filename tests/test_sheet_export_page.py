# SPDX-License-Identifier: MIT
"""Sheet Export's page: the generated HTML and script over a stand-in document, talking to the web kit's own bridge. The page runs in Node, and what it asks Python is
answered while it runs by the tool's real Python on the stand-in Revit, events and all, so a change on either side of the contract shows here. The look is reviewed
in a browser."""

from __future__ import annotations

import json
import os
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
NODE = shutil.which("node") if os.name == "nt" else None         # what answers the page is the tool's own Python, which has Windows' rules for files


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


def remember(host, *numbers):
    """These sheets were exported as raster the last time."""
    script = _script()
    ids = ["{}".format(host.doc.sheets[number].Id.Value) for number in numbers]
    script.remembered.write("sheet-export", script.names.with_kept({}, host.window.key, str(script.folder), ids, script.remembered.fits))


CONTROLS = {function.__name__: function for function in
            (fail, mend, open_sheet, changed, add_sheet, remove_sheet, remove_setup, firm_setups, slow_look, trouble, unwritable, write, no_cache, step, seconds, remember)}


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
const typeName = async (number, value, at) => { tap(nameButtons(number)[at || 0]); field(number).value = value; dispatch(field(number), "keydown", {key: "Enter"}); await settle(); };
const rasterBox = number => rowOf(number).querySelector(".se-raster").querySelector("input");
const seen = id => $(id).querySelector(".se-goes__seen").textContent;
const heard = id => $(id).querySelector(".sr-only").textContent;
const newWords = id => $(id).querySelector(".se-goes__new").textContent;
const failures = () => $("failures").querySelectorAll("li").map(li => li.querySelectorAll("strong, span").map(n => n.textContent));
const SAVE = "Save the project first: Revit doesn't react while it exports.";
const ONE = "1 file will replace one that is there. The old one moves to _Export Reports.";
const many = n => n + " files will replace ones that are there. The old ones move to _Export Reports.";
const NINE = ["A-000 - Cover", "A-001 - General Notes", "A-101 - Finish Plan - Level 1", "A-102 - Ceiling Plan - Level 1", "A-201 - Lobby Elevations"];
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
        # Nothing here is "updated in place", so the header has no mark that says so.
        self.assertNotIn("data-usage", page)
        for part in ('class="ws-header"', 'class="ws-wordmark"', 'class="ws-motion"', "ws-divider", "ws-actions", "ws-preview", "ws-segment",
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
        # What is replaced is kept, so the foot says it plainly: no sign and no bar of a warning.
        self.assertNotIn("se-warn", css + rendered()["tool.js"])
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
                # The foot can be six lines high: what has the keyboard is scrolled to above it.
                self.assertIn("scroll-padding-bottom: 210px", slim)
                # What the short line says is not shown a second time in the page; a screen reader still reads it there.
                self.assertRegex(slim, r"\.se \.se-foot--twice \{ position: absolute; width: 1px; height: 1px;[^}]*clip-path: inset\(50%\)")
                self.assertIn("overflow-wrap: anywhere", css)
                self.assertIn("table-layout: fixed", css)

    def test_a_low_window_with_two_panes_scrolls_the_progress_with_the_list(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            short = css[css.index("@media (min-width: 761px) and (max-height: 500px)"):css.index("@media (max-width: 760px) {")]
            with self.subTest(profile=name):
                self.assertIn(".se-running .se-top { position: static; }", short)

    def test_what_is_hidden_from_sight_in_a_scroller_stays_in_it(self):
        # Else the links that skip a list are placed against the page, which becomes as high as the list is long.
        for name in PROFILES:
            self.assertIn(".se .ws-rail__scroll, .se-sheet { position: relative; }", rendered(name)["tool.css"])

    def test_what_each_layout_shows_of_the_lines(self):
        for name in PROFILES:
            files = rendered(name)
            css = files["tool.css"]
            narrow = css[css.index("@media (max-width: 760px) {"):css.index("@media (max-width: 560px)")]
            slim = css[css.index("@media (max-width: 760px) and (max-height: 560px)"):]
            with self.subTest(profile=name):
                # Where the files go, and how far a run is: under the headline, and in one column in the foot.
                self.assertIn(".se .se-goes--foot, .se .se-far { display: none; }", css)
                self.assertRegex(narrow, r"\.se \.se-goes--head \{ display: none; \}")
                self.assertRegex(narrow, r"\.se \.se-goes--foot \{ display: flex;")
                self.assertRegex(narrow, r"\.se \.se-far \{ display: flex;")
                # The advice to save stands over the list only where the foot has no room for it.
                self.assertIn(".se .se-savefirst { display: none; }", css)
                self.assertRegex(slim, r"\.se \.se-savefirst \{ display: block; \}")
                # A way past each long list, seen when it has the keyboard.
                self.assertRegex(css, r"\.se-skip \{[^}]*clip-path: inset\(50%\)")
                self.assertRegex(css, r"\.se-skip:focus \{[^}]*clip-path: none")
                page = files["tool.html"]
                self.assertRegex(page, r'id="btn-skip-sheets" type="button">Skip the list of sheets</button>\s*<ul class="se-sheets"')
                self.assertRegex(page, r'id="btn-skip-files" type="button" hidden>Skip the list of files</button>\s*<table')
                self.assertRegex(page, r'id="btn-which" type="button" aria-labelledby="which-label which-words"')
                self.assertRegex(page, r'id="btn-names" type="button" aria-labelledby="names-label names-words"')
                self.assertNotIn('id="looking"', page)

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
assert.deepEqual(columns(), ["head-pdf", "head-raster"]);
assert.equal(note(), SAVE);
assert.equal(state(), "Nothing exported yet");
assert.equal($("short-note").textContent, note());
assert.deepEqual(spoken, ["1 file is ready"], "nothing before the first plan, and then the headline once");
for (const id of ["progress", "result", "unfinished", "preview-problem", "problems", "only-row", "btn-template-all", "raster-kept", "save-first", "removed", "far", "dwg-box", "by-format-row", "combine-more"]) assert.ok(!shown(id), id);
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
// The headline says it, and nothing says it again.
assert.equal(headline(), "This project has no sheets to export"); assert.equal(note(), ""); assert.equal(words("none-found"), ""); assert.equal(words("short-note"), "");
tap(primary()); assert.equal(spoken[spoken.length - 1].trim(), headline());
assert.ok(locked(primary())); assert.ok($("chk-all").disabled); assert.ok(!shown("btn-skip-sheets")); assert.ok(!shown("btn-skip-files"));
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
assert.equal($("which-words").textContent, "Permit Set, without 1 sheet"); assert.equal(choices().set, "Permit Set");
assert.deepEqual(rowNumbers(), ["A-201", "A-101", "A-9"], "the set stays, with its order");
tap(sheetBox("A-101")); await settle();
assert.equal($("which-words").textContent, "Permit Set, without 2 sheets");
tap(sheetBox("A-101")); tap(sheetBox("A-000")); await settle();
assert.equal($("which-words").textContent, "Permit Set");
tap(sheetBox("A-001")); await settle();
assert.equal($("which-words").textContent, "My own choice"); assert.equal(choices().set, "", "a sheet that isn't in it");
''')

    def test_the_open_sheet_is_asked_for_when_it_is_chosen(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
await control("open_sheet", "A-201");
const list = $("sheet-list");
list.rect = {left: 0, top: 100, right: 200, bottom: 300, width: 200, height: 200}; list.scrollTop = 0;
sheetBox("A-201").parentNode.parentNode.rect = {left: 0, top: 500, right: 200, bottom: 530, width: 200, height: 30};
which("The open sheet (A-101)"); await serve("active_sheet"); await settle();
assert.deepEqual(picked(), ["A-201"]); assert.equal($("which-words").textContent, "The open sheet (A-201)");
assert.equal(list.scrollTop, 230, "only the list scrolls");
assert.equal(sheetBox("A-201").parentNode.parentNode.scrolled, undefined, "never the page");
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

    def test_opening_the_window_scrolls_the_list_to_the_open_sheet_and_not_the_page(self):
        self.run_page(r'''
window.ToolMotion.toggle(); await flush();
$("sheet-list").rect = {left: 0, top: 100, right: 200, bottom: 120, width: 200, height: 20};
$("sheet-list").scrollTop = 0;
await serve("init_data");
await wait(0);
assert.ok(boxes().every(box => box.parentNode.parentNode.scrolled === undefined));
assert.deepEqual(scrolls, []);
''')

    def test_what_is_left_out_of_a_set_stays_left_out_when_the_project_changes(self):
        self.run_page(r'''
await open();
which("Permit Set"); await settle();
tap(sheetBox("A-9")); await settle();
await control("add_sheet", "A-300", "New sheet");
comeBack(); await settle();
assert.equal($("which-words").textContent, "Permit Set, without 1 sheet"); assert.deepEqual(picked(), ["A-000", "A-101", "A-201"]);
''')

    def test_a_way_past_each_long_list(self):
        self.run_page(r'''
await open();
assert.ok(shown("btn-skip-sheets")); assert.ok(shown("btn-skip-files"));
tap($("btn-skip-sheets")); assert.equal(document.activeElement, $("format-pdf"));
tap($("btn-skip-files")); assert.equal(document.activeElement, $("files-end"));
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
const box = rasterBox("A-101");
assert.ok(box.checked && box.disabled);
assert.ok(!shown("combine-more"));
tap($("combine")); await settle();
assert.ok(shown("combine-more")); assert.equal($("combined-name").value, "Tower Combined"); assert.equal(choices().combine, true);
assert.deepEqual(rows().map(r => r.querySelector(".se-number").textContent), ["A-101", "Combined PDF"]);
tap($("only-combined")); await settle(); assert.equal(choices().only_combined, true); assert.ok(!("delete_singles" in choices()));
assert.equal($("only-combined").parentNode.textContent, "Only the combined PDF, no single ones");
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

    def test_where_the_files_go_is_said_under_the_headline_and_in_the_foot(self):
        self.run_page(r'''
await open();
const out = $("folder").value;
for (const id of ["goes", "goes-foot"]) {
  assert.ok(shown(id), id); assert.equal(heard(id), "Folder: " + out + ".");
  assert.equal($(id).querySelector(".se-goes__seen").title, out); assert.equal($(id).querySelector("button").getAttribute("aria-label"), "Change the folder");
}
format("both"); await settle();
assert.equal(heard("goes"), "Folder: " + out + ", in PDF and DWG folders.");
assert.ok(seen("goes").endsWith(", in PDF and DWG folders."));
tap($("by-format")); await settle();
assert.equal(heard("goes"), "Folder: " + out + ".");
// Of a long path the middle gives way, not the end; the whole one is its title and what is heard.
const long = out + "\\a-very-long-name-of-a-client\\a-very-long-name-of-a-project-and-its-phase\\Issued\\2026-12-30";
typeIn($("folder"), long); await settle();
assert.ok(seen("goes").startsWith("Folder: " + long.slice(0, 3) + "…\\"), seen("goes"));
assert.ok(seen("goes").endsWith("\\Issued\\2026-12-30."), seen("goes")); assert.ok(seen("goes").length < 75, seen("goes"));
assert.equal(heard("goes"), "Folder: " + long + "."); assert.equal($("goes").querySelector(".se-goes__seen").title, long);
typeIn($("folder"), "\\\\server\\share\\a-very-long-name-of-a-client\\a-very-long-name-of-a-project\\Issued"); await settle();
assert.equal(seen("goes"), "Folder: \\\\server\\share\\…\\Issued.");
// Change puts the keyboard into the folder's field.
for (const id of ["goes", "goes-foot"]) {
  $("headline").focus(); $("folder").scrolled = undefined;
  tap($(id).querySelector("button"));
  assert.equal(document.activeElement, $("folder"), id); assert.equal($("folder").scrolled.block, "nearest", "no farther than it has to");
}
// The field shows the end of its path when nobody is in it.
$("folder").scrollWidth = 999; $("folder").scrollLeft = 0;
$("headline").focus(); await wait(0);
assert.equal($("folder").scrollLeft, 999);
''')

    def test_a_folder_that_is_not_there_yet_says_that_export_makes_it(self):
        absent = next(letter for letter in "QXYZWVU" if not Path(letter + ":\\").exists())
        self.run_page(r'''
await open();
assert.ok(!shown("folder-new")); assert.equal(newWords("goes"), "");
const out = $("folder").value;
typeIn($("folder"), out + "\\new"); await settle();
assert.equal(words("folder-new"), "This folder isn't there yet. Export makes it.");
assert.equal($("folder").getAttribute("aria-describedby"), "folder-new");
for (const id of ["goes", "goes-foot"]) assert.equal(newWords(id), " This folder isn't there yet. Export makes it.", id);
typeIn($("folder"), out); await settle();
assert.ok(!shown("folder-new")); assert.equal(newWords("goes"), ""); assert.equal($("folder").getAttribute("aria-describedby"), null);
// Nothing makes a folder on a drive that can't be reached: that is a problem, like the others.
typeIn($("folder"), "DRIVE:\\sets"); await settle();
assert.equal(headline(), "DRIVE: can't be reached"); assert.ok(!shown("folder-new")); assert.ok(!shown("goes"));
'''.replace("DRIVE", absent))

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

    def test_the_example_goes_by_the_first_sheet_without_a_typed_name(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
await typeName("A-000", "Front");
assert.equal(words("example"), "For A-001: A-001 - General Notes.pdf");
tap($("btn-template-all")); await settle();
assert.equal(words("example"), "For A-000: A-000 - Cover.pdf");
which("The open sheet (A-101)"); await serve("active_sheet"); await settle();
await typeName("A-101", "Front");
assert.ok(!shown("example"), "no sheet goes by the template");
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

    def test_the_names_taken_back_by_the_template_can_be_put_back(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
await typeName("A-101", "Floor"); await typeName("A-102", "Ceiling");
tap($("btn-template-all")); await settle();
assert.equal(words("removed-words"), "2 typed names removed."); assert.equal($("btn-put-back").textContent, "Put them back");
assert.equal(spoken[spoken.length - 1], "2 typed names removed."); assert.ok(shown("tools")); assert.ok(!shown("btn-template-all"));
tap($("btn-put-back")); await settle();
assert.equal(nameOf("A-101"), "Floor.pdf"); assert.equal(nameOf("A-102"), "Ceiling.pdf"); assert.ok(!shown("removed"));
tap($("btn-template-all")); await settle();
tap(sheetBox("A-000")); await settle();
assert.ok(!shown("removed"), "until something else changes");
''')

    def test_a_name_typed_for_one_format_goes_for_the_other_one_too(self):
        self.run_page(r'''
await open();
format("both"); await settle();
tap(nameButtons("A-101")[0]); field("A-101").value = "Floor"; dispatch(field("A-101"), "keydown", {key: "Enter"});
assert.equal(nameOf("A-101", 1), "Floor.dwg", "at once, before Python has checked it");
assert.equal(rowOf("A-101").querySelectorAll(".se-typed").length, 2);
await settle();
assert.equal(nameOf("A-101", 1), "Floor.dwg"); assert.equal(rowOf("A-101").querySelectorAll(".se-typed").length, 2);
// Emptied, both go back to the template, though only one was typed.
await typeName("A-101", "", 1);
assert.equal(nameOf("A-101", 0), "A-101 - Finish Plan - Level 1.pdf"); assert.equal(nameOf("A-101", 1), "A-101 - Finish Plan - Level 1.dwg");
assert.deepEqual(choices().typed, {});
''')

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
await typeName("A-000", "Cover");
typeIn($("template"), "{Sheet Number} {project:Nope}"); await settle();
assert.equal(headline(), "8 of 9 sheets have a problem"); assert.ok(!shown("template-problem"), "one sheet doesn't have it");
const listed = () => above().filter(t => t.startsWith("Problem"));
assert.deepEqual(listed(), ["Problem on 8 sheets (A-001, A-9, A-10 and 5 more): There is no project parameter Nope."]);
assert.deepEqual(notesOf("A-001").filter(t => t.startsWith("Problem")), ["Problem: see above the list."]);
format("both"); await settle();
assert.equal(listed().length, 1, "once, not once for each format");
''')

    def test_a_problem_that_every_sheet_has_is_one_of_the_template(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
typeIn($("template"), "{Sheet Number} {project:Nope}"); await settle();
const said = "There is no project parameter Nope.";
assert.equal(headline(), "The file names have a problem"); assert.equal(note(), "Change how files are named."); assert.ok(locked(primary()));
assert.equal(words("template-problem"), said); assert.equal($("template").getAttribute("aria-describedby"), "example template-problem");
assert.deepEqual(listedProblems(), [said]); assert.ok(!above().some(t => t.includes("Nope")), "once over the list, not twice");
assert.ok(rows().every(row => !row.querySelectorAll(".se-note").length && !row.classList.contains("se-row--problem")), "no pointer in the rows");
assert.ok(!shown("only-row")); assert.equal(spoken[spoken.length - 1], headline());
typeIn($("template"), "{Sheet Number}"); await settle();
assert.ok(!shown("template-problem")); assert.equal($("template").getAttribute("aria-describedby"), "example");
''')

    def test_a_file_that_is_there_and_a_name_that_lost_characters(self):
        self.run_page(r'''
await control("write", "A-000 - Cover.pdf");
await open();
which("All sheets"); await settle();
assert.deepEqual(notesOf("A-000"), ["Replaces the one that is there."]);
assert.equal(note(), ONE + " " + SAVE); assert.equal(label(), "Export 9 files, replace 1");
assert.deepEqual(notesOf("ID-1"), ["Windows doesn't allow some characters, so a dash stands in their place."]);
assert.ok(shown("head-note"));
''')

    def test_an_empty_parameter_and_no_name(self):
        self.run_page(r'''
await open();
typeIn($("template"), "{project:Client Name}"); await settle();
assert.equal(headline(), "The file names have a problem"); assert.equal(nameOf("A-101"), "No name");
assert.ok(nameButtons("A-101")[0].classList.contains("se-name--none"));
assert.equal(words("template-problem"), "Client Name is empty."); assert.deepEqual(notesOf("A-101"), []);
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
assert.equal(note(), "Files in the folder have changed, so nothing was exported yet. Check which ones are replaced, then press Export again.");
assert.ok(notesOf("A-101").includes("Replaces the one that is there."));
assert.equal(label(), "Export 4 files, replace 1");
await hit(); await settle(); await finish();
assert.equal(headline(), "Exported");
''')

    def test_a_press_right_after_a_typed_name_still_lands_and_the_foot_says_how_many(self):
        self.run_page(r'''
await control("write", "A-000 - Cover.pdf");
await control("write", "A-001 - General Notes.pdf");
await open();
which("All sheets"); await settle();
assert.equal(note(), many(2) + " " + SAVE);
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

    def test_it_says_to_save_first_and_over_the_list_when_the_slim_foot_has_no_room(self):
        self.run_page(r'''
await open();
assert.equal(note(), SAVE); assert.equal($("short-note").textContent, SAVE); assert.ok(!shown("save-first"));
await control("write", "A-101 - Finish Plan - Level 1.pdf"); await control("no_cache"); comeBack(); await settle();
assert.equal(note(), ONE + " " + SAVE);
assert.equal($("short-note").textContent, ONE);
// Nothing is lost, so it is no warning.
assert.ok(!problem()); assert.equal($("action-note").querySelectorAll("*").length, 0);
assert.ok(shown("save-first")); assert.equal($("save-first").textContent, SAVE);
''')

    def test_each_row_says_that_it_replaces_a_file_and_the_button_says_how_many(self):
        self.run_page(r'''
for (const name of NINE) await control("write", name + ".pdf");
await open();
which("All sheets"); await settle();
assert.equal(label(), "Export 9 files, replace 5");
assert.equal(note(), many(5) + " " + SAVE); assert.ok(!problem());
for (const number of ["A-000", "A-001", "A-101", "A-102", "A-201"]) assert.deepEqual(notesOf(number).filter(t => t.startsWith("Replaces")), ["Replaces the one that is there."], number);
assert.ok(!above().some(t => /Replaces/.test(t)), "never folded into one over the list");
assert.ok(!notesOf("A-000").includes("More above the list."));
which("Permit Set"); await settle();
assert.equal(label(), "Export 4 files, replace 3");
''')

    def test_what_becomes_of_the_single_pdfs_is_said_at_their_box(self):
        self.run_page(r'''
await control("no_cache");
await open();
which("All sheets"); await settle();
tap($("combine")); await settle(); tap($("only-combined")); await settle();
assert.ok(shown("only-combined-words")); assert.equal($("only-combined-words").textContent, "If a sheet is missing in it, the single ones go into a folder of their own.");
assert.equal(note(), SAVE, "the foot has enough to say");
tap($("only-combined")); await settle(); assert.ok(!shown("only-combined-words")); tap($("only-combined")); await settle();
for (const name of NINE) await control("write", name + ".pdf");
comeBack(); await settle();
// No single one goes into the folder, so none of those there is replaced.
assert.equal(note(), SAVE); assert.equal(label(), "Export 9 files"); assert.deepEqual(notesOf("A-000"), []);
await control("write", "Tower Combined.pdf"); comeBack(); await settle();
assert.equal(note(), ONE + " " + SAVE); assert.equal(label(), "Export 9 files, replace 1");
tap($("combine")); await settle();
assert.equal(note(), many(5) + " " + SAVE, "without a combined one the single ones are written");
''')

    def test_what_revit_may_replace_beside_a_dwg_is_said_at_the_row_and_in_the_foot(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
format("dwg"); await settle();
const said = () => notesOf("A-201").filter(t => t.startsWith("May also"));
assert.deepEqual(said(), ["May also replace 1 file that belongs to it: A-201 - Lobby Elevations.pcp."]);
assert.equal(note(), ONE + " Revit may also replace 1 file that belongs to the DWGs. " + SAVE);
tap($("one-dwg")); await settle();
assert.deepEqual(said(), ["May also replace 2 files that belong to it: A-201 - Lobby Elevations-Lobby 3D.dwg, A-201 - Lobby Elevations.pcp."]);
assert.equal(note(), ONE + " Revit may also replace 2 files that belong to the DWGs. " + SAVE);
assert.equal(label(), "Export 9 files, replace 1");
format("pdf"); await settle();
assert.deepEqual(said(), []); assert.equal(note(), many(2) + " " + SAVE);
''', query="before")

    def test_of_many_files_beside_a_dwg_three_are_named_and_the_foot_says_it_alone(self):
        self.run_page(r'''
const base = "A-101 - Finish Plan - Level 1";
for (const end of ["-a.dwg", "-b.dwg", "-c.dwg", "-d.dwg", ".pcp"]) await control("write", base + end);
await open();
format("dwg"); await settle(); tap($("one-dwg")); await settle();
assert.deepEqual(notesOf("A-101"), ["May also replace 5 files that belong to it: " + base + "-a.dwg, " + base + "-b.dwg, " + base + "-c.dwg and 2 more."]);
assert.equal(note(), "Revit may also replace 5 files that belong to the DWGs. " + SAVE); assert.equal($("short-note").textContent, "Revit may also replace 5 files that belong to the DWGs.");
assert.equal(label(), "Export 1 file");
''')

    def test_it_does_not_export_when_there_is_more_to_replace_beside_a_dwg(self):
        self.run_page(r'''
await control("no_cache");
await open();
format("dwg"); await settle();
typeIn($("folder"), $("folder").value);
await control("write", "A-101 - Finish Plan - Level 1.pcp");
await wait(1500);
await hit(); await settle();
assert.equal(sent("execute").length, 0);
assert.equal(spoken[spoken.length - 1], "The list changed, so nothing was exported. Check it, then press Export again.");
''')

    def test_sheets_that_are_raster_from_last_time_are_said_and_can_be_set_back(self):
        self.run_page(r'''
await control("remember", "A-000", "A-001", "A-102", "A-201", "ID-1");
await open();
assert.ok(!shown("raster-kept"), "the open sheet isn't one of them");
which("All sheets"); await settle();
assert.equal(words("raster-kept-words"), "5 sheets are set to raster from last time: A-000, A-001, A-102 and 2 more.");
assert.equal($("btn-raster-back").textContent, "Set them back");
tap(rasterBox("A-000")); await settle();
assert.equal(words("raster-kept-words"), "4 sheets are set to raster from last time: A-001, A-102, A-201 and 1 more.");
tap(rasterBox("A-000")); await settle();
assert.equal(words("raster-kept-words"), "4 sheets are set to raster from last time: A-001, A-102, A-201 and 1 more.", "changed by hand, it isn't from last time");
tap($("raster-all")); await settle(); assert.ok(!shown("raster-kept")); tap($("raster-all")); await settle();
format("dwg"); await settle(); assert.ok(!shown("raster-kept")); format("pdf"); await settle();
tap($("btn-raster-back")); await settle();
assert.ok(!shown("raster-kept")); assert.equal(choices().raster.length, 1, "what was set by hand stays");
assert.equal(document.activeElement, $("headline"));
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
tap($("chk-all")); await serve("plan");
assert.ok(!locked(primary()), "the names are checked, so it can be exported");
assert.ok(!spoken.some(w => /looking/i.test(w)) && !/looking/i.test($("sheet").textContent), "nobody waits for it");
await serve("look");
format("dwg"); await flush();
assert.equal(unanswered("plan").length, 0, "a look is on its way");
await serve("look");
assert.equal(unanswered("plan").length, 1, "the change goes before the next look"); nothingWaits("look");
await settle();
assert.equal(unanswered("plan").length, 0);
''')

    def test_what_can_take_long_is_one_quiet_line_over_the_list(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
assert.equal(above().length, 1); assert.match(above()[0], /^CAD or a point cloud can make these sheets take longer: A-000, A-101, A-102 and 1 more\.$/);
assert.ok($("notes").querySelector("li").classList.contains("se-note--note"), "quiet");
assert.ok(rows().every(row => !/CAD|point cloud|above the list/.test(row.textContent)), "nothing in the rows");
format("dwg"); await settle();
assert.deepEqual(above(), []);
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
assert.equal(note(), ONE + " " + SAVE);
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
assert.equal($("result-sentence").textContent, "17 files exported, 1 failed. The combined PDF lacks A-001. It is named Tower Combined incomplete.pdf.");
assert.deepEqual($("failures").querySelectorAll("li").map(li => li.textContent), ["A-001 - General Notes.pdfThe printer driver reported an error."]);
assert.equal(state(), "Exported, but not all of it");
assert.equal(label(), "Export all 18 again");
assert.ok(shown("btn-folder")); assert.ok(shown("btn-combined")); assert.ok(shown("btn-report"));
assert.deepEqual(statesOf("A-000"), ["Done, 4 s", "Done, 4 s"]);
assert.deepEqual(statesOf("Combined PDF"), ["Done"]);
assert.equal(nameOf("Combined PDF"), "Tower Combined incomplete.pdf");
assert.equal(spoken.filter(w => w.startsWith("Exported, but not all of it.")).length, 1);
assert.ok(!spoken.some(w => /Done, 4 s|of 18 files/.test(w)), "not every file is said");
assert.equal(document.activeElement, $("headline"));
assert.ok(!$("step-files").inert);
assert.equal(note(), many(17) + " Revit may also replace 9 files that belong to the DWGs. " + SAVE, "an incomplete set never takes the place of a complete one");
''')

    def test_after_a_run_the_same_export_says_what_it_replaces_as_plainly_as_before(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
await begin(); await finish();
assert.equal(note(), many(9) + " " + SAVE); assert.equal($("short-note").textContent, many(9)); assert.ok(!problem());
assert.ok(shown("save-first"), "a low window has room for one of the two");
assert.ok(!shown("btn-replaced"), "nothing was replaced");
tap($("btn-names-again")); await flush();
assert.equal(note(), many(9) + " " + SAVE);
which("The open sheet (A-101)"); await serve("active_sheet"); await settle();
await begin(); await finish();
assert.equal(note(), ONE + " " + SAVE); assert.equal(label(), "Export again");
''')

    def test_the_replaced_files_can_be_opened_after_a_run(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
tap($("combine")); await settle();
assert.equal(label(), "Export 9 files, replace 3");
await begin(); await finish();
assert.ok(shown("btn-replaced")); assert.equal($("btn-replaced").textContent, "Open the replaced files");
assert.match($("result-sentence").textContent, /3 files from before are in _Export Reports\\Replaced .* now \(1 KB\)\./);
tap($("btn-replaced")); assert.match(last("open_path").kwargs.path, /_Export Reports[\\\/]Replaced [^\\\/]+$/);
assert.deepEqual((await serve("open_path")).result, {why: ""});
format("dwg"); await settle(); assert.ok(!shown("btn-replaced"), "folded");
''', query="before")

    def test_a_sheet_that_only_worked_as_raster_is_set_to_raster(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
await begin(); await finish();
assert.ok(!shown("raster-kept"), "while the result is there");
assert.equal(label(), "Export all 9 again", "the same export, with what was set here");
assert.equal(choices().raster.length, 1);
tap($("btn-names-again")); await flush();
assert.equal(words("raster-kept-words"), "1 sheet is set to raster, because it failed as vector: A-102.");
assert.equal($("btn-raster-back").textContent, "Set it back"); assert.ok(rasterBox("A-102").checked);
tap($("btn-raster-back")); await settle();
assert.ok(!shown("raster-kept")); assert.deepEqual(choices().raster, []); assert.ok(!rasterBox("A-102").checked);
''', query="fails")

    def test_raster_from_last_time_and_from_this_run_are_said_in_one_line(self):
        self.run_page(r'''
await control("remember", "A-000");
await open();
which("All sheets"); await settle();
await begin(); await finish();
tap($("btn-names-again")); await flush();
assert.equal(words("raster-kept-words"), "2 sheets are set to raster, from last time or because they failed as vector: A-000, A-102.");
assert.equal($("btn-raster-back").textContent, "Set them back");
tap(rasterBox("A-102")); await settle();
assert.equal(words("raster-kept-words"), "1 sheet is set to raster from last time: A-000.", "changed by hand, it isn't from this run");
''', query="fails")

    def test_the_raster_column_is_of_the_plan_only(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
tap($("combine")); await settle();
assert.ok(shown("head-raster"));
const boxesInList = () => $("rows").querySelectorAll(".se-col-raster").length;
assert.equal(boxesInList(), 10);
await begin();
assert.ok(!shown("head-raster")); assert.equal(boxesInList(), 0);
await finish();
assert.ok(!shown("head-raster")); assert.equal(boxesInList(), 0);
tap($("btn-names-again")); await flush();
assert.ok(shown("head-raster")); assert.equal(boxesInList(), 10);
// Raster that was chosen for all is no failure of anybody's.
tap($("raster-all")); await settle();
await begin(); await finish();
tap($("raster-all")); await settle();
assert.deepEqual(choices().raster, []); assert.ok(!shown("raster-kept"));
''')

    def test_choosing_what_is_not_done_is_not_offered_when_nothing_is_done(self):
        self.run_page(r'''
await control("trouble", "A-101", "pdf", "The printer driver reported an error.");
await open();
await begin(); await finish();
assert.equal(headline(), "Nothing was exported"); assert.ok(!shown("btn-choose"));
''')

    def test_a_long_sheet_is_named_once(self):
        self.run_page(r'''
await control("seconds", 4);
await open();
which("Permit Set"); await settle();
await begin(); await steps(1); await control("step", 2);
assert.equal($("now-words").textContent, "Revit has A-201 as PDF now.");
await wait(100000);
assert.match($("time-words").textContent, /^1:40 so far\. A-201 has taken 1:40 so far\. The others took about 0:04 each\.$/, "until the notice is there");
await wait(560000);
assert.equal($("time-words").textContent, "11:00 so far."); assert.equal($("far-time").textContent, "11:00 so far.");
assert.equal($("frozen-words").textContent, "A-201 as PDF has been at work for 11:00. The others took about 0:04 each.");
await finish();
''')

    def test_a_low_window_with_two_panes_leaves_a_row_that_can_be_seen(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
$("sheet").rect = {left: 0, top: 0, right: 800, bottom: 300, width: 800, height: 300};
$("top").offsetHeight = 200;
await begin();
rowOf("A-000").rect = {left: 10, top: 100, right: 700, bottom: 130, width: 690, height: 30};
await steps(1);
assert.equal(rowOf("A-000").scrolled, undefined, "nothing covers it there");
await finish();
''', before='window.matchMedia = query => ({matches: query === "(min-width: 761px) and (max-height: 500px)", addEventListener() {}});')

    def test_the_note_in_the_page_is_marked_while_the_short_line_says_it(self):
        self.run_page(r'''
const twice = () => $("foot").classList.contains("se-foot--twice");
await open();
assert.ok(twice());
await begin(); await steps(1);
assert.ok(!twice(), "while all goes its way, the page is the only place");
await hit(); assert.ok(twice());
await finish();
assert.ok(twice());
''')

    def test_a_locked_file_is_named_once_in_the_failures(self):
        self.run_page(r'''
await open();
await begin(); await finish();
assert.deepEqual(failures(), [["A-101 - Finish Plan - Level 1.pdf", "It is open in another program. Close it there, then export again."]]);
assert.equal(note(), ONE + " " + SAVE, "the file is still there"); assert.ok(!shown("btn-replaced"));
''', query="locked")

    def test_stop_says_so_at_once_counts_and_leaves_out_the_rest(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
await begin();
await steps(2);
await hit();
assert.equal(label(), "Stopping…"); assert.ok(locked(primary())); assert.equal(state(), "Stopping…");
assert.equal(note(), "Stopping. Revit finishes a file it has begun. Waiting for 0:00."); assert.equal($("short-note").textContent, note());
assert.equal(spoken[spoken.length - 1], "Stopping. Revit finishes a file it has begun.");
waiting("stop");
await wait(1000); await wait(61000);
assert.equal(note(), "Stopping. Revit finishes a file it has begun. Waiting for 1:02.");
await hit(); assert.equal(sent("stop").length, 1, "once");
await serve("stop");
await finish();
assert.equal(headline(), "Stopped");
assert.match($("result-sentence").textContent, /^\d files? exported, \d left out\.$/);
assert.equal(statesOf("ID-2")[0], "Left out"); assert.match(rowOf("ID-2").textContent, /Stopped before this file\./);
assert.equal(label(), "Export all 9 again");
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

    def test_the_time_that_is_left_is_told_by_the_clock(self):
        self.run_page(r'''
await control("seconds", 30);
await open();
which("All sheets"); await settle();
await begin();
await steps(1);
const time = () => $("time-words").textContent;
assert.equal(time(), "0:00 so far", "nothing until a sheet has all its files");
await wait(2000);
await steps(2);
assert.equal(time(), "0:02 so far. Less than a minute left.", "2 s for a file, and 8 to go");
await wait(18000);
assert.equal(time(), "0:20 so far. About 3 minutes left.", "20 s for a file, and 8 to go");
await wait(72000);
assert.equal(time(), "1:32 so far. About 12 minutes left.", "not yet three times as long as the others");
await wait(2000);
assert.equal(time(), "1:34 so far. A-001 has taken 1:32 so far. The others took about 0:30 each.");
await finish();
''')

    def test_a_sheet_with_both_formats_counts_when_both_are_there(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle(); format("both"); await settle();
await begin();
await steps(1); await wait(30000); await steps(2);
assert.equal($("time-words").textContent, "0:30 so far", "the PDF of the first sheet alone is not a sheet");
await steps(2);
assert.match($("time-words").textContent, /^0:30 so far\. About \d+ minutes left\.$/);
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
const notice = () => spoken.filter(w => w.startsWith("Revit may have frozen."));
assert.equal(note(), "Revit may have frozen."); assert.ok(problem());
assert.equal(notice().length, 1);
assert.equal(notice()[0].replace(/\s+/g, ""), ("Revit may have frozen. A-101 as PDF has been at work for 10:01. A large sheet can take this long, so wait if you can. "
  + "If you end Revit in Task Manager, the files that are done stay, but changes that aren't saved are lost. The next time you open Sheet Export, it says which sheet it was.").replace(/\s+/g, ""));
await wait(5000);
assert.equal(notice().length, 1, "once");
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

    def test_in_one_column_how_far_a_run_is_stays_in_the_foot(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
assert.ok(!shown("far"));
await begin(); await steps(1); await steps(2);
assert.ok(shown("far")); assert.equal($("far").getAttribute("aria-hidden"), "true", "the progress in the pane is the one that is read");
assert.equal($("far-words").textContent, "1 of 9 files"); assert.equal($("far-fill").style.width, "11%"); assert.equal($("far-time").textContent, $("time-words").textContent);
assert.ok(!shown("short-note"), "while all goes its way, how far it is says enough");
await hit(); assert.ok(shown("short-note"));
await finish();
assert.ok(!shown("far")); assert.ok(shown("short-note")); assert.ok(shown("goes-foot"));
''', before="narrow = true;")

    def test_after_a_run_that_is_not_complete_only_what_is_not_done_can_be_chosen(self):
        self.run_page(r'''
await control("trouble", "A-001", "pdf", "The printer driver reported an error.");
await open();
which("All sheets"); await settle();
await begin(); await finish();
assert.equal(label(), "Export all 9 again"); assert.equal(state(), "Exported, but not all of it");
assert.equal($("btn-choose").textContent, "Choose only the sheet that isn't done");
assert.ok(!shown("btn-dismiss"));
tap($("btn-choose")); await settle();
assert.deepEqual(picked(), ["A-001"]); assert.equal($("which-words").textContent, "My own choice");
assert.equal(headline(), "1 file is ready"); assert.equal(label(), "Export 1 file"); assert.ok(!rasterBox("A-001").disabled);
assert.equal(state(), "Last export: 8 of 9 files");
// The box stays, folded to what happened.
assert.ok(shown("result")); assert.match($("result-sentence").textContent, /^8 files exported, 1 failed\./); assert.equal(failures().length, 1);
for (const id of ["btn-choose", "btn-folder", "btn-combined", "btn-report", "btn-names-again"]) assert.ok(!shown(id), id);
assert.ok(shown("btn-dismiss"));
tap($("btn-dismiss")); await flush();
assert.ok(!shown("result")); assert.equal(state(), "Last export: 8 of 9 files"); assert.equal(document.activeElement, $("headline"));
''')

    def test_the_folded_result_stays_until_the_next_run_starts(self):
        self.run_page(r'''
for (const number of ["A-000", "A-001"]) await control("trouble", number, "pdf", "The printer driver reported an error.");
await open();
which("Permit Set"); await settle();
format("both"); await settle();
await begin(); await finish();
assert.equal($("btn-choose").textContent, "Choose only the sheet that isn't done");
tap($("btn-choose")); await settle();
assert.equal($("which-words").textContent, "Permit Set, without 3 sheets"); assert.deepEqual(choices().formats, ["pdf", "dwg"], "other choices stay");
assert.ok(shown("result"));
await begin(); await steps(1);
assert.ok(!shown("result")); assert.ok(shown("progress"));
await finish();
assert.ok(shown("result")); assert.ok(shown("btn-folder"));
''')

    def test_failures_that_are_the_same_are_listed_once(self):
        self.run_page(r'''
await control("trouble", "A-000", "pdf", "The driver can't write 'A-000 - Cover.pdf'.");
await control("trouble", "A-001", "pdf", "The driver can't write 'A-001 - General Notes.pdf'.");
await control("trouble", "A-10", "pdf", "Something else entirely.");
await open();
which("All sheets"); await settle();
await begin(); await finish();
assert.deepEqual(failures(), [["2 PDFs failed in the same way:", "The driver can't write 'A-000 - Cover.pdf'.", "Sheets A-000, A-001."],
  ["A-10 - Details.pdf", "Something else entirely."]]);
assert.equal($("btn-choose").textContent, "Choose only the 3 sheets that aren't done");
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

    def test_a_sheet_that_only_the_combined_pdf_has_says_so_and_is_no_link(self):
        self.run_page(r'''
await control("seconds", 3);
await open();
which("All sheets"); await settle();
tap($("combine")); await settle(); tap($("only-combined")); await settle();
await begin(); await finish();
assert.deepEqual(statesOf("A-101"), ["Done, 3 s, in the combined PDF"]);
assert.ok(!rowOf("A-101").querySelector(".se-open")); assert.equal(rowOf("A-101").querySelector(".se-file").textContent, "A-101 - Finish Plan - Level 1.pdf");
assert.ok(rowOf("Combined PDF").querySelector(".se-open"));
// Every file was heard of twice. It counts once, and nothing is read out for each.
assert.equal($("result-sentence").textContent, "The combined PDF has all 9 sheets.");
assert.equal(state(), "Exported"); assert.equal(label(), "Export again");
assert.ok(!spoken.some(w => /in the combined PDF|of 18/.test(w)), spoken.join(" | "));
assert.equal(spoken.filter(w => w.startsWith("Exported.")).length, 1);
''')

    def test_single_pdfs_in_a_folder_of_their_own_are_copied_and_then_opened_from_there(self):
        self.run_page(r'''
await control("trouble", "A-001", "pdf", "The printer driver reported an error.");
await open();
which("All sheets"); await settle();
tap($("combine")); await settle(); tap($("only-combined")); await settle();
await begin();
for (let i = 0; i < 40 && headline() !== "Copying the single PDFs"; i += 1) await steps(1);
assert.equal(headline(), "Copying the single PDFs"); assert.equal($("far-words").textContent, "Copying the single PDFs");
assert.equal($("now-words").textContent, "Putting them into a folder of their own.");
assert.equal($("progress-bar").getAttribute("aria-valuetext"), "9 of 9 files");
await finish();
assert.ok(statesOf("A-000")[0].startsWith("Done") && !/combined/.test(statesOf("A-000")[0]));
tap(rowOf("A-000").querySelector(".se-open"));
assert.match(last("open_path").kwargs.path, /Single PDFs [^\\\/]+[\\\/]A-000 - Cover\.pdf$/);
assert.deepEqual((await serve("open_path")).result, {why: ""});
assert.deepEqual(failures().length, 1);
''')

    def test_a_change_goes_back_to_the_plan_and_export_again_only_when_nothing_changed(self):
        self.run_page(r'''
await open();
await begin(); await finish();
assert.equal(label(), "Export again"); assert.ok(shown("result"));
comeBack(); await settle();
assert.ok(shown("result")); assert.equal(label(), "Export again");
assert.ok(!shown("btn-choose"));
format("dwg"); await settle();
assert.ok(shown("result")); assert.ok(!shown("btn-folder")); assert.equal(label(), "Export 1 file"); assert.equal(headline(), "1 file is ready");
format("pdf"); await settle();
assert.equal(label(), "Export again");
format("dwg"); await settle();
await begin(); await finish();
assert.ok(shown("result"));
tap($("btn-names-again")); await flush();
assert.ok(shown("result")); assert.ok(shown("btn-dismiss")); assert.ok(nameButtons("A-101").length); assert.equal(document.activeElement, $("headline"));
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

    def test_closing_during_a_run_stops_it_at_once_and_the_window_stays(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
await begin(); await steps(1);
assert.match(note(), /Close stops the export first\./);
tap($("btn-close"));
const closing = "Stopping. Revit finishes a file it has begun. Then close the window again.";
assert.equal(note(), closing + " Waiting for 0:00."); assert.equal(label(), "Stopping…"); assert.equal(spoken[spoken.length - 1], closing);
waiting("stop"); nothingWaits("close_window");
await wait(303000); assert.equal(note(), closing + " Waiting for 5:03.");
tap($("btn-close")); assert.equal(sent("stop").length, 1); nothingWaits("close_window");
await serve("stop"); await finish();
assert.equal(headline(), "Stopped");
tap($("btn-close")); assert.equal(unanswered("close_window").length, 1);
''')

    def test_the_close_box_during_a_run_does_the_same(self):
        self.run_page(r'''
await open();
await begin(); await steps(1);
windowEvent("bimxbert:close-request", {cancelable: true});
waiting("stop"); assert.match(note(), /Then close the window again\./);
await serve("stop"); await finish();
assert.equal(headline(), "Stopped");
''')

    def test_a_stop_that_python_tells_of_says_to_close_again(self):
        self.run_page(r'''
await open();
await begin(); await steps(1);
await deliver([{event: "export_stopping", data: {}}]);
assert.equal(note(), "Stopping. Revit finishes a file it has begun. Then close the window again. Waiting for 0:00.");
assert.equal(spoken[spoken.length - 1], "Stopping. Revit finishes a file it has begun. Then close the window again.");
await finish();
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
assert.match($("time-words").textContent, /^1:15 so far\. About 3 minutes left\.$/);
await hit(); waiting("stop");
await deliver([{event: "export_finished", data: {status: "stopped", title: "Stopped", sentence: "3 files exported, 6 left out.", ok: 3, failed: 0, skipped: 6, others: 0, combined: null, singles: null, replaced: null, folder: "D:\\out", reports: ["D:\\out\\r.txt"], seconds: 80}}]);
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
assert.equal(spoken.length, 1); assert.match(spoken[0], /^1 file is ready\. Revit froze or closed while it exported A-201 as PDF \(vector\).*The sheet is set to raster now\./);
which("All sheets"); await settle();
assert.equal(choices().raster.length, 1);
assert.ok(!shown("raster-kept"), "said by the notice of the frozen Revit");
assert.ok(rasterBox("A-201").checked);
assert.match(notesOf("A-201")[0], /^Froze Revit before, as PDF \(vector\) on .* Raster leaves out the step that froze\.$/);
tap($("unfinished").querySelectorAll("button").find(b => b.textContent === "Dismiss")); await flush();
assert.ok(!shown("unfinished")); assert.equal(document.activeElement, $("headline"));
''', query="froze")


@unittest.skipUnless(NODE, "Node required")
class KeyboardTests(NodeCase):
    def test_a_problem_that_is_out_of_sight_has_a_way_to_it_in_each_foot(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
typeIn($("template"), "{sheet:Current Revision}"); await settle();
assert.ok(!shown("btn-goto") && !shown("btn-goto-short"), "not while it can be seen");
rowOf("A-000").rect = {left: 10, top: 900, right: 110, bottom: 930, width: 100, height: 30};
$("sheet").rect = {left: 0, top: 0, right: 800, bottom: 600, width: 800, height: 600};
windowEvent("scroll");
assert.equal(words("btn-goto"), "Show the first one"); assert.equal(words("btn-goto-short"), "Show the first one");
tap($("btn-goto-short"));
assert.equal(rowOf("A-000").scrolled.block, "nearest");
assert.equal(document.activeElement, nameButtons("A-000")[0]);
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
assert.equal(note(), SAVE);
escape(); escape(); assert.equal(sent("close_window").length, 1);
'''.replace("press_ = 0;\n", ""))

    def test_close_asks_twice_when_names_were_typed(self):
        self.run_page(r'''
await open();
await typeName("A-101", "Kept");
const asks = "Close again to close. The names you typed will be gone.";
tap($("btn-close")); await flush();
nothingWaits("close_window"); assert.equal(note(), asks); assert.equal(spoken[spoken.length - 1], asks);
windowEvent("blur"); windowEvent("focus"); await settle();
assert.equal(note(), asks, "the close box can take the keyboard from the page before it asks");
windowEvent("bimxbert:close-request", {cancelable: true}); assert.equal(sent("close_window").length, 1);
// From the keyboard, too.
tap($("headline")); await flush();
tabTo($("btn-close")); press("Enter"); await flush();
assert.equal(sent("close_window").length, 1); assert.equal(note(), asks);
press("Enter"); assert.equal(sent("close_window").length, 2);
''')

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
assert.ok(shown("short-note")); assert.equal($("short-note").textContent, note()); assert.ok(!shown("far"), "nothing that stands still");
assert.equal(document.activeElement, $("btn-close"));
await control("step", 0);
assert.equal(note(), "The page stopped working. The export goes on. Close stops it after the file that Revit has now.", "events change nothing");
''', errors=True)

    def test_how_to_type_a_name_is_said_once_of_the_table(self):
        self.run_page(r'''
await open();
which("All sheets"); await settle();
tap($("combine")); await settle();
assert.equal($("table").getAttribute("aria-describedby"), "table-hint");
assert.equal($("table-hint").textContent, "Press to type another name."); assert.ok($("table-hint").hidden, "not read on its own");
assert.ok($("rows").querySelectorAll("button").every(b => !/Press to/.test(b.getAttribute("aria-label"))));
assert.equal($("sheet-list").getAttribute("aria-label"), "Sheets");
await begin();
assert.equal($("table").getAttribute("aria-describedby"), null, "there is no name to type over");
await finish();
assert.equal($("table").getAttribute("aria-describedby"), null);
tap($("btn-names-again")); await flush();
assert.equal($("table").getAttribute("aria-describedby"), "table-hint");
''')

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
assert.equal(nameButtons("A-101")[0].getAttribute("aria-label"), "PDF file of sheet A-101: A-101.pdf");
''')

    def test_show_what_to_do_goes_to_the_notice_of_a_frozen_revit(self):
        self.run_page(r'''
await open();
await begin(); await steps(1);
$("sheet").rect = {left: 0, top: 0, right: 800, bottom: 600, width: 800, height: 600};
$("frozen").rect = {left: 10, top: 900, right: 700, bottom: 1100, width: 690, height: 200};
await wait(601000);
assert.equal(words("btn-goto"), "Show what to do");
tap($("btn-goto"));
assert.equal(document.activeElement, $("frozen")); assert.equal($("frozen").getAttribute("tabindex"), "-1");
assert.equal($("frozen").scrolled.block, "nearest");
await finish();
assert.equal(document.activeElement, $("headline"), "the notice has gone");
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
