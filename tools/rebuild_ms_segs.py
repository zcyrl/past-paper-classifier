"""Re-cut every mark-scheme crop in a subject's database from its source PDF.

    CLASSIFIER_SUBJECT=chem_edexcel_igcse_modular python tools/rebuild_ms_segs.py

The crop rules live in core.extract.extract_ms_theory; this tool only re-runs them for
questions already in the database (it does not reclassify or re-extract questions).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import db  # noqa: E402
from core.extract import extract_ms_theory, local_path  # noqa: E402


def rebuild(categories: tuple[str, ...] | None = None) -> tuple[int, int]:
    changed = total = 0
    where = "ms_src IS NOT NULL AND ms_src!=''"
    params: tuple = ()
    if categories:
        where += " AND category IN (%s)" % ",".join("?" * len(categories))
        params = categories
    with db.conn() as c:
        files = c.execute(
            "SELECT file, ms_src, MAX(qnum) AS n FROM questions "
            f"WHERE {where} GROUP BY file, ms_src", params
        ).fetchall()
        for f in files:
            path = local_path(f["ms_src"])
            clean, mapping = extract_ms_theory(path, int(f["n"] or 12))
            rows = c.execute(
                "SELECT uid, qnum, ms_segs FROM questions WHERE file=?", (f["file"],)
            ).fetchall()
            for r in rows:
                total += 1
                segs = mapping.get(int(r["qnum"]), json.loads(r["ms_segs"] or "[]"))
                blob = json.dumps(segs)
                if blob != (r["ms_segs"] or "[]"):
                    changed += 1
                db.set_fields(c, r["uid"], ms_segs=blob, ms_src=clean)
    return total, changed


if __name__ == "__main__":
    cats = tuple(sys.argv[1:]) or None
    total, changed = rebuild(cats)
    print(f"re-cut {changed} of {total} question crops")
