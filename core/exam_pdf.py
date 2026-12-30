"""Make a test (question paper + mark scheme) from the questions core/exam_rules.py picked.

The test looks like an exam paper: a front page (candidate name, class, date, time allowed, total marks,
instructions), then each paper as its own section with questions numbered 1, 2, 3 ... and their marks, an answer
sheet for multiple choice, the board's own Periodic Table as the last page (chemistry), and a matching mark scheme that starts with a one-page summary for the teacher
(question, unit, topic, past paper it came from, marks).
Saved in output/tests/ with a .test.json beside it (the settings and the questions), listed on the test page.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pymupdf

from . import booklet as B
from . import exam_rules as R
from .booklet import Flow, place_segments, question_label, decorate, source_line, skip_note, note, _text, _fit
from .booklet import BRAND, DARK, GREY, LIGHT, A4, A4L, PERIODIC, periodic_table_page
from .extract import local_path
from .config import OUTPUT, PROFILE, INFO, SESSION_CODES, SUBJECT

TESTS = OUTPUT / "tests"


# ---------------------------------------------------------------- small drawing helpers
def _wrap(text, size, width, font="helv"):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = f"{cur} {w}".strip()
        if pymupdf.get_text_length(t, fontname=font, fontsize=size) > width and cur:
            lines.append(cur)
            cur = w
        else:
            cur = t
    if cur:
        lines.append(cur)
    return lines


def _para(page, x, y, text, size, width, font="helv", color=DARK, leading=1.35):
    for ln in _wrap(text, size, width, font):
        _text(page, x, y, ln, size, font, color)
        y += size * leading
    return y


def _shrink_to_fit(text: str, size: int, width: float, minimum: int = 9, font: str = "hebo") -> int:
    """Largest font size (<= size, >= minimum) at which `text` fits `width`; minimum when it never fits."""
    fs = size
    while fs > minimum and pymupdf.get_text_length(text, fontname=font, fontsize=fs) > width:
        fs -= 1
    return fs


def duration(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    parts = ([f"{h} hour{'s' if h != 1 else ''}"] if h else []) + ([f"{m} minutes"] if m else [])
    return " ".join(parts) or "0 minutes"


def marks_word(n) -> str:
    return f"{n} mark{'s' if n != 1 else ''}"


# ---------------------------------------------------------------- front page
def front_page(doc, s, ps, picked, total_marks):
    p = doc.new_page(pno=0, width=A4.width, height=A4.height)
    W, H = A4.width, A4.height
    x, w = 50, W - 100
    p.draw_rect(pymupdf.Rect(0, 0, W, 10), color=None, fill=BRAND)
    _text(p, x, 52, f"{INFO['board']} {INFO['level']}  •  {INFO['code']} {INFO['name']}".upper(), 10, "hebo", BRAND)
    aw = pymupdf.get_text_length(s["author"], "hebo", 12)
    if s["author"]:
        _text(p, W - 50 - aw, 52, s["author"], 12, "hebo", BRAND)
    fs = 28
    while pymupdf.get_text_length(s["title"], "hebo", fs) > w and fs > 16:
        fs -= 1
    _text(p, x, 100, s["title"], fs, "hebo", DARK)
    y = 126
    for k in ps:
        n, m = len(picked[k.key]), sum(q["marks"] for q in picked[k.key])
        _text(p, x, y, k.label, _shrink_to_fit(k.label, 12, w - 130, minimum=8), "hebo", BRAND)
        right = f"{n} question{'s' if n != 1 else ''}  •  {marks_word(m)}"
        _text(p, W - 50 - pymupdf.get_text_length(right, "helv", 11), y, right, 11, "helv", GREY)
        y += 18
    p.draw_line((x, y), (W - 50, y), color=BRAND, width=1.5)
    y += 26

    # time and marks
    box = pymupdf.Rect(x, y, W - 50, y + 46)
    p.draw_rect(box, color=None, fill=LIGHT, radius=0.15)
    _text(p, x + 14, y + 19, "Time allowed", 9, "hebo", GREY)
    _text(p, x + 14, y + 36, duration(s["minutes"]), 14, "hebo", DARK)
    _text(p, x + w / 2, y + 19, "Total", 9, "hebo", GREY)
    _text(p, x + w / 2, y + 36, marks_word(total_marks), 14, "hebo", DARK)
    y += 72

    # candidate details
    for label in ("Name", "Class", "Date"):
        _text(p, x, y, label, 11, "hebo", DARK)
        p.draw_line((x + 60, y + 3), (W - 50, y + 3), color=GREY, width=0.6)
        y += 32
    y += 6

    # instructions
    _text(p, x, y, "INSTRUCTIONS", 10, "hebo", BRAND)
    y += 18
    lines = ["Answer all questions.", "Use a black or dark blue pen. You may use an HB pencil for any diagrams "
             "or graphs.", "Write your name, class and date in the spaces at the top of this page."]
    if any(k.mcq for k in ps):
        lines.append("Multiple choice: for each question there are four possible answers A, B, C and D. Choose the "
                     "one you consider correct and record your choice on the answer sheet at the end of that "
                     "section." if s.get("answer_sheet", True) else
                     "Multiple choice: for each question there are four possible answers A, B, C and D. Choose the "
                     "one you consider correct.")
    if any(not k.mcq for k in ps):
        lines.append("Write your answer to each question in the space provided. Show your working where it is "
                     "needed.")
    if s.get("instructions"):
        lines += [ln.strip() for ln in s["instructions"].splitlines() if ln.strip()]
    for ln in lines:
        p.draw_circle(pymupdf.Point(x + 4, y - 3.5), 1.8, color=None, fill=BRAND)
        y = _para(p, x + 14, y, ln, 10.5, w - 14) + 5
    y += 10
    _text(p, x, y, "INFORMATION", 10, "hebo", BRAND)
    y += 18
    for ln in [f"The total mark for this test is {total_marks}.",
               "The number of marks for each question or part question is shown in brackets [ ]."] + (
               ["The Periodic Table is printed on the last page."] if SUBJECT in PERIODIC else []):
        p.draw_circle(pymupdf.Point(x + 4, y - 3.5), 1.8, color=None, fill=BRAND)
        y = _para(p, x + 14, y, ln, 10.5, w - 14) + 5

    # units covered, at the bottom
    units = list(dict.fromkeys(q["unit"] for k in ps for q in picked[k.key] if q.get("unit")))
    if units:
        yy = H - 92
        _text(p, x, yy, "Covers", 9, "hebo", GREY)
        _para(p, x + 50, yy, join_units(units), 9, w - 50, color=GREY)
    p.draw_rect(pymupdf.Rect(0, H - 14, W, H), color=None, fill=BRAND)
    return p


def join_units(units) -> str:
    no = {u["name"]: u["no"] for u in R.units()}

    def one(u):
        # Unit names may already start with "Unit 4:" (Edexcel IAL) - don't double the prefix.
        return u if u.lower().startswith("unit ") else f"Unit {no.get(u, '?')} {u}"

    return "  •  ".join(one(u) for u in units)


# ---------------------------------------------------------------- the question paper
def section_heading(flow, k, n, m):
    flow.new_page()
    pg, x, y = flow.page, flow.ml, flow.y
    _text(pg, x, y + 10, f"{n} QUESTION{'S' if n != 1 else ''}  •  {marks_word(m).upper()}", 9, "hebo", BRAND)
    _text(pg, x, y + 32, _fit(k.label, _shrink_to_fit(k.label, 20, flow.width, minimum=11), flow.width),
          _shrink_to_fit(k.label, 20, flow.width, minimum=11), "hebo", BRAND)
    pg.draw_line((x, y + 40), (x + flow.width, y + 40), color=BRAND, width=1.5)
    flow.y += 52


def _alone(docs, src, segs, qnum=None):
    """A copy of a question's clipped regions with nothing else in it: (key in docs, segs in the copy).

    A clipped page still carries the text of the whole page, so the neighbouring questions could be copied, searched
    and read aloud from the finished test. qnum: also remove the question's old number, printed at its left edge."""
    if src not in docs:
        docs[src] = pymupdf.open(local_path(src))
    out, new = pymupdf.open(), []
    for i, (pno, x0, y0, x1, y1) in enumerate(segs):
        out.insert_pdf(docs[src], from_page=pno, to_page=pno, links=False, annots=False, widgets=False)
        page, clip = out[-1], pymupdf.Rect(x0, y0, x1, y1)
        gone, inside = [], []
        for w in page.get_text("words"):
            cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
            (inside if x0 <= cx <= x1 and y0 <= cy <= y1 else gone).append(w)
        if i == 0 and qnum is not None and inside:
            first = min(inside, key=lambda w: w[0])
            olds = [w for w in inside if w[4] == str(qnum) and w[0] <= first[0] + 3]
            gone += olds[:1]
        for w in gone:
            # A redaction removes every letter it touches: a thin strip through the middle of the word spares
            # the lines above and below it.
            mid, dx = (w[1] + w[3]) / 2, min(1.0, (w[2] - w[0]) / 4)
            page.add_redact_annot(pymupdf.Rect(w[0] + dx, mid - 0.5, w[2] - dx, mid + 0.5), fill=False)
        if gone:
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
        new.append([i, *clip])
    key = f"{src}#{len(docs)}"
    docs[key] = pymupdf.open("pdf", out.tobytes(garbage=3))       # a page just redacted cannot be placed directly
    out.close()
    return key, new


def answer_sheet(doc, k, n, s):
    """A page of A B C D boxes for a multiple-choice section."""
    flow = Flow(doc, A4)
    flow.running = f"{k.name} answer sheet"
    flow.new_page()
    pg, x = flow.page, flow.ml
    _ans = f"Answer sheet — {k.label}"
    _text(pg, x, flow.y + 22, _fit(_ans, _shrink_to_fit(_ans, 16, flow.width, minimum=10), flow.width),
          _shrink_to_fit(_ans, 16, flow.width, minimum=10), "hebo", BRAND)
    _text(pg, x, flow.y + 40, "Shade or cross one letter for each question.", 9.5, "helv", GREY)
    _text(pg, x, flow.y + 62, "Name", 10, "hebo", DARK)
    pg.draw_line((x + 40, flow.y + 65), (x + flow.width, flow.y + 65), color=GREY, width=0.6)
    top = flow.y + 92
    cols = max(1, -(-n // 25))                       # 25 rows fit under the heading
    per_col = -(-n // cols)
    colw, step = flow.width / max(cols, 2), min(1.0, flow.width / cols / 160)
    for i in range(n):
        c, r = divmod(i, per_col)
        cx, cy = x + c * colw, top + r * 24
        _text(pg, cx, cy + 10, f"{i + 1}", 10, "hebo", BRAND)
        for j, L in enumerate("ABCD"):
            bx = cx + 28 * step + j * 30 * step
            pg.draw_rect(pymupdf.Rect(bx, cy, bx + 20, cy + 14), color=GREY, width=0.6, radius=0.3)
            _text(pg, bx + 10 - pymupdf.get_text_length(L, "helv", 8) / 2, cy + 10, L, 8, "helv", GREY)


def build_test(s: dict, picked: dict, out_dir: Path = TESTS):
    """s: the test page's settings (title, author, wm, op, minutes, show_source, answer_sheet, papers ...).
    picked: exam_rules.pick() result. Returns (test pdf, mark scheme pdf, stats)."""
    ps = [R.paper(k) for k in s["papers"] if picked.get(k)]
    if not ps:
        raise ValueError("No questions were picked for this test.")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    base = f"{PROFILE['file_prefix']}_Test_{'-'.join(k.key for k in ps)}_{stamp}"
    qp_path, ms_path = out_dir / f"{base}.pdf", out_dir / f"{base}_MarkScheme.pdf"
    total = sum(q["marks"] for k in ps for q in picked[k.key])
    author, wm = (s.get("author") or "").strip(), (s.get("wm") or "").strip()
    docs = {}

    # ---- question paper
    doc = pymupdf.open()
    B._RUNNING.clear()
    for k in ps:
        qs = picked[k.key]
        flow = Flow(doc, A4)
        flow.running = k.label
        section_heading(flow, k, len(qs), sum(q["marks"] for q in qs))
        for n, q in enumerate(qs, 1):
            right = (source_line(q) + "   •   " if s.get("show_source") else "") + f"[{marks_word(q['marks'])}]"

            def lab(q=q, n=n, right=right):
                question_label(flow, n, right, q["qnum"], skip=skip_note(q))
            src, segs = _alone(docs, q["src"], q["segs"], q["qnum"])
            place_segments(flow, docs, src, segs, lab, label_h=36 + 13, keep=k.mcq)
            flow.y += 10
        if k.mcq and s.get("answer_sheet", True):
            answer_sheet(doc, k, len(qs), s)
    periodic_table_page(doc)
    running = dict(B._RUNNING)
    front_page(doc, s, ps, picked, total)
    B._RUNNING_FINAL.clear()
    B._RUNNING_FINAL.update({pno + 1: run for pno, run in running.items()})
    decorate(doc, author, f"{s['title']}  •  {marks_word(total)}", wm, s.get("op", 0.08), skip_first=True)
    doc.set_toc([[1, "Front page", 1]] + [[1, k.label, 2 + _first_page(running, k.label)] for k in ps]
                + ([[1, "Periodic Table", len(doc)]] if SUBJECT in PERIODIC else []))
    doc.save(str(qp_path), garbage=3, deflate=True)
    doc.close()

    # ---- mark scheme: summary for the teacher, then each paper's answers with the same numbers
    doc = pymupdf.open()
    B._RUNNING.clear()
    summary_pages(doc, s, ps, picked, total)
    missing = 0
    for k in ps:
        qs = picked[k.key]
        rect = A4 if k.mcq else A4L
        flow = Flow(doc, rect, margin=(40, 48, 40, 46))
        flow.running = f"Mark scheme — {k.label}"
        section_heading(flow, k, len(qs), sum(q["marks"] for q in qs))
        if k.mcq:
            B._mcq_header(flow)
            for n, q in enumerate(qs, 1):
                if not q.get("ms_answer"):
                    missing += 1
                B._mcq_row(flow, n, q)
            continue
        for n, q in enumerate(qs, 1):
            segs = q["ms_segs"]
            segs = json.loads(segs) if isinstance(segs, str) else segs
            right = f"{source_line(q)}   •   [{marks_word(q['marks'])}]"
            if segs and q.get("ms_src"):
                def mlab(q=q, n=n, right=right):
                    question_label(flow, n, right, q["qnum"], ms=True, skip=skip_note(q))
                src, segs = _alone(docs, q["ms_src"], segs)
                place_segments(flow, docs, src, segs, mlab, label_h=36 + 13)
            else:
                missing += 1
                flow.ensure(60)
                question_label(flow, n, right, q["qnum"], ms=True)
                note(flow, f"Mark scheme not matched automatically - see {q.get('ms_file') or 'the mark scheme'}, "
                           f"question {q['qnum']}.")
            flow.y += 8
    B._RUNNING_FINAL.clear()
    B._RUNNING_FINAL.update(B._RUNNING)
    decorate(doc, author, f"{s['title']}  •  Mark scheme", wm, s.get("op", 0.08), skip_first=False)
    doc.save(str(ms_path), garbage=3, deflate=True)
    doc.close()
    for d in docs.values():
        d.close()

    stats = {"questions": sum(len(picked[k.key]) for k in ps), "marks": total, "ms_missing": missing,
             "per_paper": {k.key: [len(picked[k.key]), sum(q["marks"] for q in picked[k.key])] for k in ps}}
    side = {"qp": qp_path.name, "ms": ms_path.name, "settings": s, **stats,
            "uids": {k.key: [q["uid"] for q in picked[k.key]] for k in ps},
            "parents": {k.key: [q.get("parent_uid") or q["uid"] for q in picked[k.key]] for k in ps}}
    qp_path.with_name(qp_path.stem + ".test.json").write_text(json.dumps(side), encoding="utf-8")
    return qp_path, ms_path, stats


def _first_page(running: dict, label: str) -> int:
    return min((p for p, r in running.items() if r == label), default=0)


def summary_pages(doc, s, ps, picked, total):
    """Mark scheme front: every question with its unit, topic, source paper, difficulty/threshold and marks."""
    from . import difficulty as D
    flow = Flow(doc, A4, margin=(40, 52, 40, 48))
    flow.running = "Summary"
    flow.new_page()
    pg, x, W = flow.page, flow.ml, flow.width
    _text(pg, x, flow.y + 20, f"{s['title']} — Mark scheme", 18, "hebo", BRAND)
    diff_lbl = D.DIFFICULTY_LABELS.get(s.get("difficulty", "any"), "Any")
    strict_lbl = R.STRICTNESS_LABELS.get(s.get("strictness", "strict"), "Strict").split(" (")[0]
    _text(pg, x, flow.y + 38,
          f"{INFO['code']} {INFO['name']}  •  {marks_word(total)}  •  {duration(s['minutes'])}  •  "
          f"Difficulty: {diff_lbl}  •  Precision: {strict_lbl}  •  {dt.date.today():%d %b %Y}",
          8.8, "helv", GREY)
    flow.y += 58
    cols = [("Q", 0), ("Unit / topic", 28), ("From", W - 244), ("Level / paper's A grade", W - 134), ("Marks", W - 36)]

    def header():
        p = flow.page
        p.draw_rect(pymupdf.Rect(x, flow.y, x + W, flow.y + 18), color=None, fill=BRAND)
        for name, dx in cols:
            _text(p, x + 6 + dx, flow.y + 12.5, name, 8.5, "hebo", (1, 1, 1))
        flow.y += 20

    for k in ps:
        flow.ensure(60)
        _text(flow.page, x, flow.y + 14, _fit(k.label, _shrink_to_fit(k.label, 12, W, minimum=9), W),
              _shrink_to_fit(k.label, 12, W, minimum=9), "hebo", BRAND)
        flow.y += 22
        header()
        for n, q in enumerate(picked[k.key], 1):
            if flow.room() < 18:
                flow.new_page()
                header()
            p, y = flow.page, flow.y
            if n % 2 == 0:
                p.draw_rect(pymupdf.Rect(x, y, x + W, y + 16), color=None, fill=LIGHT)
            _text(p, x + 6, y + 11.5, str(n), 9, "hebo", BRAND)
            _text(p, x + 34, y + 11.5, _fit(f"{q.get('unit', '')} — {q['topic']}", 8.2, W - 284), 8.2, "helv", DARK)
            src = f"{SESSION_CODES.get(q['session'], q['session'])} {q['year']} {q.get('component') or ''} Q{q['qnum']}"
            if q.get("part_label"):
                src += f" ({q['part_label']})"
            _text(p, x + 6 + W - 244, y + 11.5, _fit(src, 8.2, 106), 8.2, "helv", GREY)
            band = q.get("difficulty_band") or ""
            th = q.get("threshold_label") or ""
            dt_txt = f"{band}" + (f" · {th}" if th and th != "—" else "")
            _text(p, x + 6 + W - 134, y + 11.5, _fit(dt_txt, 7.8, 94), 7.8, "helv", GREY)
            mk = str(q["marks"]) + ("*" if R.marks_of(q) is None else "")
            _text(p, x + 6 + W - 36, y + 11.5, mk, 9, "hebo", DARK)
            flow.y += 16
        flow.y += 12
    if all(R.marks_of(q) is not None for k in ps for q in picked[k.key]):
        return                                       # no * in the table, so nothing to explain
    flow.ensure(30)
    _text(flow.page, x, flow.y + 10, "* marks not printed on the question; a typical value was counted. "
                                     "Check the mark scheme.", 8, "helv", GREY)
    flow.y += 20


# ---------------------------------------------------------------- tests made so far
def tests() -> list[dict]:
    out = []
    if not TESTS.exists():
        return out
    for side in TESTS.glob("*.test.json"):
        try:
            d = json.loads(side.read_text(encoding="utf-8"))
        except Exception:
            continue
        qp, ms = TESTS / d["qp"], TESTS / d["ms"]
        if not qp.exists():
            continue
        d.update(qp_path=qp, ms_path=ms if ms.exists() else None, side=side, made=qp.stat().st_mtime)
        out.append(d)
    return sorted(out, key=lambda d: d["made"], reverse=True)


def used_uids() -> set:
    """Questions (and original parent questions of cut parts) already in one of your tests."""
    out = set()
    for d in tests():
        for us in d.get("uids", {}).values():
            out.update(us)
        for ps in (d.get("parents") or {}).values():
            out.update(ps)
    return out


def delete_test(d: dict):
    for p in (d["qp_path"], d.get("ms_path"), d["side"]):
        if p and Path(p).exists():
            Path(p).unlink()


def run_test(settings: dict, log=print, progress=None):
    """Background job (core/jobs.py): check the test again, pick the questions, make the PDFs."""
    prog = progress or (lambda f, t="": None)
    lengths = {k: tuple(v) for k, v in settings["lengths"].items()}
    prog(0.05, "checking units, chapter purity, and difficulty")
    plan = R.validate(
        settings["units"], settings["papers"], tuple(settings["years"]), settings["sessions"],
        lengths, settings.get("topics") or None, settings.get("require_ms", True),
        strictness=settings.get("strictness", "strict"),
        min_conf=float(settings.get("min_conf", 0.22)),
        difficulty=settings.get("difficulty", "any"),
        use_thresholds=bool(settings.get("use_thresholds", True)),
        threshold_boost=float(settings.get("threshold_boost", 1.0)),
        min_part_marks=int(settings.get("min_part_marks", 0)),
        min_question_marks=int(settings.get("min_question_marks", 0)),
        max_question_marks=int(settings.get("max_question_marks", 0)),
    )
    if not plan.ok:
        raise ValueError(" ".join(i.title for i in plan.errors()))
    prog(0.2, "picking the questions")
    avoid = used_uids() if settings.get("avoid_used") else ()
    picked = R.pick(
        plan, lengths,
        seed=settings.get("seed", 1),
        order=settings.get("order", "random"),
        avoid=avoid,
        mix=settings.get("mix", False),
        difficulty=settings.get("difficulty", "any"),
        min_part_marks=int(settings.get("min_part_marks", 0)),
        min_question_marks=int(settings.get("min_question_marks", 0)),
        max_question_marks=int(settings.get("max_question_marks", 0)),
    )
    sm = R.summary(picked)
    log(f"Picked {sm['questions']} questions, {sm['marks']} marks "
        f"(avg difficulty {sm['avg_difficulty']:.2f} {sm['avg_difficulty_band']}, purity {round(sm['avg_purity']*100)}%)")
    prog(0.4, "making the test and its mark scheme")
    return build_test(settings, picked)
