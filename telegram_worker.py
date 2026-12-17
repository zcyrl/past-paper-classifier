"""Per-subject worker for the Telegram bot (spawned by telegram_bot.py, one task per process).

Same isolation rule as studio_worker.py: core/config.py reads CLASSIFIER_SUBJECT at import time, so every
subject needs its own process. The bot sets that env var, feeds this worker one JSON payload on stdin,
progress comes back as @@PROG@@ lines on stderr, and the final result as one JSON file (argv[2]).

Actions: info, build_check, build, test_plan, test_build, thresholds, papers_estimate, get_papers,
prepare, history, delete, split.
"""
from __future__ import annotations

import json
import logging
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

logging.getLogger("streamlit").setLevel(logging.ERROR)

_LAST_FRAC = [0.0]


def _emit(frac=None, label=""):
    if frac is not None:
        _LAST_FRAC[0] = max(0.0, min(1.0, float(frac)))
    sys.stderr.write(f"@@PROG@@ {_LAST_FRAC[0]:.3f} {label}\n")
    sys.stderr.flush()


def _log(message):
    _emit(None, str(message))


def _progress(frac, label=""):
    _emit(frac, str(label))


# ------------------------------------------------------------------------------------------- info
def act_info(_payload):
    import studio_worker as sw
    from core import difficulty as D
    from core import exam_pdf, exam_rules as R, grouping as grp
    from core.classify import load_topics
    from core.config import (CATEGORIES, CATEGORY_LABELS, CIE_CATEGORIES, DEFAULT_CATEGORIES, INFO,
                             PROFILE, SESSION_CODES, SESSION_NAMES, SESSION_ORDER, SUBJECT)

    tdata = load_topics()
    by_unit = bool(PROFILE.get("booklet_by_unit") or tdata.get("twins"))
    papers_list = R.papers()
    ov = sw._overview()
    counts = ov.get("counts", {})
    # Typical number of questions in one full paper per category (used by Telegram's Full paper button
    # when a structured paper is counted in questions instead of marks).
    from core import db
    with db.conn() as c:
        qcount = {r[0]: int(round(r[1])) for r in c.execute(
            "SELECT category, AVG(cnt) FROM (SELECT category, file, COUNT(*) cnt FROM questions "
            "WHERE excluded=0 GROUP BY category, file) GROUP BY category")}
    # Test step 1 picks chapters (the subject's default grouping - e.g. the teacher's chapter list);
    # the test then narrows to each chapter's topics and derives the units from them.
    tg = grp.get(grp.default_key(tdata), tdata)
    unit_no = {tp["name"]: u["no"] for u in R.units() for tp in u["topics"]}
    test_chapters = [
        {"name": ch, "unit": u_name, "topics": list(ts),
         "units": sorted({unit_no[tp] for tp in ts if tp in unit_no})}
        for u_name, ch, ts in tg.chapters
    ]
    return {
        "subject": SUBJECT,
        "info": INFO,
        "profile_title": PROFILE.get("booklet_title", INFO.get("name", "")),
        "years_range": list(PROFILE["years_range"]),
        "years_default": list(PROFILE["years_default"]),
        "categories": list(CATEGORIES),
        "category_labels": CATEGORY_LABELS,
        "default_categories": list(DEFAULT_CATEGORIES),
        "cie_categories": CIE_CATEGORIES,
        "sessions": list(SESSION_NAMES),
        "session_names": SESSION_NAMES,
        "session_codes": SESSION_CODES,
        "session_order": SESSION_ORDER,
        "build_by_unit": by_unit,
        "build_groupings": [{"key": k, "name": n} for k, n, _kind in grp.schemes(tdata)],
        "build_units": [u["name"] for u in tdata.get("units", [])],
        "build_unit_topics": [{"name": u["name"],
                               "topics": [t["name"] if isinstance(t, dict) else t for t in u.get("topics", [])]}
                              for u in tdata.get("units", [])],
        "covers": {c: sw._cover_info(c) for c in CATEGORIES},
        "counts": counts,
        "test_chapters": test_chapters,
        "test_units": [
            {"no": u["no"], "name": u["name"], "label": R.unit_label(u), "topics": u["topics"],
             "papers": [p.key for p in R.unit_papers(u, papers_list)]}
            for u in R.units()
        ],
        "test_papers": [
            {"key": p.key, "name": p.name, "title": p.title, "label": p.label, "category": p.category,
             "tier": p.tier, "mcq": p.mcq, "marks": p.marks, "minutes": p.minutes,
             "question_count": qcount.get(p.category) or (int(p.marks) if p.mcq else None)}
            for p in papers_list
        ],
        "difficulty_levels": [{"key": k, "label": D.DIFFICULTY_LABELS[k]} for k in D.DIFFICULTY_LEVELS],
        "strictness_modes": [{"key": k, "label": R.STRICTNESS_LABELS[k]} for k in R.STRICTNESS_MODES],
        "library_years": ov.get("counts", {}).get("years"),
        "folders": ov.get("folders", {}),
        "profile": {k: PROFILE.get(k) for k in ("app_title", "subject_title", "booklet_title", "file_prefix")},
    }


# ------------------------------------------------------------------------------------------- build
def act_build_check(payload):
    import studio_worker as sw

    res = sw._build_check_info(payload.get("settings") or {}, persist=False)
    res.pop("want_files", None)
    return res


def act_build(payload):
    import studio_worker as sw
    from core import preview

    info = sw._build_check_info(payload.get("settings") or {}, persist=True)
    settings = info["normalized_settings"]
    missing = int(info.get("missing_todo") or 0)
    if missing:
        _log(f"{missing} paper file(s) are missing - downloading them first, then building.")
        qp, ms, stats = preview.fetch_and_build(info["want_files"], settings, log=_log, progress=_progress)
        fetched = True
    else:
        if info.get("why_not"):
            raise ValueError(info["why_not"])
        qp, ms, stats = preview.run_build(settings, log=_log, progress=_progress)
        fetched = False
    clean = {k: stats.get(k) for k in ("questions", "topics", "ms_missing", "qr")}
    clean["qr_folder"] = str(stats["qr_folder"]) if stats.get("qr_folder") else None
    clean["qr_zip"] = str(stats["qr_zip"]) if stats.get("qr_zip") else None
    return {"qp": str(qp), "ms": str(ms), "stats": clean, "fetched_missing": fetched,
            "settings": settings}


# ------------------------------------------------------------------------------------------- tests
def act_test_plan(payload):
    import studio_worker as sw  # noqa: F401  (imported so config/subject is fully initialised the same way)
    from core import exam_pdf, exam_rules as R, thresholds as T
    from core.config import INFO, PROFILE, SESSION_CODES

    body = payload.get("body") or {}
    units_sel = list(body.get("units") or [])
    paper_keys = list(body.get("papers") or [])
    years = body.get("years") or list(PROFILE["years_default"])
    years = (int(years[0]), int(years[1]))
    sessions = list(body.get("sessions") or [])
    raw_lengths = body.get("lengths") or {}
    lengths = {k: (str(v[0]), int(v[1])) for k, v in raw_lengths.items()}
    topics_sel = list(body.get("topics") or []) or None

    plan = R.validate(
        units_sel, paper_keys, years, sessions, lengths, topics_sel, require_ms=True,
        strictness=body.get("strictness") or "strict",
        min_conf=float(body.get("min_conf", 0.22)),
        difficulty=body.get("difficulty") or "any",
        use_thresholds=bool(body.get("use_thresholds", True)),
        threshold_boost=float(body.get("threshold_boost", 1.0)),
        min_part_marks=int(body.get("min_part_marks", 0)),
        min_question_marks=int(body.get("min_question_marks", 0)),
        max_question_marks=int(body.get("max_question_marks", 0)),
    )
    chosen = plan.papers
    suggested = R.suggested_minutes(chosen, lengths, plan)

    picked_out = {}
    sm = {"questions": 0, "marks": 0, "per_paper": {}, "avg_difficulty": 0,
          "avg_difficulty_band": "—", "avg_purity": 1.0}
    if plan.ok:
        avoid = exam_pdf.used_uids() if body.get("avoid_used", True) else ()
        picked = R.pick(plan, lengths, seed=int(body.get("seed", 1)),
                        order=body.get("order") or "random", avoid=avoid,
                        mix=bool(body.get("mix", False)),
                        difficulty=body.get("difficulty") or "any",
                        min_part_marks=int(body.get("min_part_marks", 0)),
                        min_question_marks=int(body.get("min_question_marks", 0)),
                        max_question_marks=int(body.get("max_question_marks", 0)))
        sm = R.summary(picked)
        for p in chosen:
            qs_p = picked.get(p.key, [])
            rows = [{
                "num": i, "uid": q["uid"], "unit": q["unit"], "topic": q["topic"],
                "source": f"{SESSION_CODES.get(q['session'], q['session'])} {q['year']} · {q.get('component') or ''} · Q{q['qnum']}"
                          + (f"({q['part_label']})" if q.get("part_label") else ""),
                "marks": q["marks"], "difficulty_band": q.get("difficulty_band", "Medium"),
            } for i, q in enumerate(qs_p, 1)]
            picked_out[p.key] = {"label": p.label, "questions": len(qs_p),
                                 "marks": sum(q["marks"] for q in qs_p), "rows": rows}

    return {
        "ok": plan.ok,
        "issues": [{"level": i.level, "title": i.title, "detail": i.detail} for i in plan.issues],
        "suggested_minutes": suggested,
        "duration_text": exam_pdf.duration(int(body.get("minutes") or suggested)),
        "default_title": f"{INFO['code']} {INFO['name']} — {R.paper_names(chosen)} test" if chosen else "",
        "summary": sm,
        "picked": picked_out,
        "threshold_stats": plan.threshold_stats,
        "rejected_count": {k: len(v) for k, v in plan.rejected.items()},
    }


def act_test_build(payload):
    from core import exam_pdf

    qp, ms, stats = exam_pdf.run_test(payload.get("settings") or {}, log=_log, progress=_progress)
    return {"qp": str(qp), "ms": str(ms) if ms else None, "stats": stats}


def act_thresholds(payload):
    from core import thresholds as T

    years = payload.get("years") or None
    sessions = payload.get("sessions") or None
    res = T.ensure_library_thresholds(
        years=range(int(years[0]), int(years[1]) + 1) if years else None,
        sessions=sessions, log=_log, progress=_progress)
    return {k: (len(v) if isinstance(v, list) else v) for k, v in res.items()}


# ------------------------------------------------------------------------------------------- papers
def act_papers_estimate(payload):
    from core.papers import estimate_download, wanted_files

    years = payload.get("years") or []
    files = wanted_files(range(int(years[0]), int(years[1]) + 1),
                         list(payload.get("sessions") or []),
                         list(payload.get("categories") or []))
    todo, kb = estimate_download(files)
    return {"files": len(files), "todo": todo, "kb": round(kb, 1), "want_files": files}


def act_get_papers(payload):
    from core.pipeline import download_and_prepare
    from core.papers import estimate_download, wanted_files

    years = payload.get("years") or []
    files = wanted_files(range(int(years[0]), int(years[1]) + 1),
                         list(payload.get("sessions") or []),
                         list(payload.get("categories") or []))
    todo, _kb = estimate_download(files)
    res = download_and_prepare(files, log=_log, progress=_progress)
    prep = res.get("prepared") or {}
    return {"wanted": len(files), "todo_before": todo,
            "downloaded": len(res.get("ok") or []), "missing": len(res.get("missing") or []),
            "skipped": len(res.get("skipped") or []), "stopped": bool(res.get("stopped")),
            "prepared_papers": prep.get("papers", 0), "prepared_questions": prep.get("questions", 0),
            "classified": prep.get("classified"), "warnings": (prep.get("warnings") or [])[:8]}


def act_prepare(payload):
    from core.pipeline import prepare

    res = prepare(force=bool(payload.get("force")), log=_log, progress=_progress)
    prep = res.get("prepared") or {}
    return {"prepared_papers": prep.get("papers", 0), "prepared_questions": prep.get("questions", 0),
            "classified": prep.get("classified"), "warnings": (prep.get("warnings") or [])[:8]}


# ------------------------------------------------------------------------------------------- history
def act_history(_payload):
    from core import exam_pdf, preview

    out = []
    for d in preview.history():
        out.append({"kind": "booklet", "qp": d["qp"], "ms": d.get("ms"),
                    "qp_path": str(d["qp_path"]), "ms_path": str(d["ms_path"]) if d.get("ms_path") else None,
                    "made": d.get("made"), "size": d.get("size"),
                    "questions": d.get("questions"), "topics": d.get("topics"),
                    "title": (d.get("settings") or {}).get("title") or d["qp"]})
    for d in exam_pdf.tests():
        s = d.get("settings") or {}
        out.append({"kind": "test", "qp": d["qp"], "ms": d.get("ms"),
                    "qp_path": str(d["qp_path"]), "ms_path": str(d["ms_path"]) if d.get("ms_path") else None,
                    "made": d.get("made"), "size": (d["qp_path"].stat().st_size if d["qp_path"].exists() else 0),
                    "questions": d.get("questions"), "marks": d.get("marks"),
                    "title": s.get("title") or d["qp"],
                    "difficulty": s.get("difficulty"), "years": s.get("years")})
    return sorted(out, key=lambda x: x.get("made") or 0, reverse=True)[:40]


def act_delete(payload):
    from core import exam_pdf, preview

    kind, qp = payload.get("kind"), payload.get("qp") or ""
    if kind == "booklet":
        hit = next((d for d in preview.history() if d["qp"] == qp), None)
        if not hit:
            raise ValueError("Booklet not found")
        preview.delete_booklet(hit)
    else:
        hit = next((d for d in exam_pdf.tests() if d["qp"] == qp), None)
        if not hit:
            raise ValueError("Test not found")
        exam_pdf.delete_test(hit)
    return {"deleted": qp}


def act_split(payload):
    """Split a big PDF into page-boundary parts of at most max_mb (Telegram bots can send 50 MB max)."""
    import pymupdf

    src = Path(payload["path"])
    max_bytes = int(float(payload.get("max_mb", 45)) * 1024 * 1024)
    parts = []
    with pymupdf.open(src) as doc:
        cur = pymupdf.open()
        cur_bytes = 0
        idx = 0

        def flush():
            nonlocal cur, idx
            if cur.page_count == 0:
                return
            idx += 1
            out = src.with_name(f"{src.stem}_part{idx}{src.suffix}")
            cur.save(str(out), garbage=3, deflate=True)
            parts.append(str(out))
            cur.close()
            cur = pymupdf.open()

        page_sizes = []
        for page in doc:
            tmp = pymupdf.open()
            tmp.insert_pdf(doc, from_page=page.number, to_page=page.number)
            buf = tmp.tobytes(garbage=3, deflate=True)
            page_sizes.append(len(buf))
            tmp.close()
        for page in doc:
            sz = page_sizes[page.number]
            if cur.page_count and cur_bytes + sz > max_bytes:
                flush()
                cur_bytes = 0
            cur.insert_pdf(doc, from_page=page.number, to_page=page.number)
            cur_bytes += sz
        flush()
        cur.close()
    return {"parts": parts}


ACTIONS = {
    "info": act_info,
    "build_check": act_build_check,
    "build": act_build,
    "test_plan": act_test_plan,
    "test_build": act_test_build,
    "thresholds": act_thresholds,
    "papers_estimate": act_papers_estimate,
    "get_papers": act_get_papers,
    "prepare": act_prepare,
    "history": act_history,
    "delete": act_delete,
    "split": act_split,
}


def main() -> int:
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    result_path = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        fn = ACTIONS.get(action)
        if fn is None:
            raise ValueError(f"Unknown action {action!r}. Known: {', '.join(sorted(ACTIONS))}")
        _emit(0.02, f"Starting {action}...")
        result = fn(payload)
        _emit(1.0, "Done")
        out = {"ok": True, "result": result}
    except Exception as e:  # noqa: BLE001 - reported to the bot as a message
        out = {"ok": False, "error": str(e), "trace": traceback.format_exc()}
    if result_path:
        result_path.write_text(json.dumps(out, default=str), encoding="utf-8")
    else:  # pragma: no cover - manual debugging
        print(json.dumps(out, default=str))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
