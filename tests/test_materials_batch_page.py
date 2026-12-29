"""Materials Batch's page: the generated HTML and script over a stand-in document, talking to the web kit's own bridge. The page
runs in Node, and what it asks Python is answered while it runs by the tool's real Python on the stand-in Revit and Excel, so a
change on either side of the contract shows here. The look is reviewed in a browser."""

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

from formwork_engine.adapters.materials_batch import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from formwork_engine.tokens import contrast_ratio
from tests.support.materials_batch import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "tool.js")
NODE = shutil.which("node")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


def drawing(name="bimxbert"):
    """The pattern drawer that the tool shares with Material Legend."""
    return render_template(TOOL, "../material_legend/fill-pattern.js", template_values(profile(name), TOOL))


# ---------------------------------------------------------------- what happens outside the window
def _library(host):
    return host.window.control.open.library["path"]


def _changed(host):
    host.window.control.project_is_old = True           # as Revit's DocumentChanged does


def comment(host, name, words):
    [material] = [each for each in host.doc.made if each._name == name]
    material.values["ALL_MODEL_INSTANCE_COMMENTS"] = words
    _changed(host)


def lock_library(host, yes=True):
    """Excel has the library open."""
    host.script.held.clear()
    if yes:
        host.script.held.add(_library(host))


def lock_at_commit(host):
    """Somebody opens the library while Revit writes, so that the new version can't take its place."""
    path = _library(host)
    host.doc.at_commit = lambda name: host.script.held.add(path)


def refuses(host, words):
    host.doc.failures = [("Materials Batch", ("Error", words))]


def refuses_mark(host, name):
    [material] = [each for each in host.doc.made if each._name == name]
    material.locked = True


def cannot_take_back(host, name):
    """Revit refuses a Mark, and doesn't say whether it is gone again."""
    refuses_mark(host, name)
    part = sys.modules["pyrevit"].DB.SubTransaction
    sys.modules["pyrevit"].DB.SubTransaction = type("Part", (part,), {"RollBack": lambda change: "Error"})


def away(host, yes):
    revit = sys.modules["materials_script"].revit
    if yes:
        host.was = revit.doc
        revit.doc = None
    else:
        revit.doc = host.was


def excel_fails(host, words):
    excel = host.script.excel
    excel.fails = {excel.writes + 1: OSError(words)}


def saved_view(host):
    return host.window.outside.remembered().get("view")


def remember_view(host, view):
    host.window.outside.remember({"view": view})


def closed(host):
    return host.window.closed


def material_names(host):
    return sorted(each._name for each in host.doc.all() if type(each).__name__ == "Material")


CONTROLS = {function.__name__: function for function in
            (comment, lock_library, lock_at_commit, refuses, refuses_mark, cannot_take_back, away, excel_fails, saved_view, remember_view, closed, material_names)}


# ---------------------------------------------------------------- the page in Node, Python beside it
BROWSER = r'''
window.matchMedia = () => ({matches: false, addEventListener() {}});
El.prototype.getAnimations = function () { return []; };
El.prototype.animate = () => ({cancel() {}});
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
const control = async (name, ...args) => (await ask({control: name, args})).value;
let given = null;                   // the last state the page was given
async function deliver(message, change) {
  const reply = await python(message);
  if (change) change(reply.result);
  if (reply.ok && reply.result && reply.result.revision) given = reply.result;
  await answer(message, reply.result, reply.ok ? null : reply.error);
  return reply;
}
const serve = (method, change) => deliver(waiting(method), change);
// Every call that waits, the oldest first, as the bridge answers them.
const next = () => posted.find(m => !m.answered && m.method !== "close_window");
async function settle() { while (next()) await deliver(next()); }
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
function type(el, value) { assert.ok(el, "nothing to type into"); moveFocus(el); el.value = value; dispatch(el, "input"); }
const act = async el => { tap(el); await settle(); };
function key(el, name, more) {
  assert.ok(el, "nothing to press " + name + " on");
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
const escape = () => windowEvent(NS + ":escape", {cancelable: true});
const windowX = () => windowEvent(NS + ":close-request", {cancelable: true});

const spoken = [];
const announce = window[NS + "ui"].announce;
window[NS + "ui"].announce = words => { spoken.push(words); announce(words); };
const reported = () => sent("client_error").map(m => m.kwargs.message);

const run = () => $("btn-apply"), label = () => $("apply-label").textContent, note = () => $("action-note").textContent;
const state = () => $("tool-state").textContent;
const locked = el => el.getAttribute("aria-disabled") === "true";
const problem = () => $("foot").classList.contains("problem");
const shown = id => !$(id).hidden;
const active = () => document.activeElement;

const rows = () => $("rows").children.filter(c => c.classList.contains("mb-row"));
const keys = () => rows().map(r => r.getAttribute("data-key"));
const row = key => { const found = rows().find(r => r.getAttribute("data-key") === key); assert.ok(found, "no row " + key + " in " + keys()); return found; };
const opener = key => row(key).querySelector(".mb-open");
const box = key => row(key).querySelector(".mb-rowcheck").querySelector("input");
const pill = key => row(key).querySelector(".mb-pill").textContent;
const cell = (key, field) => row(key).querySelector(".mb-cell--" + field);
const field = key => row(key).querySelector("input.mb-input");
const fieldProblem = key => { const p = row(key).querySelector(".ws-problem"); return p && !p.hidden ? p.textContent : ""; };
const why = key => { const p = row(key).querySelector(".mb-why"); return p.hidden ? "" : p.textContent; };
const revit = key => [row(key).querySelector(".mb-becomes").textContent, row(key).querySelector(".mb-now").hidden ? "" : row(key).querySelector(".mb-now").textContent];
const side = (key, name) => row(key).querySelector(".mb-" + name).querySelector(".mb-side__words").textContent;
const detail = key => row(key).querySelector(".mb-detail");
const panel = () => $("panel");
const at = name => panel().querySelector("[data-at=" + name + "]");
const panelWords = () => panel().textContent;
const chip = name => $("chips").querySelectorAll("input").find(input => input.value === name);
const chips = () => $("chips").children.filter(c => !c.hidden).map(c => c.textContent);
const options = () => panel().querySelectorAll(".mb-option");
const option = words => { const found = options().find(o => o.textContent.startsWith(words)); assert.ok(found, "no " + words + " in " + options().map(o => o.textContent)); return found; };
const dialog = () => document.querySelector(".ws-dialog");
const asked = () => { assert.ok(dialog(), "nothing is asked"); return dialog().querySelector(".ws-dialog__title").textContent + " " + dialog().querySelector(".ws-dialog__body").textContent; };
const dialogButton = words => { const found = dialog().querySelectorAll("button").find(b => b.textContent === words); assert.ok(found, "no button " + words); return found; };
const answerDialog = async words => { tap(dialogButton(words)); await flush(); await settle(); };
const radioFor = mode => $({standard: "mode-standard", custom: "mode-custom", no_graphics: "mode-none"}[mode]);
// Motion off, so that nothing is on its way while the test looks.
const open = async () => { window.ToolMotion.toggle(); await flush(); await settle(); };
let copied = "";
navigator.clipboard = {writeText: words => { copied = words; return Promise.resolve(); }};
const applyNow = async () => { tap(run()); await flush(); await settle(); };
const edit = async (which, part, words) => { tap(cell(which, part)); type(field(which), words); key(field(which), "Enter"); await settle(); };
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
            before, kit["bridge.js"], kit["tool-ui.js"], kit["motion.js"], drawing(name), files["tool.js"],
            HELPERS,
            "(async () => {", body, "})().then(() => process.exit(0), error => { console.error(error); process.exit(1); });",
        ))
        host = PreviewHost(profile(name), query)
        try:
            with tempfile.TemporaryDirectory(prefix="mb-page-") as folder:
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
                                reply = {"ok": True, "value": CONTROLS[sent["control"]](host, *sent["args"])}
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
                     "ws-actions", "ws-search", "ws-preview", "ws-menu", "/bridge.js", "/tool-ui.js", "/motion.js", "/workspace.css",
                     'src="fill-pattern.js"'):
            self.assertIn(part, page)
        for step in re.findall(r'<span class="ws-step__index"[^>]*>', page):
            self.assertIn('aria-hidden="true"', step)
        script = rendered()["tool.js"]
        self.assertNotRegex(script, r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\b(confirm|alert|prompt)\(")
        self.assertNotRegex(script, r"RegExp\(|DEPRECATED|ZZ_|=>|(?m:^\s*(const|let) )")          # no rule about names, and ES5

    def test_text_is_never_under_12px_and_colors_come_from_tokens(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            with self.subTest(profile=name):
                self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
                for size in re.findall(r"font(?:-size)?:[^;{}]*?\b(\d+(?:\.\d+)?)px", css):
                    self.assertGreaterEqual(float(size), 12, size)
                self.assertRegex(css, r"\.mb-swatch, \.mb-chip \{ forced-color-adjust: none")
                for selector in re.findall(r"^\.([\w-]+)", css, flags=re.M):
                    self.assertRegex(selector, r"^(mb|ws)(-|$)")
                self.assertNotRegex(css, r"border(-\w+)?: \d+px solid var\(--line\);[^}]*background: var\(--card\)")
            sizes = re.findall(r"--%s-font-size-[\w-]+: (\d+(?:\.\d+)?)px" % name, assets(name)["tool.css"])
            self.assertGreaterEqual(min(map(float, sizes)), 12)

    def test_the_tones_show_on_the_card_and_a_status_has_more_than_a_color(self):
        css = rendered()["tool.css"]
        for name in PROFILES:
            tokens = profile(name).tokens
            for tone in ("color.status.danger.fg", "color.status.warning.fg", "color.status.success.fg"):
                with self.subTest(profile=name, tone=tone):
                    self.assertGreaterEqual(contrast_ratio(tokens.color(tone), tokens.color("color.surface.card")), 3)
        signs = []
        for status in ("create", "update", "up_to_date", "attention", "keep", "retire", "delete"):
            found = re.search(r'\.mb-pill\[data-status="%s"\]::before \{ content: "([^"]+)"' % status, css)
            self.assertIsNotNone(found, status)
            signs.append(found.group(1))
        self.assertEqual(len(set(signs)), len(signs))

    def test_a_narrow_or_short_window_keeps_the_button_in_reach(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            narrow = css[css.index("@media (max-width: 760px) {"):css.index("@media (max-width: 560px)")]
            with self.subTest(profile=name):
                self.assertRegex(narrow, r"\.mb-list \{[^}]*max-height: 60vh;[^}]*\}")
                self.assertRegex(narrow, r"\.mb-panel \{[^}]*max-height: 60vh;[^}]*\}")
                self.assertNotIn("position: static", css, "the foot stays, and what it says scrolls")
                self.assertRegex(css, r"@media \(max-height: 560px\) \{\s*\.mb #action-note \{ max-height: 2\.9em; overflow: auto; \}")
                self.assertRegex(css, r"@media \(min-width: 761px\) and \(max-height: 800px\) \{[^@]*flex-direction: row-reverse")
                self.assertRegex(css, r"\.mb-row \{[^}]*content-visibility: auto")
                # Hidden text stays inside the scroller that it is in, or it would stretch the window.
                self.assertRegex(css, r"\.mb \.mb-pane, \.mb \.mb-list, \.mb \.mb-panel, \.mb \.ws-rail__scroll \{ position: relative; \}")

    @unittest.skipUnless(NODE, "Node required")
    def test_the_script_parses_for_both_profiles(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                result = subprocess.run([NODE, "--check", "-"], input=rendered(name)["tool.js"], capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(NODE, "Node required")
class OpeningTests(NodeCase):
    def test_the_library_of_the_last_time_opens_by_itself(self):
        self.run_page(r'''
assert.ok(locked(run())); assert.equal(note(), "Reading the project…"); assert.ok($("main-body").inert);
window.ToolMotion.toggle(); await flush();
await serve("init_data");
// The page is there before the file is read.
assert.ok(shown("opening")); assert.equal($("opening-words").textContent, "Opening Harbor Materials.xlsx");
assert.equal(note(), "Opening Harbor Materials.xlsx…"); assert.ok($("main-body").inert);
await serve("open_remembered");
assert.ok(shown("library")); assert.ok(!shown("opening")); assert.ok(!$("main-body").inert);
assert.equal($("library-name").textContent, "Harbor Materials.xlsx");
assert.ok(shown("library-itself"));
assert.match($("library-situation").textContent, /8 materials in the library, 4 of them in the project\. Last applied on Oct 3\./);
assert.equal($("name-prefix").value, "_"); assert.equal($("name-example").textContent, "_WD-01_Oak, white");
assert.ok($("mode-custom").checked); assert.ok($("mode-standard").disabled);
assert.match($("standard-why").textContent, /has not set up standard graphics/);
assert.equal(rows().length, 10); assert.equal(label(), "Apply to 5 materials"); assert.ok(!locked(run()));
assert.match(note(), /^2 new, 3 changed\. Graphics: Custom\. The library is saved along with it\. One Undo in Revit takes back the materials, but not the library\./);
assert.match(note(), /2 materials can't be applied\.$/); assert.ok(shown("btn-show"));
assert.equal(state(), "Not applied yet");
assert.match(spoken.join(" "), /Ready\. 10 materials listed\./);
assert.ok(active() === opener("WD-01"), "the list has the keyboard, or it would be twenty stops down");
// The rows say what they are.
assert.equal(pill("WD-01"), "Up to date"); assert.equal(pill("TL-01"), "New"); assert.equal(pill("GL-01"), "Can't apply");
assert.equal(pill("model:uid-1015"), "Leftover");
assert.deepEqual(revit("WD-02"), ["_WD-02_Walnut, oiled", "Now: _WD-02_Walnut"]);
assert.deepEqual(revit("GL-01"), ["_GL-01_Glass: laminated", "Not created until fixed"]);
assert.match(why("GL-01"), /which Revit does not allow/);
tap(opener("TL-01")); assert.match(detail("TL-01").textContent, /A new material is made: _TL-01_Porcelain tile\.$/); tap(opener("TL-01"));
assert.match(side("WD-01", "surface"), /^Wood grain \(model\)RGB 0, 0, 0$/); assert.match(side("WD-01", "cut"), /^Not set$/);
assert.ok(row("WD-01").querySelector(".mb-surface").querySelector(".mb-swatch").querySelector(".ml-swatch"), "the pattern is drawn");
assert.ok(row("MT-01").querySelector(".mb-surface").querySelector(".mb-swatch").classList.contains("mb-unknown"),
  "a pattern that isn't there is not drawn as if it were");
assert.equal(cell("model:uid-1015", "mark"), null, "a leftover's Mark can't be edited");
''')

    def test_a_project_without_a_library_says_what_one_is(self):
        self.run_page(r'''
await open();
assert.ok(shown("welcome")); assert.ok(!shown("library")); assert.ok(!shown("welcome-error")); assert.ok(active() === $("btn-open"));
assert.equal($("library-name").textContent, "No library yet.");
for (const id of ["name-prefix", "name-mark", "name-case", "mode-standard", "mode-custom", "mode-none"]) assert.ok($(id).disabled, id);
for (const id of ["btn-excel", "btn-reload", "btn-another"]) assert.ok(locked($(id)), id);
assert.ok(locked(run())); assert.equal(note(), "Open or import a library to start."); assert.equal(state(), "No library");
tap(run()); assert.ok(spoken.includes("Open or import a library to start."));
tap($("btn-excel")); nothingWaits("open_in_excel");
''', query="first")

    def test_a_library_that_is_gone_is_said_where_one_is_opened(self):
        self.run_page(r'''
await open();
assert.ok(shown("welcome")); assert.ok(shown("welcome-error"));
assert.match($("welcome-error").textContent, /The library of this project is no longer there: .*Old\.xlsx\./);
assert.ok(spoken.some(words => /no longer there/.test(words)));
''', query="gone")

    def test_a_workshared_project_and_an_older_revit_say_so(self):
        self.run_page(r'''
await open();
assert.match(note(), /In this workshared project, Revit may not be able to undo it\./);
assert.equal(row("CP-01").querySelector(".mb-owner").textContent, "ana.reyes is editing it.");
assert.match(note(), /^2 new, 3 changed\. 1 material is being edited by somebody else and will be left out\. /);
await applyNow();
assert.match($("result-lists").textContent, /Left out in Revit.*_CP-01_Carpet tile.*ana\.reyes is editing it\./);
assert.equal(why("CP-01"), "Left out when you applied: ana.reyes is editing it."); assert.ok(row("CP-01").querySelector(".mb-owner").hidden, "said once");
''', query="shared")
        self.run_page(r'''
await open();
await act(chip("leftover"));
tap(box("model:uid-1015"));
assert.ok(locked(at("delete"))); assert.equal($("delete-why").textContent, "This version of Revit can't tell which materials are unused, so none can be deleted here.");
tap(at("delete")); nothingWaits("choose_action");
''', query="old")

    def test_a_library_that_excel_has_open_waits_and_can_be_tried_again(self):
        self.run_page(r'''
await open();
assert.ok(locked(run())); assert.ok(problem()); assert.match(note(), /Close Harbor Materials\.xlsx in Excel/);
assert.equal(state(), "Library can't be written");
assert.ok(shown("btn-again"));
tap(run()); nothingWaits("apply");
await act($("btn-again")); assert.ok(active() === $("btn-again"), "for the next try");
for (let i = 0; i < 2 && shown("btn-again"); i++) await act($("btn-again"));
assert.equal(last("look_again").kwargs.thorough, true);
tap($("btn-again")); await settle();
assert.ok(!shown("btn-again")); assert.ok(!locked(run())); assert.ok(!problem());
assert.ok(active() === run(), "the button that is gone gives the keyboard to the one it was for");
assert.ok(spoken.includes("The library can be written now."));
''', query="locked")


@unittest.skipUnless(NODE, "Node required")
class ImportTests(NodeCase):
    def test_from_the_findings_to_the_list(self):
        self.run_page(r'''
await open();
await act($("btn-open"));
assert.ok(shown("import")); assert.ok(!shown("welcome")); assert.equal($("import-title").textContent, "Finish list.csv");
assert.ok(active() === $("import-title"), "the file that is looked at has the keyboard");
const findings = $("import-findings").children.map(c => c.textContent);
assert.equal(findings[0], "✓Found: 3 materials found.");
assert.ok(findings.some(words => /^!Needs a look: 1 material has no Mark/.test(words)));
assert.ok(findings.some(words => /^–Note: It has no column for Comments/.test(words)));
assert.equal($("import-findings").children[0].querySelector(".mb-finding__mark").getAttribute("aria-hidden"), "true");
assert.match($("import-does").textContent, /makes an Excel file/);
assert.equal($("target-name").textContent, "Finish list.xlsx");
assert.ok($("control-rail").inert, "the settings wait"); assert.ok(locked(run()));
assert.equal(note(), "Save the library or cancel the import first.");
// A file that already has that name is not written over without asking, and a canceled dialog changes nothing.
await act($("btn-target"));
assert.equal($("target-name").textContent, "Another name.xlsx");
tap($("btn-save"));
assert.ok(shown("import-saving")); assert.match(note(), /Excel is starting, which can take ten seconds or more\./);
assert.ok($("main-body").inert); assert.ok(spoken.some(words => /ten seconds or more/.test(words)));
tap($("btn-save")); assert.equal(sent("import_save").length, 1, "once");
await serve("import_save");
assert.ok(!$("main-body").inert); assert.ok(shown("import-saved")); assert.ok(!shown("import-check"));
assert.match($("import-sentences").textContent, /Another name\.xlsx is saved in /);
assert.match($("import-sentences").textContent, /change the Excel file, not the CSV/);
assert.ok(active() === $("btn-goon"));
await act($("btn-goon"));
assert.ok(shown("library")); assert.ok(!$("control-rail").inert);
assert.equal($("library-name").textContent, "Another name.xlsx");
assert.ok(active() === $("search")); assert.match(spoken.join(" "), /Ready\. \d+ materials listed\./);
''', query="first")

    def test_one_that_stops_one_that_fails_and_a_dialog_that_is_canceled(self):
        self.run_page(r'''
await open();
await act($("btn-open"));                                   // the CSV
await act($("btn-cancel"));
assert.ok(shown("welcome"));
await act($("btn-open"));                                   // a workbook with a Mark that is there twice
assert.match($("import-findings").textContent, /✕Stops the import: A Mark can only be there once/);
assert.ok($("btn-save").hidden); assert.ok(!shown("import-target"));
assert.equal($("import-does").textContent, "It can't be imported until that is changed.");
escape(); await settle();
assert.ok(shown("welcome"), "Escape cancels the import");
await act($("btn-spec"));                                   // the export
assert.equal(last("choose_library").kwargs.kind, "spec_export");
await control("excel_fails", "Excel could not write it.");
await act($("btn-save"));
assert.ok(shown("import")); assert.ok(shown("import-failure"));
assert.match($("import-failure").textContent, /Excel could not write it/);
assert.ok(spoken.some(words => /Excel could not write it/.test(words)));
await act($("btn-save"));
assert.ok(shown("import-saved"));
await act($("btn-goon"));
assert.ok(shown("library"));
''', query="first")
        self.run_page(r'''
await open();
for (let i = 0; i < 4; i++) { await act($("btn-open")); if (shown("import")) await act($("btn-cancel")); }
assert.ok(shown("library"), "the fourth file is a library, which opens at once");
assert.equal($("library-name").textContent, "Harbor Materials.xlsx");
const before = keys();
await act($("btn-open"));                                   // hidden now, and the fifth dialog is canceled
assert.deepEqual(keys(), before); assert.ok(shown("library")); assert.ok(!$("main-body").inert);
''', query="first")


@unittest.skipUnless(NODE, "Node required")
class NamingAndGraphicsTests(NodeCase):
    def test_names_are_sent_once_typing_rests_and_the_list_follows(self):
        self.run_page(r'''
await open();
type($("name-prefix"), "M");
await wait(200); nothingWaits("set_naming");
type($("name-prefix"), "M-");
await wait(300);
assert.deepEqual(last("set_naming").kwargs.naming, {prefix: "M-", separator: "_", include_mark: true, include_item_name: true, item_name_case: "source"});
// What is being typed is not written over by the answer to what was typed before.
type($("name-prefix"), "M-X");
await serve("set_naming");
assert.equal($("name-prefix").value, "M-X");
await wait(300); await settle();
assert.equal($("name-example").textContent, "M-XWD-01_Oak, white");
assert.equal(revit("WD-01")[0], "M-XWD-01_Oak, white"); assert.equal(pill("WD-01"), "Update");
tap($("name-mark")); await settle();
assert.equal(last("set_naming").kwargs.naming.include_mark, false);
$("name-case").value = "upper"; dispatch($("name-case"), "change"); await settle();
assert.equal($("name-example").textContent, "M-XOAK, WHITE");
''')

    def test_the_standard_asks_before_it_replaces_custom_graphics(self):
        self.run_page(r'''
await open();
assert.ok(!$("mode-standard").disabled); assert.ok(!shown("standard-why"));
await act(radioFor("custom"));
await act(radioFor("standard"));
assert.equal(dialog().querySelector(".ws-dialog__title").textContent, "Replace custom graphics with the standard?");
assert.match(dialog().querySelector(".ws-dialog__body").textContent, /^These materials have patterns and colors of their own\. When you apply, .* Until then, Custom brings them back\.\n\nWD-01 Oak, white\n/);
await answerDialog("Keep custom");
assert.ok($("mode-custom").checked); assert.ok(!$("mode-standard").checked);
nothingWaits("set_mode");
await act(radioFor("standard"));
await answerDialog("Replace them");
assert.deepEqual(last("set_mode").kwargs, {mode: "standard", confirmed: true});
assert.ok($("mode-standard").checked);
assert.match(side("WD-01", "surface"), /RGB 90, 70, 50/);
// In the standard the panel says how to change graphics, and takes one there.
tap(box("WD-01"));
assert.match(panelWords(), /choose Custom under Graphics/);
assert.equal(at("surface_fg-pattern"), null);
await act(at("custom"));
assert.ok($("mode-custom").checked); assert.ok(at("surface_fg-pattern"));
await act(radioFor("no_graphics"));
assert.match(panelWords(), /They stay as they are\. To change them here, choose Custom under Graphics\./);
assert.equal(at("surface_fg-pattern"), null);
''', query="standards")


@unittest.skipUnless(NODE, "Node required")
class ListTests(NodeCase):
    def test_chips_search_and_sorting(self):
        self.run_page(r'''
await open();
assert.deepEqual(chips(), ["All10", "New2", "Update3", "Up to date1", "Leftovers2", "To check3"]);
assert.ok(shown("leftover-line")); assert.equal($("leftover-words").textContent, "2 materials in the project aren't in the library.");
tap($("btn-leftovers"));
assert.deepEqual(keys(), ["model:uid-1015", "model:uid-1016"]); assert.ok(chip("leftover").checked); assert.ok(!shown("leftover-line"));
assert.ok(active() === opener("model:uid-1015"));
tap(chip("check"));
assert.deepEqual(keys(), ["GL-01", "MT-01", "name:sealant, clear"]);
tap(chip("create"));
assert.deepEqual(keys(), ["TL-01", "name:sealant, clear"]);
await wait(600); assert.ok(spoken.includes("2 materials shown."));
tap(chip("all"));
// The search looks through what the row shows, and doesn't wait for Python.
type($("search"), "walnut");
assert.deepEqual(keys(), ["WD-02"]); nothingWaits("preview");
assert.equal(chips()[0], "All1");
await wait(600); assert.ok(spoken.includes("1 found"));
type($("search"), "wood grain");
assert.deepEqual(keys(), ["WD-01", "WD-02"]);
type($("search"), "zzz");
assert.ok(shown("empty")); assert.equal($("empty-words").textContent, "Nothing matches your search.");
tap($("btn-show-all"));
assert.equal(rows().length, 10); assert.equal($("search").value, "");
// What is asked for with a button is shown, whatever was searched for before.
type($("search"), "zzz"); tap($("btn-show"));
assert.deepEqual(keys(), ["GL-01", "MT-01", "name:sealant, clear"]); assert.equal($("search").value, ""); assert.ok(active() === opener("GL-01"));
tap(chip("all"));
// Sorting goes up, down, and back to the library's order, and only that is remembered.
const given_order = keys();
tap($("sort-mark"));
assert.deepEqual(keys().slice(0, 3), ["CP-01", "GL-01", "MT-01"]); assert.equal(keys()[9], "name:sealant, clear", "no Mark goes last");
assert.equal($("sort-mark").getAttribute("data-way"), "up");
await settle();
assert.deepEqual(await control("saved_view"), {sort: {by: "mark", way: 1}});
tap($("sort-mark"));
assert.equal(keys()[9], "name:sealant, clear"); assert.equal(keys()[0], "WD-02"); await settle();
tap($("sort-mark")); await settle();
assert.deepEqual(keys(), given_order);
tap($("sort-status")); assert.deepEqual(keys().slice(0, 2), ["GL-01", "MT-01"], "what needs a fix first");
tap($("sort-revit")); assert.equal(keys()[0], "CP-01", "the names Revit would have");
tap($("sort-name")); assert.equal(keys()[0], "model:uid-1015");
await settle();
assert.deepEqual(Object.keys(await control("saved_view")), ["sort"]);
''')

    def test_what_was_remembered_is_how_the_list_starts(self):
        self.run_page(r'''
await control("remember_view", {sort: {by: "name", way: -1}});
await open();
assert.equal($("sort-name").getAttribute("data-way"), "down");
assert.equal(keys()[0], "MT-01", "Zinc, then Walnut"); assert.equal(keys()[1], "WD-02");
''')

    def test_the_keyboard_goes_through_the_list_and_opens_checks_and_edits(self):
        self.run_page(r'''
await open();
const stops = () => rows().filter(r => r.querySelector(".mb-open").getAttribute("tabindex") === "0").map(r => r.getAttribute("data-key"));
assert.deepEqual(stops(), ["WD-01"], "one tab stop");
assert.equal(box("WD-01").getAttribute("tabindex"), "0"); assert.equal(box("WD-02").getAttribute("tabindex"), "-1");
assert.match($("list-keys").textContent, /Space checks one, Enter opens it\. F2 edits the Name/);
assert.match(opener("WD-02").getAttribute("aria-label"), /^Details of WD-02, Walnut, oiled\. Status Update\. In Revit _WD-02_Walnut, oiled\. Now: _WD-02_Walnut\./);
key(opener("WD-01"), "ArrowDown"); assert.ok(active() === opener("WD-02")); assert.deepEqual(stops(), ["WD-02"]);
key(active(), "End"); assert.ok(active() === opener("model:uid-1016"));
key(active(), "Home"); assert.ok(active() === opener("WD-01"));
key(active(), " "); assert.ok(box("WD-01").checked); assert.ok(shown("panel"));
assert.ok(spoken.includes("1 checked."));
key(active(), "Enter");
assert.equal(opener("WD-01").getAttribute("aria-expanded"), "true");
assert.match(detail("WD-01").textContent, /Name in the libraryWD-01, Oak, white/);
assert.match(detail("WD-01").textContent, /Nothing changes in the project\./);
key(opener("WD-02"), "Enter");
assert.equal(detail("WD-01"), null, "one at a time");
assert.match(detail("WD-02").textContent, /Shading color: from RGB 110, 78, 55 to RGB 96, 66, 48/);
assert.equal(detail("WD-02").querySelectorAll(".mb-chip").length, 2);
// Down from a Mark goes to the next Mark, not to the next row's button.
cell("WD-02", "mark").focus();
key(active(), "ArrowDown"); assert.ok(active() === cell("CP-01", "mark"));
key(opener("WD-02"), "F2");
assert.ok(active() === field("WD-02")); assert.equal(field("WD-02").value, "Walnut, oiled"); assert.ok(field("WD-02").selected);
key(active(), "Escape");
assert.equal(field("WD-02"), null); assert.ok(active() === cell("WD-02", "name")); nothingWaits("edit_name");
assert.equal(opener("WD-02").getAttribute("aria-expanded"), "true", "Escape lets go of one thing at a time");
key(opener("WD-02"), "F2", {shiftKey: true});
assert.equal(field("WD-02").getAttribute("aria-label"), "Mark of WD-02 Walnut, oiled");
escape();
assert.equal(field("WD-02"), null);
escape();
assert.equal(detail("WD-02"), null); assert.ok(active() === opener("WD-02"));
''')

    def test_checking_all_and_a_range(self):
        self.run_page(r'''
await open();
tap($("check-all"));
assert.ok(box("model:uid-1016").checked); assert.match(panelWords(), /Graphics of 8 materials/); assert.match(panelWords(), /2 leftovers/);
tap($("check-all"));
assert.ok(!shown("panel")); assert.ok(spoken.includes("Nothing checked."));
tap(box("WD-01"));
keyboard = false; box("CP-01").checked = true;
dispatch(box("CP-01"), "click", {shiftKey: true}); dispatch(box("CP-01"), "change");
assert.deepEqual(["WD-01", "WD-02", "CP-01", "ST-01"].map(k => box(k).checked), [true, true, true, false]);
// What the list no longer shows is no longer checked, so that nothing changes out of sight.
tap(chip("create"));
tap(chip("all"));
assert.ok(!box("WD-01").checked); assert.ok(!shown("panel"));
''')


@unittest.skipUnless(NODE, "Node required")
class EditTests(NodeCase):
    def test_a_name_and_a_mark_by_mouse_and_keyboard_refused_and_taken_back(self):
        self.run_page(r'''
await open();
tap(cell("WD-02", "name"));
assert.ok(active() === field("WD-02")); type(field("WD-02"), "Walnut, natural");
// Leaving the field commits.
tap(cell("WD-01", "mark")); escape();
assert.deepEqual(last("edit_name").kwargs, {key: "WD-02", text: "Walnut, natural"});
assert.equal(cell("WD-02", "name").textContent, "Walnut, natural", "it shows what was typed while Python looks");
await settle();
assert.equal(row("WD-02").getAttribute("data-edited"), "true");
assert.equal(row("WD-02").querySelector(".mb-edited").textContent, "Edited");
assert.equal(row("WD-02").querySelector(".mb-was__words").textContent, "Was Walnut, oiled");
assert.ok(cell("WD-02", "name").classList.contains("mb-changed"));
assert.equal(revit("WD-02")[0], "_WD-02_Walnut, natural");
assert.ok(spoken.includes("WD-02 Walnut, natural: Update."));
// Enter commits too, and a Mark that another row has is refused: the field stays with its reason.
key(opener("CP-01"), "F2", {shiftKey: true});
type(field("CP-01"), "WD-01");
key(field("CP-01"), "Enter");
assert.ok(active() === cell("CP-01", "mark"), "back to the cell");
await serve("edit_mark");
assert.equal(field("CP-01").value, "WD-01");
assert.match(fieldProblem("CP-01"), /Row 2 has the Mark WD-01 already\./);
assert.equal(field("CP-01").getAttribute("aria-invalid"), "true"); assert.ok(field("CP-01").getAttribute("aria-describedby"));
assert.ok(active() === field("CP-01"), "the keyboard was still on the row");
assert.match(note(), /^The Mark of CP-01 Carpet tile still needs a change\. .*2 new, 3 changed\./); assert.ok(problem()); assert.ok(shown("btn-goto"));
assert.ok(spoken.some(words => /^The Mark wasn't changed\. Row 2 has/.test(words)));
// It isn't sent again as it is.
tap($("search"));
assert.equal(sent("edit_mark").length, 1); assert.ok(field("CP-01"));
tap(chip("create")); tap($("btn-goto"));
assert.ok(active() === field("CP-01"));
// Another Mark goes through.
type(field("CP-01"), "CP-09"); key(field("CP-01"), "Enter"); await settle();
assert.equal(field("CP-01"), null); assert.equal(cell("CP-01", "mark").textContent, "CP-09"); assert.ok(!shown("btn-goto"));
assert.deepEqual(given.edits, ["CP-01", "WD-02"]);
await act(row("CP-01").querySelector(".mb-was .mb-takeback"));
assert.deepEqual(last("edit_mark").kwargs, {key: "CP-01", text: "CP-01"});
assert.equal(row("CP-01").querySelector(".mb-was"), null);
// Escape commits nothing, and a row can't lose both its Mark and its Name.
tap(cell("name:sealant, clear", "name")); type(field("name:sealant, clear"), "");
key(field("name:sealant, clear"), "Enter"); await settle();
assert.match(fieldProblem("name:sealant, clear"), /needs a Mark or a Name/);
escape();
assert.equal(field("name:sealant, clear"), null); assert.equal(cell("name:sealant, clear", "name").textContent, "Sealant, clear");
// A field that is left as it was asks nothing of Python.
const sentNames = sent("edit_name").length;
tap(cell("WD-01", "name")); key(field("WD-01"), "Enter");
assert.equal(sent("edit_name").length, sentNames);
''')

    def test_typing_while_an_answer_comes_is_left_alone(self):
        self.run_page(r'''
await open();
tap(cell("WD-02", "name")); type(field("WD-02"), "Walnut, natural"); key(field("WD-02"), "Enter");
tap(cell("WD-01", "name")); type(field("WD-01"), "Oak, pale");
await serve("edit_name");
assert.equal(field("WD-01").value, "Oak, pale"); assert.ok(active() === field("WD-01"));
// A window that loses the focus has not left the field.
windowEvent("blur"); dispatch(field("WD-01"), "focusout", {relatedTarget: null});
nothingWaits("edit_name");
assert.ok(field("WD-01"));
''')

    def test_a_list_that_would_sort_again_waits_while_a_field_is_typed_in(self):
        self.run_page(r'''
await open();
tap($("sort-revit")); await settle();
const order = keys();
type($("name-prefix"), "z");                    // still resting when the field is opened
tap(cell("CP-01", "name")); type(field("CP-01"), "Carpet, half ty");
await wait(300); await settle();
assert.equal(revit("WD-01")[0], "zWD-01_Oak, white", "the new names are there");
assert.deepEqual(keys(), order, "and no row has moved");
assert.ok(active() === field("CP-01")); assert.equal(field("CP-01").value, "Carpet, half ty");
nothingWaits("edit_name");
''')


@unittest.skipUnless(NODE, "Node required")
class PanelTests(NodeCase):
    def test_graphics_of_one_and_several_rows(self):
        self.run_page(r'''
await open();
tap(box("WD-01"));
assert.match(panelWords(), /Graphics of WD-01 Oak, white/); assert.match(panelWords(), /Changes here apply to 1 material\./);
assert.match(at("surface_fg-pattern").getAttribute("aria-label"), /^Surface foreground pattern: Wood grain \(model\)$/);
tap(box("TL-01"));
assert.match(panelWords(), /Graphics of 2 materials/);
assert.equal(at("surface_fg-pattern").textContent, "Several"); assert.equal(at("surface_fg-color").textContent, "Several");
assert.ok(panel().querySelectorAll(".mb-swatch").some(s => s.textContent === "Several"));
// The list of patterns: a search, two headings, and the model patterns only for the surface foreground.
tap(at("surface_fg-pattern"));
const search = panel().querySelector(".mb-picker__search");
assert.ok(active() === search); assert.equal(search.getAttribute("role"), "combobox");
assert.deepEqual(panel().querySelectorAll(".mb-options__group").map(g => g.textContent), ["Model", "Drafting"]);
assert.equal(options()[0].textContent, "No pattern");
type(search, "con"); assert.deepEqual(options().map(o => o.textContent), ["Concrete"]);
await wait(600); assert.ok(spoken.includes("1 found"));
key(search, "Enter"); await settle();
assert.deepEqual(last("edit_look").kwargs, {keys: ["WD-01", "TL-01"], layer: "surface_fg", changes: {pattern: "Concrete"}});
assert.equal(at("surface_fg-pattern").textContent, "Concrete");
assert.ok(active() === at("surface_fg-pattern"), "back to what was opened");
assert.equal(row("WD-01").querySelector(".mb-edited").textContent, "Graphics edited");
tap(at("surface_bg-pattern"));
assert.deepEqual(panel().querySelectorAll(".mb-options__group").map(g => g.textContent), ["Drafting"]);
const list = panel().querySelector(".mb-picker__search");
key(list, "ArrowDown"); key(list, "ArrowDown");
assert.equal(list.getAttribute("aria-activedescendant"), options()[2].id);
escape(); assert.equal(panel().querySelector(".mb-picker"), null); assert.ok(active() === at("surface_bg-pattern"));
tap(at("cut_fg-pattern")); await act(option("Sand"));
assert.deepEqual(last("edit_look").kwargs.changes, {pattern: "Sand"});
// A color from the library, typed as numbers, and as #rrggbb. A wrong one is refused at its field.
tap(at("surface_fg-color"));
const swatches = panel().querySelectorAll(".mb-swatchbutton");
assert.ok(swatches.length > 3); assert.match(swatches[1].textContent, /RGB 205, 172, 125/);
await act(swatches[1]);
assert.deepEqual(last("edit_look").kwargs.changes, {color: "205,172,125"});
tap(at("cut_fg-color"));
type(at("color-text"), "#3c5a78"); key(at("color-text"), "Enter"); await settle();
assert.deepEqual(last("edit_look").kwargs.changes, {color: "60,90,120"});
tap(at("cut_bg-color"));
type(at("color-text"), "900,0,0"); key(at("color-text"), "Enter"); await settle();
assert.ok(panel().querySelector(".mb-picker"), "it stays open");
assert.match(panel().querySelector(".ws-problem").textContent, /three numbers from 0 to 255/);
assert.equal(at("color-text").value, "900,0,0");
assert.match(note(), /^A value under Graphics still needs a change\. /); assert.ok(problem());
type(at("color-text"), "9,0,0"); key(at("color-text"), "Enter"); await settle();
assert.equal(panel().querySelector(".ws-problem"), null);
// Shading.
tap(at("shading-color")); type(at("color-text"), "1,2,3"); key(at("color-text"), "Enter"); await settle();
assert.deepEqual(last("edit_look").kwargs, {keys: ["WD-01", "TL-01"], layer: "shading", changes: {color: "1,2,3"}});
await act(at("shading-render"));
assert.deepEqual(last("edit_look").kwargs.changes, {render: true}); assert.ok(at("shading-render").checked);
type(at("shading-transparency"), "40"); dispatch(at("shading-transparency"), "change"); await settle();
assert.deepEqual(last("edit_look").kwargs.changes, {transparency: "40"});
type(at("shading-transparency"), "140"); key(at("shading-transparency"), "Enter"); await settle();
assert.equal(at("shading-transparency").value, "140"); assert.match(panelWords(), /Transparency is a whole number from 0 to 100\./);
// Without standards there is nothing to go back to.
assert.ok(locked(at("standard"))); tap(at("standard")); nothingWaits("to_standard");
assert.equal(given.edits.length, 2);
''')

    def test_back_to_the_standard(self):
        self.run_page(r'''
await open();
await act(radioFor("custom"));
tap(box("WD-01"));
const own = side("WD-01", "surface");
// It takes the place of graphics that somebody made, so it asks, and it can be taken back.
await act(at("standard"));
assert.match(asked(), /^Replace custom graphics with the standard\? This material has patterns and colors of its own\. .* Take back brings back what the library has\. What you changed here is not kept\.\n\nWD-01 Oak, white$/);
await answerDialog("Keep custom"); assert.deepEqual(given.edits, []); assert.equal(at("takeback"), null);
await act(at("standard")); await answerDialog("Replace them");
assert.deepEqual(last("to_standard").kwargs, {keys: ["WD-01"], confirmed: true});
assert.match(side("WD-01", "surface"), /RGB 90, 70, 50/);
assert.equal(row("WD-01").querySelector(".mb-edited").textContent, "Graphics edited");
await act(at("takeback"));
assert.deepEqual(last("take_back_look").kwargs, {keys: ["WD-01"]});
assert.equal(side("WD-01", "surface"), own); assert.equal(at("takeback"), null); assert.deepEqual(given.edits, []);
assert.ok(active() === at("standard"), "the keyboard stays in the panel");
// Also in the row, and only what was done to the graphics.
await edit("WD-01", "name", "Oak, bleached");
await act(at("standard")); await answerDialog("Replace them");
const back = row("WD-01").querySelector(".mb-status .mb-takeback");
assert.equal(back.getAttribute("aria-label"), "Take back the graphics of WD-01 Oak, bleached");
await act(back);
assert.equal(side("WD-01", "surface"), own); assert.equal(cell("WD-01", "name").textContent, "Oak, bleached");
assert.ok(back.hidden); assert.equal(row("WD-01").querySelector(".mb-edited").textContent, "Edited");
''', query="standards")

    def test_one_value_is_not_several_however_it_is_written(self):
        """The standard writes "Concrete [Drafting]" where the list of patterns has "Concrete"."""
        self.run_page(r'''
await open();
await act(radioFor("custom"));
tap(box("ST-01")); await act(at("standard"));
tap(box("WD-02"));
assert.equal(at("surface_fg-pattern").textContent, "Several");
tap(at("surface_fg-pattern")); await act(option("Concrete"));
assert.equal(at("surface_fg-pattern").textContent, "Concrete");
tap(at("surface_fg-pattern")); assert.equal(option("Concrete").getAttribute("aria-selected"), "true"); escape();
// A name that a model and a drafting pattern share says which one it is, everywhere.
tap(at("surface_fg-pattern"));
assert.deepEqual(options().map(o => o.textContent).filter(t => /Wood/.test(t)), ["Wood grain (model)", "Wood grain (drafting)"]);
await act(option("Wood grain (drafting)"));
assert.equal(at("surface_fg-pattern").textContent, "Wood grain (drafting)"); assert.match(side("WD-02", "surface"), /^Wood grain \(drafting\)/);
tap(at("surface_fg-pattern"));
assert.equal(option("Wood grain (model)").getAttribute("aria-selected"), "false"); assert.match(option("Wood grain (drafting)").textContent, /Current$/);
''', query="standards")

    def test_a_reason_goes_with_its_field(self):
        self.run_page(r'''
await open();
tap(box("WD-01"));
tap(at("cut_fg-color")); assert.ok(active() === at("color-text"), "the field comes before the colors");
type(at("color-text"), "red"); key(at("color-text"), "Enter"); await settle();
assert.ok(problem()); assert.ok(panel().querySelector(".mb-picker").contains($("look-problem")), "right under the field");
escape(); assert.equal($("look-problem"), null); assert.ok(!problem()); assert.ok(!/under Graphics/.test(note()));
tap(at("cut_fg-color")); assert.equal(at("color-text").value, "", "and what was typed is gone");
type(at("color-text"), "red"); key(at("color-text"), "Enter"); await settle(); assert.ok(problem());
await act(radioFor("no_graphics")); assert.ok(!problem());
await act(radioFor("custom"));
// The field was closed, or another material checked, before the answer was there.
tap(at("cut_fg-color")); type(at("color-text"), "red"); key(at("color-text"), "Enter"); escape(); await settle();
assert.equal($("look-problem"), null); assert.match(note(), /^The color wasn't changed\. A color has three numbers/); assert.ok(problem());
tap(at("cut_fg-color")); assert.ok(!problem(), "it isn't said forever"); escape();
type(at("shading-transparency"), "140"); key(at("shading-transparency"), "Enter"); await settle();
assert.match($("look-problem").textContent, /whole number from 0 to 100/);
tap(at("cut_fg-color")); escape(); assert.ok($("look-problem"), "its field is still there");
type(at("shading-transparency"), "150"); key(at("shading-transparency"), "Enter"); tap(box("TL-01")); await settle();
assert.equal($("look-problem"), null); assert.match(note(), /^The transparency wasn't changed\. Transparency is a whole number/);
tap(box("TL-01")); assert.ok(!problem());
''')

    def test_leftovers_are_kept_retired_or_deleted(self):
        self.run_page(r'''
await open();
tap($("btn-leftovers"));
tap(box("model:uid-1015")); tap(box("model:uid-1016"));
assert.match(panelWords(), /2 leftovers/); assert.match(panelWords(), /the first to ZZ_PT-07_Paint, sage_DEPRECATED\./);
assert.match($("delete-why").textContent, /uses 1 of them\. Delete leaves those as they are\./);
assert.ok(!locked(at("delete")));
assert.deepEqual(["keep", "retire", "delete"].map(a => at(a).getAttribute("aria-pressed")), ["true", "false", "false"]);
await act(at("retire"));
assert.deepEqual(last("choose_action").kwargs, {keys: ["model:uid-1015", "model:uid-1016"], action: "retire"});
assert.deepEqual(["keep", "retire", "delete"].map(a => at(a).getAttribute("aria-pressed")), ["false", "true", "false"]);
tap(row("model:uid-1015").querySelector(".mb-open"));
assert.match(row("model:uid-1015").querySelector(".mb-detail").textContent, /It is renamed to ZZ_PT-07_Paint, sage_DEPRECATED\. What uses it keeps it\.$/);
assert.equal(pill("model:uid-1015"), "Retire");
assert.deepEqual(revit("model:uid-1015"), ["ZZ_PT-07_Paint, sage_DEPRECATED", "Now: _PT-07_Paint, sage"]);
assert.match(note(), /2 retired/);
await act(at("keep"));
assert.equal(pill("model:uid-1015"), "Leftover");
tap(chip("all")); assert.ok(!shown("leftover-line"), "decided about, so no more said");
tap(chip("leftover"));
tap(box("model:uid-1015"));
assert.ok(locked(at("delete"))); assert.match($("delete-why").textContent, /Something in the project uses it, so it can't be deleted\./);
tap(box("model:uid-1016")); tap(box("model:uid-1015"));
assert.ok(!box("model:uid-1016").checked && box("model:uid-1015").checked);
assert.match(panelWords(), /This material is in the project, but not in the library\./);
await act(at("delete"));
assert.equal(pill("model:uid-1015"), "Delete");
assert.match(row("model:uid-1015").querySelector(".mb-detail").textContent, /It is deleted from the project\.$/);
assert.deepEqual(revit("model:uid-1015"), ["Deleted", "Now: _PT-07_Paint, sage"]);
assert.match(label(), /Apply to 6 materials/);
// Deleting asks first.
tap(run());
assert.equal(dialog().querySelector(".ws-dialog__title").textContent, "Delete 1 material?");
assert.equal(dialog().querySelector(".ws-dialog__body").textContent, "_PT-07_Paint, sage");
await answerDialog("Cancel");
nothingWaits("apply"); assert.equal(sent("apply").length, 0);
tap(run()); await answerDialog("Delete and apply");
assert.equal(sent("apply").length, 1);
assert.ok(!(await control("material_names")).includes("_PT-07_Paint, sage"));
assert.match($("result-applied-list").textContent, /_PT-07_Paint, sage: Deleted\./);
''')

    def test_swatches_are_drawn_when_they_come_into_view(self):
        self.run_page(r'''
await open();
const holders = row("WD-01").querySelectorAll(".mb-swatch");
assert.equal(holders[0].querySelector(".ml-swatch"), null, "not before it is seen");
assert.ok(seenBy.includes(holders[0]));
see(holders[0]);
assert.ok(holders[0].querySelector(".ml-swatch"));
assert.equal(holders[0].style.background, "rgb(205,172,125)");
''', before=r'''
const seenBy = [];
let see = null;
window.IntersectionObserver = class {
  constructor(callback) { see = target => callback([{target, isIntersecting: true}]); }
  observe(target) { seenBy.push(target); }
  unobserve(target) { const at = seenBy.indexOf(target); if (at >= 0) seenBy.splice(at, 1); }
};
''')


@unittest.skipUnless(NODE, "Node required")
class LeavingTests(NodeCase):
    def test_every_way_out_asks_about_edits(self):
        self.run_page(r'''
await open();
tap($("btn-reload")); await settle();
assert.equal(sent("reload").length, 1); assert.equal(dialog(), null, "nothing to lose");
await edit("WD-02", "name", "Walnut, natural");
tap($("btn-reload"));
assert.equal(asked(), "Read again and lose your edits? 1 material has changes that aren't in the library yet.");
await answerDialog("Keep them");
assert.equal(sent("reload").length, 1); assert.equal(cell("WD-02", "name").textContent, "Walnut, natural");
tap($("btn-close"));
assert.equal(asked(), "Close Materials Batch? 1 material has changes that aren't in the library yet. They aren't kept.");
await answerDialog("Keep working"); assert.equal(sent("close_window").length, 0);
windowX(); assert.match(asked(), /^Close Materials Batch\?/); await answerDialog("Keep working");
escape(); assert.match(asked(), /^Close Materials Batch\?/, "an Escape that nothing takes asks"); escape(); await flush(); assert.equal(dialog(), null);
assert.equal(sent("close_window").length, 0);
tap($("btn-another")); tap($("menu-another").querySelectorAll(".ws-menu__item")[1]);
assert.match(asked(), /^Open another library and lose your edits\?/); await answerDialog("Open another");
assert.deepEqual(last("choose_library").kwargs, {kind: "spec_export", discard: true});
assert.ok(shown("import"), "the export is looked at");
await act($("btn-cancel"));
assert.equal(cell("WD-02", "name").textContent, "Walnut, natural", "nothing took the place of the library, so the edit is still there");
tap($("btn-reload")); await answerDialog("Read again");
assert.equal(sent("reload").length, 2); assert.equal(cell("WD-02", "name").textContent, "Walnut, oiled");
await edit("WD-02", "name", "Walnut, natural");
tap($("btn-close")); await answerDialog("Close");
assert.equal(sent("close_window").length, 1);
''')

    def test_a_field_that_is_being_typed_in_counts(self):
        self.run_page(r'''
await open();
tap(cell("WD-02", "name")); type(field("WD-02"), "Walnut, natural");
windowX();
assert.equal(sent("edit_name").length, 1, "what is in the field is sent first");
await settle();
assert.ok(dialog()); await answerDialog("Keep working");
assert.equal(sent("close_window").length, 0);
''')

    def test_a_button_pressed_from_a_field_waits_for_what_was_typed(self):
        self.run_page(r'''
await open();
tap(cell("WD-02", "name")); type(field("WD-02"), "Walnut, natural");
tap($("btn-reload"));
assert.equal(dialog(), null); assert.equal(sent("reload").length, 0);
await settle();
assert.ok(dialog(), "the edit is there now, so Read again asks");
await answerDialog("Read again");
assert.equal(sent("reload").length, 1);
''')

    def test_without_edits_escape_closes_and_choices_are_asked_about(self):
        self.run_page(r'''
await open();
type($("search"), "wal");
key($("search"), "Escape"); assert.equal($("search").value, ""); assert.equal(sent("close_window").length, 0);
tap($("btn-leftovers")); tap(box("model:uid-1015")); await act(at("retire"));
escape();
assert.equal(asked(), "Close Materials Batch? What you chose for the leftovers isn't kept.");
await answerDialog("Keep working");
tap(chip("all")); await edit("WD-02", "name", "Walnut, natural");
escape(); assert.match(asked(), /They aren't kept\. What you chose for the leftovers isn't kept\.$/); await answerDialog("Keep working");
await act(row("WD-02").querySelector(".mb-was .mb-takeback"));
await act(at("keep"));
escape(); assert.equal(dialog(), null); assert.equal(sent("close_window").length, 1);
''')


@unittest.skipUnless(NODE, "Node required")
class RunTests(NodeCase):
    def test_a_run_and_its_report(self):
        self.run_page(r'''
await open();
tap(run());
assert.equal(note(), "Revit is making the change…"); assert.ok($("main-body").inert); assert.ok(locked(run())); assert.ok(locked($("btn-close")));
assert.ok(spoken.includes("Revit is making the change. The library is saved along with it."));
assert.equal(state(), "Writing in Revit…");
tap(run()); assert.equal(sent("apply").length, 1);
windowX(); assert.equal(sent("close_window").length, 0, "not in the middle of a run");
await serve("apply");
assert.ok(shown("result")); assert.ok(active() === $("result-title"), "the report has the keyboard");
assert.equal($("result-title").textContent, "Done"); assert.equal($("result-summary").textContent, "5 materials changed in the project. Harbor Materials.xlsx is saved.");
assert.equal($("result-held-words").textContent, "2 materials that can't be applied were not tried.");
assert.equal($("result-undo").textContent, "One Undo in Revit takes back the materials, but not the library."); assert.ok(!$("result-undo").classList.contains("mb-result__undo"), "no warning"); assert.ok(shown("result-applied")); assert.ok(!$("result-applied").open);
assert.match($("result-applied-list").textContent, /_TL-01_Porcelain tile: New\./);
assert.equal(state(), "Applied");
tap($("btn-held")); assert.deepEqual(keys(), ["GL-01", "MT-01", "name:sealant, clear"]);
tap($("btn-copy")); await flush();
assert.match(copied, /^Materials Batch\nHarbor Library\nDone\n5 materials changed in the project\. Harbor Materials\.xlsx is saved\.\n2 materials that can't be applied were not tried\./);
assert.match(copied, /What was applied\n.*_TL-01_Porcelain tile: New\./s);
assert.ok(spoken.includes("Report copied."));
tap($("btn-dismiss")); assert.ok(!shown("result"));
assert.match(note(), /can't be applied\. Nothing else needs a change\.|^2 materials can't be applied\./); assert.ok(locked(run()));
''')

    def test_marks_that_were_edited_say_what_an_undo_leaves(self):
        self.run_page(r'''
await open();
await edit("CP-01", "mark", "CP-09");
await applyNow();
assert.match($("result-marks").textContent, /give CP-09 the old Mark or Name back in the library, too/);
''')

    def test_a_partial_run_says_what_was_left_out(self):
        self.run_page(r'''
await open();
await control("refuses_mark", "_ST-01_Limestone, honed");
await applyNow();
assert.equal($("result-title").textContent, "Done, but not all of it");
assert.match($("result-lists").textContent, /Left out in Revit.*_ST-01_Limestone, honed/);
assert.equal(state(), "Partly applied");
assert.match(row("ST-01").querySelector(".mb-why").textContent, /^Left out when you applied: /);
assert.match(note(), /^Pressing again also tries the material still left out\./);
tap(chip("check")); assert.ok(keys().includes("ST-01"));
tap($("btn-copy")); await flush();
assert.match(copied, /Left out in Revit\n_ST-01_Limestone, honed: /);
''')

    def test_a_refused_run_a_library_that_could_not_be_written_and_an_unsure_one(self):
        self.run_page(r'''
await open();
await control("refuses", "The materials can't be changed now.");
await applyNow();
assert.equal($("result-title").textContent, "Nothing was applied");
assert.match($("result-message").textContent, /can't be changed now/);
assert.match(note(), /^Pressing again tries the same change\./);
assert.ok(active() === $("result-title"));
// Once something else is asked for, it is no longer the same change.
type($("name-prefix"), "x"); await wait(300); await settle();
assert.ok(!/Pressing again/.test(note()));
''')
        self.run_page(r'''
await open();
await control("lock_at_commit");
await applyNow();
assert.equal($("result-title").textContent, "The library was not saved");
assert.equal($("result").getAttribute("data-status"), "library");
assert.ok(shown("result-message")); assert.match($("result-message").textContent, /project has changed/i);
assert.ok(spoken.some(words => /library was not saved.*project has changed/i.test(words)));
''')
        self.run_page(r'''
await open();
await control("cannot_take_back", "_ST-01_Limestone, honed");
await applyNow();
assert.equal($("result-title").textContent, "Look at the project");
assert.equal($("result").getAttribute("data-status"), "unsure");
assert.match($("result-summary").textContent, /may be partly there/);
assert.match($("result-next").textContent, /before you press the button again/);
''')

    def test_a_project_that_changed_meanwhile_writes_nothing_and_an_error_says_why(self):
        self.run_page(r'''
await open();
await control("comment", "_WD-01_Oak, white", "Changed by somebody");
await applyNow();
assert.equal($("result-title").textContent, "Nothing was written");
assert.match($("result-summary").textContent, /^The project changed since the list was made/);
assert.match($("result-lists").textContent, /What is different.*WD-01 Oak, white/);
assert.equal(state(), "Project changed"); assert.equal(document.body.getAttribute("data-state"), "ready");
assert.equal(pill("WD-01"), "Update", "the new list is shown");
assert.ok(!problem(), "it is not an error");
await applyNow();
assert.equal($("result-title").textContent, "Done");
await control("away", true);
await act($("btn-reload"));
assert.match(note(), /^Another project is active in Revit\. /); assert.ok(problem());
await control("away", false);
''')
        self.run_page(r'''
await open();
await control("away", true);
await applyNow();
assert.equal($("result-title").textContent, "Not applied");
assert.match($("result-summary").textContent, /Another project is active in Revit/);
assert.equal(document.body.getAttribute("data-state"), "failure");
assert.ok(active() === $("result-title"));
assert.ok(reported().some(words => /apply failed/.test(words)));
''')

    def test_a_library_that_excel_opened_meanwhile_is_not_written(self):
        self.run_page(r'''
await open();
await control("lock_library");
await applyNow();
assert.equal($("result-title").textContent, "Nothing was written");
assert.match($("result-summary").textContent, /Excel/);
assert.ok(locked(run())); assert.ok(problem()); assert.ok(shown("btn-again"));
await control("lock_library", false);
await act($("btn-again"));
assert.ok(!locked(run()));
''')

    def test_a_press_right_after_coming_back_is_carried_out_when_nothing_changed(self):
        self.run_page(r'''
await open();
comeBack();
assert.equal(last("look_again").kwargs.thorough, false); assert.ok(!$("main-body").inert, "quietly");
const before = keys(), focus = opener("WD-02");
opener("WD-02").focus();
await serve("look_again");
assert.deepEqual(keys(), before); assert.ok(active() === focus, "nothing jumps");
comeBack(); tap(run());
assert.equal(sent("apply").length, 0); assert.equal(note(), "Looking at the project again. If nothing has changed there, Revit makes the change.");
assert.ok(spoken.includes(note()));
await serve("look_again");
assert.equal(sent("apply").length, 1); assert.ok(active() !== run() || sent("apply").length === 1);
await settle();
assert.equal($("result-title").textContent, "Done");
''')
        self.run_page(r'''
await open();
await control("comment", "_WD-01_Oak, white", "Changed by somebody");
comeBack(); tap(run());
await serve("look_again");
assert.equal(sent("apply").length, 0, "the list is another one now");
assert.match(note(), /^Check the list, then press the button again\./);
assert.equal(pill("WD-01"), "Update");
tap(run()); await settle();
assert.equal(sent("apply").length, 1);
''')

    def test_a_press_while_the_list_updates_waits(self):
        self.run_page(r'''
await open();
type($("name-prefix"), "x");
tap(run());
assert.equal(sent("set_naming").length, 1, "what was typed is sent");
assert.equal(sent("apply").length, 0);
assert.equal(note(), "The list is updating. Check it, then press the button again.");
await settle();
assert.equal(sent("apply").length, 0);
assert.match(note(), /^Check the list, then press the button again\./);
''')


@unittest.skipUnless(NODE, "Node required")
class ToughTests(NodeCase):
    def test_six_hundred_rows_by_keyboard(self):
        self.run_page(r'''
await open();
assert.equal(rows().length, 606);
assert.equal(rows().filter(r => r.querySelector(".mb-open").getAttribute("tabindex") === "0").length, 1);
opener(keys()[0]).focus();
key(active(), "End"); assert.ok(active() === opener(keys()[605]));
key(active(), "Home"); key(active(), "ArrowDown");
assert.ok(active() === opener(keys()[1]));
const row_ = rows()[3];
key(active(), " ");
assert.ok(rows()[3] === row_, "rows are built once");
type($("search"), "Finish 599"); assert.equal(rows().length, 1);
type($("search"), ""); assert.equal(rows().length, 606);
assert.ok(rows()[3] === row_);
''', query="tower")

    def test_a_page_that_breaks_closes_when_asked(self):
        self.run_page(r'''
await open();
await edit("WD-02", "name", "Walnut, natural");
windowEvent("error", {message: "boom"});
assert.match(note(), /The page stopped working/); assert.ok($("main-body").inert); assert.ok(locked(run()));
assert.ok(active() === $("btn-close")); assert.ok(spoken.some(words => /stopped working/.test(words)));
assert.ok(reported().includes("boom"));
tap(run()); assert.equal(sent("apply").length, 0);
tap($("btn-close")); assert.equal(sent("close_window").length, 1, "without a question");
''')

    def test_a_page_that_breaks_during_a_run_says_what_revit_did_and_stays_inert(self):
        self.run_page(r'''
await open();
tap(run());
windowEvent("error", {message: "boom"});
assert.match(note(), /while Revit was writing/);
windowX(); assert.equal(sent("close_window").length, 1);
await serve("apply");
assert.match(note(), /^Revit has finished: 5 materials changed in the project\. Harbor Materials\.xlsx is saved\. Close this window and run the tool again\.$/);
assert.ok($("main-body").inert); assert.ok(locked(run())); assert.ok(!shown("result"));
''')

    def test_a_first_call_that_fails_can_be_tried_again(self):
        self.run_page(r'''
window.ToolMotion.toggle(); await flush();
await control("away", true);
await settle();
assert.match(note(), /The project can't be read: Another project is active/); assert.equal(label(), "Try again"); assert.ok(!locked(run()));
await control("away", false);
tap(run()); await settle();
assert.ok(shown("library"));
''')

    def test_a_page_outside_revit_says_so(self):
        self.run_page(r'''
assert.match(note(), /This window needs Revit/); assert.ok(locked(run()));
''', before="window.chrome = undefined;")


if __name__ == "__main__":
    unittest.main()
