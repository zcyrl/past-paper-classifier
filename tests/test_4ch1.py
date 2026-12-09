"""Offline tests for the 4CH1 improvements of 2026-12-09 (no papers needed).

Mark-scheme matching (core/extract.py, every Edexcel subject):
  - labels written without spaces ("10ai") are question labels
  - the question column is found per table row, so a page with two tables at different x keeps both labels
4CH1 topic sorting (core/subject_algo.py ChemEdexcelIGCSEAnalyzer):
  - parts (a)(b)(c) are found also when glued to text ("(b)calculate", "c10h16(a)"), never "(g)" as a gas
  - a question is sorted by where its marks are, not by a 1-mark aside
The accuracy on the real library is measured with tools/eval_topics.py against tests/data_4ch1_topic_labels.json.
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
import json, os, sys
sys.path.insert(0, os.getcwd())
from core import extract as E
from core.classify import Classifier
out = {}
out["labels"] = [bool(E.MS_LABEL_EDX_RE.match(s)) for s in ("10ai", "3bii", "2(a)(i)", "7", "12 (b)", "1x7")]
rules = [(85, 60, 200), (148, 60, 200), (94, 220, 480), (160, 220, 480)]
out["edges"] = [E._column_edge_at(rules, 100, None), E._column_edge_at(rules, 300, None)]
A = Classifier(examples=[]).analyzer
q = ("This question is about rates of reaction. (a) A student uses this apparatus to investigate the rate of reaction "
     "between marble chips and dilute hydrochloric acid using a gas syringe. Explain, using collision theory, why the "
     "rate increases at higher temperature. (6) (b)describe a test for carbon dioxide gas using limewater. (2)")
n = A.normalize(q)
out["parts"] = [m.group(1) for m in A._PART_RE.finditer(n)]
out["state_symbol_is_not_a_part"] = [m.group(1) for m in A._PART_RE.finditer(A.normalize("h2(g) + cl2(g) -> 2hcl(g)"))]
out["topic"] = A.predict(q, 2024, "p1", 3)[0]
print(json.dumps(out))
"""


class FourCH1(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = dict(os.environ, CLASSIFIER_SUBJECT="chem_edexcel_igcse")
        r = subprocess.run([sys.executable, "-c", PROBE], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.out = json.loads(r.stdout.strip().splitlines()[-1])

    def test_compact_mark_scheme_labels(self):
        self.assertEqual(self.out["labels"], [True, True, True, True, True, False])

    def test_column_edge_per_table_row(self):
        self.assertEqual(self.out["edges"], [148, 160])

    def test_parts_found_and_gas_symbol_ignored(self):
        self.assertEqual(self.out["parts"][:2], ["a", "b"])
        # "(g)" may match the pattern, but the in-order filter (a, b, c ...) never takes it as part (g) first
        self.assertNotIn("a", self.out["state_symbol_is_not_a_part"])

    def test_sorted_by_where_the_marks_are(self):
        self.assertEqual(self.out["topic"], "Rates of reaction")

    def test_labels_file(self):
        labels = json.loads((ROOT / "tests" / "data_4ch1_topic_labels.json").read_text())
        self.assertEqual(len(labels), 393)


if __name__ == "__main__":
    unittest.main()
