# SPDX-License-Identifier: MIT
"""Level tools: what a level is called, which floor it belongs to, and what becomes of the ones that were picked."""

from __future__ import annotations

import sys
import types
import unittest

from formwork_engine.adapters.level_tools import LEVEL_PAIR
from formwork_engine.adapters.tool_port import render_template, template_values
from tests.test_tool_ports import profile


def load(name: str, **known) -> types.ModuleType:
    module = types.ModuleType(name)
    source = render_template(LEVEL_PAIR, name + ".py", template_values(profile("bimxbert"), LEVEL_PAIR))
    before = {key: sys.modules.get(key) for key in known}
    sys.modules.update(known)
    try:
        exec(compile(source, name + ".py", "exec"), module.__dict__)
    finally:
        for key, value in before.items():
            sys.modules.pop(key) if value is None else sys.modules.__setitem__(key, value)
    return module


names = load("names")
plan = load("plan", bimxbert_levels_names=names)
FINISH, SLAB = names.FINISH, names.SLAB
FIRM = {"finish_name": "{floor} FFL", "slab_name": "{floor} TOS"}
NAMES = names.Names(FIRM, FIRM)


def named(finish: str, slab: str):
    return names.Names({"finish_name": finish, "slab_name": slab}, FIRM)


class NameTests(unittest.TestCase):
    def test_which_level_of_which_floor(self) -> None:
        for name, role, floor in (
                ("Level 2 FFL", FINISH, "Level 2"), ("Level 2 TOS", SLAB, "Level 2"), ("Level 2", None, "Level 2"), ("LEVEL 2 F.F.L.", FINISH, "LEVEL 2"), ("L2_ffl", FINISH, "L2"), ("Level 2 - T.O.S.", SLAB, "Level 2"),
                ("Level 2 (TOS)", SLAB, "Level 2"), ("L2 T.O. SLAB", SLAB, "L2"), ("2nd Floor T.O. Structure", SLAB, "2nd Floor"), ("2nd Floor TO STRUCT", SLAB, "2nd Floor"), ("B1 SSL", SLAB, "B1"), ("Roof FIN FLR", FINISH, "Roof"),
                ("Level 2 FF", FINISH, "Level 2"), ("Level 2–FFL", FINISH, "Level 2"), ("FFL", FINISH, ""), ("TOS", SLAB, ""), ("", None, ""), (None, None, ""), ("Muffin", None, "Muffin"), ("Coffin", None, "Coffin"), ("Level 2 TOSCA", None, "Level 2 TOSCA"),
                ("  Level 2  FFL ", FINISH, "Level 2"), ("FFL Level 2", None, "FFL Level 2"), ("Étage 2 FFL", FINISH, "Étage 2")):
            self.assertEqual(NAMES.split(name), (role, floor), name)

    def test_names_of_the_firms_own(self) -> None:
        before = named("FFL {floor}", "SSL {floor}")
        self.assertEqual([before.split(name) for name in ("FFL Level 2", "ssl Level 2", "Level 2 TOS", "FFL")], [(FINISH, "Level 2"), (SLAB, "Level 2"), (SLAB, "Level 2"), (FINISH, "")])
        self.assertEqual(before.name_for("Level 2", SLAB), "SSL Level 2")
        rockwell = named("{floor} FFL", "{floor} TOS (HOST WALLS & DOORS)")
        self.assertEqual(rockwell.split("Level 2 TOS (Host Walls & Doors)"), (SLAB, "Level 2"))
        self.assertEqual(rockwell.split("Level 2 TOS"), (SLAB, "Level 2"), "the firm's own from before the project had others")
        self.assertEqual(rockwell.name_for("Level 2", SLAB), "Level 2 TOS (HOST WALLS & DOORS)")
        german = names.Names({"finish_name": "{floor} FIN", "slab_name": "{floor} SSL"}, {"finish_name": "{floor} Fertig", "slab_name": "{floor} Rohbau"})
        self.assertEqual([german.split(name) for name in ("EG Fertig", "EG Rohbau", "EG FIN")], [(FINISH, "EG"), (SLAB, "EG"), (FINISH, "EG")], "what was there before the project chose others")
        self.assertEqual(named("L{floor}L", "S{floor}S").split("L"), (None, "L"), "nothing is left for the floor")

    def test_a_name_that_is_part_of_the_other(self) -> None:
        for finish, slab in (("{floor} Level", "{floor} Slab Level"), ("{floor} Slab Level", "{floor} Level")):
            both = named(finish, slab)
            for role in names.ROLES:
                self.assertEqual(both.split(both.name_for("2", role)), (role, "2"))

    def test_letters_that_touch(self) -> None:
        touching = named("{floor}F", "S{floor}")
        self.assertEqual([touching.split(name) for name in ("2F", "ROOF", "S2", "STAIR", "Level 2F")], [(FINISH, "2"), (None, "ROOF"), (SLAB, "2"), (None, "STAIR"), (FINISH, "Level 2")])

    def test_what_somebody_types(self) -> None:
        for text, floor in (("Level 2", "Level 2"), (" Level 2 ", "Level 2"), ("Level 2 FFL", "Level 2"), ("Level 2 TOS_", "Level 2"), ("Level 2 -", "Level 2"), ("FFL", ""), ("", ""), (None, ""), ("--", "")):
            self.assertEqual(NAMES.floor_typed(text), floor)

    def test_a_name_is_read_as_it_was_made(self) -> None:
        for finish, slab in (("{floor} FFL", "{floor} TOS"), ("{floor}_finish", "{floor}_slab"), ("FFL - {floor}", "TOS - {floor}"), ("Fertigfußboden {floor}", "Rohbau {floor}"), ("{floor} 完成面", "{floor} 结构面")):
            both = named(finish, slab)
            for floor in ("Level 2", "02", "Roof", "B1 Mezzanine", "Étage 3"):
                for role in names.ROLES:
                    self.assertEqual(both.split(both.name_for(floor, role)), (role, floor))


def level(id, name, z, links=(), kind=1):
    return plan.Level(id, name, z, links, kind)


def say(feet):
    return "{:g}'".format(round(feet, 3))


def floors(picked, levels, role=SLAB, distance=0.5):
    return plan.floors(picked, role, distance, levels, NAMES, say)


class HeadTests(unittest.TestCase):
    TYPES = [(1, "Circle Head", 0), (2, "AFF Head", 0), (3, "TOS Head", 0), (4, "TOS Head - Survey", 1)]

    def test_the_one_with_the_word(self) -> None:
        self.assertEqual(plan.head_for(self.TYPES, "aff", 0), (2, ""))
        self.assertEqual((plan.head_for(self.TYPES, "TOS", 0), plan.head_for(self.TYPES, "TOS", 1)), ((3, ""), (4, "")), "of two, the one that measures from the same place")
        self.assertEqual(plan.head_for(self.TYPES, "TOS", None), (None, "2 level heads have TOS in their name (TOS Head, TOS Head - Survey), so the head stays as it is."))
        self.assertEqual(plan.head_for(self.TYPES, "SSL", 0), (None, "This project has no level head with SSL in its name, so the head stays as it is."))


class LinkTests(unittest.TestCase):
    LINKED = [plan.Linked(7, 1, "LEVEL 1", 0), plan.Linked(7, 2, "LEVEL 1 MEZZ", 9), plan.Linked(7, 3, "LEVEL 2", 14), plan.Linked(7, 4, "LEVEL 10", 110), plan.Linked(8, 5, "LEVEL 2", 14)]

    def here(self, number, *levels):
        return [each.id for each in plan.here_for(self.LINKED[number], levels, self.LINKED, NAMES)]

    def test_the_level_here_that_stands_for_a_linked_one(self) -> None:
        self.assertEqual(self.here(2, level(1, "Two", 14, [7]), level(2, "LEVEL 2", 14)), [1], "the one that monitors it")
        self.assertEqual(self.here(2, level(1, "A-LEVEL 2 TOS", 13, [7]), level(2, "LEVEL 20", 13, [7])), [1], "or that monitors the model and is called like it")
        self.assertEqual(self.here(0, level(1, "LEVEL 1 MEZZ TOS", 8, [7]), level(2, "LEVEL 1 TOS", 1, [7])), [2], "the mezzanine is another floor")
        self.assertEqual(self.here(2, level(1, "SUBLEVEL 2", 13, [7])), [], "whole words only")
        self.assertEqual(self.here(2, level(1, "LEVEL 2 LOBBY", 13, [7]), level(2, "LEVEL 2 TOS", 12, [7])), [2], "rather the one with just that name")
        self.assertEqual(self.here(0, level(1, "LEVEL 1 A", 9, [7])), [], "it is at the height of the mezzanine")
        self.assertEqual(self.here(2, level(1, "Level 2 TOS", 14)), [1], "or the same floor at the same height")
        self.assertEqual(self.here(2, level(1, "Level 2 TOS", 15), level(2, "Level 3", 14)), [])
        self.assertEqual(self.here(2, level(1, "Two", 14, [7]), level(2, "Zwei", 14, [7])), [1, 2], "nobody can tell")
        self.assertEqual(plan.here_for(plan.Linked(7, 9, " ", 3), [level(1, "a", 5, [7])], [], NAMES), [])

    def test_the_linked_level_that_one_here_monitors(self) -> None:
        self.assertEqual(plan.linked_for(level(1, "Two", 14, [7]), self.LINKED, NAMES).id, 3)
        self.assertEqual(plan.linked_for(level(1, "LEVEL 2 TOS", 13, [7]), self.LINKED, NAMES).id, 3)
        self.assertIsNone(plan.linked_for(level(1, "LEVEL 2", 14), self.LINKED, NAMES), "it monitors none")
        self.assertIsNone(plan.linked_for(level(1, "LEVEL 2", 14, [7, 8]), self.LINKED, NAMES), "both could be it")

    def test_letters_that_mean_something_in_a_pattern(self) -> None:
        self.assertEqual(self.here(0), [])
        odd = plan.Linked(7, 9, "L(1) + é", 3)
        self.assertEqual([each.id for each in plan.here_for(odd, [level(1, "A L(1) + é TOS", 5, [7])], [odd], NAMES)], [1])


class FloorTests(unittest.TestCase):
    def one(self, picked, *others, **more):
        return floors([picked], [each for each in (picked,) if isinstance(each, plan.Level)] + list(others), **more)[0]

    def test_a_slab_gets_its_name_and_a_finish_above(self) -> None:
        made = self.one(level(1, "Level 2", 14))
        self.assertEqual((made.name, made.renames, made.partner_name, made.partner_z, made.makes_partner, made.why, made.notes), ("Level 2 TOS", True, "Level 2 FFL", 14.5, True, "", []))

    def test_a_finish_gets_a_slab_below(self) -> None:
        made = self.one(level(1, "Level 2 F.F.L.", 14), role=FINISH)
        self.assertEqual((made.name, made.partner_name, made.partner_z), ("Level 2 FFL", "Level 2 TOS", 13.5))

    def test_one_that_is_done_already(self) -> None:
        made = self.one(level(1, "Level 2 TOS", 14), level(2, "Level 2 FFL", 14.5))
        self.assertEqual((made.renames, made.partner.id, made.partner_renames, made.makes_partner, made.why), (False, 2, False, False, ""))

    def test_its_other_level_is_there_under_another_name(self) -> None:
        for name in ("LEVEL 2 F.F.L.", "level 2"):
            made = self.one(level(1, "Level 2 TOS", 14), level(2, name, 14.5))
            self.assertEqual((made.partner.id, made.partner_renames, made.makes_partner), (2, True, False), name)

    def test_its_other_level_is_somewhere_else(self) -> None:
        made = self.one(level(1, "Level 2", 14), level(2, "Level 2 FFL", 15))
        self.assertEqual((made.partner, made.makes_partner, made.renames, made.notes), (None, False, True, ["Its finish level Level 2 FFL is at 15' and not at 14.5'. It stays there."]))

    def test_one_with_the_floors_name_somewhere_else(self) -> None:
        made = self.one(level(1, "Level 2 TOS", 14), level(2, "level 2", 30))
        self.assertEqual((made.makes_partner, made.notes), (True, []), "nothing says that it is the finish")

    def test_two_that_could_be_it(self) -> None:
        made = self.one(level(1, "Level 2", 14), level(2, "Level 2 FFL", 14.5), level(3, "LEVEL 2 F.F.", 14.6))
        self.assertEqual((made.makes_partner, made.notes), (False, ["Level 2 FFL and LEVEL 2 F.F. could each be its finish level, so none is made."]))

    def test_another_level_is_where_it_would_go(self) -> None:
        made = self.one(level(1, "Level 2", 14), level(2, "Terrace", 14.5005))
        self.assertEqual((made.makes_partner, made.renames, made.notes), (False, True, ["Terrace is where its finish level would go (14.5'), so none is made."]))

    def test_what_nothing_is_done_for(self) -> None:
        for picked, others, why in (
                (level(1, "Level 2 FFL", 14), (), "By its name this is a finish level, and not a slab level."), (level(1, "TOS", 14), (), "Its name doesn't say which floor it is."), (level(1, "", 14), (), "Its name doesn't say which floor it is."),
                (level(1, "Level 2", 14), (level(2, "LEVEL 2 TOS", 3),), "There is a level Level 2 TOS already."), (plan.Linked(7, 1, "LEVEL 9", 14), (level(2, "Terrace", 14),), "Terrace is at this height already (14'). Select that one instead.")):
            made = self.one(picked, *others)
            self.assertEqual((made.why, made.makes_partner, made.partner), (why, False, None))

    def test_two_with_the_same_name(self) -> None:
        one, two = level(1, "Level 2", 14), level(2, "LEVEL 2 slab TOS", 30)
        made = floors([one, level(3, "Level 2 ", 20)], [one, two])
        self.assertEqual([each.why for each in made], ["", "Another floor in this list gets the name Level 2 TOS."])

    def test_a_linked_level_gets_a_copy_here(self) -> None:
        made = self.one(plan.Linked(7, 1, "LEVEL 9", 100))
        self.assertEqual((made.source, made.name, made.renames, made.partner_name, made.makes_partner), (None, "LEVEL 9 TOS", False, "LEVEL 9 FFL", True))

    def test_what_this_run_makes_counts_too(self) -> None:
        low, high = level(1, "Level 2", 14), level(2, "Level 2 Raised", 14.5)
        made = floors([low, high], [low, high])
        self.assertEqual((made[0].notes, made[1].makes_partner), (["Level 2 Raised is where its finish level would go (14.5'), so none is made."], True))
        made = floors([plan.Linked(7, 1, "A", 1), plan.Linked(7, 2, "B", 1), plan.Linked(7, 3, "C", 1.5), plan.Linked(7, 4, "D", 0.5)], [])
        self.assertEqual([each.why for each in made], ["", "A TOS will be at this height already (1').", "A FFL will be at this height already (1.5').", ""])
        self.assertEqual((made[3].makes_partner, made[3].notes), (False, ["A TOS will be where its finish level would go (1'), so none is made."]))


class PairTests(unittest.TestCase):
    LEVELS = [level(1, "Level 1", 0), level(2, "Level 3 TOS", 26)]

    def pair(self, floor, z):
        made = plan.pair(floor, z, 0.5, self.LEVELS, NAMES, say)
        return made["names"], made["heights"], made["why"]

    def test_a_new_pair(self) -> None:
        self.assertEqual(self.pair("Level 2 TOS", 14), (("Level 2 FFL", "Level 2 TOS"), (14, 13.5), ""))
        self.assertEqual(self.pair("Level 2", None), (("Level 2 FFL", "Level 2 TOS"), (None, None), ""), "the names are there before the height")

    def test_what_is_in_the_way(self) -> None:
        self.assertEqual(self.pair(" ", 14)[2], "Type the name of the floor, such as Level 2.")
        self.assertEqual(self.pair("level 3", 14)[2], "There is a level Level 3 TOS already.")
        self.assertEqual((self.pair("Level 2", 0)[2], self.pair("Level 2", 0.5)[2]), ("Level 1 is at 0' already.",) * 2)


class ViewTests(unittest.TestCase):
    def views(self, *views):
        return plan.view_names([(number, *view) for number, view in enumerate(views)], {5: ("Level 2", "Level 2 TOS"), 6: ("B1", "b1")})

    def test_views_that_are_called_like_their_level(self) -> None:
        self.assertEqual(self.views(("Level 2", "FloorPlan", 5, True, None), ("LEVEL 2", "CeilingPlan", 5, True, None), ("Level 2 Finishes", "FloorPlan", 5, True, None), ("Level 2", "EngineeringPlan", 9, True, None), ("B1", "FloorPlan", 6, True, None)),
                         ([(0, "Level 2 TOS"), (1, "Level 2 TOS"), (4, "b1")], []))

    def test_views_that_keep_their_name(self) -> None:
        self.assertEqual(self.views(("Level 2", "FloorPlan", 5, False, None)), ([], []))
        self.assertEqual(self.views(("Level 2", "FloorPlan", 5, True, None), ("level 2 tos", "FloorPlan", 9, True, None)), ([], ["The view Level 2 keeps its name, because there is one called Level 2 TOS already."]))
        self.assertEqual(self.views(("Level 2", "FloorPlan", 5, True, None), ("LEVEL 2", "FloorPlan", 5, True, None))[0], [(0, "Level 2 TOS")], "only one of them can have it")
        self.assertEqual(self.views(("Level 2", "AreaPlan", 5, True, 1), ("Level 2", "AreaPlan", 5, True, 2))[0], [(0, "Level 2 TOS"), (1, "Level 2 TOS")], "in two area schemes they can be called the same")


if __name__ == "__main__":
    unittest.main()
