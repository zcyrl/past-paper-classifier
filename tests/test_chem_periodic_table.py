"""Offline tests for the 2026-12-24 periodic table + cut-off questions update (no papers needed).

Cutting (core/extract.py): the Section B answer key of old 9701 Paper 1s goes to every question under it, the last line
above the footer, vertical strokes and labels in the page margin are kept. Tests (core/exam_pdf.py): every chemistry
subject ends with its board's Periodic Table, other subjects don't.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CUTTING = r"""
import json, os, sys, tempfile
sys.path.insert(0, os.getcwd())
import pymupdf
from core import extract as E
from pathlib import Path
E.CLEAN = Path(tempfile.mkdtemp())      # never write a made-up paper into the real library's clean copies

def paper(pages, name):
    d = pymupdf.open()
    d.new_page(width=595, height=842).insert_text((60, 200), "CHEMISTRY", fontsize=12)
    for items, lines in pages:
        p = d.new_page(width=595, height=842)
        for x, y, text, bold in items:
            p.insert_text((x, y), text, fontsize=11, fontname="hebo" if bold else "helv")
        for a, b in lines:
            p.draw_line(a, b)
    path = os.path.join(tempfile.mkdtemp(), name)
    d.save(path)
    return path

key = lambda y: [(50, y, "The responses A to D should be selected on the basis of", False),
                 (80, y + 40, "1, 2 and 3 are correct", False),
                 (50, y + 80, "No other combination of statements is used as a correct response.", False)]
q = lambda n, y: [(50, y, str(n), True), (72, y, f"Question number {n} text", False)]
src = paper([(q(1, 80) + q(2, 200), []),
             ([(270, 80, "Section B", True)] + key(120) + [(50, 225, "Use of the Data Booklet may be appropriate for some questions.", False)]
              + q(3, 280) + q(4, 400), []),
             (key(80) + q(5, 200), [])], "9701_s19_qp_12.pdf")
qs = {x["qnum"]: x for x in E.extract_qp(src, "mcq")[1]}
out = {"segs": {n: [s[0] for s in x["segs"]] for n, x in qs.items()},
       "key_in_text": [n for n, x in qs.items() if "combination" in x["text"] or "Section B" in x["text"]],
       "key_top": [qs[3]["segs"][-1][2], qs[5]["segs"][-1][2]], "key_bottom": qs[3]["segs"][-1][4]}

src = paper([(q(1, 80) + [(20, 300, "amount", False), (500, 790.5, "[3]", False),
                          (50, 804, "\u00a9 UCLES 2023", False)], []),
             (q(2, 80), [((200, 84), (200, 130))])], "9701_s23_qp_41.pdf")
qs = {x["qnum"]: x for x in E.extract_qp(src, "a2")[1]}
out["last_line"] = "[3]" in qs[1]["text"]
out["left"] = qs[1]["segs"][0][1]
out["stroke_bottom"] = qs[2]["segs"][0][4]
print(json.dumps(out))
"""

TABLE = r"""
import json, os, sys
sys.path.insert(0, os.getcwd())
import pymupdf
from core import exam_pdf as X
doc = pymupdf.open()
doc.new_page()
X.periodic_table_page(doc)
p = doc[-1]
area = [im["bbox"] for im in p.get_image_info()]
print(json.dumps({"pages": len(doc), "portrait": p.rect.height > p.rect.width,
                  "content": len(p.get_text()) > 500 or bool(area), "text": p.get_text()}))
"""


def run(code, subject):
    r = subprocess.run([sys.executable, "-W", "ignore", "-c", code], cwd=ROOT, text=True, capture_output=True,
                       env={**os.environ, "CLASSIFIER_SUBJECT": subject})
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.strip().splitlines()[-1])


class Cutting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = run(CUTTING, "chem_a")

    def test_section_b_key_goes_to_its_questions(self):
        self.assertEqual(self.r["segs"], {"1": [1], "2": [1], "3": [2, 2], "4": [2, 2], "5": [3, 3]})
        self.assertEqual(self.r["key_in_text"], [])
        self.assertLess(self.r["key_top"][1], 80)
        self.assertTrue(100 < self.r["key_top"][0] < 120 and 200 < self.r["key_bottom"] < 212)

    def test_nothing_cut_at_the_edges(self):
        self.assertTrue(self.r["last_line"], "the line right above the footer is lost")
        self.assertLess(self.r["left"], 20.5, "axis label in the margin is cut")
        self.assertGreater(self.r["stroke_bottom"], 130, "a vertical stroke is cut")


class PeriodicTable(unittest.TestCase):
    def test_every_chemistry_subject_and_no_other(self):
        sys.path.insert(0, str(ROOT))
        from core.subjects import SUBJECTS
        for key, info in SUBJECTS.items():
            with self.subTest(info["code"]):
                r = run(TABLE, key)
                chem = "Chemistry" in info["name"]
                self.assertEqual(r["pages"], 2 if chem else 1)
                if chem:
                    self.assertTrue(r["portrait"] and r["content"])
                    self.assertNotIn("DO NOT WRITE", r["text"].upper())


if __name__ == "__main__":
    unittest.main()
