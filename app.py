"""Past Paper Classifier (Eng. Omar Adel) — one app per subject, opened from the subject menu (hub.py):
Cambridge IGCSE Physics 0625 / Chemistry 0620 / Biology 0610 / Mathematics 0580, Cambridge AS & A Level Biology 9700 / Chemistry 9701 /
Psychology 9990, Edexcel International GCSE Mathematics A 4MA1, Edexcel IAL Chemistry YCH11 (WCH11–WCH16),
Edexcel A Level Chemistry Linear 9CH0 (AS 8CH0), Edexcel International GCSE Chemistry 4CH1.

This file draws the subject header and the four steps as top navigation; each step lives in app_pages/.
Run:  python launch.py            (subject menu)
      python launch.py chem_o     (one subject directly)
"""
from __future__ import annotations

import streamlit as st

from core import db
from core.config import INFO, HUB_PORT, SYLLABUS_PDF
from core.papers import local_papers
from core.ui import running_banner

ICONS = {"atom": ":material/science:", "flask": ":material/experiment:", "leaf": ":material/eco:",
         "brain": ":material/psychology:", "calculator": ":material/calculate:"}
st.set_page_config(page_title=f"{INFO['code']} {INFO['name']} — Classifier",
                   page_icon=ICONS.get(INFO["icon"], ":material/menu_book:"), layout="wide")

pages = st.navigation([
    st.Page("app_pages/get_papers.py", title="1  Get papers", icon=":material/download:", default=True),
    st.Page("app_pages/topics.py", title="2  Topics", icon=":material/account_tree:"),
    st.Page("app_pages/build.py", title="3  Build", icon=":material/menu_book:"),
    st.Page("app_pages/review.py", title="4  Review", icon=":material/fact_check:"),
    st.Page("app_pages/test.py", title="Create a test", icon=":material/quiz:"),
    st.Page("app_pages/history.py", title="History", icon=":material/history:"),
], position="top")

# ---------------------------------------------------------------- subject header (same on every step)
with db.conn() as c:
    n_q = c.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    n_p = c.execute("SELECT COUNT(*) FROM papers").fetchone()[0]
n_files = len(local_papers())

with st.container(horizontal=True, vertical_alignment="center", gap="medium"):
    # a plain link, so the subject menu opens in this same tab (link_button always opens a new tab)
    st.html(f'<a class="back" href="http://localhost:{HUB_PORT}/" target="_self">&larr; All subjects</a>',
            width="content")
    st.space("stretch")
    _papa_lbl = (
        "Past papers on papafy" if "papafy" in INFO["papacambridge"]
        else "Past papers on Physics & Maths Tutor" if "physicsandmathstutor" in INFO["papacambridge"]
        else "Past papers on PapaCambridge"
    )
    st.link_button(_papa_lbl,
                   INFO["papacambridge"], icon=":material/open_in_new:", type="tertiary")
    if SYLLABUS_PDF.exists():
        st.download_button(f"Syllabus {INFO['syllabus_years']}", SYLLABUS_PDF.read_bytes, SYLLABUS_PDF.name,
                           "application/pdf", icon=":material/description:", type="tertiary", on_click="ignore")

with st.container(horizontal=True, vertical_alignment="bottom", gap="medium"):
    st.html(f'<h1 class="subject">{INFO["code"]} {INFO["name"]}</h1>', width="content")
    st.badge(f"{INFO['board']} {INFO['level']}", color="gray")
    st.space("stretch")
    st.caption(f"**{n_files}** files in the folder, **{n_p}** papers prepared, **{n_q}** questions in the library",
               width="content")

_dark = (getattr(st.context, "theme", None) and st.context.theme.type) == "dark"
# a solid top bar, so the page never shows through it when you scroll (some browsers make pages see-through)
st.html(f"""<style>
header[data-testid="stHeader"]{{background:{'#1a1614' if _dark else '#f5efe6'} !important;
  border-bottom:1px solid {'#423932' if _dark else '#e4d9c9'};backdrop-filter:none !important}}
</style>""")
st.html("""<style>
.back{color:inherit;opacity:.72;text-decoration:none;font-size:.9rem}
.back:hover{opacity:1;text-decoration:underline}
h1.subject{font-family:'Anthropic Serif','Source Serif 4',Georgia,serif;font-weight:600;font-size:1.75rem;line-height:1.1;
  margin:0;padding:0;letter-spacing:-.01em}
</style>""")
running_banner()                       # e.g. 'Downloading papers 40%' while you are on another step
st.divider()

pages.run()
