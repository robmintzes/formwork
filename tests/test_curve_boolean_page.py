# SPDX-License-Identifier: MIT
"""Curve Boolean's page: the generated HTML and scripts over a stand-in document, talking to the web kit's own bridge and
canvas navigation. Every call that the page makes is answered by the tool's real Python on the stand-in Revit, over a pipe,
when the test lets it through. The look is reviewed in a browser."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from formwork_engine.adapters.curve_boolean import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from tests.support import revit_regions
from tests.support.curve_boolean import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_segment_slicer_page import BROWSER, HELPERS as SLICER_HELPERS
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "region-drawing.js", "tool.js")
CALL = "@@CALL "


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


def answered(host, text):
    """What the window answers to one of the page's calls, or what a command of the test does to the project."""
    if not text.startswith("!"):
        return host.message(text)[-1]
    if text == "!other-view":
        host.doc.ActiveView = revit_regions.View(host.doc, "Level 2")
    elif text == "!same-view":
        host.doc.ActiveView = host.doc.view
    elif text == "!other-option":
        host.doc.edited_option = host.doc.view.Id
    else:
        raise AssertionError(text)
    return {}


# The stand-in document knows nothing of where paths are, so what is under a point is worked out from the path data, as the
# browser would: even and odd crossings.
HIT = r'''
const readline = require("node:readline");
const replies = [], readers = [];
readline.createInterface({input: process.stdin}).on("line", line => (readers.length ? readers.shift() : v => replies.push(v))(line));
const fromPython = () => replies.length ? Promise.resolve(replies.shift()) : new Promise(resolve => readers.push(resolve));
const python = async text => { process.stdout.write("@@CALL " + text + "\n"); return JSON.parse(await fromPython()); };
'''

HELPERS = r'''
document.elementFromPoint = (x, y) => {
  const found = svg().querySelectorAll("path.cb-region").filter(node => covers(node, [x, y]));
  return found.length ? found[found.length - 1] : wrap;
};
const regionPaths = () => svg().querySelectorAll("path.cb-region").sort((a, b) => a.getAttribute("data-id") - b.getAttribute("data-id"));
const regionNode = id => regionPaths()[id];
const shapes = () => svg().querySelectorAll("path.cb-shape");
const curves = () => svg().querySelectorAll("path.cb-curve");
const seen = selector => svg().querySelectorAll(selector).filter(node => !node.classList.contains("cb-off"))
  .map(node => Number(node.getAttribute("data-id"))).sort((a, b) => a - b);
const marks = () => seen("g.cb-mark");
const dots = () => seen("path.cb-stipple");
const wheel = more => dispatch($("canvas-wrap"), "wheel", Object.assign({deltaY: -100, deltaMode: 0, clientX: 400, clientY: 250, ctrlKey: false}, more));
const numbers = () => svg().querySelectorAll("text.cb-number").filter(node => !node.hidden);
const chosen = () => regionPaths().filter(node => node.classList.contains("cb-chosen")).map(node => Number(node.getAttribute("data-id")));
function covers(node, point) {
  const d = node.getAttribute("d");
  let inside = false;
  d.split("Z").filter(Boolean).forEach(loop => {
    const points = [];
    piecesOf(loop).forEach(piece => { for (let k = 0; k <= 24; k++) points.push(onScreen(piece(k / 24))); });
    for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
      const a = points[i], b = points[j];
      if ((a[1] > point[1]) !== (b[1] > point[1]) && point[0] < a[0] + (b[0] - a[0]) * (point[1] - a[1]) / (b[1] - a[1])) inside = !inside;
    }
  });
  return inside;
}

// The page's data as it has it: what Python last said to init_data and preview.
let data = null, model = null;
const said = {};
// Lets the oldest call that waits through to Python, and hands the page the answer.
async function serve(method) {
  const message = posted.find(m => !m.answered && (!method || m.method === method));
  assert.ok(message, "nothing waits on " + (method || "Python"));
  message.answered = true;
  const reply = await python(JSON.stringify({id: message.id, method: message.method, args: message.args, kwargs: message.kwargs}));
  if (reply.ok && message.method === "init_data") data = reply.result;
  if (reply.ok && message.method === "preview") model = reply.result;
  said[message.method] = reply;
  receive({data: reply});
  await flush();
  return reply;
}
// Answers the oldest call with a failure that Python did not make.
async function fail(method, error) {
  const message = posted.find(m => !m.answered && m.method === method);
  assert.ok(message, "nothing waits on " + method);
  message.answered = true;
  receive({data: {id: message.id, ok: false, error}});
  await flush();
}
const pending = () => posted.filter(m => !m.answered && m.method !== "client_error").map(m => m.method);
async function open() {
  await flush();
  await serve("init_data");
  await serve("preview");
}
// What the page asked last, as settings.
const asked = () => clone(last("preview").kwargs.settings);
const output = () => ["lines", "fills", "masks"].filter(name => $("out-" + name).checked).join();
async function pick(id, value) { $(id).value = value; dispatch($(id), "change"); await flush(); }
async function type(value) { moveFocus($("offset")); $("offset").value = value; dispatch($("offset"), "input"); await flush(); }
const fill = name => data.fills.find(each => each.name === name).id;
const style = name => data.styles.find(each => each.name === name).id;
// The region whose point the drawing shows there.
const atOf = id => onScreen(data.regions[id].at);
// A press of the mouse moves the keyboard to what it lands on, or to what holds that, and draws no ring.
function mouse(node, type, p, more) {
  const event = dispatch(node, type, Object.assign({clientX: p[0], clientY: p[1], button: 0, detail: 1}, more));
  if (type === "mousedown" && !event.defaultPrevented && $("canvas-wrap").contains(node)) { keyboard = false; moveFocus($("canvas-wrap")); }
  return event;
}
async function press(id) { mouse(regionNode(id), "mousedown", atOf(id)); mouse(regionNode(id), "mouseup", atOf(id)); await flush(); }
async function sweep(from, ...ids) {
  const down = from === null ? $("canvas-wrap") : regionNode(from), start = from === null ? [798, 250] : atOf(from);
  mouse(down, "mousedown", start);
  for (const id of ids) mouse(regionNode(id), "mousemove", atOf(id));
  mouse(regionNode(ids[ids.length - 1]), "mouseup", atOf(ids[ids.length - 1]));
  await flush();
}
async function outside() { mouse($("canvas-wrap"), "mousedown", [2, 2]); mouse($("canvas-wrap"), "mouseup", [2, 2]); await flush(); }
async function choose(...ids) { for (const id of ids) await press(id); while (pending().includes("preview")) await serve("preview"); }
const dialog = () => document.body.querySelectorAll(".ws-dialog")[0] || null;
const escape = () => { const event = new CustomEvent("bimxbert:escape", {cancelable: true}); window.dispatchEvent(event); return event.defaultPrevented; };
const banner = () => $("why").hidden ? "" : $("why").textContent;
const lastSaid = () => spoken[spoken.length - 1];
'''


class NodeCase(unittest.TestCase):
    def run_page(self, body, query="", name="bimxbert", before=""):
        files = rendered(name)
        kit = assets(name)
        code = "\n".join((
            STAND_IN,
            "const NS = " + json.dumps(name) + ";",
            "const BODY = " + json.dumps(body_of(files["tool.html"])) + ";",
            "const FIXTURES = {};",
            DOM,
            BROWSER,
            HIT,
            kit["bridge.js"], kit["tool-ui.js"], kit["motion.js"], kit["canvas-nav.js"], before,
            files["region-drawing.js"], files["tool.js"],
            SLICER_HELPERS,
            # In a scope of their own, where they can take the place of the other page's.
            "(async () => {", HELPERS, body, "process.exit(0);})().catch(error => { console.error(error); process.exit(1); });",
        ))
        host = PreviewHost(profile(name), query)
        try:
            with tempfile.TemporaryDirectory(prefix="formwork-boolean-page-") as folder:
                script, errors = Path(folder, "page.js"), Path(folder, "errors.txt")
                script.write_text(code, encoding="utf-8")
                with errors.open("w", encoding="utf-8") as sink:
                    node = subprocess.Popen(["node", str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=sink, text=True, encoding="utf-8")
                    timer = threading.Timer(90, node.kill)
                    timer.start()
                    out = []
                    try:
                        for line in node.stdout:
                            if line.startswith(CALL):
                                node.stdin.write(json.dumps(answered(host, line[len(CALL):].rstrip("\n"))) + "\n")
                                node.stdin.flush()
                            else:
                                out.append(line)
                        node.wait()
                    finally:
                        timer.cancel()
                        if node.poll() is None:
                            node.kill()
                        node.stdin.close()
                        node.stdout.close()
                self.assertEqual(node.returncode, 0, "".join(out) + errors.read_text(encoding="utf-8")[-4000:])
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
                    self.assertNotIn("innerHTML", content)
                    if file != "tool.css":
                        self.assertNotIn("—", content)             # no em dashes in what a person reads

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
                links = set(re.findall(r"https://([\w.-]+)", page))
                self.assertLessEqual(links, {values["assets_host"], values["tool_host"]})

    def test_the_page_uses_the_kits_parts_and_the_tool_carries_its_files(self):
        page = rendered()["tool.html"]
        for part in ('class="ws-header"', 'class="ws-wordmark"', 'class="ws-motion"', 'data-usage="one-time"', "ws-divider", "ws-actions",
                     "ws-segment", "ws-check", "ws-canvas", "ws-caption", "/bridge.js", "/tool-ui.js", "/motion.js", "/canvas-nav.js",
                     "/workspace.css", '<svg id="drawing"'):
            self.assertIn(part, page)
        self.assertLess(page.index('/canvas-nav.js"'), page.index('src="region-drawing.js"'))
        self.assertLess(page.index('src="region-drawing.js"'), page.index('src="tool.js"'))
        files = dict(TOOL.files)
        for file in PAGE_FILES:
            self.assertIn(file, files)
        self.assertEqual(page.count('class="ws-step__index" aria-hidden="true"'), 3)

    def test_text_is_at_least_twelve_pixels(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            sizes = [float(size) for size in re.findall(r"font(?:-size)?:[^;{}]*?(\d+(?:\.\d+)?)px", css)]
            self.assertTrue(all(size >= 12 for size in sizes), sizes)

    def test_the_stylesheet_lets_a_fills_own_color_show(self):
        """A color comes as the path's attribute, which any rule for its fill overrides."""
        css = re.sub(r"/\*.*?\*/", "", rendered()["tool.css"], flags=re.S)
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
            if not re.search(r"(?<![\w-])fill:", body):
                continue
            for selector in selectors.split(","):
                part = selector.strip().split()[-1]
                if part.startswith((".cb-region", ".cb-shape")) and ".cb-shape__core" not in part:
                    self.assertTrue(":not(.cb-colored)" in part or "svg:not(.cb-only)" in selector,
                                    selector.strip() + " takes a color away")

    def test_every_drawn_tone_is_at_least_three_to_one_on_the_card(self):
        def luminance(color):
            parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            return sum(w * (v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4) for w, v in zip((0.2126, 0.7152, 0.0722), parts))

        for name in PROFILES:
            shell = assets(name)["tool.css"]
            color = {key: re.search(r"--%s-color-%s: (#[0-9a-fA-F]{6});" % (name, key), shell).group(1)
                     for key in ("text-primary", "text-secondary", "surface-card", "accent-default", "focus-ring")}
            card = luminance(color.pop("surface-card"))
            for key, tone in color.items():
                with self.subTest(profile=name, tone=key):
                    self.assertGreaterEqual((card + 0.05) / (luminance(tone) + 0.05), 3)

    def test_unavailable_buttons_keep_text_that_can_be_read(self):
        css = rendered()["tool.css"]
        self.assertRegex(css, r'\.cb \.btn--primary\[aria-disabled="true"\] \{[^}]*opacity: 1')
        self.assertRegex(css, r'\.cb \.btn--secondary\[aria-disabled="true"\] \{[^}]*opacity: 1')

    def test_a_short_narrow_window_keeps_the_two_buttons_in_view(self):
        css = rendered()["tool.css"]
        short = re.search(r"@media \(max-width: 760px\) and \(max-height: 560px\) \{(.*?)\n\}", css, flags=re.S).group(1)
        self.assertIn(".cb .ws-actions { display: contents; }", short)
        self.assertRegex(short, r"\.cb-buttons \{ position: sticky; bottom: 0;")
        # A problem stands in that foot, above the two buttons.
        self.assertRegex(short, r"\.cb \.ws-actions:has\(\.problem\) \{ display: flex;")
        self.assertRegex(short, r"\.cb \.ws-actions:has\(\.problem\) \.ws-actions__note \{ order: -1; flex: 0 0 100%;")

    def test_the_hint_and_the_dots_take_no_click(self):
        css = rendered()["tool.css"]
        self.assertRegex(css, r"\.cb-hint \{[^}]*pointer-events: none")
        self.assertRegex(css, r"\.cb-mark, \.cb-stipple \{ pointer-events: none; \}")
        self.assertIn(".cb-off { display: none; }", css)

    def test_what_a_screen_reader_hears_says_areas(self):
        page = rendered()["tool.html"]
        labels = re.findall(r'aria-label="([^"]*)"', page)
        for label in ("Areas and what to make of them", "All areas", "None of the areas", "Areas"):
            self.assertIn(label, labels)
        self.assertIsNone(re.search(r"(?<!illed )(?<!asking )\b[Rr]egions?\b", " ".join(re.findall(r">([^<>]+)<", page) + labels)))
        self.assertIn("Combine areas next to each other", page)

    @unittest.skipUnless(shutil.which("node"), "Node required")
    def test_the_scripts_parse_for_both_profiles(self):
        for name in PROFILES:
            for file in ("region-drawing.js", "tool.js"):
                with self.subTest(profile=name, file=file):
                    result = subprocess.run(["node", "--check", "-"], input=rendered(name)[file], capture_output=True, text=True, encoding="utf-8")
                    self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(shutil.which("node"), "Node required")
class FirstScreenTests(NodeCase):
    def test_the_start_and_the_first_answers(self):
        self.run_page(r'''
assert.equal(note(), "Reading the curves…"); assert.equal(state(), "Reading the curves…");
assert.ok(locked(run())); assert.ok($("main-body").inert);
assert.equal(spoken.length, 0, "nothing is said before the first answer");
await flush();
assert.deepEqual(pending(), ["init_data"]);
await serve("init_data");
assert.deepEqual(pending(), ["preview"]);
assert.deepEqual(asked(), {selected: [], output: "lines", combine: true, delete: false, fill: data.fills[0].id, given: {}, style: null, offset: "0"});
assert.equal(spoken.length, 0);
await serve("preview");
assert.ok(!$("main-body").inert);
assert.equal(regionPaths().length, 4); assert.equal(curves().length, 9); assert.equal(shapes().length, 0);
regionPaths().forEach(node => assert.equal(node.getAttribute("fill-rule"), "evenodd"));
assert.deepEqual(chosen(), []); assert.deepEqual(marks(), []); assert.equal(numbers().length, 0, "no numbers until the keyboard is used");
assert.equal($("count-words").textContent, "0 of 4 areas chosen.");
assert.equal(label(), "Make lines"); assert.ok(locked(run()) && !run().disabled);
assert.equal(note(), "Click the areas you want to use."); assert.ok(!problem(), "choosing none is no mistake");
assert.equal(state(), "Nothing made yet");
assert.equal(output(), "lines");
assert.ok(!$("out-fills").disabled && !$("lbl-fills").hidden && !$("lbl-masks").hidden && !shown("output-note"));
assert.equal($("lines-words").textContent, "Detail lines, in the style of the curves they are pieces of.");
assert.ok(shown("lines-words") && !shown("fill-block") && !shown("style-block"));
assert.ok($("chk-combine").checked && !$("chk-delete").checked && !shown("delete-words"));
assert.equal($("combine-words").textContent, "One outline goes around areas that touch.");
assert.equal($("offset").value, "0"); assert.equal(banner(), "");
assert.deepEqual(spoken, ["4 areas found. Click the areas you want to use."]);
assert.equal(sent("client_error").length, 0);
''')

    def test_many_regions_and_ellipses_and_a_family_and_a_project_without_fill_types(self):
        self.run_page(r'''
await open();
assert.equal(regionPaths().length, 49); assert.equal(curves().length, 12);
assert.equal($("count-words").textContent, "0 of 49 areas chosen.");
''', query="flower")
        self.run_page(r'''
await open();
assert.equal(regionPaths().length, 8); assert.equal(curves().length, 3);
assert.ok(curves().some(node => /A/.test(node.getAttribute("d"))), "an ellipse stays one");
''', query="round")
        self.run_page(r'''
await open();
assert.equal(output(), "lines");
assert.ok($("lbl-fills").hidden && $("lbl-masks").hidden && !$("lbl-lines").hidden);
assert.equal($("output-note").textContent, data.note); assert.ok(shown("output-note"));
assert.ok(data.note.includes("Revit 2024 or later"), data.note);
assert.equal($("lines-words").textContent, "Symbolic lines, in the style of the curves they are pieces of.");
''', query="old")
        self.run_page(r'''
await open();
assert.ok($("lbl-fills").hidden && !$("lbl-masks").hidden);
assert.equal($("output-note").textContent, "This project has no filled region types yet.");
assert.equal(asked().fill, null);
tap($("out-masks")); await serve("preview");
assert.ok(shown("style-block") && !shown("fill-block"));
''', query="plain")

    def test_a_window_outside_revit_says_so(self):
        self.run_page(r'''
await flush();
assert.equal(note(), "This window needs Revit. Run Curve Boolean from its button.");
assert.equal(state(), "Stopped"); assert.ok(locked(run())); assert.equal(document.activeElement, $("btn-close"));
assert.equal(posted.length, 0);
''', before="window.bimxbert.hosted = false;")

    def test_a_first_reading_that_fails_can_be_tried_again(self):
        self.run_page(r'''
await flush();
await fail("init_data", "Revit no longer has the plane");
const words = "The curves could not be read: Revit no longer has the plane. Press the button to try again, or close this window and run the tool again.";
assert.equal(note(), words); assert.equal(lastSaid(), words);
assert.ok(problem() && !locked(run()) && !locked($("btn-close")) && $("main-body").inert);
assert.equal(label(), "Try again"); assert.equal(state(), "Curves not read");
assert.equal(document.activeElement, $("btn-close"));
assert.equal(sent("client_error").length, 1);
tap(run()); tap(run());
assert.equal(sent("init_data").length, 2, "asked once");
assert.equal(label(), "Make lines"); assert.ok(locked(run()));
await serve("init_data"); await serve("preview");
assert.ok(!$("main-body").inert && !problem()); assert.equal(regionPaths().length, 4);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class ChoosingTests(NodeCase):
    def test_a_click_takes_a_region_in_or_out_and_shows_at_once(self):
        self.run_page(r'''
await open();
await press(1);
assert.deepEqual(chosen(), [1]); assert.deepEqual(marks(), [1], "a sign that does not rely on color");
assert.equal($("count-words").textContent, "1 of 4 areas chosen.");
assert.deepEqual(asked().selected, [1]);
await serve("preview");
assert.equal(label(), "Make 2 lines"); assert.ok(!locked(run()));
assert.equal(note(), "Makes 2 lines: " + model.area + ", " + model.around + " around.");
assert.equal(shapes().length, 1, "the outline of what will be made");
await press(1);
assert.deepEqual(chosen(), []); assert.deepEqual(marks(), []);
await serve("preview");
assert.ok(locked(run())); assert.equal(shapes().length, 0);
assert.equal(note(), "Click the areas you want to use.");
''')

    def test_dragging_takes_in_all_that_it_crosses_or_out(self):
        self.run_page(r'''
await open();
await sweep(3, 0);
assert.deepEqual(chosen(), [0, 3]);
while (pending().includes("preview")) await serve("preview");
await press(1);
while (pending().includes("preview")) await serve("preview");
assert.deepEqual(chosen(), [0, 1, 3]);
await sweep(1, 0);
assert.deepEqual(chosen(), [3], "begun on one that is in, it takes out");
await sweep(null, 2, 1);
assert.deepEqual(chosen(), [1, 2, 3], "begun outside, it takes in");
''')

    def test_a_fast_drag_misses_none_on_the_way(self):
        self.run_page(r'''
await open();
// From the region at the left of the circle to the one at its right in one movement of the mouse.
mouse(regionNode(3), "mousedown", atOf(3));
mouse(regionNode(2), "mousemove", atOf(2));
mouse(regionNode(2), "mouseup", atOf(2));
await flush();
assert.ok(chosen().includes(0), "what lies between is crossed too: " + chosen());
assert.ok(chosen().includes(3) && chosen().includes(2));
''')

    def test_outside_takes_all_only_while_nothing_is_chosen(self):
        self.run_page(r'''
await open();
await outside();
assert.deepEqual(chosen(), [0, 1, 2, 3]);
await serve("preview");
assert.equal(label(), "Make 6 lines"); assert.equal($("count-words").textContent, "4 of 4 areas chosen.");
tap($("btn-none")); await serve("preview");
await choose(1, 3);
await outside();
assert.deepEqual(chosen(), [1, 3], "one stray click does not undo what was chosen");
assert.equal(pending().length, 0);
tap($("btn-all")); await serve("preview"); assert.deepEqual(chosen(), [0, 1, 2, 3], "the button still adds the rest");
tap($("btn-none"));
assert.deepEqual(chosen(), []); await serve("preview"); assert.ok(locked(run()));
tap($("btn-all"));
assert.deepEqual(chosen(), [0, 1, 2, 3]); await serve("preview"); assert.equal(label(), "Make 6 lines");
assert.equal(sent("execute").length, 0);
''')

    def test_the_middle_button_pans_and_takes_nothing(self):
        self.run_page(r'''
await open();
const before = camera().tx;
mouse(regionNode(0), "mousedown", atOf(0), {button: 1});
dispatch($("canvas-wrap"), "mousemove", {clientX: atOf(0)[0] + 30, clientY: atOf(0)[1]});
window.dispatchEvent({type: "mouseup", target: $("canvas-wrap")});
assert.deepEqual(chosen(), []); assert.equal(camera().tx, before + 30);
assert.equal(pending().length, 0);
''')

    def test_a_region_under_the_pointer_lights_up(self):
        self.run_page(r'''
await open();
mouse(regionNode(1), "mousemove", atOf(1));
assert.ok(regionNode(1).classList.contains("cb-hot"));
assert.equal(svg().querySelector("path.cb-hotline").getAttribute("d"), regionNode(1).getAttribute("d"));
dispatch($("canvas-wrap"), "mouseleave");
assert.ok(!regionNode(1).classList.contains("cb-hot"));
assert.equal(svg().querySelectorAll("path.cb-hotline").length, 0);
assert.equal(pending().length, 0, "pointing asks nothing");
''')

    def test_the_view_is_kept_and_the_buttons_frame_and_zoom(self):
        self.run_page(r'''
await open();
const fit = camera();
data.curves.forEach(curve => curve.forEach(one => [0, 0.5, 1].forEach(f => {
  const p = onScreen(along(one, f));
  assert.ok(p[0] > 10 && p[0] < 790 && p[1] > 10 && p[1] < 490, "in view: " + p);
})));
tap($("btn-zoom-in"));
const near = camera();
assert.ok(near.scale > fit.scale * 1.2);
assert.ok(Math.abs((400 - fit.tx) / fit.scale - (400 - near.tx) / near.scale) < 1e-6, "about the middle");
await choose(1);
assert.deepEqual(camera(), near, "a choice does not move the view");
tap($("btn-zoom-out"));
assert.ok(camera().scale < near.scale);
tap($("btn-fit"));
assert.deepEqual(camera(), fit);
''')

    def test_the_result_only_hides_the_rest_and_keeps_it_clickable(self):
        self.run_page(r'''
await open();
await choose(1);
tap($("chk-only"));
assert.ok(svg().classList.contains("cb-only"));
assert.equal(sent("preview").length, 2, "only the picture changes");
assert.equal(shapes().length, 1);
await press(3);
assert.deepEqual(chosen(), [1, 3]);
tap($("chk-only"));
assert.ok(!svg().classList.contains("cb-only"));
''')

    def test_the_paths_are_the_curves_and_the_regions(self):
        self.run_page(r'''
await open();
const drawn = curves();
data.curves.forEach((curve, i) => sameCurve(drawn[i].getAttribute("d"), curve[0], "curve " + i));
data.regions.forEach((region, i) => {
  const loops = regionNode(i).getAttribute("d").split("Z").filter(Boolean);
  assert.equal(loops.length, region.loops.length, "the outline and each hole");
});
assert.ok(covers(regionNode(0), atOf(0)) && !covers(regionNode(0), atOf(3)), "a hole is no part of it");
''', query="round")


    def test_an_area_too_small_for_a_check_mark_has_dots(self):
        self.run_page(r'''
await open();
await choose(0, 1, 2, 3);
assert.deepEqual(marks(), [0, 1, 2, 3]); assert.deepEqual(dots(), []);
assert.ok(svg().querySelectorAll("pattern").some(node => node.getAttribute("id") === "cb-stipple"));
// How wide and high an area is on the screen now.
const roomy = id => {
  const points = [];
  data.regions[id].loops.forEach(loop => loop.forEach(curve => { for (let k = 0; k <= 40; k++) points.push(onScreen(along(curve, k / 40))); }));
  return [0, 1].every(axis => Math.max(...points.map(p => p[axis])) - Math.min(...points.map(p => p[axis])) >= 24);
};
for (let i = 0; i < 20; i++) tap($("btn-zoom-out"));
const small = [0, 1, 2, 3].filter(id => !roomy(id));
assert.ok(small.length && small.length < 4, "some of each: " + small);
assert.deepEqual(dots(), small, "what has no mark has dots, which take no color to see");
assert.deepEqual(marks(), [0, 1, 2, 3].filter(roomy));
assert.equal(chosen().length, 4);
tap($("btn-fit"));
assert.deepEqual(marks(), [0, 1, 2, 3]); assert.deepEqual(dots(), []);
''')

    def test_the_drawing_says_what_to_do_first(self):
        self.run_page(r'''
assert.ok(!shown("hint"));
await open();
assert.ok(shown("hint"));
assert.equal($("hint").textContent, "Click the areas you want to use");
assert.ok(!$("canvas-wrap").contains($("hint")));
await choose(1);
assert.ok(!shown("hint"));
tap($("btn-none"));
assert.ok(shown("hint"));
''')

    def test_the_sentences_about_keys_show_while_the_drawing_has_the_keyboard(self):
        self.run_page(r'''
await open();
const unseen = () => $("key-words").classList.contains("sr-only");
assert.equal($("click-words").textContent, "Click an area to use it, or drag across several.");
assert.ok(unseen() && !$("key-words").hidden, "out of sight, and still read with the drawing");
assert.equal($("canvas-wrap").getAttribute("aria-describedby"), "canvas-keys");
assert.ok(/drag across several\.\s*Keys: arrows go from area to area, Space takes one in or out\. Zoom: .* Pan: /.test($("canvas-keys").textContent), $("canvas-keys").textContent);
keyboard = true; moveFocus($("canvas-wrap"));
assert.ok(!unseen());
moveFocus(document.body);
assert.ok(unseen());
await press(1);
assert.ok(unseen(), "a click is not the keyboard");
''')

    def test_the_wheel_scrolls_the_page_in_one_column_until_the_drawing_is_used(self):
        self.run_page(r'''
await open();
const fit = camera();
assert.ok(!wheel().defaultPrevented, "the page scrolls"); assert.deepEqual(camera(), fit);
assert.ok(wheel({ctrlKey: true}).defaultPrevented); assert.ok(camera().scale > fit.scale, "with Ctrl it zooms");
await press(1);
let before = camera().scale;
assert.ok(wheel().defaultPrevented); assert.ok(camera().scale > before, "after a click");
moveFocus($("offset"));
assert.ok(!wheel().defaultPrevented);
keyboard = true; moveFocus($("canvas-wrap"));
before = camera().scale;
assert.ok(wheel().defaultPrevented); assert.ok(camera().scale > before, "with the keyboard");
''', before="narrow = true;")
        self.run_page(r'''
await open();
const before = camera().scale;
assert.ok(wheel().defaultPrevented); assert.ok(camera().scale > before, "two columns: always");
''')

    def test_the_zoom_ends_at_a_quarter_and_at_64_times_the_size_that_fits(self):
        self.run_page(r'''
await open();
const fit = camera().scale, is = times => assert.ok(Math.abs(camera().scale / fit - times) < 1e-9, camera().scale / fit + " != " + times);
for (let i = 0; i < 30; i++) tap($("btn-zoom-in"));
is(64);
const at = camera();
keydown("+"); wheel(); tap($("btn-zoom-in"));
assert.deepEqual(camera(), at, "the view stays where it is");
tap($("btn-zoom-out")); assert.ok(camera().scale < at.scale);
for (let i = 0; i < 40; i++) tap($("btn-zoom-out"));
is(0.25);
keydown("-"); wheel({deltaY: 100}); is(0.25);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class KeyboardTests(NodeCase):
    def test_the_drawing_is_one_tab_stop_that_goes_from_region_to_region(self):
        self.run_page(r'''
await open();
const wrap = $("canvas-wrap");
assert.equal(wrap.getAttribute("tabindex"), "0"); assert.equal(wrap.getAttribute("role"), "listbox");
assert.equal(wrap.getAttribute("aria-multiselectable"), "true");
assert.equal(svg().querySelectorAll("[tabindex]").length, 0, "one stop");
keyboard = true; moveFocus(wrap);
const cursor = () => document.getElementById(wrap.getAttribute("aria-activedescendant"));
assert.ok(cursor(), "a region has the keyboard");
assert.equal(cursor().getAttribute("role"), "option");
assert.ok(svg().classList.contains("cb-keys")); assert.equal(numbers().length, 4, "numbered while the keyboard is there");
assert.equal(numbers().map(n => n.textContent).sort().join(), "1,2,3,4");
assert.ok(/^Area 1 of 4, [\d.]+ SF, not chosen$/.test(cursor().getAttribute("aria-label")), cursor().getAttribute("aria-label"));
assert.equal(svg().querySelectorAll("path.cb-cursor").length, 1);
keydown("ArrowRight");
assert.ok(cursor().getAttribute("aria-label").startsWith("Area 2 of 4, "));
keydown("ArrowDown"); assert.ok(cursor().getAttribute("aria-label").startsWith("Area 3 of 4, "));
keydown("ArrowUp"); keydown("ArrowLeft"); assert.ok(cursor().getAttribute("aria-label").startsWith("Area 1 of 4, "));
keydown("ArrowLeft"); assert.ok(cursor().getAttribute("aria-label").startsWith("Area 4 of 4, "), "round");
keydown("Home"); keydown("End"); assert.ok(cursor().getAttribute("aria-label").startsWith("Area 4 of 4, "));
const id = Number(cursor().getAttribute("data-id"));
const event = keydown(" ");
assert.ok(event.defaultPrevented, "space does not scroll the page");
assert.deepEqual(chosen(), [id]);
assert.equal(cursor().getAttribute("aria-selected"), "true");
assert.ok(cursor().getAttribute("aria-label").endsWith(", chosen"));
await serve("preview");
keydown("Enter");
assert.deepEqual(chosen(), []);
await serve("preview");
moveFocus(document.body);
assert.equal(numbers().length, 0, "numbers go with the keyboard");
assert.equal(svg().querySelectorAll("path.cb-cursor").length, 0);
''')

    def test_a_click_brings_no_numbers_and_shift_arrows_pan(self):
        self.run_page(r'''
await open();
await press(1);
assert.equal(numbers().length, 0);
assert.equal(document.activeElement, $("canvas-wrap"), "a click brings the keyboard to the drawing");
const before = camera().tx;
keydown("ArrowRight", {shiftKey: true});
assert.equal(camera().tx, before - 24);
keydown("+"); assert.ok(camera().scale > 0);
keydown("f");
''')

    def test_the_cursor_is_brought_into_view(self):
        self.run_page(r'''
await open();
for (let i = 0; i < 12; i++) tap($("btn-zoom-in"));
keydown("ArrowRight"); keydown("ArrowRight");
const id = Number(document.getElementById($("canvas-wrap").getAttribute("aria-activedescendant")).getAttribute("data-id"));
const p = atOf(id);
assert.ok(p[0] >= 16 && p[0] <= 784 && p[1] >= 16 && p[1] <= 484, "in view: " + p);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class OutputTests(NodeCase):
    def test_what_comes_and_goes_with_each_output(self):
        self.run_page(r'''
await open();
await choose(0, 3);
tap($("out-fills"));
assert.equal(asked().output, "fills");
assert.ok(shown("fill-block") && shown("style-block") && !shown("lines-words"));
assert.equal($("sel-fill").querySelectorAll("option").map(o => o.textContent).join(), "Carpet,Wood 2,Wood 10");
assert.equal(Number($("sel-fill").value), fill("Carpet"));
assert.equal($("sel-style").querySelectorAll("option").map(o => o.textContent).join(), "As Revit draws it,Medium Lines,Thin Lines");
assert.equal($("sel-style").value, "");
await serve("preview");
assert.equal(label(), "Make 1 filled region");
assert.ok(note().startsWith("Makes 1 filled region: "), note());
assert.equal(regionNode(0).getAttribute("fill"), "#c83c3c", "the color of its type");
assert.equal($("swatch-fill").querySelector("rect").getAttribute("fill"), "#c83c3c");
await pick("sel-fill", String(fill("Wood 2")));
assert.equal(asked().fill, fill("Wood 2"));
const wood = regionNode(0).getAttribute("fill");
assert.ok(wood.startsWith("url(#"), "hatched: " + wood);
assert.equal($("swatch-fill").querySelector("path").getAttribute("stroke"), "#785028");
await serve("preview");
await pick("sel-fill", String(fill("Wood 10")));
assert.equal(regionNode(0).getAttribute("fill"), null, "a type without a color has none");
await serve("preview");
await pick("sel-style", String(style("Thin Lines")));
assert.equal(asked().style, style("Thin Lines"));
await serve("preview");
tap($("out-masks"));
assert.ok(!shown("fill-block") && shown("style-block") && !shown("lines-words"));
assert.equal(regionNode(0).getAttribute("fill"), null);
await serve("preview");
assert.equal(label(), "Make 1 masking region");
tap($("out-lines"));
assert.ok(!shown("style-block") && shown("lines-words"));
await serve("preview");
assert.equal(label(), "Make " + model.what); assert.ok(model.what.endsWith(" lines"));
''')

    def test_combine_says_what_it_does_either_way(self):
        self.run_page(r'''
await open();
await choose(0, 1, 2, 3);
assert.equal(label(), "Make 6 lines");
tap($("chk-combine"));
assert.equal($("combine-words").textContent, "Each area gets its own outline.");
assert.equal(asked().combine, false);
await serve("preview");
assert.equal(label(), "Make " + model.what); assert.notEqual(model.what, "6 lines");
''')

    def test_delete_says_that_all_curves_go(self):
        self.run_page(r'''
await open();
await choose(1);
tap($("chk-delete"));
assert.equal($("delete-words").textContent, "All 9 curves go, also those that no area uses. One Undo brings them back.");
assert.ok(shown("delete-words"));
assert.equal(asked().delete, true);
await serve("preview");
assert.ok(note().endsWith(" around. Deletes the curves you selected."), note());
tap($("chk-delete")); await serve("preview");
assert.ok(!shown("delete-words") && !note().includes("Deletes"));
''')

    def test_other_types_for_single_regions_and_taking_them_back(self):
        self.run_page(r'''
await open();
tap($("out-fills")); await serve("preview");
assert.ok(shown("chk-another-row") && !shown("another-block") && !shown("types-block"));
tap($("chk-another"));
assert.ok(shown("another-block") && shown("types-block") === false);
assert.equal(Number($("sel-other").value), fill("Wood 2"), "another than the one for all");
assert.equal(sent("preview").length, 2, "nothing has changed yet");
await press(1);
assert.deepEqual(chosen(), [1]);
assert.deepEqual(asked().given, {"1": fill("Wood 2")});
await serve("preview");
await press(1);
assert.deepEqual(chosen(), [1], "it gives the type, and takes nothing out");
assert.equal(regionNode(1).getAttribute("fill").slice(0, 4), "url(");
await pick("sel-other", String(fill("Wood 10")));
await press(1);
assert.deepEqual(asked().given, {"1": fill("Wood 10")});
await serve("preview");
await press(3);
await serve("preview");
tap($("chk-another"));
assert.ok(!shown("another-block") && shown("types-block"), "the types that are in use stay in sight");
await press(2);
await serve("preview");
const rows = () => $("types").querySelectorAll("li").map(li => li.textContent);
assert.deepEqual(rows(), ["Carpet, 1 area", "Wood 10, 2 areas"]);
assert.equal($("types").querySelectorAll("svg").length, 2);
assert.equal(new Set(model.shapes.map(shape => shape.fill)).size, 2);
moveFocus($("btn-one-type"));
tap($("btn-one-type"));
assert.deepEqual(asked().given, {});
assert.ok(!shown("types-block"));
assert.equal(document.activeElement, $("chk-another"), "the button goes, the keyboard does not");
await serve("preview");
assert.deepEqual(chosen(), [1, 2, 3]);
''')

    def test_another_type_says_how_to_take_areas_out_again(self):
        self.run_page(r'''
await open();
tap($("out-fills")); await serve("preview");
const give = "Click an area to give it the other type. To take areas out again, uncheck 'Give some areas another fill type'.";
const use = "Click an area to use it, or drag across several.";
assert.equal($("chk-another-row").textContent.trim(), "Give some areas another fill type");
assert.equal($("other-words").textContent, "Click an area to give it this type. Uncheck the box above to take areas out again.");
assert.equal($("click-words").textContent, use);
tap($("chk-another"));
assert.equal($("click-words").textContent, give);
assert.equal($("space-words").textContent, "Space gives it this type");
escape();
assert.equal($("click-words").textContent, use);
assert.equal($("space-words").textContent, "Space takes one in or out");
''')

    def test_the_offset_says_what_a_length_looks_like_here(self):
        self.run_page(r'''
await open();
assert.ok(data.example);
assert.equal($("offset-words").textContent, "A length, such as " + data.example + ". Positive is larger, negative is smaller.");
''')

    def test_the_button_says_that_the_curves_go_until_other_curves_are_picked(self):
        self.run_page(r'''
await open();
tap($("chk-delete")); await serve("preview");
assert.equal(label(), "Make lines, delete 9 curves"); assert.ok(locked(run()));
await choose(1);
assert.equal(label(), "Make 2 lines, delete 9 curves");
tap($("btn-pick")); await serve("pick_again");
await serve("init_data"); await serve("preview");
assert.ok(!$("chk-delete").checked && !shown("delete-words"), "it was meant for the curves from before");
assert.equal(asked().delete, false); assert.equal(label(), "Make lines");
// A pick that can't be used leaves the old curves, and what was said about them.
tap($("chk-delete")); await serve("preview");
tap($("btn-pick")); await serve("pick_again");
assert.equal(said.pick_again.result.picked, false);
assert.ok($("chk-delete").checked);
assert.equal(label(), "Make lines, delete 4 curves");
''')

    def test_a_region_that_is_taken_out_loses_its_type(self):
        self.run_page(r'''
await open();
tap($("out-fills")); await serve("preview");
tap($("chk-another"));
await press(1); await serve("preview");
tap($("chk-another"));
await press(1); await serve("preview");
assert.deepEqual(chosen(), []); assert.deepEqual(asked().given, {});
tap($("chk-another"));
await press(1); await serve("preview");
tap($("btn-none"));
assert.deepEqual(asked().given, {});
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class SendingTests(NodeCase):
    def test_typing_is_asked_after_a_pause_and_a_click_at_once(self):
        self.run_page(r'''
await open();
await choose(3);
const count = sent("preview").length;
await type("1");
await wait(199); assert.equal(sent("preview").length, count);
await type("1\"");
await wait(199); assert.equal(sent("preview").length, count, "200 ms after the last letter");
await wait(1); assert.equal(sent("preview").length, count + 1);
assert.equal(asked().offset, "1\"");
await serve("preview");
assert.equal(model.shapes.length, 1);
assert.equal(label(), "Make 4 lines");
assert.ok(!$("offset").hasAttribute("aria-invalid"));
''')

    def test_a_wrong_offset_is_said_and_marked(self):
        self.run_page(r'''
await open();
await choose(3);
await type("wide");
await wait(200);
await serve("preview");
assert.equal(note(), model.problem); assert.ok(model.problem.startsWith("Enter the offset as a length"));
assert.ok(problem() && locked(run()));
assert.equal(label(), "Make lines");
assert.equal($("offset").getAttribute("aria-invalid"), "true");
assert.ok($("offset").getAttribute("aria-describedby").includes("note-words"));
tap(run());
assert.equal(sent("execute").length, 0); assert.equal(lastSaid(), note());
await type("0"); await wait(200); await serve("preview");
assert.ok(!$("offset").hasAttribute("aria-invalid") && !problem() && !locked(run()));
assert.ok(!$("offset").getAttribute("aria-describedby").includes("note-words"));
''')

    def test_one_call_at_a_time_and_only_the_last_answer_counts(self):
        self.run_page(r'''
await open();
await press(1);
await press(3);
await press(0);
assert.equal(pending().length, 1, "one call at a time");
assert.deepEqual(asked().selected, [1]);
assert.equal(chosen().join(), "0,1,3", "clicks show at once");
await serve("preview");
assert.equal(label(), "Make lines", "the old answer is not shown");
assert.deepEqual(asked().selected, [0, 1, 3]);
assert.equal(pending().length, 1);
await serve("preview");
assert.ok(label().startsWith("Make ") && label().endsWith(" lines") && label() !== "Make lines", label());
assert.equal(pending().length, 0);
''')

    def test_a_press_while_the_preview_is_updating_waits_and_never_runs_by_itself(self):
        self.run_page(r'''
await open();
await choose(1);
await press(3);
assert.equal(label(), "Make 2 lines");
tap(run());
assert.equal(sent("execute").length, 0);
assert.equal(note(), "The preview is updating. Check it, then press the button again.");
assert.equal(lastSaid(), note());
await serve("preview");
assert.equal(sent("execute").length, 0);
assert.ok(note().startsWith("Check the preview, then press again. Makes "), note());
tap(run());
assert.equal(sent("execute").length, 1);
assert.equal(last("execute").kwargs.revision, model.revision);
''')

    def test_a_slow_preview_says_so(self):
        self.run_page(r'''
await open();
await choose(1);
await press(3);
await wait(399); assert.equal(state(), "Nothing made yet");
await wait(1); assert.equal(state(), "Updating the preview…");
assert.equal(note(), "Updating the preview…"); assert.ok($("canvas-wrap").classList.contains("cb-stale"));
await serve("preview");
assert.ok(!$("canvas-wrap").classList.contains("cb-stale")); assert.equal(state(), "Nothing made yet");
''')

    def test_a_preview_that_fails_can_be_tried_again(self):
        self.run_page(r'''
await open();
await press(1);
await fail("preview", "Revit is busy");
assert.equal(note(), "The preview could not be made: Revit is busy. Press the button to try again.");
assert.ok(problem() && !locked(run())); assert.equal(label(), "Try again"); assert.equal(state(), "Preview not current");
assert.equal(lastSaid(), note()); assert.equal(chosen().join(), "1", "what was chosen stays");
assert.equal(sent("client_error").length, 1);
tap(run());
assert.equal(sent("execute").length, 0);
assert.equal(pending().join(), "preview");
await serve("preview");
assert.ok(!problem()); assert.equal(label(), "Make 2 lines");
''')

    def test_announcements_do_not_repeat_what_did_not_change(self):
        self.run_page(r'''
await open();
await choose(1);
await wait(500);
assert.equal(lastSaid(), "Makes 2 lines: " + model.area + ", " + model.around + " around.");
const heard = spoken.length;
await pick("sel-style", "");
while (pending().includes("preview")) await serve("preview");
await wait(500);
assert.equal(spoken.length, heard);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class PickAgainTests(NodeCase):
    def test_other_curves_keep_the_choices_but_no_regions(self):
        self.run_page(r'''
await open();
tap($("out-fills")); await serve("preview");
await pick("sel-fill", String(fill("Wood 2"))); await serve("preview");
tap($("chk-combine")); await serve("preview");
await choose(0, 1);
tap($("btn-pick"));
assert.equal(pending().join(), "pick_again"); assert.equal(state(), "Picking in Revit");
assert.ok(locked(run()) && locked($("btn-pick")));
tap($("btn-pick"));
assert.equal(sent("pick_again").length, 1);
await serve("pick_again");
assert.deepEqual(said.pick_again.result, {picked: true});
assert.equal(pending().join(), "init_data");
assert.ok(locked(run()));
await serve("init_data"); await serve("preview");
assert.equal(regionPaths().length, 1, "the square alone");
assert.deepEqual(chosen(), []); assert.deepEqual(asked().selected, []);
assert.equal(asked().output, "fills"); assert.equal(asked().fill, fill("Wood 2")); assert.equal(asked().combine, false);
assert.equal(document.activeElement, $("btn-pick"));
assert.ok(!locked($("btn-pick")));
assert.equal($("count-words").textContent, "0 of 1 area chosen.");
''')

    def test_curves_that_make_nothing_leave_the_old_ones_and_backing_out_changes_nothing(self):
        self.run_page(r'''
await open();
await choose(1);
// The second pick in this stand-in is three sides of the square.
tap($("btn-pick")); await serve("pick_again"); await serve("init_data"); await serve("preview");
tap($("btn-pick")); await serve("pick_again");
assert.equal(said.pick_again.result.picked, false);
assert.ok(said.pick_again.result.why);
assert.equal(banner(), said.pick_again.result.why + " The curves from before are still here.");
assert.equal(lastSaid(), banner());
assert.equal(note(), banner()); assert.ok(problem());
assert.equal(regionPaths().length, 1); assert.equal(pending().length, 0);
assert.ok(!locked($("btn-pick")));
await press(0);
assert.equal(banner(), "", "it goes with the next choice");
while (pending().length) await serve("preview");
const before = [label(), note(), chosen().join()];
tap($("btn-pick")); await serve("pick_again");
assert.deepEqual(said.pick_again.result, {picked: false});
assert.deepEqual([label(), note(), chosen().join()], before);
assert.equal(lastSaid(), "Nothing changed. Your curves are as they were.");
assert.equal(document.activeElement, $("btn-pick"));
assert.equal(pending().length, 0);
''')

    def test_new_curves_that_cannot_be_read_leave_nothing_to_choose(self):
        self.run_page(r'''
await open();
await choose(1);
tap($("btn-pick")); await serve("pick_again");
await fail("init_data", "Revit is busy");
assert.equal(label(), "Try again");
await press(0);
tap($("btn-all"));
assert.equal(pending().length, 0, "the regions on screen are not Python's anymore");
tap(run());
await serve("init_data"); await serve("preview");
assert.equal(regionPaths().length, 1); assert.ok(!problem());
''')

    def test_a_view_where_nothing_can_be_picked_says_so(self):
        self.run_page(r'''
await open();
await choose(1);
tap($("btn-pick"));
await fail("pick_again", "Nothing can be picked in this view. Open the view that the curves are drawn in.");
assert.equal(banner(), "Nothing can be picked in this view. Open the view that the curves are drawn in.");
assert.equal(lastSaid(), banner());
assert.equal(chosen().join(), "1"); assert.ok(!locked(run()) && !locked($("btn-pick")));
assert.equal(document.activeElement, $("btn-pick"));
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class RunTests(NodeCase):
    def test_a_result_that_is_made_closes_the_window_without_a_word(self):
        self.run_page(r'''
await open();
await choose(1);
tap(run());
assert.deepEqual(last("execute").kwargs, {revision: model.revision});
assert.ok($("main-body").inert && locked(run()) && locked($("btn-close")));
assert.equal(state(), "Making…");
tap(run()); tap($("btn-close"));
assert.equal(sent("execute").length, 1); assert.equal(sent("close_window").length, 0);
const heard = spoken.length;
await serve("execute");
assert.ok(said.execute.result.made);
assert.equal(sent("close_window").length, 1);
assert.equal(spoken.length, heard);
assert.equal(banner(), "");
''')

    def test_a_refusal_of_revit_is_said_over_the_drawing(self):
        self.run_page(r'''
await open();
tap($("out-masks")); await serve("preview");
await choose(1);
tap(run());
await serve("execute");
assert.equal(said.execute.result.made, "");
assert.ok(said.execute.result.why.startsWith("Revit can't make one of the regions"), said.execute.result.why);
assert.equal(banner(), said.execute.result.why);
assert.equal(lastSaid(), banner());
assert.equal(note(), banner(), "also in the foot, which is in sight at every size"); assert.ok(problem());
assert.ok(!$("main-body").inert && !locked(run()) && !locked($("btn-close")));
assert.equal(document.activeElement, $("canvas-wrap"), "never on the button that makes");
tap($("chk-only"));
assert.equal(note(), banner(), "until something changes");
assert.equal(chosen().join(), "1");
assert.equal(pending().length, 0, "the preview is as good as before");
assert.equal(label(), "Make 1 masking region");
assert.equal(sent("close_window").length, 0);
await press(3); await serve("preview");
assert.equal(banner(), ""); assert.ok(!problem() && note() !== said.execute.result.why, note());
''', query="refuses")

    def test_curves_that_changed_are_read_again(self):
        self.run_page(r'''
await open();
tap($("out-masks")); await serve("preview");
tap($("chk-delete")); await serve("preview");
await choose(1);
const was = regionPaths().map(node => node.getAttribute("d")).join();
tap(run());
await serve("execute");
assert.equal(said.execute.result.again, true);
assert.equal(pending().join(), "init_data");
assert.ok(locked(run()));
await serve("init_data");
assert.notEqual(regionPaths().map(node => node.getAttribute("d")).join(), was);
assert.deepEqual(chosen(), [], "the regions are others");
assert.equal(asked().output, "masks"); assert.equal(asked().delete, true, "all other choices stay");
await serve("preview");
assert.equal(banner(), "The curves have changed in Revit. Look at the areas again.");
assert.equal(note(), banner()); assert.ok(problem());
assert.ok(locked(run()) && !$("main-body").inert);
assert.equal(sent("close_window").length, 0);
''', query="changes")

    def test_another_view_in_revit_changes_nothing_here(self):
        self.run_page(r'''
await open();
await choose(1);
await python("!other-view");
tap(run());
await serve("execute");
assert.ok(said.execute.result.why.startsWith("Go back to the view Level 1"), said.execute.result.why);
assert.equal(pending().length, 0, "what the page shows is still right"); assert.equal(chosen().join(), "1");
assert.equal(banner(), said.execute.result.why); assert.ok(!locked(run()));
assert.equal(note(), banner()); assert.ok(problem());
await python("!same-view");
tap(run());
await serve("execute");
assert.equal(sent("close_window").length, 1);
''')

    def test_regions_that_come_back_as_they_were_stay_chosen(self):
        self.run_page(r'''
await open();
await choose(1);
await python("!other-option");
tap(run());
await serve("execute");
assert.ok(said.execute.result.why.startsWith("Another design option"), said.execute.result.why);
await serve("init_data");
assert.equal(chosen().join(), "1", "nothing has changed, so the choice is not thrown away");
await serve("preview");
assert.equal(banner(), said.execute.result.why);
tap(run());
await serve("execute");
assert.equal(sent("close_window").length, 1);
''')

    def test_a_call_that_fails_while_making_is_said_and_asked_again(self):
        self.run_page(r'''
await open();
await choose(1);
tap(run());
await fail("execute", "Revit is busy");
assert.equal(banner(), "Nothing was made: Revit is busy.");
assert.equal(lastSaid(), banner());
assert.equal(note(), banner(), "the foot does not say that it is still being made"); assert.ok(problem());
assert.ok(!$("main-body").inert && !locked($("btn-close")));
assert.equal(document.activeElement, $("canvas-wrap"));
assert.equal(pending().join(), "preview");
await serve("preview");
assert.ok(!locked(run()));
tap(run());
await serve("execute");
assert.equal(sent("close_window").length, 1);
''')

    def test_a_window_that_does_not_close_says_what_to_do(self):
        self.run_page(r'''
await open();
await choose(1);
tap(run());
await serve("execute");
await fail("close_window", "no");
assert.equal(note(), "This is made, but the window did not close by itself. Close it.");
assert.equal(state(), "Made"); assert.equal($("btn-close").textContent, "Close");
assert.ok(!locked($("btn-close")) && locked(run()));
assert.equal(document.activeElement, $("btn-close"));
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class EscapeTests(NodeCase):
    def test_with_nothing_to_lose_escape_is_left_to_the_window(self):
        self.run_page(r'''
await open();
assert.equal(escape(), false);
assert.equal(dialog(), null);
''')

    def test_it_leaves_another_type_first_and_then_asks(self):
        self.run_page(r'''
await open();
tap($("out-fills")); await serve("preview");
tap($("chk-another"));
await press(1); await serve("preview");
moveFocus($("sel-other"));
assert.equal(escape(), true);
assert.ok(!$("chk-another").checked && !shown("another-block"));
assert.equal(document.activeElement, $("chk-another"));
assert.equal(dialog(), null);
assert.equal(chosen().join(), "1");
assert.equal(escape(), true);
assert.ok(dialog());
assert.equal(dialog().querySelector(".ws-dialog__title").textContent, "Close Curve Boolean?");
assert.equal(dialog().querySelector(".ws-dialog__body").textContent, "Nothing is made yet from the area you chose.");
assert.equal(sent("close_window").length, 0);
assert.equal(escape(), true, "it closes the question first");
assert.equal(dialog(), null);
assert.equal(sent("close_window").length, 0);
escape();
tap(dialog().querySelectorAll("button")[1]);
await flush();
assert.equal(sent("close_window").length, 1);
''')

    def test_it_says_they_for_more_than_one_region(self):
        self.run_page(r'''
await open();
await choose(1, 3);
moveFocus($("canvas-wrap"));
dispatch($("canvas-wrap"), "keydown", {key: "Escape"});
assert.equal(dialog().querySelector(".ws-dialog__body").textContent, "Nothing is made yet from the areas you chose.");
''')

    def test_cancel_and_the_close_box_close_without_asking(self):
        self.run_page(r'''
await open();
await choose(1);
tap($("btn-close"));
assert.equal(sent("close_window").length, 1); assert.equal(dialog(), null);
const event = new CustomEvent("bimxbert:close-request", {cancelable: true});
window.dispatchEvent(event);
assert.ok(event.defaultPrevented);
assert.equal(sent("close_window").length, 2);
''')

    def test_escape_does_nothing_while_it_is_being_made(self):
        self.run_page(r'''
await open();
await choose(1);
tap(run());
assert.equal(escape(), true);
assert.equal(dialog(), null); assert.equal(sent("close_window").length, 0);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class BrokenTests(NodeCase):
    def test_a_page_that_breaks_says_so_and_leaves_cancel(self):
        for how in ('window.dispatchEvent({type: "error", message: "boom", error: {stack: "at x"}});',
                    'window.dispatchEvent({type: "unhandledrejection", reason: new Error("boom")});',
                    'await press(1); receive({data: {id: last("preview").id, ok: true, result: null}}); last("preview").answered = true; await flush();'):
            with self.subTest(how=how):
                self.run_page(r'''
await open();
''' + how + r'''
await flush();
const broken = "The page stopped working, so nothing can be changed. Close this window and run the tool again.";
assert.equal(note(), broken); assert.equal(state(), "Stopped");
assert.ok($("main-body").inert && locked(run()) && !locked($("btn-close")));
assert.ok(!shown("hint"), "nothing is asked of a window that stopped");
assert.equal(document.activeElement, $("btn-close"));
assert.equal(lastSaid(), broken);
assert.ok(sent("client_error").length >= 1);
tap(run());
assert.equal(sent("execute").length, 0);
tap($("btn-close"));
assert.equal(sent("close_window").length, 1);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class NarrowTests(NodeCase):
    def test_the_drawing_comes_first_in_one_column_and_a_locked_press_shows_why(self):
        self.run_page(r'''
await open();
const parts = $("main-body").children;
assert.ok(parts.indexOf($("preview-pane")) < parts.indexOf($("control-rail")));
tap(run());
assert.equal(lastSaid(), note());
assert.deepEqual($("action-note").scrolled, {block: "nearest"});
''', before="narrow = true;")


if __name__ == "__main__":
    unittest.main()
