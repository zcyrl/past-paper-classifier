"""Edexcel International AS & A Level (IAL) Chemistry (XCH11 / YCH11, 2018 spec, Units WCH11–WCH16)
paper names, PDF cover/header identification, and Physics & Maths Tutor download addresses.

Canonical file names used by the app:
    wch11_s23_qp.pdf    wch11_s23_ms.pdf    (Unit 1, June 2023)
    wch14_j25_qp.pdf    wch14_j25_ms.pdf    (Unit 4, January 2025)
    wch16_w24_qp.pdf    wch16_w24_ms.pdf    (Unit 6, October 2024)

Sessions: j = January, s = June, w = October.
Any PDF dropped into the papers folder with another name (Pearson's WCH11_01_que_20230515.pdf /
WCH14_01_rms_20230817.pdf, PMT's "June 2023 (IAL) QP.pdf", etc.) is identified automatically from its
first pages and renamed to the canonical name.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

NAME_RE = re.compile(r"^wch1([1-6])_([jsw])(\d{2})_(qp|ms)\.pdf$", re.I)
# Borrowed GCE linear papers (category "lin"): 9CH0/01 and AS 8CH0/01-02, June only, 2016-2018.
NAME_RE_LIN = re.compile(r"^(8ch0|9ch0)_([123])_(s)(\d{2})_(qp|ms)\.pdf$", re.I)
SES_WORD = {"j": "Jan", "s": "Jun", "w": "Oct"}
SES_MONTH = {"j": "January", "s": "June", "w": "October"}

UNIT_CAT = {i: f"u{i}" for i in range(1, 7)}
CAT_UNIT = {f"u{i}": i for i in range(1, 7)}

EDEXCEL_CHEM_SOURCES = {
    "series_pages": {"index": "https://britishstudentroom.com/past-papers/edexcel-ial/chemistry/"},   # British Student Room, read first
    "templates": [
        "https://pmt.physicsandmathstutor.com/download/Chemistry/A-level/Past-Papers/Edexcel-IAL/"
        "2018-spec/Unit-{unit}/{KIND}/{month}%20{year}%20(IAL)%20{KIND}.pdf",
        # Some 2019 files on PMT have a trailing space before '.pdf'
        "https://pmt.physicsandmathstutor.com/download/Chemistry/A-level/Past-Papers/Edexcel-IAL/"
        "2018-spec/Unit-{unit}/{KIND}/{month}%20{year}%20(IAL)%20{KIND}%20.pdf",
    ],
    "notes": "Templates are tried in order. {unit} = 1..6 (WCH11–WCH16), {KIND} = QP or MS, "
             "{month} = January / June / October, {year} = 2023, {file} = the app's name "
             "(wch11_s23_qp.pdf). You can also drop PDFs downloaded by hand into the papers folder - "
             "any name works, they are recognised from their cover / header pages.",
}


def canonical(unit: int, ses: str, year: int, kind: str) -> str:
    return f"wch1{unit}_{ses.lower()}{year % 100:02d}_{kind.lower()}.pdf"


def parse_name_edexcel_chem(name: str) -> dict | None:
    base = Path(name).name
    m_lin = NAME_RE_LIN.match(base)
    if m_lin:
        syl, paper, ses, yy, kind = m_lin.groups()
        year, ses = 2000 + int(yy), ses.lower()
        comp = f"{syl.upper()}/0{paper}"
        return {
            "file": base.lower(),
            "syllabus": syl.upper(),
            "session": ses,
            "year": year,
            "kind": kind.lower(),
            "paper": int(paper),
            "variant": 1,
            "component": comp,
            "code": f"{syl.upper()}/0{paper} {SES_WORD[ses]} {year}",
            "category": "lin",
        }
    m = NAME_RE.match(base)
    if not m:
        return None
    unit_s, ses, yy, kind = m.groups()
    unit = int(unit_s)
    ses = ses.lower()
    year = 2000 + int(yy)
    comp = f"WCH1{unit}"
    return {
        "file": Path(name).name.lower(),
        "syllabus": "YCH11",
        "session": ses,
        "year": year,
        "kind": kind.lower(),
        "paper": unit,
        "variant": 1,
        "component": comp,
        "code": f"{comp}/01 {SES_WORD[ses]} {year}",
        "category": UNIT_CAT[unit],
    }


def ms_name_for_edexcel_chem(qp_file: str) -> str:
    return re.sub(r"_qp\.pdf$", "_ms.pdf", qp_file, flags=re.I)


def wanted_files_edexcel_chem(years, sessions, categories):
    units = [CAT_UNIT[c] for c in categories if c in CAT_UNIT]
    out = []
    for year in years:
        for ses in sessions:
            # First assessment of the 2018 Edexcel IAL Chemistry spec was Jan 2019 (Units 1-3)
            # and Jan 2020 (Units 4-6).
            for u in units:
                if int(year) == 2019 and u >= 4:
                    continue
                for kind in ("qp", "ms"):
                    out.append(canonical(u, ses, int(year), kind))
    return out


def url_fields_edexcel_chem(meta: dict) -> dict:
    if not meta:
        return {}
    return {
        "unit": meta["paper"],
        "KIND": meta["kind"].upper(),
        "month": SES_MONTH[meta["session"]],
    }


# ---------------------------------------------------------------- identifying any-named PDFs
MONTHS = {m: i + 1 for i, m in enumerate([
    "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december",
])}


def _ses_of_month(mm: int) -> str | None:
    if mm in (1, 2, 3):
        return "j"
    if mm in (5, 6, 7, 8):
        return "s"
    if mm in (10, 11, 12):
        return "w"
    return None


def identify(path: Path) -> str | None:
    """Identify an Edexcel IAL Chemistry WCH11–WCH16 QP or MS from its cover/header text or filename."""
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

    # 1. Unit code WCH11..WCH16 in text
    m_unit = re.search(r"\bWCH1([1-6])\b", T, re.I)
    if not m_unit:
        m_unit = re.search(r"\bUnit\s+([1-6])\s*:", T, re.I)
    if not m_unit:
        m_unit = re.search(r"wch1([1-6])", name, re.I)
    if not m_unit:
        return None
    unit = int(m_unit.group(1))

    # 2. Exam series (month + year) in text
    if is_ms:
        # e.g. "Summer 2023", "January 2024", "October 2022", or Publications Code WCH11_01_2306_MS
        m_pub = re.search(r"WCH1[1-6][_\s]*01[_\s]*(?:MS[_\s]*)?(\d{2})(\d{2})", T, re.I)
        if m_pub:
            yy, mm = int(m_pub.group(1)), int(m_pub.group(2))
            ses = _ses_of_month(mm)
            if ses:
                return canonical(unit, ses, 2000 + yy, "ms")
        m_ser = re.search(r"\b(January|Summer|June|October|Autumn)\s+(20\d\d)\b", T, re.I)
        if m_ser:
            word = m_ser.group(1).lower()
            ses = {"january": "j", "summer": "s", "june": "s", "october": "w", "autumn": "w"}[word]
            return canonical(unit, ses, int(m_ser.group(2)), "ms")
    else:
        m_dt = re.search(
            r"\b\d{1,2}\s+(January|February|March|May|June|July|October|November)\s+(20\d\d)\b", T, re.I
        )
        if m_dt:
            ses = _ses_of_month(MONTHS[m_dt.group(1).lower()])
            if ses:
                return canonical(unit, ses, int(m_dt.group(2)), "qp")
        m_ser = re.search(r"\b(January|Summer|June|October|Autumn)\s+(20\d\d)\b", T, re.I)
        if m_ser:
            word = m_ser.group(1).lower()
            ses = {"january": "j", "summer": "s", "june": "s", "october": "w", "autumn": "w"}[word]
            return canonical(unit, ses, int(m_ser.group(2)), "qp")

    # 3. Fallback to Pearson / PMT filename (e.g. wch11_01_que_20230515.pdf)
    m_fn = re.search(r"(20\d\d)(\d{2})\d{2}", name)
    if m_fn:
        ses = _ses_of_month(int(m_fn.group(2)))
        if ses:
            return canonical(unit, ses, int(m_fn.group(1)), kind)
    m_pmt = re.search(r"(january|june|october)\D*(20\d\d)", name, re.I)
    if m_pmt:
        ses = {"january": "j", "june": "s", "october": "w"}[m_pmt.group(1).lower()]
        return canonical(unit, ses, int(m_pmt.group(2)), kind)
    return None


def normalise_folder_edexcel_chem(dest: Path):
    """Rename every recognisable WCH11–WCH16 PDF in the folder to the app's canonical name (cached)."""
    cache_f = dest.parent / "identify_cache.json"
    try:
        cache = json.loads(cache_f.read_text(encoding="utf-8"))
    except Exception:
        cache = {}
    changed = False
    for p in sorted(dest.rglob("*.pdf")):
        if NAME_RE.match(p.name) or NAME_RE_LIN.match(p.name):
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


def unrecognised_edexcel_chem(dest: Path) -> list:
    return [p.name for p in sorted(dest.rglob("*.pdf"))
            if not (NAME_RE.match(p.name) or NAME_RE_LIN.match(p.name))]
