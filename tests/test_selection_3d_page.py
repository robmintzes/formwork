# SPDX-License-Identifier: MIT
"""3D by Selection's page: the generated HTML and script over a stand-in document, talking to the web kit's own bridge. The page
runs in Node, and what it asks Python is answered while it runs by the tool's real Python on the stand-in Revit, so a change on
either side of the contract shows here. The look is reviewed in a browser."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import unittest

from formwork_engine.adapters.selection_3d import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from formwork_engine.checks import check_outputs
from formwork_engine.diagnostics import Diagnostics
from formwork_engine.outputs import text_file
from tests.support.selection_3d import PreviewHost
from tests.test_copy_filters_page import DOM, body_of
from tests.test_copy_scope_boxes_page import BROWSER
from tests.test_tool_kit_menus import STAND_IN
from tests.test_tool_ports import PROFILES, assets, profile

PAGE_FILES = ("tool.html", "tool.css", "tool.js")
NODE = shutil.which("node")


def rendered(name="bimxbert"):
    values = template_values(profile(name), TOOL)
    return {file: render_template(TOOL, file, values) for file in PAGE_FILES}


# ---------------------------------------------------------------- what happens in Revit meanwhile
def delete_selected(host):
    for key, element in list(host.doc.elements.items()):
        if element is host.doc.chair or element is host.doc.desk:
            del host.doc.elements[key]


def rename_folders(host):
    for view in host.doc.views():
        view.texts = {key: "Renamed" for key in view.texts}


def close_project(host):
    host.doc.IsValidObject = False


CONTROLS = {function.__name__: function for function in (delete_selected, rename_folders, close_project)}


# ---------------------------------------------------------------- the page in Node, Python beside it
HELPERS = r'''
const $ = id => document.getElementById(id);
const flush = async () => { for (let i = 0; i < 4; i++) await new Promise(resolve => setImmediate(resolve)); };
const sent = method => posted.filter(m => m.method === method);
const last = method => { const all = sent(method); assert.ok(all.length, "no " + method); return all[all.length - 1]; };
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
// Answers the oldest message that waits with what Python really says.
async function serve(method) {
  const message = waiting(method), reply = await python(message);
  await answer(message, reply.result, reply.ok ? null : reply.error);
  return reply.result;
}
async function wait(ms) { tick(ms); await flush(); }

function tap(el, detail = 1) {
  assert.ok(el, "nothing to tap");
  keyboard = false;
  dispatch(el, "pointerdown");
  moveFocus(el);
  dispatch(el, "click", {detail});
}
function type(el, value) { moveFocus(el); el.value = value; dispatch(el, "input"); }
const key = (el, name, more) => { moveFocus(el); keyboard = true;
  return dispatch(el, "keydown", Object.assign({key: name, shiftKey: false, ctrlKey: false, altKey: false, metaKey: false, repeat: false}, more)); };
function windowEvent(type, props) {
  const event = Object.assign({type, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; },
    stopImmediatePropagation() {}, stopPropagation() {}}, props);
  window.dispatchEvent(event);
  return event;
}

const spoken = [];
const announce = window[NS + "ui"].announce;
window[NS + "ui"].announce = words => { spoken.push(words); announce(words); };

const name = () => $("name"), offset = () => $("offset"), primary = () => $("btn-make");
const locked = el => el.getAttribute("aria-disabled") === "true";
const why = () => $("why").hidden ? "" : $("why").textContent;
const problem = field => $(field + "-problem").hidden ? "" : $(field + "-problem").textContent;
const items = () => $("place-menu").querySelectorAll(".ws-menu__item");
const checked = () => items().filter(item => item.getAttribute("aria-checked") === "true").map(item => item.textContent);
const focused = () => document.activeElement;
// Motion off, so that nothing is on its way while the test looks.
const open = async () => { window.ToolMotion.toggle(); await flush(); return serve("init_data"); };
// A typed field, and Python's answer about it.
const typeAndCheck = async (el, value) => { type(el, value); await wait(250); return serve("check"); };
'''


class NodeCase(unittest.TestCase):
    def run_page(self, body, query="", profile_name="bimxbert", before=""):
        files = rendered(profile_name)
        kit = assets(profile_name)
        code = "\n".join((
            STAND_IN,
            "const NS = " + json.dumps(profile_name) + ";",
            "const BODY = " + json.dumps(body_of(files["tool.html"])) + ";",
            DOM,
            BROWSER,
            before, kit["bridge.js"], kit["tool-ui.js"], kit["motion.js"], files["tool.js"],
            HELPERS,
            "(async () => {", body, "})().then(() => process.exit(0), error => { console.error(error); process.exit(1); });",
        ))
        host = PreviewHost(profile(profile_name), query)
        try:
            with tempfile.TemporaryDirectory(prefix="s3-page-") as folder:
                script = Path(folder, "page.js")
                script.write_text(code, encoding="utf-8")
                errors = Path(folder, "errors.txt")
                said = []
                with errors.open("w", encoding="utf-8") as log:
                    process = subprocess.Popen([NODE, str(script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                               encoding="utf-8")
                    stop = threading.Timer(90, process.kill)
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

    def test_the_page_is_one_column_that_is_used_once(self):
        page = rendered()["tool.html"]
        for part in ('class="ws-header"', 'class="ws-wordmark"', 'data-usage="one-time"', "ws-actions", "/bridge.js", "/tool-ui.js",
                     "/motion.js", "/workspace.css"):
            self.assertIn(part, page)
        for part in ("ws-rail", "ws-divider", "ws-preview"):
            self.assertNotIn(part, page)

    def test_nothing_is_built_from_markup_or_asked_with_a_native_box(self):
        self.assertNotRegex(rendered()["tool.js"], r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\b(confirm|alert|prompt)\(")

    def test_text_is_never_under_12px_and_colors_come_from_tokens(self):
        for name in PROFILES:
            css = rendered(name)["tool.css"]
            with self.subTest(profile=name):
                self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
                for size in re.findall(r"font(?:-size)?:[^;{}]*?\b(\d+(?:\.\d+)?)px", css):
                    self.assertGreaterEqual(float(size), 12, size)
                self.assertIn("forced-colors", css)
                for selector in re.findall(r"^\.([\w-]+)", css, flags=re.M):
                    self.assertRegex(selector, r"^(s3|ws)(-|$)")
            sizes = re.findall(r"--%s-font-size-[\w-]+: (\d+(?:\.\d+)?)px" % name, assets(name)["tool.css"])
            self.assertGreaterEqual(min(map(float, sizes)), 12)

    @unittest.skipUnless(NODE, "Node required")
    def test_the_script_parses_for_both_profiles(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                result = subprocess.run([NODE, "--check", "-"], input=rendered(name)["tool.js"], capture_output=True, text=True,
                                        encoding="utf-8")
                self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(NODE, "Node required")
class FirstScreenTests(NodeCase):
    def test_what_is_selected_and_everything_filled_in(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                self.run_page(r'''
assert.ok(locked(primary()) && $("main-body").inert); assert.equal($("what").textContent, "Reading the project…");
await flush();
assert.deepEqual(last("init_data").kwargs, {});
const data = await serve("init_data");
assert.ok(!$("main-body").inert && !locked(primary()));
assert.equal($("what").textContent, "2 elements"); assert.ok($("left-out").hidden);
assert.ok(!$("btn-add-link").hidden);
assert.equal(name().value, "3D - Kim - 01"); assert.equal(offset().value, data.offset);
assert.ok(!$("folder").hidden);
assert.equal(items().length, data.places.length);
assert.deepEqual(checked(), [data.places.find(p => p.key === data.place).name]);
assert.equal($("place-name").textContent, checked()[0]);
assert.ok($("why").hidden && !problem("name") && !problem("offset"));
assert.equal(primary().textContent.trim(), "↗Make 3D view");
assert.equal(spoken.filter(w => w === "Selected: 2 elements.").length, 1);
''', profile_name=name)

    def test_the_name_is_selected_so_that_typing_replaces_it(self):
        self.run_page(r'''
await open();
assert.equal(focused(), name()); assert.ok(name().selected);
''')

    def test_a_room(self):
        self.run_page(r'''
await open();
assert.equal($("what").textContent, "Room 101 Lobby"); assert.equal(name().value, "3D - 101 Lobby");
''', "room")

    def test_long_names_are_shown_whole(self):
        self.run_page(r'''
const data = await open();
assert.match($("what").textContent, /^Furniture: Lounge Chair, Upholstered/);
assert.equal($("place-name").textContent, data.places.find(p => p.key === data.place).name);
assert.match($("place-name").textContent, /Consultants.*\/.*\/ 02 - 3D View/);
''', "long")

    def test_one_place_needs_no_menu_and_no_word_about_it(self):
        self.run_page(r'''
const data = await open();
assert.equal(data.places.length, 1); assert.ok($("folder").hidden);
tap(primary());
assert.equal(last("execute").kwargs.place, data.places[0].key);
''', "single")

    def test_folders_are_called_that_and_types_are_not(self):
        self.run_page(r'''
await open();
assert.equal($("folder-label").textContent, "Folder in the Project Browser"); assert.ok(!$("folder-note").hidden);
''')
        self.run_page(r'''
const data = await open();
assert.ok(data.places.length > 1 && !data.folders && !$("folder").hidden);
assert.equal($("folder-label").textContent, "Type of the view"); assert.ok($("folder-note").hidden);
''', "first")

    def test_without_links_there_is_nothing_to_add_from_one(self):
        self.run_page(r'''
await open();
assert.ok($("btn-add-link").hidden); assert.ok(!$("btn-add").hidden);
''', "alone")


@unittest.skipUnless(NODE, "Node required")
class AddingTests(NodeCase):
    def test_adding_says_what_is_there_now_and_the_focus_stays(self):
        self.run_page(r'''
await open();
tap($("btn-add-link"));
assert.deepEqual(last("add").kwargs, {linked: true});
assert.ok(locked($("btn-add")) && locked(primary()) && name().readOnly);
moveFocus(document.body);                    // the window hides
await serve("add");
assert.match($("what").textContent, /^3 elements, 1 of them in /);
assert.equal(focused(), $("btn-add-link"));
assert.ok(!locked(primary()) && !name().readOnly);
assert.match(spoken[spoken.length - 1], /^Selected: 3 elements/);
''')

    def test_backing_out_changes_nothing(self):
        self.run_page(r'''
await open();
tap($("btn-add-link")); await serve("add");
const before = [$("what").textContent, name().value];
tap($("btn-add"));                           // every second time the user backs out
assert.deepEqual((await serve("add")), {picked: false});
assert.deepEqual([$("what").textContent, name().value], before);
assert.equal(focused(), $("btn-add")); assert.equal(spoken[spoken.length - 1], "Nothing was added.");
''')

    def test_what_has_no_shape_is_said_under_the_selection(self):
        self.run_page(r'''
await open();
for (const id of ["btn-add-link", "btn-add", "btn-add"]) { tap($(id)); await serve("add"); }
assert.ok(!$("left-out").hidden);
assert.equal($("left-out").textContent, "One more has no shape in 3D, so it is left out.");
''')

    def test_a_new_suggestion_replaces_the_old_one(self):
        self.run_page(r'''
await open();
assert.equal(name().value, "3D - 101 Lobby");
tap($("btn-add-link")); await serve("add");
assert.equal(name().value, "3D - Kim - 01");
nothingWaits("check");
''', "room")

    def test_a_name_of_the_users_own_stays(self):
        self.run_page(r'''
await open();
await typeAndCheck(name(), "Lobby study");
tap($("btn-add-link")); await serve("add");
assert.equal(name().value, "Lobby study");
nothingWaits("check");
''', "room")

    def test_what_was_typed_just_before_adding_is_still_checked(self):
        self.run_page(r'''
await open();
type(name(), "{3D}");
tap($("btn-add-link"));
await wait(250); nothingWaits("check");
await serve("add");
await serve("check");
assert.match(problem("name"), /^Revit names can't have/);
''')


@unittest.skipUnless(NODE, "Node required")
class CheckingTests(NodeCase):
    def test_what_is_wrong_stands_under_its_field_and_the_button_says_why(self):
        self.run_page(r'''
await open();
type(name(), "{3D}");
await wait(249); nothingWaits("check");
await wait(1); await serve("check");
assert.equal(problem("name"), "Revit names can't have any of these: \\ : { } [ ] | ; < > ? ` ~");
assert.equal(name().getAttribute("aria-invalid"), "true");
assert.equal(name().getAttribute("aria-describedby"), "name-problem");
assert.ok(locked(primary()));
assert.equal(primary().getAttribute("aria-describedby"), "name-problem");
assert.equal(primary().title, problem("name"));
assert.equal(spoken[spoken.length - 1], problem("name"));

await typeAndCheck(offset(), "far");
assert.match(problem("offset"), /^Enter a length of 0 or more, such as /);
assert.equal(offset().getAttribute("aria-describedby"), "offset-problem offset-note");
tap(primary());
nothingWaits("execute"); assert.equal(focused(), name(), "to the first that is wrong"); assert.ok($("name-problem").scrolled);

await typeAndCheck(name(), "Fine");
assert.ok(!problem("name") && !name().hasAttribute("aria-invalid") && locked(primary()), "the length is wrong still");
await typeAndCheck(offset(), "1'");
assert.ok(!locked(primary())); assert.ok(!primary().hasAttribute("aria-describedby")); assert.equal(primary().title, "");
assert.equal(offset().getAttribute("aria-describedby"), "offset-note");
''')

    def test_an_empty_name_and_one_that_is_taken(self):
        self.run_page(r'''
await open();
await typeAndCheck(name(), "");
assert.equal(problem("name"), "Enter a name for the view.");
await typeAndCheck(name(), "{3D}");
await typeAndCheck(name(), "Level 1");
assert.equal(problem("name"), "There is a view with this name already.");
''')

    def test_one_check_at_a_time_and_only_the_last_answer_counts(self):
        self.run_page(r'''
await open();
type(name(), "a{"); await wait(250);
const first = waiting("check");
type(name(), "ab"); await wait(250);
assert.equal(sent("check").length, 1);
const old = await python(first);
await answer(first, old.result);
assert.ok(!problem("name"), "an answer for what is no longer there");
assert.equal(sent("check").length, 2); assert.equal(last("check").kwargs.name, "ab");
await serve("check");
assert.ok(!problem("name") && !locked(primary()));
''')

    def test_a_field_that_is_being_fixed_does_not_hold_back_the_press(self):
        self.run_page(r'''
await open();
await typeAndCheck(name(), "{3D}");
type(name(), "Fixed");
assert.ok(!locked(primary()), "execute checks everything again");
key(name(), "Enter");
assert.equal(last("execute").kwargs.name, "Fixed");
await wait(500); assert.equal(sent("check").length, 1);
''')


@unittest.skipUnless(NODE, "Node required")
class MenuTests(NodeCase):
    def test_choosing_a_folder(self):
        self.run_page(r'''
const data = await open();
tap($("btn-place"));
assert.ok(!$("place-menu").hidden); assert.equal($("btn-place").getAttribute("aria-expanded"), "true");
assert.ok(items().every(item => item.getAttribute("role") === "menuitemradio"));
const other = items().find(item => item.getAttribute("aria-checked") === "false"), words = other.textContent;
tap(other);
assert.ok($("place-menu").hidden); assert.equal(focused(), $("btn-place"));
assert.deepEqual(checked(), [words]); assert.equal($("place-name").textContent, words);
tap(primary());
assert.equal(last("execute").kwargs.place, data.places.find(p => p.name === words).key);
''')

    def test_escape_closes_the_menu_first_and_then_the_window(self):
        self.run_page(r'''
await open();
tap($("btn-place"));
key(focused(), "Escape");
assert.ok($("place-menu").hidden); nothingWaits("close_window");
tap($("btn-place"));
assert.ok(windowEvent(NS + ":escape").defaultPrevented);
assert.ok($("place-menu").hidden); nothingWaits("close_window");
windowEvent(NS + ":escape");
assert.equal(sent("close_window").length, 1);
''')


@unittest.skipUnless(NODE, "Node required")
class MakingTests(NodeCase):
    def test_enter_from_a_field_makes_the_view_and_closes_the_window_without_another_word(self):
        self.run_page(r'''
const data = await open();
key(offset(), "Enter");
assert.deepEqual(last("execute").kwargs, {name: "3D - Kim - 01", offset: data.offset, place: data.place});
assert.ok(locked(primary()) && locked($("btn-close")) && locked($("btn-add")) && name().readOnly);
assert.equal(primary().textContent.trim(), "↗Making the view…");
const words = spoken.length;
const result = await serve("execute");
assert.equal(result.made, "3D - Kim - 01");
assert.equal(sent("close_window").length, 1); assert.equal(spoken.length, words);
await wait(500); assert.equal(spoken.length, words, "it was quick, so there is nothing to say");
assert.ok(locked(primary()) && locked($("btn-add")), "nothing is left to change");
''')

    def test_a_held_enter_and_a_double_click_press_once(self):
        self.run_page(r'''
await open();
key(name(), "Enter", {repeat: true});
nothingWaits("execute");
tap(primary()); tap(primary(), 2); key(name(), "Enter");
assert.equal(sent("execute").length, 1);
''')

    def test_nothing_closes_while_revit_makes_the_view(self):
        self.run_page(r'''
await open();
tap(primary());
tap($("btn-close")); key(name(), "Escape"); windowEvent(NS + ":close-request");
nothingWaits("close_window");
''')

    def test_a_name_that_revit_refuses(self):
        self.run_page(r'''
await open();
type(name(), "refuse"); key(name(), "Enter");
moveFocus(document.body);
const result = await serve("execute");
assert.equal(result.made, "");
await serve("check"); await serve("init_data");
assert.equal(why(), result.why);
assert.equal(focused(), name()); assert.ok(name().selected);
assert.equal(name().value, "refuse"); assert.ok(!locked(primary()));
assert.equal(spoken[spoken.length - 1], result.why);
assert.equal(primary().getAttribute("aria-describedby"), "why");
type(name(), "Better");
assert.equal(why(), "");
''')

    def test_a_length_that_is_wrong_is_said_once_under_its_field(self):
        self.run_page(r'''
await open();
type(offset(), "far"); key(offset(), "Enter");
await serve("execute"); await serve("check");
assert.match(problem("offset"), /^Enter a length/); assert.equal(why(), "");
assert.equal(focused(), offset()); assert.ok(locked(primary()));
nothingWaits("init_data"); assert.ok(!spoken.includes("Making the view."), "nobody tried");
type(offset(), "2"); await wait(250); await serve("check"); tap(primary()); await wait(500);
assert.equal(spoken[spoken.length - 1], "Making the view.");
''')

    def test_a_selection_that_is_gone(self):
        self.run_page(r'''
await open();
await control("delete_selected");
tap(primary());
await serve("execute"); await serve("check"); await serve("init_data");
assert.equal(why(), "What you selected is no longer in the project.");
assert.equal($("what").textContent, "Nothing is selected");
assert.equal(focused(), $("btn-add"));
''')

    def test_a_folder_that_is_gone(self):
        self.run_page(r'''
const data = await open();
await control("rename_folders");
tap(primary());
await serve("execute"); await serve("check"); const now = await serve("init_data");
assert.match(why(), /^There is no such place in the Project Browser anymore/);
assert.notEqual(now.place, data.place);
assert.equal(focused(), $("btn-place"));
assert.deepEqual(checked(), [now.places.find(p => p.key === now.place).name]);
tap(primary());
assert.equal(last("execute").kwargs.place, now.place);
''')


@unittest.skipUnless(NODE, "Node required")
class ClosingAndFailingTests(NodeCase):
    def test_cancel_escape_and_the_close_box(self):
        self.run_page(r'''
await open();
tap($("btn-close"));
assert.ok(key(name(), "Escape").defaultPrevented);
assert.ok(windowEvent(NS + ":close-request").defaultPrevented);
assert.equal(sent("close_window").length, 3);
key(name(), "Escape", {repeat: true});
assert.equal(sent("close_window").length, 3);
''')

    def test_a_window_that_cannot_be_closed_says_so(self):
        self.run_page(r'''
await open();
tap($("btn-close"));
await answer(waiting("close_window"), null, "Busy");
assert.equal(why(), "The window could not be closed. Busy.");
tap(primary()); await serve("execute");
await answer(waiting("close_window"), null, "Busy");
assert.equal(why(), "The view is made. Close this window."); assert.ok(!$("why").classList.contains("problem")); assert.equal($("btn-close").textContent, "Close");
assert.ok(locked(primary()));
''')

    def test_the_project_is_not_read_and_can_be_tried_again(self):
        self.run_page(r'''
window.ToolMotion.toggle(); await flush();
await answer(waiting("init_data"), null, "Not now");
assert.equal(why(), "Not now."); assert.equal($("what").textContent, "The project is not read");
assert.equal(primary().textContent.trim(), "↗Try again"); assert.ok(!locked(primary()) && $("main-body").inert);
assert.equal(focused(), primary());
tap(primary()); await serve("init_data");
assert.ok(!$("main-body").inert); assert.equal(why(), ""); assert.equal(primary().textContent.trim(), "↗Make 3D view");
''')

    def test_a_view_that_could_not_be_made_can_be_tried_again(self):
        self.run_page(r'''
await open();
tap(primary());
await answer(waiting("execute"), null, "Revit is busy");
assert.equal(why(), "Revit is busy."); assert.ok(!locked(primary()) && !locked($("btn-close")) && !name().readOnly);
tap(primary()); await serve("execute");
assert.equal(sent("close_window").length, 1);
assert.equal(sent("client_error").length, 1);
''')

    def test_adding_and_checking_that_fail(self):
        self.run_page(r'''
await open();
tap($("btn-add"));
await answer(waiting("add"), null, "Nothing can be picked in this view");
assert.equal(why(), "Nothing can be picked in this view."); assert.equal(focused(), $("btn-add")); assert.ok(!locked(primary()));
tap($("btn-add")); assert.equal(why(), ""); await serve("add");
await control("close_project");
await typeAndCheck(name(), "Other");
assert.match(why(), /^The project this window was opened from is closed/);
type(name(), "Another"); assert.equal(why(), "");
''')

    def test_a_page_that_breaks_leaves_only_cancel(self):
        self.run_page(r'''
await open();
windowEvent("error", {message: "boom"});
assert.ok($("main-body").inert && locked(primary()) && !locked($("btn-close")));
assert.equal(why(), "The page stopped working, so nothing can be done from here. Close this window and run the tool again.");
assert.equal(focused(), $("btn-close")); assert.equal(last("client_error").kwargs.message, "boom");
tap(primary()); key(name(), "Enter"); nothingWaits("execute");
assert.ok(!windowEvent(NS + ":escape").defaultPrevented, "the host closes the window");
windowEvent(NS + ":close-request");
assert.equal(sent("close_window").length, 1);
''')

    def test_a_page_that_breaks_while_the_view_is_made(self):
        self.run_page(r'''
await open();
tap(primary());
windowEvent("unhandledrejection", {reason: new Error("boom")});
assert.match(why(), /while Revit was making the view\. Look in the Project Browser/);
await serve("execute");
nothingWaits("close_window"); assert.ok($("main-body").inert);
tap($("btn-close"));
assert.equal(sent("close_window").length, 1);
''')

    def test_a_reply_that_makes_no_sense_stops_the_page(self):
        self.run_page(r'''
await open();
tap(primary());
await answer(waiting("execute"), null);
assert.ok($("main-body").inert); assert.match(why(), /^The page stopped working/);
''')

    def test_outside_revit(self):
        self.run_page(r'''
assert.equal(why(), "This window needs Revit. Run 3D by Selection from its button.");
assert.ok(locked(primary()) && $("main-body").inert);
''', before="window.chrome = undefined;\nconsole.error = () => {};")


if __name__ == "__main__":
    unittest.main()
