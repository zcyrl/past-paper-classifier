"""Rules added after checking the 9701 set of December 2026 by eye."""
import sys
import unittest
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import booklet as B, classify, extract  # noqa: E402


def page(*texts):
    doc = pymupdf.open()
    p = doc.new_page(width=595, height=842)
    for x, y, t in texts:
        p.insert_text((x, y), t, fontsize=11)
    return doc, p


@unittest.skipIf(extract.EDEXCEL, "Cambridge papers only")
class TurnOverPages(unittest.TestCase):
    def test_page_that_only_says_turn_over_is_blank(self):
        doc, p = page((270, 420, "Turn over"))
        self.assertTrue(extract.page_info(p).blank)

    def test_page_with_a_question_is_not_blank(self):
        doc, p = page((60, 200, "State the colour of the precipitate."), (270, 420, "Turn over"))
        self.assertFalse(extract.page_info(p).blank)


class RepeatsWithOtherSpacing(unittest.TestCase):
    TEXT = ("An autocatalytic reaction is a reaction in which one of the products catalyses the reaction. "
            "Which curve would be obtained if the rate is plotted against time? rate time {0} A rate time {0} B "
            "rate time {0} C rate time {0} D")

    def groups(self, *rows):
        cat = "mcq"
        qs = [dict(uid=f"q{i}", category=cat, text=t, ms_answer=a, year=2016 + i, session="s", variant=1, qnum=1,
                   code=f"c{i}", ahash="") for i, (t, a) in enumerate(rows)]
        found = {}
        from core import db
        old = db.all_questions, db.set_fields
        db.all_questions = lambda c, *a: qs
        db.set_fields = lambda c, uid, **f: found.setdefault(uid, {}).update(f)
        try:
            classify.find_duplicates(type("C", (), {"execute": lambda *a: None})())
        finally:
            db.all_questions, db.set_fields = old
        return {u: f["dup_of"] for u, f in found.items() if f.get("dup_of")}

    def test_same_letters_spaced_differently_are_one_question(self):
        self.assertEqual(self.groups((self.TEXT.format("0 0"), "C"), (self.TEXT.format("00"), "C")), {"q1": "q0"})

    def test_other_answer_or_other_numbers_stay_apart(self):
        self.assertEqual(self.groups((self.TEXT.format("0 0"), "C"), (self.TEXT.format("00"), "B")), {})
        self.assertEqual(self.groups((self.TEXT.format("0 0"), "C"), (self.TEXT.format("0 5"), "C")), {})


class LongChapterNames(unittest.TestCase):
    NAME = "Reaction Kinetics + Transition Elements + Nitrogen Compounds + Analytical Techniques (A Level)"

    def test_heading_is_printed_whole_inside_the_page(self):
        doc = pymupdf.open()
        flow = B.Flow(doc, pymupdf.Rect(0, 0, 595, 842)) if hasattr(B, "Flow") else None
        if flow is None:
            self.skipTest("no Flow")
        B.topic_heading(flow, "A Level Physical Chemistry", self.NAME)
        words = doc[0].get_text("words")
        self.assertIn("Level)", [w[4] for w in words])
        self.assertLessEqual(max(w[2] for w in words), 595 - flow.ml + 1)


if __name__ == "__main__":
    unittest.main()
