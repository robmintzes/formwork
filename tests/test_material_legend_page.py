"""Material Legend's page: the generated HTML and scripts over a stand-in document, talking to the web kit's own bridge. The page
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

from formwork_engine.adapters.material_legend import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from formwork_engine.tokens import contrast_ratio
from tests.support import revit_legends
from tests.support.material_legend import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "fill-pattern.js", "tool.js")
NODE = shutil.which("node")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- what somebody does in Revit meanwhile
def _script():
    return sys.modules["legend_script"]


def _named(host, name):
    return revit_legends.named(host.doc, name)


def _changed(host):
    host.window.snapshot = None         # as Revit's DocumentChanged does


def repaint(host, name, color):
    _named(host, name).look((None, (0, 0, 0)), (_named(host, "<Solid fill>"), tuple(color)))
    _changed(host)


def rename(host, old, new):
    _named(host, old)._name = new
    _changed(host)


def edit(host, label, words):
    """Somebody types over a label in Revit."""
    [note] = [each for each in host.doc.all() if isinstance(each, revit_legends.TextNote) and each._text == label]
    note._text = words
    _changed(host)


def swap(host, one, two):
    """The project was synchronized, and two new elements have each other's ids now."""
    one, two = _named(host, one), _named(host, two)
    one.Id, two.Id = two.Id, one.Id
    host.doc.elements[one.Id.Value], host.doc.elements[two.Id.Value] = one, two
    _changed(host)


def keep_scale(host):
    host.doc.keeps_scale = True


def delete(host, name):
    host.doc.elements.pop(_named(host, name).Id.Value)
    _changed(host)


def add_materials(host, number):
    solid = _named(host, "<Solid fill>")
    for each in range(number):
        revit_legends.Material(host.doc, "ZZ-{:03d}".format(each), bg=(solid, (200, 100, 50)), mark="ZZ-{:03d}".format(each),
                               description="Extra {:03d}".format(each))
    _changed(host)


def break_pattern(host, name):
    _named(host, name).breaks = True
    _changed(host)


def refuses(host):
    host.doc.swatches_shift = revit_legends.XYZ(0.5, 0, 0)


def no_legend_to_copy(host):
    _named(host, "Door types").can_copy = False
    _changed(host)


def place_fails(host):
    host.ui.points = [_script().InvalidOperationException("No work plane.")]


def away(host, yes):
    revit = _script().revit
    if yes:
        host.was = revit.doc
        revit.doc = None
    else:
        revit.doc = host.was


CONTROLS = {function.__name__: function for function in
            (repaint, rename, edit, swap, keep_scale, delete, add_materials, break_pattern, refuses, no_legend_to_copy, place_fails, away)}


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
const asked = () => clone(last("preview").kwargs.state);

const materialItems = () => $("material-list").children;
const listed = () => materialItems().filter(li => !li.hidden).map(li => li.querySelector(".ml-material__name").textContent);
const itemOf = name => materialItems().find(li => li.querySelector(".ml-material__name").textContent === name);
const mat = name => itemOf(name).querySelector("input");
const rows = () => $("label-list").children;
const field = row => row.querySelector(".ml-label__input");
const labels = () => rows().map(row => field(row).value);
const rowNames = () => rows().map(row => row.querySelector(".ml-label__name").textContent);
const part = (row, name) => row.querySelector(".ml-icon--" + name);
const twice = row => { const p = row.querySelector(".ml-label__problem"); return p.hidden ? "" : p.textContent; };
const prows = () => $("preview-rows").children;
const pills = () => prows().map(row => row.querySelector(".ml-pill").textContent);
const previewLabels = () => prows().map(row => row.querySelector(".ml-prow__label").textContent);
const notesOf = row => row.querySelector(".ml-prow__notes").children.map(li => li.textContent);
const swatchOf = row => row.querySelector(".ml-swatch");
const dialog = () => document.querySelector(".ws-dialog");
const dialogButtons = () => dialog().querySelectorAll("button");
const viewOptions = () => $("view").querySelectorAll("option");
const viewId = name => viewOptions().find(o => o.textContent.startsWith(name)).value;
const pickMode = async name => { assert.notEqual($("mode-types").checked, name === "types"); tap($("mode-types")); await serve(); };
const SCALE = "Swatches at printed size. Labels and spacing are not to scale, and a label prints beside the middle of its swatch. Line weights are not shown.";
const EMPTY = "Check materials to see the legend here. To update a legend that this tool drew, choose its view.";
const pickView = async value => { choose($("view"), value); };

// Motion off, so that nothing is on its way while the test looks.
const open = async () => { window.ToolMotion.toggle(); await flush(); await serve("init_data"); await serve(); };
const check = async (...names) => { for (const name of names) await act(mat(name)); };
const PAINT = "PT-1_White", INK = "PT-2_Ink", STONE = "ST-1_Limestone", OAK = "WD-1_White Oak", FELT = "FB-1_Felt", GLASS = "Glass";
const UNDO = " One Undo takes it all back.";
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
            before, kit["bridge.js"], kit["tool-ui.js"], kit["motion.js"], files["fill-pattern.js"], files["tool.js"],
            HELPERS,
            "(async () => {", body, "})().then(() => process.exit(0), error => { console.error(error); process.exit(1); });",
        ))
        host = PreviewHost(profile(name), query)
        try:
            with tempfile.TemporaryDirectory(prefix="ml-page-") as folder:
                script = Path(folder, "page.js")
                script.write_text(code, encoding="utf-8")
                errors = Path(folder, "errors.txt")
                said = []
                with errors.open("w", encoding="utf-8") as log:
                    process = subprocess.Popen([NODE, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                               encoding="utf-8")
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
                     "ws-actions", "ws-search", "ws-preview", "ws-check", "/bridge.js", "/tool-ui.js", "/motion.js", "/workspace.css",
                     'src="fill-pattern.js"'):
            self.assertIn(part, page)
        steps = re.findall(r'<span class="ws-step__index"[^>]*>', page)
        self.assertEqual(len(steps), 4)
        for step in steps:
            self.assertIn('aria-hidden="true"', step)

    def test_nothing_is_built_from_markup_or_asked_with_a_native_box(self):
        for file in ("tool.js", "fill-pattern.js"):
            with self.subTest(file=file):
                self.assertNotRegex(rendered()[file], r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\b(confirm|alert|prompt)\(")
                self.assertNotRegex(rendered()[file], r"=>|\bconst |\blet ")

    def test_text_is_never_under_12px_and_colors_come_from_tokens(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            with self.subTest(profile=name):
                self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
                for size in re.findall(r"font(?:-size)?:[^;{}]*?\b(\d+(?:\.\d+)?)px", css):
                    self.assertGreaterEqual(float(size), 12, size)
                self.assertIn("forced-colors", css)
                self.assertIn(".ml-swatch { forced-color-adjust: none; }", css, "a material keeps its colors")
                for selector in re.findall(r"^\.([\w-]+)", css, flags=re.M):
                    self.assertRegex(selector, r"^(ml|ws)(-|$)")
            sizes = re.findall(r"--%s-font-size-[\w-]+: (\d+(?:\.\d+)?)px" % name, assets(name)["tool.css"])
            self.assertGreaterEqual(min(map(float, sizes)), 12)

    def test_the_tones_of_the_marks_show_on_the_sheet_and_the_card(self):
        for name in PROFILES:
            tokens = profile(name).tokens
            for tone in ("color.status.danger.fg", "color.status.warning.fg", "color.status.success.fg", "color.text.primary"):
                with self.subTest(profile=name, tone=tone):
                    self.assertGreaterEqual(contrast_ratio(tokens.color(tone), tokens.color("color.surface.card")), 3)

    def test_the_marks_differ_by_more_than_their_color(self):
        css = rendered()["tool.css"]
        for tone, shape in (("ok", "double"), ("warn", "dashed"), ("info", "border-left-width")):
            self.assertRegex(css, r'\.ml-pill\[data-tone="%s"\] \{[^}]*%s' % (tone, shape))

    @unittest.skipUnless(NODE, "Node required")
    def test_the_scripts_parse_for_both_profiles(self):
        for name in PROFILES:
            for file in ("tool.js", "fill-pattern.js"):
                with self.subTest(profile=name, file=file):
                    result = subprocess.run([NODE, "--check", "-"], input=rendered(name)[file], capture_output=True, text=True,
                                            encoding="utf-8")
                    self.assertEqual(result.returncode, 0, result.stderr)


# ---------------------------------------------------------------- one swatch
PATTERNS = r'''
const P = window.FillPattern;
const solid = {name: "Solid", target: "drafting", solid: true, grids: []};
const grid = (more) => Object.assign({angle: 0, offset: 0.09375, origin: [0, 0], shift: 0, segments: []}, more);
const lined = (grids, more) => Object.assign({name: "Lines", target: "drafting", solid: false, grids, truncated: false}, more);
const draw = (bg, fg, patterns, options) => P.draw({bg, fg}, patterns || {}, Object.assign({width: 72, height: 36, scale: 48, ppi: 96}, options));
const off = {pattern: "none", color: "0,0,0"};
const layer = (key, color) => ({pattern: key, color: color === undefined ? "1,2,3" : color});
const all = (out, tag) => out.element.querySelectorAll(tag);
const fills = out => all(out, "rect").filter(r => !r.classList.contains("ml-frame")).map(r => [r.getAttribute("fill"), r.getAttribute("opacity")]);
const frame = out => out.element.querySelector(".ml-frame");
'''


@unittest.skipUnless(NODE, "Node required")
class PatternTests(unittest.TestCase):
    def run_node(self, body):
        code = "\n".join((STAND_IN, 'const BODY = ["body", {}, [["svg", {}, []]]];', DOM, rendered()["fill-pattern.js"], PATTERNS, body))
        result = subprocess.run([NODE, "-"], input=code, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr[-1500:])

    def test_scale_dashes_and_phase(self):
        self.run_node(r'''
assert.equal(P.spacingPx({offset: 0.09375}, "drafting", 48), 9, "drafting patterns are at printed size");
assert.equal(P.spacingPx({offset: 8}, "model", 48), 16);
assert.equal(P.spacingPx({offset: 8}, "model", 96), 8, "model patterns shrink with the view's scale");
assert.equal(P.spacingPx({offset: -8}, "model", 96), 8);
assert.equal(P.spacingPx({offset: 0.09375}, "drafting", 48, 48), 4.5, "a sheet shown smaller");
assert.equal(P.dashArray([0.25, -0.25], 96), "24 24");
assert.equal(P.dashArray([0, -0.0625], 96), "0.5 6", "a zero is a dot");
assert.equal(P.dashArray([1, 2], 96), "96 0 192 0");
assert.equal(P.dashArray([], 96), null);
assert.equal(P.dashOffset(-10, 48), 38);
assert.equal(P.dashOffset(58, 48), 10);
''')

    def test_solid_lines_at_an_angle_and_dashes(self):
        self.run_node(r'''
let out = draw(layer("s", "200,190,170"), off, {s: solid});
assert.deepEqual(fills(out), [["rgb(200,190,170)", null]]); assert.deepEqual(out.notes, []);
assert.ok(!frame(out).getAttribute("stroke-dasharray"));
out = draw(layer("s", "10,10,10"), layer("h", "0,0,0"), {s: solid, h: lined([grid()])});
assert.equal(all(out, "line").length, 7, "five lines show, and one past each edge");
const kids = out.element.children.map(c => c.tagName);
assert.deepEqual(kids, ["rect", "g", "rect"], "the background, then the lines, then the frame");
assert.ok(!all(out, "g")[0].getAttribute("stroke-dasharray"));
out = draw(off, layer("d"), {d: lined([grid({angle: Math.PI / 4, offset: 0.1})])});
const line = all(out, "line")[0];
assert.notEqual(line.getAttribute("x1"), line.getAttribute("x2"));
assert.notEqual(line.getAttribute("y1"), line.getAttribute("y2"));
assert.equal(Math.round(Math.abs(line.getAttribute("x2") - line.getAttribute("x1"))),
  Math.round(Math.abs(line.getAttribute("y2") - line.getAttribute("y1"))), "45 degrees");
out = draw(off, layer("b"), {b: lined([grid({offset: 0.125, shift: 0.125, segments: [0.25, -0.25]})])});
assert.equal(all(out, "g")[0].getAttribute("stroke-dasharray"), "24 24");
assert.ok(new Set(all(out, "line").map(l => l.getAttribute("stroke-dashoffset"))).size > 1, "the shift moves the dashes on each line");
''')

    def test_model_patterns_go_by_the_scale(self):
        self.run_node(r'''
const patterns = {m: lined([grid({offset: 12})], {target: "model"})};
const count = scale => all(draw(off, layer("m"), patterns, {scale, height: 96}), "line").length;
assert.ok(count(96) > count(48), "closer lines at a smaller scale");
assert.ok(count(48) > count(12));
''')

    def test_what_cannot_be_drawn_shows_its_color_and_says_so(self):
        self.run_node(r'''
let out = draw(off, layer("x"), {x: {error: "Revit did not give this pattern."}});
assert.deepEqual(fills(out), [["rgb(1,2,3)", null]]); assert.deepEqual(out.notes, ["Pattern not shown. It is drawn as its color."]);
out = draw(layer("gone"), off, {});
assert.deepEqual(out.notes, ["Pattern not shown. It is drawn as its color."]);
out = draw(off, layer("t"), {t: lined([grid({offset: 0})])});
assert.equal(all(out, "line").length, 0); assert.equal(fills(out)[0][1], "0.4");
assert.match(out.notes[0], /too close to draw/);
out = draw(off, layer("t"), {t: lined([grid({offset: 0.5})], {target: "model"})}, {scale: 96});
assert.match(out.notes[0], /too close to draw/);
const nine = Array.from({length: 9}, (_, i) => grid({angle: i * 0.3, offset: 0.25}));
out = draw(off, layer("n"), {n: lined(nine)});
assert.equal(all(out, "g").length, 8); assert.match(out.notes[0], /first 8 sets/);
out = draw(off, layer("n"), {n: lined([grid()], {truncated: true})});
assert.match(out.notes[0], /first 8 sets/);
out = draw(off, off, {});
assert.equal(all(out, "rect").length, 1); assert.ok(!frame(out).getAttribute("stroke-dasharray"), "no pattern prints as a solid frame");
''')

    def test_a_color_is_three_numbers_or_none_and_nothing_has_an_id(self):
        self.run_node(r'''
assert.equal(P.rgb("1,2,3"), "rgb(1,2,3)"); assert.equal(P.rgb(" 10 , 20 , 30 "), "rgb(10,20,30)");
for (const bad of ["", "red", "1,2", "1,2,3,4", "300,0,0", "url(x)", "0,0,0);fill:url(#a", null, undefined, 5, {}]) assert.equal(P.rgb(bad), null, String(bad));
let out = draw(layer("s", "url(#x)"), off, {s: solid});
assert.deepEqual(fills(out), []); assert.match(out.notes[0], /no color/);
out = draw(off, layer("h", ""), {h: lined([grid()])});
assert.equal(all(out, "g")[0].getAttribute("stroke"), "rgb(0,0,0)", "lines are Revit's black pen");
out = draw(off, layer("h", "nonsense"), {h: lined([grid({offset: Infinity}), grid({shift: NaN, angle: "x"})])});
for (const node of out.element.querySelectorAll("line")) for (const name of ["x1", "x2", "y1", "y2"]) assert.ok(isFinite(Number(node.getAttribute(name))));
const two = [draw(layer("s"), layer("h"), {s: solid, h: lined([grid()])}), draw(layer("s"), layer("h"), {s: solid, h: lined([grid()])})];
for (const each of two) {
  const tags = []; (function walk(n) { tags.push(n.tagName); n.children.forEach(walk); })(each.element);
  assert.equal(each.element.querySelectorAll("[id]").length, 0); assert.ok(!tags.includes("clipPath") && !tags.includes("pattern"));
  assert.equal(each.element.getAttribute("overflow"), "hidden"); assert.equal(each.element.getAttribute("aria-hidden"), "true");
}
''')


# ---------------------------------------------------------------- the page
@unittest.skipUnless(NODE, "Node required")
class FirstScreenTests(NodeCase):
    def test_from_a_plan_without_a_legend(self):
        self.run_page(r'''
assert.ok(locked(run())); assert.equal(note(), "Reading the project…"); assert.ok($("main-body").inert);
assert.equal(state(), "Reading the project…");
await flush();
assert.deepEqual(last("init_data").kwargs, {});
await serve("init_data");
assert.deepEqual(asked(), {rows: [], target: "new", new_name: "Finish Legend", mode: "draw", sizes: {box_w: "3/4", box_h: "3/8", gap: "1/8", space: "1/8"},
  line_style_id: asked().line_style_id, line_weight: 1, prefix: "Legend_", remove_orphans: true, anchor: null});
await serve();
assert.ok(!$("main-body").inert);
assert.deepEqual(viewOptions().map(o => o.textContent), ["New legend view", "New drafting view", "Door types (legend view)", "Finish notes (drafting view)"]);
assert.equal($("view").value, "new");
assert.ok(shown("name-field")); assert.equal($("new-name").value, "Finish Legend");
assert.equal($("where-words").textContent, "A new drafting view can go on one sheet.");
assert.ok(!shown("place-block"));
assert.equal($("show").value, "in_use");
assert.deepEqual($("show").children.map(o => o.textContent), ["In use in this model", "All materials", "In this view: Level 1"]);
assert.deepEqual(listed(), [FELT, GLASS, "Möbelplatte", PAINT, INK, STONE, "TZ-1_Terrazzo", OAK]);
assert.equal($("pick-count").textContent, "0 checked · 8 listed");
assert.equal($("btn-check").textContent, "Check all 8"); assert.ok(locked($("btn-uncheck")));
assert.equal(rows().length, 0); assert.ok(shown("labels-empty")); assert.ok(!shown("labels-words"));
assert.equal(prows().length, 0); assert.equal($("preview-empty").textContent, EMPTY);
assert.equal(note(), "Check the materials that go in the legend."); assert.ok(locked(run()) && !problem());
assert.equal(label(), "Create legend"); assert.equal(state(), "Nothing checked");
assert.equal(spoken.filter(w => w.startsWith("Preview ready.")).length, 1);
assert.equal(run().getAttribute("aria-describedby"), "action-note");
''')

    def test_from_a_view_with_a_legend(self):
        self.run_page(r'''
await open();
assert.equal(viewOptions().find(o => o.value === $("view").value).textContent, "Finish notes (drafting view, has a legend)");
assert.equal(rows().length, 6); assert.equal(labels()[0], "FB-1 Felt");
assert.ok(mat(FELT).checked && !mat(OAK).checked);
assert.deepEqual(pills(), ["Unchanged", "Unchanged", "Unchanged", "Unchanged", "Unchanged", "Changed"], "a material has another color now");
assert.ok(!shown("name-field"));
assert.match($("where-words").textContent, /^A drafting view can go on one sheet\. The legend is updated where it is\./);
assert.ok($("btn-place").hidden);
assert.equal(note(), "1 row to change. 5 unchanged. One Undo takes it all back."); assert.ok(!locked(run()));
assert.deepEqual(notesOf(prows()[5]), ["Its color or pattern changed in Revit."]);
assert.equal(label(), "Update legend"); assert.equal(state(), "Nothing changed yet");
tap(run()); await serve("apply"); await serve();
assert.equal(note(), "Up to date. Nothing to change."); assert.ok(locked(run()));
''', "drawn")

    def test_from_a_sheet_and_in_a_metric_project(self):
        self.run_page(r'''
await open();
assert.equal($("show").children[2].textContent, "On this sheet: A-601 - Finish Legend");
choose($("show"), "sheet");
assert.equal($("show-words").textContent, "Reading the views on this sheet.");
assert.deepEqual(last("scope_materials").kwargs, {key: "sheet"});
await serve("scope_materials");
assert.equal(listed().length, 7);
assert.match($("show-words").textContent, /shown in 2 views on sheet A-601\.$/);
assert.equal(spoken[spoken.length - 1], "7 materials listed.");
choose($("show"), "all"); choose($("show"), "sheet"); nothingWaits("scope_materials");
''', "sheet")
        self.run_page(r'''
await open();
assert.equal($("size-unit").textContent, "Sizes as printed, in millimeters.");
assert.equal($("size-box_w").value, "20"); assert.equal($("dim-text-box_w").textContent, "20 mm");
await check(PAINT);
type($("size-box_w"), "25 mm"); await wait(250); await serve();
assert.equal($("dim-text-box_w").textContent, "25 mm");
assert.equal($("sheet-words").textContent, SCALE);
''', "metric")

    def test_a_project_without_materials(self):
        self.run_page(r'''
await open();
assert.equal(materialItems().length, 0); assert.ok($("material-list").hidden);
assert.equal($("materials-empty").textContent, "This project has no materials. Add some in Revit, then press Read again.");
assert.ok(!shown("preview-empty"), "the reason is there once");
assert.equal(note(), "Nothing to make yet."); assert.ok(locked(run())); assert.equal(state(), "No materials");
for (const id of ["pick-count", "btn-check", "btn-uncheck", "show-words"]) assert.ok(!shown(id), id);
assert.ok(shown("btn-read"));
await control("add_materials", 2);
tap($("btn-read")); await serve("init_data"); await serve();
assert.deepEqual(listed(), ["ZZ-000", "ZZ-001"]); assert.equal(note(), "Check the materials that go in the legend.");
assert.ok(shown("btn-check") && shown("pick-count"));
''', "none")


@unittest.skipUnless(NODE, "Node required")
class WhereTests(NodeCase):
    def test_a_new_view_has_a_name_and_its_problem_is_said_once_it_rests(self):
        self.run_page(r'''
await open();
await check(PAINT);
assert.equal(note(), "1 row to add." + UNDO);
type($("new-name"), "Finish notes"); assert.ok(locked(run()));
await wait(250); assert.equal(asked().new_name, "Finish notes"); await serve();
assert.ok(!shown("error-new_name"), "not while it is typed"); assert.equal(note(), "Reading what you type…");
await wait(900);
assert.equal($("error-new_name").textContent, "A view named Finish notes already exists. Choose another name.");
assert.equal($("new-name").getAttribute("aria-invalid"), "true");
assert.equal(note(), "Can't run yet. A view named Finish notes already exists. Choose another name."); assert.ok(problem() && locked(run()));
assert.equal(state(), "Check the settings");
type($("new-name"), "Legend A"); await wait(250); await serve();
assert.ok(!shown("error-new_name")); assert.ok(!$("new-name").getAttribute("aria-invalid")); assert.equal(note(), "1 row to add." + UNDO);
choose($("view"), "new_legend"); await serve();
assert.equal($("where-words").textContent, "A legend can go on many sheets.");
assert.equal($("new-name").value, "Legend A", "what was typed stays");
''')

    def test_without_a_legend_to_copy_the_new_legend_is_unavailable_with_the_reason(self):
        self.run_page(r'''
await control("no_legend_to_copy");
await open();
const option = viewOptions()[0];
assert.equal(option.textContent, "New legend view (not available)"); assert.ok(option.disabled);
assert.ok(shown("no-legend-words"));
assert.match($("no-legend-words").textContent, /only make one by copying a legend view.*View > Legends > Legend\./);
''')

    def test_placing_canceling_and_picking_another(self):
        self.run_page(r'''
await open();
await check(PAINT, OAK);
const notes = viewId("Finish notes");
choose($("view"), notes); assert.equal(asked().target, Number(notes)); await serve();
assert.ok(shown("place-block")); assert.ok(!$("btn-place").hidden);
assert.equal($("btn-place").textContent, "Place legend");
assert.match($("where-words").textContent, /one sheet\. Press Place legend/);
assert.equal(note(), "Place the legend to create it in Finish notes."); assert.ok(locked(run()) && !problem());
assert.equal(state(), "No place picked yet");
tap($("btn-place"));
assert.deepEqual(last("place").kwargs, {view: Number(notes)});
assert.ok($("main-body").inert); assert.ok(locked(run()));
assert.match(note(), /^Click in the view/); assert.equal(state(), "Waiting for your click");
tap(run()); nothingWaits("apply");
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented); nothingWaits("close_window");
windowEvent(NS + ":close-request", {cancelable: true}); nothingWaits("close_window");
await serve("place");
assert.ok(!$("main-body").inert);
assert.deepEqual(asked().anchor, [2, 5, 0]);
assert.equal(document.activeElement, $("btn-place"));
await serve();
assert.match($("where-words").textContent, /A place is picked/); assert.equal($("btn-place").textContent, "Pick another place");
assert.equal(note(), "2 rows to add." + UNDO); assert.ok(!locked(run()));
await wait(500);
assert.ok(spoken.some(w => w.startsWith("A place is picked.")));
tap($("btn-place")); await serve("place");
assert.ok(spoken.includes("The place stays where it was.")); nothingWaits("preview");
assert.ok(!locked(run()), "the place picked before still counts");
choose($("view"), "new"); assert.equal(asked().anchor, null); await serve();
''')

    def test_a_place_that_fails_is_said_under_the_button(self):
        self.run_page(r'''
await open();
await check(PAINT);
choose($("view"), viewId("Finish notes")); await serve();
await control("place_fails");
tap($("btn-place")); await serve("place");
assert.equal($("place-problem").textContent, "Revit can't pick a point in Finish notes.");
assert.equal(document.activeElement, $("btn-place")); assert.ok(!$("main-body").inert);
assert.ok(reported().some(m => m.includes("place failed")));
''')

    def test_a_first_pick_that_is_canceled(self):
        self.run_page(r'''
await open();
await check(PAINT);
choose($("view"), viewId("Finish notes")); await serve();
tap($("btn-place")); await serve("place"); await serve();
choose($("view"), "new"); await serve();
choose($("view"), viewId("Door types")); await serve();
tap($("btn-place")); await serve("place");
assert.ok(spoken.includes("No place was picked."));
''')

    def test_only_types_hides_what_only_a_drawing_needs(self):
        self.run_page(r'''
await open();
await check(PAINT, OAK);
await pickMode("types");
assert.equal(asked().mode, "types");
assert.equal($("types-words").textContent.indexOf("No view is needed"), 0); assert.ok(shown("types-words"));
assert.ok($("view").disabled && $("new-name").disabled, "step 01 is unavailable");
assert.ok(!shown("where-words") && !shown("place-block")); assert.ok(!shown("layout-draw"));
assert.equal($("title-preview").textContent, "The types"); assert.equal($("sheet").getAttribute("aria-label"), "The types as they will be");
assert.ok($("disclosure").hidden, "the foot says it, so it isn't said twice");
assert.equal(note(), "Makes 2 filled-region types. Draws nothing." + UNDO);
assert.equal(label(), "Create types");
assert.deepEqual(pills(), ["New type", "New type"]);
assert.match($("sheet-words").textContent, /^The swatches show what each filled-region type looks like\. Line weights are not shown\./);
tap(run()); await serve("apply");
assert.equal($("result-summary").textContent, "2 filled-region types made.");
await serve();
assert.equal(label(), "Update types"); assert.deepEqual(pills(), ["Unchanged", "Unchanged"]);
await pickMode("draw");
assert.ok(!$("view").disabled && shown("where-words")); assert.equal(label(), "Create legend");
assert.equal($("title-preview").textContent, "The legend");
''')


@unittest.skipUnless(NODE, "Node required")
class LegendViewTests(NodeCase):
    def test_choosing_a_view_with_a_legend_takes_over_its_rows_and_settings(self):
        self.run_page(r'''
await open();
const notes = $("view").value;
choose($("view"), "new"); await serve();
choose($("view"), notes);
assert.deepEqual(last("target_defaults").kwargs, {view: Number(notes)});
assert.ok(locked(run())); assert.equal(note(), "Reading the legend in that view…"); nothingWaits("preview");
assert.equal($("where-words").textContent, "Reading the legend in this view…", "not the last view's sheets");
await serve("target_defaults");
assert.ok(!dialog(), "nothing that the user set up would be lost");
await serve();
assert.equal(rows().length, 6); assert.equal(asked().anchor, null);
''', "drawn")

    def test_it_asks_before_it_replaces_rows_that_were_set_up(self):
        self.run_page(r'''
await open();
const notes = $("view").value;
choose($("view"), "new"); await serve();
await check(OAK);
assert.equal(rows().length, 7);
choose($("view"), notes); await serve("target_defaults");
assert.ok(dialog()); assert.match(dialog().textContent, /Use the legend in Finish notes\?/);
assert.match(dialog().textContent, /Finish notes has a legend with 6 rows and its own sizes\. Use them, or keep the 7 rows that you set up\?/);
assert.match(dialog().textContent, /If you keep yours, they replace that legend when you press Update legend\./);
assert.equal(document.activeElement, dialogButtons()[0], "Enter alone keeps the rows");
nothingWaits("preview"); assert.ok(locked(run()));
tap(dialogButtons()[0]); await flush();
assert.equal(rows().length, 7); await serve();
assert.equal(asked().rows.length, 7); assert.equal(asked().target, Number(notes));
choose($("view"), "new"); await serve();
choose($("view"), notes); await serve("target_defaults");
tap(dialogButtons()[1]); await flush();
assert.equal(rows().length, 6); await serve();
assert.equal(asked().rows.length, 6);
''', "drawn")

    def test_an_unread_legend_does_not_hold_up_making_types_only(self):
        self.run_page(r'''
await open();
const notes = $("view").value;
choose($("view"), "new"); await serve();
await control("away", true);
choose($("view"), notes); await serve("target_defaults");
await control("away", false);
await pickMode("types");
assert.equal(label(), "Update types"); assert.ok(!problem());
''', "drawn")

    def test_a_legend_that_cannot_be_read_can_be_tried_again(self):
        self.run_page(r'''
await open();
const notes = $("view").value;
choose($("view"), "new"); await serve();
await control("away", true);
choose($("view"), notes); await serve("target_defaults");
assert.equal(note(), "The legend in that view can't be read: Another project is active in Revit. Go back to Harbor Library to go on. Press Try again.");
assert.ok(problem() && !locked(run())); assert.equal(label(), "Try again"); assert.equal(state(), "Preview not current");
assert.equal(spoken[spoken.length - 1], note());
type(field(rows()[0]), "x"); await wait(250); nothingWaits("preview");
comeBack(); nothingWaits("preview");
await control("away", false);
tap(run()); await serve("target_defaults");
assert.ok(dialog(), "a label was typed meanwhile");
tap(dialogButtons()[1]); await flush(); await serve();
assert.equal(label(), "Update legend"); assert.ok(!problem());
''', "drawn")


@unittest.skipUnless(NODE, "Node required")
class MaterialTests(NodeCase):
    def test_checking_adds_a_row_and_checked_materials_stay_listed(self):
        self.run_page(r'''
await open();
tap(mat(PAINT));
assert.deepEqual(asked().rows, [{material_id: asked().rows[0].material_id, label: "PT-1 Eggshell, warm white"}]);
assert.deepEqual(labels(), ["PT-1 Eggshell, warm white"], "the row is there at once");
assert.ok(locked(run()), "until the answer is on screen");
await serve();
assert.ok(!locked(run())); assert.equal(note(), "1 row to add." + UNDO); assert.equal(state(), "Nothing changed yet");
assert.equal(prows().length, 1); assert.equal($("row-count").textContent, "1 row");
assert.equal($("pick-count").textContent, "1 checked · 8 listed"); assert.ok(!locked($("btn-uncheck")));
choose($("show"), "all");
await check("CN-1_Concrete");
choose($("show"), "in_use");
assert.ok(listed().includes("CN-1_Concrete"), "checked materials stay in the list");
assert.equal(rows().length, 2);
await check("CN-1_Concrete");
assert.ok(!listed().includes("CN-1_Concrete"));
''')

    def test_unchecking_a_material_that_then_leaves_the_list_moves_the_focus_on(self):
        self.run_page(r'''
await open();
choose($("show"), "all");
await check("CN-1_Concrete");
choose($("show"), "in_use");
await check("CN-1_Concrete");
assert.equal(document.activeElement, mat(FELT), "the next one that is listed");
''')

    def test_search_narrows_says_how_many_once_and_checks_what_was_found(self):
        self.run_page(r'''
await open();
type($("search"), "pt-");
assert.deepEqual(listed(), [PAINT, INK]);
assert.equal($("btn-check").textContent, "Check 2 found"); assert.equal($("pick-count").textContent, "0 checked · 2 found");
await wait(200); type($("search"), "pt-1"); await wait(500);
assert.equal(spoken.filter(w => w === "1 found").length, 1);
type($("search"), "pt-1_"); await wait(500);
assert.equal(spoken.filter(w => w === "1 found").length, 1, "not said again");
type($("search"), "pt"); await act($("btn-check"));
assert.deepEqual(rowNames(), [PAINT, INK]);
assert.ok(locked($("btn-check")));
type($("search"), "zebra");
assert.deepEqual(listed(), []); assert.equal($("materials-empty").textContent, "No material matches. Try fewer letters.");
assert.equal(rows().length, 2, "the list only shows: what is checked stays in the legend");
''')

    def test_a_view_that_shows_nothing_and_a_scope_that_cannot_be_read(self):
        self.run_page(r'''
await open();
await control("away", true);
choose($("show"), "view"); await serve("scope_materials");
assert.match($("show-words").textContent, /^It could not be read: Another project is active in Revit\./);
assert.ok(reported().some(m => m.includes("scope_materials failed")));
assert.equal($("materials-empty").textContent, $("show-words").textContent);
choose($("show"), "all"); choose($("show"), "view");
assert.ok(sent("scope_materials").some(m => !m.answered), "tried again");
''')

    def test_uncheck_all_asks_only_when_typed_labels_would_go(self):
        self.run_page(r'''
await open();
await check(PAINT, OAK);
tap($("btn-uncheck")); assert.ok(!dialog()); assert.equal(rows().length, 0); await serve();
await check(PAINT, OAK);
type(field(rows()[0]), "Wall paint"); await wait(250); await serve();
tap($("btn-uncheck"));
assert.match(dialog().textContent, /1 label that you changed would be lost\./);
tap(dialogButtons()[0]); await flush(); assert.equal(rows().length, 2); nothingWaits("preview");
tap($("btn-uncheck")); tap(dialogButtons()[1]); await flush();
assert.equal(rows().length, 0); await serve();
assert.ok(locked($("btn-uncheck")));
''')

    def test_five_hundred_materials_are_one_tab_stop(self):
        self.run_page(r'''
await control("add_materials", 490);
await open();
choose($("show"), "all");
assert.equal(listed().length, 500);
const boxes = () => materialItems().map(li => li.querySelector("input"));
assert.equal(boxes().filter(b => b.tabIndex === 0).length, 1);
const first = boxes()[0];
key(first, "ArrowDown"); assert.equal(document.activeElement, boxes()[1]);
key(document.activeElement, "End"); assert.equal(document.activeElement, boxes()[499]);
assert.equal(boxes().filter(b => b.tabIndex === 0).length, 1); assert.equal(boxes()[499].tabIndex, 0);
key(document.activeElement, "ArrowUp"); assert.equal(document.activeElement, boxes()[498]);
key(document.activeElement, "Home"); assert.equal(document.activeElement, boxes()[0]);
key(document.activeElement, "ArrowUp"); assert.equal(document.activeElement, boxes()[0]);
type($("search"), "ZZ-1"); assert.equal(listed().length, 100);
assert.equal(boxes().filter(b => b.tabIndex === 0).length, 1, "the stop moves to what is shown");
await act(boxes().find(b => b.tabIndex === 0));
assert.equal(rows().length, 1); assert.deepEqual(rowNames(), ["ZZ-100"]);
''')

    def test_read_again_keeps_what_was_set_up_and_drops_what_is_gone(self):
        self.run_page(r'''
await open();
await check(PAINT, OAK, STONE);
type(field(rows()[0]), "Mine"); await wait(250); await serve();
type($("size-gap"), "1/4"); await wait(250); await serve();
await control("delete", OAK);
await control("add_materials", 1);
tap($("btn-read")); assert.ok(locked($("btn-read")) && locked(run()));
assert.equal(note(), "Reading the project again…");
await serve("init_data");
assert.deepEqual(asked().rows.map(r => r.label), ["Mine", "ST-1 Honed limestone"]);
assert.equal(asked().sizes.gap, "1/4");
await serve();
assert.equal($("preview-problem").textContent, "1 checked material is no longer in the project.");
assert.ok(spoken.includes("1 checked material is no longer in the project."));
assert.ok(mat(STONE).checked && !mat(PAINT).hidden);
''')


@unittest.skipUnless(NODE, "Node required")
class LabelTests(NodeCase):
    def test_order_by_button_keeps_the_focus_on_the_button(self):
        self.run_page(r'''
await open();
await check(PAINT, OAK, STONE);
assert.deepEqual(rowNames(), [PAINT, OAK, STONE]);
assert.ok(locked(part(rows()[0], "up")) && locked(part(rows()[2], "down")) && !locked(part(rows()[0], "down")));
assert.equal(part(rows()[0], "up").getAttribute("aria-label"), "Move PT-1_White up");
assert.equal(part(rows()[0], "take").getAttribute("aria-label"), "Take PT-1_White out of the legend");
assert.equal(field(rows()[1]).getAttribute("aria-label"), "Label for WD-1_White Oak, row 2");
const down = part(rows()[0], "down");
tap(down); assert.deepEqual(rowNames(), [OAK, PAINT, STONE]);
assert.equal(spoken[spoken.length - 1], "PT-1_White moved to row 2 of 3.", "at once, not with the preview");
assert.deepEqual(asked().rows.map(r => r.label), ["WD-1 White oak, rift cut", "PT-1 Eggshell, warm white", "ST-1 Honed limestone"]);
assert.equal(document.activeElement, down, "the same button on the same row");
await serve(); await wait(500);
tap(part(rows()[0], "up")); nothingWaits("preview");
tap(part(rows()[2], "up")); await serve(); assert.deepEqual(rowNames(), [OAK, STONE, PAINT]);
''')

    def test_order_by_the_arrow_keys_on_the_grip_and_one_tab_stop_per_list(self):
        self.run_page(r'''
await open();
await check(PAINT, OAK, STONE);
const grip = part(rows()[2], "grip");
assert.match(grip.getAttribute("aria-label"), /^Move ST-1_Limestone, row 3 of 3\. Up and down arrow keys move it\.$/);
key(grip, "ArrowUp"); assert.deepEqual(rowNames(), [PAINT, STONE, OAK]); assert.equal(document.activeElement, grip); await serve();
key(grip, "ArrowUp"); await serve(); assert.deepEqual(rowNames(), [STONE, PAINT, OAK]);
key(grip, "ArrowUp"); nothingWaits("preview");
const stops = name => rows().filter(row => (name === "input" ? field(row) : part(row, name)).tabIndex === 0).length;
for (const name of ["input", "grip", "up", "down", "take"]) assert.equal(stops(name), 1, name);
key(field(rows()[0]), "ArrowDown"); assert.equal(document.activeElement, field(rows()[1]));
assert.equal(field(rows()[1]).tabIndex, 0); assert.equal(field(rows()[0]).tabIndex, -1);
const home = key(field(rows()[1]), "Home"); assert.ok(!home.defaultPrevented, "Home moves the caret in a field");
key(part(rows()[1], "take"), "End"); assert.equal(document.activeElement, part(rows()[2], "take"));
key(document.activeElement, "Home"); assert.equal(document.activeElement, part(rows()[0], "take"));
''')

    def test_order_by_drag(self):
        self.run_page(r'''
await open();
await check(PAINT, OAK, STONE);
const transfer = {setData(type, data) { this.data = data; }, setDragImage() {}};
dispatch(part(rows()[0], "grip"), "dragstart", {dataTransfer: transfer});
const target = rows()[2]; target.rect = {left: 0, top: 100, right: 100, bottom: 140, width: 100, height: 40};
dispatch(target, "dragover", {dataTransfer: transfer, clientY: 135});
assert.ok(target.classList.contains("ml-label--over-bottom"));
assert.deepEqual(rowNames(), [PAINT, OAK, STONE], "not until the drop");
dispatch(target, "drop", {dataTransfer: transfer, clientY: 135});
assert.deepEqual(rowNames(), [OAK, STONE, PAINT]);
assert.ok(!target.classList.contains("ml-label--over-bottom"));
assert.equal(asked().rows.length, 3); await serve();
dispatch(part(rows()[2], "grip"), "dragstart", {dataTransfer: transfer});
dispatch(rows()[0], "drop", {dataTransfer: transfer, clientY: 0});
assert.deepEqual(rowNames(), [PAINT, OAK, STONE]); await serve();
dispatch(rows()[1], "drop", {dataTransfer: transfer, clientY: 0}); nothingWaits("preview");
''')

    def test_taking_one_out_moves_the_focus_to_the_next(self):
        self.run_page(r'''
await open();
await check(PAINT, OAK, STONE);
tap(part(rows()[1], "take")); await serve();
assert.deepEqual(rowNames(), [PAINT, STONE]); assert.ok(!mat(OAK).checked);
assert.equal(document.activeElement, part(rows()[1], "take"));
tap(part(rows()[1], "take")); await serve(); assert.equal(document.activeElement, part(rows()[0], "take"));
tap(part(rows()[0], "take")); await serve(); assert.equal(document.activeElement, $("search"));
''')

    def test_typing_waits_and_a_row_being_typed_in_is_not_redrawn(self):
        self.run_page(r'''
await open();
await check(PAINT);
const input = field(rows()[0]), before = sent("preview").length;
type(input, "Pa"); assert.ok(locked(run()), "from the first keystroke");
await wait(200); type(input, "Pai"); await wait(200);
assert.equal(sent("preview").length, before, "not while typing");
await wait(50); assert.equal(sent("preview").length, before + 1);
const slow = waiting("preview");
type(input, "Paint ");
await answer(slow, (await python(slow)).result);
assert.equal(field(rows()[0]), input); assert.equal(input.value, "Paint "); assert.equal(document.activeElement, input);
assert.ok(locked(run()), "the answer was for an older label");
await wait(250); await serve();
assert.equal(input.value, "Paint ", "Python trims it, the field keeps what was typed");
assert.ok(!locked(run()));
assert.deepEqual(previewLabels(), ["Paint"]);
''')

    def test_an_empty_label_is_allowed_and_two_that_match_are_marked_where_they_are(self):
        self.run_page(r'''
await open();
await check(PAINT, OAK);
type(field(rows()[0]), ""); await wait(250); await serve();
assert.equal(rowNames()[0], PAINT + " · no label"); assert.ok(!locked(run()));
assert.deepEqual(previewLabels()[0], "No label");
assert.ok(prows()[0].querySelector(".ml-prow__label--none"));
type(field(rows()[0]), "Same"); type(field(rows()[1]), "Same"); await wait(250); await serve();
assert.equal(twice(rows()[0]), "", "not while typing");
await wait(900);
assert.match(twice(rows()[0]), /same filled-region type name/); assert.equal(twice(rows()[1]), twice(rows()[0]));
assert.equal(field(rows()[0]).getAttribute("aria-invalid"), "true");
assert.match(field(rows()[0]).getAttribute("aria-describedby"), /label-problem-/);
assert.match(note(), /^Can't run yet\. These rows would share one filled-region type name: PT-1_White, WD-1_White Oak\./);
assert.ok(problem() && locked(run()));
type(field(rows()[1]), "Other"); await wait(250); await serve(); await wait(900);
assert.equal(twice(rows()[0]), ""); assert.ok(!field(rows()[0]).getAttribute("aria-invalid"));
''')

    def test_the_prefix_is_folded_and_a_mistake_opens_it(self):
        self.run_page(r'''
await open();
await check(PAINT);
assert.equal($("prefix").value, "Legend_");
assert.equal($("shared-words").textContent, "Each material gets one filled-region type, named Legend_ and its label. All legends share it: " +
  "a new label here renames the type, but the text in other legends stays.");
assert.equal($("prefix-words").textContent, "For example: Legend_PT-1 Eggshell, warm white");
assert.ok(!$("names").open);
type($("prefix"), "A{"); await wait(250); await serve(); await wait(900);
assert.ok($("names").open); assert.match($("error-prefix").textContent, /^The beginning of a name can't contain/);
type($("prefix"), "A_"); await wait(250); await serve();
assert.ok(!shown("error-prefix")); assert.match($("prefix-words").textContent, /: A_PT-1/);
assert.match($("shared-words").textContent, /named A_ and its label/);
type($("prefix"), " "); await wait(250); await serve();
assert.match($("shared-words").textContent, /named after its label\./);
''')


@unittest.skipUnless(NODE, "Node required")
class SizeTests(NodeCase):
    def test_a_size_mistake_waits_and_is_marked_and_said_twice_only(self):
        self.run_page(r'''
await open();
await check(PAINT);
type($("size-box_w"), "3/"); await wait(250); await serve();
assert.ok(!shown("error-box_w"), "still being typed"); assert.equal(note(), "Reading what you type…");
dispatch($("size-box_w"), "blur");
assert.equal($("error-box_w").textContent, "Swatch width: Enter a size in inches, like 0.75 or 3/4.");
assert.equal($("size-box_w").getAttribute("aria-invalid"), "true");
assert.equal(note(), "Can't run yet. " + $("error-box_w").textContent); assert.ok(problem() && locked(run()));
type($("size-box_w"), "0"); await wait(250); await serve(); await wait(900);
assert.match(note(), /Sizes must be larger than zero/);
type($("size-box_w"), "3/4"); await wait(250); await serve();
assert.ok(!shown("error-box_w") && !problem()); assert.ok(!$("size-box_w").getAttribute("aria-invalid"));
type($("size-space"), "0"); await wait(250); await serve(); assert.ok(!problem(), "rows may touch");
''')

    def test_the_drawing_shows_the_sizes_and_lights_the_one_in_hand(self):
        self.run_page(r'''
await open();
assert.equal($("dim-text-box_w").textContent, "3/4\"");
type($("size-box_h"), "1 1/2");
assert.equal($("dim-text-box_h").textContent, "1 1/2\"");
type($("size-box_h"), ""); assert.equal($("dim-text-box_h").textContent, "?");
dispatch($("size-gap"), "focus"); assert.ok($("dim-gap").classList.contains("ml-dim--on"));
dispatch($("size-gap"), "blur"); assert.ok(!$("dim-gap").classList.contains("ml-dim--on"));
''')

    def test_go_to_it_shows_only_when_the_problem_is_out_of_sight(self):
        self.run_page(r'''
await open();
assert.ok($("btn-goto").hidden, "the search is in view");
$("search").rect = {left: 0, top: -400, right: 100, bottom: -360, width: 100, height: 40};
windowEvent("scroll"); assert.ok(shown("btn-goto"));
tap($("btn-goto")); assert.equal(document.activeElement, $("search")); assert.ok($("search").scrolled);
await check(PAINT);
type($("size-gap"), "x"); await wait(250); await serve(); await wait(900);
assert.ok($("btn-goto").hidden);
$("size-gap").rect = {left: 0, top: 900, right: 100, bottom: 940, width: 100, height: 40};
windowEvent("scroll"); assert.ok(shown("btn-goto"));
tap($("btn-goto")); assert.equal(document.activeElement, $("size-gap"));
''')

    def test_the_border_and_the_hatch_weight(self):
        self.run_page(r'''
await open();
await check(PAINT);
assert.deepEqual($("line-style").children.map(o => o.textContent), ["Medium Lines", "Thin Lines"]);
assert.equal($("line-weight").children.length, 16);
assert.equal($("preview-rows").getAttribute("data-border"), "thin");
choose($("line-style"), $("line-style").children[0].value); await serve();
assert.equal($("preview-rows").getAttribute("data-border"), "heavy");
assert.equal(asked().line_style_id, Number($("line-style").value));
choose($("line-weight"), "5"); assert.equal(asked().line_weight, 5); await serve();
''')


@unittest.skipUnless(NODE, "Node required")
class PreviewTests(NodeCase):
    def test_each_row_says_what_happens_to_it(self):
        self.run_page(r'''
await open();
await check(PAINT, GLASS, STONE);
assert.deepEqual(pills(), ["New", "New", "New"]);
assert.equal(prows()[0].querySelector(".ml-pill").getAttribute("data-tone"), "ok");
assert.equal(prows()[0].querySelector(".ml-prow__type").textContent, "Legend_PT-1 Eggshell, warm white");
assert.deepEqual(notesOf(prows()[1]), ["No surface pattern."]);
assert.ok(!swatchOf(prows()[1]).querySelector(".ml-frame").getAttribute("stroke-dasharray"));
assert.equal(swatchOf(prows()[0]).getAttribute("width"), "72"); assert.equal(swatchOf(prows()[0]).getAttribute("height"), "36");
assert.ok(swatchOf(prows()[2]).querySelectorAll("line").length >= 0);
assert.match($("disclosure").textContent, /^Adds 3 rows in Finish Legend\. .*Border Thin Lines, hatch line weight 1;/);
assert.equal($("sheet-words").textContent, SCALE + " Model patterns are drawn at the view's scale, 1:48.");
assert.equal(prows()[0].style.marginTop, "0px"); assert.equal(prows()[1].style.marginTop, "12px", "an eighth of an inch");
assert.equal(prows()[1].querySelector(".ml-prow__words").style.marginLeft, "12px");
const small = rows()[0].querySelector(".ml-swatch"); assert.equal(small.getAttribute("width"), "34");
''')

    def test_a_pattern_that_cannot_be_read_says_so(self):
        self.run_page(r'''
await control("break_pattern", "Sand");
await open();
await check("TZ-1_Terrazzo");
assert.deepEqual(notesOf(prows()[0]), ["Pattern not shown. It is drawn as its color."]);
''')

    def test_a_swatch_that_is_drawn_again_only_when_it_changes(self):
        self.run_page(r'''
await open();
await check(PAINT, OAK);
const paint = swatchOf(prows()[0]), oak = swatchOf(prows()[1]);
type(field(rows()[0]), "New words"); await wait(250); await serve();
assert.equal(swatchOf(prows()[0]), paint);
await control("repaint", PAINT, [1, 2, 3]);
comeBack(); await serve();
assert.notEqual(swatchOf(prows()[0]), paint); assert.equal(swatchOf(prows()[1]), oak);
assert.equal(swatchOf(prows()[0]).querySelector("rect").getAttribute("fill"), "rgb(1,2,3)");
''')

    def test_rows_that_go_are_struck_out_at_the_end_with_a_switch(self):
        self.run_page(r'''
await open();
assert.ok($("orphans-field").hidden);
await check(FELT);
assert.deepEqual(rowNames().indexOf(FELT), -1);
assert.equal(prows().length, 6);
const gone = prows()[5];
assert.equal(gone.querySelector(".ml-pill").textContent, "Will be removed");
assert.equal(gone.querySelector(".ml-pill").getAttribute("data-tone"), "warn");
assert.ok(gone.classList.contains("ml-prow--gone"));
assert.ok(gone.querySelector(".ml-prow__type").hidden);
assert.equal($("row-count").textContent, "5 rows, 1 to be removed");
assert.ok(shown("orphans-field") && $("remove-orphans").checked);
tap($("remove-orphans")); assert.equal(asked().remove_orphans, false); await serve();
assert.equal(prows()[5].querySelector(".ml-pill").textContent, "Kept, unchecked");
assert.ok(!prows()[5].classList.contains("ml-prow--gone"));
assert.ok(shown("orphans-field") && !$("remove-orphans").checked);
''', "drawn")

    def test_a_larger_swatch_is_shown_smaller_and_says_so(self):
        self.run_page(r'''
await open();
await check(PAINT);
$("sheet").clientWidth = 500;
type($("size-box_w"), "8"); await wait(250); await serve();
assert.match($("sheet-words").textContent, /^Swatches at \d+% of printed size, to fit\. Labels and spacing are not to scale, and .*swatch\. Line weights are not shown\./);
assert.ok(Number(swatchOf(prows()[0]).getAttribute("width")) <= 320);
''')


@unittest.skipUnless(NODE, "Node required")
class TravelTests(NodeCase):
    def test_a_late_answer_is_not_shown(self):
        self.run_page(r'''
await open();
await check(PAINT);
tap(mat(OAK));
const old = waiting("preview"); old.answered = true;
tap(mat(STONE));
await answer(old, (await python(old)).result);
assert.ok(locked(run())); assert.equal(prows().length, 1, "nothing from the old answer");
await serve();
assert.equal(prows().length, 3); assert.ok(!locked(run()));
''')

    def test_a_slow_preview_says_so_in_the_header_and_the_foot(self):
        self.run_page(r'''
await open();
tap(mat(PAINT));
await wait(399); assert.notEqual(state(), "Updating the preview…");
await wait(2);
assert.equal(state(), "Updating the preview…"); assert.equal(note(), "Updating the preview…");
await serve();
assert.notEqual(state(), "Updating the preview…");
''')

    def test_a_press_while_the_preview_updates_does_not_run(self):
        self.run_page(r'''
await open();
await check(PAINT);
type(field(rows()[0]), "x");
tap(run()); nothingWaits("apply");
assert.equal(sent("preview").filter(m => !m.answered).length, 1, "sent at once");
assert.equal(note(), "The preview is updating. Check it, then press the button again.");
await serve();
assert.equal(note(), "Check the preview, then press again. 1 row to add." + UNDO);
tap(run()); assert.equal(last("apply").kwargs.revision, model.revision);
''')

    def test_a_press_after_coming_back_is_carried_out_when_nothing_changed(self):
        self.run_page(r'''
await open();
await check(PAINT);
comeBack(); tap(run()); nothingWaits("apply");
await serve();
assert.equal(sent("apply").length, 1); assert.equal(last("apply").kwargs.revision, model.revision);
''')

    def test_a_press_after_coming_back_waits_when_something_changed(self):
        self.run_page(r'''
await open();
await check(PAINT);
await control("repaint", PAINT, [9, 9, 9]);
comeBack(); tap(run()); await serve();
nothingWaits("apply"); assert.match(note(), /^Check the preview, then press again\./);
''')

    def test_focus_coming_back_checks_again_and_reads_again_when_names_changed(self):
        self.run_page(r'''
await open();
await check(PAINT, OAK);
const before = sent("preview").length;
windowEvent("focus"); assert.equal(sent("preview").length, before, "it never left");
comeBack(); assert.equal(sent("preview").length, before + 1); await serve(); nothingWaits("init_data");
await control("rename", PAINT, "PT-1_Chalk");
comeBack(); await serve();
await serve("init_data"); await serve();
assert.deepEqual(rowNames(), ["PT-1_Chalk", OAK]); assert.ok(mat("PT-1_Chalk").checked);
await control("delete", OAK);
comeBack(); await serve(); await serve("init_data"); await serve();
assert.deepEqual(rowNames(), ["PT-1_Chalk"]);
''')

    def test_a_label_that_was_edited_in_revit_comes_along_unless_it_was_typed_over(self):
        self.run_page(r'''
await open();
assert.deepEqual(labels().slice(0, 2), ["FB-1 Felt", "Glass"]);
type(field(rows()[1]), "Mine"); await wait(250); await serve();
moveFocus(field(rows()[0]));
await control("edit", "FB-1 Felt", "FB-1 Wool felt");
await control("edit", "Glass", "Panel");
comeBack(); tap(run()); await serve();
nothingWaits("apply"); assert.match(note(), /^Check the preview, then press again\./);
assert.deepEqual(labels().slice(0, 2), ["FB-1 Wool felt", "Mine"]);
assert.equal(previewLabels()[0], "FB-1 Wool felt");
assert.ok(!notesOf(prows()[0]).includes("New label."), notesOf(prows()[0]).join());
assert.deepEqual(asked().rows.map(r => r.label).slice(0, 2), ["FB-1 Felt", "Mine"]);
comeBack(); await serve();
assert.deepEqual(asked().rows.map(r => r.label).slice(0, 2), ["FB-1 Wool felt", "Mine"], "and it is the page's own now");
''', "drawn")

    def test_elements_that_got_other_ids_keep_their_places(self):
        """Without their UniqueIds, a row would go on with another material and the first one's label."""
        self.run_page(r'''
await open();
await check(PAINT, GLASS);
type(field(rows()[1]), "Clear"); await wait(250); await serve();
const was = asked().rows[1].material_id;
await control("swap", GLASS, STONE);
comeBack(); await serve();
await serve("init_data"); await serve(); nothingWaits("init_data");
assert.deepEqual(rowNames(), [PAINT, GLASS]); assert.deepEqual(labels(), ["PT-1 Eggshell, warm white", "Clear"]);
assert.ok(mat(GLASS).checked && !mat(STONE).checked); assert.notEqual(asked().rows[1].material_id, was);
await control("swap", GLASS, STONE);
tap(run()); await serve("apply");
assert.match($("result-list").textContent, /Revit gave some elements other ids/);
await serve("init_data"); await serve();
assert.deepEqual(rowNames(), [PAINT, GLASS]); assert.equal(asked().rows[1].material_id, was);
''')

    def test_a_view_and_a_border_that_got_other_ids(self):
        self.run_page(r'''
await open();
const view = Number($("view").value), style = asked().line_style_id;
await control("swap", "Finish notes", "Door types");
await control("swap", "Thin Lines", "Medium Lines");
comeBack(); await serve(); await serve("init_data"); await serve(); nothingWaits("init_data");
assert.match(viewOptions().find(o => o.value === $("view").value).textContent, /^Finish notes /);
assert.notEqual(asked().target, view); assert.notEqual(asked().line_style_id, style);
assert.equal(pills()[0], "Changed", "the record goes by the id of the line style, so the border is set once more");
''', "drawn")

    def test_a_renamed_view_and_a_view_that_is_gone(self):
        self.run_page(r'''
await open();
await control("rename", "Finish notes", "Finishes");
comeBack(); await serve();
await serve("init_data"); await serve();
assert.match(viewOptions().find(o => o.value === $("view").value).textContent, /^Finishes /);
await control("delete", "Finishes");
comeBack(); await serve();
await serve("init_data"); await serve();
nothingWaits("init_data");
assert.equal(viewOptions()[0].textContent, "Choose a view"); assert.equal($("view").value, "");
assert.equal($("error-target").textContent, "That view is no longer in the project. Choose another.");
assert.ok(problem() && locked(run()));
''', "drawn")

    def test_a_preview_that_fails_keeps_the_rows_and_offers_try_again(self):
        self.run_page(r'''
await open();
await check(PAINT);
await control("away", true);
type(field(rows()[0]), "x "); await wait(250); await serve();
assert.equal(label(), "Try again"); assert.ok(problem() && !locked(run()));
assert.match(note(), /^The preview can't be made: Another project is active in Revit\./);
assert.equal($("preview-problem").textContent, "The preview is not current.");
assert.equal(rows().length, 1); assert.equal(state(), "Preview not current");
assert.ok(reported().some(m => m.includes("preview failed")));
await control("away", false);
tap(run()); assert.equal(sent("apply").length, 0); await serve();
assert.equal(label(), "Create legend"); assert.ok(!shown("preview-problem"));
''')

    def test_a_first_read_that_fails_can_be_tried_again(self):
        self.run_page(r'''
await flush();
await answer(waiting("init_data"), null, "Revit is busy.");
assert.equal(note(), "The project can't be read: Revit is busy. Press Try again.");
assert.ok(problem()); assert.equal(label(), "Try again"); assert.ok(!locked(run()));
assert.equal(state(), "Project not read"); assert.equal(spoken[spoken.length - 1], note());
tap(run()); await serve("init_data"); await serve();
assert.equal(label(), "Create legend"); assert.ok(!problem()); assert.ok(!$("main-body").inert);
''')

    def test_what_is_said_is_not_repeated(self):
        self.run_page(r'''
await open();
await check(PAINT); await wait(500);
const said = note();
assert.equal(spoken.filter(w => w === said).length, 1);
comeBack(); await serve(); await wait(500);
assert.equal(spoken.filter(w => w === said).length, 1);
await check(OAK); await wait(500);
assert.equal(spoken[spoken.length - 1], "2 rows to add.", "only what changed: not the sentence about Undo again");
''')


@unittest.skipUnless(NODE, "Node required")
class RunTests(NodeCase):
    def test_a_run_reports_and_goes_on_with_what_is_there_now(self):
        self.run_page(r'''
await open();
await check(PAINT, OAK);
type(field(rows()[0]), "Wall paint"); await wait(250); await serve();
tap(run());
assert.equal(last("apply").kwargs.revision, model.revision);
assert.ok($("main-body").inert); assert.ok(locked(run()) && locked($("btn-close")));
assert.equal(note(), "Revit is making the change…"); assert.equal(state(), "Changing in Revit…");
assert.ok(spoken.includes("Revit is making the change."));
tap(run()); tap($("btn-close")); assert.equal(sent("apply").length, 1);
windowEvent(NS + ":close-request", {cancelable: true}); nothingWaits("close_window");
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented, "Escape waits for Revit");
nothingWaits("close_window");
await serve("apply");
assert.ok(shown("result")); assert.equal($("result-title").textContent, "Done");
assert.equal($("result-summary").textContent,
  "Finish Legend: 2 rows added. Revit shows the view now. Next: drag it from the Project Browser onto a sheet.");
assert.ok(!$("main-body").inert && !locked($("btn-close")));
assert.equal(document.activeElement, $("result"), "not on a button that can't be pressed now");
nothingWaits("init_data");
assert.equal(asked().target, Number($("view").value)); assert.equal(asked().anchor, null);
assert.equal(asked().new_name, "Finish Legend (2)");
await serve();
assert.match(viewOptions().find(o => o.value === $("view").value).textContent, /Finish Legend \(drafting view, has a legend\)/);
assert.equal(state(), "Done"); assert.ok(locked(run())); assert.equal(label(), "Update legend");
assert.equal(note(), "Up to date. Nothing to change.", "the foot says what comes, not what was");
await check(OAK); await check(OAK);
assert.equal(labels()[1], "WD-1 White oak, rift cut");
let copied = "";
navigator.clipboard = {writeText: words => { copied = words; return Promise.resolve(); }};
tap($("btn-copy")); await flush();
assert.match(copied, /^Material Legend\nDone\nFinish Legend: 2 rows added\./);
tap($("btn-dismiss")); assert.ok(!shown("result")); assert.notEqual(document.activeElement, run());
''')

    def test_a_refused_run_is_not_offered_again_in_silence(self):
        self.run_page(r'''
await open();
await check(PAINT);
await control("refuses");
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Nothing was changed");
assert.equal($("result-summary").textContent,
  "You can try once more. If Revit refuses again, copy the report and send it to whoever looks after your toolbar.");
assert.match($("result-list").textContent, /Why.*The swatch for PT-1 Eggshell, warm white did not come out as it was planned\./);
assert.equal(document.activeElement, $("result"));
assert.equal(document.body.getAttribute("data-state"), "failure");
await serve();
assert.equal(note(), "Pressing again tries the same change. 1 row to add." + UNDO); assert.equal(state(), "Not changed");
tap(run()); await serve("apply"); await serve();
assert.ok($("result-summary").textContent.startsWith("Revit refused again. Copy the report"));
type(field(rows()[0]), "Other"); await wait(250); await serve();
assert.equal(note(), "1 row to add." + UNDO, "another choice is another try");
''')

    def test_a_changed_project_is_not_an_error(self):
        self.run_page(r'''
await open();
await check(PAINT, OAK);
await control("repaint", PAINT, [1, 2, 3]);
await control("rename", OAK, "WD-1_Oak");
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Nothing was written");
assert.match($("result-summary").textContent, /^The project changed since the preview/);
assert.match($("result-list").textContent, /PT-1 Eggshell, warm white.*Its pattern or color has changed\./);
assert.equal(document.activeElement, $("result"));
assert.equal(document.body.getAttribute("data-state"), "ready"); assert.ok(!problem());
await serve("init_data"); await serve();
assert.deepEqual(rowNames(), [PAINT, "WD-1_Oak"]);
assert.equal(state(), "Project changed");
assert.equal(note(), "2 rows to add." + UNDO);
assert.ok(spoken.some(w => w.startsWith("Nothing was written. The project changed since the preview.")));
''')

    def test_a_view_template_with_another_scale(self):
        self.run_page(r'''
await open();
await check(PAINT);
await control("keep_scale");
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Nothing was written");
assert.match($("result-summary").textContent, /^The new view would have another scale than the preview, so nothing was written\. Check/);
assert.match($("result-list").textContent, /A view template gives the new view the scale 1:96\./);
await serve("init_data"); await serve();
assert.equal(state(), "Not changed"); assert.equal(model.scale, 96);
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Done");
''')

    def test_a_run_that_raises_says_so_in_the_report(self):
        self.run_page(r'''
await open();
await check(PAINT);
await control("away", true);
tap(run()); await serve("apply");
assert.ok(!$("main-body").inert);
assert.equal($("result-title").textContent, "Nothing was changed");
assert.match($("result-summary").textContent, /^Another project is active in Revit\./);
assert.equal(document.activeElement, $("result"));
await serve();
assert.match(note(), /^The preview can't be made: Another project is active/);
await control("away", false);
tap(run()); await serve();
assert.ok(!problem()); assert.equal(rows().length, 1);
''')

    def test_a_page_that_breaks_stops_and_says_so_during_a_run_too(self):
        self.run_page(r'''
await open();
await check(PAINT);
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.equal(state(), "Stopped"); assert.ok($("main-body").inert); assert.ok(locked(run()));
assert.equal(document.activeElement, $("btn-close")); assert.match(note(), /^The page stopped working, so nothing can be changed/);
assert.equal(spoken[spoken.length - 1], note()); assert.ok(reported().includes("boom"));
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 1);
tap(run()); nothingWaits("apply");
''')
        self.run_page(r'''
await open();
await check(PAINT);
tap(run());
windowEvent("error", {message: "boom", error: new Error("boom")});
assert.match(note(), /^The page stopped working while Revit was making the change\. Look at the project; one Undo takes the change back\./);
assert.equal(document.activeElement, $("btn-close")); assert.ok(!locked($("btn-close")));
assert.ok(!windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented, "so the window asks to close");
windowEvent(NS + ":close-request", {cancelable: true}); assert.equal(sent("close_window").length, 1, "it need not wait for Revit");
await serve("apply");
assert.equal(note(), "The page stopped working. Revit made the change: Finish Legend: 1 row added. One Undo takes it back. " +
  "Close this window and run the tool again.");
assert.equal(spoken[spoken.length - 1], note());
assert.ok($("main-body").inert && !shown("result")); assert.equal(state(), "Stopped");
tap($("btn-close")); assert.equal(sent("close_window").length, 2);
nothingWaits("preview");
''')
        for spoil in ('await control("refuses");', 'await control("away", true);', 'await control("repaint", PAINT, [1, 2, 3]);'):
            with self.subTest(spoil):
                self.run_page(r'''
await open();
await check(PAINT);
''' + spoil + r'''
tap(run());
windowEvent("error", {message: "boom", error: new Error("boom")});
await serve("apply");
assert.equal(note(), "The page stopped working. Nothing was changed. Close this window and run the tool again.");
assert.ok($("main-body").inert && !shown("result")); nothingWaits("init_data");
''')

    def test_escape_asks_before_it_throws_work_away(self):
        self.run_page(r'''
await open();
type($("search"), "pt");
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented);
assert.equal($("search").value, ""); nothingWaits("close_window");
await check(PAINT);
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented);
assert.ok(dialog()); assert.match(dialog().textContent, /Close Material Legend\?/);
assert.equal(document.activeElement, dialogButtons()[0], "Enter alone doesn't close");
tap(dialogButtons()[0]); await flush();
assert.ok(!dialog()); nothingWaits("close_window");
key($("btn-read"), "Escape"); assert.ok(dialog());
tap(dialogButtons()[1]); await flush();
assert.equal(sent("close_window").length, 1);
''')

    def test_escape_without_changes_closes_and_close_never_asks(self):
        self.run_page(r'''
await open();
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented);
assert.ok(!dialog()); assert.equal(sent("close_window").length, 1);
await check(PAINT);
tap($("btn-close")); assert.ok(!dialog()); assert.equal(sent("close_window").length, 2);
windowEvent(NS + ":close-request", {cancelable: true}); assert.ok(!dialog()); assert.equal(sent("close_window").length, 3);
tap(run()); await serve("apply"); await serve();
assert.ok(windowEvent(NS + ":escape", {cancelable: true}).defaultPrevented);
assert.ok(!dialog(), "it has been made");
''')

    def test_outside_revit_it_says_so(self):
        self.run_page(r'''
assert.match(note(), /^This window needs Revit\./); assert.equal(state(), "Stopped");
''', before="delete window.chrome.webview; window.chrome = {};")

    def test_the_second_firm_runs_the_same_page(self):
        self.run_page(r'''
await open();
await check(PAINT, STONE);
tap(run()); await serve("apply");
assert.equal($("result-title").textContent, "Done");
''', name="quillmoor")


if __name__ == "__main__":
    unittest.main()
