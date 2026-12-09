"""Edexcel papers that could not be read or need a manual review: find them, fetch them again, fix what can be
fixed automatically, test the result and report.

Edexcel subjects only: 4MA1 (maths), YCH11 IAL (chem_edexcel), 9CH0 / 8CH0 (chem_edexcel_linear), 4CH1
(chem_edexcel_igcse).

    python tools/edexcel_review.py                         report only (nothing is changed)
    python tools/edexcel_review.py --fix                   fix, re-test and report, every Edexcel subject
    python tools/edexcel_review.py --fix --subject chem_edexcel_linear
    python tools/edexcel_review.py --fix --paper 9ch0_2_s19_qp.pdf

What --fix does for each flagged paper (a paper with a warning, no questions, scanned questions or
questions with no topic):
  1. Fetches the question paper and mark scheme again from the subject's download site (sources.json, the
     same addresses the app uses) and keeps the fresh copy if it has more readable text than the local one.
  2. Pages that are only a picture (scanned) get a hidden OCR text layer (Tesseract), so questions on them
     can be cut out, matched to the mark scheme and given a topic. The page looks exactly the same.
     The original file is kept in data/papers_original/.
  3. Prepares the paper again (cut out questions, match mark scheme, sort into topics). Topics you set by
     hand are kept.
  4. Tests it: PASS when the paper has no warning, every question printed in it ("Total for Question N")
     was found, every question has text, and every question has a mark scheme and a topic.
Anything that still fails is MANUAL: the pages to look at are saved as pictures in manual_review/<subject>/
and listed in manual_review/report.md (with report.json for scripts). Exit code 0 when everything passes.

Needs only what the app already installs; OCR also needs Tesseract (Linux: pacman -S tesseract
tesseract-data-eng / apt install tesseract-ocr, Mac: brew install tesseract, Windows: UB-Mannheim build).
Run it with the app's Python, e.g.  ~/.cache/past-paper-classifier/venv/bin/python tools/edexcel_review.py
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent   # the app folder (this script lives in tools/)
sys.path.insert(0, str(HERE))                   # so `import core` works when run from anywhere
EDEXCEL_SUBJECTS = ["maths", "chem_edexcel", "chem_edexcel_linear", "chem_edexcel_igcse"]
REVIEW = HERE / "manual_review"
TEXT_MIN = 60          # characters of text below which a page that holds a picture counts as scanned


# ------------------------------------------------------------------ OCR
def tessdata_dir() -> str | None:
    """Folder holding eng.traineddata (TESSDATA_PREFIX, or the usual install places)."""
    cands = [os.environ.get("TESSDATA_PREFIX", ""), "/usr/share/tessdata", "/usr/share/tesseract-ocr/5/tessdata",
             "/usr/share/tesseract-ocr/4.00/tessdata", "/usr/local/share/tessdata", "/opt/homebrew/share/tessdata",
             r"C:\Program Files\Tesseract-OCR\tessdata"]
    for c in cands:
        if c and (Path(c) / "eng.traineddata").exists():
            return c
    return None


def page_kind(page) -> str:
    """'text', 'scanned' (a picture with no text layer) or 'blank'."""
    txt = page.get_text().strip()
    # download-site stamps ("PMT") are tiny text on otherwise empty pages
    if len(re.sub(r"\bPMT\b", "", txt).strip()) >= TEXT_MIN:
        return "text"
    imgs = page.get_image_info()
    import pymupdf
    area = sum(pymupdf.Rect(i["bbox"]).get_area() for i in imgs)
    if area > 0.4 * page.rect.get_area():
        return "scanned"
    # text turned into vector outlines (some PMT files): no text layer, but the page is full of curves
    paths = page.get_drawings()
    curves = sum(len(p.get("items", ())) for p in paths)
    return "scanned" if curves > 400 else "blank"


def scan_report(path: Path) -> dict:
    import pymupdf
    with pymupdf.open(str(path)) as d:
        kinds = [page_kind(p) for p in d]
    return {"pages": len(kinds), "text": kinds.count("text"),
            "scanned": [i + 1 for i, k in enumerate(kinds) if k == "scanned"]}


def ocr_pdf(path: Path, tessdata: str, log=print) -> int:
    """Give every scanned page of the PDF a hidden OCR text layer (in place). Returns pages done."""
    import pymupdf
    src = pymupdf.open(str(path))
    out = pymupdf.open()
    done = 0
    for i, pg in enumerate(src):
        if page_kind(pg) != "scanned":
            out.insert_pdf(src, from_page=i, to_page=i)
            continue
        pix = pg.get_pixmap(dpi=300)
        ocr = pymupdf.open("pdf", pix.pdfocr_tobytes(language="eng", tessdata=tessdata))
        np_ = out.new_page(width=pg.rect.width, height=pg.rect.height)
        np_.show_pdf_page(np_.rect, ocr, 0)           # same picture, OCR text underneath, original page size
        done += 1
    if done:
        tmp = path.with_name(path.name + ".ocr")
        out.save(str(tmp), garbage=3, deflate=True)
        src.close()
        tmp.replace(path)
        log(f"    OCR: {done} scanned page(s) of {path.name} now have a text layer")
    return done


def printed_questions(path: Path) -> list[int]:
    """Question numbers the paper itself prints in '(Total for Question N = .. marks)'."""
    import pymupdf
    with pymupdf.open(str(path)) as d:
        t = " ".join(p.get_text() for p in d)
    t = re.sub(r"\s+", " ", t)
    ns = {int(n) for n in re.findall(r"Total\s+for\s+Question\s+(\d{1,2})\s*(?:=|is)", t, re.I)}
    return sorted(n for n in ns if 1 <= n <= 40)


# ------------------------------------------------------------------ one subject (runs with CLASSIFIER_SUBJECT set)
def flagged(c, only_paper: str | None) -> dict[str, list[str]]:
    """paper file -> reasons it needs a look."""
    from core.classify import UNCLASSIFIED
    out: dict[str, list[str]] = {}
    for r in c.execute("SELECT file, n_items, warning, status FROM papers"):
        why = []
        if r["status"] != "ok":
            why.append(f"status {r['status']}")
        if not r["n_items"]:
            why.append("no questions found")
        if r["warning"]:
            why.append(r["warning"])
        if why:
            out[r["file"]] = why
    for r in c.execute("SELECT file, qnum, text, topic, ms_segs, excluded FROM questions"):
        if r["excluded"]:
            continue
        why = out.setdefault(r["file"], [])
        if not (r["text"] or "").strip():
            why.append(f"Q{r['qnum']} has no text (scanned)")
        elif r["topic"] in (None, "", UNCLASSIFIED):
            why.append(f"Q{r['qnum']} has no topic")
        if not out[r["file"]]:
            del out[r["file"]]
    if only_paper:
        out = {k: v for k, v in out.items() if k == only_paper}
    return out


def refetch(files: list[str], log) -> dict[str, Path]:
    """Download fresh copies with the app's own downloader into a temporary folder."""
    from core.papers import download
    tmp = Path(tempfile.mkdtemp(prefix="edx_refetch_"))
    res = download(files, log=lambda m: None, dest=tmp, use_crawler=False)
    got = {f: tmp / f for f in res.get("ok", []) if (tmp / f).exists()}
    for f in res.get("missing", []):
        log(f"    re-fetch: {f} is not on the download site")
    return got


def better(fresh: Path, local: Path) -> bool:
    a, b = scan_report(fresh), scan_report(local)
    return a["text"] > b["text"]


def check_paper(c, file: str, qp_path: Path) -> tuple[bool, list[str], list[int]]:
    """PASS test for one prepared paper. Returns (passed, problems, question numbers to look at)."""
    from core.classify import UNCLASSIFIED
    p = c.execute("SELECT n_items, warning, status FROM papers WHERE file=?", (file,)).fetchone()
    problems, look = [], set()
    if not p:
        return False, ["paper is not in the library"], []
    if p["status"] != "ok":
        problems.append(f"status {p['status']}")
    if p["warning"]:
        problems.append(p["warning"])
        look |= {int(n) for n in re.findall(r"Q(\d{1,2})", p["warning"])}
    qs = c.execute("SELECT qnum, text, topic, ms_segs, excluded FROM questions WHERE file=? ORDER BY qnum",
                   (file,)).fetchall()
    found = {q["qnum"] for q in qs}
    printed = printed_questions(qp_path)
    missing = [n for n in printed if n not in found]
    if missing:
        problems.append(f"questions printed in the paper but not cut out: Q{', Q'.join(map(str, missing))}")
        look |= {max([n for n in found if n < m], default=m) for m in missing}   # merged into the one before
    if printed and len(found) < len(printed):
        problems.append(f"found {len(found)} of {len(printed)} questions")
    for q in qs:
        if q["excluded"]:
            continue
        if not (q["text"] or "").strip():
            problems.append(f"Q{q['qnum']} has no text")
            look.add(q["qnum"])
        if q["topic"] in (None, "", UNCLASSIFIED):
            problems.append(f"Q{q['qnum']} has no topic")
            look.add(q["qnum"])
        if not json.loads(q["ms_segs"] or "[]"):
            problems.append(f"Q{q['qnum']} has no mark scheme")
            look.add(q["qnum"])
    return not problems, sorted(set(problems), key=problems.index), sorted(look)


def render_pages(c, file: str, qnums: list[int], scanned: list[int], dest: Path) -> list[str]:
    """Save the pages to look at (question pages, their mark scheme pages, scanned pages) as PNG files."""
    import pymupdf
    dest.mkdir(parents=True, exist_ok=True)
    saved = []
    rows = c.execute("SELECT qnum, src, segs, ms_src, ms_segs FROM questions WHERE file=?", (file,)).fetchall()
    jobs: dict[tuple[str, int], str] = {}
    for r in rows:
        if r["qnum"] not in qnums:
            continue
        for s in json.loads(r["segs"] or "[]"):
            jobs[(r["src"], int(s[0]))] = f"Q{r['qnum']}_qp"
        for s in json.loads(r["ms_segs"] or "[]"):
            if r["ms_src"]:
                jobs[(r["ms_src"], int(s[0]))] = f"Q{r['qnum']}_ms"
    src = rows[0]["src"] if rows else None
    for pno in scanned:
        if src:
            jobs.setdefault((src, pno - 1), "scanned")
    for (path, pi), tag in sorted(jobs.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        try:
            with pymupdf.open(path) as d:
                if 0 <= pi < len(d):
                    out = dest / f"{Path(file).stem}_{tag}_page{pi + 1:02d}.png"
                    d[pi].get_pixmap(dpi=110).save(str(out))
                    saved.append(str(out.relative_to(HERE)))
        except Exception:
            continue
    return saved


def run_subject(subject: str, fix: bool, only_paper: str | None) -> dict:
    from core import db
    from core.config import PAPERS, INFO
    from core.papers import ms_name_for, local_papers
    from core.pipeline import process

    log = lambda m: print(m, flush=True)
    local_papers()                                    # gives dropped-in files the app's names first
    with db.conn() as c:
        todo = flagged(c, only_paper)
        # question papers in the folder that were never prepared count too
        known = {r["file"] for r in c.execute("SELECT file FROM papers")}
    for meta in local_papers():
        if meta["kind"] == "qp" and meta["file"] not in known and (not only_paper or meta["file"] == only_paper):
            todo.setdefault(meta["file"], []).append("not prepared yet")
    log(f"\n== {INFO['code']} {INFO['name']} ({subject}): {len(todo)} paper(s) flagged")
    result = {"subject": subject, "code": INFO["code"], "papers": []}
    if not todo:
        return result
    tess = tessdata_dir()
    if fix and not tess:
        log("   Tesseract (eng) not found: scanned pages can't be OCR'd and will stay MANUAL")
    backup = PAPERS.parent / "papers_original"

    if fix:
        files, needs_ocr = [], set()
        for f, why in todo.items():
            files += [f, ms_name_for(f)]
            w = " ".join(why).lower()
            # OCR only where unreadable text is the problem: pages of diagrams or graph grids also have
            # little text, and an OCR layer there would only add noise
            if re.search(r"no question numbers|no text|scanned|could not find q|no questions found", w):
                needs_ocr.add(f)
            if "mark scheme: no match" in w or "mark scheme unreadable" in w:
                needs_ocr.add(ms_name_for(f))
        log(f"   re-fetching {len(files)} file(s) from the download site ...")
        fresh = refetch(files, log)
        for f in files:
            local = PAPERS / f
            new = fresh.get(f)
            if new and (not local.exists() or better(new, local)):
                backup.mkdir(exist_ok=True)
                if local.exists() and not (backup / f).exists():
                    shutil.copy2(local, backup / f)
                shutil.copy2(new, local)
                log(f"    re-fetch: {f} replaced by a better copy")
            elif new:
                log(f"    re-fetch: {f} is the same as the download site's copy")
            if f in needs_ocr and local.exists() and tess and scan_report(local)["scanned"]:
                backup.mkdir(exist_ok=True)
                if not (backup / f).exists():
                    shutil.copy2(local, backup / f)
                ocr_pdf(local, tess, log)
        with db.conn() as c:
            for f in todo:
                c.execute("UPDATE papers SET status='redo' WHERE file=?", (f,))
        log("   preparing the flagged papers again ...")
        process(log=lambda m: log("    " + m))

    with db.conn() as c:
        for f, why in sorted(todo.items()):
            qp = PAPERS / f
            sr = scan_report(qp) if qp.exists() else {"pages": 0, "text": 0, "scanned": []}
            ok, problems, look = check_paper(c, f, qp) if qp.exists() else (False, ["file missing"], [])
            orig = backup / f
            still_scanned = sr["scanned"]
            ocr_pages = scan_report(orig)["scanned"] if orig.exists() else []
            entry = {"paper": f, "before": why, "verdict": "PASS" if ok else "MANUAL", "problems": problems,
                     "pages": sr["pages"], "scanned_pages": still_scanned, "ocr_pages": ocr_pages, "images": []}
            if not ok:
                entry["images"] = render_pages(c, f, look, still_scanned or ocr_pages, REVIEW / subject)
            result["papers"].append(entry)
            mark = "PASS  " if ok else "MANUAL"
            log(f"   {mark} {f}" + ("" if ok else "  - " + "; ".join(problems)))
    return result


# ------------------------------------------------------------------ report
def write_report(results: list[dict], fix: bool) -> Path:
    REVIEW.mkdir(exist_ok=True)
    (REVIEW / "report.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    n_pass = sum(p["verdict"] == "PASS" for r in results for p in r["papers"])
    n_all = sum(len(r["papers"]) for r in results)
    lines = [f"# Edexcel review ({time.strftime('%Y-%m-%d %H:%M')})", "",
             f"Mode: {'fix + test' if fix else 'report only'}  ·  {n_pass} of {n_all} flagged paper(s) pass", ""]
    for r in results:
        lines.append(f"## {r['code']} ({r['subject']})")
        if not r["papers"]:
            lines += ["", "Nothing flagged.", ""]
            continue
        lines += ["", "| Paper | Verdict | Was flagged for | Still wrong | Pages to look at |", "|---|---|---|---|---|"]
        for p in r["papers"]:
            imgs = "<br>".join(f"[{Path(i).name}]({Path(i).relative_to('manual_review')})" for i in p["images"]) or "-"
            ocr = f" (OCR'd pages {', '.join(map(str, p['ocr_pages']))})" if p["ocr_pages"] else ""
            lines.append(f"| {p['paper']} | **{p['verdict']}**{ocr} | {'; '.join(p['before'])} | "
                         f"{'; '.join(p['problems']) or '-'} | {imgs} |")
        lines.append("")
    out = REVIEW / "report.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--fix", action="store_true", help="re-fetch, OCR scanned pages, prepare again and test")
    ap.add_argument("--subject", choices=EDEXCEL_SUBJECTS, action="append", help="only this subject (repeatable)")
    ap.add_argument("--paper", help="only this question paper, e.g. 9ch0_2_s19_qp.pdf")
    ap.add_argument("--worker", help=argparse.SUPPRESS)
    a = ap.parse_args()

    if a.worker:                                       # child process: the app's modules read the subject once
        sys.path.insert(0, str(HERE))
        res = run_subject(a.worker, a.fix, a.paper)
        Path(os.environ["EDX_REVIEW_OUT"]).write_text(json.dumps(res), encoding="utf-8")
        return

    from core.subjects import SUBJECTS
    subjects = [s for s in (a.subject or EDEXCEL_SUBJECTS)
                if s in SUBJECTS and (HERE / SUBJECTS[s]["folder"] / "data" / "classifier.db").exists()]
    if REVIEW.exists() and a.fix:
        shutil.rmtree(REVIEW)                          # pictures from an earlier run would be out of date
    results = []
    for s in subjects:
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
            out = tf.name
        env = dict(os.environ, CLASSIFIER_SUBJECT=s, EDX_REVIEW_OUT=out)
        cmd = [sys.executable, str(Path(__file__).resolve()), "--worker", s] + (["--fix"] if a.fix else []) \
            + (["--paper", a.paper] if a.paper else [])
        rc = subprocess.run(cmd, env=env, cwd=str(HERE)).returncode
        try:
            results.append(json.loads(Path(out).read_text(encoding="utf-8")))
        except Exception:
            results.append({"subject": s, "code": SUBJECTS[s]["code"], "error": f"worker exit {rc}",
                            "papers": [{"paper": "-", "before": [], "verdict": "MANUAL", "pages": 0,
                                        "problems": [f"the check itself failed (exit {rc})"], "scanned_pages": [],
                                        "ocr_pages": [], "images": []}]})
        finally:
            Path(out).unlink(missing_ok=True)
    rep = write_report(results, a.fix)
    n_bad = sum(p["verdict"] != "PASS" for r in results for p in r["papers"])
    n_all = sum(len(r["papers"]) for r in results)
    print(f"\n{n_all - n_bad} of {n_all} flagged paper(s) pass. Report: {rep}")
    sys.exit(1 if n_bad else 0)


if __name__ == "__main__":
    main()
