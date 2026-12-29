"""The web kit's menus, hover cards and command search, run in Node on a stand-in document."""

from __future__ import annotations

import re
import shutil
import subprocess
import unittest

from tests.test_tool_ports import PROFILES, assets

# Enough of a document for the kit: a tree, selectors of one compound each, event
# capture and bubbling, focus events, and timers the test moves by hand. A key press
# that is not canceled clicks a focused button, as a browser does.
STAND_IN = r'''
const assert = require("node:assert/strict");
let timers = [], timerId = 0, now = 0, keyboard = false;
const setTimeout = (fn, ms) => { timers.push({id: ++timerId, at: now + (ms || 0), fn}); return timerId; };
const clearTimeout = id => { timers = timers.filter(t => t.id !== id); };
function tick(ms) {
  now += ms;
  for (;;) {
    const due = timers.filter(t => t.at <= now).sort((a, b) => a.at - b.at)[0];
    if (!due) return;
    clearTimeout(due.id);
    due.fn();
  }
}
function matches(el, selector) {
  return selector.split(",").some(part => {
    part = part.trim();
    const steps = part.split(/\s+(?![^\[]*\])/);
    if (steps.length > 1) {
      if (!matches(el, steps.pop())) return false;
      for (let n = el.parentNode; n; n = n.parentNode) if (matches(n, steps.join(" "))) return true;
      return false;
    }
    if (part === ":focus-visible") return el === document.activeElement && keyboard;
    if (part === ":open") return !!el.listOpen;
    const m = part.match(/^([a-z]*)((?:\.[\w-]+)*)((?:\[[^\]]+\])*)$/);
    if (!m) throw new Error("stand-in selector: " + part);
    if (m[1] && el.tagName !== m[1]) return false;
    if (m[2] && !m[2].slice(1).split(".").every(c => el.classList.contains(c))) return false;
    return (m[3].match(/\[[^\]]+\]/g) || []).every(a => {
      const [name, value] = a.slice(1, -1).split("=");
      return el.hasAttribute(name) && (value === undefined || el.getAttribute(name) === value.replace(/"/g, ""));
    });
  });
}
class El {
  constructor(tagName) {
    Object.assign(this, {tagName, attrs: {}, children: [], parentNode: null, on: [], style: {}, hidden: false,
      value: "", text: "", rect: {left: 10, top: 10, right: 110, bottom: 40, width: 100, height: 30}});
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  hasAttribute(k) { return k in this.attrs; }
  removeAttribute(k) { delete this.attrs[k]; }
  get id() { return this.attrs.id || ""; }
  set id(v) { this.attrs.id = v; }
  get className() { return this.attrs.class || ""; }
  set className(v) { this.attrs.class = v; }
  get classList() {
    const el = this, list = () => el.className.split(" ").filter(Boolean);
    return {contains: c => list().includes(c), add: c => { if (!list().includes(c)) el.className = [...list(), c].join(" "); },
      remove: c => { el.className = list().filter(x => x !== c).join(" "); }};
  }
  get textContent() { return this.text + this.children.map(c => c.textContent).join(""); }
  set textContent(v) { this.children = []; this.text = String(v); }
  get firstChild() { return this.children[0] || null; }
  appendChild(c) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.children.push(c); return c; }
  removeChild(c) { this.children.splice(this.children.indexOf(c), 1); c.parentNode = null; return c; }
  contains(n) { for (; n; n = n.parentNode) if (n === this) return true; return false; }
  closest(s) { for (let n = this; n && n !== document; n = n.parentNode) if (matches(n, s)) return n; return null; }
  matches(s) { return matches(this, s); }
  querySelectorAll(s) {
    const found = [];
    (function walk(n) { n.children.forEach(c => { if (matches(c, s)) found.push(c); walk(c); }); })(this);
    return found;
  }
  querySelector(s) { return this.querySelectorAll(s)[0] || null; }
  addEventListener(name, fn, capture) { this.on.push({name, fn, capture: !!capture}); }
  removeEventListener(name, fn, capture) { this.on = this.on.filter(l => !(l.name === name && l.fn === fn && l.capture === !!capture)); }
  getBoundingClientRect() { return this.rect; }
  // Drawn unless it, or something around it, is hidden.
  getClientRects() { for (let n = this; n; n = n.parentNode) if (n.hidden) return []; return [this.rect]; }
  get isConnected() { return document.contains(this); }
  scrollIntoView(options) { this.scrolled = options; }
  select() { this.selected = true; }
  focus(options) { this.focusOptions = options; moveFocus(this); }
  blur() { if (document.activeElement === this) moveFocus(document.body); }
}
function dispatch(target, type, props, bubbles = true) {
  const event = Object.assign({type, target, defaultPrevented: false, stopped: false, halted: false,
    preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.stopped = true; },
    stopImmediatePropagation() { this.stopped = this.halted = true; }}, props);
  const up = [];
  for (let n = target.parentNode; n; n = n.parentNode) up.push(n);
  up.push(window);
  const run = (node, capture) => {
    if (event.stopped) return;
    for (const l of node.on.filter(l => l.name === type && (capture === null || l.capture === capture))) {
      l.fn(event);
      if (event.halted) return;
    }
  };
  up.slice().reverse().forEach(n => run(n, true));
  run(target, null);
  if (bubbles) up.forEach(n => run(n, false));
  return event;
}
const document = new El("document");
document.body = document.appendChild(new El("body"));
document.activeElement = document.body;
document.readyState = "complete";
document.createElement = tag => new El(tag);
document.getElementById = id => document.querySelectorAll("[id]").find(el => el.id === id) || null;
const window = {innerWidth: 1000, innerHeight: 700, document, on: [],
  addEventListener(name, fn, capture) { this.on.push({name, fn, capture: !!capture}); },
  removeEventListener(name, fn, capture) { this.on = this.on.filter(l => !(l.name === name && l.fn === fn && l.capture === !!capture)); }},
  navigator = {};
function moveFocus(to) {
  const from = document.activeElement;
  if (from === to) return;
  document.activeElement = to;
  const gained = to === document.body ? null : to, lost = from === document.body ? null : from;
  if (lost) { dispatch(lost, "blur", {relatedTarget: gained}, false); dispatch(lost, "focusout", {relatedTarget: gained}); }
  if (gained) dispatch(gained, "focusin", {relatedTarget: lost});
}
function make(tag, cls, attrs, ...children) {
  const el = new El(tag);
  if (cls) el.className = cls;
  Object.entries(attrs || {}).forEach(([k, v]) => el.setAttribute(k, v));
  children.forEach(c => typeof c === "string" ? (el.text += c) : el.appendChild(c));
  return el;
}
const add = el => document.body.appendChild(el);
const click = el => dispatch(el, "click");
// A mouse press moves focus to what it lands on and draws no focus ring.
function pointerClick(el) { keyboard = false; dispatch(el, "pointerdown"); moveFocus(el); return click(el); }
function press(key, more, el = document.activeElement) {
  keyboard = true;
  const event = dispatch(el, "keydown", Object.assign({key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false}, more));
  if (!event.defaultPrevented && el.tagName === "button" && (key === "Enter" || key === " ")) click(el);
  return event;
}
function tabTo(el) { keyboard = true; moveFocus(el); }
const pageKeys = [];
document.addEventListener("keydown", e => pageKeys.push(e.key));
'''

# A menu button, three items (one unavailable) and a checkbox item, then a second menu.
MENUS = r'''
const item = (label, attrs) => make("button", "ws-menu__item", Object.assign({role: "menuitem"}, attrs), label);
const button = add(make("button", "ws-tool", {id: "mirror"}, "Mirror"));
const axis = item("Pick axis", {id: "pick"}), off = item("Draw axis", {"aria-disabled": "true"});
const left = item("Left-right", {id: "x"}), ledge = item("Ledge"), up = item("Up-down");
const cell = make("button", "ws-menu__item ws-menu__item--check", {role: "menuitemcheckbox", "aria-checked": "false"}, "Relative to cell");
const menu = add(make("div", "ws-menu", {id: "mirror-list"}, axis, off, left, ledge, up, cell));
const chosen = [];
const handle = ui.wireMenuButton(button, menu, {onChoose: el => chosen.push(el.textContent)});
const other = add(make("button", "ws-tool", {}, "Fill"));
const otherMenu = add(make("div", "ws-menu", {}, item("Hatch")));
const otherHandle = ui.wireMenuButton(other, otherMenu);
'''

CARDS = r'''
const save = make("button", "ws-cmd", {title: "old tooltip", "data-card-title": "Save", "data-card-code": "Ctrl+S",
  "data-card-body": "Saves the pattern.", "data-card-how": "Press it.", "aria-describedby": "note"}, "Save");
const move = make("button", "ws-cmd", {"data-card-title": "Move", "aria-disabled": "true", "data-card-unavailable": "Select shapes first."}, "Move");
const copy = make("button", "ws-cmd", {"data-card-title": "Copy", "aria-disabled": "true"}, "Copy");
const input = make("input", "", {type: "checkbox"});
const label = make("label", "ws-check", {"data-card-title": "Lock"}, input);
const root = add(make("div", "", {}, save, move, copy, label));
const cards = ui.wireHoverCards(root);
const card = () => document.getElementById("ws-card");
const open = () => !!card() && !card().hidden;
const text = cls => card().querySelector("." + cls) && card().querySelector("." + cls).textContent;
const over = el => dispatch(el, "pointerover"), out = (el, to) => dispatch(el, "pointerout", {relatedTarget: to || null});
'''

SEARCH = r'''
const input = make("input", "ws-search__input", {id: "find", type: "search"});
const wrap = add(make("div", "ws-search", {}, input));
const ran = [];
let ready = false, escaped = 0;
const run = entry => ran.push(entry.id);
const entries = [
  {id: "scale-setting", label: "Scale drawing with cell", kind: "setting", where: "Pattern step", run},
  {id: "rescale", label: "Set image scale", kind: "command", run},
  {id: "stretch", label: "Stretch", kind: "command", synonyms: ["rescale", "upscale"], run},
  {id: "scale", label: "Scale", kind: "command", code: "RE", where: "Modify", run},
  {id: "move", label: "Move", kind: "command", code: "MV", run, available: () => ready, unavailableText: "Select shapes first"},
  {id: "trim", label: "Trim corner", kind: "command", synonyms: ["extend"], run},
];
const search = ui.wireCommandSearch(input, entries, {onEscape: () => escaped++});
const box = wrap.querySelector(".ws-search__results");
const rows = () => box.querySelectorAll("[role=option]");
const labels = () => rows().map(r => r.querySelector(".ws-search__label").textContent);
const type = value => { input.value = value; dispatch(input, "input"); };
'''


def kit(name: str = "bimxbert") -> str:
    return STAND_IN + assets(name)["tool-ui.js"] + "\nconst ui = window." + name + "ui;\n"


@unittest.skipUnless(shutil.which("node"), "Node required")
class NodeCase(unittest.TestCase):
    def run_node(self, code: str) -> None:
        result = subprocess.run(["node", "-"], input=code, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr[-2000:])


class MenuTests(NodeCase):
    def test_a_menu_button_says_what_it_controls(self):
        self.run_node(kit() + MENUS + r'''
assert.equal(button.getAttribute("aria-haspopup"), "menu");
assert.equal(button.getAttribute("aria-expanded"), "false");
assert.equal(button.getAttribute("aria-controls"), "mirror-list");
assert.equal(menu.getAttribute("role"), "menu");
assert.equal(menu.getAttribute("aria-labelledby"), "mirror");
assert.equal(menu.hidden, true);
assert.ok([axis, off, left, ledge, up, cell].every(i => i.tabIndex === -1));
assert.ok(otherMenu.id && otherMenu.id !== menu.id);                       // a menu with no id gets one
''')

    def test_arrows_home_end_and_letters_move_through_the_menu(self):
        self.run_node(kit() + MENUS + r'''
const at = () => document.activeElement;
pointerClick(button);
assert.equal(button.getAttribute("aria-expanded"), "true"); assert.equal(menu.hidden, false); assert.equal(at(), axis);
press("ArrowDown"); assert.equal(at(), left);                             // the unavailable item is passed over
press("ArrowUp"); assert.equal(at(), axis); press("ArrowUp"); assert.equal(at(), cell);
press("ArrowDown"); assert.equal(at(), axis);                             // and round again
press("End"); assert.equal(at(), cell); press("Home"); assert.equal(at(), axis);
press("l"); assert.equal(at(), left); press("L", {shiftKey: true}); assert.equal(at(), ledge);
press("l"); assert.equal(at(), left); press("u"); assert.equal(at(), up);
press("z"); assert.equal(at(), up);
assert.deepEqual(pageKeys, []);                                           // the page's shortcuts saw none of it
assert.ok(!press("z", {ctrlKey: true}).defaultPrevented); assert.deepEqual(pageKeys, ["z"]);
''')

    def test_choosing_closes_the_menu_and_a_toggle_stays_open(self):
        self.run_node(kit() + MENUS + r'''
tabTo(button); press("Enter");
assert.equal(menu.hidden, false); assert.equal(document.activeElement, axis);
press("Enter");
assert.deepEqual(chosen, ["Pick axis"]); assert.equal(menu.hidden, true); assert.equal(document.activeElement, button);
press(" "); press("End"); press(" ");
assert.equal(cell.getAttribute("aria-checked"), "true"); assert.equal(menu.hidden, false); assert.equal(document.activeElement, cell);
press(" "); assert.equal(cell.getAttribute("aria-checked"), "false"); assert.equal(chosen.length, 3);
pointerClick(off); assert.equal(chosen.length, 3); assert.equal(menu.hidden, false);       // unavailable
pointerClick(left); assert.equal(chosen[3], "Left-right"); assert.equal(menu.hidden, true); assert.equal(document.activeElement, button);
''')

    def test_escape_tab_and_presses_outside_close_it(self):
        self.run_node(kit() + MENUS + r'''
tabTo(button); press("ArrowUp"); assert.equal(document.activeElement, cell);
const escape = press("Escape");
assert.ok(escape.defaultPrevented); assert.equal(menu.hidden, true); assert.equal(button.getAttribute("aria-expanded"), "false");
assert.equal(document.activeElement, button); assert.deepEqual(pageKeys, []);
press("ArrowDown"); const tab = press("Tab");
assert.equal(menu.hidden, true); assert.ok(!tab.defaultPrevented);
assert.equal(document.activeElement, button);                             // Tab carries on from the button
pointerClick(button); pointerClick(button); assert.equal(menu.hidden, true);              // a second press closes
pointerClick(button); dispatch(add(make("div")), "pointerdown"); assert.equal(menu.hidden, true);
pointerClick(button); tabTo(add(make("input"))); assert.equal(menu.hidden, true);         // focus moved elsewhere
pointerClick(button); pointerClick(other); assert.equal(menu.hidden, true); assert.equal(otherMenu.hidden, false);
assert.equal(ui.closeMenus(), true); assert.equal(otherMenu.hidden, true); assert.equal(document.activeElement, other);
assert.equal(ui.closeMenus(), false);
handle.open(); assert.ok(handle.isOpen()); handle.close(); assert.ok(!handle.isOpen()); assert.equal(document.activeElement, button);
assert.equal(handle.menu, menu);
''')

    def test_an_unavailable_menu_button_stays_shut(self):
        self.run_node(kit() + MENUS + r'''
button.setAttribute("aria-disabled", "true");
tabTo(button); press("Enter"); press(" "); press("ArrowDown"); click(button); handle.open();
assert.equal(menu.hidden, true); assert.equal(button.getAttribute("aria-expanded"), "false");
''')

    def test_a_menu_turns_back_at_the_window_edge(self):
        self.run_node(kit() + MENUS + r'''
button.rect = {left: 950, right: 990, top: 660, bottom: 690, width: 40, height: 30};
menu.getBoundingClientRect = () => ({width: 200, height: 120, right: parseFloat(menu.style.left) + 200, bottom: parseFloat(menu.style.top) + 120});
handle.open();
assert.equal(menu.style.left, "790px"); assert.equal(menu.style.top, "536px");
''')


class HoverCardTests(NodeCase):
    def test_a_card_opens_after_a_pause_and_leaves_with_the_pointer(self):
        self.run_node(kit() + CARDS + r'''
assert.equal(save.getAttribute("title"), null);
over(save); tick(299); assert.ok(!open()); tick(1); assert.ok(open());
assert.equal(card().getAttribute("role"), "tooltip"); assert.equal(card().className, "ws-card");
assert.equal(text("ws-card__title"), "Save"); assert.equal(text("ws-card__code"), "Ctrl+S");
assert.equal(text("ws-card__body"), "Saves the pattern."); assert.equal(text("ws-card__how"), "Press it.");
assert.equal(text("ws-card__unavailable"), null);
assert.equal(save.getAttribute("aria-describedby"), "note ws-card");
assert.equal(document.activeElement, document.body);                        // it never takes focus
out(save, save); assert.ok(open());                                         // still inside
out(save); assert.ok(!open()); assert.equal(save.getAttribute("aria-describedby"), "note");
over(save); tick(100); out(save); tick(1000); assert.ok(!open());
over(save); tick(300); dispatch(save, "pointerdown"); assert.ok(!open());
assert.equal(document.querySelectorAll(".ws-card").length, 1);             // one card serves the page
''')

    def test_a_card_opens_at_once_for_the_keyboard_and_not_for_the_mouse(self):
        self.run_node(kit() + CARDS + r'''
pointerClick(save); assert.ok(!open());
over(save); tick(300); assert.ok(open()); out(save); assert.ok(!open());   // a clicked button does not hold it
tabTo(move); assert.ok(open()); assert.equal(text("ws-card__unavailable"), "Select shapes first.");
assert.equal(move.getAttribute("aria-describedby"), "ws-card");
out(move); assert.ok(open());                                               // keyboard focus holds it
tabTo(copy); assert.equal(text("ws-card__title"), "Copy"); assert.equal(text("ws-card__unavailable"), "Not available right now.");
assert.equal(move.getAttribute("aria-describedby"), null);
tabTo(add(make("input"))); assert.ok(!open());
tabTo(input); assert.equal(text("ws-card__title"), "Lock");
assert.equal(input.getAttribute("aria-describedby"), "ws-card");           // the control that has focus is the one described
cards.close(); assert.ok(!open()); assert.equal(input.getAttribute("aria-describedby"), null);
assert.equal(cards.close(), false);
save.setAttribute("title", "again"); cards.refresh(); assert.equal(save.getAttribute("title"), null);
''')

    def test_escape_is_taken_only_while_a_card_is_open(self):
        self.run_node(kit() + CARDS + r'''
tabTo(save);
const first = press("Escape"); assert.ok(first.defaultPrevented); assert.ok(!open()); assert.deepEqual(pageKeys, []);
const second = press("Escape"); assert.ok(!second.defaultPrevented); assert.deepEqual(pageKeys, ["Escape"]);
''')

    def test_an_unavailable_command_refuses_its_click_and_still_says_why(self):
        self.run_node(kit() + CARDS + r'''
const clicks = [];
[save, move, copy].forEach(b => b.addEventListener("click", () => clicks.push(b.textContent)));
const inner = move.appendChild(make("span", "", {}, "icon"));
pointerClick(move); pointerClick(inner); tabTo(copy); press("Enter"); press(" ");
assert.deepEqual(clicks, []); assert.equal(document.activeElement, copy);
pointerClick(save); assert.deepEqual(clicks, ["Save"]);
const bare = add(make("button", "ws-cmd", {"aria-disabled": "true"}));      // no card yet: still refused
bare.addEventListener("click", () => clicks.push("bare")); click(bare);
move.removeAttribute("aria-disabled"); click(move); assert.deepEqual(clicks, ["Save", "Moveicon"]);
''')

    def test_a_menu_button_card_never_covers_its_menu(self):
        self.run_node(kit() + MENUS + r'''
button.setAttribute("data-card-title", "Mirror");
const root = add(make("div")); root.appendChild(button);
ui.wireHoverCards(root);
const open = () => { const c = document.getElementById("ws-card"); return !!c && !c.hidden; };
tabTo(button); assert.ok(open());
press("Enter"); assert.ok(!open()); assert.equal(menu.hidden, false);
press("Escape"); assert.ok(open());                                         // focus is back, so is the card
pointerClick(button); assert.ok(!open());
dispatch(button, "pointerover"); tick(300); assert.ok(!open());
''')


class CommandSearchTests(NodeCase):
    def test_results_rank_commands_before_settings(self):
        self.run_node(kit() + SEARCH + r'''
assert.equal(input.getAttribute("role"), "combobox"); assert.equal(input.getAttribute("aria-autocomplete"), "list");
assert.equal(input.getAttribute("aria-expanded"), "false"); assert.equal(input.getAttribute("aria-controls"), box.id);
assert.equal(box.getAttribute("role"), "listbox"); assert.equal(box.hidden, true);
type("scale");
assert.deepEqual(labels(), ["Scale", "Set image scale", "Stretch", "Scale drawing with cell"]);
assert.deepEqual(box.querySelectorAll(".ws-search__group").map(g => g.textContent), ["Commands", "Settings"]);
assert.equal(input.getAttribute("aria-expanded"), "true"); assert.equal(box.hidden, false);
type("re"); assert.equal(labels()[0], "Scale");                             // an exact code leads
type("corner trim"); assert.deepEqual(labels(), ["Trim corner"]);
type("trim ext"); assert.deepEqual(labels(), ["Trim corner"]);
type("  "); assert.equal(box.hidden, true); assert.equal(rows().length, 0);
''')

    def test_arrows_move_and_enter_runs_what_is_available(self):
        self.run_node(kit() + SEARCH + r'''
const selected = () => rows().findIndex(r => r.getAttribute("aria-selected") === "true");
tabTo(input); type("scale");
assert.equal(selected(), 0); assert.equal(input.getAttribute("aria-activedescendant"), rows()[0].id);
press("ArrowUp"); assert.equal(selected(), 0); press("ArrowDown"); assert.equal(selected(), 1);
for (let i = 0; i < 9; i++) press("ArrowDown"); assert.equal(selected(), 3);
press("ArrowUp"); press("ArrowUp"); press("Enter");
assert.deepEqual(ran, ["rescale"]); assert.equal(input.value, ""); assert.equal(box.hidden, true);
assert.equal(document.activeElement, document.body); assert.equal(input.getAttribute("aria-activedescendant"), null);
tabTo(input); type("move");
assert.equal(rows()[0].getAttribute("aria-disabled"), "true");
assert.equal(rows()[0].querySelector(".ws-search__note").textContent, "Select shapes first");
press("Enter"); click(rows()[0]); assert.deepEqual(ran, ["rescale"]); assert.equal(input.value, "move");
ready = true; press("Enter"); assert.deepEqual(ran, ["rescale", "move"]);
tabTo(input); type("scale");
const down = dispatch(rows()[1], "mousedown"); assert.ok(down.defaultPrevented);           // the field keeps focus
click(rows()[1]); assert.deepEqual(ran, ["rescale", "move", "rescale"]);
''')

    def test_escape_clears_the_field_then_leaves_it(self):
        self.run_node(kit() + SEARCH + r'''
tabTo(input); type("scale"); assert.ok(search.isActive());
const first = press("Escape"); assert.ok(first.defaultPrevented); assert.equal(input.value, ""); assert.equal(box.hidden, true);
assert.equal(document.activeElement, input); assert.equal(escaped, 0);
press("Escape"); assert.equal(document.activeElement, document.body); assert.equal(escaped, 1); assert.ok(!search.isActive());
assert.equal(search.escape(), false); assert.deepEqual(pageKeys, []);
tabTo(input); type("trim"); tabTo(add(make("button"))); assert.equal(box.hidden, true); assert.ok(!search.isActive());
tabTo(input); press("ArrowDown"); assert.equal(box.hidden, false); assert.deepEqual(labels(), ["Trim corner"]);
''')

    def test_the_hotkey_empty_results_and_new_entries(self):
        self.run_node(kit() + SEARCH + r'''
const event = press("K", {ctrlKey: true}, document.body);
assert.ok(event.defaultPrevented); assert.equal(document.activeElement, input); assert.ok(input.selected);
type("zzz"); assert.equal(box.querySelector(".ws-search__empty").textContent, "No command or setting matches.");
assert.equal(document.querySelector(".sr-only").textContent, "No command or setting matches.");
press("Enter"); assert.deepEqual(ran, []);
search.setEntries([{id: "z", label: "Zzz", kind: "command", run}]); assert.deepEqual(labels(), ["Zzz"]);
search.close(); assert.equal(box.hidden, true); tabTo(document.body); search.open(); assert.equal(document.activeElement, input);
const second = add(make("input"));
ui.wireCommandSearch(second, [], {hotkey: null});
assert.equal(second.getAttribute("role"), "combobox");
assert.ok(second.parentNode.querySelector(".ws-search__results"));
assert.equal(document.on.filter(l => l.name === "keydown" && l.capture).length, 1);
''')


class RevealAndPaneTests(NodeCase):
    def test_a_handle_with_nowhere_to_go_is_hidden_and_comes_back_with_the_room(self):
        self.run_node(kit() + r'''
const css = {}, handle = add(make("div"));
handle.offsetWidth = 9; handle.setPointerCapture = () => {};
const layout = {clientWidth: 744, style: {setProperty: (k, v) => { css[k] = v; }}};
window.localStorage = null;
ui.wireResizablePane(handle, {layout, pane: {getBoundingClientRect: () => ({width: parseFloat(css["--w"])})},
  property: "--w", storageKey: "k", initial: 320, min: 260, max: 480, mainMin: 480});
const resize = () => window.on.filter(l => l.name === "resize").forEach(l => l.fn());
assert.equal(handle.style.visibility, "hidden");                            // out of sight and the tab order
assert.equal(css["--w"], "260px");
layout.clientWidth = 1224; resize();
assert.equal(handle.style.visibility, ""); assert.equal(css["--w"], "320px");
layout.clientWidth = 0; resize();
assert.equal(handle.style.visibility, "", "a layout that is not drawn yet says nothing");
''')

    def test_a_divider_comes_back_when_the_other_pane_makes_room(self):
        self.run_node(kit() + r'''
const css = {}, layout = {clientWidth: 1200, style: {setProperty: (k, v) => { css[k] = v; }}};
window.localStorage = null;
const wide = name => parseFloat(css[name]) || 0;
const wire = (name, other, edge, initial) => {
  const handle = add(make("div")); handle.offsetWidth = 9; handle.setPointerCapture = () => {};
  ui.wireResizablePane(handle, {layout, pane: {getBoundingClientRect: () => ({width: wide(name)})}, property: name, storageKey: name,
    edge, initial, min: 260, max: 520, get mainMin() { return 440 + wide(other); }});
  return handle;
};
const left = wire("--a", "--b", "start", 260), right = wire("--b", "--a", "end", 260);
press("End", {}, right); assert.equal(wide("--b"), 491);
assert.equal(left.style.visibility, "hidden"); assert.equal(left.getAttribute("aria-valuemax"), "260");
press("Home", {}, right); assert.equal(wide("--b"), 260);
assert.equal(left.style.visibility, "", "there is room again"); assert.equal(left.getAttribute("aria-valuemax"), "491");
assert.equal(wide("--a"), 260, "and its pane has not moved by itself");
''')

    def test_dividers_are_measured_again_once_the_panes_are_back_in_order(self):
        self.run_node(kit() + r'''
const body = add(make("div")), rail = body.appendChild(make("div", "ws-rail")), preview = body.appendChild(make("div", "ws-preview"));
const narrow = {matches: true, addEventListener(name, fn) { this.change = fn; }};
window.matchMedia = () => narrow;
const order = [];
window.dispatchEvent = event => order.push(event.type + ": " + body.children.map(c => c.className).join(", "));
body.insertBefore = (c, before) => { body.removeChild(c); body.children.splice(body.children.indexOf(before), 0, c); c.parentNode = body; };
ui.keepWorkspaceOrder(body);
assert.deepEqual(body.children, [preview, rail]); assert.deepEqual(order, []);
narrow.matches = false; narrow.change();
assert.deepEqual(order, ["resize: ws-rail, ws-preview"]);
''')

    def test_a_found_setting_is_shown_focused_and_marked_for_a_while(self):
        self.run_node(kit() + r'''
const field = add(make("input"));
ui.revealSetting(field);
assert.deepEqual(field.scrolled, {block: "nearest"}); assert.deepEqual(field.focusOptions, {preventScroll: true});
assert.equal(document.activeElement, field); assert.ok(field.classList.contains("ws-reveal"));
tick(1499); assert.ok(field.classList.contains("ws-reveal")); tick(1); assert.ok(!field.classList.contains("ws-reveal"));
ui.revealSetting(field, {ms: 50}); tick(50); assert.ok(!field.classList.contains("ws-reveal"));
ui.revealSetting(null);
''')

    def test_a_pane_can_sit_after_its_handle(self):
        self.run_node(kit() + r'''
assert.deepEqual(ui.wireResizablePane.edges, ["start", "end"]);
const css = {}, handle = add(make("div"));
handle.offsetWidth = 9; handle.setPointerCapture = () => {};
const layout = {clientWidth: 1200, style: {setProperty: (k, v) => { css[k] = v; }}};
window.localStorage = null;
ui.wireResizablePane(handle, {layout, pane: {getBoundingClientRect: () => ({width: parseFloat(css["--w"])})},
  property: "--w", storageKey: "k", edge: "end", initial: 300, min: 240, max: 520});
press("ArrowLeft", {}, handle); assert.equal(css["--w"], "316px");
dispatch(handle, "pointerdown", {button: 0, clientX: 500, pointerId: 1}); dispatch(handle, "pointermove", {clientX: 540});
assert.equal(css["--w"], "276px");
''')


# A page behind a dialog: a header, the body with the button that opens one, and a closed dialog's stops.
DIALOG = r'''
const header = add(make("header", "", {}, make("button", "", {}, "Search")));
const opener = make("button", "", {}, "Settings");
const main = add(make("main", "", {}, opener));
const spare = add(make("button", "", {}, "Spare"));
const radio = () => make("input", "", {type: "radio", name: "units"});
const inches = radio(), mm = radio(); mm.checked = true;
const field = make("input"), cancel = make("button", "", {}, "Cancel"), apply = make("button", "", {}, "Apply");
const roving = make("button", "", {}, "row"); roving.tabIndex = -1;
const off = make("button", "", {}, "off"); off.disabled = true;
const gone = make("button", "", {}, "gone"); gone.hidden = true;
const modal = add(make("div", "modal", {}, field, inches, mm, roving, off, gone, cancel, apply));
const inert = () => [header, main, spare, modal].filter(el => el.hasAttribute("inert"));
const at = () => document.activeElement;
function hostEscape() {
  const event = {type: "bimxbert:escape", defaultPrevented: false, halted: false,
    preventDefault() { this.defaultPrevented = true; }, stopImmediatePropagation() { this.halted = true; }};
  for (const l of window.on.filter(l => l.name === event.type)) { l.fn(event); if (event.halted) break; }
  return event;
}
'''


class DialogTests(NodeCase):
    def test_a_dialog_takes_the_keyboard_and_gives_it_back(self):
        self.run_node(kit() + DIALOG + r'''
tabTo(opener);
assert.equal(ui.dialogOpen(), null);
const dialog = ui.openDialog(modal);
assert.equal(ui.dialogOpen(), modal);
assert.deepEqual(inert(), [header, main, spare]);
assert.equal(at(), field);                                                  // the first stop
// Tab goes round inside; what is disabled, hidden or roving is no stop.
tabTo(apply); assert.ok(press("Tab").defaultPrevented); assert.equal(at(), field);
assert.ok(press("Tab", {shiftKey: true}).defaultPrevented); assert.equal(at(), apply);
tabTo(mm); assert.ok(!press("Tab").defaultPrevented);                       // the browser moves inside
moveFocus(document.body); press("Tab"); assert.equal(at(), field);
dialog.close();
assert.equal(ui.dialogOpen(), null); assert.deepEqual(inert(), []); assert.equal(at(), opener);
assert.equal(dialog.close(), false);
''')

    def test_a_radio_group_is_one_stop(self):
        self.run_node(kit() + DIALOG + r'''
modal.removeChild(field);
ui.openDialog(modal);
assert.equal(at(), mm);                                                     // the checked one, not the first
tabTo(apply); press("Tab"); assert.equal(at(), mm);
''')

    def test_focus_falls_back_when_the_opener_has_gone(self):
        self.run_node(kit() + DIALOG + r'''
tabTo(opener);
const dialog = ui.openDialog(modal, {focus: cancel, fallback: spare});
assert.equal(at(), cancel);
opener.hidden = true;
dialog.close();
assert.equal(at(), spare);
''')

    def test_what_was_inert_already_stays_inert(self):
        self.run_node(kit() + DIALOG + r'''
spare.setAttribute("inert", "");
ui.openDialog(modal).close();
assert.deepEqual(inert(), [spare]);
''')

    def test_dialogs_stack_and_the_top_one_owns_the_page(self):
        self.run_node(kit() + DIALOG + r'''
const second = add(make("div", "modal", {}, make("button", "", {}, "Ok")));
tabTo(opener);
const under = ui.openDialog(modal);
tabTo(cancel);
const over = ui.openDialog(second);
assert.equal(ui.dialogOpen(), second); assert.ok(modal.hasAttribute("inert")); assert.ok(!second.hasAttribute("inert"));
over.close();
assert.equal(ui.dialogOpen(), modal); assert.ok(!modal.hasAttribute("inert")); assert.equal(at(), cancel);
under.close(); assert.equal(at(), opener); assert.deepEqual(inert(), []);
''')

    def test_a_kept_part_of_the_page_stays_reachable(self):
        self.run_node(kit() + DIALOG + r'''
const search = header.children[0];
ui.openDialog(modal, {keep: [header]});
assert.deepEqual(inert(), [main, spare]);
tabTo(apply); press("Tab"); assert.equal(at(), search);                     // round through the header
press("Tab", {shiftKey: true}); assert.equal(at(), apply);
''')

    def test_a_kept_part_inside_another_stays_reachable(self):
        self.run_node(kit() + DIALOG + r'''
const help = make("button", "", {}, "Help"), bar = make("div", "", {}, help), aside = make("div");
main.appendChild(bar); main.appendChild(aside);
const dialog = ui.openDialog(modal, {keep: [bar]});
assert.ok(!main.hasAttribute("inert") && !bar.hasAttribute("inert"));
assert.ok(opener.hasAttribute("inert") && aside.hasAttribute("inert") && header.hasAttribute("inert"));
tabTo(apply); press("Tab"); assert.equal(at(), help);
dialog.close();
assert.ok(![opener, aside, header].some(el => el.hasAttribute("inert")));
''')

    def test_only_the_top_dialog_shades_the_page(self):
        self.run_node(kit() + DIALOG + r'''
const second = add(make("div", "modal", {}, make("button", "", {}, "Ok")));
const shaded = () => [modal, second].map(el => !el.classList.contains("ws-dialog-under"));
const under = ui.openDialog(modal);
assert.deepEqual(shaded(), [true, true]);
const over = ui.openDialog(second);
assert.deepEqual(shaded(), [false, true]);
over.close(); assert.deepEqual(shaded(), [true, true]);
const again = ui.openDialog(second);
under.close(); again.close();
assert.deepEqual(shaded(), [true, true]);                                   // closed out of order leaves no mark
''')

    def test_leaving_the_search_returns_to_the_dialog_it_sits_beside(self):
        self.run_node(kit() + DIALOG + r'''
const find = header.appendChild(make("input", "ws-search__input", {id: "find"}));
ui.wireCommandSearch(find, []);
ui.openDialog(modal, {keep: [header], focus: cancel});
press("k", {ctrlKey: true}); assert.equal(at(), find);
press("Escape"); assert.equal(at(), cancel);
''')

    def test_escape_is_the_dialogs_from_the_key_and_from_the_host(self):
        self.run_node(kit() + DIALOG + r'''
let asked = 0;
ui.openDialog(modal, {onEscape: () => asked++});
const key = press("Escape");
assert.ok(key.defaultPrevented); assert.equal(asked, 1); assert.deepEqual(pageKeys, []);
const host = hostEscape();
assert.ok(host.defaultPrevented && host.halted); assert.equal(asked, 2);
''')

    def test_the_hosts_escape_closes_an_open_list_before_anything_else(self):
        self.run_node(kit() + DIALOG + r'''
const list = modal.appendChild(make("select"));
let closed = 0;
const dialog = ui.openDialog(modal, {onEscape: () => { closed++; }});
list.focus(); list.listOpen = true;
const blur = list.blur; list.blur = function () { this.listOpen = false; blur.call(this); };
assert.ok(hostEscape().defaultPrevented); assert.equal(list.listOpen, false);
assert.equal(document.activeElement, list, "the keyboard stays on it"); assert.equal(closed, 0);
hostEscape(); assert.equal(closed, 1, "and the next one is the dialog's");
dialog.close(); list.focus(); list.matches = () => { throw new Error("not a selector"); };
assert.ok(!hostEscape().defaultPrevented, "an older browser: as before");
''')

    def test_escape_passes_through_a_dialog_that_leaves_it_to_the_page(self):
        self.run_node(kit() + DIALOG + r'''
ui.openDialog(modal);
assert.ok(!press("Escape").defaultPrevented); assert.deepEqual(pageKeys, ["Escape"]);
assert.ok(!hostEscape().defaultPrevented);
''')

    def test_escape_closes_an_open_menu_in_a_dialog_first(self):
        self.run_node(kit() + DIALOG + r'''
const button = modal.appendChild(make("button", "ws-tool", {}, "Mirror"));
const menu = add(make("div", "ws-menu", {}, make("button", "ws-menu__item", {role: "menuitem"}, "Pick")));
const handle = ui.wireMenuButton(button, menu);
let asked = 0;
ui.openDialog(modal, {onEscape: () => asked++});
handle.open();
assert.ok(!menu.hasAttribute("inert"), "a menu opened from the dialog can be used");
press("Escape"); assert.ok(!handle.isOpen()); assert.equal(asked, 0);
press("Escape"); assert.equal(asked, 1);
''')

    def test_the_search_hotkey_waits_for_the_dialog(self):
        self.run_node(kit() + DIALOG + r'''
const input = make("input", "ws-search__input", {type: "search"});
header.appendChild(make("div", "ws-search", {}, input));
ui.wireCommandSearch(input, []);
const dialog = ui.openDialog(modal);
press("k", {ctrlKey: true}); assert.notEqual(at(), input);
dialog.close();
press("k", {ctrlKey: true}); assert.equal(at(), input);
''')


ASK = DIALOG + r'''
const answers = [];
const ask = extra => ui.ask(Object.assign({title: "Replace the drawing?", body: "This clears 2 shapes.",
  confirm: "Replace drawing", cancel: "Keep drawing"}, extra)).then(yes => answers.push(yes));
const shade = () => document.querySelector(".ws-dialog-shade");
const button = text => shade().querySelectorAll("button").find(b => b.textContent === text);
const settled = () => new Promise(resolve => setImmediate(resolve));
'''


class AskTests(NodeCase):
    def test_it_is_a_labeled_dialog_with_focus_on_cancel(self):
        self.run_node(kit() + ASK + r'''
tabTo(opener);
ask();
const box = shade().querySelector(".ws-dialog");
assert.equal(box.getAttribute("role"), "alertdialog"); assert.equal(box.getAttribute("aria-modal"), "true");
const named = id => document.getElementById(box.getAttribute(id)).textContent;
assert.equal(named("aria-labelledby"), "Replace the drawing?");
assert.equal(named("aria-describedby"), "This clears 2 shapes.");
assert.equal(at(), button("Keep drawing"));
assert.equal(button("Keep drawing").className, "btn btn--secondary");
assert.equal(button("Replace drawing").className, "btn btn--primary");
assert.deepEqual(inert(), [header, main, spare, modal]);
''')

    def test_enter_on_arrival_cancels_and_confirm_needs_a_press(self):
        self.run_node(kit() + ASK + r'''
(async () => {
  tabTo(opener);
  ask(); press("Enter"); await settled();
  assert.deepEqual(answers, [false]); assert.equal(shade(), null); assert.equal(at(), opener); assert.deepEqual(inert(), []);
  ask(); tabTo(button("Replace drawing"));
  assert.ok(press("Enter", {repeat: true}).defaultPrevented, "a held Enter presses nothing");
  await settled(); assert.deepEqual(answers, [false]);
  press("Enter"); await settled();
  assert.deepEqual(answers, [false, true]); assert.equal(shade(), null); assert.equal(at(), opener);
})();
''')

    def test_escape_and_the_hosts_escape_say_no(self):
        self.run_node(kit() + ASK + r'''
(async () => {
  ask(); press("Escape"); await settled();
  ask(); assert.ok(hostEscape().defaultPrevented); await settled();
  assert.deepEqual(answers, [false, false]); assert.equal(shade(), null); assert.equal(ui.dialogOpen(), null);
})();
''')

    def test_the_words_are_text_and_never_markup(self):
        self.run_node(kit() + ASK + r'''
ask({title: "<b>x</b>", body: "<img src=x>"});
assert.equal(shade().querySelectorAll("img, b").length, 0);
assert.equal(shade().querySelector(".ws-dialog__title").textContent, "<b>x</b>");
''')


class ToolbarTests(NodeCase):
    BAR = r'''
const tool = (label, attrs) => make("button", "ws-cmd", attrs, label);
const select = tool("Select", {"aria-pressed": "false"}), line = tool("Line", {"aria-pressed": "true"}),
  split = tool("Split"), arc = tool("Arc", {"aria-disabled": "true"});
split.hidden = true;
const group = add(make("div", "", {role: "group"}, select, line, split, arc));
const bar = ui.wireToolbar(group);
const stops = () => [select, line, split, arc].filter(b => b.tabIndex === 0);
'''

    def test_a_group_is_one_tab_stop_with_arrows_inside(self):
        self.run_node(kit() + self.BAR + r'''
assert.equal(group.getAttribute("role"), "toolbar");
assert.deepEqual(stops(), [line]);                                          // the pressed one
tabTo(line);
assert.ok(press("ArrowRight").defaultPrevented); assert.equal(document.activeElement, arc);
assert.deepEqual(stops(), [arc]);                                           // where it was left
press("ArrowRight"); assert.equal(document.activeElement, select);           // and round
press("ArrowLeft"); assert.equal(document.activeElement, arc);
press("Home"); assert.equal(document.activeElement, select);
press("End"); assert.equal(document.activeElement, arc);
assert.deepEqual(pageKeys, []);                                             // the page never nudges the drawing
press("v"); press("ArrowDown"); press("ArrowRight", {ctrlKey: true});
assert.deepEqual(pageKeys, ["v", "ArrowDown", "ArrowRight"]);
''')

    def test_after_a_mouse_press_the_arrows_stay_with_the_page(self):
        self.run_node(kit() + self.BAR + r'''
pointerClick(select);
assert.ok(!press("ArrowLeft").defaultPrevented); assert.equal(document.activeElement, select);
assert.deepEqual(pageKeys, ["ArrowLeft"]);                                   // the page nudges the drawing
tabTo(line); dispatch(add(make("div")), "pointerdown");                     // a click on the drawing, focus left behind
assert.ok(!press("ArrowRight").defaultPrevented);
press("Tab"); tabTo(select);
assert.ok(press("ArrowRight").defaultPrevented); assert.equal(document.activeElement, line);
''')

    def test_the_stop_moves_off_a_button_that_is_no_longer_shown(self):
        self.run_node(kit() + self.BAR + r'''
tabTo(split); line.hidden = true; select.setAttribute("aria-pressed", "false");
bar.refresh();
assert.deepEqual(stops(), [select]);
''')


class HoverableCardTests(NodeCase):
    def test_the_pointer_can_move_onto_the_card(self):
        self.run_node(kit() + CARDS + r'''
over(save); tick(300);
out(save, card()); assert.ok(open(), "on its way to the card");
dispatch(card(), "pointerout", {relatedTarget: card().children[0]}); assert.ok(open(), "inside the card");
dispatch(card(), "pointerout", {relatedTarget: save}); assert.ok(open(), "back on its command");
dispatch(card(), "pointerout", {relatedTarget: null}); assert.ok(!open());
over(save); tick(300); assert.equal(card().style.pointerEvents, "");
assert.ok(dispatch(card(), "mousedown").defaultPrevented, "a press on the card leaves focus where it is");
dispatch(card(), "pointerdown"); assert.ok(!open(), "and puts it away");
''')

    def test_a_card_the_keyboard_opened_is_never_in_the_pointers_way(self):
        self.run_node(kit() + CARDS + r'''
tabTo(save); assert.ok(open());
assert.equal(card().style.pointerEvents, "none");                           // the press lands on what is under it
dispatch(add(make("div")), "pointerdown"); assert.ok(!open());
over(move); tick(300); assert.equal(card().style.pointerEvents, "");
''')


class PrimaryActionTests(NodeCase):
    # A workspace page's header is .ws-header: its usage badge has to set the grammar too.
    PRIMARY = r'''
const badge = make("span", "usage", {"data-usage": "one-time"});
add(make("header", "ws-header", {}, badge));
const button = add(make("button", "btn btn--primary", {}));
let expired = 0;
const primary = ui.primaryAction(button, {verb: "Copy", onExpire: () => expired++});
const seconds = n => { for (let i = 0; i < n; i++) tick(1000); };   // one countdown timer per second
'''

    def test_a_workspace_headers_badge_sets_the_grammar(self):
        self.run_node(kit() + self.PRIMARY + r'''
assert.equal(button.textContent, "Copy");
primary.markRun({status: "success"});
assert.equal(button.textContent, "Close (5)");
seconds(6); assert.equal(expired, 1);
''')

    def test_reset_takes_back_done_and_no_later_key_brings_it_again(self):
        self.run_node(kit() + self.PRIMARY + r'''
primary.markRun({status: "success"});
dispatch(document.body, "pointerdown");                       // cancels the countdown: Done
assert.equal(button.textContent, "Done");
primary.reset();
assert.equal(button.textContent, "Copy");
assert.ok(button.classList.contains("btn--primary") && !button.classList.contains("btn--success"));
button.textContent = "Copy 2 filters";
press("a", {}, document.body);                                 // the other once-only listener is gone
assert.equal(button.textContent, "Copy 2 filters");
seconds(20); assert.equal(expired, 0);
primary.markRun({status: "success"});                          // and a second run counts down again
assert.equal(button.textContent, "Close (5)");
''')

    def test_reset_stops_a_countdown_that_is_still_running(self):
        self.run_node(kit() + self.PRIMARY + r'''
primary.markRun({status: "success"});
primary.reset();
seconds(20); assert.equal(expired, 0); assert.equal(button.textContent, "Copy");
''')

    def test_a_scroll_keeps_the_window_like_a_click_or_key(self):
        for gesture in ("wheel", "touchstart"):
            with self.subTest(gesture=gesture):
                self.run_node(kit() + self.PRIMARY + r'''
primary.markRun({status: "success"});
dispatch(document.body, GESTURE);
assert.equal(button.textContent, "Done");
seconds(20); assert.equal(expired, 0);
'''.replace("GESTURE", repr(gesture)))

    def test_the_countdown_is_said_once_and_does_not_replace_what_the_page_says(self):
        self.run_node(kit() + self.PRIMARY + r'''
const said = () => document.querySelectorAll("[aria-live]").map(region => region.textContent).filter(Boolean).sort();
assert.equal(document.querySelectorAll("[aria-live]").length, 1, "the countdown's region waits, empty, from the start");
assert.deepEqual(said(), []);
ui.announce("Copied.");
primary.markRun({status: "success"});
assert.deepEqual(said(), ["Closes in 5 seconds. Press Tab to keep it open.", "Copied."]);
seconds(3);
assert.equal(button.textContent, "Close (2)");
assert.deepEqual(said(), ["Closes in 5 seconds. Press Tab to keep it open.", "Copied."], "not once a second");
primary.reset();
assert.deepEqual(said(), ["Copied."]);
''')


class KitSurfaceTests(unittest.TestCase):
    def test_every_class_the_script_gives_is_styled(self):
        for name in PROFILES:
            with self.subTest(profile=name):
                files = assets(name)
                css = files["tool.css"] + files["workspace.css"]
                given = set(re.findall(r"\bws-(?:menu|card|search|reveal|cmd|dialog)[\w-]*", files["tool-ui.js"]))
                # ws-cmd is the tool's own command button; the kit only refuses its click.
                given -= {"ws-cmd"}
                self.assertGreater(len(given), 12)
                self.assertEqual({c for c in given if not re.search(r"\." + re.escape(c) + r"(?![\w-])", css)}, set())

    def test_the_kit_names_no_firm(self):
        for name in PROFILES:
            for file in ("tool-ui.js", "workspace.css"):
                with self.subTest(profile=name, file=file):
                    self.assertNotRegex(assets(name)[file], r"(?i)rockwell|rgdt|\brg\b|\brg-|data-rg")


if __name__ == "__main__":
    unittest.main()
