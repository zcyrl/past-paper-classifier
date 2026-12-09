"""Edexcel GCE A-Level (9CH0) & AS-Level (8CH0) Chemistry (2015 Linear Specification)
paper names, PDF cover/header identification, and Physics & Maths Tutor download addresses.

Canonical file names used by the app:
    9ch0_1_s23_qp.pdf    9ch0_1_s23_ms.pdf    (A-Level Paper 1, June 2023)
    9ch0_2_s23_qp.pdf    9ch0_2_s23_ms.pdf    (A-Level Paper 2, June 2023)
    9ch0_3_s23_qp.pdf    9ch0_3_s23_ms.pdf    (A-Level Paper 3, June 2023)
    8ch0_1_s23_qp.pdf    8ch0_1_s23_ms.pdf    (AS-Level Paper 1, June 2023)
    8ch0_2_s23_qp.pdf    8ch0_2_s23_ms.pdf    (AS-Level Paper 2, June 2023)

Any PDF dropped into the papers folder with another name (Pearson's 9CH0_01_que_20230612.pdf /
9CH0_01_rms_20230817.pdf, PMT's "June 2023 QP - Paper 1 Edexcel Chemistry A-level.pdf", etc.) is
identified automatically from its first pages and renamed to the canonical name.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

NAME_RE = re.compile(r"^(9ch0|8ch0)_([123])_([sw])(\d{2})_(qp|ms)\.pdf$", re.I)

CAT_TO_SPEC = {
    "p1": ("9ch0", 1),
    "p2": ("9ch0", 2),
    "p3": ("9ch0", 3),
    "as1": ("8ch0", 1),
    "as2": ("8ch0", 2),
}
SPEC_TO_CAT = {v: k for k, v in CAT_TO_SPEC.items()}

EDEXCEL_CHEM_LINEAR_SOURCES = {
    "templates": [
        "https://pmt.physicsandmathstutor.com/download/Chemistry/A-level/Past-Papers/Edexcel/"
        "{folder}/June%20{year}%20{KIND}%20-%20Paper%20{paper}%20Edexcel%20Chemistry%20{lvl}.pdf",
        # 2018 files on PMT used capitalised 'A-Level' / 'AS-Level'
        "https://pmt.physicsandmathstutor.com/download/Chemistry/A-level/Past-Papers/Edexcel/"
        "{folder}/June%20{year}%20{KIND}%20-%20Paper%20{paper}%20Edexcel%20Chemistry%20{lvl_cap}.pdf",
    ],
    "notes": "Templates are tried in order. {folder} = Paper-1/2/3 or AS-Paper-1/2, {KIND} = QP or MS, "
             "{paper} = 1/2/3, {lvl} = A-level or AS-level, {year} = 2023, {file} = 9ch0_1_s23_qp.pdf. "
             "You can also drop PDFs downloaded by hand into the papers folder - any name works, they are "
             "recognised from their cover / header pages.",
}


def canonical(qual: str, paper: int, ses: str, year: int, kind: str) -> str:
    return f"{qual.lower()}_{int(paper)}_{ses.lower()}{int(year) % 100:02d}_{kind.lower()}.pdf"


def parse_name_edexcel_chem_linear(name: str) -> dict | None:
    m = NAME_RE.match(Path(name).name)
    if not m:
        return None
    qual, p_s, ses, yy, kind = m.groups()
    qual = qual.lower()
    paper = int(p_s)
    cat = SPEC_TO_CAT.get((qual, paper))
    if not cat:
        return None
    ses = "s"  # Linear GCE papers (incl. Oct 2020/2021) map cleanly to the annual linear session
    year = 2000 + int(yy)
    comp = f"{qual.upper()}/0{paper}"
    return {
        "file": Path(name).name.lower(),
        "syllabus": "9CH0",
        "session": ses,
        "year": year,
        "kind": kind.lower(),
        "paper": paper,
        "variant": 1,
        "component": comp,
        "code": f"{comp} Jun {year}",
        "qual": qual.upper(),
        "category": cat,
    }


def ms_name_for_edexcel_chem_linear(qp_file: str) -> str:
    return re.sub(r"_qp\.pdf$", "_ms.pdf", qp_file, flags=re.I)


def wanted_files_edexcel_chem_linear(years, sessions, categories):
    if not sessions:
        return []
    out = []
    for year in years:
        y = int(year)
        for cat in categories:
            spec = CAT_TO_SPEC.get(cat)
            if not spec:
                continue
            qual, paper = spec
            # 9CH0 first examined in June 2017; 8CH0 first examined in June 2016
            if qual == "9ch0" and y < 2017:
                continue
            if qual == "8ch0" and y < 2016:
                continue
            for kind in ("qp", "ms"):
                out.append(canonical(qual, paper, "s", y, kind))
    return out


def url_fields_edexcel_chem_linear(meta: dict) -> dict:
    if not meta:
        return {}
    is_as = meta.get("qual", "").upper() == "8CH0" or str(meta.get("category", "")).startswith("as")
    p = meta["paper"]
    return {
        "folder": f"AS-Paper-{p}" if is_as else f"Paper-{p}",
        "paper": p,
        "KIND": meta["kind"].upper(),
        "lvl": "AS-level" if is_as else "A-level",
        "lvl_cap": "AS-Level" if is_as else "A-Level",
    }


# ---------------------------------------------------------------- identifying any-named PDFs
def identify(path: Path) -> str | None:
    """Identify an Edexcel Linear Chemistry 9CH0/8CH0 QP or MS from its cover/header text or filename."""
    import pymupdf
    try:
        with pymupdf.open(str(path)) as doc:
            txt = " ".join(doc[i].get_text() for i in range(min(3, len(doc))))
    except Exception:
        return None
    T = " ".join(txt.split())
    head = T[:2500].lower()
    name = path.name.lower()
    is_ms = ("mark scheme" in head or "_rms_" in name or "-rms-" in name
             or re.search(r"\bms\b", name) is not None)
    kind = "ms" if is_ms else "qp"

    # 1. Qualification code + paper number: "9CH0/01", "(9CH0) Paper 01", "8CH0/02"
    m = (re.search(r"\b(9CH0|8CH0)\s*/\s*0?([123])\b", T, re.I)
         or re.search(r"\b(9CH0|8CH0)\b.{0,40}?\bPaper\s*0?([123])\b", T, re.I)
         or re.search(r"\b(9ch0|8ch0)[-_ ]?0?([123])\b", name, re.I))
    if not m:
        return None
    qual, paper = m.group(1).lower(), int(m.group(2))
    if (qual, paper) not in SPEC_TO_CAT:
        return None

    # 2. Year from cover date / series header / publications code / filename
    m_yr = (re.search(r"\b(?:Summer|June|May|October|Autumn|November)\s+(20\d\d)\b", T, re.I)
            or re.search(r"\b\d{1,2}\s+(?:May|June|October|November)\s+(20\d\d)\b", T, re.I)
            or re.search(r"(?:9CH0|8CH0)[_\s]*0?[123][_\s]*(?:MS[_\s]*)?(\d{2})(?:06|10|11)", T, re.I)
            or re.search(r"(20\d\d)", name))
    if not m_yr:
        return None
    yr_raw = int(m_yr.group(1))
    year = 2000 + yr_raw if yr_raw < 100 else yr_raw
    return canonical(qual, paper, "s", year, kind)


def normalise_folder_edexcel_chem_linear(dest: Path):
    """Rename every recognisable 9CH0/8CH0 PDF in the folder to the app's canonical name (cached)."""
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
            continue
        try:
            p.rename(target)
        except OSError:
            pass
    if changed:
        try:
            cache_f.write_text(json.dumps(cache, indent=1), encoding="utf-8")
        except OSError:
            pass


def unrecognised_edexcel_chem_linear(dest: Path) -> list:
    return [p.name for p in sorted(dest.rglob("*.pdf")) if not NAME_RE.match(p.name)]
