"""Copy Filters' page: the generated HTML and scripts over a stand-in document, talking to the web
kit's own bridge. What the page is answered with is what the tool's real Python says on the stand-in
Revit, so a change on either side of the contract shows here. The look is reviewed in a browser."""

from __future__ import annotations

import functools
from html.parser import HTMLParser
import json
import re
import shutil
import subprocess
import unittest

from formwork_engine.adapters import web_host
from formwork_engine.adapters.copy_filters import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from tests.support.copy_filters import PreviewHost
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "template-tree.js", "tool.js")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- what Python says
def _host():
    host = PreviewHost(profile("bimxbert"))

    def call(method, **kwargs):
        sent = host.message(json.dumps({"id": "1", "method": method, "kwargs": kwargs}))
        assert sent[-1]["ok"], sent[-1]
        return sent[-1]["result"]

    return host, call


def _drain(host):
    events = []
    while host.window.queue:
        events += host.step()
    return events


def _run(names, sources, before=None, stop=False):
    """One real run: {"plan", "events", "after"} for "all" of the named templates."""
    host, call = _host()
    try:
        if before:
            before(host.window.doc)
        data = call("init_data")
        ids = {t["name"]: t["id"] for group in data["groups"] for t in group["templates"]}
        asked = dict(sources, selection={str(ids[name]): {"scope": "all"} for name in names})
        call("get_filters", source_id=sources["source_id"])      # as the page does: a run needs what it showed
        plan = call("plan", **asked)
        started = call("execute", fingerprint=plan["fingerprint"], **asked)
        events = []
        if stop:
            events += host.step()
            call("cancel")
        events += _drain(host)
        return {"plan": plan, "started": started, "events": events, "after": call("init_data")}
    finally:
        host.close()


@functools.lru_cache(maxsize=None)
def fixtures():
    host, call = _host()
    try:
        init = call("init_data")
        ids = {t["name"]: t["id"] for group in init["groups"] for t in group["templates"]}
        views = {v["name"]: v["id"] for group in init["groups"] for t in group["templates"] for v in t["views"]}
        source = ids["Construction Plan"]
        filters = call("get_filters", source_id=source)
        item = {entry["name"]: entry["id"] for entry in filters["items"]}
        sources = {"source_id": source, "item_ids": [item["Demolished elements"], item["Furniture"]]}
        empty = call("plan", source_id=None, item_ids=[], selection={})
        two = call("plan", **dict(sources, selection={str(ids["Finish Plan"]): {"scope": "all"},
                                                        str(ids["Lighting Plan"]): {"scope": "all"}}))
        one = call("plan", **dict(sources, selection={str(ids["Finish Plan"]): {"scope": "all"}}))
        copy = call("plan", **dict(sources, selection={str(ids["Furniture Plan"]): {
            "scope": "some", "view_ids": [views["Level 2 - Furniture"]], "new_name": None, "view_type": False}}))
    finally:
        host.close()

    def refuse(doc):
        doc.refuses[("Demolition Plan", "Furniture")] = "Revit says no."

    return {
        "init": init, "ids": ids, "views": views, "filters": filters, "items": item, "source": source,
        "plans": {"empty": empty, "one": one, "two": two, "copy": copy},
        "done": _run(["Finish Plan", "Lighting Plan"], sources),
        "partial": _run(["Demolition Plan", "Finish Plan"], sources, before=refuse),
        "stopped": _run(["Building Section", "Finish Plan", "Lighting Plan"], sources, stop=True),
    }


# ---------------------------------------------------------------- the stand-in document
class Tree(HTMLParser):
    """tool.html as nested [tag, attributes, children] lists, for the page to be built from."""

    VOID = {"area", "br", "img", "input", "link", "meta", "source", "path", "circle", "polyline", "rect", "line"}

    def __init__(self):
        super().__init__()
        self.root = ["#root", {}, []]
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = [tag, {key: value or "" for key, value in attrs}, []]
        self.stack[-1][2].append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1][2].append([tag, {key: value or "" for key, value in attrs}, []])

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        while len(self.stack) > 1:
            if self.stack.pop()[0] == tag:
                return

    def handle_data(self, data):
        if data.strip():
            self.stack[-1][2].append(data)


def body_of(page):
    parser = Tree()
    parser.feed(page)
    html = next(node for node in parser.root[2] if node[0] == "html")
    return next(node for node in html[2] if isinstance(node, list) and node[0] == "body")


DOM = r'''
// What the page needs beyond the kit's stand-in: form controls, a few DOM moves and a window that
// takes events.
const own = (name, get, set) => Object.defineProperty(El.prototype, name, {configurable: true, get, set});
const flag = name => own(name, function () { return this.hasAttribute(name); },
  function (on) { on ? this.setAttribute(name, "") : this.removeAttribute(name); });
const text = name => own(name, function () { return this.getAttribute(name) || ""; }, function (v) { this.setAttribute(name, v); });
flag("disabled"); flag("inert"); ["type", "name", "title", "placeholder"].forEach(text);
own("checked", function () { return !!this.isOn; }, function (on) {
  this.isOn = !!on;
  if (on && this.type === "radio") document.querySelectorAll("input[type=radio]").forEach(other => {
    if (other !== this && other.name === this.name) other.isOn = false;
  });
});
own("tabIndex", function () {
  return this.hasAttribute("tabindex") ? Number(this.getAttribute("tabindex")) : /^(a|button|input|select|textarea)$/.test(this.tagName) ? 0 : -1;
}, function (v) { this.setAttribute("tabindex", v); });
own("textContent", function () { return this.text + this.children.map(c => c.textContent).join(""); }, function (v) {
  this.children.forEach(c => { c.parentNode = null; }); this.children = []; this.text = String(v);
});
own("dataset", function () {
  const el = this, attr = key => "data-" + key.replace(/[A-Z]/g, c => "-" + c.toLowerCase());
  return new Proxy({}, {get: (_, key) => el.hasAttribute(attr(key)) ? el.getAttribute(attr(key)) : undefined,
    set: (_, key, v) => (el.setAttribute(attr(key), v), true), deleteProperty: (_, key) => (el.removeAttribute(attr(key)), true)});
});
own("style", function () {
  return this.styles || (this.styles = {setProperty(k, v) { this[k] = v; }, removeProperty(k) { delete this[k]; }});
}, function () {});
Object.assign(El.prototype, {
  insertBefore(c, ref) {
    if (c.parentNode) c.parentNode.removeChild(c);
    c.parentNode = this; this.children.splice(ref ? this.children.indexOf(ref) : this.children.length, 0, c); return c;
  },
  replaceChild(c, old) { this.insertBefore(c, old); this.removeChild(old); return old; },
  remove() { if (this.parentNode) this.parentNode.removeChild(this); },
  toggleAttribute(k, on) { on ? this.setAttribute(k, "") : this.removeAttribute(k); },
  click() { if (!this.disabled) dispatch(this, "click"); },
});
Object.defineProperty(El.prototype, "parentElement", {get() { return this.parentNode; }});
document.createTextNode = value => { const node = new El("#text"); node.text = String(value); return node; };
document.createElementNS = (space, tag) => new El(tag);
window.dispatchEvent = event => {
  window.on.filter(l => l.name === event.type).slice().forEach(l => { if (!event.stopped) l.fn(event); });
  return !event.defaultPrevented;
};

function build(spec) {
  if (typeof spec === "string") return document.createTextNode(spec);
  const [tag, attrs, children] = spec, el = new El(tag);
  Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
  if ("hidden" in attrs) el.hidden = true;
  children.forEach(child => el.appendChild(build(child)));
  return el;
}
Object.entries(BODY[1]).forEach(([k, v]) => document.body.setAttribute(k, v));
BODY[2].forEach(child => document.body.appendChild(build(child)));

// The host: what the page posts waits here until the test answers it.
const posted = [];
let receive = null;
window.chrome = {webview: {addEventListener: (name, fn) => { receive = fn; },
  postMessage: message => posted.push(Object.assign(JSON.parse(message), {answered: false}))}};
'''

HELPERS = r'''
const $ = id => document.getElementById(id);
const flush = async () => { for (let i = 0; i < 3; i++) await new Promise(resolve => setImmediate(resolve)); };
const sent = method => posted.filter(m => m.method === method);
const last = method => { const all = sent(method); assert.ok(all.length, "no " + method); return all[all.length - 1]; };
async function answer(message, result, error) {
  message.answered = true;
  receive({data: error ? {id: message.id, ok: false, error} : {id: message.id, ok: true, result}});
  await flush();
}
const reply = (method, result) => {
  const waiting = sent(method).find(m => !m.answered);
  assert.ok(waiting, "nothing waits on " + method);
  return answer(waiting, result);
};
async function emit(event, data) { receive({data: {event, data}}); await flush(); }
async function wait(ms) { tick(ms); await flush(); }

// A person's activation of a control, as a browser carries it out.
function tap(el) {
  assert.ok(el, "nothing to tap");
  if (el.tagName === "label") el = el.querySelector("input");
  if (el.disabled) return;
  keyboard = false;
  dispatch(el, "pointerdown");
  moveFocus(el);
  activate(el);
}
function activate(el) {
  const box = el.tagName === "input" && el.type === "checkbox", radio = el.tagName === "input" && el.type === "radio";
  if (!box && !radio) return dispatch(el, "click");
  const was = el.checked, changes = box || !was;
  el.checked = box ? !was : true;
  const event = dispatch(el, "click");
  if (event.defaultPrevented) { el.checked = was; return event; }
  if (changes) { dispatch(el, "input"); dispatch(el, "change"); }
  return event;
}
function key(name, more) {
  const el = document.activeElement;
  keyboard = true;
  const event = dispatch(el, "keydown", Object.assign({key: name, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false}, more));
  const pressable = el.tagName === "button" && (name === "Enter" || name === " ");
  const checkable = el.tagName === "input" && name === " " && (el.type === "checkbox" || el.type === "radio");
  if (!event.defaultPrevented && (pressable || checkable)) activate(el);
  return event;
}
function type(input, value) { moveFocus(input); input.value = value; dispatch(input, "input"); }

// The page's parts.
const block = id => $("tree").querySelector('[data-cf-template="' + id + '"]');
const stop = (id, name) => block(id).querySelector('[data-cf-key="' + name + '"]');
const source = id => $("source-list").querySelector('[data-id="' + id + '"]');
const filterBox = id => $("filter-list").querySelector('[data-id="' + id + '"]');
const card = id => $("preview-body").querySelector('[data-template-id="' + id + '"]');
const verdict = id => { const found = card(id) && card(id).querySelector(".cf-card__verdict"); return found ? found.textContent : ""; };
const asked = () => last("plan").kwargs;
const chosen = () => asked().selection;
const run = () => $("btn-run");
const locked = el => el.disabled || el.getAttribute("aria-disabled") === "true";
const status = () => $("status").textContent;
const spoken = [];
const announce = window.bimxbertui.announce;
window.bimxbertui.announce = words => { spoken.push(words); announce(words); };

const F = FIXTURES, ID = F.ids, ITEM = F.items;
async function open() {
  await flush();
  await reply("init_data", F.init);
  await wait(0);
  await reply("plan", F.plans.empty);
}
// Steps 1 and 2: the Construction Plan template and two of its filters.
async function pick() {
  tap(source(F.source));
  await reply("get_filters", F.filters);
  tap(filterBox(ITEM["Demolished elements"]));
  tap(filterBox(ITEM["Furniture"]));
  await wait(150);
  await reply("plan", F.plans.empty);
}
// Everything through step 3, answered with the plan for two templates, so Copy is live.
async function ready(plan, names) {
  await open();
  await pick();
  for (const name of names || ["Finish Plan", "Lighting Plan"]) tap(stop(ID[name], "check"));
  await wait(150);
  await reply("plan", plan || F.plans.two);
}
'''


class NodeCase(unittest.TestCase):
    def run_page(self, body, name="bimxbert"):
        files = rendered(name)
        kit = assets(name)
        code = "\n".join((
            STAND_IN,
            "const BODY = " + json.dumps(body_of(files["tool.html"])) + ";",
            "const FIXTURES = " + json.dumps(fixtures()) + ";",
            DOM,
            kit["bridge.js"], kit["tool-ui.js"], files["template-tree.js"], files["tool.js"],
            HELPERS,
            "(async () => {", body, "})().catch(error => { console.error(error); process.exit(1); });",
        ))
        result = subprocess.run(["node", "-"], input=code, capture_output=True, text=True, encoding="utf-8", timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr[-3000:])


class RenderTests(unittest.TestCase):
    def test_the_page_is_neutral_licensed_and_offline_for_both_profiles(self):
        for name in PROFILES:
            files = rendered(name)
            with self.subTest(profile=name):
                diags = Diagnostics()
                check_outputs([text_file("page/" + file, content, "copy-filters") for file, content in files.items()], diags)
                self.assertFalse(diags.has_errors, diags.items)
            for file, content in files.items():
                with self.subTest(profile=name, file=file):
                    self.assertIn("SPDX-License-Identifier: GPL-3.0-only", content[:400])
                    self.assertNotRegex(content, r"(?i)rgdt|rockwell|\brg-|erik\s*frits")
                    self.assertNotRegex(content, r"\{\{|—")             # filled in, and no em dashes
            self.assertNotRegex(files["tool.js"] + files["template-tree.js"], r"\b(confirm|alert)\(|innerHTML")
            self.assertNotRegex(files["tool.html"], r"<style|<script>| style=| on\w+=")

    def test_the_page_uses_the_kits_parts(self):
        page = rendered()["tool.html"]
        for part in ('class="ws-header"', 'class="ws-wordmark"', 'data-usage="one-time"', "ws-divider",
                     "ws-actions", 'class="ws-search', "/bridge.js", "/tool-ui.js"):
            self.assertIn(part, page)

    def test_what_is_locked_is_not_faded(self):
        css = rendered()["tool.css"]
        self.assertRegex(css, r"\.cf \.ws-tool:disabled \{[^}]*opacity: 1;")

    def test_text_is_never_under_12px(self):
        css = rendered()["tool.css"]
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(")          # colors come from the tokens
        for size in re.findall(r"font(?:-size)?:[^;{}]*?\b(\d+(?:\.\d+)?)px", css):
            self.assertGreaterEqual(float(size), 12, size)

    @unittest.skipUnless(shutil.which("node"), "Node required")
    def test_every_script_parses_for_both_profiles(self):
        for name in PROFILES:
            for file in ("template-tree.js", "tool.js"):
                with self.subTest(profile=name, file=file):
                    result = subprocess.run(["node", "--check", "-"], input=rendered(name)[file], capture_output=True,
                                            text=True, encoding="utf-8")
                    self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(shutil.which("node"), "Node required")
class SelectionTests(NodeCase):
    def test_the_selection_says_all_only_some_the_name_and_the_view_type(self):
        self.run_page(r'''
await open(); await pick();
const id = ID["Furniture Plan"], two = F.views["Level 2 - Furniture"], three = F.views["Level 3 - Furniture"];
const next = async () => { await wait(150); return chosen(); };
tap(stop(id, "check"));
assert.deepEqual(await next(), {[id]: {scope: "all"}});
tap(stop(id, "scope-some"));
assert.deepEqual(await next(), {[id]: {scope: "some", view_ids: [], new_name: null, view_type: false}});
tap(stop(id, "v-" + three)); tap(stop(id, "v-" + two));                      // the template's own order, not the click's
assert.deepEqual(await next(), {[id]: {scope: "some", view_ids: [two, three], new_name: null, view_type: false}});
type(stop(id, "name"), "Furniture - demo");
tap(stop(id, "viewtype"));
assert.deepEqual(await next(), {[id]: {scope: "some", view_ids: [two, three], new_name: "Furniture - demo", view_type: true}});
tap(stop(id, "check"));                                                      // unticked, everything starts over
tap(stop(id, "check"));
assert.deepEqual(await next(), {[id]: {scope: "all"}});
tap(stop(id, "check"));
assert.deepEqual(await next(), {});
''')

    def test_ticking_every_view_flips_back_to_all_and_says_so_once(self):
        self.run_page(r'''
await open(); await pick();
const id = ID["Furniture Plan"];
tap(stop(id, "check")); tap(stop(id, "scope-some"));
const views = F.init.groups[0].templates.find(t => t.id === id).views;
spoken.length = 0;
views.forEach(v => tap(stop(id, "v-" + v.id)));
await wait(150);
assert.deepEqual(chosen(), {[id]: {scope: "all"}});
assert.ok(block(id).textContent.includes("That's all " + views.length + " views, so the template itself will change."));
assert.equal(spoken.filter(words => words.startsWith("That's all")).length, 1);
const at = document.activeElement;
assert.equal(at, stop(id, "scope-all"), "focus is on " + at.tagName + " " + at.getAttribute("data-cf-key"));
''')

    def test_the_name_field_takes_the_plans_default_and_keeps_what_was_typed(self):
        self.run_page(r'''
await open(); await pick();
const id = ID["Furniture Plan"];
tap(stop(id, "check")); tap(stop(id, "scope-some")); tap(stop(id, "v-" + F.views["Level 2 - Furniture"]));
await wait(150); await reply("plan", F.plans.copy);
const name = F.plans.copy.names[id].value;
assert.equal(stop(id, "name").value, name);
type(stop(id, "name"), "Mine");
await wait(150);
await reply("plan", Object.assign({}, F.plans.copy, {ready: false, status: {lead: "Fix the name for the copy.", rest: ""}, names: {[id]: {value: name, error: "Give the copy a name.", default: false}}}));
assert.equal(stop(id, "name").value, "Mine");
assert.ok(block(id).textContent.includes("Give the copy a name."));
assert.equal(spoken[spoken.length - 1], "Give the copy a name.", "the reason, and not only that there is one");
assert.equal(stop(id, "name").getAttribute("aria-invalid"), "true");
''')

    def test_ticks_that_no_longer_apply_go_when_the_source_changes(self):
        self.run_page(r'''
await open(); await pick();
tap(stop(ID["Demolition Plan"], "check")); tap(stop(ID["Finish Plan"], "check"));
await wait(150);
tap(source(ID["Demolition Plan"]));                       // a ticked template becomes the source
await wait(150);
assert.deepEqual(asked().item_ids, []);                    // the filters went with the old source
assert.deepEqual(Object.keys(chosen()), [String(ID["Finish Plan"])]);
assert.equal(asked().source_id, ID["Demolition Plan"]);
assert.ok(stop(ID["Demolition Plan"], "check").getAttribute("aria-disabled") === "true");
assert.ok(block(ID["Demolition Plan"]).textContent.includes("copying from this one"));
''')

    def test_the_tree_uses_the_noun_python_sends(self):
        self.run_page(r'''
await flush();
await reply("init_data", Object.assign({}, F.init, {noun: {one: "gizmo", many: "gizmos"}}));
await wait(0); await reply("plan", F.plans.empty);
assert.ok(block(ID["Working Plan"]).textContent.includes("doesn't control gizmos; its views keep their own"));
''')

    def test_the_tree_only_says_nothing_matches_when_a_search_found_nothing(self):
        self.run_page(r'''
await flush();
assert.ok(!$("tree").textContent.includes("No templates match."), "the model is still being read");
await open();
type($("tree").querySelector('input[type="search"]'), "nothing has this name");
assert.ok($("tree").textContent.includes("No templates match."));
''')

    def test_a_name_is_the_label_of_its_checkbox(self):
        self.run_page(r'''
await open(); await pick();
const id = ID["Furniture Plan"], view = F.views["Level 2 - Furniture"];
const labels = () => Array.from(block(id).querySelectorAll(".cf-row__name")).map(name => name.getAttribute("for"));
assert.equal(labels()[0], stop(id, "check").id);
tap(stop(id, "chev"));
assert.equal(labels()[1], null, "a view has a checkbox only under Only some, or a mark under All");
tap(stop(id, "check")); tap(stop(id, "scope-some"));
assert.ok(labels().includes(stop(id, "v-" + view).id));
assert.equal(new Set(labels()).size, labels().length);
''')

    def test_a_template_that_cannot_be_ticked_says_why_and_stays_reachable(self):
        self.run_page(r'''
await open(); await pick();
for (const [name, why] of [["Egress Plan", "being edited by J. Rivera"], ["Working Plan", "doesn't control filters; its views keep their own"]]) {
  const box = stop(ID[name], "check");
  assert.equal(box.getAttribute("aria-disabled"), "true");
  assert.ok(!box.disabled);                                // the keyboard can still land on it
  assert.ok($(box.getAttribute("aria-describedby")).textContent.includes(why), name);
  tap(box);
  assert.equal(box.checked, false);
}
await wait(150);
assert.deepEqual(chosen(), {});
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class PlanTests(NodeCase):
    def test_a_late_plan_never_overwrites_a_newer_one(self):
        self.run_page(r'''
await open(); await pick();
tap(stop(ID["Finish Plan"], "check")); await wait(150);
const older = last("plan");
tap(stop(ID["Lighting Plan"], "check")); await wait(150);
await answer(last("plan"), F.plans.two);
await answer(older, F.plans.one);                          // the reply to the old choices comes last
assert.equal(run().textContent, F.plans.two.primary_label);
assert.equal(status(), F.plans.two.status.lead + " " + F.plans.two.status.rest);
''')

    def test_the_primary_waits_for_the_plan_of_the_current_choices(self):
        self.run_page(r'''
await open();
assert.ok(locked(run())); assert.equal(run().textContent, "Copy"); assert.equal(status(), "Pick a source to start.");
await pick();
tap(stop(ID["Finish Plan"], "check"));
assert.ok(locked(run()), "a change is waiting on its plan");
await wait(150);
const older = last("plan");
tap(stop(ID["Lighting Plan"], "check"));
await answer(older, F.plans.one);                          // answered before the newer request is even sent
assert.ok(locked(run()));
tap(run()); assert.equal(sent("execute").length, 0);
await wait(150); await reply("plan", F.plans.two);
assert.ok(!locked(run()));
tap(run()); await flush();
assert.equal(last("execute").kwargs.fingerprint, F.plans.two.fingerprint);
assert.deepEqual(last("execute").kwargs.selection, asked().selection);
''')

    def test_a_preview_that_fails_says_so_and_stays_locked(self):
        self.run_page(r'''
await open(); await pick();
tap(stop(ID["Finish Plan"], "check")); await wait(150);
await answer(last("plan"), null, "The model is busy.");
assert.equal(status(), "Couldn't build the preview. The model is busy.");
assert.ok(locked(run()));
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class RunTests(NodeCase):
    def test_a_run_locks_the_choices_and_each_result_reaches_its_card(self):
        self.run_page(r'''
const {plan, started, events} = F.done;
await ready(plan);
keyboard = true; moveFocus(run()); key("Enter"); await flush();
assert.ok($("btn-stop") && !locked($("btn-stop")), "Stop shows");
assert.equal(document.activeElement, run(), "focus stays on the button that was pressed");
await reply("execute", started);
assert.ok($("rail").inert);
assert.ok(locked($("btn-start-over")) && locked(run()));
assert.ok(locked(stop(ID["Finish Plan"], "check")) && locked(stop(ID["Demolition Plan"], "check")));
tap(stop(ID["Demolition Plan"], "check")); assert.equal(stop(ID["Demolition Plan"], "check").checked, false);
const before = sent("plan").length;
await wait(500); assert.equal(sent("plan").length, before);
assert.equal($("tool-state").textContent, "Copying…");
assert.equal(verdict(ID["Finish Plan"]), "Copying…"); assert.equal(verdict(ID["Lighting Plan"]), "");
const [first, second, finished] = events;
spoken.length = 0;
await emit(first.event, first.data);
assert.equal(verdict(ID["Finish Plan"]), "Done"); assert.equal(verdict(ID["Lighting Plan"]), "Copying…");
assert.equal(status(), "Copying filters 1 / 2");
await emit(second.event, second.data);
assert.equal(spoken.filter(words => words.startsWith("Copying filters")).length, 2, "each step is said once");
moveFocus($("btn-stop"));
await emit(finished.event, finished.data);
assert.equal($("btn-stop"), null);
assert.equal(document.activeElement, run(), "focus is not dropped with Stop");
assert.equal($("tool-state").textContent, "Done"); assert.equal($("preview-state").textContent, "Done");
assert.equal(run().textContent, "Close (5)"); assert.ok(!locked(run()));
assert.equal(verdict(ID["Lighting Plan"]), "Done");
assert.ok(card(ID["Finish Plan"]).textContent.includes("Changed Finish Plan."));
assert.ok(status().startsWith(finished.data.summary));
await reply("init_data", F.done.after);
await wait(0); await reply("plan", F.plans.empty);
assert.ok(!$("rail").inert);
assert.equal(stop(ID["Finish Plan"], "check").checked, false, "the template ticks are cleared");
assert.ok(filterBox(ITEM["Furniture"]).checked, "the source and filters stay");
assert.equal(status(), finished.data.summary);
assert.equal(spoken.filter(words => words.startsWith(finished.data.summary)).length, 1);
for (let i = 0; i < 6; i++) await wait(1000);
assert.equal(last("close_window").method, "close_window");
''')

    def test_a_click_or_key_keeps_the_window_and_a_change_brings_the_verb_back(self):
        self.run_page(r'''
await ready(F.done.plan);
tap(run()); await flush(); await reply("execute", F.done.started);
for (const e of F.done.events) await emit(e.event, e.data);
await reply("init_data", F.done.after); await wait(0); await reply("plan", F.plans.empty);
moveFocus($("btn-start-over")); key("Shift");
assert.equal(run().textContent, "Done");
for (let i = 0; i < 8; i++) await wait(1000);
assert.equal(sent("close_window").length, 0);
tap(stop(ID["Demolition Plan"], "check"));                 // a change: the primary is the plan's again
assert.ok(locked(run())); assert.equal(run().textContent, F.plans.empty.primary_label);
await wait(150); await reply("plan", F.plans.one);
assert.equal(run().textContent, F.plans.one.primary_label);
key("Shift"); assert.equal(run().textContent, F.plans.one.primary_label, "no later key puts Done back");
assert.equal($("tool-state").textContent, "Ready · 2 templates changed so far");
''')

    def test_partly_done_says_so_names_the_failure_and_stays_open(self):
        self.run_page(r'''
const {plan, started, events, after} = F.partial;
await ready(plan, ["Demolition Plan", "Finish Plan"]);
tap(run()); await flush(); await reply("execute", started);
for (const e of events) await emit(e.event, e.data);
assert.equal($("tool-state").textContent, "Partly done");
assert.equal(verdict(ID["Demolition Plan"]), "Failed"); assert.equal(verdict(ID["Finish Plan"]), "Done");
assert.ok(card(ID["Demolition Plan"]).textContent.includes("Furniture: Revit says no."));
assert.ok(!/Close|Done/.test(run().textContent));
assert.ok($("activity-log").textContent.includes("Failed: Demolition Plan was not changed"));
assert.ok(!$("activity-dot").hidden); assert.equal($("btn-activity").getAttribute("aria-label"), "Activity, new lines");
await reply("init_data", after); await wait(0); await reply("plan", F.plans.empty);
for (let i = 0; i < 8; i++) await wait(1000);
assert.equal(sent("close_window").length, 0);
assert.equal(verdict(ID["Demolition Plan"]), "Failed", "the cards keep the result until the next change");
''')

    def test_stop_finishes_the_one_in_progress_and_the_run_reads_stopped(self):
        self.run_page(r'''
const {plan, started, events} = F.stopped;
await ready(plan, ["Building Section", "Finish Plan", "Lighting Plan"]);
tap(run()); await flush(); await reply("execute", started);
await emit(events[0].event, events[0].data);
keyboard = true; moveFocus($("btn-stop")); key("Enter"); await flush();
assert.equal(last("cancel").method, "cancel");
assert.equal($("btn-stop").textContent, "Stopping…"); assert.ok(locked($("btn-stop")));
assert.equal(document.activeElement, $("btn-stop"), "a pressed Stop keeps focus");
assert.equal(status(), "Stopping after the current template."); assert.equal($("tool-state").textContent, "Stopping…");
const finished = events[events.length - 1];
await emit(finished.event, finished.data);
assert.equal($("tool-state").textContent, "Stopped");
assert.equal(verdict(ID["Building Section"]), "Done"); assert.equal(verdict(ID["Finish Plan"]), "Not run");
assert.ok(status().startsWith("Stopped after 1 of 3 templates; 1 changed."));
assert.ok(!/Close|Done/.test(run().textContent));
''')

    def test_a_refused_run_unlocks_and_asks_for_the_preview_again(self):
        self.run_page(r'''
await ready();
tap(run()); await flush();
const summary = "The model or your choices changed since the preview. Check the preview and run again.";
await reply("execute", {status: "failed", summary, counts: {success: 0, failed: 0, skipped: 0, not_run: 0},
  log: ["Not run: " + summary], items: []});
assert.equal($("btn-stop"), null); assert.ok(!$("rail").inert);
assert.equal(status(), summary);
await wait(0); await reply("plan", F.plans.two);
assert.equal(status(), summary, "the sentence stays until something changes");
assert.ok(!locked(run()));
assert.equal($("activity-log").textContent.split(summary).length, 2, "the sentence is the entry's title, once");
assert.equal($("activity-log").querySelector("li"), null);
''')

    def test_a_card_says_copying_only_once_the_copy_has_started(self):
        self.run_page(r'''
const {plan, started} = F.done;
await ready(plan);
tap(run()); await flush();
assert.equal(verdict(ID["Finish Plan"]), "", "Python has not answered yet");
await reply("execute", started);
assert.equal(verdict(ID["Finish Plan"]), "Copying…");
''')

    def test_the_run_marks_the_page_so_that_locked_words_stay_readable(self):
        self.run_page(r'''
const {plan, started, events} = F.done;
await ready(plan);
assert.ok(!document.body.hasAttribute("data-copying"));
const label = run().textContent;
tap(run()); await flush(); await reply("execute", started);
assert.ok(document.body.hasAttribute("data-copying"));
assert.equal(run().textContent, label, "the primary still says what is being copied");
for (const e of events) await emit(e.event, e.data);
assert.ok(!document.body.hasAttribute("data-copying"));
''')
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            with self.subTest(profile=name):
                # Opacity dims discs and boxes, never a rule that holds words.
                for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S)):
                    found = re.search(r"opacity:\s*(0?\.\d+)", body)
                    if found:
                        self.assertRegex(selector, r"\.cf-disc|\.ws-check__box", "{" + body + "}")

    def test_a_stale_preview_reads_everything_again_and_keeps_the_choices(self):
        self.run_page(r'''
await ready();
tap(stop(ID["Furniture Plan"], "check")); tap(stop(ID["Furniture Plan"], "scope-some"));
tap(stop(ID["Furniture Plan"], "v-" + F.views["Level 2 - Furniture"]));
type(stop(ID["Furniture Plan"], "name"), "Furniture - demo");
await wait(150); await reply("plan", F.plans.two);
const before = chosen();
tap(run()); await flush();
await reply("execute", {status: "failed", stale: true, summary: "It changed.", counts: {}, log: [], items: []});
assert.ok(locked(run())); assert.ok(status().startsWith("It changed."));
// One of the two ticked filters has left the source, and the other looks different.
const items = F.filters.items.filter(i => i.id !== ITEM["Furniture"]).map(i => i.id === ITEM["Demolished elements"] ? {...i, words: "hidden"} : i);
const groups = F.init.groups.map(g => ({...g, templates: g.templates.filter(t => t.id !== ID["Lighting Plan"])}));
await reply("init_data", {...F.init, groups});
assert.equal(last("get_filters").kwargs.source_id, F.source);
await reply("get_filters", {items});
await wait(0);
assert.ok(filterBox(ITEM["Demolished elements"]).closest("li, label, div").textContent.includes("hidden") || $("filter-list").textContent.includes("hidden"));
assert.deepEqual(asked().item_ids, [ITEM["Demolished elements"]]);
const kept = {...before}; delete kept[ID["Lighting Plan"]];
assert.deepEqual(chosen(), kept);
await reply("plan", F.plans.two);
assert.equal(status(), "It changed."); assert.ok(!locked(run()));
''')

    def test_a_page_loaded_during_a_run_starts_when_the_run_has_ended(self):
        self.run_page(r'''
await flush();
await reply("init_data", {running: true});
assert.equal(status(), "Copy Filters is still copying. This page starts when it has finished. Close stops it.");
assert.equal($("tool-state").textContent, "Copying…"); assert.ok(locked(run()));
await emit("copy_finished", {status: "success", summary: "Copied.", counts: {success: 1}, log: [], items: []});
await reply("init_data", F.init);
await wait(0); await reply("plan", F.plans.empty);
assert.ok(source(F.source)); assert.ok(!status().includes("still copying"));
''')

    def test_start_over_clears_every_choice(self):
        self.run_page(r'''
await ready();
tap($("btn-start-over"));
await wait(0);
assert.equal(asked().source_id, null); assert.deepEqual(asked().item_ids, []); assert.deepEqual(chosen(), {});
assert.equal($("filter-caption").textContent, "Pick a source to see its filters.");
assert.equal(stop(ID["Finish Plan"], "check").checked, false);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class ClosingTests(NodeCase):
    def test_python_is_told_whether_the_drawer_is_open(self):
        self.run_page(r'''
await open();
const told = () => sent("drawer").map(m => m.kwargs.is_open);
tap($("btn-activity")); tap($("btn-activity-close"));
tap($("btn-activity")); window.dispatchEvent(new CustomEvent("bimxbert:escape", {cancelable: true}));
tap($("btn-activity")); dispatch($("drawer-shade"), "pointerdown");
assert.deepEqual(told(), [true, false, true, false, true, false]);
''')

    def test_escape_during_a_run_closes_the_drawer_and_does_not_stop(self):
        self.run_page(r'''
await ready(F.stopped.plan, ["Building Section", "Finish Plan", "Lighting Plan"]);
tap(run()); await flush(); await reply("execute", F.stopped.started);
tap($("btn-activity"));
assert.deepEqual(sent("drawer").map(m => m.kwargs.is_open), [true]);
const event = new CustomEvent("bimxbert:escape", {cancelable: true});
window.dispatchEvent(event); await flush();                  // Python leaves Escape to the page while it is open
assert.ok(event.defaultPrevented); assert.ok($("drawer-shade").hidden);
assert.deepEqual(sent("drawer").map(m => m.kwargs.is_open), [true, false]);
assert.equal(sent("cancel").length, 0); assert.equal(sent("close_window").length, 0);
''')

    def test_escape_closes_the_drawer_before_the_window(self):
        self.run_page(r'''
await open();
const escape = () => { const e = new CustomEvent("bimxbert:escape", {cancelable: true}); window.dispatchEvent(e); return e; };
keyboard = true; moveFocus($("btn-activity")); key("Enter");
assert.ok(!$("drawer-shade").hidden); assert.equal($("btn-activity").getAttribute("aria-expanded"), "true");
assert.equal(document.activeElement, $("btn-activity-close"));
assert.ok($("wb").hasAttribute("inert"), "focus cannot go under the drawer");
assert.ok(escape().defaultPrevented, "the drawer takes Escape");
assert.ok($("drawer-shade").hidden); assert.equal(document.activeElement, $("btn-activity"));
assert.ok(!$("wb").hasAttribute("inert"));
assert.ok(!escape().defaultPrevented, "with the drawer closed the window gets it");
assert.equal(sent("close_window").length, 0);
''')

    def test_the_close_box_closes_even_with_the_drawer_open(self):
        self.run_page(r'''
await open();
tap($("btn-activity"));
window.dispatchEvent(new CustomEvent("bimxbert:close-request", {cancelable: true})); await flush();
assert.equal(sent("close_window").length, 1);
''')

    def test_a_close_request_during_a_run_stops_and_does_not_close(self):
        self.run_page(r'''
await ready(F.stopped.plan, ["Building Section", "Finish Plan", "Lighting Plan"]);
tap(run()); await flush(); await reply("execute", F.stopped.started);
const event = new CustomEvent("bimxbert:close-request", {cancelable: true});
window.dispatchEvent(event); await flush();
assert.ok(event.defaultPrevented);
assert.equal(sent("close_window").length, 0); assert.equal(sent("cancel").length, 1);
tap($("btn-close")); await flush();
assert.equal(sent("close_window").length, 0);
await emit("copy_stopping", {});
assert.equal($("btn-stop").textContent, "Stopping…");
''')

    def test_close_closes_when_nothing_is_running(self):
        self.run_page(r'''
await open();
tap($("btn-close")); await flush();
assert.equal(sent("close_window").length, 1);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class SpokenTests(NodeCase):
    def test_the_status_says_only_what_changed_and_the_undo_note_once(self):
        self.run_page(r'''
await ready();
const note = "Each template is its own Undo step in Revit.";
assert.ok(spoken.some(words => words.endsWith(note)));
const plan = (lead, rest) => Object.assign({}, F.plans.two, {status: {lead, rest}});
const next = async answerWith => { tap(filterBox(ITEM["Rated walls"])); await wait(150); spoken.length = 0; await reply("plan", answerWith); };
await next(plan("9 filters.", F.plans.two.status.rest));
assert.deepEqual(spoken, ["9 filters."], "the lead alone");
await next(plan("Pick at least one view template.", ""));
assert.deepEqual(spoken, ["Pick at least one view template."]);
await next(plan("2 filters.", note));
assert.deepEqual(spoken, ["2 filters."], "once per window");
assert.ok(status().endsWith(note), "it is still shown");
''')

    def test_reading_the_model_is_never_part_of_how_a_run_went(self):
        self.run_page(r'''
const {plan, started, events} = F.done;
await ready(plan);
tap(run()); await flush(); await reply("execute", started);
spoken.length = 0;
for (const e of events) await emit(e.event, e.data);
const summary = events[events.length - 1].data.summary;
assert.ok(status().includes("Reading the model"), "it is shown");
assert.ok(spoken.includes(summary));
assert.ok(!spoken.some(words => words.includes("Reading the model")));
const heard = document.querySelectorAll("[aria-live]").map(region => region.textContent);
assert.deepEqual(heard.sort(), [summary, "Closes in 5 seconds. Press Tab to keep it open."].sort());
''')

    def test_the_names_a_screen_reader_hears(self):
        self.run_page(r'''
await open(); await pick();
const id = ID["Furniture Plan"], arrow = () => stop(id, "chev");
assert.equal(arrow().getAttribute("aria-label"), "Views of Furniture Plan");
assert.equal(arrow().getAttribute("aria-expanded"), "false");
tap(arrow());
assert.equal(arrow().getAttribute("aria-label"), "Views of Furniture Plan", "one name, whatever the state");
assert.equal(arrow().getAttribute("aria-expanded"), "true");
assert.equal($($("preview-body").getAttribute("aria-labelledby")).textContent, "What will happen");
assert.equal(run().getAttribute("aria-describedby"), "status");
assert.ok(!$("drawer").hasAttribute("aria-modal"), "the header and footer stay reachable beside it");
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class KeyboardTests(NodeCase):
    def test_each_list_is_one_tab_stop_with_arrows_inside(self):
        self.run_page(r'''
await open(); await pick();
const tabbable = root => root.querySelectorAll("[tabindex]").concat(root.querySelectorAll("button"), root.querySelectorAll("input"))
  .filter((el, i, all) => all.indexOf(el) === i && el.tabIndex === 0);
assert.equal(tabbable($("source-list")).length, 1);
assert.equal(tabbable($("filter-list")).length, 1);
assert.equal(tabbable($("tree").querySelector('[role="treegrid"]')).length, 1);
// Step 1: arrows move, Enter picks, and picking does not happen on the way.
const options = $("source-list").querySelectorAll('[role="option"]');
keyboard = true; moveFocus(tabbable($("source-list"))[0]);
const asked1 = sent("get_filters").length;
key("Home"); assert.equal(document.activeElement, options[0]);
key("End"); assert.equal(document.activeElement, options[options.length - 1]);
key("Home"); key("ArrowDown"); assert.equal(document.activeElement, options[1]);
while (Number(document.activeElement.getAttribute("data-id")) === F.source) key("ArrowDown");
const picked = document.activeElement;
assert.equal(sent("get_filters").length, asked1);
key("Enter"); await flush();
assert.equal(last("get_filters").kwargs.source_id, Number(picked.getAttribute("data-id")));
assert.equal(picked.getAttribute("aria-selected"), "true");
await reply("get_filters", F.filters);
// Step 2: arrows move, Space ticks.
const boxes = $("filter-list").querySelectorAll("input");
moveFocus(tabbable($("filter-list"))[0]);
key("End"); assert.equal(document.activeElement, boxes[boxes.length - 1]);
key(" "); await wait(150);
assert.deepEqual(asked().item_ids, [Number(boxes[boxes.length - 1].getAttribute("data-id"))]);
''')

    def test_arrows_walk_the_tree_and_open_it(self):
        self.run_page(r'''
await open(); await pick();
const grid = $("tree").querySelector('[role="treegrid"]');
const first = F.init.groups[0].templates, a = first[0].id, b = first[1].id;
keyboard = true; moveFocus(stop(a, "check"));
key("ArrowDown"); assert.equal(document.activeElement, stop(b, "check"));
assert.equal(stop(b, "check").tabIndex, 0); assert.equal(stop(a, "check").tabIndex, -1);
key("ArrowUp"); assert.equal(document.activeElement, stop(a, "check"));
const id = ID["Furniture Plan"];
moveFocus(stop(id, "check"));
key("ArrowLeft"); assert.equal(document.activeElement, stop(id, "chev"));
key("ArrowRight");                                          // opens
assert.equal(block(id).querySelector('[data-cf-row]').getAttribute("aria-expanded"), "true");
assert.equal(document.activeElement, stop(id, "chev"));
const view = first.find(t => t.id === id).views[0];
key("ArrowDown"); assert.equal(document.activeElement, stop(id, "row-" + view.id), "a view can be read by keyboard");
moveFocus(stop(id, "chev")); key("ArrowLeft");
assert.equal(block(id).querySelector('[data-cf-row]').getAttribute("aria-expanded"), "false");
moveFocus(stop(id, "check")); key(" ");
key("ArrowRight"); assert.equal(document.activeElement, stop(id, "scope-all"));
key("ArrowRight"); assert.equal(document.activeElement, stop(id, "scope-some"));
assert.ok(stop(id, "scope-all").checked, "moving is not choosing");
key(" "); assert.ok(stop(id, "scope-some").checked); assert.equal(document.activeElement, stop(id, "scope-some"));
key(" "); assert.ok(stop(id, "scope-all").checked, "Space flips the switch");
''')

    def test_the_rename_link_keeps_focus_when_the_preview_is_drawn_again(self):
        self.run_page(r'''
await open(); await pick();
const id = ID["Furniture Plan"];
tap(stop(id, "check")); tap(stop(id, "scope-some")); tap(stop(id, "v-" + F.views["Level 2 - Furniture"]));
await wait(150); await reply("plan", F.plans.copy);
const link = () => card(id).querySelector("button");
keyboard = true; moveFocus(link());
tap(filterBox(ITEM["Rated walls"])); moveFocus(link()); await wait(150); await reply("plan", F.plans.copy);
assert.equal(document.activeElement, link(), "not the page body");
key("Enter");
assert.equal(document.activeElement, stop(id, "name"));
''')


if __name__ == "__main__":
    unittest.main()
