"""Verification gate for the four 4XCH1 modular booklets.

    CLASSIFIER_SUBJECT=chem_edexcel_igcse_modular \
        python tools/verify_4xch1_pdfs.py <dir> <u1_qp> <u1_ms> <u2_qp> <u2_ms>

Checks every page of every file: no raw session codes, Pearson rubric, margin warnings or
barcodes; mark-scheme covers say MARK SCHEME; no mark-scheme page contains another source
question's answer row; no page ends in a detached table header.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pymupdf

QP_PATTERNS = [
    (r"\bj\s+20\d{2}\b", "raw 'j YYYY' session label"),
    (r"Some questions must be answered with a cross", "Pearson cross-in-a-box rubric"),
    (r"put a line through the box", "Pearson rubric fragment"),
    (r"DO NOT WRITE IN THIS AREA", "Pearson margin warning"),
    (r"\*[A-Z]\d{5}[A-Z]{1,2}\d+\*", "Pearson barcode"),
]
MS_PATTERNS = [
    (r"\bj\s+20\d{2}\b", "raw 'j YYYY' session label"),
    (r"Some questions must be answered with a cross", "Pearson rubric"),
    (r"DO NOT WRITE IN THIS AREA", "Pearson margin warning"),
    (r"\*[A-Z]\d{5}[A-Z]{1,2}\d+\*", "Pearson barcode"),
]
LABEL = re.compile(r"^\s*Q(\d+)\s+Mark scheme\b.*?Question\s+(\d+)\b", re.I)
ANSWER_ROW = re.compile(
    r"^\s*\*?(\d{1,2})\s+(?:\([a-h]\)(?=\s*(?:\([ivx]+\)|[A-Z(]))|[a-h](?=\s+M\d))")
TOTAL = re.compile(r"Total\s+for\s+Question\s+(\d+)", re.I)
HEADER_ROW = re.compile(
    r"^\s*(?:Question(?:\s+number)?\s+)?Answer\s+(?:Notes\s+)?(?:Marks?|Additional\s+guidance)\s*$", re.I)


def page_lines(page):
    return [ln.strip() for ln in page.get_text().splitlines() if ln.strip()]


def check(path: Path, is_qp: bool, errors: list[str]):
    doc = pymupdf.open(path)
    patterns = QP_PATTERNS if is_qp else MS_PATTERNS
    for idx, page in enumerate(doc, start=1):
        text = page.get_text()
        norm = re.sub(r"\s+", " ", text)
        for pat, label in patterns:
            if re.search(pat, norm, re.I):
                errors.append(f"{path.name} p.{idx}: {label}")
        lines = page_lines(page)

        if not is_qp:
            if idx == 1 and "MARK SCHEME" not in norm.upper():
                errors.append(f"{path.name} p.1: cover does not say MARK SCHEME")
            label = LABEL.search(norm[:220])
            source_q = int(label.group(2)) if label else None
            if source_q is not None:
                for m in TOTAL.findall(norm):
                    if int(m) != source_q:
                        errors.append(
                            f"{path.name} p.{idx}: crop for source Q{source_q} contains "
                            f"'Total for Question {m}'")
                for ln in lines:
                    m = ANSWER_ROW.match(ln)
                    if m and int(m.group(1)) != source_q and re.search(r"[A-Za-z]", ln):
                        errors.append(
                            f"{path.name} p.{idx}: crop for source Q{source_q} contains "
                            f"a Q{m.group(1)} answer row: {ln[:50]!r}")
                        break
            # A table header belongs at the top of a page, never after the Total row.
            seen_total = any(t.lower() in norm.lower() for t in ("total for question", "total for question =" ))
            for n, ln in enumerate(lines):
                if HEADER_ROW.match(ln) and (n > 3 or seen_total):
                    errors.append(f"{path.name} p.{idx}: detached table header {ln!r}")
                    break
    doc.close()


def main(argv):
    if len(argv) != 6:
        raise SystemExit(__doc__)
    base = Path(argv[1])
    names = dict(zip(("u1_qp", "u1_ms", "u2_qp", "u2_ms"), argv[2:]))
    errors: list[str] = []
    for key, name in names.items():
        check(base / name, key.endswith("_qp"), errors)
    if errors:
        print("BUILD FAILED:")
        print("\n".join(errors[:60]))
        raise SystemExit(1)
    print("ALL CHECKS PASSED — safe to upload all 4 PDFs to Drive.")


if __name__ == "__main__":
    main(sys.argv)
