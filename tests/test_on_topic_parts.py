"""Offline tests for the 2026-12-27 update (no papers needed): Strict keeps the opening on-topic parts of a mixed
question, and the "not enough questions" messages name the setting that is really responsible.

Runs 0610 Biology on made-up question papers in a temporary folder, in its own process (the subject is fixed at import).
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
from core import exam_rules as R, cut as C
R._manual_examples_from_db = lambda: []
TMP = tempfile.mkdtemp()
OSM = "Explain how water moves by osmosis through the partially permeable membrane, using water potential."
OSM2 = "Describe osmosis in plant cells placed in a dilute solution with a higher water potential."
DNA = "Describe how the DNA base sequence of a gene controls protein synthesis by mRNA at the ribosomes."

def question(n, parts, topic="Osmosis"):
    # parts: [(text, marks)] -> a question with its own question paper and mark scheme
    qp, ms = pymupdf.open(), pymupdf.open()
    a, b = qp.new_page(width=595, height=842), ms.new_page(width=595, height=842)
    a.insert_text((50, 80), f"{n}  A student investigated living cells.", fontsize=10)
    text, y = f"{n} A student investigated living cells.", 110
    for i, (t, m) in enumerate(parts):
        l = "abcdef"[i]
        a.insert_text((60, y), f"({l})", fontsize=10); a.insert_text((80, y), t, fontsize=9)
        a.insert_text((500, y + 20), f"[{m}]", fontsize=10)
        b.insert_text((60, y), f"{n}({l})", fontsize=10); b.insert_text((200, y), f"answer {l}", fontsize=10)
        text += f"\n({l}) {t}\n[{m}]"
        y += 90
    total = sum(m for _, m in parts)
    f = {k: os.path.join(TMP, f"0610_s2{n}_{k}_41.pdf") for k in ("qp", "ms")}
    qp.save(f["qp"]); ms.save(f["ms"])
    seg = [[0, 40.0, 60.0, 560.0, 800.0]]
    return dict(uid=f"q{n}", file=f"f{n}", src=f["qp"], ms_src=f["ms"], segs=seg, ms_segs=seg, category="theory", qnum=n,
                year=2020 + n, session="s", component="41", code="0610", variant=1, text=text + f"\n[Total: {total}]",
                topic=topic, topic_manual=0, also_topics=[], also_manual=0)

U = R.units()
name = {u["no"]: u["name"] for u in U}
mixed_end = question(1, [(OSM, 3), (OSM2, 3), (DNA, 6)])
pure = question(2, [(OSM, 4), (OSM2, 3)])
mixed_start = question(3, [(DNA, 2), (OSM, 5), (OSM2, 5)])
short = question(4, [(OSM, 2), (DNA, 6)]); short["topic_manual"] = 1      # you checked it: mainly Osmosis
gone = question(5, [(OSM, 4), (OSM2, 4), (DNA, 5)]); gone["src"] = gone["ms_src"] = os.path.join(TMP, "missing.pdf")

def plan(qs, units=(3,), n=50, **kw):
    pl = R.validate([name[i] for i in units], ["P4"], (2016, 2030), ["s"], {"P4": ("marks", n)}, lib={"P4": qs}, **kw)
    marks = sum(max(m) for m in R._marks_by_parent(pl.pool["P4"], pl.difficulty["P4"]).values())
    return pl, {"uids": sorted(q["uid"] for q in pl.pool["P4"]), "marks": marks,
                "rejected": sorted(q["uid"] for q, _ in pl.rejected["P4"]),
                "issues": [[i.level, i.title, i.detail] for i in pl.issues]}

out = {}
every = [mixed_end, pure, mixed_start, short, gone]
pl, out["strict"] = plan(every)
_, out["broad"] = plan(every, n=90, strictness="broad")
_, out["range"] = plan([mixed_end], n=3, min_question_marks=2, max_question_marks=3)
picked = R.pick(pl, {"P4": ("marks", 13)})["P4"]
out["picked"] = [[q["uid"], q["marks"], q["unit"], q.get("part_label")] for q in picked]
cut = next(q for q in pl.pool["P4"] if q["uid"].startswith("q1"))
out["cut_text"] = C._clip_text(cut["src"], cut["segs"])
out["cut_ms"] = C._clip_text(cut["ms_src"], cut["ms_segs"])

# messages: same library, asked for a level the unit does not have
bands = {q["uid"]: pl.difficulty["P4"][q["uid"]].band for q in pl.pool["P4"]}
key = {"Easy": "easy", "Medium": "medium", "Hard": "hard", "Very Hard": "very_hard"}
other = next(k for b, k in key.items() if b not in bands.values())
extra = question(6, [(DNA, 4), (DNA, 5)], topic="Chromosomes, genes and proteins")
out["none"] = plan([pure], units=(3, 17))[1]
leaf = question(7, [("Explain how light intensity affects the rate of photosynthesis in a leaf.", 4),
                    ("State the balanced chemical equation for photosynthesis.", 3)], topic="Photosynthesis")
out["mixed_only"] = plan([mixed_start, leaf], units=(3, 6))[1]
out["other_level"] = plan(every, difficulty=other)[1]
# one unit has the level, the other only has different ones
two, res = plan(every + [extra], units=(3, 17))
b17 = {two.difficulty["P4"][q["uid"]].band for q in two.pool["P4"] if q["unit"] == name[17]}
b3 = {two.difficulty["P4"][q["uid"]].band for q in two.pool["P4"] if q["unit"] == name[3]}
out["bands"] = [sorted(b3), sorted(b17)]
lone = next(iter(b3 - b17), None)
out["level"] = plan(every + [extra], units=(3, 17), difficulty=key[lone])[1] if lone else None
print("RESULT" + json.dumps(out))
"""


class OnTopicParts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = {**os.environ, "CLASSIFIER_SUBJECT": "bio_o"}
        r = subprocess.run([sys.executable, "-c", PROBE], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
        line = next((x for x in r.stdout.splitlines() if x.startswith("RESULT")), None)
        if line is None:
            raise AssertionError(r.stderr[-3000:])
        cls.r = json.loads(line[6:])

    def warning(self, case, start):
        hits = [i for i in self.r[case]["issues"] if i[1].startswith(start)]
        self.assertEqual(len(hits), 1, self.r[case]["issues"])
        return hits[0]

    def test_mixed_question_keeps_its_opening_parts(self):
        self.assertIn("q1__cut_ab", self.r["strict"]["uids"])
        self.assertIn("q2", self.r["strict"]["uids"])
        self.assertEqual(self.r["strict"]["marks"], 6 + 7)

    def test_never_starts_in_the_middle_and_drops_tiny_leftovers(self):
        self.assertIn("q3", self.r["strict"]["rejected"])       # its first part is off topic
        self.assertIn("q4", self.r["strict"]["rejected"])       # only 2 marks would be left

    def test_missing_pdf_leaves_the_question_out_without_crashing(self):
        self.assertIn("q5", self.r["strict"]["rejected"])

    def test_crop_has_the_kept_parts_only(self):
        self.assertIn("living cells", self.r["cut_text"])
        self.assertIn("(b)", self.r["cut_text"])
        self.assertNotIn("DNA", self.r["cut_text"])
        self.assertIn("answer b", self.r["cut_ms"])
        self.assertNotIn("answer c", self.r["cut_ms"])

    def test_cut_is_picked_with_its_own_marks_and_label(self):
        self.assertEqual(sorted(self.r["picked"]), [["q1__cut_ab", 6, "Movement into and out of cells", "a-b"],
                                                    ["q2", 7, "Movement into and out of cells", None]])

    def test_broad_uses_whole_questions(self):
        self.assertEqual(self.r["broad"]["uids"], ["q1", "q2", "q3", "q4", "q5"])

    def test_marks_range_applies_to_the_cut(self):
        self.assertEqual(self.r["range"]["uids"], ["q1__cut_a"])

    def test_suggested_setting_gives_what_it_promises(self):
        detail = self.warning("strict", "Paper 4: only 13 marks")[2]
        self.assertIn(f"Chapter precision 'Broad' ({self.r['broad']['marks']} marks)", detail)
        self.assertNotIn("Balanced", detail)                    # it would add nothing here

    def test_no_suggestion_when_nothing_would_help(self):
        detail = self.warning("broad", "Paper 4: only")[2]
        self.assertNotIn("Chapter precision", detail)
        self.assertIn("download more papers", detail)

    def test_library_is_blamed_only_when_it_is_empty(self):
        self.assertIn("in your library", self.warning("none", "No Paper 4 questions on Unit 17")[1])
        w = self.warning("mixed_only", "No Paper 4 questions only on Unit 3")
        self.assertIn("also test units you didn't pick", w[2])
        self.assertIn("'Broad' would bring back Unit 3", w[2])

    def test_missing_level_is_named(self):
        self.assertIsNotNone(self.r["level"], self.r["bands"])
        w = [i for i in self.r["level"]["issues"] if "Unit 17" in i[1]]
        self.assertEqual(len(w), 1)
        self.assertIn("at other levels", w[0][2])
        self.assertNotIn("in your library", w[0][1])


if __name__ == "__main__":
    unittest.main()
