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
                (PLAIN[:2] + ("QM-Walls", "QM-Pipes", "Core", "Shell"), "", "Nothing to go by."), (("Workset1", "ZZ_QM-Work"), "", "Nothing to go by."), (("Core", "Shell"), "", "Nothing to go by."),
                (("Core", "Shell", "Stairs"), THEIRS, "Its worksets aren't named like this project's: Core, Shell."),
                (("Core", "Shell", "QM-Walls"), "", "Nothing to go by."), (("Shared Levels and Grids", "Workset1"), "", "Nothing to go by."), (("Shared  levels and GRIDS", " "), "", "Nothing to go by.")):
            self.assertEqual(self.one(host, self.model("LINK", worksets)), (whose, why), worksets)

    def test_worksets_without_one(self):
        """Every firm has Walls and Furniture, so it takes nearly all of them, and a small model with other names can still be the user's own."""
        host, five = self.model(worksets=PLAIN), ("walls", "Ceilings", "Millwork", "Furniture", "Lighting")
        parts = tuple("Part {}".format(number) for number in range(9))
        for worksets, whose in ((five, OURS), (five + ("Core",), OURS), (five + ("Core", "Shell"), ""), (five[:4], ""), (five[:3] + ("Core", "Shell", "Stairs"), ""), (("FFE", "Casework"), ""), (parts[:4], ""),
                                (parts[:5], THEIRS), (("Walls",) + parts, THEIRS), (("Walls",) + parts[:8], "")):
            self.assertEqual(self.one(host, self.model("LINK", worksets))[0], whose, worksets)
        self.assertEqual(self.one(host, self.model("LINK", ("Ceilings",) + parts))[1], "Its worksets aren't named like this project's: Part 0, Part 1.", "the one that is the same shows nothing")

    def test_when_a_start_counts(self):
        for here, there, whose in (
                (("QM-A", "QM-B", "Core"), ("QM-C",), ""), (("QM-A", "QM-B", "QM-C"), ("QM-D",), OURS), (("QM-A", "QM-B"), ("QM-D",), ""),
                (("QM-A", "QM-B", "QM-C") + PLAIN, ("QM-D",), OURS), (("QM-A", "QM-B", "QM-C", "Core") + PLAIN, ("QM-D",), ""),       # a third of all, or less
                (("QM-A", "QM-B", "QM-C", "XY.A", "XY.B", "XY.C", "XY.D"), ("XY.E",), OURS), (("Ärzte: A", "Ärzte: B", "Ärzte: C"), ("ärzte:D",), OURS),
                (("QM-A", "QM-B", "QM-C") + PLAIN, PLAIN[:4] + ("QM-D", "Core"), OURS), (("ZGF-A", "ZGF-B", "ZGF-C"), ("ZGF-D",), OURS), (("ZGF-A", "ZGF-B", "ZGF-C"), ("GF-D",), "")):
            self.assertEqual(self.one(self.model(worksets=here), self.model("LINK", there))[0], whose, (here, there))
        # What everybody calls a part of the building, or where something comes from.
        for start in ("ARCH-", "Interior - ", "RVT_", "A-", "01-", "T1-", "L02.", "Tower: ", "zLink-", "ZZ_", "zLinked_", "xLink-", "XREF-", "Ref-", "LVL_", "TI-", "Exist-", "Demo-", "Unit-", "Consultant-", "Temp-"):
            here, there = [[start + name for name in names] for names in (("Walls", "Ceilings", "Floors", "Furniture"), ("Ducts", "Pipes", "Pumps"))]
            self.assertNotEqual(self.one(self.model(worksets=here), self.model("LINK", there))[0], OURS, start)

    def whose(self, host, *links, **answers):
        """In the order of the links."""
        found = self.guess(host, *links, **answers)
        return [found[link["name"]]["whose"] for link in links]

    def test_a_start_that_everybody_on_the_job_has(self):
        """As where the plan for the job gives it a code."""
        host = self.model(worksets=("HBR-I-Walls", "HBR-I-Ceilings", "HBR-I-Doors"))
        arch, frame, units = self.model("ARCH", ("HBR-A-Core", "HBR-A-Shell", "HBR-A-Stairs")), self.model("STR", ("HBR-S-Frame",)), self.model("UNITS", ("HBR-I-Units",))
        civil, plain = self.model("CIVIL", ("Roads", "Grading", "Water")), self.model("MEP")
        self.assertEqual(self.whose(host, arch, frame), ["", ""], "all have it, and nobody is called another firm for having it")
        self.assertEqual(self.whose(host, arch, frame, plain), ["", "", ""], "one that isn't workshared says nothing of that")
        self.assertEqual(self.whose(host, units), [OURS], "of one alone it isn't known")
        self.assertEqual(self.whose(host, units, frame, civil), [OURS, OURS, THEIRS], "as far as anybody can see, it is the firm's")
        self.assertEqual(self.whose(host, units, frame, civil, STR=THEIRS), ["", THEIRS, THEIRS], "until somebody says so")
        host["organization"], frame["organization"] = "Quill & Moor", "Ellis Vance"
        self.assertEqual(self.whose(host, units, frame, civil), ["", "", THEIRS], "or its name does")

    def test_the_name_of_the_firm(self):
        for here, there, whose, why in (
                ("Quill & Moor", "QUILL and MOOR, L.L.C.", OURS, "Same Organization Name as this project: QUILL and MOOR, L.L.C."), ("Quill & Moor Inc.", " Quill & Moor ", OURS, "Same Organization Name as this project: Quill & Moor."),
                ("Quill & Moor", "Quill & Moor Interiors", OURS, "Same Organization Name as this project: Quill & Moor Interiors."), ("Studio", "Studio", OURS, "Same Organization Name as this project: Studio."),
                ("Quill & Moor", "Ellis Vance Architects ", THEIRS, "Its Organization Name is Ellis Vance Architects, and this project's is Quill & Moor."),
                ("Studio A", "Studio B.", THEIRS, "Its Organization Name is Studio B, and this project's is Studio A."), ("Quill", "Quillon", THEIRS, "Its Organization Name is Quillon, and this project's is Quill."),
                ("Quill & Moor", "Quill & Vance", THEIRS, "Its Organization Name is Quill & Vance, and this project's is Quill & Moor."),
                ("Quill", "Quill, L.L.C.", OURS, "Same Organization Name as this project: Quill, L.L.C."), ("Quill Inc", "Quill", OURS, "Same Organization Name as this project: Quill."),
                ("Studio", "Studio Gang", "", "Nothing to go by."), ("Smith & Partners", "Smith", "", "Nothing to go by."), ("Company Name", "Company Name", "", "Nothing to go by."),
                ("TBD", "TBD", "", "Nothing to go by."), ("N/A", "N/A", "", "Nothing to go by."), ("The Quill Group", "Quill Group", OURS, "Same Organization Name as this project: Quill Group."),
                ("QuillMoor", "Quill Moor", OURS, "Same Organization Name as this project: Quill Moor."), ("QM", "Quill & Moor", "", "Nothing to go by."), ("Quill & Moor", "Q.M.", "", "Nothing to go by."),
                ("QV", "Quill & Moor", THEIRS, "Its Organization Name is Quill & Moor, and this project's is QV."), ("The", "The", OURS, "Same Organization Name as this project: The."),
                ("Quill & Moor", "Enter organization name here", "", "Nothing to go by."), ("Co", "Co.", OURS, "Same Organization Name as this project: Co.")):
            self.assertEqual(self.one(self.model(organization=here), self.model("LINK", organization=there)), (whose, why))

    def by_number(self, host, *links):
        """Whose the links are, in their order. Each is a name, or (name, Project Number)."""
        host, *links = [self.model(each) if isinstance(each, str) else self.model(each[0], number=each[1]) for each in (host,) + links]
        return self.whose(host, *links)

    def test_the_job_number(self):
        for host, link, number in ((self.model("Harbor_24102_R2026"), self.model("Harbor_FFE_24102"), "24102"), (self.model("Harbor", number="24102.01"), self.model("24102-Guest Rooms"), "24102"),
                                   (self.model("Harbor 0101880"), self.model("X", number="0101880"), "0101880"), (self.model("Größe_1234"), self.model("1234 Größe"), "1234"),
                                   (self.model("Harbor_02024"), self.model("FFE_02024"), "02024"), (self.model("Harbor_241502"), self.model("FFE_241502"), "241502")):
            self.assertEqual(self.guess(host, link, self.model("ARC"))[link["name"]], {"whose": OURS, "why": "It has the same job number as this project: {}.".format(number)})
        for host, link in (("Harbor_24102", "Harbor_24103"), ("Harbor_2026", "FFE_2026"), ("Harbor_R2026", "FFE_R2026"), ("H-ZZ-0001", "A-ZZ-0001"), ("Harbor_123", "FFE_123"),
                           ("Harbor_12345678", "FFE_12345678"), ("Harbor_24102b", "FFE_24102b"), ("Harbor_260515", "FFE_260515"), ("Harbor_051526", "FFE_051526"), ("Harbor_310526", "FFE_310526"), ("Harbor_090526", "FFE_090526")):
            self.assertEqual(self.by_number(host, link, "ARC"), ["", ""], (host, link))

    def test_a_number_has_to_set_a_link_apart(self):
        """The client's number is in every file on many jobs, and the street number on others."""
        self.assertEqual(self.by_number("24102-QM-ZZ", ("24102-AOR-ZZ", "24102")), [""], "there is no other link to compare it with")
        self.assertEqual(self.by_number("Harbor_24102_INT", "Harbor_24102_STR", "Harbor_24102_MEP"), ["", ""])
        self.assertEqual(self.by_number("Harbor_24102_INT", "Harbor_24102_FFE", "Harbor_24102_Units", "Harbor_AOR"), [OURS, OURS, ""])
        self.assertEqual(self.by_number(("1250_Broadway_INT", "24102"), "1250_Broadway_ARCH", "1250_Broadway_MEP", "Landscape", "24102_FFE"), [""] * 4, "its file and its Project Number don't agree")
        self.assertEqual(self.by_number(("Harbor_24102", "24102"), "FFE_24102", "ARC"), [OURS, ""])
        self.assertEqual(self.by_number(("Harbor_24102_1250 Broadway", "24102"), "FFE_24102", "ARC_1250 Broadway"), [OURS, ""])
        self.assertEqual(self.by_number(("Harbor_24102", "0101880"), "FFE_24102", "ARC_0101880"), ["", ""], "an interior firm on the architect's title block")

    def test_a_number_that_the_project_number_contradicts(self):
        for number in ("24-102", "2024.015", "A24015", "24102"):
            self.assertEqual(self.by_number(("8500 Sunset_INT", number), "8500 Sunset_ARCH", "S-Sunset"), ["", ""], "the street number")
        self.assertEqual(self.by_number(("24102_INT", "24-102"), "24102_FFE", "ARC"), [OURS, ""], "the same number, written in another way")
        self.assertEqual(self.by_number("8500 Sunset_INT", ("8500 Sunset_ARCH", "2219.00"), "8500 Sunset_STR", "Survey"), ["", "", ""], "the architect's own says that it is everybody's")
        self.assertEqual(self.by_number(("7741-INT", "7741"), ("7741-ARCH", "2219"), "7741-STR", "Survey", "7741-INT-Units"), ["", "", "", ""])
        self.assertEqual(self.by_number(("7741-INT", "Project Number"), ("7741-FFE", "Project Number"), "Survey"), [OURS, ""])

    def test_a_number_that_another_firm_has(self):
        host, ours, theirs, other = self.model("7741-QM", organization="Quill & Moor"), self.model("7741-FFE"), self.model("7741-ARC", organization="Ellis Vance"), self.model("Landscape")
        self.assertEqual(self.whose(host, ours, theirs, other), ["", THEIRS, ""])
        self.assertEqual(self.whose(host, ours, theirs, other, **{"7741-ARC": OURS}), [OURS, OURS, ""], "the user knows")
        theirs["organization"] = ""
        self.assertEqual(self.whose(host, ours, theirs, other), [OURS, OURS, ""])
        self.assertEqual(self.whose(host, ours, theirs, other, **{"7741-ARC": THEIRS}), ["", THEIRS, ""])
        host["worksets"], theirs["worksets"] = NAMED, ("Core", "Shell", "Stairs")
        self.assertEqual(self.whose(host, ours, theirs, other), ["", "", ""], "its worksets say that it is another firm's, and its number that it isn't")

    def test_a_small_model_of_the_users_own(self):
        host = self.model("24102_Harbor_INT", PLAIN, number="24102")
        links = [self.model("24102_Harbor_FFE", ("FFE", "Casework"), number="24102"), self.model("24102_Harbor_Unit A"), self.model("24102_Harbor_Unit B"), self.model("Harbor_ARCH", ("Core",)), self.model("Harbor_MEP")]
        self.assertEqual(self.whose(host, *links), [OURS, OURS, OURS, "", ""])

    def test_what_counts_most(self):
        host, vance, arc = self.model("Harbor_24102", NAMED, "Quill & Moor"), "Its Organization Name is Ellis Vance, and this project's is Quill & Moor.", self.model("ARC")
        number, unlike = "It has the same job number as this project: 24102.", "Its worksets aren't named like this project's: Core, Shell."
        for link, whose, why in (
                (self.model("LINK_24102", ("QM-Walls",), "Ellis Vance"), "", vance + " But its worksets are named like this project's: QM-Walls."),
                (self.model("LINK", ("Core", "Shell", "Stairs"), "Quill & Moor"), "", "Same Organization Name as this project: Quill & Moor. But i" + unlike[1:]),
                (self.model("LINK_24102", ("Core", "Shell", "Stairs"), "Ellis Vance"), THEIRS, vance), (self.model("LINK_24102", (), "Ellis Vance"), THEIRS, vance),
                (self.model("LINK", ("Core", "Shell", "Stairs")), THEIRS, unlike), (self.model("LINK_24102", ("Core", "Shell", "Stairs")), "", unlike + " But i" + number[1:]),
                (self.model("LINK_24102", ("Core", "Shell", "Stairs"), number="2219"), THEIRS, unlike),
                (self.model("LINK_24102", ("QM-Walls",)), OURS, "Its worksets are named like this project's: QM-Walls."), (self.model("LINK_24102", ("Core",)), OURS, number)):
            self.assertEqual(self.guess(host, link, arc)[link["name"]], {"whose": whose, "why": why})

    def test_an_answer_counts_more_and_the_guess_stays_to_be_seen(self):
        host, vance = self.model("Harbor_24102", NAMED, "Quill & Moor"), "Its Organization Name is Ellis Vance, and this project's is Quill & Moor."
        for link, answer, why in (
                (self.model("LINK", (), "Ellis Vance"), OURS, "You said so. The guess was another firm's: i" + vance[1:]), (self.model("LINK", (), "Ellis Vance"), THEIRS, "You said so. " + vance),
                (self.model("LINK", ("QM-Walls",)), THEIRS, "You said so. The guess was your firm's: its worksets are named like this project's: QM-Walls."), (self.model("LINK"), OURS, "You said so."),
                (self.model("LINK", ("QM-Walls",), "Ellis Vance"), OURS, "You said so. " + vance + " But its worksets are named like this project's: QM-Walls."),
                (self.model("LINK", number="24102"), THEIRS, "You said so. The guess was your firm's: it has the same job number as this project: 24102."),
                (self.model("LINK", number="24102"), OURS, "You said so. It has the same job number as this project: 24102.")):
            found = self.guess(host, link, self.model("ARC"), LINK=answer, GONE=THEIRS)
            self.assertEqual(found, {"LINK": {"whose": answer, "why": why}, "ARC": {"whose": "", "why": "Nothing to go by."}})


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
