# SPDX-License-Identifier: MIT
"""Legend Labels in a legend that people work in: random edits between random runs, on the stand-in for Revit, and what has to be so after
each run. It says which seed failed, and ``python -m tests.test_legend_labels_random <seed>`` tells what happened in it."""

from __future__ import annotations

import random
import sys
import unittest

from tests.support import revit_labels as revit
from tests.support.legend_labels import loaded
from tests.test_tool_ports import profile

SEQUENCES, STEPS = 250, 14
NAMES = ["Type Mark", "Width", "Height", "Fire Rating", "Description", "Type Comments"]


class Legend:
    """A legend, somebody who works in it, and somebody who runs the tool."""

    def __init__(self, script, seed, tell=None):
        self.script, self.dice, self.tell = script, random.Random(seed), tell or (lambda words: None)
        self.doc = revit.project()
        self.view, self.words, self.in_place = self.doc.legend, {}, {}          # what somebody wrote, by the note that it is in, and the same in the very place of a label
        self.state = {"names": ["Type Mark", "Width"], "position": "Bottom Left"}
        self.apart, self.seen = 0, {}

    def notes(self, own=False):
        there = [each for each in self.view.shows if isinstance(each, revit.TextNote)]
        return [note for note in there if note.stored and self.script.reader.stamps.read(note)["own"]] if own else there

    def components(self):
        return [each for each in self.view.shows if isinstance(each, revit.LegendComponent)]

    def far(self):
        """A place that nothing else has: the steps are never the same."""
        self.apart += self.dice.uniform(50, 90)
        return self.apart, 200 + self.apart

    # -- what people do

    def edit(self):
        what = self.dice.choice([self.move_component, self.move_label, self.move_both, self.copy_both, self.copy_and_write, self.swap, self.say, self.delete_label, self.delete_component,
                                 self.duplicate, self.another_setting, self.another_setting, self.pin, self.larger_text, self.copy_beside, self.write_and_copy_both, self.copy_component,
                                 self.move_line, self.write_in_label, self.leaders, self.scale])
        what()

    def pick(self, found):
        return self.dice.choice(found) if found else None

    def label_of(self, component):
        """The notes that are the tool's for a component."""
        return [note for note in self.notes(own=True) if self.script.reader.stamps.read(note)["component"] == component.UniqueId]

    def move_component(self):
        component = self.pick(self.components())
        if component:
            self.tell(f"move component {component.Id.Value}")
            component.drag(*self.far())

    def move_label(self):
        label = self.label_of(self.pick(self.components())) if self.components() else []
        if label:
            way = self.dice.uniform(-1, 1), self.dice.uniform(-1, 1)
            self.tell(f"move label {[note.lines() for note in label]} by {way}")
            for note in label:
                note.drag(*way)

    def move_both(self):
        component = self.pick(self.components())
        if component:
            way, label = self.far(), self.label_of(component)
            self.tell(f"move component {component.Id.Value} with its label")
            for each in [component] + label:
                each.drag(*way)

    def copy_both(self):
        component = self.pick(self.components())
        if component:
            way, label = self.far(), self.label_of(component)
            self.tell(f"copy component {component.Id.Value} with its label {[note.lines() for note in label]}")
            for each in [component] + label:
                revit.copy_of(each, self.view, *way)
            if self.dice.random() < 0.5:
                self.swap(self.components()[-1])

    def copy_and_write(self):
        note = self.pick(self.notes(own=True))
        if note:
            copy = revit.copy_of(note, self.view, *self.far())
            copy._text = f"See A-{len(self.words) + 601}"
            self.words[copy.Id.Value] = copy._text
            self.tell(f"copy {note.lines()} and write {copy._text}")

    def copy_beside(self):
        """One line, which stays where it is as it is."""
        note = self.pick(self.notes(own=True))
        if note:
            way = self.dice.uniform(-6, 6), self.dice.uniform(-6, 6)
            self.tell(f"copy {note.lines()} by {way}")
            revit.copy_of(note, self.view, *way)

    def write_and_copy_both(self):
        """Then nobody can tell whether the words in the copy are meant for the component beside it. Sometimes that becomes another type of the same size."""
        component = self.pick([each for each in self.components() if self.label_of(each)])
        if component:
            way, label = self.far(), self.label_of(component)
            note = self.dice.choice(label)
            note._text = f"See B-{len(self.in_place) + 1}"
            self.tell(f"write {note._text} in a label of {component.Id.Value}, and copy both")
            copies = [revit.copy_of(each, self.view, *way) for each in [component] + label]
            self.in_place.update((copy.Id.Value, copy._text) for copy in copies[1:] if copy._text == note._text)
            if self.dice.random() < 0.5:
                copies[0].kind = self.dice.choice(self.kinds())

    def copy_component(self):
        component = self.pick(self.components())
        if component:
            self.tell(f"copy component {component.Id.Value} alone")
            revit.copy_of(component, self.view, *self.far())

    def move_line(self):
        note = self.pick(self.notes(own=True))
        if note:
            way = self.dice.uniform(-2, 2), self.dice.uniform(-2, 2)
            self.tell(f"move {note.lines()} by {way}")
            note.drag(*way)

    def write_in_label(self):
        note = self.pick(self.notes(own=True))
        if note:
            note._text += " (verify)"
            self.tell(f"write {note.lines()}")

    def leaders(self):
        note = self.pick(self.notes(own=True))
        if note:
            note.LeaderCount = self.dice.randint(0, 2)
            self.tell(f"{note.LeaderCount} leaders on {note.lines()}")

    def scale(self):
        self.view._scale = self.dice.choice([24, 48, 96])
        self.tell(f"1:{self.view.Scale}")

    def kinds(self):
        return sorted([each for each in self.doc.all() if isinstance(each, revit.FamilyType)], key=lambda kind: kind.Id.Value)

    def swap(self, component=None):
        component = component or self.pick(self.components())
        if component:
            component.kind = self.dice.choice(self.kinds())
            wide, high = self.dice.uniform(1, 9), self.dice.uniform(1, 9)
            left, bottom = component.box[:2]
            component.box = left, bottom, left + wide, bottom + high
            self.tell(f"swap component {component.Id.Value} for {component.kind._name}, {wide:.1f} x {high:.1f}")

    def say(self):
        kind = self.pick([each for each in self.doc.all() if isinstance(each, revit.FamilyType)])
        name = self.dice.choice([name for name, _ in kind.says])
        value = self.dice.choice(["", None, f"V{self.dice.randint(1, 99)}", f"a{self.dice.randint(1, 9)}\r\nb"])
        self.tell(f"{kind._name}: {name} = {value!r}")
        kind.say(name, value)

    def delete_label(self):
        note = self.pick(self.notes(own=True))
        if note:
            self.tell(f"delete note {note.lines()}")
            self.doc.elements.pop(note.Id.Value)

    def delete_component(self):
        component = self.pick(self.components())
        if component and len(self.components()) > 2:
            self.tell(f"delete component {component.Id.Value}")
            self.doc.elements.pop(component.Id.Value)

    def duplicate(self):
        old = self.notes()
        self.view = revit.duplicate(self.view, f"Copy {self.doc.last_id}")
        for note, copy in zip(old, self.notes()):
            if note.Id.Value in self.words:
                self.words[copy.Id.Value] = self.words[note.Id.Value]
        self.in_place = {}          # there it is the label of its component, and what the tool replaces it says
        self.tell("duplicate the legend and go on in the copy")

    def pin(self):
        note = self.pick(self.notes(own=True))
        if note:
            note.Pinned = not note.Pinned
            self.tell(f"pinned {note.lines()}: {note.Pinned}")

    def larger_text(self):
        kind = self.pick([each for each in self.doc.all() if isinstance(each, revit.TextNoteType)])
        kind.size = self.dice.choice([0.0625, 0.09375, 0.125]) / 12
        self.tell(f"{kind._name} is {kind.size * 12}\" now")

    def another_setting(self):
        names = self.dice.sample(NAMES, self.dice.randint(1, 4))
        kinds = [each.UniqueId for each in self.doc.all() if isinstance(each, revit.TextNoteType)]
        self.state = {"names": names, "position": self.dice.choice(self.script.rules.POSITIONS), "with_names": self.dice.random() < 0.3,
                      "style": self.dice.choice(kinds), "styles": {name: self.dice.choice(kinds) for name in names} if self.dice.random() < 0.5 else None}
        self.tell(f"settings {names}, {self.state['position']}, styles {self.state['styles'] is not None}")

    # -- the run, and what has to be so

    def run(self):
        snapshot = self.script.reader.look(self.doc, self.view)
        plan = self.script.plans.build(snapshot, self.state)
        said = [(row["label"], row["status"], row["why"]) for row in plan["rows"]]
        for _, status, _ in said:
            self.seen[status] = self.seen.get(status, 0) + 1
        self.tell(f"run: {said}, old {[each['text'] for each in plan['old']]}, strays {plan['strays']}")
        if plan["primary"]["enabled"]:
            done = self.script.writer.run(self.doc, self.view, snapshot, plan)
            assert (done["status"], done["problems"]) == ("success", []), done
        self.check()

    def check(self):
        snapshot = self.script.reader.look(self.doc, self.view)
        plan = self.script.plans.build(snapshot, self.state)
        states = [row["status"] for row in plan["rows"]]
        assert not {"new", "update"} & set(states), ("a second run would have something to do", states)
        there = {note.Id.Value: note._text for note in self.notes()}
        for number, words in list(self.words.items()) + list(self.in_place.items()):
            assert number in self.doc.elements and self.doc.elements[number]._text == words, ("somebody's text is gone or changed", words)
        for row, component in zip(plan["rows"], snapshot["components"]):
            element = self.doc.GetElement(component["uid"])
            label = self.label_of(element)
            if row["status"] == "held":
                continue
            values = {name: self.script.rules.tidy(value[0] if isinstance(value, tuple) else value) for name, value in element.kind.says}
            lines = [(name, values[name] or "—") for name in self.state["names"] if name in values]
            wanted = [f"{name}: {text}" if self.state.get("with_names") else text for name, text in lines]
            if not any(name in (each["values"] or {}) for each in snapshot["components"] for name in self.state["names"]):
                continue                    # parameters that nothing here has are no reason to remove a label
            if all(text == "—" for _, text in lines):
                assert not label or any(note.Pinned for note in label), ("a label that says nothing true", [note.lines() for note in label])
                continue
            order = sorted(label, key=lambda note: -note._coord.Y)
            says = "\n".join(self.script.rules.tidy(note.Text) for note in order)
            moved = any(abs(each) > 1e-6 for note in label for each in self.script.reader.stamps.read(note)["record"]["by_hand"]) or any(note.Pinned for note in label)
            assert says == self.script.rules.tidy("\n".join(self.script.rules.tidy(each) for each in wanted)) or moved and sorted(says.split("\n")) == sorted("\n".join(wanted).split("\n")), (
                "a label says something else", component["label"], says, wanted)
            if not moved:
                left, bottom, right, top = element.box
                low, high = min(note._coord.Y - note.Height * self.view.Scale for note in order), order[0]._coord.Y
                gap = 0.02 * self.view.Scale
                near = low - top if self.state["position"].startswith("Top") else bottom - high
                assert abs(near - gap) < 1e-3, ("a label isn't beside its component", component["label"], near)
                for above, below in zip(order, order[1:]):
                    assert abs(above._coord.Y - above.Height * self.view.Scale - below._coord.Y) < 1e-3, "lines that lie on each other, or apart"
        owned = [note for component in self.components() for note in self.label_of(component)]
        places = sorted((round(note._coord.X, 2), round(note._coord.Y, 2)) for note in owned)
        assert len(set(places)) == len(places), "two notes in one place"
        assert there


class RandomTests(unittest.TestCase):
    def test_a_legend_that_people_work_in(self):
        seen = {}
        with loaded(profile("bimxbert"), revit.project()) as script:
            for seed in range(SEQUENCES):
                with self.subTest(seed=seed):
                    for status, times in play(script, seed).items():
                        seen[status] = seen.get(status, 0) + times
        self.assertTrue(all(seen.get(status, 0) >= SEQUENCES for status in ("new", "update", "same", "none", "held")), f"it has to try everything: {seen}")


def play(script, seed, tell=None):
    legend = Legend(script, seed, tell)
    legend.run()
    for _ in range(STEPS):
        for _ in range(legend.dice.randint(1, 3)):
            legend.edit()
        legend.run()
    return legend.seen


if __name__ == "__main__":
    with loaded(profile("bimxbert"), revit.project()) as script:
        play(script, int(sys.argv[1]), print)
