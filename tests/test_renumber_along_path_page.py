"""Renumber Along Path's page: the generated HTML and scripts over a stand-in document, talking to the web
kit's own bridge. What the page is answered with is what the tool's real Python says on the stand-in
Revit, so a change on either side of the contract shows here. The look is reviewed in a browser."""

from __future__ import annotations

import functools
import json
import re
import shutil
import subprocess
import unittest

from formwork_engine.adapters.renumber_along_path import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from tests.support.renumber_along_path import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "layout-diagram.js", "tool.js")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- what Python says
def _opening(query, asks):
    """One project opened in the preview's way: the first model, then an answer for each of ``asks``. Each ask is
    (name, method, changes to the first settings)."""
    host = PreviewHost(profile("bimxbert"), query)

    def call(method, **kwargs):
        sent = host.message(json.dumps({"id": "1", "method": method, "kwargs": kwargs}))[-1]
        assert sent["ok"], sent
        return sent["result"]

    try:
        found = {"init": call("init_data")}
        for name, method, changes in asks:
            found[name] = call(method, state=dict(found["init"]["state"], **changes))
        found["accepted"] = call("execute", revision=found[name]["revision"]) if asks else None
    finally:
        host.close()
    return found


@functools.lru_cache(maxsize=None)
def fixtures():
    on = {"arrange": True}
    doors_from = {"categories": {"Doors": {"source": "room"}}}
    return {
        "sheet": _opening("", (
            ("arranged", "preview", on),
            ("rtl", "preview", dict(on, direction="rtl")),
            ("bad_start", "preview", dict(on, start="x")),
            ("bad_gap", "preview", dict(on, spacing="fixed", gap="200")),
            ("bad_gap_text", "preview", dict(on, spacing="fixed", gap="wide")),
            ("no_area", "preview", dict(on, bounds="picked")),
            ("reversed", "preview", {"reversed": True}),
            ("from_five", "preview", {"start": "5"}),
            ("prefixed", "preview", {"prefix": "A"}),
            ("deleting", "preview", dict(on, delete_paths=True)),
            ("picked", "pick_layout_area", on),
            ("cornered", "pick_start_corner", on),
        )),
        "spline": _opening("spline", ()),
        "plan": _opening("plan", (
            ("pulled", "preview", {"pull_in_doors": True}),
            ("two", "preview", {"pull_in_doors": True, "categories": {"Rooms": {"start": "101"}, "Doors": {"parameter": "Comments"}}}),
            ("deleting", "preview", {"pull_in_doors": True, "delete_paths": True}),
            ("doors_left", "preview", {"pull_in_doors": True, "categories": {"Doors": {"parameter": ""}}}),
            ("bad_start", "preview", {"pull_in_doors": True, "categories": {"Rooms": {"start": "x"}}}),
            ("last", "preview", {}),
        )),
        "doors": _opening("doors", (
            ("lent", "preview", doors_from),
            ("out_of", "preview", dict(doors_from, room_convention="from")),
        )),
    }


# ---------------------------------------------------------------- the stand-in document
# The page's pictures and motion need a little more of a browser than the kit's stand-in has.
BROWSER = r'''
window.matchMedia = () => ({matches: false, addEventListener() {}});
const moves = [], running = new Map();
document.getAnimations = () => [...running.values()];
document.dispatchEvent = () => true;
El.prototype.getAnimations = function () { return running.has(this) ? [running.get(this)] : []; };
El.prototype.animate = function (frames, options) {
  const node = this, animation = {cancel() { running.delete(node); }};
  running.set(node, animation);
  moves.push({node, frames, options});
  return animation;
};
document.body.querySelectorAll("[value]").forEach(el => { el.value = el.getAttribute("value"); });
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
const waiting = method => {
  const found = sent(method).find(m => !m.answered);
  assert.ok(found, "nothing waits on " + method);
  return found;
};
const clone = value => JSON.parse(JSON.stringify(value));
// The oldest question first, as Revit answers them.
const reply = (method, result) => answer(waiting(method), clone(result));
// Every question but the newest is out of date; this answers them all, the newest with ``result``.
async function settle(method, result) {
  const open = sent(method).filter(m => !m.answered);
  for (const message of open) await answer(message, clone(result));
}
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
const announce = window.bimxbertui.announce;
window.bimxbertui.announce = words => { spoken.push(words); announce(words); };

const F = FIXTURES, S = F.sheet, P = F.plan, D = F.doors;
const run = () => $("btn-run"), status = () => $("status").textContent, label = () => run().textContent;
const locked = el => el.getAttribute("aria-disabled") === "true";
const shown = id => !$(id).hidden;
const steps = () => ["order", "numbers", "rooms", "layout", "path"].filter(name => shown(name + "-step"))
  .map(name => $(name + "-index").textContent + " " + name);
const changeRows = () => $("list").querySelectorAll("tbody").flatMap(body => body.children).filter(tr => !tr.classList.contains("rn-band"));
const column = index => changeRows().map(tr => tr.children[index].textContent);
const heading = () => $("heading").textContent;
const settings = () => clone(last("preview").kwargs.state);
const category = name => $("categories").children.find(block => block.querySelector(".rn-category__name").textContent === name);
const part = (name, key) => category(name).parts[key];
const optionsOf = select => select.querySelectorAll("option").map(o => o.textContent);
const drawing = () => $("layout-svg");
const views = () => drawing().querySelectorAll("g[data-id]");
const rect = name => drawing().querySelectorAll("rect").find(r => r.getAttribute("class") === name);
async function open(model) {
  await flush();
  await reply("init_data", model || S.init);
}
// Arrange on, and Python's layout for it.
async function arranged() {
  await open();
  tap($("arrange"));
  await reply("preview", S.arranged);
}
// The plan with its rooms' doors brought along.
async function pulled() {
  await open(P.init);
  tap($("pull"));
  await reply("preview", P.pulled);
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
            BROWSER,
            kit["bridge.js"], kit["tool-ui.js"], kit["motion.js"], files["layout-diagram.js"], files["tool.js"],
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
                check_outputs([text_file("page/" + file, content, TOOL.surface) for file, content in files.items()], diags)
                self.assertFalse(diags.has_errors, diags.items)
            for file, content in files.items():
                with self.subTest(profile=name, file=file):
                    self.assertIn("SPDX-License-Identifier: GPL-3.0-only", content[:400])
                    self.assertNotRegex(content, r"(?i)rgdt|rockwell|\brg-")
                    self.assertNotRegex(content, r"\{\{")               # filled in
                    if file in ("tool.html", "tool.js"):                # what a person reads; "—" alone means no value
                        self.assertNotRegex(content.replace('"—"', ""), "—")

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
        for part in ('class="ws-header"', 'class="ws-wordmark"', 'class="ws-motion"', 'data-usage="one-time"', "ws-divider",
                     "ws-actions", "ws-segment", "ws-check", "/bridge.js", "/tool-ui.js", "/motion.js", "/workspace.css",
                     "layout-diagram.js"):
            self.assertIn(part, page)

    def test_nothing_is_built_from_markup_or_asked_with_a_native_box(self):
        for file in ("tool.js", "layout-diagram.js"):
            self.assertNotRegex(rendered()[file], r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\b(confirm|alert)\(")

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
            for selector in re.findall(r"^\.([\w-]+)", css, flags=re.M):
                self.assertRegex(selector, r"^(rn|ws)(-|$)")

    @unittest.skipUnless(shutil.which("node"), "Node required")
    def test_every_script_parses_for_both_profiles(self):
        for name in PROFILES:
            for file in ("layout-diagram.js", "tool.js"):
                with self.subTest(profile=name, file=file):
                    result = subprocess.run(["node", "--check", "-"], input=rendered(name)[file], capture_output=True,
                                            text=True, encoding="utf-8")
                    self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(shutil.which("node"), "Node required")
class FirstScreenTests(NodeCase):
    def test_a_sheet_with_a_polyline(self):
        self.run_page(r'''
assert.ok(locked(run())); assert.equal(status(), "Reading the path…"); assert.ok($("wb").inert);
assert.deepEqual(steps(), []);
await open();
assert.ok(!$("wb").inert);
assert.equal($("tool-state").textContent, "Ready · nothing changed yet");
assert.deepEqual(steps(), ["01 order", "02 numbers", "03 layout", "04 path"]);
assert.ok(shown("rule") && $("rule-crossings").checked && !$("rule-points").checked);
assert.ok(!shown("skipped-points"));
assert.ok(!$("reverse").checked);
assert.equal($("start").value, "1"); assert.equal($("prefix").value, "");
assert.deepEqual(optionsOf($("format")), ["1, 2, 3", "01, 02, 03", "001, 002, 003"]);
assert.ok(!shown("arrange-options") && !shown("diagram"));
assert.equal($("delete-label").textContent, "Delete the 3 lines afterward");
assert.ok(!shown("kept-note"));
assert.equal(heading(), "6 viewports along 1 path");
assert.ok(!shown("notice") && !shown("stale") && !shown("room-head"));
assert.deepEqual(column(0), ["1", "2", "3", "4", "5", "6"]);
assert.deepEqual(column(1), S.init.rows.map(r => r.current));
assert.deepEqual(column(2), S.init.rows.map(r => r.proposed));
assert.deepEqual(column(3), S.init.rows.map(r => r.label));
// The new number stands out; one that stays the same is quiet.
assert.deepEqual(changeRows().map(tr => tr.children[2].classList.contains("rn-changed")), S.init.rows.map(r => r.current !== r.proposed));
assert.equal(label(), "Renumber 4 viewports"); assert.ok(!locked(run()));
assert.equal(run().getAttribute("aria-describedby"), "status");
assert.equal(status(), "Renumbers 4 viewports. One Undo takes it all back.");
assert.equal(sent("preview").length, 0);
assert.deepEqual(spoken, ["6 viewports along 1 path. Renumbers 4 viewports."]);
''')

    def test_a_sheet_with_a_spline(self):
        self.run_page(r'''
await open(F.spline.init);
assert.ok($("rule-points").checked);
assert.equal($("skipped-points").textContent, "1 point isn't in a viewport. It only shapes the line.");
assert.ok(shown("notice"));
assert.equal($("notice-lead").textContent, "Note:");
assert.equal($("notice-text").textContent, F.spline.init.notice.message);
assert.equal(heading(), "3 viewports along 1 path");
assert.equal($("delete-label").textContent, "Delete the line afterward");
assert.equal(label(), "Renumber 2 viewports");
''')

    def test_a_plan_of_rooms(self):
        self.run_page(r'''
await open(P.init);
assert.deepEqual(steps(), ["01 order", "02 numbers", "03 rooms", "04 path"]);
assert.ok(!shown("rule") && !shown("sheet-numbers"));
assert.equal(category("Rooms").querySelector(".rn-category__count").textContent, "5");
assert.deepEqual(optionsOf(part("Rooms", "target")), ["Number"], "one category can't be left as it is");
assert.equal(part("Rooms", "target").value, "Number"); assert.equal(part("Rooms", "source"), null);
assert.equal(part("Rooms", "start").value, "1");
assert.equal($("pull-label").textContent, "Number the 8 doors of these rooms too");
assert.ok(!$("pull").checked && !shown("lending"));
assert.equal(heading(), "5 rooms along 1 path");
assert.deepEqual(column(3), ["Office [1003]", "Office [1004]", "Meeting [1005]", "Café [1006]", "Storage [1007]"]);
assert.equal(label(), "Renumber 5 rooms");
''')

    def test_nine_doors(self):
        self.run_page(r'''
await open(D.init);
assert.deepEqual(steps(), ["01 order", "02 numbers", "03 path"], "no room is read, and no door is left to bring");
assert.equal(part("Doors", "source").value, "sequential");
assert.deepEqual(part("Doors", "target").querySelectorAll("optgroup").map(g => g.getAttribute("label")), ["Numbering", "Other parameters"]);
assert.equal(heading(), "9 doors along 1 path");
assert.equal(label(), "Renumber 7 doors");
''')

    def test_a_number_that_stays_and_one_that_is_blank(self):
        self.run_page(r'''
const model = clone(S.init);
model.rows[0].proposed = ""; model.rows[1].current = "";
await open(model);
assert.equal(column(2)[0], "stays"); assert.ok(changeRows()[0].children[2].classList.contains("rn-quiet"));
assert.equal(column(1)[1], "blank");
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class SettingsTests(NodeCase):
    def test_a_sheet_sends_every_setting(self):
        self.run_page(r'''
await open();
tap($("reverse"));
assert.equal(sent("preview").length, 1, "at once");
assert.deepEqual(settings(), S.reversed.state);
assert.ok($("reverse").checked);
await reply("preview", S.reversed);
assert.deepEqual(column(3), S.reversed.rows.map(r => r.label));
''')

    def test_typing_is_sent_shortly_after_and_the_field_is_left_alone(self):
        self.run_page(r'''
await open();
type($("start"), "5"); await wait(100);
assert.equal(sent("preview").length, 0);
assert.equal(status(), "Renumbers 4 viewports. One Undo takes it all back.", "no flicker");
await wait(50);
assert.deepEqual(settings(), S.from_five.state);
$("start").value = "5 ";                            // typed on, not yet seen
await reply("preview", S.from_five);
assert.equal($("start").value, "5 ");
assert.deepEqual(column(2), S.from_five.rows.map(r => r.proposed));
''')

    def test_a_late_answer_never_replaces_a_newer_one(self):
        self.run_page(r'''
await open();
type($("start"), "5"); await wait(150);
const older = last("preview");
type($("start"), "1"); type($("prefix"), "A"); await wait(150);
const newer = last("preview");
await answer(newer, clone(S.prefixed));
await answer(older, clone(S.from_five));
assert.deepEqual(column(2), S.prefixed.rows.map(r => r.proposed));
// And an older answer that comes while a change still waits is dropped too.
type($("prefix"), ""); await wait(150);
const before = last("preview");
type($("start"), "5");
await answer(before, clone(S.init));
assert.deepEqual(column(2), S.prefixed.rows.map(r => r.proposed));
''')

    def test_two_categories_send_only_what_the_user_changed(self):
        self.run_page(r'''
await pulled();
assert.deepEqual(settings(), P.pulled.state);
assert.deepEqual(settings().categories, {});
type(part("Rooms", "start"), "101"); await wait(150);
assert.deepEqual(settings().categories, {Rooms: {start: "101"}});
choose(part("Doors", "target"), "Comments");
assert.deepEqual(settings(), P.two.state);
await settle("preview", P.two);
assert.equal(part("Rooms", "start").value, "101");
assert.equal(part("Doors", "target").value, "Comments");
assert.equal(label(), "Renumber 5 rooms and 8 doors");
tap(run()); await flush();
assert.deepEqual(last("execute").kwargs, {revision: P.two.revision});
await reply("execute", P.accepted);
assert.equal(sent("close_window").length, 1);
''')

    def test_the_fields_stay_while_the_answer_changes_what_is_in_them(self):
        self.run_page(r'''
await pulled();
const start = part("Rooms", "start");
type(start, "101"); await wait(150);
await reply("preview", P.two);
assert.equal(part("Rooms", "start"), start, "the same field, so the keyboard stays in it");
assert.equal(document.activeElement, start);
''')

    def test_leaving_a_category_keeps_the_way_back(self):
        self.run_page(r'''
await pulled();
assert.deepEqual(optionsOf(part("Doors", "target"))[0], "Leave as they are");
choose(part("Doors", "target"), "");
assert.ok(part("Doors", "rest").hidden, "only Write to is left");
assert.ok(!part("Rooms", "rest").hidden);
assert.deepEqual(settings(), P.doors_left.state);
await reply("preview", P.doors_left);
assert.equal(label(), "Renumber " + P.doors_left.changes + " rooms", "only rooms change");
choose(part("Doors", "target"), "Mark");
assert.ok(!part("Doors", "rest").hidden);
''')

    def test_layout_controls(self):
        self.run_page(r'''
await arranged();
assert.deepEqual(settings(), S.arranged.state);
assert.ok(shown("arrange-options") && !shown("gap-field") && !shown("others-field"), "every viewport is on the path");
assert.equal($("inset-label").textContent, "Edge inset (in)"); assert.equal($("inset").value, "0.5");
tap($("spacing-fixed"));
assert.ok(shown("gap-field")); assert.equal(settings().spacing, "fixed");
choose($("direction"), "btt"); assert.equal(settings().direction, "btt");
tap($("bounds-picked")); assert.equal(settings().bounds, "picked");
tap($("delete")); assert.equal(settings().delete_paths, true);
''')

    def test_the_other_viewports_are_offered_when_there_are_others(self):
        self.run_page(r'''
await open(F.spline.init);
tap($("arrange"));
const model = clone(F.spline.init);
model.state.arrange = model.layout.enabled = true;
model.layout.preview = clone(S.arranged.layout.preview);
await reply("preview", model);
assert.ok(shown("others-field") && $("others").checked);
tap($("others"));
assert.equal(settings().include_untouched, false); assert.ok(shown("others-field"));
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class ProblemTests(NodeCase):
    def test_a_bad_start_keeps_what_was_typed_and_shows_a_list_that_is_not_final(self):
        self.run_page(r'''
await arranged();
type($("start"), "x"); await wait(150);
assert.deepEqual(settings(), S.bad_start.state);
await reply("preview", S.bad_start);
const why = "Start at a whole number, zero or more.";
assert.equal($("start").value, "x");
assert.equal($("start").getAttribute("aria-invalid"), "true");
assert.equal($("start").getAttribute("aria-describedby"), "start-problem");
assert.equal($("start-problem").textContent, why); assert.ok(shown("start-problem") && !shown("numbers-problem"));
assert.equal(status(), why); assert.ok($("status").classList.contains("problem"));
assert.ok(locked(run())); assert.equal(label(), "Renumber");
assert.equal($("stale").textContent, "This list can't run yet. " + why);
assert.deepEqual(column(1), S.arranged.rows.map(r => r.current), "the numbers they have are still shown");
assert.deepEqual(column(2), ["—", "—", "—", "—", "—", "—"]);
assert.ok(shown("diagram")); assert.equal($("diagram").getAttribute("data-stale"), "true");
tap(run()); await flush(); assert.equal(sent("execute").length, 0);
await wait(700); assert.equal(spoken[spoken.length - 1], why);
type($("start"), "1"); await wait(150); await reply("preview", S.arranged);
assert.equal($("start").getAttribute("aria-invalid"), null);
assert.ok(!shown("start-problem") && !shown("stale") && !locked(run()));
''')

    def test_a_bad_start_in_a_view_keeps_the_categories(self):
        self.run_page(r'''
await pulled();
const start = part("Rooms", "start");
type(start, "x"); await wait(150);
assert.deepEqual(settings(), P.bad_start.state);
await reply("preview", P.bad_start);
assert.equal(part("Rooms", "start"), start); assert.equal(start.value, "x");
assert.equal(start.getAttribute("aria-invalid"), "true");
assert.equal(part("Rooms", "problem").textContent, "Start at a whole number, zero or more.");
assert.equal(part("Doors", "problem").hidden, true);
assert.ok(shown("rooms-step") && category("Doors"));
assert.deepEqual(column(1).sort(), P.pulled.rows.map(r => r.current).sort());
assert.equal(heading(), "5 rooms and 8 doors along 1 path");
assert.ok(locked(run()));
''')

    def test_a_layout_problem_sits_by_its_field(self):
        self.run_page(r'''
await arranged();
tap($("spacing-fixed")); type($("gap"), "wide"); await wait(150);
await settle("preview", S.bad_gap_text);
assert.equal($("gap").getAttribute("aria-invalid"), "true");
assert.equal($("size-problem").textContent, S.bad_gap_text.layout.error);
assert.ok(!shown("layout-problem") && locked(run()));
assert.deepEqual(column(2), S.arranged.rows.map(r => r.proposed), "the numbers are known");
type($("gap"), "200"); await wait(150);
await reply("preview", S.bad_gap);
assert.equal($("layout-problem").textContent, S.bad_gap.layout.error);
assert.ok(!shown("size-problem")); assert.equal($("gap").getAttribute("aria-invalid"), null);
type($("gap"), "0.5"); await wait(150); await reply("preview", S.arranged);
tap($("bounds-picked")); await reply("preview", S.no_area);
assert.equal($("area-note").textContent, "Pick the area in Revit to see the layout. The title block isn't checked, so keep the area inside it.");
assert.equal(status(), "Pick the area in Revit to see the layout.");
assert.ok(!$("status").classList.contains("problem") && !shown("stale") && !shown("layout-problem"), "a next step, not a mistake");
assert.ok(locked(run()));
assert.ok($("diagram-caption").textContent.startsWith("The layout before: Where they are now, "));
''')

    def test_a_path_rule_that_reaches_nothing_says_so_at_the_rule(self):
        self.run_page(r'''
await open();
tap($("rule-points"));
const why = "The path doesn't single out any viewport.";
await reply("preview", Object.assign(clone(S.init), {numbering_error: why, numbering_field: "waypoint_rule", apply_enabled: false}));
assert.ok($("rule-points").checked, "what was chosen stays");
assert.equal($("order-problem").textContent, why); assert.ok(!shown("numbers-problem"));
''')

    def test_a_press_before_a_mistake_is_answered_with_the_mistake(self):
        self.run_page(r'''
await open();
type($("start"), "x"); tap(run()); await flush();
await reply("preview", S.bad_start);
assert.equal(status(), "Start at a whole number, zero or more.");
assert.equal(spoken[spoken.length - 1], "Start at a whole number, zero or more.");
assert.ok(locked(run()) && !$("status").classList.contains("rn-attention"));
''')

    def test_a_parameter_to_choose_is_a_next_step_and_a_lost_one_a_mistake(self):
        self.run_page(r'''
const bare = clone(P.init), words = "Choose a parameter to write the numbers to.";
Object.assign(bare, {numbering_error: words, numbering_field: "parameter", apply_enabled: false});
Object.assign(bare.categories[0], {parameter: null, skipped: true});
bare.rows.forEach(row => { row.proposed = null; });
await open(bare);
assert.equal(status(), words);
assert.ok(!$("status").classList.contains("problem") && !shown("stale") && !shown("numbers-problem"));
assert.equal(optionsOf(part("Rooms", "target"))[0], "Choose a parameter");
assert.ok(part("Rooms", "rest").hidden && locked(run()));
choose(part("Rooms", "target"), "Number"); await reply("preview", P.init);
assert.ok(!optionsOf(part("Rooms", "target")).includes("Choose a parameter"));
const lost = clone(P.pulled), gone = "Hardware is no longer on all of these Doors. Choose another parameter.";
Object.assign(lost, {numbering_error: gone, numbering_field: "parameter", apply_enabled: false});
Object.assign(lost.categories[1], {parameter: null, parameter_problem: gone});
tap($("pull")); await reply("preview", lost);
assert.equal(part("Doors", "lost").textContent, gone);
assert.equal(part("Doors", "target").getAttribute("aria-invalid"), "true");
assert.equal(part("Doors", "target").getAttribute("aria-describedby"), part("Doors", "lost").id);
assert.ok(shown("stale") && $("status").classList.contains("problem") && !shown("numbers-problem") && part("Rooms", "lost").hidden);
''')

    def test_every_number_is_right_already(self):
        self.run_page(r'''
await open(Object.assign(clone(S.init), {apply_enabled: false, changes: 0}));
assert.ok(locked(run())); assert.equal(label(), "Renumber");
assert.equal(status(), "Every number is right already, so there is nothing to change.");
assert.ok(!$("status").classList.contains("problem"));
tap(run()); await flush(); assert.equal(sent("execute").length, 0);
''')

    def test_a_preview_that_raises_shows_why_and_the_button_tries_again(self):
        self.run_page(r'''
await open();
tap($("reverse"));
await fail("preview", "The model is busy.");
assert.equal(status(), "The model is busy.");
assert.equal($("stale").textContent, "This list can't run yet. The model is busy.");
assert.ok(!$("wb").inert && !locked(run()));
assert.equal(last("client_error").kwargs.message, "preview failed: The model is busy.");
tap(run()); await flush();
assert.equal(sent("execute").length, 0); assert.deepEqual(settings(), S.reversed.state);
await reply("preview", S.reversed);
assert.ok(!shown("stale"));
''')

    def test_an_error_from_each_pick_unlocks_the_page(self):
        self.run_page(r'''
await arranged();
for (const [button, method] of [["pick-area", "pick_layout_area"], ["pick-corner", "pick_start_corner"]]) {
  tap($(button)); await flush();
  assert.ok($("wb").inert && locked(run()));
  await fail(method, "Revit can't pick a point here.");
  assert.equal(status(), "Revit can't pick a point here.");
  assert.ok(!$("wb").inert && !locked($(button)) && !locked(run()));
  assert.equal(document.activeElement, $(button));
  assert.equal($("tool-state").textContent, "Ready · nothing changed yet");
}
''')

    def test_an_error_from_execute_unlocks_the_page(self):
        self.run_page(r'''
await open();
tap(run()); await flush();
await fail("execute", "This run has already been started.");
assert.equal(status(), "This run has already been started.");
assert.ok(!$("wb").inert && !locked($("btn-close")) && !locked(run()));
assert.equal($("stale").textContent, "This list can't run yet. This run has already been started.");
assert.equal(sent("close_window").length, 0);
assert.ok(spoken.includes("This run has already been started."));
tap(run()); await flush();
assert.equal(sent("execute").length, 1, "a new list comes first");
await reply("preview", S.init);
assert.ok(!shown("stale")); assert.equal(status(), "The list has changed. Check it, then press the button again.");
''')

    def test_a_model_that_cannot_be_read_says_so(self):
        self.run_page(r'''
await flush();
await fail("init_data", "The model is busy.");
assert.equal(status(), "Couldn't read the path. The model is busy.");
assert.ok(locked(run()));
''')

    def test_a_script_error_is_reported_and_nothing_can_run(self):
        self.run_page(r'''
await open();
const event = new CustomEvent("error");
event.message = "boom"; event.error = {stack: "at tool.js:1"};
window.dispatchEvent(event); await flush();
assert.deepEqual(last("client_error").kwargs, {message: "boom", stack: "at tool.js:1"});
assert.ok(locked(run()) && $("wb").inert);
assert.equal(document.activeElement, $("btn-close")); assert.ok(spoken[spoken.length - 1].startsWith("This page stopped working"));
tap(run()); await flush(); assert.equal(sent("execute").length, 0);
tap($("btn-close")); await flush(); assert.equal(sent("close_window").length, 1);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class RunTests(NodeCase):
    def test_a_sheet_is_run_with_what_is_on_screen_and_the_window_closes(self):
        self.run_page(r'''
await open();
tap(run()); await flush();
assert.deepEqual(last("execute").kwargs, {revision: S.init.revision});
assert.ok($("wb").inert && locked(run()) && locked($("btn-close")));
assert.equal($("tool-state").textContent, "Starting…");
assert.equal(status(), "Closing this window. Revit makes the changes next.");
tap(run()); assert.equal(sent("execute").length, 1);
await reply("execute", S.accepted);
assert.equal(sent("close_window").length, 1);
assert.ok(locked(run()));
''')

    def test_a_change_just_before_the_button_is_shown_first_and_not_run(self):
        self.run_page(r'''
await open();
type($("start"), "5");
tap(run()); await flush();
assert.equal(sent("execute").length, 0);
assert.equal(sent("preview").length, 1, "without waiting out the pause");
assert.deepEqual(settings(), S.from_five.state);
tap(run()); await flush(); assert.equal(sent("execute").length, 0, "not until the answer is on screen");
assert.equal(sent("preview").length, 1, "the change is on its way already");
await reply("preview", S.from_five);
assert.equal(status(), "The list has changed. Check it, then press the button again.");
assert.equal(spoken.filter(words => words.startsWith("The list has changed")).length, 1);
tap(run()); await flush();
assert.deepEqual(last("execute").kwargs, {revision: S.from_five.revision});
await wait(500); assert.equal(sent("preview").length, 1, "the pause was called off");
''')

    def test_every_form_of_the_button(self):
        self.run_page(r'''
await open();
assert.equal(label(), "Renumber 4 viewports");
tap($("arrange")); await reply("preview", S.arranged);
assert.equal(label(), "Renumber 4 and arrange 6");
tap($("reverse")); await reply("preview", Object.assign(clone(S.arranged), {changes: 0}));
assert.equal(label(), "Arrange 6 viewports");
const one = Object.assign(clone(S.init), {changes: 1}); one.rows.slice(1).forEach(row => { row.proposed = row.current; });
tap($("reverse")); await reply("preview", one);
assert.equal(label(), "Renumber 1 viewport");
''')

    def test_the_footer_says_everything_the_button_does(self):
        self.run_page(r'''
await arranged();
assert.equal(status(), "Renumbers 4 viewports and moves 6. One Undo takes it all back.");
tap($("delete")); await reply("preview", S.deleting);
assert.equal(status(), "Renumbers 4 viewports, moves 6 and deletes the 3 lines. One Undo takes it all back.");
assert.equal(label(), "Renumber 4 and arrange 6");
tap($("arrange")); await reply("preview", Object.assign(clone(S.init), {changes: 0, state: S.deleting.state, layout: S.init.layout}));
assert.equal(label(), "Delete the 3 lines"); assert.equal(status(), "Deletes the 3 lines. One Undo takes it all back.");
tap($("reverse")); await reply("preview", Object.assign(clone(S.init), {changes: 0, state: S.deleting.state, paths: {total: 3, deletable: 1, kept: ["pinned", "pinned"]}}));
assert.equal(label(), "Delete 1 line");
''')

    def test_a_warning_is_said_and_shown_where_it_applies(self):
        self.run_page(r'''
await pulled();
const why = "1 is already the number of a door that isn't in this list, so two doors would share it.";
assert.equal($("notice-lead").textContent, "Check:"); assert.equal($("notice-text").textContent, why);
assert.deepEqual($("list").querySelectorAll(".rn-tag").map(tag => tag.parentNode.parentNode.children[1].textContent), ["12"], "the row it is about");
assert.equal(status(), "Renumbers 5 rooms and 8 doors. One Undo takes it all back. Check the note above the list first.");
await wait(700);
assert.equal(spoken[spoken.length - 1], "Check: " + why + " Renumbers 5 rooms and 8 doors.");
tap($("delete")); await reply("preview", P.deleting); await wait(700);
assert.equal(spoken[spoken.length - 1], "Renumbers 5 rooms and 8 doors, and deletes the line.", "the warning was said already");
''')

    def test_a_slow_answer_is_waited_for_in_words(self):
        self.run_page(r'''
await open();
tap($("reverse"));
assert.equal($("list-wrap").getAttribute("aria-busy"), "true");
assert.equal($("tool-state").textContent, "Ready · nothing changed yet", "not for an answer that comes at once");
await wait(400);
assert.equal($("tool-state").textContent, "Updating the list…");
tap(run()); await flush(); assert.equal(sent("execute").length, 0);
await settle("preview", S.reversed);
assert.equal($("tool-state").textContent, "Ready · nothing changed yet");
assert.equal($("list-wrap").getAttribute("aria-busy"), "false");
assert.equal(spoken[spoken.length - 1], "The list has changed. Check it, then press the button again.");
assert.ok($("status").classList.contains("rn-attention"));
''')

    def test_the_button_in_a_view(self):
        self.run_page(r'''
await open(P.init);
assert.equal(label(), "Renumber 5 rooms");
tap($("pull")); await reply("preview", P.pulled);
assert.equal(label(), "Renumber 5 rooms and 8 doors");
const one = clone(P.init); one.changes = 1; one.rows.slice(1).forEach(r => { r.proposed = r.current; });
tap($("reverse")); await reply("preview", one);
assert.equal(label(), "Renumber 1 room");
''')

    def test_close_closes_and_escape_is_left_to_the_host(self):
        self.run_page(r'''
await open();
const escape = new CustomEvent("bimxbert:escape", {cancelable: true});
window.dispatchEvent(escape);
assert.ok(!escape.defaultPrevented);
tap($("btn-close")); await flush();
assert.equal(sent("close_window").length, 1);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class PickTests(NodeCase):
    def test_a_picked_area_comes_back_as_the_settings_on_screen(self):
        self.run_page(r'''
await arranged();
tap($("pick-area")); await flush();
assert.deepEqual(clone(last("pick_layout_area").kwargs.state), S.arranged.state);
assert.ok($("wb").inert && locked(run()));
assert.equal($("tool-state").textContent, "Picking in Revit…");
assert.equal(status(), "Pick in Revit. Press Escape there to come back.");
await reply("pick_layout_area", S.picked);
assert.ok(!$("wb").inert);
assert.ok($("bounds-picked").checked);
assert.ok($("diagram-caption").textContent.startsWith("The area you picked, "));
assert.equal(document.activeElement, $("pick-area"));
tap(run()); await flush();
assert.deepEqual(last("execute").kwargs, {revision: S.picked.revision});
''')

    def test_a_picked_corner_moves_the_start(self):
        self.run_page(r'''
await arranged();
tap($("pick-corner")); await flush();
await reply("pick_start_corner", S.cornered);
const corner = S.cornered.layout.preview.start_corner;
assert.equal(drawing().querySelector("path[data-corner]").getAttribute("data-corner"), corner);
assert.ok($("diagram-caption").textContent.includes("starts " + S.cornered.layout.preview.start_corner_name.toLowerCase() + " (picked)"));
''')

    def test_a_picked_corner_can_be_taken_back(self):
        self.run_page(r'''
await arranged();
assert.ok(!shown("usual-corner"));
tap($("pick-corner")); await flush(); await reply("pick_start_corner", S.cornered);
assert.ok(shown("usual-corner"));
assert.ok(spoken[spoken.length - 1].startsWith("Starts " + S.cornered.layout.preview.start_corner_name.toLowerCase() + ". "));
tap($("usual-corner"));
assert.equal(settings().corner, "auto"); assert.equal(document.activeElement, $("pick-corner"));
await settle("preview", S.arranged); assert.ok(!shown("usual-corner"));
''')

    def test_a_pick_drops_an_answer_still_on_its_way(self):
        self.run_page(r'''
await arranged();
type($("prefix"), "A"); await wait(150);
const older = last("preview");
tap($("pick-area")); await flush();
await answer(older, clone(S.prefixed));
assert.deepEqual(column(2), S.arranged.rows.map(r => r.proposed));
await fail("pick_layout_area", "No.");
assert.equal(sent("preview").length, 3, "the change that was waiting is asked about again");
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class RoomTests(NodeCase):
    def test_doors_sit_under_their_rooms_with_both_rooms_shown(self):
        self.run_page(r'''
await pulled();
assert.ok(shown("lending") && shown("room-head"));
assert.equal($("phase-note").textContent, "Rooms as they are in New Construction.");
assert.equal(part("Doors", "source").value, "room");
assert.ok(part("Doors", "counter").hidden, "start, prefix and format do nothing for a room's number");
assert.equal(heading(), "5 rooms and 8 doors along 1 path");
assert.equal(changeRows().length, 13);
assert.equal($("list").querySelectorAll(".rn-band").length, 0, "nested, so no bands by category");
const second = changeRows()[1];
assert.ok(second.classList.contains("rn-nested"));
assert.equal(second.children[0].textContent, "Door of the room aboveCheck");
const sides = second.children[4].querySelectorAll(".rn-side");
assert.deepEqual(sides.map(s => s.textContent), ["Room 026 → 1", "not Room 100"]);
assert.ok(sides[0].classList.contains("rn-side--chosen") && !sides[1].classList.contains("rn-side--chosen"));
assert.deepEqual(changeRows().filter(tr => !tr.classList.contains("rn-nested")).map(tr => tr.children[0].textContent), ["1", "2", "3", "4", "5"]);
''')

    def test_rooms_lend_numbers_and_the_doors_left_out_say_why(self):
        self.run_page(r'''
await open(D.init);
choose(part("Doors", "source"), "room");
assert.deepEqual(settings(), D.lent.state);
assert.ok(part("Doors", "counter").hidden);
await reply("preview", D.lent);
assert.deepEqual(steps(), ["01 order", "02 numbers", "03 rooms", "04 path"]);
assert.ok(!shown("pull-field") && shown("lending") && !shown("left-out"));
assert.deepEqual($("convention").querySelectorAll("option").map(o => o.textContent),
  ["The smaller of its two rooms", "The room it opens into", "The room it opens out of"]);
choose($("convention"), "from");
assert.deepEqual(settings(), D.out_of.state);
await reply("preview", D.out_of);
const skipped = D.out_of.room_derived.skipped;
assert.ok(skipped.length);
assert.deepEqual($("left-out-list").children.map(li => li.querySelectorAll("span").map(c => c.textContent)), skipped.map(s => [s.label.replace("Doors: ", ""), s.reason]));
''')

    def test_bands_by_path_and_by_category(self):
        self.run_page(r'''
const two = clone(S.init);
two.meta.path_count = 2;
two.rows.forEach((row, i) => { row.run = i < 2 ? 1 : 2; });
await open(two);
assert.deepEqual($("list").querySelectorAll(".rn-band").map(tr => tr.textContent), ["Path 1", "Path 2"]);
assert.equal(heading(), "6 viewports along 2 paths");
tap($("reverse"));
const flat = clone(P.pulled);
flat.rows.forEach(row => { delete row.nested; row.parent_id = null; });
await reply("preview", flat);
assert.deepEqual($("list").querySelectorAll(".rn-band").map(tr => tr.textContent), ["Rooms", "Doors"]);
''')

    def test_lines_that_stay_say_why(self):
        self.run_page(r'''
const model = clone(S.init);
model.paths = {total: 3, deletable: 2, kept: ["pinned"]};
await open(model);
assert.equal($("delete-label").textContent, "Delete the 2 lines afterward");
assert.equal($("kept-note").textContent, "1 line stays: it is pinned.");
tap($("reverse"));
await reply("preview", Object.assign(clone(model), {paths: {total: 3, deletable: 0, kept: ["pinned", "pinned", "in a group"]}}));
assert.ok(!shown("delete-field"));
assert.equal($("kept-note").textContent, "3 lines stay: 2 are pinned, 1 is in a group.");
''')

    def test_a_name_from_the_model_is_text_and_never_markup(self):
        self.run_page(r'''
const hostile = '<img src=x onerror=alert(1)>, "name"';
const model = clone(P.pulled);
model.rows.forEach(row => { row.label = row.current = hostile; row.cause = hostile; row.room_sides = [{number: hostile, chosen: true}]; });
model.categories[0].name = hostile;
model.categories[0].option_groups = [{label: hostile, names: [hostile]}];
model.room_derived.skipped = [{label: hostile, reason: hostile}];
model.notice = {kind: "warn", message: hostile, check: []};
await open(model);
assert.equal(column(3)[0], hostile); assert.equal(column(1)[0], hostile);
assert.equal(category(hostile).querySelector(".rn-category__name").textContent, hostile);
assert.equal($("notice-text").textContent, hostile); assert.equal($("notice-lead").textContent, "Check:");
assert.equal(document.body.querySelectorAll("img").length, 1, "only the wordmark");
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class DiagramTests(NodeCase):
    def test_it_is_drawn_to_one_scale_and_keyed_by_viewport(self):
        self.run_page(r'''
await arranged();
assert.ok(shown("diagram"));
const preview = S.arranged.layout.preview, zone = preview.zone;
const area = rect("rn-area"), size = (el, key) => Number(el.getAttribute(key));
const scale = size(area, "width") / (zone.max_x - zone.min_x);
assert.ok(Math.abs(size(area, "height") / (zone.max_y - zone.min_y) - scale) < 0.1, "the same scale up as across");
assert.deepEqual(views().map(g => g.getAttribute("data-id")), preview.placements.map(p => String(p.id)));
views().forEach((g, i) => {
  const box = preview.placements[i].rect, drawn = g.querySelector("rect");
  assert.ok(Math.abs(size(drawn, "width") - (box.max_x - box.min_x) * scale) < 0.1);
  assert.ok(Math.abs(size(drawn, "height") - (box.max_y - box.min_y) * scale) < 0.1);
  assert.equal(g.querySelector("text").textContent, preview.placements[i].number);
});
// y is up on the sheet and down on the screen.
assert.ok(size(views()[0].querySelector("rect"), "y") < size(views()[3].querySelector("rect"), "y"));
assert.ok(rect("rn-inset") && rect("rn-obstacle") && drawing().querySelector("path[data-corner]"));
assert.equal($("diagram-caption").textContent, "Where they are now, 28.0 × 16.5 in · starts top left · 6 viewports in 2 rows");
assert.equal($("diagram-key").textContent, "Crossed out: stays where it is. Corner mark: where the first one goes.");
const words = drawing().getAttribute("aria-label");
assert.ok(words.includes("Row 1: 1, 2, 3. Row 2: 4, 5, 6") && words.includes("the schedule Finish Schedule"), words);
''')

    def test_viewports_travel_to_their_new_places(self):
        self.run_page(r'''
await arranged();
assert.equal(moves.length, 0, "the first drawing is already in place");
const before = views().slice(), at = Number(before[0].getAttribute("data-x"));
choose($("direction"), "rtl"); await reply("preview", S.rtl);
assert.deepEqual(views(), before, "the same node for the same viewport");
const first = moves.find(m => m.node === before[0]);
assert.equal(first.frames[0].transform, "translate(" + Math.round((at - Number(before[0].getAttribute("data-x"))) * 100) / 100 + "px, 0px)");
assert.equal(first.frames[1].transform, "translate(0px, 0px)");
// A change during the move starts from where the viewport is, not from where it was going.
window.getComputedStyle = () => ({transform: "matrix(1, 0, 0, 1, 40, 0)"});
const going = Number(before[0].getAttribute("data-x"));
moves.length = 0;
choose($("direction"), "ltr"); await reply("preview", S.arranged);
const back = moves.find(m => m.node === before[0]);
assert.equal(back.frames[0].transform, "translate(" + Math.round((going + 40 - Number(before[0].getAttribute("data-x"))) * 100) / 100 + "px, 0px)");
''')

    def test_nothing_moves_with_motion_off(self):
        self.run_page(r'''
await arranged();
tap($("btn-motion"));
assert.equal($("btn-motion").getAttribute("aria-pressed"), "false");
const at = views()[0].getAttribute("data-x");
choose($("direction"), "rtl"); await reply("preview", S.rtl);
assert.notEqual(views()[0].getAttribute("data-x"), at);
assert.equal(moves.length, 0);
''')

    def test_a_viewport_that_leaves_the_layout_leaves_the_drawing(self):
        self.run_page(r'''
await arranged();
const fewer = clone(S.arranged);
fewer.layout.preview.placements = fewer.layout.preview.placements.slice(1);
tap($("reverse")); await reply("preview", fewer);
assert.equal(views().length, 5);
tap($("arrange"));
assert.equal(settings().arrange, false);
await reply("preview", S.init);
assert.ok(!shown("diagram"));
''')


if __name__ == "__main__":
    unittest.main()
