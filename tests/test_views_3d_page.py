# SPDX-License-Identifier: MIT
"""The page of 3D by Workset and 3D by Scope Box: the generated HTML and script over a stand-in document, talking to the web
kit's own bridge. The page runs in Node, and what it asks Python is answered while it runs by the tools' real Python on the
stand-in Revit, so a change on either side of the contract shows here. The look is reviewed in a browser."""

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

from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.adapters.views_3d import SCOPE_BOX, WORKSET
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from formwork_engine.tokens import contrast_ratio
from tests.support import revit_3d
from tests.support.views_3d import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "tool.js")
NODE = shutil.which("node")
TOOLS = {"workset": WORKSET, "box": SCOPE_BOX}


def rendered(name="bimxbert", tool=WORKSET):
    values = template_values(profile(name), tool)
    return {file: render_template(tool, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- what happens outside the window
def step(host):
    return host.step()


def queued(host):
    return len(host.window.queue)


def closed(host):
    return host.window.closed


def _stale(host):
    host.window.project = None          # as Revit's DocumentChanged does


def rename(host, old, new):
    for workset in host.doc.worksets:
        if workset.Name == old:
            workset.Name = new
    for box in _boxes(host):
        if box.Name == old:
            box._name = new
    _stale(host)


def _boxes(host):
    return [each for each in host.doc.all() if isinstance(each, revit_3d.ScopeBox)]


def delete(host, name):
    host.doc.worksets = [workset for workset in host.doc.worksets if workset.Name != name]
    for box in _boxes(host):
        if box.Name == name:
            host.doc.elements.pop(box.Id.Value)
    _stale(host)


def add_box(host, name):
    revit_3d.ScopeBox(host.doc, name, (0, 0, 0))
    _stale(host)


def flatten(host, name):
    """A scope box that Revit can't say where it is."""
    next(box for box in _boxes(host) if box.Name == name).size = (0, 0, 0)
    _stale(host)


def add_view(host, *names):
    for name in names:
        revit_3d.View3D(host.doc, name, host.doc.types[1], {"View Category": "03-Coordination", "View SubCategory": "03-Coordination 3D"})
    _stale(host)


def no_types(host):
    for kind in host.doc.types:
        host.doc.elements.pop(kind.Id.Value)
    host.doc.types = []
    _stale(host)


def drop_type(host, name):
    kind = next(kind for kind in host.doc.types if kind._name == name)
    host.doc.elements.pop(kind.Id.Value)
    _stale(host)


def refuse(host, *names):
    host.doc.refuses = {name: "The view can't be made" for name in names}


def leave_out(host):
    """The Project Browser's filter hides the new views: a note on each."""
    host.doc.leaves_out = lambda view: True


def unsure(host):
    """Revit neither keeps a refused view nor confirms that it took it back."""
    db = sys.modules["pyrevit"].DB

    class HalfUndone(db.Transaction):               # the stand-in's own class is shared, so it isn't changed
        def RollBack(self):
            super().RollBack()
            return "Pending"

    db.Transaction = HalfUndone


def away(host, yes):
    revit = sys.modules["views3d_script"].revit
    if yes:
        host.was = revit.doc
        revit.doc = None
    else:
        revit.doc = host.was


def views_made(host, prefix):
    return len([view for view in host.doc.views() if view.Name.startswith(prefix)])


CONTROLS = {function.__name__: function for function in
            (step, queued, closed, rename, delete, add_box, flatten, add_view, no_types, drop_type, refuse, leave_out, unsure, away, views_made)}


# ---------------------------------------------------------------- the page in Node, Python beside it
BROWSER = r'''
window.matchMedia = () => ({matches: false, addEventListener() {}});
El.prototype.getAnimations = function () { return []; };
const animations = [];
El.prototype.animate = function (frames, options) { animations.push({el: this, frames, options}); return {cancel() {}}; };
document.getAnimations = () => [];
document.dispatchEvent = event => { document.on.filter(l => l.name === event.type).forEach(l => l.fn(event)); return true; };
window.requestAnimationFrame = fn => fn();
'''

HELPERS = r'''
const $ = id => document.getElementById(id);
const flush = async () => { for (let i = 0; i < 4; i++) await new Promise(resolve => setImmediate(resolve)); };
const sent = method => posted.filter(m => m.method === method);
const last = method => { const all = sent(method); assert.ok(all.length, "no " + method); return all[all.length - 1]; };
const clone = value => JSON.parse(JSON.stringify(value));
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
const control = async (name, ...args) => (await ask({control: name, args})).value;
const happen = async event => { receive({data: event}); await flush(); };
// What Python says to a message, without the page hearing of it yet.
async function hear(message) {
  const [reply, ...events] = (await ask({message: {id: message.id, method: message.method, args: message.args, kwargs: message.kwargs}})).value;
  return {reply, events};
}
let model = null;                   // the last list the page was given
async function give(message, {reply, events}) {
  if (message.method === "preview" && reply.ok) model = reply.result;
  message.answered = true;
  receive({data: reply});
  await flush();
  for (const event of events) await happen(event);
  return reply;
}
const deliver = async message => give(message, await hear(message));
const waiting = method => {
  const found = sent(method).find(m => !m.answered);
  assert.ok(found, "nothing waits on " + method);
  return found;
};
const nothingWaits = method => assert.ok(!sent(method).some(m => !m.answered), method + " was sent");
const serve = method => deliver(waiting(method));
const next = () => posted.find(m => !m.answered);
async function settle() { while (next()) await deliver(next()); }
async function fail(method, error) {
  const message = waiting(method);
  message.answered = true;
  receive({data: {id: message.id, ok: false, error}});
  await flush();
}
// One moment in which the window has nothing else to do: one view.
async function onward() {
  await settle();
  for (const event of await control("step")) await happen(event);
  await settle();
}
async function work() { await settle(); for (let i = 0; i < 300 && await control("queued"); i++) await onward(); }
const wait = async ms => { tick(ms); await flush(); };
const rest = async () => { await wait(600); await settle(); };

function tap(el, more) {
  assert.ok(el, "nothing to tap");
  if (el.disabled) return;
  keyboard = false;
  dispatch(el, "pointerdown");
  moveFocus(el);
  const box = el.tagName === "input" && el.type === "checkbox", radio = el.tagName === "input" && el.type === "radio";
  if (!box && !radio) return dispatch(el, "click", more);
  const was = el.checked, changes = box || !was;
  el.checked = box ? !was : true;
  const event = dispatch(el, "click", more);
  if (event.defaultPrevented) { el.checked = was; return event; }
  if (changes) { dispatch(el, "input"); dispatch(el, "change"); }
  return event;
}
const act = async (el, more) => { tap(el, more); await settle(); };
function type(el, value) { moveFocus(el); el.value = value; dispatch(el, "input"); }
const choose = async (el, value) => { moveFocus(el); el.value = value; dispatch(el, "change"); await settle(); };
function key(el, name, more) {
  assert.ok(el, "nothing to press " + name + " on");
  moveFocus(el);
  keyboard = true;
  const event = dispatch(el, "keydown", Object.assign({key: name, shiftKey: false, ctrlKey: false, altKey: false, metaKey: false, repeat: false}, more));
  if (!event.defaultPrevented && el.tagName === "button" && (name === "Enter" || name === " ")) tap(el);
  // A checkbox is checked as the space key comes up.
  if (!event.defaultPrevented && el.tagName === "input" && el.type === "checkbox" && name === " ") tap(el);
  return event;
}
function windowEvent(type_, props) {
  const event = Object.assign({type: type_, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; },
    stopImmediatePropagation() {}, stopPropagation() {}}, props);
  window.dispatchEvent(event);
  return event;
}
const comeBack = async () => { windowEvent("blur"); windowEvent("focus"); await settle(); };
const esc = async () => { windowEvent(NS + ":escape", {cancelable: true}); await settle(); };
const windowX = async () => { windowEvent(NS + ":close-request", {cancelable: true}); await settle(); };

const spoken = [];
const announce = window[NS + "ui"].announce;
window[NS + "ui"].announce = words => { spoken.push(words); announce(words); };
const reported = () => sent("client_error").map(m => m.kwargs.message);

const run = () => $("btn-apply"), label = () => $("apply-label").textContent, note = () => $("action-note").textContent;
const state = () => $("tool-state").textContent;
const locked = el => el.getAttribute("aria-disabled") === "true";
const problem = () => $("foot").classList.contains("problem");
const shown = id => { for (let n = $(id); n; n = n.parentNode) if (n.hidden) return false; return true; };
const words = id => shown(id) ? $(id).textContent : "";
const active = () => document.activeElement;
const body = () => document.body.getAttribute("data-state");

const rows = () => $("list").children.filter(li => !li.hidden);
const names = () => rows().map(li => li.querySelector(".v3-name").textContent);
const row = name => { const found = $("list").children.find(li => li.querySelector(".v3-name").textContent === name); assert.ok(found, "no row " + name); return found; };
const box = name => row(name).querySelector("input");
const part = (name, which) => { const node = row(name).querySelector(".v3-" + which); return node.hidden ? "" : node.textContent; };
const view = name => part(name, "view__name"), why = name => part(name, "why"), tag = name => part(name, "tag"), detail = name => part(name, "detail");
const usable = name => !locked(box(name));
const checkedNames = () => $("list").children.filter(li => li.querySelector("input").checked).map(li => li.querySelector(".v3-name").textContent);
const counts = () => $("count").textContent;
const stops = () => $("list").children.filter(li => !li.hidden && li.querySelector("input").tabIndex === 0).map(li => li.querySelector(".v3-name").textContent);
const options = id => $(id).querySelectorAll("option").map(o => o.textContent);
const groups = () => $("folder").querySelectorAll("optgroup").map(g => [g.getAttribute("label"), g.querySelectorAll("option").map(o => o.textContent)]);
const value = (id, text) => $(id).querySelectorAll("option").find(o => o.textContent === text).value;
const filter = name => $("show-" + name);
const filters = () => ["all", "new", "checked", "open", "closed"].filter(name => !$("show-" + name + "-label").hidden);
const dialog = () => document.querySelector(".ws-dialog");
const asked = () => { assert.ok(dialog(), "nothing is asked"); return dialog().querySelector(".ws-dialog__title").textContent + " " + dialog().querySelector(".ws-dialog__body").textContent; };
const answerDialog = async text => {
  const found = dialog().querySelectorAll("button").find(b => b.textContent === text);
  assert.ok(found, "no button " + text);
  tap(found); await flush(); await settle();
};
const reportTitle = () => words("report-title"), reportText = () => shown("report") ? $("report-body").textContent : "";
const reportLines = () => { assert.ok(shown("report")); return $("report-body").children.map(c => c.textContent); };
let copied = "";
navigator.clipboard = {writeText: text => { copied = text; return Promise.resolve(); }};

// Motion off, so that nothing is on its way while the test looks.
const open = async () => { window.ToolMotion.toggle(); await flush(); await settle(); };
const checkShown = async () => act($("btn-check"));
const check = async (...list) => { for (const name of list) await act(box(name)); };
// Press the button and let the run go to its end. After it, the button waits a second.
const runAll = async () => { tap(run()); await settle(); await work(); await wait(1000); };
const narrow = () => { window.matchMedia = query => ({matches: /max-width: 760px/.test(query), addEventListener() {}}); };
const sentences = words => (words.match(/[.?!](?=\s|$)/g) || []).length;
// Rows of 50 px in a list of 100 px, which scrolls: what keeping the place measures.
const measured = () => {
  El.prototype.getBoundingClientRect = function () {
    const list = $("list");
    if (this === list) return {top: 100, bottom: 200};
    if (!this.classList.contains("v3-row")) return this.rect;
    const top = 100 + list.children.filter(li => !li.hidden).indexOf(this) * 50 - (list.scrollTop || 0);
    return {top, bottom: top + 50};
  };
};
'''


class NodeCase(unittest.TestCase):
    def run_page(self, body, query="", tool="workset", name="bimxbert", before=""):
        files = rendered(name, TOOLS[tool])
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
        host_class = type("Host", (PreviewHost,), {"tool": TOOLS[tool]})
        host = host_class(profile(name), query)
        try:
            with tempfile.TemporaryDirectory(prefix="v3-page-") as folder:
                script = Path(folder, "page.js")
                script.write_text(code, encoding="utf-8")
                errors = Path(folder, "errors.txt")
                said = []
                with errors.open("w", encoding="utf-8") as log:
                    process = subprocess.Popen([NODE, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, encoding="utf-8")
                    stop = threading.Timer(120, process.kill)
                    stop.start()
                    try:
                        for line in process.stdout:
                            if not line.startswith("\x01"):
                                said.append(line)
                                continue
                            sent = json.loads(line[1:])
                            if "control" in sent:
                                value = CONTROLS[sent["control"]](host, *sent["args"])
                            elif sent["message"]["method"] == "close_window":       # the kit's own window exposes it
                                host.window.close_window()
                                value = [{"id": sent["message"]["id"], "ok": True, "result": {"closed": True}}]
                            else:
                                value = host.message(json.dumps(sent["message"]))
                            process.stdin.write(json.dumps({"value": value}) + "\n")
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
    def test_the_page_is_neutral_licensed_and_offline_for_both_tools_and_profiles(self):
        for name in PROFILES:
            for tool in TOOLS.values():
                files = rendered(name, tool)
                with self.subTest(profile=name, tool=tool.surface):
                    diags = Diagnostics()
                    check_outputs([text_file("page/" + file, content, tool.surface) for file, content in files.items()], diags)
                    self.assertFalse(diags.has_errors, diags.items)
                for file, content in files.items():
                    with self.subTest(profile=name, tool=tool.surface, file=file):
                        self.assertIn("SPDX-License-Identifier: GPL-3.0-only", content[:400])
                        self.assertNotRegex(content, r"(?i)rgdt|rockwell|\brg-")
                        self.assertNotRegex(content, r"\{\{")
                        self.assertNotIn("—", content)

    def test_one_page_serves_both_tools(self):
        worksets, boxes = rendered("bimxbert", WORKSET), rendered("bimxbert", SCOPE_BOX)
        self.assertIn('<h1 class="ws-title">3D by Workset</h1>', worksets["tool.html"])
        self.assertIn('<h1 class="ws-title">3D by Scope Box</h1>', boxes["tool.html"])
        self.assertIn('data-usage="reusable"', worksets["tool.html"])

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
                values = template_values(profile(name), WORKSET)
                self.assertLessEqual(set(re.findall(r"https://([\w.-]+)", page)), {values["assets_host"], values["tool_host"]})

    def test_the_page_uses_the_kits_parts(self):
        page = rendered()["tool.html"]
        for part in ('class="ws-header"', 'class="ws-wordmark"', 'class="ws-motion"', 'data-usage="reusable"', "ws-divider", "ws-actions",
                     "ws-search", "ws-segment", "ws-preview", "/bridge.js", "/tool-ui.js", "/motion.js", "/workspace.css", 'role="radiogroup"'):
            self.assertIn(part, page)
        steps = re.findall(r'<span class="ws-step__index"[^>]*>', page)
        self.assertEqual(len(steps), 3)
        for step_ in steps:
            self.assertIn('aria-hidden="true"', step_)

    def test_nothing_is_built_from_markup_or_asked_with_a_native_box(self):
        script = rendered()["tool.js"]
        self.assertNotRegex(script, r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\b(confirm|alert|prompt)\(")
        self.assertNotRegex(script, r"=>|\bconst |\blet ")
        self.assertIn('"use strict"', script)

    def test_text_is_never_under_12px_and_colors_come_from_tokens(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            with self.subTest(profile=name):
                self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(|:\s*(white|black)\b")
                for size in re.findall(r"font(?:-size)?:[^;{}]*?\b(\d+(?:\.\d+)?)px", css):
                    self.assertGreaterEqual(float(size), 12, size)
                self.assertIn("forced-colors", css)
                for selector in re.findall(r"^\.([\w-]+)", css, flags=re.M):
                    self.assertRegex(selector, r"^(v3|ws)(-|$)")
            sizes = re.findall(r"--%s-font-size-[\w-]+: (\d+(?:\.\d+)?)px" % name, assets(name)["tool.css"])
            self.assertGreaterEqual(min(map(float, sizes)), 12)

    def test_the_tones_show_on_the_card_and_differ_by_more_than_color(self):
        for name in PROFILES:
            tokens = profile(name).tokens
            for tone in ("color.status.warning.fg", "color.status.danger.fg", "color.line.strong", "color.text.primary"):
                with self.subTest(profile=name, tone=tone):
                    for behind in ("color.surface.card", "color.surface.sunken"):
                        self.assertGreaterEqual(contrast_ratio(tokens.color(tone), tokens.color(behind)), 3)
        css = rendered()["tool.css"]
        for selector, shape in ((r'\.v3-row\[data-status="wrong"\] \.v3-why', "dashed"),
                                (r'\.v3-report__words\[data-tone="warn"\], \.v3-report__group\[data-tone="warn"\]', "dashed"),
                                (r'\.v3-report\[data-tone="danger"\]', "border-left-width")):
            with self.subTest(selector=selector):
                self.assertRegex(css, selector + r" \{[^}]*" + shape)
        # A row that can't be checked has no box, but a dash.
        self.assertRegex(css, r'\.v3 \.v3-row\[data-can="no"\] \.ws-check__box \{ border-color: transparent')
        self.assertRegex(css, r'\.v3-row\[data-can="no"\] \.v3-dash \{ display: block')

    def test_what_is_set_is_said_in_one_column_only(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            with self.subTest(profile=name):
                self.assertRegex(css, r"\.v3-chosen \{ display: none;")
                self.assertRegex(css, r"@media \(max-width: 760px\) \{[^@]*\.v3-chosen:not\(\[hidden\]\) \{ display: block; \}")
                low = css[css.index("@media (max-width: 760px) and (max-height: 560px) {"):]
                self.assertRegex(low, r"\.v3 \.v3-list \{ margin-right: \d\dpx; \}", "room beside the list to scroll the page")

    def test_the_filter_fits_and_keeps_its_name(self):
        self.assertIn('<span>No view<span class="v3-filter__more"> yet</span></span>', rendered()["tool.html"])
        self.assertRegex(rendered()["tool.css"], r"@container v3-filter \(max-width: \d+px\) \{[^}]*\.v3-filter__more \{ position: absolute;")

    def test_grayed_words_can_be_read(self):
        """Unavailable buttons over the list, and the settings and the list while views are made."""
        for name in PROFILES:
            tokens = profile(name).tokens
            css = rendered(name)["tool.css"]
            primary, secondary = (tokens.color(path) for path in ("color.text.primary", "color.text.secondary"))
            gray = type(primary)(*(round(secondary.rgba[i] * 0.75 + primary.rgba[i] * 0.25) for i in range(3)))
            mix = "color-mix(in srgb, var(--{0}-color-text-secondary) 75%, var(--{0}-color-text-primary))".format(name)
            with self.subTest(profile=name):
                self.assertIn('.v3 .v3-bar .v3-link[aria-disabled="true"]:hover { color: ' + mix + "; }", css)
                self.assertIn('.v3[data-state="submitting"] .ws-body { --ink: ' + mix + "; color: var(--ink); }", css)
                self.assertIn('.v3 .v3-bar .v3-link[aria-disabled="true"] { color: GrayText; }', css)
                self.assertRegex(css, r'\[data-state="submitting"\] \.ws-body :is\([^)]*\.v3-wide[^)]*\) \{[^}]*background: transparent')
                for behind in ("color.surface.default", "color.surface.sunken"):
                    self.assertGreaterEqual(contrast_ratio(gray, tokens.color(behind)), 4.5)

    def test_a_narrow_or_short_window_keeps_the_button_in_reach(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            with self.subTest(profile=name):
                self.assertRegex(css, r"@media \(max-width: 760px\) \{[^@]*\.v3-list \{[^}]*max-height: 60vh")
                low = css[css.index("@media (max-width: 760px) and (max-height: 560px) {"):]
                self.assertRegex(low, r"\.v3 \.ws-actions \{ display: contents")
                self.assertRegex(low, r"\.v3 \.v3-buttons \{[^}]*position: sticky; bottom: 0")
                self.assertRegex(low, r'\[data-state="submitting"\] \.ws-actions \{[^}]*position: sticky')

    @unittest.skipUnless(NODE, "Node required")
    def test_the_script_parses_for_both_tools_and_profiles(self):
        for name in PROFILES:
            for tool in TOOLS.values():
                with self.subTest(profile=name, tool=tool.surface):
                    result = subprocess.run([NODE, "--check", "-"], input=rendered(name, tool)["tool.js"], capture_output=True, text=True,
                                            encoding="utf-8")
                    self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(NODE, "Node required")
class FirstScreenTests(NodeCase):
    def test_worksets_at_first(self):
        self.run_page(r'''
assert.ok(locked(run())); assert.equal(note(), "Reading the project…"); assert.equal(state(), "Reading the project…");
assert.ok($("main-body").inert);
await open();
assert.ok(!$("main-body").inert);
assert.equal(words("list-title"), "Worksets");
assert.deepEqual(names(), ["Architecture", "Interiors", "Links", "Möbel", "Shared Levels and Grids"]);
assert.deepEqual([detail("Architecture"), detail("Links")], ["Open", "Closed"]);
assert.equal(view("Architecture"), "3D WORKSET - Architecture");
assert.equal(box("Architecture").getAttribute("aria-label"), "Architecture, open. View name 3D WORKSET - Architecture");
assert.ok(shown("chosen"));
assert.equal(words("chosen-words"), "Type: 02 - 3D View Coordination. Folder: 03-Coordination / 03-Coordination 3D.");
assert.deepEqual(checkedNames(), []);
assert.equal(counts(), "0 of 5 checked");
assert.deepEqual(filters(), ["all", "new", "checked", "open", "closed"]);
assert.ok(filter("all").checked);
assert.deepEqual([label(), note(), state()], ["Create views", "Check each workset you want a 3D view of.", "Nothing checked"]);
assert.ok(locked(run())); assert.ok(!problem());
assert.equal(active(), $("search"));
assert.equal($("prefix").value, "3D WORKSET - ");
assert.equal(words("example"), "Example: 3D WORKSET - Architecture");
assert.deepEqual(options("type"), ["02 - 3D View Coordination", "3D View", "Presentation 3D"]);
assert.equal($("type").value, value("type", "02 - 3D View Coordination"));
assert.equal(words("type-note"), "The views start with the settings of the view template 3D Coordination. The template is not assigned to them.");
assert.equal(options("folder")[0], "Leave it to Revit");
assert.deepEqual(groups(), [
  ["Folders with 3D views", ["02-Presentation / 02-Presentation 3D", "03-Coordination / ???", "03-Coordination / 03-Coordination 3D"]],
  ["Other folders", ["01-Documentation / Floor Plans"]]]);
assert.equal($("folder").value, value("folder", "03-Coordination / 03-Coordination 3D"));
assert.equal(words("folder-note"), "Gives the views the View Category and View SubCategory of this folder.");
assert.ok(!shown("prefix-problem")); assert.ok(!shown("report")); assert.ok(!shown("progress")); assert.ok(!shown("btn-goto"));
assert.deepEqual(stops(), ["Architecture"]);
assert.ok(spoken.includes("Ready. Check each workset you want a 3D view of."));
''')

    def test_scope_boxes_at_first(self):
        self.run_page(r'''
await open();
assert.equal(words("list-title"), "Scope boxes");
assert.deepEqual(names(), ["Core", "Level 1", "Level 2", "Level 10", "Lobby", "Möbellager"]);
assert.equal(detail("Core"), "20'-0\" x 30'-0\" x 120'-0\"");
assert.equal(view("Level 10"), "3D SCOPE BOX - Level 10");
assert.deepEqual(filters(), ["all", "new", "checked"]);
assert.equal($("prefix").value, "3D SCOPE BOX - ");
assert.equal(words("example"), "Example: 3D SCOPE BOX - Core");
assert.equal(note(), "Check each scope box you want a 3D view of.");
assert.ok(box("Core").getAttribute("aria-label").startsWith("Core, 20'-0"));
assert.equal(document.body.getAttribute("data-kind"), "box");
''', tool="box")

    def test_a_project_that_is_not_sorted_by_texts(self):
        self.run_page(r'''
await open();
assert.ok(!shown("folder"));
assert.equal(words("folder-note"), "This Project Browser has no folders to choose here, so Revit decides where the views go.");
assert.equal(words("chosen-words"), "Type: 3D View.", "no folder to choose, so none to say");
assert.deepEqual(options("type"), ["3D View"]);
assert.ok(!shown("type-note"), "a type without a view template says nothing");
await checkShown();
await runAll();
assert.ok(!reportText().includes("Project Browser >"));
''', query="plain")

    def test_each_has_its_view_already_and_it_is_said_once(self):
        self.run_page(r'''
await open();
assert.ok(!usable("Architecture"));
assert.equal(row("Architecture").getAttribute("data-status"), "there");
assert.equal(row("Architecture").getAttribute("data-can"), "no");
const shared = words("shared");
assert.ok(shared.startsWith("5 already have their view, in Views (Coordination) > 03-Coordination > "), shared);
assert.deepEqual([tag("Architecture"), why("Architecture")], ["has a view", ""]);
assert.equal(box("Architecture").getAttribute("aria-label"), "Architecture, open. Has a view: 3D WORKSET - Architecture.");
assert.equal(box("Architecture").getAttribute("aria-describedby"), null, "no long description on each row");
assert.equal(counts(), "0 checked · 5 have a view");
assert.deepEqual([note(), label()], ["Every workset already has its view. To make new ones, change the text before each name.", "Create views"]);
assert.ok(locked(run())); assert.ok(locked($("btn-check"))); assert.ok(!shown("example"));
tap(filter("new")); await flush();
assert.equal(words("empty"), note(), "the same sentence as the foot");
assert.deepEqual(names(), []);
''', query="done")

    def test_one_that_is_there_says_where(self):
        self.run_page(r'''
await control("add_view", "3D WORKSET - Links");
await open();
assert.ok(why("Links").startsWith("Already has its view, in Views (Coordination) > "), why("Links"));
assert.equal(box("Links").getAttribute("aria-label"), "Links, closed. Has a view: 3D WORKSET - Links.");
assert.ok(!shown("shared"));
assert.equal(box("Links").getAttribute("aria-describedby"), row("Links").querySelector(".v3-why").id);
assert.equal(counts(), "0 checked · 4 without a view · 1 has a view");
assert.ok(usable("Architecture")); assert.ok(!usable("Links"));
tap(box("Links")); await flush();
assert.ok(!box("Links").checked); nothingWaits("preview");
''')

    def test_two_hundred_rows_are_one_tab_stop(self):
        self.run_page(r'''
await open();
assert.equal(names().length, 200);
assert.equal(stops().length, 1);
assert.equal(counts(), "0 of 200 checked");
await checkShown();
assert.equal(counts(), "200 of 200 checked");
assert.equal(label(), "Create 200 views");
''', query="many")

    def test_a_project_that_can_not_be_read_can_be_tried_again(self):
        self.run_page(r'''
window.ToolMotion.toggle(); await flush();
await fail("init_data", "Revit is busy with this project.");
assert.equal(label(), "Try again");
assert.ok(!locked(run())); assert.ok(problem());
assert.equal(note(), "The project can't be read: Revit is busy with this project. Press Try again.");
assert.equal(state(), "Project not read");
assert.ok(reported()[0].includes("init_data failed"));
tap(run()); await settle();
assert.equal(names().length, 5);
assert.equal(label(), "Create views");
''')


@unittest.skipUnless(NODE, "Node required")
class CheckingTests(NodeCase):
    def test_what_preview_is_sent_and_what_the_button_says(self):
        self.run_page(r'''
await open();
await check("Links", "Architecture");
const state_ = last("preview").kwargs.state;
assert.deepEqual(state_.checked, ["workset-1", "workset-5"], "in the order of the list");
assert.equal(state_.prefix, "3D WORKSET - ");
assert.equal(state_.type, value("type", "02 - 3D View Coordination"));
assert.equal(state_.folder, value("folder", "03-Coordination / 03-Coordination 3D"));
assert.equal(label(), "Create 2 views");
assert.ok(!locked(run()));
assert.equal(note(), "Creates 3D views for Architecture and Links. A closed workset's view stays empty until you open the workset.");
assert.equal(state(), "Ready");
assert.equal(counts(), "2 of 5 checked");
assert.ok(spoken.includes("2 checked"));
await check("Links");
assert.equal(label(), "Create 1 view");
assert.equal(note(), "Creates a 3D view for Architecture. Undo in Revit takes back one view at a time.");
await check("Links");
await check("Architecture");
assert.equal(note(), "Creates a 3D view for Links. The view stays empty until you open the workset.");
await check("Interiors", "Möbel", "Shared Levels and Grids");
assert.ok(note().startsWith("Creates 3D views for 4 worksets."), note());
''')

    def test_the_undo_sentence_is_not_announced_again_and_again(self):
        self.run_page(r'''
await open(); await check("Architecture"); await rest();
const before = spoken.length;
await check("Interiors"); await rest();
assert.ok(!spoken.slice(before).some(words => words.includes("Undo in Revit")), spoken.slice(before));
''')

    def test_the_two_buttons_only_count_for_what_is_shown(self):
        self.run_page(r'''
await open();
assert.ok(locked($("btn-uncheck"))); assert.ok(!locked($("btn-check")));
type($("search"), "in"); await flush();
assert.deepEqual(names(), ["Interiors", "Links"]);
await checkShown();
assert.deepEqual(checkedNames(), ["Interiors", "Links"]);
assert.ok(locked($("btn-check")));
type($("search"), "links"); await flush();
assert.equal(counts(), "2 of 5 checked · 1 found · 1 checked not shown");
await act($("btn-uncheck"));
assert.deepEqual(checkedNames(), ["Interiors"]);
type($("search"), ""); await flush();
await act($("btn-uncheck"));
assert.deepEqual(checkedNames(), []);
tap(filter("closed")); await flush();
assert.deepEqual(names(), ["Links"]);
await checkShown();
assert.deepEqual(checkedNames(), ["Links"]);
''')

    def test_the_filters_and_their_empty_states(self):
        self.run_page(r'''
await open();
tap(filter("checked")); await flush();
assert.equal(words("empty"), "Nothing is checked.");
assert.deepEqual(names(), []);
assert.ok(locked($("btn-check")));
tap(filter("open")); await flush();
assert.deepEqual(names(), ["Architecture", "Interiors", "Möbel", "Shared Levels and Grids"]);
assert.equal(counts(), "0 of 5 checked · 4 shown");
tap(filter("all")); await flush();
await check("Architecture");
tap(filter("checked")); await flush();
assert.deepEqual(names(), ["Architecture"]);
await check("Architecture");
assert.deepEqual(names(), ["Architecture"], "it stays until the filter is chosen again");
tap(filter("all")); tap(filter("checked")); await flush();
assert.deepEqual(names(), []);
await rest();
assert.ok(spoken.includes("0 shown"));
''')

    def test_a_search_without_a_hit_and_what_it_says(self):
        self.run_page(r'''
await open();
type($("search"), "arch 3d"); await flush();
assert.deepEqual(names(), ["Architecture"], "in the names and the view names");
await wait(500);
assert.equal(spoken[spoken.length - 1], "1 found");
type($("search"), "zzz"); await flush();
assert.equal(words("empty"), "No workset matches. Try fewer letters.");
assert.ok(!shown("list"));
await wait(500);
assert.equal(spoken[spoken.length - 1], "Nothing found.");
tap(filter("checked")); await flush();
assert.equal(words("empty"), "Nothing is checked.");
''')

    def test_the_list_by_keyboard_and_a_range(self):
        self.run_page(r'''
await open();
box("Architecture").focus();
key(active(), "ArrowDown"); assert.equal(active(), box("Interiors")); assert.deepEqual(stops(), ["Interiors"]);
key(active(), "End"); assert.equal(active(), box("Shared Levels and Grids"));
key(active(), "ArrowDown"); assert.equal(active(), box("Shared Levels and Grids"));
key(active(), "Home"); assert.equal(active(), box("Architecture"));
key(active(), "ArrowUp"); assert.equal(active(), box("Architecture"));
key(active(), " "); await settle();
assert.deepEqual(checkedNames(), ["Architecture"]);
key(active(), "ArrowDown"); key(active(), "ArrowDown"); key(active(), "ArrowDown");
key(active(), " ", {shiftKey: true}); await settle();
assert.deepEqual(checkedNames(), ["Architecture", "Interiors", "Links", "Möbel"]);
assert.equal(spoken.filter(w => w === "4 checked").length, 1);
// Shift with a click does the same, from the last one that was checked alone.
await act(box("Shared Levels and Grids"));
await act(box("Interiors"), {shiftKey: true});
assert.deepEqual(checkedNames(), ["Architecture"].concat([]), "a range that unchecks, up to the anchor");
''')

    def test_page_up_and_page_down_move_ten_rows(self):
        self.run_page(r'''
await open();
const all = names();
box(all[0]).focus();
key(active(), "PageDown"); assert.equal(active(), box(all[10])); assert.deepEqual(stops(), [all[10]]);
key(active(), "PageDown"); assert.equal(active(), box(all[20]));
key(active(), "PageUp"); assert.equal(active(), box(all[10]));
key(active(), "PageUp"); key(active(), "PageUp"); assert.equal(active(), box(all[0]));
key(active(), "End"); key(active(), "PageDown"); assert.equal(active(), box(all[199]));
''', query="many")

    def test_a_range_passes_over_what_can_not_be_checked(self):
        self.run_page(r'''
await control("add_view", "3D WORKSET - Links");
await open();
await act(box("Architecture"));
await act(box("Shared Levels and Grids"), {shiftKey: true});
assert.deepEqual(checkedNames(), ["Architecture", "Interiors", "Möbel", "Shared Levels and Grids"]);
assert.equal(label(), "Create 4 views");
''')

    def test_a_held_space_key_checks_once(self):
        self.run_page(r'''
await open();
box("Architecture").focus();
const event = key(active(), " ", {repeat: true});
assert.ok(event.defaultPrevented);
assert.deepEqual(checkedNames(), []);
''')


@unittest.skipUnless(NODE, "Node required")
class PrefixTests(NodeCase):
    def test_typing_updates_the_names_at_once_and_asks_once_it_rests(self):
        self.run_page(r'''
await open(); await check("Architecture");
const asks = sent("preview").length;
type($("prefix"), "A"); type($("prefix"), "AB "); await flush();
assert.equal(view("Interiors"), "AB Interiors");
assert.equal(words("example"), "Example: AB Architecture");
assert.equal(sent("preview").length, asks);
await wait(299); assert.equal(sent("preview").length, asks);
await wait(1); assert.equal(sent("preview").length, asks + 1);
assert.equal(last("preview").kwargs.state.prefix, "AB ");
await settle();
assert.equal(label(), "Create 1 view");
type($("prefix"), "C "); key($("prefix"), "Enter");
assert.equal(sent("preview").length, asks + 2, "Enter sends it now");
await settle();
assert.equal($("prefix").value, "C ", "what is typed is not written over");
''')

    def test_a_prefix_that_revit_will_not_take_is_said_once(self):
        self.run_page(r'''
await open(); await check("Architecture");
type($("prefix"), "A: "); await rest();
assert.ok(words("prefix-problem").startsWith("Revit names can't have any of these:"));
assert.equal($("prefix").getAttribute("aria-invalid"), "true");
for (const name of names()) { assert.equal(why(name), ""); assert.equal(tag(name), ""); assert.ok(!usable(name)); }
assert.ok(!shown("shared")); assert.ok(!shown("example"));
assert.equal(state(), "Can't create yet");
assert.equal(counts(), "1 of 5 checked", "what is checked, not what can be made");
assert.ok(box("Architecture").checked, "the check is still to be seen");
assert.ok(!box("Interiors").checked);
assert.equal(row("Architecture").getAttribute("data-can"), "later", "a locked box, not a dash");
assert.equal(box("Architecture").getAttribute("aria-label"), "Architecture, open. No view until the text before the name is changed.");
assert.equal(box("Architecture").getAttribute("aria-describedby"), null);
tap(box("Architecture")); await flush(); assert.ok(box("Architecture").checked, "locked");
assert.equal(note(), "Revit won't take these names. Change the text before each name.");
assert.ok(problem()); assert.ok(locked(run())); assert.equal(label(), "Create views");
assert.ok(shown("btn-goto"));
tap(filter("checked")); await flush();
assert.deepEqual(names(), ["Architecture"], "Checked shows what looks checked");
tap(filter("all")); await flush();
$("search").focus();
tap($("btn-goto")); assert.equal(active(), $("prefix"));
$("search").focus();
await esc();
assert.ok(asked().startsWith("Close without creating? You checked 1 workset."), "the check isn't lost without a word");
await answerDialog("Keep working");
type($("prefix"), "3D WORKSET - "); await rest();
assert.ok(!shown("prefix-problem")); assert.deepEqual(checkedNames(), ["Architecture"], "the check was kept");
assert.equal(label(), "Create 1 view");
''')

    def test_with_a_bad_text_the_reason_is_announced_first(self):
        self.run_page(r'''
await open(); await check("Architecture"); await rest();
type($("prefix"), "A: "); await rest(); await wait(600);
const heard = spoken[spoken.length - 1];
assert.ok(heard.startsWith("Revit names can't have any of these:"), heard);
assert.ok(heard.endsWith(" Change the text before each name."), heard);
spoken.length = 0;
tap(run()); await flush();
assert.equal(spoken[spoken.length - 1], heard);
''')

    def test_names_that_are_the_same_are_not_the_prefix(self):
        self.run_page(r'''
await control("rename", "Level 2", "level 1");
await control("add_box", "LEVEL 1");
await open();
assert.ok(!shown("prefix-problem"));
assert.equal(why("Level 1"), "");
assert.equal(tag("Level 1"), "can't get one");
assert.equal(words("shared"), "3 can't get a view. Another scope box would give its view the same name.");
assert.ok(usable("Core"));
''', tool="box")

    def test_with_more_than_one_reason_for_a_dash_a_row_says_its_own(self):
        self.run_page(r'''
await control("rename", "Level 2", "level 1");
await control("add_view", "3D SCOPE BOX - Core");
await open();
assert.equal(why("Level 1"), "Another scope box would give its view the same name.");
assert.equal(tag("Level 1"), "");
assert.ok(why("Core").startsWith("Already has its view, in "));
assert.ok(!shown("shared"));
assert.equal(box("Level 1").getAttribute("aria-describedby"), row("Level 1").querySelector(".v3-why").id, "not said above, so it is the description");
assert.ok(box("Level 1").getAttribute("aria-label").endsWith(". Can't get a view."));
''', tool="box")

    def test_a_scope_box_that_can_not_be_read_keeps_its_own_reason(self):
        self.run_page(r'''
await control("flatten", "Lobby");
await open();
assert.equal(why("Lobby"), "Revit does not say where it is.");
assert.ok(!usable("Lobby")); assert.ok(!shown("prefix-problem"));
assert.equal(row("Lobby").getAttribute("data-status"), "wrong");
type($("prefix"), "A: "); await rest();
assert.ok(words("prefix-problem").startsWith("Revit names"));
assert.equal(why("Lobby"), "Revit does not say where it is.", "its own reason stays");
assert.equal(row("Lobby").getAttribute("data-can"), "no");
assert.equal(box("Lobby").getAttribute("aria-label"), "Lobby. Can't get a view.");
assert.equal(why("Core"), "");
''', tool="box")

    def test_a_prefix_that_makes_names_that_are_there_keeps_the_checks(self):
        self.run_page(r'''
await control("add_view", "X Architecture");
await open(); await check("Architecture", "Interiors");
type($("prefix"), "X "); await rest();
assert.ok(!usable("Architecture")); assert.ok(why("Architecture").startsWith("Already has its view"));
assert.deepEqual(checkedNames(), ["Interiors"]);
assert.equal(label(), "Create 1 view");
type($("prefix"), "Y "); await rest();
assert.deepEqual(checkedNames(), ["Architecture", "Interiors"]);
assert.equal(label(), "Create 2 views");
''')


@unittest.skipUnless(NODE, "Node required")
class SettingTests(NodeCase):
    def test_the_type_and_its_template(self):
        self.run_page(r'''
await open();
await choose($("type"), value("type", "3D View"));
assert.equal(last("preview").kwargs.state.type, $("type").value);
assert.ok(!shown("type-note"));
await choose($("type"), value("type", "02 - 3D View Coordination"));
assert.ok(shown("type-note"));
''')

    def test_the_folder_and_leaving_it_to_revit(self):
        self.run_page(r'''
await open();
await choose($("folder"), value("folder", "01-Documentation / Floor Plans"));
assert.equal(last("preview").kwargs.state.folder, $("folder").value);
assert.equal(words("folder-note"), "Gives the views the View Category and View SubCategory of this folder.");
assert.ok(spoken.includes(words("folder-note")), "choosing a folder says the note under it");
assert.ok(words("chosen-words").endsWith("Folder: 01-Documentation / Floor Plans."), words("chosen-words"));
spoken.length = 0;
await choose($("folder"), "");
assert.equal(spoken[0], words("folder-note"));
assert.ok(words("chosen-words").endsWith("Folder: left to Revit."), words("chosen-words"));
assert.equal(last("preview").kwargs.state.folder, "");
assert.equal(words("folder-note"), "Sets no View Category or View SubCategory, so the views may be listed under ???.");
''')

    def test_change_settings_brings_them_into_view(self):
        self.run_page(r'''
narrow(); await open();
tap($("btn-settings"));
assert.equal(active(), $("prefix"));
assert.equal($("step-name").scrolled.block, "start");
''')

    def test_a_project_without_a_3d_view_type(self):
        self.run_page(r'''
await control("no_types");
await open();
assert.ok(!shown("type"));
assert.equal(words("type-problem"), "This project has no 3D view type. Make one in Revit first.");
assert.equal(note(), "This project has no 3D view type. Make one in Revit first.");
assert.ok(problem());
await checkShown();
assert.ok(locked(run()));
''')


@unittest.skipUnless(NODE, "Node required")
class TravelTests(NodeCase):
    def test_a_late_answer_is_dropped(self):
        self.run_page(r'''
await open();
tap(box("Architecture")); const first = waiting("preview"), old = await hear(first);
tap(box("Interiors")); const second = sent("preview")[sent("preview").length - 1];
await deliver(second);
assert.equal(label(), "Create 2 views");
await give(first, old);
assert.equal(label(), "Create 2 views");
assert.equal(note().includes("Interiors"), true, note());
''')

    def test_a_slow_preview_says_so_and_a_press_meanwhile_does_not_run(self):
        self.run_page(r'''
await open(); await check("Architecture");
tap(box("Interiors"));
assert.equal(label(), "Create 2 views", "what is checked, at once");
assert.ok(locked(run()));
await wait(400);
assert.equal(note(), "Updating the list…"); assert.equal(state(), "Updating…");
tap(run()); await flush();
assert.equal(note(), "The list is updating. Look at it, then press the button again.");
nothingWaits("apply");
await serve("preview");
assert.equal(note(), "Look at the list, then press again. Creates 3D views for Architecture and Interiors.");
nothingWaits("apply");
''')

    def test_an_old_list_is_read_again_and_the_choices_stay(self):
        self.run_page(r'''
await open(); await check("Architecture", "Links");
await choose($("type"), value("type", "3D View"));
await choose($("folder"), "");
type($("prefix"), "Q "); await rest();
await control("delete", "Links");
await control("add_view", "Q Interiors");
tap(box("Möbel")); await settle();
assert.ok(sent("init_data").length === 2, "old: asked again");
assert.deepEqual(names(), ["Architecture", "Interiors", "Möbel", "Shared Levels and Grids"]);
assert.deepEqual(checkedNames(), ["Architecture", "Möbel"]);
assert.equal($("prefix").value, "Q ");
assert.equal($("type").value, value("type", "3D View"));
assert.equal($("folder").value, "");
assert.equal(words("notice"), "Links is no longer in the project.");
assert.ok(spoken.includes("Links is no longer in the project."));
assert.ok(!usable("Interiors"));
await check("Möbel");
assert.ok(!shown("notice"));
''')

    def test_a_type_that_is_gone_gives_way(self):
        self.run_page(r'''
await open(); await choose($("type"), value("type", "Presentation 3D"));
await control("drop_type", "Presentation 3D");
tap(box("Architecture")); await settle();
assert.equal($("type").value, value("type", "02 - 3D View Coordination"));
assert.ok(words("notice").includes("The 3D view type you chose is gone."));
''')

    def test_a_preview_that_fails_can_be_tried_again(self):
        self.run_page(r'''
await open(); await check("Architecture");
tap(box("Interiors")); await fail("preview", "Another project is active in Revit.");
assert.equal(label(), "Try again"); assert.ok(!locked(run()));
assert.equal(note(), "The list can't be checked: Another project is active in Revit. Press Try again.");
assert.equal(words("list-problem"), "The list is not current.");
assert.equal(state(), "List not current"); assert.ok(problem());
tap(run()); await settle();
assert.equal(label(), "Create 2 views"); assert.ok(!shown("list-problem"));
''')

    def test_coming_back_from_revit_shows_what_is_there_now(self):
        self.run_page(r'''
await open(); await check("Architecture");
await control("add_view", "3D WORKSET - Architecture");
await comeBack();
assert.ok(!usable("Architecture"));
assert.equal(label(), "Create views");
const asks = sent("preview").length;
windowEvent("focus"); await settle();
assert.equal(sent("preview").length, asks, "without a blur, nothing is asked");
await control("rename", "Interiors", "Inner");
await comeBack();
assert.ok(row("Inner"));
''')

    def test_a_press_while_it_looks_again_is_carried_out_when_nothing_changed(self):
        self.run_page(r'''
await open(); await check("Architecture");
windowEvent("blur"); windowEvent("focus");
tap(run()); await flush();
assert.equal(note(), "Looking at the project again. If nothing has changed, the views are made.");
await serve("preview");
assert.ok(waiting("apply"));
''')

    def test_a_press_while_it_looks_again_does_not_run_what_changed(self):
        self.run_page(r'''
await open(); await check("Architecture", "Interiors");
await control("add_view", "3D WORKSET - Architecture");
windowEvent("blur"); windowEvent("focus");
tap(run()); await flush();
await settle();
nothingWaits("apply");
assert.equal(label(), "Create 1 view");
''')


@unittest.skipUnless(NODE, "Node required")
class RunTests(NodeCase):
    def test_a_run_goes_view_by_view(self):
        self.run_page(r'''
await open(); await check("Architecture", "Interiors", "Möbel");
await act(filter("closed"));
tap(filter("all")); await flush();
tap(run());
assert.deepEqual(last("apply").kwargs, {revision: model.revision}, "for the list on screen");
assert.equal(label(), "Stop"); assert.ok(!locked(run()));
assert.ok($("main-body").inert); assert.equal(body(), "submitting");
assert.equal(state(), "Creating in Revit…");
assert.ok(!shown("apply-icon"));
await serve("apply");
await onward();
assert.equal(note(), "Making 3D WORKSET - Architecture (1 of 3)");
assert.deepEqual([$("progress").value, $("progress").max, shown("progress")], [0, 3, true]);
assert.ok(spoken.includes("Making 3 views."));
await onward();
assert.equal(note(), "Making 3D WORKSET - Interiors (2 of 3)");
await work();
assert.equal(label(), "Create views"); assert.ok(!$("main-body").inert);
assert.equal(reportTitle(), "Done");
assert.deepEqual(reportLines().slice(0, 2), ["Made 3 views.", "They are in Views (Coordination) > 03-Coordination > 03-Coordination 3D > 02 - 3D View Coordination."]);
assert.equal(await control("views_made", "3D WORKSET - "), 3);
assert.equal(state(), "Done"); assert.equal(body(), "done");
assert.ok(!shown("progress"));
assert.deepEqual(checkedNames(), []);
assert.equal(sent("init_data").length, 2);
assert.equal(active(), $("search"), "two panes: the list, never the button");
assert.ok(spoken.includes("Done. Made 3 views."));
assert.ok(!usable("Architecture"));
''')

    def test_the_settings_stay_after_a_run(self):
        self.run_page(r'''
await open();
type($("prefix"), "Q "); await rest();
await choose($("type"), value("type", "3D View"));
await choose($("folder"), "");
await check("Architecture");
await runAll();
assert.equal($("prefix").value, "Q "); assert.equal($("type").value, value("type", "3D View")); assert.equal($("folder").value, "");
''')

    def test_in_one_column_the_focus_goes_to_the_report(self):
        self.run_page(r'''
narrow(); await open(); await check("Architecture");
await runAll();
assert.equal(active(), $("report"));
''')

    def test_stop_waits_for_the_view_that_is_being_made(self):
        self.run_page(r'''
await open(); await checkShown();
tap(run()); await serve("apply");
await onward(); await onward();
tap(run()); await flush();
assert.equal(note(), "Stopping…"); assert.equal(state(), "Stopping…");
assert.ok(locked(run())); assert.equal(label(), "Stop");
assert.ok(spoken.includes("Stopping."));
tap(run()); await flush();
assert.equal(sent("stop").length, 1);
await work();
assert.equal(reportTitle(), "Stopped");
assert.ok(reportText().includes("Made 1 of 5 views."));
assert.ok(reportText().includes("Not tried yet"), reportText());
assert.ok(reportText().includes("3D WORKSET - Interiors"));
assert.equal(active(), $("report"));
assert.equal(state(), "Stopped");
assert.deepEqual(checkedNames(), ["Interiors", "Links", "Möbel", "Shared Levels and Grids"]);
// A press meant for Stop, just as the run ends, starts nothing.
tap(run()); await flush();
assert.equal(sent("apply").length, 1);
await wait(1000);
assert.ok(!locked(run()));
assert.equal(note(), "Creates the 3D views that are left, for 4 worksets. A closed workset's view stays empty until you open the workset.");
''')

    def test_some_are_refused(self):
        self.run_page(r'''
await open(); await checkShown();
await control("refuse", "3D WORKSET - Links", "3D WORKSET - Möbel");
await runAll();
assert.equal(reportTitle(), "Done, but not all of it");
assert.ok(reportText().includes("Made 3 of 5 views."));
assert.ok(reportText().includes("Not made (2)"), reportText());
assert.equal(reportText().split("Revit refused: ").length, 2, "one sentence for both");
assert.ok(reportText().includes("3D WORKSET - Links, 3D WORKSET - Möbel"));
assert.equal(active(), $("report"));
assert.deepEqual(checkedNames(), ["Links", "Möbel"]);
assert.equal(body(), "partial"); assert.equal(state(), "Partly done");
assert.ok(note().startsWith("Tries again to create 3D views for Links and Möbel."), note());
assert.ok(sentences(note()) <= 2, note());
assert.ok(spoken.some(w => w.includes("2 views not made, listed in the report.")));
''')

    def test_one_that_is_refused_is_named_with_why(self):
        self.run_page(r'''
await open(); await check("Links", "Architecture");
await control("refuse", "3D WORKSET - Links");
await runAll();
assert.ok(reportText().includes("Not made (1)"), reportText());
assert.ok(reportText().includes("3D WORKSET - Links"));
assert.ok(note().startsWith("Tries again to create a 3D view for Links."), note());
''')

    def test_all_are_refused(self):
        self.run_page(r'''
await open(); await checkShown();
await runAll();
assert.equal(reportTitle(), "No view was made");
assert.ok(!reportText().includes("No view was made"), "the title says it");
assert.equal(state(), "Not made"); assert.equal(body(), "failure");
assert.equal(active(), $("report"));
assert.equal(label(), "Create 5 views");
assert.ok(note().startsWith("Tries again to create 3D views for 5 worksets."), note());
''', query="fails")

    def test_unsure_is_serious(self):
        self.run_page(r'''
await open(); await check("Architecture", "Interiors");
await control("refuse", "3D WORKSET - Architecture");
await control("unsure");
await runAll();
assert.equal(reportTitle(), "Check the project");
assert.equal($("report").getAttribute("data-tone"), "danger");
assert.ok(reportText().includes("Revit did not confirm"), reportText());
assert.ok(reportText().includes("Not tried yet"));
assert.equal(state(), "Look at the project");
''')

    def test_a_run_that_can_not_go_on_says_why(self):
        self.run_page(r'''
await open(); await checkShown();
tap(run()); await serve("apply");
await onward(); await onward();
await control("away", true);
for (const event of await control("step")) await happen(event);
await control("away", false);
await settle();
assert.equal(reportTitle(), "Done, but not all of it");
assert.ok(reportText().includes("Another project is active in Revit."), reportText());
assert.ok(reportText().includes("Not tried yet"));
''')

    def test_notes_are_listed(self):
        self.run_page(r'''
await open(); await checkShown();
await control("leave_out");
await runAll();
assert.ok(reportText().includes("5 views"), reportText());
assert.equal(reportText().split("The Project Browser leaves this view out now").length, 2);
assert.equal(active(), $("report"), "a note is worth reading");
''')

    def test_where_the_views_are_is_said_for_each_folder(self):
        self.run_page(r'''
await open(); await check("Architecture");
const done = {status: "success", summary: "Made 2 views", why: "", left: [], rows: [
  {id: "a", name: "View A", reason: "", note: "", where: "Views > 1 > 3D View"},
  {id: "b", name: "View B", reason: "", note: "", where: "Views > 2 > 3D View"}]};
tap(run()); await serve("apply");
await happen({event: "views_finished", data: done});
await settle();
assert.ok(reportText().includes("Where they are"));
assert.ok(reportText().includes("Views > 1 > 3D View: View A"));
assert.ok(reportText().includes("Views > 2 > 3D View: View B"));
''')

    def test_the_report_says_where_straight_after_the_summary(self):
        self.run_page(r'''
await open(); await checkShown();
await control("refuse", "3D WORKSET - Links", "3D WORKSET - Möbel");
await runAll();
const lines = reportLines();
assert.equal(lines[0], "Made 3 of 5 views.");
assert.ok(lines[1].startsWith("They are in Views (Coordination) > "), lines[1]);
assert.ok(lines[2].startsWith("Not made (2)"), lines[2]);
assert.equal(lines[lines.length - 1], "Undo in Revit takes back one view at a time.");
tap($("btn-copy")); await flush();
assert.ok(copied.includes("\nNot made (2)\n"), copied);
''')

    def test_a_report_of_something_that_may_be_left(self):
        self.run_page(r'''
await open(); await checkShown();
tap(run()); await serve("apply");
await happen({event: "views_finished", data: {status: "unsure", summary: "Made 1 of 5 views", why: "Revit did not confirm that the view is gone.",
  rows: [{id: "workset-1", name: "View A", reason: "", note: "", where: "Views > 3D"}, {id: "workset-2", name: "View B", reason: "Something of this view may be left.", note: "", where: ""}],
  left: [{id: "workset-3", name: "View C"}]}});
await settle();
assert.equal(reportTitle(), "Check the project");
assert.equal($("report").getAttribute("data-tone"), "danger");
const lines = reportLines();
assert.deepEqual(lines.slice(0, 3), ["Made 1 of 5 views.", "It is in Views > 3D.", "Revit did not confirm that the view is gone."]);
assert.ok(lines[3].startsWith("Not made (1)"), lines[3]);
assert.ok(lines[4].startsWith("Not tried yet"), lines[4]);
assert.equal(lines[5], "Undo in Revit takes back one view at a time.");
''')

    def test_a_view_that_the_project_browser_leaves_out_has_no_place(self):
        self.run_page(r'''
await open(); await check("Architecture", "Interiors");
tap(run()); await serve("apply");
await happen({event: "views_finished", data: {status: "success", summary: "Made 2 views", why: "", left: [], rows: [
  {id: "workset-1", name: "View A", reason: "", note: "", where: "Views > 3D"}, {id: "workset-2", name: "View B", reason: "", note: "Left out.", where: ""}]}});
await settle();
assert.ok(reportLines().includes("1 view is in Views > 3D."), reportText());
''')

    def test_the_undo_sentence_moves_to_the_report_after_the_first_run(self):
        self.run_page(r'''
await open(); await check("Architecture");
assert.ok(note().includes("Undo in Revit"));
await runAll();
assert.ok(reportText().includes("Undo in Revit takes back one view at a time."));
await check("Interiors");
assert.equal(note(), "Creates a 3D view for Interiors.");
tap($("btn-dismiss")); await flush();
assert.ok(!note().includes("Undo"));
''')

    def test_the_list_says_the_path_only_while_no_report_has_it(self):
        self.run_page(r'''
await open(); await checkShown();
await runAll();
assert.equal(words("shared"), "5 already have their view.");
tap($("btn-dismiss")); await flush();
assert.ok(words("shared").startsWith("5 already have their view, in Views (Coordination) > "), words("shared"));
''')

    def test_a_press_in_the_second_after_a_run_says_one_moment(self):
        self.run_page(r'''
await open(); await check("Architecture");
tap(run()); await settle(); await work();
spoken.length = 0;
tap(run()); await flush();
assert.deepEqual(spoken, ["One moment."]);
assert.equal(sent("apply").length, 1);
''')

    def test_a_long_list_keeps_its_rows_and_its_place(self):
        self.run_page(r'''
measured(); await open(); await check("Architecture");
const kept = row("Links");
$("list").scrollTop = 120;
await runAll();
assert.strictEqual(row("Links"), kept, "painted again, not built again");
assert.equal($("list").scrollTop, 120);
''')
        # Rows above the first in view leave the list: it stays where it is.
        self.run_page(r'''
measured(); await open(); await check("Architecture");
tap(filter("new")); await flush();
$("list").scrollTop = 60;                         // Interiors is first in view, 10 px of it out of sight
await runAll();
assert.deepEqual(names(), ["Interiors", "Links", "Möbel", "Shared Levels and Grids"]);
assert.equal($("list").scrollTop, 10);
''')
        # Other rows than before are built again, and the first in view stays.
        self.run_page(r'''
measured(); await open();
const kept = row("Links");
$("list").scrollTop = 120;                        // Links is first in view, 20 px of it out of sight
await control("delete", "Architecture");
await comeBack();
assert.notStrictEqual(row("Links"), kept);
assert.equal($("list").scrollTop, 70);
''')
        # The first in view is gone: the next one takes its place.
        self.run_page(r'''
measured(); await open();
$("list").scrollTop = 120;
await control("delete", "Links");
await comeBack();
assert.equal($("list").scrollTop, 120, "Möbel is where Links was");
''')

    def test_a_changed_project_is_not_an_error(self):
        self.run_page(r'''
await open(); await check("Architecture", "Interiors");
await control("rename", "Architecture", "Arch");
tap(run()); await settle();
assert.equal(await control("views_made", "3D WORKSET - "), 0);
assert.equal(reportTitle(), "Nothing was made");
assert.ok(reportText().includes("The project changed since you looked at the list. Look at the list, then press the button again."));
assert.ok(reportText().includes("Architecture: It is called Arch now."), reportText());
assert.equal(body(), "ready"); assert.ok(!problem());
assert.equal(state(), "Project changed");
assert.ok(row("Arch"));
assert.deepEqual(checkedNames(), ["Arch", "Interiors"], "the check goes with its workset");
assert.equal(active(), $("report"));
assert.ok(!$("main-body").inert);
''')

    def test_an_error_from_apply(self):
        self.run_page(r'''
await open(); await check("Architecture");
tap(run()); await fail("apply", "The list has changed. Look at it again, then press the button.");
assert.equal(reportTitle(), "No view was made");
assert.ok(reportText().includes("The list has changed."));
assert.ok(!$("main-body").inert); assert.equal(state(), "Not made");
await settle();
assert.equal(label(), "Create 1 view");
assert.ok(reported().some(m => m.includes("apply failed")));
''')

    def test_the_report_can_be_copied_and_closed(self):
        self.run_page(r'''
await open(); await check("Architecture");
await runAll();
tap($("btn-copy")); await flush();
assert.ok(copied.startsWith("3D by Workset\nHarbor Library\nDone\nMade 1 view.\nIt is in Views (Coordination) > "), copied);
assert.ok(copied.includes("3D WORKSET - Architecture (Views (Coordination) > "), copied);
assert.ok(spoken.includes("Report copied."));
$("btn-dismiss").focus();
tap($("btn-dismiss"));
assert.ok(!shown("report")); assert.equal(active(), $("search"));
''')

    def test_the_rows_that_were_made_fade_once_and_not_without_motion(self):
        self.run_page(r'''
await serve("init_data"); await serve("preview");
await check("Architecture", "Interiors");
animations.length = 0;
await runAll();
assert.deepEqual(animations.map(a => a.el.querySelector(".v3-name").textContent), ["Architecture", "Interiors"]);
''')
        self.run_page(r'''
await open(); await check("Architecture"); animations.length = 0;
await runAll();
assert.equal(animations.length, 0);
''')


@unittest.skipUnless(NODE, "Node required")
class ClosingTests(NodeCase):
    def test_closing_when_idle(self):
        self.run_page(r'''
await open(); await check("Architecture");
await windowX();
assert.ok(await control("closed"));
''')
        self.run_page(r'''
await open(); await act($("btn-close"));
assert.ok(await control("closed"));
''')

    def test_closing_during_a_run_asks_first(self):
        self.run_page(r'''
await open(); await checkShown();
tap(run()); await serve("apply"); await onward();
await windowX();
assert.ok(asked().startsWith("Stop and close?"), asked());
await answerDialog("Keep going");
assert.ok(!dialog()); assert.ok(!await control("closed"));
assert.equal(sent("stop").length, 0);
await act($("btn-close"));
await answerDialog("Stop and close");
assert.equal(sent("stop").length, 1);
assert.ok(note().endsWith(" The window closes then."), note());
await work();
assert.ok(await control("closed"));
''')

    def test_closing_still_closes_when_nothing_was_made_after_all(self):
        for body in (r'''
await open(); await check("Architecture");
await control("rename", "Architecture", "Arch");
tap(run());
windowEvent(NS + ":close-request", {cancelable: true}); await flush();
tap(dialog().querySelectorAll("button").find(b => b.textContent === "Stop and close")); await flush();
await settle();
assert.ok(await control("closed"));
''', r'''
await open(); await check("Architecture");
tap(run());
windowEvent(NS + ":close-request", {cancelable: true}); await flush();
tap(dialog().querySelectorAll("button").find(b => b.textContent === "Stop and close")); await flush();
await fail("apply", "The list has changed.");
await settle();
assert.ok(await control("closed"));
'''):
            self.run_page(body)

    def test_a_run_that_ends_while_the_question_is_open(self):
        self.run_page(r'''
await open(); await check("Architecture");
tap(run()); await serve("apply");
await windowX();
await work();
assert.equal(reportTitle(), "Done");
await answerDialog("Keep going");
assert.equal(active(), $("report"), "not the button");
''')
        self.run_page(r'''
await open(); await check("Architecture");
tap(run()); await serve("apply");
await windowX();
await work();
await answerDialog("Stop and close");
assert.ok(await control("closed"));
''')


@unittest.skipUnless(NODE, "Node required")
class EscapeAndMotionTests(NodeCase):
    def test_escape_lets_go_of_one_thing_at_a_time(self):
        self.run_page(r'''
await open(); await check("Architecture");
await runAll();
type($("search"), "a"); $("search").focus(); await flush();
await esc();
assert.equal($("search").value, ""); assert.ok(!await control("closed"));
$("btn-copy").focus(); await esc();
assert.ok(!shown("report")); assert.equal(active(), $("search"));
await check("Interiors");
await esc();
assert.ok(asked().startsWith("Close without creating? You checked 1 workset."), asked());
await answerDialog("Keep working");
assert.ok(!await control("closed"));
await esc(); await answerDialog("Close");
assert.ok(await control("closed"));
''')

    def test_escape_with_nothing_to_lose_closes(self):
        self.run_page(r'''
await open(); await esc();
assert.ok(await control("closed"));
''')

    def test_escape_during_a_run_asks(self):
        self.run_page(r'''
await open(); await check("Architecture");
tap(run()); await serve("apply");
await esc();
assert.ok(asked().startsWith("Stop and close?"));
''')

    def test_the_motion_switch(self):
        self.run_page(r'''
await settle();
assert.equal($("motion-label").textContent, "Motion on");
tap($("btn-motion"));
assert.equal($("motion-label").textContent, "Motion off");
assert.equal(document.body.getAttribute("data-motion"), "off");
''')


@unittest.skipUnless(NODE, "Node required")
class BrokenPageTests(NodeCase):
    def test_a_script_error_stops_the_page(self):
        self.run_page(r'''
await open(); await check("Architecture");
windowEvent("error", {message: "boom"}); await flush();
assert.equal(state(), "Stopped");
assert.equal(note(), "The page stopped working, so nothing can be made. Close this window and run the tool again.");
assert.ok(locked(run())); assert.ok($("main-body").inert); assert.equal(active(), $("btn-close"));
assert.ok(spoken.includes(note()));
assert.ok(reported().includes("boom"));
await windowX();
assert.ok(await control("closed"));
''')

    def test_a_page_that_breaks_during_a_run_asks_revit_to_stop(self):
        self.run_page(r'''
await open(); await checkShown();
tap(run()); await serve("apply"); await onward(); await onward();
windowEvent("error", {message: "boom"}); await flush();
assert.ok(note().startsWith("The page stopped working while Revit was making views, so Revit was asked to stop"), note());
assert.equal(sent("stop").length, 1);
assert.ok(locked(run())); assert.ok(!shown("progress"));
await work();
assert.ok(note().startsWith("Revit has finished: Made 1 of 5 views."), note());
assert.equal(await control("views_made", "3D WORKSET - "), 1);
assert.equal(active(), $("btn-close"));
''')

    def test_a_window_without_revit(self):
        self.run_page(r'''
assert.equal(note(), "This window needs Revit. Run 3D by Workset from its button.");
assert.equal(state(), "Stopped");
''', before="window.chrome = undefined;")


if __name__ == "__main__":
    unittest.main()
