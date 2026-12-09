"""PDF extractor (core/pdf_extract.py, tools/pdf_extract.py): builds a small PDF with every kind of content,
extracts it and checks the Markdown. Runs in about a second; needs no downloaded papers.

    ~/.cache/past-paper-classifier/venv/bin/python -m unittest tests.test_pdf_extract -v
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402

from core.pdf_extract import extract_pdf  # noqa: E402


def build_pdf(path: Path):
    doc = pymupdf.open()
    for n in range(1, 5):
        page = doc.new_page(width=595, height=842)
        page.insert_text((60, 40), "Chemistry Revision Notes", fontsize=9)       # repeated header
        page.insert_text((280, 815), f"Page {n}", fontsize=9)                     # repeated footer
        if n == 1:
            page.insert_text((60, 90), "Rates of Reaction", fontsize=20)          # heading
            page.insert_text((60, 125), "The rate of a reaction is the change in concentration per unit time.", fontsize=11)
            # subscript written as its own small text object over a blank, like Save My Exams notes
            page.insert_text((60, 150), "Water is H O and sulfuric acid is H SO  here.", fontsize=11)
            w = pymupdf.get_text_length("Water is H", fontsize=11)
            page.insert_text((60 + w, 152.5), "2", fontsize=8)
            w2 = pymupdf.get_text_length("Water is H O and sulfuric acid is H", fontsize=11)
            page.insert_text((60 + w2, 152.5), "2", fontsize=8)
            w3 = pymupdf.get_text_length("Water is H O and sulfuric acid is H SO", fontsize=11)
            page.insert_text((60 + w3, 152.5), "4", fontsize=8)
            # superscript
            page.insert_text((60, 175), "Units: mol dm   s", fontsize=11)
            w = pymupdf.get_text_length("Units: mol dm", fontsize=11)
            page.insert_text((60 + w, 171), "-3", fontsize=8)
            # character bullets
            page.insert_text((60, 205), "• First bullet point", fontsize=11)
            page.insert_text((60, 222), "• Second bullet point", fontsize=11)
            # drawn bullets (small filled squares, as in Save My Exams notes)
            for y in (250, 267):
                page.draw_rect(pymupdf.Rect(62, y - 6, 66, y - 2), color=None, fill=(0, 0, 0))
            page.insert_text((74, 250), "Drawn bullet one", fontsize=11)
            page.insert_text((74, 267), "Drawn bullet two", fontsize=11)
        if n == 2:
            # a ruled table
            x0, y0, cw, rh = 60, 80, 120, 22
            rows = [["Experiment", "Rate"], ["1", "3.0"], ["2", "6.0"]]
            for r, row in enumerate(rows):
                for c, txt in enumerate(row):
                    rect = pymupdf.Rect(x0 + c * cw, y0 + r * rh, x0 + (c + 1) * cw, y0 + (r + 1) * rh)
                    page.draw_rect(rect, color=(0, 0, 0), width=0.8)
                    page.insert_text((rect.x0 + 5, rect.y1 - 7), txt, fontsize=10)
            # a boxed panel of text
            page.draw_rect(pymupdf.Rect(55, 200, 540, 260), color=(0.2, 0.4, 0.9), width=1)
            page.insert_text((65, 220), "Worked Example", fontsize=11)
            page.insert_text((65, 240), "Calculate the rate when the concentration doubles.", fontsize=10)
        if n == 3:
            # a vector diagram: an atom, with a label on it
            sh = page.new_shape()
            sh.draw_circle((300, 200), 60)
            sh.draw_circle((300, 200), 30)
            sh.draw_bezier((200, 300), (250, 250), (350, 350), (400, 300))
            sh.draw_line((360, 200), (430, 160))
            sh.finish(color=(0, 0, 0), width=1)
            sh.commit()
            page.insert_text((290, 204), "nucleus", fontsize=8)
            page.insert_text((60, 400), "The diagram above shows an atom.", fontsize=11)
            # an embedded picture
            pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 64, 48), False)
            pix.set_rect(pix.irect, (200, 30, 30))
            page.insert_image(pymupdf.Rect(60, 450, 220, 570), pixmap=pix)
            page.add_text_annot((400, 450), "Check this value")
        if n == 4:
            page.insert_text((60, 90), "Summary", fontsize=20)
            page.insert_text((60, 120), "Everything on the last page.", fontsize=11)
    doc.save(str(path))


class PdfExtract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls.tmp.name)
        cls.pdf = tmp / "sample notes.pdf"
        build_pdf(cls.pdf)
        cls.report = extract_pdf(cls.pdf, tmp / "out")
        cls.md = Path(cls.report.markdown).read_text(encoding="utf-8")
        cls.out = Path(cls.report.markdown).parent

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_files_written(self):
        self.assertTrue(self.out.joinpath("sample notes.md").exists())
        data = json.loads(Path(self.report.json).read_text(encoding="utf-8"))
        self.assertEqual(len(data["pages"]), 4)
        self.assertEqual(self.report.pages, 4)

    def test_headings_and_text(self):
        self.assertIn("# Rates of Reaction", self.md)
        self.assertIn("# Summary", self.md)
        self.assertIn("The rate of a reaction is the change in concentration per unit time.", self.md)
        self.assertIn("Everything on the last page.", self.md)

    def test_sub_and_superscripts_merged_into_their_line(self):
        self.assertIn("H<sub>2</sub>O", self.md)
        self.assertIn("H<sub>2</sub>SO<sub>4</sub>", self.md)
        self.assertIn("dm<sup>-3</sup>", self.md)

    def test_bullets(self):
        self.assertIn("- First bullet point", self.md)
        self.assertIn("- Second bullet point", self.md)
        self.assertNotIn("•", self.md)
        self.assertIn("- Drawn bullet one", self.md)
        self.assertIn("- Drawn bullet two", self.md)

    def test_table(self):
        self.assertIn("| Experiment | Rate |", self.md)
        self.assertIn("| 2 | 6.0 |", self.md)

    def test_boxed_text_is_a_quote_not_a_picture(self):
        self.assertIn("> Worked Example", self.md)
        self.assertIn("> Calculate the rate when the concentration doubles.", self.md)

    def test_diagram_picture_and_note(self):
        self.assertEqual(self.report.figures, 1, self.md)
        self.assertIn("![Diagram, page 3](images/p0003-fig01.png)", self.md)
        self.assertIn("*Text in the diagram:* nucleus", self.md)
        self.assertEqual(self.report.images, 1)
        imgs = sorted(p.name for p in self.out.joinpath("images").iterdir())
        self.assertIn("p0003-fig01.png", imgs)
        self.assertTrue(any(n.startswith("p0003-img01") for n in imgs), imgs)
        self.assertIn("Check this value", self.md)

    def test_repeated_header_and_footer_removed(self):
        self.assertNotIn("Chemistry Revision Notes", self.md)
        self.assertNotIn("Page 2", self.md)

    def test_reading_order(self):
        self.assertLess(self.md.index("Rates of Reaction"), self.md.index("| Experiment"))
        self.assertLess(self.md.index("p0003-fig01"), self.md.index("The diagram above shows an atom."))

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as out:
            r = subprocess.run([sys.executable, str(ROOT / "tools" / "pdf_extract.py"), str(self.pdf),
                                "-o", out, "--pages", "1-2", "-q"], capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("1/1 PDFs extracted", r.stdout)
            md = Path(out, "sample notes", "sample notes.md").read_text(encoding="utf-8")
            self.assertIn("Rates of Reaction", md)
            self.assertNotIn("<!-- page 3 -->", md)


def build_outlined_pdf(path: Path):
    """A page whose letters are drawn as shapes (what printing to PDF from an iPhone does), with one symbol,
    a Δ, kept as real text on top, like those PDFs keep Δ and θ."""
    src = pymupdf.open()
    page = src.new_page(width=595, height=842)
    page.insert_text((60, 120), "Enthalpy Change of Solution", fontsize=22)
    page.insert_text((60, 170), "The standard enthalpy change of solution is the enthalpy change", fontsize=12)
    page.insert_text((60, 188), "when one mole of an ionic substance dissolves in water.", fontsize=12)
    page.insert_text((60, 230), "  H can be exothermic or endothermic.", fontsize=12)
    svg = page.get_svg_image(text_as_path=True)
    out = pymupdf.open(stream=pymupdf.open("svg", svg.encode()).convert_to_pdf(), filetype="pdf")
    out[0].insert_font(fontname="greek", fontbuffer=pymupdf.Font("cjk").buffer)
    out[0].insert_text((60, 230), "\u0394", fontsize=12, fontname="greek")
    out.save(str(path))


@unittest.skipUnless(shutil.which("tesseract"), "needs Tesseract OCR")
class OutlinedText(unittest.TestCase):
    def test_letters_drawn_as_shapes_are_read_with_ocr(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "outlined.pdf"
            build_outlined_pdf(pdf)
            rep = extract_pdf(pdf, Path(tmp) / "out", jobs=1)
            md = Path(rep.markdown).read_text(encoding="utf-8")
            self.assertEqual(rep.outlined_pages, [1])
            self.assertEqual(rep.ocr_pages, [1])
            self.assertIn("Enthalpy Change of Solution", md)
            self.assertIn("ionic substance dissolves", md)
            self.assertIn("\u0394H can be exothermic", md.replace("\u0394 H", "\u0394H"))
            self.assertEqual(rep.figures, 0, md)   # the drawn letters are text, not a diagram


class Parallel(unittest.TestCase):
    def test_jobs_give_the_same_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "p.pdf"
            build_pdf(pdf)
            one = Path(extract_pdf(pdf, Path(tmp) / "a", jobs=1).markdown).read_text(encoding="utf-8")
            two = Path(extract_pdf(pdf, Path(tmp) / "b", jobs=2).markdown).read_text(encoding="utf-8")
            self.assertEqual(one, two)


if __name__ == "__main__":
    unittest.main()
