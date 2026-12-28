"""Spline to Arcs' page: the generated HTML and script over a stand-in document, talking to the web kit's
own bridge. What the page is answered with is what the tool's real Python says on the stand-in Revit, so
a change on either side of the contract shows here. The drawing is a stand-in that records its calls.
The look is reviewed in a browser."""

from __future__ import annotations

import functools
import json
import re
import shutil
import subprocess
import unittest

from formwork_engine.adapters.spline_to_arcs import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from tests.support.spline_to_arcs import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "tool.js")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- what Python says
def _asks(init):
    """What the page sends, written from the contract: (name, fit, dimensions, walls)."""
    fit, walls = init["fit"], init["walls"]
    dims = dict(init["dimensions"]["defaults"], place_dimensions=False)
    off = None
    if walls["available"]:
        levels = walls["levels"]
        above = next((level["id"] for level in levels if level["elevation_ft"] > levels[0]["elevation_ft"]), levels[0]["id"])
        off = dict(walls["defaults"], enabled=False, type_id=walls["default_type_id"], base_level_id=walls["default_level_id"],
                   top_level_id=None)
    else:
        return [("first", fit, dims, None)]
    on = dict(off, enabled=True)
    gone = dict(on, delete_arcs=True)
    on_dims = dict(dims, place_dimensions=True)
    both = dict(on_dims, arc_length=True)
    tight = dict(fit, tolerance_in=0.05, min_length_in=120, enforce_tangency=True, max_angle_deg=10)
    return [
        ("first", fit, dims, off),
        ("walls", fit, dims, on),
        ("gone", fit, dims, gone),
        ("dimensioned", fit, on_dims, off),
        ("walls_dimensioned", fit, both, gone),
        ("kept_dimensioned", fit, on_dims, on),
        ("interior", fit, both, dict(gone, location_line=3)),
        ("blocked", tight, dims, off),
        ("low_top", fit, dims, dict(on, top_mode="level", top_level_id=levels[0]["id"])),
        ("flipped", fit, dims, dict(on, exterior="right")),
        ("above", fit, dims, dict(on, top_mode="level", top_level_id=above)),
    ]


def _opening(query):
    """One project opened in the preview's way: the first answer, then one for each thing the page can ask."""
    host = PreviewHost(profile("bimxbert"), query)

    def call(method, **kwargs):
        sent = host.message(json.dumps({"id": "1", "method": method, "kwargs": kwargs}))[-1]
        return sent

    try:
        found = {"init": call("init_data")["result"]}
        for name, fit, dims, walls in _asks(found["init"]):
            sent = dict(fit=fit, dimensions=dims, walls=walls)
            if walls is not None and name == "interior":
                sent["dimensions"] = dict(dims, wall_face="interior")
            answer = call("preview", **sent)
            assert answer["ok"], answer
            found[name] = {"sent": sent, "model": answer["result"]}
        found["stale_error"] = call("execute", revision=0)["error"]
        found["accepted"] = call("preview", **found["first"]["sent"])["result"]
        assert call("execute", revision=found["accepted"]["revision"])["result"] == {"accepted": True}
        found["twice_error"] = call("execute", revision=found["accepted"]["revision"])["error"]
    finally:
        host.close()
    return found


@functools.lru_cache(maxsize=None)
def fixtures():
    return {"detail": _opening(""), "metric": _opening("model"), "family": _opening("family"), "old": _opening("old")}


# ---------------------------------------------------------------- the stand-in document
# The page's motion needs a little more of a browser than the kit's stand-in has.
BROWSER = r'''
window.matchMedia = () => ({matches: false, addEventListener() {}});
const moving = new Map();
document.getAnimations = () => [...moving.values()];
document.dispatchEvent = () => true;
document.documentElement = new El("html");
El.prototype.getAnimations = function () { return []; };
El.prototype.animate = function () { return {cancel() {}}; };
document.body.querySelectorAll("[value]").forEach(el => { el.value = el.getAttribute("value"); });
document.body.querySelectorAll("input[checked]").forEach(el => { el.checked = true; });
// In a browser the hidden property is the attribute; the stand-in keeps them apart, and the kit asks for the attribute.
const closest = El.prototype.closest;
El.prototype.closest = function (selector) {
  if (selector !== "[hidden]") return closest.call(this, selector);
  for (let node = this; node && node !== document; node = node.parentNode) if (node.hidden) return node;
  return null;
};
'''

# The drawing, as the page sees it. It records what it is asked and writes lengths the way the real one does.
DRAWING = r'''
const drawn = [];
let drawing = null;
window[NS + "fit"] = {create(options) {
  const places = {mm: [304.8, 0], cm: [30.48, 1], m: [0.3048, 3]}[options.unit];
  const eighths = ["", " 1/8", " 1/4", " 3/8", " 1/2", " 5/8", " 3/4", " 7/8"];
  drawing = {options,
    show: (model, how) => drawn.push(["show", model.revision, how.move]),
    setLayers: layers => drawn.push(["setLayers", Object.assign({}, layers)]),
    frame: index => drawn.push(["frame", index]),
    pin: index => { drawn.push(["pin", index]); options.onPin(index); },
    resize: () => drawn.push(["resize"]),
    noteOf: index => "Piece " + (index + 1) + ", as the drawing says it",
    describe: () => "The spline and its arcs.",
    formatLength(feet) {
      if (places) return (feet * places[0]).toFixed(places[1]) + " " + options.unit;
      const all = Math.round(feet * 96);
      return Math.floor(all / 96) + "'-" + Math.floor(all % 96 / 8) + eighths[all % 8] + '"';
    },
    formatDeviation: inches => places ? (inches * 25.4).toFixed(1) + " mm" : inches.toFixed(3) + " in",
    formatAngle: degrees => degrees + "\u00b0"};
  return drawing;
}};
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
function type(input, value) { moveFocus(input); input.value = value; dispatch(input, "input"); }
function choose(select, value) { moveFocus(select); select.value = String(value); dispatch(select, "change"); }

const spoken = [];
const announce = window[NS + "ui"].announce;
window[NS + "ui"].announce = words => { spoken.push(words); announce(words); };

const F = FIXTURES, D = F.detail, M = F.metric;
const run = () => $("btn-apply"), label = () => $("apply-label").textContent, note = () => $("action-note").textContent;
const state = () => $("tool-state").textContent;
const locked = el => el.getAttribute("aria-disabled") === "true";
const shown = id => !$(id).hidden;
const value = id => $(id).value;
const picked = name => ["preset-tight", "preset-standard", "preset-fewer"].filter(id => $(id).checked).join();
const custom = () => $("preset-custom").textContent === "Custom";
const described = id => ($(id).getAttribute("aria-describedby") || "").split(" ").filter(Boolean);
const asked = () => clone(last("preview").kwargs);
const calls = name => drawn.filter(row => row[0] === name);
const lines = id => $(id).children.map(node => node.textContent);
const problemAt = id => { const node = $(id + "-problem"); return node && !node.hidden ? node.textContent : ""; };
// The first screen: Python's answer to init_data, then to the first preview.
async function open(F_ = D, first, init) {
  await flush();
  await reply("init_data", init || F_.init);
  await reply("preview", first || F_.first.model);
}
// The walls step, on, with Python's answer.
async function walls(model) {
  tap($("chk-walls"));
  await reply("preview", model || D.walls.model);
}
const near = (found, wanted, path = "sent") => {
  if (wanted && typeof wanted === "object") {
    assert.ok(found && typeof found === "object", path + " is " + found);
    assert.deepEqual(Object.keys(found).sort(), Object.keys(wanted).sort(), path);
    Object.keys(wanted).forEach(key => near(found[key], wanted[key], path + "." + key));
  } else if (typeof wanted === "number") assert.ok(Math.abs(found - wanted) < 1e-6, path + " " + found + " != " + wanted);
  else assert.equal(found, wanted, path);
};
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
            DRAWING,
            kit["bridge.js"], kit["tool-ui.js"], kit["motion.js"], before, files["tool.js"],
            HELPERS,
            "(async () => {", body, "})().catch(error => { console.error(error); process.exit(1); });",
        ))
        result = subprocess.run(["node", "-"], input=code, capture_output=True, text=True, encoding="utf-8", timeout=90)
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
                        self.assertNotIn("—", content)            # no em dashes in what a person reads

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

    def test_the_page_uses_the_kits_parts_and_loads_the_drawing_in_order(self):
        page = rendered()["tool.html"]
        for part in ('class="ws-header"', 'class="ws-wordmark"', 'class="ws-motion"', 'data-usage="one-time"', "ws-divider", "ws-actions",
                     "ws-segment", "ws-check", "ws-canvas", "ws-stats", "ws-caption", "/bridge.js", "/tool-ui.js", "/motion.js",
                     "/workspace.css", 'tabindex="0"', '<svg id="drawing"'):
            self.assertIn(part, page)
        self.assertLess(page.index('href="tool.css"'), page.index('href="fit-preview.css"'))
        self.assertLess(page.index('src="fit-preview.js"'), page.index('src="tool.js"'))

    def test_nothing_is_built_from_markup_or_asked_with_a_native_box(self):
        self.assertNotRegex(rendered()["tool.js"], r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\b(confirm|alert|prompt)\(")

    def test_text_is_never_under_12px_and_colors_come_from_tokens(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            with self.subTest(profile=name):
                self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
                for size in re.findall(r"font(?:-size)?:[^;{}]*?\b(\d+(?:\.\d+)?)px", css):
                    self.assertGreaterEqual(float(size), 12, size)
                sizes = re.findall(r"--%s-font-size-[\w-]+: (\d+(?:\.\d+)?)px" % name, assets(name)["tool.css"])
                self.assertTrue(sizes)
                self.assertGreaterEqual(min(map(float, sizes)), 12)
                self.assertIn("forced-colors", css)
            for selector in re.findall(r"^\.([\w-]+)", css, flags=re.M):
                self.assertRegex(selector, r"^(sa|ws)(-|$)")

    def test_one_word_for_one_thing(self):
        page = rendered()["tool.html"]
        read = " ".join(re.findall(r">([^<>]+)<", page) + re.findall(r'(?:aria-label|data-card-title|data-card-body)="([^"]*)"', page))
        self.assertNotRegex(read, r"(?i)\b(deviation|drift\w*|stray\w*|gaps?|chain|convert\w*|frames?)\b")
        self.assertIn('id="layers-distance">Distance from the spline</span>', page)
        self.assertIn("Pan: middle-drag or arrows. Zoom: wheel or + and -. Click a piece, or press [ or ], to pin it. "
                      "F zooms to it. Esc lets go.", page)
        self.assertIn('<p class="ws-caption"><span id="grid-label"></span><span id="canvas-keys">', page)
        self.assertLess(page.index('class="sa-layers"'), page.index('id="legend"'))
        self.assertLess(page.index('id="legend"'), page.index('id="canvas-wrap"'))

    def test_the_foot_only_sticks_when_there_is_height_for_it(self):
        css = rendered()["tool.css"]
        tall = css[css.index("@media (max-width: 760px) and (min-height: 561px)"):]
        self.assertIn("position: sticky", tall)
        self.assertIn("scroll-padding-bottom: var(--sa-foot", tall)
        small = css[css.index("@media (max-width: 760px) and (max-height: 560px)"):css.index("@media (max-width: 760px) and (min-height: 561px)")]
        self.assertIn(".sa-short:not([hidden]) { position: sticky", small)
        self.assertEqual(css.count("position: sticky"), 2, "one line of what needs a change, where the foot doesn't")

    def test_the_preview_pane_scrolls_rather_than_losing_its_numbers_under_the_foot(self):
        css = rendered()["tool.css"]
        wide = css[css.index("@media (min-width: 761px)"):]
        self.assertIn(".sa .ws-preview { overflow-y: auto; }", wide)

    def test_the_pages_classes_stay_clear_of_the_drawings(self):
        ours = set(re.findall(r"\bsa-[\w-]+", rendered()["tool.html"] + rendered()["tool.css"]))
        self.assertFalse({name for name in ours if re.match(r"sa-(strip|comb|joint|segment|legend|source|wall|dim|drawing)", name)}, ours)

    @unittest.skipUnless(shutil.which("node"), "Node required")
    def test_the_script_parses_for_both_profiles(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                result = subprocess.run(["node", "--check", "-"], input=rendered(name)["tool.js"], capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(shutil.which("node"), "Node required")
class FirstScreenTests(NodeCase):
    def test_a_detail_spline_in_feet(self):
        self.run_page(r'''
assert.ok(locked(run())); assert.equal(label(), "Replace spline"); assert.equal(note(), "Reading the spline…");
assert.ok($("main-body").inert);
assert.ok($("presets").classList.contains("sa-none"), "nothing is marked as chosen yet");
assert.equal(sent("init_data").length, 1);
await open();
assert.ok(!$("main-body").inert);
assert.equal(drawing.options.source.kind, "detail"); assert.equal(drawing.options.unit, "ft");
assert.equal(drawing.options.canvas, $("canvas-wrap")); assert.equal(drawing.options.strip, $("strip"));
assert.deepEqual(calls("show"), [["show", D.first.model.revision, false]], "the first is not moved");
assert.deepEqual(calls("setLayers")[0][1], {legend: true, source: true, joints: true, analysis: false, walls: true, comb: false, strip: true});
assert.equal(drawing.options.legend, $("legend")); assert.equal(drawing.options.gridLabel, $("grid-label"));
near(asked(), D.first.sent);
assert.equal(picked(), "preset-standard"); assert.equal($("preset-custom").textContent, "", "nothing for a screen reader to read");
assert.ok(!$("presets").classList.contains("sa-none"));
assert.equal($("lbl-tolerance").textContent, "Farthest from the spline (inches)");
assert.equal($("lbl-height").textContent, "Height (feet)");
assert.equal($("lbl-arc-offset").textContent, "Arc length dimension offset (inches)");
assert.equal(value("in-tolerance"), "0.5"); assert.equal(value("in-min-length"), "6"); assert.equal(value("in-angle"), "10");
assert.ok($("chk-smooth").checked && shown("angle-field"));
assert.ok(!$("chk-walls").checked && !shown("walls-body") && !shown("walls-reason") && !shown("layer-walls-label"));
assert.ok(!$("chk-dims").checked && !shown("dims-body") && !shown("dims-reason"));
assert.equal(label(), "Replace with 8 arcs");
assert.equal(note(), "Deletes the spline and the 2 dimensions on it. The arcs are detail lines in its line style. One Undo takes it all back.");
assert.ok($("action-note").classList.contains("sa-does"), "what a run does is printed in ink");
assert.ok(!locked(run()));
assert.equal(state(), "Ready \u00b7 nothing changed yet");
assert.ok(!shown("dock") && !shown("stale-mark"));
assert.equal($("m-pieces-name").textContent, "Pieces"); assert.equal($("m-pieces").textContent, "8 arcs");
assert.equal($("m-deviation").textContent, "0.338 in"); assert.equal($("m-deviation-limit").textContent, "Limit 0.500 in");
assert.equal($("m-shortest-name").textContent, "Shortest piece"); assert.equal($("m-shortest").textContent, "3'-2 1/8\"");
assert.equal($("m-radius").textContent, "4'-3 1/2\"");
assert.equal($("drawing-text").textContent, "The spline and its arcs.");
assert.deepEqual(spoken, ["Preview ready. Replace with 8 arcs. Farthest from the spline: 0.338 in."], "once");
assert.equal(sent("remember").length, 0, "nothing was chosen");
''')

    def test_a_model_spline_in_a_metric_project(self):
        self.run_page(r'''
await open(M);
assert.equal(drawing.options.unit, "mm");
assert.equal($("lbl-tolerance").textContent, "Farthest from the spline (millimeters)");
assert.equal($("lbl-min-length").textContent, "Shortest piece (millimeters)");
assert.equal(value("in-tolerance"), "12"); assert.equal(value("in-min-length"), "150");
assert.equal(picked(), "preset-standard");
assert.equal($("m-deviation-limit").textContent, "Limit 12.0 mm");
assert.ok($("m-radius").textContent.endsWith(" mm"));
assert.equal($("in-height").value, "3000"); assert.equal($("lbl-height").textContent, "Height (millimeters)");
assert.equal($("lbl-max-radius").textContent, "Largest radius (millimeters)"); assert.equal(value("in-max-radius"), "30000");
assert.equal(value("in-arc-offset"), "300");
near(asked(), M.first.sent);
''')

    def test_a_family_says_why_there_are_no_walls_or_dimensions(self):
        self.run_page(r'''
await open(F.family);
assert.equal($("walls-reason").textContent, "Walls can only be built in a project, not in a family.");
assert.ok(shown("walls-reason") && !shown("walls-toggle") && !shown("walls-body"));
assert.equal($("dims-reason").textContent, F.family.init.dimensions.reason);
assert.ok(shown("dims-reason") && !shown("dims-toggle") && !shown("dims-body"));
assert.equal(asked().walls, null);
assert.equal(asked().dimensions.place_dimensions, false);
assert.equal(label(), "Replace with 4 arcs");
''')

    def test_an_older_revit_has_walls_but_no_dimensions(self):
        self.run_page(r'''
await open(F.old);
assert.ok(shown("walls-toggle") && !shown("walls-reason"));
assert.equal($("dims-reason").textContent, F.old.init.dimensions.reason);
assert.ok(shown("dims-reason") && !shown("dims-toggle") && !shown("dims-body"));
assert.equal(label(), "Replace with 8 arcs");
''')

    def test_a_window_outside_revit_says_so(self):
        self.run_page(r'''
await flush();
assert.equal(note(), "This window needs Revit. Run Spline to Arcs from its button.");
assert.equal(state(), "Stopped"); assert.ok(locked(run())); assert.equal(document.activeElement, $("btn-close"));
''', before="window.bimxbert.hosted = false;")


@unittest.skipUnless(shutil.which("node"), "Node required")
class FitTests(NodeCase):
    def test_a_preset_is_sent_at_once_and_custom_is_said_when_none_matches(self):
        self.run_page(r'''
await open();
tap($("preset-tight"));
assert.equal(sent("preview").length, 2, "at once");
near(asked().fit, {tolerance_in: 0.15, min_length_in: 3, enforce_tangency: true, max_angle_deg: 5});
assert.equal(value("in-tolerance"), "0.15"); assert.equal(value("sl-tolerance"), "0.15"); assert.equal(value("in-angle"), "5");
assert.ok(!custom());
tap($("preset-fewer"));
near(asked().fit, {tolerance_in: 1, min_length_in: 24, enforce_tangency: true, max_angle_deg: 12});
type($("in-tolerance"), "0.7");
assert.equal(picked(), ""); assert.ok(custom()); assert.ok($("presets").classList.contains("sa-none"));
tap($("preset-standard"));
assert.equal(picked(), "preset-standard"); assert.ok(!custom());
assert.equal(value("in-tolerance"), "0.5");
''')

    def test_smooth_joints_off_hides_the_angle_and_is_custom(self):
        self.run_page(r'''
await open();
tap($("chk-smooth"));
assert.ok(!shown("angle-field") && custom());
assert.equal(asked().fit.enforce_tangency, false);
''')

    def test_typing_and_sliding_are_sent_shortly_after(self):
        self.run_page(r'''
await open();
type($("in-tolerance"), "0.25");
assert.equal(sent("preview").length, 1); await wait(99); assert.equal(sent("preview").length, 1);
await wait(1);
assert.equal(asked().fit.tolerance_in, 0.25); assert.equal(value("sl-tolerance"), "0.25");
type($("sl-min-length"), "12"); await wait(100);
assert.equal(asked().fit.min_length_in, 12); assert.equal(value("in-min-length"), "12");
''')

    def test_metric_fields_travel_in_inches(self):
        self.run_page(r'''
await open(M);
type($("in-tolerance"), "25.4"); type($("in-min-length"), "254"); await wait(100);
near([asked().fit.tolerance_in, asked().fit.min_length_in], [1, 10]);
tap($("preset-tight"));
near(asked().fit, {tolerance_in: 4 / 25.4, min_length_in: 75 / 25.4, enforce_tangency: true, max_angle_deg: 5});
assert.equal(value("in-tolerance"), "4"); assert.equal(value("in-min-length"), "75");
''')

    def test_a_project_in_meters_has_small_fields_in_mm_and_long_ones_in_meters(self):
        self.run_page(r'''
const init = clone(M.init); init.unit = "m";
await open(M, null, init); await walls(M.walls.model);
assert.equal($("lbl-tolerance").textContent, "Farthest from the spline (millimeters)");
assert.equal($("lbl-height").textContent, "Height (meters)"); assert.equal(value("in-height"), "3");
assert.equal(problemAt("in-height"), "");
type($("in-height"), "2.7432"); await wait(100);
near(asked().walls.height_ft, 9);
''')

    def test_a_blocked_first_screen_is_announced_as_it_is(self):
        self.run_page(r'''
await open(D, D.blocked.model);
assert.equal(spoken.length, 1);
assert.ok(spoken[0].startsWith(D.blocked.model.diagnosis.summary), spoken[0]);
''')

    def test_the_answer_never_overwrites_the_field_being_typed_in(self):
        self.run_page(r'''
await open();
type($("in-tolerance"), "0.25"); await wait(100);
$("in-tolerance").value = "0.256";          // typed on, not yet seen
const model = clone(D.first.model); model.settings.tolerance_in = 0.25;
await reply("preview", model);
assert.equal(value("in-tolerance"), "0.256");
''')

    def test_a_late_answer_never_replaces_a_newer_one(self):
        self.run_page(r'''
await open();
tap($("preset-tight")); const older = last("preview");
tap($("preset-fewer")); const newer = last("preview");
const fewer = clone(D.first.model); fewer.revision = 9; fewer.metrics.arc_count = 3;
await answer(newer, fewer);
assert.equal(label(), "Replace with 3 arcs");
await answer(older, clone(D.walls.model));
assert.equal(label(), "Replace with 3 arcs");
assert.equal(calls("show").length, 2);
// An older answer that comes while a change still waits to be sent is dropped too.
tap($("preset-tight")); const before = last("preview");
type($("in-tolerance"), "0.3");
await answer(before, clone(D.first.model));
assert.equal(calls("show").length, 2);
''')

    def test_a_number_that_is_not_one_is_said_at_its_field_and_not_sent(self):
        self.run_page(r'''
await open();
type($("in-tolerance"), "");
await wait(699);
assert.equal(problemAt("in-tolerance"), ""); assert.equal($("in-tolerance").getAttribute("aria-invalid"), null, "still typing");
assert.ok(!shown("stale-mark") && note().startsWith("Deletes"));
await wait(1);
assert.equal(problemAt("in-tolerance"), "Enter 0.05 to 6 in.");
assert.equal($("in-tolerance").getAttribute("aria-invalid"), "true");
assert.equal(note(), "Correct the marked field to go on. The preview shows the last values it could use.");
assert.ok(locked(run()) && shown("stale-mark") && custom());
assert.ok(spoken.includes("Enter 0.05 to 6 in. The preview shows the last values it could use."), spoken.join("|"));
assert.ok(document.body.classList.contains("sa-stale"));
assert.equal(state(), "Preview not current");
await wait(500);
assert.equal(sent("preview").length, 1, "nothing is sent");
assert.equal(spoken.filter(words => words.startsWith("Enter ")).length, 1);
type($("in-tolerance"), "7"); await wait(800);
assert.equal(spoken.filter(words => words.startsWith("Enter ")).length, 1, "said once");
tap(run()); assert.equal(sent("execute").length, 0);
type($("in-tolerance"), "0.5"); await wait(100);
assert.equal(problemAt("in-tolerance"), ""); assert.ok(!shown("stale-mark"));
await reply("preview", D.first.model);
assert.ok(!locked(run()));
''')

    def test_a_wrong_number_is_said_on_leaving_the_field_and_cleared_as_soon_as_it_is_right(self):
        self.run_page(r'''
await open();
type($("in-tolerance"), "9");
assert.equal(problemAt("in-tolerance"), "");
moveFocus($("in-min-length"));
assert.equal(problemAt("in-tolerance"), "Enter 0.05 to 6 in."); assert.ok(shown("stale-mark"));
type($("in-tolerance"), "0.4"); assert.equal(problemAt("in-tolerance"), ""); assert.ok(!shown("stale-mark"));
// The button doesn't wait for the pause: a wrong number is said when it is pressed.
await wait(100); await reply("preview", D.first.model);
type($("in-tolerance"), ""); tap(run());
assert.equal(sent("execute").length, 0); assert.equal(problemAt("in-tolerance"), "Enter 0.05 to 6 in.");
''')

    def test_an_angle_says_its_range_with_the_sign(self):
        self.run_page(r'''
await open();
type($("in-angle"), "90"); await wait(700);
assert.equal(problemAt("in-angle"), "Enter 0 to 45°.");
moveFocus($("in-tolerance"));
assert.equal(problemAt("in-angle"), "Enter 0 to 45°.");
''')

    def test_a_wrong_number_with_no_preview_yet_does_not_claim_to_be_reading(self):
        self.run_page(r'''
await flush();
await reply("init_data", D.init);
await fail("preview", "Revit was busy.");
type($("in-tolerance"), "99"); await wait(700);
assert.equal(note(), "Correct the marked field to go on."); assert.ok(locked(run()));
type($("in-tolerance"), "0.5"); await wait(100);
assert.equal(note(), "Reading the spline…"); await reply("preview", D.first.model);
assert.ok(!locked(run()));
''')

    def test_metric_limits_are_round_and_inside_pythons(self):
        self.run_page(r'''
const init = clone(M.init); init.remembered = {min_length_in: 120, tolerance_in: 0.05};
await open(M, null, init);
const limits = id => [$(id).min, $(id).max];
assert.deepEqual(limits("in-tolerance"), ["1.5", "150"]); assert.deepEqual(limits("in-min-length"), ["26", "3000"]);
assert.deepEqual(limits("in-max-radius"), ["500", "3000000"]); assert.deepEqual(limits("in-height"), ["5", "9000000"]);
assert.deepEqual(limits("in-arc-offset"), ["0", "6000"]); assert.deepEqual(limits("in-base-offset"), ["-9000000", "9000000"]);
// What was kept in inches, just outside the round limits, opens on them.
assert.equal(value("in-min-length"), "3000"); assert.equal(value("in-tolerance"), "1.5");
assert.equal(problemAt("in-min-length"), "");
''')

    def test_a_slow_answer_is_said_in_the_header(self):
        self.run_page(r'''
await open();
tap($("preset-tight"));
await wait(399); assert.equal(state(), "Ready \u00b7 nothing changed yet");
await wait(1); assert.equal(state(), "Updating the preview…");
await reply("preview", D.first.model);
assert.equal(state(), "Ready \u00b7 nothing changed yet");
''')

    def test_a_preview_that_fails_keeps_the_last_one_and_can_be_asked_again(self):
        self.run_page(r'''
await open();
tap($("preset-tight"));
await fail("preview", "The spline was deleted.");
assert.ok(note().startsWith("The preview could not be made: The spline was deleted."));
assert.equal(state(), "Preview not current"); assert.ok(shown("stale-mark") && !locked(run()));
assert.equal(label(), "Try again");
assert.ok(sent("client_error").length);
tap(run());
assert.equal(sent("execute").length, 0, "pressing asks again");
assert.equal(sent("preview").length, 3);
await reply("preview", D.first.model);
assert.ok(!shown("stale-mark"));
assert.equal(label(), "Replace with 8 arcs");
''')

    def test_a_first_preview_that_fails_can_be_asked_again(self):
        self.run_page(r'''
await flush();
await reply("init_data", D.init);
await fail("preview", "Revit was busy");
assert.equal(note(), "The preview could not be made: Revit was busy. Press the button to try again, or close this window and run the tool again.");
assert.equal(label(), "Try again"); assert.ok(!locked(run())); assert.equal(state(), "Preview not loaded");
tap(run());
assert.equal(sent("preview").length, 2); assert.equal(sent("execute").length, 0);
assert.ok(locked(run())); assert.equal(note(), "Reading the spline\u2026"); assert.equal(label(), "Replace spline");
await reply("preview", D.first.model);
assert.ok(!locked(run())); assert.equal(label(), "Replace with 8 arcs"); assert.equal(sent("execute").length, 0);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class WallTests(NodeCase):
    def test_walls_are_sent_as_the_defaults_with_enabled(self):
        self.run_page(r'''
await open();
tap($("chk-walls"));
assert.equal(sent("preview").length, 2, "at once");
near(asked(), D.walls.sent);
assert.ok(shown("walls-body") && shown("layer-walls-label"));
assert.deepEqual($("step-walls").scrolled, {block: "nearest"});
assert.equal($("type-width").textContent, drawing.formatLength(D.init.walls.types[0].width_ft) + " wide");
assert.equal(value("sel-type"), String(D.init.walls.default_type_id));
assert.equal($("sel-type").querySelectorAll("option").length, 2);
assert.equal($("sel-location").querySelectorAll("option").length, 6);
assert.equal(value("in-base-offset"), "0"); assert.equal(value("in-height"), "10");
assert.ok($("chk-join").checked && !$("chk-delete").checked);
assert.ok(shown("height-field") && !shown("level-fields"));
await reply("preview", D.walls.model);
assert.equal($("m-pieces-name").textContent, "Walls"); assert.equal($("m-pieces").textContent, "8 walls");
assert.equal($("m-shortest-name").textContent, "Shortest wall"); assert.equal($("m-shortest-note").textContent, "on its centerline");
tap($("chk-walls"));
assert.equal(asked().walls.enabled, false);
assert.ok(!shown("walls-body") && !shown("layer-walls-label"));
''')

    def test_each_wall_choice_is_sent(self):
        self.run_page(r'''
await open(); await walls();
choose($("sel-type"), D.init.walls.types[1].id);
assert.equal(asked().walls.type_id, D.init.walls.types[1].id);
choose($("sel-location"), 3); assert.equal(asked().walls.location_line, 3);
choose($("sel-base"), D.init.walls.levels[1].id); assert.equal(asked().walls.base_level_id, D.init.walls.levels[1].id);
type($("in-base-offset"), "1.5"); type($("in-height"), "12"); await wait(100);
assert.equal(asked().walls.base_offset_ft, 1.5); assert.equal(asked().walls.height_ft, 12);
tap($("top-level"));
assert.equal(asked().walls.top_mode, "level");
assert.ok(!shown("height-field") && shown("level-fields"));
assert.equal(asked().walls.top_level_id, D.init.walls.levels[1].id, "the first level above the base level it started with");
choose($("sel-top"), D.init.walls.levels[2].id); type($("in-top-offset"), "-2"); await wait(100);
assert.equal(asked().walls.top_level_id, D.init.walls.levels[2].id); assert.equal(asked().walls.top_offset_ft, -2);
tap($("chk-join")); assert.equal(asked().walls.join, false);
tap($("top-height")); assert.equal(asked().walls.top_level_id, null);
''')

    def test_metric_wall_fields_travel_in_feet(self):
        self.run_page(r'''
await open(M); await walls(M.walls.model);
type($("in-height"), "2743.2"); type($("in-base-offset"), "304.8"); await wait(100);
near([asked().walls.height_ft, asked().walls.base_offset_ft], [9, 1]);
''')

    def test_a_wall_number_that_is_not_one_is_not_sent(self):
        self.run_page(r'''
await open(); await walls();
const before = sent("preview").length;
type($("in-height"), "0"); await wait(700);
assert.equal(problemAt("in-height"), "Enter 0.01 to 30000 ft."); assert.equal(sent("preview").length, before);
assert.ok(locked(run()));
tap($("preset-tight")); await wait(200);
assert.equal(sent("preview").length, before, "nothing is sent while a field is wrong");
assert.equal(value("in-height"), "0", "and the mistake is not written over");
type($("in-height"), "9"); await wait(100);
assert.equal(asked().walls.height_ft, 9);
''')

    def test_the_exterior_is_said_in_words_and_flip_swaps_it(self):
        self.run_page(r'''
await open(); await walls();
assert.equal($("side-words").textContent, "Exterior on the left, looking from the start. The wall is centered on the line.");
tap($("btn-flip"));
assert.equal(asked().walls.exterior, "right");
assert.ok($("side-words").textContent.startsWith("Exterior on the right,"));
assert.ok(spoken.some(words => words.startsWith("Exterior on the right,")));
choose($("sel-location"), 2);          // the finish face, toward the exterior
assert.ok($("side-words").textContent.endsWith("The wall sits to the left of the line."), $("side-words").textContent);
''')

    def test_a_mirrored_plan_swaps_the_words_but_not_what_is_sent(self):
        self.run_page(r'''
const init = clone(D.init); init.walls.plan_mirrored = true;
await open(D, null, init); await walls();
assert.equal(asked().walls.exterior, "left");
assert.ok($("side-words").textContent.startsWith("Exterior on the right, looking from the start."));
tap($("btn-flip"));
assert.equal(asked().walls.exterior, "right");
assert.ok($("side-words").textContent.startsWith("Exterior on the left,"));
''')

    def test_wall_problems_are_listed_and_stop_the_button(self):
        self.run_page(r'''
await open(); await walls();
tap($("top-level")); choose($("sel-top"), D.init.walls.levels[0].id);
near(asked(), D.low_top.sent);
const all = sent("preview").filter(m => !m.answered);
await answer(all[0], clone(D.walls.model)); await reply("preview", D.low_top.model);
assert.ok(shown("dock") && shown("issue-actions") && shown("btn-goto") && !shown("btn-show-issue") && !shown("issue-title"));
assert.equal($("issue-summary").textContent, "The walls can't be built yet.");
assert.deepEqual(lines("wall-problems"), D.low_top.model.walls.problems);
assert.ok(locked(run()));
assert.equal(label(), "Replace with 8 arcs and build 8 walls");
assert.equal(note(), "Fix the walls, or turn off Build walls on the arcs, to go on.");
assert.equal(state(), "Walls blocked");
await wait(700);
assert.ok(spoken.some(words => words.startsWith("The walls can't be built. The top level")), spoken.join("|"));
tap(run()); assert.equal(sent("execute").length, 0);
tap($("top-height")); await reply("preview", D.walls.model);
assert.ok(!shown("dock") && !locked(run()));
''')

    def test_a_wall_problem_leads_to_its_field(self):
        self.run_page(r'''
await open(); await walls();
tap($("top-level")); await reply("preview", D.low_top.model);
assert.equal(D.low_top.model.walls.field, "top_level_id");
assert.equal($("sel-top").getAttribute("aria-invalid"), "true");
assert.deepEqual(described("sel-top"), ["wall-problem"]);
assert.equal($("wall-problem").textContent, D.low_top.model.walls.problems[0]);
assert.ok(shown("issue-actions") && shown("btn-goto") && !shown("btn-show-issue") && !shown("btn-next-issue"));
assert.equal($("btn-goto").textContent, "Go to it");
tap($("btn-goto")); assert.equal(document.activeElement, $("sel-top"));
// A number field: the number is fine as a number, and stays marked for what the walls make of it.
const low = clone(D.low_top.model); low.walls.field = "height_ft"; low.revision = 50;
tap($("top-height")); await reply("preview", low);
assert.equal($("in-height").getAttribute("aria-invalid"), "true"); assert.deepEqual(described("in-height"), ["wall-problem"]);
assert.equal($("sel-top").getAttribute("aria-invalid"), null); assert.deepEqual(described("sel-top"), []);
// The type keeps what already described it.
const type = clone(low); type.walls.field = "type_id"; type.revision = 51;
tap($("chk-join")); await reply("preview", type);
assert.deepEqual(described("sel-type"), ["type-width", "wall-problem"]);
assert.equal($("in-height").getAttribute("aria-invalid"), null);
tap($("chk-join")); await reply("preview", D.walls.model);
assert.equal($("sel-type").getAttribute("aria-invalid"), null); assert.deepEqual(described("sel-type"), ["type-width"]);
assert.ok(!shown("dock"));
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class DimensionTests(NodeCase):
    def test_the_dimensions_are_sent_as_the_defaults_with_place_dimensions(self):
        self.run_page(r'''
await open();
tap($("chk-dims"));
near(asked(), D.dimensioned.sent);
assert.ok(shown("dims-body") && !shown("face-field") && shown("radial-type-field") && !shown("arc-type-field"));
assert.equal($("lbl-dims").textContent, "Dimension the arcs");
assert.deepEqual($("step-dims").scrolled, {block: "nearest"});
assert.deepEqual($("sel-radial-type").querySelectorAll("option").map(o => o.textContent), ["Project default", "Radius - 3/32\""]);
assert.deepEqual(lines("counts"), ["Counting…"]);
await reply("preview", D.dimensioned.model);
assert.deepEqual(lines("counts"), ["7 of 8 arcs get a radius dimension.", "Left out: 1 arc turns less than 5\u00b0."]);
assert.equal(note(), "Deletes the spline and the 2 dimensions on it. The arcs are detail lines in its line style. Places 7 radius dimensions. One Undo takes it all back.");
assert.equal($("rules-line").textContent, "Skips arcs that turn less than 5\u00b0 and radii over 100'-0\". One for equal radii within 2%.");
''')

    def test_every_rule_and_type_is_sent(self):
        self.run_page(r'''
await open(); tap($("chk-dims"));
tap($("chk-arc-length")); assert.equal(asked().dimensions.arc_length, true);
assert.ok(shown("arc-type-field") && shown("arc-offset-field"));
type($("in-sweep"), "12"); type($("in-max-radius"), "40"); type($("in-run-tolerance"), "3.5"); type($("in-arc-offset"), "18"); await wait(100);
const d = asked().dimensions;
near([d.min_sweep_deg, d.max_radius_ft, d.collapse_tolerance_pct, d.arc_length_offset_in], [12, 40, 3.5, 18]);
assert.ok($("rules-line").textContent.endsWith("Arc length dimension offset 18 in."), $("rules-line").textContent);
choose($("sel-radial-type"), D.init.dimensions.radial_types[0].id);
assert.equal(asked().dimensions.radial_type_id, D.init.dimensions.radial_types[0].id);
choose($("sel-arc-type"), D.init.dimensions.arc_length_types[0].id);
assert.equal(asked().dimensions.arc_length_type_id, D.init.dimensions.arc_length_types[0].id);
tap($("chk-runs")); assert.equal(asked().dimensions.collapse_equal, false); assert.ok(!shown("run-tolerance-field"));
tap($("chk-radial")); assert.equal(asked().dimensions.radial, false);
assert.ok(!shown("radial-type-field") && !shown("max-radius-field") && !shown("run-fields"));
''')

    def test_neither_kind_is_a_next_step_not_an_error(self):
        self.run_page(r'''
await open(); tap($("chk-dims")); tap($("chk-radial"));
const open_ = sent("preview").filter(m => !m.answered);
await answer(open_[0], clone(D.dimensioned.model));
const none = clone(D.dimensioned.model); none.revision = 30; none.dimension_plan.radial = [];
await reply("preview", none);
assert.deepEqual(lines("counts"), ["Choose Radius, Arc length, or both."]);
assert.ok(!locked(run()) && !shown("dock"));
assert.equal(note(), "Deletes the spline and the 2 dimensions on it. The arcs are detail lines in its line style. One Undo takes it all back.");
''')

    def test_with_the_arcs_gone_the_walls_are_dimensioned_on_a_face(self):
        self.run_page(r'''
await open(); await walls(D.walls.model);
tap($("chk-delete")); await reply("preview", D.gone.model);
assert.equal($("lbl-dims").textContent, "Dimension the walls");
tap($("chk-dims")); tap($("chk-arc-length"));
assert.ok(shown("face-field") && $("face-exterior").checked);
assert.equal(asked().dimensions.wall_face, "exterior");
near(asked(), D.walls_dimensioned.sent);
await answer(sent("preview").filter(m => !m.answered)[0], clone(D.gone.model));
await reply("preview", D.walls_dimensioned.model);
assert.ok(lines("counts")[0].startsWith("7 of 8 curved walls get a radius dimension (exterior face)."));
assert.equal(note(), "Deletes the spline and the 2 dimensions on it. Deletes the arcs once the walls are built. " +
  "Places 7 radius and 7 arc length dimensions on the walls. One Undo takes it all back.");
assert.equal(label(), "Build 8 walls");
''')

    def test_the_face_follows_the_location_line_until_the_user_picks_one(self):
        self.run_page(r'''
await open(); await walls(); tap($("chk-delete")); tap($("chk-dims"));
choose($("sel-location"), 3); assert.equal(asked().dimensions.wall_face, "interior"); assert.ok($("face-interior").checked);
choose($("sel-location"), 5); assert.equal(asked().dimensions.wall_face, "interior");
choose($("sel-location"), 4); assert.equal(asked().dimensions.wall_face, "exterior");
tap($("face-interior")); assert.equal(asked().dimensions.wall_face, "interior");
choose($("sel-location"), 0); assert.equal(asked().dimensions.wall_face, "interior", "a chosen face stays");
tap($("chk-delete")); tap($("chk-delete"));
assert.equal(asked().dimensions.wall_face, "exterior", "and is handed back when the arcs stay");
tap($("face-interior")); tap($("chk-walls")); tap($("chk-walls"));
assert.equal(asked().dimensions.wall_face, "exterior");
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class BlockedTests(NodeCase):
    BLOCKED = r'''
await open();
tap($("preset-fewer")); await reply("preview", D.blocked.model);
'''

    def test_a_fit_outside_its_limits_shows_one_issue_and_its_actions(self):
        self.run_page(self.BLOCKED + r'''
const found = D.blocked.model.diagnosis;
assert.ok(shown("dock") && shown("issue-title") && shown("btn-next-issue"));
assert.equal($("issue-summary").textContent, found.summary);
assert.equal($("issue-title").textContent, found.issues[0].title + " (1 of 3)");
assert.equal($("issue-detail").textContent, found.issues[0].detail);
assert.deepEqual($("issue-fixes").children.map(b => b.textContent), found.issues[0].actions.map(a => a.label));
assert.ok(locked(run())); assert.equal(label(), "Replace spline"); assert.equal(state(), "Outside your limits");
assert.equal(note(), "Nothing can be replaced until the fit is within your limits.");
assert.ok($("m-deviation-limit").textContent.startsWith("Over your "));
assert.ok($("m-deviation-limit").classList.contains("sa-over"));
await wait(700);
assert.ok(spoken.some(words => words.startsWith(found.summary) && words.includes(found.issues[0].title) &&
  words.endsWith("Suggested: " + found.issues[0].actions[0].label + ".")));
tap($("btn-show-issue"));
assert.deepEqual(calls("pin"), [["pin", 0]]); assert.deepEqual(calls("frame"), [["frame", 0]]);
assert.equal(spoken[spoken.length - 1], "Piece 1, as the drawing says it");
tap($("btn-next-issue"));
assert.equal($("issue-title").textContent, found.issues[1].title + " (2 of 3)");
tap($("btn-next-issue"));
assert.equal($("issue-title").textContent, found.issues[2].title + " (3 of 3)");
// The third is on the first segment too: showing it does not jump back to the first.
tap($("btn-show-issue"));
assert.equal($("issue-title").textContent, found.issues[2].title + " (3 of 3)");
tap($("btn-next-issue"));
assert.equal($("issue-title").textContent, found.issues[0].title + " (1 of 3)");
drawing.options.onPin(1);
assert.equal($("issue-title").textContent, found.issues[1].title + " (2 of 3)");
drawing.options.onPin(null);
assert.equal($("issue-title").textContent, found.issues[1].title + " (2 of 3)");
tap(run()); assert.equal(sent("execute").length, 0);
''')

    def test_an_action_sets_its_setting_and_is_sent_at_once(self):
        self.run_page(self.BLOCKED + r'''
const before = sent("preview").length, action = D.blocked.model.diagnosis.issues[0].actions[0];
tap($("issue-fixes").children[0]);
assert.equal(sent("preview").length, before + 1);
assert.equal(asked().fit[action.setting], action.value);
assert.equal(value("in-min-length"), String(action.value));
assert.ok($("in-min-length").classList.contains("ws-reveal"), "the field that changed is outlined");
assert.notEqual(document.activeElement, $("in-min-length"), "and the keyboard stays with the problem");
assert.equal(spoken[spoken.length - 1], "Shortest piece is now " + action.value + " in.");
await wait(500);
assert.equal(last("remember").kwargs.chosen[action.setting], action.value);
''')

    def test_an_angle_action_keeps_joints_smooth(self):
        self.run_page(r'''
await open();
tap($("preset-fewer")); await reply("preview", D.blocked.model);
tap($("btn-next-issue")); tap($("btn-next-issue"));
const angle = $("issue-fixes").children[1];
assert.equal(angle.textContent, "Allow 18° at a joint");
tap(angle);
assert.equal(spoken[spoken.length - 1], "Largest angle at a joint is now 18\u00b0.");
assert.equal(asked().fit.max_angle_deg, 18); assert.equal(asked().fit.enforce_tangency, true); assert.equal(value("in-angle"), "18");
''')

    def test_after_a_suggested_fix_the_keyboard_stays_in_the_bar(self):
        self.run_page(self.BLOCKED + r'''
tap($("issue-fixes").children[0]);
const still = clone(D.blocked.model); still.revision = 60;
await reply("preview", still);
assert.equal(document.activeElement, $("btn-show-issue"), "the first button of the rebuilt bar");
tap($("issue-fixes").children[0]); await reply("preview", D.first.model);
assert.ok(!shown("dock"));
assert.equal(document.activeElement, $("canvas-wrap"), "the bar is gone: the drawing, never the button that runs");
''')

    def test_in_a_small_window_what_needs_a_change_is_under_the_drawing(self):
        self.run_page(self.BLOCKED + r'''
const found = D.blocked.model.diagnosis;
const pane = $("canvas-wrap").parentNode, around = pane.children.filter(each => ["canvas-wrap", "dock", "strip"].includes(each.id)).map(each => each.id);
assert.deepEqual(around, ["canvas-wrap", "dock", "strip"]);
assert.ok(shown("short-note")); assert.equal($("short-note").textContent, found.summary);
seen([{isIntersecting: false}, {isIntersecting: true}]); assert.ok(!shown("short-note"), "the bar itself is in view");
seen([{isIntersecting: false}]); assert.ok(shown("short-note"));
tap($("issue-fixes").children[0]);
$("canvas-wrap").getBoundingClientRect = () => ({top: -400, bottom: -120});
await reply("preview", D.first.model);
assert.equal(document.activeElement, $("action-note"), "the drawing is out of view, so the note has the keyboard");
assert.ok(!shown("short-note")); assert.equal($("short-note").textContent, "");
type($("in-tolerance"), "wide"); await wait(900);
assert.ok(shown("short-note")); assert.ok($("short-note").textContent.startsWith("Correct the marked field"));
''', before='let seen; window.IntersectionObserver = class { constructor(fn) { seen = fn; } observe() {} }; '
            'window.innerHeight = 522; window.matchMedia = query => ({matches: !query.includes("min-"), addEventListener() {}});')

    def test_next_takes_the_drawing_along_once_show_it_has_pinned(self):
        self.run_page(self.BLOCKED + r'''
const found = D.blocked.model.diagnosis.issues;
tap($("btn-next-issue"));
assert.deepEqual(calls("pin"), [], "nothing was shown yet");
tap($("btn-show-issue"));
tap($("btn-next-issue"));
assert.deepEqual(calls("pin").pop(), ["pin", found[2].segment_index]);
assert.deepEqual(calls("frame").pop(), ["frame", found[2].segment_index]);
assert.ok($("issue-title").textContent.endsWith("(3 of 3)"));
assert.equal(spoken[spoken.length - 1], $("issue-title").textContent + " Piece " + (found[2].segment_index + 1) + ", as the drawing says it");
// Letting go on the drawing ends it.
drawing.options.onPin(null);
const pins = calls("pin").length;
tap($("btn-next-issue"));
assert.equal(calls("pin").length, pins);
''')

    def test_a_fit_with_no_diagnosis_says_its_message(self):
        self.run_page(r'''
await open();
const model = clone(D.first.model); model.revision = 9; model.valid = false; model.can_run = false; model.diagnosis = null;
model.message = "This fit needs more than 512 pieces.";
tap($("preset-tight")); await reply("preview", model);
assert.equal($("issue-summary").textContent, model.message);
assert.ok(shown("dock") && !shown("issue-actions"));
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class ButtonTests(NodeCase):
    def test_every_form_of_the_label(self):
        self.run_page(r'''
await open();
let revision = 100;
const model = (arcs, straight, walls_) => {
  const made = clone(walls_ ? D.walls.model : D.first.model);
  made.revision = ++revision; made.metrics.arc_count = arcs; made.metrics.line_count = straight; return made;
};
let turn = 0;
async function says(made, words) {
  tap($(["preset-tight", "preset-fewer"][turn++ % 2]));
  await reply("preview", made);
  assert.equal(label(), words);
}
await says(model(8, 0), "Replace with 8 arcs");
await says(model(1, 0), "Replace with 1 arc");
await says(model(7, 1), "Replace with 7 arcs and 1 straight line");
await says(model(0, 2), "Replace with 2 straight lines");
await walls(model(8, 0, true)); assert.equal(label(), "Replace with 8 arcs and build 8 walls");
await says(model(7, 1, true), "Replace with 7 arcs and 1 straight line, and build 8 walls");
assert.equal($("m-pieces").textContent, "8 walls");
tap($("chk-delete")); await reply("preview", D.gone.model);
assert.equal(label(), "Build 8 walls");
assert.equal(note(), "Deletes the spline and the 2 dimensions on it. Deletes the arcs once the walls are built. One Undo takes it all back.");
''')

    def test_a_spline_with_nothing_on_it(self):
        self.run_page(r'''
const init = clone(D.init); init.source.losses = "";
await open(D, null, init);
assert.equal(note(), "Deletes the spline. The arcs are detail lines in its line style. One Undo takes it all back.");
''')

    def test_execute_sends_the_revision_on_screen_then_closes(self):
        self.run_page(r'''
await open();
tap(run());
assert.deepEqual(last("execute").kwargs, {revision: D.first.model.revision});
assert.equal(state(), "Closing\u2026"); assert.ok(locked(run()) && locked($("btn-close")) && $("main-body").inert);
assert.equal(spoken[spoken.length - 1], "Closing this window to make the change in Revit.");
assert.equal(document.body.getAttribute("data-state"), "submitting");
assert.equal(sent("remember").length, 1, "once when the button is pressed");
tap(run()); assert.equal(sent("execute").length, 1);
tap($("btn-close")); assert.equal(sent("close_window").length, 0);
await reply("execute", {accepted: true});
assert.equal(sent("close_window").length, 1);
''')

    def test_a_change_not_yet_answered_is_shown_and_does_not_run_by_itself(self):
        self.run_page(r'''
await open();
type($("in-tolerance"), "0.25");
tap(run());
assert.equal(sent("execute").length, 0);
assert.equal(sent("preview").length, 2, "asked without waiting");
assert.equal(note(), "The preview is updating. Check it, then press the button again.");
assert.ok(spoken.includes(note()));
tap(run()); assert.equal(sent("preview").length, 2, "and not twice");
const model = clone(D.first.model); model.revision = 9;
await reply("preview", model);
assert.equal(sent("execute").length, 0, "it waits to be pressed again");
assert.ok(note().startsWith("Check the preview, then press again. Deletes the spline"));
assert.ok($("action-note").classList.contains("sa-does"));
tap(run());
assert.deepEqual(last("execute").kwargs, {revision: 9});
''')

    def test_a_refusal_is_shown_unlocks_the_page_and_asks_for_a_new_preview(self):
        self.run_page(r'''
await open();
tap(run());
const before = sent("preview").length;
await fail("execute", D.stale_error);
assert.ok(note().startsWith("Nothing was changed: " + D.stale_error), note());
assert.ok($("action-note").classList.contains("problem"));
assert.ok(!$("main-body").inert && !locked(run()) && !locked($("btn-close")));
assert.equal(document.activeElement, run());
assert.equal(sent("preview").length, before + 1);
assert.ok(spoken.some(words => words.startsWith("Nothing was changed: ")));
const model = clone(D.first.model); model.revision = 40;
await reply("preview", model);
tap(run()); assert.deepEqual(last("execute").kwargs, {revision: 40});
assert.equal(sent("close_window").length, 0);
''')

    def test_an_answer_that_does_not_accept_is_a_refusal(self):
        self.run_page(r'''
await open(); tap(run());
await reply("execute", {});
assert.ok(note().startsWith("Nothing was changed: Revit did not accept the change."));
assert.equal(sent("close_window").length, 0);
''')

    def test_a_window_that_will_not_close_is_said_and_can_be_closed(self):
        self.run_page(r'''
await open(); tap(run());
await reply("execute", {accepted: true});
await fail("close_window", "The window is gone.");
assert.equal(note(), "The window did not close by itself. Close it to make the change.");
assert.ok(!locked($("btn-close")));
assert.equal(document.activeElement, $("btn-close"));
''')

    def test_close_keeps_a_setting_not_yet_kept(self):
        self.run_page(r'''
await open();
tap($("btn-close"));
assert.equal(sent("close_window").length, 1); assert.equal(sent("remember").length, 0);
tap($("preset-tight"));
tap($("btn-close"));
assert.equal(sent("remember").length, 1); assert.equal(sent("close_window").length, 2);
await wait(800); assert.equal(sent("remember").length, 1);
''')

    def test_the_page_leaves_escape_to_the_window(self):
        self.run_page(r'''
await open();
const escape = new CustomEvent("bimxbert:escape", {cancelable: true});
window.dispatchEvent(escape);
assert.ok(!escape.defaultPrevented);
const asked_ = new CustomEvent("bimxbert:close-request", {cancelable: true});
window.dispatchEvent(asked_);
assert.ok(!asked_.defaultPrevented);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class MemoryTests(NodeCase):
    def test_settings_layers_and_walls_are_kept_half_a_second_after_they_change(self):
        self.run_page(r'''
await open(); await walls();
tap($("preset-tight"));
await wait(499); assert.equal(sent("remember").length, 0);
await wait(1);
const types = D.init.walls.types, levels = D.init.walls.levels;
assert.deepEqual(last("remember").kwargs.chosen, {tolerance_in: 0.15, min_length_in: 3, enforce_tangency: true, max_angle_deg: 5,
  layers: {legend: true, source: true, joints: true, analysis: false, walls: true, comb: false},
  walls: {location_line: 0, base_offset_ft: 0, top_mode: "unconnected", height_ft: 10, top_offset_ft: 0, join: true,
    type_name: types[0].name, top_level_name: levels[1].name}});
tap($("layer-comb")); await wait(500);
assert.equal(last("remember").kwargs.chosen.layers.comb, true);
assert.deepEqual(calls("setLayers").pop()[1].comb, true);
choose($("sel-type"), types[1].id); await wait(500);
assert.equal(last("remember").kwargs.chosen.walls.type_name, types[1].name);
tap($("layer-strip")); await wait(500);
assert.equal(last("remember").kwargs.chosen.layers.strip, false, "a choice is kept");
''')

    def test_the_strip_is_off_in_a_narrow_window_and_that_is_not_kept_as_a_choice(self):
        self.run_page(r'''
await open();
assert.equal(calls("setLayers")[0][1].strip, false); assert.equal(calls("setLayers")[0][1].comb, false);
assert.ok(!$("layer-strip").checked);
tap($("layer-comb")); await wait(500);
assert.ok(!("strip" in last("remember").kwargs.chosen.layers));
''', before='window.matchMedia = query => ({matches: query === "(max-width: 760px)", addEventListener() {}});')

    def test_what_is_remembered_is_put_back(self):
        self.run_page(r'''
const init = clone(D.init), types = init.walls.types, levels = init.walls.levels;
init.remembered = {tolerance_in: 0.75, min_length_in: 12, enforce_tangency: false, max_angle_deg: 20,
  layers: {comb: true, strip: true, legend: false},
  walls: {type_name: types[1].name, top_level_name: levels[2].name, location_line: 2, exterior: "right", base_offset_ft: 1,
    top_mode: "level", height_ft: 14, top_offset_ft: -1, join: false, delete_arcs: true}};
await open(D, null, init);
assert.equal(value("in-tolerance"), "0.75"); assert.ok(!$("chk-smooth").checked && custom());
assert.ok($("layer-comb").checked && $("layer-strip").checked && !$("layer-legend").checked);
assert.equal(calls("setLayers")[0][1].strip, true);
assert.ok(!$("chk-walls").checked, "walls are off at every start");
assert.equal(value("sel-type"), String(types[1].id)); assert.equal(value("sel-location"), "2");
assert.ok($("top-level").checked); assert.equal(value("sel-top"), String(levels[2].id));
assert.ok(!$("chk-join").checked && !$("chk-delete").checked, "what is deleted starts off");
tap($("chk-walls"));
const w = asked().walls;
assert.deepEqual([w.type_id, w.location_line, w.exterior, w.base_offset_ft, w.top_mode, w.top_level_id, w.top_offset_ft, w.join, w.delete_arcs],
  [types[1].id, 2, "left", 1, "level", levels[2].id, -1, false, false]);
assert.equal(w.base_level_id, init.walls.default_level_id, "the base level is not remembered");
''')

    def test_a_name_this_project_lacks_falls_back_and_stays_remembered(self):
        self.run_page(r'''
const init = clone(D.init);
init.remembered = {walls: {type_name: "Somewhere else", top_level_name: "Mezzanine"}};
await open(D, null, init); await walls();
assert.equal(asked().walls.type_id, init.walls.default_type_id);
tap($("chk-join")); await wait(500);
assert.equal(last("remember").kwargs.chosen.walls.type_name, "Somewhere else");
assert.equal(last("remember").kwargs.chosen.walls.top_level_name, "Mezzanine");
choose($("sel-type"), init.walls.types[1].id); await wait(500);
assert.equal(last("remember").kwargs.chosen.walls.type_name, init.walls.types[1].name);
''')

    def test_a_family_keeps_the_wall_settings_it_cannot_use(self):
        self.run_page(r'''
const init = clone(F.family.init);
init.remembered = {walls: {type_name: "Brick", height_ft: 9}};
await open(F.family, null, init);
tap($("layer-comb")); await wait(500);
assert.deepEqual(last("remember").kwargs.chosen.walls, {type_name: "Brick", height_ft: 9});
''')

    def test_a_preset_kept_in_the_other_unit_system_opens_as_the_same_preset(self):
        self.run_page(r'''
const init = clone(M.init);
init.remembered = {tolerance_in: 0.5, min_length_in: 6, enforce_tangency: true, max_angle_deg: 10};
await open(M, null, init);
assert.equal(picked(), "preset-standard"); assert.equal(value("in-tolerance"), "12"); assert.equal(value("in-min-length"), "150");
''')

    def test_restore_defaults_puts_everything_back_and_forgets(self):
        self.run_page(r'''
const init = clone(D.init);
init.remembered = {tolerance_in: 1.5, layers: {comb: true}, walls: {height_ft: 14, type_name: "Somewhere else"}};
await open(D, null, init); await walls();
tap($("chk-dims")); type($("in-sweep"), "20");
type($("in-height"), "");                    // a mistake goes too
tap($("btn-restore"));
assert.equal(value("in-tolerance"), "0.5"); assert.equal(value("in-height"), "10"); assert.equal(value("in-sweep"), "5");
assert.equal(problemAt("in-height"), "");
assert.ok(!$("layer-comb").checked);
assert.equal(calls("setLayers").pop()[1].comb, false);
assert.ok($("chk-walls").checked && $("chk-dims").checked, "what this run makes stays");
assert.equal($("btn-restore").textContent, "Restored");
assert.ok(spoken.includes("Fit, wall and dimension settings and layers are back to their defaults."));
assert.deepEqual(last("remember").kwargs, {chosen: {}});
await wait(1500);
assert.equal($("btn-restore").textContent, "Restore defaults");
assert.equal(sent("remember").length, 1, "nothing is kept again after forgetting");
assert.equal(asked().walls.height_ft, 10);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class BrokenTests(NodeCase):
    def test_a_script_error_is_reported_announced_and_leaves_only_close(self):
        self.run_page(r'''
await open();
window.dispatchEvent({type: "error", message: "boom", error: {stack: "at tool.js:1"}});
assert.deepEqual(last("client_error").kwargs, {message: "boom", stack: "at tool.js:1"});
const said = "The page stopped working, so nothing can be changed. Close this window and run the tool again.";
assert.equal(note(), said); assert.equal(spoken[spoken.length - 1], said);
assert.equal(state(), "Stopped"); assert.ok(locked(run()) && $("main-body").inert);
assert.equal(document.activeElement, $("btn-close"));
tap(run()); tap($("btn-restore"));
assert.equal(sent("execute").length, 0); assert.equal(sent("remember").length, 0);
tap($("btn-close")); assert.equal(sent("close_window").length, 1);
''')

    def test_a_drawing_that_throws_stops_the_page(self):
        self.run_page(r'''
await flush();
await reply("init_data", D.init);
drawing.show = () => { throw new Error("no canvas"); };
await reply("preview", D.first.model);
assert.ok(note().startsWith("The page stopped working")); assert.equal(document.activeElement, $("btn-close"));
assert.equal(last("client_error").kwargs.message, "no canvas");
''')

    def test_a_missing_drawing_stops_the_page(self):
        self.run_page(r'''
await flush();
delete window.bimxbertfit;
await reply("init_data", D.init);
assert.ok(note().startsWith("The page stopped working"));
assert.ok(sent("client_error").length);
''')

    def test_a_spline_that_cannot_be_read(self):
        self.run_page(r'''
await flush();
await fail("init_data", "No sketch plane.");
assert.equal(note(), "The spline could not be read: No sketch plane. Close this window and run the tool again.");
assert.equal(state(), "Stopped"); assert.ok(locked(run())); assert.equal(document.activeElement, $("btn-close"));
assert.ok(spoken.includes(note()));
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class DrawingTests(NodeCase):
    def test_layers_framing_and_size_reach_the_drawing(self):
        self.run_page(r'''
await open();
tap($("layer-analysis")); assert.equal(calls("setLayers").pop()[1].analysis, true);
tap($("layer-strip")); assert.ok(calls("resize").length);
tap($("btn-all")); assert.deepEqual(calls("frame").pop(), ["frame", null]);
const before = calls("resize").length;
$("canvas-wrap").clientWidth = 300; $("canvas-wrap").clientHeight = 200;
window.dispatchEvent({type: "resize"});
assert.equal(calls("resize").length, before + 1);
tap($("preset-tight")); await reply("preview", D.first.model);
assert.deepEqual(calls("show").pop(), ["show", D.first.model.revision, true], "later models move");
''')

    def test_scrolling_leaves_room_for_the_foot_as_tall_as_it_is(self):
        self.run_page(r'''
await open();
$("foot").offsetHeight = 188; window.dispatchEvent({type: "resize"});
assert.equal(document.documentElement.style["--sa-foot"], "188px");
''')

    def test_nothing_the_user_made_is_read_as_markup(self):
        self.run_page(r'''
const init = clone(D.init);
init.walls.types[0].name = "<img src=x>";
init.walls.levels[0].name = "<b>One</b>";
init.source.losses = "<i>2</i> dimensions";
await open(D, null, init);
assert.equal($("sel-type").querySelectorAll("option")[0].textContent, "<img src=x>");
assert.equal($("sel-base").querySelectorAll("option")[0].textContent, "<b>One</b>");
assert.equal(note(), "Deletes the spline and the <i>2</i> dimensions on it. The arcs are detail lines in its line style. One Undo takes it all back.");
assert.equal(document.body.querySelectorAll("img").filter(el => el.getAttribute("src") === "x").length, 0);
''')


if __name__ == "__main__":
    unittest.main()
