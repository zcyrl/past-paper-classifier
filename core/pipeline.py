"""Process every paper in the papers folder into the question database."""
from __future__ import annotations

from pathlib import Path

from .config import is_mcq, PAPERS, CATEGORIES
from .papers import local_papers, ms_name_for
from . import db
from .extract import extract_qp, extract_ms_mcq, extract_ms_theory
from .classify import classify_all, find_duplicates


def pending(categories=tuple(CATEGORIES)) -> list:
    """Question papers in the folder that are not in the question library yet (new downloads, PDFs dropped in)."""
    with db.conn() as c:
        done = {r["file"] for r in c.execute("SELECT file FROM papers WHERE status='ok'")}
    return [p["file"] for p in local_papers() if p["kind"] == "qp" and p["category"] in categories
            and p["file"] not in done]


def process(force=False, categories=tuple(CATEGORIES), log=print, progress=None, stop=None):
    papers = local_papers()
    by_file = {p["file"]: p for p in papers}
    qps = [p for p in papers if p["kind"] == "qp" and p["category"] in categories]
    report = {"papers": 0, "questions": 0, "warnings": []}
    with db.conn() as c:
        done = {r["file"] for r in c.execute("SELECT file FROM papers WHERE status='ok'")}
        for i, meta in enumerate(qps):
            if progress:
                progress((i + 1) / max(len(qps), 1), meta["file"])
            if meta["file"] in done and not force:
                continue
            if stop and stop():
                report["stopped"] = True
                break
            warnings = []
            try:
                src, qs, w = extract_qp(meta["path"], meta["category"])
                warnings += w
            except Exception as e:  # damaged / scanned PDF
                db.upsert_paper(c, meta, "error", 0, f"could not read: {e}", "")
                report["warnings"].append(f"{meta['file']}: could not read ({e})")
                continue
            if not qs and c.execute("SELECT 1 FROM questions WHERE file=? LIMIT 1", (meta["file"],)).fetchone():
                # some downloads look right but their text is scrambled: never swap good questions for nothing
                report["warnings"].append(f"{meta['file']}: nothing could be read this time, kept the questions "
                                          "already in the library")
                continue
            ms_meta = by_file.get(ms_name_for(meta["file"]))
            ms_src, ms_map, answers = "", {}, {}
            if not ms_meta:
                warnings.append("mark scheme file missing")
            else:
                try:
                    if is_mcq(meta["category"]):
                        ms_src, answers = extract_ms_mcq(ms_meta["path"])
                        disc = sorted(q for q, v in answers.items() if v == "Discounted")
                        if disc:
                            warnings.append(f"Q{', Q'.join(map(str, disc))} discounted by Cambridge (left out of booklets)")
                        if len(answers) < len(qs):
                            warnings.append(f"mark scheme: read {len(answers)} answers")
                    else:
                        ms_src, ms_map = extract_ms_theory(ms_meta["path"], max((q["qnum"] for q in qs), default=12))
                        miss = [q["qnum"] for q in qs if q["qnum"] not in ms_map]
                        n_ms = max(ms_map, default=0)
                        if miss and n_ms and min(miss) > n_ms:
                            # The paper seems to have more questions than its mark scheme: numbers in a results
                            # table were probably taken for question numbers. Cut again, keep it only if it fits.
                            src2, qs2, w2 = extract_qp(meta["path"], meta["category"], n_expected=n_ms)
                            if [q["qnum"] for q in qs2] == list(range(1, n_ms + 1)):
                                src, qs = src2, qs2
                                warnings = [x for x in warnings if x not in w] + w2
                                miss = []
                        if miss:
                            warnings.append(f"mark scheme: no match for Q{', Q'.join(map(str, miss))}")
                except Exception as e:
                    warnings.append(f"mark scheme unreadable ({e})")
            for q in qs:
                uid = f"{Path(meta['file']).stem}_q{q['qnum']:02d}"
                db.upsert_question(c, {
                    "uid": uid, "file": meta["file"], "src": src, "code": meta["code"],
                    "year": meta["year"], "session": meta["session"], "variant": meta["variant"],
                    "component": meta["component"], "category": meta["category"], "qnum": q["qnum"],
                    "segs": q["segs"], "text": q["text"], "ahash": q["ahash"],
                    "ms_file": ms_meta["file"] if ms_meta else None, "ms_src": ms_src,
                    "ms_segs": ms_map.get(q["qnum"], []), "ms_answer": answers.get(q["qnum"]),
                })
            # remove questions that no longer exist in this paper (e.g. after a fix)
            keep = {f"{Path(meta['file']).stem}_q{q['qnum']:02d}" for q in qs}
            for r in c.execute("SELECT uid FROM questions WHERE file=?", (meta["file"],)).fetchall():
                if r["uid"] not in keep:
                    c.execute("DELETE FROM questions WHERE uid=?", (r["uid"],))
            db.upsert_paper(c, meta, "ok", len(qs), "; ".join(warnings), src)
            report["papers"] += 1
            report["questions"] += len(qs)
            if warnings:
                report["warnings"].append(f"{meta['file']}: {'; '.join(warnings)}")
            log(f"{meta['file']}: {len(qs)} questions" + (f"  ⚠ {'; '.join(warnings)}" if warnings else ""))
        n_cls, n_ex = classify_all(c)
        groups = find_duplicates(c)
        report["classified"] = n_cls
        report["examples"] = n_ex
        report["dup_groups"] = groups
    return report


def download_and_prepare(files, log=print, progress=None, stop=None):
    """Step 1 in one go: download the chosen papers, then cut out and sort the questions of every paper that
    is not in the library yet. Stop during the download skips the preparing (press Prepare later)."""
    from .papers import download
    prog = progress or (lambda f, t="": None)
    res = download(files, log=log, progress=lambda f, t="": prog(0.6 * f, f"downloading {t}"), stop=stop)
    if res.get("stopped") or not pending():
        res["prepared"] = None
        return res
    log("Preparing the new papers (cutting out questions, matching mark schemes, sorting into topics)")
    res["prepared"] = process(log=log, progress=lambda f, t="": prog(0.6 + 0.4 * f, f"preparing {t}"), stop=stop)
    return res


def prepare(force=False, log=print, progress=None, stop=None):
    """Prepare papers already in the folder (force: every paper again)."""
    prog = progress or (lambda f, t="": None)
    return {"ok": [], "skipped": [], "missing": [], "stopped": False,
            "prepared": process(force=force, log=log, progress=lambda f, t="": prog(f, f"preparing {t}"), stop=stop)}
