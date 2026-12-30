"""Offline tests for the 2026-12-30 update (no papers needed): older questions are checked against the current syllabus
when a test is planned, and a unit that another paper of the test covers is not a warning.

Each subject runs in its own process (the subject is fixed at import), on a made-up library.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

HEAD = r"""
import json, os, sys
sys.path.insert(0, os.getcwd())
from core import classify as K, exam_rules as R
R._manual_examples_from_db = lambda: []
G, Y = K.load_removed(), K.syllabus_from()
def hit(text, cat="mcq", year=2018):
    return K.detect_removed(text, cat, G, None, year, Y)
out = {"since": Y}
"""

CHEM = HEAD + r"""
CELL = "The diagram shows a simple cell. Which pair of metals gives the highest reading on the voltmeter?"
out["cell"] = hit(CELL)
out["cell_now"] = hit(CELL, year=2024)
out["parts"] = hit("4 Zinc is a metal.\n(a) Describe the structure of zinc.\n[2]\n(b) Zinc is extracted from zinc blende. "
                   "Name the main compound.\n[1]\n[Total: 3]", "theory")["parts"]
out["fine"] = {t: hit(t) for t in (
    "Calcium carbonate is heated strongly. What is the name of this type of reaction? thermal decomposition",
    "Hydrogen peroxide decomposes. The thermal decomposition is exothermic. Which catalyst is used?",
    "Aqueous silver nitrate gives a white precipitate. Which anion is present?",
    "Petroleum is separated by fractional distillation. Which fraction is used in cars?",
    "Mild steel rusts. How is galvanising a car made of steel useful?")}
out["not_fine"] = {t: bool(hit(t)) for t in (
    "What is made when magnesium nitrate is heated?",
    "Lime is added to\nacidic\nsoil. Why?",
    "Argon provides an inert\natmosphere in lamps.",
    "Sulfur trioxide is dissolved to form oleum.")}
out["neutral"] = {t: bool(hit(t)) for t in (
    "Which substance is a neutral oxide?", "A neutral solution is made from an acid and a base.")}
out["no_list"] = K.detect_removed("anything", "mcq", [], None, 2018, 2023)
out["no_list_now"] = K.detect_removed("anything", "mcq", [], None, 2023, 2023)
out["same_syllabus"] = K.detect_removed("anything", "mcq", [], None, 2018, None)
# The flag saved in the library is out of date in both directions: today's rules decide.
rows = [dict(category="mcq", year=2018, text=CELL, removed={}),
        dict(category="mcq", year=2018, text="What is an isotope?", removed={"all": True, "parts": [], "names": ["x"]})]
R.check_syllabus(rows)
out["live"] = [bool(r["removed"]) for r in rows]
print(json.dumps(out))
"""

BIO = HEAD + r"""
out["hiv"] = bool(hit("HIV infection destroys lymphocytes."))
out["lymphocytes"] = bool(hit("Lymphocytes are part of the immune system and make antibodies."))
out["breeding"] = bool(hit("Artificial insemination and in vitro fertilisation are used in captive breeding programmes."))
out["glass"] = {t: bool(hit(t, "theory")) for t in (
    "Glasshouses are an example of a controlled environment.", "Carbon dioxide is added to a glasshouse. Explain why.",
    "Methane adds to the greenhouse effect.", "Describe how the enhanced greenhouse effect causes climate change.",
    "What is the definition of fitness?", "A fitness programme lowers the resting heart rate.")}
name = {u["no"]: u["name"] for u in R.units()}
def q(n, cat, topic, text, marks):
    return dict(uid=f"{cat}{n}", file=f"{cat}{n}", src="missing.pdf", ms_src="missing.pdf", segs=[], ms_segs=[], category=cat,
                qnum=n, year=2024, session="s", component="21" if cat == "mcq" else "41", code="0610", variant=1,
                text=f"{n} {text}" + ("" if cat == "mcq" else f"\n[{marks}]\n[Total: {marks}]"), topic=topic, topic_manual=1,
                also_topics=[], also_manual=0, ms_answer="A")
OSM = "Explain how water moves by osmosis through the partially permeable membrane, using water potential."
ENZ = "Explain the effect of temperature on enzyme activity, using the active site and denaturation."
mcq = [q(i, "mcq", "Osmosis", OSM, 1) for i in range(1, 6)] + [q(i, "mcq", "Enzymes", ENZ, 1) for i in range(6, 11)]
theory = [q(i, "theory", "Osmosis", OSM, 10) for i in range(1, 6)]
def issues(papers, lib):
    no = [next(u["no"] for u in R.units() if any(t["name"] == x for t in u["topics"])) for x in ("Osmosis", "Enzymes")]
    pl = R.validate([name[i] for i in no], papers, (2016, 2030), ["s"], {"P2": ("questions", 6), "P4": ("marks", 20)}, lib=lib)
    return [[i.level, i.title, i.detail] for i in pl.issues if "(Enzymes)" in i.title]
out["both"] = issues(["P2", "P4"], {"P2": mcq, "P4": theory})
out["alone"] = issues(["P4"], {"P4": theory})
out["nowhere"] = issues(["P2", "P4"], {"P2": mcq[:5], "P4": theory})
print(json.dumps(out))
"""

ACHEM = HEAD + r"""
out["acid_base"] = bool(hit("Identify the conjugate acid-base pairs in this reaction."))
out["dna"] = bool(hit("Describe base pairing in DNA."))
print(json.dumps(out))
"""


def run(subject: str, code: str) -> dict:
    env = {**os.environ, "CLASSIFIER_SUBJECT": subject, "PYTHONDONTWRITEBYTECODE": "1"}
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    if r.returncode:
        raise AssertionError(r.stderr[-3000:])
    return json.loads(r.stdout.strip().splitlines()[-1])


class Chemistry0620(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.o = run("chem_o", CHEM)

    def test_removed_content_is_found_in_old_papers_only(self):
        self.assertTrue(self.o["cell"]["all"])
        self.assertEqual(self.o["cell_now"], {})
        self.assertEqual(self.o["parts"], ["b"])
        self.assertEqual([t for t, bad in self.o["not_fine"].items() if not bad], [])

    def test_content_still_taught_is_kept(self):
        self.assertEqual({t: h for t, h in self.o["fine"].items() if h}, {})

    def test_a_subject_without_a_list_does_not_let_old_papers_through(self):
        self.assertTrue(self.o["no_list"]["all"])
        self.assertEqual(self.o["no_list_now"], {})
        self.assertEqual(self.o["same_syllabus"], {})

    def test_todays_rules_beat_the_saved_flag(self):
        self.assertEqual(self.o["live"], [True, False])


class Biology0610(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.o = run("bio_o", BIO)

    def test_word_combinations(self):
        self.assertTrue(self.o["hiv"])
        self.assertFalse(self.o["lymphocytes"])
        self.assertFalse(self.o["breeding"])

    def test_glasshouses_and_fitness_are_gone_the_greenhouse_effect_is_not(self):
        self.assertEqual(list(self.o["glass"].values()), [True, True, False, False, True, False])

    def test_unit_covered_by_another_paper_is_not_a_warning(self):
        self.assertEqual([i[0] for i in self.o["both"]], ["info"])
        self.assertIn("Paper 2 can still cover it", self.o["both"][0][2])

    def test_unit_no_paper_covers_stays_a_warning(self):
        self.assertEqual([i[0] for i in self.o["alone"]], ["warning"])
        self.assertTrue(self.o["nowhere"] and all(i[0] == "warning" for i in self.o["nowhere"]))


class NeutralOxides(unittest.TestCase):
    def test_neutral_oxides_are_gone_neutral_solutions_are_not(self):
        self.assertEqual(list(run("chem_o", CHEM)["neutral"].values()), [True, False])


class Chemistry9701(unittest.TestCase):
    def test_acid_base_pairs_are_not_dna(self):
        o = run("chem_a", ACHEM)
        self.assertFalse(o["acid_base"])
        self.assertTrue(o["dna"])


class EverySubject(unittest.TestCase):
    def test_a_changed_syllabus_has_its_list(self):
        """0620 and 9700 had an empty list, so nothing was ever checked."""
        for f in sorted((ROOT / "subjects").glob("*/topics.json")):
            d = json.loads(f.read_text(encoding="utf-8"))
            if d.get("syllabus_from") and f.parent.name != "0580-maths":        # no papers in the library yet
                self.assertTrue(d.get("removed_content"), f.parent.name)


if __name__ == "__main__":
    unittest.main()
