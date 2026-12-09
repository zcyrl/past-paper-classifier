"""Re-sort every question with the current algorithm and score it against hand labels.

    CLASSIFIER_SUBJECT=chem_edexcel_igcse python tools/eval_topics.py tests/data_4ch1_topic_labels.json

Runs core.classify.classify_all on the subject's database (so use it on a copy / worktree database), then
prints overall and per-paper-type accuracy and the questions that disagree with the labels.
A label may be a list: any of those topics counts as right (questions that test two topics equally).
"""
import json
import os
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("CLASSIFIER_SUBJECT", "chem_edexcel_igcse")
from core import db  # noqa: E402
from core.classify import classify_all  # noqa: E402

labels = json.loads(Path(sys.argv[1]).read_text())
show = "--quiet" not in sys.argv
with db.conn() as c:
    classify_all(c, force=True)
    rows = c.execute("SELECT file, qnum, category, topic FROM questions").fetchall()
tot, ok = Counter(), Counter()
wrong = []
for f, q, cat, topic in rows:
    want = labels.get(f"{f} Q{q}")
    if want is None:
        continue
    good = topic in (want if isinstance(want, list) else [want])
    tot[cat] += 1
    ok[cat] += good
    if not good:
        wrong.append((f, q, topic, want))
n, k = sum(tot.values()), sum(ok.values())
print(f"accuracy {k}/{n} = {k / n:.1%}   " + "   ".join(f"{c}: {ok[c]}/{tot[c]} = {ok[c] / tot[c]:.1%}" for c in sorted(tot)))
if show:
    for f, q, t, w in sorted(wrong):
        print(f"  {f[5:-7]} Q{q}: {t}  ->  {w}")
