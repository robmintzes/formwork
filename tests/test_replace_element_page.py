# SPDX-License-Identifier: MIT
"""Replace Element's page: the generated HTML and script over a stand-in document, talking to the web kit's own bridge. The page runs in Node, and what it asks Python is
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

from formwork_engine.adapters.replace_element import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from formwork_engine.tokens import contrast_ratio
from tests.support import revit_replace
from tests.support.replace_element import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "tool.js")
NODE = shutil.which("node")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


class _Tried:
    """The preview waits a moment over a type that it tries for the first time. Here there is nothing to watch."""

    def __contains__(self, kind):
        return True


# ---------------------------------------------------------------- what somebody does in Revit meanwhile
def _script():
    return sys.modules["replace_script"]


def _changed(host):
    host.window.elements = host.window.target = None          # as Revit's DocumentChanged does


def gone(host, *chairs):
    for number in chairs:
        del host.doc.elements[host.doc.chairs[number].Id.Value]
    _changed(host)


def gone_all(host):
    for key in list(host.window.picked):
        element = host.doc.GetElement(key)
        if element is not None:
            del host.doc.elements[element.Id.Value]
    _changed(host)


def set_mark(host, chair, value):
    element = host.doc.chairs[chair]
    element.said = dict(element.said, Mark=value)
    _changed(host)


def quoted(host, name):
    """A type name with inches in it, as Revit's have."""
    host.doc.kinds["Black"]._name = name
    _changed(host)


def dimension(host, chair):
    revit_replace.Dimension(host.doc, [host.doc.chairs[chair]])
    _changed(host)


def pin_all(host):
    for element in host.window.picked:
        host.doc.GetElement(element).is_pinned = True
    _changed(host)


def remove_type(host, name):
    del host.doc.elements[host.doc.kinds[name].Id.Value]
    _changed(host)


def no_tag_fits(host):
    """No tag can be on casework."""
    real = host.doc.fits
    host.doc.fits = lambda kind, element: element.Category.Name != "Casework" and real(kind, element)
    _changed(host)


def more_values(host, number):
    """The chairs' family gets parameters that no other has, each with a value on every chair."""
    family = host.doc.kinds["Black"].Family
    names = ["Extra {}".format(at + 1) for at in range(number)]
    family.asks = family.asks + [revit_replace.Asked(name) for name in names]
    for chair in host.doc.chairs:
        chair.said = dict(chair.said, **dict((name, "Yes") for name in names))
    _changed(host)


def serials(host):
    """Every picked element is a black chair with a serial number of its own."""
    kind = host.doc.kinds["Black"]
    kind.Family.asks = kind.Family.asks + [revit_replace.Asked("Serial")]
    for number, key in enumerate(host.window.picked):
        element = host.doc.GetElement(key)
        element.type_id, element.said = kind.Id, dict(element.said, Serial="S{}".format(number + 10))
    _changed(host)


def away(host, yes):
    revit = _script().revit
    if yes:
        host.was = revit.doc
        revit.doc = None
    else:
        revit.doc = host.was


def break_preview(host, yes):
    writer = _script().writer
    if yes:
        host.probe = writer.probe

        def probe(*arguments):
            raise ValueError("Not now.")
        writer.probe = probe
        _changed(host)
    else:
        writer.probe = host.probe


def refuse_all(host):
    writer = _script().writer

    def delete(document, element, listed, kept):
        raise writer.Refused("The element can't be deleted.")
    writer._delete = delete


def lose_tags(host):
    _script().writer._is_on = lambda tag, element: False


def straight_leaders(host):
    """Revit refuses to lay any leader."""
    _script().writer._give_leader = lambda tag, look, made: False


def warn(host):
    writer = _script().writer
    real = writer.one_by_one

    def one_by_one(doc, name, works, warnings, check):
        warnings.append("Highlighted elements overlap.")
        return real(doc, name, works, warnings, check)
    writer.one_by_one = one_by_one


def unsure(host):
    writer = _script().writer

    def one_by_one(*arguments):
        raise writer.Unsure("Revit did not confirm that it took everything back.")
    writer.one_by_one = one_by_one


def breaks(host):
    def run(*arguments):
        raise ValueError("Revit stopped in the middle.")
    _script().writer.run = run


def no_pictures(host):
    """Revit can't give any picture."""
    script = _script()

    def thumbnail(window, type=""):
        raise ValueError("Not now.")
    script.ReplaceElementWindow.thumbnail = script.expose(thumbnail)
    host.bridge = host.bridge.__class__(host.window)          # it kept the method that it found before


CONTROLS = {function.__name__: function for function in
            (gone, gone_all, set_mark, quoted, dimension, pin_all, remove_type, no_tag_fits, more_values, serials, away, break_preview, refuse_all, lose_tags, straight_leaders, warn, unsure,
             breaks, no_pictures)}


# ---------------------------------------------------------------- the page in Node, Python beside it
BROWSER = r'''
window.matchMedia = () => ({matches: false, addEventListener() {}});
const animations = [];
El.prototype.getAnimations = function () { return []; };
El.prototype.animate = function (frames) { animations.push({element: this, frames}); return {cancel() {}}; };
document.getAnimations = () => [];
document.dispatchEvent = event => { document.on.filter(l => l.name === event.type).forEach(l => l.fn(event)); return true; };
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
const unanswered = method => sent(method).filter(m => !m.answered);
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
let model = null;                   // the last model the page was given
// Answers the oldest message that waits with what Python really says.
async function serve(method = "preview") {
  const message = waiting(method), reply = await python(message);
  if (method === "preview" && reply.ok) model = reply.result;
  await answer(message, reply.result, reply.ok ? null : reply.error);
  return reply;
}
const pictures = async () => { while (unanswered("thumbnail").length) await serve("thumbnail"); };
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
  dispatch(el, "click");
  dispatch(el, "change");
}
function choose(el, value) { moveFocus(el); el.value = value; dispatch(el, "change"); }
function type(el, value) { moveFocus(el); el.value = value; dispatch(el, "input"); }
const key = (el, name, more) => { moveFocus(el); keyboard = true;
  return dispatch(el, "keydown", Object.assign({key: name, shiftKey: false, ctrlKey: false, altKey: false, metaKey: false, repeat: false}, more)); };
function windowEvent(type, props) {
  const event = Object.assign({type, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; },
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

const run = () => $("btn-apply"), label = () => $("apply-label").textContent, note = () => $("action-note").textContent;
const state = () => $("tool-state").textContent;
const locked = el => el.getAttribute("aria-disabled") === "true";
const problem = () => $("foot").classList.contains("problem");
const shown = id => !$(id).hidden;
const asked = () => clone(last("preview").kwargs.state);
const words = id => $(id).hidden ? "" : $(id).textContent;

const list = () => $("type-list");
const options = () => $("type-space").querySelectorAll(".re-type").sort((a, b) => parseFloat(a.style.top) - parseFloat(b.style.top));
const heads = () => $("type-space").querySelectorAll(".re-head-row").map(h => h.textContent);
const option = label => options().find(o => o.getAttribute("aria-label").startsWith(label));
const labelOf = o => o.getAttribute("aria-label");
const activeOption = () => { const id = list().getAttribute("aria-activedescendant"); return id && $(id); };
const pictureOf = o => o.querySelector("img");

const cards = () => $("cards").children;
const cardNames = () => cards().map(c => c.querySelector(".re-card__name").textContent);
const card = name => cards().find(c => c.querySelector(".re-card__name").textContent === name);
const losses = c => c.querySelectorAll(".re-loss").map(l => l.querySelector("span").textContent);
const items = c => c.querySelectorAll(".re-values li").filter(li => !li.hidden).map(li => li.textContent);
const keeps = c => c.querySelector(".re-card__keeps") ? c.querySelector(".re-card__keeps").textContent : "";
const otherTags = c => c.querySelectorAll(".re-tags li").map(li => li.textContent);
const badge = c => c.querySelector(".re-badge") ? c.querySelector(".re-badge").textContent : "";
const about = () => $("about-all").hidden ? [] : $("about-all").querySelectorAll(".re-about__line").map(s => s.textContent);
const stays = () => $("left-groups").querySelectorAll(".re-stay").map(b => [b.querySelector(".re-stay__why").textContent,
  b.querySelectorAll("li").filter(li => !li.hidden).map(li => li.textContent)]);
const menus = () => $("tag-choices").children;
const menu = name => menus().find(m => m.querySelector("label").textContent === name);
const menuValue = name => menu(name).querySelector("select").value;
const menuOptions = name => menu(name).querySelector("select").children.map(o => o.textContent);
const reportText = () => $("result-list").textContent;
const older = () => $("old-side").textContent;
const newer = () => $("new-side").textContent;

// Motion off, so that nothing is on its way while the test looks.
const open = async () => { window.ToolMotion.toggle(); await flush(); await serve("init_data"); await serve(); };
const find = label => { type($("search"), label.split(" : ").join(" ")); tick(600); return option(label); };
const pick = async label => { let row = option(label); if (!row) row = find(label); assert.ok(row, "no type " + label); tap(row); await serve(); };
const replace = async () => { tap(run()); await serve("apply"); };
const CABINET = "Base Cabinet : 24 x 24", RED = "Task Chair : Red", DOOR = "Single Flush : 30 x 84";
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
        host.tried = _Tried()
        try:
            with tempfile.TemporaryDirectory(prefix="re-page-") as folder:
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

    def test_the_policy_allows_the_two_hosts_data_pictures_and_nothing_inline(self):
        for name in PROFILES:
            page = rendered(name)["tool.html"]
            policy = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', page).group(1)
            with self.subTest(profile=name):
                rules = dict(rule.strip().split(" ", 1) for rule in policy.split(";"))
                self.assertEqual(rules["default-src"], "'none'")
                self.assertEqual(rules["connect-src"], "'none'")
                self.assertRegex(rules["script-src"], r"^'self' https://[\w.-]+$")
                self.assertRegex(rules["style-src"], r"^'self' https://[\w.-]+$")
                self.assertRegex(rules["img-src"], r"^'self' data: https://[\w.-]+$")
                self.assertNotIn("unsafe", policy)
                self.assertNotRegex(page, r"<style|<script>| style=| on\w+=")
                values = template_values(profile(name), TOOL)
                self.assertLessEqual(set(re.findall(r"https://([\w.-]+)", page)), {values["assets_host"], values["tool_host"]})

    def test_the_page_uses_the_kits_parts_and_its_own_prefix(self):
        page = rendered()["tool.html"]
        for part in ('class="ws-header"', 'class="ws-wordmark"', 'class="ws-motion"', 'data-usage="one-time"', "ws-divider", "ws-actions", "ws-search", "ws-preview",
                     "/bridge.js", "/tool-ui.js", "/motion.js", "/workspace.css", 'role="listbox"'):
            self.assertIn(part, page)
        self.assertEqual(len(re.findall(r'<span class="ws-step__index" aria-hidden="true">', page)), 2)
        for selector in re.findall(r"^\.([\w-]+)", rendered()["tool.css"], flags=re.M):
            self.assertRegex(selector, r"^(re|ws)(-|$)")

    def test_the_page_knows_the_sentences_that_python_says(self):
        """It says some of them in another way over many elements, or tells by them what can be chosen."""
        python = "".join(render_template(TOOL, file, template_values(profile("bimxbert"), TOOL)) for file in ("rules.py", "reader.py", "writer.py"))
        page = rendered()["tool.js"]
        said = [sentence for name in ("VALUE_WHY", "OVER_MANY") for sentence in re.findall(r'^    "([^"]+)":', re.search(r"var " + name + r" = \{(.*?)\n  \};", page, re.S).group(1), re.M)]
        said += re.findall(r'(?:NO_FIT|BOUND|PINNED|UNSURE) = "([^"]+)"', page)
        self.assertEqual(len(said), 20)
        for sentence in said:
            self.assertIn('"' + sentence + '"', python)

    def test_nothing_is_built_from_markup_or_asked_with_a_native_box(self):
        self.assertNotRegex(rendered()["tool.js"], r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\b(confirm|alert|prompt)\(")
        self.assertNotRegex(rendered()["tool.js"], r"\b(const|let)\s|=>")
        self.assertTrue(rendered()["tool.js"].startswith('"use strict";'))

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

    def test_the_tones_of_the_losses_show_on_the_card(self):
        for name in PROFILES:
            tokens = profile(name).tokens
            card = tokens.color("color.surface.card")
            for tone in ("color.status.danger.fg", "color.status.warning.fg", "color.text.primary"):
                with self.subTest(profile=name, tone=tone):
                    self.assertGreaterEqual(contrast_ratio(tokens.color(tone), card), 3)

    def test_long_lists_scroll_and_a_low_narrow_window_keeps_a_slim_foot(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            narrow = css[css.index("@media (max-width: 760px) {"):]
            with self.subTest(profile=name):
                self.assertRegex(narrow, r"\.re-types \{[^}]*height: min\(360px, 60vh\);")
                self.assertRegex(narrow, r"\.re-list \{ max-height: 60vh; overflow: auto;")
                slim = css[css.index("@media (max-width: 760px) and (max-height: 560px)"):]
                self.assertRegex(slim, r"\.ws-actions \{ display: contents; \}")
                self.assertRegex(slim, r"\.re-buttons \{ position: sticky; bottom: 0;")
                self.assertRegex(slim, r"\.re-short \{ display: block;")

    @unittest.skipUnless(NODE, "Node required")
    def test_the_script_parses_for_both_profiles(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                result = subprocess.run([NODE, "--check", "-"], input=rendered(name)["tool.js"], capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(NODE, "Node required")
class FirstScreenTests(NodeCase):
    def test_what_was_picked_and_what_to_do(self):
        self.run_page(r'''
assert.ok(locked(run())); assert.equal(note(), "Reading the project…"); assert.ok($("main-body").inert); assert.equal(state(), "Reading the project…");
window.ToolMotion.toggle(); await flush();
assert.deepEqual(last("init_data").kwargs, {});
await serve("init_data");
assert.deepEqual(asked(), {type: "", pinned: false, tags: {}});
await serve();
assert.ok(!$("main-body").inert);
assert.match(older(), /4 elements of 2 types/); assert.match(older(), /1 x Single Flush : 36 x 84/); assert.match(older(), /3 x Task Chair : Black/);
assert.match(older(), /Doors.*Type Mark D1/); assert.match(older(), /Furniture.*Type Mark FRN-14/);
assert.match(newer(), /Not chosen yet/);
assert.ok(shown("about-first")); assert.match($("about-first").textContent, /^Choose the new type\./);
assert.ok(!shown("cards")); assert.ok(!shown("left")); assert.ok(!shown("step-settings")); assert.ok(!shown("btn-see")); assert.ok(!shown("result"));
assert.equal(note(), "Choose the type to put in their place.");
assert.ok(locked(run()) && !problem()); assert.equal(label(), "Replace"); assert.equal(state(), "Choose a type");
assert.equal($("type-count").textContent, "8 types");
assert.deepEqual(heads(), ["Casework", "Doors", "Furniture"]);
assert.deepEqual(options().map(labelOf).slice(0, 2), [CABINET + ", Casework, Type Mark CSW-03", "Hochschrank : 60 x 200 grün, Casework"]);
assert.deepEqual($("category").children.map(o => o.textContent), ["All categories", "Casework (2)", "Doors (2)", "Furniture (4)"]);
assert.equal(spoken.filter(w => w.startsWith("Ready.")).length, 1);
tap(run()); nothingWaits("apply");
''')

    def test_one_chair(self):
        self.run_page(r'''
await open();
assert.match(older(), /1 element/); assert.doesNotMatch(older(), /types/); assert.match(older(), /Task Chair : Black.*Furniture.*Type Mark FRN-14/);
assert.equal(note(), "Choose the type to put in its place.");
''', "one")

    def test_many_elements_and_four_hundred_types(self):
        self.run_page(r'''
await open();
assert.match(older(), /60 elements of 12 types/);
assert.equal($("old-side").querySelectorAll("li").filter(li => !li.hidden).length, 5);
const more = $("old-side").querySelector(".re-more");
assert.equal(more.textContent, "Show 7 more"); assert.equal(more.getAttribute("aria-expanded"), "false");
tap(more);
assert.equal($("old-side").querySelectorAll("li").filter(li => !li.hidden).length, 12);
assert.equal($("old-side").querySelector(".re-more").textContent, "Show fewer");
assert.equal(document.activeElement, $("old-side").querySelector(".re-more"), "the control keeps the keyboard");
assert.equal($("type-count").textContent, "366 types");
''', "many")

    def test_the_other_openings_start_alike(self):
        for query in ("left", "refuses", "fails", "loses"):
            with self.subTest(query=query):
                self.run_page(r'''
await open();
assert.match(older(), /4 elements of 2 types/); assert.ok(shown("about-first")); assert.equal(state(), "Choose a type");
''', query)


@unittest.skipUnless(NODE, "Node required")
class ListTests(NodeCase):
    def test_search_by_family_type_and_mark_and_the_category(self):
        self.run_page(r'''
await open();
type($("search"), "cabinet");
assert.deepEqual(options().map(labelOf), [CABINET + ", Casework, Type Mark CSW-03"]);
assert.equal($("type-count").textContent, "1 of 8 types");
await wait(200); type($("search"), "cabine"); await wait(500);
assert.equal(spoken.filter(w => w === "1 found").length, 1, "said once, when typing rests");
type($("search"), "csw-03"); assert.equal(options().length, 1);
type($("search"), "flush 84"); assert.equal(options().length, 2);
type($("search"), ""); choose($("category"), "Doors");
assert.deepEqual(heads(), ["Doors"]); assert.equal(options().length, 2); assert.equal($("type-count").textContent, "2 of 8 types");
type($("search"), "zebra");
assert.equal(options().length, 0); assert.ok(!shown("type-list")); assert.match(words("no-types"), /^No type matches\. Try fewer letters, or choose All categories\./);
type($("search"), ""); choose($("category"), "");
assert.ok(shown("type-list")); assert.equal(words("no-types"), "");
nothingWaits("preview");
''')

    def test_the_list_is_one_tab_stop_and_enter_chooses(self):
        self.run_page(r'''
await open();
assert.equal(list().tabIndex, 0); assert.ok(options().every(o => !o.hasAttribute("tabindex")));
moveFocus(list());
assert.equal(labelOf(activeOption()).split(",")[0], CABINET);
key(list(), "ArrowDown"); key(list(), "ArrowDown");
assert.equal(labelOf(activeOption()).split(",")[0], DOOR);
assert.ok(activeOption().classList.contains("re-type--active"));
nothingWaits("preview");
key(list(), "End"); assert.equal(labelOf(activeOption()).split(",")[0], "Task Chair : Red");
key(list(), "Home"); assert.equal(labelOf(activeOption()).split(",")[0], CABINET);
key(list(), "ArrowUp"); assert.equal(labelOf(activeOption()).split(",")[0], CABINET, "no further");
key(list(), "Enter", {repeat: true}); nothingWaits("preview");
key(list(), "Enter");
assert.equal(asked().type, options()[0].getAttribute("data-type"));
assert.equal(option(CABINET).getAttribute("aria-selected"), "true");
assert.equal(options().filter(o => o.getAttribute("aria-selected") === "true").length, 1);
await serve();
key(list(), "Enter"); nothingWaits("preview");
assert.equal(option(CABINET).getAttribute("aria-posinset"), "1"); assert.equal(option(CABINET).getAttribute("aria-setsize"), "8");
''')

    def test_four_hundred_types_draw_only_what_is_near_the_view(self):
        self.run_page(r'''
await open();
assert.ok(options().length < 20, options().length + " rows");
assert.equal($("type-space").style.height, 5 * 30 + 366 * 60 + "px");
moveFocus(list());
key(list(), "End");
assert.ok(list().scrollTop > 20000);
assert.ok(options().length < 20, options().length);
assert.equal(activeOption().getAttribute("aria-posinset"), "366");
key(list(), "PageUp"); assert.equal(activeOption().getAttribute("aria-posinset"), "361");
key(list(), "PageDown"); assert.equal(activeOption().getAttribute("aria-posinset"), "366");
dispatch(list(), "scroll"); assert.equal(activeOption().getAttribute("aria-posinset"), "366", "it is in view");
list().scrollTop = 6000; dispatch(list(), "scroll");
assert.ok(!activeOption(), "scrolled away from with the mouse");
const before = sent("preview").length;
key(list(), "Enter"); assert.equal(sent("preview").length, before, "nothing is chosen that can't be seen");
key(list(), "ArrowDown"); assert.ok(Math.abs(parseFloat(activeOption().style.top) - 6000) < 120, "it goes on from what is in view");
assert.ok(options().length < 22);
key(list(), "Home"); assert.equal(activeOption().getAttribute("aria-posinset"), "1");
''', "many")


@unittest.skipUnless(NODE, "Node required")
class PictureTests(NodeCase):
    def test_pictures_come_a_few_at_a_time_for_what_is_in_view(self):
        self.run_page(r'''
await open();
assert.equal(unanswered("thumbnail").length, 2, "a few at a time");
await pictures();
const asked_ = sent("thumbnail").map(m => m.kwargs.type);
assert.equal(new Set(asked_).size, asked_.length, "each type once");
const known = [...$("old-side").querySelectorAll(".re-pic"), ...options().slice(0, 6).map(o => o.querySelector(".re-pic"))].map(p => p.getAttribute("data-pic"));
assert.ok(asked_.every(id => known.includes(id) || options().some(o => o.getAttribute("data-type") === id)));
assert.ok(asked_.length < 20, asked_.length + " of 366 types");
const pics = options().slice(0, 6).map(o => o.querySelector(".re-pic"));
assert.ok(pics.some(p => p.querySelector("img") && p.querySelector("img").getAttribute("src").startsWith("data:image/png;base64,")));
assert.ok(pics.some(p => !p.querySelector("img") && p.classList.contains("re-pic--empty")), "one without a picture has a placeholder");
const before = sent("thumbnail").length;
list().scrollTop = 9000; dispatch(list(), "scroll");
assert.ok(sent("thumbnail").length > before);
await pictures();
list().scrollTop = 0; dispatch(list(), "scroll");
assert.equal(unanswered("thumbnail").length, 0, "kept, not asked again");
''', "many")

    def test_they_never_hold_up_a_preview(self):
        self.run_page(r'''
await open();
const before = sent("thumbnail").length;
assert.equal(unanswered("thumbnail").length, 2);
tap(option(CABINET));
assert.equal(unanswered("preview").length, 1, "sent at once");
await serve("thumbnail"); await serve("thumbnail");
assert.equal(sent("thumbnail").length, before, "no more while a preview is out");
await serve();
assert.ok(sent("thumbnail").length > before);
''')

    def test_a_picture_that_cannot_be_had_is_a_placeholder_and_is_not_asked_again_at_once(self):
        self.run_page(r'''
await control("no_pictures");
await open();
await pictures();
assert.ok(options().every(o => !o.querySelector("img")));
const before = sent("thumbnail").length;
list().scrollTop = 1; dispatch(list(), "scroll");
assert.equal(sent("thumbnail").length, before);
assert.deepEqual(reported(), []);
assert.equal(state(), "Choose a type");
''')


@unittest.skipUnless(NODE, "Node required")
class PreviewTests(NodeCase):
    def test_many_picked_types_are_one_line_once_a_type_is_chosen(self):
        self.run_page(r'''
await open();
assert.match(older(), /60 elements of 12 types/); assert.equal($("old-side").querySelectorAll("li").length, 12);
await pick("Armoire Casework : Type 1");
assert.match(older(), /60 elements of 12 types/); assert.equal($("old-side").querySelectorAll("li").length, 0, "the cards name them");
const show_ = $("old-side").querySelector("button");
assert.equal(show_.textContent, "Show them"); assert.equal(show_.getAttribute("aria-expanded"), "false");
tap(show_);
assert.equal($("old-side").querySelectorAll("li").filter(li => !li.hidden).length, 5);
assert.equal(document.activeElement, $("old-side").querySelector("button"));
''', "many")

    def test_a_new_category_replaces_and_says_what_is_lost(self):
        self.run_page(r'''
await open();
await pick(CABINET);
assert.match(older(), /4 elements of 2 types/); assert.doesNotMatch(older(), /Type Mark/, "one line says what becomes of them");
assert.match(newer(), new RegExp(CABINET + "Casework"));
assert.equal(words("mark-line"), "Type Marks D1 and FRN-14 become CSW-03.");
assert.deepEqual(cardNames(), ["1 x Single Flush : 36 x 84", "2 x Task Chair : Black"]);
assert.deepEqual(about(), ["A new one takes the place of each. The old ones are deleted.",
  "What a view hides or colors on the old ones alone doesn't come along, and what was placed on them loses its host."]);
assert.equal(badge(cards()[0]), "", "one way, said once");
const door = card("1 x Single Flush : 36 x 84"), chairs = card("2 x Task Chair : Black");
assert.deepEqual(losses(door), ["1 tag is lost: Door Tag : Door. This tag can't be on the new category.",
  "It is in or on a wall now. The new one stands free, and an opening that it made closes."]);
assert.equal(keeps(door), "Place and rotation come along.");
assert.deepEqual(losses(chairs), ["Deletes 1 dimension with them.", "1 tag is lost: Furniture Tag : Mark. This tag can't be on the new category.",
  "A value that doesn't come along:"]);
assert.deepEqual(items(chairs), ["Swivel: 1, on 1 of the 2 (another kind of value there)"]);
assert.equal(keeps(chairs), "Place, rotation and 1 tag come along.");
assert.deepEqual(otherTags(chairs), ["1 tag stays on its other elements, not on the new one: Furniture Tag : Mark."]);
assert.deepEqual(stays(), [["It is pinned.", ["1 x Task Chair : Black"]]]);
assert.equal(label(), "Replace 3 elements"); assert.ok(!locked(run()));
assert.equal(note(), "Replaces 3 elements with " + CABINET + ". 1 stays as it is. Deletes 1 dimension and 2 tags. Swivel is lost. One Undo takes it all back.");
assert.equal(state(), "Nothing replaced yet");
assert.equal($("short-note").textContent, "Deletes 1 dimension and 2 tags. Swivel is lost.");
''')

    def test_one_that_hangs_head_down_with_pipes_on_it(self):
        self.run_page(r'''
await open();
await pick(CABINET);
const [only] = cards();
assert.deepEqual(losses(only), ["Deletes 2 nested families and 1 dimension segment with it.", "1 tag is lost: Furniture Tag : Mark. This tag can't be on the new category.",
  "It hangs upside down now. The new one stands upright.", "It is connected to pipes, ducts or circuits. The new one isn't."]);
assert.match(note(), /Deletes 2 nested families, 1 dimension segment and 1 tag\./);
''', "hangs")

    def test_the_type_of_the_same_category_is_changed_and_another_one_is_replaced(self):
        self.run_page(r'''
await open();
await pick(RED);
assert.deepEqual(cardNames(), ["1 x Single Flush : 36 x 84", "2 x Task Chair : Black"]);
assert.deepEqual(about(), ["What a view hides or colors on the old one alone doesn't come along, and what was placed on it loses its host."], "two ways are said on their cards");
assert.equal(badge(cards()[0]), "Replaced"); assert.equal(badge(cards()[1]), "Changed");
assert.equal(cards()[1].querySelector(".re-card__way").textContent, "Revit changes the type. The elements stay.");
assert.equal(keeps(cards()[1]), "Place, tags and dimensions stay.");
assert.equal(words("mark-line"), "Type Marks D1 and FRN-14 become FRN-15.");
assert.equal(note(), "Changes 2 elements and replaces 1 with " + RED + ". 1 stays as it is. Deletes 1 tag. One Undo takes it all back.");
''')

    def test_a_chair_only_changes(self):
        self.run_page(r'''
await open();
await pick(RED);
assert.deepEqual(cardNames(), ["1 x Task Chair : Black"]);
assert.deepEqual(about(), ["Revit changes the type. The element stays."]);
assert.equal(keeps(cards()[0]), "Place, tags and dimensions stay.");
assert.equal(note(), "Changes 1 element to " + RED + ". One Undo takes it all back.");
assert.equal($("short-note").textContent, "Only the type changes.");
assert.equal(label(), "Replace 1 element");
''', "one")

    def test_what_all_cards_lose_alike_is_said_once_and_long_lists_fold(self):
        self.run_page(r'''
await open();
await pick("Armoire Casework : Type 1");
assert.ok(about().includes("On each card below:"), about());
assert.ok($("about-all").querySelector(".re-loss"), "the value that every one loses is above");
assert.ok(cards().every(c => !losses(c).some(l => /doesn't come along/.test(l))), "and not on each card");
assert.match(note(), /Finish is lost on \d+ elements\./);
const several = cards().map(losses).flat().filter(l => /^\d+ tags are lost/.test(l));
assert.ok(several.length); assert.ok(several.every(l => !/\(\d+\)/.test(l)), "the number is said once");
const fine = cards()[cards().length - 1];
assert.match(fine.querySelector(".re-card__name").textContent, /^\d other types lose nothing else$/, "the cards that would say nothing are one");
assert.ok(fine.querySelectorAll("li").every(li => /^\d x /.test(li.textContent)));
assert.equal(cards().slice(0, -1).filter(c => !losses(c).length && !otherTags(c).length).length, 0);
assert.ok(cards().every(c => c.querySelector(".re-card__name")));
''', "many")

    def test_values_fold_after_five_and_stay_open_when_painted_again(self):
        self.run_page(r'''
await control("more_values", 7);
await open();
await pick(CABINET);
const chairs = () => card("2 x Task Chair : Black");
assert.ok(losses(chairs()).includes("Values that don't come along:"));
assert.match(note(), /8 values are lost\./);
const all = () => chairs().querySelectorAll(".re-values").map(v => v.children.length).reduce((a, b) => Math.max(a, b));
assert.equal(all(), 8);
assert.equal(items(chairs()).filter(i => i.startsWith("Extra")).length, 5);
assert.equal(items(chairs())[0], "Extra 1: Yes", "the value is said once for both chairs");
const more = () => chairs().querySelector(".re-more");
assert.equal(more().textContent, "Show 3 more");
tap(more());
assert.equal(items(chairs()).filter(i => i.startsWith("Extra")).length, 7);
assert.equal(document.activeElement, more());
tap($("pinned")); await serve();
assert.equal(items(card("3 x Task Chair : Black")).filter(i => i.startsWith("Extra")).length, 7, "it stays open");
''')

    def test_many_values_of_one_parameter_are_shown_five_and_counted(self):
        self.run_page(r'''
await control("serials");
await open();
await pick(CABINET);
assert.match($("cards").textContent + $("about-all").textContent, /Serial: S\d+, S\d+, S\d+, S\d+, S\d+ and \d+ more/);
''', "many")

    def test_those_that_stay_come_last_by_reason_and_fold(self):
        self.run_page(r'''
await control("pin_all");
await open();
await pick(CABINET);
const pinned = stays().find(s => s[0] === "They are pinned.");
assert.equal(pinned[1].length, 5);
const more = $("left-groups").querySelector(".re-more");
assert.match(more.textContent, /^Show \d+ more$/);
tap(more);
assert.ok(stays().find(s => s[0] === "They are pinned.")[1].length > 5);
assert.equal(document.activeElement, $("left-groups").querySelector(".re-more"));
const go = $("left-groups").querySelectorAll("button").find(b => /Replace pinned ones/.test(b.textContent));
tap(go);
assert.equal(document.activeElement, $("pinned"));
assert.ok(shown("about-first") === false);
assert.equal(label(), "Replace");
assert.ok(locked(run()));
assert.equal(note(), "None of them can get this type. The reasons are listed.");
assert.equal(state(), "Nothing to replace");
''', "many")

    def test_a_group_that_is_left_for_another_reason(self):
        self.run_page(r'''
await open();
await pick(CABINET);
assert.deepEqual(stays(), [["It is in a group. Edit the group, or ungroup it first.", ["1 x Task Chair : Black"]],
  ["It is in an assembly. Take it out first.", ["1 x Task Chair : Black"]], ["It is pinned.", ["1 x Task Chair : Black"]]]);
assert.equal(label(), "Replace 1 element");
''', "left")

    def test_type_names_with_inches_do_not_break_the_page(self):
        self.run_page(r'''
await control("quoted", 'Black 24" x 30"');
await open();
await pick(CABINET);
assert.match(cardNames().join(), /Black 24" x 30"/);
tap($("cards").querySelector(".re-other"));
assert.deepEqual(reported(), []);
''', "one")


@unittest.skipUnless(NODE, "Node required")
class SettingTests(NodeCase):
    def test_pinned_ones_too(self):
        self.run_page(r'''
await open();
await pick(CABINET);
assert.ok(shown("step-settings")); assert.ok(shown("pinned-row")); assert.ok(!$("pinned").checked);
assert.equal($("pinned-note").textContent, "1 of the picked elements is pinned. It stays as it is.");
tap($("pinned"));
assert.equal(asked().pinned, true);
await serve();
assert.equal(label(), "Replace 4 elements"); assert.equal(stays().length, 0);
assert.ok(shown("pinned-row"), "it can be unchecked again"); assert.ok($("pinned").checked);
assert.equal($("pinned-note").textContent, "1 of the picked elements is pinned. It is pinned again afterwards.");
assert.equal($("settled-words").textContent, "Pinned ones are replaced, too.");
tap($("pinned")); await serve();
assert.equal(label(), "Replace 3 elements"); assert.ok(!shown("settled"));
''')

    def test_nothing_pinned_no_switch(self):
        self.run_page(r'''
await open();
await pick(RED);
assert.ok(!shown("pinned-row")); assert.ok(!shown("step-settings"));
''', "one")

    def test_tag_types_can_be_chosen_and_are_kept(self):
        self.run_page(r'''
await open();
await pick(CABINET);
assert.deepEqual(menus().map(m => m.querySelector("label").textContent), ["Door Tag : Door", "Furniture Tag : Mark"]);
assert.equal(menu("Door Tag : Door").querySelector("p").textContent, "1 tag can't be on the new category. Use:");
assert.deepEqual(menuOptions("Door Tag : Door"), ["No tag (it is deleted)", "Any Tag : Type Mark, any", "Casework Tag : Type Mark"]);
assert.equal(menuValue("Door Tag : Door"), "");
const wanted = menu("Door Tag : Door").querySelector("select").children[1].value;
choose(menu("Door Tag : Door").querySelector("select"), wanted);
assert.equal(Object.values(asked().tags)[0], wanted);
await serve();
assert.ok(menu("Door Tag : Door"), "it stays while a type is chosen for it");
assert.equal(menuValue("Door Tag : Door"), wanted);
assert.equal(document.activeElement, menu("Door Tag : Door").querySelector("select"));
assert.deepEqual(otherTags(card("1 x Single Flush : 36 x 84")), ["1 tag gets another type: Door Tag : Door becomes Any Tag : Type Mark, any."]);
assert.doesNotMatch(losses(card("1 x Single Flush : 36 x 84")).join(), /Door Tag/);
assert.match(note(), /Deletes 1 dimension and 1 tag\./);
assert.equal($("settled-words").textContent, "Tag type Door Tag : Door becomes Any Tag : Type Mark, any.");
assert.match(note(), /3 elements/);
await pick("Hochschrank : 60 x 200 grün");
assert.deepEqual(Object.values(asked().tags), [wanted], "a multi-category tag fits there, too");
assert.equal(menuValue("Door Tag : Door"), wanted);
''')

    def test_a_choice_that_the_new_type_cannot_take_waits_for_the_next(self):
        self.run_page(r'''
await open();
await pick(CABINET);
const casework = menu("Door Tag : Door").querySelector("select").children[2].value;
choose(menu("Door Tag : Door").querySelector("select"), casework); await serve();
choose(menu("Furniture Tag : Mark").querySelector("select"), casework); await serve();
const before = sent("preview").length;
await pick(RED);
assert.equal(sent("preview").length, before + 1);
assert.deepEqual(menus().map(m => m.querySelector("label").textContent), ["Door Tag : Door"], "the chairs keep their tags, so there is nothing to choose for those");
assert.match($("cards").textContent, /1 tag is lost: Door Tag : Door/);
assert.equal(menuValue("Door Tag : Door"), "");
assert.doesNotMatch($("cards").textContent, /becomes/);
assert.equal($("settled-words").textContent, "");
await pick(CABINET);
assert.equal(menuValue("Door Tag : Door"), casework, "what was chosen for this one is still chosen");
assert.doesNotMatch(losses(card("1 x Single Flush : 36 x 84")).join(), /Door Tag/);
''')

    def test_no_tag_type_to_offer_means_no_menu(self):
        self.run_page(r'''
await control("no_tag_fits");
await open();
await pick(CABINET);
assert.equal(menus().length, 0);
assert.ok(!$("cards").querySelector(".re-other"));
''', "one")


@unittest.skipUnless(NODE, "Node required")
class WaitingTests(NodeCase):
    def test_a_slow_look_says_so_after_400_ms_and_shows_nothing_of_another_type(self):
        self.run_page(r'''
await open();
await pick(CABINET);
tap(option(RED));
assert.ok(!shown("cards"), "the cards of the other type are gone at once");
assert.match(newer(), new RegExp(RED)); assert.equal(words("mark-line"), "");
assert.ok(locked(run())); assert.equal(label(), "Replace");
assert.equal(words("looking"), "");
await wait(400);
assert.equal(words("looking"), "Looking at " + RED + " in Revit…");
assert.equal(note(), "Looking at " + RED + " in Revit…"); assert.equal(state(), "Looking at the type…");
assert.ok(!$("main-body").inert, "the list stays usable");
tap(run()); nothingWaits("apply");
assert.equal(note(), "Revit is still looking at " + RED + ". Press the button when it has.");
await serve();
assert.equal(words("looking"), ""); assert.ok(shown("cards"));
assert.equal(note(), "Check what happens, then press the button again. " + "Changes 2 elements and replaces 1 with " + RED + ". 1 stays as it is. Deletes 1 tag. One Undo takes it all back.");
nothingWaits("apply");
''')

    def test_only_the_last_answer_counts(self):
        self.run_page(r'''
await open();
tap(option(CABINET));
tap(option(RED));
assert.equal(unanswered("preview").length, 2);
await serve();
assert.ok(!shown("cards"), "the answer for the first type is not shown");
assert.ok(locked(run()));
await serve();
assert.match(note(), new RegExp(RED)); assert.ok(!locked(run()));
''')

    def test_a_failed_preview_can_be_tried_again(self):
        self.run_page(r'''
await open();
await control("break_preview", true);
await pick(CABINET);
assert.equal(label(), "Try again"); assert.ok(!locked(run())); assert.ok(problem());
assert.equal(note(), "Not now. Press Try again.");
assert.equal(words("preview-problem"), "Revit could not show what happens. Not now.");
assert.ok(!shown("cards")); assert.equal(state(), "Preview failed");
assert.ok(spoken.includes("Not now. Press Try again."));
assert.deepEqual(reported(), ["preview failed: Not now."]);
await control("break_preview", false);
tap(run()); nothingWaits("apply");
await serve();
assert.equal(label(), "Replace 3 elements"); assert.equal(words("preview-problem"), "");
''')

    def test_the_same_type_again_tries_a_failed_look_once_more(self):
        self.run_page(r'''
await open();
await control("break_preview", true);
await pick(CABINET);
await control("break_preview", false);
await pick(CABINET);
assert.equal(label(), "Replace 3 elements"); assert.ok(!problem());
''')

    def test_a_slow_look_is_said(self):
        self.run_page(r'''
await open();
tap(option(CABINET)); await wait(500);
assert.equal(spoken[spoken.length - 1], "Looking at " + CABINET + " in Revit…");
await serve();
''')

    def test_what_the_user_is_at_stays_in_place_when_the_page_grows_above_it(self):
        self.run_page(r'''
const moves = [];
window.scrollBy = (x, y) => moves.push(y);
await open();
$("type-list").getBoundingClientRect = () => ({top: 100 + 40 * cards().length, width: 300, height: 300});
find(CABINET); moveFocus(list()); key(list(), "Enter"); await serve();
assert.deepEqual(moves, [80], "two cards above the list");
moves.length = 0;
tap($("btn-see"));
let grown = 0;
$("list").getBoundingClientRect = () => ({top: 10 * grown++, width: 300, height: 300});
comeBack(); await serve();
assert.deepEqual(moves, [], "somebody who reads the preview isn't moved");
''', before='window.matchMedia = query => ({matches: query === "(max-width: 760px)", addEventListener() {}});')

    def test_a_first_read_that_fails(self):
        self.run_page(r'''
await control("away", true);
window.ToolMotion.toggle(); await flush();
await serve("init_data");
assert.match(note(), /^Another project is active in Revit\./); assert.equal(label(), "Try again"); assert.ok(problem());
assert.match(words("preview-problem"), /^The project can't be read\. Another project/);
await control("away", false);
tap(run()); await serve("init_data"); await serve();
assert.match(older(), /4 elements/); assert.equal(words("preview-problem"), "");
''')

    def test_a_type_that_is_gone_is_dropped(self):
        self.run_page(r'''
await open();
await pick(CABINET);
await control("remove_type", "24 x 24");
comeBack(); await serve();
await serve("init_data"); await serve();
assert.equal(words("gone"), "The type that you chose is no longer in the project.");
assert.ok(!option(CABINET)); assert.match(newer(), /Not chosen yet/);
''')


@unittest.skipUnless(NODE, "Node required")
class RunTests(NodeCase):
    def test_a_run_reports_and_reads_the_new_elements(self):
        self.run_page(r'''
await open();
await pick(CABINET);
const revision = model.revision;
tap(run());
assert.deepEqual(last("apply").kwargs, {revision});
assert.ok($("main-body").inert); assert.ok(locked(run())); assert.ok(locked($("btn-close"))); assert.equal(state(), "Replacing in Revit…");
tap(run()); assert.equal(sent("apply").length, 1, "once");
await serve("apply");
assert.ok(!$("main-body").inert); assert.ok(shown("result"));
assert.equal($("result-title").textContent, "Done"); assert.equal($("result-summary").textContent, "Replaced 3 elements.");
assert.equal($("result-where").textContent, "They are selected in Revit.");
assert.equal(document.activeElement, $("list"), "a clean run takes the focus to the preview, not to the button");
await serve("init_data");
assert.deepEqual(asked(), {type: "", pinned: false, tags: {}}, "no type is chosen any more");
await serve();
assert.match(older(), /4 elements of 2 types/); assert.match(older(), /3 x Base Cabinet : 24 x 24/);
assert.equal(state(), "Replaced"); assert.ok(locked(run()));
assert.equal(note(), "Choose the type to put in their place.");
assert.equal(words("about-first"), "These are the picked elements as they are now. Choose another type for them, or close this window and pick others.");
assert.ok(!shown("btn-goto"));
await pick(RED);
assert.equal($("result-title").textContent, "Last run", "it isn't about what is shown now");
tap($("btn-copy")); await flush();
assert.match(spoken[spoken.length - 1], /report/i);
tap($("btn-dismiss")); assert.ok(!shown("result")); assert.equal(document.activeElement, $("search"));
''')

    def test_in_one_column_the_report_takes_the_focus(self):
        self.run_page(r'''
await open();
assert.ok($("main-body").children[0].classList.contains("ws-preview"), "the preview is first in one column");
await pick(CABINET);
tap($("btn-see")); assert.equal(document.activeElement, $("list"));
await replace();
assert.equal(document.activeElement, $("result"));
''', before='window.matchMedia = query => ({matches: query === "(max-width: 760px)", addEventListener() {}});')

    def test_a_partial_run_names_what_stayed_and_does_not_invite_the_same_press(self):
        self.run_page(r'''
await open();
await pick(CABINET);
await replace();
assert.equal($("result-title").textContent, "Done, but not all of it");
assert.equal($("result-summary").textContent, "Replaced 2 of 3 elements.");
assert.match(reportText(), /Stayed as they were.*Task Chair : Black.*The element can't be deleted\./);
assert.equal(document.activeElement, $("result"));
assert.equal(document.body.getAttribute("data-state"), "partial");
await serve("init_data"); await serve();
assert.ok(locked(run())); assert.equal(state(), "Partly replaced");
assert.equal(note(), "1 element stayed as it was. The report says why. Choose the type to put in their place.");
assert.ok(shown("btn-goto")); tap($("btn-goto")); assert.equal(document.activeElement, $("result"));
const find = $("result-list").querySelectorAll("button").find(b => b.textContent === "Select it in Revit");
tap(find); assert.equal(last("select").kwargs.ids.length, 1);
await serve("select");
assert.equal(spoken[spoken.length - 1], "1 element selected in Revit."); assert.equal(find.textContent, "Selected");
assert.equal(document.activeElement, find);
''', "refuses")

    def test_a_refused_run(self):
        self.run_page(r'''
await open();
await pick(CABINET);
await replace();
assert.equal($("result-title").textContent, "Nothing was replaced");
assert.equal($("result-summary").textContent, "Revit refused to replace them.");
assert.equal($("result-where").textContent, "The picked elements are as they were.");
assert.match(reportText(), /2 x Task Chair : Black.*The element can't be deleted\./);
assert.equal(document.activeElement, $("result"));
await serve("init_data"); await serve();
assert.equal(state(), "Not replaced"); assert.ok(locked(run()));
''', "fails")

    def test_values_that_did_not_come_along(self):
        self.run_page(r'''
await open();
await pick(CABINET);
await replace();
assert.equal($("result-title").textContent, "Done, but something didn't come along");
assert.match(spoken.join(" "), /Replaced 3 elements\. They are selected in Revit\. 3 values didn't come along\./);
assert.match(reportText(), /Values that didn't come along.*Mark, on 3 elements/);
await serve("init_data"); await serve();
assert.match(note(), /^Not all of it came along\. The report says what\. Choose/);
''', "loses")

    def test_tags_that_are_gone_and_revits_warnings(self):
        self.run_page(r'''
await control("lose_tags"); await control("warn");
await open();
await pick(RED);
await replace();
assert.match(reportText(), /Revit also says.*Revit warns: Highlighted elements overlap\./);
assert.doesNotMatch(reportText(), /Tags that are gone/, "a changed element keeps its tags");
await serve("init_data"); await serve();
''', "one")

    def test_leaders_that_run_another_way(self):
        self.run_page(r'''
await control("straight_leaders");
await open();
await pick(CABINET);
await replace();
assert.equal($("result-title").textContent, "Done, but something is different now");
assert.match(reportText(), /What else is different.*The leader of a tag runs another way now\./);
assert.doesNotMatch(reportText(), /Tags that are gone/);
await serve("init_data"); await serve();
''')

    def test_tags_that_are_gone_are_counted_per_element(self):
        self.run_page(r'''
await control("lose_tags");
await open();
await pick(CABINET);
await replace();
assert.match(reportText(), /Tags that are gone.*1 tag of Task Chair : Black/);
assert.match(spoken.join(" "), /1 tag is gone\./);
await serve("init_data"); await serve();
''')

    def test_a_report_folds_and_opens_in_place(self):
        self.run_page(r'''
await control("refuse_all");
await open();
await pick("Armoire Casework : Type 1");
await replace();
const items_ = () => $("result-list").querySelectorAll("li");
assert.ok(items_().filter(li => li.hidden).length > 0);
const more = $("result-list").querySelector(".re-more");
tap(more);
assert.equal(items_().filter(li => li.hidden).length, 0);
assert.equal(document.activeElement, $("result-list").querySelector(".re-more"));
await serve("init_data"); await serve();
''', "many")

    def test_a_changed_project_is_not_an_error(self):
        self.run_page(r'''
await open();
await pick(CABINET);
await control("dimension", 0);
await replace();
assert.equal($("result-title").textContent, "Nothing was replaced");
assert.match($("result-summary").textContent, /^The project changed since the preview\./);
assert.match(reportText(), /What is different.*Task Chair : Black.*Something is different about what is deleted with it\./);
assert.equal(document.activeElement, $("result")); assert.ok(!problem()); assert.equal(document.body.getAttribute("data-state"), "ready");
await serve("init_data");
assert.ok(asked() === undefined || asked().type !== "", "the type stays chosen");
await serve();
assert.match($("cards").textContent, /Deletes 2 dimensions with them\./);
assert.equal(state(), "Project changed"); assert.ok(!locked(run()));
''')

    def test_a_run_that_raises(self):
        self.run_page(r'''
await control("breaks");
await open();
await pick(CABINET);
await replace();
assert.equal($("result-title").textContent, "Nothing was replaced");
assert.equal($("result-summary").textContent, "Revit stopped in the middle.");
assert.equal(document.activeElement, $("result"));
assert.equal(document.body.getAttribute("data-state"), "failure");
await serve("init_data"); await serve();
assert.match(note(), /^Pressing again tries the same change\. /);
''')

    def test_a_change_that_revit_cannot_confirm(self):
        self.run_page(r'''
await control("unsure");
await open();
await pick(CABINET);
await replace();
assert.equal($("result-title").textContent, "Check the project");
assert.equal($("result-summary").textContent, "The change may be partly there.");
assert.match($("result-where").textContent, /One Undo takes the change back\./);
assert.match(reportText(), /did not confirm/);
await serve("init_data"); await serve();
''')


@unittest.skipUnless(NODE, "Node required")
class WindowTests(NodeCase):
    def test_elements_that_are_gone_are_counted(self):
        self.run_page(r'''
await control("gone", 0);
await open();
assert.equal(words("gone"), "1 of the 4 picked elements is no longer there.");
assert.ok(spoken.includes("1 of the 4 picked elements is no longer there."));
await control("gone", 1);
await pick(CABINET);
await serve("init_data"); await serve();
assert.equal(words("gone"), "2 of the 4 picked elements are no longer there.");
assert.equal(label(), "Replace 1 element");
''')

    def test_all_of_them_gone(self):
        self.run_page(r'''
await control("gone_all");
await open();
assert.equal(note(), "The picked elements are no longer there. Close this window and pick again.");
assert.ok(problem()); assert.ok(locked(run())); assert.equal(state(), "Nothing to replace");
assert.match(older(), /No elements/); assert.ok(!shown("about-first"));
''')

    def test_focus_back_from_revit_checks_and_reads_again_when_something_differs(self):
        self.run_page(r'''
await open();
await pick(CABINET);
const before = sent("preview").length;
windowEvent("focus"); assert.equal(sent("preview").length, before, "it never left");
const said = note(), button = label();
comeBack(); assert.equal(sent("preview").length, before + 1);
assert.equal(note(), said); assert.equal(label(), button, "nothing flickers while the same is checked");
await serve(); nothingWaits("init_data");
await control("set_mark", 0, "77");
await control("dimension", 0);
comeBack(); await serve();
await serve("init_data"); await serve();
assert.match($("cards").textContent, /Deletes 2 dimensions with them\./);
''')

    def test_focus_back_without_a_type_reads_again(self):
        self.run_page(r'''
await open();
await control("gone", 0);
comeBack(); await serve("init_data"); await serve();
assert.match(older(), /3 elements of 2 types/);
assert.equal(words("gone"), "1 of the 4 picked elements is no longer there.");
''')

    def test_the_first_press_after_coming_back_runs_when_nothing_differs(self):
        self.run_page(r'''
await open();
await pick(CABINET);
comeBack();
tap(run()); nothingWaits("apply");
assert.equal(note(), "Checking the project, then replacing…");
await serve();
assert.equal(unanswered("apply").length, 1);
await serve("apply"); await serve("init_data"); await serve();
''')

    def test_a_press_after_coming_back_waits_when_something_differs(self):
        self.run_page(r'''
await open();
await pick(CABINET);
await control("dimension", 0);
comeBack(); tap(run()); await serve();
await serve("init_data"); await serve();
nothingWaits("apply");
assert.match(note(), /^Check what happens, then press the button again\./);
''')

    def test_escape_closes_what_is_open_first(self):
        self.run_page(r'''
await open();
type($("search"), "desk");
moveFocus($("search"));
assert.ok(escape().defaultPrevented);
assert.equal($("search").value, ""); assert.equal(options().length, 8); nothingWaits("close_window");
await pick(CABINET);
await replace(); await serve("init_data"); await serve();
moveFocus($("btn-copy"));
escape(); assert.ok(!shown("result")); nothingWaits("close_window");
escape(); assert.equal(sent("close_window").length, 1);
''')

    def test_close_and_the_close_box(self):
        self.run_page(r'''
await open();
tap($("btn-close")); assert.equal(sent("close_window").length, 1);
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 2);
await pick(CABINET);
tap(run());
windowEvent(NS + ":close-request", {cancelable: true}); tap($("btn-close")); escape();
assert.equal(sent("close_window").length, 2, "not while Revit works");
await serve("apply");
''')

    def test_a_broken_page_stops(self):
        self.run_page(r'''
await open();
await pick(CABINET);
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.equal(state(), "Stopped"); assert.ok($("main-body").inert); assert.ok(locked(run()));
assert.equal(document.activeElement, $("btn-close")); assert.match(note(), /^The page stopped working/);
assert.equal(spoken[spoken.length - 1], note()); assert.ok(reported().includes("boom"));
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 1);
tap(run()); nothingWaits("apply");
''')

    def test_a_page_that_breaks_while_revit_works_still_says_what_revit_did(self):
        self.run_page(r'''
await open();
await pick(CABINET);
tap(run());
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.match(note(), /while Revit was replacing\. Check the project/);
await serve("apply");
assert.match(note(), /^The page stopped working\. Replaced 3 elements\. One Undo takes it all back\./);
nothingWaits("init_data");
''')

    def test_outside_revit_it_says_so(self):
        self.run_page(r'''
assert.match(note(), /^This window needs Revit\./); assert.equal(state(), "Stopped");
''', before="delete window.chrome.webview; window.chrome = {};")

    def test_motion_slides_the_chosen_picture_only_when_it_is_on(self):
        self.run_page(r'''
await flush(); await serve("init_data"); await serve();
assert.equal(animations.length, 0);
tap(option(CABINET));
assert.equal(animations.length, 1);
assert.ok(animations[0].element.classList.contains("re-pic")); assert.match(animations[0].frames[0].transform, /translateX\(-/);
await serve();
comeBack(); await serve();
assert.equal(animations.length, 1, "nothing moves for any other reason");
window.ToolMotion.toggle();
await pick(RED);
assert.equal(animations.length, 1);
''')

    def test_the_second_firm_runs_the_same_page(self):
        self.run_page(r'''
await open();
await pick(CABINET);
await replace();
assert.equal($("result-title").textContent, "Done");
''', name="quillmoor")


if __name__ == "__main__":
    unittest.main()
