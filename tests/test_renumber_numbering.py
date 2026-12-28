"""Renumber Along Path's numbering rules, without Revit: number formats, which parameter each category
writes, and door numbers built from rooms. Adapted from the source tool's tests."""

from __future__ import annotations

import json
import types
import unittest

from formwork_engine.adapters.renumber_along_path import TOOL
from formwork_engine.adapters.tool_port import render_tool
from tests.test_tool_ports import profile

RENDERED = {f.path.rsplit("/", 1)[-1]: f.content
            for f in render_tool(profile("bimxbert"), TOOL).files if f.path.endswith(".py")}


def load(name):
    filename = "bimxbert_renumber_{}.py".format(name)
    module = types.ModuleType(filename[:-3])
    exec(compile(RENDERED[filename], filename, "exec"), module.__dict__)
    return module


categories, rooms = load("categories"), load("rooms")

MIXED = [{"category": "Doors", "id": 80}, {"category": "Rooms", "id": 92}, {"category": "Doors", "id": 68},
         {"category": "Rooms", "id": 95}, {"category": "Doors", "id": 53}]
GROUPS = [("Doors", [{"id": 80}, {"id": 68}, {"id": 53}, {"id": 65}]),
          ("Rooms", [{"id": 92}, {"id": 95}, {"id": 98}])]
DOOR_PARAMETERS = ["Mark", "Comments", "Finish"]
CANDIDATES = {"Doors": DOOR_PARAMETERS, "Rooms": ["Number", "Name"]}
DEFAULTS = {"start": 1, "prefix": "", "padding": 0}


def settings(groups, state=None, defaults=DEFAULTS, pulled_in=None):
    return categories.resolve_all_category_settings(groups, CANDIDATES, state, defaults, pulled_in=pulled_in)


class FormatTests(unittest.TestCase):
    def test_values_count_up_with_their_prefix_and_leading_zeros(self):
        self.assertEqual(categories.build_values(3, 9, "D", 2), ["D09", "D10", "D11"])
        self.assertEqual(categories.build_values(2, 1, None, 0), ["1", "2"])
        self.assertEqual(categories.build_values(1, 1, u"Möbel-", 2), [u"Möbel-01"])

    def test_a_number_held_by_an_untouched_target_is_stepped_over(self):
        self.assertEqual(categories.build_available_values(3, 1, reserved_values=["2"]), (["1", "3", "4"], ["2"]))

    def test_each_format_choice_shows_what_will_be_written(self):
        options = categories.format_options(1)
        self.assertEqual([(o["padding"], o["label"]) for o in options],
                         [(0, "1, 2, 3"), (2, "01, 02, 03"), (3, "001, 002, 003")])
        self.assertEqual([o["label"] for o in categories.format_options(5, "D")],
                         ["D5, D6, D7", "D05, D06, D07", "D005, D006, D007"])

    def test_widths_that_change_nothing_are_offered_once(self):
        self.assertEqual([(o["padding"], o["label"]) for o in categories.format_options(100)],
                         [(0, "100, 101, 102"), (4, "0100, 0101, 0102")])

    def test_there_is_always_a_real_choice_and_it_opens_unpadded(self):
        for start in (0, 1, 9, 10, 99, 100, 999, 1000):
            with self.subTest(start=start):
                options = categories.format_options(start)
                self.assertGreaterEqual(len(options), 2)
                self.assertEqual(options[0]["padding"], 0)


class CategoryTests(unittest.TestCase):
    def test_categories_keep_path_order_between_and_inside_groups(self):
        grouped = categories.group_records_by_category(MIXED)
        self.assertEqual([(name, [r["id"] for r in records]) for name, records in grouped],
                         [("Doors", [80, 68, 53]), ("Rooms", [92, 95])])
        self.assertEqual(categories.group_records_by_category([{"id": 1}]), [("", [{"id": 1}])])
        self.assertEqual(categories.group_records_by_category([]), [])

    def test_each_category_has_its_own_start_prefix_and_parameter(self):
        written, skipped = categories.plan_category_values(GROUPS, {
            "Doors": {"parameter": "Mark", "start": 1, "prefix": "D", "padding": 2},
            "Rooms": {"parameter": "Number", "start": 101}})
        self.assertEqual(skipped, [])
        self.assertEqual([(w["category"], w["parameter"], w["values"]) for w in written],
                         [("Doors", "Mark", ["D01", "D02", "D03", "D04"]), ("Rooms", "Number", ["101", "102", "103"])])
        self.assertEqual(written[0]["records"], GROUPS[0][1])

    def test_a_category_without_a_parameter_is_left_out_and_leaves_no_gaps(self):
        for rooms_setting in ({"parameter": None}, None):
            chosen = {"Doors": {"parameter": "Mark"}}
            if rooms_setting is not None:
                chosen["Rooms"] = rooms_setting
            with self.subTest(rooms=rooms_setting):
                written, skipped = categories.plan_category_values(GROUPS, chosen)
                self.assertEqual([w["values"] for w in written], [["1", "2", "3", "4"]])
                self.assertEqual(skipped, [{"category": "Rooms", "count": 3, "reason": "no parameter chosen"}])
        written, skipped = categories.plan_category_values(GROUPS, {})
        self.assertEqual((written, len(skipped)), ([], 2))

    def test_the_change_count_is_every_value_written_and_viewport_moved(self):
        groups = [{"values": ["1", "2", "3"]}, {"values": ["101", "102"]}]
        moves = {"placements": [{"center_x": 1.0, "center_y": 2.0}]}
        self.assertEqual(categories.plan_change_count(groups), 5)
        self.assertEqual(categories.plan_change_count([], moves), 1)
        for empty in ([], None, [{"values": []}, {"values": []}]):
            with self.subTest(groups=empty):
                self.assertEqual(categories.plan_change_count(empty, {"placements": []}), 0)


class ParameterTests(unittest.TestCase):
    def test_numbering_opens_on_number_then_mark_then_the_first_one(self):
        for candidates, expected in ((["Base Finish", "Mark", "Number"], "Number"),
                                     (["(ADA Graphics)", "Comments", "Mark"], "Mark"),
                                     (["Comments", "Base Finish"], "Comments"),
                                     ([], None)):
            with self.subTest(candidates=candidates):
                self.assertEqual(categories.preferred_parameter(candidates), expected)

    def test_number_and_mark_are_listed_first_and_nothing_is_lost(self):
        names = ["Comments", "Mark", "RG_DoorNumber", "Number"]
        self.assertEqual(categories.grouped_parameter_options(names), [
            {"label": "Numbering", "names": ["Number", "Mark"]},
            {"label": "Other parameters", "names": ["Comments", "RG_DoorNumber"]}])
        self.assertEqual([g["label"] for g in categories.grouped_parameter_options(["Comments"])], ["Other parameters"])
        self.assertEqual([g["label"] for g in categories.grouped_parameter_options(["Mark"])], ["Numbering"])

    def test_which_parameter_one_category_writes(self):
        cases = (
            ("one category takes the shared control", {}, "Finish", True, "Finish"),
            ("a shared value it can't write is ignored", {}, "Nonsense", True, "Mark"),
            ("its own entry beats the shared control", {"parameter": "Comments"}, "Finish", True, "Comments"),
            ("an empty entry means skip", {"parameter": ""}, "Mark", False, None),
            ("several categories ignore the shared control", {}, "Finish", False, "Mark"),
            ("a parameter that is gone falls back", {"parameter": "Removed"}, None, False, "Mark"),
        )
        for why, entry, shared, single, expected in cases:
            with self.subTest(why):
                self.assertEqual(categories.resolve_category_parameter(
                    DOOR_PARAMETERS, entry, shared_parameter=shared, single=single), expected)
        self.assertIsNone(categories.resolve_category_parameter([], {}, "Mark", True))
        self.assertIsNone(categories.resolve_category_parameter([], {"parameter": "Mark"}))

    def test_resolving_the_settings_leaves_the_state_alone_and_honors_it(self):
        state = {"parameter_name": "Finish", "categories": {}, "start": 1}
        before = json.dumps(state, sort_keys=True)
        self.assertEqual(settings(GROUPS[:1], state)["Doors"]["parameter"], "Finish")
        self.assertEqual(json.dumps(state, sort_keys=True), before)
        mixed = settings(GROUPS, state)
        self.assertEqual((mixed["Doors"]["parameter"], mixed["Rooms"]["parameter"]), ("Mark", "Number"))
        state["categories"] = {"Doors": {"parameter": "Comments"}}
        self.assertEqual(settings(GROUPS[:1], state)["Doors"]["parameter"], "Comments")

    def test_a_category_overrides_the_shared_numbers_and_bad_ones_fall_back(self):
        out = settings(GROUPS, {"categories": {"Rooms": {"start": "101", "prefix": "R", "padding": "2"},
                                               "Doors": {"start": "abc", "padding": ""}}},
                       {"start": 5, "prefix": "D", "padding": 3})
        self.assertEqual(out["Rooms"], {"source": "sequential", "parameter": "Number",
                                        "start": 101, "prefix": "R", "padding": 2})
        self.assertEqual(out["Doors"], {"source": "sequential", "parameter": "Mark",
                                        "start": 5, "prefix": "D", "padding": 3})

    def test_only_a_pulled_in_category_is_numbered_from_its_room_by_default(self):
        out = settings(GROUPS, {}, pulled_in=set(["Doors"]))
        self.assertEqual((out["Doors"]["source"], out["Rooms"]["source"]), ("room", "sequential"))
        self.assertEqual(settings(GROUPS)["Doors"]["source"], "sequential")
        chosen = {"categories": {"Doors": {"source": "sequential"}}}
        self.assertEqual(settings(GROUPS, chosen, pulled_in=set(["Doors"]))["Doors"]["source"], "sequential")


def side(number, area):
    return {"number": number, "area": area}


def doors(*pairs):
    return [{"id": door_id, "room_id": room_id} for door_id, room_id in pairs]


def numbers(stems, entries, totals, reserved=None):
    values, _skipped = rooms.plan_room_derived_values(stems, entries, totals, reserved or {})
    return [v["value"] for v in values]


class RoomTests(unittest.TestCase):
    def test_to_and_from_take_that_side_of_the_door(self):
        office, corridor = side("026", 260.0), side("027", 900.0)
        self.assertIs(rooms.choose_room(corridor, office, "to"), corridor)
        self.assertIs(rooms.choose_room(corridor, office, "from"), office)

    def test_the_smaller_room_wins_however_the_door_was_drawn(self):
        office, corridor = side("026", 260.0), side("027", 900.0)
        for to_room, from_room in ((corridor, office), (office, corridor), (None, office), (office, None)):
            with self.subTest(to=to_room, from_=from_room):
                self.assertIs(rooms.choose_room(to_room, from_room, "smaller"), office)
        first, second = side("101", 400.0), side("102", 400.0)
        self.assertIs(rooms.choose_room(first, second, "smaller"), first)

    def test_a_missing_or_unbounded_room_is_never_chosen(self):
        office, unbounded = side("026", 260.0), side("099", 0.0)
        self.assertIs(rooms.choose_room(unbounded, office, "smaller"), office)
        self.assertIsNone(rooms.choose_room(unbounded, office, "to"))
        self.assertIsNone(rooms.choose_room(unbounded, None, "smaller"))
        for rule in rooms.ROOM_RULES:
            with self.subTest(rule=rule):
                self.assertIsNone(rooms.choose_room(None, None, rule))

    def test_a_door_follows_its_rooms_new_number(self):
        stems, problems = rooms.room_stems([{"id": 1, "current": "026", "proposed": "004"},
                                            {"id": 2, "current": "101", "proposed": None}])
        self.assertEqual((stems, problems), ({1: "004", 2: "101"}, []))
        self.assertEqual(numbers(stems, doors((10, 1), (20, 2)), {1: 1, 2: 1}), ["004", "101"])

    def test_a_room_without_a_number_is_reported_not_guessed(self):
        stems, problems = rooms.room_stems([{"id": 71, "current": ""}, {"id": 2, "current": "101"}])
        self.assertEqual(stems, {2: "101"})
        self.assertEqual(problems, ["The room with ID 71 has no number, so its doors cannot be numbered from it."])

    def test_two_rooms_with_one_number_are_refused(self):
        for second in ({"id": 2, "current": "101"}, {"id": 2, "current": "205", "proposed": "101"}):
            with self.subTest(second=second):
                stems, problems = rooms.room_stems([{"id": 1, "current": "101"}, second])
                self.assertEqual(stems, {1: "101"})
                self.assertEqual(problems, ["The rooms with IDs 1 and 2 would both be numbered 101, "
                                            "so their doors would get the same numbers."])

    def test_one_door_takes_the_room_number_and_more_take_letters(self):
        self.assertEqual(numbers({1: "101"}, doors((10, 1)), {1: 1}), ["101"])
        self.assertEqual(numbers({1: "102"}, doors((10, 1), (11, 1), (12, 1)), {1: 3}), ["102A", "102B", "102C"])

    def test_letters_go_by_the_doors_in_the_model_not_the_ones_picked(self):
        self.assertEqual(numbers({1: "102"}, doors((10, 1), (11, 1)), {1: 3}), ["102A", "102B"])
        self.assertEqual(numbers({1: "102"}, doors((10, 1), (11, 1)), {1: 3}, {1: set(["102A"])}), ["102B", "102C"])
        self.assertEqual(numbers({1: "103"}, doors((10, 1)), {1: 2}, {1: set(["103A"])}), ["103B"])

    def test_each_room_counts_from_its_own_a(self):
        entries = doors((10, 1), (20, 2), (11, 1), (21, 2))
        self.assertEqual(numbers({1: "101", 2: "102"}, entries, {1: 2, 2: 2}), ["101A", "102A", "101B", "102B"])

    def test_two_rooms_never_give_two_doors_the_same_number(self):
        # Room "101A" sits next to room "101", whose first door is also 101A.
        stems, entries, totals = {1: "101", 2: "101A"}, doors((10, 1), (11, 1), (20, 2)), {1: 2, 2: 1}
        self.assertEqual(numbers(stems, entries, totals), ["101A", "101B", "101AA"])
        self.assertEqual(numbers(stems, doors((10, 1), (11, 1)), totals, {2: set(["101A"])}), ["101B", "101C"])

    def test_a_door_without_a_usable_room_is_skipped_with_the_reason(self):
        values, skipped = rooms.plan_room_derived_values(
            {1: "101"}, doors((10, 1), (11, None), (12, 9)), {1: 1}, {})
        self.assertEqual([v["value"] for v in values], ["101"])
        self.assertEqual(skipped, [{"id": 11, "reason": "no room"},
                                   {"id": 12, "reason": "its room has no usable number"}])

    def test_a_room_out_of_letters_stops_the_run(self):
        with self.assertRaises(ValueError) as stopped:
            rooms.plan_room_derived_values({1: "101"}, doors(*((100 + i, 1) for i in range(27))), {1: 27}, {})
        self.assertEqual(str(stopped.exception), "Room 101 has run out of door letters (A to Z). "
                                                 "Number its doors by hand or split the room.")

    def test_every_door_number_says_which_room_it_came_from(self):
        given, _ = rooms.plan_room_derived_values({1: "004"}, doors((10, 1)), {1: 1}, {},
                                                  causes={1: u"Room 026 → 004"})
        self.assertEqual(given[0], {"id": 10, "value": "004", "room_id": 1, "cause": u"Room 026 → 004"})
        plain, _ = rooms.plan_room_derived_values({1: u"Möbel"}, doors((10, 1)), {1: 1}, {})
        self.assertEqual(plain[0]["cause"], u"Room Möbel")


def row(row_id, order, parent=None):
    out = {"id": row_id, "order": order}
    if parent is not None:
        out["parent_id"] = parent
    return out


class NestRowTests(unittest.TestCase):
    def nest(self, *rows):
        return [(r["id"], r["order"], r.get("nested", False)) for r in rooms.nest_rows(list(rows))]

    def test_children_sit_under_their_parent_and_only_parents_are_counted(self):
        self.assertEqual(
            self.nest(row(1, 1), row(20, 2, parent=2), row(10, 3, parent=1), row(2, 4), row(11, 5, parent=1), row(3, 6)),
            [(1, 1, False), (10, None, True), (11, None, True), (2, 2, False), (20, None, True), (3, 3, False)])

    def test_rows_without_a_listed_parent_keep_their_place(self):
        self.assertEqual(self.nest(row(1, 1), row(99, 2, parent=404), row(5, 3, parent=5)),
                         [(1, 1, False), (99, 2, False), (5, 3, False)])
        self.assertEqual(self.nest(row(1, 1), row(2, 2)), [(1, 1, False), (2, 2, False)])

    def test_no_row_is_ever_lost(self):
        # A child of a child, and two rows that name each other.
        for rows in ([row(1, 1), row(10, 2, parent=1), row(100, 3, parent=10)],
                     [row(1, 1, parent=2), row(2, 2, parent=1)]):
            with self.subTest(rows=rows):
                self.assertEqual(sorted(r["id"] for r in rooms.nest_rows(rows)), sorted(r["id"] for r in rows))


if __name__ == "__main__":
    unittest.main()
