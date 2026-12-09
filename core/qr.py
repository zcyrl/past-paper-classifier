"""QR codes that open each question's own mark scheme.

Two modes
- link : every question's mark scheme is saved as an image (<question id>.png). Upload that folder
         to a website once; each QR code opens  <base url>/<question id>.png  on the phone.
- text : (MCQ only) the QR code itself contains the answer, so it works with no upload / offline.
File names are stable question ids (e.g. 0625_s17_qp_42_q02.png), so links never break when you
re-build, re-order topics or add more papers.
"""
from __future__ import annotations

from .config import is_mcq

import io
import zipfile
from pathlib import Path

import pymupdf
import segno

from .extract import local_path

BRAND = (0.0, 0.53, 0.72)


def qr_png(data: str) -> bytes:
    buf = io.BytesIO()
    segno.make(data, error="m").save(buf, kind="png", scale=8, border=2)
    return buf.getvalue()


def online_ms_url(q) -> str | None:
    """The question's mark scheme online, opened at its page: the address it was really downloaded from
    (see papers.online_url), so the QR code works wherever the paper came from. #page works in most phone and
    computer PDF viewers; where it doesn't, the mark scheme opens at page 1."""
    from .papers import online_url
    if not q["ms_file"]:
        return None
    url = online_url(q["ms_file"])
    segs = q["ms_segs"] or []
    if url and segs:
        url += f"#page={int(segs[0][0]) + 1}"
    return url


def ms_url(base_url: str, uid: str) -> str:
    return f"{base_url.rstrip('/')}/{uid}.png"


def mcq_text(q, author) -> str:
    return f"{q['code']} Q{q['qnum']}: Answer {q['ms_answer'] or '?'}"


def _header(page, w, title, sub, author):
    page.draw_rect(pymupdf.Rect(0, 0, w, 44), color=None, fill=BRAND)
    page.insert_text((14, 19), title, fontsize=12, fontname="hebo", color=(1, 1, 1))
    page.insert_text((14, 35), sub, fontsize=9, fontname="helv", color=(0.9, 0.97, 1))
    tw = pymupdf.get_text_length(author, "hebo", 10)
    page.insert_text((w - 14 - tw, 19), author, fontsize=10, fontname="hebo", color=(1, 1, 1))


def export_ms_images(qs, out_dir: Path, author="", zoom=2.2):
    """One PNG per question with its mark scheme (theory) or answer (MCQ). Returns {uid: path}."""
    out_dir.mkdir(parents=True, exist_ok=True)
    docs, done = {}, {}
    for q in qs:
        title = f"{q['code']}  -  Question {q['qnum']}"
        sub = f"Mark scheme  •  {q['topic']}"
        tmp = pymupdf.open()
        if is_mcq(q["category"]):
            if not q["ms_answer"]:
                continue
            w, h = 360, 150
            p = tmp.new_page(width=w, height=h)
            _header(p, w, title, sub, author)
            p.insert_text((14, 100), "Answer:", fontsize=20, fontname="hebo", color=(0.2, 0.2, 0.2))
            p.insert_text((110, 106), q["ms_answer"], fontsize=40, fontname="hebo", color=BRAND)
        else:
            if not (q["ms_segs"] and q["ms_src"]):
                continue
            if q["ms_src"] not in docs:
                docs[q["ms_src"]] = pymupdf.open(local_path(q["ms_src"]))
            src = docs[q["ms_src"]]
            segs = [pymupdf.Rect(s[1:]) for s in q["ms_segs"]]
            w = max(r.width for r in segs) + 20
            w = max(w, 360)
            h = 54 + sum(r.height + 6 for r in segs) + 6
            p = tmp.new_page(width=w, height=h)
            _header(p, w, title, sub, author)
            y = 54
            for s, r in zip(q["ms_segs"], segs):
                p.show_pdf_page(pymupdf.Rect(10, y, 10 + r.width, y + r.height), src, int(s[0]), clip=r)
                y += r.height + 6
        f = out_dir / f"{q['uid']}.png"
        tmp[0].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).save(str(f))
        tmp.close()
        done[q["uid"]] = f
    for d in docs.values():
        d.close()
    return done


def zip_folder(folder: Path) -> Path:
    z = folder.with_suffix(".zip")
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(folder.iterdir()):
            zf.write(f, f.name)
    return z
