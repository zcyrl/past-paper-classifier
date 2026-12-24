"""Per-subject isolated API worker for the Past Paper Classifier Studio UI.

Spawned on demand by studio.py with CLASSIFIER_SUBJECT=<key>. Keeping one lightweight
worker per subject preserves 100% of core/'s process-scoped configuration (core/config.py)
and SQLite isolation without modifying any core business logic.
"""
from __future__ import annotations

import functools
import io
import json
import logging
import os
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

# Keep Streamlit's non-runtime caching notice quiet when importing core.preview
logging.getLogger("streamlit").setLevel(logging.ERROR)

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import pymupdf
from PIL import Image

from core import booklet, db, sizing
from core import difficulty as D
from core import exam_pdf, exam_rules as R
from core import grouping as grp
from core import preview, qr, thresholds as T
from core.classify import (
    UNCLASSIFIED,
    Classifier,
    classify_all,
    find_duplicates,
    included_topics,
    is_included,
    load_topics,
    save_topics,
    set_included,
    suspicion,
    topic_list,
    topic_names,
    topic_years,
    topics_for,
    twin_groups,
)
from core.cmyk import is_cmyk_jpeg, print_dpi_on_a4
from core.config import (
    CATEGORIES,
    CATEGORY_LABELS,
    CIE_CATEGORIES,
    DATA,
    DEFAULT_CATEGORIES,
    INFO,
    OUTPUT,
    PAPERS,
    PROFILE,
    SESSION_CODES,
    SESSION_NAMES,
    SESSION_ORDER,
    SOURCES_FILE,
    SUBJECT,
    SYLLABUS,
    SYLLABUS_PDF,
    is_mcq,
)
from core.extract import CLEAN, local_path
from core.papers import (
    estimate_download,
    load_sources,
    local_papers,
    ms_name_for,
    wanted_files,
)
from core.pipeline import download_and_prepare, pending, prepare

YR_MIN, YR_MAX = PROFILE["years_range"]
SESS = list(SESSION_NAMES)


# ------------------------------------------------------------------ background jobs (thread-safe, no Streamlit dep)
@dataclass
class Job:
    name: str
    label: str
    progress: float = 0.0
    text: str = ""
    lines: list = field(default_factory=list)
    result: object = None
    error: str = ""
    done: bool = False
    started: float = field(default_factory=time.time)
    finished: float = 0.0
    stoppable: bool = False
    cancelled: bool = False

    def log(self, message):
        self.lines.append(str(message))
        del self.lines[:-200]

    def set_progress(self, fraction, text=""):
        self.progress = max(0.0, min(1.0, float(fraction)))
        self.text = str(text)

    @property
    def running(self) -> bool:
        return not self.done


_JOBS: dict[str, Job] = {}
_JOBS_LOCK = threading.Lock()
ACTIVITY_LOG = DATA / "studio_activity.jsonl"
_ACT_LOCK = threading.Lock()


def _summarize_job_result(name: str, serialized: dict) -> str:
    if serialized.get("error"):
        return serialized["error"]
    r = serialized.get("result") or {}
    kind = r.get("kind")
    if kind == "papers":
        bits = []
        if r.get("ok") or r.get("skipped"):
            bits.append(f"{r.get('ok', 0)} downloaded, {r.get('skipped', 0)} skipped")
        rep = r.get("prepared")
        if rep:
            bits.append(f"prepared {rep.get('papers', 0)} paper(s), {rep.get('questions', 0)} questions")
        return " · ".join(bits) or "Completed"
    if kind == "build":
        return f"{r.get('questions', 0)} questions in {r.get('topics', 0)} topics ({r.get('qp', '')})"
    if kind == "test":
        return f"{r.get('questions', 0)} questions, {r.get('marks', 0)} marks ({r.get('qp', '')})"
    if kind == "thresholds":
        return f"{r.get('parsed', r.get('downloaded', 0))} grade thresholds synced"
    return serialized.get("text") or "Completed"


def record_activity(kind: str, label: str, status: str, summary: str = "",
                    elapsed: int = 0, lines: list[str] | None = None, started: float | None = None):
    entry = {
        "id": f"{int(time.time() * 1000)}_{kind}",
        "kind": kind,
        "label": label,
        "status": status,          # completed | stopped | failed
        "summary": summary,
        "started": started or time.time(),
        "finished": time.time(),
        "elapsed": max(0, int(elapsed)),
        "lines": list(lines or [])[-20:],
    }
    with _ACT_LOCK:
        try:
            ACTIVITY_LOG.parent.mkdir(parents=True, exist_ok=True)
            with open(ACTIVITY_LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass


def load_activity(limit: int = 80) -> list[dict]:
    if not ACTIVITY_LOG.exists():
        return []
    out = []
    try:
        for ln in ACTIVITY_LOG.read_text(encoding="utf-8", errors="replace").splitlines():
            ln = ln.strip()
            if ln:
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    pass
    except OSError:
        return []
    out.reverse()
    return out[:limit]


def start_job(name: str, label: str, fn, stoppable: bool = False, **kwargs) -> Job:
    with _JOBS_LOCK:
        old = _JOBS.get(name)
        if old and old.running:
            return old
        job = Job(name, label, stoppable=stoppable)
        _JOBS[name] = job
    if stoppable:
        kwargs["stop"] = lambda: job.cancelled

    def run():
        try:
            job.result = fn(log=job.log, progress=job.set_progress, **kwargs)
            job.progress = 1.0
        except Exception as e:
            job.error = str(e)
            job.log(traceback.format_exc(limit=4))
        finally:
            job.done = True
            job.finished = time.time()
            if name == "papers":
                render_crop.cache_clear()
            elif name == "build":
                render_booklet_page.cache_clear()
            sj = serialize_job(job)
            status = "failed" if job.error else ("stopped" if job.cancelled else "completed")
            record_activity(
                name, job.label, status,
                summary=_summarize_job_result(name, sj),
                elapsed=sj["elapsed"], lines=job.lines[-20:], started=job.started,
            )

    threading.Thread(target=run, name=f"worker-{SUBJECT}-{name}", daemon=True).start()
    return job


def serialize_job(j: Job) -> dict:
    elapsed = int((j.finished if j.done else time.time()) - j.started)
    res_out = None
    if j.done and not j.error and j.result is not None:
        if j.name == "papers" and isinstance(j.result, dict):
            rep = j.result.get("prepared")
            res_out = {
                "kind": "papers",
                "ok": len(j.result.get("ok") or []),
                "skipped": len(j.result.get("skipped") or []),
                "missing": list(j.result.get("missing") or []),
                "stopped": bool(j.result.get("stopped")),
                "prepared": {
                    "papers": rep.get("papers", 0),
                    "questions": rep.get("questions", 0),
                    "warnings": list(rep.get("warnings") or []),
                    "stopped": bool(rep.get("stopped")),
                } if isinstance(rep, dict) else None,
            }
        elif j.name == "build" and isinstance(j.result, tuple) and len(j.result) == 3:
            qp, ms, stats = j.result
            res_out = {
                "kind": "build",
                "qp": Path(qp).name,
                "ms": Path(ms).name,
                "questions": stats.get("questions", 0),
                "topics": stats.get("topics", 0),
                "ms_missing": stats.get("ms_missing", 0),
                "qr": stats.get("qr", 0),
                "qr_zip": Path(stats["qr_zip"]).name if stats.get("qr_zip") else None,
                "qr_folder": str(stats["qr_folder"]) if stats.get("qr_folder") else None,
                "output_dir": str(OUTPUT),
            }
        elif j.name == "test" and isinstance(j.result, tuple) and len(j.result) == 3:
            qp, ms, stats = j.result
            res_out = {
                "kind": "test",
                "qp": Path(qp).name,
                "ms": Path(ms).name,
                "questions": stats.get("questions", 0),
                "marks": stats.get("marks", 0),
                "ms_missing": stats.get("ms_missing", 0),
                "output_dir": str(Path(qp).parent),
            }
        elif j.name == "thresholds" and isinstance(j.result, dict):
            res_out = {"kind": "thresholds", **{k: v for k, v in j.result.items() if isinstance(v, (int, float, str, bool))}}
    return {
        "name": j.name,
        "label": j.label,
        "progress": round(j.progress, 4),
        "text": j.text,
        "lines": j.lines[-25:],
        "running": j.running,
        "done": j.done,
        "error": j.error,
        "stoppable": j.stoppable,
        "cancelled": j.cancelled,
        "elapsed": max(0, elapsed),
        "started": j.started,
        "result": res_out,
    }


# ------------------------------------------------------------------ cached PNG rendering
@functools.lru_cache(maxsize=600)
def render_crop(src: str, pno: int, x0: float, y0: float, x1: float, y1: float, zoom: float = 1.6) -> bytes:
    with pymupdf.open(local_path(src)) as d:
        pix = d[int(pno)].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=pymupdf.Rect(x0, y0, x1, y1))
        return pix.tobytes("png")


@functools.lru_cache(maxsize=96)
def render_booklet_page(path_str: str, pno: int, mtime: float, zoom: float = 1.5) -> bytes:
    with pymupdf.open(path_str) as d:
        return d[int(pno)].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png")


def _cover_info(cat: str) -> dict:
    cov = preview.cover_bytes(cat)
    if not cov:
        return {"exists": False}
    f = preview.cover_file(cat)
    own = f == preview.COVERS / f"{cat}.jpg"
    return {
        "exists": True,
        "own": own,
        "cmyk": is_cmyk_jpeg(cov),
        "dpi": print_dpi_on_a4(cov),
        "mtime": f.stat().st_mtime if f and f.exists() else 0,
    }


def _cover_preview_png(cat: str) -> bytes | None:
    """Convert stored CMYK/RGB cover bytes to browser-safe RGB PNG for previewing."""
    cov = preview.cover_bytes(cat)
    if not cov:
        return None
    im = Image.open(io.BytesIO(cov))
    if im.mode != "RGB":
        im = im.convert("RGB")
    im.thumbnail((600, 860))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def _safe_child(folder: Path, filename: str) -> Path | None:
    if not filename or "/" in filename or "\\" in filename or ".." in filename:
        return None
    p = (folder / filename).resolve()
    try:
        p.relative_to(folder.resolve())
    except ValueError:
        return None
    return p if p.is_file() else None


def _build_check_info(settings: dict, persist: bool = False) -> dict:
    tdata = load_topics()
    cat = settings.get("category") or CATEGORIES[0]
    unit_sel = settings.get("unit_sel")
    by_unit = bool(PROFILE.get("booklet_by_unit") or tdata.get("twins"))
    use_topics = included_topics(tdata)

    if by_unit:
        units_order = []
        for u, _, _ in topic_list(tdata):
            if u not in units_order:
                units_order.append(u)
        if not unit_sel or unit_sel not in units_order:
            unit_sel = units_order[0] if units_order else None
        pool = [t_ for u, t_, _ in topic_list(tdata) if u == unit_sel]
        G = grp.get("topics", tdata)
        off = [t for t in pool if t not in use_topics]
        chapters_detail = [{"name": t, "topics": [t]} for t in pool if t in use_topics]
    else:
        gkey = settings.get("grouping") or grp.default_key(tdata)
        G = grp.get(gkey, tdata)
        pool = grp.chapters_for(cat, G, tdata)
        use_topics = pool
        off = grp.chapters_off(cat, G, tdata)
        _ch = {ch: ts for _, ch, ts in G.chapters}
        chapters_detail = [{"name": ch, "topics": _ch.get(ch, [ch])} for ch in pool]

    picked = [t for t in (settings.get("picked_topics") or []) if t in pool and t in use_topics]
    chosen = picked or [t for t in pool if t in use_topics]
    years = settings.get("years") or list(PROFILE["years_default"])
    years = [int(years[0]), int(years[1])]
    sessions = [s for s in (settings.get("sessions") or SESS) if s in SESSION_NAMES]

    own = {t: y for t, y in topic_years(tdata).items() if y}
    own_groups = {}
    for t, y in own.items():
        own_groups.setdefault(tuple(y), []).append(t)
    own_notes = [{"years": list(y), "topics": ts} for y, ts in own_groups.items()]

    with db.conn() as c:
        qs = c.execute("SELECT topic, year, session FROM questions WHERE category=? AND excluded=0", (cat,)).fetchall()
        n_unc = c.execute("SELECT COUNT(*) FROM questions WHERE category=? AND topic=? AND excluded=0",
                          (cat, UNCLASSIFIED)).fetchone()[0]
        n_cat = c.execute("SELECT COUNT(*) FROM questions WHERE category=?", (cat,)).fetchone()[0]
        ex = c.execute("SELECT * FROM questions WHERE category=? AND ms_file IS NOT NULL ORDER BY year DESC, qnum LIMIT 1",
                       (cat,)).fetchone()

    # the questions a build would really print (repeats, missing mark schemes and removed content already left out)
    rows = booklet.select(
        cat, chosen, tuple(years), sessions, bool(settings.get("dups", False)),
        require_ms=bool(settings.get("require_ms", True)), drop_removed=bool(settings.get("drop_removed", True)),
        grouping=G) if chosen and sessions else []
    n_match = len(rows)
    yrs_lib = sorted({q["year"] for q in qs})
    why_not = (
        f"No {CATEGORY_LABELS.get(cat, cat)} questions yet: download them and build below." if not n_cat
        else "Every topic is switched off on the Topics step." if not chosen
        else "Pick at least one session." if not sessions
        else (f"No questions match these years (your {CATEGORY_LABELS.get(cat, cat)} papers are from {yrs_lib[0]}–{yrs_lib[-1]})."
              if yrs_lib else "No questions match.") if not n_match
        else None
    )

    sample_qr = None
    if ex:
        exd = dict(ex)
        exd["ms_segs"] = json.loads(exd["ms_segs"]) if isinstance(exd["ms_segs"], str) else exd["ms_segs"]
        u = qr.online_ms_url(exd)
        if u:
            sample_qr = {"url": u, "label": f"{exd['code']} Q{exd['qnum']} mark scheme"}

    if sessions:
        if SUBJECT == "maths":
            want = wanted_files(range(years[0], years[1] + 1), sessions, CATEGORIES,
                                papers=["1h", "2h"] if cat == "theory" else ["1f", "2f"])
        else:
            want = wanted_files(range(years[0], years[1] + 1), sessions, [cat])
        todo, kb = estimate_download(want)
    else:
        want, todo, kb = [], 0, 0.0

    cov_info = _cover_info(cat)
    cover_style = settings.get("cover_style") or ("My picture" if cov_info["exists"] else "None")
    normalized = {
        "category": cat,
        "topics": list(chosen),
        "years": years,
        "sessions": sessions,
        "dups": bool(settings.get("dups", False)),
        "author": str(settings.get("author", "")),
        "wm": str(settings.get("wm", "")),
        "op": float(settings.get("op", 0.10)),
        "newpage": bool(settings.get("newpage", True)),
        "title": str(settings.get("title") or PROFILE["booklet_title"]),
        "with_cover": cover_style != "None",
        "use_cover_image": cover_style == "My picture" and cov_info["exists"],
        "per_topic": bool(settings.get("per_topic", True)),
        "show_also": bool(settings.get("show_also", True)),
        "dividers": bool(settings.get("dividers", True)),
        "qr_mode": str(settings.get("qr_mode", "online")),
        "qr_url": str(settings.get("qr_url", "")),
        "require_ms": bool(settings.get("require_ms", True)),
        "drop_removed": bool(settings.get("drop_removed", True)),
        "name_suffix": f"_{unit_sel.split(' ')[0]}" if by_unit and unit_sel else "",
        "grouping": G.key,
        "periodic": bool(settings.get("periodic", False)) and bool(booklet.PERIODIC_FILE),
        "sizing": sizing.normalize(settings.get("sizing")),
    }
    size_plan = sizing.plan(normalized, rows=rows) if rows else None
    if size_plan:
        size_plan.pop("uids")
        size_plan.pop("merged_chapters")
    if persist:
        keep = {} if "sizing" in settings else {k: v for k, v in (preview.load_prefs() or {}).items() if k == "sizing"}
        preview.save_prefs({**normalized, **keep, "picked_topics": list(picked)})

    return {
        "n_match": n_match,
        "n_cat": n_cat,
        "n_unclassified": n_unc,
        "n_pending": len(pending()),
        "why_not": why_not,
        "lib_years": [yrs_lib[0], yrs_lib[-1]] if yrs_lib else None,
        "chapters": chapters_detail,
        "size_plan": size_plan,
        "chapters_off": off,
        "own_years_notes": own_notes,
        "missing_todo": todo,
        "missing_kb": round(kb, 1),
        "sample_qr": sample_qr,
        "cover": cov_info,
        "normalized_settings": normalized,
        "want_files": want,
    }


def _overview() -> dict:
    lp = local_papers()
    with db.conn() as c:
        n_q = c.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
        n_p = c.execute("SELECT COUNT(*) FROM papers").fetchone()[0]
        n_checked = c.execute("SELECT COUNT(*) FROM questions WHERE topic_manual=1").fetchone()[0]
        n_unc = c.execute("SELECT COUNT(*) FROM questions WHERE topic=? AND excluded=0", (UNCLASSIFIED,)).fetchone()[0]
        cat_counts = dict(c.execute("SELECT category, COUNT(*) FROM questions GROUP BY category").fetchall())
        n_warn = c.execute("SELECT COUNT(*) FROM papers WHERE COALESCE(warning,'') != ''").fetchone()[0]
    odd = []
    if SUBJECT == "maths":
        from core.maths_papers import unrecognised_maths
        odd = unrecognised_maths(PAPERS)
    elif SUBJECT == "chem_edexcel":
        from core.edexcel_chem_papers import unrecognised_edexcel_chem
        odd = unrecognised_edexcel_chem(PAPERS)
    elif SUBJECT == "chem_edexcel_linear":
        from core.edexcel_chem_linear_papers import unrecognised_edexcel_chem_linear
        odd = unrecognised_edexcel_chem_linear(PAPERS)
    elif SUBJECT == "chem_edexcel_igcse":
        from core.edexcel_chem_igcse_papers import unrecognised_edexcel_chem_igcse
        odd = unrecognised_edexcel_chem_igcse(PAPERS)
    return {
        "subject": SUBJECT,
        "syllabus": SYLLABUS,
        "info": INFO,
        "profile": PROFILE,
        "cie_categories": CIE_CATEGORIES,
        "categories": CATEGORIES,
        "category_labels": CATEGORY_LABELS,
        "default_categories": DEFAULT_CATEGORIES,
        "session_names": SESSION_NAMES,
        "session_order": SESSION_ORDER,
        "session_codes": SESSION_CODES,
        "sessions": SESS,
        "yr_min": YR_MIN,
        "yr_max": YR_MAX,
        "has_syllabus_pdf": SYLLABUS_PDF.exists(),
        "has_mcq": any(is_mcq(c) for c in CATEGORIES),
        "mcq_categories": [c for c in CATEGORIES if is_mcq(c)],
        "counts": {
            "files": len(lp),
            "papers": n_p,
            "questions": n_q,
            "checked": n_checked,
            "unclassified": n_unc,
            "pending": len(pending()),
            "warnings": n_warn,
            "by_category": cat_counts,
        },
        "folders": {"papers": str(PAPERS), "data": str(DATA), "output": str(OUTPUT)},
        "unrecognised_maths": odd,
        "jobs": [serialize_job(j) for j in _JOBS.values()],
    }


# ------------------------------------------------------------------ HTTP Handler
class WorkerHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        raw = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _bytes(self, data: bytes, ctype: str, filename: str | None = None, cache: str = "no-store"):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def _read_body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n > 0 else b""

    def _read_json(self) -> dict:
        raw = self._read_body()
        return json.loads(raw.decode("utf-8")) if raw else {}

    def do_GET(self):
        try:
            u = urlparse(self.path)
            path = u.path.rstrip("/") or "/"
            qs = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}

            if path == "/health":
                return self._json({"ok": True, "subject": SUBJECT})
            if path == "/overview":
                return self._json(_overview())
            if path == "/jobs":
                return self._json({"jobs": [serialize_job(j) for j in _JOBS.values()]})

            # ---- Step 1: Papers
            if path == "/papers/state":
                mine = sorted(
                    (x for x in local_papers() if x["kind"] == "qp"),
                    key=lambda x: (-x["year"], SESSION_ORDER.get(x["session"], 0), x["component"]),
                )
                by_type = {}
                for x in mine:
                    qp_p = Path(x["path"])
                    ms_p = qp_p.with_name(ms_name_for(qp_p.name))
                    by_type.setdefault(x["category"], []).append({
                        "file": x["file"],
                        "code": x["code"],
                        "year": x["year"],
                        "session": x["session"],
                        "component": x["component"],
                        "has_ms": ms_p.exists(),
                        "ms_file": ms_p.name if ms_p.exists() else None,
                    })
                with db.conn() as c:
                    warnings = [dict(r) for r in c.execute(
                        "SELECT code AS paper, n_items AS questions, warning FROM papers "
                        "WHERE COALESCE(warning,'') != '' ORDER BY year, session, component"
                    )]
                odd = []
                if SUBJECT == "maths":
                    from core.maths_papers import unrecognised_maths
                    odd = unrecognised_maths(PAPERS)
                elif SUBJECT == "chem_edexcel":
                    from core.edexcel_chem_papers import unrecognised_edexcel_chem
                    odd = unrecognised_edexcel_chem(PAPERS)
                elif SUBJECT == "chem_edexcel_linear":
                    from core.edexcel_chem_linear_papers import unrecognised_edexcel_chem_linear
                    odd = unrecognised_edexcel_chem_linear(PAPERS)
                elif SUBJECT == "chem_edexcel_igcse":
                    from core.edexcel_chem_igcse_papers import unrecognised_edexcel_chem_igcse
                    odd = unrecognised_edexcel_chem_igcse(PAPERS)
                return self._json({
                    "by_type": by_type,
                    "pending": pending(),
                    "warnings": warnings,
                    "sources": load_sources(),
                    "papers_folder": str(PAPERS),
                    "unrecognised_maths": odd,
                })

            if path == "/papers/file":
                fname = qs.get("file", "")
                p = _safe_child(PAPERS, fname)
                if not p:
                    # Also check nested subfolders inside PAPERS
                    for cand in PAPERS.rglob(Path(fname).name):
                        if cand.is_file() and cand.name == fname:
                            p = cand
                            break
                if not p:
                    return self._json({"error": "File not found."}, 404)
                return self._bytes(p.read_bytes(), "application/pdf", filename=p.name)

            # ---- Step 2: Topics
            if path == "/topics/state":
                tdata = load_topics()
                schemes = [{"key": k, "name": n, "kind": kd} for k, n, kd in grp.schemes(tdata)]
                dflt = grp.default_key(tdata)
                with db.conn() as c:
                    n_by_topic = dict(c.execute(
                        "SELECT topic, COUNT(*) FROM questions WHERE dup_of IS NULL AND excluded=0 GROUP BY topic"
                    ).fetchall())
                groupings_detail = {}
                for s in schemes:
                    G = grp.get(s["key"], tdata)
                    groupings_detail[s["key"]] = {
                        "key": G.key,
                        "name": G.name,
                        "kind": G.kind,
                        "has_units": G.has_units(),
                        "chapters": [
                            {
                                "unit": u_name,
                                "chapter": ch,
                                "topics": ts,
                                "questions": sum(n_by_topic.get(t, 0) for t in ts),
                            }
                            for u_name, ch, ts in G.chapters
                        ],
                    }
                raw_custom = grp.scheme_raw("custom", tdata)
                return self._json({
                    "syllabus": tdata.get("syllabus"),
                    "units": tdata.get("units", []),
                    "removed_content": tdata.get("removed_content", []),
                    "included_count": len(included_topics(tdata)),
                    "total_topics": len(topic_names(tdata)),
                    "schemes": schemes,
                    "default_grouping": dflt,
                    "custom_name": (raw_custom or {}).get("name", "Custom"),
                    "has_custom": bool(raw_custom),
                    "groupings": groupings_detail,
                    "counts_by_topic": n_by_topic,
                    "classify_sample": PROFILE.get("classify_sample", ""),
                })

            # ---- Step 3: Build
            if path == "/build/state":
                tdata = load_topics()
                prefs = preview.load_prefs() or (preview.latest() or {}).get("settings") or {}
                with db.conn() as c:
                    cat_counts = dict(c.execute("SELECT category, COUNT(*) FROM questions GROUP BY category").fetchall())
                first_cat = prefs.get("category") if prefs.get("category") in CATEGORIES else next(
                    (x for x in CATEGORIES if cat_counts.get(x)), CATEGORIES[0]
                )
                by_unit = bool(PROFILE.get("booklet_by_unit") or tdata.get("twins"))
                units_order = []
                if by_unit:
                    for u_name, _, _ in topic_list(tdata):
                        if u_name not in units_order:
                            units_order.append(u_name)
                schemes = [{"key": k, "name": n, "kind": kd} for k, n, kd in grp.schemes(tdata)]
                dflt_g = prefs.get("grouping") if prefs.get("grouping") in {s["key"] for s in schemes} else grp.default_key(tdata)
                cov = _cover_info(first_cat)
                cover_style = (
                    "My picture" if prefs.get("use_cover_image")
                    else "Plain (title and name)" if prefs.get("with_cover")
                    else ("None" if "with_cover" in prefs else ("My picture" if cov["exists"] else "None"))
                )
                init_settings = {
                    "category": first_cat,
                    "grouping": dflt_g,
                    "unit_sel": units_order[0] if units_order else None,
                    "years": list(prefs.get("years") or PROFILE["years_default"]),
                    "sessions": list(prefs.get("sessions") or SESS),
                    "picked_topics": list(prefs.get("picked_topics") or []),
                    "dups": bool(prefs.get("dups", False)),
                    "require_ms": bool(prefs.get("require_ms", True)),
                    "drop_removed": bool(prefs.get("drop_removed", True)),
                    "title": prefs.get("title") or PROFILE["booklet_title"],
                    "author": prefs.get("author", ""),
                    "wm": prefs.get("wm", ""),
                    "op": float(prefs.get("op", 0.10)),
                    "newpage": bool(prefs.get("newpage", True)),
                    "dividers": bool(prefs.get("dividers", True)),
                    "per_topic": bool(prefs.get("per_topic", True)),
                    "show_also": bool(prefs.get("show_also", True)),
                    "cover_style": cover_style,
                    "qr_mode": prefs.get("qr_mode", "online"),
                    "qr_url": prefs.get("qr_url", ""),
                    "periodic": bool(prefs.get("periodic", True)),
                    # nobody has chosen a size yet: balance, so no booklet comes out lopsided by accident
                    "sizing": sizing.normalize(prefs.get("sizing") or {"mode": "balance", "thin": "keep"}),
                }
                check = _build_check_info(init_settings, persist=False)
                check.pop("want_files", None)
                return self._json({
                    "settings": init_settings,
                    "by_unit": by_unit,
                    "units_order": units_order,
                    "schemes": schemes,
                    "cat_counts": cat_counts,
                    "check": check,
                    "has_periodic": bool(booklet.PERIODIC_FILE),
                    "site": "Physics & Maths Tutor" if SUBJECT in ("maths", "chem_edexcel", "chem_edexcel_linear", "chem_edexcel_igcse") else "PapaCambridge",
                })

            if path == "/build/cover_img":
                cat = qs.get("category") or CATEGORIES[0]
                png = _cover_preview_png(cat)
                if not png:
                    return self._json({"error": "No cover image"}, 404)
                return self._bytes(png, "image/png", cache="no-cache")

            # ---- Step 4: Review (Booklet Preview + Question Triage)
            if path == "/review/booklet":
                picked_name = qs.get("name") or None
                which = qs.get("which") or "Questions"
                page_req = int(qs.get("page") or 1)
                last = preview.latest(picked_name)
                newest = preview.latest()
                is_older = bool(picked_name and last and newest and last["qp"] != newest["qp"])
                if not last:
                    return self._json({"empty": True})
                used = last.get("settings") or {}
                now = preview.load_prefs()
                labels = {
                    "category": "paper type", "topics": "topics", "years": "years", "sessions": "sessions",
                    "dups": "repeated questions", "author": "name", "wm": "watermark", "op": "watermark strength",
                    "newpage": "new page per topic", "title": "title", "with_cover": "cover",
                    "use_cover_image": "cover picture", "per_topic": "numbering", "show_also": "'Also needs' titles",
                    "dividers": "topic pages", "qr_mode": "QR codes", "qr_url": "QR address",
                    "require_ms": "missing mark schemes", "drop_removed": "removed content",
                    "name_suffix": "booklet", "grouping": "chapter grouping",
                    "sizing": "chapter sizes", "periodic": "Periodic Table",
                }
                changed = []
                if not is_older and now:
                    changed = [labels.get(k, k) for k in used if k in now and now.get(k) != used.get(k)]

                fpath = last["qp_path"] if which == "Questions" else last["ms_path"]
                pmap = last["pages"] if which == "Questions" else last["ms_pages"]
                n_pages = preview.page_count(fpath)
                page_num = min(max(1, page_req), max(1, n_pages))
                pno = page_num - 1

                with db.conn() as c:
                    qrows = {r["uid"]: r for r in db.all_questions(c) if r["uid"] in pmap}

                _cof = sizing.grouping_of(used or {}).chapter_of
                first_page = {}
                for uid, (a, _b) in sorted(pmap.items(), key=lambda kv: kv[1][0]):
                    t = _cof.get(qrows[uid]["topic"]) if uid in qrows else None
                    if t and t not in first_page:
                        first_page[t] = max(1, a)  # 1-indexed (divider/heading page before first question)

                on_page_uids = [
                    u for u, (a, b) in sorted(pmap.items(), key=lambda kv: (kv[1][0], kv[0]))
                    if a <= pno <= b
                ]
                on_page = []
                for uid in on_page_uids:
                    r = qrows.get(uid)
                    if not r:
                        continue
                    opts = topics_for(r["category"])
                    if r["topic"] not in opts:
                        opts = opts + [r["topic"]]
                    on_page.append({
                        "uid": uid,
                        "code": r["code"],
                        "qnum": r["qnum"],
                        "category": r["category"],
                        "topic": r["topic"],
                        "topic_manual": bool(r["topic_manual"]),
                        "excluded": bool(r["excluded"]),
                        "dup_of": r["dup_of"],
                        "topics": opts,
                    })

                return self._json({
                    "empty": False,
                    "qp": last["qp"],
                    "ms": last["ms"],
                    "questions": last.get("questions", 0),
                    "topics_count": last.get("topics", 0),
                    "is_older": is_older,
                    "changed": changed,
                    "used_settings": used,
                    "now_settings": now,
                    "which": which,
                    "page": page_num,
                    "n_pages": n_pages,
                    "file": fpath.name,
                    "mtime": fpath.stat().st_mtime,
                    "chapters": [{"name": k, "page": v} for k, v in first_page.items()],
                    "on_page": on_page,
                })

            if path == "/review/booklet_page.png":
                fname = qs.get("file", "")
                pno = int(qs.get("page") or 0)
                zoom = min(2.2, max(0.8, float(qs.get("zoom") or 1.45)))
                p = _safe_child(OUTPUT, fname)
                if not p:
                    return self._json({"error": "Booklet PDF not found"}, 404)
                png = render_booklet_page(str(p), pno, p.stat().st_mtime, zoom)
                return self._bytes(png, "image/png", cache="max-age=3600")

            if path == "/review/questions":
                with db.conn() as c:
                    rows = db.all_questions(c)
                if not rows:
                    return self._json({"empty": True, "items": [], "total": 0, "topics": [], "papers": []})
                cat_counts = {}
                for r in rows:
                    cat_counts[r["category"]] = cat_counts.get(r["category"], 0) + 1
                cat = qs.get("category") or next((x for x in CATEGORIES if cat_counts.get(x)), CATEGORIES[0])
                tsel = qs.get("topic") or "(all)"
                psel = qs.get("paper") or "(all)"
                show = qs.get("show") or "All"
                search = (qs.get("search") or "").strip().lower()
                page_req = max(1, int(qs.get("page") or 1))
                per = min(60, max(5, int(qs.get("per") or 20)))

                topics = topics_for(cat)
                papers = sorted({r["code"] for r in rows if r["category"] == cat})
                uid_code = {r["uid"]: f"{r['code']} Q{r['qnum']}" for r in rows}

                sel = [r for r in rows if r["category"] == cat]
                cat_total = len(sel)
                cat_checked = sum(1 for r in sel if r["topic_manual"])
                cat_unclassified = sum(1 for r in sel if r["topic"] == UNCLASSIFIED and not r["excluded"])

                if tsel != "(all)":
                    sel = [r for r in sel if r["topic"] == tsel]
                if psel != "(all)":
                    sel = [r for r in sel if r["code"] == psel]
                if show.startswith("Low"):
                    sel = [r for r in sel if (r["confidence"] or 0) < 0.3 and not r["topic_manual"]]
                elif show == "Not yet checked":
                    sel = [r for r in sel if not r["topic_manual"]]
                elif show == "Removed from syllabus":
                    sel = [r for r in sel if r["removed"]]
                elif show == "Multi-topic only":
                    sel = [r for r in sel if r["also_topics"]]
                elif show == "Duplicates only":
                    sel = [r for r in sel if r["dup_of"]]
                elif show == "Excluded only":
                    sel = [r for r in sel if r["excluded"]]
                elif show == "Hide duplicates":
                    sel = [r for r in sel if not r["dup_of"]]
                if search:
                    sel = [r for r in sel if search in (r["text"] or "").lower() or search in (r["code"] or "").lower()]

                sel.sort(key=lambda r: (r["year"], SESSION_ORDER.get(r["session"], 0), r["variant"], r["qnum"]))
                why = {}
                if show.startswith("Suspicious"):
                    # judge with what your corrections taught it, like the sorting itself
                    clf = Classifier(examples=[(r["text"], r["topic"]) for r in rows
                                               if r["topic_manual"] and r["topic"]])
                    tw = twin_groups()
                    scored = []
                    for r in sel:
                        if r["topic_manual"]:
                            continue
                        sc, rs = suspicion(clf, r, tw)
                        if sc >= 0.3:
                            scored.append((sc, r))
                            why[r["uid"]] = rs
                    scored.sort(key=lambda x: -x[0])
                    sel = [r for _, r in scored]

                total = len(sel)
                pages_n = max(1, (total + per - 1) // per)
                page_num = min(page_req, pages_n)
                slice_rows = sel[(page_num - 1) * per: page_num * per]
                items = []
                for r in slice_rows:
                    items.append({
                        "uid": r["uid"],
                        "code": r["code"],
                        "qnum": r["qnum"],
                        "year": r["year"],
                        "session": r["session"],
                        "category": r["category"],
                        "is_mcq": is_mcq(r["category"]),
                        "src": r["src"],
                        "segs": r["segs"],
                        "ms_src": r["ms_src"],
                        "ms_segs": r["ms_segs"],
                        "ms_answer": r["ms_answer"],
                        "topic": r["topic"],
                        "topic_auto": r["topic_auto"],
                        "confidence": round(float(r["confidence"] or 0.0), 3),
                        "topic_manual": bool(r["topic_manual"]),
                        "excluded": bool(r["excluded"]),
                        "also_topics": r["also_topics"],
                        "removed": r["removed"],
                        "removed_keep": bool(r["removed_keep"]),
                        "dup_of": r["dup_of"],
                        "dup_of_label": uid_code.get(r["dup_of"], r["dup_of"]) if r["dup_of"] else None,
                        "dup_keep": bool(r["dup_keep"]),
                        "also_in": r["also_in"],
                        "why": why.get(r["uid"]) or [],
                    })

                return self._json({
                    "empty": False,
                    "category": cat,
                    "cat_counts": cat_counts,
                    "cat_total": cat_total,
                    "cat_checked": cat_checked,
                    "cat_unclassified": cat_unclassified,
                    "topics": topics,
                    "unclassified_label": UNCLASSIFIED,
                    "papers": papers,
                    "total": total,
                    "page": page_num,
                    "pages_n": pages_n,
                    "per": per,
                    "items": items,
                })

            if path == "/review/crop.png":
                src = qs.get("src", "")
                pno = int(qs.get("pno") or 0)
                x0 = float(qs.get("x0") or 0)
                y0 = float(qs.get("y0") or 0)
                x1 = float(qs.get("x1") or 100)
                y1 = float(qs.get("y1") or 100)
                zoom = min(2.4, max(0.7, float(qs.get("zoom") or 1.5)))
                png = render_crop(src, pno, x0, y0, x1, y1, zoom)
                return self._bytes(png, "image/png", cache="max-age=86400")

            # ---- Step 5: Create a Test
            if path == "/test/state":
                units_list = R.units()
                papers_list = R.papers()
                by_name = {u["name"]: u for u in units_list}
                tmap = T.load_hardness_map()
                made = exam_pdf.tests()
                made_out = []
                for d in made[:30]:
                    s = d.get("settings") or {}
                    u_nos = [by_name[un]["no"] for un in s.get("units", []) if un in by_name]
                    made_out.append({
                        "qp": d["qp"],
                        "ms": d["ms"] if d.get("ms_path") else None,
                        "title": s.get("title") or d["qp"],
                        "made": d["made"],
                        "questions": d.get("questions", 0),
                        "marks": d.get("marks", 0),
                        "units_str": R.join(str(n) for n in u_nos),
                        "years": s.get("years") or [],
                        "difficulty": D.DIFFICULTY_LABELS.get(s.get("difficulty", "any"), "Any"),
                    })
                return self._json({
                    "units": [
                        {
                            "no": u["no"],
                            "name": u["name"],
                            "label": R.unit_label(u),
                            "topics": u["topics"],
                            "papers": [p.key for p in R.unit_papers(u, papers_list)],
                        }
                        for u in units_list
                    ],
                    "papers": [
                        {
                            "key": p.key,
                            "name": p.name,
                            "title": p.title,
                            "label": p.label,
                            "category": p.category,
                            "tier": p.tier,
                            "mcq": p.mcq,
                            "marks": p.marks,
                            "minutes": p.minutes,
                        }
                        for p in papers_list
                    ],
                    "difficulty_levels": [
                        {"key": k, "label": D.DIFFICULTY_LABELS[k], "help": D.DIFFICULTY_HELP[k]}
                        for k in D.DIFFICULTY_LEVELS
                    ],
                    "strictness_modes": [
                        {"key": k, "label": R.STRICTNESS_LABELS[k]}
                        for k in R.STRICTNESS_MODES
                    ],
                    "thresholds_stored": len(tmap),
                    "years_range": [YR_MIN, YR_MAX],
                    "years_default": list(PROFILE["years_default"]),
                    "tests": made_out,
                })

            if path == "/test/download":
                fname = qs.get("file", "")
                p = _safe_child(exam_pdf.TESTS, fname)
                if not p:
                    return self._json({"error": "Test PDF not found"}, 404)
                return self._bytes(p.read_bytes(), "application/pdf", filename=p.name)

            # ---- Step 6: History & Storage (Booklets, Tests, Downloads, Processes & Storage)
            if path == "/history/state":
                books = preview.history()
                books_out = []
                for d in books:
                    s = d.get("settings") or {}
                    title = s.get("title") or d["qp"].rsplit("_classified", 1)[0].replace("_", " ")
                    kind = CATEGORY_LABELS.get(s.get("category"), "") if s else ""
                    qr_zip = next((p.name for p in d.get("extra", []) if p.suffix == ".zip"), None)
                    books_out.append({
                        "qp": d["qp"],
                        "ms": d["ms"] if d.get("ms_path") else None,
                        "qr_zip": qr_zip,
                        "title": title,
                        "kind": kind,
                        "made": d["made"],
                        "size": d["size"],
                        "questions": d.get("questions", 0),
                        "topics_count": d.get("topics", 0),
                        "years": s.get("years"),
                        "sessions": [SESSION_NAMES[x] for x in (s.get("sessions") or []) if x in SESSION_NAMES],
                        "all_sessions": len(s.get("sessions") or []) >= len(SESSION_NAMES),
                        "qr_mode": s.get("qr_mode", "off"),
                        "topics": s.get("topics") if s.get("topics") and len(s.get("topics")) <= 6 else [],
                        "previewable": bool(d.get("previewable")),
                    })

                # Tests history
                units_list = R.units()
                by_uname = {u["name"]: u for u in units_list}
                made_tests = exam_pdf.tests()
                tests_out = []
                for d in made_tests:
                    s = d.get("settings") or {}
                    u_nos = [by_uname[un]["no"] for un in s.get("units", []) if un in by_uname]
                    t_size = d["qp_path"].stat().st_size + (d["ms_path"].stat().st_size if d.get("ms_path") else 0)
                    tests_out.append({
                        "qp": d["qp"],
                        "ms": d["ms"] if d.get("ms_path") else None,
                        "title": s.get("title") or d["qp"],
                        "made": d["made"],
                        "size": t_size,
                        "questions": d.get("questions", 0),
                        "marks": d.get("marks", 0),
                        "units_str": R.join(str(n) for n in u_nos),
                        "papers": s.get("papers") or [],
                        "years": s.get("years") or [],
                        "difficulty": D.DIFFICULTY_LABELS.get(s.get("difficulty", "any"), "Any"),
                        "strictness": R.STRICTNESS_LABELS.get(s.get("strictness", "strict"), "Strict").split(" (")[0],
                    })

                # Downloaded & prepared past papers
                with db.conn() as c:
                    db_papers = {r["file"]: dict(r) for r in c.execute("SELECT * FROM papers")}
                    n_papers = len(db_papers)
                    n_q = c.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
                    n_checked = c.execute("SELECT COUNT(*) FROM questions WHERE topic_manual=1").fetchone()[0]

                downloads_out = []
                for x in local_papers():
                    if x["kind"] != "qp":
                        continue
                    qp_p = Path(x["path"])
                    ms_p = qp_p.with_name(ms_name_for(qp_p.name))
                    db_row = db_papers.get(x["file"])
                    status = "pending"
                    n_items = 0
                    warning = ""
                    if db_row:
                        warning = db_row.get("warning") or ""
                        n_items = db_row.get("n_items") or 0
                        status = "warning" if warning else ("prepared" if db_row.get("status") == "ok" else "error")
                    fsize = qp_p.stat().st_size + (ms_p.stat().st_size if ms_p.exists() else 0)
                    downloads_out.append({
                        "file": x["file"],
                        "ms_file": ms_p.name if ms_p.exists() else None,
                        "has_ms": ms_p.exists(),
                        "code": x["code"],
                        "year": x["year"],
                        "session": SESSION_NAMES.get(x["session"], x["session"]),
                        "category": x["category"],
                        "category_label": (CATEGORY_LABELS.get(x["category"], x["category"]) or "").split(" (")[0],
                        "status": status,
                        "questions": n_items,
                        "warning": warning,
                        "size": fsize,
                        "mtime": qp_p.stat().st_mtime,
                    })
                downloads_out.sort(key=lambda r: (-r["mtime"], -r["year"], r["code"]))

                # Processes & Activity log (running jobs + persisted activity + synthesized past builds/tests if empty)
                processes = []
                for j in _JOBS.values():
                    if j.running:
                        sj = serialize_job(j)
                        processes.append({
                            "id": f"live_{j.name}",
                            "kind": j.name,
                            "label": j.label,
                            "status": "running",
                            "progress": sj["progress"],
                            "summary": sj["text"] or "Running…",
                            "started": j.started,
                            "finished": 0,
                            "elapsed": sj["elapsed"],
                            "stoppable": j.stoppable,
                            "lines": sj["lines"],
                        })
                logged = load_activity(80)
                if logged:
                    processes.extend(logged)
                else:
                    # Seed initial history view from existing booklets & tests on disk
                    seeded = []
                    for b in books_out[:20]:
                        seeded.append({
                            "id": f"seed_b_{b['qp']}",
                            "kind": "build",
                            "label": f"Built booklet: {b['title']}",
                            "status": "completed",
                            "summary": f"{b['questions']} questions in {b['topics_count']} topics · {b['qp']}",
                            "started": b["made"],
                            "finished": b["made"],
                            "elapsed": 0,
                            "lines": [],
                        })
                    for mt in tests_out[:20]:
                        seeded.append({
                            "id": f"seed_t_{mt['qp']}",
                            "kind": "test",
                            "label": f"Created test: {mt['title']}",
                            "status": "completed",
                            "summary": f"{mt['questions']} questions, {mt['marks']} marks · {mt['qp']}",
                            "started": mt["made"],
                            "finished": mt["made"],
                            "elapsed": 0,
                            "lines": [],
                        })
                    seeded.sort(key=lambda x: -x["finished"])
                    processes.extend(seeded)

                n_pp, b_pp = preview.folder_size(PAPERS)
                n_cl, b_cl = preview.folder_size(CLEAN)
                n_out, b_out = preview.folder_size(OUTPUT)
                n_tests_f, b_tests = preview.folder_size(exam_pdf.TESTS)
                b_db = (DATA / "classifier.db").stat().st_size if (DATA / "classifier.db").exists() else 0
                old = [d for d in books[1:] if not d["previewable"]]
                return self._json({
                    "booklets": books_out,
                    "tests": tests_out,
                    "downloads": downloads_out,
                    "processes": processes,
                    "has_activity_log": bool(logged),
                    "storage": {
                        "total": b_pp + b_cl + b_out + b_db,
                        "folder": str(DATA.parent),
                        "rows": [
                            {"what": "Past papers (question papers & mark schemes)", "files": n_pp, "bytes": b_pp,
                             "notes": "Downloaded or dropped in. Needed to build booklets."},
                            {"what": "Cleaned copies of the papers", "files": n_cl, "bytes": b_cl,
                             "notes": "Download-site stamps removed. Rebuilt automatically when needed."},
                            {"what": "Booklets & tests", "files": n_out, "bytes": b_out,
                             "notes": f"{len(books)} booklets and {len(made_tests)} tests ({n_tests_f} files in tests/)."},
                            {"what": "Question library (classifier.db)", "files": 1 if b_db else 0, "bytes": b_db,
                             "notes": f"{n_papers} papers prepared, {n_q} questions, {n_checked} checked by you. Back this up."},
                        ],
                        "clean_files": n_cl,
                        "clean_bytes": b_cl,
                        "old_count": len(old),
                        "old_bytes": sum(d["size"] for d in old),
                    },
                })

            if path == "/history/download":
                fname = qs.get("file", "")
                p = _safe_child(OUTPUT, fname)
                if not p:
                    return self._json({"error": "File not found"}, 404)
                ctype = "application/zip" if p.suffix.lower() == ".zip" else "application/pdf"
                return self._bytes(p.read_bytes(), ctype, filename=p.name)

            return self._json({"error": f"Unknown endpoint: {path}"}, 404)
        except Exception as e:
            return self._json({"error": str(e), "trace": traceback.format_exc(limit=3)}, 500)

    def do_POST(self):
        try:
            u = urlparse(self.path)
            path = u.path.rstrip("/") or "/"
            qs = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}

            if path == "/build/cover":
                cat = qs.get("category") or CATEGORIES[0]
                raw = self._read_body()
                if not raw:
                    return self._json({"error": "No file uploaded"}, 400)
                try:
                    preview.save_cover(cat, raw)
                except ValueError as e:
                    return self._json({"error": f"Could not use that file as a cover: {e}"}, 400)
                return self._json({"ok": True, "cover": _cover_info(cat)})

            body = self._read_json()

            if path == "/jobs/cancel":
                j = _JOBS.get(body.get("name", ""))
                if j and j.running and j.stoppable:
                    j.cancelled = True
                    j.text = "stopping after this file"
                return self._json({"ok": True})

            if path == "/jobs/clear":
                with _JOBS_LOCK:
                    j = _JOBS.get(body.get("name", ""))
                    if j and j.done:
                        _JOBS.pop(body.get("name"), None)
                return self._json({"ok": True})

            # ---- Papers actions
            if path == "/papers/estimate":
                yrs = body.get("years") or list(PROFILE["years_default"])
                sessions = body.get("sessions") or []
                if SUBJECT == "maths":
                    files = wanted_files(range(int(yrs[0]), int(yrs[1]) + 1), sessions, CATEGORIES,
                                         papers=body.get("mpapers") or [])
                else:
                    files = wanted_files(range(int(yrs[0]), int(yrs[1]) + 1), sessions, body.get("categories") or [])
                todo, kb = estimate_download(files)
                return self._json({"total": len(files), "todo": todo, "already": len(files) - todo, "kb": round(kb, 1)})

            if path == "/papers/download":
                yrs = body.get("years") or list(PROFILE["years_default"])
                sessions = body.get("sessions") or []
                if SUBJECT == "maths":
                    files = wanted_files(range(int(yrs[0]), int(yrs[1]) + 1), sessions, CATEGORIES,
                                         papers=body.get("mpapers") or [])
                else:
                    files = wanted_files(range(int(yrs[0]), int(yrs[1]) + 1), sessions, body.get("categories") or [])
                j = start_job("papers", "Getting papers", download_and_prepare, stoppable=True, files=files)
                return self._json({"job": serialize_job(j)})

            if path == "/papers/prepare":
                force = bool(body.get("force", False))
                label = "Preparing every paper again" if force else "Preparing papers"
                j = start_job("papers", label, prepare, stoppable=True, force=force)
                return self._json({"job": serialize_job(j)})

            if path == "/papers/sources":
                raw_text = body.get("text")
                parsed = json.loads(raw_text) if isinstance(raw_text, str) else body.get("sources")
                if not isinstance(parsed, dict):
                    return self._json({"error": "sources.json must be a JSON object."}, 400)
                SOURCES_FILE.write_text(json.dumps(parsed, indent=2), encoding="utf-8")
                return self._json({"ok": True})

            # ---- Topics actions
            if path == "/topics/include":
                save_topics(set_included(load_topics(), body["unit"], body.get("topic"), bool(body["on"])))
                return self._json({"ok": True})

            if path == "/topics/grouping/default":
                save_topics(grp.set_default(body["key"], load_topics()))
                return self._json({"ok": True})

            if path == "/topics/grouping/custom":
                rows = body.get("rows") or []
                cname = (body.get("name") or "Custom").strip() or "Custom"
                chapters, idx = [], {}
                for r in rows:
                    ch = (r.get("Chapter") or "").strip() or r["Topic"]
                    u_name = (r.get("Unit") or "").strip()
                    if ch not in idx:
                        idx[ch] = len(chapters)
                        chapters.append((u_name, ch, []))
                    chapters[idx[ch]][2].append(r["Topic"])
                order_u = list(dict.fromkeys(u_name for u_name, _, _ in chapters))
                chapters.sort(key=lambda c: order_u.index(c[0]))
                save_topics(grp.save_custom(chapters, cname, load_topics()))
                return self._json({"ok": True, "chapters": len(chapters), "name": cname})

            if path == "/topics/rename":
                old = (body.get("old") or "").strip()
                new = (body.get("new") or "").strip()
                existing = topic_names()
                if not old or not new or old == new:
                    return self._json({"error": "Provide a different new name."}, 400)
                if new in existing:
                    return self._json({"error": "A topic with this name already exists."}, 400)
                data = load_topics()
                for u_obj in data["units"]:
                    for t in u_obj["topics"]:
                        if t["name"] == old:
                            t["name"] = new
                save_topics(grp.rename_topic(data, old, new))
                with db.conn() as c:
                    db.rename_topic(c, old, new)
                return self._json({"ok": True, "message": f"Renamed '{old}' to '{new}'. Its questions moved too."})

            if path == "/topics/merge":
                to_merge = list(body.get("topics") or [])
                name = (body.get("name") or "").strip()
                existing = topic_names()
                if len(to_merge) < 2 or not name:
                    return self._json({"error": "Pick at least two topics and enter a merged name."}, 400)
                if name in existing and name not in to_merge:
                    return self._json({"error": "A topic with this name already exists."}, 400)
                data = load_topics()
                kws, aliases, placed = {}, [], False
                for u_obj in data["units"]:
                    new_topics = []
                    for t in u_obj["topics"]:
                        if t["name"] in to_merge:
                            for k, v in t.get("keywords", {}).items():
                                kws[k] = max(kws.get(k, 0), v)
                            aliases += [t["name"]] + t.get("aliases", [])
                            if not placed:
                                new_topics.append({"name": name, "keywords": kws, "aliases": aliases})
                                placed = True
                        else:
                            new_topics.append(t)
                    u_obj["topics"] = new_topics
                for old in to_merge:
                    grp.rename_topic(data, old, name)
                save_topics(data)
                with db.conn() as c:
                    for old in to_merge:
                        if old != name:
                            db.rename_topic(c, old, name)
                return self._json({"ok": True, "message": f"Merged {len(to_merge)} topics into '{name}'."})

            if path == "/topics/years":
                ymap = body.get("years") or {}
                data = load_topics()
                for u_obj in data["units"]:
                    v = str(ymap.get(u_obj["name"], "")).replace("–", "-").strip()
                    if not v:
                        u_obj.pop("years", None)
                        continue
                    parts = v.split("-")
                    if len(parts) != 2:
                        return self._json({"error": f"{u_obj['name']}: write years like 2023-2026"}, 400)
                    a, b = int(parts[0]), int(parts[1])
                    u_obj["years"] = [min(a, b), max(a, b)]
                save_topics(data)
                with db.conn() as c:
                    classify_all(c)
                return self._json({"ok": True, "message": "Saved unit years and re-classified."})

            if path == "/topics/removed":
                groups = []
                for r in body.get("groups") or []:
                    nm = (r.get("name") or "").strip()
                    if not nm:
                        continue
                    kws = {}
                    for part in str(r.get("keywords") or "").split(";"):
                        if ":" in part:
                            k, v = part.rsplit(":", 1)
                            try:
                                kws[k.strip().lower()] = float(v)
                            except ValueError:
                                kws[k.strip().lower()] = 5.0
                        elif part.strip():
                            kws[part.strip().lower()] = 5.0
                    groups.append({"name": nm, "keywords": kws})
                data = load_topics()
                data["removed_content"] = groups
                save_topics(data)
                with db.conn() as c:
                    classify_all(c)
                return self._json({"ok": True, "message": "Saved removed content and re-checked every question."})

            if path == "/topics/keywords":
                data = load_topics()
                old_names = [t["name"] for u_obj in data["units"] for t in u_obj["topics"]]
                old_topic = {t["name"]: t for u_obj in data["units"] for t in u_obj["topics"]}
                old_unit = {u_obj["name"]: {k: v for k, v in u_obj.items() if k not in ("name", "topics")}
                            for u_obj in data["units"]}
                edited = body.get("rows") or []
                units_map, order = {}, []
                for r in edited:
                    un = (r.get("Unit") or "").strip()
                    tn = (r.get("Topic") or "").strip()
                    if not un or not tn:
                        continue
                    kws = {}
                    for part in str(r.get("Keywords") or "").split(";"):
                        if ":" in part:
                            k, v = part.rsplit(":", 1)
                            try:
                                kws[k.strip().lower()] = float(v)
                            except ValueError:
                                kws[k.strip().lower()] = 2.0
                        elif part.strip():
                            kws[part.strip().lower()] = 2.0
                    if un not in units_map:
                        units_map[un] = []
                        order.append(un)
                    extra = {k: v for k, v in old_topic.get(tn, {}).items() if k not in ("name", "keywords")}
                    units_map[un].append({"name": tn, "keywords": kws, **extra})
                data["units"] = [{"name": u_name, "topics": units_map[u_name], **old_unit.get(u_name, {})} for u_name in order]
                for i, r in enumerate(edited[:len(old_names)]):
                    tn = (r.get("Topic") or "").strip()
                    if tn and tn != old_names[i]:
                        grp.rename_topic(data, old_names[i], tn)
                save_topics(data)
                with db.conn() as c:
                    for i, r in enumerate(edited[:len(old_names)]):
                        tn = (r.get("Topic") or "").strip()
                        if tn and tn != old_names[i]:
                            db.rename_topic(c, old_names[i], tn)
                    n, _ = classify_all(c)
                return self._json({"ok": True, "message": f"Saved, and {n} unchecked questions were sorted again."})

            if path == "/topics/test_sort":
                txt = (body.get("text") or "").strip()
                if not txt:
                    return self._json({"topic": None, "confidence": 0, "top3": []})
                t, conf, top3 = Classifier().predict(txt)
                return self._json({"topic": t, "confidence": round(float(conf), 3), "top3": top3})

            # ---- Build actions
            if path == "/build/check":
                res = _build_check_info(body, persist=bool(body.get("persist", True)))
                res.pop("want_files", None)
                return self._json(res)

            if path == "/build/run":
                if body.get("rebuild_settings"):
                    settings = dict(body["rebuild_settings"])
                    j = start_job("build", "Rebuilding the booklet", preview.run_build, settings=settings)
                    return self._json({"job": serialize_job(j)})
                info = _build_check_info(body.get("settings") or {}, persist=True)
                settings = info["normalized_settings"]
                if body.get("fetch_missing"):
                    j = start_job("build", "Getting papers, then building", preview.fetch_and_build,
                                  stoppable=True, files=info["want_files"], settings=settings)
                else:
                    if info["why_not"]:
                        return self._json({"error": info["why_not"]}, 400)
                    j = start_job("build", "Building the booklet", preview.run_build, settings=settings)
                return self._json({"job": serialize_job(j)})

            # ---- Review actions
            if path == "/review/update":
                uid = body.get("uid")
                if not uid:
                    return self._json({"error": "Missing uid"}, 400)
                with db.conn() as c:
                    if "topic" in body:
                        db.set_fields(c, uid, topic=body["topic"], topic_manual=1)
                    if "also_topics" in body:
                        db.set_also(c, uid, body["also_topics"], manual=True)
                    for fld in ("topic_manual", "excluded", "removed_keep", "dup_keep"):
                        if fld in body:
                            db.set_fields(c, uid, **{fld: int(bool(body[fld]))})
                return self._json({"ok": True})

            if path == "/review/mark_checked_batch":
                uids = list(body.get("uids") or [])
                with db.conn() as c:
                    for uid in uids:
                        db.set_fields(c, uid, topic_manual=1)
                return self._json({"ok": True, "count": len(uids)})

            if path == "/review/resort":
                t0 = time.time()
                with db.conn() as c:
                    n, ex = classify_all(c)
                msg = f"Re-sorted {n} questions, learning from {ex} you marked as Checked."
                record_activity("classify", "Re-sorted unchecked questions", "completed", msg, int(time.time() - t0))
                return self._json({"ok": True, "message": msg})

            if path == "/review/duplicates":
                t0 = time.time()
                th_t = float(body.get("th_theory", 0.80))
                th_m = float(body.get("th_mcq", 0.85))
                with db.conn() as c:
                    g = find_duplicates(c, th_t, th_m)
                msg = f"Found {g} groups of repeated questions."
                record_activity("duplicates", "Scanned for repeated questions", "completed", msg, int(time.time() - t0))
                return self._json({"ok": True, "message": msg})

            # ---- Create a Test actions
            if path == "/test/plan":
                units_sel = list(body.get("units") or [])
                paper_keys = list(body.get("papers") or [])
                years = body.get("years") or list(PROFILE["years_default"])
                years = (int(years[0]), int(years[1]))
                sessions = list(body.get("sessions") or SESS)
                raw_lengths = body.get("lengths") or {}
                lengths = {k: (str(v[0]), int(v[1])) for k, v in raw_lengths.items()}
                topics_sel = list(body.get("topics") or []) or None
                strictness = body.get("strictness") or "strict"
                difficulty = body.get("difficulty") or "any"
                use_thresholds = bool(body.get("use_thresholds", True))
                min_part_marks = int(body.get("min_part_marks", 0))
                min_question_marks = int(body.get("min_question_marks", 0))
                max_question_marks = int(body.get("max_question_marks", 0))
                order = body.get("order") or "random"
                mix = bool(body.get("mix", False))
                avoid_used = bool(body.get("avoid_used", True))
                seed = int(body.get("seed", 1))

                plan = R.validate(
                    units_sel, paper_keys, years, sessions, lengths, topics_sel, require_ms=True,
                    strictness=strictness, difficulty=difficulty, use_thresholds=use_thresholds,
                    min_part_marks=min_part_marks, min_question_marks=min_question_marks,
                    max_question_marks=max_question_marks,
                )
                chosen_papers = plan.papers
                suggested_min = R.suggested_minutes(chosen_papers, lengths, plan)

                issues = [{"level": i.level, "title": i.title, "detail": i.detail} for i in plan.issues]
                picked_out = {}
                sm = {"questions": 0, "marks": 0, "per_paper": {}, "avg_difficulty": 0, "avg_difficulty_band": "—", "avg_purity": 1.0}
                if plan.ok:
                    avoid = exam_pdf.used_uids() if avoid_used else ()
                    picked = R.pick(
                        plan, lengths, seed=seed, order=order, avoid=avoid, mix=mix,
                        difficulty=difficulty, min_part_marks=min_part_marks,
                        min_question_marks=min_question_marks,
                        max_question_marks=max_question_marks,
                    )
                    sm = R.summary(picked)
                    for p in chosen_papers:
                        qs_p = picked.get(p.key, [])
                        per_unit = {}
                        rows = []
                        for i, q in enumerate(qs_p, 1):
                            per_unit[q["unit"]] = per_unit.get(q["unit"], 0) + q["marks"]
                            rows.append({
                                "num": i,
                                "uid": q["uid"],
                                "unit": q["unit"],
                                "topic": q["topic"],
                                "source": f"{SESSION_CODES.get(q['session'], q['session'])} {q['year']} · {q.get('component') or ''} · Q{q['qnum']}"
                                          + (f"({q['part_label']})" if q.get("part_label") else ""),
                                "marks": q["marks"],
                                "difficulty_band": q.get("difficulty_band", "Medium"),
                                "difficulty": round(float(q.get("difficulty", 0.5)), 2),
                                "threshold_label": q.get("threshold_label", "—"),
                                "purity": round(float(q.get("purity", 1.0)) * 100),
                            })
                        picked_out[p.key] = {
                            "label": p.label,
                            "questions": len(qs_p),
                            "marks": sum(q["marks"] for q in qs_p),
                            "rows": rows,
                            "per_unit": [{"unit": u_name, "marks": m} for u_name, m in per_unit.items()],
                        }

                return self._json({
                    "ok": plan.ok,
                    "issues": issues,
                    "suggested_minutes": suggested_min,
                    "duration_text": exam_pdf.duration(int(body.get("minutes") or suggested_min)),
                    "default_title": f"{INFO['code']} {INFO['name']} — {R.paper_names(chosen_papers)} test" if chosen_papers else "",
                    "summary": sm,
                    "picked": picked_out,
                    "threshold_stats": plan.threshold_stats,
                    "rejected_count": {k: len(v) for k, v in plan.rejected.items()},
                })

            if path == "/test/thresholds/download":
                yrs = body.get("years") or list(PROFILE["years_default"])
                sessions = body.get("sessions") or SESS
                j = start_job("thresholds", "Downloading grade thresholds", T.ensure_library_thresholds,
                              stoppable=True, years=range(int(yrs[0]), int(yrs[1]) + 1), sessions=sessions)
                return self._json({"job": serialize_job(j)})

            if path == "/test/build":
                settings = dict(body.get("settings") or {})
                j = start_job("test", "Making the test", exam_pdf.run_test, settings=settings)
                return self._json({"job": serialize_job(j)})

            # ---- History & Storage actions
            if path == "/history/delete":
                qp_name = body.get("qp")
                hit = next((d for d in preview.history() if d["qp"] == qp_name), None)
                if not hit:
                    return self._json({"error": "Booklet not found"}, 404)
                preview.delete_booklet(hit)
                return self._json({"ok": True})

            if path == "/history/delete_old":
                books = preview.history()
                old = [d for d in books[1:] if not d["previewable"]]
                for d in old:
                    preview.delete_booklet(d)
                return self._json({"ok": True, "deleted": len(old)})

            if path == "/history/clear_clean":
                removed = 0
                if CLEAN.exists():
                    for f in CLEAN.glob("*"):
                        if f.is_file():
                            f.unlink()
                            removed += 1
                render_crop.cache_clear()
                render_booklet_page.cache_clear()
                return self._json({"ok": True, "removed": removed})

            if path == "/history/clear_cache":
                render_crop.cache_clear()
                render_booklet_page.cache_clear()
                return self._json({"ok": True})

            if path == "/history/clear_activity":
                with _ACT_LOCK:
                    ACTIVITY_LOG.unlink(missing_ok=True)
                return self._json({"ok": True})

            return self._json({"error": f"Unknown endpoint: {path}"}, 404)
        except Exception as e:
            return self._json({"error": str(e), "trace": traceback.format_exc(limit=3)}, 500)

    def do_DELETE(self):
        try:
            u = urlparse(self.path)
            path = u.path.rstrip("/") or "/"
            qs = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}

            if path == "/build/cover":
                cat = qs.get("category") or CATEGORIES[0]
                preview.remove_cover(cat)
                return self._json({"ok": True, "cover": _cover_info(cat)})

            if path == "/test/delete":
                qp_name = qs.get("qp")
                hit = next((d for d in exam_pdf.tests() if d["qp"] == qp_name), None)
                if not hit:
                    return self._json({"error": "Test not found"}, 404)
                exam_pdf.delete_test(hit)
                return self._json({"ok": True})

            return self._json({"error": f"Unknown endpoint: {path}"}, 404)
        except Exception as e:
            return self._json({"error": str(e)}, 500)


def main() -> int:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18501
    server = ThreadingHTTPServer(("127.0.0.1", port), WorkerHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
