"""The shared preview workspace, and what every ported tool must have in common."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import types
import unittest

from formwork_engine.adapters import web_host
from formwork_engine.adapters.ported_tools import TOOLS
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.config import SURFACE_REQUIRES, SURFACES
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.profile import load_profile
from formwork_engine.tokens import Color, contrast_ratio

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import preview_tool  # noqa: E402

PROFILES = ("bimxbert", "quillmoor")


def profile(name):
    diags = Diagnostics()
    loaded = load_profile(ROOT / "profiles" / name, diags)
    assert loaded is not None and not diags.has_errors
    return loaded


def assets(name):
    files = {f.path.rsplit("/", 1)[-1]: f.content for f in web_host.render(profile(name)).files if "/assets/" in f.path}
    return {key: value.decode("utf-8") for key, value in files.items() if key.endswith((".css", ".js", ".svg"))}


class ToolContractTests(unittest.TestCase):
    def test_every_port_is_a_registered_surface_that_requires_the_kit(self):
        self.assertTrue(preview_tool.TOOLS)
        for surface, tool in preview_tool.TOOLS.items():
            with self.subTest(tool=surface):
                self.assertIn(surface, SURFACES)
                self.assertEqual(set(SURFACE_REQUIRES[surface]), {"pyrevit-sample", "web-host", "ui-kit"})
                schema = json.loads((ROOT / "schemas/firm-config.v1.schema.json").read_text(encoding="utf-8"))
                self.assertIn(surface, schema["properties"]["surfaces"]["items"]["enum"])
                self.assertIn("live Revit", tool.live_gate)

    def test_pages_load_only_the_kit_and_their_own_files(self):
        for name in PROFILES:
            loaded = profile(name)
            kit = {f.path.rsplit("/", 1)[-1] for f in web_host.render(loaded).files if "/assets/" in f.path}
            for surface, tool in preview_tool.TOOLS.items():
                with self.subTest(profile=name, tool=surface):
                    folder = tool.button_dir(loaded) + "/"
                    files = {f.path[len(folder):]: f for f in render_tool(loaded, tool).files if f.path.startswith(folder)}
                    page = files["tool.html"].content.decode("utf-8")
                    self.assertNotRegex(page, r"<style|<script>| style=| on\w+=")
                    for target in re.findall(r'(?:src|href)="([^"]+)"', page):
                        assets_host = "https://{}-assets.test/".format(loaded.config.technical.namespace)
                        if target.startswith(assets_host):
                            self.assertIn(target[len(assets_host):], kit)
                        else:
                            self.assertIn(target, files)

    def test_the_browser_review_page_needs_no_virtual_host(self):
        for surface, tool in preview_tool.TOOLS.items():
            with self.subTest(tool=surface):
                pages = preview_tool.site(profile("bimxbert"), tool)
                html = pages["tool.html"].decode("utf-8")
                self.assertNotIn("-assets.test", html)
                for target in re.findall(r'(?:src|href)="/?([^"]+)"', html):
                    self.assertIn(target, pages)


class WorkspaceStyleTests(unittest.TestCase):
    def test_colors_and_type_come_from_the_firms_tokens(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                css = assets(name)["workspace.css"]
                self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(")
                self.assertIn("var(--{}-color-accent-default)".format(name), css)
                # Text is a token, or a display size: never the 9 to 11 px of the first port.
                for size in re.findall(r"font(?:-size)?:[^;{}]*?\b(\d+(?:\.\d+)?)px", css):
                    self.assertGreaterEqual(float(size), 12, size)
        self.assertNotEqual(assets("bimxbert")["workspace.css"], assets("quillmoor")["workspace.css"])

    def test_text_on_the_control_rail_is_readable_in_every_brand(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                tokens = profile(name).tokens
                rail = tokens.color("color.surface.sunken")
                share = int(re.search(r"\.ws-rail \{ --muted: color-mix\(in srgb, [^ ]+ (\d+)%", assets(name)["workspace.css"]).group(1)) / 100
                soft, ink = tokens.color("color.text.secondary"), tokens.color("color.text.primary")
                note = Color(*(round(a * share + b * (1 - share)) for a, b in
                               ((soft.red, ink.red), (soft.green, ink.green), (soft.blue, ink.blue))))
                for text in (note, ink, tokens.color("color.accent.default")):
                    self.assertGreaterEqual(contrast_ratio(text, rail), 4.5, text)
                self.assertGreaterEqual(contrast_ratio(tokens.color("color.status.danger.fg"), tokens.color("color.status.danger.bg")), 4.5)

    def test_a_tagline_belongs_to_the_firm(self):
        self.assertIn("Precision, with a little possibility.", preview_tool.site(profile("bimxbert"), preview_tool.TOOLS["array-along-path"])["tool.html"].decode("utf-8"))
        page = preview_tool.site(profile("quillmoor"), preview_tool.TOOLS["array-along-path"])["tool.html"].decode("utf-8")
        self.assertIn('<p class="ws-kicker"></p>', page)

    def test_every_class_a_page_uses_is_styled_somewhere(self):
        for surface, tool in preview_tool.TOOLS.items():
            with self.subTest(tool=surface):
                pages = preview_tool.site(profile("bimxbert"), tool)
                css = "".join(pages[k].decode("utf-8") for k in ("_assets/tool.css", "_assets/workspace.css", "tool.css"))
                used = {c for group in re.findall(r'class="([^"]+)"', pages["tool.html"].decode("utf-8")) for c in group.split()}
                self.assertEqual({c for c in used if not re.search(r"\." + re.escape(c) + r"(?![\w-])", css)}, set())


@unittest.skipUnless(shutil.which("node"), "Node required")
class SharedScriptTests(unittest.TestCase):
    def run_node(self, code):
        result = subprocess.run(["node", "-"], input=code, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr[-1500:])

    def test_canvas_navigation_contract(self):
        self.run_node(r'''
const assert = require("node:assert/strict");
let clock = 0;
function target() { const on = {}; return {on, addEventListener: (n, f) => (on[n] = on[n] || []).push(f),
  removeEventListener: (n, f) => { on[n] = (on[n] || []).filter(g => g !== f); }, fire: (n, e) => (on[n] || []).slice().forEach(f => f(e))}; }
const window = target(); const performance = {now: () => clock};
''' + assets("bimxbert")["canvas-nav.js"] + r'''
const nav = window.CanvasNavigation, surface = target(); surface.contains = () => true;
let fits = 0; const dispose = nav.attachFit(surface, () => fits++);
const plain = {closest: () => null};
function click(button, move) {
  surface.fire("pointerdown", {button, pointerId: 1, clientX: 10, clientY: 10, target: plain}); clock += 40;
  if (move) window.fire("pointermove", {pointerId: 1, clientX: 40, clientY: 10});
  window.fire("pointerup", {button, pointerId: 1, clientX: 10, clientY: 10, target: plain}); clock += 100;
}
click(1); assert.equal(fits, 0); click(1); assert.equal(fits, 1);           // double middle-click fits
click(1); click(1, true); assert.equal(fits, 1);                           // a pan never does
clock += 1000; click(0); click(0); assert.equal(fits, 1);                  // the left button belongs to the tool
click(1); clock += 1000; click(1); assert.equal(fits, 1);                  // too slow
assert.ok(nav.isPan({button: 1})); assert.ok(!nav.isPan({button: 0}));
assert.ok(nav.wheelFactor({deltaY: -100, deltaMode: 0}, 1) > 1); assert.ok(nav.wheelFactor({deltaY: 3, deltaMode: 1}, 1) < 1);
assert.equal(1e9 * nav.wheelFactor({deltaY: -100, deltaMode: 0}, 1e9), 1e9);  // clamped
dispose(); clock += 1000; click(1); click(1); assert.equal(fits, 1);
''')

    def test_attached_canvas_pans_zooms_and_yields_to_the_tool(self):
        self.run_node(r'''
const assert = require("node:assert/strict");
function target() { const on = {}; return {on, addEventListener: (n, f) => (on[n] = on[n] || []).push(f), removeEventListener() {},
  fire: (n, e) => { const ev = Object.assign({preventDefault() { ev.stopped = true; }, target: plain}, e); (on[n] || []).slice().forEach(f => f(ev)); return ev; }}; }
const plain = {closest: () => null}, window = target(), performance = {now: () => 0};
''' + assets("bimxbert")["canvas-nav.js"] + r'''
const surface = Object.assign(target(), {contains: () => true, clientWidth: 200, clientHeight: 100, classList: {add() {}, remove() {}},
  getBoundingClientRect: () => ({left: 10, top: 20})});
const camera = {scale: 1, tx: 0, ty: 0}, clicks = [], taken = []; let drawn = 0, framed = 0;
const nav = window.CanvasNavigation.attach(surface, {camera, render: () => drawn++, frame: () => framed++, click: (x, y) => clicks.push([x, y]),
  key: e => { taken.push(e.key); return e.key === "Escape"; }});
const drag = button => { surface.fire("mousedown", {button, clientX: 50, clientY: 50}); window.fire("mousemove", {clientX: 80, clientY: 60}); window.fire("mouseup", {button, clientX: 80, clientY: 60}); };
drag(1); assert.deepEqual([camera.tx, camera.ty], [30, 10]); drag(0); assert.deepEqual([camera.tx, camera.ty], [30, 10]); assert.deepEqual(clicks, []);
surface.fire("mousedown", {button: 0, clientX: 50, clientY: 50}); window.fire("mouseup", {button: 0, clientX: 50, clientY: 50}); assert.deepEqual(clicks, [[40, 30]]);
const at = [(100 - camera.tx) / camera.scale, (50 - camera.ty) / camera.scale];
surface.fire("wheel", {deltaY: -100, deltaMode: 0, clientX: 110, clientY: 70});
assert.ok(Math.abs((100 - camera.tx) / camera.scale - at[0]) < 1e-9 && camera.scale > 1);          // zooms about the pointer
const tx = camera.tx; surface.fire("keydown", {key: "ArrowLeft"}); assert.equal(camera.tx, tx + 24);
surface.fire("keydown", {key: "f"}); nav.fit(); assert.equal(framed, 2);
assert.ok(surface.fire("keydown", {key: "Escape"}).stopped); assert.ok(!surface.fire("keydown", {key: "q"}).stopped);
assert.ok(!surface.fire("keydown", {key: "f", ctrlKey: true}).stopped);                               // the browser's own shortcuts
assert.ok(surface.fire("keydown", {key: "+", ctrlKey: true, altKey: true, getModifierState: name => name === "AltGraph"}).stopped);    // typed with AltGr
''')

    def test_a_number_box_says_what_it_accepts(self):
        self.run_node(r'''
const assert = require("node:assert/strict");
const made = {}, field = {insertBefore: node => { made[node.id] = node; }}, attrs = {};
const document = {readyState: "complete", querySelectorAll: () => [], querySelector: () => null, addEventListener() {}, body: {},
  getElementById: id => made[id] || null, createElement: () => ({hidden: false, textContent: ""})};
const window = {addEventListener() {}, document}, navigator = {}; let hidden = null;
''' + assets("bimxbert")["tool-ui.js"] + r'''
const input = {id: "in-x", value: "60", min: "0.5", max: "50", closest: s => s === "[hidden]" ? hidden : s === ".ws-field" ? field : {nextSibling: null},
  getAttribute: k => k in attrs ? attrs[k] : null, setAttribute: (k, v) => { attrs[k] = v; }, removeAttribute: k => { delete attrs[k]; }};
const check = value => { input.value = value; return window.bimxbertui.checkNumber(input, "ft"); };
attrs["aria-describedby"] = "note";
assert.equal(check("60"), false); assert.equal(made["in-x-problem"].textContent, "Enter 0.5 to 50 ft.");
assert.equal(attrs["aria-describedby"], "note in-x-problem"); assert.equal(attrs["aria-invalid"], "true");
assert.equal(check("5.25"), true); assert.equal(made["in-x-problem"].hidden, true); assert.ok(!("aria-invalid" in attrs));
for (const bad of ["", "abc", "0.4", "1e999"]) assert.equal(check(bad), false);
hidden = {}; assert.equal(check(""), true);                                                          // a hidden field never blocks
''')

    def test_a_pane_width_is_bounded_and_remembered(self):
        self.run_node(r'''
const assert = require("node:assert/strict");
const store = {}; const localStorage = {getItem: k => k in store ? store[k] : null, setItem: (k, v) => { store[k] = v; }};
const document = {readyState: "complete", querySelectorAll: () => [], querySelector: () => null, addEventListener() {}, body: {}};
const window = {addEventListener() {}, document}; const navigator = {};
''' + assets("bimxbert")["tool-ui.js"] + r'''
const on = {}, attrs = {}, css = {};
const handle = {offsetWidth: 9, style: {}, addEventListener: (n, f) => { on[n] = f; }, setAttribute: (k, v) => { attrs[k] = v; }, focus() {},
  classList: {add() {}, remove() {}}, setPointerCapture() {}};
const layout = {clientWidth: 1200, style: {setProperty: (k, v) => { css[k] = v; }}};
const wire = () => window.bimxbertui.wireResizablePane(handle, {layout, pane: {getBoundingClientRect: () => ({width: parseFloat(css["--ws-rail"])})},
  property: "--ws-rail", storageKey: "k", initial: 340, min: 280, max: 520, mainMin: 370});
wire(); assert.equal(css["--ws-rail"], "340px");
const press = (key, shiftKey) => on.keydown({key, shiftKey, preventDefault() {}});
press("ArrowRight"); assert.equal(css["--ws-rail"], "356px"); press("End"); assert.equal(css["--ws-rail"], "520px");
press("ArrowRight", true); assert.equal(css["--ws-rail"], "520px"); press("Home"); assert.equal(attrs["aria-valuenow"], "280");
assert.equal(store.k, "280"); wire(); assert.equal(css["--ws-rail"], "280px"); press("Enter"); assert.equal(css["--ws-rail"], "340px");
on.pointerdown({button: 0, clientX: 100, pointerId: 1, preventDefault() {}}); on.pointermove({clientX: 160}); on.pointerup();
assert.equal(css["--ws-rail"], "400px"); assert.equal(store.k, "400");
layout.clientWidth = 700; press("End"); assert.equal(css["--ws-rail"], (700 - 370 - 9) + "px");   // the preview keeps its room
''')


class PreviewFrameTests(unittest.TestCase):
    def test_a_turned_view_maps_there_and_back(self):
        source = next(f.content for f in web_host.render(profile("bimxbert")).files if f.path.endswith("/preview_frame.py"))
        module = types.ModuleType("preview_frame")
        exec(compile(source.decode("utf-8"), "preview_frame.py", "exec"), module.__dict__)
        plan = module.PreviewFrame(module.view_axes((1, 0, 0), (0, 1, 0), (0, 0, 1)))
        self.assertTrue(plan.identity)
        self.assertEqual(plan.to_page((3, 4, 5)), [3, 4, 5])
        turned = module.PreviewFrame(module.view_axes((0.6, 0.8, 0), (-0.8, 0.6, 0), (0, 0, 1)))
        self.assertFalse(turned.identity)
        for got, want in zip(turned.to_model(turned.to_page((3, 4, 5))), (3, 4, 5)):
            self.assertAlmostEqual(got, want)
        # An elevation of a plan curve keeps the tool's own frame.
        self.assertIsNone(module.view_axes((1, 0, 0), (0, 0, 1), (0, 0, 1)))

    def test_a_category_is_asked_the_way_that_revit_2022_knows(self):
        """``Category.BuiltInCategory`` came with Revit 2023. compat.built_in knows what to do before that."""
        for path in sorted((ROOT / "formwork_engine/templates").rglob("*.py.tmpl")):
            found = re.findall(r"(?<!DB)\.BuiltInCategory\b", path.read_text(encoding="utf-8"))
            self.assertTrue(path.name == "compat.py.tmpl" or not found, path)

    def test_wpf_is_loaded_before_a_tool_imports_from_it(self):
        """IronPython finds System.Windows only once somebody has loaded WPF. ``pyrevit`` does that. Without it, the first button that is pressed after
        Revit has started fails, and works once another one was pressed."""
        looked = 0
        for tool in TOOLS:
            for file in render_tool(profile("bimxbert"), tool).files:
                if not file.path.endswith(".py"):
                    continue
                lines = file.content.decode("utf-8").splitlines()
                uses = [number for number, line in enumerate(lines) if re.match(r"from System\.Windows\b|import System\.Windows\b", line)]
                loads = [number for number, line in enumerate(lines) if re.match(r"(from|import) pyrevit\b|clr\.AddReference\(\"WindowsBase\"\)", line)]
                if uses:
                    looked += 1
                    self.assertTrue(loads and min(loads) < min(uses), file.path)
        self.assertGreaterEqual(looked, 2)


if __name__ == "__main__":
    unittest.main()
