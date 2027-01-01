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
                ("  Level 2  FFL ", FINISH, "Level 2"), ("_Level 2 TOS", SLAB, "_Level 2"), ("FFL Level 2", FINISH, "Level 2"), ("T.O.S. 2", SLAB, "2"), ("F.F.L. - Level 2", FINISH, "Level 2"), ("(TOS) Level 2", SLAB, "Level 2"),
                ("FFL-01", FINISH, "01"), ("FFL -1", FINISH, "-1"), ("TOS - -1", SLAB, "-1"), ("TOP OF SLAB - L2", SLAB, "L2"), ("L2 Finished Floor", FINISH, "L2"), ("L2 FIN. FLOOR", FINISH, "L2"), ("Level 2 Slab", SLAB, "Level 2"),
                ("FFL Level 2 F.F.L.", FINISH, "Level 2"), ("Slab on Grade", None, "Slab on Grade"), ("Finish Gallery", None, "Finish Gallery"), ("FF&E Level", None, "FF&E Level"), ("Tosca", None, "Tosca"),
                ("FFL Level 2 SSL", None, ""), ("FFL Level 2 TOS", None, ""), ("TOS Level 2 FFL", None, ""), ("T.O.S. 2 TOS", SLAB, "2"), ("Étage 2 FFL", FINISH, "Étage 2")):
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

    def test_a_project_that_uses_the_firms_words_for_the_other_level(self) -> None:
        for finish, slab in (("{floor} TOS", "{floor} FFL"), ("{floor} Finish", "{floor} FFL"), ("{floor} tos", "{floor} Rough")):
            both = named(finish, slab)
            self.assertEqual([both.role_of(both.name_for("Level 2", role)) for role in names.ROLES], list(names.ROLES), (finish, slab))

    def test_floors_below_zero(self) -> None:
        for name, role, floor in (("-1 TOS", SLAB, "-1"), ("-1", None, "-1"), ("\u20131 FFL", FINISH, "\u20131"), ("-1 - TOS", SLAB, "-1")):
            self.assertEqual(NAMES.split(name), (role, floor))
        before = named("FFL {floor}", "TOS - {floor}")
        self.assertEqual([before.split(name) for name in ("FFL -1", "TOS - -1", "TOS - 1", "FFL - Level 2")], [(FINISH, "-1"), (SLAB, "-1"), (SLAB, "1"), (FINISH, "Level 2")])
        self.assertEqual([NAMES.floor_typed(text) for text in ("-1", " -1 TOS", "- Level 2", "\u20132")], ["-1", "-1", "Level 2", "\u20132"])
        made = floors([level(1, "-1 TOS", -10)], [level(1, "-1 TOS", -10), level(2, "1", -9.5)])[0]
        self.assertEqual((made.name, made.partner_name, made.partner), ("-1 TOS", "-1 FFL", None), "the 1 is another floor")

    def test_a_name_that_is_part_of_the_other(self) -> None:
        for finish, slab in (("{floor} Level", "{floor} Slab Level"), ("{floor} Slab Level", "{floor} Level")):
            both = named(finish, slab)
            for role in names.ROLES:
                self.assertEqual(both.split(both.name_for("2", role)), (role, "2"))

    def test_letters_that_touch(self) -> None:
        touching = named("{floor}F", "S{floor}")
        self.assertEqual([touching.split(name) for name in ("2F", "ROOF", "S2", "STAIR", "Level 2F")], [(FINISH, "2"), (None, "ROOF"), (SLAB, "2"), (None, "STAIR"), (FINISH, "Level 2")])
        digits = named("{floor}1", "9{floor}")
        self.assertEqual([digits.split(name) for name in ("LEVEL 11", "ROOF1", "92", "9Roof")], [(None, "LEVEL 11"), (FINISH, "ROOF"), (None, "92"), (SLAB, "Roof")])
        self.assertEqual([touching.reads_back(floor, FINISH) for floor in ("2", "Roof")], [True, False])

    def test_what_somebody_types(self) -> None:
        for text, floor in (("Level 2", "Level 2"), (" Level 2 ", "Level 2"), ("-Level 2", "Level 2"), ("(-)", ""), ("Level 2 FFL", "Level 2"), ("Level 2 TOS_", "Level 2"), ("Level 2 -", "Level 2"), ("FFL", ""), ("", ""), (None, ""), ("--", "")):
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


def floors(picked, levels, role=SLAB, distance=0.5, linked=(), names=NAMES):
    """``linked`` are the other levels in linked models: those that are picked are there, too."""
    return plan.floors(picked, role, distance, levels, [each for each in picked if isinstance(each, plan.Linked)] + list(linked), names, say)


class HeadTests(unittest.TestCase):
    TYPES = [(1, "Circle Head", 0), (2, "AFF Head", 0), (3, "TOS Head", 0), (4, "TOS Head - Survey", 1)]

    def test_the_one_with_the_word(self) -> None:
        self.assertEqual(plan.head_for(self.TYPES, "aff", 0), (2, ""))
        self.assertEqual((plan.head_for(self.TYPES, "TOS", 0), plan.head_for(self.TYPES, "TOS", 1)), ((3, ""), (4, "")), "of two, the one that measures from the same place")
        self.assertEqual(plan.head_for(self.TYPES, "TOS", None), (None, "2 level heads have TOS in their name (TOS Head, TOS Head - Survey), so none of them is used."))
        self.assertEqual(plan.head_for(self.TYPES, "SSL", 0), (None, ""))
        self.assertEqual([plan.no_head(self.TYPES, words) for words in (["SSL", "tos", "SSL", "Fin"], ["AFF", "TOS"], [])],
                         ["This project has no level head with SSL or Fin in its name, so the levels keep the heads that they have.", "", ""])
        self.assertEqual(plan.no_head(self.TYPES, ["SSL"], "Level 2"), "This project has no level head with SSL in its name, so the new levels get the head of Level 2.")

    def test_one_that_measures_from_another_point(self) -> None:
        self.assertEqual(plan.head_for(self.TYPES, "AFF", 1), (None, "The level head AFF Head measures from another point, so it isn't used."), "it would show another number")
        self.assertEqual(plan.head_for(self.TYPES, "AFF", 1, True), (2, ""), "a new level has shown none yet")
        self.assertEqual(plan.head_for(self.TYPES, "AFF", None), (2, ""))


class LinkTests(unittest.TestCase):
    LINKED = [plan.Linked(7, 1, "LEVEL 1", 0), plan.Linked(7, 2, "LEVEL 1 MEZZ", 9), plan.Linked(7, 3, "LEVEL 2", 14), plan.Linked(7, 4, "LEVEL 10", 110), plan.Linked(8, 5, "LEVEL 2", 14)]

    def here(self, number, *levels):
        found, why = plan.here_for(self.LINKED[number] if isinstance(number, int) else number, SLAB, levels, self.LINKED, NAMES, say)
        return why or (found.id if found is not None else None)

    def test_the_level_here_that_stands_for_a_linked_one(self) -> None:
        self.assertEqual(self.here(2, level(1, "Two", 14, [7]), level(2, "LEVEL 2", 14)), 1, "the one that monitors that model, at the same height")
        self.assertEqual(self.here(2, level(1, "Level 2 TOS", 14)), 1, "or the same floor at the same height")
        self.assertEqual(self.here(2, level(1, "Level 2 TOS", 15), level(2, "Level 3", 14)), None)
        self.assertEqual(self.here(2, level(1, "Lobby", 14, [7]), level(2, "LEVEL 2 TOS", 14, [7])), 2, "of two, the one with the floor's name")
        self.assertEqual(self.here(2, level(1, "Lobby", 14, [8])), None, "it monitors another model")
        self.assertEqual(self.here(plan.Linked(7, 9, "TOS", 3), level(1, "FFL", 3)), None, "neither says which floor it is")
        theirs = [plan.Linked(7, 1, "LEVEL 2 TOS", 14), plan.Linked(7, 2, "LEVEL 2 FFL", 14.5)]
        self.assertEqual(plan.here_for(theirs[0], SLAB, [level(1, "Lobby", 14, [7]), level(2, "Level 2", 14, [7])], theirs, NAMES, say)[0].id, 2, "their finish of that floor is at another height")

    def test_when_nobody_can_tell(self) -> None:
        """Revit only says which model a level monitors."""
        self.assertEqual(self.here(2, level(1, "Two", 14, [7]), level(2, "Zwei", 14, [7])), "Nobody can tell which level here stands for it: Two, Zwei. Select the level here instead.")
        self.assertEqual(self.here(2, level(1, "Level 2", 14), level(2, "LEVEL 2 TOS", 14)), "Nobody can tell which level here stands for it: Level 2, LEVEL 2 TOS. Select the level here instead.")
        self.assertEqual(self.here(2, level(1, "Level 2", 14, [7]), level(2, "LEVEL 2 TOS", 14, [7])), "Nobody can tell which level here stands for it: Level 2, LEVEL 2 TOS. Select the level here instead.")
        theirs = [plan.Linked(7, 1, "LEVEL 2", 14), plan.Linked(7, 2, "LOBBY", 14)]
        self.assertEqual(plan.here_for(theirs[0], SLAB, [level(1, "Two", 14, [7])], theirs, NAMES, say)[1], "Nobody can tell which level here stands for it: Two. Select the level here instead.")
        here = [level(1, "Level 2", 14, [7])]
        self.assertEqual(plan.here_for(theirs[0], SLAB, here, theirs, NAMES, say)[0].id, 1)
        self.assertEqual(plan.here_for(theirs[1], SLAB, here, theirs, NAMES, say), (None, "Nobody can tell which level here stands for it: Level 2. Select the level here instead."))
        theirs.append(plan.Linked(7, 3, "level 2 tos", 14))
        self.assertEqual(plan.here_for(theirs[0], SLAB, here, theirs, NAMES, say)[0], None, "two of theirs have that floor at that height")

    def test_a_height_that_fits_by_chance(self) -> None:
        """A level that monitors the model can be at the height of another floor's, when one of the two has moved."""
        nobody = "Nobody can tell which level here stands for it: {}. Select the level here instead."
        self.assertEqual(self.here(2, level(1, "Level 1", 14, [7]), level(2, "Level 2", 14.5, [7])), nobody.format("Level 1, Level 2"), "another one here has its name")
        self.assertEqual(self.here(2, level(1, "Lobby", 14, [7]), level(2, "Level 2", 14.5, [7])), nobody.format("Lobby, Level 2"))
        self.assertEqual(self.here(2, level(1, "Level 1", 14, [7])), nobody.format("Level 1"), "the linked model has a Level 1 of its own")
        self.assertEqual(self.here(2, level(1, "Lobby", 14, [7]), level(2, "Level 2 FFL", 14.5, [7])), 1, "its finish level is no reason against it")
        self.assertEqual(self.here(2, level(1, "Lobby", 14, [7]), level(2, "Level 2", 14.5, [8])), 1, "nor one that monitors another model")

    def test_one_that_is_called_like_it_at_another_height(self) -> None:
        self.assertEqual(self.here(2, level(1, "A-LEVEL 2 TOS", 13, [7]), level(2, "LEVEL 20", 13, [7])), "A-LEVEL 2 TOS here is called like it and monitors that model, but is at 13' and not at 14'. Select the one here if that is the floor.")
        for number, found, why in (
                (0, [level(1, "LEVEL 1 MEZZ TOS", 8, [7]), level(2, "LEVEL 1 TOS", 1, [7])], "LEVEL 1 TOS here"), (2, [level(1, "SUBLEVEL 2", 13, [7])], None), (2, [level(1, "LEVEL 20", 13, [7])], None), (2, [level(1, "LEVEL 2 LOBBY", 13, [7]), level(2, "LEVEL 2 TOS", 12, [7])], "LEVEL 2 TOS here"),
                (0, [level(1, "LEVEL 1 A", 9, [7])], None), (plan.Linked(7, 9, " ", 3), [level(1, "a", 5, [7])], None), (plan.Linked(7, 9, "L(1) + é", 3), [level(1, "A L(1) + é TOS", 5, [7])], "A L(1) + é TOS here"), (0, [], None)):
            said = self.here(number, *found)
            self.assertEqual(said and said[:len(why or "")], why, found)

    def test_the_linked_level_that_one_here_monitors(self) -> None:
        self.assertEqual(plan.linked_for(level(1, "Two", 14, [7]), self.LINKED).id, 3)
        self.assertIsNone(plan.linked_for(level(1, "LEVEL 2 TOS", 13, [7]), self.LINKED), "a name alone doesn't say it")
        self.assertIsNone(plan.linked_for(level(1, "LEVEL 2", 14), self.LINKED), "it monitors none")
        self.assertIsNone(plan.linked_for(level(1, "LEVEL 2", 14, [7, 8]), self.LINKED), "both could be it")
        self.assertIsNone(plan.linked_for(level(1, "Two", 14, [9]), [plan.Linked(9, 1, "LEVEL 2", 14, False)]), "nothing can be copied from a tilted one")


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
                (level(1, "Level 2", 14), (level(2, "LEVEL 2 TOS", 3),), "By its name, LEVEL 2 TOS (3') is the slab level of this floor."), (level(1, "Level 2", 14), (level(2, "Level 2 SSL", 14.5),), "By its name, Level 2 SSL (14.5') is the slab level of this floor."),
                (plan.Linked(7, 1, "LEVEL 9", 14), (level(2, "Terrace", 14),), "Terrace is at this height already (14'). Select that one instead."),
                (plan.Linked(7, 1, "LEVEL 9 FFL", 14), (level(2, "Level 9", 14, [7]),), "By its name this is a finish level, and not a slab level."),
                (plan.Linked(7, 1, "LEVEL 9", 14), (level(2, "Level 9 FFL", 14, [7]),), "By its name, Level 9 FFL here is a finish level, and not a slab level."),
                (plan.Linked(7, 1, "LEVEL 9 TOS", 14), (level(2, "Level 9", 13.5, [7]),), "Level 9 (13.5') is a level of this floor already. Select that one instead."),
                (plan.Linked(7, 1, "FFL LEVEL 9", 14), (level(2, "Level 9", 14, [7]),), "By its name this is a finish level, and not a slab level."),
                (plan.Linked(7, 1, "LEVEL 9", 14, False), (), "The linked model with LEVEL 9 is tilted, so its levels can't be copied.")):
            made = self.one(picked, *others)
            self.assertEqual((made.why, made.makes_partner, made.partner), (why, False, None))

    def test_two_with_the_same_name(self) -> None:
        one, two = level(1, "Level 2", 14), level(2, "Level 2 ", 20)
        self.assertEqual([each.why for each in floors([one, two], [one, two])], ["", "Another floor in this list gets the name Level 2 TOS."])

    def test_a_name_that_is_taken_by_another_floor(self) -> None:
        """Level 2 is the firm's word for the finish of the floor Level, so to say."""
        odd = names.Names({"finish_name": "{floor} Top", "slab_name": "{floor} Base"}, {"finish_name": "{floor} Top", "slab_name": "{floor} Base"})
        made = floors([level(1, "Level 2", 14)], [level(1, "Level 2", 14), level(2, "Level 2  Base", 30)], names=odd)[0]
        self.assertEqual(made.why, "By its name, Level 2  Base (30') is the slab level of this floor.")

    def test_one_that_is_gone(self) -> None:
        self.assertEqual([each.why for each in floors([level(1, "Level 2", 14)], [])], ["It isn't there anymore, or its linked model isn't loaded."])

    def test_it_goes_by_what_is_there_now(self) -> None:
        made = floors([level(1, "Level 2", 14)], [level(1, "Level 5", 50)])[0]
        self.assertEqual((made.name, made.partner_z), ("Level 5 TOS", 50.5))

    def test_a_name_that_nobody_could_read_afterwards(self) -> None:
        touching = named("{floor}F", "{floor}S")
        made = floors([level(1, "Roof", 14), level(2, "2", 30)], [level(1, "Roof", 14), level(2, "2", 30)], names=touching)
        self.assertEqual([each.why for each in made], ["The finish level would be called RoofF, and nobody could tell that from its name. Change the names for this project.", ""])

    def test_a_linked_level_that_one_here_stands_for(self) -> None:
        here, linked = level(1, "Level 2", 14, [7]), plan.Linked(7, 3, "LEVEL 2", 14)
        made = floors([linked, here, here], [here])
        self.assertEqual([(each.source.id, each.name, each.notes) for each in made], [(1, "Level 2 TOS", ["LEVEL 2 in the linked model is Level 2 here."])], "one floor, also when both were picked")
        self.assertEqual(floors([linked], [level(1, "Level 2", 12, [7])])[0].why, "Level 2 here is called like it and monitors that model, but is at 12' and not at 14'. Select the one here if that is the floor.")

    def test_both_levels_of_a_floor_were_selected(self) -> None:
        slab, finish = level(1, "Level 2", 14), level(2, "Level 2 F.F.L.", 14.5)
        made = floors([slab, finish], [slab, finish])
        self.assertEqual([(each.source.id, each.partner.id, each.partner_renames, each.why, each.notes) for each in made], [(1, 2, True, "", ["Level 2 F.F.L. was selected, too. It is the finish level of this floor."])])
        slab.name, finish.name = "Level 2", "Level 2 FIN"
        made = floors([slab, finish], [slab, finish], role=FINISH)
        self.assertEqual([(each.source.id, each.name, each.partner.id, each.why) for each in made], [(2, "Level 2 FFL", 1, "")], "the one without a word is the slab, when the other one says finish")

    def test_a_linked_level_gets_a_copy_here(self) -> None:
        made = self.one(plan.Linked(7, 1, "LEVEL 9", 100))
        self.assertEqual((made.source, made.name, made.renames, made.partner_name, made.makes_partner), (None, "LEVEL 9 TOS", False, "LEVEL 9 FFL", True))
        made = self.one(plan.Linked(7, 1, "LEVEL 9", 100), level(2, "Level 9", 100.5))
        self.assertEqual((made.source, made.partner.id, made.partner_renames, made.makes_partner), (None, 2, True, False), "its other level is here")
        made = self.one(plan.Linked(7, 1, "LEVEL 9", 100), level(2, "Level 9 FFL", 106))
        self.assertEqual((made.why, made.name, made.makes_partner, made.notes), ("", "LEVEL 9 TOS", False, ["Its finish level Level 9 FFL is at 106' and not at 100.5'. It stays there."]))

    def test_what_this_run_makes_counts_too(self) -> None:
        low, high = level(1, "Level 2", 14), level(2, "Level 2 Raised", 14.5)
        made = floors([low, high], [low, high])
        self.assertEqual((made[0].notes, made[1].makes_partner), (["Level 2 Raised is where its finish level would go (14.5'), so none is made."], True))
        made = floors([plan.Linked(7, 1, "A", 1), plan.Linked(8, 2, "B", 1), plan.Linked(7, 3, "C", 1.5), plan.Linked(7, 4, "D", 0.5)], [])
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
        already = "This floor has a level {} already. To add its other one, use Add Finish Levels or Add Slab Levels."
        self.assertEqual(self.pair("level 3", 14)[2], already.format("Level 3 TOS"))
        self.assertEqual(self.pair("Level 1", 14)[2], already.format("Level 1"), "also when its name doesn't say which one it is")
        self.assertEqual(self.pair("-1", 14)[0], ("-1 FFL", "-1 TOS"))
        made = plan.pair("Roof", 50, 0.5, [], named("{floor}F", "{floor}S"), say)
        self.assertRegex(made["why"], "^The finish level would be called RoofF")
        self.assertEqual((self.pair("Level 2", 0)[2], self.pair("Level 2", 0.5)[2]), ("Level 1 is at 0' already.",) * 2)


class ViewTests(unittest.TestCase):
    def views(self, *views):
        return plan.view_names([(number, *view) for number, view in enumerate(views)], {5: ("Level 2", "Level 2 TOS"), 6: ("B1", "b1")})

    def test_views_that_are_called_like_their_level(self) -> None:
        self.assertEqual(self.views(("Level 2", "FloorPlan", 5, True, None), ("LEVEL 2", "CeilingPlan", 5, True, None), ("Level 2 Finishes", "FloorPlan", 5, True, None), ("Level 2", "EngineeringPlan", 9, True, None), ("B1", "FloorPlan", 6, True, None)),
                         ([(0, "Level 2 TOS", 5), (1, "Level 2 TOS", 5), (4, "b1", 6)], []))

    def test_views_that_keep_their_name(self) -> None:
        self.assertEqual(self.views(("Level 2", "FloorPlan", 5, False, None)), ([], []))
        self.assertEqual(self.views(("Level 2", "FloorPlan", 5, True, None), ("level 2 tos", "FloorPlan", 9, True, None)), ([], ["The view Level 2 keeps its name, because there is one called Level 2 TOS already."]))
        self.assertEqual(self.views(("Level 2", "FloorPlan", 5, True, None), ("LEVEL 2", "FloorPlan", 5, True, None))[0], [(0, "Level 2 TOS", 5)], "only one of them can have it")
        self.assertEqual(self.views(("Level 2", "AreaPlan", 5, True, 1), ("Level 2", "AreaPlan", 5, True, 2))[0], [(0, "Level 2 TOS", 5), (1, "Level 2 TOS", 5)], "in two area schemes they can be called the same")


if __name__ == "__main__":
    unittest.main()
