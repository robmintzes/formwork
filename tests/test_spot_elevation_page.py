# SPDX-License-Identifier: MIT
"""Custom Spot Elevation's page: the generated HTML and script over a stand-in document, talking to the web kit's own bridge. The
page runs in Node, and what it asks Python is answered while it runs by the tool's real Python on the stand-in Revit, so a change
on either side of the contract shows here. The look is reviewed in a browser."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import unittest

from formwork_engine.adapters.spot_elevation import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from formwork_engine.tokens import contrast_ratio
from tests.support import revit_spots
from tests.support.spot_elevation import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "tool.js")
NODE = shutil.which("node")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- what somebody does in Revit meanwhile
def have_label(host, name):
    """The symbol has this label already."""
    family = host.doc.symbol
    family.symbols.append(revit_spots.Symbol(host.doc, family, name).Id)


def refuse(host):
    host.doc.unmeasurable.add("counter:SURFACE")


def close_project(host, yes):
    host.doc.IsValidObject = not yes


def start_without_symbol(host):
    """The window opens with the one type that has no symbol, in a project that has others."""
    host.window.kind = host.doc.kinds[3].Id.Value


def lock(host):
    """The symbol can't get a new label."""
    host.doc.symbol.has_switches = False


def lock_without_counter(host):
    """It can't, and it has none of the labels that are suggested for a counter."""
    lock(host)
    family = host.doc.symbol
    del family.texts["T.O. Counter"]
    family.symbols = [key for key in family.symbols if host.doc.GetElement(key)._name != "T.O. Counter"]


def lock_with_two_ways(host):
    """It can't, and it has COUNTER both ways."""
    lock(host)
    have_label(host, "B.O. Counter")
    host.doc.symbol.texts["B.O. Counter"] = "B.O. COUNTER"


CONTROLS = {function.__name__: function for function in (have_label, refuse, close_project, start_without_symbol, lock, lock_without_counter, lock_with_two_ways)}


# ---------------------------------------------------------------- the page in Node, Python beside it
BROWSER = r'''
window.matchMedia = () => ({matches: false, addEventListener() {}});
El.prototype.getAnimations = function () { return []; };
El.prototype.animate = () => ({cancel() {}});
document.getAnimations = () => [];
document.dispatchEvent = event => { document.on.filter(l => l.name === event.type).forEach(l => l.fn(event)); return true; };
window.scrollTo = () => {};
'''

HELPERS = r'''
const $ = id => document.getElementById(id);
const flush = async () => { for (let i = 0; i < 4; i++) await new Promise(resolve => setImmediate(resolve)); };
const sent = method => posted.filter(m => m.method === method);
const last = method => { const all = sent(method); assert.ok(all.length, "no " + method); return all[all.length - 1]; };
const waiting = method => {
  const found = sent(method).find(m => !m.answered);
  assert.ok(found, "nothing waits on " + method);
  return found;
};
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
const python = async message => ask({id: message.id, method: message.method, args: message.args, kwargs: message.kwargs});
const control = (name, ...args) => ask({control: name, args});
// Answers the oldest message that waits with what Python really says.
async function serve(method = "preview") {
  const message = waiting(method), reply = await python(message);
  await answer(message, reply.result, reply.ok ? null : reply.error);
  return reply;
}
// Answers everything that the page asks, one thing after the other.
async function settle() {
  while (open_calls().length) await serve(open_calls()[0].method);
}
async function wait(ms) { tick(ms); await flush(); }
const open = async () => { await flush(); await serve("init_data"); await serve("labels"); await serve(); };

function tap(el) {
  assert.ok(el, "nothing to tap");
  keyboard = false;
  dispatch(el, "pointerdown");
  moveFocus(el);
  dispatch(el, "pointerup");
  if (el.tagName === "input" && el.type === "radio") {
    const was = el.checked;
    el.checked = true;
    dispatch(el, "click");
    if (!was) dispatch(el, "change");
    return;
  }
  dispatch(el, "click");
}
// A key on whatever has the focus, as a browser carries it out.
function press(name, more) {
  const el = document.activeElement;
  keyboard = true;
  const event = dispatch(el, "keydown", Object.assign({key: name, ctrlKey: false, altKey: false, metaKey: false, shiftKey: false, repeat: false}, more));
  if (!event.defaultPrevented && el.tagName === "button" && name === "Enter") dispatch(el, "click");
  return event;
}
function choose(el, value) { moveFocus(el); el.value = value; dispatch(el, "change"); }
function type(value) { moveFocus($("search")); $("search").value = value; dispatch($("search"), "input"); }
function windowEvent(name, props) {
  const event = Object.assign({type: name, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; },
    stopImmediatePropagation() {}, stopPropagation() {}}, props);
  window.dispatchEvent(event);
  return event;
}

const spoken = [];
const announce = window[NS + "ui"].announce;
window[NS + "ui"].announce = words => { spoken.push(words); announce(words); };

const run = () => $("btn-place"), label = () => $("place-label").textContent, state = () => $("tool-state").textContent;
const locked = el => el.getAttribute("aria-disabled") === "true";
const problem = () => $("problem").hidden ? "" : $("problem").textContent;
const danger = () => !$("problem").hidden && $("problem").classList.contains("problem");
const shown = id => !$(id).hidden;
const chips = () => $("chips").querySelectorAll("input");
const names = () => shown("chips") ? chips().filter(c => !c.parentNode.hidden).map(c => c.getAttribute("data-label")) : [];
const chip = name => chips().find(c => c.getAttribute("data-label") === name);
const chosen = () => chips().filter(c => c.checked).map(c => c.getAttribute("data-label"));
const prefix = name => $("prefix").querySelectorAll("input").find(c => c.getAttribute("data-prefix") === name);
const prefixes = () => shown("prefix-row") ? $("prefix").querySelectorAll("input").filter(c => !c.parentNode.hidden).map(c => c.getAttribute("data-prefix")) : [];
const rows = () => shown("matches") ? $("matches").children.map(row => row.textContent) : [];
const activeRow = () => $("matches").children.filter(row => row.getAttribute("aria-selected") === "true").map(row => row.textContent).join();
const drawn = () => [$("draw-label").textContent, $("draw-value").textContent];
const newLine = () => shown("problem") && $("problem").classList.contains("sp-fresh") ? $("problem").textContent : "";
const notThere = (label, symbol = "Level Target") => label + " is new to the symbol " + symbol + ". Placing it adds the label for everybody in this project.";
const CLOSED = "The symbol Level Target takes no new labels.";
const bare = () => $("drawing").classList.contains("sp-bare");
const option = (menu, words) => $(menu).children.find(o => o.textContent === words).value;
const focus = () => document.activeElement.getAttribute("data-label") !== null ? "chip " + document.activeElement.getAttribute("data-label") : document.activeElement.id;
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
            with tempfile.TemporaryDirectory(prefix="sp-page-") as folder:
                script = Path(folder, "page.js")
                script.write_text(code, encoding="utf-8")
                errors = Path(folder, "errors.txt")
                said = []
                with errors.open("w", encoding="utf-8") as log:
                    process = subprocess.Popen([NODE, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, encoding="utf-8")
                    stop = threading.Timer(90, process.kill)
                    stop.start()
                    try:
                        for line in process.stdout:
                            if not line.startswith("\x01"):
                                said.append(line)
                                continue
                            message = json.loads(line[1:])
                            if "control" in message:
                                CONTROLS[message["control"]](host, *message["args"])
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
                self.assertEqual(process.returncode, 0, "".join(said) + errors.read_text(encoding="utf-8")[-3000:])
        finally:
            host.close()


def _mixed(first, second, share):
    """color-mix(in srgb, first share, second), as the page writes it."""
    return type(first)(*(round(a * share + b * (1 - share)) for a, b in zip(first.rgba[:3], second.rgba[:3])))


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
        for part in ('class="ws-header"', 'class="ws-wordmark"', 'class="ws-motion"', 'data-usage="one-time"', "ws-actions", "ws-search", "ws-segment", "/bridge.js", "/tool-ui.js", "/motion.js", "/workspace.css"):
            self.assertIn(part, page)
        self.assertNotIn("ws-rail", page)          # one column
        self.assertNotRegex(rendered()["tool.js"], r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\b(confirm|alert|prompt)\(|animate")

    def test_text_is_never_under_12px_and_colors_come_from_tokens(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            with self.subTest(profile=name):
                self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
                for size in re.findall(r"font(?:-size)?:[^;{}]*?\b(\d+(?:\.\d+)?)px", css):
                    self.assertGreaterEqual(float(size), 12, size)
                self.assertIn("forced-colors", css)
                for selector in re.findall(r"^\.([\w-]+)", css, flags=re.M):
                    self.assertRegex(selector, r"^(sp|ws)(-|$)")
            sizes = re.findall(r"--%s-font-size-[\w-]+: (\d+(?:\.\d+)?)px" % name, assets(name)["tool.css"])
            self.assertGreaterEqual(min(map(float, sizes)), 12)

    def test_words_and_marks_can_be_seen_in_both_profiles(self):
        for name in PROFILES:
            tokens = profile(name).tokens
            ink, muted, card, paper, sunken = (tokens.color("color." + key) for key in
                                               ("text.primary", "text.secondary", "surface.card", "surface.default", "surface.sunken"))
            with self.subTest(profile=name):
                for text_color, ground in ((ink, card), (ink, paper), (muted, card), (muted, paper), (card, ink), (_mixed(muted, ink, .75), sunken)):
                    self.assertGreaterEqual(contrast_ratio(text_color, ground), 4.5)
                for mark in (tokens.color("color.line.strong"), tokens.color("color.status.danger.fg"), tokens.color("color.focus.ring")):
                    self.assertGreaterEqual(contrast_ratio(mark, card), 3)

    @unittest.skipUnless(NODE, "Node required")
    def test_the_script_parses_for_both_profiles(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                result = subprocess.run([NODE, "--check", "-"], input=rendered(name)["tool.js"], capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(NODE, "Node required")
class FirstScreenTests(NodeCase):
    def test_a_counter_opens_with_the_best_label_chosen_and_focused(self):
        self.run_page(r'''
assert.ok(locked(run())); assert.equal(state(), "Reading the project…"); assert.ok($("main-body").inert);
assert.deepEqual(spoken, []);
await flush();
assert.deepEqual(last("init_data").kwargs, {});
await serve("init_data");
assert.ok(!$("main-body").inert);
assert.equal($("what").textContent, "Casework: CG - Base Cabinet");
assert.deepEqual(names(), ["COUNTER", "BACKSPLASH", "CABINET", ""]);
assert.equal(chip("").parentNode.textContent, "No label");
assert.deepEqual(chosen(), ["COUNTER"]); assert.equal(focus(), "chip COUNTER");
assert.deepEqual(last("labels").kwargs, {kind: last("labels").kwargs.kind});
assert.deepEqual(spoken, [], "nothing is said before the first answer");
await serve("labels");
assert.deepEqual([last("preview").kwargs.label, last("preview").kwargs.prefix], ["COUNTER", "T.O."], "the symbol has it with this one");
await serve();
assert.deepEqual(drawn(), ["T.O. COUNTER", "3'-0\""]);
assert.equal($("drawing").getAttribute("aria-label"), "What it will look like: T.O. COUNTER, 3'-0\"");
assert.equal(newLine(), "");
assert.ok(shown("prefix-row")); assert.ok(prefix("T.O.").checked);
assert.equal($("more-summary").textContent, "Target, from Level 1");
assert.ok(!shown("more-panel")); assert.equal($("more").getAttribute("aria-expanded"), "false");
assert.ok(!locked(run())); assert.equal(problem(), ""); assert.equal(label(), "Place it");
assert.equal(state(), "");
assert.deepEqual(spoken, ["Ready. T.O. COUNTER, 3'-0\"."]);
assert.equal($("matches").hidden, true);
''')

    def test_a_ceiling_has_a_label_that_takes_no_prefix(self):
        self.run_page(r'''
await open();
assert.deepEqual(names(), ["FINISH CEILING", "SOFFIT", ""]); assert.deepEqual(chosen(), ["FINISH CEILING"]);
assert.ok(!shown("prefix-row"), "it takes none");
assert.deepEqual(drawn(), ["FINISH CEILING", "9'-0\""]);
// That pressing adds a label for everybody is said in the foot, which is always in sight, and only there.
assert.equal(newLine(), notThere("FINISH CEILING")); assert.equal($("new-line"), null);
assert.ok(!danger()); assert.equal(run().getAttribute("aria-describedby"), "problem");
assert.equal(label(), "Add label and place it"); assert.ok(!locked(run()));
assert.equal(spoken[0], "Ready. 9'-0\". " + notThere("FINISH CEILING"));
tap(chip("SOFFIT")); await serve();
assert.ok(shown("prefix-row")); assert.equal(newLine(), "", "the symbol has it"); assert.equal(problem(), ""); assert.equal(label(), "Place it");
''', "ceiling")

    def test_without_a_suggestion_nothing_is_chosen_and_the_search_has_the_keyboard(self):
        self.run_page(r'''
await open();
assert.deepEqual(names(), [""]); assert.deepEqual(chosen(), []); assert.equal(focus(), "search");
assert.deepEqual(drawn(), ["", "3'-0\""]);
assert.equal($("drawing").getAttribute("aria-label"), "What it will look like: no label, 3'-0\"");
assert.ok(locked(run())); assert.equal(problem(), "Choose a label, or No label."); assert.ok(!danger());
assert.ok(!shown("prefix-row"));
assert.deepEqual(spoken, ["Ready. 3'-0\". Choose a label, or No label."]);
tap(run()); nothingWaits("execute");
tap(chip(""));
assert.ok(!locked(run())); assert.equal(problem(), "");
nothingWaits("preview");                      // without a label it is what is shown already
''', "unknown")

    def test_a_type_without_a_symbol_starts_without_a_label(self):
        self.run_page(r'''
await control("start_without_symbol");
await open();
assert.ok(shown("labels") && !shown("no-symbols"), "other types can have a label");
assert.deepEqual(chosen(), [""]); assert.ok(!locked(run())); assert.equal(newLine(), ""); assert.ok(!shown("prefix-row"));
assert.equal($("type").children[0].textContent, "No Symbol (no label)");
tap(chip("COUNTER")); await serve();
assert.match(problem(), /^This type has no symbol/); assert.ok(danger() && locked(run()));
assert.ok(bare()); assert.deepEqual(drawn(), ["", "3'-0\""], "only the number stays");
tap(run()); nothingWaits("execute"); assert.equal(focus(), "type"); assert.ok(shown("more-panel"));
''')

    def test_a_project_without_any_symbol_offers_no_labels(self):
        self.run_page(r'''
await open();
assert.ok(!shown("labels"), "no buttons and no search"); assert.ok(!shown("prefix-row"));
assert.ok(shown("no-symbols"));
assert.equal($("no-symbols").textContent, "This project's spot elevation types have no symbol, so there is no label to choose. Only the number is placed.");
assert.equal(focus(), "btn-place"); assert.ok(!locked(run())); assert.equal(problem(), ""); assert.equal(newLine(), "");
assert.ok(bare()); assert.deepEqual(drawn(), ["", "3'-0\""]);
press("Enter"); assert.equal(last("execute").kwargs.label, "");
await serve("execute"); assert.equal(sent("close_window").length, 1);
''', "plain")

    def test_the_drawing_has_a_target_only_with_a_symbol(self):
        self.run_page(r'''
await open();
assert.ok(!bare());
tap(chip("")); await serve();
assert.ok(bare(), "this type shows nothing without a label");
assert.deepEqual(drawn(), ["", "3'-0\""]);
assert.equal($("drawing").getAttribute("aria-label"), "What it will look like: no label, 3'-0\"");
tap(chip("COUNTER")); assert.ok(!bare(), "a label needs one"); assert.equal(drawn()[0], "T.O. COUNTER");
await serve(); assert.ok(!bare());
''')
        css = rendered()["tool.css"]
        self.assertRegex(css, r"\.sp-bare \.sp-spot__label, \.sp-bare \.sp-target \{ display: none; \}")
        self.assertRegex(css, r"\.sp-bare \.sp-spot__value \{ order: -1;")

    def test_a_symbol_with_many_labels_offers_six_at_most(self):
        self.run_page(r'''
await open();
type("label number");
assert.equal(rows().length, 8, "six, what was typed, and that more fit");
assert.equal(rows()[0], "T.O. LABEL NUMBER 1"); assert.equal(rows()[6], "Use LABEL NUMBER");
assert.equal(rows()[7], "More labels match. Type more letters.");
const more = $("matches").children[7];
assert.equal(more.getAttribute("role"), "presentation", "not an option");
// The line stays at the bottom of the list, so the list scrolls a row to above it and not under it.
$("matches").clientHeight = 100; $("matches").scrollTop = 0; more.offsetHeight = 40;
$("matches").children.slice(0, 7).forEach((row, at) => { row.offsetTop = 30 * at; row.offsetHeight = 30; });
for (let i = 0; i < 9; i++) press("ArrowDown");
assert.equal($("matches").scrollTop, 30 * 7 - 100 + 40);
assert.equal(activeRow(), "Use LABEL NUMBER"); assert.equal($("search").getAttribute("aria-activedescendant"), "match-6");
assert.equal(more.getAttribute("aria-selected"), null);
dispatch(more, "click"); assert.equal($("search").value, "label number"); assert.ok(shown("matches"), "it can't be chosen");
await wait(600);
assert.equal(spoken[spoken.length - 1], "More than 6 labels fit.");
assert.ok(!spoken.some(w => / to choose\.$/.test(w)));
type("label number 200"); await wait(600);
assert.deepEqual(rows(), ["T.O. LABEL NUMBER 200"], "it is there, so nothing is offered");
assert.equal(spoken[spoken.length - 1], "1 label to choose.");
''', "long")

    def test_six_labels_that_fit_are_all_of_them(self):
        self.run_page(r'''
await open();
type("r");
assert.equal(rows().length, 7, "six, and what was typed"); assert.equal(rows()[6], "Use R");
type("s");
assert.equal(rows()[rows().length - 1], "More labels match. Type more letters.");
''')
        self.assertRegex(rendered()["tool.css"], r"\.sp-matches__more \{ position: sticky; bottom: 0;")

    def test_a_refusal_is_never_beside_the_line_about_a_new_label(self):
        self.run_page(r'''
await open();
tap(chip("CABINET")); await serve();
assert.equal(newLine(), notThere("CABINET"));
tap(run()); await answer(waiting("execute"), {made: "", why: "Revit didn't add the label."});
await settle();
assert.equal(problem(), "Revit didn't add the label."); assert.ok(danger());
assert.equal(newLine(), "");
tap(chip("BACKSPLASH")); await serve();
assert.equal(newLine(), notThere("BACKSPLASH"), "back with the next choice");
''')


@unittest.skipUnless(NODE, "Node required")
class ChoosingTests(NodeCase):
    def test_enter_right_away_places_a_label_that_the_symbol_has(self):
        self.run_page(r'''
await control("have_label", "COUNTER");
await flush(); await serve("init_data");
assert.equal(focus(), "chip COUNTER");
assert.ok(press("Enter").defaultPrevented);
nothingWaits("execute"); assert.ok(!locked(run()));
await serve("labels"); await serve();
assert.deepEqual(last("execute").kwargs.label, "COUNTER");
assert.equal(label(), "Placing it…");
await serve("execute");
assert.equal(sent("close_window").length, 1);
''')

    def test_enter_right_away_waits_for_a_look_at_a_new_label(self):
        self.run_page(r'''
await flush(); await serve("init_data");
tap(prefix("B.O.")); press("Enter"); await serve("labels"); await serve();
nothingWaits("execute"); assert.equal(newLine(), notThere("B.O. COUNTER"));
press("Enter"); waiting("execute");
''')

    def test_a_held_enter_and_one_on_a_button_dont_place(self):
        self.run_page(r'''
await open();
press("Enter", {repeat: true}); nothingWaits("execute");
moveFocus($("btn-cancel")); press("Enter"); nothingWaits("execute"); assert.equal(sent("close_window").length, 1);
moveFocus($("more")); press("Enter"); nothingWaits("execute"); assert.ok(shown("more-panel"));
moveFocus($("type")); $("type").listOpen = true; press("Enter"); nothingWaits("execute");
$("type").listOpen = false; press("Enter"); waiting("execute");
''')

    def test_the_suggested_buttons_and_no_label(self):
        self.run_page(r'''
await open();
tap(chip("CABINET"));
assert.deepEqual(chosen(), ["CABINET"]); assert.equal(drawn()[0], "CABINET", "drawn at once");
await serve();
assert.equal(newLine(), notThere("CABINET"));
tap(chip("")); await serve();
assert.deepEqual(chosen(), [""]); assert.deepEqual(drawn(), ["", "3'-0\""]); assert.equal(newLine(), "");
assert.ok(!shown("prefix-row")); assert.ok(!locked(run()));
assert.equal(last("preview").kwargs.label, "");
''')

    def test_searching_lists_what_the_symbol_has_first_and_offers_what_was_typed(self):
        self.run_page(r'''
await open();
type("ba");
assert.deepEqual(rows(), ["BAR", "BACK", "BACKSPLASH", "BANQUETTE", "Use BA"], "what the symbol has, then by name");
assert.equal($("search").getAttribute("aria-expanded"), "true");
assert.equal($("search").getAttribute("aria-activedescendant"), "match-0");
type("zed");                                  // nothing fits: only what was typed
assert.deepEqual(rows(), ["Use ZED"]);
type("fit");                                  // anywhere in the word
assert.deepEqual(rows(), ["SOFFIT", "Use FIT"]);
type("bar");
assert.deepEqual(rows(), ["BAR"], "it is there, so nothing is offered");
type("");
assert.ok(!shown("matches")); assert.equal($("search").getAttribute("aria-expanded"), "false");
await wait(600);
''')

    def test_arrows_move_and_enter_takes_without_placing(self):
        self.run_page(r'''
await open();
type("ba"); assert.equal(activeRow(), "BAR");
press("ArrowDown"); assert.equal(activeRow(), "BACK");
press("ArrowDown"); press("ArrowUp"); assert.equal(activeRow(), "BACK");
press("ArrowUp"); press("ArrowUp"); assert.equal(activeRow(), "BAR", "no further");
press("Enter");
nothingWaits("execute");
assert.deepEqual(names(), ["COUNTER", "BACKSPLASH", "CABINET", "BAR", ""], "it joins the buttons");
assert.deepEqual(chosen(), ["BAR"]); assert.equal(focus(), "chip BAR"); assert.equal($("search").value, ""); assert.ok(!shown("matches"));
await serve(); assert.equal(drawn()[0], "BAR"); assert.equal(newLine(), "");
press("Enter", {repeat: true}); nothingWaits("execute");
press("Enter"); assert.equal(last("execute").kwargs.label, "BAR");
''')

    def test_a_row_can_be_clicked_and_a_suggested_label_is_not_added_twice(self):
        self.run_page(r'''
await open();
type("back");
const row = $("matches").children.find(r => r.textContent === "BACKSPLASH");
assert.ok(dispatch($("matches"), "mousedown").defaultPrevented, "the keyboard stays in the field");
dispatch(row, "click"); await flush();
assert.deepEqual(names(), ["COUNTER", "BACKSPLASH", "CABINET", ""]);
assert.deepEqual(chosen(), ["BACKSPLASH"]);
await serve(); assert.equal(drawn()[0], "BACKSPLASH");
''')

    def test_an_own_label(self):
        self.run_page(r'''
await open();
type("  ledge ");
assert.deepEqual(rows(), ["Use LEDGE"]);
press("Enter"); await serve();
assert.deepEqual(chosen(), ["LEDGE"]); assert.equal(drawn()[0], "LEDGE");
assert.equal(newLine(), notThere("LEDGE"));
assert.equal(chip("LEDGE").parentNode.textContent, "LEDGE");
press("Enter"); await serve("execute");
assert.equal(sent("close_window").length, 1);
''')

    def test_a_prefix_that_is_typed_with_a_label_sets_it(self):
        self.run_page(r'''
await open();
type("t.o. ledge");
assert.deepEqual(rows(), ["Use T.O. LEDGE"]);
press("Enter"); await serve();
assert.ok(prefix("T.O.").checked); assert.deepEqual(chosen(), ["LEDGE"]);
assert.deepEqual([last("preview").kwargs.label, last("preview").kwargs.prefix], ["LEDGE", "T.O."]);
assert.equal(drawn()[0], "T.O. LEDGE"); assert.equal(newLine(), notThere("T.O. LEDGE"));
type("b.o. cou");
assert.deepEqual(rows(), ["B.O. COUNTER", "Use B.O. COU"]);
press("Enter"); await serve();
assert.ok(prefix("B.O.").checked); assert.equal(drawn()[0], "B.O. COUNTER");
type("t.o. fin");
assert.equal(rows()[0], "T.O. FIN FLOOR", "one label as a whole");
press("Enter"); await serve();
assert.deepEqual(chosen(), ["T.O. FIN FLOOR"]); assert.ok(!shown("prefix-row"));
assert.equal(last("preview").kwargs.prefix, ""); assert.equal(drawn()[0], "T.O. FIN FLOOR");
tap(chip("COUNTER")); await serve();
assert.ok(prefix("B.O.").checked, "the last prefix is still chosen"); assert.equal(drawn()[0], "B.O. COUNTER");
''')

    def test_a_label_comes_with_the_prefix_that_the_symbol_has_it_with(self):
        self.run_page(r'''
await open();
type("coun"); assert.deepEqual(rows(), ["T.O. COUNTER", "Use COUN"]);
tap(chip("CABINET")); await serve();
assert.ok(prefix("").checked, "it isn't there in any way"); assert.equal(drawn()[0], "CABINET");
tap(chip("COUNTER")); await serve(); assert.equal(drawn()[0], "T.O. COUNTER");
tap(prefix("B.O.")); await serve(); tap(chip("CABINET")); await serve();
assert.equal(drawn()[0], "B.O. CABINET", "a prefix that was chosen stays");
type("coun"); assert.deepEqual(rows(), ["B.O. COUNTER", "Use B.O. COUN"]);
''')

    def test_the_prefix_comes_and_goes(self):
        self.run_page(r'''
await open();
tap(prefix("")); await serve();
assert.equal(drawn()[0], "COUNTER"); assert.equal(newLine(), notThere("COUNTER"));
tap(prefix("T.O.")); await serve();
assert.equal(drawn()[0], "T.O. COUNTER"); assert.equal(newLine(), "", "the symbol has T.O. Counter");
assert.equal($("prefix").style["--i"], "1");
tap(chip("")); await serve();
assert.ok(!shown("prefix-row"));
tap(chip("COUNTER")); await serve();
assert.ok(shown("prefix-row")); assert.ok(prefix("T.O.").checked); assert.equal(drawn()[0], "T.O. COUNTER");
tap(prefix("")); await serve(); assert.equal(drawn()[0], "COUNTER");
''')

    def test_text_left_in_the_search_holds_the_button_back(self):
        self.run_page(r'''
await open();
type("ledge"); assert.ok(locked(run()));
assert.equal(problem(), "Choose a label from the list, or clear the field."); assert.ok(!danger());
moveFocus(chip("COUNTER")); assert.ok(!shown("matches")); assert.equal($("search").value, "ledge");
press("Enter"); nothingWaits("execute");
assert.equal(focus(), "search"); assert.deepEqual(rows(), ["Use LEDGE"]);
tap(run()); nothingWaits("execute");
moveFocus($("search")); press("Escape");
assert.equal($("search").value, ""); assert.ok(!locked(run())); assert.equal(problem(), "");
assert.equal(sent("close_window").length, 0);
''')

    def test_enter_in_a_field_with_a_closed_list_opens_it_and_in_an_empty_one_places(self):
        self.run_page(r'''
await open();
moveFocus($("search")); press("Enter"); waiting("execute");
''')


@unittest.skipUnless(NODE, "Node required")
class ClosedSymbolTests(NodeCase):
    def test_only_the_suggestions_that_the_symbol_has_are_buttons_and_nothing_new_can_be_used(self):
        self.run_page(r'''
await open();
assert.deepEqual(names(), ["COUNTER", ""], "it has no BACKSPLASH and no CABINET");
assert.deepEqual(chosen(), ["COUNTER"]); assert.equal(focus(), "chip COUNTER"); assert.deepEqual(drawn(), ["T.O. COUNTER", "3'-0\""]);
assert.deepEqual(prefixes(), [], "it has it one way only"); assert.equal(last("preview").kwargs.prefix, "T.O.");
assert.ok(!shown("closed") && shown("combo")); assert.equal(problem(), ""); assert.equal(label(), "Place it");
type("ledge");
assert.deepEqual(rows(), [CLOSED], "in place of Use LEDGE");
assert.equal($("matches").children[0].getAttribute("role"), "presentation");
assert.equal($("search").getAttribute("aria-activedescendant"), null);
dispatch($("matches").children[0], "click"); press("ArrowDown"); press("Enter");
assert.equal($("search").value, "ledge"); assert.deepEqual(names(), ["COUNTER", ""]); nothingWaits("preview"); nothingWaits("execute");
assert.equal(spoken[spoken.length - 1], CLOSED);
type("b.o. cou");                              // it doesn't have it that way
assert.deepEqual(rows(), ["T.O. COUNTER", CLOSED]);
await wait(600); assert.equal(spoken[spoken.length - 1], "1 label to choose. " + CLOSED);
press("Enter"); assert.deepEqual(chosen(), ["COUNTER"]); assert.equal(drawn()[0], "T.O. COUNTER");
type("bar"); assert.deepEqual(rows(), ["BAR"]); press("Enter"); await serve();
assert.deepEqual(names(), ["COUNTER", "BAR", ""]); assert.deepEqual(chosen(), ["BAR"]);
''', "locked")

    def test_before_it_offers_only_what_the_label_is_there_with(self):
        self.run_page(r'''
await control("lock_with_two_ways");
await open();
assert.deepEqual(prefixes(), ["T.O.", "B.O."], "not Nothing");
assert.equal($("prefix").style["--n"], "2"); assert.equal($("prefix").style["--i"], "0");
tap(prefix("B.O.")); await serve();
assert.equal(drawn()[0], "B.O. COUNTER"); assert.equal($("prefix").style["--i"], "1"); assert.equal(newLine(), "");
tap(chip("")); await serve(); assert.deepEqual(prefixes(), []);
''')

    def test_without_a_suggestion_that_it_has_nothing_is_chosen(self):
        self.run_page(r'''
await control("lock_without_counter");
await open();
assert.deepEqual(names(), [""]); assert.deepEqual(chosen(), []); assert.equal(focus(), "search");
assert.equal(problem(), "Choose a label, or No label."); assert.ok(locked(run()));
assert.equal(last("preview").kwargs.label, "");
''')

    def test_an_enter_for_a_label_that_it_turns_out_not_to_have_places_nothing(self):
        self.run_page(r'''
await control("lock");
await flush(); await serve("init_data");
assert.equal(focus(), "chip FINISH CEILING");
press("Enter");
await settle();
assert.deepEqual(names(), ["SOFFIT", ""]); assert.deepEqual(chosen(), ["SOFFIT"]); assert.equal(focus(), "chip SOFFIT");
assert.equal(sent("execute").length, 0, "the press was for another label");
press("Enter"); assert.equal(last("execute").kwargs.label, "SOFFIT");
''', "ceiling")

    def test_a_symbol_that_revit_doesnt_open_leaves_only_the_number(self):
        self.run_page(r'''
await open();
const why = "Revit doesn't open the symbol Level Target: The family is not editable. So its labels can't be read.";
assert.ok(shown("closed")); assert.equal($("closed").textContent, why);
assert.deepEqual(names(), []); assert.ok(!shown("combo") && !shown("field-name") && !shown("prefix-row"));
assert.equal(focus(), "btn-place"); assert.ok(bare()); assert.deepEqual(drawn(), ["", "3'-0\""]);
assert.equal(problem(), ""); assert.ok(!locked(run())); assert.equal(label(), "Place it");
assert.equal(spoken[0], "Ready. 3'-0\". " + why);
// Another type under More brings back what there is for it, and what was chosen.
tap($("more")); choose($("type"), option("type", "No Symbol (no label)")); await settle();
assert.ok(shown("chips") && shown("combo") && !shown("closed")); assert.deepEqual(chosen(), ["COUNTER"]);
assert.match(problem(), /^This type has no symbol/);
choose($("type"), option("type", "Target")); await settle();
assert.ok(!shown("chips") && shown("closed")); assert.equal(problem(), "");
moveFocus(document.body); press("Enter");
assert.equal(last("execute").kwargs.label, "");
await serve("execute"); assert.equal(sent("close_window").length, 1);
''', "unread")

    def test_a_label_that_cant_be_a_name_stays_in_the_field_and_says_why(self):
        self.run_page(r'''
await open();
const NAMES = "Revit takes none of these in the name of a label: \\ : { } [ ] | ; < > ? ` ~";
const why = () => shown("search-why") ? $("search-why").textContent : "";
for (const [words, reason] of [["a/b:c", NAMES], ["shelf {1}", NAMES], ["x".repeat(95), "A label can have up to 60 letters, with what stands before it."]]) {
  type(words); press("Enter");
  press("Enter");                                  // a second one does nothing while Revit is asked
  assert.equal(sent("preview").filter(m => !m.answered).length, 1);
  await serve();
  assert.deepEqual(names(), ["COUNTER", "BACKSPLASH", "CABINET", ""], "it is no button");
  assert.deepEqual(chosen(), ["COUNTER"]); assert.equal($("search").value, words); assert.equal(focus(), "search");
  assert.equal(why(), reason); assert.equal(spoken[spoken.length - 1], reason);
  assert.equal($("search").getAttribute("aria-invalid"), "true"); assert.equal($("search").getAttribute("aria-describedby"), "search-why");
  assert.ok(!shown("matches"), "nothing to use"); assert.ok(locked(run()));
  press("Enter"); nothingWaits("execute"); nothingWaits("preview"); assert.equal(spoken[spoken.length - 1], reason);
  moveFocus(chip("COUNTER")); assert.equal(why(), reason); moveFocus($("search")); assert.ok(!shown("matches"));
}
type("shelf"); assert.equal(why(), ""); assert.equal($("search").getAttribute("aria-invalid"), null);
assert.deepEqual(rows(), ["Use SHELF"]);
press("Enter"); await serve(); assert.deepEqual(chosen(), ["SHELF"]); assert.equal(why(), "");
''')

    def test_an_answer_about_a_label_that_has_been_typed_over_is_dropped(self):
        self.run_page(r'''
await open();
type("ledge"); press("Enter");
type("ledger");
await serve();
assert.deepEqual(names(), ["COUNTER", "BACKSPLASH", "CABINET", ""]); assert.equal($("search").value, "ledger");
nothingWaits("preview");
''')


@unittest.skipUnless(NODE, "Node required")
class SmallWindowTests(NodeCase):
    ONE_COLUMN = "window.matchMedia = query => ({matches: query === '(max-width: 760px)', addEventListener() {}});"

    def test_in_one_column_the_page_scrolls_only_when_the_list_doesnt_fit(self):
        self.run_page(r'''
await open();
const went = []; window.scrollTo = (x, y) => { went.push(y); window.scrollY = y; };
window.innerHeight = 682; window.scrollY = 0;
$("foot").rect = {top: 620}; $("matches").rect = {top: 150, height: 232};
type("zz");
assert.equal($("combo").scrolled, undefined, "it fits, so nothing moves"); assert.ok(!$("room").style.height);
press("Escape"); assert.deepEqual(went, []);
// A little too long: the list is shorter and scrolls itself, and the page stays.
$("foot").rect = {top: 360};
type("ba");
assert.equal($("combo").scrolled, undefined); assert.equal($("matches").style.maxHeight, "202px");
press("Escape"); assert.deepEqual(went, []);
window.innerHeight = 341; $("foot").rect = {top: 300};
window.scrollY = 40; type("ba"); window.scrollY = 300;
assert.deepEqual($("combo").scrolled, {block: "start"}, "the field goes to the top");
assert.equal($("room").style.height, "341px", "so that the page can scroll that far");
assert.equal($("matches").style.maxHeight, "142px");
$("foot").rect = {top: 500}; windowEvent("resize");
assert.equal($("matches").style.maxHeight, "", "it fits, so the style sheet's height stands");
press("Escape");
assert.deepEqual(went, [40]); assert.equal($("room").style.height, "");
''', before=self.ONE_COLUMN)

    def test_where_the_page_was_is_kept_until_the_field_is_left(self):
        self.run_page(r'''
await open();
const went = []; window.scrollTo = (x, y) => { went.push(y); window.scrollY = y; };
window.innerHeight = 341; $("foot").rect = {top: 300}; $("matches").rect = {top: 150, height: 232};
const scrolled = () => { moveFocus(document.body); went.length = 0; window.scrollY = 40; moveFocus($("search")); type("ba"); window.scrollY = 300; };
// After a choice, also when the list was gone for a moment while typing.
scrolled(); type("b.o. "); assert.ok(!shown("matches")); type("b.o. shelf"); assert.deepEqual(went, []);
press("Enter"); await serve();
assert.deepEqual(went, [40]); assert.equal(focus(), "chip SHELF");
// When the keyboard goes elsewhere.
scrolled(); moveFocus($("more"));
assert.deepEqual(went, [40]); assert.equal($("room").style.height, "");
// With the mouse, not before the click is over: the page would move what is being clicked.
scrolled(); dispatch($("more"), "pointerdown"); moveFocus($("more"));
assert.deepEqual(went, []); assert.equal($("room").style.height, "341px");
dispatch($("more"), "pointerup"); assert.deepEqual(went, []);
await wait(0); assert.deepEqual(went, [40]);
// A click in the field itself leaves the page.
scrolled(); tap($("search")); await wait(0); assert.deepEqual(went, []);
''', before=self.ONE_COLUMN)

    def test_in_a_wide_window_the_page_stays_where_it_is(self):
        self.run_page(r'''
await open();
$("foot").rect = {top: 300}; $("matches").rect = {top: 150, height: 232};
type("ba");
assert.equal($("combo").scrolled, undefined); assert.ok(!$("matches").style.maxHeight); assert.ok(!$("room").style.height);
''')


@unittest.skipUnless(NODE, "Node required")
class TypeAndLevelTests(NodeCase):
    def test_another_level_and_another_type(self):
        self.run_page(r'''
await open();
tap($("more")); assert.ok(shown("more-panel"));
assert.deepEqual($("level").children.map(o => o.textContent), ["Basement", "Level 1", "Level 2"]);
assert.deepEqual($("type").children.map(o => o.textContent), ["No Symbol (no label)", "Project", "Target", "Target Plain"]);
choose($("level"), option("level", "Basement"));
assert.equal(drawn()[1], "", "a height that isn't known yet isn't shown");
await serve();
assert.equal(drawn()[1], "13'-0\""); assert.equal($("more-summary").textContent, "Target, from Basement");
choose($("type"), option("type", "Project"));
assert.equal(last("labels").kwargs.kind, Number($("type").value), "labels of the new type first");
nothingWaits("preview");
await serve("labels"); await serve();
assert.ok(!shown("level-row")); assert.match($("level-note").textContent, /not from a level\.$/);
assert.equal(drawn()[1], "3'-0\""); assert.equal($("more-summary").textContent, "Project");
assert.deepEqual(chosen(), ["COUNTER"], "the choice stays");
choose($("type"), option("type", "No Symbol (no label)")); await serve("labels"); await serve();
assert.match(problem(), /^This type has no symbol/); assert.ok(locked(run()));
assert.ok(shown("level-row")); assert.ok(!shown("level-note"));
''')

    def test_the_drawing_says_after_half_a_second_that_revit_is_trying(self):
        self.run_page(r'''
await open();
tap($("more")); choose($("level"), option("level", "Level 2"));
await wait(499); assert.ok(!shown("slow"));
await wait(2); assert.ok(shown("slow")); assert.equal(spoken[spoken.length - 1], "Trying it in Revit.");
press("Enter"); nothingWaits("execute");
assert.equal(spoken[spoken.length - 1], "Revit is still trying it. Press Place it when the drawing shows it.");
await serve(); assert.ok(!shown("slow")); assert.equal(drawn()[1], "-11'-0\"");
nothingWaits("execute");
''')

    def test_one_call_at_a_time_and_only_the_last_answer_counts(self):
        self.run_page(r'''
await open();
tap(chip("CABINET"));
tap(chip("BACKSPLASH"));
assert.equal(open_calls().length, 1);
await serve();
assert.deepEqual(chosen(), ["BACKSPLASH"]); assert.equal(newLine(), "", "nothing from the old answer");
assert.equal(open_calls().length, 1); assert.equal(last("preview").kwargs.label, "BACKSPLASH");
await serve();
assert.equal(newLine(), notThere("BACKSPLASH"));
tap(chip("CABINET")); tap(chip("BACKSPLASH"));
await wait(600); assert.ok(shown("slow"));
await serve();
assert.equal(open_calls().length, 0, "back at what is shown");
assert.ok(!shown("slow")); assert.equal(newLine(), notThere("BACKSPLASH"));
''')

    def test_a_slow_first_look_is_shown_but_not_said(self):
        self.run_page(r'''
await flush(); await serve("init_data"); await serve("labels");
await wait(600); assert.ok(shown("slow")); assert.deepEqual(spoken, []);
await serve(); assert.ok(!shown("slow")); assert.match(spoken[0], /^Ready\./);
''')

    def test_a_late_failure_is_not_shown(self):
        self.run_page(r'''
await open();
tap(chip("CABINET")); const old = waiting("preview");
tap(chip("BACKSPLASH"));
await answer(old, null, "Revit is busy.");
assert.equal(problem(), "");
await serve(); assert.match(newLine(), /^BACKSPLASH/);
''')


@unittest.skipUnless(NODE, "Node required")
class PlacingTests(NodeCase):
    def test_a_spot_that_is_made_closes_the_window_and_nothing_else_can_be_pressed(self):
        self.run_page(r'''
await open();
tap(run());
assert.deepEqual(last("execute").kwargs, {kind: last("preview").kwargs.kind, level: last("preview").kwargs.level, label: "COUNTER", prefix: "T.O."});
assert.equal(label(), "Placing it…"); assert.equal(state(), "");
assert.ok(locked(run()) && locked($("btn-cancel")) && $("main-body").inert);
assert.equal(spoken[spoken.length - 1], "Placing it.");
tap(run()); tap($("btn-cancel")); press("Enter");
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented);
windowEvent(NS + ":close-request", {cancelable: true});
assert.equal(sent("execute").length, 1); assert.equal(sent("close_window").length, 0);
const said = spoken.length;
await serve("execute");
assert.equal(sent("close_window").length, 1); assert.equal(spoken.length, said, "not another word");
assert.equal(label(), "Placing it…");
''')

    def test_a_window_that_cannot_close_after_placing_doesnt_trap_anybody(self):
        self.run_page(r'''
await open();
tap(prefix("")); await serve();
assert.equal(newLine(), notThere("COUNTER"));
tap(run()); await serve("execute");
await answer(waiting("close_window"), null, "Busy");
assert.equal(label(), "Place it"); assert.equal(problem(), "It is placed. Close this window."); assert.ok(!danger());
assert.equal(spoken[spoken.length - 1], problem()); assert.equal(newLine(), ""); assert.equal(state(), "");
assert.ok(locked(run()) && !locked($("btn-cancel"))); assert.equal($("btn-cancel").textContent, "Close");
assert.equal(focus(), "btn-cancel"); assert.equal(sent("client_error").length, 1);
tap(run()); moveFocus(document.body); press("Enter");
assert.equal(sent("execute").length, 1); assert.equal(open_calls().length, 0);
tap($("btn-cancel")); assert.equal(sent("close_window").length, 2);
windowEvent(NS + ":escape", {cancelable: true}); assert.equal(sent("close_window").length, 3);
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 4);
press("Escape"); assert.equal(sent("close_window").length, 5);
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.equal(problem(), "It is placed. Close this window.", "it never says that nothing is placed");
tap($("btn-cancel")); assert.equal(sent("close_window").length, 6);
''')

    def test_a_window_that_cannot_close_says_so(self):
        self.run_page(r'''
await open();
const STUCK = "This window didn't close. Use the X in its corner.";
tap($("btn-cancel")); await answer(waiting("close_window"), null, "Busy");
assert.equal(problem(), STUCK); assert.ok(danger()); assert.equal(spoken[spoken.length - 1], STUCK);
assert.ok(!locked(run()));
// Those words stood where the line about a new label stands, so a press shows that line first.
tap(run()); nothingWaits("execute"); assert.equal(newLine(), notThere("FINISH CEILING"));
tap(run()); waiting("execute");
''', "ceiling")

    def test_a_broken_page_that_cannot_close_says_so(self):
        self.run_page(r'''
await open();
windowEvent("error", {message: "boom", error: new Error("boom")});
tap($("btn-cancel")); await answer(waiting("close_window"), null, "Busy");
assert.match(problem(), /^The page stopped working.* This window didn't close\. Use the X in its corner\.$/);
''')

    def test_a_spot_that_revit_refuses(self):
        self.run_page(r'''
await open();
await control("refuse");
tap(chip("BACKSPLASH")); await serve();
tap(run()); await serve("execute");
assert.match(problem(), /^Revit can't put a spot elevation there:/); assert.ok(danger());
assert.equal(spoken[spoken.length - 1], problem());
assert.equal(focus(), "chip BACKSPLASH"); assert.equal(label(), "Place it"); assert.equal(state(), "");
assert.ok(!$("main-body").inert && !locked($("btn-cancel")));
assert.equal(sent("close_window").length, 0);
await settle();
assert.match(problem(), /^Revit can't put/, "it stays while nothing changes");
assert.equal(newLine(), "", "the label is in the symbol now");
tap(chip("COUNTER")); assert.equal(problem(), ""); await serve();
''')

    def test_a_first_read_that_fails_can_be_tried_again(self):
        self.run_page(r'''
await control("close_project", true);
await flush(); await serve("init_data");
assert.equal(problem(), "Revit couldn't show this. The project this window was opened from is closed. Close this window, too. Press Try again.");
assert.equal(label(), "Try again"); assert.ok(!locked(run())); assert.equal(state(), "Project not read");
assert.equal(sent("client_error").length, 1);
await control("close_project", false);
tap(run()); await settle();
assert.equal(label(), "Place it"); assert.equal(problem(), ""); assert.ok(!$("main-body").inert);
assert.deepEqual(chosen(), ["COUNTER"]);
''')

    def test_a_preview_that_fails_can_be_tried_again(self):
        self.run_page(r'''
await open();
await control("close_project", true);
tap(chip("CABINET")); await serve();
assert.equal(label(), "Try again"); assert.ok(!locked(run()) && danger());
await control("close_project", false);
press("Enter"); await settle();
assert.equal(label(), "Add label and place it"); assert.match(newLine(), /^CABINET/);
nothingWaits("execute"); assert.equal(sent("execute").length, 0);
''')

    def test_a_placing_that_fails_can_be_tried_again(self):
        self.run_page(r'''
await open();
tap(run());
await answer(waiting("execute"), null, "Revit is busy.");
assert.equal(problem(), "Revit didn't place it. Revit is busy. Press Try again.");
assert.equal(label(), "Try again"); assert.ok(!locked(run()) && !$("main-body").inert);
assert.equal(focus(), "chip COUNTER");
tap(run()); waiting("execute"); assert.equal(sent("execute").length, 2);
await serve("execute"); assert.equal(sent("close_window").length, 1);
''')

    def test_escape_closes_the_list_first_and_then_the_window(self):
        self.run_page(r'''
await open();
type("ba"); assert.ok(shown("matches"));
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented);
assert.ok(!shown("matches")); assert.equal($("search").value, ""); assert.equal(sent("close_window").length, 0);
moveFocus($("type")); $("type").listOpen = true;
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented); assert.equal(sent("close_window").length, 0, "the open menu first");
$("type").listOpen = false;
assert.ok(press("Escape").defaultPrevented); assert.equal(sent("close_window").length, 1);
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 2);
tap($("btn-cancel")); assert.equal(sent("close_window").length, 3);
''')

    def test_a_page_that_breaks_stops(self):
        self.run_page(r'''
await open();
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.equal(state(), "Stopped"); assert.ok($("main-body").inert); assert.ok(locked(run()));
assert.equal(focus(), "btn-cancel"); assert.match(problem(), /^The page stopped working, so nothing is placed\./);
assert.equal(spoken[spoken.length - 1], problem()); assert.ok(sent("client_error").some(m => m.kwargs.message === "boom"));
moveFocus(document.body); press("Enter"); tap(run()); nothingWaits("execute");
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 1);
''')

    def test_a_page_that_breaks_while_revit_places_says_to_look_at_the_view(self):
        self.run_page(r'''
await open();
tap(run());
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.match(problem(), /while Revit was placing it\. Check the view/);
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 1);
''')

    def test_outside_revit_it_says_so(self):
        self.run_page(r'''
assert.match(problem(), /^This window needs Revit\./); assert.equal(state(), "Stopped");
''', before="delete window.chrome.webview; window.chrome = {};")


@unittest.skipUnless(NODE, "Node required")
class SpokenTests(NodeCase):
    def test_only_what_is_new_is_said(self):
        self.run_page(r'''
await open();
tap(prefix("")); await serve();
assert.equal(spoken[spoken.length - 1], notThere("COUNTER"));
const before = spoken.length;
tap(prefix("T.O.")); await serve();
assert.equal(spoken.length, before, "the button says it, and the height is the same");
tap($("more")); choose($("level"), option("level", "Basement")); await serve();
assert.equal(spoken[spoken.length - 1], "13'-0\".", "the height, and not the label again");
assert.equal(spoken.filter(w => w.includes("13'-0\"")).length, 1);
''')

    def test_the_number_of_labels_is_said_once_when_the_typing_rests(self):
        self.run_page(r'''
await open();
type("b"); await wait(200); type("ba"); await wait(500);
assert.equal(spoken.filter(w => / to choose\.$/.test(w)).join(), "5 labels to choose.");
type("ban"); await wait(500); type("banq"); await wait(500);
assert.equal(spoken.filter(w => w === "2 labels to choose.").length, 1, "not repeated");
''')

    def test_the_second_firm_runs_the_same_page(self):
        self.run_page(r'''
await open();
tap(run()); await serve("execute");
assert.equal(sent("close_window").length, 1);
''', name="quillmoor")


if __name__ == "__main__":
    unittest.main()
