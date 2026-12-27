"""Split structured questions into standalone top-level part bundles.

A cut question keeps the shared question stem/header plus one or more consecutive top-level
parts ``(a)``, ``(b)`` ... (their ``(i)``/``(ii)`` children stay with the parent part).  Both the
question paper and the mark scheme are cropped to exact rectangles using the PDF text positions.

Safety rules:
  * only prefix bundles are offered automatically: parts (a)..(j) from the start of the original
    question, with its shared stem/header. No earlier part is ever skipped, so a cut question cannot
    depend on missing older context;
  * marks of the top-level parts must add up to the printed question total;
  * the part labels found in the question-paper PDF and in the mark-scheme PDF must match the
    labels parsed from the question text;
  * a bundle is rejected if any included part references a letter not included in the bundle, or a
    numbered figure/table that is not in the header/bundle.
Anything that fails a check is simply not offered as a cut question (the original whole question is
never altered).
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass

import pymupdf

from .config import SUBJECT
from .difficulty import parse_mark_structure
from .extract import local_path

_PART_LABEL_RE = re.compile(r"(?:^|\n)[ \t]*\*?\(([a-h])\)")
_CIE_MARK_RE = re.compile(r"\[\s*(\d{1,2})\s*(?:marks?)?\s*\]", re.I)
_EDX_MARK_RE = re.compile(r"(?:^|\s)\((\d{1,2})\)\s*(?:$|\n|\r|\.\.\.|Total\b)", re.M)
_DOTS_RE = re.compile(r"\.{3,}|_{3,}|…+")
_TOTAL_RE = re.compile(r"\[\s*Total\s*:?\s*\d{1,3}\s*\]|Total\s+for\s+Question\s+\d+\s*(?:is|=)\s*\d{1,3}\s*marks?", re.I)
_ECX_MARKS_SUBJECTS = ("maths", "chem_edexcel", "chem_edexcel_linear",
                       "chem_edexcel_igcse", "chem_edexcel_igcse_modular")

_QP_LABEL_RE = re.compile(r"^(?:\*\s*)?(?:\d{1,2}\s+)?\*?\s*\(\s*([a-h])\s*\)")
_MS_LABEL_RE = re.compile(
    r"^(?:\*\s*)?(?:(\d{1,2})\s*)?\(\s*([a-h])\s*\)\s*(?:\(\s*[ivx]{1,4}\s*\)\s*)*$"
)

# A part starting after (a) must not lean on an earlier part/answer.
_START_DEP_RE = re.compile(
    r"\b(?:hence|using\s+your\s+answer|using\s+the\s+answer|from\s+your\s+answer|"
    r"your\s+answer\s+(?:to|from|in|of)|previous(?:ly)?|earlier|"
    r"answer\s+(?:to|from|in|of)\s*(?:part\s*)?\(?[a-h]\)?|"
    r"(?:from|in|to)\s+part\s*\(?[a-h]\)?|part\s*\([a-h]\)|"
    r"as\s+calculated|calculated\s+(?:above|in)|obtained\s+(?:above|in)|"
    r"result(?:s)?\s+(?:from|in)\s+(?:part|\([a-h]\))|"
    r"same\s+(?:as\s+)?(?:in\s+)?(?:part\s*)?\([a-h]\)|"
    r"the\s+(?:value|answer|result|equation|structure|formula|compound|ion|solution|mixture|"
    r"substance|gas|solid|liquid|apparatus|experiment|student|graph|table|diagram|figure)\s+"
    r"(?:in|from)\s+(?:part\s*)?\([a-h]\))", re.I)
_LETTER_REF_RE = re.compile(
    r"(?:\b(?:part|parts|from|in|to|of|using|answer|answers)\s*(?:to\s+|from\s+|in\s+|of\s+)?"
    r"\(?\s*([a-h])\s*\)?(?![\w]))", re.I)
_FIG_TABLE_RE = re.compile(r"\b(fig(?:ure)?\.?\s*\d+(?:\.\d+)?|table\s*\d+(?:\.\d+)?)", re.I)


@dataclass
class PartInfo:
    label: str
    text: str
    marks: int
    start: tuple[int, float]        # (segment index, line y0) in QP
    ms_start: tuple[int, float]     # (segment index, line y0) in MS


def _clean_line(txt: str) -> str:
    t = re.sub(r"[\x00-\x1f]+", " ", txt or "")
    return re.sub(r"\s+", " ", t).strip()


def _clean_part_text(txt: str) -> str:
    t = _DOTS_RE.sub(" ", txt or "")
    t = re.sub(r"\[\s*\d{1,2}\s*(?:marks?)?\s*\]", " ", t, flags=re.I)
    t = re.sub(r"(?:^|\s)\(\d{1,2}\)(?=\s*(?:\n|\r|$|\.\.\.|Total\b))", " ", t, flags=re.M)
    t = _TOTAL_RE.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def split_top_level_parts(text: str) -> tuple[str, list[tuple[str, str]]]:
    """Return (header_text, [(label, part_text), ...]) for top-level parts a,b,c..."""
    raw = text or ""
    matches = []
    seen = []
    for m in _PART_LABEL_RE.finditer(raw):
        lt = m.group(1)
        if lt not in seen and (not seen or lt > seen[-1]):
            seen.append(lt)
            matches.append(m)
    if len(matches) < 2 or seen[0] != "a":
        return raw.strip(), []
    header = raw[:matches[0].start()].strip()
    parts = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(raw)
        parts.append((m.group(1), raw[m.start():end].strip()))
    # labels must be consecutive a,b,c,... starting at a
    if any(lbl != chr(ord("a") + i) for i, (lbl, _) in enumerate(parts)):
        return raw.strip(), []
    return header, parts


def _marks_in_text(txt: str) -> int:
    pats = (_EDX_MARK_RE, _CIE_MARK_RE) if SUBJECT in _ECX_MARKS_SUBJECTS else (_CIE_MARK_RE, _EDX_MARK_RE)
    for pat in pats:
        vals = [int(x) for x in pat.findall(txt or "") if 1 <= int(x) <= 25]
        if vals:
            return sum(vals)
    return 0


def _extract_text_parts(q: dict) -> tuple[str, list[dict]] | None:
    """Parse header/parts + marks from the stored question text, with strict mark-sum check."""
    text = q.get("text") or ""
    header, raw_parts = split_top_level_parts(text)
    if not raw_parts:
        return None
    total_info = parse_mark_structure(q)
    total = int(total_info.get("total") or 0)
    parts = []
    for lbl, ptxt in raw_parts:
        marks = _marks_in_text(ptxt)
        if marks <= 0:
            return None
        parts.append({"label": lbl, "text": ptxt, "marks": marks})
    if total <= 0 or sum(p["marks"] for p in parts) != total:
        return None
    return header, parts


# ---------------------------------------------------------------- PDF geometry (cached, read-only)
# PyMuPDF is not thread-safe and the Studio answers previews in parallel: one cut at a time.
_LOCK = threading.RLock()
_DOC_CACHE: dict[str, pymupdf.Document] = {}
_LINES_CACHE: dict[tuple[str, int], list[tuple[float, float, float, float, str]]] = {}
_ANALYSIS_CACHE: dict[str, dict | None] = {}


def _open_doc(src: str) -> pymupdf.Document:
    path = local_path(src)
    doc = _DOC_CACHE.get(path)
    if doc is None:
        if len(_DOC_CACHE) > 16:
            for d in _DOC_CACHE.values():
                try:
                    d.close()
                except Exception:
                    pass
            _DOC_CACHE.clear()
            _LINES_CACHE.clear()
        doc = pymupdf.open(path)
        _DOC_CACHE[path] = doc
    return doc


def _page_lines(src: str, pno: int) -> list[tuple[float, float, float, float, str]]:
    path = local_path(src)
    key = (path, int(pno))
    hit = _LINES_CACHE.get(key)
    if hit is not None:
        return hit
    doc = _open_doc(src)
    if pno < 0 or pno >= doc.page_count:
        _LINES_CACHE[key] = []
        return []
    page = doc[pno]
    out = []
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            spans = [s for s in ln.get("spans", []) if s.get("text", "").strip()]
            if not spans:
                continue
            txt = _clean_line(" ".join(s["text"].strip() for s in spans))
            if not txt:
                continue
            x0, y0, x1, y1 = ln["bbox"]
            out.append((float(x0), float(y0), float(x1), float(y1), txt))
    _LINES_CACHE[key] = out
    return out


def _find_labels(segs: list, src: str, qnum: int, expected: list[str], is_ms: bool):
    """Locate the label line for each expected top-level part, in order. Returns list[(seg_idx, y0)]."""
    found = []
    search_from = (0, -1e9)
    for want in expected:
        hit = None
        for si, seg in enumerate(segs):
            if si < search_from[0]:
                continue
            pno, sx0, sy0, sx1, sy1 = seg
            for (lx0, ly0, lx1, ly1, txt) in _page_lines(src, int(pno)):
                if si == search_from[0] and ly0 <= search_from[1] + 1.0:
                    continue
                if ly0 < sy0 - 1.5 or ly1 > sy1 + 1.5:
                    continue
                if lx1 < sx0 or lx0 > sx1:
                    continue
                if is_ms:
                    if lx0 > sx0 + 135:
                        continue
                    m = _MS_LABEL_RE.match(txt)
                    if not m:
                        continue
                    num_s, letter = m.group(1), m.group(2)
                    if num_s and int(num_s) != int(qnum):
                        continue
                    if letter != want:
                        continue
                    if len(txt) > 28:
                        continue
                else:
                    if lx0 > sx0 + 70:
                        continue
                    m = _QP_LABEL_RE.match(txt)
                    if not m or m.group(1) != want:
                        continue
                hit = (si, ly0)
                break
            if hit:
                break
        if not hit:
            return None
        found.append(hit)
        search_from = hit
    return found


def _crop_between(segs: list, start: tuple[int, float], end: tuple[int, float] | None,
                  pad_start: float = 2.0, pad_end: float = 2.0) -> list[list[float]]:
    out = []
    s_si, s_y = start
    if end is None:
        e_si, e_y = len(segs) - 1, None
    else:
        e_si, e_y = end
    if s_si > e_si:
        return []
    for si in range(s_si, e_si + 1):
        pno, sx0, sy0, sx1, sy1 = segs[si]
        y0 = sy0
        y1 = sy1
        if si == s_si:
            y0 = max(sy0, s_y - pad_start)
        if end is not None and si == e_si:
            y1 = min(sy1, e_y - pad_end)
        if y1 - y0 >= 1.5:
            out.append([int(pno), round(float(sx0), 1), round(float(y0), 1),
                        round(float(sx1), 1), round(float(y1), 1)])
    return out


def _crop_prefix(segs: list, upto: tuple[int, float]) -> list[list[float]]:
    u_si, u_y = upto
    out = []
    for si in range(0, u_si):
        pno, sx0, sy0, sx1, sy1 = segs[si]
        if sy1 - sy0 >= 1.5:
            out.append([int(pno), round(float(sx0), 1), round(float(sy0), 1),
                        round(float(sx1), 1), round(float(sy1), 1)])
    pno, sx0, sy0, sx1, sy1 = segs[u_si]
    y1 = min(sy1, u_y - 2.0)
    if y1 - sy0 >= 2.0:
        out.append([int(pno), round(float(sx0), 1), round(float(sy0), 1),
                    round(float(sx1), 1), round(float(y1), 1)])
    return out


def _clip_text(src: str, segs: list) -> str:
    doc = _open_doc(src)
    chunks = []
    for pno, x0, y0, x1, y1 in segs:
        try:
            page = doc[int(pno)]
            chunks.append(page.get_text("text", clip=pymupdf.Rect(x0, y0, x1, y1)))
        except Exception:
            continue
    return _clean_line(" ".join(chunks))


def _has_content(src: str, segs: list) -> bool:
    if not segs:
        return False
    doc = _open_doc(src)
    for pno, x0, y0, x1, y1 in segs:
        try:
            page = doc[int(pno)]
            rect = pymupdf.Rect(x0, y0, x1, y1)
            if _clean_line(page.get_text("text", clip=rect)):
                return True
            if page.get_images() or page.get_drawings():
                for r in page.get_drawings():
                    if pymupdf.Rect(r["rect"]).intersects(rect) and r["rect"].get_area() > 12:
                        return True
        except Exception:
            continue
    return False


def _analyze_question(q: dict) -> dict | None:
    """Parse text parts + locate geometry in QP/MS. Returns None if anything is inconsistent."""
    uid = q.get("uid") or ""
    key = f"{uid}|{q.get('src')}|{q.get('ms_src')}|{q.get('qnum')}|{len(q.get('text') or '')}"
    if key in _ANALYSIS_CACHE:
        return _ANALYSIS_CACHE[key]
    _ANALYSIS_CACHE[key] = None
    q_segs = q.get("segs")
    ms_segs = q.get("ms_segs")
    if isinstance(q_segs, str):
        q_segs = json.loads(q_segs)
    if isinstance(ms_segs, str):
        ms_segs = json.loads(ms_segs)
    if not q_segs or not ms_segs or not q.get("src") or not q.get("ms_src"):
        return None
    parsed = _extract_text_parts(q)
    if not parsed:
        return None
    header, text_parts = parsed
    labels = [p["label"] for p in text_parts]
    if len(labels) < 2:
        return None
    qnum = int(q.get("qnum") or 0)
    q_found = _find_labels(q_segs, q["src"], qnum, labels, is_ms=False)
    if not q_found:
        return None
    ms_found = _find_labels(ms_segs, q["ms_src"], qnum, labels, is_ms=True)
    if not ms_found:
        return None
    parts = []
    for i, tp in enumerate(text_parts):
        parts.append(PartInfo(label=tp["label"], text=tp["text"], marks=tp["marks"],
                              start=q_found[i], ms_start=ms_found[i]))
    header_segs = _crop_prefix(q_segs, q_found[0])
    if header_segs and not _has_content(q["src"], header_segs):
        header_segs = []
    info = {"header": header, "header_segs": header_segs, "parts": parts,
            "q_segs": q_segs, "ms_segs": ms_segs,
            "q_bounds": q_found, "ms_bounds": ms_found,
            "total": sum(p.marks for p in parts)}
    _ANALYSIS_CACHE[key] = info
    return info


def _dependency_ok(header: str, parts: list[PartInfo], start_i: int, end_i: int) -> bool:
    """Can parts[start_i..end_i] stand alone (with the shared header)?"""
    included = {p.label for p in parts[start_i:end_i + 1]}
    span_text = " ".join(p.text for p in parts[start_i:end_i + 1])
    combined = f"{header} {span_text}".lower()
    first_clean = _clean_part_text(parts[start_i].text)
    if start_i > 0:
        # First included part must not open with a back-reference to skipped earlier work.
        if _START_DEP_RE.search(first_clean[:260]):
            return False
    for p in parts[start_i:end_i + 1]:
        clean = _clean_part_text(p.text)
        # Any explicit letter reference must stay inside this bundle.
        for m in _LETTER_REF_RE.finditer(clean):
            if m.group(1).lower() not in included:
                return False
        # Numbered figure/table references must exist in the header or inside this bundle.
        for m in _FIG_TABLE_RE.finditer(clean):
            token = re.sub(r"\s+", " ", m.group(1).lower())
            token2 = re.sub(r"^figure", "fig", token)
            if token not in combined and token2 not in combined:
                return False
    return True


def part_bundles(q: dict, min_marks: int = 0, max_marks: int = 0) -> list[dict]:
    """Return standalone cut questions for q, with consecutive top-level parts whose marks fit
    [min_marks, max_marks]. Empty list when the question cannot be cut safely."""
    with _LOCK:
        return _part_bundles(q, min_marks, max_marks)


def _part_bundles(q: dict, min_marks: int, max_marks: int) -> list[dict]:
    info = _analyze_question(q)
    if not info:
        return []
    parts: list[PartInfo] = info["parts"]
    n = len(parts)
    if n < 2:
        return []
    out = []
    header = info["header"]
    header_segs = info["header_segs"]
    q_segs, ms_segs = info["q_segs"], info["ms_segs"]
    q_src, ms_src = q.get("src"), q.get("ms_src")

    # Only prefix bundles are automatic: parts (a)..(j) of the original question. Starting at (a)
    # means no earlier part is ever skipped, so the crop cannot depend on a missing older part.
    for i in range(1):
        total = 0
        for j in range(i, n):
            total += parts[j].marks
            if total < min_marks:
                continue
            if max_marks and total > max_marks:
                break
            if i == 0 and j == n - 1:
                continue                      # whole question handled as itself
            if not _dependency_ok(header, parts, i, j):
                continue
            start_q = parts[i].start
            end_q = info["q_bounds"][j + 1] if j + 1 < n else None
            body_segs = _crop_between(q_segs, start_q, end_q)
            segs = list(header_segs) + body_segs
            if not segs:
                continue
            start_ms = parts[i].ms_start
            end_ms = info["ms_bounds"][j + 1] if j + 1 < n else None
            ms_cut = _crop_between(ms_segs, start_ms, end_ms)
            if not ms_cut:
                continue
            # Confidence checks: the cropped QP really contains every included part label, and
            # the mark-scheme crop is non-empty.
            q_text = _clip_text(q_src, segs)
            if not q_text:
                continue
            if any(not re.search(r"\(\s*" + re.escape(parts[k].label) + r"\s*\)", q_text)
                   for k in range(i, j + 1)):
                # Header/part label may be extracted with odd spacing; accept "(a)" tokens
                flat = q_text.replace(" ", "")
                if any(f"({parts[k].label})" not in flat for k in range(i, j + 1)):
                    continue
            ms_text = _clip_text(ms_src, ms_cut)
            if not ms_text:
                continue
            letters = "".join(parts[k].label for k in range(i, j + 1))
            span_text = " ".join(parts[k].text for k in range(i, j + 1))
            cq = dict(q)
            cq["uid"] = f"{q['uid']}__cut_{letters}"
            cq["parent_uid"] = q["uid"]
            cq["part_label"] = letters if len(letters) == 1 else f"{letters[0]}-{letters[-1]}"
            cq["part_text"] = span_text
            cq["text"] = (header + "\n" + span_text).strip() if header else span_text.strip()
            cq["segs"] = segs
            cq["ms_segs"] = ms_cut
            cq["_cut_total"] = int(total)
            cq["_cut_parts"] = [int(parts[k].marks) for k in range(i, j + 1)]
            out.append(cq)
    return out


def clear_cache():
    _ANALYSIS_CACHE.clear()
    _LINES_CACHE.clear()
    for d in _DOC_CACHE.values():
        try:
            d.close()
        except Exception:
            pass
    _DOC_CACHE.clear()
