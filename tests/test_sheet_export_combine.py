# SPDX-License-Identifier: MIT
"""Sheet Export: several PDFs in one. The PDFs here are made in all the ways that a program may write one, and a small reader of its own checks what comes out.

With real files: ``FORMWORK_PDFS`` can name a folder of PDFs, and ``FORMWORK_QPDF`` the program qpdf, which then checks each combined one, too.
"""

from __future__ import annotations

import itertools
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import types
import unittest
import unittest.mock
import zlib

from formwork_engine.adapters.sheet_export import TOOL
from formwork_engine.adapters.tool_port import render_template, template_values
from tests.test_tool_ports import profile


def load() -> types.ModuleType:
    module = types.ModuleType("combine")
    exec(compile(render_template(TOOL, "combine.py", template_values(profile("bimxbert"), TOOL)), "combine.py", "exec"), module.__dict__)
    return module


combine = load()
PAPER = "/MediaBox [0 0 612 396] /Resources <</Font <</F1 <</Type /Font /Subtype /Type1 /BaseFont /Helvetica>>>>>>"


def drawing(words: str, entries: str = "") -> str:
    text = "BT /F1 12 Tf 40 40 Td ({}) Tj ET".format(words)
    return "<<{} /Length {}>>\nstream\n{}\nendstream".format(entries, len(text), text)


def sheet(words: str) -> dict[int, str]:
    """The objects of a simple PDF of one page."""
    return {1: "<</Type /Catalog /Pages 2 0 R>>", 2: "<</Type /Pages /Kids [3 0 R] /Count 1>>", 3: "<</Type /Page /Parent 2 0 R /MediaBox [0 0 612 396] /Contents 4 0 R /Resources <</Font <</F1 5 0 R>>>>>>",
            4: drawing(words), 5: "<</Type /Font /Subtype /Type1 /BaseFont /Helvetica>>"}


def table(objects: dict[int, str], root: int = 1, trailer: str = "", line: str = "\n", more=None) -> str:
    """A PDF with the plain table. ``more`` are objects that a second part changes, as after an edit."""
    text = "%PDF-1.4" + line
    before = None
    for part in [objects] + ([more] if more else []):
        places = {}
        for number, content in part.items():
            places[number] = len(text)
            text += "{} 0 obj{}{}{}endobj{}".format(number, line, content, line, line)
        start = len(text)
        text += "xref" + line
        numbers = [0] + sorted(places)
        for at, number in enumerate(numbers):       # one part of the table for each row of numbers without a gap
            if at and number == numbers[at - 1] + 1:
                continue
            row = [number]
            while row[-1] + 1 in numbers:
                row.append(row[-1] + 1)
            text += "{} {}{}".format(row[0], len(row), line) + "".join("{:010} {:05} {} \n".format(places.get(each, 0), 0 if each else 65535, "n" if each else "f") for each in row)
        text += "trailer{}<</Size {} /Root {} 0 R {}{}>>{}startxref{}{}{}%%EOF{}".format(
            line, max(objects) + 1, root, trailer, "" if before is None else " /Prev {}".format(before), line, line, start, line, line)
        before = start
    return text


def packed(objects: dict[int, str], predictor: int = 0, inside=(1, 2, 3, 5), method: int = 2) -> str:
    """A PDF whose table is a stream, with some of its objects in another stream."""
    text, places, pack, table_at = "%PDF-1.5\n", {}, max(objects) + 1, max(objects) + 2
    for number, content in objects.items():
        if number not in inside:
            places[number] = (1, len(text), 0)
            text += "{} 0 obj\n{}\nendobj\n".format(number, content)
    body, heads = "", []
    for index, number in enumerate(inside):
        heads.append("{} {}".format(number, len(body)))
        body += objects[number] + " "
        places[number] = (2, pack, index)
    head = " ".join(heads) + " "
    data = zlib.compress((head + body).encode("latin-1")).decode("latin-1")
    places[pack] = (1, len(text), 0)
    text += "{} 0 obj\n<</Type /ObjStm /N {} /First {} /Filter /FlateDecode /Length {}>>\nstream\n{}\nendstream\nendobj\n".format(pack, len(inside), len(head), len(data), data)
    places[table_at], places[0] = (1, len(text), 0), (0, 0, 255)
    rows = [bytes([kind]) + at.to_bytes(3, "big") + bytes([index]) for kind, at, index in (places[number] for number in range(table_at + 1))]
    if predictor:
        above, filtered = bytes(5), []
        for row in rows:
            made = bytes((one - other) % 256 for one, other in zip(row, above)) if method == 2 else bytes([row[0]] + [(row[at] - row[at - 1]) % 256 for at in range(1, 5)]) if method == 1 else row
            filtered.append(bytes([method]) + made)
            above = row
        rows = filtered
    data = zlib.compress(b"".join(rows)).decode("latin-1")
    how = " /DecodeParms <</Predictor {} /Columns 5>>".format(predictor) if predictor else ""
    return text + "{} 0 obj\n<</Type /XRef /Size {} /W [1 3 1] /Root 1 0 R /Filter /FlateDecode{} /Length {}>>\nstream\n{}\nendstream\nendobj\nstartxref\n{}\n%%EOF\n".format(
        table_at, table_at + 1, how, len(data), data, places[table_at][1])


class Reader:
    """Reads what the tool writes, which is always the plainest kind, and nothing else."""

    def __init__(self, data: bytes):
        self.text = data.decode("latin-1")
        start = int(re.search(r"startxref\n([0-9]+)\n%%EOF\n$", self.text).group(1))
        head = re.compile(r"xref\n0 ([0-9]+)\n").match(self.text, start)
        rows = [self.text[head.end() + 20 * at:head.end() + 20 * at + 20] for at in range(int(head.group(1)))]
        assert rows[0] == "0000000000 65535 f \n" and all(re.match(r"[0-9]{10} 00000 n \n$", row) for row in rows[1:])
        self.objects = {}
        for number, row in enumerate(rows[1:], 1):
            found = re.compile("{} 0 obj\n".format(number)).match(self.text, int(row[:10]))
            assert found, "object {} isn't where the table says".format(number)
            self.objects[number] = self.text[found.end():self.text.index("\nendobj\n", found.end())]
        self.trailer = self.text[head.end() + 20 * len(rows):]
        assert "/Size {}".format(len(rows)) in self.trailer

    def ref(self, text: str, key: str) -> int:
        return int(re.search(key + r" ([0-9]+) 0 R", text).group(1))

    @property
    def pages(self) -> list[str]:
        listed = self.objects[self.ref(self.objects[self.ref(self.trailer, "/Root")], "/Pages")]
        kids = [int(each) for each in re.findall(r"([0-9]+) 0 R", re.search(r"/Kids \[([^\]]*)\]", listed).group(1))]
        assert "/Count {} ".format(len(kids)) in listed
        for kid in kids:
            assert "/Parent 2 0 R" in self.objects[kid] and "/Type /Page" in self.objects[kid]
        return [self.objects[kid] for kid in kids]

    def words(self, page: str) -> str:
        stream = self.objects[self.ref(page, "/Contents")]
        head, _, data = stream.partition("\nstream\n")
        data = data[:-len("\nendstream")]
        assert "/Length {}".format(len(data)) in head
        return re.search(r"Td \((.*)\) Tj", data).group(1)


class CombineTests(unittest.TestCase):
    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.folder, self.names = Path(holder.name), itertools.count()

    def combined(self, *texts: str) -> Reader:
        target = self.folder / "all-{}.pdf".format(next(self.names))
        whole = combine.Combined(str(target))
        for text in texts:
            path = self.folder / "{}.pdf".format(next(self.names))          # a new one each time: a virus scanner can still have the last one
            path.write_bytes(text.encode("latin-1"))
            self.assertGreater(whole.add(combine.read(str(path))), 0)
            self.assertNotIn(b"%%EOF", target.read_bytes(), "it is no PDF before the end")
        whole.finish("Sheet Export")
        qpdf = os.environ.get("FORMWORK_QPDF")
        if qpdf:
            done = subprocess.run([qpdf, "--check", str(target)], capture_output=True)
            self.assertEqual(done.returncode, 0, done.stderr)
        return Reader(target.read_bytes())

    def refused(self, text: str) -> str:
        with self.assertRaises(combine.NotCombined) as caught:
            self.combined(table(sheet("one")), text)
        self.assertRegex(str(caught.exception), r"^[a-z].*\w$", "it goes on after a colon")
        return str(caught.exception)

    def test_pages_come_in_order_with_what_they_need(self) -> None:
        made = self.combined(*[table(sheet("sheet {}".format(number))) for number in range(12)])
        self.assertEqual([made.words(page) for page in made.pages], ["sheet {}".format(number) for number in range(12)])
        for page in made.pages:
            self.assertIn("/MediaBox [0 0 612 396]", page)
            self.assertIn("/BaseFont /Helvetica", made.objects[made.ref(page, "/F1")])
        self.assertIn("/Producer (Sheet Export)", made.objects[made.ref(made.trailer, "/Info")])

    def test_all_the_ways_to_say_where_the_objects_are(self) -> None:
        plain = sheet("same")
        for name, text in (("windows", table(plain, line="\r\n")), ("edited", table(sheet("before"), more={4: drawing("same")})), ("gaps", table({**plain, 40: "null"})), ("packed", packed(plain)),
                           ("packed-up", packed(plain, 12)), ("packed-sub", packed(plain, 11, method=1)), ("packed-none", packed(plain, 15, method=0))):
            with self.subTest(name):
                made = self.combined(text, table(sheet("last")))
                self.assertEqual([made.words(page) for page in made.pages], ["same", "last"])

    def test_a_file_for_the_web_has_the_list_of_its_first_page_at_the_top(self) -> None:
        """As Revit writes them: the end points to the list at the top, and that one to the other."""
        objects = sheet("web")
        text = "%PDF-1.6\n"
        first = "xref\n3 3\n{}trailer\n<</Size 6 /Root 1 0 R /Prev {:010}>>\nstartxref\n0\n%%EOF\n"
        begins, places = len(text), {}
        body = len(text) + len(first.format("0" * 60, 0))
        parts = ""
        for number in (3, 4, 5, 1, 2):
            places[number] = body + len(parts)
            parts += "{} 0 obj\n{}\nendobj\n".format(number, objects[number])
        second = body + len(parts)
        text += first.format("".join("{:010} 00000 n \n".format(places[number]) for number in (3, 4, 5)), second) + parts
        text += "xref\n0 3\n0000000000 65535 f \n{}trailer\n<</Size 3>>\nstartxref\n{}\n%%EOF\n".format("".join("{:010} 00000 n \n".format(places[number]) for number in (1, 2)), begins)
        made = self.combined(text)
        self.assertEqual([made.words(page) for page in made.pages], ["web"])

    def test_a_table_can_have_a_second_one_for_newer_programs(self) -> None:
        objects = sheet("both")
        whole = packed(objects, inside=(5,))
        start = int(re.search(r"startxref\n([0-9]+)", whole).group(1))
        body = whole[:whole.rindex("startxref")]
        places = [body.index("\n{} 0 obj".format(number)) + 1 for number in (1, 2, 3, 4)]
        at = len(body)
        body += "xref\n0 5\n0000000000 65535 f \n{}trailer\n<</Size 8 /Root 1 0 R /XRefStm {}>>\nstartxref\n{}\n%%EOF\n".format("".join("{:010} 00000 n \n".format(place) for place in places), start, at)
        made = self.combined(body)
        self.assertIn("/BaseFont /Helvetica", made.objects[made.ref(made.pages[0], "/F1")])

    def test_what_a_page_has_from_the_ones_above_it_goes_with_it(self) -> None:
        objects = {1: "<</Type /Catalog /Pages 2 0 R>>", 2: "<</Type /Pages /Kids [6 0 R 3 0 R] /Count 3 /MediaBox [0 0 100 100] /Rotate 90 /Resources <</Font <</F1 5 0 R>>>>>>",
                   3: "<</Type /Page /Parent 2 0 R /Contents 4 0 R /Rotate 0>>", 4: drawing("third"), 5: "<</Type /Font /BaseFont /Helvetica>>",
                   6: "<</Type /Pages /Parent 2 0 R /Kids [7 0 R 8 0 R] /Count 2 /MediaBox [0 0 200 200]>>", 7: "<</Type /Page /Parent 6 0 R /Contents 9 0 R>>",
                   8: "<</Type /Page /Parent 6 0 R /Contents 10 0 R /CropBox [1 1 9 9]>>", 9: drawing("first"), 10: drawing("second")}
        made = self.combined(table(objects))
        self.assertEqual([made.words(page) for page in made.pages], ["first", "second", "third"])
        first, second, third = made.pages
        for page, box, turned in ((first, "200", 90), (second, "200", 90), (third, "100", 0)):
            self.assertIn("/MediaBox [0 0 {0} {0}]".format(box), page)
            self.assertIn("/Rotate {}".format(turned), page)
            self.assertIn("/Helvetica", made.objects[made.ref(page, "/F1")])
        self.assertIn("/CropBox [1 1 9 9]", second)
        self.assertEqual(sum("/Helvetica" in each for each in made.objects.values()), 1, "what two pages share is there once")

    def test_drawings_are_copied_byte_for_byte(self) -> None:
        data = "".join(chr(value) for value in range(256)) * 9 + "endstream endobj 7 0 R (("
        objects = sheet("x")
        objects[5] = "<</Type /Font /Subtype /Type1 /BaseFont /Helvetica /File 7 0 R>>"
        objects[6] = str(len(data))
        objects[7] = "<</Any /Thing /Length 6 0 R>>\nstream\r\n{}\r\nendstream".format(data)
        made = self.combined(table(objects), table(sheet("y")))
        stream = made.text[made.text.index("/Any /Thing"):]
        self.assertIn("/Length {}>>\nstream\n{}\nendstream".format(len(data), data), stream)

    def test_texts_keep_their_brackets(self) -> None:
        objects = sheet("x")
        words = r"(a (nested \) one) 7 0 R \\) /Hex <0a 1B> /Odd#20Name 2 /Real -.5 /Yes true /No null /List [1 2 [3 5 0 R] (]) /N] /Comment 1 % 5 0 R" + "\n"
        objects[5] = "<</Type /Font /Text {} /Last (\\\n)>>".format(words)
        made = self.combined(table(objects))
        font = made.objects[made.ref(made.pages[0], "/F1")]
        self.assertIn(r"/Text (a (nested \) one) 7 0 R \\)", font)
        self.assertIn("/Hex <0a 1B>", font)
        self.assertIn("/Odd#20Name 2", font)
        self.assertRegex(font, r"/List \[1 2 \[3 [0-9]+ 0 R\] \(\]\) /N\]")
        self.assertIn("/Real -.5", font)
        self.assertNotIn("%", font)

    def test_a_long_object_is_read_to_its_end(self) -> None:
        """The reader looks at a small piece of the file first, and at a larger one when that isn't enough. The backslash lies on the edge of the first piece."""
        for length in (1010, 40000, 1200000):
            objects = sheet("x")
            objects[5] = "<</Type /Font /Text (" + "\\)" * (length // 2) + ") /Next 6 0 R>>"
            objects[6] = "(found)"
            made = self.combined(table(objects))
            self.assertEqual(made.objects[made.ref(made.objects[made.ref(made.pages[0], "/F1")], "/Next")], "(found)")

    def test_links_go_to_the_page_in_the_same_file(self) -> None:
        objects = {1: "<</Type /Catalog /Pages 2 0 R>>", 2: "<</Type /Pages /Kids [3 0 R 4 0 R] /Count 2>>", 3: "<</Type /Page /Parent 2 0 R /Contents 5 0 R /Annots [6 0 R] /StructParents 0 /B [8 0 R] {}>>".format(PAPER),
                   4: "<</Type /Page /Parent 2 0 R /Contents 7 0 R {}>>".format(PAPER), 5: drawing("from"), 6: "<</Type /Annot /Subtype /Link /Rect [0 0 9 9] /P 3 0 R /Dest [4 0 R /Fit]>>",
                   7: drawing("to"), 8: "<</Type /Bead>>"}
        made = self.combined(table(sheet("before")), table(objects))
        pages = {made.words(page): page for page in made.pages}
        self.assertEqual(list(pages), ["before", "from", "to"])
        link = made.objects[int(re.search(r"/Annots \[([0-9]+) 0 R\]", pages["from"]).group(1))]
        self.assertEqual(made.objects[int(re.search(r"/Dest \[([0-9]+) 0 R /Fit\]", link).group(1))], pages["to"])
        self.assertEqual(made.objects[made.ref(link, "/P")], pages["from"])
        self.assertNotIn("/StructParents", pages["from"])
        self.assertNotIn("/B ", pages["from"])

    def test_an_object_that_is_missing_is_nothing(self) -> None:
        objects = sheet("x")
        objects[5] = "<</Type /Font /Gone 77 0 R>>"
        made = self.combined(table(objects))
        self.assertEqual(made.objects[made.ref(made.objects[made.ref(made.pages[0], "/F1")], "/Gone")], "null")

    def test_a_reference_can_have_a_comment_in_it(self) -> None:
        objects = sheet("said")
        objects[3] = objects[3].replace("/Contents 4 0 R", "/Contents [4 % the drawing\n0 % still\nR]")
        made = self.combined(table(sheet("before")), table(objects))
        self.assertEqual(made.words(made.pages[1].replace("[", "").replace("]", "")), "said")

    def test_newer_programs_find_what_the_plain_list_calls_free(self) -> None:
        objects = sheet("both")
        whole = packed(objects, inside=(5,))
        start = int(re.search(r"startxref\n([0-9]+)", whole).group(1))
        body = whole[:whole.rindex("startxref")]
        rows = "".join("{:010} 00000 n \n".format(body.index("\n{} 0 obj".format(number)) + 1) for number in (1, 2, 3, 4)) + "0000000000 65535 f \n"
        at = len(body)
        made = self.combined(body + "xref\n0 6\n0000000000 65535 f \n{}trailer\n<</Size 8 /Root 1 0 R /XRefStm {}>>\nstartxref\n{}\n%%EOF\n".format(rows, start, at))
        self.assertIn("/BaseFont /Helvetica", made.objects[made.ref(made.pages[0], "/F1")])

    def test_a_page_never_loses_its_drawing_without_a_word(self) -> None:
        for number, content in ((4, "null"), (4, "<</Length 3>>"), (4, "[5 0 R]"), (3, "/Contents 77 0 R"), (3, "/Contents [4 0 R 77 0 R]"), (3, "/Contents [4 0 R (x)]")):
            objects = sheet("x")
            objects[number] = content if number == 4 else objects[3].replace("/Contents 4 0 R", content)
            self.assertEqual(self.refused(table(objects)), "a page in it has lost its drawing")
        for content in ("/Contents [4 0 R 4 0 R]", "/Contents 6 0 R", "/Rotate 0"):          # several parts, a list of its own, and an empty sheet
            objects = sheet("x")
            objects[3], objects[6] = objects[3].replace("/Contents 4 0 R", content), "[4 0 R]"
            self.assertEqual(len(self.combined(table(objects)).pages), 1)

    def test_a_file_that_is_too_large(self) -> None:
        path = self.folder / "large.pdf"
        path.write_bytes(table(sheet("x")).encode("latin-1"))
        with unittest.mock.patch.object(combine, "LARGEST", 100), self.assertRaisesRegex(combine.NotCombined, "^it is too large$"):
            combine.read(str(path))
        whole = combine.Combined(str(self.folder / "all.pdf"))
        with unittest.mock.patch.object(combine, "FARTHEST", 10), self.assertRaisesRegex(combine.NotCombined, "^together they are larger than a PDF can be$"):
            whole.add(combine.read(str(path)))

    def test_an_object_that_was_taken_out_is_nothing(self) -> None:
        objects = sheet("x")
        objects[5] = "<</Type /Font /Gone 6 0 R>>"
        objects[6] = "(taken out)"
        whole = table(objects)
        place = "{:010} 00000 n".format(whole.index("6 0 obj"))
        made = self.combined(whole.replace(place, place[:-1] + "f"))
        self.assertEqual(made.objects[made.ref(made.objects[made.ref(made.pages[0], "/F1")], "/Gone")], "null")

    def test_a_page_that_doesnt_say_that_it_is_one(self) -> None:
        objects = sheet("x")
        objects[3] = objects[3].replace("/Type /Page ", "")
        self.assertEqual(len(self.combined(table(objects)).pages), 1)

    def test_an_object_that_is_another_one_is_refused(self) -> None:
        whole = table(sheet("x"))
        font, drawn = ["{:010} 00000 n".format(whole.index("\n{} 0 obj".format(number)) + 1) for number in (5, 4)]
        self.assertEqual(self.refused(whole.replace(font, drawn)), "an object isn't where it should be")
        whole = packed(sheet("x"))
        data = re.search(r"/W \[1 3 1\].*?stream\n(.*?)\nendstream", whole, re.S).group(1)
        rows = zlib.decompress(data.encode("latin-1"))
        swapped = zlib.compress(rows[:5] + rows[10:15] + rows[5:10] + rows[15:]).decode("latin-1")
        self.assertEqual(self.refused(whole.replace("/Length {}>>\nstream\n{}".format(len(data), data), "/Length {}>>\nstream\n{}".format(len(swapped), swapped))), "an object isn't where it should be")

    def test_an_object_of_another_generation_is_refused(self) -> None:
        """The list and the object itself both say which one it is."""
        whole, wrong = table(sheet("x")), "an object isn't where it should be"
        self.assertEqual(self.refused(whole.replace("5 0 obj", "5 1 obj")), wrong)
        place = "{:010} 0000".format(whole.index("\n5 0 obj") + 1)
        later = whole.replace(place + "0", place + "1").replace("5 0 obj", "5 1 obj")
        self.assertEqual(self.refused(later), wrong, "nothing asks for that one")
        self.assertEqual(self.refused(later.replace("5 0 R", "5 1 R").replace("5 1 obj", "5 0 obj")), wrong)
        self.assertEqual(self.combined(later.replace("5 0 R", "5 1 R")).words(self.combined(later.replace("5 0 R", "5 1 R")).pages[0]), "x")

    def test_a_list_that_leads_to_itself_ends(self) -> None:
        whole = table(sheet("x"), trailer=" /Prev 0000000000")
        self.assertEqual(self.refused(whole.replace("/Prev 0000000000", "/Prev {:010}".format(whole.index("xref\n")))), "its list of objects is damaged")

    def test_what_would_be_lost_is_refused(self) -> None:
        for entry, why in (("/OCProperties <</OCGs []>>", "layers"), ("/AcroForm 5 0 R", "fields to fill in"), ("/OutputIntents [5 0 R]", "color profile")):
            objects = sheet("x")
            objects[1] = objects[1].replace(">>", " " + entry + ">>")
            self.assertIn(why, self.refused(table(objects)))
        objects[1] = objects[1].replace("[5 0 R]", "null")
        self.combined(table(objects))
        self.assertEqual(self.refused(table(sheet("x"), trailer="/Encrypt 5 0 R")), "it is protected")

    def test_a_damaged_file_is_refused(self) -> None:
        whole = table(sheet("x"))
        objects = sheet("x")
        for name, text in {
            "nothing": "", "no PDF": "GIF89a" + whole, "cut": whole[:-30], "half": whole[:200], "place": whole.replace("startxref\n", "startxref\n9"), "table": whole.replace(" n \n", " x \n"),
            "moved": whole.replace("%PDF-1.4\n", "%PDF-1.4\n%\n"), "length": table({**objects, 4: drawing("x").replace("/Length 3", "/Length 4")}), "no length": table({**objects, 4: "<<>>\nstream\nx\nendstream"}),
            "open": table({**objects, 5: "<</Text (no end>>"}), "odd": table({**objects, 5: "<</Type>>"}), "key": table({**objects, 5: "<<(Type) 1>>"}), "close": table({**objects, 5: ">>"}),
            "deep": table({**objects, 5: "[" * 500 + "]" * 500}), "no root": whole.replace("/Root 1 0 R", "/Root 1"), "no pages": table({**objects, 1: "<</Type /Catalog>>"}),
            "empty": table({**objects, 2: "<</Type /Pages /Kids [] /Count 0>>"}), "circle": table({**objects, 2: "<</Type /Pages /Kids [2 0 R] /Count 1>>"}), "kids": table({**objects, 2: "<</Type /Pages /Kids 7>>"}),
            "up": table({**objects, 5: "<</Up 2 0 R>>"}), "old": table({**objects, 5: "<</Old 4 3 R>>"}), "packed old": packed({**objects, 4: drawing("x", " /Old 5 1 R")}),
            "own length": table({**objects, 4: "<</Length 4 0 R>>\nstream\nx\nendstream"}), "each other": table({**objects, 4: "<</Length 6 0 R>>\nstream\nx\nendstream", 6: "<</Length 4 0 R>>\nstream\nx\nendstream"}),
            "no list": table({**objects, 2: "<</Type /Pages /Count 1>>"}), "word": table({**objects, 5: "[R]"}), "words": table({**objects, 5: "[/A /B R]"}), "whole": table({**objects, 5: "<</Up 1 0 R>>"}), "round": table({**objects, 2: "<</Type /Pages /Kids 6 0 R>>", 6: "6 0 R"}),
            "loop": table(objects, trailer="/Prev 9"), "stream": packed(objects).replace("/FlateDecode /Length", "/LZWDecode /Length"), "method": packed(objects, 12, method=4),
            "number": packed(objects).replace("/N 4", "/N 2"), "width": packed(objects, 12).replace("/Columns 5", "/Columns 4"), "trailer": whole.replace("trailer\n<<", "trailer\n[<<").replace("0 R >>", "0 R >>]"),
        }.items():
            with self.subTest(name):
                self.refused(text)

    def test_objects_that_need_each_other_first_are_noticed_at_once(self) -> None:
        """IronPython would go on until the memory is full, and Revit with it."""
        for four, six in (("4", "1"), ("6", "4")):
            objects = {**sheet("x"), 4: "<</Length {} 0 R>>\nstream\nx\nendstream".format(four), 6: "<</Length {} 0 R>>\nstream\nx\nendstream".format(six)}
            self.assertEqual(self.refused(table(objects)), "its objects name each other in a circle")
        self.assertEqual(self.refused(table({**sheet("x"), 5: "[" * 500 + "]" * 500})), "its objects are nested too deeply")

    def test_nothing_holds_the_file_between_two_sheets(self) -> None:
        target = self.folder / "all.pdf"
        whole = combine.Combined(str(target))
        whole.add(table(sheet("x")))
        target.rename(self.folder / "moved.pdf")

    def test_a_file_that_something_else_was_at(self) -> None:
        """A page that is gone would be gone without a word."""
        target = self.folder / "all.pdf"
        for go_on in (lambda whole: whole.add(table(sheet("y"))), lambda whole: whole.finish("x")):
            whole = combine.Combined(str(target))
            whole.add(table(sheet("x")))
            with target.open("ab") as stream:
                stream.write(b"more")
            with self.assertRaisesRegex(combine.NotCombined, "changed by something else"):
                go_on(whole)
            target.unlink()
            with self.assertRaises(IOError):
                go_on(whole)
            self.assertFalse(target.exists(), "it isn't begun again in the middle")

    @unittest.skipUnless(os.environ.get("FORMWORK_PDFS"), "FORMWORK_PDFS names no folder of PDFs")
    def test_real_files(self) -> None:
        done = 0
        for path in sorted(Path(os.environ["FORMWORK_PDFS"]).rglob("*.pdf")):
            try:
                self.combined(path.read_bytes().decode("latin-1"))
                done += 1
            except combine.NotCombined as reason:
                print("refused:", reason, file=sys.stderr)
        self.assertGreater(done, 0)


if __name__ == "__main__":
    unittest.main()
