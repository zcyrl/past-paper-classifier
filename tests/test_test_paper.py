"""What a printed test may not do: lose answer boxes, carry text of other questions, give its own answers away, ask the
same thing twice, call plain recall "Hard".
Run: CLASSIFIER_SUBJECT=bio_o ~/.cache/past-paper-classifier/venv/bin/python tests/test_test_paper.py
"""
import os
import re
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("CLASSIFIER_SUBJECT", "bio_o")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pymupdf  # noqa: E402

from core import difficulty as D  # noqa: E402
from core import exam_pdf as X  # noqa: E402
from core import exam_rules as R  # noqa: E402
from core import extract as E  # noqa: E402
from core import overlap as O  # noqa: E402

RESPIRATION = ("What is the equation for aerobic respiration?\nA C 6 H 12 O 6 + 6O 2 → 6CO 2 + 6H 2 O\n"
               "B C 6 H 12 O 6 → 2C 3 H 6 O 3\nC C 6 H 12 O 6 → 2C 2 H 5 OH + 2CO 2")
THEORY = {"uid": "t", "text": "(a) State the balanced chemical equation for aerobic respiration. [2]\n"
                              "C 6 H 12 O 6 + 6O 2 → 6CO 2 + 6H 2 O"}


def q(uid, text, **kw):
    return {"uid": uid, "text": text, "marks": 1, "category": "mcq", "unit": "U", "topic": "T",
            "year": 2024, "session": "s", "qnum": 1, "variant": 2, **kw}


def test_answer_sheet_has_every_question():
    for n in (5, 27, 30, 40, 60):
        doc = pymupdf.open()
        X.answer_sheet(doc, R.paper("P2"), n, {"title": "Test", "footer": ""})
        words = [w[4] for page in doc for w in page.get_text("words")]
        for i in range(1, n + 1):
            assert str(i) in words, f"question {i} of {n} has no box"
        assert words.count("D") == n
        for page in doc:
            assert all(w[3] < page.rect.height - 20 for w in page.get_text("words") if w[4] == "D")


def test_only_the_question_itself_is_in_the_file():
    with tempfile.TemporaryDirectory() as t:
        src = str(Path(t) / "paper.pdf")
        d = pymupdf.open()
        p = d.new_page(width=595, height=842)
        p.insert_text((50, 100), "6", fontname="hebo", fontsize=11)
        p.insert_text((75, 100), "Which organ makes urea?", fontsize=11)
        p.insert_text((50, 300), "7", fontname="hebo", fontsize=11)
        p.insert_text((75, 300), "Secret neighbour question", fontsize=11)
        d.save(src)
        docs = {}
        key, segs = X._alone(docs, src, [[0, 40, 80, 560, 200]], 6)
        text = docs[key][segs[0][0]].get_text()
        assert "urea" in text
        assert "Secret" not in text and "7" not in text, text
        assert not re.search(r"^6$", text, re.M), "the old question number is still there"


def test_leaks():
    a = O.Answers([THEORY])
    leaks = [RESPIRATION,
             "Which row completes the balanced equation for aerobic respiration?\nX + 6O 2 → 6CO 2 + Y\nA C 6 H 12 O 6",
             "How many molecules of carbon dioxide are there in the balanced chemical equation for aerobic respiration?",
             "Which arrow shows C 6 H 12 O 6 + 6O 2 \uf0ae 6H 2 O + 6CO 2 ?"]
    for text in leaks:
        assert a.leaked_by(q("m", text)), text
    for text in ("Which cells carry out aerobic respiration?\nA all cells\nB muscle cells",
                 "What is the balanced equation for a reaction?\nA 2H 2 + O 2 → 2H 2 O"):
        assert not a.leaked_by(q("m", text)), text


def test_repeats():
    pool = [q("a", "What is the formula for calculating magnification?\nA size image size actual"),
            q("b", "Which formula shows the correct way to calculate the magnification?\nA image size actual size"),
            q("c", "Which organ produces urea?\nA kidney\nB liver")]
    pool += [q(f"x{i}", f"Which word{i} belongs to thing{i} here?") for i in range(20)]
    r = O.Repeats(pool)
    assert r.repeated(pool[1], [pool[0]])
    assert not r.repeated(pool[2], pool[:2])


def test_pick_avoids_leaks_and_repeats_but_fills_the_test():
    names = ("liver", "kidney", "retina", "xylem", "phloem", "enzyme", "ribosome", "pollen")
    mcq = [q("leak", RESPIRATION)] + [q(n, f"Where would somebody find the {n}?\nA {n} one\nB {n} two") for n in names]
    theory = {**THEORY, "category": "theory", "marks": 2, "unit": "U", "topic": "T",
              "year": 2024, "session": "s", "qnum": 1, "variant": 2}

    class Plan:
        papers = [R.paper("P2"), R.paper("P4")]
        pool = {"P2": mcq, "P4": [theory]}
        difficulty = {}
        issues = []
        difficulty_level = "any"

        def __getattr__(self, name):
            return {}
    for seed in range(15):
        got = R.pick(Plan(), {"P2": ("questions", 8), "P4": ("questions", 1)}, seed=seed)
        assert list(got) == ["P2", "P4"]
        assert "leak" not in {x["uid"] for x in got["P2"]}
    got = R.pick(Plan(), {"P2": ("questions", 9), "P4": ("questions", 1)}, seed=1)
    assert len(got["P2"]) == 9, "a test must not come out short because of the check"


def test_recall_is_not_hard():
    recall, _ = D.mcq_complexity("What is the formula for calculating magnification?\nA size image size actual\nB x\nC y\nD z")
    data, _ = D.mcq_complexity("The graph shows the rate of an enzyme reaction at 20 °C, 30 °C and 40 °C after 5 min.\n"
                               "Which statements are correct?\n1 It is fast.\n2 It is slow.\n3 It stops.\nA 1, 2 and 3\nB 1 only")
    assert recall < 0.1 < 0.4 < data, (recall, data)


def test_key_table_rows_are_not_questions():
    """A paper without any bold text (all fonts merged into one): only the numbers furthest left are questions."""
    with tempfile.TemporaryDirectory() as t:
        src = str(Path(t) / "0610_w25_qp_41.pdf")
        d = pymupdf.open()
        d.new_page(width=595, height=842).insert_text((50, 100), "Cover")
        for n in (1, 2, 3):
            p = d.new_page(width=595, height=842)
            p.insert_text((49.6, 74), str(n), fontsize=11)
            p.insert_text((75, 74), f"Text of question {n}. [4]", fontsize=11)
            if n == 1:
                for row in range(1, 7):
                    p.insert_text((75, 150 + 40 * row), str(row), fontsize=11)
                    p.insert_text((110, 150 + 40 * row), f"key step {row}", fontsize=11)
        d.save(src)
        old, E.clean_copy = E.clean_copy, lambda path: path
        try:
            got = E.extract_qp(src, "theory")[1]
        finally:
            E.clean_copy = old
        assert [x["qnum"] for x in got] == [1, 2, 3]
        assert "key step 6" in got[0]["text"] and "question 2" in got[1]["text"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
