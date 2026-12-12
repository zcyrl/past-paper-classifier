"""File-name parsing, exam codes and the downloader."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from urllib.parse import urljoin, quote, urlparse

import requests

from .config import (PAPERS, SOURCES_FILE, SESSION_CODES, SYLLABUS, DATA, SUBJECT, CIE_COMPONENTS, CATEGORY_PAPERS,
                     VARIANTS, SINGLE_VARIANT_BEFORE, PAPER_VARIANTS)

NAME_RE = re.compile(r"^(\d{4})_([msw])(\d{2})_(qp|ms)_(\d)(\d)\.pdf$", re.I)


def _phys_parse_name(name: str) -> dict | None:
    """0625_s17_qp_42.pdf -> metadata dict (None if the name isn't a qp/ms file)."""
    m = NAME_RE.match(Path(name).name)
    if not m:
        return None
    syl, ses, yy, kind, paper, variant = m.groups()
    year = 2000 + int(yy)
    paper = int(paper)
    return {
        "file": Path(name).name,
        "syllabus": syl,
        "session": ses.lower(),
        "year": year,
        "kind": kind.lower(),
        "paper": paper,
        "variant": int(variant),
        "component": f"{paper}{variant}",
        "code": f"{syl}/{paper}{variant}/{SESSION_CODES[ses.lower()]}/{yy}",
        "category": category_of(year, paper),
    }


# IGCSE sciences (0625 / 0620 / 0610): which paper number is which paper type. The papers were renumbered in 2016.
PAPERS_UP_TO_2015 = {1: "mcq", 2: "theory_core", 3: "theory", 5: "practical", 6: "atp"}
PAPERS_FROM_2016 = {1: "mcq_core", 2: "mcq", 3: "theory_core", 4: "theory", 5: "practical", 6: "atp"}


def category_of(year: int, paper: int) -> str | None:
    """Paper number -> paper type for the IGCSE sciences (the syllabus changed in 2016)."""
    return (PAPERS_UP_TO_2015 if year <= 2015 else PAPERS_FROM_2016).get(paper)


def _phys_ms_name_for(qp_file: str) -> str:
    return re.sub(r"_qp_", "_ms_", qp_file, flags=re.I)


def _phys_wanted_files(years, sessions, categories, syllabus=SYLLABUS):
    """All qp+ms file names to try for the chosen years / sessions / paper types."""
    out = []
    for year in years:
        yy = f"{year % 100:02d}"
        table = PAPERS_UP_TO_2015 if year <= 2015 else PAPERS_FROM_2016
        comps = [p for p, cat in table.items() if cat in categories]
        for ses in sessions:
            variants = [2] if ses == "m" else [1, 2, 3]
            for p in comps:
                for v in variants:
                    for kind in ("qp", "ms"):
                        out.append(f"{syllabus}_{ses}{yy}_{kind}_{p}{v}.pdf")
    return out


# ---------------------------------------------------------------- downloader
DEFAULT_SOURCES_PHYS = {
    "templates": [
        "https://pastpapers.papacambridge.com/directories/CAIE/CAIE-pastpapers/upload/{file}",
        "https://papers.gceguide.cc/Cambridge%20IGCSE/Physics%20(0625)/{year}/{file}",
        "https://papers.gceguide.com/Cambridge%20IGCSE/Physics%20(0625)/{year}/{file}",
        "https://papers.xtremepape.rs/CAIE/IGCSE/Physics%20(0625)/{file}",
    ],
    "crawl_index": "https://pastpapers.co/caie/igcse/physics-0625",
    "notes": "Templates are tried in order; {file} = 0625_s17_qp_42.pdf, {year} = 2017. "
             "crawl_index is a page whose links lead to the PDFs (crawled once, cached). "
             "Edit freely if a site changes its addresses.",
}


from .maths_papers import (MATHS_SOURCES, parse_name_maths, ms_name_for_maths, wanted_files_maths,
                           normalise_folder_maths, url_fields_maths)
from .edexcel_chem_papers import (EDEXCEL_CHEM_SOURCES, parse_name_edexcel_chem, ms_name_for_edexcel_chem,
                                  wanted_files_edexcel_chem, normalise_folder_edexcel_chem, url_fields_edexcel_chem)
from .edexcel_chem_linear_papers import (
    EDEXCEL_CHEM_LINEAR_SOURCES, parse_name_edexcel_chem_linear, ms_name_for_edexcel_chem_linear,
    wanted_files_edexcel_chem_linear, normalise_folder_edexcel_chem_linear, url_fields_edexcel_chem_linear,
)
from .edexcel_chem_igcse_papers import (
    EDEXCEL_CHEM_IGCSE_SOURCES, parse_name_edexcel_chem_igcse, ms_name_for_edexcel_chem_igcse,
    wanted_files_edexcel_chem_igcse, normalise_folder_edexcel_chem_igcse, url_fields_edexcel_chem_igcse,
)
from .edexcel_chem_igcse_modular_papers import (
    EDEXCEL_CHEM_IGCSE_MODULAR_SOURCES, parse_name_edexcel_chem_igcse_modular,
    ms_name_for_edexcel_chem_igcse_modular, wanted_files_edexcel_chem_igcse_modular,
    normalise_folder_edexcel_chem_igcse_modular, url_fields_edexcel_chem_igcse_modular,
)


# ---------------------------------------------------------------- Cambridge 0620 / 0610 / 9701 / 9700 / 9990 / 0580
CHEM_RE = re.compile(r"^(\d{4})_([msw])(\d{2})_(qp|ms)_(\d)(\d)?\.pdf$", re.I)

DEFAULT_SOURCES_CHEM = {
    "chem_o": {
        "templates": [
            "https://pastpapers.papacambridge.com/directories/CAIE/CAIE-pastpapers/upload/{file}",
            "https://papers.gceguide.cc/Cambridge%20IGCSE/Chemistry%20(0620)/{year}/{file}",
            "https://papers.gceguide.com/Cambridge%20IGCSE/Chemistry%20(0620)/{year}/{file}",
            "https://papers.xtremepape.rs/CAIE/IGCSE/Chemistry%20(0620)/{file}",
        ],
        "crawl_index": "https://pastpapers.co/caie/igcse/chemistry-0620",
    },
    "bio_o": {
        "templates": [
            "https://pastpapers.papacambridge.com/directories/CAIE/CAIE-pastpapers/upload/{file}",
            "https://papers.gceguide.cc/Cambridge%20IGCSE/Biology%20(0610)/{year}/{file}",
            "https://papers.gceguide.com/Cambridge%20IGCSE/Biology%20(0610)/{year}/{file}",
            "https://papers.xtremepape.rs/CAIE/IGCSE/Biology%20(0610)/{file}",
        ],
        "crawl_index": "https://pastpapers.co/caie/igcse/biology-0610",
    },
    "chem_a": {
        "templates": [
            "https://pastpapers.papacambridge.com/directories/CAIE/CAIE-pastpapers/upload/{file}",
            "https://papers.gceguide.cc/A%20Levels/Chemistry%20(9701)/{year}/{file}",
            "https://papers.gceguide.com/A%20Levels/Chemistry%20(9701)/{year}/{file}",
            "https://papers.xtremepape.rs/CAIE/AS%20and%20A%20Level/Chemistry%20(9701)/{file}",
        ],
        "crawl_index": "https://pastpapers.co/caie/a-level/chemistry-9701",
    },
    "bio_a": {
        "templates": [
            "https://pastpapers.papacambridge.com/directories/CAIE/CAIE-pastpapers/upload/{file}",
            "https://papers.gceguide.cc/A%20Levels/Biology%20(9700)/{year}/{file}",
            "https://papers.gceguide.com/A%20Levels/Biology%20(9700)/{year}/{file}",
            "https://papers.xtremepape.rs/CAIE/AS%20and%20A%20Level/Biology%20(9700)/{file}",
        ],
        "crawl_index": "https://pastpapers.co/caie/a-level/biology-9700",
    },
    "psych_a": {
        "templates": [
            "https://pastpapers.papacambridge.com/directories/CAIE/CAIE-pastpapers/upload/{file}",
            "https://papers.gceguide.cc/A%20Levels/Psychology%20(9990)/{year}/{file}",
            "https://papers.gceguide.com/A%20Levels/Psychology%20(9990)/{year}/{file}",
            "https://papers.xtremepape.rs/CAIE/AS%20and%20A%20Level/Psychology%20(9990)/{file}",
        ],
        "crawl_index": "https://pastpapers.co/caie/a-level/psychology-9990",
    },
    "maths_cie": {
        "templates": [
            "https://pastpapers.papacambridge.com/directories/CAIE/CAIE-pastpapers/upload/{file}",
            "https://papers.gceguide.cc/Cambridge%20IGCSE/Mathematics%20(0580)/{year}/{file}",
            "https://papers.gceguide.com/Cambridge%20IGCSE/Mathematics%20(0580)/{year}/{file}",
            "https://papers.xtremepape.rs/CAIE/IGCSE/Mathematics%20(0580)/{file}",
        ],
        "crawl_index": "https://pastpapers.co/caie/igcse/mathematics-0580",
    },
}
for _v in DEFAULT_SOURCES_CHEM.values():
    _v["notes"] = DEFAULT_SOURCES_PHYS["notes"].replace("0625_s17_qp_42.pdf", f"{SYLLABUS}_s19_qp_21.pdf")


def _chem_category(paper: int):
    return next((c for c, ps in CATEGORY_PAPERS.items() if paper in ps), None)


def _chem_parse_name(name: str) -> dict | None:
    """9701_s19_qp_21.pdf / 9701_m22_ms_42.pdf -> metadata dict."""
    m = CHEM_RE.match(Path(name).name)
    if not m:
        return None
    syl, ses, yy, kind, paper, variant = m.groups()
    ses = ses.lower()
    if syl != SYLLABUS or ses not in SESSION_CODES:
        return None
    year, paper = 2000 + int(yy), int(paper)
    comp = f"{paper}{variant or ''}"
    return {
        "file": Path(name).name,
        "syllabus": syl,
        "session": ses,
        "year": year,
        "kind": kind.lower(),
        "paper": paper,
        "variant": int(variant) if variant else 0,
        "component": comp,
        "code": f"{syl}/{comp}/{SESSION_CODES[ses]}/{yy}",
        "category": _chem_category(paper),
    }


def _chem_wanted_files(years, sessions, categories):
    out = []
    for year in years:
        yy = f"{year % 100:02d}"
        for ses in sessions:
            for cat in categories:
                for p in CATEGORY_PAPERS.get(cat, []):
                    comps = [f"{p}{v}" for v in PAPER_VARIANTS.get(p, VARIANTS).get(ses, [1])]
                    if year < SINGLE_VARIANT_BEFORE:
                        comps.append(str(p))
                    for comp in comps:
                        for kind in ("qp", "ms"):
                            out.append(f"{SYLLABUS}_{ses}{yy}_{kind}_{comp}.pdf")
    return out


if SUBJECT == "maths":
    DEFAULT_SOURCES = MATHS_SOURCES
elif SUBJECT == "chem_edexcel":
    DEFAULT_SOURCES = EDEXCEL_CHEM_SOURCES
elif SUBJECT == "chem_edexcel_linear":
    DEFAULT_SOURCES = EDEXCEL_CHEM_LINEAR_SOURCES
elif SUBJECT == "chem_edexcel_igcse":
    DEFAULT_SOURCES = EDEXCEL_CHEM_IGCSE_SOURCES
elif SUBJECT == "chem_edexcel_igcse_modular":
    DEFAULT_SOURCES = EDEXCEL_CHEM_IGCSE_MODULAR_SOURCES
elif SUBJECT in DEFAULT_SOURCES_CHEM:
    DEFAULT_SOURCES = DEFAULT_SOURCES_CHEM[SUBJECT]
else:
    DEFAULT_SOURCES = DEFAULT_SOURCES_PHYS


def parse_name(name: str) -> dict | None:
    if SUBJECT == "maths":
        return parse_name_maths(name)
    if SUBJECT == "chem_edexcel":
        return parse_name_edexcel_chem(name)
    if SUBJECT == "chem_edexcel_linear":
        return parse_name_edexcel_chem_linear(name)
    if SUBJECT == "chem_edexcel_igcse":
        return parse_name_edexcel_chem_igcse(name)
    if SUBJECT == "chem_edexcel_igcse_modular":
        return parse_name_edexcel_chem_igcse_modular(name)
    if SUBJECT in ("chem_o", "bio_o"):      # IGCSE 0620 / 0610 use the 0625 layout; only accept matching syllabus files
        meta = _phys_parse_name(name)
        return meta if meta and meta["syllabus"] == SYLLABUS else None
    return _chem_parse_name(name) if CIE_COMPONENTS else _phys_parse_name(name)


def ms_name_for(qp_file: str) -> str:
    if SUBJECT == "maths":
        return ms_name_for_maths(qp_file)
    if SUBJECT == "chem_edexcel":
        return ms_name_for_edexcel_chem(qp_file)
    if SUBJECT == "chem_edexcel_linear":
        return ms_name_for_edexcel_chem_linear(qp_file)
    if SUBJECT == "chem_edexcel_igcse":
        return ms_name_for_edexcel_chem_igcse(qp_file)
    if SUBJECT == "chem_edexcel_igcse_modular":
        return ms_name_for_edexcel_chem_igcse_modular(qp_file)
    return _phys_ms_name_for(qp_file)


def wanted_files(years, sessions, categories, **kw):
    if SUBJECT == "maths":
        return wanted_files_maths(years, sessions, kw.get("papers", ("1h", "2h")))
    if SUBJECT == "chem_edexcel":
        return wanted_files_edexcel_chem(years, sessions, categories)
    if SUBJECT == "chem_edexcel_linear":
        return wanted_files_edexcel_chem_linear(years, sessions, categories)
    if SUBJECT == "chem_edexcel_igcse":
        return wanted_files_edexcel_chem_igcse(years, sessions, categories)
    if SUBJECT == "chem_edexcel_igcse_modular":
        return wanted_files_edexcel_chem_igcse_modular(years, sessions, categories)
    if CIE_COMPONENTS:
        return _chem_wanted_files(years, sessions, categories)
    return _phys_wanted_files(years, sessions, categories, **kw)


def load_sources() -> dict:
    if SOURCES_FILE.exists():
        try:
            return json.loads(SOURCES_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    SOURCES_FILE.write_text(json.dumps(DEFAULT_SOURCES, indent=2), encoding="utf-8")
    return DEFAULT_SOURCES


SOURCES_USED = DATA / "download_sources.json"


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except Exception:
        return {}


def remember_source(file: str, url: str):
    """Write down the address a paper was really downloaded from (used by QR codes and 'open online')."""
    used = _read_json(SOURCES_USED)
    if used.get(file) != url:
        used[file] = url
        try:
            SOURCES_USED.write_text(json.dumps(used, indent=1, sort_keys=True), encoding="utf-8")
        except OSError:
            pass


def known_series_url(file: str) -> str | None:
    """The file's link on a series page (British Student Room), if a download has read that page before."""
    for entry in _read_json(SERIES_CACHE).values():
        for page in entry.get("pages", {}).values():
            if file in page.get("files", {}):
                return page["files"][file]
    return None


def online_url(file: str) -> str | None:
    """Web address of a paper, for QR codes and links. In this order:
    1. where it was really downloaded from (data/download_sources.json),
    2. its link on a series page (British Student Room) if one is known,
    3. the first download template (PapaCambridge; Physics & Maths Tutor for Edexcel) as a last guess."""
    used = _read_json(SOURCES_USED).get(file)
    if used:
        return used
    series = known_series_url(file)
    if series:
        return series
    meta = parse_name(file) or {}
    fields = dict(file=file, year=meta.get("year", ""), file_q=quote(file))
    if SUBJECT == "maths":
        fields.update(url_fields_maths(meta))
    elif SUBJECT == "chem_edexcel":
        fields.update(url_fields_edexcel_chem(meta))
    elif SUBJECT == "chem_edexcel_linear":
        fields.update(url_fields_edexcel_chem_linear(meta))
    elif SUBJECT == "chem_edexcel_igcse":
        fields.update(url_fields_edexcel_chem_igcse(meta))
    elif SUBJECT == "chem_edexcel_igcse_modular":
        fields.update(url_fields_edexcel_chem_igcse_modular(meta))
    for tpl in load_sources().get("templates", []):
        try:
            return tpl.format(**fields)
        except (KeyError, IndexError):
            continue
    return None


_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "application/pdf,text/html,*/*",
}


def _session():
    import requests
    s = requests.Session()
    s.headers.update(_HEADERS)
    return s


CRAWL_CACHE = DATA / "crawl_index.json"


def crawl_links(index_url: str, log=print, max_pages: int = 150) -> dict:
    """Crawl an index site once and map file name -> download url."""
    if CRAWL_CACHE.exists():
        try:
            cached = json.loads(CRAWL_CACHE.read_text(encoding="utf-8"))
            if cached.get("index") == index_url and cached.get("links"):
                return cached["links"]
        except Exception:
            pass
    s = _session()
    seen, queue, links = set(), [index_url], {}
    base_path = index_url.split("://", 1)[-1].split("/", 1)[-1]
    while queue and len(seen) < max_pages:
        url = queue.pop(0)
        if url in seen:
            continue
        seen.add(url)
        try:
            r = s.get(url, timeout=30)
            if r.status_code != 200:
                continue
            html = r.text
        except Exception as e:  # noqa
            log(f"crawl: {url} failed ({e})")
            continue
        for href in re.findall(r'href="([^"]+)"', html):
            full = urljoin(url, href.replace("&amp;", "&"))
            fname = re.search(r"(\d{4}_[msw]\d{2}_(?:qp|ms)_\d{1,2}\.pdf)", full)
            if fname:
                links.setdefault(fname.group(1), full)
            elif base_path in full and full not in seen and "?" not in full:
                queue.append(full)
        time.sleep(0.2)
    CRAWL_CACHE.write_text(json.dumps({"index": index_url, "links": links}), encoding="utf-8")
    log(f"crawl: found {len(links)} PDF links on {len(seen)} pages")
    return links


# ------------------------------------------------------------------ series pages (British Student Room)
# Edexcel papers there keep Pearson's own file names, which carry the exam date and so cannot be guessed
# by a URL template:  .../4ch1-1cr-que-20240518.pdf  .../wch11-01-rms-20240307.pdf  .../9ch0-01-que-....pdf
# sources.json -> "series_pages": {"index": "<subject page>"} lists one page per exam series
# (jan-2024 / may-june-2024 / oct-nov-2024). Only the series a download needs are read, once, and the
# file -> link map is cached in data/series_links.json (recent series are re-read after 3 days).
SERIES_CACHE = DATA / "series_links.json"
SERIES_SLUG = {"jan": "j", "may-june": "s", "oct-nov": "w"}
SERIES_HREF_RE = re.compile(r'href="([^"]*/(jan|may-june|oct-nov)-(\d{4})/[^"]*)"', re.I)
PEARSON_PDF_RE = re.compile(r'href="([^"]+/([0-9a-z]{4,5})-([0-9a-z]{1,3})-(que|rms)-\d{8}\.pdf)"', re.I)


def pearson_to_canonical(spec: str, paper: str, kind: str, ses: str, year: int) -> str | None:
    """Pearson's name parts -> the app's file name, or None if this subject doesn't use that paper.
    4ch1-1cr-que -> 4ch1_1cr_s24_qp.pdf   4ma1-2h-rms -> 4ma1_2h_s24_ms.pdf
    wch11-01-que -> wch11_s24_qp.pdf      9ch0-01-que -> 9ch0_1_s24_qp.pdf"""
    spec, paper = spec.lower(), paper.lower()
    k = "qp" if kind.lower() == "que" else "ms"
    tail = f"{ses}{int(year) % 100:02d}_{k}.pdf"
    if spec.startswith("4wch"):
        unit = int(spec[-1]) if spec[-1].isdigit() else 0
        if unit not in (1, 2):
            return None
        name = f"4wch{unit}_{tail}"
    elif spec.startswith("wch"):
        name = f"{spec}_{tail}"
    elif spec in ("9ch0", "8ch0"):
        if not paper.isdigit():
            return None
        name = f"{spec}_{int(paper)}_{tail}"
    else:
        name = f"{spec}_{paper}_{tail}"
    return name if parse_name(name) else None


PLAIN_PDF_RE = re.compile(r'href="(https?://papers\.[^"]+\.pdf)"', re.I)
SUBJECT_SPEC = {"chem_edexcel_igcse": "4ch1", "maths": "4ma1", "chem_edexcel": "wch",
                "chem_edexcel_linear": "9ch0", "chem_edexcel_igcse_modular": "4wch"}
_SKIP_WORDS = re.compile(r"examiner|report|pef|modified|sample|specimen|sams?\b|spec[- ]?a|grade|boundar", re.I)
_KIND_QP = re.compile(r"(?:^|[^a-z])(?:qp|que|question[ _-]?paper)(?:[^a-z]|$)", re.I)
_KIND_MS = re.compile(r"(?:^|[^a-z])(?:ms|rms|mark[ _-]?scheme)(?:[^a-z]|$)", re.I)
_PAPER = re.compile(r"(?:^|[^a-z])(?:paper|p)[ _-]?(\d)[ _-]?([chf])?[ _-]?(r)?(?=[^a-z]|$)", re.I)
_UNIT = re.compile(r"(?:^|[^a-z])u(?:nit)?[ _-]?(\d)(a)?(?=[^a-z0-9]|$)", re.I)


def plain_to_canonical(url: str, ses: str, year: int) -> str | None:
    """Newer BSR uploads use descriptive names instead of Pearson's. Any of these work:
    Chemistry_June 2026_P1R QP.pdf · Chemistry_Paper_2_MS.pdf · Questionpaper-Paper1CR-June2023.pdf ->  4ch1_...
    Mathematics A_June 2026_Paper 1F R QP.pdf · Mathematics_A_Paper_1H_QP.pdf                       ->  4ma1_...
    Chemistry_U1_QP.pdf                                                                              ->  wch11_...
    The "A" unit papers (Chemistry_U1A_QP.pdf, the other time-zone version) are skipped."""
    from urllib.parse import unquote
    fname = unquote(url.rsplit("/", 1)[-1])[:-4]
    spec = SUBJECT_SPEC.get(SUBJECT)
    if not spec or _SKIP_WORDS.search(fname):
        return None
    if _KIND_MS.search(fname):
        k = "rms"
    elif _KIND_QP.search(fname):
        k = "que"
    else:
        return None
    if spec == "wch":
        m = _UNIT.search(fname)
        if not m or m.group(2):
            return None
        return pearson_to_canonical(f"wch1{m.group(1)}", "01", k, ses, year)
    if spec == "4wch":
        m = _UNIT.search(fname)
        if m:
            if m.group(2):
                return None
            unit = int(m.group(1))
        else:
            m2 = re.search(r"4WCH([12])", fname, re.I)
            if not m2:
                return None
            unit = int(m2.group(1))
        if unit not in (1, 2):
            return None
        return f"4wch{unit}_{ses}{int(year) % 100:02d}_{'qp' if k == 'que' else 'ms'}.pdf"
    m = _PAPER.search(fname)
    if not m:
        return None
    n, letter, r = m.group(1), (m.group(2) or "").lower(), bool(m.group(3))
    if spec == "4ch1":
        return pearson_to_canonical("4ch1", f"{n}c{'r' if r else ''}", k, ses, year)
    if spec == "4ma1" and letter in ("h", "f"):
        return pearson_to_canonical("4ma1", f"{n}{letter}{'r' if r else ''}", k, ses, year)
    if spec == "9ch0" and not re.search(r"(?:^|[^a-z])as(?:[^a-z]|$)", fname, re.I):
        return pearson_to_canonical("9ch0", n, k, ses, year)
    return None


def series_links(cfg: dict, wanted: set, log=print) -> dict:
    """file name -> download link for the wanted (session, year) series, read from the series pages."""
    index = cfg.get("index")
    if not index:
        return {}
    try:
        cache = json.loads(SERIES_CACHE.read_text(encoding="utf-8")) if SERIES_CACHE.exists() else {}
    except Exception:
        cache = {}
    entry = cache.setdefault(index, {"index_read": 0, "series": {}, "pages": {}})
    now = time.time()
    s = _session()
    if now - entry.get("index_read", 0) > 86400 or not entry.get("series"):
        try:
            r = None
            for attempt in range(2):                  # the site is sometimes slow to answer
                try:
                    r = s.get(index, timeout=90)
                    break
                except (requests.ConnectionError, requests.Timeout):
                    if attempt:
                        raise
            r.raise_for_status()
            series = {}
            for href, slug, yr in SERIES_HREF_RE.findall(r.text):
                key = f"{SERIES_SLUG[slug.lower()]}{yr}"
                full = urljoin(index, href.replace("&amp;", "&"))
                series.setdefault(key, [])
                if full not in series[key]:
                    series[key].append(full)
            entry.update(series=series, index_read=now)
            log(f"{urlparse(index).netloc}: {len(series)} exam series listed")
        except Exception as e:
            log(f"{urlparse(index).netloc} could not be read ({e}) - using the other sites only")
    links = {}
    this_year = time.gmtime(now).tm_year
    for ses, year in sorted(wanted):
        for page in entry["series"].get(f"{ses}{year}", []):
            got = entry["pages"].get(page)
            stale = got is None or (int(year) >= this_year - 1 and now - got.get("read", 0) > 3 * 86400)
            if stale:
                try:
                    r = s.get(page, timeout=60)
                    r.raise_for_status()
                    files = {}
                    for url, spec, paper, kind in PEARSON_PDF_RE.findall(r.text):
                        if "/Modified-papers/" in url:
                            continue
                        name = pearson_to_canonical(spec, paper, kind, ses, int(year))
                        if name:
                            files.setdefault(name, url.replace("&amp;", "&"))
                    for url in PLAIN_PDF_RE.findall(r.text):      # newer series: descriptive names
                        if "/Modified-papers/" in url or "/Examiner-report/" in url or PEARSON_PDF_RE.search(f'href="{url}"'):
                            continue
                        name = plain_to_canonical(url, ses, int(year))
                        if name:
                            files.setdefault(name, url.replace("&amp;", "&"))
                    got = {"read": now, "files": files}
                    entry["pages"][page] = got
                    time.sleep(0.3)
                except Exception as e:
                    log(f"series page {page} failed ({e})")
                    continue
            links.update({k: v for k, v in got["files"].items() if k not in links})
    try:
        SERIES_CACHE.write_text(json.dumps(cache), encoding="utf-8")
    except OSError:
        pass
    return links


def download(files, log=print, progress=None, dest: Path = PAPERS, use_crawler=True, stop=None):
    """Download each file name, trying every source. Skips files already present.
    stop: optional callable; when it returns True the download ends after the current file."""
    src = load_sources()
    s = _session()
    crawled = None
    results = {"ok": [], "skipped": [], "missing": []}
    total = len(files)
    results["stopped"] = False
    dead = set()                                      # hosts that timed out or refused in this download
    series_map = {}
    if src.get("series_pages"):
        wanted = set()
        for f in files:
            m = parse_name(f) or {}
            if m.get("session") and m.get("year"):
                wanted.add((m["session"], int(m["year"])))
        if any(not ((dest / f).exists() and (dest / f).stat().st_size > 1000) for f in files):
            try:
                series_map = series_links(src["series_pages"], wanted, log=log)
            except Exception as e:                    # never let one site stop the download
                log(f"series pages failed: {e}")
    for i, f in enumerate(files):
        if stop and stop():
            results["stopped"] = True
            log(f"Stopped. {total - i} files were not tried.")
            break
        if progress:
            progress((i + 1) / total, f)
        target = dest / f
        if target.exists() and target.stat().st_size > 1000:
            results["skipped"].append(f)
            continue
        meta = parse_name(f) or {}
        fields = dict(file=f, year=meta.get("year", ""), file_q=quote(f))
        if SUBJECT == "maths":
            fields.update(url_fields_maths(meta))
        elif SUBJECT == "chem_edexcel":
            fields.update(url_fields_edexcel_chem(meta))
        elif SUBJECT == "chem_edexcel_linear":
            fields.update(url_fields_edexcel_chem_linear(meta))
        elif SUBJECT == "chem_edexcel_igcse":
            fields.update(url_fields_edexcel_chem_igcse(meta))
        elif SUBJECT == "chem_edexcel_igcse_modular":
            fields.update(url_fields_edexcel_chem_igcse_modular(meta))
        urls = [series_map[f]] if f in series_map else []
        for tpl in src.get("templates", []):
            try:
                urls.append(tpl.format(**fields))
            except (KeyError, IndexError):
                continue
        got = False
        for attempt in range(2):
            for url in urls:
                if stop and stop():
                    break
                host = urlparse(url).netloc
                if host in dead:                      # timed out / refused earlier in this download
                    continue
                try:
                    r = s.get(url, timeout=20)
                    if r.status_code == 200 and r.content[:5] == b"%PDF-":
                        part = target.with_name(target.name + '.part')       # whole file appears at once
                        part.write_bytes(r.content)
                        part.replace(target)
                        remember_source(f, url)
                        got = host
                        break
                except Exception as e:                # a site that can't be reached is skipped from now on
                    if isinstance(e, (requests.ConnectionError, requests.Timeout)):
                        dead.add(host)
                        log(f"{host} is not answering - skipped for the rest of this download")
                    continue
            if got or (stop and stop()):
                break
            # The index site is crawled only when every direct site is unreachable (a missing paper is usually
            # one that was never set, and crawling 150 pages for it would take minutes).
            all_dead = urls and all(urlparse(u).netloc in dead for u in urls)
            if use_crawler and all_dead and src.get("crawl_index") and SUBJECT not in (
                    "maths", "chem_edexcel", "chem_edexcel_linear", "chem_edexcel_igcse",
                    "chem_edexcel_igcse_modular"):
                if crawled is None:
                    log("No download site is answering - crawling the index site once ...")
                    try:
                        crawled = crawl_links(src["crawl_index"], log=log)
                    except Exception as e:
                        log(f"crawl failed: {e}")
                        crawled = {}
                if f in crawled:
                    urls = [crawled[f]]
                    dead.discard(urlparse(crawled[f]).netloc)
                    continue
            break
        if not got and stop and stop():               # stopped while trying this file: not "not found"
            results["stopped"] = True
            log(f"Stopped. {total - i} files were not tried.")
            break
        if got:
            results["ok"].append(f)
            log(f"✓ {f}  ({got})")
        else:
            results["missing"].append(f)
        time.sleep(0.15)
    return results


def local_papers(dest: Path = PAPERS):
    """All recognised qp/ms PDFs in the papers folder (sub-folders included)."""
    if SUBJECT == "maths":
        normalise_folder_maths(dest)      # give Pearson / PMT / any-named files the app's own names
    elif SUBJECT == "chem_edexcel":
        normalise_folder_edexcel_chem(dest)
    elif SUBJECT == "chem_edexcel_linear":
        normalise_folder_edexcel_chem_linear(dest)
    elif SUBJECT == "chem_edexcel_igcse":
        normalise_folder_edexcel_chem_igcse(dest)
    elif SUBJECT == "chem_edexcel_igcse_modular":
        normalise_folder_edexcel_chem_igcse_modular(dest)
    out = []
    for p in sorted(dest.rglob("*.pdf")):
        meta = parse_name(p.name)
        if meta:
            meta["path"] = str(p)
            out.append(meta)
    return out


# ---------------------------------------------------------------- download size estimate
# Typical sizes in KB (question paper, mark scheme), measured on real 2023-2024 papers. Papers already in the
# folder replace these with your own averages once there are at least 3 of a kind.
TYPICAL_KB = {"mcq": (400, 150), "mcq_core": (400, 150), "practical": (800, 260), "atp": (800, 250),
              "prac": (1250, 210), "pae": (2000, 275), "foundation": (720, 340),
              "u1": (950, 380), "u2": (1050, 420), "u3": (700, 310),
              "u4": (1150, 460), "u5": (1150, 460), "u6": (750, 320),
              "p1": (820, 450), "p2": (780, 430), "p3": (1100, 520),
              "as1": (720, 380), "as2": (720, 380)}
TYPICAL_KB_OTHER = (1150, 260)


def estimate_download(files, dest: Path = PAPERS) -> tuple[int, float]:
    """(number of files not in the folder yet, estimated size in KB) for a list of file names."""
    have = {p.name.lower(): p for p in dest.rglob("*.pdf")}
    samples = {}
    for p in have.values():
        m = parse_name(p.name)
        if m:
            samples.setdefault((m["category"], m["kind"]), []).append(p.stat().st_size / 1024)
    todo, kb = 0, 0.0
    for f in files:
        if f.lower() in have:
            continue
        m = parse_name(f) or {}
        key = (m.get("category"), m.get("kind", "qp"))
        mine = samples.get(key, [])
        if len(mine) >= 3:
            size = sum(mine) / len(mine)
        else:
            qp_kb, ms_kb = TYPICAL_KB.get(key[0], TYPICAL_KB_OTHER)
            size = qp_kb if key[1] == "qp" else ms_kb
        todo += 1
        kb += size
    return todo, kb
