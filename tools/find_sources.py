"""Find where each paper you already have can really be downloaded, so QR codes point to a working link.

Papers downloaded before 2026-12-09 have no record of their source, so their QR codes fell back to the first
download template (Physics & Maths Tutor for Edexcel), even when PMT doesn't have that file. This checks each
paper in the papers folder against the series pages (British Student Room) and the templates, in the
downloader's order, and writes the first address that really returns the PDF to data/download_sources.json.

    python tools/find_sources.py                         every Edexcel subject (4CH1, 4MA1, IAL, 9CH0)
    python tools/find_sources.py --subject chem_o        one subject (Cambridge subjects work too, but are slow)
    python tools/find_sources.py --only-ms               only mark schemes (that's what the QR codes open)

Papers that already have a recorded source are skipped. Nothing is downloaded or changed except that file.
Rebuild a booklet afterwards to put the new links in its QR codes.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
EDEXCEL = ["chem_edexcel_igcse", "maths", "chem_edexcel", "chem_edexcel_linear"]


def works(session, url: str) -> bool:
    try:
        with session.get(url, timeout=30, stream=True) as r:
            return r.status_code == 200 and r.raw.read(5) == b"%PDF-"
    except Exception:
        return False


def run_subject(only_ms: bool) -> dict:
    from urllib.parse import quote
    from core import papers as P
    used = P._read_json(P.SOURCES_USED)
    src = P.load_sources()
    files = sorted(f.name for f in P.PAPERS.glob("*.pdf") if P.parse_name(f.name))
    if only_ms:
        files = [f for f in files if "_ms" in f]
    todo = [f for f in files if f not in used]
    metas = [P.parse_name(f) or {} for f in todo]
    wanted = {(m["session"], int(m["year"])) for m in metas if m.get("session")}
    series = P.series_links(src["series_pages"], wanted, log=print) if src.get("series_pages") and todo else {}
    s = P._session()
    found, nowhere = 0, []
    for i, f in enumerate(todo, 1):
        meta = P.parse_name(f) or {}
        fields = dict(file=f, year=meta.get("year", ""), file_q=quote(f))
        for fn_name, subj in (("url_fields_maths", "maths"), ("url_fields_edexcel_chem", "chem_edexcel"),
                              ("url_fields_edexcel_chem_linear", "chem_edexcel_linear"),
                              ("url_fields_edexcel_chem_igcse", "chem_edexcel_igcse")):
            if P.SUBJECT == subj:
                fields.update(getattr(P, fn_name)(meta))
        urls = [series[f]] if f in series else []
        for tpl in src.get("templates", []):
            try:
                urls.append(tpl.format(**fields))
            except (KeyError, IndexError):
                pass
        hit = next((u for u in urls if works(s, u)), None)
        if hit:
            P.remember_source(f, hit)
            found += 1
        else:
            nowhere.append(f)
        where = hit.split("/")[2] if hit else "NOT FOUND ONLINE"
        print(f"[{i}/{len(todo)}] {f}: {where}", flush=True)
    return {"papers": len(files), "already": len(files) - len(todo), "found": found, "nowhere": nowhere}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--subject", help="one subject key, e.g. chem_edexcel_igcse")
    ap.add_argument("--only-ms", action="store_true")
    ap.add_argument("--worker", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.worker:
        print("RESULT " + json.dumps(run_subject(a.only_ms)))
        return
    from core.subjects import SUBJECTS
    for key in ([a.subject] if a.subject else EDEXCEL):
        if key not in SUBJECTS:
            sys.exit(f"Unknown subject {key}")
        print(f"\n=== {SUBJECTS[key]['code']} ({key})", flush=True)
        env = dict(os.environ, CLASSIFIER_SUBJECT=key)        # each subject in its own process (config reads it once)
        p = subprocess.run([sys.executable, __file__, "--worker", key] + (["--only-ms"] if a.only_ms else []),
                           cwd=HERE, env=env, capture_output=True, text=True)
        out = p.stdout.strip().splitlines()
        for line in out:
            if not line.startswith("RESULT "):
                print("  " + line)
        res = next((json.loads(l[7:]) for l in out if l.startswith("RESULT ")), None)
        if res:
            print(f"  -> {res['found']} sources found, {res['already']} already known, "
                  f"{len(res['nowhere'])} not found online, of {res['papers']} papers")
        else:
            print(p.stderr[-2000:])


if __name__ == "__main__":
    main()
