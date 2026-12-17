"""Clamp stored question/mark-scheme crop rectangles to the text rows they belong to.

    CLASSIFIER_SUBJECT=chem_edexcel python tools/clamp_ial_segs.py [--dry-run]

The cropper stores [page, x0, y0, x1, y1] regions. A fixed vertical pad can leave the tail of
the previous question or the first row of the next one inside the crop, and a region that ends
mid-line prints half a line (a stray "Number" from the table header, a clipped "(Tot" total).

This tool re-reads each region's source page, snaps the top and bottom edges to whole text
lines, caps the region at the first row that belongs to a different question, drops
header-only slivers, and writes the cleaned regions back to the database. It is idempotent.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402

from core import db  # noqa: E402
from core.extract import MS_HEADER_WORDS  # noqa: E402

LABEL = re.compile(r"^\*?(\d{1,2})(?:\([a-z]\)|\([ivx]{1,4}\)|[a-z]\))?$")
QP_STEM = re.compile(r"^(\d{1,2})\s+\S")
TOTAL = re.compile(r"\(Total (?:for )?Question\s+(\d+)\s*=")
WORD = re.compile(r"[a-z]+")


class PageLines:
    def __init__(self, page):
        self.w = page.rect.width
        self.lines = []
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                if abs(line["dir"][1]) > 0.1:            # rotated margin text
                    continue
                text = "".join(s["text"] for s in line["spans"]).strip()
                if text:
                    self.lines.append((*line["bbox"], text))
        self.lines.sort(key=lambda l: (l[1], l[0]))

    def label(self, line):
        text = line[4]
        m = LABEL.fullmatch(text)
        if m and line[0] < 0.16 * self.w:      # the label column, not the answer column
            return int(m.group(1))
        return None

    def qp_stem(self, line):
        # A question number sits in the narrow number column (x ~ 43 pt on A4). Wrapped text, table
        # rows and graph axes start further right, so they must not end the crop.
        m = QP_STEM.match(line[4])
        if m and line[0] < 0.09 * self.w:
            return int(m.group(1))
        return None

    def total(self, line):
        m = TOTAL.search(line[4])
        return int(m.group(1)) if m else None

    def header(self, line):
        words = set(WORD.findall(line[4].lower()))
        return bool(words) and words <= MS_HEADER_WORDS


def clamp(lines: PageLines, rect, n: int, mode: str):
    """Return (rect, reason) or (None, reason) when the region is empty."""
    x0, y0, x1, y1 = rect

    def own(line) -> bool:
        return lines.label(line) == n or lines.total(line) == n

    def is_boundary(L) -> bool:
        """A row that ends this crop because it starts something else.

        QP mode must ONLY use a real question stem ("18 Next question ...") or another question's
        Total line. The generic label() check must not run on question papers: a results table's
        first column holds bare numbers ("1", "2", ...) starting around x=66pt, inside label()'s
        0.16w column - treating those as question labels capped crops right after the table header
        and silently dropped every data row (74 questions in chem_edexcel, found 2026-12-15).
        Mark schemes keep label() - their question column really does start with bare labels.
        """
        if mode == "qp":
            return lines.qp_stem(L) not in (None, n) or lines.total(L) not in (None, n)
        return lines.label(L) not in (None, n) or lines.total(L) not in (None, n)

    def foreign(L) -> bool:
        return is_boundary(L)

    for _ in range(6):                                # snap the top edge to a line boundary
        hit = [L for L in lines.lines if L[1] < y0 < L[3] - 0.5]
        if not hit:
            break
        L = hit[0]
        if lines.header(L) or foreign(L):
            # The stacked "Number" header often overlaps the first sub-part row by a
            # point or two.  Do not step past that row: start at its top and accept
            # the few points of header that remain above it.
            below = sorted((L2 for L2 in lines.lines if L2[1] > y0),
                           key=lambda l: (l[1], l[0]))
            nxt = next((L2 for L2 in below if not lines.header(L2)), None)
            if nxt is not None and not foreign(nxt):
                y0 = max(y0, min(L[3] + 1, nxt[1]))
            else:
                y0 = max(y0, L[3] + 1)                # drop the header/clipped foreign row
            if y0 <= L[3] - 0.5:                      # header still overlaps: keep the row
                break
        else:
            y0 = max(y0, L[1] - 2)                    # keep the whole line, never move up
    if y1 - y0 < 6:
        return None, "shorter than 6pt after top snap"

    # Never cut above the question's own "(Total for Question n = ...)" line on this page.
    own_total = min((L[1] for L in lines.lines if L[1] > y0 and lines.total(L) == n), default=None)

    boundary = None
    for L in lines.lines:
        if L[1] <= y0 + 3:
            continue
        if own_total is not None and L[1] < own_total:
            continue
        if is_boundary(L):
            boundary = L[1] - 2
            break
    if boundary is not None:
        y1 = min(y1, boundary)

    for _ in range(6):                                # snap the bottom edge to a line boundary
        hit = [L for L in lines.lines if L[1] < y1 < L[3] - 0.5]
        if not hit:
            break
        L = hit[0]
        if lines.header(L):
            y1 = min(y1, L[1] - 0.1)                  # keep a total that ends just above the header
        elif foreign(L):
            y1 = min(y1, L[1] - 2)                    # drop the foreign row, never grow
        else:
            y1 = L[3] + 2                             # never print half a line
        if boundary is not None:
            y1 = min(y1, boundary)
        if y1 - y0 < 6:
            return None, "shorter than 6pt after bottom snap"

    # A crop that ends on a repeated table header (no rows of its own below it) must
    # drop that header; otherwise a stray "Question / number" prints under the answer.
    tail = [L for L in lines.lines if y0 - 1 <= L[1] and L[3] <= y1 + 1]
    while tail and lines.header(tail[-1]):
        tail.pop()
    if tail and len(tail) < len([L for L in lines.lines if y0 - 1 <= L[1] and L[3] <= y1 + 1]):
        first_hdr = None
        for L in reversed([L for L in lines.lines if y0 - 1 <= L[1] and L[3] <= y1 + 1]):
            if lines.header(L):
                first_hdr = L
            else:
                break
        if first_hdr is not None and tail:
            y1 = min(y1, first_hdr[1] - 0.1)
            if y1 - y0 < 6:
                return None, "header-only sliver"

    inside = [L for L in lines.lines if y0 - 1 <= L[1] and L[3] <= y1 + 1]
    words = set(WORD.findall(" ".join(L[4] for L in inside).lower()))
    if words and words <= MS_HEADER_WORDS:
        return None, "header-only sliver"
    return (x0, y0, x1, y1), "clamped"


def clamp_list(doc, raw, n: int, mode: str):
    out, notes = [], []
    cache = {}
    for seg in raw:
        pno, x0, y0, x1, y1 = seg
        if pno not in cache:
            cache[pno] = PageLines(doc[pno])
        rect, why = clamp(cache[pno], (x0, y0, x1, y1), n, mode)
        if rect is None:
            notes.append(f"p{pno}: {why}")
        else:
            out.append([pno, round(rect[0], 1), round(rect[1], 1), round(rect[2], 1), round(rect[3], 1)])
            if (rect[1], rect[3]) != (y0, y1):
                notes.append(f"p{pno}: {y0:.1f}-{y1:.1f} -> {rect[1]:.1f}-{rect[3]:.1f}")
    if not out:
        return None, notes
    return out, notes


def main(argv):
    dry = "--dry-run" in argv
    changed_qp = changed_ms = dropped = 0
    with db.conn() as c:
        rows = c.execute(
            "SELECT uid, qnum, src, segs, ms_src, ms_segs FROM questions "
            "WHERE category IN ('u1','u2','u3','u4','u5','u6')").fetchall()
        docs = {}
        for r in rows:
            n = int(r["qnum"] or 0)
            for kind, src_key, seg_key in (("qp", "src", "segs"), ("ms", "ms_src", "ms_segs")):
                src = r[src_key]
                raw = json.loads(r[seg_key] or "[]")
                if not src or not raw:
                    continue
                if src not in docs:
                    docs[src] = pymupdf.open(src)
                out, notes = clamp_list(docs[src], raw, n, kind)
                if out is None:
                    dropped += 1
                    notes = [f"{r['uid']} {kind}: dropped ({notes[-1] if notes else 'empty'})"]
                if out is not None and out != raw:
                    if kind == "qp":
                        changed_qp += 1
                    else:
                        changed_ms += 1
                    if not dry:
                        db.set_fields(c, r["uid"], **{seg_key: json.dumps(out)})
                if notes and (out is None or len(notes) > 0) and "-v" in argv:
                    print(r["uid"], kind, "; ".join(notes[:4]))
        for d in docs.values():
            d.close()
    print(f"{'would clamp' if dry else 'clamped'}: QP {changed_qp}, MS {changed_ms}, dropped {dropped}")


if __name__ == "__main__":
    main(sys.argv)
