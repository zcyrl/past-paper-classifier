"""Edexcel International GCSE Chemistry (Modular) 4XCH1 paper names, identification and download addresses.

Two units, June and November only, first examined June 2025:
    Unit 1  4WCH1/1C   Principles / Inorganic / Physical / Organic — Part 1
    Unit 2  4WCH2/1C   Principles / Inorganic / Physical / Organic — Part 2

The app's own file names:
    4wch1_s25_qp.pdf   4wch1_w25_ms.pdf          (Unit 1, June / November 2025)

Borrowed linear papers (category "lin"): the modular content is the same chemistry as the linear 4CH1
qualification, grouped differently. There are almost no 4XCH1 papers yet, so 4CH1 papers are copied into this
subject's papers folder and used as a question source. They keep their own names:
    4ch1_1c_s24_qp.pdf   4ch1_2c_s24_ms.pdf
Any PDF dropped into the papers folder with another name is identified from its cover/header pages and renamed.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .edexcel_chem_igcse_papers import (  # noqa: F401  (shared 4CH1 identification and series rules)
    NAME_RE as NAME_RE_LIN,
    MONTHS,
    _SES_WORDS,
    _series_exists,
    _ses_of_month,
    canonical as canonical_linear,
    identify as identify_linear,
)

NAME_RE_UNIT = re.compile(r"^4wch([12])_([sw])(\d{2})_(qp|ms)\.pdf$", re.I)
SES_WORD = {"s": "Jun", "w": "Nov"}
SES_MONTH = {"s": "June", "w": "November"}
FIRST_YEAR = 2025

UNIT_CAT = {1: "u1", 2: "u2"}
CAT_UNIT = {"u1": 1, "u2": 2}

EDEXCEL_CHEM_IGCSE_MODULAR_SOURCES = {
    "series_pages": {"index": "https://britishstudentroom.com/past-papers/edexcel-igcse/chemistry/"},
    # Pearson publishes the modular papers under the 4WCH1 / 4WCH2 codes. There is no stable Physics & Maths
    # Tutor folder for them yet, so the series page is the source; drop PDFs in by hand if it changes.
    "templates": [],
    "notes": "The modular qualification was first examined in June 2025, so only 2025+ papers exist. The series "
             "page (British Student Room) is read first. Any PDF dropped into the papers folder is recognised "
             "from its cover: 4WCH1/4WCH2 unit papers, or 4CH1 linear papers used as a question source.",
}


def canonical(unit: int, ses: str, year: int, kind: str) -> str:
    return f"4wch{int(unit)}_{ses.lower()}{int(year) % 100:02d}_{kind.lower()}.pdf"


def parse_name_edexcel_chem_igcse_modular(name: str) -> dict | None:
    """4wch1_s25_qp.pdf (own unit paper) or 4ch1_1c_s24_qp.pdf (borrowed linear paper)."""
    base = Path(name).name
    m = NAME_RE_UNIT.match(base)
    if m:
        unit, ses, yy, kind = m.groups()
        unit, ses, year = int(unit), ses.lower(), 2000 + int(yy)
        comp = f"U{unit}"
        return {
            "file": base.lower(),
            "syllabus": "4XCH1",
            "session": ses,
            "year": year,
            "kind": kind.lower(),
            "paper": unit,
            "variant": 1,
            "component": comp,
            "code": f"4XCH1/1C {SES_WORD[ses]} {year}",
            "category": UNIT_CAT[unit],
        }
    m = NAME_RE_LIN.match(base)
    if m:
        paper, r, ses, yy, kind = m.groups()
        paper, ses, year = int(paper), ses.lower(), 2000 + int(yy)
        comp = f"{paper}C" + ("R" if r else "")
        return {
            "file": base.lower(),
            "syllabus": "4CH1",
            "session": ses,
            "year": year,
            "kind": kind.lower(),
            "paper": paper,
            "variant": 1 if r else 0,
            "component": comp,
            "code": f"4CH1/{comp} {SES_WORD.get(ses, SES_WORD['s'])} {year}",
            "category": "lin",
        }
    return None


def ms_name_for_edexcel_chem_igcse_modular(qp_file: str) -> str:
    return re.sub(r"_qp\.pdf$", "_ms.pdf", qp_file, flags=re.I)


def wanted_files_edexcel_chem_igcse_modular(years, sessions, categories):
    out = []
    for year in years:
        y = int(year)
        for cat in categories:
            if cat in CAT_UNIT:
                if y < FIRST_YEAR:
                    continue
                for ses in sessions:
                    if ses not in ("s", "w"):
                        continue
                    for kind in ("qp", "ms"):
                        out.append(canonical(CAT_UNIT[cat], ses, y, kind))
            elif cat == "lin":
                for ses in sessions:
                    if not _series_exists(y, ses):
                        continue
                    for paper in (1, 2):
                        for kind in ("qp", "ms"):
                            out.append(canonical_linear(paper, False, ses, y, kind))
    return out


def url_fields_edexcel_chem_igcse_modular(meta: dict) -> dict:
    if not meta:
        return {}
    return {
        "unit": meta.get("paper", ""),
        "paper": meta.get("paper", ""),
        "KIND": meta.get("kind", "qp").upper(),
        "month": SES_MONTH.get(meta.get("session"), ""),
        "r": "%20(R)" if meta.get("variant") else "",
    }


# ---------------------------------------------------------------- identifying any-named PDFs
_UNIT_TEXT = re.compile(r"\b4WCH([12])\b", re.I)


def identify(path: Path) -> str | None:
    """Work out the app name of a 4XCH1 unit paper, or of a borrowed 4CH1 paper."""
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

    m_unit = _UNIT_TEXT.search(T)
    if m_unit:
        unit = int(m_unit.group(1))
        # Publications Code 4WCH1_1C_2506_MS  /  "Summer 2025"
        m_pub = re.search(r"4WCH[12][_\s]*1C[_\s]*(?:MS[_\s]*)?(\d{2})(\d{2})", T, re.I)
        if m_pub:
            ses = _ses_of_month(int(m_pub.group(2)))
            if ses in ("s", "w"):
                return canonical(unit, ses, 2000 + int(m_pub.group(1)), kind)
        m_ser = re.search(r"\b(Summer|June|November)\s+(20\d\d)\b", T, re.I)
        if m_ser:
            ses = {"summer": "s", "june": "s", "november": "w"}[m_ser.group(1).lower()]
            return canonical(unit, ses, int(m_ser.group(2)), kind)
        m_fn = re.search(r"(20\d\d)(\d{2})\d{2}", name)
        if m_fn:
            ses = _ses_of_month(int(m_fn.group(2)))
            if ses in ("s", "w"):
                return canonical(unit, ses, int(m_fn.group(1)), kind)
        m_pmt = re.search(r"(june|november)\D*(20\d\d)", name, re.I)
        if m_pmt:
            return canonical(unit, "s" if m_pmt.group(1).lower() == "june" else "w",
                             int(m_pmt.group(2)), kind)
        return None
    return identify_linear(path)          # a 4CH1 linear paper (category "lin")


def normalise_folder_edexcel_chem_igcse_modular(dest: Path):
    """Rename every recognisable 4XCH1 / 4CH1 PDF in the folder to the app's own name (cached)."""
    cache_f = dest.parent / "identify_cache.json"
    try:
        cache = json.loads(cache_f.read_text(encoding="utf-8"))
    except Exception:
        cache = {}
    changed = False
    for p in sorted(dest.rglob("*.pdf")):
        if NAME_RE_UNIT.match(p.name) or NAME_RE_LIN.match(p.name):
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


def unrecognised_edexcel_chem_igcse_modular(dest: Path) -> list:
    return [p.name for p in sorted(dest.rglob("*.pdf"))
            if not (NAME_RE_UNIT.match(p.name) or NAME_RE_LIN.match(p.name))]
