# SPDX-License-Identifier: MIT
"""Tag Doctor's page: the generated HTML and script over a stand-in document, talking to the web kit's own bridge. The page runs in Node, and what it asks Python is
answered while it runs by the tool's real Python on the stand-in Revit, so a change on either side of the contract shows here. The look is reviewed in a browser."""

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
from unittest import mock

from formwork_engine.adapters.tag_doctor import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from formwork_engine.tokens import Color, contrast_ratio
from tests.support import revit_doctor
from tests.support.tag_doctor import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "tool.js")
NODE = shutil.which("node")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- what somebody does in Revit meanwhile
def _script():
    return sys.modules["doctor_script"]


def slowly(host):
    """One tag at each call."""
    _script().WHILE = -1


def fail(host, method, message="Revit is busy with this project. Finish what you are doing there, then try again."):
    host.failing[method] = message


def mend(host, method):
    host.failing.pop(method, None)


def changed(host):
    host.window.changed = True


def open_view(host, name):
    host.doc.uidoc.active = host.doc.views[name]


def fill_marks(host):
    for door in host.doc.doors:
        door.said = dict(door.said, **{revit_doctor.MARK: door.said[revit_doctor.MARK] or "199"})


def working_problem(host):
    """A door without a mark is tagged in a view that is on no sheet."""
    doc = host.doc
    revit_doctor.IndependentTag(doc, doc.kinds["DoorTags"], doc.views["working"], [revit_doctor.Reference(doc.doors[2])], (20, 2, 0), (revit_doctor.MARK,))


def mute(host):
    """Revit won't say what the tag that is out of date prints."""
    class Mute(revit_doctor.IndependentTag):
        @property
        def TagText(self):
            raise revit_doctor.Refusal("No text.")
    host.doc.old.__class__ = Mute


def remove_tag(host, which):
    del host.doc.elements[host.doc.lost[which].Id.Value]


def borrow(host):
    """Somebody else has the second of the lost tags checked out."""
    host.doc.IsWorkshared, host.doc.borrowed = True, [host.doc.lost[1].Id]
    host.doc.IsDetached = False


def renumber(host):
    """The list moves on, as when something else has had Python judge the tags again."""
    host.window.revision += 1


def another_project(host, yes):
    revit = _script().revit
    if yes:
        host.was = revit.doc
        revit.doc = None
    else:
        revit.doc = host.was


def warn(host):
    writer = _script().writer
    real = writer.one_by_one

    def one_by_one(doc, name, works, warnings):
        warnings.append("Highlighted elements overlap.")
        return real(doc, name, works, warnings)
    writer.one_by_one = one_by_one


def unsure(host):
    writer = _script().writer

    def one_by_one(*arguments):
        raise writer.Unsure("Revit did not confirm that it took everything back.")
    writer.one_by_one = one_by_one


def note_on_reattach(host):
    """Revit puts the tag on nothing again, so another one like it is made."""
    host.doc.never_again = True


def empty_landscape(host):
    """The material in the link of which nobody knows whose it is loses its Mark."""
    paint = host.doc.more["Harbor_Landscape"].paint
    paint.said = dict(paint.said, **{revit_doctor.MARK: ""})


def put_right(host):
    """The tag that is out of date prints right again before anybody refreshes it."""
    host.doc.old.keeps = None


CONTROLS = {function.__name__: function for function in
            (slowly, fail, mend, changed, open_view, fill_marks, working_problem, mute, remove_tag, borrow, renumber, another_project, warn, unsure, note_on_reattach,
             empty_landscape, put_right)}


# ---------------------------------------------------------------- the page in Node, Python beside it
BROWSER = r'''
let narrow = false;
const scrolls = [], copied = [], animations = [];
window.matchMedia = query => ({matches: narrow && query === "(max-width: 760px)", addEventListener() {}});
window.scrollBy = (x, y) => scrolls.push(y);
El.prototype.getAnimations = function () { return []; };
El.prototype.animate = function (frames) { animations.push({element: this, frames}); return {cancel() {}}; };
document.getAnimations = () => [];
document.dispatchEvent = event => { document.on.filter(l => l.name === event.type).forEach(l => l.fn(event)); return true; };
Date.now = () => now;
navigator.clipboard = {writeText: words => { copied.push(words); return Promise.resolve(); }};
'''

HELPERS = r'''
const $ = id => document.getElementById(id);
const flush = async () => { for (let i = 0; i < 4; i++) await new Promise(resolve => setImmediate(resolve)); };
const sent = method => posted.filter(m => m.method === method);
const last = method => { const all = sent(method); assert.ok(all.length, "no " + method); return all[all.length - 1]; };
const unanswered = method => sent(method).filter(m => !m.answered);
const waiting = method => { const found = unanswered(method)[0]; assert.ok(found, "nothing waits on " + method); return found; };
const nothingWaits = method => assert.ok(!unanswered(method).length, method + " was sent");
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
async function wait(ms) { tick(ms); await flush(); }
// Answers the oldest message that waits with what Python really says.
async function serve(method) {
  const message = waiting(method), reply = await python(message);
  await answer(message, reply.result, reply.ok ? null : reply.error);
  return reply;
}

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
  dispatch(el, "click");
  if (box || !was) dispatch(el, "change");
}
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

const primary = () => $("btn-look"), label = () => $("look-label").textContent, note = () => $("action-note").textContent;
const state = () => $("tool-state").textContent;
const locked = el => el.getAttribute("aria-disabled") === "true";
const problem = () => $("foot").classList.contains("problem");
const shown = id => !$(id).hidden;
const words = id => $(id).hidden ? "" : $(id).textContent;

const scopes = () => $("scopes").querySelectorAll("label");
const scope = id => $("scopes").querySelectorAll("input").find(i => i.value === id);
const listed = () => $("show-list").querySelectorAll("label").map(l => l.textContent);
const show_ = id => $("show-list").querySelectorAll("input").find(i => i.value === id);
const cards = () => $("cards").querySelectorAll(".td-card");
const titles = () => cards().map(c => (c.querySelector(".td-card__title") || c.querySelector(".td-card__name")).textContent);
const card = title => { const found = cards().find(c => c.textContent.includes(title)); assert.ok(found, "no card " + title + " in " + titles()); return found; };
const act = c => c.querySelector(".td-act");
const hint = c => c.querySelector(".td-card__hint").textContent;
const fold = c => c.querySelector(".td-fold");
const tags = c => c.querySelectorAll(".td-tag");
const says = t => [t.querySelector(".td-tag__where").textContent, t.querySelector(".td-tag__says").textContent,
  t.querySelector(".td-tag__what") ? t.querySelector(".td-tag__what").textContent : ""];
// Opens a list, and waits until its button takes a press.
const openList = async title => { tap(fold(card(title))); await wait(500); };
const go = (t, at) => t.querySelectorAll(".td-tag__go button")[at || 0];
const box = t => t.querySelector("input");
const reportLines = () => $("result-list").querySelectorAll("li").map(li => li.textContent);
const reportHeads = () => $("result-list").children.filter(c => c.tagName === "h3").map(h => h.textContent);
const reportText = () => $("result-list").textContent;

// Motion off, so that nothing is on its way while the test looks.
const open = async () => { window.ToolMotion.toggle(); await flush(); await serve("init_data"); };
const served = async method => { while (unanswered(method).length) await serve(method); };
async function look() {
  tap(primary());
  await serve("start");
  await served("go_on");
  await serve("results");
}
const DEMO_WRONG = "At least 10 tags will print wrong";
async function readSheets() {
  tap($("btn-read"));
  await serve("read_start");
  for (;;) {
    const reply = await serve("open_next");
    if (reply.result.finished) break;
    await wait(300);
    const blank = await serve("read_open");
    if (blank.result.blank > 0) { await wait(1500); await serve("read_open"); }
  }
  await serve("read_stop");
  await serve("results");
}
const LOST = "What they were on is gone.", NEAR = "stands beside each", EMPTY = "has no Mark (Doors)", STALE = "usually shows are filled in",
  ROOM = "Room 104 has no Name.", TYPED = "say PT-1", COVERED = "say MT-29";
'''


class NodeCase(unittest.TestCase):
    def run_page(self, body, query="", name="bimxbert", before="", hosted=True):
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
            "(async () => {", body, "})().then(() => process.exit(0), error => { console.error(error); process.exit(1); });",
        ))
        with mock.patch("tests.support.tag_doctor.time.sleep"):
            host = PreviewHost(profile(name), query)
            host.failing = {}
            try:
                with tempfile.TemporaryDirectory(prefix="td-page-") as folder:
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
                                    CONTROLS[sent["control"]](host, *sent["args"])
                                    reply = {"ok": True}
                                elif sent.get("method") in host.failing:
                                    reply = {"id": sent["id"], "ok": False, "error": host.failing[sent["method"]]}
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
                    self.assertNotRegex(content, r"(?i)rgdt|rockwell|\brg-")
                    self.assertNotRegex(content, r"\{\{")
                    self.assertNotIn("—", content)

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
                     "/bridge.js", "/tool-ui.js", "/motion.js", "/workspace.css"):
            self.assertIn(part, page)
        self.assertEqual(len(re.findall(r'<span class="ws-step__index" aria-hidden="true">', page)), 2)
        for selector in re.findall(r"^\.([\w-]+)", rendered()["tool.css"], flags=re.M):
            self.assertRegex(selector, r"^(td|ws)(-|$)")
        self.assertNotRegex(page + rendered()["tool.js"], r"<table|class=\"[^\"]*(chip|drawer)")

    def test_nothing_is_built_from_markup_or_asked_with_a_native_box(self):
        script = rendered()["tool.js"]
        self.assertNotRegex(script, r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\b(confirm|alert|prompt)\(")
        self.assertNotRegex(script, r"\b(const|let)\s|=>")
        self.assertTrue(script.startswith('"use strict";'))

    def test_what_the_user_reads_has_straight_apostrophes(self):
        for file, content in rendered().items():
            with self.subTest(file=file):
                self.assertNotRegex(content, "[‘’]")

    def test_the_page_knows_the_sentences_that_python_says(self):
        """It says some of them in another way over many tags."""
        python = "".join(render_template(TOOL, file, template_values(profile("bimxbert"), TOOL)) for file in ("rules.py", "writer.py"))
        page = rendered()["tool.js"]
        said = re.findall(r'^    "([^"]+)":', re.search(r"var OVER_MANY = \{(.*?)\n  \};", page, re.S).group(1), re.M)
        said += re.findall(r'var UNSURE = "([^"]+)"', page)
        self.assertEqual(len(said), 13)
        for sentence in said:
            self.assertIn('"' + sentence + '"', python)
        for start in ("Revit doesn't move it (", "Something else would go with it (", "It isn't refreshed, because Revit doesn't say where all of it is ("):
            self.assertIn("replace(/^" + start.replace("(", "\\("), page)
            self.assertIn(start, python)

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

    def test_edges_show_and_text_reads_in_both_profiles(self):
        for name in PROFILES:
            tokens = profile(name).tokens
            card, ink, quiet = tokens.color("color.surface.card"), tokens.color("color.text.primary"), tokens.color("color.text.secondary")
            sunken = tokens.color("color.surface.sunken")
            with self.subTest(profile=name):
                self.assertGreaterEqual(contrast_ratio(ink, card), 4.5)
                self.assertGreaterEqual(contrast_ratio(quiet, card), 4.5)
                self.assertGreaterEqual(contrast_ratio(tokens.color("color.accent.default"), sunken), 3, "the bar's fill on its track")
                # What an unavailable button says.
                self.assertGreaterEqual(contrast_ratio(mix(quiet, ink, .75), sunken), 4.5)
                # The rail's quiet text.
                self.assertGreaterEqual(contrast_ratio(mix(quiet, ink, .8), sunken), 4.5)

    def test_a_low_narrow_window_keeps_a_slim_foot_and_nothing_scrolls_inside_the_page(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            narrow = css[css.index("@media (max-width: 760px) {"):]
            with self.subTest(profile=name):
                self.assertRegex(narrow, r"\.td-sheet \{ flex: none; min-height: 0; overflow: visible; \}")
                self.assertNotRegex(narrow, r"max-height: \d+(px|vh)[^}]*overflow: auto")
                slim = css[css.index("@media (max-width: 760px) and (max-height: 560px)"):]
                self.assertRegex(slim, r"\.ws-actions \{ display: contents; \}")
                self.assertRegex(slim, r"\.td-buttons \{ position: sticky; bottom: 0;")
                self.assertRegex(slim, r"\.td-short \{ display: block;")

    @unittest.skipUnless(NODE, "Node required")
    def test_the_script_parses_for_both_profiles(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                result = subprocess.run([NODE, "--check", "-"], input=rendered(name)["tool.js"], capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(NODE, "Node required")
class FirstScreenTests(NodeCase):
    def test_where_to_look_and_nothing_else_to_choose(self):
        self.run_page(r'''
assert.ok($("main-body").inert); assert.ok(locked(primary())); assert.equal(note(), "Reading the project…"); assert.equal(state(), "Reading the project…");
await open();
assert.ok(!$("main-body").inert);
assert.deepEqual(scopes().map(s => s.textContent), ["Views on sheets", "This viewLevel 1 - Finishes", "The whole project"]);
assert.ok(scope("sheets").checked);
assert.ok(shown("about-first")); assert.match($("about-first").textContent, /^Tag Doctor goes through the tags/);
for (const id of ["step-show", "progress", "headline-block", "reading-box", "list-tools", "cards", "result", "preview-problem", "btn-goto"]) assert.ok(!shown(id), id);
assert.equal(label(), "Look for tags"); assert.ok(!locked(primary())); assert.ok(!locked($("btn-close")));
assert.equal(note(), "Looks at the tags in the views on sheets. Nothing in the project changes.");
assert.equal(state(), "Not looked at yet");
assert.equal($("short-note").textContent, "Looks at the tags in the views on sheets.");
assert.equal(spoken.filter(w => w.startsWith("Ready.")).length, 1);
nothingWaits("start");
''')

    def test_the_note_says_where_the_button_will_look(self):
        self.run_page(r'''
await open();
tap(scope("active"));
assert.equal(note(), "Looks at the tags in this view, Level 1 - Finishes. Nothing in the project changes.");
tap(scope("all"));
assert.equal(note(), "Looks at the tags in the whole project. Nothing in the project changes.");
assert.equal(spoken[spoken.length - 1], note());
nothingWaits("start");
tap(primary());
assert.equal(last("start").kwargs.scope, "all");
''')

    def test_a_project_that_cannot_be_read_can_be_tried_again(self):
        self.run_page(r'''
await control("fail", "init_data", "Another project is active in Revit. Go back to Harbor Library to go on.");
await serve("init_data");
assert.equal(label(), "Try again"); assert.ok(!locked(primary())); assert.ok(problem());
assert.equal(note(), "Another project is active in Revit. Go back to Harbor Library to go on. Press Try again.");
assert.equal(words("preview-problem"), "The project can't be read. Another project is active in Revit. Go back to Harbor Library to go on.");
assert.equal(state(), "Project not read");
await control("mend", "init_data");
tap(primary());
await serve("init_data");
assert.equal(label(), "Look for tags"); assert.ok(!problem()); assert.ok(!shown("preview-problem"));
''')

    def test_outside_revit_only_close_is_left(self):
        self.run_page(r'''
assert.equal(note(), "This window needs Revit. Run Tag Doctor from its button.");
assert.ok($("main-body").inert); assert.ok(locked(primary())); assert.ok(!locked($("btn-close")));
assert.equal(document.activeElement, $("btn-close"));
''', hosted=False)


@unittest.skipUnless(NODE, "Node required")
class LookTests(NodeCase):
    def test_the_page_drives_the_loop_and_says_how_far_it_is(self):
        self.run_page(r'''
await open();
await control("slowly");
tap(primary());
assert.equal(words("progress-words"), "Looking for tags…"); assert.ok(!shown("about-first"));
assert.ok($("control-rail").inert); assert.ok(locked(primary())); assert.ok(!locked($("btn-close")));
assert.equal(state(), "Looking at tags…"); assert.equal(note(), "Revit is looking at the tags. Nothing in the project changes.");
tap(primary()); assert.equal(sent("start").length, 1, "one loop at a time");
await serve("start");
assert.equal(words("progress-words"), "0 of 21 tags");
await serve("go_on");
assert.equal(words("progress-words"), "1 of 21 tags");
assert.equal($("progress-bar").getAttribute("aria-valuenow"), "5"); assert.equal($("progress-fill").style.width, "5%");
assert.equal(unanswered("go_on").length, 1, "again and again");
await served("go_on");
await serve("results");
assert.ok(!shown("progress")); assert.ok(!$("control-rail").inert);
assert.equal(words("headline"), DEMO_WRONG); assert.equal($("headline-quiet").textContent, "21 tags looked at in the views on sheets");
assert.equal(label(), "Look again"); assert.equal(state(), "Nothing changed yet");
assert.equal(spoken.filter(w => w.startsWith("At least 10 tags will print wrong. 21 tags looked at in the views on sheets.")).length, 1);
assert.match(spoken[spoken.length - 1], /5 material tags can't be checked/);
assert.ok(!spoken.some(w => /1 of 21/.test(w)), "not every step is said");
''')

    def test_stop_forgets_what_was_seen_and_a_late_answer_changes_nothing(self):
        self.run_page(r'''
await open();
await control("slowly");
await look();
tap(primary()); await serve("start"); await serve("go_on");
const late = waiting("go_on"), reply = await python(late);
tap($("btn-stop"));
assert.ok(!shown("progress")); assert.ok(!shown("headline-block")); assert.ok(shown("about-first"));
assert.equal(label(), "Look for tags"); assert.ok(!locked(primary()));
assert.equal(spoken[spoken.length - 1], "Stopped. No tags are listed.");
assert.equal(document.activeElement, $("btn-look"));
await answer(late, reply.result);
assert.ok(!shown("progress")); nothingWaits("go_on"); nothingWaits("results");
''')

    def test_escape_stops_the_loop(self):
        self.run_page(r'''
await open();
await control("slowly");
tap(primary()); await serve("start");
escape();
assert.ok(!shown("progress")); assert.ok(shown("about-first")); nothingWaits("close_window");
''')

    def test_close_works_while_it_looks_and_nothing_more_is_asked(self):
        self.run_page(r'''
await open();
await control("slowly");
tap(primary()); await serve("start");
const late = waiting("go_on");
tap($("btn-close"));
assert.equal(sent("close_window").length, 1);
await answer(late, {done: 1, of: 21, finished: false});
assert.equal(sent("go_on").length, 1);
''')

    def test_a_failed_look_can_be_tried_again(self):
        for method in ("start", "go_on", "results"):
            with self.subTest(method=method):
                self.run_page(r'''
await open();
await control("fail", METHOD);
tap(primary());
for (const each of ["start", "go_on", "results"]) { if (!unanswered(each).length) break; await serve(each); }
assert.ok(!shown("progress")); assert.equal(label(), "Try again"); assert.ok(problem()); assert.ok(!locked(primary()));
assert.equal(words("preview-problem"), "The tags could not be looked at. Revit is busy with this project. Finish what you are doing there, then try again.");
assert.equal(note(), "Revit is busy with this project. Finish what you are doing there, then try again.");
assert.equal(state(), "Not looked at");
await control("mend", METHOD);
await look();
assert.equal(words("headline"), DEMO_WRONG); assert.ok(!shown("preview-problem")); assert.ok(!problem());
'''.replace("METHOD", json.dumps(method)))

    def test_no_tags_none_wrong_and_no_view_with_any(self):
        for query, headline, quiet in (("fine", "No tag will print wrong", "2 tags looked at in the views on sheets"), ("none", "No tags to look at", "There are none in the views on sheets.")):
            with self.subTest(query=query):
                self.run_page(r'''
await open();
await look();
assert.equal(words("headline"), HEADLINE); assert.equal($("headline-quiet").textContent, QUIET);
assert.ok(!shown("step-show")); assert.ok(!shown("cards")); assert.ok(!shown("list-tools")); assert.ok(!shown("reading-box"));
assert.equal(label(), "Look again"); assert.ok(!locked(primary()));
'''.replace("HEADLINE", json.dumps(headline)).replace("QUIET", json.dumps(quiet)), query)

    def test_a_view_without_tags(self):
        self.run_page(r'''
await open();
await control("open_view", "legend");
tap(scope("active"));
await look();
assert.equal(words("headline"), "No tags to look at"); assert.match($("headline-quiet").textContent, /^There are none in this view, /);
''')

    def test_a_thousand_tags_are_counted_with_commas(self):
        self.run_page(r'''
await open();
await look();
assert.equal($("headline-quiet").textContent, "1,261 tags looked at in the views on sheets");
assert.match(words("headline"), /^At least \d{3} tags will print wrong$/);
''', "many")


@unittest.skipUnless(NODE, "Node required")
class ShowTests(NodeCase):
    def test_findings_with_tags_wrong_ones_first_then_worth_a_look(self):
        self.run_page(r'''
await open();
await look();
assert.ok(shown("step-show"));
assert.deepEqual(listed(), ["Everything", "Lost what they were on3", "Print “?” or nothing3", "Part of the tag prints “?”1", "Room or area problem3",
  "Typed where a tag belongs2", "Not shown in their view2"]);
const heading = $("show-list").querySelector("p");
assert.equal(heading.textContent, "Worth a look");
assert.equal($("show-list").children.indexOf(heading), 5, "after those that print wrong");
assert.ok(show_("all").checked); assert.ok($("group-problem").checked);
assert.equal(cards().length, 12);
tap(show_("place"));
assert.deepEqual(titles(), ["Room 102 Office isn't placed.", "Room 103 Closet isn't enclosed.", "They are outside their room."]);
assert.equal(words("headline"), DEMO_WRONG, "the headline is of all of them");
assert.equal(spoken[spoken.length - 1], "3 problems shown.");
tap(show_("all")); assert.equal(cards().length, 12);
''')

    def test_the_finding_that_was_chosen_can_be_gone_after_the_next_look(self):
        self.run_page(r'''
await open();
await look();
tap(show_("lost"));
await control("fill_marks");
await look();
assert.ok(show_("all").checked);
''')

    def test_by_sheet_each_sheet_has_its_tags_and_one_sentence_for_those_alike(self):
        self.run_page(r'''
await control("working_problem");
await open();
tap(scope("all"));
await look();
tap($("group-sheet"));
assert.deepEqual(titles(), ["A-101 Level 1", "A-102 Level 2", "A-601 Lobby Elevations", "Not on a sheet"]);
assert.equal(spoken[spoken.length - 1], "4 sheets shown.");
const first = cards()[0];
assert.deepEqual(first.querySelectorAll(".td-group__title").map(t => t.textContent).filter(t => /no Mark \(Doors\)/.test(t)).length, 1, "said once for both doors");
assert.ok(!$("cards").querySelector(".td-act"), "no buttons that change anything");
assert.ok(!$("cards").querySelector("input"));
assert.ok(shown("sheet-hint"));
assert.match($("sheet-hint").textContent, /under “By problem”\.$/);
assert.equal(first.querySelector(".td-card__count").textContent, "10 tags, 1 note");
assert.equal(tags(cards()[3]).length, 1);
assert.equal(tags(cards()[3])[0].querySelectorAll("button").length, 1, "not on a sheet: only Go to");
assert.equal(says(tags(cards()[3])[0])[0], "Level 1 - Working");
tap($("group-problem"));
assert.ok(!shown("sheet-hint")); assert.ok(fold(card(LOST)));
''')

    def test_one_heading_for_each_finding_and_a_fix_that_all_share_stands_once(self):
        self.run_page(r'''
await open();
await look();
const groups = $("cards").querySelectorAll(".td-finding");
const heads = groups.map(g => g.querySelector(".td-finding__name").textContent);
assert.deepEqual(heads, ["Lost what they were on", "Print “?” or nothing", "Part of the tag prints “?”", "Room or area problem", "Typed where a tag belongs",
  "Not shown in their view"]);
assert.equal(groups.reduce((sum, g) => sum + g.querySelectorAll(".td-card").length, 0), 12);
assert.ok(!$("cards").querySelector(".td-card__finding"), "the name is not said again on each card");
assert.ok(!/For the next/.test($("cards").textContent));
const shared = $("cards").querySelectorAll(".td-finding__fix").map(s => s.textContent);
assert.equal(shared.length, 2, shared);
assert.match(shared[0], /^Tag the material instead\./);
assert.match(shared[1], /^Delete it in Revit if nobody needs it/);
assert.ok(!card(TYPED).querySelector(".td-card__fix")); assert.ok(!card("Hide in View").querySelector(".td-card__fix"));
assert.equal(card(EMPTY).querySelector(".td-card__fix").textContent, "Fill in the Mark of each. If the tag doesn't show that, refresh it.");
for (const c of cards()) assert.equal((c.textContent.match(/\d+ (tag|note)/g) || []).length, 1, "the number once: " + c.textContent);
''')


LINK_HELPERS = r'''
const links = () => $("links").querySelectorAll("li");
const linkOf = name => { const found = links().find(li => li.querySelector(".td-links__name").textContent === name); assert.ok(found, "no link " + name); return found; };
const side = (name, whose) => linkOf(name).querySelectorAll("input").find(i => i.value === whose);
const isSaid = name => linkOf(name).querySelectorAll("input").filter(i => i.checked).map(i => i.value).join();
const why = name => linkOf(name).querySelector(".td-links__why").textContent;
const AOR = "Harbor_AOR_0101880", FFE = "Harbor_FFE", LAND = "Harbor_Landscape", ROOMS = "Harbor_Guest Rooms_24102_R2026";
'''


@unittest.skipUnless(NODE, "Node required")
class LinkTests(NodeCase):
    """Whose model each link is."""

    def links_page(self, body, query="links", **more):
        self.run_page(LINK_HELPERS + body, query, **more)

    def test_each_link_has_a_guess_and_the_reason_or_a_question(self):
        self.links_page(r'''
await open();
assert.ok(!shown("step-links"));
await look();
assert.ok(shown("step-links")); assert.equal($("index-links").textContent, "03");
assert.deepEqual(links().map(li => li.querySelector(".td-links__name").textContent), ["ARCH", LAND, AOR, FFE, ROOMS]);
assert.deepEqual(["ARCH", LAND, AOR, FFE, ROOMS].map(isSaid), ["", "", "theirs", "ours", "ours"]);
assert.equal(why("ARCH"), "Nothing to go by. Whose is it?");
assert.equal(why(LAND), "Same Organization Name as this project: Quill & Moor. But its worksets aren't named like this project's: Grading, Paving. Whose is it?");
assert.equal(why(AOR), "Its Organization Name is Ellis Vance Architects, and this project's is Quill & Moor.");
assert.equal(words("links-words"), "Tag Doctor can't tell if 2 of these links are your firm's. Say it once: it is remembered for this project on this computer.");
// On ARCH is only a door whose tag is fine, so nothing depends on whose it is.
assert.equal(words("links-ask"), "Tag Doctor can't tell if Harbor_Landscape is your firm's. What it says of the tags there depends on that."); assert.ok(shown("headline-links"));
assert.ok(spoken[spoken.length - 1].endsWith(words("links-ask")));
assert.equal($("btn-links").getAttribute("aria-describedby"), "links-ask");
const group = linkOf(AOR).querySelector(".ws-segment");
assert.equal(group.getAttribute("role"), "radiogroup");
assert.equal($(group.getAttribute("aria-labelledby")).textContent, AOR);
assert.equal($(group.getAttribute("aria-describedby")).textContent, why(AOR));
assert.deepEqual(linkOf(AOR).querySelectorAll("label").map(l => l.textContent), ["Your firm's", "Another firm's"]);
assert.equal(new Set(links().map(li => li.querySelector("input").name)).size, 5);
assert.ok(!$("step-show").classList.contains("td-last")); assert.ok(!$("step-where").classList.contains("td-last"));
''')

    def test_an_answer_makes_a_new_list_and_the_focus_stays(self):
        self.links_page(r'''
await open(); await look(); await readSheets();
assert.ok(listed().includes("On another firm's model1"));
tap(side(LAND, "theirs"));
assert.deepEqual(last("set_owner").kwargs, {name: LAND, whose: "theirs"});
await serve("set_owner");
nothingWaits("results");
assert.equal(isSaid(LAND), "theirs"); assert.ok(why(LAND).startsWith("You said so. Same Organization Name as"));
assert.deepEqual(links().map(li => li.querySelector(".td-links__name").textContent), ["ARCH", LAND, AOR, FFE, ROOMS], "nothing changes its place");
assert.equal(document.activeElement, side(LAND, "theirs"));
assert.ok(listed().includes("On another firm's model2"));
assert.ok(titles().includes("They show materials of Harbor_Landscape, another firm's model."));
assert.ok(!shown("headline-links"));
assert.equal(words("links-words"), "Tag Doctor can't tell if one of these links is your firm's. Say it once: it is remembered for this project on this computer.");
assert.match(spoken[spoken.length - 1], /^Harbor_Landscape is another firm's\. 15 tags will print wrong\./);
tap(side("ARCH", "ours")); await serve("set_owner");
assert.equal(words("links-words"), "Tag Doctor compares each link with this project. If it is wrong about one, say so here.");
assert.match(spoken[spoken.length - 1], /^ARCH is your firm's\./);
tap(show_("foreign"));
assert.equal(titles().length, 2);
tap(side(LAND, "ours")); await serve("set_owner");
assert.deepEqual(titles(), ["They show materials of Harbor_AOR_0101880, another firm's model."]);
assert.ok(show_("foreign").checked);
tap(side(AOR, "ours")); await serve("set_owner");
assert.ok(show_("all").checked); assert.ok(!show_("foreign"));
assert.ok(card("Paint - Harbor_AOR_0101880 has no Description").textContent.includes("In Harbor_AOR_0101880, your firm's model, fill in the Description."));
assert.equal(why(AOR), "You said so. The guess was another firm's: its Organization Name is Ellis Vance Architects, and this project's is Quill & Moor.");
assert.deepEqual(reported(), []);
''')

    def test_the_question_leads_to_the_switch(self):
        self.links_page(r'''
await open(); await look();
tap($("btn-links"));
assert.equal(document.activeElement, side(LAND, "ours")); assert.ok(side(LAND, "ours").classList.contains("ws-reveal"));
assert.equal(isSaid(LAND), "");
nothingWaits("set_owner");
''')

    def test_a_card_that_names_a_link_leads_there(self):
        """A guess can be wrong, and that is where somebody sees it."""
        self.links_page(r'''
await open(); await control("empty_landscape"); await look(); await readSheets();
const leads = title => card(title).querySelectorAll(".td-link").find(b => /Say whose it is$/.test(b.textContent));
assert.equal(leads("Paint - Harbor_FFE has no").textContent, "Not so? Say whose it is");
assert.equal(leads("They show materials of Harbor_AOR_0101880").textContent, "Not so? Say whose it is");
assert.ok(!leads("Drink Rail Face has no Description"), "that is here");
tap(leads("Paint - Harbor_FFE has no"));
assert.equal(document.activeElement, side(FFE, "ours"));
tap(leads("They show materials of Harbor_AOR_0101880"));
assert.equal(document.activeElement, side(AOR, "theirs"), "the side that it is on");
assert.equal(leads("Paint - Harbor_Landscape has no").textContent, "Say whose it is");
assert.ok(card("Paint - Harbor_Landscape has no").textContent.includes("In Harbor_Landscape, fill in the Mark."));
tap(fold(card("Paint - Harbor_Landscape has no")));
tap(leads("Paint - Harbor_Landscape has no"));
assert.equal(document.activeElement, side(LAND, "ours"));
tap(side(LAND, "theirs")); await serve("set_owner");
const same = card("Paint - Harbor_Landscape has no");
assert.equal(tags(same).length, 1, "its list is still open");
assert.ok(same.textContent.includes("That is in Harbor_Landscape, another firm's model: ask them to fill in the Mark. Or tag the finish on your own model instead."));
''')

    def test_the_keys_for_up_and_down_answer_nothing(self):
        self.links_page(r'''
await open(); await look();
const switches = linkOf(LAND).querySelector(".ws-segment");
const press = key => { const event = {type: "keydown", key, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }}; switches.on.filter(l => l.name === "keydown").forEach(l => l.fn(event)); return event.defaultPrevented; };
assert.deepEqual(["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", " ", "Tab"].map(press), [true, true, false, false, false, false]);
''')

    def test_of_many_links_only_the_questions_are_there_at_first(self):
        self.links_page(r'''
await open();
const each = (number, more) => Object.assign({name: "Link " + number, whose: "ours", why: "Same.", asked: false, matters: true}, more);
const many = [each(1, {whose: "", asked: true}), each(2, {whose: "theirs", asked: true})].concat([3, 4, 5, 6, 7, 8].map(n => each(n)));
const cause = {id: "c", finding: "nothing", title: "It has no Mark.", fix: "In Link 7, fill in the Mark.", action: "", link: "Link 7", views: 1, time: "", rows: [
  {id: "t", tag: "Tag", prints: "?", on: "Wall", owner: "1", view: "Lobby", sheet: "", sheet_name: "", what: ""}]};
const list = links => ({revision: 1, changed: false, checked: 1, wrong: 1, fine: 0, reading: null, counts: {nothing: 1}, causes: [cause], links});
const lookFor = async links => { tap(primary()); await serve("start"); await served("go_on"); await answer(waiting("results"), list(links)); };
await lookFor(many);
assert.equal(links().length, 2); assert.equal($("btn-more-links").textContent, "Show 6 more");
tap($("btn-more-links"));
assert.equal(links().length, 8); assert.ok(!shown("btn-more-links"));
assert.equal(document.activeElement, links()[2].querySelector("input"));
await lookFor(many);
assert.equal(links().length, 2, "a new look, a new list");
tap(card("It has no Mark.").querySelectorAll(".td-link").find(b => /whose/.test(b.textContent)));
assert.equal(links().length, 8); assert.equal(document.activeElement, side("Link 7", "ours"));
await lookFor(many.slice(2).concat(each(9, {whose: ""})));
assert.deepEqual(links().map(li => li.querySelector(".td-links__name").textContent), ["Link 9"], "another answer has made it a question");
await lookFor(many.slice(2).concat(each(9)));
assert.equal(links().length, 0); assert.equal($("btn-more-links").textContent, "Show 7 links");
await lookFor(many.slice(0, 6));
assert.equal(links().length, 6); assert.ok(!shown("btn-more-links"));
''')

    def test_what_is_pressed_stays_under_the_pointer(self):
        self.links_page(r'''
await open(); await look();
const at = [];
El.prototype.getBoundingClientRect = function () { return {top: at.length > 1 ? at.shift() : at[0], bottom: 0, left: 0, right: 0, width: 0, height: 0}; };
tap(side(LAND, "theirs"));
$("rail-scroll").scrollTop = 200;
const real = document.activeElement.getBoundingClientRect;
let calls = 0;
El.prototype.getBoundingClientRect = function () { return {top: this === document.activeElement && $("links").contains(this) ? (calls++ ? 258 : 300) : 0, bottom: 0, left: 0, right: 0, width: 0, height: 0}; };
await serve("set_owner");
assert.equal($("rail-scroll").scrollTop, 158);
''')

    def test_an_answer_that_fails_leaves_the_switch_as_it_was(self):
        self.links_page(r'''
await open(); await look();
await control("fail", "set_owner");
tap(side(AOR, "ours")); await serve("set_owner");
assert.equal(isSaid(AOR), "theirs");
assert.ok(problem()); assert.equal(note(), "Revit is busy with this project. Finish what you are doing there, then try again.");
assert.equal(spoken[spoken.length - 1].trim(), note());
await control("mend", "set_owner");
tap(side(AOR, "ours")); await serve("set_owner");
assert.equal(isSaid(AOR), "ours"); assert.ok(!problem());
''')

    def test_while_revit_works_nobody_is_asked(self):
        self.links_page(r'''
await open(); await look();
tap($("btn-read")); await serve("read_start");
assert.ok($("step-links").inert); assert.ok(!shown("headline-links"));
tap(side(AOR, "ours"));
nothingWaits("set_owner");
''')

    def test_a_late_answer_changes_nothing(self):
        self.links_page(r'''
await open(); await look();
tap(side(AOR, "ours"));
tap(primary());
await serve("set_owner");
assert.equal(label(), "Look for tags"); assert.ok(!shown("step-links"));
await serve("start"); await served("go_on"); await serve("results");
assert.equal(isSaid(AOR), "ours"); assert.ok(why(AOR).startsWith("You said so. The guess was another firm's: "));
''')

    def test_no_links_and_nothing_wrong(self):
        self.links_page(r'''
await open();
tap(scope("active")); await look();
assert.ok(!shown("step-links")); assert.ok(!shown("headline-links")); assert.ok($("step-show").classList.contains("td-last"));
''')
        self.links_page(r'''
await open();
const list = links => ({revision: 1, changed: false, checked: 2, wrong: 0, fine: 2, reading: null, counts: {}, causes: [], links, keeps: true});
tap(primary()); await serve("start"); await served("go_on");
await answer(waiting("results"), list([{name: "ARCH", whose: "", why: "Nothing to go by.", asked: true, matters: true}]));
assert.ok(!shown("step-show")); assert.ok(shown("step-links")); assert.equal($("index-links").textContent, "02");
assert.equal(words("links-words"), "Tag Doctor can't tell if this link is your firm's. Say it once: it is remembered for this project on this computer.");
assert.ok(!$("step-where").classList.contains("td-last"));
tap(primary()); await serve("start"); await served("go_on");
await answer(waiting("results"), Object.assign(list([{name: "ARCH", whose: "", why: "Nothing to go by.", asked: true, matters: true}]), {keeps: false}));
assert.equal(words("links-words"), "Tag Doctor can't tell if this link is your firm's. Say it once: it is remembered until you close this window.");
tap(primary()); await serve("start"); await served("go_on");
await answer(waiting("results"), list([]));
assert.ok(!shown("step-links")); assert.ok($("step-where").classList.contains("td-last"));
''')

    def test_a_refreshed_tag_on_another_firms_model_prints_right(self):
        """It is still in the list, which is no reason to say that the refresh didn't help, or to say nothing."""
        self.links_page(r'''
await open();
const cause = (finding, action) => ({id: finding, finding, title: finding, fix: "", action, views: 1, time: "", rows: [
  {id: "t", tag: "Material Tag", prints: finding === "foreign" ? "PL-3" : "?", on: "Wall", owner: "1", view: "Lobby", sheet: "", sheet_name: "", what: ""}]});
const list = (revision, finding, action) => ({revision, changed: false, checked: 1, wrong: action ? 1 : 0, fine: 0, reading: null, links: [], counts: {[finding]: 1}, causes: [cause(finding, action)]});
tap(primary()); await serve("start"); await served("go_on");
await answer(waiting("results"), list(1, "nothing", "refresh"));
tap(act(cards()[0]));
await answer(waiting("act"), {status: "success", summary: "Refreshed 1 tag", rows: [], warnings: [], unread: 0});
await answer(waiting("results"), list(2, "foreign", ""));
assert.equal($("result-title").textContent, "Refreshed 1 tag. It prints right now.");
''')


@unittest.skipUnless(NODE, "Node required")
class CauseTests(NodeCase):
    def test_a_cause_is_closed_at_first_and_opens(self):
        self.run_page(r'''
await open();
await look();
const c = card(LOST);
assert.equal(c.querySelector(".td-card__title").textContent, "What they were on is gone.");
assert.equal(c.querySelector(".td-card__can").textContent, "Show the tags to delete them.");
assert.equal(fold(c).textContent, "Show 2 tags"); assert.equal(fold(c).getAttribute("aria-expanded"), "false");
assert.equal(tags(c).length, 0);
assert.ok(!act(card(ROOM)), "no button where there is nothing to press");
tap(fold(c));
assert.equal(fold(card(LOST)).textContent, "Hide 2 tags"); assert.equal(fold(card(LOST)).getAttribute("aria-expanded"), "true");
assert.equal(tags(card(LOST)).length, 2);
assert.equal(document.activeElement, box(tags(card(LOST))[0]), "the keyboard goes to the first box");
assert.equal(fold(card(TYPED)).textContent, "Show 1 note");
tap(fold(card(LOST)));
assert.equal(tags(card(LOST)).length, 0);
''')

    def test_what_the_line_of_every_kind_says(self):
        self.run_page(r'''
await open();
await look();
for (const title of [LOST, NEAR, EMPTY, ROOM, "isn't placed", "outside their room", TYPED, "annotation crop"]) tap(fold(card(title)));
assert.deepEqual(says(tags(card(LOST))[0]), ["A-101 · Level 1 - Finishes", "Prints “?”", ""]);
assert.deepEqual(says(tags(card(NEAR))[0]), ["A-101 · Level 1 - Finishes", "Prints “?”", "Beside it: Single Flush : 30 x 84, Mark 106"]);
assert.deepEqual(says(tags(card(EMPTY))[0]), ["A-101 · Level 1 - Finishes", "Prints “?” · On Single Flush : 36 x 84", ""]);
assert.deepEqual(says(tags(card(ROOM))[0]), ["A-101 · Level 1 - Finishes", "Prints “?104” · On Room 104", ""]);
assert.equal(says(tags(card("isn't placed"))[0])[1], "Prints “Office102” · On Room 102 Office");
assert.equal(says(tags(card("outside their room"))[0])[1], "Prints “Library105” · On Room 105 Library");
assert.equal(says(tags(card(TYPED))[0])[1], "Says “PT-1 WHITE”");
assert.equal(says(tags(card("annotation crop"))[0])[1], "Prints “101” · On Single Flush : 36 x 84, Mark 101");
''')

    def test_not_read_and_nothing_and_a_note_over_a_tag(self):
        self.run_page(r'''
await control("mute");
await open();
await look();
tap(fold(card("Revit doesn't say what they print.")));
assert.match(says(tags(card("Revit doesn't say what they print."))[0])[1], /^Not read · On /);
await readSheets();
tap(fold(card("The material Default Wall has no Mark.")));
assert.match(says(tags(card("The material Default Wall has no Mark."))[0])[1], /^Prints “\?\?”|^Prints “\?”|^Prints nothing/);
const covered = $("cards").querySelectorAll(".td-finding").find(g => g.querySelector(".td-finding__name").textContent === "Covered by a text note").querySelector(".td-card");
tap(fold(covered));
assert.match(says(tags(covered)[0])[2], /^The note says “MT-29”\./);
''')

    def test_a_tag_that_prints_nothing(self):
        self.run_page(r'''
await open();
const data = {revision: 1, changed: false, checked: 2, wrong: 2, fine: 0, reading: null, links: [], counts: {nothing: 2},
  causes: [{id: "x", finding: "nothing", title: "Nothing is in it.", fix: "Fill it in.", action: "", rows: [
    {id: "a", tag: "T", prints: "", on: "", view: "Level 9", sheet: "", sheet_name: "", what: ""},
    {id: "b", tag: "T", prints: null, on: "", view: "Level 9", sheet: "", sheet_name: "", what: ""}]}]};
tap(primary()); await serve("start"); await served("go_on");
await answer(waiting("results"), data);
tap(fold(cards()[0]));
assert.deepEqual(tags(cards()[0]).map(t => says(t)[1]), ["Prints nothing", "Not read"]);
assert.equal(says(tags(cards()[0])[0])[0], "Level 9");
assert.equal(tags(cards()[0])[0].querySelectorAll("button").length, 1);
''')

    def test_more_than_thirty_come_in_steps_and_the_keyboard_goes_to_the_first_new_row(self):
        self.run_page(r'''
await open();
await look();
const size = c => parseInt(fold(c).textContent.replace(/\D/g, ""), 10);
const title = titles()[cards().findIndex(c => size(c) > 60)];
const all = () => card(title);
const total = size(all());
tap(fold(all()));
assert.equal(tags(all()).length, 30);
const more = () => all().querySelector(".td-more");
assert.equal(more().textContent, "Show 30 more");
tap(more());
assert.equal(tags(all()).length, 60);
const row = tags(all())[30];
assert.ok(row.contains(document.activeElement), "the first new row");
assert.equal(row.scrolled.block, "nearest");
while (more()) tap(more());
assert.equal(tags(all()).length, total);
assert.ok(tags(all())[tags(all()).length - 1 - (total - 1) % 30].contains(document.activeElement));
tap($("group-sheet"));
const sheet = () => cards().find(c => c.textContent.includes("A-110"));
assert.ok(tags(sheet()).length <= 30);
''', "many")

    def test_a_button_over_more_than_is_listed_says_that_it_takes_them_all(self):
        self.run_page(r'''
await open();
const rows = Array.from({length: 45}, (_, i) => ({id: "t" + i, tag: "T", prints: "?", on: "", view: "Plan", sheet: "A-101", sheet_name: "Level 1", what: ""}));
tap(primary()); await serve("start"); await served("go_on");
await answer(waiting("results"), {revision: 1, changed: false, checked: 45, wrong: 45, fine: 0, reading: null, links: [], counts: {lost: 45},
  causes: [{id: "d", finding: "lost", title: "Gone.", fix: "", action: "delete", views: 1, time: "less than a minute", rows}]});
assert.ok(!act(cards()[0]));
tap(fold(cards()[0]));
assert.equal(act(cards()[0]).textContent, "Delete them");
assert.equal(hint(cards()[0]), "30 of them are listed. The button includes them all.");
tap(cards()[0].querySelector(".td-more"));
assert.equal(hint(cards()[0]), "");
''')

    def test_go_to_and_on_the_sheet(self):
        self.run_page(r'''
await open();
await look();
tap(fold(card(EMPTY)));
const t = () => tags(card(EMPTY))[0];
assert.equal(go(t()).textContent, "Go to"); assert.equal(go(t(), 1).textContent, "On the sheet");
assert.match(go(t()).getAttribute("aria-label"), /^Go to tag 1 of 2, A-101 · Level 1 - Finishes$/);
assert.match(go(t(), 1).getAttribute("aria-label"), /^On the sheet, tag 1 of 2/);
tap(go(t()));
assert.equal(last("go_to").kwargs.sheet, false);
await serve("go_to");
assert.equal(go(t()).textContent, "Shown");
await wait(1400);
assert.equal(go(t()).textContent, "Go to");
assert.equal(unanswered("init_data").length, 1, "the view that is open is another one now");
await serve("init_data");
tap(go(t(), 1));
assert.equal(last("go_to").kwargs.sheet, true);
await serve("go_to");
assert.equal(spoken.filter(w => w === "Shown on its sheet in Revit.").length, 1);
''')

    def test_a_tag_that_is_gone_is_said_in_the_foot(self):
        self.run_page(r'''
await open();
await look();
tap(fold(card(LOST)));
await control("remove_tag", 0);
tap(go(tags(card(LOST))[0]));
await serve("go_to");
assert.equal(note(), "It is no longer there. Look for tags again."); assert.ok(problem());
assert.equal(go(tags(card(LOST))[0]).textContent, "Not shown");
tap(primary()); assert.ok(!problem());
''')


@unittest.skipUnless(NODE, "Node required")
class ReadTests(NodeCase):
    def test_the_box_says_what_is_not_read(self):
        self.run_page(r'''
await open();
await look();
assert.equal(words("reading-words"), "5 material tags can't be checked until Revit has opened their sheet.");
assert.equal($("reading-how").textContent, "Tag Doctor opens the sheet and goes back to your view. You can stop it.");
assert.equal($("btn-read").textContent, "Open 1 sheet (less than a minute)");
assert.match($("reading-box").textContent, /After a change in the project they have to be read again\./);
assert.ok(!shown("more-row"));
''')

    def test_more_views_can_be_read_too(self):
        self.run_page(r'''
await open();
tap(scope("all"));
await look();
assert.ok(shown("more-row"));
assert.equal($("more-words").textContent, "Also 1 view that isn't on a sheet");
tap($("more"));
assert.equal($("btn-read").textContent, "Open 1 sheet and 1 view (less than a minute)");
tap($("btn-read"));
assert.equal(last("read_start").kwargs.everything, true);
''')

    def test_views_alone_are_read(self):
        self.run_page(r'''
await open();
await control("open_view", "working");
tap(scope("active"));
await look();
assert.equal(words("headline"), "No tag will print wrong so far");
assert.equal(words("reading-words"), "1 material tag can't be checked until Revit has opened its view.");
assert.equal($("btn-read").textContent, "Open 1 view (less than a minute)");
assert.ok(!shown("more-row"));
tap($("btn-read"));
assert.equal(last("read_start").kwargs.everything, true);
''')

    def test_the_loop_waits_for_revit_to_draw(self):
        self.run_page(r'''
await open();
await look();
assert.equal(words("headline"), DEMO_WRONG);
tap($("btn-read"));
assert.equal(last("read_start").kwargs.everything, false);
assert.ok(shown("progress")); assert.equal(document.activeElement, $("btn-stop")); assert.equal(state(), "Reading sheets…");
assert.ok($("step-where").inert); assert.ok(!$("control-rail").inert); assert.ok(!$("found").inert); assert.ok(locked(primary())); assert.ok(!locked($("btn-close")));
assert.ok(!shown("reading-box"));
await serve("read_start");
await serve("open_next");
assert.equal(words("progress-words"), "Reading A-601 Lobby Elevations, 1 of 1");
nothingWaits("read_open");
await wait(299); nothingWaits("read_open");
await wait(1);
await serve("read_open");
assert.equal(unanswered("open_next").length, 1);
await serve("open_next");
await serve("read_stop");
await serve("results");
assert.ok(!shown("progress")); assert.ok(!shown("reading-box")); assert.ok(!$("found").inert);
assert.equal(document.activeElement, $("headline"));
assert.match(spoken[spoken.length - 1], /^Finished reading\. \d+ tags will print wrong\.$/);
assert.equal(note(), "Look again looks at the tags in the views on sheets. Use it after you fix something in Revit.");
''')

    def test_blank_tags_get_one_more_look(self):
        self.run_page(r'''
await open();
await look();
tap($("btn-read"));
await serve("read_start"); await serve("open_next");
await wait(300);
const first = await serve("read_open");
assert.ok(first.result.blank > 0);
nothingWaits("read_open"); nothingWaits("open_next");
await wait(1499); nothingWaits("read_open");
await wait(1);
await serve("read_open");
assert.equal(unanswered("open_next").length, 1, "one more look, and no more");
''', "blank")

    def test_how_long_is_left_is_measured_from_the_third_sheet_on(self):
        self.run_page(r'''
await open();
await look();
tap($("btn-read"));
await serve("read_start");
for (let i = 0; i < 2; i++) {
  await serve("open_next");
  assert.equal(words("progress-words"), "Reading " + ["A-110", "A-111"][i] + " Finish Plan and Elevations, Part " + (i + 1) + ", " + (i + 1) + " of 41");
  assert.equal($("progress-left").textContent, "");
  await wait(300);
  const reply = await serve("read_open");
  if (reply.result.blank) { await wait(1500); await serve("read_open"); }
  tick(29000);
}
await serve("open_next");
assert.match($("progress-left").textContent, /^About \d+ minutes left$/);
''', "many")

    def test_stop_takes_effect_after_the_sheet_that_is_open_and_says_so_at_once(self):
        self.run_page(r'''
await open();
await look();
tap($("btn-read"));
await serve("read_start");
await serve("open_next");
tap($("btn-stop"));
assert.equal(words("progress-words"), "Stopping after this sheet…"); assert.ok(locked($("btn-stop"))); assert.equal($("btn-stop").textContent, "Stopping…");
assert.equal(spoken[spoken.length - 1], "Stopping after this sheet.");
await wait(300);
await serve("read_open");
nothingWaits("open_next");
await serve("read_stop");
await serve("results");
assert.ok(!shown("progress"));
assert.ok(shown("reading-box"), "the others are still unread");
assert.match(note(), /^What is read stays in the list\. /);
assert.match(spoken[spoken.length - 1], /^Stopped after 1 of 41\. What is read stays in the list\. /);
assert.equal(document.activeElement, $("headline"));
''', "many")

    def test_an_error_ends_it_as_stopping_does(self):
        for method in ("read_start", "open_next", "read_open"):
            with self.subTest(method=method):
                self.run_page(r'''
await open();
await look();
await control("fail", METHOD);
tap($("btn-read"));
await serve("read_start");
if (unanswered("open_next").length) await serve("open_next");
await wait(300);
if (unanswered("read_open").length) await serve("read_open");
assert.equal(unanswered("read_stop").length, 1);
await serve("read_stop");
await serve("results");
assert.equal(label(), "Try again"); assert.ok(problem()); assert.ok(shown("cards"));
assert.match(words("preview-problem"), /^The reading stopped\. Revit is busy/);
assert.equal(state(), "Not all read");
await control("mend", METHOD);
tap(primary());
assert.equal(unanswered("read_start").length, 1);
assert.ok(!shown("preview-problem"));
'''.replace("METHOD", json.dumps(method)))

    def test_a_read_stop_that_fails_still_asks_for_the_list(self):
        self.run_page(r'''
await open();
await look();
await control("fail", "read_stop");
tap($("btn-read"));
await serve("read_start");
await serve("open_next");
tap($("btn-stop"));
await wait(300);
await serve("read_open");
await serve("read_stop");
await serve("results");
assert.ok(!shown("progress"));
''')

    def test_when_revit_does_not_go_back_to_the_view_the_note_says_so(self):
        self.run_page(r'''
await open();
await look();
tap($("btn-read"));
await serve("read_start");
await serve("open_next");
await wait(300);
await serve("read_open");
await serve("open_next");
await answer(waiting("read_stop"), {stopped: false, note: "Revit did not go back to the view that was open before."});
await serve("results");
assert.equal(note(), "Revit did not go back to the view that was open before."); assert.ok(problem()); assert.ok(shown("cards"));
tap(primary());
await serve("start"); await serve("go_on");
assert.doesNotMatch(note(), /did not go back/);
''')

    def test_closing_the_window_leaves_the_loop_behind(self):
        self.run_page(r'''
await open();
await look();
tap($("btn-read"));
await serve("read_start");
const late = waiting("open_next");
tap($("btn-close"));
assert.equal(sent("close_window").length, 1);
await answer(late, {finished: false, name: "A-601", done: 0, of: 1});
await wait(5000);
nothingWaits("read_open"); nothingWaits("read_stop");
''')

    def test_the_close_button_of_the_window_closes_it_too(self):
        self.run_page(r'''
await open();
await look();
tap($("btn-read"));
await serve("read_start");
windowEvent(NS + ":close-request", {cancelable: true});
assert.equal(sent("close_window").length, 1);
''')

    def test_escape_stops_the_reading(self):
        self.run_page(r'''
await open();
await look();
tap($("btn-read"));
await serve("read_start");
escape();
assert.equal(words("progress-words"), "Stopping after this sheet…"); nothingWaits("close_window");
''')


@unittest.skipUnless(NODE, "Node required")
class ActTests(NodeCase):
    def test_refresh_works_at_once_and_the_report_says_where(self):
        self.run_page(r'''
await open();
await look();
const c = card(STALE);
assert.equal(act(c).textContent, "Refresh it");
tap(act(c));
assert.deepEqual(last("act").kwargs, {action: "refresh", ids: last("act").kwargs.ids, revision: 1});
assert.equal(last("act").kwargs.ids.length, 1);
assert.ok($("control-rail").inert); assert.ok($("found").inert); assert.ok(locked($("btn-close"))); assert.ok(locked(primary()));
assert.equal(document.activeElement, $("headline"));
assert.equal(note(), "Revit is refreshing 1 tag in 1 view. This can't be stopped."); assert.equal(state(), "Changing tags…");
escape(); nothingWaits("close_window");
await serve("act");
await serve("results");
assert.ok(shown("result")); assert.equal($("result-title").textContent, "Refreshed 1 tag. It prints right now.");
assert.equal($("result-where").textContent, "On sheet A-101. One Undo takes it all back.");
assert.equal(document.activeElement, $("result"));
assert.equal(words("headline"), "At least 9 tags will print wrong");
assert.ok(!cards().some(x => x.textContent.includes(STALE)));
assert.equal(state(), "Tags refreshed"); assert.ok(!shown("btn-goto"));
assert.equal(spoken[spoken.length - 1], "Refreshed 1 tag. It prints right now. On sheet A-101. One Undo takes it all back.");
assert.ok(!locked($("btn-close")));
''')

    def test_delete_is_only_there_once_the_tags_are_listed(self):
        self.run_page(r'''
await open();
await look();
assert.ok(!act(card(LOST))); assert.ok(!act(card(NEAR)));
assert.equal(card(NEAR).querySelector(".td-card__can").textContent, "Show the tag to reattach it.");
tap(fold(card(LOST)));
nothingWaits("act");
assert.equal(act(card(LOST)).textContent, "Delete them");
assert.ok(!card(LOST).querySelector(".td-card__can"));
assert.equal(tags(card(LOST)).length, 2);
assert.equal(document.activeElement, box(tags(card(LOST))[0]), "never left on the button that deletes");
assert.ok(box(tags(card(LOST))[0]).checked); assert.ok(box(tags(card(LOST))[1]).checked);
tap(act(card(LOST)));
nothingWaits("act");
await wait(500);
tap(act(card(LOST)), {detail: 2});
nothingWaits("act");
tap(act(card(LOST)), {detail: 1});
assert.equal(last("act").kwargs.action, "delete"); assert.equal(last("act").kwargs.ids.length, 2);
await serve("act");
await serve("results");
assert.equal($("result-title").textContent, "Deleted 2 tags");
assert.equal($("result-where").textContent, "On sheets A-101 and A-102. One Undo takes it all back.");
assert.ok(!cards().some(x => x.textContent.includes(LOST)));
''')

    def test_a_cause_that_is_closed_again_has_no_button(self):
        self.run_page(r'''
await open();
await look();
tap(fold(card(LOST)));
tap(fold(card(LOST)));
assert.ok(!act(card(LOST)));
assert.equal(card(LOST).querySelector(".td-card__can").textContent, "Show the tags to delete them.");
''')

    def test_a_second_press_of_a_double_click_does_nothing(self):
        self.run_page(r'''
await open();
await look();
tap(act(card(STALE)), {detail: 2});
nothingWaits("act");
tap(primary(), {detail: 2});
assert.equal(sent("start").length, 1);
''')

    def test_a_key_that_is_held_down_presses_once(self):
        self.run_page(r'''
await open();
await look();
const event = windowEvent("keydown", {key: "Enter", repeat: true, cancelable: true});
assert.ok(event.defaultPrevented);
''')

    def test_some_can_be_left_out_and_none_locks_the_button(self):
        self.run_page(r'''
await open();
await look();
tap(fold(card(LOST)));
tap(box(tags(card(LOST))[0]));
assert.equal(act(card(LOST)).textContent, "Delete 1 tag"); assert.ok(!locked(act(card(LOST))));
tap(box(tags(card(LOST))[1]));
assert.equal(act(card(LOST)).textContent, "Delete tags"); assert.ok(locked(act(card(LOST))));
assert.equal(hint(card(LOST)), "Choose at least one tag.");
await wait(500);
tap(act(card(LOST))); nothingWaits("act");
assert.equal(spoken[spoken.length - 1], "Choose at least one tag.");
tap(box(tags(card(LOST))[1]));
tap(fold(card(LOST))); tap(fold(card(LOST)));
assert.ok(!box(tags(card(LOST))[0]).checked, "what was left out stays left out");
await wait(500);
tap(act(card(LOST)));
assert.equal(last("act").kwargs.ids.length, 1);
await serve("act"); await serve("results");
assert.equal($("result-title").textContent, "Deleted 1 tag");
assert.equal(fold(card(LOST)).textContent, "Hide 1 tag");
assert.equal(act(card(LOST)).textContent, "Delete tags", "still open, and still left out");
''')

    def test_a_partial_one_says_who_was_left_alone(self):
        self.run_page(r'''
await control("borrow");
await open();
await look();
await openList(LOST);
$("result-title").rect = {top: -100, bottom: -70};       // out of the pane
tap(act(card(LOST)));
await serve("act"); await serve("results");
assert.equal($("result-title").textContent, "Deleted 1 of 2 tags");
assert.deepEqual(reportHeads(), ["Left as they were"]);
assert.deepEqual(reportLines(), ["A-102 · Level 2 - FinishesSomeone else is editing it."]);
assert.equal(note().slice(0, 45), "1 tag stays as it is. The report says why. Lo");
assert.ok(shown("btn-goto"));
assert.equal(state(), "Not all deleted");
assert.equal(document.activeElement, $("result"));
tap($("result-list").querySelector("button"));
assert.equal(last("select").kwargs.ids.length, 1);
await serve("select");
assert.equal(spoken[spoken.length - 1], "1 tag selected in Revit.");
tap($("btn-goto")); assert.equal(document.activeElement, $("result"));
tap($("btn-copy"));
await flush();
assert.match(copied[0], /^Tag Doctor\nDeleted 1 of 2 tags\nOn sheets A-101 and A-102\. One Undo takes it all back\.\nLeft as they were\n- A-102 · Level 2 - Finishes\. Someone else is editing it\.$/);
assert.equal($("btn-copy").textContent, "Copied");
''')

    def test_a_reattach_with_a_note(self):
        self.run_page(r'''
await control("note_on_reattach");
await open();
await look();
await openList(NEAR);
tap(act(card(NEAR)));
await serve("act"); await serve("results");
assert.equal($("result-title").textContent, "Reattached 1 tag");
assert.deepEqual(reportHeads(), ["Worth knowing"]);
assert.deepEqual(reportLines(), ["A-101 · Level 1 - FinishesAnother tag like it is in its place."]);
''')

    def test_reasons_over_several_say_they(self):
        self.run_page(r'''
await open();
await look();
await openList(LOST);
tap(act(card(LOST)));
await answer(waiting("act"), {status: "failed", summary: "Nothing was deleted", warnings: [], rows: [
  {id: "a", name: "Door Tag : Mark", reason: "Someone else is editing it.", note: ""},
  {id: "b", name: "Door Tag : Mark", reason: "Someone else is editing it.", note: ""},
  {id: "c", name: "Door Tag : Mark", reason: "Something else would go with it (Dimensions).", note: ""},
  {id: "d", name: "Door Tag : Mark", reason: "Something else would go with it (Dimensions).", note: ""}]});
assert.deepEqual(reportLines(), ["2 x Door Tag : MarkSomeone else is editing them.", "2 x Door Tag : MarkSomething else would go with them (Dimensions)."]);
assert.equal($("result-list").querySelector("button").textContent, "Select them in Revit");
''')

    def test_a_refused_one_says_why(self):
        self.run_page(r'''
await open();
await look();
tap(act(card(STALE)));
await serve("act"); await serve("results");
assert.equal($("result-title").textContent, "Nothing was refreshed");
assert.equal($("result-where").textContent, "On sheet A-101. The tags are as they were.");
assert.match(reportLines()[0], /Revit doesn't move it \(/);
assert.equal(state(), "Nothing refreshed");
assert.equal(words("headline"), DEMO_WRONG);
assert.match(note(), /^1 tag stays as it is\. The report says why\. /);
''', "refuses")

    def test_an_unsure_one_and_revits_warnings(self):
        self.run_page(r'''
await control("unsure");
await open();
await look();
await openList(LOST);
tap(act(card(LOST)));
await serve("act"); await serve("results");
assert.equal($("result-title").textContent, "The change may be partly there");
assert.match($("result-where").textContent, /Look at the project in Revit\. One Undo takes it back\.$/);
assert.equal(state(), "Check the project");
assert.match(reportLines()[0], /did not confirm/);
''')
        self.run_page(r'''
await control("warn");
await open();
await look();
await openList(LOST);
tap(act(card(LOST)));
await serve("act"); await serve("results");
assert.deepEqual(reportHeads(), ["Revit also says"]);
assert.deepEqual(reportLines(), ["Revit warns: Highlighted elements overlap."]);
''')

    def test_a_list_that_has_changed_is_asked_for_again(self):
        self.run_page(r'''
await open();
await look();
await control("renumber");
tap(act(card(STALE)));
await serve("act");
assert.equal($("result-title").textContent, "Nothing was refreshed");
assert.equal($("result-where").textContent, "The list has changed. Look at it again, then press the button.");
await serve("results");
assert.equal(words("headline"), DEMO_WRONG);
tap(act(card(STALE)));
assert.equal(last("act").kwargs.revision, 2);
''')

    def test_an_error_is_reported_and_a_list_that_cannot_be_had_is_asked_again(self):
        self.run_page(r'''
await open();
await look();
await control("fail", "act", "Revit is busy with this project. Finish what you are doing there, then try again.");
await control("fail", "results", "Not now.");
tap(act(card(STALE)));
await serve("act");
await serve("results");
assert.equal($("result-title").textContent, "Nothing was refreshed");
assert.equal(label(), "Try again"); assert.ok(problem());
assert.equal(words("preview-problem"), "The list could not be updated. Not now.");
await control("mend", "results");
tap(primary());
await serve("results");
assert.equal(label(), "Look again"); assert.ok(!shown("preview-problem"));
''')

    def test_close_report_focuses_something_harmless(self):
        self.run_page(r'''
await open();
await look();
tap(act(card(STALE)));
await serve("act"); await serve("results");
tap($("btn-dismiss"));
assert.ok(!shown("result")); assert.equal(document.activeElement, $("headline"));
''')

    def test_what_was_open_stays_open_where_it_still_is(self):
        self.run_page(r'''
await open();
await look();
tap(fold(card(EMPTY))); tap(fold(card(STALE)));
await wait(500);
tap(act(card(STALE)));
await serve("act"); await serve("results");
assert.equal(fold(card(EMPTY)).getAttribute("aria-expanded"), "true");
await look();
assert.equal(fold(card(EMPTY)).getAttribute("aria-expanded"), "false", "a new look starts closed");
assert.ok(!shown("result"), "and without the report");
''')


@unittest.skipUnless(NODE, "Node required")
class CopyTests(NodeCase):
    def test_what_is_shown_goes_to_the_clipboard_sheet_by_sheet(self):
        self.run_page(r'''
await open();
await look();
tap(show_("place"));
tap($("btn-copy-list"));
await flush();
const lines = copied[0].split("\n");
assert.deepEqual(lines.slice(0, 3), ["Tag Doctor: Harbor Library", "At least 10 tags will print wrong", "Only: Room or area problem"]);
assert.match(lines[3], /^5 material tags can't be checked/);
assert.deepEqual(lines.slice(4, 6), ["", "A-101 Level 1"]);
assert.equal(lines[6], "- Room 102 Office isn't placed. Level 1 - Finishes. Prints “Office102”. On Room 102 Office.");
assert.equal(lines.length, 9);
assert.equal($("btn-copy-list").textContent, "Copied");
assert.equal(spoken[spoken.length - 1], "List copied.");
''')


@unittest.skipUnless(NODE, "Node required")
class ReturnTests(NodeCase):
    def test_coming_back_asks_only_whether_the_project_changed(self):
        self.run_page(r'''
await open();
await look();
const before = sent("start").length;
await control("changed");
comeBack();
assert.equal(unanswered("results").length, 1);
assert.equal(unanswered("init_data").length, 1);
await serve("results");
await serve("init_data");
assert.equal(note(), "The project has changed since the tags were looked at. Look again to see it as it is.");
assert.equal($("short-note").textContent, "The project has changed since.");
assert.equal(sent("start").length, before, "nothing is looked at by itself");
assert.ok(shown("cards"));
comeBack(); comeBack();
assert.equal(unanswered("results").length, 1, "not twice at once");
''')

    def test_the_names_of_the_open_view_follow_revit(self):
        self.run_page(r'''
await open();
await control("open_view", "second");
comeBack();
await serve("init_data");
assert.match(scopes()[1].textContent, /Level 2 - Finishes$/);
nothingWaits("results");
''')

    def test_coming_back_during_a_loop_asks_nothing(self):
        self.run_page(r'''
await open();
await control("slowly");
tap(primary()); await serve("start");
comeBack();
nothingWaits("results"); nothingWaits("init_data");
''')

    def test_coming_back_to_another_project_is_quiet(self):
        self.run_page(r'''
await open();
await look();
await control("another_project", true);
comeBack();
await serve("results"); await serve("init_data");
assert.ok(!problem()); assert.equal(label(), "Look again");
''')


@unittest.skipUnless(NODE, "Node required")
class EscapeTests(NodeCase):
    def test_escape_closes_what_is_open_first(self):
        self.run_page(r'''
await open();
await look();
tap(act(card(STALE)));
await serve("act"); await serve("results");
await wait(1000);
tap($("btn-copy"));
escape();
assert.ok(!shown("result")); nothingWaits("close_window");
tap(fold(card(LOST)));
tap(box(tags(card(LOST))[0]));
escape();
assert.equal(fold(card(LOST)).getAttribute("aria-expanded"), "false");
assert.equal(document.activeElement, fold(card(LOST)));
escape();
nothingWaits("close_window");
escape();
assert.equal(sent("close_window").length, 1);
''')


@unittest.skipUnless(NODE, "Node required")
class BrokenTests(NodeCase):
    def test_a_broken_page_leaves_only_close(self):
        self.run_page(r'''
await open();
await look();
windowEvent("error", {message: "boom"});
assert.match(note(), /^The page stopped working, so nothing can be done from here\./);
assert.ok($("main-body").inert); assert.ok(locked(primary())); assert.ok(!locked($("btn-close")));
assert.equal(document.activeElement, $("btn-close"));
assert.equal(state(), "Stopped");
assert.equal(spoken[spoken.length - 1], note());
assert.deepEqual(reported(), ["boom"]);
tap(primary()); assert.equal(sent("start").length, 1);
tap($("btn-close")); assert.equal(sent("close_window").length, 1);
''')

    def test_broken_during_a_look_a_late_answer_changes_nothing(self):
        self.run_page(r'''
await open();
await control("slowly");
tap(primary()); await serve("start");
windowEvent("error", {message: "boom"});
await serve("go_on");
assert.equal(sent("go_on").length, 1); nothingWaits("results");
assert.equal(state(), "Stopped");
''')

    def test_broken_during_the_reading_revit_goes_back(self):
        self.run_page(r'''
await open();
await look();
tap($("btn-read"));
await serve("read_start");
windowEvent("error", {message: "boom"});
assert.equal(unanswered("read_stop").length, 1);
await serve("open_next");
await wait(5000);
nothingWaits("read_open"); nothingWaits("results");
''')

    def test_broken_during_a_change_it_still_says_what_revit_answered(self):
        self.run_page(r'''
await open();
await look();
tap(act(card(STALE)));
windowEvent("error", {message: "boom"});
assert.match(note(), /while Revit was changing tags/);
await serve("act");
assert.equal(note(), "The page stopped working. Refreshed 1 tag. One Undo takes it all back. Close this window and run the tool again.");
''')

    def test_an_answer_that_makes_no_sense_breaks_the_page(self):
        self.run_page(r'''
await open();
await look();
tap(act(card(STALE)));
await answer(waiting("act"), {});
assert.equal(state(), "Stopped");
assert.equal(note(), "The page stopped working. Check the project. Close this window and run the tool again.");
''')


@unittest.skipUnless(NODE, "Node required")
class MotionTests(NodeCase):
    def test_opening_a_cause_moves_only_when_motion_is_on(self):
        self.run_page(r'''
await serve("init_data");
await look();
tap(fold(card(LOST)));
assert.equal(animations.length, 1);
assert.equal(animations[0].element, card(LOST).querySelector(".td-tags"));
window.ToolMotion.toggle(); await flush();
tap(fold(card(EMPTY)));
assert.equal(animations.length, 1);
''')

    def test_the_only_other_motion_is_the_bar(self):
        css = rendered()["tool.css"]
        self.assertEqual(re.findall(r"transition: (?!none)[\w-]+", css), ["transition: width"])
        self.assertNotIn("animation:", css)
        self.assertNotIn("@keyframes", css)


@unittest.skipUnless(NODE, "Node required")
class NarrowTests(NodeCase):
    def test_in_one_column_what_comes_is_brought_into_view(self):
        self.run_page(r'''
narrow = true;
await open();
tap(primary());
assert.equal($("progress").scrolled.block, "start");
await serve("start"); await served("go_on"); await serve("results");
assert.equal($("headline-block").scrolled.block, "start");
''')

    def test_what_the_user_is_at_stays_in_place(self):
        self.run_page(r'''
narrow = true;
await open();
await look();
const button = fold(card(LOST));
moveFocus(button);
const places = [100, 160];
El.prototype.getBoundingClientRect = function () { return this === button ? {top: places.shift()} : this.rect; };
comeBack();
await control("changed");
await serve("results");
assert.deepEqual(scrolls, [60]);
''')


# ---------------------------------------------------------------- what the interface review found, by its number there
@unittest.skipUnless(NODE, "Node required")
class ReviewTests(NodeCase):
    def test_01_only_show_opens_and_no_button_that_changes_anything_comes_to_that_spot(self):
        self.run_page(r'''
await open();
await look();
for (const c of cards()) assert.equal(c.querySelectorAll(".td-fold").length, 1);
assert.ok(!$("cards").querySelectorAll(".td-act").some(a => /Look at/.test(a.textContent)));
tap(fold(card(LOST)), {detail: 1});
const c = card(LOST), parts = c.children.map(p => p.className.split(" ").pop());
assert.ok(parts.indexOf("td-act") > parts.indexOf("td-tags"), "below the tags: " + parts);
assert.equal(c.scrolled.block, "start", "the top of the card comes to the top");
assert.equal(document.activeElement, box(tags(c)[0]));
assert.equal(box(tags(c)[0]).scrolled.block, "nearest");
tap(fold(card(LOST)), {detail: 2});
assert.equal(fold(card(LOST)).getAttribute("aria-expanded"), "true", "the second press of a double click does nothing");
nothingWaits("act");
''')
        for name in PROFILES:
            with self.subTest(profile=name):
                self.assertRegex(rendered(name)["tool.css"], r"\.td \.td-card \.btn \{ align-self: flex-end;")

    def test_02_a_refresh_that_did_not_help_says_so(self):
        self.run_page(r'''
await open();
await look();
tap(act(card(EMPTY)));
await serve("act");
await serve("results");
assert.equal($("result-title").textContent, "Refreshed 2 tags. Both still print “?”.");
assert.equal($("result-where").textContent, "On sheet A-101. The refresh didn't help, so a value that they show is empty. " +
  "Fill it in, or look at the label in the tag's family. One Undo takes it all back.");
assert.equal(state(), "Refreshed, still wrong");
assert.equal(spoken[spoken.length - 1], $("result-title").textContent + " " + $("result-where").textContent);
''')

    def test_02_one_of_them_and_material_tags_that_have_to_be_read_again(self):
        self.run_page(r'''
await open();
await look();
const still = async (keep, unread) => {
  tap(act(card(EMPTY)));
  const asked = waiting("act"), done = (await python(asked)).result;
  assert.equal(done.unread, 0);
  await answer(asked, {...done, unread});
  const message = waiting("results"), list = (await python(message)).result;
  const cause = list.causes.find(c => c.title.includes("has no Mark (Doors)"));
  cause.rows = cause.rows.slice(0, keep);
  await answer(message, list);
};
await still(1, 0);
assert.equal($("result-title").textContent, "Refreshed 2 tags. 1 of them still prints “?”.");
await still(0, 1);
assert.equal($("result-title").textContent, "Refreshed 1 tag");
assert.equal($("result-where").textContent, "On sheet A-101. Read its sheet again to see what it prints now. One Undo takes it all back.");
assert.equal(state(), "Tags refreshed");
const way = $("result-list").querySelector("button");
assert.equal(way.textContent, "Go to the sheets to read");
tap(way);
assert.equal(document.activeElement, $("btn-read"));
assert.equal($("reading-box").scrolled.block, "nearest");
''')

    def test_03_a_refresh_says_what_it_does_and_one_of_many_views_is_looked_at_first(self):
        self.run_page(r'''
await open();
const rows = n => Array.from({length: n}, (_, i) => ({id: n + "-" + i, tag: "T", prints: "?", on: "", owner: String(i % 40), view: "Plan " + (i % 40), sheet: "A-101", sheet_name: "Level 1", what: ""}));
const cause = (id, number, views, time) => ({id, finding: "nothing", title: id, fix: "", action: "refresh", views, time, rows: rows(number)});
tap(primary()); await serve("start"); await served("go_on");
await answer(waiting("results"), {revision: 1, changed: false, checked: 90, wrong: 90, fine: 0, reading: null, links: [], counts: {nothing: 90},
  causes: [cause("Many", 82, 40, "about 10 minutes"), {...cause("Few", 3, 2, "less than a minute"), rows: rows(3).map((row, i) => ({...row, owner: i ? "one" : "two"}))}, cause("Alone", 1, 1, "less than a minute")]});
const can = title => card(title).querySelector(".td-card__can").textContent;
assert.equal(can("Many"), "Refresh moves each tag a little and back, so that Revit works out its text again. Revit opens their 40 views for that " +
  "(about 10 minutes), and it can't be stopped. One Undo takes it back. Show the tags to refresh them.");
assert.equal(can("Few"), "Refresh moves each tag a little and back, so that Revit works out its text again. Revit opens their 2 views for that, " +
  "and it can't be stopped. One Undo takes it back.");
assert.match(can("Alone"), /^Refresh moves the tag a little .* Revit opens its view for that, and it can't be stopped\./);
assert.ok(!act(card("Many")), "more than ten views: looked at first");
assert.ok(act(card("Few")), "one press");
tap(fold(card("Many")));
await wait(500);
tap(act(card("Many")));
assert.equal(note(), "Revit is refreshing 82 tags in 40 views. This can't be stopped.");
assert.equal(last("act").kwargs.ids.length, 82);
''')

    def test_04_escape_is_asked_twice_before_the_list_goes(self):
        self.run_page(r'''
await open();
await look();
const said = "Press Escape again to close. The list and what was read will be gone.";
escape();
assert.notEqual(note(), said, "an Escape right after a loop does nothing"); nothingWaits("close_window");
await wait(999); escape(); assert.notEqual(note(), said);
await wait(1);
escape();
assert.equal(note(), said); assert.equal($("short-note").textContent, said); assert.equal(spoken[spoken.length - 1], said);
nothingWaits("close_window");
tap($("group-sheet"));
assert.notEqual(note(), said, "anything else takes it back");
escape(); nothingWaits("close_window");
windowEvent("keydown", {key: "Escape", repeat: true, cancelable: true}); nothingWaits("close_window");
escape();
assert.equal(sent("close_window").length, 1);
''')

    def test_05_while_it_reads_the_list_can_be_gone_through_and_what_calls_revit_is_locked(self):
        self.run_page(r'''
await open();
await look();
tap(fold(card(EMPTY)));
tap($("btn-read"));
await serve("read_start");
assert.ok(!$("found").inert); assert.ok(!$("step-show").inert); assert.ok($("step-where").inert);
assert.ok(shown("lock-note")); assert.equal($("lock-note").textContent, "Go to and the buttons work again when the reading ends.");
const t = tags(card(EMPTY))[0];
for (const each of [go(t), go(t, 1), act(card(EMPTY))]) { assert.ok(locked(each), each.textContent); assert.match(each.getAttribute("aria-describedby"), /lock-note/); }
tap(go(t)); tap(act(card(EMPTY))); nothingWaits("go_to"); nothingWaits("act");
tap(fold(card(LOST))); assert.equal(tags(card(LOST)).length, 2);
assert.ok(locked(go(tags(card(LOST))[0])), "what opens meanwhile is locked, too");
tap(show_("lost")); assert.equal(cards().length, 2);
tap($("group-sheet")); assert.ok(locked(go(tags(cards()[0])[0])));
tap(show_("all")); tap($("group-problem"));
await serve("open_next");
await wait(300);
const reply = await serve("read_open");
if (reply.result.blank) { await wait(1500); await serve("read_open"); }
await serve("open_next"); await serve("read_stop"); await serve("results");
assert.ok(!shown("lock-note")); assert.ok(!locked(go(tags(card(EMPTY))[0]))); assert.ok(!$("step-where").inert);
tap(act(card(EMPTY)));
assert.ok($("control-rail").inert); assert.ok($("found").inert); assert.ok($("result").inert);
''')
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            with self.subTest(profile=name):
                self.assertIn(".td [inert], .td [inert] * { color: var(--muted); cursor: default; }", css)
                self.assertIn('.td .td-link[aria-disabled="true"]', css)

    def test_06_what_was_left_out_stays_out_after_looking_again(self):
        self.run_page(r'''
await open();
await look();
tap(fold(card(LOST)));
tap(box(tags(card(LOST))[0]));
await look();
tap(fold(card(LOST)));
assert.deepEqual(tags(card(LOST)).map(t => box(t).checked), [false, true]);
assert.equal(act(card(LOST)).textContent, "Delete 1 tag");
''')

    def test_07_somebody_who_fixed_it_meanwhile_is_not_a_failure(self):
        self.run_page(r'''
await open();
await look();
await control("put_right");
tap(act(card(STALE)));
await serve("act"); await serve("results");
assert.equal($("result-title").textContent, "Nothing left to refresh");
assert.equal(state(), "Nothing left to refresh");
assert.ok(!problem()); assert.ok(!/stays as it is|report says/.test(note()), note());
assert.match(reportLines()[0], /It changed after the window listed it/);
''')

    def test_07_go_to_the_report_is_only_there_while_it_is_out_of_sight(self):
        self.run_page(r'''
await open();
await look();
tap(act(card(STALE)));
await serve("act");
const message = waiting("results");
$("sheet").rect = {top: 100, bottom: 600};
$("result-title").rect = {top: 110, bottom: 130};
await answer(message, (await python(message)).result);
assert.match(note(), /^1 tag stays as it is\./);
assert.ok(!shown("btn-goto"), "the report is in view");
$("result-title").rect = {top: -300, bottom: -280};
dispatch($("sheet"), "scroll");
assert.ok(shown("btn-goto"));
''', "refuses")

    def test_08_the_headline_says_at_least_and_where_and_for_which_scope(self):
        self.run_page(r'''
await open();
await look();
assert.equal(words("headline"), "At least 170 tags will print wrong");
assert.equal($("headline-quiet").textContent, "1,261 tags looked at in the views on sheets");
assert.ok(!shown("headline-scope"));
tap(scope("all"));
assert.equal(words("headline-scope"), "The list is for the views on sheets. Look again to see the whole project.");
tap(scope("sheets"));
assert.ok(!shown("headline-scope"));
''', "many")

    def test_09_the_words(self):
        self.run_page(r'''
await open();
const screen = $("main-body").textContent + note();
assert.equal(screen.split("Nothing in the project changes").length - 1, 1, "once on the first screen");
await look();
assert.equal(words("reading-words"), "245 material tags can't be checked until Revit has opened their sheets.");
assert.equal($("reading-how").textContent, "Tag Doctor opens one sheet after the other and goes back to your view. You can stop it.");
assert.equal($("btn-read").textContent, "Open 41 sheets (about 10 minutes)");
tap(fold(card(LOST)));
assert.equal(spoken[spoken.length - 1], "2 tags listed. Delete is below the tags.");
tap($("btn-read"));
await serve("read_start"); await serve("open_next");
tap($("btn-stop"));
await wait(300);
const reply = await serve("read_open");
if (reply.result.blank) { await wait(1500); await serve("read_open"); }
await serve("read_stop"); await serve("results");
assert.match($("btn-read").textContent, /^Open the other 40 sheets \(about \d+ minutes\)$/);
for (const each of spoken.concat(note())) assert.ok(!/\.\s*\./.test(each), each);
''', "many")
        self.run_page(r'''
await control("fail", "init_data", "Revit is busy with this project. Finish what you are doing there, then try again.");
await serve("init_data");
assert.equal(note(), "Revit is busy with this project. Finish what you are doing there, then try again.");
''')
        self.run_page(r'''
await open();
await control("open_view", "legend");
tap(scope("active"));
await look();
for (const each of spoken) assert.ok(!/\.\./.test(each), each);
''')

    def test_10_by_sheet_the_fix_stands_under_the_sentence_once_for_each_cause(self):
        self.run_page(r'''
await open();
await look();
tap($("group-sheet"));
const blocks = cards()[0].querySelectorAll(".td-group");
assert.ok(blocks.length > 3);
for (const each of blocks) {
  const fixes = each.querySelectorAll(".td-group__fix");
  assert.ok(fixes.length <= 1);
  if (fixes.length) assert.equal(each.children.indexOf(fixes[0]), 1, "under the sentence");
}
const empty = blocks.find(b => /no Mark \(Doors\)/.test(b.textContent));
assert.equal(empty.querySelector(".td-group__fix").textContent, "Fill in the Mark of each. If the tag doesn't show that, refresh it.");
''')

    def test_11_less_on_a_card(self):
        self.run_page(r'''
await open();
await look();
tap(fold(card(EMPTY)));
const c = card(EMPTY);
assert.equal(c.querySelector(".td-fold").textContent, "Hide 2 tags");
assert.equal(act(c).textContent, "Refresh them");
assert.ok(!c.querySelector(".td-card__count")); assert.ok(!c.querySelector(".td-card__finding"));
assert.equal($("cards").querySelectorAll(".td-finding__name").length, 6);
''')

    def test_12_after_more_the_keyboard_is_on_the_first_new_row(self):
        self.run_page(r'''
await open();
await look();
tap(fold(card("has no Mark (Doors)")));
const again = () => card("has no Mark (Doors)");
tap(again().querySelector(".td-more"));
assert.ok(tags(again())[30].contains(document.activeElement));
assert.equal(tags(again())[30].scrolled.block, "nearest");
''', "many")

    def test_13_what_a_screen_reader_hears(self):
        self.run_page(r'''
await open();
await look();
tap(fold(card(LOST)));
const list = card(LOST).querySelector(".td-tags");
assert.equal(list.getAttribute("aria-label"), "Checked tags are deleted. Uncheck a tag to leave it out.");
assert.equal(card(LOST).querySelector(".td-card__how").textContent, "Uncheck a tag to leave it out.");
tap(box(tags(card(LOST))[0])); tap(box(tags(card(LOST))[1]));
assert.ok(act(card(LOST)).getAttribute("aria-describedby").split(" ").includes(card(LOST).querySelector(".td-card__hint").id));
await wait(500);
const before = spoken.length;
tap(act(card(LOST))); tap(act(card(LOST))); tap(act(card(LOST)));
const heard = spoken.slice(before);
assert.equal(heard.length, 3);
assert.notEqual(heard[0], heard[1]); assert.notEqual(heard[1], heard[2]);
assert.deepEqual(heard.map(w => w.trim()), Array(3).fill("Choose at least one tag."));
tap($("btn-read"));
assert.equal(spoken[spoken.length - 1], "Reading 41 sheets, about 10 minutes. Stop or Escape ends it after the sheet that is open.");
''', "many")

    def test_14_unavailable_has_no_edge_and_a_secondary_button_has_one_that_shows(self):
        for name in PROFILES:
            tokens, css = profile(name).tokens, rendered(name)["tool.css"]
            with self.subTest(profile=name):
                self.assertIn(".td .btn--secondary { border-color: var(--line-strong); }", css)
                self.assertRegex(css, r'\n\.td \.btn\[aria-disabled="true"\] \{ border-color: transparent;')
                self.assertIn('.td .btn--primary[aria-disabled="true"]::before { content: none; }', css)
                for surface in ("card", "default"):
                    self.assertGreaterEqual(contrast_ratio(tokens.color("color.line.strong"), tokens.color("color.surface." + surface)), 3, surface)


if __name__ == "__main__":
    unittest.main()
