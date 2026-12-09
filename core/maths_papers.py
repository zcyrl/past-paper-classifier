"""Edexcel International GCSE Maths A (4MA1) paper names, identification and download addresses.

The app's own file names:  4ma1_1h_s23_qp.pdf   4ma1_2hr_j21_ms.pdf   4ma1_1f_s23_qp.pdf
    paper 1h / 2h (Higher) or 1f / 2f (Foundation), + r for the "R" papers sat in Asia,
    session j = January, s = May/June, w = November.
Any PDF dropped into the papers folder with another name (Pearson's 4ma1-1h-que-20230520.pdf,
PMT's "June 2023 (R) QP.pdf", a browser's renamed copy ...) is identified from its cover / publication
code and renamed automatically.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

NAME_RE = re.compile(r"^4ma1_([12])([fh])(r?)_([jsw])(\d{2})_(qp|ms)\.pdf$", re.I)
SES_WORD = {"j": "Jan", "s": "Jun", "w": "Nov"}
SES_MONTH = {"j": "January", "s": "June", "w": "November"}

MATHS_SOURCES = {
    "series_pages": {"index": "https://britishstudentroom.com/past-papers/edexcel-igcse/mathematics-a/"},   # British Student Room, read first
    "templates": [
        "https://pmt.physicsandmathstutor.com/download/Maths/GCSE/Past-Papers/Edexcel-IGCSE-A/"
        "Paper-{paper}/{KIND}/{month}%20{year}{r}%20{KIND}.pdf",
    ],
    "notes": "Templates are tried in order. {paper} = 1H, 2H, 1F or 2F, {KIND} = QP or MS, {month} = January / June / "
             "November, {year} = 2023, {r} = %20(R) for R papers (empty otherwise), {file} = the app's name "
             "(4ma1_1h_s23_qp.pdf). You can also drop PDFs downloaded by hand into the papers folder - any name "
             "works, they are recognised from their first page.",
}


def parse_name_maths(name: str) -> dict | None:
    m = NAME_RE.match(Path(name).name)
    if not m:
        return None
    paper, tier, r, ses, yy, kind = m.groups()
    ses, tier = ses.lower(), tier.upper()
    year = 2000 + int(yy)
    comp = f"{paper}{tier}" + ("R" if r else "")
    return {
        "file": Path(name).name.lower(),
        "syllabus": "4MA1",
        "session": ses,
        "year": year,
        "kind": kind.lower(),
        "paper": int(paper),
        "variant": 1 if r else 0,
        "component": comp,
        "code": f"4MA1/{comp} {SES_WORD[ses]} {year}",
        "tier": tier,
        "category": "theory" if tier == "H" else "foundation",      # theory = Higher (kept for older libraries)
    }


def canonical(paper: int, r: bool, ses: str, year: int, kind: str, tier: str = "h") -> str:
    return f"4ma1_{paper}{tier.lower()}{'r' if r else ''}_{ses}{year % 100:02d}_{kind}.pdf"


def ms_name_for_maths(qp_file: str) -> str:
    return re.sub(r"_qp\.pdf$", "_ms.pdf", qp_file, flags=re.I)


def wanted_files_maths(years, sessions, papers=("1h", "2h")):
    out = []
    for year in years:
        for ses in sessions:
            for p in papers:
                for r in (False, True):
                    for kind in ("qp", "ms"):
                        out.append(canonical(int(p[0]), r, ses, year, kind, p[1]))
    return out


def url_fields_maths(meta: dict) -> dict:
    if not meta:
        return {}
    return {"paper": f"{meta['paper']}{meta.get('tier', 'H')}", "KIND": meta["kind"].upper(), "month": SES_MONTH[meta["session"]],
            "r": "%20(R)" if meta["variant"] else ""}


# ---------------------------------------------------------------- identifying any-named PDFs
MONTHS = {m: i + 1 for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july",
                                          "august", "september", "october", "november", "december"])}


def _ses_of_month(mm: int) -> str | None:
    if mm in (1, 2, 3):
        return "j"
    if mm in (5, 6, 7, 8):
        return "s"
    if mm in (10, 11, 12):
        return "w"
    return None


def identify(path: Path) -> str | None:
    """Work out the app name of a 4MA1 question paper / mark scheme from its content (or its file name)."""
    import pymupdf
    try:
        with pymupdf.open(str(path)) as doc:
            txt = " ".join(doc[i].get_text() for i in range(min(4, len(doc))))
    except Exception:
        return None
    T = " ".join(txt.split())
    head = T[:2500].lower()
    name = path.name.lower()
    is_ms = "mark scheme" in head or "-rms-" in name or re.search(r"\bms\b", name) is not None
    if is_ms:
        # Publications Code 4MA1_1H_2306_MS  /  4MA1_1HR_MS_2311
        m = re.search(r"4MA1[_\s]*([12])\s*([FH])\s*(R?)[_\s]*(?:MS[_\s]*)?(\d{2})(\d{2})", T, re.I)
        if m:
            paper, tier, r, yy, mm = int(m.group(1)), m.group(2), bool(m.group(3)), int(m.group(4)), int(m.group(5))
            ses = _ses_of_month(mm)
            if ses:
                return canonical(paper, r, ses, 2000 + yy, "ms", tier)
        m = re.search(r"Paper\s*([12])\s*([FH])\s*(R?)\b", T, re.I)
        s = re.search(r"(Summer|January|November|June)\s+(20\d\d)", T, re.I)
        if m and s:
            ses = {"summer": "s", "june": "s", "january": "j", "november": "w"}[s.group(1).lower()]
            return canonical(int(m.group(1)), bool(m.group(3)), ses, int(s.group(2)), "ms", m.group(2))
    else:
        m = (re.search(r"4MA1\s*/\s*([12])\s*([FH])\s*(R?)", T, re.I)
             or re.search(r"PAPER:?\s*([12])\s*([FH])\s*(R?)\b", T, re.I))
        d = re.search(r"\b\d{1,2}\s+(January|February|March|May|June|July|October|November)\s+(20\d\d)", T, re.I)
        if m and d:
            ses = _ses_of_month(MONTHS[d.group(1).lower()])
            if ses:
                return canonical(int(m.group(1)), bool(m.group(3)), ses, int(d.group(2)), "qp", m.group(2))
    # fall back to the file name: 4ma1-1h-que-20230520 / June 2023 (R) QP
    m = re.search(r"4ma1[-_ ]?([12])([fh])(r?)[-_ ]?que[-_ ]?(20\d\d)(\d\d)", name)
    if m:
        ses = _ses_of_month(int(m.group(5)))
        if ses:
            return canonical(int(m.group(1)), bool(m.group(3)), ses, int(m.group(4)), "qp", m.group(2))
    return None


def normalise_folder_maths(dest: Path):
    """Rename every recognisable 4MA1 PDF in the folder to the app's own name (once; results are cached)."""
    cache_f = dest.parent / "identify_cache.json"
    try:
        cache = json.loads(cache_f.read_text(encoding="utf-8"))
    except Exception:
        cache = {}
    changed = False
    for p in sorted(dest.rglob("*.pdf")):
        if NAME_RE.match(p.name):
            if p.name != p.name.lower():
                p.rename(p.with_name(p.name.lower()))
            continue
        key = f"{p.name}|{p.stat().st_size}"
        if key in cache and cache[key] is None:
            continue
        new = cache.get(key) or identify(p)
        cache[key] = new
        changed = True
        if not new:
            continue
        target = p.with_name(new)
        if target.exists():
            continue                      # already have this paper
        try:
            p.rename(target)
        except OSError:
            pass
    if changed:
        try:
            cache_f.write_text(json.dumps(cache, indent=1), encoding="utf-8")
        except OSError:
            pass


def unrecognised_maths(dest: Path) -> list:
    return [p.name for p in sorted(dest.rglob("*.pdf")) if not NAME_RE.match(p.name)]
