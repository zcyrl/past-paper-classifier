"""Extend IAL question-paper crops that stop before their own "(Total for Question N = ...)" line.

    CLASSIFIER_SUBJECT=chem_edexcel python tools/repair_ial_truncated_qp.py [--dry-run]

Some stored QP regions end early: a wrapped text line, a table row or a graph axis value in the left
column was taken for the start of the next question, so the rest of the question (options, grids,
later sub-parts) never reached the booklet. Every Pearson IAL question ends with its own Total line,
so that line is a reliable end marker. For each question whose crops do not contain its Total but
whose source paper does (on the last cropped page or up to four pages later), the last region is
extended down to the Total line, and any pages in between are added as full-body regions.
Idempotent: a question whose crops already include its Total is left alone.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402

from core.config import DATA  # noqa: E402

FOOTER = re.compile(r"^(\*P\d+|Turn over|PMT|DO NOT WRITE IN THIS AREA|\d{1,2})$")


def total_re(n: int):
    return re.compile(rf"\(?\s*Total\s+for\s+Question\s+{n}\s*=", re.I)


def lines(page):
    out = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            if abs(line["dir"][1]) > 0.1:
                continue
            text = "".join(s["text"] for s in line["spans"]).strip()
            if text:
                out.append((*line["bbox"], text))
    return sorted(out, key=lambda l: (l[1], l[0]))


def body_bottom(page_lines, height):
    ys = [l[3] for l in page_lines if l[3] < height - 50 and not FOOTER.match(l[4])]
    return (max(ys) + 2) if ys else height - 60


def in_crops(doc, segs, rx) -> bool:
    for p, x0, y0, x1, y1 in segs:
        if rx.search(doc[int(p)].get_text("text", clip=pymupdf.Rect(x0, y0 - 1, x1, y1 + 1))):
            return True
    return False


def repair(doc, segs, n):
    rx = total_re(n)
    if not segs or in_crops(doc, segs, rx):
        return None
    last = int(segs[-1][0])
    x0, x1 = segs[-1][1], segs[-1][3]
    for p in range(last, min(len(doc), last + 5)):
        L = lines(doc[p])
        hit = next((l for l in L if rx.search(l[4])), None)
        if hit is None:
            continue
        new = [list(s) for s in segs]
        for q in range(last, p + 1):
            bottom = hit[3] + 3 if q == p else body_bottom(lines(doc[q]), doc[q].rect.height)
            if q == last:
                new[-1][4] = max(new[-1][4], bottom)
            else:
                top = min((l[1] for l in lines(doc[q]) if l[1] > 40 and not FOOTER.match(l[4])), default=56.0) - 2
                new.append([q, x0, top, x1, bottom])
        return new
    return None


def main(argv):
    dry = "--dry-run" in argv
    import sqlite3
    con = sqlite3.connect(DATA / "classifier.db")
    rows = con.execute("select uid, file, qnum, segs from questions where category like 'u%' "
                       "and excluded=0 and dup_of is null and segs is not null").fetchall()
    fixed = []
    cache = {}
    for uid, file, qnum, segs in rows:
        segs = json.loads(segs)
        doc = cache.get(file) or cache.setdefault(file, pymupdf.open(DATA / "papers" / file))
        new = repair(doc, segs, int(qnum))
        if new:
            fixed.append((uid, segs, new))
            if not dry:
                con.execute("update questions set segs=? where uid=?", (json.dumps(new), uid))
    if not dry:
        con.commit()
    for uid, old, new in fixed:
        print(uid, "pages", sorted({int(s[0]) for s in old}), "->", sorted({int(s[0]) for s in new}),
              "bottom", round(old[-1][4], 1), "->", round(new[-1][4], 1))
    print(("would fix" if dry else "fixed"), len(fixed), "of", len(rows), "questions")


if __name__ == "__main__":
    main(sys.argv[1:])
