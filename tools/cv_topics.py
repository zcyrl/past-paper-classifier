"""Honest topic accuracy: score each exam session with an algorithm that never saw that session's answers.

    CLASSIFIER_SUBJECT=chem_o python tools/cv_topics.py
    CLASSIFIER_SUBJECT=chem_edexcel_igcse python tools/cv_topics.py --labels tests/data_4ch1_topic_labels.json

The hand-checked topics (or a label file) are split into folds by exam session, because variants of one session share
questions. For each fold the algorithm learns from the other folds and is scored on the hidden one.
tools/eval_topics.py scores questions the algorithm may have learned from, so its number is too high for a subject
with many hand-checked topics. The database is only read, never changed.

    --folds N      number of folds (default 5)
    --no-learn     keywords and rules only, nothing learned from the labels
    --wrong        list the questions that come out wrong
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("CLASSIFIER_SUBJECT", "chem_edexcel_igcse")
from core import classify as K  # noqa: E402
from core.config import DB_PATH  # noqa: E402


def load(label_file: str | None):
    """(rows, {uid: [accepted topics]}); label-file entries win over hand-checked topics."""
    c = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    rows = [dict(r) for r in c.execute("SELECT * FROM questions ORDER BY file, qnum")]
    c.close()
    names = json.loads(Path(label_file).read_text(encoding="utf-8")) if label_file else {}
    valid, want = set(K.topic_names()), {}
    for r in rows:
        w = names.get(f"{r['file']} Q{r['qnum']}")
        if w is None and not label_file and r["topic_manual"]:
            w = r["topic"]
        w = [t for t in (w if isinstance(w, list) else [w]) if t in valid]
        if w:
            want[r["uid"]] = w
    return rows, want


def session_of(r) -> tuple:
    return (r["year"], r["session"])


def folds_of(rows, want, n: int) -> list[set]:
    """Sessions spread over n folds, biggest first, so the folds hold about the same number of labels."""
    size = Counter(session_of(r) for r in rows if r["uid"] in want)
    folds, load_ = [set() for _ in range(n)], [0] * n
    for s, k in sorted(size.items(), key=lambda kv: (-kv[1], str(kv[0]))):
        i = load_.index(min(load_))
        folds[i].add(s)
        load_[i] += k
    return [f for f in folds if f]


def run_fold(job) -> dict:
    """{uid: (topic, confidence)} for the labelled papers of the hidden sessions."""
    rows, want, hidden, learn = job
    examples = [(r["text"], want[r["uid"]][0]) for r in rows
                if learn and r["uid"] in want and session_of(r) not in hidden]
    clf = K.Classifier(examples=examples)
    groups, since, twins = K.load_removed(), K.syllabus_from(), K.twin_groups()
    papers = defaultdict(list)
    for r in rows:
        if session_of(r) in hidden:
            gone = K.detect_removed(r["text"], r["category"], groups, clf, r["year"], since)
            text = K.kept_text(r["text"], gone)
            papers[r["file"]].append({**r, "text": text, "topic_manual": 0, "topic": None})
    out = {}
    for qs in papers.values():
        if not any(q["uid"] in want for q in qs):
            continue
        dec = clf.decode_paper(qs)
        for q in qs:
            if q["uid"] in want:
                d = dec[q["uid"]]
                out[q["uid"]] = (K.apply_twin(d["topic"], K.paper_of(q), clf, q["text"], twins), d["conf"])
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--labels")
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--no-learn", action="store_true")
    ap.add_argument("--wrong", action="store_true")
    a = ap.parse_args()
    rows, want = load(a.labels)
    if len(want) < 20:
        sys.exit(f"Only {len(want)} hand-checked questions: too few to score.")
    jobs = [(rows, want, f, not a.no_learn) for f in folds_of(rows, want, a.folds)]
    got = {}
    with ProcessPoolExecutor(min(len(jobs), max(1, (os.cpu_count() or 2) - 1))) as ex:
        for part in ex.map(run_fold, jobs):
            got.update(part)
    by = {r["uid"]: r for r in rows}
    tot, ok, conf_n, conf_ok = Counter(), Counter(), Counter(), Counter()
    for u, (t, conf) in got.items():
        good, cat = t in want[u], by[u]["category"]
        tot[cat] += 1
        ok[cat] += good
        band = "sure" if conf >= 0.6 else "fair" if conf >= 0.3 else "unsure"
        conf_n[band] += 1
        conf_ok[band] += good
    n, k = sum(tot.values()), sum(ok.values())
    print(f"unseen-session accuracy {k}/{n} = {k / n:.1%}")
    print("  by paper type: " + "   ".join(f"{c}: {ok[c]}/{tot[c]} = {ok[c] / tot[c]:.1%}" for c in sorted(tot)))
    print("  by confidence: " + "   ".join(
        f"{b}: {conf_ok[b]}/{conf_n[b]} = {conf_ok[b] / conf_n[b]:.1%}" for b in ("sure", "fair", "unsure") if conf_n[b]))
    if a.wrong:
        for u, (t, conf) in sorted(got.items()):
            if t not in want[u]:
                print(f"  {by[u]['file']} Q{by[u]['qnum']} ({conf:.2f}): {t}  ->  {' / '.join(want[u])}")


if __name__ == "__main__":
    main()
