"""Edexcel International GCSE Chemistry (9-1) 4CH1 paper names, identification and download addresses.

The app's own file names:  4ch1_1c_s24_qp.pdf   4ch1_2c_s24_ms.pdf   4ch1_1cr_j22_qp.pdf
    paper 1c (Paper 1, 2 h, 110 marks, also sat as Double Award 4SD0/1C) or 2c (Paper 2, 1 h 15, 70 marks,
    Chemistry-only content), + r for the "R" papers sat in some time zones,
    session j = January, s = May/June, w = November. First examined June 2019.
Any PDF dropped into the papers folder with another name (Pearson's 4ch1-1c-que-20240517.pdf, PMT's
"June 2024 QP.pdf", a browser's renamed copy ...) is identified from its cover / publications code and renamed.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

NAME_RE = re.compile(r"^4ch1_([12])c(r?)_([jsw])(\d{2})_(qp|ms)\.pdf$", re.I)
SES_WORD = {"j": "Jan", "s": "Jun", "w": "Nov"}
SES_MONTH = {"j": "January", "s": "June", "w": "November"}
FIRST_YEAR = 2019

_PMT = "https://pmt.physicsandmathstutor.com/download/Chemistry/GCSE/Past-Papers/Edexcel-IGCSE/New-Spec-Paper-{paper}/{KIND}/"
EDEXCEL_CHEM_IGCSE_SOURCES = {
    "series_pages": {"index": "https://britishstudentroom.com/past-papers/edexcel-igcse/chemistry/"},   # British Student Room, read first
    "templates": [
        _PMT + "{month}%20{year}{r}%20{KIND}.pdf",
        # some 2019-2022 files on PMT have a space before .pdf ("June 2019 QP .pdf")
        _PMT + "{month}%20{year}{r}%20{KIND}%20.pdf",
    ],
    "notes": "Templates are tried in order. {paper} = 1 or 2, {KIND} = QP or MS, {month} = January / June / November, "
             "{year} = 2024, {r} = %20(R) for R papers (empty otherwise), {file} = the app's name "
             "(4ch1_1c_s24_qp.pdf). You can also drop PDFs downloaded by hand into the papers folder - any name "
             "works, they are recognised from their cover page.",
}


def canonical(paper: int, r: bool, ses: str, year: int, kind: str) -> str:
    return f"4ch1_{int(paper)}c{'r' if r else ''}_{ses.lower()}{int(year) % 100:02d}_{kind.lower()}.pdf"


def parse_name_edexcel_chem_igcse(name: str) -> dict | None:
    m = NAME_RE.match(Path(name).name)
    if not m:
        return None
    paper, r, ses, yy, kind = m.groups()
    ses = ses.lower()
    year = 2000 + int(yy)
    comp = f"{paper}C" + ("R" if r else "")
    return {
        "file": Path(name).name.lower(),
        "syllabus": "4CH1",
        "session": ses,
        "year": year,
        "kind": kind.lower(),
        "paper": int(paper),
        "variant": 1 if r else 0,
        "component": comp,
        "code": f"4CH1/{comp} {SES_WORD[ses]} {year}",
        "category": f"p{paper}",
    }


def ms_name_for_edexcel_chem_igcse(qp_file: str) -> str:
    return re.sub(r"_qp\.pdf$", "_ms.pdf", qp_file, flags=re.I)


def _series_exists(year: int, ses: str) -> bool:
    """Series 4CH1 has been sat in: June every year from 2019, January 2020-2023, November 2020 onwards
    (2020, 2021, 2023, 2024, 2025 are on British Student Room; a series with no papers just downloads nothing)."""
    if year < FIRST_YEAR:
        return False
    if ses == "j":
        return 2020 <= year <= 2023
    if ses == "w":
        return year >= 2020
    return True


def wanted_files_edexcel_chem_igcse(years, sessions, categories):
    out = []
    for year in years:
        y = int(year)
        for ses in sessions:
            if not _series_exists(y, ses):
                continue
            for cat in categories:
                m = re.fullmatch(r"p([12])", str(cat))
                if not m:
                    continue
                for r in (False, True):
                    for kind in ("qp", "ms"):
                        out.append(canonical(int(m.group(1)), r, ses, y, kind))
    return out


def url_fields_edexcel_chem_igcse(meta: dict) -> dict:
    if not meta:
        return {}
    return {"paper": meta["paper"], "KIND": meta["kind"].upper(), "month": SES_MONTH[meta["session"]],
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


_SES_WORDS = {"summer": "s", "june": "s", "may": "s", "january": "j", "november": "w", "october": "w"}


def identify(path: Path) -> str | None:
    """Work out the app name of a 4CH1 question paper / mark scheme from its content (or its file name)."""
    import pymupdf
    try:
        with pymupdf.open(str(path)) as doc:
            txt = " ".join(doc[i].get_text() for i in range(min(3, len(doc))))
            tail = doc[-1].get_text() if len(doc) > 3 else ""
    except Exception:
        return None
    T = " ".join(txt.split())
    head = T[:2500].lower()
    name = path.name.lower()
    if "4ch1" not in T.lower() and "4ch1" not in name and "chemistry" not in head:
        return None
    is_ms = ("mark scheme" in head or "-rms-" in name or "_rms_" in name
             or re.search(r"\bms\b", name) is not None)

    # file-name hints: PMT "January 2022 (R) QP.pdf", Pearson "4ch1-2cr-que-20220113.pdf"
    fn_date = re.search(r"(january|june|may|november|october)\s*(20\d\d)", name)
    fn_pearson = re.search(r"4ch1[-_ ]?([12])c(r?)[-_ ]?(?:que|rms|ms)[-_ ]?(20\d\d)(\d\d)", name)

    if is_ms:
        # Publications Code 4CH1_1C_2406_MS  /  4CH1_2CR_2201_MS
        whole = T + " " + " ".join(tail.split())
        m = re.search(r"4CH1[_\s]*([12])\s*C\s*(R?)[_\s]*(?:MS[_\s]*)?(\d{2})(\d{2})", whole, re.I)
        if m:
            ses = _ses_of_month(int(m.group(4)))
            if ses:
                return canonical(int(m.group(1)), bool(m.group(2)), ses, 2000 + int(m.group(3)), "ms")
        m = re.search(r"Paper\s*([12])\s*C\s*(R?)\b", T, re.I)
        s = re.search(r"\b(Summer|January|November|June)\s+(20\d\d)", T, re.I)
        if m and s:
            return canonical(int(m.group(1)), bool(m.group(2)), _SES_WORDS[s.group(1).lower()], int(s.group(2)), "ms")
    else:
        m = (re.search(r"4CH1\s*/\s*([12])\s*C\s*(R?)\b", T, re.I)
             or re.search(r"PAPER:?\s*([12])\s*C\s*(R?)\b", T, re.I))
        if m:
            paper, r = int(m.group(1)), bool(m.group(2))
            d = re.search(r"\b\d{1,2}\s+(January|February|March|May|June|July|October|November)\s+(20\d\d)", T, re.I)
            if d:
                ses = _ses_of_month(MONTHS[d.group(1).lower()])
                if ses:
                    return canonical(paper, r, ses, int(d.group(2)), "qp")
            if fn_date:                     # R papers print no date on the cover
                return canonical(paper, r, _SES_WORDS[fn_date.group(1)], int(fn_date.group(2)), "qp")
            if fn_pearson:
                ses = _ses_of_month(int(fn_pearson.group(4)))
                if ses:
                    return canonical(paper, r, ses, int(fn_pearson.group(3)), "qp")
    if fn_pearson:
        ses = _ses_of_month(int(fn_pearson.group(4)))
        if ses:
            return canonical(int(fn_pearson.group(1)), bool(fn_pearson.group(2)), ses, int(fn_pearson.group(3)),
                             "ms" if is_ms else "qp")
    return None


def normalise_folder_edexcel_chem_igcse(dest: Path):
    """Rename every recognisable 4CH1 PDF in the folder to the app's own name (once; results are cached)."""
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


def unrecognised_edexcel_chem_igcse(dest: Path) -> list:
    return [p.name for p in sorted(dest.rglob("*.pdf")) if not NAME_RE.match(p.name)]
