"""InPlace to Loadable's page: the generated HTML and script over a stand-in document, talking to the web
kit's own bridge. What the page is answered with is what the tool's real Python says on the stand-in
Revit, so a change on either side of the contract shows here. The look is reviewed in a browser."""

from __future__ import annotations

import functools
import json
import os
import re
import shutil
import subprocess
import unittest

from formwork_engine.adapters.inplace_to_loadable import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from tests.support.inplace_to_loadable import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "tool.js")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- what Python says
@functools.lru_cache(maxsize=None)
def fixtures():
    host = PreviewHost(profile("bimxbert"))

    def answer(method, **kwargs):
        return host.message(json.dumps({"id": "1", "method": method, "kwargs": kwargs}))[-1]

    def call(method, **kwargs):
        sent = answer(method, **kwargs)
        assert sent["ok"], sent
        return sent["result"]

    try:
        init = call("init_data")
        folder = init["folder"]

        def check(name, where=folder):
            return call("check", name=name, folder=where)

        checks = {
            "first": check(init["name"]),
            "taken": check("Reception Desk"),
            "free": check("Reception Desk_Copy"),
            "mine": check("My desk"),
            "bad_folder": check(init["name"], "desk"),
            "new_folder": check(init["name"], folder + "\\Families"),
        }
        # Pick another goes through the project's other in-place families, then back to the desk.
        bench = call("change_source")
        checks["bench"] = check(bench["name"])
        checks["bench_mine"] = check("My desk")
        refused = answer("execute", source=bench["source"]["id"], template=bench["template"], name=bench["name"], folder=folder, delete=False, replace=False)
        assert not refused["ok"], refused
        soffit = call("change_source")
        checks["soffit"] = check(soffit["name"])
        empty = call("change_source")
        checks["empty"] = check(empty["name"])
        browsed = call("browse_template")
        browsed_folder = call("browse_folder")
        call("change_source")                       # round to the desk: convert it, then put it in a group
        accepted = call("execute", source=init["source"]["id"], template=init["template"], name=init["name"], folder=folder, delete=False, replace=False)
        desk = host.window.element
        desk.GroupId = type(desk.Id)(5)
        host.window._show(*host.window._read(desk))
        grouped = call("init_data")
    finally:
        host.close()
    return {"init": init, "checks": checks, "bench": bench, "soffit": soffit, "empty": empty, "browsed": browsed,
            "folder": browsed_folder, "accepted": accepted, "refused": refused["error"], "grouped": grouped}


# ---------------------------------------------------------------- the stand-in document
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
const reply = (method, result) => answer(waiting(method), result);
const fail = (method, error) => answer(waiting(method), null, error);
async function wait(ms) { tick(ms); await flush(); }

// A person's activation of a control, as a browser carries it out.
function tap(el) {
  assert.ok(el, "nothing to tap");
  keyboard = false;
  dispatch(el, "pointerdown");
  moveFocus(el);
  activate(el);
}
function activate(el) {
  if (!(el.tagName === "input" && el.type === "radio")) return dispatch(el, "click");
  const group = document.querySelectorAll("input[type=radio]").filter(other => other.name === el.name);
  const before = group.map(other => other.checked), was = el.checked;
  el.checked = true;
  const event = dispatch(el, "click");
  if (event.defaultPrevented) group.forEach((other, i) => { other.isOn = before[i]; });
  else if (!was) dispatch(el, "change");
  return event;
}
function key(name) {
  const el = document.activeElement;
  keyboard = true;
  const event = dispatch(el, "keydown", {key: name, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false});
  if (!event.defaultPrevented && el.tagName === "button" && (name === "Enter" || name === " ")) activate(el);
  return event;
}
function type(input, value) { moveFocus(input); input.value = value; dispatch(input, "input"); }
function choose(select, value) { moveFocus(select); select.value = String(value); dispatch(select, "change"); }

const spoken = [];
const announce = window.bimxbertui.announce;
window.bimxbertui.announce = words => { spoken.push(words); announce(words); };

const F = FIXTURES, C = F.checks;
const run = () => $("btn-run"), status = () => $("status").textContent, name = () => $("name");
const locked = el => el.getAttribute("aria-disabled") === "true";
const dialog = () => document.body.querySelector(".ws-dialog");
const button = label => dialog().querySelectorAll("button").find(b => b.textContent === label);
const items = id => $(id).children.map(li => li.textContent);
const options = () => $("template").querySelectorAll("option");
const templateNamed = wanted => options().find(o => o.textContent === wanted).value;
async function open(data, check) {
  await flush();
  await reply("init_data", data || F.init);
  await wait(0);
  await reply("check", check || C.first);
}
// Pick another, answered with this original and what Python says of its name.
async function pick(data, check) {
  tap($("btn-pick"));
  await flush();
  await reply("change_source", data);
  await wait(0);
  await reply("check", check);
}
'''


@unittest.skipUnless(os.name == "nt", "The answers come from the tool's own Python, which has Windows' rules for files")
class NodeCase(unittest.TestCase):
    def run_page(self, body, name="bimxbert"):
        files = rendered(name)
        kit = assets(name)
        code = "\n".join((
            STAND_IN,
            "const BODY = " + json.dumps(body_of(files["tool.html"])) + ";",
            "const FIXTURES = " + json.dumps(fixtures()) + ";",
            DOM,
            "window.matchMedia = () => ({matches: false, addEventListener() {}});",
            kit["bridge.js"], kit["tool-ui.js"], files["tool.js"],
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
                    self.assertNotRegex(content, r"\{\{|—")             # filled in, and no em dashes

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
        for part in ('class="ws-header"', 'class="ws-wordmark"', 'data-usage="one-time"', "ws-divider",
                     "ws-actions", "ws-segment", "/bridge.js", "/tool-ui.js", "/workspace.css"):
            self.assertIn(part, page)
        self.assertNotIn("ws-motion", page)

    def test_nothing_is_built_from_markup_or_asked_with_a_native_box(self):
        script = rendered()["tool.js"]
        self.assertNotRegex(script, r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\b(confirm|alert)\(")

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
                self.assertRegex(selector, r"^(il|ws)(-|$)")

    @unittest.skipUnless(shutil.which("node"), "Node required")
    def test_the_script_parses_for_both_profiles(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                result = subprocess.run(["node", "--check", "-"], input=rendered(name)["tool.js"], capture_output=True,
                                        text=True, encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(shutil.which("node"), "Node required")
class FirstScreenTests(NodeCase):
    def test_the_first_screen_shows_the_original_and_is_ready(self):
        self.run_page(r'''
assert.ok(locked(run())); assert.equal(status(), "Reading the model…");
await open();
assert.equal($("source-name").textContent, "Reception Desk");
assert.equal($("source-category").textContent, "Casework");
assert.equal($("source-id").textContent, String(F.init.source.id));
assert.equal($("source-size").textContent, F.init.source.size.join(" × "));
assert.deepEqual(items("kept"), ["4 solids", "2 lines"]);
assert.deepEqual(items("subcategories"), ["Countertop", "Panels"]);
assert.ok(!$("sub-block").hidden);
// One name to a line: a comma in a name is part of the name.
assert.deepEqual($("left").querySelector(".il-names").children.map(li => li.textContent), ["Oak, white", "Steel, blackened"]);
assert.equal(items("left").length, F.init.source.left_behind.length + 1);
assert.equal(items("left").pop(), "Never copied: parameter values, joins with other elements, and the cuts that its voids make in other elements.");
assert.ok($("source-problem").hidden);
assert.equal(name().value, F.init.name); assert.equal($("folder").value, F.init.folder);
assert.deepEqual(last("check").kwargs, {name: F.init.name, folder: F.init.folder});
assert.ok($("original-keep").checked && !$("original-delete").checked && !locked($("original-delete")));
assert.ok($("goes").hidden);
assert.ok(!locked(run())); assert.equal(run().textContent, "Make the family");
assert.equal(run().getAttribute("aria-describedby"), "status");
assert.equal(status(), "The window closes, then Revit makes the family and places it where the original is. The original stays, so both will be there.");
assert.equal($("tool-state").textContent, "Ready · nothing changed yet");
assert.equal(name().getAttribute("aria-describedby"), "name-suffix");
''')

    def test_the_suggested_template_and_what_becomes_of_the_category(self):
        self.run_page(r'''
await open();
const groups = $("template").querySelectorAll("optgroup").map(g => g.getAttribute("label"));
assert.deepEqual(groups, [...new Set(F.init.templates.map(t => t.group))]);
assert.equal(options().length, F.init.templates.length, "no placeholder when one is suggested");
assert.equal($("template").value, String(F.init.template));
assert.equal(options().find(o => o.value === $("template").value).textContent, "Casework");
assert.equal($("template-note").textContent, "Keeps the category: Casework.");
choose($("template"), templateNamed("Furniture"));
assert.equal($("template-note").textContent, "The new family takes this template's category instead of Casework.");
assert.ok(!locked(run()));
''')

    def test_with_no_template_it_asks_for_one(self):
        self.run_page(r'''
await open(Object.assign({}, F.init, {template: null}));
assert.equal(options()[0].textContent, "Choose a template"); assert.equal($("template").value, "");
assert.equal($("template-note").textContent, "Choose a family template.");
assert.equal(status(), "Choose a family template."); assert.ok(locked(run()));
tap(run()); assert.equal(sent("execute").length, 0);
choose($("template"), 0);
assert.ok(!options().some(o => o.textContent === "Choose a template"));
assert.ok(!locked(run()));
''')

    def test_an_empty_family_says_why_it_cannot_be_made(self):
        self.run_page(r'''
await open(); await pick(F.empty, C.empty);
const why = "This in-place family has no solids or lines to copy.";
assert.equal(F.empty.source.problem, why);
assert.equal($("source-problem").textContent, why); assert.ok(!$("source-problem").hidden);
assert.equal(status(), why); assert.ok(locked(run()));
assert.equal($("source-size").textContent, "Nothing to measure");
assert.deepEqual(items("kept"), ["Nothing."]); assert.ok($("sub-block").hidden);
assert.equal(items("left").length, 1);
tap(run()); assert.equal(sent("execute").length, 0);
''')

    def test_a_name_from_the_model_is_text_and_never_markup(self):
        self.run_page(r'''
const hostile = '<img src=x onerror=alert(1)>, "desk"';
const source = JSON.parse(JSON.stringify(F.init.source));
source.name = source.category = hostile; source.subcategories = [hostile]; source.left_behind[0].names = [hostile];
source.goes_with = [{name: hostile, count: 1}];
await open(Object.assign({}, F.init, {source, templates: [{name: hostile, group: hostile, suits: false}], template: 0}));
for (const id of ["source-name", "source-category"]) assert.equal($(id).textContent, hostile);
assert.equal(items("subcategories")[0], hostile);
assert.equal($("left").querySelector(".il-names").children[0].textContent, hostile);
assert.equal(options()[0].textContent, hostile);
assert.equal(document.body.querySelectorAll("img").length, 1, "only the wordmark");
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class NameAndFolderTests(NodeCase):
    def test_typing_is_checked_shortly_after_and_a_late_answer_is_dropped(self):
        self.run_page(r'''
await open();
const before = sent("check").length;
type(name(), "Recep"); await wait(100);
type(name(), "Reception Desk");
assert.ok(locked(run()), "a change is waiting on its answer");
await wait(199); assert.equal(sent("check").length, before);
await wait(1); assert.equal(sent("check").length, before + 1);
const older = last("check");
type(name(), "My desk"); await wait(200);
await answer(last("check"), C.mine);
await answer(older, C.taken);                               // the answer to the old name comes last
assert.ok($("name-problem").hidden); assert.ok($("use-free").hidden);
assert.equal(name().getAttribute("aria-invalid"), null);
assert.ok(!locked(run()));
''')

    def test_an_answer_does_not_unlock_while_a_newer_question_waits(self):
        self.run_page(r'''
await open();
type(name(), "My desk"); await wait(200);
const older = last("check");
type(name(), "Reception Desk");
await answer(older, C.mine);                                // answered before the newer question is sent
assert.ok(locked(run()));
tap(run()); assert.equal(sent("execute").length, 0);
''')

    def test_a_taken_name_says_so_and_offers_a_free_one(self):
        self.run_page(r'''
await open();
type(name(), "Reception Desk"); await wait(200); await reply("check", C.taken);
assert.equal($("name-problem").textContent, C.taken.name_problem); assert.ok(!$("name-problem").hidden);
assert.equal(name().getAttribute("aria-invalid"), "true");
assert.equal(name().getAttribute("aria-describedby"), "name-suffix name-problem");
assert.equal(spoken.filter(words => words === C.taken.name_problem).length, 1);
assert.equal($("use-free").textContent, "Use Reception Desk_Copy"); assert.ok(!$("use-free").hidden);
assert.ok(locked(run())); assert.equal(status(), "Fix the name first.");
keyboard = true; moveFocus($("use-free")); key("Enter"); await wait(0);
assert.equal(name().value, "Reception Desk_Copy");
assert.equal(document.activeElement, name(), "the button goes, so the field takes the keyboard");
assert.equal(last("check").kwargs.name, "Reception Desk_Copy");
await reply("check", C.free);
assert.ok($("name-problem").hidden && $("use-free").hidden); assert.ok(!locked(run()));
''')

    def test_a_folder_problem_sits_under_the_folder_and_notes_are_not_problems(self):
        self.run_page(r'''
await open();
type($("folder"), "desk"); await wait(200); await reply("check", C.bad_folder);
assert.equal($("folder-problem").textContent, C.bad_folder.folder_problem);
assert.equal($("folder").getAttribute("aria-invalid"), "true");
assert.equal($("folder").getAttribute("aria-describedby"), "folder-problem");
assert.equal(status(), "Fix the folder first."); assert.ok(locked(run()));
type($("folder"), F.init.folder + "\\Families"); await wait(200); await reply("check", C.new_folder);
assert.ok($("folder-problem").hidden); assert.equal($("folder").getAttribute("aria-invalid"), null);
assert.equal($("folder-note").textContent, "This folder isn't there yet. It will be made.");
assert.equal($("folder").getAttribute("aria-describedby"), "folder-note");
assert.ok(!locked(run()));
await pick(F.bench, C.bench);
assert.equal($("name-note").textContent, "A file with this name is there already. You'll be asked before it is replaced.");
assert.equal(name().getAttribute("aria-invalid"), null);
assert.ok(!locked(run()));
''')

    def test_browse_fills_the_folder_and_a_cancel_changes_nothing(self):
        self.run_page(r'''
await open();
tap($("btn-folder")); await flush();
assert.ok(locked(run()));
await reply("browse_folder", {canceled: true});
assert.equal($("folder").value, F.init.folder); assert.ok(!locked(run()));
tap($("btn-folder")); await flush();
await reply("browse_folder", F.folder); await wait(0);
assert.equal($("folder").value, F.folder.folder);
assert.equal(last("check").kwargs.folder, F.folder.folder);
''')

    def test_browse_adds_the_template_the_user_picked(self):
        self.run_page(r'''
await open();
tap($("btn-template")); await flush();
await reply("browse_template", F.browsed);
assert.equal($("template").value, String(F.browsed.template));
assert.equal(options().length, F.browsed.templates.length);
assert.equal($("template-note").textContent, "The new family takes this template's category instead of Casework.");
assert.ok(!locked(run()));
await pick(F.bench, C.bench);
assert.equal($("template").value, String(F.browsed.template), "a picked file is the user's choice");
''')

    def test_a_template_that_looks_hosted_is_questioned_before_the_window_closes(self):
        self.run_page(r'''
await open();
tap($("btn-template")); await flush();
const templates = F.init.templates.concat([{name: "Casework wall based", group: "Mine", suits: false, stands_alone: false}]);
await reply("browse_template", {templates, template: templates.length - 1});
assert.ok($("template-note").textContent.endsWith("This looks like a template for a family that needs a host, a line, two levels or a view. If it is, nothing will be converted."));
assert.ok(!locked(run()), "a guess from a name doesn't stop anyone");
''')

    def test_the_path_is_a_tooltip_of_the_row_and_not_said_twice(self):
        self.run_page(r'''
await open();
assert.ok(!$("folder").title); assert.equal($("folder").parentNode.title, F.init.folder);
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class OriginalTests(NodeCase):
    def test_delete_lists_what_goes_with_it_and_renames_the_button(self):
        self.run_page(r'''
await open();
tap($("original-delete"));
assert.equal(run().textContent, "Make it and delete the original");
assert.equal(status(), "The window closes, then Revit makes the family, places it where the original is, and deletes the original and 3 elements attached to it.");
assert.equal($("original-note").textContent, "The new family takes the original's place.");
assert.ok(!$("goes").hidden); assert.deepEqual($("goes").scrolled, {block: "nearest"}, "brought into view");
assert.deepEqual(items("goes-list"), ["Casework Tags 1", "Dimensions 2"]);
assert.equal($("original-delete").getAttribute("aria-describedby"), "original-note goes");
assert.ok(spoken.includes("Also deletes: Casework Tags 1; Dimensions 2."));
tap($("original-keep"));
assert.equal(run().textContent, "Make the family"); assert.ok($("goes").hidden);
assert.equal($("original-note").textContent, "The new family goes in the same place, so both will be there.");
await pick(F.bench, C.bench);
tap($("original-delete"));
assert.ok($("goes").hidden, "nothing goes with the bench");
assert.ok(status().endsWith("and deletes the original."), status());
''')

    def test_delete_carried_over_to_a_new_original_says_what_it_takes_now(self):
        self.run_page(r'''
await open(); await pick(F.bench, C.bench);
tap($("original-delete"));
$("goes").scrolled = null; spoken.length = 0;
await pick(F.init, C.first);
assert.deepEqual(spoken, ["The original is now Reception Desk. Also deletes: Casework Tags 1; Dimensions 2."]);
assert.deepEqual($("goes").scrolled, {block: "nearest"});
''')

    def test_what_follows_from_a_pick_is_said_in_one_go(self):
        self.run_page(r'''
await open();
spoken.length = 0;
await pick(F.bench, Object.assign({}, C.bench, {exists: true}));
assert.deepEqual(spoken, ["The original is now Lobby Bench. A file with this name is there already. You'll be asked before it is replaced."]);
spoken.length = 0;
await pick(F.empty, C.first);
assert.deepEqual(spoken, ["The original is now Empty. " + F.empty.source.problem]);
spoken.length = 0;
await pick(F.init, C.first);
assert.deepEqual(spoken, ["The original is now Reception Desk."], "nothing more about the empty one");
type(name(), "a/b"); await wait(250); await reply("check", Object.assign({}, C.first, {name_problem: "No."}));
assert.equal(spoken[spoken.length - 1], "No.", "and each thing by itself again");
''')

    def test_delete_is_unavailable_with_its_reason_and_stays_reachable(self):
        self.run_page(r'''
assert.ok(F.grouped.source.delete_problem);
await open(Object.assign({}, F.grouped, {folder: F.init.folder}));
const box = $("original-delete");
assert.equal(box.getAttribute("aria-disabled"), "true"); assert.ok(!box.disabled);
assert.equal($("original-note").textContent, "Delete isn't available. " + F.grouped.source.delete_problem);
assert.equal(box.getAttribute("aria-describedby"), "original-note");
tap(box);
assert.ok(!box.checked && $("original-keep").checked);
assert.equal(run().textContent, "Make the family");
tap(run()); await flush();
assert.equal(last("execute").kwargs.delete, false);
''')

    def test_a_new_original_keeps_the_folder_and_takes_the_new_suggestions(self):
        self.run_page(r'''
await open();
tap($("original-delete"));
await pick(F.bench, C.bench);
assert.equal($("source-name").textContent, "Lobby Bench");
assert.equal(name().value, F.bench.name);
assert.equal($("template").value, String(F.bench.template));
assert.equal($("template-note").textContent, "Keeps the category: Furniture.");
assert.equal($("folder").value, F.init.folder);
assert.ok($("original-delete").checked, "still to be had, so still chosen");
assert.equal(document.activeElement, $("btn-pick"));
assert.deepEqual(last("check").kwargs, {name: F.bench.name, folder: F.init.folder});
''')

    def test_a_new_original_keeps_what_the_user_chose(self):
        self.run_page(r'''
await open();
type(name(), "My desk"); await wait(200); await reply("check", C.mine);
const planting = templateNamed("Planting");
choose($("template"), planting);
await pick(F.bench, C.bench_mine);
assert.equal(name().value, "My desk");
assert.equal($("template").value, planting);
assert.equal($("template-note").textContent, "The new family takes this template's category instead of Furniture.");
// A name emptied is no name of the user's.
type(name(), ""); await wait(200); await reply("check", C.mine);
await pick(F.soffit, C.soffit);
assert.equal(name().value, F.soffit.name);
''')

    def test_a_new_original_goes_back_to_keep_when_delete_is_unavailable(self):
        self.run_page(r'''
await open();
tap($("original-delete"));
await pick(F.grouped, C.first);
assert.ok($("original-keep").checked && !$("original-delete").checked);
assert.equal(run().textContent, "Make the family");
''')

    def test_picking_locks_the_page_and_a_cancel_changes_nothing(self):
        self.run_page(r'''
await open();
tap($("original-delete")); type(name(), "My desk"); await wait(200); await reply("check", C.mine);
tap($("btn-pick")); await flush();
assert.ok($("wb").inert); assert.ok(locked(run()));
assert.equal($("tool-state").textContent, "Picking in Revit…");
tap($("btn-pick")); assert.equal(sent("change_source").length, 1);
await reply("change_source", {canceled: true});
assert.ok(!$("wb").inert); assert.ok(!locked(run()));
assert.equal($("source-name").textContent, "Reception Desk"); assert.equal(name().value, "My desk");
assert.ok($("original-delete").checked);
assert.equal(document.activeElement, $("btn-pick"));
''')

    def test_a_pick_revit_cannot_do_shows_why(self):
        self.run_page(r'''
await open();
tap($("btn-pick")); await flush();
await fail("change_source", "Revit can't pick elements in this view.");
assert.equal(status(), "Revit can't pick elements in this view.");
assert.ok(!$("wb").inert); assert.ok(!locked(run()));
assert.equal($("source-name").textContent, "Reception Desk");
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class RunTests(NodeCase):
    def test_execute_is_sent_the_choice_and_the_window_closes(self):
        self.run_page(r'''
await open();
tap(run()); await flush();
assert.equal(dialog(), null, "no file to replace, so no question");
assert.deepEqual(last("execute").kwargs,
  {source: F.init.source.id, template: F.init.template, name: F.init.name, folder: F.init.folder, delete: false, replace: false});
assert.ok($("wb").inert); assert.ok(locked(run()) && locked($("btn-close")));
assert.equal(status(), "Closing this window. Revit makes the family next.");
assert.equal($("tool-state").textContent, "Starting…");
tap(run()); tap($("btn-close")); assert.equal(sent("execute").length, 1); assert.equal(sent("close_window").length, 0);
await reply("execute", F.accepted);
assert.equal(sent("close_window").length, 1);
assert.ok(locked(run()), "it stays locked until the window is gone");
''')

    def test_a_file_that_exists_is_asked_about_and_cancel_sends_nothing(self):
        self.run_page(r'''
await open(); await pick(F.bench, C.bench);
tap($("original-delete"));
keyboard = true; moveFocus(run()); key("Enter"); await flush();
assert.equal(dialog().querySelector(".ws-dialog__title").textContent, "Replace this file?");
assert.equal(dialog().querySelector(".ws-dialog__body").textContent, F.bench.name + ".rfa is already in " + F.init.folder + ".");
assert.equal(document.activeElement, button("Cancel"));
tap(button("Cancel")); await flush();
assert.equal(dialog(), null); assert.equal(sent("execute").length, 0);
assert.ok(!locked(run())); assert.equal(document.activeElement, run());
tap(run()); await flush(); tap(button("Replace")); await flush();
assert.deepEqual(last("execute").kwargs,
  {source: F.bench.source.id, template: F.bench.template, name: F.bench.name, folder: F.init.folder, delete: true, replace: true});
''')

    def test_an_error_from_execute_unlocks_the_page_and_shows_the_reason(self):
        self.run_page(r'''
await open();
tap(run()); await flush();
const checks = sent("check").length;
await fail("execute", F.refused);
assert.equal(status(), F.refused); assert.ok($("status").classList.contains("problem"));
assert.ok(spoken.includes(F.refused));
assert.ok(!$("wb").inert); assert.ok(!locked($("btn-close")));
assert.equal(sent("close_window").length, 0);
await wait(0); assert.equal(sent("check").length, checks + 1, "the folder may not be as it was");
await reply("check", C.bench);                              // the file is there now
assert.equal(status(), F.refused, "the reason stays until something changes");
assert.ok(!locked(run()));
tap(run()); await flush();
assert.ok(dialog(), "so the next press asks");
tap(button("Cancel")); await flush();
type(name(), "My desk");
await wait(200); await reply("check", C.mine);
assert.equal(status(), "The window closes, then Revit makes the family and places it where the original is. The original stays, so both will be there.");
''')


@unittest.skipUnless(shutil.which("node"), "Node required")
class ClosingTests(NodeCase):
    def test_escape_answers_the_question_first_and_otherwise_is_the_hosts(self):
        self.run_page(r'''
await open(); await pick(F.bench, C.bench);
const escape = () => { const e = new CustomEvent("bimxbert:escape", {cancelable: true}); window.dispatchEvent(e); return e; };
tap(run()); await flush();
assert.ok(escape().defaultPrevented); await flush();
assert.equal(dialog(), null); assert.equal(sent("execute").length, 0);
assert.ok(!escape().defaultPrevented, "nothing takes it, so the host closes the window");
assert.equal(sent("close_window").length, 0);
''')

    def test_close_closes(self):
        self.run_page(r'''
await open();
tap($("btn-close")); await flush();
assert.equal(sent("close_window").length, 1);
''')

    def test_a_script_error_is_reported_and_nothing_can_be_made(self):
        self.run_page(r'''
await open();
const event = new CustomEvent("error");
event.message = "boom"; event.error = {stack: "at tool.js:1"};
window.dispatchEvent(event); await flush();
assert.deepEqual(last("client_error").kwargs, {message: "boom", stack: "at tool.js:1"});
assert.ok(locked(run()));
assert.equal(status(), "This page stopped working, so nothing can be made. Close this window and run the tool again.");
tap($("btn-close")); await flush();
assert.equal(sent("close_window").length, 1);
''')

    def test_an_answer_after_a_script_error_does_not_bring_the_page_back(self):
        self.run_page(r'''
await open();
tap($("btn-folder")); await flush();
window.dispatchEvent(new CustomEvent("error")); await flush();
await reply("browse_folder", {canceled: true});
assert.ok($("wb").inert && locked(run()));
''')

    def test_a_model_that_cannot_be_read_says_so(self):
        self.run_page(r'''
await flush();
await fail("init_data", "The model is busy.");
assert.equal(status(), "Couldn't read the model. The model is busy.");
assert.ok(locked(run()) && locked($("btn-pick")));
''')


if __name__ == "__main__":
    unittest.main()
