"""Apply hand-picked topics and "Also needs" lists to one subject's database.

    CLASSIFIER_SUBJECT=chem_edexcel_igcse_modular python tools/apply_question_fixes.py fixes.json

fixes.json maps a question uid to an object:
    {"4ch1_..._q05": {"topic": "Metallic bonding", "also_topics": ["Ionic bonding"]}}
A missing key leaves that field unchanged. Fixed fields are marked manual, so re-sorting keeps
them. Every topic must exist in the subject's topics.json and every uid must match exactly one
question; otherwise nothing is written.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import db  # noqa: E402
from core.classify import topic_names  # noqa: E402


def apply(path: str) -> int:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    valid = set(topic_names())
    prepared = {}
    with db.conn() as c:
        for uid, fix in payload.items():
            rows = c.execute("SELECT uid FROM questions WHERE uid=?", (uid,)).fetchall()
            assert len(rows) == 1, f"{uid}: found {len(rows)} questions"
            fields = {}
            if "topic" in fix:
                assert fix["topic"] in valid, f"{uid}: unknown topic {fix['topic']!r}"
                fields["topic"] = fix["topic"]
                fields["topic_manual"] = 1
            if "also_topics" in fix:
                unknown = [t for t in fix["also_topics"] if t not in valid]
                assert not unknown, f"{uid}: unknown also-topics {unknown}"
                fields["also_topics"] = json.dumps(fix["also_topics"])
                fields["also_manual"] = 1
            prepared[uid] = fields
        for uid, fields in prepared.items():
            db.set_fields(c, uid, **fields)
    return len(prepared)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    print("fixed", apply(sys.argv[1]))
