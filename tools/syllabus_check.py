"""Check a subject's library against its current syllabus.

    CLASSIFIER_SUBJECT=chem_o python tools/syllabus_check.py             what is left out, and why
    CLASSIFIER_SUBJECT=chem_o python tools/syllabus_check.py --gaps      what the rules may still be missing
    CLASSIFIER_SUBJECT=chem_o python tools/syllabus_check.py --refresh   update the flags saved in the library

topics.json says when the current syllabus started ("syllabus_from") and what it dropped ("removed_content"). Papers
from that year on are in the syllabus by definition, which gives two honest checks of the rules:
  - a rule that would also hit those papers is too greedy ("also in current papers" below);
  - a word that is common in older papers, but absent from every current paper and from the syllabus itself, may be
    content nobody listed (--gaps). Most of them are harmless; read a few of the questions before adding a rule.
Only --refresh writes to the database, and only the 'removed' column.

When a new syllabus comes out: replace the PDF in Syllabuses/, set "syllabus_from" if content changed, run --gaps.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import classify as K  # noqa: E402
from core import db  # noqa: E402
from core.config import SUBJECT  # noqa: E402


def words(text: str) -> set[str]:
    return {re.sub(r"(ies|es|s|ing|ed|ions?)$", "", w)
            for w in re.findall(r"[a-z][a-z\-]{3,}", re.sub(r"\s+", " ", K._norm(text)))}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gaps", metavar="SYLLABUS_PDF", nargs="?", const="", help="list words only old papers use")
    ap.add_argument("--refresh", action="store_true", help="save the flags in the library")
    ap.add_argument("--top", type=int, default=200, help="how many words --gaps prints")
    a = ap.parse_args()

    groups, since = K.load_removed(), K.syllabus_from()
    with db.conn() as c:
        if a.refresh:
            print(f"{SUBJECT}: {K.refresh_removed(c)} question(s) changed")
        rows = db.all_questions(c)
    if not since:
        print(f"{SUBJECT}: the same syllabus for every year in the library ({len(rows)} questions); nothing to check.")
        return
    if not groups:
        print(f"{SUBJECT}: no removed-content list, so tests use no paper before {since}.")
    hits, current, seen, out = Counter(), Counter(), Counter(), Counter()
    kept_old, cur_words = [], Counter()
    for r in rows:
        old = int(r["year"]) < since
        rm = K.detect_removed(r["text"], r["category"], groups)        # the rules alone, whatever the year
        (hits if old else current).update(rm.get("names", []))
        if old:
            seen[r["category"]] += 1
            out[r["category"]] += bool(rm)
            if not rm:
                kept_old.append(r)
        else:
            cur_words.update(words(r["text"]))
    print(f"{SUBJECT}: current syllabus from {since}; {len(rows)} questions, {sum(seen.values())} older")
    for cat, n in seen.items():
        print(f"  {cat}: {out[cat]} of {n} older questions left out")
    for name in sorted({*hits, *current}, key=lambda n: -hits[n]):
        print(f"  {hits[name]:4}  {name}" + (f"   (also in current papers: {current[name]})" if current[name] else ""))
    if a.gaps is not None:
        known = set(cur_words)
        if a.gaps:
            known |= words(subprocess.run(["pdftotext", "-layout", a.gaps, "-"], capture_output=True, text=True,
                                          check=True).stdout)
        found = defaultdict(list)
        for r in kept_old:
            for w in words(r["text"]) - known:
                found[w].append(r["uid"])
        print("\nWords only older questions use (number of questions, one of them):")
        for w, uids in sorted(found.items(), key=lambda x: (-len(x[1]), x[0]))[:a.top]:
            if len(uids) > 1:
                print(f"  {len(uids):4}  {w}  {uids[0]}")


if __name__ == "__main__":
    main()
