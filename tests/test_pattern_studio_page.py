"""Pattern Studio's page scripts: rendering, the pure math, and how the page talks to the host.

The scripts are classic scripts sharing one global scope, so they are loaded here the way the
page loads them: all of them, in order, over a stand-in DOM, with the web host's own bridge,
canvas navigation and close scripts.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest

from formwork_engine.adapters.tool_port import ToolPort, render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from formwork_engine.profile import load_profile
from formwork_engine.textutil import PLACEHOLDER, TEMPLATE_DIR, render

ROOT = Path(__file__).resolve().parents[1]
PROFILES = ("bimxbert", "quillmoor")

# The order tool.html loads them in: later files use what earlier ones define.
ORDER = (
    "state", "units", "geometry", "transform", "decompile", "analyze", "render", "dims", "preview",
    "tools", "commands", "dimension", "underlay", "pattern-types", "generators", "pattern-file",
    "open-pattern", "import-source", "command-catalog", "shell", "main",
)

# Only the page's own folder is read here; the tool itself is registered with the Python side.
PAGE = ToolPort(
    surface="pattern-studio", title="Pattern Studio", tooltip="", panel="Materials", bundle="PatternStudio",
    templates="pattern_studio", files=(), icon=lambda profile, dark: b"", live_gate="",
)


def profile(name):
    diags = Diagnostics()
    loaded = load_profile(ROOT / "profiles" / name, diags)
    assert loaded is not None and not diags.has_errors
    return loaded


def scripts(name="bimxbert"):
    """[(file name, content)] of the rendered page scripts, in load order."""
    values = template_values(profile(name), PAGE)
    return [(script + ".js", render_template(PAGE, "js/" + script + ".js", values)) for script in ORDER]


def kit_scripts(name="bimxbert"):
    """The web host's bridge and canvas navigation, and the scripts it runs to ask the page to close."""
    values = template_values(profile(name), PAGE)

    def web_host(template):
        source = (TEMPLATE_DIR / "web_host" / (template + ".tmpl")).read_text(encoding="utf-8")
        used = set(PLACEHOLDER.findall(source))
        return render(source, {key: value for key, value in values.items() if key in used})

    wanted = ("_OFFER", "CLOSE_REQUEST_SCRIPT", "ESCAPE_SCRIPT")
    body = [node for node in ast.parse(web_host("host.py")).body
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in wanted]
    host = {}
    exec(compile(ast.Module(body=body, type_ignores=[]), "host.py", "exec"), host)
    return ([("bridge.js", web_host("bridge.js")), ("canvas-nav.js", web_host("canvas-nav.js"))],
            {name: host[name] for name in wanted})


# A DOM just deep enough for the page to load and boot: every element exists when asked for.
STAND_IN = r'''
const vm = require("node:vm");
const assert = require("node:assert/strict");
const near = (a, b, tol) => assert.ok(Math.abs(a - b) < (tol || 1e-9), a + " is not " + b);

function classList() {
  const set = new Set();
  return {add: (...n) => n.forEach(x => set.add(x)), remove: (...n) => n.forEach(x => set.delete(x)),
    contains: n => set.has(n), toggle(n, on) { const want = on === undefined ? !set.has(n) : !!on; want ? set.add(n) : set.delete(n); return want; }};
}
let focusOwner = null;   // the page's document, so focus() has somewhere to show
function element(tag) {
  const attrs = {}, listeners = {};
  const el = {
    tagName: tag || "div", nodeType: 1, id: "", childNodes: [], parentNode: null, style: {setProperty() {}},
    dataset: {}, classList: classList(), value: "", checked: false, hidden: false, disabled: false, textContent: "",
    namespaceURI: "http://www.w3.org/2000/svg", clientWidth: 800, clientHeight: 600, offsetWidth: 100, offsetHeight: 24,
    scrollHeight: 0, scrollTop: 0, options: [],
    setAttribute(k, v) { attrs[k] = String(v); }, getAttribute(k) { return k in attrs ? attrs[k] : null; },
    removeAttribute(k) { delete attrs[k]; }, hasAttribute(k) { return k in attrs; },
    addEventListener(n, f) { (listeners[n] = listeners[n] || []).push(f); }, removeEventListener() {},
    dispatchEvent(e) { (listeners[e.type] || []).forEach(f => f.call(el, e)); return !e.defaultPrevented; },
    click() { el.dispatchEvent({type: "click", target: el, preventDefault() {}, stopPropagation() {}}); },
    appendChild(c) { return el.insertBefore(c, null); },
    insertBefore(c, ref) {
      if (c.parentNode) c.parentNode.removeChild(c);
      const at = ref ? el.childNodes.indexOf(ref) : -1;
      at < 0 ? el.childNodes.push(c) : el.childNodes.splice(at, 0, c);
      c.parentNode = el; return c;
    },
    removeChild(c) { const at = el.childNodes.indexOf(c); if (at >= 0) el.childNodes.splice(at, 1); c.parentNode = null; return c; },
    get children() { return el.childNodes; },
    get firstChild() { return el.childNodes[0] || null; }, get lastChild() { return el.childNodes[el.childNodes.length - 1] || null; },
    get nextSibling() { const p = el.parentNode; return p ? p.childNodes[p.childNodes.indexOf(el) + 1] || null : null; },
    querySelector() { return element(); }, querySelectorAll() { return []; }, closest() { return null; },
    contains(o) { return o === el; }, matches() { return false; }, blur() {}, select() {}, scrollIntoView() {},
    focus() { if (focusOwner) focusOwner.activeElement = el; },
    setSelectionRange() {}, setPointerCapture() {}, getBBox() { return {x: 0, y: 0, width: 10, height: 10}; },
    getBoundingClientRect() { return {left: 0, top: 0, right: 800, bottom: 600, width: 800, height: 600}; }
  };
  Object.defineProperty(el, "innerHTML", {get: () => "", set: () => { el.childNodes.length = 0; }});
  return el;
}

/* The page, loaded as tool.html loads it. host(method, kwargs) stands in for Python;
   without it the page runs as it does in a plain browser. */
function page(host) {
  const byId = {}, bySelector = {}, stored = {}, posted = [], listeners = {};
  const $ = id => { if (!byId[id]) { byId[id] = element(); byId[id].id = id; } return byId[id]; };
  ["shortcuts-overlay", "model-scale-offer", "cursor-prompt", "output-note"].forEach(id => { $(id).hidden = true; });
  $("units").value = "in";
  const targets = ["model", "drafting"].map(v => { const r = element("input"); r.value = v; r.checked = v === "model"; return r; });
  const document = {
    getElementById: $, body: element("body"), title: "Pattern Studio", activeElement: null, addEventListener() {},
    createElement: element, createDocumentFragment: () => element("#fragment"), createElementNS: (ns, tag) => element(tag),
    createTextNode: t => { const n = element("#text"); n.textContent = t; return n; },
    querySelector(sel) {
      if (sel === 'input[name="target"]:checked') return targets.find(r => r.checked);
      const m = /^input\[name="target"\]\[value="(\w+)"\]$/.exec(sel);
      if (m) return targets.find(r => r.value === m[1]);
      if (sel === ".pr-modal-backdrop.is-open") return null;
      return bySelector[sel] || (bySelector[sel] = element());
    },
    querySelectorAll: sel => sel === 'input[name="target"]' ? targets : []
  };
  focusOwner = document;
  class CustomEvent {
    constructor(type, init) { this.type = type; this.cancelable = !!(init && init.cancelable); this.defaultPrevented = false; }
    preventDefault() { if (this.cancelable) this.defaultPrevented = true; }
  }
  const later = (f, ms) => { const t = setTimeout(f, ms); t.unref(); return t; };
  const window = {
    document, CustomEvent, console: {log() {}, warn() {}, error() {}},
    localStorage: {getItem: k => k in stored ? stored[k] : null, setItem: (k, v) => { stored[k] = String(v); }},
    setTimeout: later, clearTimeout, requestAnimationFrame: f => later(() => f(0), 0), performance: {now: () => Date.now()},
    navigator: {}, location: {search: ""}, matchMedia: () => ({matches: false, addEventListener() {}}), getComputedStyle: () => ({}),
    MutationObserver: class { observe() {} }, innerWidth: 1280, innerHeight: 800,
    addEventListener(n, f) { (listeners[n] = listeners[n] || []).push(f); }, removeEventListener() {},
    dispatchEvent(e) { (listeners[e.type] || []).slice().forEach(f => f(e)); return !e.defaultPrevented; },
    // What the page asked in its own dialog, and the answer it gets; hold keeps a question open.
    confirms: [], confirmAnswer: true, hold: false, answer: null, opened: [],
    confirm() { throw new Error("The page asks in its own dialog, never the browser's"); }
  };
  window.window = window;
  if (host) {
    let receive = null;
    window.chrome = {webview: {
      addEventListener: (name, f) => { receive = f; },
      postMessage(text) {
        const message = JSON.parse(text);
        posted.push([message.method, message.kwargs]);
        setImmediate(() => {
          let reply;
          try { reply = {id: message.id, ok: true, result: host(message.method, message.kwargs)}; }
          catch (error) { reply = {id: message.id, ok: false, error: error.message}; }
          receive({data: reply});
        });
      }
    }};
  }
  // The kit's menus, cards, search and dialogs have tests of their own; here they only need to answer.
  const dialogs = [], announced = [];
  window[NS + "ui"] = {closeMenus: () => false, wireMenuButton() {}, wireHoverCards: () => ({close: () => false}),
    wireCommandSearch: () => ({isActive: () => false, escape: () => false}), wireToolbar: () => ({refresh() {}}),
    announce: text => announced.push(text), revealSetting() {},
    openDialog(element, options) {
      window.opened.push(element.id);
      const dialog = {element, options};
      dialogs.push(dialog);
      return {close() { const at = dialogs.indexOf(dialog); if (at >= 0) dialogs.splice(at, 1); return at >= 0; }};
    },
    dialogOpen: () => dialogs.length ? dialogs[dialogs.length - 1].element : null,
    ask(options) {
      window.confirms.push(options);
      return window.hold ? new Promise(resolve => { window.answer = resolve; }) : Promise.resolve(window.confirmAnswer);
    }};
  const context = vm.createContext(window);
  SOURCES.forEach(([name, source]) => vm.runInContext(source, context, {filename: name}));
  return {window, $, posted, stored, dialogs, announced, run: code => vm.runInContext(code, context),
    // Values made inside the page are compared as plain data.
    value: code => JSON.parse(vm.runInContext("JSON.stringify(" + code + ")", context)),
    settle: () => new Promise(resolve => setTimeout(resolve, 30))};
}
'''


@unittest.skipUnless(shutil.which("node"), "Node required for the page scripts")
class PageCase(unittest.TestCase):
    def run_node(self, body):
        kit, host = kit_scripts()
        code = ("const SOURCES = " + json.dumps(kit + scripts()) + ";\n"
                + "const HOST = " + json.dumps(host) + ";\nconst NS = 'bimxbert';\n" + STAND_IN
                + "(async () => {\n" + body + "\n})().catch(e => { console.error(e.stack); process.exit(1); });\n")
        result = subprocess.run(["node", "-"], input=code, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr[-2000:])


class RenderTests(unittest.TestCase):
    def test_the_page_is_the_listed_scripts(self):
        folder = TEMPLATE_DIR / "pattern_studio" / "js"
        found = {path.name[:-len(".js.tmpl")] for path in folder.glob("*.js.tmpl")}
        # The motion script belongs to the look, which is ported separately.
        self.assertEqual(found - {"tool-motion"}, set(ORDER))

    @unittest.skipUnless(shutil.which("node"), "Node required to parse the scripts")
    def test_every_script_parses_for_both_profiles(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                code = ("const vm = require('node:vm');\nfor (const [file, source] of " + json.dumps(scripts(name))
                        + ") new vm.Script(source, {filename: file});\n")
                result = subprocess.run(["node", "-"], input=code, capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr[-2000:])

    def test_the_outputs_are_neutral_licensed_and_offline(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                rendered = scripts(name)
                diags = Diagnostics()
                check_outputs([text_file("page/" + file, content, "pattern-studio") for file, content in rendered], diags)
                self.assertFalse(diags.has_errors, diags.items)
                for file, content in rendered:
                    self.assertIn("SPDX-License-Identifier: GPL-3.0-only", content[:400], file)
                    self.assertNotIn("{{", content, file)
                    # One named constant may spell the source tool's file names, so its files still open.
                    rest = "\n".join(line for line in content.splitlines() if not line.startswith("  var SOURCE_TOOL = "))
                    self.assertIsNone(re.search(r"(?i)rockwell|rgdt|\brg-|\bRG\b|IvyPresto|Proxima Nova", rest), file)
        self.assertIn("pyrevitlabs/pyRevit", dict(scripts())["pattern-types.js"][:1200])


class PureScriptTests(PageCase):
    """The files with no page of their own, against fixed values taken from the source tool."""

    def test_units(self):
        self.run_node(r'''
const p = page();
const read = (text, unit) => p.value("parseLength(" + JSON.stringify(text) + ", '" + unit + "')");
assert.deepEqual([read("1'-6 1/4\"", "in"), read("2\"", "mm"), read("1'-6 mm", "in"), read("-", "in")], [18.25, 50.8, null, null]);
assert.deepEqual(p.value(`[formatLength(18.25, "in"), formatLength(1 / 3, "in"), formatLength(12.5, "mm"), parseAngle("45 deg"), parseFactor("3/4")]`),
  ['18 1/4"', '≈0.3333"', "12.5 mm", 45, 0.75]);
''')

    def test_geometry(self):
        self.run_node(r'''
const p = page();
p.run(`S.cell = {width: 12, height: 12}; S.tileStagger = 0.5; S.shapes = [{id: "a", type: "line", a: {x: -6, y: 0}, b: {x: 18, y: 12}}];`);
assert.deepEqual(p.value(`clipLineToCell(S.shapes[0])`),
  {id: "a", a: {x: 0, y: 3}, b: {x: 12, y: 9}, trimmedA: true, trimmedB: true});
assert.deepEqual(p.value(`[getPatternCell(), getPatternLines().length]`), [{width: 12, height: 24, rows: 2}, 3]);
assert.equal(p.value(`buildPlanarArrangement(shapeToLines({id: "r", type: "rect", a: {x: 0, y: 0}, b: {x: 4, y: 4}})
  .concat({a: {x: 0, y: 0}, b: {x: 4, y: 4}})).faces.length`), 2);
''')

    def test_transform(self):
        self.run_node(r'''
const p = page();
const rect = `{id: "r", type: "rect", a: {x: 0, y: 0}, b: {x: 2, y: 1}}`;
assert.equal(p.value(`rotateShape(${rect}, {x: 0, y: 0}, 45).type`), "polyline");
assert.deepEqual(p.value(`rotateShape(${rect}, {x: 0, y: 0}, 90).b`).y, 2);
assert.equal(p.value(`offsetShape({id: "c", type: "circle", center: {x: 0, y: 0}, radius: 2}, 0.5, {x: 0, y: 0}).shape.radius`), 1.5);
assert.equal(p.value(`scaleDrawingNote(scaleDrawingXY([{id: "c", type: "circle", center: {x: 1, y: 1}, radius: 1}], [], 2, 3))`),
  "1 curve became a polyline to stretch unevenly.");
''')

    def test_decompile(self):
        self.run_node(r'''
const p = page();
const brick = p.value(`PSDecompile.decompile([
  {angle: 0, origin: {u: 0, v: 0}, shift: 0, offset: 4, dashes: []},
  {angle: Math.PI / 2, origin: {u: 0, v: 0}, shift: 4, offset: 4, dashes: [4, -4]}
], {lineLimit: 1200, maxCell: 1200, dotLength: 1 / 128, dotLabel: "dot"})`);
assert.deepEqual([brick.cell, brick.lines.length], [{width: 8, height: 8}, 4]);
const file = [";%UNITS=MM", "*Grid,test", ";%TYPE=MODEL", "0, 0,0, 0,10", "90, 0,0, 0,10, 5,-5"].join(String.fromCharCode(10));
const pat = p.value("PSDecompile.parsePat(" + JSON.stringify(file) + ")");
assert.deepEqual([pat.length, pat[0].name, pat[0].type, pat[0].units, pat[0].grids.length], [1, "Grid", "model", "mm", 2]);
''')

    def test_analyze(self):
        self.run_node(r'''
const p = page();
const check = lines => { p.run(`S.cell = {width: 12, height: 12}; S.tileStagger = 0; S.shapes = ` + JSON.stringify(lines)); return p.value(`analyze()`); };
const line = (id, a, b) => ({id, type: "line", a: {x: a[0], y: a[1]}, b: {x: b[0], y: b[1]}});
const clean = check([line("d", [0, 0], [12, 12])]);
assert.deepEqual([clean.fatal, clean.seamCount, clean.ignoredCount, clean.gap], [0, 0, 0, null]);
const broken = check([line("s", [0, 3], [6, 9]), line("o", [20, 20], [22, 22])]);
assert.deepEqual([broken.seamCount, broken.ignoredCount, broken.gap.edge], [1, 1, "right"]);
assert.equal(check([line("z", [1, 1], [1, 1])]).fatal, 1);
''')

    def test_pattern_types(self):
        self.run_node(r'''
const p = page();
const built = id => p.value(`(function (t) { var r = PatternTypes.build(t, PatternTypes.defaultParams(t, "in"), "in");
  return [r.cell, r.stagger || 0, r.segs.length, PatternTypes.revitTurns(r, "in", "model").turned]; })(PatternTypes.byId["${id}"])`);
assert.deepEqual(built("running-bond"), [{width: 8.375, height: 5.25}, 0, 6, 0]);
assert.deepEqual(built("herringbone"), [{width: 16.970562748477143, height: 4.242640687119286}, 0, 6, 0]);
assert.deepEqual(built("hexagon"), [{width: 6.928203230275509, height: 12}, 0, 7, 0]);
assert.equal(p.value(`PatternTypes.TYPES.length`), 26);
// A line at an angle the engine can't repeat is reported, not silently accepted.
assert.equal(p.value(`PatternTypes.revitTurns({cell: {width: 12, height: 12}, segs: [{a: {x: 0, y: 0}, b: {x: 12, y: 0.37}}]}, "in", "model").turned`), 1);
''')

    def test_pattern_file(self):
        source_tool = re.search(r'var SOURCE_TOOL = \{extension: "([^"]+)", format: "([^"]+)"\}', dict(scripts())["pattern-file.js"])
        extension, format_id = source_tool.groups()
        self.run_node(r'''
const p = page();
const [extension, formatId] = ''' + json.dumps([extension, format_id]) + r''';
p.run(`var doc = PSPatternFile.build({name: " Brick ", target: "model", unit: "in", studio_drawing: {version: 1, unit: "in",
  cell: {width: 8, height: 4}, shapes: [{id: "a", type: "line", a: {x: 0, y: 0}, b: {x: 8, y: 0}}]}}, "2026-01-01T00:00:00Z");
  var read = function (change, name) { var d = JSON.parse(JSON.stringify(doc)); Object.assign(d, change);
    return PSPatternFile.read(JSON.stringify(d), name || "a.fwpattern"); };`);
assert.deepEqual(p.value(`[doc.format, doc.name, PSPatternFile.EXTENSION]`), ["formwork-pattern-studio", "Brick", ".fwpattern"]);
assert.equal(p.value(`read({}).info.name`), "Brick");
// The source tool's files open, under its extension and format; nothing writes them.
assert.equal(p.value(`read({format: ${JSON.stringify(formatId)}, name: ""}, "Old${extension}").info.name`), "Old");
assert.equal(p.value(`PSPatternFile.isPatternFileName("Old${extension.toUpperCase()}")`), true);
assert.equal(p.value(`PSPatternFile.isPatternFileName("Old.pat")`), false);
assert.match(p.value(`read({format: "other"}).error`), /isn't a Pattern Studio file/);
assert.match(p.value(`read({version: 2}).error`), /newer Pattern Studio/);
assert.match(p.value(`read({target: "x"}).error`), /damaged/);
''')

    def test_dims(self):
        self.run_node(r'''
const p = page();
assert.deepEqual(p.value(`computeGapDims({minX: 2, minY: 2, maxX: 4, maxY: 4}, [{minX: 7, minY: 2, maxX: 9, maxY: 4}], {width: 12, height: 12})
  .map(function (d) { return [d.axis, d.gap]; })`), [["x", 2], ["x", 3], ["y", 2], ["y", 8]]);
assert.equal(p.value(`(function () { var layer = document.createElement("g"); PR.drawDimension(layer, {x: 0, y: 0}, {x: 5, y: 0}, {label: "5 in"});
  return layer.childNodes[0].childNodes.length; })()`), 6);
''')


# What init_data answers, and a pattern validate accepts.
HOSTED = r'''
const answers = {init_data: {source: null, unit: "in", guide_anchor_found: true},
  validate: {valid: true, errors: [], warnings: [], notices: []}, execute: {accepted: true}, close_window: {closed: true}};
const revit = extra => (method, args) => {
  const answer = Object.assign({}, answers, extra)[method];
  if (answer instanceof Error) throw answer;
  return answer === undefined ? {} : answer;
};
const drawn = async extra => {
  const p = page(revit(extra));
  await p.settle();
  p.run(`S.shapes = [{id: "a", type: "line", a: {x: 0, y: 0}, b: {x: 12, y: 12}}]; commitHistory(); render();
         document.getElementById("pattern-name").value = "Diagonal";`);
  return p;
};
'''


class HostContractTests(PageCase):
    def test_creating_is_accepted_then_the_window_closes(self):
        self.run_node(HOSTED + r'''
const p = await drawn();
p.run(`createPattern()`);
await p.settle();
assert.deepEqual(p.posted.map(m => m[0]), ["init_data", "validate", "execute", "close_window"]);
assert.equal(p.posted[2][1].payload.name, "Diagonal");
// Revit writes after the window has gone: the page stays busy and reports no result.
assert.equal(p.run(`S.busy`), true);
assert.equal(p.$("create-pattern").getAttribute("aria-disabled"), "true");
assert.match(p.$("live-message").textContent, /Closing this window/);
p.run(`createPattern()`);
await p.settle();
assert.equal(p.posted.length, 4, "nothing is sent twice");
''')

    def test_a_pattern_python_refuses_leaves_the_window_open(self):
        self.run_node(HOSTED + r'''
for (const answer of [new Error("A pattern has already been submitted."), {accepted: false}]) {
  const p = await drawn({execute: answer});
  p.run(`createPattern()`);
  await p.settle();
  assert.ok(!p.posted.some(m => m[0] === "close_window"));
  assert.equal(p.run(`S.busy`), false);
  assert.equal(p.run(`S.sessionState`), "failed");
  assert.match(p.$("live-message").textContent, /couldn't create the pattern.*Nothing was created/);
}
''')

    def test_the_page_takes_a_close_request_and_asks_before_losing_a_drawing(self):
        self.run_node(HOSTED + r'''
const p = await drawn();
p.window.confirmAnswer = false;
assert.equal(p.run(HOST.CLOSE_REQUEST_SCRIPT), true, "an unclaimed request closes the window");
await p.settle();
assert.equal(p.window.confirms.length, 1);
assert.ok(!p.posted.some(m => m[0] === "close_window"));
p.window.confirmAnswer = true;
p.run(HOST.CLOSE_REQUEST_SCRIPT);
await p.settle();
assert.equal(p.posted[p.posted.length - 1][0], "close_window");
''')

    def test_escape_backs_out_of_the_drawing_and_never_closes(self):
        self.run_node(HOSTED + r'''
const p = await drawn();
p.run(`S.selectedIds = ["a"]; setTool("line")`);
for (let i = 0; i < 5; i++) assert.equal(p.run(HOST.ESCAPE_SCRIPT), true);
await p.settle();
assert.equal(p.run(`S.tool`), "select");
assert.equal(p.window.confirms.length, 0);
assert.ok(!p.posted.some(m => m[0] === "close_window"));
''')

    def test_escape_goes_to_the_kit_first(self):
        self.run_node(HOSTED + r'''
const p = await drawn();
p.run(`setTool("line")`);
const taken = [];
let menu = true;
p.window.bimxbertui = {closeMenus: () => { taken.push("menus"); const was = menu; menu = false; return was; }};
p.run(`PR.search = {isActive: () => true, escape: () => { PR.search.isActive = () => false; return true; }};
       var open = true; PR.ribbonCards = {close: function () { var was = open; open = false; return was; }};`);
for (let i = 0; i < 3; i++) p.run(HOST.ESCAPE_SCRIPT);
assert.equal(p.run(`S.tool`), "line", "the menu, the search and the card each took one");
p.run(HOST.ESCAPE_SCRIPT);
assert.equal(p.run(`S.tool`), "select");
''')

    def test_a_pick_that_was_canceled_changes_nothing(self):
        self.run_node(HOSTED + r'''
const p = await drawn({pick_source: {canceled: true, message: "Nothing usable."}});
p.run(`PR.pickFromRevit("planes")`);
await p.settle();
assert.deepEqual(p.posted[p.posted.length - 1], ["pick_source", {step: "planes"}]);
assert.equal(p.run(`PR.pendingSource`), null);
assert.equal(p.$("live-message").textContent, "Nothing usable.");
''')

    def test_the_kit_names_and_unavailable_buttons(self):
        self.run_node(HOSTED + r'''
const p = await drawn();
assert.equal(p.$("create-pattern").getAttribute("data-card-title"), "Create pattern");
// An unavailable button stays focusable so its card can say why, even if the markup disabled it.
for (const id of ["underlay-fit-btn", "underlay-clear-btn"]) {
  p.$(id).setAttribute("disabled", "");
  p.run(`syncInputs()`);
  assert.equal(p.$(id).getAttribute("aria-disabled"), "true");
  assert.equal(p.$(id).getAttribute("disabled"), null);
  assert.equal(p.$(id).disabled, false);
}
p.run(`setBusy(true)`);
assert.equal(p.$("close-tool").getAttribute("aria-disabled"), "true");
assert.ok(Object.keys(p.stored).every(key => key.startsWith("bimxbert.patternStudio.")));
''')


class DialogCallerTests(PageCase):
    def test_closing_asks_once_in_the_pages_own_dialog(self):
        self.run_node(HOSTED + r'''
const p = await drawn();
p.window.hold = true;
assert.equal(p.run(HOST.CLOSE_REQUEST_SCRIPT), true);
assert.equal(p.run(HOST.CLOSE_REQUEST_SCRIPT), true, "a second try is claimed too");
await p.settle();
assert.deepEqual(p.value(`window.confirms`), [{title: "Close without creating the pattern?", body: "The drawing (1 shape) will be lost.",
  confirm: "Close without creating", cancel: "Keep editing"}]);
assert.ok(!p.posted.some(m => m[0] === "close_window"), "nothing closes until it is answered");
p.window.answer(false); await p.settle();
assert.ok(!p.posted.some(m => m[0] === "close_window"));
p.window.hold = false;
p.run(`PR.requestClose()`); await p.settle();
assert.equal(p.posted[p.posted.length - 1][0], "close_window");
''')

    def test_replacing_a_drawing_asks_first_and_an_empty_one_does_not(self):
        self.run_node(HOSTED + r'''
const p = await drawn();
p.window.confirmAnswer = false;
p.run(`var seeded = 0; var after = 0;`);
assert.equal(await p.run(`PR.reseed(function () { seeded += 1; }, function () { after += 1; })`), false);
assert.deepEqual([p.run(`seeded`), p.run(`after`), p.run(`S.shapes.length`)], [0, 0, 1]);
assert.deepEqual(p.value(`window.confirms[0]`), {title: "Replace the current drawing?", body: "This clears 1 shape.",
  confirm: "Replace drawing", cancel: "Keep drawing"});
// Start over and Draw it both go this way, and keeping the drawing changes nothing.
p.$("start-over").click(); p.run(`PR.startPath("draw")`); await p.settle();
assert.deepEqual([p.window.confirms.length, p.run(`S.shapes.length`), p.run(`S.tool`)], [3, 1, "select"]);
p.window.confirmAnswer = true;
p.run(`PR.startPath("draw")`); await p.settle();
assert.deepEqual([p.run(`S.shapes.length`), p.run(`S.tool`)], [0, "line"]);
// Nothing to lose: seeded at once, with no question.
const asked = p.window.confirms.length;
p.run(`PR.reseed(function () { seeded += 1; }, function () { after += 1; })`);
assert.deepEqual([p.run(`seeded`), p.run(`after`), p.window.confirms.length], [1, 1, asked]);
''')

    def test_a_revit_selection_that_is_declined_stays_on_its_card(self):
        self.run_node(HOSTED + r'''
const p = await drawn();
p.run(`PR.receiveSource(PR.simulatedSource())`);
p.window.confirmAnswer = false;
assert.equal(await p.run(`PR.acceptImport()`), false);
assert.deepEqual([p.run(`S.shapes.length`), p.run(`!!PR.pendingSource`), p.run(`PR.opened`), p.$("pattern-name").value],
  [1, true, null, "Diagonal"]);
p.window.confirmAnswer = true;
assert.equal(await p.run(`PR.acceptImport()`), true);
assert.deepEqual([p.run(`S.shapes.length`), p.run(`PR.pendingSource`), p.run(`PR.opened.name`), p.$("pattern-name").value],
  [7, null, "Brick and roundel", "Brick and roundel"]);
assert.equal(p.$("create-pattern").textContent, "Update pattern");
''')

    def test_a_saved_file_opened_over_a_drawing_waits_for_the_answer(self):
        self.run_node(HOSTED + r'''
const p = await drawn();
p.run(`var file = JSON.stringify(PSPatternFile.build({name: "Brick", target: "model", unit: "in", studio_drawing: {version: 1,
  unit: "in", cell: {width: 8, height: 4}, shapes: [{id: "b", type: "line", a: {x: 0, y: 0}, b: {x: 8, y: 0}}]}}, null));`);
p.window.confirmAnswer = false;
assert.equal(await p.run(`PR.openPatternFileText(file, "Brick.fwpattern")`), false);
assert.deepEqual([p.run(`S.cell.width`), p.$("pattern-name").value], [12, "Diagonal"]);
p.window.confirmAnswer = true;
assert.equal(await p.run(`PR.openPatternFileText(file, "Brick.fwpattern")`), true);
assert.deepEqual([p.run(`S.cell.width`), p.$("pattern-name").value], [8, "Brick"]);
''')

    def test_a_refused_run_brings_the_drawing_back_without_asking(self):
        self.run_node(HOSTED + r'''
const saved = (await drawn()).value(`PSPatternFile.build(payload(), null)`);
const p = page(revit({init_data: {unit: "in", source: null, guide_anchor_found: true,
  restore: {document: saved, message: "Revit refused it: owned by Bob"}}}));
await p.settle();
assert.equal(p.window.confirms.length, 0);
assert.deepEqual([p.run(`S.shapes.length`), p.$("pattern-name").value], [1, "Diagonal"]);
assert.equal(p.$("live-message").textContent, "Your drawing is back. Revit refused it: owned by Bob");
assert.equal(p.dialogs.length, 0, "the start cards are not left open over it");
''')

    def test_stipple_that_replaces_the_drawing_asks_with_its_dialog_still_open(self):
        self.run_node(HOSTED + r'''
const p = await drawn();
p.run(`PR.genUnit = "in"; S.activeGen = "stipple"; document.getElementById("gen-modal").classList.add("is-open");`);
const fill = {"gen-stipple-count": "20", "gen-stipple-len": "0.5", "gen-stipple-orient": "random", "gen-detail-scope": "cell"};
for (const id in fill) p.$(id).value = fill[id];
p.$("gen-stipple-wrap").checked = false;
p.$("gen-stipple-replace").checked = true;
p.window.confirmAnswer = false;
p.run(`applyActiveGenerator()`); await p.settle();
assert.deepEqual(p.value(`window.confirms[0]`), {title: "Replace the drawing with stipple?", body: "This clears 1 shape.",
  confirm: "Replace drawing", cancel: "Keep drawing"});
assert.deepEqual([p.run(`S.shapes.length`), p.$("gen-modal").classList.contains("is-open")], [1, true]);
p.window.confirmAnswer = true;
p.run(`applyActiveGenerator()`); await p.settle();
assert.deepEqual([p.run(`S.shapes.length`), p.$("gen-modal").classList.contains("is-open")], [20, false]);
''')

    def test_converting_keeps_the_dialog_until_the_answer_is_yes(self):
        self.run_node(HOSTED + r'''
const p = await drawn();
p.run(`var grid = function (angle) { return {angle: angle, origin: {u: 0, v: 0}, shift: 0.01, offset: 0.05, dashes: [0.002, -0.031]}; };
  PR.patternDialog.selected = {key: "k", info: {name: "Sand", target: "drafting", unit: "in", studio: null, errors: [],
    rebuilt: {error: "x"}, gridsFeet: [grid(0.3), grid(1.9)]}};
  PR.patternDialog.converting = true;
  document.getElementById("pattern-model-name").value = "Sand (Model)";
  document.getElementById("pattern-model-scale").value = "48";`);
p.window.confirmAnswer = false;
assert.equal(await p.run(`PR.convertSelectedToModel()`), false);
assert.match(p.window.confirms[0].title, /Convert “Sand”/);
assert.deepEqual([p.window.confirms[0].confirm, p.window.confirms[0].cancel], ["Convert to Model", "Keep editing"]);
assert.ok(!p.posted.some(m => m[0] === "validate"));
p.window.confirmAnswer = true;
assert.equal(await p.run(`PR.convertSelectedToModel()`), true);
assert.ok(p.posted.some(m => m[0] === "validate"));
''')


class StartScreenTests(PageCase):
    def test_the_cards_take_focus_only_when_they_are_what_opens(self):
        self.run_node(HOSTED + r'''
const demo = page();
await demo.settle();
assert.deepEqual(demo.value(`window.opened`), [], "a page that opens on a drawing moves no focus");
const p = page(revit({}));
await p.settle();
assert.deepEqual(p.value(`window.opened`), ["start-state"]);
assert.equal(p.$("start-state").getAttribute("aria-labelledby"), "start-title");
''')


    def test_a_setting_found_over_the_cards_closes_them(self):
        self.run_node(HOSTED + r'''
const p = page(revit({}));
await p.settle();
assert.equal(p.$("start-state").hidden, false);
p.run(`PR.revealSetting(PR.SETTINGS.filter(function (s) { return s.label === "Width"; })[0])`);
assert.equal(p.$("start-state").hidden, true, "the setting is behind the cards, out of focus's reach");
assert.equal(p.dialogs.length, 0);
''')

    def test_a_command_found_over_the_cards_closes_them_too(self):
        self.run_node(HOSTED + r'''
const p = page(revit({}));
await p.settle();
p.run(`var find = function (id) { return PR.searchEntries().filter(function (e) { return e.id === id; })[0]; };`);
p.run(`find("pattern-types").run()`);
assert.equal(p.$("start-state").hidden, false, "this one is on the cards");
assert.equal(p.value(`PR.startMode`), "types");
p.run(`find("Endpoint snap").run()`);
assert.equal(p.$("start-state").hidden, true);
assert.equal(p.dialogs.length, 0);
''')

    def test_a_revit_selection_in_review_is_answered_before_anything_behind_it(self):
        self.run_node(HOSTED + r'''
const p = page(revit({}));
await p.settle();
p.run(`PR.pendingSource = {shapes: []}; PR.syncStartState(); var ran = 0;`);
assert.equal(p.value(`PR.leaveStart()`), false);
assert.equal(p.$("start-state").hidden, false);
assert.match(p.$("live-message").textContent, /Revit selection first/);
''')

    def test_the_first_screen_has_a_way_out(self):
        self.run_node(HOSTED + r'''
const p = page(revit({}));
await p.settle();
assert.equal(p.$("start-close").textContent, "Close Pattern Studio");
p.$("start-close").click();
await p.settle();
assert.ok(p.posted.some(([name]) => name === "close_window"));

const over = page();                                            // opens on a drawing
await over.settle();
over.run(`PR.showStart()`);
assert.equal(over.$("start-close").textContent, "Back to the drawing");
over.$("start-close").click();
assert.equal(over.$("start-state").hidden, true);
assert.deepEqual(over.window.confirms, []);
''')
        css = (TEMPLATE_DIR / "pattern_studio/tool.css.tmpl").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"([^{}]*)\{ display: none; \}", css[css.index(".pr-start__close {"):])[0].strip(),
                         '.pr-start[data-mode="review"][data-over-drawing="true"] .pr-start__close')


class CheckRowTests(PageCase):
    def test_a_problem_is_a_button_beside_its_fix(self):
        self.run_node(HOSTED + r'''
const p = await drawn();
p.run(`PR.hasWrappableOverhang = function () { return true; }; var wrapped = 0; PR.wrapAcrossCellEdges = function () { wrapped += 1; };
  S.shapes = [{id: "over", type: "line", a: {x: 6, y: 6}, b: {x: 18, y: 6}}]; commitHistory(); render();`);
const rows = p.$("issue-list").childNodes;
assert.ok(rows.length >= 1);
const row = rows.find(li => li.childNodes.some(n => n.textContent === "Wrap across cell edges"));
assert.deepEqual([row.getAttribute("role"), row.getAttribute("tabindex")], [null, null], "the list item stays a list item");
const [go, fix] = row.childNodes;
assert.deepEqual([go.tagName, go.type, go.className], ["button", "button", "pr-issue-go"]);
assert.match(go.textContent, /edge/);
assert.deepEqual([fix.className, go.childNodes.length], ["btn btn--secondary ws-btn pr-issue-fix", 0]);
fix.click();
assert.equal(p.run(`wrapped`), 1);
p.run(`S.selectedIds = []`);
go.click();
assert.deepEqual(p.value(`S.selectedIds`), ["over"]);
''')

    def test_nothing_drawn_is_not_an_error(self):
        self.run_node(HOSTED + r'''
const p = page(revit({}));
await p.settle();
assert.equal(p.$("seam-status").dataset.state, "idle");
assert.equal(p.$("seam-title").textContent, "Nothing drawn yet");
''')


class WordTests(PageCase):
    def test_one_word_for_what_is_drawn_and_plain_reasons(self):
        self.run_node(HOSTED + r'''
const p = await drawn();
p.run(`S.selectedIds = ["a"]; PR.syncCommandEnablement(); render();`);
const said = () => p.$("pr-status").childNodes.map(n => n.textContent).join(" | ");
assert.match(said(), /1\sshape\s/);
assert.equal(p.$("modify-label").textContent, "Modify · 1 line");
const prompt = p.$("pr-status").childNodes[1];
assert.equal(prompt.getAttribute("role"), "status", "only what is asked for next is announced");
p.run(`setTool("line")`);
assert.equal(p.$("pr-status").childNodes[1], prompt, "the live region stays in the page");
assert.equal(prompt.textContent, "Click the start point.");
p.run(`S.shapes = []; commitHistory(); render();`);
const replay = p.$("btn-trace");
assert.equal(replay.getAttribute("title"), null, "a card and no native tooltip as well");
assert.match(replay.getAttribute("data-card-unavailable"), /^(Draw something first\.|Replay isn't available here\.)$/);
p.run(`setTool("calibrate")`);
assert.equal(p.$("pr-status").childNodes[0].textContent, "Set scale");
''')

    def test_the_scales_are_written_out(self):
        self.run_node(HOSTED + r'''
const p = await drawn();
assert.deepEqual(p.value(`PR.SCALES.map(function (s) { return s.label; })`), ['1/4" = 1\'-0"', '1/2" = 1\'-0"', '1" = 1\'-0"']);
''')


if __name__ == "__main__":
    unittest.main()
