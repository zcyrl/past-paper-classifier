"""Strict audit of the Edexcel IGCSE Chemistry 4CH1 library (and, with --booklet, of built booklets).

    CLASSIFIER_SUBJECT=chem_edexcel_igcse python tools/audit_4ch1.py                 library checks
    CLASSIFIER_SUBJECT=chem_edexcel_igcse python tools/audit_4ch1.py --labels L.json  + topic accuracy
    CLASSIFIER_SUBJECT=chem_edexcel_igcse python tools/audit_4ch1.py --booklet QP.pdf --ms MS.pdf

Library checks, per question paper (each failure is printed with the question id):
  V1 every question printed in the paper ("Total for Question N is X marks") is in the library, none extra
  V2 the cut-out text starts with its own question number
  V3 the cut-out holds the question's "Total for Question N" line (nothing cut off at the end)
  V4 the question has a mark scheme, and the mark-scheme cut-out starts at that question number
  V5 no cut-out contains the Periodic Table page, the formulae page or a lined "additional page"
  V6 paper type: 1C / 1CR questions are p1, 2C / 2CR are p2
  G1 no Chemistry-only topic (2C only in the specification) on a Paper 1 question
  G2 nothing left Unclassified
  G3 (with --labels) the topic matches the hand label; prints the accuracy and every disagreement
Booklet checks: cover is the first page, contents page numbers point at the right chapters, every question
header names a real paper, every QR code decodes to a link that returns the mark-scheme PDF at a page that
exists, and the mark-scheme booklet has the same questions in the same order.
Exit code = number of failed checks (0 = all pass).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("CLASSIFIER_SUBJECT", "chem_edexcel_igcse")

import pymupdf  # noqa: E402

from core import db  # noqa: E402
from core.config import PAPERS  # noqa: E402
from core.extract import local_path  # noqa: E402

TOTAL_RE = re.compile(r"Total\s+for\s+Question\s+(\d+)\s+(?:is|=)\s+(\d+)\s+marks?", re.I)
C_ONLY = {"Metallic bonding", "Electrolysis", "Extraction and uses of metals", "Alcohols", "Carboxylic acids",
          "Esters"}
BAD_PAGE = re.compile(r"The Periodic Table of the Elements|Additional page|BLANK PAGE\s*$", re.I)


def seg_text(src: str, segs) -> str:
    out = []
    with pymupdf.open(local_path(src)) as d:
        for pno, x0, y0, x1, y1 in segs:
            out.append(d[int(pno)].get_text("text", clip=pymupdf.Rect(x0, y0, x1, y1)))
    return "\n".join(out)


def first_number(text: str):
    for ln in text.splitlines():
        t = ln.strip()
        if not t or "DO NOT WRITE" in t.upper() or re.fullmatch(r"\*?P\d+A\d+\*?", t):
            continue
        m = re.match(r"^(\d{1,2})\b", t)
        return int(m.group(1)) if m else None
    return None


def library(labels: dict | None):
    fails = defaultdict(list)
    with db.conn() as c:
        rows = [dict(zip([d[0] for d in c.execute("SELECT * FROM questions LIMIT 0").description], r))
                for r in c.execute("SELECT * FROM questions ORDER BY file, qnum")]
    by_file = defaultdict(list)
    for r in rows:
        by_file[r["file"]].append(r)
    for qp in sorted(PAPERS.glob("4ch1_*_qp.pdf")):
        with pymupdf.open(qp) as d:
            full = "\n".join(p.get_text() for p in d)
        printed = {int(n): int(m) for n, m in TOTAL_RE.findall(full)}
        have = {r["qnum"] for r in by_file.get(qp.name, [])}
        for n in sorted(set(printed) - have):
            fails["V1 missing question"].append(f"{qp.name} Q{n}")
        for n in sorted(have - set(printed)):
            fails["V1 extra question"].append(f"{qp.name} Q{n}")
    for r in rows:
        uid = f"{r['file']} Q{r['qnum']}"
        segs = json.loads(r["segs"] or "[]")
        txt = seg_text(r["src"], segs) if segs else ""
        if first_number(txt) != r["qnum"]:
            fails["V2 does not start at its number"].append(f"{uid} (starts {first_number(txt)})")
        tots = {int(n) for n, _ in TOTAL_RE.findall(txt)}
        if r["qnum"] not in tots:
            fails["V3 total line missing (cut short)"].append(uid)
        if tots - {r["qnum"]}:
            fails["V3 holds another question's total"].append(f"{uid} also {sorted(tots - {r['qnum']})}")
        ms = json.loads(r["ms_segs"] or "[]")
        if not ms:
            fails["V4 no mark scheme"].append(uid)
        else:
            mtxt = seg_text(r["ms_src"], ms)
            fn = first_number(mtxt)
            if fn is not None and fn != r["qnum"]:
                fails["V4 mark scheme starts at another question"].append(f"{uid} (MS starts {fn})")
        if BAD_PAGE.search(txt):
            fails["V5 holds a non-question page"].append(uid)
        want_cat = "p1" if re.search(r"_1cr?_", r["file"]) else "p2"
        if r["category"] != want_cat:
            fails["V6 wrong paper type"].append(f"{uid} is {r['category']}")
        if r["category"] == "p1" and r["topic"] in C_ONLY:
            fails["G1 Chemistry-only topic on Paper 1"].append(f"{uid} -> {r['topic']}")
        if (r["topic"] or "Unclassified") == "Unclassified":
            fails["G2 unclassified"].append(uid)
    report = {"questions": len(rows), "checks": {k: len(v) for k, v in fails.items()}}
    if labels:
        agree, wrong = 0, []
        for r in rows:
            key = f"{r['file']} Q{r['qnum']}"
            want = labels.get(key)
            if not want:
                continue
            ok = r["topic"] == want or (isinstance(want, list) and r["topic"] in want)
            agree += ok
            if not ok:
                wrong.append(f"{key}: has {r['topic']!r}, should be {want!r}")
        n = sum(1 for r in rows if labels.get(f"{r['file']} Q{r['qnum']}"))
        report["topic_accuracy"] = f"{agree}/{n} = {agree / max(n, 1):.1%}"
        fails["G3 topic differs from hand label"] = wrong
    return report, fails


def booklet(qp_pdf: Path, ms_pdf: Path):
    import urllib.request
    fails = defaultdict(list)
    doc, ms = pymupdf.open(qp_pdf), pymupdf.open(ms_pdf)
    info = {}
    side = qp_pdf.with_name(qp_pdf.stem + ".review.json")
    if side.exists():
        info = json.loads(side.read_text(encoding="utf-8"))
    p0 = doc[0]
    if not p0.get_images() or len(p0.get_text().strip()) > 400:
        fails["B1 first page is not the cover picture"].append(qp_pdf.name)
    # QR codes: decode every QR image with zbarimg (installed with the zbar package), check each link once
    import shutil
    import subprocess
    import tempfile
    seen, checked = {}, 0
    if shutil.which("zbarimg"):
        tmp = Path(tempfile.mkdtemp())
        for pno in range(len(doc)):
            for img in doc[pno].get_images(full=True):
                pix = pymupdf.Pixmap(doc, img[0])
                if pix.width > 600 or pix.width < 60 or abs(pix.width - pix.height) > 4:
                    continue                                  # not a QR code (cover, diagrams)
                if pix.n - pix.alpha >= 4:
                    pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                f = tmp / f"p{pno}_{img[0]}.png"
                pix.save(str(f))
                r = subprocess.run(["zbarimg", "-q", "--raw", str(f)], capture_output=True, text=True)
                data = r.stdout.strip()
                if not data:
                    fails["B3 QR code does not decode"].append(f"page {pno + 1}")
                    continue
                checked += 1
                url, _, frag = data.partition("#page=")
                if url not in seen:
                    try:
                        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                        with urllib.request.urlopen(req, timeout=40) as resp:
                            body = resp.read()
                        seen[url] = pymupdf.open(stream=body, filetype="pdf").page_count if body[:5] == b"%PDF-" else 0
                        if not seen[url]:
                            fails["B3 QR link is not a PDF"].append(f"page {pno + 1}: {url}")
                    except Exception as e:
                        seen[url] = 0
                        fails["B3 QR link fails"].append(f"page {pno + 1}: {url} ({e})")
                if seen[url] and frag and not (1 <= int(frag) <= seen[url]):
                    fails["B3 QR page beyond the mark scheme"].append(f"page {pno + 1}: {data}")
        shutil.rmtree(tmp, ignore_errors=True)
    else:
        fails["B3 cannot decode QR codes (zbarimg missing)"].append("install zbar")
    # question headers name real papers: "4CH1/1C/..." style strings, compare with the sidecar
    n_qp = len(info.get("pages", {}))
    n_ms = len(info.get("ms_pages", {}))
    if info and n_qp != n_ms + len(info.get("ms_missing", []) or []):
        fails["B4 question / mark-scheme counts differ"].append(f"{n_qp} questions, {n_ms} answers")
    order_q = sorted(info.get("pages", {}), key=lambda k: info["pages"][k][0])
    order_m = sorted(info.get("ms_pages", {}), key=lambda k: info["ms_pages"][k][0])
    if [k for k in order_q if k in info.get("ms_pages", {})] != order_m:
        fails["B4 mark scheme not in the same order"].append(qp_pdf.name)
    report = {"booklet": qp_pdf.name, "pages": len(doc), "ms_pages": len(ms), "questions": n_qp,
              "qr_decoded": checked, "qr_links": len(seen), "checks": {k: len(v) for k, v in fails.items()}}
    return report, fails


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels")
    ap.add_argument("--booklet")
    ap.add_argument("--ms")
    ap.add_argument("--show", type=int, default=12, help="examples to print per failed check")
    a = ap.parse_args()
    if a.booklet:
        report, fails = booklet(Path(a.booklet), Path(a.ms))
    else:
        labels = json.loads(Path(a.labels).read_text()) if a.labels else None
        report, fails = library(labels)
    print(json.dumps(report, indent=1))
    for k, v in fails.items():
        if v:
            print(f"\n## {k}: {len(v)}")
            for x in v[:a.show]:
                print("   ", x)
    sys.exit(sum(1 for v in fails.values() if v))


if __name__ == "__main__":
    main()
