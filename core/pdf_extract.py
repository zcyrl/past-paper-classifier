"""PDF extractor: everything written in a PDF -> Markdown, with its pictures and diagrams as image files.

    from core.pdf_extract import extract_pdf
    report = extract_pdf("notes.pdf", "out/")        # writes out/notes/notes.md, notes.json, images/

What comes out, in reading order, page by page:
  - text: headings (from font size), paragraphs, bullet lists (character bullets *and* drawn bullets),
    bold / italic, sub- and superscripts (H<sub>2</sub>O, dm<sup>-3</sup>), annotations / comments;
  - tables -> Markdown tables (cell text rebuilt the same way, so formulas keep their subscripts);
  - pictures embedded in the PDF -> images/ (original JPEG/PNG when possible, deduplicated);
  - vector diagrams (graphs, apparatus, structures, handwriting drawn as paths) -> rendered PNGs, with
    the words written on the diagram listed under it so they stay searchable;
  - scanned pages -> OCR text (Tesseract, when installed) plus a picture of the page.
Headers, footers, page numbers and logos that repeat on most pages are dropped.

Why characters are rebuilt by hand: many PDFs (Save My Exams notes, for one) put subscripts and superscripts
on a separate, overlapping text line and leave a blank space where they belong. PyMuPDF then reports
"(CH ) CBr" and, elsewhere, a lonely "3 3". Each small-font line is merged back into the line it sits on
and the blanks it covers are removed, so the result reads (CH<sub>3</sub>)<sub>3</sub>CBr.

No UI code here; the command-line front end is tools/pdf_extract.py. Needs only PyMuPDF (already in
requirements.txt); OCR also needs the tesseract program.
"""
from __future__ import annotations

import json
import re
import shutil
import statistics
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pymupdf

# Expand ligatures (fi, fl), keep everything else PyMuPDF normally returns.
_TEXT_FLAGS = (pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_LIGATURES) | pymupdf.TEXT_PRESERVE_WHITESPACE
_STAT_FLAGS = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES

# Characters that start a bullet point when they are the first thing on a line. A middle dot counts only when a
# space follows it ("· point"), never inside a formula: CuSO4·5H2O.
BULLET_CHARS = set("•▪●◦○■□‣⁃◆◇➢➤►▸✓✔➔→") - {"→"}
_PRIVATE_BULLETS = {"", "", "", "", "", ""}  # Symbol/Wingdings bullets
# A line that starts a numbered point, a lettered option or a part of a question
_LIST_START = re.compile(r"^(\(?\d{1,2}[.)]|\(?[a-h]\)|\([ivx]{1,4}\))\s+")
_WEAK_START = re.compile(r"^(\d{1,2}\s+(?=[A-Z(])|[A-D]\s+(?=\S))")
# ... or a short bold label: **12**, **A**, **Answer 1:**
_BOLD_START = re.compile(r"^\*\*[^*]{1,14}\*\*(\s|$)")
_ZERO_WIDTH = {"\u200b", "\u200c", "\u200d", "\ufeff", "\u00ad"}
_BOLD_RE = re.compile(r"bold|black|heavy|semibold|demibold|extrabold", re.I)
_ITALIC_RE = re.compile(r"italic|oblique", re.I)


# --------------------------------------------------------------------------------------------- data types
class Char:
    __slots__ = ("c", "x0", "y0", "x1", "y1", "size", "bold", "italic", "sup", "base")

    def __init__(self, c, bbox, size, bold, italic, sup, base):
        self.c = c
        self.x0, self.y0, self.x1, self.y1 = bbox
        self.size = size
        self.bold = bold
        self.italic = italic
        self.sup = sup
        self.base = base  # baseline y


class Line:
    __slots__ = ("chars", "x0", "y0", "x1", "y1", "size", "horizontal", "bullet", "text", "plain")

    def __init__(self, chars, horizontal=True):
        self.chars = chars
        self.horizontal = horizontal
        self.bullet = None  # indent x of a bullet that belongs to this line
        self.text = ""      # Markdown
        self.plain = ""     # plain text (for matching / stats)
        self.refresh()

    def refresh(self):
        cs = self.chars
        self.x0 = min(c.x0 for c in cs)
        self.y0 = min(c.y0 for c in cs)
        self.x1 = max(c.x1 for c in cs)
        self.y1 = max(c.y1 for c in cs)
        sizes = [c.size for c in cs if not c.c.isspace()] or [c.size for c in cs]
        self.size = max(sizes) if len(sizes) < 3 else statistics.median_high(sizes)

    @property
    def bbox(self):
        return (self.x0, self.y0, self.x1, self.y1)

    @property
    def height(self):
        return max(self.y1 - self.y0, 1.0)


@dataclass
class Element:
    kind: str                 # heading | para | item | table | image | figure | note | ocr_page | page
    page: int                 # 1-based
    bbox: tuple
    md: str = ""
    text: str = ""
    level: int = 0
    image: str | None = None  # path relative to the .md
    labels: list = field(default_factory=list)
    quote: int = 0            # number of the box it sits in (Worked Example, Exam Tip, notes), 0 = none


@dataclass
class Report:
    source: str
    markdown: str = ""
    json: str = ""
    pages: int = 0
    characters: int = 0
    headings: int = 0
    paragraphs: int = 0
    list_items: int = 0
    tables: int = 0
    images: int = 0
    figures: int = 0
    notes: int = 0
    ocr_pages: list = field(default_factory=list)
    scanned_without_ocr: list = field(default_factory=list)
    outlined_pages: list = field(default_factory=list)   # text drawn as shapes, read with OCR
    unreadable_glyphs: int = 0
    warnings: list = field(default_factory=list)
    seconds: float = 0.0

    def summary(self) -> str:
        bits = [f"{self.pages} pages", f"{self.characters:,} chars", f"{self.headings} headings",
                f"{self.paragraphs} paragraphs", f"{self.list_items} list items", f"{self.tables} tables",
                f"{self.images} pictures", f"{self.figures} diagrams"]
        if self.notes:
            bits.append(f"{self.notes} notes")
        if self.ocr_pages:
            bits.append(f"OCR on {len(self.ocr_pages)} pages")
        return ", ".join(bits) + f" ({self.seconds:.1f}s)"


# --------------------------------------------------------------------------------------------- helpers
def _norm(t: str) -> str:
    return " ".join(t.replace("\xa0", " ").split())


def _area(r) -> float:
    return max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])


def _inter(a, b) -> float:
    return _area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


def _inside(inner, outer, frac=0.6) -> bool:
    a = _area(inner)
    return a > 0 and _inter(inner, outer) / a >= frac


def _grow(r, d):
    return (r[0] - d, r[1] - d, r[2] + d, r[3] + d)


def _union(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _vover(a, b) -> float:
    """Vertical overlap of two boxes, as a share of the shorter one."""
    o = min(a[3], b[3]) - max(a[1], b[1])
    h = min(a[3] - a[1], b[3] - b[1])
    return o / h if h > 0 else 0.0


_MD_ESCAPE = str.maketrans({"\\": "\\\\", "*": "\\*", "_": "\\_", "`": "\\`", "<": "&lt;", ">": "&gt;"})


def _esc(s: str) -> str:
    return s.translate(_MD_ESCAPE)


def _draw_key(d) -> tuple:
    r = d["rect"]
    return (round(r.x0), round(r.y0), round(r.width), round(r.height), len(d.get("items", ())))


def _short_label(plain: str) -> bool:
    """Words that label a diagram: letters, numbers, units, short names; not the start of a question."""
    return not re.match(r"^(\(?[a-z]\)|\(?[ivx]+\)|\d{1,2}\s+[A-Z])\s", plain) and not plain.endswith((".", "?", ":"))


def quote_only_marks(plain: str) -> bool:
    """Chemical formulae / atom labels in a big font: H CH3, C=O, OH."""
    words = re.findall(r"[^\W\d_]+", plain)
    return bool(words) and all(len(w) <= 3 and w[:1].isupper() for w in words) and len(plain) <= 20


def _repeat_key(text: str, y: float) -> tuple:
    return (re.sub(r"\d+", "#", re.sub(r"\s+", "", text).lower()), round(y / 12))


# --------------------------------------------------------------------------------------------- text lines
def _raw_lines(page, textpage=None) -> list[Line]:
    raw = page.get_text("rawdict", flags=_TEXT_FLAGS, textpage=textpage)
    out = []
    for b in raw["blocks"]:
        if b.get("type") != 0:
            continue
        for ln in b["lines"]:
            dx, dy = ln["dir"]
            chars = []
            for s in ln["spans"]:
                font, fl = s.get("font", ""), s.get("flags", 0)
                bold = bool(fl & 16) or bool(_BOLD_RE.search(font))
                italic = bool(fl & 2) or bool(_ITALIC_RE.search(font))
                sup = bool(fl & 1)
                for ch in s["chars"]:
                    c = ch["c"]
                    if c == "\xa0":
                        c = " "
                    if c in ("\r", "\n"):
                        continue
                    chars.append(Char(c, ch["bbox"], s["size"], bold, italic, sup, ch["origin"][1]))
            if chars and any(not c.c.isspace() for c in chars):
                out.append(Line(chars, horizontal=abs(dy) < 0.2 and dx > 0))
    return out


def _interleave(a: list, b: list) -> list:
    """Merge two character runs by x position, keeping each run's own order (ligatures such as "ffe" come out
    of PyMuPDF with overlapping boxes, so a plain sort by x would scramble them)."""
    out, i, j = [], 0, 0
    while i < len(a) and j < len(b):
        if b[j].x0 < a[i].x0 - 0.01:
            out.append(b[j])
            j += 1
        else:
            out.append(a[i])
            i += 1
    return out + a[i:] + b[j:]


def _fits_in_gaps(small: "Line", host: "Line") -> bool:
    """True when the small line's characters sit in the host's blanks or past its ends (real sub/superscripts),
    not on top of its letters (a dotted answer line under handwriting, a stamp over text)."""
    solid = [c for c in host.chars if not c.c.isspace()]
    hits = 0
    total = 0
    for c in small.chars:
        if c.c.isspace():
            continue
        total += 1
        w = max(c.x1 - c.x0, 0.1)
        if any(min(c.x1, s.x1) - max(c.x0, s.x0) > 0.35 * w for s in solid):
            hits += 1
    return total > 0 and hits <= max(0, total // 5)


def _ocr_lines(page, dpi: int = 300, lang: str = "eng") -> list[Line]:
    """OCR one page with the tesseract program (its TSV word boxes). About 4x faster than PyMuPDF's built-in
    OCR on these pages. Words get evenly split character boxes: enough for line building and for putting
    real symbols back (_inject_real_chars); OCR text never gets sub/superscripts anyway."""
    import subprocess
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    r = subprocess.run(["tesseract", "stdin", "stdout", "-l", lang, "--psm", "3", "tsv"],
                       input=pix.tobytes("png"), capture_output=True, timeout=600)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace").strip()[-300:] or f"tesseract exit {r.returncode}")
    pr = page.rect
    sx, sy = pr.width / pix.width, pr.height / pix.height
    groups: dict[tuple, list] = {}
    for row in r.stdout.decode("utf-8", "replace").splitlines()[1:]:
        f = row.split("\t")
        if len(f) < 12 or f[0] != "5" or not f[11].strip():
            continue
        left, top, w, h = (int(v) for v in f[6:10])
        x0, y0 = pr.x0 + left * sx, pr.y0 + top * sy
        groups.setdefault((f[2], f[3], f[4]), []).append((x0, y0, x0 + w * sx, y0 + h * sy, f[11].strip()))
    lines = []
    for words in groups.values():
        words.sort()
        y0 = min(w[1] for w in words)
        y1 = max(w[3] for w in words)
        size = y1 - y0
        chars = []
        for k, (wx0, wy0, wx1, wy1, text) in enumerate(words):
            if k:
                px1 = words[k - 1][2]
                chars.append(Char(" ", (px1, y0, max(wx0, px1 + 0.1), y1), size, False, False, False, y1))
            step = (wx1 - wx0) / max(len(text), 1)
            for i, c in enumerate(text):
                chars.append(Char(c, (wx0 + i * step, wy0, wx0 + (i + 1) * step, wy1), size, False, False, False, wy1))
        lines.append(Line(chars))
    return lines


def _merge_lines(lines: list[Line]) -> list[Line]:
    """Put sub/superscripts back into the line they belong to, and join pieces of one line that PyMuPDF split."""
    horiz = [ln for ln in lines if ln.horizontal]
    other = [ln for ln in lines if not ln.horizontal]
    # 1) small-font lines into the bigger line they overlap
    horiz.sort(key=lambda ln: -ln.size)
    kept: list[Line] = []
    for ln in horiz:
        host, best = None, 0.0
        for h in kept:
            if h.size < ln.size * 1.12:
                continue
            if ln.x0 > h.x1 + h.size * 0.6 or ln.x1 < h.x0 - h.size * 0.6:
                continue
            ov = _vover(ln.bbox, h.bbox)
            if ov > best and _fits_in_gaps(ln, h):
                host, best = h, ov
        if host is not None and best >= 0.3:
            host.chars = _interleave(host.chars, ln.chars)
            host.refresh()
        else:
            kept.append(ln)
    # 2) same-size pieces on one baseline, close together
    kept.sort(key=lambda ln: (ln.y0, ln.x0))
    merged: list[Line] = []
    for ln in kept:
        for m in merged[-6:]:
            if (_vover(ln.bbox, m.bbox) > 0.6 and abs(ln.size - m.size) < 0.6
                    and -m.size * 0.3 < ln.x0 - m.x1 < m.size * 0.9):
                m.chars = _interleave(m.chars, ln.chars)
                m.refresh()
                break
        else:
            merged.append(ln)
    for ln in merged + other:
        _clean_chars(ln)
    return merged + other


def _inject_real_chars(ocr_lines: list[Line], real_lines: list[Line]):
    """Pages printed from an iPhone keep a few symbols (Δ, θ, δ+) as real text while the letters become
    shapes. OCR guesses those symbols ("AH" for ΔH). Put each real symbol in place of the OCR character(s)
    it covers, or into the OCR line it sits on."""
    for rl in real_lines:
        for rc in rl.chars:
            if rc.c.isspace():
                continue
            area = max((rc.x1 - rc.x0) * (rc.y1 - rc.y0), 0.1)
            host, best = None, 0.0
            for ln in ocr_lines:
                if _vover(ln.bbox, (rc.x0, rc.y0, rc.x1, rc.y1)) > 0.3 and ln.x0 - 3 <= rc.x0 <= ln.x1 + 3:
                    ov = _vover(ln.bbox, (rc.x0, rc.y0, rc.x1, rc.y1))
                    if ov > best:
                        host, best = ln, ov
            if host is None:
                continue
            hits = [i for i, c in enumerate(host.chars)
                    if not c.c.isspace() and _inter((c.x0, c.y0, c.x1, c.y1), (rc.x0, rc.y0, rc.x1, rc.y1)) > 0.3 * min(
                        area, max((c.x1 - c.x0) * (c.y1 - c.y0), 0.1))]
            new = Char(rc.c, (rc.x0, rc.y0, rc.x1, rc.y1), rc.size, False, False, False, rc.base)
            if hits:
                host.chars = host.chars[:hits[0]] + [new] + [c for i, c in enumerate(host.chars)
                                                             if i > hits[0] and i not in hits]
            else:
                k = next((i for i, c in enumerate(host.chars) if c.x0 > rc.x0), len(host.chars))
                host.chars.insert(k, new)
            host.refresh()


def _merge_ocr_rows(lines: list[Line]) -> list[Line]:
    """OCR splits one printed line into pieces whose boxes overlap and start at slightly different heights.
    Glue pieces of the same row back together, left to right, with a space between them."""
    lines = sorted(lines, key=lambda l: l.x0)
    out: list[Line] = []
    for ln in lines:
        for m in out:
            if (_vover(ln.bbox, m.bbox) > 0.5 and ln.x0 >= m.x0
                    and ln.x0 - m.x1 < max(m.size, ln.size) * 1.5):
                c0 = ln.chars[0]
                sp = Char(" ", (m.x1, c0.y0, m.x1 + 0.1, c0.y1), c0.size, False, False, False, c0.base)
                m.chars = m.chars + [sp] + ln.chars
                m.refresh()
                break
        else:
            out.append(ln)
    return out


def _clean_chars(ln: Line):
    cs = ln.chars
    solid = [c for c in cs if not c.c.isspace()]
    keep = []
    for c in cs:
        if c.c.isspace() and ln.horizontal:
            w = max(c.x1 - c.x0, 0.1)
            # a blank covered by a character of another size: a sub/superscript over a placeholder blank, or a
            # script line's own blank over a letter. A blank touching a letter of the same size is a word space.
            if any(abs(s.size - c.size) > 0.08 * max(s.size, c.size) and min(c.x1, s.x1) - max(c.x0, s.x0) > 0.5 * w
                   for s in solid):
                continue
        keep.append(c)
    # duplicated glyphs (fake bold drawn twice at almost the same spot)
    out = []
    for c in keep:
        if out and c.c == out[-1].c and not c.c.isspace() and abs(c.x0 - out[-1].x0) < 0.6 and abs(c.y0 - out[-1].y0) < 0.6:
            continue
        out.append(c)
    ln.chars = out
    ln.refresh()


def _scripts(ln: Line) -> list[str]:
    """'n', 'sub' or 'sup' for each char of a line."""
    normal = [c for c in ln.chars if c.size >= ln.size * 0.88 and not c.c.isspace()]
    if not normal:
        return ["n"] * len(ln.chars)
    base = statistics.median(c.base for c in normal)
    mid = statistics.median((c.y0 + c.y1) / 2 for c in normal)
    pos = []
    for c in ln.chars:
        if c.sup and c.size < ln.size:
            pos.append("sup")
        elif c.size < ln.size * 0.88 and ln.horizontal:
            cm = (c.y0 + c.y1) / 2
            if cm < mid - 0.12 * ln.size or c.base < base - 0.22 * ln.size:
                pos.append("sup")
            elif cm > mid + 0.06 * ln.size or c.base > base + 0.06 * ln.size:
                pos.append("sub")
            else:
                pos.append("n")
        else:
            pos.append("n")
    # a blank between two script chars of the same kind belongs to them
    for i in range(1, len(pos) - 1):
        if ln.chars[i].c.isspace() and pos[i - 1] == pos[i + 1] != "n":
            pos[i] = pos[i - 1]
    return pos


def _render_line(ln: Line, allow_bold: bool, scripts: bool = True) -> tuple[str, str]:
    """(markdown, plain) for one line. scripts=False for OCR text, whose letter sizes are only estimates."""
    cs = ln.chars
    pos = _scripts(ln) if scripts else ["n"] * len(cs)
    # insert spaces where PyMuPDF left a visible gap without a blank
    pieces = []  # (char, pos, bold, italic)
    prev = None
    for c, p in zip(cs, pos):
        if prev is not None and ln.horizontal and not c.c.isspace() and not prev.c.isspace():
            gap = c.x0 - prev.x1
            if gap > 0.25 * min(c.size, prev.size) + 0.5:
                pieces.append((" ", "n", False, False))
        pieces.append((c.c, p, c.bold and allow_bold, c.italic))
        prev = c
    # group runs
    md, plain = [], []
    runs = []  # [style or None for blanks, chars]
    for ch, p, b, i in pieces:
        key = None if ch.isspace() else (p, b, i)
        if runs and runs[-1][0] == key:
            runs[-1][1].append(ch)
        else:
            runs.append([key, [ch]])
    # a blank between two runs of the same style joins them: **two words**, not **two** **words**
    k = 1
    while k < len(runs) - 1:
        if runs[k][0] is None and runs[k - 1][0] == runs[k + 1][0]:
            runs[k - 1][1] += runs[k][1] + runs[k + 1][1]
            del runs[k:k + 2]
        else:
            k += 1
    for key, chs in runs:
        s = "".join(chs)
        plain.append(s)
        if key is None:
            md.append(s)
            continue
        p, b, i = key
        lead = s[: len(s) - len(s.lstrip())]
        trail = s[len(s.rstrip()):]
        core = _esc(s.strip())
        if not core:
            md.append(s)
            continue
        if p == "sub":
            core = f"<sub>{core}</sub>"
        elif p == "sup":
            core = f"<sup>{core}</sup>"
        if i:
            core = f"*{core}*"
        if b:
            core = f"**{core}**"
        md.append(lead + core + trail)
    text = re.sub(r"\*\*\*\*", "", "".join(md))           # **a****b** -> **ab**
    text = re.sub(r"</sub><sub>|</sup><sup>", "", text)
    text = re.sub(r"\.{8,}", "........", text)               # answer lines in exam papers
    text = re.sub(r"[ \t]{2,}", " ", text).strip()
    plain_s = re.sub(r"\s+", " ", "".join(plain)).strip()
    return text, plain_s


# --------------------------------------------------------------------------------------------- the extractor
class _Extractor:
    def __init__(self, src: Path, out_root: Path, *, dpi=200, ocr="auto", keep_repeats=False,
                 page_images=False, pages=None, tables=True, min_image=24, log=None, progress=None):
        self.src = src
        self.doc = pymupdf.open(str(src))
        if self.doc.needs_pass:
            raise ValueError(f"{src.name} is password protected")
        self.stem = re.sub(r"[^\w\-. ()&]+", "_", src.stem).strip() or "document"
        self.out = out_root / self.stem
        self.img_dir = self.out / "images"
        self.dpi = dpi
        self.ocr = ocr
        self.keep_repeats = keep_repeats
        self.page_images = page_images
        self.tables = tables
        self.min_image = min_image
        self.log = log or (lambda *_: None)
        self.progress = progress or (lambda done, total: None)   # called as pages finish
        n = len(self.doc)
        self.pages = [p for p in (pages or range(1, n + 1)) if 1 <= p <= n]
        self.report = Report(source=str(src))
        self.saved_images: dict[str, str] = {}  # digest -> relative path
        self.tesseract = shutil.which("tesseract") is not None
        self.options = dict(dpi=dpi, ocr=ocr, keep_repeats=keep_repeats, page_images=page_images,
                            tables=tables, min_image=min_image)

    # ---- pass 1: statistics over the whole document
    def _stats(self):
        sizes = Counter()
        line_pages = defaultdict(set)
        img_pages = defaultdict(set)
        draw_pages = defaultdict(set)
        bold_chars = all_chars = 0
        for pno in self.pages:
            page = self.doc[pno - 1]
            d = page.get_text("dict", flags=_STAT_FLAGS)
            for b in d["blocks"]:
                for ln in b.get("lines", []):
                    t = "".join(s["text"] for s in ln["spans"])
                    nt = len(t.strip())
                    if not nt:
                        continue
                    for s in ln["spans"]:
                        # letters and digits only: dotted answer lines and big bullet glyphs would skew it
                        k = sum(ch.isalnum() for ch in s["text"])
                        sizes[round(s["size"] * 2) / 2] += k
                        all_chars += k
                        if s["flags"] & 16 or _BOLD_RE.search(s.get("font", "")):
                            bold_chars += k
                    line_pages[_repeat_key(t, ln["bbox"][1])].add(pno)
            try:
                for dr in page.get_drawings():
                    draw_pages[_draw_key(dr)].add(pno)
            except Exception:
                pass
            for info in page.get_image_info(hashes=True):
                bb = info["bbox"]
                img_pages[(info.get("digest", b"").hex() if info.get("digest") else "", round(bb[0] / 8), round(bb[1] / 8))].add(pno)
        n = len(self.pages)
        self.body = sizes.most_common(1)[0][0] if sizes else 10.0
        # on at least 35% of pages (exam papers print "Turn over" on every other page)
        threshold = max(3, int(n * 0.35 + 0.999)) if n >= 3 else 10**9
        self.repeat_lines = set() if self.keep_repeats else {k for k, v in line_pages.items() if len(v) >= threshold}
        self.repeat_imgs = {k for k, v in img_pages.items() if len(v) >= threshold}
        self.repeat_draws = {k for k, v in draw_pages.items() if len(v) >= threshold}
        self.allow_bold = not (all_chars and bold_chars / all_chars > 0.6)
        # heading sizes: the bigger-than-body sizes, largest first -> #, ##, ###, ####
        # (with more than four such sizes, the biggest ones, usually cover titles, all share level 1)
        # a size that carries more than 12% of all the text is a second body size (e.g. question text next to
        # small-print notes), not a heading size
        total = sum(sizes.values()) or 1
        big = sorted({s for s, cnt in sizes.items()
                      if s >= self.body * 1.15 and cnt >= 2 and cnt / total <= 0.12}, reverse=True)
        self.body_sizes = {s for s, cnt in sizes.items() if cnt / total > 0.12}
        extra = max(0, len(big) - 4)
        self.heading_level = {s: max(1, i - extra + 1) for i, s in enumerate(big)}

    def _heading_level(self, size: float) -> int:
        if getattr(self, "ocr_now", False):
            # OCR only estimates letter sizes: headings only for lines clearly taller than the page's body text
            if not getattr(self, "outlined_now", False):
                return 0
            r = size / max(getattr(self, "ocr_body", size), 1)
            return 1 if r >= 2.0 else 2 if r >= 1.55 else 3 if r >= 1.3 else 0
        s = round(size * 2) / 2
        if s in self.heading_level:
            return self.heading_level[s]
        if s in self.body_sizes:
            return 0
        if size >= self.body * 1.15:
            cands = [lv for sz, lv in self.heading_level.items() if sz <= s]
            return min(cands) if cands else 4
        return 0

    # ---- images
    def _write_pixmap(self, pix, name) -> str:
        if pix.colorspace is not None and pix.colorspace.n not in (1, 3):
            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        if pix.alpha and pix.colorspace is None:
            pix = pymupdf.Pixmap(pix, 0)
        self.img_dir.mkdir(parents=True, exist_ok=True)
        path = self.img_dir / f"{name}.png"
        pix.save(str(path))
        return f"images/{path.name}"

    def _render_clip(self, page, rect, name) -> str | None:
        """Picture of part of the page (None when that part is empty or off the page)."""
        r = pymupdf.Rect(rect) & page.rect
        if r.is_empty or r.width < 2 or r.height < 2:
            return None
        try:
            pix = page.get_pixmap(clip=r, dpi=self.dpi, annots=True)
            if pix.width < 1 or pix.height < 1:
                return None
            return self._write_pixmap(pix, name)
        except Exception as e:
            self.report.warnings.append(f"page {page.number + 1}: could not draw {name} ({e})")
            return None

    def _save_raster(self, page, info, name) -> str:
        digest = info.get("digest")
        key = digest.hex() if digest else None
        if key and key in self.saved_images:
            return self.saved_images[key]
        xref = info.get("xref", 0)
        rel = None
        tr = info.get("transform", (1, 0, 0, 1, 0, 0))
        straight = abs(tr[1]) < 1e-3 and abs(tr[2]) < 1e-3 and tr[0] > 0
        if xref and straight:
            try:
                ex = self.doc.extract_image(xref)
                if ex and ex.get("ext") in ("jpeg", "jpg", "png") and not ex.get("smask") and ex.get("colorspace", 3) in (1, 3):
                    self.img_dir.mkdir(parents=True, exist_ok=True)
                    path = self.img_dir / f"{name}.{ 'jpg' if ex['ext'] in ('jpeg', 'jpg') else 'png'}"
                    path.write_bytes(ex["image"])
                    rel = f"images/{path.name}"
                else:
                    pix = pymupdf.Pixmap(self.doc, xref)
                    if ex and ex.get("smask"):
                        try:
                            pix = pymupdf.Pixmap(pix, pymupdf.Pixmap(self.doc, ex["smask"]))
                        except Exception:
                            pass
                    rel = self._write_pixmap(pix, name)
            except Exception as e:  # odd encodings: fall back to what is on the page
                self.report.warnings.append(f"page {page.number + 1}: picture {xref} re-rendered ({e})")
        if rel is None:
            rel = self._render_clip(page, info["bbox"], name)
        if key:
            self.saved_images[key] = rel
        return rel

    # ---- drawings -> bullets, text boxes and diagram regions
    def _drawings(self, page, table_boxes, lines):
        """Returns (bullet boxes, text boxes, diagram clusters, curves in tiny clusters).
        A cluster is (bbox, curves, paths, stroked paths). Many curves in tiny clusters = ticks and crosses in ink."""
        pr = page.rect
        bullets, boxes, paths = [], [], []
        drawings = getattr(self, "_page_drawings", None)
        if drawings is None:
            return [], [], [], 0
        for d in drawings:
            r = d["rect"]
            w, h = r.width, r.height
            box = (r.x0, r.y0, r.x1, r.y1)
            if w * h > pr.width * pr.height * 0.5:          # page background / frame
                continue
            if _draw_key(d) in self.repeat_draws:               # logos, rules, frames on every page
                continue
            kinds = [it[0] for it in d.get("items", [])]
            if (1.2 <= w <= 8 and 1.2 <= h <= 8 and d.get("fill") is not None and abs(w - h) < 2.5
                    and (kinds in (["re"], ["qu"]) or (len(kinds) <= 5 and set(kinds) <= {"c", "l"} and len(kinds) >= 3))):
                bullets.append(box)
                continue
            if any(_inside(box, tb, 0.8) for tb in table_boxes):
                continue
            kinds = [it[0] for it in d.get("items", [])]
            # plain rules and underlines are layout, not diagrams
            if (w < 2.5 or h < 2.5) and all(k in ("l", "re") for k in kinds):
                continue
            # a frame or shaded panel around text (Worked Example, Exam Tip, examiner notes) -> quote box
            if w >= 40 and h >= 14 and len(kinds) <= 12 and sum(k == "c" for k in kinds) <= 8:
                inner = [ln for ln in lines if _inside(ln.bbox, box, 0.8)]
                cover = sum(_area(ln.bbox) for ln in inner) / max(w * h, 1)
                if inner and (cover >= 0.12 or sum(len(ln.plain) for ln in inner) >= 40):
                    boxes.append(box)
                    continue
            paths.append((box, kinds, d.get("type") in ("s", "fs")))
        figs, loose_curves = self._cluster(paths)
        return bullets, boxes, figs, loose_curves

    def _cluster(self, paths):
        if not paths:
            return [], 0
        tol = 6.0
        boxes = [list(p[0]) for p in paths]
        kinds = [list(p[1]) for p in paths]
        stroked = [p[2] for p in paths]
        nstroked = [int(p[2]) for p in paths]
        counts = [1] * len(paths)
        changed = True
        while changed:
            changed = False
            order = sorted(range(len(boxes)), key=lambda i: boxes[i][0])
            alive = set(order)
            for a_i, a in enumerate(order):
                if a not in alive:
                    continue
                for b in order[a_i + 1:]:
                    if b not in alive:
                        continue
                    if boxes[b][0] > boxes[a][2] + tol:
                        break
                    if _inter(_grow(boxes[a], tol), boxes[b]) > 0 or _inter(_grow(boxes[b], tol), boxes[a]) > 0:
                        boxes[a] = list(_union(boxes[a], boxes[b]))
                        kinds[a] += kinds[b]
                        counts[a] += counts[b]
                        stroked[a] = stroked[a] and stroked[b]
                        nstroked[a] += nstroked[b]
                        alive.discard(b)
                        changed = True
            boxes = [boxes[i] for i in sorted(alive)]
            kinds = [kinds[i] for i in sorted(alive)]
            counts = [counts[i] for i in sorted(alive)]
            stroked = [stroked[i] for i in sorted(alive)]
            nstroked = [nstroked[i] for i in sorted(alive)]
        # loose curves: pen strokes (ticks, crosses) count fully; filled shapes (icons, logo letters) count
        # only in bulk, e.g. handwriting stored as outlines
        out, loose = [], 0.0
        for box, ks, n, st, ns in zip(boxes, kinds, counts, stroked, nstroked):
            w, h = box[2] - box[0], box[3] - box[1]
            curves = sum(k in ("c", "qu") for k in ks)
            if w < 20 or h < 20 or w * h < 1200:
                loose += curves if st else curves / 40
                continue
            lines = sum(k == "l" for k in ks)
            rects = sum(k == "re" for k in ks)
            if curves == 0 and lines + rects <= 8 and n <= 6:
                continue  # a frame or a few rules
            if curves == 0 and lines == 0 and rects <= 12:
                continue  # stacked boxes (highlight bars, cell shading)
            out.append((tuple(box), curves, n, ns))
        return out, loose

    # ---- tables
    def _find_tables(self, page):
        if not self.tables:
            return []
        try:
            tabs = page.find_tables()
        except Exception as e:
            self.report.warnings.append(f"page {page.number + 1}: table search failed ({e})")
            return []
        out = []
        for t in tabs.tables:
            if t.row_count < 2 or t.col_count < 2:
                continue
            out.append(t)
        return out

    def _table_md(self, t, lines: list[Line]) -> tuple[str, str, set]:
        used = set()
        grid = []
        for row in t.rows:
            cells = []
            for cell in row.cells:
                if cell is None:
                    cells.append("")
                    continue
                inside = [i for i, ln in enumerate(lines)
                          if i not in used and _inside(ln.bbox, cell, 0.5)]
                inside.sort(key=lambda i: (lines[i].y0, lines[i].x0))
                used.update(inside)
                cells.append(" ".join(lines[i].text for i in inside).replace("|", "\\|"))
            grid.append(cells)
        filled = sum(1 for r in grid for c in r if c.strip())
        if filled < 2:
            return "", "", set()
        ncol = max(len(r) for r in grid)
        grid = [r + [""] * (ncol - len(r)) for r in grid]
        # drop columns that are empty all the way down
        keep = [j for j in range(ncol) if any(r[j].strip() for r in grid)]
        grid = [[r[j] for j in keep] for r in grid]
        md = ["| " + " | ".join(grid[0]) + " |", "| " + " | ".join("---" for _ in keep) + " |"]
        md += ["| " + " | ".join(r) + " |" for r in grid[1:]]
        plain = "\n".join(" | ".join(r) for r in grid)
        return "\n".join(md), plain, used

    # ---- reading order
    @staticmethod
    def _order(elems: list[Element], width: float) -> list[Element]:
        mid = width / 2
        left = [e for e in elems if e.bbox[2] <= mid + 8]
        right = [e for e in elems if e.bbox[0] >= mid - 8]
        pairs = sum(1 for a in left for b in right if _vover(a.bbox, b.bbox) > 0.3)
        if len(left) < 3 or len(right) < 3 or pairs < 3:
            return sorted(elems, key=lambda e: (round(e.bbox[1] / 3), e.bbox[0]))
        full = sorted((e for e in elems if e not in left and e not in right), key=lambda e: e.bbox[1])
        out, rest = [], [e for e in elems if e in left or e in right]
        top = -1e9
        for f in full + [None]:
            bottom = f.bbox[1] if f else 1e9
            band = [e for e in rest if top <= (e.bbox[1] + e.bbox[3]) / 2 < bottom]
            out += sorted((e for e in band if e in left), key=lambda e: (e.bbox[1], e.bbox[0]))
            out += sorted((e for e in band if e not in left), key=lambda e: (e.bbox[1], e.bbox[0]))
            if f:
                out.append(f)
                top = f.bbox[1]
        return out

    # ---- lines -> paragraphs / list items / headings
    # (headings need a real word: "(1)", "H CH3" or "52 / 60" in a big font are not headings)
    def _blocks(self, lines: list[Line], pno: int, boxes=()) -> list[Element]:
        if not lines:
            return []

        def box_of(ln):
            inside = [bx for bx in boxes if _inside(ln.bbox, bx, 0.6)]
            return min(inside, key=_area) if inside else None

        lines = sorted(lines, key=lambda ln: (round(ln.y0 / 2), ln.x0))
        boxed = {id(ln): box_of(ln) for ln in lines}
        elems: list[Element] = []
        cur: list[Line] = []

        def flush():
            if not cur:
                return
            first = cur[0]
            parts = []
            for ln in cur:
                t = ln.text
                if parts and parts[-1].endswith("-") and not parts[-1].endswith(" -"):
                    parts[-1] = parts[-1] + t
                else:
                    parts.append(t)
            md = " ".join(parts).strip()
            plain = " ".join(ln.plain for ln in cur).strip()
            bbox = (min(l.x0 for l in cur), min(l.y0 for l in cur), max(l.x1 for l in cur), max(l.y1 for l in cur))
            lvl = self._heading_level(first.size)
            bx = boxed[id(first)]
            quote = 0 if bx is None else 1 + boxes.index(bx)
            if first.bullet is not None:
                e = Element("item", pno, bbox, md, plain, level=first.bullet)
            elif lvl and len(plain) <= 160 and not (plain.endswith(".") and len(plain) > 60) and len(re.findall(r"[^\W\d_]{2,}", plain)) >= 1 and not quote_only_marks(plain):
                md = re.sub(r"\*\*(.+?)\*\*", r"\1", md)  # headings are bold already
                e = Element("heading", pno, bbox, md, plain, level=lvl)
            else:
                e = Element("para", pno, bbox, md, plain)
            e.quote = quote
            elems.append(e)
            cur.clear()

        for ln in lines:
            if cur:
                prev = cur[-1]
                same_row = _vover(ln.bbox, prev.bbox) > 0.5
                gap = ln.y0 - prev.y1
                right = max(l.x1 for l in cur)
                new = (
                    ln.bullet is not None
                    or boxed[id(ln)] != boxed[id(prev)]
                    or (not same_row and (
                        gap > max(prev.height, ln.height) * (1.1 if self.ocr_now else 0.65)
                        or abs(ln.size - prev.size) > (2.5 if self.ocr_now else 0.8)
                        or self._heading_level(ln.size) != self._heading_level(prev.size)
                        or ln.x0 < cur[0].x0 - ln.size * (0.8 if cur[0].bullet is not None else 1.6)
                        or ln.x0 > prev.x0 + ln.size * 2.5
                        or ln.x0 > right + 4
                        or _LIST_START.match(ln.plain) is not None
                        or (_WEAK_START.match(ln.plain) is not None and prev.plain[-1:] in ".?!:;)]")
                        or _BOLD_START.match(ln.text) is not None
                        # a short line that ends a sentence ends the paragraph
                        or (prev.plain[-1:] in ".?!:" and prev.x1 < right - ln.size * 4)
                    ))
                )
                if new:
                    flush()
            cur.append(ln)
        flush()
        return elems

    def _mark_bullets(self, lines: list[Line], bullet_boxes):
        # a drawn dot is a bullet only when another one lines up with it (a lone dot is more likely ink)
        bullet_boxes = [b for b in bullet_boxes
                        if sum(abs(o[0] - b[0]) < 1.5 for o in bullet_boxes) >= 2]
        marks = []  # x of each bullet
        for ln in lines:
            if not ln.horizontal:
                continue
            first = next((c for c in ln.chars if not c.c.isspace() and c.c not in _ZERO_WIDTH), None)
            nxt = ln.chars[ln.chars.index(first) + 1] if first and ln.chars.index(first) + 1 < len(ln.chars) else None
            dot_bullet = first is not None and first.c in "·∙" and nxt is not None and nxt.c.isspace()
            if first and (first.c in BULLET_CHARS or first.c in _PRIVATE_BULLETS or dot_bullet):
                ln.chars = [c for c in ln.chars if c is not first]
                if not any(not c.c.isspace() for c in ln.chars):
                    continue
                ln.refresh()
                ln.text, ln.plain = _render_line(ln, self.allow_bold and not self.ocr_now, scripts=not self.ocr_now)
                ln.bullet = first.x0
                marks.append(first.x0)
                continue
            for b in bullet_boxes:
                cy = (b[1] + b[3]) / 2
                if ln.y0 - 1 <= cy <= ln.y1 + 1 and ln.x0 - 22 <= b[2] <= ln.x0 + 8:
                    ln.bullet = b[0]
                    marks.append(b[0])
                    if self.ocr_now and re.match(r"^[^\w(\[\"'$]{1,2}\s", ln.plain):
                        k = next(i for i, c in enumerate(ln.chars) if not c.c.isspace())
                        ln.chars = ln.chars[k + 1:] if len(ln.chars) > k + 1 else ln.chars
                        ln.refresh()
                        ln.text, ln.plain = _render_line(ln, False, scripts=False)
                    break
        if marks:
            base = min(marks)
            for ln in lines:
                if ln.bullet is not None:
                    ln.bullet = min(int(round((ln.bullet - base) / 14)), 5)

    # ---- one page
    def _page(self, pno: int) -> list[Element]:
        page = self.doc[pno - 1]
        pr = page.rect
        elems: list[Element] = []
        textpage = None

        # no real text on the page? Either a scan (one big picture) or text drawn as shapes ("outlined": what
        # printing to PDF from an iPhone does). Both need OCR; repeated headers/footers do not count as text.
        infos = page.get_image_info(hashes=True, xrefs=True)
        body_chars = 0
        for b in page.get_text("dict", flags=_STAT_FLAGS)["blocks"]:
            for l in b.get("lines", []):
                t = "".join(sp["text"] for sp in l["spans"])
                if _repeat_key(t, l["bbox"][1]) not in self.repeat_lines and len(t.strip()) >= 3:
                    body_chars += len(t.strip())
        img_cover = sum(_area(i["bbox"]) for i in infos) / max(_area(tuple(pr)), 1)
        scanned = body_chars < 30 and img_cover > 0.5
        outlined = False
        try:
            self._page_drawings = page.get_drawings()   # read once, used here and by _drawings
        except Exception as e:
            self._page_drawings = None
            self.report.warnings.append(f"page {pno}: drawings unreadable ({e})")
        if body_chars < 30 and not scanned:
            glyphs = sum(1 for d in self._page_drawings or []
                         if d.get("fill") is not None and d["rect"].width < 25 and d["rect"].height < 25)
            outlined = glyphs >= 30
        self.outlined_now = outlined
        if ((scanned or outlined) and self.ocr == "auto") or self.ocr == "always":
            if self.tesseract:
                try:
                    textpage = _ocr_lines(page)
                    self.report.ocr_pages.append(pno)
                except Exception as e:
                    self.report.warnings.append(f"page {pno}: OCR failed ({e})")
            elif scanned or outlined:
                self.report.scanned_without_ocr.append(pno)
        if outlined:
            self.report.outlined_pages.append(pno)
            # keep the real pictures; a picture covering most of the page is a background
            infos = [i for i in infos if _area(i["bbox"]) < _area(tuple(pr)) * 0.4]
        if scanned:
            rel = self._render_clip(page, tuple(pr), f"p{pno:04d}-page")
            if rel:
                elems.append(Element("ocr_page", pno, (0, 0, 0, 0), image=rel))
            infos = []  # the scan itself is the page picture

        self.ocr_now = textpage is not None
        raw = textpage if self.ocr_now else _raw_lines(page)
        if self.ocr_now and outlined:
            _inject_real_chars(raw, _raw_lines(page))
        lines = _merge_ocr_rows(raw) if self.ocr_now else _merge_lines(raw)
        if self.ocr_now and lines:
            self.ocr_body = statistics.median(ln.size for ln in lines)
        for ln in lines:
            ln.text, ln.plain = _render_line(ln, self.allow_bold and not self.ocr_now, scripts=not self.ocr_now)
            self.report.unreadable_glyphs += ln.plain.count("�")
        lines = [ln for ln in lines if ln.plain]
        if self.ocr_now:
            # OCR reads drawn bullets and specks as lone symbols ("=", "«", "e"): not text
            lines = [ln for ln in lines if not re.fullmatch(r"[^\w]{1,3}|\w", ln.plain)]
            if outlined:
                # the header bar and footer of the page (topic name, logo, "Your notes") repeat on every page
                top, bottom = pr.y0 + pr.height * 0.085, pr.y1 - pr.height * 0.085
                lines = [ln for ln in lines if ln.y1 > top and ln.y0 < bottom and
                         not re.fullmatch(r"(?i)your\s*notes", ln.plain)]
        if self.repeat_lines:
            lines = [ln for ln in lines if _repeat_key(ln.plain, ln.y0) not in self.repeat_lines]

        tables = self._find_tables(page) if not scanned else []
        table_boxes = [tuple(t.bbox) for t in tables]
        bullet_boxes, text_boxes, clusters, loose_curves = (self._drawings(page, table_boxes, lines)
                                                            if not scanned else ([], [], [], 0))

        # a drawing region that is mostly text is not a diagram: a decorated panel, or handwriting / marking
        # in ink over typed text. Ink gets one picture of the whole page so the marks are not lost.
        figures, ink = [], loose_curves >= 40 and not outlined
        page_area = _area(tuple(pr))
        for box, curves, n, ns in clusters:
            if outlined and ns < 2:
                continue  # only filled shapes: letters drawn as shapes (header bar, titles), not a diagram
            cover = sum(_inter(ln.bbox, box) for ln in lines) / max(_area(box), 1)
            if cover > 0.18 or _area(box) > page_area * 0.6:
                ink = ink or (curves >= 30 and not outlined)
                continue
            figures.append(box)

        # pictures
        pics = []
        for info in infos:
            bb = tuple(info["bbox"])
            bb = (max(bb[0], pr.x0), max(bb[1], pr.y0), min(bb[2], pr.x1), min(bb[3], pr.y1))
            if bb[2] - bb[0] < self.min_image or bb[3] - bb[1] < self.min_image:
                continue
            key = (info["digest"].hex() if info.get("digest") else "", round(info["bbox"][0] / 8), round(info["bbox"][1] / 8))
            if key in self.repeat_imgs:
                continue
            if any(_inside(bb, tb, 0.9) for tb in table_boxes):
                continue
            pics.append([bb, info])

        # a picture with drawing on top of it (arrows, labels) becomes one rendered diagram
        figs = [list(f) for f in figures]
        for p in pics:
            for f in figs:
                if _inter(_grow(p[0], 2), f) > 0:
                    f[:] = list(_union(f, p[0]))
                    p[1] = None
        pics = [p for p in pics if p[1] is not None]
        figs = self._merge_boxes([tuple(f) for f in figs], 16)  # parts of one drawing (ions, arrows, A-D options)

        # text that sits on a diagram or picture: its labels
        used = set()
        fig_elems = []
        for k, f in enumerate(figs, 1):
            region = f
            inside = [i for i, ln in enumerate(lines) if _inside(ln.bbox, _grow(f, 3), 0.7)
                      or (len(ln.plain) <= 30 and i not in used and _inter(ln.bbox, _grow(f, 14)) > 0
                          and not _inside(ln.bbox, f, 0.01) and _short_label(ln.plain))]
            label_chars = sum(len(lines[i].plain) for i in inside)
            if label_chars > 600:  # mostly text with some drawing: keep the text in the flow
                inside = []
            else:
                for i in inside:
                    region = _union(region, lines[i].bbox)
            used.update(inside)
            rel = self._render_clip(page, _grow(region, 2), f"p{pno:04d}-fig{k:02d}")
            if rel is None:            # nothing visible: leave its words in the text
                used.difference_update(inside)
                continue
            labels = [lines[i].plain for i in sorted(inside, key=lambda i: (lines[i].y0, lines[i].x0))]
            fig_elems.append(Element("figure", pno, region, image=rel, labels=labels))
        for k, (bb, info) in enumerate(pics, 1):
            inside = [i for i, ln in enumerate(lines) if i not in used and _inside(ln.bbox, bb, 0.7)]
            if self.ocr_now:
                used.update(inside)  # OCR of words printed inside a picture: noise, and already in the picture
                inside = []
            labels = [lines[i].plain for i in sorted(inside, key=lambda i: (lines[i].y0, lines[i].x0))]
            rel = None
            if inside and sum(len(l) for l in labels) <= 600:
                rel = self._render_clip(page, _grow(bb, 1), f"p{pno:04d}-img{k:02d}")
            if rel is not None:
                used.update(inside)
                fig_elems.append(Element("figure", pno, bb, image=rel, labels=labels))
            else:
                rel = self._save_raster(page, info, f"p{pno:04d}-img{k:02d}")
                fig_elems.append(Element("image", pno, bb, image=rel))
        elems += fig_elems

        # tables
        rest = [ln for i, ln in enumerate(lines) if i not in used]
        tab_used = set()
        for t in tables:
            md, plain, u = self._table_md(t, rest)
            if md:
                tab_used |= u
                elems.append(Element("table", pno, tuple(t.bbox), md, plain))
        rest = [ln for i, ln in enumerate(rest) if i not in tab_used]

        # notes and comments people added to the PDF
        try:
            for a in page.annots() or []:
                content = _norm(a.info.get("content", "") or "")
                if content:
                    r = a.rect
                    elems.append(Element("note", pno, (r.x0, r.y0, r.x1, r.y1), f"> **Note ({a.type[1]}):** {_esc(content)}", content))
        except Exception:
            pass

        self._mark_bullets(rest, bullet_boxes)
        elems += self._blocks(rest, pno, text_boxes)

        if (self.page_images or ink) and not scanned:
            rel = self._render_clip(page, tuple(pr), f"p{pno:04d}-page")
            what = "handwriting / marking drawn on it" if ink else "page picture"
            if rel:
                elems.insert(0, Element("page", pno, (0, 0, 0, 0), md=what, image=rel))
        head = [e for e in elems if e.kind in ("ocr_page", "page")]
        body = [e for e in elems if e.kind not in ("ocr_page", "page")]
        return head + self._order(body, pr.width)

    @staticmethod
    def _merge_boxes(boxes, tol=2):
        boxes = list(boxes)
        changed = True
        while changed:
            changed = False
            for i in range(len(boxes)):
                for j in range(i + 1, len(boxes)):
                    if _inter(_grow(boxes[i], tol), boxes[j]) > 0:
                        boxes[i] = _union(boxes[i], boxes[j])
                        del boxes[j]
                        changed = True
                        break
                if changed:
                    break
        return boxes

    # ---- output
    def _element_md(self, e: Element) -> str:
        if e.kind == "heading":
            return "#" * e.level + " " + e.md
        if e.kind == "item":
            return "  " * e.level + "- " + e.md
        if e.kind in ("para", "table", "note"):
            return e.md
        if e.kind == "image":
            return f"![Picture, page {e.page}]({e.image})"
        if e.kind == "figure":
            s = f"![Diagram, page {e.page}]({e.image})"
            if e.labels:
                s += "\n\n*Text in the diagram:* " + " · ".join(_esc(l) for l in e.labels)
            return s
        if e.kind == "ocr_page":
            return f"![Page {e.page} (scanned)]({e.image})"
        if e.kind == "page":
            return f"![Page {e.page}, {e.md}]({e.image})"
        return e.md

    # ---- statistics shared with worker processes
    _STAT_FIELDS = ("body", "repeat_lines", "repeat_imgs", "repeat_draws", "allow_bold", "heading_level", "body_sizes")

    def stats(self) -> dict:
        return {k: getattr(self, k) for k in self._STAT_FIELDS}

    def use_stats(self, st: dict):
        for k, v in st.items():
            setattr(self, k, v)

    # ---- pages -> Markdown blocks (no header); used directly and by worker processes
    def render_pages(self, pages) -> tuple[list[str], list[dict], dict]:
        rep = self.report
        md, pages_json = [], []
        for k, pno in enumerate(pages, 1):
            elems = self._page(pno)
            md += ["", f'<a id="page-{pno}"></a>', f"<!-- page {pno} -->", ""]
            prev = None
            for e in elems:
                block = self._element_md(e)
                if e.quote:
                    block = "\n".join("> " + l if l else ">" for l in block.split("\n"))
                if prev is not None and e.kind == "item" and prev.kind == "item" and e.quote == prev.quote:
                    md.append(block)
                elif prev is not None and e.quote and e.quote == prev.quote:
                    md += [">", block]
                else:
                    md += ["", block]
                prev = e
                rep.characters += len(e.text) + sum(len(l) for l in e.labels)
                rep.headings += e.kind == "heading"
                rep.paragraphs += e.kind == "para"
                rep.list_items += e.kind == "item"
                rep.tables += e.kind == "table"
                rep.images += e.kind == "image"
                rep.figures += e.kind == "figure"
                rep.notes += e.kind == "note"
            pages_json.append({"page": pno, "elements": [
                {k2: v for k2, v in asdict(e).items() if v not in (None, "", [], 0) or k2 in ("kind", "page")}
                for e in elems]})
            self.progress(k, len(pages))
            if k % 25 == 0:
                self.log(f"  {self.stem}: page {k}/{len(pages)}")
        return md, pages_json, asdict(rep)

    def _header_md(self) -> list[str]:
        title = _norm(self.doc.metadata.get("title") or "")
        # metadata titles are often leftovers: "Microsoft Word - task3.docx", "untitled", a file name
        if not title or re.search(r"(?i)^(microsoft \w+ - |untitled)|\.(docx?|pptx?|xlsx?|indd|pdf|tex)$", title):
            title = self.src.stem
        md = [f"# {_esc(title)}", "",
              f"*Extracted from `{_esc(self.src.name)}`, {len(self.doc)} pages.*", ""]
        wanted = set(self.pages)
        toc = [t for t in self.doc.get_toc(simple=True) if t[2] in wanted]
        if toc:
            md += ["## Contents", ""]
            for lvl, title, pg in toc:
                md.append("  " * (lvl - 1) + f"- [{_esc(_norm(title))}](#page-{pg}) (p. {pg})")
            md.append("")
        return md

    def run(self, jobs: int = 1) -> Report:
        t0 = time.time()
        self.out.mkdir(parents=True, exist_ok=True)
        if self.img_dir.exists():
            shutil.rmtree(self.img_dir)
        self._stats()
        rep = self.report
        md = self._header_md()
        if jobs > 1 and len(self.pages) >= 2 * jobs:
            body, pages_json = self._run_parallel(jobs)
        else:
            body, pages_json, _ = self.render_pages(self.pages)
        md += body
        rep.pages = len(self.pages)
        text = "\n".join(md)
        text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
        md_path = self.out / f"{self.stem}.md"
        md_path.write_text(text, encoding="utf-8")
        rep.markdown = str(md_path)
        rep.seconds = round(time.time() - t0, 1)
        if rep.scanned_without_ocr:
            rep.warnings.append(f"{len(rep.scanned_without_ocr)} scanned pages have no text: install Tesseract for OCR")
        if rep.unreadable_glyphs:
            rep.warnings.append(f"{rep.unreadable_glyphs} characters could not be read (font without a text map)")
        json_path = self.out / f"{self.stem}.json"
        json_path.write_text(json.dumps({"source": str(self.src), "report": asdict(rep), "pages": pages_json},
                                        ensure_ascii=False, indent=1), encoding="utf-8")
        rep.json = str(json_path)
        self.doc.close()
        return rep

    def _run_parallel(self, jobs: int):
        """Split the pages over worker processes (each runs OCR with one thread: several single-threaded
        Tesseracts are far faster than several multi-threaded ones fighting over the same cores)."""
        import concurrent.futures as cf
        import multiprocessing as mp
        n = len(self.pages)
        size = max(1, -(-n // (jobs * 4)))  # ~4 chunks per worker keeps them all busy to the end
        chunks = [self.pages[i:i + size] for i in range(0, n, size)]
        st = self.stats()
        results = {}
        done = 0
        ctx = mp.get_context("spawn")
        with cf.ProcessPoolExecutor(jobs, mp_context=ctx, initializer=_worker_init) as ex:
            futs = {ex.submit(_worker, str(self.src), str(self.out.parent), self.options, c, st): i
                    for i, c in enumerate(chunks)}
            for f in cf.as_completed(futs):
                results[futs[f]] = f.result()
                done += len(chunks[futs[f]])
                self.progress(done, n)
                self.log(f"  {self.stem}: {done}/{n} pages")
        body, pages_json = [], []
        rep = self.report
        for i in range(len(chunks)):
            md, pj, r = results[i]
            body += md
            pages_json += pj
            for k in ("characters", "headings", "paragraphs", "list_items", "tables", "images", "figures",
                      "notes", "unreadable_glyphs"):
                setattr(rep, k, getattr(rep, k) + r[k])
            for k in ("ocr_pages", "scanned_without_ocr", "outlined_pages", "warnings"):
                getattr(rep, k).extend(r[k])
        return body, pages_json


def _worker_init():
    import os
    os.environ["OMP_THREAD_LIMIT"] = "1"


def _worker(src, out_root, options, pages, stats):
    ex = _Extractor(Path(src), Path(out_root), **options)
    ex.use_stats(stats)
    try:
        return ex.render_pages(pages)
    finally:
        ex.doc.close()


def extract_pdf(src, out_dir, jobs: int = 0, **options) -> Report:
    """Extract one PDF into out_dir/<name>/<name>.md (+ <name>.json, images/). Returns a Report.

    jobs: worker processes; 0 = automatic (one per core, max 8, for PDFs of 60+ pages). Pages are split between
          them; worth it for long or scanned PDFs, where OCR is slow.
    options: dpi=200 (diagram renders), ocr='auto'|'always'|'never', keep_repeats=False (keep headers/footers),
    page_images=False (also save a picture of every page), pages=[1, 2, ...] (1-based), tables=True,
    min_image=24 (smallest picture kept, in points), log=print-like callable for progress messages,
    progress=callable(done_pages, total_pages).
    """
    ex = _Extractor(Path(src), Path(out_dir), **options)
    if jobs <= 0:  # automatic: one worker per core (at most 8) for long PDFs, otherwise one process
        import os
        jobs = min(8, os.cpu_count() or 1) if len(ex.pages) >= 60 else 1
    return ex.run(jobs=jobs)
