"""Official Cambridge (& Edexcel) grade threshold downloader, parser, SQLite cache, and hardness scorer.

Cambridge publishes a Grade Thresholds PDF (`<syllabus>_<ses><yy>_gt.pdf`, e.g. `9700_s24_gt.pdf`) for every
exam series listing the exact raw mark needed for each grade on every individual paper component (11, 12, 13,
21, 22, 23, 41, 42, 43, 61, 62, 63 ...). A significantly lower threshold on a component means examiners found
that paper harder for candidates than peer variants/sessions; a higher threshold means it was more accessible.

This module:
  1. Downloads missing `*_gt.pdf` files from PapaCambridge, BestExamHelp, and configured fallback mirrors,
     caching raw PDFs in `data/thresholds/` (any manually dropped GT PDFs in `data/thresholds/` or `data/papers/`
     are also picked up automatically).
  2. Parses every Cambridge GT layout (2010-2026: A-G, A-E, A/C/E/F, Core `--` / `N/A`, overall A* options)
     and Edexcel 4MA1 grade boundaries (with built-in official 4MA1 historical data + Pearson PDF parser).
  3. Stores parsed component thresholds in SQLite (`thresholds` table in `classifier.db`).
  4. Computes an era-aware `hardness` score in [0, 1] per (year, session, component) that blends:
       - global low-threshold score across the subject's paper category (lower threshold -> harder), and
       - same-year / rolling-era peer drop (how much tougher this variant was than peer variants of the same
         era, preventing COVID-era 2021 grading shifts from drowning out genuinely brutal 2023-2025 papers).
"""
from __future__ import annotations

import datetime as dt
import math
import re
import statistics
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

from . import db
from .config import (
    CATEGORY_PAPERS,
    CIE_COMPONENTS,
    DATA,
    PAPERS,
    SESSION_CODES,
    SUBJECT,
    SYLLABUS,
)
from .papers import category_of, load_sources

THRESHOLDS_DIR = DATA / "thresholds"
THRESHOLDS_DIR.mkdir(parents=True, exist_ok=True)

GT_NAME_RE = re.compile(r"^(\d{4})_([msw])(\d{2})_gt\.pdf$", re.I)

# BestExamHelp verified mirror slugs for all 7 Cambridge subjects (covers files occasionally missing on PapaCambridge)
BESTEXAMHELP_SLUGS = {
    "physics": "cambridge-igcse/physics-0625",
    "chem_o": "cambridge-igcse/chemistry-0620",
    "bio_o": "cambridge-igcse/biology-0610",
    "maths_cie": "cambridge-igcse/mathematics-0580",
    "bio_a": "cambridge-international-a-level/biology-9700",
    "chem_a": "cambridge-international-a-level/chemistry-9701",
    "psych_a": "cambridge-international-a-level/psychology-9990",
}

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "application/pdf,*/*",
}

# Verified official Pearson Edexcel 4MA1 (9-1) International GCSE Maths A overall boundaries (out of 200).
# Stored as (year, session, is_r, tier) -> (max_mark, g9_or_5, g8_or_4, g7_or_3, g6_or_2, g5_or_1, g4_or_none)
# Higher: (200, G9, G8, G7, G6, G5, G4); Foundation: (200, G5, G4, G3, G2, G1, None)
EDEXCEL_4MA1_OFFICIAL: dict[tuple[int, str, bool, str], tuple] = {
    # 2018
    (2018, "s", False, "H"): (200, 159, 130, 102, 79, 57, 35),
    (2018, "s", True, "H"):  (200, 161, 132, 103, 80, 58, 36),
    (2018, "s", False, "F"): (200, 150, 121, 90, 60, 30, None),
    (2018, "s", True, "F"):  (200, 151, 122, 91, 61, 31, None),
    # 2019
    (2019, "j", False, "H"): (200, 162, 133, 104, 82, 60, 38),
    (2019, "j", True, "H"):  (200, 156, 128, 100, 78, 57, 36),
    (2019, "s", False, "H"): (200, 167, 139, 111, 87, 63, 40),
    (2019, "s", True, "H"):  (200, 159, 131, 104, 81, 59, 37),
    (2019, "j", False, "F"): (200, 152, 123, 92, 61, 31, None),
    (2019, "s", False, "F"): (200, 154, 125, 93, 62, 31, None),
    # 2020
    (2020, "j", False, "H"): (200, 164, 135, 107, 84, 61, 38),
    (2020, "j", True, "H"):  (200, 159, 131, 103, 81, 59, 37),
    (2020, "w", False, "H"): (200, 156, 127, 99, 77, 55, 33),
    (2020, "w", True, "H"):  (200, 153, 125, 97, 75, 54, 33),
    (2020, "j", False, "F"): (200, 151, 122, 91, 60, 30, None),
    (2020, "w", False, "F"): (200, 146, 118, 88, 58, 28, None),
    # 2021
    (2021, "j", False, "H"): (200, 149, 120, 91, 70, 50, 30),
    (2021, "j", True, "H"):  (200, 145, 117, 89, 68, 48, 28),
    (2021, "w", False, "H"): (200, 143, 116, 89, 68, 48, 28),
    (2021, "w", True, "H"):  (200, 141, 114, 87, 67, 47, 27),
    (2021, "j", False, "F"): (200, 141, 114, 84, 54, 24, None),
    (2021, "w", False, "F"): (200, 138, 111, 82, 53, 24, None),
    # 2022
    (2022, "j", False, "H"): (200, 138, 113, 89, 67, 46, 25),
    (2022, "j", True, "H"):  (200, 139, 114, 90, 68, 47, 26),
    (2022, "s", False, "H"): (200, 152, 124, 96, 74, 53, 32),
    (2022, "s", True, "H"):  (200, 149, 122, 95, 73, 52, 31),
    (2022, "j", False, "F"): (200, 137, 110, 81, 52, 23, None),
    (2022, "s", False, "F"): (200, 144, 118, 86, 55, 24, None),
    # 2023
    (2023, "j", False, "H"): (200, 142, 117, 92, 69, 47, 25),
    (2023, "j", True, "H"):  (200, 147, 121, 95, 72, 50, 28),
    (2023, "s", False, "H"): (200, 152, 123, 95, 75, 55, 35),
    (2023, "s", True, "H"):  (200, 157, 128, 99, 77, 56, 35),
    (2023, "w", False, "H"): (200, 156, 129, 102, 80, 58, 36),
    (2023, "w", True, "H"):  (200, 154, 127, 100, 78, 56, 34),
    (2023, "j", False, "F"): (200, 141, 115, 84, 53, 22, None),
    (2023, "s", False, "F"): (200, 145, 119, 87, 55, 23, None),
    (2023, "w", False, "F"): (200, 147, 121, 88, 55, 22, None),
    # 2024
    (2024, "s", False, "H"): (200, 163, 135, 107, 84, 61, 38),
    (2024, "s", True, "H"):  (200, 159, 131, 103, 81, 59, 37),
    (2024, "w", False, "H"): (200, 163, 136, 110, 88, 67, 46),
    (2024, "w", True, "H"):  (200, 160, 133, 106, 84, 63, 42),
    (2024, "s", False, "F"): (200, 146, 121, 88, 55, 22, None),
    (2024, "w", False, "F"): (200, 148, 123, 89, 55, 22, None),
    # 2025
    (2025, "s", False, "H"): (200, 172, 144, 117, 92, 68, 44),
    (2025, "s", True, "H"):  (200, 168, 140, 113, 89, 65, 41),
    (2025, "s", False, "F"): (200, 150, 128, 94, 60, 26, None),
}


# Verified official Pearson Edexcel IAL Chemistry (WCH11-WCH16, 2018 spec) fallback raw boundaries for series
# whose Pearson archive URL differs from the standard patterns (live Pearson PDFs always take precedence!).
# AS (WCH11/12/13): (max_mark, None, A, B, C, D, E); A2 (WCH14/15/16): (max_mark, A*, A, B, C, D, E)
EDEXCEL_IAL_CHEM_OFFICIAL: dict[tuple[int, str, str], tuple] = {
    # October 2022 (Pearson official raw boundaries)
    (2022, "w", "WCH11"): (80, None, 57, 50, 43, 36, 29),
    (2022, "w", "WCH12"): (80, None, 51, 45, 39, 34, 29),
    (2022, "w", "WCH13"): (50, None, 36, 31, 26, 21, 17),
    (2022, "w", "WCH14"): (90, 72, 65, 58, 51, 44, 38),
    (2022, "w", "WCH15"): (90, 69, 62, 55, 48, 41, 35),
    (2022, "w", "WCH16"): (50, 36, 32, 28, 24, 20, 17),
    # January 2023 (Pearson official raw boundaries)
    (2023, "j", "WCH11"): (80, None, 46, 40, 34, 28, 22),
    (2023, "j", "WCH12"): (80, None, 45, 38, 31, 24, 17),
    (2023, "j", "WCH13"): (50, None, 27, 23, 19, 15, 12),
    (2023, "j", "WCH14"): (90, 71, 57, 49, 41, 33, 25),
    (2023, "j", "WCH15"): (90, 59, 45, 38, 31, 25, 19),
    (2023, "j", "WCH16"): (50, 37, 28, 24, 20, 16, 13),
}

IAL_GB_NAME_RE = re.compile(r"^ial_([jsw])(\d{2})_gb\.pdf$", re.I)
GCE_GB_NAME_RE = re.compile(r"^gce_([sw])(\d{2})_gb\.pdf$", re.I)

# Verified official Pearson Edexcel GCE A-Level Chemistry Linear (9CH0) overall boundaries (out of 300)
# for pre-2022 series (live Pearson notional-component PDFs for 2022-2026+ always take precedence!).
# (year, session) -> (max_mark, A*, A, B, C, D, E)
EDEXCEL_9CH0_OFFICIAL: dict[tuple[int, str], tuple] = {
    (2017, "s"): (300, 248, 209, 173, 137, 102, 67),
    (2018, "s"): (300, 250, 214, 177, 140, 104, 68),
    (2019, "s"): (300, 242, 202, 165, 129, 93, 57),
    (2020, "s"): (300, 227, 178, 141, 104, 68, 32),
    (2021, "s"): (300, 226, 176, 142, 108, 74, 40),
    (2022, "s"): (300, 235, 192, 155, 119, 83, 47),
    (2023, "s"): (300, 241, 195, 158, 121, 85, 49),
    (2024, "s"): (300, 252, 216, 177, 138, 99, 61),
    (2025, "s"): (300, 246, 207, 170, 133, 96, 60),
}


def _category_for_component(year: int, comp: str) -> str | None:
    """Map a paper component code ('22', '41', '1H', 'WCH11', '9CH0/01') to the app's paper category."""
    comp = str(comp or "").strip().upper()
    if SUBJECT == "maths":
        if "H" in comp:
            return "theory"
        if "F" in comp:
            return "foundation"
        return None
    if SUBJECT == "chem_edexcel":
        m = re.fullmatch(r"WCH1([1-6])", comp)
        return f"u{m.group(1)}" if m else None
    if SUBJECT == "chem_edexcel_linear":
        m = re.fullmatch(r"(9CH0|8CH0)/0([123])", comp)
        if not m:
            return None
        return (f"p{m.group(2)}" if m.group(1) == "9CH0" else f"as{m.group(2)}")
    if SUBJECT == "chem_edexcel_igcse_modular":
        m = re.fullmatch(r"U([12])", comp)
        if m:
            return f"u{m.group(1)}"
        return "lin" if comp[:1].isdigit() else None
    if not comp or not comp[0].isdigit():
        return None
    pnum = int(comp[0])
    if SUBJECT in ("physics", "chem_o", "bio_o"):
        return category_of(year, pnum)
    if CIE_COMPONENTS:
        return next((cat for cat, ps in CATEGORY_PAPERS.items() if pnum in ps), None)
    return category_of(year, pnum)


# ---------------------------------------------------------------- Cambridge GT PDF parser
def _parse_int_or_none(tok: str) -> int | None:
    tok = tok.strip()
    if tok.isdigit():
        return int(tok)
    return None


def _is_missing_tok(tok: str) -> bool:
    t = tok.strip().lower()
    return t in ("-", "–", "—", "−", "n/a", "na", "--")


def parse_cambridge_gt_text(text: str, syllabus: str, year: int, session: str, source_file: str = "") -> list[dict]:
    """Parse raw text of any Cambridge Grade Thresholds PDF (2010-2026) into per-component rows."""
    if not text:
        return []
    now = dt.datetime.now().isoformat(timespec="seconds")

    # Split into component table section and overall option table section
    split_m = re.search(r"the\s+overall\s+thresholds\s+for\s+the\s+different\s+grades", text, re.I)
    comp_section = text[:split_m.start()] if split_m else text
    opt_section = text[split_m.start():] if split_m else ""

    # 1. Parse overall A* percentages per component (when available)
    opt_astar: dict[str, list[float]] = {}
    if opt_section:
        # Detect if A* column exists in overall table
        opt_lines = [ln.strip() for ln in opt_section.splitlines() if ln.strip()]
        has_astar = any(ln == "A*" or re.search(r"\bA\*\b", ln) for ln in opt_lines[:25])
        if has_astar:
            # Find blocks: OptionCode (e.g. AX, BY, BZ) -> MaxMark (3 digits) -> Combo ("11, 21, 31, 41, 51") -> A* mark
            tokens = [ln.strip() for ln in opt_section.splitlines() if ln.strip()]
            i = 0
            while i < len(tokens) - 3:
                if re.fullmatch(r"[A-Z][A-Z0-9]{1,3}", tokens[i]) and tokens[i] not in ("A*", "NA"):
                    mx = _parse_int_or_none(tokens[i + 1])
                    combo = tokens[i + 2]
                    if mx and 50 <= mx <= 600 and re.search(r"\d{2}(?:\s*,\s*\d{2})+", combo):
                        astar_tok = tokens[i + 3]
                        astar_val = _parse_int_or_none(astar_tok)
                        if astar_val and 0 < astar_val <= mx:
                            pct = round(astar_val / mx, 4)
                            for c_code in re.findall(r"\b(\d{2})\b", combo):
                                opt_astar.setdefault(c_code, []).append(pct)
                        i += 4
                        continue
                i += 1

    # 2. Detect grade column headers in the component table (e.g. ['A','B','C','D','E','F','G'] or ['A','C','E','F'])
    hdr_m = re.search(r"minimum\s+(?:raw\s+)?mark\s+required\s+for\s+grade:?", comp_section, re.I)
    table_text = comp_section[hdr_m.end():] if hdr_m else comp_section
    first_comp_m = re.search(r"Component\s+\d{1,2}", table_text, re.I)
    if not first_comp_m:
        return []
    header_part = table_text[:first_comp_m.start()]
    body_part = table_text[first_comp_m.start():]

    grades = re.findall(r"(?<![A-Za-z])([A-G])(?![A-Za-z*])", header_part)
    # Deduplicate while preserving monotonic A..G order
    clean_grades = []
    for g in grades:
        if g not in clean_grades and (not clean_grades or g > clean_grades[-1]):
            clean_grades.append(g)
    if len(clean_grades) < 3:
        clean_grades = ["A", "B", "C", "D", "E", "F", "G"]
    n_grades = len(clean_grades)

    # 3. Tokenize body_part around every `Component XX` marker
    # Stop before explanatory footer notes like "Grade A* does not exist..."
    stop_m = re.search(r"Grade\s+A\*\s+does\s+not\s+exist|Learn\s+more!|©\s+Cambridge", body_part, re.I)
    if stop_m:
        body_part = body_part[:stop_m.start()]

    matches = list(re.finditer(r"Component\s+(\d{1,2})\b", body_part, re.I))
    rows = []
    for idx, m in enumerate(matches):
        comp = m.group(1)
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(body_part)
        chunk = body_part[m.end():end]
        # Extract integer or missing markers (–, -, N/A)
        vals = re.findall(r"(?:\bN/A\b|\b\d{1,3}\b|[–—−-])", chunk, re.I)
        if len(vals) < 1 + n_grades:
            continue
        max_mark = _parse_int_or_none(vals[0])
        if not max_mark or max_mark <= 0:
            continue
        gmap = {g: None for g in "ABCDEFG"}
        valid_row = True
        for g, tok in zip(clean_grades, vals[1:1 + n_grades]):
            if _is_missing_tok(tok):
                gmap[g] = None
            else:
                v = _parse_int_or_none(tok)
                if v is None or v > max_mark:
                    valid_row = False
                    break
                gmap[g] = v
        if not valid_row:
            continue
        # Basic sanity: grades that exist must be non-increasing (A >= B >= C >= ...)
        present = [gmap[g] for g in clean_grades if gmap[g] is not None]
        if not present or any(present[i] < present[i + 1] for i in range(len(present) - 1)):
            continue
        a_pct = round(gmap["A"] / max_mark, 4) if gmap["A"] is not None else None
        c_pct = round(gmap["C"] / max_mark, 4) if gmap["C"] is not None else None
        astar_list = opt_astar.get(comp)
        astar_pct = round(statistics.mean(astar_list), 4) if astar_list else None
        rows.append({
            "syllabus": syllabus,
            "year": int(year),
            "session": session.lower(),
            "component": comp,
            "category": _category_for_component(year, comp),
            "max_mark": max_mark,
            "grade_a": gmap["A"],
            "grade_b": gmap["B"],
            "grade_c": gmap["C"],
            "grade_d": gmap["D"],
            "grade_e": gmap["E"],
            "grade_f": gmap["F"],
            "grade_g": gmap["G"],
            "a_pct": a_pct,
            "c_pct": c_pct,
            "option_astar_pct": astar_pct,
            "source_file": source_file,
            "fetched_at": now,
        })
    return rows


def parse_cambridge_gt_pdf(path: Path, syllabus: str | None = None, year: int | None = None,
                           session: str | None = None) -> list[dict]:
    """Read a Cambridge *_gt.pdf file from disk and parse all component thresholds."""
    import pymupdf
    m = GT_NAME_RE.match(path.name)
    if m:
        syllabus = syllabus or m.group(1)
        session = session or m.group(2).lower()
        year = year or (2000 + int(m.group(3)))
    if not (syllabus and year and session):
        return []
    try:
        with pymupdf.open(str(path)) as doc:
            text = "\n".join(pg.get_text() for pg in doc)
    except Exception:
        return []
    return parse_cambridge_gt_text(text, syllabus, int(year), session, source_file=path.name)


# ---------------------------------------------------------------- Edexcel 4MA1 loader
def seed_edexcel_4ma1(c) -> int:
    """Populate SQLite thresholds table with verified official Edexcel 4MA1 grade boundaries."""
    if SUBJECT != "maths":
        return 0
    now = dt.datetime.now().isoformat(timespec="seconds")
    n = 0
    for (year, ses, is_r, tier), vals in EDEXCEL_4MA1_OFFICIAL.items():
        mx, g_top, g_2, g_3, g_4, g_5, g_6 = vals
        suffix = "R" if is_r else ""
        # Linear qualification: Papers 1 and 2 share the combined 200-mark boundary
        for pno in (1, 2):
            comp = f"{pno}{tier}{suffix}"
            # Map Edexcel Higher (G9..G4) into grade_a..grade_f slots; Foundation (G5..G1) into grade_c..grade_g
            if tier == "H":
                row = {
                    "syllabus": "4MA1", "year": year, "session": ses, "component": comp,
                    "category": "theory", "max_mark": mx,
                    "grade_a": g_top, "grade_b": g_2, "grade_c": g_3,
                    "grade_d": g_4, "grade_e": g_5, "grade_f": g_6, "grade_g": None,
                    "a_pct": round(g_top / mx, 4), "c_pct": round(g_3 / mx, 4),
                    "option_astar_pct": round(g_top / mx, 4),
                    "source_file": "official_edexcel_4ma1_boundaries", "fetched_at": now,
                }
            else:
                row = {
                    "syllabus": "4MA1", "year": year, "session": ses, "component": comp,
                    "category": "foundation", "max_mark": mx,
                    "grade_a": None, "grade_b": None, "grade_c": g_top,
                    "grade_d": g_2, "grade_e": g_3, "grade_f": g_4, "grade_g": g_5,
                    "a_pct": None, "c_pct": round(g_top / mx, 4),
                    "option_astar_pct": None,
                    "source_file": "official_edexcel_4ma1_boundaries", "fetched_at": now,
                }
            db.upsert_threshold(c, row)
            n += 1
    return n


# ---------------------------------------------------------------- Edexcel IAL Chemistry (WCH11-WCH16) PDF parser & loader
def parse_edexcel_ial_chem_text(text: str, year: int, session: str, source_file: str = "") -> list[dict]:
    """Parse raw text of any Pearson Edexcel IAL Grade Boundaries PDF (2019-2026+) for WCH11-WCH16."""
    if not text:
        return []
    now = dt.datetime.now().isoformat(timespec="seconds")
    found: dict[str, tuple[bool, dict]] = {}
    # Match each WCH11..WCH16 block up to the UMS line
    pat = re.compile(
        r"\b(WCH1([1-6]))\b([^\n]*(?:\n[^\n]*){0,2}?)\bRaw\b\s+((?:\d{1,3}\s+){6,8})(?=\s*UMS\b)",
        re.I,
    )
    for m in pat.finditer(text):
        comp = m.group(1).upper()
        unit = int(m.group(2))
        title = m.group(3) or ""
        nums = [int(x) for x in re.findall(r"\d{1,3}", m.group(4))]
        is_regional = bool(re.search(r"Unit\s+[1-6]A\b", title, re.I))
        is_a2 = unit >= 4
        if is_a2:
            # Expect: [max_mark, A*, A, B, C, D, E, 0]
            if len(nums) < 7:
                continue
            mx, astar, ga, gb, gc, gd, ge = nums[:7]
            if mx <= 0 or not (mx >= astar >= ga >= gb >= gc >= gd >= ge >= 0):
                continue
            astar_pct = round(astar / mx, 4)
        else:
            # Expect: [max_mark, A, B, C, D, E, 0]
            if len(nums) < 6:
                continue
            mx, ga, gb, gc, gd, ge = nums[:6]
            if mx <= 0 or not (mx >= ga >= gb >= gc >= gd >= ge >= 0):
                continue
            astar_pct = None
        row = {
            "syllabus": "YCH11",
            "year": int(year),
            "session": session.lower(),
            "component": comp,
            "category": f"u{unit}",
            "max_mark": mx,
            "grade_a": ga,
            "grade_b": gb,
            "grade_c": gc,
            "grade_d": gd,
            "grade_e": ge,
            "grade_f": None,
            "grade_g": None,
            "a_pct": round(ga / mx, 4),
            "c_pct": round(gc / mx, 4),
            "option_astar_pct": astar_pct,
            "source_file": source_file,
            "fetched_at": now,
        }
        # Always prefer the primary (non-regional) unit row; keep regional only if primary isn't listed
        if comp not in found or (found[comp][0] and not is_regional):
            found[comp] = (is_regional, row)
    return [v[1] for _, v in sorted(found.items())]


def parse_edexcel_ial_chem_pdf(path: Path, year: int | None = None, session: str | None = None) -> list[dict]:
    """Read a cached Pearson IAL Grade Boundaries PDF and parse WCH11-WCH16 rows."""
    import pymupdf
    m = IAL_GB_NAME_RE.match(path.name)
    if m:
        session = session or m.group(1).lower()
        year = year or (2000 + int(m.group(2)))
    if not (year and session):
        return []
    try:
        with pymupdf.open(str(path)) as doc:
            text = "\n".join(pg.get_text() for pg in doc)
    except Exception:
        return []
    return parse_edexcel_ial_chem_text(text, int(year), session, source_file=path.name)


def pearson_ial_gt_urls(year: int, session: str) -> list[str]:
    """Verified Pearson official URL templates for International A Level Grade Boundaries PDFs (2019-2026+)."""
    mm = {"j": "01", "s": "06", "w": "10"}.get(session.lower())
    mon = {"j": "january", "s": "june", "w": "october"}.get(session.lower())
    if not mm or not mon:
        return []
    yy = f"{int(year) % 100:02d}"
    base = "https://qualifications.pearson.com/content/dam/pdf/Support/Grade-boundaries/International-A-level/"
    return [
        f"{base}{yy}{mm}-ial-subject-grade-boundaries.pdf",
        f"{base}grade-boundaries-{mon}-{year}-international-advanced-level.pdf",
        f"{base}grade-boundaries-{mon}-{year}-ial.pdf",
        f"{base}{yy}{mm}-ial-grade-boundaries.pdf",
        f"{base}{mon}-{year}-ial-grade-boundaries.pdf",
    ]


def seed_edexcel_ial_chem(c, skip_existing: bool = True) -> int:
    """Seed fallback official Pearson IAL Chemistry boundaries for series not downloaded from live PDFs."""
    if SUBJECT != "chem_edexcel":
        return 0
    existing = set()
    if skip_existing:
        existing = {(r["year"], r["session"], r["component"]) for r in c.execute(
            "SELECT year, session, component FROM thresholds WHERE syllabus='YCH11'")}
    now = dt.datetime.now().isoformat(timespec="seconds")
    n = 0
    for (year, ses, comp), (mx, astar, ga, gb, gc, gd, ge) in EDEXCEL_IAL_CHEM_OFFICIAL.items():
        if (year, ses, comp) in existing:
            continue
        unit = int(comp[-1])
        row = {
            "syllabus": "YCH11", "year": year, "session": ses, "component": comp,
            "category": f"u{unit}", "max_mark": mx,
            "grade_a": ga, "grade_b": gb, "grade_c": gc, "grade_d": gd, "grade_e": ge,
            "grade_f": None, "grade_g": None,
            "a_pct": round(ga / mx, 4), "c_pct": round(gc / mx, 4),
            "option_astar_pct": round(astar / mx, 4) if astar is not None else None,
            "source_file": "official_pearson_ial_chemistry_boundaries", "fetched_at": now,
        }
        db.upsert_threshold(c, row)
        n += 1
    return n


# ---------------------------------------------------------------- Edexcel GCE Linear Chemistry (9CH0 / 8CH0) parser & loader
def parse_edexcel_gce_chem_text(text: str, year: int, session: str = "s", source_file: str = "") -> list[dict]:
    """Parse Pearson GCE Notional Component Grade Boundaries PDF for 9CH0/01-03 and 8CH0/01-02."""
    if not text:
        return []
    now = dt.datetime.now().isoformat(timespec="seconds")
    found: dict[str, dict] = {}

    # A-Level Chemistry notional component rows:
    # Layout A (2022-2026): "A Level Chemistry\nRaw\n90\n75 65 53 41 30 19 0\nPaper 1" (or "Paper 01")
    pat_a2_after = re.compile(
        r"A\s+Level\s+Chemistry\s+Raw\s+((?:\d{1,3}\s+){7,8})Paper\s+0?([123])\b", re.I
    )
    # Layout B (alternative): "A Level Chemistry\nPaper 01\nRaw\n90\n75 65 53 41 30 19 0"
    pat_a2_before = re.compile(
        r"A\s+Level\s+Chemistry\s+Paper\s+0?([123])\s+Raw\s+((?:\d{1,3}\s+){7,8})", re.I
    )
    for rx, rev in ((pat_a2_after, False), (pat_a2_before, True)):
        for m in rx.finditer(text):
            p_s, num_s = (m.group(1), m.group(2)) if rev else (m.group(2), m.group(1))
            nums = [int(x) for x in re.findall(r"\d{1,3}", num_s)]
            if len(nums) < 7:
                continue
            mx, astar, ga, gb, gc, gd, ge = nums[:7]
            if mx not in (90, 120) or not (mx >= astar >= ga >= gb >= gc >= gd >= ge >= 0):
                continue
            comp = f"9CH0/0{p_s}"
            found[comp] = {
                "syllabus": "9CH0", "year": int(year), "session": session.lower(),
                "component": comp, "category": f"p{p_s}", "max_mark": mx,
                "grade_a": ga, "grade_b": gb, "grade_c": gc, "grade_d": gd, "grade_e": ge,
                "grade_f": None, "grade_g": None,
                "a_pct": round(ga / mx, 4), "c_pct": round(gc / mx, 4),
                "option_astar_pct": round(astar / mx, 4),
                "source_file": source_file, "fetched_at": now,
            }

    # AS Chemistry notional component rows:
    pat_as_after = re.compile(
        r"AS\s+Chemistry\s+Raw\s+((?:\d{1,3}\s+){6,7})Paper\s+0?([12])\b", re.I
    )
    pat_as_before = re.compile(
        r"AS\s+Chemistry\s+Paper\s+0?([12])\s+Raw\s+((?:\d{1,3}\s+){6,7})", re.I
    )
    for rx, rev in ((pat_as_after, False), (pat_as_before, True)):
        for m in rx.finditer(text):
            p_s, num_s = (m.group(1), m.group(2)) if rev else (m.group(2), m.group(1))
            nums = [int(x) for x in re.findall(r"\d{1,3}", num_s)]
            if len(nums) < 6:
                continue
            mx, ga, gb, gc, gd, ge = nums[:6]
            if mx != 80 or not (mx >= ga >= gb >= gc >= gd >= ge >= 0):
                continue
            comp = f"8CH0/0{p_s}"
            found[comp] = {
                "syllabus": "9CH0", "year": int(year), "session": session.lower(),
                "component": comp, "category": f"as{p_s}", "max_mark": mx,
                "grade_a": ga, "grade_b": gb, "grade_c": gc, "grade_d": gd, "grade_e": ge,
                "grade_f": None, "grade_g": None,
                "a_pct": round(ga / mx, 4), "c_pct": round(gc / mx, 4),
                "option_astar_pct": None,
                "source_file": source_file, "fetched_at": now,
            }
    return [v for _, v in sorted(found.items())]


def parse_edexcel_gce_chem_pdf(path: Path, year: int | None = None, session: str | None = None) -> list[dict]:
    import pymupdf
    m = GCE_GB_NAME_RE.match(path.name)
    if m:
        session = session or m.group(1).lower()
        year = year or (2000 + int(m.group(2)))
    if not year:
        return []
    try:
        with pymupdf.open(str(path)) as doc:
            text = "\n".join(pg.get_text() for pg in doc)
    except Exception:
        return []
    return parse_edexcel_gce_chem_text(text, int(year), session or "s", source_file=path.name)


def pearson_gce_gt_urls(year: int) -> list[str]:
    yy = f"{int(year) % 100:02d}"
    base = "https://qualifications.pearson.com/content/dam/pdf/Support/Grade-boundaries/A-level/"
    return [
        f"{base}grade-boundaries-june-{year}-notional-component-gce.pdf",
        f"{base}{yy}06-gce-notional-component-grade-boundaries.pdf",
    ]


def seed_edexcel_gce_chem(c, skip_existing: bool = True) -> int:
    """Seed verified official Pearson 9CH0 2017-2025 linear boundaries for years without live notional PDFs."""
    if SUBJECT != "chem_edexcel_linear":
        return 0
    existing = set()
    if skip_existing:
        existing = {(r["year"], r["session"], r["component"]) for r in c.execute(
            "SELECT year, session, component FROM thresholds WHERE syllabus='9CH0'")}
    now = dt.datetime.now().isoformat(timespec="seconds")
    n = 0
    for (year, ses), (mx, astar, ga, gb, gc, gd, ge) in EDEXCEL_9CH0_OFFICIAL.items():
        for pno in (1, 2, 3):
            comp = f"9CH0/0{pno}"
            if (year, ses, comp) in existing:
                continue
            row = {
                "syllabus": "9CH0", "year": year, "session": ses, "component": comp,
                "category": f"p{pno}", "max_mark": mx,
                "grade_a": ga, "grade_b": gb, "grade_c": gc, "grade_d": gd, "grade_e": ge,
                "grade_f": None, "grade_g": None,
                "a_pct": round(ga / mx, 4), "c_pct": round(gc / mx, 4),
                "option_astar_pct": round(astar / mx, 4),
                "source_file": "official_pearson_9ch0_boundaries", "fetched_at": now,
            }
            db.upsert_threshold(c, row)
            n += 1
    return n


# ---------------------------------------------------------------- Downloader + Sync
def gt_urls(year: int, session: str) -> list[str]:
    """Candidate direct PDF URLs for a Cambridge grade threshold file."""
    fname = f"{SYLLABUS}_{session}{year % 100:02d}_gt.pdf"
    urls = [
        f"https://pastpapers.papacambridge.com/directories/CAIE/CAIE-pastpapers/upload/{fname}",
    ]
    slug = BESTEXAMHELP_SLUGS.get(SUBJECT)
    if slug:
        urls.append(f"https://bestexamhelp.com/exam/{slug}/{year}/{fname}")
    # Also try any mirror templates configured in sources.json (GCEGuide, XtremePapers, custom)
    for tpl in load_sources().get("templates", []):
        if "papacambridge" in tpl:
            continue
        try:
            u = tpl.format(file=fname, year=year, file_q=fname)
            if u not in urls:
                urls.append(u)
        except Exception:
            continue
    return urls


def sync_local_gt_pdfs(c=None) -> int:
    """Parse any *_gt.pdf (or ial_*_gb.pdf / gce_*_gb.pdf) already sitting in data/thresholds/ or data/papers/."""
    files = []
    for folder in (THRESHOLDS_DIR, PAPERS):
        if folder.exists():
            files += sorted(folder.rglob("*_gt.pdf"))
            if SUBJECT == "chem_edexcel":
                files += sorted(folder.rglob("ial_*_gb.pdf"))
            elif SUBJECT == "chem_edexcel_linear":
                files += sorted(folder.rglob("gce_*_gb.pdf"))
    if not files and SUBJECT not in ("maths", "chem_edexcel", "chem_edexcel_linear"):
        return 0
    seen = set()
    parsed = 0

    def _run(conn):
        nonlocal parsed
        if SUBJECT == "maths":
            parsed += seed_edexcel_4ma1(conn)
        for p in files:
            if p.name.lower() in seen:
                continue
            seen.add(p.name.lower())
            if SUBJECT == "chem_edexcel" and IAL_GB_NAME_RE.match(p.name):
                rows = parse_edexcel_ial_chem_pdf(p)
                for r in rows:
                    db.upsert_threshold(conn, r)
                    parsed += 1
                continue
            if SUBJECT == "chem_edexcel_linear" and GCE_GB_NAME_RE.match(p.name):
                rows = parse_edexcel_gce_chem_pdf(p)
                for r in rows:
                    db.upsert_threshold(conn, r)
                    parsed += 1
                continue
            m = GT_NAME_RE.match(p.name)
            if not m or m.group(1) != SYLLABUS:
                continue
            rows = parse_cambridge_gt_pdf(p)
            for r in rows:
                db.upsert_threshold(conn, r)
                parsed += 1
        if SUBJECT == "chem_edexcel":
            parsed += seed_edexcel_ial_chem(conn, skip_existing=True)
        elif SUBJECT == "chem_edexcel_linear":
            parsed += seed_edexcel_gce_chem(conn, skip_existing=True)

    if c is not None:
        _run(c)
    else:
        with db.conn() as conn:
            _run(conn)
    return parsed


def download_thresholds(years, sessions=("m", "s", "w"), log=print, progress=None, stop=None) -> dict:
    """Download and parse official grade thresholds for the given years & sessions.

    Skips series already parsed in SQLite (or PDFs already cached in data/thresholds/).
    Returns {'downloaded': [...], 'cached': [...], 'missing': [...], 'components': n}.
    """
    prog = progress or (lambda f, t="": None)
    if SUBJECT == "maths":
        prog(0.5, "loading official Edexcel 4MA1 grade boundaries")
        with db.conn() as c:
            n = seed_edexcel_4ma1(c)
        prog(1.0, "done")
        log(f"Loaded {n} official Edexcel 4MA1 component grade boundaries.")
        return {"downloaded": [], "cached": ["official_4ma1"], "missing": [], "components": n}

    if SUBJECT == "chem_edexcel":
        return _download_edexcel_ial_chem_thresholds(years, sessions=("j", "s", "w") if sessions == ("m", "s", "w") else sessions,
                                                     log=log, progress=prog, stop=stop)

    if SUBJECT == "chem_edexcel_linear":
        return _download_edexcel_gce_chem_thresholds(years, log=log, progress=prog, stop=stop)

    if SUBJECT == "chem_edexcel_igcse":
        # Pearson publishes 4CH1 boundaries only for the whole qualification (both papers together), with no
        # per-paper notional boundaries to parse: questions are rated from marks and command words alone.
        prog(1.0, "done")
        log("Edexcel 4CH1 has no per-paper grade boundaries to load; difficulty uses marks and command words.")
        return {"downloaded": [], "cached": [], "missing": [], "components": 0}

    if SUBJECT == "chem_edexcel_igcse_modular":
        # 4XCH1 is new (first examination June 2025) and Pearson publishes per-unit, not per-paper boundaries.
        prog(1.0, "done")
        log("Edexcel 4XCH1 (Modular) has no per-paper grade boundaries to load; difficulty uses marks and "
            "command words.")
        return {"downloaded": [], "cached": [], "missing": [], "components": 0}

    # First index any local PDFs already on disk
    sync_local_gt_pdfs()

    wanted = [(int(y), s.lower()) for y in sorted(set(years)) for s in sessions]
    with db.conn() as c:
        existing = {(r["year"], r["session"]) for r in c.execute(
            "SELECT DISTINCT year, session FROM thresholds WHERE syllabus=?", (SYLLABUS,))}

    s = requests.Session()
    s.headers.update(_HEADERS)
    dead_hosts: set[str] = set()
    res = {"downloaded": [], "cached": [], "missing": [], "components": 0}
    total = max(len(wanted), 1)

    with db.conn() as c:
        for i, (year, ses) in enumerate(wanted):
            if stop and stop():
                break
            fname = f"{SYLLABUS}_{ses}{year % 100:02d}_gt.pdf"
            prog((i + 1) / total, fname)
            target = THRESHOLDS_DIR / fname

            # Already in DB?
            if (year, ses) in existing:
                res["cached"].append(fname)
                continue

            # PDF already cached locally? Parse straight away
            if target.exists() and target.stat().st_size > 1000:
                rows = parse_cambridge_gt_pdf(target, SYLLABUS, year, ses)
                for r in rows:
                    db.upsert_threshold(c, r)
                res["cached"].append(fname)
                res["components"] += len(rows)
                continue

            # Cambridge cancelled May/June 2020 worldwide (no GT published)
            if year == 2020 and ses == "s":
                res["missing"].append(fname)
                continue

            got = False
            for url in gt_urls(year, ses):
                host = urlparse(url).netloc
                if host in dead_hosts:
                    continue
                try:
                    r = s.get(url, timeout=15)
                    if r.status_code == 200 and r.content[:5] == b"%PDF-":
                        tmp = target.with_name(target.name + ".part")
                        tmp.write_bytes(r.content)
                        tmp.replace(target)
                        rows = parse_cambridge_gt_pdf(target, SYLLABUS, year, ses)
                        if rows:
                            for row in rows:
                                db.upsert_threshold(c, row)
                            res["downloaded"].append(fname)
                            res["components"] += len(rows)
                            log(f"✓ {fname} ({len(rows)} components)")
                            got = True
                            break
                except Exception as e:
                    if isinstance(e, (requests.ConnectionError, requests.Timeout)):
                        dead_hosts.add(host)
                        log(f"{host} not answering — skipping for remaining thresholds")
                    continue
            if not got:
                res["missing"].append(fname)
            time.sleep(0.12)

    return res


def _download_edexcel_ial_chem_thresholds(years, sessions=("j", "s", "w"), log=print, progress=None, stop=None) -> dict:
    """Download and parse official Pearson Edexcel IAL Grade Boundary PDFs for WCH11-WCH16."""
    prog = progress or (lambda f, t="": None)
    sync_local_gt_pdfs()
    valid_ses = [s.lower() for s in sessions if s.lower() in ("j", "s", "w")] or ["j", "s", "w"]
    wanted = [(int(y), s) for y in sorted(set(years)) if int(y) >= 2019 for s in valid_ses]

    with db.conn() as c:
        existing_pdf = {(r["year"], r["session"]) for r in c.execute(
            "SELECT DISTINCT year, session FROM thresholds WHERE syllabus='YCH11' "
            "AND source_file LIKE 'ial_%_gb.pdf'")}

    s = requests.Session()
    s.headers.update(_HEADERS)
    dead_hosts: set[str] = set()
    res = {"downloaded": [], "cached": [], "missing": [], "components": 0}
    total = max(len(wanted), 1)

    with db.conn() as c:
        for i, (year, ses) in enumerate(wanted):
            if stop and stop():
                break
            fname = f"ial_{ses}{year % 100:02d}_gb.pdf"
            prog((i + 1) / total, fname)
            target = THRESHOLDS_DIR / fname

            if (year, ses) in existing_pdf:
                res["cached"].append(fname)
                continue

            if target.exists() and target.stat().st_size > 1000:
                rows = parse_edexcel_ial_chem_pdf(target, year, ses)
                if rows:
                    for r in rows:
                        db.upsert_threshold(c, r)
                    res["cached"].append(fname)
                    res["components"] += len(rows)
                    continue

            # June 2020 exams were cancelled worldwide
            if year == 2020 and ses == "s":
                res["missing"].append(fname)
                continue

            got = False
            for url in pearson_ial_gt_urls(year, ses):
                host = urlparse(url).netloc
                if host in dead_hosts:
                    continue
                try:
                    r = s.get(url, timeout=15)
                    if r.status_code == 200 and r.content[:5] == b"%PDF-":
                        tmp = target.with_name(target.name + ".part")
                        tmp.write_bytes(r.content)
                        rows = parse_edexcel_ial_chem_pdf(tmp, year, ses)
                        if rows:
                            tmp.replace(target)
                            for row in rows:
                                db.upsert_threshold(c, row)
                            res["downloaded"].append(fname)
                            res["components"] += len(rows)
                            log(f"✓ {fname} ({len(rows)} units: {', '.join(x['component'] for x in rows)})")
                            got = True
                            break
                        else:
                            tmp.unlink(missing_ok=True)
                except Exception as e:
                    if isinstance(e, (requests.ConnectionError, requests.Timeout)):
                        dead_hosts.add(host)
                        log(f"{host} not answering — skipping remaining live Pearson downloads")
                    continue
            if not got:
                res["missing"].append(fname)
            time.sleep(0.10)

        # Top up any series whose archived Pearson PDF URL differed using verified official Pearson boundaries
        seeded = seed_edexcel_ial_chem(c, skip_existing=True)
        if seeded:
            res["components"] += seeded
            log(f"Seeded {seeded} additional verified Pearson IAL Chemistry boundaries (fallback series).")
    return res


def _download_edexcel_gce_chem_thresholds(years, log=print, progress=None, stop=None) -> dict:
    """Download and parse official Pearson GCE Notional Component Grade Boundaries for 9CH0 & 8CH0."""
    prog = progress or (lambda f, t="": None)
    sync_local_gt_pdfs()
    wanted_years = [int(y) for y in sorted(set(years)) if int(y) >= 2017]

    with db.conn() as c:
        existing_pdf = {r["year"] for r in c.execute(
            "SELECT DISTINCT year FROM thresholds WHERE syllabus='9CH0' AND source_file LIKE 'gce_%_gb.pdf'")}

    s = requests.Session()
    s.headers.update(_HEADERS)
    dead_hosts: set[str] = set()
    res = {"downloaded": [], "cached": [], "missing": [], "components": 0}
    total = max(len(wanted_years), 1)

    with db.conn() as c:
        for i, year in enumerate(wanted_years):
            if stop and stop():
                break
            fname = f"gce_s{year % 100:02d}_gb.pdf"
            prog((i + 1) / total, fname)
            target = THRESHOLDS_DIR / fname

            if year in existing_pdf:
                res["cached"].append(fname)
                continue

            if target.exists() and target.stat().st_size > 1000:
                rows = parse_edexcel_gce_chem_pdf(target, year, "s")
                if rows:
                    for r in rows:
                        db.upsert_threshold(c, r)
                    res["cached"].append(fname)
                    res["components"] += len(rows)
                    continue

            # Live Pearson notional-component PDFs exist from 2022 onwards (2017-2021 seeded from official table)
            got = False
            if year >= 2022:
                for url in pearson_gce_gt_urls(year):
                    host = urlparse(url).netloc
                    if host in dead_hosts:
                        continue
                    try:
                        r = s.get(url, timeout=15)
                        if r.status_code == 200 and r.content[:5] == b"%PDF-":
                            tmp = target.with_name(target.name + ".part")
                            tmp.write_bytes(r.content)
                            rows = parse_edexcel_gce_chem_pdf(tmp, year, "s")
                            if rows:
                                tmp.replace(target)
                                for row in rows:
                                    db.upsert_threshold(c, row)
                                res["downloaded"].append(fname)
                                res["components"] += len(rows)
                                log(f"✓ {fname} ({len(rows)} papers: {', '.join(x['component'] for x in rows)})")
                                got = True
                                break
                            else:
                                tmp.unlink(missing_ok=True)
                    except Exception as e:
                        if isinstance(e, (requests.ConnectionError, requests.Timeout)):
                            dead_hosts.add(host)
                            log(f"{host} not answering — skipping remaining live Pearson downloads")
                        continue
            if not got:
                res["missing"].append(fname)
            time.sleep(0.10)

        seeded = seed_edexcel_gce_chem(c, skip_existing=True)
        if seeded:
            res["components"] += seeded
            log(f"Seeded {seeded} verified official Pearson 9CH0 boundaries (2017–2021 historical series).")
    return res


def ensure_library_thresholds(years=None, sessions=None, log=print, progress=None, stop=None) -> dict:
    """Download thresholds covering every (year, session) present in the question library (or given years)."""
    if years is None or sessions is None:
        with db.conn() as c:
            pairs = c.execute("SELECT DISTINCT year, session FROM questions").fetchall()
        if not pairs:
            return {"downloaded": [], "cached": [], "missing": [], "components": 0}
        years = sorted({r[0] for r in pairs}) if years is None else years
        sessions = sorted({r[1] for r in pairs}) if sessions is None else sessions
    return download_thresholds(years, sessions, log=log, progress=progress, stop=stop)


# ---------------------------------------------------------------- Era-aware hardness index
def _anchor_pct(row: dict) -> tuple[float | None, str]:
    """Primary normalized threshold percentage + display grade tag ('A' / 'C' / 'G9' / 'G5')."""
    if SUBJECT == "maths":
        if row.get("a_pct") is not None:
            a = float(row["a_pct"])
            c = float(row["c_pct"]) if row.get("c_pct") is not None else a
            return 0.72 * a + 0.28 * c, "G9"
        if row.get("c_pct") is not None:
            return float(row["c_pct"]), "G5"
        return None, ""
    if SUBJECT in ("chem_edexcel", "chem_edexcel_linear"):
        if row.get("a_pct") is not None:
            a = float(row["a_pct"])
            c = float(row["c_pct"]) if row.get("c_pct") is not None else a
            astar = float(row["option_astar_pct"]) if row.get("option_astar_pct") is not None else None
            if astar is not None:
                return 0.45 * astar + 0.40 * a + 0.15 * c, "A"
            return 0.78 * a + 0.22 * c, "A"
        return None, ""
    if row.get("a_pct") is not None:
        a = float(row["a_pct"])
        c = float(row["c_pct"]) if row.get("c_pct") is not None else a
        return 0.78 * a + 0.22 * c, "A"
    if row.get("c_pct") is not None:
        c = float(row["c_pct"])
        e = (row["grade_e"] / row["max_mark"]) if row.get("grade_e") and row.get("max_mark") else c
        return 0.78 * c + 0.22 * e, "C"
    return None, ""


def _percentile_low(val: float, population: list[float]) -> float:
    """Return 1.0 for the lowest threshold in population (hardest), 0.0 for the highest (easiest)."""
    if len(population) <= 1:
        return 0.5
    s = sorted(population)
    lo, hi = s[0], s[-1]
    # Rank component (robust to outliers)
    below = sum(1 for x in s if x < val)
    equal = sum(1 for x in s if x == val)
    rank_pos = (below + 0.5 * equal) / len(s)        # 0 = lowest threshold, 1 = highest
    rank_hard = 1.0 - rank_pos
    # Linear min-max component (preserves magnitude of unusual drops)
    span_hard = (hi - val) / (hi - lo) if hi > lo + 1e-6 else 0.5
    return max(0.0, min(1.0, 0.55 * rank_hard + 0.45 * span_hard))


def _peer_drop_score(val: float, year: int, peers_by_year: dict[int, list[float]]) -> float:
    """How much lower this component's threshold is compared to same-year (or +-1 yr era) peer components.

    Using same-era peers neutralizes global grading policy shifts (like COVID-era 2021 lower boundaries)
    so a genuinely brutal 2024 variant (e.g. 9700 s24 comp 22 at 53% vs peers 64%) still scores ~0.95!
    """
    peers = list(peers_by_year.get(year, []))
    if len(peers) < 3:
        for dy in (-1, 1):
            peers += peers_by_year.get(year + dy, [])
    if len(peers) < 2:
        return 0.5
    mu = statistics.mean(peers)
    sd = statistics.pstdev(peers)
    if sd < 0.015:
        sd = 0.035                                    # floor prevents tiny 1-mark differences blowing up
    z = (mu - val) / sd                               # positive z => lower than peers => HARDER
    # Smooth logistic mapping: z=0 -> 0.5, z=+1.5 -> 0.85, z=-1.5 -> 0.15
    return 1.0 / (1.0 + math.exp(-1.15 * z))


def threshold_tier_label(hardness: float) -> str:
    if hardness >= 0.78:
        return "Very low threshold (hardest)"
    if hardness >= 0.60:
        return "Low threshold (hard)"
    if hardness >= 0.40:
        return "Average threshold"
    if hardness >= 0.22:
        return "High threshold (easier)"
    return "Very high threshold (easiest)"


def load_hardness_map(c=None) -> dict[tuple[int, str, str], dict]:
    """Return {(year, session, component): enriched_threshold_info} for the active subject.

    Each value dict contains:
      - all DB fields (max_mark, grade_a, grade_c, a_pct, c_pct, option_astar_pct, category ...)
      - anchor_pct: float (effective normalized threshold percentage)
      - anchor_grade: str ('A', 'C', 'G9', 'G5')
      - raw_mark: int | None (raw mark for anchor_grade)
      - hardness: float in [0, 1] (1.0 = lowest threshold / hardest paper, 0.0 = highest / easiest)
      - global_hardness: float in [0, 1]
      - peer_hardness: float in [0, 1]
      - short_label: str (e.g. 'A: 32/60 (53%)')
      - tier: str (e.g. 'Very low threshold (hardest)')
    """
    if c is not None:
        rows = db.all_thresholds(c, SYLLABUS)
        if not rows and SUBJECT == "maths":
            seed_edexcel_4ma1(c)
            rows = db.all_thresholds(c, SYLLABUS)
        elif not rows and SUBJECT in ("chem_edexcel", "chem_edexcel_linear"):
            sync_local_gt_pdfs(c)
            rows = db.all_thresholds(c, SYLLABUS)
    else:
        with db.conn() as conn:
            rows = db.all_thresholds(conn, SYLLABUS)
            if not rows and SUBJECT == "maths":
                seed_edexcel_4ma1(conn)
                rows = db.all_thresholds(conn, SYLLABUS)
            elif not rows and SUBJECT in ("chem_edexcel", "chem_edexcel_linear"):
                sync_local_gt_pdfs(conn)
                rows = db.all_thresholds(conn, SYLLABUS)
    if not rows:
        return {}

    # Group anchor percentages by category (and by category + year for era normalization)
    cat_vals: dict[str, list[float]] = {}
    cat_year_vals: dict[str, dict[int, list[float]]] = {}
    parsed: list[tuple[dict, float, str]] = []
    for r in rows:
        cat = r.get("category") or _category_for_component(r["year"], r["component"]) or "other"
        pct, gname = _anchor_pct(r)
        if pct is None:
            continue
        r = dict(r)
        r["category"] = cat
        cat_vals.setdefault(cat, []).append(pct)
        cat_year_vals.setdefault(cat, {}).setdefault(int(r["year"]), []).append(pct)
        parsed.append((r, pct, gname))

    out: dict[tuple[int, str, str], dict] = {}
    for r, pct, gname in parsed:
        cat = r["category"]
        yr = int(r["year"])
        g_hard = _percentile_low(pct, cat_vals[cat])
        p_hard = _peer_drop_score(pct, yr, cat_year_vals[cat])
        hardness = round(max(0.0, min(1.0, 0.55 * g_hard + 0.45 * p_hard)), 4)
        raw_mk = r["grade_a"] if gname in ("A", "G9") else r["grade_c"]
        display_pct = r["a_pct"] if gname in ("A", "G9") else r["c_pct"]
        if raw_mk is not None and r.get("max_mark"):
            short = f"{gname}: {raw_mk}/{r['max_mark']} ({round((display_pct or pct) * 100)}%)"
        else:
            short = f"{gname}: {round(pct * 100)}%"
        r.update({
            "anchor_pct": round(pct, 4),
            "anchor_grade": gname,
            "raw_mark": raw_mk,
            "hardness": hardness,
            "global_hardness": round(g_hard, 4),
            "peer_hardness": round(p_hard, 4),
            "short_label": short,
            "tier": threshold_tier_label(hardness),
        })
        key = (yr, r["session"].lower(), str(r["component"]).upper())
        out[key] = r
    return out


def lookup_threshold(tmap: dict, q: dict) -> dict | None:
    """Look up a question's exact component threshold entry (year, session, component)."""
    if not tmap:
        return None
    yr = int(q.get("year") or 0)
    ses = str(q.get("session") or "").lower()
    comp = str(q.get("component") or "").upper()
    hit = tmap.get((yr, ses, comp))
    if hit:
        return hit
    # Fallback: same paper number in same year+session (e.g. if single-digit component like '2')
    if comp and comp[0].isdigit():
        same_paper = [v for (y, s, c), v in tmap.items()
                      if y == yr and s == ses and c and c[0] == comp[0]]
        if same_paper:
            avg_h = round(statistics.mean(v["hardness"] for v in same_paper), 4)
            avg_p = round(statistics.mean(v["anchor_pct"] for v in same_paper), 4)
            base = dict(same_paper[0])
            base["hardness"] = avg_h
            base["anchor_pct"] = avg_p
            base["short_label"] = f"{base['anchor_grade']}: ~{round(avg_p * 100)}% (avg)"
            base["tier"] = threshold_tier_label(avg_h)
            return base
    return None


def coverage_stats(pool_questions: list[dict], tmap: dict) -> dict:
    """How many distinct papers in a question pool have official grade thresholds loaded."""
    papers = {(int(q["year"]), str(q["session"]).lower(), str(q.get("component") or "").upper())
              for q in pool_questions if q.get("year") and q.get("session")}
    matched = [p for p in papers if p in tmap]
    return {
        "total_papers": len(papers),
        "matched_papers": len(matched),
        "missing_series": sorted({(y, s) for (y, s, _) in papers if (y, s, _) not in tmap
                                  and not (y == 2020 and s == "s")}),
        "pct": round(100 * len(matched) / len(papers)) if papers else 0,
    }
