"""Cut questions out of question papers and the matching answers out of mark schemes.

Works on the vector PDF, so diagrams stay sharp. Every question is stored as a list
of "segments" = (page, x0, y0, x1, y1) rectangles in its source PDF.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from .config import is_mcq, DATA, SUBJECT, SYLLABUS, CHEMISTRY, CIE_CATEGORIES, EDEXCEL, SECTION_LETTERS

CLEAN = DATA / "clean_v4"   # bump when cleaning changes, so old copies are rebuilt
CLEAN.mkdir(parents=True, exist_ok=True)

SITE_MARKS = ("papacambridge", "dynamicpapers", "xtremepape", "gceguide", "physicsandmathstutor",
              "pmt.", "www.", "http", "savemyexams", "cienotes", "pastpapers.co", "papafy",
              "smartexamresources", "znotes")
FOOTER_MARKS = ("©", "cambridge international examinations 20", "cambridge assessment international education 20",
                "cambridge university press & assessment",
                "ucles", "turn over", "permission to reproduce", "is part of the cambridge",
                "is part of cambridge", "to avoid the issue of disclosure", "copyright acknowledgements",
                "page ", "cambridge assessment international education is part",
                "cambridge international examinations is part", "reasonable effort has been made")
FOOTER_ANYWHERE = ("permission to reproduce", "is part of the cambridge", "is part of cambridge",
                   "to avoid the issue of disclosure", "reasonable effort has been made",
                   "cambridge assessment international education is part",
                   "cambridge international examinations is part",
                   "pearson education limited. registered", "registered in england and wales no")
FOOTER_ALWAYS = ("total for paper is", "total for paper =", "total for paper",
                 "total for section")            # Edexcel: end of the last question / section
BARCODE_RE = re.compile(r"^\*[A-Z]\d{4,}")              # Edexcel page barcode  *P72790A0228*
CIE_BARCODE_RE = re.compile(r"^\*\s*\d{6,}\s*\*$")      # Cambridge RM Assessor page barcode  * 0019654997302 *
HEADER_MARKS = ("ucles", "mark scheme", "published", "syllabus", "page ", "igcse",
                "cambridge international", "cambridge university press & assessment",
                "0625/", "question answer marks", "may/june",
                "october/november", "oct/nov", "february/march", "feb/march")

QP_HEADER_MARKS = ("ucles", "0625/")     # question papers only carry a page number (+ stamps) at the top
if CIE_CATEGORIES:
    HEADER_MARKS = HEADER_MARKS + (f"{SYLLABUS}/", "as & a level", "as and a level")
    QP_HEADER_MARKS = ("ucles", f"{SYLLABUS}/")
# Chemistry papers carry pages that are never part of a question: the Periodic Table (at the end),
# "Important values, constants and standards" (9701), and lined "Additional page"s for overflow answers.
PERIODIC_RE = re.compile(r"PERIODIC\s+TABLE\s+OF\s+(?:THE\s+)?ELEMENTS")
DATA_PAGE_RE = re.compile(r"IMPORTANT\s+VALUES,?\s+CONSTANTS\s+AND\s+STANDARDS|^\s*DATA\s+SHEET")
EXTRA_PAGE_RE = re.compile(r"ADDITIONAL\s+PAGE|IF\s+YOU\s+USE\s+THE\s+FOLLOWING\s+LINED\s+PAGE")
SECTION_QNUM_RE = re.compile(r"^[AB]\s?(\d{1,2})(?:\s+\S|\s*$|\s*\()")
SECTION_MS_RE = re.compile(r"^[AB]\s?(\d{1,2})\*?\s*(?:\(|$|\s)")
QNUM_RE = re.compile(r"^(\d{1,2})(?:\s+\S|\s*$|\s*\()")
QNUM_EDX_RE = re.compile(r"^\*?(\d{1,2})(?:\s+\S|\s*$|\s*\()")
TURN_OVER_RE = re.compile(r"^\[?turn over\]?$", re.I)
ANSWER_LINE_RE = re.compile(r"^\d{1,2}\s*\.{3,}")       # numbered blank answer line: "2  ..........."
PSYCH_DIVIDER_RE = re.compile(
    r"^(?:section\s+[a-d](?:\s*:\s*.*)?|"
    r"(?:clinical|consumer|health|organisational)\s+psychology|"
    r"psychology\s+and\s+(?:abnormality|consumer\s+behaviour|health|organisations)|"
    r"(?:answer|you\s+must\s+answer)\s+(?:all|one|two|questions)\b.*)$",
    re.I,
)
EDEXCEL_CHEM_DIVIDER_RE = re.compile(
    r"^(?:section\s+[abc]\b|total\s+for\s+section\s+[abc]\s*=|use\s+this\s+space\s+for\s+any\s+rough\s+working)",
    re.I,
)
MS_LABEL_RE = re.compile(r"^(\d{1,2})\*?\s*(?:\(|$|\s)")
# also "10ai" / "3bii" written without spaces or brackets (4CH1 June 2019)
MS_LABEL_EDX_RE = re.compile(r"^\*?(\d{1,2})\*?\s*(?:\(|[a-h](?:[ivx]{1,4})?(?:\(|\)|$|\s)|$|\s)")
# words that only ever belong to the repeated "Question number | Answer | Notes | Marks" header
MS_HEADER_WORDS = {"question", "number", "answer", "answers", "notes", "note",
                   "mark", "marks", "additional", "guidance", "q", "total"}
# the reference pages at the back of Cambridge practical papers (0620 Paper 6, 9701 Paper 3). Only the start of the
# page counts: real questions also say "see the Qualitative Analysis Notes".
QA_NOTES_RE = re.compile(
    r"^\W*(?:notes\s+for\s+use\s+in\s+)?qualitative\s+analysis(?:\s+notes)?\s+(?:key|\[|1\b|tests?\s+for|reactions?\s+of)"
    r"|^\W*(?:\d\s+)?(?:reactions\s+of\s+(?:aqueous\s+)?(?:cations|anions)\s+(?:ion|cation|anion)\b"
    r"|tests?\s+for\s+(?:aqueous\s+)?(?:cations|anions|gases)\s+(?:ion|cation|anion|gas)\b)", re.I)
# a results-table row: nothing but numbers after the first one ("3 25.0 12.50 12.50 5.00")
TABLE_ROW_RE = re.compile(r"^\d{1,2}(?:\s+[\d.]+){2,}\s*$")
# 9701 Paper 1 up to 2021, Section B: "which of 1, 2 and 3 are correct?". The table saying what A, B, C and D mean is
# printed once at the top of each page, above the questions it belongs to (not after the question before it).
SECTION_B_RE = re.compile(r"^section\s+b$", re.I)
KEY_START_RE = re.compile(r"^the\s+responses\s+a\s+to\s+d\s+should\s+be\s+selected", re.I)
KEY_END_RE = re.compile(r"^no\s+other\s+combination\s+of\s+statements", re.I)
KEY_NOTE_RE = re.compile(r"^use\s+of\s+the\s+data\s+booklet\s+may\s+be\s+appropriate", re.I)
PAGE_NO_RE = re.compile(r"^page\s|page\s+\d+\s+of\s+\d+")
CONTROL = "".join(map(chr, range(33)))                  # control characters and the space
MCQ_KEY_RE = re.compile(r"(?<![\d.])(\d{1,2})\s+([ABCD])(?![A-Za-z])")


# ---------------------------------------------------------------- helpers
@dataclass
class Line:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    first: str
    bold: bool
    size: float


@dataclass
class PageInfo:
    w: float
    h: float
    lines: list = field(default_factory=list)      # content lines (header/footer removed)
    top: float = 0
    bottom: float = 0
    blank: bool = False
    rects: list = field(default_factory=list)      # drawing / image rects
    faint: list = field(default_factory=list)      # the ones that are see-through (download-site watermarks)
    headers: list = field(default_factory=list)    # table header rows (mark schemes)
    dividers: list = field(default_factory=list)   # section / specialist option heading y0s (9990 Psychology)
    formulae: bool = False                         # Edexcel formulae sheet (never part of a question)
    scanned: bool = False                          # page is only a picture (no text to read)
    frame: object = None                           # Edexcel page frame (the box around the writing area)


def local_path(src: str) -> str:
    """The database keeps the full path a paper had on the computer that processed it (C:\\Users\\... or
    /Users/...). When the folder is synced to another computer, find the same file in this computer's folder."""
    if not src or Path(src).exists():
        return src
    name = re.split(r"[\\/]", src)[-1]
    if (CLEAN / name).exists():
        return str(CLEAN / name)
    from .config import PAPERS
    if (PAPERS / name).exists():          # clean copy not synced: rebuild it from the paper
        return clean_copy(str(PAPERS / name))
    return src


def clean_copy(src: str) -> str:
    """Copy of the PDF with download-site stamps (www..., PMT, ...) removed."""
    out = CLEAN / Path(src).name
    if out.exists() and out.stat().st_mtime >= Path(src).stat().st_mtime:
        return str(out)
    doc = pymupdf.open(src)
    if any(pg.rotation for pg in doc):
        # redraw rotated (landscape) pages upright so text reads left-to-right with normal coordinates
        upright = pymupdf.open()
        for i in range(len(doc)):
            pg = doc[i]
            r = pg.rotation
            if not r:
                upright.insert_pdf(doc, from_page=i, to_page=i)
                continue
            pg.set_rotation(0)
            w, h = (pg.rect.height, pg.rect.width) if r in (90, 270) else (pg.rect.width, pg.rect.height)
            np_ = upright.new_page(width=w, height=h)
            np_.show_pdf_page(np_.rect, doc, i, rotate=-r)
        doc.close()
        doc = upright
    # download-site stamps: the same image at the same spot on most pages -> remove it
    from collections import Counter
    spots, n = Counter(), len(doc)
    for page in doc:
        seen = set()
        for im in page.get_image_info(xrefs=True):
            key = tuple(round(v) for v in im["bbox"])
            if im.get("xref") and key not in seen:
                seen.add(key)
                spots[key] += 1
    if n >= 4:
        stamp_spots = {k for k, c in spots.items() if c >= 0.6 * n}
        done = set()
        for page in doc:
            for im in page.get_image_info(xrefs=True):
                key = tuple(round(v) for v in im["bbox"])
                if key in stamp_spots and im["xref"] not in done:
                    try:
                        page.delete_image(im["xref"])
                        done.add(im["xref"])
                    except Exception:
                        pass
    for page in doc:
        hit = False
        for b in page.get_text("dict")["blocks"]:
            for ln in b.get("lines", []):
                t = "".join(s["text"] for s in ln["spans"]).strip()
                tl = t.lower().replace(" ", "")
                if not t:
                    continue
                if any(m in tl for m in SITE_MARKS) or t.strip() in ("PMT", "PMTPMT"):
                    page.add_redact_annot(pymupdf.Rect(ln["bbox"]), fill=False)
                    hit = True
        if hit:
            try:
                page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                                      graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
            except TypeError:
                page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE)
    doc.save(str(out), garbage=3, deflate=True)
    doc.close()
    return str(out)


def _is_bold(span) -> bool:
    return bool(span["flags"] & 16) or "bold" in span["font"].lower() or "black" in span["font"].lower()


def page_info(page, is_ms=False) -> PageInfo:
    w, h = page.rect.width, page.rect.height
    info = PageInfo(w=w, h=h)
    raw = []
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            dx, dy = ln["dir"]
            if abs(dy) > 0.1:              # vertical margin text
                continue
            spans = [s for s in ln["spans"] if s["text"].strip()]
            if not spans:
                continue
            text = " ".join(s["text"].strip() for s in spans)
            x0, y0, x1, y1 = ln["bbox"]
            # some papers print an invisible control character before the question number ("\x07 2")
            head = next((s for s in spans if s["text"].strip(CONTROL)), spans[0])
            raw.append(Line(x0, y0, x1, y1, text, head["text"].strip(CONTROL) or head["text"].strip(),
                            _is_bold(head), head["size"]))
    top, bottom = 0.035 * h, 0.955 * h
    content = []
    for L in raw:
        tl = L.text.lower()
        xc = (L.x0 + L.x1) / 2
        hdr_marks = HEADER_MARKS if is_ms else QP_HEADER_MARKS
        if L.y1 < 0.12 * h and (
            (L.text.isdigit() and abs(xc - w / 2) < 60 and L.y1 < 0.08 * h) or any(m in tl for m in hdr_marks)
            or any(m in tl.replace(" ", "") for m in SITE_MARKS)
            or CIE_BARCODE_RE.match(L.text)
            or (L.size <= 6 and L.y1 < 0.10 * h and any(ord(c) < 32 for c in L.text))):
            top = max(top, L.y1 + 1)
            continue
        if any(m in tl for m in FOOTER_ALWAYS):
            bottom = min(bottom, L.y0 - 1)
            continue
        # "plot the rate on the grid on page 5" near the bottom is part of a question, not a footer
        says_page = not is_ms and not EDEXCEL and not PAGE_NO_RE.search(tl)
        if L.y0 > 0.80 * h and (any(m in tl for m in FOOTER_MARKS if not (says_page and m == "page ")) or
                                any(m in tl.replace(" ", "") for m in SITE_MARKS) or
                                BARCODE_RE.match(L.text) or
                                (EDEXCEL and all(ord(c) >= 0xe000 or c.isspace() for c in L.text)) or
                                (L.size <= 6 and L.y0 > 0.92 * h and any(ord(c) > 127 for c in L.text)) or
                                (L.text.isdigit() and L.y0 > 0.93 * h and
                                 (abs(xc - w / 2) < 60 or EDEXCEL))):
            bottom = min(bottom, L.y0 - 1)
            continue
        if EDEXCEL and "do not write in this area" in tl:
            continue
        if L.y0 > 0.35 * h and any(m in tl for m in FOOTER_ANYWHERE):
            bottom = min(bottom, L.y0 - 1)
            continue
        content.append(L)
    info.headers = []
    if is_ms:  # the repeated table header row ("Question [Number] Answer [Additional Guidance] Mark(s)")
        rows = {}
        for L in content:
            rows.setdefault(round(L.y0 / 3), []).append(L)
        header_words = {"question", "number", "answer", "answers", "notes", "note", "mark",
                        "marks", "additional", "guidance", "q", "total"}
        for key, ls in rows.items():
            t = " ".join(x.text.lower() for x in ls)
            words = set(re.findall(r"[a-z]+", t))
            # Full header ("Question number | Answer | Notes | Marks") or a continuation-page header
            # that drops the Question column and prints only "Answer Notes Marks".
            full = (("question" in t or re.search(r"(?:^|\s)q(?:\s|$)", t)) and "answer" in t
                    and ("mark" in t or "guidance" in t))
            partial = (words and words <= header_words and "answer" in words
                       and bool(words & {"notes", "mark", "marks", "guidance"}))
            if full or partial:
                y0, y1 = min(x.y0 for x in ls), max(x.y1 for x in ls)
                info.headers.append((y0, y1))
        if EDEXCEL:
            # Edexcel IAL Chemistry splits "Question / Number" across two lines vertically centred with "Answer | Mark"
            for L in content:
                if L.text.strip().lower() in ("question", "question number"):
                    near = [x for x in content if -6 <= (x.y0 - L.y0) <= 22]
                    # only the header words themselves: a nearby first answer row must not stretch the band
                    band = [x for x in near if x.text.strip().lower() in header_words]
                    # a first answer row that sits close under the header ("2 (a) ...") is not part of it
                    label_ys = [x.y0 for x in near if x.y0 - L.y0 > 6 and MS_LABEL_EDX_RE.match(x.text.strip())]
                    band = [x for x in band if not any(abs(x.y0 - ly) < 4 for ly in label_ys)]
                    t = " ".join(x.text.lower() for x in band)
                    if "answer" in t and ("mark" in t or "guidance" in t):
                        y0, y1 = min(x.y0 for x in band), max(x.y1 for x in band)
                        for i, (a_, b_) in enumerate(info.headers):
                            if abs(a_ - y0) < 6:
                                # the loose row grouping above often misses the second line of the
                                # stacked "Question / Number" cell; widen the band to cover it
                                info.headers[i] = (min(a_, y0), max(b_, y1))
                                break
                        else:
                            info.headers.append((y0, y1))
        # A header band must stop before the first answer row of its table. Some bands were stretched
        # by a nearby sub-part label ("1(a)(ii)") or answer stem, which then clipped that row when
        # the crop resumed below the header.
        cleaned = []
        for a_, b_ in info.headers:
            hw = [L.y1 for L in content
                  if a_ - 1 <= L.y0 <= b_ + 1 and L.text.strip().lower() in header_words]
            if hw:
                b_ = min(b_, max(hw))
            labels = [L.y0 for L in content
                      if a_ < L.y0 < b_ + 1 and MS_LABEL_EDX_RE.match(L.text.strip())]
            if labels:
                b_ = min(b_, min(labels) - 3)
            cleaned.append((a_, b_))
        info.headers = cleaned
        # Only the FIRST table header marks where the real content starts. Edexcel IAL schemes often
        # repeat the header lower down the same page for a second table (Q1(a)(i) is above the repeat);
        # treating the last one as the page top silently dropped those first answer rows.
        first_hdr = min(((a, b) for a, b in info.headers if a < 0.25 * h), default=None)
        if first_hdr:
            top = max(top, first_hdr[1] + 1)
        hdr = info.headers
        content = [L for L in content if not any(a - 1 <= L.y0 and L.y1 <= b + 1 for a, b in hdr)]
    if not is_ms and not EDEXCEL:
        # Text boxes are taller than the letters, so a last answer line or "[3]" printed right above the footer
        # overlaps the footer's box by a few points. It still belongs to the question.
        low = [L.y1 for L in content if L.y0 < bottom - 6 and bottom + 1 < L.y1 < bottom + 6
               and any(c.isalnum() or c == "." for c in L.text)]
        if low:
            bottom = max(low) - 0.9
    info.top, info.bottom = top, bottom
    tol = 5 if EDEXCEL else 1      # Edexcel's first answer row can touch the header row
    info.lines = [L for L in content if L.y0 >= top - tol and L.y1 <= bottom + 1]
    if SUBJECT == "psych_a":
        info.dividers = sorted(L.y0 for L in info.lines if PSYCH_DIVIDER_RE.match(L.text.strip()))
    elif SUBJECT in ("chem_edexcel", "chem_edexcel_linear"):
        info.dividers = sorted(L.y0 for L in info.lines if EDEXCEL_CHEM_DIVIDER_RE.match(L.text.strip()))
    txt = " ".join(L.text for L in info.lines).upper()
    info.blank = ("BLANK PAGE" in txt and len(info.lines) <= 3) or not info.lines
    if not is_ms and not EDEXCEL and info.lines and all(TURN_OVER_RE.match(L.text.strip()) for L in info.lines):
        info.blank = True                             # Cambridge 2026: an empty page that only says "Turn over"
    if not info.lines and SUBJECT in ("maths", "chem_edexcel_igcse", "chem_edexcel_igcse_modular"):
        # a page that is one big picture (scanned page in some downloaded PDFs) is not blank
        area = sum(pymupdf.Rect(im["bbox"]).get_area() for im in page.get_image_info())
        if area > 0.5 * w * h:
            info.blank, info.scanned = False, True
    info.formulae = "FORMULAE SHEET" in txt[:400] or (SUBJECT == "maths_cie" and "LIST OF FORMULAS" in txt[:400])
    if CHEMISTRY and not is_ms and not info.blank:
        if len(info.lines) <= 4 and not EDEXCEL:     # the table is printed sideways: its text is not among the (level) lines
            txt = page.get_text().upper()
        if PERIODIC_RE.search(txt) and ("LANTHANOID" in txt or "ACTINOID" in txt or "LANTHANIDE" in txt or "ACTINIDE" in txt):
            info.formulae = True
        elif QA_NOTES_RE.search(txt[:300]) and SUBJECT in ("chem_o", "chem_a"):
            info.formulae = True
        elif DATA_PAGE_RE.search(txt[:300]) or (EXTRA_PAGE_RE.search(txt[:300]) and len(info.lines) <= 6):
            info.formulae = True
    for d in page.get_drawings():
        r = d.get("rect")
        if EDEXCEL and r is not None and r.width > 0.75 * w and r.height > 0.75 * h:
            if info.frame is None or r.get_area() > info.frame.get_area():
                info.frame = pymupdf.Rect(r)
        if r is None or r.is_empty and r.width == 0 and r.height == 0:
            continue
        if r.height > 0.7 * h or r.width > 0.97 * w:   # page frames
            continue
        info.rects.append(pymupdf.Rect(r))
        if (d.get("fill_opacity") or 1) < 0.5:
            info.faint.append(info.rects[-1])
    for im in page.get_image_info():
        r = pymupdf.Rect(im["bbox"])
        if r.height < 0.85 * h:
            info.rects.append(r)
    return info


def _with_strokes(info: PageInfo, u, region):
    """Grow u by the perfectly vertical / horizontal strokes touching it (chemical bonds, table borders). They have
    no area, so they are "empty" rectangles. The long rule above the copyright note is not part of a question."""
    strokes = sorted((r for r in info.rects if (r.width < 0.01 or r.height < 0.01) and r.width < 0.75 * info.w
                      and r.y0 >= region.y0 and r.y1 <= region.y1), key=lambda r: r.y0)
    u = pymupdf.Rect(u)
    for r in strokes:
        if r.y0 <= u.y1 + 4:
            u.y1 = max(u.y1, r.y1)
    for r in reversed(strokes):
        if r.y1 >= u.y0 - 4:
            u.y0 = min(u.y0, r.y0)
    return u


def _widen(info: PageInfo, r):
    """Widen a crop for graphs that reach into the page margins, with their axis labels."""
    lo, hi = 0.03 * info.w, 0.97 * info.w
    solid = [o for o in info.rects if not any(o is f for f in info.faint)]
    inside = [o for o in [*info.lines, *solid] if o.y0 >= r.y0 - 1 and o.y1 <= r.y1 + 1
              and o.x0 >= lo and o.x1 <= hi]
    return pymupdf.Rect(max(lo, min([r.x0, *(o.x0 - 2 for o in inside)])), r.y0,
                        min(hi, max([r.x1, *(o.x1 + 2 for o in inside)])), r.y1)


def trim(info: PageInfo, x0, y0, x1, y1, pad=3.0, strokes=False):
    """Shrink a region to the content actually inside it. None if empty. strokes: see _with_strokes."""
    region = pymupdf.Rect(x0, max(y0, info.top - 2), x1, min(y1, info.bottom + 1))
    if region.height < 4:
        return None
    u = pymupdf.Rect()
    has_text = False
    for L in info.lines:
        r = pymupdf.Rect(L.x0, L.y0, L.x1, L.y1)
        if r.y0 >= region.y0 - 1 and r.y1 <= region.y1 + 1 and r.x1 > region.x0 and r.x0 < region.x1:
            u |= r & region
            has_text = True
    for r in info.rects:
        rr = r & region
        if not rr.is_empty and rr.height + rr.width > 2:
            u |= rr
    if u.is_empty or (u.height < 6 and not has_text):
        return None
    if strokes:
        u = _with_strokes(info, u, region)
    u = pymupdf.Rect(region.x0, u.y0 - pad, region.x1, u.y1 + pad) & region
    return u if u.height >= 4 else None


def seg_text(info: PageInfo, rect) -> str:
    out = []
    for L in info.lines:
        if L.y0 >= rect.y0 - 1 and L.y1 <= rect.y1 + 1:
            out.append(L.text)
    return "\n".join(out)


def ahash(doc, seg, n=16) -> str:
    """Tiny average-hash of a region (used to spot duplicated diagram-only questions)."""
    p, x0, y0, x1, y1 = seg
    page = doc[p]
    r = pymupdf.Rect(x0, y0, x1, y1)
    z = min(2.0, max(0.2, 64 / max(r.width, 1)))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), clip=r, colorspace=pymupdf.csGRAY, alpha=False)
    W, H, s = pix.width, pix.height, pix.samples
    if W < n or H < n:
        return ""
    cells = []
    for gy in range(n):
        for gx in range(n):
            xs, xe = gx * W // n, (gx + 1) * W // n
            ys, ye = gy * H // n, (gy + 1) * H // n
            tot = cnt = 0
            for yy in range(ys, ye, max(1, (ye - ys) // 3)):
                row = yy * W
                for xx in range(xs, xe, max(1, (xe - xs) // 3)):
                    tot += s[row + xx]
                    cnt += 1
            cells.append(tot / max(cnt, 1))
    avg = sum(cells) / len(cells)
    bits = "".join("1" if c < avg else "0" for c in cells)
    return f"{int(bits, 2):064x}"


# ---------------------------------------------------------------- question papers
def _qp_candidates(infos, strict: bool, letters: bool = False, skip_rows: bool = False,
                   max_x: float | None = None):
    """Question starts in order. A number that can't be read is skipped (the next one is accepted
    when it sits exactly in the question-number column), so one miss doesn't lose the rest.
    skip_rows: a number followed only by more numbers on the same printed line is a table row, not a question.
    max_x: numbers further right than this are not question numbers."""
    expected, starts, xs, sizes = 1, [], [], []
    last_p = 0
    for p, info in enumerate(infos):
        if p == 0 or info.blank or info.formulae:
            continue
        for L in sorted(info.lines, key=lambda l: (round(l.y0, 1), l.x0)):
            if L.x0 > 0.16 * info.w or (max_x is not None and L.x0 > max_x):
                continue
            if ANSWER_LINE_RE.match(L.text):
                continue
            qrx = QNUM_EDX_RE if EDEXCEL else QNUM_RE
            # Edexcel extended-writing questions print "*7"; in some PDFs the star is its own (non-bold) text
            # piece, so the line reads "* 7 ..." - join them so the question is not merged into the one before
            star_split = EDEXCEL and L.first == "*" and bool(re.match(r"^\*\s+\d{1,2}\b", L.text))
            first = ("*" + L.text[1:].lstrip()).split()[0] if star_split else L.first
            text = ("*" + L.text[1:].lstrip()) if star_split else L.text
            m = qrx.match(first) or (qrx.match(text) if first.lstrip("*").isdigit() else None)
            if not m and letters and L.first[:1] in ("A", "B"):
                # O Level Paper 2: A1 ... B7 (a space is only allowed when the letter is printed on its own)
                m = SECTION_QNUM_RE.match(L.text if L.first in ("A", "B") else L.first)
                if m and L.first not in ("A", "B") and not re.match(r"^[AB]\d", L.first):
                    m = None
            if not m:
                continue
            n = int(m.group(1))
            if strict and not (L.bold or star_split):
                continue
            if L.size < 8:
                continue
            if skip_rows:
                row = " ".join(o.text for o in sorted(info.lines, key=lambda o: o.x0) if abs(o.y0 - L.y0) < 4)
                if TABLE_ROW_RE.match(row):
                    continue
            if len(xs) >= 2 and L.x0 > max(xs[:2]) + 10.0:
                continue                  # indented table/column number (e.g. "experiment 3, 4, 5" in ATP)
            scanned_between = sum(1 for q in range(last_p + 1, p) if infos[q].scanned)
            if n == expected:
                pass
            elif scanned_between and expected < n <= expected + scanned_between:
                pass                      # the questions in between are scanned pictures
            elif n in (expected + 1, expected + 2) and len(xs) >= 3:
                col = sorted(xs)[len(xs) // 2]
                size = sorted(sizes)[len(sizes) // 2]
                if abs(L.x0 - col) > 2.5 or abs(L.size - size) > 0.6:
                    continue
            else:
                continue
            starts.append((p, L.y0, n))
            last_p = p
            xs.append(L.x0)
            sizes.append(L.size)
            expected = n + 1
    return starts


def _fill_from_scanned(starts, infos):
    """Missing question numbers that sit on scanned (picture-only) pages: each such page between the
    questions before and after the gap starts the next missing question."""
    if not any(i.scanned for i in infos):
        return starts, 0
    out, added = [], 0
    ends = starts + [(len(infos), 0, None)]
    prev_n, prev_p = 0, 0
    for p, y, n in ends:
        if n is None:
            n = max([s[2] for s in starts] or [0]) + 1 + sum(1 for i in infos[prev_p + 1:] if i.scanned)
        missing = list(range(prev_n + 1, n))
        pages = [q for q in range(prev_p + 1, p) if infos[q].scanned]
        if prev_n and missing and pages and len(pages) > len(missing):
            # the question before is not finished on its text pages -> its last part is the first picture page
            done = any(f"total for question {prev_n} " in " ".join(L.text.lower() for L in infos[q].lines) + " "
                       for q in range(prev_p, pages[0]))
            if not done:
                pages = pages[1:]
        if prev_n and missing and pages:
            for m, q in zip(missing, pages):
                out.append((q, infos[q].top, m))
                added += 1
        if p < len(infos):
            out.append((p, y, n))
        prev_n, prev_p = n, p
    out.sort(key=lambda s: (s[0], s[1]))
    return out, added


def _response_key(info):
    """The Section B answer key on this page: (block top, key top, key bottom, block bottom), or None. The block is
    the key plus the section's heading and instructions around it."""
    start = next((L for L in info.lines if KEY_START_RE.match(L.text)), None)
    end = next((L for L in info.lines if start and L.y0 > start.y0 and KEY_END_RE.match(L.text)), None)
    if not end:
        return None
    head = [L.y0 for L in info.lines if L.y0 < start.y0 and SECTION_B_RE.match(L.text.strip())]
    foot = [L.y1 for L in info.lines if 0 < L.y0 - end.y0 < 45 and KEY_NOTE_RE.match(L.text)]
    return max(head, default=start.y0), start.y0, end.y1, max(foot, default=end.y1)


def extract_qp(path: str, category: str, n_expected: int | None = None):
    """Return list of dicts {qnum, segs, text, ahash} for one question paper.

    n_expected: how many questions the mark scheme has. When the bold question numbers, without the rows of
    results tables, give exactly that many, they are used."""
    src = clean_copy(path)
    doc = pymupdf.open(src)
    infos = [page_info(pg) for pg in doc]
    letters = SECTION_LETTERS and not is_mcq(category)
    strict = _qp_candidates(infos, True, letters)
    loose = _qp_candidates(infos, False, letters)
    if is_mcq(category):
        starts = strict if len(strict) == 40 or len(strict) >= len(loose) else loose
    else:
        def _gapless(st):
            ns = [n for _, _, n in st]
            return bool(ns) and ns == list(range(1, len(ns) + 1))
        # bold numbers 1, 2, 3 ... with none missing win over a longer list that skips numbers or hijacks
        # bold starts with non-bold scale/table entries (e.g. experiment rows 3, 4, 5, 6 in Paper 6 ATP)
        loose_set = {(p, round(y, 1), n) for p, y, n in loose}
        strict_hijacked = any((p, round(y, 1), n) not in loose_set for p, y, n in strict)
        column = []
        if not strict and loose and not EDEXCEL and not letters:
            # No bold number anywhere (all fonts of the PDF merged into one, 0610 w25/41): the question numbers are
            # the ones furthest left. The rows of a key or results table sit further right.
            edge = min((L.x0 for i in infos[1:] for L in i.lines if QNUM_RE.match(L.first)), default=0.0)
            column = _qp_candidates(infos, False, max_x=edge + 8.0)
        no_rows = _qp_candidates(infos, True, letters, skip_rows=True) if n_expected else []
        if no_rows and len(no_rows) == n_expected and _gapless(no_rows):
            starts = no_rows
        elif len(column) >= 3 and _gapless(column):
            starts = column
        elif not EDEXCEL and len(strict) == len(loose) and _gapless(strict):
            starts = strict                   # a line starting "2 mol dm-3 NaOH" is not Question 2
        elif len(strict) >= 3 and _gapless(strict) and (not _gapless(loose) or strict_hijacked):
            starts = strict
        else:
            starts = strict if len(strict) >= 3 and len(strict) >= len(loose) - 1 else loose
    warnings = []
    starts, n_scan = _fill_from_scanned(starts, infos)
    if n_scan:
        warnings.append(f"{n_scan} question(s) are scanned pictures (no text) - choose their topic by hand in Review")
    got = [n for _, _, n in starts]
    gaps = [n for n in range(1, (max(got) if got else 0) + 1) if n not in got]
    if gaps:
        warnings.append(f"could not find Q{', Q'.join(map(str, gaps))} (merged into the question before)")
    if is_mcq(category) and len(starts) != 40:
        warnings.append(f"found {len(starts)} MCQ questions (expected 40)")
    if not starts:
        doc.close()
        return src, [], ["no question numbers detected"]
    last_page = max(i for i, inf in enumerate(infos) if not inf.blank and not inf.formulae)
    from collections import Counter
    frames = Counter(tuple(round(v) for v in i.frame) for i in infos if i.frame is not None)
    doc_frame = pymupdf.Rect(frames.most_common(1)[0][0]) if frames else None
    keys = {i: k for i, inf in enumerate(infos) if (k := _response_key(inf))} if is_mcq(category) else {}
    out = []
    for i, (p, y, n) in enumerate(starts):
        if i + 1 < len(starts):
            pe, ye = starts[i + 1][0], starts[i + 1][1]
        else:
            pe, ye = last_page, 1e9
        segs, texts = [], []
        for pg in range(p, pe + 1):
            inf = infos[pg]
            if inf.blank or inf.formulae:
                continue
            ytop = y - 3 if pg == p else inf.top
            ybot = ye - 3 if pg == pe else inf.bottom
            for d_ in inf.dividers:           # stop before a new section / specialist option heading
                if ytop < d_ < ybot:
                    ybot = d_ - 3
                    break
            if pg in keys:                    # the answer key belongs to the questions below it, not to this one
                k_top, _, _, k_bottom = keys[pg]
                if ytop < k_top - 3 and pg == p:
                    ybot = min(ybot, k_top - 3)
                elif ytop < k_bottom:
                    ytop = k_bottom + 2
            if ybot - ytop < 6:
                continue
            # Edexcel pages have a frame around the writing area: crop just inside it
            fr = inf.frame or doc_frame
            if fr is not None:
                X0, X1 = fr.x0 + 3, fr.x1 - 3
            else:
                xl, xr = (0.064, 0.936) if EDEXCEL else (0.055, 0.945)
                X0, X1 = xl * inf.w, xr * inf.w
            if inf.scanned:      # whole page picture: keep it inside the frame, without barcode / page number
                if fr is not None:
                    r = pymupdf.Rect(X0, fr.y0 + 2, X1, fr.y1 - 2)
                else:
                    r = pymupdf.Rect(X0, 0.045 * inf.h, X1, 0.93 * inf.h)
            else:
                r = trim(inf, X0, ytop, X1, ybot, strokes=not EDEXCEL)
                if r is not None and not EDEXCEL:
                    r = _widen(inf, r)
            if r is None:
                continue
            segs.append([pg, round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1)])
            texts.append(seg_text(inf, r))
        if not segs:
            continue
        own = max((pg for pg in keys if (pg, keys[pg][1]) < (p, y)), default=None)
        if own is not None:                   # Section B: every question gets the key (left out of its text)
            inf = infos[own]
            r = trim(inf, 0.055 * inf.w, keys[own][1] - 3, 0.945 * inf.w, keys[own][2] + 3)
            segs.append([own, round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1)])
        text = re.sub(r"^\s*(?:[AB]\s?)?%d\b\s*" % n if letters else r"^\s*%d\b\s*" % n, "", "\n".join(texts))
        out.append({"qnum": n, "segs": segs, "text": text,
                    "ahash": ahash(doc, segs[0]) if segs else ""})
    doc.close()
    return src, out, warnings


# ---------------------------------------------------------------- mark schemes
def extract_ms_mcq(path: str):
    """Answer key: pair every question number (1-40) with the nearest A-D to its right on the same line."""
    src = clean_copy(path)
    doc = pymupdf.open(src)
    answers = {}
    for page in doc:
        words = page.get_text("words")
        nums = [w for w in words if re.fullmatch(r"\d{1,2}", w[4]) and 1 <= int(w[4]) <= 40]
        keys = [w for w in words if re.fullmatch(r"[ABCD]", w[4])]
        for n in nums:
            yc = (n[1] + n[3]) / 2
            h = max(n[3] - n[1], 6)
            best, bd = None, 1e9
            for k in keys:
                if abs((k[1] + k[3]) / 2 - yc) > 0.6 * h:
                    continue
                dx = k[0] - n[2]
                if 0 <= dx < 200 and dx < bd:
                    best, bd = k, dx
            if best is None:
                row = " ".join(w[4] for w in words if abs((w[1] + w[3]) / 2 - yc) < 0.6 * h).lower()
                if "discount" in row:                    # question removed by Cambridge: no answer
                    answers.setdefault(int(n[4]), "Discounted")
                continue
            # the letter must belong to this number, not to a nearer number further right
            between = [m for m in nums if m is not n and abs((m[1] + m[3]) / 2 - yc) <= 0.6 * h
                       and n[2] <= m[0] < best[0]]
            if between:
                continue
            q = int(n[4])
            answers.setdefault(q, best[4])
    doc.close()
    return src, answers


def _first_column_edge(page):
    """x of the first vertical divider inside a mark-scheme table (None if the page has no table lines)."""
    xs = []
    h = page.rect.height
    w = page.rect.width
    for d in page.get_drawings():
        for it in d["items"]:
            if it[0] == "l":
                p1, p2 = it[1], it[2]
                if abs(p1.x - p2.x) < 1.5 and abs(p1.y - p2.y) > 8:
                    xs.append(p1.x)
            elif it[0] == "re":
                r = it[1]
                if r.width < 2.5 and 8 < r.height < 0.9 * h:      # thin filled rectangle = a ruled line
                    xs.append(r.x0)
    xs = sorted(set(round(x) for x in xs if x > 0.055 * w))   # ignore the page frame / margin banner
    if len(xs) < 2:
        return None
    left = xs[0]
    nxt = [x for x in xs if x > left + 8]
    return nxt[0] if nxt else None


def _vertical_rules(page):
    """Vertical table lines on a page as (x, y0, y1), for finding the column divider at a given height."""
    out = []
    h = page.rect.height
    for d in page.get_drawings():
        for it in d["items"]:
            if it[0] == "l":
                p1, p2 = it[1], it[2]
                if abs(p1.x - p2.x) < 1.5 and abs(p1.y - p2.y) > 8:
                    out.append((p1.x, min(p1.y, p2.y), max(p1.y, p2.y)))
            elif it[0] == "re":
                r = it[1]
                if r.width < 2.5 and 8 < r.height < 0.9 * h:
                    out.append((r.x0, r.y0, r.y1))
    return out


def _column_edge_at(rules, y, fallback, xmin=0.0):
    """First divider of the table row at height y: tables on one page can start at different x
    (4CH1 mark schemes), so only the lines that span this row count. Falls back to the page-wide edge."""
    xs = sorted({round(x) for x, y0, y1 in rules if y0 - 2 <= y <= y1 + 2 and x > xmin})
    if len(xs) >= 2:
        nxt = [x for x in xs if x > xs[0] + 8]
        if nxt:
            return nxt[0]
    return fallback


def extract_ms_theory(path: str, n_questions: int):
    """Map question number -> segments in the mark scheme."""
    src = clean_copy(path)
    doc = pymupdf.open(src)
    infos = [page_info(pg, is_ms=True) for pg in doc]
    # find first page of the real scheme (skip cover + generic marking principles)
    # The table heading "Question  Answer  Marks" marks the first real page. The guidance pages before it
    # (generic and science-specific marking principles) also use these words, and their numbered points
    # 1, 2, 3 ... must never be taken for answers, so the loose word test is only a fallback.
    start_page = 1 if len(doc) > 1 else 0
    texts = [pg.get_text().lower() for pg in doc]
    exact = [p for p in range(1, len(doc)) if re.search(r"question\s+(?:answer|indicative\s+material)\s+marks?", texts[p])]
    loose = [p for p in range(1, len(doc)) if "question" in texts[p] and "answer" in texts[p] and "marks" in texts[p]
             and "marking principle" not in texts[p]]
    if exact or loose:
        start_page = (exact or loose)[0]
    if EDEXCEL:
        # Edexcel: normally the scheme starts on the first page with a "Q/Question [Number] Answer Mark"
        # row, but some schemes open with a plain answer page before any ruled table header.
        first_hdr = next((p for p in range(1, len(infos)) if infos[p].headers), start_page)
        lab_rx = re.compile(r"^\*?\d{1,2}\s*(?:\((?:[a-h]|[ivx]+)\)|[a-h]\)|[a-h]\s)")
        first_lab = next((p for p in range(1, len(infos))
                          if any(lab_rx.match(L.text) and L.x0 < 0.3 * infos[p].w for L in infos[p].lines)),
                         start_page)
        start_page = min(first_hdr, first_lab)
    cands = []
    for p in range(start_page, len(infos)):
        inf = infos[p]
        if not inf.lines:
            continue
        # left edge of the question column, measured inside the answer table: text above the table's header row
        # (e.g. the abbreviations list on 0580's first page) can sit further left than the question labels
        body = [L for L in inf.lines if not inf.headers or L.y0 > inf.headers[0][1]]
        minx = min(L.x0 for L in (body or inf.lines))
        page_sep = _first_column_edge(doc[p]) if EDEXCEL else None
        rules = _vertical_rules(doc[p]) if EDEXCEL else []
        ms_rx = MS_LABEL_EDX_RE if EDEXCEL else MS_LABEL_RE
        for L in sorted(inf.lines, key=lambda l: (round(l.y0, 1), l.x0)):
            sep = _column_edge_at(rules, L.y0 + 3, page_sep, 0.055 * inf.w) if EDEXCEL else None
            if sep is not None:
                # Edexcel: a question number sits in the table's first column (left of its first divider),
                # so numbers in the working column are never taken for labels
                if L.x0 >= sep - 2 or L.x0 > 0.3 * inf.w:
                    continue
            elif L.x0 > minx + 18 or L.x0 > 0.3 * inf.w:
                continue
            m = ms_rx.match(L.first) or ms_rx.match(L.text)
            if not m and SECTION_LETTERS:
                m = SECTION_MS_RE.match(L.text)            # O Level Paper 2 scheme: A1 (a) ... B7
                if m and not (L.first in ("A", "B") or re.match(r"^[AB]\d", L.first)):
                    m = None
            if m:
                strong = bool(re.match(r"^\*?\d{1,2}\*?\s*(?:\(|[a-h](?:\(|$|\s))", L.text))
                cands.append((p, L.y0, int(m.group(1)), strong))
    starts = {}
    pos = (start_page, -1)
    for n in range(1, n_questions + 1):
        options = [c for c in cands if c[2] == n and (c[0], c[1]) > pos]
        if not options:
            continue
        pick = options[0]
        if n == 1:
            strong = [c for c in options if c[3]]
            if strong and strong[0][0] <= options[0][0] + 1:
                pick = strong[0]
        starts[n] = (pick[0], pick[1])
        pos = (pick[0], pick[1])
    if EDEXCEL:
        # misprinted label in the scheme (e.g. "4" printed for question 24): accept the last digit when it
        # sits exactly between the questions before and after
        for n in range(10, n_questions + 1):
            if n in starts or (n - 1) not in starts:
                continue
            lo = starts[n - 1]
            hi = starts.get(n + 1, (len(infos), 0))
            alt = [c for c in cands if c[2] == n % 10 and lo < (c[0], c[1]) < hi]
            if alt:
                starts[n] = (alt[0][0], alt[0][1])
    last_page = len(infos) - 1
    while last_page > 0 and infos[last_page].blank:
        last_page -= 1
    result = {}
    ordered = sorted(starts.items(), key=lambda kv: kv[1])
    for i, (n, (p, y)) in enumerate(ordered):
        pe, ye = (ordered[i + 1][1] if i + 1 < len(ordered) else (last_page, 1e9))
        segs = []
        for pg in range(p, pe + 1):
            inf = infos[pg]
            if inf.blank:
                continue
            if pg == p:
                ytop = y - 3
                for a_, b_ in inf.headers:
                    # never start a crop inside the repeated table header just above the label
                    if b_ <= y + 1 and b_ > ytop:
                        ytop = b_ + 1
            else:
                # continuation page: never begin inside its repeated table header
                first_hdr = min(((a_, b_) for a_, b_ in inf.headers if a_ < 0.25 * inf.h),
                                default=(0, 0))
                ytop = max(inf.top, first_hdr[1] + 1)
            ybot = ye - 3 if pg == pe else inf.bottom
            for d_ in inf.dividers:           # stop before a new section / specialist option heading
                if ytop < d_ < ybot:
                    ybot = min(ybot, d_ - 3)
                    break

            def add_range(a: float, b: float):
                if b - a <= 6:
                    return
                r = trim(inf, 0.03 * inf.w, a, 0.97 * inf.w, b)
                if r is None or r.height < 8:
                    return
                txt = seg_text(inf, r)
                words = set(re.findall(r"[a-z]+", txt.lower()))
                if not txt.strip() or (words and words <= MS_HEADER_WORDS):
                    return                    # header/rule-only sliver
                segs.append([pg, round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1)])

            # Edexcel repeats the table header between sub-tables on the same page. Cut around every
            # header band instead of ending the crop at the first one (that lost the parts below it).
            cur = ytop
            for a_, b_ in sorted(h for h in inf.headers if ytop < h[0] < ybot):
                add_range(cur, min(a_ - 2, ybot))
                cur = max(cur, b_ + 1)
            add_range(cur, ybot)
        if segs:
            result[n] = segs
    # header row image for table-style schemes (re-used at the top of each answer)
    doc.close()
    return src, result
