"""Building a booklet from the Build step's settings, and reading it back for the Review step's page preview.

Every build writes <booklet>.review.json next to the PDFs: the settings it was built with and the page each
question landed on, so Review can show the real pages and rebuild with the same (or the new) settings.
"""
from __future__ import annotations

import json
from pathlib import Path

import pymupdf
import streamlit as st

from .config import DATA, OUTPUT

COVER = DATA / "cover_image"              # older single cover picture, used for paper types without their own
COVERS = DATA / "covers"                  # one print-ready (CMYK JPEG) cover per paper type: covers/<type>.jpg


PREFS = DATA / "build_settings.json"     # the Build step's last choices (name, watermark, title ...)


def load_prefs() -> dict | None:
    try:
        return json.loads(PREFS.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_prefs(settings: dict):
    """Called on every Build-step redraw; writes only when something changed."""
    txt = json.dumps(settings, sort_keys=True)
    try:
        if PREFS.exists() and PREFS.read_text(encoding="utf-8") == txt:
            return
        PREFS.parent.mkdir(parents=True, exist_ok=True)
        PREFS.write_text(txt, encoding="utf-8")
    except OSError:
        pass


def cover_file(category: str | None = None) -> Path | None:
    """The cover picture for a paper type (its own one, else the older shared one)."""
    own = COVERS / f"{category}.jpg" if category else None
    if own and own.exists():
        return own
    return COVER if COVER.exists() else None


def cover_bytes(category: str | None = None) -> bytes | None:
    f = cover_file(category)
    return f.read_bytes() if f else None


def save_cover(category: str, data: bytes) -> bytes:
    """Any picture (PNG, JPG, WebP, TIFF or a PDF page) -> stored as this paper type's CMYK cover."""
    from .cmyk import to_cmyk_jpeg
    out = to_cmyk_jpeg(data)
    COVERS.mkdir(parents=True, exist_ok=True)
    (COVERS / f"{category}.jpg").write_bytes(out)
    return out


def remove_cover(category: str):
    f = cover_file(category)
    if f:
        f.unlink(missing_ok=True)


def run_build(settings: dict, log=print, progress=None):
    """settings: what the Build step shows (see app_pages/build.py). Runs in a background job."""
    from .booklet import build
    from .sizing import grouping_of
    s = dict(settings)
    if (s.get("sizing") or {}).get("mode", "all") != "all" and not s.get("only"):
        from .sizing import plan
        if progress:
            progress(0.02, "choosing the questions")
        p = plan(s)
        if not p["uids"]:
            raise ValueError("No questions match these settings.")
        for c in p["chapters"]:
            if c["questions"]:
                log(f"{c['name']}: {c['pages']} pages, {c['questions']} questions")
        for n in p["notes"]:
            log(n)
        # kept with the booklet: "rebuild with the same settings" prints the same questions again
        s["only"], s["merged_chapters"] = p["uids"], p["merged_chapters"]
    if s.get("only"):
        s["newpage"] = True                         # page counts are per chapter, so each starts on its own page
        if s.get("merged_chapters"):
            s["topics"] = [ch for _, ch, _ in s["merged_chapters"]]
    settings = {**settings, **{k: s[k] for k in ("only", "merged_chapters") if s.get(k)}}
    if progress:
        progress(0.1, f"{len(s['topics'])} topics")
    qp, ms, stats = build(
        s["category"], s["topics"], tuple(s["years"]), s["sessions"], s["dups"], s["author"], s["wm"], s["op"],
        s["newpage"], s["title"], with_cover=s["with_cover"], per_topic_numbers=s["per_topic"],
        show_also=s["show_also"], divider_pages=s["dividers"], qr_mode=s["qr_mode"], qr_base_url=s["qr_url"],
        require_ms=s["require_ms"], drop_removed=s["drop_removed"], name_suffix=s["name_suffix"],
        cover_image=cover_bytes(s.get("cover_category") or s["category"]) if s.get("use_cover_image") else None,
        ms_cover_image=cover_bytes(s["ms_cover_category"]) if s.get("ms_cover_category") else None,
        grouping=grouping_of(s),                      # booklets from before groupings: every topic a chapter
        chapter_years=s.get("chapter_years"),
        periodic=bool(s.get("periodic")),
        only=s.get("only"))                           # hand-picked short booklet: just these questions         # chapters with their own years (e.g. Electrolysis 2016-2026)
    side = {"qp": qp.name, "ms": ms.name, "settings": settings,
            "pages": stats["pages"], "ms_pages": stats["ms_pages"],
            "questions": stats["questions"], "topics": stats["topics"], "ms_missing": stats["ms_missing"]}
    qp.with_name(qp.stem + ".review.json").write_text(json.dumps(side), encoding="utf-8")
    return qp, ms, stats


def history() -> list[dict]:
    """Every booklet in the output folder, newest first. Booklets from before the page preview existed have
    no .review.json; they are listed with what their file name tells."""
    out = []
    if not OUTPUT.exists():
        return out
    for qp in OUTPUT.glob("*.pdf"):
        if qp.stem.endswith("_MarkScheme"):
            continue
        ms = qp.with_name(qp.stem + "_MarkScheme.pdf")
        side = qp.with_name(qp.stem + ".review.json")
        d = {}
        if side.exists():
            try:
                d = json.loads(side.read_text(encoding="utf-8"))
            except Exception:
                d = {}
        d.update(qp=qp.name, ms=ms.name, qp_path=qp, ms_path=ms if ms.exists() else None,
                 made=qp.stat().st_mtime, size=qp.stat().st_size + (ms.stat().st_size if ms.exists() else 0),
                 previewable=bool(d.get("pages")) and ms.exists())
        extra = [p for p in OUTPUT.glob(qp.stem + "_QR_markschemes*")]
        d["extra"] = extra
        out.append(d)
    return sorted(out, key=lambda d: d["made"], reverse=True)


def delete_booklet(d: dict):
    import shutil
    for p in [d["qp_path"], d.get("ms_path"), d["qp_path"].with_name(d["qp_path"].stem + ".review.json"),
              *d.get("extra", [])]:
        if p and p.exists():
            shutil.rmtree(p) if p.is_dir() else p.unlink()


def folder_size(path: Path) -> tuple[int, int]:
    """(number of files, bytes) under a folder."""
    n = b = 0
    if path.exists():
        for f in path.rglob("*"):
            if f.is_file():
                n += 1
                b += f.stat().st_size
    return n, b


def latest(name: str | None = None) -> dict | None:
    """The newest booklet built for this subject (or the one called name), with its page map, or None."""
    if not OUTPUT.exists():
        return None
    if name:
        f = OUTPUT / (Path(name).stem + ".review.json")
        if f.exists():
            d = json.loads(f.read_text(encoding="utf-8"))
            if (OUTPUT / d["qp"]).exists() and (OUTPUT / d["ms"]).exists():
                d["qp_path"], d["ms_path"] = OUTPUT / d["qp"], OUTPUT / d["ms"]
                return d
    for f in sorted(OUTPUT.glob("*.review.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if (OUTPUT / d["qp"]).exists() and (OUTPUT / d["ms"]).exists():
            d["qp_path"], d["ms_path"] = OUTPUT / d["qp"], OUTPUT / d["ms"]
            return d
    return None


def page_count(path: Path) -> int:
    with pymupdf.open(path) as d:
        return d.page_count


@st.cache_data(show_spinner=False, max_entries=80)
def page_png(path: str, pno: int, mtime: float, zoom: float = 1.4) -> bytes:
    """One finished booklet page as a picture (mtime: a rebuilt file is drawn again)."""
    with pymupdf.open(path) as d:
        return d[pno].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png")


def fetch_and_build(files, settings: dict, log=print, progress=None, stop=None):
    """Build step in one go: download the missing papers of this type, prepare them, then build."""
    from .pipeline import download_and_prepare
    prog = progress or (lambda f, t="": None)
    res = download_and_prepare(files, log=log, progress=lambda f, t="": prog(0.75 * f, t), stop=stop)
    if res.get("stopped"):
        raise RuntimeError("stopped before building. The papers downloaded so far are kept; press the button "
                           "again to continue")
    log(f"Downloaded {len(res['ok'])} files ({len(res['missing'])} were never set). Building the booklet")
    return run_build(settings, log=log, progress=lambda f, t="": prog(0.75 + 0.25 * f, f"building {t}"))
