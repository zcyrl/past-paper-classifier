"""Small helpers shared by the app pages (app_pages/)."""
from __future__ import annotations

import time

import pymupdf
import streamlit as st

from .config import PROFILE, SESSION_NAMES
from .extract import local_path

SESS = list(SESSION_NAMES)
YR_MIN, YR_MAX = PROFILE["years_range"]


@st.cache_data(show_spinner=False, max_entries=600)
def render(src: str, seg: tuple, zoom: float = 1.6) -> bytes:
    """PNG of one cut-out piece of a paper (page number + rectangle)."""
    pno, x0, y0, x1, y1 = seg
    with pymupdf.open(local_path(src)) as d:
        pix = d[int(pno)].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=pymupdf.Rect(x0, y0, x1, y1))
        return pix.tobytes("png")


def paper_type_picker(label: str = "Paper type", key: str | None = None) -> str:
    """Choose one of the subject's paper types: visible buttons for up to 5, a dropdown for more.
    Each shows how many questions it has, and it starts on the first type that has any."""
    from .config import CATEGORIES, CATEGORY_LABELS
    from . import db
    with db.conn() as c:
        n = dict(c.execute("SELECT category, COUNT(*) FROM questions GROUP BY category").fetchall())
    first = next((x for x in CATEGORIES if n.get(x)), CATEGORIES[0])
    fmt = lambda x: f"{CATEGORY_LABELS.get(x, x)} · {n.get(x, 0)}"
    remember = {"persist_state": "session"} if key else {}
    if len(CATEGORIES) == 1:
        st.segmented_control(label, [fmt(CATEGORIES[0])], default=fmt(CATEGORIES[0]), disabled=True, key=key)
        return CATEGORIES[0]
    helptext = "The number is how many questions of that type are in your library."
    if len(CATEGORIES) <= 5:
        return st.segmented_control(label, CATEGORIES, default=first, required=True, help=helptext,
                                    format_func=fmt, key=key, **remember)
    return st.selectbox(label, CATEGORIES, index=CATEGORIES.index(first), format_func=fmt, key=key, width=420,
                        help=helptext, **remember)


def keep(key: str) -> dict:
    """Widget arguments that keep its value when you switch steps and come back."""
    return {"key": key, "persist_state": "session"}


def job_panel(name: str, show_result) -> object:
    """Progress of a background job (core/jobs.py) while it runs, then its result via show_result(result).
    Returns the job (or None). The job keeps running when you switch steps; its result waits here."""
    from . import jobs
    job = jobs.get(name)
    if job is None:
        return None
    if job.running:
        _poll(name)
        return job
    if job.error:
        st.error(f"{job.label} stopped: {job.error}", icon=":material/error:")
        with st.expander("Details"):
            st.code("\n".join(job.lines[-30:]), language=None)
    else:
        show_result(job.result)
    return job


@st.fragment(run_every=1.0)
def _poll(name: str):
    """Redraws only this box every second while the job runs; one full redraw when it finishes."""
    from . import jobs
    job = jobs.get(name)
    if job is None or job.done:
        st.rerun()
    elapsed = int(time.time() - job.started)
    st.progress(job.progress, text=f"{job.label}: {job.text or 'starting'}  ({elapsed // 60}:{elapsed % 60:02d})")
    if job.lines:
        st.code("\n".join(job.lines[-10:]), language=None)
    with st.container(horizontal=True, vertical_alignment="center"):
        st.caption("You can switch to another step; this keeps running in the background.")
        if job.stoppable and not job.cancelled:
            if st.button("Stop", icon=":material/stop_circle:", key=f"stop_{name}", type="tertiary"):
                jobs.cancel(name)


def running_banner():
    """One line under the header on every step while a background job runs."""
    from . import jobs
    if jobs.busy():
        _banner()


@st.fragment(run_every=1.5)
def _banner():
    from . import jobs
    busy = jobs.busy()
    if not busy:
        st.rerun()
    st.caption(" ".join(f":orange[:material/sync: {j.label} {int(j.progress * 100)}%]" for j in busy))
