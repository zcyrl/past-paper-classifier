"""Audit every IAL mark-scheme crop against the sub-part labels in its question paper.

    CLASSIFIER_SUBJECT=chem_edexcel python tools/audit_ial_subparts.py [--all]

A question's QP crop (stored text) gives the ordered labels (a), (i), (ii) ...; the MS crop is
re-read from the source PDF with the stored ``ms_segs``.  Any QP label missing from the MS crop
is a data-loss bug; any label belonging to Q-1/Q+1 is a crop bleed.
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
from core.extract import extract_ms_theory, local_path, page_info, seg_text  # noqa: E402

LABEL_QP = re.compile(r"^\s*((?:\s*\([a-h]\)|\s*\([ivx]+\))+)(?=[ \t])", re.M)
LABEL_MS = re.compile(r"^\s*\*?\d{1,2}\s*((?:\(?[a-h]\)?(?:\s*\([ivx]+\))?|\([ivx]+\))+)", re.M)
PART = re.compile(r"\(?([a-h]|[ivx]+)\)?")


def _ordered(text: str, rx: re.Pattern) -> list[str]:
    out, top = [], None
    for m in rx.finditer(text):
        for p in PART.finditer(m.group(1)):
            v = p.group(1)
            if re.fullmatch(r"[ivx]+", v):
                out.append(f"{top}.{v}" if top else v)
            else:
                top = v
                out.append(v)
    seen, uniq = set(), []
    for v in out:
        if v not in seen:
            seen.add(v)
            uniq.append(v)
    return uniq


def labels(text: str, ms: bool = False) -> list[str]:
    # Sub-part labels sit at the start of a line / MS answer row. "(g)" in "CO2(g)" is a state symbol,
    # not a sub-part, so an inline bracket is never treated as one.
    return _ordered(text, LABEL_MS if ms else LABEL_QP)


def crop_text(segs, doc):
    parts = []
    for pno, x0, y0, x1, y1 in segs:
        inf = page_info(doc[pno], is_ms=True)
        parts.append(seg_text(inf, pymupdf.Rect(x0, y0, x1, y1)))
    return "\n".join(parts)


def crop_number_labels(segs, doc) -> list[int]:
    """Source-question numbers printed in the left-hand label column of a MS crop."""
    out = []
    for pno, x0, y0, x1, y1 in segs:
        inf = page_info(doc[pno], is_ms=True)
        for L in inf.lines:
            if not (y0 - 1 <= L.y0 <= y1 + 1) or L.x0 > 0.13 * inf.w:
                continue
            m = re.match(r"^\*?(\d{1,2})\s*(?:\(|[a-h](?:\(|$|\s))", L.text.strip())
            if m:
                out.append(int(m.group(1)))
    return out


def main() -> int:
    only_all = "--all" in sys.argv
    cats = None if only_all else ("u1", "u2", "u3", "u4", "u5", "u6")
    where = "ms_src!='' AND ms_segs IS NOT NULL AND ms_segs!=''"
    params: tuple = ()
    if cats:
        where += " AND category IN (%s)" % ",".join("?" * len(cats))
        params = cats
    missing, foreign, empty, qp_gap = [], [], [], []
    docs: dict[str, pymupdf.Document] = {}
    expected: dict[tuple[str, int], list[str]] = {}
    with db.conn() as c:
        rows = c.execute(
            f"SELECT uid, qnum, category, text, ms_segs, ms_src FROM questions WHERE {where} "
            "ORDER BY category, file, qnum", params
        ).fetchall()
        n_by_src = {
            r["ms_src"]: r["n"] for r in c.execute(
                "SELECT ms_src, MAX(qnum) AS n FROM questions WHERE ms_src IS NOT NULL "
                "AND ms_src!='' GROUP BY ms_src"
            ).fetchall()
        }
        for r in rows:
            segs = json.loads(r["ms_segs"])
            if not segs:
                empty.append(r["uid"])
                continue
            path = local_path(r["ms_src"])
            doc = docs.setdefault(path, pymupdf.open(path))
            n = int(n_by_src.get(r["ms_src"]) or r["qnum"])
            key = (path, int(r["qnum"]))
            if key not in expected:
                src, res = extract_ms_theory(path, n)
                if src != path:
                    docs.setdefault(src, pymupdf.open(src))
                expected[key] = labels(crop_text(res.get(int(r["qnum"]), []),
                                                 docs.get(src) or doc), ms=True)
            ms = labels(crop_text(segs, doc), ms=True)
            miss = [x for x in expected[key] if x not in ms]
            if miss:
                missing.append((r["uid"], r["qnum"], miss, expected[key], ms))
            qp = labels(r["text"] or "")
            qp_miss = [x for x in qp if x not in ms]
            if qp_miss:
                qp_gap.append((r["uid"], r["qnum"], qp_miss))
            # top-level numbered labels from a neighbouring source question in this crop
            in_crop = crop_number_labels(segs, doc)
            bad = sorted({x for x in in_crop if x != int(r["qnum"])})
            if bad:
                foreign.append((r["uid"], int(r["qnum"]), bad))
    for d in docs.values():
        d.close()
    print(f"questions checked: {len(rows)}  empty crops: {len(empty)}")
    print(f"crop/extraction label mismatches: {len(missing)}")
    for uid, qn, miss, exp, got in missing[:40]:
        print(f"  {uid} (Q{qn}) missing {miss}  expected={exp[:10]} crop={got[:10]}")
    print(f"source QP/MS label gaps (informational): {len(qp_gap)}")
    for uid, qn, miss in qp_gap[:15]:
        print(f"  {uid} (Q{qn}) QP labels absent from source MS {miss}")
    print(f"foreign-question labels: {len(foreign)}")
    for uid, qn, bad in foreign[:20]:
        print(f"  {uid} (Q{qn}) also contains Q{bad}")
    return 1 if (missing or empty or foreign) else 0


if __name__ == "__main__":
    raise SystemExit(main())
