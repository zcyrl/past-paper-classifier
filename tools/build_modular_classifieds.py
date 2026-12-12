"""Build the modular classified booklets for one subject, with its unit cover.

Item 2 of the 2026-12-12 update. Run it once per subject (core/config.py reads CLASSIFIER_SUBJECT once):

    CLASSIFIER_SUBJECT=chem_edexcel python tools/build_modular_classifieds.py
    CLASSIFIER_SUBJECT=chem_edexcel_igcse_modular python tools/build_modular_classifieds.py

AL (chem_edexcel): one booklet per IAL unit WCH11–WCH16 (AS units 1–3, A2 units 4–6), from the unit's own
papers, cover data/covers/uN.jpg.
OL (chem_edexcel_igcse_modular): one booklet per 4XCH1 unit 4WCH1 / 4WCH2, from the borrowed 4CH1 linear papers
(category "lin") restricted to that unit's four topics in the "modular" grouping, cover data/covers/uN.jpg.

Every build writes a .review.json beside the PDFs (same as the Studio), so Review can page through it.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config import OUTPUT, SUBJECT, TOPICS_FILE        # noqa: E402
from core import grouping as grp                            # noqa: E402
from core.preview import run_build                          # noqa: E402

BASE = {
    "author": "Dr. Mohamed Adel",
    "wm": "",
    "op": 0.10,
    "newpage": True,
    "with_cover": True,
    "per_topic": True,
    "show_also": True,
    "dividers": True,
    "qr_mode": "online",       # each question's QR opens its own mark scheme PDF at the right page
    "qr_url": "",
    "require_ms": True,
    "drop_removed": True,
    "dups": False,
    "grouping": "topics",
    "chapter_years": None,
    "only": None,
    "use_cover_image": True,
}


def one(category: str, title: str, suffix: str, topics: list, years, sessions, grouping="topics",
        cover_category: str | None = None, code: str | None = None):
    settings = dict(BASE, category=category, title=title, name_suffix=suffix, topics=list(topics),
                    years=list(years), sessions=list(sessions), grouping=grouping,
                    cover_category=cover_category or category,
                    ms_cover_category=(f"{cover_category}_ms" if SUBJECT in ("chem_edexcel", "chem_edexcel_igcse_modular") else None))
    print(f"\n=== {title}  (category {category}, grouping {grouping})")
    qp, ms, stats = run_build(settings, log=print)
    if code and not qp.name.startswith(code + "_"):
        # every IAL unit has its own paper code (WCH11–WCH16); the profile prefix is only WCH11
        review = qp.with_name(qp.stem + ".review.json")
        renamed = []
        for path in (qp, ms):
            tail = path.name[len("WCH11"):] if path.name.startswith("WCH11_") else "_" + path.name
            new = path.with_name(code + tail)
            path.rename(new)
            renamed.append(new)
        qp, ms = renamed
        if review.exists():
            data = json.loads(review.read_text(encoding="utf-8"))
            data["qp"], data["ms"] = qp.name, ms.name
            review.unlink()
            qp.with_name(qp.stem + ".review.json").write_text(json.dumps(data), encoding="utf-8")
    print(f"OK {qp.name} + {ms.name}  questions={stats['questions']}  topics={stats['topics']}")
    return {"unit": suffix, "qp": qp.name, "ms": ms.name, "questions": stats["questions"],
            "topics": stats["topics"], "pages": len(stats["pages"])}


def al_jobs():
    names = {1: "Structure, Bonding & Introduction to Organic Chemistry",
             2: "Energetics, Group Chemistry, Halogenoalkanes & Alcohols",
             3: "Practical Skills in Chemistry I",
             4: "Rates, Equilibria & Further Organic Chemistry",
             5: "Transition Metals & Organic Nitrogen Chemistry",
             6: "Practical Skills in Chemistry II"}
    for unit in range(1, 7):
        yield (f"u{unit}", f"Edexcel IAL Chemistry — Unit {unit} (WCH1{unit}) {names[unit]}",
               "", [], (2019, 2025), ("j", "s", "w"), "topics", f"u{unit}", f"WCH1{unit}")


def ol_jobs():
    g = grp.get("modular")
    chapters = {"Unit 1": [], "Unit 2": []}
    for unit_name, chapter, _topics in g.chapters:
        key = "Unit 1" if unit_name.startswith("Unit 1") else "Unit 2"
        chapters[key].append(chapter)
    for n, unit in enumerate(("Unit 1", "Unit 2"), start=1):
        code = "4WCH1" if n == 1 else "4WCH2"
        yield ("lin", f"Edexcel IGCSE Chemistry (Modular) — {unit} ({code})", f"_{unit.replace(' ', '_')}",
               chapters[unit], (2019, 2026), ("j", "s", "w"), "modular", f"u{n}")


def main():
    jobs = al_jobs() if SUBJECT == "chem_edexcel" else ol_jobs() if SUBJECT == "chem_edexcel_igcse_modular" else None
    if jobs is None:
        raise SystemExit(f"This tool is for the two modular chemistry subjects, not {SUBJECT!r}")
    out = []
    failures = []
    for job in jobs:
        try:
            out.append(one(*job))
        except Exception as e:                      # keep going: report which units could not build
            print(f"FAILED {job[1]}: {e}")
            failures.append({"unit": job[2], "title": job[1], "error": str(e)})
    report = {"subject": SUBJECT, "output": str(OUTPUT), "built": out, "failed": failures}
    if not failures and SUBJECT == "chem_edexcel_igcse_modular":
        from tools.verify_4xch1_pdfs import check
        errors = []
        for item in out:
            check(OUTPUT / item["qp"], True, errors)
            check(OUTPUT / item["ms"], False, errors)
        if errors:
            print("BUILD FAILED verification:")
            print("\n".join(errors[:40]))
            failures.append({"unit": "verify", "title": "4XCH1 PDF gate", "error": f"{len(errors)} error(s)"})
            report["failed"] = failures
        else:
            print("ALL CHECKS PASSED — safe to upload all 4 PDFs to Drive.")
    (OUTPUT / "modular_classifieds.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("\n" + json.dumps(report, indent=2))
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
