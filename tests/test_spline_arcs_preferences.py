"""Spline to Arcs' remembered settings, and its four Revit-free modules on pyRevit's IronPython engines.
Adapted from the source tool's tests."""

from __future__ import annotations

import html
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from tests.support import ironpython
from tests.test_spline_arcs_profile import RENDERED, load

MODULES = ("dimensions", "preferences", "profile", "walls")

prefs = load("preferences")

WALLS = {"type_name": "Interior - 6in", "location_line": 2, "exterior": "right", "base_offset_ft": -0.5,
         "top_mode": "level", "height_ft": 12.0, "top_level_name": "Level 2", "top_offset_ft": 1.25,
         "join": False, "delete_arcs": True}
FULL = {"tolerance_in": 0.25, "min_length_in": 12.0, "enforce_tangency": False, "max_angle_deg": 7.0,
        "layers": {"legend": False, "analysis": True, "source": True, "joints": False, "comb": True,
                   "strip": False, "walls": True},
        "walls": WALLS}


class NormalizeTests(unittest.TestCase):
    def test_everything_the_page_remembers_is_kept(self):
        self.assertEqual(prefs.normalize_preferences(FULL), FULL)
        self.assertEqual(prefs.LAYER_KEYS, ("legend", "analysis", "source", "joints", "comb", "strip", "walls"))

    def test_the_ends_of_each_range_are_in(self):
        for key, low, high in (("tolerance_in", 0.05, 6.0), ("min_length_in", 1.0, 120.0), ("max_angle_deg", 0, 45)):
            for value in (low, high):
                self.assertEqual(prefs.normalize_preferences({key: value}), {key: float(value)})
        for key, low, high in (("base_offset_ft", -100, 100), ("height_ft", 0.1, 1000), ("top_offset_ft", -100, 100)):
            for value in (low, high):
                self.assertEqual(prefs.normalize_preferences({"walls": {key: value}}), {"walls": {key: float(value)}})

    def test_what_this_build_does_not_understand_is_dropped_not_clamped(self):
        cases = (
            None, [], "tolerance_in", {"unknown": 3},
            {"tolerance_in": 9.0}, {"tolerance_in": "1"}, {"tolerance_in": float("nan")}, {"tolerance_in": True},
            {"tolerance_in": 10 ** 400}, {"min_length_in": 0.5}, {"max_angle_deg": 50}, {"max_angle_deg": None},
            {"enforce_tangency": "yes"}, {"layers": ["source"]}, {"layers": {"joints": 1, "bogus": True}},
            {"walls": ["Interior - 6in"]}, {"walls": {"type_name": ""}}, {"walls": {"type_name": "x" * 257}},
            {"walls": {"top_level_name": 7}}, {"walls": {"location_line": 6}}, {"walls": {"location_line": 2.5}},
            {"walls": {"location_line": True}}, {"walls": {"exterior": "up"}}, {"walls": {"top_mode": "sideways"}},
            {"walls": {"height_ft": 0}}, {"walls": {"base_offset_ft": 101}}, {"walls": {"top_offset_ft": "1"}},
            {"walls": {"join": "yes"}}, {"walls": {"delete_arcs": None}})
        for raw in cases:
            with self.subTest(raw=raw):
                self.assertEqual(prefs.normalize_preferences(raw), {})

    def test_a_run_is_never_switched_on_from_memory(self):
        raw = {"walls": dict(WALLS, enabled=True, base_level_name="Level 1", base_level_id=311),
               "dimensions": {"place_dimensions": True}}
        self.assertEqual(prefs.normalize_preferences(raw), {"walls": WALLS})


class StoreTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = str(self.folder / "spline-to-arcs.json")

    def test_the_file_sits_in_the_firms_local_folder(self):
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.folder)}):
            module = load("preferences")
        self.assertEqual(Path(module.PREFERENCES_FILE), self.folder / "bimxbert" / "spline-to-arcs.json")

    def test_what_is_written_is_read_back(self):
        self.assertEqual(prefs.write_preferences(dict(FULL, junk=1), self.path), FULL)
        self.assertEqual(prefs.read_preferences(self.path), FULL)
        self.assertEqual(json.loads(Path(self.path).read_text(encoding="utf-8")), dict(FULL, version=prefs.VERSION))

    def test_a_write_replaces_the_one_file_and_makes_its_folder(self):
        path = str(self.folder / "new" / "spline-to-arcs.json")
        prefs.write_preferences(FULL, path)
        prefs.write_preferences({"max_angle_deg": 12}, path)
        self.assertEqual(prefs.read_preferences(path), {"max_angle_deg": 12.0})
        self.assertEqual(os.listdir(str(self.folder / "new")), ["spline-to-arcs.json"])

    def test_names_that_are_not_ascii_come_back(self):
        walls = {"walls": {"type_name": u"Wände 壁 \U0001F9F1", "top_level_name": u"Étage 2"}}
        prefs.write_preferences(walls, self.path)
        self.assertEqual(prefs.read_preferences(self.path), walls)

    def test_a_file_this_build_cannot_read_is_no_preferences(self):
        cases = (("garbage", b"\x00\xffnot json"), ("cut short", b'{"version": 1, "toler'), ("empty", b""),
                 ("a list", b"[1, 2]"), ("newer", b'{"version": 2, "tolerance_in": 1.0}'),
                 ("a version that is not a number", b'{"version": "1", "tolerance_in": 1.0}'),
                 ("oversize", b'{"tolerance_in": 1.0, "pad": "' + b"x" * prefs.STORE_LIMIT + b'"}'))
        for why, content in cases:
            with self.subTest(why):
                Path(self.path).write_bytes(content)
                self.assertEqual(prefs.read_preferences(self.path), {})
        self.assertEqual(prefs.read_preferences(str(self.folder / "missing.json")), {})
        Path(self.path).write_bytes(b'{"tolerance_in": 1.0}')  # no version means this one
        self.assertEqual(prefs.read_preferences(self.path), {"tolerance_in": 1.0})


ENGINE_SCRIPT = r"""
import json
import sys
import traceback
folder = json.loads({data})
sys.path.insert(0, folder)
result = {{}}


def plain(value):
    # json.dumps on IronPython takes only ASCII text, so anything else goes as a character reference.
    if isinstance(value, basestring):
        return "".join(c if ord(c) < 128 else "&#%d;" % ord(c) for c in value)
    if isinstance(value, dict):
        return dict((key, plain(item)) for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    return value


try:
    import bimxbert_arcs_dimensions as dimensions
    import bimxbert_arcs_preferences as preferences
    import bimxbert_arcs_profile as profile
    import bimxbert_arcs_walls as walls
    wide = u"W\u00e4nde \u58c1"
    path = folder + "/store/spline-to-arcs.json"
    kept = {{"tolerance_in": 0.25, "walls": {{"type_name": wide, "top_level_name": u"\u00c9tage"}}}}
    preferences.write_preferences(kept, path)
    result["read"] = preferences.read_preferences(path)

    refused = []
    good = {{"enabled": True, "type_id": 1, "location_line": 0, "exterior": "left", "base_level_id": 2,
            "base_offset_ft": 0, "top_mode": "unconnected", "height_ft": 10, "top_offset_ft": 0}}
    for key, value in (("type_id", None), ("height_ft", None), ("type_id", "inf"), ("top_offset_ft", "x")):
        try:
            walls.walls_request(dict(good, **{{key: value}}))
        except ValueError as error:
            refused.append(str(error))
    result["refused"] = refused

    rows = [{{"kind": "arc", "a": (10.0, 0.0), "m": (7.0710678118654755, 7.0710678118654755), "b": (0.0, 10.0),
             "length_ft": 15.707963267948966, "samples": [((7.0, 7.0), 0.1)], "radius_ft": 10.0}},
            {{"kind": "line", "a": (0.0, 10.0), "b": (-5.0, 10.0), "length_ft": 5.0, "samples": []}}]
    layout = profile.chain_layout(rows)
    result["layout"] = [round(layout["chain_length_ft"], 6), round(layout["segments"][0]["profile"][0]["deviation_in"], 6)]
    plan = walls.plan_walls(rows, 0.5, 0.0, walls.LEFT, 0.00256)
    log = walls.walls_log_lines({{}}, wide, 0.5, {{"base": u"\u00c9tage"}}, plan, "ft", [wide])
    result["log"] = [log[0], log[3], log[-1]]
    result["text"] = [walls.problem_text({{"code": "too_short", "index": 0, "length_ft": -0.0001}}, "mm", 0.00256),
                      profile.format_length(12.375, "ft"), profile.format_deviation(0.3125, "ft"),
                      profile.suggest_angle_action(13.4, 10.0)["label"]]
    fitted = [{{"index": 0, "kind": "arc", "radius_ft": 10.0, "length_ft": 15.707963267948966}},
              {{"index": 1, "kind": "line", "radius_ft": None, "length_ft": 5.0}}]
    faces = walls.wall_face_segments(fitted, plan, 0.5, walls.LEFT, "exterior")
    settings = dimensions.normalize_settings({{"place_dimensions": True, "max_radius_ft": None, "wall_face": u"interior"}})
    planned = dimensions.plan_dimensions(faces, settings)
    result["planned"] = [settings["wall_face"], settings["max_radius_ft"], planned["skipped"]["line"],
                         round(planned["radial"][0]["radius_ft"], 6)]
except Exception:
    result["error"] = traceback.format_exc()
print("{marker}" + json.dumps(plain(result)))
"""


class IronPythonTests(unittest.TestCase):
    def test_the_modules_run_on_pyrevits_engines_with_names_that_are_not_ascii(self):
        wide = u"Wände 壁"
        files = {"bimxbert_arcs_{}.py".format(name): RENDERED["bimxbert_arcs_{}.py".format(name)] for name in MODULES}
        for content in files.values():
            content.decode("ascii")
        for runtime in (ironpython.NETFX, ironpython.NETCORE):
            with self.subTest(runtime=runtime):
                available, reason = ironpython.engine_available(runtime)
                if not available:
                    self.skipTest(reason)
                with tempfile.TemporaryDirectory(prefix="formwork-arcs-ipy-") as folder:
                    for name, content in files.items():
                        (Path(folder) / name).write_bytes(content)
                    script = ENGINE_SCRIPT.format(data=repr(json.dumps(folder)), marker=ironpython.RESULT_MARKER)
                    done = ironpython.run_script(script, runtime, timeout=90)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                marker = ironpython.RESULT_MARKER
                sent = next(text[len(marker):] for text in done.stdout.splitlines() if text.startswith(marker))
                ran = json.loads(html.unescape(sent))
                self.assertNotIn("error", ran, ran.get("error"))
                self.assertEqual(ran["read"], {"tolerance_in": 0.25,
                                               "walls": {"type_name": wide, "top_level_name": u"Étage"}})
                self.assertEqual(ran["refused"], [
                    "type_id is not a number", "height_ft is not a number", "type_id is not a finite number",
                    "top_offset_ft is not a number"])
                self.assertEqual(ran["layout"], [20.707963, 1.2])
                self.assertEqual(ran["log"], [u"Wall type: " + wide + u", 0'-6\" wide.", u"Base: Étage, offset 0'-0\".",
                                              u"Revit warning: " + wide])
                self.assertEqual(ran["text"], [
                    "Wall 1: trimmed to 0 mm on its centerline where it meets its neighbors.", "12'-4 1/2\"",
                    "0.313 in", "Use 14 deg max kink"])
                self.assertEqual(ran["planned"], ["interior", 100.0, 1, 9.75])


if __name__ == "__main__":
    unittest.main()
