"""Build the classified question booklet and its matching mark-scheme booklet."""
from __future__ import annotations

import datetime as dt
import atexit
import json
import os
import re
import tempfile
from pathlib import Path

import pymupdf

from .config import is_mcq, OUTPUT, BRAND_RGB, SESSION_ORDER, PROFILE, SESSION_NAMES, SUBJECT, ROOT
from .classify import topic_list, topic_years, sort_key, load_topics, is_included
from . import grouping as grp
from . import db
from .extract import local_path

A4 = pymupdf.paper_rect("a4")
A4L = pymupdf.Rect(0, 0, A4.height, A4.width)
BRAND = BRAND_RGB
LIGHT = (0.90, 0.96, 0.985)
GREY = (0.40, 0.40, 0.40)
DARK = (0.12, 0.12, 0.12)
MARGIN = (40, 52, 40, 48)                   # question booklet: left, top, right, bottom
HEADING_H = 52                              # chapter heading at the top of its first page
# The Periodic Table each board prints in its papers (made by tools/make_periodic_tables.py)
PERIODIC = {"chem_o": "0620", "chem_a": "9701", "chem_edexcel_igcse": "edexcel_igcse",
            "chem_edexcel_igcse_modular": "edexcel_igcse", "chem_edexcel": "edexcel_a_level",
            "chem_edexcel_linear": "edexcel_a_level"}
PERIODIC_FILE = ROOT / "static" / "periodic" / f"{PERIODIC[SUBJECT]}.pdf" if SUBJECT in PERIODIC else None

CHROME_PATTERNS = (
    r"Some questions must be answered with a cross in a box",
    r"DO NOT WRITE IN THIS AREA",
    r"\*[A-Z]\d{5}[A-Z]\d+\*",
)


def audit_question_headers(qs):
    """A build stops rather than print a raw session code ("j 2022") in a question header."""
    bad = [q["uid"] for q in qs if str(q.get("session") or "") not in SESSION_NAMES]
    if bad:
        raise ValueError("Session code has no display name for: " + ", ".join(bad[:8]))


def audit_ms_crops(qs):
    """A mark-scheme crop must not contain another question's total or leading question number."""
    for q in qs:
        if not (q.get("ms_segs") and q.get("ms_src")):
            continue
        doc = pymupdf.open(local_path(q["ms_src"]))
        try:
            chunks = [doc[p].get_text(clip=pymupdf.Rect(x0, y0, x1, y1))
                      for p, x0, y0, x1, y1 in q["ms_segs"]]
        finally:
            doc.close()
        text = "\n".join(chunks)
        for m in re.findall(r"Total for Question\s+(\d+)", text):
            if int(m) != int(q["qnum"]):
                raise ValueError(f"{q['uid']}: mark-scheme crop contains 'Total for Question {m}'")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if lines:
            lead = re.match(r"^\*?(\d{1,2})\b", lines[0])
            if lead and int(lead.group(1)) != int(q["qnum"]):
                raise ValueError(f"{q['uid']}: mark-scheme crop starts with Q{lead.group(1)}")


def audit_qp_chrome(doc):
    """No Pearson rubric, margin strip or barcode may survive into the finished question paper."""
    for page in doc:
        text = page.get_text()
        for pattern in CHROME_PATTERNS:
            if re.search(pattern, text):
                raise ValueError(f"Pearson page furniture survived on page {page.number + 1}: {pattern}")


# ---------------------------------------------------------------- selection
def has_ms(r) -> bool:
    if is_mcq(r["category"]):
        return r["ms_answer"] in ("A", "B", "C", "D")
    return bool(r["ms_segs"] and r["ms_src"])


def select(category, topics=None, years=None, sessions=None, include_dups=False,
           include_excluded=False, require_ms=False, drop_removed=True, grouping=None, chapter_years=None, only=None):
    """topics: the chapters to print (names of the grouping's chapters). grouping: a grouping key (see
    core/grouping.py); None = every topic as its own chapter. Each row gets r["chapter"].
    chapter_years: {chapter name: (first, last)} - those chapters use their own years instead of `years`
    (e.g. the 2016-2020 booklet with Electrolysis topped up from 2021-2026).
    only: question ids - a hand-picked short booklet prints just these (the library is not changed)."""
    with db.conn() as c:
        rows = db.all_questions(c, category)
    data = load_topics()
    g = grouping if isinstance(grouping, grp.Grouping) else grp.get(grouping or "topics", data)
    order = [t for _, t, _ in topic_list(data)]
    pos = {t: i for i, t in enumerate(order)}
    cof = g.chapter_of
    cpos = {ch: i for i, ch in enumerate(g.names)}
    on = set(t["name"] for u in data["units"] for t in u["topics"] if is_included(u, t))
    allowed = g.topics_in(topics) if topics else None
    own_years = topic_years(data)
    out = []
    for r in rows:
        if r["topic"] not in pos or r["topic"] not in cof:
            continue
        if only is not None and r["uid"] not in only:
            continue
        if allowed is not None and r["topic"] not in allowed:
            continue
        if topics and r["topic"] not in on:
            continue                      # switched off on the Topics step
        yr = own_years.get(r["topic"]) or (chapter_years or {}).get(cof[r["topic"]]) or years
        # (own_years: e.g. Unit Six uses 2023-2026 only)
        if yr and not (yr[0] <= r["year"] <= yr[1]):
            continue
        if sessions and r["session"] not in sessions and not own_years.get(r["topic"]):
            continue
        if r["excluded"] and not include_excluded:
            continue
        if require_ms and not has_ms(r):
            continue
        if drop_removed and r["removed"].get("all") and not r["removed_keep"]:
            continue                      # whole question is on content no longer taught
        if r["dup_of"] and not (r["dup_keep"] or include_dups):
            continue
        r["chapter"] = cof[r["topic"]]
        r["also_chapters"] = [x for x in dict.fromkeys(cof.get(t) for t in r.get("also_topics", []))
                              if x and x != r["chapter"]]
        out.append(r)
    out.sort(key=lambda r: (cpos[r["chapter"]], pos[r["topic"]]) + sort_key(r))
    return out


# ---------------------------------------------------------------- layout engine
class Flow:
    def __init__(self, doc, rect, margin=MARGIN):
        self.doc, self.rect = doc, rect
        self.ml, self.mt, self.mr, self.mb = margin
        self.page = None
        self.y = 0
        self.running = ""

    @property
    def width(self):
        return self.rect.width - self.ml - self.mr

    @property
    def max_h(self):
        return self.rect.height - self.mt - self.mb

    def new_page(self):
        self.page = self.doc.new_page(width=self.rect.width, height=self.rect.height)
        self.y = self.mt
        _RUNNING[self.page.number] = self.running
        return self.page

    def room(self):
        return self.rect.height - self.mb - self.y if self.page else 0

    def ensure(self, h):
        if self.page is None or self.room() < h:
            self.new_page()


_RUNNING: dict[int, str] = {}


def _text(page, x, y, s, size=10, font="helv", color=DARK):
    page.insert_text((x, y), s, fontsize=size, fontname=font, color=color)


def _fit(s, size, width, font="helv"):
    while s and pymupdf.get_text_length(s, fontname=font, fontsize=size) > width:
        s = s[:-2]
    return s


def _fit_size(s, width, start, minimum=11, font="hebo"):
    """Largest integer font size in [minimum, start] at which `s` fits `width`."""
    size = start
    while size > minimum and pymupdf.get_text_length(s, font, size) > width:
        size -= 1
    return size


def _split_two(s, width, start, minimum=14, font="hebo"):
    """Largest size at which `s` fits on one line, else on two balanced lines."""
    for size in range(start, minimum - 1, -1):
        if pymupdf.get_text_length(s, font, size) <= width:
            return [s], size
    for size in range(start, minimum - 1, -1):
        words = s.split()
        best = None
        for i in range(1, len(words)):
            a, b = " ".join(words[:i]), " ".join(words[i:])
            wa, wb = pymupdf.get_text_length(a, font, size), pymupdf.get_text_length(b, font, size)
            if wa <= width and wb <= width and (best is None or abs(wa - wb) < best[0]):
                best = (abs(wa - wb), a, b)
        if best:
            return [best[1], best[2]], size
    return [s], minimum


def topic_heading(flow, unit, topic, new_page=True):
    if new_page or flow.page is None:
        flow.new_page()
    else:
        flow.ensure(120)
    p, x, y = flow.page, flow.ml, flow.y
    if unit:
        _text(p, x, y + 10, unit.upper(), 9, "hebo", BRAND)
    fs = _fit_size(topic, flow.width, 20, minimum=7)            # merged chapters have long names
    _text(p, x, y + 32, topic, fs, "hebo", BRAND)
    p.draw_line((x, y + 40), (x + flow.width, y + 40), color=BRAND, width=1.5)
    flow.y += HEADING_H


ACCENT = (0.85, 0.40, 0.05)


def also_title(also):
    names = list(also)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def divider_page(flow, unit, topic, count, number):
    """A page that only announces the next topic."""
    # Base-14 fonts substitute a drawn en dash with a wider middle dot, so measure the
    # text that will actually be drawn (an en-dash title otherwise overflows the page).
    topic = topic.replace(" — ", " · ").replace(" – ", " · ")
    p = flow.new_page()
    _RUNNING[p.number] = ""
    W, H = flow.rect.width, flow.rect.height
    p.draw_rect(pymupdf.Rect(0, H * 0.36, W, H * 0.62), color=None, fill=BRAND)
    label = (f"{unit.upper()}   •   " if unit else "") + f"CHAPTER {number}"
    ls = 13.0
    while ls > 9.0 and pymupdf.get_text_length(label, "hebo", ls) > W - 120:
        ls -= 0.5
    _text(p, 60, H * 0.36 + 42, _fit(label, ls, W - 120), ls, "hebo", (1, 1, 1))
    lines, fs = _split_two(topic, W - 120, 40)
    cy = H * 0.49
    for i, line in enumerate(lines):
        baseline = cy + (i - (len(lines) - 1) / 2) * fs * 1.15 + fs * 0.35
        _text(p, 60, baseline, line, fs, "hebo", (1, 1, 1))
    _text(p, 60, H * 0.62 - 26, f"{count} question{'s' if count != 1 else ''}", 12, "helv", (0.9, 0.97, 1))
    return p


def skip_note(r):
    """'Skip part (b) – no longer in the syllabus (Latent heat)' for partly-removed questions."""
    rm = r.get("removed") or {}
    if not rm or rm.get("all") or not rm.get("parts") or r.get("removed_keep"):
        return ""
    ps = [f"({x})" for x in rm["parts"]]
    which = ps[0] if len(ps) == 1 else ", ".join(ps[:-1]) + " and " + ps[-1]
    return f"Skip part{'s' if len(ps) > 1 else ''} {which}: no longer in the syllabus ({', '.join(rm['names'])})"


def _al_header(q, word):
    """Compact running header for an IAL unit paper: 'IAL Chemistry · Unit 4 (WCH14) · Classified'."""
    m = re.match(r"WCH1(\d)$", str(q.get("component") or ""))
    if SUBJECT == "chem_edexcel" and m:
        return f"IAL Chemistry · Unit {m.group(1)} (WCH1{m.group(1)}) · {word}"
    return ""


def source_line(q) -> str:
    """Where a question comes from, spelled out: 'May/June 2023  |  Paper 4  |  Variant 2  |  Question 3'."""
    ses = SESSION_NAMES.get(q["session"], q["session"])
    comp = str(q.get("component") or "")
    if SUBJECT == "chem_edexcel" and comp.startswith("WCH"):
        # IAL unit paper (WCH11-WCH16): "June 2023 | Unit 1 (WCH11) | Question 3"
        unit = comp[4:].lstrip("0") or "?"
        parts = [f"{ses} {q['year']}", f"Unit {unit} ({comp})"]
    elif SUBJECT == "chem_edexcel" and "/" in comp:
        # borrowed linear 9CH0/8CH0 paper: "June 2023 | Paper 1 (9CH0/01) | Question 3"
        parts = [f"{ses} {q['year']}", f"Paper {comp.split('/')[1].lstrip('0') or '?'} ({comp})"]
    elif SUBJECT == "chem_edexcel_igcse_modular" and comp.startswith("U"):
        parts = [f"{ses} {q['year']}", f"Unit {comp[1:]}"]   # 4XCH1 unit paper: U1 / U2
    elif SUBJECT in ("maths", "chem_edexcel_igcse") or (
            SUBJECT == "chem_edexcel_igcse_modular" and comp[:1].isdigit()):
        # 4MA1: 1H, 2F, 1HR ...  4CH1: 1C, 2CR ...  4XCH1 borrowed 4CH1 paper: 1C, 2C
        paper = comp.rstrip("R") or "?"
        parts = [f"{ses} {q['year']}", f"Paper {paper}" + (" (R paper)" if comp.endswith("R") else "")]
    else:                                                     # Cambridge: component 42 = paper 4, variant 2
        parts = [f"{ses} {q['year']}", f"Paper {comp[:1] or '?'}"] + ([f"Variant {comp[1:]}"] if comp[1:] else [])
    q_label = f"Question {q['qnum']}"
    if q.get("part_label"):
        q_label += f" ({q['part_label']})"
    return "  |  ".join(parts + [q_label])


def question_label(flow, number, code, qnum, extra="", ms=False, also=None, qr=None, skip=""):
    """Left: classified number (restarts in every topic). Right: where it comes from (source_line).
    If the question also needs other chapters, a small title is drawn above it."""
    p, x = flow.page, flow.ml
    if also:
        t = "Also needs:  " + also_title(also)
        ts = 9.0
        while ts > 6.0 and pymupdf.get_text_length(t, "hebo", ts) > flow.width - 20:
            ts -= 0.5
        t = _fit(t, ts, flow.width - 20, "hebo")
        tw = pymupdf.get_text_length(t, "hebo", ts)
        p.draw_rect(pymupdf.Rect(x, flow.y, x + tw + 16, flow.y + 15), color=None, fill=(1, 0.93, 0.85), radius=0.4)
        p.draw_rect(pymupdf.Rect(x, flow.y, x + 3, flow.y + 15), color=None, fill=ACCENT)
        _text(p, x + 9, flow.y + 10.8, t, ts, "hebo", ACCENT)
        flow.y += 18
    y = flow.y
    QR = 58
    bar_w = flow.width - (QR + 8 if qr else 0)
    r = pymupdf.Rect(x, y, x + bar_w, y + 18)
    p.draw_rect(r, color=None, fill=LIGHT, radius=0.25)
    badge = pymupdf.Rect(x, y, x + 54, y + 18)
    p.draw_rect(badge, color=None, fill=BRAND, radius=0.25)
    num = f"Q{number}"
    _text(p, x + (54 - pymupdf.get_text_length(num, "hebo", 11)) / 2, y + 13, num, 11, "hebo", (1, 1, 1))
    if ms:
        _text(p, x + 62, y + 12.6, "Mark scheme", 9, "hebo", BRAND)
    right = _fit(code, 9, bar_w - (150 if ms else 70), "hebo")      # session, year, paper, variant, question
    tw = pymupdf.get_text_length(right, fontname="hebo", fontsize=9)
    _text(p, x + bar_w - tw - 8, y + 12.6, right, 9, "hebo", DARK)
    cy = y + 22
    if extra:
        _text(p, x + 9, cy + 7, _fit(extra, 7.5, bar_w - 18), 7.5, "helv", GREY)
        cy += 11
    if skip:
        _text(p, x + 9, cy + 8, _fit(skip, 8.5, bar_w - 18, "hebo"), 8.5, "hebo", (0.75, 0.1, 0.1))
        cy += 13
    if qr:
        p.insert_image(pymupdf.Rect(x + flow.width - QR, y - 2, x + flow.width, y + QR - 2), stream=qr)
        cap = "Scan for the mark scheme  >"
        _text(p, x + bar_w - pymupdf.get_text_length(cap, "hebo", 7.5) - 4, y + 30, cap, 7.5, "hebo", BRAND)
        cy = max(cy, y + QR + 2)
    flow.y = cy


_SCRUBBED: set[tuple[str, int]] = set()
_SCRUB_RX = re.compile(
    r"some questions must be answered with a cross|put a line through the box|"
    r"do not write in this area|answer all questions|"
    r"use this space for (?:any )?rough working|"
    r"total for (?:paper|section)\b", re.I)
_BARCODE_RX = re.compile(r"\*[A-Z]\d{5}[A-Z]{1,2}\d+\*")
_TIER_RX = re.compile(r"^(?:Computer|Graduate|Expert|Clerical)$")


def _scrub_rects(doc, pno: int) -> list:
    page = doc[pno]
    rects = []
    blocks = page.get_text("blocks")
    texts = [re.sub(r"\s+", " ", b[4]).strip() for b in blocks]
    # A phrase can be split over two blocks ("…(Total" / "for Section B = 50 marks)"), so
    # match against the page read in order and redact every block the match touches.
    joined, keep, pos = " ".join(texts), set(), 0
    for match in _SCRUB_RX.finditer(joined):
        start, end = match.span()
        pos = 0
        for i, text in enumerate(texts):
            if pos < end and pos + len(text) > start:
                keep.add(i)
            pos += len(text) + 1
    for i in sorted(keep):
        rects.append(pymupdf.Rect(blocks[i][:4]))
    for word in page.get_text("words"):
        if _BARCODE_RX.fullmatch(word[4]):
            rects.append(pymupdf.Rect(word[:4]))
        elif (SUBJECT in ("chem_edexcel", "chem_edexcel_linear") and _TIER_RX.fullmatch(word[4])
              and word[0] > 0.84 * page.rect.width):
            rects.append(pymupdf.Rect(word[:4]))     # examiner tier printed in the MS margin
    W, H = page.rect.width, page.rect.height
    margin = [w for w in page.get_text("words")
              if w[0] < 48 or w[2] > W - 48 or w[1] < 40 or w[3] > H - 40]
    tokens = {"DO", "NO", "NOT", "T", "WRITE", "IN", "THIS", "AREA"}
    edge = [w for w in margin if w[4].upper().strip() in tokens]
    if len(edge) >= 5 and any(w[4].upper().strip() in ("WRITE", "AREA") for w in edge):
        # The margin warning is sometimes printed as a rotated stack of single letters.
        # Remove only words in the same narrow vertical strip(s) as the detected warning
        # words, and only short upper-case tokens: question numbers ("4") and axis labels
        # ("solute") that also sit near the edge must survive (2026-12-12 OL regression).
        strips = [((w[0] + w[2]) / 2) for w in edge]
        for w in margin:
            cx = (w[0] + w[2]) / 2
            t = w[4].strip()
            if any(abs(cx - s) < 7 for s in strips) and t.isalpha() and t.isupper() and len(t) <= 5:
                rects.append(pymupdf.Rect(w[:4]))
    return rects


def scrub_qp(docs, src, doc, pnos):
    """Return a copy of the source with Pearson page furniture redacted out.

    Redacting a live source page makes PyMuPDF's show_pdf_page() fail on that document,
    so the redacted copy is saved and reopened. Documents with nothing to remove are not
    copied (that is almost every page).
    """
    todo = {}
    for pno in sorted(set(pnos)):
        if (src, pno) in _SCRUBBED:
            continue
        rects = _scrub_rects(doc, pno)
        if rects:
            todo[pno] = rects
        _SCRUBBED.add((src, pno))
    if not todo:
        return doc
    for pno, rects in todo.items():
        page = doc[pno]
        lines = [l["bbox"] for b in page.get_text("dict")["blocks"] for l in b.get("lines", [])]
        for r in rects:
            # No vertical pad: a "Total for Paper" line often sits directly under a
            # "(Total for Question N = …)" line.  Even without padding the two bboxes
            # overlap by a point or two, and a redaction removes every character it
            # touches, leaving a clipped "(Tot".  Move the top edge below any foreign
            # line that merely bleeds into this block.
            top = r.y0
            for x0, y0b, x1b, y1b in lines:
                if x1b < r.x0 or x0 > r.x1:
                    continue
                if y0b < r.y0 - 0.01 and y1b > top + 0.01 and y1b < r.y1:
                    top = y1b + 0.2
            if r.y1 - top < 3:                       # nothing left worth redacting
                continue
            pad = pymupdf.Rect(r.x0 - 2, top, r.x1 + 2, r.y1) & page.rect
            page.add_redact_annot(pad, fill=(1, 1, 1))
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    fd, tmp = tempfile.mkstemp(suffix=".pdf", prefix="classified-scrub-")
    os.close(fd)
    doc.save(tmp, garbage=3, deflate=True)
    doc.close()
    fresh = pymupdf.open(tmp)
    atexit.register(lambda p=tmp: os.path.exists(p) and os.unlink(p))
    docs[src] = fresh
    return fresh


def label_heights(also=False, qr=False, extra=False, skip=False):
    """(room place_segments keeps free for a question's label, height question_label really uses)."""
    reserve = 36 + (18 if also else 0) + (38 if qr else 0) + 13
    real = 22 + (11 if extra else 0) + (13 if skip else 0)
    return reserve, (18 if also else 0) + (max(real, 60) if qr else real)


def seg_fit(room, on_page, max_h, width, w, h, need_extra=0, min_scale=0.55):
    """Where one clipped region (w x h) goes: (starts a new page?, scale, printed height).
    The one place that decides page breaks: place_segments draws with it, core/sizing.py counts pages with it."""
    scale = min(1.0, width / w)
    d = h * scale
    if d + need_extra > max_h:                          # very tall region: shrink to a page
        scale = (max_h - need_extra) / h
        d = h * scale
    if room < d + need_extra:
        # if a large part of the page is left and the region is tall, allow a little shrink
        avail = room - need_extra
        if on_page and avail > 0 and d > 0 and avail / d >= 0.88 and scale * avail / d >= min_scale:
            return False, scale * avail / d, avail
        return True, scale, d
    return False, scale, d


_PAGE_BARS: dict[tuple[str, int], tuple] = {}


def _between_barcodes(doc, src, pno: int, y0: float, y1: float) -> tuple[float, float]:
    """(y0, y1) without the barcodes that Cambridge papers from 2024 on print at the top and the foot of a page. Both are
    tiny text in a barcode font: control characters at the top, accented letters at the foot. The corner marks reach a
    little further than the text. A line of the question right beside a barcode is kept."""
    if (src, pno) not in _PAGE_BARS:
        page = doc[pno]
        H, W = page.rect.height, page.rect.width
        top, foot, lines = [], [], []
        for b in page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
            for sp in (sp for line in b.get("lines", []) for sp in line["spans"]):
                (bx0, by0, _, by1), t = sp["bbox"], sp["text"]
                if sp["size"] <= 6 and by1 < 0.1 * H and sum(c < " " for c in t) >= 4:
                    top.append(by1 + 4.5)
                elif sp["size"] <= 6 and by0 > 0.9 * H and sum("\u0080" <= c <= "\u02ff" for c in t) >= 6:
                    foot.append(by0 - 2.8)
                elif t.strip() and 40 < bx0 < W - 40:                 # not "DO NOT WRITE IN THIS MARGIN"
                    lines.append((by0, by1))
        _PAGE_BARS[(src, pno)] = (max(top) if top else None, min(foot) if foot else None, lines)
    top, foot, lines = _PAGE_BARS[(src, pno)]
    inside = [(a, b) for a, b in lines if a >= y0 - 1 and b <= y1 + 1]
    if top is not None and top > y0:
        y0 = max(y0, min([top] + [a - 0.5 for a, b in inside if b > top]))      # above it: the page number
    if foot is not None and foot < y1:
        y1 = min(y1, max([foot] + [b + 0.5 for a, b in inside if a < foot]))
    return y0, y1


def place_segments(flow, docs, src, segs, label_fn, min_scale=0.55, label_h=36, scrub=False,
                   keep=False):
    """Place clipped regions; label_fn draws the question label above the first one.
    keep: start a new page rather than split the regions over two pages (when they fit on one)."""
    if src not in docs:
        docs[src] = pymupdf.open(local_path(src))
    sdoc = docs[src]
    if scrub:
        sdoc = scrub_qp(docs, src, sdoc, [s[0] for s in segs])
    cut = [(p, x0, *_between_barcodes(sdoc, src, int(p), y0, y1), x1) for p, x0, y0, x1, y1 in segs]
    # an area under 3 pt had nothing but the barcode in it
    segs = [(p, x0, y0, x1, y1) for p, x0, y0, y1, x1 in cut if y1 - y0 >= 3] or segs
    if keep and len(segs) > 1:
        total = label_h + sum((y1 - y0) * min(1.0, flow.width / (x1 - x0)) + 4 for _, x0, y0, x1, y1 in segs)
        if flow.room() < total <= flow.max_h:
            flow.new_page()
    for i, (pno, x0, y0, x1, y1) in enumerate(segs):
        clip = pymupdf.Rect(x0, y0, x1, y1)
        new, scale, h = seg_fit(flow.room(), flow.page is not None, flow.max_h, flow.width, clip.width,
                                clip.height, label_h if i == 0 else 0, min_scale)
        if new:
            flow.new_page()
        if i == 0:
            label_fn()
        w = clip.width * scale
        dest = pymupdf.Rect(flow.ml, flow.y, flow.ml + w, flow.y + h)
        flow.page.show_pdf_page(dest, sdoc, pno, clip=clip)
        flow.y += h + 4


def note(flow, text, size=9):
    flow.ensure(18)
    _text(flow.page, flow.ml + 9, flow.y + 10, _fit(text, size, flow.width - 18), size, "helv", GREY)
    flow.y += 16


# ---------------------------------------------------------------- front matter + decoration
def cover(doc, rect, title, subtitle, author, kind_line, n_q, years, image=None):
    p = doc.new_page(pno=0, width=rect.width, height=rect.height)
    W, H = rect.width, rect.height
    if image:                                         # your own cover picture, filling the whole page
        _px = pymupdf.Pixmap(image)                    # (no white strips at the edges when printed: a picture
        iw, ih = _px.width, _px.height                 #  a little off A4's shape loses a sliver at two edges)
        k = (max if (iw > ih) == (W > H) else min)(W / iw, H / ih)   # fill; a portrait picture on a landscape page fits
        dw, dh = iw * k, ih * k
        p.insert_image(pymupdf.Rect((W - dw) / 2, (H - dh) / 2, (W + dw) / 2, (H + dh) / 2), stream=image)
        if kind_line.lower().startswith("mark scheme") or subtitle.lower().startswith("mark scheme"):
            # invisible text layer: the cover is a picture, but the build gate (and accessibility
            # tools) must still be able to read what the picture says
            p.insert_text((8, H - 6), "MARK SCHEME", fontsize=5, render_mode=3, color=(1, 1, 1))
        return p
    p.draw_rect(pymupdf.Rect(W * 0.45, 0, W, H * 0.13), color=None, fill=BRAND, radius=None)
    p.draw_rect(pymupdf.Rect(0, H - 14, W, H), color=None, fill=BRAND)
    x = 50
    _text(p, x, H * 0.30, title, 34, "hebo", BRAND)
    _text(p, x, H * 0.30 + 36, subtitle, 16, "hebo", DARK)
    _text(p, x, H * 0.30 + 60, kind_line, 13, "helv", GREY)
    _text(p, x, H * 0.30 + 80, f"{years}  •  {n_q} questions", 12, "helv", GREY)
    p.draw_line((x, H * 0.30 + 96), (x + 160, H * 0.30 + 96), color=BRAND, width=3)
    _text(p, x, H * 0.72, author, 30, "hebo", BRAND)
    _text(p, x, H * 0.72 + 20, f"Generated {dt.date.today():%d %B %Y}", 9, "helv", GREY)
    return p


CONTENTS_TOP = 150


def contents_chunks(entries, height):
    """The lines of each contents page."""
    lines, last_unit = [], None
    for unit, topic, pidx, cnt in entries:
        if unit != last_unit and unit:
            lines.append(("unit", unit, None, None))
            last_unit = unit
        lines.append(("topic", topic, pidx, cnt))
    chunks, cur, y = [], [], CONTENTS_TOP
    for ln in lines:
        h = 26 if ln[0] == "unit" else 18
        if y + h > height - 75 or (ln[0] == "unit" and y + h + 18 > height - 75):
            chunks.append(cur)
            cur, y = [], 60
        cur.append(ln)
        y += h
    chunks.append(cur)
    return chunks


def contents(doc, rect, entries, with_cover, heading, sub, author):
    """Insert the contents page(s) at the front. entries: [unit, topic, body_page_index, count].
    Returns the number of front pages (contents + cover)."""
    heading = heading.replace(" — ", " · ")          # base-14 fonts render an em dash as a middle dot; keep metrics truthful
    sub = sub.replace(" — ", " · ")
    first_top = CONTENTS_TOP
    chunks = contents_chunks(entries, rect.height)
    offset = len(chunks) + (1 if with_cover else 0)
    W = rect.width
    for ci, chunk in enumerate(chunks):
        p = doc.new_page(pno=ci, width=W, height=rect.height)
        x, y = 50, 60
        if ci == 0:
            p.draw_rect(pymupdf.Rect(0, 0, W, 8), color=None, fill=BRAND)
            aw = pymupdf.get_text_length(author, "hebo", 12)
            _text(p, W - 50 - aw, 30, author, 12, "hebo", BRAND)
            hs = 22
            while pymupdf.get_text_length(heading, "hebo", hs) > W - 100 and hs > 14:
                hs -= 1
            _text(p, x, 58, heading, hs, "hebo", BRAND)
            ss = 10.0
            while ss > 7.5 and pymupdf.get_text_length(sub, "helv", ss) > W - 100:
                ss -= 0.25
            _text(p, x, 78, _fit(sub, ss, W - 100), ss, "helv", GREY)
            _text(p, x, 118, "Contents", 18, "hebo", DARK)
            _text(p, W - 50 - pymupdf.get_text_length("Page", "hebo", 9), 118, "Page", 9, "hebo", GREY)
            _text(p, W - 160, 118, "Questions", 9, "hebo", GREY)
            p.draw_line((x, 126), (W - 50, 126), color=DARK, width=0.8)
            y = first_top - 12
        for kind, name, pidx, cnt in chunk:
            if kind == "unit":
                y += 6
                _text(p, x, y + 12, name, 14, "hebo", BRAND)
                y += 20
            else:
                ts = 11.0
                while ts > 6.0 and pymupdf.get_text_length(name, "hebo", ts) > W - 160 - x - 32:
                    ts -= 0.5
                _text(p, x + 12, y + 11, _fit(name, ts, W - 160 - x - 32), ts, "hebo", BRAND)
                num = str(pidx + offset + 1)
                c = str(cnt)
                _text(p, W - 160 + 22 - pymupdf.get_text_length(c, "helv", 9) / 2, y + 11, c, 9, "helv", GREY)
                _text(p, W - 50 - pymupdf.get_text_length(num, "hebo", 11), y + 11, num, 11, "hebo", DARK)
                p.draw_line((x + 12, y + 15), (W - 50, y + 15), color=BRAND, width=0.5)
                y += 18
    return offset


def decorate(doc, author, footer_mid, wm_text, wm_opacity, skip_first=True, plain_first=False):
    """plain_first: the first page is a finished cover picture, nothing is printed on it (not even the watermark)."""
    for p in doc:
        if plain_first and p.number == 0:
            continue
        W, H = p.rect.width, p.rect.height
        if wm_text:
            fs, angle = watermark_size(wm_text, W, H)
            tl = pymupdf.get_text_length(wm_text, fontname="hebo", fontsize=fs)
            c = pymupdf.Point(W / 2, H / 2)
            p.insert_text(pymupdf.Point(c.x - tl / 2, c.y + fs * 0.35), wm_text, fontsize=fs,
                          fontname="hebo", color=(0.55, 0.60, 0.65), fill_opacity=wm_opacity,
                          morph=(c, pymupdf.Matrix(angle)), overlay=False)
        if skip_first and p.number == 0:
            continue
        y = H - 22
        _text(p, 40, y, author, 8.5, "hebo", BRAND)
        mw = pymupdf.get_text_length(footer_mid, "helv", 8)
        _text(p, (W - mw) / 2, y, footer_mid, 8, "helv", GREY)
        num = str(p.number + 1)
        _text(p, W - 40 - pymupdf.get_text_length(num, "helv", 9), y, num, 9, "helv", DARK)
        run = _RUNNING_FINAL.get(p.number)
        if run:
            rw = pymupdf.get_text_length(run, "helv", 8)
            _text(p, W - 40 - rw, 30, run, 8, "helv", GREY)
        p.draw_line((40, H - 34), (W - 40, H - 34), color=(0.8, 0.85, 0.88), width=0.5)


_RUNNING_FINAL: dict[int, str] = {}


def watermark_size(text, W, H, fill=0.80):
    """Font size and angle so the whole diagonal watermark fits inside the page (any length of name).
    The text runs along the page diagonal (at most 45°); its rotated box may use `fill` of the page width and height."""
    import math
    angle = min(45.0, math.degrees(math.atan2(H, W)))      # along the diagonal, never steeper than 45°
    a = math.radians(angle)
    unit_len = pymupdf.get_text_length(text, fontname="hebo", fontsize=1) or 1
    # rotated box of a line of length L = unit_len*fs and height ~fs
    fw = (fill * W) / (unit_len * math.cos(a) + math.sin(a))
    fh = (fill * H) / (unit_len * math.sin(a) + math.cos(a))
    return max(18, min(fw, fh, 110)), angle


# ---------------------------------------------------------------- builders
def build(category, topics=None, years=(2010, 2020), sessions=None, include_dups=False,
          author="", wm_text="", wm_opacity=0.10,
          new_page_per_topic=True, title="IGCSE Physics 0625", out_dir: Path = OUTPUT,
          name_suffix="", with_cover=False, per_topic_numbers=True, show_also=True,
          divider_pages=True, qr_mode="off", qr_base_url="", require_ms=True, drop_removed=True,
          cover_image: bytes | None = None, ms_cover_image: bytes | None = None,
          grouping=None, chapter_years: dict | None = None,
          only: list | None = None, periodic: bool = False):
    """Returns (questions pdf, mark scheme pdf, stats). stats["pages"] / stats["ms_pages"]: question id ->
    [first page, last page] (0-based, in the finished files), used by the Review step's booklet preview."""
    _SCRUBBED.clear()                                 # docs are re-opened per build; ids are not stable
    if cover_image:                                   # print-ready: every cover picture goes in as CMYK
        from .cmyk import to_cmyk_jpeg
        cover_image = to_cmyk_jpeg(cover_image)
    if ms_cover_image:
        from .cmyk import to_cmyk_jpeg
        ms_cover_image = to_cmyk_jpeg(ms_cover_image)
    with_cover = with_cover or bool(cover_image)
    author, wm_text = (author or "").strip(), (wm_text or "").strip()
    g = grouping if isinstance(grouping, grp.Grouping) else grp.get(grouping or "topics")
    qs = select(category, topics, years, sessions, include_dups, require_ms=require_ms,
                drop_removed=drop_removed, grouping=g, chapter_years=chapter_years,
                only=set(only) if only else None)
    if not qs:
        raise ValueError("No questions match these settings.")
    audit_question_headers(qs)
    if SUBJECT == "chem_edexcel_igcse_modular":
        audit_ms_crops(qs)
    if qr_mode == "link" and not qr_base_url.strip():
        raise ValueError("Enter the web address where you will upload the mark-scheme images.")
    units = g.unit_of
    kind_line = PROFILE["kind_line"][category]
    yrs = f"{years[0]}–{years[1]}"
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
    base = f"{PROFILE['file_prefix']}_{PROFILE['paper_word'][category].replace(' ', '_')}_classified{name_suffix}_{stamp}"
    qp_path = out_dir / f"{base}.pdf"
    ms_path = out_dir / f"{base}_MarkScheme.pdf"

    paper_word = PROFILE["paper_word"][category]
    hm = re.match(r"(Edexcel IAL Chemistry\s*—\s*Unit \d+ \(WCH1\d\))", title)
    head = hm.group(1) if hm else title                # IAL: keep "… — Unit 4 (WCH14)", drop the long unit name
    heading = f"{head} — Classified" if _al_header(qs[0], "x") else f"{title} — Classified {paper_word}"
    ty = topic_years()
    own_units = sorted({(units[q["chapter"]] or q["chapter"], ty[q["topic"]]) for q in qs if ty.get(q["topic"])})
    sub = kind_line + f"  •  {yrs}" + "".join(f"  •  {u} {a}–{b}" for u, (a, b) in own_units)

    # numbering: restarts in every topic; also keep the exam's own question number
    numbers, cur, k = {}, None, 0
    for q in qs:
        if q["chapter"] != cur:
            cur, k = q["chapter"], 0
        k += 1
        numbers[q["uid"]] = k if per_topic_numbers else len(numbers) + 1

    # ---- QR codes -> each question's own mark scheme
    qr_codes, qr_folder, qr_zip = {}, None, None
    if qr_mode == "link":
        from .qr import export_ms_images, qr_png, ms_url, zip_folder
        qr_folder = out_dir / f"{base}_QR_markschemes"
        made = export_ms_images(qs, qr_folder, author)
        qr_codes = {uid: qr_png(ms_url(qr_base_url, uid)) for uid in made}
        qr_zip = zip_folder(qr_folder)
    elif qr_mode == "online":
        from .qr import qr_png, online_ms_url
        for q in qs:
            url = online_ms_url(q)
            if url:
                qr_codes[q["uid"]] = qr_png(url)
    elif qr_mode == "text" and is_mcq(category):
        from .qr import qr_png, mcq_text
        qr_codes = {q["uid"]: qr_png(mcq_text(q, author)) for q in qs if q["ms_answer"]}

    # ---- question booklet
    counts = {}
    for q in qs:
        counts[q["chapter"]] = counts.get(q["chapter"], 0) + 1
    docs = {}
    doc = pymupdf.open()
    _RUNNING.clear()
    flow = Flow(doc, A4)
    entries, cur = [], None
    qpages, mpages = {}, {}
    for q in qs:
        n = numbers[q["uid"]]
        if q["chapter"] != cur:
            cur = q["chapter"]
            if divider_pages:
                flow.running = ""
                divider_page(flow, units[cur], cur, counts[cur], len(entries) + 1)
                start = flow.page.number
                flow.running = _al_header(q, "Classified") or cur
                topic_heading(flow, units[cur], cur, new_page=True)
            else:
                flow.running = cur
                topic_heading(flow, units[cur], cur, new_page=new_page_per_topic)
                start = flow.page.number
            entries.append([units[cur], cur, start, 0])
        entries[-1][3] += 1
        extra = f"Also in: {q['also_in']}" if q.get("also_in") else ""
        also = q["also_chapters"] if show_also else []
        qr = qr_codes.get(q["uid"])

        def lab(q=q, n=n, extra=extra, also=also, qr=qr):
            qpages[q["uid"]] = [flow.page.number]
            question_label(flow, n, source_line(q), q["qnum"], extra, also=also, qr=qr,
                           skip=skip_note(q) if drop_removed else "")
        place_segments(flow, docs, q["src"], q["segs"], lab,
                       label_h=label_heights(also, qr)[0],
                       scrub=(SUBJECT in ("chem_edexcel", "chem_edexcel_igcse_modular")), keep=is_mcq(category))
        qpages.setdefault(q["uid"], [flow.page.number]).append(flow.page.number)
        flow.y += 8
    if periodic:
        periodic_table_page(doc)
    running = dict(_RUNNING)
    offset = contents(doc, A4, entries, with_cover, heading, sub, author)
    qpages = {u: [a + offset, b + offset] for u, (a, b, *_) in qpages.items()}
    if with_cover:
        cover(doc, A4, title, "Classified Past Paper Questions", author, kind_line, len(qs), yrs, cover_image)
    _set_toc_and_running(doc, entries, offset, running, with_cover, periodic and bool(PERIODIC_FILE))
    foot_mid = _al_header(qs[0], "Classified") or f"{title} • Classified {paper_word}"
    decorate(doc, author, foot_mid, wm_text, wm_opacity, skip_first=with_cover, plain_first=bool(cover_image))
    if SUBJECT == "chem_edexcel_igcse_modular":
        audit_qp_chrome(doc)
    doc.save(str(qp_path), garbage=3, deflate=True)
    doc.close()

    # ---- mark scheme booklet (same topics, same order, same numbers)
    ms_rect = A4 if is_mcq(category) else A4L
    doc = pymupdf.open()
    _RUNNING.clear()
    flow = Flow(doc, ms_rect, margin=(40, 48, 40, 46))
    entries, cur = [], None
    missing = 0
    for q in qs:
        n = numbers[q["uid"]]
        if q["chapter"] != cur:
            cur = q["chapter"]
            flow.running = _al_header(q, "Mark Scheme") or cur
            topic_heading(flow, units[cur], cur, new_page=new_page_per_topic)
            entries.append([units[cur], cur, flow.page.number, 0])
            if is_mcq(category):
                _mcq_header(flow)
        entries[-1][3] += 1
        m0 = flow.page.number if flow.page is not None else 0
        if is_mcq(category):
            if not q["ms_answer"]:
                missing += 1
            _mcq_row(flow, n, q)
            mpages[q["uid"]] = [m0, flow.page.number]
            continue
        also = q["also_chapters"] if show_also else []
        if q["ms_segs"] and q["ms_src"]:
            def mlab(q=q, n=n, also=also):
                nonlocal m0
                m0 = flow.page.number
                question_label(flow, n, source_line(q), q["qnum"], ms=True, also=also,
                               skip=skip_note(q) if drop_removed else "")
            place_segments(flow, docs, q["ms_src"], q["ms_segs"], mlab,
                           label_h=36 + (18 if also else 0) + 13,
                           scrub=SUBJECT in ("chem_edexcel", "chem_edexcel_linear"))
        else:
            missing += 1
            flow.ensure(60)
            m0 = flow.page.number
            question_label(flow, n, source_line(q), q["qnum"], ms=True, also=also)
            note(flow, f"Mark scheme not matched automatically - see {q['ms_file'] or 'the mark scheme'}, "
                       f"question {q['qnum']}.")
        mpages[q["uid"]] = [m0, flow.page.number]
        flow.y += 8
    running = dict(_RUNNING)
    offset = contents(doc, ms_rect, entries, with_cover,
             f"{head} — Mark Scheme" if _al_header(qs[0], "x") else f"{title} — Mark Scheme ({paper_word})",
             sub, author)
    mpages = {u: [a + offset, b + offset] for u, (a, b) in mpages.items()}
    if with_cover:
        cover(doc, ms_rect, title, "Mark Scheme — Classified Questions", author, kind_line, len(qs), yrs,
              ms_cover_image or cover_image)
    _set_toc_and_running(doc, entries, offset, running, with_cover)
    foot_mid = _al_header(qs[0], "Mark Scheme") or f"{title} • Mark Scheme"
    decorate(doc, author, foot_mid, wm_text, wm_opacity, skip_first=with_cover, plain_first=bool(cover_image))
    doc.save(str(ms_path), garbage=3, deflate=True)
    doc.close()
    for d in docs.values():
        d.close()
    return qp_path, ms_path, {"questions": len(qs), "ms_missing": missing,
                              "topics": len(entries), "qr": len(qr_codes),
                              "qr_folder": qr_folder, "qr_zip": qr_zip, "pages": qpages, "ms_pages": mpages}


def periodic_table_page(doc):
    """The last page of a chemistry booklet or test: the Periodic Table, sideways on a portrait page as in the
    real exam. Subjects without one: nothing."""
    if not PERIODIC_FILE:
        return False
    flow = Flow(doc, A4)
    flow.running = "Periodic Table"
    flow.new_page()
    with pymupdf.open(PERIODIC_FILE) as src:
        area = pymupdf.Rect(flow.ml, flow.mt, flow.rect.width - flow.mr, flow.rect.height - flow.mb)
        flow.page.show_pdf_page(area, src, 0)              # keeps its shape, centred
    return True


def _set_toc_and_running(doc, entries, offset, running, with_cover=False, periodic=False):
    _RUNNING_FINAL.clear()
    for pno, run in running.items():
        _RUNNING_FINAL[pno + offset] = run
    toc, last_unit = [], None
    for unit, topic, pidx, cnt in entries:
        if unit and unit != last_unit:
            toc.append([1, unit, pidx + offset + 1])
        last_unit = unit
        toc.append([2 if unit else 1, f"{topic} ({cnt})", pidx + offset + 1])
    toc.insert(0, [1, "Contents", 2 if with_cover else 1])
    if periodic:
        toc.append([1, "Periodic Table", len(doc)])
    doc.set_toc(toc)


# MCQ answer table ---------------------------------------------------------
_COLS = [("No.", 0), ("Paper", 60), ("Exam Q", 250), ("Answer", 340)]


def _mcq_header(flow):
    flow.ensure(40)
    p, x, y = flow.page, flow.ml, flow.y
    p.draw_rect(pymupdf.Rect(x, y, x + 420, y + 18), color=None, fill=BRAND)
    for name, dx in _COLS:
        _text(p, x + 8 + dx, y + 12.5, name, 9.5, "hebo", (1, 1, 1))
    flow.y += 20


def _mcq_row(flow, n, q):
    if flow.room() < 18:
        flow.new_page()
        _mcq_header(flow)
    p, x, y = flow.page, flow.ml, flow.y
    if n % 2 == 0:
        p.draw_rect(pymupdf.Rect(x, y, x + 420, y + 16), color=None, fill=LIGHT)
    _text(p, x + 8, y + 11.5, str(n), 10, "hebo", BRAND)
    _text(p, x + 8 + 60, y + 11.5, q["code"], 10, "helv", DARK)
    _text(p, x + 8 + 250, y + 11.5, f"Q{q['qnum']}", 10, "helv", DARK)
    _text(p, x + 8 + 340, y + 11.5, q["ms_answer"] or "?", 11, "hebo", DARK)
    flow.y += 16
