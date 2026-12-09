"""SQLite store. Your manual edits (topic, exclude, keep-duplicate, notes) survive re-processing."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
    file TEXT PRIMARY KEY, code TEXT, year INT, session TEXT, component TEXT,
    kind TEXT, category TEXT, status TEXT, n_items INT, warning TEXT, src TEXT
);
CREATE TABLE IF NOT EXISTS questions (
    uid TEXT PRIMARY KEY,
    file TEXT, src TEXT, code TEXT, year INT, session TEXT, variant INT, component TEXT,
    category TEXT, qnum INT, segs TEXT, text TEXT, ahash TEXT,
    ms_file TEXT, ms_src TEXT, ms_segs TEXT, ms_answer TEXT,
    topic_auto TEXT, confidence REAL, topic TEXT, topic_manual INT DEFAULT 0,
    excluded INT DEFAULT 0, dup_of TEXT, dup_keep INT DEFAULT 0, also_in TEXT, notes TEXT,
    also_topics TEXT, also_manual INT DEFAULT 0, removed TEXT, removed_keep INT DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_q_topic ON questions(topic);
CREATE INDEX IF NOT EXISTS ix_q_cat ON questions(category);
CREATE TABLE IF NOT EXISTS thresholds (
    syllabus TEXT, year INT, session TEXT, component TEXT,
    category TEXT, max_mark INT,
    grade_a INT, grade_b INT, grade_c INT, grade_d INT, grade_e INT, grade_f INT, grade_g INT,
    a_pct REAL, c_pct REAL, option_astar_pct REAL,
    source_file TEXT, fetched_at TEXT,
    PRIMARY KEY (syllabus, year, session, component)
);
"""


@contextmanager
def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    try:
        c.executescript(SCHEMA)
        cols = {r[1] for r in c.execute("PRAGMA table_info(questions)")}
        for col, typ in (("also_topics", "TEXT"), ("also_manual", "INT DEFAULT 0"),
                         ("removed", "TEXT"), ("removed_keep", "INT DEFAULT 0")):
            if col not in cols:                       # upgrade a database made by an older version
                c.execute(f"ALTER TABLE questions ADD COLUMN {col} {typ}")
        yield c
        c.commit()
    finally:
        c.close()


def upsert_paper(c, meta, status, n_items, warning, src):
    c.execute("""INSERT INTO papers(file,code,year,session,component,kind,category,status,n_items,warning,src)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?)
                 ON CONFLICT(file) DO UPDATE SET status=excluded.status, n_items=excluded.n_items,
                 warning=excluded.warning, src=excluded.src""",
              (meta["file"], meta["code"], meta["year"], meta["session"], meta["component"],
               meta["kind"], meta["category"], status, n_items, warning, src))


def upsert_question(c, q: dict):
    """Insert/refresh extraction fields; never touch the user's manual fields."""
    c.execute("""INSERT INTO questions(uid,file,src,code,year,session,variant,component,category,qnum,
                 segs,text,ahash,ms_file,ms_src,ms_segs,ms_answer)
                 VALUES(:uid,:file,:src,:code,:year,:session,:variant,:component,:category,:qnum,
                 :segs,:text,:ahash,:ms_file,:ms_src,:ms_segs,:ms_answer)
                 ON CONFLICT(uid) DO UPDATE SET src=excluded.src, segs=excluded.segs, text=excluded.text,
                 ahash=excluded.ahash, ms_file=excluded.ms_file, ms_src=excluded.ms_src,
                 ms_segs=excluded.ms_segs, ms_answer=excluded.ms_answer""",
              {**q, "segs": json.dumps(q["segs"]), "ms_segs": json.dumps(q.get("ms_segs") or [])})


def all_questions(c, category=None):
    sql = "SELECT * FROM questions"
    args = ()
    if category:
        sql += " WHERE category=?"
        args = (category,)
    rows = [dict(r) for r in c.execute(sql, args)]
    for r in rows:
        r["segs"] = json.loads(r["segs"] or "[]")
        r["ms_segs"] = json.loads(r["ms_segs"] or "[]")
        r["also_topics"] = json.loads(r.get("also_topics") or "[]")
        r["removed"] = json.loads(r.get("removed") or "{}")
    return rows


def set_fields(c, uid, **fields):
    keys = ", ".join(f"{k}=?" for k in fields)
    c.execute(f"UPDATE questions SET {keys} WHERE uid=?", (*fields.values(), uid))


def rename_topic(c, old, new):
    c.execute("UPDATE questions SET topic=? WHERE topic=?", (new, old))
    c.execute("UPDATE questions SET topic_auto=? WHERE topic_auto=?", (new, old))
    for uid, also in c.execute("SELECT uid, also_topics FROM questions WHERE also_topics LIKE ?",
                               (f'%{json.dumps(old)[1:-1]}%',)).fetchall():
        lst = json.loads(also or "[]")
        new_lst = []
        for t in lst:
            t = new if t == old else t
            if t not in new_lst:
                new_lst.append(t)
        c.execute("UPDATE questions SET also_topics=? WHERE uid=?", (json.dumps(new_lst), uid))


def set_also(c, uid, topics, manual=True):
    c.execute("UPDATE questions SET also_topics=?, also_manual=? WHERE uid=?",
              (json.dumps(list(topics)), int(manual), uid))


def upsert_threshold(c, row: dict):
    """Store/refresh a single paper component's official grade threshold."""
    c.execute("""INSERT INTO thresholds(syllabus,year,session,component,category,max_mark,
                 grade_a,grade_b,grade_c,grade_d,grade_e,grade_f,grade_g,
                 a_pct,c_pct,option_astar_pct,source_file,fetched_at)
                 VALUES(:syllabus,:year,:session,:component,:category,:max_mark,
                 :grade_a,:grade_b,:grade_c,:grade_d,:grade_e,:grade_f,:grade_g,
                 :a_pct,:c_pct,:option_astar_pct,:source_file,:fetched_at)
                 ON CONFLICT(syllabus,year,session,component) DO UPDATE SET
                 category=excluded.category, max_mark=excluded.max_mark,
                 grade_a=excluded.grade_a, grade_b=excluded.grade_b, grade_c=excluded.grade_c,
                 grade_d=excluded.grade_d, grade_e=excluded.grade_e, grade_f=excluded.grade_f,
                 grade_g=excluded.grade_g, a_pct=excluded.a_pct, c_pct=excluded.c_pct,
                 option_astar_pct=excluded.option_astar_pct, source_file=excluded.source_file,
                 fetched_at=excluded.fetched_at""", row)


def all_thresholds(c, syllabus: str | None = None) -> list[dict]:
    if syllabus:
        return [dict(r) for r in c.execute("SELECT * FROM thresholds WHERE syllabus=? ORDER BY year, session, component",
                                           (syllabus,))]
    return [dict(r) for r in c.execute("SELECT * FROM thresholds ORDER BY year, session, component")]
