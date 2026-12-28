"""Segment Slicer's page: the generated HTML and script over a stand-in document, talking to the web kit's own
bridge and canvas navigation. What the page is answered with is what the tool's real Python says on the stand-in
Revit, so a change on either side of the contract shows here. The look is reviewed in a browser."""

from __future__ import annotations

import functools
import json
import math
import re
import shutil
import subprocess
import unittest

from formwork_engine.adapters.segment_slicer import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from tests.support import revit_curves
from tests.support.revit_curves import XYZ, Arc, Ellipse, NurbSpline
from tests.support.segment_slicer import PreviewHost, picker
from tests.test_copy_filters_page import DOM, body_of
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "tool.js")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- projects of our own
class Shapes(PreviewHost):
    """One of each kind of curve, turning either way, and a cutting curve that crosses some of them."""

    @staticmethod
    def mixed(drawing):
        turn = math.radians(30)
        tilted = XYZ(math.cos(turn), math.sin(turn)), XYZ(-math.sin(turn), math.cos(turn))
        targets = [drawing.arc(0, 0, 5, 200, 460),
                   drawing.draw(Arc(XYZ(20, 0), 4, 0.0, math.radians(250), XYZ(1), XYZ(0, -1))),
                   drawing.draw(Ellipse(XYZ(40, 0), 8, 3, math.radians(-40), math.radians(300), *tilted)),
                   drawing.arc(60, 20, 3),
                   drawing.draw(NurbSpline(XYZ(70, 0), XYZ(73, 9), XYZ(77, -9), XYZ(80, 2))),
                   drawing.line(-6, -12, 82, -8)]
        return targets, [drawing.line(-10, 1, 90, 1)]


class Odd(PreviewHost):
    """A curve in both sets, a chain that branches, and nothing that a cutting curve crosses."""

    @staticmethod
    def mixed(drawing):
        shared = drawing.line(20, 0, 20, 10)
        picked = drawing.line(0, 0, 10, 0)
        drawing.line(10, 0, 15, 3), drawing.line(10, 0, 15, -3)
        picked.Pinned = True
        return [picked, shared], [shared]


class OnlyCutting(PreviewHost):
    """Every curve to slice is a cutting curve too."""

    @staticmethod
    def mixed(drawing):
        line = drawing.line(0, 0, 10, 0)
        return [line], [line]


class Whole(PreviewHost):
    """A boundary that crosses nothing: one line inside it and one outside, so deleting cuts nothing."""

    @staticmethod
    def mixed(drawing):
        return [drawing.line(2, 5, 8, 5), drawing.line(20, 5, 26, 5)], drawing.box(0, 0, 10, 10)


class Gap(PreviewHost):
    """Cutting curves that don't close, with nothing connected to them that could."""

    @staticmethod
    def mixed(drawing):
        return [drawing.line(-5, 5, 15, 5)], [drawing.line(0, 0, 0, 10), drawing.line(10, 0, 10, 10)]


# ---------------------------------------------------------------- what Python says
MODES = ("all", "inside", "outside")
EVERY = tuple((mode, targets, cutters) for mode in MODES for targets in (False, True) for cutters in (False, True))
BY_MODE = tuple((mode, False, False) for mode in MODES)


def _call(host, method, **kwargs):
    return host.message(json.dumps({"id": "1", "method": method, "kwargs": kwargs}))[-1]


def _models(host, choices):
    found = {}
    for mode, targets, cutters in choices:
        answer = _call(host, "preview", settings={"mode": mode, "add_targets": targets, "add_cutters": cutters})
        assert answer["ok"], answer
        found["{}|{:d}{:d}".format(mode, targets, cutters)] = answer["result"]
    return found


def _opening(kind=PreviewHost, query="", choices=BY_MODE, again=False, name="bimxbert"):
    host = kind(profile(name), query)
    try:
        found = {"models": _models(host, choices)}
        if again:
            assert _call(host, "pick_again")["result"] == {"picked": True}
            found["picked"] = _models(host, EVERY)
            assert _call(host, "pick_again")["result"] == {"picked": False}
    finally:
        host.close()
    return found


def _errors():
    """What the window really answers when it refuses."""
    host = PreviewHost(profile("bimxbert"))
    try:
        found = {"unseen": _call(host, "execute", revision=0)["error"]}
        model = _call(host, "preview", settings={})["result"]
        assert _call(host, "execute", revision=model["revision"])["result"] == {"accepted": True}
        found["twice"] = _call(host, "execute", revision=model["revision"])["error"]
    finally:
        host.close()
    host = PreviewHost(profile("bimxbert"))
    try:
        stuck = revit_curves.InvalidOperationException("Cannot pick here.")
        host.window.uidoc.Selection.PickObjects = picker([stuck], Exception)
        found["pick"] = _call(host, "pick_again")["error"]
    finally:
        host.close()
    return found


@functools.lru_cache(maxsize=None)
def fixtures():
    return {"mixed": _opening(choices=EVERY, again=True), "open": _opening(query="open", choices=EVERY),
            "grid": _opening(query="grid"), "apart": _opening(query="apart"), "family": _opening(query="family"),
            "dense": _opening(query="dense"), "shapes": _opening(Shapes), "odd": _opening(Odd, choices=EVERY),
            "only": _opening(OnlyCutting), "whole": _opening(Whole), "gap": _opening(Gap), "errors": _errors()}


# ---------------------------------------------------------------- the stand-in document
# What the page needs beyond the kit's stand-in and DOM: media queries, animations, frames and a canvas with a size.
BROWSER = r'''
let narrow = false;
const media = [];
window.matchMedia = query => {
  const found = {get matches() { return narrow && query.includes("max-width"); }, listeners: [],
    addEventListener(name, fn) { this.listeners.push(fn); media.push(fn); }};
  return found;
};
const animations = [];
El.prototype.getAnimations = function () { return []; };
El.prototype.animate = function (frames, options) {
  const made = {el: this, frames, options, onfinish: null, cancel() {}};
  animations.push(made);
  return made;
};
document.getAnimations = () => [];
document.documentElement = new El("html");
document.dispatchEvent = event => { document.on.filter(l => l.name === event.type).forEach(l => l.fn(event)); return true; };
window.requestAnimationFrame = fn => setTimeout(fn, 16);
window.performance = {now: () => now};
document.body.querySelectorAll("input[checked]").forEach(el => { el.checked = true; });
let size = [800, 500];
const wrap = document.getElementById("canvas-wrap");
Object.defineProperty(wrap, "clientWidth", {get: () => size[0]});
Object.defineProperty(wrap, "clientHeight", {get: () => size[1]});
wrap.rect = {left: 0, top: 0, right: 800, bottom: 500, width: 800, height: 500};
'''

HELPERS = r'''
const $ = id => document.getElementById(id);
const flush = async () => { for (let i = 0; i < 4; i++) await new Promise(resolve => setImmediate(resolve)); };
const sent = method => posted.filter(m => m.method === method);
const last = method => { const all = sent(method); assert.ok(all.length, "no " + method); return all[all.length - 1]; };
const clone = value => JSON.parse(JSON.stringify(value));
async function answer(message, result, error) {
  message.answered = true;
  receive({data: error ? {id: message.id, ok: false, error} : {id: message.id, ok: true, result}});
  await flush();
}
const waiting = method => {
  const found = sent(method).find(m => !m.answered);
  assert.ok(found, "nothing waits on " + method);
  return found;
};
const reply = (method, result) => answer(waiting(method), clone(result));
const fail = (method, error) => answer(waiting(method), null, error);
async function wait(ms) { tick(ms); await flush(); }

// A person's activation of a control, as a browser carries it out.
function tap(el) {
  assert.ok(el, "nothing to tap");
  if (el.disabled) return;
  keyboard = false;
  dispatch(el, "pointerdown");
  moveFocus(el);
  const box = el.tagName === "input" && el.type === "checkbox", radio = el.tagName === "input" && el.type === "radio";
  if (!box && !radio) return dispatch(el, "click");
  const changes = box || !el.checked;
  el.checked = box ? !el.checked : true;
  dispatch(el, "click");
  if (changes) dispatch(el, "change");
}

const spoken = [];
const announce = window[NS + "ui"].announce;
window[NS + "ui"].announce = words => { spoken.push(words); announce(words); };

const F = FIXTURES, MIX = F.mixed;
const run = () => $("btn-apply"), label = () => $("apply-label").textContent, note = () => $("note-words").textContent;
const state = () => $("tool-state").textContent;
const locked = el => el.getAttribute("aria-disabled") === "true";
const problem = () => $("action-note").classList.contains("problem");
const shown = id => !$(id).hidden;
const mode = () => ["all", "inside", "outside"].filter(name => $("mode-" + name).checked).join();
const asked = () => clone(last("preview").kwargs.settings);
const keyOf = settings => (settings.mode || "all") + "|" + (settings.add_targets ? 1 : 0) + (settings.add_cutters ? 1 : 0);
let revision = 0;
// Answers the oldest preview that waits with what Python says to what was sent.
async function serve(models) {
  const message = waiting("preview"), found = models[keyOf(message.kwargs.settings)];
  assert.ok(found, "no model for " + keyOf(message.kwargs.settings));
  await answer(message, Object.assign(clone(found), {revision: ++revision}));
}
async function open(models = MIX.models) { await flush(); await serve(models); }
// A choice, with Python's answer.
async function choose(id, models = MIX.models) { tap($(id)); await serve(models); }

const svg = () => $("canvas-wrap").querySelector("svg");
const world = () => svg().children[1];
// What is drawn now, in the model's order: segments, cutting curves, those left out.
const items = () => svg().querySelectorAll("g.ss-item").filter(node => !node.closest("[aria-hidden]"))
  .sort((a, b) => a.getAttribute("data-index") - b.getAttribute("data-index"));
const itemsOf = look => items().filter(node => node.classList.contains(look));
const dOf = node => node.querySelector("path.ss-line").getAttribute("d");
const origin = () => world().getAttribute("data-origin").split(" ").map(Number);
function camera() {
  const m = world().getAttribute("transform").match(/matrix\((\S+) 0 0 (\S+) (\S+) (\S+)\)/);
  assert.ok(m, "no transform");
  assert.ok(Math.abs(Number(m[1]) + Number(m[2])) < 1e-9, "one scale both ways, y up");
  return {scale: Number(m[1]), tx: Number(m[3]), ty: Number(m[4])};
}
// Where a point of the project is on the canvas.
function onScreen(p) {
  const c = camera(), o = origin();
  return [(p[0] - o[0]) * c.scale + c.tx, -(p[1] - o[1]) * c.scale + c.ty];
}
const pointer = (type, p, more) => dispatch($("canvas-wrap"), type, Object.assign({clientX: p[0], clientY: p[1], button: 0, detail: 1}, more));
const hoverAt = p => pointer("mousemove", onScreen(p));
function clickAt(p) { pointer("mousedown", onScreen(p)); pointer("mouseup", onScreen(p)); }
const hoverNote = () => { const node = $("canvas-wrap").querySelector(".ss-note"); return node.classList.contains("visible") ? node.textContent : ""; };
const legend = () => $("legend").hidden ? null
  : $("legend").children.filter(c => !c.classList.contains("ss-absent")).map(c => c.textContent);
function keydown(name, more) {
  moveFocus($("canvas-wrap"));
  return dispatch($("canvas-wrap"), "keydown", Object.assign({key: name, shiftKey: false, ctrlKey: false, altKey: false, metaKey: false}, more));
}
const along = (curve, f) => {
  if (curve.type === "line") return [curve.a[0] + (curve.b[0] - curve.a[0]) * f, curve.a[1] + (curve.b[1] - curve.a[1]) * f];
  const t = curve.start + (curve.end - curve.start) * f;
  return [0, 1].map(i => curve.center[i] + curve.x[i] * Math.cos(t) + curve.y[i] * Math.sin(t));
};
// The reasons, as buttons.
const reasons = () => $("reasons").querySelectorAll("button");

/* A path of M, L and A commands as SVG reads it (the arc arithmetic is the specification's, F.6.5),
   in the project's feet: a list of pieces, each a function of 0..1. */
function piecesOf(d) {
  const o = origin(), tokens = d.match(/[MLAZh]|-?\d+(\.\d+)?(e-?\d+)?/g);
  const pieces = [];
  let at = null, command = null, i = 0;
  const next = () => Number(tokens[i++]);
  while (i < tokens.length) {
    if (/[MLAZh]/.test(tokens[i])) command = tokens[i++];
    if (command === "M") at = [next(), next()];
    else if (command === "L") {
      const from = at, to = at = [next(), next()];
      pieces.push(f => [from[0] + (to[0] - from[0]) * f + o[0], from[1] + (to[1] - from[1]) * f + o[1]]);
    } else if (command === "A") {
      let rx = next(), ry = next();
      const tilt = next() * Math.PI / 180, large = next(), sweep = next(), from = at, to = at = [next(), next()];
      const c = Math.cos(tilt), s = Math.sin(tilt), dx = (from[0] - to[0]) / 2, dy = (from[1] - to[1]) / 2;
      const x = c * dx + s * dy, y = -s * dx + c * dy;
      const over = x * x / (rx * rx) + y * y / (ry * ry);
      if (over > 1) { rx *= Math.sqrt(over); ry *= Math.sqrt(over); }
      const top = rx * rx * ry * ry - rx * rx * y * y - ry * ry * x * x, bottom = rx * rx * y * y + ry * ry * x * x;
      const k = (large !== sweep ? 1 : -1) * Math.sqrt(Math.max(0, top / bottom));
      const mx = k * rx * y / ry, my = -k * ry * x / rx;
      const cx = c * mx - s * my + (from[0] + to[0]) / 2, cy = s * mx + c * my + (from[1] + to[1]) / 2;
      const angle = (u, v) => Math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1]);
      const u = [(x - mx) / rx, (y - my) / ry], v = [(-x - mx) / rx, (-y - my) / ry];
      const first = angle([1, 0], u);
      let turn = angle(u, v);
      if (!sweep && turn > 0) turn -= 2 * Math.PI;
      if (sweep && turn < 0) turn += 2 * Math.PI;
      pieces.push(f => {
        const a = first + turn * f;
        return [c * rx * Math.cos(a) - s * ry * Math.sin(a) + cx + o[0], s * rx * Math.cos(a) + c * ry * Math.sin(a) + cy + o[1]];
      });
    } else break;
  }
  return pieces;
}
const close = (found, wanted, within, message) =>
  assert.ok(Math.hypot(found[0] - wanted[0], found[1] - wanted[1]) < within, message + ": " + found + " != " + wanted);
// The path is the curve: the same point at every fraction of the way.
function sameCurve(d, curve, message) {
  const pieces = piecesOf(d);
  for (let k = 0; k <= 40; k++) {
    const f = k / 40, at = Math.min(pieces.length - 1, Math.floor(f * pieces.length));
    close(pieces[at](f * pieces.length - at), along(curve, f), 2e-3, message + " at " + f);
  }
}
'''


class NodeCase(unittest.TestCase):
    def run_page(self, body, name="bimxbert", before=""):
        files = rendered(name)
        kit = assets(name)
        code = "\n".join((
            STAND_IN,
            "const NS = " + json.dumps(name) + ";",
            "const BODY = " + json.dumps(body_of(files["tool.html"])) + ";",
            "const FIXTURES = " + json.dumps(fixtures()) + ";",
            DOM,
            BROWSER,
            kit["bridge.js"], kit["tool-ui.js"], kit["motion.js"], kit["canvas-nav.js"], before, files["tool.js"],
            HELPERS,
            "(async () => {", body, "})().catch(error => { console.error(error); process.exit(1); });",
        ))
        result = subprocess.run(["node", "-"], input=code, capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr[-3000:])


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
                    self.assertNotRegex(content, r"\{\{")               # filled in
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

    def test_the_page_uses_the_kits_parts(self):
        page = rendered()["tool.html"]
        for part in ('class="ws-header"', 'class="ws-wordmark"', 'class="ws-motion"', 'data-usage="one-time"', "ws-divider", "ws-actions",
                     "ws-segment", "ws-check", "ws-canvas", "ws-stats", "ws-caption", "/bridge.js", "/tool-ui.js", "/motion.js",
                     "/canvas-nav.js", "/workspace.css", 'tabindex="0"', '<svg id="drawing"'):
            self.assertIn(part, page)
        self.assertLess(page.index('/canvas-nav.js"'), page.index('src="tool.js"'))

    def test_the_caption_says_how_to_get_about_and_is_never_hidden(self):
        files = rendered()
        caption = re.search(r'<span id="canvas-keys">([^<]+)</span>', files["tool.html"]).group(1)
        self.assertEqual(caption, "Pan: middle-drag or arrows. Zoom: wheel, + or -. Click a curve, or press [ or ], to select it; "
                                  "Left and Right go on from there. Enter or F zooms to it. Esc lets go.")
        self.assertNotRegex(files["tool.html"] + files["tool.js"], r'(?i)\bunpins\b|\bpinned:|"[^"\n]*\bpinned\b[^"\n]*"')
        self.assertRegex(files["tool.css"], r"\.ss \.ws-caption span:last-child \{ display: inline; \}")

    def test_the_step_numbers_are_not_read_aloud(self):
        page = rendered()["tool.html"]
        self.assertEqual(page.count('class="ws-step__index" aria-hidden="true"'), 2)
        self.assertEqual(page.count('class="ws-step__index"'), 2)

    def test_what_stays_is_heavier_while_a_side_goes_and_the_legend_has_no_holes(self):
        css = rendered()["tool.css"]
        self.assertIn(".ss-same .ss-line { stroke: var(--muted); stroke-width: 1.5; }", css)
        self.assertIn(".ss-deleting .ss-same:not(.ss-hot, .ss-selected, .ss-joined) .ss-line { stroke-width: 2.5; }", css)
        self.assertLess(css.index(".ss-deleting .ss-same"), css.index(".ss-dense .ss-item"), "a big selection stays fine")
        self.assertIn(".ss-legend__item.ss-absent { order: 1; visibility: hidden; }", css)
        self.assertIn(".ss-stale > svg, .ws-stats.ss-stale { opacity:", css)

    def test_a_wide_short_window_keeps_the_canvas_and_shows_that_it_scrolls(self):
        css = rendered()["tool.css"]
        wide = re.search(r"@media \(min-width: 761px\) \{(.*?)\n\}", css, flags=re.S).group(1)
        self.assertRegex(wide, r"\.ss \.ws-preview \{ overflow-y: auto; scrollbar-width: thin; scrollbar-color: var\(--muted\)")
        short = re.search(r"@media \(min-width: 761px\) and \(max-height: 560px\) \{(.*?)\n\}", css, flags=re.S).group(1)
        self.assertIn(".ss .ws-canvas { min-height: 200px; }", short)
        self.assertIn(".ss .ss-legend { order: 1;", short)

    def test_the_choices_are_short_enough_for_one_line_each(self):
        self.assertIn('<span>Keep all</span>', rendered()["tool.html"])

    def test_the_foot_is_not_sticky_in_a_short_window(self):
        css = rendered()["tool.css"]
        short = re.search(r"@media \(max-width: 760px\) and \(max-height: 560px\) \{(.*?)\n\}", css, flags=re.S).group(1)
        self.assertIn("scroll-padding-bottom: 0", short)
        self.assertIn(".ss .ws-actions { position: static; }", short)
        self.assertIn("scroll-padding-bottom: calc(var(--ss-foot", css)

    def test_every_drawn_tone_is_at_least_three_to_one_on_the_card(self):
        def channels(color):
            return [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]

        def luminance(rgb):
            return sum(w * (v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4)
                       for w, v in zip((0.2126, 0.7152, 0.0722), rgb))

        for name in PROFILES:
            shell, css = assets(name)["tool.css"], rendered(name)["tool.css"]
            ink, muted, card = (channels(re.search(r"--%s-color-%s: (#[0-9a-fA-F]{6});" % (name, key), shell).group(1))
                                for key in ("text-primary", "text-secondary", "surface-card"))
            with self.subTest(profile=name):
                for tone in (ink, muted):
                    self.assertGreaterEqual((luminance(card) + 0.05) / (luminance(tone) + 0.05), 3)
                # A cutting curve is in ink, whatever the accent, and is told from a new segment by its dashes and weight.
                self.assertIn(".ss-cutter .ss-line { stroke: var(--ink); stroke-width: 1.5; }", css)
                self.assertIn(".ss-cutter path { stroke-dasharray: 14 4 3 4; }", css)
                self.assertIn(".ss-keep .ss-line { stroke: var(--ink); stroke-width: 3.5; }", css)
                self.assertNotRegex(css, r"ss-alt|ss-next")

    def test_a_person_reads_curves_to_slice_and_cutting_curves_never_the_old_words(self):
        files = rendered()
        said = re.sub(r"<!--.*?-->|<[^>]+>", " ", files["tool.html"], flags=re.S)
        said += " ".join(found for found in re.findall(r'"([^"\n]*)"', files["tool.js"]) if " " in found)
        self.assertNotRegex(said, r"(?i)\b(blades?|targets?|cutters?)\b(?![-_])")

    @unittest.skipUnless(shutil.which("node"), "Node required")
    def test_the_script_parses_for_both_profiles(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                result = subprocess.run(["node", "--check", "-"], input=rendered(name)["tool.js"], capture_output=True, text=True,
                                        encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(shutil.which("node"), "Node required")
class FirstScreenTests(NodeCase):
    def test_a_mix_of_curves_with_a_closed_boundary(self):
        self.run_page(r'''
assert.ok(locked(run())); assert.equal(label(), "Slice curves"); assert.equal(note(), "Reading the curves…");
assert.ok($("main-body").inert);
await flush();
assert.deepEqual(last("preview").kwargs, {settings: {}}, "the page starts with nothing chosen");
await serve(MIX.models);
assert.ok(!$("main-body").inert);
assert.equal(label(), "Slice 4 curves");
assert.equal(note(), "Replaces 4 curves with 10 new segments. The cutting curves stay. One Undo takes it all back. 3 curves stay as they are.");
assert.ok($("action-note").classList.contains("ss-says"), "what a run does is in ink");
assert.ok(!locked(run()) && !problem());
assert.equal(state(), "Ready · nothing changed yet");
assert.deepEqual(spoken, ["Preview ready. Slice 4 curves. " + note()], "the first state, once");
assert.equal($("n-targets").textContent, "7 curves to slice"); assert.equal($("n-cutters").textContent, "4 cutting curves");
assert.ok(shown("connect-targets") && !shown("connect-cutters"));
assert.equal($("lbl-add-targets").textContent, "Add 3 connected curves to slice");
assert.equal($("note-add-targets").textContent, "They touch yours end to end.");
assert.ok(!$("chk-add-targets").checked);
assert.ok(!shown("stopped-targets") && !shown("stopped-cutters") && !shown("both-note") && !shown("pick-problem"));
assert.equal(mode(), "all"); assert.ok(!$("mode-inside").disabled && !$("mode-outside").disabled);
assert.equal($("modes").style["--i"], "0"); assert.equal($("modes").style["--n"], "3");
assert.equal($("mode-words").textContent, "Every segment stays.");
assert.ok(!shown("boundary-note"));
assert.ok(shown("left"));
assert.deepEqual(reasons().map(node => node.textContent), ["1 curvePinned. Unpin first.",
  "1 curveRevit would delete what is attached: 1 dimension.", "1 curveNot crossed by a cutting curve."]);
assert.ok(shown("layer-connected-label"));
assert.deepEqual(["m-sliced", "m-cuts", "m-new", "m-deleted"].map(id => $(id).textContent), ["4", "8", "10", "0"]);
assert.equal($("drawing-text").textContent,
  "7 curves to slice and 4 cutting curves, 8 cuts, 10 new segments, 3 curves stay as they are, 3 connected curves not added.");
assert.deepEqual(legend(), ["New segment", "Cutting curve", "Cut", "Stays as it is", "Connected, not added"]);
''')

    def test_an_open_boundary_is_information_and_points_to_the_choice_that_may_close_it(self):
        self.run_page(r'''
await open(F.open.models);
assert.ok($("mode-inside").disabled && $("mode-outside").disabled && mode() === "all");
assert.ok(shown("boundary-note"));
assert.equal($("boundary-reason").textContent, "Delete inside and Delete outside need cutting curves that meet end to end in one closed loop. These have a gap, a branch, or curves that cross instead of ending at a corner.");
assert.ok(shown("close-hint"));
assert.equal($("close-words").textContent, "1 connected cutting curve is not added yet. It may close the boundary.");
assert.equal($("lbl-add-cutters").textContent, "Add 1 connected cutting curve");
assert.equal($("note-add-cutters").textContent, "It touches yours end to end.");
assert.ok(!problem() && !locked(run()), "it is not a mistake");
assert.equal($("btn-find-add").textContent, "Add it");
tap($("btn-find-add"));
assert.equal(document.activeElement, $("chk-add-cutters"), "the button goes, so the keyboard moves");
assert.ok($("chk-add-cutters").checked);
await serve(F.open.models);
assert.deepEqual(asked(), {mode: "all", add_targets: false, add_cutters: true});
assert.ok(!shown("boundary-note") && !$("mode-inside").disabled);
assert.equal($("n-cutters").textContent, "4 cutting curves");
''')

    def test_a_grid_and_a_family(self):
        self.run_page(r'''
await open(F.grid.models);
assert.equal(label(), "Slice 18 curves");
assert.equal(note(), "Replaces 18 curves with 54 new segments. The cutting curves stay. One Undo takes it all back.");
assert.ok(!shown("left") && !shown("connect-targets") && !shown("connect-cutters") && !shown("layer-connected-label"));
assert.ok(!shown("close-hint"), "there is nothing to add");
assert.equal(items().length, 56);
assert.ok(!svg().classList.contains("ss-dense"));
''')
        self.run_page(r'''
await open(F.family.models);
assert.equal(label(), "Slice 4 curves");
assert.equal(itemsOf("ss-cutter").length, 4);
''')

    def test_nothing_to_slice_is_a_next_step_and_the_button_stays_in_reach(self):
        self.run_page(r'''
await open(F.apart.models);
assert.ok(locked(run()) && !run().disabled);
assert.equal(label(), "Slice curves");
assert.equal(note(), "Nothing would change: no cutting curve crosses a curve to slice. Use Pick again to choose other curves.");
assert.ok(!problem() && !$("action-note").classList.contains("ss-says"), "a note that says no run stays quiet");
assert.equal(state(), "Nothing to slice");
assert.equal(spoken[spoken.length - 1], note());
tap(run());
assert.equal(sent("execute").length, 0);
assert.equal(spoken[spoken.length - 1], note());
''')

    def test_why_nothing_would_change_and_curves_in_both_sets_and_chains_that_branch(self):
        self.run_page(r'''
await open(F.odd.models);
assert.equal($("both-note").textContent, "1 curve is both a curve to slice and a cutting curve. It only cuts.");
assert.ok(shown("both-note") && shown("stopped-targets") && !shown("stopped-cutters"));
assert.equal($("stopped-targets").textContent,
  "Connected curves to slice stop where more than two curves meet. To choose which way they go, use Pick again.");
assert.equal(note(), "Nothing would change. The list “Curves that stay as they are” says why.");
''')
        self.run_page(r'''
await open(F.only.models);
assert.equal(note(), "Nothing would change: every curve to slice is also a cutting curve, and those only cut. Use Pick again.");
assert.equal($("n-targets").textContent, "0 curves to slice");
assert.ok(locked(run()) && !shown("left"));
''')

    def test_a_window_outside_revit_says_so(self):
        self.run_page(r'''
await flush();
assert.equal(note(), "This window needs Revit. Run Segment Slicer from its button.");
assert.equal(state(), "Stopped"); assert.ok(locked(run())); assert.equal(document.activeElement, $("btn-close"));
assert.equal(posted.length, 0);
''', before="window.bimxbert.hosted = false;")

    def test_a_first_preview_that_fails_can_be_tried_again(self):
        self.run_page(r'''
await flush();
await fail("preview", "Revit no longer has the plane that the cutting curves are drawn on.");
const said = "The curves could not be read: Revit no longer has the plane that the cutting curves are drawn on. " +
  "Press the button to try again, or close this window and run the tool again.";
assert.equal(note(), said);
assert.ok(problem() && !locked(run()) && !locked($("btn-close")) && $("main-body").inert);
assert.equal(label(), "Try again"); assert.equal(state(), "Curves not read");
assert.equal(document.activeElement, run());
assert.equal(spoken[spoken.length - 1], said);
assert.equal(sent("client_error").length, 1);
tap(run()); tap(run());
assert.equal(sent("preview").length, 2, "asked once");
assert.deepEqual(last("preview").kwargs, {settings: {}});
assert.ok(locked(run()) && !problem()); assert.equal(label(), "Slice curves"); assert.equal(note(), "Reading the curves…");
await serve(MIX.models);
assert.ok(!$("main-body").inert && !locked(run()));
assert.equal(label(), "Slice 4 curves"); assert.equal(state(), "Ready · nothing changed yet");
assert.equal(sent("execute").length, 0);
''')

    def test_the_reasons_follow_the_drawing_in_a_narrow_window(self):
        self.run_page(r'''
await open();
assert.equal($("left").parentNode, $("main-body"));
assert.equal($("main-body").children[$("main-body").children.length - 1], $("left"), "after the preview");
narrow = false;
media.forEach(fn => fn({}));
assert.equal($("left").parentNode, $("rail-scroll"));
''', before="narrow = true;")


@unittest.skipUnless(shutil.which("node"), "Node required")
class ChoiceTests(NodeCase):
    def test_every_form_of_the_button_and_the_note(self):
        self.run_page(r'''
await open();
await choose("mode-inside");
assert.deepEqual(asked(), {mode: "inside", add_targets: false, add_cutters: false}, "all settings every time");
assert.equal(label(), "Slice 4 curves and delete 5 segments");
assert.equal(note(), "Deletes 5 segments inside the boundary, 1 curve completely. Draws 6 new segments. The cutting curves stay. One Undo takes it all back. 2 curves stay as they are.");
assert.equal($("mode-words").textContent, "Segments inside the boundary are deleted.");
assert.equal($("m-deleted").textContent, "5"); assert.equal($("modes").style["--i"], "1");
await choose("mode-outside");
assert.equal(label(), "Slice 4 curves and delete 6 segments");
assert.equal(note(), "Deletes 6 segments outside the boundary. Draws 4 new segments. The cutting curves stay. One Undo takes it all back. 3 curves stay as they are.");
''')
        self.run_page(r'''
await open(F.whole.models);
assert.equal(label(), "Slice curves"); assert.ok(locked(run()));
await choose("mode-inside", F.whole.models);
assert.equal(label(), "Delete 1 segment"); assert.ok(!locked(run()));
assert.equal(note(), "Deletes 1 segment inside the boundary, 1 curve completely. The cutting curves stay. One Undo takes it all back. 1 curve stays as it is.");
await choose("mode-outside", F.whole.models);
assert.equal(label(), "Delete 1 segment");
''')
        self.run_page(r'''
const one = clone(MIX.models["all|00"]);
one.segments = one.segments.filter(segment => segment.id === one.segments[0].id);
Object.assign(one.counts, {changed: 1, gone: 0, "new": 3, cutters: 1, unchanged: 0});
await flush();
await answer(waiting("preview"), Object.assign(one, {revision: 1}));
assert.equal(label(), "Slice 1 curve");
assert.equal(note(), "Replaces 1 curve with 3 new segments. The cutting curve stays. One Undo takes it all back.");
''')

    def test_a_choice_is_announced_once_after_it_is_answered(self):
        self.run_page(r'''
await open();
const before = spoken.length;
await choose("mode-inside");
assert.equal(spoken.length, before);
await wait(500);
assert.deepEqual(spoken.slice(before), ["Deletes 5 segments inside the boundary, 1 curve completely. Draws 6 new segments. 2 curves stay as they are."]);
''')

    def test_adding_connected_curves(self):
        self.run_page(r'''
await open();
assert.equal(itemsOf("ss-joined").length, 0); assert.equal(itemsOf("ss-out").length, 3);
await choose("chk-add-targets");
assert.deepEqual(asked(), {mode: "all", add_targets: true, add_cutters: false});
assert.ok($("chk-add-targets").checked && shown("connect-targets"), "the choice can be taken back");
assert.equal($("n-targets").textContent, "10 curves to slice");
assert.ok(!shown("layer-connected-label"), "none are left out");
assert.equal(itemsOf("ss-out").length, 0);
const joined = itemsOf("ss-joined");
assert.equal(joined.length, 3);
joined.forEach(node => assert.equal(node.querySelector("path.ss-core").getAttribute("d"), dOf(node), "a double line"));
assert.ok(legend().includes("Added as connected") && !legend().includes("Connected, not added"));
await choose("chk-add-targets");
assert.equal(itemsOf("ss-joined").length, 0); assert.equal(itemsOf("ss-out").length, 3);
''')
        self.run_page(r'''
await open(F.open.models);
await choose("chk-add-cutters", F.open.models);
assert.ok($("chk-add-cutters").checked);
assert.equal(itemsOf("ss-joined").length, 1);
assert.ok(itemsOf("ss-joined")[0].classList.contains("ss-cutter"));
''')

    def test_a_choice_that_python_undoes_is_shown_and_said(self):
        self.run_page(r'''
await open(F.open.models);
await choose("chk-add-cutters", F.open.models);
await choose("mode-inside", F.open.models);
assert.equal(mode(), "inside");
await choose("chk-add-cutters", F.open.models);
assert.deepEqual(asked(), {mode: "inside", add_targets: false, add_cutters: false}, "asked for");
assert.equal(mode(), "all", "what Python made of it");
assert.ok($("mode-inside").disabled);
assert.equal($("boundary-reason").textContent, "Delete inside was turned off. " + F.open.models["all|00"].boundary.reason);      // and the connected curve is the way out
assert.ok(note().startsWith("Delete inside is off, so every segment is kept. "), note());
assert.ok($("action-note").classList.contains("ss-says"));
assert.equal(label(), "Slice 4 curves");
await wait(500);
assert.ok(spoken[spoken.length - 1].startsWith("Delete inside is off"));
await choose("chk-add-cutters", F.open.models);
assert.equal(mode(), "all", "it is not chosen again by itself");
assert.ok(!note().includes("is off"));
''')

    def test_an_older_answer_never_replaces_a_newer_one(self):
        self.run_page(r'''
await open();
tap($("mode-inside"));
tap($("mode-outside"));
const [older, newer] = sent("preview").slice(1);
await answer(newer, Object.assign(clone(MIX.models["outside|00"]), {revision: 3}));
assert.equal(label(), "Slice 4 curves and delete 6 segments");
await answer(older, Object.assign(clone(MIX.models["inside|00"]), {revision: 2}));
assert.equal(label(), "Slice 4 curves and delete 6 segments"); assert.equal(mode(), "outside");
assert.equal($("m-deleted").textContent, "6");
''')

    def test_a_change_not_yet_answered_is_waited_for_and_never_runs_by_itself(self):
        self.run_page(r'''
await open();
const old = note();
tap($("mode-inside"));
assert.equal(mode(), "inside"); assert.equal(label(), "Slice 4 curves"); assert.equal(note(), old);
assert.equal(state(), "Ready · nothing changed yet");
await wait(399); assert.equal(state(), "Ready · nothing changed yet");
await wait(1); assert.equal(state(), "Updating the preview…");
tap(run());
assert.equal(sent("execute").length, 0);
assert.equal(note(), "The preview is updating. Check it, then press the button again.");
assert.equal(spoken[spoken.length - 1], note());
assert.equal(sent("preview").length, 2, "it was asked already");
await serve(MIX.models);
assert.equal(state(), "Ready · nothing changed yet");
assert.equal(sent("execute").length, 0, "it does not run by itself");
assert.ok(note().startsWith("Check the preview, then press again. Deletes 5 segments"), note());
tap(run());
assert.equal(sent("execute").length, 1);
assert.equal(last("execute").kwargs.revision, revision);
''')

    def test_a_preview_that_fails_puts_the_controls_back(self):
        self.run_page(r'''
await open();
tap($("mode-inside"));
await fail("preview", "Revit is busy");
assert.equal(mode(), "all", "the controls show what is on screen");
assert.equal(note(), "The preview could not be made: Revit is busy. Your choice was not applied. Press the button to try again.");
assert.ok(problem() && !locked(run()));
assert.equal(label(), "Try again");
assert.equal(state(), "Preview not current");
assert.equal(spoken[spoken.length - 1], note());
tap(run());
assert.equal(sent("execute").length, 0);
assert.equal(sent("preview").length, 3, "pressing asks again");
await serve(MIX.models);
assert.ok(!problem());
assert.equal(label(), "Slice 4 curves");
tap(run());
assert.equal(last("execute").kwargs.revision, revision);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class PickAgainTests(NodeCase):
    def test_new_curves_start_without_the_old_connected_choices(self):
        self.run_page(r'''
await open();
await choose("chk-add-targets");
tap($("btn-pick"));
assert.equal(sent("pick_again").length, 1);
assert.equal(state(), "Picking in Revit");
assert.ok(locked(run()) && locked($("btn-pick")));
tap($("btn-pick"));
assert.equal(sent("pick_again").length, 1, "once");
tap($("mode-inside"));
assert.equal(sent("preview").length, 2); assert.equal(mode(), "all");
await reply("pick_again", {picked: true});
assert.deepEqual(asked(), {mode: "all", add_targets: false, add_cutters: false});
assert.ok(locked(run()), "the old model cannot run");
tap(run());
assert.equal(sent("execute").length, 0);
assert.equal(document.activeElement, $("btn-apply"));
await serve(MIX.picked);
assert.equal(label(), "Slice 2 curves");
assert.equal($("n-targets").textContent, "2 curves to slice");
assert.ok(!locked(run()) && !locked($("btn-pick")));
assert.equal(items().length, MIX.picked["all|00"].segments.length + 1);
await wait(500);
assert.ok(spoken[spoken.length - 1].startsWith("Replaces 2 curves with "), spoken[spoken.length - 1]);
''')

    def test_backing_out_leaves_everything_as_it_was(self):
        self.run_page(r'''
await open();
await choose("mode-inside");
const before = [label(), note(), mode(), items().length, world().getAttribute("transform")];
tap($("btn-pick"));
await reply("pick_again", {picked: false});
assert.deepEqual([label(), note(), mode(), items().length, world().getAttribute("transform")], before);
assert.equal(sent("preview").length, 2);
assert.equal(document.activeElement, $("btn-pick"));
assert.equal(spoken[spoken.length - 1], "Nothing changed. Your curves are as they were.");
assert.ok(!locked(run()) && !locked($("btn-pick")));
tap(run());
assert.equal(last("execute").kwargs.revision, revision);
''')

    def test_a_view_where_nothing_can_be_picked_is_said_where_it_is_and_at_the_foot(self):
        self.run_page(r'''
await open();
tap($("btn-pick"));
await fail("pick_again", F.errors.pick);
assert.ok(F.errors.pick.startsWith("Revit can't pick elements in this view."), F.errors.pick);
assert.ok(shown("pick-problem"));
assert.equal($("pick-problem").textContent, F.errors.pick);
assert.ok(note().startsWith(F.errors.pick + " "), note());
assert.ok(problem());
assert.equal(spoken[spoken.length - 1], F.errors.pick);
assert.equal(sent("preview").length, 2, "Python may have dropped its model, so it is asked again");
await serve(MIX.models);
await wait(500);
assert.equal(spoken[spoken.length - 1], F.errors.pick, "not said again");
assert.ok(!locked(run()) && shown("pick-problem"));
await choose("mode-inside");
assert.ok(!shown("pick-problem") && !problem());
''')


    def test_new_curves_that_cannot_be_previewed_are_said_to_be_new(self):
        self.run_page(r'''
await open();
await choose("chk-add-targets");
tap($("btn-pick"));
await reply("pick_again", {picked: true});
await fail("preview", "Revit is busy");
assert.equal(note(), "The new curves could not be previewed: Revit is busy. The drawing still shows the old ones. Press the button to try again.");
assert.ok(problem() && !locked(run()));
assert.equal(label(), "Try again");
assert.equal(spoken[spoken.length - 1], note());
tap(run());
assert.equal(sent("execute").length, 0);
assert.deepEqual(asked(), {mode: "all", add_targets: false, add_cutters: false}, "the old picks' choices stay dropped");
await serve(MIX.picked);
assert.equal(label(), "Slice 2 curves");
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class ReasonTests(NodeCase):
    def test_pointing_at_a_reason_or_focusing_it_marks_its_curves(self):
        self.run_page(r'''
await open();
const marks = () => svg().querySelectorAll("path.ss-mark").map(node => node.getAttribute("d"));
const stays = MIX.models["all|00"].unchanged;
const linesOf = entry => items().filter(node => node.getAttribute("data-kind") === "segment" && entry.ids.includes(Number(node.getAttribute("data-id")))).map(dOf);
assert.deepEqual(marks(), []);
dispatch(reasons()[0], "pointerenter", {}, false);
assert.deepEqual(marks(), linesOf(stays[0]));
dispatch(reasons()[0], "pointerleave", {}, false);
assert.deepEqual(marks(), []);
moveFocus(reasons()[1]);
assert.deepEqual(marks(), linesOf(stays[1]));
dispatch(reasons()[0], "pointerenter", {}, false);
assert.deepEqual(marks(), linesOf(stays[0]));
dispatch(reasons()[0], "pointerleave", {}, false);
assert.deepEqual(marks(), linesOf(stays[1]), "back to the focused one");
moveFocus(document.body);
assert.deepEqual(marks(), []);
tap(reasons()[2]);
assert.deepEqual(marks(), linesOf(stays[2]));
assert.deepEqual($("canvas-wrap").scrolled, {block: "nearest"});
assert.equal(sent("preview").length, 1);
''')

    def test_an_answer_that_arrives_leaves_the_keyboard_on_its_reason(self):
        self.run_page(r'''
await open();
tap($("mode-inside"));
moveFocus(reasons()[1]);
await serve(MIX.models);
assert.equal(document.activeElement, reasons()[1]);
assert.equal(svg().querySelectorAll("path.ss-mark").length, 1);
''')

    def test_a_reason_counts_its_curves(self):
        self.run_page(r'''
await open(F.apart.models);
assert.deepEqual(reasons().map(node => node.textContent), ["18 curvesNot crossed by a cutting curve."]);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class SayingTests(NodeCase):
    def test_the_foot_ends_at_the_reasons_and_takes_the_keyboard_there(self):
        self.run_page(r'''
assert.ok(!shown("btn-why"));
await open();
assert.ok(shown("btn-why"));
assert.ok(note().endsWith("3 curves stay as they are."), note());
assert.equal($("btn-why").textContent, "Show why");
assert.equal(run().getAttribute("aria-describedby"), "note-words", "the button's description ends with the sentence");
tap($("btn-why"));
assert.ok($("left").classList.contains("ws-reveal") && $("canvas-wrap").classList.contains("ss-show-same"), "also when the list was in view");
await wait(1600); assert.ok(!$("left").classList.contains("ws-reveal") && !$("canvas-wrap").classList.contains("ss-show-same"));
assert.deepEqual($("left").scrolled, {block: "nearest"});
assert.equal(document.activeElement, $("title-left"));
assert.equal($("title-left").textContent, "Curves that stay as they are");
assert.equal($("title-left").getAttribute("tabindex"), "-1");
assert.equal(sent("preview").length, 1);
assert.ok(svg().classList.contains("ss-deleting") === false);
await choose("mode-inside");
assert.ok(svg().classList.contains("ss-deleting") && $("legend").classList.contains("ss-deleting"));
assert.ok(shown("btn-why"));
''')
        self.run_page(r'''
await open(F.grid.models);
assert.ok(!shown("btn-why"), "nothing stays");
''')
        self.run_page(r'''
await open(F.odd.models);
assert.ok(shown("btn-why"), "the sentence sends to the list");
''')
        self.run_page(r'''
await open(F.apart.models);
assert.ok(!shown("btn-why"), "the sentence has said why");
''')

    def test_cutting_curves_that_have_a_gap_say_what_to_do(self):
        self.run_page(r'''
await open(F.gap.models);
assert.equal($("boundary-reason").textContent, "Delete inside and Delete outside need cutting curves that meet end to end in one closed loop. " +
  "These have a gap, a branch, or curves that cross instead of ending at a corner. To delete a side, use Pick again and pick a closed loop.");
assert.ok(!shown("close-hint"));
const other = clone(F.gap.models["all|00"]);
other.boundary.reason = "The cutting curves are not all on one plane, so they have no inside.";
tap($("chk-add-targets"));
await answer(waiting("preview"), Object.assign(other, {revision: 2}));
assert.equal($("boundary-reason").textContent, "Delete inside and Delete outside are off. " + other.boundary.reason);
''')

    def test_more_than_one_connected_curve_is_added_as_them(self):
        self.run_page(r'''
const two = clone(F.open.models["all|00"]);
two.connected.cutters.found = 2;
await flush();
await answer(waiting("preview"), Object.assign(two, {revision: 1}));
assert.equal($("btn-find-add").textContent, "Add them");
''')

    def test_a_boundary_that_closes_is_announced(self):
        self.run_page(r'''
await open(F.open.models);
const closed = "The cutting curves now close a boundary. Delete inside and Delete outside are available.";
await choose("chk-add-cutters", F.open.models);
await wait(500);
assert.ok(spoken[spoken.length - 1].startsWith(closed + " Replaces "), spoken[spoken.length - 1]);
await choose("mode-inside", F.open.models);
await wait(500);
assert.ok(!spoken[spoken.length - 1].includes(closed), "once");
''')

    def test_after_the_first_reading_what_repeats_is_left_out(self):
        self.run_page(r'''
await open();
assert.ok(spoken[0].includes("Slice 4 curves. ") && spoken[0].includes("The cutting curves stay.") && spoken[0].includes("One Undo"));
await choose("mode-inside");
await wait(500);
assert.equal(spoken[spoken.length - 1],
  "Deletes 5 segments inside the boundary, 1 curve completely. Draws 6 new segments. 2 curves stay as they are.");
const heard = spoken.length;
tap($("mode-outside")); tap($("mode-inside"));
sent("preview").slice(2).forEach(message => { message.answered = false; });
await answer(last("preview"), Object.assign(clone(MIX.models["inside|00"]), {revision: 9}));
await wait(500);
assert.equal(spoken.length, heard, "the same again is not said again");
''')

    def test_try_again_that_brings_the_same_says_that_it_is_ready(self):
        self.run_page(r'''
await open();
tap($("mode-inside"));
await fail("preview", "Revit is busy");
tap(run());
await serve(MIX.models);
await wait(500);
assert.equal(spoken[spoken.length - 1], "Preview ready.");
''')

    def test_a_slow_preview_says_so_and_dims_the_old_drawing(self):
        self.run_page(r'''
await open();
const dim = () => $("canvas-wrap").classList.contains("ss-stale");
const old = note();
tap($("mode-inside"));
await wait(399);
assert.equal(note(), old); assert.ok(!dim());
await wait(1);
assert.equal(note(), "Updating the preview…"); assert.ok(dim() && !shown("btn-why"));
assert.ok(!$("action-note").classList.contains("ss-says") && !problem());
await serve(MIX.models);
assert.ok(!dim() && shown("btn-why"));
assert.ok(note().startsWith("Deletes 5 segments"), note());
tap($("mode-outside"));
await wait(400);
await fail("preview", "Revit is busy");
assert.ok(!dim());
''')

    def test_pick_again_clears_an_old_refusal(self):
        self.run_page(r'''
await open();
tap(run());
await fail("execute", "No");
await serve(MIX.models);
assert.ok(note().startsWith("Nothing was changed: No."), note());
tap($("btn-pick"));
assert.ok(!note().includes("Nothing was changed") && !problem(), note());
await reply("pick_again", {picked: false});
assert.ok(!note().includes("Nothing was changed"), note());
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class DrawingTests(NodeCase):
    def test_every_curve_is_drawn_exactly(self):
        self.run_page(r'''
const model = F.shapes.models["all|00"];
await open(F.shapes.models);
const curves = model.segments.concat(model.cutters);
assert.equal(items().length, curves.length);
const kinds = new Set();
items().forEach((node, i) => {
  const curve = curves[i];
  if (curve.type === "polyline") {
    kinds.add("polyline");
    const pieces = piecesOf(dOf(node));
    assert.equal(pieces.length, curve.points.length - 1);
    pieces.forEach((piece, k) => { close(piece(0), curve.points[k], 1e-4, "polyline"); close(piece(1), curve.points[k + 1], 1e-4, "polyline"); });
    return;
  }
  if (curve.type === "conic") {
    const turns = (curve.x[0] * curve.y[1] - curve.x[1] * curve.y[0]) * (curve.end - curve.start) > 0;
    kinds.add(turns ? "with" : "against");
    if (Math.abs(curve.end - curve.start) > 6.28) kinds.add("full");
    if (curve.end > 6.2832) kinds.add("past");
    if (Math.abs(Math.hypot(...curve.x) - Math.hypot(...curve.y)) > 1 && Math.abs(curve.x[1]) > 0.5) kinds.add("tilted ellipse");
    assert.ok(/A/.test(dOf(node)), "an arc stays an arc");
  } else kinds.add("line");
  sameCurve(dOf(node), curve, "curve " + curve.id);
});
assert.deepEqual([...kinds].sort(), ["against", "full", "line", "past", "polyline", "tilted ellipse", "with"]);
''')

    def test_the_looks_the_cuts_and_neighbors(self):
        self.run_page(r'''
await open();
await choose("mode-inside");
const model = MIX.models["inside|00"];
const nodes = items().filter(node => node.getAttribute("data-kind") === "segment");
const look = segment => segment.state === "keep" ? "ss-keep" : segment.state === "delete" ? "ss-delete" : "ss-same";
model.segments.forEach((segment, i) => assert.ok(nodes[i].classList.contains(look(segment)), i + " " + nodes[i].className));
// Every new segment looks the same, so that none reads as one that stays: the rings part them.
await choose("mode-all");
const all = items().filter(node => node.getAttribute("data-kind") === "segment");
const first = MIX.models["all|00"].segments;
first.forEach((segment, i) => {
  if (segment.state === "keep") assert.equal(all[i].getAttribute("class"), "ss-item ss-keep" + (segment.connected ? " ss-joined" : ""), "segment " + i);
});
assert.equal(svg().querySelectorAll("path.ss-next").length + $("legend").querySelectorAll("path.ss-next").length, 0);
const ring = svg().querySelectorAll("path.ss-cut")[0].getAttribute("d");
const marks = ring.split("M").filter(Boolean).map(part => part.replace("h0", "").split(" ").map(Number));
assert.equal(marks.length, MIX.models["all|00"].cuts.length);
marks.forEach((mark, i) => close([mark[0] + origin()[0], mark[1] + origin()[1]], MIX.models["all|00"].cuts[i], 1e-4, "cut"));
items().forEach(node => node.querySelectorAll("path").forEach(path => assert.equal(path.getAttribute("vector-effect"), "non-scaling-stroke")));
''')

    def test_the_side_that_is_deleted_is_shaded(self):
        self.run_page(r'''
await open();
const shades = () => svg().querySelectorAll("path.ss-shade");
assert.equal(shades().length, 0);
await choose("mode-inside");
const loop = MIX.models["inside|00"].boundary.curves;
const d = shades()[0].getAttribute("d");
assert.ok(d.endsWith("Z"));
const pieces = piecesOf(d);
assert.equal(pieces.length, 2 * loop.length - 1, "each side, with a step to the next one");
loop.forEach((curve, i) => { close(pieces[i * 2](0), curve.a, 1e-4, "from"); close(pieces[i * 2](1), curve.b, 1e-4, "to"); });
assert.equal(shades()[0].getAttribute("fill-rule"), "evenodd");
const hatch = () => svg().querySelectorAll("path").filter(node => node.getAttribute("fill") === "url(#ss-hatch)");
assert.equal(hatch()[0].getAttribute("d"), d);
assert.ok(legend().includes("Side that is deleted"));
await choose("mode-outside");
const outside = shades()[0].getAttribute("d");
assert.ok(outside.length > d.length && outside.endsWith(d), "a wide rectangle with the loop as its hole");
await choose("mode-all");
assert.equal(shades().length, 0); assert.equal(hatch().length, 0);
''')

    def test_a_note_on_a_segment_by_pointer_and_by_keyboard(self):
        self.run_page(r'''
await open();
const segments = MIX.models["all|00"].segments, first = segments[0];
const words = "Segment 1 of 3\nKept as a new segment\nID " + first.id;
hoverAt(along(first, 0.5));
assert.equal(hoverNote(), words);
assert.ok(items()[0].classList.contains("ss-hot"));
dispatch($("canvas-wrap"), "mouseleave");
assert.equal(hoverNote(), ""); assert.ok(!items()[0].classList.contains("ss-hot"));
keydown("]");
assert.equal(hoverNote(), words);
assert.ok(items()[0].classList.contains("ss-selected"));
assert.equal(spoken[spoken.length - 1], words.replace(/\n/g, ", "));
keydown("ArrowRight");
assert.ok(hoverNote().startsWith("Segment 2 of 3"), hoverNote());
keydown("[");
assert.equal(hoverNote(), words);
keydown("Escape");
assert.equal(hoverNote(), "");
clickAt(along(first, 0.5));
assert.equal(hoverNote(), words);
// In Revit, Escape arrives as the host's event. The pinned note takes it, and only then.
const escape = () => { const event = new CustomEvent("bimxbert:escape", {cancelable: true}); window.dispatchEvent(event); return event.defaultPrevented; };
assert.equal(escape(), true); assert.equal(hoverNote(), "");
assert.equal(escape(), false, "the next one closes the window");
''')

    def test_what_a_note_says_of_each_kind(self):
        self.run_page(r'''
await open();
await choose("mode-inside");
const model = MIX.models["inside|00"];
const gone = model.segments.find(segment => segment.state === "delete" && segment.type === "line");
hoverAt(along(gone, 0.5));
assert.ok(hoverNote().includes("\nWill be deleted\nID " + gone.id), hoverNote());
const pinned = model.segments.find(segment => segment.id === model.unchanged[0].ids[0]);
hoverAt(along(pinned, 0.1));
assert.equal(hoverNote(), "Curve to slice\nStays as it is: Pinned. Unpin first.\nID " + pinned.id);
const cutter = model.cutters[2];
hoverAt(along(cutter, 0.9));
assert.equal(hoverNote(), "Cutting curve\nStays as it is\nID " + cutter.id);
const out = model.left_out.targets[0];
hoverAt(along(out, 0.5));
assert.equal(hoverNote(), "Connected curve, not added\nStays as it is\nID " + out.id);
await choose("chk-add-targets");
const added = MIX.models["inside|10"].segments.find(segment => segment.connected);
hoverAt(along(added, 0.5));
assert.ok(hoverNote().includes("\nAdded as connected\n"), hoverNote());
''')

    def test_what_is_drawn_can_be_chosen(self):
        self.run_page(r'''
await open();
await choose("mode-inside");
const hidden = look => itemsOf(look).filter(node => node.getAttribute("display") === "none").length;
const count = look => itemsOf(look).length;
assert.equal(hidden("ss-delete"), 0); assert.equal(hidden("ss-out"), 0);
tap($("layer-deleted"));
assert.equal(hidden("ss-delete"), count("ss-delete"));
assert.ok(!legend().includes("Deleted"));
keydown("]"); keydown("End");
assert.ok(!itemsOf("ss-delete").some(node => node.classList.contains("ss-selected")), "the keys skip what is not drawn");
tap($("layer-connected"));
assert.equal(hidden("ss-out"), 3);
assert.ok(!legend().includes("Connected, not added"));
tap($("layer-legend"));
assert.equal(legend(), null);
assert.equal(sent("preview").length, 2, "only the picture changes");
await choose("mode-outside");
assert.equal(hidden("ss-delete"), count("ss-delete"), "it stays as chosen");
assert.equal(label(), "Slice 4 curves and delete 6 segments", "the button does not change with the picture");
''')

    def test_the_legend_has_a_row_of_its_own_and_every_entry_keeps_its_place(self):
        self.run_page(r'''
assert.ok(!$("canvas-wrap").contains($("legend")), "never on the drawing");
const row = () => $("legend").children.map(c => c.textContent);
const all = ["New segment", "Cutting curve", "Cut", "Stays as it is", "Connected, not added", "Added as connected", "Deleted", "Side that is deleted"];
assert.deepEqual(row(), all, "the row has its height before there is a model");
assert.deepEqual(legend(), []);
await open();
assert.deepEqual(row(), all);
await choose("mode-inside");
assert.deepEqual(row(), all);
assert.ok(legend().includes("Deleted") && legend().includes("Side that is deleted"));
await choose("chk-add-targets");
assert.deepEqual(row(), all);
''')

    def test_a_note_is_docked_in_the_corner_farthest_from_its_curve_and_inside_the_canvas(self):
        self.run_page(r'''
await open();
const node = $("canvas-wrap").querySelector(".ss-note");
node.offsetWidth = 200; node.offsetHeight = 100;
const corners = [["8px", "8px"], ["592px", "8px"], ["8px", "392px"], ["592px", "392px"]];
const model = MIX.models["all|00"];
const distance = (p, a, b) => {
  const dx = b[0] - a[0], dy = b[1] - a[1], t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy || 1)));
  return Math.hypot(p[0] - a[0] - dx * t, p[1] - a[1] - dy * t);
};
const farthest = curve => {
  const points = [];
  for (let i = 0; i <= 64; i++) points.push(onScreen(along(curve, i / 64)));
  const near = corners.map(c => Math.min(...points.slice(1).map((b, i) => distance([parseFloat(c[0]) + 100, parseFloat(c[1]) + 50], points[i], b))));
  return corners[near.findIndex(n => n > Math.max(...near) - 0.5)];
};
for (const curve of [model.segments[0], model.cutters[0], model.cutters[2]]) {
  clickAt(along(curve, 0.5));
  assert.deepEqual([node.style.left, node.style.top], farthest(curve), "pinned, curve " + curve.id);
  keydown("Escape");
  hoverAt(along(curve, 0.5));
  assert.deepEqual([node.style.left, node.style.top], farthest(curve), "pointed at, curve " + curve.id);
  dispatch($("canvas-wrap"), "mouseleave");
}
// A note bigger than the canvas has room for still starts inside it.
node.offsetWidth = 900; node.offsetHeight = 700;
clickAt(along(model.segments[0], 0.5));
assert.deepEqual([node.style.left, node.style.top], ["0px", "0px"]);
''')

    def test_the_foot_says_its_height_for_the_keyboard_to_clear(self):
        self.run_page(r'''
await open();
const foot = $("actions");
foot.offsetHeight = 134;
watched.filter(w => w.el === foot).forEach(w => w.fn());
assert.equal(document.documentElement.style["--ss-foot"], "134px");
''', before="const watched = []; window.ResizeObserver = class { constructor(fn) { this.fn = fn; } observe(el) { watched.push({el, fn: this.fn}); } };")

    def test_a_group_is_described_only_by_what_shows(self):
        self.run_page(r'''
const described = () => $("modes").getAttribute("aria-describedby");
assert.equal(described(), "mode-words");
await open();
assert.equal(described(), "mode-words");
''')
        self.run_page(r'''
await open(F.open.models);
const described = () => $("modes").getAttribute("aria-describedby");
assert.equal(described(), "mode-words boundary-reason close-words");
await choose("chk-add-cutters", F.open.models);
assert.equal(described(), "mode-words");
''')

    def test_pan_zoom_and_showing_everything(self):
        self.run_page(r'''
await open();
const fit = camera();
const all = MIX.models["all|00"];
all.segments.concat(all.cutters).forEach(curve => [0, 0.5, 1].forEach(f => {
  const p = onScreen(along(curve, f));
  assert.ok(p[0] > 20 && p[0] < 780 && p[1] > 20 && p[1] < 480, "in view: " + p);
}));
pointer("wheel", [200, 100], {deltaY: -100, deltaMode: 0});
assert.ok(camera().scale > fit.scale);
assert.ok(Math.abs((200 - fit.tx) / fit.scale - (200 - camera().tx) / camera().scale) < 1e-6, "toward the pointer");
keydown("ArrowLeft");
const moved = camera();
keydown("f");
await wait(400);
assert.deepEqual(camera(), fit);
keydown("-");
assert.ok(camera().scale < fit.scale);
tap($("btn-all"));
assert.notDeepEqual(camera(), fit, "it eases there");
await wait(140);
assert.ok(camera().scale > fit.scale / 1.1 && camera().scale < fit.scale);
for (let i = 0; i < 12; i++) await wait(16);
assert.deepEqual(camera(), fit);
// The wheel stops a move in progress.
keydown("-"); tap($("btn-all")); await wait(32);
pointer("wheel", [200, 100], {deltaY: -100, deltaMode: 0});
const stopped = camera();
await wait(400);
assert.deepEqual(camera(), stopped);
''')

    def test_the_view_is_kept_through_a_choice_once_the_person_has_moved_it(self):
        self.run_page(r'''
await open();
keydown("+");
const mine = camera();
await choose("chk-add-targets");
await wait(400);
assert.deepEqual(camera(), mine);
tap($("btn-all"));
await wait(400);
const all = MIX.models["all|10"];
all.segments.forEach(curve => { const p = onScreen(along(curve, 0.5)); assert.ok(p[0] > 0 && p[0] < 800, "in view"); });
size = [360, 280];
window.dispatchEvent({type: "resize"});
const small = camera();
assert.ok(small.scale < mine.scale);
await wait(400);
assert.deepEqual(camera(), small, "a resize is instant");
''')

    def test_looks_and_shading_fade_when_a_choice_changes(self):
        self.run_page(r'''
await open();
assert.equal(animations.length, 0, "the first screen does not move");
await choose("mode-inside");
const moving = animations.map(a => [a.frames[0].opacity, a.frames[1].opacity, a.options.duration]);
assert.deepEqual(moving, [[1, 0, 220], [0, 1, 220], [0, 1, 220]], "the old looks out, the new ones in, and the shading in");
const leaving = svg().querySelectorAll("[aria-hidden]").find(node => node.children.length);
assert.ok(leaving.children.length >= 5);
assert.equal(items().length, MIX.models["inside|00"].segments.length + 4 + 3);
animations[0].onfinish();
assert.equal(leaving.children.length, 0);
tap($("btn-motion"));
animations.length = 0;
await choose("mode-outside");
assert.equal(animations.length, 0);
assert.equal(leaving.children.length, 0);
const fitted = camera();
keydown("-"); tap($("btn-all"));
assert.deepEqual(camera(), fitted, "framing is instant with motion off");
''')

    def test_a_big_selection_is_drawn_with_finer_lines(self):
        self.run_page(r'''
await open(F.dense.models);
assert.ok(svg().classList.contains("ss-dense"));
assert.equal(items().length, F.dense.models["all|00"].segments.length + 4);
assert.ok(items().length > 700);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class RunTests(NodeCase):
    def test_the_model_on_screen_runs_and_the_window_closes(self):
        self.run_page(r'''
await open();
await choose("mode-inside");
tap(run());
assert.deepEqual(last("execute").kwargs, {revision});
assert.equal(state(), "Closing…"); assert.ok($("main-body").inert && locked(run()) && locked($("btn-close")));
assert.equal(note(), "Closing this window to make the change in Revit.");
assert.equal(spoken[spoken.length - 1], note());
assert.ok(!$("action-note").classList.contains("ss-says"));
assert.equal(label(), "Slice 4 curves and delete 5 segments");
tap(run()); tap($("btn-close"));
assert.equal(sent("execute").length, 1); assert.equal(sent("close_window").length, 0);
await reply("execute", {accepted: true});
assert.equal(sent("close_window").length, 1);
''')

    def test_a_refusal_shows_the_reason_unlocks_and_asks_again(self):
        self.run_page(r'''
assert.equal(F.errors.unseen, "The preview has changed. Look at it again, then press the button.");
await open();
tap(run());
await fail("execute", F.errors.unseen);
assert.equal(sent("close_window").length, 0);
assert.ok(!$("main-body").inert && !locked(run()) && !locked($("btn-close")));
assert.ok(note().startsWith("Nothing was changed: " + F.errors.unseen + " Replaces 4 curves"), note());
assert.ok(problem());
assert.equal(document.activeElement, $("btn-apply"));
assert.equal(spoken[spoken.length - 1], "Nothing was changed: " + F.errors.unseen);
assert.equal(sent("preview").length, 2);
await serve(MIX.models);
await wait(500);
assert.equal(spoken[spoken.length - 1], "Nothing was changed: " + F.errors.unseen, "said once");
tap(run());
assert.equal(last("execute").kwargs.revision, revision);
assert.ok(!problem());
''')

    def test_a_refusal_whose_preview_fails_too_says_both(self):
        self.run_page(r'''
await open();
tap(run());
await fail("execute", "No");
await fail("preview", "Revit is busy");
assert.equal(label(), "Try again");
assert.equal(note(), "Nothing was changed: No. The preview could not be made: Revit is busy. Press the button to try again.");
''')

    def test_an_answer_that_does_not_accept_is_a_refusal(self):
        self.run_page(r'''
await open();
tap(run());
await reply("execute", {});
assert.ok(note().startsWith("Nothing was changed: Revit did not accept the change. "), note());
assert.equal(sent("close_window").length, 0);
''')

    def test_a_window_that_does_not_close_says_what_to_do(self):
        self.run_page(r'''
await open();
tap(run());
await reply("execute", {accepted: true});
await fail("close_window", "no");
assert.equal(note(), "The window did not close by itself. Close it to make the change.");
assert.ok(!locked($("btn-close")) && locked(run()));
assert.equal(spoken[spoken.length - 1], note());
assert.equal(document.activeElement, $("btn-close"));
tap($("btn-close"));
assert.equal(sent("close_window").length, 2);
''')

    def test_close_closes(self):
        self.run_page(r'''
await open();
tap($("btn-close"));
assert.equal(sent("close_window").length, 1);
assert.equal(sent("execute").length, 0);
''')

    def test_a_page_that_breaks_says_so_and_leaves_close(self):
        for how in ('window.dispatchEvent({type: "error", message: "boom", error: {stack: "at x"}});',
                    'window.dispatchEvent({type: "unhandledrejection", reason: new Error("boom")});',
                    'tap($("mode-inside")); await reply("preview", {revision: 9});'):
            with self.subTest(how=how):
                self.run_page(r'''
await open();
''' + how + r'''
await flush();
const broken = "The page stopped working, so nothing can be changed. Close this window and run the tool again.";
assert.equal(note(), broken); assert.equal(state(), "Stopped");
assert.ok($("main-body").inert && locked(run()) && !locked($("btn-close")));
assert.equal(document.activeElement, $("btn-close"));
assert.equal(spoken[spoken.length - 1], broken);
assert.ok(sent("client_error").length >= 1);
tap(run());
assert.equal(sent("execute").length, 0);
tap($("btn-close"));
assert.equal(sent("close_window").length, 1);
''')


if __name__ == "__main__":
    unittest.main()
