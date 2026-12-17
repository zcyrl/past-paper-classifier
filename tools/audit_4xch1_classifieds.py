"""Audit the 4XCH1 question bank before building the modular classifieds.

    CLASSIFIER_SUBJECT=chem_edexcel_igcse_modular python tools/audit_4xch1_classifieds.py

Fails (exit 1) on a question with no topic, an organic "Also needs" tag with no organic content,
or a missing session display name. It also checks the classification fixes from the 2026-12-12
review: the bonding-majority questions sit in Unit 2 Chapter 5, and the three hallucinated
"Also needs" tags are gone.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import db  # noqa: E402
from core import grouping as grp  # noqa: E402
from core.config import SESSION_NAMES  # noqa: E402

ORGANIC = {"Introduction to organic chemistry", "Crude oil", "Alkanes", "Alkenes", "Alcohols",
           "Carboxylic acids", "Esters", "Synthetic polymers"}
ORGANIC_RX = re.compile(
    r"alkane|alkene|alcohol|ethanol|methanol|propanol|butanol|carboxylic|ester|polymer|"
    r"hydrocarbon|crude oil|cracking|fermentation|yeast|fuel|combust|monomer|poly|"
    r"ethane|ethene|methane|propane|butane|hexane|octane|benzene|isomer|functional group|homologous",
    re.I)

# Questions moved or retagged after the 2026-12-12 audit.
EXPECT = {
    "4ch1_2cr_s25_qp_q05": ("Metallic bonding", "5. Principles of chemistry: Part 2",
                             ["Ionic bonding", "Extraction and uses of metals"]),
    "4ch1_1cr_s20_qp_q09": ("Covalent bonding", "5. Principles of chemistry: Part 2",
                             ["Acids, bases and salt preparations"]),
    "4ch1_2c_s25_qp_q03": ("Ionic bonding", "5. Principles of chemistry: Part 2", ["Atomic structure"]),
    "4ch1_1c_s24_qp_q04": ("Ionic bonding", "5. Principles of chemistry: Part 2",
                            ["Chemical formulae, equations and calculations"]),
    "4ch1_1cr_s24_qp_q09": ("Ionic bonding", "5. Principles of chemistry: Part 2",
                             ["Covalent bonding", "The Periodic Table"]),
    "4ch1_2cr_s20_qp_q01": ("Elements, compounds and mixtures",
                             "1. Principles of chemistry: Part 1", []),
    # 2026-12-12 OL verification: mark-weighted primary topic (6 of 10 marks are the acid-alkali practical).
    "4ch1_1cr_s22_qp_q10": ("Acids, alkalis and titrations",
                             "2. Inorganic chemistry: Part 1",
                             ["Ionic bonding", "Covalent bonding", "Elements, compounds and mixtures"]),
    # 2026-12-12 OL verification: cross-unit corrections (docs/fixes/2026-12-12-ol-verification-fixes.json)
    "4ch1_1c_j20_qp_q10": ("Chemical formulae, equations and calculations", "1. Principles of chemistry: Part 1",
                            ["Reversible reactions and equilibria", "Acids, bases and salt preparations"]),
    "4ch1_1c_s22_qp_q10": ("Chemical formulae, equations and calculations", "1. Principles of chemistry: Part 1",
                            ["Covalent bonding", "Chemical tests"]),
    "4ch1_1c_w21_qp_q08": ("Acids, bases and salt preparations", "2. Inorganic chemistry: Part 1", ["Chemical tests"]),
    "4ch1_1c_w21_qp_q10": ("Elements, compounds and mixtures", "1. Principles of chemistry: Part 1",
                            ["States of matter", "Chemical formulae, equations and calculations", "Chemical tests", "Energetics"]),
    "4ch1_2cr_s24_qp_q03": ("Metallic bonding", "5. Principles of chemistry: Part 2",
                             ["Chemical formulae, equations and calculations", "Acids, bases and salt preparations"]),
}
CLEAN = {
    "4ch1_2c_w21_qp_q03": "Crude oil",
    "4ch1_1c_j22_qp_q03": "Reversible reactions and equilibria",
    "4ch1_1c_s25_qp_q04": "Alcohols",
    "4ch1_2c_s19_qp_q07": "Crude oil",
    "4ch1_2c_s21_qp_q07": "Alcohols",
    "4ch1_2cr_s25_qp_q06": "Alcohols",
    "4ch1_1c_w21_qp_q07": "Crude oil",
}


def audit() -> list[str]:
    problems: list[str] = []
    g = grp.get("modular")
    cof = g.chapter_of
    with db.conn() as c:
        rows = c.execute("SELECT uid,topic,also_topics,session,text FROM questions WHERE category='lin'").fetchall()
    by_uid = {r["uid"]: r for r in rows}
    if len(rows) != 393:
        problems.append(f"expected 393 borrowed questions, found {len(rows)}")

    for r in rows:
        if r["topic"] == "Unclassified":
            problems.append(f"{r['uid']}: unclassified")
        if str(r["session"]) not in SESSION_NAMES:
            problems.append(f"{r['uid']}: no display name for session {r['session']!r}")
        also = json.loads(r["also_topics"] or "[]")
        if any(a in ORGANIC for a in also) and not ORGANIC_RX.search(r["text"]):
            problems.append(f"{r['uid']}: organic 'Also needs' without organic content: {also}")

    for uid, (topic, chapter, also) in EXPECT.items():
        r = by_uid.get(uid)
        if not r:
            problems.append(f"{uid}: missing from the bank")
            continue
        if r["topic"] != topic:
            problems.append(f"{uid}: topic {r['topic']!r}, expected {topic!r}")
        if cof.get(r["topic"]) != chapter:
            problems.append(f"{uid}: chapter {cof.get(r['topic'])!r}, expected {chapter!r}")
        got_also = json.loads(r["also_topics"] or "[]")
        if got_also != also:
            problems.append(f"{uid}: also {got_also}, expected {also}")

    for uid, tag in CLEAN.items():
        r = by_uid.get(uid)
        if r and tag in json.loads(r["also_topics"] or "[]"):
            problems.append(f"{uid}: stale 'Also needs' tag {tag!r}")
    return problems


if __name__ == "__main__":
    found = audit()
    if found:
        print("\n".join("FAIL " + p for p in found))
        raise SystemExit(1)
    print("OK 393 questions; 0 unclassified; sessions, organic tags and 4XCH1 moves verified")
