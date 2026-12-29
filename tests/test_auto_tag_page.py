"""Auto Tag's page: the generated HTML and script over a stand-in document, talking to the web kit's own bridge. The page runs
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

from formwork_engine.adapters.auto_tag import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from formwork_engine.tokens import contrast_ratio
from tests.support import revit_curves
from tests.support import revit_tags as rt
from tests.support.auto_tag import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "tool.js")
NODE = shutil.which("node")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- what happens outside the window
def step(host):
    return host.step()


def queued(host):
    return len(host.window.queue)


def closed(host):
    return host.window.closed


def changed(host):
    host.window.control.is_old = True           # as Revit's DocumentChanged does


def activate(host, name):
    """Somebody opens another view in Revit."""
    host.script.uidoc.ActiveView = host.doc.ActiveView = getattr(host.doc, name)


def away(host, yes):
    revit = host.script.revit
    if yes:
        host.was = revit.doc
        revit.doc = None
    else:
        revit.doc = host.was


def another_view(host):
    """Somebody puts another plan on the sheet."""
    host.doc.sheets[2].views = [*host.doc.sheets[2].views, host.doc.gross]


def unreadable(host):
    """A tag in Level 1 that Revit can't tell about."""
    rt.tagged(host.doc.level_1, host.doc.doors[0], host.doc.kinds.door).GetTaggedElementIds = lambda: 1 / 0


def unconfirmed(host):
    """Revit doesn't say that what it refused is gone."""
    host.doc.untaggable.add(host.doc.doors[0].Id.Value)
    db = sys.modules["pyrevit"].DB
    db.SubTransaction = type("Part", (db.SubTransaction,), {"RollBack": lambda part: "Error"})


def mended(host):
    host.doc.open_family = None


def break_pill(host):
    """The annotation that is nested in the furniture tag can't be opened."""
    original = rt.FamilyCopy.EditFamily

    def refuses(copy, family):
        if family._name == "Pill":
            raise rt.Refusal("This family is being edited.")
        return original(copy, family)
    rt.FamilyCopy.EditFamily = refuses
    host.restore = lambda: setattr(rt.FamilyCopy, "EditFamily", original)


def parameterless_view(host):
    """A plan with no value in the project's own parameter."""
    rt.ViewPlan(host.doc, "Roof", of_type=rt.ElementType(host.doc, "Floor Plan"))


def rename_type(host, kind, name):
    getattr(host.doc.kinds, kind)._name = name


def views_total(host):
    return len(host.window.control.scope["views"])


def tags_made(host):
    return len([each for each in host.doc.all() if isinstance(each, rt.Tag)])


def shown_view(host):
    return host.doc.ActiveView.Name


def selected_tags(host):
    return len(host.script.uidoc.Selection.keys)


def nested_link(host):
    """A linked model that this Revit can't look into."""
    link = rt.RevitLinkInstance(host.doc, rt.Document("Nested"))
    link.nested = True
    host.doc.level_1.shows.append(link)


def host_column(host):
    """A column in this model, beside those in the linked one."""
    host.doc.level_1.shows.append(rt.Thing(host.doc, "OST_StructuralColumns", "Post", (30, 3, 31, 4), 12))


def underlay(host):
    """Level 1 gets an underlay, and its chairs are on the level that shows through."""
    lower, upper = revit_curves.Level(host.doc, "Ground", 0.0), revit_curves.Level(host.doc, "First", 12.0)
    plan, db = host.doc.level_1, sys.modules["pyrevit"].DB
    for each in host.doc.first:
        each.base = 0.0 if each in host.doc.chairs else 12.0
    plan.GenLevel, plan.underlay = upper, lower
    plan.planes = {"ViewDepthPlane": (db.PlanViewRange.Current, 0.0), "TopClipPlane": (db.PlanViewRange.LevelAbove, 0.0), "CutPlane": (upper.Id, 4.0)}


def no_doors(host):
    """Revit refuses to tag them."""
    host.doc.untaggable.update([door.Id.Value for door in host.doc.doors])


def silent(host, yes):
    """Python can't say what the project is like."""
    control = host.window.control
    if yes:
        control.state = lambda: 1 / 0
    else:
        del control.state


def undone_in_revit(host):
    """Somebody takes the tags away with Revit's own Undo."""
    for tag in [each for each in host.doc.all() if isinstance(each, rt.Tag)]:
        host.doc.Delete(tag.Id)


CONTROLS = {function.__name__: function for function in
            (step, queued, closed, changed, activate, away, another_view, unreadable, unconfirmed, mended, break_pill, parameterless_view, rename_type, views_total, tags_made, shown_view, selected_tags,
             nested_link, host_column, underlay, no_doors, silent, undone_in_revit)}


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
let given = null;                   // the last state the page was given
const happen = async event => {
  if (event.data && event.data.revision) given = event.data;
  receive({data: event});
  await flush();
};
async function deliver(message) {
  const [reply, ...events] = (await ask({message: {id: message.id, method: message.method, args: message.args, kwargs: message.kwargs}})).value;
  if (reply.ok && reply.result && reply.result.revision) given = reply.result;
  message.answered = true;
  receive({data: reply});
  await flush();
  for (const event of events) await happen(event);
  return reply;
}
const waiting = method => {
  const found = sent(method).find(m => !m.answered);
  assert.ok(found, "nothing waits on " + method);
  return found;
};
const nothingWaits = method => assert.ok(!sent(method).some(m => !m.answered), method + " was sent");
const serve = method => deliver(waiting(method));
const next = () => posted.find(m => !m.answered);
async function settle() { while (next()) await deliver(next()); }
// One moment in which the window has nothing else to do: one view.
async function onward() {
  await settle();
  for (const event of await control("step")) await happen(event);
  await settle();
}
async function work() { await settle(); for (let i = 0; i < 300 && await control("queued"); i++) await onward(); }

function tap(el) {
  assert.ok(el, "nothing to tap");
  if (el.disabled) return;
  keyboard = false;
  dispatch(el, "pointerdown");
  moveFocus(el);
  activate_(el);
}
function activate_(el) {
  const box = el.tagName === "input" && el.type === "checkbox", radio = el.tagName === "input" && el.type === "radio";
  if (!box && !radio) return dispatch(el, "click");
  const was = el.checked, changes = box || !was;
  el.checked = box ? !was : true;
  const event = dispatch(el, "click");
  if (changes) { dispatch(el, "input"); dispatch(el, "change"); }
  return event;
}
const act = async el => { tap(el); await settle(); };
function type(el, value) { assert.ok(el, "nothing to type into"); moveFocus(el); el.value = value; dispatch(el, "input"); }
const choose = async (el, value) => { moveFocus(el); el.value = value; dispatch(el, "change"); await settle(); };
const enter = async (el, value) => { type(el, value); dispatch(el, "change"); await settle(); };
function key(el, name, more) {
  assert.ok(el, "nothing to press " + name + " on");
  moveFocus(el);
  keyboard = true;
  const event = dispatch(el, "keydown", Object.assign({key: name, shiftKey: false, ctrlKey: false, altKey: false, metaKey: false, repeat: false}, more));
  if (!event.defaultPrevented && el.tagName === "button" && (name === "Enter" || name === " ")) activate_(el);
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

const run = () => $("btn-run"), label = () => $("run-label").textContent, note = () => $("action-note").textContent;
const state = () => $("tool-state").textContent;
const locked = el => el.getAttribute("aria-disabled") === "true";
const problem = () => $("foot").classList.contains("problem");
const shown = id => { for (let n = $(id); n; n = n.parentNode) if (n.hidden) return false; return true; };
const active = () => document.activeElement;

const cats = () => $("cats").children;
const hosts = () => cats().map(c => c.getAttribute("data-host").replace("OST_", ""));
const cat = name => { const found = cats().find(c => c.getAttribute("data-host") === "OST_" + name); assert.ok(found, "no " + name + " in " + hosts()); return found; };
const opener = name => cat(name).querySelector(".at-cat__open");
const box = name => cat(name).querySelector(".at-cat__check").querySelector("input");
const number = name => cat(name).querySelector(".at-cat__count").textContent;
const part = (name, which) => { const node = cat(name).querySelector(".at-cat__" + which); return node.hidden ? "" : node.textContent; };
const cell = name => $("position").children.find(c => c.getAttribute("data-position") === name);
const position = () => $("position").children.filter(c => c.getAttribute("aria-checked") === "true").map(c => c.getAttribute("data-position")).join();
const sheet = () => $("drawing").querySelector(".at-svg-sheet");
const drawn = which => (sheet() ? sheet().querySelectorAll("." + which) : []);
const words = () => $("drawing").querySelectorAll("tspan").map(t => t.textContent);
const picks = () => $("picks").children;
const shownPicks = () => picks().filter(p => !p.hidden).map(p => p.querySelector(".at-pick__name").textContent);
const pick = name => { const found = picks().find(p => p.querySelector(".at-pick__name").textContent === name); assert.ok(found, "no view " + name); return found.querySelector("input"); };
const results = () => $("results").children.filter(r => !r.hidden);
const resultNames = () => results().map(r => r.querySelector(".at-result__name").textContent);
const resultOf = name => { const found = $("results").children.find(r => r.querySelector(".at-result__name").textContent === name); assert.ok(found, "no result " + name); return found; };
const chips = () => $("chips").hidden ? [] : $("chips").querySelectorAll("label").map(c => c.textContent);
const chip = name => { const found = $("chips").querySelectorAll("input").find(c => c.value === name); assert.ok(found, "no chip " + name); return found; };
const rowName = name => opener(name).getAttribute("aria-label");
const listed = id => $(id + "-list").children.map(c => c.textContent);
const slid = id => [$(id).style["--i"], $(id).style["--n"]].join(" of ");
const dialog = () => document.querySelector(".ws-dialog");
const asked = () => { assert.ok(dialog(), "nothing is asked"); return dialog().querySelector(".ws-dialog__title").textContent + " " + dialog().querySelector(".ws-dialog__body").textContent; };
const answerDialog = async words_ => {
  const found = dialog().querySelectorAll("button").find(b => b.textContent === words_);
  assert.ok(found, "no button " + words_);
  tap(found); await flush(); await settle();
};
// Motion off, so that nothing is on its way while the test looks.
// After a find or a run the button waits for a second; ``held`` lets it pass.
const held = () => wait(1000);
const open = async () => { window.ToolMotion.toggle(); await flush(); await work(); await held(); };
let copied = "";
navigator.clipboard = {writeText: words_ => { copied = words_; return Promise.resolve(); }};
// A run over more than one view asks first.
const pressRun = async () => { tap(run()); await flush(); await settle(); if (dialog()) await answerDialog("Tag"); };
const wait = async ms => { tick(ms); await flush(); };
const runAll = async () => { await pressRun(); await work(); await held(); };
const findNow = async () => { tap($("btn-find")); await work(); await held(); };
// A window that shows one column.
const narrow = () => { window.matchMedia = query => ({matches: /max-width: 760px/.test(query), addEventListener() {}}); };
const checkAll = async () => act($("btn-check-all"));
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
            before, kit["bridge.js"], kit["tool-ui.js"], kit["motion.js"], kit["canvas-nav.js"], files["tool.js"],
            HELPERS,
            "(async () => {", body, "})().then(() => process.exit(0), error => { console.error(error); process.exit(1); });",
        ))
        host = PreviewHost(profile(name), query)
        try:
            with tempfile.TemporaryDirectory(prefix="at-page-") as folder:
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
            if hasattr(host, "restore"):
                host.restore()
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
                     "ws-actions", "ws-search", "ws-preview", "ws-canvas", "/bridge.js", "/tool-ui.js", "/motion.js", "/canvas-nav.js",
                     "/workspace.css"):
            self.assertIn(part, page)
        for step_ in re.findall(r'<span class="ws-step__index"[^>]*>', page):
            self.assertIn('aria-hidden="true"', step_)
        script = rendered()["tool.js"]
        self.assertNotRegex(script, r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\b(confirm|alert|prompt)\(")
        self.assertNotRegex(script, r"=>|(?m:^\s*(const|let) )|OST_")          # ES5, and no rule about categories

    def test_text_is_never_under_12px_and_colors_come_from_tokens(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            with self.subTest(profile=name):
                self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(|:\s*(white|black)\b")
                for size in re.findall(r"font(?:-size)?:[^;{}]*?\b(\d+(?:\.\d+)?)px", css):
                    self.assertGreaterEqual(float(size), 12, size)
                self.assertRegex(css, r"\.at \.at-canvas \{[^}]*forced-color-adjust: none")
                for selector in re.findall(r"^\.([\w-]+)", css, flags=re.M):
                    self.assertRegex(selector, r"^(at|ws)(-|$)")
            sizes = re.findall(r"--%s-font-size-[\w-]+: (\d+(?:\.\d+)?)px" % name, assets(name)["tool.css"])
            self.assertGreaterEqual(min(map(float, sizes)), 12)

    def test_what_is_drawn_in_a_tone_shows_on_its_ground(self):
        for name in PROFILES:
            tokens = profile(name).tokens
            paper = tokens.color("color.surface.card")
            with self.subTest(profile=name):
                for tone in ("color.accent.default", "color.status.warning.fg", "color.status.danger.fg", "color.line.strong"):
                    self.assertGreaterEqual(contrast_ratio(tokens.color(tone), paper), 3, tone)
                self.assertGreaterEqual(contrast_ratio(tokens.color("color.text.primary"), paper), 4.5)
                self.assertGreaterEqual(contrast_ratio(tokens.color("color.text.primary"), tokens.color("color.surface.sunken")), 4.5)

    def test_a_narrow_or_short_window_keeps_the_button_in_reach(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            narrow = css[css.index("@media (max-width: 760px) {"):css.index("@media (max-width: 560px)")]
            with self.subTest(profile=name):
                self.assertRegex(narrow, r"\.at-cats \{[^}]*max-height: 60vh")
                self.assertRegex(narrow, r"\.at-results, \.at-picks \{[^}]*max-height: 60vh")
                self.assertRegex(narrow, r"\.at-foot__words \{[^}]*max-height: 4\.4em; overflow: auto")
                self.assertRegex(css, r"@media \(max-height: 560px\) \{[^@]*\.at-foot__words \{[^}]*max-height: 4\.4em; overflow: auto")
                self.assertRegex(css, r"@media \(min-width: 761px\) and \(max-height: 800px\) \{[^@]*flex-direction: row-reverse")
                self.assertRegex(css, r"\.at-pickrow \{[^}]*content-visibility: auto")
                # The drawing leaves room for the rule, a long list of views scrolls by itself, and a short window has a tight rail.
                self.assertRegex(narrow, r"\.at-canvas \{[^}]*height: min\(300px, 40vh\)")
                self.assertRegex(narrow, r'grid-template-areas: "type type" "position offset" "position checks"')
                self.assertRegex(css, r"\.at-views__list \{[^}]*max-height: 40vh; [^}]*overflow: auto")
                self.assertRegex(css, r"@media \(min-width: 761px\) and \(max-height: 800px\) \{[^@]*\.ws-rail__scroll \{ padding: 8px")

    @unittest.skipUnless(NODE, "Node required")
    def test_the_script_parses_for_both_profiles(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                result = subprocess.run([NODE, "--check", "-"], input=rendered(name)["tool.js"], capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(NODE, "Node required")
class OpeningTests(NodeCase):
    def test_on_a_plan_the_elements_are_found_without_being_asked(self):
        self.run_page(r'''
assert.ok(locked(run())); assert.equal(note(), "Reading the project…");
window.ToolMotion.toggle(); await flush();
await serve("init_data");
assert.equal(sent("find").length, 1, "without being asked"); assert.ok($("main-body").inert); assert.ok(active() === run());
assert.equal(label(), "Stop");
await work();
assert.ok(!$("main-body").inert);
assert.equal($("scope-view-name").textContent, "Level 1"); assert.ok($("scope-view").checked); assert.ok($("scope-sheet").disabled);
assert.equal($("found-views-count").textContent, "1 view"); assert.ok($("found-views").open, "a short list is open");
assert.deepEqual(listed("found-views"), ["Level 1 Sheet A-101"]);
assert.ok(!shown("found-words")); assert.ok(!shown("found-others"));
// The line under a choice shows for the one that is chosen, or that can't be.
assert.ok(shown("scope-view-name")); assert.ok(shown("scope-sheet-name")); assert.ok(!shown("scope-views-count")); assert.ok(!shown("scope-sheets-count"));
assert.deepEqual(hosts(), ["Rooms", "Doors", "Furniture", "Casework", "Walls"]);
assert.ok(active() === opener("Rooms"), "the first thing to do");
assert.ok(shown("rule")); assert.equal($("rule-title").textContent, "Rooms");
assert.equal(label(), "Tag elements"); assert.ok(locked(run())); assert.equal(note(), "Check the categories that get tags.");
assert.equal(state(), "Ready");
assert.ok(spoken.includes("Found in 1 view: 5 categories."));
assert.equal(spoken.filter(w => /Found in/.test(w)).length, 1, "said once");
''')

    def test_on_a_sheet_and_in_metric(self):
        self.run_page(r'''
await open();
assert.ok($("scope-sheet").checked); assert.equal($("scope-sheet-name").textContent, "A-102 Second floor and furniture");
assert.equal($("found-views-count").textContent, "2 views"); assert.ok(!shown("scope-view-name"));
assert.ok($("view-why").textContent.startsWith("Only floor, ceiling and area plans"), "the sheet itself can't be tagged");
''', query="sheet")
        self.run_page(r'''
await open();
await act(opener("Doors"));
assert.equal($("rule-offset").value, "3 mm");
assert.match($("drawing-words").textContent, /^A sample door at 1:48, the scale of Level 1, /);
''', query="metric")

    def test_a_view_that_cant_be_tagged_says_so_and_waits(self):
        self.run_page(r'''
await open();
nothingWaits("find"); assert.equal(sent("find").length, 0);
assert.ok(shown("view-why")); assert.equal($("view-why").textContent, "Only floor, ceiling and area plans can be tagged here.");
assert.ok(active() === $("scope-view"), "the choice is where to begin");
const first = "Section A can't be tagged. Open a floor, ceiling or area plan, or choose other views.";
assert.ok(shown("pane-empty")); assert.equal($("empty-words").textContent, first);
assert.equal(note(), first); assert.ok(locked(run())); assert.equal($("what-empty").textContent, "Find elements first, then check the categories that get tags.");
tap(run()); assert.equal(sent("tag").length, 0); assert.ok(spoken.includes(first));
assert.ok(locked($("btn-find"))); spoken.length = 0;
await findNow(); assert.equal(sent("find").length, 0); assert.ok(spoken.includes(first), "no button that only refuses");
await act($("scope-on_sheets")); assert.ok(!shown("view-why"), "it matters no longer"); assert.ok(!locked($("btn-find")));
''', query="section")
    def test_a_first_call_that_fails_can_be_tried_again_and_outside_revit_says_so(self):
        self.run_page(r'''
window.ToolMotion.toggle(); await flush();
const first = waiting("init_data");
first.answered = true;
receive({data: {id: first.id, ok: false, error: "Revit is busy with this project"}}); await flush();
assert.equal(note(), "The project can't be read: Revit is busy with this project."); assert.ok(problem());
assert.equal(label(), "Try again"); assert.ok(!locked(run()));
await pressRun(); await work();
assert.ok(shown("rule")); assert.ok(!problem());
''')
        self.run_page(r'''
assert.match(note(), /This window needs Revit/); assert.ok(locked(run())); assert.ok($("main-body").inert);
''', before="window.chrome = undefined;")


@unittest.skipUnless(NODE, "Node required")
class ScopeTests(NodeCase):
    def test_every_scope_and_what_is_found_is_only_current_while_the_scope_is(self):
        self.run_page(r'''
await open();
await checkAll();
assert.equal(label(), "Tag 14 elements in 1 view");
await act($("scope-on_sheets"));
assert.equal(last("set_scope").kwargs.what, "on_sheets");
assert.equal($("stale").textContent, "What to look at has changed. Find the elements again.");
assert.ok($("step-what").classList.contains("at-old")); assert.ok($("found").classList.contains("at-old"));
assert.ok(locked(run())); assert.equal(note(), "What to look at has changed. Find the elements again.");
tap(run()); assert.equal(sent("tag").length, 0);
await findNow();
assert.ok(!shown("stale")); assert.ok(!$("step-what").classList.contains("at-old"));
assert.equal($("found-views-count").textContent, "4 views"); assert.ok(!$("found-views").open, "more than three wait to be opened");
assert.deepEqual(listed("found-views"), ["Level 1 Sheet A-101", "Level 2 Sheet A-102", "Level 1 - Furniture Sheet A-102", "Level 1 - Ceiling Sheet A-201"]);
assert.equal($("found-others-count").textContent, "1 other view can't be tagged here"); assert.deepEqual(listed("found-others"), ["Section A"]);
// What the user has opened stays open.
$("found-views").open = true; await comeBack(); assert.ok($("found-views").open);
assert.ok(!shown("found-links"));
// Linked models are another scope, and each is said.
await act($("chk-linked"));
assert.equal(last("set_scope").kwargs.linked, true); assert.ok(shown("stale"));
await findNow();
assert.deepEqual($("found-links").children.map(c => c.textContent), ["Structure.rvt: 5 to tag. In 1 view it is shown by its own view, which brings its own tags."]);
assert.equal(number("StructuralColumns"), "5 to tag, all in linked models");
await act($("scope-view"));
assert.ok(shown("stale"));
// Back to what was found, and nothing is out of date.
await act($("scope-on_sheets"));
assert.ok(!shown("stale"));
// A project that changed is said, and the run can be done all the same.
await control("changed");
await comeBack();
assert.ok(shown("found-old")); assert.equal($("found-old").textContent, "The project has changed since. Each view is read again before it is tagged.");
assert.ok(!locked(run()));
''')

    def test_another_view_in_revit_is_noticed_when_the_window_is_back(self):
        self.run_page(r'''
await open();
await checkAll();
opener("Doors").focus();
await control("activate", "level_2");
await comeBack();
assert.equal($("scope-view-name").textContent, "Level 2"); assert.ok(shown("stale")); assert.ok(locked(run()));
assert.ok(active() === opener("Doors"), "nothing jumps");
await control("activate", "section");
await comeBack();
assert.ok(shown("view-why")); assert.ok(!shown("stale"), "finding again wouldn't help");
assert.equal(note(), "Section A can't be tagged. Open a floor, ceiling or area plan, or choose other views.");
''')

    def test_an_older_revit_says_why_links_cant_be_looked_at_and_a_view_that_cant_be_read_is_named(self):
        self.run_page(r'''
await open();
assert.ok($("chk-linked").disabled); assert.match($("links-why").textContent, /Revit 2024 and newer can\./);
''', query="old")
        self.run_page(r'''
await open();
await act($("scope-sheets"));
await act(pick("A-102 Second floor and furniture"));
await act($("btn-done"));
assert.ok(active() === $("btn-find"));
await findNow();
assert.equal($("found-views-count").textContent, "2 views");
''')

    def test_what_is_said_of_links_underlays_and_counts(self):
        self.run_page(r'''
await control("nested_link"); await control("host_column");
await open();
await act($("chk-linked")); await act($("scope-on_sheets")); await findNow();
assert.equal(number("StructuralColumns"), "6 to tag, 5 of them in linked models");
assert.equal(rowName("StructuralColumns"), "Structural Columns, 6 to tag, 5 of them in linked models, not checked");
assert.equal($("found-links").children[0].textContent, "Nested.rvt couldn't be read in 1 view, so nothing in it gets tags there.");
assert.match($("found-links").children[1].textContent, /^Structure\.rvt: 5 to tag\./);
''')
        self.run_page(r'''
await control("underlay");
await open();
assert.equal(part("Furniture", "note"), "1 has a tag already, 6 only show as an underlay.");
assert.equal(number("Furniture"), "1 to tag");
''')

    def test_a_scope_with_nothing_chosen_waits_for_a_choice(self):
        self.run_page(r'''
await open();
await act($("scope-views"));
assert.equal($("scope-views-count").textContent, "None chosen yet");
assert.equal($("stale").textContent, "Choose views first.");
assert.ok(shown("scope-views-count")); assert.ok(!shown("scope-view-name")); assert.equal(note(), "Choose views first.");
assert.ok(locked($("btn-find"))); tap($("btn-find")); assert.equal(sent("find").length, 1, "only the one of the opening");
''')


@unittest.skipUnless(NODE, "Node required")
class PickerTests(NodeCase):
    def test_views_are_searched_filtered_and_checked(self):
        self.run_page(r'''
await control("parameterless_view");
await open();
await act($("scope-views"));
assert.equal(sent("views_to_pick").length, 1);
assert.ok(shown("picker")); assert.ok(!shown("rule")); assert.equal($("picker-title").textContent, "Views I choose");
assert.ok(active() === $("pick-search"), "clicked, so the search has the keyboard");
assert.deepEqual($("pick-by").children.map(c => c.textContent), ["View type", "View category"]);
assert.equal(picks().length, 8);
assert.equal($("picks-keys").textContent, "Up and Down move between views. Space checks one.");
assert.ok(shown("picks-keys")); assert.equal($("picks").getAttribute("aria-describedby"), "picks-keys");
assert.equal(picks()[1].querySelector(".at-pick__sub").textContent, "Floor plan · Sheet A-101");
assert.match(picks()[0].querySelector(".at-pick__sub").textContent, /Area plan · Not on a sheet/);
// By name or sheet number.
type($("pick-search"), "a-102"); await wait(600);
assert.deepEqual(shownPicks(), ["Level 1 - Furniture", "Level 2"]);
assert.ok(spoken.includes("2 views shown."));
type($("pick-search"), "");
// By what, and which value; "Without one" for views that have none.
await choose($("pick-by"), "View category");
assert.deepEqual($("pick-value").children.map(c => c.textContent), ["All", "Documentation", "Study", "Without one"]);
await choose($("pick-value"), "Documentation");
assert.equal(shownPicks().length, 5);
await act($("btn-check-shown"));
assert.equal($("pick-count").textContent, "5 checked");
assert.equal(await control("views_total"), 5);
assert.equal($("scope-views-count").textContent, "5 views");
await choose($("pick-value"), "Study");
assert.equal($("pick-count").textContent, "5 checked, 5 of them hidden by the filter");
assert.deepEqual(shownPicks(), ["Gross areas"]);
await choose($("pick-value"), "\u0000none");
assert.equal(shownPicks().length, 2);
await choose($("pick-value"), "");
await act(pick("Level 2"));
assert.equal(await control("views_total"), 4);
assert.equal($("pick-count").textContent, "4 checked");
type($("pick-search"), "zzz"); assert.ok(shown("pick-said")); assert.equal($("pick-said").textContent, "No view matches.");
type($("pick-search"), "");
await act($("btn-uncheck-shown")); assert.equal($("pick-count").textContent, "0 checked");
// One tab stop, and the arrows move in it.
const stops = () => picks().filter(p => p.querySelector("input").tabIndex === 0).length;
assert.equal(stops(), 1);
key(pick("Gross areas"), "ArrowDown"); assert.ok(active() === pick("Level 1")); assert.equal(stops(), 1);
key(active(), "End"); assert.ok(active() === picks()[picks().length - 1].querySelector("input"));
await esc(); assert.ok(!shown("picker")); assert.ok(active() === $("btn-pick"), "back to what opened it");
// Asked for again when it opens anew, with what was checked.
await act($("btn-pick")); assert.equal(sent("views_to_pick").length, 2);
type($("pick-search"), "roof"); await esc(); assert.ok(shown("picker"), "Escape clears the search first"); assert.equal($("pick-search").value, "");
''')

    def test_sheets_and_a_keyboard_choice_keeps_the_focus(self):
        self.run_page(r'''
await open();
$("scope-views").focus();
key($("scope-views"), "ArrowDown");
$("scope-sheets").focus(); activate_($("scope-sheets")); await settle();
assert.ok(shown("picker")); assert.ok(active() === $("scope-sheets"), "the arrows keep moving");
assert.equal($("picker-title").textContent, "Sheets I choose");
assert.ok(!shown("by-field")); assert.ok(!shown("value-field"));
assert.deepEqual(shownPicks(), ["A-101 First floor", "A-102 Second floor and furniture", "A-201 Ceilings"]);
assert.equal(picks()[1].querySelector(".at-pick__sub").textContent, "2 views can be tagged");
type($("pick-search"), "ceil"); assert.deepEqual(shownPicks(), ["A-201 Ceilings"]);
await act($("btn-check-shown"));
assert.deepEqual(last("set_scope").kwargs.sheets.length, 1);
await act($("btn-done"));
await findNow();
assert.equal($("found-views-count").textContent, "1 view");
''')

    def test_sixty_floors(self):
        self.run_page(r'''
await open();
await act($("scope-views"));
assert.equal(picks().length, 67);
await act($("btn-check-shown"));
assert.equal(await control("views_total"), 67);
assert.equal(sent("set_scope").length, 2, "one call for all of them");
await act($("btn-done")); await findNow();
assert.equal($("found-views-count").textContent, "67 views"); assert.ok(!$("found-views").open);
''', query="tower")


@unittest.skipUnless(NODE, "Node required")
class CategoryTests(NodeCase):
    def test_the_list_by_mouse_and_keyboard(self):
        self.run_page(r'''
await open();
const stops = () => cats().filter(c => c.querySelector(".at-cat__open").tabIndex === 0).map(c => c.getAttribute("data-host"));
assert.deepEqual(stops(), ["OST_Rooms"], "one tab stop");
assert.ok(cats().every(c => c.querySelector("input").tabIndex === -1));
assert.equal(number("Rooms"), "2 to tag"); assert.equal(number("Furniture"), "6 to tag");
assert.equal(part("Rooms", "note"), "1 has a tag already."); assert.equal(part("Furniture", "note"), "2 have a tag already.");
assert.equal(part("Doors", "note"), "");
// One without a tag type can't be checked, and says why.
assert.ok(box("Casework").disabled); assert.match(part("Casework", "why"), /^This project has no tag for Casework\. Load one in Revit/);
assert.equal(box("Casework").getAttribute("aria-label"), "Check Casework");
// Arrows open the rule; the checkbox is its own thing.
key(opener("Rooms"), "ArrowDown"); assert.ok(active() === opener("Doors")); assert.equal($("rule-title").textContent, "Doors");
assert.equal(opener("Doors").getAttribute("aria-current"), "true"); assert.equal(opener("Rooms").getAttribute("aria-current"), null);
assert.equal(opener("Doors").getAttribute("aria-pressed"), null); assert.deepEqual(stops(), ["OST_Doors"]);
assert.equal(rowName("Doors"), "Doors, 3 to tag, not checked"); assert.equal(rowName("Casework"), "Casework, 1 to tag, can't be checked");
assert.equal(cat("Doors").getAttribute("data-open"), "true"); assert.ok(!box("Doors").checked);
key(active(), " "); await settle();
assert.ok(box("Doors").checked); assert.ok(spoken.includes("Doors checked.")); assert.equal(rowName("Doors"), "Doors, 3 to tag, checked");
assert.equal(label(), "Tag 3 elements in 1 view");
key(active(), "End"); assert.ok(active() === opener("Walls"));
key(active(), "Home"); assert.ok(active() === opener("Rooms"));
key(opener("Casework"), " "); await settle(); assert.ok(!box("Casework").checked); assert.ok(spoken.some(w => /no tag for Casework/.test(w)));
// A press on the checkbox checks, and doesn't open. The box says for itself what it is, so nothing else does.
const said = spoken.length;
await act(box("Walls")); assert.equal($("rule-title").textContent, "Rooms"); assert.ok(box("Walls").checked);
assert.ok(!spoken.slice(said).some(w => /checked/.test(w)));
await act(box("Walls")); assert.ok(!box("Walls").checked);
// A click anywhere else in the row opens it.
tap(cat("Furniture").querySelector(".at-cat__note")); assert.equal($("rule-title").textContent, "Furniture");
await checkAll();
assert.deepEqual(last("choose").kwargs.hosts.length, 5);
assert.ok(!box("Casework").checked); assert.ok(box("Walls").checked); assert.ok(spoken.includes("4 categories checked."));
assert.equal(label(), "Tag 14 elements in 1 view");
assert.match(note(), /^Rooms, Doors, Furniture and Walls get tags\. Undo in Revit takes them back, or Take back while this window is open\.$/);
await act($("btn-uncheck-all"));
assert.equal(note(), "Check the categories that get tags."); assert.ok(locked(run()));
''')


    def test_in_one_column_an_opened_row_brings_its_rule_into_view(self):
        self.run_page(r'''
await open();
const title = $("rule-title");
await act(opener("Doors"));
assert.ok(!title.scrolled, "two columns show both");
narrow();
opener("Doors").focus(); key(opener("Doors"), "ArrowDown"); await settle();
assert.ok(active() === opener("Furniture")); assert.ok(!title.scrolled, "the arrows stay in the list");
key(active(), "Enter"); await settle();
assert.ok(active() === title); assert.deepEqual(title.scrolled, {block: "start"});
title.scrolled = null;
tap(cat("Rooms").querySelector(".at-cat__note")); await settle();
assert.ok(active() === title); assert.ok(title.scrolled, "a click beside the button, too");
await act($("scope-views"));
assert.ok(active() === $("picker-title")); assert.deepEqual($("picker-title").scrolled, {block: "start"});
''')


@unittest.skipUnless(NODE, "Node required")
class RuleTests(NodeCase):
    def test_every_part_of_a_rule(self):
        self.run_page(r'''
await open();
await act(opener("Furniture"));
assert.deepEqual($("rule-type").children.map(c => c.label), ["Furniture Tag"], "by family");
assert.deepEqual($("rule-type").children[0].children.map(c => c.textContent), ["Mark", "Mark and description"]);
await choose($("rule-type"), "1");
assert.deepEqual(last("set_rule").kwargs, {host: "OST_Furniture", changes: {type: ["Furniture Tag", "Mark and description"]}});
assert.equal($("rule-type").value, "1");
assert.equal(position(), "E"); assert.equal($("position-name").textContent, "Right");
assert.equal(cell("E").getAttribute("aria-label"), "Right"); assert.equal($("position").getAttribute("role"), "radiogroup");
assert.equal($("position").children.filter(c => c.tabIndex === 0).length, 1);
key(cell("E"), "ArrowUp"); assert.ok(active() === cell("NE")); await settle();
assert.equal(position(), "NE"); assert.equal($("position-name").textContent, "Above right");
key(active(), "ArrowLeft"); await settle(); assert.equal(position(), "N");
key(active(), "ArrowLeft"); await settle(); key(active(), "ArrowLeft"); await settle(); assert.equal(position(), "NW", "it stops at the edge");
await act(cell("C"));
assert.match($("offset-help").textContent, /In the middle it isn't used\./);
assert.ok($("rule-leader").disabled); assert.equal($("leader-why").textContent, "A tag in the middle of an element has no leader."); assert.ok(shown("leader-why"));
await act(cell("W"));
assert.ok(!$("rule-leader").disabled); assert.ok(!shown("leader-why"));
await act($("rule-leader")); assert.deepEqual(last("set_rule").kwargs.changes, {leader: true}); assert.ok($("rule-leader").checked);
await act($("rule-turned")); assert.deepEqual(last("set_rule").kwargs.changes, {turned: true}); assert.ok($("rule-turned").checked);
assert.match($("drawing-text").textContent, /Furniture: Furniture Tag : Mark and description, left, 1\/8" from the element, with a leader, reading from the bottom up\./);
await enter($("rule-offset"), "1/4");
assert.equal($("rule-offset").value, "1/4\"");
// A room's tag outside its room needs a leader, and says so.
await act(opener("Rooms"));
await act(cell("E"));
assert.ok($("rule-leader").disabled); assert.ok($("rule-leader").checked); assert.match($("leader-why").textContent, /needs a leader/);
''')

    def test_a_refused_offset_stays_at_the_field_and_in_the_foot(self):
        self.run_page(r'''
await open();
await checkAll();
await act(opener("Doors"));
type($("rule-offset"), "abc"); key($("rule-offset"), "Enter"); await settle();
assert.equal($("rule-offset").value, "abc"); assert.ok(shown("offset-problem"));
assert.match($("offset-problem").textContent, /^Write the offset like 1\/8/);
assert.equal($("rule-offset").getAttribute("aria-invalid"), "true");
assert.match($("rule-offset").getAttribute("aria-describedby"), /offset-problem/);
assert.match(note(), /^The offset of Doors is still 1\/8"\. Write the offset like/); assert.ok(problem()); assert.ok(locked(run()));
assert.equal($("rule-offset").value, "abc");
// Leaving the field says the same text once more, and it isn't sent again.
const sentRules = sent("set_rule").length;
dispatch($("rule-offset"), "change"); await settle();
assert.equal(sent("set_rule").length, sentRules); assert.ok(shown("offset-problem"));
assert.equal(spoken.filter(w => /Write the offset/.test(w)).length, 1, "said once");
assert.ok(active() === $("rule-offset"));
tap(run()); assert.equal(sent("tag").length, 0); assert.ok(active() === $("rule-offset"), "back to the field");
// Escape puts back what the rule has, and both go.
await esc();
assert.equal($("rule-offset").value, "1/8\""); assert.ok(!shown("offset-problem")); assert.ok(!problem()); assert.ok(!locked(run()));
await enter($("rule-offset"), "9");
assert.match($("offset-problem").textContent, /at most 2"/);
await enter($("rule-offset"), "1/16");
assert.equal($("rule-offset").value, "1/16\""); assert.ok(!shown("offset-problem")); assert.ok(!problem());
// Refused after the field is gone: what it is about is said.
type($("rule-offset"), "no"); dispatch($("rule-offset"), "change");
tap(opener("Furniture")); await settle();
assert.match(note(), /^The offset of Doors is still 1\/16"\. Write the offset like/); assert.ok(!shown("offset-problem"));
assert.equal($("rule-offset").value, "1/8\"");
// The problem goes with the field when another category is opened.
type($("rule-offset"), "x"); key($("rule-offset"), "Enter"); dispatch($("rule-offset"), "change");
assert.equal(sent("set_rule").filter(m => m.kwargs.changes.offset === "x").length, 1, "also while the answer is on its way");
await settle(); assert.ok(shown("offset-problem"));
tap(opener("Doors")); assert.ok(!shown("offset-problem")); assert.ok(!/is still/.test(note()));
''')

    def test_a_field_being_typed_in_is_not_redrawn(self):
        self.run_page(r'''
await open();
await act(opener("Doors"));
type($("rule-offset"), "1/");
await act(box("Walls"));
assert.equal($("rule-offset").value, "1/");
''')

    def test_a_press_while_a_change_is_on_its_way_waits(self):
        self.run_page(r'''
await open();
await checkAll();
await act(opener("Doors"));
type($("rule-offset"), "1/4"); dispatch($("rule-offset"), "change");
tap(run());
assert.equal(sent("tag").length, 0);
assert.match(note(), /^Waiting for your last change\./); assert.ok(spoken.includes(note()));
await settle();
assert.equal(sent("tag").length, 1, "the count stayed the same");
await work();
''')


@unittest.skipUnless(NODE, "Node required")
class DrawingTests(NodeCase):
    def test_reading_ready_turned_the_tag_alone_and_three_rooms(self):
        self.run_page(r'''
window.ToolMotion.toggle(); await flush();
await serve("init_data");
await serve("find");
for (const event of await control("step")) await happen(event);
for (const event of await control("step")) await happen(event);
assert.deepEqual(waiting("preview").kwargs, {host: "OST_Rooms", room: "rectangle", read: false});
await serve("preview");
assert.equal($("preview-said").textContent, "Reading the tag family…");
assert.ok($("canvas").classList.contains("at-standin")); assert.deepEqual(words(), ["Name and number"]);
assert.equal(waiting("preview").kwargs.read, true, "asked again once the page shows it");
await serve("preview");
assert.ok(!shown("preview-said")); assert.ok(!$("canvas").classList.contains("at-standin"));
assert.deepEqual(words(), ["Room name", "101"]);
const scaled = "at 1/4\" = 1'-0\", the scale of Level 1, with the family's sample text.";
assert.equal($("drawing-words").textContent, "A sample room " + scaled);
assert.ok(shown("room-shapes")); assert.ok($("room-rectangle").checked); assert.equal(slid("room-shapes"), "0 of 3");
assert.match(sheet().getAttribute("transform"), /^translate\(.*\) scale\(/);
const outline = () => drawn("at-svg-element")[0].getAttribute("points").split(" ").length;
assert.equal(outline(), 5);
await act($("room-l")); assert.equal(last("preview").kwargs.room, "l"); assert.equal(outline(), 7);
assert.ok($("room-l").checked); assert.ok(!$("room-rectangle").checked); assert.equal(slid("room-shapes"), "1 of 3");
await act($("room-u")); assert.equal(outline(), 9);
// The tag alone, larger.
const scale = () => Number(sheet().getAttribute("transform").match(/scale\(([\d.]+)\)/)[1]);
const placed = scale();
await act($("mode-tag"));
assert.equal(drawn("at-svg-element").length, 0); assert.ok(!shown("room-shapes")); assert.ok(scale() > placed);
assert.equal($("drawing-words").textContent, "The tag alone, with the sample text of its family.");
assert.equal(slid("drawing-mode"), "1 of 2");
await act($("mode-place")); assert.equal(scale(), placed); assert.equal(slid("drawing-mode"), "0 of 2");
// Doors: a mask hides what is under it, the offset is measured, the leader is drawn.
await act(opener("Doors"));
assert.ok(!shown("room-shapes")); assert.equal(drawn("at-svg-mask").length, 1); assert.equal(drawn("at-svg-offset").length, 1);
assert.equal(drawn("at-svg-leader").length, 0);
assert.equal($("drawing-words").textContent, "A sample door " + scaled + " Dashed: the offset.");
const points = which => drawn(which)[0].getAttribute("points").split(" ").map(p => p.split(",").map(Number));
assert.equal(drawn("at-svg-witness").length, 0);
const measured = points("at-svg-offset");
await act($("rule-leader"));
assert.equal(drawn("at-svg-leader").length, 1);
// The leader runs where the offset is measured, so the measure moves beside it and is joined to where it belongs.
assert.equal(drawn("at-svg-witness").length, 2);
const beside = points("at-svg-offset");
assert.equal(beside[0][0], measured[0][0]); assert.notEqual(beside[0][1], points("at-svg-leader")[0][1]);
const matrix = () => $("drawing").querySelector("text").getAttribute("transform");
assert.match(matrix(), /^matrix\(1 0 0 1 /);
await act($("rule-turned"));
assert.match(matrix(), /^matrix\(0 -1 1 0 /, "it reads from the bottom up");
// Keys and the wheel zoom, and Fit goes back.
const fitted = sheet().getAttribute("transform");
key($("canvas"), "+"); assert.notEqual(sheet().getAttribute("transform"), fitted);
await act($("btn-fit")); assert.equal(sheet().getAttribute("transform"), fitted);
''')

    def test_no_type_a_family_that_cant_be_read_and_a_part_that_isnt_drawn(self):
        self.run_page(r'''
await open();
await act(opener("Casework"));
assert.match($("preview-said").textContent, /^This project has no tag for Casework/); assert.deepEqual(words(), ["Casework"]);
assert.ok($("canvas").classList.contains("at-standin")); assert.ok(!shown("btn-retry"));
assert.equal($("drawing-words").textContent, "A stand-in, not the tag's size.");
assert.ok($("rule-type").disabled);
await act(opener("Furniture"));
assert.equal($("preview-said").textContent, "This tag can't be drawn here: This family is being edited.");
assert.ok(shown("btn-retry")); assert.ok(spoken.some(w => /being edited/.test(w)));
await control("mended");
await act($("btn-retry"));
assert.ok(!shown("preview-said")); assert.ok(!shown("btn-retry")); assert.ok(active() === $("canvas"));
assert.deepEqual(words(), ["CH-01"]);
''', query="broken")
        self.run_page(r'''
await control("break_pill");
await open();
await act(opener("Furniture"));
assert.equal($("missed").textContent, "Not drawn: Pill."); assert.ok(shown("missed"));
assert.deepEqual(words(), ["CH-01"]);
''')

    def test_a_drawing_at_no_views_scale_doesnt_name_one(self):
        self.run_page(r'''
await open();
tap(opener("Doors"));
const wanted = waiting("preview");
const [reply] = (await ask({message: {id: wanted.id, method: "preview", args: wanted.args, kwargs: wanted.kwargs}})).value;
reply.result.view = ""; wanted.answered = true; receive({data: reply}); await flush();
// The family is read in a second call.
const again = waiting("preview");
const [read] = (await ask({message: {id: again.id, method: "preview", args: again.args, kwargs: again.kwargs}})).value;
read.result.view = ""; again.answered = true; receive({data: read}); await flush(); await settle();
assert.match($("drawing-words").textContent, /^A sample door at 1\/4" = 1'-0" with the family's sample text\. Dashed: the offset\.$/);
''')

    def test_a_late_drawing_is_thrown_away(self):
        self.run_page(r'''
await open();
tap(opener("Doors"));
const first = waiting("preview");
tap(opener("Walls"));
await deliver(first);
assert.notEqual($("rule-title").textContent, "Doors");
await settle();
assert.deepEqual(words(), ["W1"]);
''')


@unittest.skipUnless(NODE, "Node required")
class PresetTests(NodeCase):
    def test_saving_using_replacing_and_deleting(self):
        self.run_page(r'''
await open();
assert.equal($("preset-list").children[0].textContent, "None saved yet"); assert.ok(locked($("btn-preset-use")));
assert.equal($("preset-name").parentNode.querySelector("label").textContent, "Save these rules and checks as");
await act($("btn-preset-save"));
assert.equal($("preset-problem").textContent, "Give the preset a name."); assert.ok(shown("preset-problem"));
assert.equal($("preset-name").getAttribute("aria-invalid"), "true"); assert.match(note(), /^The preset wasn't saved\. Give the preset a name\./);
assert.ok(active() === $("preset-name"));
type($("preset-name"), "Doors only"); assert.ok(!shown("preset-problem")); assert.ok(!problem());
await act(box("Doors"));
await act(opener("Doors")); await act(cell("N"));
await act($("btn-preset-save"));
assert.equal($("preset-name").value, ""); assert.equal($("preset-list").value, "Doors only"); assert.ok(spoken.includes("Preset Doors only saved."));
// The same name asks before it replaces one.
type($("preset-name"), "doors only"); tap($("btn-preset-save"));
assert.match(asked(), /^Replace the preset Doors only\? The rules saved in it are replaced/);
assert.ok(active().textContent === "Keep it", "the safe button is the default");
await answerDialog("Keep it"); assert.equal(sent("save_preset").length, 2, "the first was refused, the second saved");
await act($("btn-uncheck-all")); await act(cell("S"));
await act($("btn-preset-use"));
assert.ok(box("Doors").checked); assert.equal(position(), "N");
// Python says what the preset has changed, and the page adds nothing of its own.
assert.deepEqual(spoken.filter(w => /in use/.test(w)), ["Preset Doors only is in use: Doors is checked, linked models not included."]);
tap($("btn-preset-delete"));
assert.match(asked(), /^Delete the preset Doors only\? It can't be brought back\./);
await answerDialog("Delete");
assert.equal($("preset-list").children[0].textContent, "None saved yet"); assert.ok(active() === $("preset-name"));
''')

    def test_a_preset_with_a_type_that_isnt_here_says_so(self):
        self.run_page(r'''
await open();
await act(opener("Furniture"));
await act(box("Furniture")); await choose($("rule-type"), "1");
type($("preset-name"), "Described"); await act($("btn-preset-save"));
await control("rename_type", "described", "Mark and finish");
await findNow();
await act($("btn-preset-use"));
assert.ok(!box("Furniture").checked); assert.ok(box("Furniture").disabled);
assert.match(note(), /This project doesn't have the tag types of the preset for Furniture\. Choose others for them\./);
assert.match(part("Furniture", "why"), /Wanted Furniture Tag: Mark and description, which this project doesn't have\./);
await act(opener("Furniture"));
assert.equal($("rule-type").value, ""); assert.equal($("rule-type").children[0].textContent, "Choose a tag type");
assert.match($("type-why").textContent, /Wanted Furniture Tag: Mark and description/);
await choose($("rule-type"), "1");
assert.ok(!shown("type-why"));
''')


@unittest.skipUnless(NODE, "Node required")
class RunTests(NodeCase):
    def test_a_run_over_four_views_with_progress_a_report_and_take_back(self):
        self.run_page(r'''
await open();
await act($("scope-on_sheets")); await findNow(); await checkAll();
const count = Number(label().match(/^Tag (\d+) elements in 4 views$/)[1]);
assert.ok(count > 20);
assert.match(note(), /get tags\. Undo in Revit takes back one view at a time; Take back takes them all while this window is open\.$/);
spoken.length = 0;
tap(run()); await flush(); await answerDialog("Tag");
assert.ok($("main-body").inert); assert.equal(label(), "Stop"); assert.ok(active() === run()); assert.equal(state(), "Tagging");
await settle();
await onward();
assert.equal(note(), "Tagging view 1 of 4"); assert.ok(shown("progress")); assert.equal($("progress").max, 4);
assert.ok(spoken.includes("Tagging 4 views."));
await onward();
assert.match(note(), /^Tagging .+ \(2 of 4\)$/); assert.equal($("progress").value, 1);
await work();
assert.ok(!$("main-body").inert); assert.ok(!shown("progress"));
assert.ok(shown("report")); assert.ok(!shown("rule")); assert.ok(active() === $("report-title"));
assert.match($("report-title").textContent, /^\d+ tags in \d views\. \d+ tags lie on others\.$/);
assert.equal(state(), "Done");
assert.equal(results().length, 4);
assert.ok(spoken.filter(w => /views done\.$/.test(w)).length <= 3, "announced now and then, not for each view");
assert.ok(!spoken.some(w => /tags in \d views/.test(w)), "the heading has the focus, so it isn't said twice");
assert.ok(shown("chips")); assert.ok(chips()[0].startsWith("All ("));
assert.equal($("chips").getAttribute("role"), "radiogroup");
tap(chip("tagged")); assert.ok(chip("tagged").checked); assert.ok(!chip("all").checked); assert.match(slid("chips"), /^1 of /);
tap(chip("all"));
const open_ = resultOf("Level 1").querySelectorAll("button");
assert.equal(open_[0].getAttribute("aria-label"), "Open the view Level 1");
assert.equal(open_[1].getAttribute("aria-label"), "Show the tags of Level 1");
await act(open_[1]);
assert.equal(last("show_view").kwargs.what, "tags"); assert.equal(await control("shown_view"), "Level 1");
const selected = await control("selected_tags");
assert.ok(selected > 1); assert.ok(spoken.includes("Level 1 is open in Revit, with " + selected + " tags selected."));
await act(resultOf("Level 2").querySelectorAll("button")[0]);
assert.equal(last("show_view").kwargs.what, ""); assert.ok(spoken.includes("Level 2 is open in Revit."));
tap($("btn-copy")); await flush();
assert.match(copied, /^Auto Tag\nHarbor Library\n\d+ tags in \d views\./); assert.match(copied, /\nLevel 1\n\d+ tags?/);
assert.ok(spoken.includes("Report copied."));
await act($("btn-dismiss"));
assert.ok(!shown("report")); assert.ok(shown("btn-show-report"));
await act($("btn-show-report")); assert.ok(shown("report")); assert.ok(active() === $("report-title"));
const made = given.made;
assert.equal($("btn-takeback").textContent, "Take back these " + made + " tags");
const before = await control("tags_made");
tap($("btn-takeback"));
assert.match(asked(), new RegExp("^Take back these " + made + " tags\\? They are deleted, also those that were moved since\\."));
assert.equal(active().textContent, "Keep them");
await answerDialog("Keep them"); assert.equal(await control("tags_made"), before);
tap($("btn-takeback")); await answerDialog("Take back");
assert.equal(await control("tags_made"), before - made);
assert.ok(!shown("report")); assert.ok(spoken.some(w => / tags are taken back\./.test(w))); assert.match(note(), /tags are taken back\./);
assert.ok(active().closest(".at-cat"), "the focus goes to what follows");
''')

    def test_a_partial_run_says_what_the_next_press_does(self):
        self.run_page(r'''
await open();
await checkAll();
tap(run()); assert.ok(!dialog(), "the first run in one view doesn't ask"); await work(); await held();
assert.equal(state(), "Done, but not all of it");
assert.equal($("report-title").textContent, "12 tags in 1 view. 2 elements got none.");
const lines = resultOf("Level 1").querySelectorAll(".at-result__line");
const marked = lines.filter(l => l.classList.contains("at-problem")).map(l => l.textContent);
assert.deepEqual(marked, ["Doors: 1 got no tag. The reference can not be tagged.", "Furniture: 1 got no tag. The reference can not be tagged."]);
assert.ok(lines.some(l => l.textContent === "12 tags" && !l.classList.contains("at-problem")));
const buttons = resultOf("Level 1").querySelectorAll("button");
assert.deepEqual(buttons.map(b => b.getAttribute("aria-label")), ["Open the view Level 1", "Show the tags of Level 1", "Show what got no tag in Level 1"]);
await act(buttons[2]);
assert.equal(last("show_view").kwargs.what, "without"); assert.ok(spoken.includes("Level 1 is open in Revit, with 2 elements selected."));
await control("undone_in_revit");
await act(resultOf("Level 1").querySelectorAll("button")[1]);
assert.ok(spoken.includes("Level 1 is open in Revit, nothing is left to select."));
assert.ok(label().startsWith("Tag "));
assert.equal(note(), "Take back then takes back the new tags and the 12 made before. This tries what got no tag once more. Doors and Furniture get tags.");
tap(run()); await flush();
assert.match(asked(), /\? Take back then takes back the new tags and the 12 made before\.$/); await answerDialog("Tag"); await work(); await held();
assert.match($("btn-takeback").textContent, /^Take back these \d+ tags$/, "and both can be taken back");
await runAll();
assert.ok(shown("report"));
''', query="refuses")

    def test_tags_that_lie_on_others_can_be_shown(self):
        self.run_page(r'''
await open();
await act($("scope-on_sheets")); await findNow(); await checkAll(); await runAll();
const lies = resultOf("Level 1 - Furniture").querySelectorAll(".at-problem").map(l => l.textContent).find(w => /on others/.test(w));
assert.ok(lies);
const button = resultOf("Level 1 - Furniture").querySelectorAll("button").find(b => b.textContent === "Show tags that lie on others");
assert.equal(button.getAttribute("aria-label"), "Show tags that lie on others in Level 1 - Furniture");
await act(button);
assert.equal(last("show_view").kwargs.what, "overlaps");
assert.ok(spoken.includes("Level 1 - Furniture is open in Revit, with " + lies.match(/^\d+/)[0] + " tags selected."));
''')
    def test_a_view_that_somebody_else_is_editing_is_left_alone(self):
        self.run_page(r'''
await open();
await act($("scope-on_sheets")); await findNow(); await checkAll(); await runAll();
assert.ok(chips().some(c => c.startsWith("Left alone")));
tap(chip("left"));
assert.deepEqual(resultNames(), ["Level 2"]);
assert.match(resultOf("Level 2").textContent, /Left alone: ana\.reyes is editing this view\./);
assert.ok(resultOf("Level 2").querySelector(".at-problem").textContent.startsWith("Left alone"));
assert.equal(resultOf("Level 2").querySelectorAll("button").length, 1, "nothing to show");
''', query="shared")

    def test_stop_ends_after_the_view_that_is_being_done_and_the_next_press_goes_on(self):
        self.run_page(r'''
await open();
await act($("scope-on_sheets")); await findNow(); await checkAll();
await pressRun(); await onward(); await onward();
await act(run());
assert.equal(note(), "Stopping…"); assert.ok(locked(run())); assert.ok(spoken.includes("Stopping."));
tap(run()); assert.equal(sent("stop").length, 1, "once");
await work();
assert.equal(state(), "Stopped"); assert.match($("report-title").textContent, /Stopped after \d of 4 views\.$/);
assert.ok(active() === $("report-title"));
const first = given.made;
assert.ok(note().startsWith("Take back then takes back the new tags and the " + first + " made before. This goes on with the views that are left. "), note());
assert.ok(locked(run())); tap(run()); tap(run()); assert.ok(!dialog()); assert.equal(sent("tag").length, 1, "clicks that were meant for Stop");
await held(); assert.ok(!locked(run()));
await runAll();
assert.equal(state(), "Done"); assert.equal(results().length, 4); assert.ok(given.made > first);
assert.equal(given.made, (await control("tags_made")) - 3, "Take back covers both parts");
''')
    def test_finding_stops_too_and_a_run_hides_the_last_report(self):
        self.run_page(r'''
await open();
await act($("scope-on_sheets"));
tap($("btn-find")); await settle();
await onward(); await onward();
assert.match(note(), /^Finding elements in .+ \(2 of 4\)$/);
await act(run()); await work();
assert.equal(note(), "Find the elements first."); assert.ok(active() === $("btn-find"));
assert.ok(!locked($("btn-find")));
// Escape stops a find, and only that: the window stays, and nothing is asked.
tap($("btn-find")); await settle(); await onward();
await esc();
assert.equal(sent("stop").length, 2); assert.ok(!dialog()); assert.equal(note(), "Stopping…");
await work(); assert.ok(!(await control("closed")));
await findNow(); await checkAll(); await runAll();
assert.ok(shown("report"));
await findNow();
assert.ok(!shown("report"));
''')

    def test_stop_that_turns_into_the_next_press_waits_a_second(self):
        self.run_page(r'''
window.ToolMotion.toggle(); await flush(); await work();
await checkAll();
assert.ok(locked(run()), "the find of the opening has just ended"); assert.ok(!run().disabled, "it can have the focus");
tap(run()); assert.ok(active() === run()); assert.equal(sent("tag").length, 0);
await wait(999); assert.ok(locked(run()));
await wait(1); assert.ok(!locked(run()));
tap(run()); await flush(); await work();
assert.equal(label(), "Tag 2 elements in 1 view"); assert.ok(locked(run()), "and so has a run");
tap(run()); assert.equal(sent("tag").length, 1);
await held(); assert.ok(!locked(run()));
''', query="refuses")

    def test_a_run_over_several_views_asks_first(self):
        self.run_page(r'''
await open();
await act($("scope-on_sheets")); await findNow(); await checkAll();
tap(run()); await flush();
assert.match(asked(), /^Tag \d+ elements in 4 views\? Undo in Revit takes back one view at a time; Take back takes them all while this window is open\.$/);
assert.equal(dialog().querySelector(".ws-dialog__title").textContent, label() + "?");
assert.equal(active().textContent, "Not yet", "the safe button has the focus");
await answerDialog("Not yet"); assert.equal(sent("tag").length, 0);
tap(run()); await flush(); await esc(); assert.ok(!dialog()); assert.equal(sent("tag").length, 0); assert.ok(!(await control("closed")));
// A press while the count is still changing doesn't ask about the old one.
tap(box("Walls")); tap(run()); await flush(); await settle();
assert.ok(!dialog()); assert.equal(sent("tag").length, 0); assert.match(note(), /^Check the counts, then press the button again\. /);
await pressRun(); await work();
assert.ok(shown("report")); assert.equal(sent("tag").length, 1);
''')

    def test_what_becomes_of_the_tags_of_the_run_before(self):
        self.run_page(r'''
await open();
await act(box("Doors")); await runAll(); await act(box("Rooms"));
assert.equal(note(), "The 3 tags made before stay. Take back is then only for the new ones. Rooms get tags.");
tap(run()); await flush(); assert.match(asked(), /^Tag 2 elements in 1 view\? The 3 tags made before stay\. Take back is then only for the new ones\.$/);
await answerDialog("Not yet");
await findNow();
assert.ok(!shown("report")); assert.ok(shown("rule")); assert.equal(state(), "Ready", "a new look, with the last report at hand");
await act($("btn-show-report")); assert.ok(shown("report"));
assert.equal($("btn-takeback").textContent, "Take back these 3 tags");
const order = Array.from($("report").querySelectorAll("button"));
assert.ok(order.indexOf($("btn-takeback")) < order.findIndex(b => b.getAttribute("data-view")), "before the views, of which there can be hundreds");
tap($("btn-takeback")); await answerDialog("Take back");
assert.equal(await control("tags_made"), 3); assert.match(note(), /The tags are taken back, so these counts are old\. Find the elements again\.$/);
assert.equal($("stale").textContent, "The tags are taken back, so these counts are old. Find the elements again.");
''')

    def test_what_becomes_of_the_tags_before_a_run_that_made_none(self):
        self.run_page(r'''
await open();
await act(box("Rooms")); await runAll(); await findNow();
await control("no_doors"); await act(box("Doors")); await runAll();
assert.equal($("report-title").textContent, "No tags were made. 3 elements got none.");
assert.equal(given.made, 2); assert.ok(given.goes_on);
assert.ok(note().startsWith("The 2 tags made before stay. Take back is then only for the new ones. This tries what got no tag once more. "), note());
''')

    def test_a_press_that_can_do_nothing_promises_nothing(self):
        self.run_page(r'''
await open();
tap($("scope-views")); spoken.length = 0; tap(run());
assert.ok(!spoken.some(w => /If the count stays the same/.test(w)), spoken.join("|"));
await settle(); await flush(); assert.equal(sent("tag").length, 0);
''')

    def test_the_button_says_why_it_cant_be_pressed(self):
        self.run_page(r'''
await open();
assert.equal(note(), "Check the categories that get tags.");
await act(box("Doors"));
await runAll();
assert.equal(note(), "Nothing in the checked categories needs a tag.");
assert.ok(locked(run())); assert.equal(label(), "Tag elements");
tap(run()); assert.equal(sent("tag").length, 1); assert.ok(spoken.includes("Nothing in the checked categories needs a tag."));
await control("away", true);
await comeBack();
assert.match(note(), /^Another project is active in Revit\./); assert.ok(problem()); assert.equal(state(), "Problem");
''')

    def test_a_run_that_cannot_start_says_why(self):
        self.run_page(r'''
await open();
await checkAll();
await control("away", true);
spoken.length = 0;
await runAll();
assert.match(note(), /^Another project is active in Revit/); assert.ok(problem()); assert.ok(!shown("report")); assert.ok(!$("main-body").inert);
assert.equal(spoken.filter(w => /Another project is active/.test(w)).length, 1, "once");
await control("away", false);
await runAll();
assert.ok(shown("report")); assert.ok(!shown("report-error"));
''')

    def test_views_that_are_others_by_now(self):
        self.run_page(r'''
await open();
await act($("scope-on_sheets")); await findNow(); await checkAll();
await control("another_view");
await runAll();
assert.equal(note(), "What to look at has changed. Find the elements again."); assert.ok(problem());
assert.ok(locked(run())); assert.equal(await control("tags_made"), 3);
await findNow();
assert.ok(!problem()); assert.ok(spoken.some(w => /^Found in 5 views/.test(w))); await runAll(); assert.ok(shown("report"));
''')

    def test_a_run_that_fails_says_why(self):
        self.run_page(r'''
await open();
await act($("scope-on_sheets")); await findNow(); await checkAll();
await pressRun(); await onward(); await onward();
await control("away", true);
await work();
assert.ok(shown("report")); assert.ok(shown("report-error"));
assert.match($("report-error").textContent, /Another project is active in Revit/);
assert.match($("report-title").textContent, /Stopped after 1 of 4 views\.$/);
assert.ok(spoken.some(w => /Another project is active/.test(w)));
''')

    def test_a_run_that_ends_without_a_state(self):
        self.run_page(r'''
await open();
await checkAll();
await pressRun(); await onward();
await control("silent", true);
for (const event of await control("step")) await happen(event);
assert.equal(note(), "division by zero."); assert.ok(problem()); assert.ok(!$("main-body").inert, "the page doesn't wait anymore");
assert.equal(spoken.filter(w => w === "division by zero.").length, 1);
nothingWaits("tag"); waiting("look_again");
await control("silent", false);
await settle(); await held();
assert.equal(note(), "division by zero.", "it is still what the user has to know");
assert.equal(given.made, 14); assert.equal(number("Doors"), "0 to tag"); assert.ok(shown("btn-show-report"));
await act($("btn-show-report")); assert.match($("report-title").textContent, /^14 tags in 1 view\./);
await findNow(); assert.ok(!problem());
''')

    def test_what_nobody_knows_is_said(self):
        self.run_page(r'''
await open();
await control("unreadable"); await checkAll(); await runAll();
assert.match(resultOf("Level 1").textContent, /tags?Revit couldn't tell what 1 tag here is on, so an element of Doors can have two now\./);
''')
        self.run_page(r'''
await open();
await control("unconfirmed"); await checkAll(); await runAll();
assert.equal(state(), "Problem"); assert.match($("report-title").textContent, /^Revit did not confirm what is left in Level 1\./);
assert.ok(shown("report-error"));
assert.match(resultOf("Level 1").textContent, /^Level 1Revit/, "and nothing about how many tags there are");
''')


@unittest.skipUnless(NODE, "Node required")
class ClosingTests(NodeCase):
    def test_every_way_out_asks_when_something_would_be_lost(self):
        self.run_page(r'''
await open();
await act($("btn-close")); assert.ok(await control("closed"), "nothing made, so it just closes");
''')
        self.run_page(r'''
await open();
await act($("scope-on_sheets")); await findNow(); await checkAll(); await pressRun(); await onward();
await windowX();
assert.match(asked(), /^Stop tagging and close\? The view that is being tagged is finished first\./);
assert.equal(active().textContent, "Keep tagging");
await answerDialog("Keep tagging"); assert.equal(sent("stop").length, 0); assert.ok(!(await control("closed")));
await esc(); assert.ok(dialog(), "Escape asks too"); await esc(); assert.ok(!dialog(), "and closes the question");
tap($("btn-close")); await flush(); await answerDialog("Stop and close");
assert.equal(sent("stop").length, 1); assert.match(note(), /The window closes then\.$/);
await work();
assert.ok(await control("closed"));
''')
        self.run_page(r'''
await open();
await checkAll(); await runAll();
await windowX();
assert.match(asked(), /^Close and keep these 14 tags\? These tags stay\. After closing, only Undo in Revit takes them back, one view at a time\./);
assert.equal(active().textContent, "Keep open");
await answerDialog("Keep open"); assert.ok(!(await control("closed")));
// Escape closes what is open first: the question, then the report, and only then the window.
await esc(); assert.ok(!shown("report")); assert.ok(active().closest(".at-cat"));
await esc(); assert.ok(dialog()); await answerDialog("Close");
assert.ok(await control("closed"));
''')

    def test_a_run_that_ends_while_the_question_is_open_leaves_the_report_with_the_keyboard(self):
        self.run_page(r'''
await open();
await checkAll(); await pressRun();
await windowX(); assert.ok(dialog());
for (let i = 0; i < 3; i++) for (const event of await control("step")) await happen(event);
assert.ok(dialog(), "the question stays"); assert.ok(shown("report"));
await answerDialog("Keep tagging");
assert.ok(active() === $("report-title")); assert.equal(sent("stop").length, 0);
''')

    def test_a_find_that_is_closed_is_stopped_and_closed_without_a_question(self):
        self.run_page(r'''
await open();
await act($("scope-on_sheets")); tap($("btn-find")); await settle(); await onward();
await windowX(); assert.ok(!dialog()); assert.equal(sent("stop").length, 1);
await work();
assert.ok(await control("closed"));
''')

    def test_a_page_that_breaks_closes_when_asked(self):
        self.run_page(r'''
await open();
await checkAll();
windowEvent("error", {message: "boom"});
assert.match(note(), /^The page stopped working, so nothing can be changed\./); assert.ok($("main-body").inert); assert.ok(locked(run()));
assert.ok(active() === $("btn-close")); assert.ok(spoken.some(w => /stopped working/.test(w)));
await settle();
assert.ok(sent("client_error").some(m => m.kwargs.message === "boom"));
tap(run()); assert.equal(sent("tag").length, 0);
await windowX(); assert.ok(!dialog()); assert.ok(await control("closed"));
''')

    def test_a_page_that_breaks_during_a_run_says_what_revit_did_and_stays_inert(self):
        self.run_page(r'''
await open();
await checkAll(); await pressRun(); await onward();
windowEvent("error", {message: "boom"});
assert.match(note(), /^The page stopped working while Revit was making tags\./);
await work();
assert.match(note(), /^Revit has finished: 14 tags in 1 view\. Close this window and run the tool again\.$/);
assert.ok($("main-body").inert); assert.ok(locked(run())); assert.ok(!shown("report"));
''')


if __name__ == "__main__":
    unittest.main()
