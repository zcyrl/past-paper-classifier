"""Offline tests for the 2026-12-24 accuracy update (no papers needed).

0620 topic sorting: what a question asks beats the substances it mentions (core/subject_algo.py ChemOAnalyzer._ASKS).
Cutting (core/extract.py): the Qualitative Analysis Notes are never part of a question, rows of a results table are
not question numbers, and a hidden control character before a question number doesn't hide the question.
Accuracy on the real library is measured with tools/cv_topics.py.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PROBE = r"""
import json, os, sys, tempfile
sys.path.insert(0, os.getcwd())
import pymupdf
from core import extract as E
from pathlib import Path
E.CLEAN = Path(tempfile.mkdtemp())      # never write a made-up paper into the real library's clean copies
from core.classify import Classifier
A = Classifier(examples=[]).analyzer
opts = "\nA one\nB two\nC three\nD four"
asks = {
    "anode": ("Aluminium is extracted from bauxite dissolved in molten cryolite. Which equation represents the reaction at the anode?", 2019),
    "air": ("Which process is used to separate nitrogen and oxygen from air?", 2019),
    "yield": ("Ammonia is manufactured in the Haber process. The forward reaction is exothermic. Which conditions give the highest yield? pressure temperature", 2019),
    "shells": ("Which diagram shows the arrangement of outer shell electrons in a molecule of methanol?", 2019),
    "balance": ("Iron(III) oxide reacts with carbon monoxide in the blast furnace. Which values of x, y and z balance the equation?", 2019),
    "pure_old": ("Which test is used to show that a sample of water is pure?", 2019),
    "pure_new": ("Which test is used to show that a sample of water is pure?", 2025),
    "metals_kept": ("Which statement about the extraction of iron from hematite in the blast furnace is correct?", 2019),
}
out = {"asks": {k: A.predict(t + opts, y, "mcq", 20)[0] for k, (t, y) in asks.items()}}

def paper(pages):
    d = pymupdf.open()
    d.new_page(width=595, height=842).insert_text((60, 200), "CHEMISTRY", fontsize=12)
    for items in pages:
        p = d.new_page(width=595, height=842)
        for x, y, text, bold in items:
            p.insert_text((x, y), text, fontsize=11, fontname="hebo" if bold else "helv")
    path = os.path.join(tempfile.mkdtemp(), "9701_m19_qp_52.pdf")
    d.save(path)
    return path

rows = [(50, 300 + 20 * i, str(i + 2), True) for i in range(4)] + [
    (150 + 80 * j, 300 + 20 * i, v, False) for i in range(4) for j, v in enumerate(("25.0", "12.50", "5.00"))]
table = paper([[(50, 80, "1", True), (80, 80, "Hydrogen peroxide reacts with iodide ions.", False)] + rows,
               [(50, 80, "2", True), (80, 80, "A student electrolyses copper sulfate solution.", False)]])
out["table_plain"] = len(E.extract_qp(table, "pae")[1])
qs = E.extract_qp(table, "pae", n_expected=2)[1]
out["table"] = [q["qnum"] for q in qs]
out["table_q2"] = "electrolyses" in qs[-1]["text"]
notes = paper([[(50, 80, "1", True), (80, 80, "Use the Qualitative Analysis Notes to identify the ions in FA 1.", False)],
               [(50, 80, "2", True), (80, 80, "Test a sample of the gas.", False)],
               [(200, 80, "Qualitative Analysis Notes", True), (50, 110, "1", True), (80, 110, "Reactions of aqueous cations", True)],
               [(50, 80, "3", True), (80, 80, "Tests for gases", True), (80, 110, "gas test and test result", False)]])
qs = E.extract_qp(notes, "prac")[1]
out["notes"] = [(q["qnum"], len(q["segs"])) for q in qs]
print(json.dumps(out))
"""


def probe(subject: str) -> dict:
    env = {**os.environ, "CLASSIFIER_SUBJECT": subject}
    r = subprocess.run([sys.executable, "-c", PROBE], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise AssertionError(r.stderr[-1500:])
    return json.loads(r.stdout.strip().splitlines()[-1])


class AccuracyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chem_o, cls.chem_a = probe("chem_o"), probe("chem_a")

    def test_asks_beat_mentions(self):
        self.assertEqual(self.chem_o["asks"], {
            "anode": "Electrochemistry",
            "air": "Separation & Purification",
            "yield": "Reversible Reactions & Equilibrium",
            "shells": "Bonding & Structure",
            "balance": "Stoichiometry & the Mole",
            "pure_old": "Separation & Purification",
            "pure_new": "Chemistry of the Environment",       # moved there in the 2023 syllabus
            "metals_kept": "Metals",
        })

    def test_table_rows_are_not_questions(self):
        self.assertGreater(self.chem_a["table_plain"], 2)      # the mistake the mark scheme count corrects
        self.assertEqual(self.chem_a["table"], [1, 2])
        self.assertTrue(self.chem_a["table_q2"])

    def test_analysis_notes_are_dropped(self):
        for got in (self.chem_o, self.chem_a):
            self.assertEqual(got["notes"], [[1, 1], [2, 1]])


ASKS_PROBE = r"""
import json, os, sys
sys.path.insert(0, os.getcwd())
from core.classify import Classifier
A = Classifier(examples=[]).analyzer
print(json.dumps([A.predict(t, 2024, c, 5)[0] for t, c in json.loads(sys.argv[1])]))
"""


class OtherSubjects(unittest.TestCase):
    def check(self, subject, cases):
        env = {**os.environ, "CLASSIFIER_SUBJECT": subject}
        r = subprocess.run([sys.executable, "-c", ASKS_PROBE, json.dumps([c[:2] for c in cases])],
                           cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        for (text, _, want), got in zip(cases, json.loads(r.stdout.strip().splitlines()[-1])):
            self.assertTrue(got.startswith(want), f"{text!r}: {got} instead of {want}")

    def test_physics(self):
        opts = "\nA one\nB two\nC three\nD four"
        self.check("physics", [
            ("A block of weight 16 N rests on a flat surface. What is the pressure at the base of the block due to its weight?" + opts, "mcq", "Pressure"),
            ("Which combination of two gates will result in the truth table shown?" + opts, "mcq", "Electric circuits"),
            ("A wire is moved in the region between the poles of a magnet. A current is induced in the wire. In which direction is the wire moved? induced current" + opts, "mcq", "Electromagnetic effects"),
        ])

    def test_maths(self):
        self.check("maths", [
            ("Here is a right-angled triangle. 6.5 cm x cm 42\u00b0 Work out the value of x. Give your answer correct to 3 significant figures.", "theory", "Trigonometry"),
            ("t = 14 correct to 2 significant figures. Work out the lower bound for the value of k.", "theory", "Degree of accuracy"),
            ("Show that 3 5 7 \u00f7 1 5 8 = 2 2 7", "theory", "Fractions"),
            ("Pasha invests 50 000 dollars for 4 years. He gets 1.3% per year compound interest. Give your answer correct to the nearest dollar.", "theory", "Percentages"),
        ])


if __name__ == "__main__":
    unittest.main()
