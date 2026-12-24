"""Offline tests for chapter sizes (core/sizing.py) and the even marks of Create a test. No papers needed."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import booklet as B  # noqa: E402
from core import exam_rules as R  # noqa: E402
from core import grouping as grp  # noqa: E402
from core import sizing as Z  # noqa: E402


def question(uid, topic="T", heights=(200,), year=2020, session="s", code=None, marks=5, **kw):
    return {"uid": uid, "topic": topic, "chapter": topic, "year": year, "session": session,
            "code": code or f"{session}{year}", "category": "theory", "qnum": 1, "text": f"[Total: {marks}]",
            "segs": [[0, 40, 50, 555, 50 + h] for h in heights], "ms_segs": [], "ms_src": "", "ms_file": None,
            "ms_answer": None, "also_topics": [], "also_chapters": [], "also_in": None, "removed": {},
            "removed_keep": 0, "excluded": 0, "dup_of": None, **kw}


class MergedNames(unittest.TestCase):
    def test_shared_tag_is_said_once(self):
        self.assertEqual(Z.joined(["Polymerisation (A Level)", "Organic Synthesis (A Level)"]),
                         "Polymerisation + Organic Synthesis (A Level)")
        self.assertEqual(Z.joined(["Group 17", "Nitrogen & Sulfur"]), "Group 17 + Nitrogen & Sulfur")


class Allocation(unittest.TestCase):
    def test_total_floor_and_caps(self):
        got = Z.allocate([0.6, 0.3, 0.1], [100, 100, 100], 50, floor=5)
        self.assertEqual(sum(got), 50)
        self.assertTrue(got[0] > got[1] > got[2] >= 5)

    def test_small_library_hands_its_pages_on(self):
        self.assertEqual(Z.allocate([0.8, 0.2], [3, 100], 30, floor=2), [3, 27])

    def test_never_more_than_the_library(self):
        self.assertEqual(Z.allocate([1, 1], [4, 6], 500, floor=15), [4, 6])


class PageCounts(unittest.TestCase):
    def test_measure_matches_the_drawn_booklet(self):
        """The planner's page count and the real layout engine agree, question by question."""
        with tempfile.TemporaryDirectory() as tmp:
            src = str(Path(tmp) / "p.pdf")
            d = pymupdf.open()
            d.new_page(width=595, height=842)
            d.save(src)
            sizes = [(200,), (700,), (330, 250), (90,), (742,), (640, 700, 60), (15,), (500,), (400, 400)]
            qs = [question(f"q{i}", heights=h, also_chapters=["Other"] if i % 3 == 0 else [],
                           also_in="x" if i % 4 == 0 else None) for i, h in enumerate(sizes * 3)]
            for keep in (False, True):
                m = Z.Measure("theory")
                m.keep = keep
                doc, docs = pymupdf.open(), {}
                flow = B.Flow(doc, B.A4)
                B.topic_heading(flow, "", "T", new_page=True)
                with mock.patch.object(B, "local_path", lambda p: p):
                    for i, q in enumerate(qs):
                        def lab(q=q):
                            B.question_label(flow, 1, "code", 1, "Also in: x" if q["also_in"] else "",
                                             also=q["also_chapters"])
                        B.place_segments(flow, docs, src, q["segs"], lab,
                                         label_h=B.label_heights(bool(q["also_chapters"]))[0], keep=keep)
                        flow.y += 8
                        self.assertEqual(m.pages(qs[:i + 1]), len(doc), f"after question {i}, keep={keep}")
                for x in docs.values():
                    x.close()


class Picking(unittest.TestCase):
    def setUp(self):
        self.qs = [question(f"q{i:03}", heights=(60 + (i * 97) % 600,), year=2016 + i % 8) for i in range(80)]
        self.order = {q["uid"]: i for i, q in enumerate(self.qs)}

    def test_fill_hits_the_page_target(self):
        m = Z.Measure("theory")
        for n in (1, 2, 5, 12):
            for seed in (1, 2, 3):
                sel = Z.fill(Z.rank(self.qs, seed=seed), self.order, n, m)
                self.assertEqual(m.pages(sel), n)
                self.assertEqual([self.order[q["uid"]] for q in sel], sorted(self.order[q["uid"]] for q in sel))

    def test_mix_spreads_the_years(self):
        self.assertEqual(len({q["year"] for q in Z.rank(self.qs)[:8]}), 8)

    def test_newest_and_used_last(self):
        self.assertEqual({q["year"] for q in Z.rank(self.qs, "newest")[:10]}, {2023})
        used = {q["uid"] for q in self.qs[:70]}
        self.assertFalse({q["uid"] for q in Z.rank(self.qs, used=used)[:10]} & used)

    def test_question_longer_than_the_target_is_still_used(self):
        m = Z.Measure("theory")
        big = [question("a", heights=(700, 700, 700)), question("b", heights=(700, 700))]
        self.assertEqual([q["uid"] for q in Z.fill(big, {"a": 0, "b": 1}, 1, m)], ["b"])


class ThinChapters(unittest.TestCase):
    PAGES = {"a": 20, "b": 4, "c": 12, "d": 3, "e": 30}

    def merge(self, chs, least):
        return Z.merge_thin(chs, lambda ts: sum(self.PAGES[t] for t in ts), least)

    def test_merges_inside_the_unit_until_long_enough(self):
        out = self.merge([("U1", "A", ["a"]), ("U1", "B", ["b"]), ("U1", "C", ["c"]), ("U2", "E", ["e"])], 15)
        self.assertEqual([c[1] for c in out], ["A", "B + C", "E"])

    def test_no_topic_is_lost_and_all_reach_the_minimum(self):
        chs = [("U1", "A", ["a"]), ("U2", "D", ["d"]), ("U3", "B", ["b"]), ("U3", "C", ["c"]), ("U4", "E", ["e"])]
        out = self.merge(chs, 15)
        self.assertEqual([t for _, _, ts in out for t in ts], ["a", "d", "b", "c", "e"])
        self.assertTrue(all(sum(self.PAGES[t] for t in ts) >= 15 for _, _, ts in out))
        self.assertEqual(out[0][1], "A + D")          # alone in its unit: joins the chapter before it


class ExamWeights(unittest.TestCase):
    def test_sessions_count_once_and_shares_sum_to_one(self):
        g = grp.Grouping("t", "t", "t", [("", "X", ["x"]), ("", "Y", ["y"])])
        rows = [question(f"a{v}", "x", code=f"june_{v}", marks=10) for v in range(3)]      # June: 3 variants, all X
        rows += [question("m", "y", session="w", code="nov_1", marks=10)]                  # November: 1 paper, all Y
        w = Z.exam_weights("theory", g, rows=rows)
        self.assertEqual((w["papers"], w["sessions"]), (4, 2))
        self.assertAlmostEqual(w["chapters"]["X"]["share"], 0.5)
        self.assertEqual((w["chapters"]["X"]["asked_in"], w["chapters"]["X"]["papers"]), (3, 4))

    def test_repeats_count_but_left_out_questions_do_not(self):
        g = grp.Grouping("t", "t", "t", [("", "X", ["x"]), ("", "Y", ["y"])])
        rows = [question("a", "x", marks=5), question("b", "y", marks=5, dup_of="z"),
                question("c", "y", marks=90, excluded=1)]
        self.assertAlmostEqual(Z.exam_weights("theory", g, rows=rows)["chapters"]["Y"]["share"], 0.5)


class Settings(unittest.TestCase):
    def test_old_booklets_keep_everything(self):
        self.assertEqual(Z.normalize(None)["mode"], "all")

    def test_bad_input_is_made_safe(self):
        s = Z.normalize({"mode": "balance", "total": "abc", "min_pages": -4, "pages": {"A": "7", "B": "", "C": "x"},
                         "thin": "boom", "prefer": 3})
        self.assertEqual((s["total"], s["min_pages"], s["thin"], s["prefer"]), (0, 1, "keep", "mix"))
        self.assertEqual(s["pages"], {"A": 7, "C": 0})


class EvenTests(unittest.TestCase):
    def test_fair_shares(self):
        self.assertEqual(R._fair_shares([100, 100, 100, 100], 40), [10, 10, 10, 10])
        self.assertEqual(R._fair_shares([4, 100, 100], 40), [4, 18, 18])
        self.assertEqual(R._fair_shares([0, 100], 40), [0, 40])


if __name__ == "__main__":
    unittest.main()
