# SPDX-License-Identifier: MIT
"""Tag Doctor: whose model a link is, by what the open project and the link say of themselves, and what the user's answers do. The names are those of made-up firms, and of files as firms name them."""

from __future__ import annotations

import json
import unittest

from tests.support import revit_doctor
from tests.support.tag_doctor import loaded
from tests.test_tool_ports import profile

OURS, THEIRS = "ours", "theirs"
NAMED = ("Shared Levels and Grids", "Workset1", "QM-Walls", "QM-Ceilings", "QM-Furniture", "QM-Lighting", "Z-Link AOR", "Z-Link MEP")
PLAIN = ("Walls", "Ceilings", "Millwork", "Furniture", "Lighting", "Linked Models")


class OwnersCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        context = loaded(profile("bimxbert"), revit_doctor.project())
        cls.owners = context.__enter__().owners
        cls.addClassCleanup(context.__exit__, None, None, None)

    def model(self, name="Harbor", worksets=(), organization="", number=""):
        return {"name": name, "worksets": list(worksets), "organization": organization, "number": number}

    def guess(self, host, *links, **answers):
        return self.owners.guess(host, {link["name"]: link for link in links}, answers)

    def one(self, host, link):
        found = self.guess(host, link)[link["name"]]
        return found["whose"], found["why"]


class GuessTests(OwnersCase):
    def test_nothing_to_go_by(self):
        for host, link in ((self.model(), self.model("ARCH")), (self.model(worksets=NAMED), self.model("ARCH")), (self.model(), self.model("ARCH", NAMED)),
                           (self.model(organization="Quill & Moor"), self.model("ARCH")), (self.model(), self.model("ARCH", organization="Quill & Moor")),
                           (self.model(organization=" - "), self.model("ARCH", organization="Quill & Moor")), (self.model(number="24102"), self.model("ARCH"))):
            self.assertEqual(self.one(host, link), ("", "Nothing to go by."))

    def test_worksets_with_the_same_start(self):
        host = self.model(worksets=NAMED)
        for worksets, whose, why in (
                (("Shared Levels and Grids", "QM-Walls"), OURS, "Its worksets are named like this project's: QM-Walls."),
                (("QM-Planting", "qm - Site", "Scratch"), OURS, "Its worksets are named like this project's: qm - Site, QM-Planting."),
                (("Workset1", "ZZ_QM-Work"), THEIRS, "Its worksets aren't named like this project's: ZZ_QM-Work."),
                (("Core", "Shell", "Stairs"), THEIRS, "Its worksets aren't named like this project's: Core, Shell."),
                (("Core", "Shell", "QM-Walls"), "", "Nothing to go by."), (("Shared Levels and Grids", "Workset1"), "", "Nothing to go by."), (("Shared  levels and GRIDS", " "), "", "Nothing to go by.")):
            self.assertEqual(self.one(host, self.model("LINK", worksets)), (whose, why), worksets)

    def test_worksets_without_one(self):
        host = self.model(worksets=PLAIN)
        for worksets, whose in ((("walls", "Ceilings", "Millwork"), OURS), (("Walls", "Ceilings", "Millwork", "Core", "Shell", "Stairs"), OURS), (("Walls", "Ceilings"), ""),
                                (("Walls", "Ceilings", "Millwork", "Core", "Shell", "Stairs", "Site"), ""), (("Core",), THEIRS), (("Core", "Walls"), ""),
                                (("Walls",) + tuple("Part {}".format(number) for number in range(9)), THEIRS), (("Walls",) + tuple("Part {}".format(number) for number in range(8)), "")):
            self.assertEqual(self.one(host, self.model("LINK", worksets))[0], whose, worksets)
        few = ("Ceilings",) + tuple("Part {}".format(number) for number in range(9))
        self.assertEqual(self.one(host, self.model("LINK", few))[1], "Its worksets aren't named like this project's: Part 0, Part 1.", "the one that is the same shows nothing")

    def test_when_a_start_counts(self):
        for here, there, whose in (
                (("QM-A", "QM-B", "Core"), ("QM-C",), THEIRS), (("QM-A", "QM-B", "QM-C"), ("QM-D",), OURS),
                (("QM-A", "QM-B", "QM-C") + PLAIN, ("QM-D",), OURS), (("QM-A", "QM-B", "QM-C", "Core") + PLAIN, ("QM-D",), THEIRS),      # a third of all, or less
                (("ARCH-A", "ARCH-B", "ARCH-C"), ("ARCH-D", "ARCH-E"), THEIRS), (("A-1", "A-2", "A-3"), ("A-4",), THEIRS), (("01-A", "01-B", "01-C"), ("01-D",), THEIRS),
                (("QM-A", "QM-B", "QM-C", "XY.1", "XY.2", "XY.3", "XY.4"), ("XY.9",), OURS), (("Ärzte: A", "Ärzte: B", "Ärzte: C"), ("ärzte:D",), OURS)):
            self.assertEqual(self.one(self.model(worksets=here), self.model("LINK", there))[0], whose, (here, there))

    def test_the_name_of_the_firm(self):
        host = self.model(organization="Quill & Moor")
        for name, whose, why in (("QUILL + MOOR, LLC", OURS, "Same Organization Name as this project: QUILL + MOOR, LLC."), (" Quill ", OURS, "Same Organization Name as this project: Quill."),
                                 ("Ellis Vance Architects ", THEIRS, "Its Organization Name is Ellis Vance Architects."), ("Quillon", THEIRS, "Its Organization Name is Quillon.")):
            self.assertEqual(self.one(host, self.model("LINK", organization=name)), (whose, why))

    def test_the_job_number(self):
        for host, link, number in ((self.model("Harbor_24102_R2026"), self.model("Harbor_FFE_24102"), "24102"), (self.model("Harbor", number="24102.01"), self.model("24102-Guest Rooms"), "24102"),
                                   (self.model("Harbor 0101880"), self.model("X", number="0101880"), "0101880"), (self.model("Größe_1234"), self.model("1234 Größe"), "1234"),
                                   (self.model("Harbor_02024"), self.model("FFE_02024"), "02024")):
            self.assertEqual(self.one(host, link), (OURS, "Same job number as this project: {}.".format(number)))
        for host, link in (("Harbor_24102", "Harbor_24103"), ("Harbor_2026", "FFE_2026"), ("Harbor_R2026", "FFE_R2026"), ("H-ZZ-0001", "A-ZZ-0001"), ("Harbor_123", "FFE_123"),
                           ("Harbor_12345678", "FFE_12345678"), ("Harbor_24102b", "FFE_24102b")):
            self.assertEqual(self.one(self.model(host), self.model(link))[0], "", (host, link))

    def test_a_number_that_everybody_has(self):
        """As where the client's number is in every file."""
        host, ours, theirs = self.model("7741-QM", organization="Quill & Moor"), self.model("7741-FFE"), self.model("7741-ARC", organization="Ellis Vance")
        self.assertEqual({name: each["whose"] for name, each in self.guess(host, ours, theirs).items()}, {"7741-FFE": "", "7741-ARC": THEIRS})
        self.assertEqual({name: each["whose"] for name, each in self.guess(host, ours, theirs, **{"7741-ARC": OURS}).items()}, {"7741-FFE": OURS, "7741-ARC": OURS})
        other = self.model("7741-MEP")
        self.assertEqual({name: each["whose"] for name, each in self.guess(host, ours, other, **{"7741-MEP": THEIRS}).items()}, {"7741-FFE": "", "7741-MEP": THEIRS}, "the user knows")

    def test_what_counts_most(self):
        host = self.model("Harbor_24102", NAMED, "Quill & Moor")
        both = self.one(host, self.model("LINK_24102", ("QM-Walls",), "Ellis Vance"))
        self.assertEqual(both, ("", "Its Organization Name is Ellis Vance. But its worksets are named like this project's: QM-Walls."), "the number doesn't settle it")
        self.assertEqual(self.one(host, self.model("LINK", ("Core",), "Quill & Moor")), ("", "Same Organization Name as this project: Quill & Moor. But its worksets aren't named like this project's: Core."))
        self.assertEqual(self.one(host, self.model("LINK_24102", ("Core",), "Ellis Vance")), (THEIRS, "Its Organization Name is Ellis Vance."))
        self.assertEqual(self.one(host, self.model("LINK_24102", ("Core",))), (THEIRS, "Its worksets aren't named like this project's: Core."))
        said = self.guess(host, self.model("LINK", ("Core",), "Ellis Vance"), LINK=OURS, GONE=THEIRS)
        self.assertEqual(said, {"LINK": {"whose": OURS, "why": "You said so."}})


class MemoryTests(OwnersCase):
    def answer(self, kept, project, name, whose, fits=lambda settings: True):
        return json.loads(json.dumps(self.owners.with_answer(kept, project, name, whose, fits)))

    def test_what_is_remembered(self):
        kept = self.answer({}, "a", "ARCH", THEIRS)
        kept = self.answer(kept, "b", "ARCH", OURS)
        kept = self.answer(kept, "a", "FFE", OURS)
        self.assertEqual([self.owners.answers_in(kept, project) for project in ("a", "b", "c")], [{"ARCH": THEIRS, "FFE": OURS}, {"ARCH": OURS}, {}])
        self.assertEqual([each["project"] for each in kept["projects"]], ["b", "a"], "the last one comes last")
        self.assertEqual(self.owners.answers_in(self.answer(kept, "a", "ARCH", OURS), "a"), {"ARCH": OURS, "FFE": OURS})

    def test_no_more_than_fits(self):
        kept = {}
        for number in range(self.owners.MOST_PROJECTS + 5):
            kept = self.answer(kept, "p{}".format(number), "ARCH", OURS)
        self.assertEqual((len(kept["projects"]), kept["projects"][0]["project"]), (self.owners.MOST_PROJECTS, "p5"))
        kept = self.answer(kept, "last", "ARCH", OURS, lambda settings: len(settings["projects"]) <= 3)
        self.assertEqual([each["project"] for each in kept["projects"]], ["p203", "p204", "last"])
        self.assertEqual(len(self.answer(kept, "last", "FFE", OURS, lambda settings: False)["projects"]), 1, "the one that the user is in is never forgotten")

    def test_a_file_that_makes_no_sense(self):
        good = {"project": "a", "links": {"ARCH": THEIRS, "FFE": "mine", "MEP": None, "X": ["ours"]}}
        for kept in ({}, {"projects": None}, {"projects": {"a": 1}}, {"projects": [None, 3, "a", {}, {"project": "a"}, {"links": {}}, {"project": ["a"], "links": {}}, {"project": "a", "links": []}]}):
            self.assertEqual(self.owners.answers_in(kept, "a"), {}, kept)
            self.assertEqual(self.owners.answers_in(self.answer(kept, "a", "ARCH", OURS), "a"), {"ARCH": OURS})
        self.assertEqual(self.owners.answers_in({"projects": [None, good]}, "a"), {"ARCH": THEIRS})
