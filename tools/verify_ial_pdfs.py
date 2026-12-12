"""Verification gate for the twelve IAL Chemistry classified PDFs (WCH11–WCH16).

    CLASSIFIER_SUBJECT=chem_edexcel python tools/verify_ial_pdfs.py [output-dir]

Discovers the newest QP/MS pair per unit (or takes `--unit uN=qp=ms` triples) and checks:

Gate 5  MARK SCHEME covers (no CLASSIFIED), no "Paper W" / "Variant CH1" anywhere.
Gate 6  QP-vs-source-MS sub-part completeness (delegates to tools/audit_ial_subparts.py).
Gate 7  no Pearson margin warnings, barcodes, rough-working lines, MCQ rubric, section totals,
        or examiner-tier margin tokens.
Gate 8  running header/footer and every text span fit inside the page margins (no clipping).
Gate 9  QP count == MS count == database count, and every TOC page number hits its topic divider.
Gate 10 reclassified questions sit under their corrected topic in both QP and MS.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402

from core import db  # noqa: E402
from core.config import OUTPUT  # noqa: E402

SPEC_COUNTS = {"WCH11": 417, "WCH12": 375, "WCH13": 75, "WCH14": 317, "WCH15": 310, "WCH16": 55}
LABEL = re.compile(
    r"(January|June|October)\s+\d{4}\s*[·|]\s*Unit\s+(\d)\s*\(WCH1(\d)\)\s*[·|]\s*Question\s+(\d+)")
JUNK = [
    (re.compile(r"DO NOT WRITE IN THIS AREA", re.I), "margin warning"),
    (re.compile(r"\*[A-Z]\d{5}[A-Z0-9]{0,2}\d*\*"), "Pearson barcode"),
    (re.compile(r"\*P\d{5,}"), "Pearson barcode"),
    (re.compile(r"rough working", re.I), "rough-working line"),
    (re.compile(r"For each question,?\s*select one answer", re.I), "MCQ rubric"),
    (re.compile(r"put a line through the box", re.I), "MCQ rubric fragment"),
    (re.compile(r"TOTAL FOR (?:PAPER|SECTION)", re.I), "section/paper total"),
    (re.compile(r"^Computer$|^Graduate$|^Expert$|^Clerical$"), "examiner tier"),
]
TRUNCATED = ("Organic Chemis", "CHAPTE", "Further Organic Chemistry · Cla",
             "Organic Nitrogen Chemistry · Cla", "Halogenoalkanes & Al")
RECLASSIFIED = {
    # uid: corrected topic (checked in the DB and, via the page map, inside that topic's pages)
    "wch11_j19_qp_q14": "Introductory Organic Chemistry and Alkanes",
    "wch11_j21_qp_q13": "Introductory Organic Chemistry and Alkanes",
    "wch11_j22_qp_q11": "Introductory Organic Chemistry and Alkanes",
    "wch11_s22_qp_q13": "Introductory Organic Chemistry and Alkanes",
    "wch11_j23_qp_q15": "Introductory Organic Chemistry and Alkanes",
    "wch11_w23_qp_q15": "Introductory Organic Chemistry and Alkanes",
    "wch11_w23_qp_q17": "Introductory Organic Chemistry and Alkanes",
    "wch12_j22_qp_q18": "Introduction to Kinetics and Equilibria",
    "wch12_w23_qp_q11": "Introduction to Kinetics and Equilibria",
    "wch12_w19_qp_q19": "Redox Chemistry and Groups 1, 2 and 7",
}


def latest_pairs(out: Path) -> dict[str, tuple[Path, Path, Path]]:
    pairs: dict[str, tuple[Path, Path, Path]] = {}
    for qp in out.glob("WCH1?_*_classified_*.pdf"):
        if qp.name.endswith("_MarkScheme.pdf") or ".review." in qp.name:
            continue
        m = re.match(r"(WCH1\d)", qp.name)
        if not m:
            continue
        ms = qp.with_name(qp.stem + "_MarkScheme.pdf")
        review = qp.with_name(qp.stem + ".review.json")
        if not ms.exists() or not review.exists():
            continue
        key = m.group(1)
        if key not in pairs or qp.stat().st_mtime > pairs[key][0].stat().st_mtime:
            pairs[key] = (qp, ms, review)
    return pairs


def spans(page):
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                if span["text"].strip():
                    yield span


def gate_cover_banner(name, doc, is_ms, errors):
    first = doc[0].get_text().upper()
    if is_ms:
        if "MARK SCHEME" not in first:
            errors.append(f"{name} p.1: cover does not say MARK SCHEME")
        if "CLASSIFIED" in first:
            errors.append(f"{name} p.1: mark-scheme cover still says CLASSIFIED")
    for pno, page in enumerate(doc, 1):
        text = re.sub(r"\s+", " ", page.get_text())
        for pat, what in ((r"\bPaper W\b", "'Paper W' banner"),
                          (r"Variant CH1", "'Variant CH1' banner")):
            if re.search(pat, text):
                errors.append(f"{name} p.{pno}: {what}")


def gate_junk(name, doc, errors):
    for pno, page in enumerate(doc, 1):
        text = re.sub(r"\s+", " ", page.get_text())
        for rx, what in JUNK:
            if what == "examiner tier":
                for span in spans(page):
                    if rx.fullmatch(span["text"].strip()):
                        errors.append(f"{name} p.{pno}: {what} {span['text']!r}")
            elif rx.search(text):
                errors.append(f"{name} p.{pno}: {what}")


def gate_layout(name, doc, unit, is_ms, errors):
    word = "Mark Scheme" if is_ms else "Classified"
    want = f"IAL Chemistry · Unit {unit} (WCH1{unit}) · {word}"
    for pno, page in enumerate(doc, 1):
        W, H = page.rect.width, page.rect.height
        top = [s for s in spans(page) if s["bbox"][3] < 42]
        has_header = want in [s["text"].strip() for s in top]
        if any(w in s["text"] for s in top for w in TRUNCATED):
            errors.append(f"{name} p.{pno}: known truncated header text")
        if pno > 1:
            for span in spans(page):
                x0, y0, x1, y1 = span["bbox"]
                if x1 > W - 27 or x0 < 27:
                    errors.append(f"{name} p.{pno}: text clips the margin: {span['text'][:40]!r} ({x0:.0f}..{x1:.0f})")
                    break
        if not has_header and re.search(r"[·|] Question \d+", page.get_text()):
            errors.append(f"{name} p.{pno}: running header missing (want {want!r})")
        if pno == 1:
            continue
        foot = sorted([s for s in spans(page) if s["bbox"][1] > H - 40], key=lambda s: s["bbox"][0])
        if foot:
            if foot[-1]["bbox"][2] > W - 27:
                errors.append(f"{name} p.{pno}: footer clips the right margin")
            for a, b in zip(foot, foot[1:]):
                if b["bbox"][0] < a["bbox"][2] - 0.5:
                    errors.append(f"{name} p.{pno}: footer texts overlap: {a['text'][:25]!r} / {b['text'][:25]!r}")
                    break


def toc_topics(doc):
    rows = []
    for level, title, pno in doc.get_toc():
        if level == 2:
            m = re.match(r"(.*?)\s*\(\d+\)$", title)
            rows.append((m.group(1).strip() if m else title.strip(), pno))
    rows.sort(key=lambda r: r[1])
    return rows


def dash(s):
    """Fold dashes/dots: base-14 fonts render U+2013/U+2014 as '·' in the page text."""
    return re.sub(r"\s+", " ", s.replace("–", "-").replace("—", "-").replace("·", "-")).strip()


def gate_counts(name, qp_doc, ms_doc, review, errors):
    qp_n = sum(len(LABEL.findall(p.get_text())) for p in qp_doc)
    ms_n = sum(len(LABEL.findall(p.get_text())) for p in ms_doc)
    db_n = review["questions"]
    if qp_n != ms_n:
        errors.append(f"{name}: QP has {qp_n} questions, MS has {ms_n}")
    if qp_n != db_n:
        errors.append(f"{name}: PDF has {qp_n} questions, database has {db_n}")
    if qp_n < SPEC_COUNTS[name]:
        errors.append(f"{name}: {qp_n} questions is below the specification's {SPEC_COUNTS[name]}")
    if review.get("ms_missing"):
        errors.append(f"{name}: {review['ms_missing']} mark schemes missing")
    return qp_n


def gate_toc(name, doc, errors):
    topics = toc_topics(doc)
    for idx, (topic, pno) in enumerate(topics):
        end = topics[idx + 1][1] if idx + 1 < len(topics) else len(doc) + 1
        text = " ".join(re.sub(r"\s+", " ", doc[p - 1].get_text()) for p in range(pno, min(end, pno + 2)))
        if dash(topic) not in dash(text):
            errors.append(f"{name}: TOC says {topic!r} starts on p.{pno}, but it does not")


def gate_reclassified(name, review, doc, errors, rows):
    topics = toc_topics(doc)
    starts = {dash(t): p for t, p in topics}
    order = [dash(t) for t, _ in topics]
    pages = review["pages"]
    for uid, topic in RECLASSIFIED.items():
        if uid not in pages:
            continue
        if uid not in rows:
            errors.append(f"{uid}: question is missing from the database")
            continue
        if rows[uid] != topic:
            errors.append(f"{uid}: database topic is {rows[uid]!r}, expected {topic!r}")
            continue
        key = dash(topic)
        if key not in starts:
            errors.append(f"{uid}: topic {topic!r} is missing from the booklet")
            continue
        p0 = pages[uid][0] + 1
        i = order.index(key)
        lo = starts[key]
        hi = starts[order[i + 1]] if i + 1 < len(order) else len(doc) + 1
        if not lo <= p0 < hi:
            errors.append(f"{uid}: printed on p.{p0}, outside {topic!r} (pp.{lo}–{hi - 1})")


def main(argv):
    out = Path(argv[1]) if len(argv) > 1 else Path(OUTPUT)
    pairs = latest_pairs(out)
    if not pairs:
        raise SystemExit(f"No built WCH1x pairs found under {out}")
    errors: list[str] = []
    counts: dict[str, int] = {}
    with db.conn() as c:
        rows = {r["uid"]: r["topic"] for r in c.execute("SELECT uid, topic FROM questions")}
    for unit, (qp, ms, review_path) in sorted(pairs.items()):
        review = json.loads(review_path.read_text(encoding="utf-8"))
        qp_doc, ms_doc = pymupdf.open(qp), pymupdf.open(ms)
        n = int(unit[-1])
        for doc, is_ms, label in ((qp_doc, False, "QP"), (ms_doc, True, "MS")):
            name = f"{unit} {label}"
            gate_cover_banner(name, doc, is_ms, errors)
            gate_junk(name, doc, errors)
            gate_layout(name, doc, n, is_ms, errors)
            gate_toc(name, doc, errors)
        counts[unit] = gate_counts(unit, qp_doc, ms_doc, review, errors)
        gate_reclassified(f"{unit}", review, qp_doc, errors, rows)
        qp_doc.close()
        ms_doc.close()

    print("question counts:", ", ".join(f"{u} {counts[u]} (spec {SPEC_COUNTS[u]})" for u in sorted(counts)))
    print(f"total: {sum(counts.values())} questions")
    print("sub-part audit:")
    env = dict(os.environ, CLASSIFIER_SUBJECT="chem_edexcel")
    audit = subprocess.run([sys.executable, str(ROOT / "tools/audit_ial_subparts.py")],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    for line in audit.stdout.splitlines():
        if line.startswith(("questions checked", "crop/extraction", "source QP/MS", "foreign-question")):
            print("  " + line)
    if audit.returncode:
        errors.append("sub-part audit failed (missing crops or foreign-question labels)")

    if errors:
        print(f"\nBUILD FAILED — {len(errors)} error(s):")
        for e in errors[:80]:
            print("  " + e)
        return 1
    print("\nALL GATES PASSED — safe to upload the 12 IAL classified PDFs to Drive.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
