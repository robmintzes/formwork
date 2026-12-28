"""Copy Scope Boxes' page: the generated HTML and script over a stand-in document, talking to the web kit's own bridge. The page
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
import unittest

from formwork_engine.adapters.copy_scope_boxes import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from formwork_engine.tokens import contrast_ratio
from tests.support import revit_links
from tests.support.copy_scope_boxes import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "tool.js")
NODE = shutil.which("node")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- what somebody does in Revit meanwhile
def _links(host):
    return [each for each in host.doc.all() if isinstance(each, revit_links.RevitLinkInstance)]


def _link(host, title):
    return next(link for link in _links(host) if link.kind._name == title)


def _box(host, title, name):
    return next(box for box in _link(host, title).source.all() if isinstance(box, revit_links.ScopeBox) and box.Name == name)


def _changed(host):
    host.window.project = None          # as Revit's DocumentChanged does


def rename(host, title, old, new):
    _box(host, title, old)._name = new
    _changed(host)


def add_box(host, title, name):
    revit_links.ScopeBox(_link(host, title).source, name, (0, 0, 0))
    _changed(host)


def resize(host, title, name, *size):
    _box(host, title, name).size = size
    _changed(host)


def move_link(host, title, x):
    _link(host, title).place = revit_links.Place(x)
    _changed(host)


def rename_workset(host, key, name):
    [workset] = [workset for workset in host.doc.worksets if workset.Id.IntegerValue == key]
    workset.Name = name
    _changed(host)


def unload(host, title):
    _link(host, title).source = None
    _changed(host)


def none_loaded(host):
    for link in _links(host):
        link.source = None
    _changed(host)


def no_boxes(host):
    for link in _links(host):
        if link.source is None:
            continue
        for key, element in list(link.source.elements.items()):
            if isinstance(element, revit_links.ScopeBox):
                del link.source.elements[key]
    _changed(host)


class _Unreadable(revit_links.Place):
    def OfPoint(self, point):
        raise revit_links.Refusal("Not now.")


def unreadable(host, title):
    _link(host, title).place = _Unreadable()
    _changed(host)


def refuse(host, *names):
    host.doc.refuses_copies = names


def lock_worksets(host, reason):
    host.doc.refuses_worksets = reason


def remember(host, name):
    sys.modules["boxes_script"].remembered.write("copy-scope-boxes", {"workset": name})


def take_workset(host, key, owner):
    [workset] = [workset for workset in host.doc.worksets if workset.Id.IntegerValue == key]
    workset.Owner = owner


def half_undone(host):
    """Revit neither keeps the step nor confirms that it took it back."""
    db = sys.modules["boxes_script"].writer.DB

    class HalfUndone(db.TransactionGroup):          # the stand-in's own class is shared, so it isn't changed
        def Assimilate(self):
            return "RolledBack"

        def RollBack(self):
            return "Pending"

    db.TransactionGroup = HalfUndone


def away(host, yes):
    revit = sys.modules["boxes_script"].revit
    if yes:
        host.was = revit.doc
        revit.doc = None
    else:
        revit.doc = host.was


CONTROLS = {function.__name__: function for function in
            (rename, add_box, resize, move_link, rename_workset, unload, none_loaded, no_boxes, unreadable, refuse, lock_worksets, take_workset, remember, half_undone, away)}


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
  el.indeterminate = false;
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

const spoken = [];
const announce = window[NS + "ui"].announce;
window[NS + "ui"].announce = words => { spoken.push(words); announce(words); };
const reported = () => sent("client_error").map(m => m.kwargs.message);

const run = () => $("btn-apply"), label = () => $("apply-label").textContent, note = () => $("action-note").textContent;
const state = () => $("tool-state").textContent;
const locked = el => el.getAttribute("aria-disabled") === "true";
const problem = () => $("foot").classList.contains("problem");
const shown = id => !$(id).hidden;
const asked = () => clone(last("preview").kwargs);

const groups = () => $("link-list").children.filter(g => !g.hidden);
const group = name => $("link-list").children.find(g => g.querySelector(".cs-link__name").textContent === name);
const boxesOf = name => group(name).querySelector(".cs-boxes");
const boxNames = name => boxesOf(name).children.filter(li => !li.hidden).map(li => li.querySelector(".cs-box__name").textContent);
const box = (link, name) => boxesOf(link).children.find(li => li.querySelector(".cs-box__name").textContent === name).querySelector("input");
const all = name => group(name).querySelector(".cs-link__all").querySelector("input");
const allWords = name => group(name).querySelector(".cs-link__all").textContent;
const fold = name => group(name).querySelector(".cs-fold");
const rows = () => $("copy-rows").children;
const field = row => row.querySelector(".cs-name");
const names = () => rows().map(row => field(row).value);
const froms = () => rows().map(row => row.querySelector(".cs-from").textContent);
const links = () => rows().map(row => row.querySelector(".cs-of-link").textContent);
const problemIn = row => { const p = row.querySelector(".cs-problem"); return p.hidden ? "" : p.textContent; };
const refusedIn = row => { const p = row.querySelector(".cs-refused"); return p.hidden ? "" : p.textContent; };
const dialog = () => document.querySelector(".ws-dialog");
const dialogButtons = () => dialog().querySelectorAll("button");
const ST = "Harbor Library - Structure";
// Motion off, so that nothing is on its way while the test looks.
const open = async () => { window.ToolMotion.toggle(); await flush(); await serve("init_data"); await serve(); };
const pick = async (...what) => { for (const [link, name] of what) await act(box(link, name)); };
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
            with tempfile.TemporaryDirectory(prefix="cs-page-") as folder:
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
                     "ws-actions", "ws-search", "ws-preview", "/bridge.js", "/tool-ui.js", "/motion.js", "/workspace.css",
                     "<table", 'scope="col"'):
            self.assertIn(part, page)
        for step in re.findall(r'<span class="ws-step__index"[^>]*>', page):
            self.assertIn('aria-hidden="true"', step)

    def test_nothing_is_built_from_markup_or_asked_with_a_native_box(self):
        self.assertNotRegex(rendered()["tool.js"], r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\b(confirm|alert|prompt)\(")

    def test_text_is_never_under_12px_and_colors_come_from_tokens(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            with self.subTest(profile=name):
                self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
                for size in re.findall(r"font(?:-size)?:[^;{}]*?\b(\d+(?:\.\d+)?)px", css):
                    self.assertGreaterEqual(float(size), 12, size)
                self.assertIn("forced-colors", css)
                for selector in re.findall(r"^\.([\w-]+)", css, flags=re.M):
                    self.assertRegex(selector, r"^(cs|ws)(-|$)")
            sizes = re.findall(r"--%s-font-size-[\w-]+: (\d+(?:\.\d+)?)px" % name, assets(name)["tool.css"])
            self.assertGreaterEqual(min(map(float, sizes)), 12)

    def test_the_tones_of_the_marks_show_on_the_card(self):
        for name in PROFILES:
            tokens = profile(name).tokens
            for tone in ("color.status.danger.fg", "color.status.warning.fg"):
                with self.subTest(profile=name, tone=tone):
                    self.assertGreaterEqual(contrast_ratio(tokens.color(tone), tokens.color("color.surface.card")), 3)

    def test_a_narrow_window_scrolls_the_table_and_the_rail_keeps_its_room(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            narrow = css[css.index("@media (max-width: 760px) {"):css.index("@media (max-width: 560px)")]
            with self.subTest(profile=name):
                self.assertRegex(narrow, r"\.cs-table-wrap \{[^}]*max-height: 60vh;[^}]*\}")
                self.assertNotRegex(narrow, r"\.cs-table-wrap \{[^}]*overflow: visible")
                self.assertRegex(css, r"\.cs-result \{ max-height: min\(216px, 40vh\);[^}]*overflow: auto;")
                self.assertRegex(css, r"\.cs-links \{[^}]*min-height: 120px;")

    @unittest.skipUnless(NODE, "Node required")
    def test_the_script_parses_for_both_profiles(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                result = subprocess.run([NODE, "--check", "-"], input=rendered(name)["tool.js"], capture_output=True, text=True,
                                        encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(NODE, "Node required")
class FirstScreenTests(NodeCase):
    def test_a_project_with_links(self):
        self.run_page(r'''
assert.ok(locked(run())); assert.equal(note(), "Reading the links…"); assert.ok($("main-body").inert);
assert.equal(state(), "Reading the links…");
await flush();
assert.deepEqual(last("init_data").kwargs, {});
await serve("init_data");
assert.deepEqual(asked(), {chosen: [], prefix: "", suffix: "", workset: {id: 2}});
await serve();
assert.ok(!$("main-body").inert);
assert.deepEqual(groups().map(g => g.querySelector(".cs-link__name").textContent),
  [ST, "Site", "Tower (North)", "Tower (South)"]);
assert.equal(group(ST).querySelector(".cs-link__count").textContent, "5 scope boxes");
assert.equal(group("Site").querySelector(".cs-link__count").textContent, "No scope boxes");
assert.equal(fold(ST).getAttribute("aria-expanded"), "true", "a small project starts open");
assert.deepEqual(boxNames(ST), ["Level 1", "Level 2", "Level 3", "Level 10", "Möbellager"]);
const first = boxesOf(ST).children[0].textContent;
assert.match(first, /Level 1/); assert.match(first, /110' - 0"|110'-0"/); assert.match(first, /Shared Levels and Grids/);
assert.match(first, /Name taken in this project/);
assert.match(first, /on Shared Levels and Grids in the link/);
assert.doesNotMatch(boxesOf(ST).children[1].textContent, /Name taken/);
assert.match($("link-notes").textContent, /^Not loaded: Landscape\.rvt\. Load it in Manage Links, then press Read again\.$/);
assert.equal($("pick-count").textContent, "0 chosen · 11 in 3 links");
assert.ok(shown("step-workset"));
assert.equal($("workset").value, "2");
assert.deepEqual($("workset").children.map(o => o.textContent),
  ["Architecture", "Interiors", "Links (closed)", "Shared Levels and Grids", "New workset…"]);
assert.ok(!shown("workset-new"));
assert.ok(!shown("table-wrap")); assert.ok(shown("copies-empty"));
assert.equal(note(), "Check the scope boxes you want to copy.");
assert.ok(locked(run()) && !problem()); assert.equal(label(), "Copy scope boxes"); assert.ok(!shown("btn-goto"));
assert.equal(state(), "Nothing chosen");
assert.ok(locked($("btn-clear")));
assert.equal(spoken.filter(w => w.startsWith("Ready.")).length, 1);
''')

    def test_without_worksets(self):
        self.run_page(r'''
await flush(); await serve("init_data");
assert.equal(asked().workset, null);
await serve();
assert.ok(!shown("step-workset"));
await pick([ST, "Level 2"]);
assert.equal(note(), "Copies 1 scope box into this project. One Undo takes it all back.");
''', "alone")

    def test_a_project_without_links(self):
        self.run_page(r'''
await open();
assert.ok(shown("boxes-empty"));
assert.match($("boxes-empty").textContent, /This project has no linked models\./);
assert.match($("boxes-empty").textContent, /Link a model in Revit, then press Read again\./);
assert.ok(!shown("search-row")); assert.ok(!shown("step-workset")); assert.ok(!shown("affixes"));
assert.ok(!locked($("btn-read")));
assert.equal(note(), "This project has no linked models. Link a model in Revit, then press Read again.");
assert.ok(locked(run())); assert.equal(state(), "Nothing to copy");
tap(run()); nothingWaits("apply");
''', "nothing")

    def test_links_without_scope_boxes_and_none_loaded(self):
        self.run_page(r'''
await open();
await control("no_boxes"); tap($("btn-read")); await serve("init_data"); await serve();
assert.match($("boxes-empty").textContent, /The linked models have no scope boxes\./);
assert.match(note(), /^The linked models have no scope boxes\./);
await control("none_loaded"); tap($("btn-read")); await serve("init_data"); await serve();
assert.match($("boxes-empty").textContent, /No linked model is loaded\./);
assert.match($("link-notes").textContent, /Load them in Manage Links, then press Read again\./);
assert.equal(groups().length, 0);
''')

    def test_a_link_that_cannot_be_read_is_named_under_the_list(self):
        self.run_page(r'''
await control("unreadable", ST);
await open();
assert.ok(!group(ST));
assert.match($("link-notes").textContent, /Harbor Library - Structure: Revit could not read it \(Not now\)\. Reload it in Manage Links, then press Read again\./);
''')

    def test_three_hundred_boxes_start_folded(self):
        self.run_page(r'''
await open();
assert.equal(groups().length, 12);
assert.equal(fold("Building 01").getAttribute("aria-expanded"), "false");
assert.ok(boxesOf("Building 01").hidden);
assert.equal($("pick-count").textContent, "0 chosen · 300 in 12 links");
tap(fold("Building 01"));
assert.equal(fold("Building 01").getAttribute("aria-expanded"), "true"); assert.ok(!boxesOf("Building 01").hidden);
tap(all("Building 02")); await serve();
assert.equal(rows().length, 25); assert.equal(label(), "Copy 25 scope boxes");
assert.equal(group("Building 02").querySelector(".cs-link__count").textContent, "25 scope boxes · 25 chosen");
''', "campus")

    def test_the_workset_used_last_that_is_gone_is_only_a_first_idea_for_a_new_one(self):
        self.run_page(r'''
await control("remember", "Grids");
await open();
assert.notEqual($("workset").value, "new"); assert.ok(!shown("workset-new"), "nobody asked this project for a new workset");
choose($("workset"), "new");
assert.ok(shown("workset-new")); assert.equal($("workset-name").value, "Grids");
assert.deepEqual(asked().workset, {new: "Grids"}); await serve();
await pick([ST, "Level 2"]);
assert.equal(note(), "Makes the workset Grids and copies 1 scope box to it. One Undo takes it all back.");
''')


@unittest.skipUnless(NODE, "Node required")
class ChoosingTests(NodeCase):
    def test_checking_adds_a_row_at_once_and_unchecking_takes_it_out(self):
        self.run_page(r'''
await open();
tap(box(ST, "Level 2"));
assert.equal(asked().chosen.length, 1, "a click is sent at once");
assert.equal(asked().chosen[0].name, null);
assert.deepEqual(names(), ["Level 2"]); assert.deepEqual(froms(), ["Level 2"]); assert.deepEqual(links(), [ST]);
assert.ok(locked(run()), "until the answer is on screen");
await serve();
assert.ok(!locked(run())); assert.equal(label(), "Copy 1 scope box");
assert.equal(note(), "Copies 1 scope box to the workset Shared Levels and Grids. One Undo takes it all back.");
assert.equal(state(), "Nothing copied yet");
assert.ok(shown("table-wrap")); assert.ok(!shown("copies-empty"));
assert.equal($("copy-count").textContent, "1 copy");
assert.equal(field(rows()[0]).getAttribute("aria-label"), "Name of the copy of Level 2 from " + ST);
await pick(["Tower (North)", "Podium"]);
assert.deepEqual(asked().chosen.map(c => c.key), model.rows.map(r => r.key), "in the order of the table");
assert.equal($("pick-count").textContent, "2 chosen · 11 in 3 links");
await pick([ST, "Level 2"]);
assert.deepEqual(names(), ["Podium"]);
''')

    def test_a_link_checkbox_takes_all_of_it_and_shows_a_mixed_state(self):
        self.run_page(r'''
await open();
assert.equal(allWords(ST), "Check all");
assert.equal(all(ST).getAttribute("aria-label"), "Check all in " + ST);
await pick([ST, "Level 2"]);
assert.equal(all(ST).indeterminate, true); assert.equal(all(ST).checked, false);
await act(all(ST));
assert.equal(rows().length, 5); assert.equal(all(ST).indeterminate, false); assert.equal(all(ST).checked, true);
assert.deepEqual(boxesOf(ST).querySelectorAll("input").map(i => i.checked), [true, true, true, true, true]);
await act(all(ST));
assert.equal(rows().length, 0); assert.equal(all(ST).checked, false);
assert.ok(!group("Site").querySelector(".cs-link__all"), "nothing to take");
''')

    def test_searching_narrows_says_how_many_once_and_selects_what_was_found(self):
        self.run_page(r'''
await open();
type($("box-search"), "pod");
assert.deepEqual(groups().map(g => g.querySelector(".cs-link__name").textContent), ["Tower (North)", "Tower (South)"]);
assert.deepEqual(boxNames("Tower (North)"), ["Podium"]);
assert.equal(allWords("Tower (North)"), "Check 1 found");
assert.equal(all("Tower (North)").getAttribute("aria-label"), "Check 1 found in Tower (North)");
assert.equal($("pick-count").textContent, "0 chosen · 2 found");
await wait(200);
type($("box-search"), "podi");
await wait(500);
assert.equal(spoken.filter(w => w === "2 found").length, 1);
type($("box-search"), "podiu"); await wait(500);
assert.equal(spoken.filter(w => w === "2 found").length, 1, "not said again");
await act(all("Tower (North)"));
assert.deepEqual(froms(), ["Podium"]);
type($("box-search"), "");
assert.equal(all("Tower (North)").indeterminate, true, "one of three");
assert.equal(groups().length, 4);
type($("box-search"), "structure");
assert.equal(boxNames(ST).length, 5, "the link's name finds its boxes");
type($("box-search"), "shared grids 3");
assert.deepEqual(boxNames(ST), ["Level 3"], "every word, in name or workset");
type($("box-search"), "zebra"); assert.ok(shown("no-found")); assert.equal(groups().length, 0);
''')

    def test_searching_opens_what_it_finds_and_folding_still_works(self):
        self.run_page(r'''
await open();
type($("box-search"), "level 25");
assert.equal(groups().length, 12); assert.ok(!boxesOf("Building 07").hidden);
tap(fold("Building 07")); assert.ok(boxesOf("Building 07").hidden);
type($("box-search"), "");
assert.ok(boxesOf("Building 01").hidden, "as before the search");
''', "campus")

    def test_uncheck_all_and_the_remove_button(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"], [ST, "Level 3"], [ST, "Level 10"]);
const remove = row => row.querySelector(".cs-remove");
assert.equal(remove(rows()[0]).getAttribute("aria-label"), "Remove the copy of Level 2 from " + ST);
tap(remove(rows()[1])); await serve();
assert.deepEqual(froms(), ["Level 2", "Level 10"]);
assert.equal(document.activeElement, remove(rows()[1]), "focus goes to the next row");
assert.equal(box(ST, "Level 3").checked, false);
tap(remove(rows()[1])); await serve();
assert.equal(document.activeElement, remove(rows()[0]));
tap(remove(rows()[0])); await serve();
assert.equal(document.activeElement, $("box-search"), "the list is empty, so to the search");
await pick([ST, "Level 2"], [ST, "Level 3"]);
tap($("btn-clear")); await serve();
assert.equal(rows().length, 0); assert.ok(!box(ST, "Level 2").checked); assert.ok(locked($("btn-clear")));
''')

    def test_each_check_says_the_count_and_a_new_problem_but_not_the_whole_foot(self):
        self.run_page(r'''
await open();
const from = spoken.length;
await pick([ST, "Level 2"], [ST, "Level 3"]);
await wait(500);
await act(all(ST)); await wait(500);
tap(rows()[0].querySelector(".cs-remove")); await serve(); await wait(500);
assert.deepEqual(spoken.slice(from), ["1 chosen", "2 chosen", "5 chosen", "1 copy needs another name.", "4 chosen"]);
''')

    def test_a_typed_name_comes_back_with_its_box(self):
        self.run_page(r'''
await open();
assert.equal($("btn-clear").textContent, "Uncheck all");
await pick([ST, "Level 2"], [ST, "Level 3"]);
type(field(rows()[0]), "Roof"); await wait(250); await serve();
tap($("btn-clear")); await serve();
assert.ok(!dialog(), "nothing is lost, so nothing is asked");
assert.equal(rows().length, 0); assert.ok(!box(ST, "Level 2").checked);
await pick([ST, "Level 2"], [ST, "Level 3"]);
assert.deepEqual(names(), ["Roof", "Level 3"]);
tap(run()); await serve("apply"); await serve("init_data"); await serve();
await pick([ST, "Level 2"]);
assert.deepEqual(names(), ["Level 2"], "after its copy it starts afresh");
''')

    def test_a_search_checks_everything_it_found_in_all_links(self):
        self.run_page(r'''
await open();
const found = () => $("btn-found");
assert.ok(found().hidden);
type($("box-search"), "pod");
assert.ok(!found().hidden); assert.equal(found().textContent, "Check 2 found");
moveFocus(found()); await act(found());
assert.deepEqual(links(), ["Tower (North)", "Tower (South)"]);
assert.ok(found().hidden, "all of them are checked");
assert.equal(document.activeElement, $("box-search"), "not left on a button that is gone");
assert.deepEqual(spoken.slice(-2), ["2 chosen", "2 copies need another name."]);
type($("box-search"), "zebra"); assert.ok(found().hidden);
await wait(500);
assert.equal(spoken[spoken.length - 1], $("no-found").textContent);
type($("box-search"), ""); assert.ok(found().hidden);
''')

    def test_the_lists_have_names(self):
        self.run_page(r'''
await open();
assert.equal(boxesOf("Tower (North)").getAttribute("aria-label"), "Scope boxes in Tower (North)");
assert.equal($("box-search").getAttribute("placeholder"), "Search name, link or workset");
assert.match($("preview-pane").textContent, /Each copy lands where its link shows the original\./);
''')

    def test_read_again_keeps_what_is_still_there(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"], [ST, "Level 3"], ["Tower (North)", "Podium"]);
type(field(rows()[0]), "Mine"); type($("prefix"), "A "); await wait(250); await serve();
await control("unload", "Tower");
await control("add_box", ST, "Level 4");
tap($("btn-read"));
assert.ok(locked($("btn-read")) && locked(run()));
assert.equal(note(), "Reading the links again…");
await serve("init_data");
assert.deepEqual(asked().chosen.map(c => c.name), ["Mine", null]); assert.equal(asked().prefix, "A ");
await serve();
assert.deepEqual(names(), ["Mine", "A Level 3"]);
assert.ok(box(ST, "Level 3").checked); assert.ok(box(ST, "Level 4"));
assert.equal($("preview-problem").textContent, "Podium is no longer in the links.");
assert.ok(spoken.includes("Podium is no longer in the links."));
''')


@unittest.skipUnless(NODE, "Node required")
class NamingTests(NodeCase):
    def test_typing_waits_and_locks_the_button_from_the_first_keystroke(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"], [ST, "Level 3"]);
const before = sent("preview").length;
type($("prefix"), "T");
assert.ok(locked(run()));
await wait(200); type($("prefix"), "T - "); await wait(200);
assert.equal(sent("preview").length, before, "not while typing");
assert.deepEqual(names(), ["T - Level 2", "T - Level 3"]);
await wait(50);
assert.equal(sent("preview").length, before + 1); assert.equal(asked().prefix, "T - ");
assert.ok(locked(run()));
await serve();
assert.ok(!locked(run()));
type($("suffix"), " x"); await wait(250); assert.equal(asked().suffix, " x"); await serve();
assert.deepEqual(names(), ["T - Level 2 x", "T - Level 3 x"]);
''')

    def test_a_typed_name_is_its_own_and_can_follow_again(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"], [ST, "Level 3"]);
const own = () => rows()[0].querySelector(".cs-own");
assert.ok(own().hidden);
type(field(rows()[0]), "Roof");
assert.ok(!own().hidden); assert.match(own().textContent, /Your own name/);
await wait(250);
assert.equal(asked().chosen[0].name, "Roof"); await serve();
assert.match(field(rows()[0]).getAttribute("aria-describedby"), new RegExp(own().id));
type($("prefix"), "A "); await wait(250); await serve();
assert.deepEqual(names(), ["Roof", "A Level 3"]);
const again = own().querySelector("button");
assert.equal(again.textContent, "Use the prefix and suffix");
assert.equal(again.getAttribute("aria-label"), "Use the prefix and suffix: the copy of Level 2 from " + ST);
tap(again);
assert.equal(asked().chosen[0].name, null); await serve();
assert.deepEqual(names(), ["A Level 2", "A Level 3"]);
assert.ok(own().hidden); assert.equal(document.activeElement, field(rows()[0]));
''')

    def test_a_problem_is_marked_in_its_row_and_the_foot_goes_to_it(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"], [ST, "Level 1"], ["Tower (North)", "Podium"]);
assert.deepEqual(froms(), ["Level 1", "Level 2", "Podium"], "the order of the list, not of the checks");
assert.equal(problemIn(rows()[0]), "This project has a scope box with this name. If it is the same one, press Remove.");
assert.equal(field(rows()[0]).getAttribute("aria-invalid"), "true");
const described = field(rows()[0]).getAttribute("aria-describedby").split(" ");
assert.ok(described.includes(rows()[0].querySelector(".cs-problem").id));
assert.ok(!field(rows()[1]).getAttribute("aria-invalid"));
assert.ok(locked(run()) && problem()); assert.equal(label(), "Copy 3 scope boxes");
assert.equal(note(), "1 copy needs another name.");
assert.ok(shown("btn-goto"));
assert.equal(state(), "Needs a change");
tap($("btn-goto")); assert.equal(document.activeElement, field(rows()[0])); assert.ok(field(rows()[0]).scrolled);
tap(run()); nothingWaits("apply"); assert.equal(spoken[spoken.length - 1], note());
await pick(["Tower (South)", "Podium"]);
assert.equal(note(), "3 copies need another name.");
type(field(rows()[0]), "a:b"); await wait(250); await serve();
assert.match(problemIn(rows()[0]), /^Revit names can't have any of these/);
type(field(rows()[0]), "Ground"); await wait(250); await serve();
assert.equal(problemIn(rows()[0]), ""); assert.ok(!field(rows()[0]).getAttribute("aria-invalid"));
assert.equal(note(), "2 copies need another name.");
type($("suffix"), " (new)"); await wait(250); await serve();
assert.equal(note(), "2 copies need another name.", "two podiums still");
''')

    def test_a_row_being_typed_in_is_not_redrawn_under_the_cursor(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
type(field(rows()[0]), "Roo"); await wait(250);
const slow = waiting("preview");
type(field(rows()[0]), "Roof ");
const input = field(rows()[0]);
await answer(slow, (await python(slow)).result);
assert.equal(field(rows()[0]), input, "the same field"); assert.equal(input.value, "Roof ");
assert.equal(document.activeElement, input);
assert.ok(locked(run()), "the answer was for an older name");
await wait(250); await serve();
assert.equal(input.value, "Roof ", "Python trims it, the field keeps what was typed");
assert.ok(!locked(run()));
''')

    def test_a_late_answer_is_not_shown(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
tap(box(ST, "Level 3"));
const old = waiting("preview"); old.answered = true;
tap(box(ST, "Level 1"));
const reply = await python(old);
await answer(old, reply.result);
assert.ok(locked(run())); assert.ok(!problem(), "nothing from the old answer");
await serve();
assert.equal(note(), "1 copy needs another name.");
''')

    def test_the_table_is_one_tab_stop_for_each_column_and_up_and_down_move_in_it(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 10"], [ST, "Level 3"], [ST, "Level 2"]);
assert.deepEqual(froms(), ["Level 2", "Level 3", "Level 10"]);
const remove = row => row.querySelector(".cs-remove"), again = row => row.querySelector(".cs-own").querySelector("button");
const stops = () => rows().map(row => [field(row), again(row), remove(row)].map(c => c.getAttribute("tabindex")).join(""));
assert.deepEqual(stops(), ["000", "-1-1-1", "-1-1-1"]);
assert.match(field(rows()[0]).getAttribute("aria-describedby"), /table-keys/);
assert.doesNotMatch(field(rows()[1]).getAttribute("aria-describedby") || "", /table-keys/);
assert.equal($("table-keys").textContent, "Tab leaves the table. Enter, Up and Down go from row to row.");
assert.ok(shown("table-keys"));
moveFocus(field(rows()[0])); key(field(rows()[0]), "Enter"); assert.equal(document.activeElement, field(rows()[1]), "Enter, too"); nothingWaits("apply");
moveFocus(field(rows()[0]));
assert.ok(key(field(rows()[0]), "ArrowDown").defaultPrevented);
assert.equal(document.activeElement, field(rows()[1])); assert.deepEqual(stops(), ["-1-1-1", "000", "-1-1-1"]);
key(remove(rows()[1]), "ArrowDown"); assert.equal(document.activeElement, remove(rows()[2]));
key(remove(rows()[2]), "ArrowUp"); assert.equal(document.activeElement, remove(rows()[1]));
assert.ok(!key(field(rows()[0]), "ArrowUp").defaultPrevented, "there is no row above");
moveFocus(field(rows()[0])); type(field(rows()[0]), "Roof");
key(again(rows()[0]), "ArrowDown"); assert.equal(document.activeElement, field(rows()[1]), "no such button there");
''')

    def test_a_refused_letter_in_the_prefix_is_said_once_under_its_field(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"], [ST, "Level 3"]);
type($("prefix"), "A:"); await wait(250); await serve();
assert.ok(shown("prefix-problem")); assert.ok(!shown("suffix-problem"));
assert.match($("prefix-problem").textContent, /^Revit names can't have any of these/);
assert.equal($("prefix").getAttribute("aria-invalid"), "true");
assert.match($("prefix").getAttribute("aria-describedby"), /prefix-problem/);
for (const row of rows()) {
  assert.equal(field(row).getAttribute("aria-invalid"), "true"); assert.equal(problemIn(row), "");
  assert.match(field(row).getAttribute("aria-describedby"), /prefix-problem/);
}
assert.equal(note(), "The prefix needs a change."); assert.ok(problem() && locked(run()));
tap($("btn-goto")); assert.equal(document.activeElement, $("prefix"));
type($("suffix"), "?"); await wait(250); await serve();
assert.equal(note(), "The prefix and the suffix need a change.");
type($("prefix"), ""); await wait(250); await serve();
assert.equal(note(), "The suffix needs a change."); assert.ok(!shown("prefix-problem")); assert.ok(!$("prefix").getAttribute("aria-invalid"));
type(field(rows()[0]), "a|b"); await wait(250); await serve();
assert.match(problemIn(rows()[0]), /^Revit names can't have/, "a name of its own keeps its words");
assert.equal(note(), "The suffix needs a change. 1 copy needs another name.");
type($("suffix"), ""); type(field(rows()[0]), "Roof"); await wait(250); await serve();
assert.ok(!shown("suffix-problem")); assert.ok(!locked(run()));
''')

    def test_boxes_that_python_says_are_gone(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"], [ST, "Level 3"]);
await control("unload", ST);
type($("prefix"), "x"); await wait(250); await serve();
assert.ok(sent("init_data").some(m => !m.answered), "the list is old, so it is read again");
await serve("init_data"); await serve();
assert.equal(rows().length, 0); assert.ok(!group(ST));
assert.equal($("preview-problem").textContent, "2 chosen scope boxes are no longer in the links.");
''')


@unittest.skipUnless(NODE, "Node required")
class WorksetTests(NodeCase):
    def test_a_closed_workset_is_noted(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
choose($("workset"), "4"); assert.deepEqual(asked().workset, {id: 4}); await serve();
assert.equal($("workset-note").textContent, "This workset is closed. You won't see the copies until you open it.");
assert.equal(note(), "Copies 1 scope box to the workset Links. You won't see it until you open that workset. One Undo takes it all back.");
''')

    def test_a_workset_that_somebody_has_is_noted(self):
        self.run_page(r'''
await control("take_workset", 3, "Maria");
await open();
await pick([ST, "Level 2"]);
choose($("workset"), "3"); await serve();
assert.equal($("workset-note").textContent, "Maria has this workset, so Revit may refuse the copies.");
assert.equal(note(), "Copies 1 scope box to the workset Interiors. One Undo takes it all back.", "it is open, so they can be seen");
''')

    def test_a_new_workset(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
choose($("workset"), "new"); assert.deepEqual(asked().workset, {new: ""});
assert.ok(shown("workset-new")); await serve();
assert.ok(!shown("workset-problem"), "not before anything was typed");
assert.equal(note(), "Enter a name for the new workset."); assert.ok(locked(run()) && !problem());
assert.ok(shown("btn-goto")); tap($("btn-goto")); assert.equal(document.activeElement, $("workset-name"));
type($("workset-name"), "Links"); assert.ok(locked(run()));
await wait(250); assert.deepEqual(asked().workset, {new: "Links"}); await serve();
assert.equal($("workset-problem").textContent, "This workset is there already. Choose it from the list.");
assert.equal($("workset-name").getAttribute("aria-invalid"), "true");
assert.match($("workset-name").getAttribute("aria-describedby"), /workset-problem/);
assert.equal(note(), "The new workset needs another name."); assert.ok(problem());
type($("workset-name"), "Scope Boxes"); await wait(250); await serve();
assert.ok(!shown("workset-problem")); assert.ok(!$("workset-name").getAttribute("aria-invalid"));
assert.equal(note(), "Makes the workset Scope Boxes and copies 1 scope box to it. One Undo takes it all back.");
choose($("workset"), "1"); await serve(); assert.ok(!shown("workset-new"));
choose($("workset"), "new"); assert.equal($("workset-name").value, "Scope Boxes", "what was typed is kept"); await serve();
''')

    def test_an_empty_name_is_marked_once_the_field_is_left(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
choose($("workset"), "new"); await serve();
moveFocus($("workset-name")); moveFocus($("prefix"));
assert.equal($("workset-problem").textContent, "Enter a name.");
''')

    def test_the_reason_for_a_bad_workset_name_is_brought_into_view(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
choose($("workset"), "new"); await serve();
assert.ok(!$("workset-problem").scrolled);
type($("workset-name"), "Links"); await wait(250); await serve();
assert.deepEqual($("workset-problem").scrolled, {block: "nearest"}, "when it appears");
$("workset-problem").scrolled = null;
comeBack(); await serve();
assert.ok(!$("workset-problem").scrolled, "not again while it stays");
tap($("btn-goto")); assert.equal(document.activeElement, $("workset-name"));
assert.deepEqual($("workset-problem").scrolled, {block: "nearest"});
''')

    def test_a_name_problem_and_a_workset_problem_together(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 1"]);
choose($("workset"), "new"); await serve();
assert.equal(note(), "1 copy needs another name. The new workset needs a name, too.");
tap($("btn-goto")); assert.equal(document.activeElement, field(rows()[0]));
''')


@unittest.skipUnless(NODE, "Node required")
class ButtonTests(NodeCase):
    def test_a_press_while_the_names_are_checked_does_not_run(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
type($("prefix"), "x ");
tap(run()); nothingWaits("apply");
assert.equal(sent("preview").filter(m => !m.answered).length, 1, "sent at once");
assert.equal(note(), "The names are being checked. Press the button when they are.");
await serve();
assert.equal(note(), "Check the names, then press again. Copies 1 scope box to the workset Shared Levels and Grids. One Undo takes it all back.");
tap(run());
assert.equal(last("apply").kwargs.revision, model.revision);
''')

    def test_the_first_press_after_coming_back_runs_when_nothing_differs(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
comeBack();
tap(run()); tap(run()); nothingWaits("apply");
assert.equal(note(), "Checking the names…");
await serve();
assert.equal(sent("apply").length, 1); assert.equal(last("apply").kwargs.revision, model.revision);
assert.ok(spoken.includes("Revit is copying."));
await serve("apply");
assert.equal($("result-title").textContent, "Done");
''')

    def test_a_press_after_coming_back_asks_again_when_something_differs(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
await control("rename", ST, "Level 2", "Level 2A");
comeBack(); tap(run()); await serve();
nothingWaits("apply");
await serve("init_data"); await serve();
assert.deepEqual(froms(), ["Level 2A"]);
assert.equal(note(), "Check the names, then press again. Copies 1 scope box to the workset Shared Levels and Grids. One Undo takes it all back.");
tap(run()); assert.equal(sent("apply").length, 1);
''')

    def test_a_press_is_not_carried_out_over_a_workset_that_changed_or_a_change_made_after_it(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
await control("take_workset", 2, "Maria");
await control("add_box", ST, "Level 4");                 // Revit says the project changed, so it is read again
comeBack(); tap(run()); await serve();
nothingWaits("apply"); await serve("init_data"); await serve();
assert.match(note(), /^Check the names, then press again\./); assert.ok(box(ST, "Level 4"));
comeBack(); tap(run());
type($("prefix"), "x "); await wait(250);
for (const message of sent("preview").filter(m => !m.answered)) { const reply = await python(message); await answer(message, reply.result); }
nothingWaits("apply");
''')

    def test_a_press_is_not_carried_out_when_a_link_moved_meanwhile(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
await control("move_link", ST, 250);
comeBack(); tap(run()); await serve();
nothingWaits("apply"); nothingWaits("init_data");           // the list says nothing of where a link is
assert.match(note(), /^Check the names, then press again\./);
tap(run()); assert.equal(last("apply").kwargs.revision, model.revision);
await serve("apply"); assert.equal($("result-title").textContent, "Done");
''')

    def test_a_press_waits_for_the_new_size_of_a_box_and_the_new_name_of_a_workset(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
const line = () => boxesOf(ST).children[1].querySelector(".cs-box__line").textContent;
assert.match(line(), /^110'-0" x 90'-0"/);
await control("resize", ST, "Level 2", 150, 90, 12);
comeBack(); tap(run()); await serve(); nothingWaits("apply");
await serve("init_data"); await serve(); nothingWaits("apply"); nothingWaits("init_data");
assert.match(line(), /^150'-0" x 90'-0"/);
assert.match(note(), /^Check the names, then press again\./);
await control("rename_workset", 2, "Grids");
comeBack(); tap(run()); await serve(); nothingWaits("apply");
await serve("init_data"); await serve(); nothingWaits("apply");
assert.ok($("workset").children.some(o => o.textContent === "Grids"));
assert.equal(note(), "Check the names, then press again. Copies 1 scope box to the workset Grids. One Undo takes it all back.");
tap(run()); assert.equal(sent("apply").length, 1);
''')

    def test_a_slow_check_says_so_in_the_header_and_the_foot(self):
        self.run_page(r'''
await open();
tap(box(ST, "Level 2"));
await wait(399); assert.notEqual(state(), "Checking the names…");
await wait(2);
assert.equal(state(), "Checking the names…"); assert.equal(note(), "Checking the names…");
await serve();
assert.notEqual(state(), "Checking the names…");
''')

    def test_a_first_read_that_fails_can_be_tried_again(self):
        self.run_page(r'''
await flush();
await answer(waiting("init_data"), null, "Revit is busy.");
assert.equal(note(), "The links can't be read: Revit is busy. Press Try again.");
assert.ok(problem()); assert.equal(label(), "Try again"); assert.ok(!locked(run()));
assert.equal(state(), "Links not read");
assert.ok(reported().some(m => m.includes("init_data failed")));
assert.equal(spoken[spoken.length - 1], note());
tap(run()); await serve("init_data"); await serve();
assert.equal(label(), "Copy scope boxes"); assert.ok(!problem()); assert.ok(!$("main-body").inert);
''')

    def test_a_check_that_fails_keeps_the_table_and_offers_try_again(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
await control("away", true);
type($("prefix"), "x "); await wait(250); await serve();
assert.equal(label(), "Try again"); assert.ok(problem() && !locked(run()));
assert.match(note(), /^The names can't be checked: Another project is active in Revit\./);
assert.match($("preview-problem").textContent, /^The names on screen are not checked/);
assert.equal(rows().length, 1); assert.equal(state(), "Names not checked");
await control("away", false);
tap(run()); assert.equal(sent("apply").length, 0); await serve();
assert.equal(label(), "Copy 1 scope box"); assert.ok(!shown("preview-problem"));
''')


@unittest.skipUnless(NODE, "Node required")
class RunTests(NodeCase):
    def test_a_run_reports_empties_the_table_and_reads_again(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"], [ST, "Level 3"]);
type(field(rows()[1]), "Upper"); await wait(250); await serve();
const reads = sent("init_data").length;
tap(run());
assert.equal(last("apply").kwargs.revision, model.revision);
assert.ok($("main-body").inert); assert.ok(locked(run()) && locked($("btn-close")));
assert.equal(note(), "Revit is copying…"); assert.equal(state(), "Copying in Revit…");
tap(run()); tap($("btn-close")); assert.equal(sent("apply").length, 1);
windowEvent(NS + ":close-request", {cancelable: true}); nothingWaits("close_window");
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented, "Escape waits for Revit");
nothingWaits("close_window");
await serve("apply");
assert.ok(shown("result")); assert.equal($("result-title").textContent, "Done");
assert.equal($("result-summary").textContent, "Copied 2 scope boxes to the workset Shared Levels and Grids.");
assert.equal($("result-list").textContent, "", "the sentence says it all");
assert.equal(rows().length, 0); assert.ok(!$("main-body").inert && !locked($("btn-close")));
assert.equal(document.activeElement, $("result"), "not on a button that can't be pressed now");
assert.equal(sent("init_data").length, reads + 1);
await serve("init_data"); await serve();
assert.equal(state(), "Copied"); assert.ok(locked(run()));
assert.equal(note(), "Check the scope boxes you want to copy.", "the foot says what comes, not what was");
assert.match(boxesOf(ST).children[1].textContent, /Name taken in this project/);
let copied = "";
navigator.clipboard = {writeText: words => { copied = words; return Promise.resolve(); }};
tap($("btn-copy")); await flush();
assert.match(copied, /^Copy Scope Boxes\nDone\nCopied 2 scope boxes/);
assert.match(copied, /Upper \(from Level 3\): Copied/);
tap($("btn-dismiss")); assert.ok(!shown("result")); assert.notEqual(document.activeElement, run());
''')

    def test_the_report_of_the_last_run_goes_when_the_next_one_starts(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
tap(run()); await serve("apply"); await serve("init_data"); await serve();
assert.ok(shown("result"));
await pick([ST, "Level 3"]);
assert.ok(shown("result"));
tap(run()); assert.ok(!shown("result"));
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.ok(!shown("result")); assert.match(note(), /while Revit was copying/);
''')

    def test_a_partial_run_keeps_what_was_refused_and_says_so_before_the_next_press(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"], [ST, "Level 3"], ["Tower (North)", "Podium"]);
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Done, but not all of it");
assert.equal($("result-summary").textContent, "Copied 1 of 3 scope boxes to the workset Shared Levels and Grids.");
assert.equal($("result-kept").textContent, "2 were not copied. They are still in the table, each with Revit's reason.");
assert.match(spoken[spoken.length - 1], /2 were not copied/);
assert.match($("result-list").textContent, /Level 2.*Revit would not copy it \(Can't paste this element\)\..*Podium.*Level 3.*Copied/);
assert.equal(document.activeElement, $("result"));
assert.equal(document.body.getAttribute("data-state"), "partial");
assert.deepEqual(froms(), ["Level 2", "Podium"], "what was refused stays");
await serve("init_data"); await serve();
assert.equal(refusedIn(rows()[0]), "Revit would not copy it (Can't paste this element).");
assert.ok(field(rows()[0]).getAttribute("aria-describedby").includes(rows()[0].querySelector(".cs-refused").id));
assert.equal(note(), "Tries the 2 refused copies again. Copies them to the workset Shared Levels and Grids. One Undo takes it all back.");
assert.equal(state(), "Partly copied");
await pick([ST, "Level 10"]);
assert.match(note(), /^Tries 2 refused copies again\. Copies 3 scope boxes to the workset/);
type(field(rows()[0]), "Two"); assert.equal(refusedIn(rows()[0]), "", "a new name is a new try");
await wait(250); await serve();
assert.match(note(), /^Tries 1 refused copy again\. Copies 3/);
tap(rows()[2].querySelector(".cs-remove")); await serve();
assert.match(note(), /^Copies 2 scope boxes/);
''', "refuses")

    def test_a_long_report_names_the_refused_and_ten_of_the_copied(self):
        self.run_page(r'''
await control("refuse", "B01 - Level 2", "B12 - Level 3");
await open();
type($("box-search"), "level");
await act($("btn-found"));
assert.equal(rows().length, 300);
assert.equal(rows().filter(row => field(row).getAttribute("tabindex") === "0").length, 1);
tap(run()); await serve("apply");
const listed = $("result-list").children.map(li => li.textContent);
assert.equal(listed.length, 13);
assert.match(listed[0], /^B01 - Level 2Revit would not copy it/); assert.match(listed[1], /^B12 - Level 3Revit would not/);
assert.match(listed[2], /^B01 - Level 1Copied/);
assert.equal(listed[12], "288 more copied");
let copied = "";
navigator.clipboard = {writeText: words => { copied = words; return Promise.resolve(); }};
tap($("btn-copy")); await flush();
assert.equal(copied.split("\n").filter(line => line.endsWith(": Copied")).length, 298);
assert.match(copied, /2 were not copied\./);
''', "campus")

    def test_a_page_that_breaks_while_revit_copies_says_to_look_at_the_project(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
tap(run());
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.equal(note(), "The page stopped working while Revit was copying. Check the project for the copies; one Undo takes them back. Then close this window and run the tool again.");
assert.equal(spoken[spoken.length - 1], note());
await serve("apply");
assert.ok(!shown("result")); assert.ok($("main-body").inert);
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 1, "it can be closed");
''')

    def test_a_run_that_fails_as_a_whole_is_not_offered_again_in_silence(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
choose($("workset"), "new"); await serve();
type($("workset-name"), "Scope Boxes"); await wait(250); await serve();
await control("lock_worksets", "Worksets are locked.");
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Nothing was copied");
assert.match($("result-list").textContent, /Revit would not make the workset Scope Boxes \(Worksets are locked\)\./);
assert.equal(document.activeElement, $("result")); assert.equal(rows().length, 1);
await serve("init_data"); await serve();
assert.equal(note(), "Tries the same copies again. Makes the workset Scope Boxes and copies 1 scope box to it. One Undo takes it all back.");
assert.equal(state(), "Not copied");
''')

    def test_a_change_revit_cannot_take_back_sends_the_user_to_the_project(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
await control("half_undone");
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Check the project");
assert.equal($("result-summary").textContent, "The change may be partly there.");
assert.match($("result-list").textContent, /Why.*Revit did not confirm that it took everything back\./);
assert.equal(document.activeElement, $("result"));
await serve("init_data"); await serve();
''')

    def test_after_a_read_that_fails_the_next_result_is_announced(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
tap(run()); await serve("apply");
await answer(waiting("init_data"), null, "Revit is busy.");
const before = spoken.length;
tap(run()); await serve("init_data"); await serve(); await wait(500);
assert.ok(spoken.slice(before).includes("Check the scope boxes you want to copy."), spoken.slice(before).join(" / "));
''')

    def test_a_changed_project_is_not_an_error(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
await control("rename", ST, "Level 2", "Level 2A");
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Nothing was copied");
assert.match($("result-summary").textContent, /^The project or a link changed after the names were checked\./);
assert.match($("result-list").textContent, /Level 2.*It is called Level 2A now\./);
assert.equal(document.activeElement, $("result"));
assert.ok(!problem()); assert.equal(document.body.getAttribute("data-state"), "ready");
await serve("init_data"); await serve();
assert.deepEqual(froms(), ["Level 2A"]); assert.ok(box(ST, "Level 2A").checked);
assert.equal(state(), "Project changed");
assert.equal(note(), "Copies 1 scope box to the workset Shared Levels and Grids. One Undo takes it all back.");
''')

    def test_a_new_workset_that_was_made_is_chosen_from_the_list(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
choose($("workset"), "new"); await serve();
type($("workset-name"), "Scope Boxes"); await wait(250); await serve();
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Done");
await serve("init_data");
assert.ok("id" in asked().workset, "it is there now");
await serve();
assert.ok(!shown("workset-new")); assert.ok(!shown("workset-problem"));
assert.equal($("workset").children.filter(o => o.textContent === "Scope Boxes").length, 1);
''')

    def test_a_run_that_raises_says_so_in_the_report(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
await control("away", true);
tap(run()); await serve("apply");
assert.ok(!$("main-body").inert);
assert.equal($("result-title").textContent, "Nothing was copied");
assert.match($("result-summary").textContent, /^Another project is active in Revit\./);
assert.equal(document.activeElement, $("result"));
await serve("init_data");
assert.match(note(), /^The links can't be read: Another project is active/);
await control("away", false);
tap(run()); await serve("init_data"); await serve();
assert.ok(!problem()); assert.equal(rows().length, 1);
''')


@unittest.skipUnless(NODE, "Node required")
class WindowTests(NodeCase):
    def test_focus_back_from_revit_checks_again_and_reads_again_when_the_list_is_old(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
const before = sent("preview").length;
windowEvent("focus"); assert.equal(sent("preview").length, before, "it never left");
comeBack(); assert.equal(sent("preview").length, before + 1); await serve(); nothingWaits("init_data");
await control("rename", ST, "Level 2", "Level 2A");
comeBack(); await serve();
await serve("init_data"); await serve();
assert.deepEqual(froms(), ["Level 2A"]); assert.ok(box(ST, "Level 2A").checked);
''')

    def test_a_list_that_is_read_again_keeps_the_keyboard_where_it_was(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
for (const focused of [() => box(ST, "Level 3"), () => fold("Tower (North)"), () => all("Tower (South)")]) {
  moveFocus(focused());
  const before = focused();
  tap($("btn-read")); moveFocus(before); await serve("init_data"); await serve();
  assert.notEqual(focused(), before, "the list was built again");
  assert.equal(document.activeElement, focused());
}
''')

    def test_escape_asks_before_it_throws_choices_away(self):
        self.run_page(r'''
await open();
type($("box-search"), "level");
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented);
assert.equal($("box-search").value, ""); nothingWaits("close_window");
await pick([ST, "Level 2"]);
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented, "the page answers it");
assert.ok(dialog()); assert.match(dialog().textContent, /Close without copying\?/);
assert.equal(document.activeElement, dialogButtons()[0], "Enter alone doesn't close");
tap(dialogButtons()[0]); await flush();
assert.ok(!dialog()); nothingWaits("close_window");
key($("btn-read"), "Escape"); assert.ok(dialog());
tap(dialogButtons()[1]); await flush();
assert.equal(sent("close_window").length, 1);
''')

    def test_escape_without_choices_closes_and_close_never_asks(self):
        self.run_page(r'''
await open();
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented);
assert.ok(!dialog()); assert.equal(sent("close_window").length, 1);
await pick([ST, "Level 2"]);
tap($("btn-close")); assert.ok(!dialog()); assert.equal(sent("close_window").length, 2);
windowEvent(NS + ":close-request", {cancelable: true}); assert.ok(!dialog()); assert.equal(sent("close_window").length, 3);
''')

    def test_a_broken_page_stops(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.equal(state(), "Stopped"); assert.ok($("main-body").inert); assert.ok(locked(run()));
assert.equal(document.activeElement, $("btn-close")); assert.match(note(), /^The page stopped working/);
assert.equal(spoken[spoken.length - 1], note()); assert.ok(reported().includes("boom"));
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 1);
tap(run()); nothingWaits("apply");
''')

    def test_what_is_said_is_not_repeated(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]); await wait(500);
choose($("workset"), "1"); await serve(); await wait(500);
assert.equal(note(), "Copies 1 scope box to the workset Architecture. One Undo takes it all back.");
const said = note(), before = spoken.filter(w => w === said).length;
assert.equal(before, 1);
comeBack(); await serve(); await wait(500);
assert.equal(spoken.filter(w => w === said).length, before);
''')

    def test_outside_revit_it_says_so(self):
        self.run_page(r'''
assert.match(note(), /^This window needs Revit\./); assert.equal(state(), "Stopped");
''', before="delete window.chrome.webview; window.chrome = {};")

    def test_the_second_firm_runs_the_same_page(self):
        self.run_page(r'''
await open();
await pick([ST, "Level 2"]);
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Done");
''', name="quillmoor")


if __name__ == "__main__":
    unittest.main()
