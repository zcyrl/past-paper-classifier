"""Subject menu: the first screen of the classifier. Standard library only (runs on Windows, macOS and Linux).

    python launch.py          -> opens this menu on http://localhost:8500

Click a subject card: its classifier starts (if it isn't running yet) on its own port and opens in the same tab.
Every subject keeps its own process, database and files, exactly as when it is started on its own.
Closing the launcher window stops the menu and every subject it started.
"""
from __future__ import annotations

import atexit
import html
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
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from core.subjects import SUBJECTS, HUB_PORT

HERE = Path(__file__).resolve().parent
FONTS = HERE / "static" / "fonts"
ORDER = ["physics", "chem_o", "chem_edexcel_igcse", "chem_edexcel_igcse_modular", "bio_o", "bio_a", "chem_a",
         "chem_edexcel", "chem_edexcel_linear", "psych_a", "maths_cie", "maths"]
CHILDREN: dict[str, subprocess.Popen] = {}
LOCK = threading.Lock()


# ------------------------------------------------------------------ subject processes
def _windows_job():
    """Windows: a job object that ends every subject app when the menu ends, even if its window is closed with the X
    (no clean-up code runs then). macOS / Linux: closing the terminal sends SIGHUP, handled in main()."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_ulonglong) for n in ("r", "w", "o", "rb", "wb", "ob")]

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("Basic", Basic), ("Io", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        job = k32.CreateJobObjectW(None, None)
        info = Extended()
        info.Basic.LimitFlags = 0x2000                       # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not job or not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            return None
        return k32, job
    except Exception:                                        # never stop the menu over this
        return None


JOB = _windows_job()


def _join_job(proc: subprocess.Popen):
    if JOB:
        k32, job = JOB
        try:
            k32.AssignProcessToJobObject(job, int(proc._handle))  # noqa: SLF001 (Popen keeps the Windows handle)
        except Exception:
            pass


def port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def ready(port: int) -> bool:
    """Streamlit answers its health check once the app can be opened."""
    if not port_open(port):
        return False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1) as s:
            s.sendall(b"GET /_stcore/health HTTP/1.0\r\nHost: localhost\r\n\r\n")
            return b"200" in s.recv(64)
    except OSError:
        return False


def log_path(key: str) -> Path:
    return Path(tempfile.gettempdir()) / f"past-paper-classifier-{key}.log"


def start(key: str) -> str:
    """Start a subject's app unless it is already running (started here or on its own). Returns a status word."""
    port = SUBJECTS[key]["port"]
    with LOCK:
        proc = CHILDREN.get(key)
        if port_open(port) or (proc and proc.poll() is None):
            return "running"
        env = dict(os.environ, CLASSIFIER_SUBJECT=key)
        cmd = [sys.executable, "-m", "streamlit", "run", str(HERE / "app.py"), "--server.port", str(port),
               "--server.headless", "true", "--browser.gatherUsageStats", "false"]
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        log = open(log_path(key), "w", encoding="utf-8")
        CHILDREN[key] = subprocess.Popen(cmd, cwd=HERE, env=env, stdout=log, stderr=subprocess.STDOUT,
                                         creationflags=flags)
        _join_job(CHILDREN[key])
        return "starting"


def stop(key: str):
    with LOCK:
        proc = CHILDREN.pop(key, None)
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()


def stop_all(*_):
    for key in list(CHILDREN):
        stop(key)


def failed(key: str) -> str | None:
    """Last lines of the log if a subject we started has exited."""
    proc = CHILDREN.get(key)
    if proc and proc.poll() is not None:
        try:
            return "\n".join(log_path(key).read_text(encoding="utf-8", errors="replace").splitlines()[-15:])
        except OSError:
            return "The subject app stopped."
    return None


# ------------------------------------------------------------------ card data
def stats(key: str) -> dict:
    s = SUBJECTS[key]
    base = (HERE / s["folder"]).resolve()
    out = {"papers": 0, "questions": 0, "topics": 0, "included": 0, "units": 0}
    papers = base / "data" / "papers"
    if papers.exists():
        out["papers"] = sum(1 for p in papers.rglob("*.pdf") if "_qp" in p.name.lower() or "-que-" in p.name.lower())
    db = base / "data" / "classifier.db"
    if db.exists():
        try:
            with sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=1) as c:
                out["questions"] = c.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
        except sqlite3.Error:
            pass
    tf = base / "topics.json"
    if tf.exists():
        try:
            data = json.loads(tf.read_text(encoding="utf-8"))
            out["units"] = len(data.get("units", []))
            for u in data.get("units", []):
                for t in u.get("topics", []):
                    out["topics"] += 1
                    if u.get("include", True) is not False and t.get("include", True) is not False:
                        out["included"] += 1
        except (OSError, ValueError):
            pass
    return out


ICON = {
    "atom": '<circle cx="12" cy="12" r="1"/><path d="M20.2 20.2c2.04-2.03.02-7.36-4.5-11.9-4.54-4.52-9.87-6.54-11.9-4.5'
            '-2.04 2.03-.02 7.36 4.5 11.9 4.54 4.52 9.87 6.54 11.9 4.5Z"/><path d="M15.7 15.7c4.52-4.54 6.54-9.87 4.5-11.9'
            '-2.03-2.04-7.36-.02-11.9 4.5-4.52 4.54-6.54 9.87-4.5 11.9 2.03 2.04 7.36.02 11.9-4.5Z"/>',
    "flask": '<path d="M10 2v7.527a2 2 0 0 1-.211.896L4.72 20.55a1 1 0 0 0 .9 1.45h12.76a1 1 0 0 0 .9-1.45l-5.069'
             '-10.127A2 2 0 0 1 14 9.527V2"/><path d="M8.5 2h7"/><path d="M7 16h10"/>',
    "leaf": '<path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.48 19 2c1 2 2 4.18 2 8 0 5.5-4.78 10-10 10Z"/>'
            '<path d="M2 21c0-3 1.85-5.36 5.08-6C9.5 14.52 12 13 13 12"/>',
    "brain": '<path d="M12 5a3 3 0 1 0-5.997.125 4 4 0 0 0-2.526 5.77 4 4 0 0 0 .556 6.588A4 4 0 1 0 12 18Z"/>'
             '<path d="M12 5a3 3 0 1 1 5.997.125 4 4 0 0 1 2.526 5.77 4 4 0 0 1-.556 6.588A4 4 0 1 1 12 18Z"/>'
             '<path d="M15 13a4.5 4.5 0 0 1-3-4 4.5 4.5 0 0 1-3 4"/>'
             '<path d="M17.599 6.5a3 3 0 0 0 .399-1.375"/><path d="M6.003 5.125A3 3 0 0 0 6.401 6.5"/>'
             '<path d="M3.477 10.896a4 4 0 0 1 .585-.396"/><path d="M19.938 10.5a4 4 0 0 1 .585.396"/>'
             '<path d="M6 18a4 4 0 0 1-1.967-.516"/><path d="M19.967 17.484A4 4 0 0 1 18 18"/>',
    "calculator": '<rect width="16" height="20" x="4" y="2" rx="2"/><path d="M8 6h8"/><path d="M16 14v4"/>'
                  '<path d="M16 10h.01M12 10h.01M8 10h.01M12 14h.01M8 14h.01M12 18h.01M8 18h.01"/>',
    "external": '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1'
                ' 2-2h3"/>',
    "file": '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/>'
            '<path d="M16 13H8M16 17H8M10 9H8"/>',
    "arrow": '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2"/>',
}


def svg(name: str, size: int = 18) -> str:
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICON[name]}</svg>')


def short_years(y: str) -> str:
    """'2026–2028' -> '2026–28', '2016 spec (current)' -> '2016'."""
    a, sep, b = y.split(" ")[0].partition("–")
    if y.startswith("Issue"):
        return y.split(" (")[0]
    return f"{a}–{b[2:]}" if sep and len(b) == 4 else a


def card(key: str) -> str:
    s, st = SUBJECTS[key], stats(key)
    e = html.escape
    running = port_open(s["port"])
    level_cls = "lvl-a" if "A Level" in s["level"] else "lvl-ig"
    board_cls = "brd-cie" if s["board"] == "Cambridge" else "brd-edx"
    pair = s.get("pair")
    pair_note = (f'<p class="pair">Edexcel equivalent of {SUBJECTS[pair]["code"]} {e(SUBJECTS[pair]["name"])}</p>'
                 if pair else "")
    topics_line = (f"{st['included']} of {st['topics']} syllabus topics in booklets" if st["included"] != st["topics"]
                   else f"{st['topics']} syllabus topics in {st['units']} units")
    syl = HERE / s["syllabus"]
    syl_link = (f'<a class="mini" href="/syllabus/{key}" target="_blank" title="Syllabus {e(s["syllabus_years"])} (PDF)">'
                f'{svg("file", 14)}</a>' if syl.exists() else "")
    stop_btn = (f'<form method="post" action="/stop/{key}" class="inline"><button class="mini" title="Stop this subject">'
                f'{svg("stop", 13)}</button></form>' if running and key in CHILDREN else "")
    chip = '<span class="chip">Running</span>' if running else ""
    papa_name = (
        "papafy (PapaCambridge)" if "papafy" in s["papacambridge"]
        else "Physics & Maths Tutor" if "physicsandmathstutor" in s["papacambridge"]
        else "PapaCambridge"
    )
    return f"""
<article class="card{' on' if running else ''}">
  <a class="cover" href="/open/{key}" aria-label="Open {e(s['code'])} {e(s['name'])}"></a>
  <div class="top">
    <div class="tile">{svg(s['icon'])}</div>
    <div class="acts">{chip}{stop_btn}{syl_link}<a class="mini" href="{e(s['url'])}" target="_blank" rel="noopener"
       title="Official {e(s['board'])} page">{svg('external', 13)}</a></div>
  </div>
  <h3>{e(s['name'])} <span class="code-inline">{e(s['code'])}</span></h3>
  <p class="sub">{e(topics_line)}</p>
  {pair_note}
  <dl class="stats">
    <div><dt>Papers</dt><dd>{st['papers']}</dd></div>
    <div><dt>Questions</dt><dd>{st['questions']}</dd></div>
    <div><dt>Syllabus</dt><dd>{e(short_years(s['syllabus_years']))}</dd></div>
  </dl>
  <a class="papa" href="{e(s['papacambridge'])}" target="_blank" rel="noopener">{svg('external', 12)} Past papers on {papa_name}</a>
  <div class="foot">
    <span class="badge code">{e(s['code'])}</span>
    <span class="badge {board_cls}">{e(s['board'])}</span>
    <span class="badge {level_cls}">{e(s['level'])}</span>
    <span class="go">Open {svg('arrow', 14)}</span>
  </div>
</article>"""


CSS = """
@font-face{font-family:'Anthropic Serif';src:local('Anthropic Serif'),url('/fonts/AnthropicSerif-Regular.ttf');font-weight:400}
@font-face{font-family:'Anthropic Serif';src:url('/fonts/AnthropicSerif-SemiBold.ttf');font-weight:600}
@font-face{font-family:'Anthropic Sans';src:local('Anthropic Sans'),url('/fonts/AnthropicSans-Regular.ttf');font-weight:400}
@font-face{font-family:'Anthropic Sans';src:url('/fonts/AnthropicSans-SemiBold.ttf');font-weight:600}
@font-face{font-family:'Source Serif 4';src:url('/fonts/SourceSerif4-Variable.ttf');font-weight:200 900}
@font-face{font-family:'Atkinson Hyperlegible Next';src:url('/fonts/AtkinsonHyperlegibleNext-Variable.ttf');font-weight:200 800}
:root{--bg:#f5efe6;--surface:#fdfaf5;--surface2:#f1e9dc;--border:#e4d9c9;--text:#2c2119;--muted:#6e5b4e;
  --accent:#8a6242;--accent-h:#714e39;--soft:#efe3d3;--ok:#628a55;--okbg:rgba(98,138,85,.12);
  --serif:'Anthropic Serif','Source Serif 4',Georgia,serif;--ui:'Anthropic Sans','Atkinson Hyperlegible Next','Segoe UI',sans-serif}
@media (prefers-color-scheme:dark){:root{--bg:#1a1614;--surface:#241f1b;--surface2:#2f2823;--border:#423932;
  --text:#f2ece4;--muted:#a69789;--accent:#d49d70;--accent-h:#e3ab7e;--soft:#382d24;--ok:#78a86a;
  --okbg:rgba(120,168,106,.14)}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font-family:var(--serif);-webkit-font-smoothing:antialiased}
main{max-width:1080px;margin:0 auto;padding:40px 24px 56px}
header{display:flex;align-items:center;gap:14px;margin-bottom:6px}
.mark{width:44px;height:44px;border-radius:12px;background:var(--accent);color:var(--surface);display:grid;
  place-items:center;font-weight:600;font-size:19px;letter-spacing:-.5px;box-shadow:0 1px 2px rgba(0,0,0,.08)}
h1{font-size:28px;line-height:1.15;margin:0;letter-spacing:-.02em;font-weight:600}
.lead{font-family:var(--ui);color:var(--muted);font-size:14px;margin:4px 0 0}
.bar{display:flex;justify-content:space-between;align-items:baseline;margin:30px 0 12px;font-family:var(--ui);
  font-size:12.5px;color:var(--muted)}
.bar strong{color:var(--text)}
h2{font-size:17px;margin:0;font-weight:600;font-family:var(--serif);color:var(--text)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px}
.card{position:relative;display:flex;flex-direction:column;background:var(--surface);border:1px solid var(--border);
  border-radius:14px;padding:16px;transition:border-color .15s,box-shadow .15s,transform .15s}
.card:hover{border-color:var(--accent);box-shadow:0 6px 18px rgba(60,40,20,.10);transform:translateY(-1px)}
.card.on{border-color:color-mix(in srgb,var(--ok) 45%,var(--border))}
.cover{position:absolute;inset:0;border-radius:14px;z-index:1}
.cover:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.top{display:flex;justify-content:space-between;align-items:center}
.tile{width:38px;height:38px;border-radius:10px;display:grid;place-items:center;color:var(--accent);
  background:color-mix(in srgb,var(--accent) 12%,transparent);transition:background .15s,color .15s}
.card:hover .tile{background:var(--accent);color:var(--surface)}
.acts{display:flex;align-items:center;gap:4px;position:relative;z-index:2}
.mini{display:grid;place-items:center;width:28px;height:28px;border-radius:7px;color:var(--muted);background:none;
  border:0;cursor:pointer;text-decoration:none}
.mini:hover{background:var(--soft);color:var(--accent)}
.inline{display:inline;margin:0}
.chip{font-family:var(--ui);font-size:11px;font-weight:600;color:var(--ok);background:var(--okbg);border-radius:99px;
  padding:3px 9px;margin-right:2px}
h3{font-size:16px;margin:14px 0 0;font-weight:600;line-height:1.25;transition:color .15s}
.card:hover h3{color:var(--accent)}
.code-inline{font-family:var(--ui);font-weight:400;color:var(--muted);font-size:14px}
.sub{font-family:var(--ui);font-size:12px;color:var(--muted);margin:3px 0 0}
.pair{font-family:var(--ui);font-size:11.5px;color:var(--accent);margin:6px 0 0}
.papa{position:relative;z-index:2;align-self:flex-start;margin-top:10px;display:inline-flex;align-items:center;gap:5px;font-family:var(--ui);font-size:12px;color:var(--muted);text-decoration:none}
.papa:hover{color:var(--accent);text-decoration:underline}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:14px 0 0;padding:10px 0 0}
.stats div{background:var(--surface2);border-radius:9px;padding:8px 10px}
dt{font-family:var(--ui);font-size:10.5px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
dd{margin:2px 0 0;font-size:17px;font-weight:600;font-variant-numeric:tabular-nums;white-space:nowrap}
.foot{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:14px;padding-top:10px;
  border-top:1px solid color-mix(in srgb,var(--border) 60%,transparent)}
.badge{font-family:var(--ui);font-size:11px;font-weight:600;border:1px solid;border-radius:6px;padding:2px 8px}
.badge.code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;border-color:var(--border);
  background:var(--bg);color:var(--text)}
.brd-cie{border-color:rgba(245,158,11,.28);background:rgba(245,158,11,.10);color:#b45309}
.brd-edx{border-color:rgba(59,130,246,.28);background:rgba(59,130,246,.10);color:#1d4ed8}
.lvl-ig{border-color:rgba(14,165,233,.28);background:rgba(14,165,233,.10);color:#0369a1;font-weight:400}
.lvl-a{border-color:color-mix(in srgb,var(--accent) 30%,transparent);
  background:color-mix(in srgb,var(--accent) 10%,transparent);color:var(--accent)}
@media (prefers-color-scheme:dark){.brd-cie{color:#fcd34d}.brd-edx{color:#93c5fd}.lvl-ig{color:#7dd3fc}}
.go{margin-left:auto;font-family:var(--ui);font-size:12.5px;font-weight:600;color:var(--accent);display:inline-flex;
  align-items:center;gap:4px;opacity:.75;transition:opacity .15s,gap .15s}
.card:hover .go{opacity:1;gap:7px}
.note{margin-top:28px;border:1px solid var(--border);background:color-mix(in srgb,var(--surface) 60%,transparent);
  border-radius:12px;padding:14px 16px;font-family:var(--ui);font-size:13px;color:var(--muted);line-height:1.5}
.note b{color:var(--text)}
/* opening page */
.wait{min-height:100vh;display:grid;place-items:center;text-align:center;font-family:var(--ui);color:var(--muted)}
.spin{width:34px;height:34px;border-radius:50%;border:3px solid var(--border);border-top-color:var(--accent);
  margin:0 auto 16px;animation:sp .8s linear infinite}
@keyframes sp{to{transform:rotate(360deg)}}
.wait h1{font-family:var(--serif);color:var(--text);font-size:22px;margin-bottom:6px}
pre{text-align:left;background:var(--surface2);border-radius:10px;padding:12px;max-width:720px;overflow:auto;
  font-size:12px;color:var(--text)}
a.btn{display:inline-block;margin-top:14px;color:var(--accent);font-weight:600}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
"""


def page_home() -> str:
    cards = "".join(card(k) for k in ORDER if k in SUBJECTS)
    running = sum(1 for k in SUBJECTS if port_open(SUBJECTS[k]["port"]))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><link rel="icon" type="image/png" href="/favicon.png">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Past Paper Classifier — subjects</title>
<style>{CSS}</style></head><body><main>
<header><div class="mark">PC</div><div><h1>Past Paper Classifier</h1>
<p class="lead">Choose a subject to cut, classify and build past-paper booklets.</p></div></header>
<div class="bar"><h2>Subjects</h2><span><strong>{len(SUBJECTS)}</strong> subjects · <strong>{running}</strong> running</span></div>
<section class="grid">{cards}</section>
<p class="note"><b>Tip:</b> each subject opens in its own app with its own papers, database and booklets, so they
never mix. Use <b>All subjects</b> at the top of a subject's sidebar to come back here. The page icon on a card opens
the current official syllabus. Closing the launcher window stops everything.</p>
</main></body></html>"""


def page_opening(key: str) -> str:
    s = SUBJECTS[key]
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><link rel="icon" type="image/png" href="/favicon.png"><title>Opening {s['code']} {s['name']}</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>{CSS}</style></head><body>
<div class="wait"><div><div class="spin"></div><h1>Opening {html.escape(s['code'])} {html.escape(s['name'])}</h1>
<p id="msg">Starting the app — the first start takes a few seconds.</p><div id="err"></div>
<a class="btn" href="/">Back to subjects</a></div></div>
<script>
const go = "http://localhost:{s['port']}/";
async function poll(){{
  try {{
    const r = await fetch("/status/{key}", {{cache:"no-store"}}); const j = await r.json();
    if (j.ready) {{ location.replace(go); return; }}
    if (j.error) {{ document.querySelector(".spin").remove();
      document.getElementById("msg").textContent = "The app could not start:";
      const p = document.createElement("pre"); p.textContent = j.error; document.getElementById("err").append(p); return; }}
  }} catch (e) {{}}
  setTimeout(poll, 600);
}}
poll();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):            # keep the launcher window quiet
        pass

    def send(self, body: bytes | str, ctype="text/html; charset=utf-8", code=200, extra=None):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store" if "html" in ctype or "json" in ctype else "max-age=86400")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, url: str):
        self.send_response(303)
        self.send_header("Location", url)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        parts = [p for p in urlparse(self.path).path.split("/") if p]
        if not parts:
            return self.send(page_home())
        head, key = parts[0], (parts[1] if len(parts) > 1 else "")
        if head in ("favicon.png", "favicon.ico"):
            return self.send((HERE / "static" / "icon" / "icon-64.png").read_bytes(), "image/png")
        if head == "open" and key in SUBJECTS:
            if ready(SUBJECTS[key]["port"]):
                return self.redirect(f"http://localhost:{SUBJECTS[key]['port']}/")
            start(key)
            return self.send(page_opening(key))
        if head == "status" and key in SUBJECTS:
            body = {"ready": ready(SUBJECTS[key]["port"]), "error": failed(key)}
            return self.send(json.dumps(body), "application/json")
        if head == "syllabus" and key in SUBJECTS:
            pdf = HERE / SUBJECTS[key]["syllabus"]
            if pdf.exists():
                return self.send(pdf.read_bytes(), "application/pdf",
                                 extra={"Content-Disposition": f'inline; filename="{pdf.name}"'})
        if head == "fonts" and key and (FONTS / key).is_file() and "/" not in key and ".." not in key:
            return self.send((FONTS / key).read_bytes(), "font/ttf")
        self.send("<p>Not found. <a href='/'>Back to subjects</a></p>", code=404)

    def do_POST(self):
        parts = [p for p in urlparse(self.path).path.split("/") if p]
        if len(parts) == 2 and parts[0] == "stop" and parts[1] in SUBJECTS:
            stop(parts[1])
        self.redirect("/")


def main(open_browser: bool = True) -> int:
    url = f"http://localhost:{HUB_PORT}/"
    try:
        server = ThreadingHTTPServer(("127.0.0.1", HUB_PORT), Handler)
    except OSError:                      # already running (opened earlier): just show it
        print(f"The subject menu is already running on {url}")
        if open_browser:
            webbrowser.open(url)
        return 0
    atexit.register(stop_all)
    for sig in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, sig):
            signal.signal(getattr(signal, sig), lambda *_: (stop_all(), os._exit(0)))
    print(f"Subject menu on {url}  (close this window to stop everything)")
    if open_browser:
        threading.Timer(0.6, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_all()
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(open_browser="--no-browser" not in sys.argv))
