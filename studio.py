"""Past Paper Classifier — Single-port Studio server (Cambridge Folio + Prepress Darkroom UI).

Runs on http://localhost:8500 (same port as the old subject menu), serving the unified desktop
Studio UI and lazily managing lightweight per-subject API workers (studio_worker.py) so every
subject keeps 100% isolated core/config globals, SQLite databases, and background jobs.

    python studio.py                 -> opens on http://localhost:8500
    python studio.py --no-browser    -> headless (used by core/desktop.py inside the PyQt6 window)
"""
from __future__ import annotations

import atexit
import json
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core.subjects import HUB_PORT, SUBJECTS
from core import extract_service

STATIC = HERE / "static"
STUDIO_DIR = STATIC / "studio"
FONTS = STATIC / "fonts"
ORDER = ["physics", "chem_o", "chem_edexcel_igcse", "chem_edexcel_igcse_modular", "bio_o", "bio_a", "chem_a",
         "chem_edexcel", "chem_edexcel_linear", "psych_a", "maths_cie", "maths"]
WORKER_PORTS = {k: 18501 + i for i, k in enumerate(ORDER)}

# Subject accent spine colors (consistent with Cambridge Folio & Prepress Darkroom)
SPINES = {
    "physics": "#1456A0",
    "chem_o": "#0D7C87",
    "bio_o": "#1F8A5B",
    "bio_a": "#227A4B",
    "chem_a": "#3B4EA8",
    "chem_edexcel": "#2A6B84",
    "chem_edexcel_linear": "#1E5670",
    "chem_edexcel_igcse": "#16707A",
    "chem_edexcel_igcse_modular": "#1A7F8C",
    "psych_a": "#7B3F8C",
    "maths_cie": "#B56A1B",
    "maths": "#8C5A2B",
}

CHILDREN: dict[str, subprocess.Popen] = {}
LOCK = threading.Lock()


# ------------------------------------------------------------------ Windows job cleanup (same pattern as hub.py)
def _windows_job():
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_ulonglong) for n in ("r", "w", "o", "rb", "wb", "ob")]

        class Basic(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class Extended(ctypes.Structure):
            _fields_ = [
                ("Basic", Basic), ("Io", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        job = k32.CreateJobObjectW(None, None)
        info = Extended()
        info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not job or not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            return None
        return k32, job
    except Exception:
        return None


JOB = _windows_job()


def _join_job(proc: subprocess.Popen):
    if JOB:
        k32, job = JOB
        try:
            k32.AssignProcessToJobObject(job, int(proc._handle))  # noqa: SLF001
        except Exception:
            pass


# ------------------------------------------------------------------ worker lifecycle
def port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.25)
        return s.connect_ex(("127.0.0.1", port)) == 0


def worker_log(key: str) -> Path:
    return Path(tempfile.gettempdir()) / f"past-paper-studio-{key}.log"


def worker_ready(port: int) -> bool:
    if not port_open(port):
        return False
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=0.8) as r:
            return r.status == 200
    except Exception:
        return False


def ensure_worker(key: str) -> int:
    """Start the isolated worker for `key` if not running and wait until healthy. Returns its port."""
    port = WORKER_PORTS[key]
    if worker_ready(port):
        return port
    with LOCK:
        if not worker_ready(port):
            proc = CHILDREN.get(key)
            if not proc or proc.poll() is not None:
                env = dict(os.environ, CLASSIFIER_SUBJECT=key)
                cmd = [sys.executable, str(HERE / "studio_worker.py"), str(port)]
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
                log = open(worker_log(key), "w", encoding="utf-8")
                CHILDREN[key] = subprocess.Popen(
                    cmd, cwd=HERE, env=env, stdout=log, stderr=subprocess.STDOUT, creationflags=flags
                )
                _join_job(CHILDREN[key])
    # Wait up to 15s for fast worker boot (~0.4s typically)
    deadline = time.time() + 15.0
    while time.time() < deadline:
        if worker_ready(port):
            return port
        proc = CHILDREN.get(key)
        if proc and proc.poll() is not None:
            err = ""
            try:
                err = worker_log(key).read_text(encoding="utf-8", errors="replace")[-1200:]
            except OSError:
                pass
            raise RuntimeError(f"Worker for {key} exited early:\n{err}")
        time.sleep(0.06)
    raise RuntimeError(f"Timed out starting worker for {key}")


def stop_worker(key: str):
    with LOCK:
        proc = CHILDREN.pop(key, None)
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=6)
        except subprocess.TimeoutExpired:
            proc.kill()


def stop_all(*_):
    for k in list(CHILDREN):
        stop_worker(k)


# ------------------------------------------------------------------ Hub stats (read-only, no worker needed)
def _short_years(y: str) -> str:
    a, sep, b = y.split(" ")[0].partition("–")
    if y.startswith("Issue"):
        return y.split(" (")[0]
    return f"{a}–{b[2:]}" if sep and len(b) == 4 else a


def _subject_hub_entry(key: str) -> dict:
    s = SUBJECTS[key]
    base = (HERE / s["folder"]).resolve()
    papers_n = 0
    pdir = base / "data" / "papers"
    if pdir.exists():
        papers_n = sum(1 for p in pdir.rglob("*.pdf") if "_qp" in p.name.lower() or "-que-" in p.name.lower())

    questions_n = checked_n = unclassified_n = 0
    dbf = base / "data" / "classifier.db"
    if dbf.exists():
        try:
            with sqlite3.connect(f"file:{dbf.as_posix()}?mode=ro", uri=True, timeout=0.8) as c:
                questions_n = c.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
                checked_n = c.execute("SELECT COUNT(*) FROM questions WHERE topic_manual=1").fetchone()[0]
                unclassified_n = c.execute(
                    "SELECT COUNT(*) FROM questions WHERE topic='Unclassified' AND excluded=0"
                ).fetchone()[0]
        except sqlite3.Error:
            pass

    topics_n = included_n = units_n = 0
    tf = base / "topics.json"
    if tf.exists():
        try:
            data = json.loads(tf.read_text(encoding="utf-8"))
            units_n = len(data.get("units", []))
            for u in data.get("units", []):
                for t in u.get("topics", []):
                    topics_n += 1
                    if u.get("include", True) is not False and t.get("include", True) is not False:
                        included_n += 1
        except (OSError, ValueError):
            pass

    latest_booklet = None
    latest_made = 0.0
    outdir = base / "output"
    if outdir.exists():
        pdfs = [p for p in outdir.glob("*.pdf") if not p.stem.endswith("_MarkScheme")]
        if pdfs:
            newest = max(pdfs, key=lambda p: p.stat().st_mtime)
            latest_made = newest.stat().st_mtime
            side = newest.with_name(newest.stem + ".review.json")
            title = newest.stem.replace("_classified", "").replace("_", " ")
            if side.exists():
                try:
                    sd = json.loads(side.read_text(encoding="utf-8"))
                    title = (sd.get("settings") or {}).get("title") or title
                except Exception:
                    pass
            latest_booklet = {"qp": newest.name, "title": title, "made": latest_made}

    running_jobs = []
    wport = WORKER_PORTS[key]
    worker_up = key in CHILDREN and CHILDREN[key].poll() is None and port_open(wport)
    if worker_up:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{wport}/jobs", timeout=0.5) as r:
                jdata = json.loads(r.read().decode("utf-8"))
                running_jobs = [j for j in jdata.get("jobs", []) if j.get("running")]
        except Exception:
            pass

    pair_key = s.get("pair")
    pair_info = {"key": pair_key, "code": SUBJECTS[pair_key]["code"], "name": SUBJECTS[pair_key]["name"]} if pair_key else None

    return {
        "key": key,
        "code": s["code"],
        "name": s["name"],
        "board": s["board"],
        "level": s["level"],
        "icon": s["icon"],
        "spine": SPINES.get(key, "#1456A0"),
        "syllabus_years": s["syllabus_years"],
        "syllabus_short": _short_years(s["syllabus_years"]),
        "has_syllabus": (HERE / s["syllabus"]).exists(),
        "papacambridge": s["papacambridge"],
        "papa_name": (
            "papafy (PapaCambridge)" if "papafy" in s["papacambridge"]
            else "Physics & Maths Tutor" if "physicsandmathstutor" in s["papacambridge"]
            else "PapaCambridge"
        ),
        "url": s["url"],
        "pair": pair_info,
        "papers": papers_n,
        "questions": questions_n,
        "checked": checked_n,
        "unclassified": unclassified_n,
        "topics": topics_n,
        "included": included_n,
        "units": units_n,
        "latest_booklet": latest_booklet,
        "worker_running": worker_up,
        "running_jobs": running_jobs,
    }


def hub_payload() -> dict:
    items = [_subject_hub_entry(k) for k in ORDER if k in SUBJECTS]
    return {
        "subjects": items,
        "totals": {
            "subjects": len(items),
            "active": sum(1 for x in items if x["questions"] > 0 or x["papers"] > 0),
            "papers": sum(x["papers"] for x in items),
            "questions": sum(x["questions"] for x in items),
            "checked": sum(x["checked"] for x in items),
            "unclassified": sum(x["unclassified"] for x in items),
        },
    }


# ------------------------------------------------------------------ HTTP Handler + Proxy
MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".ttf": "font/ttf",
    ".woff2": "font/woff2",
}


class StudioHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body: bytes | str, ctype="text/html; charset=utf-8", code=200, extra=None):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store" if ("html" in ctype or "json" in ctype or "javascript" in ctype or "css" in ctype) else "max-age=86400")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _proxy(self, method: str, key: str, subpath: str, query: str):
        if key not in SUBJECTS:
            return self._send(json.dumps({"error": f"Unknown subject {key}"}), "application/json", 404)
        try:
            port = ensure_worker(key)
        except Exception as e:
            return self._send(json.dumps({"error": str(e)}), "application/json", 502)

        target = f"http://127.0.0.1:{port}/{subpath}" + (f"?{query}" if query else "")
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n > 0 else None
        headers = {}
        if self.headers.get("Content-Type"):
            headers["Content-Type"] = self.headers["Content-Type"]

        req = urllib.request.Request(target, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                data = resp.read()
                self.send_response(resp.status)
                for h in ("Content-Type", "Content-Disposition", "Cache-Control"):
                    val = resp.headers.get(h)
                    if val:
                        self.send_header(h, val)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        except urllib.error.HTTPError as e:
            data = e.read()
            self.send_response(e.code)
            self.send_header("Content-Type", e.headers.get("Content-Type", "application/json"))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except Exception as e:
            self._send(json.dumps({"error": f"Subject worker unreachable: {e}"}), "application/json", 502)

    # ---- PDF extractor
    def _json(self, obj, code=200):
        return self._send(json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8", code)

    def _extract_get(self, rest):
        if not rest:
            return self._json(extract_service.listing())
        if rest[0] == "zip" and len(rest) == 2:
            res = extract_service.zip_bytes(unquote(rest[1]))
            if res is None:
                return self._json({"error": "Not found"}, 404)
            data, fname = res
            return self._send(data, "application/zip",
                              extra={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fname)}"})
        if rest[0] == "file" and len(rest) >= 3:
            f = extract_service.file_path(unquote(rest[1]), "/".join(unquote(x) for x in rest[2:]))
            if f is None:
                return self._json({"error": "Not found"}, 404)
            ctype = {".md": "text/markdown; charset=utf-8", ".json": "application/json; charset=utf-8",
                     ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}.get(
                f.suffix.lower(), "application/octet-stream")
            return self._send(f.read_bytes(), ctype)
        return self._json({"error": "Not found"}, 404)

    def _extract_post(self, rest, q):
        if rest == ["upload"]:
            name = (q.get("name") or [""])[0]
            n = int(self.headers.get("Content-Length") or 0)
            opts = {"ocr": (q.get("ocr") or ["auto"])[0] if (q.get("ocr") or ["auto"])[0] in ("auto", "always", "never") else "auto",
                    "keep_repeats": (q.get("keep_repeats") or ["0"])[0] == "1",
                    "page_images": (q.get("page_images") or ["0"])[0] == "1"}
            try:
                job = extract_service.add_upload(name, self.rfile, n, opts)
            except ValueError as e:
                return self._json({"error": str(e)}, 400)
            return self._json(job)
        if len(rest) == 2 and rest[0] in ("cancel", "dismiss"):
            fn = extract_service.cancel if rest[0] == "cancel" else extract_service.dismiss
            return self._json({"ok": fn(rest[1])})
        if rest and rest[0] == "open":
            ok = extract_service.open_folder(unquote(rest[1]) if len(rest) > 1 else None)
            return self._json({"ok": ok}, 200 if ok else 404)
        return self._json({"error": "Not found"}, 404)

    def do_GET(self):
        u = urlparse(self.path)
        path = u.path
        parts = [p for p in path.split("/") if p]

        # Proxy subject API: /api/s/<key>/<rest...>
        if len(parts) >= 3 and parts[0] == "api" and parts[1] == "s":
            return self._proxy("GET", parts[2], "/".join(parts[3:]), u.query)

        if path == "/api/hub":
            return self._send(json.dumps(hub_payload(), ensure_ascii=False), "application/json; charset=utf-8")

        # PDF extractor (core/extract_service.py)
        if parts[:2] == ["api", "extract"]:
            return self._extract_get(parts[2:])

        if path in ("/", "/index.html"):
            return self._send((STUDIO_DIR / "index.html").read_bytes(), MIME[".html"])

        if path in ("/favicon.png", "/favicon.ico"):
            return self._send((STATIC / "icon" / "icon-64.png").read_bytes(), "image/png")

        if path == "/icon.svg":
            return self._send((STATIC / "icon" / "icon.svg").read_bytes(), "image/svg+xml")

        if len(parts) == 2 and parts[0] == "studio" and "/" not in parts[1] and ".." not in parts[1]:
            f = STUDIO_DIR / parts[1]
            if f.is_file():
                return self._send(f.read_bytes(), MIME.get(f.suffix.lower(), "application/octet-stream"))

        if len(parts) == 2 and parts[0] == "fonts" and "/" not in parts[1] and ".." not in parts[1]:
            f = FONTS / parts[1]
            if f.is_file():
                return self._send(f.read_bytes(), MIME.get(f.suffix.lower(), "font/ttf"))

        if len(parts) == 2 and parts[0] == "syllabus" and parts[1] in SUBJECTS:
            pdf = HERE / SUBJECTS[parts[1]]["syllabus"]
            if pdf.exists():
                return self._send(
                    pdf.read_bytes(), "application/pdf",
                    extra={"Content-Disposition": f'inline; filename="{pdf.name}"'},
                )

        # Backwards compatibility for old /open/<key> links
        if len(parts) == 2 and parts[0] == "open" and parts[1] in SUBJECTS:
            self.send_response(303)
            self.send_header("Location", f"/#/{parts[1]}/papers")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        self._send("Not found", "text/plain; charset=utf-8", 404)

    def do_POST(self):
        u = urlparse(self.path)
        parts = [p for p in u.path.split("/") if p]
        if parts[:2] == ["api", "extract"]:
            return self._extract_post(parts[2:], parse_qs(u.query))
        if len(parts) >= 3 and parts[0] == "api" and parts[1] == "s":
            return self._proxy("POST", parts[2], "/".join(parts[3:]), u.query)
        if len(parts) == 3 and parts[0] == "api" and parts[1] == "stop" and parts[2] in SUBJECTS:
            stop_worker(parts[2])
            return self._send(json.dumps({"ok": True}), "application/json")
        self._send(json.dumps({"error": "Not found"}), "application/json", 404)

    def do_DELETE(self):
        u = urlparse(self.path)
        parts = [p for p in u.path.split("/") if p]
        if parts[:2] == ["api", "extract"] and len(parts) == 3:
            ok = extract_service.delete(unquote(parts[2]))
            return self._send(json.dumps({"ok": ok}), "application/json", 200 if ok else 404)
        if len(parts) >= 3 and parts[0] == "api" and parts[1] == "s":
            return self._proxy("DELETE", parts[2], "/".join(parts[3:]), u.query)
        self._send(json.dumps({"error": "Not found"}), "application/json", 404)


def main(open_browser: bool = True, initial_hash: str = "") -> int:
    url = f"http://localhost:{HUB_PORT}/{initial_hash}"
    try:
        server = ThreadingHTTPServer(("127.0.0.1", HUB_PORT), StudioHandler)
    except OSError:
        print(f"Past Paper Classifier Studio is already running on {url}")
        if open_browser:
            webbrowser.open(url)
        return 0

    atexit.register(stop_all)
    for sig in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, sig):
            signal.signal(getattr(signal, sig), lambda *_: (stop_all(), os._exit(0)))

    print(f"Past Paper Classifier Studio on {url}  (close this window to stop)")
    if open_browser:
        threading.Timer(0.45, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_all()
        server.server_close()
    return 0


if __name__ == "__main__":
    no_b = "--no-browser" in sys.argv
    h = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--hash=")), "")
    sys.exit(main(open_browser=not no_b, initial_hash=h))
