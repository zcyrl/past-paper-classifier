"""Apply a JSON file of hand-picked topics to one subject's database (one-off repair helper).

    CLASSIFIER_SUBJECT=chem_edexcel python tools/apply_topic_fixes.py fixes.json

fixes.json maps "<paper code> Q<number>" to a topic name, e.g. {"wch11_w20_qp Q2": "Atomic structure"}.
Every topic must exist in the subject's topics.json and every key must match exactly one question;
otherwise it stops before changing anything else. Fixed topics are marked manual, so re-sorting keeps them.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # import core/ from the app folder

import json
from core import db
from core.classify import topic_names
fixes = json.load(open(sys.argv[1]))
valid = set(topic_names())
n = 0
with db.conn() as c:
    for key, topic in fixes.items():
        assert topic in valid, topic
        code, q = key.rsplit(" Q", 1)
        rows = c.execute("SELECT uid FROM questions WHERE code=? AND qnum=?", (code, int(q))).fetchall()
        assert len(rows) == 1, (key, len(rows))
        db.set_fields(c, rows[0][0], topic=topic, topic_manual=1)
        n += 1
print("fixed", n)
