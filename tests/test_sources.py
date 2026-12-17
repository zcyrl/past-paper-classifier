"""Offline tests for the British Student Room source (core/papers.py: series pages).

They check that every file-name style seen on the site maps to the app's own names, without the network.
Each subject is checked in its own process, because core/config.py reads the subject once at import time.

    ~/.cache/past-paper-classifier/venv/bin/python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CASES = {
    "chem_edexcel_igcse": [
        ("4ch1-1cr-que-20240518.pdf", "s", 2024, "4ch1_1cr_s24_qp.pdf"),          # Pearson name
        ("4ch1-2c-rms-20240822.pdf", "s", 2024, "4ch1_2c_s24_ms.pdf"),
        ("Chemistry_June%202026_P1R%20QP.pdf", "s", 2026, "4ch1_1cr_s26_qp.pdf"),  # descriptive names
        ("Chemistry_Paper_2_MS.pdf", "w", 2025, "4ch1_2c_w25_ms.pdf"),
        ("Questionpaper-Paper1CR-June2023.pdf", "s", 2023, "4ch1_1cr_s23_qp.pdf"),
        ("MarkScheme-Paper2C-November2024.pdf", "w", 2024, "4ch1_2c_w24_ms.pdf"),
        ("4ch1-1c-pef-20240822.pdf", "s", 2024, None),                             # examiner report
    ],
    "maths": [
        ("4ma1-1hr-que-20240517.pdf", "s", 2024, "4ma1_1hr_s24_qp.pdf"),
        ("Mathematics%20A_June%202026_Paper%201F%20R%20QP.pdf", "s", 2026, "4ma1_1fr_s26_qp.pdf"),
        ("Mathematics_A_Paper_1H_MS.pdf", "w", 2025, "4ma1_1h_w25_ms.pdf"),
        ("International-GCSE-in-Mathematics-SAMsA.pdf", "s", 2026, None),           # sample papers
    ],
    "chem_edexcel_igcse_modular": [
        ("4wch1-01-que-20250610.pdf", "s", 2025, "4wch1_s25_qp.pdf"),             # Pearson unit paper
        ("4wch2-1c-rms-20251112.pdf", "w", 2025, "4wch2_w25_ms.pdf"),
        ("Chemistry_U2_QP.pdf", "w", 2025, "4wch2_w25_qp.pdf"),                    # descriptive name
        ("Chemistry_U1A_QP.pdf", "w", 2025, None),                                 # other time-zone paper
    ],
    "chem_edexcel": [
        ("wch11-01-que-20240111.pdf", "j", 2024, "wch11_j24_qp.pdf"),
        ("Chemistry_U1_QP.pdf", "w", 2025, "wch11_w25_qp.pdf"),
        ("Chemistry_U4_MS.pdf", "j", 2026, "wch14_j26_ms.pdf"),
        ("Chemistry_U1A_QP.pdf", "w", 2025, None),                                  # other time-zone paper
    ],
}

PROBE = r"""
import json, os, re, sys
sys.path.insert(0, os.getcwd())
from core import papers
out = []
for fname, ses, year, _ in json.loads(sys.argv[1]):
    url = "https://papers.britishstudentroom.com/x/" + fname
    m = papers.PEARSON_PDF_RE.search(f'href="{url}"')
    got = (papers.pearson_to_canonical(m.group(2), m.group(3), m.group(4), ses, year) if m
           else papers.plain_to_canonical(url, ses, year))
    out.append(got)
print(json.dumps(out))
"""


class SeriesPageNames(unittest.TestCase):
    def test_names_map_to_app_files(self):
        for subject, cases in CASES.items():
            env = dict(os.environ, CLASSIFIER_SUBJECT=subject)
            r = subprocess.run([sys.executable, "-c", PROBE, json.dumps(cases)], cwd=ROOT, env=env,
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            got = json.loads(r.stdout.strip().splitlines()[-1])
            for (fname, _, _, want), g in zip(cases, got):
                with self.subTest(subject=subject, file=fname):
                    self.assertEqual(g, want)

    def test_sources_files(self):
        from core.subjects import SUBJECTS
        for subject in ("chem_edexcel_igcse", "maths", "chem_edexcel"):
            d = json.loads((ROOT / SUBJECTS[subject]["folder"] / "sources.json").read_text(encoding="utf-8"))
            with self.subTest(subject=subject):
                self.assertIn("britishstudentroom.com", d["series_pages"]["index"])
                self.assertTrue(d["templates"], "Physics & Maths Tutor fallback must stay")


QR_PROBE = r"""
import json, os, sys
sys.path.insert(0, os.getcwd())
from core import papers as P
f = "4ch1_1cr_s24_ms.pdf"
P.DATA.mkdir(parents=True, exist_ok=True)
saved = {p: (p.read_text() if p.exists() else None) for p in (P.SOURCES_USED, P.SERIES_CACHE)}
try:
    for p in saved: p.unlink(missing_ok=True)
    guess = P.online_url(f)                                   # nothing known: first template (PMT)
    P.SERIES_CACHE.write_text(json.dumps({"i": {"pages": {"p": {"files": {f: "https://bsr/x.pdf"}}}}}))
    series = P.online_url(f)                                  # known series-page link wins over the guess
    P.remember_source(f, "https://real/where.pdf")
    real = P.online_url(f)                                    # where it was really downloaded from wins
    print(json.dumps([guess, series, real]))
finally:
    for p, txt in saved.items():
        p.unlink(missing_ok=True)
        if txt is not None: p.write_text(txt)
"""


class QrLinkSource(unittest.TestCase):
    def test_online_url_prefers_real_source(self):
        env = dict(os.environ, CLASSIFIER_SUBJECT="chem_edexcel_igcse")
        r = subprocess.run([sys.executable, "-c", QR_PROBE], cwd=ROOT, env=env, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        guess, series, real = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertIn("physicsandmathstutor", guess)
        self.assertEqual(series, "https://bsr/x.pdf")
        self.assertEqual(real, "https://real/where.pdf")


if __name__ == "__main__":
    unittest.main()
