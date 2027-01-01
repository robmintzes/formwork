# SPDX-License-Identifier: MIT
"""Level tools: the generated HTML and script of the one page behind three buttons, over a stand-in document, talking to the web kit's own bridge. The page runs in Node, and what it asks Python is answered while it runs
by the tools' real Python on the stand-in Revit, so a change on either side of the contract shows here. The look is reviewed in a browser."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import unittest

from formwork_engine.adapters.level_tools import ADD_FINISH, ADD_SLAB, LEVEL_PAIR
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from formwork_engine.tokens import contrast_ratio
from tests.support import revit_levels
from tests.support.level_tools import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_spot_elevation_page import BROWSER, _mixed
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "tool.js")
NODE = shutil.which("node")
PORTS = (LEVEL_PAIR, ADD_FINISH, ADD_SLAB)


def rendered(name="bimxbert", tool=ADD_FINISH):
    values = template_values(profile(name), tool)
    return {file: render_template(tool, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- what somebody does in Revit meanwhile
def rename(host, old, new):
    host.doc.level(old)._name = new


def only(host, *names):
    """The window has just these levels picked."""
    references = [revit_levels.reference(host.doc.level(name)) for name in names]
    host.window.picked = host.module.reader.picked_of(host.doc, references)


def close_project(host, yes):
    host.doc.IsValidObject = not yes


def head(host, level, name):
    host.doc.level(level).kind = host.doc.heads[name].Id


def warn(host, text):
    host.doc.warns = [text]


def central_is_gone(host):
    host.doc.answers = False


def no_copy_monitor(host):
    host.doc.can_post = False


def posted_copy_monitor(host):
    return [len(host.module.uidoc.Application.posted), bool(getattr(host.window, "closed", False))]


def pick_next(host, up):
    """The next click in Revit: ``up`` feet above the picked level, None for Esc, or "error" when Revit can't pick there."""
    answer = None if up is None else revit_levels.Refusal("No work plane.") if up == "error" else revit_levels.XYZ(0, 5, host.window.picked[0].z + up)
    host.module.uidoc.Selection.answers = [answer]


def no_head(host, word):
    for key, kind in list(host.doc.elements.items()):
        if isinstance(kind, revit_levels.LevelType) and word in kind.Name:
            del host.doc.elements[key]


def plan_view(host, name):
    revit_levels.ViewPlan(host.doc, name, "FloorPlan", host.doc.level("Level 1"))


def wrong_parameter(host):
    revit_levels.GlobalParameter(host.doc, "Finish Floor Offset", "Text", 1.0)


def broken_record(host):
    newer_record(host, "?")


def newer_record(host, text='{"version": 99, "changed": 1, "levels": {}}'):
    """The project has a record that a newer version of the toolbar has saved."""
    standards = host.module.standards
    standards.write(host.doc, dict(standards.FIRM, finish_name="{floor} FIN"), [])
    for element in host.doc.stored:
        for entity in element.entities.values():
            entity.values["text"] = text


def nobody_knows(host):
    """This copy of the project hasn't heard yet who has what."""
    host.doc.unseen = set(host.doc.held)


def hold_record(host):
    host.doc.held[host.doc.stored[0].Id] = "jdoe"


def record(host):
    return host.module.standards.read(host.doc).values


def levels(host):
    return host.doc.levels()


def parameters(host):
    return sorted(each.Name for each in host.doc.elements.values() if isinstance(each, revit_levels.GlobalParameter))


CONTROLS = {function.__name__: function for function in (rename, only, head, close_project, warn, central_is_gone, no_copy_monitor, posted_copy_monitor, pick_next, no_head, plan_view, wrong_parameter,
                                                        newer_record, broken_record, nobody_knows, hold_record, record, levels, parameters)}

# ---------------------------------------------------------------- the page in Node, Python beside it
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
const control = async (name, ...args) => (await ask({control: name, args})).result;
// Answers the oldest message that waits with what Python really says.
async function serve(method = "plan") {
  const message = waiting(method), reply = await python(message);
  await answer(message, reply.result, reply.ok ? null : reply.error);
  return reply;
}
// Answers everything that the page asks, one thing after the other.
async function settle() { while (open_calls().length) await serve(open_calls()[0].method); }
async function wait(ms) { tick(ms); await flush(); }
const open = async () => { await flush(); await serve("init_data"); await serve(); };

function tap(el) {
  assert.ok(el, "nothing to tap");
  keyboard = false;
  dispatch(el, "pointerdown");
  moveFocus(el);
  dispatch(el, "pointerup");
  if (el.tagName === "input" && (el.type === "radio" || el.type === "checkbox")) {
    const was = el.checked;
    el.checked = el.type === "checkbox" ? !was : true;
    dispatch(el, "click");
    if (el.checked !== was) dispatch(el, "change");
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
function type(id, value) { moveFocus($(id)); $(id).value = value; dispatch($(id), "input"); }
function windowEvent(name, props) {
  const event = Object.assign({type: name, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; },
    stopImmediatePropagation() {}, stopPropagation() {}}, props);
  window.dispatchEvent(event);
  return event;
}
const spoken = [];
const announce = window[NS + "ui"].announce;
window[NS + "ui"].announce = words => { spoken.push(words); announce(words); };

const run = () => $("btn-run"), runLabel = () => $("run-label").textContent, state = () => $("tool-state").textContent;
const locked = el => el.getAttribute("aria-disabled") === "true";
const note = () => $("note").textContent;
const danger = () => $("note").classList.contains("problem");
const hint = () => $("note").classList.contains("lv-hint");
const shown = id => { for (let n = $(id); n; n = n.parentNode) if (n.hidden) return false; return true; };
const headline = () => $("headline").textContent;
const rows = () => $("rows").children.map(li => li.children.map(p => p.textContent).join(" | "));
const rowClass = at => $("rows").children[at].className;
const radios = () => $("distance-options").querySelectorAll("input");
const radio = value => radios().find(r => r.value === value);
const chosen = () => radios().filter(r => r.checked).map(r => r.value);
const focus = () => document.activeElement.id || document.activeElement.value;
const field = key => $("name-" + key);
'''


class NodeCase(unittest.TestCase):
    def run_page(self, body, query="", name="bimxbert", before="", setup=(), tool=ADD_FINISH):
        files = rendered(name, tool)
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
            for control in setup:
                CONTROLS[control[0]](host, *control[1:])
            with tempfile.TemporaryDirectory(prefix="lv-page-") as folder:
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
                                reply = {"ok": True, "result": CONTROLS[message["control"]](host, *message["args"])}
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


class RenderTests(unittest.TestCase):
    def test_the_page_is_neutral_mit_and_offline_for_both_profiles(self):
        for name in PROFILES:
            for tool in PORTS:
                files = rendered(name, tool)
                with self.subTest(profile=name, tool=tool.surface):
                    diags = Diagnostics()
                    check_outputs([text_file("page/" + file, content, tool.surface) for file, content in files.items()], diags)
                    self.assertFalse(diags.has_errors, diags.items)
                for file, content in files.items():
                    with self.subTest(profile=name, tool=tool.surface, file=file):
                        self.assertNotIn("SPDX", content)
                        self.assertNotRegex(content, r"(?i)rgdt|rockwell|\brg-")
                        self.assertNotRegex(content, r"\{\{")
                        self.assertNotIn("—", content)

    def test_each_button_opens_the_page_with_its_own_name(self):
        for tool in PORTS:
            page = rendered(tool=tool)["tool.html"]
            with self.subTest(tool=tool.surface):
                self.assertIn('id="title">{}</h1>'.format(tool.title), page)
                self.assertIn("<title>{} · ".format(tool.title), page)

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
                values = template_values(profile(name), ADD_FINISH)
                self.assertLessEqual(set(re.findall(r"https://([\w.-]+)", page)), {values["assets_host"], values["tool_host"]})

    def test_the_page_uses_the_kits_parts(self):
        page = rendered()["tool.html"]
        for part in ('class="ws-header"', 'class="ws-wordmark"', 'class="ws-motion"', 'class="ws-kicker"', 'data-usage="one-time"', "ws-actions", "ws-check", "/bridge.js", "/tool-ui.js", "/motion.js", "/workspace.css"):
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
                    self.assertRegex(selector, r"^(lv|ws)(-|$)")

    def test_the_rows_scroll_with_the_page_and_not_in_a_box_of_their_own(self):
        css = rendered()["tool.css"]
        for rule in re.findall(r"([^{}]*lv-rows[^{}]*)\{([^}]*)\}", css):
            self.assertNotRegex(rule[1], r"overflow|max-height|height:")

    def test_words_and_marks_can_be_seen_in_both_profiles(self):
        for name in PROFILES:
            tokens = profile(name).tokens
            ink, muted, card, paper, sunken = (tokens.color("color." + key) for key in
                                               ("text.primary", "text.secondary", "surface.card", "surface.default", "surface.sunken"))
            with self.subTest(profile=name):
                for text_color, ground in ((ink, card), (ink, paper), (muted, card), (muted, paper), (_mixed(muted, ink, .75), sunken),
                                           (tokens.color("color.status.danger.fg"), tokens.color("color.status.danger.bg"))):
                    self.assertGreaterEqual(contrast_ratio(text_color, ground), 4.5)
                for mark in (tokens.color("color.line.strong"), tokens.color("color.status.danger.fg"), tokens.color("color.focus.ring")):
                    self.assertGreaterEqual(contrast_ratio(mark, paper), 3)

    @unittest.skipUnless(NODE, "Node required")
    def test_the_script_parses_for_both_profiles_and_all_three_buttons(self):
        for name in PROFILES:
            for tool in PORTS:
                with self.subTest(profile=name, tool=tool.surface):
                    result = subprocess.run([NODE, "--check", "-"], input=rendered(name, tool)["tool.js"], capture_output=True, text=True, encoding="utf-8")
                    self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(NODE, "Node required")
class ListTests(NodeCase):
    def test_each_picked_level_has_a_row_with_its_name_now_then_and_the_other_level(self):
        self.run_page(r'''
assert.equal(state(), "Reading the project…"); assert.ok($("main-body").inert); assert.ok(locked(run()));
await flush();
assert.deepEqual(last("init_data").kwargs, {});
await serve("init_data");
assert.deepEqual(last("plan").kwargs, {choices: {distance: {parameter: "Finish Floor Offset"}, views: false}});
await serve();
assert.equal(state(), ""); assert.ok(!$("main-body").inert);
assert.equal(headline(), "4 floors");
assert.deepEqual(rows(), [
  "Level 1 → becomes Level 1 TOS | New: Level 1 FFL, at 0' - 4\"",
  "Level 2 → becomes Level 2 TOS | New: Level 2 FFL, at 14' - 4\"",
  "Level 3 TOS Nothing to do.",
  "LEVEL 10 → becomes LEVEL 10 TOS Linked | Gets a copy here. New: LEVEL 10 FFL, at 110' - 4\""]);
assert.ok(/lv-row--quiet/.test(rowClass(2)) && !/lv-row--quiet/.test(rowClass(0)));
assert.equal(runLabel(), "Rename 2 levels, add 4");
assert.ok(!locked(run()));
assert.equal(note(), "Names the slab levels and adds their finish levels. One step in Undo.");
assert.ok(!danger() && !hint());
assert.equal(run().getAttribute("aria-describedby"), "note");
assert.ok(!shown("pair"));
''')

    def test_the_slab_button_is_the_mirror_of_it(self):
        self.run_page(r'''
await open();
assert.equal(headline(), "2 floors");
assert.deepEqual(rows(), [
  "Level 3 FFL Nothing to do.",
  "Penthouse → becomes Penthouse FFL | New: Penthouse TOS, at 59' - 8\""]);
assert.equal(runLabel(), "Rename 1 level, add 1");
assert.equal(note(), "Names the finish levels and adds their slab levels. One step in Undo.");
''', "slab", tool=ADD_SLAB)

    def test_a_row_that_is_skipped_says_so_with_a_word_and_the_headline_counts_it(self):
        self.run_page(r'''
await open();
assert.equal(headline(), "2 floors, 2 left out");
const found = rows();
assert.equal(found[0], "TOS Left out | Its name doesn't say which floor it is.");
assert.equal(found[2], "Level 3 FFL Left out | By its name this is a finish level, and not a slab level.");
assert.ok(/lv-row--skip/.test(rowClass(0)) && /lv-row--skip/.test(rowClass(2)) && !/lv-row--skip/.test(rowClass(1)));
assert.equal(found[3], "Penthouse → becomes Penthouse TOS | Terrace is where its finish level would go (60' - 4\"), so none is made.");
assert.equal(runLabel(), "Rename 2 levels, add 1"); assert.ok(!locked(run()));
''', "skip")

    def test_the_other_level_can_be_renamed_or_there_already(self):
        self.run_page(r'''
await open();
assert.equal(rows()[2], "Level 3 TOS → becomes Level 3 SSL | Level 3 FFL becomes Level 3 FIN, at 26' - 4\"");
assert.equal(runLabel(), "Rename 4 levels, add 4");
''', "own")
        self.run_page(r'''
await open();
assert.equal(rows()[2], "Level 3 T.O.S. → becomes Level 3 TOS | Is there: Level 3 FFL, at 26' - 4\"");
assert.equal(runLabel(), "Rename 3 levels, add 4");
''', setup=[("rename", "Level 3 TOS", "Level 3 T.O.S.")])

    def test_sixty_floors_are_all_in_the_one_list(self):
        self.run_page(r'''
await open();
assert.equal($("rows").children.length, 59);
assert.equal(headline(), "59 floors");
''', "many")

    def test_when_there_is_nothing_to_do_the_button_is_locked_and_says_why(self):
        self.run_page(r'''
await open();
assert.equal(headline(), "1 floor");
assert.deepEqual(rows(), ["Level 3 TOS Nothing to do."]);
assert.ok(locked(run())); assert.equal(note(), "There is nothing to do for these levels."); assert.equal(runLabel(), "Add Finish Levels");
tap(run()); nothingWaits("execute"); assert.equal(spoken[spoken.length - 1], note());
''', setup=[("only", "Level 3 TOS")])
        self.run_page(r'''
await open();
assert.equal(headline(), "1 level left out");
assert.ok(locked(run())); assert.equal(note(), "Nothing can be done for these levels. The list says why.");
''', setup=[("only", "Level 3 FFL")])

    def test_a_floor_that_only_gets_its_head(self):
        self.run_page(r'''
await open();
assert.deepEqual(rows(), ["Level 3 TOS | Is there: Level 3 FFL, at 26' - 4\""]);
assert.equal(runLabel(), "Set the level heads"); assert.ok(!locked(run()));
''', setup=[("only", "Level 3 TOS"), ("head", "Level 3 TOS", "Circle Head")])

    def test_without_a_distance_the_picked_levels_are_listed_by_name(self):
        self.run_page(r'''
await open();
assert.equal(headline(), "4 levels picked");
assert.deepEqual(rows(), ["Level 1", "Level 2", "Level 3 TOS", "LEVEL 10"]);
''', "none")


@unittest.skipUnless(NODE, "Node required")
class PairTests(NodeCase):
    def test_the_pair_starts_with_the_floors_name_and_shows_both_levels_as_they_will_be(self):
        self.run_page(r'''
await open();
assert.equal(focus(), "floor"); assert.equal(headline(), "A new floor"); assert.ok(!shown("rows"));
assert.equal($("title").textContent, "Level Pair");
assert.equal($("height-label").textContent, "Height above Level 2");
assert.deepEqual(last("plan").kwargs, {choices: {distance: {parameter: "Finish Floor Offset"}, floor: "", height: "", clicked: false, views: false}});
assert.ok(locked(run())); assert.equal(runLabel(), "Make both levels");
assert.equal(note(), "Type the name of the floor, such as Level 2."); assert.ok(hint() && !danger());
assert.ok(!shown("pair-levels"));
type("floor", "Level 5 FFL"); await wait(150); await serve();
assert.equal(note(), "Click where the finish level goes, or type how far it is above Level 2."); assert.ok(hint() && !danger());
assert.equal($("finish-name").textContent, "Level 5 FFL"); assert.equal($("slab-name").textContent, "Level 5 TOS");
assert.equal($("finish-height").textContent, ""); assert.ok(shown("pair-levels"));
type("height", "20'"); await wait(150); await serve();
assert.equal($("finish-height").textContent, "at 34' - 0\""); assert.equal($("slab-height").textContent, "at 33' - 8\"");
assert.ok(!locked(run())); assert.equal(note(), "Makes the finish level and the slab level. One step in Undo.");
assert.equal($("floor").getAttribute("aria-invalid"), null); assert.equal($("height").getAttribute("aria-invalid"), null);
''', "pair", tool=LEVEL_PAIR)

    def test_what_is_wrong_is_a_problem_and_marks_its_field(self):
        self.run_page(r'''
await open();
type("floor", "Level 3"); await wait(150); await serve();
assert.equal(note(), "This floor has a level Level 3 TOS already. To add its other one, use Add Finish Levels or Add Slab Levels."); assert.ok(danger() && !hint(), "even before a height is typed");
assert.equal($("floor").getAttribute("aria-invalid"), "true");
type("floor", "Level 5"); type("height", "abc"); await wait(150); await serve();
assert.equal(note(), "abc is not a height."); assert.ok(danger()); assert.equal($("height").getAttribute("aria-invalid"), "true");
assert.equal($("floor").getAttribute("aria-invalid"), null);
type("height", "12'"); await wait(150); await serve();
assert.equal(note(), "Level 3 TOS is at 26' - 0\" already."); assert.ok(danger());
assert.equal($("height").getAttribute("aria-describedby"), "note");
assert.ok(locked(run())); tap(run()); nothingWaits("execute"); assert.equal(focus(), "height");
''', "pair", tool=LEVEL_PAIR)

    def test_the_plan_is_asked_for_150_ms_after_the_last_key(self):
        self.run_page(r'''
await open();
type("floor", "L"); await wait(100); type("floor", "Le"); await wait(149); nothingWaits("plan");
await wait(1); assert.equal(waiting("plan").kwargs.choices.floor, "Le");
assert.equal(open_calls().length, 1);
''', "pair", tool=LEVEL_PAIR)

    def test_an_answer_that_comes_late_is_dropped(self):
        self.run_page(r'''
await open();
type("floor", "Level 5"); await wait(150); const first = waiting("plan");
type("floor", "Level 6"); await wait(150);
const old = await python(first); await answer(first, old.result);
assert.equal($("finish-name").textContent, "", "the old answer isn't shown");
await serve(); assert.equal($("finish-name").textContent, "Level 6 FFL");
''', "pair", tool=LEVEL_PAIR)

    def test_click_in_revit_puts_the_height_in_its_field(self):
        self.run_page(r'''
await open();
type("floor", "Level 5"); await wait(150); await serve();
await control("pick_next", 12.5);
tap($("btn-pick")); const call = waiting("pick_height");
assert.ok(locked(run()) && locked($("btn-pick")));
assert.equal($("btn-pick").textContent, "Waiting for your click…");
tap($("btn-pick")); assert.equal(sent("pick_height").length, 1);
await serve("pick_height");
assert.equal($("height").value, "12' - 6\""); assert.equal($("btn-pick").textContent, "Pick the height in Revit"); assert.equal(focus(), "btn-pick");
assert.equal(last("plan").kwargs.choices.height, "12' - 6\"");
await serve(); assert.equal($("finish-height").textContent, "at 26' - 6\""); assert.ok(spoken.some(w => w.includes("12' - 6\"")));
// Esc in Revit leaves the field, and says nothing.
await control("pick_next", null);
tap($("btn-pick")); await serve("pick_height");
assert.equal($("height").value, "12' - 6\""); assert.ok(!danger());
await control("pick_next", "error");
tap($("btn-pick")); await serve("pick_height");
assert.equal(note(), "Nothing can be picked in this view. Open an elevation or a section."); assert.ok(danger());
''', "pair", tool=LEVEL_PAIR)

    def test_a_pair_that_is_right_is_heard(self):
        self.run_page(r'''
await open();
type("floor", "Level 7"); type("height", "abc"); await wait(150); await serve(); await wait(500);
type("height", "40'"); await wait(150); await serve(); await wait(500);
assert.equal(spoken[spoken.length - 1], "Level 7 FFL at 54' - 0\", Level 7 TOS at 53' - 8\". Ready.");
''', "pair", tool=LEVEL_PAIR)

    def test_a_height_that_was_clicked_counts_until_somebody_types(self):
        self.run_page(r'''
await open();
type("floor", "Level 5"); await wait(150); await serve();
await control("pick_next", 12.51); tap($("btn-pick")); await serve("pick_height");
const words = $("height").value; assert.equal(last("plan").kwargs.choices.clicked, true); await serve();
type("height", "9'"); type("height", words); await wait(150);
assert.equal(last("plan").kwargs.choices.height, words); assert.equal(last("plan").kwargs.choices.clicked, false);
''', "pair", tool=LEVEL_PAIR)

    def test_click_in_revit_with_no_name_goes_back_to_the_name(self):
        self.run_page(r'''
await open();
await control("pick_next", 12.5);
tap($("btn-pick")); await serve("pick_height");
assert.equal(focus(), "floor"); assert.equal($("height").value, "12' - 6\"");
''', "pair", tool=LEVEL_PAIR)

    def test_enter_in_a_field_does_not_press_the_button(self):
        self.run_page(r'''
await open();
type("floor", "Level 5"); type("height", "20'"); await wait(150); await serve();
assert.ok(!locked(run()));
moveFocus($("floor")); assert.ok(press("Enter").defaultPrevented);
moveFocus($("height")); assert.ok(press("Enter").defaultPrevented);
await settle(); nothingWaits("execute"); assert.equal(sent("execute").length, 0);
''', "pair", tool=LEVEL_PAIR)

    def test_enter_in_a_field_asks_for_the_plan_right_away(self):
        self.run_page(r'''
await open();
type("floor", "Level 5"); press("Enter");
assert.equal(waiting("plan").kwargs.choices.floor, "Level 5");
''', "pair", tool=LEVEL_PAIR)

    def test_a_pair_that_is_made_closes_the_window(self):
        self.run_page(r'''
await open();
type("floor", "Level 5"); type("height", "20'"); await wait(150); await serve();
tap(run());
assert.deepEqual(last("execute").kwargs, {choices: {distance: {parameter: "Finish Floor Offset"}, floor: "Level 5", height: "20'", clicked: false, views: false}});
await serve("execute");
assert.equal(sent("close_window").length, 1);
const found = await control("levels");
assert.equal(found["Level 5 FFL"], 34.0);
''', "pair", tool=LEVEL_PAIR)


@unittest.skipUnless(NODE, "Node required")
class DistanceTests(NodeCase):
    def test_with_a_global_parameter_the_distance_is_one_line(self):
        self.run_page(r'''
await open();
assert.ok(shown("distance-line"));
assert.equal($("distance-words").textContent, "Slab is 0' - 4\" below. From the global parameter Finish Floor Offset.");
assert.equal($("btn-change-distance").textContent, "Change");
assert.ok(!shown("distance-choices")); assert.ok(!shown("no-parameter"));
''')

    def test_change_opens_the_choices(self):
        self.run_page(r'''
await open();
tap($("btn-change-distance"));
assert.ok(shown("distance-choices")); assert.ok(!shown("distance-line"));
assert.deepEqual(radios().map(r => r.value), ["Finish Floor Offset", ""]);
assert.deepEqual(chosen(), ["Finish Floor Offset"]); assert.equal(focus(), "Finish Floor Offset");
assert.equal($("distance-options").children[0].textContent, "Finish Floor Offset, 0' - 4\"");
assert.equal($("distance-options").children[1].textContent, "Type it");
assert.ok(!shown("typed-box"));
tap(radio("")); assert.ok(shown("typed-box")); assert.ok(!shown("make-row"), "there is one already");
assert.ok(shown("untied")); assert.equal($("untied").textContent, "The two levels won't be tied to each other.");
await serve();
type("typed", "6\""); await wait(150);
assert.deepEqual(waiting("plan").kwargs.choices.distance, {typed: "6\"", make: false});
await serve();
assert.equal(rows()[0], "Level 1 → becomes Level 1 TOS | New: Level 1 FFL, at 0' - 6\"");
''')

    def test_without_a_global_parameter_the_choices_are_open_with_a_field(self):
        self.run_page(r'''
await open();
assert.ok(shown("distance-choices")); assert.ok(!shown("distance-line"));
assert.equal(radios().length, 0, "nothing else to choose from");
assert.ok(shown("typed-box")); assert.ok(shown("make-row")); assert.ok($("make").checked);
assert.equal($("make-words").textContent, "Make a global parameter Finish Floor Offset with it, so that all pairs follow it");
assert.ok(!shown("untied"));
assert.equal(focus(), "typed");
assert.equal(note(), "Type how far a slab is below its finish."); assert.ok(hint() && !danger());
assert.equal($("typed").getAttribute("aria-invalid"), null);
type("typed", "abc"); await wait(150); await serve();
assert.equal(note(), "abc is not a length."); assert.ok(danger()); assert.equal($("typed").getAttribute("aria-invalid"), "true");
assert.equal($("typed").getAttribute("aria-describedby"), "note");
tap($("make")); assert.ok(shown("untied")); await serve();
type("typed", "4\""); await wait(150); await serve();
assert.ok(!locked(run())); assert.equal($("typed").getAttribute("aria-invalid"), null);
tap($("make")); await serve();
assert.deepEqual(last("plan").kwargs.choices.distance, {typed: "4\"", make: true});
tap(run()); await serve("execute");
assert.deepEqual(await control("parameters"), ["Finish Floor Offset"]);
''', "none")

    def test_the_projects_other_parameters_can_be_chosen_and_none_is(self):
        self.run_page(r'''
await open();
assert.ok(shown("distance-choices"));
assert.deepEqual(radios().map(r => r.value), ["Raised Floor", "Topping", ""]);
assert.deepEqual(chosen(), [], "nobody has said that one of them is it");
assert.equal(focus(), "headline"); assert.ok(!shown("typed-box") && !shown("kept-note"));
assert.deepEqual(last("plan").kwargs.choices.distance, {});
assert.equal(note(), "Choose how far the slab is below the finish."); assert.ok(hint() && !danger()); assert.ok(locked(run()));
tap(run()); assert.equal(focus(), "Raised Floor");
tap(radio("Topping")); await serve();
assert.deepEqual(last("plan").kwargs.choices.distance, {parameter: "Topping"}); assert.ok(!locked(run()));
assert.equal($("kept-note").textContent, "This project will remember your choice.");
assert.ok(shown("kept-note"));
assert.ok(!shown("typed-box"));
tap(radio("")); await serve(); assert.ok(shown("typed-box") && shown("make-row") && !shown("kept-note"));
''', "others")

    def test_a_parameter_that_cant_say_the_distance_is_said_there(self):
        self.run_page(r'''
await open();
assert.ok(shown("no-parameter"));
assert.equal($("no-parameter").textContent, "The global parameter Finish Floor Offset is not a length.");
assert.ok(shown("typed-box")); assert.ok(!shown("make-row"), "the name is taken");
assert.ok(shown("untied"));
''', "none", setup=[("wrong_parameter",)])


@unittest.skipUnless(NODE, "Node required")
class NamesTests(NodeCase):
    def test_the_names_are_one_line_that_says_whose_they_are(self):
        self.run_page(r'''
await open();
assert.equal($("names-words").textContent, "Names are BIMxBert's standard.");
assert.equal($("btn-names").textContent, "Change for this project");
assert.ok(!shown("names-panel")); assert.equal($("btn-names").getAttribute("aria-expanded"), "false");
''')
        self.run_page(r'''
await open();
assert.equal($("names-words").textContent, "Names are this project's own.");
''', "own")

    def test_the_second_firm_has_its_own_names(self):
        self.run_page(r'''
await open();
assert.match($("names-words").textContent, /^Names are Quillmoor's standard/);
assert.ok($("rows").children.length);
''', name="quillmoor")

    def test_the_six_fields_have_the_words_of_the_design_and_the_firms_answers_behind_them(self):
        self.run_page(r'''
await open();
tap($("btn-names"));
assert.ok(shown("names-panel")); assert.equal($("btn-names").getAttribute("aria-expanded"), "true");
assert.equal(focus(), "name-finish_name");
const labels = $("names-panel").querySelectorAll("label").map(l => l.textContent);
assert.deepEqual(labels, ["Name of a finish level", "Name of a slab level", "Head of a finish level", "Head of a slab level", "Global parameter", "Workset"]);
assert.deepEqual(["finish_name", "slab_name", "finish_head", "slab_head", "distance_parameter", "workset"].map(k => [field(k).placeholder, field(k).value]),
  [["{floor} FFL", ""], ["{floor} TOS", ""], ["AFF", ""], ["TOS", ""], ["Finish Floor Offset", ""], ["Shared Levels and Grids", ""]]);
assert.ok(!shown("name-workset"), "only in a workshared project");
assert.equal($("names-all").textContent, "This changes it for everybody who works in this project.");
assert.equal($("btn-save").textContent, "Save for this project");
assert.equal($("btn-save").getAttribute("aria-describedby"), "names-all");
assert.ok(!shown("btn-back"), "nothing is the project's own");
''')
        self.run_page(r'''
await open();
tap($("btn-names")); assert.ok(shown("name-workset"));
''', "held")
        self.run_page(r'''
await open();
tap($("btn-names"));
assert.equal(field("finish_name").value, "{floor} FIN"); assert.equal(field("slab_name").value, "{floor} SSL"); assert.equal(field("finish_head").value, "");
assert.ok(shown("btn-back")); assert.equal($("btn-back").textContent, "Back to BIMxBert's");
''', "own")

    def test_saving_keeps_all_six_for_the_project_and_the_list_follows(self):
        self.run_page(r'''
await open();
tap($("btn-names"));
type("name-finish_name", " {floor} FIN ");
nothingWaits("plan");
tap($("btn-save"));
assert.deepEqual(last("keep_names").kwargs, {values: {finish_name: "{floor} FIN", slab_name: "{floor} TOS", finish_head: "AFF", slab_head: "TOS",
  distance_parameter: "Finish Floor Offset", workset: "Shared Levels and Grids"}});
tap($("btn-save")); assert.equal(sent("keep_names").length, 1);
await serve("keep_names");
assert.ok(!shown("names-panel")); assert.equal(focus(), "btn-names");
assert.equal($("names-words").textContent, "Names are this project's own.");
assert.equal(spoken[spoken.length - 1], "Saved for this project.");
await serve();
assert.match(rows()[0], /New: Level 1 FIN/);
assert.equal((await control("record")).finish_name, "{floor} FIN");
''')

    def test_names_that_arent_saved_hold_the_button(self):
        self.run_page(r'''
await open();
tap($("btn-names")); assert.ok(!locked(run()));
assert.equal($("names-hint").textContent, "{floor} is where the name of the floor goes, and a head is a word in the name of a level type. A blank field keeps BIMxBert's, shown in gray.");
type("name-finish_name", "{floor} FIN");
const UNSAVED = "Save the names for this project first, or press Esc to drop them.";
assert.ok(locked(run())); assert.equal(note(), UNSAVED); assert.ok(hint());
tap(run()); nothingWaits("execute"); assert.equal(focus(), "btn-save"); assert.equal(spoken[spoken.length - 1], UNSAVED);
press("Escape"); assert.ok(!shown("names-panel")); assert.ok(!locked(run()));
tap($("btn-names")); assert.equal(field("finish_name").value, ""); type("name-finish_name", "{floor} FIN");
tap($("btn-save")); await serve("keep_names"); await serve(); assert.ok(!locked(run()));
assert.match(rows()[0], /New: Level 1 FIN/);
''')

    def test_a_typed_distance_stays_when_names_are_saved(self):
        self.run_page(r'''
await open(); tap(radio("")); type("typed", "4\""); await wait(150); await serve();
tap($("btn-names")); type("name-finish_name", "{floor} FIN"); tap($("btn-save")); await serve("keep_names"); await serve();
assert.deepEqual(last("plan").kwargs.choices.distance, {typed: "4\"", make: true}); assert.ok(shown("typed-box"));
''', "others")

    def test_saving_without_a_change_writes_nothing(self):
        self.run_page(r'''
await open();
tap($("btn-names")); tap($("btn-save"));
nothingWaits("keep_names"); assert.ok(!shown("names-panel"));
''')

    def test_an_answer_that_cant_be_goes_to_its_field(self):
        self.run_page(r'''
await open();
tap($("btn-names"));
type("name-slab_name", "no floor"); type("name-finish_head", "A:B");
tap($("btn-save")); await serve("keep_names");
assert.ok(shown("names-panel"));
assert.equal($("name-slab_name-problem").textContent, "This needs {floor} once, where the name of the floor goes.");
assert.ok(shown("name-slab_name-problem") && shown("name-finish_head-problem"));
assert.equal(field("slab_name").getAttribute("aria-invalid"), "true");
assert.equal(field("slab_name").getAttribute("aria-describedby"), "name-slab_name-problem");
assert.equal(field("finish_name").getAttribute("aria-invalid"), null);
assert.equal(focus(), "name-slab_name");
assert.ok(spoken[spoken.length - 1].includes("This needs {floor} once"));
type("name-slab_name", "{floor} SSL");
assert.equal(field("slab_name").getAttribute("aria-invalid"), null); assert.ok(!shown("name-slab_name-problem"));
''')

    def test_why_it_could_not_be_saved_is_said_by_the_button(self):
        self.run_page(r'''
await open();
tap($("btn-names")); type("name-finish_name", "{floor} FIN"); tap($("btn-save")); await serve("keep_names"); await settle();
await control("hold_record");
tap($("btn-names")); type("name-finish_name", "{floor} F"); tap($("btn-save")); await serve("keep_names");
assert.ok(shown("names-panel") && shown("names-why"));
assert.equal($("names-why").textContent, "jdoe is changing the names for this project. Ask them to synchronize, then try again.");
assert.equal(field("finish_name").value, "{floor} F", "what was typed stays");
''', "held")

    def test_a_save_that_fails_can_be_tried_again(self):
        self.run_page(r'''
await open();
tap($("btn-names")); type("name-finish_name", "{floor} FIN"); tap($("btn-save"));
await answer(waiting("keep_names"), null, "Revit is busy.");
assert.equal($("names-why").textContent, "Revit didn't save it. Revit is busy.");
assert.equal($("btn-save").textContent, "Try again");
tap($("btn-save")); await serve("keep_names");
assert.ok(!shown("names-panel"));
''')

    def test_back_to_the_firms_names(self):
        self.run_page(r'''
await open();
tap($("btn-names")); tap($("btn-back"));
assert.equal(last("keep_names").kwargs.values.finish_name, "{floor} FFL");
await serve("keep_names"); await serve();
assert.equal($("names-words").textContent, "Names are BIMxBert's standard.");
assert.equal((await control("record")).slab_name, "{floor} TOS");
''', "own")

    def test_trouble_with_the_record_is_said_in_the_line(self):
        self.run_page(r'''
await open();
assert.equal($("names-words").textContent, "Names are BIMxBert's standard. This project has names of its own that a newer version of this toolbar has saved. The ones of BIMxBert are used.");
''', setup=[("newer_record",)])

    def test_names_that_cant_be_read_can_be_saved_anew(self):
        self.run_page(r'''
await open();
assert.ok(/can't be read/.test($("names-words").textContent));
tap($("btn-names")); assert.ok(shown("btn-back"));
tap($("btn-save")); await serve("keep_names"); await serve();
assert.equal($("names-words").textContent, "Names are BIMxBert's standard.");
''', setup=[("broken_record",)])


@unittest.skipUnless(NODE, "Node required")
class RestTests(NodeCase):
    def test_what_to_pin_is_said_before(self):
        self.run_page(r'''
await open();
assert.ok(shown("loose")); assert.equal($("loose").textContent, "Level 1 and Level 2 aren't pinned. Pin them in Revit, or they may move when Finish Floor Offset changes.");
''')
        self.run_page(r'''
await open(); type("typed", "4\""); await wait(150); await serve(); assert.ok(shown("loose")); tap($("make")); await serve(); assert.ok(!shown("loose"));
''', "none")

    def test_heads_that_stay_are_one_quiet_note(self):
        self.run_page(r'''
await open();
assert.ok(shown("heads"));
assert.equal($("heads").textContent, "This project has no level head with AFF in its name, so the levels keep the heads that they have.");
assert.ok($("heads").classList.contains("ws-note"));
''', setup=[("no_head", "AFF")])
        self.run_page(r'''
await open(); assert.ok(!shown("heads"));
''')

    def test_plan_views_are_renamed_only_when_asked_to(self):
        self.run_page(r'''
await open();
assert.ok(shown("views-row")); assert.ok(!$("views").checked); assert.ok(!shown("kept"));
assert.equal($("views-label").textContent, "Also rename 2 plan views that are named like these levels");
assert.equal(last("plan").kwargs.choices.views, false);
tap($("views")); assert.equal(waiting("plan").kwargs.choices.views, true);
await serve();
assert.ok(shown("kept")); assert.equal($("kept").children.length, 1);
assert.equal($("kept").children[0].textContent, "The view Level 2 keeps its name, because there is one called Level 2 TOS already.");
assert.equal(note(), "Names the slab levels and adds their finish levels. Two steps in Undo: the levels, then the plan views.");
tap(run()); assert.equal(last("execute").kwargs.choices.views, true);
tap($("views"));
''', setup=[("plan_view", "Level 2 TOS")])

    def test_without_plan_views_there_is_no_checkbox(self):
        self.run_page(r'''
await open();
assert.ok(!shown("views-row")); assert.equal(last("plan").kwargs.choices.views, false);
''', "slab", tool=ADD_SLAB)

    def test_one_view_is_said_as_one(self):
        self.run_page(r'''
await open();
assert.equal($("views-label").textContent, "Also rename 1 plan view that is named like one of these levels");
''', setup=[("only", "Level 1")])

    def test_linked_levels_offer_copy_monitor_instead(self):
        self.run_page(r'''
await open();
assert.ok(shown("linked"));
assert.equal($("linked-words").textContent, "New levels don't follow the linked model. To have them monitored, use Revit's Copy/Monitor instead.");
assert.equal($("btn-monitor").textContent, "Close and start Copy/Monitor");
tap($("btn-monitor")); await serve("copy_monitor");
assert.deepEqual(await control("posted_copy_monitor"), [1, true]);
''')
        self.run_page(r'''
await open();
tap($("btn-monitor")); await serve("copy_monitor");
assert.equal(note(), "Revit can't start Copy/Monitor now. It is on the Collaborate tab."); assert.ok(danger());
''', setup=[("no_copy_monitor",)])
        self.run_page(r'''
await open(); assert.ok(!shown("linked"));
''', "slab", tool=ADD_SLAB)


@unittest.skipUnless(NODE, "Node required")
class ExecuteTests(NodeCase):
    def test_done_without_notes_or_failures_closes_the_window(self):
        self.run_page(r'''
await open();
tap(run());
assert.deepEqual(last("execute").kwargs, {choices: {distance: {parameter: "Finish Floor Offset"}, views: false}});
assert.ok(locked(run()) && locked($("btn-cancel")) && $("main-body").inert);
assert.equal(runLabel(), "Working…"); assert.equal(spoken[spoken.length - 1], "Working.");
tap(run()); tap($("btn-cancel")); press("Escape"); windowEvent(NS + ":close-request", {cancelable: true});
assert.equal(sent("execute").length, 1); assert.equal(sent("close_window").length, 0);
await serve("execute");
assert.equal(sent("close_window").length, 1);
windowEvent("focus"); nothingWaits("plan");
''')

    def test_failures_stay_on_the_page_with_their_reasons_and_one_button(self):
        self.run_page(r'''
await open();
tap(run()); await serve("execute");
assert.equal(sent("close_window").length, 0);
assert.ok(shown("result")); assert.equal($("result-sentence").textContent, "1 level renamed, 3 made.");
assert.ok(shown("result-failed")); assert.deepEqual($("failed").children.map(li => li.textContent), ["Level 2: jdoe is editing it. Run this on Level 2 again when that is done."]);
assert.ok(!shown("result-notes")); assert.ok(!shown("what")); assert.ok(!shown("distance")); assert.ok(!shown("names")); assert.ok(!shown("views-row")); assert.ok(!shown("linked"));
assert.ok(!shown("btn-run")); assert.ok(!shown("note")); assert.equal($("btn-cancel").textContent, "Close"); assert.equal(focus(), "btn-cancel");
assert.ok(spoken[spoken.length - 1].startsWith("1 level renamed, 3 made. 1 floor was not done."));
windowEvent("focus"); nothingWaits("plan");
tap($("btn-cancel")); assert.equal(sent("close_window").length, 1);
''', "held", setup=[("nobody_knows",)])

    def test_a_level_that_somebody_has_is_said_before(self):
        self.run_page(r'''
await open();
assert.equal(rows()[1], "Level 2 → becomes Level 2 TOS | New: Level 2 FFL, at 14' - 4\" | jdoe was editing Level 2 when this copy of the project last heard. If that is still so, this floor is left out.");
assert.equal(runLabel(), "Rename 2 levels, add 4");
''', "held")

    def test_notes_are_shown_when_the_work_is_done(self):
        self.run_page(r'''
await open();
await control("warn", "Levels are close.");
tap(run()); await serve("execute");
assert.ok(shown("result") && shown("result-notes")); assert.ok(!shown("result-failed"));
assert.deepEqual($("notes").children.map(li => li.textContent), ["Revit says: Levels are close."]);
assert.equal(sent("close_window").length, 0);
''')

    def test_when_something_is_other_than_it_was_the_new_plan_is_shown(self):
        self.run_page(r'''
await open();
await control("rename", "Level 2", "Level 9");
tap(run()); await serve("execute");
assert.equal(note(), "Something has changed in Revit. Look at the list, then press again.");
assert.match(rows()[1], /^Level 9 → becomes Level 9 TOS/);
assert.equal(spoken[spoken.length - 1].includes(note()), true);
assert.equal(sent("close_window").length, 0);
tap(run()); await serve("execute");
assert.equal(sent("close_window").length, 1);
''')

    def test_why_nothing_was_changed_is_said_in_the_foot_and_all_stays(self):
        self.run_page(r'''
await open();
const before = rows();
await control("central_is_gone");
tap(run()); await serve("execute");
assert.equal(note(), "The central model doesn't answer, so nobody can tell who is editing what. Try again later."); assert.ok(danger());
assert.deepEqual(rows(), before);
assert.ok(!$("main-body").inert && !locked(run()));
assert.equal(spoken[spoken.length - 1], note());
''', "held")

    def test_an_execute_that_fails_can_be_tried_again(self):
        self.run_page(r'''
await open();
tap(run()); await answer(waiting("execute"), null, "Revit is busy.");
assert.equal(note(), "Revit didn't do it. Revit is busy. Press Try again."); assert.ok(danger());
assert.equal(runLabel(), "Try again"); assert.ok(!locked(run()));
assert.equal(sent("client_error").length, 1);
tap(run()); waiting("execute"); assert.equal(sent("execute").length, 2);
await serve("execute"); assert.equal(sent("close_window").length, 1);
''')

    def test_a_first_read_and_a_plan_that_fail_can_be_tried_again(self):
        self.run_page(r'''
await control("close_project", true);
await flush(); await serve("init_data");
assert.equal(note(), "Revit couldn't show this. The project this window was opened from is closed. Close this window, too. Press Try again.");
assert.equal(runLabel(), "Try again"); assert.ok(!locked(run())); assert.equal(state(), "Project not read");
await control("close_project", false);
tap(run()); await settle();
assert.equal(headline(), "4 floors"); assert.ok(!$("main-body").inert);
await control("close_project", true);
tap($("views")); await serve();
assert.equal(runLabel(), "Try again"); assert.ok(danger());
await control("close_project", false);
tap(run()); await settle();
assert.equal(runLabel(), "Rename 2 levels, add 4"); nothingWaits("execute"); assert.equal(sent("execute").length, 0);
''')

    def test_the_plan_is_asked_for_again_when_the_window_gets_the_focus(self):
        self.run_page(r'''
await open();
await control("rename", "Level 2", "Level 9");
windowEvent("focus"); await serve();
assert.match(rows()[1], /^Level 9 → becomes Level 9 TOS/);
''')

    def test_a_press_while_revit_is_asked_waits_for_the_answer(self):
        self.run_page(r'''
await open();
// The click that gives the window its focus comes after the focus: what is sent must have been seen.
windowEvent("focus");
tap(run()); nothingWaits("execute");
await serve(); await flush();
assert.equal(sent("execute").length, 1, "nothing changed, so it runs");
''')
        self.run_page(r'''
await open();
await control("rename", "Level 2", "Level 9");
windowEvent("focus");
tap(run()); await serve();
assert.equal(sent("execute").length, 0, "what would be done is not what was on the screen");
assert.equal(note(), "Something has changed in Revit. Look at the list, then press again.");
tap(run()); assert.equal(sent("execute").length, 1);
''')

    def test_a_press_right_after_typing_does_not_run_what_has_not_been_shown(self):
        self.run_page(r'''
await open();
type("floor", "Level 5"); type("height", "20'"); await wait(150); await serve();
type("floor", "Level 6");
tap(run()); nothingWaits("execute"); assert.equal(waiting("plan").kwargs.choices.floor, "Level 6", "asked right away");
await serve(); assert.equal(sent("execute").length, 0);
assert.equal($("finish-name").textContent, "Level 6 FFL");
tap(run()); assert.equal(sent("execute").length, 1);
''', "pair", tool=LEVEL_PAIR)


@unittest.skipUnless(NODE, "Node required")
class ClosingTests(NodeCase):
    def test_escape_closes_what_is_open_first(self):
        self.run_page(r'''
await open();
tap($("btn-names"));
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented);
assert.ok(!shown("names-panel")); assert.equal(focus(), "btn-names"); assert.equal(sent("close_window").length, 0);
tap($("btn-change-distance"));
press("Escape"); assert.ok(!shown("distance-choices")); assert.equal(focus(), "btn-change-distance"); assert.equal(sent("close_window").length, 0);
press("Escape"); assert.equal(sent("close_window").length, 1);
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 2);
tap($("btn-cancel")); assert.equal(sent("close_window").length, 3);
''')

    def test_escape_waits_while_the_names_are_saved(self):
        self.run_page(r'''
await open();
tap($("btn-names")); type("name-slab_name", "no floor"); tap($("btn-save"));
press("Escape"); assert.ok(shown("names-panel"), "what comes back belongs to its field");
await serve("keep_names");
assert.ok(shown("name-slab_name-problem")); assert.equal(sent("close_window").length, 0);
''')

    def test_a_window_that_cannot_close_says_so(self):
        self.run_page(r'''
await open();
tap($("btn-cancel")); await answer(waiting("close_window"), null, "Busy");
assert.equal(note(), "This window didn't close. Use the X in its corner."); assert.ok(danger());
''')

    def test_a_page_that_breaks_stops(self):
        self.run_page(r'''
await open();
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.equal(state(), "Stopped"); assert.ok($("main-body").inert); assert.ok(locked(run()));
assert.equal(focus(), "btn-cancel"); assert.match(note(), /^The page stopped working, so nothing is written\./);
assert.ok(sent("client_error").some(m => m.kwargs.message === "boom"));
tap(run()); nothingWaits("execute"); windowEvent("focus"); nothingWaits("plan");
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 1);
''')

    def test_outside_revit_it_says_so(self):
        self.run_page(r'''
assert.match(note(), /^This window needs Revit\./); assert.equal(state(), "Stopped");
''', before="delete window.chrome.webview; window.chrome = {};")


@unittest.skipUnless(NODE, "Node required")
class SpokenTests(NodeCase):
    def test_what_changes_by_itself_is_said_once(self):
        self.run_page(r'''
await open();
assert.deepEqual(spoken, ["Ready. 4 floors. Rename 2 levels, add 4."]);
windowEvent("focus"); await serve(); await wait(600);
assert.equal(spoken.length, 1, "nothing is new");
await control("rename", "Level 2", "Level 9");
windowEvent("focus"); await serve(); await wait(600);
assert.equal(spoken.length, 1, "the button and the headline say the same as before");
''')
        self.run_page(r'''
await open();
assert.deepEqual(spoken, ["Ready. A new floor. Type the name of the floor, such as Level 2."]);
type("floor", "Level 5"); await wait(150); await serve();
await wait(499); assert.equal(spoken.length, 1);
await wait(1);
assert.equal(spoken.length, 2);
assert.equal(spoken[1], "Level 5 FFL, Level 5 TOS. Click where the finish level goes, or type how far it is above Level 2.");
type("floor", "Level 5 "); await wait(150); await serve(); await wait(600);
assert.equal(spoken.length, 2, "not said again");
''', "pair", tool=LEVEL_PAIR)


if __name__ == "__main__":
    unittest.main()
