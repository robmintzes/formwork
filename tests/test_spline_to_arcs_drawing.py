"""Spline to Arcs' drawing: the generated script over a stand-in document, with the web kit's own canvas
navigation and motion. The models it draws are what the tool's real Python says on the stand-in Revit, so a
change on either side of the contract shows here. The look is reviewed in a browser."""

from __future__ import annotations

import functools
import json
import math
import re
import shutil
import subprocess
import types
import unittest

from formwork_engine.adapters.spline_to_arcs import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from tests.support import revit_curves
from tests.support.spline_to_arcs import PreviewHost
from tests.test_copy_filters_page import DOM
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

FILES = ("fit-preview.js", "fit-preview.css")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in FILES}


# ---------------------------------------------------------------- what Python says
def _session(query, cases):
    """One project opened in the preview's way: {name: {"init", "model"}} for each (name, fit, walls, dimensions)."""
    host = PreviewHost(profile("bimxbert"), query)

    def call(method, **kwargs):
        sent = host.message(json.dumps({"id": "1", "method": method, "kwargs": kwargs}))[-1]
        assert sent["ok"], sent
        return sent["result"]

    try:
        init, found = call("init_data"), {}
        for name, fit, walls, dimensions in cases:
            if walls is not None:
                walls = dict(init["walls"]["defaults"], enabled=True, type_id=init["walls"]["default_type_id"],
                             base_level_id=init["walls"]["default_level_id"], top_level_id=None, **walls)
            if dimensions is not None:
                dimensions = dict(init["dimensions"]["defaults"], place_dimensions=True, **dimensions)
            found[name] = {"init": init, "model": call("preview", fit=dict(init["fit"], **fit), walls=walls,
                                                       dimensions=dimensions)}
        return found
    finally:
        host.close()


def _hairpin():
    """A project whose spline turns back on itself so sharply that walls can't meet on it."""
    real = revit_curves.project

    def project(kind="detail", unit="feetFractionalInches"):
        doc, _ = real(kind, unit)
        point = revit_curves.XYZ
        curve = revit_curves.NurbSpline(point(0, 0), point(12, 0), point(12, 1), point(0, 1))
        return doc, revit_curves.DetailCurve(doc, curve, view=doc.ActiveView)

    revit_curves.project = project
    try:
        return _session("", (("hairpin", {}, {"location_line": 3}, None),))
    finally:
        revit_curves.project = real


@functools.lru_cache(maxsize=None)
def fixtures():
    tight = {"tolerance_in": 0.05, "min_length_in": 1}
    found = _session("", (
        ("base", {}, None, None),
        ("loose", {"tolerance_in": 0.6}, None, None),
        ("tight", tight, None, None),
        ("bad", {"tolerance_in": 0.05, "min_length_in": 60, "max_angle_deg": 0}, None, None),
        ("walls", {}, {}, None),
        ("onface", {}, {"location_line": 2}, None),
        ("right", {}, {"exterior": "right"}, None),
        ("faces", {}, {"delete_arcs": True}, {"arc_length": True}),
        ("dims", {}, None, {"arc_length": True}),
    ))
    found.update(_session("model", (("metric", {}, {}, {"arc_length": True}),)))
    found.update(_hairpin())
    return found


# ---------------------------------------------------------------- the stand-in document
# Time, frames, animations and a motion preference that the test turns.
BROWSER = r'''
const performance = {now: () => now};
window.requestAnimationFrame = fn => setTimeout(() => fn(now), 16);
const preference = {matches: false, fns: [], addEventListener(name, fn) { this.fns.push(fn); }};
window.matchMedia = () => preference;
const moves = [], running = new Map();
document.getAnimations = () => [...running.values()];
document.dispatchEvent = event => { document.on.filter(l => l.name === event.type).forEach(l => l.fn(event)); return true; };
El.prototype.getAnimations = function () { return running.has(this) ? [running.get(this)] : []; };
El.prototype.animate = function (frames, options) {
  const node = this, animation = {cancel() { running.delete(node); }};
  running.set(node, animation);
  moves.push({node, frames, options, animation});
  return animation;
};
const finish = () => [...running.values()].forEach(animation => { if (animation.onfinish) animation.onfinish(); });
'''

HELPERS = r'''
const F = FIXTURES, NS = "bimxbert";
const close = (a, b, within = 0.11) => assert.ok(Math.abs(a - b) <= within, a + " is not " + b);
const pins = [];
let canvas, strip, drawing, legendRow, gridLabel, D;
function make_(name, more = {}) {
  const c = F[name];
  drawing = make("svg", "", {id: "drawing"});
  canvas = add(make("div", "ws-canvas", {tabindex: "0"}, drawing));
  strip = add(make("div", "", {}));
  legendRow = add(make("div", "", {}));
  gridLabel = add(make("span", "", {}));
  Object.assign(canvas, {clientWidth: 800, clientHeight: 500});
  strip.clientWidth = 800;
  D = window[NS + "fit"].create({canvas, strip, legend: legendRow, gridLabel, source: c.init.source, unit: c.init.unit, onPin: i => pins.push(i)});
  return D;
}
function open(name, layers) {
  make_(name);
  if (layers) D.setLayers(layers);
  D.show(F[name].model, {move: true});
  return F[name].model;
}
const all = {legend: true, source: true, joints: true, analysis: true, comb: true, strip: true, walls: true};
const none = {legend: false, source: false, joints: false, analysis: false, comb: false, strip: false, walls: false};
const find = selector => drawing.querySelectorAll(selector);
const one = selector => { const found = find(selector); assert.equal(found.length, 1, selector + ": " + found.length); return found[0]; };
const d = node => node.getAttribute("d");
// Every point a path goes through by an absolute command.
const points = text => [...text.matchAll(/[ML](-?[\d.]+) (-?[\d.]+)/g)].map(m => [Number(m[1]), Number(m[2])]);
const arcs = () => find("path.sa-arc");
const arc = i => points(d(arcs()[i]));
const middle = list => list[(list.length - 1) / 2 | 0];
const hidden = node => node.getAttribute("display") === "none";
const group = name => one("g." + name);
const sourcePoints = () => points(d(one("path.sa-source")));
// The camera, worked back from the spline as drawn: screen = world * scale + t, y turned over.
function camera(name) {
  const world = F[name].init.source.points, drawn = sourcePoints(), last = world.length - 1;
  const scale = (drawn[last][0] - drawn[0][0]) / (world[last][0] - world[0][0]);
  return {scale, tx: drawn[0][0] - world[0][0] * scale, ty: drawn[0][1] + world[0][1] * scale};
}
const legend = () => legendRow;
const entries = () => legend().querySelectorAll(".sa-legend__text").map(node => node.textContent);
const note = () => canvas.querySelector(".sa-note");
const said = () => note().classList.contains("visible") ? note().textContent : "";
// Pointer events at a point of the drawing.
const at = p => ({clientX: p[0] + 10, clientY: p[1] + 10});
function mouse(type, p, more) { return dispatch(canvas, type, Object.assign({button: 0, detail: 1}, at(p), more)); }
function clickAt(p, detail = 1) { mouse("mousedown", p, {detail}); moveFocus(canvas); mouse("mouseup", p, {detail}); }
const hover = p => mouse("mousemove", p);
const wheel = (p, deltaY) => dispatch(canvas, "wheel", Object.assign({deltaY, deltaMode: 0}, at(p)));
const key = (name, more) => press(name, more, canvas);
const clone = value => JSON.parse(JSON.stringify(value));
// Frames follow one another, so time passes in steps.
async function wait(ms) {
  for (let left = ms; left > 0; left -= 16) tick(Math.min(16, left));
  await new Promise(resolve => setImmediate(resolve));
}
'''


class NodeCase(unittest.TestCase):
    def run_drawing(self, body, name="bimxbert"):
        files = rendered(name)
        kit = assets(name)
        code = "\n".join((
            STAND_IN,
            'const BODY = ["body", {}, []];',
            "const FIXTURES = " + json.dumps(fixtures()) + ";",
            "const CSS = " + json.dumps(files["fit-preview.css"]) + ";",
            DOM,
            BROWSER,
            kit["tool-ui.js"], kit["motion.js"], kit["canvas-nav.js"], files["fit-preview.js"],
            HELPERS.replace('NS = "bimxbert"', 'NS = "{}"'.format(name)),
            # A body that waited on something that never comes would end quietly, so it has to say it reached the end.
            "(async () => {", body, 'process.stdout.write("reached the end");',
            "})().catch(error => { console.error(error); process.exit(1); });",
        ))
        result = subprocess.run(["node", "-"], input=code, capture_output=True, text=True, encoding="utf-8", timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr[-3000:])
        self.assertIn("reached the end", result.stdout, result.stderr[-3000:])


class RenderTests(unittest.TestCase):
    def test_the_drawing_is_neutral_mit_and_offline_for_both_profiles(self):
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

    def test_the_tool_ships_both_files(self):
        self.assertLessEqual(set(FILES), {target for target, _ in TOOL.files})

    def test_nothing_is_built_from_markup_or_needs_inline_style(self):
        for name in PROFILES:
            script = rendered(name)["fit-preview.js"]
            with self.subTest(profile=name):
                self.assertNotRegex(script, r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function")
                self.assertNotRegex(script, r"""setAttribute\(["']style|cssText|createElement\(["'](style|script)""")
                self.assertNotRegex(script, r"\b(confirm|alert|prompt)\(")
                self.assertNotRegex(script, r"https?://")

    def test_text_is_never_under_12px_and_colors_come_from_tokens(self):
        for name in PROFILES:
            css = re.sub(r"/\*.*?\*/", "", rendered(name)["fit-preview.css"], flags=re.S)
            with self.subTest(profile=name):
                self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(|url\(")
                for size in re.findall(r"font(?:-size)?:[^;{}]*?\b(\d+(?:\.\d+)?)px", css):
                    self.assertGreaterEqual(float(size), 12, size)
                self.assertIn("forced-colors: active", css)
                sizes = re.findall(r"--%s-font-size-[\w-]+: (\d+(?:\.\d+)?)px" % name, assets(name)["tool.css"])
                self.assertGreaterEqual(min(map(float, sizes)), 12)
            for selector in re.findall(r"^\s*\.([\w-]+)", css, flags=re.M):
                self.assertRegex(selector, r"^(sa|ws)(-|$)")

    @unittest.skipUnless(shutil.which("node"), "Node required")
    def test_the_script_parses_for_both_profiles(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                result = subprocess.run(["node", "--check", "-"], input=rendered(name)["fit-preview.js"],
                                        capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)


class FixtureTests(unittest.TestCase):
    """The cases below lean on these; if Python stops saying them, they test nothing."""

    def test_python_gives_the_cases_the_drawing_is_tested_on(self):
        found = {name: case["model"] for name, case in fixtures().items()}
        self.assertEqual(len(found["loose"]["segments"]), len(found["base"]["segments"]))
        self.assertGreater(len(found["tight"]["segments"]), len(found["base"]["segments"]))
        self.assertFalse(found["bad"]["valid"])
        self.assertEqual((found["walls"]["walls"]["side"], found["right"]["walls"]["side"]), (1, -1))
        self.assertTrue(found["hairpin"]["walls"]["broken"])
        self.assertTrue(found["faces"]["dimension_plan"]["arc_length"])
        self.assertEqual(fixtures()["metric"]["init"]["unit"], "mm")


@unittest.skipUnless(shutil.which("node"), "Node required")
class NumberTests(NodeCase):
    def test_lengths_and_deviations_read_as_python_writes_them(self):
        values = template_values(profile("bimxbert"), TOOL)
        module = types.ModuleType("spline_profile")
        exec(compile(render_template(TOOL, "profile.py", values), "profile.py", "exec"), module.__dict__)
        lengths = [0, 1 / 96.0, 1 / 192.0, 0.3125, 12.3958, 1.999999, -0.001, -2.5, 4.630315203472601, 0.5 / 304.8, 1234.567]
        deviations = [0, 0.0005, 0.33817679103227505, 0.5, 12 / 25.4, 0.05 / 25.4, 2.3]
        expected = {unit: {"lengths": [module.format_length(v, unit) for v in lengths],
                           "deviations": [module.format_deviation(v, unit) for v in deviations]}
                    for unit in ("ft", "mm", "cm", "m")}
        self.run_drawing("""
const expected = %s, lengths = %s, deviations = %s;
for (const unit of ["ft", "mm", "cm", "m"]) {
  const made = window[NS + "fit"].create({canvas: add(make("div", "", {}, make("svg"))), strip: add(make("div")),
    legend: add(make("div")), gridLabel: add(make("span")),
    source: {points: [], bends: {inflections: [], peaks: []}}, unit});
  assert.deepEqual(lengths.map(made.formatLength), expected[unit].lengths, unit);
  assert.deepEqual(deviations.map(made.formatDeviation), expected[unit].deviations, unit);
  assert.equal(made.formatAngle(2.7954054), "2.8\u00b0");
  assert.equal(made.formatDeviation(null), "not measured");
}
""" % (json.dumps(expected), json.dumps(lengths), json.dumps(deviations)))


@unittest.skipUnless(shutil.which("node"), "Node required")
class DrawingTests(NodeCase):
    def test_one_scale_serves_both_directions_and_y_points_up(self):
        self.run_drawing(r'''
const model = open("base");
const c = camera("base");
assert.ok(c.scale > 0);
F.base.init.source.points.forEach((p, i) => {
  close(sourcePoints()[i][0], p[0] * c.scale + c.tx, 0.2); close(sourcePoints()[i][1], c.ty - p[1] * c.scale, 0.2);
});
assert.equal(arcs().length, model.segments.length);
model.segments.forEach((segment, i) => {
  const ends = [arc(i)[0], arc(i)[arc(i).length - 1]];
  [segment.a, segment.b].forEach((p, n) => { close(ends[n][0], p[0] * c.scale + c.tx, 0.3); close(ends[n][1], c.ty - p[1] * c.scale, 0.3); });
});
// The whole chain is on the canvas.
arcs().forEach((_, i) => arc(i).forEach(p => assert.ok(p[0] >= 0 && p[0] <= 800 && p[1] >= 0 && p[1] <= 500, p.join())));
''')

    def test_neighbors_alternate_and_pieces_outside_the_limits_differ_in_more_than_color(self):
        self.run_drawing(r'''
open("base");
assert.deepEqual(arcs().map(n => n.classList.contains("sa-alt")), arcs().map((_, i) => i % 2 === 1));
assert.equal(d(one("path.sa-bad")), "");
assert.ok(!entries().includes("Outside the limits"));
const bad = F.bad.model;
D.show(bad, {move: false});
assert.deepEqual(arcs().map(n => n.classList.contains("sa-invalid")), bad.segments.map(s => s.invalid));
assert.equal((d(one("path.sa-bad")).match(/Z/g) || []).length, bad.segments.filter(s => s.invalid).length, "a triangle each");
assert.ok(entries().includes("Outside the limits"));
assert.match(CSS, /\.sa-arc\.sa-invalid \{[^}]*stroke-dasharray/);
''')

    def test_every_layer_can_be_taken_off_and_put_back(self):
        self.run_drawing(r'''
open("walls", all);
const layers = () => [one("path.sa-source").parentNode, group("sa-walls"), group("sa-combs"), group("sa-joints")];
const analysis = () => one("path.sa-inflection").parentNode;
assert.ok(layers().every(n => !hidden(n)) && !hidden(analysis()) && !hidden(group("sa-ends")));
assert.ok(!strip.hidden && !legend().hidden);
assert.deepEqual(entries().slice(0, 4), ["Arcs", "Spline", "Joint", "Start and end"]);
["Changes side", "Tight bend", "Wall, exterior heavier", "Farthest from the spline"].forEach(text => assert.ok(entries().includes(text), text));
assert.ok(entries().some(text => /^Distance ×\d+$/.test(text)));
assert.ok(!entries().some(text => text.startsWith("Grid")), "the grid's size is in the caption");
assert.match(gridLabel.textContent, /^Grid: \d+'-\d/);
assert.ok(legendRow.classList.contains("sa-legend")); assert.equal(canvas.querySelector(".sa-legend"), null, "not on the drawing");

D.setLayers(none);
finish();
assert.ok(layers().every(hidden) && hidden(analysis()) && hidden(group("sa-ends")));
assert.ok(strip.hidden && legend().hidden);
assert.ok(arcs().length && !hidden(group("sa-arcs")), "the arcs are the drawing");

D.setLayers({legend: true});
assert.deepEqual(entries(), ["Arcs", "Farthest from the spline"], "only what is on screen");
D.setLayers(all);
assert.ok(layers().every(n => !hidden(n)) && !hidden(analysis()) && !strip.hidden);
''')

    def test_the_start_is_marked_for_whatever_speaks_of_it(self):
        self.run_drawing(r'''
open("walls", none);
assert.ok(hidden(group("sa-ends")));
for (const layer of ["joints", "walls", "analysis", "strip"]) {
  D.setLayers({[layer]: true}); finish();
  assert.ok(!hidden(group("sa-ends")), layer);
  D.setLayers({[layer]: false}); finish();
  assert.ok(hidden(group("sa-ends")), layer);
}
D.setLayers({comb: true, source: true}); finish();
assert.ok(hidden(group("sa-ends")));
// With no walls in the model, the switch for them marks nothing.
D.setLayers({comb: false, walls: true}); D.show(F.base.model, {move: false});
assert.ok(hidden(group("sa-ends")));
''')

    def test_joints_and_ends(self):
        self.run_drawing(r'''
const model = open("base");
const c = camera("base"), ticks = find("line.sa-joint");
assert.equal(ticks.length, model.joints.length);
ticks.forEach((tick, i) => {
  const x = (+tick.getAttribute("x1") + +tick.getAttribute("x2")) / 2, y = (+tick.getAttribute("y1") + +tick.getAttribute("y2")) / 2;
  close(x, model.joints[i].point[0] * c.scale + c.tx, 0.3); close(y, c.ty - model.joints[i].point[1] * c.scale, 0.3);
  // Across the chain: along the joint's normal, turned over with y.
  const run = [+tick.getAttribute("x2") - +tick.getAttribute("x1"), +tick.getAttribute("y2") - +tick.getAttribute("y1")];
  close(run[0] * model.joints[i].normal[1] + run[1] * model.joints[i].normal[0], 0, 0.3);
});
const start = one("circle.sa-start"), end = one("circle.sa-end");
close(+start.getAttribute("cx"), model.ends.start[0] * c.scale + c.tx, 0.3);
close(+end.getAttribute("cx"), model.ends.end[0] * c.scale + c.tx, 0.3);
assert.equal(one("text.sa-start-label").textContent, "Start");
assert.ok(points(d(one("path.sa-start-arrow")))[1][0] > +start.getAttribute("cx"), "the arrow leads along the chain");
''')

    def test_the_bends_say_where_the_spline_turns(self):
        self.run_drawing(r'''
open("base", {analysis: true});
const bends = F.base.init.source.bends;
assert.equal(find("path.sa-inflection").length, bends.inflections.length);
assert.equal(find("path.sa-peak").length, bends.peaks.length);
assert.deepEqual(find("text.sa-bend-label").map(n => n.textContent), bends.peaks.map(p => "bend R " + D.formatLength(p.radius_ft)));
''')

    def test_the_farthest_place_is_marked(self):
        self.run_drawing(r'''
const model = open("base");
const worst = model.segments.reduce((a, b) => b.deviation_in > a.deviation_in ? b : a), c = camera("base");
const ring = d(one("path.sa-worst")).match(/^M(-?[\d.]+) (-?[\d.]+)/);
close(+ring[1], worst.max_deviation_point[0] * c.scale + c.tx - 6, 0.3);
close(+ring[2], c.ty - worst.max_deviation_point[1] * c.scale, 0.3);
''')

    def test_the_comb_is_magnified_so_that_the_worst_hair_draws_24_px(self):
        self.run_drawing(r'''
const model = open("base", {comb: true});
const worst = Math.max(...model.segments.flatMap(s => s.profile.map(r => Math.abs(r.deviation_in))));
const factor = () => Number(entries().find(t => t.startsWith("Distance")).split("×")[1]);
const lengths = () => find("path.sa-comb").flatMap(path => {
  const p = points(d(path)), found = [];
  for (let i = 0; i + 1 < p.length; i += 2) found.push(Math.hypot(p[i + 1][0] - p[i][0], p[i + 1][1] - p[i][1]));
  return found;
});
let c = camera("base");
assert.equal(factor(), Math.round(24 / (worst / 12 * c.scale)));
close(Math.max(...lengths()), 24, 0.3);
assert.ok(find("path.sa-comb--over").every(path => d(path) === ""));
// Zoomed in, the same 24 px is a smaller factor.
wheel([400, 250], -200);
const before = c.scale; c = camera("base");
assert.ok(c.scale > before);
assert.equal(factor(), Math.round(Math.max(1, 24 / (worst / 12 * c.scale))));
// Never below true size.
for (let i = 0; i < 40; i++) wheel([400, 250], -200);
assert.equal(factor(), 1);
''')

    def test_hairs_beyond_the_limit_carry_a_square(self):
        self.run_drawing(r'''
const model = open("bad", {comb: true});
assert.ok(find("path.sa-comb--over").some(path => d(path).includes("h4v4h-4Z")));
assert.ok(entries().includes("Over the limit"));
''')

    def test_walls_stand_on_the_side_python_says_and_meet_at_the_joints(self):
        self.run_drawing(r'''
for (const name of ["walls", "right"]) {
  const model = open(name), found = model.walls, c = camera(name);
  assert.equal(find("g.sa-wall").length, found.walls.length);
  const outer = find("path.sa-wall__outer").map(n => points(d(n))), inner = find("path.sa-wall__inner").map(n => points(d(n)));
  found.walls.forEach((wall, i) => {
    // The middle of the exterior face, half a width to the left (side 1) or right (side -1) of travel.
    const face = middle(outer[i]), world = [(face[0] - c.tx) / c.scale, (c.ty - face[1]) / c.scale];
    const travel = [wall.b[0] - wall.a[0], wall.b[1] - wall.a[1]], off = [world[0] - wall.m[0], world[1] - wall.m[1]];
    const left = Math.sign(travel[0] * off[1] - travel[1] * off[0]);
    assert.equal(left, found.side, name + " wall " + i);
    close(Math.hypot(...off), found.width_ft / 2, 0.02);
  });
  for (let i = 0; i + 1 < outer.length; i++) {
    const end = outer[i][outer[i].length - 1];
    close(end[0], outer[i + 1][0][0], 0.01); close(end[1], outer[i + 1][0][1], 0.01);
    close(inner[i][outer[i].length - 1][0], inner[i + 1][0][0], 0.01);
  }
  assert.ok(find("path.sa-wall__cross").length === 0);
  assert.match(D.describe(), new RegExp("exterior on the " + (found.side === 1 ? "left" : "right")));
  canvas.remove(); strip.remove();
}
''')

    def test_a_wall_that_cannot_be_built_is_dashed_and_crossed(self):
        self.run_drawing(r'''
const model = open("hairpin"), broken = model.walls.broken;
const walls = find("g.sa-wall");
assert.deepEqual(walls.filter(g => g.classList.contains("sa-broken")).map(g => +g.getAttribute("data-wall")), broken);
assert.equal(find("path.sa-wall__cross").length, broken.length);
assert.ok(find("path.sa-wall__cross").every(n => points(d(n)).length === 4));
assert.ok(entries().includes("Wall that can't be built"));
assert.match(D.describe(), /can't be built/);
assert.match(CSS, /\.sa-broken \.sa-wall__outer[^{]*\{[^}]*stroke-dasharray/);
''')

    def test_dimension_tags(self):
        self.run_drawing(r'''
const model = open("dims", {legend: false}), plan = model.dimension_plan;
const expected = plan.radial.map(e => "R " + D.formatLength(e.radius_ft) + (e.typical ? " TYP" : ""))
  .concat(plan.arc_length.map(e => "Arc " + D.formatLength(e.length_ft)));
const shown = find("text.sa-tag").filter(n => !hidden(n)).map(n => n.textContent);
assert.ok(shown.length > expected.length / 2);
shown.forEach(text => assert.ok(expected.includes(text), text));
assert.deepEqual(find("text.sa-tag").map(n => n.textContent).sort(), expected.sort());
// The leader starts on the arc, at its middle.
const c = camera("dims"), entry = plan.radial[0], leader = points(d(find("path.sa-leader")[0]))[0];
const m = middle(arc(entry.index));
close(leader[0], m[0], 0.6); close(leader[1], m[1], 0.6);
// An arc that gets none is quieter; neighbors stop alternating so that none looks quiet.
const tagged = new Set(plan.radial.concat(plan.arc_length).map(e => e.index));
assert.deepEqual(arcs().map(n => n.classList.contains("sa-quiet")), model.segments.map((_, i) => !tagged.has(i)));
assert.ok(arcs().every(n => !n.classList.contains("sa-alt")));
D.show(F.base.model, {move: false});
assert.equal(find("text.sa-tag").length, 0);
assert.ok(arcs().every(n => !n.classList.contains("sa-quiet")));
''')

    def test_a_typical_radius_says_so_and_one_run_quiets_its_neighbors(self):
        self.run_drawing(r'''
const model = clone(F.base.model);
model.dimension_plan = {radial: [{index: 1, radius_ft: model.segments[1].radius_ft, length_ft: 3, typical: true}],
  arc_length: [], skipped: {line: 0, sweep: 0, radius: 0, typical: 1}};
make_("base"); D.show(model, {move: false});
assert.equal(one("text.sa-tag").textContent, "R " + D.formatLength(model.segments[1].radius_ft) + " TYP");
assert.deepEqual(arcs().map(n => n.classList.contains("sa-quiet")), model.segments.map((_, i) => i !== 1));
// Every arc left out by a rule: dimensions are still on.
model.dimension_plan.radial = [];
D.show(model, {move: false});
assert.ok(arcs().every(n => n.classList.contains("sa-quiet")));
''')

    def test_dimensions_measured_on_the_faces_stand_on_the_faces(self):
        self.run_drawing(r'''
const model = open("faces", {legend: false}), c = camera("faces"), half = model.walls.width_ft / 2;
const leaders = find("path.sa-leader").filter(n => !hidden(n));
assert.ok(leaders.length);
leaders.forEach(leader => {
  const start = points(d(leader))[0], world = [(start[0] - c.tx) / c.scale, (c.ty - start[1]) / c.scale];
  const off = Math.min(...model.walls.walls.map(w => Math.hypot(world[0] - w.m[0], world[1] - w.m[1])));
  close(off, half, 0.02);
});
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class ReviewTests(NodeCase):
    def test_arcs_that_go_after_the_walls_are_thin_dashed_and_named_so(self):
        self.run_drawing(r'''
open("faces");
assert.ok(F.faces.model.walls.arcs_go);
assert.ok(arcs().every(n => n.classList.contains("sa-goes") && !n.classList.contains("sa-quiet")));
assert.ok(entries().includes("Arcs, deleted after the walls"), entries().join());
assert.ok(!entries().includes("Arcs") && !entries().includes("No dimension"));
D.show(F.walls.model, {move: false});
assert.ok(arcs().every(n => !n.classList.contains("sa-goes")));
assert.ok(entries().includes("Arcs"));
assert.match(CSS, /\.sa-arc\.sa-goes \{[^}]*stroke-width: 1\.5;[^}]*stroke-dasharray/);
''')

    def test_an_exterior_face_on_the_arc_shows_around_it(self):
        self.run_drawing(r'''
const on = () => find("path.sa-wall__outer").map(n => n.classList.contains("sa-on-arc"));
open("onface"); assert.ok(on().length && on().every(Boolean), on().join());
D.show(F.walls.model, {move: false}); assert.ok(!on().some(Boolean), "a centerline wall stands clear");
const wide = Number(CSS.match(/\.sa-wall__outer\.sa-on-arc \{[^}]*stroke-width: ([\d.]+)/)[1]);
assert.ok(wide >= 7, "wider than the arc over it, on both sides");
// A card-colored gap parts the arc from it, so a thin or dashed arc stays readable.
open("onface");
const gap = Number(CSS.match(/\.sa-wall__gap \{[^}]*stroke-width: ([\d.]+)/)[1]);
assert.ok(gap > 3 && wide - gap >= 3, "gap " + gap + " of " + wide);
assert.equal(find("path.sa-wall__gap").length, find("path.sa-wall__outer").length);
assert.equal(d(find("path.sa-wall__gap")[0]), d(find("path.sa-wall__outer")[0]));
D.show(F.walls.model, {move: false}); assert.equal(find("path.sa-wall__gap").length, 0);
''')

    def test_a_framed_piece_stands_clear_of_its_note(self):
        self.run_drawing(r'''
const model = open("base");
for (const [width, height, noteWidth, noteHeight] of [[800, 500, 320, 230], [574, 278, 320, 190], [336, 278, 320, 180], [821, 158, 500, 120]]) {
  Object.assign(canvas, {clientWidth: width, clientHeight: height}); D.resize();
  Object.assign(note(), {offsetWidth: noteWidth, offsetHeight: noteHeight});
  for (let i = 0; i < model.segments.length; i++) {
    D.pin(i); D.frame(i); await wait(400);
    const left = parseFloat(note().style.left), top = parseFloat(note().style.top);
    arc(i).forEach(p => assert.ok(!(p[0] > left && p[0] < left + noteWidth && p[1] > top && p[1] < top + noteHeight),
      "piece " + i + " under its note at " + width + " x " + height));
    arc(i).forEach(p => assert.ok(p[0] >= 0 && p[0] <= width && p[1] >= 0 && p[1] <= height, "piece " + i + " off " + width + " x " + height));
  }
}
''')

    def test_the_note_is_set_tighter_on_a_small_canvas(self):
        self.run_drawing(r'''
open("base");
const has = name => note().classList.contains(name);
D.pin(0); assert.ok(!has("sa-note--small") && !has("sa-note--columns"));
Object.assign(canvas, {clientWidth: 821, clientHeight: 158}); D.resize();
assert.ok(has("sa-note--small") && has("sa-note--columns"), "short and wide: two columns");
Object.assign(canvas, {clientWidth: 336, clientHeight: 278}); D.resize();
assert.ok(has("sa-note--small") && !has("sa-note--columns"), "narrow: one");
assert.match(CSS, /\.sa-note\.sa-note--columns \{[^}]*column-count: 2/);
''')

    def test_the_pinned_note_docks_away_from_its_piece_and_stays_on_the_canvas(self):
        self.run_drawing(r'''
const model = open("base");
Object.assign(note(), {offsetWidth: 220, offsetHeight: 160});
const box = () => ({left: parseFloat(note().style.left), top: parseFloat(note().style.top)});
for (let i = 0; i < model.segments.length; i++) {
  D.pin(i);
  const b = box(), m = middle(arc(i));
  assert.ok((b.left === 8 || b.left === 800 - 220 - 8) && (b.top === 8 || b.top === 500 - 160 - 8), "a corner: " + JSON.stringify(b));
  assert.ok(!(m[0] > b.left && m[0] < b.left + 220 && m[1] > b.top && m[1] < b.top + 160), "piece " + i + " is covered");
  // Farthest: no other corner stands farther from the piece.
  const away = (l, t) => Math.min(...arc(i).map(p => Math.hypot(Math.max(l - p[0], 0, p[0] - l - 220), Math.max(t - p[1], 0, p[1] - t - 160))));
  const best = Math.max(...[8, 572].flatMap(l => [8, 332].map(t => away(l, t))));
  close(away(b.left, b.top), best, 0.5);
}
// A canvas shorter than the note: never off it.
Object.assign(canvas, {clientHeight: 120}); D.resize();
assert.ok(box().top >= 0 && box().left >= 0);
assert.match(CSS, /\.sa-note \{[^}]*max-height: calc\(100% - 16px\)/);
''')


class ContrastTests(unittest.TestCase):
    def test_the_quieter_strokes_still_stand_out_from_the_card(self):
        def luminance(color):
            parts = [value / 255.0 for value in color]
            parts = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in parts]
            return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

        def ratio(one, other):
            high, low = sorted((luminance(one), luminance(other)), reverse=True)
            return (high + 0.05) / (low + 0.05)

        for name in PROFILES:
            css, tokens = rendered(name)["fit-preview.css"], assets(name)["tool.css"]
            def token(key):
                value = re.search(r"--%s-color-%s: #([0-9a-fA-F]{6})" % (name, key), tokens).group(1)
                return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
            card, accent = token("surface-card"), token("accent-default")
            with self.subTest(profile=name):
                for rule in (r"\.sa-arc\.sa-alt", r"\.sa-trace\.sa-alt"):
                    share = float(re.search(rule + r" \{ stroke: color-mix\(in srgb, var\(--accent\) (\d+)%", css).group(1)) / 100
                    mixed = [accent[i] * share + card[i] * (1 - share) for i in range(3)]
                    self.assertGreaterEqual(ratio(mixed, card), 3.0, rule)
                quiet = re.search(r"\.sa-arc\.sa-quiet \{([^}]*)\}", css).group(1)
                self.assertIn("stroke: var(--muted)", quiet)
                self.assertNotIn("opacity", quiet)
                self.assertGreaterEqual(ratio(token("text-secondary"), card), 3.0)


@unittest.skipUnless(shutil.which("node"), "Node required")
class PointerAndKeyboardTests(NodeCase):
    def test_a_click_pins_and_lets_go_and_a_double_click_frames(self):
        self.run_drawing(r'''
const model = open("walls");
assert.equal(said(), "");
clickAt(middle(arc(2)));
assert.deepEqual(pins, [2]);
assert.ok(arcs()[2].classList.contains("sa-pinned"));
assert.match(said(), /^Piece 3 of \d+ \(pinned\)\nArc\nRadius  /);
assert.ok(said().includes("Length  " + D.formatLength(model.segments[2].length_ft)));
assert.ok(said().includes("From the spline  " + D.formatDeviation(model.segments[2].deviation_in)));
assert.ok(said().includes("Turn at the next joint  " + D.formatAngle(model.segments[2].joint_angle_deg)));
assert.ok(D.noteOf(2).startsWith("Piece 3 of " + model.segments.length + " (pinned), Arc, Radius"), D.noteOf(2));
assert.ok(said().includes("Wall length  " + D.formatLength(model.walls.walls[2].length_ft)));
clickAt(middle(arc(4)));
assert.deepEqual(pins, [2, 4]);
assert.ok(!arcs()[2].classList.contains("sa-pinned"));
clickAt(middle(arc(4)));
assert.deepEqual(pins, [2, 4, null]);
assert.equal(said(), "");
clickAt(middle(arc(1))); clickAt([790, 490]);
assert.deepEqual(pins, [2, 4, null, 1, null], "empty space lets go");

// A double-click arrives as two clicks: the second keeps the pin, then the segment is framed.
pins.length = 0;
const wide = camera("walls").scale, spot = middle(arc(3));
clickAt(spot, 1); clickAt(spot, 2); mouse("dblclick", spot, {detail: 2});
assert.deepEqual(pins, [3]);
await wait(100);
const part = camera("walls").scale;
await wait(400);
const near = camera("walls").scale;
assert.ok(wide < part && part < near, "eases: " + [wide, part, near]);
close(middle(arc(3))[0], 400, 3);
D.frame(null); await wait(400);
close(camera("walls").scale, wide, 1e-3);
''')

    def test_keys_step_through_segments_frame_and_let_go(self):
        self.run_drawing(r'''
const model = open("base"), last = model.segments.length - 1;
moveFocus(canvas);
const spot = () => sourcePoints()[0].join();
// Nothing pinned: the arrows pan, as the kit does.
let before = spot(); key("ArrowRight"); assert.notEqual(spot(), before); assert.deepEqual(pins, []);
key("]"); assert.deepEqual(pins, [0]);
key("]"); key("ArrowRight"); assert.deepEqual(pins, [0, 1, 2]);
key("ArrowLeft"); key("["); assert.deepEqual(pins, [0, 1, 2, 1, 0]);
key("["); assert.deepEqual(pins.length, 5, "the first is the first");
key("End"); key("Home"); assert.deepEqual(pins.slice(5), [last, 0]);
before = spot(); key("ArrowUp"); assert.notEqual(spot(), before, "up and down still pan");
before = spot(); key("ArrowRight", {shiftKey: true}); assert.notEqual(spot(), before); assert.equal(pins.length, 7, "Shift pans");
assert.match(said(), /^Piece 1 of \d+ \(pinned\)/);
assert.equal(document.body.querySelectorAll("[aria-live]").length, 1);
assert.match(document.body.querySelector("[aria-live]").textContent, /^Piece 1 of \d+ \(pinned\), Arc, Radius/);

assert.ok(key("Escape").defaultPrevented); assert.equal(pins[pins.length - 1], null);
assert.ok(!key("Escape").defaultPrevented, "with nothing pinned, Escape is for the window");
pins.length = 0;
key("Enter"); assert.deepEqual(pins, [0]);
const wide = camera("base").scale;
key("f"); await wait(400);
assert.ok(camera("base").scale > wide * 1.5, "F frames the pinned segment");
key("Escape"); key("F"); await wait(400);
close(camera("base").scale, wide, wide * 0.02);
// A step to a segment out of view brings it in.
key("Enter"); key("f"); await wait(400);
key("End"); await wait(400);
const m = middle(arc(last));
assert.ok(m[0] > 0 && m[0] < 800 && m[1] > 0 && m[1] < 500, m.join());
''')

    def test_enter_goes_to_the_failing_segment(self):
        self.run_drawing(r'''
const model = open("bad");
moveFocus(canvas); key("Enter");
assert.deepEqual(pins, [model.diagnosis.primary_segment]);
assert.match(said(), /Outside the limits/);
''')

    def test_escape_from_revit_lets_go_first(self):
        self.run_drawing(r'''
open("base");
const offer = () => { const event = {type: NS + ":escape", defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }};
  window.dispatchEvent(event); return event.defaultPrevented; };
assert.ok(!offer());
D.pin(2);
assert.ok(offer());
assert.deepEqual(pins, [2, null]);
assert.ok(!offer());
''')

    def test_the_page_can_pin_and_frame(self):
        self.run_drawing(r'''
const model = open("base");
D.pin(3); D.pin(3);
assert.deepEqual(pins, [3], "told once");
assert.match(D.describe(), /piece 4 pinned\.$/i);
D.pin(99); assert.deepEqual(pins, [3, null]);
const wide = camera("base").scale;
D.frame(1); await wait(400);
assert.ok(camera("base").scale > wide * 1.5);
assert.deepEqual(pins, [3, null], "framing does not pin");
// Wheel and drag are instant, and stop a move in progress.
D.frame(null); await wait(60);
wheel([400, 250], -100);
const stopped = camera("base").scale;
await wait(400);
close(camera("base").scale, stopped, 1e-6);
// A double middle-click shows everything at once, as in Revit.
const middleClick = () => { dispatch(canvas, "pointerdown", {button: 1, pointerId: 1, clientX: 5, clientY: 5});
  dispatch(canvas, "pointerup", {button: 1, pointerId: 1, clientX: 5, clientY: 5}); };
middleClick(); middleClick();
close(camera("base").scale, wide, 1e-3);
''')

    def test_hover_notes(self):
        self.run_drawing(r'''
const model = open("base", {analysis: true, comb: true});
const tick = find("line.sa-joint")[1];
hover([(+tick.getAttribute("x1") + +tick.getAttribute("x2")) / 2, (+tick.getAttribute("y1") + +tick.getAttribute("y2")) / 2]);
const joint = model.joints[1];
assert.equal(said(), ["Joint 2", "Along the arcs  " + D.formatLength(joint.station_ft), "Turns  " + D.formatAngle(joint.kink_deg),
  "Before  R " + D.formatLength(joint.radius_before_ft), "After  R " + D.formatLength(joint.radius_after_ft)].join("\n"));
const bend = F.base.init.source.bends.peaks[0], c = camera("base");
hover([bend.point[0] * c.scale + c.tx, c.ty - bend.point[1] * c.scale]);
assert.ok(said().startsWith("Tightest bend\nRadius  " + D.formatLength(bend.radius_ft)));
// The tip of the longest hair stands clear of its arc.
let best = null;
find("path.sa-comb").forEach(path => { const p = points(d(path));
  for (let i = 0; i + 1 < p.length; i += 2) {
    const length = Math.hypot(p[i + 1][0] - p[i][0], p[i + 1][1] - p[i][1]);
    if (!best || length > best.length) best = {length, tip: p[i + 1]};
  } });
hover(best.tip);
assert.match(said(), /^From the spline  0\.\d{3} in\nThe spline is on the (left|right)\nAlong the arcs  /);
hover(middle(arc(5)));
assert.match(said(), /^Piece 6 of \d+\nArc\n/);
assert.ok(arcs()[5].classList.contains("sa-hot") && canvas.classList.contains("sa-hovering"));
dispatch(canvas, "mouseleave", {});
assert.equal(said(), "");
assert.ok(!arcs()[5].classList.contains("sa-hot"));
D.pin(0); hover(middle(arc(5))); assert.match(said(), /^Piece 6 of \d+\nArc/);
dispatch(canvas, "mouseleave", {}); assert.match(said(), /^Piece 1 of \d+ \(pinned\)/, "back to the pinned one");
''')

    def test_the_strip_frames_a_place_by_click_and_keys(self):
        self.run_drawing(r'''
const model = open("base", {strip: true});
const svg = strip.querySelector("svg");
assert.equal(strip.getAttribute("tabindex"), "0"); assert.equal(strip.getAttribute("role"), "slider");
assert.equal(svg.querySelectorAll("polyline.sa-trace").length, model.segments.length);
const labels = () => svg.querySelectorAll("text.sa-strip__label").map(n => n.textContent);
assert.ok(labels().includes("+0.500 in") && labels().includes("-0.500 in"));
assert.ok(labels().includes(D.formatLength(model.chain_length_ft)));
// One rule at each joint.
assert.equal((d(svg.querySelector("path.sa-strip__joint")).match(/M/g) || []).length, model.joints.length);
const wide = camera("base").scale;
press("End", {}, strip);
assert.equal(strip.getAttribute("aria-valuenow"), model.chain_length_ft.toFixed(2));
assert.ok(strip.getAttribute("aria-valuetext").startsWith(D.formatLength(model.chain_length_ft) + " along the arcs, "));
assert.ok(strip.getAttribute("aria-valuetext").endsWith(" from the spline"));
assert.match(strip.getAttribute("aria-label"), /^Distance from the spline, along the arcs\./);
press("Home", {}, strip); press("ArrowRight", {shiftKey: true}, strip);
close(+strip.getAttribute("aria-valuenow"), model.chain_length_ft / 10, 0.01);
assert.equal(camera("base").scale, wide, "moving does not zoom");
press("Enter", {}, strip); await wait(400);
assert.ok(camera("base").scale >= wide * 7.9);
D.frame(null); await wait(400);
dispatch(strip, "click", {clientX: 10 + 400, clientY: 20}); await wait(400);
assert.ok(camera("base").scale >= wide * 7.9);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class MotionTests(NodeCase):
    def test_a_fit_with_the_same_segments_travels(self):
        self.run_drawing(r'''
open("base", {comb: true, strip: true});
const before = find("line.sa-joint").map(n => n.getAttribute("x1"));
const ends = () => arc(0)[arc(0).length - 1];
const start = ends();
const moved = clone(F.base.model);
moved.segments[0].b = [moved.segments[0].b[0] + 4, moved.segments[0].b[1]];
moved.segments[0].points = moved.segments[0].points.map((p, i, all) => [p[0] + 4 * i / (all.length - 1), p[1]]);
D.show(moved, {move: true});
assert.deepEqual(ends(), start, "nothing has moved yet");
await wait(64);
const part = ends();
assert.ok(part[0] > start[0] + 1, "on its way");
await wait(400);
const done = ends();
assert.ok(done[0] > part[0] + 1);
assert.equal(find("g.sa-chain").length, 2, "one under the spline and one over");
assert.equal(find("g.sa-ghost").length, 0);
// A change that arrives during a move starts from where things are.
D.show(F.base.model, {move: true});
await wait(64);
const caught = ends();
assert.ok(caught[0] < done[0] && caught[0] > start[0]);
D.show(moved, {move: true});
assert.deepEqual(ends(), caught);
await wait(400);
assert.deepEqual(ends(), done);
''')

    def test_dimensions_that_come_in_during_a_move_are_there_from_the_start(self):
        self.run_drawing(r'''
const plain = clone(F.dims.model);
plain.dimension_plan = {radial: [], arc_length: [], skipped: {}};
open("dims"); D.show(plain);
assert.equal(find("text.sa-tag").length, 0);
D.show(F.dims.model, {move: true});
const placed = () => find("path.sa-leader").filter(n => n.getAttribute("d")).length, first = placed();
assert.ok(first > 0);
await wait(400);
assert.equal(placed(), first);
''')

    def test_a_fit_with_other_segments_cross_fades(self):
        self.run_drawing(r'''
open("base", {strip: true});
D.pin(1);
moves.length = 0;
D.show(F.tight.model, {move: true});
assert.deepEqual(pins, [1, null], "piece 2 is another one now");
assert.equal(arcs().length, F.base.model.segments.length + F.tight.model.segments.length);
const ghosts = find("g.sa-ghost");
assert.equal(ghosts.length, 2);
assert.ok(ghosts.every(g => g.getAttribute("aria-hidden") === "true"));
const fades = moves.map(m => m.frames.map(f => f.opacity).join(">"));
assert.ok(fades.includes("1>0") && fades.includes("0>1"));
assert.equal(strip.querySelector("svg").children.length, 2);
finish();
assert.equal(find("g.sa-ghost").length, 0);
assert.equal(arcs().length, F.tight.model.segments.length);
assert.equal(strip.querySelector("svg").children.length, 1);
''')

    def test_nothing_moves_when_motion_is_off(self):
        self.run_drawing(r'''
preference.matches = true;
open("base", {strip: true});
moves.length = 0;
D.show(F.walls.model, {move: true});
D.show(F.tight.model, {move: true});
D.setLayers({comb: true});
assert.deepEqual(moves, []);
assert.equal(find("g.sa-ghost").length, 0);
assert.equal(arcs().length, F.tight.model.segments.length);
const wide = camera("base").scale;
D.frame(0);
assert.ok(camera("base").scale > wide * 1.5, "framing is at once");
D.setLayers({comb: false});
assert.ok(hidden(group("sa-combs")));
''')

    def test_turning_motion_off_finishes_what_is_moving(self):
        self.run_drawing(r'''
open("base");
D.frame(0); await wait(64);
D.show(F.tight.model, {move: true});
assert.ok(find("g.sa-ghost").length);
D.setLayers({joints: false});
preference.matches = true; preference.fns.forEach(fn => fn({matches: true}));
assert.equal(find("g.sa-ghost").length, 0);
assert.ok(hidden(group("sa-joints")));
const still = d(arcs()[0]);
await wait(400);
assert.equal(d(arcs()[0]), still);
''')

    def test_a_show_without_a_move_is_instant(self):
        self.run_drawing(r'''
open("base");
moves.length = 0;
D.show(F.loose.model, {move: false});
assert.deepEqual(moves, []);
D.show(F.tight.model);
assert.deepEqual(moves, []);
assert.equal(arcs().length, F.tight.model.segments.length);
''')

    def test_resize_is_instant_and_keeps_what_the_user_framed(self):
        self.run_drawing(r'''
open("base", {legend: false});
const wide = camera("base").scale;
Object.assign(canvas, {clientWidth: 400}); D.resize();
assert.ok(camera("base").scale < wide * 0.6, "a fitted view fits again");
wheel([200, 250], -200);
const chosen = camera("base");
Object.assign(canvas, {clientWidth: 600}); D.resize();
close(camera("base").scale, chosen.scale, 1e-6);
close(camera("base").tx, chosen.tx + 100, 0.2);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class DescribeTests(NodeCase):
    def test_the_drawing_in_two_sentences(self):
        self.run_drawing(r'''
make_("base");
assert.equal(D.describe(), "No preview yet.");
const model = F.base.model;
D.show(model, {move: false});
const worst = model.segments.reduce((a, b) => b.deviation_in > a.deviation_in ? b : a);
assert.equal(D.describe(), model.segments.length + " arcs, " + D.formatLength(model.chain_length_ft) + " from start to end, at most " +
  D.formatDeviation(worst.deviation_in) + " from the spline, on piece " + (worst.index + 1) + ". All within the limits.");
D.show(F.bad.model, {move: false});
assert.match(D.describe(), /\. 5 pieces are outside the limits\.$/);
D.show(F.faces.model, {move: false});
const plan = F.faces.model.dimension_plan;
assert.ok(D.describe().includes(F.faces.model.walls.walls.length + " walls with the exterior on the left"));
assert.ok(D.describe().includes((plan.radial.length + plan.arc_length.length) + " dimensions"));
''')

    def test_a_metric_project_reads_in_millimeters(self):
        self.run_drawing(r'''
const model = open("metric", {comb: true, strip: true});
assert.match(D.describe(), /\d+ mm from start to end, at most \d+\.\d mm from the spline/);
assert.match(gridLabel.textContent, /^Grid: \d+ mm$/);
assert.ok(find("text.sa-tag").every(n => /^(R|Arc) \d+ mm( TYP)?$/.test(n.textContent)));
assert.ok(strip.querySelectorAll("text").some(n => n.textContent === "+12.0 mm"));
''')

    def test_the_other_profile_draws_the_same(self):
        self.run_drawing(r'''
open("faces", all);
assert.equal(arcs().length, F.faces.model.segments.length);
assert.ok(!strip.hidden && entries().length > 6);
''', name="quillmoor")


if __name__ == "__main__":
    unittest.main()
