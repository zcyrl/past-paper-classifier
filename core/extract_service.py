"""PDF extractor in the Studio: uploads, a queue, progress, and the finished extractions on disk.

The Studio server (studio.py) calls these functions from its /api/extract/... routes. Each upload becomes a
job that runs tools/pdf_extract.py in its own process (so a crash never takes the Studio down) and reports
progress through its --progress-json lines. One job runs at a time: a single extraction already uses every
core for OCR.

Everything lives in output/extracted/ inside the app folder (not in git, see .gitignore):
    output/extracted/_uploads/<id>.pdf        the uploaded PDF, kept until the extraction is deleted
    output/extracted/<name>/<name>.md         the result, with images/ and <name>.json
Finished extractions are found again from disk after a restart.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
ROOT = HERE / "output" / "extracted"
UPLOADS = ROOT / "_uploads"
TOOL = HERE / "tools" / "pdf_extract.py"

_lock = threading.Lock()
_jobs: dict[str, dict] = {}        # id -> job (in upload order)
_queue: list[str] = []
_runner: threading.Thread | None = None
_procs: dict[str, subprocess.Popen] = {}


def _safe_name(name: str) -> str:
    stem = Path(name).stem
    return re.sub(r"[^\w\-. ()&]+", "_", stem).strip() or "document"


def _folder(name: str) -> Path | None:
    """The folder of one extraction, only if the name is a plain folder name inside ROOT."""
    if not name or "/" in name or "\\" in name or name.startswith((".", "_")):
        return None
    p = ROOT / name
    return p if p.is_dir() and p.parent == ROOT else None


# ------------------------------------------------------------------ jobs
def add_upload(filename: str, stream, length: int, options: dict) -> dict:
    """Save an uploaded PDF (read from stream in chunks) and queue its extraction."""
    if not filename.lower().endswith(".pdf"):
        raise ValueError("Only PDF files can be extracted")
    UPLOADS.mkdir(parents=True, exist_ok=True)
    jid = uuid.uuid4().hex[:10]
    dest = UPLOADS / f"{jid}.pdf"
    left = length
    with open(dest, "wb") as f:
        while left > 0:
            chunk = stream.read(min(1 << 20, left))
            if not chunk:
                break
            f.write(chunk)
            left -= len(chunk)
    if left > 0 or dest.stat().st_size < 5:
        dest.unlink(missing_ok=True)
        raise ValueError("The upload was cut off; try again")
    with open(dest, "rb") as f:
        if f.read(5) != b"%PDF-":
            dest.unlink(missing_ok=True)
            raise ValueError(f"{filename} is not a PDF file")
    name = _safe_name(filename)
    # the PDF is copied under its own name, so the result folder and .md carry that name
    named = UPLOADS / jid / f"{name}.pdf"
    named.parent.mkdir(parents=True, exist_ok=True)
    dest.rename(named)
    job = {
        "id": jid, "name": name, "file": filename, "status": "queued", "done": 0, "total": 0,
        "added": time.time(), "started": 0.0, "finished": 0.0, "error": "", "report": None,
        "options": {k: options[k] for k in ("ocr", "keep_repeats", "page_images") if k in options},
        "pdf": str(named),
    }
    with _lock:
        _jobs[jid] = job
        _queue.append(jid)
    _ensure_runner()
    return public(job)


def _ensure_runner():
    global _runner
    with _lock:
        if _runner is None or not _runner.is_alive():
            _runner = threading.Thread(target=_run_queue, daemon=True, name="pdf-extract")
            _runner.start()


def _run_queue():
    while True:
        with _lock:
            if not _queue:
                return
            jid = _queue.pop(0)
            job = _jobs.get(jid)
        if job is None or job["status"] != "queued":
            continue
        _run(job)


def _run(job: dict):
    opts = job["options"]
    cmd = [sys.executable, str(TOOL), job["pdf"], "-o", str(ROOT), "--progress-json",
           "--ocr", opts.get("ocr", "auto")]
    if opts.get("keep_repeats"):
        cmd.append("--keep-repeats")
    if opts.get("page_images"):
        cmd.append("--page-images")
    job.update(status="running", started=time.time())
    tail: list[str] = []
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace", cwd=str(HERE),
                                env={**os.environ, "PYTHONUNBUFFERED": "1"})
        _procs[job["id"]] = proc
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.rstrip("\n")
            if line.startswith("@@progress "):
                _, d, t = line.split()
                job["done"], job["total"] = int(d), int(t)
            elif line.startswith("@@result "):
                job["report"] = json.loads(line[len("@@result "):])
            elif line.strip():
                tail.append(line)
                del tail[:-30]
        code = proc.wait()
        if job["status"] == "cancelled":
            return
        if code == 0 and job["report"]:
            job["status"] = "done"
        else:
            job["status"] = "failed"
            job["error"] = next((l for l in reversed(tail) if l.startswith("FAILED")), "") or "\n".join(tail[-5:]) \
                or f"stopped with code {code}"
    except Exception as e:  # pragma: no cover - only on a broken install
        job.update(status="failed", error=str(e))
    finally:
        _procs.pop(job["id"], None)
        job["finished"] = time.time()


def cancel(jid: str) -> bool:
    with _lock:
        job = _jobs.get(jid)
        if not job or job["status"] not in ("queued", "running"):
            return False
        job["status"] = "cancelled"
        if jid in _queue:
            _queue.remove(jid)
    proc = _procs.get(jid)
    if proc and proc.poll() is None:
        proc.terminate()
    return True


def public(job: dict) -> dict:
    out = {k: v for k, v in job.items() if k not in ("pdf",)}
    rep = job.get("report") or {}
    if rep:
        md = Path(rep.get("markdown", ""))
        out["folder"] = md.parent.name
        out["summary"] = _summary(rep)
        out["warnings"] = rep.get("warnings", [])[:20]
    return out


def _summary(rep: dict) -> dict:
    keys = ("pages", "characters", "headings", "paragraphs", "list_items", "tables", "images", "figures", "notes",
            "seconds")
    s = {k: rep.get(k, 0) for k in keys}
    s["ocr_pages"] = len(rep.get("ocr_pages", []))
    return s


# ------------------------------------------------------------------ finished extractions on disk
def listing() -> dict:
    """Running/queued/failed jobs of this session, plus every finished extraction in output/extracted/."""
    with _lock:
        jobs = [public(j) for j in sorted(_jobs.values(), key=lambda j: j["added"])]
    live = {j.get("folder") for j in jobs if j.get("folder")}
    done = []
    if ROOT.is_dir():
        for d in sorted(ROOT.iterdir(), key=lambda p: -p.stat().st_mtime):
            if not d.is_dir() or d.name.startswith(("_", ".")):
                continue
            js = d / f"{d.name}.json"
            if not js.exists():
                continue
            try:
                rep = json.loads(js.read_text(encoding="utf-8")).get("report", {})
            except Exception:
                rep = {}
            done.append({
                "folder": d.name,
                "file": Path(rep.get("source", d.name)).name,
                "finished": js.stat().st_mtime,
                "size": sum(f.stat().st_size for f in d.rglob("*") if f.is_file()),
                "summary": _summary(rep) if rep else None,
                "warnings": rep.get("warnings", [])[:20] if rep else [],
                "this_session": d.name in live,
            })
    return {"jobs": [j for j in jobs if j["status"] != "done"], "extractions": done, "folder": str(ROOT)}


def delete(name: str) -> bool:
    d = _folder(name)
    if d is None:
        return False
    shutil.rmtree(d)
    with _lock:
        for jid, j in list(_jobs.items()):
            if j.get("report") and Path(j["report"].get("markdown", "")).parent.name == name:
                shutil.rmtree(UPLOADS / jid, ignore_errors=True)
                del _jobs[jid]
    return True


def dismiss(jid: str) -> bool:
    """Forget a failed or cancelled job (and its uploaded PDF)."""
    with _lock:
        job = _jobs.get(jid)
        if not job or job["status"] in ("queued", "running"):
            return False
        del _jobs[jid]
    shutil.rmtree(UPLOADS / jid, ignore_errors=True)
    return True


def zip_bytes(name: str) -> tuple[bytes, str] | None:
    d = _folder(name)
    if d is None:
        return None
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(d.rglob("*")):
            if f.is_file():
                # pictures are compressed already
                ct = zipfile.ZIP_STORED if f.suffix.lower() in (".png", ".jpg", ".jpeg") else zipfile.ZIP_DEFLATED
                z.write(f, f"{d.name}/{f.relative_to(d).as_posix()}", compress_type=ct)
    return buf.getvalue(), f"{d.name}.zip"


def file_path(name: str, rel: str) -> Path | None:
    """A file inside one extraction (the .md, the .json or a picture), never outside it."""
    d = _folder(name)
    if d is None or not rel or ".." in Path(rel).parts or rel.startswith("/"):
        return None
    p = (d / rel).resolve()
    return p if p.is_file() and d.resolve() in p.parents else None


def open_folder(name: str | None = None) -> bool:
    """Show the extraction (or the extractions folder) in the file manager."""
    d = _folder(name) if name else ROOT
    if d is None:
        return False
    d.mkdir(parents=True, exist_ok=True)
    if sys.platform.startswith("win"):
        os.startfile(str(d))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(d)])
    else:
        subprocess.Popen(["xdg-open", str(d)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True
