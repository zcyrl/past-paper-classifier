"""Regression tests for the Edexcel modular exam mess found 2026-12-15:

- Paper labels duplicated the unit ("Unit 4 · Unit 4 · Rates...") because the chem_edexcel
  Paper titles repeated the "Unit N" that Paper.name adds.
- Section/front-page/summary headings could run off the page (no shrink-to-fit).
- The front page "Covers" line duplicated the prefix ("Unit 4 Unit 4: ...").
- 4XCH1 (chem_edexcel_igcse_modular) had no Papers registered, so tests for it were impossible.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class PaperLabels(unittest.TestCase):
    def test_no_duplicated_unit_prefix_in_labels(self):
        from core.exam_rules import PAPERS
        for key, papers in PAPERS.items():
            for p in papers:
                with self.subTest(subject=key, paper=p.key):
                    self.assertFalse(p.title.startswith(p.name + " ·"),
                                     f"{key}/{p.key}: title repeats name -> label would duplicate: {p.label!r}")
                    self.assertEqual(p.label.count(p.name), 1)

    def test_modular_igcse_papers_registered(self):
        from core.exam_rules import PAPERS
        papers = PAPERS.get("chem_edexcel_igcse_modular") or []
        self.assertEqual([p.key for p in papers], ["U1", "U2"])
        self.assertEqual([p.category for p in papers], ["u1", "u2"])


class JoinUnits(unittest.TestCase):
    def test_no_doubled_unit_prefix(self):
        from core import exam_pdf, exam_rules as R
        original = R.units
        R.units = lambda data=None: [
            {"name": "Unit 4: Rates, Equilibria and Further Organic Chemistry", "no": 4},
            {"name": "Motion, forces and energy", "no": 1},
        ]
        try:
            out = exam_pdf.join_units(["Unit 4: Rates, Equilibria and Further Organic Chemistry",
                                       "Motion, forces and energy"])
        finally:
            R.units = original
        self.assertEqual(out, "Unit 4: Rates, Equilibria and Further Organic Chemistry  •  "
                              "Unit 1 Motion, forces and energy")


class ShrinkToFit(unittest.TestCase):
    def test_long_label_shrinks_to_width(self):
        import pymupdf
        from core.exam_pdf import _shrink_to_fit
        label = "Unit 4 · Rates, Equilibria & Further Organic (WCH14, IA2) with a very long tail"
        fs = _shrink_to_fit(label, 20, 400, minimum=11)
        self.assertLess(fs, 20)
        self.assertLessEqual(pymupdf.get_text_length(label, fontname="hebo", fontsize=fs), 400)


if __name__ == "__main__":
    unittest.main()
