"""Tag Doctor's real Python, loaded over the stand-in Revit: for tests and for the browser preview."""

from __future__ import annotations

import contextlib
import functools
import importlib
import json
from pathlib import Path
import sys
import tempfile
import time
import types

from formwork_engine.adapters import layout, web_host
from formwork_engine.adapters.tag_doctor import TOOL
from formwork_engine.adapters.tool_port import render_tool
from formwork_engine.profile import Profile
from tests.support import revit_doctor
from tests.support.inplace_to_loadable import Window

made: dict[str, Profile] = {}


@functools.lru_cache(maxsize=None)
def python_files(name: str) -> tuple[tuple[str, bytes], ...]:
    """The generated Python of this profile's web kit and of the tool, by where it goes on the path."""
    profile = made[name]
    library = layout.web_host_dir(profile.config.technical).rsplit("/", 1)[0] + "/"
    folder = TOOL.button_dir(profile) + "/"
    return tuple((file.path[len(prefix):].replace("script.py", "doctor_script.py"), file.content)
                 for file in web_host.render(profile).files + render_tool(profile, TOOL).files
                 for prefix in (library, folder) if file.path.startswith(prefix) and file.path.endswith(".py"))


@contextlib.contextmanager
def loaded(profile: Profile, doc, alerts: list | None = None):
    """The generated ``script.py`` as a module, with its own modules and the real bridge. What the tool remembers goes to a folder of its own, and what it logs to ``script.logged``."""
    technical = profile.config.technical
    package = layout.web_host_package(technical)
    host = types.ModuleType(package + ".host")
    host.WebToolWindow, host.WebView2HostError = Window, type("WebView2HostError", (Exception,), {})
    stubs = {**revit_doctor.modules(doc, alerts), package + ".host": host}
    stubs["pyrevit.revit"].uidoc = getattr(doc, "uidoc", None)
    before = dict(sys.modules)
    with tempfile.TemporaryDirectory(prefix="formwork-doctor-") as directory:
        made[technical.namespace] = profile
        for path, content in python_files(technical.namespace):
            target = Path(directory, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        for name in list(sys.modules):
            if name.split(".")[0] == package or name.startswith((technical.namespace + "_doctor", "doctor_script")):
                del sys.modules[name]
        sys.modules.update(stubs)
        sys.path.insert(0, directory)
        try:
            script = importlib.import_module("doctor_script")
            script.logged, script.uidoc = [], script.revit.uidoc
            script.remembered.FOLDER = str(Path(directory, "remembered"))
            for module in (script, script.reader, script.views, script.writer, script.remembered, sys.modules[package + ".changes"]):
                module.log = lambda text, *args: script.logged.append(text.format(*args))
            yield script
        finally:
            sys.path.remove(directory)
            for name in set(sys.modules) - set(before):
                del sys.modules[name]
            sys.modules.update(before)


def fill(doc, sheets: int, tags: int) -> None:
    """Many more sheets, each with a plan of tags, some of which print wrong, and an elevation of material tags that nobody has read."""
    revit, first = revit_doctor, doc.views["first"]
    for number in range(sheets):
        plan = revit.View(doc, f"Level {number // 6 + 1} - Finishes - Part {number % 6 + 1}")
        elevation = revit.View(doc, f"Room {200 + number} - East", "Elevation", 24)
        revit.ViewSheet(doc, f"A-{110 + number}", f"Finish Plan and Elevations, Part {number + 1}", [plan, elevation])
        for place in range(tags):
            door = revit.Thing(doc, doc.door_kind, (place * 10, 500 + number * 20), **{revit.MARK: "" if place % 11 == 3 else str(1000 + number * 50 + place)})
            revit.IndependentTag(doc, doc.kinds["DoorTags"], plan, [revit.Reference(door)], (place * 10, 502 + number * 20, 0), (revit.MARK,), keeps="?" if place % 17 == 5 else None)
        for place in range(6):
            revit.IndependentTag(doc, doc.kinds["MaterialTags"], elevation, [revit.Reference(doc.wall, None, (number + place) % 4)], (place * 5, 90, 0), (revit.MARK, revit.DESCRIPTION))
    assert first in doc.all()


class PreviewHost:
    """The tool behind the browser preview. It opens on two plans and an elevation on sheets, with a tag of nearly every kind of problem, and five material tags on a sheet that isn't read yet. ``?many`` has
    forty more sheets with a thousand tags; ``?fine`` nothing wrong; ``?none`` no tags at all; ``?refuses`` a Revit that doesn't move, reattach or delete anything; ``?blank`` one that draws
    sheets only at the second look; ``?links`` five links, of the user's firm, of another one, and two of which nobody can tell. A call takes a moment, as in Revit. Every fourth action finds that somebody has filled in a mark meanwhile."""

    def __init__(self, profile: Profile, query: str = ""):
        self.doc = doc = revit_doctor.project()
        self.asked, self.query = 0, query
        if query == "many":
            fill(doc, 40, 25)
        if query in ("fine", "none"):
            keep = [each.Id.Value for each in doc.fine] if query == "fine" else []
            for each in [each for each in doc.all() if isinstance(each, (revit_doctor.Tag, revit_doctor.TextNote)) and each.Id.Value not in keep]:
                del doc.elements[each.Id.Value]
        if query == "refuses":
            doc.never_again = doc.refuses_tags = True
            doc.stays = [kind._name for kind in doc.kinds.values()]
            doc.refuses = {"delete": [tag.Id for tag in doc.lost]}
        if query == "links":
            revit_doctor.add_links(doc)
        doc.late = query == "blank"
        self._loaded = loaded(profile, doc)
        self.script = script = self._loaded.__enter__()
        self.window = script.TagDoctorWindow(script.uidoc)
        self.bridge = importlib.import_module(layout.web_host_package(profile.config.technical) + ".bridge").Bridge(self.window)

    def close(self) -> None:
        self._loaded.__exit__(None, None, None)

    def message(self, text: str) -> list[dict]:
        method = json.loads(text).get("method")
        if method == "open_next":
            time.sleep(0.5)
        if method == "read_open" and self.doc.late:
            answer = [json.loads(self.bridge.dispatch_json(text))]
            self.doc.uidoc.wait()
            return answer
        if method == "act":
            self.asked += 1
            if self.asked % 4 == 0:
                for door in self.doc.doors:
                    door.said = dict(door.said, **{revit_doctor.MARK: door.said[revit_doctor.MARK] or "199"})
                self.doc.old.keeps = None
        return [json.loads(self.bridge.dispatch_json(text))]

    def step(self) -> list[dict]:
        return []
